"""Isolated process that talks to the MIDI port. If rtmidi/winmm crashes when the USB is unplugged,
only this process dies and midi_ctl.py restarts it. Protocol: one JSON line per event (stdout)
and per command (stdin).

In the packaged .exe midi_worker.py does not exist as a file: main.py relaunches itself with
`--midi-worker <port>` and calls main(want) from here.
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

    def reader():                      # if the parent process dies, stdin closes and we exit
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
                    say("log", "warning", "No MIDI controller. Waiting for a connection (keyboard/mouse still work).")
                    warned = True
                time.sleep(1)
                continue
            warned = False
            base = base_name(port)
            try:
                inp = mido.open_input(port)
            except (OSError, IOError) as exc:
                say("log", "error", f"Could not open {port} ({exc}). If you use rekordbox, close it to free the MIDI port.")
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
                    if time.time() - last > 1:                    # still connected?
                        last = time.time()
                        if not any(base.lower() in p.lower() for p in mido.get_input_names()):
                            raise RuntimeError("controller disconnected")
            finally:
                say("closed")
                for pt in (inp, out):
                    try: pt and pt.close()
                    except Exception: pass
        except Exception as exc:
            say("log", "warning", f"MIDI: {exc}. Retrying in 2 s")
            time.sleep(2)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "")
