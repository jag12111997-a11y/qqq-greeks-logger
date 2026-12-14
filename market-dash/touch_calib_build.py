#!/usr/bin/env python3
"""Touch-odds calibration (Dec 14, 2026, outlook stage 2). Stdlib only, no network, no keys.

The site prints "touch odds" on levels: P(touch) = 2 * N(-|ln(K / spot)| / sigma), sigma = VIX / 100 / sqrt(252)
(dashboard.html secTouchFlow and the chart). Checks showed these run 1.5-3x too high in the middle. This builds the table
that maps a shown % to how often price really touched, from every saved session:

  levels  what the Options tab shows from the nightly entry: the all-expiry call wall and put wall (side walls, the page's
          _sideWalls rule), the OI magnet, and the gamma flip when it is a real zero crossing.
  entry   the latest history.js entry fetched before that session's 6:30 PT open (no later data).
  anchors "close": spot = that entry's QQQ price (what the tab shows the night before / pre-open), full-day sigma.
          "open":  spot = the 6:30 open, full-day sigma (what the chart shows at the open; it shrinks sigma with time left).
  touched the session's 1-min high reached a level above spot, or its low reached a level below.

Buckets of the shown %: 0-10, 10-25, 25-40, 40-60, 60-80, 80-100. Periods: early = Jul-Nov 12, recent = Nov 13-now, all.
A bucket with fewer than MIN_N level-days is marked too_few (the page shows "too few"). "actual" is the raw bucket %;
"used" (what the page shows) pools neighbouring buckets that run backwards, so a higher model % never maps to a lower one.
Writes market-dash/touch_calib.json and prints its path for publish_history.
"""
import datetime as dt
import glob
import json
import math
import os
import sys
from zoneinfo import ZoneInfo

MD = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(MD)
sys.path.insert(0, MD)
import outlook_build as ob  # noqa: E402

PT = ZoneInfo("America/Los_Angeles")
OUT = os.path.join(MD, "touch_calib.json")
SPLIT = "2026-11-13"
MIN_N = 10
HALF_DAYS = {"2026-11-27", "2026-12-24", "2027-11-26"}   # same list as outlook_grade.py
BUCKETS = [(0, 10), (10, 25), (25, 40), (40, 60), (60, 80), (80, 101)]


def N(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def touch_p(K, spot, sig):
    return min(1.0, 2 * N(-abs(math.log(K / spot)) / sig))


def main():
    now_utc = dt.datetime.now(dt.timezone.utc)
    rows = [e for e in ob.load_history_js() if ob.fetched_utc(e) and not e.get("partial")]
    obs = []        # (day, period, anchor, kind, model_p, touched)
    days_used = set()
    for p in sorted(glob.glob(os.path.join(MD, "history", "20??-??-??.json"))):
        day = os.path.basename(p)[:10]
        try:
            with open(p) as f:
                c = json.load(f).get("candles") or []
        except (OSError, ValueError):
            continue
        if len(c) < 200:
            continue
        last = dt.datetime.fromtimestamp(int(c[-1]["time"]), PT)
        if (last.hour, last.minute) < (12, 59) or day in HALF_DAYS:
            continue        # session still running, partial file, or a half day (shorter session: not comparable)
        cut = dt.datetime.combine(dt.date.fromisoformat(day), dt.time(6, 30), PT).astimezone(dt.timezone.utc)
        prior = [e for e in rows if ob.fetched_utc(e) < cut and (e.get("entry_date") or "") < day]
        if not prior:
            continue
        e = prior[-1]
        g = e.get("gex") or {}
        w = {r.get("symbol"): r for r in (e.get("watchlist") or [])}
        vix = ob.num((w.get("VIX") or {}).get("last"))
        if vix is None:
            vix = ob.num(((e.get("markets") or {}).get("VIX") or {}).get("last"))
        qq = ob.num((w.get("QQQ") or {}).get("last"))
        if not vix or not qq or not g.get("levels"):
            continue
        sig = vix / 100.0 / math.sqrt(252)
        cw, pw = ob.side_walls(g)
        L = g.get("levels") or {}
        lv = [("call_wall", cw), ("put_wall", pw), ("oi_magnet", ob.num(L.get("highest_oi_strike")))]
        if g.get("gamma_flip_method") == "zero crossing":
            lv.append(("flip", ob.num(g.get("gamma_flip"))))
        hi = max(float(b["high"]) for b in c)
        lo = min(float(b["low"]) for b in c)
        op = float(c[0]["open"])
        period = "early" if day < SPLIT else "recent"
        days_used.add(day)
        for anchor, spot in (("close", qq), ("open", op)):
            for kind, K in lv:
                if K is None or K <= 0:
                    continue
                pm = touch_p(K, spot, sig)
                hit = hi >= K if K >= spot else lo <= K
                obs.append((day, period, anchor, kind, pm, hit))

    def table(sel):
        out = []
        for a, b in BUCKETS:
            x = [o for o in sel if a <= o[4] * 100 < b]
            n = len(x)
            row = {"from": a, "to": min(b, 100), "n": n, "days": len({o[0] for o in x}),
                   "model_avg": round(100 * sum(o[4] for o in x) / n, 1) if n else None,
                   "touched": sum(o[5] for o in x),
                   "actual": round(100 * sum(o[5] for o in x) / n, 1) if n else None,
                   "too_few": n < MIN_N}
            out.append(row)
        # "used": the % the page shows. Raw buckets can run backwards (Dec 14: model 40-60% -> 52% real, 60-80% -> 48%) on
        # 20-30 level-days each, so neighbours that run backwards are pooled (pool-adjacent-violators) to keep "more model
        # odds" from ever showing "less real odds". The raw % stays in "actual".
        blocks = []
        for i, r in enumerate(out):
            if not r["n"]:
                continue
            blocks.append([r["touched"], r["n"], [i]])
            while len(blocks) > 1 and blocks[-2][0] * blocks[-1][1] > blocks[-1][0] * blocks[-2][1]:
                t, n, ix = blocks.pop()
                blocks[-1][0] += t
                blocks[-1][1] += n
                blocks[-1][2] += ix
        for t, n, ix in blocks:
            for i in ix:
                out[i]["used"] = round(100.0 * t / n, 1)
                out[i]["used_n"] = n
                out[i]["pooled"] = len(ix) > 1
        return out

    anchors = {}
    for anchor in ("close", "open"):
        sel = [o for o in obs if o[2] == anchor]
        per = {}
        for name, sub in (("all", sel), ("early", [o for o in sel if o[1] == "early"]), ("recent", [o for o in sel if o[1] == "recent"])):
            dd = sorted({o[0] for o in sub})
            per[name] = {"days": len(dd), "from": dd[0] if dd else None, "to": dd[-1] if dd else None,
                         "levels": len(sub), "buckets": table(sub)}
        by_kind = {}
        for kind in ("call_wall", "put_wall", "oi_magnet", "flip"):
            x = [o for o in sel if o[3] == kind]
            if x:
                by_kind[kind] = {"n": len(x), "model_avg": round(100 * sum(o[4] for o in x) / len(x), 1),
                                 "actual": round(100 * sum(o[5] for o in x) / len(x), 1)}
        per["by_kind"] = by_kind
        anchors[anchor] = per
    doc = {
        "version": 1,
        "updated": now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "days": len(days_used),
        "min_n": MIN_N,
        "split": SPLIT,
        "formula": "model = 2 * N(-|ln(K / spot)| / sigma), sigma = VIX / 100 / sqrt(252) (full day)",
        "levels": "all-expiry (big map) call wall, put wall, OI magnet, and the flip when it is a real zero crossing, from the "
                  "latest nightly entry fetched before the open",
        "touched": "the session's 1-min high (level above spot) or low (level below spot) reached the level, 6:30-1:00 PT",
        "anchors": {"close": "spot = the entry's QQQ price (as the Options tab shows it the night before / pre-open)",
                    "open": "spot = the 6:30 open (as the chart shows it at the open)"},
        "use": "show the 'all' bucket's used % (actual, with neighbours that run backwards pooled) for the shown model %; a bucket "
               "with fewer than min_n level-days of its own shows 'too few'",
        "tables": anchors,
    }
    with open(OUT, "w") as f:
        json.dump(doc, f, indent=1)
        f.write("\n")
    print(os.path.relpath(OUT, REPO))


if __name__ == "__main__":
    main()
