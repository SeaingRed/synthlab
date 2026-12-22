"""The Synths page on a large desktop window is one screen: every module
stands above the keyboard, with a five-unit chain loaded, as the studio lays
the page out and with the FX and the looper moved into columns."""

import json

import pytest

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
      const low = [...document.querySelectorAll('#view [data-module]')]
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
