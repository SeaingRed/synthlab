"""The Song page's loop shelf: every saved loop, beat and take as something
to look at, listen to and put on the timeline (studio `docs/song.md`, "The
loop shelf").

`rows` makes the shelf's rows from the one Loops list (`looplib.context`):
a name that tells one loop from the next (`looplib.shelf_name`), a picture
(its notes or its steps; its waveform when it is audio alone), how long it
is on the song, and a colour that is the same wherever its audio is drawn
(`tint`: the shelf, a take on a lane, a pad of the jam). `take_art` is what
the playlist and the jam draw of a placed take: its loop's name, its
colour, its waveform cut to one time round (`wave_url`).

Drawing only: a drop posts `/loop/song` (`routes/takes.py`).
"""

from __future__ import annotations

import math
import zlib
from pathlib import Path
from urllib.parse import quote

from . import cliphub, cliplib, clips, limits, looplib
from . import meter as meter_of
from . import song_model as sm

WAVE_COLUMNS = 220  # the columns a whole clip's waveform is drawn in
MAX_SPAN = 8.0  # the most clip lengths one drawing covers (the rest is silence)


def tint(name: str) -> str:
    """The colour a loop's audio is drawn in, by its name: the patterns' palette."""
    return sm.PALETTE[zlib.crc32(name.encode()) % len(sm.PALETTE)]


def clean_span(raw) -> float:
    """How much of a clip one drawing covers, in clip lengths (1: all of it)."""
    try:
        v = float(raw)
    except TypeError, ValueError:
        return 1.0
    return round(min(MAX_SPAN, max(0.01, v)), 3) if math.isfinite(v) else 1.0


def wave_url(data_dir: Path, clip: str, span: float = 1.0) -> str:
    """`GET /clip/{clip}/wave.svg` for this version of the file ("" when it
    is gone), drawing `span` clip lengths."""
    path = clips.clip_dir(data_dir) / f"{clips.clip_safe(clip)}.wav"
    try:
        st = path.stat()
    except OSError:
        return ""
    ver = f"{st.st_mtime_ns:x}{st.st_size:x}"
    return f"/clip/{quote(clip, safe='')}/wave.svg?v={ver}&f={clean_span(span):g}"


def turn_bars(row: dict, seconds: float) -> int:
    """The bars of one time round of a loop's audio (`tosong.audio_turns`)."""
    bar_s = meter_of.bar_beats(row.get("meter") or "4/4") * 60.0 / float(row["bpm"])
    played = math.ceil(seconds / bar_s - 0.2)
    return min(limits.MAX_SECTION_BARS, max(math.ceil(row.get("bars") or 1), played, 1))


def _row(data_dir: Path, r: dict) -> dict:
    label, tag = looplib.shelf_name(r["name"], r["title"], r.get("sound", ""))
    beat = r["what"] == "beat"
    roll = r.get("roll") or {}
    bars = max(1, math.ceil(r.get("bars") or 1))
    wave = ""
    if not roll.get("d") and r["audio"]:
        secs = clips.seconds(data_dir, r["audio"])
        if r.get("bpm") and secs > 0:
            bars = turn_bars(r, secs)
        wave = wave_url(data_dir, r["audio"])
    ref = cliphub.Ref("clip", r["audio"])
    return {
        **r,
        "label": label,
        "tag": tag,
        "is": "beat" if beat else "notes" if roll.get("d") else "audio",
        "long": bars,
        "wave": wave,
        # a recording that heard nothing: the shelf says so before it is used
        "silent": bool(wave) and not cliphub.peaks(data_dir, ref, WAVE_COLUMNS).any(),
        "color": tint(r["audio"] or r["name"]),
    }


def rows(data_dir: Path, ctx: dict) -> list[dict]:
    """The shelf's rows, newest first: each `looplib` row with its `label`
    and `tag`, what it `is` ("notes" | "beat" | "audio"), its `long` bars
    of the song, its `wave` (audio alone) and its `color`. A row that can
    make no sound (no notes, its audio gone) is not on the shelf."""
    out = [
        _row(data_dir, r)
        for r in ctx["rows"]
        if r["what"] in ("notes", "beat") and r["kind"] in ("loop", "take")
    ]
    return [r for r in out if r["is"] != "audio" or r["wave"]]


# what the Clips tab makes fresh, in the song's tempo: (kind, direction,
# name, leads in). One that leads in ends on the section's last bar line.
RISES = (
    ("riser", "up", "Riser", True),
    ("sweep", "up", "Sweep up", True),
    ("swell", "up", "Swell", True),
    ("impact", "down", "Impact", False),
    ("subdrop", "down", "Sub drop", False),
    ("sweep", "down", "Downlifter", False),
    ("bed", "down", "Room bed", False),
)
_RISE_NAMES = {(k, d): name for k, d, name, _ in RISES} | {
    ("riser", "down"): "Falling riser"
}


def clip_rows(data_dir: Path, song: dict) -> list[dict]:
    """The browser's Clips tab: every clip of the store that is not a loop
    (those have a tab), transitions first, then the newest recordings:
    `{name, label, facts, is, long, wave, color, find}`. `is` is "rise" or
    "rec"; `long` its length in the song's bars, for the drop's preview."""
    folder, out = clips.clip_dir(data_dir), []
    for c in clips.list_clips(data_dir):
        key, heading = cliplib.kind_of(c)
        if key in cliplib.LOOP_GROUPS:
            continue
        name, spec = c["name"], c.get("transition")
        rise = key == "transition"
        label = name
        if rise and isinstance(spec, dict):
            way = (spec.get("kind"), spec.get("direction"))
            label = _RISE_NAMES.get(way, name) if all(map(_text, way)) else name
        long = round(c["seconds"] * song["bpm"] / 240.0, 2)
        facts = [f"{long:g} bar{'' if long == 1 else 's'}"]
        if rise and _tempo(c.get("bpm")):
            facts.append(f"{c['bpm']:g}")
        if not rise:
            facts.append(heading or dict(cliplib.GROUPS).get(key, ""))
        try:
            made = (folder / f"{name}.wav").stat().st_mtime
        except OSError:
            continue  # deleted while the list was read
        out.append(
            {
                "name": name,
                "label": label,
                "facts": " · ".join(f for f in facts if f),
                "is": "rise" if rise else "rec",
                "long": long,
                "wave": wave_url(data_dir, name),
                "color": tint(label if rise else name),
                "find": f"{name} {label} {facts[-1]}".lower(),
                "made": made,
            }
        )
    return sorted(out, key=lambda r: (r["is"] != "rise", -r["made"]))


def _text(v) -> bool:
    return isinstance(v, str)


def _tempo(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0


def take_art(data_dir: Path, song: dict, take_bars: dict, titles: dict) -> dict:
    """{clip: {name, tag, color, wave}} for every take on the song. One
    time round is as wide as its drawing (`span`), so a chip lays it side by
    side; `titles` is {clip: (name, tag)}, the shelf's names."""
    out: dict = {}
    for sec in song["sections"]:
        beats = meter_of.bar_beats(sm.section_meter(song, sec))
        piled = [e for st in (sec.get("stacks") or {}).values() for e in st]
        for a in [*sec["audio"], *piled]:
            clip = a["clip"]
            if clip in out:
                continue
            # its own length in bars of the section's meter, at its own tempo
            own = sm.take_len(
                {"fit": a.get("fit")}, take_bars.get(clip, 0), song["bpm"]
            )
            own *= 4.0 / beats
            span = a["turn"] / own if a.get("turn") and own else 1.0
            name, tag = titles.get(clip) or (clip, "")
            out[clip] = {
                "name": name,
                "tag": tag,
                "color": tint(clip),
                "wave": wave_url(data_dir, clip, span),
            }
    return out
