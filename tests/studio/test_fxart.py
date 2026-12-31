"""The picture on every effect (`fxart.py`) and the preset it says it stands
on (`fxrack.preset_now`): drawings of the unit's own settings."""

from __future__ import annotations

import re

import pytest

from synthlab.studio import fxart
from synthlab.studio.fxrack import FX_PRESETS, FX_UNITS, clean_chain, rack_rows


def _ys(path: str) -> list[float]:
    return [float(y) for _x, y in re.findall(r"([\d.-]+) ([\d.-]+)", path)]


@pytest.mark.parametrize("kind", FX_UNITS)
@pytest.mark.parametrize("end", (0, 1, 2))
def test_every_unit_draws_at_its_ends_and_its_defaults(kind, end):
    p = {k: r[end] for k, r in FX_UNITS[kind].get("params", {}).items()}
    path = fxart.picture(kind, p)
    assert "nan" not in path and "inf" not in path
    assert all(-0.1 <= y <= fxart.H + 0.1 for y in _ys(path))


def test_the_picture_is_the_settings():
    flat = {"low": 0.0, "mid_freq": 1000.0, "mid_gain": 0.0, "mid_q": 1.0, "high": 0.0}
    assert set(_ys(fxart.picture("eq", flat))) == {fxart.H / 2}
    up = _ys(fxart.picture("eq", {**flat, "high": 9.0}))
    assert up[-1] < up[0]  # the highs lifted: up is louder
    low = _ys(fxart.picture("lowpass", {"cutoff": 800.0, "q": 0.7}))
    assert low[-1] > low[0]


def test_a_unit_names_the_preset_it_stands_on_and_steps_round():
    for kind, presets in FX_PRESETS.items():
        names = ["defaults", *presets]
        for i, (name, set_) in enumerate(presets.items(), 1):
            (row,) = rack_rows([{"kind": kind, "params": set_}])
            now = row["preset"]
            if now["name"] != name:  # two presets that set the same thing
                assert now["name"] in ("Default", *presets), (kind, name)
                continue
            assert now["prev"] == names[i - 1]
            assert now["next"] == names[(i + 1) % len(names)]
    (row,) = rack_rows(clean_chain([{"kind": "eq", "params": {"high": 1.23}}]))
    assert row["preset"]["name"] == "Custom"
