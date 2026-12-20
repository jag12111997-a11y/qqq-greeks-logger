"""Do earlier pin zones (45+ min inside $1.50) stall price more than random zones? 113 days Jul-Dec 2026, 1-min SIP.
Touch = first minute the bar overlaps the zone (coming from outside). Stall = in the next 30 min price does NOT break out
of the zone by >$1.00 on the far side (i.e. it rejects or stays). Random baseline: same-width zones at the same distance
from the open but on the other side / shifted by +/-$3, $5 (shifted copies), same days."""
import json, glob, os, random, statistics as st
H = "/tmp/claude-0/-home-claude/24e8a154-e7be-532a-a3dc-000168577119/scratchpad/datarepo/market-dash/history"
HALF = {"2026-11-27"}
days = []
for f in sorted(glob.glob(H + "/20*.json")):
    d = os.path.basename(f)[:10]; c = json.load(open(f)).get("candles", [])[:390]
    if d in HALF and c: c = [x for x in c if x["time"] - c[0]["time"] < 210 * 60]
    if len(c) > 100: days.append((d, c))
def pins_of(c):
    out = []; i = 0
    while i < len(c):
        hi, lo, j = c[i]["high"], c[i]["low"], i
        while j + 1 < len(c) and max(hi, c[j+1]["high"]) - min(lo, c[j+1]["low"]) <= 1.5:
            j += 1; hi = max(hi, c[j]["high"]); lo = min(lo, c[j]["low"])
        if j - i + 1 >= 45: out.append((lo, hi)); i = j + 1
        else: i += 1
    return out
def test(c, lo, hi):
    # need price to start outside the zone
    if c[0]["low"] <= hi and c[0]["high"] >= lo: return None
    above = c[0]["low"] > hi
    for k in range(1, len(c)):
        if c[k]["low"] <= hi and c[k]["high"] >= lo:
            nxt = c[k:k+31]
            if len(nxt) < 31: return None
            if above: broke = min(x["low"] for x in nxt) < lo - 1.0
            else: broke = max(x["high"] for x in nxt) > hi + 1.0
            return (not broke, k)
    return None
res = {"pin": [], "shift": []}; per = {"A": {"pin": [], "shift": []}, "B": {"pin": [], "shift": []}}
P = [pins_of(c) for _, c in days]
for i in range(20, len(days)):
    d, c = days[i]; era = "A" if d < "2026-10-01" else "B"
    zones = [z for j in range(i - 20, i) for z in P[j]]
    for lo, hi in zones:
        r = test(c, lo, hi)
        if r: res["pin"].append(r[0]); per[era]["pin"].append(r[0])
        for s in (-5, -3, 3, 5):
            r = test(c, lo + s, hi + s)
            if r: res["shift"].append(r[0]); per[era]["shift"].append(r[0])
f = lambda xs: f"{sum(xs)}/{len(xs)} = {sum(xs)/len(xs):.0%}" if xs else "n/a"
print("ALL  pin zones stalled", f(res["pin"]), "| shifted copies", f(res["shift"]))
for e in "AB": print(e, "Jul-Sep" if e == "A" else "Oct-Dec", "pin", f(per[e]["pin"]), "| shifted", f(per[e]["shift"]))
