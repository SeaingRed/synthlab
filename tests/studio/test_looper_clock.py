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


def test_space_on_the_synths_page_is_always_the_loopers():
    assert "looperSpace" not in LOOPER  # no "Space records" switch: never the phrase
    letters = (STATIC / "letters.js").read_text(encoding="utf-8")
    assert "S.looper?.space?.(sp.e)" in letters  # the letters layout's Space tap too
    transport = (STATIC / "transport.js").read_text(encoding="utf-8")
    assert "S.looper?.idle?.()" in transport  # the status line: what Space does


def test_it_records_the_whole_mix_but_never_its_own_loops():
    audio = (STATIC / "audio.js").read_text(encoding="utf-8")
    assert "getOut: () => out" in audio  # after the mix: the volume, the limiter
    assert "connect(S.getOut())" in LOOPER  # the loops play in after the mix
    assert "S.getMaster()" in LOOPER  # the mix is what it records ("everything")
    assert "getMaster()" not in LOOPER.split("function gainOf")[1].split("}")[0]


def test_looper_shows_beats_progress_and_fixed_length():
    frag = Path("synthlab/studio/templates/fragments/looper.html").read_text(
        encoding="utf-8"
    )
    assert 'id="looper-beats"' in frag
    assert 'data-looper="len"' in frag
    assert 'data-looper="count"' in frag
    assert 'data-looper="dub"' in frag
    assert 'class="looper-left"' in frag
    assert 'class="looper-wave"' in frag
    assert 'class="looper-prog"' in frag
    assert "queued-play" in LOOPER and "queued-stop" in LOOPER
    assert "paintBeats" in LOOPER
    assert "mixBuf" in LOOPER and "drawWave" in LOOPER and "countIn" in LOOPER
