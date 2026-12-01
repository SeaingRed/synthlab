"""The arp pattern (arppattern.py; studio docs/loop-and-perform.md, "The arp
pattern"): its editor's posts (fragments/arp_pattern.html, a popover of
every page) — the edited lane's pattern, and the session's 12 slots.

The pattern is the edited lane's `Arrangement.arp_pattern`: the grid arp
plays it in its "pattern" mode and the keys arp in its ▦ mode (arppat.js
reads it off the editor, region `arp-pattern`, which comes back by its
watch). Not a pattern undo step, as the grid arp's mode and octaves are
not: the grid's undo ring holds the notes."""

from __future__ import annotations

import copy
import math
from dataclasses import replace

from fastapi import Request, Response
from fastapi.responses import HTMLResponse

from ...sequencer import midi
from .. import arppattern as ap
from .. import schema
from ..arrange import ARP_MODES
from ..routing import StrForm, Svc, studio_router
from ..state import StudioState
from .pattern import with_toast

router = studio_router()


def _num(form: StrForm, key: str, default: float) -> float:
    try:
        v = float(form.get(key, default))
    except ValueError:
        return default
    return v if math.isfinite(v) else default


def pattern_from_form(form: StrForm, was: dict) -> dict:
    """The editor's post as a pattern (conformed: `schema.ARP_PATTERN`).
    `n` steps — the ones it draws post every field (a box unticked posts
    nothing: a rest), a step past them keeps what it was or is new; the
    percentages are shares; anything out of range is clamped."""
    old = was["steps"]
    n = int(min(ap.STEPS_MAX, max(1, _num(form, "n", len(old)))))
    steps = []
    for i in range(n):
        st = dict(old[i]) if i < len(old) else dict(ap.STEP_DEFAULT)
        if f"vel.{i}" in form:  # drawn: every field of it posts
            st = {
                "on": f"on.{i}" in form,
                "vel": _num(form, f"vel.{i}", 100.0) / 100.0,
                "tr": int(_num(form, f"tr.{i}", 0)),
                "gate": _num(form, f"gate.{i}", 90.0) / 100.0,
                "chance": _num(form, f"chance.{i}", 100.0) / 100.0,
                "rep": int(_num(form, f"rep.{i}", 1)),
            }
        steps.append(st)
    raw = {
        "steps": steps,
        "rate": form.get("rate", was["rate"]),
        "mode": form.get("mode", was["mode"]),
        "oct": int(_num(form, "oct", was["oct"])),
        "retrig": form.get("retrig", was["retrig"]),
    }
    out = schema.conform(raw, schema.nodes().ARP_PATTERN)
    # a take's "the keys I held" stays one: the pattern edited plays the keys
    return out | {k: was[k] for k in ("held", "swing") if k in was}


@router.post("/fragment/arp/pattern")
def arp_pattern(request: Request, form: StrForm, svc: Svc) -> Response:
    """The editor's change: the edited lane's pattern (`action=clear`: none
    again — the default plays where one is asked for; `action=grid`: the
    grid arp turned to it, the roll's Arp switch — the #transport form's own
    post would not redraw the roll it came from, and it says so: it changes
    what the loop plays; `action=ungrid&to=<mode>`: back to the mode it
    turned from, the switch back to Chord with no arp edit between)."""
    s: StudioState = svc.state
    a = s.arrangement
    if form.get("action") == "grid":
        if a.arp_mode == "pattern":
            return HTMLResponse("")
        s.arrangement = replace(a, arp_mode="pattern")
        said = "Grid arp on (▦ pattern): Chord turns it back off."
        if a.arp_mode != "off":
            said = f"Grid arp {a.arp_mode} → ▦ pattern: Chord puts it back."
        return with_toast(svc.do_render(request), said)
    if form.get("action") == "ungrid":
        to = form.get("to", "off")
        if a.arp_mode != "pattern" or to not in ARP_MODES or to == "pattern":
            return HTMLResponse("")
        s.arrangement = replace(a, arp_mode=to)
        said = "Grid arp off again." if to == "off" else f"Grid arp back to {to}."
        return with_toast(svc.do_render(request), said)
    if form.get("action") == "clear":
        pat = {}
    else:
        pat = pattern_from_form(form, ap.of(a))
    if pat == a.arp_pattern:
        return HTMLResponse("")
    s.arrangement = replace(a, arp_pattern=pat)
    if a.arp_mode != "pattern":  # nothing the loop plays moved
        s.save_soon()
        return HTMLResponse("")
    return svc.do_render(request)


def _slot(form: StrForm) -> int | None:
    try:
        i = int(form.get("slot", ""))
    except ValueError:
        return None
    return i if 0 <= i < ap.SLOTS else None


@router.post("/fragment/arp/slot")
def arp_slot(request: Request, form: StrForm, svc: Svc) -> Response:
    """One of the 12 slots (the session's `arp_slots`): `save` the edited
    lane's pattern into it (the default while the lane has none), `recall`
    it onto the lane, `clear` it."""
    s: StudioState = svc.state
    i, action = _slot(form), form.get("action", "")
    if i is None or action not in ("save", "recall", "clear"):
        return svc.toast("No such arp pattern slot.")
    slots = list(s.arp_slots or [None] * ap.SLOTS)
    if action == "recall":
        if slots[i] is None:
            return svc.toast(f"Arp slot {i + 1} is empty.")
        a = s.arrangement
        s.arrangement = replace(a, arp_pattern=copy.deepcopy(slots[i]))
        if a.arp_mode != "pattern":
            s.save_soon()
            return with_toast(HTMLResponse(""), f"Arp slot {i + 1} recalled.")
        return with_toast(svc.do_render(request), f"Arp slot {i + 1} recalled.")
    slots[i] = copy.deepcopy(ap.of(s.arrangement)) if action == "save" else None
    s.arp_slots = slots if any(slots) else None
    s.save_soon()
    said = (
        f"Saved to arp slot {i + 1}."
        if action == "save"
        else f"Arp slot {i + 1} cleared."
    )
    return with_toast(HTMLResponse(""), said)


@router.post("/fragment/arp/step")
def arp_step(request: Request, form: StrForm, svc: Svc) -> Response:
    """One step of the edited lane's pattern, from its notes on the roll
    (roll.js's Arp mode, the step strip under it): `i` the step and one
    field — `on` (0 / 1: a rest or not), `vel` / `gate` / `chance` (shares),
    `rep`, or a move: `from` and `to` (two rows' pitches), the step's
    transpose moved by the tones of the key between them."""
    s: StudioState = svc.state
    a = s.arrangement
    pat = ap.of(a)
    try:
        i = int(form.get("i", ""))
    except ValueError:
        return Response(status_code=422)
    if not 0 <= i < len(pat["steps"]):
        return Response(status_code=422)
    if "from" in form and "to" in form:
        try:
            key = ap.key_of(a.root, a.scale_name)
            by = ap.degree(midi(form["to"]), key) - ap.degree(midi(form["from"]), key)
        except (KeyError, ValueError):
            return Response(status_code=422)
        field, value = "tr", int(pat["steps"][i]["tr"]) + by
    else:
        field = next((f for f in ap.FIELDS if f in form), None)
        if field is None:
            return Response(status_code=422)
        value = _num(form, field, 0.0)
        if field == "on":
            value = value > 0
    new = ap.set_step(pat, i, field, value)
    if new is None or new == pat:
        return HTMLResponse("")
    new = schema.conform(new, schema.nodes().ARP_PATTERN) | {
        k: pat[k] for k in ("held", "swing") if k in pat
    }
    s.arrangement = replace(a, arp_pattern=new)
    if a.arp_mode != "pattern":
        s.save_soon()
        return HTMLResponse("")
    return svc.do_render(request)
