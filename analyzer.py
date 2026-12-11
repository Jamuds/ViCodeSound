"""FFT 6 bandas + envelope de kick (pasa-bajos) + BPM por peak-picking del sub-bajo + deteccion de drop."""
import threading, time, queue, logging
from beatgrid import BeatGrid
from tempo import TempoTracker
import numpy as np
from scipy.signal import butter, sosfilt
from scipy.fft import rfft                                   # ~10x mas rapido que np.fft.rfft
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
        self.sos = butter(4, 100 / (sr / 2), output="sos")          # pasa-bajos agresivo p/ kick
        self.zi = np.zeros((self.sos.shape[0], 2), "f8")
        self.b, self.pk, self.rmax = np.zeros(6), np.zeros(6), np.full(6, 1e-3)
        self.kick = self.kr = 0.0; self.px = 0.0
        self.bpm, self.beats, self.drop_t, self.drop_n = 0.0, 0, -99.0, 0
        self.last, self.ivs, self.quiet = 0.0, [], 0.0
        self.grid = BeatGrid()
        self.tempo = TempoTracker(cfg.get("bpm_min", 120))   # rango de tempo: bpm_min .. 2*bpm_min

    def run(self):
        while self.alive:
            try: self._loop()
            except Exception: log.exception("Analizador: error, reinicio el bucle"); time.sleep(0.5)

    def _loop(self):
        while self.alive:
            try: d = self.aq.get(timeout=0.5)
            except queue.Empty: continue
            try: self._process(d, time.time())
            except Exception: log.exception("Analizador: bloque descartado"); time.sleep(0.1)

    def _process(self, d, now):
        """Procesa un bloque mono de audio en el instante `now` (separado del hilo para poder probarlo)."""
        # --- kick: envelope follower con ataque instantaneo y decay rapido (~50 ms)
        y, self.zi = sosfilt(self.sos, d, zi=self.zi)
        e = float(np.sqrt(np.mean(y * y)))
        self.kr = max(e, self.kr * 0.9995, 1e-4); x = e / self.kr
        self.kick = x if x > self.kick else self.kick * 0.80
        if x > 0.55 and self.px <= 0.55 and now - self.last > 0.12:   # onset de kick (admite corcheas)
            self.last, self.beats = now, self.beats + 1
            self.bpm = self.tempo.onset(now)          # BPM robusto: votacion de intervalos + regresion
            self.grid.onset(now, self.bpm)
            if self.quiet > 1.5:          # kick que vuelve tras >1.5 s de calma en el sub-bajo = drop
                self.drop_t, self.drop_n = now, self.drop_n + 1; self.grid.drop(now)   # el drop es el 'uno' de la frase
            self.quiet = 0.0
        self.px = x
        if self.kick < 0.15: self.quiet += len(d) / self.sr
        # --- FFT Hann sobre los ultimos 4096 samples (buffer circular en sitio, sin concatenar)
        n = len(d)
        if n >= self.N: self.buf[:] = d[-self.N:]
        else:
            self.buf[:-n] = self.buf[n:]
            self.buf[-n:] = d
        mag = np.abs(rfft(self.buf * self.win)) / self.N * 2
        g, sm = self.params["gains"], self.params["smooth"]
        for i, ix in enumerate(self.idx):
            m = float(mag[ix].mean())
            self.rmax[i] = max(m, self.rmax[i] * 0.9997, 1e-4)      # auto-ganancia por banda
            v = min(1.0, (m / self.rmax[i]) ** 1.4 * g[i] * self.params.get("gain_all", 1.0))
            if i == 0: v = min(1.0, max(v * 0.5, self.kick * g[0]))  # sub = kick preciso
            self.b[i] = v if v > self.b[i] else self.b[i] * sm + v * (1 - sm)
            self.pk[i] = max(self.b[i], self.pk[i] - 0.012)           # peak-hold
