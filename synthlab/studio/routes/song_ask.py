"""The Song page's chat bar: `POST /song/ask`, plain words to a part on the
timeline (`songask`: what the words mean, and Gemini when a key is set)."""

from __future__ import annotations

import random

from fastapi import Request, Response

from .. import gemini, limits, songask
from .. import song_model as sm
from ..agent.client import AgentError
from ..agent.service import clean_message
from ..routing import OutsideLock, StrForm, Svc, render_outside_lock, studio_router
from .songedit import commit_song, edit_answer

router = studio_router()


@router.post("/song/ask")
@render_outside_lock
def song_ask(request: Request, form: StrForm, svc: Svc) -> Response | OutsideLock:
    """`ask_song`, by its own address."""
    return ask_song(form, svc)


def _about(song: dict, sid: str, tid: str) -> str:
    """What was selected when it was asked, in words: "Drop 1 · Bass"."""
    i, j = sm.section_index(song, sid), sm.track_index(song, tid)
    names = [song["sections"][i]["name"]] if i is not None else []
    names += [song["tracks"][j]["name"]] if j is not None else []
    return " · ".join(names) or "Whole song"


def ask_song(form: dict, svc: Svc) -> Response | OutsideLock:
    """Do what `q` asks, with `section_id` and `track_id` (what is selected
    on the page) as "here" and "it". Words the studio is sure of are done at
    once, with nothing sent anywhere; the rest go to Gemini when a key is set
    (outside the lock), and are done as well as the words alone allow when
    none is, or it cannot be reached. A track's own sound is the sound
    agent's, as on Synths (`AgentService.design`), on a draft the song takes
    with the rest. One undo step, "ask: …", which plays.

    `again=1`: another go — the last ask of these words is taken back first, if
    its own step is still the newest, and the same words are done with another
    seed. Answers `song-asked`: {said: [a sentence an action], reply, by:
    "studio" | "gemini", note, again}, and is a turn of the Assistant's chat
    (`AgentService.log_song`)."""
    s = svc.state
    q = " ".join(form.get("q", "").split())[: songask.MAX_WORDS]
    if not q:
        return svc.toast("Say what to add and where: “a rolling bass under Drop 1”.")
    sid, tid = form.get("section_id", ""), form.get("track_id", "")
    seed = random.randrange(limits.SEED_MODULO)
    again = form.get("again") == "1"
    plan = songask.read(q, s.song, sid, tid)
    config = gemini.load_config()
    why_not = gemini.available(config)
    label = f"ask: {q}"[:40]
    about = _about(s.song, sid, tid)
    here = (
        [sid]
        if sm.section_index(s.song, sid) is not None
        else [x["id"] for x in s.song["sections"]]
    )

    def takes_back() -> bool:
        last = svc.agent.song_turn(s) if again else None
        return last is not None and last.request == clean_message(q)

    def commit(
        actions: list[dict],
        reply: str,
        by: str,
        note: str = "",
        used: dict | None = None,
    ) -> Response:
        """Under the lock. `used`: the tokens and dollars it took."""
        took_back = takes_back()
        if took_back:
            s.song_undo()
        was = s.song_undo_stamp()
        done: dict = {}

        def change(song):
            if not actions and plan.missing:
                raise sm.SongError(f"There is no {plan.missing} in this song.")
            done["said"], done["heard"] = songask.apply(song, actions, seed, here)

        def then():
            out: dict = {
                "song-asked": {
                    "said": done["said"],
                    "reply": reply,
                    "by": by,
                    "note": note,
                    "q": q,
                }
            }
            if done["heard"]:
                out["song-autoplay"] = done["heard"]
            return out

        resp = commit_song(svc, change, label=label, then=then)
        if resp.status_code < 400:
            said = {"said": done["said"], "reply": reply, "by": by, "note": note}
            said |= used or {}
            step = s.song_undo_stamp()
            svc.agent.log_song(q, about, said, step if step is not was else None)
        if took_back and resp.status_code >= 400:
            s.song_redo()  # nothing came of it: the last one stands
        return resp

    if plan.missing:
        plan.actions = []
    for_agent = bool(plan.sound) and not plan.missing
    if why_not is not None or (plan.sure and not for_agent):
        note = ""
        if (for_agent or not plan.sure) and plan.actions:
            note = f"Read without Gemini ({why_not}): check it is what you meant."
        elif for_agent:
            return svc.toast(f"Changing a sound like that needs Gemini: {why_not}.")
        return commit(plan.actions, "", "studio", note)
    brief = songask.brief(s.song, q, sid, tid)
    # another go starts from the sound as it was before the last one
    start = (s.song_before() if takes_back() else None) or s.song

    def sounds(got: dict) -> None:
        """Outside the lock: the sound agent's half of it, done first (a tone
        or a level of the same request goes on top)."""
        got["actions"].sort(key=lambda a: a.get("op") != "sound")
        for a, track, words in songask.sounds_asked(start, got["actions"], q):
            turn, made = svc.agent.design(svc, track, words)
            got["tokens"] += turn.tokens
            if turn.tokens:
                costs = (got["cost"], turn.cost_usd)
                got["cost"] = None if None in costs else sum(costs)
            if turn.changes:
                a["made"] = made
                a["said"] = turn.reply or "; ".join(turn.changes) + "."
                if turn.error:
                    a["said"] += f" It stopped there: {turn.error}."
            else:
                a["error"] = (turn.error or turn.reply).rstrip(".")

    def run() -> Response:
        if for_agent:
            action = {"op": "sound", "track": plan.sound, "sound": q}
            got = {"actions": [action], "reply": "", "tokens": 0, "cost": 0.0}
            sounds(got)
            used = {"tokens": got["tokens"], "cost": got["cost"]}
            with s.lock:
                if plan.actions and "made" not in action:
                    note = f"{action['error']}. Only what the words alone can do."
                    return commit(plan.actions, "", "studio", note, used)
                return commit(got["actions"], "", "gemini", "", used)
        try:
            got = songask.ask(brief, config=config)
        except AgentError as err:
            with s.lock:
                if not plan.actions:
                    return svc.toast(str(err))
                return commit(plan.actions, "", "studio", f"{err} Read without it.")
        sounds(got)
        used = {"tokens": got["tokens"], "cost": got["cost"]}
        with s.lock:
            if not got["actions"]:  # a question, answered
                said = {"said": [], "reply": got["reply"], "by": "gemini", "q": q}
                svc.agent.log_song(q, about, said | used)
                return _just_said(said | {"note": ""})
            return commit(got["actions"], got["reply"], "gemini", "", used)

    return OutsideLock(run)


def _just_said(said: dict) -> Response:
    return edit_answer({"song-asked": said})
