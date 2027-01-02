"""The sampler instrument: turn a clip or a render into a playable sound,
and chop it into slices across the keys (`samplerview.py`, the engine's
`synthlab/sampler.py`).

Making a sampler sound is a load (like Use): "Before last load" and one
undo step get the outgoing patch, and the page lands on Synths. Chop and
slice edits are patch edits (one undo step each) answered like a panel
post: the preview, plus the regions that moved (the sampler block among
them).

● Record sample (`/fragment/sampler/record`, static/samplerec.js) is a mic
take timed to the session's bpm: the browser counts a bar in, records the
bars chosen, cuts the take to the downbeat and posts it; it is kept in the
clip store and then used exactly as "Use as sampler" uses a clip."""

from __future__ import annotations

import json
import math
import re
import time
import wave
from dataclasses import replace

from fastapi import Request, Response
from fastapi.responses import HTMLResponse

from ... import params, sampler, sfz
from ...audio import read_pcm16
from ...sequencer import midi
from .. import fxrack, limits
from .. import samplerview as sv
from ..clips import free_clip_name, load_clip, save_clip
from ..render import RenderError
from ..routing import (
    OutsideLock,
    RawForm,
    SfzUpload,
    StrForm,
    Svc,
    TakeUpload,
    lock_free,
    render_outside_lock,
    studio_router,
)
from ..service import StudioService
from ..state import StudioState
from ..words import plural
from .macros import param_rows_oob

router = studio_router()


def adopt_audio(
    request: Request,
    svc: Svc,
    audio,
    sr: int,
    name: str,
    chop: str = "",
    *,
    fields: dict | None = None,
    root: int | None = None,
    say: str = "",
    land: str = "editor",
    kind: str = "",
    baked: bool = False,
) -> Response:
    """Store `audio` and make it the edited sound, landing on Synths.
    `chop` is "" (the whole sample), "transients", or a slices string
    (`sampler.format_slices`: the Sample Lab's one-per-beat / per-bar).
    `fields` are Patch fields set on top of the fresh sampler sound (the
    Lab's vocal instrument: start, loop, root, formant mode — clamped like
    any patch); `root` is the root to fall back on when the sample has no
    sure pitch of its own (the song's key); `say` is a toast to land with;
    `land` the page it lands on (a keys take "→ Perform" as a sample lands
    on Perform, whose grid then plays it); `kind` the toast's kind; `baked`
    is for audio this layer just rendered, its rack and curves in it."""
    s: StudioState = svc.state
    if sv.silent(audio):
        return svc.toast("That audio is silent: nothing to sample.")
    sid = sampler.save(s.sample_dir, audio, sr)
    found = sv.detected_root(sid)
    patch = sv.sampler_patch(sid, name, found if found is not None else root)
    if chop == "transients":
        patch, _note = sv.chop(patch, "transients")
    elif chop:
        patch = replace(patch, sampler_slices=sampler.clean_slices(chop))
    if fields:
        patch = params.clamp(replace(patch, **fields))
    with s.sound_step():  # one undo step
        s.load_sound(patch, label=name)
        if baked:
            _baked_in(s)
    s.save()
    return svc.land_on(request, land, say, kind=kind)


def _baked_in(s: StudioState) -> None:
    """The edited layer's own rack and drawn curves are in the sample it was
    just given: both go, or they would be applied a second time (a drawn
    bend bent the take again). Inside the load's `sound_step`, so its one
    Ctrl+Z brings them back. The master rack and the other layers stay."""
    # (the chain as stored, so `fx_chain` keeps the same list)
    s.fx_chain("layer")[:] = []
    s.curves = {}


@router.get("/sampler/live/{sid}.bin")
@lock_free
def sampler_live(sid: str, request: Request) -> Response:
    """The live voice's sampler buffers (`sampler.live_payload`): the
    prepared sources a key reads, for the query `sampler.live_url` wrote.
    Content-addressed — the id is the audio — so immutable. Lock-free: it
    reads only the sample store, which locks itself."""
    # a sample this machine doesn't hold (a project.json imported without
    # its audio) is a 404, never an empty payload: the answer is cached for
    # good, so "nothing to play" would outlive the sample's arrival (the
    # bundle imported afterwards) and the live keys stayed silent
    if not sampler.valid_id(sid) or sampler.get(sid) is None:
        return Response(status_code=404)
    st = sampler.live_settings(dict(request.query_params))
    # a zone map: every zone's sample, for the same reason
    if any(sampler.get(z) is None for z in sampler.zone_samples(st.zones)):
        return Response(status_code=404)
    try:
        payload = sampler.live_payload(sid, st)
    except ValueError:  # past LIVE_MAX_SAMPLES: live_ok never sends a key here
        return Response(status_code=413)
    return Response(
        payload,
        media_type="application/octet-stream",
        headers={"Cache-Control": "public, max-age=31536000, immutable"},
    )


@router.get("/sampler/piano/{instrument}.bin")
@lock_free
def sampler_piano(instrument: str, tuning: str = "natural") -> Response:
    """The keys' set of an instrument (`synthlab.kits.piano.live_payload`:
    its live layers, cut tails, int16), built once into the piano's folder.
    Named by `piano.LIVE_REV` in its URL (`sampler.live_url`), so immutable.
    Lock-free: a first build decodes every live file (seconds) and reads
    only the piano's folder. Not downloaded: a 404, never an empty payload,
    which would be cached for good. `tuning` "retuned" (its extras): the same
    samples, each zone's cents in the header."""
    from synthlab.kits import piano

    if instrument not in piano.INSTRUMENTS or not piano.ready(instrument):
        return Response(status_code=404)
    if tuning not in params.PIANO_TUNINGS or (
        tuning == "retuned" and not piano.extras_ready(instrument)
    ):
        return Response(status_code=404)
    return Response(
        piano.live_bytes(instrument, tuning),
        media_type="application/octet-stream",
        headers={"Cache-Control": "public, max-age=31536000, immutable"},
    )


@router.get("/sampler/piano/{instrument}/extras.bin")
@lock_free
def sampler_piano_extras(instrument: str) -> Response:
    """The piano's extras for the live keys (`piano.extras_payload`: the
    key-up noises and the string resonance, int16), built once beside the
    live set; named by `piano.LIVE_REV` (`sampler.extras_url`), so
    immutable. Lock-free, as the set. Not downloaded: a 404."""
    from synthlab.kits import piano

    if instrument not in piano.INSTRUMENTS or not piano.ready(instrument):
        return Response(status_code=404)
    if not piano.extras_ready(instrument):
        return Response(status_code=404)
    return Response(
        piano.extras_bytes(instrument),
        media_type="application/octet-stream",
        headers={"Cache-Control": "public, max-age=31536000, immutable"},
    )


@router.get("/sampler/piano/{instrument}/pedal/{rev}/{name}.wav")
@lock_free
def sampler_piano_pedal(instrument: str, rev: int, name: str) -> Response:
    """One of the piano's pedal noises (`piano.pedal_wav`: "D1", "D2" down,
    "U1", "U2" up) for pedalres.js, at Salamander's own volume. Named by
    `piano.LIVE_REV` (`sampler.pedal_url`), so immutable. Missing: a 404."""
    from synthlab.kits import piano

    if instrument not in piano.INSTRUMENTS or not piano.extras_ready(instrument):
        return Response(status_code=404)
    body = piano.pedal_wav(instrument, name)
    if body is None:
        return Response(status_code=404)
    return Response(
        body,
        media_type="audio/wav",
        headers={"Cache-Control": "public, max-age=31536000, immutable"},
    )


def _piano_card(svc: StudioService, **extra) -> str:
    """The piano card's HTML (in place, not out of band)."""
    tpl = svc.templates.get_template("fragments/piano_card.html")
    return tpl.render(piano=svc.piano_context(**extra))


@router.post("/fragment/piano/download")
@render_outside_lock
def fragment_piano_download(request: Request, svc: Svc) -> Response | OutsideLock:
    """Fetch the grand piano (`StudioService.pianos`: one at a time, its
    own thread, every file checked against its pinned SHA-256). Asking
    whether it is here stats each of its files, so the answer — the card,
    polling the job — is drawn with the studio lock released: it reads the
    job and the disk, never the session."""

    def run() -> Response:
        if svc.pianos.start() == "busy":
            return svc.toast("The piano is already downloading.")
        here = svc.pianos.state() is None
        return HTMLResponse(_piano_card(svc, just_ready=here))

    return OutsideLock(run)


PIANO_FIELDS = ("piano_release", "piano_resonance", "piano_pedal")


@router.post("/fragment/piano/set")
def fragment_piano_set(request: Request, form: StrForm, svc: Svc) -> Response:
    """The piano card's buttons: `piano_tuning` ("natural" / "retuned") and
    the three amounts (`PIANO_FIELDS`, 0..2), whichever the post carries.
    One undo step; the card comes back with the panel (its watch)."""
    s: StudioState = svc.state
    if not s.patch.sampler_instrument or not sv.sampling(s.patch):
        return Response(status_code=422)
    changes: dict = {}
    if "piano_tuning" in form:
        if form["piano_tuning"] not in params.PIANO_TUNINGS:
            return Response(status_code=422)
        changes["piano_tuning"] = form["piano_tuning"]
    for name in PIANO_FIELDS:
        if name in form:
            try:
                v = float(form[name])
            except ValueError:
                return Response(status_code=422)
            if not math.isfinite(v):
                return Response(status_code=422)
            changes[name] = min(2.0, max(0.0, v))
    if not changes:
        return Response(status_code=422)
    before = s.patch_snapshot()
    s.patch = replace(s.patch, **changes)
    s.push_undo_step(before)  # after the edit: it only keeps a step that moved
    return svc.do_render(request)


@router.post("/fragment/piano/cancel")
def fragment_piano_cancel(request: Request, svc: Svc) -> Response:
    """Stop the piano's download: the files that landed stay (the next
    Download carries on); the card keeps polling until the job has ended."""
    svc.pianos.cancel()
    return HTMLResponse(_piano_card(svc))


@router.get("/fragment/piano/job")
@lock_free
def fragment_piano_job(request: Request) -> Response:
    """The piano card, polled once a second while the download runs. The
    answer that finds the job ended with the piano here (`watch=1`) asks
    the page for its sound again: /patch.json then names the live set."""
    svc: StudioService = request.app.state.svc
    ended = request.query_params.get("watch") == "1" and not svc.pianos.busy()
    return HTMLResponse(
        _piano_card(svc, just_ready=ended and not svc.pianos.last_error())
    )


def use_clip(
    request: Request, svc: Svc, name: str, say: str = "", land: str = "editor"
) -> Response:
    """The clip `name` becomes the sampler sound (`adopt_audio`): "Use as
    sampler", and a recorded sample once it is in the clip store."""
    loaded = load_clip(svc.state.data_dir, name) if name else None
    if loaded is None:
        return svc.toast("That clip is gone.")
    audio, sr = loaded
    return adopt_audio(request, svc, audio, sr, name, say=say, land=land)


@router.post("/fragment/sampler/clip")
def sampler_from_clip(request: Request, form: StrForm, svc: Svc) -> Response:
    """ "Use as sampler" on a clip (the library) or a take (the Song page): its
    audio, snapshotted into the sample store by content."""
    return use_clip(request, svc, form.get("name", "").strip())


REC_BARS = (1, 2, 4)  # the panel's lengths (samplerec.js sends one)


@router.post("/fragment/sampler/record")
def sampler_record(
    request: Request, form: RawForm, upload: TakeUpload, svc: Svc
) -> Response:
    """● Record sample: a mic take of `bars` bars at the session's bpm (a
    16-bit PCM WAV, already cut to the downbeat after the count-in and
    shifted by the latency in the browser: samplerec.js). Kept in the clip
    store as `rec-YYYYmmdd-HHMMSS` (meta: source "sampler-rec", bpm,
    bars), then used as "Use as sampler" uses a clip: the same load, one
    undo step, the page answered whole. The body is capped by BodySizeLimit
    (the general cap); the file itself at MAX_TAKE_UPLOAD_BYTES, a toast."""
    s = svc.state
    try:
        bars = int(str(form.get("bars", "1")))
    except ValueError:
        bars = 0
    if bars not in REC_BARS:
        return svc.toast("A recorded sample is 1, 2 or 4 bars.")
    if upload.data is None:
        too = upload.too_large
        return svc.toast("That recording is too large." if too else "No recording.")
    try:
        audio, sr = read_pcm16(upload.data)
    except wave.Error, EOFError, ValueError:
        return svc.toast("Couldn't read that recording as a 16-bit WAV.")
    if not limits.MIN_SR <= sr <= limits.MAX_SR or not len(audio):
        return svc.toast(f"Unsupported recording ({sr} Hz).")
    if sv.silent(audio):  # refused before anything is written
        return svc.toast("The recording is silent: is the microphone on?")
    bpm = float(s.arrangement.bpm)
    name = free_clip_name(s.data_dir, time.strftime("rec-%Y%m%d-%H%M%S"))
    meta = {"source": "sampler-rec", "bpm": bpm, "bars": bars}
    save_clip(s.data_dir, name, audio, sr=sr, meta=meta)
    many = "bar" if bars == 1 else "bars"
    say = f"Recorded {name} ({bars} {many} at {bpm:g} bpm): play it from the keys."
    return use_clip(request, svc, name, say=say)


@router.post("/fragment/sampler/resample")
def sampler_resample(request: Request, form: StrForm, svc: Svc) -> Response:
    """Resample: `source=loop` is the Perform loop as ▶ plays it there
    (synths, drums, clips, FX), `phrase` the Synths ▶ render — the same
    audio ⏺ Bounce keeps (one pass of a loop with chance), straight into a
    sampler. This layer's rack and curves are in it, so they are cleared with
    the load (`_baked_in`)."""
    source = form.get("source", "loop")
    view = "perform" if source == "loop" else "editor"
    try:
        audio = svc.render(view, once=True).audio()
    except RenderError as err:
        return svc.toast(str(err))
    if sv.silent(audio):
        what = "loop" if source == "loop" else "phrase"
        return svc.toast(
            f"The {what} is silent: put notes or a beat on the Loops page first."
        )
    # it replaces the edited layer's sound (one undo step): say so, what it
    # took and the way back — nothing else on the page names the change
    s: StudioState = svc.state
    what = "the working loop" if source == "loop" else "the phrase"
    bars = plural(svc.render_inputs(view, once=True).arr.bars, "bar")
    say = (
        f"Layer {s.active_layer + 1} is now a sampler of {what} ({bars}): "
        f"chop it in Source. Ctrl+Z gives “{s.patch.name or 'the sound'}” back."
    )
    label = f"resampled {source}"
    return adopt_audio(
        request, svc, audio, sampler.SR, label, say=say, kind="done", baked=True
    )


_GENERATION = re.compile(r"^(.*) ↻(\d*)$")


def _next_generation(name: str) -> str:
    """ "Acid" -> "Acid ↻" -> "Acid ↻2" -> ...: each press one generation."""
    m = _GENERATION.match(name)
    if m is None:
        return f"{(name or 'sound')[:56]} ↻"
    return f"{m.group(1)[:52]} ↻{int(m.group(2) or 1) + 1}"


@router.post("/fragment/sampler/rebake")
def sampler_rebake(request: Request, form: StrForm, svc: Svc) -> Response:
    """Resample ↻: the edited layer's phrase through that layer's own rack
    (as it sounds: bypassed units skipped; not the master rack, not the
    other layers, not the beat) becomes that layer's sampler sound, rooted
    on the phrase's root so the phrase's keys play it back — and the layer
    rack and the drawn curves are emptied in the same step, so what is
    baked into the sample is not applied twice (`_baked_in`). Pressing
    again resamples the result: one generation a press. One undo step
    (`sound_step`) gives back the patch, the rack and the curves. A phrase
    longer than the sampler stores (`sampler.MAX_SAMPLE_SECONDS`), a render
    error or silence is refused in words, changing nothing."""
    s: StudioState = svc.state
    rack = s.fx_chain("layer") or []
    chain = {"main_fx": fxrack.active(rack), "curves": s.curves, "layers": None}
    try:
        asked = {"patch": s.patch, "chain": chain, "mix": False, "once": True}
        inp = svc.render_inputs("editor", **asked)
        audio = svc.render("editor", **asked).audio()
    except RenderError as err:
        return svc.toast(f"Couldn't resample: {err}")
    secs = len(audio) / sampler.SR
    if secs > sampler.MAX_SAMPLE_SECONDS:
        return svc.toast(
            f"The phrase is {secs:.1f} s: a sample holds "
            f"{sampler.MAX_SAMPLE_SECONDS:g} s at most. Nothing changed."
        )
    if sv.silent(audio):
        return svc.toast("The phrase is silent: nothing to resample.")
    sid = sampler.save(s.sample_dir, audio, sampler.SR)
    was = s.patch.name or "the sound"
    name = _next_generation(s.patch.name)
    fx = plural(len(fxrack.active(rack)), "unit")
    drawn = any(len(pts) >= 2 for pts in s.curves.values())
    with s.sound_step():  # one Ctrl+Z gives the sound, its rack and curves back
        s.load_sound(sv.sampler_patch(sid, name, midi(inp.arr.root)), label=name)
        _baked_in(s)
    s.save()
    gone = "the rack emptied and the curves cleared" if drawn else "the rack emptied"
    say = (
        f"Layer {s.active_layer + 1} is now “{name}”: the phrase through its "
        f"FX ({fx}, {secs:.1f} s), {gone}. Ctrl+Z gives “{was}” back."
    )
    return svc.land_on(request, "editor", say, kind="done")


@router.post("/fragment/sampler/chop")
def sampler_chop(request: Request, form: StrForm, svc: Svc) -> Response:
    """Chop the sample into slices on the keys: an equal grid of 8 or 16
    over start..end, the transients, or clear back to the whole sample."""
    s: StudioState = svc.state
    mode = form.get("mode", "")
    if mode not in sv.CHOPS or not sv.sampling(s.patch):
        return Response(status_code=422)
    if not s.patch.sampler_sample:
        return svc.toast("Load a sample first.")
    before = s.patch_snapshot()
    s.patch, note = sv.chop(s.patch, mode)
    # after the edit: push_undo_step keeps a step only once the patch moved
    # off it (called first, it kept nothing, and Ctrl+Z skipped past the
    # chop to the sound before the sampler)
    s.push_undo_step(before)
    resp = svc.do_render(request)
    if note and resp.status_code == 200:
        trig = json.loads(resp.headers["HX-Trigger"])
        trig["studio-toast"] = {"message": note}
        resp.headers["HX-Trigger"] = json.dumps(trig)
    return resp


@router.post("/fragment/sampler/slice")
def sampler_slice(request: Request, form: StrForm, svc: Svc) -> Response:
    """One slice's pitch (±1 st), reverse, start nudge (±5 ms), or `move`:
    a dragged marker's start, `at` = 0..1 of the sample (layout.js; the
    server clamps it, and the touching neighbour follows)."""
    s: StudioState = svc.state
    action = form.get("action", "")
    try:
        index = int(form.get("index", ""))
        at = float(form["at"]) if action == "move" else None
    except KeyError, ValueError:
        return Response(status_code=422)
    if action not in sv.SLICE_ACTIONS or not sv.sampling(s.patch):
        return Response(status_code=422)
    if at is not None and not math.isfinite(at):
        return Response(status_code=422)
    s.push_history()
    s.patch = sv.edit_slice(s.patch, index, action, at)
    return svc.do_render(request)


# --- zones: a multi-sample instrument ------------------------------------------


def _clip_sample(svc: Svc, name: str) -> str | None:
    """The clip `name` snapshotted into the sample store (its id), None
    when it is gone or silent."""
    loaded = load_clip(svc.state.data_dir, name) if name else None
    if loaded is None or sv.silent(loaded[0]):
        return None
    return sampler.save(svc.state.sample_dir, loaded[0], loaded[1])


@router.post("/fragment/sampler/zone/add")
def sampler_zone_add(request: Request, form: StrForm, svc: Svc) -> Response:
    """＋ zone on a clip (the library drawer, the clip hub): the clip as one
    more zone of the edited sampler sound (`samplerview.add_zone`: placed
    by its detected pitch without moving a zone already set), one undo
    step. A sound that samples nothing yet becomes a sampler of that one
    zone first (a load, as "Use as sampler"). Either way the answer is
    Synths' whole page (morphed in place there, so the drawer stays open
    for the next clip)."""
    s: StudioState = svc.state
    name = form.get("name", "").strip()
    sid = _clip_sample(svc, name)
    if sid is None:
        return svc.toast("That clip is gone or silent: nothing to add.")
    if len(sv.zones_of(s.patch)) >= sampler.MAX_ZONES:
        return svc.toast(f"A sound holds {sampler.MAX_ZONES} zones at most.")
    with s.sound_step():
        if not sv.sampling(s.patch):
            patch = sv.sampler_patch(sid, name)
            s.load_sound(sv.with_zones(patch, sv.as_zones(patch)), label=name)
            say = (
                f"{name} is the sampler's first zone: ＋ zone on another adds the next."
            )
        else:
            s.patch = sv.add_zone(s.patch, sid)
            z = sv.zones_of(s.patch)[-1]
            say = f"{name} is zone {len(sv.zones_of(s.patch))}: {sv.zone_keys(z)}."
    s.save()
    return svc.land_on(request, "editor", say)


@router.post("/fragment/sampler/zones/map")
def sampler_zones_map(request: Request, form: StrForm, svc: Svc) -> Response:
    """Auto-map: several clips (`names`, one per line — a drawer group's)
    as one sampler sound, a zone each (`samplerview.auto_map`: `mode`
    "pitch" spreads them over the keys by their detected pitch, a shared
    pitch its round-robin takes; "keys" puts them a key each from C4).
    A load, landing on Synths, one undo step."""
    s: StudioState = svc.state
    mode = form.get("mode", "pitch")
    if mode not in sv.MAP_MODES:
        return Response(status_code=422)
    names = [n.strip() for n in form.get("names", "").splitlines() if n.strip()]
    sids = [sid for n in names[: sampler.MAX_ZONES] if (sid := _clip_sample(svc, n))]
    if not sids:
        return svc.toast("None of those clips has audio to map.")
    zones = sv.auto_map(list(dict.fromkeys(sids)), mode)
    label = form.get("label", "").strip()[:60] or names[0]
    s.load_sound(
        sv.with_zones(sv.sampler_patch(zones[0].sample, label), zones), label=label
    )
    s.save()
    how = "by pitch" if mode == "pitch" else "a key each from C4"
    say = f"{plural(len(zones), 'zone')} mapped {how}: play them from the keys."
    return svc.land_on(request, "editor", say, kind="done")


@router.post("/fragment/sampler/zone")
def sampler_zone(request: Request, form: StrForm, svc: Svc) -> Response:
    """One zone's edit (`samplerview.edit_zone`): `set` any of its fields
    (the zone map's drags post the keys and velocities), `step` one
    (`field` by `by`: a row's − / + on the root, take, gain and tune),
    `move` it (`dk` keys, `dv` velocities), `remove` it, or `detect` its
    root. One undo step."""
    s: StudioState = svc.state
    action = form.get("action", "")
    if action not in sv.ZONE_ACTIONS or not sv.sampling(s.patch):
        return Response(status_code=422)
    try:
        index = int(form.get("index", ""))
        values = {
            k: float(form[k])
            for k in (*sv.ZONE_FIELDS, "dk", "dv", "by")
            if form.get(k, "") != ""
        }
    except ValueError:
        return Response(status_code=422)
    if not all(math.isfinite(v) for v in values.values()):
        return Response(status_code=422)
    if action == "step":
        if form.get("field") not in sv.ZONE_FIELDS:
            return Response(status_code=422)
        values["field"] = form["field"]
    before = s.patch_snapshot()
    s.patch = sv.edit_zone(s.patch, index, action, values)
    s.push_undo_step(before)  # after the edit: it only keeps a step that moved
    return svc.do_render(request)


@router.post("/fragment/sampler/zones")
def sampler_zones(request: Request, form: StrForm, svc: Svc) -> Response:
    """The zone map's own tools (`samplerview.zones_tool`): `spread` the
    layers over the keys by their roots, `chops` (the chops as zones, one
    key each), `clear` (back to the single sample). One undo step."""
    s: StudioState = svc.state
    action = form.get("action", "")
    if action not in sv.ZONES_ACTIONS or not sv.sampling(s.patch):
        return Response(status_code=422)
    before = s.patch_snapshot()
    s.patch, note = sv.zones_tool(s.patch, action)
    s.push_undo_step(before)
    resp = svc.do_render(request)
    if note and resp.status_code == 200:
        trig = json.loads(resp.headers["HX-Trigger"])
        trig["studio-toast"] = {"message": note}
        resp.headers["HX-Trigger"] = json.dumps(trig)
    return resp


def sfz_limits() -> sfz.Limits:
    """`sfz.Limits` from `limits.py`, read per request (a test's
    monkeypatch of an attribute takes effect, as security.py's do)."""
    return sfz.Limits(
        members=limits.MAX_SFZ_MEMBERS,
        uncompressed=limits.MAX_SFZ_UNCOMPRESSED,
        member_bytes=limits.MAX_SFZ_MEMBER_BYTES,
        ratio=limits.MAX_SFZ_RATIO,
        text_bytes=limits.MAX_SFZ_TEXT_BYTES,
        lines=limits.MAX_SFZ_LINES,
        include_depth=limits.MAX_SFZ_INCLUDE_DEPTH,
        includes=limits.MAX_SFZ_INCLUDES,
        defines=limits.MAX_SFZ_DEFINES,
        define_chars=limits.MAX_SFZ_DEFINE_CHARS,
        line_chars=limits.MAX_SFZ_LINE_CHARS,
        expanded=limits.MAX_SFZ_EXPANDED,
        headers=limits.MAX_SFZ_HEADERS,
        regions=limits.MAX_SFZ_REGIONS,
        audio_seconds=limits.MAX_SFZ_AUDIO_SECONDS,
        min_sr=limits.MIN_SR,
        max_sr=limits.MAX_SR,
        max_channels=limits.MAX_SOURCE_CHANNELS,
    )


@router.post("/fragment/sampler/sfz")
@render_outside_lock
def sampler_sfz(
    request: Request, upload: SfzUpload, svc: Svc
) -> Response | OutsideLock:
    """Import SFZ…: a .zip of an .sfz and its samples (`synthlab/sfz.py`)
    becomes the edited sound — a sampler with one zone a region, the first
    region's amplitude envelope on the patch — as one undo step, landing on
    Synths with a toast that names every opcode it did not import. The zip
    is untrusted (sfz.py's limits; the body is capped at
    MAX_SFZ_UPLOAD_BYTES here and in BodySizeLimit). Decoding the samples
    is seconds of work that touches only the sample store (self-locking),
    so it runs with the studio lock released; the sound is loaded under it
    again."""
    s: StudioState = svc.state
    if upload.too_large:
        return svc.toast("That file is too large for an SFZ import.", status=413)
    if upload.data is None:
        return svc.toast("Choose a .zip holding an .sfz and its samples.")
    data, directory, lim = upload.data, s.sample_dir, sfz_limits()

    def run() -> Response:
        try:
            inst = sfz.load(
                data,
                lambda audio, sr: sampler.save(directory, audio, sr),
                lim,
                root_of=sv.detected_root,
            )
        except sfz.SfzError as err:
            return svc.toast(str(err))
        with s.lock:
            first = inst.zones[0]
            patch = sv.sampler_patch(first.sample, inst.name, first.root)
            patch = sv.with_zones(patch, inst.zones)
            patch = params.clamp(replace(patch, **inst.envelope))
            s.load_sound(patch, label=inst.name)
            s.save()
            say = sfz.summary(inst)
            if not sampler.live_ok(patch):
                say += (
                    " Too much audio for the live keys to stream: they play "
                    "rendered notes instead, a moment slower."
                )
            return svc.land_on(request, "editor", say, kind="done")

    return OutsideLock(run)


@router.post("/fragment/sampler/root")
def sampler_root(request: Request, svc: Svc) -> Response:
    """The panel's "use": the sample's detected pitch becomes its root
    (`sampler_root`), one undo step. The root's slider row comes back
    OOB, or the #patch form's next post would send the old root back."""
    s: StudioState = svc.state
    if not sv.has_sample(s.patch) or not s.patch.sampler_sample:
        return Response(status_code=422)
    key = sv.detected_root(s.patch.sampler_sample, sv.PITCH_SHOWN)
    if key is None:
        return svc.toast("No clear pitch in this sample: set the root by ear.")
    before = s.patch_snapshot()
    s.patch = replace(s.patch, sampler_root=key)
    s.push_undo_step(before)  # after the edit: it only keeps a step that moved
    return svc.do_render(request, param_rows_oob(svc, ["sampler_root"]))


@router.post("/fragment/model")
def make_model(request: Request, form: StrForm, svc: Svc) -> Response:
    from ...core import SR
    from ..modelsynth import render

    model = form.get("model", "")
    engine = form.get("engine", "sampler")
    if engine not in ("sampler", "granular", "spectral"):
        return svc.toast("Choose a playback engine.")
    try:
        seed = int(form.get("seed", "1"))
        if not 0 <= seed <= 999999:
            raise ValueError
        audio = render(
            model, seed, int(form["colour"]) / 100, int(form["motion"]) / 100
        )
    except KeyError, ValueError:
        return svc.toast("Check the model, seed and controls.")
    return adopt_audio(
        request,
        svc,
        audio[:, None],
        SR,
        f"{model.title()} {seed}",
        root=60,
        fields={"osc1": engine},
    )
