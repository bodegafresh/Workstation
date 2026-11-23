from pathlib import Path
import pytest
from gopro_controller.config import AppConfig, ConfigError, load_config, render_toml, validate_config


def test_defaults_valid():
    cfg = AppConfig()
    validate_config(cfg)


def test_invalid_port():
    cfg = AppConfig()
    cfg.stream.input_port = 70000
    with pytest.raises(ConfigError):
        validate_config(cfg)


def test_same_ports():
    cfg = AppConfig()
    cfg.stream.output_port = cfg.stream.input_port
    with pytest.raises(ConfigError):
        validate_config(cfg)


def test_invalid_zoom():
    cfg = AppConfig()
    cfg.horizontal.zoom = 0.1
    with pytest.raises(ConfigError):
        validate_config(cfg)


def test_load_missing_uses_defaults(tmp_path: Path):
    cfg = load_config(tmp_path / "missing.toml")
    assert cfg.camera.ip == "auto"
    assert cfg.horizontal.width == 1920


def test_render_roundtrip(tmp_path: Path):
    cfg = AppConfig()
    p = tmp_path / "config.toml"
    p.write_text(render_toml(cfg), encoding="utf-8")
    loaded = load_config(p)
    assert loaded.vertical.height == 1920
