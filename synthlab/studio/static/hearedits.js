// synthlab/studio/static/hearedits.js
// Hear edits: an edit made while nothing plays sounds once, so the ear
// follows the hand (frontend.md, "Hear edits").
//   - The SOUND changed: a knob let go, a waveform picked, a macro, an undo,
//     a sound loaded, a layer chosen. One short note, on the key you last
//     played (C4 until then), once piano.js holds the new patch
//     (`patch-loaded`): one hook for every control, so none is listed here.
//   - A STEP placed: a drum step its drum, a note its pitch (a click, a
//     painted stroke, a stamp / paste / move of the roll's tools: `roll-sel`).
//   - The KIT changed: the drum whose knob or preset it was.
// Quiet while anything plays or records, while a key is held (you hear the
// edit under it already), and for a change no hand made: an edit on another
// page, a page turned. A drag sounds when it is let go, never on the way.
// The note is loopVoice's (piano.js): no take, no capture, no sustain, no
// arp hears it. It says itself as `key-note`, so it lights like any note.
// The switch is in the dock's head (`#hear-edits`), on by default, kept per
// browser (synthlab.hearedits). An embedded page asks its parent too.
// Budget: <= 125 code lines.
(() => {
  "use strict";
  const S = (window.synthlab ??= {}), KEY = "synthlab.hearedits";
  let on = true;
  try { on = localStorage.getItem(KEY) !== "0"; } catch { /* private mode: on */ }

  // ---- when to keep quiet -----------------------------------------------------
  const held = new Set(); // the keys sounding: their tokens
  const sounding = (T, doc) => !!(T?.isPlaying?.() || T?.songClock?.()?.playing || T?.looperClock?.() || T?.songTake?.()
    || T?.transport?.list().some((e) => e.state === "playing")
    || doc.querySelector('.btn-rec:is([aria-pressed="true"], [data-state="on"])')
    || doc.documentElement.dataset.keyrec || doc.documentElement.dataset.looperRec);
  const quiet = () => !on || held.size > 0 || document.hidden || sounding(S, document)
    || (window.parent !== window && document.documentElement.hasAttribute("data-embed") && sounding(window.parent.synthlab, window.parent.document));

  // ---- the hand: when it last did something, and whether it is still down -------
  let hand = -1e9, down = false, turned = -1e9, view = null;
  const now = () => performance.now();
  const byHand = () => now() - hand < 4000 && hand > turned;
  // one sound an edit: the last of a burst, and a drag's when it is let go
  let next = null, soon = 0, timer = 0;
  function due(run, wait = 40, after = 350) { // after: let go, how long the drag's last answer may still take
    next = run; soon = after;
    clearTimeout(timer);
    if (!down) timer = setTimeout(() => { const f = next; next = null; if (f && !quiet()) f(); }, wait);
  }
  document.addEventListener("pointerdown", (e) => { down = true; hand = now(); aim(e.target); }, true);
  for (const t of ["pointerup", "pointercancel"]) document.addEventListener(t, () => {
    down = false; hand = now();
    if (next) due(next, soon); // (the drag's last post may still be on its way: its answer takes over)
  }, true);
  for (const t of ["change", "keydown"]) document.addEventListener(t, (e) => { hand = now(); aim(e.target); }, true);
  document.addEventListener("htmx:after:settle", () => {
    const v = document.getElementById("view")?.dataset.view;
    if (v !== view) { view = v; turned = now(); }
  });

  // ---- a note -------------------------------------------------------------------
  let last = 60, seq = 0;
  document.addEventListener("key-note", (e) => {
    const { tok, midi, edit } = e.detail;
    if (edit) return;
    if (midi === undefined) held.delete(tok);
    else { held.add(tok); last = midi; }
  });
  const name = (m) => S.keys.NOTE_NAMES[((m % 12) + 12) % 12] + (Math.floor(m / 12) - 1);
  async function play(notes, vel = 0.85) {
    const live = await S.loopVoice?.ready();
    if (quiet()) return;
    const p = S.piano?.patch(), len = Math.min(1.2, Math.max(0.28, (Number(p?.attack) || 0) * 1.2 + 0.2));
    const at = S.getCtx().currentTime;
    for (const midi of notes) {
      const tok = `edit:${++seq}`, say = (d) => document.dispatchEvent(new CustomEvent("key-note", { detail: { tok, edit: true, ...d } }));
      if (!live || !S.loopVoice.play(tok, midi, vel, at, at + len)) S.playKey(name(midi), vel, null, { fresh: true }).catch(() => {});
      say({ midi, vel });
      setTimeout(() => say({}), len * 1000);
    }
  }
  document.addEventListener("patch-loaded", () => {
    if (byHand() && !document.activeElement?.matches?.('[name="bpm"], #kbd-bpm')) due(() => play([last]));
  });
  // a panel's slider or knob: the live voice heard it move (piano.js's live
  // mod), so its note need not wait for the server's patch
  document.addEventListener("change", (e) => {
    if (!e.target.matches?.('#patch input[type="range"][id^="p-"]') || !S.loopVoice?.live()) return;
    due(() => { hand = -1e9; play([last]); }, 30, 30);
  });

  // ---- a step ---------------------------------------------------------------------
  let rev = 0; // the kit as it now is: a new address, never the hit cached before the edit
  const drum = (voice) => S.playUrl?.(`/drum/${encodeURIComponent(voice)}/hit.wav?e=${rev}`)?.catch?.(() => {});
  const midiOf = (pitch) => {
    const m = /^([A-G]#?)(-?\d+)$/.exec(pitch || "");
    return m ? S.keys.NOTE_NAMES.indexOf(m[1]) + 12 * (Number(m[2]) + 1) : null;
  };
  function step(cell) {
    const [kind, what] = (cell.name || "").split(".");
    if (!cell.checked || quiet()) return;
    hand = -1e9; // said: what the step's own post brings back is not another edit
    if (kind === "drum") drum(what);
    else if (kind === "cell" && midiOf(what) !== null) play([midiOf(what)]);
  }
  document.addEventListener("change", (e) => { if (e.target.matches?.(".grid .cell, .drum-grid .cell, .drum-grid-8 .cell")) step(e.target); });
  document.addEventListener("step-painted", (e) => step(e.target)); // audio.js: a stroke across the grid, step by step
  document.addEventListener("roll-sel", (e) => { // a tool of the roll: the first of the notes it left (a chord whole)
    const at = (e.detail?.sel || "").replace(/^n:/, "").split(",").filter(Boolean).map((n) => n.split("@"));
    const first = Math.min(...at.map(([, s]) => Number(s)));
    together(at.filter(([, s]) => Number(s) === first).map(([p]) => p));
  });
  function together(pitches) {
    const notes = pitches.map(midiOf).filter((m) => m !== null).slice(0, 6);
    if (notes.length && byHand()) { hand = -1e9; if (!quiet()) play(notes); }
  }
  // the stamp says no `roll-sel`: what stands on its step once the grid is redrawn
  let stamped = null;
  document.addEventListener("click", (e) => {
    const c = document.documentElement.dataset.roll === "stamp" && e.target.closest?.(".grid.roll .cell[name^='cell.']");
    if (c) stamped = c.name.split(".")[2];
  }, true);
  document.addEventListener("htmx:finally:request", (e) => {
    if (stamped === null || !/\/stamp$/.test(e.detail?.ctx?.request?.action || "")) return;
    const s = stamped;
    stamped = null;
    setTimeout(() => together([...document.querySelectorAll(`.grid.roll .cell[name$=".${s}"]:checked`)].map((c) => c.name.split(".")[1])), 60);
  });

  // ---- the kit ----------------------------------------------------------------------
  let voice = null; // the drum the hand is on: its knob, its preset
  function aim(el) {
    const strip = el.closest?.(".drum-panel");
    voice = (strip && !el.closest(".hit-pad") && strip.querySelector(".hit-pad")?.dataset.voice) || null;
  }
  document.addEventListener("htmx:after:request", (e) => {
    const rq = e.detail?.ctx?.request;
    if ((rq?.method || "GET").toUpperCase() === "GET") return;
    rev++;
    if (byHand() && !down && !quiet()) S.piano?.reload(); // the keys' new sound now, not when the loop's preview lands (~150 ms on)
    const v = voice;
    if (v && byHand() && /drum|kit/.test(rq.action || "")) due(() => drum(v));
  });

  // ---- the switch ---------------------------------------------------------------------
  const dress = () => document.getElementById("hear-edits")?.setAttribute("aria-pressed", String(on));
  document.addEventListener("click", (e) => {
    if (!e.target.closest?.("#hear-edits")) return;
    on = !on;
    try { localStorage.setItem(KEY, on ? "1" : "0"); } catch { /* private mode */ }
    dress();
  });
  document.addEventListener("DOMContentLoaded", () => { view = document.getElementById("view")?.dataset.view; dress(); });
})();
