"""Run with LibreOffice's UNO-enabled Python, independent of vision dependencies.

Polls committed SQLite events and updates only measurement columns. Never selects
cells or rewrites coach annotation columns. Launching uses a dedicated LO profile.
"""
import argparse
import json
from pathlib import Path
import sqlite3
import statistics
import subprocess
import sys
import time

# Support both direct script execution and module import without installing package
# into LibreOffice's private Python runtime.
if __package__:
    from .storage import COLUMNS, ANNOTATIONS
else:
    from storage import COLUMNS, ANNOTATIONS


def report(message):
    print(json.dumps({"status": message}), flush=True)


def sync_sheet(sheet, events):
    """Idempotent sync; ID in column A is committed together with measurements."""
    cursor = sheet.createCursor()
    cursor.gotoEndOfUsedArea(False)
    last = cursor.getRangeAddress().EndRow
    headers = tuple(sheet.getCellRangeByPosition(0, 0, len(COLUMNS)+len(ANNOTATIONS)-1, 0).getDataArray()[0])
    expected = tuple(COLUMNS + ANNOTATIONS)
    if any(headers) and headers != expected:
        raise RuntimeError("Events header changed; restore original columns before syncing")
    if not any(headers):
        if last > 0:
            raise RuntimeError("Events sheet is not empty and has no recognized header")
        sheet.getCellRangeByPosition(0, 0, len(expected)-1, 0).setDataArray((expected,))
    index = {}
    if last:
        for rownum, row in enumerate(sheet.getCellRangeByPosition(0, 1, 0, last).getDataArray(), 1):
            if row[0]:
                if row[0] in index:
                    raise RuntimeError("Duplicate event IDs in Calc; remove duplicate rows before syncing")
                index[row[0]] = rownum
    changed = False
    for event in events:
        rownum = index.get(event["event_id"])
        if rownum is None:
            last += 1
            rownum = last
            index[event["event_id"]] = rownum
        values = tuple("" if event[c] is None else event[c] for c in COLUMNS)
        target = sheet.getCellRangeByPosition(0, rownum, len(COLUMNS)-1, rownum)
        if tuple(target.getDataArray()[0]) != values:
            target.setDataArray((values,))
            changed = True
    return changed


def summary_rows(events):
    groups = {}
    for event in events:
        key = (event["session_id"], event["session_name"], event["driver"], event["robot_config"], event["color"])
        group = groups.setdefault(key, {"tips": 0, "values": []})
        if event["valid"]:
            group["tips"] += 1
        if event["valid"] and event["interval_valid"]:
            group["values"].append(event["interval_s"])
    rows = [("session_id", "session_name", "driver", "robot_config", "color", "valid_tips", "interval_count",
             "mean_s", "median_s", "best_s", "stddev_s")]
    for key, group in groups.items():
        values = group["values"]
        stats = (statistics.mean(values), statistics.median(values), min(values), statistics.pstdev(values)) if values else ("",)*4
        rows.append(key + (group["tips"], len(values)) + stats)
    return tuple(rows)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", required=True)
    parser.add_argument("--workbook", required=True)
    parser.add_argument("--soffice", required=True)
    parser.add_argument("--port", type=int, default=2002)
    parser.add_argument("--once", action="store_true", help="Sync once, then exit (integration tests)")
    parser.add_argument("--headless", action="store_true")
    parser.add_argument("--stop-file")
    args = parser.parse_args()
    import uno
    from com.sun.star.beans import PropertyValue

    def prop(name, value):
        p = PropertyValue()
        p.Name, p.Value = name, value
        return p

    book = Path(args.workbook).resolve()
    book.parent.mkdir(parents=True, exist_ok=True)
    profile = book.parent / ".libreoffice-tracker"
    cmd = [args.soffice, "-env:UserInstallation=" + profile.as_uri(),
           f"--accept=socket,host=127.0.0.1,port={args.port};urp;StarOffice.ServiceManager",
           "--norestore", "--nodefault", "--nofirststartwizard"]
    if args.headless:
        cmd.append("--headless")
    subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    local = uno.getComponentContext()
    resolver = local.ServiceManager.createInstanceWithContext("com.sun.star.bridge.UnoUrlResolver", local)
    db = sqlite3.connect(Path(args.db).resolve().as_uri()+"?mode=ro", uri=True, timeout=5)
    db.row_factory = sqlite3.Row
    document = None
    last_save = 0
    last_report = None
    failures = 0
    while True:
        if args.stop_file and Path(args.stop_file).exists():
            if document is not None:
                try:
                    document.store()
                except Exception as exc:
                    report(f"Final Calc save failed; save the workbook manually: {exc}")
            break
        try:
            if document is None:
                context = resolver.resolve(f"uno:socket,host=127.0.0.1,port={args.port};urp;StarOffice.ComponentContext")
                desktop = context.ServiceManager.createInstanceWithContext("com.sun.star.frame.Desktop", context)
                url = book.as_uri()
                enumeration = desktop.getComponents().createEnumeration()
                while enumeration.hasMoreElements():
                    candidate = enumeration.nextElement()
                    if hasattr(candidate, "getURL") and candidate.getURL() == url:
                        document = candidate
                        break
                if document is None:
                    document = desktop.loadComponentFromURL(url if book.exists() else "private:factory/scalc", "_blank", 0, ())
                if document is None or not document.supportsService("com.sun.star.sheet.SpreadsheetDocument"):
                    raise RuntimeError("Target is not a Calc workbook")
                if not book.exists():
                    document.storeAsURL(url, (prop("FilterName", "calc8"), prop("Overwrite", False)))
            sheets = document.getSheets()
            for name in ("Events", "Summary"):
                if not sheets.hasByName(name):
                    sheets.insertNewByName(name, sheets.getCount())
            events = [dict(r) for r in db.execute("SELECT * FROM events ORDER BY rowid")]
            changed = sync_sheet(sheets.getByName("Events"), events)
            summary = summary_rows(events)
            target = sheets.getByName("Summary").getCellRangeByPosition(0, 0, len(summary[0])-1, len(summary)-1)
            if target.getDataArray() != summary:
                target.setDataArray(summary)
                changed = True
            # Also persist human edits even when there are no new events.
            if changed or time.monotonic()-last_save > 5:
                document.store()
                last_save = time.monotonic()
            message = f"Calc synchronized: {len(events)} events"
            if message != last_report:
                report(message)
                last_report = message
            failures = 0
            if args.once:
                break
        except Exception as exc:
            message = f"Calc pending/retrying: {exc}"
            if message != last_report:
                report(message)
                last_report = message
            document = None
            failures += 1
            if args.once and failures > 20:
                raise
        time.sleep(.5)
    db.close()


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        report(f"Calc bridge failed: {exc}")
        sys.exit(1)
