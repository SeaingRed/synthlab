"""Every part of a note edited by hand: its own timing, let-go and level (the
roll's `feel` tool, on a song pattern and on the working loop), and a song
pattern's chance and lock lanes in the drawer."""

from __future__ import annotations

import json

import pytest

from synthlab.studio import patternops as po
from tests.studio.test_song_routes import client, post, refused, song  # noqa: F401

ROWS = ["C2", "A1"]


def _lane(**own) -> dict:
    cells = [["A1", 0], ["A1", 1], ["C2", 0], ["A1", 4]]
    lane = {"bars": 1, "steps_per_bar": 16, "cells": cells, "cuts": []}
    return {**lane, "velocities": {}, "slides": [], **own}


def _feel(lane, **args) -> dict:
    out, _note, _sel = po.roll_tool("feel", lane, rows=ROWS, ladder=ROWS, args=args)
    return out["note_feel"]


def test_a_part_left_out_keeps_what_the_note_plays():
    # a grid note: from its step's nudge to the grid's gate (90 % of its run)
    lane = _lane(note_nudge={"0": 0.1})
    assert _feel(lane, sel="n:A1@0", level="50") == {"A1.0": [0.1, -0.1, 0.5]}
    # one that has its own keeps the rest of it; its neighbour is untouched
    lane = _lane(note_feel={"A1.0": [0.2, -0.3, 0.7], "C2.0": [0.0, 0.0, 1.0]})
    got = _feel(lane, sel="n:A1@0", start="-25")
    assert got == {"A1.0": [-0.25, -0.3, 0.7], "C2.0": [0.0, 0.0, 1.0]}
    # every selected note, each value held to its range
    got = _feel(_lane(), sel="n:A1@0,A1@4", end="900")
    assert {k: v[1] for k, v in got.items()} == {"A1.0": 0.5, "A1.4": 0.5}


@pytest.mark.parametrize(
    "args", [{"start": "x"}, {"end": "nan"}, {"level": "0"}, {"sel": "", "start": "1"}]
)
def test_a_bad_feel_is_refused(args):
    with pytest.raises(po.ToolRefused):
        _feel(_lane(), **{"sel": "n:A1@0", **args})


def _p1(client) -> dict:  # noqa: F811
    return song(client)["patterns"]["p1"]


def test_a_song_patterns_notes_take_a_feel_and_the_drawer_shows_it(client):  # noqa: F811
    pitch, step = _p1(client)["cells"][0]
    sel = {"sel": f"n:{pitch}@{step}"}
    r = post(
        client, "/song/pattern/p1/tool/feel", {**sel, "start": "20", "level": "60"}
    )
    assert r.status_code == 200, r.text[:300]
    s, _e, level = _p1(client)["note_feel"][f"{pitch}.{step}"]
    assert (s, level) == (0.2, 0.6)
    post(client, "/song/drawer", {"section_id": "s1", "track_id": "t1"})
    html = client.get("/view/song").text
    assert 'data-feel="0.2,' in html and 'data-note-feel="start"' in html


def test_the_drawer_has_the_chance_and_lock_lanes(client):  # noqa: F811
    p = _p1(client)
    pitch, step = p["cells"][0]
    grid = {"bars": str(p["bars"]), "steps": str(p["steps_per_bar"])}
    grid |= {f"cell.{c[0]}.{c[1]}": "on" for c in p["cells"]}
    r = post(client, "/song/pattern/p1/grid", {**grid, f"nchance.{step}": "0.5"})
    assert r.status_code == 200
    assert _p1(client)["note_chance"] == {str(step): 0.5}
    # a post without the lane leaves it; every step back at 100 % drops it
    post(client, "/song/pattern/p1/grid", grid)
    assert _p1(client)["note_chance"] == {str(step): 0.5}
    lock = {"step": str(step), "field": "cutoff", "x": "0.5"}
    assert post(client, "/song/pattern/p1/locks", lock).status_code == 200
    assert set(_p1(client)["note_locks"]) == {str(step)}
    post(client, "/song/drawer", {"section_id": "s1", "track_id": "t1"})
    html = client.get("/view/song").text
    assert 'data-post="/song/pattern/p1/locks"' in html
    assert f'name="nchance.{step}" value="0.5"' in html
    post(client, "/song/pattern/p1/grid", {**grid, f"nchance.{step}": "1"})
    assert "note_chance" not in _p1(client)
    post(client, "/song/pattern/p1/locks", {"step": str(step), "clear": "1"})
    assert "note_locks" not in _p1(client)


@pytest.mark.parametrize(
    "data",
    [
        {"step": "x", "field": "cutoff", "x": "0.5"},
        {"step": "0", "field": "osc1", "x": "0.5"},
        {"step": "0", "field": "cutoff", "x": "nan"},
        {"step": "15", "field": "cutoff", "x": "0.5"},
    ],
)
def test_a_hostile_lock_changes_nothing(client, data):  # noqa: F811
    before = json.dumps(song(client), sort_keys=True)
    refused(post(client, "/song/pattern/p1/locks", data), "lock")
    assert json.dumps(song(client), sort_keys=True) == before
