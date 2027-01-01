// synthlab/studio/static/menus.js
// The pickers: a radio group folded behind one button (param_row.html's
// `.picker`: an oscillator's wave). The radios are the setting — the form, the
// deck, MIDI learn and the page's own rules read them — and the button only
// says which is ticked: its words and its icon follow them here, whoever
// moved them (a press, an arrow, a sound loaded, a swap). A press on a choice
// shuts the popover; the arrows walk it and leave it open.
// A select shows its choice's icon the same way.
// Every other menu is the browser's own (static/menus.css, optart.py).
// Budget: <= 44 code lines.
(() => {
  "use strict";
  function say(box) {
    const btn = box.querySelector(".pick-btn"), row = box.querySelector(":checked")?.closest(".pick-row");
    if (!btn || !row) return;
    const text = row.textContent.trim();
    if (btn.textContent !== text) btn.textContent = text;
    if (btn.dataset.i !== row.dataset.i) btn.dataset.i = row.dataset.i;
  }
  // a select wears its choice's icon (menus.css draws both from `data-i`)
  function wear(sel) {
    const i = sel.selectedOptions[0]?.dataset.i || "";
    if ((sel.dataset.i || "") !== i) { if (i) sel.dataset.i = i; else delete sel.dataset.i; }
    if (!("rich" in sel.dataset) && sel.querySelector("option[data-d]")) sel.dataset.rich = "";
  }
  function all() { document.querySelectorAll(".picker").forEach(say); document.querySelectorAll("select").forEach(wear); }
  for (const t of ["input", "change"]) document.addEventListener(t, (e) => {
    const box = e.target.closest?.(".picker");
    if (box) say(box); else if (e.target.matches?.("select")) wear(e.target);
  });
  document.addEventListener("pointerup", (e) => {
    const row = e.target.closest?.(".pick-row");
    if (row) setTimeout(() => row.closest("[popover]").hidePopover()); // (after the click that ticks it)
  });
  document.addEventListener("toggle", (e) => { if (e.target.matches?.(".pick-pop") && e.newState === "open") e.target.querySelector(":checked")?.focus(); }, true);
  for (const t of ["htmx:after:settle", "DOMContentLoaded"]) document.addEventListener(t, all);
})();
