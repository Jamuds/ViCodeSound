"""Proceso aislado que habla con el puerto MIDI. Si rtmidi/winmm se cae al desconectar el USB,
solo muere este proceso y midi_ctl.py lo reinicia. Protocolo: una linea JSON por evento (stdout)
y por comando (stdin)."""
import sys, os, re, json, time, queue, threading
import mido
VIRTUAL = ("microsoft", "through", "wavetable", "loopmidi", "voicemeeter")
want = sys.argv[1] if len(sys.argv) > 1 else ""
def say(*a): print(json.dumps(a), flush=True)
def base_name(p): return re.sub(r"\s+\d+$", "", p)
def pick(ins):
    c = [p for p in ins if (want.lower() in p.lower())] if want else [p for p in ins if not any(v in p.lower() for v in VIRTUAL)]
    return c[0] if c else None
q_in = queue.Queue()
def reader():                      # si el proceso padre muere, stdin se cierra y salimos
    for line in sys.stdin:
        try: q_in.put(json.loads(line))
        except Exception: pass
    os._exit(0)
threading.Thread(target=reader, daemon=True).start()
warned = False
while True:
    try:
        port = pick(mido.get_input_names())
        if not port:
            if not warned: say("log", "warning", "No hay controladora MIDI. Esperando conexion (teclado/mouse funcionan)."); warned = True
            time.sleep(1); continue
        warned = False
        base = base_name(port)
        try: inp = mido.open_input(port)
        except (OSError, IOError) as e:
            say("log", "error", f"No se pudo abrir {port} ({e}). Si usas rekordbox, cierralo para liberar el MIDI.")
            time.sleep(3); continue
        out = None
        try:
            o = [p for p in mido.get_output_names() if base.lower() in p.lower()]
            out = mido.open_output(o[0]) if o else None
        except Exception: out = None
        say("open", port, base)
        last = time.time()
        try:
            while True:
                for m in inp.iter_pending():
                    if m.type == "control_change": say("msg", m.type, m.channel, m.control, m.value)
                    elif m.type == "note_on": say("msg", m.type, m.channel, m.note, m.velocity)
                try:
                    while True:
                        cmd = q_in.get_nowait()
                        if cmd[0] == "led" and out:
                            try:
                                for t, ch, n, v in cmd[1]: out.send(mido.Message(t, channel=ch, note=n, velocity=v))
                            except Exception: out = None
                except queue.Empty: pass
                time.sleep(0.002)
                if time.time() - last > 1:                    # sigue conectada?
                    last = time.time()
                    if not any(base.lower() in p.lower() for p in mido.get_input_names()):
                        raise RuntimeError("controladora desconectada")
        finally:
            say("closed")
            for pt in (inp, out):
                try: pt and pt.close()
                except Exception: pass
    except Exception as e:
        say("log", "warning", f"MIDI: {e}. Reintento en 2 s"); time.sleep(2)
