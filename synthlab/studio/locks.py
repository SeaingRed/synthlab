"""Parameter locks (studio docs/loop-and-perform.md, "The lock lane"): a
note lane's `Arrangement.note_locks`, step -> {Patch field: value}. A note
starting on a locked step plays its lane's patch with those fields set,
for its whole length and release (`arrange._lane_timeline` puts the step's
locks on the note, `_timeline_notes` renders it so) — the lock rides the
note, as an Elektron trig's does, never the time.

What may be locked: every field a curve may draw (`curves.CURVABLE`) and
the two envelopes' times and levels — a lock is one value a note, so a
field the engine reads once a note (a release) is as good as one it reads
per sample. Each held to its range: a curve's, else its Param's bounds.
"""

from __future__ import annotations

import math

from ..params import PARAMS
from . import limits
from .curves import CURVABLE
from .paramui import UI

# the envelope fields a lock may set beside the curvable ones (scalars: one
# value a note is all a lock is)
ENV_FIELDS = (
    "attack",
    "decay",
    "sustain",
    "release",
    "filter_attack",
    "filter_decay",
    "filter_sustain",
    "filter_release",
    "glide",
)
# the menu's first: what a lock is mostly for
FIRST = ("cutoff", "resonance", "filter_env", "decay", "release", "drive")

RANGES: dict[str, tuple[float, float]] = {
    **CURVABLE,
    **{k: tuple(PARAMS[k].bounds) for k in ENV_FIELDS},
}
FIELDS: tuple[str, ...] = (*FIRST, *(k for k in RANGES if k not in FIRST))


def label(field: str) -> str:
    return UI[field].label if field in UI else field


def _log(field: str) -> bool:
    lo, _hi = RANGES[field]
    return PARAMS[field].kind == "log" and lo > 0


def share(field: str, value: float) -> float:
    """`value` as a 0..1 place in the field's range (log-tapered for a log
    field: a cutoff's bar halfway is its middle octave)."""
    lo, hi = RANGES[field]
    if hi == lo:
        return 0.0
    if _log(field):
        x = math.log(max(value, lo) / lo) / math.log(hi / lo)
    else:
        x = (value - lo) / (hi - lo)
    return min(1.0, max(0.0, x))


def value(field: str, x: float) -> float:
    """The inverse of `share` (x clamped to 0..1)."""
    lo, hi = RANGES[field]
    x = min(1.0, max(0.0, float(x)))
    return lo * (hi / lo) ** x if _log(field) else lo + x * (hi - lo)


def said(field: str, v: float) -> str:
    unit = UI[field].unit if field in UI else ""
    text = f"{v:.0f}" if abs(v) >= 100 else f"{v:.2f}".rstrip("0").rstrip(".")
    return f"{text} {unit}".strip()


def set_lock(locks: dict, step: int, field: str, v: float | None) -> dict:
    """`locks` with `field` on `step` set to `v` (None: that lock gone; a
    step left with none is dropped)."""
    out = {k: dict(s) for k, s in (locks or {}).items()}
    at = dict(out.get(str(step)) or {})
    if v is None:
        at.pop(field, None)
    else:
        lo, hi = RANGES[field]
        at[field] = min(hi, max(lo, float(v)))
    if at:
        out[str(step)] = at
    else:
        out.pop(str(step), None)
    return out


def edit(locks: dict, cells, form: dict) -> dict:
    """The lock lane's post (`/fragment/locks`, `/song/pattern/{id}/locks`)
    on `locks`: `step` (one, or several comma-separated: a drag across the
    lane is one post), `field` and `x` (a share of the field's range a
    step, `value`), or `clear=1` (those locks gone; with no `field`, every
    lock on the steps). ValueError for a malformed post, `NoNote` where no
    note starts to hold the lock."""
    raw = str(form.get("step", "")).split(",")[: limits.MAX_GRID_STEPS]
    field = form.get("field", "")
    if not all(r.isdigit() and len(r) <= 6 for r in raw):
        raise ValueError("step")
    if field and field not in RANGES:
        raise ValueError("field")
    steps, new = [int(r) for r in raw], locks or {}
    if field and "clear" not in form:
        xs = [float(x) for x in str(form.get("x", "")).split(",")]
        if len(xs) != len(steps) or not all(0.0 <= x <= 1.0 for x in xs):
            raise ValueError("x")
        if not set(steps) <= {int(c[1]) for c in cells}:
            raise NoNote("A lock sits on a note: draw one on that step first.")
        for st, x in zip(steps, xs, strict=True):
            new = set_lock(new, st, field, value(field, x))
        return new
    for st in steps:
        if field:
            new = set_lock(new, st, field, None)
        else:
            new = {k: v for k, v in new.items() if k != str(st)}
    return new


class NoNote(Exception):
    """A lock asked for on a step no note sits on (the message says so)."""


def view(arr) -> dict:
    """The lock lane as the roll draws it: the fields (the locked ones
    first, then `FIELDS`) and, per locked field, its steps' shares and
    read-outs. An unlocked step plays the patch's value, which the lane
    does not draw (the patch's panel shows it)."""
    return view_of(getattr(arr, "note_locks", None) or {})


def view_of(locks: dict) -> dict:
    """`view` of a lane's locks alone (a song pattern's, in the drawer)."""
    used: dict[str, dict] = {}
    for step, fields in sorted(locks.items(), key=lambda kv: int(kv[0])):
        for f, v in fields.items():
            if f in RANGES:
                used.setdefault(f, {})[step] = {
                    "x": round(share(f, v), 4),
                    "t": said(f, v),
                }
    order = [*used, *(f for f in FIELDS if f not in used)]
    return {"fields": [(f, label(f)) for f in order], "used": used}
