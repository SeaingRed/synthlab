// synthlab/studio/static/fx3-worklet.js
// The keys' second round of FX units, each effects.py's own algorithm
// sample by sample: the reverse delay (two heads half a segment apart,
// each reading the segment before its own backwards under a sin^2 window,
// the reversed signal fed back into the line).
// Loaded into the AudioWorklet scope beside fx-worklet.js (livefx.js adds
// it; fx-worklet.js and fx2-worklet.js are full): its SynthlabFx calls
// `synthlabFx3.init` / `.run` / `.quiet` for a unit of one of `kinds`.
// Units arrive resolved by fxlive.live_chain (the engine's constants with
// them); every head runs on the processor's own sample count, as the
// engine's on a buffer's. tests/studio/test_live_fx.py runs this under
// node against effects.py.
// Budget: <= 60 code lines.

(() => {
  const kinds = new Set(["reverse"]);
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
    }
  }

  // Culled (silent in, every tail rung out): the line at rest
  function quiet(s) {
    if (s.u.kind === "reverse") s.y.forEach((v) => v.fill(0));
  }

  globalThis.synthlabFx3 = { kinds, init, run, quiet };
})();
