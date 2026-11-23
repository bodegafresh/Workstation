import time
import numpy as np
from gopro_controller.tracking_worker import FrameGrabber
from gopro_controller.background import refine_mask


class FakeCap:
    def __init__(self, frames):
        self.frames = list(frames)
        self.i = 0
    def isOpened(self):
        return True
    def read(self):
        if self.i < len(self.frames):
            f = self.frames[self.i]
            self.i += 1
            return True, f
        time.sleep(0.01)
        return False, None
    def release(self):
        pass
    def set(self, *a, **k):
        return True


def test_framegrabber_keeps_latest(monkeypatch):
    frames = [np.full((2,2,3), i, dtype=np.uint8) for i in range(5)]
    import gopro_controller.tracking_worker as tw
    monkeypatch.setattr(tw.cv2, "VideoCapture", lambda *a, **k: FakeCap(frames))
    fg = tw.FrameGrabber("fake", 0, 0).start()
    time.sleep(0.1)
    ok, frame = fg.read_latest()
    fg.stop()
    assert ok
    assert frame is not None
    # should get latest (4), not oldest
    assert int(frame[0,0,0]) == 4


def test_refine_mask_reduces_halo_range():
    m = np.zeros((30,30), dtype=np.float32)
    m[10:20,10:20] = 1.0
    # isolated low-value halo away from solid region to avoid blur bleed dominating
    m[2:4,2:4] = 0.15
    out = refine_mask(m, 3, 1, 0.25)
    assert out.shape == m.shape
    assert out.min() >= 0.0 and out.max() <= 1.0
    assert out[2,2] <= 0.1
