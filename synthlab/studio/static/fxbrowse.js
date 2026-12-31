// synthlab/studio/static/fxbrowse.js
// The effects browser: one list for every rack in the studio (the layers, the
// drum bus and each drum, an audio track, one take, a return, the live vocal
// chain, the booth, the master). A rack's own "+ add…" select
// (`select.fx-adder`) stays the control — the palette, the keyboard and the
// tests set it as ever — and this opens over it in place of the browser's
// long plain menu (fragments/fx_browser.html, fetched once a page):
// - only what that select offers is listed (the live vocal chain takes live
//   units alone), a chain only when every unit of it is and it fits;
// - what suits the rack (`data-for` on the select) comes first;
// - a press sets the select and fires its `change`: the rack's own post. A
//   chain is the value "chain:<key>" (`fxrack.edit_chain`).
// "+ add chain…" (`data-fx-browse="chains"`) opens it on the chains.
// Budget: <= 105 code lines.
(() => {
  "use strict";
  const $ = (id) => document.getElementById(id), $$ = (sel, el = document) => [...el.querySelectorAll(sel)];
  const pop = () => $("fx-browse"), SEL = "select.fx-adder";
  let sel = null, name = "", tab = "effects", left = 0, shut = false;

  // the rack is redrawn by its own post: the select of the same name is it
  const live = () => (sel?.isConnected ? sel : (sel = $$(SEL).find((s) => s.getAttribute("aria-label") === name) || null));
  const room = (s) => Math.max(0, (+s.dataset.max || 12) - (+s.dataset.count || 0));

  function draw() {
    const s = live(), p = pop();
    if (!s || !$("fxb-list")) return;
    const kinds = new Set([...s.options].map((o) => o.value)), fits = s.dataset.for || "";
    const words = $("fxb-q").value.toLowerCase().split(/\s+/).filter(Boolean);
    left = room(s);
    $("fxb-to").textContent = name.replace(/^add effect to /, "Add to ");
    $("fxb-room").textContent = left ? `${s.dataset.count || 0} of ${s.dataset.max || 12} used` : "full: remove one first";
    $("fxb-suits").textContent = `Good on ${s.dataset.forName || "this"}`;
    for (const b of $$("[data-fxb-tab]", p)) b.setAttribute("aria-selected", String(b.dataset.fxbTab === tab));
    const suits = p.querySelector("[data-fxb-suits]");
    for (const r of $$(".fxb-row", suits)) r.home.append(r); // back under their own headings, in order
    for (const sec of $$(".fxb-sec[data-tab]", p)) {
      sec.hidden = sec.dataset.tab !== tab;
      for (const r of $$(".fxb-row", sec).sort((a, b) => a.at - b.at)) {
        const hay = `${r.textContent} ${r.dataset.words}`.toLowerCase();
        r.hidden = !r.dataset.kinds.split(" ").every((k) => kinds.has(k)) || !words.every((w) => hay.includes(w));
        r.disabled = (+r.dataset.size || 1) > left;
        r.title = r.disabled ? `No room: it needs ${r.dataset.size || 1}, this rack has ${left} left` : "";
        sec.append(r);
        if (!words.length && !sec.hidden && fits && !r.hidden && r.dataset.for.split(" ").includes(fits)) suits.append(r);
      }
    }
    p.toggleAttribute("data-none", !$$(".fxb-sec:not([hidden]) > .fxb-row:not([hidden])", p).length);
  }
  function ready() {
    $$(".fxb-row", pop()).forEach((r, i) => { r.at = i; r.home = r.parentElement; });
    draw();
    $("fxb-q")?.focus();
  }
  async function open(s, to) {
    sel = s; name = s.getAttribute("aria-label") || ""; tab = to;
    const p = pop(), box = s.getBoundingClientRect();
    if (!p) return;
    if (!p.matches(":popover-open")) p.showPopover();
    // under the select, inside the window: above it when there is more room there
    const w = p.offsetWidth, up = innerHeight - box.bottom < 340 && box.top > innerHeight - box.bottom;
    p.style.left = `${Math.max(8, Math.min(box.left, innerWidth - w - 8))}px`;
    p.style.top = up ? "auto" : `${box.bottom + 4}px`;
    p.style.bottom = up ? `${innerHeight - box.top + 4}px` : "auto";
    p.style.maxHeight = `${Math.min(620, (up ? box.top : innerHeight - box.bottom) - 12)}px`;
    if ($("fxb-list")) { $("fxb-q").value = ""; draw(); $("fxb-q").focus(); return; }
    const r = await fetch("/fragment/fx/browser");
    if (!r.ok) return;
    p.innerHTML = await r.text();
    ready();
  }
  function pick(row, stay) {
    const s = live(), v = row.dataset.pick;
    if (!s || row.disabled) return;
    if (![...s.options].some((o) => o.value === v)) s.add(new Option(row.querySelector("b").textContent, v));
    s.value = v;
    if (!stay) pop().hidePopover();
    s.dispatchEvent(new Event("change", { bubbles: true }));
  }

  document.addEventListener("mousedown", (e) => { // (a prevented mousedown keeps the plain menu shut)
    const s = e.target.closest?.(SEL);
    if (!s || s.disabled || e.button !== 0) return;
    e.preventDefault();
    shut = pop()?.matches(":popover-open") && live() === s;
  });
  document.addEventListener("click", (e) => { // (on the click: opened on the press, its release would dismiss it)
    const s = e.target.closest?.(SEL);
    if (s && !s.disabled && !shut) return open(s, "effects");
    shut = false;
    const b = e.target.closest?.("[data-fx-browse], [data-fxb-tab], .fxb-row");
    if (!b) return;
    if (b.dataset.fxBrowse) { const s = b.closest("fieldset")?.querySelector(SEL); if (s) open(s, b.dataset.fxBrowse); }
    else if (b.dataset.fxbTab) { tab = b.dataset.fxbTab; draw(); $("fxb-q").focus(); }
    else pick(b, e.ctrlKey || e.metaKey);
  });
  document.addEventListener("input", (e) => { if (e.target.id === "fxb-q") { draw(); $("fxb-list").scrollTop = 0; } });
  document.addEventListener("keydown", (e) => {
    const s = e.target.closest?.(SEL);
    if (s && ["Enter", " ", "ArrowDown"].includes(e.key)) { e.preventDefault(); return open(s, "effects"); }
    if (!e.target.closest?.("#fx-browse") || !["ArrowDown", "ArrowUp", "Enter"].includes(e.key)) return;
    const q = e.target.id === "fxb-q", rows = $$(".fxb-sec:not([hidden]) > .fxb-row:not([hidden], :disabled)", pop());
    if (e.key === "Enter") return void (q && rows[0] && (e.preventDefault(), pick(rows[0], e.ctrlKey)));
    e.preventDefault();
    const to = (q ? -1 : rows.indexOf(e.target)) + (e.key === "ArrowDown" ? 1 : -1);
    (to < 0 ? $("fxb-q") : rows[Math.min(to, rows.length - 1)])?.focus();
  });
  document.addEventListener("htmx:after:settle", () => {
    for (const s of $$(SEL)) if (s.selectedIndex > 0) s.selectedIndex = 0; // it is a button, not a setting
    if (!pop()?.matches(":popover-open")) return;
    draw();
    if (!pop().contains(document.activeElement)) $("fxb-q")?.focus(); // (a new unit's first knob takes the keyboard)
  });
})();
