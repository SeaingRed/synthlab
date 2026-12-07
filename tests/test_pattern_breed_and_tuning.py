"""Tests for microtonal tuning tables (§3.3) and pattern/beat breeding (§3.2)."""

import math

import numpy as np

from synthlab import core
from synthlab.studio import arrange, schema
from synthlab.studio.gen import pattern_breed
from synthlab.studio.render import RenderInputs
from synthlab.studio.state import Arrangement, StudioState
from synthlab.synth import Patch


def test_parse_scl_and_midi_to_hz():
    scl = """! Just Major
    12-tone Just Intonation
     12
    !
     16/15
     9/8
     6/5
     5/4
     4/3
     45/32
     3/2
     8/5
     5/3
     9/5
     15/8
     2/1
    """
    steps = core.parse_scl(scl)
    assert len(steps) == 12
    assert math.isclose(steps[-1], 1200.0, rel_tol=1e-6)
    # Perfect fifth (7th degree = index 6 = 3/2) over C4 (MIDI 60)
    c4 = core.midi_to_hz(60, tuning=steps, root_midi=60)
    g4 = core.midi_to_hz(67, tuning=steps, root_midi=60)
    assert math.isclose(g4 / c4, 1.5, rel_tol=1e-6)


def test_tuning_12tet_preserves_render_key_and_non_default_moves_it():
    p = Patch()
    arr_default = Arrangement(cells=[("C4", 0), ("G4", 4)])
    arr_ji = Arrangement(cells=[("C4", 0), ("G4", 4)], tuning="Just Intonation")
    assert "tuning" not in schema.arr_dict(arr_default)
    assert schema.arr_dict(arr_ji)["tuning"] == "Just Intonation"

    k1 = RenderInputs(p, arr_default).key()
    k2 = RenderInputs(p, arr_ji).key()
    assert k1 != k2

    # Built song under JI has different frequencies than 12-TET
    s_default = arrange.build_song(p, arr_default).render()
    s_ji = arrange.build_song(p, arr_ji).render()
    assert not np.allclose(s_default, s_ji, atol=1e-4)


def test_arrangement_tuning_round_trips(tmp_path):
    s = StudioState(tmp_path)
    s.arrangement.tuning = "Bohlen-Pierce"
    s.save()
    s2 = StudioState(tmp_path)
    assert s2.arrangement.tuning == "Bohlen-Pierce"


def test_pattern_breed_beats_and_notes_are_deterministic():
    parent_a = [
        ("kick", 0),
        ("kick", 8),
        ("snare", 4),
        ("snare", 12),
        ("hat", 2),
        ("hat", 6),
    ]
    parent_b = [("kick", 0), ("kick", 6), ("clap", 4), ("clap", 12), ("rim", 10)]
    b1 = pattern_breed.breed_beats(
        parent_a, parent_b, bars=1, steps=16, seed=42, count=6
    )
    b2 = pattern_breed.breed_beats(
        parent_a, parent_b, bars=1, steps=16, seed=42, count=6
    )
    assert b1 == b2
    assert len(b1) >= 4
    assert all(0 <= step < 16 for child in b1 for _, step in child["drums"])

    notes_a = [("C3", 0), ("D#3", 4), ("G3", 8), ("A#3", 12)]
    n1 = pattern_breed.breed_notes(notes_a, bars=1, steps=16, seed=7, count=5)
    n2 = pattern_breed.breed_notes(notes_a, bars=1, steps=16, seed=7, count=5)
    assert n1 == n2
    assert len(n1) >= 3


def test_modal_oscillator_renders_audibly():
    from synthlab.synth import Synth

    x = core.osc("modal", 220.0, core.n_samples(0.3))
    assert float(np.max(np.abs(x))) > 0.2
    p = Patch(osc1="modal", release=0.3)
    y = Synth(p).note("A3", 0.3)
    assert float(np.max(np.abs(y))) > 0.05
