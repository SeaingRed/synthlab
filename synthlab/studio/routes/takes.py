"""Keys takes (`keytakes.py`) and loops (`loops.py`): what ⏺ Rec in the
keyboard dock makes (static/keyrec.js), and the Loops list that picks one
(`looplib.py`: the dock's strip, Perform's bin, the clip library's group).

- `POST /take/keys`: a take — the key bus's audio (a 16-bit WAV), the notes
  played, its bpm and bars — into the clip store, kept, its notes in their
  sidecar, AND its loop: the notes as played placed on a grid of the take's
  bars at the meter's sixteenths, the sound that played them, the tempo,
  key and meter (`loops.place`). One Rec, one object. The lists come back
  by their watches.
- `POST /loop/edit`: the loop on Perform's note grid, as the loop: every
  edit there is written back to it (`StudioState.mirror_loop_edit`) until
  `/loop/edit/done`, another loop or section on the grid, or Ctrl+Z past
  its opening.
- `POST /loop/quantise`: place the notes as played again, at a rate and a
  strength (0 = as played .. 100).
- `POST /loop/song`: into the song — a section holding it as a pattern on
  a track with its sound, or its audio as a take on an audio track.
- A row of a take no loop names (`take=` in place of `name=`) makes its
  loop first (`_loop_named`): what was recorded before is never lost.
- `POST /take/keys/discard`: ✕.
- `POST /take/keys/notes`: → Perform as notes — onto the edited lane's note
  grid (`keytakes.to_grid`), one pattern undo step; the page lands on Perform.
- `POST /take/keys/clean`, `/take/keys/unclean`: ✦ Clean up its notes, ↶.
- `POST /loop/save`, `/loop/rename`, `/loop/delete`: loops (`loops.py`).

A clean-up writes only the take's notes sidecar, never its meta: nothing
the clip library or the hub draws moves.
"""

from __future__ import annotations

import contextlib
import copy
import json
import math
import time
import wave
from dataclasses import asdict, replace
from urllib.parse import quote

from fastapi import Request, Response
from fastapi.responses import HTMLResponse

from ...audio import read_pcm16
from .. import (
    arppattern,
    gemini,
    keylevel,
    limits,
    looplib,
    loops,
    schema,
    slotrec,
    song_bridge,
    takeclean,
    takecoach,
    takemoves,
    tosong,
)
from .. import keytakes as kt
from .. import meter as _meter
from .. import song_model as sm
from ..agent.client import AgentError
from ..clips import (
    clip_dir,
    clip_safe,
    delete_clip,
    free_clip_name,
    save_clip,
)
from ..render import RenderError, loop_refusal
from ..routing import (
    KeysUpload,
    OutsideLock,
    StrForm,
    Svc,
    pattern_edit,
    prompt_value,
    render_outside_lock,
    studio_router,
)
from ..state import StudioState
from ..state.model import Arrangement, loop_window, materialise
from ..words import plural
from .clips import kept_as
from .pattern import with_toast
from .songedit import commit_song

router = studio_router()


def _number(raw: str, lo: float, hi: float) -> float | None:
    try:
        v = float(raw)
    except ValueError:
        return None
    return v if lo <= v <= hi else None  # NaN is neither


def _hands_notes(s: StudioState, form: StrForm) -> tuple[list, list, bool]:
    """A take's notes by hand (state/hands.py): the ones its loop keeps
    (`notes`: the edited hand's), the other hand's (`notes2`, for a loop of
    their own, `_paired`), and whether the first are the other hand's — it
    alone was played. `keytakes.TakeRefused` for unreadable ones."""
    notes = kt.parse_notes(form.get("notes", ""))
    others = kt.parse_notes(form.get("notes2", "")) if s.hand_on else []
    return (others, [], True) if others and not notes else (notes, others, False)


def _paired(
    s: StudioState,
    made: str,
    asked: str,
    meta: dict,
    others: list,
    sound: dict | None = None,
) -> tuple[str, str]:
    """The other hand's notes of a take as a loop beside `made`'s, on the
    same grid, in that hand's sound (`sound`: the one that played it, when
    the take kept it), with no audio of its own (the take has both hands);
    each names the other. (What the toast adds, its name), or ("", "")."""
    if not others:
        return "", ""
    steps = loops.load(s.data_dir, made)["lane"]["steps_per_bar"]
    if sound is None:
        with s.other_hand():
            sound = s.sound_payload()
    try:
        two = _loop_from_take(s, asked, meta, others, sound, steps, clip=False)
    except OSError as err:
        return f"The other hand's notes were not kept as a loop: {err}", ""
    loops.pair_up(s.data_dir, made, two)
    said = f"The other hand's notes are the loop “{_title(s, two)}”: Edit opens both."
    return said, two


@router.post("/take/keys")
def take_keys(
    request: Request, form: StrForm, upload: KeysUpload, svc: Svc
) -> Response:
    """A keys take into the clip store, kept: its audio as recorded (the
    browser has cut it to its bars), with `keytakes`' meta and its notes'
    sidecar — and its loop (`_loop_from_take`): named as the clip, or —
    a name the clock gave ("keys-20261107-150616", keyrec.js's) — from
    what it is ("Acid bass riff · Am · 124 · 2b", `loops.auto_name`), which
    `X-Loop-Name` names (percent-encoded: a header is latin-1, a generated
    name holds "·"). Everything is checked before anything is written; a
    refusal is a 422 toast. Past `limits.MAX_LOOPS` the take is kept
    without one (the Loops list shows it as a take; its first action makes
    the loop). Two hands: the other hand's notes (`notes2`) are a second
    loop, in that hand's sound (`_paired`)."""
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
        notes, others, other = _hands_notes(s, form)
    except kt.TakeRefused as err:
        return svc.toast(str(err))
    bpm = _number(form.get("bpm", ""), *limits.BPM_RANGE)
    bars = _number(form.get("bars", ""), 0.01, limits.MAX_TAKE_BARS)
    if bpm is None or bars is None:
        return svc.toast("A take needs its tempo and its length in bars.")
    # "the keys I held" (keyrec.js): the keys arp's settings, for its loop
    arp = _keys_arp(form.get("arp", ""))
    asked = form.get("name", "").strip() or "keys"
    name = free_clip_name(s.data_dir, asked)
    # kept from the start: ✕ is the way a take goes
    meta = {"source": kt.SOURCE, "kept": True, "at": round(time.time(), 3)}
    meta |= {"bpm": round(bpm, 3), "bars": round(bars, 3)}
    # what played it: the whole sound (kept by content), the key, the meter
    a = s.arrangement
    meta |= {"root": a.root, "scale": a.scale_name}
    if a.meter != _meter.DEFAULT:
        meta["meter"] = a.meter
    with s.other_hand() if other else contextlib.nullcontext():
        payload = s.sound_payload()
    # the controls turned during the take: its loop's curves (takemoves.py),
    # over the grid its loop is placed on; the session's sound is left as
    # the knobs are now
    meter = _take_meter(meta)
    # its rate: the one its notes sit on best (a 1/8T arp: 12 a bar)
    steps = loops.pick_steps(notes, meter, bpm)
    grid = loops.grid_bars(bars, steps)
    # (the knobs are the edited hand's: no other sound's curves)
    sent = takemoves.parse("" if other else form.get("moves", ""))
    payload, kept, missed = takemoves.apply(
        payload, sent, grid * _meter.bar_beats(meter), s.macros
    )
    moved = takemoves.said(kept, missed, sent["capped"])
    meta["sound"] = kt.save_sound(s.data_dir, payload)
    if form.get("beat") == "1":
        meta["beat"] = True
    kt.write_notes(s.data_dir, name, {"notes": notes})  # there before the clip is
    # (⏺ Rec's take is a free take's length at most; a looper slot's, longer)
    looper = form.get("looper") == "1"
    cap = limits.MAX_LOOPER_SECONDS if looper else limits.MAX_KEY_TAKE_SECONDS
    save_clip(s.data_dir, name, audio, sr=sr, meta=meta, cap=cap)
    resp = kept_as(HTMLResponse(""), asked, name)
    try:
        made = _loop_from_take(s, name, meta, notes, payload, steps, arp=arp)
        resp.headers["X-Loop-Name"] = quote(made)  # "·": a header is latin-1
        resp.headers["X-Loop-Rate"] = quote(_rate_said(meter, steps))
    except OSError as err:  # the store is full: the take stays, as a take
        return with_toast(resp, f"Kept the take “{name}” — no loop of it: {err}")
    pair, two = _paired(s, made, asked, meta, others)
    moved = " ".join(x for x in (moved, pair) if x)
    at = slotrec.target(s, form)
    if at:
        return _moved_too(
            _landed(svc, resp, made, at, notes, two=two, others=others), moved, s, made
        )
    loop = loops.load(s.data_dir, made)
    if loop is not None and (rest := loops.rest_bars(loop)):
        on = loop["lane"]["bars"]
        resp = with_toast(
            resp,
            f"Took “{_title(s, made)}”: {plural(on + rest, 'bar')}, "
            f"{plural(len(notes), 'note')}, {_rate_said(meter, steps)}. "
            f"The loop's grid holds bars 1–{on}; "
            f"bars {on + 1}–{on + rest} are kept as played — → Song lays out "
            "every bar as sections you can edit.",
        )
    elif loop is not None and (ask := _length_ask(s, loop, meta)):
        trig = json.loads(resp.headers.get("HX-Trigger") or "{}")
        resp.headers["HX-Trigger"] = json.dumps(trig | {"song-ask": ask})
    return _moved_too(resp, moved, s, made)


def _moved_too(resp: Response, said: str, s: StudioState, made: str) -> Response:
    """The take's answer with what its controls did said too
    (`takemoves.said`): after the toast it has, or as its own."""
    if not said:
        return resp
    trig = json.loads(resp.headers.get("HX-Trigger") or "{}")
    was = (trig.get("studio-toast") or {}).get("message")
    return with_toast(
        resp, f"{was} {said}" if was else f"Took “{_title(s, made)}”. {said}"
    )


# --- a take's length: not whole bars, asked after it (`/loop/length`) ----------------

LENGTHS = ("keep", "trim", "fit")


def _length_plan(
    how: str, notes: list, took: float, bpm: float, meter: str, steps: int
):
    """How the loop of a take `took` bars long (at `bpm`, `notes` as
    played) is placed by `how`: (its grid's bars, its tempo, its notes) —
    `keep`, the grid as a take is placed (the take's bars rounded up: the
    gap before it repeats); `trim`, the longest grid inside the take (its
    whole bars), the notes past its end line cut at it; `fit`, the tempo at
    which the take is exactly whole bars — the nearest of the bars either
    side (a grid's choice; else the nearest choice) inside
    `limits.BPM_RANGE` — every note kept where it was in time, its beats
    scaled with the tempo. Or the words for why not."""
    bb = _meter.bar_beats(meter)
    grids = [b for b in loops.GRID_BARS if b * steps <= limits.MAX_GRID_STEPS] or [1]
    if how == "keep":
        return loops.grid_bars(took, steps), bpm, notes
    if how == "trim":
        bars = max((b for b in grids if b <= took + 1e-6), default=None)
        if bars is None:
            return (
                "The take is shorter than a bar: there is no whole bar to trim it to."
            )
        end = bars * bb
        cut = [
            [n[0], round(min(n[1], end - n[0]), 6), *n[2:]]
            for n in notes
            if n[0] < end - 1e-6
        ]
        return bars, bpm, cut
    lo, hi = limits.BPM_RANGE
    near = [b for b in {math.floor(took), math.ceil(took)} if b in grids] or grids
    for bars in sorted(near, key=lambda b: (abs(b - took), b)):
        k = bars / took
        if lo <= bpm * k <= hi:
            scaled = [[round(n[0] * k, 6), round(n[1] * k, 6), *n[2:]] for n in notes]
            return bars, round(bpm * k, 3), scaled
    return f"Whole bars would need a tempo outside {lo:g}–{hi:g} bpm."


def _take_basis(s: StudioState, loop: dict):
    """What a take's loop is placed again from by `/loop/length`: its take's
    (length in bars, tempo, notes as played) — from the take, never from
    the loop, so each choice starts over from what was recorded — or None:
    no take (a capture, a beat, a free loop's own shape)."""
    take = loop["take"]
    meta = kt.read_meta(s.data_dir, take) if take else None
    if meta is None or loop["kind"] != "notes" or loop["free"] is not None:
        return None
    took, bpm = kt.bars_of(meta), meta.get("bpm")
    if not took or not kt.meta_number(bpm):
        return None
    doc = kt.read_notes(s.data_dir, take, meta)
    return took, float(bpm), doc.get("raw", doc["notes"])


def _length_ask(s: StudioState, loop: dict, meta: dict) -> dict | None:
    """The question after a take whose length is not whole bars (nothing
    playing, or "to ■" off the grid): `song-ask`'s detail — Keep N bars,
    Trim to M bars, Fit the tempo, each a `/loop/length` post (tosong.py's
    question; songdrag.js draws it) — or None (whole bars: nothing to ask)."""
    took = kt.bars_of(meta)
    if not took or abs(took - round(took)) < 0.01:
        return None
    basis = _take_basis(s, loop)
    if basis is None:
        return None
    name, title = loop["name"], _title(s, loop["name"])
    meter, steps = loop["meter"], loop["lane"]["steps_per_bar"]
    keep = loops.grid_bars(took, steps)
    choices = [
        {
            "label": f"Keep {plural(keep, 'bar')}",
            "title": f"as it is: {keep - took:.2f} bar of silence before it repeats",
            "vals": {"name": name, "how": "keep"},
        }
    ]
    plan = _length_plan("trim", basis[2], took, basis[1], meter, steps)
    if not isinstance(plan, str):
        end = plan[0] * _meter.bar_beats(meter)
        cut = sum(1 for n in basis[2] if n[0] + n[1] > end + 1e-6)
        choices.append(
            {
                "label": f"Trim to {plural(plan[0], 'bar')}",
                "title": f"the notes past bar {plan[0]}'s end line cut at it"
                + (f" ({plural(cut, 'note')})" if cut else ""),
                "vals": {"name": name, "how": "trim"},
            }
        )
    plan = _length_plan("fit", basis[2], took, basis[1], meter, steps)
    if not isinstance(plan, str):
        choices.append(
            {
                "label": "Fit the tempo",
                "title": f"{plan[1]:g} bpm: the take is exactly "
                f"{plural(plan[0], 'bar')}, every note where it was played",
                "vals": {"name": name, "how": "fit"},
            }
        )
    return {
        "message": f"“{title}” is {took:.2f} bars — its loop:",
        "choices": [c | {"path": "/loop/length"} for c in choices],
    }


@router.post("/loop/length")
def loop_length(request: Request, form: StrForm, svc: Svc) -> Response:
    """A take's loop whose take is not whole bars, placed again (the
    question after the take, `_length_ask`): `how` — `keep` (the grid as a
    take is placed: the gap before it repeats), `trim` (the longest grid
    inside the take, the notes past its end cut at it) or `fit` (the tempo
    that makes the take whole bars, the notes' beats scaled with it:
    `_length_plan`) — each from the take itself (`_take_basis`), at the
    loop's rate and strength. Its notes as played are the placed ones. Open
    on the grid by Edit, the grid follows: one pattern undo step, which
    puts the tempo and the notes as played back too. Refused in words: no
    take, the grid edited since, open in a launcher slot, not possible."""
    s: StudioState = svc.state
    how = form.get("how", "")
    if how not in LENGTHS:
        return svc.toast("Keep, trim or fit: one of the three.")
    got = _loop_named(svc, form)
    if isinstance(got, Response):
        return got
    loop = loops.load(s.data_dir, got)
    if loop is None:
        return svc.toast("That loop is gone.")
    title = _title(s, got)
    basis = _take_basis(s, loop)
    if basis is None:
        return svc.toast(f"“{title}” has no take of its own to set the length of.")
    if loop["edited"]:
        return svc.toast(
            f"“{title}” was edited on the grid since: Q places it again from "
            "the notes as played."
        )
    e = s.loop_edit_of()
    here = e is not None and e["name"] == got and e.get("row") is None
    if s.loop_open(got) and not here:
        return svc.toast(f"“{title}” plays in a launcher slot: stop it there first.")
    took, bpm0, notes0 = basis
    meter, steps = loop["meter"], loop["lane"]["steps_per_bar"]
    plan = _length_plan(how, notes0, took, bpm0, meter, steps)
    if isinstance(plan, str):
        return svc.toast(plan)
    bars, bpm, notes = plan
    a = s.arrangement
    if here and (refusal := loop_refusal(a, replace(a, bars=bars, bpm=bpm))):
        return svc.toast(refusal)
    lane = loops.place(notes, meter, bars, steps, loop["quantise"])
    lane.setdefault("note_nudge", {})  # (as Q: what a placing does not set is cleared)
    lane.setdefault("note_feel", {})
    loops.update(s.data_dir, got, arr=lane | {"bpm": bpm}, played=notes, edited=False)
    said = {
        "keep": f"“{title}”: {plural(bars, 'bar')}, as taken.",
        "trim": f"“{title}”: trimmed to {plural(bars, 'bar')}.",
        "fit": f"“{title}”: {bpm:g} bpm — the take is {plural(bars, 'bar')} exactly.",
    }[how]
    resp = with_toast(HTMLResponse(""), said)
    if not here:
        return resp
    before = s.pattern_snapshot()
    # Ctrl+Z puts the tempo and the loop's notes as played back as well
    # (`pop_pattern_undo`: a step's arr is fields of the arrangement)
    before["arr"]["bpm"] = a.bpm
    before["played"] = (got, loop["played"])
    s.arrangement = replace(a, **lane, bpm=bpm)
    s.push_pattern_undo(before)
    s.loop_edit_synced()
    s.save()
    try:  # the transport plays the loop as it is now
        trig = json.loads(svc.preview_trigger(view="perform")["HX-Trigger"])
    except RenderError:
        return resp
    resp.headers["HX-Trigger"] = json.dumps(
        trig | json.loads(resp.headers["HX-Trigger"])
    )
    return resp


@router.post("/take/keys/capture")
def take_capture(request: Request, form: StrForm, svc: Svc) -> Response:
    """⟲ Capture (and the keys arp's print, `arp`): what the keys sounded
    lately — keyrec.js's always-on buffer, notes only, cut to its bars — as
    a loop with no audio (`_loop_from_take`, named from what it is: the
    page's `keys-<time>` asks for that), the sound playing now, the
    page's tempo (`bpm`), the loop's key and meter. With a slot named
    (`lane`, `row`, `bar`) it lands there as a new loop when that slot is
    empty, else in the lane's next empty slot (`slotrec.capture_target`:
    a capture never overwrites, deliberately; `how` is
    not read), and none empty keeps it in the Loops only; the toast says
    which. `X-Loop-Name` names it. A refusal is a 422 toast."""
    s: StudioState = svc.state
    try:
        notes, others, other = _hands_notes(s, form)
    except kt.TakeRefused as err:
        return svc.toast(str(err))
    if not notes:
        return svc.toast("Nothing was played on the keys to capture.")
    bpm = _number(form.get("bpm", ""), *limits.BPM_RANGE)
    bars = _number(form.get("bars", ""), 0.01, limits.MAX_TAKE_BARS)
    if bpm is None or bars is None:
        return svc.toast("A capture needs its tempo and its length in bars.")
    a = s.arrangement
    meta = {"bpm": round(bpm, 3), "bars": round(bars, 3)}
    meta |= {"root": a.root, "scale": a.scale_name}
    if a.meter != _meter.DEFAULT:
        meta["meter"] = a.meter
    asked = form.get("name", "").strip() or "keys"
    try:
        with s.other_hand() if other else contextlib.nullcontext():
            sound = s.sound_payload()
        made = _loop_from_take(s, asked, meta, notes, sound, clip=False)
    except OSError as err:
        return svc.toast(str(err))
    what = "Printed the keys arp" if form.get("arp") == "1" else "Captured"
    n = plural(len(notes), "note")
    said = f"{what}: “{_title(s, made)}”, {n} — in the Loops panel."
    pair, two = _paired(s, made, asked, meta, others)
    if pair:
        said = f"{said} {pair}"
    at, moved = slotrec.capture_target(s, form)
    resp = with_toast(HTMLResponse(""), f"{said} {moved}" if moved and not at else said)
    resp.headers["X-Loop-Name"] = quote(made)
    if not at:
        return resp
    return _landed(svc, resp, made, at, notes, moved, two=two, others=others)


def _landed(
    svc,
    resp: Response,
    made: str,
    at: tuple,
    notes: list,
    moved: str = "",
    two: str = "",
    others: list = (),
) -> Response:
    """A take's (or a capture's) loop `made` into the launcher's slot `at`
    (`slotrec.land`): `resp` with the preview its launch or overdub cues
    (queued for a launch, as every Perform launch is) and what it did as
    its toast (`moved`, first: why a capture went elsewhere); refused, the
    loop stays in the Loops and the toast says why."""
    s: StudioState = svc.state
    try:
        said, queue = slotrec.land(s, made, at, notes, two, others)
    except slotrec.Refused as err:
        return with_toast(resp, f"Kept “{_title(s, made)}” — not in the slot: {err}")
    said = f"{moved} {said}" if moved else said
    s.save()
    try:
        trig = json.loads(svc.preview_trigger(view="perform")["HX-Trigger"])
    except RenderError as err:
        return with_toast(resp, f"{said} ({err})")
    if queue:
        trig["preview-ready"]["queue"] = True
    trig["studio-toast"] = {"message": said, "kind": "done"}
    resp.headers["HX-Trigger"] = json.dumps(trig)
    return resp


def _take_meter(meta: dict) -> str:
    m = meta.get("meter")
    return m if m in _meter.METERS else _meter.DEFAULT


def _keys_arp(raw: str) -> dict | None:
    """A take's `arp` field (keyrec.js, "the keys I held": the keys arp's
    mode, rate, octaves, gate, swing and ▦ pattern) as the grid arp's
    pattern that plays its held keys (`arppattern.from_keys`), conformed —
    or None: none sent, or nothing the grid arp can play."""
    if not raw or len(raw) > limits.MAX_ARP_FIELD_CHARS:
        return None
    try:
        got = json.loads(raw)
    except ValueError, RecursionError:
        return None
    pat = arppattern.from_keys(got)
    if pat is None:
        return None
    clean = schema.conform({"arp_pattern": pat}, schema.nodes().ARRANGEMENT)
    return clean.get("arp_pattern") or None


def _rate_said(meter: str, steps: int) -> str:
    """A placed take's rate as its toast says it: "on 1/8T (12 a bar)"."""
    return f"on {loops.rate_word(meter, steps)} ({steps} a bar)"


def _loop_from_take(
    s: StudioState,
    take: str,
    meta: dict,
    notes: list,
    sound: dict | None,
    steps: int = 0,
    strength: int = 0,
    *,
    clip: bool = True,
    arp: dict | None = None,
) -> str:
    """A keys take's loop, kept under the take's name: its notes as played
    (`played`, never rewritten) placed on a grid of the take's bars
    (`loops.grid_bars`) at `steps` a bar
    and `strength` (`loops.place`: unasked "as played", 0 — every note on
    its nearest step with its own feel, so the loop plays the take),
    `sound` (the one that played it), the take's tempo, key and meter;
    its audio is the take (`clip` False: a ⟲ Capture's, which has none).
    Unasked, the rate is the one its notes sit on best (`loops.pick_steps`:
    a 1/8T arp lands on 12 a bar). The loop's name. OSError past
    `limits.MAX_LOOPS`."""
    meter = _take_meter(meta)
    if steps not in _meter.step_choices(meter):
        tempo = meta.get("bpm") if kt.meta_number(meta.get("bpm")) else 120.0
        steps = loops.pick_steps(notes, meter, float(tempo))
    played = kt.bars_of(meta) or (
        max((n[0] + n[1] for n in notes), default=0) / _meter.bar_beats(meter)
    )
    bars = loops.grid_bars(played, steps)
    lane = loops.place(notes, meter, bars, steps, strength)
    root, scale = kt.key_of(meta) or (s.arrangement.root, s.arrangement.scale_name)
    bpm = meta.get("bpm")
    lo, hi = limits.BPM_RANGE
    bpm = float(bpm) if kt.meta_number(bpm) and lo <= bpm <= hi else s.arrangement.bpm
    arr = Arrangement(bpm=bpm, root=root, scale_name=scale, meter=meter, **lane)
    if arp:  # "the keys I held": the grid arp plays them as the keys arp did
        arr = replace(arr, arp_mode="pattern", arp_pattern=arp)
    name = take
    if loops.is_auto(take):  # named by the clock: named from what it is
        played_on = (sound or {}).get("patch", {}).get("name", "")
        key = {"bpm": bpm, "root": root, "scale_name": scale}
        name = loops.auto_name(s.data_dir, played_on, lane, key, bars)
    return loops.save(
        s.data_dir,
        name,
        arr,
        sound,
        take=take if clip else None,
        played=notes,
        quantise=strength,
    )


def _loop_named(svc, form: StrForm) -> str | Response:
    """The loop a Loops row's action names — `name`, a loop; or `take`, a
    keys take no loop names yet (one from before a Rec made both), whose
    loop is made here first, from its notes as played and the sound that
    played them; or `slot`, a Drums bank slot the list shows as a beat,
    kept here first as a beat loop — or the toast saying it is gone."""
    s: StudioState = svc.state
    if _banked(form):
        return _slot_kept(svc, form)
    take = form.get("take", "").strip()
    if not take:
        name = form.get("name", "").strip()
        if not loops.exists(s.data_dir, name):
            return svc.toast("That loop is gone.")
        return loops.loop_safe(name)
    take = clip_safe(take)
    meta = kt.read_meta(s.data_dir, take)
    if meta is None:
        return svc.toast("That take is gone.")
    if (have := loops.of_take(s.data_dir, take)) is not None:
        return have
    doc = kt.read_notes(s.data_dir, take, meta)
    sound = kt.sound_payload(s.data_dir, meta.get("sound")) or s.sound_payload()
    try:
        return _loop_from_take(s, take, meta, doc.get("raw", doc["notes"]), sound)
    except OSError as err:
        return svc.toast(str(err))


def _banked(form: StrForm) -> bool:
    """Does a Loops row's post name a beat no loop holds yet — a bank slot
    (`slot`) or a beat of the old beat library (`lib`)?"""
    return bool(form.get("slot", "").strip() or form.get("lib", "").strip())


def _bank_slot(svc, form: StrForm) -> dict | None:
    """The Drums bank's pattern in the posted `slot` — or the old beat
    library's in `lib` — or None (no such slot, an empty one, no such
    beat)."""
    if not form.get("slot", "").strip():
        return svc.state.read_drum_pattern(form.get("lib", "").strip())
    try:
        slot = int(form.get("slot", ""))
    except ValueError:
        return None
    bank = svc.state.drum_bank
    return bank[slot] if 0 <= slot < len(bank) else None


def _slot_kept(svc, form: StrForm) -> str | Response:
    """A bank slot's beat (or the library's) as a beat loop (a ★, tags or
    a rename on its row keep it): the loop that already holds that beat,
    or a new one under the slot's name. The slot itself is untouched."""
    s: StudioState = svc.state
    pattern = _bank_slot(svc, form)
    if pattern is None:
        return svc.toast("That bank slot is empty.")
    want = loops.beat_key(pattern)
    for row in loops.listing(s.data_dir):
        if row["beat_key"] == want:
            return row["name"]
    name = loops.free_name(s.data_dir, pattern.get("name") or "beat")
    try:
        return loops.save_beat(s.data_dir, name, pattern, s.arrangement)
    except OSError as err:
        return svc.toast(str(err))


def _take_or_toast(svc, form: StrForm) -> tuple[str, dict] | Response:
    """The take a post names (`name`) and its meta — or the toast saying
    it is gone, for the route to return."""
    name = clip_safe(form.get("name", "").strip())
    meta = kt.read_meta(svc.state.data_dir, name)
    return (name, meta) if meta is not None else svc.toast("That take is gone.")


def _to_main_lane(s: StudioState) -> str:
    """A loop opened while the edited lane follows the main one opens on
    the main lane (a follower has no notes of its own, and the loop brings
    its whole sound): the edited lane moves there. A word on it, or ""."""
    if not s.follows(s.active_layer):
        return ""
    was = s.active_layer + 1
    s.select_layer(s.main_index())
    return f" (on layer {s.active_layer + 1}: layer {was} follows it)"


def _rest_notes(s: StudioState, loop: dict) -> list:
    """The notes a loop's later bars are placed from: its take's as they
    stand after a ✦ clean-up, else as played."""
    take = loop["take"]
    meta = kt.read_meta(s.data_dir, take) if take else None
    if meta is not None:
        doc = kt.read_notes(s.data_dir, take, meta)
        if "raw" in doc and doc["notes"]:
            return doc["notes"]
    return loop["played"]


def _rest_of(s: StudioState, loop: dict) -> list[dict]:
    """The bars of a take past its loop's grid, a lane each (`rest_lanes`)."""
    if not loops.rest_bars(loop):
        return []
    lane = loop["lane"]
    return loops.rest_lanes(
        _rest_notes(s, loop),
        loop["meter"],
        lane["bars"],
        lane["steps_per_bar"],
        loop["quantise"],
    )


def _lane_refused(svc) -> Response | None:
    """The toast for a post that writes the edited lane's notes while that
    lane follows the main one (its notes are the main lane's), else None."""
    s: StudioState = svc.state
    if s.follows(s.active_layer):
        return svc.toast("This layer follows the main one: “draw its own” first.")
    return None


@router.post("/take/keys/discard")
def take_discard(request: Request, form: StrForm, svc: Svc) -> Response:
    """✕: the take's clip is deleted (a kept one's button asks first)."""
    got = _take_or_toast(svc, form)
    if isinstance(got, Response):
        return got
    delete_clip(svc.state.data_dir, got[0])
    return HTMLResponse("")


def _play_sound(s: StudioState, sound, label: str) -> bool:
    """The sound a take or a loop was made with, live on the edited lane
    (with its other lanes, FX and curves: `load_sound`), one sound undo
    step; False when there is none to load."""
    if sound is None:
        return False
    s.load_sound(*sound, label=label)
    return True


def _adopt(arr, bpm, key) -> tuple:
    """`arr` at a take's or a loop's tempo and key: (arr, a word on it)."""
    words = []
    lo, hi = limits.BPM_RANGE
    if isinstance(bpm, int | float) and lo <= bpm <= hi and bpm != arr.bpm:
        arr = replace(arr, bpm=float(bpm))
        words.append(f"{bpm:g} bpm")
    if key and (key[0], key[1]) != (arr.root, arr.scale_name):
        arr = replace(arr, root=key[0], scale_name=key[1])
        words.append(f"{key[0].rstrip('-0123456789')} {key[1].replace('_', ' ')}")
    return arr, " · ".join(words)


@router.post("/take/keys/notes")
@pattern_edit
def take_notes(request: Request, form: StrForm, svc: Svc) -> Response:
    """→ Perform as notes: the take as it was played — its notes onto the
    note grid of the lane being edited (`keytakes.to_grid`: quantised to
    its step, over the take's length, the grid as long as the take) AND the
    sound that played it (the whole stack it kept, `keytakes.load_sound`),
    its bpm and key adopted when the grid had no notes. The notes are one
    pattern undo step (Ctrl+Z on Perform), the sound one sound undo step;
    the page lands on Perform, its grid showing them."""
    s: StudioState = svc.state
    got = _take_or_toast(svc, form)
    if isinstance(got, Response):
        return got
    name, meta = got
    if refused := _lane_refused(svc):
        return refused
    notes = kt.read_notes(s.data_dir, name, meta)["notes"]
    if not notes:
        return svc.toast("That take has no notes: play the keys while it records.")
    empty = not s.arrangement.cells
    sounded = _play_sound(s, kt.load_sound(s.data_dir, meta.get("sound")), name)
    try:
        arr, span, octave, said = kt.to_grid(
            s.arrangement, name, notes, kt.bars_of(meta), s.grid_span, s.grid_oct
        )
    except kt.TakeRefused as err:
        return svc.toast(str(err))
    if empty:
        arr, word = _adopt(arr, meta.get("bpm"), kt.key_of(meta))
        said = said.rstrip(".") + (f" · {word}, the take's." if word else ".")
    s.arrangement = arr
    s.grid_span, s.grid_oct = span, octave
    s.end_loop_edit()  # the grid holds the take now, not a saved loop
    s.save()
    if sounded:
        said = said.rstrip(".") + ", in the sound that played it."
    return svc.land_on(request, "perform", f"{said} Ctrl+Z takes the notes back.")


# --- ✦ Clean up ----------------------------------------------------------------


@router.post("/take/keys/clean")
@render_outside_lock
def take_clean(request: Request, form: StrForm, svc: Svc) -> Response | OutsideLock:
    """✦ Clean up a take's notes: the Song take's clean-up
    (`keytakes.clean` → `takeclean.clean`: the lean, the 1/16 grid,
    doubles, velocities, the take's key) and — `ai=1` with a Gemini key —
    `takecoach.coach`'s edits (`takeclean.apply_edits`), the call outside
    the lock. Always from the notes as played (`raw`, kept on the first
    clean-up), so it may be run again; ↶ (`/take/keys/unclean`) puts them
    back. The audio is the take as played: only the notes are cleaned, in
    their sidecar."""
    s: StudioState = svc.state
    got = _take_or_toast(svc, form)
    if isinstance(got, Response):
        return got
    name, meta = got
    doc = kt.read_notes(s.data_dir, name, meta)
    raw = doc["raw"] if "raw" in doc else doc["notes"]
    if not raw:
        return svc.toast("That take has no notes to clean up.")
    bpm = meta.get("bpm") if kt.meta_number(meta.get("bpm")) else s.arrangement.bpm
    bpm = min(max(float(bpm), limits.BPM_RANGE[0]), limits.BPM_RANGE[1])
    root, scale = kt.key_of(meta) or (s.arrangement.root, s.arrangement.scale_name)
    bars = kt.bars_of(meta) or max(n[0] + n[1] for n in raw) / 4
    notes, cleaned = kt.clean(raw, bpm, bars, root, scale)
    config = gemini.load_config()
    why_not = gemini.available(config) if form.get("ai", "1") == "1" else "off"

    def commit(notes: list, fixes: list) -> Response:
        if kt.read_meta(s.data_dir, name) is None:
            return svc.toast("That take went while it was cleaned up.")
        kt.write_notes(s.data_dir, name, {"notes": notes, "raw": raw, "fixes": fixes})
        _place_take_loop(s, name, notes, 100)
        return with_toast(HTMLResponse(""), " ".join(fixes) or "Nothing to clean up.")

    if why_not is not None:
        return commit(notes, cleaned.fixes)
    info = {
        "kind": "notes",
        "title": name,
        "style": "",
        "bpm": bpm,
        "key": takeclean.key_name(root, scale),
        "section": "a take on the keys",
        "others": ["the loop"],
        "track": "keys",
        "bars": cleaned.pattern["bars"],
        "steps": kt.CLEAN_STEPS,
        "grid": takeclean.grid_text(cleaned.pattern, "notes", kt.CLEAN_STEPS),
        "fixes": cleaned.fixes,
        "stats": cleaned.stats,
        "pattern": name,
    }

    def run() -> Response:
        fixes, out = list(cleaned.fixes), notes
        try:
            got = takecoach.coach(info, config=config)
        except AgentError as err:
            fixes.append(f"(Gemini: {err})")
        else:
            pattern = copy.deepcopy(cleaned.pattern)
            done = takeclean.apply_edits(
                pattern,
                "notes",
                got["edits"],
                steps=kt.CLEAN_STEPS,
                root=root,
                scale_name=scale,
            )
            out = kt.edited_notes(notes, pattern, cleaned.grid)
            fixes += [f"✦ {x}." for x in done] + [str(f) for f in got["feedback"]]
        with s.lock:
            return commit(out, fixes)

    return OutsideLock(run)


@router.post("/take/keys/unclean")
def take_unclean(request: Request, form: StrForm, svc: Svc) -> Response:
    """↶ the clean-up: the take's notes as they were played."""
    s: StudioState = svc.state
    got = _take_or_toast(svc, form)
    if isinstance(got, Response):
        return got
    name, meta = got
    doc = kt.read_notes(s.data_dir, name, meta)
    if "raw" not in doc:
        return svc.toast("That take has no clean-up to undo.")
    kt.write_notes(s.data_dir, name, {"notes": doc["raw"]})
    _place_take_loop(s, name, doc["raw"], None)
    return with_toast(HTMLResponse(""), f"“{name}”: the notes as played, back.")


def _place_take_loop(s: StudioState, take: str, notes: list, strength) -> None:
    """The loop whose audio `take` is, placed again from `notes` — the
    ✦ clean-up's (on the grid as they came: `strength` 100) or, after ↶,
    the notes as played at the loop's own strength (`None`). Its notes as
    played stay as they were; a loop open on the grid follows there, one
    pattern undo step."""
    name = loops.of_take(s.data_dir, take)
    loop = loops.load(s.data_dir, name) if name else None
    if loop is None:
        return
    lane0 = loop["lane"]
    q = loop["quantise"] if strength is None else strength
    lane = loops.place(notes, loop["meter"], lane0["bars"], lane0["steps_per_bar"], q)
    loops.update(s.data_dir, name, arr=lane, quantise=q, edited=False)
    e = s.loop_edit_of()
    if e is not None and e["name"] == name:
        before = s.pattern_snapshot()
        s.arrangement = replace(s.arrangement, **lane)
        s.push_pattern_undo(before)
        s.loop_edit_synced()
        s.save()


# --- loops (loops.py) -----------------------------------------------------------------


@router.post("/loop/save")
def loop_save(request: Request, form: StrForm, svc: Svc) -> Response:
    """Save as loop: `name` (a keys take: its notes on a fresh 1/16 grid,
    its sound, bpm and key) or `lane=1` (Perform's edited lane as it is:
    its grid, the sound, the loop's bpm and key), `bars` 1, 2 or 4 (a
    take's notes past them are dropped; unasked, a take's own length — the
    first choice that holds it), named by the prompt (or `loop`). `beat=1`
    with `lane`: the drum grid's beat kept in it too."""
    s: StudioState = svc.state
    try:
        bars = int(form.get("bars", "") or 0)
    except ValueError:
        bars = 0
    asked = (prompt_value(request) or form.get("loop", "")).strip()
    drums = None
    if form.get("lane") == "1":
        if form.get("beat") == "1":
            if not s.arrangement.drums:
                return svc.toast("The drum grid is empty: no beat to keep with it.")
            drums = _grid_beat(s)
        if bars not in loops.BAR_CHOICES:
            bars = s.arrangement.bars
        arr = replace(s.arrangement, bars=bars)
        sound = s.sound_payload()
        lane = {"cells": arr.cells, "cuts": arr.cuts}
        key = {"bpm": arr.bpm, "root": arr.root, "scale_name": arr.scale_name}
        asked = asked or loops.title(s.patch.name, lane, key, bars)
    else:
        got = _take_or_toast(svc, form)
        if isinstance(got, Response):
            return got
        name, meta = got
        if bars not in loops.BAR_CHOICES:
            want = round(kt.bars_of(meta) or 1)
            bars = next((b for b in loops.BAR_CHOICES if b >= want), 4)
        key = kt.key_of(meta) or (s.arrangement.root, s.arrangement.scale_name)
        fresh = Arrangement(
            bpm=s.arrangement.bpm,
            root=key[0],
            scale_name=key[1],
            bars=bars,
            steps_per_bar=kt.CLEAN_STEPS,
            cells=[],
        )
        fresh, _word = _adopt(fresh, meta.get("bpm"), None)
        notes = kt.read_notes(s.data_dir, name, meta)["notes"]
        try:
            arr, *_ = kt.to_grid(fresh, name, notes, bars, 3, 0)
        except kt.TakeRefused as err:
            return svc.toast(str(err))
        sound = kt.sound_payload(s.data_dir, meta.get("sound")) or s.sound_payload()
        asked = asked or name
    try:
        kept = loops.save(s.data_dir, asked, arr, sound, drums=drums)
    except OSError as err:
        return svc.toast(str(err))
    said = f"Saved the loop “{kept}”: {plural(bars, 'bar')}"
    said += " and its beat." if drums else "."
    if drums:  # (the drum grid is the loop's beat, whatever its notes' bars)
        s.open_loop_edit(kept, s.DRUM_LANE)
    if form.get("lane") == "1" and bars == s.arrangement.bars:
        # the grid IS the loop now: what is drawn next saves to it
        s.open_loop_edit(kept)
        said += " The grid edits it now: every change saves to it."
    return with_toast(HTMLResponse(""), said)


def _grid_beat(s: StudioState) -> dict:
    """The drum grid's beat as a loop keeps it, named as ✚ Keep names one:
    the bank slot it came from, else the style that made it."""
    slot = s.active_slot
    held = s.drum_bank[slot] if slot is not None and slot < len(s.drum_bank) else None
    word = (held or {}).get("name") or (s.beat_style or "beat").capitalize()
    return s.pattern_from_arrangement(word)


@router.post("/loop/drums")
def loop_drums(request: Request, form: StrForm, svc: Svc) -> Response:
    """The beat a saved loop of notes carries: `on=1`, the drum grid's as it
    is now (in place of the one it had), and — when the loop is open on the
    note grid — the drum grid edits it from now on; `on=0`, none: the drum
    grid keeps playing what it holds."""
    s: StudioState = svc.state
    got = _loop_named(svc, form)
    if isinstance(got, Response):
        return got
    loop = loops.load(s.data_dir, got)
    if loop is None or loop["kind"] != "notes":
        return svc.toast("Only a loop of notes can carry a beat.")
    title = _title(s, got)
    if form.get("on") != "1":
        loops.update(s.data_dir, got, drums=None)
        open_ = s.loop_edit_of(s.DRUM_LANE)
        if open_ is not None and open_["name"] == loop["name"]:
            s.end_loop_edit(s.DRUM_LANE)
        return with_toast(HTMLResponse(""), f"“{title}” is its notes alone now.")
    a = s.arrangement
    if not a.drums:
        return svc.toast("The drum grid is empty: no beat to keep with it.")
    if loop["meter"] != a.meter:
        return svc.toast(
            f"“{title}” is in {loop['meter']}, and the beat is in {a.meter}."
        )
    loop["drums"] = _grid_beat(s)
    if refusal := loop_refusal(Arrangement(cells=[]), _loop_lane(s, loop)[0]):
        return svc.toast(refusal)
    loops.update(s.data_dir, got, drums=loop["drums"])
    if (s.loop_edit_of() or {}).get("name") == loop["name"]:
        s.open_loop_edit(loop["name"], s.DRUM_LANE)
    return with_toast(HTMLResponse(""), f"“{title}” keeps the drum grid's beat too.")


# an idea (a scene of Perform's launcher kept) is no lane of notes
_IDEA = "An idea opens as a scene: Open it in the Loops panel."


def _loop(svc, form: StrForm):
    return loops.load(svc.state.data_dir, form.get("name", "").strip())


def _loop_lane(s: StudioState, loop: dict) -> tuple[Arrangement, str]:
    """The loop arrangement with `loop` on the edited lane (and the beat it
    carries on the drum lane, else the drums as they are) — its grid, its
    tempo and key — and the words for what moved (`_adopt`). Nothing in
    the session is touched. A loop with a grid arp of its own (a take of
    "the keys I held") brings it; a loop without one leaves the lane's —
    unless that was another such take's, which is that loop's alone."""
    arr = replace(s.arrangement, **loop["lane"])
    if "arp_mode" not in loop["lane"] and (arr.arp_pattern or {}).get("held"):
        arr = replace(arr, arp_mode="off", arp_pattern={})
    if loop.get("drums"):
        arr = replace(arr, **s.pattern_fields(loop["drums"]), drum_vel={})
    key = loop["key"]
    return _adopt(arr, key["bpm"], (key["root"], key["scale_name"]))


def _pair_on_grid(s: StudioState, loop: dict) -> tuple[dict | None, str]:
    """The other hand's loop of a two-hand take while the two still share a
    grid (its steps and meter, no longer than `loop`), else None and the
    words for why it stays where it is ("" when there is none)."""
    pair = loops.pair_of(s.data_dir, loop)
    if pair is None:
        return None, ""
    a, b = loop["lane"], pair["lane"]
    fits = (a["steps_per_bar"], loop["meter"]) == (b["steps_per_bar"], pair["meter"])
    if fits and b["bars"] <= a["bars"]:
        return pair, ""
    return None, f" · “{_title(s, pair['name'])}”, the other hand's, has another grid"


@router.post("/loop/edit")
def loop_edit(request: Request, form: StrForm, svc: Svc) -> Response:
    """Edit: the loop on Perform's note grid AS THE LOOP — its notes on the
    edited lane, the sound that plays it (with its layers: one sound undo
    step), its tempo, key and meter (the loop's other grids fitted to the
    meter, `set_meter`) — one pattern undo step, which is the edit's mark
    (`StudioState.open_loop_edit`). From then on every request that moves
    the grid's notes writes them back to the loop (`mirror_loop_edit`,
    routing): it saves as it goes, and can be opened and edited again
    later. It ends at Done (`/loop/edit/done`), another loop, take or
    section put on the grid, or Ctrl+Z past this step (the grid is then the
    working loop's as it was; the loop keeps every edit made). The grid's
    octave window moves to where the notes are. Lands on Perform. A loop of a
    two-hand take opens both (`_open_pair`): this one on the hand being
    edited, its pair on the other, and Ctrl+Z puts both back. The beat a
    loop carries opens on the drum grid beside its notes, saved to as they
    are; a loop without one leaves the drum grid alone."""
    s: StudioState = svc.state
    got = _loop_named(svc, form)
    if isinstance(got, Response):
        return got
    loop = loops.load(s.data_dir, got)
    if loop is None:
        return svc.toast("That loop is gone.")
    if loop["kind"] == "idea":
        return svc.toast(_IDEA)
    if loop["kind"] == "beat":  # a beat opens on the drum grid
        return loop_beat(request=request, form=form, svc=svc)
    where = _to_main_lane(s)
    a = s.arrangement
    asked, word = _loop_lane(s, loop)
    if refusal := loop_refusal(a, replace(asked, meter=loop["meter"])):
        return svc.toast(refusal)
    before = s.pattern_snapshot()
    pair, apart = _pair_on_grid(s, loop)
    if pair is not None:
        s.edit_hand(s.hand_live)  # (two hands on, when they were not)
        before["hand_notes"] = s.hand_notes()
    if loop["meter"] != a.meter:
        s.set_meter(loop["meter"])  # the beat and the other lanes follow
        asked, word = _loop_lane(s, loop)
    _play_sound(s, loop["sound"], loop["name"])
    s.arrangement = asked
    s.show_notes()
    s.push_pattern_undo(before)
    s.open_loop_edit(loop["name"])
    if loop["drums"]:
        s.active_slot = None
        s.open_loop_edit(loop["name"], s.DRUM_LANE)
    if pair is not None:
        with s.other_hand():
            _to_main_lane(s)
            _play_sound(s, pair["sound"], pair["name"])
            own = loop_window(pair["lane"], s.arrangement.bars)
            s.arrangement = replace(s.arrangement, **own)
            s.open_loop_edit(pair["name"])
        apart = f" · the other hand holds “{_title(s, pair['name'])}”"
    s.save()
    said = f"Editing the loop “{_title(s, loop['name'])}”{where}: every change saves"
    said += " to it" + (f" · {word}" if word else "") + apart
    if rest := loops.rest_bars(loop):
        on = loop["lane"]["bars"]
        said += f" · bars 1–{on} of {on + rest} played: → Song has them all"
    return svc.land_on(request, "perform", said + ". Done ends it; Ctrl+Z too.")


@router.post("/loop/edit/done")
def loop_edit_done(request: Request, form: StrForm, svc: Svc) -> Response:
    """Done: the grid stops editing the saved loop — it keeps every edit
    made, and the notes stay on the grid as the working loop's."""
    s: StudioState = svc.state
    name = s.end_loop_edit()
    if name is None:
        return svc.toast("No saved loop is open on the grid.")
    if (s.loop_edit_of(s.DRUM_LANE) or {}).get("name") == name:
        s.end_loop_edit(s.DRUM_LANE)  # the beat it carries, with it
    return with_toast(
        HTMLResponse(""),
        f"“{_title(svc.state, name)}” is saved. The grid is the working loop again.",
    )


@router.post("/loop/quantise")
@pattern_edit
def loop_quantise(request: Request, form: StrForm, svc: Svc) -> Response:
    """Quantise: the loop's notes as played placed on its grid again
    (`loops.place`) at `steps` a bar (the meter's step choices: the rate)
    and `strength` 0-100 — 0 "as played", each note in the step it began
    in; 100 every note on its nearest step. Never destructive: the notes as
    played stay as they were, and placing again starts from them (an edit
    made on the grid is replaced: the button says so first). A loop open on
    the grid is placed there too, one pattern undo step."""
    s: StudioState = svc.state
    got = _loop_named(svc, form)
    if isinstance(got, Response):
        return got
    loop = loops.load(s.data_dir, got)
    if loop is None:
        return svc.toast("That loop is gone.")
    if not loop["played"]:
        return svc.toast("That loop has no notes as played to place again.")
    m = loop["meter"]
    try:
        steps = int(form.get("steps") or loop["lane"]["steps_per_bar"])
        strength = int(form.get("strength") or loop["quantise"])
    except ValueError:
        return svc.toast("Quantise needs a rate and a strength.")
    if steps not in _meter.step_choices(m) or not 0 <= strength <= 100:
        return svc.toast("Quantise needs a rate and a strength.")
    if loop["free"] is not None:  # free record's: its bars as shaped, its timing kept
        bars = loop["lane"]["bars"]
        if bars * steps > limits.MAX_GRID_STEPS:
            return svc.toast("Quantise needs a rate and a strength.")
        swing = loop["free"].get("swing") or 0.0
        lane = loops.place_free(loop["played"], m, bars, steps, strength, swing)
    else:
        took = max(n[0] + n[1] for n in loop["played"]) / _meter.bar_beats(m)
        bars = loops.grid_bars(max(loop["lane"]["bars"], math.ceil(took - 1e-6)), steps)
        lane = loops.place(loop["played"], m, bars, steps, strength)
    lane.setdefault("note_nudge", {})  # (placed on the steps: no timing inside one)
    lane.setdefault("note_feel", {})  # (... nor a note's own feel)
    loops.update(s.data_dir, got, arr=lane, quantise=strength, edited=False)
    e = s.loop_edit_of()
    if e is not None and e["name"] == loop["name"]:
        s.arrangement = replace(s.arrangement, **lane)
        s.loop_edit_synced()
        s.save()
    rate = loops.rate_word(m, steps)
    how = "as played" if strength == 0 else f"quantise {strength}%"
    return with_toast(HTMLResponse(""), f"“{_title(s, got)}”: {rate}, {how}.")


def _loop_lanes(s: StudioState, loop: dict, arr: dict) -> list[dict]:
    """A saved loop's note lanes as the song takes a loop's (`state
    ._loop_lanes`' shape): the main lane — its notes in the loop's sound,
    with the main lane's FX and curves — then each other lane of its sound
    that plays (a following one as the notes it plays). No sound kept: the
    session's patch plays it."""
    sound = loop["sound"]
    patch, extras = sound if sound else (s.patch, None)
    extras = extras or {}
    main = song_bridge.main_lane(
        patch.to_json(),
        arr,
        {"fx": extras.get("main_fx") or [], "gain": 1.0},
        extras.get("curves") or {},
    )
    grid = Arrangement(**schema.conform(arr, schema.nodes().ARRANGEMENT))
    others = [materialise(lay, grid) for lay in extras.get("layers") or []]
    return [
        main,
        *(
            song_bridge.layer_lane(lay)
            for lay in others
            if lay.get("patch") and lay.get("cells")
        ),
    ]


def _pair_lanes(s: StudioState, pair: dict, arr: dict) -> list[dict]:
    """`_loop_lanes` of the other hand's loop, beside the first's: every one
    a layer, its main lane written from its own arrangement `arr`."""
    main, *others = _loop_lanes(s, pair, arr)
    return [main | {"role": "layer", "curves": {}, "arr": arr}, *others]


def _beat_arr(s: StudioState, pattern: dict, bpm: float) -> Arrangement:
    """The working loop with `pattern` (a drum PATTERN) on its drum lane at
    `bpm`: what a beat sounds like through the session's kit. Nothing in
    the session is touched."""
    lane = s.pattern_fields(pattern)
    return replace(s.arrangement, **lane, drum_vel={}, bpm=bpm)


def _render_loop(svc, loop: dict, bpm: float | None = None, *, once=False):
    """A loop rendered as it is — a loop of notes: its synths, on its
    clock, key and sound (`svc.render("perform", arrangement=, parts=
    ("synth",))`); a beat: the Drums view's render of it through the
    session's kit — at its own tempo, or `bpm`; `once`: one pass of it,
    whatever rests by chance. The `RenderResult`, or the toast."""
    s: StudioState = svc.state
    own = loop["key"]["bpm"]
    if loop["kind"] == "idea":
        return svc.toast(_IDEA)
    try:
        if loop["kind"] == "beat":
            return svc.render(
                "drums",
                arrangement=_beat_arr(s, loop["beat"], bpm or own),
                once=once,
            )
        return svc.render("perform", **_loop_args(s, loop, bpm), once=once)
    except RenderError as err:
        return svc.toast(str(err))


def _loop_args(s: StudioState, loop: dict, bpm: float | None) -> dict:
    """How a loop of notes renders (`_render_loop`): `svc.render("perform",
    ...)`'s arguments — its lane on its clock and key at its own tempo or
    `bpm`, the synths (and the beat it carries), in its sound."""
    arr, _word = _loop_lane(s, loop)
    sound = loop["sound"]
    heard = {"patch": sound[0], "chain": sound[1], "mix": True} if sound else {}
    arr = replace(arr, bpm=bpm or loop["key"]["bpm"])
    parts = ("synth", "drums") if loop.get("drums") else ("synth",)
    return {"arrangement": arr, "parts": parts, **heard}


def _keys_gain(
    svc, loop: dict, made, bpm: float | None = None, *, once=False
) -> float | None:
    """The dB that plays `made` (`_render_loop`'s render of `loop`) at the
    keys' level — where the key bus put the same notes (`keylevel`) — or
    None: a beat, or no notes."""
    if loop["kind"] != "notes":
        return None
    args = _loop_args(svc.state, loop, bpm)
    inp = svc.render_inputs("perform", **args, once=once)
    return keylevel.playback_db(inp, made)


def _bounce(svc, loop: dict) -> str | Response:
    """The loop rendered into a clip, one pass of it: its own bars
    (`loop_bounce`, `_render_loop`). The clip's name, or the toast."""
    s: StudioState = svc.state
    made = _render_loop(svc, loop, once=True)
    if isinstance(made, Response):
        return made
    bars = loops.bars_of(loop)
    kept = free_clip_name(s.data_dir, loop["name"])
    meta = {"bpm": loop["key"]["bpm"], "bars": bars, "source": f"loop: {loop['name']}"}
    # a loop's audio is at the keys' level, as a take's
    gain = _keys_gain(svc, loop, made, once=True)
    audio = made.audio() * (10 ** (gain / 20) if gain is not None else 1.0)
    save_clip(s.data_dir, kept, audio, meta=meta, cap=limits.MAX_KEY_TAKE_SECONDS)
    return kept


@router.post("/loop/song")
def loop_song(request: Request, form: StrForm, svc: Svc) -> Response:
    """→ Song: the loop as a new last section of its bars — `as=pattern`
    (the default): its notes a pool pattern on a synth track that plays its
    sound (its other lanes too; a track already playing that sound is
    reused: `song_bridge.add_lanes_section`), a beat its pattern on the
    drums track, one that carries a beat both (the section as long as the
    two together); `as=audio`: its audio (the take; a loop with none is
    bounced first, and the clip is its audio from then on — one that
    carries a beat is bounced each time, `loops.audio_of`) as a take from
    the section's first bar on an audio track. The first loop into an empty
    song sets its tempo and key. One song undo step.

    Where (a drag from the drawer — songdrag.js): `section_id` +
    `track_id` (+ `at_bar`, the bar of the pass under the pointer) puts its
    main lane — or a beat — on that lane as a pattern, played by the
    track's own sound (from that bar to the section's end; bar 0 fills
    it); `at_section` makes the new section there in the running order.
    Asked, not refused (`tosong.Ask`): past the 8 synth tracks, which track
    takes a lane (`onto`); and a plain → Song that the song holds already,
    whether to place it again (`again`).

    `layer=1` + `section_id` (+ `at_bar`; the Song page's shelf, a drop
    under the lanes): over what that section plays, on a lane of its own
    (`_layered`). `as=auto`: its notes, or its audio when it has none — a
    loop with no notes always goes in as its audio, whatever was asked: a
    section of nothing is no loop. Its audio follows the song's tempo and
    goes round to the section's end (`tosong.place_audio`)."""
    s: StudioState = svc.state
    got = _loop_named(svc, form)
    if isinstance(got, Response):
        return got
    loop = loops.load(s.data_dir, got)
    if loop is None:
        return svc.toast("That loop is gone.")
    if loop["kind"] == "idea":
        return svc.toast(_IDEA)
    at_track = sm.track_index(s.song, form.get("track_id", ""))
    on = s.song["tracks"][at_track]["kind"] if at_track is not None else ""
    # on the drums track, one that carries a beat is its beat
    loop, on_audio = loops.on_lane(loop, on == "drums"), on == "audio"
    name, beat = loop["name"], loop["kind"] == "beat"
    silent = not beat and not loop["lane"]["cells"]
    audio = form.get("as") == "audio" or on_audio
    if silent and not audio:
        if not (loop["take"] and clips_exist(s, loop["take"])):
            return svc.toast(f"“{name}” has no notes, and its audio is gone.")
        if at_track is not None:
            return svc.toast(
                f"“{name}” has no notes, only audio: drop it on an audio track, "
                "or under the tracks for one of its own."
            )
        audio = True
    title = looplib.titles(s.data_dir).get(name, name)
    layer = bool(form.get("section_id")) and (form.get("layer") == "1" or on_audio)
    lane_drop = bool(form.get("track_id")) and not audio and not layer
    at_section = _int_or_none(form.get("at_section"))
    # the loop as an arrangement, conformed as the song keeps one
    arr = tosong.loop_arr(loop)
    clip = loops.audio_of(loop) if audio else None
    if audio and not (clip and clips_exist(s, clip)):
        made = _bounce(svc, loop)
        if isinstance(made, Response):
            return made
        if not loop["drums"]:
            loops.update(s.data_dir, name, take=made)  # its audio from now on
        clip = made
    turns = tosong.audio_turns(s.data_dir, loop, clip) if audio else {}
    said: list[str] = []
    # `loop-placed`: where it went (the page shows it; the jam plays it)
    placed: dict = {}
    # a take longer than the loop's grid: the bars after it, a section each
    rest, rest2, pair, apart = [], [], None, ""
    if not (audio or beat or lane_drop):
        rest = _rest_of(s, loop)
        pair, apart = _pair_on_grid(s, loop)  # the other hand's, beside it
        rest2 = _rest_of(s, pair) if pair else []
        if len(rest2) > len(rest):  # it played on after this one stopped
            silent = loops.place([], loop["meter"], arr["bars"], arr["steps_per_bar"])
            rest += [silent] * (len(rest2) - len(rest))

    def part_of(own: dict, more: dict) -> dict:
        return schema.conform(
            {**own, **more, "note_chance": {}}, schema.nodes().ARRANGEMENT
        )

    def change(song: dict) -> None:
        if not song["sections"]:
            # (a loop keeps no tuning of its own: it plays in the session's)
            song |= tosong.song_wide(arr | {"tuning": s.arrangement.tuning})
        index = song_bridge.pattern_index(song)
        try:
            if lane_drop:
                said.append(_onto_lane(s, song, index, form, loop, arr, title))
                placed.update(section=form["section_id"], tracks=[form["track_id"]])
                return
            if layer:
                text, tids = _layered(
                    s, song, index, form, loop, arr, title, clip, turns, pair
                )
                said.append(text)
                placed.update(section=form["section_id"], tracks=tids)
                return
            if audio:
                sid = song_bridge.add_audio_section(
                    song, name, turns["turn"], loop["meter"], clip, **turns
                )
                if at_section is not None:
                    sm.move_section(song, sid, at_section)
                how = "as audio on an audio track, in the song's tempo"
            elif beat:
                sid = song_bridge.add_scene_section(
                    song,
                    index,
                    name,
                    [],
                    loop["beat"],
                    # a single loop takes the song's tempo, as notes do
                    **_scene_clock(s, loop["meter"], song["bpm"]),
                    at=at_section,
                )
                how = "as a beat on the drums track"
            else:
                parts = [arr] + [part_of(arr, more) for more in rest]
                lanes = [_loop_lanes(s, loop, part) for part in parts]
                if pair is not None:
                    own = schema.conform(  # its bars: the section's
                        tosong.loop_arr(pair) | loop_window(pair["lane"], arr["bars"]),
                        schema.nodes().ARRANGEMENT,
                    )
                    theirs = [own] + [part_of(own, more) for more in rest2]
                    for mine, part in zip(lanes, theirs, strict=False):
                        mine += _pair_lanes(s, pair, part)
                sids = [
                    song_bridge.add_lanes_section(
                        song,
                        index,
                        f"{name} {k + 1}" if rest else name,
                        part,
                        lanes[k],
                        s.curves,
                        onto=tosong.onto_of(form),
                        at=None if at_section is None else at_section + k,
                    )
                    for k, part in enumerate(parts)
                ]
                sid = sids[0]
                how = "as a pattern on a track with its sound"
                if loop["drums"]:
                    for one in sids:
                        _carried(s, song, index, one, loop)
                    if not rest:  # until its notes and its beat come round
                        whole = song["sections"][sm.section_index(song, sid)]
                        whole["bars"] = min(
                            loops.bars_of(loop), limits.MAX_SECTION_BARS
                        )
                    how += ", its beat on the drums track"
                if pair is not None:
                    how += ", the other hand's on its own"
        except song_bridge.TrackCap as err:
            raise tosong.cap_ask(song, err, form) from None
        plain = at_section is None and form.get("again") != "1"
        if plain and not rest and (twin := tosong.already(song, sid)) is not None:
            raise tosong.already_ask(song, twin, title, form)
        n = sm.section_index(song, sid) + 1
        placed.update(section=sid, scene=True)
        if rest:
            total = sum(song["sections"][n - 1 + k]["bars"] for k in range(len(sids)))
            said.append(
                f"Added “{title}” to the song as patterns on a track with its "
                f"sound: sections {n}–{n + len(rest)}, every one of the "
                f"{plural(total, 'bar')} you played."
            )
            return
        bars = plural(song["sections"][n - 1]["bars"], "bar")
        said.append(f"Added “{title}” to the song {how}: section {n}, {bars}{apart}.")

    where = "on a track of" if lane_drop or layer else "to"
    try:
        label = f"add loop “{title}” {where} the song"
        then = lambda: {"loop-placed": placed}  # noqa: E731
        resp = commit_song(svc, change, label=label, then=then)
    except tosong.Ask as ask:
        return tosong.ask_response("/loop/song", ask)
    return with_toast(resp, said[0]) if resp.status_code == 200 and said else resp


def _int_or_none(raw) -> int | None:
    raw = str(raw or "").strip()
    return int(raw) if raw.isascii() and raw.isdigit() and len(raw) <= 4 else None


def _scene_clock(s: StudioState, meter: str, bpm: float) -> dict:
    """A section's clock and kit for `add_scene_section`: `meter`, `bpm`,
    the session's kit and drum bus (what plays a beat on Perform)."""
    return {
        "meter": meter,
        "bpm": bpm,
        "kit": asdict(s.arrangement),
        "fx_drums": s.fx_drums,
        "curves": s.curves,
    }


def _carried(s: StudioState, song: dict, index: dict, sid: str, loop: dict) -> str:
    """The beat `loop` carries on the drums track of section `sid`."""
    return song_bridge.add_beat(
        song,
        index,
        sid,
        loop["name"],
        loop["drums"],
        kit=asdict(s.arrangement),
        fx_drums=s.fx_drums,
    )


def _layered(
    s, song, index, form, loop, arr, title, clip, turns, pair
) -> tuple[str, list[str]]:
    """A loop over what section `section_id` plays, from `at_bar`: its
    notes on tracks that play its sound and are empty there (else new
    ones, named by the sound), a beat on the drums, its audio (`clip`,
    `turns`) on the audio lane named (`track_id`) or one of its own. The
    beat its notes carry goes on the drums only where they are silent here:
    what the section plays is never replaced.
    What the toast says, and the tracks it went on."""
    i = sm.section_index(song, form.get("section_id", ""))
    if i is None:
        raise sm.SongError("That section is gone.")
    sec = song["sections"][i]
    sid, was, bar = sec["id"], sec["bars"], _int_or_none(form.get("at_bar")) or 0
    gone = ""
    if clip and turns:
        name = looplib.shelf_name(loop["name"], title, _sound_name(loop))[0]
        take = tosong.place_audio(
            song, sid, form.get("track_id", ""), bar, clip, turns, loop["meter"], name
        )
        tids, n = [take["track_id"]], take.get("turns") or 1
        how = f" as audio, ×{n}" if n > 1 else " as audio"
    elif loop["kind"] == "beat":
        kit = asdict(s.arrangement)
        tids = [song_bridge.ensure_drums_track(song, kit, s.fx_drums)]
        if old := song["patterns"].get(sec["cells"].get(tids[0]) or ""):
            gone = f" It took the place of “{old['name']}” (Ctrl+Z brings it back)."
        data = song_bridge.beat_data(loop["beat"])
        if loop["meter"] != "4/4":
            data["meter"] = loop["meter"]
        own = f"{loop['name']} beat"
        pid = song_bridge.intern_pattern(song, index, "drums", own, data)
        tosong.place_on_lane(song, sid, tids[0], bar, pid)
        how = ""
    else:
        lanes = _loop_lanes(s, loop, arr)
        if pair is not None:
            own = schema.conform(
                tosong.loop_arr(pair) | loop_window(pair["lane"], arr["bars"]),
                schema.nodes().ARRANGEMENT,
            )
            lanes += _pair_lanes(s, pair, own)
        tids = song_bridge.layer_lanes(
            song,
            index,
            sid,
            loop["name"],
            arr,
            lanes,
            s.curves,
            at=bar,
            onto=tosong.onto_of(form),
        )
        how = ""
        if loop["drums"]:
            kit = next((t["id"] for t in song["tracks"] if t["kind"] == "drums"), "")
            if sec["cells"].get(kit):
                gone = " Its beat stayed out: this section has one (drop it on the "
                gone += "drums track to use it)."
            else:
                drums = _carried(s, song, index, sid, loop)
                if bar:
                    sm.set_span(song, sid, drums, bar, sec["bars"] - bar)
                tids = [*tids, drums]
    on = ", ".join(song["tracks"][sm.track_index(song, t)]["name"] for t in tids)
    at = f", from bar {bar + 1}" if bar else ""
    if sec["bars"] > was:
        gone += f" The section grew to {plural(sec['bars'], 'bar')} to hold it."
    return f"“{title}”{how} in “{sec['name']}”{at}, on {on}.{gone}", tids


def _sound_name(loop: dict) -> str:
    return loop["sound"][0].name if loop["sound"] else ""


def _onto_lane(s, song, index, form, loop, arr, title) -> str:
    """A loop dropped on a lane (`section_id`, `track_id`, `at_bar`): its
    main lane's notes — or its beat — a pool pattern in that cell, from
    the bar under the pointer to the section's end, in the track's own
    sound. What the toast says."""
    sid, tid = form.get("section_id", ""), form.get("track_id", "")
    i, j = sm.section_index(song, sid), sm.track_index(song, tid)
    if i is None or j is None:
        raise sm.SongError("That track is gone.")
    track = song["tracks"][j]
    beat = loop["kind"] == "beat"
    if track["kind"] != ("drums" if beat else "synth"):
        what = "A beat goes on the drums" if beat else "Notes go on a synth track"
        raise sm.SongError(f"{what}, not on {track['name']}.")
    meter = loop["meter"]
    if beat:
        data = song_bridge.beat_data(loop["beat"])
        kind, own = "drums", f"{loop['name']} beat"
    else:
        data = song_bridge.note_data(arr, arr["cells"])
        kind, own = "notes", f"{loop['name']} {track['name']}"
    if meter != "4/4":
        data["meter"] = meter
    pid = song_bridge.intern_pattern(song, index, kind, own, data)
    bar = _int_or_none(form.get("at_bar")) or 0
    at = tosong.place_on_lane(song, sid, tid, bar, pid)
    sec = song["sections"][i]
    where = f"from bar {at + 1} of" if at else "in"
    plays = (track.get("patch") or {}).get("name") or "its sound"
    sound = "" if beat else f", played by its sound ({plays})"
    return f"“{title}” on {track['name']} {where} “{sec['name']}”{sound}."


@router.post("/loop/rename")
def loop_rename(request: Request, form: StrForm, svc: Svc) -> Response:
    """Rename a loop (the prompt, or `new`) — or a take no loop names yet
    (`take=`: its loop is made first). The clip of its audio keeps its own
    name; a loop open on the grid stays open under the new one."""
    s: StudioState = svc.state
    new = (prompt_value(request) or form.get("new", "")).strip()
    if not new:
        return svc.toast("A loop needs a name.")
    old = _loop_named(svc, form)
    if isinstance(old, Response):
        return old
    kept = loops.rename(s.data_dir, old, new)
    if kept is None:
        return svc.toast(f"There is already a loop called “{new}”.")
    s.rename_loop_edits(old, kept)
    s.slots_renamed(old, kept)  # Perform's launcher holds it by its name
    return HTMLResponse("")


@router.post("/loop/delete")
def loop_delete(request: Request, form: StrForm, svc: Svc) -> Response:
    """✕: the loop is deleted — with `audio=1` (the Loops list's ✕) its
    audio too, the take clip, unless the song, the grid or another loop uses it
    (it then stays in the clip library, and the toast says so). A loop
    open on the grid stops being edited; its notes stay on the grid."""
    s: StudioState = svc.state
    name = loops.loop_safe(form.get("name", "").strip())
    loop = loops.load(s.data_dir, name)
    if loop is None or not loops.delete(s.data_dir, name):
        return svc.toast("That loop is gone.")
    s.end_loop_edits(name)
    s.slots_renamed(name, None)  # its slots in Perform's launcher are empty now
    take = loop["take"]
    if form.get("audio") != "1" or not take or not clips_exist(s, take):
        return HTMLResponse("")
    if take in s.clip_usage():
        return with_toast(
            HTMLResponse(""),
            f"Deleted the loop “{name}”. Its audio, “{take}”, is in use: it stays "
            "in the clip library.",
        )
    delete_clip(s.data_dir, take)
    return HTMLResponse("")


def clips_exist(s: StudioState, name: str) -> bool:
    return (clip_dir(s.data_dir) / f"{clip_safe(name)}.wav").is_file()


# --- the Loops panel: ★, tags, ▶ in time, beats --------------------------------------


def _title(s: StudioState, name: str) -> str:
    """What the lists call loop `name` (`looplib.titles`: a name the clock
    gave shows what the loop is)."""
    return looplib.titles(s.data_dir).get(name, name)


@router.post("/loop/star")
def loop_star(request: Request, form: StrForm, svc: Svc) -> Response:
    """★: a loop is a favourite, or no longer (the panel's ★ filter lists
    them). A take or a bank slot is kept as a loop first (`_loop_named`)."""
    s: StudioState = svc.state
    got = _loop_named(svc, form)
    if isinstance(got, Response):
        return got
    loop = loops.load(s.data_dir, got)
    if loop is None:
        return svc.toast("That loop is gone.")
    loops.update(s.data_dir, got, star=not loop["star"])
    return HTMLResponse("")


@router.post("/loop/tag")
def loop_tag(request: Request, form: StrForm, svc: Svc) -> Response:
    """# tags: the loop's tags are the words of the prompt (or `tags`) —
    lower case, no "#", each once (`loops.clean_tags`); none clears them.
    A take or a bank slot is kept as a loop first."""
    s: StudioState = svc.state
    got = _loop_named(svc, form)
    if isinstance(got, Response):
        return got
    words = prompt_value(request) or form.get("tags", "")
    loops.update(s.data_dir, got, tags=loops.clean_tags(words))
    return HTMLResponse("")


@router.post("/loop/preview")
def loop_preview(request: Request, form: StrForm, svc: Svc) -> Response:
    """▶ in time (loopspanel.js): the audio a row plays, named by
    `X-Preview-Url`, which the page starts on the next bar line of what
    plays. `bpm`: the tempo of what plays (none when nothing does). At the
    loop's own tempo — or with nothing playing — its audio: the take, or,
    for a loop that has none, a render of it made now and kept as its
    audio from then on (`_bounce`: the clip library holds it, the row's ▶
    plays it next time without asking). At another tempo, a render of its
    notes (or its beat) at that tempo, from the render cache
    (`/preview/{key}.wav`): in time and in tune, where the take's audio
    would drift or, sped up, change key; so is a loop that carries a beat at
    any tempo (its take is the keys alone). A bank slot (`slot`) is rendered
    through the session's kit at the tempo asked, or the loop's."""
    s: StudioState = svc.state
    bpm = _number(form.get("bpm", ""), *limits.BPM_RANGE)
    if _banked(form):
        pattern = _bank_slot(svc, form)
        if pattern is None:
            return svc.toast("That bank slot is empty.")
        try:
            made = svc.render(
                "drums", arrangement=_beat_arr(s, pattern, bpm or s.arrangement.bpm)
            )
        except RenderError as err:
            return svc.toast(str(err))
        return HTMLResponse("", headers={"X-Preview-Url": f"/preview/{made.key}.wav"})
    got = _loop_named(svc, form)
    if isinstance(got, Response):
        return got
    loop = loops.load(s.data_dir, got)
    if loop is None:
        return svc.toast("That loop is gone.")
    own = bpm is None or abs(bpm - loop["key"]["bpm"]) < 0.01
    if own and not loop["drums"]:  # (one that carries a beat: always rendered)
        clip = loop["take"]
        if not (clip and clips_exist(s, clip)):
            made = _bounce(svc, loop)
            if isinstance(made, Response):
                return made
            loops.update(s.data_dir, got, take=made)  # its audio from now on
            clip = made
        url = f"/clip/{quote(clip_safe(clip))}.wav"
    else:
        made = _render_loop(svc, loop, bpm)
        if isinstance(made, Response):
            return made
        # (at the keys' level, as its take plays)
        gain = _keys_gain(svc, loop, made, bpm)
        return _heard(f"/preview/{made.key}.wav", gain)
    return _heard(url)


def _heard(url: str, gain: float | None = None) -> Response:
    """▷'s answer: what the page plays, and the gain it plays it at."""
    more = {} if gain is None else {"X-Preview-Gain": str(gain)}
    return HTMLResponse("", headers={"X-Preview-Url": url, **more})


@router.post("/loop/beat")
@pattern_edit
def loop_beat(request: Request, form: StrForm, svc: Svc) -> Response:
    """Open a beat on the drum grid: a beat loop (`name`) or a Drums bank
    slot (`slot`, loaded as the bank loads one: the active slot follows) —
    the drum lane only, the notes, sound and tempo stay; one pattern undo
    step. On Perform it takes over at the loop's wrap, as a launch does;
    from another page it lands on Perform."""
    s: StudioState = svc.state
    if form.get("lib", "").strip() and not form.get("slot", "").strip():
        # a beat of the old beat library (the Kit page does not list it)
        pattern = s.load_drum_pattern(form.get("lib", "").strip())
        if pattern is None:
            return svc.toast("That beat is gone.")
        s.end_loop_edit(s.DRUM_LANE)  # the library's beat now, not a loop's
        said = pattern.get("name") or "the beat"
    elif form.get("slot", "").strip():
        pattern = _bank_slot(svc, form)
        if pattern is None or not s.bank_load(int(form.get("slot"))):
            return svc.toast("That bank slot is empty.")
        said = pattern.get("name") or "the beat"
    else:
        got = _loop_named(svc, form)
        if isinstance(got, Response):
            return got
        loop = loops.on_lane(loops.load(s.data_dir, got), True)
        if loop is None or loop["kind"] != "beat":
            return svc.toast("That beat is gone.")
        before = s.pattern_snapshot()
        s.apply_pattern(loop["beat"])
        s.active_slot = None
        # (open on the drum lane — an edit of the beat saves to it,
        # as a loop's of notes does on its lane; the step undone ends it)
        s.push_pattern_undo(before)
        s.open_loop_edit(got, s.DRUM_LANE)
        said = _title(s, got)
    s.save()
    say = f"“{said}” is on the drum grid. Ctrl+Z takes it back."
    view = svc.view_of(request)
    # the Kit page has the grid too (its Beats ▸ opens beats here)
    if view not in ("perform", "drums"):
        return svc.land_on(request, "perform", say)
    try:
        trig = json.loads(svc.preview_trigger(view=view)["HX-Trigger"])
    except RenderError as err:
        return svc.toast(str(err))
    trig["preview-ready"]["queue"] = True  # at the wrap, as a launch
    trig["studio-toast"] = {"message": say}
    return HTMLResponse("", headers={"HX-Trigger": json.dumps(trig)})


@router.post("/loop/beat/keep")
def loop_beat_keep(request: Request, form: StrForm, svc: Svc) -> Response:
    """✚ Keep this beat (Perform's drum rack): the drum grid's beat as a
    beat loop in the Loops, named from what it is ("Techno beat · 124 ·
    1b": the bank slot it came from, else the generator's style) — or, the
    Kit page's ✚ Save beat (the page's only save), the
    `name` posted, "… 2" when a loop has it (never written over). A beat a
    loop already holds is not kept twice."""
    s: StudioState = svc.state
    a = s.arrangement
    if not a.drums:
        return svc.toast("The drum grid is empty: nothing to keep.")
    slot = s.active_slot
    held = s.drum_bank[slot] if slot is not None and slot < len(s.drum_bank) else None
    asked = form.get("name", "").strip()[: limits.MAX_NAME_CHARS]
    word = asked or (held or {}).get("name") or (s.beat_style or "beat").capitalize()
    pattern = s.pattern_from_arrangement(word)
    want = loops.beat_key(pattern)
    for row in loops.listing(s.data_dir):
        if row["beat_key"] == want:
            said = f"That beat is in the Loops already: “{row['title']}”."
            return with_toast(HTMLResponse(""), said)
    key = {"bpm": a.bpm, "root": a.root, "scale_name": a.scale_name}
    name = (
        loops.free_name(s.data_dir, loops.loop_safe(asked))
        if asked
        else loops.auto_name(s.data_dir, word, {}, key, a.drum_bars, beat=True)
    )
    try:
        kept = loops.save_beat(s.data_dir, name, pattern, a)
    except OSError as err:
        return svc.toast(str(err))
    return with_toast(HTMLResponse(""), f"Kept the beat “{kept}” in the Loops.")


@router.post("/loop/board-list")
def board_list(request: Request, svc: Svc) -> Response:
    from fastapi.responses import JSONResponse

    fields = (
        "name",
        "title",
        "kind",
        "star",
        "tags",
        "sound",
        "bars",
        "bpm",
        "root",
        "scale",
    )
    return JSONResponse(
        [
            {k: row[k] for k in fields}
            for row in loops.listing(svc.state.data_dir)
            if row["kind"] in ("notes", "beat") and row["notes"]
        ]
    )


@router.post("/loop/board-render")
def board_render(request: Request, form: StrForm, svc: Svc) -> Response:
    """Freeze a new clip at board tempo without modifying the source pattern."""
    s = svc.state
    name = form.get("name", "")
    if form.get("take"):
        name = loops.of_take(s.data_dir, clip_safe(form["take"]))
    loop = loops.load(s.data_dir, name) if name else None
    bpm = _number(form.get("bpm", ""), *limits.BPM_RANGE)
    if not loop or loop["kind"] not in ("notes", "beat") or not bpm:
        return svc.toast("Choose an available note loop or beat.")
    if form.get("meter") != loop["meter"]:
        return svc.toast("Match the loop meter before loading it.")
    if form.get("current") == "1" and loop["kind"] == "notes":
        loop = dict(loop, sound=None)
    loop = dict(loop, key=dict(loop["key"], bpm=bpm))
    clip = _bounce(svc, loop)
    if isinstance(clip, Response):
        return clip
    bars = loops.bars_of(loop)
    return HTMLResponse(
        "", headers={"X-Clip-Name": quote(clip), "X-Board-Bars": str(bars)}
    )


@router.post("/loop/board-effect")
def board_effect(request: Request, form: StrForm, svc: Svc) -> Response:
    from ..board_fx import MODES, transform
    from ..clips import load_clip

    directory = svc.state.data_dir
    name = form.get("clip", "")
    mode = form.get("effect", "")
    bpm = _number(form.get("bpm", ""), *limits.BPM_RANGE)
    bars = _number(form.get("bars", ""), 1, 512)
    if not name or mode not in MODES or not bpm or not bars or not bars.is_integer():
        return svc.toast("Choose a recorded loop and effect.")
    loaded = load_clip(directory, name)
    if not loaded:
        return svc.toast("The recording is missing.")
    audio, sr = loaded
    if not 64 <= len(audio) <= limits.MAX_LOOPER_SECONDS * sr or sr < 8000:
        return svc.toast("This clip is outside the loop editor limits.")
    edited = transform(audio, sr, int(bars), mode)
    kept = free_clip_name(directory, f"{mode} {name}")
    save_clip(
        directory,
        kept,
        edited,
        sr=sr,
        cap=limits.MAX_LOOPER_SECONDS,
        meta={"source": f"{mode} of {name}", "bpm": bpm, "bars": int(bars)},
    )
    return HTMLResponse(
        "", headers={"X-Clip-Name": quote(kept), "X-Board-Bars": str(int(bars))}
    )
