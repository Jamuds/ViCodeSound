"""Audio capture for ViCodeSound.

Microphone/input: soundcard.
Windows Loopback: PyAudioWPatch (real WASAPI loopback endpoint).
Delivers mono to the analyzer and keeps stereo for the recorder.
"""
import threading
import queue
import time
import logging
import warnings
import math
import ctypes
import re

import numpy as np
import soundcard as sc

log = logging.getLogger("audio")
# PortAudio is NOT thread-safe: creating a PyAudio() while another thread opens a stream causes
# an "access violation" and closes the program. Every init/enumeration/open/close goes through this lock,
# and other threads use ONLY the cached list (never create their own PyAudio while capture is running).
_PA_LOCK = threading.RLock()
# soundcard uses COM and COM is initialized PER THREAD. Enumerating from an uninitialized thread is one of
# the causes of the native 0x80040155 crash seen in logs/crash.log, so every thread initializes it and
# soundcard calls are serialized.
_SC_LOCK = threading.RLock()
_LOOPBACK_CACHE = {"names": []}
_DEVICE_CACHE = {"inputs": [], "loopbacks": [], "ts": 0.0}
warnings.filterwarnings("ignore", message=".*discontinuity.*")
_LOOPBACK_SUFFIX = re.compile(r"\s*\[loopback\]\s*$", re.I)


def _clean_name(name):
    """PyAudioWPatch adds ' [Loopback]'; soundcard does not. We unify so the same
    endpoint is not listed twice in the panel."""
    return _LOOPBACK_SUFFIX.sub("", str(name)).strip()


def _ensure_com():
    """CoInitializeEx(COINIT_MULTITHREADED) for the current thread (idempotent, never raises)."""
    try:
        hr = ctypes.windll.ole32.CoInitializeEx(None, 0x0)
        if hr not in (0, 1, -2147417850, 0x80010106):    # S_OK / S_FALSE / ya inicializado / RPC_E_CHANGED_MODE
            log.debug("CoInitializeEx returned 0x%08X", hr & 0xFFFFFFFF)
    except Exception:
        pass


def _pyaudio_loopbacks():
    """Returns real WASAPI loopback devices from PyAudioWPatch (only for use while capture is stopped, e.g. --list)."""
    import pyaudiowpatch as pyaudio
    _ensure_com()
    with _PA_LOCK:
        pa = pyaudio.PyAudio()
        try:
            devs = [dict(info) for info in pa.get_loopback_device_info_generator()]
        finally:
            pa.terminate()
    _LOOPBACK_CACHE["names"] = sorted({_clean_name(d["name"]) for d in devs if int(d.get("maxInputChannels", 0)) > 0})
    return devs


def scan_devices():
    """Enumerates physical inputs and loopback endpoints. Serialized: never from two threads at once."""
    _ensure_com()
    inputs, loopbacks = [], []
    with _SC_LOCK:
        try:
            inputs = sorted({m.name for m in sc.all_microphones(include_loopback=False)})
        except Exception as exc:
            log.warning("Could not enumerate inputs: %s", exc)
        try:
            loopbacks = sorted({m.name for m in sc.all_microphones(include_loopback=True) if getattr(m, "isloopback", False)})
        except Exception as exc:
            log.warning("Could not enumerate loopbacks: %s", exc)
    loopbacks = sorted(set(loopbacks) | set(_LOOPBACK_CACHE["names"]))
    unique = {}
    for n in loopbacks: unique.setdefault(n.casefold(), n)      # no duplicates by case/[]
    _DEVICE_CACHE.update(inputs=inputs, loopbacks=sorted(unique.values()), ts=time.time())
    return {"inputs": list(inputs), "loopbacks": list(sorted(unique.values()))}


def list_audio_devices(scan=False):
    """Lists physical inputs and capturable playback endpoints.

    By default returns the cache (instant and safe from any thread). With scan=True
    it enumerates again; used at startup, in `--list` and in "Refresh devices".
    """
    if scan or not _DEVICE_CACHE["ts"]:
        try:
            return scan_devices()
        except Exception as exc:
            log.warning("Could not refresh the device list: %s", exc)
    return {"inputs": list(_DEVICE_CACHE["inputs"]), "loopbacks": list(_DEVICE_CACHE["loopbacks"])}


def list_loopbacks():
    """Backwards compatibility with older main.py versions."""
    try:
        return _pyaudio_loopbacks()
    except Exception:
        return [m for m in sc.all_microphones(include_loopback=True) if m.isloopback]


def find_device(part=None, source="loopback"):
    """Resolves microphone/input without querying PortAudio's default endpoint.

    On some Windows machines, soundcard.default_microphone() triggers a native
    PortAudio assertion when Windows does not publish a valid defaultInputDevice.
    Enumerating the physical devices and picking one explicitly avoids that
    global query and lets ViCodeSound start even when no default microphone
    is configured.
    """
    try:
        _ensure_com()
        with _SC_LOCK:
            devices = list(sc.all_microphones(include_loopback=False))
    except Exception as exc:
        raise RuntimeError(f"Could not enumerate audio inputs: {exc}") from exc

    # Exclude any loopback endpoint: here we only look for microphones or line-in.
    devices = [dev for dev in devices if not getattr(dev, "isloopback", False)]
    if part:
        wanted = str(part).casefold().strip()
        exact = next((dev for dev in devices if wanted == dev.name.casefold()), None)
        if exact:
            return exact
        partial = next((dev for dev in devices if wanted in dev.name.casefold()), None)
        if partial:
            return partial
        available = ", ".join(dev.name for dev in devices) or "none"
        raise RuntimeError(f"Audio input not found: {part}. Available: {available}")

    if not devices:
        raise RuntimeError(
            "Windows exposes no microphones or line inputs. "
            "Select Windows Loopback or connect an audio input."
        )

    # With no device configured, explicitly select the first physical one.
    # Avoids sc.default_microphone(), which can trigger the PortAudio assertion.
    log.info("No input selected; using physical device: %s", devices[0].name)
    return devices[0]


class AudioCapture(threading.Thread):
    def __init__(self, cfg):
        super().__init__(daemon=True, name="ViCodeSound-AudioCapture")
        self.cfg = dict(cfg)
        self.q = queue.Queue(maxsize=32)
        self.stereo_q = queue.Queue(maxsize=384)
        self.alive = True
        self.last_data = 0.0
        self.reconnects = 0
        self.last_error = ""
        self.active_device = ""
        self._fails = 0
        self._lock = threading.Lock()
        self._reconfigure = threading.Event()
        self._scan = threading.Event()

    def get_config(self):
        with self._lock:
            return dict(self.cfg)

    def switch_source(self, source, device=None):
        if source not in ("mic", "loopback", "input"):
            raise ValueError("Invalid audio source")
        with self._lock:
            self.cfg["source"] = source
            self.cfg["device"] = device or None
            self.last_error = ""
        self._reconfigure.set()
        return self.get_config()

    def request_scan(self):
        """Asks the capture thread to re-enumerate devices (COM never from the panel thread)."""
        self._scan.set()

    def _maybe_scan(self):
        if not self._scan.is_set():
            return
        self._scan.clear()
        try:
            scan_devices()
            log.info("Audio device list refreshed")
        except Exception as exc:
            log.warning("Could not refresh the audio device list: %s", exc)

    @staticmethod
    def _put_latest(q, data):
        try:
            q.put_nowait(data)
        except queue.Full:
            try:
                q.get_nowait()
            except queue.Empty:
                pass
            try:
                q.put_nowait(data)
            except queue.Full:
                pass

    def _publish(self, stereo):
        stereo = np.asarray(stereo, dtype="f4")
        if stereo.ndim == 1:
            stereo = np.column_stack((stereo, stereo))
        elif stereo.shape[1] < 2:
            stereo = np.repeat(stereo[:, :1], 2, axis=1)
        else:
            stereo = stereo[:, :2]
        mono = stereo.mean(axis=1).astype("f4", copy=False)
        self.last_data = time.time()
        # The monotonic timestamp corresponds to the end of the block; the recorder
        # uses it to align audio with video frames.
        end_mono = time.monotonic()
        self._put_latest(self.q, mono)
        self._put_latest(self.stereo_q, (end_mono, stereo.copy()))

    def _clear_queues(self):
        for q in (self.q, self.stereo_q):
            while True:
                try:
                    q.get_nowait()
                except queue.Empty:
                    break

    def _run_loopback(self, cfg):
        """Captures an output endpoint directly through WASAPI Loopback."""
        import pyaudiowpatch as pyaudio
        from scipy.signal import resample_poly
        _ensure_com()

        sr = int(cfg.get("samplerate", 48000))
        hop = int(cfg.get("hop", 512))
        wanted = cfg.get("device")
        pa = stream = None
        channels, device_sr, input_frames = 2, sr, hop
        try:
            with _PA_LOCK:                      # init + enumeration + open: one thread at a time
                pa = pyaudio.PyAudio()
                try:
                    wasapi = pa.get_host_api_info_by_type(pyaudio.paWASAPI)
                except Exception as exc:
                    raise RuntimeError("WASAPI is not available on this Windows") from exc
                devices = [dict(d) for d in pa.get_loopback_device_info_generator() if int(d.get("maxInputChannels", 0)) > 0]
                _LOOPBACK_CACHE["names"] = sorted({_clean_name(d["name"]) for d in devices})
                if not devices:
                    raise RuntimeError("No WASAPI Loopback endpoints found")
                available = ", ".join(str(d["name"]) for d in devices)

                selected = None
                if wanted:
                    selected = next((d for d in devices if str(d["name"]).casefold() == wanted.casefold()), None)
                    if selected is None:
                        selected = next((d for d in devices if wanted.casefold() in str(d["name"]).casefold()), None)
                    if selected is None:
                        raise RuntimeError(f"Loopback endpoint not found: {wanted}. Available: {available}")
                else:
                    default_out = pa.get_device_info_by_index(int(wasapi["defaultOutputDevice"]))
                    default_name = str(default_out["name"]).casefold()
                    selected = next((d for d in devices if default_name in str(d["name"]).casefold()), None)
                    if selected is None:
                        selected = pa.get_default_wasapi_loopback()
                    if selected is None:
                        selected = devices[0]

                selected = dict(selected)
                max_channels = max(1, int(selected.get("maxInputChannels", 2)))
                native_sr = int(float(selected.get("defaultSampleRate", sr))) or sr
                self.active_device = _clean_name(selected["name"])

                # In shared WASAPI the rate and channels must match the endpoint mix format.
                # If the advertised value does not work, common rates are tried and the real error is kept.
                rates = []
                for r in (native_sr, 48000, 44100, 96000, 192000):
                    if r > 0 and r not in rates:
                        rates.append(r)
                counts = [c for c in dict.fromkeys((max_channels, 2, 1)) if c <= max_channels]
                errors = []
                for rate in rates:
                    for count in counts:
                        frames = max(128, int(round(hop * rate / sr)))
                        try:
                            stream = pa.open(format=pyaudio.paInt16, channels=count, rate=rate, input=True,
                                             input_device_index=int(selected["index"]), frames_per_buffer=frames)
                            channels, device_sr, input_frames = count, rate, frames
                            break
                        except Exception as exc:
                            errors.append(f"{count} channel(s) at {rate} Hz: {exc}")
                    if stream is not None:
                        break
                if stream is None:
                    raise RuntimeError(
                        f"Could not open WASAPI Loopback on '{self.active_device}' ({len(errors)} combinations tried; "
                        + " | ".join(errors[:3]) + "). If rekordbox uses that device in exclusive mode, turn it off "
                        "or capture the Voicemeeter output. Available: " + available)

            log.info("WASAPI Loopback: %s | %d Hz | %d channel(s)", self.active_device, device_sr, channels)
            self._fails = 0
            while self.alive and not self._reconfigure.is_set():
                raw = stream.read(input_frames, exception_on_overflow=False)
                data = np.frombuffer(raw, dtype=np.int16)
                usable = (len(data) // channels) * channels
                if usable == 0:
                    continue
                data = data[:usable].reshape(-1, channels).astype("f4") / 32768.0
                if channels == 1:
                    data = np.repeat(data, 2, axis=1)
                else:
                    data = data[:, :2]

                if device_sr != sr:
                    divisor = math.gcd(device_sr, sr)
                    data = resample_poly(data, sr // divisor, device_sr // divisor, axis=0).astype("f4")
                # Deliver blocks of the size expected by the analyzer.
                if len(data) < hop:
                    data = np.pad(data, ((0, hop - len(data)), (0, 0)))
                elif len(data) > hop:
                    data = data[:hop]
                self._publish(data)
                self._maybe_scan()
        finally:
            with _PA_LOCK:                      # close and terminate under the lock too
                if stream is not None:
                    try:
                        stream.stop_stream()
                    except Exception:
                        pass
                    try:
                        stream.close()
                    except Exception:
                        pass
                if pa is not None:
                    try:
                        pa.terminate()
                    except Exception:
                        pass

    def run(self):
        _ensure_com()                            # COM per thread: required for soundcard/WASAPI
        if time.time() - _DEVICE_CACHE["ts"] > 5:
            try: scan_devices()                  # first enumeration: used by the web panel
            except Exception: pass
        while self.alive:
            cfg = self.get_config()
            sr, hop = int(cfg.get("samplerate", 48000)), int(cfg.get("hop", 512))
            source, device = cfg.get("source", "mic"), cfg.get("device")
            try:
                if source == "loopback":
                    self._run_loopback(cfg)
                else:
                    recorder_device = find_device(device, source)
                    self.active_device = recorder_device.name
                    self.last_error = ""
                    log.info("Capturing audio: source=%s device=%s @ %d Hz", source, self.active_device, sr)
                    with recorder_device.recorder(samplerate=sr, channels=2, blocksize=hop * 2) as rec:
                        while self.alive and not self._reconfigure.is_set():
                            stereo = np.asarray(rec.record(numframes=hop), dtype="f4")
                            self._publish(stereo)
                            self._maybe_scan()

                if not self.alive:
                    break
                if self._reconfigure.is_set():
                    self._reconfigure.clear()
                    self._clear_queues()
                    log.info("Audio source changed; reopening capture")
            except Exception as exc:
                if not self.alive:
                    break
                self.reconnects += 1
                self._fails += 1
                self.last_error = f"{type(exc).__name__}: {exc}"
                delay = min(10.0, 2.0 * (2 ** min(self._fails - 1, 3)))
                log.error("Audio (%s): %s; retrying in %.0f s", source, self.last_error, delay)
                self._reconfigure.wait(delay)
                self._reconfigure.clear()

    def stop(self):
        self.alive = False
        self._reconfigure.set()
