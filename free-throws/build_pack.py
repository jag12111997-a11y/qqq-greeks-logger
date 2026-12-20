#!/usr/bin/env python3
"""Free Throws data pack. Reads the logger's 0DTE option chain (data/<date>/{am,pm}/qqq_greeks_{calls,puts}_<date>_*.csv)
and SIP 1-min QQQ candles (market-dash/history/<date>.json); writes free-throws/days/<id>.json + free-throws/pool.json.
Ids are random-looking hashes (no dates in names). Usage: python3 free-throws/build_pack.py  (run from the repo root)."""
import csv, json, os, glob, hashlib, base64, datetime as dt
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "free-throws"); DAYS = os.path.join(OUT, "days")
PT = ZoneInfo("America/Los_Angeles"); UTC = dt.timezone.utc
FIRST = "2026-10-08"                                   # every-minute snapshots from 6:25 PT start here
SKIP = {"2026-11-26", "2026-11-27", "2026-12-02"}      # holiday / half day with no morning / no morning
LATE = {"2026-11-19": 62}                              # quotes frozen before 7:32 PT -> first good minute (after 6:30)
HELD = {"2026-12-04", "2026-11-23", "2026-12-15", "2026-12-17", "2026-12-10", "2026-12-03", "2026-11-13", "2026-12-01"}  # his 8 big money days
SALT = "free-throws-v1"

def mins(ts):  # "YYYY-MM-DD HH:MM:SS" UTC -> minutes after 6:30 PT that day
    t = dt.datetime.strptime(ts[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=UTC).astimezone(PT)
    return t.hour * 60 + t.minute - 390

def load_chain(d):
    q = {}  # minute -> {strike: [cb, ca, pb, pa]} in cents
    for side, j in (("calls", 0), ("puts", 2)):
        for half in ("am", "pm"):
            p = os.path.join(ROOT, "data", d, half, f"qqq_greeks_{side}_{d}_{half}.csv")
            if not os.path.exists(p): continue
            for r in csv.DictReader(open(p)):
                if r.get("expiration") != d: continue
                try: b, a = float(r["bid"] or 0), float(r["ask"] or 0); k = float(r["strike"])
                except ValueError: continue
                m = mins(r["run_time"])
                if m < -5 or m > 390 or a <= 0: continue
                cell = q.setdefault(m, {}).setdefault(k, [-1, -1, -1, -1])
                cell[j], cell[j + 1] = round(b * 100), round(a * 100)
    return q

def candles(d):
    p = os.path.join(ROOT, "market-dash", "history", d + ".json")
    if not os.path.exists(p): return []
    return json.load(open(p)).get("candles", [])[:390]

days = sorted(os.path.basename(x) for x in glob.glob(os.path.join(ROOT, "data", "20*")) if os.path.basename(x) >= FIRST)
hist = sorted(os.path.basename(x)[:10] for x in glob.glob(os.path.join(ROOT, "market-dash", "history", "20*.json")))
os.makedirs(DAYS, exist_ok=True)
pool = []
for d in days:
    if d in SKIP: continue
    cs = candles(d)
    if len(cs) < 150: continue
    q = load_chain(d)
    if sum(1 for m in q if 0 <= m < 150) < 140: continue
    prev = [h for h in hist if h < d]
    pc = [c for h in prev[-4:] for c in candles(h)][-1300:]   # ~3.3 sessions: warms up SMA 600 on 2-min bars
    t0 = cs[0]["time"]
    bars = [[round((c["time"] - t0) / 60), c["open"], c["high"], c["low"], c["close"], c.get("volume", 0)] for c in cs]
    strikes = sorted({k for m in q for k in q[m]})
    kidx = {k: i for i, k in enumerate(strikes)}
    Q = {}
    last = None
    for m in range(-5, max(q) + 1 if q else 0):
        row = q.get(m) or last          # carry the last snapshot over a missing minute
        if row is None: continue
        last = row
        ks = sorted(row); i0 = kidx[ks[0]]; n = kidx[ks[-1]] - i0 + 1
        arr = [[-1, -1, -1, -1] for _ in range(n)]
        for k, v in row.items(): arr[kidx[k] - i0] = v
        Q[m] = [i0] + [x for v in arr for x in v]
    first_ok = LATE.get(d, 0)
    blocks = [b for b, (s, e) in {"630": (0, 30), "700": (30, 90), "800": (90, 150)}.items() if s >= first_ok and all(m in Q for m in range(s, e))]
    if not blocks: continue
    did = hashlib.sha1((SALT + d).encode()).hexdigest()[:10]
    end = max(Q)
    rec = dict(id=did, k=strikes, q=Q, bars=bars, prev=[[c["open"], c["high"], c["low"], c["close"], c.get("volume", 0)] for c in pc],
               end=end, first_ok=first_ok, r=base64.b64encode(d.encode()).decode())
    json.dump(rec, open(os.path.join(DAYS, did + ".json"), "w"), separators=(",", ":"))
    pool.append(dict(id=did, blocks=blocks, held=d in HELD, end=end))
json.dump(dict(built=dt.datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC"), days=pool), open(os.path.join(OUT, "pool.json"), "w"), separators=(",", ":"))
print("days", len(pool), "held", sum(p["held"] for p in pool), {b: sum(b in p["blocks"] and not p["held"] for p in pool) for b in ("630", "700", "800")})
