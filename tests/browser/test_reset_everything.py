"""Reset everything (the Layout menu) in Chromium: every setting this
browser keeps goes with the session, and Undo brings both back."""

from __future__ import annotations

from tests.browser.conftest import confirm_it
from tests.browser.test_hands import _load

KEPT = "() => Object.keys(localStorage).filter((k) => k.startsWith('synthlab')).sort()"


def _press(studio, page, cmd: str) -> None:
    page.click("[popovertarget=ws-menu]")
    page.click(f'#ws-menu [data-cmd="{cmd}"]')
    with page.expect_event("load", timeout=20000):
        confirm_it(page)
    studio.settle()
    page.wait_for_function("() => window.synthlab?.piano")


def test_every_setting_and_the_sound_go_and_undo_brings_them_back(studio, server):
    page = studio.open("editor")
    was_new = page.evaluate("() => document.documentElement.dataset.density")
    _load(studio, "Acid Alley")
    page.evaluate(
        """() => { localStorage.setItem("synthlab.space", "0.7");
          localStorage.setItem("synthlab.halves", '{"left":"drums","right":"note"}');
          localStorage.setItem("synthlab.looper.boards", "[[\\"mine\\",[]]]");
          document.cookie = "density=comfy; path=/"; }"""
    )
    page.reload()
    studio.settle()
    assert server.state.patch.name == "Acid Alley"
    assert not page.locator(".ws-undo-reset").is_visible()

    _press(studio, page, "Reset everything to the default state")
    assert server.state.patch.name != "Acid Alley"
    assert page.evaluate("() => window.synthlab.space.macro") == 0
    assert page.evaluate("() => localStorage.getItem('synthlab.halves')") is None
    assert "density=comfy" not in page.evaluate("() => document.cookie")
    assert page.evaluate("() => document.documentElement.dataset.density") == was_new
    assert "synthlab.looper.boards" in page.evaluate(KEPT)  # work, not a setting

    _press(studio, page, "Undo “Reset everything”")
    assert server.state.patch.name == "Acid Alley"
    assert page.evaluate("() => window.synthlab.space.macro") == 0.7
    assert "density=comfy" in page.evaluate("() => document.cookie")
    page.click("[popovertarget=ws-menu]")
    assert not page.locator(".ws-undo-reset").is_visible()
    assert studio.unexplained() == []
