"""The keys shelf's own knobs (studio docs/sounds-and-breeding.md, "Sound
macros and variants"): for each of the 28 Core keys sounds, its macros in
plain values, the variants made of them, and what the mod wheel does.

Data only: `recipes.py` applies it to the entries of the same names
(`_with_knobs`), reading each knob's centre off the sound itself
(`soundmacros.author`). A target is `(param, lo, hi)` or `("fx", i, name,
lo, hi)` — unit `i` of the recipe's own rack: **no unit is ever added for a
knob**, so a sound without a room unit has no Room knob, and one without a
chorus, a tremolo, a phaser, a rotor, unison or a second voice has no
Width. The Church Organ's Drive is "Swell" (its attack); the two clavs,
which have no room, take "Snap" (the filter envelope) and "Wah" (the
auto-filter's depth). The Jazz Organ has no Drive: through its rotor any
drive put a DC offset on it past the bar every recipe holds.

The mod wheel is one route in slot 1 (`WHEEL`, by family): the tine and
reed pianos' tremolo, the organs' and the reeds' vibrato, the pianos' cutoff
(the harpsichord's tremolo: its cutoff sits at the route's ceiling), the
bell keys with no filter their FM brightness, the clavs' filter envelope.
At wheel 0 a route adds nothing, so the sound at rest is the sound.

The playing feel (`feel`, by family; docs/engine.md, "Playing feel"): how
far a soft strike darkens and slows, how much a repeat varies, the key's
noise coming up and the strings the pedal lets ring. The pianos respond
most and resonate most; the tine and reed pianos a little less; the clavs
and the harpsichord answer with their jack's click; the bells barely
darken and never resonate; the organs never darken or slow (a drawbar
has no velocity) and keep a faint key click; the reeds a soft valve."""

from __future__ import annotations

# (macros, wheel destination); variants are made from the knobs' names
KNOBS: dict[str, tuple[list[tuple], str]] = {
    "Tine EP": (
        [
            ("Tone", [("cutoff", 1700.0, 12000.0), ("fm4_level4", 0.0, 0.6)]),
            ("Room", [("fx", 2, "mix", 0.0, 0.6)]),
            ("Drive", [("drive", 1.0, 3.0)]),
            ("Width", [("fx", 1, "mix", 0.0, 0.7)]),
        ],
        "tremolo_depth",
    ),
    "Reed EP": (
        [
            ("Tone", [("cutoff", 1300.0, 10000.0), ("fm4_level4", 0.0, 0.45)]),
            ("Room", [("fx", 1, "mix", 0.0, 0.55)]),
            ("Drive", [("drive", 1.0, 3.2)]),
        ],
        "tremolo_depth",
    ),
    "FM Bell EP": (
        [
            ("Tone", [("cutoff", 2700.0, 16000.0), ("fm4_level4", 0.1, 0.8)]),
            ("Room", [("fx", 2, "mix", 0.0, 0.6)]),
            ("Drive", [("drive", 1.0, 2.5)]),
            ("Width", [("fx", 1, "mix", 0.0, 0.8)]),
        ],
        "tremolo_depth",
    ),
    "Funk Clav": (
        [
            ("Tone", [("cutoff", 800.0, 7000.0)]),
            ("Snap", [("filter_env", 1000.0, 6000.0)]),
            ("Drive", [("fx", 1, "amount", 1.0, 3.0)]),
        ],
        "filter_env",
    ),
    "House Organ": (
        [
            ("Tone", [("cutoff", 2000.0, 14000.0), ("fm4_level4", 0.0, 0.8)]),
            ("Room", [("fx", 2, "mix", 0.0, 0.55)]),
            ("Drive", [("drive", 1.0, 3.0)]),
            ("Width", [("fx", 1, "mix", 0.0, 0.7)]),
        ],
        "vibrato_depth",
    ),
    "Drawbar Organ": (
        [
            ("Tone", [("cutoff", 2300.0, 16000.0)]),
            ("Room", [("fx", 1, "mix", 0.0, 0.55)]),
            ("Drive", [("drive", 1.0, 3.0)]),
        ],
        "vibrato_depth",
    ),
    "Harpsichord": (
        [
            ("Tone", [("cutoff", 3000.0, 16000.0)]),
            ("Room", [("fx", 1, "mix", 0.0, 0.55)]),
            ("Drive", [("drive", 1.0, 2.5)]),
            ("Width", [("osc2_detune", 0.0, 8.0)]),
        ],
        "tremolo_depth",
    ),
    "Music Box": (
        [
            ("Tone", [("fm4_level4", 0.0, 0.45), ("fm4_level2", 0.0, 1.0)]),
            ("Room", [("fx", 2, "mix", 0.0, 0.7)]),
            ("Drive", [("drive", 1.0, 2.5)]),
        ],
        "fm4_level4",
    ),
    "Celesta": (
        [
            ("Tone", [("fm_index", 0.3, 4.5)]),
            ("Room", [("fx", 1, "mix", 0.0, 0.65)]),
            ("Drive", [("drive", 1.0, 2.5)]),
            ("Width", [("osc2_detune", 0.0, 10.0)]),
        ],
        "fm_index",
    ),
    "Dusty Keys": (
        [
            ("Tone", [("cutoff", 1100.0, 8000.0), ("fm4_level4", 0.0, 0.5)]),
            ("Room", [("fx", 4, "mix", 0.0, 0.6)]),
            ("Drive", [("fx", 1, "drive", 0.0, 18.0)]),
        ],
        "tremolo_depth",
    ),
    "Rotary Organ": (
        [
            ("Tone", [("cutoff", 1700.0, 12000.0)]),
            ("Room", [("fx", 1, "mix", 0.0, 0.6)]),
            ("Drive", [("drive", 1.0, 2.0)]),
            ("Width", [("fx", 0, "speed", 0.0, 0.75)]),
        ],
        "vibrato_depth",
    ),
    "Felt Piano Keys": (
        [
            ("Tone", [("cutoff", 700.0, 6000.0)]),
            ("Room", [("fx", 2, "mix", 0.0, 0.65)]),
            ("Drive", [("fx", 1, "drive", 0.0, 18.0)]),
            ("Width", [("unison_spread", 0.0, 0.9)]),
        ],
        "cutoff",
    ),
    "Soft Tine EP": (
        [
            ("Tone", [("cutoff", 1100.0, 9000.0), ("fm4_level4", 0.0, 0.4)]),
            ("Room", [("fx", 2, "mix", 0.0, 0.6)]),
            ("Drive", [("drive", 1.0, 2.5)]),
            ("Width", [("fx", 1, "depth", 0.0, 0.9)]),
        ],
        "tremolo_depth",
    ),
    "Stage Tine EP": (
        [
            ("Tone", [("cutoff", 2300.0, 16000.0), ("fm4_level4", 0.1, 0.8)]),
            ("Room", [("fx", 2, "mix", 0.0, 0.5)]),
            ("Drive", [("drive", 1.0, 3.5)]),
        ],
        "tremolo_depth",
    ),
    "Phased Tine EP": (
        [
            ("Tone", [("cutoff", 1700.0, 12000.0), ("fm4_level4", 0.0, 0.6)]),
            ("Room", [("fx", 2, "mix", 0.0, 0.55)]),
            ("Drive", [("drive", 1.0, 2.5)]),
            ("Width", [("fx", 1, "mix", 0.0, 0.9)]),
        ],
        "tremolo_depth",
    ),
    "Amp Reed EP": (
        [
            ("Tone", [("cutoff", 1500.0, 11000.0), ("fm4_level4", 0.0, 0.45)]),
            ("Room", [("fx", 3, "mix", 0.0, 0.55)]),
            ("Drive", [("fx", 0, "amount", 1.0, 7.0)]),
            ("Width", [("fx", 2, "depth", 0.0, 0.9)]),
        ],
        "tremolo_depth",
    ),
    "Electric Grand": (
        [
            ("Tone", [("cutoff", 2300.0, 16000.0)]),
            ("Room", [("fx", 2, "mix", 0.0, 0.5)]),
            ("Drive", [("drive", 1.0, 2.5)]),
            ("Width", [("fx", 1, "mix", 0.0, 0.8)]),
        ],
        "cutoff",
    ),
    "Upright Piano": (
        [
            ("Tone", [("cutoff", 800.0, 7000.0)]),
            ("Room", [("fx", 2, "mix", 0.0, 0.5)]),
            ("Drive", [("drive", 1.0, 2.2)]),
            ("Width", [("osc2_detune", 0.0, 10.0)]),
        ],
        "cutoff",
    ),
    "Honky-Tonk Piano": (
        [
            ("Tone", [("cutoff", 2000.0, 14000.0)]),
            ("Room", [("fx", 2, "mix", 0.0, 0.5)]),
            ("Drive", [("drive", 1.0, 2.5)]),
            ("Width", [("osc2_detune", 4.0, 28.0)]),
        ],
        "cutoff",
    ),
    "Toy Piano": (
        [
            ("Tone", [("fm4_level4", 0.0, 0.45), ("fm4_level2", 0.0, 1.0)]),
            ("Room", [("fx", 2, "mix", 0.0, 0.6)]),
            ("Drive", [("drive", 1.0, 2.5)]),
        ],
        "fm4_level4",
    ),
    "Jazz Organ": (
        [
            ("Tone", [("cutoff", 2000.0, 14000.0), ("fm4_level4", 0.2, 1.0)]),
            ("Room", [("fx", 2, "mix", 0.0, 0.5)]),
            ("Width", [("fx", 1, "speed", 0.0, 1.0)]),
        ],
        "vibrato_depth",
    ),
    "Gospel Organ": (
        [
            ("Tone", [("cutoff", 2700.0, 16000.0)]),
            ("Room", [("fx", 2, "mix", 0.09, 0.55)]),
            ("Drive", [("drive", 1.0, 2.2)]),
            ("Width", [("fx", 0, "speed", 0.0, 1.0)]),
        ],
        "vibrato_depth",
    ),
    "Church Organ": (
        [
            ("Tone", [("cutoff", 2000.0, 14000.0)]),
            ("Room", [("fx", 1, "mix", 0.1, 0.8)]),
            ("Swell", [("attack", 0.02, 0.4)]),
            ("Width", [("osc2_detune", 0.0, 8.0)]),
        ],
        "vibrato_depth",
    ),
    "Combo Organ": (
        [
            ("Tone", [("cutoff", 1500.0, 11000.0)]),
            ("Room", [("fx", 1, "mix", 0.0, 0.5)]),
            ("Drive", [("drive", 1.0, 2.5)]),
            ("Width", [("osc2_detune", 0.0, 12.0)]),
        ],
        "vibrato_depth",
    ),
    "Harmonium": (
        [
            ("Tone", [("cutoff", 600.0, 5000.0)]),
            ("Room", [("fx", 2, "mix", 0.0, 0.5)]),
            ("Drive", [("drive", 1.0, 2.1)]),
            ("Width", [("osc2_detune", 0.0, 14.0)]),
        ],
        "vibrato_depth",
    ),
    "Musette Accordion": (
        [
            ("Tone", [("cutoff", 1000.0, 8000.0)]),
            ("Room", [("fx", 2, "mix", 0.0, 0.5)]),
            ("Drive", [("drive", 1.0, 2.1)]),
            ("Width", [("osc2_detune", 2.0, 26.0)]),
        ],
        "vibrato_depth",
    ),
    "Wah Clav": (
        [
            ("Tone", [("cutoff", 1000.0, 8000.0)]),
            ("Wah", [("fx", 1, "depth", 0.0, 6.0)]),
            ("Drive", [("fx", 2, "amount", 1.0, 6.0)]),
        ],
        "filter_env",
    ),
    "Poly Keys": (
        [
            ("Tone", [("cutoff", 500.0, 5000.0)]),
            ("Room", [("fx", 2, "mix", 0.0, 0.55)]),
            ("Drive", [("drive", 1.0, 3.0)]),
            ("Width", [("fx", 1, "mix", 0.0, 0.85)]),
        ],
        "vibrato_depth",
    ),
}

# the playing feel by family: (vel_tone, vel_attack, strike_var, rel_noise,
# rel_noise_tone, pedal_res)
_FAMILY = {
    "piano": (0.6, 0.15, 0.35, 0.3, 0.45, 0.4),
    "ep": (0.5, 0.2, 0.3, 0.25, 0.3, 0.25),
    "clav": (0.55, 0.0, 0.3, 0.35, 0.6, 0.0),
    "harpsichord": (0.15, 0.0, 0.3, 0.4, 0.65, 0.0),
    "bell": (0.4, 0.0, 0.25, 0.1, 0.7, 0.0),
    "organ": (0.0, 0.0, 0.1, 0.12, 0.75, 0.0),
    "reed": (0.0, 0.0, 0.15, 0.08, 0.3, 0.0),
    "synth": (0.4, 0.2, 0.2, 0.0, 0.4, 0.0),
}
_FAMILY_OF = {
    **dict.fromkeys(
        ["Felt Piano Keys", "Electric Grand", "Upright Piano", "Honky-Tonk Piano"],
        "piano",
    ),
    **dict.fromkeys(
        ["Tine EP", "Reed EP", "FM Bell EP", "Soft Tine EP", "Stage Tine EP"]
        + ["Phased Tine EP", "Amp Reed EP", "Dusty Keys"],
        "ep",
    ),
    **dict.fromkeys(["Funk Clav", "Wah Clav"], "clav"),
    "Harpsichord": "harpsichord",
    **dict.fromkeys(["Music Box", "Celesta", "Toy Piano"], "bell"),
    **dict.fromkeys(
        ["House Organ", "Drawbar Organ", "Rotary Organ", "Jazz Organ"]
        + ["Gospel Organ", "Church Organ", "Combo Organ"],
        "organ",
    ),
    **dict.fromkeys(["Harmonium", "Musette Accordion"], "reed"),
    "Poly Keys": "synth",
}
_FEEL_FIELDS = (
    "vel_tone", "vel_attack", "strike_var", "rel_noise", "rel_noise_tone", "pedal_res"
)  # fmt: skip


def feel(name: str) -> dict:
    """A keys sound's playing-feel fields (its family's), or {}."""
    fam = _FAMILY_OF.get(name)
    return dict(zip(_FEEL_FIELDS, _FAMILY[fam], strict=True)) if fam else {}


# how far the wheel moves its target, a fraction of the target's route span
WHEEL_AMOUNT = {
    "tremolo_depth": 0.5,
    "vibrato_depth": 0.25,
    "cutoff": 0.35,
    "filter_env": 0.4,
    "fm_index": 0.3,
    "fm4_level4": 0.4,
}

# a variant per knob end, in the order they are offered: (knob, value, name)
_VARIANT_OF = {
    "Tone": ((0.15, "Dark"), (0.85, "Bright")),
    "Room": ((0.9, "Roomy"),),
    "Drive": ((0.85, "Driven"),),
    "Width": ((0.9, "Wide"),),
}


def variants(names: list[str]) -> list[dict]:
    """Dark and Bright, then Roomy (or Driven when there is no room), then
    Wide when the sound has a Width: three or four."""
    out = []
    picks = ["Tone", "Room" if "Room" in names else "Drive", "Width"]
    for knob in picks:
        if knob not in names:
            continue
        for value, name in _VARIANT_OF[knob]:
            values = [0.5] * 4
            values[names.index(knob)] = value
            out.append({"name": name, "values": values})
    return out


def spec(name: str) -> tuple[list[dict], list[dict], str] | None:
    """(macros for `soundmacros.author`, variants, wheel destination) of a
    keys sound, or None."""
    if name not in KNOBS:
        return None
    knobs, wheel = KNOBS[name]
    macros = [{"name": n, "targets": ts} for n, ts in knobs]
    return macros, variants([n for n, _ in knobs]), wheel
