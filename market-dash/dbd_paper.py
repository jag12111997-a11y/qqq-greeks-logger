"""Down -> boom up -> down again: PAPER tracker (Dec 26). Paper only, no orders, separate from every bot file.

Their shape (Dec 22, 7:10-7:35 and 7:50-8:25): price drops, pops up fast, then drops again.
Every saved morning is replayed with only what was visible at each minute (no peeking):
  1. DOWN:  a new 20-minute low at least $1.50 under the 30-minute high (by 9:15 PT)
  2. BOOM:  within 12 minutes, +$1.20 off that low without a new low
  3. FAIL:  price closes back down 30% of the pop (within 25 min of the pop's last new high)
  4. Then it either BREAKS the first low (closes under it within 40 min) -> pretend put,
     or HOLDS a higher low -> no trade, logged as "held".
Pretend put: $1 out of the money, bought at the ask on the quote after the breaking bar closes,
valued at the bid 10 / 15 / 30 minutes later, $ per contract. Logger quotes, history 1-min bars.
The trader's own live calls (time + real/fake) go in dbd_marks.json and are shown beside the bot's.
Study (Dec 26): by this rule the put did about the same as random puts on the same mornings.
-> market-dash/dbd_paper.json (dbd.html)
"""
import csv
import glob
import json
import os
import statistics as st

MD = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(MD)
OUT = os.path.join(MD, "dbd_paper.json")


def hm(m):
    return "%d:%02d" % divmod(390 + m, 60)


def bars(path):
    try:
        J = json.load(open(path))
    except (OSError, ValueError):
        return None, None
    C = J.get("candles") if isinstance(J, dict) else None
    if not C or len(C) < 200:
        return None, None
    t0 = C[0]["time"]
    return {int((c["time"] - t0) // 60): c for c in C}, (t0 % 86400) // 60  # t0 = 6:30 PT in UTC minutes


def quotes(d, t0utc):
    q = {}
    for S, n in (("P", "puts"),):
        f = os.path.join(ROOT, "data", d, "am", f"qqq_greeks_{n}_{d}_am.csv")
        if not os.path.exists(f):
            continue
        for r in csv.DictReader(open(f)):
            try:
                if r["expiration"] != d:
                    continue
                t = r["run_time"]
                m = int(t[11:13]) * 60 + int(t[14:16]) - t0utc
                b, a = float(r["bid"]), float(r["ask"])
            except (KeyError, ValueError, TypeError):
                continue
            if 0 <= m < 390 and a > 0:
                q[S, float(r["strike"]), m] = (b, a)
    return q


def put_trade(B, q, m):
    px = B[m]["close"]
    k = float(round(px - 1))
    e = next((q["P", k, mm][1] for mm in (m + 1, m + 2) if ("P", k, mm) in q), None)
    if not e or e < 0.05:
        return None
    out = {"strike": k, "ask": e}
    for nm, x in (("p10", 10), ("p15", 15), ("p30", 30)):
        v = next((q["P", k, mm][0] for mm in (m + x, m + x + 1, m + x - 1) if ("P", k, mm) in q), None)
        out[nm] = round((v - e) * 100) if v is not None else None
    return out


def scan(d, B, t0utc):
    if any(i not in B for i in range(200)):
        return []
    q = quotes(d, t0utc)
    pv = v = 0.0
    vw = []
    for i in range(200):
        b = B[i]
        pv += (b["high"] + b["low"] + b["close"]) / 3 * b["volume"]
        v += b["volume"]
        vw.append(pv / v)
    out, last = [], -99
    for i in range(10, 165):
        L = B[i]["low"]
        if L > min(B[k]["low"] for k in range(max(0, i - 20), i)):
            continue
        if max(B[k]["high"] for k in range(max(0, i - 30), i)) - L < 1.5:
            continue
        bt = None
        for k in range(i + 1, i + 13):
            if B[k]["low"] < L:
                break
            if B[k]["high"] - L >= 1.2:
                bt = k
                break
        if bt is None or i - last < 20:
            continue
        last = i
        hi = max(B[k]["high"] for k in range(i, bt + 1))
        hk, fail = bt, None
        for k in range(bt + 1, 200):
            if B[k]["high"] > hi:
                hi, hk = B[k]["high"], k
            if B[k]["close"] <= hi - 0.3 * (hi - L):
                fail = k
                break
            if k - hk > 25:
                break
        s = {"day": d, "low_t": hm(i), "low": L, "boom_t": hm(bt), "top_t": hm(hk), "top": round(hi, 2),
             "pop": round(hi - L, 2), "thru_vwap": hi > vw[min(hk, 199)]}
        if fail is None:
            s["status"] = "boom kept going"
            out.append(s)
            continue
        s["fail_t"] = hm(fail)
        brk = next((k for k in range(fail + 1, min(fail + 41, 389)) if k in B and B[k]["close"] < L), None)
        if brk is None:
            s["status"] = "held (higher low)"
        else:
            s["status"] = "broke the low"
            s["break_t"] = hm(brk)
            t = put_trade(B, q, brk) if q else None
            if t:
                s["put"] = t
        out.append(s)
    return out


def summ(rows):
    T = [r["put"] for r in rows if r.get("put") and r["put"].get("p15") is not None]
    if not T:
        return {"n": 0}
    o = {"n": len(T)}
    for k in ("p10", "p15", "p30"):
        v = [t[k] for t in T if t.get(k) is not None]
        if v:
            o[k] = {"total": sum(v), "avg": round(st.mean(v)), "won": round(100 * sum(x > 0 for x in v) / len(v))}
    return o


def main():
    rows, seen = [], []
    for f in sorted(glob.glob(os.path.join(MD, "history", "20??-??-??.json"))):
        d = os.path.basename(f)[:10]
        B, t0utc = bars(f)
        if B:
            seen.append(d)
            rows += scan(d, B, t0utc)
    try:
        marks = json.load(open(os.path.join(MD, "dbd_marks.json")))
    except (OSError, ValueError):
        marks = []
    days = sorted({r["day"] for r in rows})
    out = {
        "built": seen[-1] if seen else None,
        "rule": "Drop to a new 20-min low ($1.50+ off the 30-min high), pop +$1.20 within 12 min, gives back 30%, "
                "then closes under the first low within 40 min -> pretend put $1 out, ask in / bid out, $ per contract.",
        "note": "Paper only. Study Dec 26: about the same as random puts on the same mornings. Your live calls are the real test.",
        "setups": len(rows),
        "status": {s: sum(r["status"] == s for r in rows) for s in ("broke the low", "held (higher low)", "boom kept going")},
        "all": summ(rows),
        "last20": summ([r for r in rows if r["day"] in days[-20:]]),
        "rows": rows[::-1],
        "marks": marks,
    }
    old = None
    try:
        old = open(OUT).read()
    except OSError:
        pass
    new = json.dumps(out, separators=(",", ":"))
    if new != old:
        open(OUT, "w").write(new)
        print("market-dash/dbd_paper.json")


if __name__ == "__main__":
    main()
