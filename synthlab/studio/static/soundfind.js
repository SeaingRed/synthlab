// synthlab/studio/static/soundfind.js
// Finding a sound in the Sounds dock (sounddock.js owns the list): what each
// sound is (type, genres, character — soundfind.py's table, which rides
// /fragment/dock-index), the search's words ("warm dnb pad" is all three, by
// any name they go by), the character chips, "Goes with" / "Like this"
// (GET /fragment/dock-match: the list ranked against the sound on Synths,
// and held there while you try its answers), the type icons on the folded
// list's head, and Alt+B (the list in and out).
// Budget: <= 125 code lines (tests/studio/test_island.py).
(() => {
  "use strict";
  const S = (window.synthlab ??= {});
  const $ = (id) => document.getElementById(id);
  let data = null, found = null, asking = 0;
  const chosen = new Map(); // row -> trait: one of a row at a time
  const NONE = ["lead", [], []];
  const clean = (s) => s.toLowerCase().replace(/[-_]+/g, " ");
  const words = new Map();

  function hay(key) {
    if (!data?.sounds[key]) return "";
    if (!words.has(key)) {
      const [type, genres, traits] = data.sounds[key];
      words.set(key, clean([data.types[type], ...genres.map((g) => data.genres[g]), ...traits.map((t) => data.traits[t])].join(" ")));
    }
    return words.get(key);
  }
  // a word is found where a word starts ("ep" is no "deep"); a long one anywhere
  const has = (text, w) => text.startsWith(w) || text.includes(" " + w) || (w.length > 3 && text.includes(w));

  S.finder = {
    set(d) { data = d; words.clear(); },
    fact: (key) => data?.sounds[key] || NONE,
    label: (g) => data?.labels[g] || g,
    tokens: (s) => clean(s).split(/\s+/).filter(Boolean),
    traits: () => [...chosen.values()],
    matching: () => !!found,
    passes(key, own, genre, tokens) {
      const [, genres, traits] = S.finder.fact(key);
      if (genre && !(genre.startsWith("g:") ? data?.groups[genre.slice(2)] || [] : [genre]).some((g) => genres.includes(g))) return false;
      for (const t of chosen.values()) if (!traits.includes(t)) return false;
      if (!tokens.length) return true;
      const text = clean(own) + " " + hay(key);
      return tokens.every((w) => has(text, w));
    },
    // the answer's shelf, first in the list; a swap that redrew the list
    // took it, so it is put back as the packs are
    draw(list, card) {
      for (const b of document.querySelectorAll("[data-dock-trait]"))
        b.setAttribute("aria-pressed", String(chosen.get(b.dataset.row) === b.dataset.dockTrait));
      for (const b of document.querySelectorAll("[data-dock-match]"))
        b.setAttribute("aria-pressed", String(found?.how === b.dataset.dockMatch));
      stops();
      let shelf = list.querySelector("[data-match]");
      for (const id of ["dock-expansion-status", "dock-next"]) if (found && $(id)) $(id).hidden = true;
      if ($("dock-expansion-status") && !found) $("dock-expansion-status").hidden = false;
      if (!found) return shelf?.remove();
      if (shelf?.dataset.match === found.id) return;
      shelf?.remove();
      shelf = document.createElement("section");
      shelf.className = "dock-shelf dock-match";
      shelf.dataset.match = found.id;
      shelf.dataset.shelf = "Match";
      shelf.innerHTML = '<h3 class="lib-section"><span></span> <b></b> <small></small><button type="button" class="btn btn-ghost btn-icon btn-s" data-dock-unmatch aria-label="back to every sound" title="back to every sound">✕</button></h3><ul class="sound-cards"></ul>';
      shelf.querySelector("span").textContent = found.how === "goes" ? "Goes with" : "Like";
      shelf.querySelector("b").textContent = found.name;
      for (const [source, name, layered, why] of found.sounds) shelf.lastChild.append(card(source, name, why, layered));
      list.prepend(shelf);
      window.htmx?.process(shelf);
    },
  };

  // each group of chips is one Tab stop, ← → along it (as the list is one)
  const GROUPS = ["#dock-chips", ".dock-traits", ".dock-quick"];
  const chips = (g) => [...document.querySelectorAll(g + " button")];
  function stops(at) {
    for (const g of GROUPS) {
      const all = chips(g), here = (all.includes(at) && at) || all.find((b) => b.getAttribute("aria-pressed") === "true") || all[0];
      for (const b of all) b.tabIndex = b === here ? 0 : -1;
    }
  }
  document.addEventListener("keydown", (e) => {
    const step = { ArrowRight: 1, ArrowLeft: -1 }[e.key], g = step && GROUPS.find((q) => e.target.closest?.(q));
    if (!g || e.ctrlKey || e.altKey || e.metaKey) return;
    const all = chips(g), to = all[(all.indexOf(e.target) + step + all.length) % all.length];
    e.preventDefault();
    stops(to);
    to.focus();
  });

  async function match(how) {
    if (found?.how === how) { found = null; return S.dock.apply(); }
    const mine = ++asking;
    try {
      await S.dock.index();
      const r = await fetch("/fragment/dock-match?how=" + how);
      if (!r.ok) throw Error("Could not compare the sounds.");
      const got = await r.json();
      if (mine !== asking) return; // a later press answered
      found = { ...got, how, id: String(mine) };
      S.dock.apply();
      $("sound-dock")?.scrollTo({ top: 0 });
    } catch (err) { S.toast?.(String(err.message || err), "error"); }
  }

  const folded = () => !!document.querySelector(".cockpit.dock-collapsed");
  const unfold = () => { if (folded()) document.querySelector(".dock-expand")?.click(); };
  document.addEventListener("click", (e) => {
    const b = e.target.closest?.("[data-dock-trait], [data-dock-match], [data-dock-unmatch], [data-dock-open]");
    if (!b) return;
    const d = b.dataset;
    if (d.dockTrait) {
      if (chosen.get(d.row) === d.dockTrait) chosen.delete(d.row); else chosen.set(d.row, d.dockTrait);
      S.dock.apply();
    } else if (d.dockMatch) { unfold(); void match(d.dockMatch); }
    else if ("dockUnmatch" in d) { found = null; S.dock.apply(); }
    else { unfold(); S.dock.type(d.dockOpen); }
  });
  document.addEventListener("keydown", (e) => {
    if (e.code !== "KeyB" || !e.altKey || e.ctrlKey || e.metaKey || e.shiftKey || e.repeat || !$("sound-dock")) return;
    e.preventDefault();
    const was = folded();
    document.querySelector(was ? ".dock-expand" : ".sounds-head .dock-toggle")?.click();
    if (was) $("dock-filter")?.focus();
  });
})();
