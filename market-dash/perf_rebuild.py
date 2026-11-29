"""Nightly rebuild of the stale Trading Performance blocks (Nov 29, 2026).

Reads my_trades_list.json (+ history/<day>.json 1-min QQQ candles) and rewrites trading_performance_data.js
(window.PERF) with the SAME field names the page reads. Run from anywhere; prints the path when the file changed.

LEFT ALONE: equity, monthly, rules, alpha.chip, winrate totals (total/wins/losses/be/net_pnl/expectancy/by_type),
            and the meta.updated history text (one note is appended once).
REBUILT:    winrate.decisions / decision_wins, edges, heatmap, revenge, streaks, current_streak, max_win/loss_streak,
            r_dist, hold_time (same rules as perf_stats_build.py, Nov 20), and alpha.after_loss / strike / timing / hold.

Definitions (each one was checked against the old snapshots kept in git: Sep 30, Nov 6, Nov 12, Nov 13):
- Times: my_trades_list m / exit_m = minutes after 6:30 PT; tin / tout = broker clock (ET), used to the second.
  QQQ minute i = the 1-min candle that starts i minutes after 6:30 PT (9:30 ET).
- Decision = the page's rule (trading-performance.html _decisions / _sDecs): lots sorted by date+tin; a lot joins the
  previous decision if same day, side and strike and bought within 300 s of that decision's FIRST lot. Win = P&L > 0.
  (The old 239 / 185 counts came out 1-2 lower than this rule on the same lists; there are two 301-second gaps.)
- Lot (alpha only) = one CONTRACT, as the old alpha block counted (a 2-contract entry = 2 lots). This reproduced the
  old hold medians exactly. The rest of the page counts 1 per entry since Nov 20 (see UNIT below).
- alpha.hold: hold = (tout - tin) in minutes rounded to 0.1, sold lots only (expired lots left out); median of all,
  of winners (P&L > 0) and of losers (P&L < 0). Reproduced Sep 30 / Nov 6 / Nov 12 / Nov 13 exactly.
- alpha.after_loss: for each decision, the latest losing decision (P&L < 0) of the same day that closed (last tout)
  at or before this entry and no more than window_min = 15 min before it. None -> "rest". Otherwise "revenge" if the
  side flipped (flips) or same side with more contracts than that loser (sizeups); else "retry" (same read).
  retry.right_later of right_known: QQQ lots only; from the 1-min close of the entry minute, a later 1-min close within
  60 min was $1+ your way. Reproduced Sep 30 retry / revenge exactly and the flip counts at every snapshot; Nov n's
  are within a few (the old Nov pull had a few more contract rows than today's list).
- alpha.strike: QQQ lots only (XSP left out). Distance = strike - QQQ for calls, QQQ - strike for puts, QQQ = the
  middle of the entry minute's high/low (closest match to the old zones; the old price source isn't recorded).
  Zones: In the money (<0), $0-0.50, $0.50-1, $1-2, $2-3, over $3 out. dec = decisions with a lot in the zone,
  won = those decisions that made money. dead = the two zones flagged since Oct 5 ($0.50-1, $1-2); the old flag
  never moved, so it is kept as a fixed label, not recomputed.
- alpha.timing: same QQQ lots, same entry price. Adverse = the most QQQ went against you (low for calls, high for
  puts) over the 10 minutes after the entry minute, floored at 0; adverse_1plus = lots with $1+ against.
  close = lots under $1 out (incl. in the money); drifted = close lots whose distance + adverse reached $1+ out.
- rules: always [] in every saved version; no definition to rebuild, so it is left as is.
Output is deterministic: the only time in the data is meta.built_utc, and it changes only when something else does.
"""
import json, os, collections, statistics, datetime as dt

MD = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(MD)
F = os.path.join(MD, "trading_performance_data.js")
PRE = "window.PERF = "
NOTE = "Nov 29: stale blocks rebuilt nightly by perf_rebuild.py from my_trades_list.json"
UNIT = "entry"               # alpha lots: "contract" (old alpha definition) or "entry" (1 per entry, like the rest of the page)
WINDOW_MIN, RIGHT_MIN, ADV_MIN, DEC_SEC = 15, 60, 10, 300
DEAD = ("$0.50-1 out", "$1-2 out")
ZONES = ["In the money", "$0-0.50 out", "$0.50-1 out", "$1-2 out", "$2-3 out", "Over $3 out"]
R = lambda v: round(v + 0.0, 2)
sec = lambda s: sum(int(x) * k for x, k in zip(str(s).split(":"), (3600, 60, 1)))


def load_candles(days):
    try:
        from zoneinfo import ZoneInfo
        NY = ZoneInfo("America/New_York")
    except Exception:
        NY = None
    H = {}
    for d in days:
        try: C = json.load(open(os.path.join(MD, "history", d + ".json"))).get("candles") or []
        except Exception: continue
        if not C: continue
        if NY: o = int(dt.datetime.fromisoformat(d + "T09:30:00").replace(tzinfo=NY).timestamp())
        else: o = int(C[0]["time"])          # fallback: first candle = 6:30 PT
        H[d] = {(int(c["time"]) - o) // 60: c for c in C}
    return H


def stats_blocks(T):
    """Same rules as perf_stats_build.py (Nov 20): 1 per entry, win > +$0.50, loss < -$0.50."""
    win = lambda t: t["pnl"] > 0.5
    loss = lambda t: t["pnl"] < -0.5
    def hb(t):
        h = t["exit_m"] - t["m"]
        return "<5min" if h < 5 else "5-14min" if h < 15 else "15-29min" if h < 30 else "30-59min" if h < 60 else "60+min"
    HB = ["<5min", "5-14min", "15-29min", "30-59min", "60+min"]
    def sess(t):
        m = t["m"]
        return "pre" if m < 0 else "morning" if m < 90 else "midday" if m < 240 else "afternoon"
    dow = lambda t: dt.date.fromisoformat(t["date"]).strftime("%a")
    edges = []
    for side in ("call", "put"):
        for b in HB:
            L = [t for t in T if t["side"] == side and hb(t) == b]
            if L:
                gw = sum(t["pnl"] for t in L if t["pnl"] > 0); gl = sum(t["pnl"] for t in L if t["pnl"] < 0)
                edges.append({"option_type": side, "hold_bucket": b, "n": len(L), "wins": sum(map(win, L)),
                              "gross_win": R(gw), "gross_loss": R(gl), "pnl": R(gw + gl)})
    edges.sort(key=lambda e: -e["pnl"])
    heat = []
    for d in ("Mon", "Tue", "Wed", "Thu", "Fri"):
        for s in ("pre", "morning", "midday", "afternoon"):
            L = [t for t in T if dow(t) == d and sess(t) == s]
            if L: heat.append({"dow": d, "session": s, "n": len(L), "wins": sum(map(win, L)), "pnl": R(sum(t["pnl"] for t in L))})
    byday = collections.defaultdict(list)
    for t in T: byday[t["date"]].append(t)
    cat = {}
    for d, L in byday.items():
        for t in L:
            prev = [u for u in L if u is not t and loss(u) and 0 <= t["m"] - u["exit_m"] <= 15]
            cat[id(t)] = "revenge" if any(u["side"] != t["side"] or t["ct"] > u["ct"] for u in prev) else "normal"
    rev = []
    for c in ("normal", "revenge"):
        L = [t for t in T if cat[id(t)] == c]; p = sum(t["pnl"] for t in L)
        rev.append({"category": c, "n": len(L), "wins": sum(map(win, L)), "pnl": R(p), "avg_pnl": R(p / len(L)) if L else 0})
    seq = sorted(T, key=lambda t: (t["date"], t["exit_m"], t["m"]))
    iso = lambda t: t["date"] + "T" + t["tin"]
    runs, cur = [], None
    for t in seq:
        k = "win" if win(t) else "loss" if loss(t) else None
        if cur and k == cur["streak_type"]:
            cur["streak_len"] += 1; cur["ended"] = iso(t)
        else:
            if cur: runs.append(cur)
            cur = {"streak_type": k, "streak_len": 1, "started": iso(t), "ended": iso(t)} if k else None
    if cur: runs.append(cur)
    streaks = sorted([r for r in runs if r["streak_len"] >= 4], key=lambda r: -r["streak_len"])
    mw = max([r["streak_len"] for r in runs if r["streak_type"] == "win"] or [0])
    ml = max([r["streak_len"] for r in runs if r["streak_type"] == "loss"] or [0])
    BK = [("-$200 to -$100", -1e9, -100), ("-$100 to -$50", -100, -50), ("-$50 to $0", -50, 0), ("$0 to $50", 0, 50),
          ("$50 to $100", 50, 100), ("$100 to $200", 100, 200), ("$200 to $500", 200, 500), ("$500+", 500, 1e9)]
    rd = []
    for name, lo, hi in BK:
        L = [t for t in T if (lo < t["pnl"] <= hi if lo >= 0 else lo <= t["pnl"] < hi) or (hi == 0 and t["pnl"] == 0)]
        rd.append({"bucket": name, "n": len(L), "pnl": R(sum(t["pnl"] for t in L))})
    ht = []
    for b in HB:
        L = [t for t in T if hb(t) == b]
        if L:
            gw = sum(t["pnl"] for t in L if t["pnl"] > 0); gl = -sum(t["pnl"] for t in L if t["pnl"] < 0)
            ht.append({"hold_bucket": b, "n": len(L), "wins": sum(map(win, L)), "pnl": R(gw - gl), "avg_pnl": R((gw - gl) / len(L)),
                       "pf": R(gw / gl) if gl else None})
    out = dict(edges=edges, heatmap=heat, revenge=rev, streaks=streaks, max_win_streak=mw, max_loss_streak=ml, r_dist=rd, hold_time=ht)
    if runs: out["current_streak"] = {"streak_type": runs[-1]["streak_type"], "streak_len": runs[-1]["streak_len"]}
    return out


def decisions(T):
    D = []
    for t in sorted(T, key=lambda t: t["date"] + t["tin"]):
        g = D[-1] if D else None
        if g and g["date"] == t["date"] and g["side"] == t["side"] and g["strike"] == t["strike"] and sec(t["tin"]) - g["t0"] <= DEC_SEC:
            g["lots"].append(t)
        else:
            D.append({"date": t["date"], "side": t["side"], "strike": t["strike"], "t0": sec(t["tin"]), "lots": [t]})
    for g in D:
        g["pnl"] = sum(t["pnl"] for t in g["lots"]); g["t1"] = max(sec(t["tout"]) for t in g["lots"])
        g["ct"] = sum(int(t.get("ct") or 1) for t in g["lots"]); g["m"] = g["lots"][0]["m"]
        g["qqq"] = not any(t.get("sym") for t in g["lots"])
    return D


def nlots(t): return int(t.get("ct") or 1) if UNIT == "contract" else 1


def quart(a, p):
    a = sorted(a); k = (len(a) - 1) * p; f = int(k); c = min(f + 1, len(a) - 1)
    return a[f] + (a[c] - a[f]) * (k - f)


def alpha_blocks(T, D, H):
    # hold
    S = [(round((sec(t["tout"]) - sec(t["tin"])) / 60, 1), t["pnl"]) for t in T if t.get("why") != "expired" for _ in range(nlots(t))]
    med = lambda a: round(statistics.median(a), 2) if a else None
    hold = {"median": med([h for h, p in S]), "median_win": med([h for h, p in S if p > 0]),
            "median_loss": med([h for h, p in S if p < 0]), "n": len(S)}
    # after a loss
    sg = lambda side: 1 if side == "call" else -1
    AL = {"retry": dict(n=0, lots=0, won=0, pnl=0.0, right_later=0, right_known=0),
          "revenge": dict(n=0, lots=0, won=0, pnl=0.0, flips=0, sizeups=0), "rest": dict(n=0, lots=0, won=0, pnl=0.0)}
    for i, d in enumerate(D):
        prev = [u for u in D[:i] if u["date"] == d["date"] and u["pnl"] < 0 and u["t1"] <= d["t0"] and d["t0"] - u["t1"] <= WINDOW_MIN * 60]
        k = "rest"
        if prev:
            u = max(prev, key=lambda u: u["t1"])
            if d["side"] != u["side"]: k = "revenge"; AL[k]["flips"] += 1
            elif d["ct"] > u["ct"]: k = "revenge"; AL[k]["sizeups"] += 1
            else:
                k = "retry"; M = H.get(d["date"]); i0 = int(d["m"])
                if d["qqq"] and M and i0 in M:
                    e = float(M[i0]["close"]); s = sg(d["side"])
                    AL[k]["right_known"] += 1
                    AL[k]["right_later"] += any(s * (float(M[j]["close"]) - e) >= 1 for j in range(i0 + 1, i0 + 1 + RIGHT_MIN) if j in M)
        o = AL[k]; o["n"] += 1; o["lots"] += sum(nlots(t) for t in d["lots"]); o["won"] += d["pnl"] > 0; o["pnl"] += d["pnl"]
    for o in AL.values(): o["pnl"] = R(o["pnl"])
    after_loss = {"window_min": WINDOW_MIN, "retry": AL["retry"], "revenge": AL["revenge"], "rest": AL["rest"]}
    # strike zone + timing (QQQ lots only)
    did = {id(t): i for i, g in enumerate(D) for t in g["lots"]}
    Z = [dict(zone=z, lots=0, pnl=0.0, dec=set()) for z in ZONES]
    dist_all, adv_all, close_n, drifted, total = [], [], 0, 0, 0
    for t in T:
        if t.get("sym"): continue
        n = nlots(t); total += n
        M = H.get(t["date"]); i0 = int(t["m"])
        if not M or i0 not in M: continue
        c = M[i0]; e = (float(c["high"]) + float(c["low"])) / 2; s = sg(t["side"])
        x = (t["strike"] - e) * s
        a = max([0.0] + [(e - float(M[j]["low"])) if s > 0 else (float(M[j]["high"]) - e) for j in range(i0 + 1, i0 + 1 + ADV_MIN) if j in M])
        zi = 0 if x < 0 else 1 if x < 0.5 else 2 if x < 1 else 3 if x < 2 else 4 if x < 3 else 5
        z = Z[zi]; z["lots"] += n; z["pnl"] += t["pnl"]; z["dec"].add(did[id(t)])
        dist_all += [x] * n; adv_all += [a] * n
        if x < 1: close_n += n; drifted += n if x + a >= 1 else 0
    zones = [{"zone": z["zone"], "lots": z["lots"], "pnl": R(z["pnl"]), "dec": len(z["dec"]),
              "won": sum(1 for i in z["dec"] if D[i]["pnl"] > 0), "dead": z["zone"] in DEAD} for z in Z]
    strike = {"median": R(statistics.median(dist_all)) if dist_all else 0, "q1": R(quart(dist_all, .25)) if dist_all else 0,
              "q3": R(quart(dist_all, .75)) if dist_all else 0, "zones": zones, "covered": len(dist_all), "total": total}
    timing = {"adverse_median": R(statistics.median(adv_all)) if adv_all else None, "adverse_1plus": sum(1 for a in adv_all if a >= 1),
              "n": len(adv_all), "close": close_n, "drifted": drifted}
    return dict(after_loss=after_loss, strike=strike, timing=timing, hold=hold)


def dump(P): return PRE + json.dumps(P, separators=(",", ":")) + ";\n"


def main():
    T = json.load(open(os.path.join(MD, "my_trades_list.json")))
    src = open(F).read()
    P = json.loads(src[len(PRE):].rstrip().rstrip(";"))
    old = json.loads(json.dumps(P))
    last = max(t["date"] for t in T)
    H = load_candles(sorted({t["date"] for t in T}))
    D = decisions(T)

    sb = stats_blocks(T)
    assert sum(e["n"] for e in sb["edges"]) == len(T) == sum(h["n"] for h in sb["heatmap"]) == sum(r["n"] for r in sb["r_dist"])
    P.update(sb)
    P["winrate"]["decisions"] = len(D); P["winrate"]["decision_wins"] = sum(1 for d in D if d["pnl"] > 0)

    A = P.setdefault("alpha", {})
    A.update(alpha_blocks(T, D, H))
    A["data_through"] = last
    A["generated"] = "perf_rebuild.py from my_trades_list.json through %s (lots = %ss)" % (last, UNIT)

    meta = P.setdefault("meta", {})
    if NOTE not in meta.get("updated", ""): meta["updated"] = (meta.get("updated", "") + " · " + NOTE).lstrip(" ·")
    meta["stats_rebuilt"] = "perf_rebuild.py from my_trades_list.json (%d trades through %s; 1 per entry; alpha lots = %ss)" % (len(T), last, UNIT)

    # untouched blocks and totals must match
    for k in ("equity", "monthly", "rules"):
        assert P.get(k) == old.get(k), k
    tot = R(sum(t["pnl"] for t in T))
    if P["equity"] and (abs(P["equity"][-1]["cum_pnl"] - tot) > 0.5 or abs(P["winrate"]["net_pnl"] - tot) > 0.5 or P["winrate"]["total"] != len(T)):
        print("perf_rebuild: WARNING trade list total %s / %d lots differs from equity %s / winrate %s %s" % (
            tot, len(T), P["equity"][-1]["cum_pnl"], P["winrate"]["net_pnl"], P["winrate"]["total"]), file=__import__("sys").stderr)

    strip = lambda X: {**X, "meta": {k: v for k, v in X.get("meta", {}).items() if k != "built_utc"}}
    if strip(P) == strip(old) and old.get("meta", {}).get("built_utc"):
        return                                                    # nothing changed: leave the file byte-for-byte
    meta["built_utc"] = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    open(F, "w").write(dump(P))
    print(os.path.relpath(F, ROOT))


if __name__ == "__main__":
    main()
