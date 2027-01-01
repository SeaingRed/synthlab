"""Projects by name (`studio/projects.py`): the menu on every page, saving,
opening, starting a new one, and the list's own edits; and the open one's
versions (`songhistory.py`): what changed, one part put back, all of it.
A file is opened by `/project/import` (routes/export.py), which keeps the
session the same way."""

from __future__ import annotations

import json
import logging
import re

from fastapi import Response
from fastapi.responses import HTMLResponse

from .. import projects, projectzip, songdiff, songhistory
from ..routing import OutsideLock, StrForm, Svc, render_outside_lock, studio_router
from .songedit import commit_song

log = logging.getLogger("synthlab.studio")

router = studio_router()


def _menu(svc, said: str = "") -> HTMLResponse:
    """The menu's body, and the project button beside it."""
    s, env = svc.state, svc.templates
    now = projects.current(s.data_dir)
    html = env.get_template("fragments/projects.html").render(
        now=now,
        unsaved=songdiff.brief(projects.unsaved(s)),
        versions=songhistory.rows(s.data_dir, now["id"]) if now else [],
        rows=projects.rows(s.data_dir),
        bin=projects.deleted(s.data_dir),
    )
    bar = env.get_template("fragments/project_bar.html").render(project=now, oob=True)
    resp = HTMLResponse(html + bar)
    if said:
        resp.headers["HX-Trigger"] = json.dumps({"studio-toast": {"message": said}})
    return resp


def _try(svc, do) -> Response:
    """`do()`'s answer; a refusal or a disk that won't take it is a toast,
    with the session and the files as they were."""
    try:
        return do()
    except projects.ProjectError as err:
        return svc.toast(str(err))
    except OSError, ValueError:
        log.warning("project not written", exc_info=True)
        return svc.toast("The project could not be written. Nothing was changed.")


@router.get("/fragment/projects")
def projects_menu(svc: Svc) -> Response:
    return _menu(svc)


@router.post("/projects/save")
def project_save(form: StrForm, svc: Svc) -> Response:
    """The session into its project, as a version of its own (`note`: its
    name); with none open, into a new one named for the song."""
    note = projects.clean_note(form.get("note", ""))

    def do():
        return _menu(svc, f"Saved “{projects.save(svc.state, note=note)['name']}”")

    return _try(svc, do)


@router.post("/projects/save-as")
def project_save_as(form: StrForm, svc: Svc) -> Response:
    def do():
        name = form.get("name", "")
        made = projects.save(svc.state, name, new=True)
        return _menu(svc, f"Saved as “{made['name']}”")

    return _try(svc, do)


def _reload() -> Response:
    # a 200, never a 204: HX-Refresh as /project/import answers
    return Response(status_code=200, headers={"HX-Refresh": "true"})


@router.post("/projects/new")
def project_new(svc: Svc) -> Response:
    """An empty session; the one it replaces is saved first."""

    def do():
        projects.start(svc.state)
        return _reload()

    return _try(svc, do)


@router.post("/projects/{pid}/open")
def project_open(pid: str, svc: Svc) -> Response:
    """Another project as the session; the one it replaces is saved first."""

    def do():
        now = projects.current(svc.state.data_dir)
        if now and now["id"] == pid:
            return svc.toast(f"“{now['name']}” is the project you have open.")
        projects.open_(svc.state, pid)
        return _reload()

    return _try(svc, do)


@router.post("/projects/{pid}/{op}")
def project_edit(pid: str, op: str, form: StrForm, svc: Svc) -> Response:
    """`op`: rename (`name`), duplicate, delete, restore."""
    root = svc.state.data_dir

    def do():
        if op == "rename":
            made = projects.rename(root, pid, form.get("name", ""))
            said = f"Renamed to “{made['name']}”"
        elif op == "duplicate":
            said = f"Copied to “{projects.duplicate(root, pid)['name']}”"
        elif op == "delete":
            gone = projects.delete(root, pid)["name"]
            said = f"Deleted “{gone}”: the menu offers it back"
        elif op == "restore":
            said = f"“{projects.restore(root, pid)['name']}” is back"
        else:
            return Response(status_code=404)
        return _menu(svc, said)

    return _try(svc, do)


@router.get("/fragment/history/{vid}")
def history_since(vid: str, svc: Svc) -> Response:
    """The net change from a version to the song as it is now."""

    def do():
        meta, rows = projects.since(svc.state, vid)
        tpl = svc.templates.env.get_template("fragments/song_history.html")
        return HTMLResponse(tpl.render(vid=vid, v=meta, rows=rows))

    return _try(svc, do)


@router.post("/history/{vid}/{op}")
def history_edit(vid: str, op: str, form: StrForm, svc: Svc) -> Response:
    """`op`: back (the whole song), put (one change: `kind`, `id`), name
    (`note`), copy (a song of its own)."""
    s = svc.state
    kind, part = form.get("kind", ""), form.get("id", "")

    def do():
        if op == "back":
            projects.back(s, vid)
            return _reload()
        if op == "copy":
            return _menu(svc, f"Made a new song, “{projects.as_new(s, vid)['name']}”")
        if op == "name":
            now, _version = projects.version(s, vid)
            note = projects.clean_note(form.get("note", ""))
            songhistory.mark(s.data_dir, now["id"], vid, note)
            return _menu(svc, "Named")
        if op != "put":
            return Response(status_code=404)
        if kind == "session":
            projects.put_session(s, vid, part)
            return _reload()
        _now, (_meta, was) = projects.version(s, vid)
        s.end_track_edit()  # (its sound is the track's again before it is replaced)
        return commit_song(
            svc,
            lambda song: songdiff.put_back(song, was["song"], kind, part),
            label="put back from a version",
        )

    return _try(svc, do)


@router.get("/projects/{pid}/project.zip")
@render_outside_lock
def project_download(pid: str, svc: Svc) -> OutsideLock:
    """A saved project with its audio, as /project.zip bundles the session."""
    data_dir = svc.state.data_dir
    try:
        meta, payload = projects.payload(data_dir, pid)
    except projects.ProjectError:
        return OutsideLock(lambda: Response(status_code=404))
    payload = {**payload, "format": svc.state.PROJECT_FORMAT}
    name = re.sub(r"[^A-Za-z0-9 _-]+", "", meta["name"]).strip() or "project"

    def run() -> Response:
        return Response(
            projectzip.build(payload, data_dir),
            media_type="application/zip",
            headers={"Content-Disposition": f'attachment; filename="{name}.zip"'},
        )

    return OutsideLock(run)
