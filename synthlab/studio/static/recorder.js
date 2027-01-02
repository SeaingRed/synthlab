// synthlab/studio/static/recorder.js
// THE recorder: what an audio node sounds, kept sample by sample on the
// context's own clock. Every take that must sit in time goes through it —
// ⏺ Rec (keyrec.js), the vocal take (vocal.js), the mic takes of the Song
// page and the sampler (voice.js `capture`) — and the looper and ⏺ 30s run
// its node with their own take. Not MediaRecorder: that compresses, and its
// `start` event fires 60-80 ms after its first sample, which put every take
// cut from it that much out (tests/browser/test_record_timing.py).
//   S.tape.roll(node, seconds)   record `node` from now, at most that long ->
//     began        a promise of the context time of its first sample
//     cut(at, len) -> AudioBuffer: exactly `len` s from context time `at`,
//                  silence where nothing was recorded; waits for its end
//     stop()       -> AudioBuffer: all of it, up to now
//     drop()       nothing is kept
//     (each of the last three ends the recording)
//   S.tape.node(ctx)             a bare recorder node (looprec-worklet.js),
//     its output already on the destination (silent: the graph pulls it)
//   S.tape.ready(ctx)            its module loaded, once a context
// Who decides when a take starts and ends (a bar line, a press, a limit) is
// the caller; click.js's `countIn` is the bar before it.
// Budget: <= 60 code lines.

(() => {
  "use strict";
  const S = (window.synthlab ??= {});
  const loaded = new WeakMap(); // a context -> its module's promise
  function ready(c) {
    if (!loaded.has(c)) loaded.set(c, c.audioWorklet.addModule(S.worklet("looprec-worklet.js")).catch((err) => { loaded.delete(c); throw err; }));
    return loaded.get(c);
  }
  async function node(c) {
    await ready(c);
    const n = new AudioWorkletNode(c, "loop-rec", { numberOfInputs: 1, numberOfOutputs: 1, outputChannelCount: [1], channelCount: 2, channelCountMode: "explicit" });
    n.connect(c.destination);
    return n;
  }

  function roll(src, seconds) {
    const c = src.context, sr = c.sampleRate, take = new S.loopTake.Take(Math.round(seconds * sr));
    let rec = null, over = false, heard, done;
    const first = new Promise((ok) => { heard = ok; }), ended = new Promise((ok) => { done = ok; });
    const close = () => { over = true; if (rec) { try { src.disconnect(rec); } catch { /* gone */ } rec.disconnect(); rec = null; } };
    const on = node(c).then((n) => {
      if (over) return n.disconnect();
      rec = n;
      n.port.onmessage = ({ data: m }) => {
        if (m.first != null) heard(m.first);
        if (m.chunk) { take.put(m.chunk, m.k, m.at); n.port.postMessage({ give: m.chunk }, [m.chunk[0].buffer, m.chunk[1].buffer]); }
        if (m.done != null) done();
      };
      src.connect(n);
      n.port.postMessage({ arm: 0, max: take.max }); // frame 0: from the first block it sees
    });
    // up to context frame `end`; a context that no longer runs answers with what it has
    async function until(end) {
      await on;
      rec?.port.postMessage({ end });
      await Promise.race([ended, new Promise((ok) => setTimeout(ok, Math.max(0, (end / sr - c.currentTime) * 1000) + 1000))]);
      close();
    }
    const buffer = (from, n) => {
      const out = c.createBuffer(2, Math.max(1, n), sr), a = Math.max(0, from), b = Math.min(take.got, from + n);
      if (b > a) [take.L, take.R].forEach((d, ch) => out.copyToChannel(d.subarray(a, b), ch, a - from));
      return out;
    };
    on.catch(() => {}); // (said by whoever waits on it)
    return {
      began: on.then(() => first).then((f) => f / sr),
      async cut(at, len) { await until(Math.ceil((at + len) * sr)); return buffer(Math.round(at * sr) - (await first), Math.round(len * sr)); },
      async stop() { await until(Math.ceil(c.currentTime * sr)); return buffer(0, take.got); },
      drop: close,
    };
  }
  S.tape = { roll, node, ready };
  // the module is there before the first ⏺ (a take that starts at once loses nothing)
  const early = () => { const c = S.getCtx?.(); if (c) ready(c).catch(() => {}); };
  for (const t of ["pointerdown", "keydown"]) document.addEventListener(t, early, { capture: true, passive: true });
})();
