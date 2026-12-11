"""Grabación sincronizada de la salida final de ViCodeSound (audio estéreo + video MP4)."""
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
    """Mismo uso que wave.open(...) en _write_audio, pero envía el PCM al codificador de audio (sin WAV en disco)."""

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
    """Graba audio estéreo de AudioCapture y frames RGB de la pantalla final.

    AudioCapture.stereo_q debe entregar tuplas (end_monotonic, float32_stereo).
    El video se escribe a CFR duplicando el último frame cuando hay pequeños
    retrasos del render.

    Los frames se COMPRIMEN EN VIVO (H.264) y el audio también (AAC): ya no se guarda video sin
    comprimir en disco (eso ocupaba unos 5 GB por minuto a 720p y dejaba decenas de GB si el programa
    se cerraba durante la grabación). Al detener solo se unen ambas pistas, sin recodificar.
    """

    def __init__(self, audio_capture, width: int, height: int, fps: int = 30,
                 output_dir: str = "recordings", crf: int = 20, preset: str = "veryfast",
                 offset_ms: float = 0.0):
        self.audio_capture = audio_capture
        # H.264 con yuv420p requiere dimensiones pares.
        self.width = max(2, int(width) - (int(width) % 2))
        self.height = max(2, int(height) - (int(height) % 2))
        self.fps = max(1, int(fps))
        self.sample_rate = int(audio_capture.get_config().get("samplerate", 48000))
        # Ajuste fino manual: positivo retrasa el audio, negativo lo adelanta.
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
            import imageio_ffmpeg  # noqa: F401 - validar antes de iniciar
        except ImportError as exc:
            raise RuntimeError(
                "Falta imageio-ffmpeg. Instálalo una sola vez con: "
                "python -m pip install imageio-ffmpeg"
            ) from exc

        self.output_dir.mkdir(parents=True, exist_ok=True)
        stamp = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
        self.output_path = str((self.output_dir / f"ViCodeSound_{stamp}.mp4").resolve())
        self._tmp_dir = self.output_dir / f".vcs_tmp_{stamp}"
        self._tmp_dir.mkdir(parents=True, exist_ok=True)
        self._video_path = self._tmp_dir / "video.mkv"      # Matroska: un corte inesperado deja un archivo reproducible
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

        # Vaciar audio anterior: la grabación comienza en el mismo instante
        # monotónico que usará el reloj del video.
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
            self.error = f"No se pudo iniciar el codificador: {exc}"
            self._kill_encoders()
            self._cleanup_temp()
            raise RuntimeError(self.error) from exc

        self._audio_thread = threading.Thread(target=self._write_audio, name="ViCodeSound-RecordAudio", daemon=True)
        self._video_thread = threading.Thread(target=self._write_video, name="ViCodeSound-RecordVideo", daemon=True)
        self._audio_thread.start()
        self._video_thread.start()
        log.info("Grabación iniciada: %s (%dx%d @ %d FPS)", self.output_path, self.width, self.height, self.fps)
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
        """Avisa de carpetas temporales grandes que dejaron grabaciones anteriores (versiones que guardaban video sin comprimir)."""
        try:
            for d in self.output_dir.glob(".vcs_tmp_*"):
                if d == self._tmp_dir:
                    continue
                size = sum(p.stat().st_size for p in d.rglob("*") if p.is_file())
                if size > 50 * 1024 * 1024:
                    log.warning("Sobrante de una grabación anterior: %s (%.1f GB). Se puede borrar para liberar espacio.", d, size / 1e9)
        except Exception:
            pass

    def push_frame(self, timestamp: float, rgb: bytes):
        if not self.active:
            return
        item = (float(timestamp), rgb)
        try:
            self._frames.put_nowait(item)
        except queue.Full:
            # Ante un pico de carga descartamos el frame más antiguo; el
            # escritor duplica el último frame para mantener CFR y duración.
            try:
                self._frames.get_nowait()
            except queue.Empty:
                pass
            try:
                self._frames.put_nowait(item)
            except queue.Full:
                self.error = "La cola de video está saturada; se perdió un frame."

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
                        # Si el primer frame llega tarde, se rellena el hueco con ese mismo frame
                        # para que el video empiece en el instante 0 (si no, todo el video se
                        # adelanta respecto al audio y se nota "corrido").
                        idx = min(idx, self.fps * 2)
                        for _ in range(idx):
                            out.write(frame)
                            self._video_frames += 1
                    if idx <= last_index:
                        # No acelerar el video si llegan frames más rápido.
                        continue
                    if last_frame is not None:
                        gap = min(idx - last_index - 1, self.fps * 2)
                        for _ in range(gap):
                            out.write(last_frame)
                            self._video_frames += 1
                    out.write(frame)
                    self._video_frames += 1
                    last_frame, last_index = frame, idx

                # Completar hasta el instante de detención para que el video
                # no termine antes que el audio por un último frame tardío.
                if last_frame is not None:
                    target_frames = max(1, int(round((self.stopped_at - self.started_at) * self.fps)))
                    remaining = min(max(0, target_frames - self._video_frames), self.fps * 2)
                    for _ in range(remaining):
                        out.write(last_frame)
                        self._video_frames += 1
        except Exception as exc:
            self.error = f"Error escribiendo video: {exc}"
            log.exception(self.error)

    def _write_audio(self):
        """Escribe audio continuo; no convierte jitter de llegada en micro-silencios.

        Los bloques de captura son secuenciales. Sus timestamps reflejan cuándo
        Python recibió cada bloque y pueden variar unos milisegundos por la
        planificación del sistema. Concatenarlos por muestras evita introducir
        huecos artificiales (clics/sonido rasposo) entre bloques.
        """
        q = self.audio_capture.stereo_q
        sample_cursor = 0
        first_block = True
        stop_wait_deadline = None
        # Solo un hueco grande se considera una pérdida real de captura.
        # Variaciones inferiores a 50 ms se absorben manteniendo el audio continuo.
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
                            # La captura puede publicar un último bloque justo
                            # después de que se solicite detener la grabación.
                            if time.monotonic() >= stop_wait_deadline:
                                break
                        continue

                    block = np.asarray(block, dtype=np.float32)
                    if block.ndim != 2 or block.shape[1] < 2 or len(block) == 0:
                        continue

                    block_start = float(end_ts) - len(block) / self.sample_rate
                    stop_at = self.stopped_at if self.stopped_at else float("inf")

                    # Recortar únicamente el comienzo de la grabación y el final
                    # solicitado. No recortar cada bloque según jitter temporal.
                    start_i = 0
                    if first_block:
                        start_i = max(0, int(round((self.started_at - block_start) * self.sample_rate)))
                        # Si el primer bloque llega tarde, sin este relleno todo el audio quedaria
                        # adelantado respecto al video (el tipico "corrido" al empezar a grabar).
                        lead = block_start - self.started_at
                        if lead > 0.005:
                            pad = min(int(round(lead * self.sample_rate)), self.sample_rate * 2)
                            wav.writeframesraw(b"\x00\x00\x00\x00" * pad)
                            sample_cursor += pad
                            log.warning("Grabación: el audio empieza %.0f ms tarde; rellenado con silencio", lead * 1000)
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

                    # Detectar solamente huecos reales (p.ej. pérdida de bloques),
                    # no los pequeños retrasos normales del hilo de captura.
                    if not first_block:
                        expected_start = self.started_at + sample_cursor / self.sample_rate
                        gap = block_start - expected_start
                        if gap > real_gap_seconds:
                            log.warning("Grabación: hueco de audio de %.0f ms (bloques perdidos)", gap * 1000)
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
            self.error = f"Error escribiendo audio: {exc}"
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
                    self.error = "El proceso de grabación no terminó a tiempo; revisa el rendimiento del PC."
                    self._kill_encoders()
                    self._cleanup_temp(keep=True)
                    raise RuntimeError(self.error)

        if self._video_frames <= 0 or self._audio_samples <= 0:
            self.error = self.error or "No se recibieron suficientes datos de audio o video para crear el MP4."
            self._kill_encoders()
            self._cleanup_temp()
            raise RuntimeError(self.error)

        try:
            import imageio_ffmpeg
            ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
            # Cerrar las entradas y esperar a que los codificadores terminen lo que tienen pendiente.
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
                    raise RuntimeError(f"El codificador de {name} no terminó a tiempo")
                if proc.returncode != 0:
                    raise RuntimeError(f"El codificador de {name} falló (código {proc.returncode}): {self._enc_log(name)}")
            # Unir pistas ya comprimidas: es casi instantáneo (sin recodificar).
            cmd = [
                ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                "-i", str(self._video_path), "-i", str(self._audio_path),
                "-c", "copy", "-shortest", "-movflags", "+faststart", self.output_path,
            ]
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
            if result.returncode != 0:
                raise RuntimeError((result.stderr or "FFmpeg no pudo crear el MP4").strip()[-1800:])
            log.info("Grabación guardada: %s", self.output_path)
        except Exception as exc:
            self.error = f"No se pudo finalizar el MP4: {exc}"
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
                log.warning("No se pudo limpiar temporal: %s", self._tmp_dir)
