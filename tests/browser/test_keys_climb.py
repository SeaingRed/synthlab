"""The typing keys go the way the hand goes, keep their key, and let go.

In any key, A S D F G H J climb its chords (chordkeys.js); a key picked from
the toolbar's menu stays picked while the letters are played; a strum let go
of while a stroke waits its time leaves nothing sounding; the arp's panel and
the chord shapes show and do what is set. Notes and voices only: nobody has
listened.
"""

import pytest

from tests.browser.test_key_setup import _open, _open_panel, _press

HOME = "KeyA KeyS KeyD KeyF KeyG KeyH KeyJ KeyK KeyL".split()
SETUPS = ("harmony", "jazz", "cinema", "strings", "grid", "solo")


def _key(studio, name: str) -> None:
    studio.page.select_option('#keys-dock select[name="root"]', name)
    studio.quiet()
    studio.page.locator(".view-head h1").click()  # the keys go to the page


@pytest.mark.parametrize("plays", ["triad", "7th"])
def test_the_home_row_climbs_the_chords_of_any_key(studio, plays):
    page = _open(studio)
    scale = page.locator('#keys-dock select[name="scale_name"]')
    for root, name in (("D3", "major"), ("F#2", "minor"), ("A1", "pentatonic_minor")):
        scale.select_option(name)
        _key(studio, root)
        page.evaluate(f"() => window.synthlab.plays.set('{plays}')")
        got = _press(page, HOME)
        lows = [min(got[k]) for k in HOME]
        assert all(len(got[k]) >= 2 for k in HOME), root
        assert lows == sorted(set(lows)), (root, lows)


def test_a_key_picked_stays_picked_while_the_letters_play(studio):
    page = _open(studio)
    page.click('[data-plays="triad"]')
    menu = page.locator('#keys-dock select[name="root"]')
    menu.click()  # (a pointer opens it: its letters are not a type-ahead after)
    page.keyboard.press("Escape")
    menu.select_option("D3")
    studio.quiet()
    got = _press(page, HOME[:5])
    assert all(got[k] for k in HOME[:5])
    assert menu.input_value() == "D3"


def test_a_strum_let_go_before_its_stroke_is_due_leaves_nothing_on(studio):
    page = _open(studio)
    studio.start_voice()
    page.click('[data-plays="triad"]')
    page.evaluate(
        "() => { document.querySelector('[data-arp-mode=\"strum\"]').click();"
        " document.getElementById('arp-btn').click(); }"
    )
    for ms in (4, 15, 30, 45, 60, 75, 110, 130):
        page.keyboard.down("KeyA")
        page.wait_for_timeout(ms)
        page.keyboard.up("KeyA")
    studio.wait_meter(r"\b0 voices")


def test_the_arps_panel_shows_what_its_mode_reads(studio):
    page = _open(studio)
    page.click(".arp-set")
    page.wait_for_selector("#arp-pop:popover-open")
    shown = {
        "rate": '[aria-label="arp rate"]',
        "octaves": '[aria-label="arp octaves"]',
        "gate": "#arp-gate",
        "swing": "#arp-swing",
        "strum": "#arp-strum",
        "shape": "#kbd-guitar",
        "pattern": '[popovertarget="arp-pat"]',
    }
    want = {
        "up": {"rate", "octaves", "gate", "swing"},
        "chord": {"rate", "octaves", "gate", "swing"},
        "pattern": {"swing", "pattern"},
        "strum": {"swing", "strum", "shape"},
    }
    for mode, parts in want.items():
        page.click(f'#arp-pop [data-arp-mode="{mode}"]')
        seen = {
            k for k, q in shown.items() if page.locator(f"#arp-pop {q}").is_visible()
        }
        assert seen == parts, mode
        assert page.inner_text("#arp-say").startswith(mode), mode


def test_every_setup_plays_and_goes_up_each_row(studio):
    page = _open(studio)
    rows = {
        "low": "KeyZ KeyX KeyC KeyV KeyB".split(),
        "home": HOME[:5],
        "top": "KeyQ KeyW KeyE KeyR KeyT".split(),
    }
    for setup in SETUPS:
        _open_panel(page)
        page.click(f'[data-setup="{setup}"]')
        page.wait_for_selector(f'[data-setup="{setup}"][aria-pressed="true"]')
        page.keyboard.press("Escape")
        for name, codes in rows.items():
            got = _press(page, codes)
            lows = [min(got[c]) for c in codes]
            assert lows == sorted(set(lows)), (setup, name, lows)
    # fourths: a row starts a fourth over the one under it
    _open_panel(page)
    page.click('[data-setup="strings"]')
    page.keyboard.press("Escape")
    got = _press(page, ["KeyZ", "KeyA", "KeyQ"])
    assert [got[c][0] - got["KeyZ"][0] for c in ("KeyZ", "KeyA", "KeyQ")] == [0, 5, 10]


def test_a_chord_shape_lays_out_what_the_keys_play(studio):
    page = _open(studio)
    page.click('[data-plays="triad"]')
    plain = _press(page, ["KeyA"])["KeyA"]
    _open_panel(page)
    page.select_option("#chord-shape", "inv1")
    page.keyboard.press("Escape")
    turned = _press(page, ["KeyA"])["KeyA"]
    assert sorted(turned) == sorted([*sorted(plain)[1:], min(plain) + 12])
    _open_panel(page)
    page.select_option("#chord-shape", "g:neck")
    assert page.evaluate("() => window.synthlab.guitar.shape()") == "neck"
    page.click("#keys-default")  # ↺ puts the chords back too
    assert page.input_value("#chord-shape") == ""
    page.keyboard.press("Escape")
    page.evaluate("() => window.synthlab.plays.set('triad')")
    assert _press(page, ["KeyA"])["KeyA"] == plain
