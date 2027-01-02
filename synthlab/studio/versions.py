"""Named song versions and selective mix recall. Audio remains in the clip library."""

import json
import os
from copy import deepcopy
from pathlib import Path
from tempfile import NamedTemporaryFile

from .song_model import SongError

FIELDS = ("gain", "pan", "mute", "solo", "sends", "fx")


def save(root: Path, name: str, song: dict) -> None:
    name = name.strip()
    if not 1 <= len(name) <= 64:
        raise SongError("Choose a version name of 1–64 characters.")
    versions = read(root)
    if name.startswith("Auto · "):
        raise SongError("Choose a name without the automatic recovery prefix.")
    if name in versions:
        raise SongError("That name is taken. Choose another to keep both versions.")
    if len(versions) >= 64:
        raise SongError("This library already contains 64 versions.")
    versions[name] = song
    _write(root / "song_versions.json", versions)


def _write(path, versions):
    root = path.parent
    payload = json.dumps(versions, allow_nan=False)
    with NamedTemporaryFile(dir=root, delete=False, mode="w", encoding="utf8") as f:
        temp = Path(f.name)
    try:
        with temp.open("w", encoding="utf8") as output:
            output.write(payload)
            output.flush()
            os.fsync(output.fileno())
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def read(root: Path, file="song_versions.json") -> dict:
    path = root / file
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf8"))
        if isinstance(data, dict) and all(
            isinstance(s, dict) and isinstance(s.get("tracks"), list)
            for s in data.values()
        ):
            return data
    except ValueError:
        pass
    raise SongError("Cannot read saved versions. The file has been preserved.")


def recall(song: dict, saved: dict, mode: str, track_id: str = "") -> None:
    if mode == "song":
        song.clear()
        song.update(deepcopy(saved))
        return
    if mode not in ("mix", "strip", "instrument"):
        raise SongError("Choose a mix, track or arrangement.")
    old = {(t["id"], t["kind"]): t for t in saved["tracks"]}
    matched = 0
    for track in song["tracks"]:
        if mode != "mix" and track["id"] != track_id:
            continue
        source = old.get((track["id"], track["kind"]))
        if source is None:
            continue
        matched += 1
        fields = FIELDS
        if mode == "instrument":
            if track["kind"] == "audio":
                raise SongError("Choose a synth or drum track.")
            fields = (
                ("patch", "curves")
                if track["kind"] == "synth"
                else (
                    "drum_params",
                    "drum_mix",
                    "drum_samples",
                    "drum_chokes",
                    "drum_fx",
                )
            )
        for key in fields:
            if key == "sends" and mode == "strip":
                continue
            if key in source:
                track[key] = deepcopy(source[key])
            else:
                track.pop(key, None)
    if not matched:
        raise SongError("No matching tracks in this version.")
    if mode == "mix":
        if {t["id"] for t in song["tracks"]} != {
            t["id"] for t in saved["tracks"]
        } or matched != len(song["tracks"]):
            raise SongError("Track lists differ. Recall one track instead.")
        song["returns"] = deepcopy(saved.get("returns", []))


def checkpoint(state, old, force=False):
    """A rolling history of pre-edit arrangements, separate from named versions."""
    import logging
    import time
    from datetime import datetime

    now = time.monotonic()
    if not old.get("tracks") or (
        not force and now < getattr(state, "_checkpoint_after", 0)
    ):
        return
    state._checkpoint_after = now + 300
    try:
        history = read(state.data_dir, "song_recovery.json")
        if history and next(reversed(history.values())) == old:
            return
        name = datetime.now().strftime("Auto · %Y-%m-%d %H:%M:%S.%f")
        history[name] = old
        _write(state.data_dir / "song_recovery.json", dict(list(history.items())[-10:]))
    except OSError, ValueError, TypeError:
        logging.getLogger(__name__).warning(
            "Could not save a recovery version", exc_info=True
        )


def library(root):
    return read(root, "song_recovery.json") | read(root)


def regenerate(song, sid, seed):
    """Write fresh pattern IDs only for parts shared with another section."""
    from . import song_model as sm
    from .gen import build

    section = sm._section(song, sid)
    shared = {
        p for s in song["sections"] if s is not section for p in s["cells"].values()
    }
    replaced = {}
    for tid, pid in list(section["cells"].items()):
        if pid in replaced:
            section["cells"][tid] = replaced[pid]
            continue
        p = deepcopy(song["patterns"].get(pid))
        if not p or not p.get("gen"):
            continue
        params = p["gen"].get("params") or {}
        salt = (
            (params.get("part") or p["gen"]["kind"])
            if p["kind"] == "notes"
            else "drums:" + params.get("var", "")
        )
        if not build._rewrite(song, p, build.part_seed(seed, salt)):
            continue
        if pid in shared:
            fresh = sm.add_pattern(song, p["kind"], p["name"], p)
        else:
            fresh = pid
            song["patterns"][pid] = p
        section["cells"][tid] = replaced[pid] = fresh
    if not replaced:
        raise SongError("This section has no generated parts to rewrite.")


def backup(state):
    from hashlib import sha256

    from . import projectzip, voicekeep

    voicekeep.keep(state.data_dir)
    data = projectzip.build(state.project_payload(), state.data_dir)
    projectzip.read(data)
    key = sha256(data).hexdigest()
    root = state.data_dir / "project_backups"
    root.mkdir(exist_ok=True)
    target = root / (key + ".zip")
    if target.exists() and sha256(target.read_bytes()).hexdigest() == key:
        return key
    with NamedTemporaryFile(dir=root, delete=False) as temp:
        path = Path(temp.name)
    try:
        with path.open("wb") as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        path.replace(target)
    finally:
        path.unlink(missing_ok=True)
    return key


def backups(root):
    import re
    from datetime import datetime

    entries = []
    for file in (root / "project_backups").glob("*.zip"):
        if re.fullmatch("[0-9a-f]{64}", file.stem):
            info = file.stat()
            entries.append(
                dict(
                    key=file.stem,
                    mb=round(info.st_size / 2**20, 2),
                    when=datetime.fromtimestamp(info.st_mtime).strftime(
                        "%Y-%m-%d %H:%M:%S"
                    ),
                )
            )
    return sorted(entries, key=lambda item: item["when"], reverse=True)
