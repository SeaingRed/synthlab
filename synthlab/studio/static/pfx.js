// synthlab/studio/static/pfx.js
// The Perform FX strip on the Synths page (fragments/pfx.html; docs
// synths.md, "Perform FX"): six hold pads on the whole output. It sits
// between the volume and the limiter (audio.js insertFx), after the looper's
// loops come in, so everything heard bends. A recording hears it too: the
// looper and every take record through a second set of the same effects
// (recTap), moved with the first, so a loop holds the sweep it was played
// with and never the loops that played beside it.
// - LP / HP: a resonant filter swept over a bar (the latest of LP, HP, stutter
//   and tape holds: each replaces the dry signal, so a new one lets the
//   last go). Echo: a dotted-1/8 send, and the tail rings on after release.
//   Wash: a send into a 3.5 s room, which rings on too. Stutter: from the next 1/16 of the
//   clock, the 1/16 heard there, round and round (a delay fed once, then fed back).
//   Tape: the speed falls to zero over a beat (a delay whose time
//   grows as t^2 / 2T), then silence.
// - Hold a pad to play it. Shift+press latches it (the next press lets it go), and so does a
//   click from the keyboard or the palette (data-cmd). A page without the
//   strip lets everything go.
// - The clock: the looper's own while it runs, else the page loop's while ▶
//   plays, else none (the page's tempo, from now).
// - Native nodes only, built on the first press. The room joins only while
//   the wash sounds. pfxPlan is the pure half (tests run it under node).
// - In the Song page's Sound tab (this page in its frame) a pad bends the
//   song as well: the frame passes each hold on to the page round it
//   (`guest`: what the frame holds there), whose own set plays it.
// Budget: <= 182 code lines (166 -> 182: the page round a frame; 150 -> 166: a set of the effects for each thing recorded).

(() => {
  const S = (window.synthlab ??= {});
  const EPS = 1e-9;
  // the next `step` beats of the clock at least `lead` s ahead; free: now + lead
  function grid(now, c, step, lead) {
    const t = now + lead;
    if (!c) return t;
    const s = c.beat * step;
    return c.t0 + Math.max(0, Math.ceil((t - c.t0) / s - EPS)) * s;
  }
  const echoTime = (beat) => beat * 0.75;
  const tapeTime = (beat) => Math.min(1.5, Math.max(0.4, beat));
  // the delay a tape stop of T s reads behind now: speed 1 - d'(t) = 1 - t / T
  function tapeCurve(T, n) {
    const d = new Float32Array(n);
    for (let i = 0; i < n; i++) { const t = (T * i) / (n - 1); d[i] = (t * t) / (2 * T); }
    return d;
  }
  const sweep = (kind) => (kind === "lp" ? [18000, 220] : [30, 3500]);
  S.pfxPlan = { grid, echoTime, tapeTime, tapeCurve, sweep };
  if (typeof document === "undefined") return;

  const X = 0.008, REPLACE = new Set(["lp", "hp", "stutter", "tape"]);
  const on = new Map(); // fx -> {latched}
  const guest = new Set(); // those of them the framed page holds
  let n = null, washOff = 0; // n: the output's own set, once a pad was pressed
  const taps = new Map(); // what is recorded -> its set
  const sets = () => [...(n ? [n] : []), ...taps.values()];
  const root = () => document.getElementById("pfx");
  const now = () => S.getCtx().currentTime;
  function clock() {
    const lc = S.looperClock?.();
    if (lc) return { t0: lc.t0, beat: 60 / lc.bpm };
    const song = S.songBeat?.(); // the song, here or round this frame
    if (song) return song;
    const b = S.tempo?.(), t0 = S.loopStart?.();
    return S.isPlaying?.() && t0 != null && b > 0 ? { t0, beat: 60 / b } : null;
  }
  const beat = (c) => (c ? c.beat : 60 / (S.tempo?.() || 120));
  // a gain or a time to `v`, from what it holds at `at`, over `dur`
  function to(p, v, at, dur = X) {
    if (p.cancelAndHoldAtTime) p.cancelAndHoldAtTime(at); else { p.cancelScheduledValues(at); p.setValueAtTime(p.value, at); }
    p.linearRampToValueAtTime(v, at + dur);
  }
  function room(c) {
    const sr = c.sampleRate, len = Math.round(3.5 * sr), buf = c.createBuffer(2, len, sr);
    for (let ch = 0; ch < 2; ch++) {
      const d = buf.getChannelData(ch);
      let h = 0x2545f491 + ch;
      for (let i = 0; i < len; i++) {
        h = Math.imul(h ^ (h >>> 15), 0x2c1b3c6d) >>> 0; // a hash, never a random stream
        d[i] = ((h / 4294967296) * 2 - 1) * Math.exp((-6.9 * i) / len) * 0.08;
      }
    }
    return buf;
  }
  function build() {
    const c = S.getCtx(), g = (v) => new GainNode(c, { gain: v }), del = (m) => new DelayNode(c, { maxDelayTime: m });
    const inN = g(1), out = g(1), dry = g(1);
    inN.connect(dry).connect(out);
    const filt = {};
    for (const k of ["lp", "hp"]) {
      const f = new BiquadFilterNode(c, { type: k === "lp" ? "lowpass" : "highpass", frequency: sweep(k)[0], Q: 6 }), w = g(0);
      inN.connect(f).connect(w).connect(out);
      filt[k] = { f, w };
    }
    const echoSend = g(0), echoD = del(2), tone = new BiquadFilterNode(c, { type: "lowpass", frequency: 3000 });
    inN.connect(echoSend).connect(echoD).connect(tone);
    tone.connect(g(0.55)).connect(echoD);
    tone.connect(g(0.8)).connect(out);
    const washSend = g(0), conv = new ConvolverNode(c, { buffer: room(c) });
    conv.connect(g(0.9)).connect(out);
    inN.connect(washSend);
    const stIn = g(0), stD = del(2), stFb = g(0), stOut = g(0);
    inN.connect(stIn).connect(stD);
    stD.connect(stFb).connect(stD);
    stD.connect(stOut).connect(out);
    const tapeD = del(1), tapeG = g(0);
    inN.connect(tapeD).connect(tapeG).connect(out);
    return { inN, out, dry, filt, echoSend, echoD, washSend, conv, washOn: false, stIn, stD, stFb, stOut, tapeD, tapeG };
  }
  // `src` as a recorder hears it: through the effects held now and until the next
  S.recTap = (src) => {
    let s = taps.get(src);
    if (!s) {
      taps.set(src, (s = build()));
      src.connect(s.inN);
      for (const fx of on.keys()) play(fx, s, now(), clock());
    }
    return s.out;
  };
  function start(fx) {
    S.ensureCtx?.();
    if (!n) { n = build(); S.insertFx(n.inN, n.out); }
    const t = now(), c = clock();
    if (REPLACE.has(fx)) for (const k of [...on.keys()]) if (k !== fx && REPLACE.has(k)) stop(k);
    on.set(fx, on.get(fx) || { latched: false });
    S.outer?.()?.pfx?.hold(fx, true);
    if (fx === "wash") clearTimeout(washOff);
    for (const s of sets()) play(fx, s, t, c);
    paint();
  }
  function play(fx, n, t, c) {
    const b = beat(c);
    if (fx === "lp" || fx === "hp") {
      const { f, w } = n.filt[fx], [a, z] = sweep(fx);
      f.frequency.cancelScheduledValues(t); f.frequency.setValueAtTime(a, t);
      f.frequency.exponentialRampToValueAtTime(z, t + 4 * b);
      to(w.gain, 1, t); to(n.dry.gain, 0, t);
    } else if (fx === "echo") {
      n.echoD.delayTime.setValueAtTime(echoTime(b), t); to(n.echoSend.gain, 1, t);
    } else if (fx === "wash") {
      if (!n.washOn) { n.washSend.connect(n.conv); n.washOn = true; }
      to(n.washSend.gain, 1, t, 0.03);
    } else if (fx === "stutter") {
      const at = grid(t, c, 0.25, 0.01), slice = b / 4;
      n.stD.delayTime.setValueAtTime(slice, t);
      n.stIn.gain.cancelScheduledValues(t); n.stIn.gain.setValueAtTime(1, at); n.stIn.gain.setValueAtTime(0, at + slice);
      n.stFb.gain.cancelScheduledValues(t); n.stFb.gain.setValueAtTime(1, at + slice);
      to(n.stOut.gain, 1, at + slice, 0.002); to(n.dry.gain, 0, at + slice, 0.002);
    } else if (fx === "tape") {
      const T = tapeTime(b);
      n.tapeD.delayTime.cancelScheduledValues(t);
      n.tapeD.delayTime.setValueCurveAtTime(tapeCurve(T, 64), t + 0.002, T);
      to(n.tapeG.gain, 1, t, 0.002); to(n.dry.gain, 0, t, 0.002);
      n.tapeG.gain.setValueAtTime(1, t + T); n.tapeG.gain.linearRampToValueAtTime(0, t + T + 0.01);
    }
  }
  function stop(fx) {
    if (on.has(fx)) S.outer?.()?.pfx?.hold(fx, false);
    guest.delete(fx);
    if (!on.delete(fx) || !n) return paint();
    const t = now();
    for (const s of sets()) end(fx, s, t);
    if (fx === "wash") washOff = setTimeout(() => { if (!on.has("wash")) for (const s of sets()) if (s.washOn) { s.washSend.disconnect(s.conv); s.washOn = false; } }, 4000);
    paint();
  }
  function end(fx, n, t) {
    const back = () => to(n.dry.gain, 1, t, 0.02);
    if (fx === "lp" || fx === "hp") { to(n.filt[fx].w.gain, 0, t, 0.02); back(); }
    else if (fx === "echo") to(n.echoSend.gain, 0, t, 0.02);
    else if (fx === "wash") to(n.washSend.gain, 0, t, 0.05);
    else if (fx === "stutter") {
      for (const p of [n.stIn.gain, n.stFb.gain, n.stOut.gain]) to(p, 0, t);
      back();
    } else if (fx === "tape") {
      to(n.tapeG.gain, 0, t, 0.02); back();
      n.tapeD.delayTime.cancelScheduledValues(t); n.tapeD.delayTime.setValueAtTime(0, t + 0.03);
    }
  }
  const stopAll = () => { for (const k of [...on.keys()]) stop(k); };
  function paint() {
    for (const b of root()?.querySelectorAll("[data-pfx]") || []) {
      const s = on.get(b.dataset.pfx);
      b.toggleAttribute("data-on", !!s);
      b.setAttribute("aria-pressed", s?.latched ? "true" : "false");
    }
  }
  const latch = (fx) => { if (on.get(fx)?.latched) stop(fx); else { start(fx); on.get(fx).latched = true; paint(); } };

  document.addEventListener("pointerdown", (e) => {
    const b = e.target.closest?.("#pfx [data-pfx]");
    if (!b || e.button > 0) return;
    e.preventDefault(); // no focus, no text selection: a pad is held
    const fx = b.dataset.pfx;
    if (e.shiftKey || on.get(fx)?.latched) return latch(fx);
    start(fx);
    try { b.setPointerCapture(e.pointerId); } catch {} // a pen lifted already
    const up = () => { b.removeEventListener("pointerup", up); b.removeEventListener("pointercancel", up); if (!on.get(fx)?.latched) stop(fx); };
    b.addEventListener("pointerup", up); b.addEventListener("pointercancel", up);
  });
  // the keyboard's Enter and the palette click with no pointer (detail 0): a latch
  document.addEventListener("click", (e) => {
    const b = e.target.closest?.("#pfx [data-pfx]");
    if (b && e.detail === 0) latch(b.dataset.pfx);
  });
  document.addEventListener("htmx:after:swap", () => { if (root()) return paint(); for (const k of [...on.keys()]) if (!guest.has(k)) stop(k); });
  addEventListener("pagehide", stopAll); // (a frame closed with a pad held: the page round it lets go too)
  const hold = (fx, down) => { if (down) { guest.add(fx); start(fx); } else if (guest.has(fx)) stop(fx); };
  S.pfx = { stopAll, hold, held: () => [...on.keys()] };
})();
