// synthlab/studio/static/songgrid.js
// The arranger's grid as the Song page's scripts see it: one place that
// knows its markup, where its keyboard goes and what a redraw takes away.
// Loads before song.js. Every island that arranges (song.js, songcell.js,
// songedit.js, songline.js, songsel.js, songdrag.js) goes through it:
//   - the cells: `el`, `rows`, `cursor`, `at(td)` -> {section_id, track_id};
//   - the roving cursor: `point(td)` moves it, `init()` makes a fresh grid
//     one tab stop with the cursor where it was;
//   - `post(path, values, back)`: an edit as an htmx post. Its answer
//     replaces the grid out of band, so whatever had the keyboard is gone:
//     if that was the grid it gets it back, or `back` (a selector) does
//     whether or not anything had it. `keep(back)` says the same for a post
//     someone else makes (the undo buttons, a song that starts itself);
//   - `restore()`: puts the keyboard back. Here after every settle, and
//     song.js calls it once it has redrawn. The last post's place counts, for
//     as long as nothing else holds the keyboard and no pointer goes down
//     (any answer may redraw: another's can land first);
//   - the marks scripts put on the cells: htmx's settle resets an id'd
//     element's class to the response's, so the cursor (the next Delete then
//     cleared the top-left cell), the open cell and the selected section
//     are marked again after it.
// Budget: <= 60 code lines.

(() => {
  "use strict";
  window.synthlab ??= {};
  const S = window.synthlab;
  if (typeof document === "undefined") return;

  const GRID = ".arranger-grid", $ = (id) => document.getElementById(id);
  const el = () => document.querySelector(GRID);
  const rows = () => [...document.querySelectorAll(`${GRID} tbody .arr-track`)].map((tr) => [...tr.querySelectorAll(".arr-cell")]);
  const cursor = () => document.querySelector(".arr-cell.cursor");
  const at = (td) => ({ section_id: td.dataset.sectionId, track_id: td.dataset.trackId });

  // ---- the roving cursor ------------------------------------------------------
  let cur = ""; // the cursor cell's id
  function point(td) {
    const g = el();
    if (!g || !td) return;
    cursor()?.classList.remove("cursor");
    td.classList.add("cursor");
    g.setAttribute("aria-activedescendant", td.id);
    cur = td.id;
  }
  function init() {
    const g = el();
    if (!g || g.hasAttribute("tabindex")) return;
    g.tabIndex = 0;
    g.setAttribute("role", "grid");
    g.setAttribute("aria-label", "Timeline: arrows move, Enter opens a block, Delete clears it, D duplicates its section");
    g.querySelectorAll(".cell-btn").forEach((b) => { b.tabIndex = -1; });
    point($(cur) || rows().flat()[0]);
  }

  // ---- the keyboard across a redraw ---------------------------------------------
  let place = ""; // a selector: what gets the keyboard back; "" for nothing
  const keep = (back) => { place = back || (document.activeElement === el() && el() ? GRID : ""); };
  function restore() {
    if (place && document.activeElement === document.body) document.querySelector(place)?.focus({ preventScroll: true });
  }
  function post(path, values, back) {
    keep(back);
    return Promise.resolve(S.post(path, values));
  }
  window.addEventListener("pointerdown", () => { place = ""; }, true);

  // ---- the marks -----------------------------------------------------------------
  // the cell or the pool pattern the drawer shows
  function open() {
    const d = $("song-drawer"), { sectionId, trackId, patternId } = d?.dataset || {};
    document.querySelectorAll(".arr-cell.open, .pool-pattern.open").forEach((x) => x.classList.remove("open"));
    if (d && !d.hidden) $(sectionId ? `cell-${sectionId}-${trackId}` : `pool-${patternId}`)?.classList.add("open");
  }
  document.addEventListener("htmx:after:settle", () => {
    setTimeout(restore); // (after song.js has made a new grid a tab stop)
    if (!el()) return;
    $(el().getAttribute("aria-activedescendant"))?.classList.add("cursor");
    open();
    $(`sec-${S.songClock?.().sel}`)?.classList.add("selected");
  });
  S.songGrid = { el, rows, cursor, at, point, init, keep, restore, post, open };
})();
