"""The guitar hand: a chord as a neck holds it, and the picking hand's
strokes across it (docs/loop-and-perform.md, "The guitar hand").

`Arrangement.guitar` ({"pattern", "shape"}, ABSENT while unset —
`schema.ARR_OPTIONAL`) turns a lane's chords into strokes: the notes sounding
at a stroke are put on six strings (`voice`), the pattern says which strokes
fall where in the bar (`PATTERNS`), and `events` gives the lane's timeline.
`arrange._lane_timeline` calls it, so the loop, a section's chunks and the
MIDI file play the same hand. static/guitar.js is the live keys' twin of the
pure half (`voice`, `stroke`), held to this one by tests/studio/test_guitar.py.

Nothing is random: a stroke's small unevenness is a hash of its place in the
bar and its string, so a bar rendered alone is that bar of the whole."""

from __future__ import annotations

import itertools

from .. import feel
from ..sequencer import midi, name_of

TUNING = (40, 45, 50, 55, 59, 64)  # E2 A2 D3 G3 B3 E4
SPAN = 3  # frets a hand covers from its lowest fretted one
OPEN_TOP = 4  # the open shapes live on frets 0..4
NECK_TOP = 65  # the highest root "up the neck" holds: F4, the D string's 15th fret
GAP_MS = 5.0  # ms a string while the strum knob is at 0

# value -> (label, what it is)
SHAPES: dict[str, tuple[str, str]] = {
    "open": ("open chords", "low on the neck, open strings ringing (campfire)"),
    "barre": ("barre chords", "a movable shape, no open strings"),
    "neck": ("up the neck", "each chord where its root is: higher keys, higher chords"),
    "power": ("power chords", "root, fifth and octave from the low E"),
    "low": ("low power", "root, fifth and octave from a low B (down-tuned)"),
    "played": ("as played", "the notes themselves, one a string"),
}

# A bar in sixteenths. Capitals are accents.
#   D d  down      U u  up (the top strings)     S s  a short down, cut at once
#   X x  muted: the fretting hand rests on the strings, a pitchless "chk"
#   P p  palm-muted down        B b  the bass string / its other bass
#   0-5  one string alone, counted up from the bass
#   .    the hand passes, nothing struck
PATTERNS: dict[str, tuple[str, str]] = {
    "drawn": ("as drawn", ""),  # a stroke where each chord is drawn
    "campfire": ("campfire", "D...d.u...u.d.u."),
    "ballad": ("ballad", "D.......d...d.u."),
    "folk": ("folk (bass, strum)", "B...d.u.b...d.u."),
    "fingerpick": ("fingerpicked", "0.2.3.4.5.4.3.2."),
    "travis": ("travis picking", "0.3.1.4.0.3.1.2."),
    "pop": ("pop sixteenths", "D..uX.du..duX.du"),
    "funk": ("funk", "D.xuX.xu..duX.xU"),
    "reggae": ("reggae skank", "..S...S...S...S."),
    "rock": ("rock eighths", "D.d.d.d.D.d.d.d."),
    "chug": ("metal chug", "P.p.p.D.P.p.D.p."),
    "gallop": ("metal gallop", "P.ppP.ppP.ppP.pp"),
    "tremolo": ("tremolo picking", "DuduDuduDuduDudu"),
    "waltz": ("waltz (3/4)", "B...d...d.u."),
    "sixeight": ("six-eight", "D...d.D...d."),
}
CHK, PALM = 1.0, 0.7  # how muted (`feel.muted`)
CHK_S, PALM_S, SHORT_S = 0.035, 0.14, 0.09  # how long each sounds at most


EXAMPLE = {"pattern": "campfire", "shape": "open"}


def clean(x) -> dict:
    """A stored or posted hand as the render reads it; {} is off."""
    if not isinstance(x, dict) or x.get("pattern") not in PATTERNS:
        return {}
    shape = x.get("shape")
    return {"pattern": x["pattern"], "shape": shape if shape in SHAPES else "open"}


def of(arr) -> dict:
    """The lane's guitar hand as it plays: {} when off, or under an arp."""
    if arr.arp_mode != "off":
        return {}
    return getattr(arr, "guitar", None) or {}


def _shape_on(root_string: int, frets: list[range], pcs: set[int]) -> list | None:
    """The best grip of `pcs` with the root already on `root_string`:
    every chord tone, then the most strings, then the easiest hand."""
    options = [
        [f for f in frets[s] if (TUNING[s] + f) % 12 in pcs] + [None]
        for s in range(root_string + 1, 6)
    ]
    root = frets[root_string][0]
    best, best_cost = None, None
    for rest in itertools.product(*options):
        grip = [root, *rest]
        played = [f for f in grip if f is not None]
        held = [f for f in played if f > 0]
        if held and max(held) - min(held) > SPAN:
            continue
        # over four fretted strings is a barre: no open string can ring in it
        if len(held) > 4 and len(held) < len(played):
            continue
        got = {
            (TUNING[root_string + i] + f) % 12
            for i, f in enumerate(grip)
            if f is not None
        }
        # a hole between sounding strings is hard to strum through
        top = max(i for i, f in enumerate(grip) if f is not None)
        holes = sum(f is None for f in grip[:top])
        # the same note on two strings adds nothing a strum can hear
        at = [TUNING[root_string + i] + f for i, f in enumerate(grip) if f is not None]
        twice = 2 * (len(at) - len(set(at)))
        cost = (
            len(pcs - got),
            2 * holes + sum(f is None for f in grip) + twice,
            # low thirds are mud: the fifth over the bass where there is one
            len(at) > 1 and (at[1] - at[0]) in (3, 4),
            sum(held),
            tuple(-1 if f is None else f for f in grip),
        )
        if best_cost is None or cost < best_cost:
            best, best_cost = grip, cost
    return best


def voice(notes: list[int], shape: str = "open") -> list[int]:
    """A chord's notes (MIDI) as a guitar plays them, low string to high:
    its lowest note's pitch class is the bass. One note alone stays itself
    (a power shape makes its power chord)."""
    ms = sorted(set(int(n) for n in notes))
    if not ms:
        return []
    root = ms[0]
    if shape in ("power", "low"):
        base = 40 if shape == "power" else 35
        low = base + (root - base) % 12
        fifth = 6 if {(m - root) % 12 for m in ms} >= {3, 6} else 7
        return [low, low + fifth, low + 12]
    if shape == "played" or len(ms) == 1:
        return ms[:6]
    pcs = {m % 12 for m in ms}
    at = [(root - t) % 12 for t in TUNING]  # the root's fret on each string
    if shape == "neck":  # the root in its own octave (the keys' less one), never folded
        r = root - 12
        while r < TUNING[0]:
            r += 12
        while r > NECK_TOP:
            r -= 12
        s = 0 if r <= 47 else 1 if r <= 54 else 2
        lo = r - TUNING[s]
        frets = [range(max(0 if lo < 2 else 1, lo - 1), lo + SPAN + 1)] * 6
    elif shape == "barre":
        s = min((0, 1), key=lambda i: at[i] or 12)
        lo = at[s] or 12
        span = range(max(1, lo - 1), lo + SPAN + 1)
        frets = [span] * 6
    else:
        s = next(i for i in range(6) if at[i] <= OPEN_TOP)
        frets = [range(OPEN_TOP + 1)] * 6
        lo = at[s]
    frets = [*frets]
    frets[s] = range(lo, lo + 1)
    grip = _shape_on(s, frets, pcs)
    return [TUNING[s + i] + f for i, f in enumerate(grip) if f is not None]


def _uneven(place: int, string: int) -> tuple[float, float]:
    """(-1..1, -1..1) for a string of the stroke at `place` in its bar."""
    u = feel.hash_us(0x57A1, [16 * place + 2 * string, 16 * place + 2 * string + 1])
    return 2 * float(u[0]) - 1, 2 * float(u[1]) - 1


def stroke(kind: str, n: int, gap: float, place: int = 0) -> list[tuple]:
    """One stroke over a chord of `n` strings: [(string, seconds after the
    stroke starts, velocity share, how muted, longest it sounds in seconds
    or None)], in the order the pick meets them. `gap`: seconds a string.

    A down stroke leans on the low strings and speeds up as it crosses; an
    up stroke is lighter, quicker and catches the top four, fading as it
    leaves them."""
    k = kind.lower()
    accent = 1.0 if kind.isupper() or kind.isdigit() else 0.8
    mute = CHK if k == "x" else PALM if k == "p" else 0.0
    most = {"x": CHK_S, "p": PALM_S, "s": SHORT_S}.get(k)
    if k.isdigit():
        strings, level = [min(int(k), n - 1)], 0.8
    elif k == "b":  # the bass; "b" the next string up (its fifth, mostly)
        strings, level = [0 if kind == "B" else min(1, n - 1)], 0.95
        accent = 1.0
    elif k == "u":
        strings, level = list(range(n - 1, max(-1, n - 5), -1)), 0.78
    elif k == "p":  # a palm-muted stroke stays on the low strings
        strings, level = list(range(min(3, n))), 1.0
    else:
        strings, level = list(range(n)), 0.7 if k == "x" else 1.0
    gap *= {"u": 0.8, "x": 0.5, "p": 0.4, "s": 0.6}.get(k, 1.0)
    last = len(strings) - 1
    out = []
    for i, s in enumerate(strings):
        across = i / last if last else 0.0
        # the pick gathers speed: the gaps shrink across the stroke
        at = last * gap * across**0.8
        dv, dt = _uneven(place, s)
        if 0 < i:
            at = max(0.0, at + 0.12 * gap * dt)
        fall = (0.35 if k == "u" else 0.14) * across
        share = min(1.0, accent * level * (1.0 - fall) * (1.0 + 0.05 * dv))
        out.append((s, at, share, mute, most))
    return out


def _hand(i: int) -> str:
    """The stroke a hand swinging in eighths makes at sixteenth `i` of a
    chord drawn there: down on the beat, up between."""
    return "D" if i % 4 == 0 else "u" if i % 4 == 2 or i % 2 else "d"


def events(
    by_pitch: dict[str, list[int]],
    starts: set[tuple[str, int]],
    arr,
    step_beats: float,
    bar: float,
    rests: set | None = None,
) -> list[tuple]:
    """The lane's timeline under its guitar hand: `_lane_timeline`'s
    (start_beat, dur_beats, pitch, velocity, slide[, locks]) tuples, `dur`
    the sounding length over the gate. `starts`: the (pitch, step) every note
    starts on (what "as drawn" strikes); `bar`: the bar in beats. A step's
    chance rests the stroke that falls on it, whole (`rests`, when given,
    takes its (None, step): `arrange.note_rests`).

    The chord a stroke plays is what the grid sounds at its step. A string
    rings until it is struck again, the chord changes, a muted stroke
    lands or the bar ends — each known inside the bar, so a section's
    chunks are the whole."""
    from .arrange import NOTE_GATE, note_plays  # lazy: it imports this module

    hand = of(arr)
    shape, pattern = hand.get("shape", "open"), hand.get("pattern", "campfire")
    text = PATTERNS[pattern][1]
    spb, sec = int(arr.steps_per_bar), float(arr.bpm) / 60.0
    gap = (abs(float(arr.strum)) or GAP_MS) / 1000.0
    total = int(arr.bars) * spb
    chance = getattr(arr, "note_chance", None)
    tied = set(hand.get("tied") or ())
    drawn = {st for p, st in starts if st or p not in tied}
    sounding: list[set] = [set() for _ in range(total)]
    for pitch, steps in by_pitch.items():
        for x in steps:
            if 0 <= int(x) < total:
                sounding[int(x)].add(midi(pitch))
    shapes: dict[tuple, list[int]] = {}
    out: list[tuple] = []
    for b in range(int(arr.bars)):
        struck = []  # (beat in the bar, kind, step)
        if text:
            for i in range(int(round(bar * 4))):
                kind = text[i % len(text)]
                if kind != ".":
                    struck.append((i / 4.0, kind, int(i / 4.0 / step_beats + 1e-9), i))
        else:
            for x in range(spb):
                if b * spb + x in drawn:
                    i = int(round(x * step_beats * 4))
                    struck.append((x * step_beats, _hand(i), x, i))
        ringing: dict[int, list] = {}  # string -> its note, still open

        def close(strings, at, ringing=ringing):
            for s in list(strings):
                if s in ringing:
                    note = ringing.pop(s)
                    note[1] = min(note[1], at - note[0])

        for beat, kind, x, i in struck:
            step = b * spb + x
            chord = tuple(sorted(sounding[step])) if step < total else ()
            if not chord:
                continue
            if chance and not note_plays(chance, step, chord):
                if rests is not None:
                    rests.add((None, step))
                continue
            if chord not in shapes:
                shapes[chord] = voice(list(chord), shape)
            strings = shapes[chord]
            on_grid = abs(beat / step_beats - x) < 1e-6
            at = beat + (arr.swing * step_beats if on_grid and x % 2 else 0.0)
            # where this chord stops sounding, in this bar
            end = x
            while end < spb and tuple(sorted(sounding[b * spb + end])) == chord:
                end += 1
            stop = end * step_beats
            # the lane's velocity: the last one set in the bar up to here
            vel = next(
                (
                    float(arr.velocities[str(b * spb + y)])
                    for y in range(x, -1, -1)
                    if str(b * spb + y) in arr.velocities
                ),
                0.9,
            )
            hits = stroke(kind, len(strings), gap, i)
            if kind in "XxSsPp":  # a hand on the strings: nothing rings on
                close(list(ringing), at)
            for s, late, share, mute, most in hits:
                t = at + late * sec
                close([s], t)
                length = max(stop - t, 0.02 * sec)
                if most is not None:
                    length = min(length, most * sec)
                note = [t, length, strings[s], min(1.0, vel * share), mute]
                ringing[s] = note
                out.append((b, note))
        # a chord change is a new grip: what the last one rang is let go
        # (its notes end at `stop` above); the bar line ends the rest
    return [
        (
            (b * bar + t),
            max(length, 0.01 * sec) / NOTE_GATE,
            name_of(m),
            vel,
            False,
            *(((("_mute", mute),),) if mute else ()),
        )
        for b, (t, length, m, vel, mute) in out
    ]
