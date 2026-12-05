// synthlab/studio/static/pedalres.js
// Pedal resonance (a sound's `pedal_res`; docs keys-and-midi.md, "Pedal
// resonance"): while the sustain pedal is down — Left Shift (piano.js) or
// CC 64 (midi.js), either holds it — the live voices (livefx.js's masterIn,
// before the master chain) feed a ConvolverNode whose impulse is 88 strings'
// decaying partials, into the key bus beside them: the strings an open
// damper lets ring. The send is pedal_res x SEND, rising in 30 ms on pedal
// down and falling in 250 ms on pedal up. Native nodes, no worklet. The
// engine ignores the field: a loop has no pedal (a take keeps the pedal as
// longer notes). The impulse is a function of the context's rate alone,
// built once, while the page is idle after a resonant sound loads.
// Budget: <= 56 code lines.

(() => {
  const S = (window.synthlab ??= {});
  const SEND = 0.6, SECONDS = 1.6, PARTIALS = 4, UP = 0.03, DOWN = 0.25;
  const held = new Set(); // the sources holding the pedal: "shift", "midi:<port>"
  let g = null, conv = null, tap = null;

  // 88 strings (A0..C8), each partial a sine at a hashed phase per side under
  // its own decay (low strings ring longer, upper partials die sooner), then
  // divided by its energy (effects.reverb_ir's rule): unit energy whatever the rate
  function impulse(ctx) {
    const sr = ctx.sampleRate, n = Math.round(SECONDS * sr), buf = ctx.createBuffer(2, n, sr);
    const L = buf.getChannelData(0), R = buf.getChannelData(1), u = (k) => (Math.imul(k, 0x9e3779b9) >>> 0) / 4294967296;
    for (let key = 21; key <= 108; key++) {
      const f = 440 * Math.pow(2, (key - 69) / 12);
      for (let h = 1; h <= PARTIALS && h * f < 0.45 * sr; h++) {
        const w = 2 * Math.PI * h * f / sr, a = 1 / h, d = Math.exp(-1 / (Math.min(4, 1.2 * Math.sqrt(220 / f)) / Math.sqrt(h) * sr));
        const pl = 2 * Math.PI * u(key * 16 + h), pr = 2 * Math.PI * u(key * 16 + h + 8), cw = Math.cos(w), sw = Math.sin(w);
        let sl = Math.sin(pl), cl = Math.cos(pl), sR = Math.sin(pr), cR = Math.cos(pr), e = a;
        for (let i = 0; i < n; i++) { // a rotation per sample: no sin() in the loop
          L[i] += e * sl; R[i] += e * sR; e *= d;
          const t = sl * cw + cl * sw, tr = sR * cw + cR * sw;
          cl = cl * cw - sl * sw; sl = t; cR = cR * cw - sR * sw; sR = tr;
        }
      }
    }
    let ss = 0;
    for (let i = 0; i < n; i++) ss += (L[i] * L[i] + R[i] * R[i]) / 2;
    const k = 1 / Math.sqrt(ss || 1);
    for (let i = 0; i < n; i++) { L[i] *= k; R[i] *= k; }
    return buf;
  }

  function wire() {
    const ctx = S.getCtx?.(), from = S.live?.tap?.();
    if (!ctx || !from || !S.keyBus) return false;
    if (!conv || conv.context !== ctx) {
      g = ctx.createGain(); g.gain.value = 0;
      conv = ctx.createConvolver(); conv.normalize = false; conv.buffer = impulse(ctx);
      g.connect(conv); conv.connect(S.keyBus());
    }
    // every time: livefx.js's chain() cuts masterIn's every output on a rebuild
    // (connecting a pair again is a no-op)
    if (tap && tap !== from) try { tap.disconnect(g); } catch {}
    from.connect(g); tap = from;
    return true;
  }

  // the send at the sound's amount while any source holds the pedal, else falling
  function level(amt) {
    const t = g.context.currentTime, on = held.size > 0 && amt > 0;
    g.gain.cancelScheduledValues(t);
    g.gain.setTargetAtTime(on ? amt * SEND : 0, t, (on ? UP : DOWN) / 3);
  }

  // a source's pedal down or up: the send follows whether any holds it
  S.pedalRes = (src, down) => {
    if (down) held.add(src); else held.delete(src);
    const amt = Number(S.piano?.patch?.()?.pedal_res) || 0;
    if (held.size ? !amt : !g) return; // nothing to lift, or nothing to let fall
    if (wire()) level(amt);
  };

  // livefx.js's setStack, after its chains (a rebuilt one cut masterIn's
  // outputs): wired again, the send at the new sound's amount under a held
  // pedal, and a resonant sound's impulse built while the page is idle, so
  // the first pedal down never waits on it
  S.pedalResSync = (p) => {
    const amt = Number(p?.pedal_res) || 0;
    if (g && wire()) level(amt);
    else if (amt > 0 && !conv) (window.requestIdleCallback ?? setTimeout)(() => conv || wire());
  };
})();
