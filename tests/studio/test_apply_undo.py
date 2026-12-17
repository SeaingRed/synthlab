"""Applying a sound or a kit is ONE undo step that puts back everything the
press replaced: a sound's load (`StudioState.sound_step`: the patch, the
other lanes, the main lane's FX, the curves, the master chain, the knobs —
Ctrl+Z on Synths) and a genre kit (`StudioState.apply_kit`: the beat and
the kit's voices and levels together — Ctrl+Z on Perform and the Kit
page). A route marked `@pattern_edit` whose handler pushed a step of its
own is that step alone."""

from __future__ import annotations

import copy
from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from synthlab.studio.drumfactory import DRUM_KITS, kit_fields
from synthlab.studio.factory import FACTORY
from synthlab.studio.recipes import cards
from synthlab.studio.server import create_app
from synthlab.studio.state.model import _patch_to_json

PLAIN = FACTORY[3]["name"]


def _hx(view: str) -> dict:
    return {"HX-Request": "true", "HX-Current-URL": f"http://testserver/view/{view}"}


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    return TestClient(create_app(data_dir=tmp_path))


def _busy(s) -> None:
    """A second lane, a master chain, a quiet edited lane, a curve."""
    s.add_layer(replace(s.patch, name="Second", cutoff=900.0), select=False)
    s.fx_master = [{"kind": "vinyl", "params": {}}]
    s.layers[s.active_layer]["gain"] = 0.5
    s.curves["cutoff"] = [[0.0, 0.2], [1.0, 0.8]]


def _sound(s) -> dict:
    """The sound as Ctrl+Z on Synths should give it back."""
    return {
        "patch": _patch_to_json(s.patch),
        "layers": copy.deepcopy(s.layers),
        "fx_master": copy.deepcopy(s.fx_master),
        "curves": copy.deepcopy(s.curves),
        "macros": copy.deepcopy(s.macros),
        "main": s.main_layer,
    }


def _kit(s) -> tuple:
    a = s.arrangement
    return (a.drums, a.drum_vel, a.drum_params, a.drum_mix, a.drum_samples)


# --- a sound -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("route", "how", "match"),
    [
        ("factory", "whole", True),
        ("recipe", "whole", True),
        ("recipe", "", False),
        ("factory", "layer", False),
    ],
)
def test_ctrl_z_after_use_puts_the_whole_sound_back(client, route, how, match):
    s = client.app.state.studio
    _busy(s)
    was = _sound(s)
    name = PLAIN if route == "factory" else cards()[0]["name"]
    data = {"name": name, "as": how} | ({"match": "1"} if match else {})
    r = client.post(f"/fragment/{route}/load", data=data, headers=_hx("library"))
    assert r.status_code == 200 and s.patch.name == name
    assert _sound(s) != was
    undo = client.post("/fragment/undo", headers=_hx("editor"))
    assert undo.status_code == 200
    assert _sound(s) == was
    # one step: nothing of the load is left to undo
    assert client.post("/fragment/undo", headers=_hx("editor")).status_code == 204


def test_a_load_is_one_step_and_a_load_inside_a_press_joins_it(client):
    s = client.app.state.studio
    _busy(s)
    n = len(s._history)
    s.load_sound(replace(s.patch, name="A", cutoff=300.0), label="A")
    assert len(s._history) == n + 1
    # a press that loads and empties the rack (a resample): one step for both
    was = _sound(s)
    with s.sound_step():
        s.load_sound(replace(s.patch, name="B", cutoff=500.0), label="B")
        s.fx_chain("layer")[:] = []
    assert len(s._history) == n + 2
    assert s.pop_history() and _sound(s) == was


def test_a_press_that_moves_nothing_is_no_step(client):
    s = client.app.state.studio
    n = len(s._history)
    with s.sound_step():
        pass
    assert len(s._history) == n


def test_a_press_that_raises_is_no_step_and_the_next_load_is_one(client):
    s = client.app.state.studio
    n = len(s._history)
    with pytest.raises(RuntimeError), s.sound_step():
        s.patch = replace(s.patch, cutoff=321.0)
        raise RuntimeError
    assert len(s._history) == n
    s.load_sound(replace(s.patch, name="C"), label="C")
    assert len(s._history) == n + 1  # the step was closed: not swallowed


def test_add_as_a_layer_stays_out_of_the_patch_ring(client):
    """ "add" puts the sound in another slot (and may select it): the ring
    on screen is that slot's, so it pushes no sound step."""
    s = client.app.state.studio
    n = len(s._history)
    assert s.load_sound_as(replace(s.patch, name="Added"), None, how="add")
    assert len(s._history) == n


# --- a kit ---------------------------------------------------------------------


@pytest.mark.parametrize("keep", ["pattern", ""])
def test_ctrl_z_after_a_kit_puts_the_beat_and_the_kit_back(client, keep):
    s = client.app.state.studio
    client.post("/fragment/drums/bank/load/0", headers=_hx("drums"))
    s.arrangement = replace(
        s.arrangement,
        drum_params={"tom": {"tune": 111.0}},
        drum_mix={"kick": {"level": 0.3, "mute": True}},
    )
    was, style = _kit(s), (s.beat_style, s.beat_seed)
    n = len(s._pattern_undo)
    data = {"kit": "Trance"} | ({"keep": keep} if keep else {})
    r = client.post("/fragment/drums/kit", data=data, headers=_hx("drums"))
    assert r.status_code == 200
    assert _kit(s) != was
    assert len(s._pattern_undo) == n + 1  # one step, not a plain one on top
    assert s.pop_pattern_undo() is None
    assert _kit(s) == was and (s.beat_style, s.beat_seed) == style


def test_the_beat_menus_kit_is_one_undo_step(client):
    s = client.app.state.studio
    was = _kit(s)
    r = client.post(
        "/fragment/beat/pick", data={"beat_kit": "Trance"}, headers=_hx("editor")
    )
    assert r.status_code < 400
    assert s.arrangement.drum_params != was[2]
    assert s.pop_pattern_undo() is None and _kit(s) == was


def test_the_same_kit_again_is_no_step(client):
    s = client.app.state.studio
    assert s.apply_kit("Trance", keep_pattern=True)
    n = len(s._pattern_undo)
    assert s.apply_kit("Trance", keep_pattern=True)
    assert len(s._pattern_undo) == n
    assert not s.apply_kit("No Such Kit", keep_pattern=True)


def test_every_kit_entry_sets_the_same_fields(client):
    """One answer to "what does a kit set" (`kit_fields`): the session's
    apply and the clip hub's plan agree on voices and levels."""
    s = client.app.state.studio
    arr = s.arrangement
    want = kit_fields(DRUM_KITS["Trance"], arr)
    assert s.apply_kit("Trance", keep_pattern=True)
    assert s.arrangement.drum_params == want["drum_params"]
    assert s.arrangement.drum_mix == want["drum_mix"]
