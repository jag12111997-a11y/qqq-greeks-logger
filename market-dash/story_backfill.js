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
// Odds row (Dec 15): walk-forward, so a past day only sees odds built from full-volume mornings BEFORE it.
const oddsDays = P.sip.dates.filter(d => { const s = P.sip.bars[d]; return s && s.length >= 75 && !s.some(x => isNaN(x.sma17)) && !s.slice(0, 75).some(x => isNaN(x.vnorm)); })
  .map(d => ({ d, smp: SE.oddsSamples(P.sip.bars[d], SE.runDay(P.sip.bars[d]), SE.ODDS_CFG) }));
const oddsBefore = d => SE.oddsTable(oddsDays.filter(x => x.d < d).map(x => x.smp), SE.ODDS_CFG);
function one(feed, d) {
  const s = P[feed].bars[d];
  if (!s || s.length < 2 || s.some(x => isNaN(x.sma17))) return null;
  if (s.slice(0, 75).some(x => isNaN(x.vnorm))) { warm.push(feed + " " + d); return null; }   // <5 prior sessions: no volume norm, story not real
  const st = SE.runDay(s), T = oddsBefore(d);
  const phases = [];
  st.forEach((o, i) => {
    const prev = phases[phases.length - 1];
    if (!prev || prev.phase !== o.phase || prev.line !== o.line) {
      const p = { at: o.clock, phase: o.phase, side: o.side, line: o.line, why: o.why }, od = SE.odds(o, T);
      if (od.length) p.odds = od.map(x => ({ l: x.label, s: x.short, p: x.pct, x: x.x, n: x.n, w: x.weak ? 1 : 0 }));
      phases.push(p);
    }
  });
  const iT = st.findIndex(o => ["CHOP", "WATCH", "LEG2", "FLIP"].includes(o.phase));
  const call = iT >= 0 ? st[iT] : null, last = st[st.length - 1];
  const complete = s.length >= 75;
  const end = complete ? { CHOP: "grind", WATCH: "grind", LEG2: "second leg", FLIP: "flip", TREND: "trend", RIDE: "trend", BOX: "no ride" }[last.phase] : null;
  let right = null;
  if (complete && call) {
    if (call.phase === "CHOP") right = end === "grind";
    else if (call.phase === "WATCH") right = /see odds|toss-up/.test(call.line) ? null : end !== "grind";   // stretched early touch: no claim since Dec 15 (walk-forward found no edge)
  }
  return { feed, complete, open: s[0].o, phases, call: call ? call.line : null, call_at: call ? call.clock : null, by_nine: end, call_right: right, now: last.line };
}
P.sip.dates.forEach(d => { const r = one("sip", d); if (r) days[d] = r; });
P.iex.dates.forEach(d => { if (!days[d]) { const r = one("iex", d); if (r) days[d] = r; } });
const keys = Object.keys(days).sort();
const graded = keys.map(k => days[k]).filter(r => r.call_right !== null && r.feed === "sip");
const out = { built_utc: new Date().toISOString(), note: "Story line per morning (6:30-9:00 PT). Rules: regime_timeline research, Dec 15 2026. Counts in the why texts are in-sample. phases[].odds = the odds row shown at that bar, walk-forward (built only from full-volume mornings before that day; l label, s short label, p %, x of n, w 1 = no clear edge over the base rate).",
  warmup_skipped: warm, calls_graded: graded.length, calls_right: graded.filter(r => r.call_right).length, days: {} };
keys.forEach(k => out.days[k] = days[k]);
fs.writeFileSync(OUT, JSON.stringify(out));
console.log("warm-up skipped:", warm.join(", "));
console.log(keys.length, "days", keys[0], "→", keys[keys.length - 1], "| calls graded", out.calls_graded, "right", out.calls_right);
const t = days[keys[keys.length - 1]]; console.log(keys[keys.length - 1], t.feed, t.phases.map(p => p.at + " " + p.line).join(" | "));
