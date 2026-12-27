"""6-band FFT + kick envelope (low-pass) + BPM via sub-bass peak picking + drop detection."""
import threading, time, queue, logging
from beatgrid import BeatGrid
from tempo import TempoTracker
import numpy as np
from scipy.signal import butter, sosfilt
from scipy.fft import rfft                                   # ~10x faster than np.fft.rfft
log = logging.getLogger("fft")
BANDS = [(20, 60), (60, 250), (250, 500), (500, 2000), (2000, 6000), (6000, 20000)]


class Analyzer(threading.Thread):
    def __init__(self, aq, cfg, params):
        super().__init__(daemon=True, name="ViCodeSound-Analyzer")
        self.aq, self.params, self.alive = aq, params, True
        sr, self.N = int(cfg["samplerate"]), 4096
        self.sr = sr
        self.buf, self.win = np.zeros(self.N, "f4"), np.hanning(self.N).astype("f4")
        f = np.fft.rfftfreq(self.N, 1 / sr)
        self.idx = [np.where((f >= lo) & (f < hi))[0] for lo, hi in BANDS]
        self.sos = butter(4, 100 / (sr / 2), output="sos")          # aggressive low-pass for the kick
        self.zi = np.zeros((self.sos.shape[0], 2), "f8")
        self.b, self.pk, self.rmax = np.zeros(6), np.zeros(6), np.full(6, 1e-3)
        self.kick = self.kr = 0.0; self.px = 0.0
        self.bpm, self.beats, self.drop_t, self.drop_n = 0.0, 0, -99.0, 0
        self.last, self.ivs, self.quiet = 0.0, [], 0.0
        self.grid = BeatGrid()
        self.tempo = TempoTracker(cfg.get("bpm_min", 120))   # tempo range: bpm_min .. 2*bpm_min

    def run(self):
        while self.alive:
            try: self._loop()
            except Exception: log.exception("Analyzer: error, restarting loop"); time.sleep(0.5)

    def _loop(self):
        while self.alive:
            try: d = self.aq.get(timeout=0.5)
            except queue.Empty: continue
            try: self._process(d, time.time())
            except Exception: log.exception("Analyzer: block dropped"); time.sleep(0.1)

    def _process(self, d, now):
        """Processes a mono audio block at time `now` (separated from the thread so it can be tested)."""
        # --- kick: envelope follower with instant attack and fast decay (~50 ms)
        y, self.zi = sosfilt(self.sos, d, zi=self.zi)
        e = float(np.sqrt(np.mean(y * y)))
        self.kr = max(e, self.kr * 0.9995, 1e-4); x = e / self.kr
        self.kick = x if x > self.kick else self.kick * 0.80
        if x > 0.55 and self.px <= 0.55 and now - self.last > 0.12:   # kick onset (accepts eighth notes)
            self.last, self.beats = now, self.beats + 1
            self.bpm = self.tempo.onset(now)          # robust BPM: interval voting + regression
            self.grid.onset(now, self.bpm)
            if self.quiet > 1.5:          # kick returning after >1.5 s of sub-bass quiet = drop
                self.drop_t, self.drop_n = now, self.drop_n + 1; self.grid.drop(now)   # the drop is the phrase 'one'
            self.quiet = 0.0
        self.px = x
        if self.kick < 0.15: self.quiet += len(d) / self.sr
        # --- Hann FFT over the last 4096 samples (in-place ring buffer, no concatenation)
        n = len(d)
        if n >= self.N: self.buf[:] = d[-self.N:]
        else:
            self.buf[:-n] = self.buf[n:]
            self.buf[-n:] = d
        mag = np.abs(rfft(self.buf * self.win)) / self.N * 2
        g, sm = self.params["gains"], self.params["smooth"]
        for i, ix in enumerate(self.idx):
            m = float(mag[ix].mean())
            self.rmax[i] = max(m, self.rmax[i] * 0.9997, 1e-4)      # per-band auto gain
            v = min(1.0, (m / self.rmax[i]) ** 1.4 * g[i] * self.params.get("gain_all", 1.0))
            if i == 0: v = min(1.0, max(v * 0.5, self.kick * g[0]))  # sub = precise kick
            self.b[i] = v if v > self.b[i] else self.b[i] * sm + v * (1 - sm)
            self.pk[i] = max(self.b[i], self.pk[i] - 0.012)           # peak-hold
