"""Saved sounds: presets, factory sounds, panel presets, and swapping
back to the sound from before the last load."""

from __future__ import annotations

import json

from fastapi import Request, Response
from fastapi.responses import HTMLResponse

from .. import kept, soundfind, sounds
from ..factory import FACTORY
from ..recipes import core_cards
from ..routing import RawForm, StrForm, Svc, prompt_value, studio_router
from ..service import (
    StudioService,
    group_specs,
    library_by_family,
    recipe_cards,
)
from ..state import StudioState

router = studio_router()


def preset_list_fragment(svc: StudioService, just_saved: str = "") -> HTMLResponse:
    saved = sounds.yours(svc.state)
    html = svc.templates.get_template("fragments/presets.html").render(
        presets=saved,
        sounds_key=kept.list_key(saved),
        just_saved=just_saved,
        factory=[{k: e[k] for k in ("name", "tags", "spectrum")} for e in FACTORY],
        # the dock's other shelves, as the page draws them (page_context's
        # "library" section): the genre recipes, the Core shelf, the families
        library=library_by_family(),
        recipes=[c for c in recipe_cards() if "core" not in c["tags"]],
        core=core_cards(),
    )
    return HTMLResponse(html)


@router.post("/fragment/preset/save")
def preset_save(request: Request, form: RawForm, svc: Svc) -> Response:
    name = str(form.get("name", "untitled"))
    try:  # the page's keys settings (soundkeys.js); unreadable is none
        keys = json.loads(str(form.get("keys") or "null"))
    except ValueError, RecursionError:
        keys = None
    svc.state.save_preset(
        name,
        include_layers=form.get("include_layers") == "on",
        keys=keys if isinstance(keys, dict) else None,
    )
    svc.state.save()
    # where it went, said and shown: the row is lit and scrolled to (audio.js)
    kept = svc.state.patch.name
    resp = preset_list_fragment(svc, just_saved=kept)
    message = f"Saved “{kept}” — in Yours, the Sounds list"
    resp.headers["HX-Trigger"] = json.dumps({"studio-toast": {"message": message}})
    return resp


@router.post("/fragment/preset/rename")
def preset_rename(request: Request, form: RawForm, svc: Svc) -> Response:
    new = prompt_value(request) or str(form.get("new", ""))
    s: StudioState = svc.state
    if not new.strip() or not s.rename_preset(str(form.get("name", "")), new):
        return svc.toast("Couldn't rename — name taken or sound missing.")
    s.save()
    return preset_list_fragment(svc)


@router.post("/fragment/preset/load")
def preset_load(request: Request, form: RawForm, svc: Svc) -> Response:
    sound = sounds.find(svc, "preset", str(form.get("name", "")))
    if sound is None:
        return svc.toast("Preset not found.")
    return svc.adopt(
        request, sound, str(form.get("as", "")), match=form.get("match") == "1"
    )


@router.post("/fragment/factory/load")
def factory_load(request: Request, form: RawForm, svc: Svc) -> Response:
    sound = sounds.find(svc, "factory", str(form.get("name", "")))
    if sound is None:
        return svc.toast("Factory sound not found.")
    return svc.adopt(
        request, sound, str(form.get("as", "")), match=form.get("match") == "1"
    )


@router.post("/fragment/restore_prev")
def restore_prev(request: Request, svc: Svc) -> Response:
    """Swap the live sound with the pre-load stash — undo for a stray
    card click (a layered Sound's lanes, FX and curves included:
    `StudioState.swap_prev`). Swapping (not restoring) means pressing it
    twice is a no-op, never a loss."""
    s: StudioState = svc.state
    if not s.swap_prev():
        return svc.toast("Nothing to go back to — no sound has been loaded yet.")
    s.ab_live = None  # another sound: in neither A/B slot
    s.save()
    return svc.full_page_with_preview(request)


@router.get("/factory/{name}/audition.wav")
def factory_audition(name: str, svc: Svc, mix: bool = False) -> Response:
    sound = sounds.find(svc, "factory", name)
    return svc.audition(sound, mix=mix) if sound else Response(status_code=404)


def panel_presets_fragment(svc: StudioService, group: str) -> HTMLResponse:
    s: StudioState = svc.state
    html = svc.templates.get_template("fragments/panel_presets.html").render(
        group=group, presets=s.list_panel_presets(group)
    )
    return HTMLResponse(html)


@router.post("/fragment/panel/preset/save")
def panel_preset_save(request: Request, form: StrForm, svc: Svc) -> Response:
    group = form.get("group", "")
    if group_specs(group) is None:
        return Response(status_code=404)
    name = prompt_value(request) or form.get("name", "untitled")
    s: StudioState = svc.state
    s.save_panel_preset(group, name)
    return panel_presets_fragment(svc, group)


@router.post("/fragment/panel/preset/load")
def panel_preset_load(request: Request, form: StrForm, svc: Svc) -> Response:
    group = form.get("group", "")
    if group_specs(group) is None:
        return Response(status_code=404)
    s: StudioState = svc.state
    try:
        s.load_panel_preset(group, form.get("name", ""))
    except OSError, ValueError, KeyError, TypeError:
        return svc.toast("Preset not found.")
    s.save()
    return svc.full_page_with_preview(request)


@router.post("/fragment/preset/delete")
def preset_delete(request: Request, form: RawForm, svc: Svc) -> Response:
    svc.state.delete_preset(str(form.get("name", "")))
    return preset_list_fragment(svc)


@router.post("/fragment/preset/star")
def preset_star(request: Request, form: RawForm, svc: Svc) -> Response:
    svc.state.toggle_star(str(form.get("name", "")))
    return preset_list_fragment(svc)


@router.post("/fragment/sound/star")
def sound_star(request: Request, form: RawForm, svc: Svc) -> Response:
    """★ a shipped sound (factory, recipe, library) or take its ★ off
    (`sounds.toggle_favourite`); the answer is the ★ itself
    (fragments/sound_star.html), which swaps itself. A name no shipped
    sound has changes nothing."""
    source, name = str(form.get("source", "")), str(form.get("name", ""))
    on = sounds.toggle_favourite(svc.state.data_dir, source, name)
    star = svc.templates.get_template("fragments/sound_star.html").module.star
    return HTMLResponse(str(star(source, name, on)))


@router.get("/fragment/sound-menu")
def sound_menu(request: Request, svc: Svc) -> Response:
    """The one sound menu again (`fragments/sound_menu.html`, base.html's
    `#lane-sounds`): soundmenu.js asks for it as a lane head's menu opens,
    so a sound saved, starred or renamed since the page was loaded is in
    it — a view swap never redraws base.html's copy. Changes nothing (a
    missing meta file is backfilled, as Synths' list does)."""
    saved = sounds.yours(svc.state)
    tpl = svc.templates.get_template("fragments/sound_menu.html")
    return HTMLResponse(
        tpl.render(
            sound_menu=sounds.menu(svc.state, saved),
            menu_key=kept.menu_key(svc.state, saved),
        )
    )


@router.get("/fragment/sound-list")
def sound_list(svc: Svc) -> Response:
    """Synths' Sounds list again: what a stub loads when the list it stood
    for is not on the page (kept.py)."""
    return preset_list_fragment(svc)


@router.get("/preset/{name}/audition.wav")
def preset_audition(name: str, svc: Svc, mix: bool = False) -> Response:
    """A format-2 preset's ▶ renders the FILE's chain (`Sound.chain`)."""
    sound = sounds.find(svc, "preset", name)
    return svc.audition(sound, mix=mix) if sound else Response(status_code=404)


@router.post("/fragment/dna")
def sound_dna(request: Request, form: StrForm, svc: Svc) -> Response:
    from dataclasses import replace
    from random import Random

    s = svc.state
    try:
        amount = int(form.get("madness", "0")) / 100
        rng = Random(int(form.get("seed", "1")))
    except ValueError:
        return svc.toast("Enter a whole number for Madness and seed.")
    if not 0 <= amount <= 1:
        return svc.toast("Madness must be between 0 and 100.")
    donor = s.patch
    if form.get("donor"):
        source, _, name = form["donor"].partition(":")
        sound = sounds.find(svc, source, name) if source in sounds.SOURCES else None
        if not sound:
            return svc.toast("That donor is no longer available.")
        donor = sound.patch
    groups = {
        "tone": ("cutoff", "drive", "resonance", "filter_env", "filter_decay"),
        "shape": ("attack", "decay", "sustain", "release"),
        "motion": ("mod_lfo_rate", "mod1_src", "mod1_dst", "mod1_amt"),
        "body": ("sub_level", "noise_level"),
        "pitch": ("osc1_octave", "osc1_detune", "osc2_octave", "osc2_detune", "glide"),
    }
    changes = {
        k: getattr(donor, k)
        for group, keys in groups.items()
        if form.get(group) == "1"
        for k in keys
    }
    if amount:
        targets = {
            "cutoff": 2 ** rng.uniform(6, 14),
            "drive": rng.uniform(1, 3.5),
            "resonance": rng.uniform(0.05, 0.88),
            "filter_env": rng.uniform(0, 4500),
            "filter_decay": rng.uniform(0.03, 0.7),
            "attack": rng.uniform(0.002, 0.65),
            "decay": rng.uniform(0.05, 1),
            "sustain": rng.random(),
            "release": rng.uniform(0.05, 2),
            "mod_lfo_rate": 2 ** rng.uniform(-2, 4),
            "mod1_amt": rng.uniform(-1, 1),
            "sub_level": rng.uniform(0, 0.55),
            "noise_level": rng.uniform(0, 0.22),
            "osc1_detune": rng.uniform(-35, 35),
            "osc2_detune": rng.uniform(-35, 35),
            "glide": rng.uniform(0, 0.2),
        }
        for key in changes.keys() & targets.keys():
            changes[key] += amount * (targets[key] - changes[key])
        if "mod1_src" in changes and changes["mod1_src"] == "none":
            changes.update(mod1_src="lfo", mod1_dst="cutoff")
    after = replace(s.patch, **changes)
    if after == s.patch:
        return svc.toast("Choose a different donor, group or Madness value.")
    s.push_history()
    s.patch = after
    s.ab_live = None
    s.save()
    return svc.full_page_with_preview(request)


@router.get("/fragment/dock-index")
def dock_index(request: Request, svc: Svc) -> Response:
    """Compact discovery data only. The patch stays on the server until Use."""
    from fastapi.responses import JSONResponse

    from ..library import genre_bank

    return JSONResponse(
        {
            "packs": list(genre_bank()),
            **soundfind.index(),
            "stars": sorted(sounds.favourites(svc.state.data_dir)),
        },
        headers={"Cache-Control": "no-store"},
    )


@router.get("/fragment/dock-match")
def dock_match(svc: Svc, how: str = "goes") -> Response:
    """The Sounds list ranked against the sound on Synths: what goes with it,
    or what is like it (soundfind.py), each with why."""
    from fastapi.responses import JSONResponse

    s = svc.state
    me = soundfind.current(s.patch, s.layers[s.active_layer].get("fx") or [])
    found = soundfind.match(me, how if how in soundfind.HOW else "goes")
    return JSONResponse(
        {
            "name": me.name,
            "type": me.type,
            "traits": me.traits,
            "sounds": [[f.source, f.name, f.layered, why] for f, why in found],
        },
        headers={"Cache-Control": "no-store"},
    )
