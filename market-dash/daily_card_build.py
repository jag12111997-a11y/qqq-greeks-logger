"""Daily stats card (Dec 22, user: "I want my daily stats to look like this in the journal ... just for today and then from here on out").
Writes daily_card.json: {date: {axes:{...0-10}, avg:{...0-10 over the 20 prior days}, curve:[[t1 secs PT, cum $],...], n, wins, pnl, low:[t,$]}}
Shown on Journal -> Daily Log cards from SHOW_FROM on. Inputs: journal_fills.json (+ QQQ 1-min bars via journal_score.qqq_bars).
Axes (their words):
  wins    Wins cashed   - $ of winning trades vs their typical good-day win ($242 = median biggest win on +$100 days, Dec 22)
  move    With the move - share of contracts where QQQ went the trade's way in the 10 min after entry
  disc    Discount buys - share of contracts bought after QQQ moved AGAINST the option in the 3 min before (cheaper, not chasing)
  cash    Cash tries    - share of the day's premium spent after 7:00 (half kept for after 7:00 = 10)
  time    Timeline      - share of contracts out by 9:00 (their 6:30-9 timeline)
  timing  Timing        - (Dec 22 add) entry vs the best QQQ price in the 5 min around it (calls near the dip, puts near the pop)
  size    Sizing        - share of entries at <= 2 contracts and not an add to a loser
  defense Defense       - share of losing trades cut at <= 0.20 per contract (no losers = 10)
"""
import json, os
MD = os.path.dirname(os.path.abspath(__file__)); os.chdir(MD)
from journal_score import qqq_bars
SHOW_FROM = "2026-12-22"
GOOD_WIN = 242.0
load = lambda p, d: json.load(open(p)) if os.path.exists(p) else d

def adds(f, F):   # Sizing: an add to a loser = same side+strike already open (bought earlier, not yet out) at a higher price
    return any(g is not f and g["side"] == f["side"] and g["strike"] == f["strike"] and g["t0"] < f["t0"] < (g.get("t1") or 1e9) and g["buy"] > f["buy"] for g in F)

def day_card(date, fills):
    F = [f for f in fills if f.get("ct") and f.get("t0") is not None]
    if not F:
        return None
    ct = sum(f["ct"] for f in F)
    bars = qqq_bars(date)
    def px(m):
        for k in (m, m - 1, m + 1):
            if k in bars:
                return bars[k][1]
    move = disc = seen = tim = tseen = 0
    for f in F:
        m0 = int((f["t0"] - 23400) // 60); w = [v for k in range(m0 - 2, m0 + 3) if k in bars for v in bars[k]]
        e0 = px(m0)
        if w and e0 is not None and max(w) - min(w) > 0.01:   # Timing: entry vs the best price in the 5 min around it
            sc = (max(w) - e0) / (max(w) - min(w)) if f["side"] == "C" else (e0 - min(w)) / (max(w) - min(w))
            tim += sc * f["ct"]; tseen += f["ct"]
        m = int((f["t0"] - 23400) // 60); sgn = 1 if f["side"] == "C" else -1
        a, b, c = px(m - 3), px(m), px(m + 10)
        if a is None or b is None or c is None:
            continue
        seen += f["ct"]
        move += f["ct"] if (c - b) * sgn > 0 else 0
        disc += f["ct"] if (b - a) * sgn < 0 else 0
    prem = sum(f["buy"] * f["ct"] for f in F); late = sum(f["buy"] * f["ct"] for f in F if f["t0"] >= 25200)
    win = sum(f["pnl"] for f in F if f["pnl"] > 0)
    L = [f for f in F if f["pnl"] < 0 and f.get("sell") is not None]
    r1 = lambda x: round(max(0, min(10, x)), 1)
    ax = {"wins": r1(win / GOOD_WIN * 10),
          "move": r1(move / seen * 10) if seen else None,
          "disc": r1(disc / seen * 10) if seen else None,
          "cash": r1(late / prem * 20) if prem else None,
          "timing": r1(tim / tseen * 10) if tseen else None,
          "size": r1(sum(1 for f in F if f["ct"] <= 2 and not adds(f, F)) / len(F) * 10),
          "defense": r1(sum(1 for f in L if f["buy"] - f["sell"] <= 0.2001) / len(L) * 10) if L else 10.0,
          "time": r1(sum(f["ct"] for f in F if f.get("t1") is not None and f["t1"] <= 32400) / ct * 10)}
    cur, cum = [], 0.0
    for f in sorted(F, key=lambda f: f.get("t1") or f["t0"]):
        cum += f["pnl"]; t = f.get("t1") or f["t0"]
        if cur and cur[-1][0] == t:   # exits in the same second = one point (no fake low)
            cur[-1][1] = round(cum, 2)
        else:
            cur.append([t, round(cum, 2)])
    lo = min(cur, key=lambda p: p[1])
    return {"axes": ax, "curve": cur, "n": len(F), "wins": sum(f["pnl"] > 0 for f in F), "pnl": round(cum, 2), "low": lo}

J = load("journal_fills.json", {})
cards = {}
for d in sorted(J):
    c = day_card(d, J[d].get("fills", []))
    if c:
        cards[d] = c
out = {}
ds = sorted(cards)
for i, d in enumerate(ds):
    if d < SHOW_FROM:
        continue
    prev = [cards[x]["axes"] for x in ds[max(0, i - 20):i]]
    avg = {k: (round(sum(p[k] for p in prev if p[k] is not None) / max(1, sum(p[k] is not None for p in prev)), 1) if prev else None) for k in cards[d]["axes"]}
    out[d] = dict(cards[d], avg=avg)
json.dump(out, open("daily_card.json", "w"), separators=(",", ":"))
print("daily_card.json:", ", ".join(f"{d} {v['axes']}" for d, v in out.items()))
