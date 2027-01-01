"""The live mixer's levels are the render's, run under node from songlive.js.

While the song plays live, the browser mixes the tracks (`S.songMix.gains`);
the export mixes them in Python. Same faders in, same levels out.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from synthlab.effects import _pan_gains
from synthlab.studio.song_model import audible

LIVE = Path("synthlab/studio/static/songlive.js")
HARNESS = """
globalThis.window = { synthlab: {} };
const fs = require("fs");
// eval, deliberately: a classic script; with no `document` it publishes its
// pure half and wires nothing
eval(fs.readFileSync(process.argv[2], "utf8"));
const [tracks, returns] = JSON.parse(process.argv[3]);
process.stdout.write(JSON.stringify(window.synthlab.songMix.gains(tracks, returns)));
"""

pytestmark = pytest.mark.skipif(
    shutil.which("node") is None, reason="node is needed to run songlive.js's own code"
)


def _track(tid, **kw):
    return {"id": tid, "gain": 1.0, "pan": 0.0, "mute": False, "solo": False,
            "sends": {}, **kw}  # fmt: skip


def _gains(tmp_path, tracks, returns=()):
    harness = tmp_path / "harness.cjs"
    harness.write_text(HARNESS, encoding="utf-8")
    spec = json.dumps([tracks, [{"id": r} for r in returns]])
    out = subprocess.run(
        ["node", str(harness), str(LIVE), spec],
        capture_output=True, text=True, check=True, timeout=30,
    )  # fmt: skip
    return json.loads(out.stdout)


def test_the_pan_is_the_renders_law(tmp_path):
    places = [-1.5, -1.0, -0.3, 0.0, 0.25, 1.0, 4.0]
    got = _gains(tmp_path, [_track(f"t{i}", pan=p) for i, p in enumerate(places)])
    for p, g in zip(places, got, strict=True):
        assert (g["l"], g["r"]) == pytest.approx(_pan_gains(p), abs=1e-12)


@pytest.mark.parametrize("solo", [(), ("a",), ("b",), ("a", "b"), ("c",)])
@pytest.mark.parametrize("mute", [(), ("a",), ("a", "c")])
def test_a_track_sounds_when_the_render_says_it_does(tmp_path, solo, mute):
    tracks = [_track(t, solo=t in solo, mute=t in mute) for t in "abc"]
    want = [float(audible({"tracks": tracks}, t)) for t in tracks]
    assert [g["out"] for g in _gains(tmp_path, tracks)] == want


def test_the_fader_and_the_sends_are_the_strips(tmp_path):
    (g,) = _gains(tmp_path, [_track("a", gain=0.4, sends={"r1": 0.3})], ("r1", "r2"))
    assert g["fader"] == 0.4
    assert g["sends"] == [["r1", 0.3], ["r2", 0]]  # never turned up: shut
