"""A beat under its three names.

The same beat is written down three ways, all of them in saved files: the
working loop's (`Arrangement`), a song pattern's and a Drums bank slot's (a
saved beat loop's too). `NAMES` is the one place that says which field is
which; `convert` is the one way across.
"""

from __future__ import annotations

import copy

# what it is: (the loop's name, a song pattern's, a bank slot's). None: that
# shape has no place for it (groove is song-wide; a slot has no velocities)
NAMES = (
    ("drums", "drums", "steps"),
    ("drum_vel", "drum_vel", None),
    ("drum_bars", "bars", "bars"),
    ("drum_steps", "steps", "steps_per_bar"),
    ("drum_swing", None, "swing"),
    ("drum_hits", "hits", "hits"),
    ("drum_row_swing", "swing", "row_swing"),
    ("drum_kit", "kit", "kit"),
    ("drum_mics", "mics", "mics"),
)
LOOP, PATTERN, BANK = 0, 1, 2
# absent in a pattern or a slot while unset, so no content hash gains them;
# always there on a loop, so a beat put on one REPLACES what it had
_EMPTY = {"drum_hits": {}, "drum_row_swing": {}, "drum_kit": "", "drum_mics": {}}


def convert(src, frm: int, to: int) -> dict:
    """The beat of `src` (a dict, or an `Arrangement`) in shape `frm`, as
    the fields of shape `to`. What `frm` has no place for is left out; what
    is optional and unset is empty on a loop and absent elsewhere. Copies."""
    get = src.get if isinstance(src, dict) else lambda k: getattr(src, k, None)
    out = {}
    for names in NAMES:
        name, was = names[to], names[frm]
        if name is None or was is None:
            continue
        v = get(was)
        if names[LOOP] in _EMPTY:
            if not v and to != LOOP:
                continue
            v = v or _EMPTY[names[LOOP]]
        elif v is None:
            if was != "drum_vel":
                raise KeyError(was)
            v = {}
        out[name] = copy.deepcopy(v)
    return out
