// synthlab/studio/static/flightrec.js
// The flight recorder: the last two minutes of what the page did, kept in
// memory, saved to the studio when something goes wrong — so a bug that
// shows up "at times, after a lot of keys and settings" can be read
// afterwards instead of caught live in the console.
//
// Kept (a ring of events, nothing older than KEEP_MS):
//   - errors: uncaught, unhandled rejections, htmx's; a repeat of the same
//     message from the same place is counted, never logged again;
//   - slow frames (Long Animation Frames: the scripts behind each, and how
//     long they forced style and layout — Chrome's "[Violation] Forced
//     reflow"), longtasks where LoAF is missing;
//   - requests: path, method, status, ms;
//   - a tick a second: main-thread lag, JS heap, DOM size, the live voice's
//     load (livefx.js's `synthlab.liveLoad`), the audio context, keys held,
//     and how many keys / pointer presses / control inputs that second;
//   - every control changed (its name and value), every page change.
// Saved (POST /debug/incident, studio/flightrec.py, one JSON file in
// <data dir>/diagnostics/ with the server's timings beside it): AFTER_MS
// after a new error or a run of slow frames — so the aftermath is in it —
// at most once per GAP_MS and MAX_SAVES a page; and on "Save diagnostics"
// (the shell's #diag-btn, Ctrl+Alt+D) at once. `synthlab.flight.mark(label)`
// puts a line in the timeline from any island.
// Loaded first of the deferred scripts so it sees every other island's
// errors. Not synthlab.send: a diagnostic must not light the busy LED, toast
// a failure or swap anything into the page it is describing.
// Budget: <= 175 code lines
(() => {
  const S = (window.synthlab ||= {});
  const KEEP_MS = 120000, MAX_EVENTS = 4000, MAX_BYTES = 900000;
  const AFTER_MS = 3000, GAP_MS = 30000, MAX_SAVES = 20, MAX_ERRORS = 200;
  const JANK_MS = 200, JANK_RUN = 5, JANK_WINDOW = 10000;
  const born = Date.now();
  const log = [];
  const errors = new Map();
  let saves = 0, lastSave = -Infinity, timer = 0, pending = "";
  const now = () => Math.round(performance.now());
  const cut = (s, n) => { s = String(s ?? ""); return s.length > n ? s.slice(0, n) + "…" : s; };
  const short = (url) => cut(String(url || "").replace(location.origin, "").replace(/\?v=[0-9a-f]+/, ""), 160);

  function add(k, d) {
    log.push({ t: now(), k, ...d });
    const old = performance.now() - KEEP_MS;
    let i = 0;
    while (i < log.length && (log[i].t < old || log.length - i > MAX_EVENTS)) i++;
    if (i) log.splice(0, i);
  }

  // ---- errors -------------------------------------------------------------
  function error(kind, msg, stack, src) {
    msg = cut(msg, 500); stack = cut(stack, 3000);
    const at = src || stack.split("\n").find((l) => /:\d+:\d+/.test(l))?.trim().replace(/^at /, "") || "";
    const key = `${kind}|${msg}|${at}`, seen = errors.get(key);
    if (seen) { seen.count++; seen.last = now(); return; }
    if (errors.size >= MAX_ERRORS) return;
    errors.set(key, { kind, msg, at, stack, count: 1, first: now(), last: now() });
    add("error", { kind, msg, at });
    incident("error");
  }
  addEventListener("error", (e) => {
    if (e.target && e.target !== window) { add("resource", { tag: e.target.tagName, src: short(e.target.src || e.target.href) }); return; }
    error("uncaught", e.message, e.error?.stack, e.filename ? `${short(e.filename)}:${e.lineno}:${e.colno}` : "");
  }, true);
  addEventListener("unhandledrejection", (e) => {
    const r = e.reason;
    error("rejection", r?.message ?? r, r?.stack, "");
  });
  document.addEventListener("htmx:error", (e) => {
    const err = e.detail?.error;
    if (err?.name === "AbortError") return; // replaced or timed out: audio.js says which
    error("htmx", err?.message || err, err?.stack, short(e.detail?.ctx?.request?.action));
  });

  // ---- slow frames ----------------------------------------------------------
  const jank = [];
  function slow(ms, extra) {
    add("slow", { ms: Math.round(ms), ...extra });
    if (ms < JANK_MS) return;
    const t = now();
    jank.push(t);
    while (jank.length && jank[0] < t - JANK_WINDOW) jank.shift();
    if (jank.length >= JANK_RUN) { jank.length = 0; incident("jank"); }
  }
  const observe = (type, fn) => {
    try { new PerformanceObserver((l) => l.getEntries().forEach(fn)).observe({ type, buffered: true }); return true; } catch { return false; }
  };
  const loaf = PerformanceObserver.supportedEntryTypes?.includes("long-animation-frame") && observe("long-animation-frame", (e) => {
    const scripts = [...(e.scripts || [])].sort((a, b) => b.duration - a.duration).slice(0, 3).map((s) => ({
      ms: Math.round(s.duration), layout: Math.round(s.forcedStyleAndLayoutDuration || 0),
      fn: cut(s.sourceFunctionName, 60), src: s.sourceURL ? `${short(s.sourceURL)}:${s.sourceCharPosition}` : "(inline)", by: cut(s.invoker, 80) }));
    slow(e.duration, { block: Math.round(e.blockingDuration || 0), render: Math.round(e.renderStart ? e.startTime + e.duration - e.renderStart : 0), scripts });
  });
  if (!loaf) observe("longtask", (e) => slow(e.duration, { by: e.attribution?.[0]?.containerSrc || "" }));

  // ---- requests -------------------------------------------------------------
  const began = new WeakMap();
  document.addEventListener("htmx:before:request", (e) => { if (e.detail?.ctx) began.set(e.detail.ctx, performance.now()); });
  document.addEventListener("htmx:finally:request", (e) => {
    const ctx = e.detail?.ctx, t = ctx && began.get(ctx);
    if (!ctx || t == null) return;
    add("req", { m: ctx.request?.method || "GET", url: short(ctx.request?.action), status: ctx.response?.status || 0, ms: Math.round(performance.now() - t) });
  });

  // ---- what was played and changed -----------------------------------------
  const held = new Set();
  const count = { keys: 0, presses: 0, inputs: 0 };
  const MODS = new Set(["Control", "Alt", "Shift", "Meta", "AltGraph"]);
  addEventListener("keydown", (e) => { if (!e.repeat && !MODS.has(e.key)) { count.keys++; held.add(e.code); } }, true);
  addEventListener("keyup", (e) => held.delete(e.code), true);
  addEventListener("blur", () => held.clear());
  addEventListener("pointerdown", () => count.presses++, true);
  addEventListener("input", () => count.inputs++, true);
  addEventListener("change", (e) => {
    const el = e.target;
    if (!el?.tagName) return;
    const name = el.name || el.id || el.getAttribute?.("aria-label") || el.tagName.toLowerCase();
    const value = el.type === "checkbox" || el.type === "radio" ? el.checked : el.type === "file" ? "(file)" : el.value;
    add("change", { name: cut(name, 60), value: cut(value, 80) });
  }, true);

  // ---- the tick ---------------------------------------------------------------
  // `lag` is undefined for the part-second a save takes before it sends, so
  // the keys and inputs of the last moments are in the report
  let last = performance.now(), page = "";
  setInterval(() => {
    const t = performance.now();
    sample(Math.max(0, Math.round(t - last - 1000)));
    last = t;
  }, 1000);
  function sample(lag) {
    const t = performance.now();
    if (location.pathname !== page) { page = location.pathname; add("page", { url: page }); }
    const ctx = S.getCtx?.(), live = S.liveLoad, mem = performance.memory;
    add("tick", {
      lag, hidden: document.hidden || undefined,
      heap: mem ? Math.round(mem.usedJSHeapSize / 1048576) : undefined,
      dom: document.getElementsByTagName("*").length,
      cpu: live && t - live.at < 2000 ? live.cpu : undefined,
      voices: live && t - live.at < 2000 ? live.voices : undefined,
      engine: live && t - live.at < 2000 ? live.engines : undefined,
      audio: ctx ? ctx.state : undefined,
      held: held.size, ...count,
    });
    count.keys = count.presses = count.inputs = 0;
  }

  // ---- saving -----------------------------------------------------------------
  function report(reason) {
    sample(undefined);
    const ctx = S.getCtx?.();
    const r = {
      reason, page: location.pathname, at: new Date().toISOString(), up_s: Math.round((Date.now() - born) / 1000),
      agent: navigator.userAgent, cores: navigator.hardwareConcurrency, memory_gb: navigator.deviceMemory,
      screen: `${screen.width}x${screen.height}@${devicePixelRatio}`, loaf: !!loaf,
      audio: ctx ? { state: ctx.state, rate: ctx.sampleRate, base_ms: Math.round(ctx.baseLatency * 1000), out_ms: Math.round((ctx.outputLatency || 0) * 1000) } : null,
      errors: [...errors.values()], events: log.slice(),
    };
    let text = JSON.stringify(r);
    while (text.length > MAX_BYTES && r.events.length) { r.events = r.events.slice(Math.ceil(r.events.length / 4)); text = JSON.stringify(r); }
    return text;
  }
  async function send(reason) {
    saves++; lastSave = performance.now();
    try {
      const res = await fetch("/debug/incident", { method: "POST", body: new URLSearchParams({ report: report(reason) }) });
      return res.ok ? res.headers.get("X-Incident") || "saved" : null;
    } catch { return null; }
  }
  function incident(reason) {
    if (timer || saves >= MAX_SAVES || performance.now() - lastSave < GAP_MS) return;
    pending = reason;
    timer = setTimeout(() => { timer = 0; send(pending); }, AFTER_MS);
  }
  async function saveNow() {
    clearTimeout(timer); timer = 0;
    add("mark", { label: "saved by hand" });
    const name = await send("manual");
    S.toast?.(name ? `diagnostics saved: ${name}` : "diagnostics could not be saved — is the studio running?", name ? "done" : "error");
  }
  S.flight = { save: saveNow, mark: (label) => add("mark", { label: cut(label, 120) }), report };

  document.addEventListener("click", (e) => { if (e.target.closest?.("#diag-btn")) saveNow(); });
  addEventListener("keydown", (e) => {
    if (!e.ctrlKey || !e.altKey || e.shiftKey || e.code !== "KeyD" || e.target.closest?.("input, textarea, select, [contenteditable]")) return;
    e.preventDefault(); e.stopPropagation(); saveNow();
  }, true);
})();
