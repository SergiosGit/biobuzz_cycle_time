"""Deterministic, GUI-independent configuration and endpoint detection."""
from dataclasses import asdict, dataclass, field
import json
import math
from pathlib import Path


@dataclass
class Profile:
    color: str = "red"
    width: int = 1280
    height: int = 720
    rois: dict = field(default_factory=dict)
    hue_ranges: list = field(default_factory=lambda: [[0, 12], [168, 179]])
    saturation_min: int = 90
    value_min: int = 50
    present: list = field(default_factory=lambda: [0.30, 0.30])
    absent: list = field(default_factory=lambda: [0.10, 0.10])
    dwell: float = 0.20
    max_gap: float = 0.35
    transition_timeout: float = 3.0
    version: int = 1

    def validate(self, require_rois=True):
        if self.version != 1 or self.color not in ("red", "blue"):
            raise ValueError("Unsupported profile version or color")
        if self.width < 1 or self.height < 1:
            raise ValueError("Invalid image dimensions")
        if len(self.present) != 2 or len(self.absent) != 2:
            raise ValueError("Two occupancy threshold pairs are required")
        if any(not 0 <= a < p <= 1 for a, p in zip(self.absent, self.present)):
            raise ValueError("Each absent threshold must be below its present threshold")
        if not (0 < self.dwell < self.transition_timeout and 0 < self.max_gap):
            raise ValueError("Invalid timing settings")
        if not all(math.isfinite(x) for x in [self.dwell, self.max_gap, self.transition_timeout]):
            raise ValueError("Timing settings must be finite")
        if not self.hue_ranges or any(not 0 <= lo <= hi <= 179 for lo, hi in self.hue_ranges):
            raise ValueError("Hue ranges must be within 0–179")
        if not (0 <= self.saturation_min <= 255 and 0 <= self.value_min <= 255):
            raise ValueError("Invalid saturation/brightness limits")
        if require_rois and set(self.rois) != {"left", "right"}:
            raise ValueError("Draw both left and right ROIs")
        for roi in self.rois.values():
            if len(roi) != 4:
                raise ValueError("Invalid ROI")
            x, y, w, h = roi
            if not (0 <= x < 1 and 0 <= y < 1 and w > 0 and h > 0 and x+w <= 1.000001 and y+h <= 1.000001):
                raise ValueError("ROI must lie inside the image")
            if w*self.width < 4 or h*self.height < 4:
                raise ValueError("ROI must be at least 4 pixels wide and high")

    def save(self, path):
        self.validate()
        path = Path(path)
        temporary = path.with_suffix(path.suffix + ".tmp")
        temporary.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")
        temporary.replace(path)

    @classmethod
    def load(cls, path):
        result = cls(**json.loads(Path(path).read_text(encoding="utf-8")))
        result.validate()
        return result


def classify(left, right, profile):
    if left >= profile.present[0] and right <= profile.absent[1]:
        return "left"
    if right >= profile.present[1] and left <= profile.absent[0]:
        return "right"
    return None


@dataclass
class Tip:
    time: float
    confirmed: float
    origin: str
    destination: str
    motion_duration: float


class Detector:
    def __init__(self, profile):
        self.profile = profile
        self.reset()

    def reset(self):
        self.stable = None
        self.candidate = None
        self.candidate_since = None
        self.departed = None
        self.ambiguous_since = None
        self.last_time = None

    def update(self, observation, timestamp):
        """Return (tip or None, gap reason or None). Gaps never fabricate tips."""
        reason = None
        if self.last_time is not None:
            dt = timestamp - self.last_time
            if dt <= 0 or dt > self.profile.max_gap:
                self.reset()
                reason = "Frame time discontinuity"
        self.last_time = timestamp
        # Time out only a continuous loss of endpoint evidence, not the total
        # journey. In particular, an opposite-endpoint confirmation that starts
        # before the deadline must be allowed to finish after it.
        if (self.stable is not None and self.ambiguous_since is not None
                and timestamp - self.ambiguous_since > self.profile.transition_timeout):
            duration = timestamp - self.ambiguous_since
            self.reset()
            self.last_time = timestamp
            reason = f"Ambiguous view for {duration:.2f}s (limit {self.profile.transition_timeout:.2f}s)"
        if observation is None:
            if self.ambiguous_since is None:
                self.ambiguous_since = timestamp
        else:
            self.ambiguous_since = None
        if self.stable and observation != self.stable:
            if self.departed is None:
                self.departed = timestamp
        elif observation == self.stable:
            self.departed = None
        if observation is None:
            self.candidate = None
            self.candidate_since = None
            return None, reason
        if observation != self.candidate:
            self.candidate = observation
            self.candidate_since = timestamp
        if timestamp - self.candidate_since + 1e-9 < self.profile.dwell:
            return None, reason
        if self.stable is None:
            self.stable = observation
            self.departed = None
            return None, reason
        if observation == self.stable:
            return None, reason
        tip = Tip(self.candidate_since, timestamp, self.stable, observation,
                  max(0.0, self.candidate_since - (self.departed if self.departed is not None else self.candidate_since)))
        self.stable = observation
        self.departed = None
        return tip, reason
