// synthlab/studio/static/songside.js
// Where the Song page's browser stands: at the left of the timeline, at its
// right, or popped out as a window over it (song.md, "The browser").
//   data-side-at  on #view: left | right | float (style.css and dense.css
//                 lay it out; whether it shows at all is songinsp.js's
//                 `data-side`, B)
// - Its bar is the handle: a drag takes it out of the page, lets it go
//   anywhere, and near either edge of the page docks it there; a
//   double-click pops it out or docks it again; two buttons do the same.
// - Out, it is moved by the bar and sized by its corner. Its place and size
//   are this browser's (localStorage "synthlab.songSideAt").
// Budget: <= 85 code lines.
(() => {
  "use strict";
  if (window.top !== window) return;
  const KEY = "synthlab.songSideAt", EDGE = 60;
  const view = () => { const v = document.getElementById("view"); return v?.dataset.view === "song" ? v : null; };
  const side = () => view()?.querySelector(".song-side");
  let at = { on: "left", home: "left", x: innerWidth - 340, y: 150, w: 310, h: 560 }, drag = null, seen = null;
  try { at = { ...at, ...JSON.parse(localStorage.getItem(KEY) || "{}") }; } catch { /* as it ships */ }
  const keep = () => { try { localStorage.setItem(KEY, JSON.stringify(at)); } catch { /* this page only */ } };
  const hold = (v, lo, hi) => Math.round(Math.max(lo, Math.min(Math.max(lo, hi), v)));

  function lay() {
    const v = view(), el = side();
    if (!v || !el) return;
    if (v.dataset.sideAt !== at.on) v.dataset.sideAt = at.on;
    const out = at.on === "float";
    if (out) { // whole on the screen, whatever the window has become
      at.w = hold(at.w, 220, innerWidth - 20); at.h = hold(at.h, 220, innerHeight - 20);
      at.x = hold(at.x, 0, innerWidth - at.w); at.y = hold(at.y, 0, innerHeight - at.h);
    }
    for (const [k, n] of [["left", at.x], ["top", at.y], ["width", at.w], ["height", at.h]]) el.style[k] = out ? `${n}px` : "";
    const grip = el.querySelector(":scope > .splitter");
    if (grip) at.on === "right" ? grip.dataset.edge = "left" : delete grip.dataset.edge;
    el.querySelector('[data-side-do="float"]')?.setAttribute("aria-pressed", String(out));
    if (seen !== el) { seen = el; sizes.disconnect(); sizes.observe(el); }
  }
  function put(on) {
    if (on !== "float") at.home = on;
    at.on = on;
    lay(); keep();
    dispatchEvent(new Event("synthlab-geometry")); // the lanes have more room, or less
  }
  const sizes = new ResizeObserver(() => { // its corner pulled
    const el = side();
    if (at.on !== "float" || drag || !el?.offsetWidth) return;
    if (el.offsetWidth !== at.w || el.offsetHeight !== at.h) { at.w = el.offsetWidth; at.h = el.offsetHeight; keep(); }
  });

  document.addEventListener("click", (e) => {
    const b = e.target.closest?.("[data-side-do]");
    if (!b || !view()) return;
    if (b.dataset.sideDo === "flip") put(at.home === "left" ? "right" : "left");
    else put(at.on === "float" ? at.home : "float");
  });
  const bar = (e) => (e.target.closest?.("button, input, select, a") ? null : e.target.closest?.(".song-view .side-head"));
  document.addEventListener("dblclick", (e) => { if (bar(e)) put(at.on === "float" ? at.home : "float"); });
  document.addEventListener("pointerdown", (e) => {
    const head = e.button === 0 && matchMedia("(min-width: 901px)").matches && bar(e);
    if (!head) return;
    const r = side().getBoundingClientRect();
    drag = { head, id: e.pointerId, x0: e.clientX, y0: e.clientY, dx: e.clientX - r.left, dy: e.clientY - r.top, h: r.height, moved: false };
  });
  const near = (x) => { const r = view().getBoundingClientRect(); return x < r.left + EDGE ? "left" : x > r.right - EDGE ? "right" : ""; };
  document.addEventListener("pointermove", (e) => {
    if (!drag || !view()) return;
    if (!drag.moved) {
      if (Math.hypot(e.clientX - drag.x0, e.clientY - drag.y0) < 8) return;
      drag.moved = true;
      drag.head.setPointerCapture(drag.id);
      if (at.on !== "float") { at.h = Math.min(at.h, drag.h); at.on = "float"; drag.dx = Math.min(drag.dx, at.w - 20); dispatchEvent(new Event("synthlab-geometry")); }
    }
    at.x = e.clientX - drag.dx; at.y = e.clientY - drag.dy;
    lay();
    view().dataset.sideDrop = near(e.clientX);
  });
  const drop = (e) => {
    const was = drag; drag = null;
    if (!was?.moved || !view()) return;
    delete view().dataset.sideDrop;
    put((e.type === "pointerup" && near(e.clientX)) || "float");
  };
  document.addEventListener("pointerup", drop);
  document.addEventListener("pointercancel", drop);
  addEventListener("resize", lay);
  document.addEventListener("htmx:after:settle", lay);
  document.addEventListener("DOMContentLoaded", lay);
})();
