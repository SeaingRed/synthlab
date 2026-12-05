// synthlab/studio/static/looprec-worklet.js
// The looper's recorder (looper.js; docs synths.md, "The looper"): the key
// bus's raw samples between two context frames, so a loop is in hand the
// moment its last bar line passes — MediaRecorder needs half a second to stop
// and decode, which would leave a gap before the first repeat.
//   {arm: frame, max: frames}   buffers allocated here, in the message, never
//                               in process(); recording from `frame`
//   {peek: true}                posts {head: [L, R], n}: what is in hand now
//                               (copies: the loop's first pass starts on them)
//   {end: frame}                at `frame`, posts {done: [L, R], n} and stops
//   {cancel: true}              drops the take
// Input 0 stereo (a mono input is copied to both); output silent (connected
// so the graph pulls it).
// Budget: <= 40 code lines.

class LoopRec extends AudioWorkletProcessor {
  constructor() {
    super();
    this.L = null; this.R = null; this.n = 0; this.from = 0; this.to = Infinity;
    this.port.onmessage = ({ data: m }) => {
      if (m.arm != null) {
        this.L = new Float32Array(m.max); this.R = new Float32Array(m.max);
        this.n = 0; this.from = m.arm; this.to = m.arm + m.max;
      } else if (m.peek && this.L) {
        this.port.postMessage({ head: [this.L.slice(0, this.n), this.R.slice(0, this.n)], n: this.n });
      } else if (m.end != null && this.L) this.to = Math.min(this.to, m.end);
      else if (m.cancel) this.L = this.R = null;
    };
  }

  process(inputs) {
    if (!this.L) return true;
    const inp = inputs[0], l = inp[0], r = inp[1] || inp[0], q = l ? l.length : 128;
    for (let i = 0; i < q; i++) {
      const f = currentFrame + i;
      if (f < this.from) continue;
      if (f >= this.to) { this.finish(); return true; }
      if (l) { this.L[this.n] = l[i]; this.R[this.n] = r[i]; }
      this.n++;
    }
    if (this.from + this.n >= this.to) this.finish();
    return true;
  }

  finish() {
    const L = this.L, R = this.R, n = this.n;
    this.L = this.R = null;
    this.port.postMessage({ done: [L, R], n }, [L.buffer, R.buffer]);
  }
}
registerProcessor("loop-rec", LoopRec);
