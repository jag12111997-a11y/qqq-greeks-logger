#!/usr/bin/env python3
"""Volume card (Dec 26, 2026): what normal volume is for each minute of the morning, and how the trader has done in it.

User (Dec 25): "can we show what the average volume is and when it's low and high and just medium ... be like oh today is
weirdly a lot". Dec 26: tailored to their own entries.

Full-market (SIP) 1-min volume from market-dash/history/<day>.json. Normal = median of the last 20 full sessions for the
SAME minutes. The live card reads auction_live.json "vol_full", which is 16 minutes old (free data), so their record here is
scored the same way: the 15 minutes ending 16 minutes before each entry. No look-ahead: each day is compared with the 20
sessions before it. Half days never go into the normal.
Bands: DEAD under 0.6x, LOW 0.6-0.8x, NORMAL 0.8-1.25x, HIGH over 1.25x.
Dec 26 test: normal minus high beat 1,466 of 1,500 day-shuffles; a lead, not proof. Writes volume_norm.json, prints its path.
"""
import datetime as dt
import glob
import json
import os
import statistics as st
from zoneinfo import ZoneInfo

import market_calendar as MC

MD = os.path.dirname(os.path.abspath(__file__))
NY = ZoneInfo("America/New_York")
N, LAG, WIN = 20, 16, 15
BANDS = {"dead": 0.6, "low": 0.8, "high": 1.25}


def word(r):
    return "dead" if r < BANDS["dead"] else "low" if r < BANDS["low"] else "normal" if r <= BANDS["high"] else "high"


def load():
    days = {}
    for p in sorted(glob.glob(os.path.join(MD, "history", "20??-??-??.json"))):
        d = os.path.basename(p)[:10]
        try:
            C = json.load(open(p)).get("candles") or []
        except ValueError:
            continue
        op = dt.datetime.fromisoformat(d + "T09:30").replace(tzinfo=NY).timestamp()
        B = {}
        for c in C:
            i = int((c["time"] - op) // 60)
            if 0 <= i < 390:
                B[i] = c
        if len(B) >= 200:
            days[d] = B
    return days


def main():
    D = load()
    full = [d for d in D if not MC.is_early_close(d) and len(D[d]) > 380]
    cum = {}
    for d, B in D.items():
        c = [0]
        for i in range(390):
            c.append(c[-1] + (B[i]["volume"] if i in B else 0))
        cum[d] = c
    vol = lambda d, a, b: cum[d][b] - cum[d][a]
    prior = lambda d: [p for p in full if p < d][-N:]

    def ratio(d, a, b):
        pr = prior(d)
        if len(pr) < 10:
            return None
        n = st.median(vol(p, a, b) for p in pr)
        return vol(d, a, b) / n if n else None

    base = full[-N:]
    med = lambda a, b: int(st.median(vol(p, a, b) for p in base))
    out = {"built": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "sessions": len(base),
           "from": base[0], "to": base[-1], "lag_min": LAG, "bands": BANDS,
           "cum": [med(0, e) for e in range(391)], "win15": [med(max(0, e - WIN), e) for e in range(391)],
           "half_days": sorted(x for x in MC.MARKET_EARLY_CLOSE)}
    # chop meter (Dec 29): usual 30-min high-low range ending at each minute, median of the last 14 full sessions
    r14 = base[-14:]
    rng = lambda d, a, b: (max(D[d][i]["high"] for i in range(a, b) if i in D[d]) - min(D[d][i]["low"] for i in range(a, b) if i in D[d]))
    out["rng30"] = [None] * 30 + [round(st.median(rng(p, e - 30, e) for p in r14), 3) for e in range(30, 391)]

    # their record: volume reading they would have seen at each entry
    T = json.load(open(os.path.join(MD, "my_trades_list.json")))
    rec = {k: {"n": 0, "pnl": 0.0, "won": 0} for k in ("dead", "low", "normal", "high")}
    first = None
    for t in T:
        e = int(t["m"]) - LAG
        if t["date"] not in D or not 5 <= e or t["m"] >= 150:
            continue
        r = ratio(t["date"], max(0, e - WIN), e)
        if r is None:
            continue
        k = rec[word(r)]
        k["n"] += 1
        k["pnl"] += t["pnl"]
        k["won"] += t["pnl"] > 0
        first = min(first or t["date"], t["date"])
    for k in rec.values():
        k["pnl"] = round(k["pnl"], 2)
    out["record"], out["record_from"] = rec, first

    # first 15 minutes vs the rest of the morning (6:45-9:00 PT): range vs normal, and VWAP crosses (6+ = chop)
    F = {k: {"days": 0, "chop": 0, "range_x": []} for k in ("low", "normal", "high")}
    rng = {d: max(D[d][i]["high"] for i in range(15, 150) if i in D[d]) - min(D[d][i]["low"] for i in range(15, 150) if i in D[d]) for d in full}
    for d in full:
        r = ratio(d, 0, 15)
        if r is None:
            continue
        pv = v = x = 0
        side = None
        for i in range(150):
            if i not in D[d]:
                continue
            c = D[d][i]
            pv += (c["high"] + c["low"] + c["close"]) / 3 * c["volume"]
            v += c["volume"]
            s = c["close"] > pv / v
            if i >= 15 and side is not None and s != side:
                x += 1
            side = s
        k = F["low" if r < BANDS["low"] else "normal" if r <= BANDS["high"] else "high"]
        k["days"] += 1
        k["chop"] += x >= 6
        k["range_x"].append(rng[d] / st.median(rng[p] for p in prior(d)))
    for k in F.values():
        k["range_x"] = round(st.median(k["range_x"]), 2) if k["range_x"] else None
    out["first15"] = F

    last = max(D)
    e = 210 if MC.is_early_close(last) else 150
    r = ratio(last, 0, e)
    out["last"] = {"day": last, "half_day": MC.is_early_close(last), "ratio": round(r, 2) if r else None, "first15": round(ratio(last, 0, 15) or 0, 2),
                   "vol": vol(last, 0, e), "word": word(r) if r else None}
    p = os.path.join(MD, "volume_norm.json")
    json.dump(out, open(p, "w"), separators=(",", ":"))
    print("market-dash/volume_norm.json")


if __name__ == "__main__":
    main()
