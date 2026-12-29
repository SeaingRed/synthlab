// synthlab/studio/static/livecut.js
// The cutter (routes/livetake.py, fragments/live_cutter.html; docs
// loop-and-perform.md, "The live recording"): a live recording trimmed from
// either end into a loop, exactly as it was heard.
// - Opens on `live-cut` (the recording's answer) or a Loops row's ✂ Cut
//   ([data-live-take], [data-live-cut] the cut it opens at): GET
//   /fragment/live/cutter into base.html's #live-cutter, and the clip itself.
// - THE CUT is two ends and a number of bars; the tempo is what makes them
//   whole (`tempoOf`). Nothing is stretched: another tempo, or the page's,
//   moves the END. "hold length" slides both ends together.
// - It opens on a guess (`firstCut`): over a playing loop, whole bars from
//   its first bar line; else what is heard, the bars nearest the tempo.
// - snap: the beats of what was playing (`line`), else the notes played.
// - ▶ hear loops the very samples Make loop keeps (`cut`: the server's, line
//   for line, tests/studio/test_live_take.py), and a trim is heard at once,
//   from the same place in the recording. ▷ seam: the last second first.
// - Make loop: POST /take/live/cut; "→ Looper" also puts it in the looper's
//   next empty slot (S.looper.put).
// NO named field: the fragment's controls are read by `data-cut`.
// Loaded before looper.js, letters.js and piano.js: while the wave has the
// focus its keys (Space, S, E, T, the arrows) are its own.
// Budget: <= 290 code lines (the pure half ~65, the drawing ~60, the ends and
// their gestures ~60, the controls, ▶ and Make loop ~100).

(() => {
  "use strict";
  const S = (window.synthlab ??= {});
  // ---- the pure half (run under node by the test) ------------------------------------
  const frames = (s, sr) => Math.floor(s * sr + 0.5);
  // a..b (seconds) of the channels as a loop: the last `seam` s fade into what
  // was played just before a; silence where nothing was recorded
  function cut(chs, sr, a, b, seam) {
    const lo = frames(a, sr), n = frames(b - a, sr), x = Math.min(frames(seam, sr), n >> 1);
    return chs.map((d) => {
      const out = new Float32Array(n), at = (i) => (i >= 0 && i < d.length ? d[i] : 0);
      out.set(d.subarray(lo, Math.min(d.length, lo + n)));
      for (let i = 0; i < x; i++) { const w = (i + 1) / x; out[n - x + i] = out[n - x + i] * (1 - w) + at(lo - x + i) * w; }
      return out;
    });
  }
  // where it is heard: the first and last moment over `floor` of its peak
  function edges(chs, sr, floor = 0.01) {
    const n = chs[0].length, w = Math.round(sr * 0.002), env = [];
    let top = 0;
    for (let i = 0; i < n; i += w) {
      let p = 0;
      for (const d of chs) for (let k = i; k < Math.min(n, i + w); k++) p = Math.max(p, Math.abs(d[k]));
      env.push(p); top = Math.max(top, p);
    }
    const first = env.findIndex((p) => p > floor * top), last = env.findLastIndex((p) => p > floor * top);
    return first < 0 ? [0, n / sr] : [(first * w) / sr, Math.min(n, (last + 1) * w) / sr];
  }
  const tempoOf = (a, b, bars, bb) => (bars * bb * 60) / (b - a);
  // the choice of bars whose tempo over `span` s is nearest `want` and playable; null
  function barsFor(span, want, bb, bars, [lo, hi]) {
    let best = null;
    for (const n of bars) {
      const bpm = tempoOf(0, span, n, bb), off = Math.abs(Math.log2(bpm / want));
      if (bpm >= lo - 1e-6 && bpm <= hi + 1e-6 && (!best || off < best.off)) best = { n, off };
    }
    return best?.n ?? null;
  }
  // the cut it opens on: { a, b, bars, hold }. `heard` [first, last], `secs`
  // the recording's length, `guess` a tempo off the notes or null
  function firstCut(o, heard, secs, guess) {
    const bar = (o.bar_beats * 60) / o.bpm;
    if (o.line != null) { // over a loop: whole bars from the bar line the sound begins in
      let a = o.line + Math.floor((heard[0] - o.line) / bar + 0.02) * bar;
      if (a < -1e-4) a += bar;
      const room = Math.floor((secs - a) / bar + 0.05), want = Math.ceil((heard[1] - a) / bar - 0.1);
      const fits = o.bars.filter((n) => n <= room), bars = fits.find((n) => n >= want) ?? fits.at(-1);
      if (bars) return { a: Math.max(0, a), b: Math.max(0, a) + bars * bar, bars, hold: true };
    }
    const least = (o.bar_beats * 60) / o.bpm_range[1], a = Math.min(heard[0], Math.max(0, secs - 0.05)), b = Math.max(heard[1], a + least);
    return { a, b, bars: barsFor(b - a, guess || o.bpm, o.bar_beats, o.bars, o.bpm_range) || 1, hold: false };
  }
  S.liveCut = { cut, edges, tempoOf, barsFor, firstCut };
  if (typeof document === "undefined") return;

  const pop = () => document.getElementById("live-cutter");
  let st = null; // the open cut: { data, chs, sr, secs, a, b, bars, hold, snap, seam, end, view: [t0, t1], undo, first }
  const $ = (sel) => pop()?.querySelector(sel);
  const out = (k, text) => { const o = $(`[data-cut-out="${k}"]`); if (o && o.textContent !== text) o.textContent = text; };
  const bpm = () => tempoOf(st.a, st.b, st.bars, st.data.bar_beats);
  const nice = (x) => String(Math.round(x * 100) / 100);

  async function open(take, was = "") {
    const p = pop();
    if (!p || !take) return;
    stop();
    await htmx.ajax("GET", `/fragment/live/cutter?take=${encodeURIComponent(take)}&cut=${encodeURIComponent(was)}`, { target: p, swap: "innerHTML", source: document.getElementById("post-from") }).catch(() => {});
    const box = p.querySelector("[data-cutter]");
    if (!box) return;
    const data = JSON.parse(box.dataset.cutter);
    S.ensureCtx();
    let buf;
    try { buf = await S.fetchBuffer(data.url, "That recording is no longer in the clips."); } catch (err) { return S.toast?.(String(err?.message || err), "error"); }
    const chs = Array.from({ length: buf.numberOfChannels }, (_x, i) => buf.getChannelData(i)), on = data.notes.map((n) => n[0]);
    const heard = edges(chs, buf.sampleRate), guess = S.shaper?.guessTempo?.(on.map((t) => t - heard[0]), heard[1] - heard[0], data.bar_beats);
    const first = data.at ? { ...data.at, hold: false } : firstCut(data, heard, buf.duration, guess);
    st = { data, chs, sr: buf.sampleRate, secs: buf.duration, heard, seam: 0.01, snap: data.line != null, end: "a", undo: [], view: [0, buf.duration], ...first };
    st.first = snapshot();
    ctl("seam").value = String(Math.round(st.seam * 1000));
    if (!p.matches(":popover-open")) p.showPopover();
    wave = null;
    act("all");
    $("[data-cut-wave]")?.focus({ preventScroll: true });
  }
  function close() { stop(); st = null; const p = pop(); if (p?.matches(":popover-open")) p.hidePopover(); }
  const ctl = (k) => $(`[data-cut="${k}"]`);
  const snapshot = () => JSON.stringify({ a: st.a, b: st.b, bars: st.bars, hold: st.hold });
  const edit = (fn) => { const was = snapshot(); fn(); if (snapshot() !== was) { st.undo.push(was); if (st.undo.length > 80) st.undo.shift(); } draw(); rehear(); };

  // ---- the ends ------------------------------------------------------------------------
  const least = () => (st.data.bar_beats * 60) / st.data.bpm_range[1]; // a bar at the fastest tempo
  const last = () => st.secs + st.data.pad;
  function setLength(len) { st.b = Math.min(last(), st.a + len); fitBars(); }
  function fitBars() { // the bars as they are while their tempo plays; else the nearest that do
    const [lo, hi] = st.data.bpm_range, now = bpm();
    if (now < lo - 1e-6 || now > hi + 1e-6) st.bars = barsFor(st.b - st.a, Math.min(hi, Math.max(lo, now)), st.data.bar_beats, st.data.bars, [lo, hi]) || st.bars;
  }
  function move(which, t, len = st.b - st.a) {
    if (st.hold || which === "both") {
      const a = Math.max(0, Math.min(which === "b" ? t - len : t, last() - len, st.secs - 0.05));
      st.a = a; st.b = a + len;
    } else if (which === "a") st.a = Math.max(0, Math.min(t, st.b - least()));
    else st.b = Math.min(last(), Math.max(t, st.a + least()));
    fitBars();
  }
  function snapped(t, alt) {
    if (st.snap === !!alt) return t;
    const step = 60 / st.data.bpm, line = st.data.line, near = 12 * (st.view[1] - st.view[0]) / width();
    const marks = line != null ? [line + Math.round((t - line) / step) * step] : [...st.data.notes.map((n) => n[0]), ...st.heard];
    const best = marks.reduce((x, y) => (Math.abs(y - t) < Math.abs(x - t) ? y : x), Infinity);
    return line != null || Math.abs(best - t) < near ? best : t;
  }

  // ---- the drawing ---------------------------------------------------------------------
  const H = 168, RULER = 14;
  let wave = null, drag = null; // the waveform's path for one view and width, reused while an end moves
  const width = () => Math.max(320, $("[data-cut-wave]")?.clientWidth || 320);
  const xOf = (t) => ((t - st.view[0]) / (st.view[1] - st.view[0])) * width();
  const tOf = (x) => st.view[0] + (x / width()) * (st.view[1] - st.view[0]);
  function path(w) {
    const key = `${w}|${st.view}`, mid = RULER + (H - RULER) / 2, up = [], down = [];
    if (wave?.key === key) return wave.d;
    for (let x = 0; x < w; x++) {
      const i0 = Math.max(0, Math.floor(tOf(x) * st.sr)), i1 = Math.min(st.chs[0].length, Math.max(i0 + 1, Math.floor(tOf(x + 1) * st.sr)));
      let lo = 0, hi = 0;
      for (const d of st.chs) for (let i = i0; i < i1; i++) { if (d[i] < lo) lo = d[i]; if (d[i] > hi) hi = d[i]; }
      up.push(`${x},${(mid - hi * (mid - RULER) - 0.4).toFixed(1)}`); down.push(`${x},${(mid - lo * (mid - RULER) + 0.4).toFixed(1)}`);
    }
    wave = { key, d: `M${up.join("L")}L${down.reverse().join("L")}Z` };
    return wave.d;
  }
  function draw() {
    const box = $("[data-cut-wave]");
    if (!box || !st) return;
    const w = width(), parts = [], beat = (st.b - st.a) / (st.bars * st.data.bar_beats);
    const rect = (x, y, rw, h, cls, extra = "") => parts.push(`<rect x="${x.toFixed(1)}" y="${y}" width="${Math.max(0, rw).toFixed(1)}" height="${h}" class="${cls}"${extra}/>`);
    rect(xOf(st.a), 0, xOf(st.b) - xOf(st.a), H, "shp-loop", ' data-end="both"');
    for (let k = 0; k * beat <= st.b - st.a + 1e-6; k++) {
      const x = xOf(st.a + k * beat), bar = k % st.data.bar_beats === 0;
      rect(x, bar ? 0 : RULER, 1, H, bar ? "shp-bar" : "shp-beat");
      if (bar && k / st.data.bar_beats < st.bars) parts.push(`<text x="${(x + 4).toFixed(1)}" y="10" class="shp-num">${k / st.data.bar_beats + 1}</text>`);
    }
    parts.push(`<path d="${path(w)}" class="cut-path"/>`);
    const pitches = st.data.notes.map((n) => n[2]), lo = Math.min(...pitches), span = Math.max(12, Math.max(...pitches) - lo);
    for (const [t, d, m, , other] of st.data.notes) rect(xOf(t), H - 6 - ((m - lo) / span) * (H * 0.4), Math.max(2, xOf(t + d) - xOf(t)), 3, `cut-note${other ? " other" : ""}`);
    rect(0, 0, xOf(st.a), H, "shp-off"); rect(xOf(st.b), 0, w - xOf(st.b), H, "shp-off");
    for (const k of ["a", "b"]) {
      const x = xOf(st[k]);
      rect(x - 1.5, 0, 3, H, `shp-handle${st.end === k ? " on" : ""}`);
      rect(k === "a" ? x - 1.5 : x - 10.5, 0, 12, RULER, "shp-handle"); // its flag, inside the loop
      rect(x - 7, 0, 14, H, "cut-grip", ` data-end="${k}"`);
    }
    parts.push(`<rect class="shp-cursor" data-cut-head x="-9" y="0" width="1.5" height="${H}"/>`);
    box.innerHTML = `<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${H}" viewBox="0 0 ${w} ${H}">${parts.join("")}</svg>`;
    out("len", `${nice(st.b - st.a)} s of ${nice(st.secs)} s`);
    out("size", `${st.bars} bar${st.bars === 1 ? "" : "s"} at ${nice(bpm())} bpm`);
    out("seam", `${Math.round(st.seam * 1000)} ms`);
    const field = ctl("bpm"), [min, max] = st.data.bpm_range;
    if (document.activeElement !== field) field.value = nice(bpm());
    for (const b of pop().querySelectorAll("[data-cut-bars]")) {
      const n = +b.dataset.cutBars, at = st.hold ? st.a + (st.b - st.a) * (n / st.bars) <= last() + 1e-6 : tempoOf(st.a, st.b, n, st.data.bar_beats) <= max + 1e-6 && tempoOf(st.a, st.b, n, st.data.bar_beats) >= min - 1e-6;
      b.setAttribute("aria-pressed", String(n === st.bars)); b.disabled = !at;
    }
    for (const k of ["snap", "hold"]) $(`[data-cut-do="${k}"]`).setAttribute("aria-pressed", String(st[k]));
  }
  // what there is to see: the recording (and a loop running past it) with room to grab an end at either edge
  const whole = () => { const end = Math.max(st.secs, st.b), room = end * 0.02; return [-room, end + room]; };
  function zoom(t, by) { // about the moment t
    const [v0, v1] = st.view, [w0, w1] = whole(), span = Math.min(w1 - w0, Math.max(0.05, (v1 - v0) * by)), v = t - ((t - v0) / (v1 - v0)) * span;
    look(v, span);
  }
  function look(v, span) { const [w0, w1] = whole(), a = Math.max(w0, Math.min(v, w1 - span)); st.view = [a, a + span]; draw(); }

  // ---- ▶: the very samples Make loop keeps ---------------------------------------------
  let hearing = null, again = 0; // { src, gain, at, a, len, spec }
  const place = () => { const h = hearing, t = S.getCtx().currentTime - h.at; return h.a + (((t % h.len) + h.len) % h.len); }; // the recording's second under the playhead
  function sound(from) {
    const c = S.getCtx(), chs = cut(st.chs, st.sr, st.a, st.b, st.seam), buf = c.createBuffer(chs.length, chs[0].length, st.sr);
    chs.forEach((d, i) => buf.copyToChannel(d, i));
    const src = c.createBufferSource(), gain = c.createGain(), t = c.currentTime + 0.01, len = buf.duration, off = Math.max(0, Math.min(len - 0.001, from - st.a));
    src.buffer = buf; src.loop = true;
    gain.gain.setValueAtTime(0, t); gain.gain.linearRampToValueAtTime(1, t + 0.006);
    src.connect(gain).connect(S.getMaster()); src.start(t, off);
    if (hearing) { hearing.gain.gain.setTargetAtTime(0, t, 0.002); hearing.src.stop(t + 0.03); }
    hearing = { ...hearing, src, gain, at: t - off, a: st.a, len };
  }
  function hear(from = st.a) {
    S.ensureCtx(); S.getCtx().resume?.();
    const fresh = !hearing;
    if (fresh) { // no layer: the page's own loop stops (it is in the recording)
      const spec = { kind: "Cutter", label: "the recording as cut, looped", stop, pos: () => ({ text: "", frac: hearing ? (place() - hearing.a) / hearing.len : 0 }) };
      S.transport?.claim("cutter", spec);
      sound(from); hearing.spec = spec; requestAnimationFrame(head);
    } else sound(from);
    $('[data-cut-do="hear"]')?.setAttribute("aria-pressed", "true");
  }
  function rehear() { if (!hearing) return; clearTimeout(again); again = setTimeout(() => { if (hearing && st) { const t = place(); sound(t >= st.a && t < st.b ? t : st.a); } }, 90); }
  function stop() {
    const h = hearing;
    hearing = null; clearTimeout(again);
    if (h) { try { h.src.stop(); } catch { /* ended */ } S.transport?.release("cutter", h.spec); }
    $('[data-cut-do="hear"]')?.setAttribute("aria-pressed", "false"); $("[data-cut-head]")?.setAttribute("x", "-9");
  }
  function head() { if (!hearing || !st) return; $("[data-cut-head]")?.setAttribute("x", xOf(place()).toFixed(1)); requestAnimationFrame(head); }

  // ---- the actions ---------------------------------------------------------------------
  function act(what) {
    if (what === "hear") return hearing ? stop() : hear();
    if (what === "seam") return hear(Math.max(st.a, st.b - 1));
    if (what === "undo") { const s = st.undo.pop(); if (s) { Object.assign(st, JSON.parse(s)); draw(); rehear(); } return; }
    if (what === "reset") return edit(() => Object.assign(st, JSON.parse(st.first)));
    if (what === "snap") { st.snap = !st.snap; return draw(); }
    if (what === "hold") return edit(() => { st.hold = !st.hold; });
    if (what === "all") return look(whole()[0], whole()[1] - whole()[0]);
    if (what === "fit") return look(st.a - (st.b - st.a) * 0.05, (st.b - st.a) * 1.1);
    if (what === "trim") return edit(() => { st.hold = false; st.a = st.heard[0]; st.b = Math.max(st.heard[1], st.a + least()); st.bars = barsFor(st.b - st.a, st.data.bpm, st.data.bar_beats, st.data.bars, st.data.bpm_range) || st.bars; });
    if (what === "page") return edit(() => { st.bars = barsFor(st.b - st.a, st.data.page_bpm, st.data.bar_beats, st.data.bars, st.data.bpm_range) || st.bars; setLength((st.bars * st.data.bar_beats * 60) / st.data.page_bpm); st.hold = true; });
    if (!hearing) return S.toast?.("▶ hear it first: the ends go where the playhead is.");
    const t = place(); // [ and ]: a hair late, as a hand is — snap puts it on the beat
    edit(() => { st.end = what === "start" ? "a" : "b"; move(st.end, snapped(t)); });
  }
  function bars(n) { edit(() => { if (st.hold) { const len = (st.b - st.a) * (n / st.bars); st.bars = n; st.b = st.a + len; } else st.bars = n; }); }
  async function make(where) {
    const form = new FormData(), s = st, n = st.bars;
    for (const [k, v] of Object.entries({ take: s.data.take, a: s.a, b: s.b, bars: n, seam: s.seam })) form.append(k, String(v));
    stop();
    const res = await S.send("/take/live/cut", form, { refused: "The cut was refused." });
    if (!res) return;
    if (st === s) close();
    if (where === "looper") S.looper?.put?.(decodeURIComponent(res.headers.get("X-Clip-Name") || ""), n);
  }

  document.addEventListener("live-cut", (e) => void open(e.detail?.take));
  document.addEventListener("click", (e) => {
    const t = e.target instanceof Element ? e.target : null, row = t?.closest("[data-live-take]");
    if (row) return void open(row.dataset.liveTake, row.dataset.liveCut);
    if (!st || !t?.closest("#live-cutter")) return;
    const b = t.closest("[data-cut-do], [data-cut-bars], [data-cut-make], [data-cut-close]");
    if (!b) return;
    if (b.dataset.cutDo) act(b.dataset.cutDo); else if (b.dataset.cutBars) bars(+b.dataset.cutBars); else if (b.dataset.cutMake != null) void make(b.dataset.cutMake); else close();
  });
  document.addEventListener("input", (e) => { if (st && e.target?.dataset?.cut === "seam") { st.seam = Number(e.target.value) / 1000; out("seam", `${e.target.value} ms`); rehear(); } });
  document.addEventListener("change", (e) => {
    const v = Number(e.target?.value), k = e.target?.dataset?.cut;
    if (st && k === "bpm" && v >= st.data.bpm_range[0] && v <= st.data.bpm_range[1]) edit(() => setLength((st.bars * st.data.bar_beats * 60) / v));
  });
  const inWave = (e) => st && e.target instanceof Element && e.target.closest("[data-cut-wave]");
  document.addEventListener("pointerdown", (e) => {
    const box = e.button === 0 && inWave(e);
    if (!box) return;
    const left = box.getBoundingClientRect().left + box.clientLeft, t = tOf(e.clientX - left), end = e.target.dataset?.end || "";
    drag = { end, left, x: e.clientX, off: t - (end === "b" ? st.b : st.a), len: st.b - st.a, was: snapshot(), t, moved: false };
    if (end && end !== "both") st.end = end;
    box.setPointerCapture(e.pointerId); box.focus({ preventScroll: true }); e.preventDefault();
  });
  document.addEventListener("pointermove", (e) => {
    if (!drag || !st || (!drag.moved && Math.abs(e.clientX - drag.x) < 3)) return;
    drag.moved = true;
    if (!drag.end) return;
    move(drag.end, snapped(Math.max(0, tOf(e.clientX - drag.left) - drag.off), e.altKey), drag.len);
    draw(); rehear();
  });
  document.addEventListener("pointerup", () => {
    const d = drag;
    drag = null;
    if (!d || !st) return;
    if (d.moved) { if (d.was !== snapshot()) st.undo.push(d.was); } else if (d.t >= st.a && d.t < st.b && (!d.end || d.end === "both")) hear(d.t);
    draw();
  });
  document.addEventListener("wheel", (e) => {
    const box = inWave(e);
    if (!box) return;
    e.preventDefault();
    const by = e.deltaY || e.deltaX;
    if (e.shiftKey) look(st.view[0] + Math.sign(by) * (st.view[1] - st.view[0]) * 0.1, st.view[1] - st.view[0]);
    else zoom(tOf(e.clientX - box.getBoundingClientRect().left), by > 0 ? 1.2 : 1 / 1.2);
  }, { passive: false });
  window.addEventListener("keydown", (e) => {
    if (!st || !e.target?.closest?.("#live-cutter") || S.isTypingTarget?.(e.target)) return;
    const k = e.key, mod = e.ctrlKey || e.metaKey, wave = inWave(e);
    if (k === "Escape") close();
    else if (mod && k.toLowerCase() === "z") act("undo");
    else if (mod || e.altKey || !wave) return;
    else if (k === " ") act("hear");
    else if (k === "[" || k === "]") act(k === "[" ? "start" : "end");
    else if (k === "t") act("trim");
    else if (k === "s" || k === "e") { st.end = k === "s" ? "a" : "b"; draw(); }
    else if (k === "ArrowLeft" || k === "ArrowRight") edit(() => move(st.end, st[st.end] + (k === "ArrowLeft" ? -1 : 1) * (e.shiftKey ? 0.001 : 0.01)));
    else return;
    e.preventDefault(); e.stopImmediatePropagation();
  }, true);
  for (const ev of ["resize", "synthlab-geometry"]) window.addEventListener(ev, () => st && draw());
})();
