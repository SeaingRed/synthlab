"""The sound library: audition a shelf sound, and Use it (landing on
Synths) — the generated families and the genre recipes (`recipes.py`)."""

from __future__ import annotations

from dataclasses import replace

from fastapi import Request, Response

from .. import sounds
from ..routing import RawForm, Svc, studio_router

router = studio_router()


@router.post("/fragment/library/load")
def library_load(request: Request, form: RawForm, svc: Svc) -> Response:
    """Use: from the shelf it lands on Synths, URL and all (`svc.adopt`)."""
    sound = sounds.find(svc, "library", str(form.get("name", "")))
    if sound is None:
        return svc.toast("Library sound not found.")
    return svc.adopt(
        request, sound, str(form.get("as", "")), match=form.get("match") == "1"
    )


@router.post("/fragment/recipe/load")
def recipe_load(request: Request, form: RawForm, svc: Svc) -> Response:
    """Use a genre recipe from the Recipes shelf: its patch, FX, curves and
    (when it has them) layers, landing on Synths like any shelf sound;
    `variant`, one of its named knob positions, loads it turned there."""
    sound = sounds.find(svc, "recipes", str(form.get("name", "")))
    if sound is None:
        return svc.toast("Recipe not found.")
    return svc.adopt(
        request,
        sound,
        str(form.get("as", "")),
        str(form.get("variant", "")),
        match=form.get("match") == "1",
    )


@router.get("/recipe/{name}/audition.wav")
def recipe_audition(
    name: str, svc: Svc, mix: bool = False, variant: str = ""
) -> Response:
    """On its own by default (its own FX and layers); `?mix=1` = exactly
    what Use lands on Synths; `?variant=` the sound at those knob positions
    (copies: the session is untouched)."""
    sound = sounds.find(svc, "recipes", name)
    if sound is not None and variant:
        turned = svc.variant_of(sound, variant)
        if turned is None:
            return Response(status_code=404)
        sound = replace(sound, patch=turned[0], chain=turned[1])
    return svc.audition(sound, mix=mix) if sound else Response(status_code=404)


@router.get("/library/{name}/audition.wav")
def library_audition(name: str, svc: Svc, mix: bool = False) -> Response:
    """On its own by default; `?mix=1` = exactly what Use lands on Synths."""
    sound = sounds.find(svc, "library", name)
    return svc.audition(sound, mix=mix) if sound else Response(status_code=404)


@router.post("/fragment/instrument/load")
def instrument_load(request: Request, form: RawForm, svc: Svc) -> Response:
    """Use a sampled instrument's sound (the grands, `instruments.py`) from
    the Core keys shelf: it lands on Synths like any shelf sound, whether
    or not the piano is downloaded yet (the sampler panel offers it)."""
    sound = sounds.find(svc, "instrument", str(form.get("name", "")))
    if sound is None:
        return svc.toast("Instrument not found.")
    return svc.adopt(
        request, sound, str(form.get("as", "")), match=form.get("match") == "1"
    )


@router.get("/instrument/{name}/audition.wav")
def instrument_audition(name: str, svc: Svc, mix: bool = False) -> Response:
    """On its own by default; `?mix=1` = exactly what Use lands on Synths.
    Without the download the render refuses (the `KitError` toast)."""
    sound = sounds.find(svc, "instrument", name)
    return svc.audition(sound, mix=mix) if sound else Response(status_code=404)
