// synthlab/studio/static/looper.js
// The live looper on the Synths page (fragments/looper.html; docs synths.md,
// "The looper"): twelve slots, A-L, each a loop of what the keys played,
// recorded on the loop's bar lines and played round until stopped, at its
// own level — a whole song played live, layer on layer.
// - Space (on this page always the looper's, never the phrase — the letters
//   layout's tap too, letters.js; never from a field, a grid or a dialog): on the
//   selected empty slot, record: the take starts on the next bar line
//   (the loop's while the player's ▶ plays, else the looper's own silent
//   clock: the looper never starts the page's loop); again, stop, rounded up to the
//   bar line ahead; the selection moves to the next empty slot. On a filled
//   slot Space plays or stops it at the next bar. Shift+Space (and the
//   rail's stop) stops every loop, then the transport's stop-everything. A click selects a slot.
// - What it hears: everything (the master: keys, drums, pads, a loop the
//   player started) or, "Records: keys" (synthlab.looperSource), what is
//   played by hand (audio.js getPlayed), either through the Perform FX as
//   heard (pfx.js recTap) — never its own loops: they
//   play in after the master (S.getMix, before the volume). Its own recorder (looprec-worklet.js) holds raw samples between
//   two context frames, cut as heard (the output latency later); a take is
//   whole bars, never past limits.MAX_LOOPER_SECONDS (data-max-seconds);
//   the samples come over in chunks and the take is kept here. A stop just
//   past a bar line as heard (an eighth of a bar) ends on it, else on the
//   bar line ahead.
// - The first repeat is seamless: at the stop the samples in hand start as
//   a one-shot on the end bar line (gone already: now, as far in as it has
//   gone); when the last ones arrive the looping source takes over at the
//   same place.
// - Always listening: from the first note a ring (looptake.js) holds the last
//   two minutes; "Keep what I just played" (Alt+K) cuts the last phrase out
//   of it into the empty slot, whole bars, on the bar line while a clock runs.
// - Change (half, double, an overdub) keeps what was before, for Undo change;
//   a cleared slot comes back with Undo clear. Mute lets a loop go on round.
// - Change works on `tgt()`: the selected loop, else the last one touched —
//   a take done, Space's selection is already on the next empty slot.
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
// - How a loop is played (loopshape.js: a part of it, backwards, slower,
//   faster) changes while it sounds: the source is swapped for one of the new
//   cycle, counted from the same bar line, so it never slides off the beat.
//   The set logs it, and the sound (pan, low pass…), for the Song.
// - A loop's `tape` (bars; 0 cuts): played or stopped it comes up to speed or
//   runs down over them from the bar line, a one-shot beside the source.
// - Four slots on one recording (loopsplit.js) are slots like any other: they
//   share a `group`, each its `voice` (1-4, its colour). A scene
//   (loopscenes.js) is `mix()` kept and `launch()`ed on a bar line.
// Budget: <= 1095 code lines (250 -> 286: loop key per take + loop-to-sample;
// 286 -> 370: live beat pips, pad reset progress, beats/time left, queued states, fixed bar length;
// 370 -> 440: 1-bar count-in, slot overdub, mini waveform preview;
// 440 -> 820: the genre board — saved boards and scenes, browsing saved
// patterns into slots, the board's effects, note variations, freezing notes
// to audio, the live audio FX a slot, its own MIDI file (loop-midi.js). The
// board is threaded through the slots and the set: its own island needs an
// interface between the two first).
// 820 -> 950: takes of minutes, the ring and what was just played, half /
// double / undo, mute, bring back, the panels; the arrays are looptake.js's;
// 950 -> 958: `put`, a loop cut from a live recording into the next slot;
// 958 -> 1055: a loop played another way as it sounds, scenes of the whole mix
// on one bar line, and both in the log (their own halves are loopshape.js's
// and loopscenes.js's; the slots' sources, gains and log are here);
// 1055 -> 1095: the tape's start and stop, on the same sources.

(() => {
  "use strict";
  const S = (window.synthlab ??= {});
  const KEY = "synthlab.looper", SRC = "synthlab.looperSource", LEN = "synthlab.looperLen", CNT = "synthlab.looperCountIn", LENS = [0, 1, 2, 4, 8, 16, 32], LET = "ABCDEFGHIJKL", MAX_LOG = 4096;
  const { PLAIN, isPlain, clean, same, seconds, cycle, head, tape, tapeAt } = S.loopShape;
  const $ = (id) => document.getElementById(id), root = () => $("looper");
  const slots = [...LET].map((letter) => ({ letter, id: "", n: 0, clip: "", bars: 0, level: 1, shape: {...PLAIN}, tape: 0, spin: null, wind: null, group: "", voice: 0, live: [], cyc: null, buf: null, peaks: null, src: null, gain: null, on: false, at: 0, stopAt: 0 }));
  // a slot's loops: "A", then "A2"… once cleared and recorded again (a play in the log names its loop);
  // set.takes: every loop of the set by its key, {clip, bars} — a cleared one still plays in the set's past
  // what the Change panel works on: the selected loop, else the last one touched (a take done, Space's
  // selection is already on the next empty slot); `cleared`: the last ✕, to bring back
  let last = 0, cleared = null, open = "", tab = "play";
  const tgt = () => (filled(slots[sel]) ? slots[sel] : slots[last]);
  let own = null; // the looper's own clock {t0, bar, bpm}: null while the page's ▶ gives the bar lines
  let set = { live: false, log: [], takes: {}, base: 0, ref: null, bar: 2, bpm: 120 }, rec = null, sel = 0, node = null, nodeCtx = null, from = null, was = false, raf = 0;
  const r3 = (x) => Math.round(x * 1000) / 1000, ctx = () => S.getCtx?.();
  const keysOnly = () => localStorage.getItem(SRC) === "keys"; // else everything heard (the mix)
  const lenBars = () => { const v = Number(localStorage.getItem(LEN)) || 0; return LENS.includes(v) ? v : 0; };
  const countIn = () => localStorage.getItem(CNT) === "1";
  const filled = (s) => !!(s.buf || s.clip);
  const bb = () => S.barBeats?.() || 4;
  const barLen = () => bb() * 60 / (S.tempo?.() || 120);
  // the longest take: limits.MAX_LOOPER_SECONDS, or what its WAV may weigh at this device's rate
  const maxSec = () => Math.min(Number(root()?.dataset.maxSeconds) || 60, (Number(root()?.dataset.maxBytes) || 24e6) * 0.97 / (4 * (ctx()?.sampleRate || 48000)));
  const plural = (n, w) => `${n} ${w}${n === 1 ? "" : "s"}`;
  const setAt = (t) => (set.ref == null ? set.base : set.base + (t - set.ref) / set.bar);
  const fmtSec = (t) => `${Math.max(0, t).toFixed(1)}s`;
  const meterLabel = () => root()?.dataset.meter || `${bb()}/4`;

  // ---- nothing kept: a page load starts clean (no slot, no set); an earlier version's slots are dropped
  try { localStorage.removeItem(KEY); } catch {}

  // ---- the set's log --------------------------------------------------------
  function log(op, s, t, v, turn) {
    if (!set.live) return;
    const bar = Math.round(setAt(t) * 16) / 16, moves = { level: () => ({ v: r3(v) }), shape: () => ({ shape: s.shape }), fx: () => ({ fx: heardFx(s) }) }[op];
    if (op === "play" || op === "fx") {
      const now = JSON.stringify(heardFx(s));
      if (op === "fx" && s.told === now) return;
      s.told = now;
    }
    // (moved again before a scene's own change on the bar line ahead: that one never sounds)
    if (moves && set.log.some((e) => e.bar > bar)) set.log = set.log.filter((e) => !(e.bar > bar && e.op === op && e.slot === s.letter));
    const last = set.log.at(-1);
    if (moves && last?.op === op && last.slot === s.letter && last.bar === bar) return void Object.assign(last, moves());
    if (set.log.length >= MAX_LOG) return S.toast?.("The set's log is full: keep it to the Song, or start a new set.");
    const e = { bar, slot: s.letter, op, ...moves?.() };
    if (op === "play") {
      Object.assign(e, { v: r3(v), loop: s.id });
      if (!isPlain(s.shape)) e.shape = s.shape;
      if (Object.keys(defaultFx).some((k) => heardFx(s)[k] !== defaultFx[k])) e.fx = heardFx(s);
    }
    if (turn) e.tape = turn; // (bars it came up to speed, or ran down, over)
    set.log.push(e);
  }
  function begin(at) { set = { live: true, log: [], takes: {}, base: 0, ref: at, bar: barLen(), bpm: S.tempo?.() || 120 }; }
  // the set's clock goes on from `at` (a bar line), the slots that were playing back in on it, from their start
  function resume(at) {
    set.ref = at;
    for (const s of slots) if (s.on && s.buf && !s.src) { startSrc(s, at); log("play", s, at, s.level); }
  }

  // ---- playback --------------------------------------------------------------
  let soloSlot = null;
  const defaultFx = {pan:0, tone:100, swing:0, pulse:0, muted:false};
  // a slot's sound as heard: another slot's solo mutes it
  const heardFx = (s) => ({ ...defaultFx, ...s.fx, muted: !!(s.fx?.muted || (soloSlot && soloSlot !== s)) });
  // to `v` from `when` (0: now), whatever was on its way
  function ease(param, v, tc, when = 0) {
    const now = param.owner.currentTime;
    param.to.cancelScheduledValues(now);
    param.to.setTargetAtTime(v, Math.max(now, when), tc);
  }
  function applyFx(s, when) {
    if (!s.fxGraph) return;
    const {filter, pan, gate, panDepth, pulseDepth} = s.fxGraph, owner = gate.context, fx = heardFx(s);
    const depth = fx.muted ? 0 : fx.pulse / 200;
    ease({owner, to:filter.frequency}, Math.min(owner.sampleRate / 2, 45 * 500 ** (fx.tone / 100)), .012, when);
    ease({owner, to:pan.pan}, fx.pan / 100, .01, when);
    ease({owner, to:panDepth.gain}, fx.swing / 100 * (1 - Math.abs(fx.pan / 100)), .01, when);
    ease({owner, to:pulseDepth.gain}, depth, .01, when);
    ease({owner, to:gate.gain}, fx.muted ? 0 : 1 - depth, .01, when);
  }
  function setLevel(s, when) {
    if (s.gain) ease({owner:s.gain.context, to:s.gain.gain}, s.level, .007, when);
  }
  // the slots' sound changed by hand: heard now, and in the set
  function voiced(some) {
    for (const s of some) { applyFx(s); if (s.on && s.src && runs()) log("fx", s, ctx().currentTime); }
  }
  // the auto pan's and the pulse's sine: round once a bar, from the bar line (as the Song renders it)
  function sweep(s, at, t) {
    const g = s.fxGraph, c = ctx(), bar = activeClk()?.bar || barLen(), from = at + Math.max(0, Math.ceil((t - at) / bar - 1e-6)) * bar;
    try { g.rate?.stop(from); } catch {}
    g.rate = c.createOscillator(); g.rate.frequency.value = 1 / bar;
    g.rate.connect(g.panDepth); g.rate.connect(g.pulseDepth); g.rate.start(from);
  }
  function gainOf(s) {
    const c = ctx(), fresh = !s.gain || s.gain.context !== c;
    if (fresh) {
      const filter = c.createBiquadFilter(), pan = c.createStereoPanner(), gate = c.createGain();
      const panDepth = c.createGain(), pulseDepth = c.createGain();
      filter.Q.value = -3;
      filter.frequency.value = Math.min(22000, c.sampleRate / 2);
      panDepth.gain.value = pulseDepth.gain.value = 0;
      panDepth.connect(pan.pan);
      pulseDepth.connect(gate.gain);
      s.gain = c.createGain();
      s.gain.gain.value = s.level;
      s.gain.connect(filter).connect(pan).connect(gate);
      s.fxGraph = {filter, pan, gate, rate: null, panDepth, pulseDepth};
    }
    s.fxGraph.gate.connect(S.getMix());
    if (fresh || !s.src) applyFx(s);
    return s.gain;
  }
  function resetSlotFx(s) {
    if (soloSlot === s) soloSlot = null;
    s.fx = {...defaultFx};
    voiced(slots);
  }
  document.addEventListener("input", e => {
    const field = e.target.dataset?.boardFx;
    if (!field) return;
    const s = tgt();
    s.fx = {...defaultFx, ...s.fx, [field]:+e.target.value};
    voiced([s]);
  });
  // what goes round: the loop, or the cycle its way of playing makes of it (kept until either changes)
  function round(s) {
    if (isPlain(s.shape)) return s.buf;
    if (s.cyc?.of !== s.buf || !same(s.cyc.shape, s.shape)) {
      const b = s.buf, [L, R] = cycle([b.getChannelData(0), b.getChannelData(b.numberOfChannels - 1)], b.sampleRate, s.shape);
      s.cyc = { of: b, shape: s.shape, buf: bufOf(L, R, L.length, L.length, b.sampleRate) };
    }
    return s.cyc.buf;
  }
  const SWAP = 0.012; // one way of playing into the next, s (loopshape.py SWAP_S)
  // its phase 0 on `at`: a bar line already gone starts now, as far in as the loop has gone
  // (`t`: a swap, faded in there)
  function startSrc(s, at, t = 0) {
    const c = ctx(), src = c.createBufferSource(), env = c.createGain(), from = t || Math.max(at, c.currentTime + 0.005), into = gainOf(s);
    src.buffer = round(s); src.loop = true; src.connect(env).connect(into);
    if (t) { env.gain.setValueAtTime(0, t); env.gain.linearRampToValueAtTime(1, t + SWAP); } else sweep(s, at, from);
    src.start(from, (from - at) % src.buffer.duration);
    src.onended = () => env.disconnect();
    s.live = [...s.live.filter((x) => x.to > c.currentTime), { src, env, from, to: Infinity }];
    s.src = src; s.at = at; s.stopAt = 0; s.spin = s.wind = null;
  }
  // the tape beside the source from `from`: up to speed, or down from `offset` s into its cycle; its env
  function reel(s, from, T, up, offset = 0) {
    const c = ctx(), b = round(s), sr = b.sampleRate, src = c.createBufferSource(), env = c.createGain(), t = Math.max(from, c.currentTime + 0.005);
    const [L, R] = tape([b.getChannelData(0), b.getChannelData(b.numberOfChannels - 1)], Math.round(offset * sr), T * sr, Math.ceil((T + (up ? SWAP : 0)) * sr), up);
    src.buffer = bufOf(L, R, L.length, L.length, sr); src.connect(env).connect(gainOf(s));
    if (t - from < src.buffer.duration) src.start(t, t - from);
    src.onended = () => env.disconnect();
    s.live.push({ src, env, from, to: from + src.buffer.duration });
    return env;
  }
  const tapeSec = (s) => s.tape * (activeClk()?.bar || barLen());
  // a loop played from the bar line `at`, at once or as its tape comes up to speed
  function play(s, at) {
    const T = tapeSec(s);
    if (!T) return startSrc(s, at);
    startSrc(s, at, at + T); sweep(s, at, at); // (it joins where the tape has got to)
    const env = reel(s, at, T, true);
    env.gain.setValueAtTime(1, at + T); env.gain.linearRampToValueAtTime(0, at + T + SWAP);
    s.spin = { at, T };
  }
  // …and stopped on it: cut there, or run down from there. The bars it takes
  function windDown(s, at) {
    const T = tapeSec(s), offset = (at - s.at) % (s.src?.buffer.duration || 1);
    stopSrc(s, at);
    if (!T || !s.src || at < s.at) return 0;
    reel(s, at, T, false, offset);
    s.wind = { at, T, offset }; s.stopAt = at + T;
    return s.tape;
  }
  function stopSrc(s, at = 0) {
    const later = at > (ctx()?.currentTime ?? 0) + 0.005;
    for (const x of s.live) { try { x.src.stop(at); } catch {} x.to = Math.min(x.to, at); }
    if (later) { s.stopAt = at; return; }
    s.live = []; s.src = s.spin = s.wind = null; s.at = 0; s.stopAt = 0;
  }
  // the sounding loop goes on another way from `when`, still counted from its own bar line
  function swap(s, when = 0) {
    if (!s.src) return;
    const t = Math.max(when, ctx().currentTime + 0.01);
    if (t <= s.at) { // not begun: it begins the new way
      for (const x of s.live) if (x.from >= s.at) { x.src.stop(); x.to = 0; }
      if (s.spin) play(s, s.at); else startSrc(s, s.at);
      return log("shape", s, s.at);
    }
    for (const x of s.live) {
      if (x.to < t) continue; // on its way out already
      if (x.from >= t) { x.src.stop(); x.to = 0; continue; }
      x.env.gain.cancelScheduledValues(t);
      x.env.gain.setValueAtTime(1, t); x.env.gain.linearRampToValueAtTime(0, t + SWAP);
      try { x.src.stop(t + SWAP); } catch {}
      x.to = t + SWAP;
    }
    startSrc(s, s.at, t);
    if (runs()) log("shape", s, t);
  }
  // loopshape.js's gesture and the Play tab: a loop played another way, at once
  function reshapeLive(s, patch) {
    const shape = clean({ ...s.shape, ...patch }), b = s.buf;
    if (!filled(s) || same(shape, s.shape)) return;
    if (rec && slots[rec.i] === s) return S.toast?.("Finish the take first.");
    if ((b ? seconds(b.length, b.sampleRate, shape) : 0) > S.loopShape.MAX_SECONDS) return S.toast?.("Too long at that speed: play a shorter part of it first.");
    s.shape = shape; if (s.on) swap(s); paint();
  }
  // (what works on the recording itself wants to hear all of it, as it was recorded)
  const asPlayed = (s) => isPlain(s.shape) || void S.toast?.("This loop is played another way: press As recorded (Change, Play) first.");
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
  const playingNotes = new Map();
  let serial = 0, requestId = 0, noteTimer = null;
  function silenceNotes(slot) {
    requestId++;
    for (const [key, voice] of playingNotes) {
      if (slot && key !== slot) continue;
      for (const [id, event] of voice.active) {
        S.loopVoice.release(id, Math.max(ctx().currentTime, event.at + .005));
      }
      playingNotes.delete(key);
    }
    if (!playingNotes.size) { clearInterval(noteTimer); noteTimer = null; }
    paint();
  }
  let freezeBusy = false, hotSince = 0, retryAfter = 0;
  function monitorLoad() {
    const now = performance.now(), load = S.liveLoad;
    if (!$("board-auto")?.checked || !playingNotes.size || !load || now - load.at > 1000 ||
        load.cpu < 80 || now < retryAfter || freezeBusy || !slots.some(s => !filled(s))) {
      hotSince = 0;
      return;
    }
    hotSince ||= now;
    if (now - hotSince >= 2000) {
      const candidate = [...playingNotes.values()].find(a => a.slot.clip && !a.freeze && !a.slot.originalNotes);
      if (candidate) void freezeNotes(candidate, true);
      retryAfter = now + 10000;
      hotSince = 0;
    }
  }
  async function freezeNotes(a, automatic = false) {
    if (a?.slot.originalNotes) return S.toast?.("Restore original notes before freezing.");
    if (freezeBusy || !a?.slot.clip || a.freeze) return S.toast?.("Start live notes on a saved slot first.");
    const dest = slots.find(s => !filled(s));
    if (!dest) return S.toast?.("Leave a slot empty for the frozen audio.");
    freezeBusy = true;
    const form = new FormData(), src = a.slot, clip = src.clip;
    form.set("take", clip);
    form.set("bpm", String(60 / a.beat));
    form.set("current", "1");
    form.set("meter", root().dataset.meter);
    try {
      const result = await S.send("/loop/board-render", form);
      const encoded = result?.headers.get("X-Clip-Name");
      if (!encoded) return;
      const name = decodeURIComponent(encoded);
      const buf = await S.fetchBuffer("/clip/" + encodeURIComponent(name) + ".wav");
      if (!buf || playingNotes.get(src) !== a || src.clip !== clip || filled(dest) ||
          (automatic && !$("board-auto")?.checked)) return S.toast?.("Render kept in Clips.");
      if (Math.abs(buf.duration - a.length) > .02) return S.toast?.("Render length changed. Audio kept in Clips.");
      assignClip(dest, {clip:name, bars:src.bars, label:"Frozen " + (src.label || src.letter), level:src.level});
      dest.buf = buf;
      const now = ctx().currentTime;
      const at = a.anchor + Math.max(1, Math.ceil((now + .12 - a.anchor) / a.length)) * a.length;
      a.freeze = {dest, at, buf};
      S.toast?.("Slot " + src.letter + " switches to audio in " + dest.letter + " next cycle.");
    } catch (err) { S.toast?.(String(err), "error"); }
    finally { freezeBusy = false; }
  }
  function pumpNotes() {
    for (const voice of playingNotes.values()) scheduleSlot(voice);
  }
  function scheduleSlot(a) {
    if (!root() || rec || a.slot.on || a.slot.notes !== a.notes) return silenceNotes(a.slot);
    const now = ctx().currentTime;
    if (a.freeze) {
      const {dest, at, buf} = a.freeze;
      if (dest.buf !== buf || dest.on) a.freeze = null;
      else if (now + .075 >= at) {
        if (!runs()) own = {t0:at, bar:a.bar, bpm:60 / a.beat};
        if (!set.live) begin(at);
        else if (set.ref == null) resume(at);
        set.takes[dest.id] = {clip:dest.clip, bars:dest.bars};
        dest.on = true;
        startSrc(dest, at);
        log("play", dest, at, dest.level);
        playingNotes.delete(a.slot);
        if (!playingNotes.size) { clearInterval(noteTimer); noteTimer = null; }
        return paint();
      }
    }
    for (const [id, event] of a.active) if (event.end <= now) a.active.delete(id);
    if (a.start + a.length < now) {
      a.start += Math.floor((now - a.start) / a.length) * a.length;
      a.index = 0;
    }
    for (let i = 0; i < 800; i++) {
      const [offset, duration, midi, velocity] = a.notes[a.index];
      const at = a.start + offset * a.beat;
      if (at > now + .075) break;
      const end = Math.min(at + duration * a.beat, a.start + a.length);
      if (at >= now - .02 && end > now && a.slot.level > 0) {
        const id = "loop-preview-" + (++serial);
        if (!S.loopVoice.play(id, midi, Math.min(1, velocity * a.slot.level), at, end)) {
          silenceNotes();
          return S.toast?.("This patch needs rendered playback.");
        }
        a.active.set(id, {at, end});
      }
      if (++a.index === a.notes.length) { a.start += a.length; a.index = 0; }
    }
  }
  function varyNotes(s, restore) {
    if (rec || !s.notes?.length) return S.toast?.("Select a recorded note slot.");
    const source = s.originalNotes || s.notes;
    if (restore) {
      silenceNotes(s);
      s.notes = source;
      s.originalNotes = null;
      return;
    }
    const value = (id,lo,hi) => Math.max(lo,Math.min(hi,Math.round(Number($("board-"+id).value) || 0)));
    const shift = value("shift",-24,24), chance = value("chance",0,100);
    const repeat = value("repeat",1,8), hits = value("hits",0,16);
    const rate = Number($("board-speed").value), length = s.bars * bb();
    const result = [];
    function add(pos,dur,note,velocity) {
      if (pos >= length || Math.random()*100 >= chance) return;
      const step = Math.min(dur,length-pos) / repeat;
      for (let k=0; k<repeat && result.length<=2400; k++) {
        result.push([pos + k*step, step*(repeat>1 ? .85 : 1), Math.max(0,Math.min(127,note+shift)),velocity]);
      }
    }
    if (hits) {
      let i=0;
      for (let k=0; k<16*s.bars*rate; k++) {
        if ((k*hits)%16 >= hits) continue;
        const [,dur,note,vel] = source[i++ % source.length];
        add(k*bb()/16/rate, Math.min(dur,bb()/hits)/rate, note,vel);
      }
    } else {
      for (let pass=0; pass<rate; pass++) {
        for (const [pos,dur,note,vel] of source) add((pass*length+pos)/rate,dur/rate,note,vel);
      }
    }
    if (!result.length || result.length>2400) return S.toast?.("Choose settings that give 1 to 2400 notes.");
    silenceNotes(s);
    s.originalNotes = source;
    s.notes = result.sort((a,b) => a[0]-b[0]);
  }
  async function listenNotes() {
    if (playingNotes.has(tgt())) return silenceNotes(tgt());
    const slot = tgt(), token = ++requestId;
    if (rec || slot.on || slot.stopAt > (ctx()?.currentTime || 0) || !slot.notes?.length)
      return S.toast?.("Select a stopped keys recording with captured notes.");
    if (!await S.loopVoice?.ready()) return S.toast?.("Live playback unavailable. Use Add with current synth.");
    if (token !== requestId || slot.on || rec || !slot.notes?.length) return;
    const c = ctx(), first = playingNotes.values().next().value;
    const bar = first?.bar || activeClk()?.bar || barLen();
    const start = runs() ? nextBar(c) : first
      ? first.anchor + Math.max(0, Math.ceil((c.currentTime + .03 - first.anchor) / bar)) * bar
      : c.currentTime + .05;
    playingNotes.set(slot, {slot, bar, anchor:start, start, notes:slot.notes,
      length:slot.bars * bar, beat:bar / bb(), index:0, active:new Map()});
    noteTimer ??= setInterval(pumpNotes, 20);
    pumpNotes();
    paint();
  }
  window.addEventListener("pagehide", () => silenceNotes());

  function halt() {
    silenceNotes();
    const c = ctx(), t = c?.currentTime ?? 0;
    for (const s of slots) { if (s.src) { stopSrc(s); log("stop", s, t); } s.on = false; s.at = 0; s.stopAt = 0; }
    if (rec) cancel("Stopped, so the take was dropped.");
    if (set.live && set.ref != null) { set.base = Math.ceil(setAt(t) - 1e-6); set.ref = null; }
    own = null; paint();
  }
  async function toggle(i, line) {
    const s = slots[i];
    if (s.on) {
      s.on = false;
      if (runs()) { const at = line ?? nextBar(ctx()); log("stop", s, at, 0, windDown(s, at)); }
      else stopSrc(s);
      return paint();
    }
    const c = ctx(), cut = s.wind?.at || s.stopAt;
    if (cut && c && c.currentTime < cut) { // not stopped yet: it plays on
      const at = cut;
      for (const x of s.live) if (x.from >= cut) { x.src.stop(); x.to = 0; }
      s.on = true; startSrc(s, at); log("play", s, at, s.level);
      return paint();
    }
    S.ensureCtx?.(); ctx()?.resume?.();
    if (!(await load(s))) return;
    const at = line ?? nextBar(ctx());
    if (!set.live) begin(at);
    else if (set.ref == null) resume(at); // (not the poll's: it might pick the bar after)
    set.takes[s.id] = {clip:s.clip, bars:s.bars};
    s.on = true; stopSrc(s, s.wind ? at : 0); play(s, at); log("play", s, at, s.level, s.tape); paint();
  }
  // the transport stopped: every loop stops and the set's clock stands at the
  // bar line ahead; it started: the playing ones come back on its first bar
  function poll() {
    const c = ctx(), on = !!S.isPlaying?.();
    if (c?.state === "running" && ringCtx !== c) void listen();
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
    // a take of a set length (or as long as one may be) ends itself: its first pass ready before the line
    if (c && rec && !rec.stopping && !rec.dub && c.currentTime > rec.end - 0.4) close(rec.most);
    monitorLoad();
    if (c) for (const s of slots) if (!s.on && s.stopAt && c.currentTime >= s.stopAt) { s.src = s.wind = null; s.at = 0; s.stopAt = 0; }
    was = on;
    paint();
  }

  // ---- recording -------------------------------------------------------------
  // Always listening, once a key has sounded: a second recorder of the same kind, never stopped, writes the
  // last RING seconds round and round (looptake.js Ring), for "Keep what I just played"
  const RING = 120;
  let keptTo = -1; // the last note kept so far, on the context's clock
  let ring = null, ringNode = null, ringFrom = null, ringCtx = null;
  const hears = () => S.recTap(keysOnly() ? S.getPlayed() : S.getMaster());
  async function listen() {
    const c = ctx();
    if (!c || !root()) return;
    if (ringCtx !== c) {
      ringCtx = c; ring = null; keptTo = -1;
      try { await c.audioWorklet.addModule(window.synthlab.worklet("looprec-worklet.js")); } catch { ringCtx = null; return; }
      ringNode = new AudioWorkletNode(c, "loop-rec", { numberOfInputs: 1, numberOfOutputs: 1, outputChannelCount: [1], channelCount: 2, channelCountMode: "explicit" });
      ringNode.connect(c.destination); ringFrom = null;
      const mine = ring = new S.loopTake.Ring(Math.round(RING * c.sampleRate), Math.ceil((c.currentTime + 0.05) * c.sampleRate));
      ringNode.port.onmessage = ({ data: m }) => { if (m.chunk) { mine.put(m.chunk, m.k, m.at); ringNode.port.postMessage({ give: m.chunk }, [m.chunk[0].buffer, m.chunk[1].buffer]); } };
      ringNode.port.postMessage({ arm: mine.from, max: Number.MAX_SAFE_INTEGER / 2 });
    }
    const src = hears();
    if (ringNode && ringFrom !== src) { try { ringFrom?.disconnect(ringNode); } catch {} src.connect(ringNode); ringFrom = src; }
  }
  for (const t of ["key-note", "drum-hit"]) document.addEventListener(t, (e) => { if (e.detail?.vel !== undefined || t === "drum-hit") void listen(); });
  // the bars just played become a loop, playing from the next bar line
  async function keepPlayed() {
    if (rec) return stopRec();
    const c = ctx(), i = slots.findIndex((x) => !filled(x));
    if (!c || !ring) return S.toast?.("Nothing played yet: play something, then keep it.");
    if (i < 0) return S.toast?.("All twelve slots hold a loop: clear one first (its take stays in the Loops list).");
    const now = c.currentTime, lag = S.outLatency?.() || 0, sr = c.sampleRate, clk = activeClk(), bar = clk?.bar || barLen();
    const line = clk && ((t) => clk.t0 + Math.floor((t - clk.t0) / bar + 1e-6) * bar);
    const notes = S.keyCapture?.recent?.(now - lag) || [], oldest = ring.oldest / sr - lag;
    // (no note in reach — pads, a loop it heard —: the last bars, whatever they hold)
    // (a phrase kept is not kept again with the next one; nothing new since: that phrase, again)
    const heardNotes = notes.filter((n) => n[1] > oldest), fresh = heardNotes.filter((n) => n[0] > keptTo);
    const got = S.loopTake.phrase(fresh.length ? fresh : heardNotes, bar, line, lenBars(), oldest)
      || { start: Math.max(oldest, (line || ((t) => t))(now - lag) - (lenBars() || 4) * bar), bars: lenBars() || 4 };
    if (got.bars * bar > maxSec()) got.bars = Math.max(1, Math.floor(maxSec() / bar));
    await new Promise((go) => setTimeout(go, 120)); // the last chunk on its way
    const len = Math.round(got.bars * bar * sr), [L, R] = ring.cut(Math.round((got.start + lag) * sr), len), s = slots[i];
    if (!L.some((x) => Math.abs(x) > 1e-4)) return S.toast?.("Nothing was heard in those bars.");
    if (filled(s) || rec) return;
    s.n += 1; s.id = s.n === 1 ? s.letter : `${s.letter}${s.n}`;
    Object.assign(s, { buf: bufOf(L, R, len, len, sr), bars: got.bars, clip: "", peaks: null, history: [], notes: [], originalNotes: null });
    const id = s.id;
    keptTo = Math.max(keptTo, ...heardNotes.map((n) => n[0]));
    last = i; advance(i);
    await toggle(i);
    await keepTake(s, { at: got.start, end: got.start + got.bars * bar, bars: got.bars }, id);
  }
  // Space's selection goes on to the next empty slot
  function advance(i) {
    const next = slots.findIndex((x, k) => k > i && !filled(x)), any = slots.findIndex((x) => !filled(x));
    sel = next >= 0 ? next : any >= 0 ? any : sel;
  }
  async function wire(c) {
    if (nodeCtx !== c) {
      await c.audioWorklet.addModule(window.synthlab.worklet("looprec-worklet.js"));
      node = new AudioWorkletNode(c, "loop-rec", { numberOfInputs: 1, numberOfOutputs: 1, outputChannelCount: [1], channelCount: 2, channelCountMode: "explicit" });
      node.connect(c.destination); node.port.onmessage = heard; nodeCtx = c; from = null;
    }
    const src = hears();
    if (from !== src) { try { from?.disconnect(node); } catch {} src.connect(node); from = src; }
  }
  async function record(i, dub = false) {
    silenceNotes();
    if (rec) return;
    const s = slots[i];
    if (dub && !asPlayed(s)) return;
    if (dub && s.originalNotes) return S.toast?.("Restore notes before adding an overdub.");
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
      take: new S.loopTake.Take(max), pk: [] };
    last = i;
    node.port.postMessage({ arm: rec.from, max });
    paint();
  }
  // the bar line nearest as heard when the press is just past one (an eighth of a bar), else the one ahead
  function stopRec() {
    const r = rec, c = ctx(), t = c.currentTime - (r.at + r.lag), x = t / r.bar;
    if (r.stopping) return;
    if (t <= 0) return cancel(); // before its first bar line: nothing taken
    close(Math.min(r.most, Math.max(1, x - Math.floor(x) < 0.125 ? Math.floor(x) : Math.ceil(x))));
  }
  function close(bars) {
    const r = rec, c = ctx(), sr = r.sr;
    r.bars = bars; r.end = r.at + bars * r.bar; r.stopping = true;
    node.port.postMessage({ end: r.from + Math.round(bars * r.bar * sr) });
    if (r.dub) return paint();
    // the first pass from what is in hand, on the end bar line (gone: now, as far in as it has gone) —
    // its first seconds only: the whole loop takes over a moment later
    const t0 = Math.max(r.end, c.currentTime + 0.005), got = r.take.got, len = Math.min(Math.round(bars * r.bar * sr), 8 * sr);
    if (got && (t0 - r.end) * sr < Math.min(got, len)) {
      r.head = c.createBufferSource(); r.head.buffer = bufOf(r.take.L, r.take.R, got, len, sr);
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
      if (r) { r.take.put(m.chunk, m.k, m.at); let top = 0; for (let j = 0; j < m.k; j += 32) top = Math.max(top, Math.abs(m.chunk[0][j])); r.pk.push(top); }
      return node.port.postMessage({ give: m.chunk }, [m.chunk[0].buffer, m.chunk[1].buffer]);
    }
    if (!r || m.done == null) return;
    rec = null;
    const s = slots[r.i], len = Math.round(r.bars * r.bar * r.sr);
    if (r.dub && s.clip) (s.history ??= []).push({clip:s.clip, notes:s.notes || [], notes2:s.notes2 || [], bars:s.bars});
    s.n += 1; s.id = s.n === 1 ? s.letter : `${s.letter}${s.n}`; s.peaks = null;
    if (r.dub && s.buf) {
      const d = s.buf.duration, off = Math.round((((r.at - (s.at || r.at)) % d + d) % d) * r.sr);
      r.offsetSeconds = off / r.sr;
      s.buf = mixBuf(s.buf, r.take.L, r.take.R, m.done, off, r.sr); s.clip = ""; s.on = true;
      set.takes[s.id] = { clip: "", bars: s.bars };
      const phase = s.at || r.at; stopSrc(s); startSrc(s, phase);
      paint(); keepTake(s, r, s.id);
      return;
    }
    stopSrc(s);
    s.buf = bufOf(r.take.L, r.take.R, m.done, len, r.sr); s.bars = r.bars; s.clip = ""; s.history = []; s.originalNotes = null; s.on = true;
    set.takes[s.id] = { clip: "", bars: r.bars };
    startSrc(s, r.end); // the head hands over where the loop starts: the same samples there
    try { r.head?.stop(Math.max(r.end, ctx().currentTime + 0.005)); } catch {}
    log("play", s, r.at, s.level);
    advance(r.i);
    paint(); keepTake(s, r, s.id);
  }
  async function keepTake(s, r, id) {
    const beat = 60 / (S.tempo?.() || 120);
    // (two hands: the other's notes apart, a loop of its own — hands.js)
    for (const [key, other] of [["notes", false], ["notes2", true]]) {
      const notes = S.keyCapture?.notesIn?.(r.at, r.end, beat, other) || [];
      if (r.dub) {
        for (const n of notes) n[0] = (n[0] + (r.offsetSeconds || 0) / beat) % (s.bars * bb());
        notes.push(...(s[key] || []));
      }
      s[key] = notes.sort((a,b) => a[0]-b[0]).slice(0,2400);
    }
    await store(s, id, `Loop ${s.letter}: ${plural(r.bars, "bar")}, kept in the Loops list too.`);
  }
  // a slot's audio and notes as a take: what the Song, the boards and the Loops list read
  async function store(s, id, say) {
    const buf = s.buf, beat = 60 / (S.tempo?.() || 120), form = new FormData();
    const fields = { name: `looper ${s.letter}`, bpm: String(r3(60 / beat)), bars: String(s.bars), notes: JSON.stringify(s.notes || []), notes2: JSON.stringify(s.notes2 || []), beat: "", looper: "1" };
    for (const [k, v] of Object.entries(fields)) form.append(k, v);
    form.append("file", await S.loopTake.wav([buf.getChannelData(0), buf.getChannelData(1)], buf.sampleRate), "take.wav");
    const got = await S.send("/take/keys", form, { refused: `Slot ${s.letter} plays, but its take was refused: it cannot go to the Song.`, done: () => say });
    const name = got?.headers?.get("X-Clip-Name");
    if (!name) return;
    let clip = name;
    try { clip = decodeURIComponent(name); } catch {}
    if (set.takes[id]) set.takes[id].clip = clip;
    if (s.id === id) s.clip = clip; // (cleared or recorded again meanwhile: the set keeps it, the slot does not)
    paint();
  }

  // ---- a loop changed: half its length, twice it, and back ------------------------
  // the slot holds other audio now: a new loop of the set, from the next bar line if it was playing
  function again(s) {
    if (!s.on) return paint();
    const at = nextBar(ctx());
    if (set.live) log("stop", s, at);
    stopSrc(s, at); startSrc(s, at); log("play", s, at, s.level); paint();
  }
  async function reshape(how) {
    const s = tgt();
    if (rec || !s.clip || !(await load(s))) return S.toast?.("Pick a saved loop first.");
    if (!asPlayed(s)) return;
    if (s.originalNotes) return S.toast?.("Restore its notes first (Notes).");
    const bars = how === "half" ? s.bars / 2 : s.bars * 2, was = s.bars * bb();
    if (bars < 1 || bars % 1) return S.toast?.(`${plural(s.bars, "bar")} has no whole half.`);
    if (s.buf.duration * bars / s.bars > maxSec()) return S.toast?.(`A loop is at most ${clockOf(maxSec())}.`);
    (s.history ??= []).push({ clip: s.clip, notes: s.notes || [], notes2: s.notes2 || [], bars: s.bars });
    const [L, R] = S.loopTake[how]([s.buf.getChannelData(0), s.buf.getChannelData(s.buf.numberOfChannels - 1)]);
    const keep = bars * bb(), cut = (notes = []) => (how === "half" ? notes.filter((n) => n[0] < keep).map(([t, d, m, v]) => [t, Math.min(d, keep - t), m, v])
      : [...notes, ...notes.map(([t, d, m, v]) => [t + was, d, m, v])].slice(0, 2400));
    s.n += 1; s.id = `${s.letter}${s.n}`;
    Object.assign(s, { buf: bufOf(L, R, L.length, L.length, s.buf.sampleRate), bars, clip: "", peaks: null, notes: cut(s.notes), notes2: cut(s.notes2) });
    set.takes[s.id] = { clip: "", bars };
    again(s);
    await store(s, s.id, `Loop ${s.letter} is ${plural(bars, "bar")} now. ↶ Undo change takes it back.`);
  }
  async function undoChange() {
    const s = tgt();
    if (rec || !s.clip || !s.history?.length) return S.toast?.("Nothing to undo on this loop.");
    const prior = s.history.pop(), from = typeof prior === "string" ? { clip: prior, notes: [] } : prior;
    silenceNotes(s); s.originalNotes = null;
    assignClip(s, { ...s, bars: s.bars, ...from, peaks: null });
    if (s.on && !(await load(s))) { stopSrc(s); s.on = false; }
    again(s);
  }

  // ---- the set kept, a new set, a slot cleared -----------------------------------
  async function keepSet() {
    const ends = set.log.map((e) => (e.op === "stop" ? e.bar + (e.tape || 0) : 0)); // (one still running down: to its end)
    const bars = Math.ceil(Math.max(setAt(ctx()?.currentTime ?? 0), ...ends) - 1e-6), held = {};
    for (const [k, x] of Object.entries(set.takes)) if (x?.clip && x.bars) held[k] = { clip: x.clip, bars: x.bars };
    if (!set.live || bars < 1) return S.toast?.("Nothing has played in the set yet.");
    const keys = Object.keys(held), kept = (e) => (e.op === "play" ? held[e.loop || e.slot] : keys.some((k) => k[0] === e.slot));
    const form = new FormData(), fields = { log: JSON.stringify(set.log.filter(kept)), slots: JSON.stringify(held),
      bars: String(bars), bpm: String(r3(set.bpm)), meter: root()?.dataset.meter || "4/4" };
    for (const [k, v] of Object.entries(fields)) form.append(k, v);
    await S.send("/looper/song", form, { refused: "The set was not kept." });
  }
  function clear(s) {
    if (filled(s) && s.clip) cleared = { i: slots.indexOf(s), clip: s.clip, bars: s.bars, label: s.label, level: s.level, fx: s.fx, shape: s.shape, tape: s.tape, group: s.group, voice: s.voice, scenes: S.loopScenes.forget(slots.indexOf(s)), notes: s.notes, originalNotes: s.originalNotes, history: s.history, peaks: s.peaks };
    s.originalNotes = null; s.notes = s.notes2 = []; s.history = []; s.label = "";
    if (rec?.i === LET.indexOf(s.letter)) cancel();
    if ((s.on || s.wind) && runs()) log("stop", s, ctx().currentTime);
    stopSrc(s); Object.assign(s, { clip: "", bars: 0, buf: null, peaks: null, on: false, id: "", at: 0, stopAt: 0 }); // (its loop stays in set.takes)
    Object.assign(s, { shape: {...PLAIN}, cyc: null, tape: 0, group: "", voice: 0 }); resetSlotFx(s);
  }
  function bringBack() {
    const c = cleared, s = c && (filled(slots[c.i]) ? slots.find((x) => !filled(x)) : slots[c.i]);
    if (!s) return S.toast?.(c ? "Leave a slot empty first." : "Nothing was cleared.");
    if (s === slots[c.i]) c.scenes?.();
    cleared = null; assignClip(s, c); last = slots.indexOf(s); if (sel === last) advance(last);
  }
  function newSet() {
    cleared = null; last = 0;
    silenceNotes();
    S.loopScenes.clear();
    soloSlot = null;
    for (const slot of slots) Object.assign(slot, {fx:{...defaultFx}, shape:{...PLAIN}, cyc:null, tape:0, group:"", voice:0});
    if (rec) cancel();
    for (const s of slots) { s.originalNotes = null; s.notes = s.notes2 = []; s.history = []; s.label = ""; stopSrc(s); Object.assign(s, { clip: "", bars: 0, buf: null, peaks: null, on: false, level: 1, id: "", n: 0, at: 0, stopAt: 0 }); s.gain && (s.gain.gain.value = 1); }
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
  let rows = [], rendering = false;
  function filterRows() {
    const needle = $("board-search").value.toLowerCase();
    $("board-list").replaceChildren(...rows.flatMap(row => {
      const label = [row.star ? "★" : "", row.title, row.sound, row.kind, row.root, row.scale,
        row.bpm + " bpm", row.bars + " bars", ...row.tags].join(" ");
      return (label + row.name).toLowerCase().includes(needle) ? [new Option(label, row.name)] : [];
    }));
  }
  document.addEventListener("input", e => { if (e.target.id === "board-search") filterRows(); });
  document.addEventListener("toggle", e => {
    if (e.target.matches?.("#looper .board-browser[open]")) void browse("browse");
  }, true);
  async function browse(cmd) {
    if (rendering) return;
    rendering = true;
    try {
      const form = new FormData();
      if (cmd === "browse") {
        const response = await S.send("/loop/board-list", form);
        if (response && $("board-list")) { rows = JSON.parse(response.text); filterRows(); }
        return;
      }
      const target = slots.find(x => !filled(x)), subject = tgt();
      const editing = cmd === "effect";
      if (editing && !subject.clip) return S.toast?.("Select a saved recording first.");
      if (!target || rec || (!editing && !$("board-list").value)) return S.toast?.("Select a pattern and leave a slot free after recording.");
      const board = set, length = barLen();
      form.set("name", $("board-list").value);
      form.set("current", cmd === "revoice" ? "1" : "0");
      form.set("meter", root().dataset.meter);
      form.set("bpm", String(S.tempo?.() || 120));
      if (editing) {
        form.set("effect", $("board-effect").value);
        form.set("clip", subject.clip);
        form.set("bars", String(subject.bars));
      }
      const response = await S.send(editing ? "/loop/board-effect" : "/loop/board-render", form);
      const encoded = response?.headers.get("X-Clip-Name");
      if (!encoded) return;
      if (filled(target) || rec || set !== board || length !== barLen()) return S.toast?.("Board changed. Render saved in Clips.");
      assignClip(target, {clip:decodeURIComponent(encoded), bars:Number(response.headers.get("X-Board-Bars")), level:1});
      last = slots.indexOf(target);
      if (editing) { target.label = `${subject.label || "Loop " + subject.letter} ${$("board-effect").selectedOptions[0].text.toLowerCase()}`; S.toast?.(`In slot ${target.letter}: ▶ plays it.`); }
      advance(last);
      paint();
    } catch (err) { S.toast?.(String(err), "error"); }
    finally { rendering = false; }
  }
  const boardKey = "synthlab.looper.boards.1";
  function assignClip(s, data) {
    s.n++;
    s.id = s.n === 1 ? s.letter : s.letter + s.n;
    Object.assign(s, {clip:data.clip, bars:data.bars, label:data.label, level:data.level,
      fx:{...defaultFx,...data.fx}, shape:clean(data.shape), tape:data.tape || 0, group:data.group || "", voice:data.voice || 0, originalNotes:data.originalNotes || null, notes:data.notes || [], notes2:data.notes2 || [], peaks:data.peaks, history:[...(data.history || [])], buf:null});
    setLevel(s); applyFx(s);
    set.takes[s.id] = {clip:s.clip, bars:s.bars};
  }
  // the mix as it is: a scene (null: a slot with no loop)
  const mix = () => ({ on: slots.map((s) => s.on), solo: soloSlot?.letter || "",
    slots: slots.map((s) => (filled(s) ? { level: s.level, fx: {...defaultFx, ...s.fx}, shape: s.shape, tape: s.tape } : null)) });
  // a mix from the next bar line, all of it at once: every slot on or off, and with `slots` its level, sound
  // and way of playing. The line, or null while it cannot
  async function launch({ on: want, slots: dress, solo }) {
    if (rec) return null;
    S.ensureCtx?.(); ctx()?.resume?.();
    const ready = await Promise.all(slots.map((x,i) => want[i] && filled(x) ? load(x) : true));
    if (!ready.every(Boolean) || rec) return null;
    const at = runs() || slots.some((s,i) => want[i] && filled(s)) ? nextBar(ctx()) : ctx().currentTime;
    if (dress) {
      soloSlot = slots.find((s) => s.letter === solo && filled(s)) || null;
      slots.forEach((s, i) => {
        const d = filled(s) && dress[i], stays = s.on && want[i] && s.src, moved = d && !same(s.shape, d.shape), was = s.level;
        if (d) Object.assign(s, { level: d.level, fx: {...defaultFx, ...d.fx}, shape: clean(d.shape), tape: d.tape || 0 });
        const when = s.src ? at : 0;
        setLevel(s, when); applyFx(s, when);
        if (!stays) return;
        if (s.level !== was) log("level", s, at, s.level);
        log("fx", s, at);
        if (moved) swap(s, at);
      });
    }
    await Promise.all(slots.map((x,i) => filled(x) && !!want[i] !== x.on ? toggle(i, at) : null));
    if (set.live && set.ref == null && slots.some((s) => s.on)) resume(at);
    return at;
  }
  async function boardAction(cmd) {
    const s = tgt();
    if (rec || slots.some(x => x.buf && !x.clip)) return S.toast?.("Wait for recorded takes to save.");
    try {
      if (cmd === "rename") {
        const name = prompt("Slot name", s.label || "");
        if (name !== null) s.label = name.trim().slice(0,48);
      } else if (cmd === "copy") {
        const target = slots.find(x => !filled(x));
        if (!s.clip || !target) return S.toast?.("Select a saved loop and leave one slot empty.");
        assignClip(target, {...s, group:"", voice:0});
        target.buf = s.buf;
        last = slots.indexOf(target);
      } else if (cmd === "saveBoard" || cmd === "loadBoard") {
        const boards = new Map(JSON.parse(localStorage.getItem(boardKey) || "[]"));
        const name = (cmd === "loadBoard" ? $("board-name").value : prompt("Save the loops and scenes as", $("board-name").value || "Session"))?.trim();
        if (!name) return;
        if (cmd === "saveBoard") {
          if (boards.has(name) && !(await S.ask("Replace the saved board “" + name + "”?", root()))) return;
          boards.set(name, {bar:barLen(), scenes:S.loopScenes.all(), slots:slots.map(x => ({
            clip:x.clip, bars:x.bars, label:x.label, level:x.level, fx:x.fx, shape:x.shape, tape:x.tape, group:x.group, voice:x.voice, notes:x.notes, originalNotes:x.originalNotes, history:x.history, peaks:peaksOf(x)
          }))});
          localStorage.setItem(boardKey, JSON.stringify([...boards]));
          S.toast?.("Board saved in this browser."); boardNames(name);
        } else {
          const data = boards.get(name);
          if (!data) return S.toast?.("Board not found.");
          if (Math.abs(data.bar - barLen()) > .001) return S.toast?.("Match the saved bar length: " + data.bar.toFixed(3) + " seconds.");
          if ((set.live || slots.some(filled)) && !(await S.ask("Load “" + name + "” and discard the current performance log?", root()))) return;
          newSet();
          S.loopScenes.load(data.scenes);
          data.slots.forEach((d,i) => d.clip ? assignClip(slots[i],d) : null);
        }
      }
      paint();
    } catch (error) { S.toast?.(String(error), "error"); }
  }
  function boardNames(pick) {
    const el = $("board-name");
    if (!el) return;
    let names = [];
    try { names = JSON.parse(localStorage.getItem(boardKey) || "[]").map(([n]) => n); } catch {}
    const sig = JSON.stringify(names);
    if (el.dataset.sig !== sig) { el.replaceChildren(...names.map((n) => new Option(n))); el.dataset.sig = sig; }
    if (pick) el.value = pick;
    el.disabled = !names.length;
  }
  function peaksOf(s) {
    if (s.peaks || !s.buf) return s.peaks;
    const ch = s.buf.getChannelData(0), n = 144, step = Math.max(1, Math.floor(ch.length / n)), out = [];
    for (let k = 0; k < n; k++) {
      let mx = 0; const end = Math.min(ch.length, (k + 1) * step);
      for (let j = k * step; j < end; j += Math.max(1, Math.floor(step / 16))) { const a = Math.abs(ch[j]); if (a > mx) mx = a; }
      out.push(mx);
    }
    const top = Math.max(0.05, ...out);
    return (s.peaks = out.map((v) => Math.min(1, v / top)));
  }
  // a canvas's size as the observer saw it: reading it in each frame's paint forced a layout, twelve times
  const sizes = new WeakMap(), seen = new ResizeObserver((es) => { for (const e of es) sizes.set(e.target, [e.contentRect.width, e.contentRect.height]); paint(); });
  // the take so far, squeezed to the wave's bars
  function takePeaks(r) {
    const n = 144, pk = r.pk, top = Math.max(0.05, ...pk);
    return pk.length <= n ? pk.map((v) => v / top) : Array.from({ length: n }, (_, k) => Math.max(...pk.slice(Math.floor(k * pk.length / n), Math.floor((k + 1) * pk.length / n))) / top);
  }
  // the area played, on a wave: its ends where they are (style.css), whole or a part
  function drawArea(well, s) {
    const { a, b } = s.shape, sig = `${a}:${b}`;
    if (!well || well.dataset.area === sig) return;
    well.dataset.area = sig;
    well.toggleAttribute("data-part", a > 0 || b < 1);
    well.style.setProperty("--a", a); well.style.setProperty("--b", b);
    for (const end of well.querySelectorAll('[role="slider"]')) {
      end.setAttribute("aria-valuenow", Math.round(s.shape[end.dataset.edge] * 100));
      end.setAttribute("aria-valuetext", `bar ${(s.shape[end.dataset.edge] * s.bars + 1).toFixed(2)}`);
    }
  }
  // (`prog`: the playhead, in % of the whole loop)
  function drawWave(pad, cv, s, state, prog, r) {
    const size = sizes.get(cv);
    if (!size) { sizes.set(cv, [0, 0]); seen.observe(cv); return; }
    if (!size[0]) return;
    const pk = r ? takePeaks(r) : peaksOf(s), live = state === "playing" || state === "winding" || state === "rec", q = live ? Math.round(prog * 2) : -1;
    const rectW = Math.round(size[0] * Math.min(2, window.devicePixelRatio || 1));
    const rectH = Math.round(size[1] * Math.min(2, window.devicePixelRatio || 1));
    const sig = pk ? `${s.id}:${s.voice}:${s.bars}:${s.shape.a}:${s.shape.b}:${s.shape.dir}:${state}:${r ? r.pk.length : q}:${rectW}x${rectH}` : `empty:${rectW}x${rectH}`;
    if (cv.dataset.sig === sig) return;
    cv.dataset.sig = sig;
    if (rectW > 0 && rectH > 0 && (cv.width !== rectW || cv.height !== rectH)) { cv.width = rectW; cv.height = rectH; }
    const g = cv.getContext("2d"), w = cv.width, h = cv.height;
    g.clearRect(0, 0, w, h);
    // faint beat-grid divider ticks across the waveform well
    const st = getComputedStyle(pad), dim = st.getPropertyValue("--text-dim").trim() || "#888";
    const lineC = st.getPropertyValue("--line").trim() || "#333";
    const hot = (state === "rec" ? st.getPropertyValue("--danger") : st.getPropertyValue("--voice") || st.getPropertyValue("--signal")).trim() || "#4cd4b0";
    const ticks = r ? 1 : Math.max(1, s.bars || 4);
    g.fillStyle = lineC;
    g.globalAlpha = 0.45;
    for (let t = 1; t < ticks; t += ticks > 16 ? 4 : 1) g.fillRect(Math.round((t / ticks) * w), 0, 1, h);
    // center zero line
    g.globalAlpha = 0.25;
    g.fillRect(0, Math.floor(h / 2), w, 1);
    if (!pk) { g.globalAlpha = 1; return; }
    const bw = w / pk.length, gap = Math.max(1, bw * 0.28), capW = Math.max(1.5, bw - gap), headX = (prog / 100) * w;
    for (let k = 0; k < pk.length; k++) {
      const v = pk[k], bh = Math.max(2, v * (h - 6)), x = k * bw + gap * 0.5, y = (h - bh) / 2;
      const place = (k + 0.5) / pk.length, inside = r || (place >= s.shape.a && place <= s.shape.b);
      const lit = r || live && inside && (s.shape.dir === "rev" ? place * 100 >= prog : place * 100 <= prog);
      g.fillStyle = lit ? hot : dim;
      g.globalAlpha = lit ? 0.96 : inside ? 0.36 : 0.12;
      g.beginPath();
      g.roundRect ? g.roundRect(x, y, capW, bh, capW * 0.5) : g.rect(x, y, capW, bh);
      g.fill();
    }
    if (live && !r && prog > 0 && prog < 100) {
      g.fillStyle = hot;
      g.globalAlpha = 0.95;
      g.fillRect(Math.max(0, Math.min(w - 2, Math.round(headX))), 0, 2, h);
    }
    g.globalAlpha = 1;
  }
  // the bars a loop takes to come round, as it is played
  const turnBars = (s) => s.bars * (s.shape.b - s.shape.a) / s.shape.speed * (s.shape.dir === "pong" ? 2 : 1);
  function paint() {
    const el = root();
    if (!el) return;
    const c = ctx(), now = c?.currentTime ?? 0, t = tgt(), fx = t.fx || defaultFx, on = filled(t);
    const text = (e, v) => { if (e && e.textContent !== v) e.textContent = v; };
    const attr = (e, k, v) => { if (e && e.getAttribute(k) !== String(v)) e.setAttribute(k, v); };
    const value = (e, v) => { if (e && document.activeElement !== e && e.value !== String(v)) e.value = v; };
    const does = (cmd) => el.querySelector(`[data-looper="${cmd}"]`);
    // the choices: how long, a count-in, what it hears
    value($("looper-len"), lenBars());
    attr($("looper-count"), "aria-pressed", countIn());
    for (const b of el.querySelectorAll('[data-looper="source"]')) attr(b, "aria-pressed", (b.dataset.src === "keys") === keysOnly());
    // the panels under the loops: one open at a time
    for (const p of el.querySelectorAll("[data-looper-panel]")) { const shut = p.dataset.looperPanel !== open; if (p.hidden !== shut) p.hidden = shut; }
    for (const b of el.querySelectorAll('[data-looper="panel"]')) attr(b, "aria-expanded", b.dataset.panel === open);
    for (const b of el.querySelectorAll('[data-looper="tab"]')) attr(b, "aria-pressed", b.dataset.tab === tab);
    for (const p of el.querySelectorAll("[data-looper-tab]")) { const shut = p.dataset.looperTab !== tab; if (p.hidden !== shut) p.hidden = shut; }
    text($("looper-subject"), on ? `Loop ${t.letter}${t.label ? " · " + t.label : ""}` : "No loop yet");
    for (const input of el.querySelectorAll("[data-board-fx]")) {
      const v = fx[input.dataset.boardFx];
      if (+input.value !== v) { input.value = v; input.style.setProperty("--fill", `${((v - input.min) / (input.max - input.min)) * 100}%`); }
    }
    attr(does("muteFx"), "aria-pressed", !!fx.muted); attr(does("soloFx"), "aria-pressed", soloSlot === t);
    for (const b of el.querySelectorAll('[data-looper="way"], [data-looper="speed"]')) { attr(b, "aria-pressed", b.dataset.way ? b.dataset.way === t.shape.dir : +b.dataset.speed === t.shape.speed); b.disabled = !on; }
    value($("looper-tape"), t.tape); if ($("looper-tape")) $("looper-tape").disabled = !on;
    if (does("asRecorded")) does("asRecorded").disabled = !on || isPlain(t.shape);
    const audition = playingNotes.has(t), notes = does("liveNotes");
    text(notes, audition ? "Stop live notes" : "Live notes"); attr(notes, "aria-pressed", audition);
    if (does("undoDub")) does("undoDub").disabled = !t.history?.length;
    if (does("unclear")) does("unclear").hidden = !cleared;
    S.loopScenes.paint(now);
    boardNames();
    const clk = activeClk(), beatSec = (clk?.bar || barLen()) / (clk?.bb || bb()), { idx: beatIdx, left: beatsLeftBar } = paintBeats(clk, now);
    for (const pad of el.querySelectorAll(".looper-pad")) {
      const i = LET.indexOf(pad.dataset.slot), s = slots[i], mine = rec?.i === i;
      const state = mine ? (now >= rec.at + rec.lag ? "rec" : "armed") : filled(s)
        ? (s.on ? (now < s.at ? "queued-play" : "playing") : s.stopAt && now < s.stopAt ? (s.wind && now >= s.wind.at ? "winding" : "queued-stop") : "stopped") : "empty";
      attr(pad, "data-state", state); attr(pad, "aria-selected", i === sel); attr(pad, "tabindex", i === sel ? 0 : -1);
      pad.toggleAttribute("data-subject", open === "change" && s === t && on);
      pad.toggleAttribute("data-muted", !!s.fx?.muted || !!(soloSlot && soloSlot !== s && filled(s)));
      const name = playingNotes.has(s) ? "live notes" : s.label || (filled(s) ? (s.clip ? (s.notes?.length ? plural(s.notes.length, "note") : "audio") : "saving…") : "");
      text(pad.querySelector(".looper-name"), name);
      let said = "empty", left = "", prog = 0, place = null;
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
          said = `${tag} ${cb}.${cbt}`; left = `${clockOf(elap)} · ${clockOf(rec.most * rec.bar - elap)} left`; prog = (elap / (rec.most * rec.bar)) * 100;
        }
      } else if (state === "queued-play" || state === "queued-stop") {
        const dt = Math.max(0, (state === "queued-play" ? s.at : s.wind?.at || s.stopAt) - now), bl = Math.max(1, Math.ceil(dt / beatSec - 1e-4));
        said = `${s.bars} bar${s.bars === 1 ? "" : "s"}`; left = `${state === "queued-play" ? "▶" : "■"} in ${bl}b`;
        prog = Math.max(0, Math.min(100, (1 - dt / (clk?.bar || barLen())) * 100));
      } else if (state === "playing") {
        const plays = turnBars(s), dur = plays * (clk?.bar || barLen()), gone = s.spin && now < s.spin.at + s.spin.T ? tapeAt(now - s.at, s.spin.T, true) : now - s.at, elap = (gone % dur + dur) % dur, frac = elap / dur;
        said = plays < 1 ? `${+plays.toFixed(2)} bar` : `${Math.floor(frac * plays) + 1}/${+plays.toFixed(2)}`; left = clockOf(dur - elap); prog = frac * 100; place = head(s.shape, frac) * 100;
      } else if (state === "winding") {
        const { at, T, offset } = s.wind, dur = turnBars(s) * (clk?.bar || barLen()), gone = offset + tapeAt(now - at, T, false);
        said = "slowing"; left = fmtSec(at + T - now); prog = (1 - (now - at) / T) * 100; place = head(s.shape, (gone % dur) / dur) * 100;
      } else if (state === "stopped") {
        const plays = turnBars(s);
        said = plural(+plays.toFixed(2), "bar"); left = clockOf(plays * (clk?.bar || barLen()));
      }
      text(pad.querySelector(".looper-bars"), said); text(pad.querySelector(".looper-left"), left);
      const bar = pad.querySelector(".looper-prog i"), w = `scaleX(${(prog / 100).toFixed(4)})`;
      if (bar && bar.style.transform !== w) bar.style.transform = w;
      if (state !== "empty") { drawWave(pad, pad.querySelector(".looper-wave"), s, state, place ?? prog, mine && !rec.dub ? rec : null); drawArea(pad.querySelector(".looper-well"), s); }
      s.view = [state, place ?? prog, mine];
      attr(pad, "data-voice", S.loopSplit.members(s).length > 1 ? s.voice : 0);
      text(pad.querySelector(".looper-way"), (s.shape.dir === "rev" ? "←" : s.shape.dir === "pong" ? "↔" : "") + (s.shape.speed === 1 ? "" : s.shape.speed === 2 ? "2×" : "½×") + (s.tape ? " ◉" : ""));
      const k = pad.querySelector("input");
      if (document.activeElement !== k && +k.value !== s.level) { k.value = s.level; k.style.setProperty("--fill", `${(s.level / 1.5) * 100}%`); }
      const [play, dub, mute, x] = pad.querySelectorAll("button");
      play.disabled = !filled(s) || mine; text(play, s.on ? "■" : "▶");
      dub.disabled = !filled(s) || !!rec; mute.disabled = !filled(s); attr(mute, "aria-pressed", !!s.fx?.muted); x.disabled = !filled(s) && !mine;
    }
    if (open === "change" && tab === "play") S.loopSplit.paint(on ? t : null);
    // the one big key: what it does next, and what is happening
    const key = $("looper-rec"), into = slots.findIndex((x) => !filled(x)), go = rec ? (now >= rec.at + rec.lag ? "rec" : "armed") : "";
    attr(key, "data-state", go);
    text(key?.querySelector(".looper-rec-word"), !go ? "● Record" : rec.stopping ? "Finishing the bar" : go === "rec" ? "■ Stop" : "Get ready");
    text(key?.querySelector(".looper-rec-now"), !go ? (into < 0 ? "all slots full" : `into ${slots[filled(slots[sel]) ? into : sel].letter}`)
      : go === "armed" ? `in ${Math.max(1, Math.ceil((rec.at + rec.lag - now) / beatSec - 1e-4))}`
      : `${clockOf(now - rec.at - rec.lag)} · bar ${Math.floor((now - rec.at - rec.lag) / rec.bar) + 1}`);
    if (does("playAll")) does("playAll").disabled = !!rec || !slots.some((s) => filled(s) && !s.on);
    if (does("stopAll")) does("stopAll").disabled = !slots.some((s) => s.on);
    el.toggleAttribute("data-empty", !rec && !slots.some(filled));
    if (does("keep")) does("keep").disabled = !set.live || !slots.some((s) => s.clip);
    for (const cmd of ["sample", "rename", "copy", "half", "twice", "effect", "liveNotes", "vary", "undoVary", "freezeNotes", "noteSong"]) if (does(cmd)) does(cmd).disabled = !t.clip;
    const at = setAt(now), out = $("looper-clock");
    const say = set.live
      ? (clk && beatIdx >= 0 ? `bar ${Math.floor(at) + 1} · ${beatIdx + 1}/${clk.bb} · ${beatsLeftBar}b left · ${clockOf(at * set.bar)}` : `bar ${Math.floor(at) + 1} · ${clockOf(at * set.bar)}`)
      : (clk && beatIdx >= 0 ? `${meterLabel()} · ${beatIdx + 1}/${clk.bb} · ${beatsLeftBar}b left` : `${meterLabel()} · ready`);
    if (out && out.textContent !== say) out.textContent = say;
    const lr = !rec ? "" : now >= rec.at + rec.lag ? "rec" : "armed";
    if (lr) document.documentElement.dataset.looperRec = lr;
    else delete document.documentElement.dataset.looperRec;
    if ((runs() || rec) && !raf) raf = requestAnimationFrame(() => { raf = 0; paint(); });
  }

  // ---- the gestures -------------------------------------------------------------
  function act(i) {
    if (rec) return rec.stopping ? undefined : stopRec(); // Space stops a take whichever slot is selected
    return filled(slots[i]) ? void toggle(i) : void record(i);
  }
  // the Record key: a take into the selected slot, or the first empty one — never over a loop
  function press() {
    if (rec) return stopRec();
    const i = filled(slots[sel]) ? slots.findIndex((x) => !filled(x)) : sel;
    if (i < 0) return S.toast?.("All twelve slots hold a loop: clear one first (its take stays in the Loops list).");
    sel = i; void record(i);
  }
  document.addEventListener("click", (e) => {
    const t = e.target instanceof Element ? e.target : null, el = root();
    if (t?.closest("#global-stop")) halt();
    if (!t || !el?.contains(t)) return;
    const what = t.closest("[data-looper]")?.dataset.looper, pad = t.closest(".looper-pad");
    // a loop's own keys act on it; Space's selection moves only by a press on the row itself
    const i = pad ? LET.indexOf(pad.dataset.slot) : last;
    if (pad && filled(slots[i])) last = i;
    if (pad && !t.closest("button, input")) sel = i;
    const it = tgt();
    t.closest("button")?.blur(); // Space must not click it again (Keep set twice, a second New set)
    if (what === "source") { localStorage.setItem(SRC, t.closest("button").dataset.src); if (ringCtx) void listen(); }
    else if (what === "count") localStorage.setItem(CNT, countIn() ? "0" : "1");
    else if (what === "rec") press();
    else if (what === "keepPlayed") void keepPlayed();
    else if (what === "playAll" || what === "stopAll") void launch({ on: slots.map(() => what === "playAll") });
    else if (what === "panel") { const p = t.closest("button").dataset.panel; open = open === p ? "" : p; if (open === "change" && filled(slots[sel])) last = sel; }
    else if (what === "tab") tab = t.closest("button").dataset.tab;
    else if (what === "half" || what === "twice") void reshape(what);
    else if (what === "undoDub") void undoChange();
    else if (what === "unclear") bringBack();
    else if (what === "keep") void keepSet();
    else if (what === "sample" && it.clip && globalThis.htmx) globalThis.htmx.ajax("POST", "/fragment/sampler/clip", { values: { name: it.clip }, target: "body", swap: "innerMorph" });
    else if (what === "new") void (async () => {
      if (slots.some(filled) && !(await S.ask("Clear the twelve slots and start a new set? Every loop stays in the Loops list.", t.closest("button")))) return;
      newSet();
    })();
    else if (["browse","original","revoice","effect"].includes(what)) void browse(what);
    else if (what === "way" || what === "speed") { const b = t.closest("button"); reshapeLive(it, what === "way" ? { dir: b.dataset.way } : { speed: +b.dataset.speed }); }
    else if (what === "tapeAll") { for (const s of slots) if (filled(s)) s.tape = it.tape; S.toast?.(it.tape ? "Every loop starts and stops like tape now." : "Every loop starts and stops at once now."); }
    else if (what === "asRecorded") reshapeLive(it, PLAIN);
    else if (what === "resetFx") resetSlotFx(it);
    else if (what === "soloFx") {
      soloSlot = soloSlot === it ? null : it;
      voiced(slots);
    }
    else if (what === "muteFx" || what === "mute") {
      const s = what === "mute" ? slots[i] : it;
      s.fx = {...defaultFx, ...s.fx, muted:!s.fx?.muted};
      voiced([s]);
    }
    else if (what === "vary" || what === "undoVary") varyNotes(it,what === "undoVary");
    else if (what === "freezeNotes") void freezeNotes(playingNotes.get(it));
    else if (what === "midi") S.exportLoopMidi(slots, root().dataset.meter, bb());
    else if (what === "stopNotes") silenceNotes();
    else if (what === "noteSong") {
      const s = it;
      if (!s.notes?.length || !s.clip) S.toast?.("Select a saved keys recording.");
      else globalThis.htmx.ajax("POST", "/loop/song", {values:{take:s.clip, as:"pattern"}, swap:"none"});
    }
    else if (what === "liveNotes") void listenNotes();
    else if (what === "wide") S.workspace?.rows(el).find(([l]) => /focus/i.test(l))?.[1]();
    else if (["rename","copy","saveBoard","loadBoard"].includes(what)) void boardAction(what);
    else if (what === "play") void toggle(i);
    else if (what === "dub") void record(i, true);
    else if (what === "clear") clear(slots[i]);
    paint();
  });
  document.addEventListener("change", (e) => {
    if (e.target.id === "looper-tape") { tgt().tape = +e.target.value; paint(); }
    if (e.target.id === "looper-len") { localStorage.setItem(LEN, e.target.value); paint(); }
    if (e.target.matches?.("#looper :is(select, input[type=checkbox])")) e.target.blur(); // Space is the looper's again
  });
  document.addEventListener("input", (e) => {
    const k = e.target, pad = k.closest?.("#looper .looper-pad");
    if (!pad || k.type !== "range") return;
    const s = slots[LET.indexOf(pad.dataset.slot)], v = Math.min(1.5, Math.max(0, +k.value || 0)), c = ctx();
    s.level = v; k.style.setProperty("--fill", `${(v / 1.5) * 100}%`);
    setLevel(s);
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
    if (e.code === "KeyK" && e.altKey && !e.ctrlKey && !e.metaKey && !e.repeat && root()) { e.preventDefault(); return void keepPlayed(); }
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
    sel = (sel + ({ ArrowLeft: -1, ArrowRight: 1, ArrowUp: -1, ArrowDown: 1 })[e.key] + 12) % 12;
    paint(); root()?.querySelector(`[data-slot="${LET[sel]}"]`)?.focus();
  });
  document.addEventListener("htmx:after:settle", paint);
  setInterval(poll, 100);
  // a loop made elsewhere (livecut.js's → Looper): the next empty slot, playing from the next bar line
  async function put(clip, bars) {
    const i = slots.findIndex((x) => !filled(x));
    if (!clip || i < 0) return S.toast?.("Every looper slot is full: the loop is in the Loops list.");
    S.ensureCtx?.(); ctx().resume?.();
    assignClip(slots[i], { clip, bars, level: 1 }); last = i; advance(i);
    if (await load(slots[i])) await toggle(i);
    S.toast?.(`In looper slot ${slots[i].letter}, playing.`);
  }
  // (slotAt: the loop of a row, else the Change panel's; for loopshape.js and loopscenes.js)
  const slotAt = (letter) => { const s = letter ? slots[LET.indexOf(letter)] : tgt(); return s && filled(s) ? s : null; };
  S.looper = { put, slots: () => slots, set: () => set, space, idle, paint, slotAt, shape: reshapeLive, mix, launch,
    pick: (s) => { sel = last = slots.indexOf(s); paint(); }, own: { assignClip, clear, drawWave, drawArea, advance, busy: () => !!rec } }; // letters.js, transport.js; tests and the console
  S.looperClock = () => own; // click.js: the metronome ticks the looper's own clock while it runs
})();
