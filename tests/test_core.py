import csv
from datetime import datetime, timezone
from pathlib import Path
import tempfile
import unittest
from hive_tracker.core import Profile, Detector, Tip, classify
from hive_tracker.storage import Store
from hive_tracker.calc_bridge import sync_sheet, summary_rows


class DetectionTests(unittest.TestCase):
    def setUp(self):
        self.p = Profile(dwell=.2, max_gap=.35, transition_timeout=1)
        self.d = Detector(self.p)

    def feed(self, state, times):
        return [self.d.update(state, t) for t in times]

    def test_stable_transition_one_event_and_backdated_time(self):
        self.assertTrue(all(tip is None for tip, _ in self.feed("left", [0, .1, .2, .3])))
        self.feed(None, [.4, .5])
        result = self.feed("right", [.6, .7, .8, .9, 1])
        tips = [tip for tip, _ in result if tip]
        self.assertEqual(len(tips), 1)
        self.assertAlmostEqual(tips[0].time, .6)
        self.assertAlmostEqual(tips[0].confirmed, .8)
        self.assertEqual((tips[0].origin, tips[0].destination), ("left", "right"))

    def test_partial_tip_and_bounce_do_not_count(self):
        self.feed("left", [0, .1, .2])
        self.feed("right", [.3, .4])
        self.feed(None, [.5])
        self.assertTrue(all(t is None for t, _ in self.feed("left", [.6, .7, .8])))

    def test_long_gap_reinitializes_without_tip(self):
        self.feed("left", [0, .1, .2])
        tip, reason = self.d.update("right", 1)
        self.assertIsNone(tip)
        self.assertIsNotNone(reason)
        self.assertTrue(all(t is None for t, _ in self.feed("right", [1.1, 1.2, 1.3])))

    def test_transition_timeout(self):
        self.feed("left", [0, .1, .2])
        output = self.feed(None, [.3, .5, .7, .9, 1.1, 1.4])
        self.assertTrue(any(reason for _, reason in output))
        self.assertIsNone(self.d.stable)
        self.assertTrue(all(t is None for t, _ in self.feed("right", [1.5, 1.6, 1.7])))

    def test_direct_transition_and_reverse(self):
        self.feed("left", [0, .1, .2])
        self.assertEqual(sum(t is not None for t, _ in self.feed("right", [.3, .4, .5])), 1)
        self.assertEqual(sum(t is not None for t, _ in self.feed("left", [.6, .7, .8])), 1)

    def test_ambiguous_resets_dwell(self):
        self.feed("left", [0, .1, .2])
        self.feed("right", [.3, .4])
        self.d.update(None, .45)
        self.assertTrue(all(t is None for t, _ in self.feed("right", [.5, .6])))
        self.assertIsNotNone(self.d.update("right", .7)[0])

    def test_opposite_endpoint_dwell_can_finish_after_transition_deadline(self):
        self.feed("left", [0, .1, .2])
        self.feed(None, [.3, .5, .7, .9, 1.1])
        # Right appears before the ambiguity limit, but dwell ends after it.
        results = self.feed("right", [1.2, 1.3, 1.4, 1.5])
        tips = [tip for tip, _ in results if tip]
        self.assertEqual(len(tips), 1)
        self.assertAlmostEqual(tips[0].time, 1.2)
        self.assertFalse(any(reason for _, reason in results))

    def test_intermittent_endpoint_evidence_keeps_transition_origin(self):
        self.feed("left", [0, .1, .2])
        results = []
        for timestamp, observation in [(.3, None), (.5, "right"), (.6, None),
                                       (.8, "right"), (.9, None), (1.1, "right"),
                                       (1.2, None), (1.4, "right"), (1.5, "right"), (1.6, "right")]:
            results.append(self.d.update(observation, timestamp))
        tips = [tip for tip, _ in results if tip]
        self.assertEqual(len(tips), 1)
        self.assertEqual((tips[0].origin, tips[0].destination), ("left", "right"))
        self.assertAlmostEqual(tips[0].time, 1.4)
        self.assertFalse(any(reason for _, reason in results))

    def test_endpoint_after_real_visibility_timeout_is_not_counted(self):
        self.feed("left", [0, .1, .2])
        self.feed(None, [.3, .5, .7, .9, 1.1, 1.25])
        tip, reason = self.d.update("right", 1.4)
        self.assertIsNone(tip)
        self.assertIsNotNone(reason)
        self.assertTrue(all(tip is None for tip, _ in self.feed("right", [1.5, 1.6, 1.7])))
        self.assertEqual(self.d.stable, "right")

    def test_classifier(self):
        self.assertEqual(classify(.5, .02, self.p), "left")
        self.assertEqual(classify(.02, .5, self.p), "right")
        for pair in ((.5, .5), (0, 0), (.2, 0), (0, .2)):
            self.assertIsNone(classify(*pair, self.p))

    def test_profile_validation_roundtrip(self):
        self.p.rois = {"left": [.1, .1, .2, .2], "right": [.6, .1, .2, .2]}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"profile.json"
            self.p.save(path)
            self.assertEqual(Profile.load(path), self.p)
        self.p.absent[0] = .9
        with self.assertRaises(ValueError):
            self.p.validate()


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name)/"events.db")
        self.sid = self.store.session("Practice", "Driver", "Robot", "red", "video", {})
        self.seg = self.store.segment(self.sid, 0, "Start")

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def add(self, t, segment=None, method="roi"):
        return self.store.add(self.sid, segment or self.seg, Tip(t, t+.2, "left", "right", .1),
                              0, datetime.now(timezone.utc), method)

    def test_first_interval_and_resume(self):
        first, second = self.add(2), self.add(7)
        self.assertIsNone(first["interval_s"])
        self.assertEqual(first["first_tip_s"], 2)
        self.assertEqual(second["interval_s"], 5)
        seg = self.store.segment(self.sid, 10, "Resume")
        event = self.add(12, seg)
        self.assertEqual(event["first_tip_s"], 2)
        self.assertIsNone(event["interval_s"])

    def test_invalidation_and_manual_insert_recompute(self):
        self.add(2)
        middle = self.add(5)
        self.add(10)
        self.store.invalidate(middle["event_id"], "Bounce")
        self.assertEqual(self.store.rows(self.sid)[2]["interval_s"], 8)
        self.add(6, method="manual")
        valid = [r for r in self.store.rows(self.sid) if r["valid"]]
        self.assertEqual([r["interval_s"] for r in valid], [None, 4, 4])
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM audit").fetchone()[0], 2)

    def test_export_and_summary(self):
        self.add(2); self.add(5); self.add(10)
        target = Path(self.tmp.name)/"out.csv"
        self.store.export(target)
        with target.open(encoding="utf-8-sig") as source:
            self.assertEqual(len(list(csv.DictReader(source))), 3)
        summary = summary_rows(self.store.rows())
        self.assertEqual(summary[1][5:8], (3, 2, 4))


class Range:
    def __init__(self, sheet, x0, y0, x1, y1):
        self.sheet, self.coords = sheet, (x0, y0, x1, y1)
    def getDataArray(self):
        a, b, c, d = self.coords
        return tuple(tuple(self.sheet.cells.get((x, y), "") for x in range(a, c+1)) for y in range(b, d+1))
    def setDataArray(self, values):
        a, b, c, d = self.coords
        for y, row in enumerate(values, b):
            for x, value in enumerate(row, a):
                self.sheet.cells[x, y] = value


class FakeSheet:
    def __init__(self):
        self.cells = {}
    def createCursor(self):
        return self
    def gotoEndOfUsedArea(self, flag):
        pass
    def getRangeAddress(self):
        return type("Address", (), {"EndRow": max([y for x, y in self.cells] or [0])})()
    def getCellRangeByPosition(self, *coords):
        return Range(self, *coords)


class CalcTests(StorageTests):
    def test_sync_preserves_notes_and_is_idempotent(self):
        from hive_tracker.storage import COLUMNS
        self.add(2); second = self.add(6)
        sheet = FakeSheet()
        self.assertTrue(sync_sheet(sheet, self.store.rows()))
        sheet.cells[len(COLUMNS), 1] = "Coach note"
        self.assertFalse(sync_sheet(sheet, self.store.rows()))
        self.store.invalidate(second["event_id"], "false tip")
        self.assertTrue(sync_sheet(sheet, self.store.rows()))
        self.assertEqual(sheet.cells[len(COLUMNS), 1], "Coach note")
        self.assertEqual(sheet.getRangeAddress().EndRow, 2)


if __name__ == "__main__":
    unittest.main()
