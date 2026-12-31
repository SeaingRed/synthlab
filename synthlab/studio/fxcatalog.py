"""The effects browser's catalogue: what each unit of `fxrack.FX_UNITS` is for,
in one line, what kind of effect it is, and what it suits. Every rack in the
studio adds from this one list (`fragments/fx_browser.html`,
`static/fxbrowse.js`): a sound's layers, a drum, the drum bus, an audio
track, one take, a mixer return, the live vocal chain, the booth, the master.

Data for a menu: nothing here is read by a render, and no key holds it. A
unit missing from the table is listed under "Other" with no line
(tests/studio/test_fx_browser.py fails on it, so it gets one).
"""

# ruff: noqa: E501 (a line a unit: a table)
from __future__ import annotations

from functools import cache

from . import fxart
from .fxrack import CHAIN_PRESETS, FX_UNITS, chain_browser

GROUPS: dict[str, str] = {
    "space": "Reverb & echo",
    "voice": "Voice",
    "drive": "Drive & colour",
    "dynamics": "Dynamics",
    "tone": "Tone & width",
    "motion": "Movement",
    "tuned": "Tuned & spectral",
    "time": "Chop & freeze",
}
# what a rack is on (`data-for` on its adder), and how "Suggested" names it
FOR: dict[str, str] = {
    "voice": "a voice",
    "drums": "drums",
    "synth": "a synth",
    "return": "a send",
    "master": "the whole mix",
}
# fmt: off
UNITS: dict[str, tuple[str, str, str]] = {
    # space
    "reverb": ("space", "voice drums synth return", "A room round the sound, from a closet to a hall."),
    "hall": ("space", "voice synth return", "A huge hall whose tail can climb an octave, or duck under the voice."),
    "plate": ("space", "voice drums return", "A bright studio plate: the classic vocal and snare reverb."),
    "spring": ("space", "drums synth return", "A guitar amp's spring tank, dripping and boingy."),
    "shimmer": ("space", "synth return", "A reverb that sings an octave above what you play."),
    "convolve": ("space", "voice drums synth return", "Any recording as the room: a stairwell, a car, a drum."),
    "delay": ("space", "voice drums synth return", "Repeats in time with the song, left and right."),
    "pingpong": ("space", "voice synth return", "Repeats that bounce from side to side."),
    "tape_echo": ("space", "voice drums synth return", "An old tape machine's echo: warm, dark and wobbling."),
    "reverse": ("space", "voice synth return", "Each phrase played back to front behind itself."),
    # voice
    "autotune": ("voice", "voice", "Pulls singing onto the notes of the key: gentle, or hard and robotic."),
    "harmony": ("voice", "voice", "One or two more singers, in key with the first."),
    "vocoder_fx": ("voice", "voice drums", "The voice speaks through a synth chord: the robot."),
    "formant_shift": ("voice", "voice", "A bigger or smaller singer, the notes unchanged."),
    "pitch": ("voice", "voice drums", "Everything up or down in semitones, at the same speed."),
    "doubler": ("voice", "voice synth", "A second take a few ms late, panned apart."),
    "vox_comp": ("voice", "voice", "Evens a voice out so every word is heard."),
    "deess": ("voice", "voice", "Softens harsh s and t sounds."),
    "vgate": ("voice", "voice drums", "Silence between the words, or between the hits."),
    "telephone": ("voice", "voice drums", "Down a phone line: thin, narrow, close."),
    # drive
    "drive": ("drive", "drums synth voice", "Warmth to fuzz: soft, hard, fuzz or valve."),
    "mbdrive": ("drive", "drums synth", "Drives lows, mids and highs each by its own amount."),
    "amp": ("drive", "synth voice", "A guitar amp and its speaker, clean to screaming."),
    "clip": ("drive", "drums master", "Shaves the peaks: louder, with an edge."),
    "bitcrush": ("drive", "drums voice synth", "Fewer bits, a lower rate: an old sampler, or a wreck."),
    "fold": ("drive", "synth", "Folds the wave back on itself: bright and metallic."),
    "tape": ("drive", "drums synth voice", "A tape machine: wow, flutter, hiss, rounded peaks."),
    "vinyl": ("drive", "drums synth", "Crackle, dust and a worn turntable."),
    "exciter": ("drive", "voice synth master", "New top end for a dull sound."),
    # dynamics
    "compress": ("dynamics", "drums synth master", "Turns the loud parts down, so the rest comes up."),
    "ott": ("dynamics", "synth drums", "Squashed hard in three bands: loud, bright, modern."),
    "transient": ("dynamics", "drums", "More snap on each hit, or less; longer tails, or shorter."),
    "limiter": ("dynamics", "master drums", "A ceiling nothing gets over: loud and safe."),
    "sidechain": ("dynamics", "synth", "Ducks out of the way of the kick."),
    "pump": ("dynamics", "synth return", "Breathes on every beat, kick or no kick."),
    # tone
    "eq": ("tone", "voice drums synth master", "Lows, a movable middle, and highs, up or down."),
    "lowpass": ("tone", "synth drums", "Takes the top off: darker, further away."),
    "highpass": ("tone", "voice synth return", "Takes the bottom out: clears room for the bass."),
    "width": ("tone", "synth master", "Wider than the speakers, or down to mono."),
    "utility": ("tone", "drums synth master", "Level, pan, width, mono lows, a flipped side."),
    # motion
    "chorus": ("motion", "synth voice", "Several wavering copies: thick, wide and soft."),
    "flanger": ("motion", "synth drums", "A jet sweeping through the sound."),
    "phaser": ("motion", "synth", "Slow swirling notches: electric pianos, pads."),
    "tremolo": ("motion", "synth", "Level in waves, or from side to side."),
    "rotary": ("motion", "synth voice", "A spinning organ speaker, slow or fast."),
    "autofilter": ("motion", "synth drums", "A filter that opens by itself, or on each note (wah)."),
    "gate": ("motion", "synth voice", "Chops a held sound into a rhythm you draw."),
    "freqshift": ("motion", "drums synth", "Slides every frequency by the same Hz: bells, spirals."),
    # tuned
    "resonator": ("tuned", "drums voice synth", "Tuned strings that ring with whatever hits them."),
    "rezsynth": ("tuned", "drums voice", "Makes any sound play a chord in the song's key."),
    "harm_bands": ("tuned", "drums voice synth", "Keeps only what is in key: noise turns into music."),
    "comb": ("tuned", "drums synth", "One metallic, tube-like resonance."),
    "ringmod": ("tuned", "drums voice synth", "Clangs and robots: the sound times a tone."),
    # time
    "beat_repeat": ("time", "drums voice synth", "Catches a slice and stutters it, in time."),
    "stop": ("time", "drums synth master", "The tape machine switched off: down it winds."),
    "freeze": ("time", "voice synth", "Holds the end of each note as an endless pad."),
    "granular": ("time", "synth voice", "Breaks the sound into a cloud of tiny grains."),
}
# fmt: on
# a chain's heading -> the racks it is suggested on
_CHAIN_FOR = {"vocal": "voice", "master": "master", "keys": "synth", "space": "return"}
_DRUM_CHAINS = frozenset(
    ("drum_punch", "boom_bap_crunch", "gated_verb", "hard_kick_drive", "crush_bus")
)


@cache
def browser() -> dict:
    """What the browser lists: the units by group (key, label, line, the
    racks each suits, its picture at the defaults) and every chain, with
    the kinds it holds (a rack that cannot run one is not offered it)."""
    groups = {**GROUPS, "other": "Other"}
    units = []
    for kind, spec in FX_UNITS.items():
        group, fits, line = UNITS.get(kind, ("other", "", ""))
        rest = {name: d for name, (_lo, _hi, d) in spec.get("params", {}).items()}
        units.append(
            {
                "kind": kind,
                "label": spec["label"],
                "group": group,
                "for": fits,
                "line": line,
                "picture": fxart.picture(kind, rest),
            }
        )
    chains = chain_browser()
    for rows in chains["by_group"].values():
        for r in rows:
            fits = _CHAIN_FOR.get(r["group"], "")
            if r["key"] in _DRUM_CHAINS:
                fits += " drums"
            r["for"] = fits.strip()
            r["kinds"] = " ".join(
                sorted({u["kind"] for u in CHAIN_PRESETS[r["key"]]["units"]})
            )
    return {
        "units": {g: [u for u in units if u["group"] == g] for g in groups},
        "groups": groups,
        "chains": chains,
        "for": FOR,
        "count": len(units),
    }
