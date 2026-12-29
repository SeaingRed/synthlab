"""How a looper slot plays its loop, and the sound it is played through, for
the song (studio docs/synths.md, "Playing a loop live"; docs/song.md, "The
looper's set").

The page plays a loop live — a part of it, backwards or there and back, at
half or twice the speed (static/loopshape.js) — through a pan, a low pass, an
auto pan and a pulse (static/looper.js `applyFx`). Keeping the set renders
the same: `cycle` is the page's, line for line
(tests/studio/test_loop_shape.py holds the two together), and `dress` is the
page's Web Audio chain written out. Pure.
"""

from __future__ import annotations

import math

import numpy as np
from scipy.signal import lfilter

DIRS = ("fwd", "rev", "pong")
SPEEDS = (0.5, 1.0, 2.0)
PLAIN = {"a": 0.0, "b": 1.0, "dir": "fwd", "speed": 1.0}
MAX_CYCLE_SECONDS = 240.0  # loopshape.js MAX_SECONDS
MIN_AREA_S = 0.02
SEAM_S = 0.006  # an area's end leads into what comes before its start
SWAP_S = 0.012  # one way of playing fades into the next (looper.js SWAP)

FX_RANGE = {"pan": (-100, 100), "tone": (0, 100), "swing": (0, 100), "pulse": (0, 100)}
FX_PLAIN = {"pan": 0.0, "tone": 100.0, "swing": 0.0, "pulse": 0.0, "muted": False}
SMOOTH_S = 0.011  # the page's setTargetAtTime constants, 10 to 12 ms
PREROLL_S = 0.25  # the filter settled before a section's first sample
RAMP_BARS = 2 / 16  # moves this close together are one drag
BLOCK = 128


def _number(x, lo: float, hi: float) -> float:
    v = float(x)
    if not math.isfinite(v):
        raise ValueError(x)
    return min(max(v, lo), hi)


def clean_shape(x) -> dict:
    """A posted way of playing, checked; ValueError / TypeError if it is not one."""
    if not isinstance(x, dict):
        raise TypeError("shape")
    a = _number(x.get("a", 0.0), 0.0, 1.0)
    b = _number(x.get("b", 1.0), 0.0, 1.0)
    way, speed = x.get("dir", "fwd"), _number(x.get("speed", 1.0), 0.0, 8.0)
    if b <= a or way not in DIRS or speed not in SPEEDS:
        raise ValueError("shape")
    return {"a": a, "b": b, "dir": way, "speed": speed}


def clean_fx(x) -> dict:
    """A slot's posted sound, checked; ValueError / TypeError if it is not one."""
    if not isinstance(x, dict):
        raise TypeError("fx")
    out = {k: _number(x.get(k, FX_PLAIN[k]), *FX_RANGE[k]) for k in FX_RANGE}
    out["muted"] = x.get("muted") is True
    return out


# ---- the loop's cycle -----------------------------------------------------------


def _taps(pairs: int = 12) -> list[float]:
    """Half of a half-band filter's odd taps (Hann-windowed sinc, summing to
    a half): what sits between two samples, and what twice the speed must lose."""
    c = []
    for j in range(pairs):
        t = math.pi * (j + 0.5)
        c.append((-1) ** j / t * math.cos(t / (2 * pairs)) ** 2)
    total = 2 * sum(c)
    return [v / total for v in c]


TAPS = _taps()


def _read(x: np.ndarray, at: int, first: int, count: int, speed: float) -> np.ndarray:
    """Samples `first` .. + count of the loop read from `at` at `speed`, round
    and round."""
    n, i = len(x), np.arange(first, first + count)
    if speed == 1:
        return x[(at + i) % n]
    if speed == 2:
        p = at + 2 * i
        out = 0.5 * x[p % n]
        for j, c in enumerate(TAPS):
            out += c / 2 * (x[(p - 2 * j - 1) % n] + x[(p + 2 * j + 1) % n])
        return out
    p, between = at + i // 2, i % 2 == 1
    out = x[p % n].copy()
    q = p[between]
    mid = np.zeros((len(q), x.shape[1]))
    for j, c in enumerate(TAPS):
        mid += c * (x[(q - j) % n] + x[(q + 1 + j) % n])
    out[between] = mid
    return out


def cycle(loop: np.ndarray, sr: int, shape: dict) -> np.ndarray:
    """What goes round when `loop` (n, 2) is played as `shape` says: the loop
    itself when it says nothing."""
    n, speed = len(loop), shape["speed"]
    if not n or shape == PLAIN:
        return loop
    a = min(math.floor(shape["a"] * n + 0.5), n - 1)
    b = min(n, max(math.floor(shape["b"] * n + 0.5), a + max(1, int(MIN_AREA_S * sr))))
    size = max(1, math.floor((b - a) / speed + 0.5))
    if size * (2 if shape["dir"] == "pong" else 1) > MAX_CYCLE_SECONDS * sr:
        raise ValueError("cycle")
    out = _read(loop, a, 0, size, speed)
    if shape["dir"] == "pong":  # it turns round on its own ends: no seam
        return np.concatenate([out, out[::-1]])
    fade = min(int(SEAM_S * sr), size // 4)
    if fade and b - a < n:
        g = (np.arange(1, fade + 1) / (fade + 1))[:, None]
        lead = _read(loop, a, -fade, fade, speed)
        out[size - fade :] = out[size - fade :] * (1 - g) + lead * g
    return out[::-1] if shape["dir"] == "rev" else out


MAX_TAPE_BARS = 4.0


def clean_tape(x) -> float:
    """The bars a loop takes to come up to speed or run down; 0: it cuts."""
    return _number(x, 0.0, MAX_TAPE_BARS)


def tape(loop: np.ndarray, offset: int, k: np.ndarray, n: float, up: bool):
    """Samples `k` of a loop coming up to speed over `n` samples (`up`: it
    lands where a loop started at full speed would be), or running down from
    `offset` to a standstill; loopshape.js `tape`. Read by a cubic through
    four samples, and faint once the tape hardly moves."""
    size, k = len(loop), np.asarray(k, dtype=np.float64)
    bend = k * k / (2 * n)
    p = n / 2 + bend if up else k - bend
    i = np.floor(p)
    f, at = (p - i)[:, None], offset + i.astype(np.int64)
    a, b, c, d = (loop[(at + j) % size] for j in (-1, 0, 1, 2))
    y = b + f / 2 * (
        c - a + f * (2 * a - 5 * b + 4 * c - d + f * (3 * (b - c) + d - a))
    )
    return y * np.clip(4 * (k / n if up else 1 - k / n), 0, 1)[:, None]


# ---- the sound it is played through --------------------------------------------


def _lane(steps, field: str, bars: np.ndarray, sr: int) -> np.ndarray:
    """A setting over `bars` (a bar position a sample): `steps` [(bar, fx,
    dragged)], a step where it was set, a straight line where it was dragged,
    smoothed as the page smooths it."""
    xs, ys = [], []
    for bar, fx, dragged in steps:
        v = float(fx[field])
        if xs and not (dragged and field != "muted" and bar - xs[-1] <= RAMP_BARS):
            xs.append(bar)
            ys.append(ys[-1])
        xs.append(bar)
        ys.append(v)
    raw = np.interp(bars, xs, ys)
    if (raw == raw[0]).all():
        return raw
    k = math.exp(-1.0 / (SMOOTH_S * sr))
    return lfilter([1 - k], [1, -k], raw, zi=[k * raw[0]])[0]


def _lowpass(x: np.ndarray, tone: np.ndarray, sr: int) -> np.ndarray:
    """Web Audio's lowpass at Q -3 dB, its cutoff held a block."""
    held = np.round(tone[::BLOCK], 2)
    edges = [0, *(np.flatnonzero(np.diff(held)) + 1), len(held)]
    out, zi = np.empty_like(x), np.zeros((2, 2))
    q = 10 ** (-3 / 20)
    for i, j in zip(edges[:-1], edges[1:], strict=True):
        hz = min(45 * 500 ** (held[i] / 100), 0.49 * sr)
        w = 2 * math.pi * hz / sr
        al, cw = math.sin(w) / (2 * q), math.cos(w)
        b = np.array([(1 - cw) / 2, 1 - cw, (1 - cw) / 2]) / (1 + al)
        a = np.array([1, -2 * cw / (1 + al), (1 - al) / (1 + al)])
        lo, hi = i * BLOCK, min(j * BLOCK, len(x))
        out[lo:hi], zi = lfilter(b, a, x[lo:hi], axis=0, zi=zi)
    return out


def heard(steps, a: float, b: float) -> bool:
    """Whether the settings change anything over bars a..b."""
    before = [s for s in steps if s[0] <= a]
    inside = [s for s in steps if a < s[0] < b]
    return any(s[1] != FX_PLAIN for s in before[-1:] + inside)


def dress(x: np.ndarray, sr: int, steps, bar: int, lead: int, bar_s: float):
    """`x` (n, 2), `lead` samples of it before bar `bar` of the set, through
    the slot's low pass, pan (the auto pan's sine a bar on it), pulse and
    mute. Timed from the bar, so the same pass in two sections is the same
    samples."""
    rel = np.arange(-lead, len(x) - lead) / (sr * bar_s)
    rel_steps = [(b - bar, fx, drag) for b, fx, drag in steps]
    lane = {f: _lane(rel_steps, f, rel, sr) for f in FX_PLAIN}
    if (lane["tone"] < 100).any():
        x = _lowpass(x, lane["tone"], sr)
    wave = np.sin(2 * np.pi * (rel % 1.0))
    centre = lane["pan"] / 100
    pan = np.clip(centre + lane["swing"] / 100 * (1 - np.abs(centre)) * wave, -1, 1)
    if pan.any():
        # StereoPannerNode's law on a stereo input: the far side folds over
        left, right = x[:, 0], x[:, 1]
        gl = np.cos(np.where(pan <= 0, pan + 1, pan) * np.pi / 2)
        gr = np.sin(np.where(pan <= 0, pan + 1, pan) * np.pi / 2)
        x = np.stack(
            [
                np.where(pan <= 0, left + right * gl, left * gl),
                np.where(pan <= 0, right * gr, right + left * gr),
            ],
            axis=1,
        )
    depth = lane["pulse"] / 200
    gate = (1 - lane["muted"]) * (1 - depth + depth * wave)
    return x * gate[:, None]
