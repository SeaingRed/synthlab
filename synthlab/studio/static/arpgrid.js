// synthlab/studio/static/arpgrid.js
// The arp on the grid (docs/loop-and-perform.md, "The arp on the grid"):
// the grid arp's notes drawn over the chord (grids.html `note_grid`'s
// `.arp-hit`s, `arrange.arp_view`) and the pattern's strip under the roll
// (transport.html `.arp-strip`). This island owns
//   - the switch: what the roll edits, the chord or the arp (per browser,
//     on <html data-arp-edit>); Arp turns the grid arp to "▦ pattern";
//   - in Arp mode, a hit's gestures: drag up / down = its step's transpose
//     in key (the server counts the rows moved in tones: `from` / `to`),
//     drag its end = the step's gate, a click = rest the step; hovering
//     one lights every hit of its step and its column in the strip;
//   - the strip: a step's on / rest, its bar (one of vel / gate / chance /
//     repeats, the switch beside it) dragged or ↑ ↓, and the settings.
// It posts one step at a time (`/fragment/arp/step`) or the settings
// (`/fragment/arp/pattern`) through `synthlab.post`, never with the
// #transport form: the strip's controls are unnamed and their input /
// change events stop here. The roll comes back by its region's watch.
// It loads after roll.js.
// Budget: <= 125 code lines (tests/studio/test_island.py).
(() => {
  "use strict";
  const root = document.documentElement, S = () => window.synthlab || {};
  // its own source, queued (base.html #arp-post-from): the shared one drops a post while one is out
  const send = (path, values) => S().post?.(path, values, { source: document.getElementById("arp-post-from") });
  const store = (k, v) => { try { return v === undefined ? localStorage.getItem(k) : v === null ? localStorage.removeItem(k) : localStorage.setItem(k, v); } catch { return null; } };
  const keep = (v) => store("synthlab.arpEdit", v);
  // the mode the switch turned the grid arp from: Chord puts it back unless the arp was edited since
  const from = (v) => store("synthlab.arpFrom", v);
  const post = (path, values) => { from(null); return send(path, values); };
  const RANGE = { vel: [0, 1], gate: [0.05, 1], chance: [0, 1], rep: [1, 4] };
  let lane = "vel", held = false; // held: a hit or a bar is being dragged
  const stepEl = (i) => document.querySelector(`.arp-step[data-i="${i}"]`);
  const share = (l, v) => (v - RANGE[l][0]) / (RANGE[l][1] - RANGE[l][0]);
  const valueOf = (l, s) => { const [lo, hi] = RANGE[l], v = lo + Math.max(0, Math.min(1, s)) * (hi - lo); return l === "rep" ? Math.round(v) : Math.round(v * 100) / 100; };
  const said = (l, v) => (l === "rep" ? `${v}×` : `${Math.round(v * 100)}%`);

  function mode(m) {
    root.dataset.arpEdit = m;
    for (const b of document.querySelectorAll("button[data-arp-edit]")) b.setAttribute("aria-pressed", String(b.dataset.arpEdit === m));
  }
  function showBar(b, v) {
    b.style.setProperty("--v", share(lane, v).toFixed(3));
    b.setAttribute("aria-valuenow", share(lane, v).toFixed(2));
    b.setAttribute("aria-valuetext", said(lane, v));
  }
  function paint() {
    mode(root.dataset.arpEdit || "chord");
    for (const b of document.querySelectorAll("[data-arp-lane]")) b.setAttribute("aria-pressed", String(b.dataset.arpLane === lane));
    for (const st of document.querySelectorAll(".arp-step")) showBar(st.querySelector(".arp-bar"), Number(st.dataset[lane]));
  }
  mode(keep() === "arp" ? "arp" : "chord");
  document.addEventListener("htmx:after:settle", paint);
  document.addEventListener("DOMContentLoaded", paint);

  // every hit of a step lit, and its column in the strip
  function lit(i) {
    for (const x of document.querySelectorAll(".arp-hit.sib, .arp-step.lit")) x.classList.remove("sib", "lit");
    if (i == null) return;
    for (const x of document.querySelectorAll(`.arp-hit[data-i="${i}"]`)) x.classList.add("sib");
    stepEl(i)?.classList.add("lit");
  }
  document.addEventListener("pointerover", (e) => { const h = e.target.closest?.(".arp-hit, .arp-step"); if (h) lit(h.dataset.i); });
  document.addEventListener("pointerout", (e) => { if (!held && e.target.closest?.(".arp-hit, .arp-step")) lit(null); });

  document.addEventListener("click", (e) => {
    const sw = e.target.closest?.("button[data-arp-edit]"); // (<html> carries data-arp-edit too)
    if (sw) {
      keep(sw.dataset.arpEdit); mode(sw.dataset.arpEdit);
      const sel = document.querySelector('#transport select[name="arp_mode"]');
      if (sw.dataset.arpEdit === "arp" && sel && sel.value !== "pattern") { send("/fragment/arp/pattern", { action: "grid" }); from(sel.value); }
      else if (sw.dataset.arpEdit === "chord" && from()) { send("/fragment/arp/pattern", { action: "ungrid", to: from() }); from(null); }
      return;
    }
    const ln = e.target.closest?.("[data-arp-lane]");
    if (ln) { lane = ln.dataset.arpLane; paint(); return; }
    const n = e.target.closest?.("[data-arp-n]");
    if (n) {
      const k = document.querySelectorAll(".arp-step").length + Number(n.dataset.arpN);
      if (k >= 1 && k <= 16) post("/fragment/arp/pattern", { n: k });
      return;
    }
    const on = e.target.closest?.(".arp-on");
    if (on) post("/fragment/arp/step", { i: on.closest(".arp-step").dataset.i, on: on.closest(".arp-step").classList.contains("rest") ? 1 : 0 });
  });
  // the settings post on their own: the #transport form never sees them
  window.addEventListener("input", (e) => { if (e.target.closest?.(".arp-strip")) e.stopPropagation(); }, true);
  window.addEventListener("change", (e) => {
    if (e.target.name === "arp_mode") from(null); // the mode set by hand: the switch no longer owns it
    const f = e.target.closest?.("[data-arp-set]");
    if (!f) return;
    e.stopPropagation();
    post("/fragment/arp/pattern", { [f.dataset.arpSet]: f.value });
  }, true);

  // a hit dragged (Arp mode: in Chord mode the hits take no pointer): up or
  // down to another row, by its end to another gate; a click rests the step
  S().drag(".arp-hit", (h, e) => {
    e.preventDefault(); e.stopPropagation();
    if (root.dataset.arpEdit !== "arp") return null;
    const r = h.getBoundingClientRect(), end = e.clientX > r.right - 8, i = h.dataset.i, was = h.style.width;
    const width = (dx) => Math.max(4, r.width + dx), still = () => { held = false; h.classList.remove("dragging"); };
    held = true; h.classList.add("dragging"); lit(i);
    return {
      slop: 3,
      move(_e, dx, dy) { if (end) h.style.width = `${width(dx)}px`; else h.style.translate = `0 ${dy}px`; },
      end(e2, moved) {
        still();
        if (!moved) return post("/fragment/arp/step", { i, on: 0 });
        if (end) {
          const gate = Number(stepEl(i)?.dataset.gate || 0.9);
          return post("/fragment/arp/step", { i, gate: Math.max(0.05, Math.min(1, (gate * width(e2.clientX - e.clientX)) / r.width)).toFixed(3) });
        }
        h.style.visibility = "hidden";
        const to = document.elementFromPoint(e2.clientX, e2.clientY)?.closest(".gridrow")?.querySelector(".rowlabel[data-pitch]")?.dataset.pitch;
        h.style.visibility = "";
        if (to && to !== h.dataset.pitch) post("/fragment/arp/step", { i, from: h.dataset.pitch, to });
        else h.style.translate = "";
      },
      cancel() { still(); h.style.translate = ""; h.style.width = was; },
    };
  }, { first: true });
  // a bar of the strip: the lane's value, where the pointer is
  S().drag(".arp-bar", (b, e) => {
    e.preventDefault(); e.stopPropagation();
    const i = b.closest(".arp-step").dataset.i;
    let v = 0;
    const move = (at) => {
      const r = b.getBoundingClientRect();
      v = valueOf(lane, 1 - (at.clientY - r.top) / r.height);
      showBar(b, v);
    };
    held = true; move(e);
    return { move, end() { held = false; post("/fragment/arp/step", { i, [lane]: v }); }, cancel() { held = false; paint(); } };
  }, { first: true });
  // a bar's keys: ↑ ↓ a step of its value (5 %, a repeat), Home / End its ends
  document.addEventListener("keydown", (e) => {
    const b = e.target.closest?.(".arp-bar");
    if (!b || !["ArrowUp", "ArrowDown", "Home", "End"].includes(e.key)) return;
    e.preventDefault();
    const st = b.closest(".arp-step"), now = Number(st.dataset[lane]), by = lane === "rep" ? 1 : 0.05;
    const [lo, hi] = RANGE[lane];
    const v = e.key === "Home" ? lo : e.key === "End" ? hi : Math.max(lo, Math.min(hi, now + (e.key === "ArrowUp" ? by : -by)));
    st.dataset[lane] = String(v); showBar(b, v);
    post("/fragment/arp/step", { i: st.dataset.i, [lane]: v });
  });
})();
