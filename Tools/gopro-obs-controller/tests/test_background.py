import numpy as np
import cv2
from gopro_controller.background import normalize_blur_strength, smooth_mask, composite_background, resize_cover, refine_mask


def test_normalize_blur_strength_odd():
    assert normalize_blur_strength(24) == 25
    assert normalize_blur_strength(3) == 3


def test_smooth_mask_temporal():
    prev = np.zeros((4,4), dtype=np.float32)
    cur = np.ones((4,4), dtype=np.float32)
    out = smooth_mask(prev, cur, 0.5)
    assert np.allclose(out, 0.5)


def test_composite_background_blur():
    frame = np.full((10,10,3), 200, dtype=np.uint8)
    mask = np.zeros((10,10), dtype=np.float32)
    mask[:, :5] = 1.0
    out = composite_background(frame, mask, None, 3)
    assert out.shape == frame.shape
    assert out.dtype == np.uint8


def test_resize_cover_shape():
    img = np.zeros((100,200,3), dtype=np.uint8)
    out = resize_cover(img, 1080, 1920)
    assert out.shape == (1920,1080,3)


def test_refine_mask_erodes_and_thresholds():
    m = np.zeros((40,40), dtype=np.float32)
    m[15:25,15:25] = 1.0
    m[14,15:25] = 0.3  # edge halo
    out = refine_mask(m, feather_px=3, erode_px=1, threshold=0.25)
    assert out.shape == m.shape
    assert out.min() >= 0.0 and out.max() <= 1.0
    # border should be pushed down relative to original halo
    assert out[14,20] < 0.3
