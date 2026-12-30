// synthlab/studio/static/locks.js
// The lock lane (docs/loop-and-perform.md, "The lock lane"; grids.html
// `.lockrow`, `locks.view`): a step's lock on one parameter, under Perform's
// roll and the Song drawer's (`data-post` names the route) in the velocity lane's place (html[data-roll-lane="lock"], roll.js's
// flip). This island owns
//   - the field menu (the row's label: its first item flips back to the
//     velocities; the field is per browser, `synthlab.lockField`);
//   - the bars: drawn from the row's `data-locks` for that field; a drag
//     across the lane sets each step it crosses, one post when it ends;
//     Delete / Backspace or a double-click clears a step's lock; ↑ ↓ step
//     it 5 % (an unlocked step starts at the middle), ← → walk, PageUp the
//     chance lane at the same step.
// It posts through `synthlab.post` with its own queued source (base.html
// #lock-post-from), never the #transport form: the menu is unnamed and its
// change stops here. The roll comes back by its region's watch.
// Budget: <= 98 code lines (tests/studio/test_island.py).
(() => {
  "use strict";
  const root = document.documentElement, S = () => window.synthlab || {};
  const post = (row, values) => S().post?.(row.dataset.post || "/fragment/locks", values, { source: document.getElementById("lock-post-from") });
  const keep = (v) => { try { return v === undefined ? localStorage.getItem("synthlab.lockField") : localStorage.setItem("synthlab.lockField", v); } catch { return null; } };
  const rowOf = (el) => el?.closest?.(".lockrow");
  const locksOf = (row) => { try { return JSON.parse(row.dataset.locks || "{}"); } catch { return {}; } };
  let drag = null;

  function field(row) {
    const sel = row.querySelector(".lock-field");
    return sel?.value || "";
  }
  function show(lane, x, said) {
    const on = x != null;
    lane.classList.toggle("locked", on);
    if (on) lane.querySelector(".lock-bar").style.setProperty("--v", Number(x).toFixed(3));
    lane.setAttribute("aria-valuenow", on ? Number(x).toFixed(2) : "");
    lane.setAttribute("aria-valuetext", on ? said || `${Math.round(x * 100)}%` : "no lock");
    lane.title = on ? `${lane.closest(".lockrow").querySelector(".lock-field").selectedOptions[0]?.text.replace(" ◆", "")}: ${said || ""} — double-click clears` : "no lock: the sound as it is";
  }
  function paint() {
    for (const row of document.querySelectorAll(".lockrow")) {
      const sel = row.querySelector(".lock-field"), want = keep();
      if (want && sel.querySelector(`option[value="${CSS.escape(want)}"]`)) sel.value = want;
      if (!sel.value) sel.selectedIndex = 1;
      const mine = locksOf(row)[sel.value] || {};
      for (const p of row.querySelectorAll(".lock-pill")) p.setAttribute("aria-pressed", String(p.dataset.lockPick === sel.value));
      for (const lane of row.querySelectorAll(".lock-lane")) show(lane, mine[lane.dataset.step]?.x, mine[lane.dataset.step]?.t);
    }
  }
  document.addEventListener("htmx:after:settle", paint);
  document.addEventListener("DOMContentLoaded", paint);

  // the menu: a field, or "vel" — back to the velocity lane
  window.addEventListener("input", (e) => { if (rowOf(e.target)) e.stopPropagation(); }, true);
  window.addEventListener("change", (e) => {
    const sel = e.target.closest?.(".lock-field");
    if (!sel) return;
    e.stopPropagation();
    if (!sel.value) { delete root.dataset.rollLane; sel.selectedIndex = 1; return; }
    keep(sel.value); paint();
  }, true);

  const shareAt = (lane, y) => { const r = lane.getBoundingClientRect(); return Math.max(0, Math.min(1, 1 - (y - r.top) / r.height)); };
  window.addEventListener("pointerdown", (e) => {
    const lane = e.target.closest?.(".lock-lane:not(.idle)");
    if (!lane || e.button !== 0) return;
    e.preventDefault(); e.stopPropagation();
    drag = { row: rowOf(lane), set: new Map() };
    lane.setPointerCapture(e.pointerId); lane.focus({ preventScroll: true });
    paintAt(e);
  }, true);
  function paintAt(e) {
    for (const lane of drag.row.querySelectorAll(".lock-lane:not(.idle)")) {
      const r = lane.getBoundingClientRect();
      if (e.clientX < r.left - 1 || e.clientX > r.right + 1) continue;
      const x = Math.round(shareAt(lane, e.clientY) * 1000) / 1000;
      drag.set.set(lane.dataset.step, x); show(lane, x);
    }
  }
  window.addEventListener("pointermove", (e) => { if (drag) paintAt(e); });
  window.addEventListener("pointerup", () => {
    const d = drag;
    drag = null;
    if (!d || !d.set.size || !field(d.row)) return;
    post(d.row, { field: field(d.row), step: [...d.set.keys()].join(","), x: [...d.set.values()].join(",") });
  });
  document.addEventListener("click", (e) => {
    const p = e.target.closest?.(".lock-pill");
    if (!p) return;
    const sel = rowOf(p)?.querySelector(".lock-field");
    if (sel) { sel.value = p.dataset.lockPick; sel.dispatchEvent(new Event("change", { bubbles: true })); }
  });
  document.addEventListener("dblclick", (e) => {
    const lane = e.target.closest?.(".lock-lane.locked");
    if (lane) post(rowOf(lane), { field: field(rowOf(lane)), step: lane.dataset.step, clear: "1" });
  });
  document.addEventListener("keydown", (e) => {
    const lane = e.target.closest?.(".lock-lane");
    if (!lane) return;
    const row = rowOf(lane), lanes = [...row.querySelectorAll(".lock-lane")], i = lanes.indexOf(lane), k = e.key;
    const go = (to) => { e.preventDefault(); to?.focus(); };
    if (k === "ArrowLeft" || k === "ArrowRight") return go(lanes[i + (k === "ArrowLeft" ? -1 : 1)]);
    if (k === "PageUp") { root.dataset.rollLane = "chance"; return go(row.parentElement.querySelectorAll(".chancerow .vel-lane")[i]); }
    if (lane.classList.contains("idle") || !field(row)) return;
    if (k === "Delete" || k === "Backspace") { e.preventDefault(); return void post(row, { field: field(row), step: lane.dataset.step, clear: "1" }); }
    if (k !== "ArrowUp" && k !== "ArrowDown") return;
    e.preventDefault();
    const now = lane.classList.contains("locked") ? Number(lane.getAttribute("aria-valuenow")) : 0.5;
    const x = Math.max(0, Math.min(1, Math.round((now + (k === "ArrowUp" ? 0.05 : -0.05)) * 100) / 100));
    show(lane, x); post(row, { field: field(row), step: lane.dataset.step, x: String(x) });
  });
})();
