"""HUD informativo: se dibuja con pygame.font a una textura y se superpone con alpha. TAB: apagado / info / info+ayuda."""
import numpy as np, pygame, moderngl
MODES = ["Anillos", "Barras radiales", "Caleidoscopio", "Grid 3D", "Metaballs", "Tunel", "Laseres", "Particulas", "Organico", "Poligonos"]
BAND = ["SUB", "BAJOS", "MED-BAJ", "MEDIOS", "MED-AGU", "AGUDOS"]
COL = [(255, 40, 60), (255, 110, 30), (255, 245, 235), (0, 230, 255), (40, 130, 255), (255, 255, 255)]
HELP = ["1-6 modo  ,/. otros modos  F1-F3 preset  R reset  S guardar",
        "Arr/Abj intensidad   Izq/Der velocidad",
        "G/H glitch   E/D estelas   C/V cromatica",
        "N/M suavizado   RePag/AvPag exposicion",
        "F5-F10 elegir banda   +/- sensibilidad banda",
        "Inicio/Fin ganancia global",
        "Esp congelar  B blackout  A autopilot  F pantalla",
        "L learn  TAB info  F12 panel web  Esc salir",
        "T inicio de frase  Y largo frase  Q cuantizar  P pulso  W logo",
        "Z flash  X strobe  I invertir  O pixelar  U espejo",
        "J/K hue   7/8 zoom   9/0 giro   Shift+L aprende efectos"]
VS = "#version 330\nin vec2 pos; uniform vec4 rect; out vec2 uv;\nvoid main(){ uv=pos*.5+.5; gl_Position=vec4(mix(rect.xy,rect.zw,uv),0.,1.); }"
FS = "#version 330\nin vec2 uv; out vec4 f; uniform sampler2D tex;\nvoid main(){ f=texture(tex,uv); }"

class Hud:
    def __init__(self, ctx, quad):
        self.ctx, self.level, self.dirty, self.last, self.tex = ctx, 1, True, 0.0, None
        self.prog = ctx.program(vertex_shader=VS, fragment_shader=FS)
        self.vao = ctx.simple_vertex_array(self.prog, quad, "pos")
    def resize(self, W, H):                              # se adapta a la resolucion (4K incluido)
        self.s = max(1.0, H / 720.0); size = int(15 * self.s)
        self.font = pygame.font.SysFont("consolas,couriernew,lucidaconsole", size)
        self.cw, self.lh = self.font.size("M")[0], int(size * 1.3)
        self.sw, self.sh = int(self.cw * 62) + int(20 * self.s), int(self.lh * 32) + int(20 * self.s)
        self.surf = pygame.Surface((self.sw, self.sh), pygame.SRCALPHA)
        self.layer = pygame.Surface((self.sw, self.sh), pygame.SRCALPHA)
        if self.tex: self.tex.release()
        self.tex = self.ctx.texture((self.sw, self.sh), 4)
        m = 12
        x0, y1 = -1 + 2 * m / W, 1 - 2 * m / H
        self.prog["rect"].value = (x0, y1 - 2 * self.sh / H, x0 + 2 * self.sw / W, y1)
        self.dirty = True
    def render(self, d):
        L, f, lh, sc, cw = self.layer, self.font, self.lh, self.s, self.cw
        L.fill((0, 0, 0, 0)); x0, y = int(10 * sc), int(8 * sc)
        P, red, cyan, yel, grn = d["params"], (255, 70, 80), (0, 220, 255), (255, 220, 60), (90, 255, 120)
        def T(txt, col=(235, 235, 235), x=None): L.blit(f.render(txt, True, col), (x0 if x is None else x, y))
        T(f"ViCodeSound  {d['fps']:.0f} FPS  BPM {d['bpm']:.1f}" + ("  [SIN AUDIO]" if d["silent"] else ""), red if d["silent"] else (255, 255, 255)); y += lh
        T(f"Modo {d['mode'] + 1}/{len(MODES)}: {MODES[d['mode']]}   Preset: {d['preset']}", cyan); y += lh
        fl = (["AUTOPILOT"] if P.get("autopilot") else []) + (["CONGELADO"] if P["freeze"] else []) + ["MIDI OK" if d["midi"] else "sin MIDI"]
        T(" | ".join(fl), yel); y += lh + 4
        if d.get("fx"): T("FX: " + d["fx"], red); y += lh
        sy = d["sync"]
        if sy:
            q = {0: "OFF", 4: "compas", 16: "frase16", 32: "frase32"}.get(sy["quant"], str(sy["quant"]))
            T(f"SYNC {sy['n']}  beat {sy['pos'] + 1:>2}/{sy['n']} [" + "".join("#" if i == sy["pos"] % 4 else "-" for i in range(4)) + f"]  cuant:{q}"
              + (f" -> {MODES[sy['pending']]}" if sy["pending"] is not None else ""), grn)
        else: T("SYNC: esperando tempo (BPM)...", (170, 170, 170))
        y += lh + 4
        bx, bw = x0 + 9 * cw, int(22 * cw)
        def bar(label, v, pk, col, extra, hl=False):
            nonlocal y
            T(label, yel if hl else (200, 200, 200))
            pygame.draw.rect(L, (70, 70, 70, 210), (bx, y + 3, bw, lh - 7))
            pygame.draw.rect(L, col, (bx, y + 3, int(bw * min(1, max(0, v))), lh - 7))
            if pk is not None:
                px = bx + int(bw * min(1, pk)); pygame.draw.line(L, (255, 255, 255), (px, y + 3), (px, y + lh - 5), 2)
            if extra: T(extra, (200, 200, 200), x=bx + bw + cw)
            y += lh
        for i in range(6):
            bar((">" if i == d["sel"] else " ") + BAND[i].ljust(7), d["b"][i], d["pk"][i], COL[i], f"x{P['gains'][i]:.2f}", i == d["sel"])
        bar(" KICK   ", d["kick"], None, (255, 255, 255), "")
        y += 4
        T(f"Intens {P['intensity']:.1f}  Veloc {P['speed']:.1f}  Glitch {P['glitch']:.1f}"); y += lh
        T(f"Estelas {P['feedback']:.2f}  Cromat {P['chroma']:.1f}  Suav {P['smooth']:.2f}"); y += lh
        T(f"Expos {P['expo']:.1f}  Gan.global {P['gain_all']:.2f}"); y += lh
        T(f"Hue {P['hue']:.2f}  Giro {P['spin']:.1f}  Zoom {P['zoomk']:.1f}  Pulso {P['bsync']:.1f}"); y += lh
        if self.level == 2:
            y += 4
            for h in HELP: T(h, (170, 170, 170)); y += lh
        if d["toast"]: T(d["toast"], grn); y += lh
        self.surf.fill((0, 0, 0, 0))
        pygame.draw.rect(self.surf, (0, 0, 0, 175), (0, 0, self.sw, min(self.sh, y + int(6 * sc))), border_radius=int(8 * sc))
        self.surf.blit(L, (0, 0))
    def draw(self, state, now):
        if not self.level: return
        if self.dirty or now - self.last > 0.1:          # refresco ~10 veces/s para no gastar CPU
            self.render(state() if callable(state) else state)   # el estado se arma solo cuando hace falta
            self.tex.write(pygame.image.tostring(self.surf, "RGBA", True)); self.last, self.dirty = now, False
        self.ctx.enable(moderngl.BLEND); self.tex.use(0); self.prog["tex"].value = 0
        self.vao.render(moderngl.TRIANGLE_STRIP); self.ctx.disable(moderngl.BLEND)
