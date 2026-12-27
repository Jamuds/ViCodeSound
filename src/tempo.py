"""Robust BPM from kick onsets.

The previous method voted `60*m/d` for m = 1..12, so a single interval
generated dozens of candidates and the histogram jumped octaves (160 -> 230).

Now each candidate tempo is scored with a **harmonic comb** over the
differences between ALL onset pairs: a pattern with two transients per
beat (kick + bass, very common in hard techno) repeats every beat, so the
right tempo accumulates energy at P, 2P, 3P... and double/half do not. That
fixes cases where only looking at consecutive intervals gave 200-214 on a 139 track.
"""
import logging
import numpy as np

log = logging.getLogger("tempo")


class TempoTracker:
    def __init__(self, lo=120.0):
        self.lo, self.hi = float(lo), 2.0 * float(lo)
        self.t = []                                   # onsets (seconds)
        self.bpm = 0.0
        self.cand, self.cand_n = 0.0, 0
        self.last_log = 0.0
        # comb: lags from 0.05 to 2.6 s in 5 ms steps
        self.edges = np.arange(0.05, 2.65, 0.005)
        self.centers = self.edges[:-1] + 0.0025
        sigma = 0.008
        taps = np.arange(-4, 5) * 0.005
        kernel = np.exp(-0.5 * (taps / sigma) ** 2)
        self.kernel = kernel / kernel.sum()
        self.bpm_grid = np.arange(self.lo, self.hi, 0.5)

    def onset(self, now):
        """Records a kick and returns the current stable BPM (0 while there is no data)."""
        if self.t and now - self.t[-1] > 1.5:
            self.t = []                                              # pause/breakdown: new run
        self.t = [x for x in self.t if now - x < 24.0] + [now]        # 24 s window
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
        # differences between all pairs (up to 2.6 s), weighted by age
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

        # harmonic comb: the right tempo explains P, 2P, 3P...
        periods = 60.0 / self.bpm_grid
        score = np.zeros_like(periods)
        for h, weight in enumerate((1.0, 0.8, 0.6, 0.45, 0.3), start=1):
            lag = periods * h
            mask = lag <= self.centers[-1]
            score[mask] += weight * np.interp(lag[mask], self.centers, hist)
        best = float(self.bpm_grid[int(np.argmax(score))])

        # refine with the median of pairs near that period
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
            # octave jump: almost always a detection error, requires strong evidence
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
