// synthlab/studio/static/keysetup.js
// The typing keys' panel (#kbd-rows), made plain: what every key plays now,
// a few whole setups, and one press back to the default. It owns no setting
// and plays no note: a state is read off the panel's own controls (chords.js,
// keyorder.js, letters.js, columns.js, rowsounds.js, hands.js, piano.js own
// one each) and a setup is put on by working them, so nothing here can
// disagree with them.
//   - `SETUPS`: each a whole state of the rows layout; its button is lit
//     while the settings are exactly it, else the words say "your own mix"
//     and "Row by row" opens with the panel;
//   - the picture (#ks-map): each key's note, chord or drum, asked of the
//     island that plays it (`rowSays`, `columns.says`, `keyOrder.drumOf`), a
//     key held lit;
//   - ↺ (#keys-default): the Piano setup and everything else that decides
//     what a key plays — Play on "note", octave 4, typing on, the layers,
//     the split point, and one sound on the keyboard (two hands keep it in
//     halves; the second hand's sound is kept). Pressed again it undoes that.
// Budget: <= 118 code lines.

(() => {
  "use strict";
  const S = window.synthlab, $ = (id) => document.getElementById(id);
  const pop = (q) => $("kbd-rows")?.querySelector(q);
  const ROWS = ["num", "top", "home", "low"], HALVES = ["left", "right"], PARTS = ["plays", "oct"];
  const all = (v) => ({ num: v, top: v, home: v, low: v }), whole = { left: { plays: "rows", oct: "0" }, right: { plays: "rows", oct: "0" } };
  const setup = (rows, order = "straight", halves = whole) => ({ layout: "rows", order, rows, halves, by: false });
  const OWN = { num: "chords", top: "piano", home: "piano", low: "off" }, QUIET = { ...OWN, num: "off" };
  const hands = (left, right, oct) => ({ left: { plays: left, oct: "0" }, right: { plays: right, oct } });
  const SETUPS = {
    piano: setup(OWN), notes: setup(all("notes")), snake: setup(all("notes"), "snake"), chords: setup(all("chords")),
    harmony: setup({ num: "deg:sus4", top: "deg:7th", home: "chords", low: "run:bass" }, "level"),
    jazz: setup({ num: "deg:secondary", top: "deg:9th", home: "deg:7th", low: "run:bass" }, "level"),
    cinema: setup({ num: "deg:sus2", top: "deg:borrowed", home: "chords", low: "run:bass" }, "level"),
    strings: setup(all("piano"), "fourths"), grid: setup(all("notes"), "fourths"),
    solo: setup(QUIET, "straight", hands("chords", "run:penta", "1")),
    split: setup(QUIET, "straight", hands("chords", "notes", "1")), drums: setup(QUIET, "straight", hands("drums", "notes", "0")),
  };
  const DEFAULT = { ...SETUPS.piano, colnum: "7", lanes: { num: "1", top: "2", home: "3", low: "4" }, split: "60", plays: "note", shape: "", octave: 4, typing: true, flip: false, hand: null };

  // ---- reading the controls, and working them --------------------------------
  const lit = (q, key) => pop(`${q}[aria-pressed="true"]`)?.dataset[key], pressed = (id) => $(id)?.getAttribute("aria-pressed") === "true";
  const each = (names, f) => Object.fromEntries(names.map((n) => [n, f(n)]));
  const half = (h, part) => pop(`[data-half="${h}"][data-set="${part}"]`), row = (kind, r) => pop(`[name="${kind}-${r}"]`);
  const now = () => ({
    layout: S.letters.get(), order: lit("[data-roworder]", "roworder"), rows: each(ROWS, (r) => row("row", r).value),
    halves: each(HALVES, (h) => each(PARTS, (p) => half(h, p).value)), by: pressed("rows-toggle"),
    colnum: lit("[data-colnum]", "colnum"), lanes: each(ROWS, (r) => row("lane", r).value), split: $("hand-split").value,
    plays: S.plays.get(), shape: S.chordKeys.get(), octave: S.piano.octave(), typing: pressed("keys-toggle"), flip: S.keyOrder.sound("left") === 1, hand: S.piano.patch()?.hand ?? null,
  });
  const same = (a, b) => Object.keys(b).every((k) => JSON.stringify(a[k]) === JSON.stringify(b[k]));
  const which = (s) => Object.keys(SETUPS).find((k) => same(s, SETUPS[k]));
  function choose(el, v) {
    if (!el || el.value === v) return;
    el.value = v; el.dispatchEvent(new Event("change", { bubbles: true }));
  }
  function put(want) {
    const s = now(), moves = (k) => k in want && !same(s, { [k]: want[k] });
    if (moves("flip")) $("kbd-swap").click(); // (first: it trades the halves' choices with their sounds)
    if (moves("layout")) pop(`[data-layout="${want.layout}"]`).click();
    if (moves("order")) pop(`[data-roworder="${want.order}"]`).click();
    for (const r of ROWS) { choose(row("row", r), want.rows[r]); if (want.lanes) choose(row("lane", r), want.lanes[r]); }
    for (const h of HALVES) for (const p of PARTS) choose(half(h, p), want.halves[h][p]);
    if (moves("by")) $("rows-toggle").click();
    if (moves("colnum")) pop(`[data-colnum="${want.colnum}"]`).click();
    if (moves("split")) choose($("hand-split"), want.split);
    if (moves("plays")) S.plays.set(want.plays);
    if (moves("shape")) S.chordKeys.set(want.shape);
    if (moves("octave")) S.piano.setOctave(want.octave);
    if (moves("typing")) $("keys-toggle").click();
    if (moves("hand")) twoHands(want.hand ?? "off");
    paint();
  }
  // (the header's own post: hands.html)
  const twoHands = (to) => htmx.ajax("POST", "/fragment/hands", { values: { to }, target: "body", swap: "innerMorph", source: $("post-from") });

  // ---- what it says ------------------------------------------------------------
  const LETTERS = "Letters: press A to G for that note. Hold Left Shift for major, Space for minor, Ctrl for a 7th, Tab for the sharp. 1 to 7 set the octave.";
  const COLUMNS = "Columns: the A row plays C D E F and on up. The key above each is its major chord, the key below its minor.";
  function words(s) {
    if (!s.typing) return "Typing is off, so these keys play nothing. Turn it on with “typing” in the toolbar.";
    const name = which(s), b = name && pop(`[data-setup="${name}"]`);
    let say = s.layout === "letters" ? LETTERS : s.layout === "columns" ? COLUMNS : b ? `${b.querySelector("b").firstChild.textContent.trim()}: ${b.querySelector("span").textContent}.` : "Your own mix: pick a setup to start again, or change it row by row.";
    if (name === "piano" && s.hand !== null) say = "Piano, in halves: with two hands on, each half runs up in semitones.";
    if (s.layout === "rows" && s.plays !== "note") say += " Play is on a chord, so each note key plays the chord on it.";
    return say;
  }
  const letter = (code) => (/^Key[A-G]$/.test(code) ? ["note", code[3] + S.piano.octave()] : /^Digit[1-7]$/.test(code) ? ["oct", `C${code[5]}`] : ["off", ""]);
  function says(code, s) {
    if (s.layout !== "rows") return s.layout === "letters" ? letter(code) : S.columns.says(code);
    const drum = S.keyOrder.drumOf(code), it = drum ? ["drum", drum] : S.rowSays(code);
    return it[0] === "off" && /^Key[ZX]$/.test(code) && !s.halves.left.plays.startsWith("off") ? ["oct", code === "KeyZ" ? "oct −" : "oct +"] : it;
  }
  let undo = null, queued = 0;
  function paint() {
    if (!$("ks-map") || !S.piano || !S.rowSays) return;
    const s = now(), name = s.layout === "rows" && which(s), home = same(s, DEFAULT), b = $("keys-default");
    if (!home) undo = null; // (changed since: the reset is no longer the last thing done)
    b.disabled = home && !undo;
    b.textContent = !home ? "↺ Reset to default" : undo ? "↶ Undo reset" : "✓ Default";
    document.querySelectorAll("[data-setup]").forEach((x) => x.setAttribute("aria-pressed", String(x.dataset.setup === name)));
    if (!$("kbd-rows").matches(":popover-open")) return; // (the rest is seen only open)
    const text = words(s);
    if ($("ks-now").textContent !== text) $("ks-now").textContent = text;
    $("ks-map").toggleAttribute("data-off", !s.typing);
    $("ks-map").toggleAttribute("data-halves", !!S.keyOrder.halves());
    for (const k of $("ks-map").querySelectorAll(".ks-key")) { const [kind, what] = says(k.dataset.code, s); k.dataset.kind = kind; k.lastElementChild.textContent = what; }
  }
  const soon = () => { queued ||= requestAnimationFrame(() => { queued = 0; paint(); }); };
  document.addEventListener("click", (e) => {
    const b = e.target.closest?.("[data-setup]");
    if (b) return put(SETUPS[b.dataset.setup]);
    if (e.target.closest?.("#ks-one")) return void twoHands("off");
    if (!e.target.closest?.("#keys-default")) return void (e.target.closest?.("#keys-toggle, #kbd-rows") && soon());
    const back = undo, was = now();
    put(back || DEFAULT);
    undo = back ? null : was; paint();
  });
  document.addEventListener("toggle", (e) => {
    if (e.target.id !== "kbd-rows" || e.newState !== "open") return;
    const s = now();
    if (s.layout === "rows" && !which(s)) $("ks-more").open = true; // a mix of your own: what it is made of
    paint();
  }, true);
  for (const t of ["change", "rows-by", "key-order", "layout-changed", "octave-changed", "plays-changed", "htmx:after:settle", "DOMContentLoaded"]) document.addEventListener(t, soon);
  for (const t of ["keydown", "keyup"]) window.addEventListener(t, (e) => pop(`.ks-key[data-code="${CSS.escape(e.code || "-")}"]`)?.classList.toggle("down", t === "keydown"), true);
})();
