"""A take is what was played, as it was heard, in Chromium: a pad's drum hit
is in it, and so is a Perform effect held over it; two hands at once make
two loops, one a hand, that the Loops page opens together."""

from __future__ import annotations

import numpy as np

from synthlab.studio import loops
from tests.browser.test_hands import _two
from tests.browser.test_key_takes import _bench, _take
from tests.browser.test_take_level import _record

HIT = "() => window.synthlab.playUrl('/drum/kick/hit.wav')"


def _halves(server) -> tuple[float, float]:
    """The take's peak in its first and in its second bar."""
    _meta, pcm, _rate = _take(server)
    x = np.abs(np.asarray(pcm, dtype=float))
    x = x.max(axis=1) if x.ndim > 1 else x
    half = len(x) // 2
    return float(x[:half].max()), float(x[half + len(x) // 8 :].max())


def _beat_both_bars(page, between) -> None:
    page.evaluate(HIT)
    page.evaluate("() => window.synthlab.piano.noteOn('a', 60, 0.8)")
    page.wait_for_timeout(400)
    page.evaluate("() => window.synthlab.piano.noteOff('a')")
    between(page)
    for _ in range(12):  # to the take's end
        page.evaluate(HIT)
        page.wait_for_timeout(300)


def test_a_drum_hit_is_in_the_take(studio, server):
    page = _bench(studio, bars="2")
    studio.start_voice()
    _record(page, lambda p: _beat_both_bars(p, lambda _p: None))
    first, second = _halves(server)
    # nothing but the pad sounds in the second bar
    assert first > 0.05 and second > 0.05, (first, second)
    assert studio.unexplained() == []


def test_a_perform_effect_is_in_the_take(studio, server):
    page = _bench(studio, bars="2")
    studio.start_voice()

    def tape(p):
        p.evaluate("() => document.querySelector('[data-pfx=tape]').click()")

    _record(page, lambda p: _beat_both_bars(p, tape))  # a click latches it
    first, second = _halves(server)
    # the tape stopped in the first bar: silence after, as it was heard
    assert first > 0.05 and second < first / 50, (first, second)
    assert studio.unexplained() == []


def test_two_hands_make_two_loops_that_open_together(studio, server):
    page = _two(studio)
    page.evaluate(
        """() => { localStorage.setItem('synthlab.keyRecBars', '1');
          localStorage.setItem('synthlab.keyRecCount', '0'); }"""
    )
    page.reload()
    studio.settle()
    page.locator(".view-head h1").click()
    studio.start_voice()

    def both(p):
        for keys in (("KeyA", "KeyJ"), ("KeyS", "KeyK")):
            for k in keys:
                p.keyboard.down(k)
            p.wait_for_timeout(300)
            for k in keys:
                p.keyboard.up(k)
            p.wait_for_timeout(100)

    _record(page, both)
    made = [n for n in (row["name"] for row in loops.listing(server.data_dir))]
    assert len(made) == 2, made
    page.goto(f"{studio.url}/view/perform")
    studio.settle()
    assert page.locator("#hands .hand").count() == 2
    name = [n for n in made if loops.load(server.data_dir, n).get("pair")][0]
    r = page.request.post(
        f"{studio.url}/loop/edit",
        form={"name": name},
        headers={"HX-Request": "true", "Origin": studio.url, "X-View": "perform"},
    )
    assert r.ok
    other = server.state.hand_notes()
    assert server.state.arrangement.cells, "the edited hand's loop"
    assert any(lane.get("cells") for lane in other["lanes"]), other
    assert other["loop_edit"]  # both are open: an edit of either saves back
    page.reload()
    studio.settle()
    was = page.get_attribute("#hand-1", "aria-pressed")
    page.click(f"#hand-{0 if was == 'true' else 1}")
    page.wait_for_function(
        "(was) => document.getElementById('hand-1')?.ariaPressed !== was",
        arg=was,
    )
    studio.settle()
    assert studio.unexplained() == []
