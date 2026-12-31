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


# --- the freeze -----------------------------------------------------------------


def _tone(hz, seconds, amp=0.5, fall=0.05):
    """A steady sine, then a straight fall to silence over `fall` s."""
    n, m = int(seconds * SR), int(fall * SR)
    t = np.arange(n + m) / SR
    env = np.concatenate([np.ones(n), np.linspace(1.0, 0.0, m)])
    return amp * np.sin(2 * np.pi * hz * t) * env


def _peak_hz(y):
    spec = np.abs(np.fft.rfft(y * np.hanning(len(y)), 1 << 18))
    return float(np.argmax(spec)) * SR / (1 << 18)


def _frz(x, **kw):
    return fx.chain(x, [fx.freeze(**{"mix": 1.0, **kw})])


def test_a_released_note_hangs_on_at_its_own_pitch():
    x = np.concatenate([_tone(440, 0.5), np.zeros(2 * SR)])
    y = _frz(x, size=0.3, decay=20.0)
    held = y[int(0.8 * SR) : int(1.8 * SR)]
    assert np.sqrt(np.mean(held**2)) > 0.5 * 0.5 / np.sqrt(2) * 0.8
    assert _peak_hz(held) == pytest.approx(440, abs=2)
    # the seam: no window of the hold drops far under the rest
    rms = [
        np.sqrt(np.mean(held[i : i + 441] ** 2)) for i in range(0, len(held) - 441, 441)
    ]
    assert min(rms) > 0.5 * max(rms)


def test_a_held_note_never_freezes():
    x = _tone(330, 2.0, fall=0.0)
    np.testing.assert_allclose(_frz(x, mix=0.7), x, atol=1e-12)


def test_the_hold_dies_away_by_its_decay_then_stops():
    x = np.concatenate([_tone(440, 0.5), np.zeros(4 * SR)])
    y = _frz(x, size=0.2, decay=1.0)
    gone = np.flatnonzero(np.abs(y) > 0)[-1] / SR
    # the freeze lands in the fall (~0.5 s); then 100 dB at 60 dB a decay
    assert gone == pytest.approx(0.5 + 100 / 60, abs=0.08)
    early = np.abs(y[int(0.7 * SR) : int(0.8 * SR)]).max()
    late = np.abs(y[int(1.7 * SR) : int(1.8 * SR)]).max()
    assert 20 * np.log10(late / early) == pytest.approx(-60, abs=3)


def test_a_new_note_fades_the_hold_out_and_is_caught_in_turn():
    a = np.concatenate([_tone(440, 0.4), np.zeros(int(0.3 * SR))])
    b = np.concatenate([_tone(660, 0.4), np.zeros(SR)])
    x = np.concatenate([a, b])
    y = _frz(x, size=0.2, decay=20.0)
    on = len(a)
    fade = int(fx.FREEZE_FADE * SR)
    # B's steady part: the hold of A gone a fade after B starts
    np.testing.assert_allclose(
        y[on + fade + 64 : on + int(0.35 * SR)],
        x[on + fade + 64 : on + int(0.35 * SR)],
        atol=1e-12,
    )
    assert _peak_hz(y[on + int(0.6 * SR) :]) == pytest.approx(660, abs=2)


def test_freeze_is_causal_and_silent_in_silence():
    x = np.concatenate([_tone(440, 0.4), np.zeros(SR)])
    st = np.column_stack([x, 0.5 * x])
    y = fx.chain(st, [fx.freeze(size=0.25, decay=5.0, mix=0.8)])
    st2 = st.copy()
    st2[int(0.6 * SR) :] = 0.3  # a different future
    y2 = fx.chain(st2, [fx.freeze(size=0.25, decay=5.0, mix=0.8)])
    cut = int(0.6 * SR)
    np.testing.assert_array_equal(y[:cut], y2[:cut])
    assert not fx.chain(np.zeros((SR, 2)), [fx.freeze()]).any()
    assert fx.chain(x, [fx.freeze()]).shape == x.shape


# --- the shimmer hall -----------------------------------------------------------


def _hall(x, **kw):
    return fx.chain(x, [fx.hall(**{"mix": 1.0, **kw})])


def _band_db(y, f0):
    spec = np.abs(np.fft.rfft(y * np.hanning(len(y)))) ** 2
    f = np.fft.rfftfreq(len(y), 1 / SR)
    return 10 * np.log10(spec[(f > f0 * 0.97) & (f < f0 * 1.03)].sum() + 1e-30)


def test_the_hall_rings_down_at_its_decay():
    rng = np.random.default_rng(5)
    x = np.zeros((4 * SR, 2))
    x[: SR // 20] = rng.standard_normal((SR // 20, 2)) * 0.5
    y = _hall(x, decay=3.0, shimmer=0.0, damping=0.0)

    def db(a, b):
        seg = y[int(a * SR) : int(b * SR)]
        return 10 * np.log10(np.mean(seg**2))

    drop = db(1.5, 1.6) - db(0.5, 0.6)
    assert drop == pytest.approx(-20.0, abs=4.0)  # 60 dB a 3 s


def test_white_noise_comes_back_near_its_own_level():
    rng = np.random.default_rng(7)
    x = rng.standard_normal((4 * SR, 2)) * 0.2
    for decay in (1.5, 8.0):
        y = _hall(x, decay=decay, shimmer=0.0)
        ratio = np.sqrt(np.mean(y[2 * SR :] ** 2)) / np.sqrt(np.mean(x**2))
        assert 0.5 < ratio < 2.0, (decay, ratio)


def test_the_shimmer_climbs_an_octave():
    t = np.arange(int(0.3 * SR)) / SR
    tone = np.concatenate([0.5 * np.sin(2 * np.pi * 440 * t), np.zeros(3 * SR)])
    plain = _hall(tone, decay=4.0, shimmer=0.0)
    shim = _hall(tone, decay=4.0, shimmer=0.7, interval=12.0)
    tail = slice(int(1.0 * SR), int(2.5 * SR))
    assert _band_db(shim[tail], 880) - _band_db(plain[tail], 880) > 10
    fifth = _hall(tone, decay=4.0, shimmer=0.7, interval=7.0)
    assert _band_db(fifth[tail], 659.3) - _band_db(plain[tail], 659.3) > 10


def test_the_hall_is_stable_at_its_extremes():
    rng = np.random.default_rng(9)
    x = rng.standard_normal((8 * SR, 2)) * 0.3
    y = _hall(x, decay=20.0, shimmer=1.0, size=1.5, damping=0.0)
    assert np.isfinite(y).all() and np.abs(y).max() < 10


def test_a_ducked_hall_is_quiet_under_the_words_and_blooms_after_them():
    n = np.arange(SR)
    tone = np.concatenate([0.5 * np.sin(2 * np.pi * 330 * n / SR), np.zeros(SR)])
    x = np.column_stack([tone, tone])
    kw = {"shimmer": 0.0, "decay": 6.0}
    plain, ducked = _hall(x, **kw), _hall(x, **kw, duck=0.9, duck_release=0.1)
    under, after = slice(SR // 2, SR), slice(int(1.6 * SR), 2 * SR)

    def rms(y, s):
        return np.sqrt(np.mean(y[s] ** 2))

    assert rms(ducked, under) < 0.15 * rms(plain, under)
    assert rms(ducked, after) > 0.9 * rms(plain, after)
    # off, the unit is the one it always was; ducked, still causal and silent
    np.testing.assert_array_equal(plain, _hall(x, **kw, duck=0.0, duck_release=1.0))
    cut = x.copy()
    cut[SR // 2 :] = 0.0
    y = _hall(cut, **kw, duck=0.9)
    np.testing.assert_array_equal(y[: SR // 2], _hall(x, **kw, duck=0.9)[: SR // 2])
    assert not _hall(np.zeros((SR, 2)), duck=1.0).any()


def test_the_hall_is_causal_and_silent_in_silence():
    rng = np.random.default_rng(11)
    x = rng.standard_normal((SR, 2)) * 0.3
    x2 = x.copy()
    x2[SR // 2 :] = 0.0
    kw = {"decay": 2.0, "shimmer": 0.5, "mix": 0.5}
    y, y2 = _hall(x, **kw), _hall(x2, **kw)
    np.testing.assert_array_equal(y[: SR // 2], y2[: SR // 2])
    assert not _hall(np.zeros((SR, 2))).any()
    mono = rng.standard_normal(SR // 4)
    assert _hall(mono).shape == mono.shape
    assert np.array_equal(fx.chain(mono, [fx.hall(mix=0.0)]), mono)
