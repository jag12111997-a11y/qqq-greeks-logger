/* Nov 29 ui agent: expected 6:45–9:00 range from the ATM 0DTE straddle (queue D3, simple version). Size only, never direction.
   Straddle = call mid + put mid at the strike nearest spot, from the FIRST logger snapshot at or after 6:31:00 PT
   (never the 6:25–6:30 pre-open rows: they run ~1.49× too high). Reads the logger's am CSVs the same way v92_card.js does.
   STRADDLE_GAUGE.load(base, day) -> Promise<{ straddle, strike, spot, at (PT "6:31"), t (unix s) } | null>
   STRADDLE_GAUGE.pick(callsCsvText, putsCsvText, day) -> same, synchronous (used by scripts/straddle_mult_check.js)
   MULT / LOW / HIGH: median and middle half of (6:45–9:00 range) / (6:31 straddle), measured Nov 29 by scripts/straddle_mult_check.js
   on 35 mornings Oct 8–Nov 25 (median 1.374 → 1.35; Oct 1.37, Nov 1.34). Before Oct 8 the logger had no 6:31 snapshot. */
(function (root) {
  "use strict";
  var G = { MULT: 1.35, LOW: 1.08, HIGH: 1.75, N: 35, SPAN: "Oct 8–Nov 25", FROM_MIN: 391, TO_MIN: 400 };   // snapshot must be 6:31–6:40 PT (minutes after midnight)
  var fmt = new Intl.DateTimeFormat("en-US", { timeZone: "America/Los_Angeles", hour: "numeric", minute: "2-digit", hour12: false });
  function ptMin(ts) { var p = {}; fmt.formatToParts(new Date(ts * 1000)).forEach(function (x) { p[x.type] = x.value; }); return (Number(p.hour) % 24) * 60 + Number(p.minute); }
  function rows(txt, day) {
    if (!txt) return [];
    var L = String(txt).trim().split("\n"), h = L[0].split(","), ix = {}; h.forEach(function (k, i) { ix[k.trim()] = i; });
    if (ix.run_time == null || ix.strike == null || ix.bid == null || ix.ask == null) return [];
    var out = [];
    for (var i = 1; i < L.length; i++) {
      var v = L[i].split(","); if (v[ix.expiration] !== day) continue;
      var n = function (k) { var x = ix[k] == null ? null : v[ix[k]]; return x === "" || x == null ? null : Number(x); };
      var t = Date.parse(String(v[ix.run_time]).replace(" ", "T") + "Z") / 1000; if (!isFinite(t)) continue;   // run_time is UTC
      out.push({ t: t, rt: Math.floor(t / 60),   // group calls + puts by the minute (the two files can be stamped a second apart)
                 spot: n("spot"), strike: n("strike"), bid: n("bid"), ask: n("ask") });
    }
    return out;
  }
  function mid(r) { return r && r.bid != null && r.ask != null && r.bid >= 0 && r.ask > 0 && r.ask >= r.bid ? (r.bid + r.ask) / 2 : null; }
  // straddle at the first snapshot at or after 6:31 PT (none by 6:40 = no gauge: a later straddle has less morning left in it) that has a usable call+put pair at the strike nearest spot
  G.pick = function (callsTxt, putsTxt, day) {
    var from = G.FROM_MIN, to = G.TO_MIN, C = rows(callsTxt, day), P = rows(putsTxt, day), byRt = {};
    C.forEach(function (r) { (byRt[r.rt] = byRt[r.rt] || { t: r.t, c: {}, p: {}, spot: r.spot }).c[r.strike] = r; });
    P.forEach(function (r) { var s = (byRt[r.rt] = byRt[r.rt] || { t: r.t, c: {}, p: {}, spot: r.spot }); s.p[r.strike] = r; if (s.spot == null) s.spot = r.spot; });
    var snaps = Object.keys(byRt).map(function (k) { return byRt[k]; }).filter(function (s) { var m = ptMin(s.t); return m >= from && m <= to; })
      .sort(function (a, b) { return a.t - b.t; });
    for (var i = 0; i < snaps.length; i++) {
      var s = snaps[i]; if (s.spot == null || !isFinite(s.spot)) continue;
      var ks = Object.keys(s.c).map(Number).filter(function (k) { return s.p[k] && mid(s.c[k]) != null && mid(s.p[k]) != null; });
      if (!ks.length) continue;
      ks.sort(function (a, b) { return Math.abs(a - s.spot) - Math.abs(b - s.spot) || a - b; });
      var k = ks[0], cm = mid(s.c[k]), pm = mid(s.p[k]), m = ptMin(s.t);
      return { straddle: cm + pm, call: cm, put: pm, strike: k, spot: s.spot, t: s.t, at: Math.floor(m / 60) + ":" + (m % 60 < 10 ? "0" : "") + (m % 60) };
    }
    return null;
  };
  function getText(url) {
    if (typeof fetch === "undefined") return Promise.resolve(null);
    var ac = typeof AbortController !== "undefined" ? new AbortController() : null, tm = ac ? setTimeout(function () { ac.abort(); }, 20000) : null;
    return fetch(url, ac ? { signal: ac.signal, cache: "no-cache" } : { cache: "no-cache" }).then(function (r) { return r.ok ? r.text() : null; })
      .catch(function () { return null; }).finally(function () { if (tm) clearTimeout(tm); });
  }
  // same paths as v92_card.js csvQuotes: <base>../data/<day>/am/qqq_greeks_{calls,puts}_<day>_am.csv
  G.load = function (base, day) {
    var d = base + "../data/" + day + "/am/", q = "?t=" + Math.floor(Date.now() / 60000);
    return Promise.all([getText(d + "qqq_greeks_calls_" + day + "_am.csv" + q), getText(d + "qqq_greeks_puts_" + day + "_am.csv" + q)])
      .then(function (r) { return r[0] && r[1] ? G.pick(r[0], r[1], day) : null; }).catch(function () { return null; });
  };
  G.ptMin = ptMin;
  if (typeof module !== "undefined" && module.exports) module.exports = G; else root.STRADDLE_GAUGE = G;
})(typeof window !== "undefined" ? window : this);
