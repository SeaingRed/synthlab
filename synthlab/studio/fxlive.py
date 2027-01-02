"""Which FX units the live keys play, and how.

The live voice (voice-worklet.js) sends each layer through that layer's
FX chain and the sum through the master chain, as the loop render does —
`FX_LIVE` says how each `fxrack.FX_UNITS` kind gets there. Mirrors the
worklet whitelist (`worklet.py`): a unit is live only when something
measures it against `effects.py` (`tests/studio/test_live_fx.py`).

    "js"      static/fx-worklet.js runs effects.py's own algorithm (the
              EQ's bands through static/eq-worklet.js, the pitch shifter
              and the live vocal units through static/vox-worklet.js, the
              FX2 units — auto-filter, tremolo, tape, ping-pong,
              formant and frequency shifters, exciter, vocoder — and
              the dynamics (OTT, limiter, transient shaper) and the
              multiband drive through static/fx2-worklet.js, all in the
              same scope)
    "clock"   the same, timed on the transport clock (gate / pump /
              sidechain: the loop's own beat, not the key's)
    "native"  a Web Audio node computes it exactly: reverb is a
              ConvolverNode loaded with `effects.reverb_ir` (GET
              /fx/ir.wav), the plate one with `effects.plate_ir` (GET
              /fx/ir.wav?kind=plate), the spring one with
              `effects.spring_ir` (?kind=spring), lowpass/highpass a
              BiquadFilterNode (RBJ; its Q in dB)
    "offline" not reproduced live: on the edited slot or the master, a
              chain holding one makes live keys fall back to the WAV (dry,
              as before). Granular and shimmer read the whole buffer;
              compress's detector is peak-hold on the loop's sum; vinyl is
              seeded noise over the whole buffer. A pre-rendered lane
              (below) bakes them in like any other unit — except beat
              repeat and the tape stop (`TRANSPORT`), which act on the
              loop's grid: a lane holding one stays live, like a clock
              unit's, and blocks (the keys take the dry WAV: a held key
              is never stopped or stuttered by where the loop happens to
              be).

Pre-rendered lanes (live CPU): only the edited slot plays in the worklet.
Every other lane a key sounds on (the main lane, the followers) plays
server renders of that lane's note at its octave with its gain and its FX
baked in (`render.lane_note`, `/note/{pitch}.wav?layer=N`), through the
live master chain — `lane_mode` says which. A lane whose chain holds a
clock unit (gate / pump / sidechain: the transport's beat, which a
one-shot can't know) stays live. `/patch.json?live=all` puts every lane
back in the worklet (the A/B dev flag).

Two hands (`state/hands.py`): the edited lane of each is live, each hand
through its own master chain (`hand_layers`, `hand_master`).
"""

from __future__ import annotations

import hashlib
import inspect
import json
from dataclasses import replace

from .. import effects as fx
from .. import sampler, wavetables
from ..core import WARP_TAPS
from ..synth import Patch, at_bpm
from . import song_bridge, worklet
from .fxrack import FX_UNITS, active, kick_loop, resolve_unit, synced_beats
from .limits import LAYER_SLOTS
from .render import patch_key
from .state import Arrangement, Lane, audible_layers
from .state.hands import Stack

FX_LIVE: dict[str, str] = {
    "drive": "js",
    "clip": "js",
    "fold": "js",
    "bitcrush": "js",
    "ringmod": "js",
    "comb": "js",
    "width": "js",
    "delay": "js",
    "chorus": "js",
    "flanger": "js",
    "phaser": "js",
    "eq": "js",
    "doubler": "js",
    "rotary": "js",
    "tape_echo": "js",
    "telephone": "js",
    "pitch": "js",
    "plate": "native",
    "autotune": "js",
    "harmony": "js",
    "vox_comp": "js",
    "deess": "js",
    "vgate": "js",
    "autofilter": "js",
    "tremolo": "js",
    "tape": "js",
    "pingpong": "js",
    "formant_shift": "js",
    "freqshift": "js",
    "exciter": "js",
    "vocoder_fx": "js",
    "ott": "js",
    "limiter": "js",
    "transient": "js",
    "mbdrive": "js",
    "resonator": "js",
    "amp": "js",
    "reverse": "js",  # fx3-worklet.js
    "freeze": "js",
    "hall": "js",
    "rezsynth": "js",
    "harm_bands": "js",
    "utility": "js",
    "convolve": "native",
    "spring": "native",
    "gate": "clock",
    "pump": "clock",
    "sidechain": "clock",
    "reverb": "native",
    "lowpass": "native",
    "highpass": "native",
    "compress": "offline",
    "granular": "offline",
    "shimmer": "offline",
    "vinyl": "offline",
    "beat_repeat": "offline",
    "stop": "offline",
}
assert set(FX_LIVE) == set(FX_UNITS), "every FX unit needs a live class"


CLOCK = frozenset(k for k, v in FX_LIVE.items() if v == "clock")
# offline units that are timed on the transport, like the clock ones: a
# one-shot key render can't know where the loop's beat is, so a lane
# holding one is never pre-rendered — it stays "live", where the unit
# blocks the worklet and keys take the dry WAV fallback
TRANSPORT = frozenset({"beat_repeat", "stop"})
assert TRANSPORT <= {k for k, v in FX_LIVE.items() if v == "offline"}


def lane_mode(units, all_live: bool = False) -> str:
    """ "live" (a voice node in the worklet) or "buffer" (pre-rendered
    notes) for a lane that isn't the edited slot."""
    if all_live or any(u["kind"] in CLOCK | TRANSPORT for u in active(units)):
        return "live"
    return "buffer"


def lane_arr(arr: Arrangement, bpm: float | None = None) -> Arrangement:
    """The arrangement a pre-rendered lane's chain is built from: a lane
    with a sidechain stays live, so no kicks are needed. `bpm`: the song's
    tempo now, where a key is rendered beside one that plays."""
    return replace(arr, drums=[], bpm=bpm or arr.bpm)


def lane_key(voice, units, arr: Arrangement) -> str:
    """THE key of a pre-rendered lane's notes: its slot, patch, octave,
    gain and resolved chain. /patch.json hands it out as the lane's
    `note_key` and `/note?layer=` files its renders under it (X-Patch-Key),
    so keys.js can tell a current render from a stand-in."""
    slot, p, octave, gain = voice
    chain = live_chain(units, arr, False)
    what = [slot, patch_key(p), octave, gain, chain]
    what += [arr.tuning] if arr.tuning != "12-TET" else []
    blob = json.dumps(what, sort_keys=True)
    return hashlib.sha1(blob.encode()).hexdigest()[:12]


def offline_units(units) -> list[str]:
    """The kinds in a chain the live keys can't play."""
    return [u["kind"] for u in active(units) if FX_LIVE[u["kind"]] == "offline"]


def keys_bpm(s) -> float:
    """The tempo a key's synced rates resolve against: the loop's, or the
    song's while Synths edits a track's sound (its ▶ plays at the song's
    too: `StudioService.render_inputs`)."""
    return keys_arr(s).bpm


def keys_arr(s) -> Arrangement:
    """The arrangement the keys sound in: the loop's — or, while a song
    track's sound is edited, the loop's on the song's tempo, key, groove and
    tuning, which its ▶ plays (`StudioService.render_inputs`). What times or
    tunes a live chain, a key's render and /patch.json reads this one, never
    `s.arrangement`: a tempo-synced delay ran at the loop's tempo there."""
    if getattr(s, "song_edit_track", None) is None:
        return s.arrangement
    return replace(s.arrangement, **song_bridge.song_wide(s.song))


# /patch.json hands the keys' view back with this on it when the typing
# rows play one layer each (rowsounds.js), and keys.js sends that view with
# every /note: the two routes then read one set of lanes
ROWS = ":rows"


def key_lanes(s, view: str) -> list[Lane]:
    """What a key sounds on for `view`: its ▶ set (`audible_layers`,
    `for_keys`) — or, for a view ending in `ROWS`, every unmuted slot that
    holds a sound, a plain one playing its own notes included: there a
    typing row is a layer's own keyboard, and the browser sends each note
    to one lane of this set (livefx.js `post`). A follower keeps its
    octave; solo is not read (a row names its layer outright)."""
    if not view.endswith(ROWS):
        return audible_layers(s, view or "editor", for_keys=True)
    return [
        Lane(
            i,
            int(lay["follow"].get("octave", 0)) if s.follows(i) else 0,
            i == s.active_layer,
        )
        for i, lay in enumerate(s.layers)
        if not lay.get("muted") and (i == s.active_layer or lay.get("patch"))
    ]


def key_voices(
    s, lanes: list[Lane], bpm: float | None = None
) -> list[tuple[int, Patch, int, float]]:
    """What a key sounds on: (0-based slot, patch with synced rates
    resolved, octave, gain) per lane of `audible_layers(..., for_keys=True)`
    — the edited slot's live patch, every other slot's stored one. The
    worklet stack (`live_stack`) and the WAV fallback (`/note`) both read
    this, so they sound the same set. `bpm`: another tempo than the keys'
    own (`lane_arr`)."""
    bpm = bpm or keys_bpm(s)
    out = []
    for ln in lanes:
        lay = s.layers[ln.slot]
        # a copy of the live patch: /note renders it outside the lock
        p = replace(s.patch) if ln.edited else Patch.from_dict(lay["patch"])
        out.append(
            (ln.slot, at_bpm(p, bpm), ln.octave or 0, float(lay.get("gain", 1.0)))
        )
    return out


def voices_key(voices, edited: int, tuning: str = "12-TET") -> str:
    """The X-Patch-Key of a key rendered over `voices`: the patch's own
    `render.patch_key` when the edited slot sounds alone at its pitch and
    unity gain in 12-TET (every single-layer session keeps its key
    renders), else a hash of the whole stack and its tuning."""
    tuned = [] if tuning == "12-TET" else [tuning]
    if len(voices) == 1 and not tuned:
        slot, p, octave, gain = voices[0]
        if slot == edited and octave == 0 and gain == 1.0:
            return patch_key(p)
    blob = json.dumps(
        [[slot, patch_key(p), octave, gain] for slot, p, octave, gain in voices] + tuned
    )
    return hashlib.sha1(blob.encode()).hexdigest()[:12]


def _hand_side(s) -> Stack | None:
    """The stack set aside (`state/hands.py`), whichever hand it is, while
    the keys play it."""
    kept = s.hand_stack() if s.hand_on and s.song_edit_track is None else None
    return None if kept is None else Stack(kept)


def _keyed(units) -> list[dict]:
    """A chain without the units timed on the transport, which a key alone
    cannot place."""
    return [u for u in units or [] if u["kind"] not in TRANSPORT]


def hand_voices(
    s, bpm: float | None = None
) -> list[tuple[tuple[int, Patch, int, float], list]]:
    """The other hand's lanes as rendered keys play them: (voice, FX units)
    a lane, its edited lane first (livefx.js pairs a lane with its node by
    that order, so a hand keeps its nodes when the other one is edited), the
    slot numbered on from the live stack's (`limits.LAYER_SLOTS` + its own),
    synced rates resolved. None while the keyboard plays one sound.

    A lane's units are its own and then its stack's master chain (each lane
    through it, not their sum), less the transport's (`_keyed`). The stack's
    own ▶ set for keys, `StudioState.lanes`' rules."""
    side, out = _hand_side(s), []
    if side is None:
        return out
    lanes = side.lanes(bench=True, focus=bool(side.layer_focus), keys=True)
    for ln in sorted(lanes, key=lambda ln: ln.slot != side.active_layer):
        lay = side.layers[ln.slot]
        if not lay.get("patch"):
            continue
        p = at_bpm(Patch.from_dict(lay["patch"]), bpm or keys_bpm(s))
        gain = float(lay.get("gain", 1.0))
        units = _keyed([*(lay.get("fx") or []), *side.fx_master])
        out.append(((LAYER_SLOTS + ln.slot, p, ln.octave or 0, gain), units))
    return out


def note_keys(s, lanes: list[Lane], bpm: float | None = None) -> dict[str, str]:
    """The `note_key` of everything a key may play from a render, at `bpm`
    (None: the keys' own tempo): "" the whole key's, and each pre-rendered
    lane's by its slot, the other hand's too. Two tempos give one answer for
    a sound that holds nothing synced."""
    arr = keys_arr(s)
    at = lane_arr(arr, bpm)
    voices = key_voices(s, lanes, bpm)
    out = {"": voices_key(voices, s.active_layer, arr.tuning)}
    for v in voices:
        units = s.layers[v[0]].get("fx") or []
        if v[0] != s.active_layer and lane_mode(units) == "buffer":
            out[str(v[0] + 1)] = lane_key(v, units, at)
    for v, units in hand_voices(s, bpm):
        out[str(v[0] + 1)] = lane_key(v, units, at)
    return out


def hand_layers(s, drums: bool, all_live: bool = False, beat=None) -> list[dict]:
    """`hand_voices` as /patch.json's lanes, marked `hand`: livefx.js sends
    them the other hand's notes alone. The hand's edited lane is live
    (`mode`), as the other's is, when the voice and every unit of its chain
    can be: its own units here, its hand's master chain beside the lanes
    (`live_stack`'s `hand_master`). Any other — and the edited one where it
    cannot — is a pre-rendered lane with the master chain in its units, and
    blocks nothing: a hand never takes the live voice from the other."""
    side, arr, out = _hand_side(s), keys_arr(s), []
    for voice, units in hand_voices(s):
        slot, p, octave, gain = voice
        own = _keyed(side.layers[slot - LAYER_SLOTS].get("fx"))
        live_ok = not worklet.blockers(p) and not offline_units(units)
        edited = slot - LAYER_SLOTS == side.active_layer
        live = live_ok and (edited or lane_mode(own, all_live) == "live")
        out.append(
            {
                **p.to_json(),
                "hand": True,
                "slot": slot + 1,
                "octave": octave,
                "gain": gain,
                "fx": live_chain(own if live else units, beat or arr, drums),
                "mode": "live" if live else "buffer",
                "live_ok": live_ok,
                "sampler_live": sampler.live_url(p),
                "piano_extras_live": sampler.extras_url(p),
                "wt_live": wavetables.live_url(p),
                "note_key": lane_key(voice, units, lane_arr(arr)),
            }
        )
    return out


def hand_master(s, drums: bool, beat=None) -> list[dict]:
    """The other hand's master chain: what its live lanes go through."""
    side = _hand_side(s)
    beat = beat or s.arrangement
    return live_chain(_keyed(side.fx_master), beat, drums) if side else []


def live_stack(
    s, lanes: list[Lane], drums: bool, all_live: bool = False, beat=None
) -> dict:
    """/patch.json's picture of what a key sounds through — `lanes`, the
    view's `audible_layers(..., for_keys=True)`, the very predicate its ▶
    renders by: whether the edited slot sounds (`heard`) and at which
    `octave`, its FX and gain; every other lane (the main lane and the
    followers — never a plain slot playing its own notes) as its own patch,
    `slot`/`octave`/`gain`/`fx`; the master chain — plus the one verdict
    piano.js reads, `worklet_ok`, true only when the live voice plays
    every lane and every chain. `worklet_blockers` says what fails it: a
    field name for the edited patch, `layer<N>:<field>` for another
    slot's, `fx:<kind>` for an offline unit anywhere. A muted or
    soloed-out slot blocks nothing: it isn't played. Each other lane's
    `mode` (`lane_mode`): "buffer" lanes play pre-rendered notes filed
    under `note_key` and block nothing — `live_ok` says whether the
    worklet could stand in for one until its renders land — while "live"
    ones (and all of them with `all_live`) block as the edited slot does.
    `beat` is the arrangement the playing loop's beat is (every pass of it,
    its chances rolled: the kicks a sidechain ducks on), else the keys' own."""
    arr, act = keys_arr(s), s.active_layer
    beat = beat or arr
    voices = key_voices(s, lanes)
    heard = next((v for v in voices if v[0] == act), None)
    blockers: list[str] = []
    chains = [s.fx_master] if voices else []
    layers = []
    for voice in voices:
        slot, p, octave, gain = voice
        fx_units = s.layers[slot].get("fx") or []
        if slot == act:
            chains.append(fx_units)
            blockers += worklet.blockers(p)  # its synced rates resolved
            continue
        mine = [f"layer{slot + 1}:{b}" for b in worklet.blockers(p)]
        mine += [f"fx:{k}" for k in offline_units(fx_units)]
        mode = lane_mode(fx_units, all_live)
        if mode == "live":
            blockers += mine
        layers.append(
            {
                **p.to_json(),
                "slot": slot + 1,
                "octave": octave,
                "gain": gain,
                "fx": live_chain(fx_units, beat, drums),
                "mode": mode,
                "live_ok": not mine,
                "sampler_live": sampler.live_url(p),
                "piano_extras_live": sampler.extras_url(p),
                "wt_live": wavetables.live_url(p),
                "note_key": lane_key(voice, fx_units, lane_arr(arr)),
            }
        )
    blockers += [f"fx:{k}" for c in chains for k in offline_units(c)]
    active = s.layers[act]
    return {
        "worklet_ok": not blockers,
        "worklet_blockers": blockers,
        "heard": heard is not None,
        "slot": act + 1,
        "octave": heard[2] if heard else 0,
        "layers": layers + hand_layers(s, drums, all_live, beat),
        "hand_master": hand_master(s, drums, beat),
        # which hand the edited slot belongs to (None: one sound, every key)
        "hand": s.hand_live if s.hand_on and s.song_edit_track is None else None,
        "fx": live_chain(active.get("fx") or [], beat, drums),
        "gain": float(active.get("gain", 1.0)),
        "master": live_chain(s.fx_master, beat, drums),
        "bpm": arr.bpm,
        "note_key": voices_key(voices, act, arr.tuning),
    }


def _defaults(name: str) -> dict:
    return {
        k: v.default
        for k, v in inspect.signature(getattr(fx, name)).parameters.items()
        if v.default is not inspect.Parameter.empty
    }


# the pitch shifter's grain and its splice (how far a grain may move, the
# window, the bias): the pitch unit's, the auto-tune's and the harmonizer's
_SHIFTER = {
    "grain": fx.PITCH_GRAIN,
    "search": fx.PITCH_SEARCH,
    "window": fx.PITCH_WINDOW,
    "bias": fx.PITCH_BIAS,
}
# the pitch tracker's window and range, and the auto-tune's glide and hold
_TRACKER = {
    "track_window": fx.TRACK_WINDOW,
    "track_lo": fx.TRACK_LO,
    "track_hi": fx.TRACK_HI,
    "track_threshold": fx.TRACK_THRESHOLD,
    "track_floor": fx.TRACK_FLOOR,
    "glide": fx.AUTOTUNE_GLIDE,
    "hold": fx.AUTOTUNE_HOLD,
}


def _tape(kw: dict) -> dict:
    peak, top, low = fx.tape_filters(kw["bump"], kw["tone"])
    return {
        "tape_wow": fx.TAPE_WOW,
        "wander": fx._WANDER,
        "wander_norm": fx._WANDER_NORM,
        "hiss_level": fx.TAPE_HISS,
        "hiss_follow": fx.TAPE_HISS_FOLLOW,
        "peak": None if peak is None else [list(peak[0]), list(peak[1])],
        "top": [list(top[0]), list(top[1])],
        "low": [list(low[0]), list(low[1])],
    }


def _formant(kw: dict) -> dict:
    centres, q = fx.formant_bands()
    return {
        "centres": list(centres),
        "q": q,
        "taps": fx.formant_taps(kw["shift"]),
        "block": fx.FORMANT_BLOCK,
        "follow": fx.FORMANT_FOLLOW,
        "gain": fx.FORMANT_GAIN,
        "floor": fx.FORMANT_FLOOR,
    }


def _vocoder(kw: dict) -> dict:
    centres, q = fx.vocoder_bands(kw["bands"])
    return {
        "centres": list(centres),
        "q": q,
        "ratio": 2.0 ** (kw["shift"] / 12.0),
        "follow": fx.VOCODER_FX_FOLLOW,
        "tilts": list(fx.vocoder_tilts(centres)),
    }


def _amp(kw: dict) -> dict:
    filters = fx.amp_filters(
        *(kw[k] for k in ("tight", "bass", "mid", "treble", "cab"))
    )
    return {
        "filters": [[list(b), list(a)] for b, a in filters],
        "taps": list(WARP_TAPS),
        "split": fx.AMP_SPLIT,
        "bias": fx.AMP_BIAS,
        "couple": fx.AMP_COUPLE,
        "out": fx.AMP_LEVEL,
        "late": [fx.AMP_DOUBLE, fx.AMP_DOUBLE_WANDER],
        "wander": fx._WANDER,
        "wander_norm": fx._WANDER_NORM,
    }


# the FX2 units and the dynamics (fx2-worklet.js): what each
# needs past its resolved arguments — the engine's constants, its fixed
# filters' (b, a)
_FX2 = {
    "autofilter": lambda kw: {"smooth": fx.LFO_SMOOTH},
    "tremolo": lambda kw: {"smooth": fx.LFO_SMOOTH},
    "tape": _tape,
    "pingpong": lambda kw: {},
    "formant_shift": _formant,
    "freqshift": lambda kw: {"hilbert": fx.HILBERT_PAIR, "loop": fx.FREQSHIFT_LOOP},
    "exciter": lambda kw: {"bias": fx.EXCITER_BIAS},
    "vocoder_fx": _vocoder,
    # the dynamics: the crossovers (built in the browser at its own rate), the
    # followers' times, the thresholds; the transient shaper's detectors
    "ott": lambda kw: {
        "split": fx.OTT_SPLIT,
        "q": fx.OTT_Q,
        "times": fx.OTT_TIMES,
        "down": fx.OTT_DOWN,
        "up": fx.OTT_UP,
        "up_max": fx.OTT_UP_MAX,
    },
    "limiter": lambda kw: {},
    "transient": lambda kw: {
        "peak": fx.TRANSIENT_PEAK,
        "slow": fx.TRANSIENT_SLOW,
        "short": fx.TRANSIENT_SHORT,
        "long": fx.TRANSIENT_LONG,
        "smooth": fx.TRANSIENT_SMOOTH,
        "floor": fx.TRANSIENT_FLOOR,
        "scale": fx.TRANSIENT_SCALE,
        "top": fx.TRANSIENT_MAX / fx.TRANSIENT_SCALE,
    },
    # the multiband drive: the OTT's crossovers, the drive's shapes' constants
    "mbdrive": lambda kw: {
        "split": fx.OTT_SPLIT,
        "q": fx.OTT_Q,
        "fuzz_bias": fx.FUZZ_BIAS,
        "fuzz_gain": fx.FUZZ_GAIN,
        "tube_even": fx.TUBE_EVEN,
    },
    "amp": _amp,
}


def live_chain(units, arr: Arrangement, drums: bool) -> list[dict]:
    """A stored chain as the live keys build it: each unit's resolved
    arguments (`fxrack.resolve_unit`, the same numbers the render uses),
    plus what the browser needs to reach it — the reverb's IR URL, the
    `beats` of a synced unit (what it is under a tempo that moves: the
    clock message's `tempo`, fx-worklet.js), the clock of a pump (seconds
    per beat trigger) or of a sidechain (the kick hits inside the drum
    loop: `arr` holds every pass it plays; none when the view renders no
    drums: the loop's sidechain ducks on nothing then too, `render.chain_arr`) — and a
    banded unit's band with the crossover it splits at (band-worklet.js)."""
    out: list[dict] = []
    for u in active(units):
        name, kw = resolve_unit(u, arr)
        # the factory's own defaults for what the rack doesn't expose
        # (a chorus's base delay, a phaser's stages): never retyped in JS
        unit = {"kind": u["kind"], **_defaults(name), **kw}
        if u["kind"] == "drive":  # the shapes' constants (effects.drive_shape)
            unit |= {
                "fuzz_bias": fx.FUZZ_BIAS,
                "fuzz_gain": fx.FUZZ_GAIN,
                "tube_even": fx.TUBE_EVEN,
            }
        elif (
            u["kind"] == "chorus"
        ):  # the ensemble's fast vibrato (effects._ensemble_read)
            unit |= {"ens_hz": fx.ENSEMBLE_HZ, "ens_ms": fx.ENSEMBLE_MS}
        elif u["kind"] == "reverb":
            unit["ir"] = f"/fx/ir.wav?decay={kw['decay']:.6g}&size={kw['size']:.6g}"
            if (kw["predelay"], kw["damping"]) != (0.02, 0.35):  # the deeper reverb's
                unit["ir"] += (
                    f"&predelay={kw['predelay']:.6g}&damping={kw['damping']:.6g}"
                )
        elif u["kind"] == "plate":
            unit["ir"] = (
                f"/fx/ir.wav?kind=plate&decay={kw['decay']:.6g}"
                f"&tone={kw['tone']:.6g}&predelay={kw['predelay']:.6g}"
            )
        elif u["kind"] == "convolve":
            # its IR as the loop plays it (`effects.convolve_ir`); none here:
            # no IR and mix 0 — the dry pass the loop is, exactly
            cuts = (float(kw["predelay"]), float(kw["lowcut"]), float(kw["highcut"]))
            room = fx._convolve_room((str(kw["ir"]), *cuts, fx.SR))
            unit["ir"] = (
                None
                if room is None
                else f"/fx/ir.wav?kind=clip&id={kw['ir']}&predelay={kw['predelay']:.6g}"
                f"&lowcut={kw['lowcut']:.6g}&highcut={kw['highcut']:.6g}"
            )
            unit["mix"] = 0.0 if room is None else kw["mix"]
        elif u["kind"] == "spring":
            unit["ir"] = (
                f"/fx/ir.wav?kind=spring&decay={kw['decay']:.6g}"
                f"&tone={kw['tone']:.6g}&drip={kw['drip']:.6g}"
            )
        elif u["kind"] in ("delay", "tape_echo", "pingpong"):
            if kw.get("insert") == "freqshift":
                unit["hilbert"] = fx.HILBERT_PAIR
            if u["kind"] == "tape_echo":
                unit |= {
                    "wander": fx._WANDER,
                    "wander_norm": fx._WANDER_NORM,
                    "tape_wow": fx.TAPE_WOW,
                    "tape_tone": fx.TAPE_TONE,
                }
        elif u["kind"] == "doubler":  # their wander's sines
            unit |= {
                "wander": fx._WANDER,
                "wander_norm": fx._WANDER_NORM,
                "adt_wobble": fx.ADT_WOBBLE,
                "adt_level": fx.ADT_LEVEL,
            }
        elif u["kind"] == "rotary":  # the cabinet's constants
            unit |= {
                "crossover": fx.ROTARY_CROSSOVER,
                "horn": fx.ROTARY_HORN,
                "drum": fx.ROTARY_DRUM,
                "mic": fx.ROTARY_MIC,
                "min_delay": fx.ROTARY_MIN_DELAY,
            }
        elif u["kind"] == "telephone":  # the band's Q, as the engine reckons it
            unit["q"] = fx.bandwidth_q(kw["width"])
        elif u["kind"] == "pitch":  # the ratio as the engine's, and its grain
            unit |= {"ratio": 2.0 ** (kw["semis"] / 12.0), **_SHIFTER}
        elif u["kind"] in ("autotune", "harmony"):  # the shifter, the tracker
            unit |= {**_SHIFTER, **_TRACKER}
            if u["kind"] == "harmony":
                unit["steps"] = list(fx.HARMONY_STEPS)
        elif u["kind"] == "vox_comp":
            unit["knee"] = fx.VOX_KNEE
        elif u["kind"] == "deess":
            unit |= {
                "ratio": fx.DEESS_RATIO,
                "attack": fx.DEESS_ATTACK,
                "release": fx.DEESS_RELEASE,
            }
        elif u["kind"] == "vgate":
            unit["attack"] = fx.VGATE_ATTACK
        elif u["kind"] == "reverse":  # fx3-worklet.js: the engine's cap
            unit["fb_max"] = fx.REVERSE_MAX_FEEDBACK
        elif u["kind"] == "hall":  # fx3-worklet.js: the engine's constants
            unit |= {
                "lines": list(fx.HALL_LINES),
                "diffuse": [list(d) for d in fx.HALL_DIFFUSE],
                "top": fx.HALL_TOP,
                "damp_oct": fx.HALL_DAMP_OCT,
                "window": fx.HALL_WINDOW,
                "gain": fx.HALL_GAIN,
                "damp_comp": fx.HALL_DAMP_COMP,
                "duck_ref": fx.HALL_DUCK_REF,
                "duck_attack": fx.HALL_DUCK_ATTACK,
            }
        elif u["kind"] == "freeze":  # fx3-worklet.js: the engine's constants
            unit |= {
                "follow": fx.FREEZE_FOLLOW,
                "fade": fx.FREEZE_FADE,
                "end_db": fx.FREEZE_END_DB,
            }
        elif u["kind"] in ("resonator", "rezsynth"):
            unit["ratios"] = list(
                fx.RESONATOR_RATIOS.get(kw["chord"], fx.RESONATOR_RATIOS["minor"])
            )
        elif u["kind"] == "utility":  # bass mono's crossover Q (band-worklet.js)
            unit["xover_q"] = fx.UTILITY_Q
        elif u["kind"] in _FX2:  # the FX2 units' constants (fx2-worklet.js)
            unit |= _FX2[u["kind"]](kw)
        elif u["kind"] == "pump":
            unit["beats"] = max(0.25, float(kw.pop("beats")))
            unit["period"] = unit["beats"] * 60.0 / arr.bpm
        elif u["kind"] == "sidechain":
            # the kicks the render ducks on (`fxrack.kick_steps`): one kept,
            # hidden, past a shrunk drum grid plays in no loop, and a muted
            # or soloed-out kick row leaves none
            hits, unit["loop"] = kick_loop(arr)
            unit["hits"] = sorted(hits) if drums else []
        if beats := synced_beats(u):
            unit["beats"] = beats
        if u.get("band"):  # its band (band-worklet.js): which, and the crossover
            unit |= {"band": u["band"], "band_split": fx.OTT_SPLIT, "band_q": fx.OTT_Q}
        out.append(unit)
    return out
