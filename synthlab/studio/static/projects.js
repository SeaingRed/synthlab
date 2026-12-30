// synthlab/studio/static/projects.js
// Projects (routes/projects.py; fragments/project_bar.html, projects.html):
// Ctrl+S saves the open project on every page — in a field too, where the
// browser's own "save page" would answer. A field's pending edit is sent
// first (its `change`), and the save follows once nothing is on its way.
// Budget: <= 24 code lines (tests/studio/test_island.py).
(() => {
  "use strict";
  let flying = 0, asked = 0;
  document.addEventListener("htmx:before:request", () => { flying++; });
  document.addEventListener("htmx:finally:request", () => { flying = Math.max(0, flying - 1); });
  function save(tries) {
    asked = 0;
    if (flying && tries) asked = setTimeout(save, 100, tries - 1);
    else document.getElementById("project-save")?.click();
  }
  window.addEventListener("keydown", (e) => {
    if (!(e.ctrlKey || e.metaKey) || e.altKey || e.shiftKey || e.key.toLowerCase() !== "s") return;
    e.preventDefault(); e.stopPropagation();
    if (e.repeat || asked) return;
    const f = document.activeElement;
    if (f?.matches?.("input, textarea")) { f.blur(); f.focus({ preventScroll: true }); }
    asked = setTimeout(save, 250, 30); // past the grids' 150 ms post
  }, true);
})();
