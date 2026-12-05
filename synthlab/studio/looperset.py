"""The live looper's set as song sections (studio docs/song.md, "The looper's
set"; the looper itself is static/looper.js).

A set is a log of what the twelve slots (A-L) did, in the set's bars: a slot
starts sounding at a bar (`play`, its loop's phase 0 there), stops (`stop`)
or moves its level (`level`, 0..1.5, 1 = as recorded). Kept, it is cut into
sections of `section_bars` and appended to the song: per section and per
slot that sounds in it, the slot's audio over those bars — its loop tiled at
its phase, silence where it was stopped — as a clip named by its content (a
loop that passes through a section the same way every time is the same clip:
stored once, and the same sections become one section's repeats), a take at
bar 0 on the slot's own audio track ("Loop A"). Its level is the take's gain
when it held still through the section, else a gain lane (two points a
change). Pure: the route (routes/looper.py) reads and writes the clips.
"""

from __future__ import annotations

import hashlib
import json

import numpy as np

from . import limits, schema
from . import song_bridge as sb
from . import song_model as sm

LETTERS = "ABCDEFGHIJKL"
SECTION_BARS = (8, 4, 2, 1)
MAX_EVENTS = 4096  # a set's log: a change a second for over an hour
MAX_SET_BARS = 2048
GAIN_MAX = 1.5  # schema.SECTION take gain's top: the knob's range
OPS = ("play", "stop", "level")
GRID = 16  # events land on 1/16 of a bar


def section_bars(bpm: float, bar_beats: float) -> int:
    """The bars a section of the set holds: 8, or fewer where 8 would pass a
    clip's MAX_CLIP_SECONDS or a section's MAX_SECTION_SECONDS."""
    bar_s = float(bar_beats) * 60.0 / float(bpm)
    room = min(limits.MAX_CLIP_SECONDS, limits.MAX_SECTION_SECONDS)
    for n in SECTION_BARS:
        if n * bar_s <= room + 1e-9:
            return n
    return 1


def _level(x) -> float:
    try:
        v = float(x)
    except (TypeError, ValueError):
        raise sm.SongError("A level in the set is not a number.") from None
    if not np.isfinite(v):
        raise sm.SongError("A level in the set is not a number.")
    return min(max(v, 0.0), GAIN_MAX)


def parse(log: str, slots: str, total_bars) -> tuple[list[dict], dict]:
    """The posted log and slots, checked: events sorted by bar (snapped to
    1/GRID of a bar, within the set), each naming a slot that holds a loop;
    slots {letter: {"clip", "bars"}}. Anything else is a SongError."""
    try:
        raw, held = json.loads(log), json.loads(slots)
        total = int(total_bars)
    except (TypeError, ValueError, RecursionError):
        raise sm.SongError("The set could not be read.") from None
    if not (isinstance(raw, list) and isinstance(held, dict)):
        raise sm.SongError("The set could not be read.")
    if not 1 <= total <= MAX_SET_BARS:
        raise sm.SongError(f"A set is 1 to {MAX_SET_BARS} bars.")
    if len(raw) > MAX_EVENTS:
        raise sm.SongError(f"A set holds at most {MAX_EVENTS} changes.")
    got: dict = {}
    for letter, slot in held.items():
        if letter not in LETTERS or not isinstance(slot, dict):
            raise sm.SongError("The set names a slot the looper does not have.")
        clip, bars = slot.get("clip"), slot.get("bars")
        if not isinstance(clip, str) or not clip or len(clip) > 120:
            raise sm.SongError(f"Slot {letter} holds no loop.")
        if not isinstance(bars, int) or not 1 <= bars <= limits.MAX_SECTION_BARS:
            raise sm.SongError(f"Slot {letter}'s length is not a number of bars.")
        got[letter] = {"clip": clip, "bars": bars}
    events = []
    for e in raw:
        if not isinstance(e, dict) or e.get("op") not in OPS:
            raise sm.SongError("A change in the set could not be read.")
        letter = e.get("slot")
        if letter not in LETTERS:
            raise sm.SongError("The set names a slot the looper does not have.")
        if letter not in got:
            raise sm.SongError(f"Slot {letter} plays in the set but holds no loop.")
        try:
            bar = round(float(e.get("bar")) * GRID) / GRID
        except (TypeError, ValueError):
            raise sm.SongError("A change in the set has no bar.") from None
        if not 0 <= bar <= total:
            raise sm.SongError("A change in the set falls outside it.")
        ev = {"bar": bar, "slot": letter, "op": e["op"]}
        if e["op"] != "stop":
            ev["v"] = _level(e.get("v", 1.0))
        events.append(ev)
    events.sort(key=lambda ev: ev["bar"])  # stable: same-bar order kept
    return events, got


def _runs(events: list[dict], letter: str, total: int) -> list[tuple[float, float]]:
    """The spans (start bar, end bar) a slot sounds, each its loop's phase 0
    at its start."""
    runs, start = [], None
    for e in events:
        if e["slot"] != letter:
            continue
        if e["op"] == "play":
            if start is not None:
                runs.append((start, e["bar"]))
            start = e["bar"]
        elif e["op"] == "stop" and start is not None:
            runs.append((start, e["bar"]))
            start = None
    if start is not None:
        runs.append((start, float(total)))
    return [(a, b) for a, b in runs if b > a]


def _levels(events: list[dict], letter: str) -> list[tuple[float, float]]:
    """The slot's level as steps: (bar, level) from that bar on."""
    return [(e["bar"], e["v"]) for e in events if e["slot"] == letter and "v" in e]


def _level_at(steps, bar: float) -> float:
    v = 1.0
    for b, x in steps:
        if b <= bar + 1e-9:
            v = x
    return v


def _gain(steps, a: float, b: float) -> tuple[float, list | None]:
    """The take's gain and lane over bars a..b: the level when it held
    still, else gain 1 and a lane (value = level / 2, two points a change);
    past MAX_LANE_POINTS, the level at the start."""
    v0 = _level_at(steps, a)
    inside = [(bar, x) for bar, x in steps if a + 1e-9 < bar < b - 1e-9]
    if all(abs(x - v0) < 1e-9 for _, x in inside):
        return v0, None
    pts, cur = [[0.0, v0 / 2]], v0
    for bar, x in inside:
        if abs(x - cur) < 1e-9:
            continue
        p = (bar - a) / (b - a)
        pts += [[p, cur / 2], [p, x / 2]]
        cur = x
    pts.append([1.0, cur / 2])
    if len(pts) > limits.MAX_LANE_POINTS:
        return v0, None
    return 1.0, pts


def clip_name(letter: str, audio: np.ndarray) -> str:
    """A section's audio of a slot named by its content: the same pass is the
    same clip."""
    digest = hashlib.sha1(np.ascontiguousarray(audio, np.float32).tobytes())
    return f"loop-{letter.lower()}-{digest.hexdigest()[:10]}"


def _tile(loop, sr, bar_s, runs, a: int, b: int) -> np.ndarray:
    """The slot's audio over bars a..b: its loop at the phase each run gives
    it, silence elsewhere."""
    loop = np.asarray(loop, dtype=np.float64)
    if loop.ndim == 1:
        loop = np.stack([loop, loop], axis=1)
    s0, s1 = round(a * bar_s * sr), round(b * bar_s * sr)
    out = np.zeros((s1 - s0, loop.shape[1]))
    n = len(loop)
    for ra, rb in runs:
        lo, hi = max(round(ra * bar_s * sr), s0), min(round(rb * bar_s * sr), s1)
        if hi <= lo or not n:
            continue
        idx = (np.arange(lo, hi) - round(ra * bar_s * sr)) % n
        out[lo - s0 : hi - s0] = loop[idx]
    return out


def plan(events, slots, total_bars, bpm, bar_beats, audio, keep=None) -> list[dict]:
    """The set as sections: [{"bars", "repeats", "takes": [{"letter",
    "clip", "sr", "gain", "points"}]}] in order, the same neighbours folded
    into repeats. `audio`: {letter: (loop, sr)}. `keep(name, audio, sr)` is
    handed each clip the first time it is made and the parts hold no audio
    (one section's audio in memory at a time); without it each take holds
    its own ("audio"). A set longer than a song may be, or one that would
    be more sections than a song holds, is refused before it is tiled or as
    soon as it passes."""
    total = int(total_bars)
    bar_s = float(bar_beats) * 60.0 / float(bpm)
    if total * bar_s > limits.MAX_SONG_SECONDS:
        raise sm.SongError(
            f"The set is too long for a song (at most {limits.MAX_SONG_SECONDS // 60}"
            " minutes): keep a shorter one."
        )
    step = section_bars(bpm, bar_beats)
    seen: set[str] = set()
    runs = {x: _runs(events, x, total) for x in slots}
    steps = {x: _levels(events, x) for x in slots}
    parts: list[dict] = []
    for a in range(0, total, step):
        b = min(a + step, total)
        takes = []
        for letter in LETTERS:
            sounding = [
                (ra, rb) for ra, rb in runs.get(letter, []) if ra < b and rb > a
            ]
            if not sounding or letter not in audio:
                continue
            loop, sr = audio[letter]
            clip = _tile(loop, sr, bar_s, sounding, a, b)
            gain, points = _gain(steps[letter], a, b)
            name = clip_name(letter, clip)
            take = {"letter": letter, "clip": name, "sr": sr, "gain": gain}
            take["points"] = points
            if keep is None:
                take["audio"] = clip
            elif name not in seen:
                seen.add(name)
                keep(name, clip, sr)
            takes.append(take)
        part = {"bars": b - a, "repeats": 1, "takes": takes}
        last = parts[-1] if parts else None
        if last and last["repeats"] < limits.MAX_SECTION_REPEATS and _same(last, part):
            last["repeats"] += 1
        else:
            parts.append(part)
            if len(parts) > limits.MAX_SECTIONS:
                raise sm.SongError(
                    f"The set would be more than {limits.MAX_SECTIONS} sections:"
                    " keep a shorter one."
                )
    return parts


def _same(p: dict, q: dict) -> bool:
    def sig(part):
        return part["bars"], [
            (t["letter"], t["clip"], round(t["gain"], 6), t["points"])
            for t in part["takes"]
        ]

    return sig(p) == sig(q)


def _slot_track(song: dict, letter: str) -> str:
    name = f"Loop {letter}"
    for t in song["tracks"]:
        if t["kind"] == "audio" and t["name"] == name:
            return t["id"]
    return sm.add_track(song, "audio", name)


def commit(song: dict, parts: list[dict], bpm: float, meter: str) -> list[str]:
    """Append the planned sections to the song ("Set 1", ...), each take on
    its slot's track (made when the song has none), at the set's tempo and
    meter — the song's own when it has no sections yet. SongError on a cap."""
    if not song["sections"]:
        song["bpm"] = round(float(bpm), 3)
        if meter != "4/4":
            song["meter"] = meter
    take_node = sb._n().SECTION.fields["audio"]
    ids = []
    for i, part in enumerate(parts, 1):
        tracks = {t["letter"]: _slot_track(song, t["letter"]) for t in part["takes"]}
        sid = sb._new_section(song, f"Set {i}", part["bars"], meter)
        sec = song["sections"][sm.section_index(song, sid)]
        if round(float(bpm), 3) != round(float(song["bpm"]), 3):
            sec["bpm"] = round(float(bpm), 3)
        sec["repeats"] = part["repeats"]
        takes = [
            {
                "track_id": tracks[t["letter"]],
                "clip": t["clip"],
                "at_bar": 0,
                "gain": round(float(t["gain"]), 4),
            }
            for t in part["takes"]
        ]
        sec["audio"] = schema.conform(takes, take_node)
        auto = {
            tracks[t["letter"]]: [{"target": "gain", "points": t["points"]}]
            for t in part["takes"]
            if t["points"]
        }
        if auto:
            sec["auto"] = auto
        ids.append(sid)
    return ids
