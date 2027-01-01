// synthlab/studio/static/drag.js
// A drag with one pointer, from the press to its end. What is easy to forget
// is here, once: a drag is the pointer's that began it (a second finger
// neither moves nor ends it, and starts no other), and it ends in one of two
// ways: let go, or called off. Called off is a `pointercancel` (the browser
// took the touch for a scroll; zoom.js, with pointer -1, when a second
// finger makes it a pinch) or Escape, and then nothing is edited.
//
//   S.drag(selector, (el, e) => null | {
//     move(e, dx, dy),  // from the press, in px; not before `slop` is passed
//     end(e, moved),    // let go: the edit. moved false: it was a click
//     cancel(),         // called off: put back what the drag showed
//     slop: 0,          // px a press may wander and still be a click ...
//     axis: "x",        // ... counted on this axis alone (default: either)
//     late: false,      // capture the pointer at the first move, not the press:
//   }, { first: false })  //  a click then still lands on what is under it
//
// `start` decides whether the press is its own (null: left alone) and calls
// preventDefault / stopPropagation itself. `first`: ask in window capture,
// before the page's other listeners.
// Who uses it: arpgrid.js, livecut.js, locks.js, shaper.js, songline.js,
// voicelab.js, wtdraw.js. Run under node by tests/studio/test_drag.py.
// Budget: <= 45 code lines.

(() => {
  "use strict";
  window.synthlab ??= {};
  let live = null; // {id, el, x, y, moved, held, on}: the drag under way
  // (`start` may have redrawn what was pressed, as the free shaper does: an
  // element out of the page captures nothing, and the window still hears it all)
  const hold = () => { if (!live.held) { live.held = true; if (live.el.isConnected) live.el.setPointerCapture(live.id); } };

  window.synthlab.drag = (selector, start, { first = false } = {}) => {
    (first ? window : document).addEventListener("pointerdown", (e) => {
      const el = !live && e.button === 0 && e.target.closest?.(selector);
      const on = el && start(el, e);
      if (!on) return;
      live = { id: e.pointerId, el, x: e.clientX, y: e.clientY, moved: false, held: false, on };
      if (!on.late) hold();
    }, first);
  };

  window.addEventListener("pointermove", (e) => {
    if (live?.id !== e.pointerId) return;
    const dx = e.clientX - live.x, dy = e.clientY - live.y, { slop = 0, axis } = live.on;
    if (!live.moved && Math.max(Math.abs(dx), axis === "x" ? 0 : Math.abs(dy)) < slop) return;
    live.moved = true;
    hold();
    live.on.move?.(e, dx, dy);
  });
  function over(how, ...args) {
    const { on } = live;
    live = null; // (first: what the end does may start anything)
    on[how]?.(...args);
  }
  window.addEventListener("pointerup", (e) => { if (live?.id === e.pointerId) over("end", e, live.moved); });
  window.addEventListener("pointercancel", (e) => { if (live && (e.pointerId === live.id || e.pointerId === -1)) over("cancel"); });
  window.addEventListener("keydown", (e) => {
    if (!live || e.key !== "Escape") return;
    e.preventDefault();
    e.stopImmediatePropagation(); // it calls the drag off, and closes nothing
    over("cancel");
  }, true);
})();
