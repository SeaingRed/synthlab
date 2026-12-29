// synthlab/studio/static/evolvepad.js
// The Evolve pad (evolve_pad.html; routes/patch.py `evolve`): the puck's
// place between the sound at the centre and the four in the corners. While
// it is dragged the held notes follow: every number the five differ in
// (`data-ends`: field -> [log?, centre's, corners']) goes to the live voice
// as a panel slider's would. Shapes and filter types cannot glide: they are
// the nearest sound's, and the server is asked as that changes, then once
// more when the puck is let go. `weights` is params.pad_weights and `mix`
// params.blend, line for line (tests/studio/test_evolve_pad.py).
// Budget: <= 53 code lines.

(() => {
  "use strict";
  const S = (globalThis.synthlab ??= {});
  function weights(x, y) {
    const r = Math.max(Math.abs(x), Math.abs(y));
    if (r <= 0) return [1, 0, 0, 0, 0];
    const u = (x / r + 1) / 2, v = (y / r + 1) / 2;
    return [1 - r, r * (1 - u) * v, r * u * v, r * (1 - u) * (1 - v), r * u * (1 - v)];
  }
  const mix = ([log, ...vals], w) => {
    const sum = vals.reduce((s, v, i) => s + w[i] * (log ? Math.log(v) : v), 0);
    return log ? Math.exp(sum) : sum;
  };
  S.evolvePad = { weights, mix };
  if (typeof document === "undefined") return;
  const pad = () => document.getElementById("ev-pad"), clamp = (v) => Math.min(1, Math.max(-1, v));
  let drag = null; // { ends, top, sent }
  const post = (x, y, more) => S.post("/fragment/evolve/move", { x: x.toFixed(4), y: y.toFixed(4), ...more });
  const more = () => (drag.sent ? { more: 1 } : ((drag.sent = true), {})); // one drag, one undo step
  function put(el, x, y) {
    el.dataset.x = x; el.dataset.y = y;
    el.style.setProperty("--x", x); el.style.setProperty("--y", y);
    const w = weights(x, y), ends = drag?.ends ?? JSON.parse(el.dataset.ends || "{}");
    for (const k in ends) S.piano?.mod(k, mix(ends[k], w));
    return w.indexOf(Math.max(...w));
  }
  function move(e) {
    const el = pad(), b = el.getBoundingClientRect();
    const x = clamp(((e.clientX - b.left) / b.width) * 2 - 1), y = clamp(1 - ((e.clientY - b.top) / b.height) * 2);
    const top = put(el, x, y);
    if (top !== drag.top) { drag.top = top; post(x, y, more()); }
  }
  document.addEventListener("pointerdown", (e) => {
    const el = e.target.closest?.("#ev-pad");
    if (!el || e.button) return;
    el.setPointerCapture(e.pointerId);
    drag = { ends: JSON.parse(el.dataset.ends || "{}"), top: -1 };
    move(e);
  });
  document.addEventListener("pointermove", (e) => { if (drag && pad()) move(e); });
  const end = () => { const el = pad(); if (drag && el) post(+el.dataset.x, +el.dataset.y, more()); drag = null; };
  for (const t of ["pointerup", "pointercancel"]) document.addEventListener(t, end);
  const to = (x, y) => { put(pad(), x, y); post(x, y); };
  document.addEventListener("click", (e) => { if (e.target.closest?.("[data-ev-home]") && pad()) to(0, 0); });
  const STEP = { ArrowLeft: [-0.1, 0], ArrowRight: [0.1, 0], ArrowUp: [0, 0.1], ArrowDown: [0, -0.1] };
  document.addEventListener("keydown", (e) => {
    if (e.target.id !== "ev-pad" || !(e.key in STEP || e.key === "0")) return;
    e.preventDefault(); e.stopPropagation();
    const d = STEP[e.key], p = e.target.dataset;
    if (d) to(clamp(+p.x + d[0]), clamp(+p.y + d[1])); else to(0, 0);
  }, true);
})();
