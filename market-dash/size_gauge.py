#!/usr/bin/env python3
"""Size agent (Nov 29, 2026): how BIG the move should be — never which way.

The Nov 28-29 mining pass + independent checker found nothing on the site that calls direction,
but two size facts held in both periods:
  1. Big yesterday -> big today (6:30-9:00 PT range vs the median of the prior 20 mornings).
  2. The next 30 minutes' range is about 3.7x the average 1-minute bar range so far today.
This recomputes both from every saved morning (market-dash/history/<day>.json, 1-min candles from 6:30 PT),
using only past days at each step, and writes market-dash/size_gauge.json for the header chip.
Prints the written path for publish_history.
"""
import glob
import json
import os
import statistics as st

MD = os.path.dirname(os.path.abspath(__file__))
MORNING = 150          # 6:30-9:00 PT


def load():
    days = []
    for p in sorted(glob.glob(os.path.join(MD, "history", "20??-??-??.json"))):
        try:
            C = json.load(open(p))["candles"]
        except Exception:
            continue
        if len(C) < MORNING:
            continue
        days.append((os.path.basename(p)[:10], C))
    return days


def morning_range(C):
    return max(float(x["high"]) for x in C[:MORNING]) - min(float(x["low"]) for x in C[:MORNING])


def main():
    days = load()
    R = [(d, morning_range(C)) for d, C in days]
    # 1) big yesterday -> big today, walk-forward (each day judged against ITS prior 20 mornings)
    big = []                                      # (date, range, median20, is_big)
    for i in range(20, len(R)):
        med = st.median(r for _, r in R[i - 20:i])
        big.append((R[i][0], R[i][1], med, R[i][1] > med))
    after_big = [big[i][3] for i in range(1, len(big)) if big[i - 1][3]]
    after_small = [big[i][3] for i in range(1, len(big)) if not big[i - 1][3]]
    last = big[-1] if big else None
    next_med = st.median(r for _, r in R[-20:]) if len(R) >= 20 else None

    # 2) next-30-min range vs average 1-min bar range so far (decisions every 5 min, 6:45-8:30 PT)
    ratios = []
    for _, C in days:
        hl = [float(x["high"]) - float(x["low"]) for x in C[:MORNING + 30]]
        for m in range(15, 121, 5):               # m = minutes after 6:30, last completed bar = m-1
            pace = sum(hl[:m]) / m
            nxt = C[m:m + 30]
            if pace <= 0 or len(nxt) < 30:
                continue
            ratios.append((max(float(x["high"]) for x in nxt) - min(float(x["low"]) for x in nxt)) / pace)
    ratios.sort()
    q = lambda f: round(ratios[int(f * (len(ratios) - 1))], 2) if ratios else None

    out = {
        "updated": last[0] if last else None,
        "note": "Size only, never direction. Recomputed nightly from saved mornings (6:30-9:00 PT). Nov 29 checks: "
                "both held in Sep-Oct and Nov; day-to-day it is weak.",
        "morning": {
            "last_day": last[0] if last else None,
            "last_range": round(last[1], 2) if last else None,
            "last_median20": round(last[2], 2) if last else None,
            "last_was_big": bool(last[3]) if last else None,
            "next_median20": round(next_med, 2) if next_med else None,
            "big_after_big": [sum(after_big), len(after_big)],
            "big_after_small": [sum(after_small), len(after_small)],
        },
        "next30": {"mult_median": q(0.5), "mult_low": q(0.25), "mult_high": q(0.75), "decisions": len(ratios)},
    }
    path = os.path.join(MD, "size_gauge.json")
    with open(path, "w") as f:
        json.dump(out, f, indent=1)
    print(os.path.relpath(path, os.path.dirname(MD)))


if __name__ == "__main__":
    main()
