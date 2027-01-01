"""A stem is built from the fields its kind names, and its key holds each one.

`render._stem_jobs` hands the key and the build one arrangement with only
`STEM_READS[kind]` on it. So a field a build reads and its kind doesn't name
is silent everywhere, and the tests below fail on it; a field named but left
out of the key is caught here by changing every field in turn.
"""

from dataclasses import fields, replace

import numpy as np
import pytest

from synthlab.studio import arppattern, guitar, render
from synthlab.studio.render import RenderInputs
from synthlab.studio.state import Arrangement
from synthlab.synth import Patch

LEAD = Patch(name="lead", osc1="saw", attack=0.004, release=0.05)
DRIVE = [{"kind": "drive", "params": {"amount": 8.0}}]
# stops at the end of every period: the gcd of both clocks' bars
STOP = [{"kind": "stop", "params": {"beats": 2.0}}]


def _pattern(*trs) -> dict:
    steps = [{**arppattern.STEP_DEFAULT, "tr": tr} for tr in trs]
    return {**arppattern.default(), "steps": steps}


# notes and hits for every field below to act on
ARR = Arrangement(
    bars=1,
    steps_per_bar=8,
    cells=[["A2", 0], ["A2", 1], ["C3", 3], ["E3", 5], ["A2", 5]],
    drums=[["kick", 0], ["hat", 3], ["hat", 4], ["ohat", 2], ["snare", 9]],
    drum_steps=16,
)
ARP = replace(ARR, arp_mode="pattern", arp_pattern=_pattern(1, 2))
LAYER = {"patch": LEAD.to_json(), "cells": ARR.cells, "muted": False, "gain": 1.0}

# another value for every field of an Arrangement
CHANGED = {
    "bpm": 97.0,
    "root": "C2",
    "scale_name": "major",
    "bars": 2,
    "steps_per_bar": 16,
    "swing": 0.4,
    "arp_mode": "up",
    "arp_octaves": 3,
    "cells": [["G2", 0]],
    "velocities": {"0": 0.2, "3": 0.5},
    "slides": [3],
    "cuts": [["A2", 1]],
    "note_chance": {"3": 0.0},
    "drums": [["kick", 4]],
    "drum_params": {"kick": {"decay": 0.9}},
    "drum_bars": 2,
    "drum_steps": 12,
    "drum_swing": 0.5,
    "drum_humanize": 1.0,
    "drum_vel": {"0": 0.2},
    "drum_samples": {"kick": "missing.wav"},
    "drum_mix": {"kick": {"level": 0.3}},
    "drum_chokes": {"kick": "a", "hat": "a"},
    "drum_fx": {"kick": DRIVE},
    "clips": [],
    "drum_hits": {"kick.0": {"r": 3}},
    "drum_row_swing": {"hat": 0.6},
    "drum_kit": "808",
    "drum_mics": {"room": 3.0},
    "strum": 0.5,
    "guitar": dict(guitar.EXAMPLE),
    "meter": "3/4",
    "tuning": "just",
    "ramp": [160.0, 4.0, 0.0],
    "chords": {"bars": []},
    "note_nudge": {"3": 0.3},
    "arp_pattern": _pattern(3),
    "note_feel": {"C3.3": [0.2, -0.3, 1.0]},
    "note_locks": {"0": {"cutoff": 300.0}},
}

BASES = {
    "main": RenderInputs(patch=LEAD, arr=ARR, parts=("synth",)),
    "main arp": RenderInputs(patch=LEAD, arr=ARP, parts=("synth",)),
    "layer": RenderInputs(
        patch=LEAD, arr=ARR, layers=[LAYER], main_muted=True, parts=("synth",)
    ),
    "drums": RenderInputs(patch=LEAD, arr=ARR, parts=("drums",)),
    "drums fx": RenderInputs(
        patch=LEAD,
        arr=replace(
            ARR,
            drums=[["hat", s] for s in range(32)],
            drum_bars=2,
            drum_fx={"hat": STOP},
        ),
        parts=("drums",),
    ),
}


def _stem(inp):
    """(key, audio) of the one stem `inp` renders; (None, None) for none."""
    jobs = render._stem_jobs(inp)
    if not jobs:
        return None, None
    (job,) = jobs
    return render._stem_key(job.kind, job.cache_payload()), render._render_job(job)


def _same(a, b) -> bool:
    return a.shape == b.shape and np.array_equal(a, b)


def test_every_field_has_a_change():
    assert set(CHANGED) == {f.name for f in fields(Arrangement)}


@pytest.fixture(scope="module", params=BASES)
def base(request):
    return request.param, BASES[request.param], _stem(BASES[request.param])


@pytest.mark.parametrize("name", CHANGED)
def test_a_field_that_moves_the_audio_moves_the_key(base, name):
    _label, inp, (key, audio) = base
    new, heard = _stem(replace(inp, arr=replace(inp.arr, **{name: CHANGED[name]})))
    assert new != key or _same(heard, audio)


@pytest.mark.parametrize("name", CHANGED)
def test_a_field_a_kind_does_not_name_reaches_nothing(base, name):
    label, inp, (key, audio) = base
    if name in render.STEM_READS[label.split()[0]]:
        return
    new, heard = _stem(replace(inp, arr=replace(inp.arr, **{name: CHANGED[name]})))
    assert new == key
    assert _same(heard, audio)


def test_the_changes_are_heard():
    """The sweep above proves nothing for a change no render hears."""
    _, lane = _stem(BASES["main"])
    for name in (
        "velocities",
        "slides",
        "cuts",
        "note_chance",
        "swing",
        "strum",
        "note_nudge",
        "note_feel",
        "note_locks",
        "tuning",
        "ramp",
        "meter",
    ):
        arr = replace(ARR, **{name: CHANGED[name]})
        assert not _same(_stem(replace(BASES["main"], arr=arr))[1], lane), name
    _, beat = _stem(BASES["drums"])
    for name in render.STEM_READS["drums"] - {
        "root",
        "scale_name",
        "tuning",
        "bars",
        "drum_samples",
        "drum_kit",
        "drum_mics",
        "drum_bars",
    }:
        arr = replace(ARR, **{name: CHANGED[name]})
        assert not _same(_stem(replace(BASES["drums"], arr=arr))[1], beat), name
    _, stopped = _stem(BASES["drums fx"])
    arr = replace(BASES["drums fx"].arr, bars=2)
    assert not _same(_stem(replace(BASES["drums fx"], arr=arr))[1], stopped)
