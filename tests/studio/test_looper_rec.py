"""The looper's recorder (static/looprec-worklet.js; docs synths.md, "The
looper"), run under node: exactly the frames between `arm` and `end`,
handed over in chunks from a pool the main thread gives back, nothing
allocated on the audio thread."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

WORKLET = Path("synthlab/studio/static/looprec-worklet.js").resolve()

HARNESS = r"""
let Proc = null;
globalThis.currentFrame = 0;
globalThis.AudioWorkletProcessor = class { constructor() {
  this.port = { onmessage: null, sent: [], postMessage(m) { this.sent.push(m); } }; } };
globalThis.registerProcessor = (name, cls) => { Proc = cls; };
require(process.argv[2]);
// the main thread's half: chunks copied into its own take, given back
function run(arm, max, endAt, until) {
  currentFrame = 0;
  const p = new Proc(), take = { L: new Float32Array(max), R: new Float32Array(max) };
  let done = null, chunks = 0, made = 0;
  const realF32 = Float32Array;
  p.port.onmessage({ data: { arm, max } });
  while (currentFrame < until) {
    if (endAt != null && currentFrame >= endAt[0]) {
      p.port.onmessage({ data: { end: endAt[1] } }); endAt = null;
    }
    const l = new realF32(128), r = new realF32(128);
    for (let i = 0; i < 128; i++) {
      l[i] = currentFrame + i; r[i] = -(currentFrame + i);
    }
    p.process([[l, r]]); currentFrame += 128;
    for (const m of p.port.sent.splice(0)) {
      if (m.chunk) {
        chunks++;
        take.L.set(m.chunk[0].subarray(0, m.k), m.at);
        take.R.set(m.chunk[1].subarray(0, m.k), m.at);
        p.port.onmessage({ data: { give: m.chunk } });
      } else if (m.done != null) done = m.done;
    }
  }
  return { n: done, first: take.L[0], last: done ? take.L[done - 1] : null,
    right: take.R[5], chunks, pool: p.pool.length };
}
console.log(JSON.stringify({
  ended: run(300, 40000, [9000, 300 + 20000], 30000),
  capped: run(10, 200, null, 1024),
}));
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_it_hands_over_exactly_the_frames_between_arm_and_end(tmp_path):
    h = tmp_path / "h.cjs"
    h.write_text(HARNESS, encoding="utf-8")
    r = json.loads(
        subprocess.run(
            ["node", str(h), str(WORKLET)],
            check=True,
            capture_output=True,
            text=True,
            timeout=60,
        ).stdout
    )
    e = r["ended"]
    assert e["n"] == 20000 and e["first"] == 300 and e["last"] == 20299
    assert e["right"] == -305
    assert e["chunks"] == 5  # four whole chunks of 4096, then the rest
    assert e["pool"] >= 7  # every chunk given back: the pool never ran dry
    c = r["capped"]
    assert c["n"] == 200 and c["first"] == 10 and c["chunks"] == 1


def test_the_audio_thread_allocates_nothing():
    js = WORKLET.read_text(encoding="utf-8")
    assert ".slice(" not in js
    handler = js.split("port.onmessage")[1].split("};")[0]
    assert "new " not in handler  # arm takes a chunk from the pool
