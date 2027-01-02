// synthlab/studio/static/click.js
// The metronome: a tick on every beat, so the ear has the tempo
// to hold a beat against. A sparse pattern — one read from a song in the
// Sample Lab, say — does not sound like the tempo it plays at.
//   - #click-btn (the rail) turns it on and off; the choice is kept in
//     localStorage, per browser. ON IS HEARD, recording or not:
//     with nothing playing it runs on its own at the page's tempo, bar 1
//     where it was switched on, not only under the loop.
//   - Whose beat it ticks, the first that holds: a Song take running
//     (songrec.js `songTake`: its grid) — unless the take's own
//     metronome (#rec-click) is on, which already ticks it; the Song
//     playing (song.js `songClock`: the pass sounding now, whose buffer
//     starts on a bar line, and the plan's bpm); the loop (audio.js
//     `loopStart()` and the page's input[name=bpm]: a loop is whole bars,
//     so the beat runs on across every wrap); else its own. It clicks the
//     METER (meter.py `beats`): the loop's from the meter
//     picker's data-clicks / data-bar-beats, a song section's from the
//     plan (its own tempo, and a ramp's bar lines `bar_starts`) — the bar
//     line highest, a group's head (6/8's fourth eighth) lighter, the rest
//     the plain tick; 4/4 is the bar line and three ticks, as it was. A
//     source that changes starts a new grid.
//   - Ticks go straight to the context's destination, not through the master
//     bus: a jam (audio.js records the master) never has the click on it,
//     and the scope does not show it.
//   - A look-ahead scheduler: every 25 ms it schedules the ticks of the next
//     100 ms, reading the grid and the bpm again on every pass.
// It does not follow Perform's tape-stop / half / double (they bend the
// loop's playback rate, which this does not read).
// Budget: <= 94 code lines (45 -> 70: heard with nothing playing, the
// Song and a take's beat; 70 -> 82: the meter's clicks, a ramp's bars;
// 82 -> 86: a take's count-in and metronome read its clicks; 86 -> 94:
// every count-in's own tick is this one, `countIn` a bar of the meter).

(() => {
  "use strict";
  const KEY = "synthlab-click", AHEAD = 0.1, S = () => window.synthlab;
  // the loop's and a 4/4 section's bar: [clicks [[beats into the bar, level]], a bar in beats]
  const FOUR = [[[0, 2], [1, 0], [2, 0], [3, 0]], 4];
  // bar k's [start, length] from t0: even bars, or a ramp's own bar lines (one pass, then round again)
  const barOf = (k, beat, bb, st) => {
    if (!st) return [k * bb * beat, bb * beat];
    const n = st.length - 1, pass = Math.floor(k / n), i = k - pass * n;
    return [pass * st[n] + st[i], st[i + 1] - st[i]];
  };
  // every click [time, level] from `from` to `to` (s) of a grid whose bar 1 is at t0; a share of the bar each
  function clicksIn([t0, beat, clicks, bb, st], from, to) {
    const out = [], longest = st ? Math.max(...st.slice(1).map((x, i) => x - st[i])) : bb * beat;
    for (let k = Math.max(0, Math.floor((from - t0) / longest) - 1); ; k++) {
      const [b0, len] = barOf(k, beat, bb, st);
      if (t0 + b0 > to) return out;
      for (const [q, lvl] of clicks) {
        const at = t0 + b0 + (q / bb) * len;
        if (at >= from && at <= to) out.push([at, lvl]);
      }
    }
  }
  window.synthlab ??= {};
  window.synthlab.clicks = { FOUR, clicksIn }; // songrec.js and songtake.js: a take's count-in and its metronome
  if (typeof document === "undefined") return;
  let on = false, last = -1, own = null; // last: the context time of the last tick; own: the free grid {t0, bpm}
  let was = ""; // the grid's source the last pass ("take" | "song" | "loop" | "own")
  try { on = localStorage.getItem(KEY) === "1"; } catch { /* private mode */ }
  const paint = () => {
    const b = document.getElementById("click-btn");
    if (b) { b.dataset.state = on ? "on" : "off"; b.setAttribute("aria-pressed", String(on)); }
  };
  const tick = (ctx, at, lvl) => { // lvl 2: the bar line, 1: a group's head, 0: a beat
    const osc = ctx.createOscillator(), gain = ctx.createGain();
    osc.frequency.value = [1175, 1480, 1760][lvl];
    gain.gain.setValueAtTime([0.2, 0.25, 0.3][lvl], at);
    gain.gain.exponentialRampToValueAtTime(0.001, at + 0.04);
    osc.connect(gain).connect(ctx.destination);
    osc.start(at); osc.stop(at + 0.05);
    return gain;
  };
  // the page's tempo: its transport's field, else the status strip's "109 bpm"
  const pageBpm = () => Number(document.querySelector('input[name="bpm"]')?.value) || parseFloat(document.querySelector(".st-tempo")?.textContent || "");
  // the loop's meter (fragments/meter_pick.html), as FOUR
  function loopMeter() {
    const el = document.querySelector("select[data-clicks]");
    if (!el) return FOUR;
    return [el.dataset.clicks.split(" ").map((p) => p.split(":").map(Number)), Number(el.dataset.barBeats) || 4];
  }
  // one bar of the loop's meter that ends at `at`: a take's count-in (keyrec.js, vocal.js). Its nodes, to hush it
  function countIn(ctx, at, beat) {
    const bb = S().barBeats?.() || 4, [own, len] = loopMeter();
    const clicks = len === bb ? own : Array.from({ length: Math.ceil(bb) }, (_, k) => [k, k ? 0 : 2]);
    return clicks.map(([q, lvl]) => tick(ctx, at - (bb - q) * beat, lvl));
  }
  Object.assign(window.synthlab.clicks, { tick, countIn });
  // [source, the time of a bar line, the beat in seconds, clicks, a bar in beats, bar starts (s) or null], or null: the take's own click ticks it
  function grid(ctx) {
    const s = S(), take = s.songTake?.(), song = s.songClock?.(), now = ctx.currentTime;
    if (take) return document.getElementById("rec-click")?.checked ? null : ["take", ...take.grid];
    if (song?.playing && song.plan?.bpm) {
      const e = song.at(now, AHEAD) || song.first;
      const sec = e && song.plan.sections[e.i], sr = song.plan.sr;
      if (e) return ["song", e.at - e.offset, 60 / (sec?.bpm || song.plan.bpm), ...(sec?.clicks ? [sec.clicks, sec.bar_beats] : FOUR), sec?.bar_starts?.map((x) => x / sr) || null];
    }
    const start = s.loopStart?.(), bpm = pageBpm();
    if (!(bpm >= 20)) return null;
    const lc = s.looperClock?.(); // the looper's own clock (looper.js), silent but for this
    if (lc) return ["looper", lc.t0, 60 / lc.bpm, ...loopMeter(), null];
    if (s.isPlaying?.() && start != null) return ["loop", start, 60 / bpm, ...loopMeter(), null];
    // its own: bar 1 where it was switched on (or where the last player stopped); a new tempo starts on the next beat
    if (!own || was !== "own" || own.bpm !== bpm) own = { t0: was === "own" && last > 0 ? last + 60 / (own?.bpm || bpm) : now + 0.05, bpm };
    return ["own", own.t0, 60 / bpm, ...loopMeter(), null];
  }
  const pass = () => {
    const ctx = on && S()?.getCtx?.();
    const g = ctx && ctx.state === "running" ? grid(ctx) : null;
    if (!g) { last = -1; was = ""; return; }
    const [from, ...bars] = g, beat = bars[1], now = ctx.currentTime;
    if (from !== was && from !== "own") last = -1;
    was = from;
    for (const [at, lvl] of clicksIn(bars, now - 1e-3, now + AHEAD)) {
      if (at > last + beat / 4) { tick(ctx, Math.max(at, now), lvl); last = at; }
    }
  };
  document.addEventListener("click", (ev) => {
    if (!ev.target.closest?.("#click-btn")) return;
    on = !on;
    if (on) { S()?.ensureCtx?.(); own = null; was = ""; } // a gesture: the context may start; bar 1 is now
    try { localStorage.setItem(KEY, on ? "1" : "0"); } catch { /* private mode */ }
    paint();
    run();
  });
  document.addEventListener("loop-clock", () => { last = -1; });
  document.addEventListener("htmx:after:settle", paint);
  paint();
  // the scheduler runs while the metronome is on: off, it woke the page 40x a second
  let timer = 0;
  function run() { if (on && !timer) timer = setInterval(pass, 25); else if (!on && timer) { clearInterval(timer); timer = 0; } }
  run();
})();
