// synthlab/studio/static/keysbar.js
// The keyboard dock's toolbar, as a face: notes vs chords plain to see,
// and changed in few clicks. Nothing
// here plays a note or keeps a setting: chords.js owns "each key plays"
// (`synthlab.plays`, its Play segments) and the typing rows, rowsounds.js
// the rows' layers, piano.js the keys. This file:
//   - ` toggles a note / the last chord the keys played (localStorage
//     synthlab.playsChord), Alt+` steps the chord (triad, 7th, 9th, power,
//     octave) — never from a field; a toast says so while the dock is
//     folded (the segments unseen);
//   - shows what the keys play: in chord mode each key a chord in key is
//     built on carries its degree (`data-deg`, "vi": style.css draws it);
//     the pointer on a key lights the keys of its chord faintly (`.tone`;
//     a note: that key alone) and the read-out beside the keys (#kbd-now)
//     names it — "Am7", "vi" — bright while a chord sounds (chords.js's
//     chord-on / chord-off: a key, a typing row, MIDI, a pad);
//   - says what each typing row plays at a glance: the QWERTY group's strip
//     (#kr-strip, "1 chords · Q piano · A piano · Z —"; rows side by side
//     that play the same share a chip, "1 Q A Z chords", and a long name is
//     its short form, "harm", so the toolbar stays one row at 1920 px) and,
//     with rows → sounds on, each row's layer (the keys and MIDI play the
//     edited one);
//     the rows' panel reads Play's choice back on its Keys & MIDI row;
//   - a chord of the letters layout (letters.js) by the name it carries;
//   - a single note by its name and octave, "D4" (piano.js's key-note: a
//     typed key, a key, MIDI, a column's home row — a note above the keys
//     drawn named too), while it sounds — not just "note";
//   - the dock as the page frame's (base.html, every page): its
//     height is --keys-h on <html>, which a window-high view leaves it, and
//     on Synths it stands where its grid area was (#keys-slot: the strip's
//     column to the cockpit's edge, --keys-l / --keys-r); folded, #kbd-sum
//     says what the keys play (the sounding chord or note, else Play's
//     choice · the layout · the octave).
// Budget: <= 134 code lines (-> 134: the further chord rows' short names; -> 133: `fit`, as many keys as the dock is wide; -> 122: the halves' own choices in the strip; 90 -> 110: a note's name, the
// folded dock's summary, the frame's measure; -> 116: a
// response's settles answered once a frame, the strip and the measure
// written only when they changed; -> 120: live --top-h measure of .topdock
// across 2× scope height and wrapped status bars).

(() => {
  "use strict";
  const S = window.synthlab, $ = (id) => document.getElementById(id);
  const P = () => S.plays, LAST = "synthlab.playsChord";
  const pc = (m) => ((m % 12) + 12) % 12;
  const noteName = (m) => `${S.keys.NOTE_NAMES[pc(m)]}${Math.floor(m / 12) - 1}`;
  const chordMode = () => !!P() && P().get() !== "note";

  // ---- the shortcuts: ` note / chord, Alt+` the next chord ---------------------
  document.addEventListener("keydown", (e) => {
    if (e.code !== "Backquote" || e.ctrlKey || e.metaKey || e.repeat || !P() || !$("kbd-plays") || S.keysBlocked?.(e.target)) return;
    e.preventDefault();
    const now = P().get(), chords = P().list().filter((v) => v !== "note");
    const l = localStorage.getItem(LAST), last = chords.includes(l) || l?.startsWith("q:") ? l : chords[0]; // (q: a chord type from the menu)
    P().set(now === "note" ? last : e.altKey ? chords[(chords.indexOf(now) + 1) % chords.length] : "note");
    const on = document.querySelector('#kbd-plays [aria-pressed="true"]');
    if (on && !on.checkVisibility()) S.toast?.(`${on.dataset.cmd} (\` note / chord, Alt+\` the next chord)`);
  });

  // ---- the keys show what they play ------------------------------------------
  // each key its chord's degree (a key that plays its neighbour's, richer, says none)
  function degrees() {
    for (const k of document.querySelectorAll(".pkey")) {
      const c = S.piano && P()?.degree(S.piano.midiOf(k));
      if (c && !c.rich) k.dataset.deg = c.roman;
      else delete k.dataset.deg;
    }
  }
  // as many whole octaves as the strip has room for at a playable width, all
  // 88 keys when they fit, and always the one typing starts on and the next
  const WHITE = { fine: 20, coarse: 36 };
  function fit() {
    const box = $("piano"), w = box?.clientWidth;
    if (!w) return;
    const n = Math.floor(w / WHITE[matchMedia("(pointer: coarse)").matches ? "coarse" : "fine"]), all = n >= 52, shown = Math.max(1, Math.min(7, Math.floor(n / 7)));
    const o = S.piano?.octave() ?? 4, lo = Math.max(1, Math.min(8 - shown, o - Math.max(0, Math.ceil((shown - 2) / 2))));
    for (const el of box.children) { const i = Number(el.dataset.oct), hide = !all && (i < lo || i >= lo + shown); if (el.hidden !== hide) el.hidden = hide; }
    box.dataset.fit = all ? "88" : String(shown);
  }
  document.addEventListener("octave-changed", fit);
  document.addEventListener("DOMContentLoaded", () => { if ($("piano")) new ResizeObserver(fit).observe($("piano")); });
  // the key under the pointer: the keys of what it plays, faintly lit
  let hov = null, hovC = null;
  const held = new Map(); // a sounding chord's id -> { name, roman }
  function light(el) {
    document.querySelectorAll(".pkey.tone").forEach((k) => k.classList.remove("tone"));
    if (!el || !S.piano) return null;
    const m = S.piano.midiOf(el), c = chordMode() ? P().chordOf(m) : { notes: [m], name: noteName(m) };
    const keys = new Map([...document.querySelectorAll(".pkey")].map((k) => [S.piano.midiOf(k), k]));
    c.notes.forEach((n) => keys.get(n)?.classList.add("tone"));
    return c;
  }
  const notes = new Map(); // a sounding voice's token -> its midi (piano.js key-note)
  function show() {
    const out = $("kbd-now");
    if (!out) return;
    const n = [...notes.values()].pop(), h = [...held.values()].pop() || (n !== undefined ? { name: noteName(n) } : null);
    const c = h || hovC, on = document.querySelector('#kbd-plays [aria-pressed="true"]'), rest = on?.textContent.trim() || P()?.get().replace(/^q:$/, "maj").replace(/^q:/, "") || "note";
    out.dataset.state = h ? "held" : hovC ? "hover" : "rest";
    out.value = c?.name || rest;
    if (on && $("kr-keys")) $("kr-keys").textContent = `${on.dataset.cmd.replace(/^.*: /, "")} (Play)`; // the rows' panel: the keys & MIDI row
    $("kbd-now-deg").textContent = c?.roman || "";
    const sum = $("kbd-sum"); // the folded dock: what sounds, else Play · the layout · the octave
    if (sum) sum.value = `${h?.name || rest} · ${document.documentElement.dataset.keylayout || "rows"} · C${S.piano?.octave() ?? 4}`;
  }
  document.addEventListener("key-note", (e) => { const { tok, midi } = e.detail; if (midi === undefined ? notes.delete(tok) : notes.set(tok, midi)) show(); });
  for (const ev of ["octave-changed", "layout-changed"]) document.addEventListener(ev, show);
  document.addEventListener("octave-changed", () => degrees()); // (a five-tone key's run starts at the dock's C)
  document.addEventListener("pointerover", (e) => {
    const k = e.target.closest?.(".pkey") || null;
    if (k === hov) return;
    hov = k; hovC = light(k); show();
  });
  // a chord sounding: its name in key, else its notes (a pad of the chord chart)
  function named(notes) {
    const key = (ns) => [...new Set(ns.map(pc))].sort().join(), c = notes.map((n) => P()?.chordOf(n, true)).find((x) => x?.name && key(x.notes) === key(notes)); // (any note its root: an inversion)
    return c || { name: notes.map((n) => S.keys.NOTE_NAMES[pc(n)]).join(" ") };
  }
  // (a letters-layout chord names itself, "Dm7": its degree too when the key has it)
  function heldName({ notes, name }) { const c = named(notes); return !name || c.name === name ? c : { name }; }
  // (the keys arp's chord, arp.js: what it plays and its mode, "Am ↑" — a single note too)
  function arpName(d) { const c = d.notes.length > 1 ? heldName(d) : { name: noteName(d.notes[0]) }; return { ...c, name: `${c.name} ${d.arp}` }; }
  document.addEventListener("chord-on", (e) => { if (e.detail.notes.length > 1 || e.detail.arp) { held.delete(e.detail.id); held.set(e.detail.id, e.detail.arp ? arpName(e.detail) : heldName(e.detail)); show(); } });
  document.addEventListener("chord-off", (e) => { if (held.delete(e.detail.id)) show(); });
  document.addEventListener("plays-changed", (e) => {
    if (e.detail.plays !== "note") localStorage.setItem(LAST, e.detail.plays);
    degrees(); hovC = light(hov); show();
  });

  // ---- the typing rows at a glance ---------------------------------------------
  const ROWS = { num: "1", top: "Q", home: "A", low: "Z" };
  const SHORT = { "deg:7th": "7ths", "deg:9th": "9ths", "deg:power": "power", "deg:sus2": "sus2", "deg:sus4": "sus4", "deg:6th": "6ths", "deg:add9": "add9", "deg:quartal": "4ths",
    "deg:borrowed": "borrow", "deg:secondary": "V7/", "deg:tritone": "♭II7/", "deg:passing": "dim/", "run:penta": "penta", "run:blues": "blues", "run:bass": "bass", harmonics: "harm", extended: "ext", altered: "alt", seventh: "7th", major: "maj", minor: "min" }; // (the panel says them whole)
  function strip() {
    const box = $("kr-strip");
    if (!box) return;
    const by = S.rowsBy?.(), row = (r, kind) => document.querySelector(`#kbd-rows select[name="${kind}-${r}"]`)?.value;
    // rows side by side that play the same (and, rows → sounds, the same
    // layer) share one chip — "1 Q A Z chords", not "chords" four times: the
    // toolbar stays one row at 1920 px
    const chips = [];
    const halves = S.keyOrder?.halves(); // the keyboard in halves (keyorder.js): what each plays, "◧ notes ◨ drums"
    for (const [r, cap] of Object.entries(ROWS)) {
      if (halves && r !== "num" && !halves.includes("rows")) continue; // (no half plays the letter rows' choices)
      const what = row(r, "row") || "off", lane = by && what !== "off" ? row(r, "lane") : "", last = chips.at(-1);
      if (last?.what === what && last.lane === lane) { last.caps.push(cap); continue; }
      chips.push({ what, lane, caps: [cap] });
    }
    // the order and the halves (keyorder.js), when on, after the rows (a half that plays the rows says nothing)
    const order = [S.keyOrder?.snake() && "⇄", S.keyOrder?.level() && "=", S.keyOrder?.fourths() && "▦", ...(halves || []).map((h, i) => h !== "rows" && `${"◧◨"[i]} ${h === "off" ? "—" : SHORT[h] || h}`)].filter(Boolean);
    const sig = JSON.stringify([chips, order]);
    if (box.dataset.sig === sig) return; // the same rows: nothing to redraw
    box.dataset.sig = sig;
    box.replaceChildren(...chips.map(({ what, lane, caps }) => {
      const chip = document.createElement("span");
      for (const cap of caps) chip.appendChild(document.createElement("kbd")).textContent = cap;
      chip.append(what === "off" ? "—" : SHORT[what] || what);
      if (lane) Object.assign(chip.appendChild(document.createElement("small")), { className: "kr-layer", textContent: `L${lane}` });
      return chip;
    }), ...order.map((o) => Object.assign(document.createElement("span"), { className: "kr-order", textContent: o })));
  }
  document.addEventListener("change", (e) => { if (e.target.closest?.("#kbd-rows")) strip(); });
  for (const t of ["rows-by", "key-order", "layout-changed"]) document.addEventListener(t, strip);
  const all = () => { degrees(); strip(); show(); };
  // every settle of a response (one per OOB region) once, in the next frame.
  // The measure is not made there: after a swap it forced the whole page's
  // layout inside the frame's script (166 ms on a slow window). Watched
  // afresh, the observer answers once the browser has laid the page out
  // itself, when reading it is free
  let queued = 0;
  const soon = () => { queued ||= requestAnimationFrame(() => { queued = 0; all(); watch(true); }); };
  document.addEventListener("DOMContentLoaded", () => { all(); measure().forEach((x) => put(...x)); watch(); });
  document.addEventListener("htmx:after:settle", soon); // a view swap, a key change (the chord bar's region)

  // ---- the page frame's dock: its height, and on Synths its place -------------
  // (measured, never guessed: the dock wraps, folds, grows a Loops strip; the
  // slot follows the sounds rack's splitter and the pinned clip drawer. A
  // resize is answered on the next frame, so a measure never loops)
  const root = document.documentElement;
  // read as the observer answers (nothing is dirty then), written in the next frame
  const sized = new ResizeObserver(() => { const w = measure(); requestAnimationFrame(() => { w.forEach((x) => put(...x)); watch(); }); });
  let watched = [];
  function watch(again) {
    const now = [$("keys-dock"), $("keys-slot"), document.querySelector(".topdock"), document.body].filter(Boolean);
    if (!again && now.length === watched.length && now.every((el, i) => el === watched[i])) return;
    sized.disconnect(); now.forEach((el) => sized.observe(el)); watched = now;
  }
  const put = (el, k, v) => { if (el.style.getPropertyValue(k) !== v) el.style.setProperty(k, v); }; // only what moved
  function measure() { // [element, property, value], every read before any write
    const dock = $("keys-dock"), slot = $("keys-slot"), top = document.querySelector(".topdock"), head = dock?.querySelector(":scope > .kbd-head"), out = [];
    if (top && !root.hasAttribute("data-embed") && top.offsetHeight) out.push([root, "--top-h", `${top.offsetHeight}px`]);
    if (!dock) return out;
    if (head && !dock.classList.contains("folded")) out.push([dock, "--kbd-head-w", `${head.offsetWidth + 10}px`]);
    out.push([root, "--keys-h", `${dock.offsetHeight}px`]);
    const b = slot?.offsetParent ? slot.getBoundingClientRect() : null, cs = getComputedStyle(document.body);
    const body = document.body.getBoundingClientRect(), l = body.left + parseFloat(cs.paddingLeft), r = body.right - parseFloat(cs.paddingRight);
    // the sounds list beside the dock, not over it, runs to the window's foot
    const side = $("sound-dock")?.getBoundingClientRect(), beside = !!b && !!side && side.width > 0 && side.right <= b.left + 1;
    out.push([root, "--side-keys-h", beside ? "0px" : `${dock.offsetHeight}px`], [root, "--side-foot", beside ? `${-dock.offsetHeight}px` : "0px"]);
    out.push([dock, "--keys-l", b ? `${Math.max(0, Math.round(b.left - l))}px` : "0px"], [dock, "--keys-r", b ? `${Math.max(0, Math.round(r - b.right))}px` : "0px"]);
    return out;
  }
})();
