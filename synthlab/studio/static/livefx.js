// synthlab/studio/static/livefx.js
// The live key engine's graph: one voice-worklet node per
// lane a key sounds on (the edited slot, the main lane, the followers —
// the ▶ set, /patch.json's `heard` + `layers`), each through its own FX chain at its
// own gain, the sum through the master chain, into keys.js's key bus. A
// key sounds like the loop: every layer, every chain, as render.py mixes
// the stems (studio/fxlive.py classifies each unit; a chain holding an
// offline one makes /patch.json's worklet_ok false and keys play the dry
// WAV, as before).
// Chains: runs of JS units -> one fx-worklet.js node (the EQ's bands are
// eq-worklet.js's, a module in the same scope); reverb -> a
// ConvolverNode on effects.reverb_ir (GET /fx/ir.wav, at this context's
// rate) with dry/wet gains, plate -> one on effects.plate_ir and spring -> one
// on effects.spring_ir; lowpass/highpass -> a BiquadFilterNode (RBJ;
// Web Audio takes those Q in dB). A slider drag that keeps a chain's shape
// updates it in place; a new shape rebuilds it.
// piano.js talks to this through the voice facade `start()` returns: its
// noteOn/noteOff/bend/allOff reach every lane (noteOn/bend at the lane's
// follow octave), "mod" the edited slot.
// Pre-rendered lanes (live CPU): a lane /patch.json marks `mode: "buffer"`
// (every one but the edited slot, unless its chain is clocked or the dev
// flag asked for all-live) plays keys.js's server renders of its notes,
// FX baked in, into the master chain here — its voice node only stands in
// while no render of the key is at hand (`live_ok`) — so one lane runs in
// the worklet, not three.
// The CPU meter: every worklet node posts its own processing time
// ("load"); the sum, as a share of the render quanta's realtime budget,
// and the live voices show in #cpu-meter (Monitor, Perform's strip), with
// the voice engine the nodes run: "wasm" or "js".
// The WebAssembly engine: static/voice-dsp.wasm (synthlab/studio/wasm/) is
// compiled here, once — an AudioWorklet scope can't fetch — and the Module
// handed to every voice node in its processorOptions (a Module posted over
// the port never arrives in Chrome), which instantiates it. No WebAssembly, no
// SIMD (compile fails), CSP without 'wasm-unsafe-eval', or `?nowasm` on the
// page (the A/B flag): nothing is posted and the nodes run the JS voice.
// 130 -> 150: the pre-rendered lanes' routing and the CPU meter.
// 150 -> 160: the WebAssembly module's loading and the meter's engine.
// 160 -> 170: offline units pass through and a lane's chain failure stays its own
// (a "compress" taken for a biquad threw in setStack and silenced the keys).
// 170 -> 190: the live sampler's buffers (a lane's sampler_live URL, fetched
// and posted to its node; `ready` holds the keys on WAVs until they land).
// The node's sampler oscillator is sampler-worklet.js, a module added to
// the worklet scope beside voice-worklet.js (as eq-worklet.js is to the FX),
// and grain-worklet.js with it: the sampler's formant mode.
// 190 -> 192: the live vocal chain's units (vox-worklet.js, a
// third module in the FX scope) and `chain` handed out: vocal.js builds the
// mic's chain with it, the keys' own stages.
// 192 -> 193: the units of fx2-worklet.js (a
// fourth module in the FX scope) and the spring's ConvolverNode.
// The dynamics units (OTT, limiter, transient shaper) join
// the `JS` set, fx2-worklet.js's too — no new line. So does the multiband drive.
// 193 -> 194: a lane's own wavetable rides the
// sampler's fetch (`sampler(l, url, "wtable")`) and holds `ready` the same way.
// 194 -> 205: a unit's band (band-worklet.js, a fifth module in the FX scope:
// a banded native unit between its split and its join, both disposed with it).
// The convolution (a clip's IR, effects.convolve_ir: GET /fx/ir.wav?kind=clip)
// is the same node; no IR here comes as mix 0 and no URL: the dry pass.
// 206 -> 207: the pedal resonance synced on every stack (pedalres.js).
// 223 -> 233: both hands live: a master chain a hand, a lane's node kept by its hand.
// 212 -> 223: a note's lanes (`route`: the hand it is, hands.js, and its
// typing row), and the other hand's lanes past this one's master chain.
// 235 -> 242: a voice node, a chain's end and its clock handed out: the song's
// live mixer (songlive.js) plays its tracks through the keys' own parts.
// Beside a song that plays (its page, or the Sound tab's frame within it) the
// clock is the pass sounding now: its start, its tempo or ramp, its kicks.
// Budget: <= 318 code lines. (300 -> 318: a held note and its envelopes over a ramp; 242 -> 300: the song's clock; 233 + the tuning under a layer's octave; 205 + the load handed to the flight recorder; + a piano's int16 set;
// 210: that set handed over whole, never kept twice; 212: every worklet module by its revved URL, `S.worklet`)

(() => {
  "use strict";
  const S = (window.synthlab ??= {});
  const JS = new Set(["drive", "clip", "fold", "bitcrush", "ringmod", "comb", "width", "delay", "chorus",
    "flanger", "phaser", "gate", "pump", "sidechain", "eq", "doubler", "rotary", "tape_echo", "telephone", "pitch",
    "autotune", "harmony", "vox_comp", "deess", "vgate", // these five and pitch: vox-worklet.js, in the same scope
    "autofilter", "tremolo", "tape", "pingpong", "formant_shift", "freqshift", "exciter", "vocoder_fx", "ott", "limiter", "transient", "mbdrive", "resonator", "amp", // fx2-worklet.js
    "utility", "reverse", "freeze", "hall", "rezsynth", "harm_bands"]); // band-worklet.js; fx3-worklet.js
  let ctx = null, tables = null, stack = [], wasm = null, edited = 0;
  const layers = []; // {node, gain, chain, h, k}, one a lane of `stack`: hand h's k-th
  const sums = []; // a hand's {inp, chain}: its live lanes' sum -> its master chain -> the key bus
  const irs = new Map(); // IR url -> Promise<AudioBuffer>
  const smps = new Map(); // sampler buffers url -> Promise<{meta, data}>
  const bufd = new Map(); // note id -> {lanes, vel, hold} of its pre-rendered lanes
  const loads = new Map(); // worklet node -> {share, voices, at}
  let shown = 0, smooth = 0;

  // A worklet node's "load" report -> the meter: the nodes share one audio
  // thread, so their shares add; smoothed, redrawn at most 4x a second.
  function meter(node, d) {
    const now = performance.now(), el = () => document.getElementById("cpu-meter");
    loads.set(node, { share: d.ms / (d.quanta * 128 / ctx.sampleRate * 1000), voices: d.voices || 0, at: now,
      engine: d.engine });
    if (now - shown < 250) return;
    let share = 0, voices = 0;
    const engines = new Set();
    for (const [n, l] of loads) {
      if (now - l.at > 1000) loads.delete(n); else { share += l.share; voices += l.voices; if (l.engine) engines.add(l.engine); }
    }
    smooth += (share - smooth) * 0.5; shown = now;
    // the flight recorder's tick reads it (flightrec.js)
    S.liveLoad = { cpu: Math.round(smooth * 100), voices, engines: [...engines].sort().join("+"), at: now };
    const m = el();
    if (!m) return;
    m.hidden = false;
    m.textContent = `CPU ${Math.round(smooth * 100)}% · ${voices} voice${voices === 1 ? "" : "s"}` +
      (engines.size ? ` · ${[...engines].sort().join("+")}` : "");
    m.classList.toggle("hot", smooth > 0.8);
  }
  // ...and a zone map's pick ("zone": the zones a key sounded) -> the page, as
  // a `synthlab:zone` event (zonemap.js lights them)
  const watch = (node) => { node.port.onmessage = (e) => (e.data?.type === "load" ? meter(node, e.data) : e.data?.type === "zone" && dispatchEvent(new CustomEvent("synthlab:zone", { detail: e.data }))); return node; };

  // The engine's fixed tables (/wavetables.bin; /patch.json names the
  // content-hashed URL). The header is split here: an AudioWorklet scope
  // has no TextDecoder. Each voice node gets its own copy.
  async function loadTables(url) {
    const buf = await (await fetch(url || "/wavetables.bin")).arrayBuffer();
    const n = new DataView(buf).getUint32(0, true);
    const meta = JSON.parse(new TextDecoder().decode(new Uint8Array(buf, 4, n)));
    tables = { type: "tables", meta, data: new Float32Array(buf, 4 + n) };
  }

  // The voice DSP module, compiled on this thread (null: the JS voice)
  async function loadWasm() {
    if (!globalThis.WebAssembly || /[?&]nowasm\b/.test(globalThis.location?.search ?? "")) return;
    try { wasm = await WebAssembly.compile(await (await fetch("/static/voice-dsp.wasm")).arrayBuffer()); } catch { wasm = null; }
  }

  // A live sampler's buffers (GET /sampler/live/<id>.bin, sampler.live_payload;
  // header split as the tables' is), fetched once per URL (a failure is
  // retried next time), a copy posted to the lane's node once they land.
  // Until every lane's are in, `ready` is false: piano.js keeps WAV keys.
  // A lane's own wavetable (GET /wavetable/live/<id>.bin,
  // wavetables.live_payload) the same way, as a "wtable" message.
  function sampler(l, url, type = "sampler", k = "smp") {
    l[k] = url || null;
    if (!url || l[k + "At"] === url) return;
    if (!smps.has(url)) {
      smps.set(url, fetch(url).then((r) => (r.ok ? r.arrayBuffer() : Promise.reject(r.status))).then((b) => {
        const n = new DataView(b).getUint32(0, true), meta = JSON.parse(new TextDecoder().decode(new Uint8Array(b, 4, n)));
        return { meta, data: meta.fmt === "i16" ? new Int16Array(b, 4 + n) : new Float32Array(b, 4 + n) }; // a piano's set: int16
      }).catch((e) => { smps.delete(url); throw e; }));
    }
    smps.get(url).then((d) => {
      if (l[k] !== url) return; // the lane moved on to another sound
      // handed over, not cloned; a piano's int16 set (~420 MB) is handed over whole and
      // forgotten here (one copy, the audio thread's: another lane fetches it again)
      const big = d.meta.fmt === "i16";
      if (big && !d.data.buffer.byteLength) return sampler(l, url, type, k); // another lane took it: fetch again
      const data = big ? (smps.delete(url), d.data) : d.data.slice();
      l.node.port.postMessage({ type, url, meta: d.meta, data }, [data.buffer]);
      l[k + "At"] = url;
    }).catch(() => {});
  }
  const ready = () => layers.every((l) => ["smp", "wtb", "pex"].every((k) => !l[k] || l[k + "At"] === l[k]));

  function ir(url) {
    const full = `${url}&sr=${ctx.sampleRate}`;
    if (!irs.has(full)) irs.set(full, S.fetchBuffer(full).catch((e) => { irs.delete(full); throw e; })); // retried next time
    return irs.get(full);
  }

  // A chain's shape: which kinds, in order, grouped the way the graph is
  const shape = (units) => units.map((u) => (JS.has(u.kind) ? "js" : u.kind + (u.band ? `/${u.band}` : ""))).join(">");
  function runs(units) { // consecutive JS units share one worklet node
    const out = [];
    for (const u of units) {
      const last = out[out.length - 1];
      if (JS.has(u.kind) && last?.js) last.units.push(u);
      else out.push(JS.has(u.kind) ? { js: true, units: [u] } : { js: false, units: [u] });
    }
    return out;
  }
  const qdb = (q) => 20 * Math.log10(Math.max(q, 1e-4)); // RBJ Q -> Web Audio's dB

  // One stage of a chain: {inp, out, set(units)}; a banded native unit
  // between a split and a join (band-worklet.js: its band in, the rest round it)
  function stage(run) {
    const s = plain(run), u = run.units[0], node = (join) => new AudioWorkletNode(ctx, "synthlab-band", {
      numberOfInputs: join ? 2 : 1, numberOfOutputs: join ? 1 : 2, outputChannelCount: join ? [2] : [2, 2], processorOptions: { unit: u, join } });
    if (run.js || !u.band) return s;
    const sp = node(false), jn = node(true);
    sp.connect(s.inp, 0); s.out.connect(jn, 0, 0); sp.connect(jn, 1, 1);
    return { inp: sp, out: jn, set: s.set, bands: [sp, jn] };
  }
  function plain(run) {
    const u = run.units[0];
    if (run.js) {
      const node = watch(new AudioWorkletNode(ctx, "synthlab-fx", { outputChannelCount: [2], processorOptions: { units: run.units } }));
      node.port.postMessage({ type: "clock", ...time });
      return { inp: node, out: node, fx: node, set: (r) => node.port.postMessage({ type: "units", units: r.units }) };
    }
    if (u.kind === "reverb" || u.kind === "plate" || u.kind === "spring" || u.kind === "convolve") { // effects._reverb / _plate / _spring / _convolve: st * (1 - mix) + conv(st, its ir) * mix
      const inp = ctx.createGain(), out = ctx.createGain(), dry = ctx.createGain(), wet = ctx.createGain();
      const conv = new ConvolverNode(ctx, { disableNormalization: true });
      inp.connect(dry).connect(out); inp.connect(conv).connect(wet).connect(out);
      let url = null;
      const set = (r) => {
        const v = r.units[0];
        dry.gain.setTargetAtTime(1 - v.mix, ctx.currentTime, 0.02);
        wet.gain.setTargetAtTime(v.mix, ctx.currentTime, 0.02);
        if (v.ir && v.ir !== url) { url = v.ir; ir(url).then((b) => { if (url === v.ir) conv.buffer = b; }).catch(() => { if (url === v.ir) url = null; }); } // failed: asked again on the next set
      };
      set(run);
      return { inp, out, set };
    }
    if (u.kind !== "lowpass" && u.kind !== "highpass") { // an offline unit (compress, shimmer...):
      const g = ctx.createGain(); // never a biquad of kind "compress" — that threw and silenced the keys
      return { inp: g, out: g, set: () => {} };
    }
    const f = new BiquadFilterNode(ctx, { type: u.kind, frequency: u.cutoff, Q: qdb(u.q) });
    const set = (r) => {
      f.frequency.setTargetAtTime(r.units[0].cutoff, ctx.currentTime, 0.02);
      f.Q.setTargetAtTime(qdb(r.units[0].q), ctx.currentTime, 0.02);
    };
    return { inp: f, out: f, set };
  }

  // A replaced worklet node: its processor is told to stop (process() returns
  // false), or it ran on with its port open for as long as the page lived
  const drop = (n) => { if (n) { n.port.postMessage({ type: "dispose" }); try { n.disconnect(); } catch {} } };
  const dropStage = (s) => [s.fx, ...(s.bands || [])].forEach(drop);

  // A chain from `inp` to `out`, rebuilt only when its shape changes
  function chain(old, units, inp, out) {
    if (old && old.shape === shape(units)) {
      runs(units).forEach((r, i) => old.stages[i].set(r));
      return old;
    }
    if (old) { try { inp.disconnect(); } catch {} old.stages.forEach((s) => { try { s.out.disconnect(); } catch {} dropStage(s); }); }
    const stages = runs(units).map(stage);
    let cur = inp;
    for (const s of stages) { cur.connect(s.inp); cur = s.out; }
    cur.connect(out);
    return { shape: shape(units), stages };
  }

  // What the keys keep time with: the pass of the song that sounds now — on
  // its own page, or round the frame this page is in — else the loop.
  // `tempo`: fx-worklet.js's, null beside the loop (the units hold its own)
  let time = { t0: 0, tempo: null }, heard = "", turn = 0, bpm = 120, paced = false;
  const kicks = new Map(); // "section:pass" -> its kicks (null: asked for)
  S.outer = () => { try { return window.top !== window ? window.top.synthlab ?? null : null; } catch { return null; } };
  const tempoOf = (plan, s) => { const b = s.bpm || plan.bpm; return { bpm: b, to: s.ramp || b, over: s.cycle_bars * (s.bar_beats || 4) }; };
  function songNow() {
    for (const T of [S, S.outer()]) {
      const c = T?.songClock?.();
      if (!c?.playing || !c.plan) continue;
      const t = T.getCtx().currentTime, e = c.at(t, 0.05), s = e && c.plan.sections.find((x) => x.section_id === e.sid);
      if (!s) continue;
      const tempo = tempoOf(c.plan, s);
      return { at: `${e.sid}:${e.pass}`, x: Math.max(0, t - e.at + e.offset), t0: e.at - e.offset + (S.getCtx()?.currentTime ?? 0) - t, left: e.at + e.dur - e.offset - t, tempo, key: [e.sid, e.pass, e.at, tempo.bpm, tempo.to].join() };
    }
    return null;
  }
  const ducks = () => stack.some((lp) => [lp.fx, lp.master, lp.hand_master].some((c) => c?.some((u) => u.kind === "sidechain")));
  function kicksOf({ at }) {
    if (!kicks.has(at) && ducks()) {
      const [sid, p] = at.split(":");
      kicks.set(at, null);
      fetch(`/song/live/${encodeURIComponent(sid)}/kicks.json?p=${p}`).then((r) => (r.status === 200 ? r.json() : { hits: [] }))
        .then((d) => { kicks.set(at, d.hits); clock(); }, () => kicks.delete(at));
    }
    return kicks.get(at) || [];
  }
  // Post it to every clocked unit, and again as the song's next pass starts
  function clock() {
    const n = songNow();
    clearTimeout(turn);
    heard = n?.key ?? "";
    time = n ? { t0: n.t0, tempo: { ...n.tempo, kicks: kicksOf(n) } } : { t0: S.loopStart?.() ?? 0, tempo: null };
    if (n) turn = setTimeout(clock, Math.max(20, n.left * 1000));
    for (const c of [...sums.map((m) => m?.chain), ...layers.map((l) => l.chain)]) clocked(c, time.t0, time.tempo);
    for (const l of layers) l.node.port.postMessage({ type: "clock", ...time, at: bpm });
  }
  document.addEventListener("loop-clock", clock);
  document.addEventListener("song-changed", () => kicks.clear());
  // A pass's tempo as functions of the seconds and the beats into it (past its
  // end: the tempo it ended on)
  function ramp({ bpm: b, to, over }) {
    const k = (to - b) / over, flat = Math.abs(k) < 1e-12, sec = (q) => (flat ? q * 60 / b : 60 / k * Math.log((b + k * q) / b)), end = sec(over);
    return { bpm: (x) => (x > end ? to : b * Math.exp(x * k / 60)), sec: (q) => (q > over ? end + (q - over) * 60 / to : sec(q)),
      beat: (x) => (x > end ? over + (x - end) * to / 60 : flat ? x * b / 60 : (b * (Math.exp(x * k / 60) - 1)) / k) };
  }
  // the song's tempo now, and whether it is moving (keytempo.js); the beat last passed: {t0, beat} (pfx.js's clock)
  S.songTempo = () => { const n = songNow(); return n ? { bpm: ramp(n.tempo).bpm(n.x), moving: n.tempo.to !== n.tempo.bpm } : null; };
  S.songBeat = () => {
    const n = songNow();
    if (!n) return null;
    const r = ramp(n.tempo);
    return { t0: n.t0 + r.sec(Math.floor(r.beat(n.x) + 1e-9)), beat: 60 / r.bpm(n.x) };
  };
  // A lane's synced envelope times from `at` on, as the song's beats fall (the
  // patch holds them at `bpm`, the keys' own): a struck note's attack and the
  // decay after it, a let-go one's release. Its synced LFOs the voice paces
  // itself, for as long as it is held (voice-worklet.js keepTime).
  function inTime(p, at, parts) {
    if (!time.tempo && !paced) return null;
    paced = true; // (from now on each note says its own, back at the loop's too)
    const r = time.tempo ? ramp(time.tempo) : null, x = Math.max(0, Math.max(at || 0, ctx.currentTime) - time.t0), own = {};
    for (const e of ["filter", "env3", "env4"]) {
      let q = r?.beat(x), gone = 0;
      for (const part of parts) {
        const f = `${e}_${part}`;
        if (p[`${f}_sync`] && p[`${f}_sync`] !== "off") {
          if (r) { q += p[f] * bpm / 60; own[f] = r.sec(q) - x - gone; } else own[f] = p[f];
        } else if (r) q = r.beat(x + gone + p[f]);
        gone += own[f] ?? p[f];
      }
    }
    return Object.keys(own).length ? own : null;
  }

  // /patch.json -> the graph: a voice node per lane (params, gain, chain)
  // and the master chain. The lanes are the view's ▶ set for keys
  // (state.audible_layers): the edited slot first unless it is muted or
  // soloed out (`heard`), then the main lane and the followers — never a
  // plain slot playing its own notes. "mod" reaches the edited one.
  // Two hands: the patch's `hand` is which hand is edited; a lane's, that it
  // is the other's. Here a lane is `h`, the hand it IS (0 | 1): its node, its
  // chain and its hand's master stay its own when the other is edited, so
  // held notes sound on. An edited hand with no live voice keeps the lanes
  // it had (its held notes end by themselves); the other's play on.
  // a tuning's own octave: 12 keys up its table (Bohlen-Pierce's is no doubling), and the key a pitch is
  let tuned = null; // /patch.json's tuning_hz: Hz per MIDI key, absent in 12-TET
  const midiOf = (hz) => (tuned ? tuned.reduce((b, x, i) => (Math.abs(Math.log(x / hz)) < Math.abs(Math.log(tuned[b] / hz)) ? i : b), 0) : Math.round(69 + 12 * Math.log2(hz / 440)));
  const octaves = (hz, n) => { const k = tuned && n ? midiOf(hz) : 0, to = n && tuned?.[k + 12 * n]; return to ? (hz * to) / tuned[k] : hz * 2 ** n; };
  function setStack(p) {
    if (!ctx || !p) return;
    tuned = p.tuning_hz || null; bpm = p.bpm || 120;
    edited = p.hand ?? 0;
    const ok = p.worklet_ok !== false, all = (p.layers || []).map((lp) => ({ ...lp, h: lp.hand ? 1 - edited : edited }));
    const mine = ok ? [...(p.heard === false ? [] : [{ ...p, layers: undefined, hand: undefined, edited: true, h: edited }]), ...all.filter((lp) => !lp.hand)]
      : stack.filter((lp) => lp.h === edited);
    stack = [...mine, ...all.filter((lp) => lp.hand)];
    const old = layers.splice(0), count = [0, 0];
    stack.forEach((lp) => {
      const k = count[lp.h]++, at = old.findIndex((x) => x.h === lp.h && x.k === k);
      let l = at < 0 ? null : old.splice(at, 1)[0];
      if (!l) {
        const node = voice();
        const gain = ctx.createGain();
        node.connect(gain);
        l = { node, gain, chain: null, h: lp.h, k };
      }
      layers.push(l);
      l.node.port.postMessage({ type: "params", p: lp });
      sampler(l, lp.sampler_live); sampler(l, lp.piano_extras_live, "extras", "pex");
      sampler(l, lp.wt_live, "wtable", "wtb");
      l.gain.gain.setTargetAtTime(lp.gain ?? 1, ctx.currentTime, 0.02);
      // a pre-rendered lane that can't stand in live never sounds through
      // this chain (its renders carry their FX), so don't build one
      const fx = lp.mode === "buffer" && !lp.live_ok ? [] : lp.fx || [];
      // (the other hand's pre-rendered lane brings its master chain in its units)
      const out = lp.hand && lp.mode === "buffer" ? S.keyBus() : sum(lp.h).inp;
      if (l.out !== out) { try { l.gain.disconnect(); } catch {} l.chain?.stages.forEach((s) => { try { s.out.disconnect(); } catch {} dropStage(s); }); l.chain = null; l.out = out; }
      try { l.chain = chain(l.chain, fx, l.gain, out); } catch (e) {
        console.warn("live FX chain failed; lane plays dry", e); // one lane, never the keyboard
        try { l.gain.disconnect(); } catch {}
        l.gain.connect(out); l.chain = null;
      }
    });
    for (const l of old) { drop(l.node); l.chain?.stages.forEach(dropStage); try { l.gain.disconnect(); } catch {} }
    if (ok) masterOf(edited, p.master);
    if (p.hand != null) masterOf(1 - edited, p.hand_master);
    if (songNow()) clock(); // (a sidechain just added asks for the song's kicks)
    S.pedalResSync?.(p); // the pedal's strings: rewired past a rebuilt chain (pedalres.js)
  }

  // A voice node with the engine's tables (a lane's; songlive.js's track)
  function voice() {
    // the Module rides processorOptions: Chrome drops one posted over the port
    // (messageerror); a browser that can't clone it at all gets a JS node
    const make = (o) => new AudioWorkletNode(ctx, "synthlab-voice", { outputChannelCount: [2], processorOptions: o });
    let node;
    try { node = make(wasm ? { wasm } : {}); } catch { node = make({}); }
    watch(node);
    node.port.postMessage({ ...tables, data: tables.data.slice() });
    return node;
  }
  // for songlive.js: a chain taken down, and its clocked units' time
  function unchain(c, inp) { if (!c) return; try { inp.disconnect(); } catch {} c.stages.forEach((s) => { try { s.out.disconnect(); } catch {} dropStage(s); }); }
  const clocked = (c, t0, tempo = null) => { for (const s of c?.stages || []) s.fx?.port.postMessage({ type: "clock", t0, tempo }); };

  const sum = (h) => (sums[h] ??= { inp: ctx.createGain(), chain: null });
  function masterOf(h, units) {
    const m = sum(h);
    try { m.chain = chain(m.chain, units || [], m.inp, S.keyBus()); } catch (e) {
      console.warn("live master chain failed; keys play dry", e);
      try { m.inp.disconnect(); } catch {}
      m.inp.connect(S.keyBus()); m.chain = null;
    }
  }

  // piano.js's voice: note messages reach every lane, each at its follow
  // octave (a key is the main lane's note: a follower at -1 plays it an
  // octave down, as the loop does) with its own patch (a noteOn's `p` is
  // the edited slot's); "mod" reaches the edited slot only. A "buffer"
  // lane plays the key's render instead (keys.js laneOn, at the key's own
  // pitch: the server applies the octave) when one is at hand or its voice
  // can't stand in; a bend re-strikes it at the new pitch.
  // Which lanes a note is for, asked at its start and kept till it ends (its
  // glides name only its id): the other hand's (`other`, hands.js) or this
  // one's, and of those the one its typing row names (rowsounds.js)
  const routes = new Map();
  function route(m) {
    if (m.type === "noteOn") routes.set(m.id, { h: m.other ? 1 - edited : edited, slot: m.other ? null : S.rowLane?.(m.src ?? m.id) ?? null });
    const r = routes.get(m.id);
    if (m.type === "noteOff") routes.delete(m.id);
    return (lp) => lp.h === (r?.h ?? edited) && (!r?.slot || lp.slot === r.slot);
  }
  function post(m) {
    if (m.type === "noteOn" && (songNow()?.key ?? "") !== heard) clock(); // the song started, stopped or moved on
    const midi = m.freq ? midiOf(m.freq) : 0, hold = m.hold !== false;
    const mine = m.freq ? route(m) : (route(m), () => true);
    const b = m.type === "noteOn" ? { vel: m.vel, hold, lanes: stack.filter((lp) => mine(lp) && lp.mode === "buffer" && !lp.edited &&
      (!lp.live_ok || S.hasLane?.(lp.slot, midi, S.holdOf(lp, hold)))) } : bufd.get(m.id);
    if (m.freq && b?.lanes.length) { bufd.set(m.id, b); S.laneOn(m.id, b.lanes, midi, b.vel, b.hold, b.lanes[0].hand ? S.keyBus() : sum(edited).inp, m.at); }
    if (m.type === "noteOff") { bufd.delete(m.id); S.laneOff?.(m.id, m.at); }
    if (m.type === "allOff") { bufd.clear(); S.laneIds?.().forEach((id) => S.laneOff(id)); }
    layers.forEach((l, i) => {
      const lp = stack[i], oct = lp.octave || 0;
      if ((m.type === "mod" && !lp.edited) || !mine(lp) || (m.freq && b?.lanes.includes(lp))) return;
      if (!m.freq) { // noteOff, allOff, mod
        const p = m.type === "noteOff" && inTime(lp, m.at, ["release"]);
        l.node.port.postMessage(p ? { ...m, p } : m);
        return;
      }
      const out = { ...m, freq: octaves(m.freq, oct) };
      if (m.fromFreq) out.fromFreq = octaves(m.fromFreq, oct);
      if (m.type === "noteOn" && !lp.edited) out.p = lp;
      const own = m.type === "noteOn" && inTime(out.p ?? lp, m.at, ["attack", "decay"]);
      if (own) out.p = { ...out.p, ...own };
      l.node.port.postMessage(out);
    });
  }

  // One start, however many keys land while the modules and tables load:
  // each call used to make its own masterIn, and chains already wired to
  // the first one never reached the key bus again. A failed start is not
  // kept, so the next key tries again.
  let starting = null;
  // A worklet module's revved URL (base.html's `worklets` meta): a bare one could run a stale cached copy
  let revs = null; // read at the first start: livefx.js also loads in node (the parity harnesses)
  S.worklet = (n) => `/static/${n}?v=${(revs ??= Object.fromEntries((document.querySelector('meta[name="worklets"]')?.content ?? "").split(" ").filter(Boolean).map((x) => x.split("="))))[n] ?? ""}`;
  const start = (p) => (starting ??= (async () => {
    ctx = S.getCtx();
    await Promise.all([ctx.audioWorklet.addModule(S.worklet("voice-worklet.js")), ctx.audioWorklet.addModule(S.worklet("sampler-worklet.js")), ctx.audioWorklet.addModule(S.worklet("grain-worklet.js")),
      ctx.audioWorklet.addModule(S.worklet("fx-worklet.js")), ctx.audioWorklet.addModule(S.worklet("eq-worklet.js")),
      ctx.audioWorklet.addModule(S.worklet("vox-worklet.js")), ctx.audioWorklet.addModule(S.worklet("fx2-worklet.js")), ctx.audioWorklet.addModule(S.worklet("fx3-worklet.js")),
      ctx.audioWorklet.addModule(S.worklet("band-worklet.js")), loadTables(p?.tables), loadWasm()]);
    sum(0);
    setStack(p);
    return { port: { postMessage: post } };
  })().catch((e) => { starting = null; throw e; }));

  Object.assign(S, { live: { start, setStack, shape, runs, qdb, ready, chain, voice, feed: sampler, unchain, clocked, tempoOf, dropNode: drop, tap: () => sums[edited]?.inp } }); // tap: pedalres.js
})();
