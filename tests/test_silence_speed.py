"""Silence costs no more than sound, and the faster paths are the old samples.

A filter fed silence decays into subnormal numbers, which x86 computes some
ten times slower: a take of 3 s in a 30 s section spent its time on nothing.
The kernels run with flush-to-zero (`crates/dsp/src/denormal.rs`), and the
hall's diffusers go a delay at a time (`effects._diffuse`)."""

from __future__ import annotations

import time

import numpy as np
import pytest
from scipy.signal import lfilter

from synthlab import effects as fx
from synthlab._native import kernel
from synthlab.core import SR


@pytest.mark.parametrize("d", [1, 7, 113, 900])
@pytest.mark.parametrize("n", [0, 1, 112, 5000])
def test_the_diffuser_is_the_all_pass_bit_for_bit(d, n):
    x = np.random.default_rng(3).standard_normal(n)
    b, a = np.zeros(d + 1), np.zeros(d + 1)
    b[0], b[d], a[0], a[d] = -0.6, 1.0, 1.0, -0.6
    want = lfilter(b, a, x) if n else x
    np.testing.assert_array_equal(fx._diffuse(x, d, 0.6), want)


@pytest.mark.skipif(kernel("lfilter") is None, reason="the native kernels are off")
def test_a_long_silence_after_a_sound_is_not_slower_than_the_sound():
    rng = np.random.default_rng(1)
    loud = rng.standard_normal((SR * 6, 2)) * 0.2
    quiet = loud.copy()
    quiet[SR // 2 :] = 0.0
    chain = [fx.eq(low=3.0, mid_gain=-2.0), fx.formant_shift(3.0)]

    def best(x):
        out = []
        for _ in range(3):
            t = time.perf_counter()
            fx.chain(x, chain)
            out.append(time.perf_counter() - t)
        return min(out)

    best(loud)
    assert best(quiet) < 3.0 * best(loud)  # (it was 8 to 10 times)
