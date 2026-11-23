# Solución de problemas

## No detecta la GoPro

- Verifica conexión USB y alimentación.
- Ejecuta `gopro doctor`.
- Comprueba `curl http://<ip>:8080/gopro/webcam/status`.
- Si la IP no es la habitual, configura `[camera].ip`.

## FFmpeg no permanece activo

- `gopro logs --tail 100`.
- Verifica conflicto de puertos: `ss -lunp | rg 8556`.
- Cambia `stream.input_port`/`output_port` en config.

## OBS no muestra video

- Confirma fuente Multimedia con `udp://@:8557` y `mpegts`.
- Comprueba que `gopro status` muestre `ffmpeg_running: true`.
- Usa `gopro preview`.

## Latencia o cortes

- Reduce bitrate o resolución.
- Usa `libx264` con `ultrafast`/`zerolatency`.
- Evita filtros adicionales en OBS.

## Cambio horizontal/vertical

Ejecuta `gopro stop` o `gopro vertical`/`gopro horizontal` tras detener; `start` rechaza instancia activa. Cambia también el lienzo en OBS.
