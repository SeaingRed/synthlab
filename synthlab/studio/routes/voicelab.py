"""The Voice page's editor and its AI voices: an edit of the take, a step
through its history, the take put on the song, and words said or sung by
Google (`voicetake.py`, `aivoice.py`). Every answer that moves the take is
the Voice panel."""

from __future__ import annotations

import json

import numpy as np
from fastapi import Request, Response
from fastapi.responses import HTMLResponse

from ...core import SR
from .. import aivoice, events, lyrics, takecoach, voicetake
from .. import song_model as sm
from .. import voice as lab
from ..agent.client import AgentError
from ..clips import delete_clip, free_clip_name, save_clip
from ..routing import (
    OutsideLock,
    RawForm,
    StrForm,
    Svc,
    prompt_value,
    render_outside_lock,
    studio_router,
)
from ..service import StudioService
from ..words import plural
from .song_record import place_clip
from .voice import voice_panel_fragment

router = studio_router()


def _panel(svc: StudioService, said: str = "", **trig) -> HTMLResponse:
    if said:
        trig["studio-toast"] = {"message": said}
    head = {"HX-Trigger": json.dumps(trig)} if trig else {}
    return HTMLResponse(voice_panel_fragment(svc), headers=head)


def _number(form, name: str) -> float:
    try:
        v = float(form.get(name) or 0)
    except TypeError, ValueError:
        return 0.0
    return v if abs(v) < 1e6 else 0.0  # (nan is not)


@router.post("/voice/edit")
def voice_edit(form: StrForm, svc: Svc) -> Response:
    """One edit of the take (`voicetake.edit`): `op`, or `op:amount` from a
    button that says how much; `a`, `b` the picked part in seconds. The take
    before it is a step back in the history."""
    root = svc.state.data_dir
    take = lab.load_take(root)
    if take is None:
        return svc.toast("Record, open or make a take first.")
    op, _, much = form.get("op", "").partition(":")
    amount = _number({"n": much} if much else {"n": form.get(op)}, "n")
    hist = lab.history(root)
    words = hist.view()["words"]
    try:
        made = voicetake.edit(
            take,
            op,
            _number(form, "a"),
            _number(form, "b"),
            amount,
            svc.state.arrangement,
        )
    except voicetake.EditError as err:
        return svc.toast(str(err))
    lab.put_take(
        root,
        made.audio,
        made.said,
        words=voicetake.words_after(words, made.at),
        origin=lab.read_lab(root)["take"],
    )
    return _panel(svc)


@router.post("/voice/history")
def voice_history(form: StrForm, svc: Svc) -> Response:
    """Back to a take there was: `to` is undo, redo or a take's id."""
    row = lab.history(svc.state.data_dir).go(form.get("to", ""))
    if row is None:
        return svc.toast("Nothing to go back to.")
    lab.write_lab(svc.state.data_dir, take=lab.clean_origin(row["origin"]))
    return _panel(svc, f"Back at “{row['said']}”.")


@router.post("/voice/take/song")
def take_song(request: Request, form: RawForm, svc: Svc) -> Response:
    """The take as it is, kept as a clip and placed on the song's first audio
    track at the first bar of `section_id`: one Song undo step."""
    s = svc.state
    take = lab.load_take(s.data_dir)
    if take is None:
        return svc.toast("Record, open or make a take first.")
    sections = s.song["sections"]
    section = str(form.get("section_id") or (sections[0]["id"] if sections else ""))
    if sm.section_index(s.song, section) is None:
        return svc.toast("The song has no section yet. Add one on Song first.")
    kept = free_clip_name(s.data_dir, prompt_value(request) or "voice")
    save_clip(
        s.data_dir, kept, take, meta=lab.take_meta(s.data_dir), cap=lab.MAX_TAKE_SECONDS
    )
    resp = place_clip(svc, section, "", kept, 0)
    if resp.status_code >= 400:
        delete_clip(s.data_dir, kept)  # nothing refers to it
    return resp


# --- words by Google ------------------------------------------------------------------


@router.post("/voice/ai")
@render_outside_lock
def voice_ai(form: StrForm, svc: Svc) -> Response | OutsideLock:
    """The words said or sung (`aivoice.say` / `sing`), then put where the
    editor says new audio goes (`voice.land`): in place of the take, after
    it, or at the picked part. Another project opened while it was made has a
    page of its own: the voice is kept as a clip instead. The words and the
    style are sent to Google; no audio is."""
    s = svc.state
    ask = aivoice.clean({k: form[k] for k in aivoice.DEFAULTS if k in form})
    lab.write_lab(s.data_dir, ai=ask)
    if not ask["text"].strip():
        return svc.toast("Write what it should say first.")
    config = takecoach.load_config()
    if why := takecoach.available(config):
        return svc.toast(f"Google can't be asked: {why}.")
    arr = s.arrangement
    key = f"{arr.root.rstrip('0123456789')} {arr.scale_name.replace('_', ' ')}"
    bpm = float(arr.bpm)
    sung = ask["mode"] == "sing"
    asked_in = s.session_no

    def run() -> Response:
        try:
            with events.Task(svc.events, "Singing" if sung else "Speaking", 1) as task:
                if sung:
                    x, words = aivoice.sing(ask, key, bpm, config=config)
                else:
                    x, words = aivoice.say(ask, config=config)
                task.step()
        except AgentError as err:
            return svc.toast(str(err))
        said = f"AI voice: {aivoice.spoken(ask['text']).strip()[:60]}"
        with s.lock:
            if s.session_no != asked_in:
                kept = free_clip_name(s.data_dir, "AI voice")
                save_clip(s.data_dir, kept, x, cap=lab.MAX_TAKE_SECONDS)
                return _panel(
                    svc,
                    "Another project was opened while the voice was made: it is "
                    f"in Clips as “{kept}”.",
                )
            lab.land(s.data_dir, x, said, form, words=words)
            return _panel(svc, **{"voice-made": {}})

    return OutsideLock(run)


@router.post("/voice/hear")
@render_outside_lock
def voice_hear(svc: Svc) -> Response | OutsideLock:
    """Gemini writes down what the take says (its audio is sent): the words
    go under the waveform, and into the AI voice's box, so another voice can
    say them."""
    s = svc.state
    config = takecoach.load_config()
    if why := takecoach.available(config):
        return svc.toast(f"Gemini can't listen: {why}.")
    take = lab.load_take(s.data_dir)
    if take is None:
        return svc.toast("Record, open or make a take first.")

    def run() -> Response:
        try:
            words = lyrics.hear(take, SR, config=config)
        except AgentError as err:
            return svc.toast(str(err))
        if not words:
            return svc.toast("Gemini heard no words on this take.")
        with s.lock:
            now = lab.load_take(s.data_dir)
            if now is None or not np.array_equal(now, take):
                return svc.toast("The take changed while Gemini listened. Ask again.")
            hist = lab.history(s.data_dir)
            hist.before(lab.read_lab(s.data_dir)["take"])
            hist.words(words)
            return _panel(
                svc,
                f"{plural(len(words), 'word')} written down.",
                **{"voice-words": {"text": lyrics.text_of(words)}},
            )

    return OutsideLock(run)


def _voices(
    svc: StudioService, form, pick: str = "", said: str = "", part: str = "list"
) -> HTMLResponse:
    ctx = lab.voices_context(
        svc.state.data_dir,
        str(form.get("vq") or ""),
        str(form.get("gender") or ""),
        str(form.get("accent") or ""),
        pick or str(form.get("voice") or ""),
    )
    html = svc.templates.get_template(f"fragments/voice_{part}.html").render(vv=ctx)
    head = {"HX-Trigger": json.dumps({"studio-toast": {"message": said}})}
    return HTMLResponse(html, headers=head if said else {})


@router.get("/fragment/voice/voices")
def voice_list(request: Request, svc: Svc) -> Response:
    """The voices a search finds, the picked one first."""
    return _voices(svc, request.query_params)


@router.post("/voice/ai/voices")
@render_outside_lock
def voice_fetch(form: StrForm, svc: Svc) -> Response | OutsideLock:
    """Google's whole list of voices, fetched and kept."""

    def run() -> Response:
        try:
            n = aivoice.fetch(svc.state.data_dir)
        except AgentError as err:
            return svc.toast(str(err))
        return _voices(svc, form, said=f"{n:,} voices.", part="voices")

    return OutsideLock(run)


@router.post("/voice/ai/design")
@render_outside_lock
def voice_design(form: StrForm, svc: Svc) -> Response | OutsideLock:
    """A new voice from a description (kept by Google under the key's
    project), picked at once."""

    def run() -> Response:
        try:
            row = aivoice.design(
                svc.state.data_dir, form.get("new_name", ""), form.get("about", "")
            )
        except AgentError as err:
            return svc.toast(str(err))
        return _voices(svc, {}, pick=row["id"], said=f"{row['name']} is ready.")

    return OutsideLock(run)


@router.post("/voice/ai/forget")
@render_outside_lock
def voice_forget(form: StrForm, svc: Svc) -> Response | OutsideLock:
    """One of the user's own voices deleted, at Google and here."""

    def run() -> Response:
        try:
            aivoice.forget(svc.state.data_dir, form.get("id", ""))
        except AgentError as err:
            return svc.toast(str(err))
        return _voices(svc, form, said="Voice deleted.")

    return OutsideLock(run)
