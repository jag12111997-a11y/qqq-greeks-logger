#!/usr/bin/env python3
"""Archive agent (Nov 29, 2026): keep a dated copy of the site files that get overwritten every day.

These files only ever hold "today", so nothing could be tested on them (mining pass, Nov 28-29):
breadth / VWAP / opening ranges, the full GEX frames, the bot's next-morning context, the volume
profile levels, the levels touch log, the latest option snapshot, VIX and Webull snapshots.

Each night it copies them to market-dash/archive/<YYYY-MM-DD>/, named for the trading date of the data
(Dec 2: the newest session in history/ or the live files' own session_date, not the clock: a run after
midnight PT used to name the next day and skip the real day's files, Nov 30 -> Dec 1).
A file is skipped when its own date stamp is older than that session (stale copies add nothing).
Prints each written path (one per line) so the workflow can publish them. Read-only for every
other file; never deletes anything.
"""
import datetime as dt
import json
import shutil
from pathlib import Path
from zoneinfo import ZoneInfo

MD = Path(__file__).resolve().parent
FILES = [
    "auction_live.json",     # VWAP, advance/decline z, opening ranges, volume pace (breadth - never tested)
    "gex_live.json",         # full 0DTE strike map at the last snapshot
    "gex_intraday.json",     # per-snapshot levels for the session
    "gex_frames.json",       # per-snapshot strike frames for the session
    "home_run_ctx.json",     # the bot's context for the next morning
    "vix_live.json",
    "webull_live.json",
    "options_latest.json",   # 0DTE contracts after the close
    "vprofile.json",         # volume profile levels / composite (overwritten weekly)
    "levels_log.json",       # level touch rows (overwritten weekly)
    "journal_fills.json",    # Nov 29 (journal agent): Webull fills with stops + cancels. Written by hand each logged day (whole file
                             # rewritten, days so far only ever added); a dated copy so a bad rewrite can't lose past days
]
DATE_KEYS = ("session_date", "generated_utc", "updated_utc", "updated", "generated", "as_of", "date")


def stamp_date(obj):
    """Best-effort: the date the file says it is for, as YYYY-MM-DD, or None if it doesn't say."""
    if not isinstance(obj, dict):
        return None
    for k in DATE_KEYS:
        v = obj.get(k)
        if isinstance(v, str) and len(v) >= 10 and v[4] == "-" and v[7] == "-":
            return v[:10]
    return None


def trade_day():
    """The last session date: the newest day in history/ or in the live files' own session_date (fallback: PT date)."""
    days = [p.stem for p in (MD / "history").glob("20??-??-??.json")]
    for name in ("auction_live.json", "gex_intraday.json", "gex_frames.json"):
        try:
            d = json.loads((MD / name).read_text()).get("session_date")
        except (OSError, ValueError, AttributeError):
            continue
        if isinstance(d, str) and len(d) >= 10 and d[4] == "-" and d[7] == "-":
            days.append(d[:10])
    return max(days) if days else dt.datetime.now(ZoneInfo("America/Los_Angeles")).date().isoformat()


def main():
    today = trade_day()                   # the trading date of the data, not the clock
    next_day = (dt.date.fromisoformat(today) + dt.timedelta(days=1)).isoformat()   # UTC stamps of an evening run
    out = MD / "archive" / today
    for name in FILES:
        src = MD / name
        if not src.exists():
            continue
        try:
            obj = json.loads(src.read_text())
        except (OSError, ValueError):
            continue
        d = stamp_date(obj)
        if d is not None and d not in (today, next_day):
            continue                      # stale: the file is not from this session
        if d is None:                     # no date stamp (e.g. journal_fills.json): skip if unchanged since the last copy
            prev = sorted(p for p in (MD / "archive").glob("20??-??-??/" + name) if p.parent.name < today)
            if prev and prev[-1].read_bytes() == src.read_bytes():
                continue
        out.mkdir(parents=True, exist_ok=True)
        dst = out / name
        shutil.copyfile(src, dst)
        print(dst.relative_to(MD.parent))


if __name__ == "__main__":
    main()
