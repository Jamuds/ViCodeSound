# ViCodeSound

**Audio-reactive visuals for hard techno sets.** GPU rendering with 10 scenes, 6-band spectrum
analysis, BPM and beat grid, keyboard / MIDI / web panel control, and MP4 recording with
stereo audio.

![The 10 ViCodeSound scenes](docs/preview.jpg)

Website: [jamuds.github.io/ViCodeSound](https://jamuds.github.io/ViCodeSound/) ·
Download: [latest release](https://github.com/Jamuds/ViCodeSound/releases/latest)

## What it does

- **10 visual scenes** in real time (OpenGL 3.3): Rings, Radial Bars, Kaleidoscope, 3D Grid,
  Metaballs, Tunnel, Lasers, Particles, Organic and Polygons.
- **Scene selection**: pick which scenes take part in the session from the panel; autopilot,
  crossfader and keys cycle only through the enabled ones.
- **Live audio analysis** from Windows Loopback (what Rekordbox is playing), microphone or line
  input. No exclusive mode: you can keep using your interface.
- **BPM + beat grid** with automatic re-locking on every drop, 8/16/32/64-beat phrases and
  bar-quantized scene changes. Tempo is detected with a harmonic comb over all onsets, so it
  does not double when a track has kick and bass on the same beat.
- **Effects**: flash, eighth-note strobe, inversion, pixelation, mirror, hue rotation, kick zoom,
  sub-bass spin and jog-wheel scratch.
- **MIDI**: YAML profiles (Pioneer DDJ-400 included), learning with the `L` key and LEDs.
- **Web panel** to control everything from another screen or a phone on the same network.
- **Logo / name** with beat-synced glitch, as text or a transparent PNG.
- **MP4 recording** (H.264 + AAC) of the final image with synchronized audio.

## Scenes

The web panel opens with a **thumbnail gallery**, one per scene. Tap one to enable or disable it:
disabled scenes are shown in grey and the program will never enter them — not via autopilot, not
with `,` / `.`, not with the crossfader. At least one scene always stays enabled.

- Thumbnails are rendered by the engine itself at startup (no external images).
- The selection is stored in `state.json` and restored on the next launch.
- `1`–`6` jump to the first six enabled scenes.
- The HUD shows `Scene 2/5`, i.e. the position among the scenes you have enabled.

## Requirements

- Windows 10/11, 64-bit.
- Python **3.12** (tick *Add python.exe to PATH* during installation) — only if running from source.
- GPU with OpenGL 3.3 (any graphics card from the last ~10 years).
- An active audio output (interface, DDJ-400, HDMI…).

## Installation (from source)

1. Install Python 3.12 from [python.org](https://www.python.org/downloads/).
2. Double-click **`setup.bat`** (creates `.venv` and installs the dependencies).
3. Double-click **`run.bat`**.

Manual setup, if you prefer the terminal:

```bat
py -3.12 -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python src\main.py
```

## Packaged build (.exe)

For a PC without Python, download the ZIP from the **Releases** section, extract it and run
`ViCodeSound.exe`. On first run it creates `config.yaml`, `logo.png` and `profiles\` next to the
executable; `F12` opens the panel and logs go to `logs\session.log`.

- Do not delete or move `_internal\`: those are the libraries (including ffmpeg for recording).
- Windows may warn about an “unknown app” because the executable is unsigned:
  *More info → Run anyway*.
- The first launch takes ~15 seconds.

To build it yourself:

```powershell
pip install pyinstaller
powershell -ExecutionPolicy Bypass -File build_exe.ps1
```

The output goes to `dist\ViCodeSound\` (~240 MB).

## First run

```bat
python src\main.py --list
```

Lists the microphones and **WASAPI Loopback** endpoints available. To capture what Rekordbox is
playing, select `source: loopback` in `config.yaml` (the default) and, if you have several outputs,
pick the exact endpoint in the web panel.

If the meter stays silent, run `python src\test_loopback.py`: it opens each endpoint and shows its
RMS level in dBFS while music plays. If Rekordbox is in exclusive mode, turn it off or use
[VB-Audio Cable](https://vb-audio.com/Cable/) and select `CABLE Output` as the device.

## Hotkeys

| Key | Action |
|---|---|
| `1`–`6` | First to sixth enabled scene · `,` `.` cycle the enabled ones |
| `F1`–`F3` | Presets · `R` restores · `S` saves the current preset |
| `Space` | Freeze image |
| `B` / `A` | Blackout / autopilot |
| `↑` `↓` | Intensity |
| `←` `→` | Speed |
| `G` `H` | Glitch + / − |
| `E` `D` | Trails + / − |
| `C` `V` | Chromatic aberration + / − |
| `N` `M` | Smoothing + / − |
| `PgDn` `PgUp` | Exposure + / − |
| `Home` `End` | Master gain + / − |
| `F5`–`F10` | Select band · `+` `−` sensitivity of that band |
| `T` / `Y` / `Q` | Mark phrase start / phrase length / quantize changes |
| `P` | Beat-synced pulse |
| `W` | Logo: OFF / ON / AUTO |
| `Z` `X` `I` `O` `U` | Flash · Strobe · Invert · Pixelate · Mirror |
| `J` `K` | Rotate color (hue) |
| `7` `8` / `9` `0` | Kick zoom / sub-bass spin |
| `F4` | Start / stop MP4 recording |
| `F11` | Toggle microphone ↔ loopback |
| `F12` | Open the web panel |
| `L` (or `Shift+L`) | MIDI learn · `Shift+L` jumps to the effect buttons |
| `TAB` | HUD: off / info / info + help |
| `F` | Fullscreen · `Esc` quits |

The HUD starts hidden in fullscreen so it never shows up on the projector.

## MIDI

Profiles live in `profiles/*.yaml`. The first one whose `match` appears in the port name is used:

```yaml
match: DDJ-400
map:
  control_change|0|4: intensity      # fader -> parameter
  note_on|7|48: hold_flash           # "hold" button
  note_on|0|11: mark_phrase          # one-shot action
  control_change|0|33: jog           # jog wheel (relative)
  note_on|0|54: hold_jogtouch        # jog touch
leds: {type: note_on, channel: 7, first_note: 0}
```

Available actions: `mark_phrase`, `next_mode`, `prev_mode`, `toggle_blackout`, `toggle_freeze`,
`toggle_autopilot`, `toggle_mirror`, `cycle_sync`, `cycle_quant`, `cycle_pulse`, `cycle_logo`.

With no profile, the `L` key cycles through the parameters and learns the first control you move;
the profile is saved automatically. Close Rekordbox if you want to use the DDJ-400 in MIDI mode.

## Web panel

It starts automatically and its URL is printed in the console (and with `F12`):

```
http://localhost:8765/?k=KEY
```

With `panel: {lan: true}` it also answers at `http://PC-IP:8765/?k=KEY` from a phone (Windows will
ask for firewall permission the first time). Set a fixed `token` if you want the link not to change
between sessions.

## Configuration

Everything is adjusted in `config.yaml`:

| Key | Purpose |
|---|---|
| `window.w/h/fps` | Window size and FPS limit |
| `window.fullscreen`, `display` | Fullscreen and which monitor to open on |
| `window.scale`, `auto_scale` | Internal resolution (0.75 = 56% of pixels) and automatic adjustment |
| `audio.source` | `loopback`, `mic` or `input` |
| `audio.device` | Exact device name (`null` = default) |
| `audio.bpm_min` | Tempo range `bpm_min`–`2×bpm_min` (120 → 120–240) |
| `panel.*` | Port, LAN access, auto-open and fixed token |
| `recording.dir` | Folder for MP4s (empty = `recordings/` next to the program) |
| `recording.fps/crf/preset` | MP4 quality and size |
| `recording.offset_ms` | Fine tuning if audio runs ahead (+) or behind (−) |
| `jog_gain`, `jog_invert` | Jog wheel sensitivity and direction |
| `logo.*` | Text/PNG, position, size, color, mode and glitch |
| `presets` | Saved values for each preset |

The audio source and device you pick are stored in `state.json`, not in `config.yaml` (so its
comments are not lost). The `S` key does rewrite `config.yaml` with the current preset.

## Recording

`F4` (or the panel button) starts recording the final image — post-processing, logo and HUD
included — with synchronized stereo audio, to `recordings/ViCodeSound_YYYYMMDD_HHMMSS.mp4`.
Encoding is live (H.264 + AAC), so the file is ready when you stop and no uncompressed space is
used.

Closing the MP4 takes a few seconds and happens in the background: the session stays smooth and the
panel shows “saving…”. Do not change the window resolution while recording.

## Performance

Every minute a `STATS` line is written to `logs/session.log`:

```
STATS fps=59.9 worst_frame=34ms slow_frames=0 mem=129MB audio_reconnects=0 bpm=158 mode=7 scale=1.00
```

- `slow_frames` counts frames over 50 ms: if it grows, that scene is the most expensive.
- `scale` drops on its own when FPS falls below 45 and **goes back to 1.0 if lowering the
  resolution does not help** (it used to stay blurry forever).
- For 1080p projectors, `fps: 60` and `scale: 1.0` is the norm; on 4K use `scale: 0.75`.
- The *High performance* power plan and a plugged-in laptop make a difference live.

## Tests

```bat
python tests\smoke_test.py
```

Checks tempo/grid, the analyzer with synthetic audio, full MP4 recording and — if OpenGL is
available — that the 10 scenes, the HUD and the logo compile and draw. Options: `--no-gl`,
`--no-record`.

## Project layout

```
src\
  main.py           render loop, keyboard input, presets and recording
  audio.py          WASAPI Loopback capture (PyAudioWPatch) and microphone (soundcard)
  analyzer.py       6-band FFT, kick, drop
  tempo.py          BPM by interval voting + regression
  beatgrid.py       beat/phrase grid (PLL)
  hud.py            HUD drawn with pygame and composited
  logo.py           logo/text with glitch
  scenes.py         scene catalog and selection helpers
  midi_ctl.py       profiles, MIDI learn and LEDs (supervisor)
  midi_worker.py    isolated MIDI port process
  panel_server.py   web panel (standard library)
  recording.py      live MP4 recording (ffmpeg)
  test_loopback.py  standalone WASAPI Loopback test
config.yaml         settings and presets
profiles\           MIDI profiles
assets\             icon
docs\               landing page (published with GitHub Pages)
tests\              tests without hardware
```

## License

MIT © 2026 JUKU. You may use, modify and redistribute it as long as you keep the attribution
notice; the full terms are in [LICENSE](LICENSE).
