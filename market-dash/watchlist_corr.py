"""Watchlist correlations (Dec 14): one heatmap per Webull watchlist, computed WITHIN each list.

Reads  market-dash/watchlists.json   (the trader's Webull lists; written by watchlist_sync.py)
Writes market-dash/watchlist_corr.json (per list -> per timeframe -> tickers, matrix, n overlap, returns)

Two ways to feed it bars (the maths is the same for both):
  python market-dash/watchlist_corr.py --yahoo
      Fetch every ticker from Yahoo (yfinance, already installed by market_dash.yml; no key).
      This is the path the 6:45 AM / 3 PM workflow runs use to keep the page fresh.
  python market-dash/watchlist_corr.py --bars DIR [--only LIST_ID:TF ...]
      Use Webull bars that Claude pulled through the Webull MCP tools and saved as
      DIR/<list_id>__<tf>.json = {"SYM": [[iso_time_utc, open, close], ...], ...}
      (bar time = bar START, the Webull/Yahoo convention). Only those blocks are replaced.

Merge rule (never lose a better block): a new (list, timeframe) block replaces the saved one only if it
covers at least as many tickers, or the saved one is more than 3 days old. Each block keeps its own
computed_at + source, so the page can say where every number came from.

Method: log returns; pairwise Pearson on the timestamps BOTH tickers have (crypto trades 24/7, stocks
don't: a stock/crypto pair only uses the stock's hours). Intraday returns only between neighbouring bars
(no overnight jumps). A pair needs MIN_N overlapping returns or it shows blank.
Prints the path it wrote (one line) so a workflow step can publish it.
"""
import argparse
import datetime as dt
import json
import math
import os
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
LISTS_PATH = HERE / "watchlists.json"
OUT_PATH = HERE / "watchlist_corr.json"
ET = ZoneInfo("America/New_York")

# timeframe key -> label, bar seconds, kind, minimum overlapping returns for a pair to count
TFS = {
    "today_1m":  {"label": "today · 1-min",   "sec": 60,    "kind": "today",  "min_n": 30},
    "today_5m":  {"label": "today · 5-min",   "sec": 300,   "kind": "today",  "min_n": 20},
    "hourly_7d": {"label": "hourly · 7 days", "sec": 3600,  "kind": "hourly", "min_n": 20, "days": 7},
    "daily_20d": {"label": "daily · 20 days", "sec": 86400, "kind": "daily",  "min_n": 15, "sessions": 20},
    "daily_60d": {"label": "daily · 60 days", "sec": 86400, "kind": "daily",  "min_n": 40, "sessions": 60},
}
STALE_DAYS = 3

# Webull symbol -> Yahoo symbol where they differ (checked Dec 14 against Webull closes)
YAHOO = {"VIX": "^VIX", "DXY": "DX-Y.NYB", "NDX": "^NDX", "SPX": "^GSPC", "XSP": "^XSP",
         "UNIUSD": "UNI7083-USD", "PEPEUSD": "PEPE24478-USD", "TRUMPUSD": "TRUMP35336-USD",
         "PUMPUSD": "PUMP36507-USD"}


def yahoo_symbol(t):
    s = t["symbol"]
    if s in YAHOO:
        return YAHOO[s]
    if t.get("type") == "crypto" and s.endswith("USD"):
        return s[:-3] + "-USD"
    return s


# ---------------------------------------------------------------- maths
def pearson(xs, ys):
    n = len(xs)
    if n < 3:
        return None
    mx, my = sum(xs) / n, sum(ys) / n
    sxy = sum((a - mx) * (b - my) for a, b in zip(xs, ys))
    sxx = sum((a - mx) ** 2 for a in xs)
    syy = sum((b - my) ** 2 for b in ys)
    if sxx <= 0 or syy <= 0:
        return None
    return max(-1.0, min(1.0, sxy / math.sqrt(sxx * syy)))


def pair_returns(a, b, step):
    """a, b: {key: close}. Returns two aligned lists of log returns between neighbouring shared keys.
    step=None: any gap is fine (daily). step=int: keys are epoch seconds and must be exactly step apart."""
    keys = sorted(set(a) & set(b))
    ra, rb = [], []
    for k0, k1 in zip(keys, keys[1:]):
        if step is not None and k1 - k0 != step:
            continue
        if a[k0] > 0 and a[k1] > 0 and b[k0] > 0 and b[k1] > 0:
            ra.append(math.log(a[k1] / a[k0]))
            rb.append(math.log(b[k1] / b[k0]))
    return ra, rb


def cluster_order(syms, mat):
    """Average-linkage clustering on distance 1 - r; returns the leaf order so similar tickers sit together."""
    n = len(syms)
    if n <= 2:
        return list(range(n))

    def d(i, j):
        r = mat[i][j]
        return 1.0 - (r if r is not None else 0.0)
    clusters = {i: [i] for i in range(n)}
    while len(clusters) > 1:
        best = None
        ids = list(clusters)
        for x in range(len(ids)):
            for y in range(x + 1, len(ids)):
                A, B = clusters[ids[x]], clusters[ids[y]]
                dist = sum(d(i, j) for i in A for j in B) / (len(A) * len(B))
                if best is None or dist < best[0]:
                    best = (dist, ids[x], ids[y])
        _, p, q = best
        A, B = clusters.pop(p), clusters.pop(q)
        # put the closer ends next to each other
        if d(A[-1], B[0]) > d(A[0], B[0]):
            A = A[::-1]
        if d(A[-1], B[-1]) < d(A[-1], B[0]):
            B = B[::-1]
        clusters[p] = A + B
    return next(iter(clusters.values()))


def build_block(series, tf_key, list_tickers, source):
    """series: {sym: {"bars": [(epoch_start, open, close)], "crypto": bool}} for ONE list.
    Returns the block dict, or None if fewer than 2 tickers have data in the window."""
    tf = TFS[tf_key]
    stock_syms = [s for s, v in series.items() if not v["crypto"] and v["bars"]]
    per = {}          # sym -> {key: close}
    first_open = {}   # sym -> price the window return is measured from
    window = ""
    now = dt.datetime.now(dt.timezone.utc)

    if tf["kind"] == "today":
        # latest US session that has stock bars (or the last 6.5 h if the list is all crypto)
        ends = [max(b[0] for b in series[s]["bars"]) for s in stock_syms]
        if ends:
            day = dt.datetime.fromtimestamp(max(ends), ET).date()
            lo = dt.datetime.combine(day, dt.time(9, 30), ET).timestamp()
            hi = dt.datetime.combine(day, dt.time(16, 0), ET).timestamp()
            window = day.isoformat() + " 9:30-16:00 ET"
        else:
            hi = max(b[0] for v in series.values() for b in v["bars"]) + tf["sec"]
            lo = hi - 390 * 60
            window = "last 6.5 h"
        # return base = yesterday's 4 PM ET price (the usual "today %"; for crypto: its price at that moment)
        prev_end = None
        if ends:
            prev_days = sorted({dt.datetime.fromtimestamp(b[0], ET).date() for s in stock_syms
                                for b in series[s]["bars"]} - {day})
            prev_days = [d for d in prev_days if d < day]
            if prev_days:
                prev_end = dt.datetime.combine(prev_days[-1], dt.time(16, 0), ET).timestamp()
        for s, v in series.items():
            bars = [b for b in v["bars"] if lo <= b[0] < hi]
            if len(bars) >= 2:
                per[s] = {b[0] + tf["sec"]: b[2] for b in bars}      # key = bar END
                before = [b for b in v["bars"] if prev_end and prev_end - 4 * 3600 <= b[0] < prev_end]
                first_open[s] = before[-1][2] if before else (bars[0][1] or bars[0][2])
        step = tf["sec"]
    elif tf["kind"] == "hourly":
        # bars are 30-min; sample the close at every full clock hour (stocks 10:00..16:00 ET, crypto 24 h)
        end = max(b[0] for v in series.values() for b in v["bars"]) + 1800
        if stock_syms:
            end = max(max(b[0] for b in series[s]["bars"]) for s in stock_syms) + 1800
        lo = end - tf["days"] * 86400
        window = "last 7 days to " + dt.datetime.fromtimestamp(end, ET).strftime("%Y-%m-%d %H:%M ET")
        for s, v in series.items():
            m = {}
            for b in v["bars"]:
                k = b[0] + 1800
                if lo < k <= end and k % 3600 == 0:
                    m[k] = b[2]
            if len(m) >= 2:
                per[s] = m
                first_open[s] = m[min(m)]
        step = 3600
    else:
        # daily: the last N completed US sessions (+1 base day); crypto gets the same dates
        # a session = a date most of the list's stocks traded (a lone index/currency print on a holiday
        # must not shift everyone's window)
        seen = {}
        for s in stock_syms:
            for day in {dt.datetime.fromtimestamp(b[0], ET).date() for b in series[s]["bars"]}:
                seen[day] = seen.get(day, 0) + 1
        sessions = sorted(d for d, c in seen.items() if c * 2 > len(stock_syms))
        # drop today's bar while the session is still open
        now_et = now.astimezone(ET)
        if sessions and sessions[-1] == now_et.date() and now_et.time() < dt.time(16, 15):
            sessions = sessions[:-1]
        if not sessions:   # all-crypto list: use calendar days
            sessions = sorted({dt.datetime.fromtimestamp(b[0], dt.timezone.utc).date()
                               for v in series.values() for b in v["bars"]})[:-1]
        keep = sessions[-(tf["sessions"] + 1):]
        keepset = set(keep)
        if keep:
            window = keep[0].isoformat() + " to " + keep[-1].isoformat() + " (%d sessions)" % (len(keep) - 1)
        for s, v in series.items():
            m = {}
            for b in v["bars"]:
                day = (dt.datetime.fromtimestamp(b[0], dt.timezone.utc).date() if v["crypto"]
                       else dt.datetime.fromtimestamp(b[0], ET).date())
                if day in keepset:
                    m[day.toordinal()] = b[2]
            if len(m) >= 2:
                per[s] = m
                first_open[s] = m[min(m)]
        step = None

    syms = [t["symbol"] for t in list_tickers if t["symbol"] in per]
    missing = [t["symbol"] for t in list_tickers if t["symbol"] not in per]
    if len(syms) < 2:
        return None
    n = len(syms)
    mat = [[None] * n for _ in range(n)]
    cnt = [[0] * n for _ in range(n)]
    for i in range(n):
        mat[i][i] = 1.0
        for j in range(i + 1, n):
            ra, rb = pair_returns(per[syms[i]], per[syms[j]], step)
            cnt[i][j] = cnt[j][i] = len(ra)
            cnt[i][i] = max(cnt[i][i], len(ra))
            r = pearson(ra, rb) if len(ra) >= tf["min_n"] else None
            mat[i][j] = mat[j][i] = r
    order = cluster_order(syms, mat)
    syms = [syms[i] for i in order]
    mat = [[mat[i][j] for j in order] for i in order]
    cnt = [[cnt[i][j] for j in order] for i in order]
    rets = []
    for s in syms:
        m = per[s]
        last = m[max(m)]
        base = first_open.get(s)
        rets.append(round((last / base - 1) * 100, 2) if base else None)
    pairs = [(mat[i][j], syms[i], syms[j]) for i in range(n) for j in range(i + 1, n) if mat[i][j] is not None]
    together = [[a, b, round(r, 2)] for r, a, b in sorted(pairs, key=lambda p: -p[0])[:3] if r >= 0.3]
    opposite = [[a, b, round(r, 2)] for r, a, b in sorted(pairs, key=lambda p: p[0])[:3] if r <= -0.3]
    return {
        "computed_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": source,
        "window": window,
        "tickers": syms,
        "ret": rets,
        "matrix": [[None if v is None else round(v, 2) for v in row] for row in mat],
        "n": cnt,
        "together": together,
        "opposite": opposite,
        "missing": missing,
    }


# ---------------------------------------------------------------- bar sources
def yahoo_bars(tickers):
    """{webull_symbol: {tf_key: [(epoch_start, open, close)]}} from yfinance."""
    import warnings
    warnings.filterwarnings("ignore")
    import yfinance as yf
    try:
        yf.set_tz_cache_location("/tmp/yf_tz_cache_wl")
    except Exception:
        pass
    plans = {"today_1m": ("1m", "5d"), "today_5m": ("5m", "5d"),
             "hourly_7d": ("30m", "12d"), "daily": ("1d", "6mo")}
    ysyms = {yahoo_symbol(t): t["symbol"] for t in tickers}
    out = {s: {} for s in ysyms.values()}
    for key, (interval, period) in plans.items():
        for ys, ws in ysyms.items():
            try:
                # daily: dividend/split-adjusted closes (Webull's daily bars are adjusted too)
                df = yf.Ticker(ys).history(period=period, interval=interval, prepost=False,
                                           auto_adjust=(key == "daily"))
            except Exception as e:
                print("watchlist_corr: %s %s failed: %s" % (ys, interval, str(e)[:80]), file=sys.stderr)
                continue
            if df is None or df.empty:
                continue
            df = df.dropna(subset=["Close"])
            bars = [(int(ix.timestamp()), float(o), float(c)) for ix, o, c in zip(df.index, df["Open"], df["Close"])]
            if key == "daily":
                out[ws]["daily_20d"] = out[ws]["daily_60d"] = bars
            else:
                out[ws][key] = bars
    return out


def webull_file_bars(path):
    """Webull MCP dump: {"SYM": [[iso_time, open, close], ...]} -> {sym: [(epoch_start, open, close)]}."""
    raw = json.loads(Path(path).read_text())
    out = {}
    for s, rows in raw.items():
        if s.startswith("_"):
            continue
        bars = []
        for t, o, c in rows:
            ts = dt.datetime.fromisoformat(t.replace("Z", "+00:00").replace(".000+0000", "+00:00"))
            bars.append((int(ts.timestamp()), float(o), float(c)))
        out[s] = sorted(bars)
    return out


# ---------------------------------------------------------------- merge + write
def load_json(p, default):
    try:
        return json.loads(Path(p).read_text())
    except Exception:
        return default


def better(new, old):
    if not old:
        return True
    if len(new["tickers"]) >= len(old.get("tickers") or []):
        return True
    try:
        age = dt.datetime.now(dt.timezone.utc) - dt.datetime.fromisoformat(old["computed_at"].replace("Z", "+00:00"))
        return age.days >= STALE_DAYS
    except Exception:
        return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--yahoo", action="store_true")
    ap.add_argument("--bars", help="dir of Webull MCP dumps <list_id>__<tf>.json")
    ap.add_argument("--force", action="store_true", help="replace blocks even if they cover fewer tickers")
    args = ap.parse_args()
    lists = load_json(LISTS_PATH, {}).get("lists") or []
    if not lists:
        print("watchlist_corr: no lists in watchlists.json", file=sys.stderr)
        return 1
    old = load_json(OUT_PATH, {})
    old_lists = {l["id"]: l for l in old.get("lists") or []}
    result = []
    changed = 0
    yb = None
    if args.yahoo:
        uniq = {}
        for l in lists:
            for t in l["tickers"]:
                uniq[t["symbol"]] = t
        yb = yahoo_bars(list(uniq.values()))
    for l in lists:
        prev = old_lists.get(l["id"], {})
        tfs = dict(prev.get("tfs") or {})
        for tf_key in TFS:
            block = None
            if yb is not None:
                series = {t["symbol"]: {"bars": yb.get(t["symbol"], {}).get(tf_key, []),
                                        "crypto": t.get("type") == "crypto"} for t in l["tickers"]}
                block = build_block(series, tf_key, l["tickers"], "Yahoo (yfinance)")
            if args.bars:
                f = Path(args.bars) / ("%s__%s.json" % (l["id"], tf_key))
                if f.exists():
                    wb = webull_file_bars(f)
                    series = {t["symbol"]: {"bars": wb.get(t["symbol"], []), "crypto": t.get("type") == "crypto"}
                              for t in l["tickers"]}
                    block = build_block(series, tf_key, l["tickers"], "Webull (MCP)")
            if block and (args.force or better(block, tfs.get(tf_key))):
                tfs[tf_key] = block
                changed += 1
        result.append({"id": l["id"], "name": l["name"], "default_tf": l.get("default_tf", "daily_20d"),
                       "tfs": tfs})
    doc = {
        "_about": "Correlations WITHIN each Webull watchlist. Built by market-dash/watchlist_corr.py from "
                  "watchlists.json. Refresh: workflow (Yahoo) at 6:45 AM + 3 PM PT, or say 'update my watchlist'.",
        "generated_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "method": "log returns; pairwise Pearson on timestamps both tickers share (stock/crypto pairs use stock "
                  "hours only); intraday returns only between neighbouring bars; daily = completed sessions. "
                  "ret = % change over the window (today: since the prior session's 4 PM ET close; "
                  "hourly/daily: from the first close in the window).",
        "timeframes": {k: {"label": v["label"], "min_n": v["min_n"]} for k, v in TFS.items()},
        "lists": result,
    }
    OUT_PATH.write_text(json.dumps(doc, separators=(",", ":"), ensure_ascii=False))
    print("watchlist_corr: %d blocks updated" % changed, file=sys.stderr)
    if changed:
        print("market-dash/watchlist_corr.json")   # the publish step reads this line
    return 0


if __name__ == "__main__":
    sys.exit(main())
