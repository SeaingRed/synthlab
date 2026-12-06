"""The keys' second round of FX units (effects.py's last section): the
reverse delay. Each is causal, silent in silence and has an exact live twin
in static/fx3-worklet.js (tests/studio/test_live_fx.py holds it there).
What this cannot hold: how they sound (nobody has listened)."""

from __future__ import annotations

import numpy as np
import pytest

from synthlab import effects as fx
from synthlab.core import SR

# --- the reverse delay ----------------------------------------------------------


def _rev(x, **kw):
    return fx.chain(x, [fx.reverse(**{"mix": 1.0, "feedback": 0.0, **kw})])


def test_reverse_segments_are_even_and_halved():
    assert fx.reverse_segment(0.5) == 22050
    assert fx.reverse_segment(0.25 / SR) == 2  # never shorter than two samples
    assert fx.reverse_segment(1001 / SR) % 2 == 0


def test_an_impulse_comes_back_twice_reversed_weights_summing_to_one():
    d = fx.reverse_segment(0.1)
    x = np.zeros(4 * d)
    t0 = 100
    x[t0] = 1.0
    y = _rev(x, time=0.1)
    hits = np.flatnonzero(np.abs(y) > 1e-12)
    # head A plays segment 0 backwards through segment 1; head B, half a
    # segment behind, plays its own first segment through its next
    assert list(hits) == [d - 1 - t0, 2 * d - 1 - t0]
    assert y[hits].sum() == pytest.approx(1.0, abs=1e-12)
    assert np.all(hits > t0)  # never before the sound


def test_a_steady_input_comes_back_steady():
    d = fx.reverse_segment(0.05)
    y = _rev(np.ones(6 * d), time=0.05)
    assert np.allclose(y[2 * d :], 1.0, atol=1e-12)


def test_a_rising_input_comes_back_falling():
    d = fx.reverse_segment(0.05)
    ramp = np.arange(6 * d) / (6 * d)
    y = _rev(ramp, time=0.05)
    h = d // 2
    # head A alone sounds at the middle of its segment (head B's window is 0)
    mid = 3 * d + h
    assert y[mid + 1] < y[mid] < y[mid - 1]


def test_reverse_is_causal_and_silent_in_silence():
    rng = np.random.default_rng(3)
    x = rng.standard_normal((SR, 2)) * 0.3
    y = fx.chain(x, [fx.reverse(time=0.07, feedback=0.6, mix=0.7)])
    x2 = x.copy()
    x2[SR // 2 :] = 0.0
    y2 = fx.chain(x2, [fx.reverse(time=0.07, feedback=0.6, mix=0.7)])
    np.testing.assert_array_equal(y[: SR // 2], y2[: SR // 2])
    z = fx.chain(np.zeros((SR, 2)), [fx.reverse(time=0.07, feedback=0.6)])
    assert not z.any()


def test_feedback_brings_it_back_again_and_dies_away():
    d = fx.reverse_segment(0.05)
    x = np.zeros(40 * d)
    x[10] = 1.0
    dry = _rev(x, time=0.05)
    wet = _rev(x, time=0.05, feedback=0.5)
    assert not dry[2 * d :].any()
    assert np.abs(wet[2 * d : 4 * d]).max() > 0.1
    assert np.abs(wet[-d:]).max() < 1e-4
    assert np.isfinite(_rev(x, time=0.05, feedback=5.0)).all()  # held under 1


def test_reverse_mix_blends_and_keeps_the_shape():
    rng = np.random.default_rng(1)
    x = rng.standard_normal(SR // 2)
    assert np.array_equal(fx.chain(x, [fx.reverse(mix=0.0)]), x)
    st = np.column_stack([x, -x])
    y = fx.chain(st, [fx.reverse(time=0.03, mix=1.0, feedback=0.0)])
    assert y.shape == st.shape
    np.testing.assert_allclose(y[:, 0], -y[:, 1])  # each channel its own
    assert fx.chain(x, [fx.reverse()]).shape == x.shape
