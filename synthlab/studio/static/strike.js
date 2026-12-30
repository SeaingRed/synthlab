// synthlab/studio/static/strike.js
// The light a played note gives off (frontend.md, "The played light").
//   - A KEY glows on the keyboard dock's top edge, over itself, low enough
//     to cover no control (`#played-light`, keys_dock.html): where = the note, how bright =
//     its velocity, and its rise, fall and fade = the sound's own amp
//     envelope (a pad swells, a pluck flicks, a long release lingers). It
//     follows piano.js's `key-note` event, so it lights for a mouse, typing,
//     MIDI, a chord, the latch and the keys arp alike; a folded dock lights
//     along its bar.
//   - A DRUM PAD flashes across its face in its voice's own shape: a kick
//     blooms, a snare cracks, a clap flutters, a hat flicks, a cymbal
//     sweeps, a tom rings. It follows `drum-hit` ({voice}: keys.js `playUrl`,
//     keyorder.js's typed drums), so it lights when the hit SOUNDS.
// What it must not cost: the press. The listeners only queue; the next
// frame reads the keys' places (measured once a layout, never a press) and
// starts compositor animations (opacity and transform, nothing else) on a
// small pool of elements. Nothing runs, and nothing is drawn, at rest.
// Calm motion: none of it (the key's and the pad's own lit face stays).
// Budget: <= 100 code lines.
(() => {
  "use strict";
  const S = (window.synthlab ??= {});
  const POOL = 24, clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, Number.isFinite(v) ? v : lo));
  const free = [], lit = new Map(); // a sounding note's token -> its light
  let queue = [], raf = 0, places = null;

  // ---- the keys -------------------------------------------------------------
  // each drawn key's centre in the dock, by its place on the keyboard (an
  // octave shift moves the notes, not the keys)
  function measure() {
    const dock = document.getElementById("keys-dock").getBoundingClientRect(), at = new Map();
    for (const k of document.querySelectorAll("#piano .pkey")) {
      const r = k.getBoundingClientRect();
      if (r.width) at.set(12 * Number(k.dataset.rel) + Number(k.dataset.note), r.left - dock.left + r.width / 2);
    }
    return { at, width: dock.width };
  }
  function placeOf(midi) {
    const k = midi - 12 * ((S.piano?.octave() ?? 4) + 1), at = places.at.get(k);
    if (at !== undefined) return at;
    if (!places.at.size) return places.width * clamp((midi - 24) / 84, 0.02, 0.98); // folded: along the bar, C1 to C8
    return k < 0 ? 0 : places.width; // past the keys drawn: their edge
  }
  function take(box) {
    if (free.length) return free.pop();
    if (box.childElementCount < POOL) {
      const el = document.createElement("i");
      el.append(document.createElement("b"));
      box.append(el);
      return el;
    }
    const [tok, oldest] = lit.entries().next().value || [];
    if (oldest) { lit.delete(tok); rest(oldest, false); }
    return oldest;
  }
  function rest(el, back = true) {
    for (const a of el.getAnimations({ subtree: true })) a.cancel();
    if (back) free.push(el);
  }
  function rise({ tok, midi, vel = 0.9 }) {
    const box = document.getElementById("played-light"), el = box && take(box);
    if (!el) return;
    places ??= measure();
    const p = S.piano?.patch() || {}, v = clamp(vel, 0.1, 1) ** 0.8;
    const up = clamp(p.attack * 1000, 12, 1500), fall = clamp(p.decay * 1000, 90, 2500), hold = Math.sqrt(clamp(p.sustain, 0, 1));
    el.style.translate = `${placeOf(midi).toFixed(1)}px 0`;
    el.firstChild.animate([
      { opacity: 0, transform: "scale(.5, .3)", easing: "cubic-bezier(.2, .8, .3, 1)" },
      { opacity: v, transform: `scale(1, ${(0.6 + 0.4 * v).toFixed(2)})`, offset: up / (up + fall), easing: "ease-out" },
      { opacity: v * hold * 0.8, transform: `scale(.8, ${(0.45 + 0.3 * v).toFixed(2)})` },
    ], { duration: up + fall, fill: "forwards" });
    lit.set(tok, el);
  }
  function fade({ tok }) {
    const el = lit.get(tok);
    if (!el) return;
    lit.delete(tok);
    const ms = clamp((S.piano?.patch()?.release ?? 0.25) * 1000, 160, 6000);
    el.animate([{ opacity: 1, transform: "none" }, { opacity: 0, transform: "translateY(-24px) scaleX(.75)" }],
      { duration: ms, easing: "cubic-bezier(.15, .6, .35, 1)", fill: "forwards" }).onfinish = () => rest(el);
  }

  // ---- the pads -------------------------------------------------------------
  // [the voices, how long (ms), the keyframes]: what is drawn is style.css's
  const o = (opacity, transform = "none", offset) => ({ opacity, transform, ...(offset !== undefined && { offset }) });
  const SHAPES = [
    [/^(kick|sub|808)/, 460, [o(1, "scale(.25)"), o(0.8, "scale(1)", 0.35), o(0, "scale(1.5)")]],
    [/^clap/, 300, [o(1), o(0.2, "none", 0.1), o(0.95, "none", 0.18), o(0.2, "none", 0.28), o(1, "none", 0.36), o(0)]],
    [/^(snare|rim|side|cross)/, 240, [o(1, "scale(1, .2)"), o(0.7, "scale(1, 1.1)", 0.3), o(0, "scale(1, 1.4)")]],
    [/^(openhat|ohat|open|half|crash|ride|splash|china|cym)/, 620, [o(1, "translateX(-70%)"), o(0.7, "translateX(10%)", 0.4), o(0, "translateX(70%)")]],
    [/hat/, 130, [o(1, "translateX(-60%)"), o(0, "translateX(60%)")]],
    [/^tom/, 420, [o(1, "scale(.3)"), o(0, "scale(1.35)")]],
    [/./, 240, [o(1, "scale(.4)"), o(0, "scale(1)")]],
  ];
  function flash({ voice }) {
    const [, duration, frames] = SHAPES.find(([re]) => re.test(voice));
    for (const pad of document.querySelectorAll(`.hit-pad[data-voice="${CSS.escape(voice)}"]`)) {
      pad.animate(frames, { duration, easing: "ease-out", pseudoElement: "::after" });
    }
  }

  // ---- the queue: what was struck since the last frame ------------------------
  function push(run, detail) {
    if (S.calm?.() && run !== fade) return;
    queue.push([run, detail]);
    raf ||= requestAnimationFrame(() => {
      const now = queue;
      raf = 0; queue = [];
      for (const [f, d] of now) f(d);
    });
  }
  document.addEventListener("key-note", (e) => push(e.detail.midi === undefined ? fade : rise, e.detail));
  document.addEventListener("drum-hit", (e) => push(flash, e.detail));
  document.addEventListener("DOMContentLoaded", () => {
    const dock = document.getElementById("keys-dock");
    if (dock) new ResizeObserver(() => { places = null; }).observe(dock); // (folded, resized, more octaves shown)
  });
})();
