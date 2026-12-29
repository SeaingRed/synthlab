"""The guitars (studio docs/sounds-and-breeding.md, "The guitars"): electric
guitars from clean to high gain, two acoustics and two electric basses, on
the Core shelf's own category.

**A string into an amp.** The string is the engine's plucked-string model
(`core.pluck`), two copies a couple of cents apart; a pickup's middle is the
patch's low-pass. The amp is the rack: a high-pass (a tight low end into the
gain), a drive, an EQ and a **speaker** — the roll-off over 4-5 kHz that
makes distortion read as a cabinet rather than as fizz. The drive is on the
rack, never in the patch, so a chord distorts as one signal, as through an
amp. A plucked string's pitch is fixed for the note, so the sounds that
bend, slide or sing (lead, slide, feedback) are a saw under a string's pluck.

Every one plays live with its FX. Each carries three knobs: Tone (the
pickup), Gain (or the effect that is the sound) and Room.
Synthesis, not samples: nobody has listened to them yet."""

from __future__ import annotations

from .recipekit import fx, patch, recipe

BPM = 120.0

# drive modes (`effects.DRIVE_MODES`)
SOFT, HARD, FUZZ, TUBE = 0.0, 1.0, 2.0, 3.0

# the amp unit's speakers (`effects.AMP_CABS`)
CLOSED, MODERN = 2.0, 3.0

# two strings, no filter movement, ringing until the string dies
_STRING = {
    "osc1": "pluck",
    "osc1_level": 0.6,
    "osc2": "pluck",
    "osc2_octave": 0,
    "osc2_level": 0.4,
    "osc2_detune": 2.0,
    "pluck_damping": 0.03,
    "pluck_bright": 0.75,
    "filter_type": "lowpass",
    "cutoff": 4500.0,
    "resonance": 0.1,
    "filter_env": 0.0,
    "key_track": 0.3,
    "attack": 0.001,
    "decay": 3.0,
    "sustain": 0.8,
    "release": 0.12,
    "env_curve": 2.0,
    "vel_tone": 0.4,
    "strike_var": 0.35,
}
# a held string for the ones that sing: a saw, a pluck at its front
_SUNG = {
    "osc1": "saw",
    "osc1_level": 0.5,
    "osc2": "pluck",
    "osc2_octave": 0,
    "osc2_level": 0.6,
    "osc2_detune": 0.0,
    "pluck_damping": 0.2,
    "pluck_bright": 0.8,
    "filter_type": "lowpass",
    "cutoff": 3600.0,
    "resonance": 0.15,
    "filter_env": 1500.0,
    "filter_attack": 0.001,
    "filter_decay": 0.5,
    "filter_sustain": 0.4,
    "key_track": 0.5,
    "attack": 0.004,
    "decay": 2.0,
    "sustain": 0.8,
    "release": 0.15,
    "env_curve": 2.0,
    "vibrato_rate": 5.4,
    "vibrato_depth": 0.22,
    "vibrato_delay": 0.45,
    "vel_tone": 0.4,
    "strike_var": 0.3,
    "mod1_src": "wheel",
    "mod1_dst": "vibrato_depth",
    "mod1_amt": 0.25,
}


def _amp(gain: float, mode: float, low=0.0, mid=(900.0, 0.0), speaker=4500.0, hp=90.0):
    """A clean amp: the valve's warmth, the tone stack, the speaker."""
    return [
        fx("drive", amount=gain, mix=1.0, mode=mode),
        fx("highpass", cutoff=hp, q=0.7),
        fx("eq", low=low, mid_freq=mid[0], mid_gain=mid[1], mid_q=0.8, high=-4.0),
        fx("lowpass", cutoff=speaker, q=0.8),
    ]


def _stack(gain: float, mode: float, low=0.0, mid=(900.0, 0.0), speaker=4300.0):
    """A driven amp: the gain, a limiter that sets the level, their offset
    taken out (after both: a limiter on a lopsided wave leaves one too), the
    tone stack, the speaker."""
    return [
        fx("drive", amount=gain, mix=1.0, mode=mode),
        fx("limiter", gain=0.0, ceiling=-9.0, release=0.12),
        fx("highpass", cutoff=75.0, q=0.7),
        fx("eq", low=low, mid_freq=mid[0], mid_gain=mid[1], mid_q=0.8, high=-6.0),
        fx("lowpass", cutoff=speaker, q=0.8),
    ]


def _metal(gain: float, cab=MODERN, double=1.0, **tone) -> list[dict]:
    """A high-gain amp (`effects.amp`), the gate in front of it: it listens
    to the clean string, so a stop is a stop however high the gain."""
    return [
        fx("vgate", threshold=-46.0, ratio=6.0, depth=60.0, release=0.05),
        fx("amp", gain=gain, cab=cab, double=double, **{"level": -2.0, **tone}),
    ]


def _tight(hz: float) -> dict:
    """The lows cut in the patch, before the rack's gain: what keeps a
    distorted low string a note instead of a flub."""
    return {
        "filter2_route": "serial",
        "filter2_type": "highpass",
        "filter2_cutoff": hz,
        "filter2_resonance": 0.0,
        "filter2_key_track": 0.3,
    }


# a compressor on a clean string: its front held, its ring brought up
_SQUEEZE = fx("vox_comp", threshold=-28.0, ratio=4.0, attack=0.004, makeup=6.0)


def _knobs(cutoff: float, units: list[dict]) -> list[dict]:
    """Tone, Gain and Room, each on what the sound already has."""
    out = [
        {
            "name": "Tone",
            "targets": [("cutoff", max(400.0, cutoff / 3), min(14000.0, cutoff * 2.5))],
        }
    ]
    for i, u in enumerate(units):
        if u["kind"] == "amp":
            at = u["params"]["gain"]
            out.append(
                {"name": "Gain", "targets": [("fx", i, "gain", 6.0, min(60, at + 14))]}
            )
            break
        if u["kind"] == "drive":
            at = u["params"]["amount"]
            out.append(
                {"name": "Gain", "targets": [("fx", i, "amount", 1.0, min(12, at * 2))]}
            )
            break
    for i, u in enumerate(units):
        if u["kind"] in ("spring", "plate", "reverb", "hall", "tape_echo", "delay"):
            top = min(1.0, u["params"]["mix"] * 2.5 + 0.1)
            out.append({"name": "Room", "targets": [("fx", i, "mix", 0.0, top)]})
            break
    return out


def _g(name, pitch, units, how, base=None, role="lead", **fields) -> dict:
    p = {**(_STRING if base is None else base), **fields}
    return recipe(
        name,
        [role, "guitar", "core"],
        pitch,
        BPM,
        patch(name, **p),
        units,
        how=how,
        macros=_knobs(p["cutoff"], units),
    )


SOUNDS: list[dict] = [
    # ---------------------------------------------------------------- clean
    _g(
        "Clean Electric Guitar",
        "E3",
        [
            *_amp(1.5, TUBE, 1.0, (2200.0, 3.5), 5200.0),
            _SQUEEZE,
            fx("spring", decay=1.4, mix=0.12),
        ],
        "two plucked strings two cents apart into a barely warm valve amp, a "
        "speaker's roll-off, a little spring: the clean electric guitar",
    ),
    _g(
        "Jazz Box Guitar",
        "E3",
        [
            *_amp(1.3, TUBE, 2.0, (500.0, 2.0), 2800.0),
            _SQUEEZE,
            fx("plate", decay=0.8, mix=0.08),
        ],
        "a dark, thick string off the neck pickup of a hollow body, almost no "
        "top: the jazz guitar",
        pluck_bright=0.35,
        pluck_damping=0.12,
        cutoff=1500.0,
    ),
    _g(
        "Chorus Clean Guitar",
        "E3",
        [
            fx("highpass", cutoff=110.0, q=0.7),
            fx("vox_comp", threshold=-24.0, ratio=4.0, makeup=10.0),
            fx("chorus", rate=0.7, depth=3.0, mix=0.5),
            fx("lowpass", cutoff=6500.0, q=0.7),
            fx("plate", decay=2.0, mix=0.2),
        ],
        "a bright, squeezed clean string through a wide chorus and a plate: "
        "the eighties clean guitar",
        cutoff=6000.0,
        pluck_bright=0.85,
    ),
    _g(
        "Surf Guitar",
        "E3",
        [
            *_amp(2.2, TUBE, 0.0, (2600.0, 4.0), 5500.0),
            fx("tremolo", rate=6.5, sync=0.0, depth=0.45),
            fx("spring", decay=2.8, tone=0.7, drip=0.9, mix=0.4),
        ],
        "a bright bridge-pickup string, a fast amp tremolo and a dripping "
        "spring tank: surf guitar",
        pluck_bright=0.95,
        cutoff=6000.0,
    ),
    _g(
        "Twang Guitar",
        "E3",
        [
            *_amp(1.7, TUBE, -1.0, (3000.0, 4.0), 6000.0, hp=120.0),
            _SQUEEZE,
            fx("tape_echo", time=0.11, feedback=0.15, wow=0.1, mix=0.25),
        ],
        "a snapped bridge-pickup string with a hard upper middle and a short "
        "tape slapback: country and rockabilly twang",
        pluck_bright=1.0,
        pluck_damping=0.02,
        cutoff=7000.0,
    ),
    _g(
        "Baritone Guitar",
        "B2",
        [
            *_amp(1.8, TUBE, 0.0, (1500.0, 3.0), 4500.0, hp=100.0),
            fx("tremolo", rate=4.2, sync=0.0, depth=0.5),
            fx("spring", decay=3.0, drip=0.6, mix=0.32),
        ],
        "a long, low string with a slow amp tremolo in a big spring: the "
        "western film guitar (play it low)",
        pluck_damping=0.0,
        cutoff=4000.0,
    ),
    # ------------------------------------------------------ rhythm and effects
    _g(
        "Funk Guitar",
        "E4",
        [
            fx("highpass", cutoff=260.0, q=0.8),
            fx("vox_comp", threshold=-28.0, ratio=6.0, makeup=8.0),
            fx("eq", low=-3.0, mid_freq=2400.0, mid_gain=4.0, mid_q=0.8, high=-3.0),
            fx("lowpass", cutoff=6000.0, q=0.8),
            fx("plate", decay=0.6, mix=0.08),
        ],
        "a short, muted string high up the neck, squeezed hard, no lows: the "
        "scratched funk and disco rhythm guitar",
        pluck_damping=0.7,
        pluck_bright=0.95,
        cutoff=6500.0,
        decay=0.16,
        sustain=0.0,
        release=0.05,
    ),
    _g(
        "Wah Guitar",
        "E3",
        [
            fx("highpass", cutoff=130.0, q=0.7),
            fx("drive", amount=2.2, mix=1.0, mode=TUBE),
            fx(
                "autofilter",
                mode=1.0,
                cutoff=450.0,
                q=2.5,
                depth=0.0,
                env=0.7,
                sens=8.0,
                attack=0.02,
                release=0.3,
                mix=0.85,
            ),
            fx("lowpass", cutoff=5000.0, q=0.8),
            fx("limiter", gain=9.0, ceiling=-3.0),
            fx("spring", decay=1.2, mix=0.1),
        ],
        "a warm string through a band-pass that each pluck throws open: the "
        "wah guitar, no pedal needed",
        cutoff=5500.0,
        pluck_damping=0.06,
    ),
    _g(
        "Dotted Echo Guitar",
        "E3",
        [
            *_amp(1.7, TUBE, -1.0, (2500.0, 3.0), 6000.0, hp=140.0),
            fx("delay", sync=4.0, feedback=0.42, mix=0.4, ping_pong=1.0),
            fx("plate", decay=2.6, mix=0.22),
        ],
        "a chiming string repeated a dotted eighth later, side to side, in a "
        "plate: play eighths and it doubles them (stadium rock guitar)",
        pluck_bright=0.9,
        cutoff=6500.0,
        release=0.2,
    ),
    _g(
        "Swell Guitar",
        "E3",
        [
            fx("highpass", cutoff=140.0, q=0.7),
            fx("chorus", rate=0.3, depth=3.0, mix=0.35),
            fx("delay", sync=4.0, feedback=0.5, mix=0.35, ping_pong=1.0),
            fx("hall", decay=6.0, shimmer=0.25, mix=0.45),
        ],
        "a held string brought up with the volume knob so its pluck is never "
        "heard, echoed into a shimmering hall: the ambient guitar pad",
        base=_SUNG,
        role="pad",
        attack=0.7,
        release=1.4,
        cutoff=1600.0,
        filter_env=700.0,
        filter_attack=0.9,
        vibrato_depth=0.06,
    ),
    # ------------------------------------------------------------ driven
    _g(
        "Crunch Guitar",
        "E3",
        [
            *_stack(5.0, TUBE, 0.0, (1100.0, 3.0), 4600.0),
            fx("plate", decay=0.9, mix=0.1),
        ],
        "a string into a pushed valve amp, on the edge: soft notes clean, "
        "hard ones dirty (the classic rock rhythm guitar)",
        pluck_damping=0.02,
        **_tight(110.0),
    ),
    _g(
        "Overdriven Guitar",
        "E3",
        [
            *_stack(9.0, SOFT, 1.0, (950.0, 4.0), 4300.0),
            fx("plate", decay=1.2, mix=0.12),
        ],
        "a middle-heavy overdrive that holds the note as it dies: the blues "
        "and rock solo guitar for plucked lines",
        **_tight(150.0),
        pluck_damping=0.01,
        cutoff=4000.0,
    ),
    _g(
        "Power Chord Guitar",
        "E3",
        [
            *_metal(36.0, CLOSED, tight=100.0, mid=1.0),
        ],
        "root, fifth and octave on one key into a high-gain amp and a closed "
        "cabinet, a second take on the other side: the power chord, one "
        "finger a chord",
        osc1_level=0.55,
        osc2_octave=1,
        osc2_level=0.35,
        osc3="pluck",
        osc3_level=0.5,
        osc3_octave=0,
        osc3_semi=7,
        pluck_damping=0.01,
        cutoff=3800.0,
    ),
    _g(
        "Palm Mute Guitar",
        "E3",
        [
            *_metal(46.0, tight=130.0, bass=3.0, mid=-2.0, level=0.0),
        ],
        "root and fifth choked with the palm, high gain, gated dead between "
        "hits, a take each side: the metal chug",
        osc3="pluck",
        osc3_level=0.45,
        osc3_semi=7,
        pluck_damping=0.85,
        pluck_bright=0.6,
        cutoff=2600.0,
        decay=0.18,
        sustain=0.0,
        release=0.04,
    ),
    _g(
        "Fuzz Guitar",
        "E3",
        [
            fx("drive", amount=9.0, mix=1.0, mode=FUZZ),
            fx("highpass", cutoff=60.0, q=0.7),
            fx("eq", low=2.0, mid_freq=800.0, mid_gain=-4.0, mid_q=0.7, high=-5.0),
            fx("lowpass", cutoff=3800.0, q=1.0),
            fx("spring", decay=1.6, mix=0.14),
        ],
        "a string squared off by a transistor fuzz, scooped, in a spring: the "
        "late-sixties fuzz guitar",
        **_tight(120.0),
        pluck_damping=0.0,
        cutoff=3500.0,
    ),
    # ----------------------------------------------------------- singing
    _g(
        "Lead Guitar",
        "E4",
        [
            *_stack(6.0, SOFT, -2.0, (1700.0, 5.0), 4200.0),
            fx("delay", time=0.38, feedback=0.3, mix=0.2, ping_pong=0.6),
        ],
        "one voice, picked then held, gliding between tied notes, its vibrato "
        "arriving late, driven into an echo: the solo guitar "
        "(the mod wheel adds vibrato, the bend strip bends)",
        base=_SUNG,
        **_tight(180.0),
        voice_mode="legato",
        glide=0.05,
        glide_mode="legato",
    ),
    _g(
        "Slide Guitar",
        "E4",
        [
            *_stack(4.0, TUBE, -1.0, (1700.0, 4.0), 4000.0),
            fx("spring", decay=1.8, mix=0.2),
        ],
        "every note slides in from the last with a wide, slow shake: "
        "bottleneck guitar through a small amp",
        base=_SUNG,
        **_tight(150.0),
        voice_mode="mono",
        glide=0.14,
        glide_mode="always",
        vibrato_depth=0.3,
        vibrato_rate=4.8,
        vibrato_delay=0.2,
        cutoff=3000.0,
    ),
    _g(
        "Feedback Guitar",
        "E4",
        [
            *_stack(8.0, HARD, -2.0, (900.0, 3.0), 4000.0),
            fx("tape_echo", time=0.36, feedback=0.35, mix=0.22),
        ],
        "a held, distorted note whose octave-and-a-fifth creeps up as it is "
        "held, as a guitar left facing its amp",
        base=_SUNG,
        **_tight(180.0),
        osc3="sine",
        osc3_level=0.0,
        osc3_octave=1,
        osc3_semi=7,
        env3_attack=1.6,
        env3_decay=1.0,
        env3_sustain=1.0,
        env3_release=0.2,
        mod2_src="env3",
        mod2_dst="osc3_level",
        mod2_amt=0.7,
        vibrato_depth=0.15,
    ),
    # ---------------------------------------------------------- acoustic
    _g(
        "Acoustic Guitar",
        "E3",
        [
            fx("highpass", cutoff=95.0, q=0.9),
            fx("eq", low=2.0, mid_freq=320.0, mid_gain=2.5, mid_q=1.2, high=3.0),
            fx("transient", attack=0.3, sustain=0.0),
            fx("plate", decay=1.1, mix=0.14),
        ],
        "a bright steel string over a body's low resonance, a small room: the "
        "strummed acoustic (no fret noise)",
        pluck_bright=0.92,
        pluck_damping=0.03,
        cutoff=9000.0,
        osc2_detune=3.0,
    ),
    _g(
        "Twelve-String Guitar",
        "E3",
        [
            fx("highpass", cutoff=130.0, q=0.7),
            fx("vox_comp", threshold=-24.0, ratio=3.0, makeup=9.0),
            fx("chorus", rate=0.4, depth=2.0, mix=0.25),
            fx("eq", low=-1.0, mid_freq=3000.0, mid_gain=3.0, mid_q=0.8, high=2.0),
            fx("plate", decay=1.6, mix=0.18),
        ],
        "each string paired with its octave a few cents out, squeezed and "
        "jangling: the twelve-string",
        pluck_bright=0.95,
        pluck_damping=0.03,
        osc2_octave=1,
        osc2_detune=6.0,
        osc2_level=0.45,
        cutoff=8500.0,
    ),
    # ------------------------------------------------------------ basses
    _g(
        "Fingered Bass Guitar",
        "A1",
        [
            fx("drive", amount=1.6, mix=1.0, mode=TUBE),
            fx("highpass", cutoff=32.0, q=0.7),
            fx("eq", low=2.0, mid_freq=700.0, mid_gain=2.0, mid_q=0.8, high=-6.0),
            fx("lowpass", cutoff=3000.0, q=0.7),
            fx("limiter", gain=5.0, ceiling=-3.0),
        ],
        "a dark round string with a soft front, warmed by a valve and "
        "levelled: the fingered electric bass",
        role="bass",
        pluck_bright=0.3,
        pluck_damping=0.05,
        cutoff=1100.0,
        sub_level=0.15,
    ),
    _g(
        "Picked Bass Guitar",
        "A1",
        [
            fx("drive", amount=3.5, mix=0.7, mode=TUBE),
            fx("highpass", cutoff=35.0, q=0.7),
            fx("eq", low=4.0, mid_freq=1200.0, mid_gain=2.0, mid_q=0.8, high=-5.0),
            fx("lowpass", cutoff=3800.0, q=0.8),
            fx("limiter", gain=4.0, ceiling=-3.0),
        ],
        "a bright string struck with a pick into a growling amp: the rock and "
        "punk bass",
        role="bass",
        pluck_bright=0.75,
        pluck_damping=0.03,
        cutoff=2600.0,
        sub_level=0.3,
    ),
    # ------------------------------------------------------------- metal
    _g(
        "Metal Rhythm Guitar",
        "E2",
        [
            *_metal(44.0, tight=125.0, bass=2.0, mid=-3.0, treble=1.0),
        ],
        "a power chord on one key that your touch plays: hard rings, soft is "
        "a palm on the strings, through a tight high-gain amp, a take each "
        "side (play it low, with the velocity on)",
        osc1_level=0.55,
        osc2_octave=1,
        osc2_level=0.25,
        osc3="pluck",
        osc3_level=0.5,
        osc3_octave=0,
        osc3_semi=7,
        pluck_damping=0.01,
        pluck_bright=0.85,
        cutoff=4200.0,
        release=0.06,
        vel_tone=0.15,
        vel_mute=1.0,
    ),
    _g(
        "Metal Lead Guitar",
        "E4",
        [
            *_metal(42.0, CLOSED, double=0.0, tight=180.0, mid=4.0, level=-3.0),
            fx("delay", time=0.36, feedback=0.3, mix=0.2, ping_pong=0.6),
            fx("plate", decay=1.6, mix=0.12),
        ],
        "one singing string, picked then held for as long as you like, a "
        "middle-heavy high-gain amp and an echo: the metal solo "
        "(tie notes to glide, the wheel adds vibrato)",
        base=_SUNG,
        voice_mode="legato",
        glide=0.04,
        glide_mode="legato",
        vibrato_depth=0.28,
    ),
]
