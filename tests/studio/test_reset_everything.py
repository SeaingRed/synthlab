"""Reset everything (the Layout menu, `POST /session/reset`): the session
as a new one opens, on disk too; the song and the bank kept; one way back.
The browser's half (fresh.js) is `tests/browser/test_reset_everything.py`."""

from __future__ import annotations

import json
from dataclasses import replace

from fastapi.testclient import TestClient

from synthlab.studio import song_model
from synthlab.studio.server import create_app
from synthlab.studio.state import StudioState
from synthlab.studio.state.model import Arrangement
from synthlab.synth import Patch

HX = {"HX-Request": "true"}


def _studio(tmp_path):
    app = create_app(data_dir=tmp_path)
    return TestClient(app, headers=HX), app.state.studio


def _worked_on(client, st) -> None:
    client.post("/fragment/factory/load", data={"name": "Acid Alley"})
    client.post("/fragment/hands", data={"to": "1"})
    client.post("/fragment/factory/load", data={"name": "Sub Bomb"})
    st.arrangement = replace(st.arrangement, bpm=99, swing=0.3)
    st.slot_a = replace(Patch(), name="kept in A")
    st.panel_locks = {"Filter"}
    st.save()


def _plain(st: StudioState) -> dict:
    out = json.loads(json.dumps(st._payload()))
    out.pop("song"), out.pop("drum_bank")
    base = out.pop("baselines", {})
    assert base
    return out


def test_everything_is_a_new_sessions_and_the_work_is_kept(tmp_path):
    client, st = _studio(tmp_path / "a")
    fresh = _plain(StudioState(tmp_path / "b"))
    _worked_on(client, st)
    st.song["title"] = "Mine"
    song = st.song
    assert _plain(st) != fresh and st.hand_on
    r = client.post("/session/reset", headers={"X-View": "editor"})
    assert json.loads(r.headers["HX-Trigger"]) == {"studio-fresh": "reset"}
    assert _plain(st) == fresh
    assert st.patch == Patch() and st.arrangement == Arrangement()
    assert not st.hand_on and not st.panel_locks and st.slot_a is None
    assert st.song is song  # the very song, its undo with it
    again = StudioState(tmp_path / "a")  # and so it opens tomorrow
    assert _plain(again) == fresh and again.song == song


def test_undo_puts_the_session_back_beside_the_song_of_now(tmp_path):
    client, st = _studio(tmp_path)
    _worked_on(client, st)
    before = _plain(st)
    client.post("/session/reset")
    song = st.song = song_model.new_song(120, "C", "minor")
    r = client.post("/session/reset", data={"undo": "1"})
    assert json.loads(r.headers["HX-Trigger"]) == {"studio-fresh": "undo"}
    assert _plain(st) == before and st.song is song
    # once: there is nothing left to put back, and it says so
    r = client.post("/session/reset", data={"undo": "1"})
    assert "studio-fresh" not in r.headers.get("HX-Trigger", "")
    assert "no reset" in r.text + r.headers.get("HX-Trigger", "")
    assert _plain(st) == before
