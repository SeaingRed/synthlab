"""Everything the Song page's browser drops on the timeline (songdrag.js,
songshelf.js): a loop on a lane it can't play on goes where it can, the
Clips tab's transitions and recordings land on a section, a sound under the
lanes is a new track, a drop shows before the song answers, and a lane's
menu records into it. Real mouse drags, as tests/browser/test_to_song.py."""

import numpy as np

from synthlab.studio import song_model as sm
from synthlab.studio.clips import save_clip
from synthlab.synth import Patch
from tests.browser.test_to_song import _center, _drag, _seed, _wait


def _song(server):
    _seed(server)
    s = server.state
    s.song = sm.new_song(124.0, "A1", "minor")
    keys = sm.add_track(s.song, "synth", "Keys", patch=Patch(name="Keys").to_json())
    drums = sm.add_track(s.song, "drums", "Drums")
    a, b = (sm.add_section(s.song, n, 4) for n in ("Verse", "Drop"))
    tone = 0.2 * np.sin(np.arange(88200) / 20)
    save_clip(s.data_dir, "sung line", tone, meta={"source": "song"})
    s.save()
    return s, keys, drums, a, b


def _at(page, sel, bar, bars=4):
    box = page.locator(sel).bounding_box()
    return box["x"] + (bar + 0.5) * box["width"] / bars, box["y"] + box["height"] / 2


def test_a_clip_and_a_transition_dragged_out_of_the_clips_tab(studio, server):
    s, keys, _drums, a, b = _song(server)
    page = studio.open("song")
    studio.settle()
    page.click('.side-tab[data-shelf-tab="clips"]')
    page.wait_for_selector(".clip-row")
    # a recording over a synth lane: a lane of its own, from that bar
    src = _center(page, '.clip-row[data-clip="sung line"] .shelf-name')
    with page.expect_response("**/clip"):
        _drag(page, src, _at(page, f"#cell-{b}-{keys}", 2))
    _wait(page, lambda: s.song["sections"][1]["audio"], "the clip drop")
    (take,) = s.song["sections"][1]["audio"]
    assert take["clip"] == "sung line" and take["at_bar"] == 2
    assert [t["kind"] for t in s.song["tracks"]] == ["synth", "drums", "audio"]
    # a riser over a section: it ends on its last bar line
    studio.quiet()
    with page.expect_response("**/transition"):
        _drag(page, _center(page, '[data-rise="riser"]'), _center(page, f"#sec-{a}"))
    _wait(page, lambda: s.song["sections"][0]["audio"], "the riser drop")
    (rise,) = s.song["sections"][0]["audio"]
    assert rise["clip"].startswith("riser-up-4bar") and rise["at_bar"] == 0
    # it is in the list now, under its own filter
    page.wait_for_selector('.clip-row[data-is="rise"]')
    page.click('[data-shelf-is="rise"]')
    assert page.locator(".clip-row:visible").count() == 1
    assert not page.locator(".drop-wait, #drop-say").count()
    assert not studio.unexplained()


def test_a_loop_and_a_sound_go_where_they_can_play(studio, server):
    s, keys, drums, a, _b = _song(server)
    page = studio.open("song")
    studio.settle()
    page.click('.side-tab[data-shelf-tab="loops"]')
    row = '.shelf-row[data-is="notes"] .shelf-name'
    src, dst = _center(page, row), _at(page, f"#cell-{a}-{drums}", 1)
    # notes over the drums: the preview says so before the drop
    page.mouse.move(*src)
    page.mouse.down()
    page.mouse.move(src[0] + 6, src[1] + 4, steps=3)
    page.mouse.move(*dst, steps=6)
    page.wait_for_selector("#drop-say")
    assert page.text_content("#drop-say") == "on a track of its own"
    with page.expect_response("**/loop/song"):
        page.mouse.up()
    _wait(page, lambda: len(s.song["tracks"]) == 3, "a lane of its own")
    assert not s.song["sections"][0]["cells"].get(drums)
    assert not s.song["sections"][0]["cells"].get(keys)
    # a sound under the lanes: a new track that plays it
    studio.quiet()
    page.click('.side-tab[data-shelf-tab="sounds"]')
    page.wait_for_selector(".snd-row")
    with page.expect_response("**/song/track/add"):
        _drag(
            page, _center(page, ".snd-row"), _center(page, ".arr-new-audio .arr-takes")
        )
    _wait(page, lambda: len(s.song["tracks"]) == 4, "a new track")
    assert s.song["tracks"][-1]["kind"] == "synth"
    assert not studio.unexplained()


def test_a_drop_shows_before_the_song_answers(studio, server):
    s, keys, _drums, a, _b = _song(server)
    page = studio.open("song")
    studio.settle()
    page.click('.side-tab[data-shelf-tab="loops"]')
    held = []
    page.route("**/loop/song", lambda r: held.append(r))  # a busy song
    row = '.shelf-row[data-is="notes"] .shelf-name'
    _drag(page, _center(page, row), _at(page, f"#cell-{a}-{keys}", 1))
    page.wait_for_selector(f"#cell-{a}-{keys} > .drop-wait")
    assert page.text_content(".drop-wait").strip()
    held[0].continue_()
    _wait(page, lambda: s.song["sections"][0]["cells"].get(keys), "the drop")
    page.wait_for_function("() => !document.querySelector('.drop-wait')")
    assert not studio.unexplained()


def test_record_here_records_into_that_lane_and_section(studio, server):
    s, keys, _drums, _a, b = _song(server)
    page = studio.open("song")
    studio.settle()
    page.click(f"#cell-{b}-{keys}", button="right")
    page.click("#cell-menu [data-rec-here]")
    page.wait_for_function(
        "() => document.getElementById('song-rec-status').textContent.includes('REC')",
        timeout=15000,
    )  # (the count-in says so itself: a note in it is not kept)
    page.keyboard.press("a")
    page.wait_for_timeout(300)
    page.click("#song-rec")
    _wait(page, lambda: s.song["sections"][1]["cells"].get(keys), "the take")
    pat = s.song["patterns"][s.song["sections"][1]["cells"][keys]]
    assert len(pat["cells"]) == 1
    assert not s.song["sections"][0]["cells"].get(keys)


def test_every_letter_is_a_note_during_a_take(studio, server):
    """A block clicked in the middle of a take gives the timeline the
    keyboard: S split the section there, D copied it, and no note was kept."""
    s, keys, _drums, _a, b = _song(server)
    page = studio.open("song")
    studio.settle()
    page.click(f"#cell-{b}-{keys}", button="right")
    page.click("#cell-menu [data-rec-here]")
    page.wait_for_function(
        "() => document.getElementById('song-rec-status').textContent.includes('REC')",
        timeout=15000,
    )
    sections = len(s.song["sections"])
    page.evaluate("() => document.querySelector('.arranger-grid').focus()")
    for key in "sdf":
        page.keyboard.press(key)
        page.wait_for_timeout(120)
    page.click("#song-rec")
    _wait(page, lambda: s.song["sections"][1]["cells"].get(keys), "the take")
    pat = s.song["patterns"][s.song["sections"][1]["cells"][keys]]
    assert len({p for p, _ in pat["cells"]}) == 3
    assert len(s.song["sections"]) == sections
