"""Generate synthetic ROI footage and matching calibration; no field video needed."""
from pathlib import Path
import argparse
import cv2
import numpy as np
from hive_tracker.core import Profile


def generate(directory):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    p = Profile(width=640, height=360, rois={"left": [.1, .3, .2, .3], "right": [.7, .3, .2, .3]})
    p.save(directory / "demo.json")
    writer = cv2.VideoWriter(str(directory / "demo.avi"), cv2.VideoWriter_fourcc(*"MJPG"), 30, (640, 360))
    if not writer.isOpened():
        raise RuntimeError("MJPG writer unavailable")
    for i in range(600):
        t = i/30
        cycle = int(t/3)
        phase = t % 3
        side = "left" if cycle % 2 == 0 else "right"
        frame = np.full((360, 640, 3), (40, 32, 24), np.uint8)
        if phase < 2.7:
            x = 64 if side == "left" else 448
            cv2.rectangle(frame, (x, 108), (x+127, 215), (0, 0, 230), -1)
        cv2.putText(frame, f"SYNTHETIC DEMO   {t:05.2f}s", (20, 42), cv2.FONT_HERSHEY_SIMPLEX, .7, (220, 220, 220), 1)
        cv2.putText(frame, "Left ROI                    Right ROI", (60, 285), cv2.FONT_HERSHEY_SIMPLEX, .6, (220, 220, 220), 1)
        writer.write(frame)
        if i in (30, 120):
            cv2.imwrite(str(directory / f"demo.{side}.png"), frame)
    writer.release()
    return directory / "demo.avi"


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", nargs="?", default="data/demo")
    print(generate(parser.parse_args().directory))
