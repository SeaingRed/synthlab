"""A live recording: up to 30 s of everything heard, like for like, then
trimmed from either end into a loop.

⏺ 30s (static/liverec.js: the keyboard dock, the Loops deck's Rec ▾) records
the whole mix as raw samples — the loop or the song, both hands, pads, the
live vocal, the looper's loops, the Perform FX — from the press to ■ or
`limits.MAX_LIVE_TAKE_SECONDS`. The cutter (static/livecut.js,
`fragments/live_cutter.html`) makes a loop of it:

- `POST /take/live`: the recording as a keys take (`keytakes`: meta `free`
  and `live`, `line` the seconds to its first bar line when something
  played) with the notes the keys played, if any — both hands' in one
  sidecar, the other hand's by index (`other`), each hand's sound kept.
  `HX-Trigger`'s `live-cut` opens the cutter.
- `GET /fragment/live/cutter?take=&cut=`: the cutter's body; `cut` a clip cut
  from it before, whose place it opens at.
- `POST /take/live/cut`: `a`..`b` (seconds of the recording) as a loop of
  `bars`: its tempo is what makes them whole — **never stretched, never
  rendered again** — its audio a clip of its own (`cut`, held to livecut.js's
  `cut` sample for sample: ▶ plays what is kept), the notes inside it on
  the note grid as played, the other hand's a loop beside it.
"""

from __future__ import annotations

import json
import math
import time
import wave
from urllib.parse import quote

import numpy as np
from fastapi import Request, Response
from fastapi.responses import HTMLResponse

from ...audio import read_pcm16
from .. import keytakes as kt
from .. import limits, loops
from .. import meter as _meter
from ..clips import clip_safe, free_clip_name, load_clip, save_clip
from ..routing import ClipUpload, StrForm, Svc, studio_router
from ..state import StudioState
from ..words import plural
from .clips import kept_as
from .freerec import _free_notes, _take_bpm, _take_meter
from .pattern import with_toast
from .takes import _loop_from_take, _number, _paired, _title

router = studio_router()


def _frames(seconds: float, sr: int) -> int:
    return math.floor(seconds * sr + 0.5)  # JavaScript's Math.round


def cut(audio: np.ndarray, sr: int, a: float, b: float, seam: float) -> np.ndarray:
    """`a`..`b` (seconds) of a recording as a loop: its last `seam` seconds
    fade into what was played just before `a`, so the end runs into the
    start; silence where the recording holds nothing. The start is never
    touched: a loop's first hit keeps its edge. livecut.js's `cut`, line for
    line."""
    lo, n = _frames(a, sr), _frames(b - a, sr)

    def span(at: int, k: int) -> np.ndarray:
        out = np.zeros((k, *audio.shape[1:]))
        first, last = max(at, 0), min(at + k, len(audio))
        if last > first:
            out[first - at : last - at] = audio[first:last]
        return out

    out = span(lo, n)
    x = min(_frames(seam, sr), n // 2)
    if x > 0:
        w = (np.arange(1, x + 1) / x).reshape(-1, *[1] * (audio.ndim - 1))
        out[n - x :] = out[n - x :] * (1 - w) + span(lo - x, x) * w
    return out


@router.post("/take/live")
def take_live(
    request: Request, form: StrForm, upload: ClipUpload, svc: Svc
) -> Response:
    """A live recording into the clip store. No notes is no refusal: it is
    what was heard. A refusal is a 422 toast, nothing written."""
    if upload.data is None:
        return svc.toast("That take is too large." if upload.too_large else "No take.")
    try:
        audio, sr = read_pcm16(upload.data)
    except wave.Error, EOFError, ValueError:
        return svc.toast("Couldn't read that take as a 16-bit WAV.")
    if not limits.MIN_SR <= sr <= limits.MAX_SR or not len(audio):
        return svc.toast(f"Unsupported take ({sr} Hz).")
    s: StudioState = svc.state
    try:
        mine, arp = _free_notes(form.get("notes", ""))
        theirs, arp2 = _free_notes(form.get("notes2", "")) if s.hand_on else ([], [])
    except kt.TakeRefused as err:
        return svc.toast(str(err))
    bpm = _number(form.get("bpm", ""), *limits.BPM_RANGE)
    if bpm is None:
        return svc.toast("A take needs its tempo.")
    a = s.arrangement
    secs = min(len(audio) / sr, limits.MAX_LIVE_TAKE_SECONDS)
    asked = form.get("name", "").strip() or "live"
    name = free_clip_name(s.data_dir, asked)
    meta = {"source": kt.SOURCE, "kept": True, "free": True, "live": True, "beat": True}
    meta |= {"at": round(time.time(), 3), "bpm": round(bpm, 3)}
    meta["bars"] = round(secs * bpm / 60 / _meter.bar_beats(a.meter), 3)
    meta |= {"root": a.root, "scale": a.scale_name}
    if a.meter != _meter.DEFAULT:
        meta["meter"] = a.meter
    line = _number(form.get("line", ""), 0.0, 60.0)
    if line is not None:
        meta["line"] = round(line, 5)
    meta["sound"] = kt.save_sound(s.data_dir, s.sound_payload())
    if theirs:
        with s.other_hand():
            meta["sound2"] = kt.save_sound(s.data_dir, s.sound_payload())
    pairs = [(n, i in arp, False) for i, n in enumerate(mine)]
    pairs += [(n, i in arp2, True) for i, n in enumerate(theirs)]
    pairs.sort(key=lambda p: p[0])
    doc = {
        "notes": [p[0] for p in pairs],
        "arp": [i for i, p in enumerate(pairs) if p[1]],
        "other": [i for i, p in enumerate(pairs) if p[2]],
    }
    kt.write_notes(s.data_dir, name, doc)
    save_clip(
        s.data_dir, name, audio, sr=sr, meta=meta, cap=limits.MAX_LIVE_TAKE_SECONDS
    )
    said = (
        f"Recorded {secs:.1f} s of everything you heard: trim it into a loop "
        "(✂ Cut in the Loops list opens it again)."
    )
    resp = kept_as(HTMLResponse(""), asked, name, said)
    trig = json.loads(resp.headers.get("HX-Trigger") or "{}")
    resp.headers["HX-Trigger"] = json.dumps(trig | {"live-cut": {"take": name}})
    return resp


def _live_take(svc, name: str) -> tuple[str, dict] | Response:
    name = clip_safe(name.strip())
    meta = kt.read_meta(svc.state.data_dir, name) if name else None
    if meta is None or meta.get("live") is not True:
        return svc.toast("That recording is gone.")
    return name, meta


def _seconds_notes(s: StudioState, name: str, meta: dict) -> list[list]:
    """The recording's notes in its own seconds: [start, length, midi,
    velocity, 1 when the other hand played it]."""
    doc, sec = kt.read_notes(s.data_dir, name, meta), 60.0 / _take_bpm(s, meta)
    other = set(doc.get("other") or ())
    return [
        [round(n[0] * sec, 4), round(n[1] * sec, 4), n[2], n[3], int(i in other)]
        for i, n in enumerate(doc["notes"])
    ]


@router.get("/fragment/live/cutter")
def live_cutter(request: Request, svc: Svc) -> Response:
    """The cutter's body for the live recording `take` (livecut.js draws it
    and trims it); `cut`, a clip cut from it, opens it there. Read-only."""
    got = _live_take(svc, request.query_params.get("take", ""))
    if isinstance(got, Response):
        return got
    name, meta = got
    s: StudioState = svc.state
    m, bpm = _take_meter(meta), _take_bpm(s, meta)
    was = kt.read_meta(s.data_dir, clip_safe(request.query_params.get("cut") or "-"))
    at = (was or {}).get("cut") or {}
    known = at.get("of") == name and all(
        kt.meta_number(at.get(k)) for k in ("a", "b", "seam", "bars")
    )
    root, scale = kt.key_of(meta) or (s.arrangement.root, s.arrangement.scale_name)
    line = meta.get("line")
    notes = _seconds_notes(s, name, meta)
    data = {
        "take": name,
        "url": f"/clip/{quote(name)}.wav",
        "notes": notes,
        "bpm": round(bpm, 3),
        "page_bpm": round(s.arrangement.bpm, 3),
        "line": line if kt.meta_number(line) else None,
        "bar_beats": _meter.bar_beats(m),
        "bars": list(loops.GRID_BARS),
        "bpm_range": list(limits.BPM_RANGE),
        "pad": limits.MAX_CUT_PAD_SECONDS,
        "at": {k: at[k] for k in ("a", "b", "seam", "bars")} if known else None,
    }
    html = svc.templates.get_template("fragments/live_cutter.html").render(
        data=data,
        meter=m,
        key=loops.key_short(root, scale),
        seam_max=int(limits.MAX_CUT_SEAM_SECONDS * 1000),
        # the shaper makes a loop of one sound's notes: the edited hand's
        shape=name if any(not n[4] for n in notes) else "",
    )
    return HTMLResponse(html)


def _window(notes: list, a: float, b: float, beat: float) -> tuple[list, list]:
    """Each hand's notes that start in `a`..`b` (seconds), in beats from
    `a`, cut at `b`: (the edited hand's, the other's)."""
    hands: tuple[list, list] = ([], [])
    for t, d, m, v, other in notes:
        if a - 0.02 <= t < b - 0.005:
            start = max(0.0, t - a)
            length = max(0.01, min(t + d, b) - a - start)
            hands[other].append([round(start / beat, 4), round(length / beat, 4), m, v])
    return hands


@router.post("/take/live/cut")
def live_cut(request: Request, form: StrForm, svc: Svc) -> Response:
    """Make loop: `a`..`b` of the recording kept as a loop of `bars` (the
    module docstring). `X-Loop-Name` names it, `X-Clip-Name` its audio."""
    got = _live_take(svc, form.get("take", ""))
    if isinstance(got, Response):
        return got
    take, meta = got
    s: StudioState = svc.state
    held = load_clip(s.data_dir, take)
    if held is None:
        return svc.toast("That recording is gone.")
    audio, sr = held
    secs = len(audio) / sr
    a = _number(form.get("a", ""), 0.0, secs)
    b = _number(form.get("b", ""), 0.0, secs + limits.MAX_CUT_PAD_SECONDS + 0.001)
    seam = _number(form.get("seam", "") or "0", 0.0, limits.MAX_CUT_SEAM_SECONDS)
    bars = _number(form.get("bars", ""), 1, max(loops.GRID_BARS))
    if None in (a, b, seam) or bars not in loops.GRID_BARS or b <= a:
        return svc.toast("A loop needs its start, its end and its bars.")
    bars = int(bars)
    m = _take_meter(meta)
    beats = bars * _meter.bar_beats(m)
    bpm, (lo, hi) = beats * 60.0 / (b - a), limits.BPM_RANGE
    if not lo - 0.01 <= bpm <= hi + 0.01:
        return svc.toast(
            f"{plural(bars, 'bar')} in {b - a:.2f} s is {bpm:.0f} bpm: "
            f"{lo:g}–{hi:g} is what plays. Pick other bars, or move an end."
        )
    bpm = min(hi, max(lo, bpm))
    made_of = cut(audio, sr, a, b, seam)
    if not np.any(np.abs(made_of) > 1e-4):
        return svc.toast("Nothing is heard between those ends.")
    notes, others = _window(_seconds_notes(s, take, meta), a, b, 60.0 / bpm)
    sound, sound2 = (
        kt.sound_payload(s.data_dir, meta.get(k)) for k in ("sound", "sound2")
    )
    if others and not notes:  # the other hand alone: its loop is the loop
        notes, others, sound = others, [], sound2 or sound
    sound = sound or s.sound_payload()
    new = {k: meta[k] for k in ("root", "scale", "meter") if k in meta}
    new |= {"source": kt.SOURCE, "kept": True, "beat": True}
    new |= {"at": round(time.time(), 3), "bpm": round(bpm, 3), "bars": float(bars)}
    new["sound"] = kt.save_sound(s.data_dir, sound)
    new["cut"] = {"of": take, "a": a, "b": b, "seam": seam, "bars": bars}
    asked = time.strftime("keys-%Y%m%d-%H%M%S")  # the clock's: shown as what it is
    name = free_clip_name(s.data_dir, asked)
    kt.write_notes(s.data_dir, name, {"notes": notes})
    save_clip(
        s.data_dir, name, made_of, sr=sr, meta=new, cap=limits.MAX_KEY_TAKE_SECONDS
    )
    resp = HTMLResponse("", headers={"X-Clip-Name": quote(name)})
    try:
        made = _loop_from_take(s, name, new, notes, sound)
    except OSError as err:  # the store is full: the audio stays, as a take
        return with_toast(resp, f"Kept the cut “{name}” — no loop of it: {err}")
    pair, _two = _paired(s, made, asked, new, others, sound2)
    resp.headers["X-Loop-Name"] = quote(made)
    said = (
        f"Made “{_title(s, made)}”: {plural(bars, 'bar')} at {bpm:.4g} bpm, "
        f"{b - a:.2f} s, exactly as recorded — in the Loops panel. {pair}"
    )
    return with_toast(resp, said.strip())
