/* Morning story engine (Dec 15 2026).
   One plain-English line for the QQQ chart, built ONLY from the Dec 15 momentum-to-chop research rules
   (regime_timeline/FINDINGS.md). Every number is computed from bars up to the current 2-min bar (no peeking).
   Same file runs on the site (window.StoryEngine) and in the backtest (node require).

   Rules (from the research, 2-min bars, RTH, 6:30-9:00 PT):
   - Momentum bar: close outside the 1-sigma VWAP band, same side of SMA17, ROC(9) same side of 0 and of its 5-bar MA.
   - Ride starts: first momentum bar whose volume >= the 20-day average for that 2-min slot.
   - Ride ends: first 2-min bar that trades through VWAP ("back at VWAP").
   - After that: SECOND LEG = a close beyond the ride's extreme; FLIP = a close 2 sigma past VWAP on the other side;
     otherwise GRIND.  No VWAP touch by 9:00 = TREND. */
(function (root) {
  "use strict";
  var FLOOR = 0.10;      // sigma floor, % of price
  var RV = (typeof process !== "undefined" && process.env && process.env.STORY_RV) ? +process.env.STORY_RV : 1.0;  // relative volume needed to start a ride
  var WIN = 75;          // 2-min bars from 6:30 to 9:00 PT
  var ET_FMT = null;

  function etParts(t) {
    if (!ET_FMT) ET_FMT = new Intl.DateTimeFormat("en-US", { timeZone: "America/New_York", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
    var p = {}; ET_FMT.formatToParts(new Date(t * 1000)).forEach(function (x) { p[x.type] = x.value; });
    return { date: p.year + "-" + p.month + "-" + p.day, mins: (+p.hour) * 60 + (+p.minute) - 570 };
  }
  function ptClock(barIdx) {               // bar start -> "7:12"
    var m = 390 + barIdx * 2, h = Math.floor(m / 60), mm = m % 60;
    return h + ":" + (mm < 10 ? "0" : "") + mm;
  }

  // minute candles (any number of days, RTH) -> { dates:[...], bars:{date:[2-min bars with indicators]} }
  function prepare(minute) {
    var byDay = {}, order = [];
    minute.slice().sort(function (a, b) { return a.time - b.time; }).forEach(function (c) {
      var e = etParts(c.time);
      if (e.mins < 0 || e.mins >= 390) return;
      if (!byDay[e.date]) { byDay[e.date] = []; order.push(e.date); }
      byDay[e.date].push({ t: c.time, m: e.mins, o: +c.open, h: +c.high, l: +c.low, c: +c.close, v: +c.volume || 0 });
    });
    var all = [], bars = {};
    order.forEach(function (d) {
      var cv = 0, cpv = 0, cp2v = 0, cur = null, out = [];
      byDay[d].forEach(function (x) {
        var tp = (x.h + x.l + x.c) / 3;
        cv += x.v; cpv += tp * x.v; cp2v += tp * tp * x.v;
        var b = Math.floor(x.m / 2);
        if (!cur || cur.b !== b) { cur = { date: d, b: b, t: x.t, o: x.o, h: x.h, l: x.l, c: x.c, v: 0 }; out.push(cur); }
        cur.h = Math.max(cur.h, x.h); cur.l = Math.min(cur.l, x.l); cur.c = x.c; cur.v += x.v;
        var vw = cv ? cpv / cv : x.c;
        cur.vw = vw; cur.sd = Math.sqrt(Math.max(cv ? cp2v / cv - vw * vw : 0, 0));
      });
      bars[d] = out; out.forEach(function (x) { all.push(x); });
    });
    // SMA17, ROC9, ROC 5-MA on the continuous 2-min series (prior sessions seed it)
    for (var i = 0; i < all.length; i++) {
      var x = all[i];
      if (i >= 16) { var s = 0; for (var k = i - 16; k <= i; k++) s += all[k].c; x.sma17 = s / 17; } else x.sma17 = NaN;
      x.roc = i >= 9 ? 100 * (x.c / all[i - 9].c - 1) : NaN;
      if (i >= 13) { var r = 0; for (var q = i - 4; q <= i; q++) r += all[q].roc; x.rocma = r / 5; } else x.rocma = NaN;
      x.sde = Math.max(x.sd, FLOOR / 100 * x.c);
    }
    // relative volume: same 2-min slot, mean of the prior 20 sessions that have it (needs 5)
    order.forEach(function (d, di) {
      bars[d].forEach(function (x) {
        var vs = [];
        for (var j = di - 1; j >= 0 && j >= di - 20; j--) {
          var hit = null; bars[order[j]].some(function (y) { if (y.b === x.b) { hit = y; return true; } return false; });
          if (hit) vs.push(hit.v);
        }
        x.vnorm = vs.length >= 5 ? vs.reduce(function (a, b) { return a + b; }, 0) / vs.length : NaN;
        x.rvol = x.vnorm > 0 ? x.v / x.vnorm : NaN;
      });
    });
    return { dates: order, bars: bars };
  }

  function mom(x, d) {
    return d * (x.c - (x.vw + d * x.sde)) > 0 && d * (x.c - x.sma17) > 0 && d * x.roc > 0 && d * (x.roc - x.rocma) > 0;
  }

  // The story at every 2-min bar of one session. Returns [{bar, clock, phase, side, line, why, flags}]
  function runDay(s, opts) {
    var rv = (opts && opts.rv) || RV;
    var out = [], st = -1, d = 0, k = -1, E = NaN, e = -1, opn = s.length ? s[0].o : NaN, verdict = null, done = null;
    for (var i = 0; i < s.length && i < WIN; i++) {
      var x = s[i], o = { bar: i, clock: ptClock(i), phase: "BOX", side: 0, line: "", why: "", flags: {} };
      if (st < 0) {
        var dd = mom(x, 1) ? 1 : (mom(x, -1) ? -1 : 0);
        if (dd && (isNaN(x.rvol) || x.rvol >= rv)) { st = i; d = dd; }
      }
      if (st < 0) {
        o.line = "BOX · no ride yet";
        o.why = "No 2-min bar has closed outside the 1σ band with the 17, ROC and volume all agreeing.";
      } else if (k < 0) {
        // riding: extreme so far, look for the VWAP touch (not on the start bar)
        if (i > st && x.l <= x.vw && x.vw <= x.h) k = i;
        if (k < 0) {
          var segE = NaN; for (var j = st; j <= i; j++) { var p = d < 0 ? s[j].l : s[j].h; if (isNaN(segE) || d * (p - segE) > 0) { segE = p; e = j; } }
          E = segE;
          var sig = d * (E - s[e].vw) / s[e].sde, exc = 100 * d * (E - opn) / opn;
          o.phase = "RIDE"; o.side = d; o.flags = { sigma: sig, exc: exc };
          o.line = (d < 0 ? "SELLERS ON" : "BUYERS ON") + " since " + ptClock(st) + " · " + Math.abs(E - opn).toFixed(2) + " from open";
          o.why = "Ride started " + ptClock(st) + ". Median 12 min (IQR 6–42) from ride start to the trip back to VWAP." +
            (sig > 2.2 ? " Stretched " + sig.toFixed(2) + "σ: after the trip back to VWAP, a new extreme came 3 of 23 times (by the close, in-sample)." : "");
        }
      }
      if (k >= 0 && k === i) {
        // the touch bar: the verdict
        var sg = d * (E - s[e].vw) / s[e].sde, ex = 100 * d * (E - opn) / opn, early = 2 * k <= 60;
        var big = ex >= 0.6 && ex < 1.64, str = sg > 2.2;
        verdict = { k: k, early: early, big: big, stretched: str, sigma: sg, exc: ex, E: E };
      }
      if (k >= 0 && !done && i > k) {
        if (d * (x.c - E) > 0) done = { kind: "B", at: i };
        else if (-d * (x.c - x.vw) >= 2 * x.sde) done = { kind: "C", at: i };
      }
      if (k >= 0) {
        var v = verdict, warn = [];
        if (v.big) warn.push("a 1.64% (~$" + (0.0164 * opn).toFixed(0) + ") move from the open came 0 of 23 times after a big ride got back to VWAP (in-sample)");
        if (v.stretched) warn.push("stretched " + v.sigma.toFixed(2) + "σ rides made a new extreme only 3 of 23 times (by the close, in-sample)");
        o.side = d; o.flags = { early: v.early, big: v.big, stretched: v.stretched, sigma: v.sigma, exc: v.exc };
        if (done) {
          o.phase = done.kind === "B" ? "LEG2" : "FLIP";
          o.line = done.kind === "B" ? "SECOND LEG · new " + (d < 0 ? "low" : "high") + " past " + v.E.toFixed(2) + " at " + ptClock(done.at)
                                     : "FLIP · 2σ past VWAP the other way at " + ptClock(done.at);
          o.why = done.kind === "B" ? "Closed beyond the first ride's extreme." : "Closed 2σ beyond VWAP on the other side.";
        } else if (!v.early) {
          o.phase = "CHOP";
          o.line = "CHOP · back at VWAP after 7:30 → range plays";
          o.why = "Late touches (after 7:30) ground to 9:00 in 18 of 24 mornings (in-sample)." + (warn.length ? " Also: " + warn.join("; ") + "." : "");
        } else if (v.stretched) {
          o.phase = "WATCH";
          o.line = "BACK AT VWAP " + ptClock(v.k) + " · new " + (d < 0 ? "low" : "high") + " / flip / neither — see odds";
          o.why = "Early touch after a " + v.sigma.toFixed(2) + "σ stretch: by 9:00 it flipped 2σ the other way 10 of 15 times, ground 2, new extreme 3 (in-sample; walk-forward the stretch added no edge, so go by the odds row)." + (v.big ? " And " + warn[0] + "." : "");
        } else if (v.big) {
          o.phase = "WATCH";
          o.line = "BACK AT VWAP " + ptClock(v.k) + " · toss-up, don't hold for a 1.64% move";
          o.why = "Early touch after a big ride, 13 past mornings by 9:00 (in-sample): grind 3 · another leg 5 · flip 5. " + warn[0].charAt(0).toUpperCase() + warn[0].slice(1) + ".";
        } else {
          o.phase = "WATCH";
          o.line = "BACK AT VWAP " + ptClock(v.k) + " · watch for another leg or a flip";
          o.why = "Early touches (by 7:30) with no stretch and no big ride went another leg or flipped 33 of 37 times; only 4 ground (in-sample).";
        }
      }
      out.push(o);
    }
    // 9:00 with no VWAP touch -> trend
    if (s.length >= WIN && st >= 0 && k < 0 && out.length) {
      var last = out[out.length - 1]; last.phase = "TREND";
      last.line = "TREND · never back to VWAP by 9:00 (16 of 101 mornings)"; last.why = "The ride never traded back through VWAP.";
    }
    return out;
  }

  // what actually happened by 9:00, for grading
  function outcome(s, story) {
    var last = story[story.length - 1];
    if (!last) return null;
    return last.phase;
  }

  // ---- Odds (Dec 15): of past mornings in the same state, what happened between now and 9:00 ----
  // State = phase x 30-min clock bucket (0 = 6:30-7:00 ... 4 = 8:30-9:00) x at most one flag (ODDS_CFG.flags).
  // Fallback: flag cell -> phase x clock -> phase; n < ODDS_CFG.min everywhere -> no odds. Built by story_odds_build.js.
  var ODDS_Q = { BOX: ["ride"], RIDE: ["ext", "vwap"], WATCH: ["leg2", "flip", "none"], CHOP: ["leg2", "flip", "none"] };
  // flags: walk-forward tests (story_odds_build.js) found no flag that beats plain phase x clock, so none is used.
  // weak: questions that do not clearly beat the always-base-rate baseline (walk-forward Brier skill < 0.05): shown, labelled.
  var ODDS_CFG = { flags: { BOX: "none", RIDE: "none", WATCH: "none", CHOP: "none" }, min: 10, drop: [],
    weak: ["BOX.ride", "WATCH.leg2", "WATCH.flip", "WATCH.none", "CHOP.leg2", "CHOP.flip", "CHOP.none"] };
  function oddsFlag(row, f) {
    var g = row.flags || {};
    if (f === "stretch") return row.phase === "RIDE" ? g.sigma > 2.2 : !!g.stretched;
    if (f === "big") return row.phase === "RIDE" ? (g.exc >= 0.6 && g.exc < 1.64) : !!g.big;
    return false;
  }
  function oddsKeys(row, cfg) {            // finest cell first
    if (!row || !ODDS_Q[row.phase] || row.bar >= WIN - 1) return [];
    var f = ((cfg || ODDS_CFG).flags || {})[row.phase] || "none", c = Math.min(4, Math.floor(row.bar / 15)), k = [];
    if (f !== "none") k.push(row.phase + "|" + c + "|" + f + "=" + (oddsFlag(row, f) ? 1 : 0));
    k.push(row.phase + "|" + c); k.push(row.phase);
    return k;
  }
  // One complete morning -> samples. A sample is taken when a cell is entered (first time that day), so a day counts
  // once per cell, not once per bar. y = what happened from the next bar to 9:00 (0/1 per question).
  function oddsSamples(s, st, cfg) {
    var out = [], seen = {}, rs = -1;
    if (s.length < WIN || st.length < WIN) return out;
    var fin = st[WIN - 1].phase;
    for (var i = 0; i < WIN - 1; i++) {
      var o = st[i];
      if (rs < 0 && o.phase !== "BOX") rs = i;
      var keys = oddsKeys(o, cfg), fresh = keys.filter(function (k) { return !seen[k]; });
      if (!fresh.length) continue;
      var y = {}, j;
      if (o.phase === "BOX") { y.ride = 0; for (j = i + 1; j < WIN; j++) if (st[j].phase !== "BOX") { y.ride = 1; break; } }
      else if (o.phase === "RIDE") {
        var d = o.side, E = NaN;
        for (j = rs; j <= i; j++) { var p = d < 0 ? s[j].l : s[j].h; if (isNaN(E) || d * (p - E) > 0) E = p; }
        y.ext = 1; y.vwap = 0;
        for (j = i + 1; j < WIN; j++) { if (d * (s[j].c - E) > 0) y.ext = 0; if (s[j].l <= s[j].vw && s[j].vw <= s[j].h) y.vwap = 1; }
      } else { y.leg2 = fin === "LEG2" ? 1 : 0; y.flip = fin === "FLIP" ? 1 : 0; y.none = 1 - y.leg2 - y.flip; }
      out.push({ bar: i, phase: o.phase, isNew: fresh[0] === keys[0], fresh: fresh, y: y, row: o });
      fresh.forEach(function (k) { seen[k] = 1; });
    }
    return out;
  }
  function oddsTable(sampleLists, cfg) {   // [[samples of day 1], ...] -> {flags, min, drop, cells:{key:{n, q:x...}}}
    cfg = cfg || ODDS_CFG;
    var cells = {};
    sampleLists.forEach(function (L) { L.forEach(function (sm) { sm.fresh.forEach(function (k) {
      var c = cells[k] || (cells[k] = { n: 0 }); c.n++;
      Object.keys(sm.y).forEach(function (q) { c[q] = (c[q] || 0) + sm.y[q]; });
    }); }); });
    return { flags: cfg.flags, min: cfg.min, drop: cfg.drop || [], weak: cfg.weak || [], cells: cells };
  }
  // Odds for one runDay row: [{q, label, short, pct, x, n, cell, weak}] ([] when no cell has n >= min).
  function odds(row, table) {
    if (!row || !table || !table.cells) return [];
    var keys = oddsKeys(row, table), min = table.min || 10, c = null, key = null;
    for (var i = 0; i < keys.length; i++) { var t = table.cells[keys[i]]; if (t && t.n >= min) { c = t; key = keys[i]; break; } }
    if (!c) return [];
    var lo = row.side < 0, L = { ride: "Ride by 9:00", ext: lo ? "Low in" : "High in", vwap: "Back to VWAP", leg2: lo ? "New low" : "New high", flip: "Flip", none: "Neither" },
      S = { ride: "Ride", vwap: "VWAP", leg2: lo ? "New lo" : "New hi", none: "None" };
    return ODDS_Q[row.phase].filter(function (q) { return (table.drop || []).indexOf(row.phase + "." + q) < 0; }).map(function (q) {
      var x = c[q] || 0;
      return { q: q, label: L[q], short: S[q] || L[q], pct: Math.round(100 * x / c.n), x: x, n: c.n, cell: key, weak: (table.weak || []).indexOf(row.phase + "." + q) >= 0 };
    });
  }

  var API = { prepare: prepare, runDay: runDay, ptClock: ptClock, outcome: outcome, etParts: etParts, mom: mom,
    ODDS_Q: ODDS_Q, ODDS_CFG: ODDS_CFG, oddsKeys: oddsKeys, oddsSamples: oddsSamples, oddsTable: oddsTable, odds: odds };
  if (typeof module !== "undefined" && module.exports) module.exports = API; else root.StoryEngine = API;
})(typeof window !== "undefined" ? window : this);
