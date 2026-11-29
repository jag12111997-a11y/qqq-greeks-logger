// Nov 29 ui agent: checks the header's "6:45–9:00 ≈ straddle × M" multiple on the saved days.
// For each day with logger am CSVs + market-dash/history/<day>.json candles:
//   straddle = ATM 0DTE call mid + put mid at the first snapshot at/after 6:31 PT (market-dash/straddle_gauge.js, the same code the page runs)
//   range    = high − low of the 1-min QQQ candles 6:45–8:59 PT (6:45 through the bar that ends at 9:00)
// Prints the median and middle half of range / straddle, all days and by month. Run: node scripts/straddle_mult_check.js
"use strict";
var fs = require("fs"), path = require("path"), G = require("../market-dash/straddle_gauge.js");
var root = path.join(__dirname, ".."), out = [], skipped = [];
function q(a, p) { var s = a.slice().sort(function (x, y) { return x - y; }), i = (s.length - 1) * p, lo = Math.floor(i); return s[lo] + (s[Math.ceil(i)] - s[lo]) * (i - lo); }
fs.readdirSync(path.join(root, "data")).sort().forEach(function (d) {
  var am = path.join(root, "data", d, "am"), c = path.join(am, "qqq_greeks_calls_" + d + "_am.csv"), p = path.join(am, "qqq_greeks_puts_" + d + "_am.csv"),
      h = path.join(root, "market-dash", "history", d + ".json");
  if (!fs.existsSync(c) || !fs.existsSync(p) || !fs.existsSync(h)) return;
  var s = G.pick(fs.readFileSync(c, "utf8"), fs.readFileSync(p, "utf8"), d); if (!s || !(s.straddle > 0)) { skipped.push(d); return; }   // no 6:31–6:40 snapshot
  var j = JSON.parse(fs.readFileSync(h, "utf8")), hi = -Infinity, lo = Infinity, n = 0;
  (j.candles || []).forEach(function (k) { var m = G.ptMin(k.time); if (m >= 405 && m < 540) { hi = Math.max(hi, k.high); lo = Math.min(lo, k.low); n++; } });
  if (n < 100) return;
  out.push({ d: d, at: s.at, straddle: s.straddle, range: hi - lo, r: (hi - lo) / s.straddle });
});
var all = out;
function line(lab, a) { var r = a.map(function (x) { return x.r; }); if (!r.length) return; console.log(lab + ": n " + r.length + " · median " + q(r, .5).toFixed(3) + " · middle half " + q(r, .25).toFixed(2) + "–" + q(r, .75).toFixed(2) + "× · 10th–90th " + q(r, .1).toFixed(2) + "–" + q(r, .9).toFixed(2)); }
if (process.argv.indexOf("-v") > 0) out.forEach(function (x) { console.log(x.d, x.at, "straddle", x.straddle.toFixed(2), "range", x.range.toFixed(2), "×" + x.r.toFixed(2)); });
line("all days", all);
Array.from(new Set(all.map(function (x) { return x.d.slice(0, 7); }))).forEach(function (m) { line("  " + m, all.filter(function (x) { return x.d.slice(0, 7) === m; })); });
line("Oct 8+ (1-min logging)", all.filter(function (x) { return x.d >= "2026-10-08"; }));
console.log("skipped (no snapshot 6:31–6:40): " + skipped.length + (skipped.length ? " (" + skipped[0] + " … " + skipped[skipped.length - 1] + ")" : ""));
console.log("page uses: ×" + G.MULT + " (middle half " + G.LOW + "–" + G.HIGH + "×)");
