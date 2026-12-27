"""Generic MIDI with profiles (profiles/*.yaml), a learning wizard and optional LEDs.
The MIDI port lives in a separate process (midi_worker.py) so a native crash does not take the program down."""
import threading, time, logging, os, re, sys, json, subprocess, yaml
log = logging.getLogger("midi")
PROFILES = "profiles"
HERE = os.path.dirname(os.path.abspath(__file__))
RANGES = {"intensity": (0, 2), "speed": (0, 3), "glitch": (0, 1.5), "feedback": (0, .95),
          "chroma": (0, 3), "hue": (0, 1), "spin": (0, 2), "zoomk": (0, 3), "gain": (0, 2.5)}
HOLDS = ["hold_flash", "hold_strobe", "hold_invert", "hold_pixelate", "hold_jogtouch"]      # active while the button is held
ACTIONS = ["toggle_mirror", "mark_phrase", "next_mode", "prev_mode", "toggle_blackout", "toggle_freeze", "toggle_autopilot", "cycle_sync", "cycle_quant", "cycle_pulse", "cycle_logo"]
LEARNABLE = ["intensity", "speed", "glitch", "feedback", "chroma", "mode", "gain_all"] + ["hue", "spin", "zoomk", "jog"] + [f"gain{i}" for i in range(6)] + HOLDS + ACTIONS
def slug(s): return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")

class Midi(threading.Thread):
    def __init__(self, params, nmodes, on_mode, port=""):
        super().__init__(daemon=True)
        self.p, self.n, self.on_mode, self.want = params, nmodes, on_mode, (port or "")
        self.map, self.leds, self.learn, self.path, self.base = {}, {}, None, None, ""
        self.proc, self.cur, self.wiz, self.connected = None, None, False, False
        self._stopping = False
        self.jog_cb = lambda d: None                # jog wheel: receives signed steps (+ clockwise, - counterclockwise)
        self.actions, self.holds, self.down = {}, {}, {}          # button actions (registered by main.py) and pressed/released state
    # --- profiles
    def load_profile(self, port):
        os.makedirs(PROFILES, exist_ok=True)
        for f in sorted(os.listdir(PROFILES)):
            if not f.endswith(".yaml"): continue
            path = os.path.join(PROFILES, f)
            d = yaml.safe_load(open(path, encoding="utf-8")) or {}
            if d.get("match") and d["match"].lower() in port.lower():
                self.map = {self._key(k): v for k, v in (d.get("map") or {}).items()}
                self.leds, self.path = d.get("leds") or {}, path
                log.info("Profile loaded: %s (%d controls)", f, len(self.map)); return True
        return False
    @staticmethod
    def _key(k): t, c, n = k.split("|"); return (t, int(c), int(n))
    def save(self):
        self.path = self.path or os.path.join(PROFILES, slug(self.base) + ".yaml")
        d = {"match": self.base, "map": {f"{t}|{c}|{n}": v for (t, c, n), v in self.map.items()}}
        if self.leds: d["leds"] = self.leds
        yaml.safe_dump(d, open(self.path, "w", encoding="utf-8"), sort_keys=False)
    # --- LEDs (never raise errors)
    def send(self, obj):
        try: self.proc.stdin.write(json.dumps(obj) + "\n"); self.proc.stdin.flush()
        except Exception: pass
    def led(self, mode):
        self.cur = mode
        if self.connected and self.leds:
            self.send(["led", [[self.leds.get("type", "note_on"), self.leds["channel"],
                                self.leds["first_note"] + i, 127 if i == mode else 0] for i in range(self.n)]])
    # --- wizard: asks for each parameter (15 s to move it, otherwise skipped)
    def wizard(self):
        log.info("No profile for this controller. WIZARD: move the requested control (15 s or it is skipped).")
        for name in LEARNABLE:
            log.info(">>> Move the control for: %s", name)
            self.learn = name; t0 = time.time()
            while self.learn == name and time.time() - t0 < 15: time.sleep(0.1)
            self.learn = None
        self.save(); self.wiz = False; log.info("Profile saved to %s", self.path)
    # --- MIDI process supervisor
    def _drain_stderr(self, proc):
        """Without this, any trace from the MIDI process was lost and we only saw 'code 1'."""
        try:
            for line in proc.stderr:
                line = line.rstrip()
                if line: log.warning("MIDI worker: %s", line)
        except Exception:
            pass

    def run(self):
        while not self._stopping:
            self.connected = False
            try:
                if getattr(sys, "frozen", False):
                    # packaged .exe: relaunches itself in worker mode
                    cmd = [sys.executable, "--midi-worker", self.want]
                else:
                    cmd = [sys.executable, "-u", os.path.join(HERE, "midi_worker.py"), self.want]
                self.proc = subprocess.Popen(cmd,
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, bufsize=1,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                threading.Thread(target=self._drain_stderr, args=(self.proc,), daemon=True,
                                 name="ViCodeSound-MidiErr").start()
                for line in self.proc.stdout:
                    try: self.on_event(json.loads(line))
                    except Exception as e: log.debug("MIDI event ignored: %s", e)
                code = self.proc.wait()
                if self._stopping:
                    log.info("MIDI stopped")
                    break
                log.warning("MIDI process exited (code %s). Restarting in 2 s", code)
            except Exception as e:
                if self._stopping: break
                log.warning("MIDI: %s. Retrying in 2 s", e)
            time.sleep(2)
    def stop(self):
        """Closes the MIDI child process so the port is not left busy on restart."""
        self._stopping = True
        proc = self.proc
        if proc is None:
            return
        try: proc.stdin.close()
        except Exception: pass
        try: proc.terminate()
        except Exception: pass
        try: proc.wait(timeout=2)
        except Exception: pass

    def on_event(self, ev):
        k = ev[0]
        if k == "log": getattr(log, ev[1])(ev[2])
        elif k == "open":
            self.base, self.connected = ev[2], True
            log.info("MIDI opened: %s", ev[1])
            if not self.load_profile(ev[1]) and not self.wiz:
                self.wiz = True; threading.Thread(target=self.wizard, daemon=True).start()
            if self.cur is not None: self.led(self.cur)
        elif k == "closed":
            self.connected = False; log.warning("Controller disconnected; waiting for reconnection")
        elif k == "msg":
            key, val = (ev[1], ev[2], ev[3]), ev[4] / 127.0
            if self.learn:
                self.map[key] = self.learn; log.info("Learned: %s -> %s", key, self.learn)
                self.save(); self.learn = None; return
            name = self.map.get(key)
            if name == "jog": self.jog_cb(ev[4] - 64)   # relative control: 64 = still, >64 clockwise, <64 counterclockwise
            elif name in self.holds:                  # "hold" button: active on press, off on release
                pressed = ev[4] > 63
                if pressed != self.down.get(key, False):
                    try: self.holds[name](pressed)
                    except Exception as e: log.warning("Action %s failed: %s", name, e)
                    self.down[key] = pressed
            elif name in self.actions:                # button: fires once on press (not on release)
                pressed = ev[4] > 63
                if pressed and not self.down.get(key):
                    try: self.actions[name]()
                    except Exception as e: log.warning("Action %s failed: %s", name, e)
                self.down[key] = pressed
            elif name: self.apply(name, val)
    def apply(self, name, v):
        if name in ("blackout", "freeze", "autopilot"): self.p[name] = v > 0.5     # switches: on when above halfway
        elif name == "mode": self.on_mode(min(self.n - 1, int(v * self.n)))
        elif name.startswith("gain") and name != "gain_all": self.p["gains"][int(name[4:])] = v * 2.5
        else:
            lo, hi = RANGES.get(name, RANGES["gain"]); self.p[name] = lo + v * (hi - lo)
