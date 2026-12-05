// synthlab/studio/static/looper.js
// The live looper on the Synths page (fragments/looper.html; docs synths.md,
// "The looper"): twelve slots, A-L, each a loop of what the keys played,
// recorded on the loop's bar lines and played round until stopped, at its
// own level — a whole song played live, layer on layer.
// - Space (while "Space records" is lit, synthlab.looperSpace; never from a
//   field, a button, a dialog or the letters layout's held Space): on the
//   selected empty slot, record — the take starts on the next bar line
//   (nothing playing: the page's ▶ first); again, stop, rounded up to the
//   bar line ahead; the selection moves to the next empty slot. On a filled
//   slot Space plays or stops it at the next bar. Shift+Space stays the
//   transport's stop-everything. A click selects a slot.
// - What it hears: the key bus (keys.js keyTap, or the talkbox's voice), as
//   ⏺ Rec does — never the beat, never its own loops (they play to the
//   master). Its own recorder (looprec-worklet.js) holds raw samples between
//   two context frames, cut as heard (the output latency later); a take is
//   whole bars, never past limits.MAX_KEY_TAKE_SECONDS (data-max-seconds).
// - The first repeat is seamless: at the stop the samples in hand are
//   peeked and start as a one-shot on the end bar line; when the last ones
//   arrive the looping source takes over at the same place.
// - Each loop is kept as a keys take (POST /take/keys: its WAV, the notes
//   heard over it from keyrec.js's pool, bpm, bars) — in the Loops list too;
//   the slot remembers the clip it became (X-Clip-Name).
// - Playback: one looping AudioBufferSourceNode a slot through its gain (the
//   level, 0..1.5, smoothed 7 ms) to the master. The transport stopping stops
//   them; ▶ again brings the ones that were playing back at the first bar.
// - The set: from the first take's first bar, a log of each slot's play /
//   stop / level in the set's bars (the clock stands while nothing plays).
//   "Keep set → Song" posts it (POST /looper/song: sections, a lane a slot).
//   Slots and log are kept per browser (synthlab.looper), audio refetched
//   from the clips.
// Budget: <= 250 code lines.

(() => {
  "use strict";
  const S = (window.synthlab ??= {});
  const KEY = "synthlab.looper", SPACE = "synthlab.looperSpace", LET = "ABCDEFGHIJKL", MAX_LOG = 4096;
  const $ = (id) => document.getElementById(id), root = () => $("looper");
  const slots = [...LET].map((letter) => ({ letter, clip: "", bars: 0, level: 1, buf: null, src: null, gain: null, on: false }));
  let set = { live: false, log: [], base: 0, ref: null, bar: 2, bpm: 120 }, rec = null, sel = 0, node = null, nodeCtx = null, from = null, was = false;
  const r3 = (x) => Math.round(x * 1000) / 1000, ctx = () => S.getCtx?.();
  const spaceOn = () => localStorage.getItem(SPACE) === "1";
  const filled = (s) => !!(s.buf || s.clip);
  const barLen = () => (S.barBeats?.() || 4) * 60 / (S.tempo?.() || 120);
  const maxSec = () => Number(root()?.dataset.maxSeconds) || 60;
  const setAt = (t) => (set.ref == null ? set.base : set.base + (t - set.ref) / set.bar);

  // ---- kept per browser ----------------------------------------------------
  function save() {
    const t = ctx()?.currentTime ?? 0;
    try {
      localStorage.setItem(KEY, JSON.stringify({ slots: slots.map(({ clip, bars, level }) => ({ clip, bars, level })),
        log: set.log, base: set.live ? setAt(t) : 0, bar: set.bar, bpm: set.bpm, live: set.live }));
    } catch {}
  }
  try {
    const d = JSON.parse(localStorage.getItem(KEY) || "null");
    if (d) {
      d.slots?.forEach((x, i) => slots[i] && Object.assign(slots[i], { clip: String(x.clip || ""), bars: +x.bars || 0, level: +x.level || 0 }));
      set = { ...set, live: !!d.live, log: Array.isArray(d.log) ? d.log : [], base: +d.base || 0, bar: +d.bar || 2, bpm: +d.bpm || 120 };
    }
  } catch {}

  // ---- the set's log --------------------------------------------------------
  function log(op, s, t, v) {
    if (!set.live) return;
    const bar = Math.round(setAt(t) * 16) / 16, last = set.log[set.log.length - 1];
    if (op === "level" && last?.op === "level" && last.slot === s.letter && last.bar === bar) { last.v = v; return; }
    if (set.log.length >= MAX_LOG) return S.toast?.("The set's log is full: keep it to the Song, or start a new set.");
    set.log.push(op === "stop" ? { bar, slot: s.letter, op } : { bar, slot: s.letter, op, v: r3(v) });
  }
  function begin(at) { set = { live: true, log: [], base: 0, ref: at, bar: barLen(), bpm: S.tempo?.() || 120 }; }

  // ---- playback --------------------------------------------------------------
  function gainOf(s) {
    const c = ctx();
    if (!s.gain || s.gain.context !== c) { s.gain = c.createGain(); s.gain.gain.value = s.level; }
    s.gain.connect(S.getMaster());
    return s.gain;
  }
  function startSrc(s, at, offset = 0) {
    const c = ctx(), src = c.createBufferSource();
    src.buffer = s.buf; src.loop = true; src.connect(gainOf(s));
    src.start(Math.max(at, c.currentTime), offset % s.buf.duration);
    s.src = src;
  }
  function stopSrc(s, at = 0) { try { s.src?.stop(at); } catch {} s.src = null; }
  async function load(s) {
    if (s.buf || !s.clip) return !!s.buf;
    try { s.buf = await S.fetchBuffer(`/clip/${encodeURIComponent(s.clip)}.wav`, `Slot ${s.letter}'s loop is no longer in the clips.`); }
    catch (err) { S.toast?.(String(err?.message || err), "error"); }
    return !!s.buf;
  }
  // the page's ▶, and wait for its clock
  async function transportOn() {
    if (S.isPlaying?.()) return true;
    document.querySelector('#view [data-keys="Space"][data-player]:not([disabled])')?.click();
    for (let k = 0; k < 100 && !(S.isPlaying?.() && S.nextBar?.() != null); k++) await new Promise((ok) => setTimeout(ok, 30));
    if (S.isPlaying?.()) return true;
    S.toast?.("Press ▶ first: the looper plays on the loop's bar lines.");
    return false;
  }
  async function toggle(i) {
    const s = slots[i];
    if (s.on) {
      s.on = false;
      if (S.isPlaying?.()) { const at = S.nextBar(ctx().currentTime, 0.05); stopSrc(s, at); log("stop", s, at); }
      else stopSrc(s);
      return paint();
    }
    S.ensureCtx?.();
    if (!(await load(s)) || !(await transportOn())) return;
    const at = S.nextBar(ctx().currentTime, 0.05);
    if (!set.live) begin(at);
    if (set.ref == null) return void (s.on = true); // the poll brings it in with the others
    s.on = true; startSrc(s, at); log("play", s, at, s.level); save(); paint();
  }
  // the transport stopped: every loop stops and the set's clock stands at the
  // bar line ahead; it started: the playing ones come back on its first bar
  function poll() {
    const c = ctx(), on = !!S.isPlaying?.();
    if (c && was && !on) {
      const t = c.currentTime;
      for (const s of slots) if (s.src) { stopSrc(s); log("stop", s, t); }
      if (rec) cancel("The loop stopped, so the take was dropped.");
      if (set.live) { set.base = Math.ceil(setAt(t) - 1e-6); set.ref = null; save(); }
    }
    if (c && on && set.live && set.ref == null) {
      const at = S.nextBar(c.currentTime, 0.05);
      if (at != null) { set.ref = at; for (const s of slots) if (s.on && s.buf) { startSrc(s, at); log("play", s, at, s.level); } }
    }
    was = on;
    paint();
  }

  // ---- recording -------------------------------------------------------------
  async function wire(c) {
    if (nodeCtx !== c) {
      await c.audioWorklet.addModule("/static/looprec-worklet.js");
      node = new AudioWorkletNode(c, "loop-rec", { numberOfInputs: 1, numberOfOutputs: 1, outputChannelCount: [1], channelCount: 2, channelCountMode: "explicit" });
      node.connect(c.destination); node.port.onmessage = heard; nodeCtx = c; from = null;
    }
    const src = S.talkbox?.out?.() || S.keyTap();
    if (from !== src) { try { from?.disconnect(node); } catch {} src.connect(node); from = src; }
  }
  async function record(i) {
    S.ensureCtx?.();
    const c = ctx();
    c.resume?.();
    if (!(await transportOn())) return;
    await wire(c);
    const bar = barLen(), lag = S.outLatency?.() || 0, at = S.nextBar(c.currentTime, 0.05), sr = c.sampleRate;
    const most = Math.max(1, Math.floor(maxSec() / bar));
    if (!set.live) begin(at);
    rec = { i, at, lag, bar, most, sr, from: Math.round((at + lag) * sr), bars: most, end: at + most * bar };
    node.port.postMessage({ arm: rec.from, max: Math.round(most * bar * sr) });
    paint();
  }
  function stopRec() {
    const r = rec, t = ctx().currentTime - (r.at + r.lag);
    if (t <= 0) return cancel(); // before its first bar line: nothing taken
    r.bars = Math.min(r.most, Math.max(1, Math.ceil(t / r.bar - 1e-3)));
    r.end = r.at + r.bars * r.bar; r.stopping = true;
    node.port.postMessage({ end: r.from + Math.round(r.bars * r.bar * r.sr) });
    node.port.postMessage({ peek: true });
    paint();
  }
  function cancel(say) { node?.port.postMessage({ cancel: true }); rec = null; if (say) S.toast?.(say); paint(); }
  const bufOf = (L, R, n, len, sr) => {
    const b = ctx().createBuffer(2, len, sr);
    b.copyToChannel(L.subarray(0, Math.min(n, len)), 0); b.copyToChannel(R.subarray(0, Math.min(n, len)), 1);
    return b;
  };
  function heard({ data: m }) {
    const r = rec;
    if (!r) return;
    const s = slots[r.i], len = Math.round(r.bars * r.bar * r.sr);
    if (m.head && r.stopping && !r.head) { // the first pass, from what is in hand, on the end bar line
      r.head = ctx().createBufferSource(); r.head.buffer = bufOf(m.head[0], m.head[1], m.n, len, r.sr);
      r.head.connect(gainOf(s)); r.head.start(Math.max(r.end, ctx().currentTime));
      return;
    }
    if (!m.done) return;
    rec = null;
    stopSrc(s);
    s.buf = bufOf(m.done[0], m.done[1], m.n, len, r.sr); s.bars = r.bars; s.clip = ""; s.on = true;
    const t = Math.max(ctx().currentTime + 0.03, r.end);
    startSrc(s, t, t - r.end); try { r.head?.stop(t); } catch {}
    log("play", s, r.at, s.level);
    const next = slots.findIndex((x, k) => k > r.i && !filled(x));
    sel = next >= 0 ? next : slots.findIndex((x) => !filled(x)) >= 0 ? slots.findIndex((x) => !filled(x)) : sel;
    save(); paint(); keepTake(s, r);
  }
  async function keepTake(s, r) {
    const beat = 60 / (S.tempo?.() || 120), form = new FormData(), notes = S.keyCapture?.notesIn?.(r.at, r.end, beat) || [];
    const fields = { name: `looper ${s.letter}`, bpm: String(r3(60 / beat)), bars: String(r.bars), notes: JSON.stringify(notes), beat: "" };
    for (const [k, v] of Object.entries(fields)) form.append(k, v);
    form.append("file", S.wavEncode(s.buf, 2, maxSec() + 1), "take.wav");
    const got = await S.send("/take/keys", form, { refused: `Slot ${s.letter} plays, but its take was refused: it cannot go to the Song.`,
      done: () => `Slot ${s.letter}: ${r.bars} bar${r.bars === 1 ? "" : "s"} looping — kept as a take in the Loops list too.` });
    const name = got?.headers?.get("X-Clip-Name");
    if (name) { try { s.clip = decodeURIComponent(name); } catch { s.clip = name; } save(); paint(); }
  }

  // ---- the set kept, a new set, a slot cleared -----------------------------------
  async function keepSet() {
    const bars = Math.ceil(setAt(ctx()?.currentTime ?? 0) - 1e-6), held = {};
    for (const s of slots) if (s.clip && s.bars) held[s.letter] = { clip: s.clip, bars: s.bars };
    if (!set.live || bars < 1) return S.toast?.("Nothing has played in the set yet.");
    const form = new FormData(), fields = { log: JSON.stringify(set.log.filter((e) => held[e.slot])), slots: JSON.stringify(held),
      bars: String(bars), bpm: String(r3(set.bpm)), meter: root()?.dataset.meter || "4/4" };
    for (const [k, v] of Object.entries(fields)) form.append(k, v);
    await S.send("/looper/song", form, { refused: "The set was not kept." });
  }
  function clear(s) {
    if (rec?.i === LET.indexOf(s.letter)) cancel();
    if (s.on && S.isPlaying?.()) log("stop", s, ctx().currentTime);
    stopSrc(s); Object.assign(s, { clip: "", bars: 0, buf: null, on: false });
  }
  function newSet() {
    if (rec) cancel();
    for (const s of slots) { stopSrc(s); Object.assign(s, { clip: "", bars: 0, buf: null, on: false, level: 1 }); s.gain && (s.gain.gain.value = 1); }
    set = { live: false, log: [], base: 0, ref: null, bar: barLen(), bpm: S.tempo?.() || 120 }; sel = 0;
    save(); paint();
  }

  // ---- the module drawn -----------------------------------------------------------
  const clockOf = (t) => `${Math.floor(t / 60)}:${String(Math.floor(t % 60)).padStart(2, "0")}`;
  function paint() {
    const el = root();
    if (!el) return;
    const c = ctx(), now = c?.currentTime ?? 0, sp = $("looper-space");
    sp?.setAttribute("aria-pressed", String(spaceOn()));
    sp?.querySelector(".led")?.toggleAttribute("data-on", spaceOn());
    for (const pad of el.querySelectorAll(".looper-pad")) {
      const i = LET.indexOf(pad.dataset.slot), s = slots[i], mine = rec?.i === i;
      const state = mine ? (now >= rec.at + rec.lag ? "rec" : "armed") : filled(s) ? (s.on ? "playing" : "stopped") : "empty";
      if (pad.dataset.state !== state) pad.dataset.state = state;
      pad.setAttribute("aria-selected", String(i === sel)); pad.tabIndex = i === sel ? 0 : -1;
      const led = pad.querySelector(".led");
      if (state === "empty" || state === "stopped") led.removeAttribute("data-on");
      else led.setAttribute("data-on", state === "rec" ? "clip" : state === "armed" ? "armed" : "");
      const said = mine ? (state === "rec" ? "● rec" : "armed") : filled(s) ? `${s.bars} bar${s.bars === 1 ? "" : "s"}` : "empty";
      const bars = pad.querySelector(".looper-bars");
      if (bars.textContent !== said) bars.textContent = said;
      const k = pad.querySelector("input");
      if (document.activeElement !== k && +k.value !== s.level) { k.value = s.level; k.style.setProperty("--fill", `${(s.level / 1.5) * 100}%`); }
      const [play, x] = pad.querySelectorAll("button");
      play.disabled = !filled(s) || mine; play.textContent = s.on ? "■" : "▶"; x.disabled = !filled(s) && !mine;
    }
    el.querySelector('[data-looper="keep"]').disabled = !set.live || !slots.some((s) => s.clip);
    const at = setAt(now), out = $("looper-clock"), say = set.live ? `bar ${Math.floor(at) + 1} · ${clockOf(at * set.bar)}` : "no set";
    if (out && out.textContent !== say) out.textContent = say;
  }

  // ---- the gestures -------------------------------------------------------------
  function act(i) {
    if (rec) return rec.stopping ? undefined : stopRec(); // Space stops a take whichever slot is selected
    return filled(slots[i]) ? void toggle(i) : void record(i);
  }
  document.addEventListener("click", (e) => {
    const t = e.target instanceof Element ? e.target : null, el = root();
    if (!t || !el?.contains(t)) return;
    const what = t.closest("[data-looper]")?.dataset.looper, pad = t.closest(".looper-pad");
    if (pad) sel = LET.indexOf(pad.dataset.slot);
    if (what === "space") { localStorage.setItem(SPACE, spaceOn() ? "0" : "1"); t.closest("button").blur(); }
    else if (what === "keep") void keepSet();
    else if (what === "new") newSet();
    else if (what === "play") void toggle(sel);
    else if (what === "clear") { clear(slots[sel]); save(); }
    paint();
  });
  document.addEventListener("input", (e) => {
    const k = e.target, pad = k.closest?.("#looper .looper-pad");
    if (!pad || k.type !== "range") return;
    const s = slots[LET.indexOf(pad.dataset.slot)], v = Math.min(1.5, Math.max(0, +k.value || 0)), c = ctx();
    s.level = v; k.style.setProperty("--fill", `${(v / 1.5) * 100}%`);
    if (s.gain && c) s.gain.gain.setTargetAtTime(v, c.currentTime, 0.007);
    if (s.on && c && S.isPlaying?.()) log("level", s, c.currentTime, v);
    save();
  });
  // before transport.js's (loaded after this): Space is the looper's while lit
  window.addEventListener("keydown", (e) => {
    if (e.key !== " " || e.shiftKey || e.ctrlKey || e.metaKey || e.altKey || !spaceOn() || !root()) return;
    if (S.isTypingTarget?.(e.target) || S.letters?.takesSpace?.(e) || S.keysBlocked?.(e.target) || document.querySelector("dialog[open]")) return;
    if (e.target.closest?.("button, select, textarea, .grid, .pkey, #chord-bar, .ctile") || (e.target.matches?.("input") && !e.target.closest("#looper"))) return;
    e.preventDefault(); e.stopImmediatePropagation();
    if (!e.repeat) act(sel);
  }, true);
  document.addEventListener("keydown", (e) => { // the pads: arrows move the selection
    const pad = e.target.closest?.("#looper .looper-pad");
    if (!pad || !["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"].includes(e.key)) return;
    e.preventDefault();
    sel = (sel + ({ ArrowLeft: -1, ArrowRight: 1, ArrowUp: -6, ArrowDown: 6 })[e.key] + 12) % 12;
    paint(); root()?.querySelector(`[data-slot="${LET[sel]}"]`)?.focus();
  });
  document.addEventListener("htmx:after:settle", paint);
  setInterval(poll, 100);
  S.looper = { slots: () => slots, set: () => set }; // tests and the console
})();
