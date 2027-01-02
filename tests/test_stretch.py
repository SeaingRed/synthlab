"""`synthlab/stretch.py`: length made up between attacks, attacks where the map
puts them, and pieces that join without a seam."""

import numpy as np
import pytest

from synthlab.core import SR
from synthlab.stretch import attacks, stretch, warp

HITS = [0.25 * i for i in range(1, 16)]  # eighths at 120 bpm


def clicks(seconds: float = 4.0, hits=HITS) -> np.ndarray:
    """Decaying bursts at known samples, over nothing."""
    rng = np.random.default_rng(3)
    x = np.zeros(int(seconds * SR))
    n = int(0.08 * SR)
    for h in hits:
        a = int(h * SR)
        m = min(n, len(x) - a)
        x[a : a + m] += rng.normal(size=m) * np.exp(-np.arange(m) / (0.015 * SR))
    return np.column_stack([x, x]) * 0.3


def tone(hz: float, seconds: float = 3.0) -> np.ndarray:
    x = 0.5 * np.sin(2 * np.pi * hz * np.arange(int(seconds * SR)) / SR)
    return np.column_stack([x, x])


def test_attacks_are_found_to_the_millisecond():
    got = attacks(clicks()) / SR
    assert len(got) == len(HITS)
    assert np.abs(got - HITS).max() < 0.001


@pytest.mark.parametrize("factor", [0.8, 0.93, 1.07, 1.25])
def test_a_hit_lands_where_the_tempo_puts_it(factor):
    y = stretch(clicks(), factor)
    assert len(y) == round(4.0 * SR * factor)
    got = attacks(y) / SR
    assert len(got) == len(HITS)
    assert np.abs(got - np.array(HITS) * factor).max() < 0.001


@pytest.mark.parametrize("hz", [55.0, 220.0, 880.0])
@pytest.mark.parametrize("factor", [0.9, 1.1])
def test_the_pitch_and_the_level_stay(hz, factor):
    y = stretch(tone(hz), factor)[SR // 2 : -SR // 2, 0]
    spec = np.abs(np.fft.rfft(y * np.hanning(len(y))))
    peak = np.fft.rfftfreq(len(y), 1 / SR)[spec.argmax()]
    assert abs(peak - hz) < 1.0
    level = np.sqrt(np.convolve(y * y, np.ones(2205) / 2205, "valid"))
    assert level.min() > 0.9 * np.median(level)


def test_at_one_it_is_the_recording():
    x = clicks()
    assert np.array_equal(stretch(x, 1.0), x.astype(np.float32))


def test_a_map_moves_each_hit_by_its_own_stretch_of_it():
    """A tempo that moves: the first half longer, the second shorter."""
    x = clicks()
    half = len(x) // 2
    src, dst = [0, half, len(x)], [0, int(half * 1.2), int(half * 1.2 + half * 0.9)]
    got = attacks(warp(x, src, dst))
    want = np.interp(np.array(HITS) * SR, src, dst)
    assert len(got) == len(want)
    assert np.abs(got - want).max() < 0.001 * SR


def test_two_pieces_join_as_one_recording():
    """A tone warped in two pieces steps no further at the join than a tone
    steps from sample to sample."""
    x = tone(220.0)
    cut = len(x) // 2 + 77
    a = warp(x[:cut], [0, cut], [0, int(cut * 1.1)])
    rest = len(x) - cut
    b = warp(x[cut:], [0, rest], [0, int(rest * 1.1)])
    y = np.concatenate([a, b])[:, 0]
    assert np.abs(np.diff(y)).max() < 1.1 * np.abs(np.diff(x[:, 0])).max()


def test_silence_and_scraps_are_no_error():
    assert not stretch(np.zeros((SR, 2)), 1.3).any()
    assert len(stretch(np.zeros((3, 2)), 2.0)) <= 6
    assert len(stretch(np.zeros((0, 2)), 1.1)) == 0
