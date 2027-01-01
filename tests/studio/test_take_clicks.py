"""A take's count-in and metronome in its section's own meter and tempo,
run under node from click.js's own code: `synthlab.clicks.clicksIn` gives
the click times of a grid [the time of bar 1, a beat (s), a bar's clicks,
a bar in beats, a ramp's bar lines], which the metronome, songrec.js's
count-in and songtake.js's ticks all read. Nobody has listened."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from synthlab.studio import meter, schema
from synthlab.studio import song_model as sm

from .test_song_routes import song_dict

STATIC = Path("synthlab/studio/static")
HARNESS = """
globalThis.window = { synthlab: {} };
const fs = require("fs");
// eval, deliberately: click.js is a classic script; with no `document` it
// publishes its arithmetic and wires nothing
eval(fs.readFileSync(process.argv[2], "utf8"));
const [grid, from, to] = JSON.parse(process.argv[3]);
const C = window.synthlab.clicks;
const four = [10, 0.5, ...C.FOUR, null];
process.stdout.write(JSON.stringify(C.clicksIn(grid || four, from, to)));
"""


def clicks(tmp_path, grid, start, end):
    if shutil.which("node") is None:
        pytest.skip("node is needed to run click.js's own code")
    (tmp_path / "h.js").write_text(HARNESS, encoding="utf-8")
    args = [str(tmp_path / "h.js"), str(STATIC / "click.js")]
    out = subprocess.run(
        ["node", *args, json.dumps([grid, start, end])],
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )
    return json.loads(out.stdout)


def _grid(**own) -> tuple[list, meter.Clock]:
    """The Verse's grid as songrec.js builds it from the plan, bar 1 at 10 s."""
    from synthlab.studio.service import StudioService

    d = song_dict()
    d["sections"][1] |= own
    song = schema.conform(d, schema.nodes().SONG)
    sec = song["sections"][1]
    clock = sm.section_clock(song, sec)
    p = StudioService._plan_clock(song, sec, clock, sec["bars"])
    starts = [x / 44100 for x in p["bar_starts"]] if "bar_starts" in p else None
    return [10.0, 60 / p["bpm"], p["clicks"], p["bar_beats"], starts], clock


def test_four_four_is_the_bar_line_and_three_ticks(tmp_path):
    got = clicks(tmp_path, None, 10.0, 12.4)
    assert got == [[10, 2], [10.5, 0], [11, 0], [11.5, 0], [12, 2]]


def test_six_eight_clicks_its_eighths_at_the_sections_tempo(tmp_path):
    grid, clock = _grid(meter="6/8", bpm=100.0)
    got = clicks(tmp_path, grid, 10.0, 10.0 + clock.seconds(1) + 0.01)
    assert [lvl for _t, lvl in got] == [2, 0, 0, 1, 0, 0, 2]
    assert [t for t, _l in got] == pytest.approx([10 + 0.3 * k for k in range(7)])


def test_a_ramps_bar_lines_are_its_own_and_come_round_again(tmp_path):
    grid, clock = _grid(ramp=60.0)
    once = clock.seconds(2)
    got = clicks(tmp_path, grid, 10.0, 10.0 + 2 * once + 0.01)
    bars = [t - 10 for t, lvl in got if lvl == 2]
    want = [0, clock.seconds(1), once, once + clock.seconds(1), 2 * once]
    assert bars == pytest.approx(want, abs=1e-4)


def test_the_take_scripts_read_the_sections_clicks():
    rec = (STATIC / "songrec.js").read_text(encoding="utf-8")
    take = (STATIC / "songtake.js").read_text(encoding="utf-8")
    assert "s.clicks ? [s.clicks, s.bar_beats]" in rec and "bar / 4" not in rec
    assert "clicksIn(take.grid" in take and "bar / 4" not in take
