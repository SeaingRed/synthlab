// synthlab/studio/static/fx3-worklet.js
// The keys' second round of FX units, each effects.py's own algorithm
// sample by sample: the reverse delay (two heads half a segment apart,
// each reading the segment before its own backwards under a sin^2 window,
// the reversed signal fed back into the line) and the freeze (a follower
// on the power; a note fallen `drop` dB under its peak leaves its last
// `size` s held as a loop, effects.freeze_loop's crossfade baked in).
// Loaded into the AudioWorklet scope beside fx-worklet.js (livefx.js adds
// it; fx-worklet.js and fx2-worklet.js are full): its SynthlabFx calls
// `synthlabFx3.init` / `.run` / `.quiet` for a unit of one of `kinds`.
// Units arrive resolved by fxlive.live_chain (the engine's constants with
// them); every head runs on the processor's own sample count, as the
// engine's on a buffer's. tests/studio/test_live_fx.py runs this under
// node against effects.py.
// Budget: <= 140 code lines.

(() => {
  const kinds = new Set(["reverse", "freeze"]);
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
    }
    return s;
  }

  // One unit over the block, in place (n0: the processor's first sample's index)
  function run(s, L, R, N, n0) {
    const u = s.u;
    if (u.kind === "reverse") { // effects._reverse: a head at p of its segment reads 2p + 1 behind now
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
    }
  }

  // Culled (silent in, every tail rung out): the line at rest
  function quiet(s) {
    if (s.u.kind === "reverse") s.y.forEach((v) => v.fill(0));
    if (s.u.kind === "freeze") { s.h.forEach((v) => v.fill(0)); Object.assign(s, { y: 0, on: false, pk: 0, armed: false, B: null, o: -1 }); }
  }

  globalThis.synthlabFx3 = { kinds, init, run, quiet };
})();
