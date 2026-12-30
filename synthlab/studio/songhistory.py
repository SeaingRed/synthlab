"""A saved song's versions: every save kept, with what it changed.

A project (`projects.py`) is one file, its latest save. Its versions are
beside it, `<data dir>/projects/versions/<project id>/<version id>.json.gz`,
two lines like a project's: the meta, then the payload. A meta holds `note`
(the name a person gave it, or why it was made), `by` ("save" by hand,
"auto"), `saved`, `changes` (`songdiff.brief`, what moved since the version
before it), and the clips and Lab sources it plays (`projects.using`).

Only the oldest automatic ones are ever dropped (past `AUTOS`): a save by
hand stays until its project is deleted for good, and a session that has not
changed makes no version. Called under the studio lock, as projects.py is.
"""

from __future__ import annotations

import gzip
import json
import logging
import re
import secrets
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from . import songdiff

log = logging.getLogger("synthlab.studio")

ID = re.compile(r"[0-9a-f]{12}")
AUTOS = 40  # automatic versions kept a project
AUTO_S = 300.0  # seconds between two automatic versions
MAX_NOTE = 80
_seen: dict[Path, tuple[int, dict]] = {}  # a file's meta, by its time


def root(data_dir: Path, pid: str) -> Path:
    return data_dir / "projects" / "versions" / pid


def _put(path: Path, meta: dict, project: dict) -> None:
    from .projects import write_bytes  # lazy: projects imports this module

    text = "\n".join(json.dumps(x, allow_nan=False) for x in (meta, project))
    write_bytes(path, gzip.compress(text.encode("utf-8"), 5, mtime=0))


def _meta(path: Path) -> dict | None:
    try:
        stamp = path.stat().st_mtime_ns
        if (hit := _seen.get(path)) and hit[0] == stamp:
            return hit[1]
        with gzip.open(path, "rt", encoding="utf-8") as f:
            meta = json.loads(f.readline())
        if not isinstance(meta["saved"], str):
            return None
    except OSError, EOFError, ValueError, KeyError, TypeError:
        return None
    _seen[path] = (stamp, meta)
    return meta


def rows(data_dir: Path, pid: str) -> list[dict]:
    """A project's versions, the newest first."""
    out = []
    for path in root(data_dir, pid).glob("*.json.gz"):
        vid = path.name.removesuffix(".json.gz")
        if ID.fullmatch(vid) and (meta := _meta(path)):
            out.append({**meta, "id": vid})
    return sorted(out, key=lambda v: (v["saved"], v["id"]), reverse=True)


def load(data_dir: Path, pid: str, vid: str) -> tuple[dict, dict]:
    """(meta, payload) of a version; ValueError when it can't be read."""
    if not ID.fullmatch(vid or ""):
        raise ValueError("no such version")
    try:
        with gzip.open(
            root(data_dir, pid) / f"{vid}.json.gz", "rt", encoding="utf-8"
        ) as f:
            meta, project = json.loads(f.readline()), json.loads(f.readline())
    except (OSError, EOFError) as err:
        raise ValueError("no such version") from err
    if not isinstance(meta, dict) or not isinstance(project, dict):
        raise ValueError("not a version")
    return meta, project


def clean_note(raw: str) -> str:
    text = "".join(c for c in str(raw) if c.isprintable() or c.isspace())
    return " ".join(text.split())[:MAX_NOTE].strip()


def add(
    data_dir: Path,
    pid: str,
    about: dict,
    project: dict,
    *,
    note: str = "",
    by: str = "save",
    saved: str = "",
) -> bool:
    """`project` as the newest version, unless it is the newest already (a
    save by hand then only marks and names that one). `about` is the
    project's own meta: its clips and what it is. True when one was added."""
    project = json.loads(json.dumps(project))  # as a load of it compares
    newest = next(iter(rows(data_dir, pid)), None)
    diff: list[dict] = []
    if newest is not None:
        try:
            _was, before = load(data_dir, pid, newest["id"])
            diff = songdiff.changes(before, project)
        except ValueError, KeyError, TypeError:
            log.warning("version %s can't be compared", newest["id"], exc_info=True)
            diff = [{"kind": "", "name": "The song", "how": "changed", "what": []}]
        if not diff:
            if by == "save" and (newest["by"] != "save" or note):
                mark(data_dir, pid, newest["id"], note)
            return False
    meta = {
        **about,
        "saved": saved or datetime.now().isoformat(timespec="milliseconds"),
        "note": note,
        "by": by,
        "changes": songdiff.brief(diff),
    }
    _put(root(data_dir, pid) / f"{secrets.token_hex(6)}.json.gz", meta, project)
    autos = [v for v in rows(data_dir, pid) if v["by"] == "auto"]
    for old in autos[AUTOS:]:
        (root(data_dir, pid) / f"{old['id']}.json.gz").unlink(missing_ok=True)
    return True


def mark(data_dir: Path, pid: str, vid: str, note: str) -> None:
    """Name a version; it is kept as one saved by hand."""
    meta, project = load(data_dir, pid, vid)
    meta |= {"note": note or meta.get("note", ""), "by": "save"}
    _put(root(data_dir, pid) / f"{vid}.json.gz", meta, project)


def held(data_dir: Path, pid: str, what: str) -> set[str]:
    """Every clip (or `long`: Lab source) any version of a project plays."""
    return {c for v in rows(data_dir, pid) for c in v.get(what) or ()}


def remap(data_dir: Path, fn: Callable[[str], str], rename: Callable) -> None:
    """A clip's rename, in every version that plays it (`projects.remap_clips`;
    `rename(project)` does one payload and returns its clips)."""
    for path in (data_dir / "projects" / "versions").glob("*/*.json.gz"):
        meta = _meta(path)
        if meta is None or all(fn(c) == c for c in meta.get("clips") or ()):
            continue
        vid = path.name.removesuffix(".json.gz")
        try:
            meta, project = load(data_dir, path.parent.name, vid)
        except ValueError:
            continue
        _put(path, {**meta, "clips": rename(project)}, project)
