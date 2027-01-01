"""The project menu on a real page (routes/projects.py, projects.js):
Ctrl+S, New, and another project opened, from any page."""

from __future__ import annotations

from .test_song import _song_with_a_section, _wait

BAR = "#project-bar .project-name"


def _name(page, title: str) -> None:
    """The song's name is under Song ▾."""
    if not page.is_visible(".song-title"):
        page.click("[popovertarget=song-more]")
    page.fill(".song-title", title)


def test_save_start_another_and_open_the_first_again(studio, server):
    from synthlab.studio import projects

    page = _song_with_a_section(studio, server)
    _name(page, "Night bus")
    page.keyboard.press("Control+s")  # from the field, its edit not yet sent
    _wait(page, lambda: "Night bus" in page.inner_text(BAR), "the saved name")
    studio.settle()
    assert server.state.song["title"] == "Night bus"
    page.click(BAR)
    page.wait_for_selector("#projects-pop .prj.is-open")
    with page.expect_navigation():
        page.click('#projects-pop [hx-post="/projects/new"]')
    page.wait_for_selector(BAR)
    assert "Not saved yet" in page.inner_text(BAR)
    assert not server.state.song["sections"]
    studio.settle()
    page.click(BAR)
    with page.expect_navigation():
        page.click('#projects-pop .prj-open:has-text("Night bus")')
    page.wait_for_selector(".arr-cell.filled")
    assert "Night bus" in page.inner_text(BAR)
    assert [p["name"] for p in projects.rows(server.state.data_dir)] == ["Night bus"]
    studio.settle()
    page.click(BAR)
    page.wait_for_selector("#projects-pop .prj-more")
    page.click("#projects-pop .prj-more summary")
    page.wait_for_selector("#projects-pop .prj-more[open]")


def test_a_version_named_one_change_put_back_and_the_whole_song(studio, server):
    page = _song_with_a_section(studio, server)
    history = '#project-bar button:has-text("History")'
    _name(page, "Night bus")
    page.keyboard.press("Tab")
    _wait(page, lambda: server.state.song.get("title") == "Night bus", "the title")
    page.click(history)
    page.fill("#ver-note", "the good one")
    page.click('#projects-pop button:has-text("Save version")')
    page.wait_for_selector('.ver b:has-text("the good one")')
    page.keyboard.press("Escape")

    _name(page, "Day bus")
    page.keyboard.press("Tab")
    _wait(page, lambda: server.state.song.get("title") == "Day bus", "the new title")
    page.click(history)
    page.wait_for_selector('.prj-hist .prj-state:has-text("Night bus → Day bus")')
    page.click('.ver .prj-open:has-text("the good one")')
    page.wait_for_selector('.ver-rows li:has-text("Title")')
    page.click('.ver-rows button:has-text("Put back")')
    page.wait_for_selector('.ver-body:has-text("exactly this version")')
    assert server.state.song.get("title") == "Night bus"
    page.keyboard.press("Escape")

    _name(page, "Lost bus")
    page.keyboard.press("Tab")
    _wait(page, lambda: server.state.song.get("title") == "Lost bus", "the last title")
    page.click(history)
    page.click('.ver .prj-open:has-text("the good one")')
    with page.expect_navigation():
        page.click('button:has-text("Go back to this version")')
    page.wait_for_selector(".song-title", state="attached")
    assert page.input_value(".song-title") == "Night bus"
    studio.settle()
