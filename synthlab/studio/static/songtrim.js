// synthlab/studio/static/songtrim.js
// Where a placed take starts and stops in its clip, dragged: the two handles
// on the Takes tab's waveform (song_drawer.html) and on a take's block in the
// playlist (song_arranger.html). POST /song/take/trim, in beats of the clip:
// what still plays stays where it was in the song, and the clip is never cut.
// - A block's ends land on quarter beats (Alt: anywhere); pulled right past
//   its clip's end, it goes round again (op=turns, as a loop's edge does).
// - The waveform's go anywhere; ← → move the one focused, Shift further.
// - A loop has songline.js's edge instead.
// And the Takes tab's words: a style or a tag pressed goes in, what Gemini
// wrote lands in the box (`take-words`), a new take is heard (`take-sung`).
// Budget: <= 90 code lines.
(() => {
  "use strict";
  const GRID = 0.25, LEAST = 0.1; // beats
  const S = () => window.synthlab || {}, clamp = (v, a, b) => Math.max(a, Math.min(b, v));
  let drag = null, wait = null;

  // what a handle moves: its box, the ends now, and how to show others
  function hold(h) {
    const box = h.closest("[data-own]"), chip = box.matches(".take-chip"), d = box.dataset, td = chip && box.closest("td");
    const own = +d.own, lo = +d.lo, hi = +d.hi, left = h.matches(".take-trim-l"), was = box.style.cssText, held = `${d.lo}|${d.hi}`;
    const per = +d.per, bars = chip && +td.style.getPropertyValue("--bars") * (+td.style.getPropertyValue("--reps") || 1);
    const px = (chip ? td.clientWidth / bars / per : box.clientWidth / own) || 1; // a beat
    const at = chip ? { section_id: td.dataset.sectionId, track_id: td.dataset.trackId, clip: d.clip, at_bar: d.atBar, ...(d.skip ? { skip: d.skip } : {}) } : JSON.parse(d.take);
    const it = { h, box, a: lo, b: hi, turns: 1 };
    it.move = (beats, free) => {
      const snap = (v) => (chip && !free ? Math.round(v / GRID) * GRID : v);
      if (left) it.a = clamp(lo + snap(beats), chip ? Math.max(0, lo - +d.off * per) : 0, hi - LEAST);
      else it.b = Math.max(lo + LEAST, hi + snap(beats));
      // a block pulled on past its clip: whole times round
      it.turns = chip && !left && !lo && it.b > own + per / 2 ? Math.max(2, Math.round(it.b / per / +d.turn)) : 1;
      if (it.turns < 2) it.b = Math.min(it.b, own);
      const len = it.turns > 1 ? it.turns * +d.turn : (it.b - it.a) / per;
      if (chip) for (const [k, v] of [["--at", +d.off + (it.a - lo) / per], ["--len", len], ["--into", it.a / per]]) box.style.setProperty(k, v);
      else { box.style.setProperty("--lo", `${(it.a / own) * 100}%`); box.style.setProperty("--hi", `${(it.b / own) * 100}%`); }
      const v = left ? it.a : it.b, s = (v * +d.secs).toFixed(2);
      h.dataset.tag = it.turns > 1 ? `×${it.turns}` : chip ? `${+(it.b - it.a).toFixed(2)} beats` : `${s} s`;
      if (!chip) { h.setAttribute("aria-valuenow", s); h.setAttribute("aria-valuetext", `${s} seconds`); }
    };
    it.px = px;
    it.back = () => { delete h.dataset.tag; if (`${d.lo}|${d.hi}` === held) box.style.cssText = was; }; // (a redraw that landed is right already)
    it.send = () => {
      if (it.turns > 1) return post("/song/take/edit", { op: "turns", ...at, turns: it.turns });
      if (Math.abs(it.a - lo) < 1e-3 && Math.abs(it.b - hi) < 1e-3) return it.back();
      return post("/song/take/trim", { ...at, from: it.a.toFixed(4), ...(it.b < own - 0.01 ? { to: it.b.toFixed(4) } : {}) });
    };
    const post = (path, vals) => Promise.resolve(S().post?.(path, vals)).finally(it.back);
    return it;
  }

  const edging = (on) => document.querySelector(".song-view")?.classList.toggle("edging", on); // (songdrag.js: no drag of the block under it)
  document.addEventListener("pointerdown", (e) => {
    const h = !e.button && e.target.closest?.(".take-trim");
    if (!h) return;
    e.preventDefault();
    flush();
    h.focus({ preventScroll: true });
    drag = { ...hold(h), x: e.clientX, id: e.pointerId, moved: false };
    h.setPointerCapture(e.pointerId);
    edging(true);
  });
  document.addEventListener("pointermove", (e) => {
    if (e.pointerId !== drag?.id || (!drag.moved && Math.abs(e.clientX - drag.x) < 3)) return;
    drag.moved = true;
    drag.move((e.clientX - drag.x) / drag.px, e.altKey);
  });
  function drop(send) {
    const d = drag;
    if (!d) return;
    drag = null;
    edging(false);
    if (send && d.moved) d.send(); else d.back();
  }
  document.addEventListener("pointerup", (e) => { if (e.pointerId === drag?.id) drop(true); });
  document.addEventListener("pointercancel", () => drop(false));
  function flush() { if (wait) { clearTimeout(wait.t); const w = wait; wait = null; w.it.send(); } }
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && drag) { e.preventDefault(); return drop(false); }
    const by = { ArrowLeft: -1, ArrowRight: 1 }[e.key], h = by && !e.ctrlKey && !e.altKey && e.target.closest?.(".take-wave .take-trim");
    if (!h) return;
    e.preventDefault();
    e.stopImmediatePropagation(); // (not the playlist's cursor)
    const w = wait?.it.h === h ? wait : { it: hold(h), n: 0 };
    clearTimeout(w.t);
    w.n += (by * (e.shiftKey ? 0.2 : 0.02)) / +w.it.box.dataset.secs;
    w.it.move(w.n, true);
    w.t = setTimeout(flush, 300);
    wait = w;
  }, true);

  // ---- the words ----
  const words = () => document.querySelector("#song-drawer .take-edit-words .take-lyrics textarea");
  document.addEventListener("click", (e) => {
    const how = e.target.closest?.("[data-sing-style]"), tag = e.target.closest?.("[data-sing-tag]"), box = words();
    if (how) how.closest("form").elements.style.value = how.dataset.singStyle;
    if (tag && box) { const n = box.selectionStart; box.setRangeText(`${n && !/\s$/.test(box.value.slice(0, n)) ? " " : ""}${tag.dataset.singTag} `, n, box.selectionEnd, "end"); box.focus(); }
  });
  document.addEventListener("take-words", (e) => { const box = words(); if (box && e.detail?.text) { box.value = e.detail.text; box.focus({ preventScroll: true }); } });
  document.addEventListener("take-sung", () => setTimeout(() => document.querySelector('#song-drawer .take-play[aria-pressed="false"]')?.click(), 60));
})();
