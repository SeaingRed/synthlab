"""The Assistant (fragments/assistant.html): a request, what to do with
what came of it, and the chats. On Synths a request is a turn of the sound
agent; on the Song page it is an ask for a part (`song_ask`).

`/fragment/agent/turn` is `@render_outside_lock`: its handler runs under
the studio lock only to validate and snapshot (`AgentService.begin`), and
the Gemini calls happen after the lock is released — a 10 s model answer
must never stall /health, a slider or a key. Each round of tool calls
re-takes the lock to apply and render. Every answer is the whole page (the
panels, layer strip, FX racks and the chat all moved) or a toast.

An answer is made for the page that asked. Whoever asked may be on another by
the time it lands, and only the browser knows: static/assistant.js then drops
it and asks for the chat (`GET /fragment/agent/log`) and its own page again.
"""

from __future__ import annotations

from fastapi import Request, Response
from fastapi.responses import HTMLResponse

from ..routing import OutsideLock, StrForm, Svc, render_outside_lock, studio_router
from .song import song_undo
from .song_ask import ask_song
from .songedit import edit_answer
from .views import fragment_undo

router = studio_router()


@router.post("/fragment/agent/turn")
@render_outside_lock
def agent_turn(request: Request, form: StrForm, svc: Svc) -> Response:
    """One box for both pages. It swaps nothing by itself: a part on the Song
    page brings the regions it moved, a change to the sound the whole page."""
    if svc.view_of(request) == "song":
        return ask_song(form | {"q": form.get("message", "")}, svc)
    started = svc.agent.begin(svc, request, form.get("message", ""))
    if isinstance(started, Response):
        return started

    def whole_page() -> Response:
        resp = started()
        if resp.status_code == 200:
            resp.headers["HX-Retarget"] = "body"
            resp.headers["HX-Reswap"] = "innerMorph"
        return resp

    return OutsideLock(whole_page)


@router.get("/fragment/agent/log")
def agent_log(request: Request, svc: Svc) -> Response:
    """The chat as the page asking shows it, out of band: for an answer that
    came back to another page than it was asked on."""
    return HTMLResponse(svc.oob_regions(request, "assistant-log"))


@router.post("/fragment/agent/undo")
def agent_undo(request: Request, form: StrForm, svc: Svc) -> Response:
    """Undo turn: the sound's undo on Synths, the song's on the Song page,
    while the turn's step is the newest there (`turn`, the one whose button
    was pressed: a second press must not take back the turn before it)."""
    if svc.view_of(request) == "song":
        turn = svc.agent.song_turn(svc.state)
        if turn is None or form.get("turn", str(turn.id)) != str(turn.id):
            return svc.toast(
                "The song has been edited since: Ctrl+Z goes back a step at a time."
            )
        return song_undo(request, svc)
    _, err = svc.agent.standing(svc.state, form.get("turn", ""))
    return svc.toast(err) if err else fragment_undo(request, svc)


@router.post("/fragment/agent/ab")
def agent_ab(request: Request, form: StrForm, svc: Svc) -> Response:
    """Store as A/B: before the newest turn in A, after it in B."""
    err = svc.agent.store_ab(svc, form.get("turn", ""))
    return svc.toast(err) if err else svc.full_page_with_preview(request)


@router.post("/fragment/agent/budget")
def agent_budget(request: Request, svc: Svc) -> Response:
    """New budget: tokens, turns and the money estimate back to zero (the
    log stays). The budget persists across restarts, so this is the one
    way to start another."""
    svc.agent.new_budget()
    return edit_answer()


@router.post("/fragment/agent/apply")
def agent_apply(request: Request, form: StrForm, svc: Svc) -> Response:
    """Apply to layer N / a new layer: the result moves onto that layer and
    the edited one goes back to how the turn found it."""
    err = svc.agent.apply_to_layer(svc, form.get("target", "new"), form.get("turn", ""))
    return svc.toast(err) if err else svc.full_page_with_preview(request)


@router.post("/fragment/agent/new")
def agent_new(svc: Svc) -> Response:
    """New chat: an empty panel; the one there joins the past chats."""
    svc.agent.new_chat()
    return edit_answer()


@router.post("/fragment/agent/chat")
def agent_chat(form: StrForm, svc: Svc) -> Response:
    """A past chat back on the panel, to read or go on with."""
    err = svc.agent.open_chat(form.get("chat", ""))
    return svc.toast(err) if err else edit_answer()
