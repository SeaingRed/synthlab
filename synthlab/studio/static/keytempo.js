// synthlab/studio/static/keytempo.js
// Keys played from renders (keys.js: a sound or a layer the live voice can't
// play) beside a song: its tempo, not the keys' own. A render holds its synced
// LFOs, echoes and envelope stages at one tempo, so while the song sounds the
// keys are those of its tempo now (GET /note/keys.json?tempo=), and over a
// ramp of the nearest 2 % step: a held key is fetched again a step and
// crossfaded in at the same beat (keys.js `swap`). Only for a sound whose
// renders a tempo moves (/patch.json's `timed`): any other asks for nothing.
// Budget: <= 30 code lines.

(() => {
  "use strict";
  const S = (window.synthlab ??= {});
  const STEP = Math.log(1.02), EVERY = 200;
  let patch = null, timer = 0, busy = false;
  // Pure: the tempo to ask for, of S.songTempo()'s answer
  const stepOf = (t) => (t ? Math.round((t.moving ? Math.exp(Math.round(Math.log(t.bpm) / STEP) * STEP) : t.bpm) * 100) / 100 : null);
  S.songStep = () => (patch?.timed ? stepOf(S.songTempo?.()) : null);
  S.keysTimed = (p) => {
    patch = p; clearInterval(timer);
    if (p?.timed) timer = setInterval(follow, EVERY);
  };
  async function follow() {
    const now = S.songTempo?.(), step = stepOf(now), mine = patch;
    if (busy || step === S.keyTempo()) return;
    busy = true;
    try {
      const r = await fetch(`/note/keys.json?view=${encodeURIComponent(mine.view || "")}${step ? `&tempo=${step}` : ""}`);
      if (r.ok && patch === mine) S.setKeyTempo(step, await r.json(), !now?.moving);
    } catch { /* offline: asked again at the next tick */ } finally { busy = false; }
  }
  Object.assign(S, { stepOf });
})();
