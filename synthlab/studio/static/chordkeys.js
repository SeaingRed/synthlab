// synthlab/studio/static/chordkeys.js
// Which chord a key plays, and how its notes are laid out. The pure half
// (`place`, `voiced`, `pads`) holds no state and runs under node
// (tests/studio/test_chord_keys.py); chords.js asks it for every chord.
// - `place(m, set, near, dock)`: the degree a key plays. **Going right never
//   goes down**: in a seven-tone key each white key is one degree, C the
//   lowest tone of the key from C up (D major: C#°, D, Em, F#m, G, A, Bm
//   on C D E F G A B), so A S D F G H J climb the key whatever it is. It was
//   the nearest tone to the key: in D major C played Bm, a step down from
//   the key left of it, and F played the Em that E had just played. A key
//   of five or six tones runs on through them from the dock's C. A black key
//   of the key plays its own chord; any other the chord of the white key
//   under it, richer (`rich`: a triad's 7th, a 7th's 9th): always in key.
//   `near` — the letters layout, a row of notes, MIDI in a key that is not
//   seven-tone — is the nearest tone, the upper of two.
// - `voiced(notes, how, last)`: the chord shape (#chord-shape, in the typing
//   keys' panel; localStorage synthlab.chordShape): as built, an inversion,
//   spread, or "smooth", the inversion nearest the chord before it.
// - `pads(sets, runs, rm)`: the rows with no pads of their own on the page:
//   "deg:<set>", a chord a degree (chords.py `key_chords`), and "run:<set>",
//   single notes (`key_runs`). They answer chords.js as its pads do.
// The one menu sets the guitar's grips too (guitar.js): a chord is laid out
// by hand or by a neck, never both.
// Budget: <= 60 code lines.

(() => {
  "use strict";
  const S = (window.synthlab ??= {});
  const WHITE = [0, 2, 4, 5, 7, 9, 11], RICHER = { triad: "7th", "7th": "9th", "9th": "7th", power: "triad", octave: "power" };
  const pc = (n) => ((n % 12) + 12) % 12;
  function place(m, set, near, dock) {
    const pcs = set.map((c) => pc(c.notes[0])), n = pcs.length, exact = pcs.indexOf(pc(m));
    if (near || n > 7) {
      for (let d = 0; ; d++) for (const at of [m + d, m - d]) { const i = pcs.indexOf(pc(at)); if (i >= 0) return { i, root: at, rich: false }; }
    }
    const white = WHITE.findLastIndex((w) => w <= pc(m)), black = WHITE[white] !== pc(m), octave = Math.floor(m / 12);
    if (n === 7 && black && exact >= 0) return { i: exact, root: m, rich: false };
    const rising = [...pcs.keys()].sort((a, b) => pcs[a] - pcs[b]); // the degrees from C up
    const k = 7 * (octave - dock) + white, i = rising[((k % n) + n) % n];
    return { i, root: 12 * (dock + Math.floor(k / n)) + pcs[i], rich: black };
  }
  // the inversions of a chord: its lowest note an octave up, again and again
  const turn = (notes, times) => { let out = [...notes].sort((a, b) => a - b); for (; times > 0; times--) out = [...out.slice(1), out[0] + 12].sort((a, b) => a - b); return out; };
  function voiced(notes, how, last) {
    if (notes.length < 3) return notes;
    const ms = turn(notes, 0);
    if (how === "inv1" || how === "inv2") return turn(ms, how === "inv1" ? 1 : 2);
    if (how === "open") return [ms[0], ...ms.slice(2), ms[1] + 12].sort((a, b) => a - b);
    if (how === "drop2") return [ms.at(-2) - 12, ...ms.filter((_, i) => i !== ms.length - 2)];
    if (how === "bass") return [ms[0] - 12, ...ms];
    if (how !== "smooth" || !last?.length) return notes;
    // every inversion an octave either way: the one whose notes, all told, move least
    const far = (c) => c.reduce((s, x) => s + Math.min(...last.map((y) => Math.abs(x - y))), 0) + last.reduce((s, y) => s + Math.min(...c.map((x) => Math.abs(x - y))), 0);
    const all = [-12, 0, 12].flatMap((o) => ms.map((_, k) => turn(ms.map((m) => m + o), k)));
    return all.reduce((a, b) => (far(b) < far(a) ? b : a));
  }
  const pad = (kind, data, name, single) => ({
    dataset: data, classList: { contains: (c) => c === kind || (!!single && c === "harm"), add() {}, remove() {} },
    querySelector: () => null, getAttribute: () => `play ${name}`,
  });
  function pads(sets, runs, rm) {
    const [kind, set] = rm.split(":");
    if (kind === "deg") return (sets[set] || []).map((c) => pad("chord-pad", { notes: JSON.stringify(c.notes) }, c.name));
    return kind === "run" ? (runs[set] || []).map((m) => pad("note-pad", { midi: String(m) }, "", set === "bass")) : []; // (a bass note is one note, whatever Play says)
  }
  S.chordKeys = { place, voiced, pads, RICHER };
  if (typeof document === "undefined") return;

  const KEY = "synthlab.chordShape", menu = () => document.getElementById("chord-shape");
  let how = localStorage.getItem(KEY) || "", last = null;
  const strummed = () => S.arp?.get().on && S.arp.get().mode === "strum";
  // what is set: a voicing, or "g:<shape>", a guitar's grip
  const get = () => (S.guitar?.shape() ? `g:${S.guitar.shape()}` : how);
  function paint() { if (menu()) menu().value = get(); }
  function set(v) {
    how = v.startsWith("g:") ? "" : v; last = null; localStorage.setItem(KEY, how);
    S.guitar?.setShape(v.startsWith("g:") ? v.slice(2) : "");
    paint();
  }
  // (a guitar's hand finds the root at the bottom: it is given the chord as built)
  Object.assign(S.chordKeys, { get, set, shape: (notes) => (S.guitar?.shape() || strummed() || notes.length < 3 ? notes : (last = voiced(notes, how, last))) });
  document.addEventListener("change", (e) => { if (e.target.id === "chord-shape") set(e.target.value); else if (e.target.id === "kbd-guitar") paint(); });
  document.addEventListener("htmx:after:settle", paint);
  document.addEventListener("DOMContentLoaded", paint);
})();
