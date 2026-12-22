// synthlab/studio/static/keyorder.js
// The typing rows' order and split (the rows layout only — letters and
// columns are their own). Two choices in the rows' panel, per browser:
// - **order** (`#kbd-order`, synthlab.rowOrder): "straight" — every row
//   left to right, as it always was — or "snake": rows that carry on from
//   each other (the same surface, ranked bottom-up: Z, A, Q, 1) turn back
//   every other row, so the run goes Z → /, then ' → A, then Q → ], each
//   row starting above where the one below it ended. chords.js asks
//   `snake()` where it turns a key into its place in the run (`at`).
// - **right half** (`#kbd-split`, synthlab.rowSplit): "synth" — the whole
//   row is the row's — or "drums": the left half of each letter row (Q–T,
//   A–G, Z–B) is the row's, in either order, carrying on from half to half
//   (chords.js reads `codes()` for a row's keys), and the right half plays
//   the kit — the current beat's drums, `/drum/<voice>/hit.wav`, what a
//   pad plays — bottom-up as the rows run: N M , . / kick snare hat ohat
//   clap; H J K L ; ' kick snare rim tom tom2 tom3; Y U I O P [ ] tom4
//   tom5 ride crash crash2 splash china (an electronic kit's further rows
//   play its stand-ins). The number row stays whole.
// Either one on, the classic two-row piano (Q + A both "piano", piano.js's)
// gives way: its piano rows are one chromatic run like any surface.
// The hits are fetched once the split is on and again after an edit that
// can move the kit (a non-GET request to a drums / kit / beat / generator /
// project / undo … path — not a synth's knob; the old ones play until the
// new land), played dry into the master like the finger drums. They are
// heard and ⏺ Rec's audio holds them; a take's editable loop holds notes,
// not these hits. The gate is the keys' own (piano.js `typing`: typing
// off, a field, Perform's pads, the Song's armed finger drums) — and Ctrl /
// Alt / Meta with a key stay the browser's. Window capture, loaded before
// chords.js (base.html) so its rows never hear a right-half key.
// Budget: <= 75 code lines.

(() => {
  "use strict";
  const S = (window.synthlab ??= {});
  const ORDER = "synthlab.rowOrder", SPLIT = "synthlab.rowSplit";
  let snake = localStorage.getItem(ORDER) === "snake", split = localStorage.getItem(SPLIT) === "drums";
  const rowsLayout = () => (S.letters?.get?.() ?? "rows") === "rows";
  const LEFT = { top: 5, home: 5, low: 5 }; // Q–T, A–G, Z–B: the left hand's keys
  const DRUMS = {
    KeyN: "kick", KeyM: "snare", Comma: "hat", Period: "ohat", Slash: "clap",
    KeyH: "kick", KeyJ: "snare", KeyK: "rim", KeyL: "tom", Semicolon: "tom2", Quote: "tom3",
    KeyY: "tom4", KeyU: "tom5", KeyI: "ride", KeyO: "crash", KeyP: "crash2", BracketLeft: "splash", BracketRight: "china",
  };
  S.keyOrder = {
    snake: () => snake && rowsLayout(),
    split: () => split && rowsLayout(),
    on: () => (snake || split) && rowsLayout(),
    // a row's keys as chords.js plays them: its left half while split
    codes: (r, row) => (split && rowsLayout() && LEFT[r] ? { codes: row.codes.slice(0, LEFT[r]), caps: row.caps.slice(0, LEFT[r]) } : row),
    drums: DRUMS,
  };

  // ---- the drum half -------------------------------------------------------
  const bufs = new Map(); // voice -> AudioBuffer
  let rev = 0, again = 0;
  function load() {
    if (!split || !S.fetchBuffer) return;
    S.ensureCtx?.();
    const r = ++rev, ts = Date.now();
    for (const v of new Set(Object.values(DRUMS))) {
      S.fetchBuffer(`/drum/${v}/hit.wav?r=${ts}-${r}`).then((b) => { if (r === rev) bufs.set(v, b); }).catch(() => {});
    }
  }
  const loadSoon = () => { clearTimeout(again); again = setTimeout(load, 200); };
  function hit(voice) {
    const b = bufs.get(voice), c = S.getCtx?.();
    if (!b || !c) { if (!bufs.size) load(); return; }
    if (c.state !== "running") c.resume();
    const src = c.createBufferSource(), g = c.createGain();
    src.buffer = b; g.gain.value = 0.85;
    src.connect(g).connect(S.getMaster());
    src.start();
    document.dispatchEvent(new CustomEvent("drum-hit", { detail: { voice } })); // its pad lights (strike.js)
    S.flight?.mark?.(`drum ${voice}`);
  }
  window.addEventListener("keydown", (e) => {
    if (!S.keyOrder.split() || !(e.code in DRUMS) || e.ctrlKey || e.metaKey || e.altKey || !document.getElementById("piano") || !S.typing?.(e)) return;
    e.preventDefault(); e.stopImmediatePropagation(); // before chords.js's rows and piano.js's letters
    if (!e.repeat) hit(DRUMS[e.code]);
  }, true);
  // an edit that can move the kit (a drum/kit/preset/slot/clip/undo post or preview-ready): refetch
  const KIT_POSTS = /drum|kit|beat|gen|project|bank|undo|redo|reset|revert|preset|slot|clip|loop|fx/;
  document.addEventListener("htmx:after:request", (e) => {
    const rq = e.detail?.ctx?.request;
    if (!split || (rq?.method || "GET").toUpperCase() === "GET" || !KIT_POSTS.test(rq?.action || "")) return;
    loadSoon();
  });
  document.addEventListener("preview-ready", () => { if (split) loadSoon(); });

  // ---- the panel's two choices ---------------------------------------------
  function sync() {
    document.querySelectorAll("#kbd-order [data-roworder]").forEach((b) => b.setAttribute("aria-pressed", String((b.dataset.roworder === "snake") === snake)));
    document.querySelectorAll("#kbd-split [data-rowsplit]").forEach((b) => b.setAttribute("aria-pressed", String((b.dataset.rowsplit === "drums") === split)));
    document.documentElement.toggleAttribute("data-row-split", split);
  }
  document.addEventListener("click", (e) => {
    const o = e.target.closest?.("#kbd-order [data-roworder]"), s = e.target.closest?.("#kbd-split [data-rowsplit]");
    if (!o && !s) return;
    if (o) { snake = o.dataset.roworder === "snake"; localStorage.setItem(ORDER, snake ? "snake" : "straight"); }
    if (s) { split = s.dataset.rowsplit === "drums"; localStorage.setItem(SPLIT, split ? "drums" : "synth"); if (split) load(); }
    sync();
    document.dispatchEvent(new Event("key-order")); // chords.js relabels the keys; keysbar.js redraws its strip
  });
  let lastView = document.getElementById("view")?.dataset.view || "";
  document.addEventListener("DOMContentLoaded", () => { sync(); load(); });
  document.addEventListener("htmx:after:settle", () => {
    sync();
    const v = document.getElementById("view")?.dataset.view || "";
    if (v !== lastView) { lastView = v; if (split) load(); }
  });
})();
