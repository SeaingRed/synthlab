// synthlab/studio/static/notefeel.js
// The selected notes' own timing and level (grids.html `roll_op("feel")`, in
// the roll's bar in the Song drawer and in Perform's Tools menu): three
// number fields that show what the first selected note plays — its entry
// (`data-feel` on its start cell: patternops `note_feel`), else its step's
// nudge and the grid's gate — and post the one that changed to the roll's
// tool route, for every selected note. The selection is roll.js's: its
// `.sel` cells are read here, and its request hook adds `sel` to the post.
// The fields are unnamed and their events stop here: Perform's sit in the
// #transport form, which posts on input.
// Budget: <= 45 code lines (tests/studio/test_island.py).
(() => {
  "use strict";
  const BOX = ".transport, #song-drawer", KEYS = ["start", "end", "level"];
  // what a note plays, in %: [start, end, level]
  function read(cells) {
    const c = cells[0];
    if (c.dataset.feel) return c.dataset.feel.split(",").map((x) => Math.round(Number(x) * 100));
    const at = (parseFloat(c.style.getPropertyValue("--nudge")) || 0) * 100, name = c.name.slice(0, c.name.lastIndexOf(".") + 1);
    let n = 1;
    while (cells[n]?.name === `${name}${Number(c.name.slice(name.length)) + n}` && cells[n].getAttribute("value") !== "cut") n++;
    return [Math.round(at), Math.round(Math.max(-150, at - n * 10)), 100];
  }
  let due = 0;
  function fill() {
    due = 0;
    for (const g of document.querySelectorAll(".note-feel")) {
      const cells = g.closest(BOX)?.querySelectorAll(".grid.roll .cell.sel") || [], now = cells.length ? read(cells) : null;
      KEYS.forEach((k, i) => {
        const f = g.querySelector(`[data-note-feel="${k}"]`);
        f.disabled = !now;
        if (f !== document.activeElement || !now) f.value = now ? now[i] : "";
      });
    }
  }
  const soon = () => { due ||= requestAnimationFrame(fill); };
  for (const ev of ["htmx:after:settle", "roll-sel", "pointerup", "keyup", "click", "DOMContentLoaded"]) document.addEventListener(ev, soon);
  window.addEventListener("input", (e) => { if (e.target.matches?.("[data-note-feel]")) e.stopPropagation(); }, true);
  window.addEventListener("change", (e) => {
    const f = e.target;
    if (!f.matches?.("[data-note-feel]")) return;
    e.stopPropagation();
    if (f.value === "" || !f.reportValidity()) return;
    const b = f.closest(".note-feel").querySelector("[data-note-feel-post]");
    b.dataset.args = JSON.stringify({ [f.dataset.noteFeel]: f.value });
    b.click();
  }, true);
})();
