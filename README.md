# BIOBUZZ hive practice tracker

A local PySide6 application for timing completed hive position changes from a
fixed side-view camera. Track **one alliance color at a time**, using two shared
rectangular ROIs. No AprilTags, cloud services, or trained model are required.

## Run on this Mac

The project virtual environment has been installed:

```bash
.venv/bin/python -m hive_tracker
```

Run these commands from the project directory. All practice data defaults to the
local `data/` folder. To use another location:

```bash
.venv/bin/python -m hive_tracker --data-dir /path/to/practice-data
```

For a fresh macOS installation with Python 3.11 or newer:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -e .
.venv/bin/python -m hive_tracker
```

## Install on Windows

Copy this project to the PC (exclude the Mac `.venv`). Install Python 3.11 or
newer and LibreOffice. In PowerShell, from the project directory:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
.\.venv\Scripts\python.exe -m hive_tracker
```

Using the Python executable directly avoids PowerShell activation-policy issues.
A prebuilt Windows executable is not included; this release runs from Python.
The installed Mac dependency versions are recorded in `requirements-tested.txt`.
Windows still needs its own hardware and LibreOffice verification.

## Try without a camera

```bash
.venv/bin/python tools/generate_demo.py
```

On Windows, substitute `.\.venv\Scripts\python.exe` for `.venv/bin/python`.

1. Open `data/demo/demo.avi` through **Video… → Open source**.
2. Load `data/demo/demo.json` in Calibration. Its two PNG reference images must
   remain beside the JSON file.
3. Click **Validate and apply calibration** (scroll down in the calibration panel).
4. Switch the view to Live. During a stable position, click **Start / resume recording**.
5. The synthetic footage alternates positions every three seconds. The first tip
   shows a separate start-to-first time; subsequent intervals should be about 3 s.

The demo lasts 20 seconds. Reopen it to replay. Pause/play lets you freeze video
for reference capture; it also pauses recording. Resume recording explicitly.
Video event times use decoded presentation timestamps (with a frame-rate fallback
if the backend does not provide increasing timestamps). Replay wall-clock dates
are anchored to playback start, **not the date the video was originally recorded**.

## Calibrate the real field

1. Set a fixed side view. Enter camera index `0` and open it; try `1`, etc. if needed.
   macOS may ask for camera access for the terminal/Python process.
2. Select red or blue. Hold the mechanism at the left endpoint and click
   **Capture left**. Repeat with **Capture right**, without moving the camera.
3. Choose a reference view. Click **Draw left ROI**, then drag a rectangle. Repeat
   for the right. Both reference images share the same two image-space regions.
4. Drag inside a rectangle to move it. Drag near its bottom-right corner to resize.
   Use **Clear ROIs** or draw a replacement to start again.
5. Enable the color-mask preview and tune hue bands, saturation/brightness, and
   occupancy thresholds as necessary. Red defaults to two hue bands because its
   hue wraps around OpenCV's 0–179 scale.
6. **Validate and apply calibration** checks both reference patterns and displays
   occupancy percentages. Save the profile and its reference images together.
7. Verify live movement. Start only while a stable endpoint is visible. No event
   is generated just because the initial position is recognized.

For best timing, place ROIs so the endpoint pattern becomes visible near the end
of the swing. A 200 ms dwell rejects brief patterns but cannot fix an ROI that
recognizes the endpoint too early. Defaults are starting values, not field-tuned
thresholds. The camera must stay fixed; reopen/reapply calibration after moving it.
A resolution change disables tracking until calibration matches.

## Practice and corrections

- Start creates a session; Pause/Resume creates a fresh timing segment. Stop ends
  the session. Editing calibration while paused may start a new session when it
  changes the profile. Metadata is fixed when a session is first created.
- Each confirmed opposite endpoint produces one durable event and an announcement.
- A frame gap or continuously ambiguous view exceeding **Ambiguous-view timeout**
  breaks timing continuity. The timeout measures uninterrupted ambiguity, not the
  total time since leaving the previous endpoint. Clear endpoint evidence resets
  that ambiguity timer; the new endpoint must still satisfy its full dwell.
  After a genuine visibility timeout, reacquiring an endpoint establishes position
  without counting a tip. The next observed transition is a first tip.
- The preview shows the last confirmed endpoint, current candidate and dwell age,
  ambiguity duration, and continuity-reset count/reason. A confirmed position is
  not by itself proof that an event was recorded. If resets persist, inspect ROI
  percentages and adjust the ambiguity timeout to the observed mechanism movement;
  do not bridge long occlusions that could hide multiple tips.
- Pause before invalidating a selected false event. Give a reason. Dependent
  intervals are recalculated and an audit record is retained.
- **Add missed tip** accepts a session-relative timestamp within the current
  paused segment while the capture worker is still open. Use it before ending a
  replay/session. This first version does not provide an editor for inserting
  historical missed events after the source has closed.
- Mute affects speech only. eSpeak NG is used if available on PATH; otherwise the
  app uses macOS `say` or Windows System.Speech via PowerShell. No audio is sent
  off the computer.
- Export CSV produces measurements for all sessions in this data directory. Coach
  annotations remain in the `.ods` workbook and are not included in that CSV.

## Live LibreOffice Calc

The application saves every accepted event to `events.sqlite3` first. A separate
helper process polls the ledger and updates a dedicated open Calc workbook, usually
within a second. Camera capture does not wait for Calc.

1. Open **Calc & audio**.
2. Check the LibreOffice executable and **UNO-enabled Python** paths. The app tries
   the usual bundled paths automatically:
   - macOS: `/Applications/LibreOffice.app/Contents/Resources/python`
   - Windows: `C:\Program Files\LibreOffice\program\python.exe`
3. Choose an `.ods` workbook and click **Connect / open live Calc workbook**.
4. In Calc, use the **Events** sheet for measurements and annotate only
   `coach_notes`, `driver_feedback`, and `practice_change`. **Summary** is generated.

The helper uses a dedicated LibreOffice profile (`.libreoffice-tracker` beside the
workbook) and a localhost-only UNO connection on port 2002. Close an already-open
copy of the chosen workbook in your ordinary LibreOffice instance before connecting.
Do not rearrange columns, sort Events, or edit IDs/measurement cells during capture.
The helper preserves annotation cells and does not select cells or move the cursor.
It saves after event changes and approximately every five seconds for notes; save
manually in Calc before closing it. The application requests a final save on exit.

If the helper cannot connect, recording continues in SQLite. The GUI displays the
failure. Reconnect with the same workbook to reconcile by event ID. Annotations are
stored in Calc, not SQLite: back up **both** the workbook and database. To restore
notes, use the existing workbook; do not replace it with a measurement-only export.

### Verify the UNO interpreter

From PowerShell, for a typical Windows install:

```powershell
& 'C:\Program Files\LibreOffice\program\python.exe' -c 'import uno, sqlite3; print("UNO ready")'
```

On macOS:

```bash
/Applications/LibreOffice.app/Contents/Resources/python -c 'import uno, sqlite3; print("UNO ready")'
```

If the path is absent, choose an interpreter supplied/configured for your installed
LibreOffice version. A generic `pip install uno` is not the LibreOffice Python
bridge. The vision virtual environment does not need to import UNO.

**Local validation limitation:** on the development Mac, the installed LibreOffice
bundled Python exited with signal 9, and the alternate installed Python 3.12 crashed
while importing that UNO installation. Thus the real Calc connection and behavior
while a coach is actively editing a cell remain unverified here. The row-sync logic
is covered by tests, including idempotency and preserving annotation columns.
Validate the live bridge on the Windows PC before relying on it at practice.

## Files and implementation

- `hive_tracker/app.py`: GUI and calibration workflow.
- `hive_tracker/canvas.py`: mouse-driven image-space ROI editor.
- `hive_tracker/core.py`: profile validation, occupancy classifier, state machine.
- `hive_tracker/vision.py`: HSV mask and ROI occupancy.
- `hive_tracker/runtime.py`: capture, detection, event recording, offline speech.
- `hive_tracker/storage.py`: SQLite, corrections, audit history, CSV export.
- `hive_tracker/calc_bridge.py`: separate UNO helper and per-session summaries.
- `tools/generate_demo.py`: synthetic video and calibration.
- `docs/specifications-and-algorithm-design.md`: design and field validation targets.

SQLite contains sessions, segments (including gap reasons), events, and audit
records. Profile JSON and two PNG reference images are separate files. Avoid
changing database/schema files by hand. The application has no telemetry.

## Tests and current limits

```bash
.venv/bin/python -m unittest discover -s tests -v
```

Tests include timed transitions, partial tips, bounce, timeout/gap recovery, red hue
wrap and blue masks, profile persistence, correction recalculation, Calc row-sync
idempotency/notes, GUI construction and ROI drawing, and a synthetic video replay
that produces timestamped SQLite events. Qt tests run offscreen.

This implementation has been tested on macOS using synthetic footage. No actual
hive footage, USB camera, Windows runtime, or successful live UNO connection was
available for end-to-end field validation. Accuracy targets in the design document
are not yet measured. Snapshot calibration does not prove performance under robot
occlusion. There is no automatic camera-movement detector, recorded evidence clips,
or reliable way to infer tips hidden during a long occlusion. Those conditions
require operator review or a new timing baseline.
