#!/usr/bin/env python3
"""Build market-dash/week_reports/<monday>.json (+ copy the .md) for the WEEK tab.
Usage: week_report_build.py <repo_root> <report.md> <any date in the week YYYY-MM-DD>
Numbers come from site files where possible; bot rows, GEX rows and watchlist moves are read from the
checked report's tables (by row label), so the page always matches the written report."""
import json, sys, os, re, datetime as dt, shutil

R, MD, DAY = sys.argv[1], sys.argv[2], dt.date.fromisoformat(sys.argv[3])
M = os.path.join(R, "market-dash")
mon = DAY - dt.timedelta(days=DAY.weekday())
sys.path.insert(0, M)
try:
    import market_calendar as MC
    W = [str(mon + dt.timedelta(days=i)) for i in range(5) if MC.is_session(mon + dt.timedelta(days=i))]
    HALFW = {d for d in W if MC.is_early_close(dt.date.fromisoformat(d))}
except Exception:
    W = [str(mon + dt.timedelta(days=i)) for i in range(5)]; HALFW = set()
WD = [dt.date.fromisoformat(d).strftime("%a") for d in W]
md = open(MD, encoding="utf-8").read()
J = lambda n: json.load(open(os.path.join(M, n)))

# --- your P&L per day (site trade list) ---
trades = J("my_trades_list.json")
pnl = [round(sum(t["pnl"] for t in trades if t["date"] == d)) for d in W]
entries = [sum(1 for t in trades if t["date"] == d) for d in W]
traded = [any(t["date"] == d for t in trades) for d in W]

# --- QQQ per day: OHLC + bands (outlook grades), morning range from 1-min candles ---
gs = {s.get("date"): s for s in J("outlook_grades.json").get("sessions", []) if isinstance(s, dict)}
qqq = []
for d in W:
    s = gs.get(d)
    hp = os.path.join(M, "history", d + ".json")
    mr = None
    if os.path.exists(hp):
        cs = json.load(open(hp)).get("candles", [])
        if cs:
            t0 = cs[0]["time"]  # 9:30 ET bar
            mm = [c for c in cs if t0 <= c["time"] < t0 + 150 * 60]
            if mm: mr = round(max(c["high"] for c in mm) - min(c["low"] for c in mm), 2)
    if s:
        qqq.append(dict(d=d, prev=s.get("prior_close") or (s.get("anchor") if isinstance(s.get("anchor"), (int, float)) else None), o=s["open"], h=s["high"], l=s["low"], c=s["close"],
                        b68=s.get("band68"), b95=s.get("band95"), morning=mr))
    else:
        qqq.append(dict(d=d, missing=True))

# --- table rows from the report, by label ---
def row(label_re):
    hdr = None
    for ln in md.splitlines():
        if not ln.startswith("|"): hdr = None; continue
        cells = [c.strip() for c in ln.strip().strip("|").split("|")]
        if hdr is None:
            hdr = [re.sub(r"[*]", "", c) for c in cells]; continue
        if re.search(label_re, re.sub(r"\*", "", cells[0]), re.I):
            idx = {}
            for j, h in enumerate(hdr):
                m = re.match(r"(Mon|Tue|Wed|Thu|Fri)\b", h)
                if m and m.group(1) not in idx: idx[m.group(1)] = j
                if re.match(r"Week", h) and "Week" not in idx: idx["Week"] = j
            out = [cells[idx[w]] if w in idx and idx[w] < len(cells) else "" for w in WD]
            wk = cells[idx["Week"]] if "Week" in idx and idx["Week"] < len(cells) else ""
            return out + [wk]
    return None
def money(c):
    m = re.search(r"([+−-])\$([\d,]+(?:\.\d+)?)\s*([BM])?", c.replace("*", ""))
    if not m: return 0.0
    v = float(m.group(2).replace(",", "")) * (-1 if m.group(1) in "−-" else 1)
    return v / 1000 if m.group(3) == "M" else v

bots = []
for lab, rx in (("v11 (new bot)", r"^v11"), ("Big fish", r"^Big-fish"), ("Card v9.2", r"^Card v9\.2"),
                ("Volume layer", r"^Volume layer"), ("Random entries", r"^Random entries")):
    r = row(rx)
    if r: bots.append(dict(name=lab, days=[money(c) for c in r[:len(W)]], week=money(r[len(W)]) if r[len(W)] else sum(money(c) for c in r[:len(W)])))
gex = {}
for lab, rx in (("all", r"^Net GEX, 6:25"), ("zero", r"^0DTE net GEX")):
    r = row(rx)
    if r: gex[lab] = [money(c) for c in r[:len(W)]]

# --- watchlist movers (Mon–Thu %) from the report tables ---
mv = {}
for ln in md.splitlines():
    m = re.match(r"\|\s*\**([A-Z0-9.^-]{1,12})\**\s*\|\s*[\d,.]+\s*\|\s*([+−-][\d.]+)%\s*\|\s*\w+\s*\|\s*([+−-][\d.]+)%", ln)
    if m:
        mv[m.group(1)] = float(m.group(3).replace("−", "-"))
movers = sorted(mv.items(), key=lambda kv: kv[1])
movers = dict(up=[[k, v] for k, v in movers[::-1][:8]], down=[[k, v] for k, v in movers[:8]])

# --- summary bullets ---
summ = []
m = re.search(r"## The week in short\s*\n(.*?)\n---", md, re.S)
if m: summ = [re.sub(r"^- ", "", l).strip() for l in m.group(1).splitlines() if l.startswith("- ")]

# --- visuals: intraday 5-min candles + VWAP, morning splits, walls, pins, trades, watchlist heat ---
def ptmin(et):  # "HH:MM:SS" ET -> minutes after 6:30 PT
    h, m = map(int, et.split(":")[:2]); return h * 60 + m - 570
intraday = {}
for d in W:
    hp = os.path.join(M, "history", d + ".json")
    if not os.path.exists(hp): continue
    cs = json.load(open(hp)).get("candles", [])[:390]
    if cs and d in HALFW: cs = [c for c in cs if c["time"] - cs[0]["time"] < 210 * 60]
    if not cs: continue
    t0 = cs[0]["time"]; bars5 = []; pv = vv = 0; vw = []
    for c in cs:
        tp = (c["high"] + c["low"] + c["close"]) / 3; pv += tp * c.get("volume", 0); vv += c.get("volume", 0)
        vw.append(pv / vv if vv else tp)
    for i in range(0, len(cs), 5):
        g = cs[i:i + 5]
        bars5.append([round((g[0]["time"] - t0) / 60), g[0]["open"], max(x["high"] for x in g), min(x["low"] for x in g), g[-1]["close"], round(vw[i + len(g) - 1], 2)])
    def rng(a, b):
        g = [c for c in cs if a * 60 <= c["time"] - t0 < b * 60]
        return round(max(x["high"] for x in g) - min(x["low"] for x in g), 2) if g else None
    s = gs.get(d) or {}
    walls = [dict(p=l["price"], name=l.get("short", l.get("kind", "")), res=l.get("result", "")) for l in (s.get("lines") or []) if "wall" in str(l.get("kind", ""))]
    tr = [dict(t=ptmin(t["tin"]), x=ptmin(t["tout"]) if t.get("tout") else None, side=t["side"], k=t["strike"], ct=t["ct"], pnl=t["pnl"], paid=t["paid"], sold=t["sold"]) for t in trades if t["date"] == d and t.get("tin")]
    intraday[d] = dict(bars=bars5, splits=[rng(0, 30), rng(30, 90), rng(90, 150), rng(150, 390)], walls=walls, trades=tr)
HALF = {"2026-11-27", "2026-12-24", "2027-11-26", "2027-12-24"} | HALFW
# pins: 45+ min inside a $1.50 box, last 20 sessions up to Friday
pins = []
hist = sorted(f[:10] for f in os.listdir(os.path.join(M, "history")) if re.match(r"\d{4}-\d{2}-\d{2}\.json$", f) and f[:10] <= W[-1])[-20:]
for d in hist:
    cs = json.load(open(os.path.join(M, "history", d + ".json"))).get("candles", [])[:390]; i = 0
    if cs and d in HALF: cs = [c for c in cs if c["time"] - cs[0]["time"] < 210 * 60]
    while i < len(cs):
        hi, lo, j = cs[i]["high"], cs[i]["low"], i
        while j + 1 < len(cs) and max(hi, cs[j + 1]["high"]) - min(lo, cs[j + 1]["low"]) <= 1.5:
            j += 1; hi = max(hi, cs[j]["high"]); lo = min(lo, cs[j]["low"])
        if j - i + 1 >= 45: pins.append(dict(d=d, lo=round(lo, 2), hi=round(hi, 2), mins=j - i + 1)); i = j + 1
        else: i += 1
# watchlist heat: per list, tickers with week-so-far %
heat = []; cur = None
for ln in md.splitlines():
    h = re.match(r"###\s+[\d.]+\s+List\s+(.+)", ln)
    if h: cur = dict(name=h.group(1).strip(), rows=[]); heat.append(cur); continue
    if ln.startswith("## ") or ln.startswith("# "): cur = None
    m = re.match(r"\|\s*\**([A-Z0-9.^-]{1,12})\**\s*\|\s*[\d,.]+\s*\|\s*([+−-][\d.]+)%\s*\|\s*\w+\s*\|\s*([+−-][\d.]+)%", ln)
    if cur is not None and m: cur["rows"].append([m.group(1), float(m.group(3).replace("−", "-"))])
heat = [h for h in heat if h["rows"]]
plan = [dict(d=q["d"], in68=(gs.get(q["d"]) or {}).get("close_in68"), in95=(gs.get(q["d"]) or {}).get("close_in95")) for q in qqq]
last = dt.date.fromisoformat(W[-1]) if W else mon + dt.timedelta(days=4)
out = dict(week=str(mon), label=f"{mon:%b %-d} – {last:%b %-d, %Y}" + (f" ({len(W)} sessions)" if len(W) < 5 else ""), half_days=sorted(HALFW), weekdays=WD,
           built_utc=dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%MZ"), days=W,
           you=dict(pnl=pnl, entries=entries, traded=traded, week=sum(pnl)),
           qqq=qqq, bots=bots, gex_b=gex, movers=movers, summary=summ, md=f"week_reports/{mon}.md", intraday=intraday, pins=pins, heat=heat, plan=plan)
od = os.path.join(M, "week_reports"); os.makedirs(od, exist_ok=True)
json.dump(out, open(os.path.join(od, f"{mon}.json"), "w"), indent=1)
shutil.copy(MD, os.path.join(od, f"{mon}.md"))
idx_p = os.path.join(od, "index.json")
idx = json.load(open(idx_p)) if os.path.exists(idx_p) else {"weeks": []}
idx["weeks"] = sorted({w["week"]: w for w in idx["weeks"] + [dict(week=str(mon), label=out["label"])]}.values(), key=lambda w: w["week"], reverse=True)
json.dump(idx, open(idx_p, "w"), indent=1)
print(json.dumps(dict(pnl=pnl, morning=[q.get("morning") for q in qqq], bots=[(b["name"], b["week"]) for b in bots], gex=gex, movers_n=len(mv), summary_n=len(summ))))
