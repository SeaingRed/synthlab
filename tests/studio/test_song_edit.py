"""The song edit: `StudioState.edit_song`, the one way the session's song
changes — copied, changed, conformed, held to the length caps, swapped in,
one song undo step. The routes' `commit_song` and the loop bridges (Add loop
to song, the loop's kit on the drums) all go through it."""

from __future__ import annotations

import copy
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from synthlab.studio import limits, schema, versions
from synthlab.studio import song_model as sm
from synthlab.studio.server import create_app
from synthlab.studio.state import StudioState
from tests.studio.test_song_routes import HX, song_dict, use_song


@pytest.fixture
def s(tmp_path) -> StudioState:
    state = StudioState(tmp_path)
    state.song = schema.conform(song_dict(), schema.nodes().SONG)
    return state


def _rename(name: str):
    def change(song: dict) -> None:
        song["sections"][0]["name"] = name

    return change


def _undo_label(s: StudioState) -> str | None:
    return s.song_undo_state()["undo"]


def test_an_edit_is_the_changed_song_conformed_and_one_undo_step(s):
    before = s.song
    old = s.edit_song(_rename("Opening"), label="rename")
    assert old is before
    assert s.song["sections"][0]["name"] == "Opening"
    assert s.song == schema.conform(s.song, schema.nodes().SONG)
    assert _undo_label(s) == "rename"
    assert s.song_undo() is not None
    assert s.song == before


def test_the_change_works_on_a_copy_never_the_live_song(s):
    before = s.song
    seen = []
    s.edit_song(lambda song: seen.append(song is before) or _rename("X")(song))
    assert seen == [False]
    assert before["sections"][0]["name"] == "Intro"


def test_a_change_that_raises_leaves_the_song_and_the_ring_alone(s):
    before = s.song

    def bad(song: dict) -> None:
        song["sections"][0]["name"] = "half done"
        raise sm.SongError("no")

    with pytest.raises(sm.SongError, match="no"):
        s.edit_song(bad)
    assert s.song is before
    assert _undo_label(s) is None


def test_an_edit_past_the_song_cap_is_refused_and_takes_no_step(s, monkeypatch):
    before = s.song
    seconds = sm.song_seconds(before)
    monkeypatch.setattr(limits, "MAX_SONG_SECONDS", seconds + 1)

    def longer(song: dict) -> None:
        song["sections"][0]["repeats"] = 8

    with pytest.raises(sm.SongError, match="cap"):
        s.edit_song(longer)
    assert s.song is before
    assert _undo_label(s) is None


def test_a_song_already_past_the_cap_can_still_be_edited(s, monkeypatch):
    monkeypatch.setattr(limits, "MAX_SONG_SECONDS", 1.0)
    s.edit_song(_rename("Cut me down"), label="rename")
    assert s.song["sections"][0]["name"] == "Cut me down"
    assert _undo_label(s) == "rename"


def test_label_and_key_may_be_read_after_the_change(s):
    said = {}

    def change(song: dict) -> None:
        said["what"] = "renamed by the change"
        _rename("Y")(song)

    s.edit_song(change, label=lambda: said["what"], key=lambda: "k")
    assert _undo_label(s) == "renamed by the change"
    assert s._song_undo[-1]["key"] == "k"


def test_the_length_rule_is_the_song_model_s(s, monkeypatch):
    assert sm.length_problem(s.song) is None
    monkeypatch.setattr(limits, "MAX_SONG_SECONDS", 1.0)
    assert "cap" in sm.length_problem(s.song)


# --- the loop bridges -----------------------------------------------------------


def test_loop_into_song_is_one_undo_step(s):
    before = s.song
    sid, _ = s.loop_into_song("From the loop")
    assert sid in {sec["id"] for sec in s.song["sections"]}
    assert _undo_label(s) == "add loop to song"
    s.song_undo()
    assert s.song == before


def test_loop_into_song_past_the_cap_is_all_or_nothing(s, monkeypatch):
    before = s.song
    monkeypatch.setattr(limits, "MAX_SONG_SECONDS", sm.song_seconds(before) + 0.5)
    with pytest.raises(sm.SongError, match="cap"):
        s.loop_into_song("Too long")
    assert s.song is before
    assert _undo_label(s) is None


@pytest.mark.parametrize(
    ("path", "form"),
    [
        ("/song/section/add", {"name": "Bridge"}),
        ("/song/from-loop", {"name": "From the loop"}),
        ("/song/drums/loop-kit", {}),
    ],
)
def test_every_route_that_edits_the_song_keeps_the_song_it_replaced(
    tmp_path, path, form
):
    """The recovery versions (`versions.checkpoint`): an edit from the loop's
    side is an edit like any other. Both of those skipped it once."""
    client = TestClient(create_app(data_dir=tmp_path))
    use_song(client)
    state = client.app.state.studio
    state.arrangement = replace(
        state.arrangement,
        drums=[["kick", 0], ["snare", 4]],
        drum_params={"kick": {"decay": 0.9}},
    )
    before = copy.deepcopy(state.song)
    resp = client.post(path, data=form, headers=HX)
    assert resp.status_code == 200, resp.text
    assert state.song != before
    assert list(versions.read(tmp_path, "song_recovery.json").values()) == [before]
