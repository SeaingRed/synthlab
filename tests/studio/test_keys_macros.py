"""The keys shelf's knobs (studio docs/sounds-and-breeding.md, "Sound macros
and variants"): every one of the 28 Core keys sounds brings Tone and two or
three more of Room / Drive / Width (or a renamed knob where the word is
wrong), three or four variants, and a mod-wheel route that does something
musical — and nothing at rest. Each knob end and each variant still holds
the bars every new recipe holds (test_style_packs.py) and still plays on
the live keys."""

from __future__ import annotations

import copy

import numpy as np
import pytest

from synthlab.core import SR
from synthlab.studio import fxlive, worklet
from synthlab.studio.recipes import CORE_SHELF, get_recipe, recipe_patch, stack_audio
from synthlab.studio.soundmacros import turned
from synthlab.synth import Patch, Synth

SHELF = dict(CORE_SHELF)["keys"]
KEYS = [name for name in SHELF if not name.startswith("instrument:")]


@pytest.mark.parametrize("name", [n for n in SHELF if n.startswith("instrument:")])
def test_sampled_keys_resolve_to_piano_instruments(name):
    from synthlab.studio import instruments

    instrument = instruments.get(name.removeprefix("instrument:"))
    assert instrument is not None
    assert instruments.patch(instrument).sampler_instrument == "salamander"


def _share(x, lo: float, hi: float) -> float:
    m = x.mean(axis=1) if x.ndim == 2 else x
    p = np.abs(np.fft.rfft(m)) ** 2
    f = np.fft.rfftfreq(len(m), 1 / SR)
    return float(p[(f >= lo) & (f < hi)].sum() / p.sum())


def _at(e: dict, values: list[float]) -> dict:
    """The recipe with its knobs at `values`, as a variant loads it."""
    patch, fx = turned(recipe_patch(e), e["main_fx"], e["macros"], values)
    return {**copy.deepcopy(e), "patch": patch.to_json(), "main_fx": fx}


def _ends(e: dict) -> list[tuple[str, list[float]]]:
    out = []
    for i, m in enumerate(e["macros"]):
        for v in (0.0, 1.0):
            vals = [0.5] * 4
            vals[i] = v
            out.append((f"{m['name']}={v}", vals))
    return out + [(v["name"], v["values"]) for v in e["variants"]]


@pytest.mark.parametrize("name", KEYS)
def test_every_keys_sound_has_its_knobs_and_variants(name):
    e = get_recipe(name)
    assert 3 <= len(e["macros"]) <= 4 and 3 <= len(e["variants"]) <= 4
    assert e["macros"][0]["name"] == "Tone"
    assert len({m["name"] for m in e["macros"]}) == len(e["macros"])
    assert all(1 <= len(m["targets"]) <= 3 for m in e["macros"])
    # every variant turns at least one knob, and only knobs the sound has
    for v in e["variants"]:
        assert any(x != 0.5 for x in v["values"][: len(e["macros"])]), v
        assert all(x == 0.5 for x in v["values"][len(e["macros"]) :]), v


@pytest.mark.parametrize("name", KEYS)
def test_the_mod_wheel_does_something_and_nothing_at_rest(name):
    p = recipe_patch(get_recipe(name))
    wheel = [s for s in range(1, 13) if getattr(p, f"mod{s}_src") == "wheel"]
    assert len(wheel) == 1, wheel
    s = wheel[0]
    assert getattr(p, f"mod{s}_on") == "on" and getattr(p, f"mod{s}_amt") != 0
    off = Patch.from_dict({**p.to_json(), f"mod{s}_src": "none"})

    def note(patch):
        return np.asarray(Synth(patch).note("C4", 0.8, gate=0.6), dtype=float)

    np.testing.assert_array_equal(note(p), note(off))
    moved = note(Patch.from_dict({**p.to_json(), "mod_wheel": 1.0}))
    assert np.max(np.abs(moved - note(p))) > 1e-3


@pytest.mark.parametrize("name", KEYS)
def test_each_knob_end_and_variant_holds_the_bars(name):
    e = get_recipe(name)
    for what, values in _ends(e):
        audio = stack_audio(_at(e, values))
        assert np.all(np.isfinite(audio)), (name, what)
        peak = float(np.abs(audio).max())
        # level is the mix's: a knob may make it quieter (wetter, darker) or
        # louder (driven) — within +3.5 dB of full scale, the loop's and the
        # export's render normalising once at the end; the faults below are
        # held as tightly as at rest
        assert 0.1 < peak <= 1.5, (name, what, peak)
        assert abs(float(audio.mean())) / peak < 0.005, (name, what)
        assert _share(audio, 0.0, 20.0) < 0.01, (name, what)
        assert _share(audio, 0.0, 120.0) < 0.25, (name, what)


@pytest.mark.parametrize("name", KEYS)
def test_the_live_keys_still_play_it_at_every_knob_end(name):
    e = get_recipe(name)
    for what, values in _ends(e):
        t = _at(e, values)
        why = list(worklet.blockers(recipe_patch(t)))
        why += [f"fx:{k}" for k in fxlive.offline_units(t["main_fx"])]
        assert why == [], (name, what, why)


# --- the playing feel (recipes_keys.feel) ----------------------------------


@pytest.mark.parametrize("name", KEYS)
def test_every_keys_sound_has_its_familys_feel(name):
    from synthlab.studio import recipes_keys

    p = recipe_patch(get_recipe(name))
    want = recipes_keys.feel(name)
    assert want, name
    assert {f: getattr(p, f) for f in want} == want
    assert worklet.can_play(p), name  # the feel never sends the keys to WAVs


def test_the_organs_never_darken_and_the_pianos_ring():
    from synthlab.studio import recipes_keys

    organs = [n for n in KEYS if "Organ" in n]
    assert organs and all(recipes_keys.feel(n)["vel_tone"] == 0 for n in organs)
    for n in ("Upright Piano", "Electric Grand", "Tine EP", "Reed EP"):
        assert recipes_keys.feel(n)["pedal_res"] > 0, n
    for n in ("Music Box", "Funk Clav", "Harpsichord", "Drawbar Organ"):
        assert recipes_keys.feel(n)["pedal_res"] == 0, n


@pytest.mark.parametrize("name", ["Upright Piano", "Tine EP", "Funk Clav"])
def test_a_hard_first_strike_is_the_sound_as_made_but_for_its_key_noise(name):
    p = recipe_patch(get_recipe(name))
    plain = p.tweak(vel_tone=0.0, vel_attack=0.0, strike_var=0.0)
    hard = Synth(p).note(60, 1.0, velocity=1.0, gate=0.5, rr=0)
    assert np.array_equal(hard, Synth(plain).note(60, 1.0, velocity=1.0, gate=0.5))
    soft = Synth(p).note(60, 1.0, velocity=0.4, gate=0.5, rr=0)
    flat = Synth(plain).note(60, 1.0, velocity=0.4, gate=0.5)
    assert not np.array_equal(soft, flat)  # a soft strike is its own sound
