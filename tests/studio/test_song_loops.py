"""The user's own loops on the Song page (studio `docs/song.md`, "The loop
shelf" and "A loop's audio"): laid over a section, in time with the song,
going round; a loop with no notes goes in as its audio."""

from __future__ import annotations

import json
import re
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from synthlab.core import SR
from synthlab.studio import arrange, clips, looplib, loops, songops
from synthlab.studio import song_model as sm
from synthlab.studio.server import create_app
from synthlab.studio.state import Arrangement
from synthlab.synth import Patch

SONG = {"HX-Request": "true", "HX-Current-URL": "http://testserver/view/song"}


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    return TestClient(create_app(data_dir=tmp_path))


def _st(client):
    return client.app.state.studio


def _tone(bars: float, bpm: float, hz: float = 220.0) -> np.ndarray:
    n = int(round(bars * 240.0 / bpm * SR))
    x = 0.3 * np.sin(2 * np.pi * hz * np.arange(n) / SR)
    return np.column_stack([x, x])


def _loop(s, name, cells=(), *, bars=1, bpm=100.0, audio=0.0, sound="Acid"):
    """A saved loop: its notes, and `audio` bars of a tone as its take."""
    arr = replace(
        s.arrangement, bars=bars, steps_per_bar=16, cells=[list(c) for c in cells]
    )
    arr = replace(arr, bpm=bpm)
    pay = {
        "format": 2,
        "patch": Patch(name=sound).to_json(),
        "layers": [],
        "main_fx": [],
        "curves": {},
    }
    kept = loops.save(s.data_dir, name, arr, pay)
    if audio:
        clips.save_clip(s.data_dir, f"{name} take", _tone(audio, bpm), cap=90.0)
        loops.update(s.data_dir, kept, take=f"{name} take")
    return kept


def _section(s, bars=4) -> str:
    song = json.loads(json.dumps(s.song))
    sid = sm.add_section(song, "A", bars)
    s.edit_song(lambda out: out.update(song), label="test")
    return sid


def _post(client, **form):
    r = client.post("/loop/song", data=form, headers=SONG)
    said = json.loads(r.headers.get("HX-Trigger") or "{}")
    return r, said.get("studio-toast", {}).get("message", "")


def test_a_loop_with_no_notes_goes_in_as_its_audio(client):
    s = _st(client)
    name = _loop(s, "hum", bars=2, bpm=100, audio=2)
    r, said = _post(client, name=name, **{"as": "pattern"})
    assert r.status_code == 200 and "as audio" in said
    sec = s.song["sections"][0]
    assert not any(sec["cells"].values())
    (take,) = sec["audio"]
    assert (take["fit"], take["turn"], sec["bars"]) == (100.0, 2, 2)


def test_a_loop_with_no_notes_and_no_audio_is_refused(client):
    s = _st(client)
    r, _said = _post(client, name=_loop(s, "empty"))
    assert r.status_code == 422 and not s.song["sections"]


def test_layering_never_replaces_what_plays(client):
    s = _st(client)
    sid = _section(s)
    one = _loop(s, "one", [["C3", 0]], sound="Bass")
    two = _loop(s, "two", [["E3", 4]], sound="Bass")
    for name in (one, two):
        r, _ = _post(client, name=name, section_id=sid, layer="1", **{"as": "auto"})
        assert r.status_code == 200
    (sec,) = s.song["sections"]
    assert len([p for p in sec["cells"].values() if p]) == 2
    names = [t["name"] for t in s.song["tracks"]]
    assert names[0] == "Bass" and len(set(names)) == 2


def test_layered_audio_follows_the_tempo_and_fills_the_section(client):
    s = _st(client)
    sid = _section(s, bars=8)
    name = _loop(s, "looper A 3", bars=2, bpm=100, audio=2, sound="Soft Sub")
    r, said = _post(client, name=name, section_id=sid, at_bar="4", layer="1")
    assert r.status_code == 200 and "×2" in said
    (take,) = s.song["sections"][0]["audio"]
    assert (take["at_bar"], take["turn"], take["turns"]) == (4, 2, 2)
    assert s.song["tracks"][-1]["name"] == "Soft Sub"
    # ... and a second one, over the same bars, has a lane of its own
    _post(client, name=name, section_id=sid, layer="1")
    assert len({a["track_id"] for a in s.song["sections"][0]["audio"]}) == 2


def test_a_longer_take_than_its_grid_goes_round_in_the_bars_it_has(client):
    s = _st(client)
    name = _loop(s, "long", bars=4, bpm=120, audio=6)
    _post(client, name=name, **{"as": "audio"})
    sec = s.song["sections"][0]
    assert sec["audio"][0]["turn"] == 6 and sec["bars"] == 6


def test_the_render_stretches_and_repeats_in_time(tmp_path):
    """A 2-bar loop at 100 bpm, three times round at 125: silent after, a
    whole turn on every 2 bars, its pitch kept."""
    clips.save_clip(tmp_path, "t", _tone(2, 100))
    clip = {"clip": "t", "at_bar": 1, "gain": 1.0, "fit": 100.0, "turn": 2, "turns": 3}
    arr = Arrangement(bars=8, bpm=125.0, clips=[clip])
    y = arrange.build_clips_song(arr, tmp_path, ("synth",)).render(normalize=0)
    y = np.asarray(y)[:, 0]
    bar = 240.0 / 125.0 * SR
    level = [
        float(np.abs(y[int(b * bar) + 900 : int((b + 1) * bar) - 900]).max())
        for b in range(8)
    ]
    assert level[0] < 1e-6 and level[7] < 1e-6
    assert min(level[1:7]) > 0.25
    seg = y[int(1.2 * bar) : int(1.2 * bar) + SR // 2]
    peak = np.argmax(np.abs(np.fft.rfft(seg * np.hanning(len(seg))))) * 2.0
    assert abs(peak - 220.0) <= 2.0


def test_a_plain_take_keeps_its_record(client):
    """No new field on a take that is no loop: no saved song or key moves."""
    s = _st(client)
    sid = _section(s)
    clips.save_clip(s.data_dir, "riser", _tone(1, 120))
    client.post(f"/song/section/{sid}/clip", data={"clip": "riser"}, headers=SONG)
    assert set(s.song["sections"][0]["audio"][0]) == {
        "track_id",
        "clip",
        "at_bar",
        "gain",
    }


def test_the_take_edge_sets_its_turns_and_fit_can_be_turned_off(client):
    s = _st(client)
    sid = _section(s, bars=8)
    name = _loop(s, "hum", bars=2, bpm=100, audio=2)
    _post(client, name=name, section_id=sid, layer="1")
    take = s.song["sections"][0]["audio"][0]
    here = {"section_id": sid, "track_id": take["track_id"], "clip": take["clip"]}
    here["at_bar"] = "0"
    for more in ({"op": "turns", "turns": "3"}, {"op": "fit", "on": "0"}):
        r = client.post("/song/take/edit", data=here | more, headers=SONG)
        assert r.status_code == 200, r.text
    take = s.song["sections"][0]["audio"][0]
    assert take["turns"] == 3 and "fit" not in take


def test_a_cut_between_turns_gives_each_part_its_own():
    take = {
        "track_id": "a",
        "clip": "t",
        "at_bar": 0,
        "gain": 1.0,
        "turn": 2,
        "turns": 4,
    }
    assert sm.cut_take(take, 0, 4)["turns"] == 2
    right = sm.cut_take(take, 4, 4)
    assert (right["at_bar"], right["turns"]) == (0, 2)
    song = sm.new_song(120.0, "C3", "minor")
    tid = sm.add_track(song, "audio", "Audio")
    sid = sm.add_section(song, "A", 8)
    sm.place_take(song, sid, tid, "t", 0, turn=2, turns=4)
    with pytest.raises(sm.SongError):
        songops.cut(song, 3, take_bars={"t": 2.0})
    songops.cut(song, 4, take_bars={"t": 2.0})
    assert [s["audio"][0]["turns"] for s in song["sections"]] == [2, 2]


def test_a_loop_put_on_the_song_says_where_and_draws_its_waveform(client):
    s = _st(client)
    sid = _section(s, 4)
    name = _loop(s, "hum", bars=2, bpm=100, audio=2)
    r, _ = _post(client, name=name, section_id=sid, layer="1")
    take = s.song["sections"][0]["audio"][0]
    said = json.loads(r.headers["HX-Trigger"])["loop-placed"]
    assert said == {"section": sid, "tracks": [take["track_id"]]}
    html = client.get("/view/song").text
    chip = html[html.index('class="take-chip') :][:900]
    url = re.search(r"--wave: url\('([^']+)'\)", chip).group(1)
    assert "is-loop" in chip and 'data-turn="2"' in chip
    pic = client.get(url.replace("&amp;", "&"))
    assert pic.status_code == 200 and pic.text.startswith("<svg")
    assert "immutable" in pic.headers["cache-control"]
    # the same loop is on the shelf, and a pad of the jam
    shelf = html[html.index('id="song-shelf"') :]
    assert 'data-is="audio"' in shelf[: shelf.index("</li>")]
    assert f'id="jam-pad-{sid}-{take["track_id"]}"' in html


def test_a_loop_dropped_under_the_lanes_gets_a_lane_of_its_own(client):
    s = _st(client)
    one, two = _section(s, 4), _section(s, 4)
    for name in ("hum", "haw"):
        _loop(s, name, bars=2, bpm=100, audio=2)
    for name, sid in (("hum", one), ("haw", two), ("hum", two)):
        _post(client, name=name, section_id=sid, layer="1")
    lanes = [t["id"] for t in s.song["tracks"] if t["kind"] == "audio"]
    on = [[a["track_id"] for a in x["audio"]] for x in s.song["sections"]]
    # each loop its own lane, and the same loop again on the lane it has
    assert len(lanes) == 2 and on == [[lanes[0]], [lanes[1], lanes[0]]]


def test_a_silent_clip_is_a_flat_line_not_an_error(client):
    clips.save_clip(_st(client).data_dir, "hush", np.zeros((4410, 2)), cap=5.0)
    assert client.get("/clip/hush/wave.svg?f=1").status_code == 200


def test_the_shelf_calls_a_looper_loop_by_its_sound():
    assert looplib.shelf_name("looper A 27", "looper A 27", "Lush Strings") == (
        "Lush Strings",
        "A27",
    )
    assert looplib.shelf_name("riff", "riff", "Acid") == ("riff", "")
