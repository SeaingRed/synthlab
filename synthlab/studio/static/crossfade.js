// synthlab/studio/static/crossfade.js
// The A/B crossfader under the hand (Synths' sound strip, ab_slots.html).
// While it is dragged the held notes follow: every number the two sounds
// differ in (`data-ends`: field -> [A's, B's, log?]) goes to the live voice
// as a panel slider's would, from the sound as it is when the drag begins
// toward the end it heads for (routes/patch.py `ab_fade` lands on the same
// place). Shapes, filter types and whole numbers cannot glide: the server
// changes them over, asked once as the drag crosses the middle and again
// when it is let go (the input's own hx-post).
// Budget: <= 40 code lines.

(() => {
  "use strict";
  const S = (window.synthlab ??= {});
  let drag = null; // { x0, from: the sound's numbers at the start, ends, high }
  const glide = (a, b, log, t) => (log && a > 0 && b > 0 ? a * (b / a) ** t : a + (b - a) * t);
  function begin(el) {
    const p = S.piano?.patch?.() || {}, ends = JSON.parse(el.dataset.ends || "{}");
    const live = document.getElementById("ab-slots")?.dataset.live, x0 = Number(el.getAttribute("value"));
    const from = {};
    // (in neither slot, the fade is the slots' alone)
    for (const k in ends) from[k] = live && typeof p[k] === "number" ? p[k] : glide(...ends[k], x0);
    drag = { x0, from, ends, high: x0 >= 0.5 };
  }
  function follow(x) {
    const { x0, from, ends } = drag;
    for (const k in ends) {
      const [a, b, log] = ends[k];
      const v = x >= x0 ? glide(from[k], b, log, x0 < 1 ? (x - x0) / (1 - x0) : 0) : glide(a, from[k], log, x / x0);
      if (S.piano?.patch?.()?.[k] !== v) S.piano?.mod(k, v);
    }
  }
  // window, capture: audio.js keeps a .morph's input from the bar's form
  window.addEventListener("input", (e) => {
    if (e.target?.id !== "ab-fade") return;
    if (!drag) begin(e.target);
    const x = Number(e.target.value);
    follow(x);
    if (x >= 0.5 !== drag.high) { drag.high = !drag.high; S.post("/fragment/ab/fade", { x: String(x), hold: "1" }); }
  }, true);
  window.addEventListener("change", (e) => { if (e.target?.id === "ab-fade") drag = null; }, true);
})();
