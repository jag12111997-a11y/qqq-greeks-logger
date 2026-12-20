/* Free Throws v1 — QQQ 0DTE practice reps. Vanilla JS + lightweight-charts 5.2.1. */
(function () {
  'use strict';
  const LC = window.LightweightCharts;
  const QS = new URLSearchParams(location.search);
  const TEST = Number(QS.get('test')) > 0 ? Number(QS.get('test')) : 0;   // test-only clock speed (never shown)
  const SPEED = TEST || 1;
  const FEE = 2;                     // cents per contract per side
  const MODES = [
    { id: 'baby', name: 'Baby', cap: 1, bp: 30000, range: null, desc: '1 contract, $300. Strikes: the one whose ask is closest to 1.00, plus one on each side.' },
    { id: 'easy', name: 'Easy', cap: 2, bp: 60000, range: 2, desc: '2 contracts, $600. Strikes within $2 of QQQ.' },
    { id: 'medium', name: 'Medium', cap: 3, bp: 100000, range: 4, desc: '3 contracts, $1,000. Strikes within $4 of QQQ.' },
    { id: 'hard', name: 'Hard', cap: 5, bp: 160000, range: 10, desc: '5 contracts, $1,600. Full chain (within $10).' },
    { id: 'advanced', name: 'Advanced', cap: 10, bp: 160000, range: 10, settled: true, desc: '10 contracts, $1,600 settled cash only: money from sells can\u2019t be reused this rep.' },
    { id: 'insanity', name: 'Insanity', cap: 20, bp: 300000, range: 15, maxLoss: 12000, desc: '20 contracts, $3,000, far lottos to $15 out. Down $120 (realized + open) ends the rep.' },
  ];
  const BLOCKS = [
    { id: '630', label: '6:30\u20137', long: '6:30\u20137:00', s: 0, e: 30 },
    { id: '700', label: '7\u20138', long: '7:00\u20138:00', s: 30, e: 90 },
    { id: '800', label: '8\u20139', long: '8:00\u20139:00', s: 90, e: 150 },
  ];
  const C_UP = '#1D9E75', C_DN = '#E5484D', C_VW = '#2962FF', C_BAND = '#9DB4FF';
  const C_S17 = '#0FA3A3', C_S63 = '#F2A900', C_S199 = '#C62828', C_S600 = '#222222', C_ROC = '#2962FF', C_SIG = '#F27A1A';   // his Webull colors

  // ---------- storage (every read/write guarded) ----------
  const LS = {
    get(k, d) { try { const v = localStorage.getItem(k); return v == null ? d : JSON.parse(v); } catch (e) { return d; } },
    set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); return true; } catch (e) { return false; } },
  };

  // ---------- helpers ----------
  const $ = (id) => document.getElementById(id);
  const px2 = (c) => (c == null ? '--' : (c / 100).toFixed(2));
  function money(c, signed) {
    c = Math.round(c);
    const a = (Math.abs(c) / 100).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    return (c < 0 ? '\u2212' : signed && c > 0 ? '+' : '') + '$' + a;
  }
  const cls = (c) => (c > 0 ? 'pos' : c < 0 ? 'neg' : '');
  function hm(m) { const t = 390 + m; let h = Math.floor(t / 60); const mi = t % 60; h = ((h + 11) % 12) + 1; return h + ':' + String(mi).padStart(2, '0'); }
  const T0 = Date.UTC(2000, 0, 4, 6, 30) / 1000;   // fake dates: only time-of-day is ever shown
  const tOf = (m) => T0 + m * 60;
  function hmT(t) { if (t < T0) return 'Yday'; const d = new Date(t * 1000); let h = d.getUTCHours(); const mi = d.getUTCMinutes(); h = ((h + 11) % 12) + 1; return h + ':' + String(mi).padStart(2, '0'); }

  let S = null;          // current rep
  let D = null;          // current day data
  let POOL = null;
  const home = { mode: LS.get('ft_mode', 'medium'), block: LS.get('ft_block', '700') };
  if (!MODES.some((m) => m.id === home.mode)) home.mode = 'medium';
  if (!BLOCKS.some((b) => b.id === home.block)) home.block = '700';

  // ---------- day data access ----------
  function prepDay(d) {
    d.qc = {};
    d.bars.sort((a, b) => a[0] - b[0]);
    d.barAt = new Map(d.bars.map((b) => [b[0], b]));
    return d;
  }
  function row(m) {
    if (m in D.qc) return D.qc[m];
    const a = D.q[String(m)];
    if (!a) { D.qc[m] = null; return null; }
    const i0 = a[0], n = (a.length - 1) / 4, map = new Map();
    for (let j = 0; j < n; j++) { const o = 1 + 4 * j; map.set(i0 + j, [a[o], a[o + 1], a[o + 2], a[o + 3]]); }
    D.qc[m] = map; return map;
  }
  function quote(m, cp, ki) {
    const r = row(m); if (!r) return null;
    const v = r.get(ki); if (!v) return null;
    const b = cp === 'C' ? v[0] : v[2], a = cp === 'C' ? v[1] : v[3];
    if (a == null || a <= 0) return null;
    return { bid: b < 0 ? null : b, ask: a };
  }
  function offIntrinsic(cp, ki, m) {   // strike has left the data's ~30-strike chain window (QQQ ran away from it): intrinsic in cents, else null
    const r0 = row(m); if (!r0 || r0.has(ki)) return null;
    const s = spotAt(m), iv = Math.max(0, Math.floor((cp === 'C' ? s - D.k[ki] : D.k[ki] - s) * 100 + 1e-6));
    for (let k = m - 1; k >= m - 15; k--) { const q = quote(k, cp, ki); if (q && q.bid != null) return Math.max(iv, q.bid); }   // just left the window: keep its last real bid (≤15 min old) so a 1.32 lotto isn't sold for 0.00
    return iv;
  }
  function lastBid(cp, ki, m) {
    const iv = offIntrinsic(cp, ki, m); if (iv != null) return iv;   // value it at intrinsic, never $0
    for (let k = m; k >= m - 60; k--) { const q = quote(k, cp, ki); if (q && q.bid != null) return q.bid; } return 0; }
  function parity(m) {
    const r = row(m); if (!r) return null;
    let best = null, bd = 1e9;
    for (const [ki, v] of r) {
      if (v[1] <= 0 || v[3] <= 0 || v[0] < 0 || v[2] < 0) continue;
      const cm = (v[0] + v[1]) / 2, pm = (v[2] + v[3]) / 2, d = Math.abs(cm - pm);
      if (d < bd) { bd = d; best = D.k[ki] + (cm - pm) / 100; }
    }
    return best;
  }
  function spotAt(m) {   // QQQ last as of clock minute m = close of the last finished 1-min bar
    for (let k = m - 1; k >= 0; k--) { const b = D.barAt.get(k); if (b) return b[4]; }
    const p = parity(m); if (p != null) return p;
    return D.prev.length ? D.prev[D.prev.length - 1][3] : D.k[Math.floor(D.k.length / 2)];
  }
  function quotedStrikes(cp, m) { const r = row(m); if (!r) return []; const out = []; for (const ki of r.keys()) if (quote(m, cp, ki)) out.push(ki); return out.sort((a, b) => a - b); }
  function nearestDollar(cp, m, list) {
    const spot = spotAt(m); let best = null, bd = 1e9;
    for (const ki of list || quotedStrikes(cp, m)) {
      const q = quote(m, cp, ki); const d = Math.abs(q.ask - 100);
      if (d < bd || (d === bd && Math.abs(D.k[ki] - spot) < Math.abs(D.k[best] - spot))) { bd = d; best = ki; }
    }
    return best;
  }
  function atmKi(m) { const spot = spotAt(m); let best = 0, bd = 1e9; D.k.forEach((k, i) => { const d = Math.abs(k - spot); if (d < bd) { bd = d; best = i; } }); return best; }
  function allowed(cp, m) {
    const list = quotedStrikes(cp, m); if (!list.length) return [];
    if (S.mode.range == null) { const b = nearestDollar(cp, m, list); const i = list.indexOf(b); return list.slice(Math.max(0, i - 1), i + 2); }
    const spot = spotAt(m);
    return list.filter((ki) => Math.abs(D.k[ki] - spot) <= S.mode.range + 1e-9);
  }
  const kLabel = (ki, off) => { const v = D.k[ki] + (off == null ? S.off : off); return Number.isInteger(v) ? String(v) : v.toFixed(1); };
  const cName = (cp, ki, off) => kLabel(ki, off) + cp;
  const cLong = (cp, ki, off) => kLabel(ki, off) + ' ' + (cp === 'C' ? 'Call' : 'Put');

  // ---------- money / positions ----------
  const key = (cp, ki) => cp + ki;
  function cashNow() { return S.mode.bp - S.spent + S.proceeds; }
  function bpFree(excl) {
    let b = S.mode.settled ? S.mode.bp - S.spent : cashNow();
    for (const o of S.orders) if (o.act === 'buy' && o !== excl) b -= o.resv;
    return b;
  }
  function inUse() { let n = 0; for (const p of S.pos.values()) n += p.qty; for (const o of S.orders) if (o.act === 'buy') n += o.qty; return n; }
  function flat() { return S.pos.size === 0 && S.orders.length === 0; }
  function posCost(p) { let c = 0; for (const t of S.trades) if (t.cp === p.cp && t.ki === p.ki) c += t.rem * (t.px * 100 + FEE); return c; }
  function openPnl(m) { let o = 0; for (const p of S.pos.values()) o += lastBid(p.cp, p.ki, m) * 100 * p.qty - posCost(p); return o; }
  function realized() {
    let r = 0;
    for (const t of S.trades) for (const e of t.exits) r += e.px * 100 * e.qty - FEE * e.qty - e.qty * (t.px * 100 + FEE);
    return r;
  }

  // ---------- orders & fills ----------
  function fill(o, px, m) {
    const i = S.orders.indexOf(o); if (i >= 0) S.orders.splice(i, 1);
    if (o.act === 'buy') {
      let q = o.qty; const per = px * 100 + FEE, avail = bpFree(o);
      if (per * q > avail) q = Math.floor(avail / per);
      if (q <= 0) { toast('Not filled: not enough buying power at ' + px2(px) + '. Order cancelled.'); return; }
      const cost = per * q;
      S.spent += cost;
      const t = { n: S.trades.length + 1, cp: o.cp, ki: o.ki, qty: q, rem: q, px, m, cost, exits: [] };
      S.trades.push(t);
      const k = key(o.cp, o.ki), p = S.pos.get(k) || { cp: o.cp, ki: o.ki, qty: 0 };
      p.qty += q; S.pos.set(k, p);
      S.fills.push({ act: 'buy', cp: o.cp, ki: o.ki, qty: q, px, m });
      toast('Bought ' + q + ' ' + cName(o.cp, o.ki) + ' at ' + px2(px) + (q < o.qty ? ' (only ' + q + ' fit your buying power)' : ''));
    } else {
      const k = key(o.cp, o.ki), p = S.pos.get(k); if (!p) return;
      const q = Math.min(o.qty, p.qty); if (q <= 0) return;
      S.proceeds += px * 100 * q - FEE * q;
      let left = q;
      for (const t of S.trades) {
        if (!left) break;
        if (t.cp !== o.cp || t.ki !== o.ki || !t.rem) continue;
        const take = Math.min(t.rem, left); t.rem -= take; left -= take; t.exits.push({ m, px, qty: take });
      }
      p.qty -= q; if (p.qty <= 0) S.pos.delete(k);
      S.fills.push({ act: 'sell', cp: o.cp, ki: o.ki, qty: q, px, m, why: o.why || o.type });
      // one-cancels-other: trim the other sell orders on this contract to what is still held
      const still = p.qty > 0 ? p.qty : 0;
      for (const o2 of S.orders.slice()) {
        if (o2.act !== 'sell' || o2.cp !== o.cp || o2.ki !== o.ki) continue;
        if (still <= 0) S.orders.splice(S.orders.indexOf(o2), 1); else o2.qty = Math.min(o2.qty, still);
      }
      if (!o.silent) toast('Sold ' + q + ' ' + cName(o.cp, o.ki) + ' at ' + px2(px));
    }
  }
  function processMinute() {
    const M = S.M;
    for (const o of S.orders.slice()) {
      if (S.orders.indexOf(o) < 0 || o.placed >= M) continue;   // orders are only checked on a LATER minute
      let q = quote(M, o.cp, o.ki);
      if (!q && o.act === 'sell') { const iv = offIntrinsic(o.cp, o.ki, M); if (iv != null) q = { bid: iv, ask: null }; }   // held strike left the data: sells fill at intrinsic
      if (!q) continue;
      let px = null;
      if (o.act === 'buy') { if (o.type === 'mkt' || (o.type === 'lmt' && q.ask <= o.px)) px = q.ask; }
      else if (q.bid != null) {
        if (o.type === 'mkt') px = q.bid;
        else if ((o.type === 'lmt' || o.type === 'tp') && q.bid >= o.px) px = q.bid;
        else if (o.type === 'stp' && q.bid <= o.px) px = q.bid;
      }
      if (px != null) fill(o, px, M);
    }
    if (S.mode.maxLoss) {
      let exitFees = 0; for (const p of S.pos.values()) exitFees += FEE * p.qty;
      const pl = realized() + openPnl(M) - exitFees;
      if (pl <= -S.mode.maxLoss) {
        S.orders = [];
        for (const p of [...S.pos.values()]) fill({ act: 'sell', type: 'mkt', cp: p.cp, ki: p.ki, qty: p.qty, why: 'stop-out', silent: true }, lastBid(p.cp, p.ki, M), M);
        endRep('stop');
      }
    }
  }
  function closeAtEnd() {
    const m = D.end;
    S.orders = [];
    for (const p of [...S.pos.values()]) fill({ act: 'sell', type: 'mkt', cp: p.cp, ki: p.ki, qty: p.qty, why: 'data end', silent: true }, lastBid(p.cp, p.ki, m), m);
    S.M = m;
    endRep('data');
  }
  function blockOver() {
    S.blockOver = true;
    const n = S.orders.filter((o) => o.act === 'buy').length;
    S.orders = S.orders.filter((o) => o.act !== 'buy');
    banner('Block\u2019s over. No new buys' + (n ? ' (working buy cancelled)' : '') + '. The tape keeps playing until you sell.');
  }

  // ---------- unfinished rep (reload / Back mid-rep must not erase it) ----------
  const LIVE = 'ft_live';
  function saveLive() {
    try {
      if (!S || S.ended || !D) return;
      if (!S.trades.length) { localStorage.removeItem(LIVE); return; }   // nothing filled yet: nothing to keep
      const m = Math.min(S.M, D.end);
      const pos = [...S.pos.values()].map((p) => ({ cp: p.cp, ki: p.ki, qty: p.qty, bid: lastBid(p.cp, p.ki, m) }));   // last bid (intrinsic if off the data)
      localStorage.setItem(LIVE, JSON.stringify({ v: 1, mode: S.mode.id, block: S.block.id, day: S.day, off: S.off, M: S.M,
        spent: S.spent, proceeds: S.proceeds, trades: S.trades, fills: S.fills, pos, ts: Date.now() }));
    } catch (e) {}
  }
  function clearLive() { try { localStorage.removeItem(LIVE); return true; } catch (e) { return false; } }
  function recoverLive() {   // on load: an unfinished rep is logged as finished at its last marks, flagged "left early"
    let r = null;
    try { r = JSON.parse(localStorage.getItem(LIVE)); } catch (e) { r = null; }
    if (!r) return;
    if (!clearLive()) return;   // can't clear it: don't log it again on every load
    if (!MODES.some((x) => x.id === r.mode) || !BLOCKS.some((x) => x.id === r.block) || !isFinite(r.spent) || !isFinite(r.proceeds)) return;
    let pnl = r.proceeds - r.spent;
    for (const p of Array.isArray(r.pos) ? r.pos : []) if (isFinite(p.bid) && isFinite(p.qty)) pnl += (p.bid * 100 - FEE) * p.qty;   // sold at the last bid, exit fee included
    if (!isFinite(pnl)) return;
    const entry = { mode: r.mode, block: r.block, pnl: Math.round(pnl) / 100, trades: Array.isArray(r.trades) ? r.trades.length : 0, recognized: false, ts: r.ts || Date.now(), early: true };
    let log = LS.get('ft_log', []); if (!Array.isArray(log)) log = []; log.push(entry); LS.set('ft_log', log);
    const el = $('homeMsg'); el.classList.remove('err'); el.textContent = 'Your last rep was saved: ' + money(pnl, true) + ' (left early)';
  }
  window.addEventListener('pagehide', saveLive);
  document.addEventListener('visibilitychange', () => { if (document.hidden) saveLive(); });

  // ---------- clock ----------
  let timer = null;
  function tick() {
    if (!S || S.ended) return;
    const now = performance.now(), dt = (now - S.last) / 1000; S.last = now;
    if (!S.paused && !S.hidden) S.t += dt * SPEED;
    let changed = false;
    while (!S.ended && S.t >= (S.M + 1) * 60) {
      S.M++; changed = true;
      if (S.M > D.end) { closeAtEnd(); break; }
      processMinute(); if (S.ended) break;
      if (S.M >= S.E && !S.blockOver) blockOver();
      if (S.blockOver && flat()) { endRep('block'); break; }
    }
    if (S.ended) return;
    if (changed) { renderMinute(); saveLive(); }
    liveBar();
    renderClock();
  }
  // Dec 20: the tape only has 1-min bars, so between minutes the price used to sit still ("frozen").
  // Walk the current minute's real open -> nearer extreme -> other extreme -> close across the 60 s.
  // Display only: fills, stops and P&L still use the real next-minute quotes.
  function liveBar() {
    if (!CH || !S || S.paused || S.hidden) return;
    const b = D.barAt.get(S.M); if (!b) return;
    const f = Math.min(1, Math.max(0, (S.t - S.M * 60) / 60));
    const o = b[1], h = b[2], l = b[3], c = b[4], hiFirst = (h - o) <= (o - l);
    const pts = [o, hiFirst ? h : l, hiFirst ? l : h, c];
    const seg = Math.min(2.999, f * 3), k = Math.floor(seg), px = pts[k] + (pts[k + 1] - pts[k]) * (seg - k);
    let hiR = Math.max(px, ...pts.slice(0, k + 1)), loR = Math.min(px, ...pts.slice(0, k + 1));
    const off = S.off, t2 = T0 + Math.floor(S.M / 2) * 120, dc = CH.q.data && CH.q.data.c, last = dc && dc.length ? dc[dc.length - 1] : null;
    const base = last && last.time === t2 ? last : null;
    const cand = base ? { time: t2, open: base.open, high: Math.max(base.high, hiR + off), low: Math.min(base.low, loR + off), close: px + off }
                      : { time: t2, open: o + off, high: hiR + off, low: loR + off, close: px + off };
    try { CH.q.c.update(cand); CH.q.c._last = t2; } catch (e) {}
    $('qqqLast').textContent = (px + off).toFixed(2);
  }
  function renderClock() {
    const t = Math.floor(S.t), m = Math.floor(t / 60), s = t % 60;
    const el = $('clock');
    if (S.paused || S.hidden) { el.textContent = 'Paused ' + hm(m) + ' PT'; el.classList.add('paused'); }
    else { el.textContent = hm(m) + ':' + String(s).padStart(2, '0') + ' PT'; el.classList.remove('paused'); }
  }
  document.addEventListener('visibilitychange', () => {
    if (!S || S.ended) return;
    if (document.hidden) { if (flat()) S.hidden = true; }   // in a trade the tape keeps running (no pause in a trade)
    else if (S.hidden) { S.hidden = false; S.last = performance.now(); toast('Paused while the screen was off'); renderClock(); }
  });

  window.addEventListener('resize', () => setTimeout(() => { try { if (CH) placeLabels(CH.q); if (endChart) placeLabels(endChart); } catch (e) {} }, 150));

  // ---------- charts ----------
  // QQQ 2-min chart: candles + SMA 17/63/199/600 + RTH VWAP ±1σ + volume, then ROC(9,5) and MACD(12,26,9) panes.
  // `prev` (~3.3 earlier sessions, no timestamps) is used ONLY to warm up the averages; it is never drawn.
  function chartOpts() {
    return {
      autoSize: true,
      layout: { background: { type: 'solid', color: '#ffffff' }, textColor: '#333', fontSize: 11,
        fontFamily: '-apple-system,BlinkMacSystemFont,"Helvetica Neue",Helvetica,Arial,sans-serif',
        panes: { separatorColor: '#e6e6e6', separatorHoverColor: 'rgba(0,0,0,0.06)', enableResize: false },
        attributionLogo: false },   // attribution is a text link under the chart instead (it sat on the MACD pane)
      grid: { vertLines: { color: '#f3f3f3' }, horzLines: { color: '#f3f3f3' } },
      rightPriceScale: { borderVisible: false, scaleMargins: { top: 0.08, bottom: 0.08 } },
      timeScale: { borderVisible: false, rightOffset: 3, barSpacing: 6, minBarSpacing: 1, shiftVisibleRangeOnNewBar: false,
        tickMarkFormatter: (t) => hmT(t) },
      localization: { timeFormatter: (t) => hmT(t) },
      crosshair: { mode: 0 },
    };
  }
  const lineOpts = (color, extra) => Object.assign({ color, lineWidth: 1.5, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false }, extra || {});
  const PF3 = { type: 'price', precision: 3, minMove: 0.001 };
  // previous sessions -> 2-min bars, paired from the END (the last prev candle is 12:59 of the prior session)
  function prev2(prev) {
    const out = [], L = prev.length;
    for (let i = L % 2; i + 1 < L; i += 2) {
      const a = prev[i], b = prev[i + 1];
      out.push({ open: a[0], high: Math.max(a[1], b[1]), low: Math.min(a[2], b[2]), close: b[3], vol: (a[4] || 0) + (b[4] || 0) });
    }
    return out;
  }
  function smaArr(x, n) { const out = new Array(x.length).fill(null); let s = 0; for (let i = 0; i < x.length; i++) { s += x[i]; if (i >= n) s -= x[i - n]; if (i >= n - 1) out[i] = s / n; } return out; }
  function emaArr(x, n) { const a = 2 / (n + 1), out = new Array(x.length); let e = null; for (let i = 0; i < x.length; i++) { e = e == null ? x[i] : a * x[i] + (1 - a) * e; out[i] = e; } return out; }
  function buildQ(M, off) {   // uses only 1-min bars that FINISHED before clock minute M (the last 2-min bar may be half-built, like a live chart)
    const P = D.p2 || (D.p2 = prev2(D.prev));
    const today = [];
    let cur = null;
    for (const b of D.bars) {
      if (b[0] >= M) break;
      const t = T0 + Math.floor(b[0] / 2) * 120;
      if (cur && cur.time === t) { cur.high = Math.max(cur.high, b[2]); cur.low = Math.min(cur.low, b[3]); cur.close = b[4]; cur.vol += b[5] || 0; }
      else { cur = { time: t, open: b[1], high: b[2], low: b[3], close: b[4], vol: b[5] || 0 }; today.push(cur); }
    }
    const closes = P.map((c) => c.close).concat(today.map((c) => c.close)), np = P.length;
    const sm = { s17: smaArr(closes, 17), s63: smaArr(closes, 63), s199: smaArr(closes, 199), s600: smaArr(closes, 600) };
    const e12 = emaArr(closes, 12), e26 = emaArr(closes, 26), macd = e12.map((v, i) => v - e26[i]), sig = emaArr(macd, 9);
    const roc = closes.map((c, i) => (i >= 9 ? 100 * (c / closes[i - 9] - 1) : null));
    const rocS = new Array(closes.length).fill(null);
    for (let i = 13; i < closes.length; i++) if (roc[i - 4] != null) { let s = 0; for (let j = i - 4; j <= i; j++) s += roc[j]; rocS[i] = s / 5; }
    const d = { c: [], vol: [], s17: [], s63: [], s199: [], s600: [], vw: [], up: [], dn: [], roc: [], rocS: [], macd: [], sig: [], hist: [] };
    const NPREV = Math.min(24, np);   // Dec 20: show yesterday's last ~48 min (grey) so the chart isn't empty at 6:30
    const rows = [];
    for (let i = np - NPREV; i < np; i++) rows.push([i, T0 - (np - i) * 120, P[i], true]);
    today.forEach((c, j) => rows.push([np + j, c.time, c, false]));
    rows.forEach(([i, t, c, yd]) => {
      d.c.push(yd ? { time: t, open: c.open + off, high: c.high + off, low: c.low + off, close: c.close + off, color: '#c4c4c4', wickColor: '#c4c4c4' }
                  : { time: t, open: c.open + off, high: c.high + off, low: c.low + off, close: c.close + off });
      d.vol.push({ time: t, value: c.vol, color: yd ? 'rgba(0,0,0,0.12)' : c.close >= c.open ? 'rgba(29,158,117,0.35)' : 'rgba(229,72,77,0.35)' });
      for (const k of ['s17', 's63', 's199', 's600']) if (sm[k][i] != null) d[k].push({ time: t, value: sm[k][i] + off });
      if (roc[i] != null) d.roc.push({ time: t, value: roc[i] });     // ROC is a % move: computed on real prices
      if (rocS[i] != null) d.rocS.push({ time: t, value: rocS[i] });
      d.macd.push({ time: t, value: macd[i] }); d.sig.push({ time: t, value: sig[i] });   // MACD is shift-free
      const h = macd[i] - sig[i];
      d.hist.push({ time: t, value: h, color: h >= 0 ? 'rgba(29,158,117,0.55)' : 'rgba(229,72,77,0.55)' });
    });
    let sv = 0, spv = 0, spv2 = 0;   // VWAP: regular hours from 6:30, typical price, volume-weighted ±1σ
    for (const b of D.bars) {
      if (b[0] >= M) break;
      const tp = (b[2] + b[3] + b[4]) / 3, v = b[5] || 0;
      sv += v; spv += tp * v; spv2 += tp * tp * v;
      if (sv <= 0) continue;
      const w = spv / sv, sd = Math.sqrt(Math.max(0, spv2 / sv - w * w)), t = T0 + Math.floor(b[0] / 2) * 120;
      const put = (arr, val) => { if (arr.length && arr[arr.length - 1].time === t) arr[arr.length - 1].value = val; else arr.push({ time: t, value: val }); };
      put(d.vw, w + off); put(d.up, w + sd + off); put(d.dn, w - sd + off);
    }
    // values as of the latest bar even before the first bar of today prints (warm-up only)
    const L = closes.length - 1;
    d.lastVals = L < 0 ? {} : { s17: sm.s17[L], s63: sm.s63[L], s199: sm.s199[L], s600: sm.s600[L], roc: roc[L], rocS: rocS[L], macd: macd[L], sig: sig[L], hist: L >= 0 ? macd[L] - sig[L] : null };
    return d;
  }
  const Q_KEYS = ['vol', 'up', 'dn', 's600', 's199', 's63', 's17', 'vw', 'c', 'roc', 'rocS', 'macd', 'sig', 'hist'];
  function buildC(cp, ki, M) {
    const c = [], vw = []; let prev = null, sw = 0, swp = 0;
    const lastPrevV = D.prev.length ? D.prev[D.prev.length - 1][4] : 1;
    for (let m = Math.max(0, D.first_ok || 0); m <= M; m++) {
      const q = quote(m, cp, ki); if (!q || q.bid == null) continue;
      const mid = (q.bid + q.ask) / 200, o = prev == null ? mid : prev;
      c.push({ time: tOf(m), open: o, high: Math.max(o, mid), low: Math.min(o, mid), close: mid });
      const b = D.barAt.get(m - 1), w = (b ? b[5] : lastPrevV) || 1;   // weight = QQQ volume of the minute that just finished
      sw += w; swp += w * mid; vw.push({ time: tOf(m), value: swp / sw });
      prev = mid;
    }
    return { c, vw };
  }
  function feed(series, arr) {   // push only new/changed tail points (never older than what the chart has)
    for (const p of arr) if (series._last == null || p.time >= series._last) { series.update(p); series._last = p.time; }
  }
  function setAll(series, arr) { series.setData(arr); series._last = arr.length ? arr[arr.length - 1].time : null; }
  let CH = null;
  function makeQChart(el) {
    el.innerHTML = '';
    const chart = LC.createChart(el, chartOpts());
    const L = (color, extra, pane) => chart.addSeries(LC.LineSeries, lineOpts(color, extra), pane || 0);
    // 199/600 only stretch the price scale when they are near price (within ~0.3%); otherwise they would squash the candles
    const near = (k) => ({ autoscaleInfoProvider: (orig) => {
      const r = orig(), d = s.data; if (!r || !d || !d.c.length) return null;
      const c = d.c[d.c.length - 1].close, lim = Math.max(2, c * 0.003), a = d[k];
      const v = a && a.length ? a[a.length - 1].value : null;
      return v != null && Math.abs(v - c) <= lim ? r : null;
    } });
    const s = {
      chart, el,
      vol: chart.addSeries(LC.HistogramSeries, { priceScaleId: 'vol', priceFormat: { type: 'volume' }, priceLineVisible: false, lastValueVisible: false }, 0),
      up: L(C_BAND, { lineWidth: 1, lineStyle: 2 }),
      dn: L(C_BAND, { lineWidth: 1, lineStyle: 2 }),
      s600: L(C_S600, near('s600')), s199: L(C_S199, near('s199')), s63: L(C_S63), s17: L(C_S17),
      vw: L(C_VW, { lineWidth: 2 }),
      c: chart.addSeries(LC.CandlestickSeries, { upColor: C_UP, downColor: C_DN, borderVisible: false, wickUpColor: C_UP, wickDownColor: C_DN, priceLineVisible: true }, 0),
      roc: L(C_ROC, { priceFormat: PF3 }, 1),
      rocS: L(C_SIG, { priceFormat: PF3, lineWidth: 1 }, 1),
      hist: chart.addSeries(LC.HistogramSeries, { priceFormat: PF3, priceLineVisible: false, lastValueVisible: false }, 2),
      macd: L(C_ROC, { priceFormat: PF3 }, 2),
      sig: L(C_SIG, { priceFormat: PF3, lineWidth: 1 }, 2),
    };
    s.vol.priceScale().applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } });
    s.c.priceScale().applyOptions({ scaleMargins: { top: 0.06, bottom: 0.2 } });
    for (const k of ['roc', 'macd']) s[k].createPriceLine({ price: 0, color: '#b9b9b9', lineWidth: 1, lineStyle: 2, axisLabelVisible: false, title: '' });
    const panes = chart.panes();
    if (panes.length >= 3) { panes[0].setStretchFactor(55); panes[1].setStretchFactor(18); panes[2].setStretchFactor(18); }
    for (const pi of [1, 2]) try { chart.priceScale('right', pi).applyOptions({ scaleMargins: { top: 0.12, bottom: 0.08 } }); } catch (e) {}
    // small pane labels for ROC and MACD (positioned from the pane heights)
    s.lab = [1, 2].map(() => { const d = document.createElement('div'); d.className = 'pane-lab'; el.appendChild(d); return d; });
    s.wait = document.createElement('div'); s.wait.className = 'chart-wait hidden'; s.wait.textContent = 'First 2-min candle prints at 6:31\u20136:32'; el.appendChild(s.wait);
    s.data = null; s.hover = null;
    chart.subscribeCrosshairMove((p) => { s.hover = p && p.time != null && p.point && p.point.x >= 0 ? p.time : null; paneLegend(s); if (s === (CH && CH.q)) renderLegend(); });
    return s;
  }
  function placeLabels(s) {
    try {
      const h = s.chart.panes().map((p) => p.getHeight());
      s.lab[0].style.top = (h[0] + 1 + 2) + 'px'; s.lab[1].style.top = (h[0] + h[1] + 2 + 2) + 'px';
    } catch (e) {}
  }
  const fmt = (v, n) => (v == null || !isFinite(v) ? '--' : v.toFixed(n));
  function valsAt(s) {   // legend values at the hovered bar, else the latest
    const d = s.data; if (!d) return {};
    const t = s.hover;
    const at = (k) => { const a = d[k]; if (!a || !a.length) return null; if (t == null) return a[a.length - 1].value; for (let i = a.length - 1; i >= 0; i--) if (a[i].time === t) return a[i].value; return null; };
    const v = {}; for (const k of ['s17', 's63', 's199', 's600', 'vw', 'up', 'dn', 'vol', 'roc', 'rocS', 'macd', 'sig', 'hist']) v[k] = at(k);
    if (t == null) for (const k in d.lastVals) if (v[k] == null && d.lastVals[k] != null) v[k] = k.startsWith('s') && k !== 'sig' ? d.lastVals[k] + d.off : d.lastVals[k];
    const c = t == null ? d.c[d.c.length - 1] : d.c.find((x) => x.time === t);
    v.close = c ? c.close : null; v.time = c ? c.time : null;
    return v;
  }
  function paneLegend(s) {
    const v = valsAt(s);
    const col = (c, txt) => '<b style="color:' + c + '">' + txt + '</b>';
    s.lab[0].innerHTML = 'ROC 9,5 ' + col(C_ROC, fmt(v.roc, 3)) + ' ' + col(C_SIG, fmt(v.rocS, 3));
    s.lab[1].innerHTML = 'MACD 12,26,9 ' + col(C_ROC, fmt(v.macd, 3)) + ' ' + col(C_SIG, fmt(v.sig, 3)) + ' ' + col(v.hist >= 0 ? C_UP : C_DN, fmt(v.hist, 3));
    placeLabels(s);
  }
  function fillQ(s, d, off) { d.off = off; s.data = d; for (const k of Q_KEYS) setAll(s[k], d[k]); paneLegend(s); s.wait.classList.toggle('hidden', d.c.length > 0); }
  function feedQ(s, d, off) { d.off = off; s.data = d; for (const k of Q_KEYS) feed(s[k], d[k]); paneLegend(s); s.wait.classList.toggle('hidden', d.c.length > 0); }
  const VIEW_BARS = 48;   // ~96 minutes across the screen
  function followQ(s, n, force) {   // keep the newest bar in view unless he has scrolled back
    const ts = s.chart.timeScale(); let r = null; try { r = ts.getVisibleLogicalRange(); } catch (e) {}
    if (!force && r && r.to < (s.n || 0) - 1.5) { s.n = n; return; }
    const w = !force && r ? Math.max(10, r.to - r.from) : VIEW_BARS;
    const to = Math.max(n - 1 + 3, w - 2.5); let from = to - w;
    if (from > -2.5 && from < 4) from = -2.5;   // when 6:30 is (nearly) in view, start a hair before it so its label isn't clipped
    s.n = n;
    try { ts.setVisibleLogicalRange({ from, to }); } catch (e) {}
  }
  function initCharts() {
    if (CH) { try { CH.q.chart.remove(); CH.c.chart.remove(); } catch (e) {} }
    const q = makeQChart($('chartQ'));
    $('chartC').innerHTML = '';
    const cchart = LC.createChart($('chartC'), chartOpts());
    const c = { chart: cchart,
      vw: cchart.addSeries(LC.LineSeries, lineOpts(C_VW, { lineWidth: 2 })),
      c: cchart.addSeries(LC.CandlestickSeries, { upColor: C_UP, downColor: C_DN, borderVisible: false, wickUpColor: C_UP, wickDownColor: C_DN, priceLineVisible: true }) };
    CH = { q, c, ckey: null };
    const d = buildQ(S.M, S.off);
    fillQ(q, d, S.off);
    followQ(q, d.c.length, true);
    requestAnimationFrame(() => { followQ(q, d.c.length, true); placeLabels(q); });
    setContractChart(true);
  }
  function setContractChart(force) {
    const k = key(S.sel.cp, S.sel.ki), d = buildC(S.sel.cp, S.sel.ki, S.M);
    if (force || CH.ckey !== k) { setAll(CH.c.c, d.c); setAll(CH.c.vw, d.vw); CH.ckey = k; CH.c.chart.timeScale().fitContent(); }
    else { feed(CH.c.c, d.c); feed(CH.c.vw, d.vw); }
  }
  function updateCharts() {
    const d = buildQ(S.M, S.off), q = CH.q, nOld = q.n || 0, n = d.c.length;
    let r = null; try { r = q.chart.timeScale().getVisibleLogicalRange(); } catch (e) {}
    const atEdge = !r || r.to >= nOld - 1.5;
    feedQ(q, d, S.off);
    if (n !== nOld) { if (atEdge) followQ(q, n, nOld === 0); else q.n = n; }
    setContractChart(false);
    renderLegend();
  }
  function setView(v) {
    S.view = v;
    $('tabQ').classList.toggle('on', v === 'Q'); $('tabC').classList.toggle('on', v === 'C');
    $('chartQ').classList.toggle('hidden', v !== 'Q'); $('chartC').classList.toggle('hidden', v !== 'C');
    renderLegend();
    if (v === 'C') requestAnimationFrame(() => { try { CH.c.chart.timeScale().fitContent(); } catch (e) {} });
    else requestAnimationFrame(() => { try { placeLabels(CH.q); } catch (e) {} });
  }
  function legendHTML(v) {
    const it = (c, name, val, dash) => '<span><i style="background:' + c + (dash ? ';height:0;border-top:2px dashed ' + c : '') + '"></i>' + name + ' <b>' + val + '</b></span>';
    const vol = v.vol == null ? '--' : v.vol >= 1e6 ? (v.vol / 1e6).toFixed(2) + 'M' : (v.vol / 1e3).toFixed(0) + 'K';
    return '<div class="lg-row">' + it(C_S17, '17', fmt(v.s17, 2)) + it(C_S63, '63', fmt(v.s63, 2)) + it(C_S199, '199', fmt(v.s199, 2)) + it(C_S600, '600', fmt(v.s600, 2)) + '</div>'
      + '<div class="lg-row">' + (v.time != null && v.close != null ? '<span class="lg-t' + (CH && CH.q.hover != null ? ' hov' : '') + '">' + hmT(v.time) + ' <b>' + v.close.toFixed(2) + '</b></span>' : '')
      + it(C_VW, 'VWAP', fmt(v.vw, 2)) + it(C_BAND, '\u03c3', fmt(v.dn, 2) + '\u2013' + fmt(v.up, 2), 1) + '<span>Vol <b>' + vol + '</b></span></div>';
  }
  function renderLegend() {
    if (!S || !CH) return;
    $('legend').innerHTML = S.view === 'Q' ? legendHTML(valsAt(CH.q))
      : '<div class="lg-row"><span>' + cName(S.sel.cp, S.sel.ki) + ' 1-min mid</span><span><i style="background:' + C_VW + '"></i>VWAP of mid</span></div>';
    $('chartNote').classList.toggle('hidden', S.view !== 'Q');
  }

  // ---------- play rendering ----------
  function renderMinute() {
    updateCharts();
    $('qqqLast').textContent = (spotAt(S.M) + S.off).toFixed(2);
    renderQuote(); renderPositions(); renderOrders(); renderAcct(); renderButtons();
    if (T.open) renderTicket();
  }
  function renderQuote() {
    const q = quote(S.M, S.sel.cp, S.sel.ki);
    $('selName').textContent = 'QQQ ' + cLong(S.sel.cp, S.sel.ki) + ' 0DTE';
    $('tabC').textContent = cName(S.sel.cp, S.sel.ki) + ' 1m';
    $('bidPx').textContent = q && q.bid != null ? px2(q.bid) : '--';
    $('askPx').textContent = q ? px2(q.ask) : '--';
    $('selMid').textContent = q && q.bid != null ? 'Mid ' + ((q.bid + q.ask) / 200).toFixed(2) + ' \u00b7 spread ' + px2(q.ask - q.bid) : 'No quote this minute';
  }
  function renderPositions() {
    const el = $('positions');
    if (!S.pos.size) { el.innerHTML = '<div class="empty">Flat</div>'; return; }
    el.innerHTML = '';
    for (const p of S.pos.values()) {
      const cost = posCost(p), bid = lastBid(p.cp, p.ki, S.M), pl = bid * 100 * p.qty - cost;
      const q = quote(S.M, p.cp, p.ki);
      const d = document.createElement('div');
      d.className = 'card' + (S.sel.cp === p.cp && S.sel.ki === p.ki ? ' sel' : '');
      d.innerHTML = '<div class="top"><b>' + cLong(p.cp, p.ki) + ' \u00d7' + p.qty + '</b><b class="' + cls(pl) + '">' + money(pl, true) + '</b></div>'
        + '<div class="meta">Avg ' + (cost / p.qty / 10000).toFixed(2) + ' (incl. fee) \u00b7 Bid ' + px2(bid) + ' \u00b7 Ask ' + (q ? px2(q.ask) : '--') + '</div>'
        + '<div class="pos-btns"><button class="sm sell-o" data-a="half">Sell \u00bd</button><button class="sm sell-o" data-a="all">Sell all</button></div>';
      d.addEventListener('click', (ev) => {
        const a = ev.target.getAttribute && ev.target.getAttribute('data-a');
        if (a) { quickSell(p, a); return; }
        select(p.cp, p.ki);
      });
      el.appendChild(d);
    }
  }
  const typeName = { mkt: 'Market', lmt: 'Limit', stp: 'Stop', tp: 'Take profit' };
  function renderOrders() {
    const el = $('orders');
    if (!S.orders.length) { el.innerHTML = '<div class="empty">None</div>'; return; }
    el.innerHTML = '';
    for (const o of S.orders) {
      const d = document.createElement('div'); d.className = 'card';
      d.innerHTML = '<div class="top"><b class="' + (o.act === 'buy' ? 'g' : 'o') + '">' + (o.act === 'buy' ? 'Buy ' : 'Sell ') + o.qty + ' ' + cName(o.cp, o.ki) + '</b>'
        + '<button class="sm" data-c="1">Cancel</button></div>'
        + '<div class="meta">' + typeName[o.type] + (o.type === 'mkt' ? ' \u00b7 fills next minute' : ' ' + px2(o.px)) + ' \u00b7 placed ' + hm(o.placed) + '</div>';
      d.querySelector('[data-c]').addEventListener('click', () => {
        const i = S.orders.indexOf(o); if (i >= 0) S.orders.splice(i, 1);
        toast('Cancelled'); renderOrders(); renderAcct(); renderButtons(); if (T.open) renderTicket();
        maybeEndAfterBlock();
      });
      el.appendChild(d);
    }
  }
  function renderAcct() {
    $('bpVal').textContent = money(bpFree());
    const r = realized(), o = openPnl(S.M);
    $('realVal').textContent = money(r, true); $('realVal').className = cls(r);
    $('openVal').textContent = money(o, true); $('openVal').className = cls(o);
  }
  function renderButtons() {
    const f = flat();
    const pb = $('pauseBtn'); pb.disabled = !f && !S.paused; pb.textContent = S.paused ? 'Resume' : 'Pause';
    const eb = $('endBtn'); eb.disabled = !f; if (!f) { eb.classList.remove('armed'); eb.textContent = 'End'; }
    const holding = S.pos.size > 0;
    $('tbFlat').classList.toggle('hidden', holding); $('tbHold').classList.toggle('hidden', !holding);
    $('buyCall').disabled = S.blockOver; $('buyPut').disabled = S.blockOver;
    if (holding) {
      const p = sellTarget(), half = p ? Math.max(1, Math.floor(p.qty / 2)) : 0;
      const pl = p ? lastBid(p.cp, p.ki, S.M) * 100 * p.qty - posCost(p) : 0, sub = p ? cName(p.cp, p.ki) + ' \u00d7' + p.qty + ' ' + money(pl, true) : '';
      const working = p ? S.orders.filter((o) => o.act === 'sell' && o.type === 'mkt' && o.cp === p.cp && o.ki === p.ki).reduce((a, o) => a + o.qty, 0) : 0;
      const busy = !p || working >= p.qty;
      $('sellHalfSub').textContent = p ? cName(p.cp, p.ki) + ' \u00d7' + half : ''; $('sellAllSub').textContent = busy && p ? 'selling\u2026' : sub;
      $('sellHalf').disabled = busy; $('sellAll').disabled = busy;
    }
    for (const b of $('mainCp').children) { b.classList.toggle('on', b.dataset.v === S.sel.cp); }
  }
  function sellTarget() { return S.pos.get(key(S.sel.cp, S.sel.ki)) || S.pos.values().next().value || null; }
  // Call <-> Put keeps the same distance from the money: 2 strikes OTM call -> 2 strikes OTM put, ATM -> ATM
  function mirrorKi(cpTo, ki) {
    const al = allowed(cpTo, S.M); if (!al.length) return ki;
    if (S.mode.range == null) return nearestDollar(cpTo, S.M, al);
    const atm = D.k[atmKi(S.M)], target = 2 * atm - D.k[ki];
    let best = al[0];
    for (const k of al) {
      const d = Math.abs(D.k[k] - target), db = Math.abs(D.k[best] - target);
      if (d < db - 1e-9 || (Math.abs(d - db) < 1e-9 && Math.abs(D.k[k] - atm) < Math.abs(D.k[best] - atm))) best = k;
    }
    return best;
  }
  function switchSide(cp) {
    if (!S || S.ended || cp === S.sel.cp) return;
    select(cp, mirrorKi(cp, S.sel.ki)); renderButtons();
  }
  function select(cp, ki) {
    if (T.open && (cp !== S.sel.cp || ki !== S.sel.ki)) T.pxTouched = false;
    S.sel = { cp, ki }; renderQuote(); setContractChart(false); renderPositions(); renderButtons(); renderLegend();
    if (T.open) renderTicket();
  }
  function quickSell(p, a) {
    const working = S.orders.filter((o) => o.act === 'sell' && o.type === 'mkt' && o.cp === p.cp && o.ki === p.ki).reduce((n, o) => n + o.qty, 0);
    if (working >= p.qty) { toast('Already selling ' + cName(p.cp, p.ki) + ' at market'); return; }   // spam-tap guard
    const q = Math.min(a === 'half' ? Math.max(1, Math.floor(p.qty / 2)) : p.qty, p.qty - working);
    placeOrder({ act: 'sell', type: 'mkt', cp: p.cp, ki: p.ki, qty: q });
    toast('Sell ' + q + ' ' + cName(p.cp, p.ki) + ' at market: fills at next minute\u2019s bid');
  }
  function placeOrder(o) {
    o.id = S.oid++; o.placed = S.M; o.resv = 0;
    if (S.paused) { S.paused = false; S.last = performance.now(); renderClock(); }   // pause is only while flat
    if (o.act === 'buy') { const q = quote(S.M, o.cp, o.ki); const px = o.type === 'mkt' ? q.ask : o.px; o.resv = (px * 100 + FEE) * o.qty; }
    S.orders.push(o);
    renderOrders(); renderAcct(); renderButtons(); if (T.open) renderTicket();
  }
  function maybeEndAfterBlock() { if (S && !S.ended && S.blockOver && flat()) endRep('block'); }
  function banner(t) { const b = $('banner'); b.textContent = t; b.classList.remove('hidden'); }
  let toastT = null;
  function toast(t) { const el = $('toast'); el.textContent = t; el.classList.remove('hidden'); clearTimeout(toastT); toastT = setTimeout(() => el.classList.add('hidden'), 2600); }

  // ---------- ticket ----------
  const T = { open: false, side: 'buy', type: 'mkt', px: 100, pxTouched: false, qty: 1 };
  function openTicket(side) {
    T.open = true; T.side = side; T.pxTouched = false;
    if (side === 'sell') {
      T.type = 'mkt';
      if (!S.pos.get(key(S.sel.cp, S.sel.ki))) { const p = S.pos.values().next().value; if (p) S.sel = { cp: p.cp, ki: p.ki }; }
      const p = S.pos.get(key(S.sel.cp, S.sel.ki)); T.qty = p ? p.qty : 1;
    } else { T.type = 'mkt'; T.qty = 1; }   // every fresh buy ticket opens on Market (Limit is never sticky)
    $('sheet').classList.remove('hidden'); $('sheetBack').classList.remove('hidden');
    renderQuote(); setContractChart(false); renderTicket(true);
  }
  function closeTicket() { T.open = false; $('sheet').classList.add('hidden'); $('sheetBack').classList.add('hidden'); }
  function defaultPx(q) {
    if (!q) return 100;
    const bid = q.bid == null ? 0 : q.bid, mid = q.ask == null ? bid : Math.round((bid + q.ask) / 2);
    if (T.type === 'stp') return Math.max(1, bid - 10);
    if (T.type === 'tp') return bid + 20;
    return Math.max(1, mid);
  }
  function maxQty() {
    if (T.side === 'sell') { const p = S.pos.get(key(S.sel.cp, S.sel.ki)); return p ? p.qty : 0; }
    return Math.max(0, S.mode.cap - inUse());
  }
  function renderTicket(scroll) {
    const M = S.M, cp = S.sel.cp, ki = S.sel.ki, pos = S.pos.get(key(cp, ki));
    let q = quote(M, cp, ki);
    if (!q && pos) { const iv = offIntrinsic(cp, ki, M); if (iv != null) q = { bid: iv, ask: null }; }   // held strike left the data: sell at intrinsic
    $('tkName').textContent = cLong(cp, ki) + ' \u00b7 0DTE';
    $('tkBid').textContent = q && q.bid != null ? px2(q.bid) : '--';
    $('tkAsk').textContent = q ? px2(q.ask) : '--';
    for (const b of $('cpSeg').children) b.classList.toggle('on', b.dataset.v === cp);
    // strikes
    const al = allowed(cp, M), list = al.slice();
    if (!list.includes(ki) && quote(M, cp, ki)) { list.push(ki); list.sort((a, b) => a - b); }
    const atm = atmKi(M), sl = $('strikeList'), st = sl.scrollTop;
    sl.innerHTML = list.map((k) => {
      const qq = quote(M, cp, k);
      return '<button class="strike-row' + (k === ki ? ' on' : '') + '" data-k="' + k + '"><span>' + kLabel(k) + (k === atm ? '<span class="atm">ATM</span>' : '') + (al.includes(k) ? '' : '<span class="atm">' + (S.pos.has(key(cp, k)) ? 'held' : 'out of range') + '</span>') + '</span>'
        + '<span class="g">' + px2(qq.bid) + '</span><span class="o">' + px2(qq.ask) + '</span></button>';
    }).join('');
    if (scroll) { const on = sl.querySelector('.on'); if (on) sl.scrollTop = on.offsetTop - sl.clientHeight / 2 + on.clientHeight / 2; } else sl.scrollTop = st;
    $('strikeNote').textContent = S.mode.range == null ? 'Baby: the strike whose ask is closest to 1.00, and one on each side.' : S.mode.name + ': strikes within $' + S.mode.range + ' of QQQ.';
    // side / type
    if (T.side === 'sell' && !pos) T.side = 'buy';
    if (T.side === 'buy' && (T.type === 'stp' || T.type === 'tp')) T.type = 'mkt';
    for (const b of $('sideSeg').children) { b.classList.toggle('on', b.dataset.v === T.side); if (b.dataset.v === 'sell') b.disabled = !pos; if (b.dataset.v === 'buy') b.disabled = S.blockOver; }
    for (const b of $('typeSeg').children) { b.classList.toggle('on', b.dataset.v === T.type); b.disabled = T.side === 'buy' && (b.dataset.v === 'stp' || b.dataset.v === 'tp'); }
    // price
    const showPx = T.type !== 'mkt';
    $('pxRow').classList.toggle('hidden', !showPx);
    if (!T.pxTouched) T.px = defaultPx(q);
    $('pxLabel').textContent = { lmt: 'Limit price', stp: 'Stop price (sells when the bid drops to it)', tp: 'Take-profit price (sells when the bid reaches it)' }[T.type] || '';
    if (document.activeElement !== $('pxInput')) $('pxInput').value = px2(T.px);
    // qty
    const mx = maxQty();
    T.qty = Math.max(mx > 0 ? 1 : 0, Math.min(T.qty, mx));
    if (document.activeElement !== $('qtyInput')) $('qtyInput').value = String(T.qty);
    $('qtyCap').textContent = T.side === 'buy' ? '(max ' + S.mode.cap + ' open; ' + mx + ' left)' : '(you hold ' + (pos ? pos.qty : 0) + ')';
    // totals
    const fillPx = T.type === 'mkt' ? (q ? (T.side === 'buy' ? q.ask : q.bid) : null) : T.px;
    const fees = FEE * T.qty;
    let total = null, left = bpFree();
    if (fillPx != null) {
      total = T.side === 'buy' ? fillPx * 100 * T.qty + fees : fillPx * 100 * T.qty - fees;
      left = T.side === 'buy' ? bpFree() - total : bpFree() + (S.mode.settled ? 0 : total);
    }
    $('estTotal').textContent = total == null ? '--' : money(total) + (T.type === 'mkt' ? ' (at ' + px2(fillPx) + ' now)' : '');
    $('estFees').textContent = money(fees);
    $('bpLeft').textContent = money(left) + (S.mode.settled && T.side === 'sell' ? ' (settled only)' : '');
    $('fillNote').textContent = {
      mkt: T.side === 'buy' ? 'Market buy fills at the next minute\u2019s ask.' : 'Market sell fills at the next minute\u2019s bid.',
      lmt: T.side === 'buy' ? 'Fills on a later minute when the ask is at or below your price (at that ask).' : 'Fills on a later minute when the bid is at or above your price (at that bid).',
      stp: 'Triggers on a later minute when the bid is at or below your stop, and fills at that bid.',
      tp: 'Fills on a later minute when the bid is at or above your price (at that bid).',
    }[T.type] + (q && q.ask == null ? ' This strike has left the data, so its bid is its intrinsic value.' : '');
    // position
    $('tkPos').classList.toggle('hidden', !pos);
    if (pos) { const c = posCost(pos), b = lastBid(cp, ki, M), pl = b * 100 * pos.qty - c; $('tkPosText').innerHTML = 'You hold ' + pos.qty + ' \u00b7 avg ' + (c / pos.qty / 10000).toFixed(2) + ' \u00b7 <span class="' + cls(pl) + '">' + money(pl, true) + '</span>'; }
    // validation
    let err = '';
    if (!q) err = 'No quote for this contract this minute.';
    else if (T.side === 'buy') {
      if (q.ask == null) err = 'No quote for this contract this minute.';
      else if (S.blockOver) err = 'Block\u2019s over: no new buys.';
      else if (!al.includes(ki)) err = 'This strike is outside ' + S.mode.name + '\u2019s range right now.';
      else if (mx <= 0) err = S.mode.name + ' allows ' + S.mode.cap + ' contract' + (S.mode.cap > 1 ? 's' : '') + ' at a time.';
      else if (total != null && total > bpFree()) err = 'Not enough buying power.';
    } else {
      if (!pos) err = 'Nothing to sell on this contract.';
      else if (T.type === 'stp' && q.bid != null && T.px >= q.bid) err = 'A stop must be below the bid (' + px2(q.bid) + ').';
      else if (q.bid == null && T.type === 'mkt') err = 'No bid right now.';
    }
    $('tkMsg').textContent = err;
    const sb = $('submitBtn');
    sb.disabled = !!err || T.qty <= 0;
    sb.className = 'big ' + (T.side === 'buy' ? 'buy' : 'sell');
    sb.textContent = (T.side === 'buy' ? 'Buy ' : 'Sell ') + T.qty + ' ' + cName(cp, ki) + ' \u00b7 ' + typeName[T.type] + (T.type === 'mkt' ? '' : ' ' + px2(T.px));
  }
  function wireTicket() {
    $('buyCall').addEventListener('click', () => { if (!S || S.ended || S.blockOver) return; switchSide('C'); openTicket('buy'); });
    $('buyPut').addEventListener('click', () => { if (!S || S.ended || S.blockOver) return; switchSide('P'); openTicket('buy'); });
    $('sellHalf').addEventListener('click', () => { const p = sellTarget(); if (p) quickSell(p, 'half'); });
    $('sellAll').addEventListener('click', () => { const p = sellTarget(); if (p) quickSell(p, 'all'); });
    $('openTk').addEventListener('click', () => openTicket(S.pos.get(key(S.sel.cp, S.sel.ki)) ? 'sell' : (S.pos.size && S.blockOver ? 'sell' : 'buy')));
    $('mainCp').addEventListener('click', (e) => { const b = e.target.closest('[data-v]'); if (b) switchSide(b.dataset.v); });
    $('tkClose').addEventListener('click', closeTicket);
    $('sheetBack').addEventListener('click', closeTicket);
    $('cpSeg').addEventListener('click', (e) => {
      const v = e.target.dataset && e.target.dataset.v; if (!v || v === S.sel.cp) return;
      switchSide(v); renderTicket(true);
    });
    $('strikeList').addEventListener('click', (e) => { const b = e.target.closest('[data-k]'); if (b) select(S.sel.cp, Number(b.dataset.k)); });
    $('sideSeg').addEventListener('click', (e) => { const v = e.target.dataset && e.target.dataset.v; if (!v || e.target.disabled) return; T.side = v; T.pxTouched = false; if (v === 'sell') { const p = S.pos.get(key(S.sel.cp, S.sel.ki)); T.qty = p ? p.qty : 1; } else T.qty = 1; renderTicket(); });
    $('typeSeg').addEventListener('click', (e) => { const v = e.target.dataset && e.target.dataset.v; if (!v || e.target.disabled) return; T.type = v; T.pxTouched = false; renderTicket(); });
    $('pxMinus').addEventListener('click', () => { T.px = Math.max(1, T.px - 1); T.pxTouched = true; renderTicket(); });
    $('pxPlus').addEventListener('click', () => { T.px += 1; T.pxTouched = true; renderTicket(); });
    $('pxInput').addEventListener('change', () => { const v = Math.round(parseFloat($('pxInput').value) * 100); if (v > 0) { T.px = v; T.pxTouched = true; } $('pxInput').blur(); renderTicket(); });
    document.querySelector('.qchips').addEventListener('click', (e) => {
      const w = e.target.dataset && e.target.dataset.q; if (!w) return;
      const q = quote(S.M, S.sel.cp, S.sel.ki); if (!q) return;
      const bid = q.bid == null ? 0 : q.bid;
      T.px = Math.max(1, w === 'bid' ? bid : w === 'ask' ? q.ask : Math.round((bid + q.ask) / 2)); T.pxTouched = true; renderTicket();
    });
    $('qtyMinus').addEventListener('click', () => { T.qty = Math.max(1, T.qty - 1); renderTicket(); });
    $('qtyPlus').addEventListener('click', () => { T.qty = Math.min(maxQty(), T.qty + 1); renderTicket(); });
    $('qtyInput').addEventListener('change', () => { const v = parseInt($('qtyInput').value, 10); if (v > 0) T.qty = Math.min(v, maxQty()); $('qtyInput').blur(); renderTicket(); });
    $('tkHalf').addEventListener('click', () => { const p = S.pos.get(key(S.sel.cp, S.sel.ki)); if (p) { quickSell(p, 'half'); closeTicket(); } });
    $('tkAll').addEventListener('click', () => { const p = S.pos.get(key(S.sel.cp, S.sel.ki)); if (p) { quickSell(p, 'all'); closeTicket(); } });
    $('submitBtn').addEventListener('click', () => {
      if (!T.open) return;
      renderTicket(); if ($('submitBtn').disabled) return;
      const o = { act: T.side, type: T.type, cp: S.sel.cp, ki: S.sel.ki, qty: T.qty };
      if (T.type !== 'mkt') o.px = T.px;
      placeOrder(o);
      toast((o.act === 'buy' ? 'Buy ' : 'Sell ') + o.qty + ' ' + cName(o.cp, o.ki) + ' ' + typeName[o.type] + (o.px ? ' ' + px2(o.px) : '') + ' sent');
      closeTicket();
    });
  }
  function nearestOf(list, ki) { let b = list[0]; for (const k of list) if (Math.abs(D.k[k] - D.k[ki]) < Math.abs(D.k[b] - D.k[ki])) b = k; return b; }

  // ---------- rep start ----------
  function pickDay(block) {
    const last = LS.get('ft_last', null);
    let c = POOL.days.filter((d) => !d.held && d.blocks.includes(block));
    if (c.length > 1) c = c.filter((d) => d.id !== last);
    return c[Math.floor(Math.random() * c.length)];
  }
  async function startRep(modeId, blockId) {
    const mode = MODES.find((m) => m.id === modeId), block = BLOCKS.find((b) => b.id === blockId);
    $('homeMsg').classList.add('err'); $('homeMsg').textContent = 'Loading a morning\u2026'; $('goBtn').disabled = true;
    let dayId = null;
    try {
      if (!LC) throw new Error('the chart library did not load; reload the page');
      const getJSON = async (u, o) => { const r = await fetch(u, o); if (!r.ok) throw new Error('server said ' + r.status); return r.json(); };
      if (!POOL) POOL = await getJSON('pool.json', { cache: 'no-cache' });
      let pick = pickDay(blockId);
      if (TEST && QS.get('day')) pick = POOL.days.find((d) => d.id === QS.get('day')) || pick;
      if (!pick) throw new Error('no morning available for this block');
      D = prepDay(await getJSON('days/' + pick.id + '.json'));
      LS.set('ft_last', pick.id); dayId = pick.id;
    } catch (e) {
      $('homeMsg').textContent = 'Could not load a morning (' + e.message + '). Check your connection and try again.'; $('goBtn').disabled = false; return;
    }
    $('homeMsg').textContent = ''; $('goBtn').disabled = false;
    let off = 0; while (off === 0) off = Math.floor(Math.random() * 41) - 20;
    if (TEST && QS.get('off')) off = Number(QS.get('off')) || off;
    S = { mode, block, off, day: dayId, M: block.s, t: block.s * 60, E: block.e, last: performance.now(), paused: false, hidden: false, ended: false, blockOver: false,
      spent: 0, proceeds: 0, orders: [], trades: [], fills: [], pos: new Map(), oid: 1, view: 'Q', sel: { cp: 'C', ki: 0 } };
    const al = allowed('C', S.M);
    S.sel.ki = mode.range == null ? nearestDollar('C', S.M, al) : (al.length ? nearestOf(al, atmKi(S.M)) : atmKi(S.M));
    show('play');
    $('repLabel').textContent = mode.name + ' \u00b7 ' + block.long + ' PT';
    $('banner').classList.add('hidden');
    $('ruleNote').textContent = mode.desc + ' Fees $0.02 per contract per side. Pause only while flat.';
    closeTicket();
    initCharts(); setView('Q');
    renderMinute(); renderClock();
    clearInterval(timer); timer = setInterval(tick, 250);
  }

  // ---------- end of rep ----------
  let lastEntry = null, endChart = null;
  function endRep(reason) {
    if (S.ended) return;
    S.ended = true; S.endM = reason === 'data' ? D.end + 1 : S.M; clearInterval(timer); closeTicket(); clearLive();
    const pnl = S.proceeds - S.spent;
    const entry = { mode: S.mode.id, block: S.block.id, pnl: Math.round(pnl) / 100, trades: S.trades.length, recognized: false, ts: Date.now() };
    const log = LS.get('ft_log', []); log.push(entry); LS.set('ft_log', log); lastEntry = entry;
    show('end');
    $('endPnl').textContent = money(pnl, true); $('endPnl').className = 'end-pnl ' + cls(pnl);
    const why = { stop: 'Down ' + money(Math.abs(pnl)) + ' \u2014 the \u2212$' + Math.round((S.mode.maxLoss || 0) / 100) + ' stop sells at the next available bid, so fast drops can go past it.', data: 'The data ended: anything open was closed at the last bid.', block: '', tap: '' }[reason] || '';
    $('endSub').textContent = S.mode.name + ' \u00b7 ' + S.block.long + ' PT \u00b7 ' + S.trades.length + ' trade' + (S.trades.length === 1 ? '' : 's') + ' \u00b7 fees ' + money(FEE * S.fills.reduce((a, f) => a + f.qty, 0)) + (why ? ' \u00b7 ' + why : '');
    let dayTxt = '';
    try { const ds = atob(D.r); const dt = new Date(ds + 'T12:00:00Z'); dayTxt = dt.toLocaleDateString('en-US', { weekday: 'long', month: 'short', day: 'numeric', year: 'numeric', timeZone: 'UTC' }); } catch (e) { dayTxt = ''; }
    $('endDay').textContent = dayTxt ? 'This was ' + dayTxt + '. Real prices below (the practice shift was ' + (S.off > 0 ? '+' : '') + S.off + ').' : '';
    $('recogChk').checked = false;
    renderEndChart();
    renderLoseBetter(); renderPickBetter();
    window.scrollTo(0, 0);
  }
  function renderEndChart() {
    if (endChart) { try { endChart.chart.remove(); } catch (e) {} }
    endChart = makeQChart($('chartE'));
    const d = buildQ(S.endM, 0);
    fillQ(endChart, d, 0);
    const lastT = d.c.length ? d.c[d.c.length - 1].time : T0;
    const mk = S.fills.slice().sort((a, b) => a.m - b.m).map((f) => ({
      time: Math.min(T0 + Math.floor(f.m / 2) * 120, lastT),
      position: f.act === 'buy' ? 'belowBar' : 'aboveBar', shape: f.act === 'buy' ? 'arrowUp' : 'arrowDown',
      color: f.act === 'buy' ? C_UP : '#F27A1A', text: (f.act === 'buy' ? 'B ' : 'S ') + px2(f.px),
    }));
    try { LC.createSeriesMarkers(endChart.c, mk); } catch (e) {}
    const from = T0 + Math.max(0, S.block.s - 30) * 60;
    requestAnimationFrame(() => { try { endChart.chart.timeScale().setVisibleRange({ from, to: lastT }); placeLabels(endChart); } catch (e) {} });
  }
  const tradePnl = (t) => t.exits.reduce((a, e) => a + e.px * 100 * e.qty - FEE * e.qty, 0) - t.cost;
  const avgExit = (t) => { const q = t.exits.reduce((a, e) => a + e.qty, 0); return q ? t.exits.reduce((a, e) => a + e.px * e.qty, 0) / q : 0; };
  function renderLoseBetter() {
    const el = $('loseBetter');
    if (!S.trades.length) { el.innerHTML = '<div class="empty">No trades this rep.</div>'; return; }
    el.innerHTML = S.trades.map((t) => {
      const lastM = t.exits.length ? t.exits[t.exits.length - 1].m : t.m;
      let hi = -1, hiM = t.m;
      for (let m = t.m; m <= lastM; m++) { const q = quote(m, t.cp, t.ki); if (q && q.bid != null && q.bid > hi) { hi = q.bid; hiM = m; } }
      const pl = tradePnl(t);
      return '<div class="card line"><div class="top"><span class="k">' + t.n + '. ' + cLong(t.cp, t.ki, 0) + ' \u00d7' + t.qty + '</span><b class="' + cls(pl) + '">' + money(pl, true) + '</b></div>'
        + '<div class="meta">Bought ' + px2(t.px) + ' at ' + hm(t.m) + ', out by ' + hm(lastM) + '</div>'
        + '<div>It was up to <b>' + px2(hi) + '</b> while you held (at ' + hm(hiM) + '), you sold at <b>' + (avgExit(t) / 100).toFixed(2) + '</b>' + (t.exits.length > 1 ? ' (avg)' : '') + '.</div></div>';
    }).join('');
  }
  function bidAtOrBefore(m, cp, ki) { return lastBid(cp, ki, m); }
  function altResult(t, kiAlt) {
    const qa = quote(t.m, t.cp, kiAlt);
    if (!qa) return { err: 'no quote at ' + hm(t.m) };
    const per = qa.ask * 100 + FEE, n = Math.min(S.mode.cap, Math.floor(t.cost / per));   // same dollars, but never more contracts than the mode allows
    if (n < 1) return { err: 'one contract cost ' + money(per) + ', more than your ' + money(t.cost) };
    let given = 0, acc = 0, proceeds = 0;
    t.exits.forEach((e, i) => {
      acc += e.qty; const target = i === t.exits.length - 1 ? n : Math.round((n * acc) / t.qty), q = target - given; given = target;
      if (q > 0) proceeds += bidAtOrBefore(e.m, t.cp, kiAlt) * 100 * q - FEE * q;
    });
    return { n, ask: qa.ask, pnl: proceeds - n * per };
  }
  function renderPickBetter() {
    const el = $('pickBetter');
    if (!S.trades.length) { el.innerHTML = '<div class="empty">No trades this rep.</div>'; return; }
    el.innerHTML = S.trades.map((t) => {
      const spot = spotAt(t.m); let atm = 0, bd = 1e9; D.k.forEach((k, i) => { const d = Math.abs(k - spot); if (d < bd) { bd = d; atm = i; } });
      const steps = Math.min(2, Math.abs(atm - t.ki)), kiA = t.ki + Math.sign(atm - t.ki) * steps;
      const kiB = nearestDollar(t.cp, t.m);
      const lineFor = (label, ki, same) => {
        if (same) return '<div>' + label + ': that was your strike.</div>';
        const r = altResult(t, ki);
        if (r.err) return '<div>' + label + ' (' + cName(t.cp, ki, 0) + '): ' + r.err + '.</div>';
        return '<div>' + label + ' (' + cName(t.cp, ki, 0) + '): \u00d7' + r.n + ' at ' + px2(r.ask) + ' \u2192 <b class="' + cls(r.pnl) + '">' + money(r.pnl, true) + '</b></div>';
      };
      const mine = tradePnl(t);
      return '<div class="card line"><div class="top"><span class="k">' + t.n + '. ' + money(t.cost) + ' on ' + cName(t.cp, t.ki, 0) + ' at ' + hm(t.m) + '</span><b class="' + cls(mine) + '">' + money(mine, true) + '</b></div>'
        + (steps === 0 ? '<div>2 strikes closer: you were already at the money.</div>' : lineFor(steps === 2 ? '2 strikes closer' : '1 strike closer (at the money)', kiA, false))
        + lineFor('Ask nearest 1.00', kiB, kiB === t.ki) + '</div>';
    }).join('');
  }

  // ---------- stats ----------
  function renderStats() {
    const log = LS.get('ft_log', []).filter((e) => e && typeof e.pnl === 'number');
    const counted = log.filter((e) => !e.recognized);
    const table = (groups, keyf) => {
      let h = '<table><tr><th></th><th>Total</th><th>Reps</th><th>Avg win</th><th>Avg loss</th></tr>';
      for (const g of groups) {
        const rs = counted.filter((e) => keyf(e) === g.id), tot = rs.reduce((a, e) => a + e.pnl, 0);
        const w = rs.filter((e) => e.pnl > 0), l = rs.filter((e) => e.pnl < 0);
        const avg = (a) => (a.length ? money((a.reduce((s, e) => s + e.pnl, 0) / a.length) * 100, true) : '\u2013');
        h += '<tr><td>' + g.name + '</td><td class="' + cls(tot) + '">' + (rs.length ? money(tot * 100, true) : '\u2013') + '</td><td>' + rs.length + '</td><td>' + avg(w) + '</td><td>' + avg(l) + '</td></tr>';
      }
      return h + '</table>';
    };
    $('statsMode').innerHTML = table(MODES, (e) => e.mode);
    $('statsBlock').innerHTML = table(BLOCKS.map((b) => ({ id: b.id, name: b.long })), (e) => e.block);
    const sk = log.length - counted.length;
    $('statsSkipped').textContent = sk ? sk + ' rep' + (sk > 1 ? 's' : '') + ' marked recognized (not counted).' : '';
  }

  // ---------- screens ----------
  let statsFrom = 'home';
  function show(id) { for (const s of ['home', 'play', 'end', 'stats']) $(s).classList.toggle('hidden', s !== id); }
  function renderHome() {
    $('modeGrid').innerHTML = MODES.map((m) => '<button class="chip' + (m.id === home.mode ? ' on' : '') + '" data-m="' + m.id + '">' + m.name + '</button>').join('');
    $('blockGrid').innerHTML = BLOCKS.map((b) => '<button class="chip' + (b.id === home.block ? ' on' : '') + '" data-b="' + b.id + '">' + b.label + '</button>').join('');
    $('modeNote').textContent = MODES.find((m) => m.id === home.mode).desc;
  }
  function wire() {
    $('modeGrid').addEventListener('click', (e) => { const m = e.target.dataset && e.target.dataset.m; if (m) { home.mode = m; LS.set('ft_mode', m); renderHome(); } });
    $('blockGrid').addEventListener('click', (e) => { const b = e.target.dataset && e.target.dataset.b; if (b) { home.block = b; LS.set('ft_block', b); renderHome(); } });
    $('goBtn').addEventListener('click', () => startRep(home.mode, home.block));
    $('statsBtn').addEventListener('click', () => { statsFrom = 'home'; renderStats(); show('stats'); });
    $('endStatsBtn').addEventListener('click', () => { statsFrom = 'end'; renderStats(); show('stats'); });
    $('statsBack').addEventListener('click', () => show(statsFrom));
    $('againBtn').addEventListener('click', () => { show('home'); startRep(S.mode.id, S.block.id); });
    $('homeBtn').addEventListener('click', () => { renderHome(); show('home'); });
    $('recogChk').addEventListener('change', () => {
      if (!lastEntry) return;
      lastEntry.recognized = $('recogChk').checked;
      const log = LS.get('ft_log', []); const e = log.find((x) => x && x.ts === lastEntry.ts);
      if (e) { e.recognized = lastEntry.recognized; LS.set('ft_log', log); }
    });
    $('tabQ').addEventListener('click', () => setView('Q'));
    $('tabC').addEventListener('click', () => setView('C'));
    $('pauseBtn').addEventListener('click', () => {
      if (!S || S.ended) return;
      if (S.paused) { S.paused = false; S.last = performance.now(); }
      else if (flat()) S.paused = true;
      renderButtons(); renderClock();
    });
    let armT = null;
    $('endBtn').addEventListener('click', () => {
      if (!S || S.ended || !flat()) return;
      const b = $('endBtn');
      if (b.classList.contains('armed')) { clearTimeout(armT); b.classList.remove('armed'); b.textContent = 'End'; endRep('tap'); return; }
      b.classList.add('armed'); b.textContent = 'Sure?';
      armT = setTimeout(() => { b.classList.remove('armed'); b.textContent = 'End'; }, 3000);
    });
    wireTicket();
  }

  wire(); renderHome(); show('home'); recoverLive();
  if (TEST) {   // test hooks only (no UI)
    window.__ft = { get S() { return S; }, get D() { return D; }, get CH() { return CH; }, get endChart() { return endChart; }, quote, spotAt, allowed, bpFree, inUse, nearestDollar, atmKi, mirrorKi, buildQ, valsAt, MODES };
  }
  // Read the Morning (rtm.js) reuses this 2-min chart. Additive hook only: the simulator never calls it, and
  // build() swaps the day in just for the call, so a rep's own day data is never touched.
  window.FTChart = {
    make: makeQChart, fill: fillQ, feed: feedQ, place: placeLabels, legend: legendHTML, vals: valsAt, prep: prepDay, T0,
    build(day, M, off) { const keep = D; D = day; try { return buildQ(M, off); } finally { D = keep; } },
    colors: { up: C_UP, dn: C_DN, vw: C_VW, s17: C_S17, s63: C_S63, s199: C_S199, s600: C_S600 },
  };
})();
