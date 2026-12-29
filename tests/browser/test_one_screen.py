"""The Synths page on a large desktop window is one screen: every module
stands above the keyboard, with a five-unit chain loaded, as the studio lays
the page out and with the FX and the looper moved into columns."""

import json

import pytest

from synthlab.studio import loops, recipes
from synthlab.studio.state import preset_from_json

SIZE = {"width": 2560, "height": 1288}


def _group(*ids):
    return {"t": list(ids), "a": 0}


def _split(d, *kids, s=None):
    return {"d": d, "k": list(kids), "s": s or [None] * len(kids)}


COLUMNS = {
    "docks": {
        "synths": _split(
            "row",
            _group("synths.sounds"),
            _split(
                "col",
                _split(
                    "row", _group("synths.sound"), _group("synths.layers"), s=[5, 3]
                ),
                _group("synths.chain"),
                _split(
                    "row",
                    _group("synths.panels"),
                    _split(
                        "col",
                        _group("synths.looper"),
                        _group("fx.layer"),
                        _group("fx.master"),
                    ),
                    _split(
                        "col",
                        *(
                            _group(f"synths.{m}")
                            for m in ("macros", "xy", "pfx", "bass", "sub")
                        ),
                    ),
                    s=[1420, 390, 390],
                ),
            ),
            s=[284, 2200],
        )
    },
    "fold": [],
    "float": {},
    "add": [],
}


@pytest.mark.parametrize("layout", [None, COLUMNS], ids=["default", "columns"])
def test_every_module_stands_above_the_keyboard(studio, layout):
    page = studio.page
    page.set_viewport_size(SIZE)
    if layout:
        rec = json.dumps({"editor@2": layout})
        page.add_init_script(f"localStorage.setItem('synthlab.ws', {json.dumps(rec)})")
    studio.open()
    page.locator("text=Lush Strings").first.click()
    page.wait_for_function("() => document.querySelectorAll('.fx-unit').length === 5")
    studio.settle()
    studio.open()
    page.wait_for_function(
        "() => document.querySelector('#bass-sub .sub-plot') && "
        "getComputedStyle(document.documentElement)"
        ".getPropertyValue('--keys-h') !== '0px'"
    )
    got = page.evaluate(
        """() => {
      const top = document.querySelector('#keys-dock').getBoundingClientRect().top;
      const left = document.querySelector('#keys-slot').getBoundingClientRect().left;
      const low = [...document.querySelectorAll('#view [data-module]')]
        // (the sounds list beside the keyboard runs down past its top)
        .filter((m) => m.getBoundingClientRect().right > left + 1)
        .map((m) => [m, Math.round(m.getBoundingClientRect().bottom - top)])
        .map(([m, by]) => [m.dataset.module, by])
        .filter(([, by]) => by > 1);
      const cut = [...document.querySelectorAll('.fx-wires')].filter((w) => {
        const b = w.getBBox(), r = w.getBoundingClientRect();
        return b.x + b.width > r.width + 1;
      }).length;
      return { low, cut, over: document.documentElement.scrollHeight - innerHeight };
    }"""
    )
    assert got == {"low": [], "cut": 0, "over": 0}


def test_the_sounds_list_reaches_the_windows_foot(studio):
    """Beside the keyboard the list has the window's whole height (it left a
    keyboard's height of nothing under it), and the rail's Deck icon is in
    the middle of its button."""
    page = studio.open("editor")
    page.set_viewport_size({"width": 1920, "height": 1080})
    page.reload()
    studio.settle()
    side = page.locator("#sound-dock").bounding_box()
    keys = page.locator("#keys-slot").bounding_box()
    assert side["x"] + side["width"] <= keys["x"] + 1  # beside, not above
    assert 1070 <= side["y"] + side["height"] <= 1080
    button = page.locator("#deck-btn").bounding_box()
    # the icon is the button's ::before: alone in a centred row, so no gap
    # and no width of the hidden word beside it
    row = page.eval_on_selector(
        "#deck-btn",
        """(b) => { const s = getComputedStyle(b), r = document.createRange();
          r.selectNodeContents(b);
          return [s.justifyContent, s.columnGap, r.getBoundingClientRect().width]; }""",
    )
    assert row == ["center", "0px", 0], (row, button)


def test_a_big_sound_stands_on_one_screen_and_the_room_is_used(studio):
    """Three oscillators, a six-unit chain, the Loops strip and 2x visualisers
    at a 2548 px window: nothing scrolls, the visualisers cost no row beside
    the loops, the macros are one row, the list's foot is the window's, and
    sections at rest stand open in a column's spare height."""
    s = studio.server.state
    e = next(e for e in recipes.RECIPES if e["name"] == "Power Chord Guitar")
    s.load_sound(*preset_from_json(recipes.preset_json(e)), label=e["name"])
    for i in range(3):
        loops.save(s.data_dir, f"loop {i}", s.arrangement, s.sound_payload())
    page = studio.page
    page.set_viewport_size({"width": 2548, "height": 1318})
    studio.open("editor")
    studio.settle()
    over = "() => document.documentElement.scrollHeight - innerHeight"
    small = page.locator("#keys-dock").bounding_box()["height"]
    page.click("#viz-size")
    page.wait_for_function("() => document.getElementById('scope').offsetHeight > 50")
    assert abs(page.locator("#keys-dock").bounding_box()["height"] - small) <= 1
    page.wait_for_timeout(300)
    assert page.evaluate(over) == 0
    tops = page.eval_on_selector_all(
        ".macro-row > .macro", "(ms) => ms.map((m) => m.getBoundingClientRect().top)"
    )
    assert len(tops) == 4 and max(tops) - min(tops) < 1, tops
    # a list of two rows still reaches the foot
    page.fill("#dock-filter", "kazoo")
    side = page.locator("#sound-dock").bounding_box()
    assert 1316 <= side["y"] + side["height"] <= 1319
    # opened by the room, folded by a hand, and it stays folded
    head = page.locator("#sub-mod_lfo_rate")
    assert head.get_attribute("data-rest") == "room"
    assert page.locator("#row-mod_lfo_rate").is_visible()
    head.click()
    page.wait_for_function(
        "() => document.getElementById('sub-mod_lfo_rate').dataset.rest === 'folded'"
    )
    page.set_viewport_size({"width": 2540, "height": 1310})
    page.wait_for_timeout(300)
    assert head.get_attribute("data-rest") == "folded"
    # a smaller window takes the room back rather than scrolling for it
    page.set_viewport_size({"width": 2540, "height": 1180})
    page.wait_for_function(over.replace("innerHeight", "innerHeight <= 0"))
