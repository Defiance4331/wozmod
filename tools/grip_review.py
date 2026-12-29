"""Keep the full animation audit alongside the cinematic review."""

import math


class GripReview:
    """Collect independent maxima per metric. Times are local seconds."""

    def __init__(self, action: int, cut: int, duration: float):
        # 0x50D048 calls 0x403930. The action 199 close-up uses the camera
        # interval at 0x50D099 (frames 27 through 30 at 60 units per second).
        self.fixed_window = action == cut == 199 and duration * 60 >= 30
        self.full = {}
        self.focus = {}

    def record(self, metric, value, t, hand, socket):
        if not math.isfinite(value) or not math.isfinite(t):
            raise ValueError((metric, value, t, hand, socket))
        sample = [float(value), float(t), hand, socket]
        if metric not in self.full or value > self.full[metric][0]:
            self.full[metric] = sample
        if self.fixed_window and metric in ("other", "self") and t * 60 < 27 - 1e-5:
            return
        if metric not in self.focus or value > self.focus[metric][0]:
            self.focus[metric] = sample
