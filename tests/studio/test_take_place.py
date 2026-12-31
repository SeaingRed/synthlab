"""A placed clip edited where it stands: a start inside its bar (`beat`),
its own level, and its track's pan and sends. Absent means absent: a take
on its bar line on a centred track keeps the shared takes stem."""

from __future__ import annotations

import json

import numpy as np
import pytest

from synthlab.core import SR
from synthlab.studio import schema
from synthlab.studio import song_model as sm
from synthlab.studio.fxrack import clean_chain
from tests.studio.test_audio_fx import N, _audio, _noise, _rms, _vox, studio  # noqa: F401
from tests.studio.test_song_routes import post, refused, song


def _set(s: dict, tid: str, **own) -> dict:
    out = json.loads(json.dumps(s))
    sm._track(out, tid).update(own)
    return schema.conform(out, N.SONG)


def _one(root, **take) -> tuple[dict, str, str]:
    """One second of noise on a 2-bar section (120 bpm: a beat is 0.5 s)."""
    _noise(root, seconds=1.0)
    s = sm.new_song(120.0, "A1", "minor")
    tid = sm.add_track(s, "audio", "Vox")
    sid = sm.add_section(s, "Drop", 2)
    sm.place_take(s, sid, tid, "loop", 0)
    s["sections"][0]["audio"][0].update(take)
    return schema.conform(s, N.SONG), sid, tid


def test_a_take_starts_where_in_its_bar_it_says(tmp_path):
    on, sid, _ = _one(tmp_path)
    late = json.loads(json.dumps(on))
    late["sections"][0]["audio"][0]["beat"] = 1.5
    _p, a = _audio(on, sid, tmp_path)
    _p, b = _audio(late, sid, tmp_path)
    d = int(0.75 * SR)
    assert not np.any(b.base[:d])
    np.testing.assert_allclose(b.base[d : d + SR], a.base[:SR], atol=1e-12)
    # on the line it is absent, and hostile values are bounded
    assert "beat" not in _one(tmp_path, beat=0)[0]["sections"][0]["audio"][0]
    assert _one(tmp_path, beat=99)[0]["sections"][0]["audio"][0]["beat"] <= 8


def test_an_audio_track_pans_and_sends(tmp_path):
    s, sid, tid = _vox(tmp_path)
    parts, dry = _audio(s, sid, tmp_path)
    assert parts.takes == ()  # centred, no send: the shared stem, as ever
    _p, left = _audio(_set(s, tid, pan=-1.0), sid, tmp_path)
    assert _rms(left.base[:, 1]) < 1e-9 < 0.01 < _rms(left.base[:, 0])
    # a send adds its return over the dry track, which does not move
    room = clean_chain([{"kind": "reverb", "params": {"decay": 0.6, "mix": 1.0}}])
    wet = json.loads(json.dumps(s))
    wet["returns"] = [{"id": "0a0b0c0d", "name": "Room", "fx": room, "gain": 1.0}]
    sm._track(wet, tid)["sends"] = {"0a0b0c0d": 0.5}
    parts, out = _audio(schema.conform(wet, N.SONG), sid, tmp_path)
    assert set(out.levels) == {f"clips:{tid}", "return:0a0b0c0d"}
    assert _rms(out.base - dry.base) > 0.005
    peak, _r = out.levels["return:0a0b0c0d"]
    np.testing.assert_allclose(np.abs(out.base - dry.base).max(), peak, rtol=1e-6)


def _take(client) -> dict:
    return next(a for s in song(client)["sections"] for a in s["audio"])


def _edit(client, **data):
    sec = next(s for s in song(client)["sections"] if s["audio"])
    a = sec["audio"][0]
    who = {"section_id": sec["id"], "track_id": a["track_id"], "clip": a["clip"]}
    return post(client, "/song/take/edit", {**who, "at_bar": str(a["at_bar"]), **data})


def test_the_take_menu_sets_its_level_and_its_beat(studio):  # noqa: F811
    at = _take(studio)["at_bar"]
    assert _edit(studio, op="level", gain="0.5").status_code == 200
    assert _take(studio)["gain"] == 0.5
    _edit(studio, op="level", gain="9")
    assert _take(studio)["gain"] == 1.5
    _edit(studio, op="move", to_bar=str(at), beat="2.5")
    assert _take(studio)["beat"] == 1.5
    # a drag to another bar keeps the beat; beat 1 is the bar line again
    _edit(studio, op="move", to_bar="0")
    assert _take(studio)["beat"] == 1.5
    _edit(studio, op="move", to_bar="0", beat="1")
    assert "beat" not in _take(studio)
    a = _take(studio)
    at = {"section_id": "s1", "track_id": "ta"} | {k: a[k] for k in ("clip", "at_bar")}
    html = studio.get("/fragment/song/take/menu", params=at).text
    assert 'class="menu-row take-level"' in html and 'name="beat"' in html


@pytest.mark.parametrize(
    ("data", "word"),
    [
        ({"op": "level"}, "number"),
        ({"op": "level", "gain": "nan"}, "number"),
        ({"op": "move", "beat": "x"}, "number"),
        ({"op": "move", "beat": "inf"}, "number"),
        ({"op": "level", "gain": "1", "clip": "gone"}, "no longer"),
    ],
)
def test_a_hostile_edit_changes_nothing(studio, data, word):  # noqa: F811
    before = json.dumps(song(studio), sort_keys=True)
    refused(_edit(studio, **data), word)
    assert json.dumps(song(studio), sort_keys=True) == before
