"""Watchlist sync (Dec 14): turn a raw Webull MCP pull into market-dash/watchlists.json.

Re-sync is manual ("update my watchlist" -> Claude re-pulls). Full procedure: /home/claude/mine/watchlist/SYNC.md
  1. Claude calls the Webull MCP read tools ONLY (get_watchlists, get_watchlist_instruments for every list,
     get_instruments for ETF flags / to try ID-only items) and saves them as one raw JSON:
       {"pulled_at": iso, "watchlists": [{name, watchlist_id}], "instruments": {list_id: [items]},
        "etf_symbols": [..]}
  2. python3 market-dash/watchlist_sync.py RAW.json        -> writes market-dash/watchlists.json
  3. python3 market-dash/watchlist_corr.py --yahoo         -> writes market-dash/watchlist_corr.json
No network, no keys. Never edits the Webull lists.
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "watchlists.json"

INDEX_EXCHANGES = {"CBOE_CSMI", "INDEXNASDAQ", "SP", "CURRENCY_DELAY", "INDEXSP", "INDEXDJX", "INDEXCBOE"}
# the trader's chosen default timeframe per list (Dec 14); a new list starts on daily 20 days
DEFAULT_TF = {
    "24b9d30a10384feca8d1305944de5973": "daily_20d",   # ♾️  (+ today 5-min one tap away)
    "69782cd3d2f422161d1d5998": "today_1m",            # °♡♥︎♡♥︎♡°
    "69d70991a534cd0000295f8c": "today_5m",            # 🕷️
    "a685652bbfce41b3b3b16f6871cdf1e8": "hourly_7d",   # 👑
    "6abc500ae3110300009728ef": "daily_60d",           # Wealth
    "6939b892627279519e4cca58": "daily_60d",           # ?¿?¿?¿♡
    "51af8823f13241b09e767e5dfca1eb7b": "daily_60d",   # )*
    "698e2a53e3b1680000de58d8": "daily_60d",           # ————————-
}
# page order = the trader's order above (the rest follow in Webull's own order)
ORDER = list(DEFAULT_TF)
BARS_CATEGORY = {"crypto": "US_CRYPTO", "index": "US_INDEX", "etf": "US_ETF", "stock": "US_STOCK"}


def kind(item, etfs):
    ex = item.get("exchange_code") or ""
    if ex == "CCC":
        return "crypto"
    if ex in INDEX_EXCHANGES:
        return "index"
    if item.get("symbol") in etfs:
        return "etf"
    return "stock"


def main(raw_path):
    raw = json.loads(Path(raw_path).read_text())
    etfs = set(raw.get("etf_symbols") or [])
    lists, skipped, not_shown = [], [], []
    for wl in raw["watchlists"]:
        lid, name = wl["watchlist_id"], wl["name"]
        items = raw.get("instruments", {}).get(lid)
        if items is None:
            skipped.append({"name": name, "id": lid, "reason": "not pulled"})
            continue
        tickers = []
        for it in items:
            if not it.get("symbol"):
                not_shown.append({"list": name, "instrument_id": it.get("instrument_id"),
                                  "reason": "Webull gave only an ID, no symbol; get_instruments could not resolve it "
                                            "(10-digit IDs like this are usually option contracts)"})
                continue
            if any(t["symbol"] == it["symbol"] for t in tickers):
                continue
            k = kind(it, etfs)
            tickers.append({"symbol": it["symbol"], "name": it.get("name") or it["symbol"],
                            "exchange": it.get("exchange_code") or "", "type": k,
                            "instrument_id": it.get("instrument_id"), "bars_category": BARS_CATEGORY[k]})
        if not items:
            skipped.append({"name": name, "id": lid, "reason": "empty list"})
        elif len(tickers) < 2:
            skipped.append({"name": name, "id": lid,
                            "reason": ("only one ticker (%s): nothing to correlate" % tickers[0]["symbol"])
                            if tickers else "no item with a symbol"})
        else:
            lists.append({"name": name, "id": lid, "default_tf": DEFAULT_TF.get(lid, "daily_20d"), "tickers": tickers})
    lists.sort(key=lambda l: ORDER.index(l["id"]) if l["id"] in ORDER else len(ORDER))
    doc = {
        "_sync": "Manual re-sync: say 'update my watchlist'. Claude pulls the lists with the Webull MCP read tools "
                 "(get_watchlists, get_watchlist_instruments, get_instruments), saves the raw pull, then runs "
                 "`python3 market-dash/watchlist_sync.py RAW.json` (this file) and "
                 "`python3 market-dash/watchlist_corr.py --yahoo` (the heatmaps). Steps: /home/claude/mine/watchlist/SYNC.md",
        "synced_at": raw.get("pulled_at"),
        "source": "Webull account watchlists (read-only MCP pull)",
        "lists": lists,
        "skipped_lists": skipped,
        "not_shown": not_shown,
    }
    OUT.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n")
    print("watchlist_sync: %d lists, %d tickers, %d lists skipped, %d items not shown" % (
        len(lists), sum(len(l["tickers"]) for l in lists), len(skipped), len(not_shown)), file=sys.stderr)
    print("market-dash/watchlists.json")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(2)
    sys.exit(main(sys.argv[1]))
