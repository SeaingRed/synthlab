"""The grand piano as a sampler zone map (docs/engine.md, "The grand piano").

Salamander Grand Piano V3 (Alexander Holm, CC-BY 3.0; `fetch.PIANO`, downloaded on
request) is 30 notes sampled every minor third from A0, each in 16 velocity
layers. The sampler plays it as a zone map (`sampler.pick_zones`,
`_render_zones`), so a piano note gets the sound's filter, envelopes, FX,
render keys and live voice like any sampler note. This module only builds
that map and loads its files:

- **The map** comes from the kit's own `Data/region.txt` (each note's keys and
  key centre) and `Data/notes.txt` (each layer's velocity range). A layer's
  zone spans from the previous layer's centre to the next layer's (a centre
  is the middle of its range, rounded down), so `pick_zones` crossfades the two
  layers either side of a velocity, equal power. Salamander's own ranges
  don't overlap and would step from layer to layer.
- **A zone's sample** is "piano/<note>v<layer>": `sampler.get` hands it here.
  A file is decoded, resampled 48 k → `SR` (`resample_poly`), and cut to
  start `LEAD` s before its hammer (the first sample at 1 % of its peak).
  It is held read-only in `CACHE`, the drum kit's byte-bounded LRU.
- **`velocity_gain`**: the synth multiplies a note by its velocity, and the
  layers carry the piano's own dynamics. An instrument zone is weighted by
  v^-0.5, so the net level is √v times the layer's own level.
- **`require`**: a render that needs the piano while it is not downloaded
  raises `KitError`. Silence is never rendered (and cached) in its place.
"""

from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np

from synthlab.core import SR
from synthlab.kits import fetch
from synthlab.kits.play import SampleCache

INSTRUMENTS = {"salamander": fetch.PIANO}
PREFIX = "piano/"
LEAD = 0.002  # s kept before the hammer
_NAME = re.compile(r"[A-G]#?\d+v\d+")
_REGION = re.compile(
    r"lokey=(\d+)\s+hikey=(\d+)\s+pitch_keycenter=(\d+)\s+sample=([A-G]#?\d+)\$VEL"
)
_LAYER = re.compile(r'vel_(\d+)\.txt"\s+lovel=(\d+)\s+hivel=(\d+)')


@dataclass(frozen=True)
class Region:
    lo: int
    hi: int
    root: int
    name: str  # "C4": its files are "C4v1".."C4v16"


@dataclass(frozen=True)
class PianoMap:
    regions: list[Region]
    layers: list[tuple[int, int]]  # (lovel, hivel), layer 1 first


def read_map(root: Path) -> PianoMap:
    """The kit's own map: its regions (keys, key centre, note name) and
    its layers' velocity ranges, in order."""
    try:
        regions = (root / "Data" / "region.txt").read_text(encoding="utf-8")
        notes = (root / "Data" / "notes.txt").read_text(encoding="utf-8")
    except OSError as err:
        raise fetch.KitError(
            "The grand piano's map is missing: download it again."
        ) from err
    rs = [Region(int(a), int(b), int(c), d) for a, b, c, d in _REGION.findall(regions)]
    layers = sorted((int(n), int(lo), int(hi)) for n, lo, hi in _LAYER.findall(notes))
    if not rs or not layers:
        raise fetch.KitError("The grand piano's map cannot be read: download it again.")
    return PianoMap(rs, [(lo, hi) for _, lo, hi in layers])


@lru_cache(maxsize=4)
def _map(root: str) -> PianoMap:
    return read_map(Path(root))


def zones(instrument: str, layers: tuple[int, ...] | None = None) -> list:
    """The instrument's zone map: a zone per note and layer (`layers`, 1-based,
    picks some; None: every one), each spanning centre to centre."""
    from synthlab.sampler import Zone

    m = _map(str(fetch.kit_dir(INSTRUMENTS[instrument])))
    picked = [i for i in range(len(m.layers)) if layers is None or i + 1 in layers]
    centres = [(m.layers[i][0] + m.layers[i][1]) // 2 for i in picked]
    out = []
    for r in m.regions:
        for j, i in enumerate(picked):
            vlo = centres[j - 1] if j > 0 else 0
            vhi = centres[j + 1] if j + 1 < len(picked) else 127
            out.append(Zone(f"{PREFIX}{r.name}v{i + 1}", r.lo, r.hi, r.root, vlo, vhi))
    return out


def velocity_gain(velocity) -> float:
    """An instrument zone's weight for a note's velocity (0..1): v^-0.5,
    so with the synth's own x v the net is √v."""
    try:
        v = float(np.asarray(velocity, dtype=np.float64).ravel()[0])
    except (TypeError, ValueError, IndexError):
        v = 1.0
    return 1.0 / np.sqrt(min(1.0, max(v, 1.0 / 127.0)))


class _PianoCache(SampleCache):
    """The kit's cache, its files prepared for a piano: band-limited
    resampling and the lead-in cut to `LEAD` before the hammer."""

    @staticmethod
    def _prepare(audio: np.ndarray, sr: int, want: int) -> np.ndarray:
        from scipy.signal import resample_poly

        x = audio[:, :2] if audio.shape[1] >= 2 else np.repeat(audio, 2, axis=1)
        if sr != want and len(x):
            g = np.gcd(sr, want)
            x = resample_poly(x, want // g, sr // g, axis=0)
        env = np.abs(x).max(axis=1) if len(x) else np.zeros(0)
        if len(env) and env.max() > 0:
            hit = int(np.argmax(env >= 0.01 * env.max()))
            x = x[max(0, hit - int(round(LEAD * want))) :]
        return np.ascontiguousarray(x, dtype=np.float32)


CACHE = _PianoCache(256 * 1_048_576)


def load(sid: str, instrument: str = "salamander") -> np.ndarray | None:
    """A zone's sample ("piano/C4v8") as stereo float32 at `SR`, or None for
    a name that is no note file or a file that is not there."""
    name = sid[len(PREFIX) :] if isinstance(sid, str) and sid.startswith(PREFIX) else ""
    if not _NAME.fullmatch(name):
        return None
    path = fetch.kit_dir(INSTRUMENTS[instrument]) / "Samples" / f"{name}.flac"
    if not path.is_file():
        return None
    try:
        return CACHE.get(path, SR)
    except fetch.KitError:
        return None


_READY: dict[str, tuple[float, bool]] = {}
_READY_LOCK = threading.Lock()
READY_SECONDS = 2.0  # how long an answer stands (a stat per file)


def ready(instrument: str = "salamander") -> bool:
    """Is the instrument downloaded (every file there at its size)? Held for
    `READY_SECONDS`: a render asks per note."""
    now = time.monotonic()
    with _READY_LOCK:
        hit = _READY.get(instrument)
        if hit and now - hit[0] < READY_SECONDS:
            return hit[1]
    ok = bool(fetch.availability(INSTRUMENTS[instrument]).get("ready"))
    with _READY_LOCK:
        _READY[instrument] = (now, ok)
    return ok


def forget() -> None:
    """Drop what `ready` and the map remember (a download ended, a test moved
    the folder)."""
    with _READY_LOCK:
        _READY.clear()
    _map.cache_clear()


def require(instrument: str) -> None:
    """Raise `KitError` unless the instrument is here."""
    if instrument not in INSTRUMENTS:
        raise fetch.KitError(f"No instrument called {instrument!r}.")
    if not ready(instrument):
        kit = INSTRUMENTS[instrument]
        mb = round(sum(e["size"] for e in fetch.manifest(kit)) / 1e6)
        raise fetch.KitError(
            f"The grand piano is not downloaded yet ({mb} MB): "
            "download it on the sampler panel."
        )
