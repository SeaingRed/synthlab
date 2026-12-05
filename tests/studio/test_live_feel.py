"""The key-up noise live (voice-worklet.js `relNoise`, synthlab/feel.py
`release_noise`), sample for sample. The parity corpus's metrics (a whole
note's level, harmonics and 10 ms envelope) cannot see a 60 ms burst, so
this holds the burst itself: the live voice with the noise less the live
voice without it, against the engine's same difference."""

from __future__ import annotations

import json
import shutil
import subprocess

import numpy as np
import pytest

from synthlab.core import SR, note_to_hz
from synthlab.studio import voicetables, worklet
from synthlab.synth import Patch
from tests.studio.test_live_parity_corpus import HARNESS, WASM, WORKLET, _engine

pytestmark = pytest.mark.skipif(
    shutil.which("node") is None, reason="node runs the worklet's own code"
)

GATE = 0.5


def _live(tmp, patches: list[Patch], vel: float, wasm: bool) -> list[np.ndarray]:
    specs = []
    for i, p in enumerate(patches):
        n = len(_engine(p, "C4", {"vel": vel}, GATE))
        specs.append(
            {
                "freq": note_to_hz("C4"),
                "vel": vel,
                "p": {**p.to_json(), **worklet.voice_tables(), "sampler_live": None},
                "gate": round(GATE * SR),
                "total": n,
                "seeds": [11],
                "out": str(tmp / f"{i}.f32"),
            }
        )
    (tmp / "jobs.json").write_text(json.dumps(specs), encoding="utf-8")
    (tmp / "harness.cjs").write_text(HARNESS, encoding="utf-8")
    (tmp / "tables.bin").write_bytes(voicetables.payload())
    cmd = ["node", str(tmp / "harness.cjs"), str(WORKLET), str(tmp / "jobs.json"),
           str(tmp / "tables.bin"), *([str(WASM)] if wasm else [])]  # fmt: skip
    subprocess.run(cmd, check=True, timeout=120)
    ext = ".wasm" if wasm else ".js"
    out = []
    for s in specs:
        raw = np.fromfile(s["out"] + ext, dtype=np.float32).astype(np.float64)
        out.append(raw.reshape(2, -1).T)
    return out


@pytest.mark.parametrize("wasm", [False, True], ids=["js", "wasm"])
@pytest.mark.parametrize(
    "release, tone, vel", [(0.3, 0.6, 0.7), (0.03, 0.2, 1.0)], ids=["long", "short"]
)
def test_the_key_up_noise_is_the_engines(tmp_path, wasm, release, tone, vel):
    quiet = Patch(release=release)
    noisy = quiet.tweak(rel_noise=1.0, rel_noise_tone=tone)
    want = _engine(noisy, "C4", {"vel": vel}, GATE) - _engine(
        quiet, "C4", {"vel": vel}, GATE
    )
    q, z = _live(tmp_path, [quiet, noisy], vel, wasm)
    got = z - q
    at = round(GATE * SR)
    assert float(np.abs(want[at:]).max()) > 0.02  # there is a burst to hold
    assert np.allclose(got[:at], 0.0, atol=1e-7)  # nothing before the gate
    peak = float(np.abs(want).max())
    assert float(np.abs(got - want).max()) / peak < 1e-4
