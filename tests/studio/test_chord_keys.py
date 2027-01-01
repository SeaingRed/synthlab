"""Which chord a key plays and how it is laid out (static/chordkeys.js,
its pure half under node): going up the keys never goes down, in any key,
scale and chord type. Pitches only: nobody has listened."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from synthlab.sequencer import NOTE_NAMES, SCALES
from synthlab.studio import chords

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
JS = Path(chords.__file__).parent / "static" / "chordkeys.js"
WHITE = [0, 2, 4, 5, 7, 9, 11]


def _node(tmp_path, body: str, data) -> list:
    run = tmp_path / "run.cjs"
    run.write_text(
        "globalThis.window = globalThis;"
        f"require({json.dumps(str(JS))});"
        "const { place, voiced, pads } = window.synthlab.chordKeys;"
        f"const d = {json.dumps(data)}; console.log(JSON.stringify({body}));",
        encoding="utf-8",
    )
    out = subprocess.run(
        ["node", str(run)], capture_output=True, text=True, check=True, timeout=60
    )
    return json.loads(out.stdout)


def _sets():
    return [
        (root, name, chords.scale_chords(f"{root}3", name))
        for root in NOTE_NAMES
        for name in SCALES
    ]


def test_a_to_quote_climbs_in_every_key_and_scale(tmp_path):
    """Two octaves of white keys: each plays a higher root than the one left
    of it, and seven of them play every degree of a seven-tone key."""
    keys = [12 * o + w for o in (4, 5, 6) for w in WHITE]
    got = _node(
        tmp_path,
        "d[0].map((s) => d[1].map((m) => place(m, s, false, 5)))",
        [[s for _r, _n, s in _sets()], keys],
    )
    for (root, name, _s), row in zip(_sets(), got, strict=True):
        roots = [k["root"] for k in row]
        assert roots == sorted(set(roots)), (root, name, roots)
        if len(SCALES[name]) == 7:
            assert {k["i"] for k in row[:7]} == set(range(7)), (root, name)
            # never more than a tone from the key pressed
            assert all(abs(k["root"] - m) <= 2 for k, m in zip(row, keys, strict=True))


def test_every_key_black_ones_too_never_goes_down(tmp_path):
    keys = list(range(48, 85))
    for near in (False, True):
        got = _node(
            tmp_path,
            f"d[0].map((s) => d[1].map((m) => place(m, s, {json.dumps(near)}, 5)))",
            [[s for _r, _n, s in _sets()], keys],
        )
        for (root, name, s), row in zip(_sets(), got, strict=True):
            roots = [k["root"] for k in row]
            assert roots == sorted(roots), (root, name, near)
            tones = {c["notes"][0] % 12 for c in s}
            for m, k in zip(keys, row, strict=True):
                assert k["root"] % 12 == s[k["i"]]["notes"][0] % 12
                if near and m % 12 in tones:  # a tone of the key is itself
                    assert k["root"] == m


def test_d_major_white_keys_are_its_seven_chords(tmp_path):
    """The reported case: in D major C played Bm (a step down) and both E
    and F played Em."""
    s = chords.scale_chords("D3", "major")
    row = _node(
        tmp_path,
        "d[1].map((m) => place(m, d[0], false, 5))",
        [s, [60, 62, 64, 65, 67, 69, 71]],
    )
    assert [s[k["i"]]["name"] for k in row] == [
        "C#dim",
        "D",
        "Em",
        "F#m",
        "G",
        "A",
        "Bm",
    ]


def test_a_chord_shape_moves_notes_by_octaves_only(tmp_path):
    am, c9 = [57, 60, 64], [60, 64, 67, 70, 74]
    hows = ["", "inv1", "inv2", "open", "drop2", "bass"]
    got = _node(
        tmp_path, "d[0].map((n) => d[1].map((h) => voiced(n, h)))", [[am, c9], hows]
    )
    assert got[0] == [
        am,
        [60, 64, 69],
        [64, 69, 72],
        [57, 64, 72],
        [48, 57, 64],
        [45, *am],
    ]
    for notes, row in zip((am, c9), got, strict=True):
        for v in row:
            assert v == sorted(set(v)) and {n % 12 for n in v} == {
                n % 12 for n in notes
            }
    # smooth: C after Am shares two notes and moves the third two semitones
    assert _node(tmp_path, "voiced(d[0], 'smooth', d[1])", [[60, 64, 67], am]) == [
        55,
        60,
        64,
    ]
    # one or two notes are left alone
    assert _node(tmp_path, "voiced([60, 67], 'inv1')", []) == [60, 67]


def test_the_rows_without_pads_answer_as_pads_do(tmp_path):
    sets, runs = chords.key_chords("C3", "major"), chords.key_runs("C3", "major")
    got = _node(
        tmp_path,
        "['deg:sus4', 'run:bass', 'deg:none'].map((rm) => pads(d[0], d[1], rm)"
        ".map((p) => [p.dataset, p.classList.contains('chord-pad'),"
        " p.classList.contains('harm'), p.getAttribute('aria-label')]))",
        [sets, runs],
    )
    chord, bass, none = got
    assert chord[0][1:] == [True, False, "play Csus4"]
    assert json.loads(chord[0][0]["notes"]) == [48, 53, 55]
    assert bass[0][:3] == [{"midi": "24"}, False, True] and none == []
