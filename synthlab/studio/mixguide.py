"""Look for simultaneous energy in broad bands. Never change the mix."""

from itertools import combinations

import numpy as np

from ..core import SR

BANDS = ((35, 150), (150, 500), (500, 2000), (2000, 5000), (5000, 12000))
N = 4096
WINDOW = np.hanning(N)
FREQ = np.fft.rfftfreq(N, 1 / SR)


def measure(audio):
    """At most 200 short windows per stem, with independent channel power."""
    if len(audio) < N:
        return np.zeros((1, len(BANDS)))
    starts = np.linspace(0, len(audio) - N, min(200, len(audio) // N), dtype=int)
    x = audio[starts[:, None] + np.arange(N)]
    if x.ndim == 2:
        x = x[:, :, None]
    spectrum = np.mean(abs(np.fft.rfft(x * WINDOW[None, :, None], axis=1)) ** 2, axis=2)
    return np.stack(
        [spectrum[:, (FREQ >= lo) & (FREQ < hi)].sum(axis=1) for lo, hi in BANDS],
        axis=1,
    ) / (N * N)


def overlaps(rows):
    result = []
    for (left, a), (right, b) in combinations(rows, 2):
        strong = np.maximum(a, b)
        weak = np.minimum(a, b)
        mask = (weak > 1e-6) & (weak >= strong * 0.25)
        score = (weak * mask).mean(axis=0)
        i = int(np.argmax(score))
        if score[i] > 0 and mask[:, i].mean() >= 0.15:
            lo, hi = BANDS[i]
            result.append(
                (
                    float(score[i]),
                    f"{left} and {right} · {lo}–{hi} Hz · "
                    f"{mask[:, i].mean():.0%} of sampled windows",
                )
            )
    return [s for _, s in sorted(result, reverse=True)[:4]]


def compare(svc, current, alternate, master):
    from ..audio import encode, read_pcm16
    from .song_model import SongError
    from .song_play import loudness_report

    parts = []
    for song in (current, alternate):
        gain = svc.song_head_gain(song, master)
        result = svc.section_result(song, 0, gain=gain, master_fx=master)
        audio, sr = read_pcm16(result.wav)
        part = audio[: 6 * sr].copy()
        fade = min(len(part) // 2, sr // 100)
        if fade:
            ramp = np.linspace(0, 1, fade)
            if part.ndim == 2:
                ramp = ramp[:, None]
            part[:fade] *= ramp
            part[-fade:] *= ramp[::-1]
        parts.append(part)
    loud = [loudness_report(part)["lufs"] for part in parts]
    if None in loud:
        raise SongError("The opening is too quiet to match levels.")
    target = min(loud)
    for part, level in zip(parts, loud, strict=True):
        part *= 10 ** ((target - level) / 20)
    return encode(
        np.concatenate([parts[0], np.zeros_like(parts[0][: sr // 3]), parts[1]]), sr=sr
    )
