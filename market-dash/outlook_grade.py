#!/usr/bin/env python3
"""After-close grade of "Today's outlook" (Dec 14, 2026, stage 2). Stdlib only, no network, no keys.

For every session with a complete history/<day>.json (1-min regular-session candles) it grades the outlook made for that
session against what price did:
  - close inside the 68% / 95% band?
  - each outlook line (walls, regime line, value area, prior high / low, pivots, OI magnet): touched, held or broken
  - each if / then: did the "if" happen (fired) and did the "then" follow?
  - the regime line: respected (price did not close through it) or crossed, and whether it was in reach at all

Which outlook is graded:
  live            market-dash/archive/<day>/outlook.json, built before that session's 6:30 PT open
  live, late      the same file, but built after the open (flag built_after_open)
  reconstructed   no saved outlook (sessions before Dec 14): outlook_build.build() is rerun with only the files that
                  existed before that session's open (history.js entries fetched before 6:30 PT, the prior session's
                  candles and value area). No later data is read. Size, level record and if / then counts are left out
                  of a reconstruction because those files are current-only.

Definitions (plain):
  TOL = $0.25. R = 10% of the average 6:30-1:00 range of the 10 sessions before (about $1), same as levels_log.json.
  touched  a 1-min bar came within TOL of the line.
  start side  the side of the line the outlook was drawn from: the prior close (the regime line: the outlook's own zone,
           i.e. prior close vs flip). If the prior close sat on the line (within TOL), the side of the 6:30 open.
  gapped through  the 6:30 open was already more than TOL on the far side: the line was crossed in the gap, not traded.
  broken   after the first touch, a 1-min bar CLOSED at least R beyond the line, on the far side from the start side.
  held     touched, never broken.
  untouched  never within TOL.
  close    the last 1-min close of the session (12:59 PT bar).
  if / then  "opens above value" = the first 1-min bar opens above the prior VAH (below = under the VAL);
           "followed" = any 1-min close back inside the prior value area that day (the same test as vprofile.json).
  regime line crossed = gapped through at the open or broken; not crossed = untouched or touched and held (the card shows
           the three apart). "in reach" = the line sat inside the outlook's 95% band, so crossing it was a real possibility.
  half days (early 10:00 PT closes) and sessions without a 12:59 PT candle are skipped and listed under "skipped".

Writes market-dash/outlook_grades.json and prints its path for publish_history.
"""
import datetime as dt
import glob
import json
import os
import sys
from zoneinfo import ZoneInfo

MD = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(MD)
sys.path.insert(0, MD)
import outlook_build as ob  # noqa: E402  (same folder; reads only repo files)

PT = ZoneInfo("America/Los_Angeles")
OUT = os.path.join(MD, "outlook_grades.json")
TOL = 0.25
SPLIT = "2026-11-13"      # the two test periods used across the site: Jul-Nov 12 and Nov 13-now
WALLS = ("call_wall", "put_wall")

# memoise the builder's file reads (vprofile.json etc.) for the backfill loop
_cache = {}
_orig_rj = ob.rj


def _rj(name, default=None):
    if name not in _cache:
        _cache[name] = _orig_rj(name, None)
    v = _cache[name]
    return default if v is None else json.loads(json.dumps(v))


ob.rj = _rj


def load_days():
    out = {}
    for p in sorted(glob.glob(os.path.join(MD, "history", "20??-??-??.json"))):
        try:
            with open(p) as f:
                doc = json.load(f)
        except (OSError, ValueError):
            continue
        c = doc.get("candles") or []
        if len(c) < 200:
            continue
        last = dt.datetime.fromtimestamp(int(c[-1]["time"]), PT)
        out[os.path.basename(p)[:10]] = {"doc": doc, "c": c, "last": last}
    return out


HALF_DAYS = {"2026-11-27", "2026-12-24", "2027-11-26"}   # NYSE 10:00 PT closes: a different session, not graded


def complete(day, info, now_pt):
    """A full session that is over: its last candle is 12:59 PT (half days and partial files are skipped)."""
    return day not in HALF_DAYS and (info["last"].hour, info["last"].minute) >= (12, 59)


def r2(v):
    return None if v is None else round(v, 2)


def hm(ts):
    return dt.datetime.fromtimestamp(int(ts), PT).strftime("%-I:%M")


def grade_line(c, price, R, anchor, side=None):
    O = float(c[0]["open"])
    if side is None:
        ref = anchor if anchor is not None and abs(anchor - price) > TOL else O
        side = "above" if ref >= price else "below"
    if (side == "above" and O < price - TOL) or (side == "below" and O > price + TOL):
        return {"result": "gapped through", "side": side, "open": round(O, 2)}
    first = None
    for i, b in enumerate(c):
        if float(b["low"]) <= price + TOL and float(b["high"]) >= price - TOL:
            first = i
            break
    if first is None:
        return {"result": "untouched", "side": side}
    out = {"side": side, "touched_at": hm(c[first]["time"])}
    for b in c[first:]:
        x = float(b["close"])
        if (side == "above" and x <= price - R) or (side == "below" and x >= price + R):
            out.update(result="broken", broken_at=hm(b["time"]))
            return out
    out["result"] = "held"
    return out


def scen_dir(s):
    k = s.get("key") or ""
    t = (s.get("if") or "").lower()
    if k == "open_above_value" or t.startswith("opens above"):
        return "above"
    if k == "open_below_value" or t.startswith("opens below"):
        return "below"
    return None


def grade(O, c, R, source):
    hi = max(float(b["high"]) for b in c)
    lo = min(float(b["low"]) for b in c)
    op, cl = float(c[0]["open"]), float(c[-1]["close"])
    rng = O.get("range") or {}
    anchor = rng.get("anchor") or (O.get("prior_session") or {}).get("close")
    g = {"open": r2(op), "close": r2(cl), "high": r2(hi), "low": r2(lo), "R": r2(R), "source": source}
    if rng.get("band68") and rng.get("band95"):
        b68, b95 = rng["band68"], rng["band95"]
        g["band68"], g["band95"], g["anchor"] = b68, b95, anchor
        g["close_in68"] = b68[0] <= cl <= b68[1]
        g["close_in95"] = b95[0] <= cl <= b95[1]
    # every line, merged members graded at their own price
    lines = []
    for l in O.get("levels") or []:
        for m in [l] + list(l.get("also") or []):
            res = grade_line(c, float(m["price"]), R, anchor)
            res.update(kind=m["kind"], short=m.get("short") or m.get("title"), price=m["price"])
            lines.append(res)
    g["lines"] = lines
    walls = [x for x in lines if x["kind"] in WALLS]
    g["walls"] = {"n": len(walls), "touched": sum(x["result"] in ("held", "broken") for x in walls),
                  "held": sum(x["result"] == "held" for x in walls), "broken": sum(x["result"] == "broken" for x in walls),
                  "gapped": sum(x["result"] == "gapped through" for x in walls)}
    # if / then
    VA = O.get("value_area") or {}
    its = []
    for s in O.get("scenarios") or []:
        d = scen_dir(s)
        if not d or VA.get("vah") is None:
            continue
        vah, val = float(VA["vah"]), float(VA["val"])
        fired = op > vah if d == "above" else op < val
        it = {"if": s.get("if"), "then": s.get("then"), "fired": fired}
        if fired:
            back = next((b for b in c if val <= float(b["close"]) <= vah), None)
            it["followed"] = back is not None
            if back is not None:
                it["back_inside_at"] = hm(back["time"])
        its.append(it)
    g["ifthen"] = its
    # regime line
    reg = O.get("regime") or {}
    if reg.get("flip") is not None:
        f = float(reg["flip"])
        zs = "below" if reg.get("zone") == "fast" else "above" if reg.get("zone") == "calm" else None
        x = grade_line(c, f, R, anchor, side=zs)   # start side = the outlook's zone (prior close vs flip)
        in_reach = bool(rng.get("band95")) and rng["band95"][0] <= f <= rng["band95"][1]
        res = "crossed at open" if x["result"] == "gapped through" else x["result"]
        g["regime"] = {"flip": f, "zone": reg.get("zone"), "result": res, "respected": res in ("untouched", "held"),
                       "in_reach": in_reach, "start_side": x["side"]}
    # one plain line for the journal
    bits = []
    if "close_in68" in g:
        bits.append("close %.2f %s" % (cl, "inside 68%" if g["close_in68"] else "inside 95% only" if g["close_in95"] else "outside 95%"))
    if walls:
        bits.append("walls: " + ", ".join("%s %s" % (w["short"].split(" (")[0].lower(), w["result"]) for w in walls))
    for it in its:
        if it["fired"]:
            bits.append("if/then fired (%s) -> %s" % (it["if"].split(" (")[0].lower(), "followed" if it.get("followed") else "did not follow"))
    if g.get("regime"):
        rg = g["regime"]
        bits.append("regime line %.2f %s%s" % (rg["flip"], {"untouched": "not reached", "held": "touched, held", "broken": "crossed",
                                                             "crossed at open": "crossed at the open"}[rg["result"]],
                                                "" if rg["in_reach"] else " (out of reach)"))
    held = sum(x["result"] == "held" for x in lines)
    brk = sum(x["result"] == "broken" for x in lines)
    gap = sum(x["result"] == "gapped through" for x in lines)
    bits.append("lines: %d touched, %d held, %d broken%s of %d" % (held + brk, held, brk, (", %d gapped through" % gap) if gap else "", len(lines)))
    g["line_text"] = " · ".join(bits)
    return g


def tally(recs):
    n = len(recs)
    band = [r for r in recs if "close_in68" in r]
    wl = [r for r in recs if r["walls"]["n"]]
    fired = [it for r in recs for it in r["ifthen"] if it["fired"]]
    reg = [r for r in recs if r.get("regime")]
    reach = [r for r in reg if r["regime"]["in_reach"]]
    lines = [x for r in recs for x in r["lines"]]
    by_kind = {}
    for x in lines:
        k = by_kind.setdefault(x["kind"], {"n": 0, "touched": 0, "held": 0, "broken": 0})
        k["n"] += 1
        if x["result"] in ("held", "broken"):
            k["touched"] += 1
            k[x["result"]] += 1
        elif x["result"] == "gapped through":
            k["gapped"] = k.get("gapped", 0) + 1
    return {
        "sessions": n,
        "from": recs[0]["date"] if recs else None, "to": recs[-1]["date"] if recs else None,
        "live": sum(r["source"].startswith("live") for r in recs), "reconstructed": sum(r["source"] == "reconstructed" for r in recs),
        "band_days": len(band), "close_in68": sum(r["close_in68"] for r in band), "close_in95": sum(r["close_in95"] for r in band),
        "wall_days": len(wl), "walls_touched_days": sum(r["walls"]["touched"] > 0 for r in wl),
        "walls_broken_days": sum(r["walls"]["broken"] > 0 for r in wl),
        "walls_gapped_days": sum(r["walls"].get("gapped", 0) > 0 for r in wl),
        "walls_touched": sum(r["walls"]["touched"] for r in wl), "walls_broken": sum(r["walls"]["broken"] for r in wl),
        "walls_n": sum(r["walls"]["n"] for r in wl),
        "ifthen_fired": len(fired), "ifthen_followed": sum(bool(it.get("followed")) for it in fired),
        "regime_days": len(reg), "regime_respected": sum(r["regime"]["respected"] for r in reg),
        "regime_untouched": sum(r["regime"]["result"] == "untouched" for r in reg),
        "regime_held": sum(r["regime"]["result"] == "held" for r in reg),
        "regime_crossed": sum(r["regime"]["result"] in ("broken", "crossed at open") for r in reg),
        "regime_crossed_at_open": sum(r["regime"]["result"] == "crossed at open" for r in reg),
        "regime_in_reach": len(reach), "regime_in_reach_respected": sum(r["regime"]["respected"] for r in reach),
        "lines_n": len(lines), "lines_touched": sum(x["result"] in ("held", "broken") for x in lines),
        "lines_held": sum(x["result"] == "held" for x in lines), "lines_broken": sum(x["result"] == "broken" for x in lines),
        "lines_gapped": sum(x["result"] == "gapped through" for x in lines),
        "by_kind": by_kind,
    }


def slim(r, full):
    """Older sessions keep their counts, not every line (keeps the file small for the page's 10-minute read)."""
    if full:
        return r
    o = {k: v for k, v in r.items() if k != "lines"}
    o["lines_tally"] = {"n": len(r["lines"]), "touched": sum(x["result"] in ("held", "broken") for x in r["lines"]),
                        "gapped": sum(x["result"] == "gapped through" for x in r["lines"]),
                        "held": sum(x["result"] == "held" for x in r["lines"]), "broken": sum(x["result"] == "broken" for x in r["lines"])}
    return o


def main():
    now_utc = dt.datetime.now(dt.timezone.utc)
    now_pt = now_utc.astimezone(PT)
    days = load_days()
    order = sorted(days)
    rows = ob.load_history_js()
    recs = []
    skipped = []
    for i, T in enumerate(order):
        if i == 0:
            continue
        if not complete(T, days[T], now_pt):
            if T < now_pt.date().isoformat():
                skipped.append({"date": T, "why": "half day (early close)" if T in HALF_DAYS else "no 12:59 PT candle"})
            continue
        D = order[i - 1]
        if ob.next_session(D) != T:
            continue          # a session file is missing in between: no honest prior-day map
        # R: 10% of the average range of the 10 sessions before T
        prev = order[max(0, i - 10):i]
        rr = [max(float(b["high"]) for b in days[d]["c"]) - min(float(b["low"]) for b in days[d]["c"]) for d in prev]
        R = round(0.1 * sum(rr) / len(rr), 2) if rr else 1.0
        open_t = dt.datetime.combine(dt.date.fromisoformat(T), dt.time(6, 30), PT)
        O, source, built = None, None, None
        arch = os.path.join(MD, "archive", T, "outlook.json")
        if os.path.exists(arch):
            try:
                with open(arch) as f:
                    O = json.load(f)
                built = (O.get("built_at") or {}).get("utc")
                bt = dt.datetime.fromisoformat(built.replace("Z", "+00:00")) if built else None
                late = O.get("built_after_open") or (bt is not None and bt >= open_t)
                source = "live, built after open" if late else "live"
            except (OSError, ValueError, AttributeError):
                O = None
        if O is None:
            try:
                O = ob.build(now_utc, recon={"data_day": D, "day_doc": days[D]["doc"], "rows": rows})
            except SystemExit:
                continue
            source = "reconstructed"
            if O.get("date") != T:
                continue
        g = grade(O, days[T]["c"], R, source)
        g.update(date=T, label=ob.day_label(T), prior_session=D, built=built,
                 period="early" if T < SPLIT else "recent")
        recs.append(g)
    last20 = recs[-20:]
    doc = {
        "version": 1,
        "updated": now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "rules": {
            "touched": "a 1-min bar came within $%.2f of the line" % TOL,
            "broken": "after the first touch, a 1-min close at least R beyond the line on the far side from where the day started "
                      "(side of the 6:30 open; the prior close if the open sat on the line). R = 10% of the average 6:30-1:00 range "
                      "of the 10 sessions before (about $1), as in levels_log.json",
            "held": "touched, never broken",
            "close": "last 1-min close of the session, against the outlook's 68% / 95% band (anchored at the prior close)",
            "ifthen": "fired = the first 1-min bar opened above the prior VAH (or below the VAL); followed = any 1-min close back "
                      "inside the prior value area that day",
            "start_side": "lines: the prior close's side (the open's if the close sat on the line); regime line: the outlook's zone",
            "gapped": "gapped through = the 6:30 open was already more than $0.25 on the far side (crossed in the gap, not traded)",
            "regime": "crossed = gapped through at the open or broken; not crossed = untouched or touched and held; "
                      "in reach = the line sat inside the 95% band",
            "half_days": "half days and files without a 12:59 PT candle are skipped",
            "sources": "live = the saved outlook (archive/<day>/outlook.json) built before 6:30 PT; reconstructed = rebuilt from "
                       "files that existed before that open (no later data; no size / record / count fields)",
            "periods": "early = Jul-Nov 12, recent = Nov 13-now",
        },
        "summary": {
            "last20": tally(last20), "all": tally(recs),
            "early": tally([r for r in recs if r["period"] == "early"]),
            "recent": tally([r for r in recs if r["period"] == "recent"]),
        },
        "skipped": skipped,
        "days": {r["date"]: {"source": r["source"], "line": r["line_text"]} for r in recs},
        "sessions": [slim(r, i >= len(recs) - 20) for i, r in enumerate(recs)],
    }
    with open(OUT, "w") as f:
        json.dump(doc, f, separators=(",", ":"), ensure_ascii=False)
        f.write("\n")
    print(os.path.relpath(OUT, REPO))


if __name__ == "__main__":
    main()
