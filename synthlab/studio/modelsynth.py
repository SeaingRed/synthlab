"""Seeded C4 instruments rendered once for the sampler and spectral engines."""

import numpy as np
from scipy.signal import lfilter

from ..core import SR

MODELS = ("additive", "modal", "waveguide", "feedback", "vowels", "swarm")


def render(model, seed, colour, motion):
    if model not in MODELS or not 0 <= colour <= 1 or not 0 <= motion <= 1:
        raise ValueError("Invalid model settings")
    rng = np.random.default_rng(seed)
    t = np.arange(SR * 4) / SR
    f = 440 * 2 ** (-9 / 12)
    phase = 2 * np.pi * f * t
    x = np.zeros_like(t)
    if model in ("waveguide", "feedback"):
        # A bidirectional string's round-trip delay and frequency-dependent loss.
        for ratio in [1, 2] if model == "waveguide" else [1, 1.414, 2.71, 3.14]:
            delay = round(SR / (f * ratio) - 0.5)
            impulse = np.zeros_like(t)
            impulse[:delay] = rng.uniform(-1, 1, delay)
            loss = (0.978 + 0.021 * motion) / 2
            denom = np.r_[1.0, np.zeros(delay - 1), -loss, -loss]
            y = lfilter([1], denom, impulse)
            x += (y - np.mean(y)) / ratio ** (1 - colour)
        x = np.diff(np.r_[0, x])
        if model == "feedback":
            x = np.tanh(x * (2 + 9 * colour))
    elif model == "swarm":
        for _ in range(16):
            drift = np.sin(t * rng.uniform(1, 8) + rng.uniform(0, 6))
            x += np.sin(
                phase * (1 + rng.normal(0, 0.001 + 0.014 * colour)) + drift * motion * 9
            )
        x *= 1 - np.exp(-6 * t)
    else:
        for k in range(1, 33):
            amp = k ** (-1.8 + 1.4 * colour)
            angle = rng.uniform(-np.pi, np.pi)
            if model == "modal":
                ratio = k * (1 + 0.003 * colour * (k - 1) ** 2) ** 0.5
                amp *= np.exp(-t * (0.9 + 0.05 * k) / (0.25 + motion))
            elif model == "vowels":
                ratio = k
                centres = np.array(
                    [
                        [730, 1090, 2440],
                        [270, 2290, 3010],
                        [300, 870, 2240],
                        [530, 1840, 2480],
                    ]
                )
                pos = np.mod(t * (1 + motion * 7), 4)
                weight = np.exp(-0.5 * ((k * f - centres) / [120, 170, 220]) ** 2).sum(
                    axis=1
                )
                amp *= 0.06 + np.interp(pos, np.arange(5), np.r_[weight, weight[0]])
            else:
                ratio = k
                amp *= 0.6 + 0.4 * np.sin(angle + t * motion * k)
            x += amp * np.sin(phase * ratio + angle)
    x -= x.mean()
    x *= np.minimum(1, t * 500) * np.minimum(1, (4 - t) * 10)
    return 0.78 * x / max(1e-9, np.max(np.abs(x)))
