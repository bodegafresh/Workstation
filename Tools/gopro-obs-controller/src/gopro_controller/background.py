from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import cv2
import numpy as np


@dataclass
class BackgroundConfig:
    mode: str = "none"  # none|blur|image|video
    source_path: str = ""
    blur_strength: int = 25
    feather_px: int = 3
    temporal_smoothing: float = 0.6
    seg_width: int = 384
    erode_px: int = 0
    mask_threshold: float = 0.45


def normalize_blur_strength(v: int) -> int:
    v = max(3, int(v))
    if v % 2 == 0:
        v += 1
    return v


def load_background_source(cfg: BackgroundConfig, out_w: int, out_h: int):
    if cfg.mode not in {"image", "video"}:
        return None
    p = Path(cfg.source_path).expanduser()
    if not p.exists():
        raise FileNotFoundError(str(p))
    if cfg.mode == "image":
        img = cv2.imread(str(p), cv2.IMREAD_COLOR)
        if img is None:
            raise ValueError(f"No se pudo leer imagen: {p}")
        return resize_cover(img, out_w, out_h)
    cap = cv2.VideoCapture(str(p))
    if not cap.isOpened():
        raise ValueError(f"No se pudo abrir video: {p}")
    return cap


def resize_cover(img: np.ndarray, out_w: int, out_h: int) -> np.ndarray:
    h, w = img.shape[:2]
    if w <= 0 or h <= 0:
        return np.zeros((out_h, out_w, 3), dtype=np.uint8)
    scale = max(out_w / w, out_h / h)
    nw, nh = int(w * scale), int(h * scale)
    resized = cv2.resize(img, (nw, nh), interpolation=cv2.INTER_LINEAR)
    x0 = max(0, (nw - out_w) // 2)
    y0 = max(0, (nh - out_h) // 2)
    return resized[y0:y0+out_h, x0:x0+out_w].copy()


def next_video_frame(cap, out_w: int, out_h: int):
    ok, frame = cap.read()
    if not ok or frame is None:
        cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
        ok, frame = cap.read()
        if not ok or frame is None:
            return np.zeros((out_h, out_w, 3), dtype=np.uint8)
    return resize_cover(frame, out_w, out_h)


def smooth_mask(prev: np.ndarray | None, mask: np.ndarray, alpha: float) -> np.ndarray:
    alpha = float(max(0.0, min(0.95, alpha)))
    if prev is None or prev.shape != mask.shape:
        return mask
    return (prev * alpha + mask * (1.0 - alpha)).astype(np.float32)


def refine_mask(mask: np.ndarray, feather_px: int = 3, erode_px: int = 0, threshold: float = 0.45) -> np.ndarray:
    m = np.clip(mask.astype(np.float32), 0.0, 1.0)
    if erode_px > 0:
        k = max(3, int(erode_px))
        if k % 2 == 0:
            k += 1
        kernel = np.ones((k, k), np.uint8)
        m8 = (m * 255.0).astype(np.uint8)
        m8 = cv2.erode(m8, kernel, iterations=1)
        m = m8.astype(np.float32) / 255.0
    thr = float(max(0.0, min(0.9, threshold)))
    denom = max(0.01, 1.0 - thr)
    m = np.clip((m - thr) / denom, 0.0, 1.0)
    kf = max(3, int(feather_px))
    if kf % 2 == 0:
        kf += 1
    m = cv2.GaussianBlur(m, (kf, kf), 0)
    return np.clip(m, 0.0, 1.0).astype(np.float32)


def composite_background(frame: np.ndarray, mask: np.ndarray, bg: np.ndarray, blur_strength: int) -> np.ndarray:
    if mask.ndim == 2:
        m = mask[:, :, None]
    else:
        m = mask
    if bg is None:
        k = normalize_blur_strength(blur_strength)
        ds = 8
        sh, sw = max(1, frame.shape[0] // ds), max(1, frame.shape[1] // ds)
        small = cv2.resize(frame, (sw, sh), interpolation=cv2.INTER_LINEAR)
        kb = normalize_blur_strength(max(3, k // ds))
        small = cv2.GaussianBlur(small, (kb, kb), 0)
        bg = cv2.resize(small, (frame.shape[1], frame.shape[0]), interpolation=cv2.INTER_LINEAR)
    if bg.shape[:2] != frame.shape[:2]:
        bg = cv2.resize(bg, (frame.shape[1], frame.shape[0]), interpolation=cv2.INTER_LINEAR)
    # Fast uint8 blend: (fg*m + bg*(255-m)) / 255
    m8 = np.clip(m * 255.0, 0, 255).astype(np.uint8)
    if m8.shape[2] == 1:
        m8 = cv2.cvtColor(m8, cv2.COLOR_GRAY2BGR)
    inv = 255 - m8
    fg = ((frame.astype(np.uint16) * m8.astype(np.uint16) + bg.astype(np.uint16) * inv.astype(np.uint16) + 127) // 255).astype(np.uint8)
    return fg
