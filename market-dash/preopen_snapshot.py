#!/usr/bin/env python3
"""Pre-open snapshot (Nov 29, 2026; queue C7 + C8). Runs ~6:15 AM PT on trading days, before the 6:30 open.

Writes NEW files only (nothing existing is touched):
  market-dash/overnight_snapshot.json   what moved since the 1 PM PT close: QQQ SPY IWM TLT GLD SLV USO UUP EWY
                                        (last pre-market trade vs the 4:00 PM ET close, plus the after-hours last),
                                        BTC/USD + ETH/USD (Alpaca crypto bars), VIX from the relay (an index: no
                                        overnight trading, so it is the last close / last quote the relay has)
  market-dash/preopen_oi.json           a morning re-pull of the QQQ full-chain open interest (OCC updates it
                                        overnight) with the new per-expiry fields: oi_by_expiry, gamma_by_bucket,
                                        gamma_flip_sweep, oi_date. Spot = the pre-market QQQ last.
  plus a dated copy of each in market-dash/archive/<day>/.
Prints each written path (one per line) so the workflow can publish them.

Guard: does nothing outside 5:40-6:40 AM PT on a trading day (GitHub cron is UTC and can run late), unless
--force / FORCE=1 (manual run). Every source is best-effort: a failed source is recorded as {"error": ...}
and the script still exits 0. UNTESTED against the live Alpaca stock/options endpoints (no keys in the build
shell); the crypto bars and the relay VIX were reachable without keys and were tried.
"""
import json
import os
import sys
import argparse
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

MD = Path(__file__).resolve().parent
sys.path.insert(0, str(MD))
import market_dash_fetch as mdf  # noqa: E402  (shared Alpaca headers, holidays, GEX engine)

PT, ET = ZoneInfo("America/Los_Angeles"), ZoneInfo("America/New_York")
EQUITIES = ["QQQ", "SPY", "IWM", "TLT", "GLD", "SLV", "USO", "UUP", "EWY"]
CRYPTO = ["BTC/USD", "ETH/USD"]
RELAY = os.environ.get("RELAY_URL", "https://gex-relay.jag12111997.workers.dev").rstrip("/")
DATA = "https://data.alpaca.markets"
EARLY_CLOSE = mdf.MARKET_EARLY_CLOSE                                     # 1:00 PM ET closes
WINDOW = (5 * 60 + 40, 6 * 60 + 40)                                      # minutes after midnight PT
TIMEOUT = 20


def prev_session(day):
    d = day - timedelta(days=1)
    for _ in range(10):
        if not mdf._closed_day(d.isoformat()):
            return d
        d -= timedelta(days=1)
    return d


def close_time_utc(day):
    hh = 13 if day.isoformat() in EARLY_CLOSE else 16
    return datetime(day.year, day.month, day.day, hh, 0, tzinfo=ET).astimezone(timezone.utc)


def iso(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _get(url, params, headers=None):
    r = requests.get(url, params=params, headers=headers or {}, timeout=TIMEOUT)
    r.raise_for_status()
    return r.json()


def _ts(s):
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except ValueError:
        return None


def _pct(a, b):
    return round((a / b - 1) * 100, 3) if (a is not None and b) else None


def equities(prev_day, today, now_utc):
    """Pre-market last vs the prior 4:00 PM ET close, from Alpaca 1-minute bars (+ latest trade)."""
    headers = mdf._alpaca_headers()
    if not headers:
        return {"error": "no Alpaca keys"}
    close_utc = close_time_utc(prev_day)
    start = close_utc - timedelta(minutes=30)
    out, feed_used = {}, None
    bars = None
    for feed in ("sip", "iex"):
        try:
            got, page = {}, None
            for _ in range(10):
                params = {"symbols": ",".join(EQUITIES), "timeframe": "1Min", "start": iso(start),
                          "end": iso(now_utc), "limit": 10000, "adjustment": "raw", "feed": feed}
                if page:
                    params["page_token"] = page
                j = _get(DATA + "/v2/stocks/bars", params, headers)
                for sym, arr in (j.get("bars") or {}).items():
                    got.setdefault(sym, []).extend(arr or [])
                page = j.get("next_page_token")
                if not page:
                    break
            bars, feed_used = got, feed
            break
        except Exception as e:                      # free accounts are refused recent SIP bars: try IEX
            out["_bars_error_" + feed] = str(e)[:200]
    snaps = {}
    for feed in ("sip", "iex"):
        try:
            snaps = _get(DATA + "/v2/stocks/snapshots", {"symbols": ",".join(EQUITIES), "feed": feed}, headers) or {}
            snaps = snaps.get("snapshots", snaps)
            out["_snapshot_feed"] = feed
            break
        except Exception as e:
            out["_snapshot_error_" + feed] = str(e)[:200]
    today_4am = datetime(today.year, today.month, today.day, 4, 0, tzinfo=ET).astimezone(timezone.utc)
    ah_end = datetime(prev_day.year, prev_day.month, prev_day.day, 20, 0, tzinfo=ET).astimezone(timezone.utc)
    for sym in EQUITIES:
        rec = {"feed": feed_used}
        try:
            arr = sorted((bars or {}).get(sym) or [], key=lambda b: b.get("t", ""))
            pre_close = [b for b in arr if _ts(b.get("t")) and _ts(b["t"]) < close_utc]
            ah = [b for b in arr if _ts(b.get("t")) and close_utc <= _ts(b["t"]) < ah_end]
            pre = [b for b in arr if _ts(b.get("t")) and _ts(b["t"]) >= today_4am]
            close = float(pre_close[-1]["c"]) if pre_close else None
            snap = (snaps or {}).get(sym) or {}
            if close is None:                       # fall back to the snapshot's daily bars
                db, pdb = snap.get("dailyBar") or {}, snap.get("prevDailyBar") or {}
                for bar in (db, pdb):
                    t = _ts(bar.get("t")) if bar else None
                    if t and t.astimezone(ET).date() == prev_day and bar.get("c"):
                        close, rec["close_src"] = float(bar["c"]), "daily bar"
                        break
            lt = snap.get("latestTrade") or {}
            last, last_t = (float(lt["p"]), lt.get("t")) if lt.get("p") else (None, None)
            if last is None and arr:
                last, last_t = float(arr[-1]["c"]), arr[-1].get("t")
            rec.update({
                "close_prev": close,
                "after_hours_last": float(ah[-1]["c"]) if ah else None,
                "premarket_last": float(pre[-1]["c"]) if pre else None,
                "premarket_volume": int(sum(b.get("v", 0) for b in pre)) if pre else 0,
                "premarket_high": max(float(b["h"]) for b in pre) if pre else None,
                "premarket_low": min(float(b["l"]) for b in pre) if pre else None,
                "last": last, "last_time_utc": last_t,
            })
            rec["chg"] = round(last - close, 2) if (last is not None and close) else None
            rec["chg_pct"] = _pct(last, close)
            # a "last" from before the close means nothing traded since: say so instead of showing a fake move
            lt_ts = _ts(last_t) if last_t else None
            rec["traded_since_close"] = bool(lt_ts and lt_ts >= close_utc)
        except Exception as e:
            rec["error"] = str(e)[:200]
        out[sym] = rec
    return out


def crypto(prev_day, now_utc):
    """BTC / ETH: price at the prior 4:00 PM ET close vs now, high/low since. Keys optional for crypto."""
    close_utc = close_time_utc(prev_day)
    headers = mdf._alpaca_headers() or {}
    out = {}
    try:
        got, page = {}, None
        for _ in range(10):
            params = {"symbols": ",".join(CRYPTO), "timeframe": "5Min", "start": iso(close_utc - timedelta(minutes=30)),
                      "end": iso(now_utc), "limit": 10000}
            if page:
                params["page_token"] = page
            j = _get(DATA + "/v1beta3/crypto/us/bars", params, headers)
            for sym, arr in (j.get("bars") or {}).items():
                got.setdefault(sym, []).extend(arr or [])
            page = j.get("next_page_token")
            if not page:
                break
    except Exception as e:
        return {"error": str(e)[:200]}
    for sym in CRYPTO:
        arr = sorted(got.get(sym) or [], key=lambda b: b.get("t", ""))
        before = [b for b in arr if _ts(b["t"]) and _ts(b["t"]) < close_utc]
        after = [b for b in arr if _ts(b["t"]) and _ts(b["t"]) >= close_utc]
        at_close = float(before[-1]["c"]) if before else (float(after[0]["o"]) if after else None)
        last = float(arr[-1]["c"]) if arr else None
        out[sym] = {
            "at_close": at_close, "last": last, "last_time_utc": arr[-1]["t"] if arr else None,
            "chg": round(last - at_close, 2) if (last is not None and at_close) else None,
            "chg_pct": _pct(last, at_close),
            "high_since": max(float(b["h"]) for b in after) if after else None,
            "low_since": min(float(b["l"]) for b in after) if after else None,
            "bars": len(after),
        }
    return out


def vix():
    try:
        r = requests.get(RELAY + "/live/vix", timeout=TIMEOUT)
        r.raise_for_status()
        j = r.json()
        return {k: j.get(k) for k in ("last", "prev_close", "pct", "src_time", "source", "generated_utc")}
    except Exception as e:
        return {"error": str(e)[:200]}


def preopen_oi(spot):
    """Morning re-pull of the full-chain OI + the new per-expiry gex fields (no strikes table: that stays nightly)."""
    if not spot:
        return {"error": "no QQQ spot"}
    try:
        rows = mdf.fetch_option_chain(spot=spot)
    except Exception as e:
        return {"error": str(e)[:300]}
    if not rows:
        return {"error": "chain returned no usable rows"}
    g = mdf.compute_gex(rows, spot)
    keep = ("spot", "net_gex", "net_dex", "gamma_ratio", "gamma_flip", "gamma_flip_method", "levels",
            "contracts_used", "oi_by_expiry", "gamma_by_expiry", "gamma_by_bucket", "gamma_bucket_days",
            "gamma_flip_sweep", "gamma_flip_sweep_info", "oi_date", "oi_dates", "oi_fetched_utc", "extras_error",
            "oi_date_by_expiry", "oi_source", "oi_source_info")       # Dec 19 (X3/Y3)
    out = {k: g.get(k) for k in keep if k in g}
    # oi_is_fresh / oi_expected_date (from gex_extras): OCC OI is as of a session's close, published overnight,
    # so before the open the freshest possible value is the PREVIOUS session's.
    for k in ("oi_expected_date", "oi_is_fresh"):
        out[k] = g.get(k)
    return out


def write(name, obj, day):
    paths = []
    text = json.dumps(mdf._sanitize_nan(obj), separators=(",", ":"), allow_nan=False)
    for p in (MD / name, MD / "archive" / day / name):
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text + "\n")
        paths.append(p.relative_to(MD.parent).as_posix())
    return paths


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true", help="run outside the 5:40-6:40 AM PT window")
    ap.add_argument("--no-oi", action="store_true", help="skip the option-chain re-pull")
    a = ap.parse_args()
    force = a.force or os.environ.get("FORCE") == "1"
    now_utc = datetime.now(timezone.utc)
    now_pt = now_utc.astimezone(PT)
    today = now_pt.date()
    mins = now_pt.hour * 60 + now_pt.minute
    if not force:
        if mdf._closed_day(today.isoformat()):
            print("closed day: nothing written", file=sys.stderr)
            return
        if not (WINDOW[0] <= mins < WINDOW[1]):
            print(f"outside the pre-open window ({now_pt:%H:%M} PT): nothing written", file=sys.stderr)
            return
    prev_day = prev_session(today)
    eq = equities(prev_day, today, now_utc)
    snap = {
        "generated_utc": iso(now_utc),
        "generated_pt": now_pt.strftime("%Y-%m-%d %I:%M %p PT"),
        "session_date": today.isoformat(),
        "prev_session": prev_day.isoformat(),
        "ref_close_utc": iso(close_time_utc(prev_day)),
        "note": "testing. Moves are since the prior regular close (1:00 PM PT; 10:00 AM PT on early-close days). "
                "VIX is an index and does not trade overnight: it is the relay's last value, see src_time.",
        "equities": eq,
        "crypto": crypto(prev_day, now_utc),
        "vix": vix(),
    }
    written = write("overnight_snapshot.json", snap, today.isoformat())
    if not a.no_oi:
        q = eq.get("QQQ") if isinstance(eq, dict) else None
        spot = (q or {}).get("last") or (q or {}).get("close_prev")
        oi = {"generated_utc": iso(now_utc), "session_date": today.isoformat(),
              "note": "testing. Pre-open re-pull of QQQ open interest (all expiries <= 30 days, strikes +-10%); "
                      "spot = pre-market last. Option quotes before the open can be stale, so IV-based numbers "
                      "(gamma, flip sweep) are rougher than the open interest itself.",
              "gex": preopen_oi(spot)}
        written += write("preopen_oi.json", oi, today.isoformat())
    for p in written:
        print(p)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:                           # never fail the workflow
        print(f"preopen_snapshot failed: {e}", file=sys.stderr)
