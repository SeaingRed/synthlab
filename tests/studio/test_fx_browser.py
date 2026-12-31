"""Effects on anything: the effects browser's catalogue (`fxcatalog.py`), one
drum's own rack, one take's own rack, a return's rack, a chain added to any
of them, and the drawer's Takes tab they are reached from."""

from __future__ import annotations

import numpy as np
import pytest
from fastapi.testclient import TestClient

from synthlab.studio import fxcatalog
from synthlab.studio import song_model as sm
from synthlab.studio.fxrack import CHAIN_PRESETS, FX_UNITS, MAX_UNITS, clean_chain
from synthlab.studio.render import section_audio
from synthlab.studio.server import create_app
from tests.studio.test_oob_refresh import _song_mixed, _song_placed


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(data_dir=tmp_path)) as c:
        yield c


def _post(client, url, data, view="song", want=200):
    r = client.post(
        url,
        data=data,
        headers={
            "HX-Request": "true",
            "HX-Current-URL": f"http://testserver/view/{view}",
        },
    )
    assert r.status_code == want, r.text[:300]
    return r


TAKE = {"section_id": "s1", "track_id": "ta", "clip": "loop", "at_bar": "0"}


def test_every_effect_is_filed_once_with_a_line_that_says_what_it_does():
    assert set(fxcatalog.UNITS) == set(FX_UNITS)
    got = fxcatalog.browser()
    kinds = [u["kind"] for rows in got["units"].values() for u in rows]
    assert sorted(kinds) == sorted(FX_UNITS) and got["count"] == len(FX_UNITS)
    for kind, (group, suits, line) in fxcatalog.UNITS.items():
        assert group in fxcatalog.GROUPS, kind
        assert set(suits.split()) <= set(fxcatalog.FOR), kind
        assert 12 <= len(line) <= 90 and "\n" not in line, kind


def test_a_drums_own_rack_is_picked_filled_heard_and_undone(client):
    s = client.app.state.studio
    page = _post(client, "/fragment/fx/drum", {"voice": "kick"}, "drums").text
    assert 'data-scope="drum-kick"' in page or "drum-kick" in page
    _post(client, "/fragment/fx/add", {"scope": "drum-kick", "kind": "drive"}, "drums")
    assert [u["kind"] for u in s.arrangement.drum_fx["kick"]] == ["drive"]
    assert s.fx_drums == []  # the kit's own rack is another
    _post(client, "/fragment/undo", {}, "drums")
    assert not (s.arrangement.drum_fx or {}).get("kick")
    _post(client, "/fragment/fx/drum", {"voice": "nope"}, "drums", want=422)


def test_a_chain_goes_on_any_rack_whole_or_not_at_all(client):
    _song_mixed(client)
    url = "/song/mix/return/0a0b0c0d/fx"
    chain = CHAIN_PRESETS["phone_mic"]
    _post(client, url, {"op": "add", "kind": "chain:phone_mic"}, "mixer")
    fx = client.app.state.studio.song["returns"][0]["fx"]
    assert [u["kind"] for u in fx][1:] == [u["kind"] for u in chain["units"]]
    _post(client, url, {"op": "add", "kind": "chain:phone_mic"}, "mixer", want=422)
    assert len(client.app.state.studio.song["returns"][0]["fx"]) == 7 <= MAX_UNITS
    _post(client, url, {"op": "add", "kind": "chain:nope"}, "mixer", want=422)


def test_a_takes_own_rack_is_that_takes_alone(client):
    _song_placed(client)
    song = lambda: client.app.state.studio.song  # noqa: E731
    takes = lambda: next(  # noqa: E731
        sec for sec in song()["sections"] if sec["id"] == "s1"
    )["audio"]
    before = [dict(c) for c in takes()]
    assert "fx" not in before[0]  # absent until it has one: older songs' keys hold
    _post(client, "/song/take/fx", {**TAKE, "op": "add", "kind": "drive"})
    assert [u["kind"] for u in takes()[0]["fx"]] == ["drive"]
    assert next(t for t in song()["tracks"] if t["id"] == "ta").get("fx") in (None, [])
    _post(client, "/song/take/fx", {**TAKE, "op": "remove", "index": "0"})
    assert takes() == before


def test_a_takes_rack_changes_what_that_section_renders(client):
    _song_placed(client)
    state = client.app.state.studio
    section = next(sec for sec in state.song["sections"] if sec["id"] == "s1")

    def heard():
        parts = sm.section_arrangement(state.song, section)
        return section_audio(parts, clip_root=state.data_dir).base

    dry = heard()
    section["audio"][0]["fx"] = clean_chain(
        [{"kind": "drive", "params": {"amount": 9}}]
    )
    wet = heard()
    assert dry.shape == wet.shape and not np.allclose(dry, wet)


def test_a_voice_tracks_name_opens_its_takes_without_a_section(client):
    _song_placed(client)
    html = _post(client, "/song/drawer", {"track_id": "ta"}).text
    drawer = html.split('id="song-drawer"')[1]
    assert 'class="take-list"' in drawer and 'data-kind="audio"' in drawer
    html = _post(client, "/song/drawer", TAKE).text
    drawer = html.split('id="song-drawer"')[1]
    assert 'aria-pressed="true"' in drawer.split('class="take-list"')[1][:900]
    assert "/song/take/fx" in drawer and "/song/take/loop/rename" in drawer


def test_the_songs_browser_says_where_it_can_stand(client):
    _song_placed(client)
    page = client.get("/view/song").text
    for what in ("flip", "float"):
        assert f'data-side-do="{what}"' in page
    assert 'class="side-edge"' in page  # folded away, its edge brings it back
