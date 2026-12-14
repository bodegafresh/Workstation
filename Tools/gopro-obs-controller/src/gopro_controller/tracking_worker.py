from __future__ import annotations

import argparse
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import cv2
import numpy as np

from .background import BackgroundConfig, composite_background, load_background_source, next_video_frame, normalize_blur_strength, refine_mask, smooth_mask
from .tracking import TrackingConfig, smooth_crop_bounded, target_crop_from_face


class FrameGrabber:
    """Latest-frame-only grabber. Uses ffmpeg rawvideo pipe for low-latency UDP; falls back to cv2.VideoCapture."""

    def __init__(self, url: str, width: int = 0, height: int = 0):
        self.url = url
        self.width = width
        self.height = height
        self.lock = threading.Lock()
        self.frame = None
        self.ok = False
        self.stopped = False
        self.dropped = 0
        self.read_count = 0
        self.cap = None
        self.proc = None
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self):
        self._thread.start()
        return self

    def _open(self):
        if self.width > 0 and self.height > 0:
            cmd = [
                "ffmpeg", "-hide_banner", "-loglevel", "error",
                "-fflags", "nobuffer+discardcorrupt", "-flags", "low_delay",
                "-probesize", "512000", "-analyzeduration", "500000", "-max_delay", "0",
                "-f", "mpegts", "-i", self.url,
                "-an", "-pix_fmt", "bgr24", "-f", "rawvideo", "pipe:1",
            ]
            try:
                self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=10**7)
                return
            except Exception:
                self.proc = None
        os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "fflags;nobuffer|flags;low_delay")
        self.cap = cv2.VideoCapture(self.url, cv2.CAP_FFMPEG)

    def _read_one(self):
        if self.proc and self.proc.stdout:
            if self.width <= 0 or self.height <= 0:
                return False, None
            n = self.width * self.height * 3
            try:
                buf = self.proc.stdout.read(n)
            except Exception:
                return False, None
            if not buf or len(buf) != n:
                return False, None
            frame = np.frombuffer(buf, dtype=np.uint8).reshape((self.height, self.width, 3)).copy()
            return True, frame
        if self.cap is not None:
            return self.cap.read()
        return False, None

    def _run(self):
        self._open()
        while not self.stopped:
            ok, frame = self._read_one()
            if not ok or frame is None:
                if self.proc and self.proc.poll() is not None and not self.stopped:
                    time.sleep(0.2)
                    self._open()
                else:
                    time.sleep(0.005)
                continue
            with self.lock:
                if self.frame is not None:
                    self.dropped += 1
                self.frame = frame
                self.ok = True
                self.read_count += 1

    def read_latest(self):
        with self.lock:
            frame = self.frame
            self.frame = None
            ok = self.ok and frame is not None
        return ok, frame

    def isOpened(self):
        if self.proc is not None:
            return self.proc.poll() is None or self.ok
        if self.cap is not None:
            return self.cap.isOpened()
        return False

    def stop(self):
        self.stopped = True
        try:
            self._thread.join(timeout=1.0)
        except Exception:
            pass
        if self.proc is not None:
            try:
                self.proc.terminate()
                self.proc.wait(timeout=2)
            except Exception:
                try:
                    self.proc.kill()
                except Exception:
                    pass
        try:
            if self.cap is not None:
                self.cap.release()
        except Exception:
            pass


def parse_args():
    p = argparse.ArgumentParser()
    p.add_argument("--input-url", required=True)
    p.add_argument("--output-url", required=True)
    p.add_argument("--preview-url", required=True)
    p.add_argument("--mode", choices=["horizontal", "vertical"], required=True)
    p.add_argument("--out-w", type=int, required=True)
    p.add_argument("--out-h", type=int, required=True)
    p.add_argument("--fps", type=int, default=30)
    p.add_argument("--encoder", default="libx264")
    p.add_argument("--bitrate", default="6M")
    p.add_argument("--smoothing", type=float, default=0.08)
    p.add_argument("--deadzone", type=int, default=35)
    p.add_argument("--headroom", type=float, default=0.28)
    p.add_argument("--min-zoom", type=float, default=1.4)
    p.add_argument("--max-zoom", type=float, default=2.1)
    p.add_argument("--auto-zoom", action="store_true", default=True)
    p.add_argument("--no-auto-zoom", action="store_true")
    p.add_argument("--detect-interval", type=int, default=3)
    p.add_argument("--track", action="store_true")
    p.add_argument("--no-track", action="store_true")
    p.add_argument("--static-zoom", type=float, default=1.0)
    p.add_argument("--static-position", default="center")
    p.add_argument("--static-offset-x", type=int, default=0)
    p.add_argument("--static-offset-y", type=int, default=0)
    p.add_argument("--bg-mode", default="none", choices=["none", "blur", "image", "video"])
    p.add_argument("--bg-source", default="")
    p.add_argument("--bg-blur-strength", type=int, default=25)
    p.add_argument("--bg-feather-px", type=int, default=3)
    p.add_argument("--bg-temporal-smoothing", type=float, default=0.6)
    p.add_argument("--bg-seg-width", type=int, default=384)
    p.add_argument("--bg-erode-px", type=int, default=0)
    p.add_argument("--bg-mask-threshold", type=float, default=0.45)
    p.add_argument("--output-backend", default="udp", choices=["udp", "v4l2"])
    return p.parse_args()


def test_vaapi() -> bool:
    cmd = [
        "ffmpeg", "-hide_banner", "-loglevel", "error",
        "-init_hw_device", "vaapi=va:/dev/dri/renderD128",
        "-f", "lavfi", "-i", "color=c=black:s=64x64:r=1",
        "-frames:v", "1", "-vf", "format=nv12,hwupload", "-c:v", "h264_vaapi",
        "-f", "null", "-"
    ]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=8)
        return r.returncode == 0
    except Exception:
        return False


def select_worker_encoder(requested: str) -> str:
    if requested and requested not in ("auto", ""):
        return requested
    if test_vaapi():
        return "h264_vaapi"
    return "libx264"


def build_ffmpeg(out_w, out_h, fps, encoder, bitrate, output_url, preview_url, output_backend="udp"):
    if output_backend == "v4l2":
        cmd = [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "warning",
            "-fflags", "nobuffer", "-flags", "low_delay",
            "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{out_w}x{out_h}", "-r", str(fps), "-i", "-",
            "-filter_complex", "[0:v]format=yuv420p,split=2[vout][vprev]",
            "-map", "[vout]", "-an", "-f", "v4l2", output_url,
            "-map", "[vprev]", "-an", "-c:v", "libx264", "-preset", "ultrafast", "-tune", "zerolatency", "-threads", "2", "-bf", "0", "-b:v", bitrate,
            "-g", str(max(1, fps)), "-flush_packets", "1", "-max_delay", "0", "-muxdelay", "0", "-muxpreload", "0", "-f", "mpegts", preview_url,
        ]
        return cmd

    if encoder == "h264_vaapi":
        filter_complex = "[0:v]split=2[v1][v2];[v1]format=nv12,hwupload[vout];[v2]format=nv12,hwupload[vprev]"
    else:
        filter_complex = "[0:v]split=2[vout][vprev]"
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "warning",
        "-fflags", "nobuffer", "-flags", "low_delay",
        "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{out_w}x{out_h}", "-r", str(fps), "-i", "-",
        "-filter_complex", filter_complex,
    ]

    def enc_args(label, url):
        a = ["-map", f"[{label}]", "-an"]
        if encoder == "h264_vaapi":
            a += ["-c:v", "h264_vaapi", "-vaapi_device", "/dev/dri/renderD128", "-bf", "0", "-b:v", bitrate]
        else:
            a += ["-c:v", encoder]
            if encoder == "libx264":
                a += ["-preset", "ultrafast", "-tune", "zerolatency", "-threads", "4", "-bf", "0", "-b:v", bitrate]
            else:
                a += ["-bf", "0", "-b:v", bitrate]
        a += ["-g", str(max(1, fps)), "-flush_packets", "1", "-max_delay", "0", "-muxdelay", "0", "-muxpreload", "0", "-f", "mpegts", url]
        return a

    cmd += enc_args("vout", output_url)
    cmd += enc_args("vprev", preview_url)
    return cmd


def find_model(name: str) -> str:
    candidates = [
        Path(__file__).resolve().parents[2] / "assets" / "models" / name,
        Path(__file__).resolve().parents[1] / "assets" / "models" / name,
        Path.cwd() / "assets" / "models" / name,
        Path.cwd() / "Tools" / "gopro-obs-controller" / "assets" / "models" / name,
    ]
    for c in candidates:
        if c.exists():
            return str(c)
    return str(candidates[0])


def main():
    args = parse_args()
    track_enabled = True
    if args.no_track:
        track_enabled = False
    if args.track:
        track_enabled = True
    cfg = TrackingConfig(
        enabled=track_enabled, smoothing=args.smoothing, deadzone_px=args.deadzone, headroom_ratio=args.headroom,
        auto_zoom=(args.auto_zoom and not args.no_auto_zoom), min_zoom=args.min_zoom, max_zoom=args.max_zoom,
    )

    # Probe input resolution for rawvideo pipe reader
    in_w, in_h = args.out_w, args.out_h
    try:
        from .video import detect_input_resolution
        res = detect_input_resolution(args.input_url, timeout=6.0)
        if res:
            in_w, in_h = res
    except Exception:
        pass
    grabber = FrameGrabber(args.input_url, in_w, in_h).start()
    t0 = time.time()
    first = None
    while time.time() - t0 < 10.0:
        ok, frame = grabber.read_latest()
        if ok and frame is not None:
            first = frame
            break
        time.sleep(0.05)
    if not grabber.isOpened() and first is None:
        print(f"No se pudo abrir entrada: {args.input_url}", file=sys.stderr)
        grabber.stop()
        return 2
    if first is not None:
        in_h, in_w = first.shape[:2]
        with grabber.lock:
            if grabber.frame is None:
                grabber.frame = first
                grabber.ok = True

    detector = None
    if cfg.enabled:
        model_path = find_model("face_detection_yunet_2023mar.onnx")
        try:
            detector = cv2.FaceDetectorYN.create(model_path, "", (320, 320), 0.6, 0.3, 5000)
        except Exception as e:
            print(f"No se pudo cargar detector YuNet: {e}", file=sys.stderr)
            grabber.stop()
            return 2

    bg_cfg = BackgroundConfig(mode=args.bg_mode, source_path=args.bg_source, blur_strength=args.bg_blur_strength,
                              feather_px=args.bg_feather_px, temporal_smoothing=args.bg_temporal_smoothing, seg_width=args.bg_seg_width,
                              erode_px=args.bg_erode_px, mask_threshold=args.bg_mask_threshold)
    seg_net = None
    bg_source = None
    if bg_cfg.mode != "none":
        seg_path = find_model("mediapipe-selfie.onnx")
        try:
            seg_net = cv2.dnn.readNetFromONNX(seg_path)
        except Exception as e:
            print(f"No se pudo cargar modelo de segmentación: {e}", file=sys.stderr)
            bg_cfg.mode = "none"
        try:
            bg_source = load_background_source(bg_cfg, args.out_w, args.out_h)
        except Exception as e:
            print(f"Fondo inválido, usando none: {e}", file=sys.stderr)
            bg_cfg.mode = "none"
            bg_source = None

    encoder = select_worker_encoder(args.encoder)
    out_backend = args.output_backend
    if out_backend == "v4l2":
        try:
            dev = Path(args.output_url)
            if not dev.exists() or not os.access(str(dev), os.W_OK):
                print(f"V4L2 device no disponible: {args.output_url}; fallback a UDP no aplicado en worker", file=sys.stderr)
        except Exception:
            pass
    ff_cmd = build_ffmpeg(args.out_w, args.out_h, args.fps, encoder, args.bitrate, args.output_url, args.preview_url, out_backend)
    ff = subprocess.Popen(ff_cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=None)
    stopping = False

    def handle(sig, frame):
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, handle)
    signal.signal(signal.SIGINT, handle)

    prev_crop = None
    lost = 0
    last_face = None
    prev_mask = None
    frame_idx = 0
    proc_times = []
    sent = 0
    last_stats = time.time()
    last_drop = 0

    try:
        while not stopping:
            ok, frame = grabber.read_latest()
            if not ok or frame is None:
                time.sleep(0.005)
                continue
            t_proc = time.perf_counter()
            frame_idx += 1
            h, w = frame.shape[:2]

            face = None
            if cfg.enabled and detector is not None:
                face = last_face
                if frame_idx % max(1, args.detect_interval) == 0 or last_face is None:
                    det_w, det_h = 320, 180
                    det_small = cv2.resize(frame, (det_w, det_h), interpolation=cv2.INTER_LINEAR)
                    detector.setInputSize((det_w, det_h))
                    _, faces = detector.detect(det_small)
                    if faces is not None and len(faces) > 0:
                        best = max(faces, key=lambda f: float(f[2]) * float(f[3]))
                        sx, sy = w / det_w, h / det_h
                        x, y, fw, fh = [int(best[0]*sx), int(best[1]*sy), int(best[2]*sx), int(best[3]*sy)]
                        x = max(0, x); y = max(0, y)
                        fw = max(1, min(fw, w - x)); fh = max(1, min(fh, h - y))
                        face = (x, y, fw, fh)
                        last_face = face
                        lost = 0
                    else:
                        lost += 1
                        if lost >= cfg.lost_frames_fallback:
                            face = None
                            last_face = None

            if cfg.enabled:
                target = target_crop_from_face(face, w, h, args.out_w, args.out_h, cfg, prev_crop)
                crop = smooth_crop_bounded(prev_crop, target, cfg, w, h)
            else:
                from .video import compute_crop
                cw, ch, cx, cy = compute_crop(w, h, args.out_w, args.out_h, args.static_zoom, args.static_position, args.static_offset_x, args.static_offset_y)
                from .tracking import CropBox as Crop
                crop = Crop(x=cx, y=cy, w=cw, h=ch)
                target = crop
            prev_crop = crop
            cropped = frame[crop.y:crop.y + crop.h, crop.x:crop.x + crop.w]
            if cropped.size == 0:
                continue
            out = cv2.resize(cropped, (args.out_w, args.out_h), interpolation=cv2.INTER_LINEAR)

            if bg_cfg.mode != "none" and seg_net is not None:
                try:
                    seg_w = max(160, min(int(bg_cfg.seg_width), args.out_w))
                    seg_h = max(2, int(args.out_h * seg_w / args.out_w))
                    if seg_h % 2: seg_h += 1
                    work = cv2.resize(out, (seg_w, seg_h), interpolation=cv2.INTER_LINEAR)

                    if prev_mask is None or frame_idx % 2 == 0:
                        seg_in = cv2.resize(work, (256, 256), interpolation=cv2.INTER_LINEAR)
                        blob = cv2.dnn.blobFromImage(seg_in, 1.0 / 255.0, (256, 256), (0, 0, 0), swapRB=True, crop=False)
                        seg_net.setInput(blob)
                        mask = seg_net.forward()
                        mask = np.squeeze(mask).astype(np.float32)
                        if mask.max() > 1.0 or mask.min() < 0.0:
                            mask = 1.0 / (1.0 + np.exp(-mask))
                        mask = cv2.resize(mask, (seg_w, seg_h), interpolation=cv2.INTER_LINEAR)
                        mask = refine_mask(mask, bg_cfg.feather_px, bg_cfg.erode_px, bg_cfg.mask_threshold)
                        if prev_mask is not None and prev_mask.shape != mask.shape:
                            prev_mask = cv2.resize(prev_mask, (seg_w, seg_h), interpolation=cv2.INTER_LINEAR)
                        mask = smooth_mask(prev_mask, mask, bg_cfg.temporal_smoothing)
                        prev_mask = mask
                    else:
                        mask = prev_mask

                    blurred_sharp = cv2.GaussianBlur(work, (0, 0), 1.2)
                    work = cv2.addWeighted(work, 1.25, blurred_sharp, -0.25, 0)
                    bg = None
                    if bg_cfg.mode == "image":
                        bg = cv2.resize(bg_source, (seg_w, seg_h), interpolation=cv2.INTER_LINEAR)
                    elif bg_cfg.mode == "video":
                        bg = cv2.resize(next_video_frame(bg_source, args.out_w, args.out_h), (seg_w, seg_h), interpolation=cv2.INTER_LINEAR)
                    elif bg_cfg.mode == "blur":
                        sw, sh = max(1, seg_w // 4), max(1, seg_h // 4)
                        small = cv2.resize(work, (sw, sh), interpolation=cv2.INTER_LINEAR)
                        k = max(3, int(bg_cfg.blur_strength) | 1)
                        k = min(k, 31)
                        small = cv2.GaussianBlur(small, (k, k), 0)
                        bg = cv2.resize(small, (seg_w, seg_h), interpolation=cv2.INTER_LINEAR)
                    work = composite_background(work, mask, bg, bg_cfg.blur_strength)
                    out = cv2.resize(work, (args.out_w, args.out_h), interpolation=cv2.INTER_LINEAR)
                except Exception:
                    pass

            try:
                if ff.stdin:
                    ff.stdin.write(out.tobytes())
                    sent += 1
            except BrokenPipeError:
                break

            proc_times.append((time.perf_counter() - t_proc) * 1000.0)
            now = time.time()
            if now - last_stats >= 5.0:
                dt = now - last_stats
                in_fps = (grabber.read_count) / dt if dt > 0 else 0.0
                out_fps = sent / dt if dt > 0 else 0.0
                avg_ms = sum(proc_times) / len(proc_times) if proc_times else 0.0
                dropped = grabber.dropped - last_drop
                stats_line = f"STATS in_fps={in_fps:.1f} out_fps={out_fps:.1f} proc_ms={avg_ms:.1f} dropped={dropped} encoder={encoder}"
                print(stats_line, file=sys.stderr, flush=True)
                try:
                    sp = Path(os.environ.get("XDG_STATE_HOME", str(Path.home()/".local/state"))) / "gopro-obs-controller" / "stats.json"
                    sp.parent.mkdir(parents=True, exist_ok=True)
                    sp.write_text(f'{{"in_fps":{in_fps:.2f},"out_fps":{out_fps:.2f},"proc_ms":{avg_ms:.2f},"dropped":{dropped},"encoder":"{encoder}","ts":{now:.3f}}}\n', encoding="utf-8")
                except Exception:
                    pass
                grabber.read_count = 0
                sent = 0
                proc_times.clear()
                last_drop = grabber.dropped
                last_stats = now
    finally:
        grabber.stop()
        try:
            if ff.stdin:
                ff.stdin.close()
        except Exception:
            pass
        try:
            ff.terminate()
            ff.wait(timeout=5)
        except Exception:
            try:
                ff.kill()
            except Exception:
                pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
