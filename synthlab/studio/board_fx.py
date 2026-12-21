"""Offline loop edits. All transforms preserve frame count and channels."""

import numpy as np
from scipy import signal

MODES = ("reverse", "stutter", "flip", "tape", "double", "freeze", "drive", "blur")


def transform(x, sr, bars, mode):
    n = len(x)
    if mode not in MODES or n < 64 or not 1 <= bars <= 512:
        raise ValueError("Unsupported loop or effect")
    if mode == "reverse":
        return x[::-1].copy()
    if mode == "double":
        return np.tile(signal.resample_poly(x, 1, 2, axis=0, padtype="wrap"), (2, 1))[
            :n
        ]
    y = x.copy()
    if mode == "drive":
        # Complementary bands sum back to the dry signal at unity.
        low, body = [
            signal.sosfilt(signal.butter(2, hz, fs=sr, output="sos"), x, axis=0)
            for hz in (140, 2400)
        ]
        y = low + 0.38 * np.tanh(5 * (body - low)) + 0.24 * np.tanh(7 * (x - body))
    elif mode in ("freeze", "blur"):
        width = min(n, 8192)
        hop = width // 4
        window = np.hanning(width)[:, None]
        rng = np.random.default_rng(71)
        source = min(
            max(0, int(np.argmax(np.max(np.abs(x), axis=1))) - width // 2), n - width
        )
        y.fill(0)
        for start in range(-width + hop, n, hop):
            pos = source if mode == "freeze" else min(max(start, 0), n - width)
            bins = np.fft.rfft(x[pos : pos + width] * window, axis=0)
            # Share phase offsets between channels to retain stereo relationships.
            bins *= np.exp(1j * rng.uniform(-np.pi, np.pi, (len(bins), 1)))
            block = np.fft.irfft(bins, n=width, axis=0) * window
            a, b = max(0, start), min(n, start + width)
            y[a:b] += block[a - start : b - start]
        edge = min(n // 4, int(0.01 * sr))
        ramp = np.linspace(0, 1, edge)[:, None]
        y[:edge] *= ramp
        y[-edge:] *= ramp[::-1]
    else:
        for bar in np.array_split(y, bars):
            if len(bar) < 32:
                continue
            if mode == "tape":
                tail = bar[len(bar) // 2 :]
                t = np.arange(len(tail)) / len(tail)
                tail[:] = tail[((t - 0.5 * t**2) * len(tail)).astype(int)] * (
                    1 - t[:, None]
                )
            else:
                for i, chunk in enumerate(np.array_split(bar, 8)):
                    if mode == "flip":
                        if i % 2:
                            chunk[:] = chunk[::-1].copy()
                    elif i >= 6:
                        chunk[:] = chunk[
                            np.arange(len(chunk)) % max(1, len(chunk) // 4)
                        ]
                    fade = min(int(0.002 * sr), len(chunk) // 2)
                    ramp = np.linspace(0, 1, fade)[:, None]
                    chunk[:fade] *= ramp
                    chunk[-fade:] *= ramp[::-1]
    peak = np.max(np.abs(x))
    return y * min(1.0, peak / max(1e-9, np.max(np.abs(y))))
