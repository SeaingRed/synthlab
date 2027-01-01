"""Editing while it plays, one pattern alone, and what a laptop's window shows.

Proves: a double-clicked block takes the page and loops alone, a refresh of
the page keeps it and Esc gives the playlist back; an edit made while the
song plays is heard in the pass that is playing; every link of the side rail
stands inside a 950 px and an 800 px window; the keyboard keeps its octaves
at 1440 px. Does not prove what any of it sounds like.
"""

from __future__ import annotations

import pytest

from synthlab.studio.factory import FACTORY
from tests.browser.test_song import _song_with_a_section

FOCUS = "#view[data-focus]"
SOUNDING = (  # not only queued: the first pass starts a moment after ▶
    "() => synthlab.songClock().passes().some("
    "(x) => x.at + 0.1 < synthlab.getCtx().currentTime)"
)
LIVE = (
    "() => synthlab.songLive.on"
    " && synthlab.songClock().passes().some((x) => x.src.live)"
)


def test_a_block_is_edited_alone_and_esc_gives_the_playlist_back(studio, server):
    page = _song_with_a_section(studio, server)
    page.locator(".arr-cell.filled").first.dblclick()
    page.wait_for_selector(FOCUS)
    page.wait_for_selector('.drawer-solo[aria-pressed="true"]')
    assert not page.locator("#song-arranger").is_visible()
    assert page.locator("#song-drawer").is_visible()

    page.evaluate(
        "() => htmx.ajax('GET', '/view/song', {target: '#view', swap: 'outerMorph'})"
    )
    studio.settle()
    page.wait_for_selector(FOCUS)

    page.keyboard.press("Escape")
    page.wait_for_selector("#song-arranger", state="visible")
    assert page.locator(FOCUS).count() == 0


def test_the_focus_button_keeps_the_editor_open(studio, server):
    page = _song_with_a_section(studio, server)
    page.locator(".arr-cell.filled .cell-btn").first.click()
    page.wait_for_selector("#drawer-focus")
    page.click("#drawer-focus")
    page.wait_for_selector(FOCUS)
    page.click("#drawer-focus")
    page.wait_for_selector("#song-arranger", state="visible")
    assert page.locator("#song-drawer").is_visible()


@pytest.mark.parametrize("side", ["on", "off"])
def test_the_focused_editor_has_the_whole_width(studio, server, side):
    """What hangs on the timeline's area steps aside with it: the ask bar and
    the folded browser's edge each made a column of their own (270 px gone,
    and the transport's buttons pushed over each other)."""
    page = _song_with_a_section(studio, server)
    page.set_viewport_size({"width": 1280, "height": 720})
    page.evaluate("(s) => { document.getElementById('view').dataset.side = s; }", side)
    page.locator(".arr-cell.filled .cell-btn").first.click()
    page.click("#drawer-focus")
    page.wait_for_selector(FOCUS)
    page.wait_for_function(
        """() => { const w = (id) => document.getElementById(id).clientWidth;
          return ["song-drawer", "song-topbar"].every((id) => w("view") - w(id) < 2);
        }"""
    )


def test_a_song_never_rendered_starts_on_what_is_ready(studio, server):
    """▶ waits neither for the mix nor for one slow track, and the finished
    mixes are not asked for while the live tracks play (they held the
    browser's six connections: the next section was silent)."""
    page = _song_with_a_section(studio, server)
    held, mixes = [], []
    page.route("**/song/plan.json?head=1*", lambda r: held.append(r))

    def one_late(route):
        held.append(route) if not late else route.continue_()
        late.append(route)

    late: list = []
    page.route("**/song/live/*/*.wav*", one_late)
    page.on("request", lambda r: "/song/section/" in r.url and mixes.append(r.url))
    page.click("#song-play")
    page.wait_for_function(LIVE)
    studio.wait_sound()
    assert len(late) > 1 and not mixes
    tid = late[0].request.url.split("/")[-1].split(".wav")[0]
    joined = (
        f"() => synthlab.songClock().passes().some((x) => x.src.srcs?.has('{tid}'))"
    )
    assert not page.evaluate(joined)
    for route in held:
        route.continue_()
    page.wait_for_function(joined)
    page.click("#song-stop")


def test_an_edit_lands_in_the_pass_that_is_playing(studio, server):
    page = _song_with_a_section(studio, server)
    page.click("#song-loop")
    page.wait_for_function(SOUNDING)
    page.wait_for_function("() => !synthlab.songClock().plan.head")
    tid = page.locator(".arr-cell.filled").first.get_attribute("data-track-id")
    page.evaluate(
        "(t) => htmx.ajax('POST', `/song/mix/strip/${t}`, {values: {pan: '0.5'},"
        " source: document.getElementById('post-from'), swap: 'none'})",
        tid,
    )
    page.wait_for_function(LIVE)
    page.click("[popovertarget=song-more]")
    page.click("#song-live")  # off: the finished mix takes over, the edit in it
    page.wait_for_function(
        "() => !synthlab.songLive.on"
        " && synthlab.songClock().passes().every((x) => !x.src.live)",
        timeout=30_000,
    )
    assert page.evaluate("() => synthlab.songClock().playing")


def test_play_pressed_right_after_an_edit_sounds(studio, server):
    """The edit's refresh lands while ▶ is still loading: the song starts
    all the same (it said it was playing, in silence)."""
    page = _song_with_a_section(studio, server)
    tid = next(t["id"] for t in server.state.song["tracks"] if t["kind"] == "synth")
    for name in (FACTORY[5]["name"], FACTORY[9]["name"]):
        page.evaluate(
            """([t, sound]) => {
              htmx.ajax('POST', `/song/track/${t}/sound`, {values: {sound},
                source: document.getElementById('post-from'), swap: 'none'});
              document.getElementById('song-play').click();
            }""",
            [tid, f"factory:{name}"],
        )
        page.wait_for_function(SOUNDING)
        studio.wait_sound()
        page.click("#song-stop")
        studio.wait_silence()


@pytest.mark.parametrize("size", [(1920, 950), (1440, 800)])
def test_the_whole_rail_stands_in_the_window(studio, server, size):
    page = studio.open("song")
    page.set_viewport_size({"width": size[0], "height": size[1]})
    page.wait_for_function(
        "() => { const t = document.querySelector('.topbar');"
        " return t.scrollHeight <= t.clientHeight + 1; }"
    )


def test_the_keyboard_keeps_its_octaves_on_a_laptop(studio, server):
    page = studio.open("song")
    page.set_viewport_size({"width": 1440, "height": 900})
    studio.settle()
    keys = page.locator("#piano .pkey:visible")
    assert keys.count() == 0  # folded here: the room is the timeline's
    page.keyboard.press("k")
    keys.first.wait_for()
    assert keys.count() >= 48
