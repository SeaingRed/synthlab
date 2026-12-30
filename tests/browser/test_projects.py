"""The project menu on a real page (routes/projects.py, projects.js):
Ctrl+S, New, and another project opened, from any page."""

from __future__ import annotations

from .test_song import _song_with_a_section, _wait

BAR = "#project-bar .project-name"


def test_save_start_another_and_open_the_first_again(studio, server):
    from synthlab.studio import projects

    page = _song_with_a_section(studio, server)
    page.fill(".song-title", "Night bus")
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
