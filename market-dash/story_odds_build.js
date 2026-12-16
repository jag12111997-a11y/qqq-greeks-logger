// Nightly (gex_history.yml, before story_backfill): phase 1 odds for the morning story box (6:30-9:00 PT) -> story_odds.json.
// From phase 1 start to 9:00 at every completed 2-min close: RIDE (Low/High in, Back to VWAP), P1C after PHASE 1 COMPLETE
// (Phase 2 / Flip / Neither), POST after PHASE 2 / FLIP (New high / New low / Back to VWAP by 9:00). See story_engine.js.
// Each odds = plain average of the 2-min, 10-min and 30-min slot rates (story_engine.js oddsP).
// Built from ALL full-volume (SIP) sessions in history/ with a complete 6:30-9:00 morning; also reports a walk-forward
// check (odds for day D from days before D only) against the always-base-rate baseline (the RIDE phase rate).
// Usage: node story_odds_build.js <history dir> <out.json> [qqq_candle_history.json (optional: replay today's IEX morning)]
// No dependencies. Uses story_engine.js from the same folder.
const fs = require("fs"), path = require("path");
const SE = require(path.join(__dirname, "story_engine.js"));
const [HD, OUT, IEXF] = process.argv.slice(2);
if (!HD || !OUT) { console.error("usage: node story_odds_build.js <history dir> <out.json> [qqq_candle_history.json]"); process.exit(1); }
const WIN = 75, SPLIT = "2026-11-01", SKIP = 10;   // walk-forward scoring starts after 10 days

const sipM = [];
fs.readdirSync(HD).filter(f => /^20\d\d-\d\d-\d\d\.json$/.test(f)).sort().forEach(f => {
  (JSON.parse(fs.readFileSync(path.join(HD, f))).candles || []).forEach(c => sipM.push(c));
});
const P = SE.prepare(sipM);
const days = [];   // complete, warmed-up SIP mornings, in date order
P.dates.forEach(d => {
  const s = P.bars[d];
  if (!s || s.length < WIN || s.some(x => isNaN(x.sma17)) || s.slice(0, WIN).some(x => isNaN(x.vnorm))) return;
  const st = SE.runDay(s);
  // the 2-min slot cell is new at every bar, so oddsSamples has one sample (y) per completed 2-min close
  const smp = SE.oddsSamples(s, st), allY = {};
  smp.forEach(sm => { allY[sm.bar] = sm.y; });
  days.push({ d, s, st, smp, allY });
});

// Walk-forward: one prediction per day per ride bar, from a table of earlier days only.
const preds = [];
days.forEach((x, i) => {
  if (i < SKIP) return;
  const T = SE.oddsTable(days.slice(0, i).map(z => z.smp));
  // every completed 2-min close of the group (not just the first bar per cell): row i's odds vs what happened after it
  x.st.forEach((row, bi) => {
    const p = SE.oddsP(row, T);
    if (!p || p.n < T.min) return;
    const sm = x.allY[bi], base = T.cells[p.g];
    if (!sm) return;
    SE.ODDS_Q[p.g].forEach(q => preds.push({ i, d: x.d, per: x.d < SPLIT ? "Jul-Oct" : "Nov-Dec", q, p: p[q], b: (base[q] || 0) / base.n, y: sm[q] }));
  });
});
// Recalibration test: p' = a + b*p, least squares on EARLIER days' predictions only, clipped 1-99%.
const fit = L => { const n = L.length, mx = L.reduce((a, r) => a + r.p, 0) / n, my = L.reduce((a, r) => a + r.y, 0) / n;
  const sxx = L.reduce((a, r) => a + (r.p - mx) ** 2, 0), sxy = L.reduce((a, r) => a + (r.p - mx) * (r.y - my), 0), b = sxx ? sxy / sxx : 1;
  return [my - b * mx, b]; };
const clip = v => Math.min(0.99, Math.max(0.01, v));
const QS = ["ext", "vwap", "p2", "flip", "none", "hi", "lo", "back"];
QS.forEach(q => {
  const L = preds.filter(r => r.q === q);
  L.forEach(r => { const E = L.filter(z => z.i < r.i); if (E.length < 100) { r.r = r.p; return; } const [a, b] = fit(E); r.r = clip(a + b * r.p); });
});
const brier = (L, k) => L.reduce((a, r) => a + (r[k] - r.y) ** 2, 0) / L.length;
const buckets = (L, k) => [0, 1, 2, 3, 4].map(j => { const B = L.filter(r => Math.min(4, Math.floor(r[k] * 5)) === j);
  return { range: (j * 20) + "-" + (j * 20 + 20) + "%", n: B.length, said: B.length ? +(100 * B.reduce((a, r) => a + r[k], 0) / B.length).toFixed(0) : null, got: B.length ? +(100 * B.reduce((a, r) => a + r.y, 0) / B.length).toFixed(0) : null }; });
const calib = {};
QS.forEach(q => {
  calib[q] = {};
  ["all", "Jul-Oct", "Nov-Dec"].forEach(per => {
    const L = preds.filter(r => r.q === q && (per === "all" || r.per === per)), bb = brier(L, "b");
    calib[q][per] = { n: L.length, brier: +brier(L, "p").toFixed(4), brier_base: +bb.toFixed(4), skill: +(1 - brier(L, "p") / bb).toFixed(3),
      skill_recal: +(1 - brier(L, "r") / bb).toFixed(3), buckets: buckets(L, "p"), buckets_recal: buckets(L, "r") };
  });
});

const table = SE.oddsTable(days.map(x => x.smp));
const out = {
  built_utc: new Date().toISOString(),
  note: "Morning story odds (6:30-9:00 PT), every completed 2-min close from phase 1 start to 9:00: RIDE, P1C (after PHASE 1 COMPLETE), POST (after PHASE 2 / FLIP). Each odds = average of the 2-min, 10-min and 30-min slot rates of past full-volume mornings (cell with n=0 -> RIDE phase rate). Live uses every session here; past days use walk-forward odds (earlier days only) saved in story_history.json.",
  days_used: days.length, first: days.length ? days[0].d : null, last: days.length ? days[days.length - 1].d : null,
  definitions: {
    cells: "RIDE|2|bar (2-min slot), RIDE|10|floor(bar/5), RIDE|30|min(4,floor(bar/15)), RIDE (phase). bar 0 = 6:30. A day counts once per cell, at its first ride bar in the cell.",
    ext: "'Low in' / 'High in': no later 2-min close beyond the ride's extreme so far (lowest low / highest high since ride start) before 9:00",
    vwap: "'Back to VWAP': a later 2-min bar trades through VWAP before 9:00",
    p2: "P1C 'Phase 2': the first resolution before 9:00 is a 2-min close beyond the phase 1 extreme",
    flip: "P1C 'Flip': the first resolution before 9:00 is a 2-min close 2 sigma past VWAP the other way",
    none: "P1C 'Neither': no phase 2 and no flip by 9:00",
    hi: "POST 'New high by 9:00': a later 2-min close above the session high so far",
    lo: "POST 'New low by 9:00': a later 2-min close below the session low so far",
    back: "POST 'Back to VWAP by 9:00': a later bar trades through VWAP; if the close now is inside the 1 sigma band (sigma floored at 0.10% of price), a 2-min close outside the band must come first and the touch must be on a later bar"
  },
  min: table.min, cells: table.cells,
  calibration: { method: "walk-forward: day D uses days before D only (scored from day " + (SKIP + 1) + "); one prediction per completed 2-min close (every bar of the group, not only the first per cell); baseline = the group (phase) rate from the same earlier days; recal = p' = a + b*p fit on earlier days' predictions (test only, not used)", split: SPLIT, by_question: calib }
};
fs.writeFileSync(OUT, JSON.stringify(out));
console.log("story odds:", days.length, "days", out.first, "→", out.last, "| cells", Object.keys(table.cells).length);
QS.forEach(q => {
  console.log(q, ["all", "Jul-Oct", "Nov-Dec"].map(p => { const a = calib[q][p]; return `${p} n=${a.n} skill=${a.skill} recal=${a.skill_recal}`; }).join(" | "));
  ["buckets", "buckets_recal"].forEach(k => console.log("   " + k.padEnd(13), calib[q].all[k].filter(b => b.n).map(b => `said ${b.said} got ${b.got} (n${b.n})`).join(" · ")));
  ["Jul-Oct", "Nov-Dec"].forEach(per => ["buckets", "buckets_recal"].forEach(k => console.log("   " + per + " " + k.padEnd(13), calib[q][per][k].filter(b => b.n).map(b => `said ${b.said} got ${b.got} (n${b.n})`).join(" · "))));
});

// Optional: replay the latest IEX-only morning (e.g. today, before its full-volume file exists) with odds from earlier SIP days.
if (IEXF) {
  const PI = SE.prepare(JSON.parse(fs.readFileSync(IEXF)).minute), d = PI.dates[PI.dates.length - 1], s = PI.bars[d];
  const T = SE.oddsTable(days.filter(x => x.d < d).map(x => x.smp)), st = SE.runDay(s);
  console.log("REPLAY", d, "(IEX bars, odds from", days.filter(x => x.d < d).length, "earlier SIP days), bars", s.length);
  let prev = "";
  st.forEach(o => {
    const txt = SE.odds(o, T).map(x => `${x.label} ${x.pct}%`).join(" · ");
    if (txt + o.line !== prev) console.log(" ", o.clock, o.phase, "|", o.line, "|", txt);
    prev = txt + o.line;
  });
}
