"""A loop that rests by chance, as audio: one pass of it, its own length, so
it loops — where ▶ plays several passes, each rolled afresh
(`song_model.loop_passes`, `StudioService.render(once=True)`)."""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pytest
from fastapi.testclient import TestClient

from synthlab import sampler
from synthlab.studio import clips, loops
from synthlab.studio.clips import load_clip, read_meta
from synthlab.studio.server import create_app

PERFORM = {"HX-Request": "true", "HX-Current-URL": "http://testserver/view/perform"}
BARS, BPM = 4, 120.0  # four passes are 32 s: over what a clip or a sample holds


@pytest.fixture(params=["beat", "notes"])
def client(request, tmp_path):
    c = TestClient(create_app(data_dir=tmp_path))
    s = c.app.state.studio
    chance = (
        {"drum_hits": {"hat.2": {"p": 0.5}}}
        if request.param == "beat"
        else {"note_chance": {"0": 0.5}}
    )
    s.arrangement = replace(
        s.arrangement,
        bpm=BPM,
        bars=BARS,
        cells=[["A2", 0], ["C3", 4]],
        drums=[["kick", 0], ["hat", 2]],
        drum_bars=1,
        **chance,
    )
    assert c.app.state.svc.render_inputs("perform").passes == 4
    return c


def _seconds(audio, sr) -> float:
    return len(audio) / sr


def test_a_bounce_is_the_loops_own_length_and_the_first_pass(client):
    r = client.post("/clip/bounce", data={"name": "b"}, headers=PERFORM)
    assert r.status_code == 200 and f"{BARS} bars" in r.headers["HX-Trigger"]
    root = client.app.state.studio.data_dir
    audio, sr = load_clip(root, "b")
    assert _seconds(audio, sr) == pytest.approx(BARS * 4 * 60 / BPM, abs=0.01)
    assert read_meta(root, "b")["bars"] == BARS
    played = client.app.state.svc.render("perform").audio()[: len(audio)]
    a, b = np.ravel(audio[: sr * 6]), np.ravel(played[: sr * 6])
    assert np.corrcoef(a, b)[0, 1] > 0.99  # (the level: each its own peak)


def test_a_resample_is_the_loops_own_length(client):
    r = client.post(
        "/fragment/sampler/resample", data={"source": "loop"}, headers=PERFORM
    )
    assert r.status_code == 200 and f"{BARS} bars" in r.headers["HX-Trigger"]
    audio = sampler.get(client.app.state.studio.patch.sampler_sample)
    assert _seconds(audio, sampler.SR) == pytest.approx(BARS * 4 * 60 / BPM, abs=0.01)


def test_a_beat_with_chance_goes_to_the_song_as_audio_at_its_own_bars(tmp_path):
    client = TestClient(create_app(data_dir=tmp_path))
    s = client.app.state.studio
    beat = {
        "drums": [["kick", 0], ["hat", 2]],
        "bars": 1,
        "steps": 16,
        "hits": {"hat.2": {"p": 0.5}},
    }
    name = loops.save_beat(tmp_path, "dusty", beat, s.arrangement)
    r = client.post("/loop/song", data={"name": name, "as": "audio"}, headers=PERFORM)
    assert r.status_code == 200, r.text[:300]
    (section,) = s.song["sections"]
    assert section["bars"] == 1
    made = loops.load(tmp_path, name)["take"]
    bar = 4 * 60 / s.arrangement.bpm
    assert clips.seconds(tmp_path, made) == pytest.approx(bar, abs=0.01)
