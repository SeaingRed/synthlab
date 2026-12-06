"""synthlab.studio.gen.pattern_breed — interactive breeding for beats and notes.

Generates deterministic offspring variations from a parent drum or note pattern
(plus optional second parent for crossover) so users can audition and adopt
variations in one undo step.
"""

from __future__ import annotations

import random
import zlib

from .. import beatgen


def _rng(seed: int, tag: str) -> random.Random:
    return random.Random(zlib.crc32(f"{tag}:{seed}".encode()))


def breed_beats(
    parent_a: list,
    parent_b: list | None = None,
    *,
    bars: int = 1,
    steps: int = 16,
    seed: int = 0,
    count: int = 6,
) -> list[dict]:
    """Produce `count` deterministic beat variations from `parent_a` (and
    optional `parent_b` row crossover)."""
    total = max(1, int(bars) * int(steps))
    out: list[dict] = []
    seen: set[tuple] = set()
    rows_a = {r for r, _ in parent_a}
    rows_b = {r for r, _ in (parent_b or [])}
    all_rows = sorted(rows_a | rows_b)

    for i in range(count * 3):
        if len(out) >= count:
            break
        r = _rng(seed + i * 17, "beat_breed")
        amount = 0.15 + 0.45 * (len(out) / max(1, count - 1))
        if parent_b and i % 2 == 1 and all_rows:
            # Row-level crossover between Parent A and Parent B
            pick_b = {row for row in all_rows if r.random() < 0.5}
            base = [c for c in parent_a if c[0] not in pick_b] + [
                c for c in parent_b if c[0] in pick_b
            ]
        else:
            base = list(parent_a)
        child = beatgen.mutate(
            [list(c) for c in base], seed + i + 1, bars, steps, rate=amount
        )
        # Keep within grid
        child = sorted({(v, s) for v, s in child if 0 <= s < total})
        sig = tuple(child)
        if sig in seen:
            continue
        seen.add(sig)
        out.append(
            {
                "id": len(out),
                "label": f"Gen {len(out) + 1} · {len(child)} hits",
                "drums": [list(c) for c in child],
                "hits": len(child),
            }
        )
    return out


def breed_notes(
    parent_a: list,
    *,
    bars: int = 1,
    steps: int = 16,
    seed: int = 0,
    count: int = 6,
) -> list[dict]:
    """Produce `count` melodic/rhythmic variations of note cells."""
    total = max(1, int(bars) * int(steps))
    pitches = sorted({p for p, _ in parent_a}) or ["C3", "D#3", "G3", "A#3"]
    out: list[dict] = []
    seen: set[tuple] = set()
    for i in range(count * 3):
        if len(out) >= count:
            break
        r = _rng(seed + i * 23, "note_breed")
        rate = 0.12 + 0.35 * (len(out) / max(1, count - 1))
        child: list[tuple[str, int]] = []
        for pitch, step in parent_a:
            roll = r.random()
            if roll < rate * 0.35:
                continue  # drop note
            new_step = step
            new_pitch = pitch
            if roll < rate * 0.7:
                new_step = (step + r.choice((-2, -1, 1, 2))) % total
            elif roll < rate:
                new_pitch = r.choice(pitches)
            child.append((new_pitch, new_step))
        if r.random() < 0.5 and pitches:
            child.append((r.choice(pitches), r.randrange(total)))
        child = sorted(set(child))
        sig = tuple(child)
        if sig in seen or not child:
            continue
        seen.add(sig)
        out.append(
            {
                "id": len(out),
                "label": f"Var {len(out) + 1} · {len(child)} notes",
                "cells": [list(c) for c in child],
                "notes": len(child),
            }
        )
    return out
