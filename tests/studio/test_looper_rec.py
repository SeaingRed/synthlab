"""The looper's recorder (static/looprec-worklet.js; docs synths.md, "The
looper"), run under node: exactly the frames between `arm` and `end`, a
peek of what is in hand, nothing allocated in process()."""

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
const p = new Proc(), out = {};
const block = () => { // frame f carries the value f (L) and -f (R)
  const l = new Float32Array(128), r = new Float32Array(128);
  for (let i = 0; i < 128; i++) { l[i] = currentFrame + i; r[i] = -(currentFrame + i); }
  p.process([[l, r]]); currentFrame += 128;
};
p.port.onmessage({ data: { arm: 300, max: 1000 } });
while (currentFrame < 640) block();
p.port.onmessage({ data: { peek: true } });
p.port.onmessage({ data: { end: 300 + 700 } });
while (currentFrame < 2000) block();
const [head, done] = p.port.sent;
out.head_n = head.n; out.head_first = head.head[0][0];
out.head_last = head.head[0][head.n - 1];
out.n = done.n; out.first = done.done[0][0]; out.last = done.done[0][done.n - 1];
out.right = done.done[1][5]; out.sent = p.port.sent.length;
// a cap reached by itself: done at arm + max
const q = new Proc(); currentFrame = 0;
q.port.onmessage({ data: { arm: 10, max: 200 } });
const z = [new Float32Array(128), new Float32Array(128)];
const b2 = () => { q.process([z]); currentFrame += 128; };
while (currentFrame < 1024) b2();
out.cap_n = q.port.sent[0].n; out.cap_sent = q.port.sent.length;
console.log(JSON.stringify(out));
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_it_holds_exactly_the_frames_between_arm_and_end(tmp_path):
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
    assert r["head_n"] == 640 - 300 and r["head_first"] == 300
    assert r["head_last"] == 639
    assert r["n"] == 700 and r["first"] == 300 and r["last"] == 999
    assert r["right"] == -305 and r["sent"] == 2  # the peek, then the take
    assert r["cap_n"] == 200 and r["cap_sent"] == 1


def test_process_allocates_nothing():
    js = WORKLET.read_text(encoding="utf-8")
    body = js.split("process(inputs) {")[1].split("\n  }\n")[0]
    assert "new " not in body and ".slice(" not in body
