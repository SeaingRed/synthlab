"""The live looper's set as song sections (studio docs/song.md, "The looper's
set"; the looper itself is static/looper.js).

A set is a log of what the twelve slots (A-L) did, in the set's bars: a slot
starts sounding at a bar (`play`, its loop's phase 0 there), stops (`stop`),
moves its level (`level`, 0..1.5, 1 = as recorded), is played another way
(`shape`: a part of it, backwards, slower or faster, on the same bar lines)
or through another sound (`fx`: pan, low pass, auto pan, pulse, mute); a play
names both when they are not plain; a play or a stop with a `tape` comes up
to speed, or runs down, over so many bars. Kept, it is cut into
sections of `section_bars` and appended to the song: per section and per
slot that sounds in it, the slot's audio over those bars — its loop tiled at
its phase as it was played (loopshape.py), silence where it was stopped — as
a clip named by its content (a
loop that passes through a section the same way every time is the same clip:
stored once, and the same sections become one section's repeats), a take at
bar 0 on the slot's own audio track ("Loop A"). Its level is the take's gain
when it held still through the section, else a gain lane (two points a
change). Pure: the route (routes/looper.py) reads and writes the clips.
"""

from __future__ import annotations

import hashlib
import json
from collections import OrderedDict
from typing import NamedTuple

import numpy as np

from . import limits, schema
from . import loopshape as shp
from . import song_bridge as sb
from . import song_model as sm

LETTERS = "ABCDEFGHIJKL"
SECTION_BARS = (8, 4, 2, 1)
MAX_EVENTS = 4096  # a set's log: a change a second for over an hour
MAX_SET_BARS = 2048
MAX_LOOPS = 48  # loops a set holds: twelve slots, each recorded four times
GAIN_MAX = 1.5  # schema.SECTION take gain's top: the knob's range
OPS = ("play", "stop", "level", "shape", "fx")
MAX_CYCLES = 8  # ways of playing held at once while a set is tiled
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
    except TypeError, ValueError, OverflowError:
        raise sm.SongError("A level in the set is not a number.") from None
    if not np.isfinite(v):
        raise sm.SongError("A level in the set is not a number.")
    return min(max(v, 0.0), GAIN_MAX)


def _playing(e: dict) -> dict:
    """How a change says the loop is played, checked: a play's `shape` and
    `fx` where it names them, a shape's or an fx change's own."""
    out = {}
    try:
        for field, clean in (("shape", shp.clean_shape), ("fx", shp.clean_fx)):
            if e["op"] == field or (e["op"] == "play" and field in e):
                out[field] = clean(e.get(field))
        if e["op"] in ("play", "stop") and "tape" in e:
            out["tape"] = shp.clean_tape(e["tape"])
    except TypeError, ValueError, OverflowError:
        raise sm.SongError("A change in the set could not be read.") from None
    return out


def _key(x) -> bool:
    """A loop's key: its slot's letter, then its number in that slot from
    the second on ("A", "A2", "A3"...): a slot cleared and recorded again
    holds another loop."""
    return (
        isinstance(x, str)
        and 1 <= len(x) <= 5
        and x[0] in LETTERS
        and (len(x) == 1 or (x[1:].isascii() and x[1:].isdigit()))
    )


def parse(log: str, slots: str, total_bars) -> tuple[list[dict], dict]:
    """The posted log and slots, checked: events sorted by bar (snapped to
    1/GRID of a bar, within the set), each naming a slot that has held a
    loop, a play naming the loop it started (`loop`, its key: the slot's
    letter by default); slots {key: {"clip", "bars"}}. Anything else is a
    SongError."""
    try:
        raw, held = json.loads(log), json.loads(slots)
        total = int(total_bars)
    except TypeError, ValueError, RecursionError:
        raise sm.SongError("The set could not be read.") from None
    if not (isinstance(raw, list) and isinstance(held, dict)):
        raise sm.SongError("The set could not be read.")
    if not 1 <= total <= MAX_SET_BARS:
        raise sm.SongError(f"A set is 1 to {MAX_SET_BARS} bars.")
    if len(raw) > MAX_EVENTS:
        raise sm.SongError(f"A set holds at most {MAX_EVENTS} changes.")
    if len(held) > MAX_LOOPS:
        raise sm.SongError(f"A set holds at most {MAX_LOOPS} loops: keep it sooner.")
    got: dict = {}
    for letter, slot in held.items():
        if not _key(letter) or not isinstance(slot, dict):
            raise sm.SongError("The set names a slot the looper does not have.")
        clip, bars = slot.get("clip"), slot.get("bars")
        if not isinstance(clip, str) or not clip or len(clip) > 120:
            raise sm.SongError(f"Slot {letter} holds no loop.")
        if not isinstance(bars, int) or not 1 <= bars <= limits.MAX_TAKE_BARS:
            raise sm.SongError(f"Slot {letter}'s length is not a number of bars.")
        got[letter] = {"clip": clip, "bars": bars}
    events = []
    for e in raw:
        if not isinstance(e, dict) or e.get("op") not in OPS:
            raise sm.SongError("A change in the set could not be read.")
        letter = e.get("slot")
        if letter not in LETTERS:
            raise sm.SongError("The set names a slot the looper does not have.")
        loop = e.get("loop", letter) if e["op"] == "play" else None
        if e["op"] == "play" and not (_key(loop) and loop[0] == letter):
            raise sm.SongError(f"Slot {letter} plays a loop of another slot.")
        if (loop or letter) not in got and not any(k[0] == letter for k in got):
            raise sm.SongError(f"Slot {letter} plays in the set but holds no loop.")
        if loop is not None and loop not in got:
            raise sm.SongError(f"Slot {letter} plays a loop the set does not hold.")
        try:
            bar = round(float(e.get("bar")) * GRID) / GRID
        except TypeError, ValueError, OverflowError:
            raise sm.SongError("A change in the set has no bar.") from None
        if not 0 <= bar <= total:
            raise sm.SongError("A change in the set falls outside it.")
        ev = {"bar": bar, "slot": letter, "op": e["op"]}
        if loop is not None:
            ev["loop"] = loop
        if e["op"] in ("play", "level"):
            ev["v"] = _level(e.get("v", 1.0))
        ev |= _playing(e)
        events.append(ev)
    events.sort(key=lambda ev: ev["bar"])  # stable: same-bar order kept
    return events, got


class Run(NamedTuple):
    """A span a slot sounds, in bars: its loop's phase 0 is at `phase` —
    where it was started, whatever way it is played since. It comes up to
    speed over `spin` and, past `end`, runs down over `wind` — heard to
    `until`."""

    start: float
    end: float
    key: str
    phase: float
    shape: dict
    spin: float = 0.0
    wind: float = 0.0
    until: float = 0.0


def _runs(events: list[dict], letter: str, total: int) -> list[Run]:
    """The spans a slot sounds."""
    runs: list[Run] = []
    now: Run | None = None

    def close(bar: float, wind: float = 0.0) -> None:
        if now and bar > now.start:
            until = min(bar + wind, float(total))
            runs.append(now._replace(end=bar, wind=wind, until=until))

    def hush(bar: float) -> None:  # a loop still running down is cut
        if runs and runs[-1].until > bar:
            runs[-1] = runs[-1]._replace(until=max(bar, runs[-1].end))

    for e in events:
        if e["slot"] != letter:
            continue
        bar, tape = e["bar"], e.get("tape", 0.0)
        if e["op"] == "play":
            close(bar)
            hush(bar)
            shape = e.get("shape", shp.PLAIN)
            now = Run(bar, bar, e.get("loop", letter), bar, shape, tape)
        elif e["op"] == "stop":
            close(bar, tape) if now else hush(bar)
            now = None
        elif e["op"] == "shape" and now:
            close(bar)
            spin = now.spin if bar <= now.start else 0.0
            now = now._replace(start=bar, shape=e["shape"], spin=spin)
    close(float(total))
    return runs


def _sounds(events: list[dict], letter: str) -> list[tuple]:
    """The slot's sound as steps (bar, fx, dragged): a play brings its own."""
    steps = [(0.0, shp.FX_PLAIN, False)]
    for e in events:
        if e["slot"] == letter and e["op"] in ("play", "fx"):
            fx = e.get("fx", shp.FX_PLAIN)
            steps.append((e["bar"], fx, e["op"] == "fx"))
    return steps


def _levels(events: list[dict], letter: str) -> list[tuple[float, float]]:
    """The slot's level as steps: (bar, level) from that bar on."""
    return [(e["bar"], e["v"]) for e in events if e["slot"] == letter and "v" in e]


def _level_at(steps, bar: float) -> float:
    v = 1.0
    for b, x in steps:
        if b <= bar + 1e-9:
            v = x
    return v


RAMP_GAPS = (
    0.0,
    0.25,
    0.5,
    1.0,
    2.0,
    4.0,
    8.0,
)  # bars: changes this close are one move


def _gain(steps, a: float, b: float) -> tuple[float, list | None]:
    """The take's gain and lane over bars a..b: the level when it held
    still, else gain 1 and a lane (value = level / 2). A change on its own
    is a step (two points at one place); changes closer than a gap — a
    knob dragged — are one ramp from where it started to where it ended,
    the gap the smallest of RAMP_GAPS that fits MAX_LANE_POINTS."""
    v0 = _level_at(steps, a)
    inside, cur = [], v0
    for bar, x in steps:
        if a + 1e-9 < bar < b - 1e-9 and abs(x - cur) > 1e-9:
            inside.append((bar, x))
            cur = x
    if not inside:
        return v0, None
    for gap in RAMP_GAPS:
        moves = [[inside[0]]]
        for bar, x in inside[1:]:
            if bar - moves[-1][-1][0] <= gap + 1e-9:
                moves[-1].append((bar, x))
            else:
                moves.append([(bar, x)])
        pts, cur = [[0.0, v0 / 2]], v0
        for m in moves:
            p0, p1 = (m[0][0] - a) / (b - a), (m[-1][0] - a) / (b - a)
            pts += [[p0, cur / 2], [p1, m[-1][1] / 2]]
            cur = m[-1][1]
        pts.append([1.0, cur / 2])
        if len(pts) <= limits.MAX_LANE_POINTS:
            return 1.0, pts
    return v0, None


def clip_name(letter: str, audio: np.ndarray) -> str:
    """A section's audio of a slot named by its content: the same pass is the
    same clip."""
    digest = hashlib.sha1(np.ascontiguousarray(audio, np.float32).tobytes())
    return f"loop-{letter.lower()}-{digest.hexdigest()[:10]}"


def _stereo(loop) -> np.ndarray:
    loop = np.asarray(loop, dtype=np.float64)
    return np.stack([loop, loop], axis=1) if loop.ndim == 1 else loop[:, :2]


class _Cycles:
    """Each loop as it is played, the last few kept."""

    def __init__(self, audio: dict):
        self.audio, self.held = audio, OrderedDict()

    def __call__(self, key: str, shape: dict) -> np.ndarray:
        sig = (key, *shape.values())
        if sig not in self.held:
            loop, sr = self.audio[key]
            try:
                self.held[sig] = shp.cycle(_stereo(loop), sr, shape)
            except ValueError:
                raise sm.SongError(
                    f"Slot {key[0]}'s loop is too long at that speed."
                ) from None
            if len(self.held) > MAX_CYCLES:
                self.held.popitem(last=False)
        self.held.move_to_end(sig)
        return self.held[sig]


def _tile(cycles, sr: int, bar_s, runs, s0: int, s1: int) -> np.ndarray:
    """The slot's audio over samples s0..s1 of the set: each run's loop as it
    was played, at the phase the run gives it, silence elsewhere. Where only
    the way it is played changed, one fades into the next."""
    out = np.zeros((s1 - s0, 2))
    fade = max(1, round(shp.SWAP_S * sr))
    before = None
    for run in runs:
        start, zero, end, until = (
            round(x * bar_s * sr) for x in (run.start, run.phase, run.end, run.until)
        )
        lo, hi = max(start, s0), min(end, s1)
        loop = cycles(run.key, run.shape) if until > s0 and start < s1 else ()
        if hi > lo and len(loop):
            at = np.arange(lo, hi)
            got = loop[(at - zero) % len(loop)]
            if run.spin:
                n = run.spin * bar_s * sr
                k = at[at - start < n] - start
                got[: len(k)] = shp.tape(loop, 0, k, n, True)
            elif before and before[1:4] == (run.start, run.key, run.phase):
                k = min(hi, start + fade) - lo
                old = cycles(run.key, before.shape) if k > 0 else ()
                if len(old):
                    g = ((at[:k] - start) / fade)[:, None]
                    got[:k] = got[:k] * g + old[(at[:k] - zero) % len(old)] * (1 - g)
            out[lo - s0 : hi - s0] = got
        lo, hi = max(end, s0), min(until, s1)
        if hi > lo and run.wind and len(loop):
            n, k = run.wind * bar_s * sr, np.arange(lo, hi) - end
            out[lo - s0 : hi - s0] = shp.tape(
                loop, (end - zero) % len(loop), k, n, False
            )
        before = run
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
    letters = {k[0] for k in slots}
    runs = {x: _runs(events, x, total) for x in letters}
    steps = {x: _levels(events, x) for x in letters}
    sounds = {x: _sounds(events, x) for x in letters}
    cycles = _Cycles(audio)
    parts: list[dict] = []
    for a in range(0, total, step):
        b = min(a + step, total)
        takes = []
        for letter in LETTERS:
            sounding = [
                r
                for r in runs.get(letter, [])
                if r.start < b and r.until > a and r.key in audio
            ]
            if not sounding:
                continue
            rates = {audio[r.key][1] for r in sounding}
            if len(rates) > 1:
                raise sm.SongError(f"Slot {letter}'s loops are at different rates.")
            sr = rates.pop()
            s0, s1 = round(a * bar_s * sr), round(b * bar_s * sr)
            if shp.heard(sounds[letter], a, b):  # baked: the song has no such knobs
                lead = min(s0, round(shp.PREROLL_S * sr))
                clip = _tile(cycles, sr, bar_s, runs[letter], s0 - lead, s1)
                clip = shp.dress(clip, sr, sounds[letter], a, lead, bar_s)[lead:]
                if not clip.any():  # muted all through
                    continue
            else:
                clip = _tile(cycles, sr, bar_s, runs[letter], s0, s1)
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
