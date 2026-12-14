"""Use from the Library: "the whole sound" there means like the card's
preview — the other lanes go, the master FX go, the lane at full level
(`match=1`, `StudioService.adopt`), and "before last load" brings all of
it back; the page asks first when there is more than one sound to replace
(soundmenu.js, `data-stack` / `data-layered`) and the keys' own touch is
reset in the browser (piano.js `keysMatch`)."""

import re
from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from synthlab.studio.factory import FACTORY
from synthlab.studio.recipes import cards
from synthlab.studio.server import create_app

PLAIN = FACTORY[3]["name"]
STATIC = Path("synthlab/studio/static")


def _hx(view: str) -> dict:
    return {"HX-Request": "true", "HX-Current-URL": f"http://testserver/view/{view}"}


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    return TestClient(create_app(data_dir=tmp_path))


def _busy(s) -> None:
    """A second lane, a master chain and a quiet edited lane."""
    s.add_layer(replace(s.patch, name="Second", cutoff=900.0), select=False)
    s.fx_master = [{"kind": "vinyl", "params": {}}]
    s.layers[s.active_layer]["gain"] = 0.5


def _use(client, route, name, how, match):
    data = {"name": name, "as": how} | ({"match": "1"} if match else {})
    return client.post(f"/fragment/{route}/load", data=data, headers=_hx("library"))


@pytest.mark.parametrize("route", ["factory", "recipe"])
def test_whole_from_the_library_is_the_sound_as_previewed(client, route):
    s = client.app.state.studio
    _busy(s)
    name = PLAIN if route == "factory" else cards()[0]["name"]
    assert _use(client, route, name, "whole", True).status_code == 200
    assert s.patch.name == name
    others = [lay for i, lay in enumerate(s.layers) if i != s.active_layer]
    assert not any(lay.get("patch") for lay in others)
    assert s.fx_master == []
    assert s.layers[s.active_layer]["gain"] == 1.0
    # before last load: every piece back
    back = client.post("/fragment/restore_prev", headers=_hx("editor"))
    assert back.status_code == 200
    assert [u["kind"] for u in s.fx_master] == ["vinyl"]
    assert any((lay.get("patch") or {}).get("name") == "Second" for lay in s.layers)
    assert s.patch.name != name


def test_whole_without_match_keeps_the_master_chain(client):
    s = client.app.state.studio
    _busy(s)
    _use(client, "factory", PLAIN, "whole", False)
    assert [u["kind"] for u in s.fx_master] == ["vinyl"]


def test_this_layer_keeps_the_rest_even_with_match(client):
    s = client.app.state.studio
    _busy(s)
    _use(client, "factory", PLAIN, "layer", True)
    assert [u["kind"] for u in s.fx_master] == ["vinyl"]
    assert any((lay.get("patch") or {}).get("name") == "Second" for lay in s.layers)


def test_the_library_page_says_what_a_use_would_replace(client):
    s = client.app.state.studio
    html = client.get("/view/library").text
    assert re.search(r'id="view"[^>]*data-stack="1"', html)
    _busy(s)
    html = client.get("/view/library").text
    assert re.search(r'id="view"[^>]*data-stack="2"', html)
    layered = [c["name"] for c in cards() if c.get("layered")]
    if layered:
        name = re.escape(layered[0])
        card = re.search(
            rf'<article class="lib-card[^"]*" data-name="{name}"[^>]*>', html
        )
        assert card and "data-layered" in card.group(0)


def test_the_page_asks_and_resets_the_keys():
    menu = (STATIC / "soundmenu.js").read_text(encoding="utf-8")
    assert ".library-view .lib-use" in menu and "match" in menu
    assert "keysMatch" in menu
    piano = (STATIC / "piano.js").read_text(encoding="utf-8")
    fn = piano[piano.index("synthlab.keysMatch =") :][:900]
    for key in ("synthlab.kbdVel", "synthlab.kbdHumanAmt", '"space"', '"kbd-strum"'):
        assert key in fn, key
