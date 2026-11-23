from __future__ import annotations

from dataclasses import dataclass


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
    lost_frames_fallback: int = 45


@dataclass
class CropBox:
    x: int
    y: int
    w: int
    h: int


def clamp_crop(x: float, y: float, w: float, h: float, in_w: int, in_h: int) -> CropBox:
    w = max(2, min(int(w), in_w))
    h = max(2, min(int(h), in_h))
    if w % 2: w -= 1
    if h % 2: h -= 1
    x = max(0, min(int(x), in_w - w))
    y = max(0, min(int(y), in_h - h))
    return CropBox(x=x, y=y, w=w, h=h)


def target_crop_from_face(face: tuple[int, int, int, int] | None, in_w: int, in_h: int, out_w: int, out_h: int,
                          cfg: TrackingConfig, prev: CropBox | None) -> CropBox:
    target_ar = out_w / out_h
    # base dimensions from zoom
    zoom = cfg.min_zoom
    if prev is not None and cfg.auto_zoom:
        # keep previous zoom-ish size as starting point
        prev_zoom_w = in_w / max(prev.w, 1)
        prev_zoom_h = in_h / max(prev.h, 1)
        zoom = max(cfg.min_zoom, min(cfg.max_zoom, (prev_zoom_w + prev_zoom_h) / 2))
    if face is not None:
        _, _, fw, fh = face
        face_h_ratio = fh / max(in_h, 1)
        # larger face => closer => zoom in slightly, smaller => zoom out
        if cfg.auto_zoom:
            desired = 1.6 / max(face_h_ratio, 0.05)
            zoom = max(cfg.min_zoom, min(cfg.max_zoom, desired))
    # compute crop size matching target aspect
    base_w = in_w
    base_h = int(in_w / target_ar)
    if base_h > in_h:
        base_h = in_h
        base_w = int(in_h * target_ar)
    cw = base_w / zoom
    ch = base_h / zoom
    if cw / ch > target_ar:
        cw = ch * target_ar
    else:
        ch = cw / target_ar
    cw = min(cw, in_w)
    ch = min(ch, in_h)

    if face is None:
        if prev is not None:
            return prev
        cx, cy = in_w / 2, in_h / 2
    else:
        fx, fy, fw, fh = face
        cx = fx + fw / 2
        cy = fy + fh * (0.35 + cfg.headroom_ratio * 0.2)

    tx = cx - cw / 2
    ty = cy - ch * cfg.headroom_ratio
    return clamp_crop(tx, ty, cw, ch, in_w, in_h)


def smooth_crop(prev: CropBox | None, target: CropBox, cfg: TrackingConfig) -> CropBox:
    if prev is None:
        return target
    # deadzone
    pcx, pcy = prev.x + prev.w / 2, prev.y + prev.h / 2
    tcx, tcy = target.x + target.w / 2, target.y + target.h / 2
    dx, dy = tcx - pcx, tcy - pcy
    if abs(dx) < cfg.deadzone_px and abs(dy) < cfg.deadzone_px and abs(target.w - prev.w) < cfg.deadzone_px and abs(target.h - prev.h) < cfg.deadzone_px:
        return prev
    a = max(0.01, min(1.0, cfg.smoothing))
    nx = prev.x + (target.x - prev.x) * a
    ny = prev.y + (target.y - prev.y) * a
    nw = prev.w + (target.w - prev.w) * a
    nh = prev.h + (target.h - prev.h) * a
    return clamp_crop(nx, ny, nw, nh, prev.x + prev.w + 100000, prev.y + prev.h + 100000)  # bounds fixed below


def smooth_crop_bounded(prev: CropBox | None, target: CropBox, cfg: TrackingConfig, in_w: int, in_h: int) -> CropBox:
    if prev is None:
        return clamp_crop(target.x, target.y, target.w, target.h, in_w, in_h)
    pcx, pcy = prev.x + prev.w / 2, prev.y + prev.h / 2
    tcx, tcy = target.x + target.w / 2, target.y + target.h / 2
    if abs(tcx - pcx) < cfg.deadzone_px and abs(tcy - pcy) < cfg.deadzone_px and abs(target.w - prev.w) < cfg.deadzone_px and abs(target.h - prev.h) < cfg.deadzone_px:
        return prev
    a = max(0.01, min(1.0, cfg.smoothing))
    nx = prev.x + (target.x - prev.x) * a
    ny = prev.y + (target.y - prev.y) * a
    nw = prev.w + (target.w - prev.w) * a
    nh = prev.h + (target.h - prev.h) * a
    return clamp_crop(nx, ny, nw, nh, in_w, in_h)
