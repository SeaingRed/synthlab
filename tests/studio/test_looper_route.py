"""`POST /looper/song` (routes/looper.py): the looper's set kept as song
sections — one undo step, each slot's clips written by content, nothing
left behind when the song refuses it."""

from __future__ import annotations

import copy
import json

import numpy as np
import pytest
from fastapi.testclient import TestClient

from synthlab.core import SR
from synthlab.studio import clips, limits
from synthlab.studio.server import create_app
from tests.studio.test_song_routes import HX, refused, use_song

BPM = 120.0


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(data_dir=tmp_path)) as c:
        use_song(c)
        d = c.app.state.studio.data_dir
        t = np.arange(int(2 * 2.0 * SR)) / SR  # 2 bars at 120
        tone = 0.3 * np.sin(2 * np.pi * 220 * t)
        clips.save_clip(d, "take a", np.column_stack([tone, tone]))
        clips.save_clip(d, "take b", np.column_stack([tone, -tone]))
        yield c


def post(client, log, slots, bars, bpm=BPM, meter="4/4"):
    data = {
        "log": json.dumps(log),
        "slots": json.dumps(slots),
        "bars": str(bars),
        "bpm": str(bpm),
        "meter": meter,
    }
    return client.post("/looper/song", data=data, headers=HX)


SLOTS = {"A": {"clip": "take a", "bars": 2}, "B": {"clip": "take b", "bars": 2}}


def test_a_set_becomes_sections_in_one_undo_step(client):
    s = client.app.state.studio
    before = copy.deepcopy(s.song)
    n0 = len(s.song["sections"])
    log = [
        {"bar": 0, "slot": "A", "op": "play", "v": 1.0},
        {"bar": 8, "slot": "B", "op": "play", "v": 0.7},
        {"bar": 12, "slot": "A", "op": "level", "v": 0.5},
    ]
    r = post(client, log, SLOTS, 16)
    assert r.status_code == 200, r.text[:300]
    trig = json.loads(r.headers["HX-Trigger"])
    assert "song-changed" in trig
    assert "2 sections" in trig["studio-toast"]["message"]
    new = s.song["sections"][n0:]
    assert len(new) == 2
    names = {t["id"]: t["name"] for t in s.song["tracks"]}
    assert {names[a["track_id"]] for a in new[1]["audio"]} == {"Loop A", "Loop B"}
    for take in new[1]["audio"]:
        assert clips.load_clip(s.data_dir, take["clip"]) is not None
    assert s.song_undo_state()["undo"] == "keep the looper's set"
    assert client.post("/song/undo").status_code == 200
    assert s.song == before


def test_the_same_pass_is_written_once(client):
    s = client.app.state.studio
    log = [{"bar": 0, "slot": "A", "op": "play", "v": 1.0}]
    assert post(client, log, SLOTS, 32).status_code == 200
    made = [p.stem for p in clips.clip_dir(s.data_dir).glob("loop-a-*.wav")]
    assert len(made) == 1
    assert s.song["sections"][-1]["repeats"] == 4


@pytest.mark.parametrize(
    "log, slots, bars, why",
    [
        ("[", SLOTS, 8, "could not be read"),
        (
            [{"bar": 0, "slot": "A", "op": "play"}],
            {"A": {"clip": "gone", "bars": 2}},
            8,
            "gone",
        ),
        ([], SLOTS, 8, "Nothing"),
        ([{"bar": 0, "slot": "A", "op": "play"}], SLOTS, 0, "bars"),
    ],
)
def test_what_it_refuses(client, log, slots, bars, why):
    s = client.app.state.studio
    before = copy.deepcopy(s.song)
    data = {
        "log": log if isinstance(log, str) else json.dumps(log),
        "slots": json.dumps(slots),
        "bars": str(bars),
        "bpm": "120",
        "meter": "4/4",
    }
    refused(client.post("/looper/song", data=data, headers=HX), why)
    assert s.song == before


def test_a_refused_set_leaves_no_clips_behind(client):
    s = client.app.state.studio
    s.song["sections"] = s.song["sections"] * 1
    # fill the song to its section cap: the set's sections cannot go in
    while len(s.song["sections"]) < limits.MAX_SECTIONS:
        sec = copy.deepcopy(s.song["sections"][0])
        sec["id"] = f"{len(s.song['sections']):08x}"
        s.song["sections"].append(sec)
    log = [{"bar": 0, "slot": "A", "op": "play", "v": 1.0}]
    refused(post(client, log, SLOTS, 8), "sections")
    assert not list(clips.clip_dir(s.data_dir).glob("loop-a-*.wav"))


def test_clips_written_before_an_unexpected_error_are_removed(client, monkeypatch):
    from synthlab.studio import looperset

    s = client.app.state.studio
    real = looperset.commit

    def broken(*a, **k):
        real(*a, **k)
        raise OSError("disk full")

    monkeypatch.setattr(looperset, "commit", broken)
    log = [{"bar": 0, "slot": "A", "op": "play", "v": 1.0}]
    with pytest.raises(OSError):
        post(client, log, SLOTS, 8)
    assert not list(clips.clip_dir(s.data_dir).glob("loop-a-*.wav"))


def test_each_clip_is_loaded_once_however_many_loops_name_it(client, monkeypatch):
    seen = []
    real = clips.load_clip
    monkeypatch.setattr(clips, "load_clip", lambda d, n: seen.append(n) or real(d, n))
    slots = {"A": {"clip": "take a", "bars": 2}, "A2": {"clip": "take a", "bars": 2}}
    log = [
        {"bar": 0, "slot": "A", "op": "play", "v": 1.0, "loop": "A"},
        {"bar": 2, "slot": "A", "op": "play", "v": 1.0, "loop": "A2"},
    ]
    assert post(client, log, slots, 4).status_code == 200
    assert seen.count("take a") == 1
