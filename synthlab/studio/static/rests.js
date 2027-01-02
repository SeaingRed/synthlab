// synthlab/studio/static/rests.js
// What chance does to a note or a hit, drawn on the grids (docs:
// loop-and-perform.md, "The chance lane"). The server says which notes and
// hits may rest and which ones do, one time through the grid after another
// (`#chance-rests`, studio/rests.py: read off the render's own schedule, so
// nothing is rolled here), and sends it again after every edit. This island
// marks the cells:
//   - `data-p` on a note under 100 % (a drum hit's is steps.js's), and
//     `data-prob` on a drum row with a chance of its own: hatched;
//   - `data-resting` on what rests in the turn now heard: dimmed, dashed.
//     Stopped, the first turn's.
// grid.js and song.js, which own the grids' playheads, say which turn it is
// (`synthlab.gridTurn`); a turn that has not moved costs one comparison.
// Budget: <= 50 code lines.
(() => {
  "use strict";
  const S = (window.synthlab = window.synthlab || {});
  const GRIDS = ".grid.roll, .grid.drum-grid-8";
  const seen = new WeakMap(); // grid -> { d, turn, cells: [[cell, its mask]] }
  function read() {
    try { return JSON.parse(document.getElementById("chance-rests")?.dataset.rests || "{}"); } catch { return {}; }
  }
  const flag = (el, k, v) => { if (v == null) delete el.dataset[k]; else if (el.dataset[k] !== String(v)) el.dataset[k] = v; };
  function light(x) {
    const d = x.d, t = d.capped ? x.turn : x.turn % (d.turns || 1);
    for (const [cell, mask] of x.cells) cell.toggleAttribute("data-resting", mask[t] === "1");
  }
  function dress() {
    const all = read();
    for (const g of document.querySelectorAll(GRIDS)) {
      const roll = g.classList.contains("roll"), d = all[roll ? "notes" : "drums"] || {}, named = g.closest("form")?.elements;
      const rests = d.rests || {}, odds = d.odds || {};
      for (const c of g.querySelectorAll(roll ? ".cell:is([data-resting], [data-p])" : ".cell[data-resting]")) {
        if (!(c.name in rests)) c.removeAttribute("data-resting");
        if (roll && !(c.name in odds)) delete c.dataset.p;
      }
      for (const [name, p] of Object.entries(odds)) if (named?.[name]) flag(named[name], "p", p);
      if (!roll) for (const r of g.querySelectorAll(".drumrow")) flag(r, "prob", d.rows?.[r.dataset.voice]);
      const x = { d, turn: seen.get(g)?.turn || 0, cells: Object.entries(rests).map(([n, mask]) => [named?.[n], mask]).filter(([c]) => c) };
      seen.set(g, x);
      light(x);
    }
  }
  // the grid's `turn`-th time through: of the loop, or of repeat `repeat` of a section
  S.gridTurn = (g, turn, repeat = 0) => {
    const x = seen.get(g), t = Math.max(0, turn) + repeat * (x?.d.per || 0);
    if (!x || x.turn === t) return;
    x.turn = t;
    light(x);
  };
  document.addEventListener("htmx:after:settle", dress);
  dress();
})();
