/* gamma_live.js — data layer for gamma.html (QQQ 0DTE gamma chart, LIVE + REPLAY). Dec 31 2026.
   Builds window.G3D in the same shape the approved replay prototype read from data.js:
     G3D.days[day] = { candles:[[t,o,h,l,c,v]] (completed 1-min bars only), forming:[t,o,h,l,c,v]|null,
                       frames:[{t,s,f,fv,d:[[k,oiGex,volGex,cvol,pvol]]}], points:[[t,flip,cw,pw,cwUp,pwDn,mag,maxPos,maxNeg]],
                       chain:[{t,s,st,iv,K:[[k,cb,ca,civ,cvol,pb,pa,piv,pvol]]}], oi:{k:[callOI,putOI]}, outlook, src, rev }
     G3D.prior[day] = [[t,o,h,l,c,v]] (story engine seed), G3D.next30_k, G3D.rng30, G3D.trades[day]
   LIVE files (relay first, GitHub Pages copy as backup, same rule as dashboard2.html liveFetch):
     auction_live.json (IEX 1-min candles) · gex_frames.json + gex_intraday.json (joined by time) · gex_live.json (OI per strike)
     · options_latest.json (latest 0DTE chain; buffered per minute in memory + localStorage, keyed by date)
     · data/<day>/am|pm/qqq_greeks_{calls,puts}_<day>_*.csv (the logger's per-minute chain, pushed ~every 6 min: backfill on load)
     · outlook.json · volume_norm.json (rng30) · qqq_candle_history.json (prior sessions, IEX, for the story engine).
   REPLAY: history/<day>.json (SIP candles + frames + points) + the day's chain CSVs + archive/<day>/outlook.json + journal_fills.json.
   Nothing is polled while the page is hidden. Nothing here writes anywhere except this browser's localStorage. */
(function () {
  "use strict";
  var RELAY = "https://gex-relay.jag12111997.workers.dev/";
  var LIVE_RELAY_BASE = RELAY + "v1/", BASE = new URL("./", location.href).href, ROOT = new URL("../", location.href).href;
  var HOL = { "2026-01-01": 1, "2026-01-19": 1, "2026-02-16": 1, "2026-04-03": 1, "2026-05-25": 1, "2026-06-19": 1, "2026-07-03": 1, "2026-09-07": 1, "2026-11-26": 1, "2026-12-25": 1,
    "2027-01-01": 1, "2027-01-18": 1, "2027-02-15": 1, "2027-03-26": 1, "2027-05-31": 1, "2027-06-18": 1, "2027-07-05": 1, "2027-09-06": 1, "2027-11-25": 1, "2027-12-24": 1 };   // market_calendar.py
  var EARLY = { "2026-11-27": 1, "2026-12-24": 1, "2027-11-26": 1 };
  var NEXT30_K = { "iv|open 6:45-7:29": [0.864, 1.437], "iv|7:30-8:59": [0.706, 1.284], "iv|9:00-12:30": [0.512, 0.889],
    "blend|open 6:45-7:29": [1.008, 1.747], "blend|7:30-8:59": [0.946, 1.696], "blend|9:00-12:30": [0.849, 1.464] };   // /tmp/chartneeds/next30_k.json (Dec 30 cone fits)

  var PTF = new Intl.DateTimeFormat("en-US", { timeZone: "America/Los_Angeles", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit", weekday: "short", hourCycle: "h23" });
  function pt(ms) { var p = {}; PTF.formatToParts(new Date(ms == null ? Date.now() : ms)).forEach(function (x) { p[x.type] = x.value; });
    return { day: p.year + "-" + p.month + "-" + p.day, min: (+p.hour % 24) * 60 + (+p.minute), sec: +p.second, wd: p.weekday }; }
  var OFF = {};
  function ptOff(day) {   // seconds to ADD to a PT wall clock to get UTC, for that date (8 h in winter, 7 h in summer)
    if (OFF[day] != null) return OFF[day];
    var a = day.split("-").map(Number), noonUtc = Date.UTC(a[0], a[1] - 1, a[2], 20, 0, 0), p = pt(noonUtc);
    return (OFF[day] = (20 * 60 - p.min) * 60);
  }
  function openEpoch(day) { var a = day.split("-").map(Number); return Date.UTC(a[0], a[1] - 1, a[2]) / 1000 + 390 * 60 + ptOff(day); }
  function isSession(day) { var a = day.split("-").map(Number), wd = new Date(Date.UTC(a[0], a[1] - 1, a[2])).getUTCDay(); return wd > 0 && wd < 6 && !HOL[day]; }

  function stampOf(j) { return j ? String(j.generated_utc || j.updated_utc || "") : ""; }
  function tOf(s) { s = String(s || ""); if (!s) return NaN; return Date.parse(/[zZ]$|[+-]\d\d:?\d\d$/.test(s) ? s : s.replace(" ", "T") + "Z"); }
  function ageOf(j) { var t = tOf(stampOf(j)); return isFinite(t) ? Date.now() - t : null; }
  function within(url, opts, ms) { if (typeof AbortController === "undefined") return fetch(url, opts); var ac = new AbortController(), tm = setTimeout(function () { ac.abort(); }, ms);
    return fetch(url, Object.assign({}, opts || {}, { signal: ac.signal })).finally(function () { clearTimeout(tm); }); }
  function jsonOk(r) { return r && r.ok ? r.json().catch(function () { return null; }) : null; }
  function pagesJ(name, ms) { return within(BASE + name + (name.indexOf("?") < 0 ? "?t=" : "&t=") + Date.now(), { cache: "no-cache" }, ms || 20000).then(jsonOk).catch(function () { return null; }); }
  var SRC = {};   // which copy each live file came from (relay / pages)
  function liveFetch(name) {   // relay first (seconds old), GitHub Pages as backup; the newer copy wins (dashboard2.html liveFetch)
    return within(LIVE_RELAY_BASE + name, { cache: "no-cache" }, 8000).then(jsonOk).catch(function () { return null; })
      .then(function (rj) { if (rj && rj.error) rj = null; var a = ageOf(rj); if (rj && a != null && a < 6 * 60000) { SRC[name] = "relay"; return rj; }
        return pagesJ(name).then(function (pj) { if (pj && pj.error) pj = null; var use = pj && stampOf(pj) > stampOf(rj) ? pj : (rj || pj); SRC[name] = use === pj && pj ? "pages" : use ? "relay" : "none"; return use; }); });
  }
  function getText(url, ms) { return within(url, { cache: "no-cache" }, ms || 30000).then(function (r) { return r.ok ? r.text() : null; }).catch(function () { return null; }); }
  var LS = { get: function (k) { try { var v = localStorage.getItem(k); return v ? JSON.parse(v) : null; } catch (e) { return null; } },
             set: function (k, v) { try { localStorage.setItem(k, JSON.stringify(v)); return true; } catch (e) { return false; } },
             keys: function () { try { var o = []; for (var i = 0; i < localStorage.length; i++) o.push(localStorage.key(i)); return o; } catch (e) { return []; } },
             del: function (k) { try { localStorage.removeItem(k); } catch (e) {} } };
  var idle = function (fn) { return setTimeout(fn, 0); };

  var G3D = window.G3D = { days: {}, prior: {}, next30_k: NEXT30_K, rng30: [], trades: {}, mode: null, today: pt().day, stamps: {}, src: SRC,
    pt: pt, ptOff: ptOff, openEpoch: openEpoch, isSession: isSession, early: EARLY, tOf: tOf, LS: LS, histDays: [], onChange: null, err: [] };
  function changed(day, what) { var R = G3D.days[day]; if (R) R.rev[what] = (R.rev[what] || 0) + 1; if (G3D.onChange) G3D.onChange(day, what); }
  function newDay(day) { return G3D.days[day] || (G3D.days[day] = { day: day, candles: [], forming: null, frames: [], points: [], chain: [], oi: {}, outlook: null, src: {}, rev: { c: 0, f: 0, ch: 0, o: 0 }, c0: openEpoch(day) }); }

  /* ---------------- adapters (live file -> prototype shape) ---------------- */
  function ptDayOfEpoch(t) { return pt(t * 1000).day; }
  function candlesFrom(A, day) {   // completed = the copy was made after the minute ended (a mid-minute copy holds a forming bar)
    var gen = tOf(A.generated_utc) / 1000, c0 = openEpoch(day), out = [], forming = null;
    if (!isFinite(gen)) gen = Date.now() / 1000;
    (A.candles || []).forEach(function (c) { var t = +c.time; if (!(t >= c0 && t < c0 + 390 * 60)) return;
      var row = [t, +c.open, +c.high, +c.low, +c.close, Math.round(+c.volume || 0)]; if (!isFinite(row[4])) return;
      if (t + 60 <= gen) out.push(row); else if (!forming || t > forming[0]) forming = row; });
    out.sort(function (a, b) { return a[0] - b[0]; });
    var ded = []; out.forEach(function (r) { if (ded.length && ded[ded.length - 1][0] === r[0]) ded[ded.length - 1] = r; else ded.push(r); });
    return { c: ded, forming: forming, gen: gen };
  }
  function framesFrom(GF, GI, day, have) {
    var c0 = openEpoch(day), lo = c0 - 3600, hi = c0 + 400 * 60, P = (GI && GI.points || []).slice().sort(function (a, b) { return a.time - b.time; });
    var F = (GF && GF.frames || []).filter(function (f) { return f && f.t >= lo && f.t < hi && Array.isArray(f.d); }).sort(function (a, b) { return a.t - b.t; });
    var j = 0, pts = [], frames = [], old = {};
    (have || []).forEach(function (f) { old[f.t] = f; });
    F.forEach(function (f) {   // join by TIME: nearest intraday point within 30 s (the two files are written by the same logger pass)
      while (j + 1 < P.length && Math.abs(P[j + 1].time - f.t) <= Math.abs(P[j].time - f.t)) j++;
      var p = P[j] && Math.abs(P[j].time - f.t) <= 30 ? P[j] : null;
      var o = old[f.t];   // frames already held are reused (only new minutes are converted)
      frames.push(o && o.d.length === f.d.length ? o : { t: f.t, s: f.s, f: f.f, fv: f.fv, d: f.d.map(function (r) { return [+r[0], +r[1] || 0, +r[2] || 0, +r[3] || 0, +r[4] || 0]; }) });
      if (p) pts.push([f.t, p.gamma_flip, p.call_wall, p.put_wall, p.call_wall_up, p.put_wall_dn, p.oi_magnet, p.max_pos_gamma, p.max_neg_gamma]);
    });
    return { frames: frames, points: pts };
  }
  function oiFrom(GL) { var o = {}; (GL && GL.strikes || []).forEach(function (s) { o[String(+s.strike)] = [+s.call_oi || 0, +s.put_oi || 0]; }); return o; }
  function snapStats(S, K) {   // ATM straddle mid + ATM IV: nearest 2 strikes to spot (same rule as the prototype's build_data.py)
    var ks = Object.keys(K).map(Number).sort(function (a, b) { return Math.abs(a - S) - Math.abs(b - S); }).slice(0, 2), st = null, iv = null;
    ks.forEach(function (k) { var v = K[k], cb = v[0], ca = v[1], ci = v[2], pb = v[4], pa = v[5], pi = v[6];
      var cm = ca && cb && ca >= cb ? (ca + cb) / 2 : null, pm = pa && pb && pa >= pb ? (pa + pb) / 2 : null;
      if (st == null && cm && pm) st = cm + pm;
      if (iv == null && (ci || pi)) { var a = [ci, pi].filter(Boolean); iv = a.reduce(function (x, y) { return x + y; }, 0) / a.length; } });
    return { st: st, iv: iv };
  }
  function snapOut(t, S, K) { var s = snapStats(S, K); return { t: t, s: S, st: s.st, iv: s.iv, K: Object.keys(K).map(Number).sort(function (a, b) { return a - b; }).map(function (k) { return [k].concat(K[k]); }) }; }
  function chainSnapFrom(OL, day) {   // options_latest.json: IV is in % -> /100; feed "indicative"; no OI
    if (!OL || !Array.isArray(OL.contracts)) return null;
    var t = tOf(OL.generated_utc) / 1000, K = {}, S = null, n = 0;
    OL.contracts.forEach(function (c) { if (c.expiration !== day) return; var k = +c.strike; if (!isFinite(k)) return;
      var v = K[k] || (K[k] = [null, null, null, null, null, null, null, null]), ix = c.kind === "put" ? 4 : 0, iv = c.iv != null ? +c.iv / 100 : null;
      if (iv != null && !(iv > 0.01 && iv < 5)) iv = null;
      v[ix] = +c.bid || 0; v[ix + 1] = +c.ask || 0; v[ix + 2] = iv; v[ix + 3] = Math.round(+c.volume || 0); if (c.spot) S = +c.spot; n++;
      if (!isFinite(t) && c.stamp) t = tOf(c.stamp) / 1000; });
    if (!n || !(S > 0) || !isFinite(t)) return null;
    return snapOut(Math.round(t), S, K);
  }
  function parseChainCsv(texts, day, done) {   // logger CSVs -> minute snapshots (+ OI), parsed in slices so no task runs long
    var snaps = {}, oi = {}, jobs = [];
    texts.forEach(function (x) { if (x && x.txt) jobs.push(x); });
    var ji = 0, lines = null, li = 1, ix = 0, col = null;
    function step() {
      var t0 = performance.now();
      while (ji < jobs.length) {
        if (!lines) { lines = jobs[ji].txt.split("\n"); ix = jobs[ji].put ? 1 : 0; var h = lines[0].trim().split(","); col = {}; h.forEach(function (n, i) { col[n] = i; }); li = 1; }
        for (; li < lines.length; li++) {
          if ((li & 255) === 0 && performance.now() - t0 > 12) { idle(step); return; }
          var r = lines[li]; if (!r) continue; var a = r.split(","); if (a[col.expiration] !== day) continue;
          var t = Math.round(Date.parse(a[col.run_time].replace(" ", "T") + "Z") / 1000), k = +a[col.strike], b = +a[col.bid] || 0, ak = +a[col.ask] || 0, iv = a[col.iv] ? +a[col.iv] : null, s = +a[col.spot];
          if (!isFinite(t) || !isFinite(k)) continue; if (iv != null && !(iv > 0.01 && iv < 5)) iv = null;
          // Jan 2: calls and puts are matched by MINUTE (the logger often stamps them a second apart, e.g. 14:30:02 / 14:30:03;
          // keyed by the exact second they became two half snapshots and mergeChain kept only one). First run of the minute per side.
          var mk = Math.floor(t / 60), sn = snaps[mk] || (snaps[mk] = { t: t, s: s, K: {}, rt: [null, null] });
          if (sn.rt[ix] == null) sn.rt[ix] = t; else if (sn.rt[ix] !== t) continue;
          if (t > sn.t) sn.t = t;   // snapshot time = the later of the call/put stamps (never earlier than its data)
          var v = sn.K[k] || (sn.K[k] = [null, null, null, null, null, null, null, null]);
          v[ix * 4] = b; v[ix * 4 + 1] = ak; v[ix * 4 + 2] = iv; v[ix * 4 + 3] = Math.round(+a[col.volume] || 0);
          (oi[String(k)] || (oi[String(k)] = [0, 0]))[ix] = Math.round(+a[col.open_interest] || 0);
        }
        lines = null; ji++;
      }
      var out = Object.keys(snaps).map(Number).sort(function (a, b) { return a - b; }).map(function (mk) { return snapOut(snaps[mk].t, snaps[mk].s, snaps[mk].K); });
      done(out, oi);
    }
    idle(step);
  }
  function fetchChainCsv(day, sess, done) {
    var P = [];
    sess.forEach(function (s) { ["calls", "puts"].forEach(function (side) {
      P.push(getText(ROOT + "data/" + day + "/" + s + "/qqq_greeks_" + side + "_" + day + "_" + s + ".csv?t=" + Math.floor(Date.now() / 60000), 30000).then(function (txt) { return { txt: txt && txt.indexOf("run_time") === 0 ? txt : null, put: side === "puts" }; })); }); });
    Promise.all(P).then(function (r) { if (!r.some(function (x) { return x.txt; })) { done(null, null); return; } parseChainCsv(r, day, done); });
  }
  function mergeChain(R, snaps) {   // merge by time; keep one snapshot per 20 s
    if (!snaps || !snaps.length) return false;
    var all = R.chain.concat(snaps).sort(function (a, b) { return a.t - b.t; }), out = [];
    all.forEach(function (s) { if (out.length && s.t - out[out.length - 1].t < 20) out[out.length - 1] = s.K.length >= out[out.length - 1].K.length ? s : out[out.length - 1]; else out.push(s); });
    var ch = out.length !== R.chain.length || (out.length && out[out.length - 1].t !== (R.chain[R.chain.length - 1] || {}).t);
    R.chain = out; return ch;
  }
  function outlookFrom(d, day) {
    if (!d || d.date !== day || !Array.isArray(d.levels)) return null;
    var lv = [];
    d.levels.forEach(function (L) { lv.push({ kind: L.kind, price: L.price, short: L.short }); (L.also || []).forEach(function (a) { lv.push({ kind: a.kind, price: a.price, short: a.short }); }); });
    return { built: d.built_at && d.built_at.pt, after: !!d.built_after_open, levels: lv, range: d.range || {}, prior: d.prior_session || null, overnight: d.overnight || null, overnightWhy: d.overnight_reason || "" };
  }
  function priorFrom(H, before, n) {   // qqq_candle_history.json minute (IEX) -> {day:[[t,o,h,l,c,v]]}, the n sessions before `before`
    var by = {}, cache = {};
    (H && H.minute || []).forEach(function (c) { var dk = Math.floor(c.time / 86400), d = cache[dk] || (cache[dk] = ptDayOfEpoch(dk * 86400 + 72000)); by[d] = by[d] || []; by[d].push([c.time, +c.open, +c.high, +c.low, +c.close, Math.round(+c.volume || 0)]); });
    var days = Object.keys(by).filter(function (d) { return d < before; }).sort().slice(-n), out = {};
    days.forEach(function (d) { out[d] = by[d].sort(function (a, b) { return a[0] - b[0]; }); });
    return { prior: out, all: by };
  }
  function fillsFrom(J, day) {   // journal_fills.json round trips -> prototype trade rows [clock, BUY|SELL, C|P, strike, qty, price]
    var f = J && J[day] && J[day].fills; if (!Array.isArray(f)) return [];
    var ev = [], ck = function (s) { var m = Math.floor(s / 60); return Math.floor(m / 60) + ":" + String(m % 60).padStart(2, "0"); };
    f.forEach(function (x) { if (x.t0 == null || x.buy == null) return; ev.push([x.t0, 0, [ck(x.t0), "BUY", x.side, +x.strike, +x.ct, +x.buy]]);
      var t1 = x.t1 != null ? x.t1 : (x.expired ? 46800 : null), px = x.sell != null ? +x.sell : (x.expired ? 0 : null); if (t1 != null && px != null) ev.push([t1, 1, [ck(t1), "SELL", x.side, +x.strike, +x.ct, px]]); });
    ev.sort(function (a, b) { return a[0] - b[0] || a[1] - b[1]; });
    return ev.map(function (e) { return e[2]; });
  }

  /* ---------------- chain buffer (live) ---------------- */
  function bufKey(day) { return "g3:chain:" + day; }
  function saveBuf(day) { var R = G3D.days[day]; if (!R) return; var keep = R.chain.slice(-420);
    if (!LS.set(bufKey(day), keep)) { LS.del(bufKey(day)); LS.set(bufKey(day), keep.slice(-120)); } }
  function loadBuf(day) { var b = LS.get(bufKey(day)); LS.keys().forEach(function (k) { if (k && k.indexOf("g3:chain:") === 0 && k !== bufKey(day)) LS.del(k); });
    return Array.isArray(b) ? b.filter(function (s) { return s && s.t && Array.isArray(s.K); }) : []; }

  /* ---------------- LIVE ---------------- */
  var LIVE = { day: null, timers: [], last: {}, csvAt: 0, busy: {} };
  function stamp(name, j, extra) { G3D.stamps[name] = { gen: tOf(stampOf(j)), src: SRC[name] || "", at: Date.now(), extra: extra || null }; }
  function pullCandles() {
    if (LIVE.busy.c) return Promise.resolve(); LIVE.busy.c = 1; LIVE.last.c = Date.now();
    return liveFetch("auction_live.json").then(function (A) {
      var R = newDay(LIVE.day);
      if (!A || !Array.isArray(A.candles)) { stamp("candles", null); R.src.candles = "auction_live.json missing"; return; }
      var x = candlesFrom(A, LIVE.day), old = R.candles;
      if (R.genC && x.gen < R.genC - 1) { changed(LIVE.day, "stamp"); return; }   // an older copy (slow relay -> Pages) never replaces a newer one
      R.genC = x.gen; var L = x.c[x.c.length - 1], OLDL = old[old.length - 1];
      stamp("candles", A, { day: A.session_date, n: x.c.length });
      R.src.candles = "auction_live.json (IEX, " + (SRC["auction_live.json"] || "?") + ")";
      var sig = x.c.length + "|" + (L ? L.join(",") : ""), osig = old.length + "|" + (OLDL ? OLDL.join(",") : "");
      var fsig = x.forming ? x.forming.join(",") : "", ofsig = R.forming ? R.forming.join(",") : "";
      R.candles = x.c; R.forming = x.forming;
      if (sig !== osig) changed(LIVE.day, "c"); else if (fsig !== ofsig) changed(LIVE.day, "forming"); else changed(LIVE.day, "stamp");
    }).finally(function () { LIVE.busy.c = 0; });
  }
  function pullFrames() {
    if (LIVE.busy.f) return Promise.resolve(); LIVE.busy.f = 1; LIVE.last.f = Date.now();
    return Promise.all([liveFetch("gex_frames.json"), liveFetch("gex_intraday.json")]).then(function (r) {
      var R = newDay(LIVE.day); stamp("frames", r[0]); stamp("intraday", r[1]);
      if (!r[0] || !Array.isArray(r[0].frames)) { R.src.frames = "gex_frames.json missing"; changed(LIVE.day, "stamp"); return; }
      var x = framesFrom(r[0], r[1], LIVE.day, R.frames), a = x.frames[x.frames.length - 1], b = R.frames[R.frames.length - 1];
      if (a && b && a.t < b.t) { changed(LIVE.day, "stamp"); return; }   // older copy: keep what we have
      R.src.frames = "gex_frames.json + gex_intraday.json (" + (SRC["gex_frames.json"] || "?") + ", " + x.frames.length + " frames)";
      if (x.frames.length !== R.frames.length || (a && b && a.t !== b.t) || x.points.length !== R.points.length) { R.frames = x.frames; R.points = x.points; changed(LIVE.day, "f"); }
      else changed(LIVE.day, "stamp");
    }).finally(function () { LIVE.busy.f = 0; });
  }
  function pullChain() {
    if (LIVE.busy.ch) return Promise.resolve(); LIVE.busy.ch = 1; LIVE.last.ch = Date.now();
    return Promise.all([liveFetch("options_latest.json"), LIVE.last.oi && Date.now() - LIVE.last.oi < 55000 ? null : liveFetch("gex_live.json")]).then(function (r) {
      var R = newDay(LIVE.day), sn = chainSnapFrom(r[0], LIVE.day); stamp("chain", r[0], { day: r[0] && r[0].contracts && r[0].contracts[0] ? r[0].contracts[0].expiration : null });
      if (r[1]) { LIVE.last.oi = Date.now(); stamp("gexlive", r[1]); var o = oiFrom(r[1]); if (Object.keys(o).length) { var ch = JSON.stringify(o) !== JSON.stringify(R.oi); R.oi = o; if (ch) changed(LIVE.day, "ch"); } }
      R.src.chain = "options_latest.json (" + (SRC["options_latest.json"] || "?") + ", indicative) · buffered " + R.chain.length + " snapshots";
      if (sn && mergeChain(R, [sn])) { saveBuf(LIVE.day); changed(LIVE.day, "ch"); } else changed(LIVE.day, "stamp");
    }).finally(function () { LIVE.busy.ch = 0; });
  }
  function backfillCsv(force) {   // the logger's own minute chain (pushed ~every 6 min) fills the buffer's gaps: 30-min-ago H-GEX, LOCK history
    var now = Date.now(); if (!force && now - LIVE.csvAt < 9 * 60000) return; LIVE.csvAt = now;
    var day = LIVE.day;
    fetchChainCsv(day, pt().min >= 715 ? ["am", "pm"] : ["am"], function (snaps, oi) { var R = newDay(day); if (!snaps) { R.src.csv = "chain CSV not on Pages yet"; return; }
      R.src.csv = "data/" + day + " chain CSV (" + snaps.length + " min)";
      if (!Object.keys(R.oi).length && oi) R.oi = oi;
      if (mergeChain(R, snaps)) { saveBuf(day); changed(day, "ch"); } });
  }
  function pullSlow() {
    LIVE.last.s = Date.now();
    return Promise.all([pagesJ("outlook.json"), pagesJ("volume_norm.json")]).then(function (r) {
      var R = newDay(LIVE.day), o = outlookFrom(r[0], LIVE.day);
      if (r[1] && Array.isArray(r[1].rng30)) G3D.rng30 = r[1].rng30;
      var key = JSON.stringify(o); if (key !== JSON.stringify(R.outlook)) { R.outlook = o; R.outlookNote = o ? "" : (r[0] ? "outlook.json is for " + r[0].date : "outlook.json missing"); changed(LIVE.day, "o"); }
    });
  }
  function pullPrior(day) {
    return pagesJ("qqq_candle_history.json", 45000).then(function (H) { var x = priorFrom(H, day, 26); G3D.prior = x.prior; G3D.histAll = x.all; G3D.priorSrc = "qqq_candle_history.json (IEX, " + Object.keys(x.prior).length + " prior sessions)"; changed(day, "c"); });
  }
  function sessionNow() { var p = pt(); return isSession(p.day) && p.min >= 375 && p.min < 790; }
  function startLive() {
    var day = G3D.today; LIVE.day = day; G3D.mode = "live"; var R = newDay(day);
    R.chain = loadBuf(day); R.live = true;
    var first = Promise.all([pullCandles(), pullFrames(), pullChain().then(function () { if (pt().min >= 396) backfillCsv(true); }), pullSlow(), pullPrior(day)]);
    var every = function (ms, fn) { LIVE.timers.push(setInterval(function () { if (!document.hidden) fn(); }, ms)); };
    every(15000, function () { if (sessionNow() || Date.now() - (LIVE.last.c || 0) > 120000) pullCandles(); });
    every(20000, function () { if (sessionNow() || Date.now() - (LIVE.last.f || 0) > 300000) pullFrames(); });
    every(20000, function () { if (sessionNow() || Date.now() - (LIVE.last.ch || 0) > 300000) pullChain(); });
    every(600000, pullSlow);
    every(60000, function () { var R = G3D.days[day], c = R && R.chain, last = c && c.length ? c[c.length - 1].t : 0;
      if (sessionNow() && pt().min >= 396 && Date.now() / 1000 - last > 300) backfillCsv(false); });   // gap (tab was hidden) -> backfill
    document.addEventListener("visibilitychange", function () { if (document.hidden || G3D.mode !== "live") return; var n = Date.now();
      if (n - (LIVE.last.c || 0) > 15000) pullCandles(); if (n - (LIVE.last.f || 0) > 30000) pullFrames(); if (n - (LIVE.last.ch || 0) > 30000) pullChain();
      if (n - (LIVE.last.s || 0) > 600000) pullSlow(); backfillCsv(false); });
    return first;
  }

  /* ---------------- REPLAY ---------------- */
  function loadReplay(day) {
    G3D.mode = "replay";
    var R = G3D.days[day];
    if (R && R.replayLoaded) return Promise.resolve(R);
    R = newDay(day);
    var pHist = pagesJ("history/" + day + ".json", 60000), pOut = pagesJ("archive/" + day + "/outlook.json"), pFills = pagesJ("journal_fills.json"),
        pPrior = G3D.histAll ? Promise.resolve(null) : pagesJ("qqq_candle_history.json", 45000), pVn = G3D.rng30.length ? Promise.resolve(null) : pagesJ("volume_norm.json");
    var pChain = new Promise(function (res) { fetchChainCsv(day, ["am", "pm"], function (s, oi) { res({ s: s, oi: oi }); }); });
    var pSH = G3D.storyHist ? Promise.resolve(G3D.storyHist) : pagesJ("story_history.json", 45000);
    return Promise.all([pHist, pOut, pFills, pPrior, pVn, pChain, pSH]).then(function (r) {
      if (r[6] && r[6].days) G3D.storyHist = r[6];
      var H = r[0];
      if (r[3]) { G3D.histAll = priorFrom(r[3], "9999", 0).all; }
      if (r[4] && Array.isArray(r[4].rng30)) G3D.rng30 = r[4].rng30;
      if (!H || !Array.isArray(H.candles)) { R.src.candles = "history/" + day + ".json missing"; R.replayLoaded = true; return R; }
      R.candles = H.candles.map(function (c) { return [c.time, c.open, c.high, c.low, c.close, Math.round(c.volume || 0)]; }).sort(function (a, b) { return a[0] - b[0]; });
      var gi = { points: (H.points || []).map(function (p) { return p; }) }, x = framesFrom({ frames: H.frames || [] }, gi, day);
      R.frames = x.frames; R.points = x.points;
      R.src.candles = "history/" + day + ".json (" + ((H.sources && H.sources.candles) || "?").toUpperCase() + ")";
      R.src.frames = "history/" + day + ".json (" + R.frames.length + " frames)";
      R.outlook = outlookFrom(r[1], day); R.outlookNote = R.outlook ? "" : "no archived outlook for this day";
      if (r[5] && r[5].s) { R.chain = r[5].s; R.oi = r[5].oi || {}; R.src.chain = "data/" + day + " chain CSV (" + R.chain.length + " snapshots)"; }
      else R.src.chain = "no chain CSV for this day → band is realized-only";
      G3D.trades[day] = fillsFrom(r[2], day);
      // story engine seed: the IEX minute history (the live page's feed); the replay day itself also from IEX when it is there
      var all = G3D.histAll || {}, pd = Object.keys(all).filter(function (d) { return d < day; }).sort().slice(-26), pr = {};
      pd.forEach(function (d) { pr[d] = all[d].slice().sort(function (a, b) { return a[0] - b[0]; }); });
      // story line + phases for a past day: story_history.json (the site's own full-volume story, same as the prototype); exit marks
      // from the engine on the day's SIP bars (exits use VWAP / sigma / ROC only, no volume ratio, so IEX priors are fine)
      R.prior = pr; R.storyDay = null;
      var sh = G3D.storyHist && G3D.storyHist.days ? G3D.storyHist.days[day] : null;
      R.storyHist = sh && Array.isArray(sh.phases) && sh.phases.length ? sh : null;
      R.storySrc = R.storyHist ? "story_history.json (" + (sh.feed || "?").toUpperCase() + ")" : (pd.length ? "engine on SIP bars, IEX priors (volume ratio approximate)" : "engine on SIP bars, no prior sessions");
      R.replayLoaded = true; R.rev.c++; R.rev.f++; R.rev.ch++; R.rev.o++;
      return R;
    });
  }
  function loadIndex() { return pagesJ("history/index.json").then(function (j) { G3D.histDays = j && Array.isArray(j.days) ? j.days.slice() : []; return G3D.histDays; }); }

  G3D.startLive = startLive; G3D.loadReplay = loadReplay; G3D.loadIndex = loadIndex; G3D.liveDay = function () { return LIVE.day; };
  G3D.sessionNow = sessionNow; G3D.refreshLive = function () { if (LIVE.day) { pullCandles(); pullFrames(); pullChain(); } };
})();
