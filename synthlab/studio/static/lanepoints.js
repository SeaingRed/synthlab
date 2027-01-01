// synthlab/studio/static/lanepoints.js
// An automation lane's graph in the Song drawer (`.lane-edit`,
// song_drawer.html): every point is a button the server drew. Here:
//   - press the graph: a point there, already in hand; drag it (or every
//     picked one) — on the beat, Alt free; double-click removes it;
//   - Shift+click picks several; arrows nudge (a beat, 1%; Shift: a
//     sixteenth, 10%); Delete removes; Ctrl+A / C / V; Esc drops a drag;
//   - the bar and value fields type the picked point; Hard cut drops to
//     the bottom at it and stays there.
// One gesture is one POST /song/cell/auto (op=points, the whole lane), so
// one Ctrl+Z; nudges held down are one post when they stop. The redraw is
// a morph: what is picked is kept here by lane and marked again.
// Budget: <= 162 code lines.

(() => {
  "use strict";
  window.synthlab ??= {};
  const S = window.synthlab, MAX = 16, CUT = 1 / 128; // a cut's fall, in beats
  const clamp = (v, lo = 0, hi = 1) => Math.min(hi, Math.max(lo, v));
  const picked = new Map(); // lane -> Set of point indexes
  let clip = null, drag = null, nudge = 0, owed = null; // owed: the graph a nudge has yet to send

  const key = (ed) => `${ed.dataset.section}:${ed.dataset.track}:${ed.dataset.target}`;
  const pick = (ed) => picked.get(key(ed)) ?? picked.set(key(ed), new Set()).get(key(ed));
  const buttons = (ed) => [...ed.querySelectorAll(".lane-pt")];
  const read = (ed) => buttons(ed).map((b) => [Number(b.dataset.t), Number(b.dataset.v)]);
  const beats = (ed) => Number(ed.dataset.bars) * Number(ed.dataset.beats);
  const snap = (ed, t, free, per = 1) => clamp(free ? t : Math.round(t * beats(ed) * per) / (beats(ed) * per));

  // draw `pts` ([t, v] pairs in order) and mark what is picked
  function draw(ed, pts) {
    const g = ed.querySelector(".lane-graph"), on = pick(ed);
    let bs = buttons(ed);
    while (bs.length < pts.length) { g.append(Object.assign(document.createElement("button"), { type: "button", className: "lane-pt" })); bs = buttons(ed); }
    bs.slice(pts.length).forEach((b) => b.remove());
    pts.forEach(([t, v], i) => {
      const b = bs[i];
      b.dataset.t = t; b.dataset.v = v;
      b.style.setProperty("--x", `${t * 100}%`); b.style.setProperty("--y", `${(1 - v) * 100}%`);
    });
    ed.querySelector("polyline").setAttribute("points", pts.map(([t, v]) => `${t * 100},${40 - v * 40}`).join(" "));
    mark(ed, on);
  }
  function mark(ed, on = pick(ed)) {
    const pts = read(ed), d = ed.dataset, bar = ed.querySelector("[name=lane-bar]"), val = ed.querySelector("[name=lane-value]");
    for (const i of on) if (i >= pts.length) on.delete(i);
    buttons(ed).forEach((b, i) => { b.classList.toggle("on", on.has(i)); b.setAttribute("aria-pressed", String(on.has(i))); });
    const p = on.size === 1 ? pts[[...on][0]] : null;
    if (!bar) return; // a row on the timeline has the graph alone
    bar.disabled = val.disabled = !p;
    if (document.activeElement !== bar) bar.value = p ? +(p[0] * d.bars + 1).toFixed(3) : "";
    if (document.activeElement !== val) val.value = p ? (+d.lo + p[1] * (d.hi - d.lo)).toFixed(d.digits) : "";
    ed.querySelector('[data-lane-do="cut"]').disabled = !p;
    ed.querySelector('[data-lane-do="delete"]').disabled = !on.size || pts.length - on.size < 2;
  }
  function post(ed, pts) {
    clearTimeout(nudge); nudge = 0; owed = null;
    S.post("/song/cell/auto", { op: "points", section_id: ed.dataset.section, track_id: ed.dataset.track, target: ed.dataset.target,
      points: JSON.stringify(pts) }, { source: ed });
  }
  // sorted by place, the picked ones still picked; drawn, and sent
  function commit(ed, pts, on = pick(ed), send = true) {
    if (pts.length > MAX) return S.toast?.(`A lane holds ${MAX} points.`);
    const rows = pts.map((p, i) => ({ p, on: on.has(i) })).sort((a, b) => a.p[0] - b.p[0]);
    picked.set(key(ed), new Set(rows.flatMap((r, i) => (r.on ? [i] : []))));
    const out = rows.map((r) => r.p);
    draw(ed, out);
    if (send) post(ed, out);
  }
  // the picked points moved together, held inside the graph as one shape
  function shifted(pts, on, dt, dv) {
    const own = [...on].map((i) => pts[i]), ts = own.map((p) => p[0]), vs = own.map((p) => p[1]);
    dt = clamp(dt, -Math.min(...ts), 1 - Math.max(...ts)); dv = clamp(dv, -Math.min(...vs), 1 - Math.max(...vs));
    return pts.map((p, i) => (on.has(i) ? [p[0] + dt, p[1] + dv] : p));
  }

  const DO = {
    all(ed) { picked.set(key(ed), new Set(read(ed).keys())); mark(ed); },
    delete(ed) {
      const on = pick(ed), left = read(ed).filter((_, i) => !on.has(i));
      if (!on.size) return;
      if (left.length < 2) return S.toast?.("A lane keeps at least two points: ✕ removes the lane.");
      commit(ed, left, new Set());
    },
    cut(ed) {
      const [i] = pick(ed), pts = read(ed), [t, v] = pts[i];
      commit(ed, [...pts.slice(0, i), [clamp(t - CUT / beats(ed)), v], [t, 0], [1, 0]], new Set([i + 1]));
    },
    copy(ed) {
      const on = pick(ed), own = read(ed).filter((_, i) => !on.size || on.has(i));
      clip = own.map(([t, v]) => [t * ed.dataset.bars, v]);
      S.toast?.(`${clip.length} point${clip.length === 1 ? "" : "s"} copied.`);
    },
    paste(ed) {
      if (!clip) return S.toast?.("Copy some points first.");
      const pts = read(ed), [i] = pick(ed), bars = Number(ed.dataset.bars);
      const by = i === undefined ? 0 : pts[i][0] * bars - clip[0][0];
      const own = clip.map(([b, v]) => [(b + by) / bars, v]).filter(([t]) => t >= 0 && t <= 1 + 1e-9).map(([t, v]) => [clamp(t), v]);
      if (!own.length) return S.toast?.("They start past the end of this section.");
      const kept = pts.filter(([t]) => t < own[0][0] - 1e-9 || t > own.at(-1)[0] + 1e-9), all = [...kept, ...own];
      if (all.length < 2) return S.toast?.("A lane needs two points at different places.");
      commit(ed, all, new Set(own.map((_, k) => kept.length + k)));
    },
  };

  const at = (e, ed) => { const r = ed.querySelector(".lane-graph").getBoundingClientRect(); return [(e.clientX - r.left) / r.width, 1 - (e.clientY - r.top) / r.height]; };
  document.addEventListener("pointerdown", (e) => {
    const g = e.target.closest?.(".lane-graph"), ed = g?.closest(".lane-edit");
    if (!ed || e.button) return;
    if (owed) post(owed, read(owed));
    const b = e.target.closest(".lane-pt"), was = read(ed);
    let pts = was, i = buttons(ed).indexOf(b);
    if (b && e.shiftKey) { const on = pick(ed); if (!on.delete(i)) on.add(i); mark(ed); e.preventDefault(); b.focus(); return; }
    if (!b) {
      if (was.length >= MAX) return S.toast?.(`A lane holds ${MAX} points.`);
      const [t, v] = at(e, ed), p = [snap(ed, t, e.altKey), clamp(v)];
      i = was.findIndex((q) => q[0] > p[0]); if (i < 0) i = was.length;
      pts = [...was.slice(0, i), p, ...was.slice(i)];
    }
    if (!b || !pick(ed).has(i)) picked.set(key(ed), new Set([i]));
    drag = { ed, was, pts, i, from: at(e, ed), moved: !b, id: e.pointerId };
    draw(ed, pts); buttons(ed)[i].focus({ preventScroll: true });
    g.setPointerCapture(e.pointerId); e.preventDefault();
  });
  document.addEventListener("pointermove", (e) => {
    if (!drag || e.pointerId !== drag.id) return;
    const { ed, pts, i, from } = drag, [t, v] = at(e, ed), r = ed.getBoundingClientRect();
    if (!drag.moved && Math.hypot((t - from[0]) * r.width, (v - from[1]) * r.height) < 3) return;
    drag.moved = true;
    drag.now = shifted(pts, pick(ed), snap(ed, pts[i][0] + t - from[0], e.altKey) - pts[i][0], v - from[1]);
    draw(ed, drag.now);
  });
  const drop = (keep) => {
    const d = drag; drag = null;
    if (!d) return;
    if (!keep) { draw(d.ed, d.was); return; }
    if (d.moved) commit(d.ed, d.now ?? d.pts);
  };
  document.addEventListener("pointerup", (e) => { if (e.pointerId === drag?.id) drop(true); });
  document.addEventListener("pointercancel", () => drop(false));
  document.addEventListener("dblclick", (e) => {
    // the press was captured by the graph: ask what is under the pointer
    const b = document.elementFromPoint(e.clientX, e.clientY)?.closest(".lane-pt"), ed = b?.closest(".lane-edit");
    if (ed) { picked.set(key(ed), new Set([buttons(ed).indexOf(b)])); DO.delete(ed); }
  });
  document.addEventListener("click", (e) => { const b = e.target.closest?.("[data-lane-do]"); if (b) DO[b.dataset.laneDo](b.closest(".lane-edit")); });
  document.addEventListener("change", (e) => {
    const ed = e.target.closest?.(".lane-tools")?.closest(".lane-edit"), [i] = ed ? pick(ed) : [], n = Number(e.target.value), d = ed?.dataset;
    if (i === undefined || !e.target.value || !Number.isFinite(n)) return;
    const pts = read(ed);
    if (e.target.name === "lane-bar") pts[i][0] = clamp((n - 1) / d.bars); else pts[i][1] = clamp((n - d.lo) / (d.hi - d.lo));
    commit(ed, pts);
  });
  // on the window's way down, before the page's own keys (Delete, arrows)
  window.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && drag) { e.preventDefault(); e.stopPropagation(); return drop(false); }
    const b = e.target.closest?.(".lane-pt"), ed = b?.closest(".lane-edit");
    if (!ed) return;
    const i = buttons(ed).indexOf(b), ctrl = e.ctrlKey || e.metaKey, k = e.key.toLowerCase();
    const act = ctrl ? { a: "all", c: "copy", v: "paste" }[k] : { delete: "delete", backspace: "delete" }[k];
    const move = !ctrl && { arrowleft: [-1, 0], arrowright: [1, 0], arrowup: [0, 1], arrowdown: [0, -1] }[k];
    if (!act && !move && k !== "enter" && k !== " ") return;
    e.preventDefault(); e.stopPropagation();
    if (!pick(ed).has(i)) { picked.set(key(ed), new Set([i])); mark(ed); }
    if (act) return DO[act](ed);
    if (!move) return;
    const pts = read(ed), per = e.shiftKey ? 4 : 1, step = move[0] / (beats(ed) * per);
    commit(ed, shifted(pts, pick(ed), step ? snap(ed, pts[i][0] + step, false, per) - pts[i][0] : 0, move[1] * (e.shiftKey ? 0.1 : 0.01)), pick(ed), false);
    const [now] = pick(ed); buttons(ed)[pick(ed).size === 1 ? now : i]?.focus();
    if (owed && owed !== ed) post(owed, read(owed));
    clearTimeout(nudge); owed = ed; nudge = setTimeout(() => post(ed, read(ed)), 350);
  }, true);
  // a redraw put the server's markup back: what was picked is marked again,
  // and the keyboard is on the point it was on (the timeline is replaced whole)
  let had = null; // {row: on the timeline, lane, i}
  document.addEventListener("focusin", (e) => {
    const b = e.target.closest?.(".lane-pt"), ed = b?.closest(".lane-edit");
    had = ed ? { row: !!ed.closest(".arr-auto"), lane: key(ed), i: buttons(ed).indexOf(b) } : null;
  });
  document.addEventListener("htmx:after:settle", () => {
    if (drag || nudge) return;
    const all = [...document.querySelectorAll(".lane-edit")];
    all.forEach((ed) => mark(ed));
    if (had && document.activeElement === document.body) buttons(all.find((ed) => key(ed) === had.lane && !!ed.closest(".arr-auto") === had.row) ?? document.createElement("i"))[had.i]?.focus({ preventScroll: true });
  });
})();
