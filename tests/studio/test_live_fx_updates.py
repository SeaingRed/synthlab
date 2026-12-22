"""A live unit's settings moved while it sounds: every JS unit of the rack,
under node. A knob, a key change or a redrawn rack posts the whole chain
again (`SynthlabFx.set`), and each unit's `init` carries its state over. One
that threw there, or carried the wrong thing, went silent or — a NaN in a
filter's state never leaves it — took every sound on the page with it until
a reload. `test_live_fx.py` holds what a unit sounds like; this holds that it
survives being moved."""

from __future__ import annotations

import json
import subprocess

import pytest

from synthlab.studio import fxlive
from synthlab.studio.fxrack import FX_UNITS
from synthlab.studio.state import Arrangement
from tests.studio.test_live_fx import FXW, node

ARR = Arrangement(bpm=120.0, root="A1", scale_name="minor")
OTHER = Arrangement(bpm=97.0, root="C#2", scale_name="major")
JS_UNITS = sorted(k for k, how in fxlive.FX_LIVE.items() if how == "js")

RUN = r"""
const fs = require("fs"), [dir, jobs] = process.argv.slice(2);
globalThis.sampleRate = 44100; globalThis.currentTime = 0; globalThis.currentFrame = 0;
globalThis.AudioWorkletProcessor = class { constructor() { this.port = { postMessage() {} }; } };
let Fx;
globalThis.registerProcessor = (n, c) => { if (n === "synthlab-fx") Fx = c; };
for (const f of ["fx", "eq", "vox", "fx2", "fx3", "band"]) (0, eval)(fs.readFileSync(`${dir}/${f}-worklet.js`, "utf8"));
const N = 128, out = {};
// a saw gliding three semitones either side of 220 Hz, then silence
const play = (from, moves) => {
  const p = new Fx({ processorOptions: { units: from } }), got = [];
  let ph = 0, n = 0;
  for (let q = 0; q < 360; q++) {
    if (moves[q]) p.port.onmessage({ data: { type: "units", units: moves[q] } });
    const x = new Float32Array(N);
    for (let i = 0; i < N && q < 300; i++, n++) { ph = (ph + 220 * 2 ** (Math.sin(4.4 * n / 44100) / 4) / 44100) % 1; x[i] = 0.4 * (2 * ph - 1); }
    const o = [new Float32Array(N), new Float32Array(N)];
    p.process([[x, x]], [o]);
    got.push(...o[0], ...o[1]);
  }
  return got;
};
for (const [name, c] of Object.entries(JSON.parse(fs.readFileSync(jobs, "utf8")))) {
  try {
    const still = play(c[0], {}), same = play(c[0], { 90: c[0], 170: c[0] });
    const moved = play(c[0], Object.fromEntries(c.slice(1).map((u, i) => [80 + 35 * i, u])));
    out[name] = { finite: [same, moved].every((g) => g.every(Number.isFinite)), drift: same.reduce((a, v, i) => Math.max(a, Math.abs(v - still[i])), 0) };
  } catch (e) { out[name] = { error: String(e) }; }
}
console.log(JSON.stringify(out));
"""  # noqa: E501


def _chains(kind: str) -> list:
    """The unit at its defaults, then every parameter low, high and at the
    middle, then the defaults again in another key and tempo."""
    spec = FX_UNITS[kind]["params"]
    at = {
        "low": {k: lo for k, (lo, _, _) in spec.items()},
        "high": {k: hi for k, (_, hi, _) in spec.items()},
        "mid": {k: (lo + hi) / 2 for k, (lo, hi, _) in spec.items()},
    }
    asks = [{}, at["low"], at["high"], at["mid"], {}]
    out = [
        fxlive.live_chain([{"kind": kind, "params": p}], ARR, drums=False) for p in asks
    ]
    return [
        *out,
        fxlive.live_chain([{"kind": kind, "params": {}}], OTHER, drums=False),
    ]


@pytest.fixture(scope="module")
def runs(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("liveupdates")
    (tmp / "run.cjs").write_text(RUN, encoding="utf-8")
    (tmp / "jobs.json").write_text(json.dumps({k: _chains(k) for k in JS_UNITS}))
    cmd = ["node", str(tmp / "run.cjs"), str(FXW.parent), str(tmp / "jobs.json")]
    done = subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=120)
    return json.loads(done.stdout)


@node
@pytest.mark.parametrize("kind", JS_UNITS)
def test_a_unit_moved_while_it_sounds_neither_throws_nor_goes_bad(runs, kind):
    got = runs[kind]
    assert "error" not in got, got
    assert got["finite"], f"{kind}: NaN or infinity after its settings moved"


@node
@pytest.mark.parametrize("kind", ["harm_bands", "rezsynth", "autotune", "harmony"])
def test_the_same_settings_posted_again_change_nothing(runs, kind):
    assert runs[kind].get("drift") == 0, runs[kind]
