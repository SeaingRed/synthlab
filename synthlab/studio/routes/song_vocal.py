"""An audio track's takes as a pile (`takestack`) and the words sung on them
(`lyrics`): the Song page's vocal tools."""

from __future__ import annotations

import math
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from fastapi import HTTPException, Request, Response
from fastapi.responses import HTMLResponse

from ...core import SR
from .. import aivoice, clips, events, lyrics, takecoach, takestack, voice
from .. import song_model as sm
from ..agent.client import AgentError
from ..clips import clip_safe
from ..routing import OutsideLock, StrForm, Svc, render_outside_lock, studio_router
from ..service.songpage import take_bars
from ..words import plural
from .songedit import commit_song, edit_answer

router = studio_router()

MAX_HEARD = 96  # takes one press sends to Gemini


def clip_lengths(svc, song: dict, *more: str) -> dict[str, float]:
    """{clip: seconds} of every take the song places or stacks."""
    names = set(more)
    for sec in song["sections"]:
        names |= {a["clip"] for a in sec["audio"]}
        for stack in (sec.get("stacks") or {}).values():
            names |= {e["clip"] for e in stack}
    return {n: clips.seconds(svc.state.data_dir, n) for n in names}


def _beat(form: dict, key: str) -> float:
    try:
        v = float(form.get(key, ""))
    except ValueError:
        v = math.nan
    if not math.isfinite(v):
        raise sm.SongError("That is not a place in the section.")
    return v


@router.post("/song/take/stack")
def song_take_stack(request: Request, form: StrForm, svc: Svc) -> Response:
    """Choose what is heard of the takes stacked on `track_id` in
    `section_id`. `op`:

    - `pick`: the take `clip` from beat `from` to beat `to` of the section
      (0-based, `to` not included; left out: all of it), the others where
      they were;
    - `silence`: none of them there;
    - `discard`: `clip` off the pile (it stays in the clip store);
    - `flatten`: keep what is heard, clear the pile.

    One undo step each; picks that follow each other on one track are one."""
    op = form.get("op", "")
    if op not in ("pick", "silence", "discard", "flatten"):
        return Response(status_code=422)
    sid, tid, clip = (form.get(k, "") for k in ("section_id", "track_id", "clip"))
    lengths = clip_lengths(svc, svc.state.song)
    said: dict = {}

    def change(song):
        sec = sm._section(song, sid)
        end = sec["bars"] * sm.section_clock(song, sec).bar_beats
        if op == "flatten":
            n = takestack.flatten(song, sid, tid)
            said["text"] = f"Kept what is heard: {plural(n, 'take')} off the pile."
        elif op == "discard":
            takestack.discard(song, sid, tid, clip, lengths)
            said["text"] = f"{clip} is off the pile. It is still in Clips."
        else:
            lo = _beat(form, "from") if form.get("from") else 0.0
            hi = _beat(form, "to") if form.get("to") else end
            if op == "pick":
                takestack.pick(song, sid, tid, clip, lo, hi, lengths)
            else:
                takestack.silence(song, sid, tid, lo, hi, lengths)

    def then():
        return {"studio-toast": {"message": said["text"]}} if said else None

    key = f"comp:{sid}:{tid}" if op in ("pick", "silence") else None
    return commit_song(svc, change, label=f"{op} take", key=key, then=then)


# --- the words ------------------------------------------------------------------------


def _save(svc, clip: str, words: list[list]) -> None:
    meta = clips.read_meta(svc.state.data_dir, clip) or {}
    meta.pop("words", None)
    clips.write_meta(
        svc.state.data_dir, clip, meta | ({"words": words} if words else {})
    )
    svc.suppress("clip-library")  # its rows say nothing of a clip's words


@router.get("/fragment/song/take/menu")
def take_menu(
    svc: Svc,
    section_id: str = "",
    track_id: str = "",
    clip: str = "",
    at_bar: int = 0,
    skip: float | None = None,
) -> Response:
    """One placed take's menu, fetched as it opens: written into the page, a
    song's 124 were a quarter of it and 100 ms of every edit's answer."""
    song = svc.state.song
    i = sm.section_index(song, section_id)
    track = next((t for t in song["tracks"] if t["id"] == track_id), None)
    if i is None or track is None:
        raise HTTPException(404)
    sec = song["sections"][i]
    try:
        a = sec["audio"][sm._take_at(sec, track_id, clip, at_bar, skip)]
    except sm.SongError:
        raise HTTPException(404) from None
    at = {
        "section_id": section_id,
        "track_id": track_id,
        "clip": a["clip"],
        "at_bar": str(a["at_bar"]),
    }
    piece = bool(a.get("span") or a.get("skip"))
    if piece:
        at["skip"] = str(a.get("skip") or 0)
    # how many times it can go round before its section ends
    fit = a.get("fit")
    once = take_bars(svc.state.data_dir, song)[a["clip"]] * (
        fit / song["bpm"] if fit else 1
    )
    turn = a.get("turn") or max(math.ceil(round(once, 6)), 1)
    beats = sm.section_clock(song, sec).bar_beats
    room = sec["bars"] - a["at_bar"] - (a.get("beat") or 0) / beats
    x = {
        "clip": a["clip"],
        "section": sec["name"],
        "bars": sec["bars"],
        "bar": a["at_bar"] + 1,
        "beat": round((a.get("beat") or 0) + 1, 3),
        "gain": a["gain"],
        "piece": piece,
        "turns": a.get("turns") or 1,
        "most": max(int(room // turn), 1),
        "fit": fit,
    }
    meta = clips.read_meta(svc.state.data_dir, a["clip"]) or {}
    html = svc.templates.get_template("fragments/take_menu.html").render(
        at=at,
        x=x,
        track=track["name"],
        said=lyrics.text_of(lyrics.clean(meta.get("words"))),
        gemini=takecoach.available() is None,
    )
    return HTMLResponse(html)


@router.post("/song/take/{clip}/words")
def take_words(request: Request, clip: str, form: StrForm, svc: Svc) -> Response:
    """The words of a vocal clip, as typed (`text`, a line a line): put on
    its singing (`lyrics.align`) and kept with the clip. Words that were
    there keep their times. Empty: no words."""
    clip = clip_safe(clip)
    loaded = clips.load_clip(svc.state.data_dir, clip)
    if loaded is None:
        return svc.toast("No such take.")
    audio, sr = loaded
    text = form.get("text", "")
    was = lyrics.clean((clips.read_meta(svc.state.data_dir, clip) or {}).get("words"))
    words = []
    if text.strip():
        length = len(audio) / sr
        words = lyrics.align(text, lyrics.spans_of(audio, sr), length, was)
    _save(svc, clip, words)
    said = f"{plural(len(words), 'word')} on {clip}." if words else "Words cleared."
    return edit_answer({"studio-toast": {"message": said}})


@router.post("/song/take/{clip}/hear")
@render_outside_lock
def take_hear(request: Request, clip: str, svc: Svc) -> Response | OutsideLock:
    """Gemini writes down what is sung on a clip (its audio is sent) and the
    words are put on the singing, in place of any it had."""
    clip = clip_safe(clip)
    config = takecoach.load_config()
    if why := takecoach.available(config):
        return svc.toast(f"Gemini can't listen: {why}. You can type the words.")
    loaded = clips.load_clip(svc.state.data_dir, clip)
    if loaded is None:
        return svc.toast("No such take.")

    def run() -> Response:
        try:
            words = lyrics.hear(*loaded, config=config)
        except AgentError as err:
            return svc.toast(str(err))
        if not words:
            return svc.toast(f"Gemini heard no words on {clip}.")
        with svc.state.lock:
            if (
                clips.read_meta(svc.state.data_dir, clip) is None
                and not (clips.clip_dir(svc.state.data_dir) / f"{clip}.wav").exists()
            ):
                return svc.toast("That take is gone.")
            _save(svc, clip, words)
        said = f"{plural(len(words), 'word')} on {clip}: check them."
        return edit_answer({"studio-toast": {"message": said}})

    return OutsideLock(run)


@router.post("/song/track/{track_id}/hear")
@render_outside_lock
def track_hear(request: Request, track_id: str, svc: Svc) -> Response | OutsideLock:
    """Gemini writes down the words of every take of an audio track that has
    none yet (each clip's audio is sent), a few at a time. What one take
    fails at leaves the others' words."""
    config = takecoach.load_config()
    if why := takecoach.available(config):
        return svc.toast(f"Gemini can't listen: {why}. You can type the words.")
    root = svc.state.data_dir
    names: dict[str, None] = {}
    for sec in svc.state.song["sections"]:
        rows = [a for a in sec["audio"] if a["track_id"] == track_id]
        for a in rows + (sec.get("stacks") or {}).get(track_id, []):
            if not (clips.read_meta(root, a["clip"]) or {}).get("words"):
                names[a["clip"]] = None
    if not names:
        return svc.toast("Every take here has its words already.")
    todo = list(names)[:MAX_HEARD]

    def one(clip: str) -> int | AgentError:
        loaded = clips.load_clip(root, clip)
        if loaded is None:
            return 0
        try:
            words = lyrics.hear(*loaded, config=config)
        except AgentError as err:
            return err
        with svc.state.lock:
            if words and (clips.clip_dir(root) / f"{clip}.wav").exists():
                _save(svc, clip, words)
        return len(words)

    def run() -> Response:
        with ThreadPoolExecutor(max_workers=4) as pool:
            got = list(pool.map(one, todo))
        wrong = [x for x in got if isinstance(x, AgentError)]
        sung = [x for x in got if not isinstance(x, AgentError) and x]
        if not sung:
            return svc.toast(str(wrong[0]) if wrong else "Gemini heard no words here.")
        said = (
            f"{plural(sum(sung), 'word')} on {plural(len(sung), 'take')}: check them."
        )
        if wrong:
            said += f" {plural(len(wrong), 'take')} failed: {wrong[0]}"
        if len(names) > len(todo):
            said += f" {len(names) - len(todo)} left: press it again."
        return edit_answer({"studio-toast": {"message": said}})

    return OutsideLock(run)


# --- a take's ends, and its words sung again ------------------------------------------


def _placed(song: dict, form: dict) -> tuple[dict, dict]:
    """(section, take) as the page names one: section_id, track_id, clip,
    at_bar and, for a piece of a take, skip."""
    sec = sm._section(song, form.get("section_id", ""))
    try:
        bar, skip = int(form.get("at_bar", "")), form.get("skip")
        skip = float(skip) if skip else None
    except ValueError:
        raise sm.SongError("That take is no longer there.") from None
    at = sm._take_at(sec, form.get("track_id", ""), form.get("clip", ""), bar, skip)
    return sec, sec["audio"][at]


def _follow(svc, form: dict, take: dict) -> None:
    """The inspector stays on a take whose name on the page just changed."""
    at = svc.state.song_drawer or {}
    want = at.get("take")
    if (at.get("section_id"), at.get("track_id")) != (
        form.get("section_id"),
        form.get("track_id"),
    ) or (want and want[0] != form.get("clip")):
        return
    piece = take.get("skip") or take.get("span")
    skip = str(take.get("skip") or 0) if piece else ""
    svc.state.song_drawer = at | {"take": [take["clip"], str(take["at_bar"]), skip]}


QUIET = 0.02  # of a clip's peak: under it, before and after the voice, is silence
BREATH = 0.06  # s kept round it


def _voiced(audio, sr: int) -> tuple[float, float]:
    """From where to where (seconds) a clip is more than silence."""
    x = np.abs(audio).max(axis=1) if audio.ndim == 2 else np.abs(audio)
    loud = np.flatnonzero(x > QUIET * x.max()) if len(x) else ()
    if not len(loud) or x.max() < 1e-4:
        raise sm.SongError("There is only silence on this take.")
    return max(0.0, loud[0] / sr - BREATH), (loud[-1] + 1) / sr + BREATH


@router.post("/song/take/trim")
def take_trim(request: Request, form: StrForm, svc: Svc) -> Response:
    """Where a placed take starts and stops in its clip: `from` and `to`,
    beats of the clip (`to` left out: its end). What still plays stays where
    it was. `op=silence`: the quiet at both ends off; `op=whole`: all of it
    again. The clip itself is never cut. Drags that follow each other on one
    take are one undo step."""
    op, clip = form.get("op") or "set", clip_safe(form.get("clip", ""))
    if op not in ("set", "silence", "whole"):
        return Response(status_code=422)
    root, got = svc.state.data_dir, {}

    def change(song):
        sec, take = _placed(song, form)
        clock = sm.section_clock(song, sec)
        pace = (take.get("fit") or clock.bpm) / 60.0  # beats a second of the clip
        own = clips.seconds(root, clip) * pace
        lo, hi = 0.0, None
        if op == "silence":
            loaded = clips.load_clip(root, clip)
            if loaded is None:
                raise sm.SongError("No such take.")
            lo, hi = (t * pace for t in _voiced(*loaded))
        elif op == "set":
            lo = _beat(form, "from")
            hi = _beat(form, "to") if form.get("to") else None
        end = sec["bars"] * clock.bar_beats
        takestack.trim(take, lo, hi, own, clock.bar_beats, end)
        left = min(hi or own, own) - (take.get("skip") or 0.0)
        got.update(take=dict(take), secs=left / pace)

    def then():
        _follow(svc, form, got["take"])
        said = {
            "silence": f"The silence is off {clip}: {got['secs']:.2f} s left.",
            "whole": f"All of {clip} plays again.",
        }.get(op, f"{clip} plays {got['secs']:.2f} s.")
        return {"studio-toast": {"message": said}}

    return commit_song(svc, change, label="trim take", then=then)


def _track_words(svc, track_id: str, but: str) -> list[str]:
    """The words of the other takes of a track, in the song's order."""
    out: dict[str, None] = {}
    for sec in svc.state.song["sections"]:
        for a in sec["audio"]:
            if a["track_id"] == track_id and a["clip"] != but:
                meta = clips.read_meta(svc.state.data_dir, a["clip"]) or {}
                if said := lyrics.text_of(lyrics.clean(meta.get("words"))):
                    out[said] = None
    return list(out)


@router.post("/song/take/{clip}/rewrite")
@render_outside_lock
def take_rewrite(
    request: Request, clip: str, form: StrForm, svc: Svc
) -> Response | OutsideLock:
    """Gemini writes other words for a clip: `text` (what is in the box)
    changed as `how` says. Nothing is kept: they go into the box
    (`take-words`), to be sung or saved from there."""
    clip = clip_safe(clip)
    config = takecoach.load_config()
    if why := takecoach.available(config):
        return svc.toast(f"Gemini can't write: {why}. You can type the words.")
    text, how = form.get("text", "")[: aivoice.MAX_TEXT], form.get("how", "")[:300]
    if not text.strip() and not how.strip():
        return svc.toast("Say what the words should be about first.")
    seconds = clips.seconds(svc.state.data_dir, clip)
    others = _track_words(svc, form.get("track_id", ""), clip)

    def run() -> Response:
        try:
            new = lyrics.rewrite(text, how, seconds, others, config=config)
        except AgentError as err:
            return svc.toast(str(err))
        return edit_answer({"take-words": {"text": new}})

    return OutsideLock(run)


@router.post("/song/take/sing")
@render_outside_lock
def take_sing(request: Request, form: StrForm, svc: Svc) -> Response | OutsideLock:
    """The words in the box said or sung by Google (`aivoice`: they and the
    style are sent, no audio) as a new clip that takes this take's place: it
    starts where that was heard to, at its level, through its effects. `fit`:
    as long as what it takes over from, within reason. The old clip stays in
    the clip store, and one undo puts it back."""
    s = svc.state
    was = voice.read_lab(s.data_dir)["ai"]
    keys = ("mode", "text", "style", "voice", "singer")
    ask = aivoice.clean({k: form[k] for k in keys if k in form}, was) | {"voice_b": ""}
    # how, not what: the Voice page's own words stay
    voice.write_lab(s.data_dir, ai=was | {k: ask[k] for k in keys if k != "text"})
    if not ask["text"].strip():
        return svc.toast("Write the words first.")
    config = takecoach.load_config()
    if why := takecoach.available(config):
        return svc.toast(f"Google can't be asked: {why}.")
    song = s.song
    try:
        sec, take = _placed(song, form)
    except sm.SongError as err:
        return svc.toast(str(err))
    if take.get("turn"):
        return svc.toast("A loop goes round: its words can't be sung again.")
    old, bpm = take["clip"], sm.section_clock(song, sec).bpm
    lengths = {old: clips.seconds(s.data_dir, old)}
    seconds = takestack.beats(take, lengths, bpm) * 60.0 / bpm
    key = f"{song['root'].rstrip('0123456789')} {song['scale_name'].replace('_', ' ')}"
    sung = ask["mode"] == "sing"

    def run() -> Response:
        try:
            with events.Task(svc.events, "Singing" if sung else "Speaking", 1) as task:
                if sung:
                    x, words = aivoice.sing(ask, key, bpm, config=config)
                else:
                    x, words = aivoice.say(ask, config=config)
                if form.get("fit") == "1":
                    x, words = aivoice.fitted(x, words, seconds)
                task.step()
        except AgentError as err:
            return svc.toast(str(err))
        with s.lock:
            name, got = clips.free_clip_name(s.data_dir, old), {}
            meta = {"source": "voice take"} | ({"words": words} if words else {})
            clips.save_clip(s.data_dir, name, x, meta=meta)

            def change(song):
                sec, take = _placed(song, form)
                take["clip"] = name
                for k in ("skip", "span", "fit"):
                    take.pop(k, None)
                stack = (sec.get("stacks") or {}).get(take["track_id"])
                if stack:
                    stack.append(takestack._entry(take))
                got["take"] = dict(take)

            def then():
                _follow(svc, form, got["take"])
                said = f"{name}: {len(x) / SR:.1f} s, in place of {old}."
                return {
                    "studio-toast": {"message": f"{said} Ctrl+Z puts it back."},
                    "take-sung": {},
                }

            resp = commit_song(svc, change, label="new vocal", then=then)
            if resp.status_code >= 400:
                clips.delete_clip(s.data_dir, name)  # nothing refers to it
            return resp

    return OutsideLock(run)
