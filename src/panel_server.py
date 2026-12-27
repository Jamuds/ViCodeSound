"""Web control panel (standard library only). Opens in the browser: in another window/screen of the PC
or, with lan: true, from a phone on the same network. Every launch generates a key (?k=...) for access."""
import json, threading, socket, secrets, logging, sys
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
log = logging.getLogger("panel")

def lan_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.connect(("10.255.255.255", 1)); ip = s.getsockname()[0]; s.close(); return ip
    except Exception: return "127.0.0.1"

class _QuietServer(ThreadingHTTPServer):
    """The browser closes keep-alive connections at its own pace; that is not a panel error."""
    def handle_error(self, request, client_address):
        if isinstance(sys.exc_info()[1], (ConnectionResetError, ConnectionAbortedError, BrokenPipeError)):
            return
        super().handle_error(request, client_address)

class PanelServer(threading.Thread):
    def __init__(self, getstate, handle, port=8765, lan=False, token="", thumbs=None):
        super().__init__(daemon=True)
        self.token, self.srv, self.url = token or secrets.token_hex(4), None, ""
        tok = self.token
        thumbnails = thumbs or {}
        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"          # keep-alive: the panel makes 15 requests/s
            def log_message(s, *a): pass
            def _ok(s): return parse_qs(urlparse(s.path).query).get("k", [""])[0] == tok
            def _send(s, code, body, ctype="application/json"):
                s.send_response(code); s.send_header("Content-Type", ctype + "; charset=utf-8"); s.send_header("Cache-Control", "no-store")
                s.send_header("Content-Length", str(len(body))); s.end_headers(); s.wfile.write(body)
            def do_GET(s):
                if not s._ok(): return s._send(403, b"access denied", "text/plain")
                path = urlparse(s.path).path
                if path == "/state":
                    try: s._send(200, json.dumps(getstate()).encode())
                    except Exception: s._send(200, b"{}")
                elif path == "/": s._send(200, PAGE.encode(), "text/html")
                elif path.startswith("/thumb/"):
                    try: index = int(path.rsplit("/", 1)[1])
                    except ValueError: index = -1
                    data = thumbnails.get(index)
                    if data: s._send(200, data, "image/jpeg")
                    else: s._send(404, b"no thumbnail", "text/plain")
                else: s._send(404, b"not found", "text/plain")
            def do_POST(s):
                if not s._ok(): return s._send(403, b"access denied", "text/plain")
                try:
                    length = int(s.headers.get("Content-Length", 0))
                    if length > 4096: return s._send(413, b'{"ok":false}')
                    handle(json.loads(s.rfile.read(length) or b"{}")); s._send(200, b'{"ok":true}')
                except Exception as e: log.warning("invalid command: %s", e); s._send(400, b'{"ok":false}')
        try:
            self.srv = _QuietServer(("0.0.0.0" if lan else "127.0.0.1", port), H)
            self.url = f"http://{lan_ip() if lan else 'localhost'}:{port}/?k={self.token}"
            log.info("Control panel: %s%s", self.url, "  (visible on the local network)" if lan else "")
        except OSError as e: log.warning("Web panel disabled (port %d unavailable: %s)", port, e)
    def run(self):
        if not self.srv: return
        try: self.srv.serve_forever()
        except Exception: log.debug("Panel stopped", exc_info=True)

    def stop(self):
        """Release the port on exit (run.bat restarts the program immediately)."""
        if not self.srv: return
        try: self.srv.shutdown()
        except Exception: pass
        try: self.srv.server_close()
        except Exception: pass

PAGE = r'''<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>ViCodeSound control</title><style>
body{margin:0 auto;max-width:760px;background:#0b0b10;color:#f2f2f5;font:14px system-ui,sans-serif;padding:10px}
h4{margin:14px 0 6px;font-size:11px;letter-spacing:.08em;text-transform:uppercase;opacity:.6}
.row{display:flex;flex-wrap:wrap;gap:6px}
button{flex:1 1 90px;min-height:42px;border-radius:10px;border:1px solid #33333f;background:#16161d;color:#f2f2f5;font:inherit;touch-action:manipulation}
button.on{background:#ff2a3d;border-color:#ff2a3d}
label{display:flex;align-items:center;gap:8px;margin:5px 0}label span{width:104px}label input{flex:1}label b{width:44px;text-align:right;font-weight:400;opacity:.7}
#top{font:600 15px ui-monospace,monospace;display:flex;flex-wrap:wrap;gap:2px 14px}#st{opacity:.7}
canvas{width:100%;height:72px;background:#000;border-radius:8px;margin-top:8px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(112px,1fr));gap:8px;margin:6px 0 4px}
.tile{position:relative;flex:none;border-radius:10px;overflow:hidden;border:2px solid #2a2a33;background:#101016;cursor:pointer;user-select:none}
.tile img{display:block;width:100%;aspect-ratio:16/9;object-fit:cover}
.tile span{position:absolute;left:0;right:0;bottom:0;padding:3px 6px;font:600 10px system-ui;background:linear-gradient(transparent,rgba(0,0,0,.88));white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.tile .ck{position:absolute;top:4px;right:4px;width:18px;height:18px;border-radius:9px;background:#ff2a3d;color:#fff;font:700 12px/18px system-ui;text-align:center;display:none}
.tile.on{border-color:#ff2a3d}.tile.on .ck{display:block}
.tile.off img{opacity:.32;filter:grayscale(1)}
#scCount{opacity:.55;text-transform:none;letter-spacing:0}
</style></head><body>
<div id="top"></div><canvas id="cv" width="600" height="72"></canvas><div id="ui"></div>
<script>
const K=new URLSearchParams(location.search).get("k")||"",$=s=>document.querySelector(s);
const SL=[["intensity","Intensity",0,2,.05],["speed","Speed",0,3,.05],["glitch","Glitch",0,1.5,.05],["feedback","Trails",0,.95,.01],["chroma","Chroma",0,3,.05],["expo","Exposure",.3,3,.05],["hue","Hue",0,1,.01],["spin","Spin",0,2,.05],["zoomk","Zoom kick",0,3,.05],["bsync","Beat pulse",0,1,.05],["smooth","Smooth",.3,.95,.01],["gain_all","Master sens.",.2,2.5,.05]];
const BN=["Sub","Lows","Low-mid","Mids","High-mid","Highs"],COL=["#ff2840","#ff7a22","#fff5eb","#00e6ff","#2884ff","#ffffff"];
const send=o=>fetch("/cmd?k="+K,{method:"POST",body:JSON.stringify(o)}).catch(()=>{});
let S=null,built=false;
function build(){built=true;
 const A=S.audio||{},D=A.devices||{inputs:[],loopbacks:[]},src=A.source||"mic",devs=src==="loopback"?D.loopbacks:D.inputs;
 $("#ui").innerHTML=`<h4>Scenes <span id="scCount"></span></h4><div class="grid" id="scenes"></div>
 <h4>Audio · live source</h4><div class="row"><button id="srcMic" data-src="mic">Microphone</button><button id="srcLoop" data-src="loopback">Windows Loopback</button><button id="srcInput" data-src="input">Line in</button></div>
 <label><span>Device</span><select id="audioDevice" style="flex:1;min-height:38px;background:#16161d;color:#f2f2f5;border:1px solid #33333f;border-radius:8px"></select></label><div class="row"><button id="refreshAudio">Refresh devices</button></div>
 <div id="audioStatus" style="opacity:.7;font-size:12px;margin:4px 0 10px"></div>
 <h4>Video + audio recording</h4><div class="row"><button data-rec="toggle" id="recordBtn">● Start recording</button><button data-open-rec="1">Open folder</button></div><div id="recordStatus" style="opacity:.75;font-size:12px;margin:5px 0 12px">Ready to record · MP4</div>
 <h4>Effects (hold)</h4><div class="row"><button data-h="hold_flash">Flash</button><button data-h="hold_strobe">Strobe</button><button data-h="hold_invert">Invert</button><button data-h="hold_pixelate">Pixelate</button></div>
<h4>Switches</h4><div class="row"><button data-t="mirror">Mirror</button><button data-t="autopilot">Autopilot</button><button data-t="freeze">Freeze</button><button data-t="blackout">Blackout</button></div>
<h4>Rhythm</h4><div class="row"><button data-a="mark_phrase">Mark phrase start</button><button data-a="cycle_sync">Phrase length</button><button data-a="cycle_quant">Quantize</button><button data-a="cycle_pulse">Pulse</button><button data-a="cycle_logo">Logo</button></div>
<h4>Presets</h4><div class="row">${S.presets.map(p=>`<button data-p="${p}">${p}</button>`).join("")}</div>
<h4>Controls</h4>${SL.map(([k,l,a,b,s])=>`<label><span>${l}</span><input type="range" data-k="${k}" min="${a}" max="${b}" step="${s}"><b></b></label>`).join("")}
<h4>Band sensitivity</h4>${BN.map((n,i)=>`<label><span>${n}</span><input type="range" data-g="${i}" min="0" max="2.5" step="0.05"><b></b></label>`).join("")}`;
 $("#ui").addEventListener("click",e=>{const b=e.target.closest("button,[data-scene]");if(!b)return;const d=b.dataset;
  if(d.scene!==undefined){const i=+d.scene;send({t:"scene",i,v:!((S.scenes||[]).includes(i))})}
  else if(d.m!==undefined)send({t:"mode",v:+d.m});else if(d.t)send({t:"toggle",n:d.t});else if(d.a)send({t:"action",n:d.a});else if(d.p)send({t:"preset",v:d.p});else if(d.rec)send({t:"record",action:d.rec});else if(d.openRec!==undefined)send({t:"action",n:"open_recordings"})});
 document.querySelectorAll("[data-h]").forEach(b=>{const n=b.dataset.h,on=e=>{e.preventDefault();send({t:"hold",n,v:true})},off=()=>send({t:"hold",n,v:false});
  b.addEventListener("pointerdown",on);["pointerup","pointercancel","pointerleave"].forEach(ev=>b.addEventListener(ev,off))});
 document.querySelectorAll("[data-k]").forEach(i=>i.addEventListener("input",()=>send({t:"set",k:i.dataset.k,v:+i.value})));
 document.querySelectorAll("[data-src]").forEach(b=>b.addEventListener("click",()=>send({t:"audio",source:b.dataset.src,device:null})));
 $("#audioDevice").addEventListener("change",e=>send({t:"audio",source:(S.audio||{}).source||"mic",device:e.target.value||null}));
 $("#refreshAudio").addEventListener("click",()=>send({t:"audio_refresh"}));
 document.querySelectorAll("[data-g]").forEach(i=>i.addEventListener("input",()=>send({t:"gain",i:+i.dataset.g,v:+i.value})))}
function render(){const s=S,sy=s.sync;
 const grid=$("#scenes");
 if(grid&&s.modes){const on=new Set(s.scenes||[]);const html=s.modes.map((n,i)=>`<div class="tile ${on.has(i)?"on":"off"}" data-scene="${i}"><img src="/thumb/${i}?k=${K}" alt="" loading="lazy"><b class="ck">✓</b><span>${n}</span></div>`).join("");if(grid.dataset.html!==html){grid.innerHTML=html;grid.dataset.html=html}
  const cnt=$("#scCount");if(cnt)cnt.textContent=`${on.size}/${s.modes.length} active`;}
 const A=s.audio||{},D=A.devices||{inputs:[],loopbacks:[]},src=A.source||"mic",devs=src==="loopback"?D.loopbacks:D.inputs,sel=$("#audioDevice");
 if(sel){const wanted=A.device||"";const options=[`<option value="">Default</option>`,...devs.map(n=>`<option value="${n.replaceAll('"','&quot;')}">${n}</option>`)];const html=options.join("");if(sel.dataset.source!==src||sel.dataset.options!==html){sel.innerHTML=html;sel.dataset.source=src;sel.dataset.options=html}sel.value=devs.includes(wanted)?wanted:"";}
 document.querySelectorAll("[data-src]").forEach(b=>b.classList.toggle("on",b.dataset.src===src));
 const ast=$("#audioStatus");if(ast)ast.textContent=`${A.active||"Looking for a device…"}${A.error?" · "+A.error:""}`;
 const R=s.recording||{},rb=$("#recordBtn"),rs=$("#recordStatus");
 if(rb){rb.textContent=R.saving?"… saving MP4":(R.starting?"… preparing recording":(R.active?"■ Stop and save MP4":"● Start recording"));rb.classList.toggle("on",!!R.active);rb.disabled=!!(R.saving||R.starting)}
 if(rs){const sec=Math.floor(R.elapsed||0),clock=String(Math.floor(sec/60)).padStart(2,"0")+":"+String(sec%60).padStart(2,"0");rs.textContent=R.saving?`Saving ${R.path}…`:(R.active?`● REC ${clock} · Stereo audio + video`:(R.error?`Error: ${R.error}`:(R.path?`Last file: ${R.path}`:"Ready to record · MP4 · 30 FPS")))}
 $("#top").innerHTML=`<span>${s.bpm?s.bpm.toFixed(1):"--"} BPM</span><span>${(s.modes||[])[s.mode]||""}</span><span>${s.fps} FPS</span><span>${s.preset}</span><span>${sy?`beat ${sy.pos+1}/${sy.n}`:"no tempo"}</span><span id="st">${R.active?"● REC":""} ${s.silent?"NO AUDIO":"audio ok"} · ${s.midi?"MIDI ok":"no MIDI"}</span>`;
 const c=$("#cv"),x=c.getContext("2d"),w=c.width,h=c.height;x.clearRect(0,0,w,h);
 for(let i=0;i<6;i++){const bw=w/7.5,bx=8+i*(bw+10);x.fillStyle=COL[i];x.fillRect(bx,h-6-s.b[i]*(h-14),bw,s.b[i]*(h-14));x.fillStyle="#fff";x.fillRect(bx,h-8-s.pk[i]*(h-14),bw,2)}
 x.fillStyle="#fff";x.fillRect(0,h-4,Math.min(1,s.kick)*w,4);
 document.querySelectorAll("[data-t]").forEach(b=>b.classList.toggle("on",!!s.flags[b.dataset.t]));
 document.querySelectorAll("[data-k]").forEach(i=>{if(document.activeElement!==i){i.value=s.p[i.dataset.k];}i.nextElementSibling.textContent=(+s.p[i.dataset.k]).toFixed(2)});
 document.querySelectorAll("[data-g]").forEach(i=>{const v=s.g[+i.dataset.g];if(document.activeElement!==i)i.value=v;i.nextElementSibling.textContent=(+v).toFixed(2)})}
async function poll(){try{const r=await fetch("/state?k="+K);if(r.status===403){$("#top").textContent="Wrong key: open the full link shown in the console.";return}
  const j=await r.json();if(j.p){S=j;if(!built)build();render()}}catch(e){$("#top").textContent="No connection to the program…"}setTimeout(poll,100)}
poll();
</script></body></html>'''
