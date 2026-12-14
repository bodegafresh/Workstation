# GoPro OBS Controller

CLI local para controlar una GoPro por USB en Fedora, procesar video con FFmpeg/OpenCV y entregarlo a OBS Studio (V4L2 loopback o UDP/MPEG-TS).

## Qué hace

- Detecta la GoPro por endpoint HTTP `/gopro/webcam/*`.
- Inicia/detiene streaming webcam de GoPro.
- Procesa video con FFmpeg (modo estático) o worker Python+OpenCV (tracking/fondo).
- Entrega a OBS como:
  - **V4L2** (recomendado, baja latencia): `/dev/video10`
  - **UDP/MPEG-TS**: `udp://127.0.0.1:8557`
- Soporta encuadre horizontal/vertical, presets, tracking facial, blur/fondo imagen/video.

## Requisitos

- Fedora Linux
- Python >= 3.11
- FFmpeg, FFprobe, FFplay
- OBS Studio
- GoPro conectada por USB y accesible por HTTP (`/gopro/webcam/status`)
- Para V4L2: `v4l2loopback` (`/dev/video10`)
- Para tracking/fondo: `opencv-python-headless`, `numpy` (ya incluidos en el `.venv` del proyecto)

## Instalación

```bash
cd ~/git/Workstation/Tools/gopro-obs-controller
./scripts/install.sh
```

El instalador:
- crea `.venv`
- instala el paquete en modo editable
- enlaza `~/.local/bin/gopro`

No usa `sudo pip`, no modifica `.zshrc`, no sobrescribe config existente.

Instalación manual:

```bash
cd ~/git/Workstation/Tools/gopro-obs-controller
python3 -m venv .venv
.venv/bin/pip install -e .[dev]
ln -sfn "$PWD/.venv/bin/gopro" ~/.local/bin/gopro
```

## Configuración

Archivo usuario: `~/.config/gopro-obs-controller/config.toml`  
Ejemplo: `config/config.example.toml`

Comandos:

```bash
gopro config path
gopro config show
gopro config validate
```

### Configuración importante

```toml
[stream]
input_port = 8556
output_port = 8557
fps = 30
encoder = "auto"          # auto|libx264|h264_vaapi|...
bitrate = "6M"
output_backend = "v4l2"   # v4l2|udp
v4l2_device = "/dev/video10"

[background]
mode = "none"             # none|blur|image|video
source_path = ""
blur_strength = 25
feather_px = 3
temporal_smoothing = 0.6
seg_width = 384
erode_px = 0
mask_threshold = 0.45
```

## Comandos

### Inicio / control

```bash
gopro horizontal
gopro vertical
gopro start --mode horizontal
gopro stop
gopro restart
gopro status
gopro status --verbose
```

### Presets

```bash
gopro preset live
gopro preset meet
gopro preset shorts
gopro preset coding
```

Defaults de presets:

| Preset | Modo | Resolución | Zoom | Track | BG |
|---|---|---:|---:|:---:|---|
| live | horizontal | 1920x1080 | 1.75 | on | none |
| meet | horizontal | 1280x720 | 1.65 | on | blur |
| shorts | vertical | 1080x1920 | 1.15 | on | none |
| coding | horizontal | 1920x1080 | 1.95 | on | none |

### Tracking y fondo (independientes)

```bash
# 1) Track + fondo real
gopro horizontal --track --bg none

# 2) Track + blur
gopro horizontal --track --bg blur --blur-strength 25

# 3) Track + imagen
gopro horizontal --track --bg image --bg-source ~/Imágenes/fondo.jpg

# 4) Track + video en bucle
gopro horizontal --track --bg video --bg-source ~/Vídeos/loop.mp4

# 5) No track + blur
gopro horizontal --no-track --bg blur

# 6) No track + fondo real (pipeline FFmpeg directo)
gopro horizontal --no-track --bg none
```

Flags útiles:

```bash
--track / --no-track
--bg none|blur|image|video
--bg-source <ruta>
--blur-strength <impar>
--backend v4l2|udp
--zoom <float> --position center|left|right --offset-x N --offset-y N
--fps N --bitrate 6M --encoder auto
--enhance / --no-enhance
--dual
```

### Encuadre / calibración

```bash
gopro frame --zoom 1.85 --offset-y 40
gopro frame --position center --offset-x 0
gopro calibrate
gopro preview
```

### Diagnóstico / logs

```bash
gopro doctor
gopro logs --tail 100
gopro logs --follow
gopro obs-info
```

## OBS Studio

### Opción A: V4L2 (recomendada)

Usa cuando `output_backend=v4l2` o `--backend v4l2`.

1. En OBS: **Fuente > Dispositivo de captura de video (V4L2)**.
2. Selecciona **GoPro Hero11** (`/dev/video10`).
3. Si no aparece, reinicia OBS completamente.

Verificar dispositivo:

```bash
v4l2-ctl -d /dev/video10 --all | grep -E "Width/Height|Pixel Format"
```

Si falta v4l2loopback:

```bash
sudo modprobe v4l2loopback devices=2 video_nr=0,10 card_label="OBS Virtual Camera","GoPro Hero11" exclusive_caps=1,1
```

### Opción B: UDP/MPEG-TS

Usa cuando `--backend udp`.

Fuente Multimedia:
- Archivo local: Desactivado
- Entrada: `udp://@:8557?pkt_size=1316`
- Formato de entrada: `mpegts`
- Buffer de red: 0 MB / desactivado
- Reiniciar reproducción al activarse: Activado
- Decodificación por hardware: Activado
- Cerrar archivo cuando esté inactivo: Desactivado

Lienzos OBS:
- Horizontal: 1920x1080
- Vertical: 1080x1920

## Flujo recomendado

```bash
gopro doctor
gopro preset live
gopro obs-info
gopro logs --tail 20
```

Para blur natural y estable:

```bash
gopro stop
gopro horizontal --track --bg blur --blur-strength 25 --backend v4l2
```

## Archivos y rutas

- Config: `~/.config/gopro-obs-controller/config.toml`
- Estado: `~/.local/state/gopro-obs-controller/state.json`
- Stats worker: `~/.local/state/gopro-obs-controller/stats.json`
- Logs: `~/.local/state/gopro-obs-controller/gopro-controller.log`
- PID: `$XDG_RUNTIME_DIR/gopro-obs-controller/gopro-controller.pid`

## Troubleshooting

- **GoPro no detectada**: revisa USB, energía, `gopro doctor`, endpoint `http://<ip>:8080/gopro/webcam/status`.
- **OBS negro con V4L2**: confirma proceso activo, `v4l2-ctl` muestra 1920x1080, reinicia OBS, verifica que OBS no sea Flatpak sin acceso a `/dev/video10`.
- **Error overwrite V4L2**: corregido con `-y` en ffmpeg; reinstala paquete si usas versión vieja.
- **FPS bajos/proc_ms alto**: revisa `gopro logs --tail 20` líneas `STATS`; baja `seg_width`, usa `--bg none`, o desactiva track.
- **Lag audio/video**: en OBS baja buffer red a 0 y ajusta desfase audio (ver `gopro obs-info`).
- **Puerto ocupado**: cambia `stream.input_port`/`output_port` en config.

## Desarrollo

```bash
cd ~/git/Workstation/Tools/gopro-obs-controller
PYTHONPATH=src .venv/bin/pytest -q
.venv/bin/pip install -e .
```

Estructura principal:

- `src/gopro_controller/cli.py` - CLI/comandos
- `src/gopro_controller/config.py` - config TOML y validación
- `src/gopro_controller/video.py` - FFmpeg estático/filtros
- `src/gopro_controller/tracking_worker.py` - tracking + segmentación + salida
- `src/gopro_controller/background.py` - máscara/composición de fondo
- `src/gopro_controller/camera.py` / `discovery.py` - GoPro HTTP/detección
- `tests/` - pruebas pytest
