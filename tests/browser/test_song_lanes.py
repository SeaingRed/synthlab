"""The Song page's lanes in a real browser: the playing line runs down every
lane however far they scroll, compact lanes are thin and stay so, and a drag
of a seam restyles its panes and not the page."""

from __future__ import annotations

from tests.browser.test_song_playlist import playlist_song, use


def test_the_line_runs_down_every_lane(studio, server):
    use(server, playlist_song())
    page = studio.open("song")
    page.set_viewport_size({"width": 1440, "height": 620})
    page.click("[popovertarget=song-view-pop]")
    page.click('#song-view-pop [data-song-show="auto"]')
    page.keyboard.press("Escape")
    page.click("#song-play")
    page.wait_for_function("() => synthlab.songClock().playing", timeout=40_000)
    page.wait_for_selector(".song-playhead:not([hidden])", state="attached")
    sizes = """() => { const s = document.querySelector('#arr-scroll');
        return { line: document.querySelector('.song-playhead').offsetHeight,
                 lanes: s.querySelector('.arranger-grid').offsetHeight,
                 pane: s.clientHeight }; }"""
    got = page.evaluate(sizes)
    assert got["lanes"] > got["pane"], got  # they scroll: else this proves nothing
    assert got["line"] == got["lanes"], got
    page.click("[popovertarget=song-view-pop]")
    page.click(
        '#song-view-pop [data-song-show="auto"]'
    )  # fewer rows: the line is as long as they are
    page.wait_for_function(
        """() => document.querySelector('.song-playhead').offsetHeight
                 === document.querySelector('.arranger-grid').offsetHeight"""
    )


def test_compact_lanes_are_thin_and_remembered(studio, server):
    use(server, playlist_song())
    page = studio.open("song")
    tall = "() => document.querySelector('.arr-track').offsetHeight"
    before = page.evaluate(tall)
    page.click("[popovertarget=song-view-pop]")
    page.click('#song-view-pop [data-song-show="compact"]')
    page.keyboard.press("Escape")
    assert page.evaluate(tall) <= 28 < before
    assert not page.locator(".track-mix").first.is_visible()
    assert page.locator(".track-name").first.is_visible()
    page.reload()
    page.wait_for_selector(
        '[data-song-show="compact"][aria-pressed="true"]', state="attached"
    )
    assert page.evaluate(tall) <= 28
    page.focus(".arranger-grid")
    page.keyboard.press("c")
    page.wait_for_selector(
        '[data-song-show="compact"][aria-pressed="false"]', state="attached"
    )
    assert page.evaluate(tall) == before


def test_a_seam_drag_leaves_the_page_alone(studio, server):
    """The splitters' variables reach #view and nothing in it: inherited, each
    step of a drag restyled every element on the page."""
    use(server, playlist_song())
    page = studio.open("song")
    page.locator(".blk").first.click()
    page.wait_for_selector("#song-drawer:not([hidden])")
    seam = page.locator(".drawer-splitter-y")
    box = seam.bounding_box()
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x, y - 60, steps=6)
    page.mouse.up()
    page.wait_for_function(
        "() => localStorage.getItem('synthlab.split.--drawer-h') !== null"
    )
    seen = page.evaluate(
        """() => ['--drawer-h', '--drawer-w', '--pool-w', '--side-col'].map((v) =>
            getComputedStyle(document.querySelector('#song-arranger')).getPropertyValue(v))"""
    )
    assert seen == ["", "", "", ""]
    set_ = "() => document.querySelector('#view').style.getPropertyValue('--drawer-h')"
    assert page.evaluate(set_).endswith("px")
    assert seam.bounding_box()["y"] < y - 30
