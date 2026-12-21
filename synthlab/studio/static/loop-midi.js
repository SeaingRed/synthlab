// synthlab/studio/static/loop-midi.js
// The looper's MIDI file (Synths: the looper, looper.js): every recorded
// slot's notes as one track of a Standard MIDI File, format 1, built in
// the page and handed to the browser to save (`synthlab.exportLoopMidi`).
// Budget: <= 45 code lines (tests/studio/test_island.py).
(() => {
  "use strict";
  const S = (window.synthlab ??= {});
  // Standard MIDI format 1, one independent track per recorded slot.
  S.exportLoopMidi = function (slots, meter, beats) {
    const tracks = slots.filter(s => s.notes?.length);
    if (!tracks.length) return S.toast?.("Record keys before exporting MIDI.");
    const word = n => [n >> 8 & 255, n & 255];
    function variable(n) {
      const out = [n & 127];
      while ((n = n >>> 7)) out.unshift(128 | n & 127);
      return out;
    }
    const chunk = (tag, bytes) => new Uint8Array([...tag].map(c => c.charCodeAt(0))
      .concat(word(bytes.length >>> 16), word(bytes.length), bytes));
    const tempo = Math.round(60000000 / (S.tempo?.() || 120));
    const [num,den] = (meter || "4/4").split("/").map(Number);
    const files = [chunk("MThd", [0,1,0,tracks.length + 1,1,224]),
      chunk("MTrk", [0,255,81,3,tempo >> 16,...word(tempo),0,255,88,4,num,Math.log2(den),24,8,0,255,47,0])];
    tracks.forEach((s,i) => {
      const channel = i < 9 ? i : i + 1;
      const events = [], end = Math.round(480 * beats * s.bars);
      for (const [pos,dur,key,vel] of s.notes) {
        const start = Math.round(480 * pos);
        if (start >= end) continue;
        events.push([start,144 + channel,key,Math.max(1,Math.min(127,Math.round(vel*127)))],
          [Math.min(end,start + Math.max(1,Math.round(480*dur))),128 + channel,key,0]);
      }
      events.sort((x,y) => x[0]-y[0] || x[1]-y[1]);
      const name = new TextEncoder().encode(s.label || "Loop " + s.letter);
      const bytes = [0,255,3,...variable(name.length),...name];
      let last = 0;
      for (const [tick,...msg] of events) { bytes.push(...variable(tick-last),...msg); last=tick; }
      bytes.push(...variable(end-last),255,47,0);
      files.push(chunk("MTrk", bytes));
    });
    const link = document.createElement("a");
    link.href = URL.createObjectURL(new Blob(files,{type:"audio/midi"}));
    link.download = "Synthlab-board.mid";
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 30000);
  };
})();
