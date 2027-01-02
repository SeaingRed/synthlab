"""Long audio in the song's time and through its track's strip
(`song_model._fitted`, `longaudio.stem`).

- a stem that follows the song puts its beats on the song's beats: at another
  tempo, across a section with its own, under a ramp, read at half its tempo;
  the passes join as one recording, and the plan's WAVs are the export;
- a rack, a pan, a send and a lane on its track reach it, a reverb or a
  compressor runs over a pass's end as if there were none, and a song that uses
  none of it keeps its cuts as they were;
- the page and the route: following is a switch, and the bars say so.

Measured on clicks and tones written into the source store. Not proven here:
how a stretched voice sounds."""

from __future__ import annotations

import io
import json
import wave
from itertools import pairwise

import numpy as np
import pytest
from fastapi.testclient import TestClient

from synthlab import effects, stems
from synthlab.audio import wav_bytes
from synthlab.core import SR
from synthlab.stretch import attacks
from synthlab.studio import longaudio, schema, songlive, sources
from synthlab.studio import song_model as sm
from synthlab.studio.server import create_app
from tests.studio.test_song_long import MODEL, audio_song, long, place, post
from tests.studio.test_song_routes import use_song

SRC_BPM = 100.0
SECONDS = 24


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(data_dir=tmp_path)) as c:
        yield c


def source_of(data_dir, audio: np.ndarray) -> str:
    sid = sources.add(data_dir, wav_bytes(audio), "tune.wav")["id"]
    sources.save_stems(data_dir, sid, MODEL, {s: audio for s in stems.SOURCES}, 1.0)
    sources.update_meta(
        data_dir, sid, lambda m: m["user"].update(bpm=SRC_BPM, offset=0.0)
    )
    return sid


def beats(bpm: float = SRC_BPM, seconds: float = SECONDS) -> np.ndarray:
    """A click on every beat but the first."""
    rng = np.random.default_rng(5)
    x = np.zeros(int(seconds * SR))
    m = int(0.05 * SR)
    for k in range(1, int(seconds * bpm / 60)):
        a = int(round(k * 60 / bpm * SR))
        if a + m < len(x):
            x[a : a + m] += rng.normal(size=m) * np.exp(-np.arange(m) / 400) * 0.2
    return np.column_stack([x, x])


def tone(hz: float = 220.0, seconds: float = SECONDS) -> np.ndarray:
    x = 0.3 * np.sin(2 * np.pi * hz * np.arange(int(seconds * SR)) / SR)
    return np.column_stack([x, x])


def clean(song: dict) -> dict:
    return schema.conform(song, schema.nodes().SONG)


def track(song: dict, **fields) -> dict:
    song["tracks"][0].update(fields)
    song.update(clean(song))
    return song


def beat_times(song: dict) -> np.ndarray:
    """Where each beat of the song falls, in samples."""
    out, at = [], 0
    for sec in song["sections"]:
        clock = sm.section_clock(song, sec)
        for _pass in range(sec["repeats"]):
            n = clock.samples(sec["bars"])
            out += [at + clock.at(b) * SR for b in range(int(sec["bars"] * 4))]
            at += n
    return np.array(out)


def off_the_beat(song: dict, mix: np.ndarray, src_beats: int) -> float:
    """The worst distance, in seconds, of a click from its beat."""
    got = attacks(mix)
    want = beat_times(song)[1:src_beats]
    assert len(got) == len(want)
    return float(np.abs(got - want).max() / SR)


# --- in the song's time -------------------------------------------------------------


@pytest.mark.parametrize("bpm", [88.0, 100.0, 125.0])
def test_its_beats_are_the_songs_at_any_tempo(client, tmp_path, bpm):
    song = audio_song((1, 3), (2, 2), bpm=bpm)
    place(song, tmp_path, source_of(tmp_path, beats()), fit=True)
    mix = client.app.state.svc.song_mixdown(song)
    assert off_the_beat(song, mix, 40) < 0.002


def test_a_section_with_its_own_tempo_and_a_ramp_are_followed(client, tmp_path):
    song = audio_song((2, 1), (2, 1), (2, 1), bpm=110.0)
    song["sections"][1]["bpm"] = 90.0
    song["sections"][2]["ramp"] = 140.0
    song = clean(song)
    place(song, tmp_path, source_of(tmp_path, beats()), fit=True)
    assert song["sections"][1]["bpm"] == 90.0 and song["sections"][2]["ramp"] == 140.0
    mix = client.app.state.svc.song_mixdown(song)
    assert off_the_beat(song, mix, 40) < 0.002


def test_a_tempo_read_at_half_is_followed_as_the_double(tmp_path):
    song = audio_song((2, 1), bpm=174.0)
    place(song, tmp_path, source_of(tmp_path, beats()), fit=True, bpm=87.0)
    assert sm.fit_bpm(song, song["long"][0]) == 174.0
    (cut,) = sm.pass_cuts(song)[0][0]
    (o0, s0), (o1, s1) = cut["fit"]
    assert s1 - s0 == o1 - o0  # played as recorded: its tempo is the song's


def test_the_passes_join_as_one_recording(client, tmp_path):
    """A steady tone stretched a pass at a time steps nowhere further than
    the tone itself does from sample to sample."""
    song = audio_song((1, 6), bpm=112.0)
    place(song, tmp_path, source_of(tmp_path, tone()), fit=True)
    svc = client.app.state.svc
    mix = svc.song_mixdown(song)[:, 0]
    gain = svc.song_gain(song)
    step = np.abs(np.diff(tone()[:SR, 0])).max() * gain
    assert np.abs(np.diff(mix)).max() < 1.15 * step
    for (a,), (b,) in pairwise(sm.pass_cuts(song)[0]):
        assert a["fit"][-1][1] == b["fit"][0][1]


def test_the_page_draws_it_in_its_own_bars(tmp_path):
    song = audio_song((4, 1), (4, 1), (4, 1), bpm=120.0)
    place(song, tmp_path, source_of(tmp_path, beats()), fit=True)
    (row,) = longaudio.rows(tmp_path, song)["items"]
    # 24 s at 100 bpm is 10 bars, whatever the song's tempo
    assert (row["own_bars"], row["bars"], row["end_bar"]) == (10, 1, 10)
    assert not row["off"] and not row["cut"]
    sm.trim_long(song, row["id"], 1)
    item = song["long"][0]
    assert item["at_bar"] == 1 and item["start"] == pytest.approx(2.4)


def test_following_is_a_switch_and_absent_when_off(client, tmp_path):
    sid = source_of(tmp_path, beats())
    use_song(client, audio_song((4, 1), bpm=120.0))
    r = post(client, op="add", source=sid, model=MODEL, stems="vocals")
    assert r.status_code == 200
    (item,) = long(client)
    assert item["fit"] is True  # at another tempo, it follows
    assert 'aria-pressed="true"' in r.text and "it drifts" not in r.text
    r = post(client, op="set", id=item["id"], fit="off")
    assert r.status_code == 200 and "it drifts" in r.text
    assert "fit" not in long(client)[0]
    post(client, op="set", id=item["id"], fit="on", bars="2")
    assert long(client)[0]["length"] == pytest.approx(4.8)  # two of ITS bars
    held = client.app.state.studio.song["long"][0]
    held["bpm"] = 0.0
    del held["fit"]
    r = post(client, op="set", id=item["id"], fit="on")
    assert r.status_code == 422 and "fit" not in long(client)[0]


# --- through its track's strip ------------------------------------------------------


def test_a_plain_track_keeps_its_cuts(tmp_path):
    song = audio_song((1, 3), bpm=120.0)
    place(song, tmp_path, source_of(tmp_path, tone()))
    for cuts in sm.pass_cuts(song)[0]:
        assert not {"stem", "fit", "near"} & set(cuts[0])
    assert sm.section_arrangement(song, song["sections"][0]).takes == ()


def test_a_pan_reaches_it(client, tmp_path):
    song = audio_song((1, 2), bpm=120.0)
    place(song, tmp_path, source_of(tmp_path, tone()))
    mix = client.app.state.svc.song_mixdown(track(song, pan=-1.0))
    left, right = np.sqrt(np.mean(np.square(mix), axis=0))
    assert left > 20 * right


@pytest.mark.parametrize("fit", [False, True])
def test_a_reverb_runs_over_a_passs_end(client, tmp_path, fit):
    """Through a room, six passes are what the one long piece of audio gives
    through the same room."""
    unit = {"kind": "reverb", "params": {"mix": 0.5, "decay": 0.6}}
    song = audio_song((1, 6), bpm=120.0)
    fields = {"fit": True, "bpm": 120.0} if fit else {}
    place(song, tmp_path, source_of(tmp_path, beats()), **fields)
    dry = client.app.state.svc
    flat = dry.song_mixdown(song) / dry.song_gain(song)
    song = track(song, fx=[unit])
    got = dry.song_mixdown(song) / dry.song_gain(song)
    from synthlab.studio.fxrack import build_chain

    arr = sm.section_arrangement(song, song["sections"][0]).arr
    want = effects.chain(flat, build_chain(song["tracks"][0]["fx"], arr))
    n = len(got) - 2 * SR // 10
    err = np.sqrt(np.mean(np.square(got[:n] - want[:n])))
    assert err < 0.02 * np.sqrt(np.mean(np.square(want[:n])))


def test_a_compressor_does_not_start_again_at_each_pass(client, tmp_path):
    """A steady tone through a compressor stays steady across the passes."""
    song = audio_song((2, 5), bpm=120.0)
    place(song, tmp_path, source_of(tmp_path, tone()))
    unit = {"kind": "vox_comp", "params": {"threshold": -30.0, "ratio": 8.0}}
    mix = client.app.state.svc.song_mixdown(track(song, fx=[unit]))[:, 0]
    n = sm.section_clock(song, song["sections"][0]).samples(2)
    level = np.sqrt(np.convolve(mix**2, np.ones(1002) / 1002, "valid"))
    for k in range(1, 5):
        near = level[k * n - 4000 : k * n + 4000]
        assert near.max() < 1.06 * near.min()


def test_where_it_ends_its_room_rings_on(client, tmp_path):
    song = audio_song((1, 4), bpm=120.0)
    place(song, tmp_path, source_of(tmp_path, tone()), length=4.0)
    unit = {"kind": "reverb", "params": {"mix": 0.6, "decay": 0.7}}
    mix = client.app.state.svc.song_mixdown(track(song, fx=[unit]))
    after = mix[4 * SR + 2000 : 4 * SR + 12000]
    assert np.abs(after).max() > 1e-3


def test_a_send_and_a_lane_reach_it(client, tmp_path):
    from synthlab.studio import mixer
    from synthlab.studio.curves import send_target

    song = audio_song((1, 2), (1, 1), bpm=120.0)
    place(song, tmp_path, source_of(tmp_path, tone()))
    svc = client.app.state.svc
    rid = mixer.slot_return(song, 0, make=True)
    song = clean(song)
    dry = svc.song_mixdown(song) / svc.song_gain(song)
    sent = track(json.loads(json.dumps(song)), sends={rid: 0.8})
    wet = svc.song_mixdown(sent) / svc.song_gain(sent)
    assert np.sqrt(np.mean(np.square(wet - dry))) > 0.01
    # a fade on its row in the second section, which holds no take at all
    faded = json.loads(json.dumps(song))
    sm.set_lane(faded, "s2", "ta", "gain", [[0.0, 0.8], [1.0, 0.0]])
    faded = clean(faded)
    assert sm.section_lanes(faded, faded["sections"][1])
    mix = svc.song_mixdown(faded)
    assert np.abs(mix[-3000:]).max() < 0.1 * np.abs(mix[:SR]).max()
    thrown = json.loads(json.dumps(song))
    sm.set_lane(thrown, "s2", "ta", send_target(rid), [[0.0, 0.0], [1.0, 1.0]])
    wet = svc.song_mixdown(clean(thrown)) / svc.song_gain(clean(thrown))
    n = 2 * sm.section_clock(song, song["sections"][0]).samples(1)
    assert np.allclose(wet[:n], dry[:n], atol=1e-9)
    assert np.abs(wet[n:] - dry[n:]).max() > 0.01


def test_the_plan_is_the_export_through_a_rack_and_in_the_songs_time(client, tmp_path):
    song = audio_song((1, 3), (2, 1), bpm=120.0)
    place(song, tmp_path, source_of(tmp_path, beats()), fit=True)
    unit = {"kind": "delay", "params": {"mix": 0.4}}
    use_song(client, track(song, fx=[unit], pan=0.3))
    plan = client.get("/song/plan.json").json()
    pieces = []
    for sec in plan["sections"]:
        for url in sec["pass_urls"]:
            with wave.open(io.BytesIO(client.get(url).content)) as w:
                raw = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2")
            pieces.append(raw.reshape(-1, 2) / 32767.0)
    export = client.app.state.svc.song_mixdown(client.app.state.studio.song)
    assert np.max(np.abs(np.concatenate(pieces) - export)) < 1.0 / 32000


def test_the_live_mixers_track_is_the_mixs(client, tmp_path):
    """The live source of the track, with its rack, is its stem in the mix."""
    song = audio_song((1, 3), bpm=120.0)
    place(song, tmp_path, source_of(tmp_path, beats()), fit=True)
    song = track(song, fx=[{"kind": "reverb", "params": {"mix": 0.4}}])
    bare, _ref = songlive.song_of(song)
    svc = client.app.state.svc
    n = sm.section_clock(song, song["sections"][0]).samples(1)
    keys = set()
    out = np.zeros((4 * n, 2))
    for at in range(3):
        parts = songlive.parts_of(bare, 0, at)
        keys.add(songlive.track_keys(bare, 0, at, parts, tmp_path)["ta"])
        y = songlive.track_audio(bare, 0, at, "ta", clip_root=tmp_path)
        out[at * n : at * n + len(y)] += y
    assert len(keys) == 3
    mix = svc.song_mixdown(song) / svc.song_gain(song)
    # (the mix's first pass also hears nothing before it)
    assert np.allclose(out[: 3 * n], mix, atol=1e-6)
