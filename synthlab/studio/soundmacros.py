"""Sound macros: a sound's own knobs (studio docs/sounds-and-breeding.md,
"Sound macros and variants").

A sound macro's target maps the knob through three points — its value at
knob 0 (`lo`), at the centre (`at`: the sound's own value, so the knob at
rest IS the sound) and at 1 (`hi`) — straight lines between. A Patch field
is interpolated in `params.norm` space (the one log taper: a cutoff turns
in octaves), an FX parameter linearly in its own units, each held to its
range. Pure: the session's macros, the routes and the recipes call it."""

from __future__ import annotations

from ..params import PARAMS, denorm, norm
from ..synth import Patch
from .fxrack import FX_UNITS
from .paramui import MACRO_PARAMS


def three_point(lo: float, at: float, hi: float, v: float) -> float:
    """The knob `v` (0..1) through (0, lo), (0.5, at), (1, hi)."""
    v = min(1.0, max(0.0, v))
    if v <= 0.5:
        return lo + (at - lo) * 2.0 * v
    return at + (hi - at) * (2.0 * v - 1.0)


def patch_value(t: dict, v: float) -> float:
    """A Patch-field target's value at knob `v`, in the field's units,
    held to its cap."""
    name = t["param"]
    x = three_point(norm(name, t["lo"]), norm(name, t["at"]), norm(name, t["hi"]), v)
    lo, hi = PARAMS[name].cap
    return float(min(hi, max(lo, denorm(name, x))))


def fx_range(kind: str, name: str) -> tuple[float, float, float] | None:
    """(lo, hi, default) of a unit's parameter, or None if it has none."""
    spec = FX_UNITS.get(kind, {}).get("params", {}).get(name)
    return tuple(spec) if spec else None


def fx_value(t: dict, v: float) -> float:
    """An FX target's value at knob `v`, held to the unit's range."""
    lo, hi, _ = fx_range(t["kind"], t["name"])
    return float(min(hi, max(lo, three_point(t["lo"], t["at"], t["hi"], v))))


def _inside(at: float, lo: float, hi: float) -> bool:
    return min(lo, hi) - 1e-9 <= at <= max(lo, hi) + 1e-9


def author(patch: Patch, main_fx: list[dict], spec: list[dict]) -> list[dict]:
    """A sound's macros from plain values: each spec entry is {"name",
    "targets"}, a target `(param, lo, hi)` or `("fx", i, name, lo, hi)`.
    The centre is read off the sound itself — the patch's field, the
    unit's parameter (or that unit's default) — and must lie between lo
    and hi, so the knob at rest is the sound. ValueError otherwise."""
    out = []
    for m in spec:
        targets = []
        for t in m["targets"]:
            if t[0] == "fx":
                _, i, name, lo, hi = t
                if not 0 <= i < len(main_fx):
                    raise ValueError(f"{m['name']}: no FX unit {i}")
                kind = main_fx[i]["kind"]
                rng = fx_range(kind, name)
                if rng is None:
                    raise ValueError(f"{m['name']}: {kind} has no {name!r}")
                at = float(main_fx[i].get("params", {}).get(name, rng[2]))
                tgt = {"fx": i, "kind": kind, "name": name}
            else:
                name, lo, hi = t
                if name not in MACRO_PARAMS:
                    raise ValueError(f"{m['name']}: {name!r} is no macro target")
                at = float(getattr(patch, name))
                tgt = {"param": name}
            if not _inside(at, lo, hi):
                raise ValueError(f"{m['name']}: {at} is outside {lo}..{hi}")
            targets.append({**tgt, "lo": float(lo), "at": at, "hi": float(hi)})
        out.append({"name": m["name"], "targets": targets})
    return out


def variant_values(variants: list[dict], name: str) -> list[float] | None:
    """The knob positions of the variant called `name`, or None."""
    for v in variants:
        if name and v.get("name") == name:
            return list(v["values"])
    return None
