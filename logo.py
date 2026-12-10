"""Nombre/logo en pantalla con glitch al ritmo del kick: texto (fuente del sistema) y/o imagen PNG con transparencia."""
import os, random, logging
log = logging.getLogger("logo")

def layout(W, H, aspect, size, position):
    """Centro y tamano (px, origen arriba-izquierda) del logo. size = ancho como fraccion de la pantalla."""
    w = W * size; h = w / aspect
    if h > H * 0.8: h = H * 0.8; w = h * aspect
    m = 0.04 * min(W, H); pos = str(position).lower()
    cx = m + w / 2 if "left" in pos else (W - m - w / 2 if "right" in pos else W / 2)
    cy = m + h / 2 if "top" in pos else (H - m - h / 2 if "bottom" in pos else H / 2)
    return cx, cy, w, h

VS = "#version 330\nin vec2 pos; uniform vec4 rect; out vec2 uv;\nvoid main(){ uv=pos*.5+.5; gl_Position=vec4(mix(rect.xy,rect.zw,uv),0.,1.); }"
FS = """#version 330
in vec2 uv; out vec4 f; uniform sampler2D tex; uniform float t,glit,alpha,sep;
float h(vec2 p){ return fract(sin(dot(p,vec2(127.1,311.7)))*43758.5453); }
void main(){ vec2 u=uv; float band=floor(u.y*16.); float r=h(vec2(band,floor(t*30.)));
  if(r>1.-glit*.5) u.x+=(r-.5)*.3*glit;                          // franjas desplazadas
  float o=.012*glit*sep;                                         // separacion RGB (rojo/cian)
  vec4 a=texture(tex,u+vec2(o,0.)), b=texture(tex,u), c=texture(tex,u-vec2(o,0.));
  float al=max(a.a,max(b.a,c.a)); vec3 col=vec3(a.r*a.a,b.g*b.a,c.b*c.a)/max(al,.001);
  float fl=step(1.-.1*glit,h(vec2(floor(t*20.),3.)));            // parpadeo
  f=vec4(col,al*alpha*(1.-.7*fl)); }"""

class Logo:
    def __init__(self, ctx, quad, cfg, base_dir):
        import pygame, moderngl
        self.pg, self.mgl, self.ctx, self.cfg, self.ok, self.tex = pygame, moderngl, ctx, cfg, False, None
        self.prog = ctx.program(vertex_shader=VS, fragment_shader=FS)
        self.vao = ctx.simple_vertex_array(self.prog, quad, "pos")
        parts = []
        img = cfg.get("image")
        if img:
            path = img if os.path.isabs(img) else os.path.join(base_dir, img)
            try: parts.append(pygame.image.load(path))
            except Exception as e: log.warning("No se pudo cargar la imagen del logo %s: %s", path, e)
        txt = cfg.get("text")
        if txt:
            font = pygame.font.SysFont(cfg.get("font", "impact,arialblack,arial"), 200, bold=bool(cfg.get("bold", False)))
            parts.append(font.render(str(txt), True, tuple(cfg.get("color", [255, 255, 255]))))
        if not parts: log.warning("Logo sin texto ni imagen valida; desactivado"); return
        W, H = max(p.get_width() for p in parts), sum(p.get_height() for p in parts)
        surf, y = pygame.Surface((W, H), pygame.SRCALPHA), 0
        for p in parts: surf.blit(p, ((W - p.get_width()) // 2, y)); y += p.get_height()
        if max(W, H) > 2048:                                   # limita el tamano de textura
            k = 2048 / max(W, H); surf = pygame.transform.smoothscale(surf, (int(W * k), int(H * k))); W, H = surf.get_size()
        self.aspect = W / H
        self.tex = ctx.texture((W, H), 4, pygame.image.tostring(surf, "RGBA", True)); self.tex.filter = (moderngl.LINEAR, moderngl.LINEAR)
        self.ok = True; log.info("Logo listo (%dx%d)", W, H)
    def draw(self, now, W, H, glit, alpha):
        if not self.ok or alpha < 0.01: return
        c = self.cfg
        cx, cy, w, h = layout(W, H, self.aspect, float(c.get("size", 0.3)) * (1 + 0.05 * glit), c.get("position", "center"))
        cx += (random.random() - 0.5) * 0.03 * W * glit; cy += (random.random() - 0.5) * 0.01 * H * glit     # temblor con el kick
        x0, x1 = (cx - w / 2) / W * 2 - 1, (cx + w / 2) / W * 2 - 1
        y1, y0 = 1 - (cy - h / 2) / H * 2, 1 - (cy + h / 2) / H * 2
        p = self.prog; p["rect"].value = (x0, y0, x1, y1); p["t"].value = now; p["glit"].value = glit
        p["alpha"].value = alpha; p["sep"].value = float(c.get("split", 1.0)); p["tex"].value = 0
        self.ctx.enable(self.mgl.BLEND); self.tex.use(0); self.vao.render(self.mgl.TRIANGLE_STRIP); self.ctx.disable(self.mgl.BLEND)
