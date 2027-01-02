"""A section's send lanes (a throw): `send:<return id>` on a track of any
kind (studio docs/song.md, "Automation"; docs/song-render-export.md, "The
mixer"). Pinned: in its section the lane is the send and the strip's level
plays everywhere else; a flat lane is the strip's own send sample for sample;
no lane, no change of key; the stems still sum to the mix; a return removed
takes its lanes with it; and the live mixer gets the same values."""

from __future__ import annotations

import json

import numpy as np
import pytest
from fastapi.testclient import TestClient

from synthlab.studio import mixer, render, schema, songlive
from synthlab.studio import song_model as sm
from synthlab.studio.render import STEM_ATOL, StemCache, section_key
from synthlab.studio.server import create_app
from tests.studio.test_mixer_render import (
    ECHO,
    RID,
    ROOM,
    _bus,
    _clean,
    _stems,
    _track,
)
from tests.studio.test_song_automation import _only, _parts, _rms, _sec, _song
from tests.studio.test_song_routes import post, refused, song, trigger, use_song

LANE = f"send:{RID}"
RISE = [[0.0, 0.0], [0.5, 0.0], [1.0, 1.0]]


def _sent(units=ECHO, points=RISE, **sends) -> tuple[dict, str, dict]:
    s, sid, ids = _song()
    _only(s, ids, "lead")
    _bus(s, units)
    if sends:
        _track(s, ids["lead"])["sends"] = {RID: sends["level"]}
    sm.set_lane(s, sid, ids["lead"], LANE, points)
    return s, sid, ids


# --- the render -------------------------------------------------------------------


def test_a_throw_sends_only_where_the_lane_is_up():
    s, sid, ids = _sent()
    stems = _stems(s, sid)
    n = sm.cycle_samples(4, 120.0)
    wet, _ring = stems[f"return:{RID}"]
    assert np.max(np.abs(wet[: n // 2])) == 0.0
    assert _rms(wet[3 * n // 4 : n]) > 0.01
    # the dry track does not know of it
    plain, sid2, ids2 = _song()
    _only(plain, ids2, "lead")
    sm.set_lane(plain, sid2, ids2["pad"], "cutoff", RISE)  # one pass, as it is
    assert np.array_equal(stems["main"][0], _stems(plain, sid2)["main"][0])


@pytest.mark.parametrize("units", [ECHO, ROOM])
def test_a_flat_lane_is_the_strips_own_send(units):
    s, sid, ids = _sent(units, [[0.0, 0.4], [1.0, 0.4]], level=0.9)
    flat = _stems(s, sid)[f"return:{RID}"][0]
    strip = json.loads(json.dumps(s))
    sm.remove_lane(strip, sid, ids["lead"], LANE)
    sm.set_lane(strip, sid, ids["pad"], "cutoff", RISE)  # (muted: one pass)
    _track(strip, ids["lead"])["sends"] = {RID: 0.4}
    want = _stems(strip, sid)[f"return:{RID}"][0]
    assert np.max(np.abs(flat - want)) < STEM_ATOL


def test_what_rings_past_the_section_is_sent_at_the_lanes_last_value():
    s, sid, ids = _sent(ECHO, [[0.0, 1.0], [1.0, 0.0]], level=0.9)
    parts = _parts(s, sid)
    (ret,) = parts.returns
    assert ret["id"] == RID and isinstance(parts.mix["main"]["sends"][RID], list)
    n = sm.cycle_samples(4, 120.0)
    x = render._sent(np.ones((n + 50, 2)), parts.mix["main"]["sends"][RID], n)
    assert x[0, 0] == 1.0 and np.all(x[n - 1 :] == 0.0)


def test_no_lane_no_key_and_a_lane_moves_only_its_sections_key():
    s, sid, ids = _sent(level=0.3)
    other = sm.duplicate_section(s, sid)
    sm.remove_lane(s, other, ids["lead"], LANE)
    bare = json.loads(json.dumps(s))
    sm.remove_lane(bare, sid, ids["lead"], LANE)
    assert "auto" not in _sec(bare, sid)
    key = {k: section_key(_parts(s, k), None) for k in (sid, other)}
    old = {k: section_key(_parts(bare, k), None) for k in (sid, other)}
    assert key[other] == old[other] and key[sid] != old[sid]
    # a strip's send says nothing where a lane holds it
    _track(s, ids["lead"])["sends"] = {RID: 0.8}
    assert section_key(_parts(s, sid), None) == key[sid]
    assert section_key(_parts(s, other), None) != key[other]
    # a lane at nothing is no send at all
    sm.set_lane(s, sid, ids["lead"], LANE, [[0.0, 0.0], [1.0, 0.0]])
    assert not _parts(s, sid).returns


def test_a_lane_edit_renders_the_return_and_no_track():
    s, sid, ids = _sent()
    cache = StemCache()
    render.section_audio(_parts(s, sid), stem_cache=cache)
    held = set(cache._items)  # noqa: SLF001
    sm.set_lane(s, sid, ids["lead"], LANE, [[0.0, 1.0], [1.0, 0.0]])
    render.section_audio(_parts(s, sid), stem_cache=cache)
    new = set(cache._items) - held  # noqa: SLF001
    assert [k.split(":")[0] for k in new] == ["return"]


def test_every_kind_of_track_throws():
    s, sid, ids = _song()
    _bus(s, ECHO)
    for name in ("lead", "drums"):
        sm.set_lane(s, sid, ids[name], LANE, RISE)
    with pytest.raises(sm.SongError, match="no audio"):
        sm.set_lane(s, sid, ids["vox"], LANE, RISE)
    parts = _parts(s, sid)
    assert {k for k, v in parts.mix.items() if v.get("sends")} == {"main", "drums"}
    assert _clean(s) == s


# --- the model --------------------------------------------------------------------


def test_a_lane_to_no_return_is_dropped_and_a_removed_return_takes_its_lanes():
    s, sid, ids = _sent()
    sm.set_lane(s, sid, ids["lead"], "gain", RISE)
    assert mixer.feeding(s, RID) == 1 and mixer.send_lanes(s, RID) == 1
    gone = json.loads(json.dumps(s)) | {"returns": []}
    lanes = _clean(gone)["sections"][0]["auto"][ids["lead"]]
    assert [ln["target"] for ln in lanes] == ["gain"]
    mixer.remove_return(s, RID)
    assert [ln["target"] for ln in sm.cell_lanes(_sec(s, sid), ids["lead"])] == ["gain"]
    with pytest.raises(sm.SongError, match="can't automate"):
        sm.set_lane(s, sid, ids["lead"], LANE, RISE)


@pytest.mark.parametrize("bad", ["send:", "send:a b", "send:<i>", "send:" + "a" * 40])
def test_a_hostile_target_is_no_lane(bad):
    s, sid, ids = _sent()
    _sec(s, sid)["auto"][ids["lead"]] = [{"target": bad, "points": RISE}]
    assert "auto" not in _clean(s)["sections"][0]
    assert schema.conform(_clean(s), schema.nodes().SONG) == _clean(s)


# --- the live mixer ---------------------------------------------------------------


def test_the_live_mixer_has_the_lane_and_its_sources_do_not():
    s, sid, ids = _sent(level=0.3)
    got = songlive.manifest(s, [], 0, 0, 1.0, None)
    (row,) = [t for t in got["tracks"] if t["id"] == ids["lead"]]
    lane = row["send_lanes"][RID]
    assert row["sends"] == {RID: 0.3}
    assert lane[0] == 0.0 and lane[-1] == pytest.approx(1.0, abs=0.01)
    assert len(lane) == pytest.approx(got["samples"] / 44100 * got["lane_hz"], abs=1)
    assert not any("send_lanes" in t for t in got["tracks"] if t is not row)
    bare, _ref = songlive.song_of(s)
    parts = songlive.parts_of(bare, 0, 0)
    assert not parts.returns and parts.cycle_bars == 4  # the pass it makes stays
    # a throw re-renders no source
    was = row["url"]
    sm.set_lane(s, sid, ids["lead"], LANE, [[0.0, 1.0], [1.0, 1.0]])
    now = songlive.manifest(s, [], 0, 0, 1.0, None)
    assert [t["url"] for t in now["tracks"] if t["id"] == ids["lead"]] == [was]


# --- the page ---------------------------------------------------------------------


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(data_dir=tmp_path)) as c:
        use_song(c)
        yield c


def _cell(client) -> dict:
    return {"section_id": song(client)["sections"][0]["id"], "track_id": "t1"}


def test_the_menu_offers_a_send_before_it_exists_and_one_undo_takes_it_back(client):
    was = song(client)
    menu = client.get("/song/track/t1/lanes").text
    assert '<option value="send:@0">Send A Reverb</option>' in menu
    assert '<option value="send:@1">Send B Delay</option>' in menu
    post(client, "/song/drawer", _cell(client))
    r = post(
        client, "/song/cell/auto", _cell(client) | {"op": "add", "target": "send:@1"}
    )
    s = song(client)
    assert [b["name"] for b in s["returns"]] == ["A Reverb", "B Delay"]
    rid = s["returns"][1]["id"]
    (lane,) = s["sections"][0]["auto"]["t1"]
    assert lane == {"target": f"send:{rid}", "points": [[0.0, 0.0], [1.0, 0.0]]}
    assert "Send B Delay" in r.text
    points = json.dumps([[0, 0], [0.9, 0], [1, 1]])
    ask = {"op": "points", "target": f"send:{rid}", "points": points}
    r = post(client, "/song/cell/auto", _cell(client) | ask)
    assert "100%" in r.text
    post(client, "/song/undo", {})
    post(client, "/song/undo", {})
    assert song(client) == was


@pytest.mark.parametrize("bad", ["send:@2", "send:@x", "send:@", "send:nope", "send:"])
def test_a_send_that_is_not_there_is_refused(client, bad):
    was = song(client)
    ask = _cell(client) | {"op": "add", "target": bad}
    refused(
        post(client, "/song/cell/auto", ask), "send" if "@" in bad else "automate that"
    )
    assert song(client) == was


def test_removing_the_return_says_what_goes_and_undo_brings_the_lane_back(client):
    post(client, "/song/cell/auto", _cell(client) | {"op": "add", "target": "send:@0"})
    s = song(client)
    ask = {"op": "return-remove", "id": s["returns"][0]["id"]}
    r = post(client, "/song/mix", ask)
    assert "1 automation lane on it" in trigger(r)["studio-toast"]["message"]
    assert "auto" not in song(client)["sections"][0]
    post(client, "/song/undo", {})
    assert song(client) == s


def test_the_stems_sum_to_the_mix_with_a_throw(client):
    add = {"op": "add", "target": "send:@1"}
    post(client, "/song/cell/auto", _cell(client) | add)
    rid = song(client)["returns"][1]["id"]
    points = json.dumps([[0, 0], [0.5, 0.1], [1, 1]])
    ask = {"op": "points", "target": f"send:{rid}", "points": points}
    post(client, "/song/cell/auto", _cell(client) | ask)
    post(client, "/song/mix/strip/t2", {"send.1": "0.4"})
    svc, s = client.app.state.svc, song(client)
    mix, stems = svc.song_mixdown(s), svc.song_stems(s)
    assert np.max(np.abs(sum(a for _n, a in stems) - mix)) < STEM_ATOL
    dry = json.loads(json.dumps(s))
    dry["returns"] = []
    assert np.max(np.abs(mix - svc.song_mixdown(_clean(dry)))) > 1e-3
