#!/usr/bin/env python3
"""Build market-dash/week_ahead/<monday>.json for PREP › WEEK AHEAD.
Usage: week_ahead_build.py <repo_root> <monday YYYY-MM-DD> <extra.json>
extra.json (written by the Sunday session from Webull): {"releases":[[day,"H:MM",name,prior,forecast,"pre|in|after"],...],
  "earnings":[[day,name,"before/after",implied_move_or_""],...], "earnings_checked":[...], "earnings_next":"..."}
Everything else comes from site files. No direction calls. Odds come from week_ahead/odds_5yr.json (258 real weeks)."""
import json, sys, os, re, math, glob, statistics as st, datetime as dt

R, MON, EX = sys.argv[1], dt.date.fromisoformat(sys.argv[2]), json.load(open(sys.argv[3]))
M = os.path.join(R, "market-dash"); sys.path.insert(0, M)
import market_calendar as MC
J = lambda n: json.load(open(os.path.join(M, n)))
days = [MON + dt.timedelta(days=i) for i in range(5)]
sess = [d for d in days if MC.is_session(d)]
half = {d for d in sess if MC.is_early_close(d)}
N = len(sess)
o = J("outlook.json"); rg = o.get("range", {})
a = float(rg.get("anchor") or o["regime"]["close"]); vix = float(rg["vix"]); v = vix / 100
prev_fri = MON - dt.timedelta(days=3)

# sessions
S = []
for d in days:
    lab = d.strftime("%a %-m/%-d")
    if d not in sess: S.append([lab, "closed", "market closed"])
    elif d in half: S.append([lab, "6:30 – 10:00 AM PT (options to 10:15)", "half day"])
    else: S.append([lab, "6:30 AM – 1:00 PM PT", "full"])
nxt = MC.next_session(days[-1]) if hasattr(MC, "next_session") else None
if nxt: S.append([dt.date.fromisoformat(str(nxt)[:10]).strftime("%a %-m/%-d"), "next session", ""])

# size
day1 = a * v / math.sqrt(252); wk1 = a * v * math.sqrt(N / 252)
OD = J("week_ahead/odds_5yr.json")
short_mult = 1.5 if N < 5 else 1.62
size = dict(vix=vix, day1s=round(day1, 2), day68=rg.get("band68"), day95=rg.get("band95"), wk1s=round(wk1, 2),
            wk68=[round(a - wk1, 2), round(a + wk1, 2)], wk95=[round(a - 1.96 * wk1, 2), round(a + 1.96 * wk1, 2)],
            wkrange=round(OD["all"]["range_q"]["0.5"] * wk1))
notes = ["The week's CLOSE lands inside the 68% band ~60% of weeks; the week's full high-to-low stays inside it only 36% (258 weeks).",
         f"Middle of past weeks: high-to-low ≈ ${size['wkrange']} for a {N}-session week."]
if half: notes.append("Half days ran 0.59× a normal range on 5 years (7 of 10 smaller) — but Nov 27, 2026 was 1.01×. Description, not tested as a forecast.")
if MON.month == 12 and MON.day >= 20: notes.append("Christmas-week full sessions ran 0.83× normal (17 of 24 smaller, 2022–25). Description only.")
if any(d.weekday() == 3 for d in sess) and not any(d.weekday() == 3 for d in half): notes.append("Thursday has been the big-range day (held in every sample).")
size["notes"] = notes

# cone + touch + range odds
c = OD["all"]["cone"]
qs = {"50": (abs(c["0.25"]) + abs(c["0.75"])) / 2, "80": (abs(c["0.1"]) + abs(c["0.9"])) / 2, "95": (abs(c["0.025"]) + abs(c["0.975"])) / 2}
cone = [dict(day=d.strftime("%a %-m/%-d"), **{z: [round(a * math.exp(-qs[z] * v * math.sqrt((k + 1) / 252)), 2), round(a * math.exp(qs[z] * v * math.sqrt((k + 1) / 252)), 2)] for z in qs}) for k, d in enumerate(sess)]
def interp(curve, x):
    pts = [(0.0, 1.0)] + sorted((float(k), val) for k, val in curve.items())
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if x0 <= x <= x1: return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    return None
def touch(L):
    if abs(L - a) < 0.3: return None
    x = abs(L - a) / wk1; key = "touch_up" if L > a else "touch_dn"
    ps = [interp(OD[t][key], x) for t in ("all", "A 2022-24", "B 2025-26")]
    if ps[0] is None: return dict(p=None, sig=round(x, 2))
    return dict(p=round(ps[0] * 100), lo=round(min(ps[1:]) * 100), hi=round(max(ps[1:]) * 100), sig=round(x, 2))
def pr(lst, lo, hi): return sum(lo <= r * wk1 < hi for r in lst) / len(lst)
edges = [0, 15, 25, 35, 9999]
rodds = [dict(b=("under $15" if lo == 0 else "$35+" if hi == 9999 else f"${lo}–{hi}"), p=round(pr(OD["all"]["R"], lo, hi) * 100),
              lo=round(min(pr(OD["A 2022-24"]["R"], lo, hi), pr(OD["B 2025-26"]["R"], lo, hi)) * 100),
              hi=round(max(pr(OD["A 2022-24"]["R"], lo, hi), pr(OD["B 2025-26"]["R"], lo, hi)) * 100)) for lo, hi in zip(edges, edges[1:])]

# levels: outlook levels within ±$35 + last week H/L/C
hist = sorted(f for f in glob.glob(os.path.join(M, "history", "20*.json")) if os.path.basename(f)[:10] <= str(prev_fri))
def cand(f):
    d = os.path.basename(f)[:10]; c = json.load(open(f)).get("candles", [])[:390]
    if c and d in {"2026-11-27", "2026-12-24", "2027-11-26", "2027-12-24"}: c = [x for x in c if x["time"] - c[0]["time"] < 210 * 60]
    return d, c
lastwk = [cand(f) for f in hist if os.path.basename(f)[:10] >= str(MON - dt.timedelta(days=7))]
lv = [dict(p=l["price"], name=l["short"], tag=l["tag"], src=l.get("source", "")) for l in o.get("levels", []) if abs(l["price"] - a) <= 35]
if lastwk:
    H = max(x["high"] for _, c in lastwk for x in c); L = min(x["low"] for _, c in lastwk for x in c)
    lv += [dict(p=round(H, 2), name="LAST WEEK HIGH", tag="where to look", src="last week"), dict(p=round(L, 2), name="LAST WEEK LOW", tag="where to look", src="last week"),
           dict(p=a, name="LAST WEEK CLOSE", tag="anchor", src=str(prev_fri))]
lv += [dict(x) for x in EX.get("levels_extra", [])]
for l in lv: l["touch"] = touch(l["p"])
lv.sort(key=lambda x: -x["p"])

# pins (last 20 sessions)
pins = []
for f in hist[-20:]:
    d, c = cand(f); i = 0
    while i < len(c):
        hi, lo, j = c[i]["high"], c[i]["low"], i
        while j + 1 < len(c) and max(hi, c[j + 1]["high"]) - min(lo, c[j + 1]["low"]) <= 1.5:
            j += 1; hi = max(hi, c[j]["high"]); lo = min(lo, c[j]["low"])
        if j - i + 1 >= 45:
            t0 = dt.datetime.fromtimestamp(c[i]["time"], dt.timezone.utc) - dt.timedelta(hours=8)
            pins.append(dict(d=d, lo=round(lo, 2), hi=round(hi, 2), mins=j - i + 1, at=t0.strftime("%-H:%M"))); i = j + 1
        else: i += 1
# merge overlapping pins into zones
pins.sort(key=lambda p: p["lo"]); zones = []
for p in pins:
    if zones and p["lo"] <= zones[-1]["hi"]:
        z = zones[-1]; z["hi"] = max(z["hi"], p["hi"]); z["mins"] += p["mins"]; z["n"] += 1; z["dates"].add(p["d"])
    else: zones.append(dict(lo=p["lo"], hi=p["hi"], mins=p["mins"], n=1, dates={p["d"]}))
Z = []
for z in sorted(zones, key=lambda z: -z["hi"]):
    if abs((z["lo"] + z["hi"]) / 2 - a) > 40: continue
    ds = sorted(z["dates"]); when = ", ".join(dt.date.fromisoformat(x).strftime("%b %-d") for x in ds) + (f" ({z['n']} pins)" if z["n"] > 1 else "")
    Z.append(dict(lo=z["lo"], hi=z["hi"], when=when, mins=z["mins"], touch=touch((z["lo"] + z["hi"]) / 2)))

# C1 morning size forecast for the first session (tested: 80% band held 48/54 and 15/19 mornings)
rows = []
for f in hist:
    d, c = cand(f)
    if len(c) < 100: continue
    m = [x for x in c if x["time"] - c[0]["time"] < 150 * 60]
    rows.append(dict(H=max(x["high"] for x in c), L=min(x["low"] for x in c), C=c[-1]["close"], morn=max(x["high"] for x in m) - min(x["low"] for x in m)))
lx = [math.log((rows[i]["H"] - rows[i]["L"]) / rows[i - 1]["C"]) for i in range(1, len(rows))]
fit = -0.5124 + 0.1098 * lx[-1] + 0.5308 * st.mean(lx[-5:]) + 0.2389 * st.mean(lx[-22:])
hm = 0.837 * rows[-1]["C"] * math.exp(fit); mr = [r["morn"] for r in rows]
bg = st.median(mr[-20:]) * (1.23 if mr[-1] > st.median(mr[-21:-1]) else 0.86); c1 = (hm + bg) / 2
c1d = dict(day=sess[0].strftime("%a %-m/%-d") if sess else "", size=round(c1, 2), b50=[round(c1 * .78, 2), round(c1 * 1.38, 2)], b80=[round(c1 * .6, 2), round(c1 * 1.73, 2)])

# backdrop from the latest Saturday report summary
bd = []
wr = sorted(glob.glob(os.path.join(M, "week_reports", "20*.json")))
if wr:
    W = json.load(open(wr[-1]))
    bd = [re.sub(r"\*\*", "", s) for s in W.get("summary", []) if re.match(r"\*\*(Backdrop|Options)", s)]
rg_ = o.get("regime", {})
if rg_: bd.append(f"Dealer map going in: {rg_.get('short', '')} · flip {rg_.get('flip')} · net GEX {rg_.get('net_gex', 0) / 1e9:+.2f}B — label only (gamma sign failed his own test).")

# you box
tr = J("my_trades_list.json"); P = {}
for t in tr:
    if t["date"] >= "2026-11-02": P[t["date"]] = P.get(t["date"], 0) + t["pnl"]
s0 = dt.date(2026, 11, 2); carry = 0; blk = None
for b in range(300):
    s = s0 + dt.timedelta(days=14 * b); e = s + dt.timedelta(days=11)
    if s > MON: break
    net = sum(val for k, val in P.items() if str(s) <= k <= str(e)); avail = carry + 120; left = avail - max(0, -net)
    blk = (s, e, net, avail, left); carry = max(0, left)
you = dict(budget=f"Loss budget block {blk[0]:%b %-d}–{blk[1]:%b %-d}: ${blk[3]:.0f} available, ${max(0, -blk[2]):.0f} used." + (" New block starts " + (blk[1] + dt.timedelta(days=3)).strftime("%a %b %-d") + " (+$120)." if blk[1] < MON + dt.timedelta(days=7) else ""),
           balance="Trading balance $1,600 (your number, Dec 19).",
           held=["2+ contracts made money overall — size works for you.", "Size right after PHASE 1 COMPLETE lost, and so did chasing after the move resolved.", "Sitting out after a big win would not have helped."],
           last_holiday=EX.get("last_holiday", ""), levels_slot="Your weekly levels: " + ("last set " + J("my_levels.json").get("weeks", [{}])[-1].get("week", "?") if isinstance(J("my_levels.json"), dict) and J("my_levels.json").get("weeks") else "add this week's on Sunday."))

src = {x["key"]: x for x in o.get("sources", [])}
ages = [["Open interest", src.get("oi", {}).get("as_of", "?") + (" (old)" if src.get("oi", {}).get("stale") else ""), bool(src.get("oi", {}).get("stale"))],
        ["VIX", src.get("vix", {}).get("as_of", "?"), False], ["Prices", src.get("prices", {}).get("as_of", "?"), False],
        ["Your levels", src.get("my_levels", {}).get("as_of", "?"), bool(src.get("my_levels", {}).get("stale"))], ["Releases", "Webull calendar, pulled " + dt.date.today().strftime("%a %b %-d"), False]]
out = dict(week=str(MON), label=f"{sess[0]:%b %-d} – {sess[-1]:%b %-d, %Y}" + (" (short week)" if N < 5 else ""), built=dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
           anchor=a, sessions=S, releases=EX.get("releases", []), earnings=EX.get("earnings", []), earnings_checked=EX.get("earnings_checked", []), earnings_next=EX.get("earnings_next", ""),
           size=size, cone=cone, range_odds=rodds, range_q={k: round(x * wk1, 1) for k, x in OD["all"]["range_q"].items()}, levels=lv, pins=Z,
           pins_note="Where QQQ sat in a $1.50 box for 45+ minutes in the last 20 sessions. Tested Jul–Dec: old pins stalled price 84% of touches vs 80% for shifted copies — only Oct–Dec showed a gap (80% vs 67%), Jul–Sep none (85% vs 86%). Not proven: 'where price sat before', not 'will stall'.",
           c1=c1d, odds_note="From 258 real weeks (Dec 2021–Nov 2026): how far QQQ went vs the VIX-implied move. Bracket = the two halves (2022–24 vs 2025–26). Not adjusted for holiday weeks. Cone is centered on Friday's close (no direction).",
           backdrop=bd, you=you, ages=ages,
           not_included="Left out on purpose (no evidence): fund-positioning estimates, buyback windows, seasonality/Santa rally, VVIX, vendor 'magic levels', leverage gauge, put/call, vanna/charm, event-day multiples.")
od = os.path.join(M, "week_ahead"); os.makedirs(od, exist_ok=True)
json.dump(out, open(os.path.join(od, f"{MON}.json"), "w"), indent=1)
ip = os.path.join(od, "index.json"); I = json.load(open(ip)) if os.path.exists(ip) else {"weeks": []}
I["weeks"] = sorted({w["week"]: w for w in I["weeks"] + [dict(week=str(MON), label=out["label"])]}.values(), key=lambda w: w["week"], reverse=True)
json.dump(I, open(ip, "w"), indent=1)
print(json.dumps(dict(sessions=N, half=[str(h) for h in half], anchor=a, wk1=round(wk1, 2), wkrange=size["wkrange"], c1=c1d, levels=len(lv), pins=len(Z), releases=len(out["releases"]))))
