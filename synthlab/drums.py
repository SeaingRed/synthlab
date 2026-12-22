"""
synthlab.drums — a synthesised drum machine.

No samples needed: every drum is generated from oscillators and noise, the
way a TR-808 or TR-909 does it. That means every parameter is tweakable —
pitch the kick, lengthen the snare tail, tune the hats.
"""

from __future__ import annotations

import numpy as np

from . import effects as fx
from .core import (
    SR,
    biquad,
    n_samples,
    noise,
    perc_env,
    sine,
    soft_clip,
    time_axis,
    triangle,
)

DRUM_MODES = ("analog", "fm", "modal")


def _norm(x: np.ndarray, target: float, sr: int = SR) -> np.ndarray:
    """`x` at `target` peak (the kit balanced out of the box), landed on
    silence: a hit still over -60 dB where
    its buffer ends (the modal and FM bodies, a short rim's room) stopped
    dead, a click after the drum. Its last 20 ms fall away instead; a hit
    that already lands is untouched."""
    peak = float(np.max(np.abs(x))) if len(x) else 0.0
    if peak > 0 and np.max(np.abs(x[-32:])) > 1e-3 * peak:
        k = min(len(x), n_samples(0.02, sr))
        ramp = 0.5 * (1 + np.cos(np.pi * np.linspace(0, 1, k)))
        x = np.concatenate([x[:-k], x[-k:] * ramp.reshape(-1, *[1] * (x.ndim - 1))])
    peak = float(np.max(np.abs(x))) or 1.0
    return x / peak * target


def _fm_drum(tune: float, decay: float, n: int, idx: float, sr: int = SR) -> np.ndarray:
    t = time_axis(n, sr)
    mod = idx * np.exp(-t * 32.0) * np.sin(2 * np.pi * tune * 1.414 * t)
    car = np.sin(2 * np.pi * tune * t + mod)
    return car * perc_env(n, decay, 3.5, sr)


def _modal_drum(tune: float, decay: float, n: int, sr: int = SR) -> np.ndarray:
    t = time_axis(n, sr)
    ratios = (1.0, 1.58, 2.24, 3.17)
    out = np.zeros(n)
    for j, r in enumerate(ratios):
        tau = max(0.015, decay * (0.65**j) * 0.5)
        out += np.sin(2 * np.pi * min(tune * r, 0.45 * sr) * t) * np.exp(-t / tau)
    return out * 0.4


def _layer2_transient(n: int, layer2: float, sr: int = SR) -> np.ndarray:
    if layer2 <= 0.0:
        return 0.0
    t = time_axis(n, sr)
    burst = biquad(noise(n, "white", seed=99), "highpass", 2400, 0.8, sr)
    return burst * np.exp(-t * 140.0) * float(layer2) * 0.85


def kick(
    tune=52.0,
    decay=0.42,
    punch=0.9,
    click=0.35,
    drive=2.2,
    mode="analog",
    layer2=0.0,
    sr=SR,
) -> np.ndarray:
    """Pitch-swept sine — the 808/909 recipe. `punch` sets the pitch drop depth."""
    n = n_samples(decay + 0.1, sr)
    t = time_axis(n, sr)
    if mode == "fm":
        body = _fm_drum(tune * (1.0 + 3.0 * np.exp(-t * 45) * punch), decay, n, 4.5, sr)
    elif mode == "modal":
        body = _modal_drum(tune * 1.5, decay, n, sr)
    else:
        pitch_env = np.exp(-t * 55) * punch
        freq = tune * (1 + 6.0 * pitch_env)
        body = sine(freq, n, sr) * perc_env(n, decay, 3.5, sr)
    tick = noise(n, "white", seed=1) * np.exp(-t * 900) * click
    tick = biquad(tick, "highpass", 1200, 0.7, sr)
    out = _norm(soft_clip(body + tick + _layer2_transient(n, layer2, sr), drive), 0.95)
    return fx.pan(out, 0.0)


def snare(
    tune=190.0,
    decay=0.22,
    tone=0.45,
    snap=0.75,
    mode="analog",
    layer2=0.0,
    sr=SR,
) -> np.ndarray:
    n = n_samples(decay + 0.15, sr)
    if mode == "fm":
        body = _fm_drum(tune, decay * 0.65, n, 6.0, sr) * tone
    elif mode == "modal":
        body = _modal_drum(tune, decay * 0.8, n, sr) * tone
    else:
        body = triangle(tune, n, sr) + triangle(tune * 1.47, n, sr) * 0.7
        body *= perc_env(n, decay * 0.55, 4.0, sr) * tone
    rattle = noise(n, "white", seed=2)
    rattle = biquad(rattle, "highpass", 380, 0.8, sr)
    rattle = biquad(rattle, "lowpass", 7800, 0.7, sr)
    rattle *= perc_env(n, decay, 3.0, sr) * snap
    out = _norm(soft_clip(body + rattle + _layer2_transient(n, layer2, sr), 1.6), 0.8)
    return fx.pan(out, 0.0)


def hat(
    decay=0.055,
    tone=9000.0,
    open_hat=False,
    mode="analog",
    layer2=0.0,
    sr=SR,
) -> np.ndarray:
    d = decay * (5.5 if open_hat else 1.0)
    n = n_samples(d + 0.05, sr)
    if mode == "fm":
        x = (
            _fm_drum(min(tone * 0.2, 3200.0), d, n, 9.0, sr)
            + noise(n, "white", seed=3) * 0.35
        )
    elif mode == "modal":
        x = _modal_drum(min(tone * 0.25, 3600.0), d, n, sr)
    else:
        x = noise(n, "white", seed=3)
        # metallic character: sum of inharmonic square-ish partials through a bandpass
        t = time_axis(n, sr)
        metal = np.zeros(n)
        for r in (1.0, 1.34, 1.79, 2.41, 3.11, 4.09):
            metal += np.sign(np.sin(2 * np.pi * tune_ratio(tone, r) * t))
        x = x * 0.6 + metal / 6 * 0.4
    x = biquad(x, "highpass", tone * 0.75, 0.9, sr)
    x = biquad(x, "bandpass", tone, 0.8, sr)
    x = x * perc_env(n, d, 5.0, sr) + _layer2_transient(n, layer2, sr)
    return fx.pan(_norm(x, 0.55), 0.15)


def tune_ratio(base, r):
    return base * 0.09 * r


def clap(decay=0.28, spread=0.012, mode="analog", layer2=0.0, sr=SR) -> np.ndarray:
    n = n_samples(decay + 0.1, sr)
    t = time_axis(n, sr)
    x = np.zeros(n)
    for k, g in enumerate([1.0, 0.85, 0.7, 0.6]):  # the classic 4-burst clap
        d = n_samples(spread * k, sr)
        burst = noise(n, "white", seed=10 + k) * np.exp(-t * 220) * g
        x[d:] += burst[: n - d]
    tail = noise(n, "white", seed=20) * perc_env(n, decay, 3.0, sr) * 0.45
    if mode == "fm":
        tail = tail + _fm_drum(820.0, decay * 0.7, n, 7.0, sr) * 0.35
    elif mode == "modal":
        tail = tail + _modal_drum(640.0, decay * 0.8, n, sr) * 0.4
    x = biquad(x + tail, "bandpass", 1400, 0.7, sr)
    x = biquad(x, "highpass", 600, 0.7, sr) + _layer2_transient(n, layer2, sr)
    return fx.pan(_norm(x, 0.8), -0.1)


def tom(tune=140.0, decay=0.4, mode="analog", layer2=0.0, sr=SR) -> np.ndarray:
    n = n_samples(decay + 0.1, sr)
    t = time_axis(n, sr)
    if mode == "fm":
        x = _fm_drum(tune, decay, n, 3.5, sr)
    elif mode == "modal":
        x = _modal_drum(tune, decay, n, sr)
    else:
        freq = tune * (1 + 0.9 * np.exp(-t * 28))
        x = sine(freq, n, sr) * perc_env(n, decay, 3.2, sr)
    x += noise(n, "white", seed=4) * np.exp(-t * 120) * 0.15
    x += _layer2_transient(n, layer2, sr)
    return fx.pan(_norm(soft_clip(x, 1.4), 0.8), 0.0)


def rim(tune=420.0, decay=0.05, mode="analog", layer2=0.0, sr=SR) -> np.ndarray:
    n = n_samples(decay + 0.03, sr)
    t = time_axis(n, sr)
    if mode == "fm":
        x = _fm_drum(tune, decay, n, 5.5, sr)
    elif mode == "modal":
        x = _modal_drum(tune, decay * 1.5, n, sr)
    else:
        x = (np.sin(2 * np.pi * tune * t) + np.sin(2 * np.pi * tune * 1.6 * t)) * 0.5
        x *= np.exp(-t * 90)
    x = biquad(x, "highpass", 300, 0.8, sr) + _layer2_transient(n, layer2, sr)
    return fx.pan(_norm(x, 0.5), 0.25)


def crash(decay=1.8, mode="analog", layer2=0.0, sr=SR) -> np.ndarray:
    n = n_samples(decay + 0.2, sr)
    if mode == "fm":
        x = _fm_drum(1600.0, decay, n, 11.0, sr) + noise(n, "white", seed=5) * 0.5
    elif mode == "modal":
        x = _modal_drum(1200.0, decay, n, sr) + noise(n, "white", seed=5) * 0.4
    else:
        x = noise(n, "white", seed=5)
    x = biquad(x, "highpass", 4500, 0.7, sr)
    x = x * perc_env(n, decay, 2.2, sr) + _layer2_transient(n, layer2, sr)
    return fx.pan(_norm(x, 0.6), 0.0)


KIT = {
    "kick": kick,
    "snare": snare,
    "hat": hat,
    "ohat": lambda **kw: hat(open_hat=True, **kw),
    "clap": clap,
    "tom": tom,
    "rim": rim,
    "crash": crash,
}


def hit(name: str, **kw) -> np.ndarray:
    """drums.hit('kick', tune=45, decay=0.6)"""
    return KIT[name](**kw)
