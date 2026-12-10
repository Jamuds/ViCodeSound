"""Prueba independiente de WASAPI Loopback para ViCodeSound."""
import time
import numpy as np
import pyaudiowpatch as pyaudio

def main():
    with pyaudio.PyAudio() as pa:
        try:
            wasapi = pa.get_host_api_info_by_type(pyaudio.paWASAPI)
        except Exception as exc:
            print("WASAPI no disponible:", exc)
            return 1

        default_out = pa.get_device_info_by_index(int(wasapi["defaultOutputDevice"]))
        devices = [dict(d) for d in pa.get_loopback_device_info_generator()
                   if int(d.get("maxInputChannels", 0)) > 0]
        if not devices:
            print("No se encontraron dispositivos WASAPI Loopback.")
            return 1

        print("\nDISPOSITIVOS WASAPI LOOPBACK:")
        for i, d in enumerate(devices):
            mark = " (predeterminado)" if str(default_out["name"]).casefold() in str(d["name"]).casefold() else ""
            print(f"  [{i}] {d['name']} | {d['defaultSampleRate']} Hz | {d['maxInputChannels']} canales{mark}")

        raw_choice = input("\nNúmero del dispositivo que usa Rekordbox (Enter = predeterminado): ").strip()
        if raw_choice:
            selected = devices[int(raw_choice)]
        else:
            selected = next((d for d in devices if str(default_out["name"]).casefold() in str(d["name"]).casefold()), devices[0])

        max_channels = max(1, int(selected["maxInputChannels"]))
        rate = int(float(selected["defaultSampleRate"]))
        chunk = 1024
        print(f"\nProbando: {selected['name']}")
        print(f"Frecuencia: {rate} Hz | Canales máximos anunciados: {max_channels}")
        print("Reproduce música en Rekordbox. Ctrl+C para terminar.\n")

        # Algunos controladores WASAPI anuncian 4 canales pero solo aceptan
        # una configuración concreta. Probamos primero el máximo anunciado,
        # luego estéreo y finalmente mono.
        candidates = []
        for count in (max_channels, 2, 1):
            if count <= max_channels and count not in candidates:
                candidates.append(count)
        stream = None
        channels = None
        errors = []
        for count in candidates:
            try:
                print(f"Intentando abrir con {count} canal(es)...")
                stream = pa.open(format=pyaudio.paInt16, channels=count, rate=rate,
                                 input=True, input_device_index=int(selected["index"]),
                                 frames_per_buffer=chunk)
                channels = count
                break
            except Exception as exc:
                errors.append(f"{count} canal(es): {exc}")
        if stream is None:
            print("No se pudo abrir el dispositivo. Intentos:")
            for err in errors:
                print(" -", err)
            return 2

        print(f"Captura abierta correctamente con {channels} canal(es).")
        try:
            while True:
                raw = stream.read(chunk, exception_on_overflow=False)
                samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32).reshape(-1, channels) / 32768.0
                rms_channels = np.sqrt(np.mean(samples ** 2, axis=0))
                db_channels = [20 * np.log10(max(float(v), 1e-8)) for v in rms_channels]
                peak = float(np.max(np.abs(samples))) if samples.size else 0.0
                overall = float(np.sqrt(np.mean(samples ** 2))) if samples.size else 0.0
                db = 20 * np.log10(max(overall, 1e-8))
                channel_text = " | ".join(f"CH{i+1}: {v:5.1f} dB" for i, v in enumerate(db_channels))
                print(f"RMS: {db:7.1f} dBFS | Pico: {peak:0.4f} | {channel_text}", end="\r", flush=True)
        finally:
            stream.stop_stream()
            stream.close()

if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("\nPrueba terminada.")
