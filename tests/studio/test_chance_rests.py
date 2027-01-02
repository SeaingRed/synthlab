"""What chance rests, as the grids show it (`studio/rests.py`,
`static/rests.js`): the page's answer is held to the schedule the render
plays, never to a roll of its own."""

from __future__ import annotations

import html
import json
import re
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from synthlab.studio import rests, schema
from synthlab.studio import song_model as sm
from synthlab.studio.arrange import drum_hits, note_schedule
from synthlab.studio.render import LOOP_CAP_SECONDS, RenderInputs
from synthlab.studio.server import create_app
from synthlab.studio.state import Arrangement
from synthlab.synth import Patch

NOTES = [["A2", 0], ["C3", 0], ["A2", 4], ["A2", 5], ["E3", 8], ["G3", 12]]
CHANCE = {str(s): 0.5 for s in (0, 4, 8, 12)}


def _arr(**more) -> Arrangement:
    return Arrangement(
        bars=1, steps_per_bar=16, cells=NOTES, note_chance=CHANCE, **more
    )


def _inp(arr) -> RenderInputs:
    return RenderInputs(patch=Patch(), arr=arr)


def _shown(text: str) -> dict:
    raw = re.search(r'id="chance-rests"[^>]*data-rests="([^"]*)"', text)
    return json.loads(html.unescape(raw.group(1)))


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(data_dir=tmp_path)) as c:
        yield c


def test_nothing_rests_while_nothing_has_a_chance():
    arr = Arrangement(cells=NOTES, drums=[["kick", 0]])
    assert rests.of_loop(_inp(arr), LOOP_CAP_SECONDS) == {}


def test_the_loops_rests_are_what_the_render_leaves_out():
    """Turn by turn, a note shown sounding is scheduled and one shown
    resting is not, over the very inputs ▶ renders."""
    inp = _inp(_arr(drum_bars=2, drums=[["kick", 0]]))
    got = rests.of_loop(inp, LOOP_CAP_SECONDS)["notes"]
    flat = sm.loop_passes(inp, LOOP_CAP_SECONDS)
    assert got["turns"] == flat.arr.bars == 8  # a 1-bar grid, a 2-bar loop, 4 passes
    lane = note_schedule(flat.arr, breaks=flat.breaks)[0]
    played = {(p, round(at * 4)) for at, _d, p, *_ in lane}
    starts = [("A2", 0), ("C3", 0), ("A2", 4), ("E3", 8), ("G3", 12)]
    for turn in range(8):
        for p, s in starts:
            mask = got["rests"].get(f"cell.{p}.{s}", "0" * 8)
            assert (mask[turn] == "1") != ((p, turn * 16 + s) in played), (turn, p, s)
    # a held note is hatched, and rests, along its whole length
    assert got["odds"]["cell.A2.5"] == 50
    assert got["rests"].get("cell.A2.5") == got["rests"].get("cell.A2.4")
    assert any("1" in m for m in got["rests"].values())


def test_a_beats_rests_are_the_schedules_and_a_rows_chance_is_said():
    arr = Arrangement(
        bars=1,
        drum_bars=1,
        drums=[["kick", s] for s in range(0, 16, 2)] + [["hat", s] for s in range(16)],
        drum_hits={f"kick.{s}": {"p": 0.5} for s in range(0, 16, 2)},
        drum_mix={"hat": {"prob": 0.4}},
    )
    inp = _inp(arr)
    got = rests.of_loop(inp, LOOP_CAP_SECONDS)["drums"]
    flat = sm.loop_passes(inp, LOOP_CAP_SECONDS)
    played = {(v, round(h[0] * 4)) for v, hits in drum_hits(flat.arr) for h in hits}
    assert got["turns"] == 4 and got["rows"] == {"hat": 40}
    for v, s in arr.drums:
        mask = got["rests"].get(f"drum.{v}.{s}", "0000")
        for turn in range(4):
            assert (mask[turn] == "1") != ((v, turn * 16 + s) in played), (turn, v, s)


@pytest.mark.parametrize("mode", ["up", "pattern"])
def test_an_arps_rest_is_its_steps(mode):
    """Under an arp the chance is the step's: every cell on it is shown."""
    arr = replace(_arr(), arp_mode=mode, note_chance={"0": 0.0})
    got = rests.of_loop(_inp(arr), LOOP_CAP_SECONDS)["notes"]
    assert set(got["rests"]) == {"cell.A2.0", "cell.C3.0"}
    assert all(set(m) == {"1"} for m in got["rests"].values())


def test_an_edit_of_the_grid_brings_them_and_the_grid_stays(client):
    s = client.app.state.studio
    s.arrangement = _arr()
    at = {"HX-Request": "true", "HX-Current-URL": "http://testserver/view/perform"}
    page = client.get("/view/perform").text
    assert _shown(page)["notes"]["odds"]["cell.A2.0"] == 50
    form = {"bars": "1", "steps": "16", "span": "4", "nchance.0": "0"}
    form |= {f"cell.{p}.{n}": "on" for p, n in NOTES}
    r = client.post("/fragment/arrangement", data=form, headers=at)
    assert r.status_code == 200
    shown = _shown(r.text)["notes"]
    assert set(shown["rests"]["cell.A2.0"]) == {"1"}
    assert 'id="transport"' not in r.text


def test_a_song_patterns_rests_follow_the_sections_repeats():
    """Each repeat of a section rolls afresh, on the section's own grid: a
    track on a coarser one is read back onto its pattern's steps."""
    song = schema.conform({}, schema.nodes().SONG)
    lead = sm.add_track(song, "synth", "Lead", patch=Patch().to_json())
    bass = sm.add_track(song, "synth", "Bass", patch=Patch().to_json())
    riff = sm.add_pattern(
        song,
        "notes",
        "Riff",
        {"bars": 1, "steps_per_bar": 16, "cells": NOTES, "note_chance": CHANCE},
    )
    low = sm.add_pattern(
        song,
        "notes",
        "Low",
        {
            "bars": 1,
            "steps_per_bar": 8,
            "cells": [["A1", 0], ["A1", 3], ["E2", 6]],
            "note_chance": {"0": 0.5, "3": 0.5, "6": 0.5},
        },
    )
    sid = sm.add_section(song, "Verse", 2)
    sec = song["sections"][0]
    sec["repeats"] = 3
    sm.set_cell(song, sid, lead, riff)
    sm.set_cell(song, sid, bass, low)
    parts = sm.section_arrangement(song, sec)
    for i, (tid, pid, steps) in enumerate([(lead, riff, 16), (bass, low, 8)]):
        p = song["patterns"][pid]
        track = next(t for t in song["tracks"] if t["id"] == tid)
        got = rests.of_pattern(song, p, sec, track)["notes"]
        assert (got["turns"], got["per"]) == (6, 2)
        on = {(q, n) for q, n in p["cells"]}
        starts = [(q, n) for q, n in p["cells"] if (q, n - 1) not in on]
        for j in range(3):
            one = sm.repass(parts, j)
            lane = note_schedule(one.arr, one.layers, breaks=one.breaks, arp=one.arp)[i]
            played = {(q, round(at * steps / 4)) for at, _d, q, *_ in lane}
            for r in range(2):
                for q, n in starts:
                    mask = got["rests"].get(f"cell.{q}.{n}", "0" * 6)
                    sounds = (q, r * steps + n) in played
                    assert (mask[j * 2 + r] == "1") != sounds, (i, j, r, q, n)
        # from the pool: its first time through, no section asked
        pool = rests.of_pattern(song, p)["notes"]
        assert pool["turns"] == 1 and pool["odds"] == got["odds"]


def test_the_open_pattern_on_the_song_page_has_its_rests(client):
    s = client.app.state.studio
    pid = sm.add_pattern(
        s.song, "notes", "Riff", {"bars": 1, "cells": NOTES, "note_chance": {"0": 0.0}}
    )
    assert _shown(client.get("/view/song").text) == {}
    at = {"HX-Request": "true", "HX-Current-URL": "http://testserver/view/song"}
    r = client.post("/song/drawer", data={"pattern_id": pid}, headers=at)
    assert set(_shown(r.text)["notes"]["odds"]) >= {"cell.A2.0", "cell.C3.0"}
