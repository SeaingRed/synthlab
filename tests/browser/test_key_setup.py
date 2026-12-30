"""The typing keys' panel: no key repeats another's note, one-press setups,
and one press back to the default (keysetup.js, chords.js, keyorder.js).

A row's last key must never play what the next row's first does. In halves
each row was counted five keys wide, but the right hand's have six and
seven: ' played what Y did, and / in a snake."""

from __future__ import annotations

import json

import pytest

ROWS = {
    "num": "Digit1 Digit2 Digit3 Digit4 Digit5 Digit6 Digit7 Digit8 Digit9 Digit0",
    "top": "KeyQ KeyW KeyE KeyR KeyT KeyY KeyU KeyI KeyO KeyP BracketLeft BracketRight",
    "home": "KeyA KeyS KeyD KeyF KeyG KeyH KeyJ KeyK KeyL Semicolon Quote",
    "low": "KeyZ KeyX KeyC KeyV KeyB KeyN KeyM Comma Period Slash",
}
HOOK = """() => { window.__got = []; const p = window.synthlab.piano, on = p.noteOn;
  p.noteOn = (id, m, v, at) => { window.__got.push(m); return on(id, m, v, at); }; }"""


def _open(studio, keep: dict | None = None):
    page = studio.open("editor")
    if keep:
        page.evaluate(
            "(k) => { for (const [n, v] of Object.entries(k))"
            " localStorage.setItem('synthlab.' + n, v); }",
            keep,
        )
        page.reload()
    page.wait_for_selector('.pkey[data-rel="0"]')
    page.wait_for_function("() => !!window.synthlab?.piano && !!window.htmx")
    page.wait_for_load_state("networkidle")
    page.locator(".view-head h1").click()  # the keys go to the page
    page.evaluate(HOOK)
    return page


def _press(page, codes) -> dict[str, tuple]:
    out = {}
    for code in codes:
        page.evaluate("() => { window.__got = []; }")
        page.keyboard.down(code)
        page.keyboard.up(code)
        out[code] = tuple(page.evaluate("() => window.__got"))
    return out


def _repeats(played: dict[str, tuple]) -> list:
    by: dict[tuple, list] = {}
    for code, notes in played.items():
        if notes:
            by.setdefault(notes, []).append(code)
    return [(n, c) for n, c in by.items() if len(c) > 1]


@pytest.mark.parametrize("order", ["straight", "snake"])
@pytest.mark.parametrize("plays", ["notes", "piano", "chords"])
def test_no_key_repeats_another(studio, order, plays):
    rows = json.dumps(dict.fromkeys(ROWS, plays))
    page = _open(studio, {"rows": rows, "rowOrder": order})
    every = [c for codes in ROWS.values() for c in codes.split()]
    assert not _repeats(_press(page, every))
    # in halves, each hand is a run of its own (the two may share notes)
    half = {"plays": plays, "oct": 0}
    page = _open(
        studio,
        {
            "rows": json.dumps(dict.fromkeys(ROWS, "off")),
            "halves": json.dumps({"left": half, "right": half}),
        },
    )
    for cut in (slice(0, 5), slice(5, None)):
        hand = [c for r in ("low", "home", "top") for c in ROWS[r].split()[cut]]
        played = _press(page, hand)
        assert all(played.values()) and not _repeats(played)


def test_a_snake_carries_on_key_by_key(studio):
    """Each row starts one step past where the row below it ended."""
    half = {"plays": "piano", "oct": 0}
    page = _open(
        studio,
        {"rowOrder": "snake", "halves": json.dumps({"left": half, "right": half})},
    )
    run = "KeyN KeyM Comma Period Slash Quote Semicolon KeyL KeyK KeyJ KeyH KeyY KeyU"
    notes = [n[0] for n in _press(page, run.split()).values()]
    assert notes == list(range(notes[0], notes[0] + len(notes)))


def _open_panel(page):
    page.click(".kbd-rows-btn")
    page.wait_for_selector("#kbd-rows:popover-open")


def _says(page) -> dict[str, str]:
    page.wait_for_timeout(60)  # (painted once a frame)
    return page.evaluate(
        "() => Object.fromEntries([...document.querySelectorAll('.ks-key')]"
        ".map((k) => [k.dataset.code, k.lastElementChild.textContent]))"
    )


def test_a_setup_is_one_press_and_the_picture_says_what_plays(studio):
    page = _open(studio)
    _open_panel(page)
    assert page.get_attribute('[data-setup="piano"]', "aria-pressed") == "true"
    assert page.locator("#keys-default").is_disabled()
    names = "C C# D D# E F F# G G# A A# B".split()
    for setup in ("piano", "notes", "snake", "split"):
        page.click(f'[data-setup="{setup}"]')
        page.wait_for_selector(f'[data-setup="{setup}"][aria-pressed="true"]')
        said, played = _says(page), _press(page, ROWS["home"].split())
        for code, notes in played.items():
            if len(notes) == 1:
                m = notes[0]
                assert said[code] == f"{names[m % 12]}{m // 12 - 1}", (setup, code)
            else:
                assert said[code], (setup, code)


def test_reset_puts_every_key_setting_back_and_undoes(studio):
    page = _open(studio)
    default = _press(page, ROWS["home"].split() + ROWS["num"].split())
    _open_panel(page)
    page.click('[data-setup="snake"]')
    page.click("#ks-more > summary")
    page.click("#rows-toggle")
    page.evaluate(
        "() => { window.synthlab.plays.set('7th');"
        " window.synthlab.piano.setOctave(5); }"
    )
    mine = _press(page, ROWS["home"].split())
    page.click("#keys-default")
    assert _press(page, default) == default
    assert page.get_attribute("#rows-toggle", "aria-pressed") == "false"
    assert page.get_attribute('[data-setup="piano"]', "aria-pressed") == "true"
    page.wait_for_function(
        "() => document.getElementById('keys-default').textContent.includes('Undo')"
    )
    page.click("#keys-default")
    assert _press(page, mine) == mine


def test_reset_ends_two_hands_which_hold_the_keys_in_halves(studio):
    page = _open(studio)
    default = _press(page, ROWS["home"].split())
    page.click('#hands button:has-text("Two hands")')
    page.wait_for_selector("html[data-hands]")
    _open_panel(page)
    assert "two hands" in page.inner_text("#ks-now")
    page.click("#keys-default")
    page.wait_for_selector("html:not([data-hands])")
    page.wait_for_load_state("networkidle")
    assert _press(page, default) == default


def test_only_what_the_layout_reads_is_shown(studio):
    page = _open(studio)
    _open_panel(page)
    assert page.locator("#ks-setups").is_visible()
    assert not page.locator("#kbd-colnum").is_visible()
    page.click('#kbd-layout [data-layout="columns"]')
    assert page.locator("#kbd-colnum").is_visible()
    assert not page.locator("#ks-setups").is_visible()
    assert not page.locator("#ks-more").is_visible()
    said = _says(page)
    assert (said["KeyA"], said["KeyQ"], said["KeyZ"]) == ("C4", "C", "Cm")
    page.click('#kbd-layout [data-layout="letters"]')
    assert _says(page)["KeyG"] == "G4"
