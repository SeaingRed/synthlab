"""A loop of notes that carries a beat too (`loops.py`, `drums`).

Held here: the field is absent when unset (an older loop re-saves byte for
byte) and hostile values never get in; saving the layer with the drum
grid's beat, adding one to a loop and taking it out; the row (its "+ beat",
its bars, its sparkline); ▷ renders notes and beat and never the keys' take;
Edit opens both grids and each saves back to its half, one Ctrl+Z; Quantise
leaves the beat; → Song lands each half on its own track, over a section and
on the drums track too; the launcher plays each lane's half.

Nobody has listened: renders are compared, never judged.
"""

from __future__ import annotations

import json
from dataclasses import replace

import numpy as np
import pytest
from fastapi.testclient import TestClient

from synthlab.studio import looplib, loops, schema
from synthlab.studio.server import create_app
from tests.studio.test_loops import _take


def _hx(view: str) -> dict:
    return {"HX-Request": "true", "HX-Current-URL": f"http://testserver/view/{view}"}


PERFORM, SONG = _hx("perform"), _hx("song")
BEAT = {
    "name": "Techno",
    "bars": 2,
    "steps_per_bar": 16,
    "steps": [["kick", 0], ["kick", 8], ["kick", 16], ["clap", 20]],
}


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(data_dir=tmp_path)) as c:
        s = c.app.state.studio
        s.arrangement = replace(
            s.arrangement, bars=1, steps_per_bar=16, cells=[["A1", 0], ["C2", 4]]
        )
        s.apply_pattern(BEAT)
        yield c


def _st(client):
    return client.app.state.studio


def _both(client, name="both", drums=BEAT) -> str:
    s = _st(client)
    return loops.save(s.data_dir, name, s.arrangement, s.sound_payload(), drums=drums)


def _hits(beat: dict) -> set:
    return {(v, int(st)) for v, st in beat["steps"]}


def post(client, url, headers=PERFORM, **data):
    r = client.post(url, data=data, headers=headers)
    assert r.status_code == 200, r.text[:300]
    return r


def refused(client, url, why, headers=PERFORM, **data) -> None:
    r = client.post(url, data=data, headers=headers)
    assert r.status_code == 422 and why in r.text, r.text[:300]


# --- the file ----------------------------------------


def test_absent_when_unset_and_an_older_loop_saves_back_byte_for_byte(client):
    s = _st(client)
    loops.save(s.data_dir, "plain", s.arrangement, s.sound_payload())
    path = s.data_dir / "loops" / "plain.json"
    was = path.read_bytes()
    assert b'"drums":{' not in was and "drums" not in json.loads(was)
    assert loops.load(s.data_dir, "plain")["drums"] is None
    assert loops.update(s.data_dir, "plain", star=False)
    assert path.read_bytes() == was


@pytest.mark.parametrize(
    "bad", [7, "x", [], {}, {"steps": []}, {"steps": [["nope", 3], ["kick", -4]]}]
)
def test_a_beat_that_is_none_is_dropped_on_read(client, bad):
    s = _st(client)
    name = _both(client)
    path = s.data_dir / "loops" / f"{name}.json"
    path.write_text(json.dumps(json.loads(path.read_text()) | {"drums": bad}))
    got = loops.load(s.data_dir, name)
    assert got["kind"] == "notes" and not got["drums"] and got["lane"]["cells"]


def test_only_a_loop_of_notes_carries_one():
    node = schema.nodes().LOOP
    for own in ({"beat": BEAT}, {"idea": ["a", None, None, None, None]}):
        assert "drums" not in schema.conform(own | {"drums": BEAT}, node)
    assert schema.conform({"drums": BEAT}, node)["drums"]["bars"] == 2


# --- keeping one ----------------------------------------


def test_the_layer_is_saved_with_the_beat_and_both_grids_edit_it(client):
    s = _st(client)
    r = post(client, "/loop/save", lane="1", bars="1", beat="1", loop="riff")
    assert "and its beat" in r.headers["HX-Trigger"]
    got = loops.load(s.data_dir, "riff")
    assert got["kind"] == "notes" and _hits(got["drums"]) == _hits(BEAT)
    assert s.loop_edit_of()["name"] == s.loop_edit_of(s.DRUM_LANE)["name"] == "riff"
    # without it, a loop is its notes alone, as ever
    post(client, "/loop/save", lane="1", bars="1", loop="plain")
    assert loops.load(s.data_dir, "plain")["drums"] is None
    s.arrangement = replace(s.arrangement, drums=[])
    refused(client, "/loop/save", "empty", lane="1", bars="1", beat="1", loop="no")
    assert not loops.exists(s.data_dir, "no")


def test_a_beat_is_added_to_a_loop_and_taken_out(client):
    s = _st(client)
    loops.save(s.data_dir, "riff", s.arrangement, s.sound_payload())
    post(client, "/loop/drums", name="riff", on="1")
    assert _hits(loops.load(s.data_dir, "riff")["drums"]) == _hits(BEAT)
    post(client, "/loop/drums", name="riff", on="0")
    got = loops.load(s.data_dir, "riff")
    assert got["drums"] is None and got["lane"]["cells"]
    # a loop in another meter, and a beat, are refused in words
    three = replace(s.arrangement, meter="3/4", steps_per_bar=12)
    loops.save(s.data_dir, "waltz", three, None)
    refused(client, "/loop/drums", "3/4", name="waltz", on="1")
    loops.save_beat(s.data_dir, "techno", BEAT, s.arrangement)
    refused(client, "/loop/drums", "Only a loop of notes", name="techno", on="1")


# --- the row, and what ▷ plays ----------------------------------------


def test_the_row_says_so_and_draws_both(client):
    s = _st(client)
    _both(client)
    loops.save(s.data_dir, "plain", s.arrangement, s.sound_payload())
    rows = {r["name"]: r for r in looplib.rows(s.data_dir)}
    r = rows["both"]
    assert "+ beat" in r["detail"] and "+ beat" in r["find"]
    assert r["what"] == "notes" and r["bars"] == 2  # until the two come round
    assert r["lane_bars"] == [1, 2] and r["roll"]["w"] == 32
    notes = loops.roll_of(loops.load(s.data_dir, "both")["lane"])
    assert r["roll"]["d"].count("M") == 2 * notes["d"].count("M") + len(BEAT["steps"])
    assert r["roll"]["h"] > notes["h"]
    assert "+ beat" not in rows["plain"]["detail"]
    html = client.get("/view/perform").text
    assert html.count("data-with-beat") >= 1 and "Take its beat out" in html


def test_a_listen_renders_notes_and_beat_never_the_keys_take(client):
    s = _st(client)
    s.arrangement = replace(s.arrangement, bpm=120.0)
    _take(client)
    own = post(client, "/loop/preview", name="keys-1").headers["X-Preview-Url"]
    assert own == "/clip/keys-1.wav"
    post(client, "/loop/drums", name="keys-1", on="1")
    r = post(client, "/loop/preview", name="keys-1")
    url = r.headers["X-Preview-Url"]
    assert url.startswith("/preview/") and "X-Preview-Gain" in r.headers
    assert client.get(url).status_code == 200
    assert loops.load(s.data_dir, "keys-1")["take"] == "keys-1"  # kept, its keys
    row = next(x for x in looplib.rows(s.data_dir) if x["name"] == "keys-1")
    assert row["audio"] == "keys-1" and row["heard"] == ""


def test_its_audio_is_as_long_as_both_and_holds_the_beat(client):
    from synthlab.studio.clips import load_clip

    s = _st(client)
    s.arrangement = replace(s.arrangement, bpm=120.0)
    _both(client)
    data = {"name": "both", "bpm": "120", "meter": "4/4"}
    r = post(client, "/loop/board-render", **data)
    assert r.headers["X-Board-Bars"] == "2"
    audio, sr = load_clip(s.data_dir, "both")
    assert len(audio) == pytest.approx(4.0 * sr, abs=sr // 10)
    # bar 2 has the kick on its first beat where the notes rest no less
    plain = loops.save(s.data_dir, "alone", s.arrangement, s.sound_payload())
    post(client, "/loop/board-render", **(data | {"name": plain}))
    assert not np.allclose(load_clip(s.data_dir, "alone")[0][:sr], audio[:sr])


# --- editing back ----------------------------------------


def test_edit_opens_both_and_each_grid_saves_its_half(client):
    s = _st(client)
    _both(client)
    s.arrangement = replace(s.arrangement, cells=[["E2", 2]], drums=[["clap", 3]])
    was = s.pattern_snapshot()["arr"]
    post(client, "/loop/edit", name="both")
    assert {tuple(x) for x in s.arrangement.drums} == _hits(BEAT)
    assert s.loop_edit_of(s.DRUM_LANE)["name"] == "both"
    lane = loops.load(s.data_dir, "both")["lane"]
    # the beat moves: its half alone is written, and no Quantise asks first
    s.arrangement = replace(s.arrangement, drums=[["snare", 4]])
    assert s.mirror_loop_edit()
    got = loops.load(s.data_dir, "both")
    assert got["kind"] == "notes" and _hits(got["drums"]) == {("snare", 4)}
    assert got["drums"]["name"] == "Techno" and not got["edited"]
    assert got["lane"] == lane
    # the notes move: the beat stays
    s.arrangement = replace(s.arrangement, cells=[["A1", 8]])
    assert s.mirror_loop_edit()
    got = loops.load(s.data_dir, "both")
    assert got["lane"]["cells"] == [["A1", 8]] and _hits(got["drums"]) == {("snare", 4)}
    # one Ctrl+Z puts both grids back, and ends both
    assert s.pop_pattern_undo() is None
    now = s.pattern_snapshot()["arr"]
    assert now["cells"] == was["cells"] and now["drums"] == was["drums"]
    assert not s.loop_edit


def test_done_ends_both_and_a_loop_without_one_leaves_the_drums(client):
    s = _st(client)
    _both(client)
    loops.save(s.data_dir, "plain", s.arrangement, s.sound_payload())
    post(client, "/loop/edit", name="both")
    post(client, "/loop/edit/done")
    assert not s.loop_edit
    s.arrangement = replace(s.arrangement, drums=[["clap", 3]])
    post(client, "/loop/edit", name="plain")
    assert [list(x) for x in s.arrangement.drums] == [["clap", 3]]
    assert s.loop_edit_of(s.DRUM_LANE) is None


def test_quantise_and_rename_leave_the_beat(client):
    s = _st(client)
    _take(client)
    post(client, "/loop/drums", name="keys-1", on="1")
    post(client, "/loop/quantise", name="keys-1", steps="8", strength="100")
    post(client, "/loop/rename", name="keys-1", new="renamed")
    got = loops.load(s.data_dir, "renamed")
    assert got["lane"]["steps_per_bar"] == 8 and _hits(got["drums"]) == _hits(BEAT)


# --- the song ----------------------------------------


def _kinds(song: dict, sec: dict) -> dict:
    """{track kind: the pattern it plays there}."""
    kinds = {t["id"]: t["kind"] for t in song["tracks"]}
    pool = song["patterns"]
    return {kinds[t]: pool[p] for t, p in sec["cells"].items() if p is not None}


def test_to_song_its_beat_on_the_drums_its_notes_on_a_synth(client):
    s = _st(client)
    _both(client)
    r = post(client, "/loop/song", headers=SONG, name="both")
    assert "its beat on the drums track" in r.headers["HX-Trigger"]
    sec = s.song["sections"][-1]
    got = _kinds(s.song, sec)
    assert sec["bars"] == 2
    assert {(v, int(st)) for v, st in got["drums"]["drums"]} == _hits(BEAT)
    assert {tuple(c[:2]) for c in got["synth"]["cells"]} == {("A1", 0), ("C2", 4)}
    # the same again is asked about, not doubled
    n = len(s.song["sections"])
    client.post("/loop/song", data={"name": "both"}, headers=SONG)
    assert len(s.song["sections"]) == n


def test_over_a_section_the_beat_goes_where_the_drums_are_silent(client):
    s = _st(client)
    _both(client)
    loops.save(s.data_dir, "plain", s.arrangement, s.sound_payload())
    post(client, "/loop/song", headers=SONG, name="plain")
    sid = s.song["sections"][-1]["id"]
    post(client, "/loop/song", headers=SONG, name="both", section_id=sid, layer="1")
    sec = s.song["sections"][-1]
    assert _kinds(s.song, sec)["drums"]["drums"]
    # one that plays a beat keeps it, and the toast says where the other is
    kit = next(t["id"] for t in s.song["tracks"] if t["kind"] == "drums")
    mine = sec["cells"][kit]
    other = BEAT | {"steps": [["snare", 1]]}
    _both(client, "other", other)
    data = {"name": "other", "section_id": sid, "layer": "1"}
    r = post(client, "/loop/song", headers=SONG, **data)
    assert "stayed out" in r.headers["HX-Trigger"]
    assert s.song["sections"][-1]["cells"][kit] == mine
    # dropped on the drums track it is its beat
    data = {"name": "other", "section_id": sid, "track_id": kit}
    post(client, "/loop/song", headers=SONG, **data)
    pid = s.song["sections"][-1]["cells"][kit]
    assert [x[0] for x in s.song["patterns"][pid]["drums"]] == ["snare"]


def test_as_audio_it_is_rendered_and_its_take_stays_its_keys(client):
    s = _st(client)
    _take(client)
    post(client, "/loop/drums", name="keys-1", on="1")
    post(client, "/loop/song", headers=SONG, name="keys-1", **{"as": "audio"})
    clip = s.song["sections"][-1]["audio"][0]["clip"]
    assert clip != "keys-1" and loops.load(s.data_dir, "keys-1")["take"] == "keys-1"


# --- the launcher ----------------------------------------


def test_a_slot_plays_its_lanes_half_and_a_scene_both(client):
    s = _st(client)
    _both(client)
    at = {"lane": "1", "row": "0", "name": "both"}
    r = post(client, "/fragment/perform/slot/place", **at)
    assert "its beat in the drums" in r.headers["HX-Trigger"]
    assert s.slot_at(1, 0) == s.slot_at(s.DRUM_LANE, 0) == "both"
    s.arrangement = replace(s.arrangement, cells=[], drums=[])
    post(client, "/fragment/perform/scene/launch", row="0")
    assert {tuple(x) for x in s.arrangement.drums} == _hits(BEAT)
    assert sorted(c[0] for c in s.layers[1]["cells"] if int(c[1]) < 16) == ["A1", "C2"]
    # an edit of the beat there is the loop's
    s.arrangement = replace(s.arrangement, drums=[["snare", 4]])
    s.mirror_loop_edit()
    got = loops.load(s.data_dir, "both")
    assert got["kind"] == "notes" and _hits(got["drums"]) == {("snare", 4)}
    # a loop of notes alone still does not go in the drums
    loops.save(s.data_dir, "plain", s.arrangement, s.sound_payload())
    at = {"lane": "4", "row": "1", "name": "plain"}
    refused(client, "/fragment/perform/slot/place", "goes in a layer of notes", **at)
    # the scene as a section: each half on its track, once
    post(client, "/fragment/perform/scene/song", row="0")
    got = _kinds(s.song, s.song["sections"][-1])
    assert set(got) == {"drums", "synth"}


def test_one_ctrl_z_takes_a_dropped_loop_out_of_both_slots(client):
    s = _st(client)
    _both(client)
    post(client, "/fragment/perform/slot/place", lane="0", row="0", name="both")
    assert s.pop_pattern_undo() is None
    assert not s.slot_at(0, 0) and not s.slot_at(s.DRUM_LANE, 0)
