"""The Assistant with a real pointer and keyboard: an answer that lands on
another page than it was asked on, asking from the framed Synths of the Song
page, its head at a narrow window, a half-typed draft beside a suggestion, and
Escape with a menu over it. The model is scripted (test_agent.FakeClient), held
back by an event where the page is to change first: nothing reaches Gemini."""

from __future__ import annotations

import threading

import pytest

from synthlab.studio import gemini, songask
from synthlab.studio.agent.client import Reply
from tests.browser.test_song_playlist import use
from tests.studio.test_agent import FakeClient, calls
from tests.studio.test_song_routes import song_dict


def _script(server, *, hold: threading.Event | None = None, cutoff: int = 777):
    """One round that closes the filter, then a word."""
    fake = FakeClient(
        [calls(("set_params", {"params": {"cutoff": cutoff}})), Reply("Darker.")],
        (lambda: hold.wait(15)) if hold else None,
    )
    agent = server.app.state.svc.agent
    agent.client_factory = lambda cfg: fake
    agent._client = None
    return agent


def _ask(page, words: str) -> None:
    if not page.locator("#assistant").is_visible():
        page.click(".ai-open")
    page.fill("#ai-text", words)
    page.keyboard.press("Enter")
    page.wait_for_selector("#ai-wait")


def _until(page, check, what: str) -> None:
    for _ in range(200):
        if check():
            return
        page.wait_for_timeout(50)
    raise AssertionError(what)


@pytest.mark.parametrize("to", ["song", "drums", "perform"])
def test_a_sounds_answer_lands_on_the_page_you_went_to(studio, server, to):
    hold = threading.Event()
    agent = _script(server, hold=hold)
    page = studio.open("editor")
    _ask(page, "darker please")
    studio.nav(to)
    hold.set()
    _until(page, lambda: agent.turns and not agent.busy, "no answer")
    studio.quiet()
    assert page.locator("#view").get_attribute("data-view") == to
    assert page.url.endswith(f"/view/{to}")
    assert server.state.patch.cutoff == 777  # done all the same
    if to == "song":  # the chat is beside this page too
        page.wait_for_selector(".ai-turn:has-text('darker please')")
        assert page.locator("#ai-wait").count() == 0
    else:
        assert "see it on Synths" in page.locator("#toasts").inner_text()
    studio.nav("editor")
    page.wait_for_selector(".ai-turn:has-text('Darker.')")
    assert page.locator("#sound-bar").count() == 1


def test_a_songs_answer_lands_on_synths(studio, server, monkeypatch):
    hold = threading.Event()

    def answer(brief, config=None):
        hold.wait(15)
        act = {"op": "tone", "track": "t1", "amount": 1}
        said = "A bit more air."
        return {"actions": [act], "reply": said, "tokens": 0, "cost": None}

    monkeypatch.setattr(gemini, "available", lambda config=None: None)
    monkeypatch.setattr(songask, "ask", answer)
    use(server, song_dict())
    page = studio.open("song")
    before = server.state.song
    _ask(page, "something like the sea at night?")
    studio.nav("editor")
    page.wait_for_selector("#ai-wait")  # still working, said here too
    hold.set()
    page.wait_for_selector(".ai-turn:has-text('A bit more air.')")
    studio.quiet()
    assert server.state.song != before
    assert page.locator("#view").get_attribute("data-view") == "editor"
    assert page.locator("#song-topbar, #song-arranger").count() == 0
    assert not page.evaluate("() => !!window.synthlab.songClock?.().playing")


def test_a_tracks_sound_is_asked_for_and_undone_on_the_song(
    studio, server, monkeypatch
):
    """A sound in more than dark or bright: the sound agent's, on a draft."""
    monkeypatch.setattr(gemini, "available", lambda config=None: None)
    _script(server)
    use(server, song_dict())
    page = studio.open("song")
    was = server.state.song["tracks"][1]["patch"]["cutoff"]
    _ask(page, "make the bass wider")
    page.wait_for_selector(".ai-turn:has-text('Bass: Darker.')")
    assert server.state.song["tracks"][1]["patch"]["cutoff"] == 777
    assert "100 tokens" in page.locator(".ai-turn .ai-cost").inner_text()
    page.click(".ai-turn [hx-post='/fragment/agent/undo']")
    page.wait_for_selector(".ai-turn.is-undone")
    assert server.state.song["tracks"][1]["patch"]["cutoff"] == was


def test_the_panels_undo_goes_while_your_own_edit_is_the_newest(studio, server):
    _script(server)
    page = studio.open("editor")
    _ask(page, "darker please")
    undo = ".ai-turn [hx-post='/fragment/agent/undo']"
    page.wait_for_selector(undo)
    page.evaluate(
        "() => synthlab.tweak(document.querySelector('[name=resonance]'), 0.6)"
    )
    page.wait_for_selector(undo, state="detached")
    studio.quiet()
    page.evaluate("() => document.activeElement.blur()")
    page.keyboard.press("Control+z")
    page.wait_for_selector(undo)  # the turn's own step is the newest again


def test_asking_from_the_framed_sound_opens_this_pages_assistant(studio, server):
    use(server, song_dict())
    page = studio.page
    page.set_viewport_size({"width": 1920, "height": 1080})
    studio.open("song")
    page.evaluate("() => synthlab.inspect('t1', 'sound')")
    frame = page.frame_locator(".dock-frame")
    frame.locator('.sb-split [popovertarget="evolve-menu"]').click()
    frame.locator("#evolve-menu [data-ai-open]").click()
    page.wait_for_selector("#assistant", state="visible")
    assert page.evaluate("() => document.activeElement.id") == "ai-text"
    name = next(t["name"] for t in server.state.song["tracks"] if t["id"] == "t1")
    assert page.locator("#ai-about").inner_text().startswith(name)
    was = server.state.patch.cutoff
    page.keyboard.type("make it darker")
    page.keyboard.press("Enter")
    page.wait_for_selector(f".ai-did:has-text('{name} is darker.')")
    _until(page, lambda: server.state.patch.cutoff < was, "the edited sound stayed")


@pytest.mark.parametrize("view", ["editor", "song"])
def test_its_head_is_in_reach_in_a_narrow_window(studio, view):
    page = studio.page
    page.set_viewport_size({"width": 1366, "height": 768})
    studio.open(view)
    page.click(".ai-open")
    page.wait_for_timeout(400)
    for name in ("New chat", "Past chats", "What it has used"):
        page.click(f'.ai-head [aria-label="{name}"]', timeout=2000)
    page.keyboard.press("Escape")
    page.click('.ai-head [aria-label="Close the Assistant"]', timeout=2000)
    page.wait_for_selector("#assistant", state="hidden")
    page.click(".ai-open", timeout=2000)  # the strip is still the strip
    page.wait_for_selector("#assistant", state="visible")


def test_a_suggestion_leaves_the_draft_alone(studio, server):
    _script(server)
    page = studio.open("editor")
    page.click(".ai-open")
    page.fill("#ai-text", "and then a slow")
    page.locator("[data-ai-say]").first.click()
    page.wait_for_selector(".ai-turn:has-text('Darker.')")
    studio.quiet()
    assert page.input_value("#ai-text") == "and then a slow"
    assert server.app.state.svc.agent.turns[-1].request != "and then a slow"
    page.fill("#ai-text", "")
    page.keyboard.press("ArrowUp")  # the last request, whichever way it went
    assert page.input_value("#ai-text") == server.app.state.svc.agent.turns[-1].request
    # refused: the draft is still what was typed
    server.app.state.svc.agent.turns_used = 10_000
    page.fill("#ai-text", "a draft")
    page.locator("[data-ai-say]").first.click()
    page.wait_for_selector("#toasts :text('What it has used')")
    assert page.input_value("#ai-text") == "a draft"
    page.keyboard.press("Enter") if page.evaluate(
        "() => document.activeElement.id === 'ai-text'"
    ) else page.click(".ai-send")
    studio.quiet()
    assert page.input_value("#ai-text") == "a draft"  # its own words came back
    studio.problems.clear()  # (the refusals are 422s, which the console logs)


def test_another_version_leaves_the_draft_alone(studio, server):
    use(server, song_dict())
    page = studio.open("song")
    _ask(page, "a warm pad in the verse")
    page.wait_for_selector("[data-ai-again]")
    n = len(server.state.song["tracks"])
    page.fill("#ai-text", "half a tho")
    page.click("[data-ai-again]")
    page.wait_for_function("() => document.querySelectorAll('.ai-turn').length === 2")
    studio.quiet()
    assert page.input_value("#ai-text") == "half a tho"
    assert len(server.state.song["tracks"]) == n
    assert page.locator(".ai-turn.is-undone").count() == 1


def test_choosing_ask_shuts_the_menu_and_escape_takes_one_thing(studio):
    page = studio.open("editor")
    page.click('#sound-bar [popovertarget="evolve-menu"]')
    page.click("#evolve-menu [data-ai-open]")
    page.wait_for_selector("#assistant", state="visible")
    assert page.locator("#evolve-menu:popover-open").count() == 0
    assert page.evaluate("() => document.activeElement.id") == "ai-text"
    page.evaluate("() => document.getElementById('send-menu').showPopover()")
    page.focus("#ai-text")
    page.keyboard.press("Escape")
    assert page.locator("#send-menu:popover-open").count() == 0
    assert page.locator("#assistant").is_visible()
    page.keyboard.press("Escape")
    page.wait_for_selector("#assistant", state="hidden")
    at = "() => document.activeElement.getAttribute('popovertarget')"
    assert page.evaluate(at) == "evolve-menu"  # where the hand came from


@pytest.mark.parametrize("width", [1366, 1920, 2560])
def test_check_the_song_opens_under_its_button(studio, server, width):
    use(server, song_dict())
    page = studio.page
    page.set_viewport_size({"width": width, "height": 800})
    studio.open("song")
    button = page.locator(".song-menu-btn").bounding_box()

    def placed():
        page.wait_for_timeout(300)  # (a popover slides the last of the way)
        box = page.locator("#song-check").bounding_box()
        assert 0 <= box["y"] - (button["y"] + button["height"]) < 12, box
        assert abs(box["x"] - button["x"]) < 4, box
        assert box["x"] + box["width"] <= width

    page.click(".song-menu-btn")
    page.click(".song-check-btn")
    placed()
    page.keyboard.press("Escape")
    assert page.locator("#song-check:popover-open").count() == 0
    page.keyboard.press("Escape")
    page.evaluate(
        "() => synthlab.commands().find((c) => c.label === 'Check the song').el.click()"
    )
    placed()


@pytest.mark.parametrize("size", [(1366, 768), (1920, 1080), (2560, 1400)])
def test_the_framed_sound_has_its_pad_effects_and_bass_check(studio, server, size):
    use(server, song_dict())
    page = studio.page
    page.set_viewport_size({"width": size[0], "height": size[1]})
    studio.open("editor")
    page.click("#pd-looper")  # open on Synths: none of the frame's business
    studio.open("song")
    page.evaluate("() => synthlab.inspect('t1', 'sound')")
    frame = page.frame_locator(".dock-frame")
    frame.locator("#pd-xy").wait_for()
    assert not frame.locator("#pd-looper").is_visible()
    assert frame.locator("#play-deck").bounding_box()["height"] < 2
    within = page.locator(".dock-frame").bounding_box()
    for tab, what in (("xy", "#xypad"), ("fx", "#pfx"), ("bass", "#bass-module")):
        frame.locator(f"#pd-{tab}").click()
        box = frame.locator(what).bounding_box()
        assert box["height"] > 40 and box["y"] >= within["y"], (tab, box, within)
        page.wait_for_timeout(350)
        deck = frame.locator("#play-deck").bounding_box()
        assert deck["height"] < within["height"] * 0.66, (tab, deck, within)
        assert deck["y"] + deck["height"] <= within["y"] + within["height"] + 1
    assert not frame.locator(".bass-page").is_visible()  # (it would leave the sound)
    frame.locator("#pd-bass").click()
