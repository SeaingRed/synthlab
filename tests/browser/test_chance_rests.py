"""What chance rests, seen on the grids (static/rests.js), in Chromium: the
first time through while stopped, the one heard while the loop plays, and
an edit of the chance lane marking the note without the grid redrawn."""

from __future__ import annotations

from dataclasses import replace

RESTING = """(pass) => {
  const d = JSON.parse(document.getElementById("chance-rests").dataset.rests).notes;
  const rests = Object.entries(d.rests).filter(([, m]) => m[pass] === "1");
  return rests.map(([n]) => n).sort();
}"""
SHOWN = """() => [...document.querySelectorAll(".grid.roll .cell[data-resting]")]
  .map((c) => c.name).sort()"""


def test_the_resting_notes_follow_the_pass_that_plays(studio, server, tmp_path):
    s = server.state
    with s.lock:
        s.arrangement = replace(
            s.arrangement,
            bpm=180.0,
            bars=1,
            steps_per_bar=16,
            cells=[["A2", n] for n in range(0, 16, 2)],
            note_chance={str(n): 0.5 for n in range(2, 16, 2)},
            drum_bars=1,
            drums=[["kick", 0], ["kick", 8]],
            drum_hits={"kick.8": {"p": 0.5}},
        )
        s.save()
    page = studio.open("perform")
    studio.settle()
    first = page.evaluate(RESTING, 0)
    assert first and page.evaluate(SHOWN) == first
    assert page.locator('.grid.roll .cell[data-p="50"]').count() == 7
    page.locator("#transport .grid.roll").screenshot(path=str(tmp_path / "rests.png"))
    page.click("#play")
    studio.wait_sound()
    page.wait_for_function("() => window.synthlab.loopPasses() === 4")
    # each pass is shown as it is heard: read the pass and the marks together
    seen = page.evaluate(
        """async () => {
          const S = window.synthlab, out = {}, t0 = performance.now();
          while (performance.now() - t0 < 6500) {
            await new Promise((r) => setTimeout(r, 40));
            const at = (S.lineTime() - S.loopStart()) / S.loopDuration();
            if (at < 0 || at % 1 < 0.2 || at % 1 > 0.8) continue;
            out[Math.floor(at) % 4] = [...document.querySelectorAll(
              ".grid.roll .cell[data-resting]")].map((c) => c.name).sort();
          }
          return out;
        }"""
    )
    assert set(seen) == {"0", "1", "2", "3"}
    for p, shown in seen.items():
        assert shown == page.evaluate(RESTING, int(p)), p
    assert len({tuple(v) for v in seen.values()}) > 1
    page.click("#play")
    page.wait_for_function(
        f"(want) => ({SHOWN})().join() === want", arg=",".join(first)
    )
    # the chance lane: a bar dragged to 0, and the note rests every pass; the
    # grid under the hand is the same element
    page.evaluate("() => { document.querySelector('.grid.roll').dataset.mine = '1'; }")
    page.keyboard.press("Escape")
    page.evaluate("() => { document.documentElement.dataset.rollLane = 'chance'; }")
    bar = page.locator('.chancerow .vel-lane[data-step="0"]')
    bar.focus()
    with page.expect_response("**/fragment/arrangement"):
        page.keyboard.press("Home")
    page.wait_for_function(
        "() => document.querySelector('.grid.roll [name=\"cell.A2.0\"]')"
        ".dataset.p === '0'"
    )
    assert "cell.A2.0" in page.evaluate(SHOWN)
    assert page.locator(".grid.roll[data-mine]").count() == 1
    assert studio.unexplained() == []
