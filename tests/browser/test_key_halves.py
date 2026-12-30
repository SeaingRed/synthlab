"""The keyboard in halves: the left hand's letters and the right hand's each
play a choice of their own (keyorder.js), each half a run of its own.

Proves, by pressing keys: the drums sit on the same places of either half;
the same choice starts on the same note and runs up either; one half changes
without the other moving; the swap,
the octaves, a reload; the older "right half: drums" setting carried over;
and both on "the rows below" is the whole keyboard as it was."""

from __future__ import annotations

import pytest

LEFT = "KeyZ KeyX KeyC KeyV KeyB KeyA KeyS KeyD KeyF KeyG KeyQ KeyW KeyE KeyR KeyT"
RIGHT = (
    "KeyN KeyM Comma Period Slash KeyH KeyJ KeyK KeyL Semicolon "
    "KeyY KeyU KeyI KeyO KeyP"
)
HOOK = """() => { window.__got = []; const p = window.synthlab.piano, on = p.noteOn;
  p.noteOn = (id, m, v, at) => { window.__got.push(m); return on(id, m, v, at); };
  document.addEventListener('drum-hit', (e) => window.__got.push(e.detail.voice)); }"""


def _ready(page):
    page.wait_for_selector('.pkey[data-rel="0"]')
    page.wait_for_function("() => !!window.synthlab?.piano && !!window.htmx")
    page.wait_for_load_state("networkidle")
    page.locator(".view-head h1").click()  # the keys go to the page
    page.evaluate(HOOK)


def _pick(page, half: str, plays: str | None = None, octave: int | None = None):
    for part, value in (("plays", plays), ("oct", octave)):
        if value is not None:
            page.evaluate(
                """([h, part, v]) => {
                  const q = `#kbd-halves [data-half="${h}"][data-set="${part}"]`;
                  const s = document.querySelector(q);
                  s.value = v;
                  s.dispatchEvent(new Event('change', { bubbles: true })); }""",
                [half, part, str(value)],
            )


def _drums_in(page, codes: str) -> None:
    """The kit's hits are fetched and decoded once a half goes on them (a
    press before that is silent): wait for this half's."""
    for _ in range(80):
        if all(_press(page, codes)):
            return
        page.wait_for_timeout(100)
    raise AssertionError(f"the drums never loaded: {_press(page, codes)}")


def _press(page, codes: str) -> list:
    out = []
    for code in codes.split():
        page.evaluate("() => { window.__got = []; }")
        page.keyboard.down(code)
        page.keyboard.up(code)
        out.append(page.evaluate("() => window.__got"))
    return out


def test_the_same_choice_starts_the_same_on_either_half(studio):
    page = studio.open("editor")
    # (the number row plays chords at rest: chords on the left half would join
    # its run, and a longer run starts lower)
    page.evaluate(
        "() => localStorage.setItem('synthlab.rows', JSON.stringify({ num: 'off' }))"
    )
    page.reload()
    _ready(page)
    for plays in ("piano", "notes", "chords", "harmonics", "drums"):
        _pick(page, "left", plays)
        _pick(page, "right", plays)
        if plays == "drums":
            _drums_in(page, LEFT)
        left, right = _press(page, LEFT), _press(page, RIGHT)
        assert all(left), f"{plays}: a dead key, {left}"
        # (the right hand's A row has a sixth key, ': its Q row starts one on)
        assert left[:10] == right[:10], plays
        assert plays != "drums" or left == right


def test_one_half_changes_alone_and_the_swap_trades_them(studio):
    page = studio.open("editor")
    _ready(page)
    _pick(page, "left", "notes")
    _pick(page, "right", "drums")
    _drums_in(page, RIGHT)
    notes, drums = _press(page, LEFT), _press(page, RIGHT)
    assert notes == sorted(notes)
    assert [d[0] for d in drums[:5]] == ["kick", "snare", "hat", "ohat", "clap"]
    strip = page.locator("#kr-strip").inner_text()
    assert "◧ notes" in strip and "◨ drums" in strip
    _pick(page, "right", "chords")
    assert _press(page, LEFT) == notes  # the left hand never moved
    _pick(page, "right", "drums")
    page.evaluate("() => document.getElementById('kbd-swap').click()")
    _drums_in(page, LEFT)
    assert _press(page, LEFT) == drums
    mine = _press(page, RIGHT)
    assert mine[:10] == notes[:10]
    _pick(page, "right", octave=1)
    up = [[m + 12 for m in n] for n in mine]
    assert _press(page, RIGHT) == up
    page.reload()  # kept by this browser
    _ready(page)
    _drums_in(page, LEFT)
    assert _press(page, LEFT) == drums
    assert _press(page, RIGHT) == up
    _pick(page, "left", "off")
    assert not any(_press(page, "KeyC KeyV KeyB KeyA KeyS KeyQ KeyT"))


@pytest.mark.parametrize("snake", ["straight", "snake"])
def test_the_rows_half_and_the_drums_trade_sides(studio, snake):
    page = studio.open("editor")
    page.evaluate(
        """(o) => { localStorage.setItem('synthlab.rowOrder', o);
          localStorage.setItem('synthlab.rowSplit', 'drums');
          localStorage.setItem('synthlab.rows',
            '{"num":"off","top":"notes","home":"notes","low":"notes"}'); }""",
        snake,
    )
    page.reload()
    _ready(page)
    # the older setting: the left half the rows, the right half the drums
    _drums_in(page, RIGHT)
    left, right = _press(page, LEFT), _press(page, RIGHT)
    assert right[0] == ["kick"] and all(isinstance(n[0], int) for n in left)
    page.evaluate("() => document.getElementById('kbd-swap').click()")
    _drums_in(page, LEFT)
    assert _press(page, LEFT) == right
    swapped = _press(page, RIGHT)
    assert swapped[:5] == left[:5] and len({n[0] for n in swapped}) == len(swapped)


def test_both_on_the_rows_is_the_whole_keyboard(studio):
    page = studio.open("editor")
    _ready(page)
    before = _press(page, LEFT + " " + RIGHT)
    _pick(page, "left", "drums")
    _pick(page, "left", "rows")
    assert _press(page, LEFT + " " + RIGHT) == before
    assert page.locator("#kbd-rows select[name='row-home']").is_enabled()
