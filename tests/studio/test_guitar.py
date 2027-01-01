"""The guitar hand (studio/guitar.py): grips, strokes, patterns, and the one
schedule the loop, a section's chunks and the MIDI file read. Wiring and
contracts: whether it sounds like a guitar is the owner's to hear."""

import json
import shutil
import subprocess
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from synthlab import feel
from synthlab.studio import arrange, guitar, render, schema
from synthlab.studio import song_model as sm
from synthlab.studio.arrange import NOTE_GATE, build_song, note_schedule
from synthlab.studio.render import RenderInputs
from synthlab.studio.schema import arr_dict
from synthlab.studio.server import create_app
from synthlab.studio.state import Arrangement
from synthlab.synth import Patch, Synth

HX = {"HX-Request": "true"}
P = Patch(osc1="pluck", pluck_damping=0.05, release=0.12, filter_type="none")
AM, C = ["A3", "C4", "E4"], ["C4", "E4", "G4"]
# a bar of Am, a bar of C, on a sixteenth grid
CELLS = [[p, s] for p in AM for s in range(16)]
CELLS += [[p, s] for p in C for s in range(16, 32)]
ARR = Arrangement(bpm=120.0, bars=2, steps_per_bar=16, cells=CELLS)


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(data_dir=tmp_path)) as c:
        yield c


def hand(pattern="campfire", shape="open", **kw):
    return replace(ARR, guitar={"pattern": pattern, "shape": shape}, **kw)


def lane(arr):
    return note_schedule(arr)[0]


def names(ms):
    return [guitar.name_of(m) for m in ms]


# --- grips ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "notes, shape, want",
    [
        ([48, 52, 55], "open", "C3 E3 G3 C4 E4"),  # x32010
        ([57, 60, 64], "open", "A2 E3 A3 C4 E4"),  # x02210
        ([52, 55, 59], "open", "E2 B2 E3 G3 B3 E4"),  # 022000
        ([53, 57, 60], "open", "F2 C3 F3 A3 C4 F4"),  # 133211
        ([48, 52, 55], "barre", "C3 G3 C4 E4 G4"),  # x35553
        ([57, 60, 64], "power", "A2 E3 A3"),
        ([47, 50, 54], "low", "B1 F#2 B2"),
        ([60, 64, 67], "played", "C4 E4 G4"),
        ([60], "open", "C4"),
    ],
)
def test_a_chord_is_the_grip_a_guitar_plays(notes, shape, want):
    assert " ".join(names(guitar.voice(notes, shape))) == want


def test_every_common_chord_has_its_tones_and_its_bass_on_six_strings():
    for shape in ("open", "barre"):
        for root in range(48, 60):
            for tones in ((0, 4, 7), (0, 3, 7), (0, 4, 7, 10), (0, 3, 7, 10)):
                got = guitar.voice([root + t for t in tones], shape)
                assert {m % 12 for m in got} == {(root + t) % 12 for t in tones}
                assert got == sorted(got) and 4 <= len(got) <= 6
                assert got[0] % 12 == root % 12


def test_up_the_keys_is_up_the_neck():
    """The "neck" grip keeps the root's octave (the barre folds it into one:
    a run up the keys fell back down the neck part of the way)."""
    for tones in ((0, 4, 7), (0, 3, 7), (0, 3, 7, 10)):
        got = [guitar.voice([r + t for t in tones], "neck") for r in range(52, 78)]
        assert [g[0] for g in got] == list(range(40, 66))
        for r, g in zip(range(52, 78), got, strict=True):
            assert {m % 12 for m in g} == {(r + t) % 12 for t in tones}
            assert g == sorted(g) and 4 <= len(g) <= 6


# --- strokes ----------------------------------------------------------------------


def test_a_down_stroke_gathers_speed_and_an_up_stroke_catches_the_top():
    down = guitar.stroke("D", 6, 0.01)
    assert [s for s, *_ in down] == [0, 1, 2, 3, 4, 5]
    at = [t for _s, t, *_ in down]
    assert at[0] == 0.0 and at == sorted(at)
    assert at[-1] == pytest.approx(0.05, abs=0.002)
    assert at[2] - at[0] > at[5] - at[3]
    up = guitar.stroke("u", 6, 0.01)
    assert [s for s, *_ in up] == [5, 4, 3, 2]
    assert max(v for *_x, v, _m, _l in up) < min(v for *_x, v, _m, _l in down)


def test_a_muted_stroke_is_muted_and_short():
    assert all(
        m == 1.0 and most <= 0.05 for *_x, m, most in guitar.stroke("X", 6, 0.005)
    )
    assert all(0 < m < 1 for *_x, m, _l in guitar.stroke("p", 6, 0.005))
    p = P.tweak(**feel.muted(P, 1.0))
    ring = Synth(P).note("A2", 1.0, gate=0.5)
    chk = Synth(p).note("A2", 1.0, gate=0.5)
    late = slice(8000, 12000)
    assert np.sqrt(np.mean(chk[late] ** 2)) < 0.3 * np.sqrt(np.mean(ring[late] ** 2))
    # the timeline's "_mute" and the note's own `mute` are one sound
    assert np.array_equal(
        arrange._locked(P, [(("_mute", 0.5),)]).release, feel.muted(P, 0.5)["release"]
    )


@pytest.mark.skipif(shutil.which("node") is None, reason="node runs guitar.js")
def test_the_keys_hand_is_the_loops(tmp_path):
    """static/guitar.js's voice and stroke, under node, against this module's."""
    qualities = [(0, 4, 7), (0, 3, 7), (0, 3, 6), (0, 4, 7, 10), (0, 3, 7, 10, 14)]
    chords = [[r + t for t in q] for r in range(46, 70) for q in qualities]
    voices = [(c, s) for c in chords for s in guitar.SHAPES]
    kinds = "DdUuSsXxPpBb015"
    strokes = [(k, n, 0.007, i) for k in kinds for n in (1, 3, 5, 6) for i in (0, 11)]
    js = Path(guitar.__file__).parent / "static" / "guitar.js"
    run = tmp_path / "run.cjs"
    run.write_text(
        "globalThis.window = globalThis;"
        f"require({json.dumps(str(js))});"
        "const { voice, stroke } = window.synthlab.guitar;"
        f"const v = {json.dumps(voices)}, s = {json.dumps(strokes)};"
        "console.log(JSON.stringify([v.map((a) => voice(...a)),"
        " s.map((a) => stroke(...a))]));",
        encoding="utf-8",
    )
    out = subprocess.run(
        ["node", str(run)], capture_output=True, text=True, check=True, timeout=60
    )
    got_v, got_s = json.loads(out.stdout)
    assert got_v == [guitar.voice(c, s) for c, s in voices]
    for args, mine in zip(strokes, got_s, strict=True):
        for a, b in zip(mine, guitar.stroke(*args), strict=True):
            assert a[0] == b[0] and a[3:] == list(b[3:]), args
            assert a[1:3] == pytest.approx(b[1:3], abs=1e-12), args


# --- the schedule -----------------------------------------------------------------


def test_the_pattern_strikes_where_it_says_and_a_string_rings_until_it_is_struck():
    got = lane(hand())
    firsts = sorted({round(s * 4) / 4 for s, *_ in got if s < 4})
    assert firsts == [0.0, 1.0, 1.5, 2.5, 3.0, 3.5]
    assert {n for s, _d, n, *_ in got if s < 4} == set(
        names(guitar.voice([57, 60, 64]))
    )
    # one string, one note at a time
    for name in {n for _s, _d, n, *_ in got}:
        mine = sorted((s, d * NOTE_GATE) for s, d, n, *_ in got if n == name)
        for (a, d), (b, _d) in zip(mine, mine[1:], strict=False):
            assert a + d <= b + 1e-9
    # the chord's change stops what the last one rang
    assert all(s + d * NOTE_GATE <= 4.0 + 1e-6 for s, d, *_ in got if s < 4)


def test_as_drawn_strikes_each_chord_once_and_alternates_between_the_beats():
    cells = [[p, s] for p in AM for s in (0, 4, 6)]
    got = lane(hand("drawn", cells=cells, bars=1))
    assert sorted({round(s * 4) / 4 for s, *_ in got}) == [0.0, 1.0, 1.5]
    assert len([1 for s, *_ in got if 1.4 < s < 2]) == 4  # an up stroke


def test_a_silent_grid_is_not_strummed_and_an_arp_is_not_a_guitar():
    assert lane(hand(cells=[])) == []
    arp = replace(ARR, arp_mode="up")
    assert note_schedule(replace(arp, guitar=guitar.EXAMPLE)) == note_schedule(arp)


@pytest.mark.parametrize("pattern", list(guitar.PATTERNS))
def test_every_pattern_plays_in_every_meter(pattern):
    text = guitar.PATTERNS[pattern][1]
    assert set(text) <= set(".DdUuSsXxPpBb012345")
    for m, spb in (("4/4", 16), ("3/4", 12), ("6/8", 12)):
        got = lane(hand(pattern, meter=m, steps_per_bar=spb))
        assert got and all(d > 0 and 0 < v <= 1 for _s, d, _n, v, *_ in got)


# --- a song's section, chunk by chunk ------------------------------------------------


@pytest.mark.parametrize("pattern", ["campfire", "drawn", "travis", "gallop"])
def test_a_section_in_chunks_is_the_section_whole(pattern):
    """A chord held over a chunk's edge, under a moving top note, is strummed
    on by the next chunk as it is in the whole."""
    song = sm.new_song(120.0, "A1", "minor")
    tid = sm.add_track(song, "synth", "Gtr", patch=P.to_json())
    cells = [["A3", s] for s in range(64)]
    cells += [["C4", s] for s in range(24)] + [["B3", s] for s in range(24, 64)]
    cells += [["E4", s] for s in range(8, 40)]
    data = {
        "cells": cells,
        "bars": 4,
        "steps_per_bar": 16,
        "guitar": {"pattern": pattern, "shape": "open"},
        "velocities": {"0": 0.7, "24": 0.5},
    }
    pid = sm.add_pattern(song, "notes", "Chords", data)
    sm.set_cell(song, sm.add_section(song, "A", 8), tid, pid)
    song = schema.conform(song, schema.nodes().SONG)
    parts = sm.section_arrangement(song, song["sections"][0])
    n = parts.cycle_bars
    split = []
    for b in range(n):
        w = parts.window(b, b + 1)
        got = note_schedule(w.arr, (), False, w.breaks)[0]
        split += [(s + 4 * b, *rest) for s, *rest in got]
    whole = note_schedule(parts.window(0, n).arr, (), False, parts.window(0, n).breaks)[
        0
    ]
    assert len(whole) > 10

    def rounded(events):
        return sorted((round(s, 6), round(d, 6), *r) for s, d, *r in events)

    assert rounded(split) == rounded(whole)


# --- absent means absent ------------------------------------------------------------


def test_off_the_field_is_written_nowhere_and_no_key_moves():
    assert "guitar" not in arr_dict(ARR) and "guitar" in arr_dict(hand())
    conformed = schema.conform(arr_dict(ARR), schema.nodes().ARRANGEMENT)
    assert "guitar" not in conformed
    (job,) = render._stem_jobs(RenderInputs(patch=P, arr=ARR, parts=("synth",)))
    assert "guitar" not in job.payload
    (job,) = render._stem_jobs(RenderInputs(patch=P, arr=hand(), parts=("synth",)))
    assert job.payload["guitar"]["pattern"] == "campfire"
    assert guitar.clean({"pattern": "nope"}) == {} == guitar.clean(None)
    assert guitar.clean({"pattern": "funk", "shape": 3})["shape"] == "open"


def test_a_layer_has_its_own_hand_and_a_follower_the_main_lanes():
    own = {"patch": P.to_json(), "cells": CELLS, "guitar": guitar.EXAMPLE}
    plain = {"patch": P.to_json(), "cells": CELLS}
    follower = {"patch": P.to_json(), "cells": [], "follow": {"octave": 0}}
    main, a, b, c = note_schedule(hand(), [own, plain, follower])
    assert a == main and len(b) == 4 and len(c) == len(main)


def test_the_loop_renders_its_strokes():
    out = build_song(P, hand()).render(normalize=0)
    assert np.isfinite(out).all() and np.abs(out).max() > 0.05


def test_each_slot_keeps_its_hand_and_the_form_writes_it(client):
    s = client.app.state.studio
    page = client.get("/view/perform").text
    assert 'name="guitar"' in page and 'name="guitar_shape"' in page
    grid = {"bars": "1", "steps": "16", "cell.A1.0": "on"}
    client.post(
        "/fragment/arrangement",
        data=grid | {"guitar": "funk", "guitar_shape": "barre"},
        headers=HX,
    )
    assert s.arrangement.guitar == {"pattern": "funk", "shape": "barre"}
    client.post("/fragment/arrangement", data={"bpm": "100"}, headers=HX)
    assert s.arrangement.guitar["pattern"] == "funk"  # another form leaves it
    s.select_layer(1)
    s.arrangement = replace(s.arrangement, guitar={})
    s.select_layer(0)
    assert s.arrangement.guitar["pattern"] == "funk"
    assert "guitar" not in s.layers[1]["seq"]
    client.post(
        "/fragment/arrangement",
        data=grid | {"guitar": "", "guitar_shape": "open"},
        headers=HX,
    )
    assert s.arrangement.guitar == {}
