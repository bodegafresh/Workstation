from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

from . import __version__
from .camera import GoProCamera, CameraError
from .config import (
    AppConfig, ConfigError, config_path, ensure_config_file, load_config,
    log_path, pid_path, render_toml, runtime_dir, state_dir, state_path, validate_config,
)
from .discovery import discover_camera
from .logging_config import setup_logging
from .processes import load_managed, start_process, stop_process, clear_managed
from .video import build_calibrate_filter, build_filter, build_image_filter, detect_input_resolution, select_encoder


def _state_write(data: dict) -> None:
    p = state_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")
    tmp.replace(p)


def _state_read() -> dict:
    try:
        return json.loads(state_path().read_text(encoding="utf-8"))
    except Exception:
        return {}


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="gopro", description="GoPro OBS Controller")
    p.add_argument("--version", action="version", version=f"gopro {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    def add_mode(sp, name):
        s = sub.add_parser(name, help=f"Inicia modo {name}")
        s.add_argument("--preset", default=None)
        s.add_argument("--zoom", type=float, default=None)
        s.add_argument("--position", choices=["center", "left", "right"], default=None)
        s.add_argument("--offset-x", type=int, default=None)
        s.add_argument("--offset-y", type=int, default=None)
        s.add_argument("--ip", default=None)
        s.add_argument("--input-port", type=int, default=None)
        s.add_argument("--output-port", type=int, default=None)
        s.add_argument("--encoder", default=None)
        s.add_argument("--bitrate", default=None)
        s.add_argument("--fps", type=int, default=None)
        s.add_argument("--enhance", action="store_true")
        s.add_argument("--no-enhance", action="store_true")
        s.add_argument("--dual", action="store_true")
        s.add_argument("--track", action="store_true")
        s.add_argument("--no-track", action="store_true")
        s.add_argument("--bg", choices=["none","blur","image","video"], default=None)
        s.add_argument("--bg-source", default=None)
        s.add_argument("--blur-strength", type=int, default=None)
        s.add_argument("--backend", choices=["udp","v4l2"], default=None)
        return s

    add_mode(sub, "horizontal")
    add_mode(sub, "vertical")

    start = sub.add_parser("start", help="Inicia streaming")
    start.add_argument("--mode", choices=["horizontal", "vertical"], required=True)
    start.add_argument("--preset", default=None)
    start.add_argument("--zoom", type=float, default=None)
    start.add_argument("--position", choices=["center", "left", "right"], default=None)
    start.add_argument("--offset-x", type=int, default=None)
    start.add_argument("--offset-y", type=int, default=None)
    start.add_argument("--enhance", action="store_true")
    start.add_argument("--no-enhance", action="store_true")
    start.add_argument("--dual", action="store_true")
    start.add_argument("--track", action="store_true")
    start.add_argument("--no-track", action="store_true")
    start.add_argument("--bg", choices=["none","blur","image","video"], default=None)
    start.add_argument("--bg-source", default=None)
    start.add_argument("--blur-strength", type=int, default=None)
    start.add_argument("--backend", choices=["udp","v4l2"], default=None)

    sub.add_parser("stop", help="Detiene streaming")
    st = sub.add_parser("status", help="Muestra estado")
    st.add_argument("--verbose", action="store_true")
    restart = sub.add_parser("restart", help="Reinicia último modo")
    restart.add_argument("--track", action="store_true")
    restart.add_argument("--no-track", action="store_true")
    restart.add_argument("--bg", choices=["none","blur","image","video"], default=None)
    restart.add_argument("--bg-source", default=None)
    restart.add_argument("--blur-strength", type=int, default=None)
    restart.add_argument("--backend", choices=["udp","v4l2"], default=None)
    sub.add_parser("doctor", help="Diagnóstico")
    logs = sub.add_parser("logs", help="Muestra logs")
    logs.add_argument("--follow", "-f", action="store_true")
    logs.add_argument("--tail", type=int, default=100)
    sub.add_parser("obs-info", help="Muestra configuración OBS")
    sub.add_parser("preview", help="Abre vista previa con ffplay")
    preset = sub.add_parser("preset", help="Aplica un preset")
    preset.add_argument("name")
    preset.add_argument("--dual", action="store_true")
    preset.add_argument("--enhance", action="store_true")
    preset.add_argument("--no-enhance", action="store_true")
    preset.add_argument("--track", action="store_true")
    preset.add_argument("--no-track", action="store_true")
    preset.add_argument("--bg", choices=["none","blur","image","video"], default=None)
    preset.add_argument("--bg-source", default=None)
    preset.add_argument("--blur-strength", type=int, default=None)
    frame = sub.add_parser("frame", help="Ajusta encuadre del modo activo")
    frame.add_argument("--zoom", type=float, default=None)
    frame.add_argument("--offset-x", type=int, default=None)
    frame.add_argument("--offset-y", type=int, default=None)
    frame.add_argument("--position", choices=["center", "left", "right"], default=None)
    frame.add_argument("--enhance", action="store_true")
    frame.add_argument("--no-enhance", action="store_true")
    sub.add_parser("calibrate", help="Abre calibración visual con ffplay")
    cfg = sub.add_parser("config", help="Configuración")
    cfg_sub = cfg.add_subparsers(dest="config_cmd", required=True)
    cfg_sub.add_parser("show")
    cfg_sub.add_parser("validate")
    cfg_sub.add_parser("path")
    sub.add_parser("help", help="Ayuda")
    return p


def _apply_preset(cfg: AppConfig, preset_name: str) -> str:
    p = cfg.presets.get(preset_name)
    if not p:
        raise ConfigError(f"Preset no encontrado: {preset_name}. Disponibles: {', '.join(sorted(cfg.presets))}")
    mode = p.mode
    m = cfg.horizontal if mode == "horizontal" else cfg.vertical
    m.width, m.height, m.zoom, m.position = p.width, p.height, p.zoom, p.position
    m.offset_x, m.offset_y = p.offset_x, p.offset_y
    cfg.stream.fps = p.fps
    cfg.stream.bitrate = p.bitrate
    cfg.image.enabled = bool(p.enhance)
    cfg.tracking.enabled = bool(getattr(p, "track", True))
    cfg.background.mode = getattr(p, "bg", "none")
    cfg.background.source_path = getattr(p, "bg_source", "")
    cfg.background.blur_strength = int(getattr(p, "blur_strength", cfg.background.blur_strength))
    return mode


def _apply_overrides(cfg: AppConfig, mode: str, args: argparse.Namespace) -> None:
    preset = getattr(args, "preset", None)
    if preset:
        mode_from_preset = _apply_preset(cfg, preset)
        if mode_from_preset != mode and mode in {"horizontal", "vertical"}:
            # explicit mode command wins as container, but preset settings still applied to its mode; keep requested mode
            pass
    m = cfg.horizontal if mode == "horizontal" else cfg.vertical
    if getattr(args, "zoom", None) is not None:
        m.zoom = args.zoom
    if getattr(args, "position", None) is not None:
        m.position = args.position
    if getattr(args, "offset_x", None) is not None:
        m.offset_x = args.offset_x
    if getattr(args, "offset_y", None) is not None:
        m.offset_y = args.offset_y
    if getattr(args, "ip", None):
        cfg.camera.ip = args.ip
    if getattr(args, "input_port", None):
        cfg.stream.input_port = args.input_port
    if getattr(args, "output_port", None):
        cfg.stream.output_port = args.output_port
    if getattr(args, "encoder", None):
        cfg.stream.encoder = args.encoder
    if getattr(args, "bitrate", None):
        cfg.stream.bitrate = args.bitrate
    if getattr(args, "fps", None):
        cfg.stream.fps = args.fps
    if getattr(args, "enhance", False):
        cfg.image.enabled = True
    if getattr(args, "no_enhance", False):
        cfg.image.enabled = False
    if getattr(args, "dual", False):
        cfg.stream.dual_output = True
    if getattr(args, "track", False):
        cfg.tracking.enabled = True
    if getattr(args, "no_track", False):
        cfg.tracking.enabled = False
    if getattr(args, "bg", None):
        cfg.background.mode = args.bg
    if getattr(args, "bg_source", None) is not None:
        cfg.background.source_path = args.bg_source
    if getattr(args, "blur_strength", None) is not None:
        cfg.background.blur_strength = args.blur_strength
    if getattr(args, "backend", None):
        cfg.stream.output_backend = args.backend
    validate_config(cfg)


def _resolve_camera(cfg: AppConfig, logger):
    info = discover_camera(cfg.camera.ip, cfg.camera.http_port, cfg.camera.timeout_seconds)
    if not info:
        raise CameraError("No se detectó una GoPro compatible. Verifica USB, red y energía.")
    logger.info("Cámara detectada en %s:%s", info.ip, info.http_port)
    return info


def _wait_udp_activity(port: int, timeout: float = 8.0) -> bool:
    # Best-effort: use ss to see if ffmpeg is bound/receiving is hard; check ffprobe quickly.
    url = f"udp://127.0.0.1:{port}?timeout=2000000"
    res = detect_input_resolution(url, timeout=min(timeout, 6.0))
    return res is not None


def _effective_mode(cfg: AppConfig, mode: str, args: argparse.Namespace) -> str:
    preset = getattr(args, "preset", None)
    if preset and preset in cfg.presets:
        return cfg.presets[preset].mode
    return mode


def cmd_start(mode: str, args: argparse.Namespace) -> int:
    cfg = load_config()
    ensure_config_file()
    logger = setup_logging(log_path(), cfg.logging.level)
    mode = _effective_mode(cfg, mode, args)
    _apply_overrides(cfg, mode, args)

    existing = load_managed(pid_path())
    if existing:
        print(f"Ya existe un proceso administrado (PID {existing.pid}, modo {existing.mode}). Usa 'gopro stop' o 'gopro restart'.", file=sys.stderr)
        return 1

    cam_info = _resolve_camera(cfg, logger)
    cam = GoProCamera(cam_info.ip, cam_info.http_port, cfg.camera.timeout_seconds)
    try:
        st = cam.status()
        logger.info("Estado cámara: %s", st.raw)
    except Exception as e:
        logger.warning("No se pudo leer estado de cámara: %s", e)

    m = cfg.horizontal if mode == "horizontal" else cfg.vertical
    input_url = f"udp://0.0.0.0:{cfg.stream.input_port}?fifo_size=1000000&overrun_nonfatal=1"
    preview_port = cfg.stream.output_port + 10
    preview_url = f"udp://127.0.0.1:{preview_port}?pkt_size=1316"
    output_backend = cfg.stream.output_backend
    output_url = f"udp://127.0.0.1:{cfg.stream.output_port}?pkt_size=1316"
    if output_backend == "v4l2":
        vdev = Path(cfg.stream.v4l2_device)
        if vdev.exists() and os.access(str(vdev), os.W_OK):
            output_url = str(vdev)
        else:
            print(f"Aviso: {vdev} no disponible/escribible, usando UDP.", file=sys.stderr)
            output_backend = "udp"
            output_url = f"udp://127.0.0.1:{cfg.stream.output_port}?pkt_size=1316"

    # Probe resolution from camera stream by briefly asking camera to start? Risky. Use fallback/default.
    probe_url = f"udp://0.0.0.0:{cfg.stream.input_port}?fifo_size=1000000&overrun_nonfatal=1"
    in_res = detect_input_resolution(probe_url, timeout=5.0)
    if not in_res:
        # start camera, then probe
        try:
            cam.start(port=cfg.stream.input_port, protocol="TS")
        except Exception as e:
            print(f"Error al iniciar streaming de GoPro: {e}", file=sys.stderr)
            return 1
        time.sleep(3)
        in_res = detect_input_resolution(probe_url, timeout=8.0)
    if not in_res:
        # fallback common GoPro mode
        in_res = (1920, 1080)
        logger.warning("No se pudo detectar resolución de entrada; usando fallback %sx%s", *in_res)

    encoder = select_encoder(cfg.stream.encoder)
    imgf = build_image_filter(cfg.image.enabled, cfg.image.contrast, cfg.image.brightness, cfg.image.saturation, cfg.image.sharpen, cfg.image.unsharp)
    dual_url = f"udp://127.0.0.1:{cfg.stream.dual_output_port}?pkt_size=1316" if cfg.stream.dual_output else None

    needs_worker = cfg.tracking.enabled or cfg.background.mode != "none"
    if needs_worker:
        try:
            import cv2, numpy  # noqa: F401
        except Exception as e:
            print(f"Modo track/bg requiere opencv-python-headless y numpy: {e}", file=sys.stderr)
            return 1
        cmd = [
            sys.executable, "-m", "gopro_controller.tracking_worker",
            "--input-url", input_url,
            "--output-url", output_url,
            "--preview-url", preview_url,
            "--mode", mode,
            "--out-w", str(m.width), "--out-h", str(m.height),
            "--fps", str(cfg.stream.fps),
            "--encoder", encoder, "--bitrate", cfg.stream.bitrate,
            "--smoothing", str(cfg.tracking.smoothing),
            "--deadzone", str(cfg.tracking.deadzone_px),
            "--headroom", str(cfg.tracking.headroom_ratio),
            "--min-zoom", str(cfg.tracking.min_zoom),
            "--max-zoom", str(cfg.tracking.max_zoom),
        ]
        if cfg.tracking.enabled:
            cmd.append("--track")
        else:
            cmd.append("--no-track")
        if not cfg.tracking.auto_zoom:
            cmd.append("--no-auto-zoom")
        cmd += ["--static-zoom", str(m.zoom), "--static-position", m.position,
                "--static-offset-x", str(m.offset_x), "--static-offset-y", str(m.offset_y)]
        cmd += ["--bg-mode", cfg.background.mode, "--bg-source", cfg.background.source_path,
                "--bg-blur-strength", str(cfg.background.blur_strength),
                "--bg-feather-px", str(cfg.background.feather_px),
                "--bg-temporal-smoothing", str(cfg.background.temporal_smoothing),
                "--bg-seg-width", str(cfg.background.seg_width),
                "--bg-erode-px", str(cfg.background.erode_px),
                "--bg-mask-threshold", str(cfg.background.mask_threshold),
                "--output-backend", output_backend]
        proc = start_process(cmd, pid_path(), mode, output_url, log_path())
    else:
        filt = build_filter(in_res[0], in_res[1], m.width, m.height, m.zoom, m.position, m.offset_x, m.offset_y, imgf)
        outputs = [("vout", output_url), ("vprev", preview_url)]
        if cfg.stream.dual_output and dual_url:
            outputs.append(("vdual", dual_url))
        split_n = len(outputs)
        split_labels = "".join(f"[{lbl}]" for lbl, _ in outputs)
        filter_complex = f"[0:v]{filt},split={split_n}{split_labels}"
        if cfg.stream.dual_output and dual_url:
            v = cfg.vertical
            vfilt = build_filter(in_res[0], in_res[1], v.width, v.height, v.zoom, v.position, v.offset_x, v.offset_y, imgf)
            filter_complex = f"[0:v]split=2[mainin][dualin];[mainin]{filt},split=2[vout][vprev];[dualin]{vfilt}[vdual]"
        cmd = [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "warning",
            "-fflags", "+nobuffer+discardcorrupt", "-flags", "low_delay",
            "-probesize", "32", "-analyzeduration", "0", "-max_delay", "0",
            "-f", "mpegts", "-i", input_url,
            "-filter_complex", filter_complex,
        ]
        def add_out(label, url, backend="udp"):
            if backend == "v4l2":
                return ["-map", f"[{label}]", "-an", "-r", str(cfg.stream.fps), "-pix_fmt", "yuv420p", "-f", "v4l2", url]
            c = ["-map", f"[{label}]", "-an", "-r", str(cfg.stream.fps), "-c:v", encoder]
            if encoder == "libx264":
                c += ["-preset", "ultrafast", "-tune", "zerolatency", "-threads", "4", "-bf", "0", "-b:v", cfg.stream.bitrate]
            elif encoder == "h264_vaapi":
                c += ["-vaapi_device", "/dev/dri/renderD128", "-bf", "0", "-b:v", cfg.stream.bitrate]
            else:
                c += ["-bf", "0", "-b:v", cfg.stream.bitrate]
            c += ["-pix_fmt", "yuv420p", "-g", str(max(1, cfg.stream.fps)), "-flush_packets", "1", "-max_delay", "0", "-muxdelay", "0", "-muxpreload", "0", "-f", "mpegts", url]
            return c
        cmd += add_out("vout", output_url, output_backend)
        cmd += add_out("vprev", preview_url, "udp")
        if cfg.stream.dual_output and dual_url:
            cmd += add_out("vdual", dual_url, "udp")
        proc = start_process(cmd, pid_path(), mode, output_url, log_path())
    time.sleep(1)
    # ensure camera streaming
    try:
        cam.start(port=cfg.stream.input_port, protocol="TS")
    except Exception as e:
        logger.warning("start() devolvió error (puede ya estar activo): %s", e)

    # verify ffmpeg still alive
    time.sleep(2)
    if not load_managed(pid_path()):
        print("FFmpeg no permaneció activo. Revisa 'gopro logs --tail 100'.", file=sys.stderr)
        return 1

    _state_write({
        "last_mode": mode, "last_preset": getattr(args, "preset", None), "camera_ip": cam_info.ip, "input_port": cfg.stream.input_port,
        "output_port": cfg.stream.output_port, "preview_port": preview_port,
        "dual_output": cfg.stream.dual_output, "dual_output_port": cfg.stream.dual_output_port,
        "encoder": encoder, "pid": proc.pid, "started_at": proc.started_at,
        "track": bool(cfg.tracking.enabled), "bg": cfg.background.mode, "bg_source": cfg.background.source_path,
        "backend": cfg.stream.output_backend,
    })
    enc_label = "rawvideo/v4l2" if output_backend == "v4l2" else encoder
    print(f"GoPro {mode} activa en {output_url} (PID {proc.pid}, encoder {enc_label}, entrada {in_res[0]}x{in_res[1]}).")
    if output_backend == "v4l2":
        print(f"OBS: fuente Dispositivo de captura de video (V4L2) -> {output_url}")
    print(f"Vista previa: udp://127.0.0.1:{preview_port}")
    return 0


def cmd_stop() -> int:
    cfg = load_config()
    logger = setup_logging(log_path(), cfg.logging.level)
    proc = load_managed(pid_path())
    stopped = stop_process(pid_path())
    cam_info = discover_camera(cfg.camera.ip, cfg.camera.http_port, cfg.camera.timeout_seconds)
    if cam_info:
        try:
            GoProCamera(cam_info.ip, cam_info.http_port, cfg.camera.timeout_seconds).stop()
        except Exception as e:
            logger.warning("No se pudo detener streaming en cámara: %s", e)
    if stopped:
        print("Proceso detenido.")
    else:
        print("No había proceso administrado activo.")
    st = _state_read(); st["stopped_at"] = time.time(); st["pid"] = None; _state_write(st)
    return 0


def cmd_status(verbose: bool = False) -> int:
    cfg = load_config()
    proc = load_managed(pid_path())
    cam_info = discover_camera(cfg.camera.ip, cfg.camera.http_port, cfg.camera.timeout_seconds)
    cam_status = None
    if cam_info:
        try:
            cam_status = GoProCamera(cam_info.ip, cam_info.http_port, cfg.camera.timeout_seconds).status().raw
        except Exception as e:
            cam_status = {"error": str(e)}
    state = {
        "camera_detected": bool(cam_info),
        "camera_ip": cam_info.ip if cam_info else None,
        "camera_interface": cam_info.interface if cam_info else None,
        "camera_status": cam_status,
        "ffmpeg_running": bool(proc),
        "ffmpeg_pid": proc.pid if proc else None,
        "mode": proc.mode if proc else _state_read().get("last_mode"),
        "input_port": cfg.stream.input_port,
        "output_port": cfg.stream.output_port,
        "config_path": str(config_path()),
        "log_path": str(log_path()),
    }
    if verbose:
        state["state_file"] = _state_read()
    print(json.dumps(state, ensure_ascii=False, indent=2))
    return 0


def cmd_restart(args: argparse.Namespace) -> int:
    st = _state_read()
    mode = st.get("last_mode")
    if not mode:
        print("No hay modo previo para reiniciar.", file=sys.stderr)
        return 1
    preset = st.get("last_preset")
    cmd_stop()
    track = getattr(args,'track',False)
    no_track = getattr(args,'no_track',False)
    bg = getattr(args,'bg',None)
    if not track and not no_track and st.get('track') is not None:
        track = bool(st.get('track'))
        no_track = not track
    if bg is None and st.get('bg'):
        bg = st.get('bg')
    bg_source = getattr(args,'bg_source',None)
    if bg_source is None and st.get('bg_source'):
        bg_source = st.get('bg_source')
    backend = getattr(args,'backend',None) or st.get('backend')
    ns = argparse.Namespace(preset=preset, zoom=None, position=None, offset_x=None, offset_y=None, ip=None, input_port=None, output_port=None, encoder=None, bitrate=None, fps=None,
                            enhance=False, no_enhance=False, dual=False,
                            track=track, no_track=no_track,
                            bg=bg, bg_source=bg_source, blur_strength=getattr(args,'blur_strength',None),
                            backend=backend)
    return cmd_start(mode, ns)


def cmd_preset(name: str, args: argparse.Namespace) -> int:
    cfg = load_config()
    if name not in cfg.presets:
        print(f"Preset no encontrado: {name}. Disponibles: {', '.join(sorted(cfg.presets))}", file=sys.stderr)
        return 2
    mode = cfg.presets[name].mode
    ns = argparse.Namespace(preset=name, zoom=None, position=None, offset_x=None, offset_y=None, ip=None, input_port=None, output_port=None, encoder=None, bitrate=None, fps=None,
                            enhance=getattr(args,'enhance',False), no_enhance=getattr(args,'no_enhance',False), dual=getattr(args,'dual',False),
                            track=getattr(args,'track',False), no_track=getattr(args,'no_track',False),
                            bg=getattr(args,'bg',None), bg_source=getattr(args,'bg_source',None), blur_strength=getattr(args,'blur_strength',None),
                            backend=getattr(args,'backend',None))
    # stop existing if running, then start
    if load_managed(pid_path()):
        cmd_stop()
    rc = cmd_start(mode, ns)
    if rc == 0:
        st = _state_read(); st['last_preset'] = name; _state_write(st)
    return rc


def cmd_frame(args: argparse.Namespace) -> int:
    st = _state_read()
    mode = st.get("last_mode")
    if not mode:
        print("No hay modo activo conocido. Inicia un modo primero.", file=sys.stderr)
        return 1
    cfg = load_config()
    m = cfg.horizontal if mode == "horizontal" else cfg.vertical
    if args.zoom is not None: m.zoom = args.zoom
    if args.offset_x is not None: m.offset_x = args.offset_x
    if args.offset_y is not None: m.offset_y = args.offset_y
    if args.position is not None: m.position = args.position
    if getattr(args,'enhance',False): cfg.image.enabled = True
    if getattr(args,'no_enhance',False): cfg.image.enabled = False
    validate_config(cfg)
    # persist these overrides to user config? better apply transiently by restarting with explicit args
    ns = argparse.Namespace(preset=st.get('last_preset'), zoom=m.zoom, position=m.position, offset_x=m.offset_x, offset_y=m.offset_y,
                            ip=None, input_port=None, output_port=None, encoder=None, bitrate=None, fps=None,
                            enhance=bool(cfg.image.enabled), no_enhance=bool(not cfg.image.enabled), dual=False,
                            track=getattr(args,'track',False), no_track=getattr(args,'no_track',False),
                            bg=getattr(args,'bg',None), bg_source=getattr(args,'bg_source',None), blur_strength=getattr(args,'blur_strength',None),
                            backend=getattr(args,'backend',None))
    if load_managed(pid_path()):
        cmd_stop()
    return cmd_start(mode, ns)


def cmd_doctor() -> int:
    ensure_config_file()
    cfg = load_config()
    checks = []
    def add(name, ok, detail):
        checks.append({"check": name, "ok": bool(ok), "detail": detail})
        status = "OK" if ok else "FAIL"
        print(f"[{status}] {name}: {detail}")

    add("Fedora", Path("/etc/fedora-release").exists() or Path("/etc/os-release").exists(), "os-release presente")
    add("Python", sys.version_info >= (3, 11), sys.version.split()[0])
    add("ffmpeg", shutil.which("ffmpeg") is not None, shutil.which("ffmpeg") or "no encontrado")
    add("ffprobe", shutil.which("ffprobe") is not None, shutil.which("ffprobe") or "no encontrado")
    add("ffplay", shutil.which("ffplay") is not None, shutil.which("ffplay") or "no encontrado")
    add("OBS", shutil.which("obs") is not None, shutil.which("obs") or "no encontrado")
    cam = discover_camera(cfg.camera.ip, cfg.camera.http_port, cfg.camera.timeout_seconds)
    add("GoPro detectada", cam is not None, f"{cam.ip}:{cam.http_port}" if cam else "no detectada")
    if cam:
        try:
            st = GoProCamera(cam.ip, cam.http_port, cfg.camera.timeout_seconds).status().raw
            add("API GoPro", True, str(st))
        except Exception as e:
            add("API GoPro", False, str(e))
    proc = load_managed(pid_path())
    add("Proceso FFmpeg administrado", proc is not None, f"PID {proc.pid}" if proc else "inactivo")
    add("Puerto entrada libre/uso", True, f"{cfg.stream.input_port} (verifica conflictos si falla streaming)")
    add("Puerto salida libre/uso", True, f"{cfg.stream.output_port}")
    from .video import available_h264_encoders
    enc = available_h264_encoders()
    add("Codificadores H.264", len(enc) > 0, ", ".join(enc) or "ninguno")
    vdev = Path(cfg.stream.v4l2_device)
    if vdev.exists():
        okv = os.access(str(vdev), os.W_OK)
        add("v4l2loopback", okv, f"{vdev} {'escribible' if okv else 'sin permiso de escritura'}")
    else:
        add("v4l2loopback", False, f"{vdev} no existe; sudo modprobe v4l2loopback devices=1 video_nr=10 card_label=\"GoPro OBS Virtual\" exclusive_caps=1")
    add("Config", config_path().exists(), str(config_path()))
    return 0 if all(c["ok"] for c in checks if c["check"] not in {"Proceso FFmpeg administrado"}) else 1


def cmd_logs(follow: bool, tail: int) -> int:
    p = log_path()
    if not p.exists():
        print(f"No hay logs en {p}")
        return 0
    if follow:
        cmd = ["tail", "-n", str(tail), "-f", str(p)]
        os.execvp("tail", cmd)
    lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
    for line in lines[-tail:]:
        print(line)
    return 0


def cmd_obs_info() -> int:
    cfg = load_config()
    st = _state_read()
    proc_ms = st.get("proc_ms")
    try:
        import json
        sp = Path(os.environ.get("XDG_STATE_HOME", str(Path.home()/".local/state"))) / "gopro-obs-controller" / "stats.json"
        if sp.exists():
            stats = json.loads(sp.read_text(encoding="utf-8"))
            if isinstance(stats.get("proc_ms"), (int, float)):
                proc_ms = float(stats["proc_ms"])
    except Exception:
        pass
    rec_audio_delay = 100
    if isinstance(proc_ms, (int, float)) and proc_ms > 0:
        rec_audio_delay = int(max(60, min(250, proc_ms + 60)))
    backend = cfg.stream.output_backend
    vdev = Path(cfg.stream.v4l2_device)
    if backend == "v4l2" and vdev.exists() and os.access(str(vdev), os.W_OK):
        print("OBS Studio > Fuente > Dispositivo de captura de video (V4L2)")
        print(f"  Dispositivo: {cfg.stream.v4l2_device} (GoPro OBS Virtual)")
        print("  Desactivar búfer: Activado (si aparece)")
        print("  Mantener formato/latencia mínima en OBS")
    else:
        print("OBS Studio > Fuente > Multimedia")
        print("  Archivo local: Desactivado")
        print(f"  Entrada: udp://@:{cfg.stream.output_port}?pkt_size=1316")
        print("  Formato de entrada: mpegts")
        print("  Almacenamiento en búfer de red: 0 MB (desactivar para latencia mínima)")
        print("  Reiniciar reproducción al activarse: Activado")
        print("  Usar decodificación por hardware cuando esté disponible: Activado")
        print("  Cerrar archivo cuando esté inactivo: Desactivado")
        if backend == "v4l2":
            print(f"  Nota: {cfg.stream.v4l2_device} no disponible; fallback UDP activo.")
            print("  Para V4L2: sudo modprobe v4l2loopback devices=1 video_nr=10 card_label=\"GoPro OBS Virtual\" exclusive_caps=1")
    print("")
    print("Audio > Mezclador de audio > engranaje > Propiedades de audio avanzadas")
    rec_audio_delay = max(rec_audio_delay, 120)
    print(f"  Desfase de sincronización recomendado: {rec_audio_delay} ms (ajusta según tu micrófono)")
    if isinstance(proc_ms, (int, float)):
        print(f"  Telemetría worker proc_ms: {proc_ms:.1f} ms")
    print("")
    print("Lienzo horizontal: 1920x1080")
    print("Lienzo vertical: 1080x1920")
    return 0


def cmd_preview() -> int:
    cfg = load_config()
    st = _state_read()
    port = int(st.get("preview_port", cfg.stream.output_port + 10))
    if not shutil.which("ffplay"):
        print("ffplay no está instalado.", file=sys.stderr)
        return 1
    url = f"udp://@:{port}?fifo_size=1000000&overrun_nonfatal=1"
    cmd = ["ffplay", "-hide_banner", "-loglevel", "warning", "-fflags", "nobuffer", "-flags", "low_delay", "-f", "mpegts", url]
    os.execvp("ffplay", cmd)


def cmd_calibrate() -> int:
    cfg = load_config()
    st = _state_read()
    mode = st.get("last_mode", "horizontal")
    m = cfg.horizontal if mode == "horizontal" else cfg.vertical
    if not shutil.which("ffplay") or not shutil.which("ffmpeg"):
        print("ffplay/ffmpeg no están instalados.", file=sys.stderr)
        return 1
    # Use preview port if active, else build a temporary calibrate pipeline from camera? Simpler: require active stream.
    port = int(st.get("preview_port", cfg.stream.output_port + 10))
    url = f"udp://@:{port}?fifo_size=1000000&overrun_nonfatal=1"
    # Draw guides over preview stream in ffplay filter
    vf = "drawgrid=w=iw/3:h=ih/3:t=2:c=white@0.35"
    if mode == "horizontal":
        # show 9:16 safe crop area
        vf += ",drawbox=x=(iw-iw*9/16)/2:y=0:w=iw*9/16:h=ih:color=yellow@0.8:t=3"
    cmd = ["ffplay", "-hide_banner", "-loglevel", "warning", "-fflags", "nobuffer", "-flags", "low_delay", "-vf", vf, "-f", "mpegts", url]
    print("Calibración: grid tercios + guía 9:16 (si horizontal). Ctrl+C para salir.")
    os.execvp("ffplay", cmd)


def cmd_config(action: str) -> int:
    if action == "path":
        print(config_path())
        return 0
    if action == "show":
        cfg = load_config()
        print(render_toml(cfg))
        return 0
    if action == "validate":
        load_config()
        print("OK")
        return 0
    print("Acción de config desconocida", file=sys.stderr)
    return 2


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "help":
            parser.print_help()
            return 0
        if args.command in {"horizontal", "vertical"}:
            return cmd_start(args.command, args)
        if args.command == "start":
            return cmd_start(args.mode, args)
        if args.command == "stop":
            return cmd_stop()
        if args.command == "status":
            return cmd_status(args.verbose)
        if args.command == "restart":
            return cmd_restart(args)
        if args.command == "doctor":
            return cmd_doctor()
        if args.command == "logs":
            return cmd_logs(args.follow, args.tail)
        if args.command == "obs-info":
            return cmd_obs_info()
        if args.command == "preview":
            return cmd_preview()
        if args.command == "config":
            return cmd_config(args.config_cmd)
        if args.command == "preset":
            return cmd_preset(args.name, args)
        if args.command == "frame":
            return cmd_frame(args)
        if args.command == "calibrate":
            return cmd_calibrate()
        parser.print_help()
        return 2
    except ConfigError as e:
        print(f"Error de configuración: {e}", file=sys.stderr)
        return 2
    except CameraError as e:
        print(f"Error de cámara: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Interrumpido", file=sys.stderr)
        return 130
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
