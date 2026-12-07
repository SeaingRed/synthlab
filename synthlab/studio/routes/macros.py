"""Macro knobs and the XY pad: moves, assignments, axes and gestures."""

from __future__ import annotations

import copy
import json
import math
from dataclasses import replace

from fastapi import Request, Response
from fastapi.responses import HTMLResponse

from ...params import PARAMS
from .. import soundmacros
from ..curves import CURVABLE
from ..paramui import CONTINUOUS_PARAMS, MACRO_PARAMS, PERFORMANCE_PARAMS, spec_of
from ..routing import RawForm, StrForm, Svc, studio_router
from ..service import StudioService, xy_value
from ..state import StudioState
from .fx import fx_rack_fragment

router = studio_router()


def macro_fragment(svc: StudioService, *, oob: bool = False) -> str:
    return svc.templates.get_template("fragments/macros.html").render(
        **svc.macro_context(), macros_oob=oob
    )


def apply_macro(s: StudioState, index: int) -> list[str]:
    """Write a macro's targets (`soundmacros.apply`): the Patch fields it
    moved. A target of yours sweeps its field's whole range (`amt` signed:
    +1 min->max as the knob goes 0->1, -1 max->min) on the log-aware
    taper the XY pad uses; a sound's runs through its three points and may
    move the edited layer's rack too. Never a performance control
    (`MACRO_PARAMS`): the pad refuses to write `pitch_bend` into the patch,
    and so does a macro."""
    return soundmacros.apply(s, index)[0]


_MACRO_SETUPS: dict[str, tuple[str, list[dict]]] = {
    "wump": (
        "Wump",
        [
            {"param": "cutoff", "amt": 0.85},
            {"param": "resonance", "amt": 0.45},
            {"param": "drive", "amt": 0.55},
        ],
    ),
    "chord": (
        "Chord",
        [
            {"param": "filter_env", "amt": 0.75},
            {"param": "resonance", "amt": 0.5},
            {"param": "filter2_cutoff", "amt": 0.65},
        ],
    ),
    "harm": (
        "Harm",
        [
            {"param": "wt_pos", "amt": 0.8},
            {"param": "fm_index", "amt": 0.55},
            {"param": "cutoff", "amt": 0.6},
        ],
    ),
}


@router.post("/fragment/macro/setup")
def fragment_macro_setup(request: Request, form: StrForm, svc: Svc) -> Response:
    """One-click macro setup (e.g. Wump, Chord, Harm): picks the first free
    macro slot (or Macro 1), wires its targets, and applies it live."""
    s: StudioState = svc.state
    preset = str(form.get("preset", "")).strip().lower()
    if preset not in _MACRO_SETUPS or not s.macros:
        return svc.toast("Unknown macro setup.", status=422)
    name, targets = _MACRO_SETUPS[preset]
    idx = next((i for i, m in enumerate(s.macros) if not m.get("targets")), 0)
    before = s.patch_snapshot()
    m = s.macros[idx]
    m["name"] = name
    m["targets"] = [dict(t) for t in targets if t["param"] in MACRO_PARAMS]
    for k in ("owner", "slot", "sound"):
        m.pop(k, None)
    m["value"] = 0.35
    moved, _ = soundmacros.apply(s, idx)
    s.push_undo_step(before)
    s.save_soon()
    extra = macro_fragment(svc, oob=True) + param_rows_oob(svc, moved)
    return svc.do_render(request, extra, view="editor")


@router.post("/fragment/macro/variant")
def fragment_macro_variant(request: Request, form: StrForm, svc: Svc) -> Response:
    """A dock chip: the loaded sound's knobs to one of its variants, no
    reload — every knob of the sound, so a target edited by hand goes back
    to its knob's mapping. One undo step; the knobs, their target rows and
    (when a unit moved) the rack come back OOB. 422 for a name the sound
    has no variant by, or while its knobs are not live. (Declared before
    `/fragment/macro/{index}`, whose path would take "variant".)"""
    s: StudioState = svc.state
    values = soundmacros.variant_values(s.sound_variants, str(form.get("name", "")))
    if values is None or not any(
        m.get("owner", "") == "sound" and soundmacros.live(m, s) for m in s.macros
    ):
        return svc.toast("No such variant.", status=422)
    before, rack_before = s.patch_snapshot(), copy.deepcopy(s.fx_chain("layer"))
    moved, rack = soundmacros.apply_variant(s, values)
    s.push_undo_step(before, also_fx=("layer", rack_before))
    s.save_soon()
    extra = macro_fragment(svc, oob=True) + param_rows_oob(svc, moved)
    if rack:
        extra += fx_rack_fragment(svc, "editor", only="layer")
    return svc.do_render(request, extra, view="editor")


@router.post("/fragment/macro/{index}")
def fragment_macro(index: int, request: Request, form: StrForm, svc: Svc) -> Response:
    """Move one macro. Posts like any live tweak: the patch changes and
    the normal preview path re-renders."""
    s: StudioState = svc.state
    if not 0 <= index < len(s.macros):
        return Response(status_code=404)
    try:
        value = min(1.0, max(0.0, float(form.get("value", 0))))
    except ValueError:
        return Response(status_code=422)
    m = s.macros[index]
    if not soundmacros.live(m, s):
        # a sound's knobs, with another patch under them now
        return svc.toast(
            f"{m.get('sound') or 'That sound'}'s knobs are on layer "
            f"{m.get('slot', 0) + 1}.",
            status=409,
        )
    before, rack_before = s.patch_snapshot(), copy.deepcopy(s.fx_chain("layer"))
    m["value"] = value
    moved, rack = soundmacros.apply(s, index)
    # one drag, one step — the patch and the rack together
    s.push_undo_step(before, also_fx=("layer", rack_before), key=f"macro:{index}")
    s.save_soon()
    # the moved macro also moves its target sliders, so those rows come
    # back OOB (and the rack, when a unit moved). Swapping the whole body
    # instead would rebuild ~2800 nodes on every drag frame, which is
    # exactly what a macro drag cannot afford.
    extra = param_rows_oob(svc, moved)
    if rack:
        extra += fx_rack_fragment(svc, "editor", only="layer")
    return svc.do_render(request, extra, view="editor")


def param_rows_oob(svc: StudioService, names: list[str]) -> str:
    s: StudioState = svc.state
    tpl = svc.templates.get_template("fragments/param_row.html")
    return "".join(
        tpl.render(
            spec=spec_of(n),
            # (a time's sync division is drawn in its row)
            patch_values={
                k: getattr(s.patch, k) for k in (n, f"{n}_sync") if hasattr(s.patch, k)
            },
            curvable=set(CURVABLE),
            has_curve={k for k, pts in s.curves.items() if len(pts) >= 2},
            oob=True,
        )
        for n in names
        if spec_of(n) is not None
    )


@router.post("/fragment/macro/{index}/assign")
def fragment_macro_assign(
    index: int, request: Request, form: RawForm, svc: Svc
) -> Response:
    """Set one macro's targets: repeated `param` + `amt` form fields."""
    s: StudioState = svc.state
    if not 0 <= index < len(s.macros):
        return Response(status_code=404)
    params = [str(v) for v in form.getlist("param")]
    amts = [str(v) for v in form.getlist("amt")]
    targets = []
    for name, amt in zip(params, amts, strict=False):
        if name in MACRO_PARAMS:
            try:
                value = float(amt)
            except ValueError:
                continue
            # nan/inf used to be stored and pinned the target at an extreme
            if math.isfinite(value):
                targets.append({"param": name, "amt": max(-1.0, min(1.0, value))})
    s.macros[index]["targets"] = targets[:3]
    # assigned by hand, a sound's knob is yours: a later load keeps it
    for k in ("owner", "slot", "sound"):
        s.macros[index].pop(k, None)
    name = str(form.get("name") or "").strip()
    if name:
        s.macros[index]["name"] = name[:20]
    s.save()
    return HTMLResponse(macro_fragment(svc))


@router.post("/fragment/xy")
def fragment_xy(request: Request, form: StrForm, svc: Svc) -> Response:
    s: StudioState = svc.state
    try:
        nx = min(1.0, max(0.0, float(form.get("x", 0))))
        ny = min(1.0, max(0.0, float(form.get("y", 0))))
    except ValueError:
        nx = ny = 0.0
    xparam, yparam = s.xy_axes
    moves = _patch_axes({xparam: nx, yparam: ny})
    if not moves:  # both axes bend: a performance, nothing to render
        return Response(status_code=204)
    s.push_history()
    s.patch = replace(s.patch, **moves)
    # the pad moved two sliders: their rows come back OOB (as a macro
    # move's do), or the next slider edit posts their stale values back.
    # The rows (and the pad) are on Synths only.
    rows = param_rows_oob(svc, list(moves))
    return svc.do_render(request, rows if svc.view_of(request) == "editor" else "")


# XY axes that are performances, not sound edits: "Pitch bend" on the pad is
# the keyboard's bend wheel (piano.js setWheel: every lane and key, springing
# back on release), so the pad never writes it into the patch — a static
# bend would transpose the loop. A drawn bend is the pitch_bend curve.
# The one set (`paramui.PERFORMANCE_PARAMS`): macros refuse it as a target.
PERFORMANCE_AXES = PERFORMANCE_PARAMS


def _patch_axes(positions: dict[str, float]) -> dict:
    return {
        name: xy_value(name, n)
        for name, n in positions.items()
        if name not in PERFORMANCE_AXES
    }


@router.post("/fragment/bend-range")
def fragment_bend_range(request: Request, form: StrForm, svc: Svc) -> Response:
    """The keyboard's bend-range menu (±2/±7/±12/±24): the edited sound's
    `bend_range`, which the live wheel and a drawn bend both scale by. Its
    Motion-panel row comes back OOB, or its next post would put it back."""
    s: StudioState = svc.state
    try:
        value = float(form.get("value", ""))
    except ValueError:
        return Response(status_code=422)
    if not math.isfinite(value):
        return Response(status_code=422)
    lo, hi = PARAMS["bend_range"].cap
    s.push_history()
    s.patch = replace(s.patch, bend_range=min(hi, max(lo, value)))
    rows = param_rows_oob(svc, ["bend_range"])
    return svc.do_render(request, rows if svc.view_of(request) == "editor" else "")


@router.post("/fragment/xy/center")
def fragment_xy_center(request: Request, svc: Svc) -> Response:
    """Snap both axes to 50%. The cross tracks the real parameter values,
    so it pins to an edge whenever one sits at its minimum — this moves
    the params rather than faking a centred cross."""
    s: StudioState = svc.state
    xparam, yparam = s.xy_axes
    moves = _patch_axes({xparam: 0.5, yparam: 0.5})
    # an edit like a pad move: without its own undo step, Ctrl+Z skipped
    # the values it replaced and undid the edit before it as well
    s.push_history()
    s.patch = replace(s.patch, **moves)
    s.save_soon()
    extra = param_rows_oob(svc, list(moves)) + svc.xy_fragment(oob=True)
    return svc.do_render(request, extra, view="editor")


@router.post("/fragment/xy/axes")
def fragment_xy_axes(request: Request, form: StrForm, svc: Svc) -> Response:
    xp, yp = form.get("xy_x", ""), form.get("xy_y", "")
    if xp not in CONTINUOUS_PARAMS or yp not in CONTINUOUS_PARAMS:
        return Response(status_code=404)
    s: StudioState = svc.state
    s.xy_axes = [xp, yp]
    s.save()
    return HTMLResponse(svc.xy_fragment())


@router.post("/fragment/xy/gesture")
def fragment_xy_gesture(request: Request, form: StrForm, svc: Svc) -> Response:
    try:
        points = json.loads(form.get("points", ""))
    except (ValueError, TypeError):
        return Response(status_code=422)
    if not isinstance(points, list) or len(points) > 300:
        return Response(status_code=422)
    cleaned: list[list[float]] = []
    for p in points:
        if not isinstance(p, list) or len(p) != 3:
            return Response(status_code=422)
        try:
            phase, x, y = float(p[0]), float(p[1]), float(p[2])
        except (TypeError, ValueError, OverflowError):  # a 400-digit JSON int
            return Response(status_code=422)
        if not (math.isfinite(phase) and math.isfinite(x) and math.isfinite(y)):
            return Response(status_code=422)
        if phase < 0 or not (0.0 <= x <= 1.0) or not (0.0 <= y <= 1.0):
            return Response(status_code=422)
        cleaned.append([phase, x, y])
    s: StudioState = svc.state
    s.xy_gesture = cleaned
    s.save()
    return HTMLResponse(svc.xy_fragment())
