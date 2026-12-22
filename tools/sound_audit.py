"""Every shipped sound measured for faults: a tail cut off or one that never
dies, a click, an offset, a level out of line with its shelf.

    uv run python tools/sound_audit.py [--source recipes] [--json out.json]

Each sound is one note, held 1 s and tapped for 0.12 s, an octave under its
home note, at it and an octave over: every lane as the loop plays it (its
own FX, synced rates at its tempo), with room after it for the tail. It says
where a render is broken, never whether a sound is good: that takes ears.

What is looked for (dB are under the render's own peak):
- `click`: a jump in the wave ten times what the 80 ms either side hold
- `cut`: the dry note's last sample is over -60 dB (it stops, not lands)
- `rings`: still over -60 dB `TAIL` seconds after the key is up
- `swells`: louder after the release than it was before it (> 6 dB)
- `dc`: an offset over -34 dB under a held note; `over`: a peak 3 dB or
  more over full scale
- `quiet` / `loud`: 9 dB from its shelf's middle; `silent`; `nan`
"""

from __future__ import annotations

import argparse
import json
import os
from collections import Counter
from concurrent.futures import ProcessPoolExecutor

import numpy as np

TAIL = 12.0
HOLDS = (1.0, 0.12)


def _db(v: float) -> float:
    return 20 * float(np.log10(max(float(v), 1e-9)))


def sounds() -> list[tuple[str, str]]:
    """(source, name) of every sound that ships, once each."""
    from synthlab.studio.library import genre_bank
    from synthlab.studio.sounds import _shipped

    out = {(s, n) for _, items in _shipped() for s, n, _, _ in items}
    out |= {("library", n) for n in genre_bank()}
    return sorted(x for x in out if x[0] != "instrument")  # (the grands: a download)


def home(source: str, name: str) -> tuple[str, str, float]:
    """(shelf, home note, tempo)."""
    from synthlab.studio import factory, library, recipes

    if source == "recipes":
        e = recipes.get_recipe(name)
        cat = next((t for t in e["tags"] if t in recipes.CORE_PITCH), "fx")
        return cat, e["pitch"], float(e["bpm"])
    if source == "factory":
        tags = next(e for e in factory.FACTORY if e["name"] == name).get("tags") or []
        cat = next((t for t in tags if t in recipes.CORE_PITCH), "lead")
        return cat, recipes.CORE_PITCH.get(cat, "C4"), 120.0
    row = library._BY_NAME.get(name) or library.genre_bank()[name]
    return row["family"], library.FAMILIES[row["family"]]["pitch"], 120.0


def lanes(source: str, name: str) -> list[tuple]:
    """(patch, semitones off the key, gain, FX units, curves) a lane."""
    from synthlab.studio import sounds as so
    from synthlab.synth import Patch

    s = so.find(None, source, name)
    chain = s.chain or {}
    out = [(s.patch, 0, 1.0, chain.get("main_fx") or [], chain.get("curves"))]
    for lay in chain.get("layers") or []:
        if lay.get("patch") and lay.get("on", True) and not lay.get("mute"):
            octs = int((lay.get("follow") or {}).get("octave", 0))
            p = Patch.from_dict(lay["patch"])
            out.append((p, 12 * octs, float(lay.get("gain", 1)), lay.get("fx"), None))
    return out


def _dry(patch, pitch: str, hold: float, bpm: float, curves) -> np.ndarray:
    from synthlab.core import SR, n_samples
    from synthlab.sequencer import note_span
    from synthlab.studio.curves import CURVABLE, curve_array
    from synthlab.studio.render import to_stereo
    from synthlab.synth import Synth, at_bpm

    p = at_bpm(patch, bpm)
    span = note_span(hold, p)
    if curves:
        m = n_samples(span, SR)
        drawn = {k: curve_array(v, k, m) for k, v in curves.items() if k in CURVABLE}
        p = p.tweak(**{k: a for k, a in drawn.items() if a is not None})
    return to_stereo(np.asarray(Synth(p).note(pitch, span, gate=hold), dtype=float))


def clicks(x: np.ndarray, sr: int) -> list[tuple[float, float]]:
    """(seconds, times its surroundings) of each lone jump in the wave."""
    m = x.mean(axis=1)
    d = np.abs(np.diff(m, 2, prepend=[0, 0]))
    w = sr // 1000
    n = len(d) // w
    if n < 80:
        return []
    b = d[: n * w].reshape(n, w).max(axis=1)
    floor = 2e-3 * max(np.abs(m).max(), 1e-9)
    out = []
    for i in np.flatnonzero(b > floor):
        if i < 6:
            continue  # (the attack is a jump by design)
        near = np.concatenate([b[max(0, i - 80) : i - 1], b[i + 2 : i + 81]])
        around = max(float(near.max(initial=0)), 1e-9)
        if b[i] > 10 * around:
            out.append((i / 1000, float(min(b[i] / around, 1e4))))
    return out


def measure(job: tuple[str, str]) -> dict:
    from synthlab.core import SR
    from synthlab.effects import chain as fx_chain
    from synthlab.sequencer import midi, name_of
    from synthlab.studio.fxrack import build_chain
    from synthlab.studio.state import Arrangement

    source, name = job
    shelf, key, bpm = home(source, name)
    arr = Arrangement(bpm=bpm)
    row = {"source": source, "name": name, "shelf": shelf, "faults": {}}

    def fault(kind: str, at: str, how: float) -> None:
        row["faults"].setdefault(kind, []).append([at, round(how, 3)])

    parts = lanes(source, name)
    for off in (-12, 0, 12):
        for hold in HOLDS:
            at = f"{name_of(midi(key) + off)}/{hold:g}s"
            n = int((hold + 4 + TAIL) * SR)
            mix = np.zeros((n, 2))
            for patch, semis, gain, units, curves in parts:
                pitch = name_of(midi(key) + off + semis)
                dry = _dry(patch, pitch, hold, bpm, curves)
                if not np.isfinite(dry).all():
                    fault("nan", at, 0)
                    continue
                top = np.abs(dry).max(initial=0)
                end = _db(np.abs(dry[-1:]).max(initial=0) / max(top, 1e-9))
                if top > 1e-6 and end > -60:
                    fault("cut", at, end)
                room = np.zeros((n, 2))
                room[: len(dry)] = dry[:n]
                wet = fx_chain(room, build_chain(units, arr)) if units else room
                mix += gain * wet[:n]
            top = float(np.abs(mix).max())
            if not np.isfinite(top):
                fault("nan", at, 1)
                continue
            if top < 1e-3:
                fault("silent", at, _db(top))
                continue
            if top > 1.41:
                fault("over", at, _db(top))
            if hold >= 1:
                held = mix[int(0.2 * SR) : int(hold * SR)]
                win = np.hanning(len(held))[:, None]  # (whole cycles or not)
                dc = _db(np.abs((held * win).sum(axis=0) / win.sum()).max() / top)
                if dc > -34:
                    fault("dc", at, dc)
            for t, much in clicks(mix, SR)[:3]:
                fault("click", f"{at}@{t:.3f}", much)
            w = SR // 20
            env = np.sqrt((mix[: n // w * w].reshape(-1, w, 2) ** 2).mean(axis=(1, 2)))
            up = max(1, int(hold * 20))
            # the envelope's own 50 ms peaks: the end of the room, and past the key-up
            if _db(env[-20:].max() / env.max()) > -60:
                fault("rings", at, _db(env[-20:].max() / env.max()))
            if hold >= 1 and _db(env[up + 2 :].max() / env[: up + 1].max()) > 6:
                fault("swells", at, _db(env[up + 2 :].max() / env[: up + 1].max()))
            if off == 0 and hold == 1:
                loud = np.sqrt((env[env > env.max() / 30] ** 2).mean())
                gone = np.flatnonzero(env > env.max() / 1000)
                row["rms"] = round(_db(loud), 1)
                row["peak"] = round(_db(top), 1)
                row["tail"] = round((gone[-1] + 1) / 20 - hold, 2)
    return row


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--source", choices=("factory", "library", "recipes"))
    ap.add_argument("--name", help="only sounds whose name holds this")
    ap.add_argument("--json", help="every row, to this file")
    a = ap.parse_args()
    jobs = [s for s in sounds() if a.source in (None, s[0])]
    jobs = [s for s in jobs if (a.name or "").lower() in s[1].lower()]
    with ProcessPoolExecutor(max(1, min(14, (os.cpu_count() or 4) // 2))) as pool:
        rows = list(pool.map(measure, jobs, chunksize=4))
    for shelf in {r["shelf"] for r in rows}:
        mine = [r for r in rows if r["shelf"] == shelf and "rms" in r]
        mid = float(np.median([r["rms"] for r in mine])) if mine else 0.0
        for r in mine:
            if abs(r["rms"] - mid) > 9:
                kind = "loud" if r["rms"] > mid else "quiet"
                r["faults"][kind] = [["home", round(r["rms"] - mid, 1)]]
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(rows, f, indent=1)
    for r in rows:
        for kind, seen in r["faults"].items():
            worst = max(seen, key=lambda s: abs(s[1]))
            print(f"{kind:7} {r['source']:8} {r['name']:34} x{len(seen)} {worst}")
    print(len(rows), "sounds;", dict(Counter(k for r in rows for k in r["faults"])))


if __name__ == "__main__":
    main()
