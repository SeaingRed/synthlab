"""The Synths page's Sounds dock, Save sound… and the mod mixes: a sound
picked from the list plays from the keys
at once; a click on a row's tags loads it (they used to filter the list
away); ☰ makes the list one line a sound; Save sound… opens under its
button and says where the sound went; the mod matrix's ⚄ mix and ⋯ mixes
set the routes in one move; and the scope does not jump when the voice
count changes. Proves what the page does, not how anything sounds."""

from __future__ import annotations


def _box(page, sel):
    return page.locator(sel).bounding_box()


def test_a_picked_sound_plays_from_the_keys_and_the_list_stays(studio, server):
    page = studio.open("editor")
    studio.settle()
    card = page.locator(".sound-card.factory").nth(2)
    name = card.get_attribute("data-name")
    with page.expect_response("**/fragment/factory/load"):
        card.locator(".tagchips i").first.click()  # a tag is part of the row
    studio.settle()
    assert server.state.patch.name == name
    assert page.input_value("#dock-filter") == ""
    assert not page.locator(".sound-cards li[hidden]").count()
    assert page.evaluate("() => document.activeElement === document.body")
    page.keyboard.down("KeyA")
    page.wait_for_function("() => document.querySelectorAll('.pkey.down').length > 0")
    page.keyboard.up("KeyA")
    # ☰: one line a sound, the tags hidden, remembered
    page.click("#sounds-compact")
    assert page.get_attribute("#sounds-compact", "aria-pressed") == "true"
    assert not card.locator(".tagchips").is_visible()
    page.reload()
    page.wait_for_function("() => !!window.htmx")
    assert page.evaluate(
        "() => document.documentElement.hasAttribute('data-sounds-compact')"
    )


_SHOWN = """() => [...document.querySelectorAll('#preset-list [data-name]')]
  .filter((c) => c.checkVisibility()).map((c) => c.dataset.name)"""


def test_a_genre_holds_while_its_sounds_are_picked_one_after_another(studio, server):
    """Picking a sound redraws the view (a morph), which put the genre menu
    back to its one server option, "All genres": the next sound of the
    genre was a scroll away. The menu and the list now hold the genre."""
    page = studio.open("editor")
    studio.settle()
    page.select_option("#dock-genre", "dnb")
    page.wait_for_function(
        "() => document.querySelectorAll('#preset-list [data-name]').length"
    )
    shown = page.evaluate(_SHOWN)
    assert len(shown) >= 3
    for i in (1, 2):
        with page.expect_response("**/load"):
            page.locator("#preset-list [data-name]:visible").nth(i).click()
        studio.settle()
        assert server.state.patch.name == shown[i]
        assert page.input_value("#dock-genre") == "dnb"
        assert page.evaluate(_SHOWN) == shown
    page.select_option("#dock-genre", "")
    assert len(page.evaluate(_SHOWN)) > len(shown)


def test_save_opens_under_its_button_and_lights_the_saved_row(studio, server):
    page = studio.open("editor")
    studio.settle()
    page.click(".sb-save")
    page.wait_for_selector("#save-dialog:popover-open")
    page.locator("#save-dialog").evaluate(
        "el => Promise.allSettled(el.getAnimations().map(a => a.finished))"
    )
    btn, pop = _box(page, ".sb-save"), _box(page, "#save-dialog")
    # under it (flipped to its left edge when the window's right is short)
    assert pop["x"] < btn["x"] + btn["width"] and pop["x"] + pop["width"] > btn["x"]
    # (a subpixel either way: batched runs land it 0.5 px into the button)
    assert -1 <= pop["y"] - (btn["y"] + btn["height"]) < 40, (btn, pop)
    # the whole sound by default, as the Recipes are
    assert page.is_checked("#save-dialog input[name=include_layers]")
    page.fill("#save-dialog input[name=name]", "Round Two")
    page.click("#save-dialog button[type=submit]")
    page.wait_for_selector('.sound-card.just-saved[data-name="Round Two"]')
    saved = next(server.state.preset_dir().glob("Round*Two*.json")).read_text("utf-8")
    assert '"format": 2' in saved and '"layers"' in saved
    page.wait_for_function(
        "() => document.getElementById('toasts').textContent.includes('in Yours')"
    )


def test_the_mod_matrix_takes_a_mix_in_one_move(studio, server):
    page = studio.open("editor")
    studio.settle()
    page.locator("#panel-mod-matrix").scroll_into_view_if_needed()
    page.click("#panel-mod-matrix .pp-open")
    page.wait_for_selector("#pp-mod-matrix:popover-open")
    with page.expect_response("**/fragment/mod/mix"):
        page.click("#pp-mod-matrix .menu-item:has-text('Wobble')")
    studio.settle()
    p = server.state.patch
    assert (p.mod1_src, p.mod1_dst, p.lfo_sync) == ("lfo", "cutoff", "1/8")
    assert page.input_value("[name=mod1_dst]") == "cutoff"  # the rows follow
    assert not page.evaluate(
        "() => document.getElementById('pp-mod-matrix').matches(':popover-open')"
    )
    with page.expect_response("**/fragment/mod/mix"):
        page.click("#panel-mod-matrix .mix-dice")
    studio.settle()
    routed = sum(
        getattr(server.state.patch, f"mod{i}_src") != "none" for i in range(1, 5)
    )
    assert routed >= 2


def test_the_scope_keeps_its_width_when_the_voice_count_moves(studio):
    page = studio.open("editor")
    studio.settle()
    widths = (
        "() => ['scope', 'spectrum'].map((id) =>"
        " document.getElementById(id).getBoundingClientRect().width)"
    )
    before = page.evaluate(widths)
    page.evaluate(
        "() => { const c = document.getElementById('cpu-meter'); c.hidden = false;"
        " c.textContent = 'CPU 12% · 16 voices · wasm';"
        " document.querySelector('#now-playing .np-label').textContent ="
        " 'the phrase · a long sound name · riff · 2 bars'; }"
    )
    assert page.evaluate(widths) == before


def test_genre_discovery(studio, server):
    page = studio.open("editor")
    studio.settle()
    page.set_default_timeout(5000)
    page.wait_for_selector("#dock-genre option[value=ambient]", state="attached")
    assert page.locator("li[data-expansion]").count() == 60
    page.click("#dock-next")
    assert page.locator("li[data-expansion]").count() == 120
    page.select_option("#dock-genre", "ambient")
    page.click("[data-dock-type=pad]")
    card = page.locator("li[data-expansion] .sound-card").first
    name = card.get_attribute("data-name")
    assert name.startswith("Ambient") and name.endswith("Pad")
    page.fill("#dock-filter", name)
    assert page.locator("li[data-expansion]").count() == 1
    with page.expect_response("**/audition.wav*") as preview:
        card.locator(".dock-hear").click()
    assert preview.value.ok
    page.click("#dock-random")
    with page.expect_response("**/fragment/sound/star"):
        card.locator(".dock-star").click()
    page.wait_for_selector("li[data-expansion] .dock-star[aria-pressed=true]")
    page.reload()
    studio.settle()
    page.click("[data-dock-type=starred]")
    page.click("#dock-recent")
    page.wait_for_selector("li[data-expansion] .dock-star[aria-pressed=true]")
    assert card.get_attribute("data-name") == name
    with page.expect_response("**/fragment/library/load"):
        card.locator(".load").click()
    studio.settle()
    assert server.state.patch.name == name


def test_the_page_raises_no_label_or_summary_issue(studio, server):
    """Chrome's Issues tab: every label has its field, and a card's shut menu
    keeps its own Tab order (a tabindex on its summary is an issue)."""
    server.state.save_preset("One")
    for view in ("editor", "drums"):
        page = studio.open(view)
        assert (
            page.evaluate(
                "() => [...document.querySelectorAll('label')]"
                ".filter((l) => !l.control).map((l) => l.outerHTML)"
            )
            == []
        )
        assert page.locator("summary[tabindex]").count() == 0
    page = studio.open("editor")
    # the list is still one Tab stop outside the shut menus
    assert (
        page.locator(
            "#preset-list .sound-card :is(button, summary)[tabindex='0']"
        ).count()
        == 1
    )


def test_the_list_tucks_away_whole_and_opens_at_a_type(studio):
    """Folded, the list kept a 15 px strip and its scrollbar over the panels."""
    page = studio.open("editor")
    studio.settle()
    assert not page.locator(".dock-quick").is_visible()
    page.keyboard.press("Alt+b")
    assert not page.locator("#sound-dock").is_visible()
    page.click(".dock-quick [data-dock-open=bells]")
    page.wait_for_selector("#sound-dock", state="visible")
    assert page.get_attribute("#dock-chips [data-tone=bells]", "aria-pressed") == "true"
    assert "Marimba" in page.evaluate(_SHOWN)


def test_words_and_traits_narrow_and_a_match_holds(studio, server):
    page = studio.open("editor")
    studio.settle()
    page.wait_for_selector("li[data-expansion]")
    page.fill("#dock-filter", "warm drum and bass pad")
    found = page.evaluate(_SHOWN)
    assert found and all("Pad" in n for n in found), found
    page.fill("#dock-filter", "")
    page.click("[data-dock-trait=short]")
    page.click("[data-dock-type=bass]")
    assert 0 < len(page.evaluate(_SHOWN)) < 60
    page.click("[data-dock-trait=short]")
    page.click("#dock-chips [data-dock-type='']")
    page.click("[data-dock-match=goes]")
    page.wait_for_selector(".dock-match .sound-card")
    want = page.evaluate(_SHOWN)
    assert len(want) == 40
    # its + stacks the pair, and the answer stays for the next one
    with page.expect_response("**/fragment/layer/add"):
        page.locator(".dock-match .sc-more").first.click()
    studio.settle()
    assert page.evaluate(_SHOWN) == want
    page.click("[data-dock-unmatch]")
    assert len(page.evaluate(_SHOWN)) > 40


def test_both_sound_lists_stand_in_columns_and_the_arrows_follow_them(studio):
    """Two sounds a line on Synths and on Song; ↓ keeps the column, → is the
    neighbour."""
    page = studio.page
    page.set_viewport_size({"width": 1920, "height": 1080})
    where = (
        "(sel) => [...document.querySelectorAll(sel)].filter((e) => e.offsetWidth)"
        ".slice(0, 4).map((e) => { const r = e.getBoundingClientRect();"
        " return [Math.round(r.left), Math.round(r.top)]; })"
    )
    for view, sel in (("editor", "#preset-list .sound-card"), ("song", ".snd-row")):
        studio.open(view)
        studio.settle()
        if view == "song":
            page.click("[data-shelf-tab=sounds]")
        page.wait_for_function("(s) => document.querySelector(s)?.offsetWidth", arg=sel)
        (x0, y0), (x1, y1), (x2, y2), _ = page.evaluate(where, sel)
        assert y0 == y1 and x1 > x0 and x2 == x0 and y2 > y0, view
        step = page.evaluate(
            "(sel) => { const r = [...document.querySelectorAll(sel)]"
            ".filter((e) => e.offsetWidth);"
            " const go = (i, k) => r.indexOf(window.synthlab.listStep(r, i, k));"
            " return [go(0, 'ArrowDown'), go(0, 'ArrowRight'),"
            " go(3, 'ArrowUp'), go(1, 'ArrowDown')]; }",
            sel,
        )
        assert step == [2, 1, 1, 3], view
