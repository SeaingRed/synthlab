"""The keys' second round of FX in the studio: the reverse delay, the freeze
and the shimmer hall on every rack, live (fx3-worklet.js), with presets
and a mix lane; the live compressor's keys presets. The engine is
tests/test_effects_keys.py, the live parity tests/studio/test_live_fx.py.
What this cannot hold: how they sound (nobody has listened)."""

from __future__ import annotations

import pytest

from synthlab.studio import fxlive
from synthlab.studio.agent.tools import AGENT_FX
from synthlab.studio.curves import FX_LANES
from synthlab.studio.fxrack import (
    FX_PRESETS,
    FX_UNITS,
    KEYS_FX_UNITS,
    SPACE_KINDS,
    clean_chain,
    resolve_unit,
    unit_preset,
)
from synthlab.studio.state import Arrangement

NEW = ("reverse", "freeze", "hall")


@pytest.mark.parametrize("kind", NEW)
def test_each_new_unit_is_on_the_rack_live_with_presets_and_a_mix_lane(kind):
    assert kind in FX_UNITS and kind in KEYS_FX_UNITS
    assert fxlive.FX_LIVE[kind] == "js"
    assert kind in SPACE_KINDS  # a keys chain goes in front of it
    assert FX_LANES[kind] == ("mix",)
    assert kind not in AGENT_FX  # the agent's schema has a size budget
    assert len(FX_PRESETS[kind]) >= 4
    for name in FX_PRESETS[kind]:
        (unit,) = clean_chain([{"kind": kind, "params": unit_preset(kind, name)}])
        assert fxlive.live_chain([unit], Arrangement(), drums=False)


def test_the_reverse_delay_syncs_as_the_delay_does():
    arr = Arrangement(bpm=120.0)
    (u,) = clean_chain([{"kind": "reverse", "params": {"sync": 2.0}}])
    assert resolve_unit(u, arr) == (
        "reverse",
        {"time": 0.25, "feedback": 0.3, "mix": 0.5},
    )
    (u,) = clean_chain([{"kind": "reverse", "params": {"sync": 0.0, "time": 0.8}}])
    assert resolve_unit(u, arr)[1]["time"] == pytest.approx(0.8)


def test_the_halls_interval_is_a_menu_of_semitones():
    assert FX_UNITS["hall"]["choices"]["interval"][0] == "octave"
    (u,) = clean_chain([{"kind": "hall", "params": {"interval": 1.0}}])
    assert resolve_unit(u, Arrangement())[1]["interval"] == 7.0
    (u,) = clean_chain([{"kind": "hall", "params": {"interval": 4.0}}])
    assert resolve_unit(u, Arrangement())[1]["interval"] == -12.0


def test_the_live_compressor_reads_as_one_and_has_keys_presets():
    assert FX_UNITS["vox_comp"]["label"] == "Live comp"
    assert fxlive.FX_LIVE["vox_comp"] == "js"
    keys = {"Piano level", "EP glue", "Organ punch", "Pad smooth", "Keys parallel"}
    assert keys <= set(FX_PRESETS["vox_comp"])
    # the vocal ones stand
    assert {"Gentle", "Vocal", "Squashed", "Parallel"} <= set(FX_PRESETS["vox_comp"])
    assert unit_preset("vox_comp", "Keys parallel")["mix"] < 1.0
