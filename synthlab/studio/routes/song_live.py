"""The Song page's live mixer: a section as one source a track.

`studio/songlive.py` says what each answer holds and why; the page's half is
`static/songlive.js`. Read-only: the edits themselves are `routes/song.py`'s
and `routes/mixer.py`'s, and they answer `song-changed`, on which the page
asks for the manifest again and fetches only the sources whose key moved.

Everything here renders (or keys) outside the studio lock, from a snapshot.
"""

from __future__ import annotations

import json
import struct
from typing import Annotated

import numpy as np
from fastapi import Query, Response

from ...core import SR
from .. import song_model as sm
from .. import song_play, songlive
from ..render import live_render
from ..routing import OutsideLock, Svc, render_outside_lock, studio_router

router = studio_router()

Pass = Annotated[int, Query(ge=0, le=4096)]


# what a page asks for that the song no longer holds: an edit came between.
# Nothing, not an error (a 404 is a red line in the browser's console)
GONE = 204


def _found(song: dict, section_id: str, p: int) -> tuple[int, int] | None:
    """(the section's index, its pass), or None when an edit removed it. A
    pass past the section's own count is one of its passes: a song still
    rendering plays its first section round and round (`song_plan(head=)`:
    `HEAD_PASSES`), and a section may have lost a repeat meanwhile."""
    i = sm.section_index(song, section_id)
    if i is None:
        return None
    return i, p % max(1, len(sm.section_timeline(song, song["sections"][i])))


def _json(payload: dict) -> Response:
    return Response(
        json.dumps(payload),
        media_type="application/json",
        headers={"Cache-Control": "no-store"},
    )


@router.get("/song/live/{section_id}.json")
@render_outside_lock
def live_manifest(section_id: str, svc: Svc, p: Pass = 0) -> Response | OutsideLock:
    """Pass `p` of a section as live sources (`songlive.manifest`), at the
    level the song plays at now (`svc.heard_gain`; nothing waits for a
    render)."""
    song, master = svc.song_snapshot()
    if (found := _found(song, section_id, p)) is None:
        return Response(status_code=GONE)
    index, p = found

    def run() -> Response:
        gain = svc.heard_gain(song, master, wait=False)
        return _json(
            songlive.manifest(song, master, index, p, gain, svc.state.data_dir)
        )

    return OutsideLock(run)


@router.get("/song/live/{section_id}/kicks.json")
@render_outside_lock
def live_kicks(section_id: str, svc: Svc, p: Pass = 0) -> Response | OutsideLock:
    """The kicks of one pass of a section, in seconds from its start: what a
    key played over the song ducks on (livefx.js `clock`)."""
    song, _master = svc.song_snapshot()
    if (found := _found(song, section_id, p)) is None:
        return Response(status_code=GONE)
    return OutsideLock(lambda: _json({"hits": songlive.kicks(song, *found)}))


@router.get("/song/live/{section_id}/{track_id}/voice.json")
@render_outside_lock
def live_voice(
    section_id: str, track_id: str, svc: Svc, p: Pass = 0
) -> Response | OutsideLock:
    """One synth lane of a pass for the live voice (`songlive.voice`)."""
    song, _master = svc.song_snapshot()
    if (found := _found(song, section_id, p)) is None:
        return Response(status_code=GONE)
    index, p = found
    return OutsideLock(lambda: _json(songlive.voice(song, index, p, track_id)))


@router.get("/song/live/{section_id}/{track_id}.wav")
@render_outside_lock
def live_track_wav(
    section_id: str, track_id: str, svc: Svc, k: str = "", p: Pass = 0
) -> Response | OutsideLock:
    """One track's source for a pass (`songlive.track_audio`), 32-bit float:
    a stem may pass full scale before the master. `k` is the manifest's key;
    a song that has moved on since (an edit while this was on its way: every
    few notes drawn) answers 204, never another edit's audio under this one's
    name; the page asks for the pass again. Not an error, so not a 409: the
    browser's console lists those in red."""
    song, _master = svc.song_snapshot()
    if (found := _found(song, section_id, p)) is None:
        return Response(status_code=GONE)
    index, p = found
    root = svc.state.data_dir

    def run() -> Response:
        song_play.check_length(song)
        bare, _ref = songlive.song_of(song)
        parts = songlive.parts_of(bare, index, p)
        key = songlive.track_keys(bare, index, p, parts, root).get(track_id)
        if key is None or (k and k != key):
            return Response(status_code=GONE)
        with live_render():
            audio = songlive.track_audio(
                bare, index, p, track_id, stems=svc.stems, clip_root=root
            )
        return Response(
            _float_wav(audio),
            media_type="audio/wav",
            headers={"Cache-Control": "no-store"},
        )

    return OutsideLock(run)


def _float_wav(x: np.ndarray) -> bytes:
    data = np.ascontiguousarray(x, dtype="<f4").tobytes()
    fmt = struct.pack("<HHIIHH", 3, 2, SR, SR * 8, 8, 32)
    body = b"WAVEfmt " + struct.pack("<I", len(fmt)) + fmt
    body += b"data" + struct.pack("<I", len(data)) + data
    return b"RIFF" + struct.pack("<I", len(body)) + body
