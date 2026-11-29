#!/usr/bin/env python3
"""Claims checker (Nov 29, 2026): re-tests the site's own NON-bot claims every night -> market-dash/claims_check.json.

Nothing on screen should look proven unless it keeps passing. For every claim this recomputes the numbers walk-forward
(each decision uses only data from before it), splits them into an EARLY period and the RECENT period (the last 20 saved
sessions), and gives counts / dollars with a simple 95% range (bootstrap by day: resample whole days, 2000 draws, fixed seed).

Status per claim:
  holds    same sign as the claim in both periods, and the recent range excludes 0
  weak     same sign in both periods, but the recent range touches 0
  fails    the sign flips between periods, goes against the claim, or there is no difference
  too few  one of the groups has fewer than MIN_N items in a period, so it cannot be judged yet
  by definition   the habit is defined by its own result (e.g. "winner sold at +0.30 or more"), so it cannot fail
  after the fact  the habit is only known after the trade / day (hold time, how the day ended, trade count): the numbers
                  are shown, but it cannot be proven as a rule from them (Nov 29 behavior pass: "hold longer" and the
                  8-trade cap flip or cost money as rules)
Every claim was found on data through FOUND_THROUGH; 'recent_new_days' counts recent sessions after that date, so the
check only becomes a true out-of-sample test as new days arrive (20 of 20 about four weeks after Nov 27).

Claims (no bots; the bots have their own paper logs):
  1 size_big_yesterday   big 6:30-9:00 range yesterday (vs prior-20 median) -> big today   (same as size_gauge.py)
  2 size_next30_pace     next-30-min range ~ k x the day's average 1-min bar range so far   (k walk-forward, size_gauge.py style)
  3 header_light         realized - implied spread light (evening before) vs the trader's day P&L
  4 habit_<key>          every habit in habits.json: per-contract P&L with vs without the tag
  5 morning_type_streak  today's morning type (regime_tracker.json) as a guess for tomorrow's vs the base rate
  6 churn_ping           churn composite (behavior pass Nov 29): <3 min after the previous entry, OR a calls<->puts flip
                         within 5 min of it, OR the 2nd entry inside the same 20-min candle -> 1-lot $ saved vs skipping
                         the same number of random decisions
Inputs: history/<day>.json, size_gauge.json (for the site's current k), history.js, my_trades_list.json, habits.json,
regime_tracker.json. Pure Python. Prints the written path (for publish_history)."""
import glob
import json
import os
import random
import statistics as st
import datetime as dt

MD = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(MD)
MORNING = 150          # 6:30-9:00 PT, 1-min bars
RECENT = 20            # recent period = last 20 saved sessions
B = 2000               # bootstrap draws
MIN_N = 5              # smallest group we judge
SEED = 29
FOUND_THROUGH = "2026-11-27"   # every claim below was found / tuned on saved days up to here (Nov 27-29 passes)


def jload(name, default=None):
    try:
        return json.load(open(os.path.join(MD, name)))
    except Exception:
        return default


def load_days():
    days = []
    for p in sorted(glob.glob(os.path.join(MD, "history", "20??-??-??.json"))):
        try:
            C = json.load(open(p))["candles"]
        except Exception:
            continue
        if len(C) < MORNING:
            continue
        days.append((os.path.basename(p)[:10], C))
    return days


# ---------- bootstrap helpers: each day contributes a vector of sums; stat() turns the summed vector into a number ----------
def boot(rows, stat, rng):
    """rows: list of per-day vectors (tuples of sums). Returns (estimate, lo, hi) with a 95% day-bootstrap range."""
    if not rows:
        return None, None, None

    def tot(R):
        s = [0.0] * len(R[0])
        for r in R:
            for i, v in enumerate(r):
                s[i] += v
        return s
    est = stat(tot(rows))
    if est is None:
        return None, None, None
    vals = []
    n = len(rows)
    for _ in range(B):
        v = stat(tot([rows[rng.randrange(n)] for _ in range(n)]))
        if v is not None:
            vals.append(v)
    if len(vals) < B // 2:
        return est, None, None
    vals.sort()
    return est, vals[int(0.025 * (len(vals) - 1))], vals[int(0.975 * (len(vals) - 1))]


def diff_means(s):
    """vector (sum_with, n_with, sum_without, n_without) -> mean_with - mean_without"""
    if s[1] <= 0 or s[3] <= 0:
        return None
    return s[0] / s[1] - s[2] / s[3]


def sgn(x):
    return 0 if x is None or abs(x) < 1e-9 else (1 if x > 0 else -1)


def status(early, recent, claim_sign=None, enough=True, by_def=False, after=False):
    if by_def:
        return "by definition"
    if after:
        return "after the fact"
    if not enough:
        return "too few"
    se, sr = sgn(early[0]), sgn(recent[0])
    want = claim_sign if claim_sign else se
    if se == 0 or sr == 0 or se != sr or se != want:
        return "fails"
    lo, hi = recent[1], recent[2]
    if lo is not None and hi is not None and (lo > 0 or hi < 0):
        return "holds"
    return "weak"


def r2(x):
    return None if x is None else round(x, 2)


def rng_(t):
    return [r2(t[1]), r2(t[2])]


# ---------- claim 1: big yesterday -> big today ----------
def claim_big(days, cut, rng):
    R = [(d, max(float(x["high"]) for x in C[:MORNING]) - min(float(x["low"]) for x in C[:MORNING])) for d, C in days]
    big = []
    for i in range(20, len(R)):
        med = st.median(r for _, r in R[i - 20:i])
        big.append((R[i][0], R[i][1] > med))
    pairs = [(big[i][0], big[i - 1][1], big[i][1]) for i in range(1, len(big))]
    out = {}
    for per, P in (("early", [p for p in pairs if p[0] < cut]), ("recent", [p for p in pairs if p[0] >= cut])):
        rows = [((1.0 if t else 0.0) if y else 0.0, 1.0 if y else 0.0, (1.0 if t else 0.0) if not y else 0.0, 0.0 if y else 1.0)
                for _, y, t in P]
        e = boot(rows, diff_means, rng)
        ab = [t for _, y, t in P if y]
        asm = [t for _, y, t in P if not y]
        rule_right = sum(1 for _, y, t in P if y == t)
        out[per] = dict(frm=P[0][0] if P else None, to=P[-1][0] if P else None, days=len(P),
                        big_after_big=[sum(ab), len(ab)], big_after_small=[sum(asm), len(asm)],
                        rule_right=[rule_right, len(P)], always_big_right=[sum(1 for _, _, t in P if t), len(P)],
                        gap_pct=r2(None if e[0] is None else 100 * e[0]), range_pct=[r2(None if e[1] is None else 100 * e[1]),
                                                                                       r2(None if e[2] is None else 100 * e[2])], _e=e,
                        _n=min(len(ab), len(asm)))
    s = status(out["early"]["_e"], out["recent"]["_e"], +1, enough=min(out["early"]["_n"], out["recent"]["_n"]) >= MIN_N)
    for v in out.values():
        v.pop("_e"); v.pop("_n")
    return dict(id="size_big_yesterday", status=s, where="header size chip (size_gauge.json)",
                claim="A big 6:30-9:00 morning (range above the median of the prior 20 mornings) is followed by another big one more often.",
                measure="share of big mornings after a big one minus after a small one, in percentage points (each morning judged against its own prior 20)",
                early=out["early"], recent=out["recent"],
                note="Size only. 'rule_right' = guessing today big when yesterday was big; compare with 'always_big_right' (always guess big). "
                     "Nov 28 check: November was one long run of big mornings as vol jumped and the 20-day median lagged, so the "
                     "recent period counts more like one regime than 20 separate tests.")


# ---------- claim 2: next-30-min range ~ k x pace so far ----------
def claim_pace(days, cut, rng):
    per_day = []          # (date, [(pace, next30)])
    for d, C in days:
        hl = [float(x["high"]) - float(x["low"]) for x in C[:MORNING + 30]]
        L = []
        for m in range(15, 121, 5):                 # same decision grid as size_gauge.py
            pace = sum(hl[:m]) / m
            nxt = C[m:m + 30]
            if pace <= 0 or len(nxt) < 30:
                continue
            L.append((pace, max(float(x["high"]) for x in nxt) - min(float(x["low"]) for x in nxt)))
        if L:
            per_day.append((d, L))
    rows = {"early": [], "recent": []}
    ks = []
    for i, (d, L) in enumerate(per_day):
        if i < 20:
            continue
        past = sorted(r / p for _, LL in per_day[:i] for p, r in LL)          # walk-forward k: prior days only
        k = past[len(past) // 2]
        klo, khi = past[int(0.25 * (len(past) - 1))], past[int(0.75 * (len(past) - 1))]
        base = st.median(r for _, LL in per_day[i - 20:i] for _, r in LL)       # naive: prior-20-day median next-30 range
        eg = eb = inb = 0.0
        for p, r in L:
            eg += abs(r - k * p)
            eb += abs(r - base)
            inb += 1.0 if klo * p <= r <= khi * p else 0.0
        rows["early" if d < cut else "recent"].append((d, (eb - eg, float(len(L)), eg, inb, k)))
        ks.append((d, k))
    out = {}
    for per, R in rows.items():
        V = [v for _, v in R]
        e = boot([v[:2] for v in V], lambda s: s[0] / s[1] if s[1] else None, rng)
        n = sum(v[1] for v in V)
        out[per] = dict(frm=R[0][0] if R else None, to=R[-1][0] if R else None, days=len(R), decisions=int(n),
                        gauge_miss=r2(sum(v[2] for v in V) / n) if n else None,
                        naive_miss=r2((sum(v[2] for v in V) + sum(v[0] for v in V)) / n) if n else None,
                        better_by=r2(e[0]), range=rng_(e),
                        inside_middle_band=[int(sum(v[3] for v in V)), int(n)], _e=e)
    sg = jload("size_gauge.json", {}) or {}
    s = status(out["early"]["_e"], out["recent"]["_e"], +1, enough=min(out["early"]["days"], out["recent"]["days"]) >= MIN_N)
    for v in out.values():
        v.pop("_e")
    return dict(id="size_next30_pace", status=s, where="header size chip (size_gauge.json next30)",
                claim="The next 30 minutes' range is about k times the average 1-minute bar range so far today.",
                measure="$ per decision the gauge's miss beats a naive guess (median next-30 range of the prior 20 days); decisions every 5 min 6:45-8:30 PT",
                k_site=(sg.get("next30") or {}).get("mult_median"), k_walk_forward_last=r2(ks[-1][1]) if ks else None,
                early=out["early"], recent=out["recent"],
                note="k is re-learned each day from earlier days only. 'inside_middle_band' should be about half if the band is honest.")


# ---------- trades ----------
def sec(s):
    h, m, x = map(int, s.split(":"))
    return h * 3600 + m * 60 + x


def trades():
    T = jload("my_trades_list.json", []) or []
    order = []
    for d in sorted({t["date"] for t in T}):
        order += sorted([t for t in T if t["date"] == d], key=lambda t: t["m"])     # habits_build.py order
    return T, order


def per_ct(t):
    return t["per"] if t.get("per") is not None else t["pnl"] / max(1, t.get("ct") or 1)


def lights():
    out = []
    P = "window.MARKET_DASH_HISTORY.push("
    try:
        for line in open(os.path.join(MD, "history.js")):
            line = line.strip()
            if not line.startswith(P):
                continue
            try:
                x = json.loads(line[len(P):].rstrip(";").rstrip(")"))
            except Exception:
                continue
            if x.get("partial"):
                continue
            v = ((x.get("quant") or {}).get("realized_vs_implied") or {}).get("spread_pct")
            if v is not None and x.get("entry_date"):
                out.append((x["entry_date"], float(v)))
    except Exception:
        pass
    return sorted(out)


def bucket(v):   # same cut-offs as the header light (dashboard.html)
    return "off" if v < -5 else "small" if v < 3.5 else "go" if v < 15 else "careful"


# ---------- claim 3: header light vs trader day P&L ----------
def claim_light(T, cut, rng):
    L = lights()
    byday = {}
    for t in T:
        byday.setdefault(t["date"], []).append(t)
    rows = {"early": [], "recent": []}
    tab = {"early": {}, "recent": {}}
    for d, ts in sorted(byday.items()):
        prev = [v for e, v in L if e < d]           # the light the trader saw that morning: the latest evening before
        if not prev:
            continue
        b = bucket(prev[-1])
        p = sum(t["pnl"] for t in ts)
        per = "early" if d < cut else "recent"
        g = tab[per].setdefault(b, [0, 0.0, 0])
        g[0] += 1; g[1] += p; g[2] += 1 if p > 0 else 0
        if b in ("go", "small", "off"):
            rows[per].append((p if b == "go" else 0.0, 1.0 if b == "go" else 0.0, p if b != "go" else 0.0, 0.0 if b == "go" else 1.0))
    out = {}
    for per in rows:
        e = boot(rows[per], diff_means, rng)
        ds = sorted(d for d in byday if (d < cut) == (per == "early"))
        out[per] = dict(frm=ds[0] if ds else None, to=ds[-1] if ds else None,
                        buckets={b: dict(days=g[0], green=g[2], pnl_per_day=r2(g[1] / g[0])) for b, g in tab[per].items()},
                        go_minus_small=r2(e[0]), range=rng_(e), _e=e,
                        _n=min(int(sum(r[1] for r in rows[per])), int(sum(r[3] for r in rows[per]))))
    s = status(out["early"]["_e"], out["recent"]["_e"], +1, enough=min(out["early"]["_n"], out["recent"]["_n"]) >= MIN_N)
    for v in out.values():
        v.pop("_e"); v.pop("_n")
    return dict(id="header_light", status=s, where="header light chip (labelled 'testing')",
                claim="GO light (realized - implied spread 3.5 to 15 the evening before) days are better for the trader than SMALL / OFF days.",
                measure="trader $ per day on GO days minus SMALL / OFF days (CAREFUL 15+ shown in buckets only)",
                early=out["early"], recent=out["recent"],
                note="Uses the latest evening reading before each trading day, as the header shows it.")


# ---------- claim 4: habits ----------
OUTCOME_POOL = {"winner_030": "win", "winner_8min": "win", "small_loss": "loss"}   # Stats page compares these inside winners / losers
BY_DEF = {"winner_030", "small_loss"}
AFTER_FACT = {"winner_8min": "exit outcome (known only after the trade)", "stopped_green": "end-of-day outcome",
              "le8": "end-of-day count (bad days make more trades)"}


def claim_habits(T, order, cut, rng):
    H = jload("habits.json", {}) or {}
    ht, hd, defs = H.get("trades") or [], H.get("days") or [], H.get("defs") or {}
    if len(ht) != len(order) or any(abs(a.get("pnl", 0) - round(b["pnl"], 2)) > 0.005 for a, b in zip(ht, order)):
        return [dict(id="habits", status="too few", note="habits.json does not line up with my_trades_list.json (run habits_build.py first)")]
    lots = [(b["date"], per_ct(b), b["pnl"], set(a.get("tags") or [])) for a, b in zip(ht, order)]
    ct_day = {}
    for t in T:
        ct_day[t["date"]] = ct_day.get(t["date"], 0) + max(1, t.get("ct") or 1)
    days = [(d["d"], d["pnl"] / max(1, ct_day.get(d["d"], 1)), set(d.get("tags") or [])) for d in hd if isinstance(d.get("d"), str)]
    res = []
    for k, df in defs.items():
        kind = df.get("kind")
        day = df.get("scope") == "day"
        sign = +1 if kind == "good" else -1 if kind in ("bad", "alarm") else None
        out = {}
        for per in ("early", "recent"):
            rows, nw, no, dd, dw, dn = [], 0, 0, set(), set(), set()
            if day:
                for d, v, tg in days:
                    if (d < cut) != (per == "early"):
                        continue
                    w = k in tg
                    rows.append((v if w else 0.0, 1.0 if w else 0.0, 0.0 if w else v, 0.0 if w else 1.0))
                    nw += w; no += (not w); dd.add(d); (dw if w else dn).add(d)
            else:
                byd = {}
                for d, v, p, tg in lots:
                    if (d < cut) != (per == "early"):
                        continue
                    pool = OUTCOME_POOL.get(k)
                    if pool == "win" and p <= 0 or pool == "loss" and p >= 0:
                        continue
                    w = k in tg
                    r = byd.setdefault(d, [0.0, 0.0, 0.0, 0.0])
                    if w:
                        r[0] += v; r[1] += 1
                    else:
                        r[2] += v; r[3] += 1
                    nw += w; no += (not w); (dw if w else dn).add(d)
                rows = [tuple(v) for _, v in sorted(byd.items())]
                dd = set(byd)
            e = boot(rows, diff_means, rng)
            out[per] = dict(with_n=nw, without_n=no, days=len(dd), days_with=len(dw), days_without=len(dn),
                            with_minus_without=r2(e[0]), range=rng_(e), _e=e)
        need = MIN_N if day else 10       # trades in each group (days for day habits) ...
        s = status(out["early"]["_e"], out["recent"]["_e"], sign,
                   enough=min(min(v["with_n"], v["without_n"]) >= need and min(v["days_with"], v["days_without"]) >= MIN_N
                              for v in out.values()),           # ... and at least MIN_N days on each side
                   by_def=k in BY_DEF, after=k in AFTER_FACT)
        for v in out.values():
            v.pop("_e")
            if day:
                v.pop("days_with"); v.pop("days_without")
        note = "site calls it '%s'" % kind
        if k in OUTCOME_POOL:
            note += "; compared inside %s only, as the Stats page does" % ("winners" if OUTCOME_POOL[k] == "win" else "losers")
        if k in AFTER_FACT:
            note += "; " + AFTER_FACT[k]
        res.append(dict(id="habit_" + k, status=s, where="Stats page habits box (habits.json)", claim=df.get("label"), kind=kind,
                        measure=("per-contract $ per day, days with minus without" if day else "per-contract $ per trade, with minus without"),
                        early=out["early"], recent=out["recent"], note=note))
    return res


# ---------- claim 5: morning-type streak ----------
def claim_types(cut, rng):
    R = jload("regime_tracker.json", {}) or {}
    D = [d for d in (R.get("days") or []) if not d.get("warmup") and d.get("type")]
    rows = {"early": [], "recent": []}
    rev = {"early": [[0, 0], [0, 0]], "recent": [[0, 0], [0, 0]]}
    for i in range(1, len(D)):
        prior = [x["type"] for x in D[:i]]
        base = max(sorted(set(prior)), key=prior.count)            # most common type so far (walk-forward)
        today, tom = D[i - 1]["type"], D[i]["type"]
        per = "early" if D[i]["date"] < cut else "recent"
        rows[per].append((1.0 if tom == today else 0.0, 1.0, 1.0 if tom == base else 0.0, 1.0))
        g = rev[per][0 if today == "reverse" else 1]
        g[0] += tom == "reverse"; g[1] += 1
    out = {}
    for per in rows:
        e = boot(rows[per], diff_means, rng)
        P = rows[per]
        out[per] = dict(days=len(P), same_as_today_right=[int(sum(r[0] for r in P)), len(P)],
                        base_rate_right=[int(sum(r[2] for r in P)), len(P)],
                        reverse_after_reverse=rev[per][0], reverse_after_other=rev[per][1],
                        edge_pct=r2(None if e[0] is None else 100 * e[0]),
                        range_pct=[r2(None if e[1] is None else 100 * e[1]), r2(None if e[2] is None else 100 * e[2])], _e=e)
    s = status(out["early"]["_e"], out["recent"]["_e"], +1, enough=min(out["early"]["days"], out["recent"]["days"]) >= MIN_N)
    for v in out.values():
        v.pop("_e")
    return dict(id="morning_type_streak", status=s, where="morning-types.html streak line (regime_tracker.json)",
                claim="Morning types come in streaks: today's type is a better guess for tomorrow's than the usual type.",
                measure="share of right guesses 'tomorrow = today's type' minus 'tomorrow = the most common type so far', in percentage points",
                early=out["early"], recent=out["recent"],
                note="Labels use a lagging 20-day ruler (Nov 28 check): when vol jumps, a run of the same label can come from the ruler.")


# ---------- claim 6: churn ping ----------
def claim_churn(T, cut, rng):
    lots = sorted(T, key=lambda x: (x["date"], sec(x["tin"])))
    D = []
    for t in lots:                                  # site rule: same day/side/strike bought within 5 min = one decision
        s0 = sec(t["tin"])
        g = D[-1] if D else None
        if g and g["date"] == t["date"] and g["side"] == t["side"] and g["strike"] == t["strike"] and s0 - g["t0"] <= 300:
            g["pnl"] += t["pnl"]; g["ct"] += t["ct"]
        else:
            D.append(dict(date=t["date"], side=t["side"], strike=t["strike"], t0=s0, m=t["m"], pnl=t["pnl"], ct=t["ct"]))
    byday = {}
    for d in D:
        byday.setdefault(d["date"], []).append(d)
    for ds in byday.values():
        ds.sort(key=lambda x: x["t0"])
        for i, d in enumerate(ds):
            d["per"] = d["pnl"] / max(1, d["ct"])
            d["b20"] = int(d["m"] // 20) if d["m"] >= 1 else None     # 20-min candle from 6:30 PT (needs a completed minute)
            pe = ds[i - 1] if i else None
            fast = pe is not None and (d["t0"] - pe["t0"]) < 180
            flip = pe is not None and pe["side"] != d["side"] and (d["t0"] - pe["t0"]) <= 300
            second = d["b20"] is not None and sum(1 for p in ds[:i] if p["b20"] == d["b20"]) == 1
            d["churn"] = fast or flip or second
    out = {}
    for per in ("early", "recent"):
        ds = sorted(d for d in byday if (d < cut) == (per == "early"))
        rows = []
        for day in ds:
            L = byday[day]
            f = [x for x in L if x["churn"]]
            rows.append((sum(x["per"] for x in f), float(len(f)), sum(x["per"] for x in L), float(len(L)), sum(x["pnl"] for x in f)))
        stat = lambda s: (s[1] * s[2] / s[3] - s[0]) if s[3] else None   # saved (skip flagged) minus a random skip of the same count
        e = boot(rows, stat, rng)
        n = int(sum(r[1] for r in rows)); nall = int(sum(r[3] for r in rows))
        out[per] = dict(frm=ds[0] if ds else None, to=ds[-1] if ds else None, days=len(ds), pings=n, decisions=nall,
                        pings_per_day=r2(n / len(ds)) if ds else None,
                        saved_1lot=r2(-sum(r[0] for r in rows)), random_skip_1lot=r2(-n * sum(r[2] for r in rows) / nall) if nall else None,
                        saved_actual_size=r2(-sum(r[4] for r in rows)),
                        saved_vs_random=r2(e[0]), range=rng_(e), _e=e)
    s = status(out["early"]["_e"], out["recent"]["_e"], +1, enough=min(out["early"]["pings"], out["recent"]["pings"]) >= 10)
    for v in out.values():
        v.pop("_e")
    return dict(id="churn_ping", status=s, where="not on the site yet (behavior pass Nov 29 proposed it as a soft ping)",
                claim="Skipping 'churn' entries (<3 min after your last entry, a calls<->puts flip within 5 min of it, or the 2nd entry in the same 20-min candle) saves money.",
                measure="1-lot $ saved by skipping the pinged decisions minus $ saved by skipping the same number of random decisions",
                early=out["early"], recent=out["recent"],
                note="Decisions = lots of the same day/side/strike bought within 5 min. Only earlier entries are used for each ping. "
                     "The 3-part rule was picked on Sep 4-Nov 27 data (post-hoc), so it is only tested for real on days after Nov 27.")


def main():
    rng = random.Random(SEED)
    days = load_days()
    if len(days) < RECENT + 25:
        print("claims_check: not enough saved days")
        return
    cut = days[-RECENT][0]
    T, order = trades()
    claims = []
    for f in (lambda: [claim_big(days, cut, rng)], lambda: [claim_pace(days, cut, rng)], lambda: [claim_light(T, cut, rng)],
              lambda: claim_habits(T, order, cut, rng), lambda: [claim_types(cut, rng)], lambda: [claim_churn(T, cut, rng)]):
        try:
            claims += f()
        except Exception as ex:                    # one broken input must not hide the rest
            claims.append(dict(id="error", status="too few", note="%s: %s" % (type(ex).__name__, ex)))
    for c in claims:
        c["recent_new_days"] = sum(1 for d, _ in days[-RECENT:] if d > FOUND_THROUGH)
    count = {}
    for c in claims:
        count[c["status"]] = count.get(c["status"], 0) + 1
    out = dict(updated=days[-1][0], built=dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
               periods=dict(early=[days[0][0], days[-RECENT - 1][0]], recent=[cut, days[-1][0]], recent_sessions=RECENT),
               rules=("Walk-forward: every decision uses only data from before it. 95%% range = bootstrap by day (%d draws). "
                      "holds = same sign as the claim in both periods and the recent range excludes 0; weak = same sign, range touches 0; "
                      "fails = sign flips / against the claim / no difference; too few = a group is too small to judge; "
                      "by definition = the habit is defined by its own result; after the fact = only known after the trade or day, "
                      "so it cannot be proven as a rule. recent_new_days = recent sessions after found_through (the true test)." % B),
               found_through=FOUND_THROUGH, counts=count, claims=claims)
    path = os.path.join(MD, "claims_check.json")
    with open(path, "w") as f:
        json.dump(out, f, indent=1, ensure_ascii=False)
    print(os.path.relpath(path, ROOT))


if __name__ == "__main__":
    main()
