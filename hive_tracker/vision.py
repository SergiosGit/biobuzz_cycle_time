import cv2
import numpy as np
from .core import classify


def observe(frame, profile):
    h, w = frame.shape[:2]
    if (w, h) != (profile.width, profile.height):
        raise ValueError("Image resolution changed; recalibrate or load a matching profile")
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    mask = np.zeros((h, w), dtype=np.uint8)
    for low, high in profile.hue_ranges:
        mask |= cv2.inRange(hsv, (low, profile.saturation_min, profile.value_min), (high, 255, 255))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    fractions = []
    for side in ("left", "right"):
        x, y, rw, rh = profile.rois[side]
        x0, y0 = int(x*w), int(y*h)
        x1, y1 = min(w, round((x+rw)*w)), min(h, round((y+rh)*h))
        region = mask[y0:y1, x0:x1]
        if not region.size:
            raise ValueError("Empty ROI")
        fractions.append(float(np.count_nonzero(region) / region.size))
    return classify(*fractions, profile), fractions, mask
