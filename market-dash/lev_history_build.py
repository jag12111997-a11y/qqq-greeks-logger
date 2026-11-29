#!/usr/bin/env python3
"""3x leverage history (Nov 29, 2026; queue C9). Appends new days to market-dash/lev_history.json.

lev_history.json feeds the dashboard's 3x leverage gauge (5 years of daily scores; built once on Nov 15 from
Webull daily bars + Cboe VIX, last row Nov 13; the script that built it is not in the repo). Its format:
  {"note": "...", "days": [{"d": "YYYY-MM-DD", "z": 0.796}, ...]}   z rounded to 3 decimals, oldest first
  z = (TQQQ% - SQQQ%) / 6 / (VIX / sqrt(252)), close to close
This rebuilds new rows from data already in the repo: history.js, the watchlist rows TQQQ / SQQQ (pct_change)
and VIX (last) - exactly what the gauge itself uses for days after the file ends (on Nov 2-13 this reproduces
the stored rows to +-0.001).

Rules: existing rows are never changed; only days after the last stored day are added; a day is added only once
it is over (date before today, Pacific), from a row fetched after 1 PM PT that day, on a trading day, and not a
copy of the previous row (holiday / stale fetches repeat yesterday's numbers). Prints the file path if it wrote.
"""
import json
import math
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

MD = Path(__file__).resolve().parent
OUT = MD / "lev_history.json"
HIST = MD / "history.js"
PREFIX = "window.MARKET_DASH_HISTORY.push("
HOLIDAYS = {
    "2026-01-01", "2026-01-19", "2026-02-16", "2026-04-03", "2026-05-25", "2026-06-19", "2026-07-03",
    "2026-09-07", "2026-11-26", "2026-12-25",
    "2027-01-01", "2027-01-18", "2027-02-15", "2027-03-26", "2027-05-31", "2027-06-18", "2027-07-05",
    "2027-09-06", "2027-11-25", "2027-12-24",
}


def closed(day):
    try:
        d = datetime.strptime(day, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return True
    return d.weekday() >= 5 or day in HOLIDAYS


def entries():
    for line in HIST.read_text().splitlines():
        line = line.strip()
        if not (line.startswith(PREFIX) and line.endswith(");")):
            continue
        try:
            yield json.loads(line[len(PREFIX):-2])
        except ValueError:
            continue


def fetched_after_close(e):
    """True when the row was fetched after 1 PM PT on its own entry_date (so pct_change is that day's)."""
    try:
        t = datetime.strptime(e["fetched_utc"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=ZoneInfo("UTC"))
        pt = t.astimezone(ZoneInfo("America/Los_Angeles"))
    except (KeyError, TypeError, ValueError):
        return False
    return pt.strftime("%Y-%m-%d") == e.get("entry_date") and pt.hour >= 13


def score(e):
    w = {r.get("symbol"): r for r in (e.get("watchlist") or []) if isinstance(r, dict)}
    try:
        a = float(w["TQQQ"]["pct_change"])
        b = float(w["SQQQ"]["pct_change"])
        v = float(w["VIX"]["last"])
    except (KeyError, TypeError, ValueError):
        return None, None
    if not (math.isfinite(a) and math.isfinite(b) and math.isfinite(v)) or v <= 0:
        return None, None
    return (a - b) / 6 / (v / math.sqrt(252)), (a, b, v)


def main():
    doc = json.loads(OUT.read_text())
    days = doc.get("days") or []
    last = days[-1]["d"] if days else ""
    today = datetime.now(ZoneInfo("America/Los_Angeles")).strftime("%Y-%m-%d")
    # latest row per day (history.js already keeps one per day; be safe)
    by_day = {}
    for e in entries():
        d = e.get("entry_date")
        if d:
            by_day[d] = e
    added, prev_inputs = [], None
    for d in sorted(by_day):
        z, inputs = score(by_day[d])
        if d <= last or d >= today or closed(d) or z is None or not fetched_after_close(by_day[d]):
            prev_inputs = inputs or prev_inputs
            continue
        if inputs == prev_inputs:
            continue                                  # same numbers as the previous day: a stale copy
        prev_inputs = inputs
        days.append({"d": d, "z": round(z, 3)})
        added.append(d)
    if not added:
        return
    doc["days"] = days
    doc["appended_note"] = ("Rows after 2026-11-13 are appended nightly by lev_history_build.py from history.js "
                            "(watchlist TQQQ / SQQQ pct_change and VIX last, the gauge's own formula).")
    tmp = OUT.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(doc, separators=(",", ":")))
    tmp.replace(OUT)
    print(OUT.relative_to(MD.parent).as_posix())
    print("lev_history: added " + ", ".join(added), file=sys.stderr)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:                            # never fail the workflow
        print(f"lev_history_build failed: {e}", file=sys.stderr)
