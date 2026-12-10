"""BPM robusto a partir de los onsets del kick: votacion de intervalos + regresion + histeresis.
Rango de tempo = una octava exacta [bpm_min, 2*bpm_min): evita saltos x2 y /2 (p.ej. 80 <-> 160)."""
import numpy as np

class TempoTracker:
    def __init__(self, lo=120.0):
        self.lo, self.hi = float(lo), 2.0 * float(lo)
        self.t, self.bpm, self.cand, self.cand_n = [], 0.0, 0.0, 0
        self.edges = np.arange(self.lo, self.hi + 0.25, 0.25)                  # bins de 0.25 BPM
        k = np.exp(-0.5 * (np.arange(-8, 9) * 0.25 / 0.7) ** 2); self.kern = k / k.sum()
    def onset(self, now):
        """Registra un kick y devuelve el BPM estable actual (0 mientras no haya datos)."""
        if self.t and now - self.t[-1] > 1.5: self.t = []                      # pausa/breakdown: nueva racha
        self.t = [x for x in self.t if now - x < 24.0] + [now]                  # ventana de 24 s
        if len(self.t) >= 8:
            est = self._estimate(np.array(self.t))
            if est: self._update(est)
        return self.bpm
    def _estimate(self, t):
        votes = []
        for gap in (1, 2, 3, 4):                       # intervalos entre kicks cercanos (tolera kicks perdidos)
            d = t[gap:] - t[:-gap]; d = d[(d > 0.2) & (d < 4.0)]
            for m in range(1, 13):                     # d podria ser m beats
                b = 60.0 * m / d; votes.append(b[(b >= self.lo) & (b < self.hi)])
        v = np.concatenate(votes)
        if len(v) < 6: return None
        h = np.convolve(np.histogram(v, bins=self.edges)[0].astype(float), self.kern, mode="same")
        p0 = 60.0 / (self.edges[int(np.argmax(h))] + 0.125)                    # periodo aproximado (pico del histograma)
        a, t0 = p0, t[0]
        for _ in range(3):                             # regresion lineal tiempo vs numero de beat, descartando falsos kicks
            ks = np.round((t - t0) / a); res = (t - t0) - ks * a
            keep = np.abs(res) < 0.2 * a
            if keep.sum() < 8: break
            a = np.polyfit(ks[keep], (t - t0)[keep], 1)[0]
        bpm = 60.0 / a
        return bpm if self.lo <= bpm < self.hi else 60.0 / p0
    def _update(self, est):
        if self.bpm == 0: self.bpm = est; return
        d = est - self.bpm
        if abs(d) < 2.0: self.bpm += 0.15 * d; self.cand_n = 0                  # ajuste fino
        else:                                                                    # salto: exige 6 estimaciones seguidas
            if self.cand_n and abs(est - self.cand) < 3.0: self.cand_n += 1; self.cand += 0.3 * (est - self.cand)
            else: self.cand, self.cand_n = est, 1
            if self.cand_n >= 6: self.bpm, self.cand_n = self.cand, 0
