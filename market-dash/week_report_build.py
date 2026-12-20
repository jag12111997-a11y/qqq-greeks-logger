#!/usr/bin/env python3
"""Build market-dash/week_reports/<monday>.json (+ copy the .md) for the WEEK tab.
Usage: week_report_build.py <repo_root> <report.md> <any date in the week YYYY-MM-DD>
Numbers come from site files where possible; bot rows, GEX rows and watchlist moves are read from the
checked report's tables (by row label), so the page always matches the written report."""
import json, sys, os, re, datetime as dt, shutil

R, MD, DAY = sys.argv[1], sys.argv[2], dt.date.fromisoformat(sys.argv[3])
M = os.path.join(R, "market-dash")
mon = DAY - dt.timedelta(days=DAY.weekday())
W = [str(mon + dt.timedelta(days=i)) for i in range(5)]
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
    for ln in md.splitlines():
        if ln.startswith("|"):
            cells = [c.strip() for c in ln.strip().strip("|").split("|")]
            if re.search(label_re, re.sub(r"\*", "", cells[0]), re.I):
                return cells[1:]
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
    if r: bots.append(dict(name=lab, days=[money(c) for c in r[:5]], week=money(r[5])))
gex = {}
for lab, rx in (("all", r"^Net GEX, 6:25"), ("zero", r"^0DTE net GEX")):
    r = row(rx)
    if r: gex[lab] = [money(c) for c in r[:5]]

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

out = dict(week=str(mon), label=f"{mon:%b %-d} – {(mon + dt.timedelta(days=4)):%b %-d, %Y}",
           built_utc=dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%MZ"), days=W,
           you=dict(pnl=pnl, entries=entries, traded=traded, week=sum(pnl)),
           qqq=qqq, bots=bots, gex_b=gex, movers=movers, summary=summ, md=f"week_reports/{mon}.md")
od = os.path.join(M, "week_reports"); os.makedirs(od, exist_ok=True)
json.dump(out, open(os.path.join(od, f"{mon}.json"), "w"), indent=1)
shutil.copy(MD, os.path.join(od, f"{mon}.md"))
idx_p = os.path.join(od, "index.json")
idx = json.load(open(idx_p)) if os.path.exists(idx_p) else {"weeks": []}
idx["weeks"] = sorted({w["week"]: w for w in idx["weeks"] + [dict(week=str(mon), label=out["label"])]}.values(), key=lambda w: w["week"], reverse=True)
json.dump(idx, open(idx_p, "w"), indent=1)
print(json.dumps(dict(pnl=pnl, morning=[q.get("morning") for q in qqq], bots=[(b["name"], b["week"]) for b in bots], gex=gex, movers_n=len(mv), summary_n=len(summ))))
