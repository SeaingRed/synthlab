"""A vocal take's two ends and its words, with a real pointer and keyboard:
the handles on the Takes tab's waveform and on the block in the playlist, and
a style, a tag and Gemini's words landing in the box. Google is a stand-in."""

import numpy as np
import pytest

from synthlab.core import SR
from synthlab.studio import aivoice, lyrics, takecoach
from synthlab.studio.clips import save_clip
from tests.browser.test_song_playlist import use
from tests.studio.test_song_routes import song_dict


@pytest.fixture
def vox(studio, server):
    x = np.r_[np.zeros(SR // 2), np.full(SR, 0.3), np.zeros(SR // 2)]
    save_clip(server.state.data_dir, "line one", x)  # 4 beats at 120
    song = song_dict()
    song["sections"][1]["audio"] = [
        {"track_id": "ta", "clip": "line one", "at_bar": 0, "gain": 1.0}
    ]
    use(server, song)
    return studio.open("song")


def _take(server):
    return server.state.song["sections"][1]["audio"][0]


def _pull(page, handle, dx):
    h = page.locator(handle).first
    h.scroll_into_view_if_needed()
    box = h.bounding_box()
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + dx / 2, y, steps=3)
    page.mouse.move(x + dx, y, steps=3)
    page.mouse.up()


def _until(page, what, why):
    for _ in range(60):
        if what():
            return
        page.wait_for_timeout(100)
    raise AssertionError(why)


def test_the_ends_are_dragged_on_the_wave_and_on_the_block(vox, server, studio):
    page = vox
    page.dblclick(".take-chip .wave", force=True)
    page.wait_for_selector(".take-wave .take-trim-l")
    width = page.locator(".take-wave").bounding_box()["width"]
    _pull(page, ".take-wave .take-trim-l", width / 4)
    _until(page, lambda: _take(server).get("skip"), "no trim")
    assert _take(server)["skip"] == pytest.approx(1.0, abs=0.1)
    assert _take(server)["beat"] == pytest.approx(1.0, abs=0.1)
    studio.settle()
    # the keyboard, on the other end: ten steps of 0.02 s are 0.4 beats
    page.locator(".take-wave .take-trim-r").focus()
    for _ in range(10):
        page.keyboard.press("ArrowLeft")
    _until(page, lambda: _take(server).get("span"), "no key trim")
    a = _take(server)
    assert a["skip"] + a["span"] == pytest.approx(3.6, abs=0.05)
    studio.settle()
    page.click("text=Whole clip")
    _until(page, lambda: "skip" not in _take(server), "not whole")
    studio.settle()
    # the block: its right end lands on the quarter beat, and does not move it
    beat = page.evaluate(
        "() => { const t = document.querySelector('.take-chip');"
        " return t.getBoundingClientRect().width / 4; }"
    )
    page.hover(".take-chip")
    _pull(page, ".take-chip .take-trim-r", -beat * 1.5)
    _until(page, lambda: _take(server).get("span"), "no block trim")
    assert _take(server)["span"] * 4 == int(_take(server)["span"] * 4) < 16
    assert _take(server)["at_bar"] == 0 and "skip" not in _take(server)
    page.wait_for_function("() => !document.querySelector('.song-view.edging')")


def test_its_words_are_changed_and_sung_again(vox, server, studio, monkeypatch):
    monkeypatch.setattr(takecoach, "available", lambda *a, **k: None)
    monkeypatch.setattr(lyrics, "rewrite", lambda *a, **k: "no time")
    monkeypatch.setattr(
        aivoice,
        "say",
        lambda ask, **k: (np.full(SR, 0.2), lyrics.align("no time", [(0, 1)], 1.0)),
    )
    page = vox
    page.dblclick(".take-chip .wave", force=True)
    box = ".take-edit-words .take-lyrics textarea"
    page.wait_for_selector(".take-sing")
    page.wait_for_timeout(300)
    page.reload()
    page.wait_for_selector(".take-sing")
    page.click(".take-chips >> text=Shorter")
    page.wait_for_function(f"() => document.querySelector('{box}').value === 'no time'")
    page.click("[data-sing-style] >> text=Robotic")
    assert "robotic" in page.input_value(".take-voice [name=style]")
    page.click(".take-sing-go")
    _until(page, lambda: _take(server)["clip"] != "line one", "no new take")
    page.wait_for_selector(".take-said >> text=no time")
    page.wait_for_selector('.take-play[aria-pressed="true"]')  # heard at once
    page.click(".take-play")
    studio.settle()
