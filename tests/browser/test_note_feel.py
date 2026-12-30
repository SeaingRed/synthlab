"""A note's own timing and level typed in the roll's bar (notefeel.js), in
the Song drawer and in Perform's Tools menu, and the drawer's chance and
lock lanes under a real pointer."""

from __future__ import annotations

import pytest

from .test_input_matrix import TOOLS, Mouse, cell, perform, sync, tool, wait
from .test_input_matrix import notes as loop_notes
from .test_song import _song_with_a_section

D = "#song-drawer"


@pytest.fixture
def drawer(studio, server):
    """The first notes cell's drawer: one two-step note on it."""
    server.state.arrangement.cells = [["A1", 0], ["A1", 1]]
    page = _song_with_a_section(studio, server)
    synth = next(t for t in server.state.song["tracks"] if t["kind"] == "synth")
    page.click(f'.arr-cell.filled[id$="{synth["id"]}"] .cell-btn')
    page.wait_for_selector(f"{D} .grid.roll")
    studio.settle()
    return page


def _pattern(server) -> dict:
    return next(
        p for p in server.state.song["patterns"].values() if p["kind"] == "notes"
    )


def _field(where: str, part: str) -> str:
    return f'{where} [data-note-feel="{part}"]'


def test_the_drawer_sets_a_notes_timing_and_level(drawer, studio, server):
    page = drawer
    start = page.locator(_field(D, "start"))
    assert start.is_disabled()  # nothing selected
    page.click(f'{D} [data-roll-tool="select"]')
    page.click(f'{D} input[name="cell.A1.0"]')
    wait(page, start.is_enabled, "the fields wake")
    ends = page.locator(_field(D, "end"))
    assert (start.input_value(), ends.input_value()) == ("0", "-20")
    start.fill("25")
    start.press("Enter")
    wait(page, lambda: "note_feel" in _pattern(server), "the feel")
    studio.settle()
    assert _pattern(server)["note_feel"] == {"A1.0": [0.25, -0.2, 1.0]}
    level = page.locator(_field(D, "level"))
    wait(page, level.is_enabled, "still selected after the redraw")
    level.fill("40")
    level.press("Tab")
    wait(page, lambda: _pattern(server)["note_feel"]["A1.0"][2] == 0.4, "the level")
    studio.settle()
    assert start.input_value() == "25"
    page.keyboard.press("Control+z")
    wait(page, lambda: _pattern(server)["note_feel"]["A1.0"][2] == 1.0, "undone")


def test_the_drawers_chance_and_lock_lanes_paint(drawer, studio, server):
    page = drawer
    page.evaluate("() => { document.documentElement.dataset.rollLane = 'chance'; }")
    lane = page.locator(f'{D} .chancerow .vel-lane[data-step="0"]')
    lane.scroll_into_view_if_needed()
    b = lane.bounding_box()
    page.mouse.click(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2)
    wait(page, lambda: "note_chance" in _pattern(server), "the chance")
    assert 0.3 < _pattern(server)["note_chance"]["0"] < 0.7
    studio.settle()
    page.evaluate("() => { document.documentElement.dataset.rollLane = 'lock'; }")
    lane = page.locator(f'{D} .lock-lane[data-step="0"]')
    lane.scroll_into_view_if_needed()
    b = lane.bounding_box()
    page.mouse.click(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2)
    wait(page, lambda: "note_locks" in _pattern(server), "the lock")
    assert not server.state.arrangement.note_locks  # the song's, not the loop's


def test_performs_tools_menu_sets_it_too(studio, server):
    page = perform(studio, server)
    m = Mouse(page)
    m.drag(cell("C2", 2), cell("C2", 3))
    wait(page, lambda: loop_notes(server) == [("C2", 2, 4)], "the drawn note")
    sync(page, server)
    tool(page, "select")
    page.click(cell("C2", 2))
    page.click(TOOLS)
    ends = page.locator(_field("#ptm-notes", "end"))
    wait(page, ends.is_enabled, "the fields wake")
    ends.fill("30")
    ends.press("Enter")
    wait(page, lambda: bool(server.state.arrangement.note_feel), "the feel")
    assert server.state.arrangement.note_feel == {"C2.2": [0.0, 0.3, 1.0]}
    assert loop_notes(server) == [("C2", 2, 4)]
