"""Tempo-synced effects under a section's tempo ramp (`fxrack.RampClock`;
studio docs/song-render-export.md, "Meter and tempo in the render"): the
gate, the pump, the synced LFOs, the beat repeat and the tape stop follow
the ramp beat for beat, an echo is as long as the tempo it was played at,
and a section without a ramp is what it was, sample and key."""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pytest

from synthlab.core import SR
from synthlab.studio import arrange, meter, render, schema
from synthlab.studio import song_model as sm
from synthlab.studio.arrange import build_song
from synthlab.studio.fxrack import LFO_SYNC, build_chain, clean_chain, unit_args
from synthlab.studio.state import Arrangement
from synthlab.synth import Patch, Synth, at_bpm

from .test_song_routes import song_dict

N = schema.nodes()
BEATS = 8.0
QUARTER = LFO_SYNC.index("1/4")
LFOS = ["chorus", "phaser", "flanger", "autofilter", "tremolo"]
ECHOES = ["delay", "tape_echo", "pingpong"]
REVERSE = ["reverse"]
CLOCKED = ["gate", "pump", "beat_repeat", "stop"]


# 125 bpm: a 16th is a whole number of samples
def _arr(bpm=125.0, to=None) -> Arrangement:
    ramp = [] if to is None else [to, BEATS, 0.0]
    return Arrangement(bpm=bpm, bars=2, drum_bars=2, ramp=ramp)


def _unit(kind, **params) -> list[dict]:
    if kind in LFOS:
        params = {"sync": QUARTER} | params
    if kind in ECHOES + REVERSE:
        params = {"sync": 1} | params
    extra = {"pattern": params.pop("pattern")} if "pattern" in params else {}
    return clean_chain([{"kind": kind, "params": params, **extra}])


def _run(units, arr, x) -> np.ndarray:
    for f in build_chain(units, arr, span=len(x) / SR):
        x = f(x)
    return np.asarray(x)


def _at(arr, beat: float) -> int:
    return int(round(meter.arr_clock(arr).at(beat) * SR))


def _ones(arr, passes=1) -> np.ndarray:
    return np.ones((passes * meter.arr_clock(arr).samples(2), 2))


@pytest.mark.parametrize("kind", LFOS + ECHOES + REVERSE + CLOCKED)
def test_a_ramp_that_goes_nowhere_is_the_steady_unit(kind):
    """The ramp's path and the steady one are one effect: at a ramp from
    125 to 125 bpm they give the same audio, into the ring past the cycle."""
    rng = np.random.default_rng(3)
    x = 1e-3 * rng.standard_normal((2 * meter.arr_clock(_arr()).samples(2), 2))
    units = _unit(kind, **({"pattern": "x..x.x.."} if kind == "gate" else {}))
    steady, ramped = _run(units, _arr(), x), _run(units, _arr(to=125.0), x)
    assert not np.allclose(steady, x, atol=1e-5)  # (the unit does something)
    # (a tape echo saturates: a beat's echoes on their own, a hair less)
    assert np.max(np.abs(steady - ramped)) < (2e-8 if kind == "tape_echo" else 1e-9)


@pytest.mark.parametrize("to", [70.0, 180.0])
def test_the_gate_opens_on_the_ramps_sixteenths(to):
    arr = _arr(to=to)
    y = _run(_unit("gate", pattern="x.......", depth=1.0), arr, _ones(arr, 2))[:, 0]
    for beat in (0.0, 2.0, 4.0, 6.0):
        assert y[_at(arr, beat + 0.125)] == pytest.approx(1.0)
        assert y[_at(arr, beat + 0.375)] == pytest.approx(0.0, abs=1e-9)
        assert y[_at(arr, beat + 1.875)] == pytest.approx(0.0, abs=1e-9)
    n = meter.arr_clock(arr).samples(2)  # the next pass: the ramp again
    assert y[n + _at(arr, 2.125)] == pytest.approx(1.0)
    assert y[n + _at(arr, 2.5)] == pytest.approx(0.0, abs=1e-9)


@pytest.mark.parametrize("to", [70.0, 180.0])
def test_the_pump_ducks_on_the_ramps_beats(to):
    arr = _arr(to=to)
    units = _unit("pump", beats=1.0, depth=0.8, release=0.15)
    y = _run(units, arr, _ones(arr))[:, 0]
    for beat in range(1, 8):
        i = _at(arr, beat)
        assert y[i - 2 : i + 3].min() == pytest.approx(0.2, abs=0.02)
        assert y[_at(arr, beat - 0.1)] > 0.95


@pytest.mark.parametrize("to", [70.0, 180.0])
def test_a_synced_tremolo_keeps_its_cycle_on_the_beat(to):
    arr = _arr(to=to)
    y = _run(_unit("tremolo", depth=1.0), arr, _ones(arr))[:, 0]
    for beat in range(8):
        assert y[_at(arr, beat)] == pytest.approx(1.0, abs=1e-6)
        assert y[_at(arr, beat + 0.5)] == pytest.approx(0.0, abs=1e-6)


@pytest.mark.parametrize("kind", ECHOES)
@pytest.mark.parametrize("to", [70.0, 180.0])
def test_an_echo_lands_on_the_next_beat_of_the_ramp(kind, to):
    """A click on each of three beats: its first echo is on the beat after,
    within the quarter of a beat's drift a beat holds, and is still one
    click (the delay's time never moves under a sound, so no pitch bends)."""
    arr = _arr(to=to)
    steady = {"ping_pong": 0.0} if kind == "delay" else {}
    steady |= {"wow": 0.0} if kind == "tape_echo" else {}
    for beat in (1.0, 4.0, 6.0):
        x = np.zeros((meter.arr_clock(arr).samples(2), 2))
        x[_at(arr, beat)] = 1.0
        y = np.abs(_run(_unit(kind, mix=1.0, **steady), arr, x)[:, 0])
        want = _at(arr, beat + 1.0)
        gap = want - _at(arr, beat)
        heard = y[want - gap // 2 : want + gap // 2]
        at = want - gap // 2 + int(np.argmax(heard))
        assert abs(at - want) < 0.05 * gap, (beat, (at - want) / SR)
        assert np.sum(heard > 0.5 * heard.max()) < 40  # one click


@pytest.mark.parametrize("to", [70.0, 180.0])
def test_the_tape_stop_ends_on_the_ramps_bar_line(to):
    arr = _arr(to=to)
    y = _run(_unit("stop", beats=1.0, fall=0.5, mix=1.0), arr, _ones(arr))[:, 0]
    assert y[_at(arr, 6.95)] == pytest.approx(1.0)
    assert np.max(np.abs(y[_at(arr, 7.55) : _at(arr, 7.95)])) < 1e-9


@pytest.mark.parametrize("to", [70.0, 180.0])
def test_the_beat_repeat_repeats_on_the_ramps_grid(to):
    """A click on beat 4 repeated every 1/8: each on its own eighth."""
    arr = _arr(to=to)
    x = np.zeros((meter.arr_clock(arr).samples(2), 2))
    x[_at(arr, 3.0) + 100] = 1.0
    units = _unit("beat_repeat", pattern="............x...", grid=1, repeats=1, mix=1.0)
    y = _run(units, arr, x)[:, 0]
    hits = np.flatnonzero(np.abs(y) > 0.5)
    assert list(hits) == [_at(arr, 3.0) + 100, _at(arr, 3.5) + 100]


@pytest.mark.parametrize("to", [70.0, 180.0])
@pytest.mark.parametrize("feedback", [0.0, 0.5])
def test_a_reverse_delay_turns_on_the_ramps_beats(to, feedback):
    """A click a little after a beat comes back as far before the beat after
    next as the turn is behind it: mirrored in the beat between."""
    arr = _arr(to=to)
    x = np.zeros((meter.arr_clock(arr).samples(2), 2))
    for beat in (1.0, 4.0):
        x[:] = 0.0
        turn = _at(arr, beat + 1.0)
        x[turn - 3000] = 1.0
        y = _run(_unit("reverse", mix=1.0, feedback=feedback), arr, x)[:, 0]
        first = y[: _at(arr, beat + 2.0)]
        assert abs(int(np.argmax(np.abs(first))) - (turn + 3000)) <= 1


def _notes(patch, arr, **own):
    """A lane's samples: a whole-cycle note at C4."""
    steps = [["C4", s] for s in range(32)]
    return build_song(patch, replace(arr, cells=steps, steps_per_bar=16, **own))


@pytest.mark.parametrize("mode", ["poly", "mono"])
def test_a_sounds_synced_lfo_keeps_the_ramps_time(mode, monkeypatch):
    """A note of eight beats has eight cycles of a 1/4 LFO, whatever the
    tempo does under it; its seconds were the opening tempo's."""
    heard = []
    real = Synth.note

    def note(self, pitch, duration, *a, **kw):
        heard.append((self.patch, kw["gate"]))
        return real(self, pitch, duration, *a, **kw)

    monkeypatch.setattr(Synth, "note", note)
    arr = _arr(to=62.5)
    synced = Patch(lfo_sync="1/4", filter_attack_sync="1/8", voice_mode=mode)
    _notes(synced, arr)
    (p, gate) = heard.pop()
    assert p.mod_lfo_rate * gate / 0.9 == pytest.approx(BEATS, rel=1e-6)
    assert p.filter_attack == pytest.approx(0.5 / p.mod_lfo_rate, rel=1e-6)
    # a sound with nothing synced is handed on as it is
    _notes(Patch(voice_mode=mode), arr)
    assert heard.pop()[0].mod_lfo_rate == Patch().mod_lfo_rate


def test_notes_as_long_at_two_tempos_are_two_renders():
    """Each note of a ramp plays its synced LFO at its own tempo."""
    arr = _arr(to=62.5)
    song = arrange._song(arr)
    p = at_bpm(Patch(lfo_sync="1/4"), arr.bpm)
    rates = [
        arrange._in_tempo(song, p, b, arrange._secs(song, b, 1.0)).mod_lfo_rate
        for b in range(8)
    ]
    assert rates == sorted(rates, reverse=True) and len(set(rates)) == 8
    assert arrange._in_tempo(arrange._song(_arr()), p, 1.0, 1.0) is p


def test_a_synced_sound_under_a_ramp_has_a_key_of_its_own():
    synced, plain = Patch(lfo_sync="1/4"), Patch()
    assert render._ramp_synced(synced, _arr(to=90.0)) == {"ramp_sync": 1}
    assert render._ramp_synced(synced, _arr()) == {}
    assert render._ramp_synced(plain, _arr(to=90.0)) == {}


def _section(fx, **own):
    d = song_dict()
    d["sections"][0] |= own
    d["tracks"][1]["fx"] = fx
    song = schema.conform(d, N.SONG)
    return sm.section_arrangement(song, song["sections"][0])


def test_only_a_ramp_moves_what_a_chain_is_built_from_and_its_key():
    fx = [{"kind": k, "params": {"sync": 3.0}} for k in LFOS + ECHOES + REVERSE]
    for u in clean_chain(fx + [{"kind": k} for k in CLOCKED]):
        _name, kw = unit_args(u, _arr())
        assert "clock" not in kw
        assert all(isinstance(kw.get(k, 0.0), float) for k in ("rate", "time"))
    units = clean_chain(fx[:2])
    assert render._chain_clock(units, _arr()) == {}
    assert render._chain_clock(units, _arr(to=90.0))["ramp_fx"] == 1
    # free-running units read no clock: their stems keep their key
    free = clean_chain([{"kind": "chorus"}, {"kind": "delay"}, {"kind": "reverb"}])
    assert render._chain_clock(free, _arr(to=90.0)) == {}


def test_a_ramped_sections_synced_effects_reach_its_render():
    parts = _section([{"kind": "gate", "pattern": "x.x.x.x."}], ramp=60.0, bars=2)
    clock = parts.clock
    audio = render.section_audio(parts)
    assert len(audio.base) == clock.samples(2) and np.isfinite(audio.base).all()
