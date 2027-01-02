"""What chance rests, as the grids show it.

A note or a hit with a chance under 100 % may rest, and every pass of the
loop (or of a pattern in a song section) rolls afresh. This module says
which ones rest in which pass, for the page to draw (`static/rests.js`,
`fragments/chance_rests.html`). It rolls nothing itself: it tiles the grid
as the render does (`song_model.loop_passes`, `section_arrangement`,
`repass`) and reads `arrange.note_rests` and `arrange.drum_rests`, which
are the render's own schedules. Nothing here is a render input.

A grid's answer is `{"turns": n, "odds": {cell: percent}, "rests": {cell:
mask}}`: `cell` is the checkbox's name on the page ("cell.A3.4",
"drum.kick.3"), a mask one "0" / "1" a turn. A turn is one time through
the grid: a 1-bar grid in a 2-bar loop that plays four passes has eight.
A song pattern's turns run through the section's repeats, `per` of them a
repeat; `capped` says the section plays more than the mask holds.
`rows` is a drum row's own chance, {voice: percent}.
"""

from __future__ import annotations

from dataclasses import replace

from . import song_bridge
from . import song_model as sm
from .arrange import drum_rests, note_rests

# a mask's length: 128 turns is a 1-bar pattern through 128 bars. Past it
# the page shows the odds alone
MAX_TURNS = 128


def _percent(x) -> int:
    return round(float(x) * 100)


def _note_odds(cells, cuts, chance, total: int) -> dict[str, int]:
    """Every cell of a note whose start step has a chance: its percent. A
    cut cell, as a gap does, starts a note of its own."""
    on = {(p, int(s)) for p, s in cells if 0 <= int(s) < total}
    cut = {(p, int(s)) for p, s in cuts or ()}
    out = {}
    for p, s in on:
        start = s
        while (p, start) not in cut and (p, start - 1) in on:
            start -= 1
        if (odds := (chance or {}).get(str(start))) is not None:
            out[f"cell.{p}.{s}"] = _percent(odds)
    return out


def _masks(found, turns: int) -> dict[str, str]:
    """{cell: mask} of (turn, cell) pairs."""
    at: dict[str, set[int]] = {}
    for turn, cell in found:
        at.setdefault(cell, set()).add(turn)
    return {
        cell: "".join("1" if t in on else "0" for t in range(turns))
        for cell, on in sorted(at.items())
    }


def _notes_of(rested, cells, period: int, lo: int = 0, own: int | None = None):
    """`note_rests`' (pitch or None, step) on a tiled grid as (turn, cell
    name) on the pattern's: `period` steps a turn from step `lo`, `own` of
    them on the page's grid (a section may play it on a finer one)."""
    own = own or period
    rows: dict[int, list[str]] = {}
    for p, s in cells:
        rows.setdefault(int(s), []).append(p)
    for pitch, step in rested:
        turn, s = divmod(step - lo, period)
        s = s * own // period
        for p in rows.get(s, ()) if pitch is None else (pitch,):
            if p in rows.get(s, ()):
                yield turn, f"cell.{p}.{s}"


def _hits_of(rested, period: int, lo: int = 0, own: int | None = None):
    own = own or period
    for key in rested:
        voice, step = key.rsplit(".", 1)
        turn, s = divmod(int(step) - lo, period)
        yield turn, f"drum.{voice}.{s * own // period}"


def _row_odds(mix) -> dict[str, int]:
    return {
        v: _percent(m["prob"])
        for v, m in sorted((mix or {}).items())
        if float((m or {}).get("prob", 1.0)) < 1.0
    }


def of_loop(inp, cap_seconds: float) -> dict:
    """The working loop's note grid and drum grid: `inp` its
    `RenderInputs` for one pass (the edited layer's arrangement as the main
    lane, no other layer needed), tiled here as ▶ tiles it. {} while
    nothing may rest."""
    a = inp.arr
    flat = sm.loop_passes(inp, cap_seconds)
    out: dict = {}
    notes, drums = a.bars * a.steps_per_bar, a.drum_bars * a.drum_steps
    if a.note_chance and "synth" in inp.parts:
        turns = max(1, flat.arr.bars // a.bars)
        rested = note_rests(flat.arr, flat.breaks, flat.arp)
        out["notes"] = {
            "turns": turns,
            "odds": _note_odds(a.cells, a.cuts, a.note_chance, notes),
            "rests": _masks(_notes_of(rested, a.cells, notes), turns),
        }
    if "drums" in inp.parts and (rested := drum_rests(flat.arr)):
        turns = max(1, flat.arr.drum_bars // a.drum_bars)
        out["drums"] = {
            "turns": turns,
            "odds": {},
            "rests": _masks(_hits_of(rested, drums), turns),
        }
    if "drums" in inp.parts and (rows := _row_odds(a.drum_mix)):
        out.setdefault("drums", {"turns": 1, "odds": {}, "rests": {}})["rows"] = rows
    return out


def of_pattern(song: dict, pattern: dict, section=None, track=None) -> dict:
    """The Song page's open pattern: in its `section` on its `track`, every
    repeat of it as the song plays it; from the pool, its first time
    through (what its ▶ plays). {} while nothing in it may rest. The odds
    alone while the track is silent, or the section is in a bar the pattern
    is fitted to (its steps are then not the grid's)."""
    drums = pattern["kind"] == "drums"
    if section is None:
        tid = song_bridge.pattern_lane(song, pattern["id"])
        if tid is not None:
            song = {**song, "sections": []}
            sid = sm.add_section(song, "Audition", pattern["bars"])
            sm.set_cell(song, sid, tid, pattern["id"])
            section = song["sections"][0]
            track = next(t for t in song["tracks"] if t["id"] == tid)
    steps = pattern["steps" if drums else "steps_per_bar"]
    total = pattern["bars"] * steps
    chance = pattern.get("note_chance")
    own = {
        "turns": 1,
        "odds": {}
        if drums
        else _note_odds(pattern["cells"], pattern.get("cuts"), chance, total),
        "rests": {},
    }
    rolls = (
        any(float(h.get("p", 1.0)) < 1.0 for h in (pattern.get("hits") or {}).values())
        if drums
        else bool(chance)
    )
    kind = "drums" if drums else "notes"
    if section is None or track is None:
        return {kind: own} if rolls else {}
    if not rolls and not (drums and sm.beat_rolls(song, section)):
        return {}
    if sm.pattern_meter(pattern) != sm.section_meter(song, section):
        return {kind: own}
    parts = sm.section_arrangement(song, section)
    lane = _lane_of(parts, track["id"])
    if lane is None:
        return {kind: own}
    lo, per, turns = 0, 1, 1
    if sm.parts_chance(parts):  # else a chance of 0: every time alike
        whole = (0, parts.cycle_bars)
        lo, length = (section.get("spans") or {}).get(track["id"], whole)
        per = -(-length // pattern["bars"])
        repeats = max(1, int(section["repeats"]))
        turns = per * min(repeats, max(1, MAX_TURNS // per))
        if turns < per * repeats:
            own["capped"] = True
    found = set()
    for j in range(turns // per):
        arr, breaks, arp = _lane_of(sm.repass(parts, j), track["id"])
        if drums:
            grid = arr.drum_steps
            got = _hits_of(drum_rests(arr), pattern["bars"] * grid, lo * grid, total)
        else:
            grid = arr.steps_per_bar
            rested = note_rests(arr, breaks, arp)
            period = pattern["bars"] * grid
            got = _notes_of(rested, pattern["cells"], period, lo * grid, total)
        found |= {(j * per + turn, cell) for turn, cell in got}
    own |= {"turns": turns, "per": per, "rests": _masks(found, turns)}
    if drums and (rows := _row_odds(parts.arr.drum_mix)):
        own["rows"] = rows
    return {kind: own}


def _lane_of(parts, track_id):
    """(arrangement, breaks, arp) of the lane `track_id` plays in `parts`,
    or None when it does not sound there."""
    from .arrange import layer_arrangement

    stem = next((n for n, ids in parts.tracks.items() if track_id in ids), None)
    if stem in ("main", "drums"):
        return parts.arr, parts.breaks, parts.arp
    if stem is None or not stem.startswith("layer"):
        return None
    lay = parts.layers[int(stem[5:]) - 2]
    arr = layer_arrangement(parts.arr, lay)
    return (
        replace(arr, cells=lay.get("cells") or []),
        lay.get("breaks", ()),
        tuple(lay.get("arp") or ()),
    )
