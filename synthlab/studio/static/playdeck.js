// synthlab/studio/static/playdeck.js
// The play deck on Synths: the looper, the XY pad, the performance effects
// and the bass check, one at a time over the keys or none. The tabs are in
// the play bar (fragments/play_bar.html), the panels in #play-deck
// (views/editor.html); which is open is <html data-play> (style.css shows
// it), kept in this browser. A panel put away goes on working: the looper's
// loops play round, Space still records. So its tab carries a lamp while it
// holds a loop or records, and a recording begun with the deck shut opens it.
// In the Song page's frame there is no looper, and what is open there is kept
// apart: a deck open on Synths must not eat the inspector's height.
// Budget: <= 44 code lines.
(() => {
  "use strict";
  const root = document.documentElement, framed = root.hasAttribute("data-embed"), KEY = framed ? "synthlab.playdeck.frame" : "synthlab.playdeck", $ = (id) => document.getElementById(id);
  const tabs = () => document.querySelectorAll("[data-deck-tab]");
  function paint() {
    for (const b of tabs()) {
      const on = root.dataset.play === b.dataset.deckTab;
      b.setAttribute("aria-pressed", String(on));
    }
    lamp();
  }
  function open(id) {
    if (id) root.dataset.play = id; else delete root.dataset.play;
    if (id) localStorage.setItem(KEY, id); else localStorage.removeItem(KEY);
    paint();
    window.dispatchEvent(new Event("synthlab-geometry")); // the pad's and the loops' canvases re-fit
  }
  function lamp() {
    const tab = $("pd-looper"), box = $("looper"), rec = $("looper-rec");
    if (!tab || !box) return;
    const now = rec?.dataset.state ? "rec" : box.hasAttribute("data-empty") ? "" : "loops";
    if (now === "rec" && !framed && tab.dataset.lamp !== "rec" && !root.dataset.play) open("looper");
    if (tab.dataset.lamp !== now) tab.dataset.lamp = now;
  }
  const seen = new MutationObserver(lamp);
  let box = null;
  function watch() {
    if ($("looper") !== box) {
      seen.disconnect(); box = $("looper");
      if (box) { seen.observe(box, { attributes: true, attributeFilter: ["data-empty"] }); seen.observe($("looper-rec"), { attributes: true, attributeFilter: ["data-state"] }); }
    }
    // a pick is an action: the region's morph leaves a select at what was picked, and the same one again would do nothing
    for (const s of document.querySelectorAll("#play-bar :is(.bp-beat, .bp-kit)")) s.value = "";
    paint();
  }
  document.addEventListener("click", (e) => {
    const b = e.target.closest?.("[data-deck-tab]");
    if (b) open(root.dataset.play === b.dataset.deckTab ? "" : b.dataset.deckTab);
  });
  const was = localStorage.getItem(KEY);
  if (was) root.dataset.play = was;
  document.addEventListener("DOMContentLoaded", watch);
  document.addEventListener("htmx:after:settle", watch);
  window.synthlab.playDeck = { open };
})();
