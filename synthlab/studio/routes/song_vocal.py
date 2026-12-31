"""An audio track's takes as a pile (`takestack`) and the words sung on them
(`lyrics`): the Song page's vocal tools."""

from __future__ import annotations

import math
from concurrent.futures import ThreadPoolExecutor

from fastapi import Request, Response

from .. import clips, lyrics, takecoach, takestack
from .. import song_model as sm
from ..agent.client import AgentError
from ..clips import clip_safe
from ..routing import OutsideLock, StrForm, Svc, render_outside_lock, studio_router
from ..words import plural
from .song import _answer, _commit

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
    return _commit(svc, change, label=f"{op} take", key=key, then=then)


# --- the words ------------------------------------------------------------------------


def _save(svc, clip: str, words: list[list]) -> None:
    meta = clips.read_meta(svc.state.data_dir, clip) or {}
    meta.pop("words", None)
    clips.write_meta(
        svc.state.data_dir, clip, meta | ({"words": words} if words else {})
    )
    svc.suppress("clip-library")  # its rows say nothing of a clip's words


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
    return _answer({"studio-toast": {"message": said}})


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
        return _answer({"studio-toast": {"message": said}})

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
        return _answer({"studio-toast": {"message": said}})

    return OutsideLock(run)
