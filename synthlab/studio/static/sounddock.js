// synthlab/studio/static/sounddock.js
// The Sounds dock (Synths' list of every sound; editor.html #sound-dock):
// its filter (as you type), the type chips and the
// Source | Type grouping, the genre packs (an index fetched once the dock
// shows: /fragment/dock-index), Recent, Shuffle ▶ and the ★, the genre
// that holds while its sounds are picked one after another, the list as
// one Tab stop (a cursor: arrows Home End, Enter loads, Space hears), and ☰
// (one line a sound, per browser). It was audio.js's, which outgrew its
// budget with it (frontend.md, "JS islands"). What a sound is, the search's
// words, the traits and "Goes with" / "Like this" are soundfind.js's.
// A list filtered is marked `data-applied`: a settle that left it alone (the
// page keeps it through a whole answer: studio/kept.py) lights the head again
// and goes through no card. 348 -> 357.
// Budget: <= 357 code lines (tests/studio/test_island.py).
(() => {
  "use strict";
  const S = (window.synthlab ??= {});
  // (the Library's filter, its chips and arrow keys: library.js)
  // Sounds-dock filter: same idea over .sound-card (user + factory), by
  // name and tags. Reapplied after swaps so the query survives a reload
  // of the list.
  let dockType = "", dockGroup = "source";
  const collapsedShelves = new Set();
  // the types are the head's chips (soundfind.py TYPES): [label, id]
  const typeShelves = () => [...document.querySelectorAll("#dock-chips [data-label]")].map((b) => [b.dataset.label, b.dataset.dockType]);
  function regroupDock() {
    const list = document.getElementById("preset-list");
    if (!list) return;
    for (const li of list.querySelectorAll(".dock-shelf:not([data-match]) > .sound-cards > li")) {
      if (!li.dataset.originShelf) li.dataset.originShelf = li.closest(".dock-shelf")?.dataset.shelf || "";
    }
    const origShelves = [...list.querySelectorAll(".dock-shelf[data-shelf]:not([data-temp-group], [data-match])")];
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
    const allItems = [...list.querySelectorAll(".dock-shelf:not([data-match]) > .sound-cards > li")];
    const buckets = new Map(typeShelves().map(([k, t]) => [t, { label: k, items: [] }]));
    for (const li of allItems) buckets.get(li.querySelector(".sound-card").dataset.tone)?.items.push(li);
    for (const sh of origShelves) sh.hidden = true;
    list.querySelectorAll(".dock-shelf[data-temp-group]").forEach((s) => s.remove());
    const anchor = list.querySelector(".dock-more");
    for (const [tone, { label, items }] of buckets) {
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
  let discovery, loadingIndex, recentOnly = false, limit = 60, signature = "";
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
      S.finder.set(data);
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
  // a card the page draws itself: a pack's sound, or a match's (soundfind.js)
  const ROUTE = {recipes:"recipe",factory:"factory",instrument:"instrument",library:"library"};
  function drawCard(source,name,why = "",layered = false) {
    const li = document.createElement("li"), route = ROUTE[source];
    li.innerHTML = '<article class="sound-card factory drawn"><button type="button" class="load" hx-post="/fragment/' + route + '/load" hx-target="body" hx-swap="innerMorph"><span class="sc-name"></span><span class="tagchips"></span></button><button type="button" class="btn btn-s btn-ghost sc-more" hx-post="/fragment/layer/add" hx-target="body" hx-swap="innerMorph" title="Add as layer" data-menu="Add as layer">+</button></article>';
    const c = li.firstChild, [type,genres,traits] = S.finder.fact(source + ":" + name);
    Object.assign(c.dataset,{source,ctx:name,name,tags:[type,...genres].join(" "),tone:type,
      auditionUrl:"/"+route+"/"+encodeURIComponent(name)+"/audition.wav"});
    if (layered) c.dataset.layered = "";
    c.querySelector(".load").setAttribute("hx-vals",JSON.stringify({name}));
    c.querySelector(".sc-more").setAttribute("hx-vals",JSON.stringify({source,name}));
    c.querySelector(".sc-more").setAttribute("aria-label","Add " + name + " as layer");
    c.querySelector(".sc-name").textContent = name;
    for (const tag of why ? [why] : [type,...genres.map(S.finder.label),...traits.slice(0,3)]) {
      const chip = document.createElement("i");
      chip.textContent = tag;
      c.querySelector(".tagchips").append(chip);
    }
    buttonsFor(c);
    return li;
  }
  function expansionCard(name) {
    const li = drawCard("library",name);
    li.dataset.expansion = "1";
    li.dataset.originShelf = "Genre packs";
    return li;
  }
  function dockMatches(key,hay,tone,genre,q,starred) {
    return (!recentOnly || recent.includes(key)) &&
      (!dockType || (dockType === "starred" ? starred : tone === dockType)) && S.finder.passes(key,hay,genre,q);
  }
  // the genre being browsed is remembered here, never read back off the
  // menu: a morph (a sound picked) resets the menu to the server's one
  // option, and it is filled again below with this one chosen
  let matching = [], genreWant = "";
  function showExpansion(list,genre,q) {
    if (!discovery) return;
    const select = document.getElementById("dock-genre");
    if (select.value !== genre) select.value = genre;
    matching = discovery.packs.filter((name) => {
      const key = "library:" + name;
      return dockMatches(key,name+" genre packs",S.finder.fact(key)[0],genre,q,discovery.stars.has(key));
    });
    if (recentOnly) matching.sort((a,b) => recent.indexOf("library:"+a)-recent.indexOf("library:"+b));
    const sig = JSON.stringify([genre,q,dockType,recentOnly,S.finder.traits()]);
    if (sig !== signature) { limit = 60; signature = sig; }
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
    for (const name of shown) {
      if (existing.delete(name)) continue;
      const li = expansionCard(name);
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
    if (b.id === "dock-next") { limit += 60; applyDockFilter(); }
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
      for (const name of S.finder.matching() ? [] : matching) choices.set("library:"+name,"/library/"+encodeURIComponent(name)+"/audition.wav");
      if (!choices.size) return S.toast?.("No matching sounds.");
      const [key,url] = [...choices][Math.floor(Math.random()*choices.size)];
      try {
        await window.synthlab.playUrl(url,{solo:true});
        remember(key);
        S.toast?.("Playing " + key.slice(key.indexOf(":")+1));
      } catch (err) { S.toast?.(String(err.message || err),"error"); }
    }
  });
  function dressHead(list) { // the head's chips, and the match shelf
    S.finder.draw(list,drawCard);
    for (const btn of document.querySelectorAll("[data-dock-type]"))
      btn.setAttribute("aria-pressed",String(btn.dataset.dockType === dockType));
    for (const btn of document.querySelectorAll("[data-dock-group]"))
      btn.setAttribute("aria-pressed",String(btn.dataset.dockGroup === dockGroup));
    document.getElementById("dock-recent")?.setAttribute("aria-pressed",String(recentOnly));
  }
  function settled() {
    const list = document.getElementById("preset-list"), select = document.getElementById("dock-genre");
    if (!list?.hasAttribute("data-applied")) return applyDockFilter();
    if (select && select.value !== genreWant) select.value = genreWant;
    dressHead(list);
  }
  function applyDockFilter() {
    const box = document.getElementById("dock-filter");
    if (!box) return;
    const list = document.getElementById("preset-list");
    if (!list) return;
    const genre = genreWant;
    list.dataset.applied = "";
    const q = S.finder.tokens(box.value), active = !!q.length || !!dockType || !!genre || recentOnly || S.finder.traits().length > 0;
    if (active && !discovery) void indexDock();
    showExpansion(list,genre,q);
    dressHead(list);
    regroupDock();
    // a sound on two shelves (the Core's and its own) is shown once in an answer
    const seen = new Set();
    for (const card of list.querySelectorAll(".sound-card")) {
      const hay = `${card.dataset.name} ${card.dataset.tags || ""} ${card.closest("li")?.dataset.originShelf || ""}`.toLowerCase();
      if (discovery) {
        buttonsFor(card);
        if (card.dataset.source !== "preset") card.classList.toggle("starred",discovery.stars.has(cardId(card)));
        card.querySelector(".dock-star").setAttribute("aria-pressed",String(card.classList.contains("starred")));
      }
      const id = cardId(card), again = active && !card.closest("[data-match]") && seen.has(id);
      card.closest("li").hidden = again || !dockMatches(id,hay,card.dataset.tone,genre,q,card.classList.contains("starred"));
      if (!card.closest("li").hidden && !card.closest("[data-match]")) seen.add(id);
    }
    let any = !active;
    const pairing = S.finder.matching();
    for (const shelf of document.querySelectorAll("#preset-list .dock-shelf")) {
      if (pairing && !shelf.dataset.match) { shelf.hidden = true; continue; }
      if (dockGroup === "source" && shelf.dataset.tempGroup) continue;
      if (dockGroup === "type" && !shelf.dataset.tempGroup && !pairing) { shelf.hidden = true; continue; }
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
  // (soundfind.js: a type pressed on the folded head, a trait, a match)
  S.dock = { apply: applyDockFilter, index: indexDock, type(t) { dockType = t; applyDockFilter(); } };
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
  document.addEventListener("htmx:after:settle", settled);
  // The sounds list is ONE Tab stop, as the step grids are (it was 3-6
  // stops a card, 60 cards before the sound bar: 501 Tabs to ▶). Only the
  // cursor's card's load button takes Tab; ↑ / ↓ / Home / End move the
  // cursor, Enter loads, Space hears, the Menu key (Shift+F10) is the
  // card's menu for the rest (menu.js: ＋ layer, ★, rename, delete). What
  // is in the ⋯ popover is left alone: out of the Tab order while shut.
  // A list in columns (this one, the Song page's): where a key goes. ↑ ↓ keep
  // the column, across a heading too; ← → are the neighbours.
  S.listStep = (rows, i, key) => {
    const by = { ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: rows.length - 1 }[key], d = { ArrowDown: 1, ArrowUp: -1 }[key];
    if (!d || i < 0) return rows[d ? 0 : by];
    const at = (r) => r.getBoundingClientRect(), from = at(rows[i]);
    let best = null, line = null;
    for (let k = i + d; rows[k]; k += d) {
      const r = at(rows[k]);
      if (Math.abs(r.top - from.top) < 4) continue;
      if (line != null && Math.abs(r.top - line) > 4) break; // past the next line
      line = r.top;
      if (!best || Math.abs(r.left - from.left) < Math.abs(at(best).left - from.left)) best = rows[k];
    }
    return best;
  };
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
    const list = dockCards(), to = S.listStep(list, list.indexOf(card), e.key);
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
