from gopro_controller.config import AppConfig, ConfigError, load_config, validate_config
from gopro_controller.video import build_filter, build_image_filter, build_calibrate_filter
import pytest


def test_default_presets_present():
    cfg = AppConfig()
    assert {"live", "meet", "shorts", "coding"} <= set(cfg.presets.keys())


def test_preset_validation_bad_mode():
    cfg = AppConfig()
    cfg.presets["live"].mode = "bad"
    with pytest.raises(ConfigError):
        validate_config(cfg)


def test_image_filter_disabled():
    assert build_image_filter(False, 1.0, 0.0, 1.0, False, "5:5:0.5:5:5:0.0") == ""


def test_image_filter_enabled():
    f = build_image_filter(True, 1.06, -0.03, 1.08, True, "5:5:0.5:5:5:0.0")
    assert "eq=contrast=1.06:brightness=-0.03:saturation=1.08" in f
    assert "unsharp=5:5:0.5:5:5:0.0" in f


def test_build_filter_with_image():
    f = build_filter(1920, 1080, 1920, 1080, 1.5, "center", 0, 0, "eq=contrast=1.06:brightness=-0.03:saturation=1.08")
    assert "crop=" in f
    assert "eq=contrast=" in f
    assert f.endswith("setsar=1")


def test_calibrate_filter_has_guides():
    f = build_calibrate_filter(1920, 1080, 1920, 1080, 1.5, "center", 0, 0, "")
    assert "drawgrid=" in f
    assert "drawbox=" in f


def test_load_config_preserves_user_preset(tmp_path):
    p = tmp_path / "config.toml"
    p.write_text("""[presets.live]
mode = "horizontal"
width = 1920
height = 1080
zoom = 2.0
position = "center"
offset_x = 0
offset_y = 55
fps = 30
bitrate = "10M"
enhance = true
""", encoding="utf-8")
    cfg = load_config(p)
    assert cfg.presets["live"].zoom == 2.0
    assert cfg.presets["live"].offset_y == 55
    assert "meet" in cfg.presets

def test_default_presets_track_bg_defaults():
    from gopro_controller.config import default_presets
    p = default_presets()
    assert p["live"].track is True and p["live"].bg == "none"
    assert p["meet"].track is True and p["meet"].bg == "blur"
    assert p["shorts"].track is True and p["shorts"].bg == "none"
    assert p["coding"].track is True and p["coding"].bg == "none"
