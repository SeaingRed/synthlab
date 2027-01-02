"""The Mix view's routes (`studio/mixer.py` is the
model, `views/mixer.html` the page).

Every edit is a song edit: it goes through `routes.songedit.commit_song`, so it is
schema-clean, one step of the song's undo ring (a control that posts many
times a gesture names a `key`: a fader drag is one step), saved, and
answered with `song-changed` — the player re-fetches the plan and the
change is heard from the next pass. The regions follow by their watches
(`mixer-strips`; the Song page's arranger when that is the page asking).

- `POST /song/mix/strip/{track_id}`: a strip's controls, only those
  posted — `gain`, `pan`, `mute`, `solo`, `send.0` / `send.1` (A / B: the
  first one turned up makes the default returns), `duck`, `eq.low` /
  `eq.mid` / `eq.high` (`mixer.set_strip`). A track's role stays with
  `POST /song/track/{id}/mix`, as on the Song page.
- `POST /song/mix/return/{return_id}`: a return's `gain` and its first
  unit's parameters (`p.<name>`).
- `POST /song/track/{track_id}/fx`: a track's rack, unit by unit
  (`mixer.edit_rack`; the Mix page's rack, and the Song page's drawer on an
  audio track's row).
- `POST /song/mix/rack/{track_id}`: whose rack the Mix page's popover shows
  (region `mix-rack`). A look, not an edit.
- `POST /song/mix/return/{return_id}/fx`: a return's rack, likewise
  (`mixer.edit_return`).
- `POST /song/mix`: `op=balance | return-add | return-remove`. Balance
  reads the levels the song's render recorded and renders what is cold,
  so the route is `render_outside_lock`: the song is measured from a
  snapshot with the lock released, and the gains are committed back under
  it — unless the song was edited meanwhile, which a toast says.
"""

from __future__ import annotations

from functools import partial

from fastapi import Request, Response

from .. import clips, irs, mixer, takecomp
from .. import song_model as sm
from ..render import RenderError
from ..routing import OutsideLock, StrForm, Svc, render_outside_lock, studio_router
from .songedit import commit_song, edit_answer, heard_in

router = studio_router()

STRIP_FIELDS = ("gain", "pan", "trim", "mute", "solo", "duck")
STRIP_PREFIXES = ("send.", "eq.")


def rack_edit(svc, form, edit) -> Response:
    """One edit of a rack the song holds — an audio track's, a return's, a
    take's: `edit(song, op=, values=)` -> (the step's name, the key a
    slider's posts share)."""
    op = form.get("op", "")
    if op not in mixer.RACK_OPS:
        return svc.toast("No such rack edit.")
    try:  # a clip picked as a convolution's impulse: its sample (irs.py)
        form = irs.resolve(svc.state.data_dir, svc.state.sample_dir, form)
    except irs.IRError as err:
        return svc.toast(str(err))
    said: dict = {}

    def change(song: dict) -> None:
        said["label"], said["key"] = edit(song, op=op, values=form)

    return commit_song(
        svc,
        change,
        label=lambda: said.get("label"),
        key=lambda: said.get("key"),
        soon=True,
    )


def _posted(form, names: tuple, prefixes: tuple) -> dict:
    return {
        k: form[k] for k in form if k in names or any(k.startswith(p) for p in prefixes)
    }


@router.post("/song/mix/strip/{track_id}")
def mix_strip(request: Request, track_id: str, form: StrForm, svc: Svc) -> Response:
    """A strip's controls (the module docstring lists them). Unknown
    fields are ignored; a post that names none is refused."""
    values = _posted(form, STRIP_FIELDS, STRIP_PREFIXES)
    if not values:
        return svc.toast("Nothing to change on that strip.")
    said: dict = {}

    def change(song: dict) -> None:
        said["label"], said["key"] = mixer.set_strip(song, track_id, values)

    return commit_song(
        svc,
        change,
        label=lambda: said.get("label"),
        key=lambda: said.get("key"),
        soon=True,
        # a drag of the level or the pan: what it changes is known
        sections=heard_in(svc.state.song, track_id)
        if set(values) <= {"gain", "pan"}
        else None,
    )


@router.post("/song/track/{track_id}/fx")
def track_rack(request: Request, track_id: str, form: StrForm, svc: Svc) -> Response:
    """A track's rack (`mixer.edit_rack`): `op` add (`kind`), remove
    (`index`), move (`index`, `dir`) or set (`index`, `name`, `value`).
    One undo step each; a slider's posts share a key, so a drag is one.
    An edit never starts the transport."""
    return rack_edit(svc, form, partial(mixer.edit_rack, track_id=track_id))


@router.post("/song/mix/rack/{track_id}")
def show_rack(request: Request, track_id: str, form: StrForm, svc: Svc) -> Response:
    """The Mix page's rack shows this track's effects from now on: the region
    comes back with them (and with every edit of them), and the page opens it."""
    if sm.track_index(svc.state.song, track_id) is None:
        return svc.toast("That track is no longer in the song.")
    svc.mix_rack = track_id
    return edit_answer()


@router.post("/song/mix/return/{return_id}/fx")
def return_rack(request: Request, return_id: str, form: StrForm, svc: Svc) -> Response:
    """A return's rack, as an audio track's (`mixer.edit_return`): every
    track sending to it is heard through all of it."""
    return rack_edit(svc, form, partial(mixer.edit_return, rid=return_id))


@router.post("/song/mix/return/{return_id}")
def mix_return(request: Request, return_id: str, form: StrForm, svc: Svc) -> Response:
    """A return's level (`gain`) and its first unit's parameters
    (`p.<name>`; never its `mix`: a return is fully wet)."""
    values = _posted(form, ("gain",), ("p.",))
    if not values:
        return svc.toast("Nothing to change on that return.")
    said: dict = {}

    def change(song: dict) -> None:
        said["label"] = mixer.set_return(song, return_id, values)

    return commit_song(
        svc,
        change,
        label=lambda: said.get("label"),
        key=f"return:{return_id}:{','.join(sorted(values))}",
        soon=True,
    )


def _pct(gain: float) -> str:
    return f"{round(gain * 100)}"


@router.post("/song/mix")
@render_outside_lock
def song_mix(request: Request, form: StrForm, svc: Svc) -> Response | OutsideLock:
    """`op=return-add`: one more return (the next default: a reverb, then
    a delay). `op=return-remove` (`id`): the return and every send to it.
    `op=balance`: each track that has a role to its role's level under the
    drums, in the loudest section (`mixer.balance`); one undo step, and a
    toast that lists what moved."""
    op = form.get("op", "")
    if op == "return-add":
        return commit_song(
            svc, lambda song: mixer.add_return(song), label="add a return"
        )
    if op == "return-remove":
        rid = form.get("id", "")
        gone: dict = {}

        def remove(song: dict) -> None:
            r = next((r for r in mixer.returns(song) if r["id"] == rid), None)
            sends = sum(1 for t in song["tracks"] if (t.get("sends") or {}).get(rid))
            lanes = mixer.send_lanes(song, rid)
            gone.update(name=r["name"] if r else "", sends=sends, lanes=lanes)
            mixer.remove_return(song, rid)

        def tell() -> dict:
            n = gone["sends"]
            sent = f" and {n} send{'' if n == 1 else 's'} to it" if n else ""
            if n := gone["lanes"]:
                sent += f" and {n} automation lane{'' if n == 1 else 's'} on it"
            return {
                "studio-toast": {
                    "message": f"Removed {gone['name']}{sent} · Ctrl+Z brings it back.",
                    "kind": "done",
                }
            }

        return commit_song(svc, remove, label="remove a return", then=tell)
    if op not in ("balance", "preview-balance"):
        return svc.toast("No such mix action.")
    st = svc.state
    live = st.song
    if not live["sections"] or not live["tracks"]:
        return svc.toast("Nothing to balance yet: the song has no sections.")
    if not any(t.get("role") in mixer.ROLE_OFFSETS_DB for t in live["tracks"]):
        return svc.toast(
            "Balance goes by each track's role, and no track has one: "
            "set a role in a strip's menu."
        )
    song, master = svc.song_snapshot()

    def run() -> Response:
        try:
            svc.song_gain(song, master)  # renders the sections that are cold
        except RenderError as err:
            return svc.toast(str(err))
        levels = svc.song_stem_levels(song, master)
        with st.lock:
            if st.song is not live:
                return svc.toast(
                    "The song changed while it was measured: press Balance again."
                )
            if op == "preview-balance":
                from html import escape

                from fastapi.responses import HTMLResponse

                moves = mixer.balance(song, levels)
                if not moves:
                    return HTMLResponse("No level changes suggested.")
                rows = "".join(
                    f"<li>{escape(name)} · {a:.0%} → {b:.0%}</li>"
                    for name, a, b in moves
                )
                return HTMLResponse(
                    f"<p>Suggested levels for the loudest section</p><ul>{rows}</ul>"
                    "<p>Use Balance on the mixer to apply. "
                    "Undo restores the previous levels.</p>"
                )
            moved: list = []

            def change(now: dict) -> None:
                moved.extend(mixer.balance(now, levels))

            def tell() -> dict:
                at = mixer.loudest(levels)
                where = next(
                    (s["name"] for s in st.song["sections"] if s["id"] == at), "it"
                )
                if not moved:
                    text = f"Already balanced (read in {where})."
                else:
                    rows = [f"{n} {_pct(a)} → {_pct(b)}%" for n, a, b in moved]
                    text = f"Balanced in {where}: " + ", ".join(rows) + "."
                return {"studio-toast": {"message": text}}

            return commit_song(svc, change, label="balance the mix", then=tell)

    return OutsideLock(run)


def _versions(svc, message=""):
    from fastapi.responses import HTMLResponse

    from .. import versions

    cache = svc.stems.stats()
    total = cache["hits"] + cache["misses"]
    return HTMLResponse(
        svc.templates.get_template("fragments/versions.html").render(
            clips=clips.list_clips(svc.state.data_dir),
            sections=svc.state.song["sections"],
            backups=versions.backups(svc.state.data_dir),
            names=list(reversed(versions.library(svc.state.data_dir))),
            tracks=svc.state.song["tracks"],
            message=message,
            mb=round(cache.get("bytes", 0) / 2**20),
            hits=f"{cache['hits'] / total:.0%}" if total else "—",
            evictions=cache["evictions"],
            renders=svc.perf.snapshot()["renders"],
        )
    )


@router.get("/song/versions")
def version_list(svc: Svc) -> Response:
    from ..song_model import SongError

    try:
        return _versions(svc)
    except SongError, OSError:
        return svc.toast("Could not read song versions.")


@router.post("/song/versions")
def version_edit(form: StrForm, svc: Svc) -> Response:
    from .. import versions
    from ..song_model import SongError

    mode = form.get("mode")
    name = form.get("name", "")
    try:
        if mode == "backup":
            try:
                key = versions.backup(svc.state)
            except ValueError as exc:
                return svc.toast(str(exc))
            return _versions(svc, "Project backup ready · " + key[:8])
        if mode == "section":
            import secrets

            try:
                seed = int(form.get("seed") or secrets.randbelow(2**31))
                if not 0 <= seed < 2**31:
                    raise ValueError
            except ValueError:
                return svc.toast("Use a seed from 0 to 2147483647.")
            return commit_song(
                svc,
                lambda song: versions.regenerate(song, form.get("section"), seed),
                label="regenerate section",
                then=lambda: {
                    "studio-toast": {"message": f"Regenerated section · seed {seed}"}
                },
            )
        if mode == "comp":
            new = takecomp.combine(svc.state.data_dir, form)
            return _versions(svc, "Created " + new + " in Clips")
        if mode == "save":
            versions.save(svc.state.data_dir, name, svc.state.song)
            return _versions(svc, "Saved " + name)
        saved = versions.library(svc.state.data_dir).get(name)
        if saved is None:
            return svc.toast("Choose an existing version.")
        if mode == "pattern":
            from ..song_model import add_pattern

            p = saved.get("patterns", {}).get(form.get("pattern"))
            if not p:
                return svc.toast("Choose a saved pattern.")
            return commit_song(
                svc,
                lambda song: add_pattern(song, p["kind"], p["name"], p),
                label="copy saved pattern",
            )
        return commit_song(
            svc,
            lambda song: versions.recall(song, saved, mode, form.get("track")),
            label="recall " + name,
        )
    except SongError as exc:
        return svc.toast(str(exc))
    except OSError:
        return svc.toast("Could not access the version library.")


@router.post("/song/mix/overlap")
@render_outside_lock
def overlap(svc: Svc) -> Response | OutsideLock:
    from fastapi.responses import HTMLResponse

    from .. import mixguide, song_play

    song, master = svc.song_snapshot()
    if not song["sections"]:
        return svc.toast("Add a song section before measuring.")
    tracks = [t["name"] for t in song["tracks"] if song_play._sounds(song, t)]
    if len(tracks) < 2:
        return svc.toast("Enable two tracks to compare them.")
    live = svc.state.song

    def run():
        rows = []
        try:
            for _, audio in svc.iter_song_stems(song, master):
                rows.append((tracks[len(rows)], mixguide.measure(audio)))
                del audio
        except RenderError as err:
            return svc.toast(str(err))
        if live is not svc.state.song:
            return svc.toast("The song changed. Measure again.")
        return HTMLResponse(
            svc.templates.get_template("fragments/overlap.html").render(
                rows=mixguide.overlaps(rows)
            )
        )

    return OutsideLock(run)


@router.post("/song/mix/compare")
@render_outside_lock
def compare_mix(form: StrForm, svc: Svc) -> Response | OutsideLock:
    from copy import deepcopy
    from hashlib import sha256
    from html import escape

    from fastapi.responses import HTMLResponse

    from .. import mixguide, versions
    from ..song_model import SongError

    current, master = svc.song_snapshot()
    if not current["sections"]:
        return svc.toast("Add an opening section first.")
    alternate = deepcopy(current)
    name = form.get("name", "")
    try:
        saved = versions.library(svc.state.data_dir).get(name)
        if saved is None:
            return svc.toast("Choose a saved version.")
        versions.recall(alternate, saved, "mix")
    except (OSError, SongError) as exc:
        return svc.toast(str(exc))

    def run():
        try:
            wav = mixguide.compare(svc, current, alternate, master)
        except (RenderError, SongError) as exc:
            return svc.toast(str(exc))
        key = sha256(wav).hexdigest()
        svc.mix_previews.put(key, wav)
        return HTMLResponse(
            f"<p>Opening · current mix then {escape(name)} · matched LUFS</p>"
            f'<audio controls src="/song/mix/compare/{key}.wav"></audio>'
        )

    return OutsideLock(run)


@router.get("/song/mix/compare/{key}.wav")
def mix_preview(key: str, svc: Svc) -> Response:
    wav = svc.mix_previews.get(key)
    if wav is None:
        return Response(status_code=404)
    return Response(wav, media_type="audio/wav", headers={"Cache-Control": "no-store"})


@router.post("/song/versions/patterns")
def saved_patterns(form: StrForm, svc: Svc) -> Response:
    from fastapi.responses import HTMLResponse

    from .. import versions

    name = form.get("name", "")
    try:
        saved = versions.library(svc.state.data_dir).get(name, {})
    except OSError, ValueError:
        return svc.toast("Cannot read the version library.")
    return HTMLResponse(
        svc.templates.get_template("fragments/recover_patterns.html").render(
            name=name, patterns=saved.get("patterns")
        )
    )


@router.get("/song/backup/{key}")
def download_backup(key: str, svc: Svc) -> Response:
    import re
    from hashlib import sha256

    if not re.fullmatch("[0-9a-f]{64}", key):
        return Response(status_code=404)
    try:
        data = (svc.state.data_dir / "project_backups" / (key + ".zip")).read_bytes()
    except OSError:
        return Response(status_code=404)
    if sha256(data).hexdigest() != key:
        return Response("Backup checksum mismatch", status_code=409)
    return Response(
        data,
        media_type="application/zip",
        headers={
            "Content-Disposition": f"attachment; filename=synthlab-{key[:12]}.zip"
        },
    )
