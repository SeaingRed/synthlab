// synthlab/studio/static/keyorder.js
// The typing rows' order and halves (the rows layout only — letters and
// columns are their own). Two choices in the rows' panel, per browser:
// - **order** (`#kbd-order`, synthlab.rowOrder): "straight" — every row
//   left to right, as it always was — or "snake": rows that carry on from
//   each other (the same surface, ranked bottom-up: Z, A, Q, 1) turn back
//   every other row, so the run goes Z → /, then ' → A, then Q → ], each
//   row starting above where the one below it ended. chords.js asks
//   `snake()` where it turns a key into its place in the run (`at`). Or
//   "level": no row carries on, each starts on the same note (`level()`). Or
//   "fourths": each row a fourth over the one under it (five semitones on
//   the piano, three notes of the key), so one shape is one chord anywhere.
// - **the halves** (`#kbd-halves`, synthlab.halves): the left hand's keys
//   (Q–T, A–G, Z–B) and the right hand's (the rest of each letter row) each
//   play a choice of their own — "rows" (what the panel's rows say), "drums",
//   any surface a row can have, or nothing — at an octave of their own; ⇄
//   swaps them. A half is a run of its own, bottom-up, each row as wide as
//   it is (the right hand's have five, six and seven keys), so no key plays
//   what another of its hand does. The drums keep one place on either side:
//   Z X C V B are N M , . /, A–G are H–;, Q–T are Y–P (' [ ] three more).
//   Both "rows" at no octave of their own: the whole keyboard, as it always was.
//   chords.js plays them (`strip`, `plays`, `octave`, `side`); the number
//   row stays whole, with the half that plays the rows. The drums are the
//   current beat's, `/drum/<voice>/hit.wav`, what a pad plays: kick snare
//   hat ohat clap / kick snare rim tom tom2 (tom3) / tom4 tom5 ride crash
//   crash2 (splash china) — an electronic kit's further rows play its
//   stand-ins.
//   With two hands (hands.js) the keyboard is always in halves, and a half's
//   sound swaps with the rest of it.
// Either one on, the classic two-row piano (Q + A both "piano", piano.js's)
// gives way: its piano rows are one chromatic run like any surface.
// The hits are fetched once a half is on the drums and again after an edit that
// can move the kit (a non-GET request to a drums / kit / beat / generator /
// project / undo … path — not a synth's knob; the old ones play until the
// new land), played dry into the master like the finger drums. They are
// heard and ⏺ Rec's audio holds them; a take's editable loop holds notes,
// not these hits. The gate is the keys' own (piano.js `typing`: typing
// off, a field, Perform's pads, the Song's armed finger drums) — and Ctrl /
// Alt / Meta with a key stay the browser's. Window capture, loaded before
// chords.js (base.html) so its rows never hear a drum key.
// 75 -> 106: each half its own choice and octave, and the swap (it was the
// right half alone, synth or drums).
// 106 -> 109: which sound a half plays.
// 109 -> 110: the order "level".
// 110 -> 114: the number row's half when both have a choice, a key's drum (keysetup.js).
// 114 -> 115: the order "fourths".
// Budget: <= 115 code lines.

(() => {
  "use strict";
  const S = (window.synthlab ??= {});
  const ORDER = "synthlab.rowOrder", HALVES = "synthlab.halves";
  let order = localStorage.getItem(ORDER) || "straight";
  const snake = () => order === "snake";
  // (synthlab.rowSplit "drums": the older choice, the right half on the drums)
  // (sound: which of the two hands' it plays, hands.js: 0 the loop's, 1 the second)
  const whole = (sound) => ({ plays: "rows", oct: 0, sound });
  const halves = { left: whole(0), right: { ...whole(1), plays: localStorage.getItem("synthlab.rowSplit") === "drums" ? "drums" : "rows" } };
  try {
    const kept = JSON.parse(localStorage.getItem(HALVES) || "{}");
    for (const h of ["left", "right"]) Object.assign(halves[h], kept[h]);
  } catch { /* not ours: the whole keyboard */ }
  const rowsLayout = () => (S.letters?.get?.() ?? "rows") === "rows";
  const own = (h) => halves[h].plays !== "rows";
  const split = () => rowsLayout() && (!!S.hands?.on() || ["left", "right"].some((h) => own(h) || halves[h].oct !== 0));
  const WIDE = 5; // where a row is cut: the left hand's keys, Q–T, A–G, Z–B
  const DRUMS = {
    KeyZ: "kick", KeyX: "snare", KeyC: "hat", KeyV: "ohat", KeyB: "clap",
    KeyA: "kick", KeyS: "snare", KeyD: "rim", KeyF: "tom", KeyG: "tom2",
    KeyQ: "tom4", KeyW: "tom5", KeyE: "ride", KeyR: "crash", KeyT: "crash2",
    KeyN: "kick", KeyM: "snare", Comma: "hat", Period: "ohat", Slash: "clap",
    KeyH: "kick", KeyJ: "snare", KeyK: "rim", KeyL: "tom", Semicolon: "tom2", Quote: "tom3",
    KeyY: "tom4", KeyU: "tom5", KeyI: "ride", KeyO: "crash", KeyP: "crash2", BracketLeft: "splash", BracketRight: "china",
  };
  const halfOf = (code) => (/^(Key[QWERTASDFGZXCVB]|Digit[1-5])$/.test(code) ? "left" : "right");
  const drums = () => split() && (halves.left.plays === "drums" || halves.right.plays === "drums");
  // chords.js's strips: "home" (a row whole), "home:left" / "home:right" (its halves)
  const cut = (s) => s.split(":")[1];
  // a whole row (the number row) goes with the half that plays the rows, else the one that plays what it does
  const mate = (s) => (!own("left") ? "left" : !own("right") ? "right" : ["left", "right"].find((h) => halves[h].plays === S.rowPlays(s)) || "");
  S.keyOrder = {
    snake: () => snake() && rowsLayout(),
    fourths: () => order === "fourths" && rowsLayout(),
    level: () => order === "level" && rowsLayout(),
    split,
    on: () => ((snake() || order === "fourths") && rowsLayout()) || split(),
    own: (s) => !!cut(s) && own(cut(s)),
    plays: (s) => (cut(s) && own(cut(s)) ? halves[cut(s)].plays : S.rowPlays(s.split(":")[0])),
    octave: (s) => (rowsLayout() ? halves[cut(s) || mate(s) || "right"].oct : 0),
    side: (s) => cut(s) || (split() ? mate(s) : ""),
    strip(s, row) {
      const from = cut(s) === "right" ? WIDE : 0, to = cut(s) === "left" ? WIDE : undefined;
      const codes = row.codes.slice(from, to);
      return { codes, caps: row.caps.slice(from, to), wide: codes.length };
    },
    drumOf: (code) => (split() && halves[halfOf(code)].plays === "drums" && DRUMS[code]) || null,
    halfOf, sound: (h) => halves[h].sound, swap, // hands.js
    halves: () => (split() ? [halves.left.plays, halves.right.plays] : null), // keysbar.js's strip
  };

  // ---- the drums -------------------------------------------------------
  const bufs = new Map(); // voice -> AudioBuffer
  let rev = 0, again = 0, coming = 0; // coming: this set's fetches still out
  function load() {
    if (!drums() || !S.fetchBuffer) return;
    S.ensureCtx?.();
    const r = ++rev, ts = Date.now();
    const voices = new Set(Object.values(DRUMS));
    coming = voices.size;
    for (const v of voices) {
      S.fetchBuffer(`/drum/${v}/hit.wav?r=${ts}-${r}`).then((b) => { if (r === rev) bufs.set(v, b); }).catch(() => {}).finally(() => { if (r === rev) coming--; });
    }
  }
  const loadSoon = () => { clearTimeout(again); again = setTimeout(load, 200); };
  function hit(voice) {
    const b = bufs.get(voice), c = S.getCtx?.();
    if (!b || !c) { if (!coming) load(); return; } // (a press while they load never starts them over)
    if (c.state !== "running") c.resume();
    const src = c.createBufferSource(), g = c.createGain();
    src.buffer = b; g.gain.value = 0.85;
    src.connect(g).connect(S.getPlayed()); // (a take hears it)
    src.start();
    document.dispatchEvent(new CustomEvent("drum-hit", { detail: { voice } })); // its pad lights (strike.js)
    S.flight?.mark?.(`drum ${voice}`);
  }
  window.addEventListener("keydown", (e) => {
    if (!split() || !(e.code in DRUMS) || halves[halfOf(e.code)].plays !== "drums" || e.ctrlKey || e.metaKey || e.altKey || !document.getElementById("piano") || !S.typing?.(e)) return;
    e.preventDefault(); e.stopImmediatePropagation(); // before chords.js's rows and piano.js's letters
    if (!e.repeat) hit(DRUMS[e.code]);
  }, true);
  // an edit that can move the kit (a drum/kit/preset/slot/clip/undo post or preview-ready): refetch
  const KIT_POSTS = /drum|kit|beat|gen|project|bank|undo|redo|reset|revert|preset|slot|clip|loop|fx/;
  document.addEventListener("htmx:after:request", (e) => {
    const rq = e.detail?.ctx?.request;
    if (!drums() || (rq?.method || "GET").toUpperCase() === "GET" || !KIT_POSTS.test(rq?.action || "")) return;
    loadSoon();
  });
  document.addEventListener("preview-ready", () => { if (drums()) loadSoon(); });

  // ---- the panel's choices -------------------------------------------------
  function sync() {
    document.querySelectorAll("#kbd-order [data-roworder]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.roworder === order)));
    document.querySelectorAll("#kbd-halves select").forEach((s) => { s.value = String(halves[s.dataset.half][s.dataset.set]); });
  }
  function moved() {
    localStorage.setItem(HALVES, JSON.stringify(halves));
    sync(); load();
    document.dispatchEvent(new Event("key-order")); // chords.js relabels the keys; keysbar.js redraws its strip
  }
  function swap() { [halves.left, halves.right] = [halves.right, halves.left]; moved(); }
  document.addEventListener("change", (e) => {
    const s = e.target.closest?.("#kbd-halves select");
    if (!s) return;
    halves[s.dataset.half][s.dataset.set] = s.dataset.set === "oct" ? Number(s.value) : s.value;
    moved();
  });
  document.addEventListener("click", (e) => {
    const o = e.target.closest?.("#kbd-order [data-roworder]");
    if (e.target.closest?.("#kbd-swap, [data-hands-swap]")) return swap();
    if (!o) return;
    order = o.dataset.roworder; localStorage.setItem(ORDER, order);
    moved();
  });
  let lastView = document.getElementById("view")?.dataset.view || "";
  document.addEventListener("DOMContentLoaded", () => { sync(); load(); });
  document.addEventListener("htmx:after:settle", () => {
    sync();
    const v = document.getElementById("view")?.dataset.view || "";
    if (v !== lastView) { lastView = v; load(); }
  });
})();
