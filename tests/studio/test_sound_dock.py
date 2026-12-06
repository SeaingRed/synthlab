"""The Synths sounds sidebar (fragments/presets.html, region `#preset-list`)
holds every sound there is: each shipped sound of the one sound menu
(`sounds._shipped`: the factory, the genre recipes, the Core shelf with its
instruments, the library's families) has a card whose name loads it from
the right place — on the page, and in the list a save redraws."""

from __future__ import annotations

import html
import re

import pytest
from fastapi.testclient import TestClient

from synthlab.studio import sounds
from synthlab.studio.app import create_app

ED = {"HX-Request": "true", "HX-Current-URL": "http://testserver/view/editor"}
# a source's load route (`sounds.SOURCES` name -> /fragment/<route>/load)
ROUTE = {
    "factory": "factory",
    "recipes": "recipe",
    "instrument": "instrument",
    "library": "library",
}


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(data_dir=tmp_path / "data")) as c:
        yield c


def _cards(page: str) -> set[tuple[str, str]]:
    """(load route, name) of every card in the sidebar."""
    dock = page.split('id="preset-list"', 1)[1]
    found = re.findall(
        r'hx-post="/fragment/(\w+)/load"\s+hx-vals=\'(\{[^\']*\})\'', dock
    )
    out = set()
    for route, vals in found:
        name = re.search(r'"name":\s*"((?:[^"\\]|\\.)*)"', html.unescape(vals))
        if name:
            out.add((route, name.group(1).encode().decode("unicode_escape")))
    return out


def _want() -> set[tuple[str, str]]:
    return {
        (ROUTE[src], name)
        for _, items in sounds._shipped()
        for src, name, _, _ in items
    }


def test_the_sidebar_holds_every_sound_there_is(client):
    have = _cards(client.get("/view/editor").text)
    missing = _want() - have
    assert not missing, sorted(missing)[:20]
    assert ("instrument", "Grand Piano") in have


def test_the_list_a_save_redraws_holds_them_too(client):
    r = client.post("/fragment/preset/save", data={"name": "mine"}, headers=ED)
    assert r.status_code == 200
    have = _cards(r.text)
    missing = _want() - have
    assert not missing, sorted(missing)[:20]
