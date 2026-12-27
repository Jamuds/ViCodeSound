"""Kick-locked beat grid (PLL-like): gives the exact beat index and the position inside
4/8/16/32-beat phrases, even when the detector misses or invents a kick."""
import threading, math

class BeatGrid:
    def __init__(self):
        self.t = None            # time of a known beat (near the present)
        self.n = 0               # absolute index of that beat
        self.period = None       # seconds per beat
        self.anchor = 0          # beat index where the phrase starts (the "one")
        self.miss = 0            # consecutive kicks off the grid
        self.lk = threading.Lock()
    def locked(self): return self.t is not None
    def _advance(self, now):     # re-reference t to the last beat so a period change does not accumulate drift
        k = math.floor((now - self.t) / self.period)
        self.t += k * self.period; self.n += k
    def onset(self, now, bpm):
        """Call on every detected kick (bpm = analyzer estimate, 0 if not available yet)."""
        if bpm <= 0: return
        p = 60.0 / bpm
        with self.lk:
            if self.t is None: self.t, self.period = now, p; return
            self._advance(now)
            self.period += 0.15 * (p - self.period)             # follows the tempo smoothly
            e = now - self.t
            if e > self.period / 2: e -= self.period            # the kick is closer to the next beat
            if abs(e) < 0.25 * self.period: self.t += 0.3 * e; self.miss = 0   # on the grid: corrects phase
            else:
                self.miss += 1
                if self.miss >= 8: self.t, self.miss = now, 0     # phase/tempo change: re-lock
    def _idx(self, now):
        k = (now - self.t) / self.period; f = math.floor(k)
        return self.n + f, k - f
    def anchor_here(self, now):
        """Marks the nearest beat as the phrase 'one' (called on every drop or with the T key)."""
        with self.lk:
            if self.t is None: return
            i, ph = self._idx(now); self.anchor = i + (1 if ph > 0.5 else 0)
    def drop(self, now):
        """The kick returning after a breakdown is the phrase 'one': re-locks the grid exactly to it."""
        with self.lk:
            if self.t is None: return
            self.t, self.anchor, self.miss = now, self.n, 0
    def info(self, now):
        with self.lk:
            if self.t is None: return None
            i, ph = self._idx(now); return {"idx": i, "phase": ph, "rel": i - self.anchor}
