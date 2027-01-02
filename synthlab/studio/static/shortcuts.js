// synthlab/studio/static/shortcuts.js
// Who a plain letter is for. A page declares its one-letter shortcuts here
// and never listens for them itself, so the answer does not depend on which
// script loaded first:
//
//   S.shortcuts({ s: fn, i: fn }, (target) => is it theirs now?)
//
// In order: a field keeps what is typed into it; a take of notes has every
// letter, wherever the focus is (they are its notes); an armed drums lane has
// the letters of its pads; then the first shortcut whose place it is; then the
// keyboard. piano.js's `typing` — the gate of every way of playing by typing —
// asks `claimed`, so a letter is a shortcut or a note, never both or neither.
//   - `S.claimed(e)`: a shortcut has this key;
//   - `S.takingNotes()`: a take of notes runs (songrec.js). A surface with
//     digits of its own (a chord tile, a step) asks it before it reads one.
// With Ctrl, Alt, Meta or Shift held a letter is not plain: those stay with
// the island that owns the gesture. Loads before every island that declares.
// Run under node by tests/studio/test_shortcuts.py.
// Budget: <= 30 code lines.

(() => {
  "use strict";
  window.synthlab ??= {};
  const S = window.synthlab, list = [];

  const takingNotes = () => S.songTake?.()?.kind === "notes";
  function owner(e) {
    if (e.ctrlKey || e.metaKey || e.altKey || e.shiftKey || S.isTypingTarget?.(e.target)) return null;
    const k = e.key.toLowerCase();
    if (takingNotes() || S.drumKey?.(k)) return null;
    return list.find((x) => Object.hasOwn(x.keys, k) && x.when(e.target))?.keys[k] ?? null;
  }
  window.addEventListener("keydown", (e) => {
    const go = owner(e);
    if (!go) return;
    e.preventDefault();
    e.stopImmediatePropagation(); // not a note, nor anyone else's
    if (!e.repeat) go(e);
  }, true);
  Object.assign(S, { shortcuts: (keys, when) => { list.push({ keys, when }); }, claimed: (e) => !!owner(e), takingNotes });
})();
