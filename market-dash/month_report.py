#!/usr/bin/env python3
"""Month report card (Nov 30): builds month_report.json from my_trades_list.json.
Per month: net, green days, avg win/loss, entries per day, calls vs puts, weeks,
and pattern rows (time of day, hold time, price paid, size, re-entry after a loss,
busy days, top 5 trades). Written notes come from month_notes.json (hand-written)."""
import json, os, collections, datetime as dt

HERE = os.path.dirname(os.path.abspath(__file__))
T = json.load(open(os.path.join(HERE, "my_trades_list.json")))
T = T if isinstance(T, list) else T.get("trades", [])
try:
    NOTES = json.load(open(os.path.join(HERE, "month_notes.json")))
except Exception:
    NOTES = {}

def r(v): return int(round(v))

def bucket_sum(L, keyf, order):
    b = {k: [0.0, 0] for k in order}
    for t in L:
        k = keyf(t)
        if k in b: b[k][0] += t["pnl"]; b[k][1] += 1
    return [{"k": k, "pnl": r(v[0]), "n": v[1]} for k, v in b.items() if v[1]]

def tod(t):                      # m = minutes after 9:30 ET = 6:30 PT
    x = int(t["m"]) + 390
    return "6:30–7:00" if x < 420 else "7:00–8:00" if x < 480 else "8:00–10:00" if x < 600 else "10:00–12:00" if x < 720 else "12:00–1:00"
def hold(t):
    d = t["exit_m"] - t["m"]
    return "under 2 min" if d < 2 else "2–10 min" if d < 10 else "10–30 min" if d < 30 else "30 min+"
def paid(t):
    p = t["paid"]
    return "under $0.75" if p < 0.75 else "$0.75–1.25" if p < 1.25 else "$1.25–2.00" if p < 2 else "$2.00+"
def size(t): return "1 contract" if t.get("ct", 1) <= 1 else "2+ contracts"

by = collections.defaultdict(list)
for t in T: by[t["date"][:7]].append(t)

months = []
for mo in sorted(by):
    L = sorted(by[mo], key=lambda t: (t["date"], t["m"]))
    days = collections.OrderedDict()
    for t in L: days.setdefault(t["date"], []).append(t)
    dpnl = {d: sum(x["pnl"] for x in v) for d, v in days.items()}
    wins = [t["pnl"] for t in L if t["pnl"] > 0]; loss = [t["pnl"] for t in L if t["pnl"] <= 0]
    side = collections.defaultdict(float)
    for t in L: side[t["side"]] += t["pnl"]
    # weeks (Mon start)
    wk = collections.OrderedDict()
    for d, v in dpnl.items():
        dd = dt.date.fromisoformat(d); mon = dd - dt.timedelta(days=dd.weekday())
        w = wk.setdefault(mon.isoformat(), {"pnl": 0.0, "days": 0, "start": d, "end": d})
        w["pnl"] += v; w["days"] += 1; w["end"] = d
    weeks = [{"start": w["start"], "end": w["end"], "pnl": r(w["pnl"]), "days": w["days"]} for w in wk.values()]
    # weekday
    wd = collections.defaultdict(float)
    for d, v in dpnl.items(): wd[dt.date.fromisoformat(d).strftime("%a")] += v
    # re-entry within 3 min of a loss
    re = [0.0, 0]; st = [0.0, 0]   # re-entry = opened 0-3 min AFTER a losing exit; stacked = opened while that losing trade was still open
    for v in days.values():
        v = sorted(v, key=lambda x: x["m"])
        for a, c in zip(v, v[1:]):
            if a["pnl"] >= 0: continue
            g = c["m"] - a["exit_m"]
            if 0 <= g <= 3: re[0] += c["pnl"]; re[1] += 1
            elif g < 0: st[0] += c["pnl"]; st[1] += 1
    busy = {"under 10": [0.0, 0], "10–14": [0.0, 0], "15+": [0.0, 0]}
    for d, v in days.items():
        k = "under 10" if len(v) < 10 else "10–14" if len(v) < 15 else "15+"
        busy[k][0] += dpnl[d]; busy[k][1] += 1
    top5 = sorted(wins, reverse=True)[:5]
    months.append({
        "month": mo,
        "net": r(sum(t["pnl"] for t in L)), "trades": len(L), "wins": len(wins),
        "days": len(days), "green": sum(1 for v in dpnl.values() if v > 0),
        "avg_win": r(sum(wins) / len(wins)) if wins else 0,
        "avg_loss": r(sum(loss) / len(loss)) if loss else 0,
        "per_day": round(len(L) / len(days) + 1e-9, 1),
        "calls": r(side.get("call", 0)), "puts": r(side.get("put", 0)),
        "best": {"date": max(dpnl, key=dpnl.get), "pnl": r(max(dpnl.values()))},
        "worst": {"date": min(dpnl, key=dpnl.get), "pnl": r(min(dpnl.values()))},
        "weeks": weeks,
        "weekday": {k: r(wd[k]) for k in ["Mon", "Tue", "Wed", "Thu", "Fri"] if k in wd},
        "patterns": {
            "time": bucket_sum(L, tod, ["6:30–7:00", "7:00–8:00", "8:00–10:00", "10:00–12:00", "12:00–1:00"]),
            "hold": bucket_sum(L, hold, ["under 2 min", "2–10 min", "10–30 min", "30 min+"]),
            "paid": bucket_sum(L, paid, ["under $0.75", "$0.75–1.25", "$1.25–2.00", "$2.00+"]),
            "size": bucket_sum(L, size, ["1 contract", "2+ contracts"]),
            "busy": [{"k": k + " entries", "pnl": r(v[0]), "n": v[1], "unit": "days"} for k, v in busy.items() if v[1]],
            "reentry": {"pnl": r(re[0]), "n": re[1]},
            "stacked": {"pnl": r(st[0]), "n": st[1]},
            "top5": r(sum(top5)),
        },
        "notes": NOTES.get(mo),
    })

out = {"updated": max(t["date"] for t in T), "months": months[::-1]}
json.dump(out, open(os.path.join(HERE, "month_report.json"), "w"), indent=1, ensure_ascii=False)
print("market-dash/month_report.json")   # path line -> published by the nightly workflow
