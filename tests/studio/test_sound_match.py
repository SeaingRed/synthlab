"""A sound put on a song's lane plays as loud as the one it replaces, and the
song holds its level through an edit (studio docs/song.md, "A sound tried on a
lane")."""

from __future__ import annotations

import copy

import numpy as np
import pytest

from synthlab.studio import song_model as sm
from synthlab.studio import songlive, soundmatch
from synthlab.studio.service.song import FIRST_GAIN
from tests.studio import test_song_routes as sr

client = sr.client  # Intro (s1): Beat + Riff; Verse (s2): Beat + Riff + Hook
QUIET, LOUD = "recipes:Reverse Crash", "recipes:Log Drum Bass"


def put(client, sound, browse="", at="s1"):
    r = client.post(
        "/song/track/t1/sound", data={"sound": sound, "browse": browse, "at": at}
    )
    assert r.status_code == 200, r.text[:200]
    return r


def track(client, tid="t1"):
    return next(t for t in sr.song(client)["tracks"] if t["id"] == tid)


def heard(client) -> soundmatch.Level:
    svc = client.app.state.svc
    song = copy.deepcopy(svc.state.song)
    got = soundmatch.measure(song, 0, "t1", stems=svc.stems, root=svc.data_dir)
    return soundmatch.raised(got, track(client).get("trim", 0.0))


def test_a_trim_reaches_the_target_but_never_runs_the_peak_away():
    lvl = soundmatch.Level
    assert soundmatch.trim_for(lvl(-14, -2), lvl(-20, -12)) == 6.0
    assert soundmatch.trim_for(lvl(-20, -12), lvl(-14, -2)) == -6.0
    # short and sharp: held where its peak passes the old one's by PEAK_OVER
    assert soundmatch.trim_for(lvl(-14, -3), lvl(-34, -10)) == 10.0
    assert soundmatch.trim_for(lvl(-14, 0), lvl(-60, -50)) == soundmatch.LIMIT
    assert soundmatch.trim_for(None, lvl(-14, 0)) == 0.0
    assert soundmatch.trim_for(lvl(-14, 0), None) == 0.0


def test_a_swapped_sound_is_as_loud_as_the_one_before_and_the_fader_stays(client):
    before, gain = heard(client), track(client)["gain"]
    put(client, LOUD)
    t, after = track(client), heard(client)
    assert t["trim"] and t["gain"] == gain
    assert abs(after.lufs - before.lufs) < 0.2 or after.peak == pytest.approx(
        before.peak + soundmatch.PEAK_OVER, abs=0.1
    )


def test_a_browse_matches_every_sound_to_the_one_it_began_on(client):
    put(client, LOUD, browse="b1")
    first = track(client)["trim"]
    put(client, QUIET, browse="b1")  # a limit may stop this one short
    put(client, LOUD, browse="b1")
    assert track(client)["trim"] == first
    client.post("/song/undo")  # one step: the sound and the level from before
    assert "trim" not in track(client)


def test_the_trim_is_past_the_chain_in_the_mix_and_live_alike(client):
    svc = client.app.state.svc
    song = copy.deepcopy(svc.state.song)
    t1 = next(t for t in song["tracks"] if t["id"] == "t1")
    plain = sm.section_arrangement(song, song["sections"][0])
    t1["trim"] = -6.0
    parts = sm.section_arrangement(song, song["sections"][0])
    (own,) = [v for v in parts.mix.values() if "gain" in v]
    assert own["gain"] == pytest.approx(10 ** (-6 / 20)) and not any(
        "gain" in v for v in plain.mix.values()
    )
    # the live stem is the one without it: the page applies it
    m = songlive.manifest(song, [], 0, 0, 1.0, svc.data_dir)
    row = next(t for t in m["tracks"] if t["id"] == "t1")
    del t1["trim"]
    was = songlive.manifest(song, [], 0, 0, 1.0, svc.data_dir)
    old = next(t for t in was["tracks"] if t["id"] == "t1")
    assert row["url"] == old["url"] and row["trim"] == pytest.approx(0.501, abs=1e-3)
    assert old["trim"] == 1.0


def test_the_answer_is_the_sound_button_not_the_playlist(client):
    r = put(client, LOUD)
    assert 'id="pill-t1"' in r.text and "Log Drum Bass" in r.text
    assert 'id="song-arranger"' not in r.text and 'id="clip-library"' not in r.text


def test_a_swap_overtaken_while_it_is_measured_changes_nothing(client, monkeypatch):
    real, calls = soundmatch.measure, []

    def slow(*a, **k):
        if not calls:
            calls.append(1)
            put(client, LOUD, browse="b2")  # a newer one, whole, meanwhile
        return real(*a, **k)

    monkeypatch.setattr(soundmatch, "measure", slow)
    r = client.post("/song/track/t1/sound", data={"sound": QUIET, "browse": "b2"})
    assert r.status_code == 204
    assert track(client)["patch"]["name"] == "Log Drum Bass"


def test_a_lane_with_no_block_takes_a_sound_as_it_is(client):
    song = client.app.state.svc.state.song
    for sec in song["sections"]:
        sec["cells"].pop("t1", None)
    put(client, LOUD)
    assert "trim" not in track(client)


def test_the_mix_page_turns_the_match_off(client):
    put(client, LOUD)
    assert client.post("/song/mix/strip/t1", data={"trim": "0"}).status_code == 200
    assert "trim" not in track(client)


def test_the_song_keeps_its_level_when_a_track_comes_or_a_name_changes(client):
    svc = client.app.state.svc
    assert client.get("/song/live/s1.json").json()["gain"] == FIRST_GAIN
    gain = client.get("/song/plan.json").json()["gain"]
    assert not np.isclose(gain, FIRST_GAIN)
    n = len(sr.song(client)["tracks"])
    client.post("/song/track/add", data={"kind": "synth"})
    assert len(sr.song(client)["tracks"]) == n + 1
    assert client.get("/song/live/s1.json").json()["gain"] == gain
    assert svc.song_memo.get(svc._level_key(svc.state.song))["gain"] == gain
