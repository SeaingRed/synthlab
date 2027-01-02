"""The live keys' clock (studio docs/live-voice.md, "A tempo that moves"):
under a section's tempo ramp the browser's effects follow it as the render's
do (`fxrack.RampClock`), and a live sidechain ducks on every pass of a loop
whose kicks rest by chance, not on one pass with all of them."""

from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from synthlab import effects as fx
from synthlab.core import SR
from synthlab.studio import fxlive, meter
from synthlab.studio import song_model as sm
from synthlab.studio.fxrack import LFO_SYNC, _kick_times, build_chain, clean_chain
from synthlab.studio.render import LOOP_CAP_SECONDS, RenderInputs
from synthlab.studio.server import create_app
from synthlab.studio.state import Arrangement
from synthlab.synth import Patch, Synth

node = pytest.mark.skipif(shutil.which("node") is None, reason="node runs the worklets")
STATIC = Path("synthlab/studio/static")
BEATS = 8.0
QUARTER, EIGHTH = LFO_SYNC.index("1/4"), LFO_SYNC.index("1/8")
UNITS = {
    "gate": {"kind": "gate", "pattern": "x..x.x..", "params": {"depth": 0.9}},
    "pump": {"kind": "pump", "params": {"beats": 1.0, "depth": 0.8}},
    "sidechain": {"kind": "sidechain", "params": {"depth": 0.8}},
    "chorus": {"kind": "chorus", "params": {"sync": QUARTER}},
    "flanger": {"kind": "flanger", "params": {"sync": QUARTER}},
    "phaser": {"kind": "phaser", "params": {"sync": QUARTER}},
    "autofilter": {"kind": "autofilter", "params": {"sync": QUARTER}},
    "tremolo": {"kind": "tremolo", "params": {"sync": EIGHTH, "phase": 90.0}},
    "delay": {"kind": "delay", "params": {"sync": 1, "feedback": 0.5, "mix": 0.5}},
    "tape_echo": {"kind": "tape_echo", "params": {"sync": 2, "wow": 0.3}},
    "pingpong": {"kind": "pingpong", "params": {"sync": 3, "mix": 0.5}},
    "reverse": {"kind": "reverse", "params": {"sync": 1, "feedback": 0.4}},
    "band_delay": {"kind": "delay", "params": {"sync": 1, "mix": 0.5}, "band": "mid"},
}
HARNESS = """
globalThis.sampleRate = 44100;
globalThis.AudioWorkletProcessor = class {
  constructor() { this.port = { onmessage: null, postMessage() {} }; }
};
const reg = {}, fs = require("fs"), dir = process.argv[2] + "/";
globalThis.registerProcessor = (name, cls) => { reg[name] = cls; };
// the shipped files, in the one scope the browser gives them
for (const f of ["fx", "eq", "vox", "fx2", "band", "fx3"])
  (0, eval)(fs.readFileSync(dir + f + "-worklet.js", "utf8"));
for (const job of JSON.parse(fs.readFileSync(process.argv[3], "utf8"))) {
  const raw = new Float32Array(fs.readFileSync(job.input).buffer.slice(0));
  const N = raw.length / 2, out = new Float32Array(2 * N);
  const c = new reg["synthlab-fx"]({ processorOptions: { units: job.units } });
  c.port.onmessage({ data: { type: "clock", t0: 0, tempo: job.tempo } });
  for (let i = 0; i < N; i += 128) {
    const n = Math.min(128, N - i);
    const l = new Float32Array(n), r = new Float32Array(n);
    globalThis.currentFrame = i;
    c.process([[raw.slice(i, i + n), raw.slice(N + i, N + i + n)]], [[l, r]]);
    out.set(l, i); out.set(r, N + i);
  }
  fs.writeFileSync(job.out, Buffer.from(out.buffer));
}
"""


def _arr(to: float) -> Arrangement:
    return Arrangement(
        bpm=125.0,
        bars=2,
        drum_bars=2,
        ramp=[to, BEATS, 0.0],
        drums=[("kick", s) for s in (0, 6, 10, 16, 23)],
    )


@pytest.fixture(scope="module")
def runs(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("ramp")
    jobs, want = [], {}
    for to in (70.0, 180.0):
        arr = _arr(to)
        n = meter.arr_clock(arr).samples(2)
        note = fx.to_stereo(Synth(Patch(sustain=0.6, release=0.3)).note("C3", 2.0))
        x = np.zeros((n, 2))  # notes across the cycle, the last near its end
        for at in (0, int(0.37 * n), int(0.8 * n)):
            part = note[: n - at] * (0.5 if at else 1.0)
            x[at : at + len(part)] += part
        x = x.astype(np.float32).astype(np.float64)
        src = tmp / f"in{to}.f32"
        src.write_bytes(x.T.astype("<f4").tobytes())
        for name, unit in UNITS.items():
            units, out = clean_chain([unit]), tmp / f"{name}{to}.f32"
            jobs.append(
                {
                    "units": fxlive.live_chain(units, arr, drums=True),
                    "tempo": {"bpm": arr.bpm, "to": to, "over": BEATS},
                    "input": str(src),
                    "out": str(out),
                }
            )
            want[name, to] = (fx.chain(x, build_chain(units, arr, span=n / SR)), out)
    (tmp / "jobs.json").write_text(json.dumps(jobs), encoding="utf-8")
    (tmp / "h.cjs").write_text(HARNESS, encoding="utf-8")
    subprocess.run(
        ["node", str(tmp / "h.cjs"), str(STATIC), str(tmp / "jobs.json")],
        check=True,
        timeout=600,
    )
    return {
        k: (eng, np.fromfile(out, dtype="<f4").reshape(2, -1).T)
        for k, (eng, out) in want.items()
    }


@node
@pytest.mark.parametrize("to", [70.0, 180.0])
@pytest.mark.parametrize("name", list(UNITS))
def test_a_live_unit_follows_the_ramp_as_the_render_does(runs, name, to):
    eng, live = runs[name, to]
    far = np.abs(live - eng) / np.max(np.abs(eng))
    if name == "gate":  # its smoothing reads zeros past the render's two ends
        far = far[200:-200]
    assert np.max(far) < 2e-6, (name, int(np.argmax(far)), np.max(far))


def _chancy(**over) -> Arrangement:
    hits = {f"kick.{s}": {"p": 0.5} for s in (0, 4, 8, 12)}
    base = Arrangement(bpm=120.0, bars=2, drum_bars=1, drum_steps=16)
    drums = [["kick", s] for s in (0, 4, 8, 12)] + [["snare", 4]]
    return replace(base, drums=drums, drum_hits=hits, **over)


def test_a_live_sidechain_follows_every_pass_of_a_loop_with_chance():
    """The loop a player hears is several passes, each rolled afresh
    (`song_model.loop_passes`): the keys duck on the kicks each one plays."""
    arr = _chancy()
    parts = ("synth", "drums")
    played = sm.loop_passes(
        RenderInputs(patch=Patch(), arr=arr, parts=parts), LOOP_CAP_SECONDS
    ).arr
    chain = [{"kind": "sidechain", "params": {}}]
    unit = fxlive.live_chain(chain, played, True)[0]
    assert unit["loop"] == pytest.approx(16.0)  # four passes of two bars
    want = [t for t in _kick_times(played) if t < 16.0 - 1e-9]
    assert unit["hits"] == pytest.approx(want)
    assert 0 < len(want) < 32  # some rest, and not the same ones each time
    bars = [{round(t % 2.0, 6) for t in want if t // 2 == b} for b in range(8)]
    assert len({frozenset(b) for b in bars}) > 1


def test_the_keys_are_told_every_pass_the_page_plays(tmp_path):
    client = TestClient(create_app(data_dir=tmp_path))
    svc = client.app.state.svc
    s = svc.state
    s.arrangement = _chancy()
    s.fx_master = clean_chain([{"kind": "sidechain", "params": {}}])
    played = svc.render_inputs("perform").arr
    unit = client.get("/patch.json?view=perform").json()["master"][0]
    assert unit["loop"] == pytest.approx(played.drum_bars * 2.0)
    want = [t for t in _kick_times(played) if t < unit["loop"] - 1e-9]
    assert unit["hits"] == pytest.approx(want)
    s.arrangement = replace(_chancy(), drum_hits={})  # no chance: one drum loop
    unit = client.get("/patch.json?view=perform").json()["master"][0]
    assert unit["loop"] == 2.0 and unit["hits"] == [0.0, 0.5, 1.0, 1.5]
