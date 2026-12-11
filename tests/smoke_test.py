"""Pruebas rápidas de ViCodeSound (sin hardware de audio ni controladora).

Uso:
    python tests/smoke_test.py

Comprueba tempo/rejilla, analizador, grabación MP4 y (si hay OpenGL) que los
shaders compilan y los 10 modos dibujan algo. No abre la ventana principal.
"""
import os
import queue
import sys
import tempfile
import time
import traceback

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.chdir(ROOT)

RESULTS = []


def check(name, fn):
    try:
        detail = fn() or ""
        RESULTS.append((name, True, detail))
        print(f"[ OK ] {name} {detail}")
    except Exception as exc:
        RESULTS.append((name, False, f"{type(exc).__name__}: {exc}"))
        print(f"[FAIL] {name}: {type(exc).__name__}: {exc}")
        traceback.print_exc(limit=3)


def test_tempo_and_grid():
    import random
    from tempo import TempoTracker
    from beatgrid import BeatGrid
    random.seed(7)
    bpm_true = 148.0
    period = 60.0 / bpm_true
    tracker, grid = TempoTracker(120), BeatGrid()
    onsets = []
    for i in range(60):
        t = i * period + random.uniform(-0.006, 0.006)
        onsets.append(t)
        tracker.onset(t)
        grid.onset(t, tracker.bpm or bpm_true)
    assert abs(tracker.bpm - bpm_true) < 2.5, f"BPM {tracker.bpm:.2f} != {bpm_true}"
    assert grid.locked()
    info = grid.info(onsets[-1] + 0.05)
    assert info and 0.0 <= info["phase"] < 1.0
    return f"bpm={tracker.bpm:.1f}"


def test_analyzer():
    from analyzer import Analyzer
    sr, hop, dur = 48000, 512, 8.0
    params = dict(gains=[1.0] * 6, smooth=0.7, gain_all=1.0)
    an = Analyzer(queue.Queue(), dict(samplerate=sr, bpm_min=120), params)
    bpm_true = 145.0
    period = 60.0 / bpm_true
    n = int(sr * dur)
    t = np.arange(n) / sr
    sig = np.zeros(n, "f4")
    for k in range(int(dur * bpm_true / 60.0) + 1):
        i0 = int(k * period * sr)
        m = min(int(0.3 * sr), n - i0)
        if m <= 0:
            continue
        tt = np.arange(m) / sr
        sig[i0:i0 + m] += (0.9 * np.sin(2 * np.pi * 55 * tt) * np.exp(-tt * 13)).astype("f4")
    sig += (0.02 * np.random.randn(n)).astype("f4")
    max_kick = 0.0
    for i in range(0, n - hop + 1, hop):
        an._process(sig[i:i + hop], (i + hop) / sr)
        max_kick = max(max_kick, an.kick)
    assert abs(an.bpm - bpm_true) < 3.0, f"BPM {an.bpm:.2f} != {bpm_true}"
    assert an.grid.locked(), "rejilla sin enganchar"
    assert max_kick > 0.5, f"kick max {max_kick:.2f}"
    assert an.b[0] > 0.05, f"banda sub {an.b[0]:.3f}"
    return f"bpm={an.bpm:.1f} kick={max_kick:.2f} sub={an.b[0]:.2f}"


def test_recorder():
    import shutil
    from recording import AVRecorder

    class FakeCapture:
        def __init__(self, sr=48000):
            self.stereo_q = queue.Queue()
            self.sr = sr

        def get_config(self):
            return {"samplerate": self.sr}

    cap = FakeCapture()
    w, h = 320, 180
    frames = 45
    tmp = os.path.join(ROOT, ".test_tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp, exist_ok=True)
    try:
        rec = AVRecorder(cap, w, h, fps=30, output_dir=tmp, crf=30)
        rec.start()
        t0 = rec.started_at
        block = (0.2 * np.sin(2 * np.pi * 220 * np.arange(512) / cap.sr)).astype("f4")
        stereo = np.column_stack((block, block))
        for i in range(120):
            cap.stereo_q.put((t0 + (i + 1) * 512 / cap.sr, stereo.copy()))
        for i in range(frames):
            frame = bytes(((i * 5) % 255, 40, 200)) * (w * h)
            rec.push_frame(t0 + i / 30.0, frame)
        time.sleep(0.25)
        out = rec.stop()
        assert out and os.path.exists(out), "no se creó el MP4"
        size = os.path.getsize(out)
        assert size > 2048, f"MP4 demasiado pequeño ({size} bytes)"
        import imageio_ffmpeg
        import subprocess
        ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
        probe = subprocess.run([ffmpeg, "-v", "error", "-i", out, "-f", "null", "-"],
                               capture_output=True, text=True, timeout=60)
        assert probe.returncode == 0, probe.stderr[-500:]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return f"mp4={size // 1024} KB"


def test_render():
    import pygame
    import moderngl
    import main as app

    pygame.init()
    pygame.display.set_mode((320, 180), pygame.OPENGL | pygame.HIDDEN)
    ctx = moderngl.create_context()
    quad = ctx.buffer(np.array([-1, -1, 1, -1, -1, 1, 1, 1], "f4").tobytes())
    ps = ctx.program(app.VERT, app.SCENE)
    pp = ctx.program(app.VERT, app.POST)
    vs = ctx.simple_vertex_array(ps, quad, "pos")
    vp = ctx.simple_vertex_array(pp, quad, "pos")
    tex = [ctx.texture((320, 180), 4, dtype="f2") for _ in range(2)]
    fbo = [ctx.framebuffer([t]) for t in tex]

    def uni(prog, name, value):
        try:
            if isinstance(value, np.ndarray):
                prog[name].write(value.astype("f4").tobytes())
            else:
                prog[name].value = value
        except KeyError:
            pass

    brightest = 0
    for mode in range(app.NMODES):
        fbo[mode % 2].use()
        tex[1 - mode % 2].use(0)
        ps["res"].value = (320.0, 180.0)
        for name, value in (("t", 3.5), ("kick", 0.8), ("inten", 1.0), ("fb", 0.5), ("drop", 0.3),
                            ("b", np.full(6, 0.6)), ("pk", np.full(6, 0.7)), ("ma", mode), ("mb", mode),
                            ("xf", 0.0), ("prev", 0), ("rot", 0.4), ("zk", 1.0), ("bp", 0.9),
                            ("h8", 0.5), ("h16", 0.2), ("ph", 0.1), ("bar", 0.3), ("bt", 1.7)):
            uni(ps, name, value)
        vs.render(moderngl.TRIANGLE_STRIP)
        ctx.screen.use()
        tex[mode % 2].use(0)
        for name, value in (("tex", 0), ("t", 3.5), ("kick", 0.8), ("chroma", 1.2), ("expo", 1.0),
                            ("hue", 0.0), ("inv", 0.0), ("flash", 0.0), ("mir", 0.0), ("pix", 0.0),
                            ("asp", 1.0), ("glitch", 0.2)):
            uni(pp, name, value)
        vp.render(moderngl.TRIANGLE_STRIP)
        raw = np.frombuffer(ctx.screen.read(components=3), dtype=np.uint8)
        brightest = max(brightest, int(raw.max()))
        assert raw.max() > 8, f"modo {mode + 1} dibuja negro"
    app.Hud(ctx, quad).resize(320, 180)                     # compila el shader del HUD
    logo = app.Logo(ctx, quad, {"text": "TEST", "size": 0.3}, ROOT)
    if logo.ok:
        logo.draw(1.0, 320, 180, 0.4, 1.0)
    pygame.quit()
    return f"10 modos, brillo max {brightest}"


def test_tempo_two_transients():
    """Hard techno suele tener kick + bajo por beat: el BPM no debe doblarse."""
    from tempo import TempoTracker
    for bpm_true in (139.0, 160.0):
        beat = 60.0 / bpm_true
        tracker, t = TempoTracker(120), 0.0
        while t < 40.0:
            t += beat
            tracker.onset(t)
            tracker.onset(t + beat * 0.35)     # segundo transiente, como en la captura real
        assert abs(tracker.bpm - bpm_true) < 2.0, f"{bpm_true}: {tracker.bpm:.1f}"
    return "139 y 160 con 2 transientes/beat"


def test_scenes():
    import scenes
    assert scenes.normalize([3, 1, 1, 99, -2]) == [1, 3]
    assert scenes.normalize([]) == list(range(len(scenes.NAMES)))
    assert scenes.pick(7, [0, 3, 7]) == 7
    assert scenes.pick(5, [0, 3, 7]) == 3          # la habilitada más cercana
    assert scenes.next_from(7, [0, 3, 7], 1) == 0  # da la vuelta
    assert scenes.next_from(0, [0, 3, 7], -1) == 7
    assert scenes.next_from(3, [0, 3, 7], 1) == 7
    return f"{len(scenes.NAMES)} escenas"


def test_config_helpers():
    import main as app
    assert app.six_gains([1.5, 0.5]) == [1.5, 0.5, 1.0, 1.0, 1.0, 1.0]
    assert app.six_gains(None) == [1.0] * 6
    for name in ("intensity", "speed", "glitch", "feedback", "chroma", "smooth", "expo", "bsync", "hue", "spin", "zoomk"):
        assert name in app.PARAM_DEFAULTS, name
    return "6 bandas garantizadas"


def main():
    check("tempo + rejilla de beats", test_tempo_and_grid)
    check("tempo con 2 transientes por beat", test_tempo_two_transients)
    check("analizador (kick/BPM/bandas)", test_analyzer)
    check("config y bandas", test_config_helpers)
    check("selección de escenas", test_scenes)
    if "--no-gl" not in sys.argv:
        check("render OpenGL (10 modos + HUD + logo)", test_render)
    if "--no-record" not in sys.argv:
        check("grabación MP4", test_recorder)
    failed = [r for r in RESULTS if not r[1]]
    print("\n%d/%d pruebas OK" % (len(RESULTS) - len(failed), len(RESULTS)))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
