// Nightly (gex_history.yml, before story_backfill): odds table for the morning story (6:30-9:00 PT) -> story_odds.json.
// For each story state (phase x 30-min clock bucket x one flag), how past mornings in that state ended by 9:00.
// Built from ALL full-volume (SIP) sessions in history/ with a complete 6:30-9:00 morning; also reports a walk-forward
// calibration (odds for day D from days before D only) against the always-base-rate baseline.
// Usage: node story_odds_build.js <history dir> <out.json> [qqq_candle_history.json (optional: replay today's IEX morning)]
// No dependencies. Uses story_engine.js from the same folder (oddsSamples / oddsTable / odds).
const fs = require("fs"), path = require("path");
const SE = require(path.join(__dirname, "story_engine.js"));
const [HD, OUT, IEXF] = process.argv.slice(2);
const WIN = 75, SPLIT = "2026-11-01";

const sipM = [];
fs.readdirSync(HD).filter(f => /^20\d\d-\d\d-\d\d\.json$/.test(f)).sort().forEach(f => {
  (JSON.parse(fs.readFileSync(path.join(HD, f))).candles || []).forEach(c => sipM.push(c));
});
const P = SE.prepare(sipM);
const days = [];   // complete, warmed-up SIP mornings, in date order
P.dates.forEach(d => {
  const s = P.bars[d];
  if (!s || s.length < WIN || s.some(x => isNaN(x.sma17)) || s.slice(0, WIN).some(x => isNaN(x.vnorm))) return;
  days.push({ d, s, st: SE.runDay(s) });
});

// Walk-forward calibration for one config: predictions are made once per day per state change (entry into the finest cell).
function calibrate(cfg) {
  const smp = days.map(x => SE.oddsSamples(x.s, x.st, cfg)), preds = [];
  const cfgND = { flags: cfg.flags, min: cfg.min, drop: [] };
  days.forEach((x, i) => {
    if (!i) return;
    const T = SE.oddsTable(smp.slice(0, i), cfgND);
    smp[i].forEach(sm => {
      if (!sm.isNew) return;
      const base = T.cells[sm.phase];
      SE.odds(sm.row, T).forEach(o => {
        preds.push({ d: x.d, per: x.d < SPLIT ? "Jul-Oct" : "Nov-Dec", q: sm.phase + "." + o.q, p: o.x / o.n, b: base[o.q] / base.n, y: sm.y[o.q], lvl: o.cell.split("|").length });
      });
    });
  });
  const res = {};
  [...new Set(preds.map(p => p.q))].sort().forEach(q => {
    res[q] = {};
    ["all", "Jul-Oct", "Nov-Dec"].forEach(per => {
      const L = preds.filter(p => p.q === q && (per === "all" || p.per === per));
      if (!L.length) return;
      const bs = L.reduce((a, p) => a + (p.p - p.y) ** 2, 0) / L.length, bb = L.reduce((a, p) => a + (p.b - p.y) ** 2, 0) / L.length;
      const buckets = [0, 1, 2, 3, 4].map(k => {
        const B = L.filter(p => Math.min(4, Math.floor(p.p * 5)) === k);
        return { range: (k * 20) + "-" + (k * 20 + 20) + "%", n: B.length, pred: B.length ? +(100 * B.reduce((a, p) => a + p.p, 0) / B.length).toFixed(0) : null, actual: B.length ? +(100 * B.reduce((a, p) => a + p.y, 0) / B.length).toFixed(0) : null };
      });
      res[q][per] = { n: L.length, hit: L.reduce((a, p) => a + p.y, 0), brier: +bs.toFixed(4), brier_base: +bb.toFixed(4), skill: +(1 - bs / bb).toFixed(3), buckets };
    });
  });
  return res;
}

const cfg = SE.ODDS_CFG;
const table = SE.oddsTable(days.map(x => SE.oddsSamples(x.s, x.st, cfg)), cfg);
const calib = calibrate(cfg);
// Flag choice report (all walk-forward, all periods): which single flag per phase calibrates best.
const flagCmp = {};
["none", "stretch", "big"].forEach(f => {
  const c = calibrate({ flags: { BOX: "none", RIDE: f, WATCH: f, CHOP: f }, min: cfg.min, drop: [] });
  Object.keys(c).forEach(q => { (flagCmp[q] = flagCmp[q] || {})[f] = c[q].all ? { brier: c[q].all.brier, base: c[q].all.brier_base, skill: c[q].all.skill, n: c[q].all.n } : null; });
});
const out = {
  built_utc: new Date().toISOString(),
  note: "Morning story odds (6:30-9:00 PT). Of past full-volume mornings in the same state, how many did X between that bar and 9:00. Counts are days (a day counts once per state). Live odds use every session here; past days on the chart use walk-forward odds (earlier days only) saved in story_history.json.",
  days_used: days.length, first: days.length ? days[0].d : null, last: days.length ? days[days.length - 1].d : null,
  definitions: {
    state: "phase (BOX, RIDE, WATCH = back at VWAP by 7:30, CHOP = back at VWAP after 7:30) x 30-min clock bucket (0 = 6:30-7:00 ... 4 = 8:30-9:00, by 2-min bar start) x the phase's flag (flags). Cell key 'PHASE|bucket|flag=0/1'. Fallback when n < min: drop the flag, then the clock; else no odds.",
    flags_meaning: { stretch: "ride extreme > 2.2 sigma from VWAP (RIDE: so far; WATCH/CHOP: at the touch)", big: "ride extreme 0.6%-1.64% from the open", none: "no flag" },
    questions: {
      "BOX.ride": "a ride starts on a later bar before 9:00",
      "RIDE.ext": "'low/high is in': no 2-min close beyond the ride's extreme-so-far (lowest low / highest high since ride start) before 9:00",
      "RIDE.vwap": "a later 2-min bar trades through VWAP before 9:00",
      "WATCH/CHOP.leg2": "a 2-min close beyond the ride's extreme by 9:00 (engine LEG2)",
      "WATCH/CHOP.flip": "a 2-min close 2 sigma past VWAP on the other side by 9:00 (engine FLIP)",
      "WATCH/CHOP.none": "neither by 9:00"
    }
  },
  flags: table.flags, min: table.min, drop: table.drop, weak: table.weak, cells: table.cells,
  calibration: { method: "walk-forward: day D uses days before D only; one prediction per day per state change; baseline = the phase-wide rate from the same earlier days", split: SPLIT, by_question: calib, flag_choice: flagCmp }
};
fs.writeFileSync(OUT, JSON.stringify(out));
console.log("story odds:", days.length, "days", out.first, "→", out.last, "| cells", Object.keys(table.cells).length);
Object.keys(calib).forEach(q => {
  const a = calib[q];
  console.log(q.padEnd(11), ["all", "Jul-Oct", "Nov-Dec"].map(p => a[p] ? `${p} n=${a[p].n} B=${a[p].brier} base=${a[p].brier_base} skill=${a[p].skill}` : p + " -").join(" | "));
  if (a.all) console.log("    reliability:", a.all.buckets.map(b => `${b.range} n=${b.n} pred=${b.pred} act=${b.actual}`).join(" · "));
});
console.log("flag choice (skill all):", Object.keys(flagCmp).map(q => q + " " + Object.keys(flagCmp[q]).map(f => f + "=" + (flagCmp[q][f] ? flagCmp[q][f].skill : "-")).join("/")).join(" | "));

// Optional: replay the latest IEX-only morning (e.g. today, before its full-volume file exists) with odds from earlier SIP days.
if (IEXF) {
  const PI = SE.prepare(JSON.parse(fs.readFileSync(IEXF)).minute), d = PI.dates[PI.dates.length - 1], s = PI.bars[d];
  const T = SE.oddsTable(days.filter(x => x.d < d).map(x => SE.oddsSamples(x.s, x.st, cfg)), cfg), st = SE.runDay(s);
  console.log("REPLAY", d, "(IEX bars, odds from", days.filter(x => x.d < d).length, "earlier SIP days), bars", s.length);
  let prev = "";
  st.forEach((o, i) => {
    const od = SE.odds(o, T), txt = od.map(x => `${x.label} ${x.pct}% (${x.x} of ${x.n}) [${x.cell}]`).join(" · ");
    if (txt + o.line !== prev || ["6:56", "7:16", "7:22", "8:00", "8:30"].includes(o.clock)) console.log(" ", o.clock, o.phase, "|", o.line, "|", txt || "(no odds)");
    prev = txt + o.line;
  });
}
