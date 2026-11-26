"""Durable event ledger. Each thread/process owns its SQLite connection."""
import csv
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

COLUMNS = ["event_id", "session_id", "segment_id", "session_name", "driver", "robot_config",
           "color", "color_tip_number", "timestamp_local", "timestamp_utc", "source_time_s",
           "session_elapsed_s", "interval_s", "first_tip_s", "motion_duration_s", "endpoint_from",
           "endpoint_to", "confirmed_time_s", "detection_method", "valid", "interval_valid", "review_reason"]
ANNOTATIONS = ["coach_notes", "driver_feedback", "practice_change"]


class Store:
    def __init__(self, path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path), timeout=5)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript('''
        CREATE TABLE IF NOT EXISTS sessions(id TEXT PRIMARY KEY, name TEXT, driver TEXT,
            robot_config TEXT, color TEXT, source TEXT, started TEXT, profile TEXT);
        CREATE TABLE IF NOT EXISTS segments(id TEXT PRIMARY KEY, session_id TEXT, start REAL, reason TEXT);
        CREATE TABLE IF NOT EXISTS events(event_id TEXT PRIMARY KEY, session_id TEXT, segment_id TEXT,
            session_name TEXT, driver TEXT, robot_config TEXT, color TEXT, color_tip_number INTEGER,
            timestamp_local TEXT, timestamp_utc TEXT, source_time_s REAL, session_elapsed_s REAL,
            interval_s REAL, first_tip_s REAL, motion_duration_s REAL, endpoint_from TEXT, endpoint_to TEXT,
            confirmed_time_s REAL, detection_method TEXT, valid INTEGER, interval_valid INTEGER,
            review_reason TEXT);
        CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY, event_id TEXT, at TEXT, action TEXT, reason TEXT);
        ''')
        self.db.commit()

    def session(self, name, driver, robot, color, source, profile):
        sid = str(uuid4())
        with self.db:
            self.db.execute("INSERT INTO sessions VALUES(?,?,?,?,?,?,?,?)", (sid, name, driver, robot, color,
                            str(source), datetime.now(timezone.utc).isoformat(), json.dumps(profile)))
        return sid

    def segment(self, session, start, reason):
        seg = str(uuid4())
        with self.db:
            self.db.execute("INSERT INTO segments VALUES(?,?,?,?)", (seg, session, start, reason))
        return seg

    def add(self, session, segment, tip, session_start, utc, method="roi", reason=""):
        meta = self.db.execute("SELECT * FROM sessions WHERE id=?", (session,)).fetchone()
        event = dict(zip(COLUMNS, [None]*len(COLUMNS)))
        event.update(event_id=str(uuid4()), session_id=session, segment_id=segment,
                     session_name=meta["name"], driver=meta["driver"], robot_config=meta["robot_config"],
                     color=meta["color"], timestamp_local=utc.astimezone().isoformat(timespec="milliseconds"),
                     timestamp_utc=utc.isoformat(timespec="milliseconds"), source_time_s=tip.time,
                     session_elapsed_s=tip.time-session_start, motion_duration_s=tip.motion_duration,
                     endpoint_from=tip.origin, endpoint_to=tip.destination, confirmed_time_s=tip.confirmed,
                     detection_method=method, valid=1, interval_valid=0, review_reason=reason)
        with self.db:
            self.db.execute(f"INSERT INTO events ({','.join(COLUMNS)}) VALUES ({','.join('?' for _ in COLUMNS)})",
                            [event[c] for c in COLUMNS])
            self._recompute(session)
            if method == "manual":
                self._audit(event["event_id"], "insert", reason)
        return dict(self.db.execute("SELECT * FROM events WHERE event_id=?", (event["event_id"],)).fetchone())

    def _audit(self, eid, action, reason):
        self.db.execute("INSERT INTO audit(event_id,at,action,reason) VALUES(?,?,?,?)",
                        (eid, datetime.now(timezone.utc).isoformat(), action, reason))

    def invalidate(self, eid, reason):
        row = self.db.execute("SELECT * FROM events WHERE event_id=?", (eid,)).fetchone()
        if row is None:
            raise ValueError("Event not found")
        with self.db:
            self.db.execute("UPDATE events SET valid=0, review_reason=? WHERE event_id=?", (reason, eid))
            self._audit(eid, "invalidate", reason)
            self._recompute(row["session_id"])

    def _recompute(self, sid):
        previous = {}
        count = 0
        starts = dict(self.db.execute("SELECT id,start FROM segments WHERE session_id=?", (sid,)))
        rows = self.db.execute("SELECT * FROM events WHERE session_id=? ORDER BY source_time_s, rowid", (sid,)).fetchall()
        for r in rows:
            interval = first = None
            if r["valid"]:
                count += 1
                prev = previous.get(r["segment_id"])
                if prev is None:
                    first = r["source_time_s"] - starts[r["segment_id"]]
                else:
                    interval = r["source_time_s"] - prev
                previous[r["segment_id"]] = r["source_time_s"]
            self.db.execute("UPDATE events SET color_tip_number=?,interval_s=?,first_tip_s=?,interval_valid=? WHERE event_id=?",
                            (count if r["valid"] else None, interval, first, int(interval is not None and interval > 0), r["event_id"]))

    def rows(self, session=None):
        if session:
            return [dict(r) for r in self.db.execute("SELECT * FROM events WHERE session_id=? ORDER BY source_time_s,rowid", (session,))]
        return [dict(r) for r in self.db.execute("SELECT * FROM events ORDER BY rowid")]

    def export(self, path):
        with open(path, "w", newline="", encoding="utf-8-sig") as out:
            writer = csv.DictWriter(out, COLUMNS)
            writer.writeheader()
            for row in self.rows():
                # Prevent free-text metadata becoming formulas on CSV import.
                writer.writerow({k: ("'"+v if isinstance(v, str) and v.startswith(("=", "+", "-", "@")) else v)
                                 for k, v in row.items()})

    def close(self):
        self.db.close()
