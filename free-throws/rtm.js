/* Read the Morning — read a hidden morning's 6:25 card, lock in a read, then watch 6:30–9:00 play.
   Data: rtm.json (built by rtm_build.py) + the simulator's days/<id>.json for the 2-min chart.
   Chart: window.FTChart from app.js (same candles, SMA 17/63/199/600, VWAP ±1σ, volume, ROC, MACD). */
(function () {
  'use strict';
  const FT = window.FTChart, LC = window.LightweightCharts;
  const QS = new URLSearchParams(location.search);
  const TEST = Number(QS.get('test')) > 0;
  const PLAY_MS = TEST && Number(QS.get('rms')) > 0 ? Number(QS.get('rms')) : 20000;   // the morning plays in ~20 s
  const FEE = 0.02;          // $ per contract per side, same as the simulator
  const LS = {
    get(k, d) { try { const v = localStorage.getItem(k); return v == null ? d : JSON.parse(v); } catch (e) { return d; } },
    set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); return true; } catch (e) { return false; } },
  };
  const $ = (id) => document.getElementById(id);

  // ---------- words ----------
  const GAP_NAME = ['Big gap down', 'Gap down', 'Flat open', 'Gap up', 'Big gap up'];
  const GAP_DEF = ['more than 1\u03c3 down', '0.3\u20131\u03c3 down', 'within \u00b10.3\u03c3', '0.3\u20131\u03c3 up', 'more than 1\u03c3 up'];
  const GAP_PL = ['big gap-down mornings', 'gap-down mornings', 'flat opens', 'gap-up mornings', 'big gap-up mornings'];
  const TYPE_NAME = { trend: 'Trending, ride it', chop: 'Chop', dump: 'Dump continuing', unsure: 'Not sure' };
  const TIER_NAME = { atm: 'ATM', n12: '$1\u20132 OTM', n35: '$3\u20135 OTM', lotto: 'Lotto' };
  const TIER_IDS = ['atm', 'n12', 'n35', 'lotto'];
  const HOLD_NAME = { h1: '<10 min', h2: '10\u201330 min', h3: '30+ min' };
  const HOLD_SELL = { h1: 5, h2: 20, h3: 45 };
  const QUESTIONS = [
    { k: 'type', label: 'Day type', cls: 'g2', opts: [['trend', 'Trending, ride it'], ['chop', 'Chop'], ['dump', 'Dump continuing'], ['unsure', 'Not sure']] },
    { k: 'range', label: 'Range vs expected', cls: 'g2', opts: [['smaller', 'Smaller'], ['bigger', 'Bigger']] },
    { k: 'plan', label: 'Plan', cls: 'g3', opts: [['C', 'Calls'], ['P', 'Puts'], ['sit', 'Sit out']] },
    { k: 'dist', label: 'Distance', cls: 'g2', trade: 1, opts: [['atm', 'ATM'], ['n12', '$1\u20132 OTM'], ['n35', '$3\u20135 OTM'], ['lotto', 'Lotto']] },
    { k: 'hold', label: 'Hold', cls: 'g3', trade: 1, opts: [['h1', '<10 min'], ['h2', '10\u201330 min'], ['h3', '30+ min']] },
    { k: 'risk', label: 'Risk', cls: 'g4', trade: 1, opts: [['100', '$100'], ['200', '$200'], ['300', '$300'], ['500', '$500']] },
  ];

  // ---------- format ----------
  const p2 = (x) => (x == null || !isFinite(x) ? '--' : Number(x).toFixed(2));
  const pct = (x) => (x == null ? '--' : Math.round(x * 100) + '%');
  const sg = (x, n) => (x > 0 ? '+' : x < 0 ? '\u2212' : '') + Math.abs(x).toFixed(n == null ? 2 : n);
  const usd = (x, signed) => { const v = Math.round(x), a = '$' + Math.abs(v).toLocaleString('en-US'); return v < 0 ? '\u2212' + a : (signed && v > 0 ? '+' : '') + a; };
  const usd2 = (x, signed) => (x < 0 ? '\u2212' : signed && x > 0 ? '+' : '') + '$' + Math.abs(x).toFixed(2);
  const per100 = (r) => usd(r * 100, true) + ' per $100';
  const cls = (x) => (x > 0 ? 'pos' : x < 0 ? 'neg' : '');
  const nTxt = (n) => '<span class="n">n=' + n + '</span>';
  function hm(m) { const t = 390 + m; let h = Math.floor(t / 60); const mi = t % 60; h = ((h + 11) % 12) + 1; return h + ':' + String(mi).padStart(2, '0'); }
  const mark = (ok) => (ok == null ? '<span class="mk na">\u2013</span>' : ok ? '<span class="mk ok">\u2713</span>' : '<span class="mk no">\u2717</span>');

  // ---------- state ----------
  let R = null, day = null, dayId = null, D = null, off = 0, read = {}, stage = 'home', ch = null, play = null, lastEntry = null, statsFrom = 'home';

  // ---------- hub + screens ----------
  const SCREENS = ['home', 'play', 'end', 'stats', 'rtm', 'rtmStats'];
  function showR(id) { for (const s of SCREENS) { const el = $(s); if (el) el.classList.toggle('hidden', s !== id); } window.scrollTo(0, 0); }
  function setHub(h) {
    LS.set('rtm_hub', h);
    for (const b of $('hub').children) b.classList.toggle('on', b.dataset.h === h);
    $('ftHome').classList.toggle('hidden', h !== 'ft'); $('rtmHome').classList.toggle('hidden', h !== 'rtm');
  }
  function goHome() { stopPlay(); setHub('rtm'); showR('home'); }

  // ---------- load ----------
  async function getJSON(u, o) { const r = await fetch(u, o); if (!r.ok) throw new Error('server said ' + r.status); return r.json(); }
  function pickDay() {
    let recent = LS.get('rtm_recent', []); if (!Array.isArray(recent)) recent = [];
    const all = Object.keys(R.days).filter((k) => !R.days[k].held);
    let ids = all.filter((k) => !recent.includes(k));          // no repeats until most of the pool has been seen
    if (!ids.length) ids = all.filter((k) => k !== recent[recent.length - 1]);
    const id = ids[Math.floor(Math.random() * ids.length)];
    LS.set('rtm_recent', recent.concat(id).slice(-Math.max(1, Math.floor(all.length * 0.75))));
    return id;
  }
  async function start() {
    const msg = $('rtmHomeMsg'); msg.textContent = 'Loading a morning\u2026'; $('rtmGo').disabled = true;
    try {
      if (!FT || !LC) throw new Error('the chart library did not load; reload the page');
      if (!R) R = await getJSON('rtm.json', { cache: 'no-cache' });
      let id = pickDay();
      if (TEST && QS.get('rday') && R.days[QS.get('rday')]) id = QS.get('rday');
      if (!id) throw new Error('no morning available');
      D = FT.prep(await getJSON('days/' + id + '.json'));
      day = R.days[id]; dayId = id; LS.set('rtm_last', id);
    } catch (e) {
      msg.textContent = 'Could not load a morning (' + e.message + '). Check your connection and try again.'; $('rtmGo').disabled = false; return;
    }
    msg.textContent = ''; $('rtmGo').disabled = false;
    off = 0; while (off === 0) off = Math.floor(Math.random() * 41) - 20;     // whole-dollar practice shift, like the simulator
    if (TEST && QS.get('roff')) off = Number(QS.get('roff')) || off;
    read = {}; stage = 'card'; lastEntry = null;
    showR('rtm');
    $('rtmLabel').textContent = 'Read the Morning \u00b7 ' + day.card.wd;
    $('rtmClock').textContent = '6:25 PT'; $('rtmClock').classList.remove('live');
    $('rtmLast').textContent = p2(day.card.open + off);
    $('rtmChartLabel').textContent = '2-min \u00b7 yesterday\u2019s last 48 min';
    $('rtmReveal').classList.add('hidden'); $('rtmReveal').innerHTML = '';
    $('rtmPlayBar').classList.add('hidden');
    renderCard(); renderStrip(); initChart(); renderRead();
  }

  // ---------- 6:25 card ----------
  function row(label, value, tag, sub, tagCls) {
    return '<div class="rc-row"><div class="rc-top"><span class="rc-l">' + label + '</span><span class="rc-v">' + value
      + (tag ? ' <span class="tag ' + (tagCls || '') + '">' + tag + '</span>' : '') + '</span></div>' + (sub ? '<div class="rc-sub">' + sub + '</div>' : '') + '</div>';
  }
  function renderCard() {
    const c = day.card, B = R.buckets, s = c.sig;
    const g = B.by_gap[String(c.gc)], vr = B.by_vix['1'], vn = B.by_vix['0'];
    let h = '<div class="rc-head"><div><b>' + c.wd + '</b> \u00b7 6:25 PT</div><div class="rc-mute">Pre-market <b>' + p2(c.open + off) + '</b> \u00b7 yesterday\u2019s close ' + p2(c.pc + off) + '</div>'
      + '<div class="rc-mute small">The 6:30 open stands in for the 6:25 pre-market price.</div></div>';
    h += row('Gap', usd2(c.gap, true) + ' \u00b7 ' + sg(c.gap_s) + '\u03c3', GAP_NAME[c.gc], GAP_NAME[c.gc] + ' = ' + GAP_DEF[c.gc] + '. Filled by 9:30 on <b>' + pct(g.fill) + '</b> of ' + GAP_PL[c.gc] + ' ' + nTxt(g.n) + '.');
    h += row('VIX yesterday', p2(c.vix) + ' (' + sg(c.vix_chg) + ')', c.vix_rose ? 'chop lean' : '', c.vix_rose
      ? 'VIX rose more than 0.5. After that, <b>' + pct(vr.trend) + '</b> of mornings trended ' + nTxt(vr.n) + ' vs ' + pct(vn.trend) + ' otherwise ' + nTxt(vn.n) + '.'
      : 'VIX did not rise more than 0.5. Mornings like that trended ' + pct(vn.trend) + ' of the time ' + nTxt(vn.n) + '.', c.vix_rose ? 'warn' : '');
    h += row('Expected morning range', usd2(s) + ' <span class="rc-mute">(1.0\u03c3)</span>', '', 'Usual 6:30\u20139:00 range: 0.75\u20131.35\u03c3 = ' + usd2(0.75 * s) + '\u2013' + usd2(1.35 * s)
      + '. ATR(5) on the daily: ' + usd2(c.atr5) + ' (full days).');
    const t = B.by_trend, tn = { down: 'Below 50-day avg \u00b7 MACD under 0', up: 'Above 50-day avg \u00b7 MACD over 0', mixed: 'Mixed (50-day and MACD disagree)' }[c.trend];
    h += row('Daily trend', tn, c.trend === 'down' ? 'wider ranges' : 'normal ranges',
      'Mornings ran <b>' + p2(t[c.trend].rng) + '\u03c3</b> in this state ' + nTxt(t[c.trend].n) + (c.trend === 'up' ? '' : ' vs ' + p2(t.up.rng) + '\u03c3 above both ' + nTxt(t.up.n)) + '. Range only, not a side. Daily ROC and MACD were tested over 5 years: neither picked the side. They only line up with how big the morning runs, so use them as a size clue.', c.trend === 'down' ? 'warn' : '');
    if (c.prior_wide) h += row('Yesterday\u2019s range', p2(c.prng_s) + '\u03c3', 'wide', 'After days wider than 2.5\u03c3, mornings ran ' + p2(B.by_wide.rng) + '\u03c3 ' + nTxt(B.by_wide.n) + ' vs ' + p2(B.all.rng) + '\u03c3 overall ' + nTxt(B.all.n) + '.', 'warn');
    if (c.monday) { const w = B.weekday; h += row('Monday', '', pct(w.Monday.up) + ' up', pct(w.Monday.up) + ' of Mondays closed above the open (5 yr) ' + nTxt(w.Monday.n) + ' vs ' + pct(w.all.up) + ' for all days. The only side tilt that held up.'); }
    // Dec 26: how far out, how long, how much room, from past mornings that looked like this at 6:25 (this one left out)
    const K = c.like;
    if (K && K.n >= 8 && K.n12) {
      const f = K.n12, dead = ['atm', 'n12', 'n35'].every((t) => !K[t] || K[t].mean < 0), what = 'VIX ' + (c.vix_rose ? 'rose more than 0.5' : 'didn\u2019t jump') + ', gap ' + (Math.abs(c.gap_s) > 0.5 ? 'over' : 'under') + ' 0.5\u03c3';
      h += row('How far, how long, how much', dead ? 'Small or sit out' : f.mean > 0 ? '$1\u20132 OTM' : 'No clear edge', dead ? 'lost at every distance' : '', what + ' ' + nTxt(K.n) + '. Buying $1\u20132 OTM at the first ride and selling when it ended averaged <b class="' + cls(f.mean) + '">' + per100(f.mean) + '</b> and won ' + pct(f.win) + ' of mornings' + (f.mean > 0 && f.win < 0.5 ? ' (a few big ones carry the average)' : '') + '.'
        + '<br>How long: it peaked about <b>' + f.pk + ' min</b> in. Room: one contract dipped about <b>' + usd(f.dip) + '</b> first, so $100 of dip room is about ' + Math.max(1, Math.floor(100 / Math.max(1, f.dip))) + ' contracts.'
        + (K.n35 && !dead ? '<br>$3\u20135 OTM: ' + per100(K.n35.mean) + ', won ' + pct(K.n35.win) + '.' : ''), dead ? 'warn' : '');
    }
    h += '<div class="rc-foot">No side call here: before the open, direction is about a coin flip. The side comes from the first ride after 6:30.</div>';
    $('rtmCard').innerHTML = h;
  }
  function renderStrip() {
    const S = day.card.strip, W = 340, H = 118, padT = 8, padB = 16, padR = 52;
    let lo = Infinity, hi = -Infinity;
    for (const b of S) { lo = Math.min(lo, b[2]); hi = Math.max(hi, b[1]); }
    const span = hi - lo, sm = S.map((b) => b[4]);
    const smaIn = sm.every((v) => v != null && v >= lo - span * 0.6 && v <= hi + span * 0.6);
    if (smaIn) for (const v of sm) { lo = Math.min(lo, v); hi = Math.max(hi, v); }
    const y = (v) => padT + (hi - v) / (hi - lo || 1) * (H - padT - padB), cw = (W - padR) / S.length;
    let g = '';
    S.forEach((b, i) => {
      const x = i * cw + cw / 2, up = b[3] >= b[0], col = up ? FT.colors.up : FT.colors.dn;
      g += '<line x1="' + x + '" x2="' + x + '" y1="' + y(b[1]) + '" y2="' + y(b[2]) + '" stroke="' + col + '" stroke-width="1"/>';
      const yt = y(Math.max(b[0], b[3])), yb = y(Math.min(b[0], b[3]));
      g += '<rect x="' + (x - cw * 0.3) + '" y="' + yt + '" width="' + cw * 0.6 + '" height="' + Math.max(1, yb - yt) + '" fill="' + col + '"/>';
    });
    if (smaIn) g += '<polyline fill="none" stroke="#222" stroke-width="1.2" stroke-dasharray="4 3" points="' + sm.map((v, i) => (i * cw + cw / 2) + ',' + y(v)).join(' ') + '"/>';
    const last = S[S.length - 1][3];
    g += '<text x="' + (W - padR + 4) + '" y="' + (y(last) + 4) + '" class="sv-t">' + p2(last + off) + '</text>';
    if (Math.abs(y(last) + 4 - (padT + 8)) > 11) g += '<text x="' + (W - padR + 4) + '" y="' + (padT + 8) + '" class="sv-m">' + p2(hi + off) + '</text>';   // skip when it would print on top of the last close
    if (Math.abs(y(last) + 4 - (H - padB)) > 11) g += '<text x="' + (W - padR + 4) + '" y="' + (H - padB) + '" class="sv-m">' + p2(lo + off) + '</text>';
    g += '<text x="' + (cw / 2) + '" y="' + (H - 3) + '" class="sv-m">10 days ago</text><text x="' + (W - padR - 4) + '" y="' + (H - 3) + '" class="sv-m" text-anchor="end">yesterday</text>';
    const note = smaIn ? '<span><i class="dash"></i>50-day avg ' + p2(sm[sm.length - 1] + off) + '</span>'
      : '<span>50-day avg ' + p2(sm[sm.length - 1] + off) + ' (' + (sm[sm.length - 1] > hi ? 'above' : 'below') + ' the chart)</span>';
    $('rtmStrip').innerHTML = '<svg viewBox="0 0 ' + W + ' ' + H + '" preserveAspectRatio="none" role="img" aria-label="Daily candles, last 10 days">' + g + '</svg>'
      + '<div class="sv-note">' + note + '<span>MACD ' + (day.card.macd_pos ? 'over' : 'under') + ' 0</span></div>';
  }

  // ---------- chart (the simulator's) ----------
  const VIEW = { from: -1, to: 100 };     // 24 grey bars of yesterday + 75 two-minute bars for 6:30-9:00
  const VIEW_CARD = { from: -1, to: 40 }; // at 6:25: yesterday's last 48 min, with room for the open
  function initChart() {
    if (ch) { try { ch.chart.remove(); } catch (e) {} ch = null; }
    ch = FT.make($('rtmChart'));
    const d = FT.build(D, 0, off);
    FT.fill(ch, d, off);
    ch.chart.subscribeCrosshairMove(() => renderLegend());
    const fit = () => { try { ch.chart.timeScale().setVisibleLogicalRange(VIEW_CARD); FT.place(ch); } catch (e) {} };
    fit(); requestAnimationFrame(fit);
    renderLegend();
  }
  function renderLegend() { if (ch) $('rtmLegend').innerHTML = FT.legend(FT.vals(ch)); }
  window.addEventListener('resize', () => setTimeout(() => { try { if (ch) FT.place(ch); } catch (e) {} }, 150));

  // ---------- his read ----------
  function needed() { return QUESTIONS.filter((q) => !(q.trade && read.plan === 'sit')).map((q) => q.k); }
  function renderRead() {
    const box = $('rtmRead');
    let h = '<div class="label">Your read</div>';
    for (const q of QUESTIONS) {
      const offRow = q.trade && read.plan === 'sit';
      const lab = q.k === 'range' ? 'Range vs expected (' + usd2(day.card.sig) + ')' : q.label;
      h += '<div class="rq' + (offRow ? ' off' : '') + '"><div class="rq-l">' + lab + (offRow ? ' <span class="rc-mute">\u00b7 sitting out</span>' : '') + '</div><div class="chips ' + q.cls + '">'
        + q.opts.map(([v, t]) => '<button class="chip' + (read[q.k] === v ? ' on' : '') + '" data-k="' + q.k + '" data-v="' + v + '"' + (offRow || stage !== 'card' ? ' disabled' : '') + '>' + t + '</button>').join('') + '</div></div>';
    }
    const ready = needed().every((k) => read[k] != null);
    h += '<button id="rtmLock" class="big primary"' + (ready && stage === 'card' ? '' : ' disabled') + '>Lock it in \u00b7 play the morning</button>';
    if (stage === 'card') h += '<p class="note small">' + (ready ? 'Locked reads can\u2019t be changed.' : 'Pick one in each row' + (read.plan === 'sit' ? '' : ' (sit out skips the trade rows)') + '.') + '</p>';
    box.innerHTML = h;
  }
  $('rtmRead').addEventListener('click', (e) => {
    const b = e.target.closest('button'); if (!b || b.disabled || stage !== 'card') return;
    if (b.id === 'rtmLock') { lock(); return; }
    if (!b.dataset.k) return;
    read[b.dataset.k] = b.dataset.v; renderRead();
  });

  // ---------- play 6:30-9:00 ----------
  function lock() {
    if (!needed().every((k) => read[k] != null)) return;
    stage = 'play'; renderRead();
    $('rtmChartLabel').textContent = '2-min \u00b7 6:30\u20139:00 PT playing';
    $('rtmPlayBar').classList.remove('hidden');
    $('rtmClock').classList.add('live');
    try { $('rtmChart').scrollIntoView({ behavior: 'smooth', block: 'center' }); } catch (e) {}
    play = { t0: performance.now(), M: -1, timer: setInterval(stepPlay, 60) };
    stepPlay();
  }
  function stepPlay() {
    if (!play) return;
    const f = Math.min(1, (performance.now() - play.t0) / PLAY_MS), M = Math.round(f * 150);
    if (M !== play.M) {
      play.M = M;
      const d = FT.build(D, M, off); FT.feed(ch, d, off);
      try { ch.chart.timeScale().setVisibleLogicalRange(VIEW); } catch (e) {}
      renderLegend();
      $('rtmClock').textContent = hm(M) + ' PT';
      const last = d.c.length ? d.c[d.c.length - 1].close : null; if (last != null) $('rtmLast').textContent = p2(last);
    }
    if (f >= 1) finishPlay();
  }
  function stopPlay() { if (play) { clearInterval(play.timer); play = null; } }
  $('rtmSkip').addEventListener('click', () => { if (play) { play.t0 = -1e12; stepPlay(); } });
  function finishPlay() {
    stopPlay();
    stage = 'reveal';
    $('rtmPlayBar').classList.add('hidden');
    $('rtmClock').textContent = '9:00 PT'; $('rtmClock').classList.remove('live');
    $('rtmChartLabel').textContent = '2-min \u00b7 6:30\u20139:00 PT';
    const op = day.opt;
    if (op && LC.createSeriesMarkers) {
      const T0 = FT.T0, at = (m) => T0 + Math.floor(m / 2) * 120;
      const mk = [{ time: at(op.entry - 2), position: op.side === 1 ? 'belowBar' : 'aboveBar', shape: op.side === 1 ? 'arrowUp' : 'arrowDown', color: op.side === 1 ? FT.colors.up : FT.colors.dn, text: 'Ride ' + hm(op.entry) }];
      if (op.end < 150 && op.end > op.entry) mk.push({ time: at(Math.min(op.end, 149)), position: op.side === 1 ? 'aboveBar' : 'belowBar', shape: 'circle', color: '#F27A1A', text: 'Ride over ' + hm(op.end) });
      try { LC.createSeriesMarkers(ch.c, mk); } catch (e) {}
    }
    renderReveal();
    const el = $('rtmReveal'); el.classList.remove('hidden');
    try { el.scrollIntoView({ behavior: 'smooth', block: 'start' }); } catch (e) {}
  }

  // ---------- reveal ----------
  function contractName(f, side) { const k = f.k + off; return (Number.isInteger(k) ? k : k.toFixed(1)) + (side === 1 ? 'C' : 'P'); }
  function evaluate() {
    const o = day.out, op = day.opt, c = day.card, r = { notes: [] };
    r.typeOK = read.type === 'unsure' ? null : read.type === 'trend' ? o.t3 !== 'chop' : read.type === 'chop' ? o.t3 === 'chop' : o.t3 === 'trend down';
    r.rangeOK = (read.range === 'bigger') === o.bigger;
    const hasRide = !!(op && op.ride);
    // best distance on the ride side, held to the ride's end
    if (hasRide) {
      let best = null;
      for (const t of TIER_IDS) { const f = op.ride[t]; if (!f) continue; const ret = f.rx / f.ask - 1; if (!best || ret > best.ret) best = { t, ret, f }; }
      r.best = best;
    }
    r.usd = 0;
    if (read.plan === 'sit') {
      const f = hasRide ? op.ride.n12 : null;
      r.planOK = op && !op.ride ? null : (!f || f.rx <= f.ask);     // frozen quotes: can't score
      r.planTxt = 'Sitting out: <b>$0</b>. ' + (f ? 'The first ride (' + (op.side === 1 ? 'calls' : 'puts') + ' at ' + hm(op.em != null ? op.em : op.entry) + ') at $1\u20132 OTM held to the ride\u2019s end: <b class="' + cls(f.rx - f.ask) + '">' + per100(f.rx / f.ask - 1) + '</b>.' : (op ? (op.note || '') : 'No clean ride this morning.'));
      return r;
    }
    const side = read.plan === 'C' ? 1 : -1;
    if (!op) { r.planOK = null; r.planTxt = 'No clean ride this morning (the story never gave a RIDE), so a plan that waits for the first ride never trades: <b>$0</b>.'; return r; }
    if (!hasRide) { r.planOK = null; r.planTxt = (op.note || 'No option quotes at the ride entry.') + ' Not scored: <b>$0</b>.'; return r; }
    const f = (side === op.side ? op.ride : op.other)[read.dist];
    if (!f) { r.planOK = null; r.planTxt = 'No quote for that distance at the ride entry. Not scored.'; return r; }
    const risk = Number(read.risk), per = f.ask * 100 + FEE, n = Math.floor(risk / per), exit = f[read.hold];
    r.f = f; r.n = n; r.side = side;
    if (n < 1) { r.planOK = null; r.planTxt = 'One ' + contractName(f, side) + ' cost ' + usd2(per) + ', more than your ' + usd(risk) + ' risk: no contracts, <b>$0</b>. Not scored.'; return r; }
    r.usd = n * (exit - f.ask) * 100 - 2 * FEE * n; r.planOK = r.usd > 0;
    r.planTxt = (side === op.side ? 'The first ride was ' : 'The first ride was the other side (' + (op.side === 1 ? 'calls' : 'puts') + '). ') + (side === op.side ? (side === 1 ? 'calls' : 'puts') + '. ' : '')
      + 'You bought <b>' + n + ' \u00d7 ' + contractName(f, side) + '</b> at ' + p2(f.ask) + ' (' + hm(op.em != null ? op.em : op.entry) + ') = ' + usd2(n * per)
      + ', sold ' + HOLD_SELL[read.hold] + ' min later' + (op.em + HOLD_SELL[read.hold] > 150 ? ' (9:00)' : '') + ' at ' + p2(exit) + ' \u2192 <b class="' + cls(r.usd) + '">' + usd2(r.usd, true) + '</b>.';
    // hold vs peak (ride side, his distance)
    const fr = op.ride[read.dist];
    if (fr && side !== op.side) { r.pk = fr.pk_min; r.wrongSide = true; r.holdOK = null; }
    else if (fr) { r.pk = fr.pk_min; r.holdOK = read.hold === 'h1' ? fr.pk_min < 10 : read.hold === 'h2' ? fr.pk_min >= 10 && fr.pk_min < 30 : fr.pk_min >= 30; }
    r.distOK = r.best && side === op.side ? read.dist === r.best.t : null;   // Dec 26: bought the other side = not scored
    // dip vs risk
    const dipPct = f.mae / (f.ask * 100);
    r.riskTxt = 'At ' + usd(risk) + ' risk: ' + n + ' contract' + (n > 1 ? 's' : '') + '. Before its peak each one dipped <b>' + usd(f.mae) + '</b> (' + usd(f.mae * n) + ' total, ' + pct(f.mae * n / risk) + ' of your risk). '
      + (dipPct >= 0.35 ? 'That is past a \u221235% stop: a stop there would have shaken you out before the peak.' : 'That stayed inside a \u221235% stop, so ' + n + ' contract' + (n > 1 ? 's' : '') + ' would have survived the dip.');
    return r;
  }
  function tierTable(op) {
    let h = '<table class="rt"><tr><th>Distance</th><th>Buy</th><th>At ride end</th><th>Peak</th><th>Dip/ct</th></tr>';
    for (const t of TIER_IDS) {
      const f = op.ride[t]; if (!f) { h += '<tr><td>' + TIER_NAME[t] + '</td><td colspan="4">no quote</td></tr>'; continue; }
      const ret = f.rx / f.ask - 1, mine = read.plan !== 'sit' && read.dist === t && (read.plan === 'C' ? 1 : -1) === op.side;
      h += '<tr' + (mine ? ' class="mine"' : '') + '><td>' + TIER_NAME[t] + '<div class="sub">' + contractName(f, op.side) + '</div></td><td>' + p2(f.ask) + '</td><td class="' + cls(ret) + '">' + p2(f.rx) + '<div class="sub">' + usd(ret * 100, true) + '/$100</div></td><td>' + p2(f.pk) + '<div class="sub">' + f.pk_min + ' min</div></td><td>' + usd(f.mae) + '</td></tr>';
    }
    return h + '</table>';
  }
  function bar(b) {
    const seg = (v, c, t) => (v > 0 ? '<div class="seg-b ' + c + '" style="width:' + (v * 100).toFixed(1) + '%">' + (v >= 0.12 ? t + ' ' + pct(v) : '') + '</div>' : '');
    return '<div class="dl-bar">' + seg(b.trend_up, 'tu', 'Trend \u2191') + seg(b.trend_dn, 'td', 'Trend \u2193') + seg(b.chop, 'ch', 'Chop') + '</div>'
      + '<div class="dl-key"><span><i class="tu"></i>trend up ' + pct(b.trend_up) + '</span><span><i class="td"></i>trend down ' + pct(b.trend_dn) + '</span><span><i class="ch"></i>chop ' + pct(b.chop) + '</span></div>';
  }
  function renderReveal() {
    const o = day.out, op = day.opt, c = day.card, B = R.buckets, ev = evaluate();
    const arrow = o.t3 === 'trend up' ? ' \u2191' : o.t3 === 'trend down' ? ' \u2193' : '';
    const actual = o.label === 'chop' ? 'Chop' : o.label === 'dump' ? 'Dump continuing' : 'Trending day, ride it';
    let h = '<div class="rv-head"><div class="label">What happened 6:30\u20139:00</div><div class="rv-type">' + actual + arrow + '</div>'
      + '<div class="rc-mute">Open ' + p2(c.open + off) + ' \u2192 9:00 ' + p2(c.open + o.net + off) + ' (' + usd2(o.net, true) + ') \u00b7 range ' + usd2(o.rng) + ' = ' + p2(o.rng_s) + '\u03c3</div></div>';
    h += '<div class="label">Your calls</div><div class="rv-list">';
    const line = (ok, l, you, act) => '<div class="rv-row">' + mark(ok) + '<div><div class="rv-l">' + l + '</div><div>You: <b>' + you + '</b></div><div class="rc-mute">' + act + '</div></div></div>';
    h += line(ev.typeOK, 'Day type', TYPE_NAME[read.type], 'It was: ' + actual + arrow + '. ' + (o.t3 === 'chop' ? 'The 9:00 close kept less than half of the morning range.' : 'The 9:00 close kept at least half of the morning range.')
      + (read.type === 'unsure' ? ' (Not sure isn\u2019t scored.)' : '') + (read.type === 'dump' && o.t3 === 'trend down' && !o.dump_setup ? ' It trended down without the down-day + gap-down setup.' : ''));
    h += line(ev.rangeOK, 'Range vs expected', read.range === 'bigger' ? 'Bigger' : 'Smaller', 'Range ' + usd2(o.rng) + ' vs expected ' + usd2(c.sig) + ': ' + (o.bigger ? 'bigger' : 'smaller') + '.');
    h += line(ev.planOK, 'Plan', read.plan === 'sit' ? 'Sit out' : (read.plan === 'C' ? 'Calls' : 'Puts') + ' \u00b7 ' + TIER_NAME[read.dist] + ' \u00b7 ' + HOLD_NAME[read.hold] + ' \u00b7 ' + usd(Number(read.risk)), ev.planTxt);
    if (read.plan !== 'sit' && ev.best) {
      if (ev.wrongSide) h += '<div class="rv-row"><div class="rc-mute">You bought the other side, so Distance and Hold aren\u2019t scored. What the ' + (op.side === 1 ? 'calls' : 'puts') + ' did is shown for next time.</div></div>';
      h += line(ev.distOK, 'Distance', TIER_NAME[read.dist], (ev.best.ret > 0 ? 'Best distance this morning: <b>' : 'No distance made money held to the ride\u2019s end. Lost least: <b>') + TIER_NAME[ev.best.t] + '</b> (' + contractName(ev.best.f, op.side) + ' ' + p2(ev.best.f.ask) + ' \u2192 ' + p2(ev.best.f.rx) + ', ' + per100(ev.best.ret) + ').');
      if (ev.pk != null) h += line(ev.holdOK, 'Hold', HOLD_NAME[read.hold], 'On the ride side, ' + TIER_NAME[read.dist] + ' peaked <b>' + ev.pk + ' min</b> after entry.');
    }
    h += '</div>';
    if (ev.riskTxt) h += '<div class="rv-box">' + ev.riskTxt + '</div>';
    h += '<div class="rv-box">Gap filled by 9:30: <b>' + (o.filled ? 'yes' : 'no') + '</b> (the card said ' + pct(B.by_gap[String(c.gc)].fill) + ' for ' + GAP_PL[c.gc] + ').</div>';
    // the first ride, every distance
    if (op && op.ride) {
      h += '<div class="label">First ride: ' + (op.side === 1 ? 'calls' : 'puts') + ' at ' + hm(op.em != null ? op.em : op.entry) + ', over ' + (op.end >= 150 ? 'at 9:00' : 'at ' + hm(op.end)) + '</div>' + tierTable(op)
        + '<p class="note small">Bought at the ask on the first clean ride signal, valued at the bid. Dip/ct = how far one contract fell below its price before the peak.</p>';
    } else if (op && op.note) h += '<p class="note small">' + op.note + '</p>';
    else if (!op) h += '<p class="note small">No clean ride this morning.</p>';
    // days like this
    const b = B.b10[c.b10], b4 = B.b4[c.b4], vr = c.vix_rose;
    h += '<div class="label">Days like this</div><div class="rv-box dl">'
      + '<div class="dl-h">' + GAP_NAME[c.gc] + ' + VIX ' + (vr ? 'rose >0.5' : 'flat/down') + ' ' + nTxt(b.n) + '</div>' + bar(b)
      + '<div class="dl-l">Median morning range <b>' + p2(b.rng) + '\u03c3</b> (' + usd2(b.rng * c.sig) + ' today) \u00b7 gap filled by 9:30 <b>' + pct(b.fill) + '</b></div>'
      + '<div class="dl-l rc-mute">6:30\u20139:30 PT, 2024\u201326, from hourly bars.</div></div>';
    if (o.dump_setup) h += '<div class="rv-box">After a down day + gap down: trend-down mornings <b>' + pct(B.dump.trend_dn) + '</b> ' + nTxt(B.dump.n) + ', chop ' + pct(B.dump.chop) + '. Continuation is the minority.</div>';
    h += '<div class="rv-box dl"><div class="dl-h">First-ride options, VIX ' + (vr ? 'rose' : 'flat/down') + ' + gap ' + (Math.abs(c.gap_s) > 0.5 ? '>0.5\u03c3' : '\u22640.5\u03c3') + ' ' + nTxt(b4.n) + ' mornings, trended ' + pct(b4.trend) + '</div>'
      + '<table class="rt"><tr><th>Distance</th><th>Won</th><th>Avg</th><th>Peak</th><th>Dip/ct</th></tr>'
      + TIER_IDS.map((t) => { const x = b4[t]; return '<tr><td>' + TIER_NAME[t] + '<div class="sub">' + x.days + ' days</div></td><td>' + pct(x.win) + '</td><td class="' + cls(x.mean) + '">' + usd(x.mean * 100, true) + '<div class="sub">per $100</div></td><td>' + x.pk_min + ' min</td><td>' + usd(x.mae) + '</td></tr>'; }).join('')
      + '</table><div class="dl-l rc-mute">Held to the ride\u2019s end. A few big trend mornings carry the averages; most single rides lose.</div></div>';
    // real date
    let dayTxt = '';
    try { const ds = atob(D.r); dayTxt = new Date(ds + 'T12:00:00Z').toLocaleDateString('en-US', { weekday: 'long', month: 'short', day: 'numeric', year: 'numeric', timeZone: 'UTC' }); } catch (e) {}
    h += '<div class="rv-date">' + (dayTxt ? 'This was ' + dayTxt + '.' : '') + ' Prices were shifted ' + (off > 0 ? '+' : '\u2212') + Math.abs(off) + ' for practice.' + (o.story ? ' Story label by 9:00: ' + o.story + '.' : '') + '</div>';
    h += '<label class="recog"><input type="checkbox" id="rtmRecog"> I recognized this day (don\u2019t count it)</label>'
      + '<button id="rtmNext" class="big primary">Next morning</button><button id="rtmToStats" class="big ghost">Read stats</button><button id="rtmToHome" class="big ghost">Home</button>'
      + '<p class="note small">History shows what usually happened \u2014 not a promise, not financial advice.</p>';
    $('rtmReveal').innerHTML = h;
    // log
    lastEntry = { id: dayId, ts: Date.now(), type: read.type, typeOK: ev.typeOK, range: read.range, rangeOK: ev.rangeOK, plan: read.plan, planOK: ev.planOK,
      usd: Math.round(ev.usd * 100) / 100, dist: read.dist || null, distOK: ev.distOK == null ? null : ev.distOK, hold: read.hold || null, holdOK: ev.holdOK == null ? null : ev.holdOK,
      risk: read.risk ? Number(read.risk) : null, actual: day.out.label, recognized: false };
    let log = LS.get('rtm_log', []); if (!Array.isArray(log)) log = []; log.push(lastEntry); LS.set('rtm_log', log);
  }
  $('rtmReveal').addEventListener('click', (e) => {
    const b = e.target.closest('button'); if (!b) return;
    if (b.id === 'rtmNext') start();
    else if (b.id === 'rtmToStats') { statsFrom = 'rtm'; renderStats(); showR('rtmStats'); }
    else if (b.id === 'rtmToHome') goHome();
  });
  $('rtmReveal').addEventListener('change', (e) => {
    if (e.target.id !== 'rtmRecog' || !lastEntry) return;
    lastEntry.recognized = e.target.checked;
    const log = LS.get('rtm_log', []); const x = Array.isArray(log) && log.find((y) => y && y.ts === lastEntry.ts);
    if (x) { x.recognized = lastEntry.recognized; LS.set('rtm_log', log); }
  });

  // ---------- stats ----------
  function renderStats() {
    const log = (LS.get('rtm_log', []) || []).filter((e) => e && typeof e === 'object');
    const C = log.filter((e) => !e.recognized);
    const rate = (xs, k) => { const s = xs.filter((e) => e[k] === true || e[k] === false); const w = s.filter((e) => e[k]).length; return [s.length, w, s.length ? Math.round(100 * w / s.length) + '%' : '\u2013']; };
    let h = '<div class="label">Hit rate by call</div><table><tr><th></th><th>Scored</th><th>Right</th><th>Hit</th></tr>';
    for (const [k, n] of [['typeOK', 'Day type'], ['rangeOK', 'Range'], ['planOK', 'Plan'], ['distOK', 'Distance'], ['holdOK', 'Hold']]) { const r = rate(C, k); h += '<tr><td>' + n + '</td><td>' + r[0] + '</td><td>' + r[1] + '</td><td>' + r[2] + '</td></tr>'; }
    h += '</table><div class="label">Day-type calls</div><table><tr><th>You said</th><th>Times</th><th>Right</th><th>Hit</th></tr>';
    for (const t of ['trend', 'chop', 'dump', 'unsure']) { const xs = C.filter((e) => e.type === t), r = rate(xs, 'typeOK'); h += '<tr><td>' + TYPE_NAME[t] + '</td><td>' + xs.length + '</td><td>' + (t === 'unsure' ? '\u2013' : r[1]) + '</td><td>' + (t === 'unsure' ? '\u2013' : r[2]) + '</td></tr>'; }
    h += '</table><div class="label">Plan $</div><table><tr><th>Plan</th><th>Times</th><th>Total</th><th>Avg</th></tr>';
    let tot = 0;
    for (const [p, n] of [['C', 'Calls'], ['P', 'Puts'], ['sit', 'Sit out']]) {
      const xs = C.filter((e) => e.plan === p), s = xs.reduce((a, e) => a + (Number(e.usd) || 0), 0); tot += s;
      h += '<tr><td>' + n + '</td><td>' + xs.length + '</td><td class="' + cls(s) + '">' + (xs.length ? usd2(s, true) : '\u2013') + '</td><td>' + (xs.length ? usd2(s / xs.length, true) : '\u2013') + '</td></tr>';
    }
    h += '<tr class="tot"><td>All</td><td>' + C.length + '</td><td class="' + cls(tot) + '">' + (C.length ? usd2(tot, true) : '\u2013') + '</td><td></td></tr></table>';
    const sk = log.length - C.length;
    if (sk) h += '<p class="note small">' + sk + ' morning' + (sk > 1 ? 's' : '') + ' marked recognized (not counted).</p>';
    $('rtmStatsBody').innerHTML = h;
  }

  // ---------- wire ----------
  $('hub').addEventListener('click', (e) => { const b = e.target.closest('[data-h]'); if (b) setHub(b.dataset.h); });
  $('rtmGo').addEventListener('click', start);
  $('rtmStatsBtn').addEventListener('click', () => { statsFrom = 'home'; renderStats(); showR('rtmStats'); });
  $('rtmStatsBack').addEventListener('click', () => { if (statsFrom === 'rtm' && stage === 'reveal') showR('rtm'); else goHome(); });
  $('rtmHomeBtn').addEventListener('click', goHome);
  setHub(LS.get('rtm_hub', 'ft') === 'rtm' ? 'rtm' : 'ft');
  if (TEST) window.__rtm = { get R() { return R; }, get day() { return day; }, get id() { return dayId; }, get off() { return off; }, get read() { return read; }, get stage() { return stage; }, get ch() { return ch; }, evaluate };
})();
