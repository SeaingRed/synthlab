"""A placed take's two ends (`/song/take/trim`, takestack.trim) and its words
changed and sung again (`/song/take/{clip}/rewrite`, `/song/take/sing`).

Google is a stand-in: nothing is sent anywhere, and nobody has listened."""

import json
import types

import numpy as np
import pytest

from synthlab.core import SR
from synthlab.studio import aivoice, clips, lyrics, takecoach
from tests.studio import test_song_routes as sr
from tests.studio.test_song_routes import post, refused, song, trigger
from tests.studio.test_song_take import _take, _takes, _wav

client = sr.client  # the shared fixture: 120 bpm, 4/4


@pytest.fixture
def placed(client):
    """One take on Vox from bar 2 of s2: half a second of silence, one of
    voice, half a second of silence: 4 beats, sung from beat 1 to 3."""
    x = np.r_[np.zeros(SR // 2), np.full(SR, 0.3), np.zeros(SR // 2)]
    at = {"section_id": "s2", "track_id": "ta", "at_bar": "1"}
    assert _take(client, at, _wav(x)).status_code == 200
    (a,) = _takes(client, "s2")
    return client, at | {"clip": a["clip"]}


def _one(client):
    (a,) = _takes(client, "s2")
    return a


def test_the_ends_move_and_what_plays_stays_where_it_was(placed):
    client, at = placed
    r = post(client, "/song/take/trim", at | {"from": "1.5", "to": "3"})
    assert r.status_code == 200, r.text[:200]
    a = _one(client)
    assert (a["at_bar"], a["beat"], a["skip"], a["span"]) == (1, 1.5, 1.5, 1.5)
    # and back out: the clip was never cut
    at |= {"skip": "1.5"}
    post(client, "/song/take/trim", at | {"op": "whole"})
    a = _one(client)
    assert a["at_bar"] == 1 and not {"beat", "skip", "span"} & set(a)
    post(client, "/song/undo")
    assert _one(client)["skip"] == 1.5


def test_the_silence_comes_off_both_ends(placed):
    client, at = placed
    post(client, "/song/take/trim", at | {"op": "silence"})
    a = _one(client)
    assert a["skip"] == pytest.approx(1 - 0.12, abs=0.02)
    assert a["span"] == pytest.approx(2 + 0.24, abs=0.03)


def test_a_trimmed_take_plays_only_what_is_left(placed):
    client, at = placed
    post(client, "/song/take/trim", at | {"from": "2", "to": "2.5"})
    r = client.get("/song/cell/s2/ta.wav")
    x = np.frombuffer(r.content[44:], "<i2").reshape(-1, 2)[:, 0].astype(float)

    def level(a, b):
        return np.abs(x[int(a * SR) : int(b * SR)]).mean()

    # bar 2 is 2 s in; beat 2 of the clip a second later, a quarter long
    assert level(3.05, 3.2) > 1000
    assert level(2.5, 2.95) < 1 and level(3.35, 3.9) < 1


@pytest.mark.parametrize(
    "more",
    [
        {"from": "3", "to": "3"},
        {"from": "nan"},
        {"from": "x"},
        {"from": "9"},
        {"from": "0", "at_bar": "3"},
        {"op": "nope"},
    ],
)
def test_a_trim_that_leaves_nothing_is_refused(placed, more):
    client, at = placed
    was = _one(client)
    r = post(client, "/song/take/trim", at | more)
    assert r.status_code == 422
    assert _one(client) == was


def test_a_loop_has_no_ends_to_trim(placed):
    client, at = placed
    post(client, "/song/take/edit", at | {"op": "turns", "turns": "2"})
    refused(post(client, "/song/take/trim", at | {"from": "1"}))


def _key(monkeypatch):
    monkeypatch.setattr(takecoach, "available", lambda *a, **k: None)


def test_other_words_go_into_the_box_and_nowhere_else(placed, monkeypatch):
    client, at = placed
    _key(monkeypatch)
    sent = []

    def generate_content(**kw):
        sent.append(kw)
        said = json.dumps({"lines": ["cold  light", "", "no time"]})
        return types.SimpleNamespace(text=said, candidates=[])

    models = types.SimpleNamespace(generate_content=generate_content)
    monkeypatch.setattr(
        takecoach, "client_for", lambda *a, **k: types.SimpleNamespace(models=models)
    )
    url = f"/song/take/{at['clip']}/rewrite"
    r = post(client, url, {"text": "warm light", "how": "darker", "track_id": "ta"})
    assert trigger(r)["take-words"]["text"] == "cold light\nno time"
    asked = sent[0]["contents"]
    assert len(asked) == 1 and asked[0].inline_data is None  # words, no audio
    assert "warm light" in asked[0].text and "darker" in asked[0].text
    root = client.app.state.studio.data_dir
    assert not (clips.read_meta(root, at["clip"]) or {}).get("words")
    refused(post(client, url, {"text": "", "how": ""}))


def test_the_words_sung_again_take_the_takes_place(placed, monkeypatch):
    client, at = placed
    _key(monkeypatch)
    asked = []

    def say(ask, **_kw):
        asked.append(ask)
        x = np.full(int(1.25 * SR), 0.2)
        return x, lyrics.align(ask["text"], [(0.0, 1.0)], 1.25)

    monkeypatch.setattr(aivoice, "say", say)
    post(client, "/song/take/edit", at | {"op": "level", "gain": "0.5"})
    post(client, "/song/take/trim", at | {"from": "1", "to": "3"})
    was, at = _one(client), at | {"skip": "1.0"}
    more = {"text": "no time", "mode": "say", "style": "robotic", "voice": "Charon"}
    r = post(client, "/song/take/sing", at | more | {"fit": "1"})
    assert r.status_code == 200, r.text[:200]
    assert "take-sung" in trigger(r)
    assert (asked[0]["style"], asked[0]["voice"]) == ("robotic", "Charon")
    a, root = _one(client), client.app.state.studio.data_dir
    # where the old one was heard to start, as loud, as long (1 s of 1.25)
    assert a["clip"] != at["clip"] and not {"skip", "span"} & set(a)
    assert (a["at_bar"], a["beat"], a["gain"]) == (was["at_bar"], was["beat"], 0.5)
    assert clips.seconds(root, a["clip"]) == pytest.approx(1.0, abs=0.03)
    assert lyrics.text_of(clips.read_meta(root, a["clip"])["words"]) == "no time"
    # the old recording is kept, and one undo brings it back
    assert (clips.clip_dir(root) / f"{at['clip']}.wav").is_file()
    post(client, "/song/undo")
    assert _one(client) == was


def test_a_failure_leaves_the_song_and_the_store_alone(placed, monkeypatch):
    client, at = placed
    _key(monkeypatch)
    root = client.app.state.studio.data_dir

    def gone(ask, **_kw):
        post(client, "/song/take/edit", at | {"op": "remove"})
        return np.full(SR, 0.2), []

    monkeypatch.setattr(aivoice, "say", gone)
    had = sorted(p.name for p in clips.clip_dir(root).iterdir())
    refused(post(client, "/song/take/sing", at | {"text": "hello", "mode": "say"}))
    assert sorted(p.name for p in clips.clip_dir(root).iterdir()) == had
    assert not _takes(client, "s2")
    assert song(client)["sections"]


def test_the_takes_tab_shows_the_words_and_the_ends(placed):
    client, at = placed
    post(client, f"/song/take/{at['clip']}/words", {"text": "no time\nto lose"})
    post(client, "/song/drawer", at)
    html = client.get("/view/song").text
    assert '<span class="take-said" title="no time\nto lose">no time / to lose' in html
    assert 'data-own="4.0" data-lo="0.0" data-hi="4.0"' in html
    assert html.count('class="take-trim take-trim-') == 4  # its wave, its block
    assert 'hx-post="/song/take/sing"' in html and "take-hear-all" not in html
    # the inspector stays on it when its place in the bar moves
    post(client, "/song/take/trim", at | {"from": "1"})
    assert client.app.state.studio.song_drawer["take"][2] == "1.0"
