"""YOU AGENT (Nov 29, 2026): a nightly report on how YOU traded each logged day. Soft pings only; it never blocks a
trade and never changes the Journal score. Built after the close from what is saved (the site has no live feed of
your fills), so it is a look-back, not a live alarm.

Inputs (market-dash/): my_trades_list.json (every filled lot; tin/tout in ET, m = minutes after 6:30 PT)
                       · history/<day>.json (1-min QQQ candles) · regime_tracker.json (the day's "big move" size)
                       · trading_performance_data.js (account equity by day)
Output: you_agent.json  {days: {date: {...}}, weeks: [...], notes: {...}}. Prints the written path (repo-relative).

E1 CHURN (decision = lots of the same day / side / strike bought within 5 min of each other, same rule as the site):
   (a) entry under 3 min after your previous entry  (b) the 2nd entry inside the same 20-min candle (candles from 6:30 PT; 3rd+ did not lose more in the test)
   (c) flipped calls <-> puts within 5 min of the previous entry  (d) added a lot ABOVE your fill while still holding
   that strike (lot level). Dollars = what those trades made or lost (for (d) only the added lot).
   Test: /home/claude/mine/behavior/findings.txt (Nov 29) - churn mix skipped saved ~$450 Sep-Oct / ~$557 Nov,
   ranges touch $0 -> testing.
E2 CHASE / FAILED-BREAK FADE (quant pass, features.py): uses only completed 1-min closes BEFORE the entry minute.
   Lost in both periods: 7 wins of 45 lots. Testing.
E3 DRAWDOWN + SIZE: the day's worst drop from its running high (closed lots, by exit time), most contracts held at
   once, and the account's drawdown from its peak (equity in trading_performance_data.js).
"""
import collections
import datetime as dt
import json
import os
from zoneinfo import ZoneInfo

MD = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(MD)
ET = ZoneInfo("America/New_York")
NOTES = {
    "churn": "Checked Nov 29 (under 3 min, switched calls/puts, 2nd entry in a candle): skipping them beat skipping random trades clearly only in Nov; Sep–Oct could be luck (about 1 in 11). Adding above your fill: Nov only. A nudge, not a rule — testing",
    "chase": "Buying after QQQ already ran, and buying back into the box after a failed break, lost in both Sep–Oct and Nov (7 wins of 45) — testing",
    "size": "At 2+ contracts a $500 drawdown over 200 trades is close to certain (Nov 28 math)",
    "soft": "Heads-ups only — never a block and not in your score. Built nightly from your saved fills.",
}


def load(name, default):
    try:
        with open(os.path.join(MD, name)) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def sec(s):
    h, m, x = [int(v) for v in str(s).split(":")]
    return h * 3600 + m * 60 + x


def pt(s_et):   # seconds after midnight ET -> "7:31" PT
    m = (s_et - 3 * 3600) // 60
    return "%d:%02d" % ((m // 60 - 1) % 12 + 1, m % 60)


def money(v):
    return round(float(v), 2)


# ---------------- E2: the quant pass entry classes (copied from /home/claude/quant/features.py, Nov 28) ----------------
def classify(c, k, big, side):
    """c = closes by minute after 6:30 PT, k = index of the LAST COMPLETED minute before the entry. Uses only c[0..k]."""
    up = side == "call"
    if k < 15:
        return "OPEN<15"

    def box(j):
        w = c[j - 14:j + 1]
        lo, hi = min(w), max(w)
        return lo, hi, (hi - lo) <= 0.5 * big
    for j in range(k - 1, max(k - 41, 13), -1):          # FAILED BREAK: a box broke >= 0.15 big in the last 10 min, now back inside
        lo, hi, q = box(j)
        if not q:
            continue
        for i in range(max(j + 1, k - 9), k + 1):
            if (not up) and c[i] >= hi + 0.15 * big and c[k] <= hi:
                return "FAILED BREAK"
            if up and c[i] <= lo - 0.15 * big and c[k] >= lo:
                return "FAILED BREAK"
    for j in range(k - 5, max(k - 31, 13), -1):          # CONFIRMED BREAK (with the trade)
        lo, hi, q = box(j)
        if not q:
            continue
        after = c[j + 1:k + 1]
        if up and all(x > hi for x in after) and max(after) >= hi + 0.15 * big:
            return "CONFIRMED BREAK"
        if (not up) and all(x < lo for x in after) and min(after) <= lo - 0.15 * big:
            return "CONFIRMED BREAK"
    mv = c[k] - c[k - 15]
    if (mv >= 0.6 * big) if up else (mv <= -0.6 * big):
        return "CHASE"
    return "OTHER"


def closes(day):
    """1-min QQQ closes indexed by minute after 9:30 ET (6:30 PT); gaps filled with the last close."""
    try:
        C = json.load(open(os.path.join(MD, "history", day + ".json"))).get("candles") or []
    except (OSError, ValueError):
        return []
    y, mo, d = map(int, day.split("-"))
    t0 = int(dt.datetime(y, mo, d, 9, 30, tzinfo=ET).timestamp())
    by = {}
    for b in C:
        k = (int(b["time"]) - t0) // 60
        if 0 <= k < 390:
            by[k] = float(b["close"])
    if not by:
        return []
    out, last = [], by.get(min(by))
    for k in range(max(by) + 1):
        last = by.get(k, last)
        out.append(last)
    return out


# ---------------- account equity ----------------
def equity():
    try:
        s = open(os.path.join(MD, "trading_performance_data.js")).read()
        s = s[s.index("{"):s.rindex("}") + 1]
        return [(e["trade_date"], float(e["cum_pnl"])) for e in json.loads(s).get("equity", [])]
    except (OSError, ValueError, KeyError):
        return []


def main():
    T = [t for t in load("my_trades_list.json", []) if t.get("tin") and t.get("tout")]
    T.sort(key=lambda t: (t["date"], t["tin"]))
    big = {d["date"]: d.get("big") for d in (load("regime_tracker.json", {}) or {}).get("days", [])}
    lots_by = collections.defaultdict(list)
    for t in T:
        lots_by[t["date"]].append(t)

    # account drawdown from peak: equity file first, any later day added from the trades list
    eq = equity()
    have = {d for d, _ in eq}
    cum = eq[-1][1] if eq else 0.0
    for d in sorted(lots_by):
        if d not in have and (not eq or d > eq[-1][0]):
            cum += sum(float(t["pnl"]) for t in lots_by[d]); eq.append((d, cum))
    acct, peak, peak_d = {}, 0.0, None
    for d, c in eq:
        if c > peak:
            peak, peak_d = c, d
        acct[d] = {"cum": money(c), "peak": money(peak), "peak_date": peak_d, "dd": money(peak - c)}

    days = {}
    for d in sorted(lots_by):
        L = lots_by[d]
        for t in L:
            t["_s0"], t["_s1"] = sec(t["tin"]), sec(t["tout"])
        # decisions (site rule): consecutive lots, same side + strike, bought within 5 min of the decision's first lot
        D = []
        for t in L:
            g = D[-1] if D else None
            if g and g["side"] == t["side"] and g["strike"] == t["strike"] and t["_s0"] - g["t0"] <= 300:
                g["lots"].append(t)
            else:
                D.append({"side": t["side"], "strike": t["strike"], "t0": t["_s0"], "m": float(t["m"]), "lots": [t]})
        for g in D:
            g["pnl"] = sum(float(x["pnl"]) for x in g["lots"])
            g["ct"] = sum(int(x.get("ct") or 1) for x in g["lots"])
        # E1 churn
        items, cnt, usd = [], collections.Counter(), collections.Counter()
        lot_item = {}   # id(lot) -> the churn item its decision is already listed under
        for i, g in enumerate(D):
            why = []
            pe = D[i - 1] if i else None
            if pe and (g["t0"] - pe["t0"]) < 180:
                why.append("fast")
            if sum(1 for p in D[:i] if int(p["m"] // 20) == int(g["m"] // 20)) == 1:   # Nov 29 (lead): the 2nd entry only, the version that was tested
                why.append("candle")
            if pe and pe["side"] != g["side"] and (g["t0"] - pe["t0"]) <= 300:
                why.append("flip")
            for w in why:
                cnt[w] += 1; usd[w] += g["pnl"]
            if why:
                it = {"t": pt(g["t0"]), "s0": g["t0"], "what": "%s%g" % ("C" if g["side"] == "call" else "P", g["strike"]),
                      "ct": g["ct"], "pnl": money(g["pnl"]), "why": why}
                items.append(it)
                lot_item.update((id(x), it) for x in g["lots"])
        for i, x in enumerate(L):   # (d) a new lot above your fill while you still hold that strike
            held = [y for y in L[:i] if y["side"] == x["side"] and y["strike"] == x["strike"] and y["_s1"] > x["_s0"]]
            if held and float(x["paid"]) > float(held[-1]["paid"]) + 1e-9:
                cnt["add_above"] += 1; usd["add_above"] += float(x["pnl"])
                it = lot_item.get(id(x))
                if it is None:   # a ping of its own: dollars = the added lot only
                    items.append({"t": pt(x["_s0"]), "s0": x["_s0"], "what": "%s%g" % ("C" if x["side"] == "call" else "P", x["strike"]),
                                  "ct": int(x.get("ct") or 1), "pnl": money(x["pnl"]), "why": ["add_above"],
                                  "paid": float(x["paid"]), "over": float(held[-1]["paid"])})
                elif "add_above" not in it["why"]:   # its decision is already listed -> don't count the dollars twice
                    it["why"].append("add_above")
        items.sort(key=lambda it: it["s0"])
        for it in items:
            it.pop("s0", None)
        churn = {"pings": len(items), "pnl": money(sum(it["pnl"] for it in items)), "decisions": len(D),
                 "by": {k: {"n": cnt[k], "pnl": money(usd[k])} for k in ("fast", "candle", "flip", "add_above")}, "items": items}
        # E2 chase / failed-break fade (lot level, as in the quant pass)
        c, b = closes(d), big.get(d)
        ch = []
        if c and b:
            for x in L:
                k = int(float(x["m"])) - 1          # last COMPLETED minute before the entry
                if 0 <= k < len(c):
                    cls = classify(c, k, float(b), x["side"])
                    if cls in ("CHASE", "FAILED BREAK"):
                        ch.append({"t": pt(x["_s0"]), "what": "%s%g" % ("C" if x["side"] == "call" else "P", x["strike"]),
                                   "ct": int(x.get("ct") or 1), "pnl": money(x["pnl"]), "cls": "chase" if cls == "CHASE" else "failed_break"})
        chase = {"n": len(ch), "pnl": money(sum(z["pnl"] for z in ch)), "wins": sum(1 for z in ch if z["pnl"] > 0),
                 "chase": sum(1 for z in ch if z["cls"] == "chase"), "failed_break": sum(1 for z in ch if z["cls"] == "failed_break"),
                 "items": ch, "ok": bool(c and b), "big": b}
        # E3 drawdown from the day's running high (closed lots by exit time) + most contracts held at once
        run = hi = 0.0; dd = 0.0; hi_t = dd_t = None; low = 0.0
        for x in sorted(L, key=lambda x: x["_s1"]):
            run += float(x["pnl"])
            if run > hi:
                hi, hi_t = run, x["_s1"]
            if hi - run > dd:
                dd, dd_t = hi - run, x["_s1"]
            low = min(low, run)
        ev = sorted([(x["_s0"], 1, int(x.get("ct") or 1)) for x in L] + [(x["_s1"], 0, -int(x.get("ct") or 1)) for x in L])
        held = mx = 0; mx_t = None
        for s, _, q in ev:          # exits sort before entries at the same second
            held += q
            if held > mx:
                mx, mx_t = held, s
        dds = {"dd": money(dd), "high": money(hi), "high_t": pt(hi_t) if hi_t else None, "dd_t": pt(dd_t) if dd_t else None,
               "low": money(low), "max_ct": mx, "max_ct_t": pt(mx_t) if mx_t else None, "pnl": money(run)}
        days[d] = {"churn": churn, "chase": chase, "drawdown": dds, "account": acct.get(d)}

    # weeks (Mon-Fri), newest first, for the Stats line
    wk = collections.OrderedDict()
    for d in sorted(days):
        x = dt.date.fromisoformat(d)
        wk.setdefault((x - dt.timedelta(days=x.weekday())).isoformat(), []).append(d)
    weeks = []
    for w, ds in wk.items():
        Y = [days[d] for d in ds]
        worst = max(ds, key=lambda d: days[d]["drawdown"]["dd"])
        weeks.append({"week": w, "days": len(ds),
                      "churn": {"pings": sum(y["churn"]["pings"] for y in Y), "pnl": money(sum(y["churn"]["pnl"] for y in Y))},
                      "chase": {"n": sum(y["chase"]["n"] for y in Y), "pnl": money(sum(y["chase"]["pnl"] for y in Y)),
                                "wins": sum(y["chase"]["wins"] for y in Y)},
                      "worst_dd": days[worst]["drawdown"]["dd"], "worst_dd_day": worst,
                      "max_ct": max(y["drawdown"]["max_ct"] for y in Y),
                      "account": days[ds[-1]]["account"]})
    out = {"updated": max(days) if days else None, "built_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M"),
           "notes": NOTES, "days": days, "weeks": weeks[::-1]}
    f = os.path.join(MD, "you_agent.json")
    with open(f, "w") as fh:
        json.dump(out, fh, ensure_ascii=False, separators=(",", ":"))
    print(os.path.relpath(f, ROOT))


if __name__ == "__main__":
    main()
