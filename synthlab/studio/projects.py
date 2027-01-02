"""Projects: whole sessions kept by name, to save and open.

The session (`state.json`) is always written as it changes; a project is a
copy of it under a name, one file each: `<data dir>/projects/<id>.json`,

    {"meta": {name, saved, title, bpm, sections, clips, long},
    "project": <the payload /project.json serves>}

with `meta` alone on the first line, so the list reads one line a project.
A project names its audio (clips by name, samples by content, Lab sources by
id) and holds none: the stores are shared, so a save is small and quick. What
that costs is kept here: a clip renamed is renamed in every project
(`remap_clips`), and deleting one says which projects play it (`using`).

Every save is also a version (`songhistory.py`: what it changed, kept, and
the way back), so a save never writes over the only copy of what was there.

`open.json` holds the id of the project the session came from. Nothing here
throws work away: opening or starting another project saves the one being
left first (`keep`), and a deleted one waits in `deleted/` for `restore`.
Called under the studio lock, as everything that reads the session is.
"""

from __future__ import annotations

import copy
import json
import logging
import os
import re
import secrets
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import monotonic

from ..synth import Patch
from . import limits, schema, songdiff, songhistory, voicekeep
from .state.model import STATE_VERSION, Arrangement, _patch_to_json, map_clip_refs

log = logging.getLogger("synthlab.studio")

ID = re.compile(r"[0-9a-f]{8}")
_HEAD = '{"meta": '
# what does not make a session worth keeping: it is there on a new one too
_NOT_WORK = ("baselines", "drum_bank", "v", "format")


class ProjectError(ValueError):
    """A project that can't be saved or opened (the message says why)."""


# -- the files -----------------------------------------------------------------


def _root(data_dir: Path) -> Path:
    return data_dir / "projects"


def _path(data_dir: Path, pid: str) -> Path:
    if not ID.fullmatch(pid or ""):
        raise ProjectError("That project isn't here any more.")
    return _root(data_dir) / f"{pid}.json"


def _write(path: Path, text: str) -> None:
    write_bytes(path, text.encode("utf-8"))


def write_bytes(path: Path, data: bytes) -> None:
    """The whole file or the one before it: never half of one."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, suffix=".tmp", delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            f.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def _put(path: Path, meta: dict, project: dict) -> None:
    head, body = (json.dumps(x, allow_nan=False) for x in (meta, project))
    _write(path, f'{_HEAD}{head},\n"project": {body}}}\n')


def _meta(path: Path) -> dict | None:
    """The first line's meta; None for a file that isn't a project."""
    try:
        with path.open(encoding="utf-8") as f:
            line = f.readline().rstrip()
        meta = json.loads(line.removeprefix(_HEAD).removesuffix(","))
        return meta if isinstance(meta["name"], str) else None
    except OSError, ValueError, KeyError, TypeError:
        return None


def _load(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data["meta"], dict) and isinstance(data["project"], dict):
            return data
    except FileNotFoundError:
        raise ProjectError("That project isn't here any more.") from None
    except OSError, ValueError, KeyError, TypeError:
        log.warning("project %s can't be read", path, exc_info=True)
    raise ProjectError("That project's file can't be read. It has been left as it is.")


def rows(data_dir: Path) -> list[dict]:
    """Every project's meta and `id`, the last saved first."""
    out = []
    for path in _root(data_dir).glob("*.json"):
        if ID.fullmatch(path.stem) and (meta := _meta(path)):
            out.append({**meta, "id": path.stem})
    return sorted(out, key=lambda p: (str(p.get("saved")), p["id"]), reverse=True)


def current(data_dir: Path) -> dict | None:
    """The open project's meta and `id`; None when the session is in none."""
    try:
        raw = json.loads((_root(data_dir) / "open.json").read_text(encoding="utf-8"))
        pid = raw["id"]
        meta = _meta(_path(data_dir, pid))
    except OSError, ValueError, KeyError, TypeError:
        return None
    return {**meta, "id": pid} if meta else None


def _opened(data_dir: Path, pid: str | None) -> None:
    _write(_root(data_dir) / "open.json", json.dumps({"id": pid}))


# -- names ---------------------------------------------------------------------


def clean_name(raw: str) -> str:
    name = " ".join(
        "".join(c for c in str(raw) if c.isprintable() or c.isspace()).split()
    )
    return name[: limits.MAX_PROJECT_NAME].strip()


def _free(data_dir: Path, name: str, but: str = "") -> str:
    """`name`, or "name 2"... when another project has it."""
    taken = {p["name"].casefold() for p in rows(data_dir) if p["id"] != but}
    out, n = name, 2
    while out.casefold() in taken:
        out, n = f"{name[: limits.MAX_PROJECT_NAME - 5]} {n}", n + 1
    return out


# -- saving --------------------------------------------------------------------


def _clips(project: dict) -> list[str]:
    """Every clip a payload plays or could bring back (`map_clip_refs`'s
    places: the song, the clip lane, the drum rows, the revert points)."""
    held: set[str] = set()
    map_clip_refs(project, lambda c: held.add(c) or c)
    return sorted(held)


def _about(name: str, project: dict) -> dict:
    song = project.get("song") or {}
    return {
        "name": name,
        "saved": datetime.now().isoformat(timespec="seconds"),
        "title": song.get("title") or "",
        "bpm": song.get("bpm"),
        "sections": len(song.get("sections") or ()),
        "clips": _clips(project),
        "long": sorted({x["source"] for x in song.get("long") or ()}),
    }


def save(
    state, name: str = "", *, new: bool = False, note: str = "", by: str = "save"
) -> dict:
    """The session into its project — or, with none open (or `new`: Save
    as), into a new one under `name`, else the song's title. Returns the
    project's meta and id; it is the open one. It is a version too, named
    `note` (`songhistory.add`; `by`: "save" a person's, "auto")."""
    data_dir, now = state.data_dir, current(state.data_dir)
    voicekeep.keep(data_dir)
    project = state.project_payload()
    if now and not new:
        pid, name = now["id"], now["name"]
        _seed(data_dir, pid)
    else:
        if len(rows(data_dir)) >= limits.MAX_PROJECTS:
            raise ProjectError(
                f"There are {limits.MAX_PROJECTS} projects already: delete one first."
            )
        title = (project.get("song") or {}).get("title") or ""
        name = clean_name(name) or clean_name(title) or "Untitled"
        pid, name = secrets.token_hex(4), _free(data_dir, name)
    meta = _about(name, project)
    # (the version first: what stops here has not touched the save before it)
    songhistory.add(data_dir, pid, meta, project, note=note, by=by)
    _put(_path(data_dir, pid), meta, project)
    _opened(data_dir, pid)
    return {**meta, "id": pid}


def _seed(data_dir: Path, pid: str) -> None:
    """A project saved before it had versions: that save is its first."""
    if songhistory.rows(data_dir, pid):
        return
    try:
        was = _load(_path(data_dir, pid))
    except ProjectError:
        return
    at = str(was["meta"].get("saved") or "")
    songhistory.add(
        data_dir, pid, was["meta"], was["project"], note="First version", saved=at
    )


def autosave(state) -> None:
    """Every `songhistory.AUTO_S` of work, a version by itself
    (`StudioState.save` calls this after each write). The project's own file
    stays the last save. A song in no project yet becomes one, so none is
    ever only the session."""
    clock, due = monotonic(), state.version_due
    if clock < due:
        return
    state.version_due = clock + songhistory.AUTO_S
    if not due:
        return  # the first edit since the session was opened: from now on
    data_dir, now = state.data_dir, current(state.data_dir)
    if now is None:
        if state.song.get("sections"):
            save(state, by="auto")
        return
    _seed(data_dir, now["id"])
    voicekeep.keep(data_dir)
    project = state.project_payload()
    about = _about(now["name"], project)
    songhistory.add(data_dir, now["id"], about, project, by="auto")


def back(state, vid: str) -> None:
    """The session as version `vid` of the open project had it. What it
    replaces is a version first, and the version gone back to is the newest
    after: going back is undone the same way."""
    now, (meta, project) = version(state, vid)
    said = meta.get("note") or meta["saved"][:16].replace("T", " ")
    save(state, note="", by="auto")
    try:
        _replace(state, project)
    except ValueError:
        raise ProjectError("That version is damaged: nothing changed.") from None
    _opened(state.data_dir, now["id"])
    save(state, note=clean_note(f"Back to: {said.removeprefix('Back to: ')}"))


def clean_note(raw: str) -> str:
    return songhistory.clean_note(raw)


def version(state, vid: str) -> tuple[dict, tuple[dict, dict]]:
    """(the open project, version `vid` of it as (meta, payload))."""
    now = current(state.data_dir)
    if now is None:
        raise ProjectError("Save this song first: it has no versions yet.")
    try:
        return now, songhistory.load(state.data_dir, now["id"], vid)
    except ValueError:
        raise ProjectError("That version isn't here any more.") from None


def as_new(state, vid: str) -> dict:
    """Version `vid` as a project of its own, beside the open one."""
    data_dir = state.data_dir
    now, (meta, project) = version(state, vid)
    if len(rows(data_dir)) >= limits.MAX_PROJECTS:
        raise ProjectError(
            f"There are {limits.MAX_PROJECTS} projects already: delete one first."
        )
    said = meta.get("note") or meta["saved"][:16].replace("T", " ")
    name = _free(data_dir, clean_name(f"{now['name']} - {said}"))
    about = _about(name, project)
    _put(_path(data_dir, secrets.token_hex(4)), about, project)
    return about


def unsaved(state) -> list[dict]:
    """The net change since the open project's last save (`songdiff`)."""
    now = current(state.data_dir)
    try:
        was = _load(_path(state.data_dir, now["id"]))["project"] if now else blank()
        return songdiff.changes(was, json.loads(json.dumps(state.project_payload())))
    except ProjectError, KeyError, TypeError:
        return []


def since(state, vid: str) -> tuple[dict, list[dict]]:
    """Version `vid`'s meta, and the net change from it to now."""
    _now, (meta, project) = version(state, vid)
    live = json.loads(json.dumps(state.project_payload()))
    return meta, songdiff.changes(project, live)


def put_session(state, vid: str, part: str) -> None:
    """A part of the session outside the song (`songdiff.SESSION`) as
    version `vid` had it; the session it replaces is a version first."""
    keys = songdiff.SESSION_KEYS.get(part)
    now, (_meta_, project) = version(state, vid)
    if keys is None:
        raise ProjectError("That change can't be put back on its own.")
    save(state, by="auto")
    live = {k: v for k, v in state.project_payload().items() if k not in keys}
    try:
        _replace(state, live | {k: project[k] for k in keys if k in project})
    except ValueError:
        raise ProjectError("That version is damaged: nothing changed.") from None
    _opened(state.data_dir, now["id"])


def _work(project: dict) -> dict:
    work = {k: v for k, v in project.items() if k not in _NOT_WORK}
    if not work.get("voice"):  # an empty Voice page, or one from before it was kept
        work.pop("voice", None)
    return work


def blank() -> dict:
    """A new session's payload."""
    new = {k: None for k in ("slot_a", "slot_b", "slot_prev")}
    new |= {"v": STATE_VERSION, "patch": _patch_to_json(Patch())}
    new["arrangement"] = schema.arr_dict(Arrangement())
    return {**new, **schema.conform_strict(new, schema.nodes().PAYLOAD), "voice": {}}


def changed(state) -> bool:
    """Does the session differ from its project as saved (or, in none, from
    a new session)?"""
    now = current(state.data_dir)
    try:
        was = _load(_path(state.data_dir, now["id"]))["project"] if now else blank()
    except ProjectError:
        return True
    live = json.loads(json.dumps(_work(state.project_payload())))
    return live != json.loads(json.dumps(_work(was)))


def keep(state) -> dict | None:
    """The session saved before another takes its place: into its project,
    or into a new one when it is in none and holds any work."""
    if current(state.data_dir) or changed(state):
        return save(state, by="auto")
    return None


# -- opening -------------------------------------------------------------------


def _replace(state, project: dict) -> None:
    state.end_track_edit()
    state.hand_home()
    state.load_project({**project, "format": state.PROJECT_FORMAT})


def open_(state, pid: str) -> dict | None:
    """Project `pid` as the session; the one it replaces is kept first and
    returned. Raises ProjectError, the session as it was."""
    path = _path(state.data_dir, pid)
    data = _load(path)
    kept = keep(state)
    try:
        _replace(state, data["project"])
    except ValueError as err:
        log.warning("project %s won't open: %s", pid, err)
        raise ProjectError("That project's file is damaged: nothing changed.") from None
    _opened(state.data_dir, pid)
    return kept


def start(state) -> dict | None:
    """A new, empty session in no project (its bank of saved beats stays);
    the one it replaces is kept first and returned."""
    kept, bank = keep(state), copy.deepcopy(state.drum_bank)
    _replace(state, {**blank(), "drum_bank": bank})
    _opened(state.data_dir, None)
    return kept


def adopt(state, name: str) -> dict:
    """The session, just imported from a file, as a project of its own."""
    _opened(state.data_dir, None)
    return save(state, name, new=True, note="As opened from the file")


# -- the list's own edits ------------------------------------------------------


def rename(data_dir: Path, pid: str, name: str) -> dict:
    path = _path(data_dir, pid)
    data, name = _load(path), clean_name(name)
    if not name:
        raise ProjectError("A project needs a name.")
    data["meta"]["name"] = _free(data_dir, name, but=pid)
    _put(path, data["meta"], data["project"])
    return data["meta"]


def duplicate(data_dir: Path, pid: str) -> dict:
    data = _load(_path(data_dir, pid))
    if len(rows(data_dir)) >= limits.MAX_PROJECTS:
        raise ProjectError(
            f"There are {limits.MAX_PROJECTS} projects already: delete one first."
        )
    meta = {**data["meta"], "name": _free(data_dir, f"{data['meta']['name']} copy")}
    _put(_path(data_dir, secrets.token_hex(4)), meta, data["project"])
    return meta


def delete(data_dir: Path, pid: str) -> dict:
    """Out of the list and into `deleted/`. Deleting the open one leaves the
    session as it is, in no project."""
    path, now = _path(data_dir, pid), current(data_dir)
    meta = _meta(path)
    if meta is None:
        raise ProjectError("That project isn't here any more.")
    bin_ = _root(data_dir) / "deleted"
    bin_.mkdir(exist_ok=True)
    path.replace(bin_ / path.name)
    os.utime(bin_ / path.name)  # when it was deleted: the last one is offered back
    if now and now["id"] == pid:
        _opened(data_dir, None)
    return meta


def deleted(data_dir: Path) -> dict | None:
    """The project deleted last, which the menu offers back."""
    found = [
        p for p in (_root(data_dir) / "deleted").glob("*.json") if ID.fullmatch(p.stem)
    ]
    if not found:
        return None
    last = max(found, key=lambda p: p.stat().st_mtime_ns)
    meta = _meta(last)
    return {**meta, "id": last.stem} if meta else None


def restore(data_dir: Path, pid: str) -> dict:
    to = _path(data_dir, pid)
    src = _root(data_dir) / "deleted" / to.name
    data = _load(src)
    data["meta"]["name"] = _free(data_dir, data["meta"]["name"])
    _put(to, data["meta"], data["project"])
    src.unlink(missing_ok=True)
    return data["meta"]


def payload(data_dir: Path, pid: str) -> tuple[dict, dict]:
    """A project's (meta, payload), for its export."""
    data = _load(_path(data_dir, pid))
    return data["meta"], data["project"]


# -- the audio projects share --------------------------------------------------


def using(data_dir: Path, what: str = "clips") -> dict[str, list[str]]:
    """Which projects play each clip (or, `what="long"`, each Lab source):
    {clip: [project names]}."""
    out: dict[str, list[str]] = {}
    for p in rows(data_dir):
        held = {*(p.get(what) or ()), *songhistory.held(data_dir, p["id"], what)}
        for c in sorted(held):  # (a version it can go back to plays it too)
            out.setdefault(c, []).append(p["name"])
    return out


def remap_clips(data_dir: Path, fn: Callable[[str], str]) -> None:
    """Every project's clip references `c` become `fn(c)` (a rename): the
    live session's `remap_clip_refs`, on the files — the deleted ones too."""
    root = _root(data_dir)
    for path in [*root.glob("*.json"), *(root / "deleted").glob("*.json")]:
        meta = _meta(path) if ID.fullmatch(path.stem) else None
        if meta is None or all(fn(c) == c for c in meta.get("clips") or ()):
            continue
        try:
            data = _load(path)
        except ProjectError:
            continue
        project = data["project"]
        map_clip_refs(project, fn)
        _put(path, {**data["meta"], "clips": _clips(project)}, project)

    def rename(project: dict) -> list[str]:
        map_clip_refs(project, fn)
        return _clips(project)

    songhistory.remap(data_dir, fn, rename)
