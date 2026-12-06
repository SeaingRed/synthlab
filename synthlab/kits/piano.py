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
- **The live set** (`zones(..., live=True)`, `live_payload`): what the keys
  play. `LIVE_COUNT` layers spread over the kit's (`live_layers`), each
  sample ringing until it falls `LIVE_FLOOR_DB` under its peak (its own
  ring: 24 s at A0, 15 s at C4, 4 s at C8; the last `FADE` s faded:
  `_cut`) under its own id ("piano/C4v4@live"), so the engine renders the
  same set the worklet reads. Sent as int16 (about 420 MB for Salamander),
  built once and kept in the piano's folder (`live_bytes`). A render plays
  every layer and the whole files.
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
# what a project playing the piano credits (its NOTES.txt) and the card shows
CREDIT = "Salamander Grand Piano V3 by Alexander Holm, CC-BY 3.0"
CREDIT_URL = "https://github.com/sfzinstruments/SalamanderGrandPiano"
PREFIX = "piano/"
LEAD = 0.002  # s kept before the hammer
_NAME = re.compile(r"[A-G]#?\d+v\d+(@live)?|rel\d+|harm[SL][A-G]#?\d|pedal[DU][12]")
LIVE_COUNT = 6  # layers on the keys
LIVE_FLOOR_DB = 60.0  # a live sample rings until it is this far under its peak
FADE = 0.5  # s of fade at its end
LIVE_REV = 2  # bump when the live set changes: its URL and its file follow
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


def live_layers(count: int) -> tuple[int, ...]:
    """The layers (1-based) the keys play, of `count`: `LIVE_COUNT` spread
    evenly from the softest to the hardest (all of them when there are fewer)."""
    k = min(LIVE_COUNT, count)
    if k <= 1:
        return (1,) * k
    return tuple(sorted({1 + round(i * (count - 1) / (k - 1)) for i in range(k)}))


_TUNE = re.compile(r"#define\s+\$TUNE(\d+)\s+(-?\d+(?:\.\d+)?)")


def retuned_cents(root: Path) -> list[float]:
    """The retuned version's cents, a region each in the map's order
    (`Data/tune_ret.txt`: `$TUNE01` is the first region's), from the extras."""
    try:
        text = (root / "Data" / "tune_ret.txt").read_text(encoding="utf-8")
    except OSError as err:
        raise fetch.KitError(_EXTRAS_MISSING) from err
    found = {int(k): float(v) for k, v in _TUNE.findall(text)}
    return [found.get(i + 1, 0.0) for i in range(max(found, default=0))]


@lru_cache(maxsize=4)
def _cents(root: str) -> tuple[float, ...]:
    return tuple(retuned_cents(Path(root)))


def zones(
    instrument: str,
    layers: tuple[int, ...] | None = None,
    live: bool = False,
    tuning: str = "natural",
) -> list:
    """The instrument's zone map: a zone per note and layer (`layers`, 1-based,
    picks some; None: every one — or with `live` the keys' set, its samples
    the cut ones), each spanning centre to centre; "retuned" gives each
    region its `retuned_cents` as the zone's fine tune."""
    from synthlab.sampler import Zone

    root = str(fetch.kit_dir(INSTRUMENTS[instrument]))
    m = _map(root)
    cents = _cents(root) if tuning == "retuned" else ()
    if live:
        layers = live_layers(len(m.layers))
    tag = "@live" if live else ""
    picked = [i for i in range(len(m.layers)) if layers is None or i + 1 in layers]
    centres = [(m.layers[i][0] + m.layers[i][1]) // 2 for i in picked]
    out = []
    for k, r in enumerate(m.regions):
        tune = cents[k] if k < len(cents) else 0.0
        for j, i in enumerate(picked):
            vlo = centres[j - 1] if j > 0 else 0
            vhi = centres[j + 1] if j + 1 < len(picked) else 127
            sid = f"{PREFIX}{r.name}v{i + 1}{tag}"
            out.append(Zone(sid, r.lo, r.hi, r.root, vlo, vhi, tune=tune))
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
    live = name.endswith("@live")
    name = name.removesuffix("@live")
    path = fetch.kit_dir(INSTRUMENTS[instrument]) / "Samples" / f"{name}.flac"
    if not live and not name[0].isupper():  # an extra: as it is, from its start
        if not path.is_file():
            return None
        try:
            return CACHE.get(path, SR)
        except fetch.KitError:
            return None
    if not path.is_file():
        return None
    try:
        x = CACHE.get(path, SR)
    except fetch.KitError:
        return None
    return _cut(x) if live else x


def _cut(x: np.ndarray) -> np.ndarray:
    """A live sample: its own ring, up to its last sample within
    `LIVE_FLOOR_DB` of its peak (the whole file when it never falls that
    far), its last `FADE` s faded out in a straight line to zero."""
    level = np.abs(x).max(axis=1) if x.ndim == 2 else np.abs(x)
    floor = float(level.max(initial=0.0)) * 10.0 ** (-LIVE_FLOOR_DB / 20.0)
    loud = np.flatnonzero(level > floor)
    n = int(loud[-1]) + 1 if len(loud) else len(x)
    y = np.array(x[:n], dtype=np.float32)
    f = min(n, int(round(FADE * SR)))
    if f > 1:
        y[n - f :] *= np.linspace(1.0, 0.0, f, dtype=np.float32)[:, None]
    y.flags.writeable = False
    return y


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


_EXTRAS_MISSING = (
    "The grand piano's extras (its tuning, release and pedal sounds) are "
    "not downloaded yet: download them on the sampler panel."
)
EXTRAS = {"salamander": fetch.PIANO_EXTRAS}


def extras_ready(instrument: str = "salamander") -> bool:
    """Are the instrument's extras downloaded? Held as `ready` is."""
    now = time.monotonic()
    tag = f"{instrument}+extras"
    with _READY_LOCK:
        hit = _READY.get(tag)
        if hit and now - hit[0] < READY_SECONDS:
            return hit[1]
    ok = bool(fetch.availability(EXTRAS[instrument]).get("ready"))
    with _READY_LOCK:
        _READY[tag] = (now, ok)
    return ok


def forget() -> None:
    """Drop what `ready` and the map remember (a download ended, a test moved
    the folder)."""
    with _READY_LOCK:
        _READY.clear()
    _map.cache_clear()
    _cents.cache_clear()
    _extras.cache_clear()


def require(instrument: str, extras: bool = False) -> None:
    """Raise `KitError` unless the instrument is here (and, `extras`, its
    extras too: a render that needs them never renders silence for them)."""
    if instrument not in INSTRUMENTS:
        raise fetch.KitError(f"No instrument called {instrument!r}.")
    if extras and ready(instrument) and not extras_ready(instrument):
        raise fetch.KitError(_EXTRAS_MISSING)
    if not ready(instrument):
        kit = INSTRUMENTS[instrument]
        mb = round(sum(e["size"] for e in fetch.manifest(kit)) / 1e6)
        raise fetch.KitError(
            f"The grand piano is not downloaded yet ({mb} MB): "
            "download it on the sampler panel."
        )


def missing(p) -> str:
    """What a patch's instrument needs that is not on this machine, as the
    sentence `require` would raise ("" when nothing is missing, or the
    patch plays no instrument): the page warms no keys and measures nothing
    while it waits for the download."""
    from synthlab import sampler

    inst = getattr(p, "sampler_instrument", "")
    if getattr(p, "osc1", "") != "sampler" or not inst:
        return ""
    try:
        require(inst, extras=sampler._wants_extras(p))
    except fetch.KitError as err:
        return str(err)
    return ""


def live_payload(instrument: str) -> bytes:
    """The keys' set as the worklet reads it (`sampler.pack_live`, int16): one
    source per live zone, as `sampler.render` reads that zone, and the
    zones the voice picks by (`vgain`: weight each by `velocity_gain`)."""
    from synthlab import sampler

    st = sampler.Settings(instrument=instrument)
    sources, info = [], []
    for z in zones(instrument, live=True):
        x = sampler.get(z.sample)
        zst = sampler.zone_settings(st, z)
        whole = None if x is None else sampler._whole_source(x, zst)
        if whole is not None:
            sources.append(({"s0": whole[1], "pitch": 0.0}, whole[0]))
        keep = ("lo", "hi", "root", "vlo", "vhi", "rr", "gain", "tune")
        src = len(sources) - 1 if whole is not None else -1
        info.append({k: getattr(z, k) for k in keep} | {"src": src})
    extra = {"slices": False, "zones": info, "vgain": True}
    return sampler.pack_live(sources, 2, extra, "i16")


def live_bytes(instrument: str, tuning: str = "natural") -> bytes:
    """`live_payload`, built once and kept in the piano's folder
    (`live/<id>-<LIVE_REV>.bin`): building decodes every live file.
    "retuned" is the same samples under a header whose zones carry their
    cents (`retune`): no second file."""
    if tuning == "retuned":
        return retune(
            live_bytes(instrument), zones(instrument, live=True, tuning=tuning)
        )
    d = fetch.kit_dir(INSTRUMENTS[instrument]) / "live"
    path = d / f"{instrument}-{LIVE_REV}.bin"
    if path.is_file():
        return path.read_bytes()
    body = live_payload(instrument)
    d.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".part")
    tmp.write_bytes(body)
    tmp.replace(path)
    _drop_old(d, path.name)
    return body


def _drop_old(d: Path, keep: str) -> None:
    """Remove the live folder's files of an older `LIVE_REV` (each a few
    hundred MB) once its new one is built."""
    kind = "-extras-" if "-extras-" in keep else "-"
    for old in d.glob("*.bin"):
        same_kind = ("-extras-" in old.name) == (kind == "-extras-")
        if same_kind and old.name != keep:
            old.unlink(missing_ok=True)


def retune(body: bytes, tuned: list) -> bytes:
    """A live set (`sampler.pack_live`'s wire) with each zone's `tune` from
    `tuned` (the same map, in the same order): only the header moves."""
    import json
    import struct

    n = struct.unpack("<I", body[:4])[0]
    meta = json.loads(body[4 : 4 + n])
    for info, z in zip(meta["zones"], tuned, strict=True):
        info["tune"] = z.tune
    head = json.dumps(meta, separators=(",", ":")).encode()
    head += b" " * (-len(head) % 4)
    return struct.pack("<I", len(head)) + head + body[4 + n :]


# --- the extras: the key-up noises and the string resonance -------------------
# Played from a key's release (`release_sounds`, `Synth.note` beside
# `feel.release_noise`): Salamander's own groups and levels, read from its
# `Data/hammer.txt` and `Data/str_res.txt`. Its quiet third resonance set
# (harmV3, a -58 dB peak) is left out, under everything else.

EXTRAS_TAIL = 3.25  # s a note's buffer keeps past its gate for the resonance
RELEASE_TAIL = 0.5  # s for the key-up noise alone
_TOKEN = re.compile(r"(<\w+>)|(\w+)=(\S+)")
_EXTRA_FILES = {"release": "hammer.txt", "resonance": "str_res.txt"}


@dataclass(frozen=True)
class Extra:
    sample: str  # "piano/rel40", "piano/harmLC4"
    lo: int
    hi: int
    root: int
    vlo: int
    vhi: int
    gain: float  # its group's volume, as a gain
    veltrack: float  # 0..1 of the velocity curve (v^2) it follows
    rt_decay: float  # dB a second the key was held


def read_extras(root: Path, kind: str) -> list[Extra]:
    """One of the extras' SFZ files ("release": hammer.txt, "resonance":
    str_res.txt) as its regions, each with its group's opcodes; harmV3 is
    left out."""
    try:
        text = (root / "Data" / _EXTRA_FILES[kind]).read_text(encoding="utf-8")
    except OSError as err:
        raise fetch.KitError(_EXTRAS_MISSING) from err
    text = "\n".join(line.split("//")[0] for line in text.splitlines())
    out, group, region = [], {}, None

    def close(r):
        if r is None:
            return
        op = {**group, **r}
        name = op.get("sample", "").removesuffix(".$EXT")
        if "harmV3" in name or not name:
            return
        key = op.get("key")
        lo = int(op.get("lokey", key if key is not None else 0))
        hi = int(op.get("hikey", key if key is not None else 127))
        out.append(
            Extra(
                PREFIX + name,
                lo,
                hi,
                int(op.get("pitch_keycenter", key if key is not None else lo)),
                int(op.get("lovel", 0)),
                int(op.get("hivel", 127)),
                10.0 ** (float(op.get("volume", 0.0)) / 20.0),
                float(op.get("amp_veltrack", 100.0)) / 100.0,
                float(op.get("rt_decay", 0.0)),
            )
        )

    for head, k, v in _TOKEN.findall(text):
        if head:
            close(region)
            region = {} if head == "<region>" else None
            if head in ("<group>", "<master>"):
                group = {}
        elif region is not None:
            region[k] = v
        else:
            group[k] = v
    close(region)
    return out


@lru_cache(maxsize=8)
def _extras(root: str, kind: str) -> tuple[Extra, ...]:
    return tuple(read_extras(Path(root), kind))


def read_at(x: np.ndarray, ratio: float) -> np.ndarray:
    """`x` (n, 2) read at `ratio` times its speed, straight lines between
    samples (the live voice's read)."""
    n = len(x)
    if n < 2:
        return np.zeros((0, 2))
    m = int(np.floor((n - 1) / ratio)) + 1
    pos = np.arange(m) * ratio
    i0 = np.minimum(np.floor(pos).astype(np.int64), n - 2)
    fr = (pos - i0)[:, None]
    return x[i0] * (1.0 - fr) + x[i0 + 1] * fr


def release_sounds(
    instrument: str,
    key: int,
    velocity: float,
    held: float,
    release: float,
    resonance: float,
) -> np.ndarray | None:
    """What a key's release adds (m, 2), from the release on: its key-up
    noise at `release` and its string resonance at `resonance` (0..2: the
    SFZ's 0..200 % amounts), each zone that holds the key and the note's
    velocity read at the key's pitch, x its volume x the velocity curve
    ((1 - track) + track v^2, v the 0..127 step over 127) x its decay over
    the `held` seconds. None when nothing plays."""
    from synthlab.sampler import velocity_step

    root = str(fetch.kit_dir(INSTRUMENTS[instrument]))
    vs = velocity_step(velocity)
    vn = vs / 127.0
    parts = []
    for kind, amount in (("release", release), ("resonance", resonance)):
        if amount <= 0:
            continue
        for z in _extras(root, kind):
            if not (z.lo <= key <= z.hi and z.vlo <= vs <= z.vhi):
                continue
            x = load(z.sample, instrument)
            if x is None:
                continue
            level = amount * z.gain * ((1.0 - z.veltrack) + z.veltrack * vn * vn)
            level *= 10.0 ** (-z.rt_decay * held / 20.0)
            parts.append(read_at(x, 2.0 ** ((key - z.root) / 12.0)) * level)
    if not parts:
        return None
    out = np.zeros((max(len(p) for p in parts), 2))
    for part in parts:
        out[: len(part)] += part
    return out


def extras_tail(p) -> float:
    """Seconds a note's buffer keeps past its gate for the patch's extras."""
    if not getattr(p, "sampler_instrument", ""):
        return 0.0
    if float(getattr(p, "piano_resonance", 0.0) or 0.0) > 0:
        return EXTRAS_TAIL
    if float(getattr(p, "piano_release", 0.0) or 0.0) > 0:
        return RELEASE_TAIL
    return 0.0


def extras_payload(instrument: str) -> bytes:
    """The extras as the live keys read them (`sampler.pack_live`, int16):
    one source per zone (`load`'s samples, the engine's) and `extras`, each
    zone's kind, keys, velocities, root, gain, velocity tracking and decay,
    as `release_sounds` reads them."""
    from types import SimpleNamespace

    from synthlab import sampler

    root = str(fetch.kit_dir(INSTRUMENTS[instrument]))
    sources, info = [], []
    for kind in ("release", "resonance"):
        for z in _extras(root, kind):
            x = load(z.sample, instrument)
            if x is None:
                continue
            n = len(x)
            src = SimpleNamespace(buf=x, end=n, lo=0, hi=n, looping=False)
            sources.append(({}, src))
            keep = ("lo", "hi", "root", "vlo", "vhi", "gain", "veltrack", "rt_decay")
            row = {k: getattr(z, k) for k in keep}
            info.append(row | {"kind": kind, "src": len(sources) - 1})
    return sampler.pack_live(sources, 2, {"slices": False, "extras": info}, "i16")


def extras_bytes(instrument: str) -> bytes:
    """`extras_payload`, built once beside the live set
    (`live/<id>-extras-<LIVE_REV>.bin`)."""
    d = fetch.kit_dir(INSTRUMENTS[instrument]) / "live"
    path = d / f"{instrument}-extras-{LIVE_REV}.bin"
    if path.is_file():
        return path.read_bytes()
    body = extras_payload(instrument)
    d.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".part")
    tmp.write_bytes(body)
    tmp.replace(path)
    _drop_old(d, path.name)
    return body


PEDAL_DB = {"D": -20.0, "U": -19.0}  # Data/pedal.txt's volumes: down, up


def pedal_wav(instrument: str, name: str) -> bytes | None:
    """A pedal noise ("D1", "D2": down; "U1", "U2": up) as a 16-bit WAV at
    its SFZ volume (`PEDAL_DB`), for the page to play on the pedal; None
    for any other name or a file not here."""
    from synthlab.audio import wav_bytes

    if name not in ("D1", "D2", "U1", "U2"):
        return None
    x = load(f"{PREFIX}pedal{name}", instrument)
    if x is None:
        return None
    return wav_bytes(
        np.asarray(x, dtype=np.float64) * 10.0 ** (PEDAL_DB[name[0]] / 20.0)
    )
