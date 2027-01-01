"""Perform's loop holds its level while lanes come and go
(studio/looplevel.py; docs/loop-and-perform.md, "The loop holds its level")."""

import json
from dataclasses import replace

import numpy as np
import pytest
from fastapi.testclient import TestClient

from synthlab.studio import looplevel
from synthlab.studio.app import create_app
from synthlab.studio.fxrack import clean_chain
from synthlab.studio.looplevel import Held, hold, landing
from synthlab.studio.render import RenderInputs, render_stems
from synthlab.studio.soundmatch import Level

HX = {"HX-Request": "true", "HX-Current-URL": "http://testserver/view/perform"}
A, C, AB = frozenset("a"), frozenset("c"), frozenset("ab")


def _cue(r) -> dict:
    assert r.status_code == 200, r.text[:200]
    return json.loads(r.headers["HX-Trigger"])["preview-ready"]


def _heard(client) -> dict:
    return _cue(client.post("/fragment/preview", data={"view": "perform"}, headers=HX))


def _net(client, cue: dict) -> float:
    """dB from a lane's own stem to the player's output."""
    key = cue["url"].split("/")[-1].split(".")[0]
    return client.app.state.svc.cache.get(key).norm_gain_db + cue["gain"]


@pytest.fixture
def loop(tmp_path):
    """A bass line and a beat on the working loop."""
    client = TestClient(create_app(data_dir=tmp_path))
    s = client.app.state.svc.state
    s.arrangement.cells = [["A2", 0], ["A2", 4], ["C3", 8], ["E3", 12]]
    s.arrangement.drums = [["kick", i] for i in range(0, 16, 4)]
    s.perform_parts = ["synth", "drums"]
    return client


def test_hold_keeps_the_shared_lanes_and_gives_way_past_the_room():
    gain, held = hold(None, A, 6.0)
    assert (gain, held) == (-3.0, Held(A, 3.0))
    gain, held = hold(held, AB, 4.0)  # a lane more: the render 2 dB lower
    assert gain == -1.0 and held.net == 3.0
    gain, full = hold(held, AB, -6.0)  # no room for that one
    assert gain == looplevel.OVER and full.net == 3.0
    assert hold(full, A, 6.0)[0] == -3.0  # it goes: back where they were
    assert hold(held, A, 30.0)[0] == looplevel.LEAST
    assert hold(held, C, 9.0) == (-3.0, Held(C, 6.0))  # another loop
    assert hold(held, frozenset(), 0.0)[1] is held  # silence forgets nothing
    assert hold(held, AB, 0.0)[1] is held


def test_a_layer_lands_no_louder_than_the_loudest_lane():
    t = np.arange(44100 * 2) / 44100
    tone = np.stack([np.sin(2 * np.pi * 440 * t)] * 2, axis=1)
    assert landing(tone, [tone * 0.25, tone * 0.1]) == pytest.approx(-12.0, abs=0.1)
    assert landing(tone * 0.1, [tone]) == 0.0  # never turned up
    assert landing(tone, [tone * 0]) == landing(tone * 0, [tone]) == 0.0
    assert landing(tone, []) == 0.0


def test_lanes_stay_where_they_were_as_layers_join_mute_and_leave(loop):
    s = loop.app.state.svc.state
    first = _heard(loop)
    assert first["gain"] == -looplevel.ROOM
    net = _net(loop, first)
    added = _cue(loop.post("/fragment/layer/add", data={"own": "1"}, headers=HX))
    made = s.active_layer
    assert made != 0 and _net(loop, added) == pytest.approx(net, abs=0.02)
    s.set_follow(made, 0)  # it plays: the same lanes, and one more sounding
    more = _heard(loop)
    assert more["url"] != first["url"]
    assert _net(loop, more) == pytest.approx(net, abs=0.02)
    # which lane is being edited is not another loop
    s.select_layer(0)
    assert _net(loop, _heard(loop)) == pytest.approx(net, abs=0.02)
    s.layers[made]["muted"] = True
    assert _net(loop, _heard(loop)) == pytest.approx(net, abs=0.02)


def _cut(lay: dict) -> float:
    last = (lay["fx"] or [{"kind": ""}])[-1]
    return last["params"]["gain"] if last["kind"] == "utility" else 0.0


def test_a_loud_sound_added_is_turned_down_after_its_own_chain(loop):
    s = loop.app.state.svc.state
    s.arrangement.drums = []
    s.layers[s.active_layer]["gain"] = 0.2
    loop.post("/fragment/layer/add", data={"own": "1"}, headers=HX)  # the same sound
    made = s.layers[s.active_layer]
    assert _cut(made) == pytest.approx(-14.0, abs=0.2) and made["gain"] == 1.0
    assert "follow" not in made and not made.get("muted")
    # the next sound picked on that lane is not cut for the last one
    s.load_sound(s.patch)
    assert _cut(s.layers[s.active_layer]) == 0.0


def test_a_layer_lands_by_the_phrase_on_an_empty_grid(loop):
    s = loop.app.state.svc.state
    s.arrangement.cells, s.arrangement.drums = [], []
    s.layers[s.active_layer]["gain"] = 0.3
    loop.post("/fragment/layer/add", data={"own": "1"}, headers=HX)
    assert _cut(s.layers[s.active_layer]) == pytest.approx(-10.5, abs=0.2)


def test_synths_and_the_drums_view_are_played_as_rendered(loop):
    for view in ("editor", "drums"):
        r = loop.post("/fragment/preview", data={"view": view}, headers=HX)
        assert "gain" not in _cue(r)


def test_an_amp_added_to_a_quiet_line_leaves_the_line_where_it_was(loop):
    s = loop.app.state.svc.state
    s.arrangement.drums = []
    s.layers[s.active_layer]["gain"] = 0.1
    net = _net(loop, _heard(loop))
    data = {"sound": "recipes:Lead Guitar", "index": "1", "as": "layer"}
    r = loop.post("/fragment/perform/lane/sound", data=data, headers=HX)
    assert _cue(r)["queue"] is True
    made = s.layers[1]
    assert made["gain"] == 1.0 and _cut(made) < -3
    s.set_follow(1, 0)  # heard
    assert _net(loop, _heard(loop)) == pytest.approx(net, abs=0.5)


# --- a sound swapped on a lane ------------------------------------------------


def _loudness(client, index: int = 0) -> Level:
    svc = client.app.state.svc
    v = svc.lane_voice(index)
    inp = RenderInputs(v.patch, svc.state.lane_arrangement(), main_fx=v.fx)
    return looplevel.level([x for _, x in render_stems(inp)])


def _swap(client, name: str, index: int = 0) -> None:
    data = {"sound": f"recipes:{name}", "index": str(index), "as": "layer"}
    _cue(client.post("/fragment/perform/lane/sound", data=data, headers=HX))


def test_sounds_swapped_on_a_lane_play_as_loud_as_the_first(loop):
    s = loop.app.state.svc.state
    first, net = _loudness(loop), _net(loop, _heard(loop))
    want = first.lufs
    for name in ("Hard Offbeat Bass", "Evolving Pluck", "Upright Bass", "Lead Guitar"):
        _swap(loop, name)
        assert s.patch.name == name
        now = _loudness(loop)
        got = now.lufs
        assert got < want + 0.5, name
        # a short pluck stops where its peak is 3 dB over the first one's
        assert got > want - 1 or now.peak == pytest.approx(first.peak + 3, abs=0.3)
        assert sum(u["kind"] == "utility" for u in s.layers[0]["fx"]) <= 1
        assert _net(loop, _heard(loop)) == pytest.approx(net, abs=0.05)  # the beat's
    # ... and matched to the first, not to the last one tried
    _swap(loop, "Hard Offbeat Bass")
    once = _cut(s.layers[0])
    _swap(loop, "Evolving Pluck")
    _swap(loop, "Hard Offbeat Bass")
    assert _cut(s.layers[0]) == once


def test_a_swap_is_one_undo_step_and_not_an_edit(loop):
    s = loop.app.state.svc.state
    was, fx = s.patch, list(s.layers[0]["fx"])
    _swap(loop, "Hard Offbeat Bass")
    assert not s.is_dirty("fx")
    loop.post("/fragment/pattern/undo", headers=HX)
    assert s.patch == was and s.layers[0]["fx"] == fx


def test_your_own_chain_stays_under_a_patch_with_one_cut(loop):
    svc = loop.app.state.svc
    s = svc.state
    s.layers[0]["fx"] = clean_chain([{"kind": "reverb"}])
    s.layers[0].pop("sound_fx", None)
    first = s.patch
    for cutoff, level in ((400.0, 0.1), (900.0, 1.0), (500.0, 0.2)):
        was = svc.lane_voice(0)
        s.load_sound(replace(first, cutoff=cutoff, osc1_level=level))
        svc.match_swap(was)
        kinds = [u["kind"] for u in s.layers[0]["fx"]]
        assert kinds[0] == "reverb" and kinds.count("utility") <= 1
        assert s.layers[0].get("sound_fx") is None


def test_a_lone_lane_is_swapped_as_made(loop):
    s = loop.app.state.svc.state
    s.arrangement.drums = []
    _swap(loop, "Hard Offbeat Bass")
    assert _cut(s.layers[0]) == 0.0
