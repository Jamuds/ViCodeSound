"""Synchronized recording of ViCodeSound's final output (stereo audio + MP4 video)."""
from __future__ import annotations

import contextlib
import datetime as _dt
import logging
import math
import os
import queue
import subprocess
import threading
import time
import wave
from pathlib import Path

import numpy as np

log = logging.getLogger("recording")


class _PcmPipe:
    """Same usage as wave.open(...) in _write_audio, but sends PCM to the audio encoder (no WAV on disk)."""

    def __init__(self, proc):
        self.proc = proc

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def setnchannels(self, n): pass
    def setsampwidth(self, n): pass
    def setframerate(self, n): pass

    def writeframesraw(self, data):
        self.proc.stdin.write(data)


class AVRecorder:
    """Records stereo audio from AudioCapture and RGB frames of the final screen.

    AudioCapture.stereo_q must deliver tuples (end_monotonic, float32_stereo).
    Video is written at CFR by duplicating the last frame when rendering
    falls slightly behind.

    Frames are COMPRESSED LIVE (H.264) and so is audio (AAC): no more uncompressed
    video on disk (that used ~5 GB per minute at 720p and left tens of GB if the program
    closed during recording). On stop the two tracks are just muxed, without re-encoding.
    """

    def __init__(self, audio_capture, width: int, height: int, fps: int = 30,
                 output_dir: str = "recordings", crf: int = 20, preset: str = "veryfast",
                 offset_ms: float = 0.0):
        self.audio_capture = audio_capture
        # H.264 with yuv420p requires even dimensions.
        self.width = max(2, int(width) - (int(width) % 2))
        self.height = max(2, int(height) - (int(height) % 2))
        self.fps = max(1, int(fps))
        self.sample_rate = int(audio_capture.get_config().get("samplerate", 48000))
        # Manual fine tuning: positive delays the audio, negative advances it.
        self.offset_samples = int(round(float(offset_ms) / 1000.0 * self.sample_rate))
        self.output_dir = Path(output_dir)
        self.output_path = None
        self.error = ""
        self.started_at = 0.0
        self.stopped_at = 0.0
        self.active = False
        self._stop = threading.Event()
        self._frames = queue.Queue(maxsize=12)
        self._video_thread = None
        self._audio_thread = None
        self._tmp_dir = None
        self.crf = int(crf)
        self.preset = str(preset)
        self._video_path = None
        self._audio_path = None
        self._venc = None
        self._aenc = None
        self._logfiles = []
        self._audio_samples = 0
        self._video_frames = 0
        self._lock = threading.Lock()

    @property
    def elapsed(self):
        if not self.started_at:
            return 0.0
        end = self.stopped_at if self.stopped_at else time.monotonic()
        return max(0.0, end - self.started_at)

    def start(self):
        if self.active:
            return self.output_path
        try:
            import imageio_ffmpeg  # noqa: F401 - validate before starting
        except ImportError as exc:
            raise RuntimeError(
                "imageio-ffmpeg is missing. Install it once with: "
                "python -m pip install imageio-ffmpeg"
            ) from exc

        self.output_dir.mkdir(parents=True, exist_ok=True)
        stamp = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
        self.output_path = str((self.output_dir / f"ViCodeSound_{stamp}.mp4").resolve())
        self._tmp_dir = self.output_dir / f".vcs_tmp_{stamp}"
        self._tmp_dir.mkdir(parents=True, exist_ok=True)
        self._video_path = self._tmp_dir / "video.mkv"      # Matroska: an unexpected cut leaves a playable file
        self._audio_path = self._tmp_dir / "audio.mka"
        self._warn_leftovers()
        self._stop.clear()
        self._frames = queue.Queue(maxsize=12)
        self._audio_samples = 0
        self._video_frames = 0
        self.error = ""
        self.started_at = time.monotonic()
        self.stopped_at = 0.0
        self.active = True

        # Drain previous audio: recording starts at the same monotonic
        # instant that the video clock will use.
        q = self.audio_capture.stereo_q
        while True:
            try:
                q.get_nowait()
            except queue.Empty:
                break

        try:
            self._start_encoders()
        except Exception as exc:
            self.active = False
            self.error = f"Could not start the encoder: {exc}"
            self._kill_encoders()
            self._cleanup_temp()
            raise RuntimeError(self.error) from exc

        self._audio_thread = threading.Thread(target=self._write_audio, name="ViCodeSound-RecordAudio", daemon=True)
        self._video_thread = threading.Thread(target=self._write_video, name="ViCodeSound-RecordVideo", daemon=True)
        self._audio_thread.start()
        self._video_thread.start()
        log.info("Recording started: %s (%dx%d @ %d FPS)", self.output_path, self.width, self.height, self.fps)
        return self.output_path

    def _start_encoders(self):
        import imageio_ffmpeg
        ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        base = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error"]
        vlog = open(self._tmp_dir / "video_enc.log", "wb")
        alog = open(self._tmp_dir / "audio_enc.log", "wb")
        self._logfiles = [vlog, alog]
        self._venc = subprocess.Popen(
            base + ["-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{self.width}x{self.height}", "-r", str(self.fps),
                    "-i", "-", "-c:v", "libx264", "-preset", self.preset, "-crf", str(self.crf),
                    "-pix_fmt", "yuv420p", str(self._video_path)],
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=vlog, creationflags=flags)
        self._aenc = subprocess.Popen(
            base + ["-f", "s16le", "-ar", str(self.sample_rate), "-ac", "2", "-i", "-",
                    "-c:a", "aac", "-b:a", "192k", str(self._audio_path)],
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=alog, creationflags=flags)

    def _kill_encoders(self):
        for proc in (self._venc, self._aenc):
            if proc is None:
                continue
            try:
                proc.stdin.close()
            except Exception:
                pass
            try:
                proc.kill()
            except Exception:
                pass
        for proc in (self._venc, self._aenc):
            if proc is not None:
                try:
                    proc.wait(timeout=5)
                except Exception:
                    pass

    def _enc_log(self, name):
        try:
            return (self._tmp_dir / f"{name}_enc.log").read_text(errors="replace").strip()[-900:]
        except Exception:
            return ""

    def _warn_leftovers(self):
        """Warns about large temp folders left by earlier recordings (versions that stored uncompressed video)."""
        try:
            for d in self.output_dir.glob(".vcs_tmp_*"):
                if d == self._tmp_dir:
                    continue
                size = sum(p.stat().st_size for p in d.rglob("*") if p.is_file())
                if size > 50 * 1024 * 1024:
                    log.warning("Leftover from an earlier recording: %s (%.1f GB). It can be deleted to free space.", d, size / 1e9)
        except Exception:
            pass

    def push_frame(self, timestamp: float, rgb: bytes):
        if not self.active:
            return
        item = (float(timestamp), rgb)
        try:
            self._frames.put_nowait(item)
        except queue.Full:
            # On a load spike we drop the oldest frame; the
            # writer duplicates the last frame to keep CFR and duration.
            try:
                self._frames.get_nowait()
            except queue.Empty:
                pass
            try:
                self._frames.put_nowait(item)
            except queue.Full:
                self.error = "The video queue is saturated; a frame was lost."

    def _write_video(self):
        last_frame = None
        last_index = -1
        interval = 1.0 / self.fps
        try:
            with contextlib.nullcontext(self._venc.stdin) as out:
                while True:
                    try:
                        ts, frame = self._frames.get(timeout=0.05)
                    except queue.Empty:
                        if self._stop.is_set():
                            break
                        continue
                    if frame is None:
                        break
                    if len(frame) != self.width * self.height * 3:
                        continue
                    idx = max(0, int(round((ts - self.started_at) * self.fps)))
                    if last_frame is None:
                        # If the first frame arrives late, the gap is padded with that same frame
                        # so the video starts at instant 0 (otherwise the whole video
                        # runs ahead of the audio and feels "out of sync").
                        idx = min(idx, self.fps * 2)
                        for _ in range(idx):
                            out.write(frame)
                            self._video_frames += 1
                    if idx <= last_index:
                        # Do not speed up the video if frames arrive faster.
                        continue
                    if last_frame is not None:
                        gap = min(idx - last_index - 1, self.fps * 2)
                        for _ in range(gap):
                            out.write(last_frame)
                            self._video_frames += 1
                    out.write(frame)
                    self._video_frames += 1
                    last_frame, last_index = frame, idx

                # Pad up to the stop instant so the video
                # does not end before the audio because of one late frame.
                if last_frame is not None:
                    target_frames = max(1, int(round((self.stopped_at - self.started_at) * self.fps)))
                    remaining = min(max(0, target_frames - self._video_frames), self.fps * 2)
                    for _ in range(remaining):
                        out.write(last_frame)
                        self._video_frames += 1
        except Exception as exc:
            self.error = f"Error writing video: {exc}"
            log.exception(self.error)

    def _write_audio(self):
        """Writes continuous audio; it does not turn arrival jitter into micro-silences.

        Capture blocks are sequential. Their timestamps reflect when
        Python received each block and can vary by a few milliseconds due to
        system scheduling. Concatenating them sample by sample avoids artificial
        gaps (clicks/crackle) between blocks.
        """
        q = self.audio_capture.stereo_q
        sample_cursor = 0
        first_block = True
        stop_wait_deadline = None
        # Only a large gap is considered a real capture loss.
        # Variations under 50 ms are absorbed by keeping the audio continuous.
        real_gap_seconds = 0.050
        try:
            with _PcmPipe(self._aenc) as wav:
                wav.setnchannels(2)
                wav.setsampwidth(2)
                wav.setframerate(self.sample_rate)
                while True:
                    try:
                        end_ts, block = q.get(timeout=0.05)
                    except queue.Empty:
                        if self._stop.is_set():
                            if stop_wait_deadline is None:
                                stop_wait_deadline = self.stopped_at + 1.0
                            # Capture may publish a final block right
                            # after recording is asked to stop.
                            if time.monotonic() >= stop_wait_deadline:
                                break
                        continue

                    block = np.asarray(block, dtype=np.float32)
                    if block.ndim != 2 or block.shape[1] < 2 or len(block) == 0:
                        continue

                    block_start = float(end_ts) - len(block) / self.sample_rate
                    stop_at = self.stopped_at if self.stopped_at else float("inf")

                    # Trim only the start of the recording and the requested
                    # end. Do not trim each block by time jitter.
                    start_i = 0
                    if first_block:
                        start_i = max(0, int(round((self.started_at - block_start) * self.sample_rate)))
                        # If the first block arrives late, without this padding all audio would be
                        # ahead of the video (the typical "out of sync" at recording start).
                        lead = block_start - self.started_at
                        if lead > 0.005:
                            pad = min(int(round(lead * self.sample_rate)), self.sample_rate * 2)
                            wav.writeframesraw(b"\x00\x00\x00\x00" * pad)
                            sample_cursor += pad
                            log.warning("Recording: audio starts %.0f ms late; padded with silence", lead * 1000)
                        if self.offset_samples:
                            if self.offset_samples > 0:
                                wav.writeframesraw(b"\x00\x00\x00\x00" * self.offset_samples)
                                sample_cursor += self.offset_samples
                            else:
                                start_i = min(len(block), start_i - self.offset_samples)
                    end_i = len(block)
                    if math.isfinite(stop_at):
                        end_i = min(end_i, max(0, int(round((stop_at - block_start) * self.sample_rate))))
                    if end_i <= start_i:
                        if self._stop.is_set() and block_start >= stop_at:
                            break
                        continue

                    # Detect only real gaps (e.g. dropped blocks),
                    # not the small normal delays of the capture thread.
                    if not first_block:
                        expected_start = self.started_at + sample_cursor / self.sample_rate
                        gap = block_start - expected_start
                        if gap > real_gap_seconds:
                            log.warning("Recording: audio gap of %.0f ms (blocks lost)", gap * 1000)
                            silence_n = int(round(gap * self.sample_rate))
                            silence = b"\x00\x00\x00\x00" * min(silence_n, self.sample_rate)
                            while silence_n > 0:
                                count = min(silence_n, self.sample_rate)
                                wav.writeframesraw(silence[:count * 4])
                                sample_cursor += count
                                silence_n -= count

                    data = np.nan_to_num(block[start_i:end_i, :2], nan=0.0, posinf=1.0, neginf=-1.0)
                    data = np.clip(data, -1.0, 1.0)
                    pcm = np.rint(data * 32767.0).astype("<i2", copy=False)
                    wav.writeframesraw(pcm.tobytes())
                    written = end_i - start_i
                    sample_cursor += written
                    first_block = False

                    if self._stop.is_set() and math.isfinite(stop_at) and block_start + end_i / self.sample_rate >= stop_at:
                        break

                self._audio_samples = sample_cursor
        except Exception as exc:
            self.error = f"Error writing audio: {exc}"
            log.exception(self.error)

    def stop(self):
        if not self.active:
            return self.output_path
        self.stopped_at = time.monotonic()
        self.active = False
        self._stop.set()
        try:
            self._frames.put_nowait((self.stopped_at, None))
        except queue.Full:
            try:
                self._frames.get_nowait()
                self._frames.put_nowait((self.stopped_at, None))
            except queue.Empty:
                pass
        for thread in (self._audio_thread, self._video_thread):
            if thread:
                thread.join(timeout=10.0)
                if thread.is_alive():
                    self.error = "The recording process did not finish in time; check PC performance."
                    self._kill_encoders()
                    self._cleanup_temp(keep=True)
                    raise RuntimeError(self.error)

        if self._video_frames <= 0 or self._audio_samples <= 0:
            self.error = self.error or "Not enough audio or video data was received to create the MP4."
            self._kill_encoders()
            self._cleanup_temp()
            raise RuntimeError(self.error)

        try:
            import imageio_ffmpeg
            ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
            # Close the inputs and wait for the encoders to finish what they have pending.
            for proc in (self._venc, self._aenc):
                try:
                    proc.stdin.close()
                except Exception:
                    pass
            for proc, name in ((self._venc, "video"), (self._aenc, "audio")):
                try:
                    proc.wait(timeout=120)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    raise RuntimeError(f"The {name} encoder did not finish in time")
                if proc.returncode != 0:
                    raise RuntimeError(f"The {name} encoder failed (code {proc.returncode}): {self._enc_log(name)}")
            # Mux already-compressed tracks: nearly instant (no re-encoding).
            cmd = [
                ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                "-i", str(self._video_path), "-i", str(self._audio_path),
                "-c", "copy", "-shortest", "-movflags", "+faststart", self.output_path,
            ]
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
            if result.returncode != 0:
                raise RuntimeError((result.stderr or "FFmpeg could not create the MP4").strip()[-1800:])
            log.info("Recording saved: %s", self.output_path)
        except Exception as exc:
            self.error = f"Could not finalize the MP4: {exc}"
            log.exception(self.error)
            self._kill_encoders()
            self._cleanup_temp(keep=True)
            raise RuntimeError(self.error) from exc
        self._cleanup_temp()
        return self.output_path

    def _close_logs(self):
        for f in self._logfiles:
            try:
                f.close()
            except Exception:
                pass
        self._logfiles = []

    def _cleanup_temp(self, keep=False):
        self._close_logs()
        if self._tmp_dir and self._tmp_dir.exists() and not keep:
            try:
                for p in self._tmp_dir.iterdir():
                    p.unlink(missing_ok=True)
                self._tmp_dir.rmdir()
            except Exception:
                log.warning("Could not clean up temp files: %s", self._tmp_dir)
