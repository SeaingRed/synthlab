"""A note lane as one thing (`studio/lane.py`): every field it holds moves
with its notes, whatever moves them."""

from __future__ import annotations

from dataclasses import fields, replace

import pytest

from synthlab.studio import lane as ln
from synthlab.studio import meterops, song_bridge, songops
from synthlab.studio import song_model as sm
from synthlab.studio.routes import patch as patch_routes
from synthlab.studio.state import Arrangement, StudioState
from synthlab.studio.state.model import (
    is_follower,
    lane_fields,
    loop_window,
    materialise,
    regrid_lane,
)

FEEL = [0.1, -0.25, 0.8]


def lane_at(step: int, pitch: str = "C4", length: int = 1) -> dict:
    """One note at `step` with every per-step and per-note field set."""
    return {
        "cells": [[pitch, step + i] for i in range(length)],
        "cuts": [[pitch, step]],
        "velocities": {str(step): 0.5},
        "slides": [step],
        "note_nudge": {str(step): 0.2},
        "note_chance": {str(step): 0.5},
        "note_locks": {str(step): {"cutoff": 900.0}},
        "note_feel": {f"{pitch}.{step}": list(FEEL)},
    }


def placed(src) -> dict:
    get = src.get if isinstance(src, dict) else lambda k: getattr(src, k)
    return {f: get(f) for f in ln.PLACED}


# --- a change of meter --------------------------------------------------------------


def test_a_pattern_in_another_meter_keeps_all_its_notes_carry():
    pat = {"kind": "notes", "bars": 2, "steps_per_bar": 16, **lane_at(16)}
    assert placed(sm.fit_pattern(pat, "3/4")) == lane_at(12)


def test_the_loop_and_its_layers_in_another_meter_keep_all_their_notes_carry():
    arr = replace(Arrangement(), bars=2, steps_per_bar=16, **lane_at(16))
    assert placed(meterops.fit_arrangement(arr, "3/4")) == lane_at(12)
    own = lane_at(16)
    lay = meterops.fit_layer({"cells": own.pop("cells"), "seq": own}, 16, "4/4", "3/4")
    assert {"cells": lay["cells"], **lay["seq"]} == lane_at(12)


def test_a_finer_grid_keeps_a_nudge_and_a_feel_at_their_time():
    """Quarters into 7/8 become eighths: a share of a step doubles."""
    pat = {"kind": "notes", "bars": 1, "steps_per_bar": 4, **lane_at(1)}
    got = sm.fit_pattern(pat, "7/8")
    assert got["cells"] == [["C4", 2], ["C4", 3]]
    assert got["note_nudge"] == {"2": pytest.approx(0.4)}
    assert got["note_feel"] == {"C4.2": pytest.approx([0.2, -0.5, 0.8])}


def test_a_note_cut_by_a_shorter_bar_rings_to_the_cut():
    """Its feel said how it ended at a line that is gone."""
    pat = {"kind": "notes", "bars": 1, "steps_per_bar": 16, **lane_at(8, length=8)}
    got = sm.fit_pattern(pat, "3/4")
    assert got["cells"] == [["C4", s] for s in range(8, 12)]
    assert got["note_feel"] == {"C4.8": [0.1, 0.0, 0.8]}


# --- a longer loop ------------------------------------------------------------------


def test_growing_the_loop_repeats_all_its_notes_carry():
    cur = replace(Arrangement(), bars=1, steps_per_bar=16, **lane_at(4, "C3"))
    new = patch_routes._grow(cur, replace(cur, bars=2), 8)
    again = lane_at(20, "C3")
    for name, was in lane_at(4, "C3").items():
        both = {**was, **again[name]} if isinstance(was, dict) else was + again[name]
        assert getattr(new, name) == both, name


def test_growing_over_hidden_notes_brings_them_back_as_they_were():
    both = ln.merge(lane_at(4, "C3"), lane_at(18, "C3"))
    cur = replace(Arrangement(), bars=1, steps_per_bar=16, **both)
    new = patch_routes._grow(cur, replace(cur, bars=2), 8)
    assert placed(new) == both


def test_a_plain_hidden_note_comes_back_plain():
    """What bar 1's note carries is not put on a note that was there."""
    one = lane_at(0, "C3")
    both = one | {"cells": [["C3", 0], ["C3", 16]]}
    cur = replace(Arrangement(), bars=1, steps_per_bar=16, **both)
    assert placed(patch_routes._grow(cur, replace(cur, bars=2), 8)) == both


def test_a_follower_written_out_under_an_arp_takes_no_note_feel():
    """Its cells are its own octave's; the main lane's feel names others."""
    arr = replace(Arrangement(), arp_mode="up", **lane_at(0, "C3"))
    for octave in (0, -1):
        lay = {"follow": {"octave": octave}, "cells": [], "seq": None}
        assert is_follower(lay)
        assert "note_feel" not in materialise(lay, arr)["seq"]


def test_a_beat_variation_keeps_its_own_velocities(tmp_path):
    state = StudioState(tmp_path)
    a = {"drums": [["kick", 0], ["hat", 2]], "drum_vel": {"0": 0.3, "2": 0.5}}
    state.arrangement = replace(state.arrangement, **a)
    state.gen_done("beat")
    state.beat_variation("B")
    b = {"drums": [["snare", 4]], "drum_vel": {"4": 0.9}}
    state.arrangement = replace(state.arrangement, **b)
    assert not state.gen_again("beat")
    for letter, want in (("A", a), ("B", b)):
        state.beat_variation(letter)
        assert {k: getattr(state.arrangement, k) for k in want} == want
    # an edit of the velocities alone is a hand's edit of a generator's roll
    state.gen_done("beat")
    state.arrangement = replace(state.arrangement, drum_vel={"4": 0.2})
    assert not state.gen_again("beat")


# --- a cut in the song --------------------------------------------------------------


def test_a_window_keeps_the_kit_the_mics_and_the_meter():
    beat = {
        "kind": "drums",
        "bars": 2,
        "steps": 12,
        "meter": "3/4",
        "kit": "naked",
        "mics": {"room": -3.0},
        "drums": [["kick", 12]],
        "drum_vel": {},
    }
    got = songops.window(beat, 1, 1)
    assert got["drums"] == [["kick", 0]]
    assert (got["kit"], got["mics"], got["meter"]) == ("naked", {"room": -3.0}, "3/4")
    notes = {"kind": "notes", "bars": 2, "steps_per_bar": 12, "meter": "3/4"}
    got = songops.window(notes | lane_at(12), 1, 1)
    assert got["meter"] == "3/4"
    assert placed(got) == lane_at(0)


# --- a grid of other steps -----------------------------------------------------------


def test_a_triplet_lane_on_a_straight_grid_keeps_its_nudge_on_its_note():
    pat = {
        "bars": 1,
        "steps_per_bar": 12,
        "arp_mode": "off",
        "arp_octaves": 1,
        **lane_at(6),
    }
    seq = song_bridge.pattern_seq(pat, 16)
    assert list(seq["velocities"]) == list(seq["note_nudge"]) == ["8"]


def test_a_cut_on_a_finer_grid_is_one_cut():
    """It was every fine step of its coarse one: the note came out chopped."""
    pat = {"bars": 1, "steps_per_bar": 8, "arp_mode": "off", "arp_octaves": 1}
    pat |= {"cells": [["C4", 0], ["C4", 1]], "cuts": [["C4", 1]]}
    got = song_bridge.pattern_seq(pat | {"velocities": {}, "slides": []}, 16)
    assert got["cuts"] == [["C4", 2]]


# --- the table itself ---------------------------------------------------------------


def test_every_field_of_the_note_grid_is_declared_as_placed_or_whole():
    """A new `Arrangement` field on the note grid has to say here how it
    moves, and then every transform carries it."""
    assert set(ln.PLACED) == lane_fields("cell")
    assert set(ln.WHOLE) == lane_fields("grid") - {"bars", "steps_per_bar", "swing"}
    assert set(ln.PLACED) <= {f.name for f in fields(Arrangement)}


@pytest.mark.parametrize("name", ln.PLACED)
def test_every_move_carries_every_placed_field(name):
    one, far = lane_at(1), lane_at(17)
    whole = {"bars": 1, "steps_per_bar": 16, **one}
    assert ln.tile(one, 16, 32)[name] == ln.merge(one, far)[name]
    assert ln.repeat(one, 16, 32)[name] == ln.merge(one, far)[name]
    assert ln.crop(far, 16, 32)[name] == one[name]
    assert ln.refit(far, lambda s: s - 16)[name] == one[name]
    assert loop_window(whole, 2)[name] == ln.merge(one, far)[name]
    assert regrid_lane(whole, 32)[name] != one[name]


def test_a_move_gives_a_lane_no_field_it_had_not():
    bare = {"cells": [["C4", 0]], "velocities": {}}
    for got in (ln.tile(bare, 16, 32), ln.repeat(bare, 16, 32), ln.crop(bare, 0, 16)):
        assert set(got) == set(bare)
