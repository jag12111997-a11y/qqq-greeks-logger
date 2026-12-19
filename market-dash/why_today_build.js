// "Why today" (Dec 19): explains each day's (unchanged) day score with chart context and dollars, from data, nightly.
// Run from the repo root: node market-dash/why_today_build.js  ->  market-dash/why_today.json {date: {...}}
// Replaces the "Mistake spend" display (mistake_spend.json is still built and kept, just not shown).
// Inputs: my_trades_list.json (m / exit_m = minutes after 6:30 PT), journal_log.json (the old 12-rule score + which
// rules failed), journal_notes.json (his own words: the "In my words" part of the summary), history/<day>.json SIP
// 1-min candles -> story_engine.js prepare/runDay. Live phase at an entry = the phase of the last COMPLETED 2-min bar
// before it (no lookahead), same as the LEV test and mistake_spend_build.js.
// Lines (3-6 a day, biggest dollars first, plain wording):
//   phases  where the P&L came from by the live story phase at entry: BOX (before phase 1) / PHASE 1 / after COMPLETE /
//           after PHASE 2·FLIP / after 9:00 - $ and trades each, with the clock span of that phase.
//   size    P&L of 2+ contract positions in the two LEV1 bleed states: phase 1 complete and unresolved (WATCH/CHOP), or
//           chasing on the ride's side after phase 2 / flip (only if any).
//   cash    premium spent before the day's PHASE 1 call (first RIDE bar closed; 7:00 if none) vs all premium, and what
//           those trades made.
//   repeats facts, in his words: "same call/put back to back" / "switching back and forth" = back in within 10 min of an
//           exit (same side / other side); "committed to an idea that never worked" = 3rd+ losing trade in a row on the
//           same side. Each with count and P&L; a group is only called a mistake if it lost money.
//   rules   which old score rules failed that day, each with the $ of the trades that broke it.
//   best    the best trade (what saved it) + the day type by 9:00 (hindsight: what the chart turned out to be).
// words: his own words for the day, shown with the lines as context.
const fs = require("fs"), path = require("path");
const R = __dirname, SE = require(path.join(R, "story_engine.js"));
const J = f => { try { return JSON.parse(fs.readFileSync(path.join(R, f))); } catch (e) { return null; } };
const T = J("my_trades_list.json") || [], LOG = J("journal_log.json") || {}, NOTES = J("journal_notes.json") || {};
const HD = path.join(R, "history"), M = [], C1 = {};
fs.readdirSync(HD).filter(f => /^20\d\d-\d\d-\d\d\.json$/.test(f)).sort().forEach(f => {
  try { const c = JSON.parse(fs.readFileSync(path.join(HD, f))).candles || []; c.forEach(x => M.push(x)); C1[f.slice(0, 10)] = c; } catch (e) {}
});
const P = SE.prepare(M);
const r2 = x => Math.round(x * 100) / 100;
const hm = m => { const t = 390 + Math.floor(m), h = Math.floor(t / 60), mm = t % 60; return h + ":" + (mm < 10 ? "0" : "") + mm; };
const usd = v => (v < 0 ? "−$" : "+$") + Math.abs(Math.round(v)).toLocaleString("en-US");
const sum = a => a.reduce((s, t) => s + t.pnl, 0);
const nT = n => n + " trade" + (n === 1 ? "" : "s");
const ctr = t => (t.side === "call" ? "C" : "P") + Math.round(t.strike) + " ×" + t.ct;
const SCORE = {}; (LOG.entries || []).forEach(e => (SCORE[e.date] = e));
const words = d => {
  const s = (NOTES[d] || {}).summary || (SCORE[d] || {}).summary || "", i = s.indexOf("In my words:");
  return i < 0 ? null : s.slice(i + 12).trim().replace(/^["“]|["”]$/g, "").trim() || null;
};
// 1-min QQQ bars keyed by minute after 6:30 PT -> [open, close] (same source/keys as journal_score.py qqq_bars)
const minuteBars = d => {
  const t0 = Date.parse(d + "T00:00:00Z") / 1000 + 14.5 * 3600, o = {};
  (C1[d] || []).forEach(b => { const k = Math.floor((b.time - t0) / 60); if (k >= 0 && k < 390) o[k] = [b.open, b.close]; });
  return o;
};
const candleDir = (bars, mm) => {   // journal_score.py candle_dir, entry minute mm
  const m = Math.floor(mm), k = Math.floor(m / 20);
  for (const kk of [k, k - 1]) {
    if (kk < 0) break;
    const first = bars[kk * 20];
    let last = null; for (let j = Math.min(m - 1, kk * 20 + 19); j >= kk * 20; j--) if (bars[j]) { last = bars[j]; break; }
    if (first && last) { const dd = last[1] - first[0]; if (Math.abs(dd) >= 0.05 || kk < k) return dd > 0 ? 1 : dd < 0 ? -1 : 0; }
  }
  return 0;
};
const GROUP = { BOX: "BOX", RIDE: "P1", TREND: "P1", WATCH: "C", CHOP: "C", LEG2: "P2", FLIP: "P2" };
const GNAME = { BOX: "BOX", P1: "PHASE 1", C: "after COMPLETE", P2: "after PHASE 2·FLIP", A9: "after 9:00", NA: "no chart data" };
const DAYTYPE = { TREND: "trend day (phase 1 never came back to VWAP)", LEG2: "phase 2 day (a second leg)", FLIP: "flip day (phase 1 reversed)",
  WATCH: "chop day (phase 1, then back and forth)", CHOP: "chop day (phase 1, then back and forth)", RIDE: "phase 1 still running at 9:00", BOX: "box all morning (no phase 1)" };

const byDay = {}; T.forEach(t => (byDay[t.date] = byDay[t.date] || []).push(t));
const out = {};
Object.keys(byDay).sort().forEach(d => {
  const L = byDay[d].slice().sort((a, b) => a.m - b.m), s = P.bars[d], st = s ? SE.runDay(s) : null, ok = st && st.length;
  const pnl = sum(L), lines = [];
  const add = (k, key, text, extra) => lines.push(Object.assign({ k: k, usd: r2(key), text: text }, extra || {}));
  // live phase at minute m (no lookahead)
  const idx = m => Math.min(Math.floor(m / 2) - 1, st.length - 1);
  const grp = m => !ok ? "NA" : m >= 150 ? "A9" : idx(m) < 0 ? "BOX" : GROUP[st[idx(m)].phase] || "BOX";
  // 1. phases: spans from the story, $ from the trades
  const span = {};
  if (ok) for (let i = 0; i < st.length && i < 75; i++) {
    const g = GROUP[st[i].phase] || "BOX", a = (i + 1) * 2, b = Math.min((i + 2) * 2, 150);
    if (!span[g]) span[g] = [a, b]; else span[g][1] = b;
  }
  if (span.BOX) span.BOX[0] = 0; else if (ok) span.BOX = [0, 2];
  span.A9 = [150, Math.max(150, ...L.map(t => t.exit_m))];
  const ph = {}; L.forEach(t => { const g = grp(t.m); (ph[g] = ph[g] || []).push(t); });
  const phases = Object.keys(ph).map(g => ({ g: g, name: GNAME[g], from: span[g] ? hm(span[g][0]) : null, to: span[g] ? hm(span[g][1]) : null,
    n: ph[g].length, usd: r2(sum(ph[g])) })).sort((a, b) => Math.abs(b.usd) - Math.abs(a.usd));
  add("phases", Math.max(...phases.map(p => Math.abs(p.usd))), "By chart phase at entry: " + phases.map(p => p.name + (p.from && p.g !== "A9" ? " " + p.from + "–" + p.to : "") + ": " + nT(p.n) + " " + usd(p.usd)).join(" · "));
  // 2. size in the two bleed states
  const sz = [];
  if (ok) L.forEach(t => {
    if (t.m >= 150 || Math.floor(t.m / 2) - 1 < 0) return;
    const i = Math.floor(t.m / 2) - 1, o = st[i], x = s[i], dir = t.side === "call" ? 1 : -1;
    const held = L.filter(u => u.side === t.side && u.strike === t.strike && u.m <= t.m && u.exit_m > t.m).reduce((a, u) => a + u.ct, 0);
    if (held < 2) return;
    if (o.phase === "WATCH" || o.phase === "CHOP") sz.push([t, "C"]);
    else if ((o.phase === "LEG2" || o.phase === "FLIP") && o.side === dir && o.side * (x.c - x.vw) > 0) sz.push([t, "P2"]);
  });
  if (sz.length) {
    const a = sz.filter(z => z[1] === "C").map(z => z[0]), b = sz.filter(z => z[1] === "P2").map(z => z[0]);
    add("size", sum(sz.map(z => z[0])), "Size: 2+ contracts " + [a.length ? "right after phase 1 COMPLETE " + nT(a.length) + " " + usd(sum(a)) : "", b.length ? "bought after the move already ran (PHASE 2·FLIP) " + nT(b.length) + " " + usd(sum(b)) : ""].filter(Boolean).join(" · "),
      { trades: sz.map(z => hm(z[0].m) + " " + ctr(z[0]) + " " + usd(z[0].pnl)) });
  }
  // 3. cash used before the move
  let cut = 30, bar = null;
  if (ok) for (let i = 0; i < st.length; i++) if (st[i].phase === "RIDE") { cut = (i + 1) * 2; bar = SE.ptClock(i); break; }
  const pre = L.filter(t => t.m < cut), cb = pre.reduce((a, t) => a + t.paid * t.ct * 100, 0), ca = L.reduce((a, t) => a + t.paid * t.ct * 100, 0);
  const cash = { before: r2(cb), total: r2(ca), pct: ca ? Math.round(cb / ca * 100) : 0, call: bar || null, n: pre.length, usd: r2(sum(pre)) };
  if (cb > 0) add("cash", sum(pre), "Cash: $" + Math.round(cb).toLocaleString("en-US") + " of $" + Math.round(ca).toLocaleString("en-US") + " premium (" + cash.pct + "%) went in before " +
    (bar ? "phase 1 (the " + bar + " candle, same as the story box)" : "7:00 (no phase 1 call)") + " — " + nT(pre.length) + " " + usd(sum(pre)));
  // 4. repeats (facts, his words)
  const rep = { same: [], sw: [], idea: [] };
  L.forEach((t, k) => {
    const ex = L.filter((u, j) => j !== k && u.m < t.m && u.exit_m <= t.m && t.m - u.exit_m <= 10);
    if (ex.length) { const u = ex.reduce((a, b) => (b.exit_m > a.exit_m ? b : a)); rep[u.side === t.side ? "same" : "sw"].push(t); }
    if (t.pnl < 0) { const prev = L.slice(0, k).filter(u => u.side === t.side); let run = 0; for (let j = prev.length - 1; j >= 0 && prev[j].pnl < 0; j--) run++; if (run >= 2) rep.idea.push(t); }
  });
  const RN = { same: "same call/put back to back", sw: "switching back and forth", idea: "committed to an idea that never worked" };
  const rg = Object.keys(rep).filter(g => rep[g].length).map(g => ({ g: g, name: RN[g], n: rep[g].length, usd: r2(sum(rep[g])) })).sort((a, b) => Math.abs(b.usd) - Math.abs(a.usd));
  const rt = x => x.name + (x.g === "idea" ? " (3rd+ loss in a row, same side)" : "") + " " + x.n + "× " + usd(x.usd) + (x.usd < 0 && x.g !== "idea" ? " (lost)" : "");
  if (rg.length) add("repeats", Math.max(...rg.map(x => Math.abs(x.usd))), (rg.some(x => x.g !== "idea") ? "Repeats (back in within 10 min of an exit): " : "Repeats: ") + rg.map(rt).join(" · "));
  // 5. old score rules that failed, with the $ of the trades that broke them
  const e = SCORE[d], rules = [];
  if (e) {
    const bars = minuteBars(d), wins = L.filter(t => t.pnl > 0.5), losses = L.filter(t => t.pnl < -0.5);
    (e.checks || []).filter(c => c.ok === false).forEach(c => {
      let tr = null, label = c.rule === "No chasing ($0.10+ past entry)" ? "bought after price ran $0.10+ past the entry" : c.rule, note = null;
      switch (c.rule) {
        case "8 trades or fewer": tr = L.slice(8); label = "over 8 trades (#9 on)"; break;
        case "No entry against the 20-min candle": tr = L.filter(t => candleDir(bars, t.m) * (t.side === "call" ? 1 : -1) < 0); label = "against the 20-min candle"; break;
        case "Max 2 entries per 20-min candle": { const seen = {}; tr = L.filter(t => { const kk = Math.floor(t.m / 20); seen[kk] = (seen[kk] || 0) + 1; return seen[kk] > 2; }); label = "3rd+ entry in one 20-min candle"; break; }
        case "Never add to a loser": tr = L.filter(g => L.some(f => f !== g && f.side === g.side && f.m < g.m && g.m < f.exit_m && f.pnl < 0)); label = "added to a loser"; break;
        case "Stops $0.15–0.20": tr = losses.filter(t => t.paid - (t.sold == null ? 0 : t.sold) > 0.22); label = "losers past $0.22 a contract"; break;
        case "Done after 3 losses in a row": {
          let run = 0, at = null; L.slice().sort((a, b) => a.exit_m - b.exit_m).forEach(f => { run = f.pnl < -0.5 ? run + 1 : 0; if (run >= 3 && at == null && L.some(g => g.m > f.exit_m)) at = f.exit_m; });
          tr = at == null ? [] : L.filter(g => g.m > at); label = "kept going after 3 losses in a row" + (at == null ? "" : " (" + hm(at) + ")"); break; }
        case "Waited for a setup (no open whiplash)": tr = L.filter(t => t.m < 15); label = "calls and puts both in 6:30–6:45 (switching back and forth)"; break;
        case "Size 2 contracts or less": tr = L.filter(t => t.ct > 2); label = "3+ contracts"; break;
        case "Sat out on time (+$60 on a flipping tape)": { const m = /at (\d+):(\d\d)/.exec(c.why || ""); const at = m ? (+m[1]) * 60 + (+m[2]) - 390 : null;
          tr = at == null ? [] : L.filter(g => g.m > at); label = "kept trading after +$60 while price kept switching direction"; break; }
        case "Held a winner (8+ min)": note = wins.length ? "winners " + usd(sum(wins)) + " all cut under 8 min" : "no winners"; label = "no winner held 8+ min"; break;
        default: note = c.why || "";
      }
      rules.push({ rule: c.rule, label: label, n: tr ? tr.length : null, usd: tr ? r2(sum(tr)) : null, note: note, why: c.why });
    });
    rules.sort((a, b) => Math.abs(b.usd || 0) - Math.abs(a.usd || 0));
    const rtxt = x => x.label + (x.n != null ? " " + nT(x.n) + " " + usd(x.usd) : x.note ? " (" + x.note + ")" : "");
    const head = "Score " + (e.score == null ? "—" : e.score.toFixed(1)) + " (" + e.kept + " of " + e.of + " rules): broke ";
    if (rules.length) add("rules", Math.max(...rules.map(x => Math.abs(x.usd || 0))), head + rules.slice(0, 3).map(rtxt).join(" · ") + (rules.length > 3 ? " · +" + (rules.length - 3) + " more" : ""),
      { full: rules.map(rtxt) });
    else add("rules", 0, "Score " + (e.score == null ? "—" : e.score.toFixed(1)) + " (" + e.kept + " of " + e.of + " rules): no rule broken");
  }
  // 6. best trade + day type by 9:00 (hindsight)
  const best = L.reduce((a, b) => (b.pnl > a.pnl ? b : a));
  const last = ok ? st[Math.min(st.length, 75) - 1].phase : null, dtype = last ? DAYTYPE[last] || last : null;
  const rest = pnl - best.pnl;
  add("best", best.pnl, (best.pnl > 0.5 ? "Best trade: " : "No winner — best was ") + ctr(best) + " at " + hm(best.m) + " (" + GNAME[grp(best.m)] + "), " + (+best.paid).toFixed(2) + " → " + (best.sold == null ? "expired" : (+best.sold).toFixed(2)) +
    ", held " + Math.round(best.exit_m - best.m) + " min, " + usd(best.pnl) + (best.pnl > 0 && rest < 0 ? " — the other " + nT(L.length - 1) + " were " + usd(rest) : "") +
    (dtype ? " · Day by 9:00 (hindsight): " + dtype : ""));
  lines.sort((a, b) => Math.abs(b.usd) - Math.abs(a.usd));
  out[d] = { pnl: r2(pnl), trades: L.length, score: e ? e.score : null, kept: e ? e.kept : null, of: e ? e.of : null,
    lines: lines, words: words(d), phases: phases, repeats: rg, rules: rules, cash: cash, daytype: last, story: !!ok };
});
fs.writeFileSync(path.join(R, "why_today.json"), JSON.stringify(out));
const ks = Object.keys(out);
console.error("why_today.json: " + ks.length + " days, last " + ks[ks.length - 1] + " (" + out[ks[ks.length - 1]].lines.length + " lines)");
console.log("market-dash/why_today.json");   // the publish list wants the path only
