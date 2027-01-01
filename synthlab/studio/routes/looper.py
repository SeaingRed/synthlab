"""The live looper's one route: `POST /looper/song` keeps the set as song
sections (studio/looperset.py; studio docs/song.md, "The looper's set").

The looper itself has no route and no state: it records the key bus in the
page, keeps each loop as a keys take (`POST /take/keys`, so it is in the
Loops list too) and keeps its slots and its log in the page
(`static/looper.js`). Keeping the set is what every Song route is — one
`commit_song`, so ONE undo step ("Undo: keep the looper's set"), the regions by
their watches, a refusal a 422 toast with nothing changed. Each section's
audio of a slot is written to the clip store by its content as it is made
(one section's audio in memory at a time; the length caps read the takes),
before the commit; a refused set deletes the clips it wrote, never one that
was already there. A set longer than a song may be, or past its section
cap, is refused before or while it is tiled (`looperset.plan`).

Hostile input: a log or slots that are not JSON of the right shape, a log
past `looperset.MAX_EVENTS` (refused whole), a slot naming a clip the store
does not hold, a tempo or a length that is not a number — each a 422 toast.
"""

from __future__ import annotations

from fastapi import Request, Response

from .. import clips, limits
from .. import looperset as ls
from .. import meter as _meter
from .. import song_model as sm
from ..routing import StrForm, Svc, studio_router
from .songedit import commit_song

router = studio_router()

MAX_FORM_CHARS = 160 * ls.MAX_EVENTS


def _bpm(form: dict) -> float:
    try:
        bpm = float(str(form.get("bpm", "")))
    except ValueError:
        raise sm.SongError("The set's tempo is not a number.") from None
    lo, hi = limits.BPM_RANGE
    if not lo <= bpm <= hi:
        raise sm.SongError(f"The set's tempo is {lo:g} to {hi:g} bpm.")
    return bpm


@router.post("/looper/song")
def looper_song(request: Request, form: StrForm, svc: Svc) -> Response:
    """Keep the set: `log` (JSON: the slots' play / stop / level / shape /
    fx changes in the set's bars), `slots` (JSON: {letter: {clip, bars}}), `bars` (the
    set's length), `bpm`, `meter` become sections at the end of the song.
    One undo step; the toast counts them."""
    s = svc.state
    made: dict = {"ids": [], "wrote": []}

    def change(song):
        log, slots = str(form.get("log", "")), str(form.get("slots", ""))
        if len(log) + len(slots) > MAX_FORM_CHARS:
            raise sm.SongError(f"A set holds at most {ls.MAX_EVENTS} changes.")
        bars = str(form.get("bars", "")).strip()
        if not (bars.isascii() and bars.isdigit() and len(bars) <= 5):
            raise sm.SongError("The set's length is a whole number of bars.")
        events, held = ls.parse(log, slots, int(bars))
        if not any(e["op"] == "play" for e in events):
            raise sm.SongError("Nothing has played in the set yet.")
        bpm, meter = _bpm(form), _meter.clean(form.get("meter") or _meter.DEFAULT)
        audio, by_name = {}, {}  # each clip read once, however many loops name it
        for key in {e.get("loop", e["slot"]) for e in events if e["op"] == "play"}:
            name = held[key]["clip"]
            if name not in by_name:
                by_name[name] = clips.load_clip(s.data_dir, name)
            if by_name[name] is None:
                raise sm.SongError(f"Slot {key[0]}: “{name}” is not in the clips.")
            audio[key] = by_name[name]

        def keep(name, clip, sr):  # written as made: one section in memory
            if clips.read_meta(s.data_dir, name) is None:
                clips.save_clip(s.data_dir, name, clip, sr=sr)
                made["wrote"].append(name)

        beats = _meter.bar_beats(meter)
        parts = ls.plan(events, held, int(bars), bpm, beats, audio, keep)
        made["ids"] = ls.commit(song, parts, bpm, meter)

    def then():
        n = len(made["ids"])
        say = f"{n} section{'' if n == 1 else 's'} added from the looper's set."
        return {"studio-toast": {"message": say}}

    ok = False
    try:  # a refusal, or anything raised, leaves no clip of ours behind
        r = commit_song(svc, change, label="keep the looper's set", then=then)
        ok = r.status_code == 200
        return r
    finally:
        if not ok:
            for name in made["wrote"]:
                clips.delete_clip(s.data_dir, name)
