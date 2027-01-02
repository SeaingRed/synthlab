// synthlab/studio/static/fx3-worklet.js
// The keys' second round of FX units, each effects.py's own algorithm
// sample by sample: the reverse delay (two heads half a segment apart,
// each reading the segment before its own backwards under a sin^2 window,
// the reversed signal fed back into the line) and the freeze (a follower
// on the power; a note fallen `drop` dB under its peak leaves its last
// `size` s held as a loop, effects.freeze_loop's crossfade baked in) and
// the shimmer hall (four all-passes a channel, eight lines, a Householder
// matrix, a one-pole in each loop; its mono wet through a two-head shifter
// fed back into its input; its wet ducked under the dry).
// Loaded into the AudioWorklet scope beside fx-worklet.js (livefx.js adds
// it; fx-worklet.js and fx2-worklet.js are full): its SynthlabFx calls
// `synthlabFx3.init` / `.run` / `.quiet` for a unit of one of `kinds`.
// Units arrive resolved by fxlive.live_chain (the engine's constants with
// them); every head runs on the processor's own sample count, as the
// engine's on a buffer's. tests/studio/test_live_fx.py runs this under
// node against effects.py.
// Under a tempo that moves (fx-worklet.js) the reverse turns on its beats.
// Budget: <= 172 code lines (150 -> 172: that).

(() => {
  const kinds = new Set(["reverse", "freeze", "hall", "rezsynth", "harm_bands"]);
  const bp = (fc, q, sr) => {
    const w0 = 2 * Math.PI * Math.min(sr * 0.45, Math.max(20, fc)) / sr, al = Math.sin(w0) / (2 * q), a0 = 1 + al;
    return [al / a0, -al / a0, -2 * Math.cos(w0) / a0, (1 - al) / a0];
  };
  const fbOf = (u) => Math.min(Math.max(u.feedback, 0), u.fb_max);
  // the decay of a line fed back at fb to 1e-6 of its peak, in passes
  const passes = (fb) => (fb > 0 ? Math.ceil(Math.log(1e-6 / 4) / Math.log(Math.min(fb, 0.999))) : 0);

  function init(u, old, sr) {
    const o = old.u?.kind === u.kind ? old : {}, s = {};
    if (u.kind === "reverse") { // effects.reverse_segment: even, rounded half up; the line kept through a drag
      const d = Math.max(2, 2 * Math.round(u.time * sr / 2));
      Object.assign(s, o.d === d ? { d, y: o.y } : { d, y: [new Float64Array(2 * d), new Float64Array(2 * d)] });
      s.w = Float64Array.from({ length: d }, (_, p) => Math.sin(Math.PI * p / d) ** 2);
      s.tail = d * (passes(fbOf(u)) + 3);
    } else if (u.kind === "freeze") { // the follower, the note's state, the ring of the last S samples, the hold
      const S = Math.max(2, 2 * Math.round(u.size * sr / 2)), c = Math.exp(-1 / (u.follow * sr));
      Object.assign(s, o.S === S ? { S, h: o.h, j: o.j } : { S, h: [new Float64Array(S), new Float64Array(S)], j: 0 });
      Object.assign(s, { y: o.y || 0, on: o.on || false, pk: o.pk || 0, armed: o.armed || false, B: o.B || null, f: o.f ?? 0, o: o.o ?? -1 });
      Object.assign(s, { c, b0: 1 - c, thr: 10 ** (u.threshold / 10), ratio: 10 ** (-u.drop / 10), X: S >> 2, fade: Math.max(1, Math.round(u.fade * sr)),
        end: Math.ceil(u.decay * sr * u.end_db / 60), dec: 10 ** (-3 / (u.decay * sr)) });
      s.tail = s.end + S + s.fade;
    } else if (u.kind === "hall") { // everything that rings kept through a drag while the lines' lengths stand
      const rnd = (t) => Math.max(1, Math.floor(t * sr + 0.5)), lens = u.lines.map((t) => rnd(t * u.size)), key = lens.join();
      const gains = lens.map((d) => 10 ** (-3 * d / (u.decay * sr))), gbar = gains.reduce((a, g) => a + g, 0) / 8;
      const W = Math.max(2, Math.floor(u.window * sr + 0.5)), M = 2 ** Math.ceil(Math.log2(W + 4));
      Object.assign(s, o.key === key ? { key, ap: o.ap, ln: o.ln, yr: o.yr } : { key, yr: new Float64Array(M),
        ap: [0, 1].map(() => u.diffuse.map(([t, g]) => { const d = rnd(t); return { d, g, x: new Float64Array(d), y: new Float64Array(d), j: 0 }; })),
        ln: lens.map((d) => ({ d, b: new Float64Array(d), p: 0, z: 0 })) });
      s.ap.forEach((ch) => ch.forEach((a, k) => { a.g = u.diffuse[k][1]; }));
      const c = Math.exp(-2 * Math.PI * u.top * 2 ** (-u.damp_oct * u.damping) / sr);
      Object.assign(s, { gains, c, b0: 1 - c, W, M: M - 1, ratio: 2 ** (u.interval / 12), q: u.gain * 2 ** (u.damp_comp * u.damping) * Math.sqrt(1 - gbar * gbar) / gbar });
      Object.assign(s, { e: o.e || 0, near: o.near || 0, er: Math.exp(-1 / (u.duck_release * sr)), ea: Math.exp(-1 / (u.duck_attack * sr)) });
      s.tail = Math.ceil(u.decay * sr * 100 / 60 * (1 + 4 * u.shimmer)) + Math.max(...lens) + 4096;
    } else if (u.kind === "rezsynth" || u.kind === "harm_bands") {
      const bank = u.kind === "rezsynth";
      const f0 = bank ? 440 * 2 ** ((u.note - 69) / 12) : Math.min(2000, Math.max(20, u.fundamental));
      const q = bank ? 2 + 38 * Math.min(1, Math.max(0, u.res)) : 1.5 + 18 * Math.min(1, Math.max(0, u.q));
      const freqs = bank ? u.ratios.map((r) => f0 * r) : [1, 2, 3, 4, 5, 6].map((k) => f0 * k);
      const m = bank ? Math.min(1, Math.max(0, u.morph)) : 0, tl = bank ? 0 : Math.min(1, Math.max(-1, u.tilt)), oe = bank ? 0 : Math.min(1, Math.max(-1, u.odd_even));
      const ws = freqs.map((_, k) => bank ? 0.45 * ((1 - m) * (1 - 0.12 * k) + m * (0.4 + 0.15 * k))
        : 0.35 * Math.max(0.1, 1 + tl * ((k - 2.5) / 2.5)) * Math.max(0.1, 1 + oe * ((k + 1) % 2 === 0 ? 1 : -1)));
      const st = freqs.map((_, k) => o.bands?.[k]?.s || [0, 0, 0, 0]); // the filters ring on through a drag
      s.bands = freqs.map((fc, k) => ({ c: bp(fc, q, sr), w: ws[k], s: st[k] }));
      s.tail = Math.ceil(q * sr * 0.05);
    }
    return s;
  }

  // effects._reverse_in_tempo: a segment is `beats` long wherever it starts.
  // `from` / `was`: where this half segment and the one before it began
  function turned(s, L, R, N, n0, fx) {
    const u = s.u, fb = fbOf(u), mix = u.mix;
    let t = s.turned;
    if (!t) { const m = 2 ** Math.ceil(Math.log2(2.2 * u.beats * fx.tempo.slowest * sampleRate + 256)); t = s.turned = { m: m - 1, y: [new Float64Array(m), new Float64Array(m)], half: null, from: -1, was: -1 }; }
    for (let i = 0; i < N; i++) {
      const n = n0 + i, c = fx.turns(u, i, 0), half = Math.floor(2 * c + 1e-9), [yl, yr] = t.y;
      if (half !== t.half) { t.was = t.from; t.from = n; t.half = half; }
      const w = Math.sin(Math.PI * c) ** 2, even = half % 2 === 0;
      let a = 0, b = 0;
      if (t.was >= 0) for (const [start, g] of [[t.from, even ? w : 1 - w], [t.was, even ? 1 - w : w]]) { // the head that turned here, and the one half way through
        const j = 2 * start - n - 1;
        if (j >= 0 && n - j <= t.m) { a += g * yl[j & t.m]; b += g * yr[j & t.m]; }
      }
      yl[n & t.m] = L[i] + fb * a; yr[n & t.m] = R[i] + fb * b;
      L[i] = L[i] * (1 - mix) + a * mix; R[i] = R[i] * (1 - mix) + b * mix;
    }
  }

  // One unit over the block, in place (n0: the processor's first sample's index)
  function run(s, L, R, N, n0, fx) {
    const u = s.u;
    if (u.kind === "reverse" && fx?.tempo && u.beats) turned(s, L, R, N, n0, fx);
    else if (u.kind === "reverse") { // effects._reverse: a head at p of its segment reads 2p + 1 behind now
      const d = s.d, h = d >> 1, m = 2 * d, w = s.w, fb = fbOf(u), mix = u.mix, [yl, yr] = s.y;
      for (let i = 0; i < N; i++) {
        const n = n0 + i, pa = n % d, pb = (((n - h) % d) + d) % d, sa = n - 2 * pa - 1, sb = n - 2 * pb - 1;
        const ga = n - pa >= d && sa >= 0 ? w[pa] : 0, gb = n >= h && sb >= 0 ? w[pb] : 0;
        const ia = ((sa % m) + m) % m, ib = ((sb % m) + m) % m, j = n % m;
        const a = ga * yl[ia] + gb * yl[ib], b = ga * yr[ia] + gb * yr[ib];
        yl[j] = L[i] + fb * a; yr[j] = R[i] + fb * b;
        L[i] = L[i] * (1 - mix) + a * mix; R[i] = R[i] * (1 - mix) + b * mix;
      }
    } else if (u.kind === "freeze") { // effects._freeze, its decisions sample by sample
      const S = s.S, X = s.X, P = S - X, mix = u.mix;
      for (let i = 0; i < N; i++) {
        const n = n0 + i, m = (L[i] + R[i]) * 0.5;
        s.y = s.b0 * (m * m) + s.c * s.y;
        const on = s.y >= s.thr;
        if (on && !s.on) { s.pk = s.y; s.armed = true; if (s.B && s.o < 0) s.o = n; } // a note: the hold fades under it
        else if (on) s.pk = Math.max(s.pk, s.y);
        s.on = on;
        if (s.armed && s.y < s.pk * s.ratio) { // caught: the last S samples (before this one) as the loop
          s.B = s.h.map((r) => { const cap = Float64Array.from({ length: S }, (_, k) => r[(s.j + k) % S]), B = cap.slice(0, P);
            for (let k = 0; k < X; k++) { const ph = (k + 0.5) / X * (Math.PI / 2); B[k] = cap[k] * Math.sin(ph) + cap[P + k] * Math.cos(ph); }
            return B; });
          Object.assign(s, { f: n, o: -1, armed: false });
        }
        let a = 0, b = 0;
        if (s.B) {
          const t = n - s.f;
          if (t >= s.end || (s.o >= 0 && n - s.o >= s.fade)) s.B = null;
          else {
            let g = s.dec ** t * Math.min(1, t / s.fade);
            if (s.o >= 0) g *= Math.max(0, 1 - (n - s.o) / s.fade);
            a = s.B[0][t % P] * g; b = s.B[1][t % P] * g;
          }
        }
        s.h[0][s.j] = L[i]; s.h[1][s.j] = R[i]; s.j = (s.j + 1) % S;
        L[i] = L[i] * (1 - mix) + (L[i] + a) * mix; R[i] = R[i] * (1 - mix) + (R[i] + b) * mix;
      }
    } else if (u.kind === "hall") { // effects._hall, a sample at a time
      const o = new Float64Array(8), h = 1 / Math.sqrt(2), W = s.W, M = s.M, mix = u.mix, ln = s.ln;
      for (let i = 0; i < N; i++) {
        const n = n0 + i, ch = [L[i], R[i]].map((x, c) => s.ap[c].reduce((v, a) => { // y = -g x + x[n - D] + g y[n - D]
          const out = -a.g * v + (a.x[a.j] + a.g * a.y[a.j]); a.x[a.j] = v; a.y[a.j] = out; a.j = (a.j + 1) % a.d; return out; }, x));
        for (let k = 0; k < 8; k++) o[k] = ln[k].b[ln[k].p];
        const sum = ((o[0] + o[1]) + (o[2] + o[3])) + ((o[4] + o[5]) + (o[6] + o[7]));
        s.yr[n & M] = sum / 8;
        let sh = 0;
        for (const k of [0, 0.5]) { // effects.hall_shift
          const v = n * (s.ratio - 1) / W + k, ph = v - Math.floor(v), pos = n - ((1 - ph) * W + 1), i0 = Math.floor(pos), fr = pos - i0;
          const a = i0 >= 0 ? s.yr[i0 & M] : 0, b = i0 + 1 >= 0 ? s.yr[(i0 + 1) & M] : 0;
          sh += Math.sin(Math.PI * ph) ** 2 * (a * (1 - fr) + b * fr);
        }
        const back = u.shimmer * (4 * s.q) * sh * h;
        for (let k = 0; k < 8; k++) {
          const l = ln[k], v = (ch[k % 2] * h + back) + (o[k] - 0.25 * sum);
          l.z = s.b0 * v + s.c * l.z; l.b[l.p] = s.gains[k] * l.z; l.p = (l.p + 1) % l.d;
        }
        let g = s.q;
        if (u.duck > 0) { // effects.hall_duck
          s.e = Math.max(Math.abs(L[i]), Math.abs(R[i]), s.e * s.er);
          s.near = (1 - s.ea) * Math.min(1, s.e / u.duck_ref) + s.ea * s.near; g *= 1 - u.duck * s.near;
        }
        const wl = ((o[0] + o[2]) + (o[4] + o[6])) * g, wr = ((o[1] + o[3]) + (o[5] + o[7])) * g;
        L[i] = L[i] * (1 - mix) + wl * mix; R[i] = R[i] * (1 - mix) + wr * mix;
      }
    } else if (u.kind === "rezsynth" || u.kind === "harm_bands") {
      const mix = Math.min(1, Math.max(0, u.mix)), bands = s.bands;
      for (let i = 0; i < N; i++) {
        const xl = L[i], xr = R[i];
        let wl = 0, wr = 0;
        for (let k = 0; k < bands.length; k++) {
          const { c: [b0, b2, a1, a2], w, s: st } = bands[k];
          const yl = b0 * xl + st[0]; st[0] = -a1 * yl + st[1]; st[1] = b2 * xl - a2 * yl; wl += w * yl;
          const yr = b0 * xr + st[2]; st[2] = -a1 * yr + st[3]; st[3] = b2 * xr - a2 * yr; wr += w * yr;
        }
        L[i] = xl * (1 - mix) + wl * mix; R[i] = xr * (1 - mix) + wr * mix;
      }
    }
  }

  // Culled (silent in, every tail rung out): the line at rest
  function quiet(s) {
    if (s.u.kind === "reverse") s.y.forEach((v) => v.fill(0));
    if (s.u.kind === "hall") { s.e = s.near = 0; s.yr.fill(0); s.ap.forEach((c) => c.forEach((a) => { a.x.fill(0); a.y.fill(0); })); s.ln.forEach((l) => { l.b.fill(0); l.z = 0; }); }
    if (s.u.kind === "freeze") { s.h.forEach((v) => v.fill(0)); Object.assign(s, { y: 0, on: false, pk: 0, armed: false, B: null, o: -1 }); }
    if (s.bands) s.bands.forEach((b) => b.s.fill(0));
  }

  globalThis.synthlabFx3 = { kinds, init, run, quiet };
})();
