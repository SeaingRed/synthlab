// synthlab/studio/static/looptake.js
// The looper's audio in hand (looper.js; docs synths.md, "The looper"): no
// DOM, no graph — arrays in, arrays out.
// - Take: a recording as it arrives, chunk by chunk, grown by doubling: a
//   take "until I stop" may run to limits.MAX_LOOPER_SECONDS and most stop
//   long before, so nothing that size is allocated up front.
// - Ring: the last `seconds` of what was heard, always being written, so
//   "Keep what I just played" has audio to cut from.
// - phrase: which bars that is. Back from the last note to two bars of
//   silence; from its bar line while a clock runs, else from its first
//   note; 1, 2 or 4 bars, then whole fours, so it stacks on the others.
//   `want` bars: the last of it. Never from before `oldest`.
// - half / twice: a loop cut to its first half, or said twice.
// - wav: a 16-bit WAV encoded a second at a time, letting the page draw and
//   the keys sound between: four minutes in one go held it for most of a second.
// Pure but for wav's pauses; tests/studio/test_looper_take.py runs it under node.
// Budget: <= 105 code lines.

(() => {
  "use strict";
  class Take {
    constructor(max) { this.max = max; this.L = new Float32Array(Math.min(max, 1 << 19)); this.R = new Float32Array(this.L.length); this.got = 0; }
    put([l, r], k, at) {
      const end = Math.min(this.max, at + k), n = end - at;
      if (n <= 0) return;
      if (end > this.L.length) {
        const size = Math.min(this.max, Math.max(end, this.L.length * 2));
        for (const side of ["L", "R"]) { const was = this[side]; this[side] = new Float32Array(size); this[side].set(was); }
      }
      this.L.set(l.subarray(0, n), at); this.R.set(r.subarray(0, n), at);
      this.got = end;
    }
  }

  class Ring {
    constructor(size, from) { this.size = size; this.from = from; this.end = from; this.L = new Float32Array(size); this.R = new Float32Array(size); }
    get oldest() { return Math.max(this.from, this.end - this.size); }
    put([l, r], k, at) { // frames from + at .. + k
      for (let i = 0; i < k;) {
        const p = (at + i) % this.size, n = Math.min(k - i, this.size - p);
        this.L.set(l.subarray(i, i + n), p); this.R.set(r.subarray(i, i + n), p);
        i += n;
      }
      this.end = this.from + at + k;
    }
    // `len` frames from context frame `frame`: silence where the ring holds none
    cut(frame, len) {
      const out = [new Float32Array(len), new Float32Array(len)];
      const a = Math.max(frame, this.oldest), b = Math.min(frame + len, this.end);
      for (let f = a; f < b;) {
        const p = (f - this.from) % this.size, n = Math.min(b - f, this.size - p);
        out[0].set(this.L.subarray(p, p + n), f - frame); out[1].set(this.R.subarray(p, p + n), f - frame);
        f += n;
      }
      return out;
    }
  }

  const whole = (n) => (n <= 2 ? Math.max(1, n) : Math.ceil(n / 4) * 4);
  // notes [[start, end]] in seconds; line(t): the bar line at or before t, or null
  function phrase(notes, bar, line, want, oldest) {
    if (!notes.length) return null;
    const all = [...notes].sort((a, b) => a[0] - b[0]), reach = [];
    all.forEach((n, i) => reach.push(Math.max(n[1], i ? reach[i - 1] : -Infinity)));
    let lo = all.at(-1)[0];
    for (let i = all.length - 2; i >= 0 && reach[i] > lo - 2 * bar; i--) lo = all[i][0];
    let start = line ? line(lo + bar / 32) : lo;
    // (a release ringing a sixteenth into the next bar is no bar more)
    const span = () => Math.max(1, Math.ceil((reach.at(-1) - start) / bar - 1 / 16));
    if (want && span() > want) start += (span() - want) * bar;
    const lost = Math.ceil((oldest - start) / bar - 1 / 8); // (the page's first note may start a hair before the ring)
    if (lost > 0) start += lost * bar;
    return { start, bars: want || whole(span()) };
  }

  const half = (x) => x.map((d) => d.slice(0, d.length >> 1));
  const twice = (x) => x.map((d) => { const out = new Float32Array(d.length * 2); out.set(d); out.set(d, d.length); return out; });

  const breathe = () => new Promise((go) => setTimeout(go));
  async function wav([L, R], sr) {
    const n = L.length, head = new DataView(new ArrayBuffer(44)), pcm = new Int16Array(n * 2);
    const str = (at, s) => { for (let i = 0; i < s.length; i++) head.setUint8(at + i, s.charCodeAt(i)); };
    str(0, "RIFF"); head.setUint32(4, 36 + n * 4, true); str(8, "WAVEfmt ");
    head.setUint32(16, 16, true); head.setUint16(20, 1, true); head.setUint16(22, 2, true);
    head.setUint32(24, sr, true); head.setUint32(28, sr * 4, true); head.setUint16(32, 4, true); head.setUint16(34, 16, true);
    str(36, "data"); head.setUint32(40, n * 4, true);
    for (let i = 0; i < n;) {
      for (const to = Math.min(n, i + sr); i < to; i++) {
        pcm[i * 2] = Math.max(-1, Math.min(1, L[i])) * 32767;
        pcm[i * 2 + 1] = Math.max(-1, Math.min(1, R[i])) * 32767;
      }
      await breathe();
    }
    return new Blob([head.buffer, pcm.buffer], { type: "audio/wav" });
  }

  const S = (globalThis.synthlab ??= {});
  S.loopTake = { Take, Ring, phrase, half, twice, wav };
})();
