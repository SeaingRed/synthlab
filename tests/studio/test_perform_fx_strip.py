"""The Perform FX strip on the Synths page (static/pfx.js,
fragments/pfx.html; docs synths.md, "Perform FX"): six hold pads on the whole
output, after the volume, where the looper's loops come in. So everything
heard bends, and nothing the strip does is recorded: the looper records
the master, before it.

The pure half (`window.synthlab.pfxPlan`) runs here under node from the
browser's own file, as jam.js's schedule does. What this cannot hold is
how the strip sounds: nobody has listened.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC = Path("synthlab/studio/static")
PFX = STATIC / "pfx.js"
AUDIO = (STATIC / "audio.js").read_text(encoding="utf-8")

HARNESS = """
globalThis.window = { synthlab: {} };
const fs = require("fs");
// pfx.js is a classic script: with no `document` it publishes its pure
// plan and wires nothing
eval(fs.readFileSync(process.argv[2], "utf8"));
const P = window.synthlab.pfxPlan;
const calls = JSON.parse(fs.readFileSync(process.argv[3], "utf8"));
const flat = (r) => (r instanceof Float32Array ? Array.from(r) : r);
const out = calls.map(([op, ...args]) => flat(P[op](...args)));
process.stdout.write(JSON.stringify(out));
"""

needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node runs pfx.js")


def run(calls, tmp_path):
    (tmp_path / "harness.js").write_text(HARNESS, encoding="utf-8")
    (tmp_path / "calls.json").write_text(json.dumps(calls), encoding="utf-8")
    out = subprocess.run(
        ["node", str(tmp_path / "harness.js"), str(PFX), str(tmp_path / "calls.json")],
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )
    return json.loads(out.stdout)


# ---- where it sits ----------------------------------------------------------
def test_the_strip_goes_in_after_the_volume_never_before_the_looper_records():
    assert "insertFx:" in AUDIO  # audio.js's one insert point
    insert = AUDIO.split("insertFx:")[1].split("\n")[0]
    assert "out.disconnect(limiter)" in insert and "out.connect(" in insert
    assert "connect(limiter)" in insert
    js = PFX.read_text(encoding="utf-8")
    assert "S.insertFx" in js
    assert "getMaster" not in js  # it never touches the mix the looper records


def test_the_strip_is_a_module_after_the_looper_on_the_synths_page(tmp_path):
    from fastapi.testclient import TestClient

    from synthlab.studio.server import create_app

    page = TestClient(create_app(data_dir=tmp_path)).get("/view/editor").text
    assert page.index('id="looper"') < page.index('id="pfx"')
    strip = page.split('id="pfx"')[1].split("</section>")[0]
    assert 'data-module="synths.pfx"' in page
    for fx in ("lp", "hp", "echo", "wash", "stutter", "tape"):
        assert f'data-pfx="{fx}"' in strip
    assert strip.count("data-cmd=") == 6  # each pad latches from the palette


# ---- the plan ---------------------------------------------------------------
@needs_node
def test_a_stutter_starts_on_the_next_sixteenth_of_the_clock(tmp_path):
    clock = {"t0": 10.0, "beat": 0.5}  # 120 bpm: a 16th is 0.125 s
    got = run(
        [
            ["grid", 10.30, clock, 0.25, 0.01],  # next 16th after 10.31
            ["grid", 10.374, clock, 0.25, 0.01],  # 10.384 -> 10.5
            ["grid", 9.0, clock, 0.25, 0.01],  # before the clock's start: its start
            ["grid", 3.0, None, 0.25, 0.01],  # free: now plus the lead
        ],
        tmp_path,
    )
    assert got[0] == pytest.approx(10.375)
    assert got[1] == pytest.approx(10.5)
    assert got[2] == pytest.approx(10.0)
    assert got[3] == pytest.approx(3.01)


@needs_node
def test_the_echo_is_a_dotted_eighth_and_the_tape_stop_a_beat(tmp_path):
    got = run(
        [["echoTime", 0.5], ["tapeTime", 0.5], ["tapeTime", 0.2], ["tapeTime", 3.0]],
        tmp_path,
    )
    assert got[0] == pytest.approx(0.375)
    assert got[1] == pytest.approx(0.5)
    assert got[2] == pytest.approx(0.4)  # held to 0.4-1.5 s
    assert got[3] == pytest.approx(1.5)


@needs_node
def test_the_tape_stop_curve_slows_the_speed_to_zero_in_a_straight_line(tmp_path):
    # a delay d(t) = t^2 / 2T reads at speed 1 - d'(t) = 1 - t / T
    (d,) = run([["tapeCurve", 1.0, 65]], tmp_path)
    assert len(d) == 65
    assert d[0] == pytest.approx(0.0)
    assert d[-1] == pytest.approx(0.5)  # T / 2
    step = 1.0 / 64
    speeds = [1 - (d[i + 1] - d[i]) / step for i in range(64)]
    assert speeds[0] == pytest.approx(1 - 0.5 / 64, abs=1e-6)
    assert all(a > b for a, b in zip(speeds, speeds[1:], strict=False))
    assert speeds[-1] == pytest.approx(0.5 / 64, abs=1e-6)


@needs_node
def test_the_sweeps_close_down_and_open_up(tmp_path):
    lp, hp = run([["sweep", "lp"], ["sweep", "hp"]], tmp_path)
    assert lp[0] > lp[1]  # the low-pass falls from open
    assert hp[0] < hp[1]  # the high-pass rises from shut
    assert lp[0] >= 16000 and hp[0] <= 40
