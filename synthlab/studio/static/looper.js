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
// Budget: <= 440 code lines (250 -> 286: loop key per take + loop-to-sample;
// 286 -> 370: live beat pips, pad reset progress, beats/time left, queued states, fixed bar length;
// 370 -> 440: 1-bar count-in, slot overdub, mini waveform preview).
// the stop snapped to the bar heard, the take kept in chunks, the clock on
// a resume its own).

(() => {
  "use strict";
  const S = (window.synthlab ??= {});
  const KEY = "synthlab.looper", SRC = "synthlab.looperSource", LEN = "synthlab.looperLen", CNT = "synthlab.looperCountIn", LENS = [0, 1, 2, 4, 8], LET = "ABCDEFGHIJKL", MAX_LOG = 4096;
  const $ = (id) => document.getElementById(id), root = () => $("looper");
  const slots = [...LET].map((letter) => ({ letter, id: "", n: 0, clip: "", bars: 0, level: 1, buf: null, peaks: null, src: null, gain: null, on: false, at: 0, stopAt: 0 }));
  // a slot's loops: "A", then "A2"… once cleared and recorded again (a play in the log names its loop);
  // set.takes: every loop of the set by its key, {clip, bars} — a cleared one still plays in the set's past
  let own = null; // the looper's own clock {t0, bar, bpm}: null while the page's ▶ gives the bar lines
  let set = { live: false, log: [], takes: {}, base: 0, ref: null, bar: 2, bpm: 120 }, rec = null, sel = 0, node = null, nodeCtx = null, from = null, was = false, raf = 0;
  const r3 = (x) => Math.round(x * 1000) / 1000, ctx = () => S.getCtx?.();
  const keysOnly = () => localStorage.getItem(SRC) === "keys"; // else everything heard (the mix)
  const lenBars = () => { const v = Number(localStorage.getItem(LEN)) || 0; return LENS.includes(v) ? v : 0; };
  const countIn = () => localStorage.getItem(CNT) === "1";
  const filled = (s) => !!(s.buf || s.clip);
  const bb = () => S.barBeats?.() || 4;
  const barLen = () => bb() * 60 / (S.tempo?.() || 120);
  const maxSec = () => Number(root()?.dataset.maxSeconds) || 60;
  const setAt = (t) => (set.ref == null ? set.base : set.base + (t - set.ref) / set.bar);
  const fmtSec = (t) => `${Math.max(0, t).toFixed(1)}s`;
  const meterLabel = () => root()?.dataset.meter || `${bb()}/4`;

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
    s.src = src; s.at = at; s.stopAt = 0;
  }
  function stopSrc(s, at = 0) {
    if (at > (ctx()?.currentTime ?? 0) + 0.005) {
      try { s.src?.stop(at); } catch {}
      s.stopAt = at;
      return;
    }
    try { s.src?.stop(at); } catch {}
    s.src = null; s.at = 0; s.stopAt = 0;
  }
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
    for (const s of slots) { if (s.src) { stopSrc(s); log("stop", s, t); } s.on = false; s.at = 0; s.stopAt = 0; }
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
    const c = ctx();
    if (s.stopAt && c && c.currentTime < s.stopAt) {
      const at = s.stopAt;
      s.on = true; startSrc(s, at); log("play", s, at, s.level);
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
      for (const s of slots) { if (s.src) { stopSrc(s); log("stop", s, t); } s.at = 0; s.stopAt = 0; }
      if (rec) cancel("The loop stopped, so the take was dropped.");
      if (set.live) { set.base = Math.ceil(setAt(t) - 1e-6); set.ref = null; }
    }
    if (c && on && !own && set.live && set.ref == null) {
      const at = S.nextBar(c.currentTime, 0.05);
      if (at != null) resume(at);
    }
    if (c) for (const s of slots) if (!s.on && s.stopAt && c.currentTime >= s.stopAt) { s.src = null; s.at = 0; s.stopAt = 0; }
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
  async function record(i, dub = false) {
    if (rec) return;
    const s = slots[i];
    if (dub && !(await load(s))) return;
    S.ensureCtx?.();
    const c = ctx();
    c.resume?.();
    await wire(c);
    const fresh = !runs();
    let at = nextBar(c);
    const bar = own ? own.bar : barLen(), lag = S.outLatency?.() || 0, sr = c.sampleRate;
    if (fresh && !dub && countIn()) at += bar;
    const fixed = dub ? s.bars : lenBars(), most = Math.max(1, Math.floor(maxSec() / bar)), target = fixed ? Math.min(most, fixed) : most;
    if (!set.live) begin(at);
    else if (set.ref == null) resume(at);
    if (dub && !s.on) { s.on = true; stopSrc(s); startSrc(s, at); log("play", s, at, s.level); }
    const max = Math.round(target * bar * sr); // the take is kept here, chunk by chunk (the worklet allocates nothing)
    rec = { i, at, lag, bar, most: target, fixed: !!(dub || fixed), dub, sr, from: Math.round((at + lag) * sr), bars: target, end: at + target * bar,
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
  const mixBuf = (orig, L, R, n, off, sr) => {
    const len = orig.length, b = ctx().createBuffer(2, len, sr);
    for (let ch = 0; ch < 2; ch++) {
      const dst = b.getChannelData(ch), src = orig.getChannelData(Math.min(ch, orig.numberOfChannels - 1)), add = ch ? R : L;
      dst.set(src);
      for (let k = 0, m = Math.min(n, len); k < m; k++) { const j = (off + k) % len; dst[j] = Math.max(-1, Math.min(1, dst[j] + add[k])); }
    }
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
    s.n += 1; s.id = s.n === 1 ? s.letter : `${s.letter}${s.n}`; s.peaks = null;
    if (r.dub && s.buf) {
      const d = s.buf.duration, off = Math.round((((r.at - (s.at || r.at)) % d + d) % d) * r.sr);
      s.buf = mixBuf(s.buf, r.L, r.R, m.done, off, r.sr); s.clip = ""; s.on = true;
      set.takes[s.id] = { clip: "", bars: s.bars };
      const phase = s.at || r.at; stopSrc(s); startSrc(s, phase);
      paint(); keepTake(s, r, s.id);
      return;
    }
    stopSrc(s);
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
    stopSrc(s); Object.assign(s, { clip: "", bars: 0, buf: null, peaks: null, on: false, id: "", at: 0, stopAt: 0 }); // (its loop stays in set.takes)
  }
  function newSet() {
    if (rec) cancel();
    for (const s of slots) { stopSrc(s); Object.assign(s, { clip: "", bars: 0, buf: null, peaks: null, on: false, level: 1, id: "", n: 0, at: 0, stopAt: 0 }); s.gain && (s.gain.gain.value = 1); }
    set = { live: false, log: [], takes: {}, base: 0, ref: null, bar: barLen(), bpm: S.tempo?.() || 120 }; sel = 0; own = null;
    paint();
  }

  // ---- the module drawn -----------------------------------------------------------
  const clockOf = (t) => `${Math.floor(t / 60)}:${String(Math.floor(t % 60)).padStart(2, "0")}`;
  const activeClk = () => (own ? { t0: own.t0, bar: own.bar, bb: bb() }
    : S.isPlaying?.() && S.loopStart?.() != null ? { t0: S.loopStart(), bar: barLen(), bb: bb() } : null);
  function paintBeats(clk, now) {
    const box = $("looper-beats"), n = clk ? clk.bb : bb();
    if (!box) return { idx: -1, left: n };
    if (box.children.length !== n) box.innerHTML = Array.from({ length: n }, (_, k) => `<i class="looper-pip" data-downbeat="${k === 0 ? 1 : 0}"></i>`).join("");
    let idx = -1, left = n;
    if (clk && now >= clk.t0) {
      const bp = (now - clk.t0) / clk.bar, inB = bp - Math.floor(bp);
      idx = Math.min(n - 1, Math.floor(inB * n));
      left = Math.max(1, Math.ceil((1 - inB) * n));
    }
    [...box.children].forEach((p, k) => p.dataset.on = k === idx ? "1" : "0");
    return { idx, left };
  }
  function peaksOf(s) {
    if (s.peaks || !s.buf) return s.peaks;
    const ch = s.buf.getChannelData(0), n = 36, step = Math.max(1, Math.floor(ch.length / n)), out = [];
    for (let k = 0; k < n; k++) {
      let mx = 0; const end = Math.min(ch.length, (k + 1) * step);
      for (let j = k * step; j < end; j += Math.max(1, Math.floor(step / 16))) { const a = Math.abs(ch[j]); if (a > mx) mx = a; }
      out.push(mx);
    }
    const top = Math.max(0.05, ...out);
    return (s.peaks = out.map((v) => Math.min(1, v / top)));
  }
  function drawWave(pad, s, state, prog) {
    const cv = pad.querySelector(".looper-wave");
    if (!cv) return;
    const pk = peaksOf(s), q = state === "playing" || state === "rec" ? Math.round(prog / 3) : -1;
    const sig = pk ? `${s.id}:${state}:${q}` : "empty";
    if (cv.dataset.sig === sig) return;
    cv.dataset.sig = sig;
    const g = cv.getContext("2d"), w = cv.width, h = cv.height;
    g.clearRect(0, 0, w, h);
    if (!pk) return;
    const st = getComputedStyle(pad), dim = st.getPropertyValue("--text-dim").trim() || "#888";
    const hot = st.getPropertyValue(state === "rec" ? "--danger" : "--signal").trim() || "#4cd4b0";
    const bw = w / pk.length;
    pk.forEach((v, k) => {
      const bh = Math.max(2, v * (h - 2)), x = k * bw + 0.5, y = (h - bh) / 2;
      g.fillStyle = (q >= 0 && ((k + 0.5) / pk.length) * 100 <= prog) ? hot : dim;
      g.globalAlpha = (q >= 0 && ((k + 0.5) / pk.length) * 100 <= prog) ? 0.95 : 0.4;
      g.fillRect(x, y, Math.max(1.5, bw - 1.5), bh);
    });
    g.globalAlpha = 1;
  }
  function paint() {
    const el = root();
    if (!el) return;
    const c = ctx(), now = c?.currentTime ?? 0, sp = $("looper-source"), lp = $("looper-len"), cp = $("looper-count");
    const what = keysOnly() ? "keys" : "everything", fixed = lenBars(), ci = countIn();
    if (sp && sp.dataset.src !== what) { sp.dataset.src = what; sp.textContent = `Records: ${what}`; }
    if (lp && +lp.dataset.len !== fixed) { lp.dataset.len = String(fixed); lp.textContent = fixed ? `Len: ${fixed} bar${fixed === 1 ? "" : "s"}` : "Len: free"; }
    if (cp && cp.dataset.count !== (ci ? "1" : "0")) { cp.dataset.count = ci ? "1" : "0"; cp.textContent = ci ? "Count-in: 1 bar" : "Count-in: off"; }
    const clk = activeClk(), beatSec = (clk?.bar || barLen()) / (clk?.bb || bb()), { idx: beatIdx, left: beatsLeftBar } = paintBeats(clk, now);
    for (const pad of el.querySelectorAll(".looper-pad")) {
      const i = LET.indexOf(pad.dataset.slot), s = slots[i], mine = rec?.i === i;
      const state = mine ? (now >= rec.at + rec.lag ? "rec" : "armed") : filled(s)
        ? (s.on ? (now < s.at ? "queued-play" : "playing") : s.stopAt && now < s.stopAt ? "queued-stop" : "stopped") : "empty";
      if (pad.dataset.state !== state) pad.dataset.state = state;
      pad.setAttribute("aria-selected", String(i === sel)); pad.tabIndex = i === sel ? 0 : -1;
      const led = pad.querySelector(".led");
      if (state === "empty" || state === "stopped") led.removeAttribute("data-on");
      else led.setAttribute("data-on", state === "rec" ? "clip" : state === "playing" ? "" : "armed");
      let said = "empty", left = "", prog = 0;
      if (state === "armed") {
        const dt = Math.max(0, rec.at + rec.lag - now), bl = Math.max(1, Math.ceil(dt / beatSec - 1e-4));
        said = rec.dub ? "dub arm" : "armed"; left = `in ${bl}b · ${fmtSec(dt)}`; prog = Math.max(0, Math.min(100, (1 - dt / (rec.bar || 2)) * 100));
      } else if (state === "rec") {
        const elap = Math.max(0, now - (rec.at + rec.lag)), bp = elap / rec.bar, cb = Math.floor(bp) + 1, cbt = Math.min(bb(), Math.floor((bp % 1) * bb()) + 1);
        const tag = rec.dub ? "● dub" : "●";
        if (rec.stopping) {
          const dt = Math.max(0, rec.end - now), bl = Math.max(1, Math.ceil(dt / beatSec - 1e-4));
          said = `${tag} stop ${rec.bars}b`; left = `${bl}b · ${fmtSec(dt)}`; prog = Math.max(0, Math.min(100, (1 - dt / rec.bar) * 100));
        } else if (rec.fixed) {
          const dt = Math.max(0, rec.end - now), bl = Math.max(1, Math.ceil(dt / beatSec - 1e-4));
          said = `${tag} ${Math.min(rec.most, cb)}.${cbt}/${rec.most}`; left = `${bl}b · ${fmtSec(dt)}`; prog = Math.min(100, (elap / (rec.most * rec.bar)) * 100);
        } else {
          const rem = (1 - (bp % 1)) * rec.bar, bl = Math.max(1, Math.ceil(rem / beatSec - 1e-4));
          said = `${tag} ${cb}.${cbt}`; left = `${bl}b · ${fmtSec(rem)}`; prog = (bp % 1) * 100;
        }
      } else if (state === "queued-play" || state === "queued-stop") {
        const dt = Math.max(0, (state === "queued-play" ? s.at : s.stopAt) - now), bl = Math.max(1, Math.ceil(dt / beatSec - 1e-4));
        said = `${s.bars} bar${s.bars === 1 ? "" : "s"}`; left = `${state === "queued-play" ? "▶" : "■"} in ${bl}b`;
        prog = Math.max(0, Math.min(100, (1 - dt / (clk?.bar || barLen())) * 100));
      } else if (state === "playing") {
        const dur = s.bars * (clk?.bar || barLen()), elap = ((now - s.at) % dur + dur) % dur, frac = elap / dur;
        const cb = Math.min(s.bars, Math.floor(frac * s.bars) + 1), rem = dur - elap, bl = Math.max(1, Math.ceil(rem / beatSec - 1e-4));
        said = `bar ${cb}/${s.bars}`; left = `${bl}b · ${fmtSec(rem)}`; prog = frac * 100;
      } else if (state === "stopped") {
        said = `${s.bars} bar${s.bars === 1 ? "" : "s"}`;
      }
      const barsEl = pad.querySelector(".looper-bars"), leftEl = pad.querySelector(".looper-left"), progEl = pad.querySelector(".looper-prog i");
      if (barsEl.textContent !== said) barsEl.textContent = said;
      if (leftEl && leftEl.textContent !== left) leftEl.textContent = left;
      if (progEl) progEl.style.width = `${prog.toFixed(1)}%`;
      drawWave(pad, s, state, prog);
      const k = pad.querySelector("input");
      if (document.activeElement !== k && +k.value !== s.level) { k.value = s.level; k.style.setProperty("--fill", `${(s.level / 1.5) * 100}%`); }
      const [play, dubBtn, x] = pad.querySelectorAll("button");
      play.disabled = !filled(s) || mine; play.textContent = s.on ? "■" : "▶";
      if (dubBtn) dubBtn.disabled = !filled(s) || !!rec;
      if (x) x.disabled = !filled(s) && !mine;
    }
    el.querySelector('[data-looper="keep"]').disabled = !set.live || !slots.some((s) => s.clip);
    const smp = el.querySelector('[data-looper="sample"]');
    if (smp) smp.disabled = !slots[sel]?.clip;
    const at = setAt(now), out = $("looper-clock");
    const say = set.live
      ? (clk && beatIdx >= 0 ? `bar ${Math.floor(at) + 1} · ${beatIdx + 1}/${clk.bb} · ${beatsLeftBar}b left · ${clockOf(at * set.bar)}` : `bar ${Math.floor(at) + 1} · ${clockOf(at * set.bar)}`)
      : (clk && beatIdx >= 0 ? `${meterLabel()} · ${beatIdx + 1}/${clk.bb} · ${beatsLeftBar}b left` : `${meterLabel()} · ready`);
    if (out && out.textContent !== say) out.textContent = say;
    if ((runs() || rec) && !raf) raf = requestAnimationFrame(() => { raf = 0; paint(); });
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
    else if (what === "len") localStorage.setItem(LEN, String(LENS[(LENS.indexOf(lenBars()) + 1) % LENS.length]));
    else if (what === "count") localStorage.setItem(CNT, countIn() ? "0" : "1");
    else if (what === "keep") void keepSet();
    else if (what === "sample" && slots[sel]?.clip && globalThis.htmx) globalThis.htmx.ajax("POST", "/fragment/sampler/clip", { values: { name: slots[sel].clip }, target: "body", swap: "innerMorph" });
    else if (what === "new") newSet();
    else if (what === "play") void toggle(sel);
    else if (what === "dub") void record(sel, true);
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
    sel = (sel + ({ ArrowLeft: -1, ArrowRight: 1, ArrowUp: -3, ArrowDown: 3 })[e.key] + 12) % 12;
    paint(); root()?.querySelector(`[data-slot="${LET[sel]}"]`)?.focus();
  });
  document.addEventListener("htmx:after:settle", paint);
  setInterval(poll, 100);
  S.looper = { slots: () => slots, set: () => set, space, idle }; // letters.js, transport.js; tests and the console
  S.looperClock = () => own; // click.js: the metronome ticks the looper's own clock while it runs
})();
