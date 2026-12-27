# Reliability test (1-2 h)

1. In `config.yaml`: `fullscreen: true` and `display: 1` (if you use a TV/projector).
2. Open with `run.bat` (it restarts itself if it exits on error; `ESC` closes normally).
3. Play hard techno for 1-2 hours, power plan on "High performance", laptop plugged in.
4. Every minute a `STATS` line is written to `logs\session.log`:
   `fps` (target ~60), `worst_frame` (spikes >50 ms = stutters), `mem` (if it keeps growing = leak).
5. Failure tests: unplug/replug the controller's USB, the HDMI cable and the audio device.
   The log should show `NO AUDIO` and then `Audio recovered`.
6. Check `logs\restarts.txt`: if it exists, there were unexpected exits (details in `session.log`).
