"""Workers own capture, detection, persistence and speech; UI polls bounded preview."""
from dataclasses import asdict
from datetime import datetime, timezone, timedelta
import queue
import shutil
import subprocess
import sys
import threading
import time
import cv2
from PySide6.QtCore import QThread, Signal
from .core import Detector, Tip
from .storage import Store
from .vision import observe


class Speech(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True)
        self.messages = queue.Queue(maxsize=10)
        self.muted = False
        self.status = "Ready"
        self.stopping = threading.Event()

    def say(self, text):
        if not self.muted:
            try:
                self.messages.put_nowait(text)
            except queue.Full:
                self.status = "Speech queue full; announcement skipped"

    def run(self):
        while not self.stopping.is_set():
            try:
                text = self.messages.get(timeout=.2)
            except queue.Empty:
                continue
            if self.muted:
                continue
            try:
                exe = shutil.which("espeak-ng")
                if exe:
                    cmd = [exe, text]
                elif sys.platform == "darwin":
                    cmd = ["/usr/bin/say", text]
                elif sys.platform == "win32":
                    # The generated message contains only color names and numbers.
                    cmd = ["powershell.exe", "-NoProfile", "-Command",
                           "Add-Type -AssemblyName System.Speech; "
                           "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                           "$s.Speak([Console]::In.ReadToEnd())"]
                else:
                    raise RuntimeError("Install eSpeak NG for speech")
                subprocess.run(cmd, input=text, text=True, check=True, timeout=20,
                               stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                self.status = "Ready"
            except Exception as exc:
                self.status = f"Speech error: {exc}"


class CaptureWorker(QThread):
    status = Signal(str)
    event_added = Signal(object)
    session_changed = Signal(str)
    tracking_changed = Signal(bool)

    def __init__(self, source, db_path, speech):
        super().__init__()
        self.source = source
        self.db_path = db_path
        self.speech = speech
        self.commands = queue.Queue()
        self.lock = threading.Lock()
        self.latest = None
        self.preview_sequence = 0
        self.paused_video = False
        self.session_id = None
        self.active = False
        self.stopping = threading.Event()

    def command(self, name, payload=None):
        self.commands.put((name, payload))

    def snapshot(self):
        with self.lock:
            return self.latest

    def run(self):
        store = None
        cap = None
        self.profile = None
        self.detector = None
        self.segment_id = None
        self.session_start = self.segment_start = None
        self.last_event_time = None
        self.time_now = None
        self.last_observation = None
        self.last_reset = "None"
        self.reset_count = 0
        self.wall_origin = datetime.now(timezone.utc)
        self.source_origin = None
        file_source = isinstance(self.source, str)
        try:
            store = Store(self.db_path)
            cap = cv2.VideoCapture(self.source)
            if not cap.isOpened():
                raise RuntimeError("Cannot open source. Check camera index and camera permissions.")
            if not file_source:
                cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
                cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
                cap.set(cv2.CAP_PROP_FPS, 30)
                cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            fps = cap.get(cv2.CAP_PROP_FPS)
            if not fps or fps <= 0:
                fps = 30
            frame_index = 0
            previous_video_time = None
            due = time.monotonic()
            self.status.emit("Source ready" + (" — replay timestamps are relative to this playback" if file_source else ""))
            while not self.stopping.is_set():
                while not self.commands.empty():
                    name, payload = self.commands.get_nowait()
                    try:
                        if name == "profile":
                            payload.validate()
                            if self.active:
                                raise ValueError("Pause before changing calibration")
                            if self.profile is not None and asdict(self.profile) != asdict(payload):
                                self.session_id = None
                                self.session_changed.emit("")
                            self.profile = payload
                            self.detector = Detector(payload)
                        elif name == "start":
                            if self.active:
                                continue
                            if (self.time_now is None or self.detector is None or self.detector.stable is None
                                    or self.last_observation != self.detector.stable
                                    or self.detector.candidate_since is None
                                    or self.time_now-self.detector.candidate_since < self.profile.dwell):
                                raise ValueError("Wait for a stable LEFT or RIGHT endpoint before starting")
                            if self.session_id is None:
                                self.session_id = store.session(*payload, self.profile.color, self.source, asdict(self.profile))
                                self.session_start = self.time_now
                                self.session_changed.emit(self.session_id)
                            self.segment_start = self.time_now
                            self.segment_id = store.segment(self.session_id, self.time_now, "Start/resume")
                            self.last_event_time = None
                            self.active = True
                            self.tracking_changed.emit(True)
                            self.status.emit("Recording")
                        elif name in ("pause", "stop"):
                            self.active = False
                            self.tracking_changed.emit(False)
                            if name == "stop":
                                self.session_id = None
                            self.status.emit("Paused — resume starts a fresh interval" if name == "pause" else "Stopped")
                        elif name == "video_pause":
                            self.paused_video = not self.paused_video
                            if self.active:
                                self.active = False
                                self.tracking_changed.emit(False)
                            self.status.emit("Video paused" if self.paused_video else "Video playing; press Start to record")
                        elif name == "invalidate":
                            store.invalidate(*payload)
                            self.event_added.emit(None)
                        elif name == "manual":
                            if self.active or self.session_id is None:
                                raise ValueError("Pause an existing session before adding a missed tip")
                            elapsed, origin, destination, reason = payload
                            t = self.session_start + elapsed
                            if t < self.segment_start or t > self.time_now:
                                raise ValueError("Manual time must be inside the current timing segment")
                            tip = Tip(t, t, origin, destination, 0)
                            utc = self.wall_origin + timedelta(seconds=t-self.source_origin)
                            store.add(self.session_id, self.segment_id, tip, self.session_start, utc, "manual", reason)
                            self.event_added.emit(None)
                    except Exception as exc:
                        self.status.emit(f"Action failed: {exc}")
                if file_source and self.paused_video:
                    self.stopping.wait(.02)
                    continue
                if file_source:
                    if self.stopping.wait(max(0, due-time.monotonic())):
                        break
                ok, frame = cap.read()
                received = time.monotonic()
                if not ok:
                    self.status.emit("End of video" if file_source else "Camera disconnected — recording stopped")
                    break
                if file_source:
                    pts = cap.get(cv2.CAP_PROP_POS_MSEC)/1000
                    if previous_video_time is not None and pts <= previous_video_time:
                        pts = previous_video_time + 1/fps
                    timestamp = pts if pts >= 0 else frame_index/fps
                    previous_video_time = timestamp
                    due = received + 1/fps
                else:
                    timestamp = received
                frame_index += 1
                self.time_now = timestamp
                if self.source_origin is None:
                    self.source_origin = timestamp
                    self.wall_origin = datetime.now(timezone.utc)
                observation = None
                fractions = [0, 0]
                mask = None
                if self.profile:
                    try:
                        observation, fractions, mask = observe(frame, self.profile)
                        self.last_observation = observation
                        tip, gap = self.detector.update(observation, timestamp)
                        if gap:
                            self.last_reset = gap
                            self.reset_count += 1
                        if gap and self.active:
                            self.segment_start = timestamp
                            self.segment_id = store.segment(self.session_id, timestamp, gap)
                            self.last_event_time = None
                            self.status.emit(gap + " — new timing baseline")
                        if tip and self.active:
                            utc = self.wall_origin + timedelta(seconds=tip.time-self.source_origin)
                            event = store.add(self.session_id, self.segment_id, tip, self.session_start, utc)
                            self.last_event_time = tip.time
                            self.event_added.emit(event)
                            if event["interval_s"] is None:
                                spoken = f'{self.profile.color}, first tip, {event["first_tip_s"]:.1f} seconds'
                            else:
                                spoken = f'{self.profile.color}, {event["interval_s"]:.1f} seconds'
                            self.speech.say(spoken)
                    except Exception as exc:
                        self.active = False
                        self.tracking_changed.emit(False)
                        self.profile = None
                        self.detector = None
                        self.status.emit(f"Tracking disabled: {exc}")
                self.preview_sequence += 1
                data = {"frame": frame, "mask": mask, "sequence": self.preview_sequence,
                        "time": timestamp, "fractions": fractions, "observation": observation,
                        "stable": self.detector.stable if self.detector else None,
                        "candidate": self.detector.candidate if self.detector else None,
                        "candidate_age": (timestamp-self.detector.candidate_since
                                          if self.detector and self.detector.candidate_since is not None else 0),
                        "ambiguous_age": (timestamp-self.detector.ambiguous_since
                                          if self.detector and self.detector.ambiguous_since is not None else 0),
                        "reset_count": self.reset_count, "last_reset": self.last_reset,
                        "elapsed": timestamp-self.session_start if self.session_start is not None else 0,
                        "cycle": timestamp-(self.last_event_time if self.last_event_time is not None else self.segment_start)
                                  if self.active else None}
                with self.lock:
                    self.latest = data
        except Exception as exc:
            self.status.emit(f"Source error: {exc}")
        finally:
            self.active = False
            self.tracking_changed.emit(False)
            if cap:
                cap.release()
            if store:
                store.close()
