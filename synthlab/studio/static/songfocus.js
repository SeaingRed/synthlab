// synthlab/studio/static/songfocus.js
// One pattern alone: the open editor (the Song page's drawer) takes the whole
// page under the transport — the playlist and the shelf step aside — and the
// pattern loops while it is edited. Double-click a block (or a pattern in
// the pool), or ⛶ in the editor's head; ⛶ again gives the playlist back,
// and closing the editor (Esc) ends it.
//   - `data-focus` on #view lays it out (dense.css); `held` keeps it, for a
//     refresh of the whole view takes the attribute off. Another page, or
//     the editor closed, ends it.
//   - it starts the editor's own ▶ Play (songedit.js) when nothing sounds:
//     the pattern alone, through its track's sound. While the song plays, it
//     goes on, and the pattern is edited in the mix.
// Budget: <= 34 code lines (tests/studio/test_island.py).
(() => {
  "use strict";
  const S = window.synthlab, $ = (id) => document.getElementById(id);
  const drawer = () => { const d = $("song-drawer"); return d && !d.hidden ? d : null; };
  const on = () => !!$("view")?.hasAttribute("data-focus");
  let held = false, asked = 0; // a double-click's: until when the editor it opens is waited for
  function set(want) {
    held = want;
    $("view")?.toggleAttribute("data-focus", want);
    paint();
    dispatchEvent(new Event("resize")); // the rows share the new room (pagefill.js)
    if (!want || S.songClock?.().playing || S.isPlaying?.()) return;
    document.querySelector('#song-drawer .drawer-solo[aria-pressed="false"]')?.click();
  }
  function paint() {
    const b = $("drawer-focus"), v = String(on());
    if (b && b.getAttribute("aria-pressed") !== v) b.setAttribute("aria-pressed", v);
  }
  document.addEventListener("click", (e) => { if (e.target.closest?.("#drawer-focus")) set(!on()); });
  document.addEventListener("dblclick", (e) => {
    if (e.target.closest?.(".blk-edge, input, select, summary, .menu") || !e.target.closest?.(".arr-cell.filled, .pool-pattern")) return;
    asked = performance.now() + 4000;
    sync();
  });
  function sync() {
    if (!drawer()) { if (held && !asked) set(false); return; }
    if (asked) { const fresh = performance.now() < asked; asked = 0; if (fresh) set(true); }
    if (held && !on()) $("view")?.setAttribute("data-focus", "");
    paint();
  }
  document.addEventListener("htmx:after:settle", sync);
})();
