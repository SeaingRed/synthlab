"""Stacked takes: every take recorded over one place of an audio track,
kept side by side, and which of them is heard bar by bar (a comp).

`section["stacks"] = {track id: [take, …]}` holds the whole takes — each
`{clip, at_bar, gain}` with a `beat`, `fit` or `skip` when it has one — and
is absent until a track has two takes over the same bars. What is HEARD
stays in `section["audio"]`, as placed takes always were: a piece of a take
is one with a `skip` (the beats of its clip it leaves out) and a `span` (the
beats it plays). So the render, the keys, a move, a level and the undo ring
know nothing of stacks, and choosing bars (`pick`) only rewrites those
pieces. `section["stacks"]` is never rendered.

Every place here is in beats of the section's own bars from its first one.
Pure: the lengths of the clips come in (`lengths`, seconds a clip)."""

from __future__ import annotations

import copy

from . import limits
from . import song_model as sm

EPS = 1e-6
_ENTRY = ("clip", "at_bar", "gain", "beat", "fit", "skip")


def stack_of(section: dict, track_id) -> list[dict]:
    return (section.get("stacks") or {}).get(track_id) or []


def start(take: dict, bar_beats: float) -> float:
    """The beat of its section a placed take starts on."""
    return take["at_bar"] * bar_beats + (take.get("beat") or 0.0)


def beats(take: dict, lengths: dict, bpm: float) -> float:
    """How many beats a placed take plays for (its section's end aside)."""
    secs = float(lengths.get(take["clip"], 0.0))
    own = secs * (take.get("fit") or bpm) / 60.0 - (take.get("skip") or 0.0)
    if take.get("span") and (own <= 0 or take["span"] < own):
        return float(take["span"])
    return max(0.0, own)


class _Lane:
    """One track's takes in one section, with the clock they are read on."""

    def __init__(self, song: dict, section_id, track_id, lengths: dict):
        self.sec = sm._section(song, section_id)
        self.track = sm._track(song, track_id)
        if self.track["kind"] != "audio":
            raise sm.SongError("Takes go on an audio track.")
        self.tid, self.lengths = track_id, lengths
        clock = sm.section_clock(song, self.sec)
        self.bb, self.bpm = clock.bar_beats, clock.bpm
        self.end = self.sec["bars"] * self.bb

    def reach(self, take: dict) -> tuple[float, float]:
        """[from, to) in beats, inside the section."""
        at = start(take, self.bb)
        return at, min(self.end, at + beats(take, self.lengths, self.bpm))

    def write(self, stack: list[dict]) -> None:
        stacks = self.sec.setdefault("stacks", {})
        if stack:
            stacks[self.tid] = stack
        else:
            stacks.pop(self.tid, None)
        if not stacks:
            del self.sec["stacks"]

    def heard(self, takes: list[dict]) -> None:
        """`takes` in place of what the track plays here, in time order."""
        rest = [a for a in self.sec["audio"] if a["track_id"] != self.tid]
        if len(rest) + len(takes) > limits.MAX_LANE_CLIPS:
            raise sm.SongError(
                f"A section holds at most {limits.MAX_LANE_CLIPS} takes and pieces."
            )
        self.sec["audio"] = rest + sorted(takes, key=lambda a: start(a, self.bb))

    def mine(self) -> list[dict]:
        return [a for a in self.sec["audio"] if a["track_id"] == self.tid]


def _joined(lane: _Lane, takes: list[dict], stack: list[dict]) -> list[dict]:
    """Pieces of one take that follow each other as one, and a piece that is
    the whole of its take as the plain take it is."""
    out: list[dict] = []
    for a in sorted(takes, key=lambda a: start(a, lane.bb)):
        last = out[-1] if out else None
        at = start(a, lane.bb)
        if (
            last
            and last["clip"] == a["clip"]
            and last.get("span")
            and a.get("span")
            and last["gain"] == a["gain"]
            and last.get("fit") == a.get("fit")
            and abs(start(last, lane.bb) + last["span"] - at) < EPS
            and abs((last.get("skip") or 0) + last["span"] - (a.get("skip") or 0)) < EPS
        ):
            last["span"] = round(last["span"] + a["span"], 6)
            continue
        out.append(dict(a))
    whole = {e["clip"]: e for e in stack}
    for a in out:
        e = whole.get(a["clip"])
        if e is None or not a.get("span"):
            continue
        same = abs(start(e, lane.bb) - start(a, lane.bb)) < EPS
        if same and abs(lane.reach(e)[1] - lane.reach(a)[1]) < EPS:
            del a["span"]
            a.pop("skip", None)
            if e.get("skip"):
                a["skip"] = e["skip"]
    return out


def _over(lane: _Lane, stack: list[dict], new: list[dict], lo: float, hi: float):
    """The stack's pieces with `new` heard in [lo, hi) in place of theirs.
    A loop's audio, and a take that is not of the stack, plays on."""
    names = {e["clip"] for e in stack}
    keep = []
    for a in lane.mine():
        if a["clip"] not in names or a.get("turn"):
            keep.append(a)
            continue
        s, e = lane.reach(a)
        if e <= lo + EPS or s >= hi - EPS:
            keep.append(a)
            continue
        for x, y in ((s, lo), (hi, e)):
            if y - x > EPS and (got := sm.window_take(a, x, y, lane.bb)):
                keep.append(got)
    lane.heard(_joined(lane, keep + new, stack))


def add(song, section_id, track_id, clip, lengths, *, at_bar=0, heard=True) -> int:
    """A new take of the track: placed as any take when nothing plays there,
    else stacked on what does, and — `heard` — played in its place. How many
    takes are on the pile now."""
    lane = _Lane(song, section_id, track_id, lengths)
    at_bar = min(max(0, int(at_bar)), lane.sec["bars"] - 1)
    new = {"clip": clip, "at_bar": at_bar, "gain": 1.0}
    lo, hi = lane.reach(new)
    stack = list(stack_of(lane.sec, track_id))
    if not stack:
        for a in lane.mine():
            s, e = lane.reach(a)
            if not a.get("turn") and s < hi - EPS and e > lo + EPS:
                stack.append(_entry(a))
    if not stack:
        sm.place_take(song, section_id, track_id, clip, at_bar)
        return 1
    if len(stack) >= limits.MAX_STACK_TAKES:
        raise sm.SongError(
            f"{limits.MAX_STACK_TAKES} takes are stacked here already: "
            "take one off the pile first."
        )
    stack.append(_entry(new))
    if heard:
        _over(lane, stack, [{**new, "track_id": track_id}], lo, hi)
    lane.write(stack)
    return len(stack)


def _entry(take: dict) -> dict:
    return {k: take[k] for k in _ENTRY if k in take}


def _find(stack: list[dict], clip: str) -> dict:
    for e in stack:
        if e["clip"] == clip:
            return e
    raise sm.SongError("That take is no longer on the pile.")


def pick(song, section_id, track_id, clip, lo, hi, lengths) -> tuple[float, float]:
    """Hear the take `clip` in the beats [lo, hi) of the section, and the
    others where they were. The beats it covers (a take ends where it ends)."""
    lane = _Lane(song, section_id, track_id, lengths)
    stack = stack_of(lane.sec, track_id)
    e = _find(stack, clip)
    s, end = lane.reach(e)
    lo, hi = max(s, float(lo)), min(end, float(hi))
    if hi - lo <= EPS:
        raise sm.SongError("That take has nothing recorded there.")
    gains = [a["gain"] for a in lane.mine() if a["clip"] == clip]
    whole = {**e, "track_id": track_id, "gain": gains[0] if gains else e["gain"]}
    piece = sm.window_take({**whole, "span": end - s}, lo, hi, lane.bb)
    _over(lane, stack, [piece], lo, hi)
    return lo, hi


def silence(song, section_id, track_id, lo, hi, lengths) -> None:
    """None of the pile's takes in the beats [lo, hi): a breath cut out."""
    lane = _Lane(song, section_id, track_id, lengths)
    _over(lane, stack_of(lane.sec, track_id), [], max(0.0, float(lo)), float(hi))


def discard(song, section_id, track_id, clip, lengths) -> None:
    """A take off the pile, and what is heard of it. The last one left is a
    plain take again."""
    lane = _Lane(song, section_id, track_id, lengths)
    stack = stack_of(lane.sec, track_id)
    _find(stack, clip)
    lane.heard([a for a in lane.mine() if a["clip"] != clip])
    left = [e for e in stack if e["clip"] != clip]
    lane.write(left if len(left) > 1 else [])
    if len(left) == 1 and not any(a["clip"] == left[0]["clip"] for a in lane.mine()):
        lane.heard([*lane.mine(), {**left[0], "track_id": track_id}])


def flatten(song, section_id, track_id) -> int:
    """Keep what is heard and clear the pile (its clips stay in the store).
    How many takes went."""
    sec = sm._section(song, section_id)
    gone = stack_of(sec, track_id)
    if not gone:
        raise sm.SongError("No takes are stacked there.")
    del sec["stacks"][track_id]
    if not sec["stacks"]:
        del sec["stacks"]
    return len(gone)


LEAST = 0.05  # beats a trimmed take keeps


def trim(take: dict, lo: float, hi: float | None, own: float, bb: float, end: float):
    """Play a placed take's clip from its beat `lo` to its beat `hi` (None:
    to its end). What still plays stays where it is in the song: the take
    starts later (or earlier) by what its start moved. `own`: the clip's
    beats, `bb` the bar's, `end` the section's. The clip is not touched."""
    if take.get("turn"):
        raise sm.SongError("A loop goes round: pull its right edge instead.")
    zero = start(take, bb) - (take.get("skip") or 0.0)  # where its beat 0 sits
    lo = max(lo, 0.0, -zero)  # (never before its section)
    hi = own if hi is None else min(hi, own)
    if hi - lo < LEAST or zero + lo > end - LEAST:
        raise sm.SongError("That leaves nothing of the take to hear.")
    at = zero + lo
    take["at_bar"] = int((at + EPS) // bb)
    for k, v in (
        ("beat", at - take["at_bar"] * bb),
        ("skip", lo),
        ("span", hi - lo if hi < own - EPS else 0.0),
    ):
        take.pop(k, None)
        if v > EPS:
            take[k] = round(v, 6)


def cut(section: dict, lo: int, length: int, bar_beats: float) -> dict:
    """The stacks of the bars [lo, lo + length) of a section being cut in
    two: each take from where that part starts."""
    out: dict = {}
    for tid, stack in (section.get("stacks") or {}).items():
        part = []
        for e in stack:
            e = copy.deepcopy(e)
            late = lo * bar_beats - start(e, bar_beats)
            if start(e, bar_beats) >= (lo + length) * bar_beats:
                continue
            if late > EPS:
                e["skip"] = round((e.get("skip") or 0.0) + late, 6)
                e["at_bar"] = 0
                e.pop("beat", None)
            else:
                e["at_bar"] -= lo
            part.append(e)
        if part:
            out[tid] = part
    return out


def lanes(song: dict, section: dict, lengths: dict) -> dict[str, list[dict]]:
    """What the page draws, {track id: a row a take}: `{clip, at, len}` in
    bars, `skip` (bars of the clip before it), `on`, the parts heard
    `[(at, len), …]`, and `row`, the line it is drawn on: takes that do not
    overlap share one."""
    out = {}
    for tid in section.get("stacks") or {}:
        lane = _Lane(song, section["id"], tid, lengths)
        rows: list[dict] = []
        ends: list[float] = []  # each line's, so far
        for e in stack_of(section, tid):
            s, t = lane.reach(e)
            row = next((i for i, x in enumerate(ends) if x <= s + EPS), len(ends))
            ends[row : row + 1] = [t]
            on = [
                (x / lane.bb, (y - x) / lane.bb)
                for a in lane.mine()
                if a["clip"] == e["clip"] and not a.get("turn")
                for x, y in (lane.reach(a),)
                if y > x
            ]
            rows.append(
                {
                    "clip": e["clip"],
                    "at": s / lane.bb,
                    "len": max(0.0, t - s) / lane.bb,
                    "skip": (e.get("skip") or 0.0) / lane.bb,
                    "on": on,
                    "row": row,
                }
            )
        out[tid] = rows
    return out
