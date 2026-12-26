"""Down -> boom up -> down again: PAPER bot, both sides (Dec 26). Paper only, no orders, separate from every bot file.

Their shape (Dec 22, 7:10-7:35 PT): price drops, BOOMS up fast, then drops again. Every saved morning is replayed with only what was visible
at each minute (no peeking):
  1. DOWN:  a new 20-minute low at least $1.50 under the 30-minute high (by 9:15 PT)
  2. BOOM:  within 12 minutes, +$3.00 or more off that low without a new low (a real boom, not a pullback:
            $1.20 happens from 41% of random minutes; their Dec 22 boom was +$4.31 in 10 minutes)
  3. TURN:  price closes back down 30% of the pop (within 25 min of the pop's last new high) -> pretend PUT
CALLS = THEIR "switch" read (Dec 26): "down up down and then up" / "people are realizing the confirmation is over
so time to switch". Same setup with a +$2.00 boom; then the 2nd drop must give back at least 50% of the boom,
last 3+ minutes after the peak and never trade at or under the first low; when price closes back up 50% of that
2nd drop (within 45 min of the peak) -> pretend CALL. Study Dec 26: about +$25 at 15 min / +$50 at 30 min per
call on 52 trades vs -$4 random; positive Aug-Oct, Nov, Dec; t about 2 = promising, NOT proven.
Pretend trade: $1 out of the money, bought at the ask on the quote after the turn bar closes, valued at the
bid 10 / 15 / 30 minutes after that fill, $ per contract. One trade at a time per side; setups start at least 20 min apart.
After the turn it also logs whether the second leg broke the first low (or high) within 40 min, or held.
Bad ticks: a wick more than $2.50 past both its own body and the next/previous closes is cut to the body.
The trader's own live calls (time + real/fake) go in dbd_marks.json and are shown beside the bot's.
Checked Dec 26 by two agents: the older $1.20 version did no better than random on either side.
-> market-dash/dbd_paper.json (Bot Paper Log page, bot-log.html)
"""
import csv
import glob
import json
import os
import statistics as st

MD = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(MD)
OUT = os.path.join(MD, "dbd_paper.json")
DOWN, BOOM, BOOM_MIN, TURN, BREAK_MIN, SPIKE = 1.50, 3.00, 12, 0.30, 40, 2.50
CALL_BOOM, CALL_RETRACE, CALL_BOUNCE, CALL_MINLEN, CALL_WIN = 2.00, 0.50, 0.50, 3, 45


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
    B = {int((c["time"] - t0) // 60): dict(c) for c in C}
    for i, c in B.items():  # bad ticks: cut a wick that sits far past its body and both neighbours' closes
        n = [B[j]["close"] for j in (i - 1, i + 1) if j in B] or [c["close"]]
        top, bot = max(c["open"], c["close"]), min(c["open"], c["close"])
        if c["high"] - top > SPIKE and c["high"] - max(n) > SPIKE:
            c["high"] = top
        if bot - c["low"] > SPIKE and min(n) - c["low"] > SPIKE:
            c["low"] = bot
    return B, (t0 % 86400) // 60  # t0 = 6:30 PT in UTC minutes


def flip(B):
    return {i: {"open": -c["open"], "close": -c["close"], "high": -c["low"], "low": -c["high"], "volume": c["volume"]} for i, c in B.items()}


def quotes(d, t0utc, S):
    q = {}
    f = os.path.join(ROOT, "data", d, "am", f"qqq_greeks_{'puts' if S == 'P' else 'calls'}_{d}_am.csv")
    if not os.path.exists(f):
        return q
    for r in csv.DictReader(open(f)):
        try:
            if r["expiration"] != d:
                continue
            t = r["run_time"]
            m = int(t[11:13]) * 60 + int(t[14:16]) - t0utc
            b, a, k = float(r["bid"]), float(r["ask"]), float(r["strike"])
        except (KeyError, ValueError, TypeError):
            continue
        if 0 <= m < 390 and a > 0:
            q[k, m] = (b, a)
    return q


def trade(B, q, m, S):
    px = B[m]["close"]
    k = float(round(px + (1 if S == "C" else -1)))
    f = next((mm for mm in (m + 1, m + 2) if (k, mm) in q), None)
    if f is None or q[k, f][1] < 0.05:
        return None
    e = q[k, f][1]
    out = {"strike": k, "side": S, "fill_t": hm(f), "ask": e}
    for nm, x in (("p10", 10), ("p15", 15), ("p30", 30)):
        v = next((q[k, mm][0] for mm in (f + x, f + x + 1, f + x - 1) if (k, mm) in q), None)
        out[nm] = round((v - e) * 100) if v is not None else None
    return out


def tmin(s):
    return int(s.split(":")[0]) * 60 + int(s.split(":")[1]) - 390


def switch(B, s):
    """Calls: after a down-boom-down setup, a real 2nd drop that holds above the first low, then a 50% turn up."""
    L, pk, p = s["start"], s["peak"], tmin(s["peak_t"])
    low2 = lm = None
    for k in range(p + 1, min(p + CALL_WIN + 1, 389)):
        if k not in B:
            continue
        c = B[k]
        if c["low"] <= L:
            return None, None, "broke the first low " + hm(k)
        if low2 is None or c["low"] < low2:
            low2, lm = c["low"], k
        if pk - low2 >= CALL_RETRACE * (pk - L) and lm - p >= CALL_MINLEN and c["close"] >= low2 + CALL_BOUNCE * (pk - low2):
            return k, (lm, low2), "held a higher low, turned up"
    return None, None, "no real 2nd drop + turn"


def scan(d, B, sg, boom=None):
    """Down-boom-down setups on the real chart (sg = -1). boom = minimum pop ($3.00 puts, $2.00 for the calls' switch)."""
    if any(i not in B for i in range(200)):
        return []
    pv = v = 0.0
    vw = []
    for i in range(200):
        b = B[i]
        pv += (b["high"] + b["low"] + b["close"]) / 3 * b["volume"]
        v += b["volume"]
        vw.append(pv / v if v else b["close"])
    out, last = [], -99
    R = lambda x: round(abs(x), 2)
    for i in range(10, 165):
        L = B[i]["low"]
        if L > min(B[k]["low"] for k in range(max(0, i - 20), i)):
            continue
        if max(B[k]["high"] for k in range(max(0, i - 30), i)) - L < DOWN:
            continue
        bt = None
        for k in range(i + 1, i + BOOM_MIN + 1):
            if B[k]["low"] < L:
                break
            if B[k]["high"] - L >= (boom or BOOM):
                bt = k
                break
        if bt is None or i - last < 20:
            continue
        last = i
        hi = max(B[k]["high"] for k in range(i, bt + 1))
        hk, turn = bt, None
        for k in range(bt + 1, 200):
            if B[k]["high"] > hi:
                hi, hk = B[k]["high"], k
            if B[k]["close"] <= hi - TURN * (hi - L):
                turn = k
                break
            if k - hk > 25:
                break
        s = {"day": d, "side": "put" if sg < 0 else "call", "start_t": hm(i), "start": R(L), "boom_t": hm(bt),
             "peak_t": hm(hk), "peak": R(hi), "boom": round(hi - L, 2), "vwap": "through" if hi > vw[min(hk, 199)] else "short of"}
        if turn is None:
            s["status"] = "boom kept going"
        else:
            s["turn_t"] = hm(turn)
            s["_turn"] = turn
            brk = next((k for k in range(turn + 1, min(turn + BREAK_MIN + 1, 389)) if k in B and B[k]["close"] < L), None)
            s["status"] = ("broke the first " + ("low" if sg < 0 else "high") + " " + hm(brk)) if brk is not None else "held"
        out.append(s)
    return out


def summ(rows):
    T = [r["trade"] for r in rows if r.get("trade") and r["trade"].get("p15") is not None]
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
        if not B:
            continue
        seen.append(d)
        q = quotes(d, t0utc, "P")
        busy = -1  # one trade at a time per side: next fill only after the last one's 30-min mark
        for s in sorted(scan(d, B, -1), key=lambda r: r.get("_turn", 999)):  # by turn time, so one-at-a-time is fair
            m = s.pop("_turn", None)
            if m is not None and q and m > busy:
                t = trade(B, q, m, "P")
                if t:
                    s["trade"] = t
                    busy = m + 31
            rows.append(s)
        q = quotes(d, t0utc, "C")
        cands = []
        for s in scan(d, B, -1, boom=CALL_BOOM):
            s.pop("_turn", None)
            if "turn_t" not in s:
                continue
            k, low2, why = switch(B, s)
            if k is not None and k <= tmin(s["turn_t"]):  # a call only after its setup's turn exists (never happens in history)
                k, low2, why = None, None, "no real 2nd drop + turn"
            c = {"day": d, "side": "call", "start_t": s["start_t"], "start": s["start"], "boom_t": s["boom_t"], "peak_t": s["peak_t"],
                 "peak": s["peak"], "boom": s["boom"], "vwap": s["vwap"], "status": why}
            if k is not None:
                c["low2_t"], c["low2"], c["turn_t"], c["_k"] = hm(low2[0]), round(low2[1], 2), hm(k), k
            cands.append(c)
        busy = -1
        for c in sorted(cands, key=lambda r: r.get("_k", 999)):
            k = c.pop("_k", None)
            if k is not None and q and k > busy:
                t = trade(B, q, k, "C")
                if t:
                    c["trade"] = t
                    busy = k + 31
            rows.append(c)
    try:
        marks = json.load(open(os.path.join(MD, "dbd_marks.json")))
    except (OSError, ValueError):
        marks = []
    last20 = set(seen[-20:])
    side = lambda x: [r for r in rows if r["side"] == x]
    out = {
        "built": seen[-1] if seen else None,
        "rule": "Puts: new 20-min low ($1.50+ off the 30-min high), BOOM +$3.00 within 12 min, then a close giving back 30% "
                "-> pretend put. Calls (your switch read): same setup with a +$2.00 boom, a 2nd drop giving back 50%+ of the boom "
                "for 3+ min that never touches the first low, then a close back up 50% of that drop -> pretend call. "
                "$1 out, ask in on the quote after the turn bar, bid out 10/15/30 min later, $ per contract, one at a time per side.",
        "note": "Paper only. Puts: random-level so far. Calls (your switch read): promising in the Dec 26 study (+$25 at 15 min, +$50 at 30, vs -$4 random), not proven. Your live calls are the real test.",
        "sessions": len(seen),
        "puts": {"setups": len(side("put")), "all": summ(side("put")), "last20": summ([r for r in side("put") if r["day"] in last20])},
        "calls": {"setups": len(side("call")), "all": summ(side("call")), "last20": summ([r for r in side("call") if r["day"] in last20])},
        "rows": sorted(rows, key=lambda r: (r["day"], r["start_t"].zfill(5)), reverse=True),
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
