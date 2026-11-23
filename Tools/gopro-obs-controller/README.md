# GoPro OBS Controller

Herramienta CLI local para controlar una GoPro por USB en Fedora y entregar video procesado a OBS Studio mediante UDP/MPEG-TS.

## Estado actual

MVP implementado: CLI, configuración TOML, detección de cámara, control HTTP de webcam GoPro, procesamiento FFmpeg, gestión de proceso en segundo plano, logs, doctor y documentación. Validado con pruebas unitarias; la validación con cámara física depende de que la GoPro esté conectada y accesible.

## Requisitos

- Fedora Linux
- Python >= 3.11
- FFmpeg/FFprobe/FFplay
- OBS Studio
- GoPro conectada por USB con endpoint HTTP `/gopro/webcam/*`

## Instalación

```bash
cd ~/git/Workstation/Tools/gopro-obs-controller
./scripts/install.sh
```

El instalador crea `.venv`, instala el paquete en modo editable y enlaza `~/.local/bin/gopro`. No usa `sudo pip`, no modifica `.zshrc` y no sobrescribe `~/.config/gopro-obs-controller/config.toml`.

## Uso

```bash
gopro horizontal
gopro vertical
gopro stop
gopro status
gopro status --verbose
gopro restart
gopro doctor
gopro logs --tail 100
gopro obs-info
gopro config show
gopro config validate
gopro preset live
gopro preset shorts
gopro frame --zoom 1.85 --offset-y 40
gopro calibrate
```

Opciones:

```bash
gopro horizontal --zoom 1.5
gopro vertical --zoom 1.0 --position center
gopro start --mode vertical
```

## OBS Studio

Fuente Multimedia:
- Archivo local: Desactivado
- Entrada: `udp://@:8557` (o `stream.output_port` configurado)
- Formato de entrada: `mpegts`

Lienzos:
- Horizontal: 1920x1080
- Vertical: 1080x1920

## Configuración

Archivo: `~/.config/gopro-obs-controller/config.toml`. Ver `config/config.example.toml`.

## Limitaciones

- No modifica OpenGoPro.
- No cambia escenas/perfiles OBS automáticamente (sin integración OBS WebSocket).
- La detección de "OBS recibiendo" no está verificada; `status` reporta proceso local.
- Si hay otro proceso usando el puerto de entrada, configura `stream.input_port`/`output_port`.
- VAAPI se expone solo si el codificador está disponible; por defecto se prioriza estabilidad (`libx264`).
