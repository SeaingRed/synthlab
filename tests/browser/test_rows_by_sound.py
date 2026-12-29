"""Rows → sounds: a layer a typing row, and one keyboard under them all.

The user problem: with every row on "notes in key" and rows → sounds on, all
four rows played the same ten notes, and a row on an empty layer played
nothing at all. The rule held here, by pressing keys: rows of the same choice
carry on from each other, low to high, whatever layer each sounds on; and no
row is dead because its layer is empty."""

from __future__ import annotations

import json

import pytest

ROWS = {
    "low": "KeyZ KeyX KeyC KeyV KeyB KeyN KeyM Comma Period Slash",
    "home": "KeyA KeyS KeyD KeyF KeyG KeyH KeyJ KeyK KeyL Semicolon Quote",
    "top": "KeyQ KeyW KeyE KeyR KeyT KeyY KeyU KeyI KeyO KeyP BracketLeft BracketRight",
    "num": "Digit1 Digit2 Digit3 Digit4 Digit5 Digit6 Digit7 Digit8 Digit9 Digit0",
}
SETUP = """([rows, order]) => {
  localStorage.setItem('synthlab.rows', rows);
  localStorage.setItem('synthlab.rowOrder', order);
  localStorage.setItem('synthlab.rowsBy', '1'); }"""
HOOK = """() => { window.__got = []; const p = window.synthlab.piano, on = p.noteOn;
  p.noteOn = (id, m, v, at) => { window.__got.push([id, m]); return on(id, m, v, at); };
}"""


def _open(studio, surface="notes", order="straight"):
    """Layer 2 edited, layer 1 empty, 3 and 4 holding sounds."""
    s = studio.server.state
    sound = s.patch.to_json()
    for lay in s.layers[1:4]:
        lay["patch"] = dict(sound)
    s.select_layer(1)
    s.layers[0]["patch"] = None
    page = studio.open("editor")
    page.evaluate(SETUP, [json.dumps(dict.fromkeys(ROWS, surface)), order])
    page.reload()
    page.wait_for_load_state("networkidle")
    page.wait_for_function("() => !!window.synthlab.piano.patch()")
    page.locator(".view-head h1").click()
    page.evaluate(HOOK)
    return page


def _press(page, codes: str) -> list:
    out = []
    for code in codes.split():
        page.evaluate("() => { window.__got = []; }")
        page.keyboard.down(code)
        page.keyboard.up(code)
        out.append(page.evaluate("() => window.__got[0]"))
    return out


@pytest.mark.parametrize("surface", ["notes", "piano"])
def test_the_rows_run_on_from_each_other_low_to_high(studio, surface):
    page = _open(studio, surface)
    run = [m for codes in ROWS.values() for _, m in _press(page, codes)]
    assert all(b > a for a, b in zip(run, run[1:], strict=False)), run
    assert run[-1] <= 108  # C8: past it the top row only squeaks


def test_level_starts_every_row_on_the_same_note(studio):
    page = _open(studio, order="level")
    firsts = {_press(page, codes.split()[0])[0][1] for codes in ROWS.values()}
    assert len(firsts) == 1


def test_a_row_on_an_empty_layer_plays_the_edited_one(studio):
    page = _open(studio)
    lanes = {
        row: page.evaluate(
            "(id) => window.synthlab.rowLane(id)", _press(page, codes.split()[0])[0][0]
        )
        for row, codes in ROWS.items()
    }
    # the number row is layer 1's, which is empty: layer 2 is edited
    assert lanes == {"num": 2, "top": 2, "home": 3, "low": 4}
    studio.start_voice()
    studio.wait_silence()
    page.keyboard.down("Digit1")
    studio.wait_sound()
    page.keyboard.up("Digit1")
    page.click('[popovertarget="kbd-rows"]')
    says = page.locator('#kbd-rows [name="lane-num"] option').all_inner_texts()
    assert says == ["layer 1 · empty", "layer 2", "layer 3", "layer 4"]
