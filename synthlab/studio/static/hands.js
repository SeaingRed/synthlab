// synthlab/studio/static/hands.js
// Two hands: two whole sounds under one keyboard (state/hands.py). The
// server keeps both and says in /patch.json which is being edited (`hand`,
// 0 the loop's, 1 the second) and sends the other's lanes, pre-rendered;
// here is which key is whose. Nothing in this file plays a note:
// - `other(src, midi)` is asked once a note, at its start (piano.js): a
//   typed key by its half of the keyboard (keyorder.js `halfOf`: Q–T, A–G,
//   Z–B and 1–5 the left), an on-screen or MIDI key by the split point
//   (#hand-split, C4 at first); anything else — a chord pad, a grid's
//   cell, the XY pad — is the edited sound's;
// - each half's sound is keyorder.js's too (`sound`), so ⇄ swaps it with
//   what the half plays and its octave, and the loop is not touched;
// - html[data-hands] ("on" | "swap") names the sides for style.css.
// Budget: <= 40 code lines.

(() => {
  "use strict";
  const S = (window.synthlab ??= {});
  const KEY = "synthlab.handSplit";
  let point = Number(localStorage.getItem(KEY)) || 60, was = null;
  const hand = () => S.piano?.patch?.()?.hand ?? null;
  const on = () => hand() !== null;
  function side(src, midi) {
    const code = /^(?:row|kbd|letter|col):([A-Z][A-Za-z0-9]+)/.exec(src)?.[1];
    if (code) return S.keyOrder.halfOf(code);
    return /^(\d+$|midi:|focus:|ptr:)/.test(src) ? (midi < point ? "left" : "right") : null;
  }
  function paint() {
    const root = document.documentElement, two = on();
    if (two) root.dataset.hands = S.keyOrder.sound("left") ? "swap" : "on"; else delete root.dataset.hands;
    document.querySelectorAll(".pkey").forEach((k) => {
      if (two) k.dataset.side = S.piano.midiOf(k) < point ? "left" : "right"; else delete k.dataset.side;
    });
    const s = document.getElementById("hand-split");
    if (s) s.value = String(point);
  }
  function sync() { // the sound the keys hold moved (piano.js loadPatch)
    paint();
    if (was === on()) return;
    was = on();
    document.dispatchEvent(new Event("key-order")); // the rows are in halves now, or whole again
    if (localStorage.getItem("synthlab.rowsBy") === "1") S.piano.reload(); // rows → sounds waits, or is back
  }
  S.hands = { on, sync, other: (src, midi) => { const h = on() ? side(String(src), midi) : null; return !!h && S.keyOrder.sound(h) !== hand(); } };
  document.addEventListener("change", (e) => {
    if (e.target.id !== "hand-split") return;
    point = Number(e.target.value); localStorage.setItem(KEY, String(point)); paint();
  });
  for (const t of ["key-order", "octave-changed", "htmx:after:settle"]) document.addEventListener(t, paint);
})();
