"""The blocks a page keeps through an answer (studio/kept.py), as the page
sees them: the Sounds list is the same element after a load and an undo,
its filter with it; a long menu is filled as its popover opens; a clip
row kept through a song edit still asks with where the clip is used now."""

from __future__ import annotations

import numpy as np

from synthlab.studio import schema
from synthlab.studio.clips import save_clip
from tests.studio.test_song_routes import song_dict


def test_the_list_is_the_same_element_after_a_load_and_an_undo(studio, server):
    page = studio.open("editor")
    studio.settle()
    page.evaluate("() => { document.getElementById('preset-list').mine = 1; }")
    was = server.state.patch.name
    page.fill("#dock-filter", "bass")
    card = page.locator(".sound-card.factory:visible").nth(3)
    name = card.get_attribute("data-name")
    with page.expect_response("**/fragment/factory/load") as got:
        card.click()
    assert "data-stub" in got.value.text()
    studio.settle()
    assert page.evaluate("() => document.getElementById('preset-list').mine") == 1
    assert server.state.patch.name == name
    assert page.input_value("#dock-filter") == "bass"
    assert name in page.locator("#sound-bar").inner_text()
    with page.expect_response("**/undo*"):
        page.keyboard.press("Control+z")
    studio.settle()
    assert server.state.patch.name == was
    assert page.evaluate("() => document.getElementById('preset-list').mine") == 1


def test_a_long_menu_fills_as_its_popover_opens(studio):
    page = studio.open("editor")
    studio.settle()
    n = page.evaluate("""() => {
      const s = document.querySelector('select[name=donor][data-options]');
      const before = s.options.length;
      s.closest('[popover]').showPopover();
      return before < 2 && s.options.length;
    }""")
    assert n > 300


def test_a_kept_clip_row_asks_with_where_it_is_used_now(studio):
    t = np.arange(22050) / 44100
    tone = np.column_stack([np.sin(2 * np.pi * 220 * t) * 0.5] * 2)
    state = studio.server.state
    save_clip(state.data_dir, "phrase", tone, meta={"source": "voice take"})
    state.song = schema.conform(song_dict(), schema.nodes().SONG)
    page = studio.open("song")
    studio.settle()
    page.evaluate("() => document.getElementById('clip-drawer').showPopover()")
    row = page.locator('#clip-rows [data-name="phrase"]')
    row.wait_for()
    studio.settle()
    row.evaluate("(e) => { e.mine = 1; }")
    ask = row.locator(".del button")
    assert not ask.get_attribute("hx-confirm")
    row.get_by_role("button", name="Place").first.click()
    page.wait_for_function(
        """() => 'phrase' in JSON.parse(
          document.getElementById('clip-uses')?.dataset.uses || '{}')"""
    )
    studio.settle()
    assert row.evaluate("(e) => e.mine") == 1  # the row did not come again
    # as it is pressed, before htmx reads it
    row.evaluate("""(e) => { const b = e.querySelector('.del button');
      b.addEventListener('click', (v) => v.stopImmediatePropagation(),
        { once: true, capture: true });
      b.click(); }""")
    assert ask.get_attribute("hx-confirm")
