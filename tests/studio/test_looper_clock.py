"""The looper starts clean and plays alone (static/looper.js; docs synths.md,
"The looper"): a page load brings back no slot and no set, and the looper
never starts the page's own ▶ — nothing but its loops plays until the
player presses ▶ themselves. With nothing playing it runs its own silent
clock, which the metronome ticks (click.js)."""

from __future__ import annotations

from pathlib import Path

STATIC = Path("synthlab/studio/static")
LOOPER = (STATIC / "looper.js").read_text(encoding="utf-8")


def test_a_page_load_brings_back_no_slot():
    assert "getItem(KEY" not in LOOPER  # the old slots are never read back
    assert "removeItem(KEY)" in LOOPER  # what an earlier version kept is dropped


def test_it_never_presses_the_pages_play():
    assert "[data-player]" not in LOOPER and ".click()" not in LOOPER


def test_the_metronome_ticks_the_loopers_own_clock():
    assert "S.looperClock" in LOOPER
    assert "looperClock?.()" in (STATIC / "click.js").read_text(encoding="utf-8")
