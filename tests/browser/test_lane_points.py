"""An automation lane's graph in the Song drawer (lanepoints.js): points
added, dragged, typed, picked, copied, cut and removed with a real pointer
and keyboard, each gesture one undo step; and a clip's own level."""

from __future__ import annotations

import pytest

from .test_song import GAIN, _open_first_cell, _song_with_a_section, _wait

GRAPH = f"{GAIN} .lane-graph"
PT = f"{GAIN} .lane-pt"


@pytest.fixture
def lane(studio, server):
    """A flat level lane on the first cell, its graph open."""
    page = _song_with_a_section(studio, server)
    _open_first_cell(studio, page)
    page.select_option(".lane-add select", "gain")
    page.click(".lane-add button[type=submit]")
    page.wait_for_selector(GRAPH)
    studio.settle()
    page.locator(GRAPH).scroll_into_view_if_needed()
    return page


def _points(server) -> list:
    (lanes,) = server.state.song["sections"][0]["auto"].values()
    return lanes[0]["points"]


def _spot(page, t: float, v: float) -> tuple[float, float]:
    b = page.locator(GRAPH).bounding_box()
    return b["x"] + t * b["width"], b["y"] + (1 - v) * b["height"]


def _near(got, want) -> bool:
    return len(got) == len(want) and all(
        abs(a - b) < 0.03
        for p, q in zip(got, want, strict=True)
        for a, b in zip(p, q, strict=True)
    )


def _lands(studio, server, want):
    """On the server, and drawn: the page redraws a moment after an undo,
    and a press before that would edit the points it still shows."""
    page = studio.page
    _wait(page, lambda: _near(_points(server), want), f"{want}")
    drawn = "(bs) => bs.map((b) => [Number(b.dataset.t), Number(b.dataset.v)])"
    _wait(
        page, lambda: _near(page.eval_on_selector_all(PT, drawn), want), f"drawn {want}"
    )
    studio.settle()


def _drag(page, a, b):
    page.mouse.move(*_spot(page, *a))
    page.mouse.down()
    page.mouse.move(*_spot(page, *b), steps=6)
    page.mouse.up()


def test_add_drag_and_remove_a_point_each_one_undo_step(lane, studio, server):
    flat = [[0.0, 0.5], [1.0, 0.5]]
    lane.mouse.click(*_spot(lane, 0.5, 0.9))
    _lands(studio, server, [[0.0, 0.5], [0.5, 0.9], [1.0, 0.5]])
    _drag(lane, (0.5, 0.9), (0.25, 0.2))
    _lands(studio, server, [[0.0, 0.5], [0.25, 0.2], [1.0, 0.5]])
    assert _points(server)[1][0] == 0.25  # on the beat
    assert lane.locator(f"{PT}.on").count() == 1  # still picked past the redraw
    lane.keyboard.press("Control+z")
    _lands(studio, server, [[0.0, 0.5], [0.5, 0.9], [1.0, 0.5]])
    lane.mouse.dblclick(*_spot(lane, 0.5, 0.9))
    _lands(studio, server, flat)
    lane.keyboard.press("Control+z")
    _lands(studio, server, [[0.0, 0.5], [0.5, 0.9], [1.0, 0.5]])
    # Esc in the middle of a drag: nothing moved, nothing sent
    lane.mouse.move(*_spot(lane, 0.5, 0.9))
    lane.mouse.down()
    lane.mouse.move(*_spot(lane, 0.7, 0.1), steps=4)
    lane.keyboard.press("Escape")
    lane.mouse.up()
    lane.wait_for_timeout(300)
    assert _near(_points(server), [[0.0, 0.5], [0.5, 0.9], [1.0, 0.5]])


def test_the_keyboard_and_the_fields(lane, studio, server):
    lane.mouse.click(*_spot(lane, 0.5, 0.5))
    _lands(studio, server, [[0.0, 0.5], [0.5, 0.5], [1.0, 0.5]])
    v = _points(server)[1][1]
    for _ in range(5):
        lane.keyboard.press("ArrowUp")
    _wait(lane, lambda: abs(_points(server)[1][1] - v - 0.05) < 1e-6, "five nudges")
    studio.settle()
    lane.keyboard.press("Control+z")  # ... are one step
    _wait(lane, lambda: abs(_points(server)[1][1] - v) < 1e-6, "one undo")
    studio.settle()
    lane.locator(PT).nth(1).focus()
    lane.keyboard.press("ArrowUp")
    studio.settle()
    value = lane.locator(f'{GAIN} [name="lane-value"]')
    value.fill("150")  # the level as it reads: 0..200 %
    value.press("Tab")
    _wait(lane, lambda: _points(server)[1][1] == 0.75, "a typed value")
    studio.settle()
    lane.click(f'{GAIN} [data-lane-do="cut"]')
    _wait(lane, lambda: len(_points(server)) == 4, "the hard cut")
    pts = _points(server)
    assert pts[1][1] == 0.75 and pts[2] == [0.5, 0.0] and pts[3] == [1.0, 0.0]
    assert 0 < pts[2][0] - pts[1][0] < 0.01
    studio.settle()
    # the end's slider leaves the cut where it is
    end = lane.locator(f'{GAIN} input[name="end"]')
    end.fill("0.4")
    end.dispatch_event("change")
    _wait(lane, lambda: _points(server) == [*pts[:3], [1.0, 0.4]], "the end alone")


def test_pick_several_copy_paste_and_delete(lane, studio, server):
    lane.mouse.click(*_spot(lane, 0.25, 0.9))
    _lands(studio, server, [[0.0, 0.5], [0.25, 0.9], [1.0, 0.5]])
    lane.mouse.click(*_spot(lane, 0.5, 0.1))
    _lands(studio, server, [[0.0, 0.5], [0.25, 0.9], [0.5, 0.1], [1.0, 0.5]])
    lane.locator(PT).nth(1).click(modifiers=["Shift"])
    assert lane.locator(f"{PT}.on").count() == 2
    lane.keyboard.press("Control+c")
    _drag(lane, (0.5, 0.1), (0.75, 0.1))  # both move as one shape
    _lands(studio, server, [[0.0, 0.5], [0.5, 0.9], [0.75, 0.1], [1.0, 0.5]])
    lane.locator(PT).nth(0).click()
    lane.keyboard.press("Control+v")  # at the picked point: bar 1
    _wait(lane, lambda: len(_points(server)) == 5, "the paste")
    studio.settle()
    lane.keyboard.press("Delete")
    _lands(studio, server, [[0.5, 0.9], [0.75, 0.1], [1.0, 0.5]])


def test_escape_calls_a_points_drag_off_and_leaves_the_inspector(lane, studio, server):
    lane.mouse.move(*_spot(lane, 0.0, 0.5))
    lane.mouse.down()
    lane.mouse.move(*_spot(lane, 0.0, 0.9), steps=4)
    lane.keyboard.press("Escape")
    lane.mouse.up()
    studio.quiet(300)
    assert _near(_points(server), [[0.0, 0.5], [1.0, 0.5]])
    assert lane.locator(GRAPH).is_visible()
    lane.keyboard.press("Escape")  # nothing under way: now it closes
    lane.wait_for_function("() => document.getElementById('song-insp').hidden")
