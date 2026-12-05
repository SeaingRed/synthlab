"""Every chord type a quick choice for the keys (piano.html's Play group):
beside the in-key segments (triad, 7th, 9th, power, octave), a menu of every
quality `chords.QUALITIES` knows, by family — each key then plays that exact
chord on itself (chords.js; tests/browser/test_keyboard_dock.py plays one)."""

from __future__ import annotations

import pytest

from synthlab.studio import chords


def test_the_menu_holds_every_quality_by_family():
    menu = chords.quality_menu()
    assert [label for label, _ in menu] == [label for _, label in chords.CATEGORIES]
    got = {q: iv for _, rows in menu for q, iv in rows}
    # every quality but "5": the power segment already plays it
    assert set(got) == {q for q, _, _ in chords.QUALITIES if q != "5"}
    assert got["7#9"] == (0, 4, 7, 10, 15)


@pytest.fixture
def client(tmp_path):
    from fastapi.testclient import TestClient

    from synthlab.studio.server import create_app

    with TestClient(create_app(data_dir=tmp_path)) as c:
        yield c


def test_the_keys_offer_every_chord_type_beside_the_segments(client):
    html = client.get("/view/editor").text
    menu = html.split('id="kbd-quality"')[1].split("</select>")[0]
    assert '<optgroup label="Altered">' in menu
    assert '<option value="q:7#9" data-iv="0,4,7,10,15">7#9</option>' in menu
    assert '<option value="q:m9" data-iv="0,3,7,10,14">m9</option>' in menu
    # the plain major triad reads as "maj", not an empty label
    assert '<option value="q:" data-iv="0,4,7">maj</option>' in menu
