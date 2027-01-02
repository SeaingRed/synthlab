"""A whole stem made longer or shorter at its own pitch, its attacks kept.

`sampler.time_stretch` (WSOLA) lays grains four deep, each free to slide 10
ms: fine for a bar, but over a drum stem one hit in twenty lands 15 ms or
more from its beat, and an attack is heard in every grain that holds it.
Here the recording is mostly **copied**, and its length made up between the
attacks:

- `attacks`: where sounds start, to the sample.
- Each attack is an anchor: it lands exactly `factor` times as late, and the
  `KEEP` after it is the recording, untouched.
- Between two anchors the audio is copied too, with **splices**: at each the
  read jumps some 50 ms on (shorter) or back (longer), where the two sides
  match best (`_lag`: a period of what is ringing), crossfaded. The last
  splice of a gap makes up exactly what is left, so nothing accumulates; an
  attack that was not found is off by about a jump at most.

`warp` is the same with a time map for a factor: points that say which sample
of the recording sounds at which sample of the result, straight lines between.
Its first and last samples are the recording's, so a recording warped a piece
at a time, each piece starting where the last one ended, joins without a seam.

Nothing is random: the same audio and factor give the same samples. Not a
causal unit and no oscillator: whole passes, made ahead (studio/longaudio.py).
"""

from __future__ import annotations

import numpy as np
from scipy.ndimage import maximum_filter1d

from .core import SR

KEEP = 0.060  # seconds after an attack left as recorded
PRE = 0.002  # ... and before it: the splice is over when it comes
JUMP = 0.050  # about how far one splice moves the read
SLIDE = 0.020  # how far from that a splice may look for a match
FADE = 0.050  # a splice's crossfade (shorter where there is less room)
_HOP = 64  # samples a frame of the attack finder
_RISE_DB = 6.0
_GAP = 0.030  # attacks closer than this are one


def attacks(audio: np.ndarray, sr: int = SR) -> np.ndarray:
    """The samples sounds start at, ascending: where the level of the whole
    signal, or of its top, rises `_RISE_DB` within 12 ms, taken back to where
    that rise begins."""
    x = np.asarray(audio, dtype=np.float32)
    x = x.mean(axis=1) if x.ndim == 2 else x
    frames = len(x) // _HOP
    if frames < 8:
        return np.zeros(0, dtype=int)
    top = np.diff(x, prepend=x[:1])
    k = max(2, int(0.008 * sr / _HOP))
    k2 = max(2, int(0.020 * sr / _HOP))
    rise = np.zeros(frames)
    for y in (x, top, np.diff(top, prepend=top[:1])):
        e = np.square(y[: frames * _HOP].reshape(frames, _HOP)).mean(axis=1)
        # (led in by itself: audio that starts loud does not attack there)
        e = np.convolve(np.r_[e[:1], e[:1], e[:1], e], np.ones(4) / 4, "valid")
        db = 10 * np.log10(e + 1e-12)
        db = np.maximum(db, db.max() - 50.0)
        # against the loudest of the 20 ms before: a low note's own ripple
        # is no attack
        was = maximum_filter1d(db, k2, origin=(k2 - 1) // 2, mode="nearest")
        rise[k:] = np.maximum(rise[k:], db[k:] - was[:-k])
    gap = max(1, int(_GAP * sr / _HOP))
    found: list[int] = []
    hot = np.flatnonzero(rise >= _RISE_DB)
    i = 0
    while i < len(hot):
        a = hot[i]
        j = i
        while j + 1 < len(hot) and hot[j + 1] - hot[j] <= 2:
            j += 1
        if not found or a - found[-1] >= gap:
            found.append(int(a))
        i = j + 1
    out = []
    for f in found:  # to the sample: a tenth of the rise, in 0.25 ms steps
        lo, hi = max(0, (f - k - 2) * _HOP), min(len(x), (f + 6) * _HOP)
        seg = np.abs(x[lo:hi]) + np.abs(top[lo:hi])
        q = max(1, sr // 4000)
        env = seg[: len(seg) // q * q].reshape(-1, q).max(axis=1)
        floor = float(env[: max(1, len(env) // 4)].max())
        over = np.flatnonzero(env > floor + 0.1 * (float(env.max()) - floor))
        at = lo + int(over[0]) * q if len(over) else lo
        if not out or at > out[-1]:
            out.append(at)
    return np.asarray(out, dtype=int)


def _lag(mono, here: int, want: int, lo: int, hi: int, n: int, slide: int) -> int:
    """The read a splice goes on from: within `slide` of `want` (and in
    `lo..hi`), the `n` samples most like those at `here`."""
    a, b = max(lo, want - slide), min(hi, want + slide)
    if b <= a or here + n > len(mono):
        return int(np.clip(want, lo, max(lo, hi)))
    ref = mono[here : here + n]
    seg = mono[a : b + n]
    if len(seg) < n + 1:
        return int(np.clip(want, lo, max(lo, hi)))
    corr = np.correlate(seg, ref, "valid")
    power = np.convolve(np.square(seg), np.ones(n), "valid")
    score = corr / np.sqrt(power + 1e-9 * n)
    return a + int(np.argmax(score))


def _gap(x, mono, s0: int, s1: int, want: int, sr: int) -> np.ndarray:
    """`x[s0:s1]` made `want` samples long: it starts as the sample at `s0`
    would go on and ends as the one before `s1`."""
    have = s1 - s0
    left = have - want  # samples still to skip (negative: to repeat)
    if want <= 0:
        return x[s0:s0]
    if left == 0:
        return x[s0:s1]
    jump, fade0, slide = int(JUMP * sr), int(FADE * sr), int(SLIDE * sr)
    splices = max(1, round(abs(left) / jump))
    part = want / (splices + 1)
    fade = max(1, min(fade0, int(part * 0.8), have))
    ramp = (0.5 - 0.5 * np.cos(np.pi * (np.arange(fade) + 0.5) / fade))[:, None]
    out = np.empty((want, x.shape[1]), dtype=np.float64)
    done, read = 0, s0  # out[:done] is written; `read` is what comes next
    for i in range(splices):
        last = i == splices - 1
        at = int(round(part * (i + 1))) - fade // 2
        at = min(max(at, done), want - fade)
        if last:  # exactly what is left: then where, rather than how far
            best, place = -np.inf, at
            for p in range(
                max(done, at - int(part / 2)),
                min(at + int(part / 2), want - fade) + 1,
                max(1, sr // 2000),
            ):
                a, b = read + p - done, s1 - want + p
                if a < s0 or b < s0 or a + fade > s1 or b + fade > s1:
                    continue
                u, v = mono[a : a + fade], mono[b : b + fade]
                score = -float(np.square(u - v).sum())
                if score > best:
                    best, place = score, p
            at = place
        here = read + at - done
        here = int(np.clip(here, s0, max(s0, s1 - fade)))
        n = at - done
        out[done:at] = _read(x, read, n, s0, s1)
        if last:
            to = s1 - want + at
        else:
            step = int(round(left / (splices - i)))
            to = _lag(mono, here, here + step, s0, s1 - fade, fade, slide)
            left -= to - here
        out[at : at + fade] = _cross(
            _read(x, here, fade, s0, s1), _read(x, to, fade, s0, s1), ramp
        )
        done, read = at + fade, to + fade
    out[done:] = _read(x, read, want - done, s0, s1)
    return out


def _cross(u: np.ndarray, v: np.ndarray, ramp: np.ndarray) -> np.ndarray:
    """`u` into `v` along `ramp`, at one level: two sides alike add as they
    are, two that are not (the last splice of a gap has little choice) would
    dip half way, so what they lose is made up."""
    a, b = u.mean(axis=1), v.mean(axis=1)
    same = float(a @ b) / (float(np.sqrt((a @ a) * (b @ b))) + 1e-12)
    same = min(1.0, max(-0.5, same))
    power = (1 - ramp) ** 2 + ramp**2 + 2 * ramp * (1 - ramp) * same
    return (u * (1 - ramp) + v * ramp) / np.sqrt(power)


def _read(x, a: int, n: int, lo: int, hi: int) -> np.ndarray:
    if a >= lo and a + n <= hi:
        return x[a : a + n]
    return x[np.clip(np.arange(a, a + n), lo, max(lo, hi - 1))]


def stretch(audio: np.ndarray, factor: float, sr: int = SR) -> np.ndarray:
    """`audio` (mono or stereo) `factor` times as long, its pitch kept: float32,
    (n, 2), `round(len * factor)` samples. 1 is the audio itself."""
    n = len(audio)
    return warp(audio, [0, n], [0, int(round(n * factor))], sr)


def warp(audio: np.ndarray, src, dst, sr: int = SR) -> np.ndarray:
    """`audio` (mono or stereo) with its sample `src[i]` at `dst[i]` of the
    result, its pitch kept: float32, (dst[-1], 2). Both ascend, from 0; `src`
    ends at the audio's length. An attack between two points lands where the
    line between them puts it."""
    x = np.asarray(audio, dtype=np.float32)
    if x.ndim == 1:
        x = np.column_stack([x, x])
    want = int(dst[-1])
    if len(x) < 8 or want <= 0 or list(src) == list(dst):
        return x[:want]
    mono = x.mean(axis=1)
    pre, keep = int(PRE * sr), int(KEEP * sr)
    at = [a for a in attacks(x, sr) if pre <= a < len(x) - pre]
    lands = np.round(np.interp(at, src, dst)).astype(int)
    froms = [0, *(a - pre for a in at), len(x)]
    tos = [0, *(int(a) - pre for a in lands), want]
    parts = []
    s0 = d0 = 0
    for s1, d1 in zip(froms[1:], tos[1:], strict=True):
        if d1 <= d0 or d1 > want:
            continue  # two attacks landing together: one gap over both
        # the attack whole, where there is room to make up the difference after
        hold = min(keep, int(0.6 * (s1 - s0)), int(0.6 * (d1 - d0)))
        parts.append(x[s0 : s0 + hold])
        parts.append(_gap(x, mono, s0 + hold, s1, d1 - d0 - hold, sr))
        s0, d0 = s1, d1
    return np.concatenate(parts).astype(np.float32)
