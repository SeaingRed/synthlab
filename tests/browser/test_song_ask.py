"""The Song page's asks with a real pointer and keyboard: the Assistant writes
a part and takes it back, a drag along a stacked take hears it there, and
typed words show on the clip."""

import io
import wave

import numpy as np

from synthlab.studio.clips import save_clip
from tests.browser.test_song_playlist import use
from tests.studio.test_song_routes import song_dict


def _wav(level, secs):
    x = (np.full(int(44100 * secs), level) * 32767).astype("<i2")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(44100)
        w.writeframes(x.tobytes())
    return buf.getvalue()


def test_ask_for_a_part_and_take_it_back(studio, server):
    use(server, song_dict())
    page = studio.open("song")
    n = len(server.state.song["tracks"])
    page.click("[data-ai-toggle]")
    page.fill("#ai-text", "a warm pad in the verse")
    page.keyboard.press("Enter")
    said = page.locator(".ai-turn").last
    said.locator("text=Undo").wait_for()
    assert "Verse" in said.inner_text()
    assert len(server.state.song["tracks"]) == n + 1
    said.locator("text=Another").click()
    page.wait_for_function("() => document.querySelectorAll('.ai-turn').length === 2")
    assert len(server.state.song["tracks"]) == n + 1
    page.locator(".ai-turn").last.locator("text=Undo").click()
    page.wait_for_function(
        "(n) => document.querySelectorAll('.arr-track').length === n", arg=n
    )
    page.wait_for_selector(".ai-turn.is-undone")


def test_takes_are_picked_by_a_drag_and_words_show(studio, server):
    use(server, song_dict())
    page = studio.open("song")
    for level in (0.1, 0.2):
        r = page.request.post(
            f"{page.url.split('/view')[0]}/song/take",
            multipart={
                "section_id": "s2",
                "track_id": "ta",
                "at_bar": "0",
                "stack": "1",
                "file": {
                    "name": "t.wav",
                    "mimeType": "audio/wav",
                    "buffer": _wav(level, 4),
                },
            },
            headers={"HX-Request": "true", "Origin": page.url.split("/view")[0]},
        )
        assert r.ok, r.text()[:200]
    page.reload()
    first = page.locator(".comp-take").first
    first.scroll_into_view_if_needed()
    assert page.locator(".comp-take.is-heard").count() == 1
    clip = first.get_attribute("data-clip")
    box = first.bounding_box()
    y = box["y"] + box["height"] / 2
    page.mouse.move(box["x"] + box["width"] * 0.6, y)
    page.mouse.down()
    page.mouse.move(box["x"] + box["width"] * 0.9, y, steps=4)
    page.mouse.up()
    page.wait_for_function(
        "() => document.querySelectorAll('.comp-take.is-heard').length === 2"
    )
    audio = server.state.song["sections"][1]["audio"]
    assert any(a["clip"] == clip and a["skip"] >= 4 for a in audio), audio
    # ☰ on the track's head tucks them away
    page.click("[data-stack-of=ta]")
    assert page.locator(".arr-stack:visible").count() == 0

    # the words, typed in the take's own menu
    save_clip(server.state.data_dir, "vox", np.full(44100 * 4, 0.1))
    page.locator(".take-chip .take-name").first.click()
    menu = page.locator(".take-menu:popover-open")
    menu.locator("textarea").fill("no time to lose")
    menu.get_by_text("Save words").click()
    page.wait_for_selector(".take-line", state="attached")
