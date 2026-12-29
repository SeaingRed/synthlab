"""How a recipe Sound is written down (`recipes.py` and the packs beside it:
`recipes_guitar.py`, `recipes_techno.py`, `recipes_world.py`): a patch, a
following layer, an FX unit and the entry they make. Shared so a pack is a
file of its own without importing the list it is appended to."""

from __future__ import annotations

import copy

from ..synth import Patch
from .fxrack import clean_chain
from .soundmacros import author


def patch(name: str, **fields) -> dict:
    return Patch(name=name, **fields).to_json()


def lane(role: str, octave: int, gain: float, fx: list, **fields) -> dict:
    """A following layer, as a format-2 preset carries one."""
    return {
        "patch": patch(role, **fields),
        "cells": [],
        "muted": False,
        "gain": gain,
        "fx": clean_chain(fx),
        "follow": {"octave": octave},
        "role": role,
    }


def fx(kind: str, **params) -> dict:
    return {"kind": kind, "params": params}


def gate(pattern: str, depth: float = 1.0) -> dict:
    return {"kind": "gate", "params": {"depth": depth}, "pattern": pattern}


def recipe(
    name: str,
    tags: list[str],
    pitch: str,
    bpm: float,
    patch: dict,
    main_fx: list,
    layers: list | None = None,
    curves: dict | None = None,
    how: str = "",
    macros: list[dict] | None = None,
    variants: list[dict] | None = None,
) -> dict:
    """A recipe entry. `macros` in plain values (`soundmacros.author`: each
    knob's centre read off this patch and rack); `variants` named knob
    positions, four a variant, each 0..1 (ValueError otherwise)."""
    main_fx = clean_chain(main_fx)
    for v in variants or []:
        vals = v.get("values") or []
        if len(vals) != 4 or not all(0.0 <= x <= 1.0 for x in vals):
            raise ValueError(f"{name}: variant {v.get('name')!r} needs four 0..1 knobs")
    return {
        "name": name,
        "tags": tags,
        "pitch": pitch,  # the card's measuring note (a bass is measured low)
        "bpm": bpm,
        "how": how,
        "patch": patch,
        "layers": layers,
        "main_fx": main_fx,
        "curves": curves or {},
        "macros": author(Patch.from_dict(patch), main_fx, macros) if macros else [],
        "variants": copy.deepcopy(list(variants or [])),
    }
