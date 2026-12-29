// synthlab/studio/static/liverec.js
// ⏺ 30s (routes/livetake.py; docs loop-and-perform.md, "The live recording"):
// everything heard, like for like, from the press to ■ or 30 s, then trimmed
// into a loop (livecut.js).
// - Every [data-live-rec] is the one button (the keyboard dock's, the Loops
//   deck's Rec ▾). It starts at once: no count-in, no first note waited for.
//   It lives outside #view, so a page change goes on being recorded.
// - What it hears: audio.js's mix — the loop or the song, both hands, pads,
//   the live vocal, the looper's own loops — through the Perform FX as heard
//   (S.recTap) and a limiter set as the output's. Not the volume (a quiet
//   room is no quiet take) and not the metronome or count-in blips.
// - Raw samples, by the looper's recorder (looprec-worklet.js, S.loopTake):
//   never MediaRecorder, which compresses them.
// - With them: the notes the keys played (both hands, the arp's: keyrec.js's
//   pool) and where the first bar line falls when something played, so the
//   cutter opens on whole bars.
// Budget: <= 100 code lines.

(() => {
  "use strict";
  const S = (window.synthlab ??= {});
  const AHEAD = 0.006; // the limiter's look-ahead (keyrec.js, LOOKAHEAD): the samples come out that much later
  let rec = null, node = null, nodeCtx = null, tick = 0;
  const all = () => document.querySelectorAll("[data-live-rec]");
  const cap = () => Number(all()[0]?.dataset.maxSeconds) || 30;
  const pad2 = (n) => String(n).padStart(2, "0");
  const gone = (r) => Math.max(0, Math.min(r.max / r.sr, S.getCtx().currentTime - r.t0));
  const stamp = (d = new Date()) => `keys-${d.getFullYear()}${pad2(d.getMonth() + 1)}${pad2(d.getDate())}-${pad2(d.getHours())}${pad2(d.getMinutes())}${pad2(d.getSeconds())}`;

  function paint() {
    const s = rec?.t0 != null ? gone(rec) : 0;
    for (const b of all()) {
      b.setAttribute("aria-pressed", String(!!rec));
      const text = rec ? `■ 0:${pad2(Math.floor(s))}` : `⏺ ${cap()}s`;
      if (b.textContent !== text) b.textContent = text;
      b.style.setProperty("--gone", rec ? (s / cap()).toFixed(3) : "0");
    }
  }

  let wiring = null; // one at a time: a hover and the press right after it
  const wire = (c) => (wiring ??= wired(c).finally(() => { wiring = null; }));
  async function wired(c) {
    if (nodeCtx === c) return;
    await c.audioWorklet.addModule(S.worklet("looprec-worklet.js"));
    node = new AudioWorkletNode(c, "loop-rec", { numberOfInputs: 1, numberOfOutputs: 1, outputChannelCount: [1], channelCount: 2, channelCountMode: "explicit" });
    const lim = new DynamicsCompressorNode(c, { threshold: -1, knee: 0, ratio: 20, attack: 0.001, release: 0.05 }); // audio.js's own
    S.recTap(S.getMix()).connect(lim).connect(node).connect(c.destination); // (its output is silent)
    node.port.onmessage = heard;
    nodeCtx = c;
  }

  // the first bar line at or after `t` (context time) of what plays: the loop's, else the looper's; null
  function lineAt(t) {
    if (S.isPlaying?.()) return S.nextBar(t, 0);
    const own = S.looperClock?.();
    return own ? own.t0 + Math.ceil((t - own.t0) / own.bar - 1e-6) * own.bar : null;
  }

  async function begin() {
    S.ensureCtx();
    const c = S.getCtx(), r = (rec = { sr: c.sampleRate, max: Math.round(cap() * c.sampleRate) });
    try { await c.resume?.(); await wire(c); } catch (err) { rec = null; paint(); return S.toast?.(`Recording did not start: ${err?.message || err}`, "error"); }
    r.take = new S.loopTake.Take(r.max);
    const from = Math.ceil((c.currentTime + 0.01) * r.sr);
    r.t0 = from / r.sr - AHEAD; // what sounds at t0 is its first sample
    r.line = lineAt(r.t0);
    node.port.postMessage({ arm: from, max: r.max });
    r.spec = { kind: "● Recording all", layer: true, stop: end, label: () => `0:${pad2(Math.floor(gone(r)))} of 0:${pad2(cap())}`, pos: () => ({ text: "", frac: gone(r) / cap() }) };
    S.transport?.claim("liverec", r.spec);
    tick = setInterval(paint, 200);
    paint();
  }
  function end() {
    if (!rec?.take || rec.ending) return;
    rec.ending = true;
    node.port.postMessage({ end: Math.ceil((S.getCtx().currentTime + AHEAD) * rec.sr) });
  }
  function heard({ data: m }) {
    if (m.chunk) {
      rec?.take?.put(m.chunk, m.k, m.at);
      return node.port.postMessage({ give: m.chunk }, [m.chunk[0].buffer, m.chunk[1].buffer]);
    }
    if (m.done != null && rec) void keep(rec, m.done);
  }

  async function keep(r, n) {
    rec = null;
    clearInterval(tick);
    S.transport?.release("liverec", r.spec);
    paint();
    const L = r.take.L.subarray(0, n), R = r.take.R.subarray(0, n), audible = (d) => d.some((x) => Math.abs(x) > 1e-4);
    if (!audible(L) && !audible(R)) return S.toast?.("Nothing was heard: ⏺ 30s records what the studio plays.");
    const beat = 60 / (S.tempo?.() || 120), lag = S.outLatency?.() || 0, t1 = r.t0 + n / r.sr;
    const line = r.line ?? lineAt(r.t0); // (a loop started while it recorded has its line too)
    const notes = (other) => JSON.stringify(S.keyCapture?.notesIn?.(r.t0 - lag, t1 - lag, beat, other, lag) || []);
    const form = new FormData();
    const fields = { name: stamp(), bpm: String(Math.round(60000 / beat) / 1000), notes: notes(false), notes2: notes(true), line: line == null ? "" : String(line - r.t0) };
    for (const [k, v] of Object.entries(fields)) form.append(k, v);
    form.append("file", await S.loopTake.wav([L, R], r.sr), "live.wav");
    await S.send("/take/live", form, { refused: "The recording was refused." });
  }

  const press = () => (rec ? end() : void begin());
  document.addEventListener("click", (e) => { if (e.target instanceof Element && e.target.closest("[data-live-rec]")) press(); });
  // Alt+E, from anywhere but a field (keyrec.js's Alt+R, beside it)
  window.addEventListener("keydown", (e) => {
    if (e.code !== "KeyE" || !e.altKey || e.ctrlKey || e.metaKey || e.repeat || S.isTypingTarget?.(e.target) || (!all().length && !rec)) return;
    e.preventDefault(); e.stopImmediatePropagation();
    press();
  }, true);
  // wired as the hand comes near, so the limiter has settled by the press (cold, it let the first beat through louder than heard)
  const near = (e) => { const c = S.getCtx?.(); if (c && nodeCtx !== c && (e.altKey || e.target?.closest?.("[data-live-rec]"))) void wire(c).catch(() => {}); };
  for (const ev of ["pointerover", "focusin", "keydown"]) document.addEventListener(ev, near);
  document.addEventListener("htmx:after:settle", paint);
})();
