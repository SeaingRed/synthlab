// synthlab/studio/static/looprec-worklet.js
// The looper's recorder (looper.js; docs synths.md, "The looper"): the key
// bus's raw samples between two context frames, so a loop is in hand the
// moment its last bar line passes — MediaRecorder needs half a second to stop
// and decode, which would leave a gap before the first repeat.
// Nothing large is allocated on the audio thread: the samples go to the main
// thread in chunks of CHUNK frames from a pool made in the constructor, and
// the main thread copies each into its own take and gives the pair back.
//   {arm: frame, max: frames}   record from `frame`, at most `max` frames
//   {end: frame}                stop at `frame` (one already past: now)
//   {give: [L, R]}              a chunk pair back into the pool
//   {cancel: true}              drop the take
// Posts {chunk: [L, R], k, at} (k frames, the take's frame `at` onward,
// transferred), {first: frame} once (the frame its first sample is) and, at
// the end, {done: n}. Input 0 stereo (a mono input is
// copied to both); output silent (connected so the graph pulls it).
// Budget: <= 46 code lines.

const CHUNK = 4096, POOL = 8;

class LoopRec extends AudioWorkletProcessor {
  constructor() {
    super();
    this.pool = Array.from({ length: POOL }, () => [new Float32Array(CHUNK), new Float32Array(CHUNK)]);
    this.cur = null; this.k = 0; this.n = 0; this.from = 0; this.to = 0;
    this.port.onmessage = ({ data: m }) => {
      if (m.arm != null) {
        if (this.cur) this.pool.push(this.cur);
        this.cur = this.pool.pop(); this.k = 0; this.n = 0; this.from = m.arm; this.to = m.arm + m.max;
      } else if (m.give) this.pool.push(m.give);
      else if (m.end != null) this.to = Math.min(this.to, m.end);
      else if (m.cancel && this.cur) { this.pool.push(this.cur); this.cur = null; }
    };
  }

  process(inputs) {
    if (!this.cur) return true;
    const inp = inputs[0], l = inp[0], r = inp[1] || inp[0], q = l ? l.length : 128;
    for (let i = 0; i < q; i++) {
      const f = currentFrame + i;
      if (f < this.from) continue;
      if (f >= this.to || this.from + this.n >= this.to) return this.finish();
      if (!this.n) this.port.postMessage({ first: f });
      const [L, R] = this.cur;
      L[this.k] = l ? l[i] : 0; R[this.k] = l ? r[i] : 0;
      this.k++; this.n++;
      if (this.k === CHUNK) this.flush();
    }
    if (this.from + this.n >= this.to) return this.finish();
    return true;
  }

  flush() { // (an empty pool — the main thread late to give back — makes a pair: rare)
    if (this.k) this.port.postMessage({ chunk: this.cur, k: this.k, at: this.n - this.k }, [this.cur[0].buffer, this.cur[1].buffer]);
    this.cur = this.pool.pop() || [new Float32Array(CHUNK), new Float32Array(CHUNK)]; this.k = 0;
  }

  finish() {
    this.flush(); this.pool.push(this.cur); this.cur = null;
    this.port.postMessage({ done: this.n });
    return true;
  }
}
registerProcessor("loop-rec", LoopRec);
