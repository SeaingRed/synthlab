// synthlab/studio/static/guitar.js
// The guitar hand on the live keys (docs/keys-and-midi.md, "The guitar
// hand"): a chord as a neck holds it and the picking hand's strokes across
// it. The pure half (voice, stroke) is studio/guitar.py's, line for line —
// tests/studio/test_guitar.py runs both — so a chord under the keys is the
// chord the loop strums.
// - Chords as: with a shape picked (#kbd-guitar, in the arp's ⚙ panel;
//   localStorage synthlab.guitar), every chord the keys or the pads play is
//   that grip, one stroke, and it stops the chord before it (chords.js asks
//   `grip`). Two within a third of a second: the second is an up stroke.
// - The keys arp's ⫽ strum mode (arp.js): the chord held is strummed by a
//   pattern of sixteenths on the tempo (`strum`), each string ringing until
//   it is struck again.
// Budget: <= 120 code lines.

(() => {
  "use strict";
  const S = (window.synthlab ??= {});
  const TUNING = [40, 45, 50, 55, 59, 64], SPAN = 3, OPEN_TOP = 4, NECK_TOP = 65, GAP_MS = 5;
  const CHK = 1, PALM = 0.7, CHK_S = 0.035, PALM_S = 0.14, SHORT_S = 0.09;
  const pc = (n) => ((n % 12) + 12) % 12, range = (a, b) => Array.from({ length: Math.max(0, b - a) }, (_, i) => a + i);
  // guitar._shape_on: every chord tone, then the most strings, then the easiest hand
  function grip(rs, frets, pcs) {
    const opts = range(rs + 1, 6).map((s) => [...frets[s].filter((f) => pcs.has(pc(TUNING[s] + f))), null]);
    let best = null, bestCost = null;
    const less = (a, b) => { for (let i = 0; i < a.length; i++) if (a[i] !== b[i]) return a[i] < b[i]; return false; };
    (function walk(g) {
      if (g.length <= opts.length) return opts[g.length - 1].forEach((f) => walk([...g, f]));
      const played = g.filter((f) => f !== null), held = played.filter((f) => f > 0);
      if (held.length && Math.max(...held) - Math.min(...held) > SPAN) return;
      if (held.length > 4 && held.length < played.length) return;
      const at = g.map((f, i) => (f === null ? null : TUNING[rs + i] + f)).filter((n) => n !== null), got = new Set(at.map(pc));
      const gone = (list) => list.filter((f) => f === null).length, top = g.findLastIndex((f) => f !== null);
      const cost = [[...pcs].filter((p) => !got.has(p)).length, 2 * gone(g.slice(0, top)) + gone(g) + 2 * (at.length - new Set(at).size),
        +(at.length > 1 && (at[1] - at[0] === 3 || at[1] - at[0] === 4)), held.reduce((a, b) => a + b, 0), ...g.map((f) => f ?? -1)];
      if (!bestCost || less(cost, bestCost)) { best = g; bestCost = cost; }
    })([frets[rs][0]]);
    return best.map((f, i) => (f === null ? null : TUNING[rs + i] + f)).filter((n) => n !== null);
  }
  function voice(notes, shape) {
    const ms = [...new Set(notes)].sort((a, b) => a - b), root = ms[0];
    if (!ms.length) return [];
    const pcs = new Set(ms.map(pc)), has = (iv) => pcs.has(pc(root + iv));
    if (shape === "power" || shape === "low") {
      const base = shape === "power" ? 40 : 35, low = base + pc(root - base);
      return [low, low + (has(3) && has(6) ? 6 : 7), low + 12];
    }
    if (shape === "played" || ms.length === 1) return ms.slice(0, 6);
    const at = TUNING.map((t) => pc(root - t));
    let s, lo, frets;
    if (shape === "neck") {
      let r = root - 12;
      while (r < TUNING[0]) r += 12;
      while (r > NECK_TOP) r -= 12;
      s = r <= 47 ? 0 : r <= 54 ? 1 : 2; lo = r - TUNING[s];
      frets = TUNING.map(() => range(Math.max(lo < 2 ? 0 : 1, lo - 1), lo + SPAN + 1));
    } else if (shape === "barre") {
      s = (at[0] || 12) <= (at[1] || 12) ? 0 : 1; lo = at[s] || 12;
      frets = TUNING.map(() => range(Math.max(1, lo - 1), lo + SPAN + 1));
    } else { s = at.findIndex((f) => f <= OPEN_TOP); lo = at[s]; frets = TUNING.map(() => range(0, OPEN_TOP + 1)); }
    frets[s] = [lo];
    return grip(s, frets, pcs);
  }
  const hashU = (seed, k) => { // core.hash_u
    let x = seed ^ Math.imul(k, 0x9e3779b9);
    x ^= x >>> 16; x = Math.imul(x, 0x7feb352d); x ^= x >>> 15; x = Math.imul(x, 0x846ca68b); x ^= x >>> 16;
    return (x >>> 0) / 4294967296;
  };
  // guitar.stroke: [string, seconds late, velocity share, how muted, longest or null]
  function stroke(kind, n, gap, place = 0) {
    const k = kind.toLowerCase(), digit = kind >= "0" && kind <= "9";
    let accent = digit || k !== kind ? 1 : 0.8, strings = range(0, n), level = k === "x" ? 0.7 : 1;
    if (digit) { strings = [Math.min(+k, n - 1)]; level = 0.8; }
    else if (k === "b") { strings = [kind === "B" ? 0 : Math.min(1, n - 1)]; level = 0.95; accent = 1; }
    else if (k === "u") { strings = range(Math.max(0, n - 4), n).reverse(); level = 0.78; }
    else if (k === "p") strings = range(0, Math.min(3, n));
    gap *= { u: 0.8, x: 0.5, p: 0.4, s: 0.6 }[k] ?? 1;
    const last = strings.length - 1;
    return strings.map((s, i) => {
      const across = last ? i / last : 0, dv = 2 * hashU(0x57a1, 16 * place + 2 * s) - 1, dt = 2 * hashU(0x57a1, 16 * place + 2 * s + 1) - 1;
      const at = last * gap * Math.pow(across, 0.8), fall = (k === "u" ? 0.35 : 0.14) * across;
      return [s, i ? Math.max(0, at + 0.12 * gap * dt) : at, Math.min(1, accent * level * (1 - fall) * (1 + 0.05 * dv)),
        k === "x" ? CHK : k === "p" ? PALM : 0, { x: CHK_S, p: PALM_S, s: SHORT_S }[k] ?? null];
    });
  }
  S.guitar = { voice, stroke };
  if (typeof document === "undefined") return;

  const $ = (id) => document.getElementById(id), KEY = "synthlab.guitar";
  let set = { shape: "", pattern: "campfire" }, struck = 0;
  try { set = { ...set, ...JSON.parse(localStorage.getItem(KEY) || "{}") }; } catch { /* blocked */ }
  const gap = () => (Number($("kbd-strum")?.value) || GAP_MS) / 1000;
  // chords.js: a chord as the picked shape's one stroke, [[midi, ms late, velocity share]]; null: no guitar
  function one(notes) {
    if (!set.shape || notes.length < 2) return null;
    const now = performance.now(), up = now - struck < 333, v = voice(notes, set.shape);
    struck = now;
    return stroke(up ? "U" : "D", v.length, gap()).map(([s, t, share]) => [v[s], 1000 * t, share]);
  }
  // arp.js: the stroke at sixteenth `i` of the pattern, due at `at`; each string rings until it is struck again
  const text = () => $("arp-strum")?.selectedOptions[0]?.dataset.text || "D...d.u...u.d.u.";
  let ringing = new Map(), chord = "", seq = 0;
  const end = (id, t) => setTimeout(() => S.piano.noteOff(id, t), Math.max(0, (t - S.getCtx().currentTime - 0.06) * 1000));
  function rest(t = S.getCtx().currentTime) { for (const id of ringing.values()) end(id, t); ringing.clear(); chord = ""; }
  function strum(i, notes, vel, at) {
    const line = text(), kind = line[i % line.length], v = voice(notes, set.shape || "neck"); // (up the keys is up the neck: an open shape folds its root into one octave)
    if (kind === ".") return;
    if (chord !== v.join() || "XxSsPp".includes(kind)) rest(at);
    chord = v.join();
    for (const [s, late, share, mute, most] of stroke(kind, v.length, gap(), i % line.length)) {
      const id = `arp:g${++seq}`, t = at + late;
      if (ringing.has(s)) end(ringing.get(s), t);
      ringing.delete(s);
      S.piano.noteOn(id, v[s], Math.min(1, vel * share), t, mute, most === null ? 0 : t + most);
      if (most === null) ringing.set(s, id); else end(id, t + most);
    }
  }
  function paint() {
    if ($("kbd-guitar")) $("kbd-guitar").value = set.shape;
    if ($("arp-strum")) $("arp-strum").value = set.pattern;
  }
  const put = (k, v) => { set[k] = v; try { localStorage.setItem(KEY, JSON.stringify(set)); } catch { /* private mode */ } paint(); };
  Object.assign(S.guitar, { one, strum, rest, shape: () => set.shape, setShape: (v) => put("shape", v) });
  document.addEventListener("change", (e) => {
    if (e.target.id === "kbd-guitar") put("shape", e.target.value);
    if (e.target.id === "arp-strum") { put("pattern", e.target.value); document.querySelector('#arp-pop [data-arp-mode="strum"]')?.click(); }
  });
  document.addEventListener("htmx:after:settle", paint);
  document.addEventListener("DOMContentLoaded", paint);
})();
