import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
import tempfile
import time
import unittest
import cv2
import numpy as np
from PySide6.QtWidgets import QApplication
from hive_tracker.core import Profile
from hive_tracker.runtime import CaptureWorker, Speech
from hive_tracker.storage import Store

APP = QApplication.instance() or QApplication([])


class RuntimeTests(unittest.TestCase):
    def test_video_to_durable_events(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            video = str(path / "motion.avi")
            writer = cv2.VideoWriter(video, cv2.VideoWriter_fourcc(*"MJPG"), 30, (320, 180))
            self.assertTrue(writer.isOpened())
            for i in range(90):
                frame = np.zeros((180, 320, 3), np.uint8)
                left = i < 30 or i >= 60
                x = 32 if left else 192
                frame[36:90, x:x+64] = (0, 0, 255)
                writer.write(frame)
            writer.release()
            speech = Speech(); speech.muted = True
            worker = CaptureWorker(video, path / "events.db", speech)
            profile = Profile(width=320, height=180, rois={"left": [.1, .2, .2, .3], "right": [.6, .2, .2, .3]})
            worker.command("profile", profile)
            worker.start()
            started = False
            deadline = time.monotonic()+8
            try:
                while worker.isRunning() and time.monotonic() < deadline:
                    APP.processEvents()
                    data = worker.snapshot()
                    if data and data["stable"] == "left" and not started:
                        worker.command("start", ("test", "driver", "robot"))
                        started = True
                    time.sleep(.01)
            finally:
                worker.stopping.set()
                self.assertTrue(worker.wait(2000))
            store = Store(path / "events.db")
            rows = store.rows()
            store.close()
            self.assertTrue(started)
            self.assertEqual(len(rows), 2)
            self.assertEqual([r["endpoint_to"] for r in rows], ["right", "left"])
            self.assertIsNone(rows[0]["interval_s"])
            self.assertAlmostEqual(rows[1]["interval_s"], 1, places=2)
            self.assertAlmostEqual(rows[0]["source_time_s"], 1, places=2)
