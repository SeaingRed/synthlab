"""The master effects in the song's undo (studio docs/song.md, "Undo and
redo": "The master effects"): the song plays through the session's master
chain, so an edit of it is a step of the song's ring and of the patch ring.
↶ on Mix and Song takes back the latest change, whichever it was; no edit is
undone twice, and none takes another with it."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from synthlab.studio.server import create_app
from tests.studio.test_song_routes import post, song, trigger, use_song

MIX = {"HX-Request": "true", "HX-Current-URL": "http://testserver/view/mixer"}
SONG = {"HX-Request": "true", "HX-Current-URL": "http://testserver/view/song"}
SYNTHS = {"HX-Request": "true", "HX-Current-URL": "http://testserver/"}


@pytest.fixture
def c(tmp_path):
    with TestClient(create_app(data_dir=tmp_path)) as c:
        use_song(c)
        yield c


def st(c):
    return c.app.state.studio


def kinds(c) -> list[str]:
    return [u["kind"] for u in st(c).fx_master]


def add(c, kind, headers=MIX):
    return post(c, "/fragment/fx/add", {"scope": "master", "kind": kind}, headers)


def pan(c) -> float:
    t = next(t for t in song(c)["tracks"] if t["id"] == "t1")
    return t.get("pan", 0.0)


def set_pan(c, v):
    r = post(c, "/song/mix/strip/t1", {"pan": str(v)}, MIX)
    assert pan(c) == v
    return r


def undo(c, headers=MIX):
    return post(c, "/song/undo", {}, headers)


def redo(c, headers=MIX):
    return post(c, "/song/redo", {}, headers)


def test_undo_on_mix_walks_back_the_latest_change_whichever_it_was(c):
    set_pan(c, 0.5)
    r = add(c, "reverb")
    assert "Undo: master effects" in r.text  # the button says what it would move
    set_pan(c, -0.5)
    add(c, "delay")
    r = undo(c)
    assert kinds(c) == ["reverb"] and pan(c) == -0.5
    assert 'id="fx-scope-master"' in r.text and "hx-swap-oob" in r.text
    assert "song-changed" in trigger(r)
    undo(c)
    assert kinds(c) == ["reverb"] and pan(c) == 0.5
    undo(c)
    assert kinds(c) == [] and pan(c) == 0.5
    undo(c)
    assert pan(c) == 0.0
    for want in ((0.5, []), (0.5, ["reverb"]), (-0.5, ["reverb"])):
        redo(c)
        assert (pan(c), kinds(c)) == want
    redo(c, SONG)  # the Song page's ring is the same one
    assert kinds(c) == ["reverb", "delay"]


def test_a_master_knobs_drag_is_one_step_and_a_new_edit_empties_redo(c):
    add(c, "reverb")
    at = {"scope": "master", "index": "0", "name": "mix"}
    for v in ("0.3", "0.4", "0.5"):
        post(c, "/fragment/fx/set", {**at, "value": v}, MIX)
    assert st(c).song_undo_state()["depth"] == 2
    undo(c)
    assert "mix" not in st(c).fx_master[0]["params"] or (
        st(c).fx_master[0]["params"]["mix"] not in (0.3, 0.4, 0.5)
    )
    redo(c)
    assert st(c).fx_master[0]["params"]["mix"] == 0.5
    undo(c)
    add(c, "delay")
    assert st(c).song_undo_state()["redo"] is None


def test_one_edit_is_never_undone_twice_across_the_two_rings(c):
    s = st(c)
    was = s.patch.cutoff
    s.push_history()
    s.patch.cutoff = 900.0
    add(c, "reverb", SYNTHS)
    undo(c)  # on Mix
    assert kinds(c) == []
    # Ctrl+Z on Synths: the master edit is gone already, so the edit before it
    post(c, "/fragment/undo", {}, SYNTHS)
    assert kinds(c) == [] and len(s._history) == 0
    assert s.patch.cutoff == was
    # ... and the other way round: undone on Synths, passed over on Mix
    set_pan(c, 0.5)
    add(c, "delay", SYNTHS)
    post(c, "/fragment/undo", {}, SYNTHS)
    assert kinds(c) == [] and s.song_undo_state()["undo"] == "track pan"
    undo(c)
    assert pan(c) == 0.0 and kinds(c) == []


def test_an_undo_on_another_layer_never_swallows_a_newer_master_edit(c):
    s = st(c)
    add(c, "reverb", SYNTHS)  # in layer 1's ring
    s.select_layer(1)
    add(c, "delay", SYNTHS)  # in layer 2's
    s.select_layer(0)
    assert not s.pop_history()
    assert kinds(c) == ["reverb", "delay"]
    undo(c)
    assert kinds(c) == ["reverb"]


def test_the_second_hands_master_effects_are_not_the_songs(c):
    s = st(c)
    s.hand_live = 1
    before = s.song_undo_state()["depth"]
    s.fx_master.append({"kind": "reverb", "params": {}})
    s.push_fx_undo("master", [])
    assert s.song_undo_state()["depth"] == before


def test_master_steps_hold_no_clips_and_survive_a_rename(c):
    add(c, "reverb")
    s = st(c)
    s.song_undo_remap(lambda n: n)
    assert s.song_undo_clips() == {} and s.song_undo_long() == {}
    assert s.song_before() is None and s.song_undo_stamp() == {"undone": False}
    undo(c)
    assert kinds(c) == []
