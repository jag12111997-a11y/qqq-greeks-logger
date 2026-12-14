"""Watchlist quant rows (Dec 14): the OLD watchlist view's numbers, for every ticker in the trader's Webull lists.

Reads  market-dash/watchlists.json      (the Webull lists; written by watchlist_sync.py)
Writes market-dash/watchlist_quant.json (one row per ticker + a short daily series per ticker)

The row for each ticker is built by market_dash_fetch.fetch_watchlist() itself (same code, same maths:
day %, 5D / 1M / 3M, YTD, z20 / z60, realised vol, Sharpe, vol drag), run over the Webull tickers instead of
the fixed WATCHLIST, with three differences that keep this script on public Yahoo data only:
  * the unofficial `webull` package is blocked before market_dash_fetch is imported, so every daily-close
    read takes fetch_watchlist's own yfinance fallback (period 4mo; the same path the main pipeline already
    uses for DXY / VXN);
  * the Alpaca daily-bar read is switched off (no keys in this step; Alpaca would only change the source of
    "day %" for plain stocks, not the maths);
  * crypto (XXXUSD) and index/currency codes (^VIX, DX-Y.NYB, ^NDX, ^GSPC, ^XSP) are sampled on QQQ's Yahoo session
    dates (the close of each session date, like watchlist_corr.py), so 5D / 1M / z20 / vol / day % mean the same span
    as for QQQ and the daily series line up with QQQ's.
QQQ is always included (the vs-QQQ reference), even when no list holds it.
Rows whose Yahoo closes sit on a coarse price grid (micro-priced coins: PEPE, SHIB, BONK) get a data_warning.

The page uses these rows for tickers the old view does not have; tickers the old view has keep the old
view's own row (same numbers, live prices), so a ticker never shows two different values on one page.

  python market-dash/watchlist_quant.py           (about 1-2 min; Yahoo via yfinance, no key)
Prints the path it wrote (one line) so a workflow step can publish it.
"""
import datetime as dt
import json
import os
import sys
import time
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
LISTS_PATH = HERE / "watchlists.json"
OUT_PATH = HERE / "watchlist_quant.json"
ET = ZoneInfo("America/New_York")
SERIES_LEN = 64          # sessions of daily closes kept per ticker (small charts use 60, vs-QQQ needs 25)
KEEP_DAYS = 5            # a ticker Yahoo fails on keeps its previous row this long (marked kept_from)

# never load the unofficial Webull client: market_dash_fetch tries `from webull import webull` at import
sys.modules["webull"] = None
import market_dash_fetch as mdf          # noqa: E402
from watchlist_corr import yahoo_symbol  # noqa: E402  (one Webull->Yahoo map for both watchlist scripts)

mdf._WB = None
mdf._alpaca_daily_last_prev = lambda ticker: (None, None)

_FRAMES = {}      # yahoo symbol -> daily DataFrame (period 4mo, the call _daily_closes makes)
_CRYPTO = set()   # crypto yahoo symbols (24/7)
_SAMPLED = set()  # yahoo symbols sampled on QQQ's US session dates: crypto + index/currency codes (^VIX, DX-Y.NYB, ...),
                  # whose Yahoo histories carry extra dates (e.g. ^VIX 2026-08-14, 09-07, 11-26) that put 5D/1M/day % a session off
_SESSIONS = []    # US session dates (from QQQ)


def _frame(ys):
    if ys not in _FRAMES:
        df = None
        try:
            df = mdf.yf.Ticker(ys).history(period="4mo", interval="1d")
            if df is not None and not df.empty:
                df = df.dropna(subset=["Close"])
        except Exception as e:
            print("watchlist_quant: %s failed: %s" % (ys, str(e)[:80]), file=sys.stderr)
            df = None
        _FRAMES[ys] = df if df is not None and not df.empty else None
    return _FRAMES[ys]


def _dated(ys):
    """[(date, close)] newest-last; crypto only on US session dates."""
    df = _frame(ys)
    if df is None:
        return []
    out = [(ix.date(), float(c)) for ix, c in zip(df.index, df["Close"]) if c == c]
    if ys in _SAMPLED and _SESSIONS:
        keep = set(_SESSIONS)
        out = [p for p in out if p[0] in keep]
    return out


def _daily_closes(ticker, count=70):
    # same list _daily_closes' yfinance path returns (period 4mo, NaN dropped); count is ignored there too
    return [c for _, c in _dated(ticker)]


_orig_pct = mdf.pct_change_last_two


def _pct_change_last_two(ticker):
    if ticker in _SAMPLED:
        closes = _daily_closes(ticker)
        if len(closes) < 2 or not closes[-2]:
            return None, None, None
        return closes[-1], closes[-2], (closes[-1] / closes[-2] - 1.0) * 100.0
    return _orig_pct(ticker)


mdf._daily_closes = _daily_closes
mdf.pct_change_last_two = _pct_change_last_two


def load_json(p, default):
    try:
        return json.loads(Path(p).read_text())
    except Exception:
        return default


def main():
    lists = load_json(LISTS_PATH, {}).get("lists") or []
    if not lists:
        print("watchlist_quant: no lists in watchlists.json", file=sys.stderr)
        return 1
    old_names = {sym: name for _t, sym, name in mdf.WATCHLIST}
    uniq = {}
    for l in lists:
        for t in l["tickers"]:
            uniq.setdefault(t["symbol"], t)
    if "QQQ" not in uniq:
        uniq["QQQ"] = {"symbol": "QQQ", "name": "Invesco QQQ Trust", "type": "etf"}
    ysym = {s: yahoo_symbol(t) for s, t in uniq.items()}
    for s, t in uniq.items():
        if t.get("type") == "crypto":
            _CRYPTO.add(ysym[s])
        if t.get("type") == "crypto" or not ysym[s].replace("-", "").isalpha():
            _SAMPLED.add(ysym[s])

    # session calendar = QQQ's daily dates
    q = _frame("QQQ")
    if q is None:
        print("watchlist_quant: Yahoo returned no QQQ bars; keeping the last file", file=sys.stderr)
        return 1
    _SESSIONS[:] = [ix.date() for ix in q.index]

    # rows: market_dash_fetch.fetch_watchlist() over the Webull tickers (QQQ first)
    order = ["QQQ"] + sorted(s for s in uniq if s != "QQQ")
    saved = mdf.WATCHLIST
    try:
        mdf.WATCHLIST = [(ysym[s], s, old_names.get(s) or uniq[s].get("name") or s) for s in order]
        rows = mdf.fetch_watchlist()
    finally:
        mdf.WATCHLIST = saved

    now = dt.datetime.now(dt.timezone.utc)
    stamp = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    old = load_json(OUT_PATH, {})
    old_rows, old_series = old.get("rows") or {}, old.get("series") or {}
    out_rows, out_series, unmapped, kept, coarse = {}, {}, [], [], []
    for r in rows:
        s = r["symbol"]
        pts = _dated(r["ticker"])
        if r.get("last") is None or not pts:
            prev = old_rows.get(s)
            try:
                age = now - dt.datetime.fromisoformat((prev.get("kept_from") or old.get("generated_utc")).replace("Z", "+00:00"))
            except Exception:
                age = None
            if prev and prev.get("last") is not None and age is not None and age.days < KEEP_DAYS:
                prev = dict(prev)
                prev.setdefault("kept_from", old.get("generated_utc"))
                out_rows[s] = prev
                if s in old_series:
                    out_series[s] = old_series[s]
                kept.append(s)
            else:
                unmapped.append({"symbol": s, "yahoo": r["ticker"], "why": r.get("error") or "Yahoo returned no daily bars"})
            continue
        r.pop("error", None)
        r["crypto_session_sampled"] = True if r["ticker"] in _CRYPTO else None
        if r["crypto_session_sampled"] is None:
            del r["crypto_session_sampled"]
        if r["ticker"] in _SAMPLED and r["ticker"] not in _CRYPTO:
            r["session_sampled"] = True
        if r.get("last") is not None and abs(r["last"]) < 0.01:
            # fetch_watchlist rounds last to 4 decimals, which zeroes micro-priced coins (PEPE, SHIB, BONK)
            r["last"] = float("%.6g" % pts[-1][1])
        out_rows[s] = r
        ser, prev_c = [], None
        for d, c in pts[-(SERIES_LEN + 1):]:
            if prev_c:
                ser.append([d.isoformat(), float("%.7g" % c), round((c / prev_c - 1) * 100, 3)])
            prev_c = c
        out_series[s] = ser
        # Yahoo serves some micro-priced coins on a coarse price grid (PEPE: the same 4e-06 close day after day):
        # many unchanged closes make every number for that ticker unreliable, so say so on the row
        flat = sum(1 for p in ser[-60:] if p[2] == 0)
        if len(ser) >= 20 and flat > 0.25 * len(ser[-60:]):
            r["data_warning"] = "Yahoo price too coarse: %d of the last %d closes unchanged" % (flat, len(ser[-60:]))
            r["name"] = "⚠ Yahoo price too coarse"
            coarse.append(s)

    if "QQQ" not in out_rows or len(out_rows) < 2:
        print("watchlist_quant: too little data (%d rows); keeping the last file" % len(out_rows), file=sys.stderr)
        return 1
    mapping = {s: ysym[s] for s in order if ysym[s] != s}
    doc = {
        "_about": "Old-watchlist-view numbers for every ticker in the Webull lists. Built by "
                  "market-dash/watchlist_quant.py from watchlists.json with market_dash_fetch.fetch_watchlist() "
                  "(Yahoo via yfinance). Refresh: workflow at 6:45 AM + 3 PM PT (and manual runs).",
        "generated_utc": stamp,
        "computed_at": stamp,
        "source": "Yahoo (yfinance) via market_dash_fetch.fetch_watchlist()",
        "session_last": _SESSIONS[-1].isoformat() if _SESSIONS else None,
        "method": "Same maths as the old watchlist view (market_dash_fetch.fetch_watchlist): day % = last vs prior "
                  "daily close (QQQ/SPY/GLD/USO/EWY/TLT: freshest pre/post-market print vs prior close); 5D/1M/3M = "
                  "change over 5/21/63 sessions; z20/z60 = (last - mean)/sd of the last 20/60 closes; vol = realised, "
                  "last 21 daily returns, annualised (252); Sharpe, vol drag and YTD over the ~4-month Yahoo window "
                  "(fetch_watchlist's Yahoo fallback). Crypto and index/currency codes (^VIX, DX-Y.NYB...) are read on QQQ's session dates so their spans match stocks'. "
                  "series = last " + str(SERIES_LEN) + " session closes with daily %.",
        "mapping": mapping,
        "unmapped": unmapped,
        "kept_previous": kept,
        "coarse_prices": coarse,
        "rows": out_rows,
        "series": out_series,
    }
    tmp = OUT_PATH.with_suffix(".json.tmp")   # a timeout mid-write must never leave a half file for the publisher
    tmp.write_text(json.dumps(mdf._sanitize_nan(doc), separators=(",", ":"), ensure_ascii=False))
    os.replace(tmp, OUT_PATH)
    print("watchlist_quant: %d rows (%d kept from last run, %d unmapped: %s)"
          % (len(out_rows), len(kept), len(unmapped), ", ".join(u["symbol"] for u in unmapped) or "none"), file=sys.stderr)
    print("market-dash/watchlist_quant.json")   # the publish step reads this line
    return 0


if __name__ == "__main__":
    sys.exit(main())
