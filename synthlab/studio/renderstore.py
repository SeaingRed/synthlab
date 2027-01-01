"""A song's finished stems and sections on disk, behind the StemCache.

A dense song costs a minute of CPU to render once. Held in memory alone,
that minute came back with every restart of the studio. Every entry is
named by its key, which is its content (`render._stem_key`), so what is
read back is what would be rendered: float32 arrays, the ones the
StemCache holds, sample for sample.

- **Where**: `<data dir>/render-cache/<engine>/`. `<engine>` is a hash of
  every Python file of synthlab, the native kernels' build and the
  libraries they call: any change of code is an empty store, so a render
  never outlives the code that made it. Other engines' folders are deleted.
- **What**: the song's own work (`KEPT`), never the loop's stems (a knob
  dragged makes one a move).
- **Bounds**: `MAX_BYTES`, the least recently read out first; nothing is
  written with less than `MIN_FREE` left on the disk.
- **Never in the way**: one background thread writes, a file is whole
  before it has its name, and any fault is a miss.
- `clear` with `StudioService.reset_caches`: what a sample's absence
  rendered must not outlive the sample's arrival."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import threading
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path

import numpy as np

KEPT = ("master-section:", "cycle-", "return:")
MAX_BYTES = 3 << 30
MIN_FREE = 5 << 30
DIR = "render-cache"


@lru_cache(maxsize=1)
def engine() -> str:
    """This code's name: see the module docstring."""
    import scipy

    from .._native import kernel

    root = Path(__file__).resolve().parents[1]
    h = hashlib.sha1(f"{np.__version__} {scipy.__version__}".encode())
    try:
        import synthlab_dsp

        h.update(json.dumps(synthlab_dsp.build_info(), sort_keys=True).encode())
        h.update(Path(synthlab_dsp.synthlab_dsp.__file__).read_bytes())
    except ImportError, AttributeError, OSError:
        h.update(b"numpy")
    h.update(f"{kernel('lfilter') is None} ".encode())
    h.update(os.environ.get("SYNTHLAB_NATIVE_OFF", "").encode())
    for f in sorted(root.rglob("*.py")):
        h.update(f.relative_to(root).as_posix().encode() + b"\0" + f.read_bytes())
    return h.hexdigest()[:16]


class RenderStore:
    def __init__(self, data_dir: Path, max_bytes: int = MAX_BYTES) -> None:
        self.root = Path(data_dir) / DIR
        self.max_bytes = max_bytes
        self._lock = threading.Lock()
        self._age = 0  # `clear` moves it: what is still queued is dropped
        self._swept = False
        self._held: int | None = None  # bytes on disk, None: not counted yet
        self._writer = ThreadPoolExecutor(1, thread_name_prefix="render-store")

    @property
    def dir(self) -> Path:
        return self.root / engine()

    def _path(self, key: str) -> Path:
        return self.dir / (hashlib.sha1(key.encode()).hexdigest()[:24] + ".npz")

    def get(self, key: str) -> dict | None:
        """The arrays (and `levels`) `put` was given, or None."""
        if not key.startswith(KEPT):
            return None
        path = self._path(key)
        try:
            with np.load(path, allow_pickle=False) as z:
                out = {k: z[k] for k in z.files}
            os.utime(path)  # read now: the last to go
        except Exception:  # noqa: BLE001 — absent, cut short, locked: a miss
            return None
        if "levels" in out:
            out["levels"] = {
                k: tuple(v) for k, v in json.loads(str(out["levels"])).items()
            }
        return out

    def put(self, key: str, fields: dict) -> None:
        if key.startswith(KEPT):
            self._writer.submit(self._write, self._age, key, fields)

    def _write(self, age: int, key: str, fields: dict) -> None:
        try:
            if not self._swept:
                self._swept = True
                self._sweep()
            path = self._path(key)
            if path.exists() or not self.root.parent.is_dir():
                return
            path.parent.mkdir(parents=True, exist_ok=True)
            if shutil.disk_usage(path.parent).free < MIN_FREE:
                return
            tmp = path.with_suffix(".tmp")
            plain = {k: v for k, v in fields.items() if isinstance(v, np.ndarray)}
            if "levels" in fields:
                plain["levels"] = np.array(json.dumps(fields["levels"]))
            with tmp.open("wb") as f:
                np.savez(f, **plain)
            with self._lock:
                if age != self._age:
                    tmp.unlink(missing_ok=True)
                    return
                size = tmp.stat().st_size
                tmp.replace(path)
                if self._held is not None:
                    self._held += size
            self._prune()
        except Exception:  # noqa: BLE001 — a cache: the render stands without it
            return

    def _sweep(self) -> None:
        """Other engines' renders, and what a killed studio was writing."""
        if not self.root.is_dir():
            return
        for d in self.root.iterdir():
            if d.is_dir() and d.name != engine():
                shutil.rmtree(d, ignore_errors=True)
        for f in self.dir.glob("*.tmp"):
            f.unlink(missing_ok=True)

    def _prune(self) -> None:
        """Back under `max_bytes`. The folder is listed for the first write
        and when the running count says it is over, never for every write:
        a full store is some 300 files, stat'ed while the song's own
        renders wait for the interpreter."""
        if self._held is not None and self._held <= self.max_bytes:
            return
        rows = [
            (s.st_mtime, s.st_size, f)
            for f in self.dir.glob("*.npz")
            for s in (f.stat(),)
        ]
        held = sum(size for _t, size, _f in rows)
        for _t, size, f in sorted(rows, key=lambda r: r[0])[:-1]:
            if held <= self.max_bytes:
                break
            f.unlink(missing_ok=True)
            held -= size
        self._held = held

    def clear(self) -> None:
        with self._lock:
            self._age += 1
            self._held = None
            for f in self.dir.glob("*.npz"):
                f.unlink(missing_ok=True)

    def settle(self) -> None:
        """Wait for what is queued (tests, and a studio closing)."""
        self._writer.submit(lambda: None).result()
