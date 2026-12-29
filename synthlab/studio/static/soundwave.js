// synthlab/studio/static/soundwave.js
// The sound's own waveform beside its name (Synths' strip, #sound-wave): the
// outline of what ▶ plays, so a sound is told from another at a glance and
// an edit is seen as well as heard. Playing, a playhead crosses it in time.
// Nothing is decoded here: at rest it is motion.js's overview of the preview
// (`synthlab.overview`, its `overview` event), playing the loop's own buffer.
// An SVG path in currentColor (no canvas to refit or recolour), the playhead
// one Web Animation the length of the loop: nothing runs a frame.
// Budget: <= 45 code lines.

(() => {
  "use strict";
  const S = (window.synthlab ??= {}), COLS = 90;
  let d = "", run = null;
  // [lo, hi] a column -> one closed outline, scaled to its own peak: a
  // quiet sound still shows its shape (the read-outs say its level)
  function outline(peaks) {
    const n = peaks.length / 2, top = Math.max(1e-4, ...peaks.map(Math.abs)), up = [], down = [];
    for (let c = 0; c < COLS; c++) {
      let lo = 0, hi = 0;
      for (let i = Math.floor((c * n) / COLS); i < Math.max(1, ((c + 1) * n) / COLS); i++) { lo = Math.min(lo, peaks[2 * i]); hi = Math.max(hi, peaks[2 * i + 1]); }
      up.push(`${c} ${(12 - (hi / top) * 11).toFixed(1)}`); down.unshift(`${c} ${(12 - (lo / top) * 11).toFixed(1)}`);
    }
    return `M${up.join("L")}L${down.join("L")}Z`;
  }
  function draw() {
    const path = document.querySelector("#sound-wave path");
    if (path && path.getAttribute("d") !== d) path.setAttribute("d", d);
  }
  function show(peaks) { if (peaks?.length) { d = outline(peaks); draw(); } }
  function head() {
    run?.cancel(); run = null;
    const el = document.querySelector("#sound-wave > i"), len = S.loopDuration?.(), t0 = S.loopStart?.();
    if (!el || !len || t0 == null) return;
    run = el.animate([{ left: "0%", opacity: 1 }, { left: "100%", opacity: 1 }], { duration: len * 1000, iterations: Infinity });
    run.currentTime = Math.max(0, (S.heardTime?.() ?? t0) - t0) * 1000;
  }
  document.addEventListener("overview", () => show(S.overview?.()));
  // (the loop says it began just before its buffer is the last one played)
  document.addEventListener("loop-clock", () => setTimeout(() => { if (S.isPlaying?.()) show(S.overview?.(S.lastBuffer?.())); head(); }));
  document.addEventListener("htmx:after:settle", () => { draw(); if (run && !run.effect.target.isConnected) head(); });
})();
