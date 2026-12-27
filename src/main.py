"""Hard techno visualizer. Usage: python main.py [--list]  |  Hotkeys in README."""
import ctypes, sys, time, logging, os, shutil, yaml, queue, threading, json
os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")   # without a console (sys.stdout=None) the banner breaks startup
import numpy as np, pygame, moderngl
from audio import AudioCapture, list_audio_devices, _ensure_com
from analyzer import Analyzer
from midi_ctl import Midi, LEARNABLE
from hud import Hud
from logo import Logo
from panel_server import PanelServer
from recording import AVRecorder
import scenes
import webbrowser
from logging.handlers import RotatingFileHandler
try: ctypes.windll.shcore.SetProcessDpiAwareness(2)      # crisp 4K DPI on Windows 11
except Exception: pass


def app_dir():
    """Writable folder: next to the .exe when frozen, project root otherwise (parent of src/)."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def res_dir():
    """Read-only resources: the project root, or the folder extracted by PyInstaller."""
    return getattr(sys, "_MEIPASS", app_dir())


BASE, RES = app_dir(), res_dir()
# All relative paths (config.yaml, logs, profiles, recordings) live next to the program,
# even when it is launched from a shortcut or from another folder.
os.chdir(BASE)
os.makedirs("logs", exist_ok=True)


def bootstrap(rel):
    """First run of the .exe: copy the editable config/logo/profiles next to the executable."""
    dst, src = os.path.join(BASE, rel), os.path.join(RES, rel)
    if os.path.abspath(src) == os.path.abspath(dst) or os.path.exists(dst) or not os.path.exists(src):
        return
    os.makedirs(os.path.dirname(dst) or BASE, exist_ok=True)
    try:
        shutil.copyfile(src, dst)
    except OSError:
        pass


for _asset in ("config.yaml", "logo.png", "profiles/ddj-400.yaml"):
    bootstrap(_asset)

_handlers = [RotatingFileHandler("logs/session.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8")]
if sys.stderr is not None:                                # without a console (--noconsole) there is no stderr
    _handlers.append(logging.StreamHandler())
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s", handlers=_handlers)

if getattr(sys, "frozen", False):
    try:                                                   # console .exe: hide the window on startup
        _console = ctypes.windll.kernel32.GetConsoleWindow()
        if _console:
            ctypes.windll.user32.ShowWindow(_console, 0)
    except Exception:
        pass
import faulthandler; _crash = open("logs/crash.log", "a"); faulthandler.enable(_crash)   # dump on a native fault
if os.environ.get("VCS_TEMPO_DEBUG"):                        # BPM diagnostics in session.log
    logging.getLogger("tempo").setLevel(logging.DEBUG)
try:
    import psutil; PROC = psutil.Process()
except Exception: PROC = None
log = logging.getLogger("main")

def out(msg=""):
    """print that does not break when the .exe is built without a console (sys.stdout is None)."""
    try:
        if sys.stdout is not None: print(msg)
    except Exception:
        pass
NMODES = len(scenes.NAMES)
NBANDS = 6
PARAM_DEFAULTS = dict(intensity=1.0, speed=1.0, glitch=0.5, feedback=0.5, chroma=1.2, smooth=0.7,
                      expo=1.0, sync=16, quant=0, hue=0.0, spin=0.0, zoomk=1.0, bsync=0.7,
                      autopilot=False, mode=0, gain_all=1.0)

def six_gains(values):
    """Always 6 bands: a hand-edited preset must not break the render."""
    out = [1.0] * NBANDS
    try:
        for i, v in enumerate(list(values)[:NBANDS]): out[i] = float(v)
    except (TypeError, ValueError):
        pass
    return out

NUMERIC = ("intensity", "speed", "glitch", "feedback", "chroma", "smooth", "expo",
           "hue", "spin", "zoomk", "bsync", "gain_all")

def normalize_params(p):
    """A hand-edited config.yaml with an odd value must not break the render."""
    for key in NUMERIC:
        try: p[key] = float(p.get(key, PARAM_DEFAULTS[key]))
        except (TypeError, ValueError): p[key] = PARAM_DEFAULTS[key]
    p["gains"] = six_gains(p.get("gains"))
    try: p["mode"] = int(p.get("mode", 0)) % NMODES
    except (TypeError, ValueError): p["mode"] = 0
    try: p["sync"] = max(1, int(p.get("sync", 16)))
    except (TypeError, ValueError): p["sync"] = 16
    try: p["quant"] = max(0, int(p.get("quant", 0)))
    except (TypeError, ValueError): p["quant"] = 0
    return p

def save_config(cfg):
    """Atomic write: if the process dies halfway, config.yaml is not left corrupted."""
    tmp = "config.yaml.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        yaml.safe_dump(cfg, f, sort_keys=False, allow_unicode=True)
    os.replace(tmp, "config.yaml")

def load_state(cfg):
    """Session state kept out of config.yaml (so its comments are preserved):
    audio source/device and enabled scenes."""
    saved_scenes = None
    try:
        with open("state.json", encoding="utf-8") as f:
            data = json.load(f) or {}
        audio = data.get("audio") or {}
        if isinstance(audio, dict): cfg["audio"].update(audio)
        if isinstance(data.get("scenes"), list): saved_scenes = data["scenes"]
    except (OSError, ValueError):
        pass
    return cfg, saved_scenes

def save_state(cfg, enabled):
    tmp = "state.json.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"audio": cfg["audio"], "scenes": sorted(enabled)}, f, ensure_ascii=False, indent=2)
    os.replace(tmp, "state.json")

VERT = """#version 330
in vec2 pos; out vec2 uv;
void main(){ uv=pos*.5+.5; gl_Position=vec4(pos,0,1); }"""

SCENE = """#version 330
in vec2 uv; out vec4 f;
uniform vec2 res; uniform float t,kick,inten,fb,drop,rot,zk,bp,h8,h16,ph,bar,bt; uniform float b[6]; uniform float pk[6];
uniform int ma,mb; uniform float xf; uniform sampler2D prev;
// per-band palette: red, orange, white, cyan, blue, white
const vec3 C[6]=vec3[6](vec3(1,.04,.08),vec3(1,.16,.05),vec3(1,.95,.9),vec3(0,.9,1),vec3(.1,.5,1),vec3(1));
vec3 rings(vec2 p){ float r=length(p); vec3 c=vec3(0);
  for(int i=0;i<6;i++){ float R=.12+.13*float(i)+b[i]*.12+.012*bp*float(i+1); c+=C[i]*(.004+.012*b[i])/(abs(r-R)+.003); }
  return c+C[0]*kick*.05/(r+.05); }
vec3 bars(vec2 p){ float r=length(p), a=atan(p.y,p.x)/6.2832+.5, n=48., id=floor(a*n), q=fract(a*n);
  int bi=int(min(5.,(1.-abs(id/n*2.-1.))*6.)); float h=.15+.5*b[bi]*(.6+.4*sin(id*7.1))*(1.+.25*h16); float ph=.15+.5*pk[bi];
  float w=step(.12,q)*step(q,.88);
  return C[bi]*(step(.15,r)*step(r,h)*w + 1.5*smoothstep(.012,0.,abs(r-ph))*w + .3*.02/(abs(r-h)+.02)); }
vec3 kal(vec2 p){ float a=atan(p.y,p.x), r=length(p); float k=3.+floor(b[2]*6.), s=6.2832/(2.*k);
  a=abs(mod(a+t*.2*(1.+b[2]),s)-s*.5); p=r*vec2(cos(a),sin(a)); vec3 c=vec3(0);
  for(int i=0;i<5;i++){ p=abs(p)-.25-b[1]*.15-kick*.05; float an=t*.3+b[2]+float(i); p=mat2(cos(an),-sin(an),sin(an),cos(an))*p;
    c+=C[i]*(.006+.01*b[i])/(abs(length(p)-.15-.25*b[i])+.004); } return c; }
vec3 grid(vec2 p){ p.y+=.2; if(p.y>-.02) return C[0]*.03/(abs(p.y)+.03)*(.3+kick);
  float z=.4/-p.y; vec2 g=vec2(p.x*z, z+t*2.*(1.+b[0])+bt*.25);
  int bi=int(clamp(abs(g.x)*.7,0.,5.)); vec2 q=abs(fract(g+vec2(0.,b[bi]*.6))-.5);
  float l=.025/(min(q.x,q.y)+.025); return mix(C[3],C[0],b[bi])*l*clamp(1.6/z,0.,1.)*(.4+b[bi]); }
vec3 blobs(vec2 p){ float s=0.; for(int i=0;i<6;i++){ float fi=float(i);
    vec2 c=.45*vec2(cos(t*(.5+fi*.3)+fi),sin(t*(.4+fi*.35)+fi*2.)); vec2 d=p-c; s+=(.012+.05*b[i])/dot(d,d); }
  return mix(C[3],C[0],clamp(s*.25,0.,1.))*(smoothstep(1.,1.3,s)+.15*smoothstep(.2,1.,s)); }
vec3 tunnel(vec2 p){ float a=t*.2+b[2]; p=mat2(cos(a),-sin(a),sin(a),cos(a))*p;
  float r=max(abs(p.x),abs(p.y)); float z=.3/(r+.02)-t*2.*(1.+b[0])-bt*.5;
  int bi=int(mod(floor(z),6.)); float l=.02/(.5-abs(fract(z)-.5)+.02);
  return C[bi]*l*smoothstep(0.,.3,r)*(.4+1.5*b[bi]); }
float h1(float n){ return fract(sin(n*127.1)*43758.5453); }
float h2(vec2 p){ return fract(sin(dot(p,vec2(127.1,311.7)))*43758.5453); }
float vn(vec2 p){ vec2 i=floor(p),f=fract(p); f=f*f*(3.-2.*f);
  return mix(mix(h2(i),h2(i+vec2(1.,0.)),f.x),mix(h2(i+vec2(0.,1.)),h2(i+vec2(1.,1.)),f.x),f.y); }
float fbm(vec2 p){ float v=0.,a=.5; for(int i=0;i<5;i++){ v+=a*vn(p); p=p*2.03+vec2(1.7,9.2); a*=.5; } return v; }
float ngon(vec2 p,float n,float r){ float a=atan(p.y,p.x)+3.1416, s=6.2832/n; return cos(floor(.5+a/s)*s-a)*length(p)-r; }
// 7: lasers crossing the center, one per band
vec3 lasers(vec2 p){ vec3 c=vec3(0.); float r=length(p), a=atan(p.y,p.x);
  for(int i=0;i<6;i++){ float fi=float(i); float base=t*(.15+.1*fi)*(mod(fi,2.)*2.-1.)+fi*1.0472+b[i]*.4+bar*1.0472*(mod(fi,2.)*2.-1.);
    float dist=r*abs(sin(a-base)); float w=.004+.008*b[i];
    c+=C[i]*(w/(dist+w))*(.15+1.1*b[i])*exp(-r*.7); }
  return c+C[0]*kick*.05/(r+.05); }
// 8: particles leaving the center, pushed by each band
vec3 parts(vec2 p){ vec3 c=vec3(0.);
  for(int i=0;i<48;i++){ float fi=float(i); float s=h1(fi), s2=h1(fi+7.3), s3=h1(fi+13.7); int bi=int(mod(fi,6.));
    float life=fract(t*(.12+.25*s)+s2); float ang=6.2832*s3+t*.2*(s-.5);
    float rad=(.04+life*(.8+.7*b[bi]))*(1.+kick*.3+.15*h8); vec2 pos=rad*vec2(cos(ang),sin(ang));
    float sz=.006+.014*b[bi]+.005*s; vec2 d=p-pos;
    c+=C[bi]*sz*sz/(dot(d,d)+sz*sz)*(1.-life)*(.3+b[bi]); }
  return c*1.3; }
// 9: organic shapes (deformed fbm noise) modulated by the spectrum
vec3 organic(vec2 p){ vec2 q=p*(1.6+b[2]); float tt=t*.25;
  vec2 w=vec2(fbm(q+tt+b[0]*1.5),fbm(q-tt+5.2)); float n=fbm(q+2.*w+b[1]*.5);
  float edge=smoothstep(.45,.5,n)-smoothstep(.5,.58,n);
  vec3 col=mix(C[0],C[3],smoothstep(.3,.7,n))*(.15+.6*b[1]+.3*kick);
  return col*smoothstep(.2,.8,n)*1.2+C[2]*edge*(.5+b[4])+C[5]*pow(max(n-.7,0.),2.)*b[5]*3.; }
// 10: concentric polygons spinning in opposite directions
vec3 poly(vec2 p){ vec3 c=vec3(0.);
  for(int i=0;i<6;i++){ float fi=float(i); float an=t*(.2+.1*fi)*(mod(fi,2.)*2.-1.)+b[2]*2.+.15*bp*(mod(fi,2.)*2.-1.);
    vec2 q=mat2(cos(an),-sin(an),sin(an),cos(an))*p;
    float d=ngon(q,3.+mod(fi,3.)+floor(b[1]*3.),.12+.11*fi+b[i]*.1);
    c+=C[i]*(.004+.01*b[i])/(abs(d)+.004); }
  return c*.6+C[2]*kick*.08*step(length(p),.9); }
vec3 sc(int m, vec2 p){ if(m==0) return rings(p); if(m==1) return bars(p); if(m==2) return kal(p); if(m==3) return grid(p); if(m==4) return blobs(p); if(m==5) return tunnel(p); if(m==6) return lasers(p); if(m==7) return parts(p); if(m==8) return organic(p); return poly(p); }
void main(){ vec2 p=(uv-.5)*vec2(res.x/res.y,1.)*2.; p*=1.-.12*zk*kick; float cr=cos(rot), sr=sin(rot); p=mat2(cr,-sr,sr,cr)*p;
  vec3 c=sc(ma,p); if(xf>0.) c=mix(c,sc(mb,p),xf);
  c*=inten*(.6+.8*kick+.5*drop)*(1.+.1*h8);
  vec3 pv=texture(prev,(uv-.5)*(1.-.015*kick-.004)+.5).rgb*fb;  // feedback with zoom = trails
  f=vec4(min(c+pv,4.),1.); }"""

POST = """#version 330
in vec2 uv; out vec4 f;
uniform sampler2D tex; uniform float t,kick,chroma,glitch,expo,hue,inv,flash,mir,pix,asp;
void main(){ vec2 u=uv; if(mir>.5) u.x=.5-abs(u.x-.5); if(pix>0.){ vec2 n=vec2(pix,pix*asp); u=(floor(u*n)+.5)/n; } float band=floor(u.y*24.); float r=fract(sin(band*91.3+floor(t*24.))*43758.5);
  if(r>1.-glitch*.3) u.x+=(r-.5)*.12*glitch;                 // band glitch
  vec2 o=vec2(chroma*(.002+.012*kick)+glitch*.01*step(.8,r),0.);   // chromatic aberration
  vec3 c=vec3(texture(tex,u+o).r,texture(tex,u).g,texture(tex,u-o).b);
  vec3 bl=texture(tex,u,3.).rgb; c+=bl*.5;                     // cheap bloom (mip)
  c=1.-exp(-c*1.3*expo);
  if(abs(hue)>.001){ vec3 q=mat3(.299,.596,.211,.587,-.274,-.523,.114,-.322,.312)*c; float ca=cos(hue*6.2832), sa=sin(hue*6.2832);
    q.yz=mat2(ca,-sa,sa,ca)*q.yz; c=clamp(mat3(1.,1.,1.,.956,-.272,-1.106,.621,-.647,1.703)*q,0.,1.); }   // color rotation (YIQ)
  c=mix(c,1.-c,inv); c*=1.-.5*dot(uv-.5,uv-.5)*2.; c=mix(c,vec3(1.),flash); f=vec4(c,1.); }"""

def U(prog, name, v):
    try:
        if isinstance(v, np.ndarray): prog[name].write(v.astype("f4").tobytes())
        else: prog[name].value = v
    except KeyError: pass

def build_thumbs(ctx, ps, pp, vs, vp, size=(256, 144), frames=5):
    """Scene thumbnails for the web panel gallery. Rendered once at startup
    (256x144, a few milliseconds) and served as JPEG by the panel."""
    import io
    w, h = size
    tex = [ctx.texture((w, h), 4, dtype="f2") for _ in range(2)]
    for t_ in tex: t_.repeat_x = t_.repeat_y = False
    fbos = [ctx.framebuffer([t_]) for t_ in tex]
    out_tex = ctx.texture((w, h), 4, dtype="f2")
    out_fbo = ctx.framebuffer([out_tex])
    b = np.array([0.85, 0.70, 0.55, 0.50, 0.45, 0.35], "f4")
    pk = np.array([0.95, 0.80, 0.65, 0.60, 0.55, 0.45], "f4")
    thumbs = {}
    try:
        for mode in range(NMODES):
            current, drawn = 0, 0
            for frame in range(frames):
                fbos[current].use()
                tex[1 - current].use(0)
                ps["res"].value = (float(w), float(h))
                for name, value in (("t", 4.0 + mode * 0.9 + frame * 0.2), ("kick", 0.8), ("inten", 0.95),
                                    ("fb", 0.5), ("drop", 0.2), ("b", b), ("pk", pk), ("ma", mode), ("mb", mode),
                                    ("xf", 0.0), ("prev", 0), ("rot", 0.35), ("zk", 1.0), ("bp", 0.7),
                                    ("h8", 0.5), ("h16", 0.25), ("ph", 0.12), ("bar", 0.35), ("bt", 1.8)):
                    U(ps, name, value)
                vs.render(moderngl.TRIANGLE_STRIP)
                drawn, current = current, 1 - current
            # same post-process as on screen: without this the thumbnails come out blown out
            out_fbo.use()
            tex[drawn].use(0)
            for name, value in (("tex", 0), ("t", 4.0), ("kick", 0.8), ("chroma", 1.1), ("expo", 1.05),
                                ("hue", 0.0), ("inv", 0.0), ("flash", 0.0), ("mir", 0.0), ("pix", 0.0),
                                ("asp", h / w), ("glitch", 0.1)):
                U(pp, name, value)
            vp.render(moderngl.TRIANGLE_STRIP)
            raw = out_fbo.read(components=3, alignment=1)
            surface = pygame.transform.flip(pygame.image.frombuffer(raw, (w, h), "RGB"), False, True)
            buf = io.BytesIO()
            pygame.image.save(surface, buf, "thumb.jpg")
            thumbs[mode] = buf.getvalue()
    finally:
        for f in fbos: f.release()
        for t_ in tex: t_.release()
        out_fbo.release(); out_tex.release()
        ctx.screen.use()
        ctx.viewport = (0, 0, ctx.screen.size[0], ctx.screen.size[1])
    return thumbs

def main():
    # Development / CI: --hidden opens the context without a visible window and --frames N exits on its own.
    hidden = "--hidden" in sys.argv
    frames_limit = 0
    if "--frames" in sys.argv:
        i = sys.argv.index("--frames")
        if i + 1 < len(sys.argv):
            try: frames_limit = int(sys.argv[i + 1])
            except ValueError: frames_limit = 0
    try:
        with open("config.yaml", encoding="utf-8") as f: cfg = yaml.safe_load(f)
    except FileNotFoundError:
        out("config.yaml not found next to main.py. Restore the configuration file.")
        return 1
    except yaml.YAMLError as exc:
        out("config.yaml has a format error:\n" + str(exc))
        return 1
    if "--list" in sys.argv:
        devices = list_audio_devices(scan=True)
        out("INPUTS / MICROPHONES:")
        for name in devices["inputs"]: out("  " + name)
        out("LOOPBACKS:")
        for name in devices["loopbacks"]: out("  " + name)
        return 0
    cfg.setdefault("window", {})
    cfg.setdefault("audio", {})
    cfg.setdefault("presets", {})
    cfg, saved_scenes = load_state(cfg)
    enabled = set(scenes.normalize(saved_scenes if saved_scenes is not None else range(NMODES)))
    if not cfg["presets"] or cfg.get("active") not in cfg["presets"]:
        out("config.yaml has no valid presets (check 'active' and 'presets').")
        return 1
    names = list(cfg["presets"]); st = {"i": names.index(cfg["active"])}
    params = normalize_params(dict(cfg["presets"][names[st["i"]]]))
    for key, val in PARAM_DEFAULTS.items(): params.setdefault(key, val)
    params.update(freeze=False, blackout=False)
    W, H, FPS = cfg["window"]["w"], cfg["window"]["h"], cfg["window"]["fps"]
    # COM in MTA mode BEFORE SDL initializes its own (SDL uses STA). With the main thread
    # in STA and audio capture in MTA, Windows marshalled calls between apartments when
    # unplugging the DDJ-400 / HDMI and the process died with 0x80040155 inside event.get().
    _ensure_com()
    # Display + fonts only: no mixer or joystick, so their device callbacks are not needed.
    pygame.display.init()
    pygame.font.init()
    try:                                                   # window icon (taskbar / alt-tab)
        _icon = os.path.join(RES, "assets", "icon.png")
        if os.path.exists(_icon):
            pygame.display.set_icon(pygame.image.load(_icon))
    except Exception:
        pass
    flags = pygame.OPENGL | pygame.DOUBLEBUF | pygame.RESIZABLE | (pygame.FULLSCREEN if cfg["window"]["fullscreen"] else 0)
    if hidden: flags |= pygame.HIDDEN
    disp, size = cfg["window"].get("display", 0), ((0, 0) if cfg["window"]["fullscreen"] else (W, H))
    log.info("Displays detected: %d (using display %d)", pygame.display.get_num_displays(), disp)
    try: pygame.display.set_mode(size, flags, vsync=1, display=disp)
    except pygame.error as e:
        log.warning("Display %d unavailable (%s); using 0", disp, e); pygame.display.set_mode(size, flags, vsync=1, display=0)
    W, H = pygame.display.get_window_size()
    pygame.mouse.set_visible(not cfg["window"]["fullscreen"])    # hide the cursor on the projector
    ctx = moderngl.create_context()
    quad = ctx.buffer(np.array([-1, -1, 1, -1, -1, 1, 1, 1], "f4").tobytes())
    ps, pp = ctx.program(VERT, SCENE), ctx.program(VERT, POST)
    vs, vp = ctx.simple_vertex_array(ps, quad, "pos"), ctx.simple_vertex_array(pp, quad, "pos")
    lg = cfg.get("logo") or {}                               # on-screen name/logo (optional, see config.yaml)
    logo = Logo(ctx, quad, lg, BASE) if (lg.get("text") or lg.get("image")) else None
    if logo and not logo.ok: logo = None
    params["logo"] = {"off": 0, "on": 1, "auto": 2}.get(str(lg.get("mode", "auto")).lower(), 2)
    hud = Hud(ctx, quad); hud.resize(W, H); hud.level = 0 if cfg["window"]["fullscreen"] else 1   # in fullscreen (projector) the HUD starts hidden
    thumbs = build_thumbs(ctx, ps, pp, vs, vp)              # thumbnails for the panel gallery
    # render scale (1.0 = full resolution). If lowering it does not improve FPS, it goes back to 1.0;
    # if FPS recover, sharpness comes back on its own.
    base_scale = float(cfg["window"].get("scale", 1.0))
    rs = {"v": base_scale, "base": base_scale, "t": 0.0, "steps": 0, "prev": 0.0, "off": False, "slow": 0}
    def targets(w, h):
        w, h = max(2, int(w * rs["v"])), max(2, int(h * rs["v"]))          # drawn at this resolution and scaled up on screen
        ts = [ctx.texture((w, h), 4, dtype="f2") for _ in range(2)]
        for t_ in ts:
            t_.repeat_x = t_.repeat_y = False
        return ts, [ctx.framebuffer([t_]) for t_ in ts]
    tex, fbo = targets(W, H); cur = 0
    # --- threads: capture -> analysis -> render (queue)
    cap = AudioCapture(cfg["audio"]); cap.start()
    an = Analyzer(cap.q, cfg["audio"], params); an.start()
    rec = {"obj": None, "saving": False, "starting": False, "last_frame": 0.0, "error": "", "last_path": ""}
    record_commands = queue.Queue()
    audio_at_start = dict(cfg["audio"])
    def screen_size():
        """Actual OpenGL drawable size (not the window size): moderngl caches it when
        the context is created and after a resize it must be refreshed or screen.read() lies."""
        return ctx.screen.size
    mode = {"a": scenes.pick(params["mode"], enabled), "b": scenes.pick(params["mode"], enabled), "t0": 0.0}
    scenes_at_start = set(enabled)
    def set_mode(m):
        m = scenes.pick(m, enabled)
        if m != mode["a"] and mode["b"] == mode["a"]: mode["b"], mode["t0"] = m, time.time()
    req = {"m": None}
    def request_mode(m):                                   # manual change: immediate or quantized to the bar/phrase
        m = scenes.pick(m, enabled)
        if params["quant"] and an.grid.locked(): req["m"] = m if m != mode["a"] else None
        else: set_mode(m)
    def scene_pos():
        modes = sorted(enabled)
        return modes.index(mode["a"]) + 1 if mode["a"] in modes else 0
    midi = Midi(params, NMODES, request_mode, cfg.get("midi", {}).get("port", "")); midi.start()
    T, last, lb, lpk, learn_i, last_drop = 0.0, time.time(), np.zeros(6), np.zeros(6), -1, 0
    clock, run = pygame.time.Clock(), True
    frame_i = 0
    stat_t, stat_n, stat_worst, was_silent = time.time(), 0, 0.0, False
    stat_slow, cap_t, fps_t, fps_n = 0, 0.0, time.time(), 0
    t_boot = time.time()
    sel, toast = {"b": 0}, {"t": "", "until": 0.0}
    lg_a = 0.0
    last_cyc = last_qc = None
    def say(msg): toast["t"], toast["until"] = msg, time.time() + 2.0
    def recordings_path():
        rdir = str((cfg.get("recording") or {}).get("dir") or "recordings")
        return rdir if os.path.isabs(rdir) else os.path.join(BASE, rdir)

    def start_recording():
        if rec["starting"] or rec["saving"] or (rec["obj"] and rec["obj"].active):
            return
        rec["starting"] = True
        # Starting ffmpeg (a 100 MB .exe) can take seconds if antivirus scans it:
        # done in a thread so the live picture does not freeze.
        threading.Thread(target=_begin_recording, args=(ctx.screen.size,), daemon=True,
                         name="ViCodeSound-RecStart").start()

    def _begin_recording(size):
        try:
            rcfg = cfg.get("recording") or {}
            recorder = AVRecorder(cap, *size, fps=int(rcfg.get("fps", 30)),
                                  output_dir=recordings_path(), crf=int(rcfg.get("crf", 20)),
                                  preset=str(rcfg.get("preset", "veryfast")),
                                  offset_ms=float(rcfg.get("offset_ms", 0)))
            path = recorder.start()
            rec.update(obj=recorder, last_frame=0.0, error="", last_path=path)
            say("Recording started · REC")
        except Exception as exc:
            rec["error"] = str(exc)
            log.exception("Could not start recording")
            say("Error starting recording: " + str(exc)[:70])
        finally:
            rec["starting"] = False

    def _save_recording(recorder):
        """Closes the encoders in a separate thread: muxing audio+video can take
        seconds and block rendering (5-6 s stalls seen in session.log)."""
        try:
            path = recorder.stop()
            rec["last_path"] = path or rec.get("last_path", "")
            rec["error"] = ""
            say("Video guardado: " + os.path.basename(rec["last_path"]))
        except Exception as exc:
            rec["error"] = str(exc)
            log.exception("Could not finish recording")
            say("Error saving video: " + str(exc)[:70])
        finally:
            rec["obj"], rec["saving"] = None, False

    def stop_recording(block=False):
        recorder = rec.get("obj")
        if not recorder or not recorder.active or rec["saving"]:
            return
        rec["saving"] = True
        rec["obj"] = None                      # the save thread owns it from here
        if block:
            _save_recording(recorder)
        else:
            say("Saving video…")
            threading.Thread(target=_save_recording, args=(recorder,), daemon=True, name="ViCodeSound-Save").start()

    def toggle_recording():
        if rec["saving"] or rec["starting"]:
            return
        if rec["obj"] and rec["obj"].active:
            stop_recording()
        else:
            start_recording()

    def adj(key, d, lo, hi): params[key] = round(min(hi, max(lo, params[key] + d)), 3)
    def adj_band(d): g = params["gains"]; g[sel["b"]] = round(min(2.5, max(0, g[sel["b"]] + d)), 3)
    flag = {"resync": False}
    fx = {"hold_flash": False, "hold_strobe": False, "hold_invert": False, "hold_pixelate": False, "mirror": False, "flash_v": 0.0, "rot": 0.0}
    jog, jog_gain, jog_sign = {"acc": 0.0, "w": 0.0, "touch": False}, float(cfg.get("jog_gain", 0.12)), (1.0 if cfg.get("jog_invert") else -1.0)
    def hold(name): return lambda p: fx.__setitem__(name, p)
    midi.holds = {n: hold(n) for n in ("hold_flash", "hold_strobe", "hold_invert", "hold_pixelate")}   # "hold" buttons
    midi.holds["hold_jogtouch"] = lambda p: jog.__setitem__("touch", bool(p))     # jog touched
    midi.jog_cb = lambda d: jog.__setitem__("acc", jog["acc"] + d)               # jog spin
    def mark_phrase(): an.grid.anchor_here(time.time()); flag["resync"] = True; say("Phrase start marked")
    def cycle_sync(): params["sync"] = {8: 16, 16: 32, 32: 64}.get(params["sync"], 8); say(f"Phrase: {params['sync']} beats")
    def cycle_logo():
        if not logo: say("No logo: add the logo section to config.yaml"); return
        params["logo"] = (params["logo"] + 1) % 3; say("Logo: " + ["OFF", "ON", "AUTO (drops)"][params["logo"]])
    def cycle_pulse(): params["bsync"] = {0.0: .4, .4: .7, .7: 1.0}.get(round(params["bsync"], 1), 0.0); say(f"Pulse sync: {params['bsync']:.1f}")
    def cycle_quant(): params["quant"] = {0: 4, 4: 16, 16: 32}.get(params["quant"], 0); req["m"] = None; say(f"Quantize: {params['quant'] or 'OFF'}")
    midi.actions = {                                   # actions assignable to buttons in the MIDI profile
        "mark_phrase": mark_phrase, "cycle_sync": cycle_sync, "cycle_quant": cycle_quant, "cycle_pulse": cycle_pulse, "cycle_logo": cycle_logo,
        "next_mode": lambda: request_mode(scenes.next_from(mode["a"], enabled, 1)),
        "prev_mode": lambda: request_mode(scenes.next_from(mode["a"], enabled, -1)),
        "toggle_blackout": lambda: params.update(blackout=not params["blackout"]),
        "toggle_freeze": lambda: params.update(freeze=not params["freeze"]),
        "toggle_autopilot": lambda: params.update(autopilot=not params.get("autopilot")),
        "toggle_mirror": lambda: fx.update(mirror=not fx["mirror"])}
    # --- web control panel (another window, another screen or a phone)
    PKEYS = ("intensity", "speed", "glitch", "feedback", "chroma", "smooth", "expo", "hue", "spin", "zoomk", "bsync", "gain_all")
    LIM = {"intensity": (0, 2), "speed": (0, 3), "glitch": (0, 1.5), "feedback": (0, .95), "chroma": (0, 3), "smooth": (.3, .95),
           "expo": (.3, 3), "hue": (0, 1), "spin": (0, 2), "zoomk": (0, 3), "bsync": (0, 1), "gain_all": (.2, 2.5)}
    audio_devices = list_audio_devices(scan=True)
    snap, snap_t = {"presets": names, "audio": {"devices": audio_devices}}, 0.0
    def apply_preset(nm):
        cfg["presets"][nm]["gains"] = six_gains(cfg["presets"][nm].get("gains"))
        merged = dict(cfg["presets"][nm])
        params.update(merged); normalize_params(params)
        for key, val in PARAM_DEFAULTS.items(): params.setdefault(key, val)
        set_mode(params["mode"]); st["i"] = names.index(nm); say(f"Preset: {nm}")
    def panel_cmd(c):                                      # panel commands (server thread); validated values only
        t = c.get("t")
        if t == "set" and c.get("k") in LIM: lo, hi = LIM[c["k"]]; params[c["k"]] = round(min(hi, max(lo, float(c["v"]))), 3)
        elif t == "gain" and 0 <= int(c.get("i", -1)) < NBANDS: params["gains"][int(c["i"])] = round(min(2.5, max(0.0, float(c["v"]))), 3)
        elif t == "mode": request_mode(int(c["v"]) % NMODES)
        elif t == "scene":                                  # show/hide a scene in the gallery
            try: i = int(c.get("i", -1))
            except (TypeError, ValueError): i = -1
            if 0 <= i < NMODES:
                if c.get("v"): enabled.add(i)
                elif len(enabled) > 1:                      # at least one always stays visible
                    enabled.discard(i)
                    if mode["a"] == i: set_mode(scenes.next_from(i, enabled, 1))
                save_state(cfg, enabled)
                say(("Scene enabled: " if i in enabled else "Scene hidden: ") + scenes.label(i))
        elif t == "hold" and c.get("n") in ("hold_flash", "hold_strobe", "hold_invert", "hold_pixelate"): fx[c["n"]] = bool(c["v"])
        elif t == "toggle" and c.get("n") in ("freeze", "blackout", "autopilot"): params[c["n"]] = not params.get(c["n"])
        elif t == "toggle" and c.get("n") == "mirror": fx["mirror"] = not fx["mirror"]
        elif t == "action" and c.get("n") == "open_recordings":   # open the recordings folder in Explorer
            try:
                os.makedirs(recordings_path(), exist_ok=True)
                os.startfile(recordings_path())
                say("Recordings folder opened")
            except Exception as exc:
                log.warning("Could not open the recordings folder: %s", exc)
                say("Could not open the folder")
        elif t == "action" and c.get("n") in midi.actions: midi.actions[c["n"]]()
        elif t == "preset" and c.get("v") in cfg["presets"]: apply_preset(c["v"])
        elif t == "audio_refresh":
            cap.request_scan(); say("Looking for audio devices…")
        elif t == "audio" and c.get("source") in ("mic", "loopback", "input"):
            try:
                cap.switch_source(c["source"], c.get("device") or None)
                cfg["audio"].update(cap.get_config())
                say("Audio source: " + c["source"])
            except Exception as exc:
                log.warning("Could not change the audio source: %s", exc)
                say("Error changing audio source")
        elif t == "record" and c.get("action") in ("start", "stop", "toggle"):
            record_commands.put(c["action"])
    pc, panel = cfg.get("panel") or {}, None
    if pc.get("enabled", True):
        panel = PanelServer(lambda: snap, panel_cmd, port=int(pc.get("port", 8765)), lan=bool(pc.get("lan", False)), token=str(pc.get("token", "")), thumbs=thumbs)
        panel.start()
        if pc.get("open", False) and panel.url: webbrowser.open(panel.url)
    while run:
        frame_i += 1
        while True:
            try:
                action = record_commands.get_nowait()
            except queue.Empty:
                break
            if action == "start": start_recording()
            elif action == "stop": stop_recording()
            else: toggle_recording()
        for e in pygame.event.get():
            if e.type == pygame.QUIT: run = False
            elif e.type == pygame.VIDEORESIZE:
                ctx.viewport = (0, 0, e.w, e.h)
                ctx._screen = ctx.detect_framebuffer(0)       # refresh the actual drawable size
                tex, fbo = targets(e.w, e.h); hud.resize(e.w, e.h)
            elif e.type == pygame.KEYDOWN:
                k = e.key
                if k == pygame.K_ESCAPE: run = False
                elif pygame.K_1 <= k <= pygame.K_6:
                    modes = sorted(enabled)                   # 1-6: the first six enabled scenes
                    if k - pygame.K_1 < len(modes): request_mode(modes[k - pygame.K_1])
                elif k == pygame.K_COMMA: request_mode(scenes.next_from(mode["a"], enabled, -1))
                elif k == pygame.K_PERIOD: request_mode(scenes.next_from(mode["a"], enabled, 1))
                elif k in (pygame.K_F1, pygame.K_F2, pygame.K_F3) and k - pygame.K_F1 < len(names):
                    apply_preset(names[k - pygame.K_F1])
                elif k == pygame.K_SPACE: params["freeze"] = not params["freeze"]
                elif k == pygame.K_b: params["blackout"] = not params["blackout"]
                elif k == pygame.K_a: params["autopilot"] = not params.get("autopilot")
                elif k == pygame.K_UP: params["intensity"] = min(2, params["intensity"] + .1)
                elif k == pygame.K_DOWN: params["intensity"] = max(0, params["intensity"] - .1)
                elif k == pygame.K_g: params["glitch"] = min(1.5, params["glitch"] + .1)
                elif k == pygame.K_h: params["glitch"] = max(0, params["glitch"] - .1)
                elif k == pygame.K_RIGHT: adj("speed", .1, 0, 3)
                elif k == pygame.K_LEFT: adj("speed", -.1, 0, 3)
                elif k == pygame.K_e: adj("feedback", .02, 0, .95)
                elif k == pygame.K_d: adj("feedback", -.02, 0, .95)
                elif k == pygame.K_c: adj("chroma", .1, 0, 3)
                elif k == pygame.K_v: adj("chroma", -.1, 0, 3)
                elif k == pygame.K_n: adj("smooth", .02, .3, .95)
                elif k == pygame.K_m: adj("smooth", -.02, .3, .95)
                elif k == pygame.K_PAGEUP: adj("expo", .1, .3, 3)
                elif k == pygame.K_PAGEDOWN: adj("expo", -.1, .3, 3)
                elif k == pygame.K_HOME: adj("gain_all", .1, .2, 2.5)
                elif k == pygame.K_END: adj("gain_all", -.1, .2, 2.5)
                elif pygame.K_F5 <= k <= pygame.K_F10: sel["b"] = k - pygame.K_F5; say(f"Band selected: {sel['b'] + 1}")
                elif k in (pygame.K_PLUS, pygame.K_KP_PLUS, pygame.K_EQUALS): adj_band(.1)
                elif k in (pygame.K_MINUS, pygame.K_KP_MINUS): adj_band(-.1)
                elif k == pygame.K_t: mark_phrase()
                elif k == pygame.K_y: cycle_sync()
                elif k == pygame.K_q: cycle_quant()
                elif k == pygame.K_p: cycle_pulse()
                elif k == pygame.K_w: cycle_logo()
                elif k == pygame.K_u: fx["mirror"] = not fx["mirror"]
                elif k == pygame.K_j: params["hue"] = round((params["hue"] - .05) % 1.0, 3)
                elif k == pygame.K_k: params["hue"] = round((params["hue"] + .05) % 1.0, 3)
                elif k == pygame.K_7: adj("zoomk", -.1, 0, 3)
                elif k == pygame.K_8: adj("zoomk", .1, 0, 3)
                elif k == pygame.K_9: adj("spin", -.1, 0, 2)
                elif k == pygame.K_0: adj("spin", .1, 0, 2)
                elif k == pygame.K_F4: toggle_recording()
                elif k == pygame.K_F11:
                    current = cap.get_config()
                    new_source = "loopback" if current.get("source") == "mic" else "mic"
                    try:
                        cap.switch_source(new_source, None)
                        cfg["audio"].update(source=new_source, device=None)
                        say("Audio: " + ("Windows Loopback" if new_source == "loopback" else "Default microphone"))
                    except Exception as exc:
                        say("Could not change audio: " + str(exc))
                elif k == pygame.K_F12 and panel and panel.url: webbrowser.open(panel.url)
                elif k == pygame.K_TAB: hud.level = (hud.level + 1) % 3; hud.dirty = True
                elif k == pygame.K_r:
                    apply_preset(names[st["i"]]); say("Preset restored")
                elif k == pygame.K_f:
                    pygame.display.toggle_fullscreen()
                elif k == pygame.K_l:                       # MIDI learn: cycles parameters, then move a control
                    jump = LEARNABLE.index("hold_flash")
                    learn_i = jump if (pygame.key.get_mods() & pygame.KMOD_SHIFT) and learn_i < jump else learn_i + 1   # Shift+L: jump to the effects
                    midi.learn = LEARNABLE[learn_i] if learn_i < len(LEARNABLE) else None
                    if midi.learn is None: learn_i = -1
                elif k == pygame.K_s:
                    cfg["presets"][names[st["i"]]].update({x: params[x] for x in ("intensity", "speed", "glitch", "feedback", "chroma", "smooth", "expo", "sync", "quant", "hue", "spin", "zoomk", "bsync")})
                    cfg["presets"][names[st["i"]]]["gains"] = six_gains(params["gains"])
                    save_config(cfg); log.info("Preset saved"); say("Preset saved")
        ws = pygame.display.get_window_size()                 # a single query per frame
        now = time.time(); dt = now - last; last = now
        stat_n += 1; stat_worst = max(stat_worst, dt) if now - t_boot > 8 else 0.0
        if dt > 0.05 and now - t_boot > 8: stat_slow += 1
        fps_n += 1
        if now - fps_t >= 3.0:                               # every 3 s: internal resolution adjustment
            f3 = fps_n / (now - fps_t); fps_t, fps_n = now, 0
            recording = bool(rec.get("obj") and rec["obj"].active)
            if (cfg["window"].get("auto_scale", True) and not rs["off"] and now - t_boot > 12
                    and not recording and not params["blackout"]):
                if f3 < 45:
                    rs["slow"] += 1                      # requires 2 consecutive windows: an isolated spike does not lower sharpness
                else:
                    rs["slow"] = 0
                if rs["slow"] >= 2 and rs["v"] > 0.5 and now - rs["t"] > 9:
                    if rs["steps"] and f3 < rs["prev"] * 1.05:
                        # Lowering the resolution did not raise FPS: the limit is not the GPU. Better sharp
                        # at full resolution than a blurry image with no gain.
                        rs["v"], rs["off"], rs["slow"] = rs["base"], True, 0
                        tex, fbo = targets(*ws)
                        log.info("Lowering the resolution does not improve FPS (CPU/audio bottleneck). Scale restored to %.2f", rs["v"])
                    else:
                        rs["v"], rs["t"], rs["prev"], rs["steps"], rs["slow"] = max(0.5, round(rs["v"] * 0.85, 2)), now, f3, rs["steps"] + 1, 0
                        tex, fbo = targets(*ws)
                        log.info("Render scale -> %.2f (FPS %.0f)", rs["v"], f3)
                elif f3 >= 57 and rs["v"] < rs["base"] and now - rs["t"] > 20:
                    rs["v"], rs["t"] = min(rs["base"], round(rs["v"] / 0.85, 2)), now
                    tex, fbo = targets(*ws)
                    log.info("FPS recovered: render scale -> %.2f", rs["v"])
        if now - stat_t >= 60:                                 # stats every minute -> logs/session.log
            mem = PROC.memory_info().rss / 1e6 if PROC else -1
            log.info("STATS fps=%.1f worst_frame=%.0fms slow_frames=%d mem=%.0fMB audio_reconnects=%d bpm=%.0f mode=%d scale=%.2f",
                     stat_n / (now - stat_t), stat_worst * 1000, stat_slow, mem, cap.reconnects, an.bpm, mode["a"] + 1, rs["v"])
            stat_t, stat_n, stat_worst, stat_slow = now, 0, 0.0, 0
        if not an.is_alive():                                  # watchdog
            log.error("Analyzer died; restarting"); an = Analyzer(cap.q, cfg["audio"], params); an.start()
        silent = now - cap.last_data > 3
        if silent != was_silent:
            log.warning("NO AUDIO (check the device)" if silent else "Audio recovered"); was_silent = silent
        if not params["freeze"]:
            T += dt * params["speed"]; lb, lpk = an.b.copy(), an.pk.copy()
        kick = an.kick; drop = max(0.0, 1 - (now - an.drop_t) / 1.5)
        gi = an.grid.info(now)                               # beat grid (None until tempo is detected)
        bp = h8 = h16 = bph = bar = bt = 0.0                 # beat-synced pulses (0 without tempo or audio)
        if gi and params["bsync"] > 0 and not was_silent:
            bph, r_ = gi["phase"], gi["rel"]
            bp, h8, h16 = float(np.exp(-bph * 6)), float(np.exp(-((bph * 2) % 1) * 7)), float(np.exp(-((bph * 4) % 1) * 8))
            bar, bt = ((r_ % 4) + bph) / 4, (r_ % 96) + bph * bph * (3 - 2 * bph)
            kick = max(kick, bp * params["bsync"])           # if the detector misses a kick, the grid covers it
        if now - snap_t > 0.066:                             # snapshot for the panel (~15 times/s)
            snap_t = now
            snap.update(bpm=round(float(an.bpm), 1), fps=int(clock.get_fps()), mode=mode["a"], preset=names[st["i"]],
                        modes=scenes.NAMES, scenes=sorted(enabled),
                        mode_pos=scene_pos(),
                        b=[round(float(x), 3) for x in lb], pk=[round(float(x), 3) for x in lpk], kick=round(float(kick), 3),
                        p={k: float(params[k]) for k in PKEYS}, g=[round(float(x), 2) for x in params["gains"]],
                        sync=(dict(pos=int(gi["rel"] % params["sync"]), n=int(params["sync"])) if gi else None),
                        flags=dict(blackout=bool(params["blackout"]), freeze=bool(params["freeze"]), autopilot=bool(params.get("autopilot")), mirror=bool(fx["mirror"])),
                        silent=bool(was_silent), midi=bool(midi.connected),
                        recording=dict(active=bool(rec.get("obj") and rec["obj"].active),
                                       saving=bool(rec.get("saving")), starting=bool(rec.get("starting")),
                                       elapsed=round(rec["obj"].elapsed, 1) if rec.get("obj") and rec["obj"].active else 0.0,
                                       error=rec.get("error", ""), path=rec.get("last_path", "")),
                        audio=dict(cap.get_config(), active=cap.active_device, error=cap.last_error, devices=list_audio_devices()))
        if flag["resync"]: last_cyc = last_qc = None; flag["resync"] = False   # phrase marked by hand: do not change mode because of it
        if an.drop_n != last_drop:                           # drop = phrase start
            last_drop = an.drop_n; last_cyc = last_qc = None
            if params.get("autopilot"): set_mode(scenes.next_from(mode["a"], enabled, 1))
        if gi:
            cyc = gi["rel"] // params["sync"]
            if params.get("autopilot") and last_cyc is not None and cyc != last_cyc:
                set_mode(scenes.next_from(mode["a"], enabled, 1))   # auto-pilot: changes every exact 8/16/32/64 beats
            last_cyc = cyc
            qc = gi["rel"] // params["quant"] if params["quant"] else None
            if req["m"] is not None and qc is not None and last_qc is not None and qc != last_qc:
                set_mode(req["m"]); req["m"] = None          # quantized manual change
            last_qc = qc
        xf = 0.0
        if mode["b"] != mode["a"]:
            xf = min(1.0, (now - mode["t0"]) / min(0.4, max(0.12, 0.5 * (an.grid.period or 0.8))))   # short transition (<= half a beat)
            if xf >= 1: mode["a"] = mode["b"]; xf = 0.0; midi.led(mode["a"])
        keys = pygame.key.get_pressed()                      # "hold" effects: keyboard or MIDI button
        if fx["hold_flash"] or keys[pygame.K_z]: fx["flash_v"] = 1.0
        else: fx["flash_v"] = max(0.0, fx["flash_v"] - dt * 7)          # the flash fades quickly on release
        strobe_on = fx["hold_strobe"] or keys[pygame.K_x]
        pulse = 0.0
        if strobe_on:                                        # eighth-note strobe, locked to the beat grid
            ph = ((gi["phase"] * 2) % 1.0) if gi else (now * 8) % 1.0
            pulse = 1.0 if ph < 0.18 else 0.0
        flash_v = max(fx["flash_v"], pulse)
        inv_v = 1.0 if (fx["hold_invert"] or keys[pygame.K_i]) else 0.0
        pix_v = 48.0 if (fx["hold_pixelate"] or keys[pygame.K_o]) else 0.0
        mir_v = 1.0 if fx["mirror"] else 0.0
        acc, jog["acc"] = jog_sign * jog["acc"], 0.0
        if jog["touch"]:                                     # jog touched: se detiene el giro; mover el jog rota la imagen (scratch)
            jog["w"] *= float(np.exp(-12 * dt)); fx["rot"] += acc * 0.02
        elif not params["freeze"]:                           # global spin (sub-bass) + jog impulse that decays by itself
            jog["w"] = max(-8.0, min(8.0, jog["w"] + acc * jog_gain)) * float(np.exp(-dt / 1.2))
            fx["rot"] += dt * (params["spin"] * (0.2 + 1.5 * lb[0]) + jog["w"])
        if params["blackout"]: ctx.screen.use(); ctx.clear(0, 0, 0)
        else:
            w, h = tex[0].size
            fbo[cur].use(); tex[1 - cur].use(0)
            ps["res"].value = (float(w), float(h))
            for n_, v in (("t", T), ("kick", kick), ("inten", params["intensity"]),
                          ("fb", params["feedback"]), ("drop", drop), ("b", lb), ("pk", lpk), ("ma", mode["a"]),
                          ("mb", mode["b"]), ("xf", xf), ("prev", 0), ("rot", fx["rot"]), ("zk", params["zoomk"]), ("bp", bp), ("h8", h8), ("h16", h16), ("ph", bph), ("bar", bar), ("bt", bt)):
                U(ps, n_, v)
            vs.render(moderngl.TRIANGLE_STRIP)
            ctx.screen.use(); tex[cur].use(0)
            for n_, v in (("tex", 0), ("t", T), ("kick", kick), ("chroma", params["chroma"]), ("expo", params["expo"]), ("hue", params["hue"]), ("inv", inv_v), ("flash", flash_v),
                          ("mir", mir_v), ("pix", pix_v), ("asp", ws[1] / max(1, ws[0])),
                          ("glitch", params["glitch"] * (0.25 + 0.75 * max(drop, kick ** 4)))): U(pp, n_, v)
            vp.render(moderngl.TRIANGLE_STRIP); cur = 1 - cur
            if logo:                                         # name/logo: always visible (ON) or on drops and every 32 beats (AUTO)
                show = params["logo"] == 1 or (params["logo"] == 2 and (now - an.drop_t < 6 or bool(gi and gi["rel"] % 32 < 4)))
                lg_a += ((1.0 if show else 0.0) - lg_a) * min(1.0, dt * 8)
                logo.draw(now, ws[0], ws[1], min(1.0, 0.12 + 0.9 * max(kick ** 3, drop)), lg_a * float(lg.get("opacity", 1.0)))
            if hud.level:
                # The state is built only when the HUD actually redraws (~10/s), not 60 times/s.
                hud.draw(lambda: dict(fps=clock.get_fps(), bpm=an.bpm, mode=mode["a"], preset=names[st["i"]], params=params,
                              nmodes=len(enabled), mode_pos=scene_pos(),
                              b=lb, pk=lpk, kick=kick, sel=sel["b"], silent=was_silent, midi=midi.connected,
                              toast=toast["t"] if now < toast["until"] else "",
                              fx=" ".join(n for n, on in (("FLASH", flash_v > 0 and not pulse), ("STROBE", strobe_on), ("INVERT", inv_v > 0), ("PIXEL", pix_v > 0), ("MIRROR", mir_v > 0)) if on),
                              sync=(dict(pos=gi["rel"] % params["sync"], n=params["sync"], quant=params["quant"], pending=req["m"]) if gi else None)), now)
        # Final framebuffer capture (post-process + logo + HUD), at the recording rate.
        recorder = rec.get("obj")
        if recorder and recorder.active and time.monotonic() - rec["last_frame"] >= (1.0 / recorder.fps):
            try:
                rw, rh = ctx.screen.size
                if (rw - rw % 2, rh - rh % 2) != (recorder.width, recorder.height):
                    ctx._screen = ctx.detect_framebuffer(0)   # the drawable may have changed without an event
                    rw, rh = ctx.screen.size
                if (rw - rw % 2, rh - rh % 2) != (recorder.width, recorder.height):
                    rec["error"] = "Screen resolution changed during recording."
                    stop_recording()
                else:
                    ts = time.monotonic()                        # frame timestamp, before reading it
                    raw = ctx.screen.read(components=3, alignment=1)
                    frame = np.frombuffer(raw, dtype=np.uint8).reshape(rh, rw, 3)[::-1]
                    frame = frame[:recorder.height, :recorder.width]   # crop to even dimensions
                    recorder.push_frame(ts, frame.tobytes())      # single copy
                    rec["last_frame"] = time.monotonic()
            except Exception as exc:
                rec["error"] = f"Could not capture a frame: {exc}"
                log.exception(rec["error"])
                stop_recording()
        pygame.display.flip(); clock.tick(FPS)
        if frames_limit and frame_i >= frames_limit: run = False
        if now - cap_t > 0.5:
            cap_t = now
            rec_label = " | ● REC" if rec.get("obj") and rec["obj"].active else (" | saving…" if rec["saving"] else "")
            pygame.display.set_caption(f"{'[NO AUDIO] ' if was_silent else ''}ViCodeSound | {clock.get_fps():.0f} FPS | BPM {an.bpm:.1f} | scene {scene_pos()}/{len(enabled)} | learn: {midi.learn}{rec_label}")
    if rec["starting"]:                                        # started recording right as it was closing
        deadline = time.time() + 10
        while rec["starting"] and time.time() < deadline:
            time.sleep(0.1)
    if rec["saving"]:                                          # do not lose the MP4 when closing with ESC
        log.info("Waiting for the video to finish saving…")
        deadline = time.time() + 150
        while rec["saving"] and time.time() < deadline:
            time.sleep(0.1)
        if rec["saving"]:
            log.warning("The recording is still saving; the MP4 may need review")
    elif rec.get("obj") and rec["obj"].active:
        stop_recording(block=True)
    try:
        cfg["audio"].update(cap.get_config())
        if cfg["audio"] != audio_at_start or set(enabled) != scenes_at_start: save_state(cfg, enabled)
    except Exception:
        log.exception("Could not save the audio configuration")
    cap.stop(); an.alive = False
    cap.join(timeout=2.0); an.join(timeout=2.0)
    midi.stop()
    if panel: panel.stop()
    pygame.quit()
    return 0

if __name__ == "__main__":
    if "--midi-worker" in sys.argv:
        # The packaged .exe cannot relaunch a .py: it relaunches itself with this flag.
        import midi_worker
        index = sys.argv.index("--midi-worker")
        midi_worker.main(sys.argv[index + 1] if index + 1 < len(sys.argv) else "")
    else:
        sys.exit(main())
