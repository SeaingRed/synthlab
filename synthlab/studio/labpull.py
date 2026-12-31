"""A part taken out of one stem: what "Pull out…" does past the model.

The separation model knows drums, bass, vocals, other (guitar, piano).
A narrower request — the kick, the sub, the backing vocals — is an
approximation made here from the stem itself, with no second model:

- **drums** (`drum_masks`): `analysis.drumhits` says what was hit and when;
  a non-negative factorisation of the stem's spectrum then learns what each
  of those drums looks like, its activations allowed only from its own hits
  on, and each part is the stem through the soft mask its share makes. Two
  drums on the same step are told apart by their spectra. What no hit
  explains (a tom, a shaker, room) has components of its own and goes to
  `rest`, never to a drum. The masks sum to one, so "the drums but the
  kick" is the drums less exactly what "the kick" is.
- **bass**: `sub` is the stem under `SUB_HZ`, zero phase; the rest is the
  stem less it.
- **vocals**: `lead` is what stands in the middle of the stereo picture,
  `backing` what is panned or doubled wide. A harmony sung dead centre
  stays with the lead, and a mono stem has no sides to take.

`take(stem, audio, classes)` is the one entry; `PullError` says, for the
page, why a stem does not hold what was asked. Pure functions on audio:
where it is stored is `sources.save_part`'s, the words `labask.py`'s.
"""

from __future__ import annotations

from collections.abc import Callable

import numpy as np
from scipy.signal import butter, sosfiltfilt

from ..analysis import drumhits
from ..analysis.drumhits import BODY, HIGH, MID
from ..core import SR
from ..stems import Cancelled

SUB_HZ = 90.0
DRUM_CLASSES = ("kick", "snare", "clap", "hat", "ring", "rest")
_N, _HOP = 1024, 256  # 23 ms frames: an attack stays an attack
_LEAD = _N // _HOP // 2
_BANDS = 72
_ROUNDS = 40
_PER_BLOCK = 4096  # frames masked at a time (a song is never whole as a STFT)
# seconds each drum may sound for after its hit
_LAST = {"kick": 0.5, "snare": 0.45, "clap": 0.4, "hat": 0.35, "ring": 2.5}
_RINGS = 0.3  # a high hit that takes this long to fall 15 dB is a cymbal
_CLAP_DB = 9.0  # body this far under the mids: a clap, not a snare
_TOM_DB = 20.0  # body this far over the mids: a tom
_OVER_KICK_DB = 8.0  # mids this far over the plain kicks': something is on it
_NARROW_DB = -30.0  # side under the mid by more: nothing is beside the lead


class PullError(ValueError):
    """The stem does not hold what was asked for; str(err) is the page's."""


def _check(cancel) -> None:
    if cancel and cancel():
        raise Cancelled("Cancelled.")


# --- a STFT in blocks ---------------------------------------------------------


def _blocks(audio: np.ndarray):
    """(first frame, the spectra (channels, frames, bins)) of `audio` (n, 2),
    `_PER_BLOCK` frames at a time. Frame i is centred on sample
    (i - `_LEAD`) * _HOP: every sample has its full overlap."""
    x = np.pad(audio, ((_N, 2 * _N), (0, 0))).T.astype(np.float32)
    win = np.hanning(_N + 1)[:-1].astype(np.float32)
    count = len(audio) // _HOP + 2 * _LEAD + 1
    frames = np.lib.stride_tricks.sliding_window_view(x, _N, axis=1)[:, ::_HOP]
    for a in range(0, count, _PER_BLOCK):
        yield a, np.fft.rfft(frames[:, a : min(a + _PER_BLOCK, count)] * win, axis=2)


def _masked(audio: np.ndarray, gain, cancel=None) -> np.ndarray:
    """`audio` through a time-frequency gain: `gain(first, spectra)` is
    (frames, bins). Hann in, Hann out, divided by their overlap: a gain of
    one gives the audio back."""
    win = np.hanning(_N + 1)[:-1].astype(np.float32)
    n = len(audio)
    out = np.zeros((2, n + 2 * _N + _HOP), dtype=np.float32)
    weight = float(np.sum(win**2)) / _HOP  # constant: Hann^2 at a quarter hop
    for first, spec in _blocks(audio):
        _check(cancel)
        got = np.fft.irfft(spec * gain(first, spec), _N, axis=2).astype(np.float32)
        got *= win / weight
        k = got.shape[1]
        for lag in range(_N // _HOP):  # frames that do not overlap, at once
            sel = got[:, lag::4].reshape(2, -1)
            at = (first + lag) * _HOP
            out[:, at : at + sel.shape[1]] += sel
        del k
    return out[:, _N : _N + n].T


# --- drums --------------------------------------------------------------------


def _band_matrix() -> np.ndarray:
    """(bins, `_BANDS`) triangles on a log scale from 40 Hz, one a bin at the
    bottom: rows sum to one, so it reads bins into bands and masks back."""
    freqs = np.fft.rfftfreq(_N, 1.0 / SR)
    centres = np.geomspace(40.0, SR / 2, _BANDS)
    centres = np.unique(np.maximum(centres, freqs[1] * np.arange(1, _BANDS + 1) * 0.5))
    at = np.interp(freqs, centres, np.arange(len(centres)))
    lo = np.minimum(at.astype(int), len(centres) - 1)
    hi = np.minimum(lo + 1, len(centres) - 1)
    m = np.zeros((len(freqs), len(centres)), dtype=np.float32)
    rows = np.arange(len(freqs))
    np.add.at(m, (rows, lo), 1.0 - (at - lo))
    np.add.at(m, (rows, hi), at - lo)
    return m


def name_hits(audio: np.ndarray) -> tuple[dict[str, list[float]], bool]:
    """({class: [seconds]}, sure): every hit in a drum stem by the drum it
    is, under two when two sound together. `drumhits.classify` names them;
    what it does not need for a pattern is read here:

    - a snare or a clap that always falls on a kick (four on the floor) is
      one kick in two with far more in the mids than the rest;
    - a clap is a "snare" with no body under it; one that lands on a kick
      cannot show that, so it is the kind this recording plays alone — and
      `sure` is False when it plays neither alone;
    - a tom is a "snare" with nothing in the mids: left to `rest`;
    - a high hit that rings on is a cymbal."""
    hits = drumhits.classify(drumhits.find_hits(audio))
    kicks = [max(h.levels[MID], 0.0) for h in hits if "kick" in h.lanes]
    plain = float(np.percentile(kicks, 20)) if len(kicks) > 2 else np.inf
    found: dict[str, list[float]] = {}
    under: list[float] = []  # backbeats with a kick on them
    for h in hits:
        back = "snare" in h.lanes
        if "kick" in h.lanes:
            found.setdefault("kick", []).append(h.time)
            if back or h.levels[MID] >= plain + _OVER_KICK_DB:
                under.append(h.time)
        elif back:
            body, mid = h.levels[BODY], h.levels[MID]
            if body - mid < _TOM_DB:
                clap = body < max(mid, h.levels[HIGH]) - _CLAP_DB
                found.setdefault("clap" if clap else "snare", []).append(h.time)
        if "hat" in h.lanes or "ohat" in h.lanes:
            name = "ring" if h.decay >= _RINGS else "hat"
            found.setdefault(name, []).append(h.time)
    snares, claps = len(found.get("snare", ())), len(found.get("clap", ()))
    if under:
        found.setdefault("clap" if claps > snares else "snare", []).extend(under)
    return found, bool(snares or claps)


def _components(hits: dict, frames: int) -> tuple[list[str], np.ndarray]:
    """(the class of each component, their activations at the start): for a
    drum two, its attack and its body, zero but after its own hits (a zero
    stays zero in the updates); for `rest` two that may sound anywhere."""
    names, rows = [], []
    for name, at in hits.items():
        last = int(_LAST[name] * SR / _HOP)
        attack = np.zeros(frames, np.float32)
        body = np.zeros(frames, np.float32)
        ramp = np.exp(-np.arange(last, dtype=np.float32) / max(last / 4.0, 1.0))
        for seconds in at:
            i = max(0, int(seconds * SR / _HOP) + _LEAD - 1)
            attack[i : i + 5] = 1.0
            k = min(last, frames - i)
            body[i : i + k] = np.maximum(body[i : i + k], ramp[:k])
        if name == "hat":  # a hat under a backbeat is not written down as a
            for seconds in (*hits.get("snare", ()), *hits.get("clap", ())):
                i = max(0, int(seconds * SR / _HOP) + _LEAD - 1)  # hit: let the
                k = min(last, frames - i)  # spectra say whether it is there
                attack[i : i + 5] = np.maximum(attack[i : i + 5], 0.2)
                body[i : i + k] = np.maximum(body[i : i + k], 0.2 * ramp[:k])
        names += [name, name]
        rows += [attack, body]
    names += ["rest", "rest"]
    rows += [np.full(frames, 0.05, np.float32)] * 2
    return names, np.stack(rows)


def _prior(name: str, k: int, centres: np.ndarray) -> np.ndarray:
    """What a drum's spectrum starts from: rough, the data decides."""
    f = centres
    low = 1.0 / (1.0 + (f / 160.0) ** 2)
    high = (f / 6000.0) ** 2 / (1.0 + (f / 6000.0) ** 2)
    mids = np.exp(-0.5 * (np.log2(f / 1500.0) / 1.6) ** 2)
    shape = {
        "kick": low + (0.05 if k == 0 else 0.002),
        "snare": mids + 0.4 * np.exp(-0.5 * (np.log2(f / 220.0) / 0.6) ** 2),
        "clap": mids,
        "hat": high + 0.001,
        "ring": high + 0.01,
        "rest": np.exp(-0.5 * (np.log2(f / (300.0 if k else 1200.0)) / 1.5) ** 2),
    }[name]
    return (shape / shape.sum()).astype(np.float32)


def drum_masks(audio: np.ndarray, cancel: Callable[[], bool] | None = None):
    """(hits, sure, gain): `name_hits`, and `gain(classes)` — the `_masked`
    gain that keeps those classes' share of every frame and bin."""
    hits, sure = name_hits(audio)
    if not hits:
        raise PullError("No drum hits were found in the drums stem.")
    to_bands = _band_matrix()
    parts = []
    for _first, spec in _blocks(audio):
        _check(cancel)
        parts.append(np.sqrt(np.mean(np.abs(spec) ** 2, axis=0)) @ to_bands)
    v = np.concatenate(parts).T.astype(np.float32)  # (bands, frames)
    v += 1e-6 * float(v.max()) + 1e-12
    names, h = _components(hits, v.shape[1])
    freqs = np.fft.rfftfreq(_N, 1.0 / SR)
    centres = np.maximum(freqs @ to_bands / np.maximum(to_bands.sum(axis=0), 1e-6), 20)
    w = np.stack(
        [_prior(n, names[:i].count(n), centres) for i, n in enumerate(names)], axis=1
    )
    h = h * (v.sum(axis=0) + 1e-9)
    # multiplicative updates for the KL divergence; `rest` pays for what it
    # explains, so a drum's own hits stay the drum's
    cost = np.array([0.35 if n == "rest" else 0.0 for n in names], np.float32)[:, None]
    for _ in range(_ROUNDS):
        _check(cancel)
        ratio = v / (w @ h + 1e-9)
        h *= (w.T @ ratio) / (w.sum(axis=0)[:, None] + cost + 1e-9)
        ratio = v / (w @ h + 1e-9)
        w *= (ratio @ h.T) / (h.sum(axis=1)[None] + 1e-9)
        scale = w.sum(axis=0) + 1e-9
        w /= scale
        h *= scale[:, None]
    share = {}
    for name in dict.fromkeys(names):
        at = [i for i, n in enumerate(names) if n == name]
        share[name] = (w[:, at] @ h[at]) ** 2
    total = sum(share.values()) + 1e-20

    def gain(classes):
        kept = sum((share[c] for c in classes if c in share), np.zeros_like(v))
        mask = (kept / total).T

        def at(first: int, spec: np.ndarray) -> np.ndarray:
            return mask[first : first + spec.shape[1]] @ to_bands.T

        return at

    return hits, sure, gain


def _drum_part(audio, classes, cancel) -> tuple[np.ndarray, str]:
    hits, sure, gain = drum_masks(audio, cancel)
    classes, note = set(classes), ""
    if {"snare", "clap"} & classes and not {"snare", "clap"} <= classes:
        want = "snare" if "snare" in classes else "clap"
        other = "clap" if want == "snare" else "snare"
        if want not in hits and other in hits:
            if want == "clap" and sure:
                raise PullError("No clap was heard apart from the snare.")
            classes.add(other)
            note = (
                "every backbeat has a kick on it, so snare and clap are not told apart"
                if not sure
                else f"it reads as a {other}, not a {want}"
            )
    missing = [c for c in DRUM_CLASSES if c in classes and c not in hits]
    if len(missing) == len(classes):
        word = {"hat": "hi-hat", "ring": "cymbal"}.get(missing[0], missing[0])
        raise PullError(f"No {word} was heard in the drums stem.")
    return _masked(audio, gain(classes), cancel), note


# --- bass and vocals ----------------------------------------------------------


def _sub(audio: np.ndarray) -> np.ndarray:
    sos = butter(4, SUB_HZ, fs=SR, output="sos")
    return sosfiltfilt(sos, audio, axis=0).astype(np.float32)


def _lead(audio: np.ndarray, cancel) -> np.ndarray:
    """What is the same on both sides, bin by bin: the middle, weighed down
    where the sides are strong. Loudness is not touched where they are not."""
    mid, side = audio.mean(axis=1), (audio[:, 0] - audio[:, 1]) / 2.0
    level = float(np.mean(mid**2))
    if float(np.mean(side**2)) < level * 10.0 ** (_NARROW_DB / 10.0):
        raise PullError(
            "These vocals are mono: lead and backing sit on top of each other."
        )

    def gain(_first: int, spec: np.ndarray) -> np.ndarray:
        m = np.abs(spec[0] + spec[1]) ** 2
        s = np.abs(spec[0] - spec[1]) ** 2
        # over a few frames and bins: a lone bin's balance is chance
        for axis in (0, 1):
            m, s = (_smooth(a, axis) for a in (m, s))
        return (m / (m + 4.0 * s + 1e-12)).astype(np.float32)

    both = np.column_stack([mid, mid]).astype(np.float32)
    # the mask is read from the stereo stem and laid on its middle
    spectra = iter(_blocks(audio))
    return _masked(both, lambda first, _spec: gain(first, next(spectra)[1]), cancel)


def _smooth(a: np.ndarray, axis: int) -> np.ndarray:
    p = np.pad(a, [(1, 1) if i == axis else (0, 0) for i in range(2)], mode="edge")
    n = a.shape[axis]
    return sum(np.take(p, range(k, k + n), axis=axis) for k in range(3)) / 3.0


# --- the entry ----------------------------------------------------------------


def take(
    stem: str,
    audio: np.ndarray,
    classes,
    cancel: Callable[[], bool] | None = None,
) -> tuple[np.ndarray, str]:
    """(`classes` of the stem's audio (n, 2), a note for the page or ""):
    drums' are `DRUM_CLASSES`, bass's "sub", vocals' "lead" / "backing".
    What is left out is `audio` less it, exactly. `PullError` when the stem
    does not hold it, `Cancelled` when `cancel()` says stop."""
    x = np.asarray(audio, dtype=np.float32)
    if not len(x) or float(np.max(np.abs(x))) < 1e-4:
        raise PullError(f"The {stem} stem is silent.")
    if stem == "drums":
        return _drum_part(x, classes, cancel)
    if stem == "bass" and set(classes) == {"sub"}:
        return _sub(x), ""
    if stem == "vocals" and set(classes) <= {"lead", "backing"}:
        if len(set(classes)) == 2:
            return x, ""
        lead = _lead(x, cancel)
        return (lead if "lead" in classes else x - lead), ""
    raise PullError(f"Nothing narrower can be taken out of the {stem} stem.")
