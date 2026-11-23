# Arquitectura

## Componentes

- `cli.py`: interfaz de comandos y orquestación.
- `config.py`: carga/validación TOML y rutas XDG.
- `discovery.py`: detección de GoPro por IP configurada, fallback y heurística de interfaz USB.
- `camera.py`: cliente HTTP para `/gopro/webcam/status|start|stop`.
- `video.py`: cálculo de recorte dinámico, filtros FFmpeg y selección de codificador.
- `processes.py`: ciclo de vida de FFmpeg con PID, validación de cmdline, stop con SIGTERM/SIGKILL.
- `logging_config.py`: logging rotativo a estado XDG.

## Flujo de inicio

1. Cargar/validar config.
2. Descubrir cámara.
3. Consultar estado HTTP.
4. Detectar resolución de entrada (ffprobe) o usar fallback 1920x1080.
5. Construir filter graph con crop+scale+setsar y split para salida OBS + preview.
6. Iniciar FFmpeg administrado.
7. Activar webcam GoPro.
8. Verificar proceso vivo y persistir estado.

## Flujo de detención

1. Leer PID administrado.
2. SIGTERM, espera, SIGKILL si necesario.
3. Intentar detener webcam GoPro.
4. Limpiar PID/estado.

## Estado y archivos

- Config: `$XDG_CONFIG_HOME/gopro-obs-controller/config.toml`
- Estado: `$XDG_STATE_HOME/gopro-obs-controller/state.json`
- Log: `$XDG_STATE_HOME/gopro-obs-controller/gopro-controller.log`
- PID: `$XDG_RUNTIME_DIR/gopro-obs-controller/gopro-controller.pid`
