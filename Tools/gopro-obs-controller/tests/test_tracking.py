from gopro_controller.tracking import TrackingConfig, clamp_crop, smooth_crop_bounded, target_crop_from_face


def test_clamp_crop_bounds():
    c = clamp_crop(-10, -10, 5000, 5000, 1920, 1080)
    assert c.x >= 0 and c.y >= 0
    assert c.x + c.w <= 1920
    assert c.y + c.h <= 1080
    assert c.w % 2 == 0 and c.h % 2 == 0


def test_target_crop_no_face_center():
    cfg = TrackingConfig()
    c = target_crop_from_face(None, 1920, 1080, 1920, 1080, cfg, None)
    assert c.w > 0 and c.h > 0
    assert abs((c.x + c.w / 2) - 960) < 50


def test_smooth_deadzone_keeps_prev():
    cfg = TrackingConfig(deadzone_px=40, smoothing=0.1)
    prev = clamp_crop(100, 100, 640, 360, 1920, 1080)
    target = clamp_crop(110, 110, 640, 360, 1920, 1080)
    out = smooth_crop_bounded(prev, target, cfg, 1920, 1080)
    assert out == prev


def test_smooth_moves_toward_target():
    cfg = TrackingConfig(deadzone_px=5, smoothing=0.5)
    prev = clamp_crop(100, 100, 640, 360, 1920, 1080)
    target = clamp_crop(200, 200, 640, 360, 1920, 1080)
    out = smooth_crop_bounded(prev, target, cfg, 1920, 1080)
    assert out.x > prev.x and out.y > prev.y
    assert out.x < target.x and out.y < target.y
