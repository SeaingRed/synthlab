"""A sound put on a song's lane plays as loud as the one it replaces.

The sounds are far apart in level: on one bass lane, ten of them measured
from -55 to -12 dB RMS on the same notes. Swapped in as they are, a browse
is mostly a change of volume. So a swap measures both sounds on the lane's
own notes in one section — the stems the live mixer plays anyway, so what
is measured is what is fetched next — and keeps the difference in the
track's `trim` (dB, past its chain: `song_model._with_mix`), never in its
fader or its patch. Absent at 0, so a song that never swapped a sound
renders as it did.

- **Loudness** is BS.1770's (`analysis.loudness`): what an ear calls equal,
  with the gaps between notes left out.
- **The peak is held**: a short, plucked sound matched to a held one would
  need peaks far over it. A trim stops where the new sound's peak passes
  the old one's by `PEAK_OVER` dB, and at `LIMIT` dB either way.
- **One browse, one reference**: every sound tried under one token is
  matched to the sound the browse began on, so a swap that hit a limit does
  not hand its shortfall to the next.
"""

from __future__ import annotations

import math
from typing import NamedTuple

import numpy as np

from ..analysis.loudness import integrated_loudness
from . import songlive
from .render import live_render

LIMIT = 24.0  # dB a trim reaches, up or down (`schema`'s range)
PEAK_OVER = 3.0  # dB a matched sound's peak may pass the old one's


class Level(NamedTuple):
    lufs: float
    peak: float  # dB


def section_for(song: dict, track_id: str, asked: str = "") -> int | None:
    """The section a swap is measured in: the one that plays (`asked`) if
    the track has a cell there, else the first where it has one."""
    found = [i for i, sec in enumerate(song["sections"]) if sec["cells"].get(track_id)]
    for i in found:
        if song["sections"][i]["id"] == asked:
            return i
    return found[0] if found else None


def measure(song: dict, index: int, track_id: str, *, stems, root) -> Level | None:
    """How loud a track is in a section at its fader, before its trim. None
    when it is silent there."""
    bare, _ref = songlive.song_of(song)
    with live_render():
        x = songlive.track_audio(bare, index, 0, track_id, stems=stems, clip_root=root)
    peak = float(np.abs(x).max()) if x.size else 0.0
    lufs = integrated_loudness(x) if peak > 1e-6 else -math.inf
    return Level(lufs, 20 * math.log10(peak)) if math.isfinite(lufs) else None


def trim_for(target: Level | None, new: Level | None) -> float:
    """The dB that bring `new` to `target` (0: nothing to go by)."""
    if target is None or new is None:
        return 0.0
    most = min(LIMIT, max(0.0, target.peak + PEAK_OVER - new.peak))
    return round(max(-LIMIT, min(most, target.lufs - new.lufs)), 1)


def raised(level: Level | None, trim: float) -> Level | None:
    return level and Level(level.lufs + trim, level.peak + trim)
