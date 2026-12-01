"""Parameter locks on the note grid (locks.py): `Arrangement.note_locks`,
step -> {Patch field: value} — a note starting on a locked step plays its
lane's patch with those fields set, for the whole note.

Held here:

- absent means absent: no lock, no key moves, the field is written
  nowhere, and the audio is the old one to the sample;
- a lock changes its own note and no other, and is exactly a render of
  the patch with the field set; it wins over a drawn curve on its field;
  an arp note takes the lock of the grid step it falls on; a follower
  never takes the main lane's;
- the route sets, clears and refuses (a step with no note), a drag of
  several steps is one post; the pattern tools carry a lock with its note,
  an undo puts it back, each slot keeps its own, a saved loop keeps them
  and a song pattern carries them.

Nobody listened: what a lock does to a sound is the ear's.
"""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pytest
from fastapi.testclient import TestClient

from synthlab.studio import arrange, locks, loops, render, schema, song_bridge
from synthlab.studio.arrange import build_song
from synthlab.studio.render import RenderInputs
from synthlab.studio.schema import arr_dict
from synthlab.studio.server import create_app
from synthlab.studio.state import Arrangement
from synthlab.studio.state.model import render_layer
from synthlab.synth import Patch

P = Patch(name="short", release=0.05)
HX = {"HX-Request": "true"}
# 120 bpm, one bar of 4 steps: A2 on steps 0 and 2 (half a second each)
TWO = Arrangement(bpm=120.0, bars=1, steps_per_bar=4, cells=[["A2", 0], ["A2", 2]])
CUT = {"2": {"cutoff": 300.0}}


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(data_dir=tmp_path)) as c:
        yield c


def _audio(patch, arr, **kw):
    return build_song(patch, arr, **kw).render(normalize=0)


# --- absent means absent ----------------------------------------------------------


def test_with_no_lock_the_field_is_written_nowhere_and_no_key_moves():
    assert "note_locks" not in arr_dict(TWO)
    conformed = schema.conform(arr_dict(TWO), schema.nodes().ARRANGEMENT)
    assert "note_locks" not in conformed
    plain = RenderInputs(patch=P, arr=TWO, parts=("synth",))
    (job,) = render._stem_jobs(plain)
    assert "note_locks" not in job.payload
    locked = RenderInputs(patch=P, arr=replace(TWO, note_locks=CUT), parts=("synth",))
    assert locked.key() != plain.key()
    assert render._stem_jobs(locked)[0].payload["note_locks"] == CUT
    # the beat alone never reads them
    drums = replace(TWO, drums=[["kick", 0]])
    a = RenderInputs(patch=P, arr=drums, parts=("drums",)).key()
    b = RenderInputs(patch=P, arr=replace(drums, note_locks=CUT), parts=("drums",))
    assert a == b.key()
    assert np.array_equal(_audio(P, TWO), _audio(P, replace(TWO, note_locks={})))


def test_the_schema_keeps_a_lock_in_range_on_a_note():
    node = schema.nodes().ARRANGEMENT
    raw = arr_dict(TWO) | {
        "note_locks": {
            "0": {"cutoff": 1e9, "bogus": 1.0, "decay": "x"},
            "1": {"cutoff": 500.0},  # no note on step 1
            "2": {"release": -4},
        }
    }
    got = schema.conform(raw, node)["note_locks"]
    lo, hi = locks.RANGES["release"]
    assert got == {"0": {"cutoff": locks.RANGES["cutoff"][1]}, "2": {"release": lo}}
    assert hi > lo


# --- what a lock plays ------------------------------------------------------------


def test_a_lock_changes_its_own_note_and_is_the_patch_with_the_field_set():
    a = _audio(P, TWO)
    b = _audio(P, replace(TWO, note_locks=CUT))
    half = int(1.0 * 44100)  # step 2 starts at 1 s
    assert np.array_equal(a[:half], b[:half])
    assert not np.allclose(a[half:], b[half:])
    # the locked note is the note of a patch with the field set
    only = replace(TWO, cells=[["A2", 2]])
    want = _audio(P.tweak(cutoff=300.0), only)
    got = _audio(P, replace(only, note_locks=CUT))
    assert np.allclose(got, want, atol=1e-6)


def test_a_lock_wins_over_a_curve_on_its_field():
    curves = {"cutoff": [[0.0, 1.0], [1.0, 1.0]]}
    only = replace(TWO, cells=[["A2", 2]], note_locks=CUT)
    got = _audio(P, only, curves=curves)
    want = _audio(P.tweak(cutoff=300.0), replace(only, note_locks={}))
    assert np.allclose(got, want, atol=1e-6)


def test_a_release_lock_sets_how_long_the_note_rings():
    long = {"2": {"release": 1.5}}
    a = _audio(P, replace(TWO, cells=[["A2", 2]]))
    b = _audio(P, replace(TWO, cells=[["A2", 2]], note_locks=long))
    assert len(b) > len(a)


def test_an_arp_note_takes_its_grid_steps_lock_and_a_follower_none():
    arp = replace(TWO, cells=[["A2", 0], ["C3", 0]], arp_mode="up", note_locks={})
    lane = arrange._lane_timeline({"A2": [0], "C3": [0]}, arp, 1.0)
    assert all(len(ev) == 5 for ev in lane)
    locked = replace(arp, cells=[*arp.cells, ["A2", 2]], note_locks=CUT)
    lane = arrange._lane_timeline({"A2": [0, 2], "C3": [0]}, locked, 1.0)
    assert [len(ev) for ev in lane] == [5, 5, 6, 5]
    follower = {"patch": P.to_json(), "cells": [], "follow": {"octave": 1}}
    assert "note_locks" not in arrange.follow_layer(
        follower, replace(TWO, note_locks=CUT)
    )


# --- the route and the edits ------------------------------------------------------


def _lock(client, **data):
    return client.post("/fragment/locks", data=data, headers=HX)


def test_the_route_sets_clears_and_refuses(client):
    s = client.app.state.studio
    s.arrangement = replace(TWO, steps_per_bar=4)
    assert _lock(client, step="2", field="cutoff", x="0").status_code == 200
    assert s.arrangement.note_locks == {"2": {"cutoff": locks.RANGES["cutoff"][0]}}
    # a drag across the lane: one post, every step it crossed
    _lock(client, step="0,2", field="decay", x="1,0")
    lo, hi = locks.RANGES["decay"]
    assert s.arrangement.note_locks["0"] == {"decay": hi}
    assert s.arrangement.note_locks["2"]["decay"] == lo
    # no note on step 1: refused with a word, nothing moved
    before = s.arrangement.note_locks
    r = _lock(client, step="1", field="cutoff", x="0.5")
    assert r.status_code == 422 and "note" in r.text
    assert s.arrangement.note_locks == before
    for bad in (
        {"step": "x", "field": "cutoff", "x": "0.5"},
        {"step": "0", "field": "nope", "x": "0.5"},
        {"step": "0", "field": "cutoff", "x": "2"},
        {"step": "0,2", "field": "cutoff", "x": "0.5"},
    ):
        assert _lock(client, **bad).status_code == 422
    _lock(client, step="2", field="decay", clear="1")
    assert s.arrangement.note_locks["2"] == {"cutoff": locks.RANGES["cutoff"][0]}
    _lock(client, step="0,2", clear="1")  # every lock on the steps
    assert s.arrangement.note_locks == {} and "note_locks" not in arr_dict(
        s.arrangement
    )


def test_a_shift_carries_a_lock_with_its_note_and_undo_puts_it_back(client):
    s = client.app.state.studio
    s.arrangement = replace(TWO, steps_per_bar=4, note_locks=CUT)
    s.grid_span = 3
    r = client.post(
        "/fragment/pattern/notes/shift_right", data={"span": "3"}, headers=HX
    )
    assert r.status_code == 200 and s.arrangement.note_locks == {"3": CUT["2"]}
    client.post("/fragment/pattern/undo", headers=HX)
    assert s.arrangement.note_locks == CUT


def test_a_note_drawn_off_takes_its_lock_with_it(client):
    s = client.app.state.studio
    s.arrangement = replace(TWO, note_locks=CUT)
    form = {"bars": "1", "steps": "4", "span": "1", "cell.A2.0": "on"}
    client.post("/fragment/arrangement", data=form, headers=HX)
    assert ["A2", 2] not in s.arrangement.cells and s.arrangement.note_locks == {}


def test_each_slot_keeps_its_own_locks_and_renders_them(client):
    s = client.app.state.studio
    s.arrangement = replace(TWO, note_locks=CUT)
    s.select_layer(1)
    assert s.layers[0]["seq"]["note_locks"] == CUT
    s.arrangement = replace(s.arrangement, cells=[["A3", 0]], note_locks={})
    s.select_layer(0)
    assert s.arrangement.note_locks == CUT
    assert "note_locks" not in s.layers[1]["seq"]
    s.select_layer(1)
    s.arrangement = replace(s.arrangement, note_locks={"0": {"cutoff": 500.0}})
    s.select_layer(0)
    assert render_layer(s.layers[1], s.arrangement)["note_locks"] == {
        "0": {"cutoff": 500.0}
    }


def test_a_saved_loop_and_a_song_pattern_keep_the_locks(client):
    d = client.app.state.studio.data_dir
    kept = loops.save(d, "locked", replace(TWO, note_locks=CUT), None)
    plain = loops.save(d, "plain", TWO, None)
    assert loops.load(d, kept)["lane"]["note_locks"] == CUT
    assert loops.load(d, plain)["lane"]["note_locks"] == {}
    raw = (d / "loops" / f"{plain}.json").read_text(encoding="utf-8")
    assert "note_locks" not in raw
    data = song_bridge.note_data(arr_dict(replace(TWO, note_locks=CUT)), TWO.cells)
    assert data["note_locks"] == CUT


def test_perform_draws_the_lane_with_its_fields(client):
    s = client.app.state.studio
    s.arrangement = replace(s.arrangement, note_locks={})
    page = client.get("/view/perform").text
    assert 'class="velrow lockrow"' in page and 'class="rowlabel lock-field"' in page
    assert 'data-roll-lane="lock"' in page
    # nothing in it is named: the grid's form never carries a lock
    row = page[page.index('class="velrow lockrow"') :]
    row = row[: row.index("</div>\n")]
    assert " name=" not in row
