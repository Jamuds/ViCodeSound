# Prueba de fiabilidad (1-2 h)
1. En config.yaml: fullscreen: true y display: 1 (si usas TV/proyector).
2. Abre con run.bat (se reinicia solo si se cierra por error; ESC cierra normal).
3. Pon musica de hard techno 1-2 horas, plan de energia en "Alto rendimiento", PC enchufado.
4. Cada minuto se guarda una linea STATS en logs\session.log:
   fps (objetivo ~60), peor_frame (picos >50 ms = tirones), mem (si sube sin parar = fuga).
5. Pruebas de fallo: desconecta/reconecta USB de la controladora, el HDMI y el dispositivo de audio.
   El log debe mostrar "SIN AUDIO" y luego "Audio recuperado".
6. Revisa logs\restarts.txt: si existe, hubo cierres inesperados (detalle en session.log).
