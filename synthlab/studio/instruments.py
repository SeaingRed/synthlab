"""The sampled instruments' sounds: three grands on the Core keys shelf
(studio docs/sampler-and-clips.md, "The grand piano").

Each is a sampler sound that plays `sampler_instrument` "salamander" (the
downloaded piano, `synthlab.kits.piano`): osc 1 alone, an instant attack,
sustain 1 (the recording's own decay is the note's while the key is down)
and a damper-like release. "Grand Piano" is the recording as it is; "Soft
Grand" closes a low-pass over it and puts it in a room; "Bright Grand"
lifts its presence and top.

They are not recipes (`recipes.RECIPES`): a recipe is measured by rendering
it (`tools/refresh_sound_meta.py`), and nothing may render the piano on a
machine that has not downloaded it. So a card's numbers (spectrum,
centroid, brightness: `recipes.measure_all`'s, a C4 note at full velocity
through its FX, the brightness ranked among the recipes) were measured once
on the real piano and are written here; measure again after changing one.
At C4 a piano's centroid sits near its fundamental, so the three differ
little there (466 / 515 / 560 Hz, with their extras on) and more in the top bands.
`sounds.SOURCES["instrument"]` finds them; `recipes.CORE_SHELF` lists them
as "instrument:<name>"."""

from __future__ import annotations

import copy

from ..synth import Patch

REF = "instrument:"

_BASE = {
    "osc1": "sampler",
    "osc1_level": 1.0,
    "osc2": None,
    "sampler_instrument": "salamander",
    "filter_type": "none",
    "key_track": 0.0,
    "filter_env": 0.0,
    "attack": 0.001,
    "decay": 0.2,
    "sustain": 1.0,
    "release": 0.35,
    # its extras, at Salamander's own levels: the retuned tuning, the key
    # coming up, the strings ringing on, the pedal (live keys)
    "piano_tuning": "retuned",
    "piano_release": 1.0,
    "piano_resonance": 1.0,
    "piano_pedal": 1.0,
}

SOUNDS: list[dict] = [
    {
        "name": "Grand Piano",
        "how": "a concert grand, sampled in sixteen velocity layers: "
        "the recording as it is",
        "tags": ["keys", "piano"],
        "patch": {**_BASE, "name": "Grand Piano"},
        "main_fx": [],
        "centroid": 515,
        "brightness": 0.503,
        "spectrum": [
            1.0,
            1.0,
            1.0,
            1.0,
            1.0,
            1.0,
            0.997,
            0.889,
            1.0,
            0.85,
            0.858,
            1.0,
            1.0,
            1.0,
            1.0,
            1.0,
            1.0,
            1.0,
            0.805,
            0.727,
            0.347,
            0.052,
            0.0,
            0.0,
        ],
    },
    {
        "name": "Soft Grand",
        "how": "the grand under a gentle low-pass that follows the key and "
        "darkens as you play softer, in a small warm room",
        "tags": ["keys", "piano"],
        "patch": {
            **_BASE,
            "name": "Soft Grand",
            "filter_type": "lowpass",
            "cutoff": 1100.0,
            "resonance": 0.0,
            "key_track": 0.5,
            "vel_tone": 0.35,
            "release": 0.45,
        },
        "main_fx": [
            {
                "kind": "reverb",
                "params": {"decay": 1.6, "mix": 0.2, "size": 0.5, "damping": 0.6},
            }
        ],
        "centroid": 466,
        "brightness": 0.461,
        "spectrum": [
            1.0,
            1.0,
            1.0,
            1.0,
            1.0,
            1.0,
            1.0,
            1.0,
            1.0,
            1.0,
            1.0,
            1.0,
            1.0,
            1.0,
            1.0,
            1.0,
            0.822,
            0.773,
            0.393,
            0.211,
            0.0,
            0.0,
            0.0,
            0.0,
        ],
    },
    {
        "name": "Bright Grand",
        "how": "the grand with its presence and top lifted: a pop and "
        "rock piano that cuts through a mix",
        "tags": ["keys", "piano"],
        "patch": {**_BASE, "name": "Bright Grand", "release": 0.3},
        "main_fx": [
            {
                "kind": "eq",
                "params": {
                    "mid_freq": 2500.0,
                    "mid_gain": 4.0,
                    "mid_q": 0.7,
                    "high": 6.0,
                },
            }
        ],
        "centroid": 560,
        "brightness": 0.534,
        "spectrum": [
            1.0,
            1.0,
            1.0,
            1.0,
            1.0,
            1.0,
            0.994,
            0.868,
            1.0,
            0.844,
            0.858,
            1.0,
            1.0,
            1.0,
            1.0,
            1.0,
            1.0,
            1.0,
            0.859,
            0.777,
            0.407,
            0.127,
            0.0,
            0.0,
        ],
    },
]
_BY_NAME = {e["name"]: e for e in SOUNDS}
SOUNDS_BY = {REF + e["name"]: e for e in SOUNDS}  # by shelf ref


def get(name: str) -> dict | None:
    return _BY_NAME.get(name)


def patch(entry: dict) -> Patch:
    return Patch.from_dict(entry["patch"])


def chain(entry: dict) -> dict:
    """The format-2 extras a Use loads (as `recipes.recipe_chain`): its FX,
    no curves; `layers` None, so the session's other lanes stay."""
    from . import schema

    raw = {
        "patch": entry["patch"],
        "layers": [],
        "main_fx": entry["main_fx"],
        "curves": {},
    }
    out = schema.conform(copy.deepcopy(raw), schema.nodes().PRESET_V2)
    out.pop("patch", None)
    out["layers"] = None
    return out


def card(entry: dict) -> dict:
    """The Core shelf's card for one (as `recipes.core_cards` draws one)."""
    return {
        "name": entry["name"],
        "tags": list(entry["tags"]),
        "how": entry["how"],
        "layered": False,
        "fx": [u["kind"] for u in entry["main_fx"]],
        "variants": [],
        "spectrum": list(entry["spectrum"]),
        "centroid": entry["centroid"],
        "brightness": entry["brightness"],
        "kind": "instrument",
    }
