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
          o.line = "PHASE 1 " + (d < 0 ? "↓ · sellers" : "↑ · buyers") + " since " + ptClock(st) + " · " + Math.abs(E - opn).toFixed(2) + " from open";
          o.why = "Ride started " + ptClock(st) + ". " + (d < 0 ? "Low" : "High") + " so far " + E.toFixed(2) + " (" + ptClock(e) + "). Odds: past mornings at this point of a ride, updated each 2-min close.";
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
        // Dec 15 wording: phase 1 complete at the touch, then PHASE 2 (engine LEG2) or FLIP. Phase logic unchanged.
        var v = verdict, lo = d < 0 ? "low" : "high";
        o.side = d; o.flags = { early: v.early, big: v.big, stretched: v.stretched, sigma: v.sigma, exc: v.exc, E: v.E };
        if (done) {
          o.phase = done.kind === "B" ? "LEG2" : "FLIP";
          o.line = done.kind === "B" ? "PHASE 2 · new " + lo + " " + (d < 0 ? s[done.at].l : s[done.at].h).toFixed(2) + " at " + ptClock(done.at)
                                     : "FLIP · 2σ past VWAP the other way at " + ptClock(done.at);
          o.why = done.kind === "B" ? "A 2-min close past the phase 1 " + lo + " (" + v.E.toFixed(2) + ")." : "A 2-min close 2σ past VWAP on the other side.";
        } else {
          o.phase = v.early ? "WATCH" : "CHOP";
          o.line = "PHASE 1 COMPLETE · back at VWAP " + ptClock(v.k) + (v.early ? "" : " → chop / range plays");   // after 7:30: kept (honest test 82%)
          o.why = "Back through VWAP " + ptClock(v.k) + ". Phase 2 = a close past " + v.E.toFixed(2) + "; flip = a close 2σ past VWAP the other way.";
        }
      }
      out.push(o);
    }
    // 9:00 with no VWAP touch -> trend
    if (s.length >= WIN && st >= 0 && k < 0 && out.length) {
      var last = out[out.length - 1]; last.phase = "TREND";
      last.line = "TREND · never back to VWAP by 9:00"; last.why = "The ride never traded back through VWAP.";
    }
    return out;
  }

  // what actually happened by 9:00, for grading
  function outcome(s, story) {
    var last = story[story.length - 1];
    if (!last) return null;
    return last.phase;
  }

  // ---- Morning odds (Dec 15 phase 1; Dec 16: every completed 2-min close from phase 1 start to 9:00) ----
  // Groups: RIDE (phase 1), P1C (phase 1 complete, unresolved: WATCH/CHOP), POST (after PHASE 2 / FLIP).
  // RIDE  ext  = "Low in" / "High in": no later 2-min CLOSE beyond the ride's extreme-so-far before 9:00.
  //       vwap = "Back to VWAP": a later 2-min bar trades through VWAP before 9:00.
  // P1C   p2 = the first resolution before 9:00 is a close beyond the phase 1 extreme (PHASE 2);
  //       flip = it is a close 2σ past VWAP the other way (FLIP); none = neither by 9:00. (p2+flip+none = 1, same order as runDay)
  // POST  hi = a later 2-min close above the session high so far; lo = a later close below the session low so far;
  //       back = a later bar trades through VWAP; if the close now is inside the 1σ band (floored σ), a close outside
  //       the band must come first and the touch must be on a later bar.
  // Each odds = plain average of three cell rates: 2-min slot (bar), 10-min slot (bar/5), 30-min slot (bar/15, max 4).
  // A cell with n = 0 uses the group (phase) rate. A day counts once per cell (at its first bar in that cell).
  // Built by story_odds_build.js (story_odds.json); past days: walk-forward in story_history.json.
  var ODDS_Q = { RIDE: ["ext", "vwap"], P1C: ["p2", "flip", "none"], POST: ["hi", "lo", "back"] };
  var ODDS_CFG = { min: 10 };              // no odds until the group cell has 10 past mornings
  function oddsGroup(row) {
    if (!row) return null;
    var p = row.phase;
    return p === "RIDE" ? "RIDE" : (p === "WATCH" || p === "CHOP") ? "P1C" : (p === "LEG2" || p === "FLIP") ? "POST" : null;
  }
  function oddsKeys(row) {                 // [2-min, 10-min, 30-min, group]
    var g = oddsGroup(row);
    if (!g || row.bar >= WIN - 1) return [];
    return [g + "|2|" + row.bar, g + "|10|" + Math.floor(row.bar / 5), g + "|30|" + Math.min(4, Math.floor(row.bar / 15)), g];
  }
  // One complete morning -> one sample per bar per new cell. y = what happened from the next bar to 9:00 (0/1).
  function oddsSamples(s, st) {
    var out = [], seen = {}, rs = -1;
    if (s.length < WIN || st.length < WIN) return out;
    for (var i = 0; i < WIN - 1; i++) {
      var o = st[i];
      if (rs < 0 && o.phase !== "BOX") rs = i;
      var keys = oddsKeys(o), fresh = keys.filter(function (k) { return !seen[k]; });
      if (!fresh.length) continue;
      var g = oddsGroup(o), d = o.side, E = NaN, y, j;
      if (g === "RIDE") {
        y = { ext: 1, vwap: 0 };
        for (j = rs; j <= i; j++) { var p = d < 0 ? s[j].l : s[j].h; if (isNaN(E) || d * (p - E) > 0) E = p; }
        for (j = i + 1; j < WIN; j++) { if (d * (s[j].c - E) > 0) y.ext = 0; if (s[j].l <= s[j].vw && s[j].vw <= s[j].h) y.vwap = 1; }
      } else if (g === "P1C") {
        E = o.flags.E; y = { p2: 0, flip: 0, none: 1 };
        for (j = i + 1; j < WIN; j++) {
          if (d * (s[j].c - E) > 0) { y.p2 = 1; y.none = 0; break; }
          if (-d * (s[j].c - s[j].vw) >= 2 * s[j].sde) { y.flip = 1; y.none = 0; break; }
        }
      } else {
        var H = -Infinity, L = Infinity;
        for (j = 0; j <= i; j++) { H = Math.max(H, s[j].h); L = Math.min(L, s[j].l); }
        var left = Math.abs(s[i].c - s[i].vw) > s[i].sde;
        y = { hi: 0, lo: 0, back: 0 };
        for (j = i + 1; j < WIN; j++) {
          if (s[j].c > H) y.hi = 1;
          if (s[j].c < L) y.lo = 1;
          if (!y.back) {
            if (left && s[j].l <= s[j].vw && s[j].vw <= s[j].h) y.back = 1;
            else if (!left && Math.abs(s[j].c - s[j].vw) > s[j].sde) left = true;
          }
        }
      }
      out.push({ bar: i, phase: o.phase, g: g, fresh: fresh, y: y, row: o });
      fresh.forEach(function (k) { seen[k] = 1; });
    }
    return out;
  }
  function oddsTable(sampleLists, cfg) {   // [[samples of day 1], ...] -> {min, cells:{key:{n, q...}}}
    var cells = {};
    sampleLists.forEach(function (L) { L.forEach(function (sm) { sm.fresh.forEach(function (k) {
      var c = cells[k] || (cells[k] = { n: 0 }); c.n++;
      Object.keys(sm.y).forEach(function (q) { c[q] = (c[q] || 0) + sm.y[q]; });
    }); }); });
    return { min: (cfg || ODDS_CFG).min, cells: cells };
  }
  // Raw blended probabilities for one row: {g, n, q...} or null (no group / no past mornings in the group).
  function oddsP(row, table) {
    var keys = oddsKeys(row), g = oddsGroup(row), base = keys.length && table && table.cells ? table.cells[g] : null;
    if (!base || !base.n) return null;
    var out = { g: g, n: base.n };
    ODDS_Q[g].forEach(function (q) {
      var t = 0;
      for (var i = 0; i < 3; i++) { var c = table.cells[keys[i]]; t += c && c.n ? (c[q] || 0) / c.n : (base[q] || 0) / base.n; }
      out[q] = t / 3;
    });
    return out;
  }
  function oddsLabels(g, side) {           // [{q, label, short}] for a group
    var lo = side < 0;
    if (g === "RIDE") return [{ q: "ext", label: lo ? "Low in" : "High in", short: lo ? "Low in" : "High in" }, { q: "vwap", label: "Back to VWAP", short: "VWAP" }];
    if (g === "P1C") return [{ q: "p2", label: "Phase 2", short: "P2" }, { q: "flip", label: "Flip", short: "Flip" }, { q: "none", label: "Neither", short: "Neither" }];
    if (g === "POST") return [{ q: "hi", label: "New high by 9:00", short: "New hi" }, { q: "lo", label: "New low by 9:00", short: "New lo" }, { q: "back", label: "Back to VWAP by 9:00", short: "VWAP" }];
    return [];
  }
  // Odds shown in the box: [{q, g, label, short, pct}] ([] outside 6:30-8:58 after phase 1 starts, or < min past mornings).
  function odds(row, table) {
    var p = oddsP(row, table);
    if (!p || p.n < ((table && table.min) || ODDS_CFG.min)) return [];
    return oddsLabels(p.g, row.side).map(function (x) { return { q: x.q, g: p.g, label: x.label, short: x.short, pct: Math.round(100 * p[x.q]) }; });
  }

  // ---- Exit marks (Dec 16, user: "is there a way to mark that on the chart?" -> both directions, the version that passed EXIT_TEST.md) ----
  // 6:30-9:00 PT, completed 2-min closes, each direction on its own (d = -1 down / +1 up):
  // "½" = close >= 2σ past RTH VWAP in direction d (z <= -2 down, z >= +2 up) -> sell half.
  // "OUT" = first LATER close with ROC(9) on the wrong side of its 5-bar MA (down: ROC > MA, up: ROC < MA) -> sell the rest.
  // One ½ per stretch: direction d arms again only after its OUT (at the next 2σ close after the OUT bar).
  // s = one session's 2-min bars (prepare), n = bars to use (replay cut / completed bars). Causal: bar i uses bars <= i only.
  // Returns { marks: [{kind:"half"|"out", dir, bar, clock, t, h, l, c}] } in bar order.
  function exitMarks(s, n) {
    var res = { marks: [] };
    if (!s || !s.length) return res;
    var lim = Math.min(s.length, WIN, n == null ? Infinity : n), open = { "-1": -1, "1": -1 };
    for (var i = 0; i < lim; i++) {
      var x = s[i];
      [-1, 1].forEach(function (d) {
        var mk = { dir: d, bar: i, clock: ptClock(i + 1), t: x.t, h: x.h, l: x.l, c: x.c };
        if (open[d] < 0) {
          if (d * (x.c - x.vw) >= 2 * x.sde) { open[d] = i; mk.kind = "half"; res.marks.push(mk); }
        } else if (i > open[d] && d * (x.roc - x.rocma) < 0) { open[d] = -1; mk.kind = "out"; res.marks.push(mk); }
      });
    }
    return res;
  }

  var API = { prepare: prepare, runDay: runDay, ptClock: ptClock, outcome: outcome, etParts: etParts, mom: mom, exitMarks: exitMarks,
    ODDS_Q: ODDS_Q, ODDS_CFG: ODDS_CFG, oddsKeys: oddsKeys, oddsGroup: oddsGroup, oddsLabels: oddsLabels, oddsSamples: oddsSamples, oddsTable: oddsTable, oddsP: oddsP, odds: odds };
  if (typeof module !== "undefined" && module.exports) module.exports = API; else root.StoryEngine = API;
})(typeof window !== "undefined" ? window : this);
