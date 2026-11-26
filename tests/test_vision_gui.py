import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
import tempfile
import unittest
import cv2
import numpy as np
from PySide6.QtCore import Qt, QPoint
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from hive_tracker.core import Profile
from hive_tracker.vision import observe
from hive_tracker.canvas import Canvas

APP = QApplication.instance() or QApplication([])


class VisionTests(unittest.TestCase):
    def setUp(self):
        self.p = Profile(width=320, height=180, rois={"left": [.1, .2, .2, .3], "right": [.6, .2, .2, .3]})

    def test_red_hue_wrap_and_blue(self):
        for hue in (0, 175):
            hsv = np.zeros((180, 320, 3), dtype=np.uint8)
            hsv[36:90, 32:96] = [hue, 255, 255]
            result, fractions, _ = observe(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), self.p)
            self.assertEqual(result, "left")
            self.assertEqual(fractions, [1, 0])
        self.p.color = "blue"
        self.p.hue_ranges = [[95, 130]]
        frame = np.zeros((180, 320, 3), dtype=np.uint8)
        frame[36:90, 192:256] = (255, 0, 0)
        self.assertEqual(observe(frame, self.p)[0], "right")

    def test_resolution_change_rejected(self):
        with self.assertRaises(ValueError):
            observe(np.zeros((360, 640, 3), np.uint8), self.p)

    def test_canvas_draw_and_resize_window(self):
        canvas = Canvas()
        canvas.resize(640, 400)
        canvas.show()
        canvas.set_frame(np.zeros((180, 320, 3), np.uint8))
        APP.processEvents()
        canvas.draw_side = "left"
        a = canvas.mapFromScene(30, 30)
        b = canvas.mapFromScene(90, 90)
        QTest.mousePress(canvas.viewport(), Qt.MouseButton.LeftButton, pos=b)
        QTest.mouseMove(canvas.viewport(), a)
        QTest.mouseRelease(canvas.viewport(), Qt.MouseButton.LeftButton, pos=a)
        roi = canvas.rois["left"].copy()
        self.assertAlmostEqual(roi[0], 30/320, delta=.01)
        canvas.resize(900, 550)
        APP.processEvents()
        self.assertEqual(canvas.rois["left"], roi)
        canvas.close()

    def test_main_window_constructs(self):
        from hive_tracker.app import Window
        with tempfile.TemporaryDirectory() as directory:
            window = Window(directory)
            window.show()
            APP.processEvents()
            self.assertEqual(window.tabs.count(), 3)
            window.close()


if __name__ == "__main__":
    unittest.main()
