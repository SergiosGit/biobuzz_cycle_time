import argparse
from dataclasses import asdict
import json
import os
from pathlib import Path
import shutil
import sys

import cv2
from PySide6.QtCore import Qt, QTimer, QProcess
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QFormLayout, QPushButton, QLabel, QLineEdit, QComboBox, QDoubleSpinBox, QSpinBox,
    QCheckBox, QTabWidget, QFileDialog, QMessageBox, QTableWidget, QTableWidgetItem,
    QSplitter, QInputDialog, QScrollArea, QAbstractItemView)
from .canvas import Canvas
from .core import Profile
from .runtime import CaptureWorker, Speech
from .storage import Store
from .vision import observe


def button(text, callback):
    result = QPushButton(text)
    result.clicked.connect(callback)
    return result


def number(value, low, high, step=.05, decimals=2):
    box = QDoubleSpinBox()
    box.setRange(low, high)
    box.setDecimals(decimals)
    box.setSingleStep(step)
    box.setValue(value)
    return box


class Window(QMainWindow):
    def __init__(self, data_dir):
        super().__init__()
        self.data_dir = Path(data_dir).resolve()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.data_dir / "events.sqlite3"
        self.store = Store(self.db_path)
        self.profile = Profile()
        self.refs = {}
        self.worker = None
        self.session_id = None
        self.sequence = -1
        self.active = False
        self.validated = False
        self.speech = Speech()
        self.speech.start()
        self.bridge = None
        self.setWindowTitle("BIOBUZZ • Hive practice tracker")
        self.resize(1280, 850)
        central = QWidget()
        root = QVBoxLayout(central)
        self.setCentralWidget(central)
        title = QLabel("Hive practice tracker")
        title.setStyleSheet("font-size: 24px; font-weight: 600; padding: 6px;")
        root.addWidget(title)
        sourcebar = QHBoxLayout()
        self.source = QLineEdit("0")
        self.source.setPlaceholderText("Camera index (0, 1, …) or video path")
        sourcebar.addWidget(QLabel("Source"))
        sourcebar.addWidget(self.source, 1)
        self.browse_source = button("Video…", self.choose_video)
        self.open_source = button("Open source", self.open_capture)
        self.pause_video = button("Pause / play video", self.toggle_video)
        for widget in (self.browse_source, self.open_source, self.pause_video):
            sourcebar.addWidget(widget)
        root.addLayout(sourcebar)
        splitter = QSplitter()
        root.addWidget(splitter, 1)
        left = QWidget()
        leftlayout = QVBoxLayout(left)
        self.canvas = Canvas()
        self.canvas.changed.connect(self.rois_changed)
        leftlayout.addWidget(self.canvas, 1)
        self.readout = QLabel("Open a camera or video to begin calibration.")
        self.readout.setWordWrap(True)
        leftlayout.addWidget(self.readout)
        splitter.addWidget(left)
        self.tabs = QTabWidget()
        self.tabs.setMinimumWidth(360)
        splitter.addWidget(self.tabs)
        splitter.setSizes([840, 400])
        self.build_calibration()
        self.build_practice()
        self.build_integrations()
        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(["Color", "Endpoint", "Session seconds", "Interval (s)", "First tip (s)", "Valid", "Event ID"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setMaximumHeight(200)
        self.table.setColumnHidden(6, True)
        self.table.horizontalHeader().setStretchLastSection(True)
        root.addWidget(self.table)
        self.message = QLabel("Ready. Calibrate with two still images before recording.")
        self.message.setWordWrap(True)
        root.addWidget(self.message)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(50)
        self.refresh_events()

    def section(self, name):
        panel = QWidget()
        layout = QVBoxLayout(panel)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(panel)
        self.tabs.addTab(scroll, name)
        return panel, layout

    def build_calibration(self):
        self.calibration_panel, layout = self.section("Calibration")
        form = QFormLayout()
        self.color = QComboBox()
        self.color.addItems(["red", "blue"])
        self.color.currentTextChanged.connect(self.change_color)
        form.addRow("Track color", self.color)
        layout.addLayout(form)
        row = QHBoxLayout()
        for side in ("left", "right"):
            row.addWidget(button(f"Capture {side}", lambda checked=False, s=side: self.capture_reference(s)))
        layout.addLayout(row)
        self.view_mode = QComboBox()
        self.view_mode.addItems(["Live", "Left reference", "Right reference"])
        self.view_mode.currentIndexChanged.connect(self.display_reference)
        layout.addWidget(self.view_mode)
        self.mask_view = QCheckBox("Show detected-color mask")
        self.mask_view.toggled.connect(self.display_reference)
        layout.addWidget(self.mask_view)
        row = QHBoxLayout()
        for side in ("left", "right"):
            row.addWidget(button(f"Draw {side} ROI", lambda checked=False, s=side: self.draw_roi(s)))
        layout.addLayout(row)
        layout.addWidget(button("Clear ROIs", self.clear_rois))
        hint = QLabel("Drag to draw. Drag inside to move; drag the bottom-right corner to resize. Green = left, gold = right.")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        form = QFormLayout()
        self.hues = QLineEdit("0-12,168-179")
        form.addRow("Hue bands (0–179)", self.hues)
        self.saturation = QSpinBox(); self.saturation.setRange(0, 255); self.saturation.setValue(90)
        self.brightness = QSpinBox(); self.brightness.setRange(0, 255); self.brightness.setValue(50)
        form.addRow("Minimum saturation", self.saturation)
        form.addRow("Minimum brightness", self.brightness)
        self.present = [number(.3, .01, 1), number(.3, .01, 1)]
        self.absent = [number(.1, 0, .99), number(.1, 0, .99)]
        for i, side in enumerate(("Left", "Right")):
            form.addRow(f"{side} present ≥", self.present[i])
            form.addRow(f"{side} absent ≤", self.absent[i])
        self.dwell = number(.2, .03, 2)
        self.gap = number(.35, .05, 5)
        self.timeout = number(3, .1, 20)
        form.addRow("Endpoint dwell (s)", self.dwell)
        form.addRow("Maximum frame gap (s)", self.gap)
        form.addRow("Ambiguous-view timeout (s)", self.timeout)
        layout.addLayout(form)
        self.calibration_result = QLabel("Capture both endpoint images and draw two shared ROIs.")
        self.calibration_result.setWordWrap(True)
        layout.addWidget(self.calibration_result)
        layout.addWidget(button("Validate and apply calibration", self.apply_calibration))
        row = QHBoxLayout()
        row.addWidget(button("Save profile…", self.save_profile))
        row.addWidget(button("Load profile…", self.load_profile))
        layout.addLayout(row)
        layout.addStretch()
        self.hues.textChanged.connect(self.dirty)
        for control in [self.saturation, self.brightness, self.dwell, self.gap, self.timeout, *self.present, *self.absent]:
            control.valueChanged.connect(self.dirty)

    def build_practice(self):
        _, layout = self.section("Practice")
        form = QFormLayout()
        self.session_name = QLineEdit("Practice")
        self.driver = QLineEdit()
        self.robot = QLineEdit()
        for name, widget in (("Session", self.session_name), ("Driver", self.driver), ("Robot configuration", self.robot)):
            form.addRow(name, widget)
        layout.addLayout(form)
        self.start_button = button("Start / resume recording", self.start_recording)
        layout.addWidget(self.start_button)
        layout.addWidget(button("Pause recording", lambda: self.command("pause")))
        layout.addWidget(button("Stop session", lambda: self.command("stop")))
        self.mute = QCheckBox("Mute announcements")
        self.mute.toggled.connect(lambda value: setattr(self.speech, "muted", value))
        layout.addWidget(self.mute)
        self.stats = QLabel("No session events yet")
        self.stats.setWordWrap(True)
        layout.addWidget(self.stats)
        layout.addWidget(button("Invalidate selected event…", self.invalidate_event))
        layout.addWidget(button("Add missed tip to paused segment…", self.manual_event))
        layout.addWidget(button("Export all measurements to CSV…", self.export_csv))
        note = QLabel("First-tip time is measured from Start/resume. Later intervals measure consecutive same-color tips. Type coach notes in Calc's annotation columns.")
        note.setWordWrap(True)
        layout.addWidget(note)
        layout.addStretch()

    def build_integrations(self):
        _, layout = self.section("Calc & audio")
        self.calc_python = QLineEdit(self.default_uno_python())
        self.soffice = QLineEdit(self.default_soffice())
        self.workbook = QLineEdit(str(self.data_dir / "practice.ods"))
        for label, field, save in (("UNO-enabled Python", self.calc_python, False),
                                   ("LibreOffice executable", self.soffice, False),
                                   ("Workbook (.ods)", self.workbook, True)):
            layout.addWidget(QLabel(label))
            row = QHBoxLayout(); row.addWidget(field)
            row.addWidget(button("…", lambda checked=False, f=field, s=save: self.browse_field(f, s)))
            layout.addLayout(row)
        layout.addWidget(button("Connect / open live Calc workbook", self.start_calc))
        self.calc_status = QLabel("Calc is not connected. Events are still saved to SQLite.")
        self.calc_status.setWordWrap(True)
        layout.addWidget(self.calc_status)
        note = QLabel("Calc opens in a dedicated tracker instance. Keep Events columns in their original order; annotate only coach_notes, driver_feedback, and practice_change. Summary is generated automatically.")
        note.setWordWrap(True)
        layout.addWidget(note)
        self.audio_status = QLabel("Speech: Ready")
        self.audio_status.setWordWrap(True)
        layout.addWidget(self.audio_status)
        layout.addWidget(button("Test speech", lambda: self.speech.say("Red, 8.4 seconds")))
        layout.addStretch()

    @staticmethod
    def default_uno_python():
        candidates = ["/Applications/LibreOffice.app/Contents/Resources/python",
                      r"C:\Program Files\LibreOffice\program\python.exe",
                      r"C:\Program Files (x86)\LibreOffice\program\python.exe"]
        return next((p for p in candidates if Path(p).exists()), sys.executable)

    @staticmethod
    def default_soffice():
        candidates = ["/Applications/LibreOffice.app/Contents/MacOS/soffice",
                      r"C:\Program Files\LibreOffice\program\soffice.exe"]
        return next((p for p in candidates if Path(p).exists()), shutil.which("soffice") or "")

    def error(self, exc):
        QMessageBox.warning(self, "Hive tracker", str(exc))

    def dirty(self, *args):
        self.validated = False

    def change_color(self, color):
        self.hues.setText("0-12,168-179" if color == "red" else "95-130")
        self.dirty()

    def choose_video(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choose movement video", "", "Video (*.mp4 *.avi *.mov *.mkv);;All files (*)")
        if path:
            self.source.setText(path)

    def stop_worker(self):
        if self.worker and self.worker.isRunning():
            self.worker.stopping.set()
            if not self.worker.wait(2000):
                raise RuntimeError("Camera is still stopping. Wait a moment and try again.")
        self.worker = None

    def open_capture(self):
        try:
            self.stop_worker()
            text = self.source.text().strip()
            source = int(text) if text.isdigit() else text
            if not isinstance(source, int) and not Path(source).is_file():
                raise ValueError("Choose a video file or enter a camera index")
            self.worker = CaptureWorker(source, self.db_path, self.speech)
            self.worker.status.connect(self.message.setText)
            self.worker.event_added.connect(self.on_event)
            self.worker.session_changed.connect(self.on_session)
            self.worker.tracking_changed.connect(self.set_tracking)
            self.worker.start()
            self.sequence = -1
            self.session_id = None
            self.view_mode.setCurrentIndex(0)
            self.validated = False
            self.message.setText("Opening source; verify/apply calibration for this camera position.")
        except Exception as exc:
            self.error(exc)

    def command(self, name, payload=None):
        if self.worker and self.worker.isRunning():
            self.worker.command(name, payload)
        else:
            self.message.setText("Open a camera or video first.")

    def toggle_video(self):
        if self.worker and isinstance(self.worker.source, str):
            self.command("video_pause")

    def current_frame(self):
        snapshot = self.worker.snapshot() if self.worker else None
        return snapshot["frame"] if snapshot else None

    def capture_reference(self, side):
        frame = self.current_frame()
        if frame is None:
            return self.error("Open a source and wait for an image")
        self.refs[side] = frame.copy()
        self.view_mode.setCurrentIndex(1 if side == "left" else 2)
        self.display_reference()
        self.dirty()

    def draw_roi(self, side):
        self.canvas.draw_side = side
        self.message.setText(f"Drag a rectangle for the {side} ROI. Use the same camera position for both reference images.")

    def rois_changed(self, rois):
        self.profile.rois = rois
        self.dirty()

    def clear_rois(self):
        self.profile.rois = {}
        self.canvas.set_rois({})
        self.dirty()

    def read_profile(self):
        frame = self.refs.get("left")
        if frame is None:
            frame = self.current_frame()
        if frame is None:
            raise ValueError("Capture a reference image first")
        h, w = frame.shape[:2]
        ranges = [[int(v) for v in part.strip().split("-")] for part in self.hues.text().split(",")]
        p = Profile(color=self.color.currentText(), width=w, height=h, rois=self.canvas.rois.copy(),
                    hue_ranges=ranges, saturation_min=self.saturation.value(), value_min=self.brightness.value(),
                    present=[box.value() for box in self.present], absent=[box.value() for box in self.absent],
                    dwell=self.dwell.value(), max_gap=self.gap.value(), transition_timeout=self.timeout.value())
        p.validate()
        return p

    def apply_calibration(self):
        try:
            profile = self.read_profile()
            if set(self.refs) != {"left", "right"}:
                raise ValueError("Capture or load both endpoint reference images")
            results = []
            for side in ("left", "right"):
                obs, fractions, _ = observe(self.refs[side], profile)
                results.append(f"{side.title()} image: left {fractions[0]:.1%}, right {fractions[1]:.1%} → {obs or 'ambiguous'}")
                if obs != side:
                    self.calibration_result.setText("\n".join(results))
                    raise ValueError(f"{side.title()} image does not classify as {side}. Adjust ROIs or thresholds.")
            frame = self.current_frame()
            if frame is not None and frame.shape[:2] != (profile.height, profile.width):
                raise ValueError("Reference and live image dimensions differ; recapture references")
            self.profile = profile
            self.validated = True
            self.command("profile", Profile(**asdict(profile)))
            self.calibration_result.setText("\n".join(results) + "\nCalibration applied. Verify live motion before practice.")
            self.display_reference()
        except Exception as exc:
            self.validated = False
            self.error(exc)

    def display_reference(self, *args):
        index = self.view_mode.currentIndex()
        if index == 0:
            frame = self.current_frame()
        else:
            frame = self.refs.get("left" if index == 1 else "right")
        if frame is not None:
            show = frame
            if self.mask_view.isChecked():
                try:
                    _, _, mask = observe(frame, self.read_profile())
                    show = cv2.cvtColor(mask, cv2.COLOR_GRAY2BGR)
                except (ValueError, KeyError):
                    pass
            self.canvas.set_frame(show)

    def save_profile(self):
        try:
            if not self.validated:
                raise ValueError("Validate and apply calibration before saving")
            path, _ = QFileDialog.getSaveFileName(self, "Save calibration", str(self.data_dir / "calibration.json"), "JSON (*.json)")
            if path:
                for side, frame in self.refs.items():
                    image_path = Path(path).with_name(Path(path).stem + f".{side}.png")
                    ok, encoded = cv2.imencode(".png", frame)
                    if not ok:
                        raise IOError("Could not encode reference image")
                    encoded.tofile(str(image_path))
                self.profile.save(path)
                self.message.setText(f"Saved calibration: {path}")
        except Exception as exc:
            self.error(exc)

    def load_profile(self):
        path, _ = QFileDialog.getOpenFileName(self, "Load calibration", str(self.data_dir), "JSON (*.json)")
        if not path:
            return
        try:
            import numpy as np
            p = Profile.load(path)
            refs = {}
            for side in ("left", "right"):
                image_path = Path(path).with_name(Path(path).stem + f".{side}.png")
                frame = cv2.imdecode(np.fromfile(image_path, dtype=np.uint8), cv2.IMREAD_COLOR)
                if frame is None:
                    raise ValueError(f"Missing/invalid {side} reference image")
                refs[side] = frame
            self.profile, self.refs = p, refs
            self.color.setCurrentText(p.color)
            self.hues.setText(",".join(f"{lo}-{hi}" for lo, hi in p.hue_ranges))
            self.saturation.setValue(p.saturation_min); self.brightness.setValue(p.value_min)
            for i in range(2):
                self.present[i].setValue(p.present[i]); self.absent[i].setValue(p.absent[i])
            self.dwell.setValue(p.dwell); self.gap.setValue(p.max_gap); self.timeout.setValue(p.transition_timeout)
            self.canvas.set_rois(p.rois)
            self.view_mode.setCurrentIndex(1)
            self.display_reference()
            self.dirty()
            self.message.setText("Profile loaded. Check camera placement, then Validate and apply.")
        except Exception as exc:
            self.error(exc)

    def start_recording(self):
        if not self.validated:
            return self.error("Validate and apply the calibration before starting")
        if self.worker and self.worker.paused_video:
            return self.error("Resume video playback before starting recording")
        self.view_mode.setCurrentIndex(0)
        self.tabs.setCurrentIndex(1)
        self.command("start", (self.session_name.text(), self.driver.text(), self.robot.text()))

    def set_tracking(self, active):
        self.active = active
        self.calibration_panel.setEnabled(not active)
        self.canvas.editable = not active
        self.start_button.setEnabled(not active)
        for widget in (self.source, self.browse_source, self.open_source, self.session_name, self.driver, self.robot):
            widget.setEnabled(not active)

    def on_session(self, sid):
        self.session_id = sid or None
        self.refresh_events()

    def on_event(self, event):
        self.refresh_events()

    def refresh_events(self):
        import statistics
        rows = self.store.rows(self.session_id)
        self.table.setRowCount(len(rows))
        for i, row in enumerate(rows):
            values = [row["color"], row["endpoint_to"], row["session_elapsed_s"], row["interval_s"],
                      row["first_tip_s"], "yes" if row["valid"] else "no", row["event_id"]]
            for j, value in enumerate(values):
                self.table.setItem(i, j, QTableWidgetItem("" if value is None else f"{value:.3f}" if isinstance(value, float) else str(value)))
        self.table.resizeColumnsToContents()
        self.table.scrollToBottom()
        values = [r["interval_s"] for r in rows if r["valid"] and r["interval_valid"]]
        count = sum(r["valid"] for r in rows)
        self.stats.setText(f"Valid tips: {count}" + (f"\nLast interval: {values[-1]:.2f} s\nMedian: {statistics.median(values):.2f} s · Best: {min(values):.2f} s" if values else "\nWaiting for consecutive tips"))

    def invalidate_event(self):
        if self.active:
            return self.error("Pause recording before correcting events")
        row = self.table.currentRow()
        if row < 0:
            return self.error("Select an event row first")
        eid = self.table.item(row, 6).text()
        reason, ok = QInputDialog.getText(self, "Invalidate event", "Reason (required)")
        if ok and reason.strip():
            try:
                self.store.invalidate(eid, reason.strip())
                self.refresh_events()
            except Exception as exc:
                self.error(exc)

    def manual_event(self):
        if self.active or not self.worker or not self.worker.session_id:
            return self.error("Pause a session before inserting a missed tip")
        elapsed, ok = QInputDialog.getDouble(self, "Missed tip", "Event time in session seconds (current segment only)", 0, 0, 86400, 3)
        if not ok:
            return
        direction, ok = QInputDialog.getItem(self, "Missed tip", "Completed direction", ["left → right", "right → left"], 0, False)
        if not ok:
            return
        reason, ok = QInputDialog.getText(self, "Missed tip", "Reason (required)")
        if ok and reason.strip():
            origin, destination = direction.split(" → ")
            self.command("manual", (elapsed, origin, destination, reason.strip()))

    def export_csv(self):
        path, _ = QFileDialog.getSaveFileName(self, "Export measurements (notes remain in Calc)", str(self.data_dir / "events.csv"), "CSV (*.csv)")
        if path:
            try:
                self.store.export(path)
                self.message.setText(f"Exported measurements: {path}")
            except Exception as exc:
                self.error(exc)

    def browse_field(self, field, save):
        if save:
            path, _ = QFileDialog.getSaveFileName(self, "Choose workbook", field.text(), "Calc (*.ods)")
        else:
            path, _ = QFileDialog.getOpenFileName(self, "Choose executable", field.text())
        if path:
            field.setText(path)

    def start_calc(self):
        if self.bridge and self.bridge.state() != QProcess.ProcessState.NotRunning:
            return self.message.setText("Calc bridge already running")
        if not Path(self.calc_python.text()).is_file() or not Path(self.soffice.text()).is_file():
            return self.error("Select valid UNO Python and LibreOffice executables")
        if Path(self.workbook.text()).suffix.lower() != ".ods":
            return self.error("Choose a workbook with an .ods extension")
        self.bridge_stop = self.data_dir / "calc-bridge.stop"
        self.bridge_stop.unlink(missing_ok=True)
        self.bridge = QProcess(self)
        self.bridge.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.bridge.readyReadStandardOutput.connect(self.read_bridge)
        self.bridge.errorOccurred.connect(lambda err: self.calc_status.setText(f"Calc bridge error: {err}"))
        self.bridge.finished.connect(lambda code, status: self.calc_status.setText(f"Calc bridge stopped (exit {code}); events remain in SQLite"))
        self.bridge.start(self.calc_python.text(), [str(Path(__file__).with_name("calc_bridge.py")),
            "--db", str(self.db_path), "--workbook", str(Path(self.workbook.text()).resolve()), "--soffice", self.soffice.text(),
            "--stop-file", str(self.bridge_stop)])
        self.calc_status.setText("Starting Calc bridge…")

    def read_bridge(self):
        text = bytes(self.bridge.readAllStandardOutput()).decode("utf-8", errors="replace").strip()
        if text:
            line = text.splitlines()[-1]
            try:
                line = json.loads(line)["status"]
            except (ValueError, KeyError):
                pass
            self.calc_status.setText(line)

    def refresh(self):
        self.audio_status.setText("Speech: " + ("Muted" if self.speech.muted else self.speech.status))
        data = self.worker.snapshot() if self.worker else None
        if not data or data["sequence"] == self.sequence:
            return
        self.sequence = data["sequence"]
        if self.view_mode.currentIndex() == 0:
            show = data["frame"]
            if self.mask_view.isChecked() and data["mask"] is not None:
                show = cv2.cvtColor(data["mask"], cv2.COLOR_GRAY2BGR)
            self.canvas.set_frame(show)
        l, r = data["fractions"]
        cycle = f" · Current cycle {data['cycle']:.1f} s" if data["cycle"] is not None else ""
        self.readout.setText(f"Observed: {data['observation'] or 'ambiguous'} · Last confirmed endpoint: {data['stable'] or 'unknown'}"
                             f"\nCandidate: {data['candidate'] or 'none'} ({data['candidate_age']:.2f} s) · Ambiguous for {data['ambiguous_age']:.2f} s"
                             f"\nLeft color {l:.1%} · Right color {r:.1%} · Session {data['elapsed']:.1f} s{cycle}"
                             f"\nContinuity resets: {data['reset_count']} · Last reset: {data['last_reset']}")

    def closeEvent(self, event):
        try:
            self.stop_worker()
        except RuntimeError as exc:
            self.message.setText(str(exc))
            event.ignore()
            return
        self.speech.stopping.set()
        if self.bridge and self.bridge.state() != QProcess.ProcessState.NotRunning:
            self.bridge_stop.touch()
            if not self.bridge.waitForFinished(2500):
                self.bridge.terminate()
                if not self.bridge.waitForFinished(1000):
                    self.bridge.kill()
                    self.bridge.waitForFinished(1000)
        self.store.close()
        event.accept()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", default="data", help="Local database, profiles and workbook directory")
    args = parser.parse_args()
    app = QApplication(sys.argv[:1])
    app.setStyle("Fusion")
    window = Window(args.data_dir)
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
