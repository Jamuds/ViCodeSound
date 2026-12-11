"""BPM robusto a partir de los onsets del kick.

El método anterior votaba `60*m/d` para m = 1..12, así que un mismo intervalo
generaba docenas de candidatos y el histograma saltaba de octava (160 -> 230).

Ahora se puntúa cada tempo candidato con un **peine de armónicos** sobre las
diferencias entre TODOS los pares de onsets: un patrón con dos transientes por
beat (kick + bajo, muy común en hard techno) repite cada beat, así que el tempo
correcto acumula energía en P, 2P, 3P... y el doble/la mitad no. Eso resuelve
casos donde mirar solo intervalos consecutivos daba 200-214 en un tema de 139.
"""
import logging
import numpy as np

log = logging.getLogger("tempo")


class TempoTracker:
    def __init__(self, lo=120.0):
        self.lo, self.hi = float(lo), 2.0 * float(lo)
        self.t = []                                   # onsets (segundos)
        self.bpm = 0.0
        self.cand, self.cand_n = 0.0, 0
        self.last_log = 0.0
        # peine: lags de 0.05 a 2.6 s en pasos de 5 ms
        self.edges = np.arange(0.05, 2.65, 0.005)
        self.centers = self.edges[:-1] + 0.0025
        sigma = 0.008
        taps = np.arange(-4, 5) * 0.005
        kernel = np.exp(-0.5 * (taps / sigma) ** 2)
        self.kernel = kernel / kernel.sum()
        self.bpm_grid = np.arange(self.lo, self.hi, 0.5)

    def onset(self, now):
        """Registra un kick y devuelve el BPM estable actual (0 mientras no haya datos)."""
        if self.t and now - self.t[-1] > 1.5:
            self.t = []                                              # pausa/breakdown: nueva racha
        self.t = [x for x in self.t if now - x < 24.0] + [now]        # ventana de 24 s
        est = self._estimate(np.array(self.t))
        if est:
            self._update(est)
            if now - self.last_log > 5.0:
                self.last_log = now
                recent = np.round(np.diff(np.array(self.t))[-8:], 3).tolist()
                log.debug("TEMPO est=%.1f bpm=%.1f n=%d cand=%d d=%s", est, self.bpm, len(self.t), self.cand_n, recent)
        return self.bpm

    def _estimate(self, t):
        n = len(t)
        if n < 8:
            return None
        # diferencias entre todos los pares (hasta 2,6 s), ponderadas por antigüedad
        i, j = np.triu_indices(n, 1)
        gaps = t[j] - t[i]
        keep = (gaps > 0.08) & (gaps < 2.6)
        gaps, i, j = gaps[keep], i[keep], j[keep]
        if len(gaps) < 20:
            return None
        age = np.linspace(0.5, 1.0, n)
        weights = 0.5 * (age[i] + age[j])
        hist, _ = np.histogram(gaps, bins=self.edges, weights=weights)
        hist = np.convolve(hist, self.kernel, mode="same")

        # peine de armónicos: el tempo correcto explica P, 2P, 3P...
        periods = 60.0 / self.bpm_grid
        score = np.zeros_like(periods)
        for h, weight in enumerate((1.0, 0.8, 0.6, 0.45, 0.3), start=1):
            lag = periods * h
            mask = lag <= self.centers[-1]
            score[mask] += weight * np.interp(lag[mask], self.centers, hist)
        best = float(self.bpm_grid[int(np.argmax(score))])

        # refinar con la mediana de los pares cercanos a ese periodo
        near = np.abs(gaps - 60.0 / best) < 0.03
        if near.sum() >= 4:
            best = 60.0 / float(np.median(gaps[near]))
        if not (self.lo <= best < self.hi):
            return None
        return best

    def _update(self, est):
        if self.bpm == 0:
            self.bpm = est
            return
        ratio = est / self.bpm
        octave = abs(ratio - 2.0) < 0.04 or abs(ratio - 0.5) < 0.02
        diff = est - self.bpm
        if abs(diff) < 1.5:
            self.bpm += 0.15 * diff
            self.cand_n = 0
        elif octave:
            # salto de octava: casi siempre es un error de detección, exige mucha evidencia
            if self.cand_n and abs(est - self.cand) < 2.0:
                self.cand_n += 1
                self.cand += 0.3 * (est - self.cand)
            else:
                self.cand, self.cand_n = est, 1
            if self.cand_n >= 12:
                self.bpm, self.cand_n = self.cand, 0
        else:
            if self.cand_n and abs(est - self.cand) < 3.0:
                self.cand_n += 1
                self.cand += 0.3 * (est - self.cand)
            else:
                self.cand, self.cand_n = est, 1
            if self.cand_n >= 5:
                self.bpm, self.cand_n = self.cand, 0
