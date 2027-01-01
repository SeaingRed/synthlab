"""The page's tempo fields with a tempo that is not whole (a loop cut from
a live take, a stem's own tempo on the song), and what shares their form:
the clock reads the exact tempo, a volume let go posts nothing, the song's
other fields still send, and the keyboard dock's bpm sets the tempo it
shows. And ⏺ resample hears the Perform FX. Read off the server's state
and the page's own objects — nobody has listened."""

from __future__ import annotations

from dataclasses import replace

from tests.browser.test_song_playlist import use
from tests.studio.test_song_routes import song_dict


def test_the_loops_page_keeps_a_tempo_that_is_not_whole(studio, server):
    s = server.state
    s.arrangement = replace(s.arrangement, bpm=92.727)
    page = studio.open("perform")
    assert page.evaluate("() => window.synthlab.tempo()") == 92.727
    studio.quiet()
    posts: list = []
    page.on("request", lambda r: r.method == "POST" and posts.append(r.url))
    knob = page.locator("#pf-volume")
    knob.focus()
    page.keyboard.press("ArrowDown")
    knob.dispatch_event("change")
    studio.quiet(400)
    assert not [u for u in posts if "/drums/transport" in u]
    assert s.arrangement.bpm == 92.727
    studio.nav("editor")
    page.wait_for_function("() => window.synthlab.tempo() === 92.727")


def test_a_song_at_a_stems_tempo_can_still_be_renamed(studio, server):
    server.state.song["bpm"] = 117.457
    page = studio.open("song")
    field = page.locator('.song-meta input[name="bpm"]')
    assert field.input_value() == "117.457"
    page.click("[popovertarget=song-more]")
    page.fill(".song-title", "Stem song")
    page.keyboard.press("Tab")
    studio.quiet(300)
    assert server.state.song["title"] == "Stem song"
    assert server.state.song["bpm"] == 117.457


def test_the_docks_bpm_sets_the_tempo_it_shows(studio, server):
    """Synths editing a song track shows the song's tempo in the dock: a
    tempo typed there used to change the loop's, and snap back."""
    use(server, song_dict())
    server.state.edit_track("t1")
    page = studio.open("editor")
    loop = server.state.arrangement.bpm
    was = f"{server.state.song['bpm']:g}"
    page.wait_for_function(
        "(v) => document.getElementById('kbd-bpm').value === v", arg=was
    )
    page.fill("#kbd-bpm", "131")
    page.keyboard.press("Tab")
    studio.quiet(300)
    assert server.state.song["bpm"] == 131
    assert server.state.arrangement.bpm == loop
    page.wait_for_timeout(900)  # two of the dock's own redraws
    assert page.input_value("#kbd-bpm") == "131"


def test_resample_records_the_perform_fx(studio):
    """What the recorder is given, with the strip's low-pass held: the tap
    goes through the strip's own second set of effects."""
    page = studio.open("perform")
    studio.start_voice()
    page.evaluate(
        """() => { const tap = window.synthlab.recTap; window.__tapped = 0;
          window.synthlab.recTap = (src) => { window.__tapped++; return tap(src); };
        }"""
    )
    page.evaluate("() => document.getElementById('jam-rec').click()")
    page.wait_for_selector('#jam-rec[aria-pressed="true"]', state="attached")
    assert page.evaluate("() => window.__tapped") == 1
    page.evaluate("() => document.getElementById('jam-rec').click()")
    page.wait_for_selector('#jam-rec[aria-pressed="false"]', state="attached")
    studio.quiet(300)
