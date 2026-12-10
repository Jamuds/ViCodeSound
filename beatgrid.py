"""Rejilla de beats enganchada a los kicks (tipo PLL): da el indice de beat exacto y la posicion dentro
de frases de 4/8/16/32 beats, aunque el detector pierda o invente algun kick."""
import threading, math

class BeatGrid:
    def __init__(self):
        self.t = None            # instante de un beat conocido (cerca del presente)
        self.n = 0               # indice absoluto de ese beat
        self.period = None       # segundos por beat
        self.anchor = 0          # indice de beat donde empieza la frase (el "uno")
        self.miss = 0            # kicks seguidos fuera de rejilla
        self.lk = threading.Lock()
    def locked(self): return self.t is not None
    def _advance(self, now):     # re-referencia t al ultimo beat para que un cambio de periodo no acumule deriva
        k = math.floor((now - self.t) / self.period)
        self.t += k * self.period; self.n += k
    def onset(self, now, bpm):
        """Llamar en cada kick detectado (bpm = estimado del analizador, 0 si aun no hay)."""
        if bpm <= 0: return
        p = 60.0 / bpm
        with self.lk:
            if self.t is None: self.t, self.period = now, p; return
            self._advance(now)
            self.period += 0.15 * (p - self.period)             # sigue el tempo suavemente
            e = now - self.t
            if e > self.period / 2: e -= self.period            # el kick esta mas cerca del siguiente beat
            if abs(e) < 0.25 * self.period: self.t += 0.3 * e; self.miss = 0   # sobre la rejilla: corrige fase
            else:
                self.miss += 1
                if self.miss >= 8: self.t, self.miss = now, 0     # cambio de fase/tempo: reengancha
    def _idx(self, now):
        k = (now - self.t) / self.period; f = math.floor(k)
        return self.n + f, k - f
    def anchor_here(self, now):
        """Marca el beat mas cercano como 'uno' de la frase (se llama en cada drop o con la tecla T)."""
        with self.lk:
            if self.t is None: return
            i, ph = self._idx(now); self.anchor = i + (1 if ph > 0.5 else 0)
    def drop(self, now):
        """El kick que vuelve tras un breakdown es el 'uno' de la frase: reengancha la rejilla exactamente a el."""
        with self.lk:
            if self.t is None: return
            self.t, self.anchor, self.miss = now, self.n, 0
    def info(self, now):
        with self.lk:
            if self.t is None: return None
            i, ph = self._idx(now); return {"idx": i, "phase": ph, "rel": i - self.anchor}
