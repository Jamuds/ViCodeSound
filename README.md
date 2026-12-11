# ViCodeSound

**Visuales reactivos al audio para sesiones de hard techno.** Render en GPU con 10 modos, análisis de
espectro en 6 bandas, BPM y rejilla de beats, control por teclado / MIDI / panel web, y grabación MP4
con audio estéreo.

![Los 10 modos de ViCodeSound](docs/preview.jpg)

## Qué hace

- **10 modos visuales** en tiempo real (OpenGL 3.3): anillos, barras radiales, caleidoscopio, grid 3D,
  metaballs, túnel, láseres, partículas, orgánico y polígonos.
- **Selección de escenas**: elige en el panel qué visuales entran en la sesión; el autopilot, el
  crossfader y las teclas recorren solo las activas.
- **Análisis de audio en vivo** desde Windows Loopback (lo que suena en Rekordbox), micrófono o entrada
  de línea. Sin modo exclusivo: puedes seguir usando tu interfaz.
- **BPM + rejilla de beats** con reenganche automático en cada drop, frases de 8/16/32/64 beats y
  cambios de modo cuantizados al compás. El tempo se detecta con un peine de armónicos sobre todos
  los onsets, así que no se dobla cuando el tema lleva kick y bajo en el mismo beat.
- **Efectos**: flash, strobe a corcheas, inversión, pixelado, espejo, rotación de color, zoom con el
  kick, giro por sub-bajo y scratch con el jog wheel.
- **MIDI**: perfiles YAML (Pioneer DDJ-400 incluida), aprendizaje con la tecla `L` y LEDs.
- **Panel web** para controlar todo desde otra pantalla o el celular en la misma red.
- **Logo / nombre** con glitch al ritmo, en texto o PNG con transparencia.
- **Grabación MP4** (H.264 + AAC) de la imagen final con el audio sincronizado.

## Escenas

El panel web abre con una **galería de miniaturas**, una por escena. Toca una para activarla o
desactivarla: las apagadas se ven en gris y el programa no entra en ellas ni con autopilot, ni con
`,`, `.`, ni con el crossfader. Siempre queda al menos una activa.

- Las miniaturas las genera el propio motor al arrancar (sin imágenes externas).
- La selección se guarda en `state.json` y se recupera en el siguiente arranque.
- `1`–`6` saltan a las seis primeras escenas activas.
- El HUD muestra `Escena 2/5`, es decir, posición dentro de las que tienes activas.

## Requisitos

- Windows 10/11 de 64 bits.
- Python **3.12** (marcando *Add python.exe to PATH* al instalar).
- GPU con OpenGL 3.3 (cualquier gráfica de los últimos ~10 años).
- Una salida de audio activa (interfaz, DDJ-400, HDMI…).

## Instalación

1. Instala Python 3.12 desde [python.org](https://www.python.org/downloads/).
2. Doble clic en **`setup.bat`** (crea `.venv` e instala las dependencias).
3. Doble clic en **`run.bat`**.

Manual, si prefieres la terminal:

```bat
py -3.12 -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python main.py
```

## Versión empaquetada (.exe)

Para un PC sin Python, descarga el ZIP de la sección **Releases**, descomprímelo y ejecuta
`ViCodeSound.exe`. La primera vez crea `config.yaml`, `logo.png` y `profiles\` junto al ejecutable;
`F12` abre el panel y los registros quedan en `logs\session.log`.

- No borres ni muevas `_internal\`: son las librerías (incluido ffmpeg para grabar).
- Windows puede avisar de “aplicación desconocida” porque el ejecutable no está firmado:
  *Más información → Ejecutar de todas formas*.
- El primer arranque tarda ~15 s.

Para compilarlo tú mismo:

```powershell
pip install pyinstaller
powershell -ExecutionPolicy Bypass -File build_exe.ps1
```

El resultado queda en `dist\ViCodeSound\` (~240 MB).


## Primer arranque

```bat
python main.py --list
```

Lista los micrófonos y los endpoints **WASAPI Loopback** disponibles. Para capturar lo que pincha
Rekordbox, elige `source: loopback` en `config.yaml` (es el valor por defecto) y, si tienes varias
salidas, el endpoint concreto en el panel web.

Si el medidor se queda mudo, ejecuta `python test_loopback.py`: abre cada endpoint y muestra su nivel
RMS en dBFS mientras suena música. Si Rekordbox está en modo exclusivo, desactívalo o usa
[VB-Audio Cable](https://vb-audio.com/Cable/) y selecciona `CABLE Output` como dispositivo.

## Atajos

| Tecla | Acción |
|---|---|
| `1`–`6` | Primera a sexta escena activa · `,` `.` recorren las activas |
| `F1`–`F3` | Presets · `R` restaura · `S` guarda el preset actual |
| `Espacio` | Congelar imagen |
| `B` / `A` | Blackout / autopilot |
| `↑` `↓` | Intensidad |
| `←` `→` | Velocidad |
| `G` `H` | Glitch + / − |
| `E` `D` | Estelas + / − |
| `C` `V` | Aberración cromática + / − |
| `N` `M` | Suavizado + / − |
| `RePag` `AvPag` | Exposición + / − |
| `Inicio` `Fin` | Ganancia global + / − |
| `F5`–`F10` | Elegir banda · `+` `−` sensibilidad de esa banda |
| `T` / `Y` / `Q` | Marcar inicio de frase / largo de frase / cuantizar cambios |
| `P` | Pulso sincronizado al beat |
| `W` | Logo: OFF / ON / AUTO |
| `Z` `X` `I` `O` `U` | Flash · Strobe · Invertir · Pixelar · Espejo |
| `J` `K` | Rotar color (hue) |
| `7` `8` / `9` `0` | Zoom con el kick / giro por sub-bajo |
| `F4` | Iniciar / detener grabación MP4 |
| `F11` | Alternar micrófono ↔ loopback |
| `F12` | Abrir el panel web |
| `L` (o `Shift+L`) | MIDI learn · `Shift+L` salta a los botones de efectos |
| `TAB` | HUD: apagado / info / info + ayuda |
| `F` | Pantalla completa · `Esc` salir |

El HUD arranca oculto en pantalla completa para no salir en el proyector.

## MIDI

Los perfiles viven en `profiles/*.yaml`. Se elige el primero cuyo `match` aparezca en el nombre del
puerto:

```yaml
match: DDJ-400
map:
  control_change|0|4: intensity      # fader -> parametro
  note_on|7|48: hold_flash           # boton "mantener"
  note_on|0|11: mark_phrase          # accion de un disparo
  control_change|0|33: jog           # jog wheel (relativo)
  note_on|0|54: hold_jogtouch        # tocar el plato
leds: {type: note_on, channel: 7, first_note: 0}
```

Acciones disponibles: `mark_phrase`, `next_mode`, `prev_mode`, `toggle_blackout`, `toggle_freeze`,
`toggle_autopilot`, `toggle_mirror`, `cycle_sync`, `cycle_quant`, `cycle_pulse`, `cycle_logo`.

Si no hay perfil, la tecla `L` recorre los parámetros y aprende el primer control que muevas; el perfil
se guarda automáticamente. Cierra Rekordbox si quieres usar la DDJ-400 en modo MIDI.

## Panel web

Se abre solo al arrancar y la URL se imprime en la consola (y con `F12`):

```
http://localhost:8765/?k=CLAVE
```

Con `panel: {lan: true}` también responde en `http://IP-DEL-PC:8765/?k=CLAVE` desde el celular (Windows
pedirá permiso de firewall la primera vez). Fija `token` si quieres que el enlace no cambie entre
sesiones.

## Configuración

Todo se ajusta en `config.yaml`:

| Clave | Para qué |
|---|---|
| `window.w/h/fps` | Tamaño de ventana y límite de FPS |
| `window.fullscreen`, `display` | Pantalla completa y en qué monitor abrir |
| `window.scale`, `auto_scale` | Resolución interna (0.75 = 56% de píxeles) y ajuste automático |
| `audio.source` | `loopback`, `mic` o `input` |
| `audio.device` | Nombre exacto del dispositivo (`null` = predeterminado) |
| `audio.bpm_min` | Rango de tempo `bpm_min`–`2×bpm_min` (120 → 120–240) |
| `panel.*` | Puerto, acceso LAN, abrir solo y token fijo |
| `recording.dir` | Carpeta de los MP4 (vacío = `recordings/` junto al programa) |
| `recording.fps/crf/preset` | Calidad y peso del MP4 |
| `recording.offset_ms` | Ajuste fino si el audio sale adelantado (+) o atrasado (−) |
| `jog_gain`, `jog_invert` | Sensibilidad y sentido del jog wheel |
| `logo.*` | Texto/PNG, posición, tamaño, color, modo y glitch |
| `presets` | Valores guardados de cada preset |

La fuente y el dispositivo de audio que elijas se guardan en `state.json`, no en `config.yaml` (así no
se pierden los comentarios). La tecla `S` sí reescribe `config.yaml` con el preset actual.

## Grabación

`F4` (o el botón del panel) inicia la grabación de la imagen final —postproceso, logo y HUD incluidos—
con audio estéreo sincronizado, en `recordings/ViCodeSound_AAAAMMDD_HHMMSS.mp4`. La codificación es en vivo
(H.264 + AAC), así que el archivo queda listo al detener y no ocupa espacio sin comprimir.

El cierre del MP4 tarda unos segundos y ocurre en segundo plano: la sesión sigue fluida y el panel
muestra “guardando…”. No cambies la resolución de la ventana mientras grabas.

## Rendimiento

Cada minuto se escribe una línea `STATS` en `logs/session.log`:

```
STATS fps=59.9 peor_frame=34ms frames_lentos=0 mem=129MB reconex_audio=0 bpm=158 modo=7 escala=1.00
```

- `frames_lentos` cuenta frames de más de 50 ms: si sube, ese modo es el que más cuesta.
- `escala` baja sola cuando los FPS caen de 45 y **vuelve a 1.0 si bajar resolución no mejora nada**
  (antes se quedaba borroso para siempre).
- Para proyectores 1080p, `fps: 60` y `scale: 1.0` es lo normal; en 4K usa `scale: 0.75`.
- Plan de energía *Alto rendimiento* y el portátil enchufado marcan diferencia en directo.

## Pruebas

```bat
python tests\smoke_test.py
```

Comprueba tempo/rejilla, el analizador con audio sintético, la grabación MP4 completa y —si hay
OpenGL— que los 10 modos, el HUD y el logo compilan y dibujan. Opciones: `--no-gl`, `--no-record`.

## Estructura

```
main.py           bucle de render, entrada de teclado, presets y grabación
audio.py          captura WASAPI Loopback (PyAudioWPatch) y micrófono (soundcard)
analyzer.py       FFT de 6 bandas, kick, drop
tempo.py          BPM por votación de intervalos + regresión
beatgrid.py       rejilla de beats/frases (PLL)
hud.py            HUD dibujado con pygame y superpuesto
logo.py           logo/texto con glitch
midi_ctl.py       perfiles, MIDI learn y LEDs (supervisor)
midi_worker.py    proceso aislado del puerto MIDI
panel_server.py   panel web (biblioteca estándar)
recording.py      grabación MP4 en vivo (ffmpeg)
tests/            pruebas sin hardware
```

## Licencia

MIT © 2026 JUKU. Puedes usarlo, modificarlo y redistribuirlo conservando el aviso de autoría;
los términos completos están en [LICENSE](LICENSE).
