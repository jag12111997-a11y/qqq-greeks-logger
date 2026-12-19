// Mistake spend (Dec 19): what each trading day spent on mistakes that shouldn't be mistakes, from my logged trades.
// Run from the repo root: node market-dash/mistake_spend_build.js  ->  market-dash/mistake_spend.json {date: {...}}
// Inputs: my_trades_list.json (m / exit_m = minutes after 6:30 PT), history/<day>.json SIP 1-min candles -> story_engine.js
// prepare/runDay, live phase at the last COMPLETED 2-min bar before each entry (no lookahead), same as the LEV test.
// Each LOSING trade (row) counts at most once, first match wins:
//   lev  = over leveraging: 2+ contracts held on that contract right after this entry, entered while phase 1 is complete
//          and unresolved (WATCH/CHOP) or after phase 2 / flip (LEG2/FLIP) chasing on the ride's side (ride's direction,
//          price on the ride's side of VWAP) - the two states where size lost money in both periods (LEV1).
//   idea = committed to an idea that never worked: the 3rd or later losing trade IN A ROW on the same side (call/put)
//          that day - kept repeating the same losing idea - AND the live story phase has not changed since the first of
//          those losses (Dec 19 tightening: a new phase = a new idea, not the same one).
//   over = over trading: entered within 10 min of exiting a trade - the same call/put back to back (same side), or
//          switching back and forth (the other side) - AND nothing changed on the chart since that exit: the live phase
//          at the new entry is the same as at the exit (no new PHASE 1 call, no COMPLETE, no PHASE 2 / FLIP in between).
//          Dec 19 tightening ("guessing instead of a congruent idea"); the loose version caught 92% of losing $.
//   Live phase at minute m = runDay phase of the last COMPLETED 2-min bar (BOX before the first close; after 9:00 the
//   last bar's phase, TREND read as RIDE). Days with no candles: no phase test (counted as before) - flagged story:false.
// cash = premium spent (paid x ct x 100) on entries before the day's phase 1 call (first RIDE bar closed; 7:00 if no
//        phase 1 by 9:00 or no candles) vs all premium spent that day.
const fs = require("fs"), path = require("path");
const R = __dirname, SE = require(path.join(R, "story_engine.js"));
const T = JSON.parse(fs.readFileSync(path.join(R, "my_trades_list.json")));
const HD = path.join(R, "history"), M = [];
fs.readdirSync(HD).filter(f => /^20\d\d-\d\d-\d\d\.json$/.test(f)).sort().forEach(f => {
  try { (JSON.parse(fs.readFileSync(path.join(HD, f))).candles || []).forEach(c => M.push(c)); } catch (e) {}
});
const P = SE.prepare(M);
const r2 = x => Math.round(x * 100) / 100;
const hm = m => { const t = 390 + Math.floor(m), h = Math.floor(t / 60), mm = t % 60; return h + ":" + (mm < 10 ? "0" : "") + mm; };
const byDay = {};
T.forEach(t => (byDay[t.date] = byDay[t.date] || []).push(t));
const out = {};
Object.keys(byDay).sort().forEach(d => {
  const L = byDay[d].slice().sort((a, b) => a.m - b.m), s = P.bars[d], st = s ? SE.runDay(s) : null;
  // phase 1 call: first RIDE bar, known when that bar closes
  let cut = 30, by = "7:00", callBar = null;
  if (st) for (let i = 0; i < st.length; i++) if (st[i].phase === "RIDE") { cut = (i + 1) * 2; callBar = SE.ptClock(i); by = "phase 1"; break; }
  // live phase at minute m (no lookahead) - normalised so the 9:00 TREND relabel is not a "change"
  const ph = m => { if (!st) return "?"; const i = Math.min(Math.floor(m / 2) - 1, st.length - 1); if (i < 0) return "BOX";
    const p = st[i].phase; return p === "TREND" ? "RIDE" : p; };
  const same = (a, b) => ph(a) === ph(b);   // phases only move forward, so equal ends = nothing new in between
  const cats = { lev: { usd: 0, n: 0 }, idea: { usd: 0, n: 0 }, over: { usd: 0, n: 0 } }, counted = [];
  let cashBefore = 0, cashAll = 0;
  L.forEach((t, k) => {
    const prem = t.paid * t.ct * 100; cashAll += prem; if (t.m < cut) cashBefore += prem;
    if (!(t.pnl < 0)) return;
    let why = null, note = "", sub = null;
    // a. over leveraging
    if (st && t.m < 150 && Math.floor(t.m / 2) - 1 >= 0) {
      const idx = Math.floor(t.m / 2) - 1, o = st[idx], x = s[idx], dir = t.side === "call" ? 1 : -1;
      const held = L.filter(u => u.side === t.side && u.strike === t.strike && u.m <= t.m && u.exit_m > t.m).reduce((a, u) => a + u.ct, 0);
      if (held >= 2) {
        if (o.phase === "WATCH" || o.phase === "CHOP") { why = "lev"; note = held + " contracts after phase 1 complete (unresolved)"; }
        else if ((o.phase === "LEG2" || o.phase === "FLIP") && o.side === dir && o.side * (x.c - x.vw) > 0) { why = "lev"; note = held + " contracts chasing after " + (o.phase === "LEG2" ? "phase 2" : "the flip"); }
      }
    }
    // b. committed to an idea that never worked: 3rd+ losing trade in a row on the same side
    if (!why) {
      const prev = L.slice(0, k).filter(u => u.side === t.side && u.m < t.m);
      let run = 0; for (let j = prev.length - 1; j >= 0 && prev[j].pnl < 0 && same(prev[j].m, t.m); j--) run++;
      if (run >= 2) { why = "idea"; note = (run + 1) + (run + 1 === 3 ? "rd" : "th") + " losing " + t.side + " in a row, same phase (" + ph(t.m) + ")"; }
    }
    // c. over trading: re-entry within 10 min of an exit - same side (back to back) or the other side (switching)
    if (!why) {
      const ex = L.filter(u => u.m < t.m && u.exit_m <= t.m && t.m - u.exit_m <= 10 && same(u.exit_m, t.m));
      if (ex.length) {
        const same = ex.filter(u => u.side === t.side), u = (same.length ? same : ex).reduce((a, b) => (b.exit_m > a.exit_m ? b : a));
        why = "over"; note = (same.length ? "same " + t.side + " back to back" : "switched from " + u.side + " to " + t.side) + ", " + (t.m - u.exit_m).toFixed(1) + " min after the " + hm(u.exit_m) + " exit, chart unchanged (" + ph(t.m) + ")";
        sub = same.length ? "same" : "switch";
      }
    }
    if (!why) return;
    cats[why].usd += -t.pnl; cats[why].n++;
    if (sub) cats.over[sub] = (cats.over[sub] || 0) + 1;
    counted.push({ t: hm(t.m), side: t.side, strike: t.strike, ct: t.ct, pnl: r2(t.pnl), why: why, note: note });
  });
  const pnl = L.reduce((a, t) => a + t.pnl, 0), spend = cats.lev.usd + cats.idea.usd + cats.over.usd;
  Object.keys(cats).forEach(c => (cats[c].usd = r2(cats[c].usd)));
  out[d] = { pnl: r2(pnl), trades: L.length, spend: r2(spend), n: counted.length, without: r2(pnl + spend),
    lev: cats.lev, idea: cats.idea, over: cats.over, counted: counted,
    cash: { before: r2(cashBefore), total: r2(cashAll), pct: cashAll ? Math.round(cashBefore / cashAll * 100) : 0, by: by, bar: callBar, cut: hm(cut) },
    story: !!st };
});
fs.writeFileSync(path.join(R, "mistake_spend.json"), JSON.stringify(out));
const ks = Object.keys(out);
console.error("mistake_spend.json: " + ks.length + " days, last " + ks[ks.length - 1] + " spend $" + out[ks[ks.length - 1]].spend);
console.log("market-dash/mistake_spend.json");   // the publish list wants the path only
