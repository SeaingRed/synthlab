"""Delay feedback insert tests (engine + fxrack added rule)."""

import numpy as np

from synthlab import effects as fx
from synthlab.core import SR
from synthlab.studio import fxrack


def _impulse_stereo(seconds: float = 0.6) -> np.ndarray:
    n = int(seconds * SR)
    x = np.zeros((n, 2))
    x[100:220] = 0.4 * np.sin(2 * np.pi * 440.0 * np.arange(120) / SR)[:, None]
    return x


def test_delay_insert_none_matches_legacy_bit_for_bit():
    x = _impulse_stereo()
    for fn in (
        fx.delay(time=0.1, feedback=0.5, mix=0.5, ping_pong=False),
        fx.delay(time=0.1, feedback=0.5, mix=0.5, ping_pong=True),
        fx.tape_echo(time=0.1, feedback=0.5, wow=0.2, mix=0.5),
        fx.pingpong(time=0.1, feedback=0.5, mix=0.5),
    ):
        a = fn(x)
        b = fx.chain(x, [fn])
        np.testing.assert_array_equal(a, b)


def test_delay_inserts_shape_echoes_and_stay_silent_in_silence():
    x = _impulse_stereo()
    silence = np.zeros_like(x)
    base_delay = fx.delay(
        time=0.1, feedback=0.55, mix=0.8, ping_pong=False, insert="none"
    )(x)
    base_pp = fx.pingpong(time=0.1, feedback=0.55, mix=0.8, insert="none")(x)
    base_tape = fx.tape_echo(time=0.1, feedback=0.55, wow=0.0, mix=0.8, insert="none")(
        x
    )

    for ins in fx.DELAY_INSERTS[1:]:
        d_out = fx.delay(
            time=0.1,
            feedback=0.55,
            mix=0.8,
            ping_pong=False,
            insert=ins,
            insert_amt=0.7,
        )(x)
        p_out = fx.pingpong(
            time=0.1, feedback=0.55, mix=0.8, insert=ins, insert_amt=0.7
        )(x)
        t_out = fx.tape_echo(
            time=0.1, feedback=0.55, wow=0.0, mix=0.8, insert=ins, insert_amt=0.7
        )(x)
        assert not np.allclose(d_out, base_delay, atol=1e-4), ins
        assert not np.allclose(p_out, base_pp, atol=1e-4), ins
        assert not np.allclose(t_out, base_tape, atol=1e-4), ins

        for fn in (
            fx.delay(time=0.1, feedback=0.55, mix=0.8, insert=ins, insert_amt=0.7),
            fx.pingpong(time=0.1, feedback=0.55, mix=0.8, insert=ins, insert_amt=0.7),
            fx.tape_echo(time=0.1, feedback=0.55, mix=0.8, insert=ins, insert_amt=0.7),
        ):
            assert np.max(np.abs(fn(silence))) == 0.0


def test_clean_chain_omits_default_added_insert_params():
    for kind in ("delay", "tape_echo", "pingpong"):
        cleaned = fxrack.clean_chain(
            [{"kind": kind, "params": {"insert": 0.0, "insert_amt": 0.5}}]
        )
        assert "insert" not in cleaned[0]["params"]
        assert "insert_amt" not in cleaned[0]["params"]
        full = fxrack.unit_params(cleaned[0])
        assert full["insert"] == 0.0
        assert full["insert_amt"] == 0.5

        moved = fxrack.clean_chain(
            [{"kind": kind, "params": {"insert": 2.0, "insert_amt": 0.8}}]
        )
        assert moved[0]["params"]["insert"] == 2.0
        assert moved[0]["params"]["insert_amt"] == 0.8
