"""Proceso aislado que habla con el puerto MIDI. Si rtmidi/winmm se cae al desconectar el USB,
solo muere este proceso y midi_ctl.py lo reinicia. Protocolo: una linea JSON por evento (stdout)
y por comando (stdin).

En el .exe empaquetado no existe midi_worker.py como archivo: main.py se relanza a si mismo con
`--midi-worker <puerto>` y llama a main(want) desde aqui.
"""
import sys
import os
import re
import json
import time
import queue
import threading
import mido

VIRTUAL = ("microsoft", "through", "wavetable", "loopmidi", "voicemeeter")


def main(want=""):
    def say(*a): print(json.dumps(a), flush=True)
    def base_name(port): return re.sub(r"\s+\d+$", "", port)
    def pick(names):
        if want:
            candidates = [p for p in names if want.lower() in p.lower()]
        else:
            candidates = [p for p in names if not any(v in p.lower() for v in VIRTUAL)]
        return candidates[0] if candidates else None

    q_in = queue.Queue()

    def reader():                      # si el proceso padre muere, stdin se cierra y salimos
        for line in sys.stdin:
            try: q_in.put(json.loads(line))
            except Exception: pass
        os._exit(0)

    if sys.stdin is not None:
        threading.Thread(target=reader, daemon=True).start()

    warned = False
    while True:
        try:
            port = pick(mido.get_input_names())
            if not port:
                if not warned:
                    say("log", "warning", "No hay controladora MIDI. Esperando conexion (teclado/mouse funcionan).")
                    warned = True
                time.sleep(1)
                continue
            warned = False
            base = base_name(port)
            try:
                inp = mido.open_input(port)
            except (OSError, IOError) as exc:
                say("log", "error", f"No se pudo abrir {port} ({exc}). Si usas rekordbox, cierralo para liberar el MIDI.")
                time.sleep(3)
                continue
            out = None
            try:
                outputs = [p for p in mido.get_output_names() if base.lower() in p.lower()]
                out = mido.open_output(outputs[0]) if outputs else None
            except Exception:
                out = None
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
                                    for t, ch, n, v in cmd[1]:
                                        out.send(mido.Message(t, channel=ch, note=n, velocity=v))
                                except Exception:
                                    out = None
                    except queue.Empty:
                        pass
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
        except Exception as exc:
            say("log", "warning", f"MIDI: {exc}. Reintento en 2 s")
            time.sleep(2)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "")
