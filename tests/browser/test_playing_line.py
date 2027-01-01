"""The playing line is on the notes: a grid's track runs from its first step to
its last, and a block on the Song timeline draws its notes over its own bars."""

# ruff: noqa: E501 (the page's own code, a line as it is written there)

import pytest

pytestmark = pytest.mark.browser

# the track of every visible grid's playhead against its first and last step
TRACKS = """() => [...document.querySelectorAll('.grid')].filter((g) => g.offsetWidth && g.querySelector('.playhead')).map((g) => {
  const h = g.querySelector('.playhead'), was = h.style.cssText, c = [...g.querySelector('.gridrow:not(.sliderow)').querySelectorAll('.cell')];
  h.style.display = 'block';
  const r = h.getBoundingClientRect(), a = c[0].getBoundingClientRect(), z = c.at(-1).getBoundingClientRect();
  h.style.cssText = was;
  return [Math.abs(r.left - a.left), Math.abs(r.right - z.right), z.right - a.left, g.clientWidth];
})"""

# a block's drawn notes against the bars it covers (its section's head, which the line crosses)
BLOCKS = """() => [...document.querySelectorAll('.arr-section')].flatMap((th) => {
  const r = th.getBoundingClientRect(), reps = +th.dataset.repeats || 1, per = r.width / reps;
  const cell = document.querySelector(`.arr-cell.filled:not(.trimmed)[data-section-id="${th.dataset.sectionId}"]`);
  return [...(cell?.querySelectorAll('.cell-thumb') || [])].map((t, k) => {
    const q = t.getBoundingClientRect();
    return [Math.abs(q.left - r.left - k * per), Math.abs(q.width - per)];
  });
})"""


def song(studio):
    studio.open("song")
    studio.page.evaluate(
        "() => fetch('/song/start', {method: 'POST', headers: {'HX-Request': 'true',"
        " 'Content-Type': 'application/x-www-form-urlencoded'}, body: 'style=trance&seed=1'}).then((r) => r.status)"
    )
    studio.open("song")
    studio.settle()


@pytest.mark.parametrize("view", ["perform", "drums"])
def test_a_loops_line_runs_from_its_first_step_to_its_last(studio, view):
    studio.open(view)
    studio.settle()
    tracks = studio.page.evaluate(TRACKS)
    assert tracks and all(a < 1.5 and z < 4 for a, z, *_ in tracks), tracks


def test_the_songs_line_is_on_the_notes_of_its_blocks_and_of_the_open_pattern(studio):
    page = studio.page
    song(studio)
    blocks = page.evaluate(BLOCKS)
    assert len(blocks) > 4 and all(x < 1.5 and w < 1.5 for x, w in blocks), blocks
    for n in (0, 14):  # drums, then notes
        page.locator(".arr-cell.filled .cell-btn").nth(n).click()
        page.keyboard.press("Enter")
        page.wait_for_function(
            "() => document.querySelector('#song-drawer .grid .cell')?.offsetWidth"
        )
        studio.quiet()
        tracks = page.evaluate(TRACKS)
        assert tracks and all(a < 1.5 and z < 4 for a, z, *_ in tracks), tracks


def test_a_pattern_wider_than_its_box_follows_the_line(studio):
    page = studio.page
    song(studio)
    page.locator(".arr-cell.filled .cell-btn").first.click()
    page.keyboard.press("Enter")
    page.wait_for_function(
        "() => document.querySelector('#song-drawer .grid .cell')?.offsetWidth"
    )
    studio.quiet()
    at = page.evaluate(
        """() => { const ph = document.querySelector('#song-drawer .grid .playhead'), sc = ph.parentElement;
        for (let i = 0; i < 24; i++) window.synthlab.gridLine(ph, 0.9);
        const x = ph.getBoundingClientRect().left + 0.9 * ph.clientWidth, r = sc.getBoundingClientRect();
        const out = [sc.scrollWidth - sc.clientWidth, sc.scrollLeft, x - r.left, r.width]; ph.style.removeProperty('--phase'); return out; }"""
    )
    assert at[0] > 50 and at[1] > 0 and 0 < at[2] < at[3], at
