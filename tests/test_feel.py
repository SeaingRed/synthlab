"""The keys' playing feel (synthlab/feel.py; docs/engine.md, "Playing
feel"): velocity tone and attack, strike variation, release noise. Full
velocity and the first strike are the sound as made."""

from __future__ import annotations

import numpy as np
import pytest

from synthlab import feel
from synthlab.core import SR, hash_u
from synthlab.sampler import Strikes
from synthlab.synth import Patch, Synth

EP = Patch(
    osc1="saw",
    filter_type="lowpass",
    cutoff=2400.0,
    attack=0.01,
    decay=0.4,
    sustain=0.5,
    release=0.3,
)


def _note(p: Patch, v: float = 1.0, rr: int = 0, dur: float = 0.8, gate=0.5):
    return Synth(p).note(60, dur, velocity=v, gate=gate, rr=rr)


def _centroid(x: np.ndarray) -> float:
    m = x.mean(axis=1)
    s = np.abs(np.fft.rfft(m))
    f = np.fft.rfftfreq(len(m), 1 / SR)
    return float((s * f).sum() / s.sum())


def test_the_hash_array_is_hash_u():
    keys = np.arange(0, 5000, 7)
    want = np.array([hash_u(123456789, int(k)) for k in keys])
    assert np.array_equal(feel.hash_us(123456789, keys), want)


def test_full_velocity_and_the_first_strike_are_the_sound_as_made():
    p = EP.tweak(vel_tone=0.8, vel_attack=0.7, strike_var=0.9)
    assert np.array_equal(_note(p), _note(EP))
    assert feel.at_note(p, 1.0, 0, 60) == (p, 1.0, 1.0)


def test_off_is_never_reached(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("feel reached with every field off")

    monkeypatch.setattr(feel, "at_note", boom)
    monkeypatch.setattr(feel, "release_noise", boom)
    _note(EP, v=0.4, rr=3)


def test_softer_is_darker_with_velocity_tone():
    plain, toned = _note(EP, v=0.4), _note(EP.tweak(vel_tone=0.8), v=0.4)
    assert _centroid(toned) < 0.8 * _centroid(plain)
    q, _, _ = feel.at_note(EP.tweak(vel_tone=1.0), 0.0, 0, 60)
    assert q.cutoff == pytest.approx(2400.0 / 16)  # four octaves at v = 0


def test_fm_brightness_follows_velocity_tone():
    p = Patch(osc1="fm4", fm_index=4.0, fm4_level2=0.8, fm4_level3=0.6, vel_tone=0.5)
    q, _, _ = feel.at_note(p, 0.5, 0, 60)
    assert q.fm_index == pytest.approx(4.0 * 0.75)
    assert (q.fm4_level2, q.fm4_level3) == pytest.approx((0.6, 0.45))
    assert q.fm4_level1 == p.fm4_level1  # the carrier keeps its level


def test_softer_is_slower_with_velocity_attack():
    q, _, _ = feel.at_note(EP.tweak(vel_attack=1.0), 0.0, 0, 60)
    assert q.attack == pytest.approx(0.04)  # x (1 + 3)
    q, _, _ = feel.at_note(EP.tweak(vel_attack=0.5), 0.5, 0, 60)
    assert q.attack == pytest.approx(0.01 * 1.75)


def test_velocity_zero_stays_inside_the_caps():
    from synthlab.params import PARAMS

    p = EP.tweak(cutoff=PARAMS["cutoff"].cap[0], attack=PARAMS["attack"].cap[1])
    q, _, _ = feel.at_note(p.tweak(vel_tone=1.0, vel_attack=1.0), 0.0, 0, 60)
    assert PARAMS["cutoff"].cap[0] <= q.cutoff <= PARAMS["cutoff"].cap[1]
    assert PARAMS["attack"].cap[0] <= q.attack <= PARAMS["attack"].cap[1]


def test_a_repeat_is_never_quite_the_same():
    p = EP.tweak(strike_var=1.0)
    first, second, again = _note(p, rr=0), _note(p, rr=1), _note(p, rr=1)
    assert np.array_equal(first, _note(EP))
    assert not np.array_equal(first, second)
    assert np.array_equal(second, again)  # a count, never a random draw
    for k in range(1, 40):
        _, ratio, gain = feel.at_note(p, 1.0, k, 60)
        assert abs(1200 * np.log2(ratio)) <= 8.0 + 1e-9
        assert abs(20 * np.log10(gain)) <= 1.5 + 1e-9


def test_a_strike_var_patch_counts_its_strikes():
    count = Strikes(EP.tweak(strike_var=0.3))
    assert [count(60), count(62), count(60), count(60)] == [0, 0, 1, 2]
    plain = Strikes(EP)
    assert [plain(60), plain(60)] == [0, 0]


def test_a_key_comes_up_with_its_noise():
    p = EP.tweak(rel_noise=1.0, rel_noise_tone=0.5)
    quiet, noisy = _note(EP), _note(p)
    at = int(0.5 * SR)
    assert np.array_equal(quiet[:at], noisy[:at])  # nothing before the gate
    extra = noisy[at : at + int(0.06 * SR)] - quiet[at : at + int(0.06 * SR)]
    assert float(np.sqrt((extra**2).mean())) > 0.01
    assert np.array_equal(noisy[at + int(0.06 * SR) :], quiet[at + int(0.06 * SR) :])
    # softer, quieter: x sqrt(v)
    soft = _note(p, v=0.25)[at : at + 400] - _note(EP, v=0.25)[at : at + 400]
    loud = extra[:400]
    assert float(np.abs(soft).max()) == pytest.approx(0.5 * float(np.abs(loud).max()))


def test_the_noise_is_cut_where_the_buffer_ends():
    p = EP.tweak(rel_noise=1.0, release=0.01)
    out = Synth(p).note(60, 0.52, velocity=1.0, gate=0.5)
    assert out.shape == Synth(EP.tweak(release=0.01)).note(60, 0.52, gate=0.5).shape
    assert np.all(np.isfinite(out))


def test_the_noise_tone_moves_its_band():
    lo = feel.release_noise(
        EP.tweak(rel_noise=1.0, rel_noise_tone=0.0), 4000, 0, 1.0, 60, SR
    )
    hi = feel.release_noise(
        EP.tweak(rel_noise=1.0, rel_noise_tone=1.0), 4000, 0, 1.0, 60, SR
    )
    assert _centroid(np.column_stack([lo, lo])) < _centroid(np.column_stack([hi, hi]))


def test_the_noise_is_the_band_pass_loop_the_worklet_runs():
    """feel.release_noise filters through core._lfilter (the native kernel);
    voice-worklet.js runs the same band-pass as a direct-form-I loop: they
    agree to float rounding."""
    p = EP.tweak(rel_noise=0.7, rel_noise_tone=0.35)
    got = feel.release_noise(p, 5000, 100, 0.6, 64, SR)
    m = round(feel.NOISE_S * SR)
    x = 2.0 * feel.hash_us(feel.seed("release", 64), np.arange(m)) - 1.0
    b0, b2, a1, a2 = feel.noise_coeffs(0.35, SR)
    y, x1, x2, y1, y2 = np.empty(m), 0.0, 0.0, 0.0, 0.0
    for i in range(m):
        v = b0 * x[i] + b2 * x2 - a1 * y1 - a2 * y2
        x2, x1, y2, y1 = x1, x[i], y1, v
        y[i] = v
    want = np.zeros(5000)
    want[100 : 100 + m] = y * np.exp(-np.arange(m) / (feel.NOISE_TAU * SR))
    want *= 0.7 * feel.NOISE_LEVEL * np.sqrt(0.6)
    assert np.allclose(got, want, rtol=0, atol=1e-12 * np.abs(want).max())
