"""Keep the full animation audit alongside the cinematic review."""

import math


def surrounds_shaft(points, *, cross_handle=False):
    """Test both sides of the socket X axis or the tonfa handle along Z."""
    if cross_handle:
        points = ((z, x, y) for x, y, z in points)
    angles = sorted(math.atan2(z, y) for x, y, z in points if y or z)
    if len(angles) < 3:
        return False
    return all(b - a < math.pi for a, b in zip(angles, angles[1:] + [angles[0] + math.tau], strict=True))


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


def world_pose(bones, local):
    """Compose row-vector transforms even when a parent follows its child."""
    pose = local.copy()
    resolved = set()

    def resolve(i):
        if i not in resolved:
            parent = bones[i][3]
            if parent >= 0:
                pose[i] = local[i] @ resolve(parent)
            resolved.add(i)
        return pose[i]

    for i in range(len(bones)):
        resolve(i)
    return pose
