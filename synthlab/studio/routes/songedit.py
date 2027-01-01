"""The song edit, as a route makes one.

Every route that edits the song, on the Song page or off it (the lab, the
looper, the launcher, the mixer, a take sent over), goes through
`commit_song(svc, change, label=...)`: `change` runs on a copy, and the edit
lands whole or not at all. Landing is one thing, whoever made the edit:

- the song it replaced goes to the recovery versions (`versions.checkpoint`);
- it is saved, and the level the song plays at is carried over;
- it is answered with `HX-Trigger: song-changed`, naming the sections whose
  renders moved (the regions it moved are added by the route wrapper).

An edit the state makes by itself ("Add loop to song") is already in when the
route hears of it: `edit_landed(svc, old)` does the rest. An undo or a redo is
`song_moved`. Beside them, what a form names in the song (`the_section`,
`posted_int`, ...): each answers, or raises the `SongError` that becomes a
toast.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable, Iterable

from fastapi import Response
from fastapi.responses import HTMLResponse

from .. import limits, versions
from .. import song_model as sm
from ..service import StudioService
from ..state.song import Said

log = logging.getLogger("synthlab.studio")


def clean_title(raw) -> str:
    """A section / track / pattern name from a form: whitespace (newlines
    included) collapsed, capped. Markup is left as typed; templates
    autoescape it."""
    return " ".join(str(raw).split())[: limits.MAX_TITLE_CHARS]


def posted_name(form: dict, what: str) -> str:
    name = clean_title(form.get("name", ""))
    if not name:
        raise sm.SongError(f"Give the {what} a name.")
    return name


def posted_int(form: dict, key: str, what: str) -> int:
    """A whole number from a form field, or a SongError (a toast)."""
    try:
        return int(str(form.get(key, "")).strip())
    except ValueError:
        raise sm.SongError(f"{what} must be a whole number.") from None


def the_section(song: dict, section_id) -> dict:
    i = sm.section_index(song, section_id)
    if i is None:
        raise sm.SongError("No such section.")
    return song["sections"][i]


def the_track(song: dict, track_id) -> dict:
    i = sm.track_index(song, track_id)
    if i is None:
        raise sm.SongError("No such track.")
    return song["tracks"][i]


def the_pattern(song: dict, pattern_id) -> dict:
    p = song["patterns"].get(pattern_id)
    if p is None:
        raise sm.SongError("No such pattern.")
    return p


def listed(names: Iterable[str]) -> str:
    names = list(dict.fromkeys(names))
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + f" and {names[-1]}"


def _idents(svc: StudioService, song: dict) -> dict[str, tuple]:
    """{section id: (head ident, loop ident)}: what each section's two WAVs
    depend on before the song gain, computed without rendering."""
    entry = svc._song_idents(song, svc.state.fx_master)
    rows = zip(song["sections"], entry["passes"], strict=True)
    return {
        # under long audio, every pass's ident (`each`)
        sec["id"]: (head[0], loop[0], *(one[0] for one in entry["each"].get(i, ())))
        for i, (sec, (head, loop)) in enumerate(rows)
    }


def _changed_ids(svc: StudioService, old: dict, new: dict) -> list[str]:
    """The sections whose audio (before gain) an edit changed, in song
    order. Best-effort: an edit is already committed and saved when this
    runs, so a failure is logged and answers [] rather than a 500."""
    try:
        before, after = _idents(svc, old), _idents(svc, new)
    except Exception:  # noqa: BLE001 - never fail a committed edit
        log.warning("song-changed: idents unavailable", exc_info=True)
        return []
    return [i for i in after if before.get(i) != after[i]]


def heard_in(song: dict, track_id: str) -> list[str] | None:
    """The sections whose audio a move of a track's own level or pan changes:
    those it plays in, and each one after, whose head its ring folds into.
    What `_changed_ids` answers, without naming every render of both songs
    (0.1 s and more of each post of a fader's drag, with the studio locked).
    None, to be worked out in full: no such track, or one that is silent."""
    track = next((t for t in song["tracks"] if t["id"] == track_id), None)
    if track is None or not sm.audible(song, track):
        return None
    secs = song["sections"]
    everywhere = any(x["track_id"] == track_id for x in song.get("long") or ())
    plays = [
        everywhere
        or bool(sec["cells"].get(track_id))
        or any(a["track_id"] == track_id for a in sec["audio"])
        for sec in secs
    ]
    return [sec["id"] for i, sec in enumerate(secs) if plays[i] or (i and plays[i - 1])]


def _grown(old: dict, new: dict) -> str | None:
    """A toast for the sections an edit lengthened to fit a pattern."""
    was = {sec["id"]: sec["bars"] for sec in old["sections"]}
    grew = [
        f"{sec['name']} grew to {sec['bars']} bars"
        for sec in new["sections"]
        if sec["id"] in was and sec["bars"] > was[sec["id"]]
    ]
    if not grew:
        return None
    return listed(grew) + " to fit the pattern."


def edit_answer(trigger: dict | None = None) -> HTMLResponse:
    """An edit's answer: no body of its own (the page posts with
    hx-swap="none"); the route wrapper appends the regions it moved."""
    headers = {"HX-Trigger": json.dumps(trigger)} if trigger else {}
    return HTMLResponse("", headers=headers)


def _landed(
    svc: StudioService,
    old: dict,
    *,
    announce: bool = True,
    soon: bool = False,
    extra: dict | None = None,
    at_once: bool = False,
    sections: list[str] | None = None,
) -> HTMLResponse:
    """Answer an edit already committed to `svc.state.song` (`old` is the
    song before it): save it first, then the song-changed trigger
    (render-free, best-effort: `_changed_ids`; `now` when the edit may be
    heard mid-pass, `commit_song`'s `at_once`; `sections` when the route knows
    them without naming every render)."""
    s = svc.state
    new = s.song
    svc.carry_level(old, new)
    s.save_soon() if soon else s.save()
    if sections is not None and old == new:
        sections = []
    trigger: dict = {
        "song-changed": {
            "sections": _changed_ids(svc, old, new) if sections is None else sections
        }
    }
    if at_once:
        trigger["song-changed"]["now"] = True
    if announce and (msg := _grown(old, new)):
        trigger["studio-toast"] = {"message": msg}
    return edit_answer(trigger | (extra or {}))


def commit_song(
    svc: StudioService,
    change: Callable[[dict], None],
    *,
    label: Said = "song edit",
    key: Said = None,
    window: float | None = None,
    announce: bool = True,
    soon: bool = False,
    then: Callable[[], dict | None] | None = None,
    at_once: bool = False,
    sections: list[str] | None = None,
) -> Response:
    """Run `change` on a copy of the song; commit it only if it is whole,
    schema-clean and within the length caps. `then` runs after a commit
    (state beyond the song); a dict it returns joins the HX-Trigger.

    A commit that moved the song is one undo step named `label` ("Undo:
    <label>" on the Song page). `key` names the control when one gesture
    posts many times: commits with the same key within `window` seconds
    (default: the patch ring's `UNDO_COALESCE_S`) are one step. Both may
    be callables, read after `change` ran (a route that only then knows
    what it did). `at_once`: the edit keeps the timing (a sound swap), so
    the drawer's audition may take it mid-pass (`song-changed`'s `now`)."""
    try:
        old = svc.state.edit_song(change, label=label, key=key, window=window)
    except sm.SongError as err:
        return svc.toast(str(err))
    versions.checkpoint(
        svc.state, old, force=isinstance(label, str) and label.startswith("recall ")
    )
    more = then() if then is not None else None
    return _landed(
        svc,
        old,
        announce=announce,
        soon=soon,
        extra=more,
        at_once=at_once,
        sections=sections,
    )


def edit_landed(svc: StudioService, old: dict, *, extra: dict | None = None):
    """Answer an edit the state itself made (`state.loop_into_song`), `old`
    the song before it: what `commit_song` does once its `change` is in."""
    versions.checkpoint(svc.state, old)
    return _landed(svc, old, extra=extra)


def song_moved(svc: StudioService, old: dict, said: str) -> Response:
    """Answer an undo or a redo: the song is another one now. A take whose
    step was undone has no undo of its own left (`state.take_history`
    restores a pattern by id, from a song the ring just rewound past), and
    a drawer whose cell or pattern is gone closes for good. Then like any
    edit: saved, `song-changed`, the regions by their watches."""
    s = svc.state
    undone = set(s.song_undo_state()["undone"])
    s.take_history = [h for h in s.take_history if f"take:{h['take']}" not in undone]
    if svc._song_drawer() is None:
        s.song_drawer = None
    said_it = {"studio-toast": {"message": said}}
    return _landed(svc, old, announce=False, extra=said_it)
