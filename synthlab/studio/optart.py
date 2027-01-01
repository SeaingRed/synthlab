# synthlab/studio/optart.py
"""What a menu's choices look like: each one's icon and the line under its
name (static/menus.css draws both; `static/menus.js` the picture beside it).

A template writes `<option value="saw"{{ oa("osc", "saw") }}>saw</option>` and
gets `data-i="saw" data-d="Bright and buzzy…"` (and `data-t`, the hint
the pointer shows beside it, where there is one to give): attributes, never children, so
an option's text — what the palette, the deck and a script read — stays its
name. An icon is a name in menus.css (`[data-i="saw"] { --i: … }`).

Data for a menu: nothing here is read by a render, and no key holds it.
"""

# ruff: noqa: E501 (a line a choice: a table)
from __future__ import annotations

from markupsafe import Markup, escape

Choice = tuple[str, str]  # icon, line

# fmt: off
KINDS: dict[str, dict[str, Choice]] = {
    "osc": {
        "": ("off", "Silent. The other oscillators play on."),
        "off": ("off", "Silent. The other oscillators play on."),
        "sine": ("sine", "Pure and round, one harmonic. Subs and soft leads."),
        "saw": ("saw", "Bright and buzzy, every harmonic. Basses, leads, strings."),
        "square": ("square", "Hollow and woody. Width makes it reedy or nasal."),
        "triangle": ("triangle", "Soft and flute-like, a little brighter than a sine."),
        "supersaw": ("supersaw", "Seven saws slightly apart. Wide trance pads and leads."),
        "fm": ("fm", "One sine bends another. Glassy bells, hard basses."),
        "pluck": ("pluck", "A struck string that dies away by itself."),
        "wavetable": ("wavetable", "Morphs through a set of waves as it plays."),
        "fm4": ("fm4", "Four sines bending each other. Electric pianos, growls."),
        "sampler": ("sampler", "Plays a recording across the keys."),
        "granular": ("granular", "A recording as a cloud of tiny grains."),
        "spectral": ("spectral", "A recording taken apart: freeze it, stretch it, hold it."),
        "modal": ("modal", "A struck body ringing: wood, metal or glass."),
        "noise": ("noise", "Hiss with no note. Breath, hats, wind."),
    },
    "filter": {
        "ladder": ("lowpass24", "Warm and thick, steep. The classic analogue sweep."),
        "lowpass": ("lowpass", "Keeps the lows, gently. Clean and open."),
        "bandpass": ("bandpass", "Only the middle. Thin, telephone-like."),
        "highpass": ("highpass", "Keeps the highs. Clears space under a pad."),
        "notch": ("notch", "Cuts one narrow slice. Hollow as it moves."),
        "none": ("off", "No filter: the oscillators as they are."),
        "lowpass24": ("lowpass24", "Keeps the lows, steeply. Darker, no drive."),
        "highpass24": ("highpass24", "Keeps the highs, steeply. Takes all the weight out."),
        "comb_plus": ("comb", "Rings at the cutoff’s pitch, like a tube or a string."),
        "comb_minus": ("comb", "Rings an octave lower and hollow, like a clarinet."),
        "phaser": ("phaser", "Three notches that swirl when the cutoff moves."),
        "diode": ("diode", "A grittier ladder. Acid lines and growls."),
        "peak": ("peak", "Lifts one place, leaves the rest. A wah’s honk."),
        "chord_min": ("chord", "Rings a minor chord from whatever goes in."),
        "chord_maj": ("chord", "Rings a major chord from whatever goes in."),
        "chord_7th": ("chord", "Rings a seventh chord from whatever goes in."),
        "filter_table": ("table", "Morphs through a set of drawn filter curves."),
    },
    "warp": {
        "off": ("off", "The wave as it is."),
        "bend_pos": ("bend", "Leans the wave forward. Brighter, tighter."),
        "bend_neg": ("bend-neg", "Leans the wave back. Brighter from the other end."),
        "bend_both": ("bend-both", "Squeezes both halves to the middle."),
        "pd": ("pd", "Two straight segments: the phase distortion sound of the ’80s."),
        "mirror": ("mirror", "Forward, then backward. Soft and even."),
        "asym": ("asym", "Bends the first half only. Uneven and vocal."),
        "quantize": ("steps", "Turns the wave into steps. Gritty and digital."),
        "pwm": ("pulse", "Squeezes the cycle, then waits. Thin and nasal."),
    },
    "lfo": {
        "sine": ("sine", "Smooth up and down."),
        "triangle": ("triangle", "Even up and down, with corners."),
        "saw": ("saw", "Rises, then drops back at once."),
        "square": ("square", "Two places, switching."),
        "noise": ("steps", "Jumps to a new place each cycle."),
        "drawn": ("pen", "The curve you draw."),
        "chaos": ("chaos", "Unpredictable, but the same every time you play it."),
        "smooth": ("bend-both", "Wanders gently, never repeating."),
        "lorenz": ("lorenz", "Circles one side, then flips to the other."),
        "rossler": ("rossler", "Steady orbits with sudden spikes."),
    },
    "fm4": {
        "stack": ("stack", "One long chain. The hardest and brightest."),
        "pairs": ("pairs", "Two pairs side by side. Electric pianos."),
        "three": ("three", "Three bend one. Dense and metallic."),
        "pair_plus": ("pairs", "One pair, two plain sines under it. Body and bite."),
        "additive": ("bars", "Four plain sines. An organ’s drawbars."),
    },
    "source": {
        "none": ("off", "This route does nothing."),
        "lfo": ("sine", "Repeats, as fast as LFO 1’s rate."),
        "lfo2": ("sine", "A second repeating movement."), "lfo3": ("sine", "A third repeating movement."),
        "lfo4": ("sine", "A fourth repeating movement."), "lfo5": ("sine", "A fifth repeating movement."),
        "lfo6": ("sine", "A sixth repeating movement."),
        "fenv": ("env", "Follows the filter’s envelope on each note."),
        "aenv": ("env", "Follows the note’s own loudness."),
        "env3": ("env", "A spare envelope, once a note."), "env4": ("env", "A spare envelope, once a note."),
        "velocity": ("velocity", "How hard the key was hit."),
        "wheel": ("knob", "The mod wheel, or a knob mapped to it."),
        "aftertouch": ("press", "Leaning on a key already down."),
        "key": ("keys", "Higher notes more, lower notes less."),
        "random": ("dice", "A new place for each note, the same every render."),
    },
    "scale": {
        "major": ("scale", "Bright and settled."),
        "minor": ("scale", "Sad, serious. Most dance music."),
        "harmonic_minor": ("scale", "Minor with a raised seventh: tense, dramatic."),
        "dorian": ("scale", "Minor, but hopeful. House and funk."),
        "phrygian": ("scale", "Dark and close. Techno, flamenco."),
        "lydian": ("scale", "Major, floating. Film and ambient."),
        "mixolydian": ("scale", "Major with a bluesy seventh. Rock."),
        "pentatonic_minor": ("scale", "Five notes, none of them wrong. Riffs, solos."),
        "pentatonic_major": ("scale", "Five open, sunny notes."),
        "blues": ("scale", "Minor pentatonic with the blue note."),
        "japanese": ("scale", "Five notes, spare and haunting."),
        "whole_tone": ("scale", "No home note. Dreams and underwater."),
    },
    "arp": {
        "off": ("off", "Chords sound all at once."),
        "up": ("arp-up", "Lowest to highest."),
        "down": ("arp-down", "Highest to lowest."),
        "updown": ("triangle", "Up, then back down."),
        "pattern": ("grid", "The pattern you drew."),
        "random": ("dice", "Any order."),
    },
    "track": {
        "drums": ("drum", "A beat: one row a drum."),
        "synth": ("keys", "Notes played by one of your sounds."),
        "audio": ("sampler", "Recordings: vocals, loops, clips."),
    },
    "transition": {
        "riser": ("rise", "Noise and pitch climbing into what comes next."),
        "impact": ("impact", "One heavy hit on the bar line."),
        "sweep": ("bandpass", "Filtered noise, rising or falling."),
        "swell": ("swell", "A cymbal backwards, ending on the line."),
        "subdrop": ("fall", "A deep note falling away underneath."),
        "bed": ("noise", "Room tone and dust under the whole section."),
    },
    "role": {
        "": ("off", "No part chosen."),
        "drums": ("drum", ""), "bass": ("sine", ""), "chords": ("chord", ""), "pad": ("supersaw", ""),
        "lead": ("saw", ""), "arp": ("arp-up", ""), "vocal": ("mic", ""), "fx": ("spark", ""),
    },
    "format": {
        "wav": ("sampler", "Full quality. For other studios and mastering."),
        "flac": ("sampler", "Full quality, about half the size."),
        "mp3": ("note", "Small. For sending and phones."),
    },
    "band": {
        "": ("noise", "The effect hears everything."),
        "low": ("lowpass", "Only the lows, below 120 Hz."),
        "mid": ("bandpass", "Only the middle, 120 Hz to 2.5 kHz."),
        "high": ("highpass", "Only the highs, above 2.5 kHz."),
        "ms_mid": ("dot", "What both speakers share: kick, bass, voice."),
        "ms_side": ("bars", "What makes it wide, the centre left alone."),
    },
    "kit": {
        "": ("grid", "Drum machine voices, each one yours to shape."),
        "naked": ("drum", "A recorded kit in a room, with its microphones."),
    },
}
# fmt: on
# the hint beside a choice (the pointer on it): where it earns its place
# fmt: off
TIPS: dict[str, dict[str, str]] = {
    "osc": {
        "sine": "Put one an octave down under a bright sound for weight you feel more than hear.",
        "saw": "Close the filter on it and open it with the filter envelope: most synth basses are this.",
        "square": "Move Pulse width slowly with an LFO for a rich, moving tone.",
        "triangle": "Good when a sine disappears on small speakers.",
        "supersaw": "Already wide: keep Unison at one voice and cut the lows.",
        "fm": "FM index is the brightness. Let FM decay pull it down for a bell.",
        "pluck": "Pitch is fixed once it is struck, so glide and vibrato do nothing.",
        "wavetable": "Route an LFO to the table position: the movement is the point.",
        "fm4": "Start from a ratio preset, then turn operator levels one at a time.",
        "sampler": "Record or drop a clip on the sample panel, then set its root key.",
        "granular": "Turn the scan speed to 0 and hold a chord: one moment, forever.",
        "spectral": "Speed 0 freezes it. Pitch and time are separate here.",
        "modal": "Strike hard for brightness; the material sets how long it rings.",
    },
    "filter": {
        "ladder": "Resonance whistles near the top. Add Drive for a dirtier sweep.",
        "lowpass": "Take the cutoff down until the sound sits behind the vocal.",
        "bandpass": "Sweep it for a wah, or park it for a radio voice.",
        "highpass": "On pads, 150 to 300 Hz leaves room for the bass.",
        "notch": "Slow LFO on the cutoff: a quiet phaser.",
        "comb_plus": "Key tracking at 100% keeps the ring in tune with the notes.",
        "comb_minus": "Key tracking at 100% keeps the ring in tune with the notes.",
        "phaser": "Give the cutoff a slow LFO and some resonance.",
        "diode": "High resonance and a short filter envelope: acid.",
        "peak": "Resonance sets how much it lifts, up to 18 dB.",
        "chord_min": "Feed it noise or a saw and it hums the chord.",
        "chord_maj": "Feed it noise or a saw and it hums the chord.",
        "chord_7th": "Feed it noise or a saw and it hums the chord.",
    },
    "warp": {
        "bend_pos": "Route an envelope to the amount for an opening wave.",
        "pd": "Full amount down to nothing over a short envelope is a resonant zap.",
        "mirror": "Doubles the pitch’s feel near full.",
        "quantize": "Low amounts are barely there; the last quarter is the crush.",
        "pwm": "Works on any wave, not only a square.",
    },
    "lfo": {
        "sine": "Vibrato, slow filter drift, gentle tremolo.",
        "triangle": "Like a sine, with a firmer turn at each end.",
        "saw": "On the filter at 1/8: a pumping ramp.",
        "square": "On pitch: a trill between two notes.",
        "noise": "On the filter at 1/16: the computer-thinking sound.",
        "chaos": "Small amounts on several targets make a sound feel alive.",
        "smooth": "Small amounts on pitch and cutoff: an old analogue synth.",
    },
}
# fmt: on
# which table a Patch field's menu reads
FIELDS: dict[str, str] = {
    **{f"osc{k}": "osc" for k in (1, 2, 3)},
    **{f"osc{k}_warp{n}": "warp" for k in (1, 2, 3) for n in ("", "2")},
    "filter_type": "filter",
    "filter2_type": "filter",
    "lfo_shape": "lfo",
    "filter_lfo_shape": "lfo",
    **{f"lfo{k}_shape": "lfo" for k in range(2, 7)},
    "fm4_algo": "fm4",
    **{f"mod{k}_src": "source" for k in range(1, 13)},
}


def oa(kind: str, value: object) -> Markup:
    """An option's drawing, as attributes: `kind` a table's name or the Patch
    field it is for. Nothing for a choice no table knows."""
    found = KINDS.get(FIELDS.get(kind, kind), {}).get(
        "" if value is None else str(value)
    )
    if not found:
        return Markup("")
    icon, line = found
    said = f' data-d="{escape(line)}"' if line else ""
    tip = TIPS.get(FIELDS.get(kind, kind), {}).get(str(value))
    more = f' data-t="{escape(tip)}"' if tip else ""
    return Markup(f' data-i="{icon}"{said}{more}')


def icon_of(kind: str, value: object) -> str:
    """The icon alone: what a button that opens a picker wears."""
    found = KINDS.get(FIELDS.get(kind, kind), {}).get(
        "" if value is None else str(value)
    )
    return found[0] if found else ""
