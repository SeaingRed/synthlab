"""The song as separate live sources: what the Song page's live mixer plays.

The Song page plays each section's finished mix (`/song/section/{id}.wav`,
what the export writes). The moment a fader, a sound or a note is touched
while it plays, it plays the same section as one source a track instead
(static/songlive.js), with the fader, pan, mute, solo, sends, returns and
master chain in the browser's audio graph — so they answer at once and an
edit renders one track's stem, never the section.

Pure functions over the song and the renderer:

- `song_of`: the song a stem is rendered from — every mute and solo lifted,
  every pan and send off, since the page applies those. A fader sits before a
  synth's own chain (`arrange.build_song`), so it stays in the stem and the
  manifest says at what (`ref`); the page plays the stem at `gain / ref`,
  exact again once the stem of the new level lands. A sound's trim
  (soundmatch.py) is past its chain: the page's too (`trim`, a factor). The
  drums' fader is past their bus: theirs are rendered at 1.
- `parts_of`: one pass of one section of it, as the renderer takes it.
- a send's lane (a throw) is the page's as the send is: its values ride the
  manifest (`send_lanes`) and `parts_of` takes it off the parts, which keep
  the pass it makes of the section.
- `manifest`: every track's source, strip and key, the returns, the master.
- `voice`: one synth lane as notes and a patch for the live voice, on the
  engine's own schedule (`arrange.note_schedule`), or why it can't be.

Where live and the finished mix differ, and the manifest says so (`offline`):
a unit the browser has no live form of (`fxlive.FX_LIVE`) on the master or a
return is passed dry; and a muted drum track still ducks what is sidechained
to it (the mix, which has no beat then, does not duck).
"""

from __future__ import annotations

import copy
from dataclasses import replace

import numpy as np

from .. import sampler, wavetables
from ..core import SR, note_to_hz
from ..kits import piano as kit_piano
from ..synth import Patch, at_bpm
from . import mixer, worklet
from . import song_model as sm
from .arrange import NOTE_GATE, _auto_arrays, note_schedule
from .curves import CURVABLE, GAIN, curve_array, lane_array, parse_send
from .fxlive import live_chain, offline_units
from .fxrack import kick_loop
from .paramui import UI
from .render import section_stem, section_stem_keys
from .song_model import SectionParts

# a pan no ear or meter finds: it gives an audio track's takes a stem of
# their own (`song_model._own_takes`) where the mix would share one
OWN_STEM = 1e-9
# how often a sound-parameter lane is read for the live voice, a second
LANE_HZ = 50


def song_of(song: dict) -> tuple[dict, dict[str, float]]:
    """The song its stems are rendered from, and {track id: the fader its
    stem was rendered at} (the module docstring)."""
    out, ref = copy.deepcopy(song), {}
    for t in out["tracks"]:
        t["mute"] = t["solo"] = False
        t["pan"], t["sends"] = 0.0, {}
        t.pop("trim", None)
        if t["kind"] == "drums" or t["gain"] <= 0:
            t["gain"] = 1.0
        if t["kind"] == "audio":
            t["pan"] = OWN_STEM
        ref[t["id"]] = float(t["gain"])
    return out, ref


def parts_of(bare: dict, index: int, at: int) -> SectionParts:
    """Pass `at` of section `index` of `bare` (`song_of`'s), chance rolled
    for that pass as the finished mix rolls it. No send is in it: a lane's
    is the page's too."""
    parts = sm.section_arrangement(bare, bare["sections"][index])
    if parts.returns:
        mix = {k: {**v, "sends": {}} for k, v in parts.mix.items()}
        parts = replace(parts, mix=mix, returns=())
    parts = sm.repass(parts, at) if sm.parts_chance(parts) else parts
    # (every audio track has a stem of its own here, its whole stems in it)
    cuts = sm.pass_cuts(bare).get(index) or ()
    return replace(parts, under=cuts[at]) if at < len(cuts) else parts


def passes_differ(bare: dict, index: int, parts: SectionParts) -> bool:
    """Whether a section's passes are not one another's copies: chance, or
    long audio crossing it."""
    return sm.parts_chance(parts) or index in sm.pass_cuts(bare)


def _stems_of(parts: SectionParts) -> dict[str, str]:
    """{track id: its stem's name} (`SectionParts.tracks`, the other way)."""
    return {tid: name for name, tids in parts.tracks.items() for tid in tids}


def track_keys(bare: dict, index: int, at: int, parts, clip_root) -> dict[str, str]:
    """{track id: what its source in this pass is named by} for every track
    that sounds here."""
    keys = section_stem_keys(parts, clip_root)
    names, out = _stems_of(parts), {}
    for t in bare["tracks"]:
        key = keys.get(names.get(t["id"], ""))
        if key:
            out[t["id"]] = key
    return out


def track_audio(
    bare: dict, index: int, at: int, tid: str, *, stems=None, clip_root=None
) -> np.ndarray:
    """One track of one pass, float64 `(n..2n, 2)`: its cycle, then what
    rings on past it (the page lets it ring over what comes next, so nothing
    is folded in)."""
    parts = parts_of(bare, index, at)
    n = parts.clock.samples(parts.cycle_bars)
    name = _stems_of(parts).get(tid)
    sec = bare["sections"][index]
    once = len(sm.section_timeline(bare, sec)) == 1
    return (
        section_stem(parts, name, stem_cache=stems, clip_root=clip_root, out=once)
        if name
        else np.zeros((n, 2))
    )


def _strip(t: dict) -> dict:
    return {
        "gain": float(t["gain"]),
        "pan": float(t.get("pan") or 0.0),
        "mute": bool(t["mute"]),
        "solo": bool(t["solo"]),
        "sends": {k: float(v) for k, v in (t.get("sends") or {}).items()},
    }


def _send_lanes(song: dict, section: dict, n: int) -> dict[str, dict]:
    """{track id: {return id: its send `LANE_HZ` times a second}} for the
    sends a lane moves in this section."""
    out: dict[str, dict] = {}
    for tid, lanes in sm.section_lanes(song, section).items():
        for ln in lanes:
            if rid := parse_send(ln["target"]):
                v = lane_array(ln["points"], ln["target"], n)
                out.setdefault(tid, {})[rid] = _sampled(v, n)
    return out


def manifest(song: dict, master_fx, index: int, at: int, gain: float, root) -> dict:
    """`/song/live/{section}.json`: pass `at` of a section as live sources.

        {section_id, pass, every (whether passes differ), sr, samples,
         lane_hz, gain,
         tracks: [{id, name, kind, gain, pan, mute, solo, sends, ref,
                  trim, url, send_lanes ({return id: values}, absent
                  without one)}],
         returns: [{id, gain, fx, offline}], master: {fx, offline}}

    `gain` is the song's, applied past the master chain as in the finished
    mix. A track with nothing in this section has no `url`: its strip is
    still here, so its fader is right wherever it does play."""
    bare, ref = song_of(song)
    sec = song["sections"][index]
    parts = parts_of(bare, index, at)
    flat = parts.flatten()
    keys = track_keys(bare, index, at, parts, root)
    throws = _send_lanes(song, sec, parts.clock.samples(parts.cycle_bars))
    tracks = []
    for t in song["tracks"]:
        row = {"id": t["id"], "name": t["name"], "kind": t["kind"], **_strip(t)}
        row["ref"] = ref[t["id"]]
        row["trim"] = 10 ** (float(t.get("trim") or 0.0) / 20)
        if t["id"] in throws:
            row["send_lanes"] = throws[t["id"]]
        if key := keys.get(t["id"]):
            row["url"] = f"/song/live/{sec['id']}/{t['id']}.wav?p={at}&k={key}"
        tracks.append(row)
    returns = [
        {
            "id": r["id"],
            "gain": float(r.get("gain", 1.0)),
            "fx": live_chain(units := mixer.wet_chain(r["fx"]), flat.arr, True),
            "offline": offline_units(units),
        }
        for r in song.get("returns") or ()
    ]
    return {
        "section_id": sec["id"],
        "pass": at,
        "every": passes_differ(bare, index, parts),
        "sr": SR,
        "samples": parts.clock.samples(parts.cycle_bars),
        "lane_hz": SR / (SR // LANE_HZ),
        "gain": gain,
        "tracks": tracks,
        "returns": returns,
        "master": {
            "fx": live_chain(master_fx, flat.arr, True),
            "offline": offline_units(master_fx),
        },
    }


def kicks(song: dict, index: int, at: int) -> list[float]:
    """The kicks a sidechain ducks on in pass `at` of a section, as the song
    plays it (a muted drum track has none), in seconds."""
    arr = parts_of(song, index, at).flatten().arr
    return sorted(kick_loop(arr)[0])


# --- one lane through the live voice ----------------------------------------------


def _lane_of(flat: SectionParts, name: str) -> dict:
    """A stem's lane: its patch, chain, curves, automation and its place in
    `note_schedule`'s answer."""
    if name == "main":
        return {
            "at": 0,
            "patch": flat.main_patch,
            "fx": flat.main_fx,
            "curves": flat.curves,
            "auto": flat.auto,
        }
    i = int(name.removeprefix("layer")) - 2
    lay = flat.layers[i]
    return {
        "at": i + 1,
        "patch": lay["patch"],
        "fx": lay.get("fx") or [],
        "curves": {},
        "auto": lay.get("auto") or {},
    }


def _sampled(values: np.ndarray, n: int) -> list[float]:
    """A per-sample array read `LANE_HZ` times a second."""
    at = np.minimum(np.arange(0, n, SR // LANE_HZ), len(values) - 1)
    return [float(f"{v:.6g}") for v in values[at]]


def _paced(p: Patch, clock, start: float, seconds: float) -> dict:
    """What a note of a synced patch sets for itself under a ramp: the rates
    and times of the tempo it is held at, as the render's (`arrange.
    _in_tempo`); {} at one tempo."""
    if not clock.ramp or seconds <= 0:
        return {}
    beats = clock.beat_at(clock.at(start) + seconds) - start
    own, at = vars(at_bpm(p, beats * 60.0 / seconds)), vars(p)
    return {k: v for k, v in own.items() if v != at[k]}


def _events(lane: list, clock, p: Patch, tuning: str, lead) -> list[dict]:
    """A lane's notes for the live voice, in seconds from the pass's start:
    `{t, d (held), f (Hz), v}`, plus `from` / `glide` for a slide, `mute`
    for a strummed stroke and `p` for a step's locks and, under a ramp, its
    synced rates."""
    out, prev = [], lead
    mono = p.voice_mode != "poly"
    for start, dur, pitch, vel, slide, *lk in sorted(lane, key=lambda e: e[0]):
        ev = {
            "t": round(clock.at(start), 6),
            "d": round(clock.span(start, dur) * NOTE_GATE, 6),
            "f": note_to_hz(pitch, tuning),
            "v": float(vel),
        }
        if slide and prev is not None:
            ev["from"] = note_to_hz(prev, tuning)
            ev["glide"] = p.glide if p.glide > 0 else 0.06
            if mono and out:  # a slide holds the gate into the note it leaves
                out[-1]["d"] = max(out[-1]["d"], ev["t"] - out[-1]["t"] + 0.005)
        held = _paced(p, clock, start, clock.span(start, dur))
        held |= dict(lk[0]) if lk and lk[0] else {}
        if mute := held.pop("_mute", 0.0):
            ev["mute"] = float(mute)
        if held:
            ev["p"] = held
        out.append(ev)
        prev = pitch
    return out


def voice(song: dict, index: int, at: int, tid: str) -> dict:
    """`/song/live/{section}/{track}/voice.json`: a synth lane of one pass
    as notes, a patch and a chain, `{live: true, events, seconds, patch,
    fx, lanes}` — or `{live: false, why}` in words, and the page keeps
    playing its stem."""
    bare, _ref = song_of(song)
    parts = parts_of(bare, index, at)
    name = _stems_of(parts).get(tid, "")
    track = next((t for t in song["tracks"] if t["id"] == tid), None)
    if track is None or track["kind"] != "synth":
        return {"live": False, "why": "it plays recorded audio"}
    if not name:
        return {"live": False, "why": "it has no notes in this section"}
    flat = parts.flatten()
    clock, lane = flat.clock, _lane_of(flat, name)
    n = clock.samples(flat.cycle_bars)
    p = at_bpm(Patch.from_dict(lane["patch"]), flat.arr.bpm)
    why = _why_not(p, lane["fx"], flat, name)
    if why:
        return {"live": False, "why": why}
    schedule = note_schedule(
        flat.arr, list(flat.layers), breaks=flat.breaks, arp=flat.arp, lead=flat.lead
    )
    lanes = {}
    for param, points in lane["curves"].items():
        if param in CURVABLE and (v := curve_array(points, param, n)) is not None:
            lanes[param] = _sampled(v, n)
    if lane["auto"]:
        for param, v in _auto_arrays(lane["auto"], flat.arr).items():
            lanes[param] = _sampled(v, n)
    gains = flat.gains.get(name)
    if gains:
        if (v := lane_array(gains, GAIN, n)) is not None:
            lanes["@level"] = _sampled(v, n)
    return {
        "live": True,
        "seconds": n / SR,
        "lane_hz": SR / (SR // LANE_HZ),
        "events": _events(schedule[lane["at"]], clock, p, flat.arr.tuning, flat.lead),
        "patch": {
            **p.to_json(),
            **worklet.voice_tables(),
            "sampler_live": sampler.live_url(p),
            "piano_extras_live": sampler.extras_url(p),
            "wt_live": wavetables.live_url(p),
        },
        "fx": live_chain(lane["fx"], flat.arr, True),
        "lanes": lanes,
    }


def _why_not(p: Patch, units, flat: SectionParts, name: str) -> str:
    """Why a lane keeps playing its rendered stem ("" when it can be live)."""
    if kit_piano.missing(p):
        return "its instrument is not downloaded"
    if blocked := worklet.blockers(p):
        first = UI[blocked[0]].label if blocked[0] in UI else blocked[0]
        return f"the live voice does not play its {first} setting"
    if off := offline_units(units):
        return f"its {off[0].replace('_', ' ')} effect only renders"
    if flat.fx_auto.get(name):
        return "an effect of its is automated in this section"
    return ""
