"""A note lane: what it holds, and how all of it moves.

A lane is a dict of the fields below, under the names `Arrangement`, a song
pattern and a slot's `seq` all use. Notes are cells on a step grid; what
each of them carries beside that (a velocity, a slide, a nudge, a chance,
locks, its own feel) is keyed by the step it starts on. So whatever moves
the cells must move all of it, and a field one transform forgets is a note
that lands in its new place without its timing.

Callers say what to do to a lane, never to which fields:

    tile      loop it out to a longer grid
    repeat    a grown grid: the same, unless hidden notes are there
    crop      steps [lo, hi), from 0
    regrid    onto a grid of other steps a bar, the same times
    refit     each step through a function (a meter change, a window)
    clean     drop what sits on no note

Each gives a lane with the fields it was given: one that was absent stays
absent, so no saved state, pattern hash or render key gains a field
(`schema.ARR_OPTIONAL`). A new field is one line in `FIELDS`
(`tests/studio/test_lane.py` fails until an `Arrangement` field has one).

What is *not* here, because it reads more than a lane: a chunk of a
section, where a held note keeps its steps past the window's end
(`song_model._window_notes`), and the guitar hand's own window.
"""

from __future__ import annotations

import copy
from collections.abc import Callable
from typing import NamedTuple

from . import meter as _meter
from . import notefeel


class Field(NamedTuple):
    name: str
    kind: str  # how it is keyed: below; "whole" for the lane's own settings
    empty: object  # what a lane without it plays as
    optional: bool = True  # absent where it is written down unset


# kinds: "cells" [row, step] a step long; "pairs" [row, step] on a start;
# "keys" {step: value}; "steps" [step]; "share" {step: a share of a step};
# "feel" {"row.step": ...} (notefeel.py)
FIELDS = (
    Field("cells", "cells", [], False),
    Field("cuts", "pairs", [], False),
    Field("velocities", "keys", {}, False),
    Field("slides", "steps", [], False),
    Field("note_nudge", "share", {}),
    Field("note_chance", "keys", {}),
    Field("note_feel", "feel", {}),
    Field("note_locks", "keys", {}),
    Field("arp_mode", "whole", "off", False),
    Field("arp_octaves", "whole", 1, False),
    Field("strum", "whole", 0.0),
    Field("guitar", "whole", {}),
    Field("arp_pattern", "whole", {}),
)
KIND = {f.name: f.kind for f in FIELDS}
PLACED = tuple(f.name for f in FIELDS if f.kind != "whole")
WHOLE = tuple(f.name for f in FIELDS if f.kind == "whole")
OPTIONAL = tuple(f.name for f in FIELDS if f.optional)
_EMPTY = {f.name: f.empty for f in FIELDS}


# --- what a lane holds --------------------------------------------------------------


def _get(src, name: str):
    return src.get(name) if isinstance(src, dict) else getattr(src, name, None)


def placed(src, names=PLACED) -> dict:
    """The placed fields of an `Arrangement` or a lane, every one there
    (empty when it has none). Copies."""
    return {k: copy.deepcopy(_get(src, k) or _EMPTY[k]) for k in names}


def optional(src, names=OPTIONAL) -> dict:
    """The optional fields `src` has set, and only those. Copies."""
    return {k: copy.deepcopy(v) for k in names if (v := _get(src, k))}


def settled(src) -> dict:
    """Every optional field of `src`, its empty value when unset: what
    `replace(arrangement, **...)` needs for none to be left from before."""
    return {k: copy.deepcopy(_get(src, k) or _EMPTY[k]) for k in OPTIONAL}


def merge(a: dict, b: dict) -> dict:
    """Two lanes' placed fields on one grid (`b` wins a shared step)."""
    return {
        k: {**a[k], **b[k]} if isinstance(a[k], dict) else [*a[k], *b[k]]
        for k in PLACED
        if k in a and k in b
    }


# --- the moves, field by field --------------------------------------------------------


def tile_pairs(cells, period: int, total: int, lo: int = 0, hi: int | None = None):
    """[x, step] pairs looping every `period` steps, out to `total` steps.
    A step past the pattern's own grid is never heard, so it is dropped.
    `lo` / `hi` (a trimmed block): the loop starts at step `lo` — the
    pattern's first step lands there — and nothing lands at or past `hi`."""
    hi = total if hi is None else min(hi, total)
    own = [c for c in cells if 0 <= int(c[1]) < period]
    return [
        [c[0], lo + r * period + int(c[1])]
        for r in range(-(-(hi - lo) // period))
        for c in own
        if lo + r * period + int(c[1]) < hi
    ]


def tile_keys(
    values: dict, period: int, total: int, lo: int = 0, hi: int | None = None
) -> dict:
    """A {str(step): v} lane looping every `period` steps (from `lo` up to
    `hi`, as `tile_pairs`)."""
    return {
        str(t): values[k]
        for k in values
        for _x, t in tile_pairs([[0, int(k)]], period, total, lo, hi)
    }


def crop_keys(values: dict, lo: int, hi: int) -> dict:
    return {str(int(k) - lo): v for k, v in values.items() if lo <= int(k) < hi}


def regrid_cells(cells, bars: int, spb: int, to: int) -> list[list]:
    """Cells on an `spb` grid, moved onto a `to`-step grid: a coarser step
    fills every finer step whose start lies in it (so its length is kept),
    a finer one lands on the step it starts in. A whole multiple is the
    rule it always was; a triplet grid onto a straight one (12 -> 16) or
    back takes the same rule step by step (`meter.regrid_start`)."""
    own = [c for c in cells if 0 <= int(c[1]) < max(1, bars) * spb]
    if spb == to:
        return [list(c) for c in own]
    if spb < to:
        if to % spb == 0:
            k = to // spb
            return [[c[0], int(c[1]) * k + i] for c in own for i in range(k)]
        return [
            [c[0], j]
            for c in own
            for j in range(
                _meter.regrid_start(int(c[1]), spb, to),
                _meter.regrid_start(int(c[1]) + 1, spb, to),
            )
        ]
    seen = dict.fromkeys((c[0], _meter.regrid_start(int(c[1]), spb, to)) for c in own)
    return [list(c) for c in seen]


def _held(share: float) -> float:
    """A nudge held inside its step, as the note grid stores one."""
    return max(-0.5, min(0.5, share))


def _share(step: int, v: float, spb: int, to: int, hold: bool) -> float:
    """A nudge of `v` steps on `step` of an `spb` grid as a share of the
    `to`-grid step its note lands on. Off a note that moved onto a coarser
    step's line, it says how far past that line the note was (`hold`, the
    note grid's: every note there is on its line, so its nudge alone)."""
    if spb == to:
        return float(v)
    if not hold and spb % to == 0:
        k = spb // to
        return ((step % k) + float(v)) / k
    return _held(float(v) * to / spb) if hold else float(v) * to / spb


# --- the moves ------------------------------------------------------------------------


def _each(lane: dict, moves: dict) -> dict:
    """`lane` with each placed field it has put through its kind's move."""
    return {
        k: moves[KIND[k]](v if v is not None else _EMPTY[k])
        if KIND.get(k, "whole") != "whole"
        else v
        for k, v in lane.items()
    }


def tile(
    lane: dict,
    period: int,
    total: int,
    lo: int = 0,
    hi: int | None = None,
    *,
    reroll: bool = False,
) -> dict:
    """`lane` looping every `period` steps out to `total` (from `lo` up to
    `hi`: `tile_pairs`). `reroll`: a step's chance is rolled afresh on
    every pass (`arrange.chance_tile`, a section's); else every pass holds
    the chance itself (a working loop's grid)."""

    def pairs(v):
        return tile_pairs(v, period, total, lo, hi)

    def keys(v):
        return tile_keys(v, period, total, lo, hi)

    out = _each(
        lane,
        {
            "cells": pairs,
            "pairs": pairs,
            "keys": keys,
            "share": keys,
            "steps": lambda v: [t for _x, t in pairs([[0, x] for x in v])],
            "feel": lambda v: notefeel.tile(v, period, total, lo, hi),
        },
    )
    if reroll and lane.get("note_chance"):
        from .arrange import chance_tile  # lazy: arrange imports state

        out["note_chance"] = chance_tile(lane["note_chance"], period, total, lo, hi)
    return out


def repeat(lane: dict, was: int, total: int, rows=None) -> dict:
    """A grid grown from `was` steps to `total`: what shows repeats into
    the new steps, unless they hold notes already (hidden by an earlier
    shrink), which come back as they were: then nothing repeats, or bar 1's
    timing would land on them. `rows`: the rows that show."""
    from . import patternops as po  # lazy: it imports schema, which imports this

    if any(
        was <= int(c[1]) < total and (rows is None or c[0] in rows)
        for c in lane.get("cells") or ()
    ):
        return copy.deepcopy(lane)

    def pairs(v):
        return po.repeat_into(v, was, total, rows)

    def keys(v):
        return po.repeat_lane(v, was, total)

    return _each(
        lane,
        {
            "cells": pairs,
            "pairs": pairs,
            "keys": keys,
            "share": keys,
            "steps": lambda v: po.repeat_steps(v, was, total),
            "feel": lambda v: notefeel.repeat(v, was, total),
        },
    )


def crop(lane: dict, lo: int, hi: int) -> dict:
    """Steps [lo, hi) of `lane`, moved to start at 0."""

    def pairs(v):
        return [[c[0], int(c[1]) - lo] for c in v if lo <= int(c[1]) < hi]

    def keys(v):
        return crop_keys(v, lo, hi)

    return _each(
        lane,
        {
            "cells": pairs,
            "pairs": pairs,
            "keys": keys,
            "share": keys,
            "steps": lambda v: [x - lo for x in v if lo <= x < hi],
            "feel": lambda v: notefeel.crop(v, lo, hi),
        },
    )


def regrid(
    lane: dict, bars: int, spb: int, to: int, cells=None, *, hold: bool = False
) -> dict:
    """`lane`, `bars` bars of `spb` steps, on a grid of `to` steps a bar:
    a note keeps its length on a finer grid and everything it carries stays
    on the step it starts on. Two steps that land on one
    (a coarser grid) leave the first one's. `hold`: a nudge is held inside
    its step, as the note grid stores it. `cells`: the notes' own, where
    `lane` is what they carry alone."""
    end = max(1, bars) * spb

    def start(step) -> int | None:
        s = int(step)
        return _meter.regrid_start(s, spb, to) if 0 <= s < end else None

    def keys(v):
        out: dict = {}
        for k, x in v.items():
            if (s := start(k)) is not None:
                out.setdefault(str(s), x)
        return out

    def share(v):
        out: dict = {}
        for k, x in v.items():
            if (s := start(k)) is not None:
                out.setdefault(str(s), _share(int(k), x, spb, to, hold))
        return {k: x for k, x in out.items() if x}

    def steps(v):
        return sorted({s for x in v if (s := start(x)) is not None})

    def pairs(v):
        on = ((c[0], s) for c in v if (s := start(c[1])) is not None)
        return [list(c) for c in dict.fromkeys(on)]

    cells, cuts = lane.get("cells") or cells or [], lane.get("cuts") or ()
    return _each(
        lane,
        {
            "cells": lambda v: regrid_cells(v, bars, spb, to),
            "pairs": pairs,
            "keys": keys,
            "share": share,
            "steps": steps,
            "feel": lambda v: notefeel.regrid(v, bars, spb, to, cells, cuts),
        },
    )


def refit(lane: dict, at: Callable[[int], int | None], wide: int = 1, cuts=()) -> dict:
    """`lane` with every step moved by `at` (None: it is gone, and what
    sat on it), each old step `wide` new ones long. `cuts`: cuts the move
    itself makes, as [row, new step]. A note that loses its last steps
    rings to the line it is cut at: its feel said how it ended at another."""

    def pairs(v):
        return [[c[0], s] for c in v if (s := at(int(c[1]))) is not None]

    def cells(v):
        long = ((p, s + i) for p, s in pairs(v) for i in range(wide))
        return [list(c) for c in dict.fromkeys(long)]

    def keys(v):
        # (a key that is no step is not one a grid plays)
        on = {k: at(int(k)) for k in v if str(k).isdigit()}
        return {str(s): v[k] for k, s in on.items() if s is not None}

    def share(v):
        return {k: _held(float(x) * wide) for k, x in keys(v).items()}

    def feel(v):
        was, was_cuts = lane.get("cells") or [], lane.get("cuts") or ()
        now, now_cuts = cells(was), [*pairs(was_cuts), *cuts]
        out: dict = {}
        for k, x in v.items():
            on = notefeel.split(k)
            s = at(on[1]) if on else None
            if s is None:
                continue
            last = at(notefeel.end_line(was, was_cuts, *on) - 1)
            whole = last is not None and last + wide == notefeel.end_line(
                now, now_cuts, on[0], s
            )
            moved = [float(x[0]) * wide, float(x[1]) * wide if whole else 0.0, x[2]]
            if (kept := notefeel.value(moved)) is not None:
                out[notefeel.key(on[0], s)] = kept
        return out

    return _each(
        lane,
        {
            "cells": cells,
            "pairs": lambda v: [
                list(c) for c in dict.fromkeys(map(tuple, [*pairs(v), *cuts]))
            ],
            "keys": keys,
            "share": share,
            "steps": lambda v: sorted({s for x in v if (s := at(int(x))) is not None}),
            "feel": feel,
        },
    )


# --- what belongs to a note ---------------------------------------------------------


def clean_nudge(nudge, cells) -> dict:
    """A note lane's timing inside a step (`Arrangement.note_nudge`) as it
    is kept: only on a step a note of `cells` sits on, never a 0 — so a
    note drawn off or moved leaves none behind (the cuts' rule)."""
    on = {str(int(c[1])) for c in cells or ()}
    return {str(k): float(v) for k, v in (nudge or {}).items() if str(k) in on and v}


def clean_locks(locks, cells) -> dict:
    """A note lane's parameter locks (`Arrangement.note_locks`) as they are
    kept: only on a step a note of `cells` starts on or sits on — the
    nudge's rule — and never an empty set."""
    on = {str(int(c[1])) for c in cells or ()}
    return {str(k): dict(v) for k, v in (locks or {}).items() if str(k) in on and v}


def clean_feel(feel, cells, cuts=()) -> dict:
    """A note lane's per-note feel (`Arrangement.note_feel`) as it is kept:
    only on a note's start, every value clamped (`notefeel.clean`)."""
    return notefeel.clean(feel, cells, cuts)


def clean(lane: dict) -> dict:
    """`lane` without what belongs to no note of its: a nudge, locks or a
    feel left where a note was erased, moved or merged into another. (A
    velocity and a chance are a step's, and wait there for a note.)"""
    cells, cuts = lane.get("cells") or [], lane.get("cuts") or ()
    out = dict(lane)
    if lane.get("note_nudge"):
        out["note_nudge"] = clean_nudge(lane["note_nudge"], cells)
    if lane.get("note_feel"):
        out["note_feel"] = clean_feel(lane["note_feel"], cells, cuts)
    if lane.get("note_locks"):
        out["note_locks"] = clean_locks(lane["note_locks"], cells)
    return out
