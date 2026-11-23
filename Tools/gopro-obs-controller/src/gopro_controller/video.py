from __future__ import annotations

from dataclasses import dataclass
from shutil import which
import subprocess


@dataclass
class VideoPlan:
    mode: str
    input_url: str
    output_url: str
    width: int
    height: int
    fps: int
    zoom: float
    position: str
    offset_x: int
    offset_y: int
    encoder: str
    bitrate: str
    filter_graph: str


def even(x: int) -> int:
    x = int(x)
    return x if x % 2 == 0 else x - 1


def compute_crop(in_w: int, in_h: int, out_w: int, out_h: int, zoom: float, position: str, offset_x: int, offset_y: int) -> tuple[int, int, int, int]:
    if in_w <= 0 or in_h <= 0:
        raise ValueError("Resolución de entrada inválida")
    if zoom <= 0:
        raise ValueError("Zoom inválido")
    target_ar = out_w / out_h
    # base crop before zoom: largest area matching target AR
    base_w = in_w
    base_h = int(in_w / target_ar)
    if base_h > in_h:
        base_h = in_h
        base_w = int(in_h * target_ar)
    # apply zoom by reducing crop size
    crop_w = int(base_w / zoom)
    crop_h = int(base_h / zoom)
    crop_w = max(2, even(min(crop_w, in_w)))
    crop_h = max(2, even(min(crop_h, in_h)))
    # recompute to exact AR
    if crop_w / crop_h > target_ar:
        crop_w = even(int(crop_h * target_ar))
    else:
        crop_h = even(int(crop_w / target_ar))
    crop_w = max(2, min(crop_w, in_w))
    crop_h = max(2, min(crop_h, in_h))

    if position == "left":
        x = 0
    elif position == "right":
        x = in_w - crop_w
    else:
        x = (in_w - crop_w) // 2
    y = (in_h - crop_h) // 2
    x += offset_x
    y += offset_y
    x = max(0, min(x, in_w - crop_w))
    y = max(0, min(y, in_h - crop_h))
    return even(crop_w), even(crop_h), even(x), even(y)


def build_image_filter(enabled: bool, contrast: float, brightness: float, saturation: float, sharpen: bool, unsharp: str) -> str:
    if not enabled:
        return ""
    parts = [f"eq=contrast={contrast}:brightness={brightness}:saturation={saturation}"]
    if sharpen and unsharp:
        parts.append(f"unsharp={unsharp}")
    return ",".join(parts)


def build_filter(in_w: int, in_h: int, out_w: int, out_h: int, zoom: float, position: str, offset_x: int, offset_y: int, image_filter: str = "") -> str:
    cw, ch, x, y = compute_crop(in_w, in_h, out_w, out_h, zoom, position, offset_x, offset_y)
    chain = [f"crop={cw}:{ch}:{x}:{y}", f"scale={out_w}:{out_h}"]
    if image_filter:
        chain.append(image_filter)
    chain.append("setsar=1")
    return ",".join(chain)


def build_calibrate_filter(in_w: int, in_h: int, out_w: int, out_h: int, zoom: float, position: str, offset_x: int, offset_y: int, image_filter: str = "") -> str:
    base = build_filter(in_w, in_h, out_w, out_h, zoom, position, offset_x, offset_y, image_filter)
    # rule of thirds grid
    grid = f"drawgrid=w=iw/3:h=ih/3:t=2:c=white@0.35"
    # safe 9:16 center guide when in horizontal
    if out_w >= out_h:
        gw = int(out_h * 9 / 16)
        gw = even(max(2, min(gw, out_w - 4)))
        gx = (out_w - gw) // 2
        guide = f"drawbox=x={gx}:y=0:w={gw}:h={out_h}:color=yellow@0.8:t=3"
        return f"{base},{grid},{guide}"
    return f"{base},{grid}"


def detect_input_resolution(input_url: str, timeout: float = 8.0) -> tuple[int, int] | None:
    if not which("ffprobe"):
        return None
    cmd = [
        "ffprobe", "-v", "error",
        "-fflags", "nobuffer",
        "-analyzeduration", "1000000", "-probesize", "1000000",
        "-select_streams", "v:0",
        "-show_entries", "stream=width,height", "-of", "csv=p=0:s=x",
        input_url,
    ]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
    except Exception:
        return None
    out = p.stdout.strip().splitlines()
    if not out:
        return None
    token = out[0].strip()
    if "x" not in token:
        return None
    try:
        w, h = token.split("x", 1)
        return int(w), int(h)
    except Exception:
        return None


def available_h264_encoders() -> list[str]:
    if not which("ffmpeg"):
        return []
    try:
        p = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"], capture_output=True, text=True, timeout=5, check=False)
    except Exception:
        return []
    enc = []
    for line in p.stdout.splitlines():
        line = line.strip()
        for name in ("libx264", "h264_vaapi", "h264_v4l2m2m", "h264_amf", "h264_nvenc", "libopenh264"):
            if line.endswith(name) or f" {name} " in f" {line} ":
                if name not in enc:
                    enc.append(name)
    return enc


def select_encoder(requested: str) -> str:
    enc = available_h264_encoders()
    if requested and requested != "auto":
        if requested not in enc:
            raise ValueError(f"Codificador no disponible: {requested}. Disponibles: {', '.join(enc) or 'ninguno'}")
        return requested
    for name in ("libx264", "libopenh264", "h264_vaapi"):
        if name in enc:
            return name
    return enc[0] if enc else "libx264"


def build_ffmpeg_cmd(plan: VideoPlan, output_backend: str = "udp") -> list[str]:
    if output_backend == "v4l2":
        return [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "warning",
            "-fflags", "+nobuffer+discardcorrupt", "-flags", "low_delay",
            "-probesize", "32", "-analyzeduration", "0", "-max_delay", "0",
            "-f", "mpegts", "-i", plan.input_url,
            "-an", "-vf", f"{plan.filter_graph},format=yuv420p",
            "-r", str(plan.fps),
            "-f", "v4l2", plan.output_url,
        ]
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "warning",
        "-fflags", "nobuffer", "-flags", "low_delay",
        "-max_delay", "0", "-probesize", "32", "-analyzeduration", "0",
        "-f", "mpegts",
        "-i", plan.input_url,
        "-an",
        "-vf", plan.filter_graph,
        "-r", str(plan.fps),
        "-c:v", plan.encoder,
    ]
    if plan.encoder == "libx264":
        cmd += ["-preset", "ultrafast", "-tune", "zerolatency", "-threads", "4", "-bf", "0", "-b:v", plan.bitrate, "-pix_fmt", "yuv420p"]
    elif plan.encoder == "h264_vaapi":
        cmd = [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "warning",
            "-fflags", "nobuffer", "-flags", "low_delay",
            "-max_delay", "0", "-probesize", "32", "-analyzeduration", "0",
            "-f", "mpegts", "-i", plan.input_url, "-an",
            "-vf", f"{plan.filter_graph},format=nv12,hwupload",
            "-r", str(plan.fps), "-c:v", "h264_vaapi", "-vaapi_device", "/dev/dri/renderD128",
            "-bf", "0", "-b:v", plan.bitrate, "-g", str(max(1, plan.fps)),
            "-flush_packets", "1", "-max_delay", "0", "-muxdelay", "0", "-muxpreload", "0",
            "-f", "mpegts", plan.output_url,
        ]
        return cmd
    else:
        cmd += ["-bf", "0", "-b:v", plan.bitrate, "-pix_fmt", "yuv420p"]
    cmd += [
        "-g", str(max(1, plan.fps)), "-flush_packets", "1",
        "-max_delay", "0", "-muxdelay", "0", "-muxpreload", "0",
        "-f", "mpegts", plan.output_url,
    ]
    return cmd
