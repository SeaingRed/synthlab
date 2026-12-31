"""A small picture of what an effect does to the sound, drawn on its unit in
every rack (`fxrack.rack_rows` -> `fragments/fx_units.html`): a filter's or
the EQ's response, a drive's or a compressor's curve (level in across, level
out up), a room's decay, an echo's repeats, a pump's dip. An SVG path in a
`0 0 60 32` box, made of the unit's own settings with the engine's own
coefficients where it has them — a drawing, never read back, in no key.
"""

from __future__ import annotations

import numpy as np

from .. import effects as fx
from ..core import SR, biquad_coeffs

W, H = 60.0, 32.0
_F = np.geomspace(30.0, 18000.0, 48)  # Hz, across the box
_DB = 18.0  # dB either side of the middle line
_ROOMS = {"reverb": "decay", "hall": "decay", "plate": "decay", "spring": "decay"}
# the movers, and their depth's range
_WAVES = {"chorus": (0.0, 8.0), "phaser": (0.0, 1.0), "tremolo": (0.0, 1.0)}
_ECHOES = frozenset({"delay", "pingpong", "tape_echo"})


def _line(x, y) -> str:
    y = np.clip(y, 1.0, H - 1.0)
    return "M" + "L".join(f"{a:.1f} {b:.1f}" for a, b in zip(x, y, strict=True))


def _response(bands) -> str:
    """Biquads in series, in dB over a log frequency axis."""
    z = np.exp(-2j * np.pi * _F / SR)
    h = np.ones_like(z)
    for b, a in bands:
        h = h * (b[0] + b[1] * z + b[2] * z**2) / (a[0] + a[1] * z + a[2] * z**2)
    db = 20 * np.log10(np.maximum(np.abs(h), 1e-6))
    return _line(np.linspace(0, W, len(_F)), H / 2 - db / _DB * (H / 2))


def _bend(out) -> str:
    """A shape's transfer: -1..1 in across, out up."""
    x = np.linspace(-1.0, 1.0, 41)
    return _line((x + 1) * W / 2, H / 2 - out(x) * (H / 2 - 2))


def _squash(threshold: float, ratio: float, makeup: float = 0.0) -> str:
    """A compressor's: -48..0 dB in across, out up."""
    x = np.linspace(-48.0, 0.0, 33)
    y = np.minimum(x, threshold) + np.maximum(x - threshold, 0) / ratio + makeup
    return _line((x + 48) / 48 * W, H - (y + 48) / 54 * H)


def _bars(at, high) -> str:
    return "".join(
        f"M{x:.1f} {H - 1:.1f}V{H - 1 - h * (H - 4):.1f}"
        for x, h in zip(at, high, strict=True)
    )


def picture(kind: str, p: dict) -> str:
    """The unit's picture as a path, "" for a kind with none. `p` is its
    parameters, every one filled in (`fxrack.unit_params`)."""
    if kind in ("lowpass", "highpass"):
        return _response([biquad_coeffs(kind, p["cutoff"], p["q"])])
    if kind == "telephone":
        band = biquad_coeffs("bandpass", p["centre"], fx.bandwidth_q(p["width"]))
        return _response([band, band])
    if kind == "eq":
        return _response(fx.eq_bands(**p))
    if kind == "drive":
        mode = fx.DRIVE_MODES[int(p["mode"])]
        return _bend(lambda x: fx.drive_shape(x, p["amount"], mode))
    if kind == "clip":
        clip = fx.clip(drive=p["drive"], ceiling=p["ceiling"], soft=p["soft"])
        return _bend(clip)
    if kind in ("compress", "vox_comp"):
        lift = p["makeup"] if kind == "vox_comp" else max(0.0, p["makeup"])
        return _squash(p["threshold"], p["ratio"], min(lift, 12.0))
    if kind == "limiter":
        return _squash(p["ceiling"] - p["gain"], 1e9, p["gain"])
    if kind in _ROOMS:  # its ring over 4 s; a ducked hall's dip under the word
        t = np.linspace(0.0, 1.0, 41)
        level = 10 ** (-3.0 * t * 4.0 / max(p[_ROOMS[kind]], 0.05) / 2)
        if p.get("duck"):
            level = level * (1 - p["duck"] * np.clip((0.35 - t) / 0.12, 0, 1))
        return _line(t * W, H - 1 - level * (H - 4))
    if kind in _ECHOES:  # a repeat a line, each as loud as the feedback leaves it
        n = np.arange(9)
        return _bars(3 + n * 6.75, np.maximum(p["feedback"], 0.0) ** n)
    if kind == "pump":
        t = np.linspace(0.0, 1.0, 41)
        up = np.clip((t % 0.5) * 2 / max(p["release"], 0.05) / 1.6, 0, 1)
        return _line(t * W, H - 1 - (1 - p["depth"] * (1 - up)) * (H - 4))
    if kind == "autotune":  # a glide in, notes out: how squarely it is snapped
        t = np.linspace(0.0, 5.0, 91)
        step, into = np.floor(t), t % 1.0
        eased = step + into ** (1.0 / max(p["speed"], 0.02)) * p["mix"]
        note = eased + (1 - p["mix"]) * into
        return _line(t / 5 * W, H - 3 - note / 5 * (H - 6))
    if kind == "vocoder_fx":  # its bands
        n = int(p["bands"])
        at = (np.arange(n) + 0.5) / n
        return _bars(at * W, 0.35 + 0.6 * np.abs(np.sin(at * 7.0)) * (1 - at * 0.6))
    if kind == "formant_shift":  # a vowel's two humps, moved
        x = np.linspace(0.0, 1.0, 61)
        move = p["shift"] / 60.0
        y = np.exp(-(((x - 0.3 - move) / 0.09) ** 2)) + 0.6 * np.exp(
            -(((x - 0.65 - move) / 0.1) ** 2)
        )
        return _line(x * W, H - 2 - y * (H - 8))
    if kind in _WAVES:  # two seconds of its slow wave
        t = np.linspace(0.0, 1.0, 91)
        lo, hi = _WAVES[kind]
        deep = 0.2 + 0.8 * min(1.0, max(0.0, (p["depth"] - lo) / (hi - lo)))
        return _line(
            t * W, H / 2 - np.sin(4 * np.pi * p["rate"] * t) * deep * (H / 2 - 3)
        )
    return ""
