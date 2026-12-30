#!/usr/bin/env python3
"""Nightly pin log (Dec 30): every $2 box on every saved day, so the LIVE > TRADE pin clock can keep being checked.

Box = the pin clock (study /tmp/pin2, /tmp/pin4 core.py): pin age at a bar = how many 1-min closes in a row, ending at that bar,
fit inside a $2 band (max close - min close <= $2.00). The band slides: walking back from the bar, the count stops at the first
close that would push the range past $2 (or at a missing minute). A box is a run of bars with age 45+. It ends with a break
(the next bar's age drops under 45) or runs to the close. Break side = that bar's close vs the middle of the live band at the
box's last bar. run_30min_after = how far QQQ went past the broken edge (1-min highs / lows) in the 30 bars after the break bar.
Staircase pair = a box that broke, then the next box that day: step = live band middle at its end minus the old one's
(the study: the next box sat on the break side 88% of the time and broke the same way again 54-58%).
Full-market 1-min bars from market-dash/history/<day>.json, times PT. Rebuilds from history every run; writes pin_log.json only
when it changed and prints its path.
"""
import datetime as dt
import glob
import json
import os
from zoneinfo import ZoneInfo

MD = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(MD, "pin_log.json")
NY = ZoneInfo("America/New_York")
W, N = 2.0, 45


def hm(i):
    m = 390 + int(i)
    return "%d:%02d" % divmod(m, 60)


def load(p):
    d = os.path.basename(p)[:10]
    try:
        d0 = json.load(open(p))
        C = (d0.get("candles") if isinstance(d0, dict) else None) or []
    except (ValueError, OSError):
        return {}
    op = dt.datetime.fromisoformat(d + "T09:30").replace(tzinfo=NY).timestamp()
    B = {}
    for c in C:
        if not isinstance(c, dict) or "time" not in c:
            continue
        i = int((c["time"] - op) // 60)
        if 0 <= i < 390 and c.get("close") is not None:
            B[i] = c
    return B


def ages(B):
    """age[t] = (n, hi, lo): consecutive closes ending at t (incl.) inside a $W band. Same as /tmp/pin4/core.py ages()."""
    out = {}
    for t in sorted(B):
        hi, lo, n = -1e9, 1e9, 0
        for i in range(t, -1, -1):
            c = B.get(i)
            if not c:
                break
            x = c["close"]
            h, l = max(hi, x), min(lo, x)
            if h - l > W:
                break
            hi, lo, n = h, l, n + 1
        out[t] = (n, hi, lo)
    return out


def day_log(B):
    a = ages(B)
    raw, cur = [], None
    for t in sorted(a):
        n = a[t][0]
        if n >= N:
            if cur is None:
                cur = {"conf": t, "start": t - n + 1, "end": t}
            cur["end"] = t
        elif cur:
            cur["brk"] = t
            raw.append(cur)
            cur = None
    if cur:
        cur["brk"] = None
        raw.append(cur)
    boxes, stair = [], []
    for b in raw:
        cs = [B[i]["close"] for i in range(b["start"], b["end"] + 1) if i in B]
        n, hi, lo = a[b["end"]]
        b["lmid"] = (hi + lo) / 2
        broke, run = "none", None
        if b["brk"] is not None:
            broke = "up" if B[b["brk"]]["close"] > b["lmid"] else "down"
            H = [B[i] for i in range(b["brk"] + 1, b["brk"] + 31) if i in B]
            if H:
                run = round(max(h["high"] for h in H) - hi if broke == "up" else lo - min(h["low"] for h in H), 2)
        b["broke"] = broke
        boxes.append({"start": hm(b["start"]), "conf": hm(b["conf"]), "end": hm(b["end"]), "top": round(max(cs), 2), "bottom": round(min(cs), 2),
                      "age_at_end": n, "broke": broke, "run_30min_after": run})
    for j in range(len(raw) - 1):
        p, q = raw[j], raw[j + 1]
        if p["broke"] == "none":
            continue
        step = q["lmid"] - p["lmid"]
        stair.append({"from_box": j, "to_box": j + 1, "broke": p["broke"], "step": round(step, 2), "gap_min": q["conf"] - p["end"],
                      "next_on_break_side": (step > 0) == (p["broke"] == "up"), "next_broke": q["broke"],
                      "same_way_again": None if q["broke"] == "none" else q["broke"] == p["broke"]})
    return {"boxes": boxes, "staircase": stair}


def main():
    days = {}
    for p in sorted(glob.glob(os.path.join(MD, "history", "20??-??-??.json"))):
        B = load(p)
        if B:
            days[os.path.basename(p)[:10]] = day_log(B)
    pairs = [s for d in days.values() for s in d["staircase"]]
    nb = sum(len(d["boxes"]) for d in days.values())
    out = {
        "built": max(days) if days else None,
        "rule": "Pin clock: 1-min closes inside a $2.00 band that slides with price. Box = age 45+ min. Times PT. start = first close in the box, "
                "conf = the bar its age hit 45, end = its last bar. top / bottom = highest / lowest close start..end. broke = the next bar's close vs the "
                "live band middle. run_30min_after = $ past the broken edge in the next 30 bars.",
        "summary": {"days": len(days), "boxes": nb, "broke_up": sum(b["broke"] == "up" for d in days.values() for b in d["boxes"]),
                    "broke_down": sum(b["broke"] == "down" for d in days.values() for b in d["boxes"]),
                    "staircase_pairs": len(pairs), "next_on_break_side": sum(s["next_on_break_side"] for s in pairs),
                    "same_way_again": sum(1 for s in pairs if s["same_way_again"]), "next_broke": sum(1 for s in pairs if s["same_way_again"] is not None)},
        "days": days,
    }
    if not days:
        return
    old = None
    try:
        old = open(OUT).read()
    except OSError:
        pass
    new = json.dumps(out, separators=(",", ":"))
    if new != old:
        open(OUT, "w").write(new)
        print("market-dash/pin_log.json")


if __name__ == "__main__":
    main()
