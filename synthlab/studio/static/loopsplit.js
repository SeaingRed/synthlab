// synthlab/studio/static/loopsplit.js
// One loop split into 4 (looper.js; docs synths.md, "Split into 4"): four
// parts of the same recording at once, each with its own area, direction,
// speed, level and sound. They are four slots — the loop's own and three empty
// ones — that share a `group`, so scenes, the set, mute, solo and the Song
// know nothing of it; what is here is how they are made, their lanes in
// Change, Play, and joining them again.
// - The first part is the loop as it was. The others are the first half,
//   backwards an octave down; the second half an octave up; the second
//   quarter, there and back: every one of them comes round with the loop.
// Budget: <= 90 code lines.

(() => {
  "use strict";
  const S = (window.synthlab ??= {}), $ = (id) => document.getElementById(id);
  const PARTS = [
    { level: 0.6, shape: { a: 0, b: 0.5, dir: "rev", speed: 0.5 }, fx: { pan: -45, tone: 80 } },
    { level: 0.45, shape: { a: 0.5, b: 1, dir: "fwd", speed: 2 }, fx: { pan: 45 } },
    { level: 0.55, shape: { a: 0.25, b: 0.5, dir: "pong", speed: 1 }, fx: { pan: 15 } },
  ];
  const slots = () => S.looper.slots();
  const members = (s) => (s?.group ? slots().filter((x) => x.group === s.group).sort((x, y) => x.voice - y.voice) : []);
  // the parts sounding (or not) from the next bar line, the other loops as they are
  const sound = (some, on) => S.looper.launch({ on: slots().map((x) => (some.includes(x) ? on : x.on)) });
  async function split() {
    const s = S.looper.slotAt(), { assignClip, advance, busy } = S.looper.own;
    if (!s?.clip || busy()) return S.toast?.(busy() ? "Finish the take first." : "Pick a saved loop first.");
    const room = slots().filter((x) => !x.clip && !x.buf).slice(0, 3);
    if (room.length < 3) return S.toast?.("Split needs three empty slots: clear some first (their takes stay in the Loops list).");
    s.group = `${s.id}-${Date.now()}`; s.voice = 1;
    room.forEach((x, k) => {
      const { level, shape, fx } = PARTS[k];
      // (no notes of its own: the recording's are the first part's)
      assignClip(x, { clip: s.clip, bars: s.bars, label: `${s.label || "Loop " + s.letter} · ${k + 2}`, level: level * s.level, shape, fx, tape: s.tape, group: s.group, voice: k + 2, peaks: s.peaks });
      x.buf = s.buf;
    });
    advance(slots().indexOf(room[2]));
    S.looper.pick(s);
    if (await sound(members(s), true) != null) S.toast?.(`${s.letter}, ${room.map((x) => x.letter).join(", ")}: four parts of one loop. Drag their areas in Change.`);
  }
  async function join() {
    const all = members(S.looper.slotAt());
    if (all.length < 2 || !(await S.ask(`Join them? ${all.slice(1).map((x) => x.letter).join(", ")} leave their slots, ${all[0].letter} stays.`, $("looper-lanes")))) return;
    for (const x of all.slice(1)) S.looper.own.clear(x);
    all[0].group = ""; all[0].voice = 0;
    S.looper.pick(all[0]);
  }
  // Change, Play: a lane a part, or the one wave
  function paint(s) {
    const all = members(s), four = all.length > 1, box = $("looper-lanes"), one = $("looper-area"), { drawWave, drawArea } = S.looper.own;
    if (!box) return;
    box.hidden = !four; one.hidden = four;
    const [cut, all4, back] = ["split", "toggle", "join"].map((x) => document.querySelector(`#looper [data-split="${x}"]`));
    cut.hidden = four; cut.disabled = !s?.clip; all4.hidden = back.hidden = !four;
    const say = all.some((x) => x.on) ? "■ All 4" : "▶ All 4";
    if (all4.textContent !== say) all4.textContent = say;
    const draw = (well, x) => { if (x.view && !x.view[2]) { drawWave(well, well.querySelector("canvas"), x, x.view[0], x.view[1], null); drawArea(well, x); } };
    if (!four) return s && draw(one, s);
    [...box.children].forEach((lane, k) => {
      const x = all.find((y) => y.voice === k + 1), b = lane.querySelector("button");
      lane.hidden = !x;
      if (!x) return;
      if (lane.dataset.lane !== x.letter) { lane.dataset.lane = x.letter; b.textContent = x.letter; b.setAttribute("aria-label", `Part ${k + 1}, slot ${x.letter}`); }
      if (b.getAttribute("aria-pressed") !== String(x === s)) b.setAttribute("aria-pressed", x === s);
      draw(lane.querySelector(".looper-area"), x);
    });
  }
  document.addEventListener("click", async (e) => {
    const t = e.target.closest?.("#looper [data-split]"), lane = e.target.closest?.("#looper [data-lane]");
    if (lane) S.looper.pick(S.looper.slotAt(lane.dataset.lane));
    if (!t) return;
    t.blur(); // Space stays the looper's
    const what = t.dataset.split, all = members(S.looper.slotAt());
    if (what === "split") await split();
    else if (what === "join") await join();
    else if (what === "toggle") await sound(all, !all.some((x) => x.on));
    S.looper.paint();
  });
  S.loopSplit = { members, paint };
})();
