"""The keys chains (fxrack.CHAIN_PRESETS, group "keys"): colour for the keys
shelf, every unit live, inserted before a rack's first space unit with the
sound's knobs re-pointed past them (studio docs/sounds-and-breeding.md,
"Chain presets")."""

from __future__ import annotations

import copy

import numpy as np
import pytest

from synthlab.studio import fxlive
from synthlab.studio.fxrack import CHAIN_PRESETS, SPACE_KINDS, chain_place, chain_preset
from synthlab.studio.recipes import get_recipe, stack_audio

KEYS_CHAINS = [k for k, p in CHAIN_PRESETS.items() if p.get("group") == "keys"]
HX = {"HX-Request": "true", "HX-Current-URL": "http://testserver/view/editor"}


def test_there_are_thirteen_keys_chains():
    assert len(KEYS_CHAINS) == 13


@pytest.mark.parametrize("name", KEYS_CHAINS)
def test_every_keys_chain_is_live_colour_and_placed_before_the_room(name):
    p = CHAIN_PRESETS[name]
    assert p["pack"] == "keys" and p["place"] == "before_space"
    for u in p["units"]:
        assert u["kind"] not in SPACE_KINDS - {"delay", "pingpong", "tape_echo"}, name
        assert fxlive.FX_LIVE[u["kind"]] in ("js", "native"), (name, u["kind"])


def test_space_kinds_are_the_rooms_and_the_echoes():
    assert SPACE_KINDS == {
        "reverb", "plate", "spring", "convolve", "shimmer", "granular",
        "delay", "pingpong", "tape_echo",
        "reverse", "freeze", "hall",  # the keys' second round: an echo, a hold, a room
    }  # fmt: skip


@pytest.mark.parametrize("name", KEYS_CHAINS)
@pytest.mark.parametrize(
    "sound", ["Tine EP", "Funk Clav", "Drawbar Organ", "Upright Piano"]
)
def test_every_keys_chain_holds_the_bars_on_a_keys_note(name, sound):
    e = copy.deepcopy(get_recipe(sound))
    at = chain_place(name, e["main_fx"])
    e["main_fx"][at:at] = chain_preset(name)
    audio = stack_audio(e)
    assert np.all(np.isfinite(audio)), (name, sound)
    peak = float(np.abs(audio).max())
    assert 0.05 < peak <= 1.5, (name, sound, peak)
    assert abs(float(audio.mean())) / peak < 0.01, (name, sound)


# --- where it lands ----------------------------------------------------------


def test_chain_place_is_before_the_first_space_unit_or_the_end():
    kinds = lambda ks: [{"kind": k, "params": {}} for k in ks]  # noqa: E731
    assert chain_place("suitcase", kinds(["highpass", "chorus", "reverb"])) == 2
    assert chain_place("suitcase", kinds(["reverb", "highpass"])) == 0
    assert chain_place("suitcase", kinds(["highpass", "drive"])) == 2
    assert chain_place("suitcase", []) == 0
    # a chain without a place appends, room or no room
    assert chain_place("washy", kinds(["highpass", "reverb"])) == 2


@pytest.fixture
def client(tmp_path):
    from fastapi.testclient import TestClient

    from synthlab.studio.server import create_app

    with TestClient(create_app(data_dir=tmp_path)) as c:
        r = c.post("/fragment/recipe/load", data={"name": "Tine EP"}, headers=HX)
        assert r.status_code == 200
        yield c


def _rack(client) -> list[dict]:
    s = client.app.state.studio
    return s.layers[s.active_layer]["fx"]


def _chain(client, name: str, scope: str = "layer"):
    return client.post(
        "/fragment/fx/chain", data={"scope": scope, "chain": name}, headers=HX
    )


def _fx_targets(client) -> list[list[int]]:
    s = client.app.state.studio
    return [[t["fx"] for t in m["targets"] if "fx" in t] for m in s.macros[:4]]


def test_a_keys_chain_goes_in_before_the_room(client):
    assert [u["kind"] for u in _rack(client)] == ["highpass", "chorus", "reverb"]
    assert _chain(client, "suitcase").status_code == 200
    assert [u["kind"] for u in _rack(client)] == [
        "highpass", "chorus", "tremolo", "phaser", "reverb",
    ]  # fmt: skip


def test_the_sounds_room_knob_still_turns_the_room(client):
    _chain(client, "suitcase")
    assert _fx_targets(client) == [[], [4], [], [1]]  # Room past the two, Width not
    client.post("/fragment/macro/1", data={"value": "1.0"}, headers=HX)
    room = _rack(client)[4]
    assert room["kind"] == "reverb" and room["params"]["mix"] > 0.3


def test_undo_puts_the_chain_and_the_knobs_back(client):
    before = copy.deepcopy(_rack(client))
    _chain(client, "suitcase")
    client.post("/fragment/undo", headers=HX)
    assert [u["kind"] for u in _rack(client)] == [u["kind"] for u in before]
    assert _fx_targets(client) == [[], [2], [], [1]]
    client.post("/fragment/macro/1", data={"value": "1.0"}, headers=HX)
    assert _rack(client)[2]["params"]["mix"] > before[2]["params"]["mix"]


def test_other_chains_still_append(client):
    _chain(client, "mono_maker")
    assert [u["kind"] for u in _rack(client)][-1] == "width"
    assert _fx_targets(client) == [[], [2], [], [1]]


def test_a_full_rack_changes_nothing(client):
    from synthlab.studio.fxrack import MAX_UNITS

    rack = _rack(client)
    rack[:0] = [{"kind": "eq", "params": {}}] * (MAX_UNITS - len(rack) - 1)
    s = client.app.state.studio
    knobs, kinds = _fx_targets(client), [u["kind"] for u in rack]
    _chain(client, "suitcase")
    assert [u["kind"] for u in _rack(client)] == kinds
    assert _fx_targets(client) == knobs and s.macros


def test_the_master_takes_it_before_its_space_and_no_knob_moves(client):
    s = client.app.state.studio
    s.fx_master[:] = [{"kind": "eq", "params": {}}, {"kind": "reverb", "params": {}}]
    _chain(client, "suitcase", scope="master")
    assert [u["kind"] for u in s.fx_master][:3] == ["eq", "tremolo", "phaser"]
    assert _fx_targets(client) == [[], [2], [], [1]]


# --- the knobs that move are the ones on this rack ------------------------------


def test_another_slots_knobs_stay_put(client):
    from synthlab.synth import Patch

    s = client.app.state.studio
    s.add_layer(Patch(name="Other"), [{"kind": "reverb", "params": {}}], select=True)
    assert s.active_layer != 0
    _chain(client, "suitcase")
    assert [u["kind"] for u in _rack(client)][:2] == ["tremolo", "phaser"]
    # Tine EP's knobs, on slot 1, still point into its own rack
    assert _fx_targets(client) == [[], [2], [], [1]]


def test_a_track_edit_moves_no_knob_of_the_loops_sound(client):
    s = client.app.state.studio
    s.song_edit_track = "t1"  # the layer rack is that track's while it is edited
    _chain(client, "suitcase")
    assert _fx_targets(client) == [[], [2], [], [1]]


def test_undoing_a_chain_keeps_a_later_assignment(client):
    s = client.app.state.studio
    client.post("/fragment/recipe/load", data={"name": "Reed EP"}, headers=HX)
    assert s.macros[3].get("owner", "") == ""  # three knobs: slot 4 is yours
    _chain(client, "washy", scope="master")
    s.macros[3]["targets"] = [{"param": "cutoff", "amt": 1.0}]  # assigned after
    client.post("/fragment/undo", headers=HX)
    assert s.macros[3]["targets"] == [{"param": "cutoff", "amt": 1.0}]


def test_the_echoes_sit_on_the_beat():
    for name in ("tine_echo", "ambient_keys"):
        echo = next(u for u in CHAIN_PRESETS[name]["units"] if u["kind"] in SPACE_KINDS)
        assert echo["params"]["sync"] == 3.0, name  # dotted 1/8 at any tempo
