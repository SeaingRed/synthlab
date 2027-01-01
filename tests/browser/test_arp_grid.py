"""The arp on the grid in a real browser (loop-and-perform.md, "The arp on
the grid"): the grid arp's notes drawn over the chord; Arp mode makes them
the handles — a note dragged a row moves its step in key, a click rests
it, a bar under the roll sets the step. Counted through the server's state
and the page's own elements — nobody has listened."""

from __future__ import annotations

from dataclasses import replace

from synthlab.studio import arppattern as ap


def _seed(server):
    s = server.state
    s.grid_span = 2
    s.arrangement = replace(
        s.arrangement,
        root="A1",
        scale_name="minor",
        bars=1,
        steps_per_bar=16,
        cells=[["A1", 0], ["C2", 0], ["E2", 0]],
        arp_mode="off",
    )


def _steps(server):
    return ap.of(server.state.arrangement)["steps"]


def _until(page, check, what):
    for _ in range(100):
        if check():
            return
        page.wait_for_timeout(50)
    raise AssertionError(f"timed out waiting for {what}")


def test_the_arp_is_edited_through_its_notes_on_the_roll(studio):
    _seed(studio.server)
    page = studio.open("perform")
    studio.quiet()
    page.click('[data-rack-show="notes"]')  # the roll large, as an arp is edited
    # Arp: the grid arp turns to its pattern and its notes come up
    page.click('[data-arp-edit="arp"]')
    _until(page, lambda: studio.server.state.arrangement.arp_mode == "pattern", "▦")
    page.wait_for_selector("#transport .arp-hit", state="visible")
    page.wait_for_selector(".arp-strip", state="visible")
    assert page.locator(".arp-step").count() == ap.NEW_STEPS
    studio.quiet()
    # a note of step 0 dragged down a row: the step moves down in key
    hit = page.locator('#transport .arp-hit[data-i="0"]').first
    # (in the middle of the roll's pane: the ruler and the lanes under the
    # roll stay put over the rows as they scroll)
    hit.evaluate("(e) => e.scrollIntoView({ block: 'center' })")
    box = hit.bounding_box()
    row_h = page.locator("#transport .gridrow:not(.sliderow)").first.bounding_box()[
        "height"
    ]
    x, y = box["x"] + box["width"] / 3, box["y"] + box["height"] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x, y + row_h / 2, steps=3)
    page.mouse.move(x, y + row_h + 3, steps=3)
    page.mouse.up()
    _until(page, lambda: _steps(studio.server)[0]["tr"] != 0, "the step moved")
    assert _steps(studio.server)[0]["tr"] < 0
    # a click on a note of step 1: it rests; its number brings it back
    studio.quiet()
    one = page.locator('#transport .arp-hit[data-i="1"]').first
    one.scroll_into_view_if_needed()
    one.click()
    _until(page, lambda: _steps(studio.server)[1]["on"] is False, "the rest")
    studio.quiet()
    with page.expect_event("response", predicate=lambda r: r.request.method == "POST"):
        page.click('.arp-step[data-i="1"] .arp-on')
    _until(page, lambda: _steps(studio.server)[1]["on"] is True, "on again")
    # a bar dragged to its foot: the step's velocity near 0
    studio.quiet()
    page.locator('.arp-step[data-i="2"] .arp-bar').hover(trial=True)
    bar = page.locator('.arp-step[data-i="2"] .arp-bar').bounding_box()
    page.mouse.move(bar["x"] + bar["width"] / 2, bar["y"] + 4)
    page.mouse.down()
    page.mouse.move(bar["x"] + bar["width"] / 2, bar["y"] + bar["height"] - 1, steps=4)
    page.mouse.up()
    _until(page, lambda: _steps(studio.server)[2]["vel"] < 0.1, "the bar")
    # Chord: the hits take no pointer, the cells do again
    page.click('[data-arp-edit="chord"]')
    assert (
        page.evaluate(
            "() => getComputedStyle(document.querySelector('#transport .arp-hit'))"
            ".pointerEvents"
        )
        == "none"
    )
