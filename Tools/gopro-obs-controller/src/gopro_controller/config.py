from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, asdict, field
from pathlib import Path
from typing import Any

APP_NAME = "gopro-obs-controller"


def xdg_config_home() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))


def xdg_state_home() -> Path:
    return Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local" / "state"))


def xdg_runtime_dir() -> Path:
    return Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"))


def config_dir() -> Path:
    return xdg_config_home() / APP_NAME


def config_path() -> Path:
    return config_dir() / "config.toml"


def state_dir() -> Path:
    return xdg_state_home() / APP_NAME


def runtime_dir() -> Path:
    return xdg_runtime_dir() / APP_NAME


def log_path() -> Path:
    return state_dir() / "gopro-controller.log"


def pid_path() -> Path:
    return runtime_dir() / "gopro-controller.pid"


def state_path() -> Path:
    return state_dir() / "state.json"


@dataclass
class CameraConfig:
    ip: str = "auto"
    http_port: int = 8080
    interface: str = "auto"
    timeout_seconds: int = 5


@dataclass
class StreamConfig:
    input_port: int = 8556
    output_port: int = 8557
    fps: int = 30
    encoder: str = "auto"
    bitrate: str = "6M"
    dual_output: bool = False
    dual_output_port: int = 8559
    output_backend: str = "v4l2"  # udp|v4l2
    v4l2_device: str = "/dev/video10"


@dataclass
class ModeConfig:
    width: int
    height: int
    zoom: float
    position: str = "center"
    offset_x: int = 0
    offset_y: int = 0


@dataclass
class ImageConfig:
    enabled: bool = False
    contrast: float = 1.06
    brightness: float = -0.03
    saturation: float = 1.08
    sharpen: bool = False
    unsharp: str = "5:5:0.5:5:5:0.0"


@dataclass
class PresetConfig:
    mode: str
    width: int
    height: int
    zoom: float
    position: str = "center"
    offset_x: int = 0
    offset_y: int = 0
    fps: int = 30
    bitrate: str = "6M"
    enhance: bool = False
    track: bool = True
    bg: str = "none"
    bg_source: str = ""
    blur_strength: int = 25


@dataclass
class TrackingConfig:
    enabled: bool = False
    smoothing: float = 0.08
    deadzone_px: int = 35
    headroom_ratio: float = 0.28
    auto_zoom: bool = True
    min_zoom: float = 1.4
    max_zoom: float = 2.1
    background_blur: bool = False
    blur_strength: int = 21


@dataclass
class BackgroundConfig:
    mode: str = "none"
    source_path: str = ""
    blur_strength: int = 25
    feather_px: int = 3
    temporal_smoothing: float = 0.6
    seg_width: int = 384
    erode_px: int = 0
    mask_threshold: float = 0.45


@dataclass
class LoggingConfig:
    level: str = "INFO"


def default_presets() -> dict[str, PresetConfig]:
    return {
        "live": PresetConfig("horizontal", 1920, 1080, 1.75, "center", 0, 40, 30, "8M", False, True, "none", "", 25),
        "meet": PresetConfig("horizontal", 1280, 720, 1.65, "center", 0, 20, 30, "4M", False, True, "blur", "", 25),
        "shorts": PresetConfig("vertical", 1080, 1920, 1.15, "center", 0, 0, 30, "8M", False, True, "none", "", 25),
        "coding": PresetConfig("horizontal", 1920, 1080, 1.95, "center", 0, 0, 30, "6M", False, True, "none", "", 25),
    }


@dataclass
class AppConfig:
    camera: CameraConfig = field(default_factory=CameraConfig)
    stream: StreamConfig = field(default_factory=StreamConfig)
    horizontal: ModeConfig = field(
        default_factory=lambda: ModeConfig(1920, 1080, 1.5, "center", 0, 0)
    )
    vertical: ModeConfig = field(
        default_factory=lambda: ModeConfig(1080, 1920, 1.0, "center", 0, 0)
    )
    image: ImageConfig = field(default_factory=ImageConfig)
    tracking: TrackingConfig = field(default_factory=TrackingConfig)
    background: BackgroundConfig = field(default_factory=BackgroundConfig)
    logging: LoggingConfig = field(default_factory=LoggingConfig)
    presets: dict[str, PresetConfig] = field(default_factory=default_presets)


DEFAULT_CONFIG = AppConfig()


class ConfigError(ValueError):
    pass


def _merge_dict(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge_dict(out[k], v)
        else:
            out[k] = v
    return out


def _as_dict(cfg: AppConfig) -> dict[str, Any]:
    return asdict(cfg)


def _load_presets(data: dict[str, Any]) -> dict[str, PresetConfig]:
    presets = default_presets()
    raw = data.get("presets", {})
    if isinstance(raw, dict):
        for name, pv in raw.items():
            if not isinstance(pv, dict):
                continue
            base = presets.get(name, PresetConfig("horizontal", 1920, 1080, 1.5))
            merged = _merge_dict(asdict(base), pv)
            presets[name] = PresetConfig(**merged)
    return presets


def load_config(path: Path | None = None) -> AppConfig:
    p = path or config_path()
    data = _as_dict(DEFAULT_CONFIG)
    if p.exists():
        with p.open("rb") as f:
            loaded = tomllib.load(f)
        if not isinstance(loaded, dict):
            raise ConfigError("Configuración TOML inválida")
        data = _merge_dict(data, loaded)
    cfg = AppConfig(
        camera=CameraConfig(**data.get("camera", {})),
        stream=StreamConfig(**data.get("stream", {})),
        horizontal=ModeConfig(**data.get("horizontal", {})),
        vertical=ModeConfig(**data.get("vertical", {})),
        image=ImageConfig(**data.get("image", {})),
        tracking=TrackingConfig(**data.get("tracking", {})),
        background=BackgroundConfig(**data.get("background", {})),
        logging=LoggingConfig(**data.get("logging", {})),
        presets=_load_presets(data),
    )
    validate_config(cfg)
    return cfg


def ensure_config_file(path: Path | None = None) -> Path:
    p = path or config_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    if not p.exists():
        p.write_text(render_toml(DEFAULT_CONFIG), encoding="utf-8")
    return p


def _toml_value(v: Any) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return str(v)
    if isinstance(v, str):
        esc = v.replace("\\", "\\\\").replace('"', '\\"')
        return f'"{esc}"'
    raise ConfigError(f"Tipo TOML no soportado: {type(v)!r}")


def render_toml(cfg: AppConfig) -> str:
    d = _as_dict(cfg)
    lines: list[str] = []
    for section, values in d.items():
        if section == "presets" and isinstance(values, dict):
            for pname, pv in values.items():
                lines.append(f"[presets.{pname}]")
                for k, v in pv.items():
                    lines.append(f"{k} = {_toml_value(v)}")
                lines.append("")
            continue
        lines.append(f"[{section}]")
        for k, v in values.items():
            lines.append(f"{k} = {_toml_value(v)}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def validate_config(cfg: AppConfig) -> None:
    c, s = cfg.camera, cfg.stream
    if c.ip != "auto":
        parts = c.ip.split(".")
        if len(parts) != 4 or not all(p.isdigit() and 0 <= int(p) <= 255 for p in parts):
            raise ConfigError(f"IP de cámara inválida: {c.ip}")
    if not (1 <= c.http_port <= 65535):
        raise ConfigError("http_port fuera de rango")
    if not (1 <= c.timeout_seconds <= 60):
        raise ConfigError("timeout_seconds fuera de rango")
    for name, port in ("input_port", s.input_port), ("output_port", s.output_port), ("dual_output_port", s.dual_output_port):
        if not (1 <= port <= 65535):
            raise ConfigError(f"{name} fuera de rango")
    if len({s.input_port, s.output_port, s.dual_output_port}) < 3:
        raise ConfigError("Puertos de stream deben ser distintos")
    if not (1 <= s.fps <= 120):
        raise ConfigError("fps fuera de rango")
    if not isinstance(s.bitrate, str) or not s.bitrate:
        raise ConfigError("bitrate inválido")
    if s.output_backend not in {"udp", "v4l2"}:
        raise ConfigError("stream.output_backend inválido")
    if cfg.logging.level.upper() not in {"DEBUG", "INFO", "WARNING", "ERROR"}:
        raise ConfigError("nivel de logging inválido")
    for name, m in ("horizontal", cfg.horizontal), ("vertical", cfg.vertical):
        _validate_mode(name, m)
    _validate_image(cfg.image)
    _validate_tracking(cfg.tracking)
    _validate_background(cfg.background)
    for name, p in cfg.presets.items():
        _validate_preset(name, p)


def _validate_mode(name: str, m: ModeConfig) -> None:
    if not (320 <= m.width <= 3840):
        raise ConfigError(f"{name}.width fuera de rango")
    if not (320 <= m.height <= 3840):
        raise ConfigError(f"{name}.height fuera de rango")
    if m.width % 2 or m.height % 2:
        raise ConfigError(f"{name}: dimensiones deben ser pares")
    if not (0.5 <= m.zoom <= 4.0):
        raise ConfigError(f"{name}.zoom fuera de rango")
    if m.position not in {"center", "left", "right"}:
        raise ConfigError(f"{name}.position inválida")
    if abs(m.offset_x) > 5000 or abs(m.offset_y) > 5000:
        raise ConfigError(f"{name}.offset fuera de rango")


def _validate_image(img: ImageConfig) -> None:
    if not (0.0 <= img.contrast <= 3.0):
        raise ConfigError("image.contrast fuera de rango")
    if not (-1.0 <= img.brightness <= 1.0):
        raise ConfigError("image.brightness fuera de rango")
    if not (0.0 <= img.saturation <= 3.0):
        raise ConfigError("image.saturation fuera de rango")
    if not isinstance(img.unsharp, str) or not img.unsharp:
        raise ConfigError("image.unsharp inválido")


def _validate_tracking(t: TrackingConfig) -> None:
    if not (0.01 <= t.smoothing <= 1.0):
        raise ConfigError("tracking.smoothing fuera de rango")
    if not (0 <= t.deadzone_px <= 500):
        raise ConfigError("tracking.deadzone_px fuera de rango")
    if not (0.0 <= t.headroom_ratio <= 1.0):
        raise ConfigError("tracking.headroom_ratio fuera de rango")
    if not (0.5 <= t.min_zoom <= 4.0) or not (0.5 <= t.max_zoom <= 4.0):
        raise ConfigError("tracking.min_zoom/max_zoom fuera de rango")
    if t.min_zoom > t.max_zoom:
        raise ConfigError("tracking.min_zoom > max_zoom")
    if not (1 <= t.blur_strength <= 101):
        raise ConfigError("tracking.blur_strength fuera de rango")


def _validate_background(b: BackgroundConfig) -> None:
    if b.mode not in {"none", "blur", "image", "video"}:
        raise ConfigError("background.mode inválido")
    if b.mode in {"image", "video"} and not b.source_path:
        raise ConfigError("background.source_path requerido para image/video")
    if b.mode in {"image", "video"}:
        pth = Path(b.source_path).expanduser()
        if not pth.exists():
            raise ConfigError(f"background.source_path no existe: {pth}")
    if not (3 <= b.blur_strength <= 101):
        raise ConfigError("background.blur_strength fuera de rango")
    if not (0 <= b.feather_px <= 51):
        raise ConfigError("background.feather_px fuera de rango")
    if not (0.0 <= b.temporal_smoothing <= 0.95):
        raise ConfigError("background.temporal_smoothing fuera de rango")
    if not (128 <= b.seg_width <= 1024):
        raise ConfigError("background.seg_width fuera de rango")
    if not (0 <= b.erode_px <= 10):
        raise ConfigError("background.erode_px fuera de rango")
    if not (0.0 <= b.mask_threshold <= 0.9):
        raise ConfigError("background.mask_threshold fuera de rango")


def _validate_preset(name: str, p: PresetConfig) -> None:
    if p.mode not in {"horizontal", "vertical"}:
        raise ConfigError(f"preset {name}: modo inválido")
    m = ModeConfig(p.width, p.height, p.zoom, p.position, p.offset_x, p.offset_y)
    _validate_mode(f"preset.{name}", m)
    if not (1 <= p.fps <= 120):
        raise ConfigError(f"preset {name}: fps fuera de rango")
    if not isinstance(p.bitrate, str) or not p.bitrate:
        raise ConfigError(f"preset {name}: bitrate inválido")
    if p.bg not in {"none", "blur", "image", "video"}:
        raise ConfigError(f"preset {name}: bg inválido")
    if p.bg in {"image", "video"} and not p.bg_source:
        # allow empty in preset, CLI may provide; but validate if set to nonexistent? skip strict existence here
        pass
