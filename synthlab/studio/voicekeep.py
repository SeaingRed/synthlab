"""The Voice page in a project: its take, the take's words and its settings.

The page lives beside the session, in files of its own (`voice_take.wav`,
`voice_lab.json`: voice.py), so a project names what it held, as it names a
sample:

    "voice": {"take": "<16 hex>", "origin": {...}, "words": [...],
              "settings": {...}, "booth": {...}, "live": {...}, "ai": {...}}

only what is there or off its default; `{}` is a page with nothing on it. The
take's audio is kept by content in `voice_kept/<id>.wav`, written when a
project is saved or exported with it (`keep`; reading a project or comparing
one writes nothing); `/project.zip` carries it as `voice/<id>.wav`. One that
no project, version or deleted project names any more goes a week after it
was last kept (`sweep`, at start-up).

A project with no `"voice"` at all (one from before this) opens on an empty
page, as a new one does: left alone, the page would be another song's, and the
next save would put it in this one. Everything read is held to voice.py's
cleaners: a project is a file anyone can edit. Called under the studio
lock."""

from __future__ import annotations

import gzip
import hashlib
import io
import logging
import os
import re
import time
import wave
import zlib
from collections.abc import Callable
from pathlib import Path

from ..core import SR
from . import aivoice, booth, lyrics, vocal, voice

log = logging.getLogger("synthlab.studio")

FOLDER = "voice_kept"
SPARE_S = 7 * 86400.0  # how long a take nothing names any more is still kept
ID = re.compile(r"[0-9a-f]{16}")
MAX_BYTES = int(voice.MAX_TAKE_SECONDS * SR) * 2 + 4096  # and a WAV's header
_CLEAN: dict[str, Callable] = {
    "settings": voice.clean_settings,
    "booth": booth.clean_booth,
    "live": vocal.clean_live,
    "ai": aivoice.clean,
}


def take_id(data: bytes) -> str:
    return hashlib.sha1(data).hexdigest()[:16]


def is_take(data: bytes) -> bool:
    """A WAV as `voice.save_take` writes one: mono, 16-bit, `SR`, no longer
    than a take."""
    try:
        with wave.open(io.BytesIO(data), "rb") as w:
            shape = (w.getnchannels(), w.getsampwidth(), w.getframerate())
            n = w.getnframes()
            whole = len(w.readframes(n)) == n * 2
    except wave.Error, EOFError, OSError:
        return False
    return shape == (1, 2, SR) and whole and 0 < n <= voice.MAX_TAKE_SECONDS * SR


def _kept(data_dir: Path, tid: str) -> Path:
    return Path(data_dir) / FOLDER / f"{tid}.wav"


def store(data_dir: Path, data: bytes) -> str:
    """`data` kept by content; its id."""
    tid = take_id(data)
    path = _kept(data_dir, tid)
    if not path.is_file():
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_bytes(data)
        os.replace(tmp, path)
    else:
        os.utime(path)  # wanted again: its week starts over (`sweep`)
    return tid


def keep(data_dir: Path) -> None:
    """The page's take kept by content: a project that names it is being
    written."""
    try:
        data = voice.take_path(data_dir).read_bytes()
        if is_take(data):
            store(data_dir, data)
    except FileNotFoundError:
        return
    except OSError:  # the project is still worth saving without it
        log.warning("voice take not kept", exc_info=True)


def sweep(data_dir: Path, now: float | None = None) -> int:
    """Take away every kept take that no project, version or deleted project
    names and that was last kept over `SPARE_S` ago; how many went. A file
    that can't be read might name any of them: then nothing goes."""
    now = time.time() if now is None else now
    root = Path(data_dir)
    try:
        old = {
            p.stem: p
            for p in (root / FOLDER).glob("*.wav")
            if ID.fullmatch(p.stem) and now - p.stat().st_mtime > SPARE_S
        }
        if not old:
            return 0
        for path in (root / "projects").rglob("*.json*"):
            if path.suffix == ".tmp":
                continue
            data = path.read_bytes()
            text = gzip.decompress(data) if path.suffix == ".gz" else data
            for tid in re.findall(rb'"([0-9a-f]{16})"', text):
                old.pop(tid.decode(), None)
        for path in old.values():
            path.unlink(missing_ok=True)
    except OSError, EOFError, ValueError, zlib.error:
        log.warning("kept voice takes not swept", exc_info=True)
        return 0
    return len(old)


def audio(data_dir: Path, tid: str) -> bytes | None:
    """A kept take's WAV, None when it is not here (or not itself)."""
    try:
        data = _kept(data_dir, tid).read_bytes()
    except OSError:
        return None
    return data if take_id(data) == tid and is_take(data) else None


def _held(how: Callable, raw) -> dict:
    """`how(raw)`, its defaults for a value of a shape it can't read."""
    try:
        return how(raw)
    except TypeError, ValueError, AttributeError, RecursionError:
        return how(None)


def clean(raw) -> dict:
    """A project's `"voice"`, every field held to voice.py's own rules; what
    says nothing is left out."""
    raw = raw if isinstance(raw, dict) else {}
    out: dict = {}
    for key, how in _CLEAN.items():
        if key in raw and (held := _held(how, raw[key])) != how(None):
            out[key] = held
    tid = raw.get("take")
    if isinstance(tid, str) and ID.fullmatch(tid):
        out |= {"take": tid, "origin": voice.clean_origin(raw.get("origin"))}
        if words := lyrics.clean(raw.get("words")):
            out["words"] = words
    return out


def payload(data_dir: Path) -> dict:
    """The page as a project holds it: its take by name (`keep` keeps the
    audio)."""
    lab, held = voice.read_lab(data_dir), {}
    try:
        data = voice.take_path(data_dir).read_bytes()
    except OSError:
        data = b""
    if is_take(data):
        words = voice.history(data_dir).view()["words"]
        held = {"take": take_id(data), "origin": lab["take"], "words": words}
    return clean({**held, **{k: lab[k] for k in _CLEAN}})


def restore(data_dir: Path, raw, rename: Callable[[str], str] = lambda c: c) -> None:
    """The page as a project's `"voice"` had it (None, a project from before
    it was kept: an empty page). The take it replaces goes into the
    page's history first. A take whose audio is not here (a project.json
    without its bundle) leaves the slot empty. `rename`: clips that had to
    take another name on the way in."""
    held = clean(raw)
    hist, path = voice.history(data_dir), voice.take_path(data_dir)
    data = audio(data_dir, held["take"]) if "take" in held else None
    if data is None and "take" in held and path.is_file():
        here = path.read_bytes()  # the page's own take, in no project yet
        data = here if take_id(here) == held["take"] and is_take(here) else None
    if data is not None:
        hist.adopt(
            data, voice.read_lab(data_dir)["take"], held.get("words"), held["origin"]
        )
    elif path.is_file():
        hist.before(voice.read_lab(data_dir)["take"])
        path.unlink(missing_ok=True)
    changes = {k: how(held.get(k)) for k, how in _CLEAN.items()}
    if clip := changes["settings"]["clip"]:
        changes["settings"]["clip"] = rename(clip)
    origin = held["origin"] if data is not None else voice.clean_origin(None)
    voice.write_lab(data_dir, take=origin, last="", booth_last="", **changes)
