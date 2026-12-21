"""Combine two aligned recordings without writing to either source."""

import math

import numpy as np

from . import clips
from .song_model import SongError


def splice(base, donor, sr, start, end):
    if not (
        math.isfinite(start)
        and math.isfinite(end)
        and 0 <= start < end <= min(len(base), len(donor)) / sr
    ):
        raise SongError("Choose a time range covered by both recordings.")
    a, b = round(start * sr), round(end * sr)
    fade = min(round(sr * 0.01), (b - a) // 2)
    if fade < 2:
        raise SongError("Select a longer phrase.")
    if base.ndim != donor.ndim:
        if base.ndim == 1:
            base = np.repeat(base[:, None], 2, axis=1)
        else:
            donor = np.repeat(donor[:, None], 2, axis=1)
    result = base.astype(float, copy=True)
    region = result[a:b]
    ramp = np.linspace(0.0, 1.0, fade)
    if region.ndim == 2:
        ramp = ramp[:, None]
    region[:fade] += ramp * (donor[a : a + fade] - region[:fade])
    region[-fade:] += ramp[::-1] * (donor[b - fade : b] - region[-fade:])
    region[fade:-fade] = donor[a + fade : b - fade]
    return result


def combine(root, form):
    names = [form.get(k, "") for k in ("base", "donor")]
    if not all(names) or names[0] == names[1]:
        raise SongError("Choose two different recordings.")
    try:
        start, end = float(form.get("start", "")), float(form.get("end", ""))
    except ValueError:
        raise SongError("Enter the start and end in seconds.") from None
    parts = [clips.load_clip(root, n) for n in names]
    if not all(parts):
        raise SongError("A recording is no longer available.")
    (base, sr), (donor, other) = parts
    if sr != other or len(base) > sr * clips.MAX_CLIP_SECONDS:
        raise SongError(
            "Use matching sample rates and a base clip of 30 seconds or less."
        )
    audio = splice(base, donor, sr, start, end)
    name = clips.free_clip_name(root, "Comp")
    clips.save_clip(root, name, audio, sr, meta={"source": "take"})
    return name
