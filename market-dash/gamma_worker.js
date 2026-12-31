/* gamma_worker.js — runs story_engine.js prepare() off the main thread for gamma.html (it takes ~50 ms on a desktop with 26 prior
   sessions, 4x that on a slow CPU). Prior sessions are sent once; then only the day's completed bars. Same unchanged engine file. */
importScripts("story_engine.js");
var PRIOR = { key: null, cand: [] };
onmessage = function (e) {
  var m = e.data || {};
  if (m.prior) { PRIOR = { key: m.priorKey, cand: m.prior }; return; }
  if (m.run) {
    var cand = (m.priorKey === PRIOR.key ? PRIOR.cand : []).concat(m.day || []), out = [];
    try { var P = cand.length ? self.StoryEngine.prepare(cand) : { bars: {} }; out = P.bars[m.dayKey] || []; } catch (err) { out = []; }
    postMessage({ id: m.id, key: m.key, s2: out });
  }
};
