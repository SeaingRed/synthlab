"""The typing keys' velocity (the keyboard dock's QWERTY Velocity): hard
(1.0, the default), medium, soft, and human (an amount, up to 0.25 either side). A
preference (localStorage), no route; every typed note reads it, and MIDI
and the pen keep their own (studio docs/keys-and-midi.md, "Velocity")."""

from __future__ import annotations

import re
from pathlib import Path

STATIC = Path("synthlab/studio/static")


def _dock(tmp_path) -> str:
    from fastapi.testclient import TestClient

    from synthlab.studio.server import create_app

    return TestClient(create_app(data_dir=tmp_path)).get("/view/editor").text


def test_the_dock_offers_the_typing_velocity(tmp_path):
    html = _dock(tmp_path)
    sel = re.search(r'<select[^>]*id="kbd-vel".*?</select>', html, re.S)
    assert sel, "no #kbd-vel"
    values = re.findall(r'<option value="([\d.]+)"', sel.group(0))
    assert values == ["1", "0.7", "0.45"]  # hard (today's), medium, soft
    assert 'data-cmd="Typing velocity' in sel.group(0)
    # human: an amount, 0 (off, the default) to 0.25 either side
    human = re.search(r'<input[^>]*id="kbd-human"[^>]*>', html)
    assert human, "no #kbd-human slider"
    tag = human.group(0)
    assert 'type="range"' in tag and 'min="0"' in tag and 'max="0.25"' in tag
    assert 'value="0"' in tag


def test_every_typed_note_reads_it_and_nothing_else_does():
    piano = (STATIC / "piano.js").read_text(encoding="utf-8")
    assert "typedVel" in piano and "synthlab.kbdVel" in piano
    # the typing row and the focused key, never a pointer (velOf) or MIDI
    assert piano.count("typedVel()") >= 2
    assert re.search(r"noteOn\(`kbd:.*typedVel\(\)\);", piano)
    for name, least in (("chords.js", 4), ("letters.js", 2), ("columns.js", 1)):
        src = (STATIC / name).read_text(encoding="utf-8")
        assert src.count("typedVel") >= least, name


def test_human_is_an_amount_up_to_a_quarter_either_side():
    piano = (STATIC / "piano.js").read_text(encoding="utf-8")
    assert "synthlab.kbdHumanAmt" in piano
    assert "* 0.12" not in piano  # the old fixed spread
    # a browser that had the old switch on keeps it on, at the widest
    assert re.search(r'kbdHuman"\) === "1" \? "0\.25"', piano)
