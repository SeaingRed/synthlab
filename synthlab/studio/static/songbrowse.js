// synthlab/studio/static/songbrowse.js
// The Song page's browser, its Sounds tab (views/song.html #song-sounds;
// song.md, "The browser"): every sound there is, from the page's one list
// (#lane-sounds, fragments/sound_menu.html), heard where it will be used.
// - A click, or ↑ ↓ in the list, puts the sound on the selected synth track
//   (the inspector's, else the timeline cursor's, else the first one:
//   #browse-to names it) — so a song or a block that plays is heard with
//   it. With nothing playing its own phrase sounds. One visit to the list
//   is one `browse` token: ONE undo step gives back the sound from before.
// - ▷ (or →) plays its phrase alone and changes nothing.
// - A row dragged onto a synth lane goes on that track (songdrag.js).
// - #shelf-q searches it (every word, name or group), the ★ filter keeps
//   your favourites. The list is built the first time the tab shows, and
//   again when the page's copy changed.
// Budget: <= 100 code lines.
(() => {
  "use strict";
  const S = (window.synthlab ??= {}), $ = (id) => document.getElementById(id);
  if (window.top !== window) return;
  const list = () => $("song-sounds"), side = () => document.querySelector(".song-side");
  const on = () => side()?.dataset.tab === "sounds";
  const ROUTE = { preset: "preset", factory: "factory", recipes: "recipe", library: "library" };
  let from = "", browse = null, timer = 0, sent = "";

  // the synth track a sound goes on
  function track() {
    const i = $("song-insp"), cell = document.querySelector(".arr-cell.cursor[data-kind='synth']");
    const id = i && !i.hidden && i.dataset.kind === "synth" && i.dataset.track || cell?.dataset.trackId;
    const row = (id && $(`trk-${id}`)) || document.querySelector(".arr-track[data-kind='synth']");
    if (!row) return null;
    return { id: row.id.slice(4), name: row.querySelector(".track-name")?.textContent.trim() || "", sound: row.querySelector("[data-sound-name]")?.dataset.soundName || "" };
  }
  function build() {
    const box = list(), tpl = $("lane-sounds");
    if (!box || !tpl) return;
    if (box.firstChild && from === tpl.innerHTML.length) return;
    from = tpl.innerHTML.length;
    const out = document.createDocumentFragment();
    let n = 0;
    for (const g of tpl.content.querySelectorAll("optgroup")) {
      const head = out.appendChild(Object.assign(document.createElement("p"), { className: "snd-group caps", textContent: g.label }));
      head.setAttribute("role", "presentation");
      for (const o of g.querySelectorAll("option")) {
        const r = out.appendChild(Object.assign(document.createElement("div"), { className: "snd-row", id: `snd-${n++}`, draggable: true }));
        r.setAttribute("role", "option");
        Object.assign(r.dataset, { value: o.value, find: `${o.textContent} ${g.label}`.toLowerCase(), name: o.textContent });
        if (o.hasAttribute("data-star")) r.dataset.star = "";
        r.append(Object.assign(document.createElement("i"), { className: "snd-hear", textContent: "▷", title: "▷ its own phrase, alone: nothing changes" }),
          Object.assign(document.createElement("span"), { textContent: o.textContent }));
      }
    }
    box.replaceChildren(out);
    filter();
  }
  function filter() {
    const words = ($("shelf-q")?.value || "").toLowerCase().split(/\s+/).filter(Boolean);
    const star = document.querySelector('[data-shelf-is="star"]')?.getAttribute("aria-pressed") === "true";
    let head = null, any = false;
    for (const el of list()?.children || []) {
      if (el.matches(".snd-group")) { head = el; head.hidden = true; continue; }
      el.hidden = (star && !("star" in el.dataset)) || !words.every((w) => el.dataset.find.includes(w));
      if (!el.hidden) { head.hidden = false; any = true; }
    }
    list()?.toggleAttribute("data-none", !any);
  }
  function mark(row, scroll) {
    for (const r of list().querySelectorAll('[aria-selected="true"]')) if (r !== row) r.removeAttribute("aria-selected");
    row?.setAttribute("aria-selected", "true");
    list().setAttribute("aria-activedescendant", row?.id || "");
    if (scroll) row?.scrollIntoView({ block: "nearest" });
  }
  function hear(row) {
    const [src, name] = [row.dataset.value.split(":")[0], row.dataset.value.slice(row.dataset.value.indexOf(":") + 1)];
    if (ROUTE[src]) S.playUrl(`/${ROUTE[src]}/${encodeURIComponent(name)}/audition.wav`, { solo: true });
  }
  function put(row, soon) {
    const t = track();
    mark(row, true);
    if (!t) return S.toast?.("Add a synth track first: a sound goes on a track.");
    if (browse?.track !== t.id) { browse = { track: t.id, token: Math.random().toString(36).slice(2, 12) }; sent = ""; }
    const { token } = browse;
    clearTimeout(timer);
    timer = setTimeout(() => {
      if (row.dataset.value !== sent) S.post(`/song/track/${encodeURIComponent(t.id)}/sound`, { sound: sent = row.dataset.value, browse: token, at: S.songHere?.() ?? "" });
      // nothing plays it now: its own phrase, over the song where the lane rests
      if (!S.transport?.list().some((e) => !e.layer && e.state === "playing") || S.songHere?.() && !$(`cell-${S.songHere()}-${t.id}`)?.classList.contains("filled")) hear(row);
    }, soon);
  }
  // which track, and the row it holds now
  function paint() {
    const to = $("browse-to");
    if (!to) return;
    to.hidden = !on();
    if (!on()) return;
    build();
    const t = track(), say = t ? `onto ${t.name}` : "no synth track yet";
    if (to.textContent !== say) to.textContent = say;
    if (!list().contains(document.activeElement)) mark([...list().querySelectorAll(".snd-row")].find((r) => r.dataset.name === t?.sound), false);
  }
  document.addEventListener("click", (e) => {
    const row = e.target.closest?.("#song-sounds .snd-row");
    if (row) return e.target.closest(".snd-hear") ? hear(row) : put(row, 0);
    if (e.target.closest?.("[data-shelf-tab], [data-shelf-is]")) queueMicrotask(() => { paint(); filter(); });
  });
  document.addEventListener("input", (e) => { if (e.target.id === "shelf-q" && on()) filter(); });
  document.addEventListener("focusout", (e) => { if (e.target === list()) browse = null; });
  window.addEventListener("keydown", (e) => {
    if (e.target !== list() || e.ctrlKey || e.metaKey || e.altKey) return;
    const rows = [...list().querySelectorAll(".snd-row:not([hidden])")], i = rows.findIndex((r) => r.getAttribute("aria-selected") === "true");
    if (e.key === "ArrowDown" || e.key === "ArrowUp") { const r = rows[Math.max(0, Math.min(rows.length - 1, i + (e.key === "ArrowDown" ? 1 : -1)))]; if (r) put(r, 160); }
    else if ((e.key === "ArrowRight" || e.key === "Enter") && rows[i]) hear(rows[i]);
    else return;
    e.preventDefault(); e.stopImmediatePropagation();
  }, true);
  document.addEventListener("htmx:after:settle", paint);
  document.addEventListener("synthlab:insp", paint);
  document.addEventListener("DOMContentLoaded", paint);
})();
