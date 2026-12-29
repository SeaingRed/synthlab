// synthlab/studio/static/loopshape.js
// How a looper slot plays its loop, live (looper.js; docs synths.md, "Playing
// a loop live"): {a, b, dir, speed} — the part of it between a and b (0..1),
// forwards, backwards or there and back, at half, normal or twice the speed
// (tape: the pitch goes with it). Nothing recorded is changed.
// - cycle: the samples that go round. Pure arrays; studio/loopshape.py is the
//   same line for line, for the song (tests/studio/test_loop_shape.py). Twice
//   the speed is filtered before it is thinned, half is filled in by the same
//   half-band taps, and an area's end fades into what comes before its start,
//   so a cut in the middle of a note does not click.
// - tape: a loop coming up to speed, landing where one started at full speed
//   would be, or running down to a standstill (tapeAt: how far it has got).
// - head: where in the loop a cycle's moment is, for the playhead.
// - The area's gesture, on every `[data-loop-area]` (a row's wave, the Change
//   panel's big one): an end dragged, the area dragged whole, a new one drawn
//   where all of it plays; double-click plays all of it. It lands on
//   sixteenths of a bar, Alt anywhere. The ends in the panel take the arrows.
// Budget: <= 138 code lines.

(() => {
  "use strict";
  const S = (globalThis.synthlab ??= {});
  const PLAIN = Object.freeze({ a: 0, b: 1, dir: "fwd", speed: 1 });
  const MAX_SECONDS = 240, MIN_AREA = 0.02, SEAM = 0.006, PAIRS = 12;
  const same = (x, y) => x.a === y.a && x.b === y.b && x.dir === y.dir && x.speed === y.speed;
  const isPlain = (x) => !x || same(x, PLAIN);
  const unit = (v, or) => (Number.isFinite(+v) ? Math.min(1, Math.max(0, Math.round(+v * 1e6) / 1e6)) : or);
  function clean(x) {
    const a = unit(x?.a, 0), b = unit(x?.b, 1), speed = [0.5, 1, 2].includes(x?.speed) ? x.speed : 1;
    return { ...(b > a ? { a, b } : { a: 0, b: 1 }), dir: ["fwd", "rev", "pong"].includes(x?.dir) ? x.dir : "fwd", speed };
  }

  const TAPS = (() => {
    const c = Array.from({ length: PAIRS }, (_, j) => { const t = Math.PI * (j + 0.5); return (j % 2 ? -1 : 1) / t * Math.cos(t / (2 * PAIRS)) ** 2; });
    const total = 2 * c.reduce((x, y) => x + y, 0);
    return c.map((v) => v / total);
  })();
  function read(x, at, first, count, speed) {
    const n = x.length, out = new Float32Array(count), wrap = (p) => ((p % n) + n) % n;
    if (speed === 1) {
      for (let i = 0; i < count;) { const p = wrap(at + first + i), k = Math.min(count - i, n - p); out.set(x.subarray(p, p + k), i); i += k; }
      return out;
    }
    for (let i = 0; i < count; i++) {
      const k = first + i, p = speed === 2 ? at + 2 * k : at + Math.floor(k / 2);
      const near = p < 2 * PAIRS || p >= n - 2 * PAIRS, get = near ? (q) => x[wrap(q)] : (q) => x[q];
      if (speed === 2) {
        let v = 0.5 * get(p);
        for (let j = 0; j < PAIRS; j++) v += TAPS[j] / 2 * (get(p - 2 * j - 1) + get(p + 2 * j + 1));
        out[i] = v;
      } else if (k % 2) {
        let v = 0;
        for (let j = 0; j < PAIRS; j++) v += TAPS[j] * (get(p - j) + get(p + 1 + j));
        out[i] = v;
      } else out[i] = get(p);
    }
    return out;
  }
  function span(n, sr, s) {
    const a = Math.min(Math.floor(s.a * n + 0.5), n - 1);
    const b = Math.min(n, Math.max(Math.floor(s.b * n + 0.5), a + Math.max(1, Math.floor(MIN_AREA * sr))));
    return { a, b, size: Math.max(1, Math.floor((b - a) / s.speed + 0.5)) };
  }
  // the seconds a cycle lasts
  const seconds = (n, sr, s) => (isPlain(s) ? n : span(n, sr, s).size * (s.dir === "pong" ? 2 : 1)) / sr;
  function cycle(sides, sr, s) {
    const n = sides[0].length;
    if (!n || isPlain(s)) return sides;
    const { a, b, size } = span(n, sr, s), fade = s.dir !== "pong" && b - a < n ? Math.min(Math.floor(SEAM * sr), size >> 2) : 0;
    return sides.map((x) => {
      const y = read(x, a, 0, size, s.speed);
      if (s.dir === "pong") { const out = new Float32Array(size * 2); out.set(y); out.set(y.slice().reverse(), size); return out; }
      const lead = read(x, a, -fade, fade, s.speed);
      for (let i = 0; i < fade; i++) { const g = (i + 1) / (fade + 1), k = size - fade + i; y[k] = y[k] * (1 - g) + lead[i] * g; }
      return s.dir === "rev" ? y.reverse() : y;
    });
  }
  // how far the tape has gone `k` into the `n` it takes (samples or seconds)
  const tapeAt = (k, n, up) => (up ? (k < n ? n / 2 + k * k / (2 * n) : k) : k - k * k / (2 * n));
  function tape(sides, offset, n, count, up) {
    const size = sides[0].length, wrap = (q) => ((q % size) + size) % size;
    const out = sides.map(() => new Float32Array(count));
    for (let k = 0; k < count; k++) {
      const p = tapeAt(k, n, up), i = Math.floor(p), f = p - i, g = Math.min(1, Math.max(0, 4 * (up ? k / n : 1 - k / n)));
      const [ia, ib, ic, id] = [-1, 0, 1, 2].map((j) => wrap(offset + i + j));
      sides.forEach((x, ch) => {
        const a = x[ia], b = x[ib], c = x[ic], d = x[id];
        out[ch][k] = g * (b + f / 2 * (c - a + f * (2 * a - 5 * b + 4 * c - d + f * (3 * (b - c) + d - a))));
      });
    }
    return out;
  }
  // a cycle's moment (0..1) as a place in the whole loop (0..1)
  function head(s, x) {
    const p = s.dir === "rev" ? 1 - x : s.dir === "pong" ? 1 - Math.abs(1 - 2 * x) : x;
    return s.a + (s.b - s.a) * p;
  }
  S.loopShape = { PLAIN, MAX_SECONDS, same, isPlain, clean, seconds, cycle, head, tape, tapeAt };
  if (!globalThis.document) return;

  // ---- the area's gesture ------------------------------------------------------
  let drag = null;
  const EDGE = 8, EVERY = 50; // px to an end; ms between two changes heard
  const slotOf = (well) => S.looper?.slotAt(well.closest("[data-lane]")?.dataset.lane || well.closest(".looper-pad")?.dataset.slot);
  const at = (well, e) => { const r = well.getBoundingClientRect(); return { x: (e.clientX - r.left) / r.width, w: r.width }; };
  const snap = (s, v, free) => { const n = (s.bars || 1) * 16; return Math.min(1, Math.max(0, free ? v : Math.round(v * n) / n)); };
  function send() {
    clearTimeout(drag.timer); drag.timer = 0; drag.sent = performance.now();
    S.looper.shape(drag.s, drag.next);
  }
  document.addEventListener("pointerdown", (e) => {
    const well = e.target.closest?.("[data-loop-area]"), s = well && e.button === 0 && slotOf(well);
    if (!s) return;
    const { x, w } = at(well, e), { a, b } = s.shape, da = Math.abs(x - a) * w, db = Math.abs(x - b) * w;
    const kind = Math.min(da, db) <= EDGE ? (da < db ? "a" : "b") : a > 0 || b < 1 ? (x > a && x < b ? "move" : "draw") : "draw";
    drag = { well, s, kind, x, a, b, id: e.pointerId, from: e.clientX, on: false, timer: 0, sent: 0, next: null };
  });
  window.addEventListener("pointermove", (e) => {
    if (!drag || e.pointerId !== drag.id) return;
    if (!drag.on && Math.abs(e.clientX - drag.from) < 4) return;
    if (!drag.on) { drag.on = true; drag.well.setPointerCapture?.(drag.id); drag.well.dataset.dragging = drag.kind; }
    const { s, kind, a, b } = drag, { x } = at(drag.well, e), step = 1 / ((s.bars || 1) * 16), v = snap(s, x, e.altKey);
    if (kind === "a") drag.next = { a: Math.min(v, b - step), b };
    else if (kind === "b") drag.next = { a, b: Math.max(v, a + step) };
    else if (kind === "move") { const to = Math.min(1 - (b - a), Math.max(0, snap(s, a + x - drag.x, e.altKey))); drag.next = { a: to, b: to + b - a }; }
    else { const o = snap(s, drag.x, e.altKey); drag.next = { a: Math.min(o, v, 1 - step), b: Math.max(o, v, Math.min(o, v) + step) }; }
    drag.timer ||= setTimeout(send, Math.max(0, EVERY - (performance.now() - drag.sent)));
  });
  function done(e) {
    if (!drag || e.pointerId !== drag.id) return;
    if (drag.next) send();
    delete drag.well.dataset.dragging; drag = null;
  }
  window.addEventListener("pointerup", done);
  window.addEventListener("pointercancel", done);
  document.addEventListener("dblclick", (e) => {
    const well = e.target.closest?.("[data-loop-area]"), s = well && slotOf(well);
    if (s) S.looper.shape(s, { a: 0, b: 1 });
  });
  document.addEventListener("keydown", (e) => {
    const edge = e.target.dataset?.edge, way = { ArrowLeft: -1, ArrowDown: -1, ArrowRight: 1, ArrowUp: 1 }[e.key];
    const s = edge && way && slotOf(e.target);
    if (!s) return;
    e.preventDefault(); e.stopPropagation();
    const step = 1 / (s.bars * 16), { a, b } = s.shape, v = snap(s, s.shape[edge] + way * step * (e.shiftKey ? 4 : 1), false);
    S.looper.shape(s, edge === "a" ? { a: Math.min(v, b - step) } : { b: Math.max(v, a + step) });
  });
})();
