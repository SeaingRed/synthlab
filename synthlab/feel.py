"""The keys' playing feel (docs/engine.md, "Playing feel").

Five per-note touches a keys sound may carry, every one a function of how
hard the key was struck, which strike of its key this is, and the key —
all known at note-on, so the causal contract holds and the live voice
(voice-worklet.js `feelAt` / `relNoise`) computes the same numbers:

- `vel_tone`: softer is darker — the cutoffs x 2^(-4 vel_tone (1 - v)),
  the FM brightness (`fm_index`, the modulators `fm4_level2..4`) x
  (1 - vel_tone (1 - v)).
- `vel_attack`: softer is slower — `attack` x (1 + 3 vel_attack (1 - v)).
- `vel_mute`: softer is more muted, a palm coming down on the strings —
  `muted` by vel_mute (1 - v): `pluck_damping` toward 1, `decay` toward
  90 ms, `sustain` toward 0, `release` toward 30 ms. A strummed
  stroke's own mute (`Synth.note(mute=)`, the guitar hand's "chk" and palm
  mutes: studio/guitar.py) adds to it.
- `strike_var`: a repeat is never quite the same — strike k > 0 of a key
  draws three `hash_u` values from crc32("strike:<key>"): up to 8 cents of
  pitch, 1.5 dB of level and a quarter octave of cutoff, x strike_var.
- `rel_noise` (+ `rel_noise_tone`): a key coming up — `hash_u` noise from
  crc32("release:<key>") through one band-pass at 200 x 2^(4 tone) Hz
  (Q 1.2) under a 15 ms exponential decay, 60 ms long, at rel_noise x 0.25
  x sqrt(v), from the gate on, cut where the note's buffer ends.

**Full velocity and the first strike are the sound as made** (v = 1,
strike 0: `at_note` hands the patch back), so typing (velocity 1), the
`/note` keys and a loop's full steps render exactly as before."""

from __future__ import annotations

import math
import zlib

import numpy as np

from .core import _lfilter
from .params import PARAMS

TONE_OCTAVES = 4.0  # how far velocity 0 darkens at vel_tone 1
ATTACK_SLOW = 3.0  # velocity 0 at vel_attack 1: the attack x (1 + 3)
MUTED_DECAY = 0.09  # s: how fast a fully muted note dies
MUTED_RELEASE = 0.03  # ... and how it ends
STRIKE_CENTS = 8.0
STRIKE_DB = 1.5
STRIKE_OCT = 0.25
NOISE_S = 0.06
NOISE_TAU = 0.015
NOISE_Q = 1.2
NOISE_LEVEL = 0.25

_M32 = 0xFFFFFFFF


def key_of(hz: float) -> int:
    """The MIDI key a pitch sits on (half up: sampler.key_step's rule)."""
    return math.floor(69 + 12 * math.log2(max(float(hz), 1e-3) / 440.0) + 0.5)


def seed(kind: str, key: int) -> int:
    return zlib.crc32(f"{kind}:{int(key)}".encode())


def hash_us(seed_: int, keys) -> np.ndarray:
    """`core.hash_u(seed, k)` for every k, at once (the same 32-bit bits)."""
    k = np.asarray(keys, dtype=np.uint64)
    m = np.uint64(_M32)
    x = (np.uint64(seed_ & _M32) ^ ((k * np.uint64(0x9E3779B9)) & m)) & m
    x ^= x >> np.uint64(16)
    x = (x * np.uint64(0x7FEB352D)) & m
    x ^= x >> np.uint64(15)
    x = (x * np.uint64(0x846CA68B)) & m
    x ^= x >> np.uint64(16)
    return x.astype(np.float64) / 4294967296.0


def shapes(p) -> bool:
    """Does any of the note-on touches play (tone, attack, variation)?"""
    return any(float(getattr(p, f, 0.0) or 0.0) > 0 for f in _SHAPING)


def noisy(p) -> bool:
    return float(getattr(p, "rel_noise", 0.0) or 0.0) > 0


_SHAPING = ("vel_tone", "vel_attack", "strike_var", "vel_mute")


def _held(name: str, x):
    lo, hi = PARAMS[name].cap
    if np.ndim(x):
        return np.clip(x, lo, hi)
    return float(min(hi, max(lo, x)))


def muted(p, m: float) -> dict:
    """What a hand resting on the strings by `m` (0..1) changes: the string
    dies sooner, the note decays to nothing, and so does what is left of it
    when it ends. Two hands add up: `muted` by a then by b is `muted` by
    1 - (1 - a)(1 - b), which is how the live voice adds them."""
    decay = max(float(p.decay), 1e-3)
    return {
        "decay": _held("decay", decay ** (1.0 - m) * MUTED_DECAY**m),
        "sustain": _held("sustain", p.sustain * (1.0 - m)),
        "pluck_damping": _held(
            "pluck_damping", p.pluck_damping + (1.0 - p.pluck_damping) * m
        ),
        "release": _held("release", p.release + (MUTED_RELEASE - p.release) * m),
    }


def at_note(p, velocity: float, strike: int, key: int, mute: float = 0.0):
    """(the patch this note plays, its pitch ratio, its gain): `p` itself,
    1, 1 at full velocity, the first strike and no `mute`."""
    soft = 1.0 - min(1.0, max(0.0, float(velocity)))
    cut = 1.0  # what the cutoffs are multiplied by
    bright = 1.0  # what the FM brightness is multiplied by
    attack = 1.0
    ratio = gain = 1.0
    vt, va, sv, vm = (float(getattr(p, f, 0.0) or 0.0) for f in _SHAPING)
    if vt > 0 and soft > 0:
        cut = 2.0 ** (-TONE_OCTAVES * vt * soft)
        bright = 1.0 - vt * soft
    if va > 0 and soft > 0:
        attack = 1.0 + ATTACK_SLOW * va * soft
    if sv > 0 and strike > 0:
        u = hash_us(seed("strike", key), [3 * strike, 3 * strike + 1, 3 * strike + 2])
        ratio = 2.0 ** (sv * STRIKE_CENTS * (2 * u[0] - 1) / 1200)
        gain = 10.0 ** (sv * STRIKE_DB * (2 * u[1] - 1) / 20)
        cut *= 2.0 ** (sv * STRIKE_OCT * (2 * u[2] - 1))
    changes: dict = {}
    if cut != 1.0:
        changes["cutoff"] = _held("cutoff", np.asarray(p.cutoff) * cut)
        changes["filter2_cutoff"] = _held(
            "filter2_cutoff", np.asarray(p.filter2_cutoff) * cut
        )
    if bright != 1.0:
        changes["fm_index"] = _held("fm_index", np.asarray(p.fm_index) * bright)
        for i in (2, 3, 4):
            f = f"fm4_level{i}"
            changes[f] = _held(f, np.asarray(getattr(p, f)) * bright)
    if attack != 1.0:
        changes["attack"] = _held("attack", p.attack * attack)
    if (m := 1.0 - (1.0 - float(mute)) * (1.0 - vm * soft)) > 0:
        changes |= muted(p, m)
    return (p.tweak(**changes) if changes else p), ratio, gain


def noise_coeffs(tone: float, sr: int) -> tuple[float, ...]:
    """The band-pass's (b0, b2, a1, a2), normalised (b1 is 0): RBJ's
    constant-0-dB-peak band-pass at 200 x 2^(4 tone) Hz, Q 1.2."""
    f = 200.0 * 2.0 ** (4.0 * min(1.0, max(0.0, float(tone))))
    w = 2.0 * math.pi * min(f, 0.45 * sr) / sr
    alpha = math.sin(w) / (2.0 * NOISE_Q)
    a0 = 1.0 + alpha
    return alpha / a0, -alpha / a0, -2.0 * math.cos(w) / a0, (1.0 - alpha) / a0


def release_noise(p, n: int, at: int, velocity: float, key: int, sr: int):
    """The key-up noise as an (n,) signal, zero before sample `at` and
    after the 60 ms it lasts; None when there is none to hear."""
    level = float(p.rel_noise) * NOISE_LEVEL * math.sqrt(max(0.0, float(velocity)))
    m = min(int(round(NOISE_S * sr)), n - at)
    if level <= 0 or m <= 0:
        return None
    x = 2.0 * hash_us(seed("release", key), np.arange(m)) - 1.0
    b0, b2, a1, a2 = noise_coeffs(p.rel_noise_tone, sr)
    # the native short filter (core._lfilter); the worklet's direct-form-I
    # loop is the same band-pass to float rounding
    y = _lfilter([b0, 0.0, b2], [1.0, a1, a2], x)
    env = np.exp(-np.arange(m) / (NOISE_TAU * sr))
    out = np.zeros(n)
    out[at : at + m] = y * env * level
    return out
