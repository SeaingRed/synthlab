// synthlab/studio/static/voicelab.js
// The Voice page's editor (voice_panel.html `#ve-form`) and the AI voice's
// box (voice_ai.html):
// - a drag over the take picks a part, a press sets the playhead, a word
//   under it picks that word (Shift: up to it); what is picked is the form's
//   `a` and `b`, which every edit posts;
// - ▶ and Space play the picked part, or on from the playhead; Delete cuts,
//   Ctrl+Z / Ctrl+Shift+Z step through the history, Escape picks nothing
//   (all with the take focused: the page's own keys are left alone);
// - the microphone's level, its time and which one (voice.js records);
// - a style or a tag pressed goes into the AI voice's box, and the words
//   Gemini wrote down (`voice-words`) with it.
// Budget: <= 135 code lines.
(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const form = () => $("ve-form"), stage = () => $("ve-stage"), len = () => +form()?.dataset.seconds || 0;
  const audio = () => form()?.querySelector("audio");
  let a = 0, b = 0, was = 0, drag = null, until = 0, raf = 0;

  function lay() {
    const s = stage(), el = s?.querySelector(".ve-pick");
    if (!s || !el) return;
    const t = len(), on = b - a > 0.01;
    $("ve-a").value = a.toFixed(4); $("ve-b").value = b.toFixed(4);
    el.hidden = !on;
    el.style.left = `${(a / t) * 100}%`; el.style.width = `${((b - a) / t) * 100}%`;
    for (const x of form().querySelectorAll("[data-ve-pick]")) x.disabled = !on;
    for (const w of form().querySelectorAll(".ve-word")) w.toggleAttribute("data-on", on && +w.dataset.b > a + 0.01 && +w.dataset.a < b - 0.01);
    $("ve-read").textContent = on ? `picked ${a.toFixed(2)} to ${b.toFixed(2)} s (${(b - a).toFixed(2)} s)` : a ? `at ${a.toFixed(2)} s` : "";
    head();
  }
  function head() {
    const s = stage(), x = audio(), i = s?.querySelector(".ve-head");
    if (i) i.style.left = `${((x && !x.paused ? x.currentTime : a) / (len() || 1)) * 100}%`;
  }
  function pick(from, to = from) { a = Math.max(0, Math.min(from, to)); b = Math.min(len(), Math.max(from, to)); lay(); }
  function follow() {
    const x = audio();
    head();
    if (!x || x.paused) { raf = 0; return; }
    if (until && x.currentTime >= until) { x.pause(); until = 0; }
    raf = requestAnimationFrame(follow);
  }
  function play() {
    const x = audio();
    if (!x) return;
    if (!x.paused) return x.pause();
    until = b - a > 0.01 ? b : 0;
    const go = () => { x.currentTime = a < len() - 0.02 ? a : 0; x.play().catch(() => {}); };
    if (x.readyState) go(); else { x.addEventListener("loadedmetadata", go, { once: true }); x.load(); }
  }
  // the player's ▶ is bench.js's: here it plays what is picked
  document.addEventListener("click", (e) => {
    const t = e.target;
    if (t.closest?.(".ve-player .player-play")) { e.stopPropagation(); play(); return; }
    const w = t.closest?.(".ve-word");
    if (w) { e.shiftKey && b > a ? pick(Math.min(a, +w.dataset.a), Math.max(b, +w.dataset.b)) : pick(+w.dataset.a, +w.dataset.b); stage().focus({ preventScroll: true }); return; }
    const how = t.closest?.("[data-vai-style]"), tag = t.closest?.("[data-vai-tag]");
    if (how) { $("vai-style").value = how.dataset.vaiStyle; $("vai-style").focus(); }
    if (tag) { const box = $("vai-text"), n = box.selectionStart; box.setRangeText(`${n && !/\s$/.test(box.value.slice(0, n)) ? " " : ""}${tag.dataset.vaiTag} `, n, box.selectionEnd, "end"); box.focus(); }
  }, true);
  document.addEventListener("play", (e) => { if (e.target === audio() && !raf) raf = requestAnimationFrame(follow); }, true);

  const time = (e) => { const r = stage().getBoundingClientRect(); return Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)) * len(); };
  document.addEventListener("pointerdown", (e) => {
    const s = e.target.closest?.("#ve-stage");
    if (!s || e.button !== 0 || !len()) return;
    drag = { from: e.shiftKey ? a : time(e), x: e.clientX, moved: e.shiftKey };
    s.setPointerCapture(e.pointerId);
    if (e.shiftKey) pick(a, time(e));
  });
  document.addEventListener("pointermove", (e) => {
    if (!drag || (!drag.moved && Math.abs(e.clientX - drag.x) < 4)) return;
    drag.moved = true;
    pick(drag.from, time(e));
  });
  document.addEventListener("pointerup", () => { if (drag && !drag.moved) { pick(drag.from); const x = audio(); if (x && !x.paused) x.currentTime = a; } drag = null; });
  document.addEventListener("keydown", (e) => {
    if (e.target.id !== "ve-stage" || !len()) return;
    const press = (sel) => form().querySelector(sel)?.click(), step = e.shiftKey ? 0.5 : 0.05;
    const k = e.key.toLowerCase(), act = (e.ctrlKey || e.metaKey) ? { z: () => press(`[hx-vals*="${e.shiftKey ? "redo" : "undo"}"]`), y: () => press('[hx-vals*="redo"]'), a: () => pick(0, len()) }[k]
      : { " ": play, delete: () => press('[value="cut"]'), backspace: () => press('[value="cut"]'), escape: () => pick(a),
        arrowleft: () => pick(a - step), arrowright: () => pick(Math.min(len(), a + step)), home: () => pick(0), end: () => pick(len()) }[k];
    if (!act) return;
    e.preventDefault(); e.stopImmediatePropagation(); act();
  }, true);

  function settle() {
    if (!form()) return;
    if (Math.abs(len() - was) > 0.005) { was = len(); a = Math.min(a, was); b = a; } // another length: what was picked is gone
    for (const s of form().querySelectorAll('select[name="pitch"], select[name="speed"]')) s.value = s.name === "pitch" ? "0" : "1"; // a step taken, not a setting
    lay();
  }
  document.addEventListener("htmx:after:settle", settle);
  document.addEventListener("DOMContentLoaded", settle);
  document.addEventListener("voice-words", (e) => { const box = $("vai-text"); if (box && e.detail?.text) { box.value = e.detail.text; box.focus({ preventScroll: true }); } });

  // an AI voice just made is heard at once
  document.addEventListener("voice-made", () => requestAnimationFrame(() => { a = b = 0; lay(); if (audio()?.paused) play(); }));

  // ---- the microphone: how loud, how long, which one ----
  async function which() {
    const sel = $("mic-in"), all = (await navigator.mediaDevices?.enumerateDevices?.() || []).filter((d) => d.kind === "audioinput" && d.label);
    if (!sel || all.length < 2) return;
    const now = sel.value;
    sel.replaceChildren(...all.map((d) => new Option(d.label.replace(/ \([0-9a-f:]+\)$/, ""), d.deviceId)));
    if (all.some((d) => d.deviceId === now)) sel.value = now;
    sel.parentElement.hidden = false;
  }
  window.synthlab ??= {};
  window.synthlab.micShow = (stream, most) => {
    const ctx = window.synthlab.getCtx?.() || new AudioContext(), src = ctx.createMediaStreamSource(stream), an = ctx.createAnalyser();
    const buf = new Float32Array(an.fftSize = 1024), t0 = performance.now(), bar = $("mic-level");
    src.connect(an);
    which().catch(() => {});
    if (bar) bar.hidden = false;
    let low = 0;
    (function tick() {
      if (!stream.active) { src.disconnect(); if (bar) { bar.hidden = true; bar.value = 0; } return; }
      an.getFloatTimeDomainData(buf);
      const peak = buf.reduce((m, v) => Math.max(m, Math.abs(v)), 0);
      if (bar) bar.value = low = Math.max(peak, low * 0.92);
      const s = (performance.now() - t0) / 1000, el = $("mic-status");
      if (el) el.textContent = `${peak > 0.98 ? "too loud: step back" : "recording"} ${s.toFixed(1)} / ${most} s`;
      requestAnimationFrame(tick);
    })();
  };
})();
