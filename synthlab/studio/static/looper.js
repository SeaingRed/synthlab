// synthlab/studio/static/looper.js
// The live looper on the Synths page (fragments/looper.html; docs synths.md,
// "The looper"): twelve slots, A-L, each a loop of what the keys played,
// recorded on the loop's bar lines and played round until stopped, at its
// own level — a whole song played live, layer on layer.
// - Space (on this page always the looper's, never the phrase — the letters
//   layout's tap too, letters.js; never from a field, a grid or a dialog): on the
//   selected empty slot, record — the take starts on the next bar line
//   (the loop's while the player's ▶ plays, else the looper's own silent
//   clock: the looper never starts the page's loop); again, stop, rounded up to the
//   bar line ahead; the selection moves to the next empty slot. On a filled
//   slot Space plays or stops it at the next bar. Shift+Space (and the
//   rail's stop) stops every loop, then the transport's stop-everything. A click selects a slot.
// - What it hears: everything (the master: keys, drums, pads, a loop the
//   player started) or, "Records: keys" (synthlab.looperSource), the key
//   bus (keys.js keyTap, or the talkbox's voice) — never its own loops: they
//   play in after the master (S.getOut: the volume, the limiter). Its own recorder (looprec-worklet.js) holds raw samples between
//   two context frames, cut as heard (the output latency later); a take is
//   whole bars, never past limits.MAX_KEY_TAKE_SECONDS (data-max-seconds);
//   the samples come over in chunks and the take is kept here. A stop just
//   past a bar line as heard (an eighth of a bar) ends on it, else on the
//   bar line ahead.
// - The first repeat is seamless: at the stop the samples in hand start as
//   a one-shot on the end bar line (gone already: now, as far in as it has
//   gone); when the last ones arrive the looping source takes over at the
//   same place.
// - Each loop is kept as a keys take (POST /take/keys: its WAV, the notes
//   heard over it from keyrec.js's pool, bpm, bars) — in the Loops list too;
//   the set remembers the clip each loop became (X-Clip-Name) by its key:
//   "A", then "A2"… once the slot is cleared and recorded again, so a play
//   in the log names the loop it started.
// - Playback: one looping AudioBufferSourceNode a slot through its gain (the
//   level, 0..1.5, smoothed 7 ms) to the master. On the page's clock the
//   transport stopping stops them; ▶ again brings the playing ones back.
// - The set: from the first take's first bar, a log of each slot's play /
//   stop / level in the set's bars (the clock stands while nothing plays).
//   "Keep set → Song" posts it (POST /looper/song: sections, a lane a slot).
//   Nothing is kept per page load: it starts clean, no slot and no set (each
//   loop stays a take in the Loops list).
// Budget: <= 286 code lines (250 -> 286: loop key per take + loop-to-sample).
// the stop snapped to the bar heard, the take kept in chunks, the clock on
// a resume its own).

(() => {
  "use strict";
  const S = (window.synthlab ??= {});
  const KEY = "synthlab.looper", SRC = "synthlab.looperSource", LET = "ABCDEFGHIJKL", MAX_LOG = 4096;
  const $ = (id) => document.getElementById(id), root = () => $("looper");
  const slots = [...LET].map((letter) => ({ letter, id: "", n: 0, clip: "", bars: 0, level: 1, buf: null, src: null, gain: null, on: false }));
  // a slot's loops: "A", then "A2"… once cleared and recorded again (a play in the log names its loop);
  // set.takes: every loop of the set by its key, {clip, bars} — a cleared one still plays in the set's past
  let own = null; // the looper's own clock {t0, bar, bpm}: null while the page's ▶ gives the bar lines
  let set = { live: false, log: [], takes: {}, base: 0, ref: null, bar: 2, bpm: 120 }, rec = null, sel = 0, node = null, nodeCtx = null, from = null, was = false;
  const r3 = (x) => Math.round(x * 1000) / 1000, ctx = () => S.getCtx?.();
  const keysOnly = () => localStorage.getItem(SRC) === "keys"; // else everything heard (the mix)
  const filled = (s) => !!(s.buf || s.clip);
  const barLen = () => (S.barBeats?.() || 4) * 60 / (S.tempo?.() || 120);
  const maxSec = () => Number(root()?.dataset.maxSeconds) || 60;
  const setAt = (t) => (set.ref == null ? set.base : set.base + (t - set.ref) / set.bar);

  // ---- nothing kept: a page load starts clean (no slot, no set); an earlier version's slots are dropped
  try { localStorage.removeItem(KEY); } catch {}

  // ---- the set's log --------------------------------------------------------
  function log(op, s, t, v) {
    if (!set.live) return;
    const bar = Math.round(setAt(t) * 16) / 16, last = set.log[set.log.length - 1];
    if (op === "level" && last?.op === "level" && last.slot === s.letter && last.bar === bar) { last.v = v; return; }
    if (set.log.length >= MAX_LOG) return S.toast?.("The set's log is full: keep it to the Song, or start a new set.");
    const e = op === "stop" ? { bar, slot: s.letter, op } : { bar, slot: s.letter, op, v: r3(v) };
    if (op === "play") e.loop = s.id;
    set.log.push(e);
  }
  function begin(at) { set = { live: true, log: [], takes: {}, base: 0, ref: at, bar: barLen(), bpm: S.tempo?.() || 120 }; }
  // the set's clock goes on from `at` (a bar line), the slots that were playing back in on it, from their start
  function resume(at) {
    set.ref = at;
    for (const s of slots) if (s.on && s.buf && !s.src) { startSrc(s, at); log("play", s, at, s.level); }
  }

  // ---- playback --------------------------------------------------------------
  function gainOf(s) {
    const c = ctx();
    if (!s.gain || s.gain.context !== c) { s.gain = c.createGain(); s.gain.gain.value = s.level; }
    s.gain.connect(S.getOut()); // after the mix it records: a loop never records itself
    return s.gain;
  }
  // its phase 0 on `at`: a bar line already gone starts now, as far in as the loop has gone
  function startSrc(s, at) {
    const c = ctx(), src = c.createBufferSource(), t = Math.max(at, c.currentTime + 0.005), d = s.buf.duration;
    src.buffer = s.buf; src.loop = true; src.connect(gainOf(s));
    src.start(t, (t - at) % d);
    s.src = src;
  }
  function stopSrc(s, at = 0) { try { s.src?.stop(at); } catch {} s.src = null; }
  async function load(s) {
    if (s.buf || !s.clip) return !!s.buf;
    try { s.buf = await S.fetchBuffer(`/clip/${encodeURIComponent(s.clip)}.wav`, `Slot ${s.letter}'s loop is no longer in the clips.`); }
    catch (err) { S.toast?.(String(err?.message || err), "error"); }
    return !!s.buf;
  }
  // the clock: the loop's bar lines while the page's ▶ plays (the player pressed it), else the looper's
  // own — silent, bar 1 where it started — so nothing plays but the loops; the metronome ticks it (click.js)
  const runs = () => !!own || !!S.isPlaying?.();
  function nextBar(c) {
    const now = c.currentTime;
    if (!own && S.isPlaying?.() && S.nextBar?.() != null) return S.nextBar(now, 0.05);
    own ??= { t0: now + 0.05, bar: barLen(), bpm: S.tempo?.() || 120 };
    return own.t0 + Math.max(0, Math.ceil((now + 0.05 - own.t0) / own.bar)) * own.bar;
  }
  // Shift+Space, the rail's stop: every loop stops, a take is dropped, the set's clock stands at the bar line ahead
  function halt() {
    const c = ctx(), t = c?.currentTime ?? 0;
    for (const s of slots) { if (s.src) { stopSrc(s); log("stop", s, t); } s.on = false; }
    if (rec) cancel("Stopped, so the take was dropped.");
    if (set.live && set.ref != null) { set.base = Math.ceil(setAt(t) - 1e-6); set.ref = null; }
    own = null; paint();
  }
  async function toggle(i) {
    const s = slots[i];
    if (s.on) {
      s.on = false;
      if (runs()) { const at = nextBar(ctx()); stopSrc(s, at); log("stop", s, at); }
      else stopSrc(s);
      return paint();
    }
    S.ensureCtx?.(); ctx()?.resume?.();
    if (!(await load(s))) return;
    const at = nextBar(ctx());
    if (!set.live) begin(at);
    else if (set.ref == null) resume(at); // (not the poll's: it might pick the bar after)
    s.on = true; stopSrc(s); startSrc(s, at); log("play", s, at, s.level); paint();
  }
  // the transport stopped: every loop stops and the set's clock stands at the
  // bar line ahead; it started: the playing ones come back on its first bar
  function poll() {
    const c = ctx(), on = !!S.isPlaying?.();
    if (c && was && !on && !own) {
      const t = c.currentTime;
      for (const s of slots) if (s.src) { stopSrc(s); log("stop", s, t); }
      if (rec) cancel("The loop stopped, so the take was dropped.");
      if (set.live) { set.base = Math.ceil(setAt(t) - 1e-6); set.ref = null; }
    }
    if (c && on && !own && set.live && set.ref == null) {
      const at = S.nextBar(c.currentTime, 0.05);
      if (at != null) resume(at);
    }
    was = on;
    paint();
  }

  // ---- recording -------------------------------------------------------------
  async function wire(c) {
    if (nodeCtx !== c) {
      await c.audioWorklet.addModule(window.synthlab.worklet("looprec-worklet.js"));
      node = new AudioWorkletNode(c, "loop-rec", { numberOfInputs: 1, numberOfOutputs: 1, outputChannelCount: [1], channelCount: 2, channelCountMode: "explicit" });
      node.connect(c.destination); node.port.onmessage = heard; nodeCtx = c; from = null;
    }
    const src = keysOnly() ? S.talkbox?.out?.() || S.keyTap() : S.getMaster();
    if (from !== src) { try { from?.disconnect(node); } catch {} src.connect(node); from = src; }
  }
  async function record(i) {
    S.ensureCtx?.();
    const c = ctx();
    c.resume?.();
    await wire(c);
    const at = nextBar(c), bar = own ? own.bar : barLen(), lag = S.outLatency?.() || 0, sr = c.sampleRate;
    const most = Math.max(1, Math.floor(maxSec() / bar));
    if (!set.live) begin(at);
    else if (set.ref == null) resume(at);
    const max = Math.round(most * bar * sr); // the take is kept here, chunk by chunk (the worklet allocates nothing)
    rec = { i, at, lag, bar, most, sr, from: Math.round((at + lag) * sr), bars: most, end: at + most * bar,
      L: new Float32Array(max), R: new Float32Array(max), got: 0 };
    node.port.postMessage({ arm: rec.from, max });
    paint();
  }
  // the bar line nearest as heard when the press is just past one (an eighth of a bar), else the one ahead
  function stopRec() {
    const r = rec, c = ctx(), t = c.currentTime - (r.at + r.lag), x = t / r.bar;
    if (t <= 0) return cancel(); // before its first bar line: nothing taken
    r.bars = Math.min(r.most, Math.max(1, x - Math.floor(x) < 0.125 ? Math.floor(x) : Math.ceil(x)));
    r.end = r.at + r.bars * r.bar; r.stopping = true;
    node.port.postMessage({ end: r.from + Math.round(r.bars * r.bar * r.sr) });
    // the first pass from what is in hand, on the end bar line (gone: now, as far in as it has gone)
    const t0 = Math.max(r.end, c.currentTime + 0.005), len = Math.round(r.bars * r.bar * r.sr);
    if (r.got && (t0 - r.end) * r.sr < r.got) {
      r.head = c.createBufferSource(); r.head.buffer = bufOf(r.L, r.R, r.got, len, r.sr);
      r.head.connect(gainOf(slots[r.i])); r.head.start(t0, t0 - r.end);
    }
    paint();
  }
  function cancel(say) {
    node?.port.postMessage({ cancel: true }); try { rec?.head?.stop(); } catch {}
    rec = null; if (say) S.toast?.(say); paint();
  }
  const bufOf = (L, R, n, len, sr) => {
    const b = ctx().createBuffer(2, len, sr);
    b.copyToChannel(L.subarray(0, Math.min(n, len)), 0); b.copyToChannel(R.subarray(0, Math.min(n, len)), 1);
    return b;
  };
  function heard({ data: m }) {
    const r = rec;
    if (m.chunk) { // into the take, the pair back to the worklet's pool (a cancelled take's too)
      if (r && m.at + m.k <= r.L.length) { r.L.set(m.chunk[0].subarray(0, m.k), m.at); r.R.set(m.chunk[1].subarray(0, m.k), m.at); r.got = m.at + m.k; }
      return node.port.postMessage({ give: m.chunk }, [m.chunk[0].buffer, m.chunk[1].buffer]);
    }
    if (!r || m.done == null) return;
    rec = null;
    const s = slots[r.i], len = Math.round(r.bars * r.bar * r.sr);
    stopSrc(s);
    s.n += 1; s.id = s.n === 1 ? s.letter : `${s.letter}${s.n}`;
    s.buf = bufOf(r.L, r.R, m.done, len, r.sr); s.bars = r.bars; s.clip = ""; s.on = true;
    set.takes[s.id] = { clip: "", bars: r.bars };
    startSrc(s, r.end); // the head hands over where the loop starts: the same samples there
    try { r.head?.stop(Math.max(r.end, ctx().currentTime + 0.005)); } catch {}
    log("play", s, r.at, s.level);
    const next = slots.findIndex((x, k) => k > r.i && !filled(x));
    sel = next >= 0 ? next : slots.findIndex((x) => !filled(x)) >= 0 ? slots.findIndex((x) => !filled(x)) : sel;
    paint(); keepTake(s, r, s.id);
  }
  async function keepTake(s, r, id) {
    const beat = 60 / (S.tempo?.() || 120), form = new FormData(), notes = S.keyCapture?.notesIn?.(r.at, r.end, beat) || [];
    const fields = { name: `looper ${s.letter}`, bpm: String(r3(60 / beat)), bars: String(r.bars), notes: JSON.stringify(notes), beat: "" };
    for (const [k, v] of Object.entries(fields)) form.append(k, v);
    form.append("file", S.wavEncode(s.buf, 2, maxSec() + 1), "take.wav");
    const got = await S.send("/take/keys", form, { refused: `Slot ${s.letter} plays, but its take was refused: it cannot go to the Song.`,
      done: () => `Slot ${s.letter}: ${r.bars} bar${r.bars === 1 ? "" : "s"} looping — kept as a take in the Loops list too.` });
    const name = got?.headers?.get("X-Clip-Name");
    if (!name) return;
    let clip = name;
    try { clip = decodeURIComponent(name); } catch {}
    if (set.takes[id]) set.takes[id].clip = clip;
    if (s.id === id) s.clip = clip; // (cleared or recorded again meanwhile: the set keeps it, the slot does not)
    paint();
  }

  // ---- the set kept, a new set, a slot cleared -----------------------------------
  async function keepSet() {
    const bars = Math.ceil(setAt(ctx()?.currentTime ?? 0) - 1e-6), held = {};
    for (const [k, x] of Object.entries(set.takes)) if (x?.clip && x.bars) held[k] = { clip: x.clip, bars: x.bars };
    if (!set.live || bars < 1) return S.toast?.("Nothing has played in the set yet.");
    const keys = Object.keys(held), kept = (e) => (e.op === "play" ? held[e.loop || e.slot] : keys.some((k) => k[0] === e.slot));
    const form = new FormData(), fields = { log: JSON.stringify(set.log.filter(kept)), slots: JSON.stringify(held),
      bars: String(bars), bpm: String(r3(set.bpm)), meter: root()?.dataset.meter || "4/4" };
    for (const [k, v] of Object.entries(fields)) form.append(k, v);
    await S.send("/looper/song", form, { refused: "The set was not kept." });
  }
  function clear(s) {
    if (rec?.i === LET.indexOf(s.letter)) cancel();
    if (s.on && runs()) log("stop", s, ctx().currentTime);
    stopSrc(s); Object.assign(s, { clip: "", bars: 0, buf: null, on: false, id: "" }); // (its loop stays in set.takes)
  }
  function newSet() {
    if (rec) cancel();
    for (const s of slots) { stopSrc(s); Object.assign(s, { clip: "", bars: 0, buf: null, on: false, level: 1, id: "", n: 0 }); s.gain && (s.gain.gain.value = 1); }
    set = { live: false, log: [], takes: {}, base: 0, ref: null, bar: barLen(), bpm: S.tempo?.() || 120 }; sel = 0; own = null;
    paint();
  }

  // ---- the module drawn -----------------------------------------------------------
  const clockOf = (t) => `${Math.floor(t / 60)}:${String(Math.floor(t % 60)).padStart(2, "0")}`;
  function paint() {
    const el = root();
    if (!el) return;
    const c = ctx(), now = c?.currentTime ?? 0, sp = $("looper-source");
    const what = keysOnly() ? "keys" : "everything";
    if (sp && sp.dataset.src !== what) { sp.dataset.src = what; sp.textContent = `Records: ${what}`; }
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
    const smp = el.querySelector('[data-looper="sample"]');
    if (smp) smp.disabled = !slots[sel]?.clip;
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
    if (t?.closest("#global-stop")) halt();
    if (!t || !el?.contains(t)) return;
    const what = t.closest("[data-looper]")?.dataset.looper, pad = t.closest(".looper-pad");
    if (pad) sel = LET.indexOf(pad.dataset.slot);
    t.closest("button")?.blur(); // Space must not click it again (Keep set twice, a second New set)
    if (what === "source") localStorage.setItem(SRC, keysOnly() ? "all" : "keys");
    else if (what === "keep") void keepSet();
    else if (what === "sample" && slots[sel]?.clip && globalThis.htmx) globalThis.htmx.ajax("POST", "/fragment/sampler/clip", { values: { name: slots[sel].clip }, target: "body", swap: "innerMorph" });
    else if (what === "new") newSet();
    else if (what === "play") void toggle(sel);
    else if (what === "clear") clear(slots[sel]);
    paint();
  });
  document.addEventListener("input", (e) => {
    const k = e.target, pad = k.closest?.("#looper .looper-pad");
    if (!pad || k.type !== "range") return;
    const s = slots[LET.indexOf(pad.dataset.slot)], v = Math.min(1.5, Math.max(0, +k.value || 0)), c = ctx();
    s.level = v; k.style.setProperty("--fill", `${(v / 1.5) * 100}%`);
    if (s.gain && c) s.gain.gain.setTargetAtTime(v, c.currentTime, 0.007);
    if (s.on && c && runs()) log("level", s, c.currentTime, v);
  });
  // Space on the Synths page is the looper's, always — never the phrase (its ▶ is a click); false: not its
  // to take. Shift+Space stops every loop and goes on to the transport's stop-everything
  function space(e) {
    if (!root() || e.ctrlKey || e.metaKey || e.altKey) return false;
    if (e.shiftKey) { halt(); return false; }
    if (S.isTypingTarget?.(e.target) || S.keysBlocked?.(e.target) || document.querySelector("dialog[open]")) return false;
    if (!e.target.closest?.("#looper") && e.target.closest?.("input, select, textarea, .grid, .pkey, #chord-bar, .ctile")) return false;
    if (!e.repeat) act(sel);
    return true;
  }
  // before transport.js's (loaded after this); the letters layout's tap comes on its keyup (letters.js)
  window.addEventListener("keydown", (e) => {
    if (e.key !== " " || S.letters?.takesSpace?.(e)) return;
    if (space(e)) { e.preventDefault(); e.stopImmediatePropagation(); }
  }, true);
  // the status line's "Space …" here (transport.js)
  const idle = () => (!root() ? null : rec ? "Space ends the take on the bar line"
    : `Space ${filled(slots[sel]) ? "plays / stops" : "records"} looper slot ${LET[sel]}`);
  document.addEventListener("keydown", (e) => { // the pads: arrows move the selection
    const pad = e.target.closest?.("#looper .looper-pad");
    if (!pad || !["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"].includes(e.key)) return;
    e.preventDefault();
    sel = (sel + ({ ArrowLeft: -1, ArrowRight: 1, ArrowUp: -6, ArrowDown: 6 })[e.key] + 12) % 12;
    paint(); root()?.querySelector(`[data-slot="${LET[sel]}"]`)?.focus();
  });
  document.addEventListener("htmx:after:settle", paint);
  setInterval(poll, 100);
  S.looper = { slots: () => slots, set: () => set, space, idle }; // letters.js, transport.js; tests and the console
  S.looperClock = () => own; // click.js: the metronome ticks the looper's own clock while it runs
})();
