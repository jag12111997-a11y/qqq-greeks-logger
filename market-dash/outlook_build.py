#!/usr/bin/env python3
"""Today's outlook, Stage 1 (Dec 13, 2026): one fixed map for the NEXT trading session.

Reads only files that are already in the repo (no network, no keys) and writes
  market-dash/outlook.json                       (what the chart draws)
  market-dash/archive/<session-date>/outlook.json (dated copy, the frozen record)

What it holds (each number carries its source, its own as-of date and a test tag):
  - regime: price vs the all-expiry spot-sweep gamma flip (history.js gex.gamma_flip_sweep).
    A map of dealer positioning, not a forecast.
  - expected range anchored at the prior close (fixed for the day): 68% / 95% from VIX 1-day sigma
    (VIX / 100 / sqrt(252), the same formula as the site's Options tab), plus the tested morning-size
    numbers from size_gauge.json.
  - levels with a one-line meaning and their test record: all-expiry call wall, put wall, OI magnet
    (only inside the 95% band), the regime line; yesterday's value area (vprofile.json), yesterday's
    high / low and the classic floor-pivot ladder (P, R1-R3, S1-S3) from the prior regular session's
    1-minute candles (history/<day>.json). Levels within $1 of a stronger one merge into one line.
  - overnight high / low only if the pipeline already holds that session's overnight QQQ prices.
  - context: the other Options-tab numbers, each with its test tag.
  - up to 3 if/then lines, each with a count read from a file and its source.

Fixed for the day: once the session has opened (6:30 PT on the outlook's date) an existing archive copy
is never rewritten (pass --force to override by hand).
Prints each written path (one per line) for publish_history, like the other nightly builders.
"""
import datetime as dt
import glob
import json
import math
import os
import sys
from zoneinfo import ZoneInfo

MD = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(MD)
PT = ZoneInfo("America/Los_Angeles")
OUT = os.path.join(MD, "outlook.json")

# NYSE full closes + 1 PM ET early closes: the shared calendar (Dec 19, was a copy of market_dash_fetch.py's list).
if MD not in sys.path:
    sys.path.insert(0, MD)
from market_calendar import MARKET_HOLIDAYS as HOLIDAYS, MARKET_EARLY_CLOSE as EARLY_CLOSE  # noqa: E402


def session_end_pt(day):
    """(hour, minute) PT of the session's last 1-min candle: 12:59, or 9:59 on an early-close day (Dec 24)."""
    return (9, 59) if day in EARLY_CLOSE else (12, 59)


def session_candles(day, candles):
    """Regular-session candles only. On an early-close day the bars after 1:00 PM ET are dropped (a history file saved
    before the Dec 19 fix kept after-hours prints: Nov 27 high 651.60 vs the real 651.34). Normal days: unchanged."""
    if day not in EARLY_CLOSE:
        return candles
    end = session_end_pt(day)
    out = []
    for b in candles:
        try:
            t = dt.datetime.fromtimestamp(int(b["time"]), PT)
        except (KeyError, TypeError, ValueError):
            continue
        if (t.hour, t.minute) <= end:
            out.append(b)
    return out
MERGE_USD = 1.00          # levels within $1 of a stronger one become one thicker line


# ---------------------------------------------------------------- helpers
def rj(name, default=None):
    try:
        with open(os.path.join(MD, name)) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def num(v):
    try:
        v = float(v)
        return v if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def r2(v):
    return None if v is None else round(v, 2)


def is_session(day):
    d = dt.date.fromisoformat(day)
    return d.weekday() < 5 and day not in HOLIDAYS


def next_session(day):
    d = dt.date.fromisoformat(day)
    while True:
        d += dt.timedelta(days=1)
        if is_session(d.isoformat()):
            return d.isoformat()


def sessions_between(a, b):
    """Trading sessions from a (exclusive) up to b (inclusive): Dec 10 -> Dec 14 = 2 (Dec 11, Dec 14)."""
    if not a or not b or a >= b:
        return 0
    n, d = 0, dt.date.fromisoformat(a)
    end = dt.date.fromisoformat(b)
    while d < end:
        d += dt.timedelta(days=1)
        if is_session(d.isoformat()):
            n += 1
    return n


def day_label(day):
    d = dt.date.fromisoformat(day)
    return d.strftime("%a %b ") + str(d.day)


def pt_label(t):
    t = t.astimezone(PT)
    return t.strftime("%a %b ") + str(t.day) + " " + t.strftime("%I:%M %p").lstrip("0") + " PT"


def money(v):
    if v is None:
        return "n/a"
    a = abs(v)
    s = "-$" if v < 0 else "$"
    if a >= 1e9:
        return s + "%.2fB" % (a / 1e9)
    if a >= 1e6:
        return s + "%.1fM" % (a / 1e6)
    return s + "%.0f" % a


def load_history_js():
    rows = []
    head = "window.MARKET_DASH_HISTORY.push("
    try:
        with open(os.path.join(MD, "history.js")) as f:
            for line in f:
                line = line.strip()
                if line.startswith(head) and line.endswith(");"):
                    try:
                        rows.append(json.loads(line[len(head):-2]))
                    except ValueError:
                        continue
    except OSError:
        pass
    return rows


def side_walls(g):
    """All-expiry walls on the right side of price, the same rule as the page (dashboard.html _sideWalls): call_wall_up /
    put_wall_dn when the nightly wrote them, else the biggest call gamma at/above spot and the most negative net gamma
    at/below spot from the strike map, else the stored call_wall / put_wall."""
    L = (g or {}).get("levels") or {}
    cu, pd = num(L.get("call_wall_up")), num(L.get("put_wall_dn"))
    sp = num((g or {}).get("spot"))
    if (cu is None or pd is None) and sp:
        bc = bp = None
        for st in (g.get("strikes") or []):
            k, c, v = num(st.get("strike")), num(st.get("call_gex")), num(st.get("net_gex"))
            if k is None:
                continue
            if num(L.get("call_wall_up")) is None and k >= sp and c is not None and (bc is None or c > bc):
                bc, cu = c, k
            if num(L.get("put_wall_dn")) is None and k <= sp and v is not None and (bp is None or v < bp):
                bp, pd = v, k
    if cu is None:
        cu = num(L.get("call_wall"))
    if pd is None:
        pd = num(L.get("put_wall"))
    return cu, pd


def latest_day_file(today_pt=None):
    """Newest history/<day>.json with regular-session candles: the prior session. A file for today (PT) counts only once
    its last candle is 12:59 PT or later, so a mid-session dispatch never reads a partial day."""
    for p in sorted(glob.glob(os.path.join(MD, "history", "20??-??-??.json")), reverse=True):
        try:
            with open(p) as f:
                doc = json.load(f)
        except (OSError, ValueError):
            continue
        day = os.path.basename(p)[:10]
        c = session_candles(day, doc.get("candles") or [])
        if today_pt and day >= today_pt:
            try:
                last = dt.datetime.fromtimestamp(int(c[-1]["time"]), PT)
            except (IndexError, KeyError, TypeError, ValueError):
                continue
            if day > today_pt or (last.hour, last.minute) < session_end_pt(day):   # Dec 19: 9:59 PT on early closes
                continue
        if len(c) >= 30:
            return day, doc
    return None, None


# ---------------------------------------------------------------- build
def fetched_utc(e):
    s = e.get("fetched_utc")
    try:
        return dt.datetime.strptime(s, "%Y-%m-%d %H:%M:%S").replace(tzinfo=dt.timezone.utc) if s else None
    except ValueError:
        return None


def build(now_utc, recon=None):
    """recon = {"data_day": d, "day_doc": doc, "rows": rows} rebuilds the outlook a session WOULD have had (outlook_grade.py
    backfill): only files that existed before that session's 6:30 PT open are read (history.js entries fetched before it, the
    prior session's candles, its own value area). The nightly "record" files (size gauge, level record, morning types,
    auction counts) are current-only, so they are left out instead of leaking later days in."""
    rows = recon["rows"] if recon else load_history_js()
    if recon:
        data_day, day_doc = recon["data_day"], recon["day_doc"]
    else:
        data_day, day_doc = latest_day_file(now_utc.astimezone(PT).date().isoformat())
    if not data_day:
        raise SystemExit("outlook_build: no history/<day>.json with candles")
    target = next_session(data_day)
    if recon:
        cut = dt.datetime.combine(dt.date.fromisoformat(target), dt.time(6, 30), PT).astimezone(dt.timezone.utc)
        rows = [e for e in rows if fetched_utc(e) and fetched_utc(e) < cut and not e.get("partial")]

    # nightly all-expiry entry: the latest one for the prior session (or before it)
    entry = None
    for e in rows:
        d = e.get("entry_date") or ""
        if d <= data_day and (entry is None or d >= entry.get("entry_date", "")):
            entry = e
    entry = entry or {}
    g = entry.get("gex") or {}
    L = g.get("levels") or {}
    entry_day = entry.get("entry_date")
    entry_pm = entry_day == data_day and entry.get("session") == "pm"

    # prior regular session H / L / C
    C = session_candles(data_day, day_doc.get("candles") or [])   # Dec 19: real session only on early-close days
    hi = max(float(b["high"]) for b in C)
    lo = min(float(b["low"]) for b in C)
    feed = ((day_doc.get("sources") or {}).get("candles") or "1-min").upper()
    hl_src = "history/%s.json · %d %s 1-min candles, 6:30-%s PT" % (data_day, len(C), feed, "10:00 (early close)" if data_day in EARLY_CLOSE else "1:00")
    if entry_pm and num(g.get("spot")) is not None and data_day not in EARLY_CLOSE:   # Dec 19: the 3 PM spot is 5 h after an early close
        close = num(g.get("spot"))
        close_src = "nightly spot (close), gex.spot of the %s entry" % entry.get("fetched_pt", "")
    else:
        close = float(C[-1]["close"])
        close_src = "last 1-min candle close (history/%s.json)" % data_day

    # VIX: the prior close
    mk = entry.get("markets") or {}
    vix, vix_src, vix_day = num((mk.get("VIX") or {}).get("last")), "nightly entry markets.VIX", entry_day
    vl = {} if recon else (rj("vix_live.json", {}) or {})
    vl_t = vl.get("src_time") or vl.get("generated_utc")
    if vl_t and num(vl.get("last")) is not None:
        try:
            vl_day = dt.datetime.fromisoformat(vl_t.replace("Z", "+00:00")).astimezone(PT).date().isoformat()
        except ValueError:
            vl_day = None
        if vl_day and vl_day == data_day and (vix is None or (entry_day or "") < data_day):
            vix, vix_src, vix_day = num(vl.get("last")), "vix_live.json (Yahoo ^VIX)", vl_day

    oi_date = g.get("oi_date")
    oi_old = sessions_between(oi_date, target) if oi_date else None

    # ---------------- regime
    flip = num(g.get("gamma_flip_sweep"))
    sweep_nights = [e for e in rows if num((e.get("gex") or {}).get("gamma_flip_sweep")) is not None
                    and (e.get("entry_date") or "") <= data_day]
    zone_now = None if flip is None else ("fast" if close < flip else "calm")
    days_in_zone = 0
    if zone_now:
        for e in reversed(sweep_nights):
            ge = e.get("gex") or {}
            z = "fast" if num(ge.get("spot")) < num(ge.get("gamma_flip_sweep")) else "calm"
            if z != zone_now:
                break
            days_in_zone += 1
    net = num(g.get("net_gex"))
    if flip is None:
        regime = {"zone": "none", "short": "No flip within ±10%",
                  "label": "No flip within ±10% of price" + (" (dealers net %s gamma across the whole sweep)" % ("short" if (net or 0) < 0 else "long") if net is not None else "")}
    elif zone_now == "fast":
        regime = {"zone": "fast", "short": "Fast zone (below flip)", "label": "Fast zone (below flip): dealers short gamma"}
    else:
        regime = {"zone": "calm", "short": "Calm zone (above flip)", "label": "Calm zone (above flip): dealers long gamma"}
    regime.update({
        "flip": r2(flip), "close": r2(close), "distance": r2(close - flip) if flip is not None else None,
        "days_in_zone": days_in_zone or None, "nights_of_sweep_data": len(sweep_nights),
        "net_gex": net, "source": "history.js gex.gamma_flip_sweep · all-expiry spot sweep, %s entry" % (entry.get("fetched_pt") or entry_day),
        "tag": "description only",
        "note": ("Map, not a forecast. Describes dealer positioning (all expiries <= 30 days, OI %s). In tests the gamma sign added "
                 "nothing to range size beyond 'big yesterday / coming off a drop' (gex #3, #4) and fade/follow by sign lost (gex #10). "
                 "The sweep line itself has only %d nights of data: untested.") % (oi_date or "n/a", len(sweep_nights)),
    })

    # ---------------- expected range (fixed at the prior close)
    rng = None
    if vix and close:
        sig = vix / 100.0 / math.sqrt(252)
        m = close * sig
        rng = {
            "anchor": r2(close), "anchor_label": day_label(data_day) + " close", "vix": vix, "vix_as_of": vix_day,
            "vix_source": vix_src, "sigma_pct": round(sig * 100, 3), "move_68": r2(m),
            "band68": [r2(close - m), r2(close + m)], "band95": [r2(close - 2 * m), r2(close + 2 * m)],
            "formula": "VIX / 100 / sqrt(252) x prior close; full day, does not shrink or follow price",
            "track": ("Close-anchored band (this one): close inside the 68% band 50 of 75 days (Jul 29-Nov 12), 7 of 18 "
                      "(Nov 13-Dec 11), 57 of 93 all (61%); inside 95%: 66 of 75, 13 of 18, 79 of 93 (85%). "
                      "About right Jul-Nov, too narrow lately (STAGE1_CHECK, history/*.json closes, prior-evening VIX)."),
            "tag": "weak · too narrow lately",
            "caveat": "S&P VIX, not VXN; VIX is the prior close (no 6:00-6:29 VIX is stored).",
        }
        # Stage 2: the record comes from the nightly grades of this same band (outlook_grade.py), so it updates itself
        gs = None if recon else ((rj("outlook_grades.json", {}) or {}).get("summary") or {})
        if gs and (gs.get("all") or {}).get("band_days"):
            e_, r_, a_ = gs.get("early") or {}, gs.get("recent") or {}, gs["all"]
            pct = lambda x, n: (100.0 * x / n) if n else 0
            rng["track"] = ("Graded nightly (outlook_grades.json, this close-anchored band): close inside 68%% on %d of %d days (Jul-Nov 12), "
                            "%d of %d (Nov 13-now), %d of %d all (%.0f%%); inside 95%%: %d of %d, %d of %d, %d of %d (%.0f%%).") % (
                e_.get("close_in68", 0), e_.get("band_days", 0), r_.get("close_in68", 0), r_.get("band_days", 0),
                a_["close_in68"], a_["band_days"], pct(a_["close_in68"], a_["band_days"]),
                e_.get("close_in95", 0), e_.get("band_days", 0), r_.get("close_in95", 0), r_.get("band_days", 0),
                a_["close_in95"], a_["band_days"], pct(a_["close_in95"], a_["band_days"]))
            r68 = pct(r_.get("close_in68", 0), r_.get("band_days", 0))
            rng["tag"] = "weak · too narrow lately" if r_.get("band_days") and r68 < 60 else "weak"

    size = None
    sg = None if recon else rj("size_gauge.json")
    if sg and sg.get("morning"):
        mo = sg["morning"]
        bab, bas = mo.get("big_after_big") or [None, None], mo.get("big_after_small") or [None, None]
        big = bool(mo.get("last_was_big"))
        n = bab if big else bas
        size = {
            "typical": mo.get("next_median20"), "last": mo.get("last_range"), "last_day": mo.get("last_day"),
            "last_was_big": big, "big_after_big": bab, "big_after_small": bas,
            "text": ("Typical 6:30-9:00 range about $%.2f (median of the last 20 mornings). Last morning was %s ($%.2f): "
                     "a big morning followed %s of %s times after a %s one (vs %s of %s after a %s one).") % (
                mo.get("next_median20") or 0, "big" if big else "small", mo.get("last_range") or 0, n[0], n[1],
                "big" if big else "small", (bas if big else bab)[0], (bas if big else bab)[1], "small" if big else "big"),
            "next30": sg.get("next30"),
            "tag": "holds (claims_check size_big_yesterday; weak day to day)",
            "source": "size_gauge.json (updated %s)" % sg.get("updated"),
            "c1_forecast": None,
            "c1_note": "The C1/H1 morning-size forecast with 50/80% bands is not published to the repo yet (queue Q1).",
        }

    # ---------------- levels
    ll = {} if recon else (rj("levels_log.json", {}) or {})
    site, rnd = ll.get("site_all") or {}, (ll.get("random_all") or {}).get("held_pct")

    def track(kind):
        s = site.get(kind)
        if not s or rnd is None:
            return ""
        return "Held %d%% of %d touches vs %d%% for random lines (levels_log, since Jul)." % (s["held_pct"], s["touches"], rnd)

    cand = []

    def add(kind, price, short, name, meaning, test, tag, source, rank):
        p = num(price)
        if p is None:
            return
        cand.append({"kind": kind, "price": round(p, 2), "short": short, "name": name, "meaning": meaning,
                     "test": test, "tag": tag, "source": source, "rank": rank})

    oi_lbl = "all-exp · OI %s" % (oi_date or "?")
    if flip is not None:
        add("flip", flip, "FLIP", "Regime line (all-expiry gamma flip)",
            "Below = dealers short gamma; above = dealers long gamma. In tests this added nothing to size or direction beyond 'big yesterday'. Map, not a forecast.",
            "Untested as a line (%d nights of sweep data)." % len(sweep_nights), "untested", oi_lbl, 1)
    cw, pw = side_walls(g)
    add("call_wall", cw, "CALL WALL (all-exp)", "Call wall · all-expiry (big map)", "Range edge, not a target. Not the 0DTE call wall the live map shows from 6:31.",
        "As a ceiling or magnet it failed: the all-expiry call wall was reached less often than its mirror (7 of 62 vs 14 of 62, optpos F1). " + track("call wall"),
        "failed (as a target)", oi_lbl, 2)
    add("put_wall", pw, "PUT WALL (all-exp)", "Put wall · all-expiry (big map)", "Where the biggest put OI sits: a place to look, not a floor. Not the 0DTE put wall the live map shows from 6:31.",
        "All-expiry put wall failed as a floor (optpos F2). " + track("put wall") +
        " Separate, weak: the 0DTE put wall was touched first vs its mirror 28 of 45 (gex #8).",
        "failed", oi_lbl, 3)
    mag = num(L.get("highest_oi_strike"))
    excluded = []
    if mag is not None and rng:
        if rng["band95"][0] <= mag <= rng["band95"][1]:
            add("oi_magnet", mag, "OI MAGNET", "OI magnet (biggest open interest strike)",
                "Pin candidate, mostly late in the day.", "The pin test failed (gex #8).", "failed", oi_lbl, 4)
        else:
            excluded.append({"name": "OI magnet %g" % mag, "reason": "outside the 95%% band (%.2f-%.2f): not in play today" % tuple(rng["band95"])})

    vp = rj("vprofile.json", {}) or {}
    vd = (vp.get("days") or {}).get(data_day)
    value_area = None
    if vd and vd.get("va"):
        value_area = {"date": data_day, "vah": vd["va"][1], "val": vd["va"][0], "poc": vd.get("poc"),
                      "label": "the box", "source": "vprofile.json days[%s] (1-min RTH candles, $0.25 bins, 70%% value area)" % data_day,
                      "auction": vd.get("auction")}
        dl = day_label(data_day)[:3].upper()
        add("vah", vd["va"][1], dl + " VAH", "Value area high (%s)" % day_label(data_day), "Top of yesterday's value: the box edge.",
            track("value area high"), "description only", "value · " + data_day, 5)
        add("val", vd["va"][0], dl + " VAL", "Value area low (%s)" % day_label(data_day), "Bottom of yesterday's value: the box edge.",
            track("value area low"), "description only", "value · " + data_day, 6)
        add("poc", vd.get("poc"), dl + " POC", "Point of control (%s)" % day_label(data_day), "Yesterday's busiest price.",
            "Untested as a daily level.", "untested", "value · " + data_day, 8)

    dl = day_label(data_day)[:3].upper()
    add("prior_high", hi, dl + " HIGH", "Prior session high (%s)" % day_label(data_day), "Yesterday's regular-session high.",
        track("yesterday high"), "description only", "prices · " + data_day, 7)
    add("prior_low", lo, dl + " LOW", "Prior session low (%s)" % day_label(data_day), "Yesterday's regular-session low.",
        track("yesterday low"), "description only", "prices · " + data_day, 7)

    P = (hi + lo + close) / 3.0
    piv = {"P": P, "R1": 2 * P - lo, "S1": 2 * P - hi, "R2": P + (hi - lo), "S2": P - (hi - lo),
           "R3": hi + 2 * (P - lo), "S3": lo - 2 * (hi - P)}
    pivots = {"source": "classic floor pivots from %s regular session: H %.2f (%s), L %.2f, C %.2f (%s)" % (
        day_label(data_day), hi, hl_src, lo, close, close_src), "formula": "P=(H+L+C)/3 · R1=2P-L · S1=2P-H · R2=P+(H-L) · S2=P-(H-L) · R3=H+2(P-L) · S3=L-2(H-P)"}
    pivots.update({k: r2(v) for k, v in piv.items()})
    for k in ("P", "R1", "S1", "R2", "S2", "R3", "S3"):
        add("pivot", piv[k], k, "Pivot %s" % k, "Floor-pivot ladder step (Webull Pivot Point style).",
            "Untested on this site.", "untested", "pivot · " + data_day, 9 if k == "P" else 10)

    # overnight high / low: only if the pipeline holds that session's overnight QQQ prices
    overnight, overnight_reason = None, "no overnight QQQ data in the pipeline yet (queue Y1)"
    on = {} if recon else (rj("overnight_snapshot.json", {}) or {})
    q = (on.get("equities") or {}).get("QQQ") or {}
    if on.get("session_date") == target and num(q.get("premarket_high")) is not None and num(q.get("premarket_low")) is not None:
        overnight = {"high": num(q["premarket_high"]), "low": num(q["premarket_low"]), "feed": q.get("feed"),
                     "as_of": on.get("generated_pt"), "source": "overnight_snapshot.json (pre-market, %s feed: partial tape)" % q.get("feed")}
        overnight_reason = None
        add("on_high", overnight["high"], "ON HIGH", "Overnight high", "Overnight session high.", "Untested.", "untested", "overnight", 6)
        add("on_low", overnight["low"], "ON LOW", "Overnight low", "Overnight session low.", "Untested.", "untested", "overnight", 6)

    # merge: strongest first; anything within $1 of a kept line joins it (one thicker line)
    kept = []
    for c in sorted(cand, key=lambda x: x["rank"]):
        host = None
        for k in kept:
            if abs(k["price"] - c["price"]) <= MERGE_USD:
                host = k
                break
        if host:
            host.setdefault("also", []).append({"kind": c["kind"], "short": c["short"], "price": c["price"], "name": c["name"],
                                                 "meaning": c["meaning"], "test": c["test"], "tag": c["tag"]})
        else:
            kept.append(dict(c))
    levels = []
    for k in sorted(kept, key=lambda x: -x["price"]):
        names = [k["short"]] + [a["short"].split(" ")[-1] if a["kind"] in ("vah", "val", "poc", "prior_high", "prior_low") else a["short"]
                                for a in k.get("also", [])]
        k["title"] = "·".join(names[:3]) + ("+" if len(names) > 3 else "") + " " + ("%.2f" % k["price"]).rstrip("0").rstrip(".")
        k["merged"] = len(names) > 1
        k["room"] = r2(k["price"] - close)
        if rng:
            for lab, v in (("68% low", rng["band68"][0]), ("68% top", rng["band68"][1]), ("95% low", rng["band95"][0]), ("95% top", rng["band95"][1])):
                if abs(v - k["price"]) <= MERGE_USD:
                    k["near_band"] = "%s %.2f" % (lab, v)
        del k["rank"]
        levels.append(k)

    # ---------------- scenarios (counts read from files; each cites its source)
    scen = []
    ast = (vp.get("auction_stats") or {}).get("open") or {}
    days_all = sorted((vp.get("days") or {}).keys())
    span = "%s-%s" % (day_label(days_all[1]) if len(days_all) > 1 else "?", day_label(days_all[-1]) if days_all else "?")
    if recon and value_area:   # counts are current-only (they include later days): keep the if / then, drop the count
        ast = {"above": {"back_inside": None, "days": None}, "below": {"back_inside": None, "days": None}}

    def then_txt(x):
        if x["days"] is None:
            return "watch for a move back inside value (count not reconstructed)"
        return "price traded back inside value later that day on %d of %d such days" % (x["back_inside"], x["days"])
    if value_area and ast.get("above"):
        a = ast["above"]
        scen.append({"key": "open_above_value", "if": "Opens above %s value (above VAH %.2f)" % (day_label(data_day), value_area["vah"]),
                     "then": then_txt(a), "count": [a["back_inside"], a["days"]], "tag": "in-sample, description",
                     "test": {"if": "first 1-min bar opens above %.2f" % value_area["vah"],
                              "then": "any 1-min close back inside %.2f-%.2f" % (value_area["val"], value_area["vah"])},
                     "source": "vprofile.json auction_stats.open.above (%s, any 1-min close back inside the prior value area)" % span})
    if value_area and ast.get("below"):
        b = ast["below"]
        scen.append({"key": "open_below_value", "if": "Opens below %s value (below VAL %.2f)" % (day_label(data_day), value_area["val"]),
                     "then": then_txt(b), "count": [b["back_inside"], b["days"]], "tag": "in-sample, description",
                     "test": {"if": "first 1-min bar opens below %.2f" % value_area["val"],
                              "then": "any 1-min close back inside %.2f-%.2f" % (value_area["val"], value_area["vah"])},
                     "source": "vprofile.json auction_stats.open.below (%s)" % span})
    # (Dec 14 check: the scenario-library box-break count "36 of 58" was not reproduced (auction E6: 50 of 98, no better
    #  than plain momentum), so it is not shown.)
    scen = scen[:3]

    # ---------------- context: the other Options-tab numbers, each with its test tag
    qd = entry.get("quant") or {}
    op = entry.get("options") or {}
    wl = {r.get("symbol"): r for r in (entry.get("watchlist") or [])}
    ctx = []

    def cx(name, value, describes, tag, test):
        if value is None:
            return
        ctx.append({"name": name, "value": value, "describes": describes, "tag": tag, "test": test})

    cx("Net GEX (all-expiry)", money(net), "Dealers %s gamma. True after drops: it mostly restates 'price fell'." % ("short" if (net or 0) < 0 else "long"),
       "description only", "optpos A1 (description holds); fails for size (optpos B1, checker2) and direction (optpos C2)")
    gb = g.get("gamma_by_bucket") or {}
    if gb:
        cx("Gamma by expiry", " · ".join("%s %s" % (k.replace("_", " "), money(num((v or {}).get("net_gex")))) for k, v in gb.items()),
           "Where the net gamma sits by expiry bucket.", "untested", "no test found")
    rv = qd.get("realized_vs_implied") or {}
    if num(rv.get("spread_pct")) is not None:
        cx("Realized - implied (the light)", "%+.1f pts (%.1f vs %.2f)" % (rv["spread_pct"], rv.get("realized_vol_pct") or 0, rv.get("implied_vol_pct") or 0),
           "Moving more than priced when positive.", "untested (too few days)", "claims_check header_light: too few; vol B: coin flip by month")
    if vix is not None:
        cx("VIX", "%.2f (%s close)" % (vix, day_label(vix_day) if vix_day else "prior"), "Input to the expected range.", "input", "S&P VIX, not VXN")
    ga = qd.get("garch") or {}
    if num(ga.get("conditional_vol_pct")) is not None:
        cx("GARCH vol", "%.1f%% · %s" % (ga["conditional_vol_pct"], ga.get("regime", "")), "Conditional vol; its 68% band runs wide (85-86% inside).",
           "failed", "optpos G4; C1 (worst of 4 daily models)")
    cx("Put / call (total)", "%.2f" % op["total_pc"] if num(op.get("total_pc")) is not None else None, "Cboe sentiment, prior session.", "failed", "optpos B2/C/H1, macro B12")
    if num(op.get("index_pc")) is not None and num(op.get("equity_pc")) is not None:
        cx("Index - equity P/C", "%.2f" % (op["index_pc"] - op["equity_pc"]), "Above 0.20 on almost every night.", "failed", "optpos C1/H2")
    cx("Gamma ratio", "%.3f" % g["gamma_ratio"] if num(g.get("gamma_ratio")) is not None else None, "Call gamma share of all gamma.", "failed", "optpos B1, C2, H3")
    cx("Net DEX", money(num(g.get("net_dex"))), "Dealer delta; tracks distance from the 20-day high.", "failed", "optpos C2")
    if g.get("net_vannaex") is not None:
        cx("Vanna / charm", "%s / %s" % (money(num(g.get("net_vannaex"))), money(num(g.get("net_charmex")))),
           "Second-order dealer flows. History mixes definitions before Nov 29.", "failed", "optpos C3, D1")
    if g.get("net_vex") is not None:
        cx("Vega / theta", "%s / %s" % (money(num(g.get("net_vex"))), money(num(g.get("net_tex")))), "Totals across the nightly chain.", "untested", "no test found")
    geo = (qd.get("geometry") or {}).get("diversification_volume")
    cx("√det(G) sector crowding", "%.3f" % geo if num(geo) is not None else None, "1 = independent sectors, 0 = one crowded trade.", "failed", "macro B1, optpos G5")
    qz = num((wl.get("QQQ") or {}).get("z20"))
    cx("Stretch z (20-day)", "%+.2f" % qz if qz is not None else None, "QQQ vs its 20-day mean in standard deviations.", "failed", "macro A2, B8")
    tz, sz = num((wl.get("TQQQ") or {}).get("z20")), num((wl.get("SQQQ") or {}).get("z20"))
    if tz is not None and sz is not None:
        cx("Leverage lean", "%+.2f" % ((tz - sz) / 2), "(TQQQ z20 - SQQQ z20) / 2.", "failed", "macro A3, A4")
    rt = {} if recon else (rj("regime_tracker.json", {}) or {})
    r20, nm = (rt.get("rolling") or {}).get("20") or {}, rt.get("normal_per20") or {}
    if r20:
        cx("Morning types, last 20", "reverse %s (normal %s) · one-way then box %s (%s) · continue %s (%s)" % (
            r20.get("reverse"), nm.get("reverse"), r20.get("one-way then box"), nm.get("one-way then box"), r20.get("continue"), nm.get("continue")),
           "The recent mix of mornings.", "description only", "streaks do not predict tomorrow (claims_check morning_type_streak: fails)")
    nx = (sg or {}).get("next30") or {}
    if nx.get("mult_median"):
        cx("Next-30-min pace", "x%.2f the average 1-min bar range (80%%: x%.2f-x%.2f)" % (nx["mult_median"], nx.get("mult_low") or 0, nx.get("mult_high") or 0),
           "How big the next 30 minutes tends to be, from the pace so far.", "holds", "claims_check size_next30_pace")
    alls = site.get("ALL site levels")
    if alls and rnd is not None:
        cx("Site levels vs random lines", "held %d%% of %d touches vs %d%%" % (alls["held_pct"], alls["touches"], rnd),
           "Walls and lines are places to look, not floors or ceilings.", "failed (no better than random)", "levels_log.json")
    tc = None if recon else rj("touch_calib.json")
    tca = (((tc or {}).get("tables") or {}).get("close") or {}).get("all") or {}
    if tca.get("buckets"):
        mid = [b for b in tca["buckets"] if b["from"] >= 25 and not b["too_few"]]
        cx("Touch odds (model vs real)", " · ".join("model %d-%d%% -> %.0f%% real" % (b["from"], b["to"], b["used"] if b.get("used") is not None else b["actual"]) for b in mid),
           "The model % runs high in the middle. These are the % the site shows (raw buckets that run backwards are pooled); "
           "measured on all-expiry walls the night before, so intraday / 0DTE odds stay model-only.", "failed (overstated, calibrated)",
           "touch_calib.json, %d days %s to %s, rebuilt nightly" % (tca.get("days", 0), tca.get("from"), tca.get("to")))
    else:
        cx("Touch odds on the chart", "overstated ~1.5-3x", "The % printed on chart levels.", "failed (overstated)",
           "my check Jul 28-Nov 12: model 30% -> 18%, 49% -> 32%, 69% -> 22% (OPTIONS_INVENTORY T1)")
    cx("0DTE dealer map", "from ~6:26 PT", "Today's 0DTE map; rough greeks until 6:31. Before 6:25 the page shows yesterday's expired map.",
       "description only", "gex #7/#8; checker #3 (6:25 quotes 1.49x the 6:31 ones)")

    # ---------------- sources and stale flags
    srcs, stale = [], []

    def src(key, label, as_of, day, is_stale, note=""):
        srcs.append({"key": key, "label": label, "as_of": as_of, "date": day, "stale": bool(is_stale), "note": note})

    src("nightly", "Nightly options entry (history.js)", entry.get("fetched_pt") or entry_day, entry_day,
        (entry_day or "") < data_day, "" if entry_pm else "not the evening (pm) pull of the prior session")
    src("oi", "Open interest", oi_date, oi_date, (oi_old or 0) > 1,
        ("%s sessions old on %s" % (oi_old, day_label(target)) if oi_old is not None else "unknown")
        + (" · source %s" % g.get("oi_source") if g.get("oi_source") else ""))   # Dec 19 (X3): OCC or Alpaca
    # Dec 19 (X3): the 6:15 AM pre-open re-pull (preopen_oi.json) may hold newer OI than the nightly map above.
    # Show its real date as its own line; the nightly line keeps the date of the OI the levels were built from.
    po = {} if recon else (rj("preopen_oi.json", {}) or {})
    po_g = (po.get("gex") or {}) if po.get("session_date") == target else {}
    po_date = po_g.get("oi_date")
    po_old = sessions_between(po_date, target) if po_date else None
    if po_date:
        src("oi_preopen", "Open interest (6:15 AM re-pull)", po_date, po_date, (po_old or 0) > 1,
            "%s sessions old on %s · source %s" % (po_old, day_label(target), po_g.get("oi_source") or "alpaca_contracts"))
    if (oi_old or 0) > 1:
        stale.append("OI %s (%d sessions old)" % (day_label(oi_date) if oi_date else "?", oi_old)
                     + ("; 6:15 re-pull has %s" % day_label(po_date) if po_date and po_date > (oi_date or "") else ""))
    src("vix", "VIX (prior close)", vix_day, vix_day, (vix_day or "") < data_day, vix_src)
    stale.append("VIX = %s close" % (day_label(vix_day)[:3] if vix_day else "prior"))
    src("prices", "Prior-session prices", data_day, data_day, False, "%s · close: %s" % (hl_src, close_src))
    src("value_area", "Value area (vprofile.json)", (vp.get("updated") or "")[:16], data_day if vd else None, not vd,
        "" if vd else "no value area for the prior session")
    if sg:
        src("size", "Size gauge (size_gauge.json)", sg.get("updated"), sg.get("updated"), (sg.get("updated") or "") < data_day)
    src("regime_tracker", "Morning types (regime_tracker.json)", rt.get("updated"), rt.get("updated"), (rt.get("updated") or "") < data_day)
    src("levels_log", "Level touch record (levels_log.json)", (ll.get("updated") or "")[:16], (ll.get("updated") or "")[:10], False)
    if overnight:   # stage 2: overnight high / low dropped (needs new data); listed only if a future pipeline supplies it
        src("overnight", "Overnight QQQ", on.get("generated_pt"), on.get("session_date"), False, "")
    # (Dec 14, stage 2: overnight high / low dropped for now (needs new data); its absence is no longer flagged as stale.)
    myl = {} if recon else (rj("my_levels.json", {}) or {})
    wk = ((myl.get("weeks") or [{}])[0] or {}).get("week")
    if wk:
        age = (dt.date.fromisoformat(target) - dt.date.fromisoformat(wk)).days
        src("my_levels", "Your levels (my_levels.json)", wk, wk, age > 7, "%d days old on %s (not part of this map)" % (age, day_label(target)))
    for s in srcs:
        if s["stale"] and s["key"] in ("nightly", "value_area", "size"):
            stale.append("%s old" % s["label"].split(" (")[0])

    now_pt = now_utc.astimezone(PT)
    return {
        "version": 1,
        "date": target, "date_label": day_label(target),
        "prior_session": {"date": data_day, "label": day_label(data_day), "high": r2(hi), "low": r2(lo), "close": r2(close),
                          "hl_source": hl_src, "close_source": close_src},
        "built_at": {"utc": now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"), "pt": pt_label(now_pt)},
        "fixed": "One map for the whole session: nothing here moves with price or the clock.",
        "built_after_open": False,
        "wall_rule": ("Walls here are all-expiry (big map): nightly open interest across expiries <= 30 days, slow to change. "
                      "The live dealer map's walls are 0DTE (today, from 6:31): today's expiry only, they move during the day."),
        "note": "Map, not a forecast. No reading on this site calls direction; each line says what it is and how it tested.",
        "sources": srcs, "stale": stale,
        "regime": regime, "range": rng, "morning_size": size,
        "levels": levels, "excluded": excluded,
        "value_area": value_area, "pivots": pivots,
        "overnight": overnight, "overnight_reason": overnight_reason,
        "scenarios": scen, "context": ctx,
    }


def main():
    force = "--force" in sys.argv
    now_utc = dt.datetime.now(dt.timezone.utc)
    doc = build(now_utc)
    arch_dir = os.path.join(MD, "archive", doc["date"])
    arch = os.path.join(arch_dir, "outlook.json")
    opened = now_utc.astimezone(PT) >= dt.datetime.combine(dt.date.fromisoformat(doc["date"]), dt.time(6, 30), PT)
    if os.path.exists(arch) and opened and not force:
        print("outlook_build: %s is fixed (session opened); not rewritten" % doc["date"], file=sys.stderr)
        return
    if opened:
        # first build for this session landed after 6:30 PT (e.g. a late nightly): it becomes the record, flagged
        doc["built_after_open"] = True
        doc["stale"] = ["built after the open (%s)" % doc["built_at"]["pt"]] + list(doc.get("stale") or [])
    text = json.dumps(doc, indent=1, ensure_ascii=False)
    os.makedirs(arch_dir, exist_ok=True)
    for p in (OUT, arch):
        with open(p, "w") as f:
            f.write(text + "\n")
        print(os.path.relpath(p, REPO))


if __name__ == "__main__":
    main()
