// Nightly (gex_history.yml): rebuild story_history.json, the morning story line for every saved session (site chart "Morning story" layer). Usage: node story_backfill.js <history dir> <qqq_candle_history.json> <out.json>
// Past days use the saved full-volume (SIP) bars, the same bars the research used. Days missing from history
// (e.g. today) use the site's live feed (IEX) and are marked feed:"iex".
const fs = require("fs"), path = require("path");
const SE = require("./story_engine.js");
const [HD, IEXF, OUT] = process.argv.slice(2);
const sipM = [];
fs.readdirSync(HD).filter(f => /^20\d\d-\d\d-\d\d\.json$/.test(f)).sort().forEach(f => {
  (JSON.parse(fs.readFileSync(path.join(HD, f))).candles || []).forEach(c => sipM.push(c));
});
const P = { sip: SE.prepare(sipM), iex: SE.prepare(JSON.parse(fs.readFileSync(IEXF)).minute) };
const days = {}, warm = [];
// Phase 1 odds (Dec 15): walk-forward, so a past day only sees odds built from full-volume mornings BEFORE it.
const oddsDays = P.sip.dates.filter(d => { const s = P.sip.bars[d]; return s && s.length >= 75 && !s.some(x => isNaN(x.sma17)) && !s.slice(0, 75).some(x => isNaN(x.vnorm)); })
  .map(d => ({ d, smp: SE.oddsSamples(P.sip.bars[d], SE.runDay(P.sip.bars[d])) }));
const oddsBefore = d => SE.oddsTable(oddsDays.filter(x => x.d < d).map(x => x.smp));
function one(feed, d) {
  const s = P[feed].bars[d];
  if (!s || s.length < 2 || s.some(x => isNaN(x.sma17))) return null;
  if (s.slice(0, 75).some(x => isNaN(x.vnorm))) { warm.push(feed + " " + d); return null; }   // <5 prior sessions: no volume norm, story not real
  const st = SE.runDay(s), T = oddsBefore(d);
  const phases = [], p1 = [], odl = [];
  st.forEach((o, i) => {
    const prev = phases[phases.length - 1];
    if (!prev || prev.phase !== o.phase || prev.line !== o.line) phases.push({ at: o.clock, phase: o.phase, side: o.side, line: o.line, why: o.why });
    const od = SE.odds(o, T);   // from phase 1 start to 9:00: the odds shown once this 2-min bar has closed
    if (od.length && od[0].g === "RIDE") p1.push({ at: o.clock, ext: od[0].pct, vwap: od[1].pct });
    if (od.length) { const e = { at: o.clock, g: od[0].g, side: o.side }; od.forEach(x => { e[x.q] = x.pct; }); odl.push(e); }
  });
  const iT = st.findIndex(o => ["CHOP", "WATCH", "LEG2", "FLIP"].includes(o.phase));
  const call = iT >= 0 ? st[iT] : null, last = st[st.length - 1];
  const complete = s.length >= 75;
  const end = complete ? { CHOP: "grind", WATCH: "grind", LEG2: "second leg", FLIP: "flip", TREND: "trend", RIDE: "trend", BOX: "no ride" }[last.phase] : null;
  let right = null;
  if (complete && call) {
    if (call.phase === "CHOP") right = end === "grind";
    else if (call.phase === "WATCH") right = (call.flags.stretched || call.flags.big) ? null : end !== "grind";   // stretched early touch: no claim since Dec 15 (walk-forward found no edge)
  }
  return { feed, complete, open: s[0].o, phases, call: call ? call.line : null, call_at: call ? call.clock : null, by_nine: end, call_right: right, now: last.line, p1, od: odl };
}
P.sip.dates.forEach(d => { const r = one("sip", d); if (r) days[d] = r; });
P.iex.dates.forEach(d => { if (!days[d]) { const r = one("iex", d); if (r) days[d] = r; } });
const keys = Object.keys(days).sort();
const graded = keys.map(k => days[k]).filter(r => r.call_right !== null && r.feed === "sip");
const out = { built_utc: new Date().toISOString(), note: "Story line per morning (6:30-9:00 PT). Rules: regime_timeline research, Dec 15 2026. Counts in the why texts are in-sample. p1 = phase 1 odds shown at each 2-min bar of the ride (at = bar start; shown when that bar closes), walk-forward (built only from full-volume mornings before that day): ext = Low in / High in %, vwap = Back to VWAP %. od = every odds shown from phase 1 start to 9:00 (walk-forward): g RIDE {ext, vwap}, P1C after PHASE 1 COMPLETE {p2, flip, none}, POST after PHASE 2 / FLIP {hi, lo, back}; definitions in story_odds.json.",
  warmup_skipped: warm, calls_graded: graded.length, calls_right: graded.filter(r => r.call_right).length, days: {} };
keys.forEach(k => out.days[k] = days[k]);
fs.writeFileSync(OUT, JSON.stringify(out));
console.log("warm-up skipped:", warm.join(", "));
console.log(keys.length, "days", keys[0], "→", keys[keys.length - 1], "| calls graded", out.calls_graded, "right", out.calls_right);
const t = days[keys[keys.length - 1]]; console.log(keys[keys.length - 1], t.feed, t.phases.map(p => p.at + " " + p.line).join(" | "));
