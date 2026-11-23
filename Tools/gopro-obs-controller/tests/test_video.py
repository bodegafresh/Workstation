from gopro_controller.video import compute_crop, build_filter, even


def test_even():
    assert even(1919) == 1918


def test_horizontal_crop_16_9():
    cw, ch, x, y = compute_crop(1920, 1080, 1920, 1080, 1.5, "center", 0, 0)
    assert cw / ch == 1920 / 1080
    assert cw <= 1920 and ch <= 1080
    assert x >= 0 and y >= 0


def test_vertical_crop_9_16():
    cw, ch, x, y = compute_crop(1920, 1080, 1080, 1920, 1.0, "center", 0, 0)
    assert abs((cw / ch) - (1080 / 1920)) < 0.01
    assert cw <= 1920 and ch <= 1080


def test_offset_clamped():
    cw, ch, x, y = compute_crop(1920, 1080, 1080, 1920, 1.0, "right", 9999, 9999)
    assert x + cw <= 1920
    assert y + ch <= 1080


def test_build_filter_contains_crop_scale():
    f = build_filter(1920, 1080, 1080, 1920, 1.2, "center", 0, 0)
    assert "crop=" in f
    assert "scale=1080:1920" in f
    assert "setsar=1" in f
