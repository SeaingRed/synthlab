"""The working loop holds its level while lanes come and go.

A loop's render is normalised (`render._normalize`), so a lane added turned
every other one down: measured over typical three-lane loops, 1.3 to 19.5 dB
in all. Nothing about the renders moves; two things round them do:

- **The player holds the level** (`hold`). A loop that shares a lane's sound
  with the one heard before it is that loop, edited: it is played at the gain
  that leaves the shared lanes where they were (the normalisation's own, taken
  back). A loop that shares none (another session, one sound alone changed)
  starts afresh, `ROOM` dB under full, which is where lanes still to come go.
  Past `OVER` dB more than full the whole loop gives way by the excess alone:
  the output's volume and limiter take the rest.
- **A layer lands no louder than the loudest lane there** (`landing`): sounds
  are some 40 dB apart as made, and no room is enough for that. Only ever
  turned down, by a Utility after its chain (`after`).
- **A sound swapped on a lane plays as loud as the one it replaces**, up or
  down, by the same Utility and the Song page's rule (`soundmatch.trim_for`).
  Every sound tried in a row is matched to the first (`Swap`).

An open saved loop keeps the keys' level instead (`keylevel.py`)."""

from __future__ import annotations

import hashlib
import json
import math
from typing import NamedTuple

from ..analysis.loudness import integrated_loudness
from ..core import scan
from ..synth import Patch
from .fxrack import MAX_UNITS, clean_chain
from .render import RenderInputs
from .soundmatch import Level

ROOM = 3.0  # dB under full a loop starts at
OVER = 2.0  # dB over full it may be played at
LEAST = -9.0  # dB: a loop whose loud lanes went is not left whispering
LEAST_CUT = 0.5  # dB: under it a landing is left alone
PEAK_OVER = 3.0  # dB its body may stand over the tallest lane's


class Held(NamedTuple):
    lanes: frozenset[str]  # the sounds heard
    net: float  # dB from a lane's raw stem to the player's output


class Voice(NamedTuple):
    """What a lane plays its notes with."""

    patch: Patch
    fx: list
    curves: dict

    def same(self, other: Voice) -> bool:
        return (_named(self.patch), self.fx) == (_named(other.patch), other.fx)


class Swap(NamedTuple):
    """A lane's last matched swap: the sound a browse began on, what the swap
    left there, and its chain before the cut."""

    ref: Voice
    left: Voice
    fx: list


def _named(patch: Patch) -> dict:
    """A patch as every lane's is named: whole, and without its label."""
    return {k: v for k, v in patch.to_json().items() if k != "name"}


def lanes_of(inp: RenderInputs) -> frozenset[str]:
    """What names each lane that sounds: its patch and chain, or the kit.
    Not its notes, its level or the tempo: a lane edited there is the same
    lane."""
    found = []
    if "synth" in inp.parts:
        if not inp.main_muted:
            found.append([_named(inp.patch), list(inp.main_fx)])
        for lay in inp.layers:
            if lay.get("patch") and not lay.get("muted"):
                found.append(
                    [_named(Patch.from_dict(lay["patch"])), lay.get("fx") or []]
                )
    a = inp.arr
    if "drums" in inp.parts and a.drums:
        found.append(["drums", a.drum_kit, a.drum_params, a.drum_samples])
    if "clips" in inp.parts and inp.arr.clips:
        found.append(["clips"])
    return frozenset(
        hashlib.sha1(json.dumps(x, sort_keys=True, default=str).encode()).hexdigest()
        for x in found
    )


def hold(
    was: Held | None, lanes: frozenset[str], norm: float
) -> tuple[float, Held | None]:
    """(the playback gain in dB, what to hold from now on) for a loop of
    `lanes` whose render was normalised by `norm` dB (0: it was silent)."""
    if not lanes or not norm:  # silence: nothing to hear, nothing forgotten
        return -ROOM, was
    net = was.net if was and was.lanes & lanes else norm - ROOM
    return round(max(LEAST, min(OVER, net - norm)), 2), Held(lanes, net)


def heard(stems: list) -> bool:
    """Whether any of `stems` is more than silence."""
    return any(x.size and float(abs(x).max()) > 1e-6 for x in stems)


def level(stems: list) -> Level | None:
    """A lane's loudness and peak; None when it is silent."""
    lufs = integrated_loudness(stems[0]) if heard(stems) else -math.inf
    if not math.isfinite(lufs):
        return None
    return Level(lufs, 20 * math.log10(float(abs(stems[0]).max())))


def landing(new, others: list) -> float:
    """The dB (0 or under) at which the stem `new` is no louder than the
    loudest of `others`, and pokes at most `PEAK_OVER` dB over the tallest
    (the body the normalisation measures: a pluck as loud as a pad is far
    taller, and it is the height that turns the loop down)."""
    mine = integrated_loudness(new)
    most = max((integrated_loudness(x) for x in others), default=-math.inf)
    if not (math.isfinite(mine) and math.isfinite(most)):
        return 0.0
    tall, body = max(_body(x) for x in others), _body(new)
    over = 20 * math.log10(body / tall) - PEAK_OVER if body and tall else 0.0
    return min(0.0, round(-max(mine - most, over), 1))


def after(fx: list, gain: float) -> list | None:
    """The chain `fx` with `gain` dB after it, as a Utility of its own. None:
    nothing to do, or a full rack."""
    if abs(gain) < LEAST_CUT or len(fx) >= MAX_UNITS:
        return None
    return clean_chain([*fx, {"kind": "utility", "params": {"gain": gain}}])


def _body(stem) -> float:
    s = scan(stem, 99.5)
    return s.body or s.peak
