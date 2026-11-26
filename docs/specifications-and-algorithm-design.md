# BIOBUZZ practice tip tracker

Status: initial implementation available; synthetic tests pass. Real field footage,
Windows deployment, and live LibreOffice integration validation remain pending.
See `../README.md` for installation, usage, and current implementation limits.
Prepared: 2026-11-25. Intended use: local team practice and driver training.

## Objective and scope

Use a fixed USB camera to detect completed hive tips, identify red or blue,
record event timestamps and elapsed times, and announce results through the
computer speakers. Maintain a local LibreOffice Calc workbook for review.
All processing and speech should work offline after installation.

This measures tip-to-tip throughput. It does not separately measure collection,
travel, aiming, and shooting time. Those require additional operator inputs or
robot telemetry. Ball counting and automatic scoring are outside the first version.

## Verified game context

The FIRST season page identifies the 2026–2027 game as BIOBUZZ. The linked
competition manual retrieved on the date above displays TU10. Sections 9.6 and
9.6.2 describe one red and one blue hive, each with two cells and two stable
positions. Section 9.6 describes unique AprilTag clusters underneath the cells.
Section 10.5.1 defines a completed tip as a transition to the other stable position
followed by the previously disengaged damper contacting the frame.

Consequently, movement alone is insufficient evidence. Camera-based stable-endpoint
detection is a training proxy for completion unless damper contact is actually
visible. Confirm the proxy against video before relying on timing measurements.
Do not infer that discharged balls alone establish a completed tip.

## Confirmed requirements and approach

Develop on macOS and deploy on a Windows PC. Use the official field mechanism,
one fixed side-view USB camera, and one selected alliance color at a time. The
coach reports that all four cells are visible from this position. AprilTags and
added markers are outside the current design. Sample movement video is pending.

Use two manually drawn regions of interest (ROIs), left and right, chosen so the
selected color occupies one region at one endpoint and the other region at the
opposite endpoint. These regions need not cover entire cells: choose small areas
that distinguish endpoints and avoid stationary colored structure. Validate that
other cells do not create the same pattern. Define LEFT and RIGHT as image-space
labels and verify their physical meaning during calibration.

Use Python and OpenCV color segmentation to measure the fraction of each ROI
occupied by the selected red or blue color. Confirm a tip only when a known stable
pattern changes to the opposite stable pattern. No machine learning is needed for
this initial design. Camera placement is fixed; moving it requires recalibration.

The requested metric is the interval between consecutive same-color tips. Append
rows live to an open Calc workbook while allowing the coach to annotate them.

## Hardware and software

- Existing computer, Python, LibreOffice Calc, USB camera, stable mount, speakers.
- Start trials at 1280×720 and 30 fps; evaluate 60 fps if supported and motion blur
  limits endpoint detection. These are starting settings, not hardware guarantees.
- Python virtual environment with OpenCV and NumPy. Select and pin versions after checking the target OS and Python.
- Standard-library SQLite for durable storage, CSV for portable export, and a
  LibreOffice UNO adapter for live updates to an `.ods` workbook.
- eSpeak NG for fully open-source offline speech. Run speech outside the camera
  processing loop. Native OS speech is an optional convenience alternative.

Avoid buying equipment until a short recording from the available camera has
established visibility and image quality. Lock exposure/focus/white balance if the
camera supports it and doing so improves consistency under practice lighting.

## GUI and visual calibration

Recommended toolkit: PySide6 with Qt Widgets. Use OpenCV for camera capture and
image processing, and Qt for windows, controls, image display, and mouse interaction.
Develop on macOS; build and test the Windows distribution on Windows.

Provide a calibration screen and a practice screen. Calibration workflow:

1. Select the camera or a recorded video and the color to track.
2. With the hive in the left endpoint, click **Capture left position** to retain
   a still image. Support retaking it or selecting a frame from recorded video.
3. Repeat with **Capture right position**, without moving the camera.
4. Click **Draw left ROI** and drag a rectangle over the image. Repeat for the
   right ROI. Allow moving, resizing, deleting, and redrawing the rectangles.
5. Overlay the same two ROIs on both reference images. These are two shared camera
   regions, not four independent rectangles. Switching reference images must keep
   coordinates identical.
6. Show a two-by-two calibration table: left/right ROI occupancy on each endpoint
   image, plus a color-mask preview. Warn when the two endpoint patterns are not
   distinguishable; allow ROI and color-threshold adjustment.
7. Save a named calibration profile and reference images. Test the profile on live
   motion before accepting it for practice. Still images can suggest thresholds,
   but do not establish temporal noise or validate completed-tip detection.

Implement the image canvas with `QGraphicsView`/`QGraphicsScene`, a pixmap item,
and custom editable rectangle items. Map mouse coordinates through `mapToScene`
into source-image coordinates, accounting for scaling and letterboxing. Clamp
rectangles to image bounds and reject empty or tiny selections. Store source image
dimensions and normalized coordinates; a changed crop, aspect ratio, or camera
position requires recalibration. Window resizing must not change the selected ROI.

The practice screen shows the live image with ROI overlays, current endpoint,
occupancy values, elapsed cycle timer, last interval, event count, recent events,
and camera/Calc/audio status. Include Start, Pause, Stop, Mute, and calibration
profile selection. Freeze calibration changes during an active timing segment.

Keep acquisition/vision work off the GUI thread, delivering bounded preview
updates through Qt signals. All widget updates happen on the GUI thread. Speech
and Calc writes use independent workers so neither freezes the interface or
capture. Ensure image buffers remain valid when handed between workers and Qt.

GUI validation: drawing in any drag direction, resizing the window, high-DPI
displays on Mac and Windows, reference-image switching, profile save/load, and
camera disconnect must preserve coordinates or clearly invalidate calibration.

## User workflow

1. Select camera, tracked color, session name, driver, robot configuration, and notes.
2. Position the camera and draw left and right ROIs for the selected color.
3. Record both stable positions and several complete tips for calibration.
4. Verify color masks and occupancy values in an annotated live preview.
5. Press Start while the selected hive is stationary and its endpoint is known.
6. Each confirmed tip adds an event and announces, for example, “Blue, 8.4 seconds.”
7. Pause for resets or manual handling; resume with a fresh timing baseline.
8. Stop, review flagged intervals, correct mistakes, and save/export the workbook.

Provide Start, Pause, Resume, Stop, Mute, manual event insertion, and event
invalidation controls. Keep automatic observations and correction history so
mistakes can be audited. Manual corrections must recompute affected intervals.

## Timing definitions

- `timestamp_local`: timezone-aware wall-clock timestamp including UTC offset.
- `timestamp_utc`: corresponding UTC timestamp for unambiguous storage.
- `session_elapsed_s`: event time relative to the current session start.
- `interval_s`: time since the preceding valid tip of the same color in the same
  uninterrupted timing segment. Changing the selected color starts a new segment.
- First tip: time since Start/Resume, stored as `first_tip_s`, with `interval_s`
  empty. Announce “Blue, first tip, 12.3 seconds.” Exclude it from steady-cycle stats.
- `motion_duration_s`: optional time from movement onset to completed tip, clearly
  separate from the collection/shooting throughput interval.

Use a monotonic clock for duration arithmetic, never wall-clock subtraction.
Timestamp frames immediately after capture; characterize camera buffering latency.
For replay, use recorded frame timestamps, not video-processing runtime.
After endpoint confirmation, assign the event to the first frame of the sustained
endpoint run, not the later frame when the confirmation window completes.
Keep both event and confirmation times. This still estimates completion rather
than guaranteeing exact physical contact timing.

Pause, camera failure, restart, or an unresolved visibility gap starts a new timing
segment. Do not silently combine intervals across those boundaries. If an event
may have been missed, mark the affected interval invalid rather than reporting an
apparently slow but misleading cycle.

## Vision and event algorithm

### Calibration and observations

Store camera resolution, normalized ROI coordinates, selected color, HSV ranges,
per-ROI occupancy thresholds, dwell time, and maximum transition/gap durations.
Keep a separate calibration profile per color and camera arrangement. Red may
require two hue bands around the HSV hue wrap boundary. Saturation and brightness
limits help reject gray or dark backgrounds. Tune using actual practice footage.

For each frame, apply the color mask and light morphological cleanup, then compute:

```text
left_fraction  = selected-color pixels in left ROI  / left ROI area
right_fraction = selected-color pixels in right ROI / right ROI area
```

Use distinct PRESENT and ABSENT thresholds (`present > absent`) per ROI. Values
between thresholds are uncertain. “No red” means below the calibrated absence
threshold, not exactly zero pixels. For initial experiments, 0.30 present and 0.10
absent are illustrative only; choose actual values from endpoint recordings.

| Left ROI | Right ROI | Observation |
| --- | --- | --- |
| Present | Absent | LEFT endpoint candidate |
| Absent | Present | RIGHT endpoint candidate |
| Present | Present | Ambiguous; no endpoint confirmation |
| Absent | Absent | Transition or occlusion; no endpoint confirmation |
| Uncertain | Any, or vice versa | Ambiguous; no endpoint confirmation |

Occupancy alone cannot distinguish every occlusion from motion. Require opposite
endpoint evidence; disappearance alone never counts. Show both fractions, masks,
and state in the preview. Validate that the endpoint pattern occurs near completed
travel rather than early in the swing; reposition ROIs if necessary. A longer dwell
alone cannot correct a pattern that consistently appears too early.

### State machine for the selected color

`UNINITIALIZED → STABLE_LEFT → TRANSITION → STABLE_RIGHT → TRANSITION → STABLE_LEFT`

1. Require a continuous stable observation window to initialize without emitting
   an event. Initialization establishes position, not a completed tip.
2. On leaving a stable pattern, retain the origin and start a transition candidate.
3. Confirm the opposite pattern only after a continuous dwell, initially 150–250 ms
   for calibration trials. Use elapsed frame time, not a fixed frame count.
4. Emit exactly one event, timestamped at the beginning of that confirmed endpoint
   run, and replace the origin with the new stable endpoint.
5. Returning to the origin cancels the candidate without a tip. Ambiguous frames
   reset the endpoint dwell; they never satisfy part of a continuous dwell.
6. A direct LEFT-to-RIGHT observation can be valid with continuous capture: do not
   require an intermediate pattern to appear in a sampled frame. Excessive frame
   gaps invalidate this inference.
7. A short ambiguous period is expected during movement. Time out continuous
   ambiguity, not the total time away from the previous endpoint. Any clear
   endpoint observation ends the ambiguity run; opposite-endpoint dwell may finish
   after the previous ambiguity deadline. Interrupted dwell still restarts.
   If uninterrupted ambiguity or lost capture exceeds its configured limit, enter
   UNKNOWN, flag the timing segment, and reinitialize without inventing a tip.
   The ambiguity timeout should exceed normal periods without endpoint evidence.
   Show candidate/dwell age, ambiguity duration, and reset count/reason in the GUI.
8. Sustained endpoint confirmation rejects bounce. Any optional refractory period
   must be shorter than a plausible genuine cycle and must not replace state logic.

The first accepted tip establishes the consecutive-tip baseline. Start-to-first-tip
is supplementary, not a normal cycle. Do not infer unseen tips after an occlusion.
No yellow-ball detector is required. This remains a visible-endpoint timing proxy;
compare it to completion in the sample video before claiming timing accuracy.

### Processing pipeline

```text
camera reader → latest timestamped frame → ROI occupancy → selected-color state machine
                                                        ↓
                                              durable event transaction
                                                        ↓
                                         Calc update queue + speech queue
```

Use a bounded latest-frame queue to prevent latency growth, but flag excessive
frame gaps because dropping frames can lose evidence. Capture must keep running
while speech or LibreOffice is busy. Database failures should visibly pause event
acceptance; failed Calc updates remain queued for retry from the event ledger.

## Storage and LibreOffice integration

SQLite is the authoritative local event ledger, allowing recovery if Calc closes
or becomes unresponsive. Commit accepted events before queuing announcements and
spreadsheet writes. Export UTF-8 CSV for easy portability and an `.ods` workbook
for the coach. An open CSV in Calc is not a reliable live-refresh mechanism.

For live rows, use LibreOffice's UNO API with a local-only connection and a
dedicated workbook. Verify the Python/UNO bridge on the actual operating system;
the Python environment that runs vision may need a separate UNO helper process.
Do not repeatedly overwrite an `.ods` file that Calc has open. Reconcile using
unique event IDs so reconnects cannot append duplicates. Save periodically and
on Stop. If Calc is unavailable, continue durable logging and show a sync warning.

### Preserve live annotations

The application owns measurement columns; the coach owns annotation columns such
as `coach_notes`, `driver_feedback`, and `practice_change`. Append each new event
without replacing the sheet, selecting cells, or moving the active cursor. Do not
sort or rebuild the Events sheet while acquisition is running. Use a separate
Summary sheet for sorted views, and annotate only the dedicated columns.

On reconnection, reconcile by `event_id`, not remembered row number. Update only
application-owned cells and never clear existing annotation cells. SQLite is the
authority for measurements; Calc is the authority for coach annotations. Save the
workbook periodically to persist those notes. Any recovery/export that creates a
replacement workbook must explicitly merge annotations by event ID from the
existing workbook; do not imply that the event database backs up notes it has not
imported. A recovery CSV contains measurements only unless notes were imported.

“Live” means queued immediately after event commitment, with a proposed target of
under 1 second when Calc is available and idle. Editing a cell may defer a write;
retry without interrupting the coach and show pending synchronization status.
Validate this behavior on Windows before practice use.

### Cross-platform boundaries

Keep vision, state logic, storage, and video replay platform-independent. Isolate
camera selection, speech invocation, and the UNO connection behind adapters.
Develop and replay sample video on the Mac; perform a Windows smoke test covering
USB capture, Python/UNO compatibility, audio, workbook editing, and reconnection.
Do not assume that a working Mac Python environment can simply be copied to Windows.

Proposed event columns:

| Field | Meaning |
| --- | --- |
| session_id, segment_id, event_id | Stable identifiers for recovery and deduplication |
| driver, robot_config | Practice metadata |
| color, color_tip_number | Red/blue and per-color event sequence |
| timestamp_local, timestamp_utc | Human-readable event timestamps |
| session_elapsed_s | Elapsed session time |
| interval_s, first_tip_s | Separate steady-cycle and first-tip measures |
| motion_duration_s | Optional mechanism movement duration |
| endpoint_from, endpoint_to | Physical transition evidence |
| detection_method, quality_score | ROI color/manual and heuristic quality |
| valid, interval_valid, review_reason | Event and timing validity are distinct |
| evidence_path | Optional clip/image |
| coach_notes, driver_feedback, practice_change | Coach-owned, preserved during updates |

Keep internal monotonic/frame times in the database as well. Store seconds as
numeric cells; use explicit timestamp text or properly formatted date cells.
Provide Events and Summary sheets. Summaries should show valid count, median,
mean, best, and variability by color/session/driver; exclude first-tip and flagged
intervals. Label statistics as tip intervals, not individual robot trip times.

## Speech behavior

Queue short announcements in event-time order for the selected color.
Speech latency must not alter logged timing. A muted or failed speech engine must
not affect recording. Log announcement failures; on restart do not replay a long
backlog of old announcements. Keep a visible recent-event list for recovery.

## Validation and implementation sequence

1. Capture a representative clip including both endpoint directions, ordinary
   shots, partial movements, bounce, robot occlusion, and lighting variation.
2. Manually label completed tips and inspect ROI occupancy traces offline.
3. Implement replayable detection and the selected-color state machine before live I/O.
4. Add durable logging, speech, session controls, and then the Calc adapter.
5. Run a full practice session and review missed events and false positives.

Proposed initial acceptance targets, subject to footage and coach agreement:

- At least 50 manually labeled tips spanning both directions, testing each color in separate sessions; no
  duplicate events, no wrong-color events, and at least 98% detected in clear view.
- Endpoint timestamp error within 0.15 s for at least 95% of clear-view tips,
  assessed against the agreed visible completion proxy, not unobservable contact.
- No tips emitted for tested partial motions, ordinary impacts, or manual resets
  while paused; long occlusions explicitly flagged.
- Speech normally begins within 1 s of confirmation when its queue is empty.
- Calc closure does not lose committed events; reopening synchronizes each once.
- Camera disconnect and restart establish new baselines without invented cycles.
- Notes typed while events arrive remain intact after saves and Calc reconnection;
  no duplicate rows, cursor stealing, or annotation overwrites occur.

These are design targets, not measured performance. Use separate calibration and
evaluation clips. Record false positives, misses, wrong colors, timing error, and
visibility coverage; detection percentages alone can hide important weaknesses.

## Remaining inputs and next step

The sample video will determine ROI placement, color ranges, thresholds, transition
timeouts, and whether the endpoint proxy meets timing needs. Include several tips
in each direction, a few seconds stationary at each endpoint, normal shooting,
and typical robot/person occlusion from the intended fixed side view. Test one
selected color at a time; include the other color later if it will also be used.

Still to establish: camera model/resolution/frame rate; Windows, Python and
LibreOffice versions; desired timing tolerance; and optional driver/configuration
metadata. These do not block building the replayable detector and configuration UI.
Live camera and spreadsheet reliability require a final test on the Windows PC.

## Sources

- [Qt for Python graphics view](https://doc.qt.io/qtforpython-6/PySide6/QtWidgets/QGraphicsView.html)
- [Qt for Python deployment](https://doc.qt.io/qtforpython-6/deployment/index.html)
- [FIRST BIOBUZZ season page](https://www.firstinspires.org/programs/ftc/game-and-season)
- [FIRST competition manual](https://ftc-resources.firstinspires.org/ftc/game/manual),
  sections 9.6, 9.6.2, and 10.5.1; retrieved 2026-11-25. This URL may change versions.
- [LibreOffice UNO cell interface](https://api.libreoffice.org/docs/idl/ref/interfacecom_1_1sun_1_1star_1_1table_1_1XCell.html)
- [eSpeak NG project and platform documentation](https://github.com/espeak-ng/espeak-ng)
