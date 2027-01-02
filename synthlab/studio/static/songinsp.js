// synthlab/studio/static/songinsp.js
// The Song page's inspector and what its timeline shows (song_insp.html,
// song.md "The inspector"). Every one of these is an attribute on #view the
// style sheets read, kept here because a refresh of the whole view takes
// them off:
//   data-insp    the tab: pattern | sound | fx | mix (songlive.js plays a
//                track live while its Sound or FX is the one)
//   data-pane    what the tab shows: the drawer, the sound dock, the strip
//   data-show    the timeline's optional rows, energy chords auto, and `compact` lanes
//   data-side    "off": the browser is folded away
// - A tab that needs something opened asks for it: Sound and FX the track's
//   page in the dock, Pattern the block of the selected section.
// - A track's name opens the inspector on that track (`data-insp-open`,
//   `data-insp-to` the tab); whatever else opens the sound dock lands on
//   Sound, a double-click on a block on Pattern (songfocus.js fills the
//   page with it).
// - A take double-clicked, or "Edit this take…" in its menu, is the one the
//   Takes tab edits.
// - B, A, C and K on the timeline: browser, automation, compact lanes, keyboard. A letter
//   anywhere else is a note.
// - A track's ∿ shows its automation alone; "automate…" adds the picked
//   parameter in the selected section.
// 118 -> 132: a name opens where its track plays; takes open here.
// Budget: <= 132 code lines.
(() => {
  "use strict";
  const S = (window.synthlab ??= {}), $ = (id) => document.getElementById(id);
  if (window.top !== window) return;
  const view = () => { const v = $("view"); return v?.dataset.view === "song" ? v : null; };
  const store = (k, v) => { try { return v === undefined ? localStorage.getItem(k) : localStorage.setItem(k, v); } catch { return null; } };
  const words = (k, d) => new Set((store(k) ?? d).split(" ").filter(Boolean));
  const show = words("synthlab.songShow", "chords"), lanes = new Set();
  let side = store("synthlab.songSide") !== "off", tab = "pattern", asked = "", told = "";

  const drawer = () => { const d = $("song-drawer"); return d && !d.hidden ? d : null; };
  const dock = () => { const d = $("song-dock"); return d && !d.hidden ? d : null; };
  const insp = () => { const i = $("song-insp"); return i && !i.hidden ? i : null; };
  const part = () => (tab === "sound" || tab === "fx" ? tab : "sound");
  const paneOf = (t) => (t === "mix" ? "strip" : (t === "sound" || t === "fx") && insp()?.dataset.kind !== "audio" ? "dock" : "drawer");
  const post = (path, values) => S.post(path, values);

  // a page in the dock shows its sound, or its effects alone (style.css, `data-part`)
  function framed() {
    const f = dock()?.querySelector(".dock-frame");
    if (!f) return;
    if (!f.inspWired) { f.inspWired = true; f.addEventListener("load", framed); }
    try { f.contentDocument.documentElement.dataset.part = part(); } catch { /* it is still loading */ }
  }
  // the tab that can be shown now, and what it shows
  function sync() {
    const v = view(), i = insp();
    if (!v) { told = asked = ""; return; }
    const has = (t) => !!i?.querySelector(`[data-insp-tab="${t}"]`);
    if (asked === "dock" && dock()) asked = "";
    if (asked === "drawer" && drawer()) asked = "";
    if (i && !asked) { // what it needs is not open: the nearest tab that is
      if (paneOf(tab) === "dock" && !dock()) tab = drawer() ? "pattern" : "mix";
      if (tab === "pattern" && !drawer() && dock()) tab = "sound";
      if (!has(tab)) tab = has("pattern") && drawer() ? "pattern" : has("fx") ? "fx" : "mix";
    } else if (!i && !asked) tab = "pattern";
    put(v, "insp", tab); put(v, "pane", paneOf(tab));
    put(v, "side", side ? "on" : "off"); put(v, "show", [...show].join(" "));
    for (const b of document.querySelectorAll("[data-insp-tab]")) press(b, "aria-selected", b.dataset.inspTab === tab);
    for (const b of document.querySelectorAll("[data-song-show]")) press(b, "aria-pressed", b.dataset.songShow === "side" ? side : show.has(b.dataset.songShow));
    for (const b of document.querySelectorAll("[data-auto-of]")) press(b, "aria-pressed", lanes.has(b.dataset.autoOf));
    for (const r of document.querySelectorAll("tr.arr-auto")) r.toggleAttribute("data-shown", lanes.has(r.dataset.autoTrack));
    framed();
    const now = `${tab}|${i?.dataset.track ?? ""}|${dock()?.dataset.track ?? ""}`;
    if (now !== told) { told = now; document.dispatchEvent(new Event("synthlab:insp")); dispatchEvent(new Event("resize")); }
  }
  const put = (v, k, x) => { if (v.dataset[k] !== x) v.dataset[k] = x; };
  const press = (b, k, on) => { if (b.getAttribute(k) !== String(on)) b.setAttribute(k, String(on)); };

  // the section a track is opened in: the selected one, while the track plays
  // in it, else the first where it does ("" when it plays nowhere)
  const section = () => S.songClock?.().sel || document.querySelector(".arr-section")?.dataset.sectionId || "";
  function played(tid) {
    const held = [...document.querySelectorAll(`.arr-cell[data-track-id="${CSS.escape(tid)}"]`)].filter((c) => c.matches(".filled") || c.querySelector(".take-chip, .long-part"));
    return (held.find((c) => c.dataset.sectionId === section()) || held[0])?.dataset.sectionId || "";
  }
  function open(tid, to) {
    tab = to;
    const audio = $(`trk-${tid}`)?.dataset.kind === "audio", d = drawer(), sid = played(tid);
    if (!sid && !audio && to === "pattern") tab = to = "sound"; // no block of it to show: its sound
    const here = insp()?.dataset.track === tid;
    const edit = () => { asked = "dock"; post(`/song/track/${encodeURIComponent(tid)}/edit-sound`, { dock: "1", section_id: here ? "" : sid }); };
    if (!audio && (to === "sound" || to === "fx")) { // its page: asked for unless it is there
      if (dock()?.dataset.track !== tid || !here) edit();
    } else if (!here || (to !== "mix" && !d)) {
      if (sid || audio) { asked = "drawer"; post("/song/drawer", { section_id: sid, track_id: tid }); }
      else { asked = "drawer"; post("/song/drawer", { section_id: section(), track_id: tid }); }
    }
    sync();
  }
  const toggle = (what) => {
    if (what === "side") { side = !side; store("synthlab.songSide", side ? "on" : "off"); }
    else { show.delete(what) || show.add(what); store("synthlab.songShow", [...show].join(" ")); }
    sync();
    dispatchEvent(new Event("synthlab-geometry")); // the lanes have more room, or less
  };

  document.addEventListener("click", (e) => {
    const t = e.target.closest?.("[data-insp-tab], [data-insp-open], [data-take-open], [data-song-show], [data-auto-of], [hx-post$='/edit-sound']");
    if (!t || !view()) return;
    const d = t.dataset;
    if (d.inspTab) { const id = insp()?.dataset.track; if (id) open(id, d.inspTab); else { tab = d.inspTab; sync(); } }
    else if (d.inspOpen) open(d.inspOpen, d.inspTo || tab);
    else if (d.takeOpen) { tab = d.takeOpen; asked = "drawer"; t.closest("[popover]")?.hidePopover(); }
    else if (d.songShow) toggle(d.songShow);
    else if (d.autoOf) { lanes.delete(d.autoOf) || lanes.add(d.autoOf); sync(); }
    else if (t.getAttribute("hx-vals")?.includes("dock")) { tab = "sound"; asked = "dock"; }
  }, true);
  document.addEventListener("dblclick", (e) => { // a take: itself, in the inspector
    const chip = e.target.closest?.(".take-chip"), cell = chip?.closest(".arr-cell");
    if (!cell || e.target.closest(".take-menu, .take-edge")) return;
    chip.querySelector(".take-menu:popover-open")?.hidePopover();
    tab = "pattern"; asked = "drawer";
    post("/song/drawer", { section_id: cell.dataset.sectionId, track_id: cell.dataset.trackId, clip: chip.dataset.clip, at_bar: chip.dataset.atBar, ...(chip.dataset.skip ? { skip: chip.dataset.skip } : {}) });
    sync();
  });
  document.addEventListener("dblclick", (e) => { if (e.target.closest?.(".arr-cell.filled, .pool-pattern")) { tab = "pattern"; sync(); } }, true);
  document.addEventListener("change", (e) => { // "automate…": in the selected section, when the track plays there
    const add = e.target.dataset?.autoAdd;
    if (!add || !e.target.value) return;
    const at = played(add);
    if (!at) return S.toast?.("Put a block on this track first: automation belongs to what plays.");
    lanes.add(add);
    post("/song/cell/auto", { op: "add", section_id: at, track_id: add, target: e.target.value });
  });
  // letters: the timeline's while it holds the keyboard, and the page's when
  // nothing does and the piano is folded away (open, they are its notes)
  const ours = (el) => el.closest?.("#song-arranger") || (el === document.body && document.querySelector(".keys-fold")?.getAttribute("aria-expanded") === "false");
  const KEYS = { b: () => toggle("side"), a: () => toggle("auto"), c: () => toggle("compact"), k: () => document.querySelector(".keys-fold")?.click() };
  window.addEventListener("keydown", (e) => {
    const go = !e.ctrlKey && !e.metaKey && !e.altKey && !e.shiftKey && !e.repeat && KEYS[e.key.toLowerCase()];
    if (!go || !view() || S.isTypingTarget?.(e.target) || !ours(e.target) || S.songTake?.()?.kind === "notes") return; // (a take has the letters: they are its notes)
    e.preventDefault(); e.stopImmediatePropagation();
    go();
  }, true);
  document.addEventListener("htmx:after:settle", sync);
  document.addEventListener("htmx:response:error", () => { asked = ""; });
  document.addEventListener("DOMContentLoaded", sync);
  S.inspect = open;
})();
