"""Editing the Voice page's take: cut, trim, clean, tune, retime, and a
history every edit, recording and AI voice goes into.

- `edit(take, op, a, b, amount, arr)` -> `Edit(audio, at, said)`: pure. `a`,
  `b` are the picked part in seconds; the operations that make sense on the
  whole take do so when nothing is picked, `trim` and `cut` need a pick.
  `at(t)` says where a moment of the old take is in the new one (None: it is
  gone), which is how the take's words stay on their singing.
- `History`: every take there has been, as `voice_takes/<id>.wav` with
  `index.json` beside them. A row knows which row it was made `from`, so undo
  goes to its parent and redo to its newest child; an edit made after an undo
  is another branch and nothing is lost until `KEEP` rows are held (the
  oldest that is not in use goes first).

Every join is crossfaded over `JOIN` s, so a cut never clicks. A bake, known
whole: the engine's causal contract does not bind any of it."""

from __future__ import annotations

import json
import os
import shutil
import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from scipy import signal

from .. import effects as fx
from .. import sampler
from ..core import SR
from . import lyrics
from .fxrack import build_chain, clean_chain

JOIN = 0.005  # s crossfaded where two parts meet
MIN_TAKE = 0.05  # s: less than this is no take
KEEP = 40  # takes the history holds
FOLDER = "voice_takes"
FADE = 0.4  # s faded when nothing is picked
PAUSE_LEFT = 0.18  # s of a long pause that "Tighten" leaves
CEILING = 0.89  # -1 dB: what "Normalise" peaks at
SEMITONES = 12  # the pitch control's reach, each way
SPEEDS = (0.5, 2.0)


class EditError(ValueError):
    """An edit that cannot be made, in words."""


@dataclass
class Edit:
    audio: np.ndarray
    said: str  # past tense, for the history and the toast
    at: Callable[[float], float | None] = lambda t: t


def _fade(x: np.ndarray, head: bool, tail: bool, n: int) -> np.ndarray:
    n = min(n, len(x) // 2)
    if n < 1:
        return x
    x = x.copy()
    ramp = np.linspace(0.0, 1.0, n)
    if head:
        x[:n] *= ramp
    if tail:
        x[len(x) - n :] *= ramp[::-1]
    return x


def join(*parts: np.ndarray) -> np.ndarray:
    """The parts one after another, each seam overlapped by `JOIN` s."""
    out = np.zeros(0)
    for p in parts:
        n = min(int(JOIN * SR), len(out), len(p))
        if n:
            ramp = np.linspace(0.0, 1.0, n)
            seam = out[len(out) - n :] * (1 - ramp) + p[:n] * ramp
            out = np.concatenate([out[: len(out) - n], seam, p[n:]])
        else:
            out = np.concatenate([out, p])
    return out


def _over(x: np.ndarray, i: int, j: int, part: np.ndarray) -> np.ndarray:
    """`x` with x[i:j] replaced by `part`."""
    if i <= 0 and j >= len(x):
        return part
    if len(part) == j - i:  # as long as it was: nothing after it moves
        out, n = x.copy(), min(int(JOIN * SR), len(part) // 2)
        w = np.ones(len(part))
        if n and i > 0:
            w[:n] = np.linspace(0.0, 1.0, n)
        if n and j < len(x):
            w[-n:] = np.linspace(1.0, 0.0, n)
        out[i:j] = x[i:j] * (1 - w) + part * w
        return out
    return join(x[:i], part, x[j:])


def _mono(x: np.ndarray) -> np.ndarray:
    return x if x.ndim == 1 else x.mean(axis=1)


def denoise(x: np.ndarray, amount: float = 1.0) -> np.ndarray:
    """The room taken out: each frequency's own floor (what its quietest
    tenth of frames holds) is learned from the take and turned down where
    the voice is not over it — at most 24 dB x `amount`, about 15 measured
    on a hiss — smoothed over time and frequency so it does not chirp. A
    rumble cut at 70 Hz goes first."""
    sos = signal.butter(2, 70.0, "highpass", fs=SR, output="sos")
    x = signal.sosfilt(sos, x)
    n = 2048
    if len(x) < n * 2:
        return x
    _f, _t, z = signal.stft(x, SR, nperseg=n, noverlap=n * 3 // 4)
    mag = np.abs(z)
    floor = np.percentile(mag, 10, axis=1, keepdims=True) * 3.4
    keep = np.clip((mag - floor) / (mag + 1e-12) * 1.6, 0.0, 1.0)
    keep = signal.convolve2d(keep, np.ones((3, 5)) / 15.0, mode="same", boundary="symm")
    low = 10 ** (-24.0 * float(np.clip(amount, 0, 1)) / 20)
    _t, y = signal.istft(
        z * (low + (1 - low) * keep), SR, nperseg=n, noverlap=n * 3 // 4
    )
    return np.pad(y, (0, max(0, len(x) - len(y))))[: len(x)]


def shifted(x: np.ndarray, semis: float) -> np.ndarray:
    """`x` moved by `semis`, its length kept: stretched, then read faster."""
    r = 2.0 ** (semis / 12.0)
    long = _mono(sampler.time_stretch(x, r))
    if r > 1:  # what would land over the top is cut, not folded back
        sos = signal.butter(8, 0.45 * SR / r, "lowpass", fs=SR, output="sos")
        long = signal.sosfiltfilt(sos, long)
    return np.interp(np.arange(len(x)) * r, np.arange(len(long)), long, right=0.0)


def _tighten(x: np.ndarray) -> tuple[np.ndarray, list[tuple[float, float, float]]]:
    """The long pauses shortened to `PAUSE_LEFT` s. Returns the take and its
    kept parts as (from, to, where they now start)."""
    spans = lyrics.spans_of(x)
    edges, last = [], 0.0
    for a, b in spans:
        if a - last > PAUSE_LEFT * 2:
            edges.append((last + PAUSE_LEFT / 2 if last else 0.0, a - PAUSE_LEFT / 2))
        last = max(last, b)
    if len(x) / SR - last > PAUSE_LEFT * 2:
        edges.append((last + PAUSE_LEFT / 2, len(x) / SR))
    parts, kept, at, now = [], [], 0.0, 0.0
    for a, b in [*edges, (len(x) / SR, len(x) / SR)]:
        if a > at:
            parts.append(x[int(at * SR) : int(a * SR)])
            kept.append((at, a, now))
            now += a - at - JOIN
        at = b
    return join(*parts), kept


def edit(take: np.ndarray, op: str, a: float, b: float, amount: float, arr) -> Edit:
    """One edit of the take. EditError when it cannot be made."""
    x = _mono(np.asarray(take, dtype=np.float64))
    length = len(x) / SR
    a, b = min(max(a, 0.0), length), min(max(b, 0.0), length)
    a, b = min(a, b), max(a, b)
    picked = b - a > 0.01
    if op in ("trim", "cut") and not picked:
        raise EditError("Drag over the part first.")
    i, j = (int(a * SR), int(b * SR)) if picked else (0, len(x))
    part = x[i:j]
    here = f"{a:.1f} to {b:.1f} s" if picked else "the take"
    if op == "trim":
        return _done(
            part.copy(), f"Kept {here}", lambda t: t - a if a <= t <= b else None
        )
    if op == "cut":
        gone = b - a

        def after(t):
            return t if t < a else t - gone if t > b else None

        return _done(join(x[:i], x[j:]), f"Cut {here}", after)
    if op == "silence":
        return _done(_over(x, i, j, np.zeros(j - i)), f"Silenced {here}")
    if op == "pause":
        more = float(np.clip(amount or 0.5, 0.05, 5.0))
        gap = np.zeros(int(more * SR))
        return _done(
            join(x[:i], gap, x[i:]) if i else np.concatenate([gap, x]),
            f"Added {more:g} s of silence",
            lambda t: t + more if t >= a else t,
        )
    if op in ("fade_in", "fade_out"):
        head = op == "fade_in"
        if not picked:
            n = min(int(FADE * SR), len(x))
            return _done(_fade(x, head, not head, n), f"Faded {op[5:]}")
        ramp = np.linspace(0.0, 1.0, j - i)
        y = x.copy()
        y[i:j] *= ramp if head else ramp[::-1]
        return _done(y, f"Faded {op[5:]} over {here}")
    if op == "gain":
        db = float(np.clip(amount, -24.0, 24.0))
        return _done(_over(x, i, j, part * 10 ** (db / 20)), f"{db:+g} dB on {here}")
    if op == "normalise":
        peak = float(np.max(np.abs(x), initial=0.0))
        if peak < 1e-5:
            raise EditError("The take is silent.")
        return _done(x * (CEILING / peak), "Normalised")
    if op == "level":
        comp = clean_chain(
            [{"kind": "vox_comp", "params": {"threshold": -30.0, "ratio": 4.0}}]
        )
        y = _mono(fx.chain(x, build_chain(comp, arr, span=length)))
        peak = float(np.max(np.abs(y), initial=0.0)) or 1.0
        return _done(y * (CEILING / peak), "Evened out the level")
    if op == "reverse":
        flip = (
            (lambda t: a + b - t if a <= t <= b else t)
            if picked
            else (lambda t: length - t)
        )
        return _done(_over(x, i, j, part[::-1]), f"Reversed {here}", flip)
    if op == "clean":
        return _done(denoise(x, amount or 1.0), "Cleaned up the noise")
    if op == "tighten":
        y, kept = _tighten(x)
        if len(x) - len(y) < 0.05 * SR:
            raise EditError("There are no long pauses to close.")

        def moved(t):
            return next((s + t - p for p, q, s in kept if p <= t <= q), None)

        said = f"Closed {(len(x) - len(y)) / SR:.1f} s of pauses"
        return _done(y, said, moved)
    if op == "tune":
        speed = float(np.clip(amount, 0.0, 1.0))
        unit = clean_chain([{"kind": "autotune", "params": {"speed": speed}}])
        y = _mono(fx.chain(part, build_chain(unit, arr, span=len(part) / SR)))
        key = f"{arr.root.rstrip('0123456789')} {arr.scale_name.replace('_', ' ')}"
        return _done(_over(x, i, j, y[: j - i]), f"Tuned {here} to {key}")
    if op == "pitch":
        semis = float(np.clip(round(amount, 2), -SEMITONES, SEMITONES))
        if not semis:
            raise EditError("Pick how far to move it.")
        y = shifted(part, semis)[: j - i]
        y = np.pad(y, (0, j - i - len(y)))
        return _done(_over(x, i, j, y), f"{semis:+g} semitones on {here}")
    if op == "speed":
        by = float(np.clip(amount or 1.0, *SPEEDS))
        if abs(by - 1) < 1e-3:
            raise EditError("Pick a speed.")
        y = _mono(sampler.time_stretch(part, 1 / by))

        def timed(t):
            return (
                t
                if t < i / SR
                else i / SR + (min(t, j / SR) - i / SR) / by + max(0.0, t - j / SR)
            )

        return _done(_over(x, i, j, y), f"{by:g}× speed on {here}", timed)
    raise EditError("No such edit.")


def _done(y: np.ndarray, said: str, at=lambda t: t) -> Edit:
    if len(y) < MIN_TAKE * SR:
        raise EditError("That would leave nothing.")
    return Edit(np.clip(y, -1.0, 1.0), said, at)


def words_after(words: list[list], at) -> list[list]:
    """The words where the edit left them. One it cut into stays while half
    of it is still heard."""
    out = []
    for text, a, b, *line in words:
        left = [t for k in range(9) if (t := at(a + (b - a) * k / 8)) is not None]
        p, q = (min(left), max(left)) if len(left) > 4 else (0.0, 0.0)
        if q - p < 0.01:
            if line and out and len(out[-1]) == 3:
                out[-1].append(True)
            continue
        out.append([text, round(p, 3), round(q, 3), *line])
    return lyrics.clean(out)


# --- the history ----------------------------------------------------------------------

_LOCK = threading.Lock()


class History:
    """The takes there have been. `take` is the page's one take file: this
    keeps copies of it and says which copy it is."""

    def __init__(self, data_dir: Path, take: Path):
        self.root, self.take = Path(data_dir) / FOLDER, Path(take)

    def _read(self) -> dict:
        try:
            raw = json.loads((self.root / "index.json").read_text(encoding="utf-8"))
        except OSError, ValueError, RecursionError:
            raw = {}
        rows = raw.get("rows") if isinstance(raw, dict) else None
        good = []
        for r in rows if isinstance(rows, list) else ():
            if not isinstance(r, dict) or not str(r.get("id", "")).isalnum():
                continue
            if (self.root / f"{r['id']}.wav").is_file():
                good.append(
                    {
                        "id": str(r["id"]),
                        "from": str(r.get("from") or ""),
                        "said": str(r.get("said") or "Take")[:120],
                        "seconds": float(r.get("seconds") or 0),
                        "words": lyrics.clean(r.get("words")),
                        "origin": r.get("origin")
                        if isinstance(r.get("origin"), dict)
                        else {},
                    }
                )
        at = raw.get("at") if isinstance(raw, dict) else ""
        return {"at": at if any(r["id"] == at for r in good) else "", "rows": good}

    def _write(self, held: dict) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        tmp = self.root / "index.json.tmp"
        tmp.write_text(json.dumps(held), encoding="utf-8")
        os.replace(tmp, self.root / "index.json")

    def _same(self, held: dict) -> bool:
        """Whether the take on disk is the row the history stands at."""
        here = self.root / f"{held['at']}.wav"
        return (
            bool(held["at"])
            and self.take.is_file()
            and here.stat().st_size == self.take.stat().st_size
            and here.read_bytes() == self.take.read_bytes()
        )

    def _add(self, held: dict, said: str, seconds: float, words, origin) -> None:
        row = {
            "id": uuid.uuid4().hex[:12],
            "from": held["at"],
            "said": said,
            "seconds": round(seconds, 2),
            "words": words or [],
            "origin": origin or {},
        }
        self.root.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(self.take, self.root / f"{row['id']}.wav")
        held["rows"].append(row)
        held["at"] = row["id"]
        while len(held["rows"]) > KEEP:
            old = next(r for r in held["rows"] if r["id"] != held["at"])
            held["rows"].remove(old)
            (self.root / f"{old['id']}.wav").unlink(missing_ok=True)

    def before(self, origin: dict) -> None:
        """Called before the take is written over: one the history has not
        seen (made before there was a history) goes in first."""
        with _LOCK:
            held = self._read()
            if self.take.is_file() and not self._same(held):
                size = max(0, self.take.stat().st_size - 44)
                self._add(held, "Earlier take", size / 2 / SR, [], origin)
                self._write(held)

    def push(self, said: str, seconds: float, words=None, origin=None) -> None:
        """The take on disk, as the newest row."""
        with _LOCK:
            held = self._read()
            self._add(held, said, seconds, words, origin)
            self._write(held)

    def adopt(self, data: bytes, was: dict, words=None, origin=None) -> None:
        """`data` (a project's take) is the take now: the row that already
        holds it, else a new one. The take it replaces is a row first (`was`:
        where that one came from)."""
        self.before(was)
        with _LOCK:
            held = self._read()
            self.take.parent.mkdir(parents=True, exist_ok=True)
            self.take.write_bytes(data)
            row = next((r for r in held["rows"] if self._holds(r["id"], data)), None)
            if row is None:
                seconds = max(0, len(data) - 44) / 2 / SR
                self._add(held, "From the project", seconds, words, origin)
            else:
                held["at"], row["words"] = row["id"], words or []
            self._write(held)

    def _holds(self, rid: str, data: bytes) -> bool:
        path = self.root / f"{rid}.wav"
        return path.stat().st_size == len(data) and path.read_bytes() == data

    def words(self, words: list[list]) -> None:
        """The words of the take the history stands at."""
        with _LOCK:
            held = self._read()
            for r in held["rows"]:
                if r["id"] == held["at"]:
                    r["words"] = lyrics.clean(words)
            self._write(held)

    def go(self, to: str) -> dict | None:
        """Back to a take: `undo`, `redo` or a row's id. None: nothing there."""
        with _LOCK:
            held = self._read()
            rows = {r["id"]: r for r in held["rows"]}
            here = rows.get(held["at"])
            if to == "undo":
                row = rows.get(here["from"]) if here else None
            elif to == "redo":
                row = next(
                    (r for r in reversed(held["rows"]) if r["from"] == held["at"]), None
                )
            else:
                row = rows.get(to)
            if row is None:
                return None
            shutil.copyfile(self.root / f"{row['id']}.wav", self.take)
            held["at"] = row["id"]
            self._write(held)
            return row

    def view(self) -> dict:
        """What the page draws: the rows newest first, which one is now, its
        words, and whether there is a step either way."""
        held = self._read()
        here = next((r for r in held["rows"] if r["id"] == held["at"]), None)
        if here is None or not self._same(held):
            return {
                "rows": held["rows"][::-1],
                "at": "",
                "words": [],
                "undo": "",
                "redo": "",
            }
        up = next((r for r in held["rows"] if r["id"] == here["from"]), None)
        down = next(
            (r for r in reversed(held["rows"]) if r["from"] == here["id"]), None
        )
        return {
            "rows": held["rows"][::-1],
            "at": here["id"],
            "words": here["words"],
            "undo": here["said"] if up else "",
            "redo": down["said"] if down else "",
        }
