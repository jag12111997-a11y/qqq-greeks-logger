"""Daily stats card (Dec 22, user: "I want my daily stats to look like this in the journal ... just for today and then from here on out").
Writes daily_card.json: {date: {axes:{...0-10}, avg:{...0-10 over the 20 prior days}, curve:[[t1 secs PT, cum $],...], n, wins, pnl, low:[t,$]}}
Shown on Journal -> Daily Log cards from SHOW_FROM on. Inputs: journal_fills.json (+ QQQ 1-min bars via journal_score.qqq_bars).
Axes (his words):
  wins    Wins cashed   - $ of winning trades vs his typical good-day win ($242 = median biggest win on +$100 days, Dec 22)
  move    With the move - share of contracts where QQQ went the trade's way in the 10 min after entry
  disc    Discount buys - share of contracts bought after QQQ moved AGAINST the option in the 3 min before (cheaper, not chasing)
  cash    Cash tries    - share of the day's premium spent after 7:00 (half kept for after 7:00 = 10)
  time    Timeline      - share of contracts out by 9:00 (his 6:30-9 timeline)
"""
import json, os
MD = os.path.dirname(os.path.abspath(__file__)); os.chdir(MD)
from journal_score import qqq_bars
SHOW_FROM = "2026-12-22"
GOOD_WIN = 242.0
load = lambda p, d: json.load(open(p)) if os.path.exists(p) else d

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
    move = disc = seen = 0
    for f in F:
        m = int((f["t0"] - 23400) // 60); sgn = 1 if f["side"] == "C" else -1
        a, b, c = px(m - 3), px(m), px(m + 10)
        if a is None or b is None or c is None:
            continue
        seen += f["ct"]
        move += f["ct"] if (c - b) * sgn > 0 else 0
        disc += f["ct"] if (b - a) * sgn < 0 else 0
    prem = sum(f["buy"] * f["ct"] for f in F); late = sum(f["buy"] * f["ct"] for f in F if f["t0"] >= 25200)
    win = sum(f["pnl"] for f in F if f["pnl"] > 0)
    r1 = lambda x: round(max(0, min(10, x)), 1)
    ax = {"wins": r1(win / GOOD_WIN * 10),
          "move": r1(move / seen * 10) if seen else None,
          "disc": r1(disc / seen * 10) if seen else None,
          "cash": r1(late / prem * 20) if prem else None,
          "time": r1(sum(f["ct"] for f in F if f.get("t1") is not None and f["t1"] <= 32400) / ct * 10)}
    cur, cum = [], 0.0
    for f in sorted(F, key=lambda f: f.get("t1") or f["t0"]):
        cum += f["pnl"]; cur.append([f.get("t1") or f["t0"], round(cum, 2)])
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
