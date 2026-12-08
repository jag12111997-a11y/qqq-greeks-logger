/* readable.js — Dec 6: site-wide readability. Pages were drawn at phone size, so on a computer the text was tiny.
   Auto: on wide screens the page scales up (≥1000 px wide → 1.35×, 760–1000 → 1.2×, phones 1×). Your own choice (Aa button:
   A− / A+ / auto) is saved on this device and used on every page. A page inside a frame that is already scaled is left alone, so
   nothing gets scaled twice. Usage: <script src="readable.js"></script> on content pages; data-mode="host" on the dashboard (its header is already sized for
   desktop, so it never scales itself — it shows the Aa control and its tab pages scale). */
(function () {
  var me = document.currentScript, mode = (me && me.getAttribute('data-mode')) || 'auto', KEY = 'site:zoom';
  function saved() { try { var v = localStorage.getItem(KEY); return v && v !== 'auto' ? Math.max(0.8, Math.min(2, Number(v))) : null; } catch (e) { return null; } }
  function ancestorScaled() {
    try { var w = window; while (w !== w.parent) { w = w.parent; var r = Number(w.document.documentElement.getAttribute('data-rz') || 1); if (r !== 1) return true; } } catch (e) {}
    return false;
  }
  function autoZoom() { var W = window.innerWidth || 0; return W >= 1000 ? 1.35 : W >= 760 ? 1.2 : 1; }
  function target() {
    if (ancestorScaled()) return 1;
    var s = saved();
    if (mode === 'host') return s || 1;   // Dec 8: your A−/A+ choice now sizes the dashboard too (auto keeps it at 1; its framed tab pages auto-scale)
    return s || autoZoom();
  }
  function apply() {
    var z = target(), de = document.documentElement;
    de.style.zoom = z === 1 ? '' : String(z);
    de.setAttribute('data-rz', String(z));
    var lab = document.getElementById('rz-lab'); if (lab) lab.textContent = Math.round((saved() || autoZoom()) * 100) + '%';
  }
  apply();
  window.addEventListener('resize', apply);
  window.addEventListener('storage', function (e) { if (e.key === KEY) apply(); });
  // the Aa control: only in the top window, so there's one control for the whole site
  if (window.top !== window) return;
  function step(d) {
    var cur = saved() || autoZoom();
    var n = d === 0 ? 'auto' : String(Math.round(Math.max(0.8, Math.min(2, cur + d)) * 100) / 100);
    try { localStorage.setItem(KEY, n); } catch (e) {}
    apply();   // frames on the same site re-apply on their own through the "storage" event
  }
  window.__rzStep = step;
  function ui() {
    if (document.getElementById('rz-box')) return;
    var b = document.createElement('div'); b.id = 'rz-box';
    b.setAttribute('style', 'position:fixed;left:10px;bottom:10px;z-index:99999;display:flex;gap:4px;align-items:center;font:600 13px ui-monospace,Menlo,monospace;background:rgba(18,10,26,0.88);border:1px solid rgba(185,168,204,0.45);border-radius:10px;padding:4px 6px;color:#f2e9ff');
    var btn = function (t, d, al) { return '<button type="button" aria-label="' + al + '" onclick="__rzStep(' + d + ')" style="min-width:34px;min-height:34px;border-radius:8px;border:1px solid rgba(185,168,204,0.45);background:transparent;color:inherit;font:inherit;cursor:pointer">' + t + '</button>'; };
    b.innerHTML = btn('A−', -0.1, 'Smaller text') + '<span id="rz-lab" style="min-width:44px;text-align:center;font-size:11px;opacity:.85"></span>' + btn('A+', 0.1, 'Bigger text') + btn('auto', 0, 'Automatic size');
    document.body.appendChild(b); apply();
  }
  if (document.body) ui(); else document.addEventListener('DOMContentLoaded', ui);
})();
