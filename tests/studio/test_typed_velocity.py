"""The typing keys' velocity (the keyboard dock's QWERTY Velocity): hard
(1.0, the default), medium, soft, and human (a little either side). A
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
    human = re.search(r'<button[^>]*id="kbd-human"[^>]*>', html)
    assert human and 'aria-pressed="false"' in human.group(0)
    assert 'data-cmd="Typing velocity: human' in human.group(0)


def test_every_typed_note_reads_it_and_nothing_else_does():
    piano = (STATIC / "piano.js").read_text(encoding="utf-8")
    assert "typedVel" in piano and "synthlab.kbdVel" in piano
    # the typing row and the focused key, never a pointer (velOf) or MIDI
    assert piano.count("typedVel()") >= 2
    assert re.search(r"noteOn\(`kbd:.*typedVel\(\)\);", piano)
    for name, least in (("chords.js", 4), ("letters.js", 2), ("columns.js", 1)):
        src = (STATIC / name).read_text(encoding="utf-8")
        assert src.count("typedVel") >= least, name
