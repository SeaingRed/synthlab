// synthlab/studio/static/songstack.js
// Takes stacked on one audio track (takestack.py; fragments/song_arranger.html
// `.arr-stack`): a line a take under the track.
// - A drag along a take hears it there: whole bars, or beats once a bar is
//   wide enough to aim at one (Alt: beats always); a click is the bar (the
//   beat) under the pointer. Esc drops the drag. POST /song/take/stack; the
//   take's number, a button, takes all of it and is the keyboard's way.
// - ☰ on the track's head hides the lines, per track, until the page goes.
// - The words of a sung line light while it sounds (`.take-line`): looked at
//   four times a second and only while the song plays.
// - A take's menu is fetched when it opens.
// Budget: <= 75 code lines.
(() => {
  "use strict";
  const S = (window.synthlab ??= {});
  // the beats [from, to) a drag from x0 to x1 px covers, by steps of `unit`
  const span = (x0, x1, beatW, unit) => {
    const a = Math.floor(Math.min(x0, x1) / beatW / unit + 1e-6), b = Math.ceil(Math.max(x0, x1) / beatW / unit - 1e-6);
    return [Math.max(0, a) * unit, Math.max(a + 1, b) * unit];
  };
  Object.assign(S, { songStack: { span } });
  if (typeof document === "undefined") return;
  const shut = new Set(), AIM = 48; // px a bar: from here a beat is 12 px
  let drag = null;

  function sync() {
    for (const b of document.querySelectorAll("[data-stack-of]")) b.setAttribute("aria-pressed", String(!shut.has(b.dataset.stackOf)));
    for (const r of document.querySelectorAll(".arr-stack")) r.hidden = shut.has(r.dataset.stackTrack);
  }
  document.addEventListener("click", (e) => {
    const id = e.target.closest?.("[data-stack-of]")?.dataset.stackOf;
    if (!id) return;
    shut.delete(id) || shut.add(id);
    sync();
  });

  // a take's menu is fetched as it opens, and again after an edit while it
  // is open: morphed, so the focus and what is typed stay. The playlist's own
  // swaps leave what is in it alone (hx-morph-skip-children)
  const MENU = "/fragment/song/take/menu", fill = (m) => htmx.ajax("GET", m.dataset.menu, { target: m, swap: "innerMorph" });
  document.addEventListener("beforetoggle", (e) => {
    if (e.newState === "open" && e.target.matches?.("[data-menu]")) fill(e.target);
  }, true);
  document.addEventListener("htmx:after:swap", (e) => {
    const m = document.querySelector("[data-menu]:popover-open");
    if (m && !String(e.detail?.ctx?.request?.action).startsWith(MENU)) fill(m);
  });

  function show(x, alt) {
    const { td, x0, barW, beats, mark } = drag, unit = alt || barW >= AIM ? 1 : beats;
    const [a, b] = drag.at = span(x0, x, barW / beats, unit);
    mark.style.left = `${(a * barW) / beats}px`;
    mark.style.width = `${((b - a) * barW) / beats}px`;
    td.append(mark);
  }
  const end = () => { drag?.mark.remove(); drag = null; };
  document.addEventListener("pointerdown", (e) => {
    const take = e.target.closest?.(".comp-take");
    if (!take || e.button || e.target.closest("button")) return;
    e.preventDefault();
    const td = take.closest("td"), left = td.getBoundingClientRect().left;
    const barW = parseFloat(getComputedStyle(take).width) / Number(take.style.getPropertyValue("--len")) || 24;
    const mark = Object.assign(document.createElement("i"), { className: "comp-sel" });
    Object.assign(mark.style, { top: `${take.offsetTop + take.parentElement.offsetTop}px`, height: `${take.offsetHeight}px` });
    drag = { td, take, left, x0: e.clientX - left, barW, beats: Number(td.dataset.beats), mark };
    take.setPointerCapture?.(e.pointerId);
    show(drag.x0, e.altKey);
  });
  document.addEventListener("pointermove", (e) => { if (drag) show(e.clientX - drag.left, e.altKey); });
  document.addEventListener("pointerup", () => {
    if (!drag) return;
    const { td, take, at } = drag;
    end();
    htmx.ajax("POST", "/song/take/stack", { swap: "none", source: td, values: { op: "pick", section_id: td.dataset.sectionId, track_id: td.dataset.trackId, clip: take.dataset.clip, from: at[0], to: at[1] } });
  });
  document.addEventListener("pointercancel", end);
  document.addEventListener("keydown", (e) => { if (drag && e.key === "Escape") { e.preventDefault(); e.stopPropagation(); end(); } }, true);

  // ---- the line being sung ---------------------------------------------------
  setInterval(() => {
    const head = document.hidden ? null : document.querySelector(".song-playhead:not([hidden])"), x = head?.getBoundingClientRect().left;
    if (!head && !document.querySelector(".take-line.is-now")) return;
    for (const ln of document.querySelectorAll(".take-line")) {
      const box = head && ln.parentElement.getBoundingClientRect(), at = head && (x - box.left) / box.width;
      const on = !!head && at >= +ln.dataset.at && at < +ln.dataset.at + +ln.dataset.len;
      if (ln.classList.contains("is-now") !== on) ln.classList.toggle("is-now", on);
    }
  }, 250);
  document.addEventListener("htmx:after:settle", sync);
})();
