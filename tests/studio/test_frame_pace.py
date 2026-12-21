"""Full motion has a pace (frontend.md, "Motion: full or calm"): every loop
that draws itself each frame while something plays asks
`synthlab.paced(key, now)` (colours.js) and draws ~60 times a second on any
display, all on the same frames. On a 240 Hz screen they drew 240 times a
second and the Loops page lagged the whole machine."""

from __future__ import annotations

from pathlib import Path

STATIC = Path("synthlab/studio/static")

PACED = {
    "motion.js": "motion",
    "grid.js": "grid",
    "transport.js": "transport",
    "loopdeck.js": "loopdeck",
    "deckui.js": "deckui",
    "mixer.js": "mixer",
}


def test_colours_defines_one_pace_for_every_loop():
    js = (STATIC / "colours.js").read_text(encoding="utf-8")
    assert "window.synthlab.paced = (key, now) =>" in js
    assert "PACE = 1000 / 64" in js  # a slot a 1/64 s: every frame at 60 Hz


def test_each_self_drawing_loop_asks_the_pace():
    for name, key in PACED.items():
        js = (STATIC / name).read_text(encoding="utf-8")
        assert f'paced?.("{key}", ' in js, name


def test_the_step_leds_are_a_paused_animation_a_step_at_a_time():
    """The lit column is the playhead's ::after, moved a whole step at a time
    (`steps(n)`) by a paused animation seeked from the clock — never a class
    on each lit cell, which repainted the page every step (frontend.md,
    "The energy")."""
    js = (STATIC / "grid.js").read_text(encoding="utf-8")
    assert "easing: `steps(${x.n}, end)`" in js and "x.led.currentTime = at" in js
    assert 'classList.add("now")' not in js
    css = (STATIC / "style.css").read_text(encoding="utf-8")
    assert ".grid[data-running] > .playhead::after {" in css


def test_at_rest_nothing_asks_for_a_frame():
    """A loop asking for a frame and returning still has Chrome build one
    every refresh: at rest motion.js stops, a timer listens for sound, and
    `synthlab.wake` starts every resting loop again (frontend.md, "At
    rest, nothing draws")."""
    motion = (STATIC / "motion.js").read_text(encoding="utf-8")
    assert "window.synthlab.wake = wake;" in motion
    assert "window.synthlab.onWake = (f) => waiters.add(f);" in motion
    for name in ("mixer.js", "pagefill.js"):
        assert "S.onWake?.(" in (STATIC / name).read_text(encoding="utf-8"), name
    song = (STATIC / "song.js").read_text(encoding="utf-8")
    assert "if (!playing || !plan) return;" in song
