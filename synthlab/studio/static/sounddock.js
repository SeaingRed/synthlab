// synthlab/studio/static/sounddock.js
// The Sounds dock (Synths' list of every sound; editor.html #sound-dock):
// its filter (by name and tag, as you type), the type chips and the
// Source | Type grouping, the genre packs (an index fetched once the dock
// shows: /fragment/dock-index), Recent, Shuffle ▶ and the ★, the genre
// that holds while its sounds are picked one after another, the list as
// one Tab stop (a cursor: ↑ ↓ Home End, Enter loads, Space hears), and ☰
// (one line a sound, per browser). It was audio.js's, which outgrew its
// budget with it (frontend.md, "JS islands").
// Budget: <= 330 code lines (tests/studio/test_island.py).
(() => {
  "use strict";
  const S = (window.synthlab ??= {});
  // (the Library's filter, its chips and arrow keys: library.js)
  // Sounds-dock filter: same idea over .sound-card (user + factory), by
  // name and tags. Reapplied after swaps so the query survives a reload
  // of the list.
  let dockType = "", dockGroup = "source";
  const collapsedShelves = new Set();
  const TYPE_SHELVES = [
    ["Bass", "bass", /\bbass\b|\bsub\b|\b808\b|\breese\b/],
    ["Lead", "lead", /\blead\b/],
    ["Pad", "pad", /\bpad\b|\bdrone\b|\bambient\b/],
    ["Keys", "keys", /\bkeys\b|\bpiano\b|\borgan\b|\bclav\b|\bfm\b/],
    ["Pluck", "pluck", /\bpluck\b|\bstring\b|\bmallet\b/],
    ["FX", "fx", /\bfx\b|\bwhoop\b|\bzap\b|\bwhoosh\b|\briser\b|\bimpact\b/],
  ];
  const toneOf = (c, shelf) => {
    const hay = `${c?.dataset.name || ""} ${c?.dataset.tags || ""} ${shelf || ""}`.toLowerCase();
    return TYPE_SHELVES.find(([, , re]) => re.test(hay))?.[1] || "other";
  };
  function regroupDock() {
    const list = document.getElementById("preset-list");
    if (!list) return;
    for (const li of list.querySelectorAll(".sound-cards > li")) {
      if (!li.dataset.originShelf) li.dataset.originShelf = li.closest(".dock-shelf")?.dataset.shelf || "";
      const c = li.querySelector(".sound-card");
      if (c && !c.dataset.tone) c.dataset.tone = toneOf(c, li.dataset.originShelf);
    }
    const origShelves = [...list.querySelectorAll(".dock-shelf[data-shelf]:not([data-temp-group])")];
    if (dockGroup === "source") {
      if (!list.querySelector("[data-temp-group]")) return;
      for (const sh of origShelves) {
        sh.hidden = false;
        const ul = sh.querySelector(".sound-cards");
        if (!ul) continue;
        for (const li of list.querySelectorAll(`.sound-cards > li[data-origin-shelf="${CSS.escape(sh.dataset.shelf)}"]`)) ul.appendChild(li);
      }
      list.querySelectorAll(".dock-shelf[data-temp-group]").forEach((s) => s.remove());
      return;
    }
    const allItems = [...list.querySelectorAll(".sound-cards > li")];
    const buckets = new Map([...TYPE_SHELVES.map(([k, t]) => [k, { tone: t, items: [] }]), ["Other", { tone: "other", items: [] }]]);
    for (const li of allItems) {
      const c = li.querySelector(".sound-card"), hay = `${c?.dataset.name || ""} ${c?.dataset.tags || ""} ${li.dataset.originShelf || ""}`.toLowerCase();
      const hit = TYPE_SHELVES.find(([, , re]) => re.test(hay));
      buckets.get(hit ? hit[0] : "Other").items.push(li);
    }
    for (const sh of origShelves) sh.hidden = true;
    list.querySelectorAll(".dock-shelf[data-temp-group]").forEach((s) => s.remove());
    const anchor = list.querySelector(".dock-more");
    for (const [label, { tone, items }] of buckets) {
      if (!items.length) continue;
      const sec = document.createElement("section");
      sec.className = "dock-shelf"; sec.dataset.shelf = label; sec.dataset.tempGroup = "1"; sec.dataset.tone = tone;
      sec.innerHTML = `<h3 class="lib-section caps"><button type="button" class="dock-shelf-toggle" aria-expanded="true"><span class="shelf-chev" aria-hidden="true">▾</span> ${label} <small>${items.length}</small></button></h3><ul class="sound-cards"></ul>`;
      const ul = sec.querySelector(".sound-cards");
      for (const li of items) ul.appendChild(li);
      anchor ? list.insertBefore(sec, anchor) : list.appendChild(sec);
    }
  }
  // Fetch a compact index when the dock is first shown. Only build cards
  // for the displayed batch, even when Shuffle searches all twenty banks.
  const recentKey = "synthlab.dock.recent.v1";
  let discovery, loadingIndex, recentOnly = false, limit = 30, signature = "";
  let recent = [];
  try {
    const saved = JSON.parse(localStorage.getItem(recentKey) || "[]");
    if (Array.isArray(saved)) recent = saved.slice(0,24);
  } catch {}
  const cardId = c => c.dataset.source + ":" + c.dataset.name;
  function remember(key) {
    recent = [key,...recent.filter(k => k !== key)].slice(0,24);
    try { localStorage.setItem(recentKey, JSON.stringify(recent)); } catch {}
  }
  async function indexDock() {
    if (discovery) return;
    if (!loadingIndex) loadingIndex = fetch("/fragment/dock-index").then(r => {
      if (!r.ok) throw Error("Sound index unavailable");
      return r.json();
    }).then(data => {
      discovery = {...data, stars:new Set(data.stars)};
      applyDockFilter();
    }).catch(() => {
      loadingIndex = null;
      const status = document.getElementById("dock-expansion-status");
      if (status) status.textContent = "Could not load packs. Search again to retry.";
    });
    return loadingIndex;
  }
  const dockObserver = new IntersectionObserver(entries => {
    if (entries.some(e => e.isIntersecting)) void indexDock();
  });
  let watched;
  function watchDock() {
    const box = document.getElementById("dock-filter");
    if (box === watched) return;
    dockObserver.disconnect();
    if (!box) { discovery = null; matching = []; }
    watched = box;
    if (box) { dockObserver.observe(box); applyDockFilter(); }
  }
  document.addEventListener("DOMContentLoaded", watchDock);
  document.addEventListener("htmx:after:settle", watchDock);
  function buttonsFor(c) {
    if (c.querySelector(".dock-hear")) return;
    const hear = document.createElement("button");
    hear.type = "button";
    hear.className = "btn btn-s btn-ghost audition dock-hear";
    hear.dataset.note = c.dataset.auditionUrl;
    hear.setAttribute("aria-label","Preview " + c.dataset.name);
    hear.textContent = "▶";
    c.append(hear);
    const star = document.createElement("button");
    star.type = "button";
    star.className = "btn btn-s btn-ghost dock-star";
    star.setAttribute("aria-label","Favourite " + c.dataset.name);
    star.textContent = "★";
    c.append(star);
  }
  function expansionCard([name,family,genre,tags]) {
    const li = document.createElement("li");
    li.dataset.expansion = "1";
    li.dataset.originShelf = "Genre packs";
    li.innerHTML = '<article class="sound-card factory" data-source="library"><button type="button" class="load" hx-post="/fragment/library/load" hx-target="body" hx-swap="innerMorph"><span class="sc-name"></span><span class="tagchips"></span></button><button type="button" class="btn btn-s btn-ghost sc-more" hx-post="/fragment/layer/add" hx-target="body" hx-swap="innerMorph" title="Add as layer" data-menu="Add as layer">+</button></article>';
    const c = li.firstChild;
    Object.assign(c.dataset,{ctx:name,name,tags:tags.join(" "),tone:family,genre,
      auditionUrl:"/library/"+encodeURIComponent(name)+"/audition.wav"});
    c.querySelector(".load").setAttribute("hx-vals",JSON.stringify({name}));
    c.querySelector(".sc-more").setAttribute("hx-vals",JSON.stringify({source:"library",name}));
    c.querySelector(".sc-more").setAttribute("aria-label","Add " + name + " as layer");
    c.querySelector(".sc-name").textContent = name;
    for (const tag of tags) {
      const chip = document.createElement("i");
      chip.textContent = tag;
      c.querySelector(".tagchips").append(chip);
    }
    buttonsFor(c);
    return li;
  }
  const cleanSearch = s => s.toLowerCase().replace(/[-_]+/g," ");
  function dockMatches(key,hay,tone,tags,genre,q,starred) {
    return (!recentOnly || recent.includes(key)) && (!genre || tags.includes(genre)) &&
      (!dockType || (dockType === "starred" ? starred : tone === dockType || tags.includes(dockType))) &&
      (!q || cleanSearch(hay).includes(q));
  }
  // the genre being browsed is remembered here, never read back off the
  // menu: a morph (a sound picked) resets the menu to the server's one
  // option, and it is filled again below with this one chosen
  let matching = [], genreWant = "";
  function showExpansion(list,genre,q) {
    if (!discovery) return;
    const select = document.getElementById("dock-genre");
    if (select.options.length === 1) for (const g of discovery.genres)
      select.add(new Option(g.replaceAll("-"," ").toUpperCase(),g));
    if (select.value !== genre) select.value = genre;
    matching = discovery.entries.filter(([name,family,g,tags]) => {
      const key = "library:" + name;
      return dockMatches(key,name+" "+tags.join(" ")+" genre packs",family,tags,genre,q,discovery.stars.has(key));
    });
    if (recentOnly) matching.sort((a,b) => recent.indexOf("library:"+a[0])-recent.indexOf("library:"+b[0]));
    const sig = JSON.stringify([genre,q,dockType,recentOnly]);
    if (sig !== signature) { limit = 30; signature = sig; }
    const status = document.getElementById("dock-expansion-status");
    if (!status) return;
    let section = list.querySelector("[data-pack-shelf]");
    if (!section) {
      section = document.createElement("section");
      section.className = "dock-shelf";
      section.dataset.packShelf = "1";
      section.dataset.shelf = "Genre packs";
      section.innerHTML = '<h3 class="lib-section caps"><button type="button" class="dock-shelf-toggle" aria-expanded="true">Genre packs <small></small></button></h3><ul class="sound-cards"></ul>';
      list.insertBefore(section,status);
    }
    const shown = matching.slice(0,limit);
    const existing = new Map([...list.querySelectorAll("li[data-expansion]")].map(li => [li.firstChild.dataset.name,li]));
    for (const entry of shown) {
      if (existing.delete(entry[0])) continue;
      const li = expansionCard(entry);
      section.lastChild.append(li);
      window.htmx?.process(li);
    }
    existing.forEach(li => li.remove());
    section.dataset.empty = String(!shown.length);
    status.textContent = matching.length ? "Genre packs · " + shown.length + " of " + matching.length : "";
    document.getElementById("dock-next").hidden = shown.length >= matching.length;
  }
  document.addEventListener("change", e => {
    if (e.target.id === "dock-genre") { genreWant = e.target.value; applyDockFilter(); }
  });
  document.addEventListener("click", async e => {
    const b = e.target.closest?.("#sound-dock button");
    if (!b) return;
    const c = b.closest(".sound-card");
    if (c && b.matches(".load,.audition,.sc-layer,[hx-post='/fragment/layer/add']")) remember(cardId(c));
    if (b.id === "dock-next") { limit += 30; applyDockFilter(); }
    if (b.id === "dock-recent") { recentOnly = !recentOnly; applyDockFilter(); }
    if (b.matches(".dock-star")) {
      if (c.dataset.source === "preset") return c.querySelector(".star")?.click();
      b.disabled = true;
      try {
        await indexDock();
        if (!discovery) return;
        const form = new FormData();
        form.set("source",c.dataset.source); form.set("name",c.dataset.name);
        const result = await window.synthlab.send("/fragment/sound/star",form);
        if (!result) return;
        const doc = new DOMParser().parseFromString(result.text,"text/html");
        const on = doc.querySelector(".lib-star")?.getAttribute("aria-pressed") === "true";
        if (on) discovery.stars.add(cardId(c)); else discovery.stars.delete(cardId(c));
        applyDockFilter();
      } finally { b.disabled = false; }
    }
    if (b.id === "dock-random") {
      await indexDock();
      const choices = new Map();
      for (const card of document.querySelectorAll("#preset-list li:not([hidden]) .sound-card"))
        choices.set(cardId(card),card.dataset.auditionUrl);
      for (const [name] of matching) choices.set("library:"+name,"/library/"+encodeURIComponent(name)+"/audition.wav");
      if (!choices.size) return S.toast?.("No matching sounds.");
      const [key,url] = [...choices][Math.floor(Math.random()*choices.size)];
      try {
        await window.synthlab.playUrl(url,{solo:true});
        remember(key);
        S.toast?.("Playing " + key.slice(key.indexOf(":")+1));
      } catch (err) { S.toast?.(String(err.message || err),"error"); }
    }
  });
  function applyDockFilter() {
    const box = document.getElementById("dock-filter");
    if (!box) return;
    const list = document.getElementById("preset-list");
    if (!list) return;
    const genre = genreWant;
    const q = cleanSearch(box.value.trim()), active = !!q || !!dockType || !!genre || recentOnly;
    if (active && !discovery) void indexDock();
    showExpansion(list,genre,q);
    for (const btn of document.querySelectorAll("[data-dock-type]"))
      btn.setAttribute("aria-pressed",String(btn.dataset.dockType === dockType));
    for (const btn of document.querySelectorAll("[data-dock-group]"))
      btn.setAttribute("aria-pressed",String(btn.dataset.dockGroup === dockGroup));
    document.getElementById("dock-recent")?.setAttribute("aria-pressed",String(recentOnly));
    regroupDock();
    for (const card of list.querySelectorAll(".sound-card")) {
      const hay = `${card.dataset.name} ${card.dataset.tags || ""} ${card.closest("li")?.dataset.originShelf || ""}`.toLowerCase();
      if (discovery) {
        buttonsFor(card);
        if (card.dataset.source !== "preset") card.classList.toggle("starred",discovery.stars.has(cardId(card)));
        card.querySelector(".dock-star").setAttribute("aria-pressed",String(card.classList.contains("starred")));
      }
      card.closest("li").hidden = !dockMatches(cardId(card),hay,card.dataset.tone,
        (card.dataset.tags || "").toLowerCase().split(" "),genre,q,card.classList.contains("starred"));
    }
    let any = !active;
    for (const shelf of document.querySelectorAll("#preset-list .dock-shelf")) {
      if (dockGroup === "source" && shelf.dataset.tempGroup) continue;
      if (dockGroup === "type" && !shelf.dataset.tempGroup) { shelf.hidden = true; continue; }
      const all = shelf.querySelectorAll(".sound-cards > li").length;
      const shown = all - shelf.querySelectorAll(".sound-cards > li[hidden]").length, n = shelf.querySelector(".lib-section small");
      const says = active ? `${shown} of ${all}` : String(all);
      if (n && n.textContent !== says) n.textContent = says;
      shelf.hidden = (active && !shown) || shelf.dataset.empty === "true";
      const collapsed = !active && collapsedShelves.has(shelf.dataset.shelf);
      shelf.classList.toggle("is-collapsed", collapsed);
      const btn = shelf.querySelector(".dock-shelf-toggle");
      if (btn) btn.setAttribute("aria-expanded", String(!collapsed));
      any ||= shown > 0;
    }
    const none = document.getElementById("dock-none"), asked = none?.querySelector("q");
    if (none) { none.hidden = any; if (asked.textContent !== box.value.trim()) asked.textContent = box.value.trim(); }
    rove();
  }
  document.addEventListener("input", (e) => { if (e.target.id === "dock-filter") applyDockFilter(); });
  document.addEventListener("click", (e) => {
    const tp = e.target.closest?.("[data-dock-type]");
    if (tp) {
      dockType = tp.dataset.dockType;
      document.querySelectorAll("[data-dock-type]").forEach((b) => b.setAttribute("aria-pressed", String(b === tp)));
      return applyDockFilter();
    }
    const gp = e.target.closest?.("[data-dock-group]");
    if (gp) {
      dockGroup = gp.dataset.dockGroup;
      document.querySelectorAll("[data-dock-group]").forEach((b) => b.setAttribute("aria-pressed", String(b === gp)));
      return applyDockFilter();
    }
    const sh = e.target.closest?.(".dock-shelf-toggle");
    if (sh) {
      const name = sh.closest(".dock-shelf")?.dataset.shelf;
      if (name) { collapsedShelves.has(name) ? collapsedShelves.delete(name) : collapsedShelves.add(name); applyDockFilter(); }
    }
  });
  document.addEventListener("htmx:after:settle", applyDockFilter);
  // The sounds list is ONE Tab stop, as the step grids are (it was 3-6
  // stops a card, 60 cards before the sound bar: 501 Tabs to ▶). Only the
  // cursor's card's load button takes Tab; ↑ / ↓ / Home / End move the
  // cursor, Enter loads, Space hears, the Menu key (Shift+F10) is the
  // card's menu for the rest (menu.js: ＋ layer, ★, rename, delete). What
  // is in the ⋯ popover is left alone: out of the Tab order while shut.
  let roving = null; // the cursor's card: its element, else its name after a swap
  const dockCards = () => [...document.querySelectorAll("#preset-list .sound-card")].filter((c) => !c.closest("[hidden]"));
  function rove(to, focus) {
    const shown = dockCards();
    const at = to || (roving?.isConnected && !roving.closest("[hidden]") ? roving : shown.find((c) => c.dataset.name === roving?.dataset?.name)) || shown[0];
    for (const b of document.querySelectorAll("#preset-list .sound-card :is(button, summary):not(.sc-pop *)")) b.tabIndex = b.closest(".sound-card") === at && b.classList.contains("load") ? 0 : -1;
    if (at) roving = at;
    if (at && focus) at.querySelector(".load").focus();
  }
  document.addEventListener("keydown", (e) => {
    const card = e.target.closest?.("#preset-list .sound-card");
    if (!card || !e.target.classList.contains("load") || e.ctrlKey || e.metaKey || e.altKey) return;
    if (e.key === " ") { e.preventDefault(); return card.querySelector(".sc-play,.dock-hear")?.click(); }
    const list = dockCards(), i = list.indexOf(card);
    const to = list[{ ArrowDown: i + 1, ArrowUp: i - 1, Home: 0, End: list.length - 1 }[e.key]];
    if (!to) return;
    e.preventDefault();
    rove(to, true);
  });
  document.addEventListener("focusin", (e) => { const c = e.target.closest?.("#preset-list .sound-card"); if (c && c !== roving) rove(c); });
  rove(); // (deferred: the page is parsed)
  // A sound's tags are part of the row that loads it, not a filter: a click
  // meant to load a sound must not hide the rest of the list. A mouse click on a row's button gives the focus back
  // to the page, so the keys and Space play the new sound at once.
  // ☰ (#sounds-compact): one line a sound, in either density (per browser);
  // unchosen, it starts on under a finger (two-line rows were 80 px there).
  let compact = false;
  try { const v = localStorage.getItem("synthlab.soundsCompact"); compact = v === "1" || (v == null && matchMedia("(pointer: coarse)").matches); } catch { /* blocked */ }
  const paintCompact = () => {
    document.documentElement?.toggleAttribute("data-sounds-compact", compact); // (?.: node's harnesses have no page)
    document.getElementById?.("sounds-compact")?.setAttribute("aria-pressed", String(compact));
  };
  paintCompact();
  document.addEventListener("htmx:after:settle", () => {
    paintCompact();
    const saved = document.querySelector(".sound-card.just-saved:not([data-shown])"); // a sound just saved: brought into view once
    if (saved) { saved.dataset.shown = ""; saved.scrollIntoView({ block: "nearest" }); }
  });
  document.addEventListener("click", (e) => {
    if (e.target.closest?.("#sounds-compact")) {
      compact = !compact;
      try { localStorage.setItem("synthlab.soundsCompact", compact ? "1" : "0"); } catch { /* blocked */ }
      return paintCompact();
    }
    const b = e.target.closest?.(".sound-card button");
    if (b && e.detail > 0) b.blur(); // a pointer's click, not Enter / Space on a focused row
  });
})();
