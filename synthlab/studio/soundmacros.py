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
    if v == 0.5:
        return at  # exactly: the knob at rest IS the sound
    if v < 0.5:
        return lo + (at - lo) * 2.0 * v
    return at + (hi - at) * (2.0 * v - 1.0)


def patch_value(t: dict, v: float) -> float:
    """A Patch-field target's value at knob `v`, in the field's units,
    held to its cap."""
    name = t["param"]
    lo, hi = PARAMS[name].cap
    if v == 0.5:  # the sound's own value, never through the taper and back
        return float(min(hi, max(lo, t["at"])))
    x = three_point(norm(name, t["lo"]), norm(name, t["at"]), norm(name, t["hi"]), v)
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


def turned(
    patch: Patch, main_fx: list[dict], macros: list[dict], values: list[float]
) -> tuple[Patch, list[dict]]:
    """A sound with its knobs at `values` (macro i at values[i]), as copies:
    a knob at the centre leaves its targets as they are, bit for bit. What a
    variant loads and auditions."""
    from dataclasses import replace

    from .fxrack import clean_chain

    fx = [{**u, "params": dict(u.get("params") or {})} for u in main_fx]
    changes: dict = {}
    for m, v in zip(macros, values, strict=False):
        if v == 0.5:
            continue
        for t in m.get("targets") or []:
            if "fx" in t:
                i = t["fx"]
                ok = i < len(fx) and fx[i]["kind"] == t["kind"]
                if ok and fx_range(t["kind"], t["name"]) is not None:
                    fx[i]["params"][t["name"]] = fx_value(t, v)
            elif t.get("param") in MACRO_PARAMS and "at" in t:
                changes[t["param"]] = patch_value(t, v)
    if changes:
        patch = replace(patch, **changes)
    return patch, (clean_chain(fx) if fx != main_fx else fx)


def apply_variant(s, values: list[float]) -> tuple[list[str], bool]:
    """Every live knob of the loaded sound to `values` and its targets
    written — a target you edited by hand goes back to its knob's mapping,
    as a hardware macro's would: (the Patch fields moved, whether the rack
    changed)."""
    moved: list[str] = []
    rack = False
    for i, m in enumerate(s.macros):
        if m.get("owner", "") != "sound" or not live(m, s) or i >= len(values):
            continue
        m["value"] = min(1.0, max(0.0, float(values[i])))
        mv, r = apply(s, i)
        moved += [n for n in mv if n not in moved]
        rack = rack or r
    return moved, rack


def shift_fx(s, at: int, n: int) -> bool:
    """`n` units went into the edited layer's rack at `at`: the FX targets
    of the knobs on that rack (a sound's, `live`: its slot, its sound) at
    or past it move along with their units — a keys chain put in before
    the room, and Room still turns the room. Another slot's knobs point
    into another rack and stay. Whether any target moved."""
    moved = False
    for m in s.macros:
        if m.get("owner", "") != "sound" or not live(m, s):
            continue
        for t in m.get("targets") or []:
            if "fx" in t and t["fx"] >= at:
                t["fx"] += n
                moved = True
    return moved


def target_label(t: dict, chain: list[dict] | None) -> str:
    """What a target moves, in words: its control's label, or an FX
    unit's and its parameter's ("Reverb mix"); "— gone" after one whose
    unit is no longer in the rack where it was."""
    from .paramui import MACRO_CHOICES

    if "fx" in t:
        word = f"{FX_UNITS.get(t['kind'], {}).get('label', t['kind'])} {t['name']}"
        i = t["fx"]
        here = chain is not None and i < len(chain) and chain[i]["kind"] == t["kind"]
        return word if here else f"{word} — gone"
    return dict(MACRO_CHOICES).get(t.get("param"), str(t.get("param")))


def live(m: dict, s) -> bool:
    """Whether a macro may move now: yours always; a sound's only on the
    layer slot it was loaded into while that slot still holds that sound
    (a layer switch, an A/B swap, a track's sound or a breed put another
    patch under it — its targets were made for the one it came with)."""
    if m.get("owner", "") != "sound":
        return True
    return m.get("slot", 0) == s.active_layer and m.get("sound", "") == s.patch.name


def apply(s, index: int) -> tuple[list[str], bool]:
    """Write macro `index`'s targets at its knob value: (the Patch fields
    moved, whether the edited layer's rack changed). Your own macro's
    target sweeps its field's whole range (`amt` signed: -1 max -> min); a
    sound's runs through its three points. An FX target writes unit `fx`
    of the edited layer's rack only while that unit is still a `kind` —
    removed or reordered, it is skipped. Never a performance control."""
    from dataclasses import replace

    from .fxrack import clean_chain
    from .paramui import spec_of

    m = s.macros[index]
    v = min(1.0, max(0.0, float(m.get("value") or 0.0)))
    moved: list[str] = []
    changes: dict = {}
    chain = s.fx_chain("layer")
    rack = False
    for t in m.get("targets") or []:
        if "fx" in t:
            i = t["fx"]
            if chain is None or i >= len(chain) or chain[i]["kind"] != t["kind"]:
                continue
            if fx_range(t["kind"], t["name"]) is None:
                continue  # a parameter the unit lacks (a stale session's)
            chain[i].setdefault("params", {})[t["name"]] = fx_value(t, v)
            rack = True
            continue
        name = t.get("param")
        if spec_of(name) is None or name not in MACRO_PARAMS:
            continue
        if "at" in t:
            changes[name] = patch_value(t, v)
        else:
            amt = float(t.get("amt") or 0.0)
            n = v * amt if amt >= 0 else 1.0 + v * amt
            changes[name] = denorm(name, min(1.0, max(0.0, n)))
        moved.append(name)
    if changes:
        s.patch = replace(s.patch, **changes)
    if rack:
        chain[:] = clean_chain(chain)
    return moved, rack
