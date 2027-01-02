// synthlab/studio/static/songshelf.js
// The Song page's loop shelf (fragments/song_shelf.html, songshelf.py;
// song.md, "The loop shelf"): the tabs over the left column (Sounds | Beats |
// Loops | Patterns: Beats is this list with the beats alone, Sounds is
// songbrowse.js's), the search and the filters, and the ways in without a drag.
// - The tab and the filter are per browser (localStorage); the search is
//   not. Both are a data-* on .song-side and one style rule (`#shelf-filter`,
//   as the Loops panel's), so a redraw of the list comes back filtered.
// - ＋, a double-click or Enter on a row lays the loop over the selected
//   section from the ruler's marker when it stands in that section
//   (POST /loop/song layer=1); with no section yet it makes the first, which
//   sets the song's tempo and key. In the jam it goes to the scene that
//   plays, as a new pad (jam.js launches it: `loop-placed`).
// - `loop-placed` with the jam off: the blocks just laid down light once and
//   are scrolled to.
// - Clips (transitions and recordings) is fetched as its tab opens, and
//   again when one is made: a store of hundreds is no part of the page. Its
//   rows are the shelf's, so the search and the keys are too.
// 83 -> 104: the Clips tab.
// Budget: <= 104 code lines.
(() => {
  "use strict";
  const S = (window.synthlab ??= {});
  if (typeof document === "undefined") return;
  const KEY = "synthlab.shelf", $ = (id) => document.getElementById(id), side = () => document.querySelector(".song-side");
  let prefs = {}, q = "";
  try { prefs = JSON.parse(localStorage.getItem(KEY) || "{}") || {}; } catch { prefs = {}; }
  const keep = (k, v) => { prefs[k] = v; try { localStorage.setItem(KEY, JSON.stringify(prefs)); } catch { /* this page still shows it */ } };
  const quote = (s) => `"${s.replace(/["\\]/g, "\\$&")}"`;

  function filter() {
    const need = q.toLowerCase().split(/\s+/).filter(Boolean).map((w) => `[data-find*=${quote(w)}]`);
    const tab = side()?.dataset.tab, beats = tab === "beats", clips = tab === "clips", home = clips ? "#song-clips" : "#song-shelf";
    if (beats) need.push('[data-is="beat"]');
    if (clips) { if (prefs.clip) need.push(`[data-is=${quote(prefs.clip)}]`); } else if (prefs.is === "star") need.push("[data-star]");
    else if (prefs.is && !beats) need.push(`[data-is=${quote(prefs.is)}]`);
    const style = $("shelf-filter") || document.head.appendChild(Object.assign(document.createElement("style"), { id: "shelf-filter" }));
    style.textContent = need.length ? need.map((n) => `${home} .shelf-row:not(${n})`).join(",") + " { display: none; }" : "";
    const rows = [...document.querySelectorAll(`${home} .shelf-row`)], shown = rows.filter((r) => need.every((n) => r.matches(n))).length;
    if ($("shelf-n") && !clips) $("shelf-n").textContent = shown === rows.length ? String(rows.length) : `${shown} / ${rows.length}`;
    side()?.toggleAttribute("data-none", rows.length > 0 && !shown);
  }
  function paint() {
    const el = side();
    if (!el) return;
    if (prefs.is === "beat") prefs.is = ""; // (a filter once, a tab now)
    el.dataset.tab = prefs.tab || (el.querySelector(".shelf-row") ? "loops" : "sounds"); // (never an empty list first)
    for (const b of el.querySelectorAll("[data-shelf-tab]")) b.setAttribute("aria-selected", String(b.dataset.shelfTab === el.dataset.tab));
    for (const b of el.querySelectorAll("[data-shelf-is]")) b.setAttribute("aria-pressed", String(b.dataset.shelfIs === ((el.dataset.tab === "clips" ? prefs.clip : prefs.is) || "")));
    if (el.dataset.tab === "clips" && !$("song-clips")?.firstChild) load();
    filter();
  }
  let loading = false;
  function load() {
    if (loading || !$("song-clips")) return;
    loading = true;
    htmx.ajax("GET", "/fragment/song/clips", { target: "#song-clips", swap: "innerHTML" }).finally(() => { loading = false; });
  }
  // where a loop goes without a drag: the scene that plays, else the selected section (from the marker in it)
  function where() {
    const jam = S.jam?.on() && S.jam.sounding()[0]?.sid, sel = S.songClock?.().sel, heads = [...document.querySelectorAll(".arr-section")];
    const head = heads.find((h) => h.dataset.sectionId === (jam || sel)) || heads[0];
    if (!head) return null;
    const bar = jam || S.jam?.on() || head.dataset.sectionId !== sel ? 0 : (S.songFrom?.() || 0) % Number(head.dataset.bars);
    return { section_id: head.dataset.sectionId, at_bar: bar, layer: 1 };
  }
  // a clip, or a transition to make, in the selected section
  function put(el) {
    const to = where();
    if (!to) return S.toast?.("Add a section first: a clip goes in one.");
    const url = `/song/section/${encodeURIComponent(to.section_id)}`;
    if (el.dataset.clip) return S.post(`${url}/clip`, { clip: el.dataset.clip, at_bar: to.at_bar, own: 1 });
    return S.post(`${url}/transition`, { kind: el.dataset.rise, direction: el.dataset.way, bars: 4 }).then(load);
  }
  function add(row, how = "layer") {
    if (row.dataset.clip) return put(row);
    const ref = JSON.parse(row.dataset.dragLoop), to = how === "section" ? null : where();
    S.post("/loop/song", { ...ref, as: how === "audio" ? "audio" : "auto", ...(to || (how === "section" ? { at_section: document.querySelectorAll(".arr-section").length } : {})) });
  }

  document.addEventListener("click", (e) => {
    const t = e.target, tab = t.closest?.("[data-shelf-tab]"), is = t.closest?.("[data-shelf-is]"), plus = t.closest?.("[data-shelf-add]");
    if (tab) { keep("tab", tab.dataset.shelfTab); paint(); }
    if (is) { keep(side().dataset.tab === "clips" ? "clip" : "is", is.dataset.shelfIs); paint(); }
    if (t.closest?.(".rise")) put(t.closest(".rise"));
    if (plus) add(plus.closest(".shelf-row"), plus.dataset.shelfAdd);
  });
  document.addEventListener("dblclick", (e) => {
    const row = !e.target.closest?.("button") && e.target.closest?.(".shelf-row");
    if (row) add(row);
  });
  document.addEventListener("input", (e) => { if (e.target.id === "shelf-q") { q = e.target.value; filter(); } });
  window.addEventListener("keydown", (e) => {
    if (!e.target.matches?.(".shelf-row") || e.ctrlKey || e.metaKey || e.altKey) return;
    const step = { ArrowDown: "nextElementSibling", ArrowUp: "previousElementSibling" }[e.key];
    let to = step && e.target[step];
    while (to && !to.offsetHeight) to = to[step]; // over the rows the filter hides
    if (e.key === "Enter") add(e.target);
    else if (step) to?.focus();
    else return;
    e.preventDefault();
    e.stopImmediatePropagation();
  }, true);
  document.addEventListener("loop-placed", (e) => {
    const { section, tracks } = e.detail || {};
    if (!section || S.jam?.on()) return;
    setTimeout(() => { // the answer's regions are in by then
      $(`sec-${section}`)?.scrollIntoView({ block: "nearest", inline: "nearest" });
      const cells = tracks ? tracks.map((t) => $(`cell-${section}-${t}`)) : [...document.querySelectorAll(`.arr-cell[id^="cell-${CSS.escape(section)}-"]`)];
      for (const c of cells) c?.classList.add("placed");
    }, 60);
  });
  document.addEventListener("clips-made", () => { if (side()?.dataset.tab === "clips") load(); else $("song-clips")?.replaceChildren(); });
  document.addEventListener("htmx:after:settle", paint);
  document.addEventListener("DOMContentLoaded", paint);
})();
