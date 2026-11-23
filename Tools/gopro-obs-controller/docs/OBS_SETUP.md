# Configuración de OBS

## Fuente Multimedia

1. OBS > Escena > Fuentes > `+` > **Medio**.
2. Nombre: `GoPro Controller`.
3. Desmarcar **Archivo local**.
4. Entrada: `udp://@:8557` (ajustar si cambias `stream.output_port`).
5. Formato de entrada: `mpegts`.
6. Activar **Reiniciar reproducción al activarse**.
7. Desactivar búfer si buscas baja latencia; activarlo si hay cortes.

## Escena horizontal

- Ajustes > Video > Resolución base/lienzo: `1920x1080`.
- Ajustar fuente al lienzo. No aplicar zoom adicional en OBS si ya usas `gopro --zoom`.

## Escena vertical

- Resolución base/lienzo: `1080x1920`.
- Usar `gopro vertical`.
- La cámara permanece horizontal; el recorte lo hace FFmpeg.

## Audio

La GoPro/webcam USB puede requerir configuración de audio separada en OBS. Este controlador procesa video; verifica dispositivo de captura de audio en OBS.

## Vista previa

`gopro preview` abre FFplay en el puerto de preview (`output_port + 1`) para no competir con OBS.
