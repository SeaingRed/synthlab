"""What the Song page's browser drops on the timeline besides loops: the
Clips tab (`GET /fragment/song/clips`, songshelf.py `clip_rows`), a clip on
a lane of its own (`own=1`), and a sound on a new track
(`POST /song/track/add` `sound`). docs/song.md, "Drags onto a track"."""

import numpy as np
import pytest
from fastapi.testclient import TestClient

from synthlab.studio import song_model as sm
from synthlab.studio import songshelf
from synthlab.studio.app import create_app
from synthlab.studio.clips import save_clip

HX = {"HX-Request": "true", "HX-Current-URL": "http://testserver/view/song"}


@pytest.fixture
def studio(tmp_path):
    client = TestClient(create_app(data_dir=tmp_path), headers=HX)
    s = client.app.state.studio
    s.song = sm.new_song(120.0, "A1", "minor")
    for name in ("Verse", "Drop"):
        sm.add_section(s.song, name, 4)
    tone = 0.2 * np.sin(np.arange(44100) / 20)
    save_clip(tmp_path, "sung line", tone, meta={"source": "song"})
    save_clip(tmp_path, "kept take", tone, meta={"source": "keys", "kept": True})
    return client, s


def test_the_clips_tab_lists_transitions_first_and_no_loops(studio):
    client, s = studio
    sid = s.song["sections"][0]["id"]
    made = {"kind": "riser", "direction": "up", "bars": "2"}
    assert client.post(f"/song/section/{sid}/transition", data=made).status_code == 200
    rows = songshelf.clip_rows(s.data_dir, s.song)
    assert [(r["label"], r["is"]) for r in rows] == [
        ("Riser", "rise"),
        ("sung line", "rec"),
    ]
    assert rows[0]["long"] == 2 and rows[1]["long"] == 0.5
    html = client.get("/fragment/song/clips").text
    assert html.count("clip-row") == 2 and "kept take" not in html
    assert html.count('data-rise="') == len(songshelf.RISES)
    # never part of the page: it is asked for as the tab opens
    assert "shelf-row clip-row" not in client.get("/view/song").text


@pytest.mark.parametrize("bad", [[], 7, {"kind": ["x"], "direction": {}}])
def test_a_hand_made_transition_meta_never_breaks_the_list(studio, bad):
    client, s = studio
    meta = {"source": "transition", "transition": bad, "bpm": "fast"}
    save_clip(s.data_dir, "odd", np.zeros(4410), meta=meta)
    assert "odd" in client.get("/fragment/song/clips").text


def test_every_transition_the_tab_offers_can_be_made(studio):
    client, s = studio
    sid = s.song["sections"][0]["id"]
    from synthlab import transitions

    for kind, way, _name, leads in songshelf.RISES:
        r = client.post(
            f"/song/section/{sid}/transition",
            data={"kind": kind, "direction": way, "bars": "1"},
        )
        assert r.status_code == 200, r.text[:200]
        assert transitions.leads_in(kind, way) == leads


def test_a_clip_with_no_lane_named_never_lands_over_another_take(studio):
    client, s = studio
    a, b = (x["id"] for x in s.song["sections"])
    url = "/song/section/{}/clip"
    put = {"clip": "sung line", "own": "1", "at_bar": "1"}
    for sid in (a, a, b):
        assert client.post(url.format(sid), data=put).status_code == 200
    lanes = [[t["track_id"] for t in x["audio"]] for x in s.song["sections"]]
    first, second = lanes[0]
    assert first != second and lanes[1] == [first]  # free there: used again
    assert [t["name"] for t in s.song["tracks"]] == ["sung line", "sung line"]
    # without `own` it is the first audio track, as the library's Place is
    client.post(url.format(a), data={"clip": "sung line", "at_bar": "3"})
    assert s.song["sections"][0]["audio"][-1]["track_id"] == first


def test_a_sound_dropped_under_the_lanes_is_a_new_track(studio):
    client, s = studio
    from synthlab.studio.recipes import RECIPES

    name = RECIPES[0]["name"]
    r = client.post(
        "/song/track/add", data={"kind": "synth", "sound": f"recipes:{name}"}
    )
    assert r.status_code == 200
    (t,) = s.song["tracks"]
    assert t["kind"] == "synth" and t["name"] and t["patch"]["name"]
    assert t["name"] != "Synth 1"
    for gone in ("recipes:no such sound", "nowhere:x"):
        client.post("/song/track/add", data={"kind": "synth", "sound": gone})
    assert len(s.song["tracks"]) == 1
