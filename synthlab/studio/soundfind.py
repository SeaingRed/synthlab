"""What every sound is, for finding one: its type (an icon), its genres (in
groups), its character (tone, shape, body, motion) and what goes with it.

Read from what ships — a recipe's tags, the Core shelf's categories, the
stored patch and its measured spectrum — never typed in by hand, so a new
sound is findable the day it lands. `facts()` is the table the Sounds list
filters by (`GET /fragment/dock-index`); `match()` ranks it against the sound
on Synths (`GET /fragment/dock-match`). Nothing here has been listened to: a
match is the same style, a free register and a different shape, not taste.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Mapping
from functools import lru_cache
from typing import Any, NamedTuple

import numpy as np

from ..analysis.features import extract
from ..synth import Patch, Synth
from .soundmeta import band_magnitudes, note_duration

# type id -> (label, what else people call it: words the search takes)
TYPES: dict[str, tuple[str, str]] = {
    "bass": ("Bass", "low sub 808 bottom"),
    "lead": ("Lead", "melody solo topline"),
    "pad": ("Pad", "chords background atmosphere drone texture"),
    "keys": ("Keys", "piano organ ep electric rhodes stab chord"),
    "pluck": ("Pluck", "arp short plucked"),
    "guitar": ("Guitar", "strings strum riff"),
    "bells": ("Bells", "mallets bell chime percussion tuned"),
    "band": ("Strings & brass", "orchestra orchestral strings brass wind horn"),
    "voice": ("Voice", "vocal vox choir vowel talk singing"),
    "fx": ("FX", "effect riser impact sweep noise transition"),
}

# genre groups, in menu order: (id, label, {genre id: (label, other names)})
GROUPS: tuple[tuple[str, str, dict[str, tuple[str, str]]], ...] = (
    (
        "bass-music",
        "Bass music",
        {
            "dnb": ("Drum & bass", "d&b dnb jungle drum and bass"),
            "liquid-dnb": ("Liquid D&B", "drum and bass dnb liquid"),
            "neurofunk": ("Neurofunk", "drum and bass dnb neuro"),
            "dubstep": ("Dubstep", "brostep wobble"),
            "riddim": ("Riddim", "dubstep"),
            "tearout": ("Tearout", "dubstep"),
            "colour-bass": ("Colour bass", "color bass dubstep"),
        },
    ),
    (
        "house",
        "House & garage",
        {
            "house": ("Filter house", "french house"),
            "deep-house": ("Deep house", ""),
            "bass-house": ("Bass house", ""),
            "garage": ("UK garage", "ukg uk-garage 2step two-step speed garage"),
            "disco": ("Disco", "nu disco funk"),
            "amapiano": ("Amapiano", "log drum"),
        },
    ),
    (
        "techno",
        "Techno & electro",
        {
            "techno": ("Techno", ""),
            "melodic-techno": ("Melodic techno", "progressive"),
            "hard-techno": ("Hard techno", ""),
            "schranz": ("Schranz", "hard techno"),
            "minimal": ("Minimal", "micro house"),
            "detroit": ("Detroit", ""),
            "dub-techno": ("Dub techno", ""),
            "acid": ("Acid", "303 squelch"),
            "electro": ("Electro", "french electro"),
            "industrial": ("Industrial", "ebm"),
        },
    ),
    (
        "trance",
        "Trance & psy",
        {
            "trance": ("Trance", "uplifting"),
            "psytrance": ("Psytrance", "psy goa"),
            "forest-psy": ("Forest psy", "psytrance dark"),
        },
    ),
    (
        "hard",
        "Hard dance",
        {
            "hardstyle": ("Hardstyle", ""),
            "rawstyle": ("Rawstyle", "raw hardstyle"),
            "frenchcore": ("Frenchcore", "hardcore gabber"),
        },
    ),
    (
        "urban",
        "Hip-hop & world",
        {
            "hiphop": ("Hip-hop & trap", "hip hop trap boom bap"),
            "drill": ("Drill", ""),
            "phonk": ("Phonk", ""),
            "lofi": ("Lo-fi", "lo fi chill study"),
            "rnb": ("R&B & soul", "rnb r and b neo soul"),
            "reggaeton": ("Reggaeton", "latin dembow"),
            "afrobeats": ("Afrobeats", "afro"),
            "reggae": ("Reggae & dub", ""),
        },
    ),
    (
        "pop",
        "Pop, rock & retro",
        {
            "synthwave": ("Synthwave", "retro eighties 80s"),
            "future": ("Future bass", ""),
            "hyperpop": ("Hyperpop", "pop"),
            "chiptune": ("Chiptune", "8 bit 8bit game"),
            "rock": ("Rock", ""),
            "sixties": ("Sixties", "60s vintage"),
            "psych": ("Psychedelic", "psych rock"),
        },
    ),
    (
        "screen",
        "Ambient & film",
        {
            "ambient": ("Ambient", "chill"),
            "cinematic": ("Cinematic", "film score trailer"),
            "idm": ("IDM", "glitch experimental"),
            "drops": ("Drops & risers", "transition build"),
        },
    ),
)
# one style under two names in the data: the packs' name -> the recipes'
SAME = {"uk-garage": "garage"}
GENRE = {g: (label, words) for _, _, gs in GROUPS for g, (label, words) in gs.items()}
GROUP_OF = {g: gid for gid, _, gs in GROUPS for g in gs}
GROUP_LABEL = {gid: label for gid, label, _ in GROUPS}

# the character chips, by what they describe: one of a row at a time
TRAITS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("tone", ("dark", "warm", "bright")),
    ("shape", ("short", "held", "slow")),
    ("body", ("clean", "gritty", "wide")),
    ("motion", ("still", "moving")),
)
TRAIT_WORDS = {
    "dark": "deep muffled",
    "warm": "mellow mid",
    "bright": "sharp airy",
    "short": "punchy stab percussive tight",
    "held": "sustained long",
    "slow": "soft swell evolving fade",
    "clean": "pure smooth",
    "gritty": "distorted dirty driven aggressive",
    "wide": "stereo big unison",
    "still": "steady",
    "moving": "wobble modulated evolving",
}

# a type named in the sound's own name wins over a recipe's broad tag
# (the recipes tag a marimba "keys" and a harp "lead")
_NAMED = tuple(
    (t, re.compile(rf"\b(?:{words})\b"))
    for t, words in (
        ("guitar", "guitar"),
        (
            "bells",
            "bell|bells|marimba|vibraphone|glockenspiel|kalimba|xylophone|"
            "celesta|music box|steel drum|cowbell|dulcimer|wood tick",
        ),
        ("voice", "choir|vox|vocal|vowel|talkbox|talking"),
        (
            "band",
            "strings?|brass|horns?|violin|cello|flute|oboe|clarinet|trumpet|"
            "saxophone|melodica|orchestra|pizzicato|braam",
        ),
        ("pluck", "pluck|harp|koto|kora"),
    )
)
_CORE = {"mallets": "bells", "orchestral": "band"}


class Fact(NamedTuple):
    source: str
    name: str
    type: str
    genres: tuple[str, ...]
    traits: tuple[str, ...]
    centroid: float
    spectrum: tuple[float, ...]
    layered: bool = False

    @property
    def key(self) -> str:
        return f"{self.source}:{self.name}"


def type_of(name: str, tags: list[str] | tuple[str, ...], shelf: str = "") -> str:
    """One type a sound. `shelf` is the Core category or the library family
    it stands on, which someone decided; else its name, else its first tag."""
    shelf, low = _CORE.get(shelf, shelf), name.lower()
    if shelf == "band" and "choir" in low:
        return "voice"
    if shelf in TYPES and shelf not in ("lead", "pad", "keys", "bass", "fx"):
        return shelf
    if shelf != "fx" and "bass" not in (shelf, *tags):
        for t, pattern in _NAMED:
            if pattern.search(low) and not (t == "band" and "string pluck" in low):
                return t
    if shelf in TYPES:
        return shelf
    named = [t for t in TYPES if re.search(rf"\b{t}\b", low)]
    tagged = [t for t in tags if t in TYPES]
    return (named or tagged or ["lead"])[0]


def _get(patch: Any) -> Callable[[str, Any], Any]:
    if isinstance(patch, Mapping):
        return patch.get
    return lambda k, d: getattr(patch, k, d)


def _num(v: Any, default: float = 0.0) -> float:
    """A field as a number: a drawn curve reads as its mean."""
    try:
        return float(np.mean(np.asarray(v, dtype=float)))
    except TypeError, ValueError:
        return default


def shape_traits(patch: Any, fx: list[dict] | tuple = ()) -> list[str]:
    """Shape, body and motion from the patch and its effects."""
    get = _get(patch)
    num = lambda k, d=0.0: _num(get(k, d), d)  # noqa: E731
    kinds = {str(u.get("kind", "")) for u in fx}
    out = []
    if num("attack", 0.01) > 0.12:
        out.append("slow")
    elif num("sustain", 0.7) < 0.2 or get("osc1", "saw") == "pluck":
        out.append("short")
    else:
        out.append("held")
    dirty = kinds & {"drive", "fuzz", "clip", "crush", "bitcrush", "mbdrive", "amp"}
    gritty = num("drive", 1.0) > 2.0 or bool(dirty) or num("fm_amount") > 0.2
    out.append("gritty" if gritty else "clean")
    if (num("unison", 1.0) >= 3 and num("unison_spread", 0.7) > 0.2) or kinds & {
        "chorus",
        "width",
        "doubler",
        "rotary",
    }:
        out.append("wide")
    routed = any(
        get(f"mod{i}_src", "none") != "none" and abs(num(f"mod{i}_amt")) > 0.05
        for i in range(1, 13)
    )
    swept = num("filter_lfo_depth") > 0 or num("tremolo_depth") > 0.05
    swept = swept or num("pwm_depth") > 0.05 or num("wt_pos_lfo") > 0
    swept = swept or bool(
        kinds & {"autofilter", "tremolo", "phaser", "flanger", "gate"}
    )
    out.append("moving" if routed or swept else "still")
    return out


def tone(centroid: float, kind: str) -> str:
    """Dark, warm or bright **for its type**: a bright bass is darker than a
    dark lead, and it is a bright bass that is looked for."""
    lo, hi = _tone_edges()[kind] if kind in _tone_edges() else (400.0, 1500.0)
    return "dark" if centroid < lo else "bright" if centroid > hi else "warm"


def genres_of(tags: list[str] | tuple[str, ...]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(SAME.get(t, t) for t in tags if SAME.get(t, t) in GENRE))


@lru_cache(maxsize=1)
def _raw() -> tuple[tuple, ...]:
    """Every shipped sound once: (source, name, type, genres, patch, fx,
    centroid, spectrum, layered)."""
    from . import instruments
    from .factory import FACTORY
    from .library import LIBRARY, genre_bank
    from .recipes import CORE_SHELF, RECIPES, cards, core_cards

    shelf = {ref.split(":", 1)[-1]: cat for cat, refs in CORE_SHELF for ref in refs}
    measured = {c["name"]: c for _, cs in core_cards() for c in cs}
    measured |= {c["name"]: c for c in cards()}
    out = []

    def add(source, e, cat, fx, m, layered=False):
        tags = list(e.get("tags", ()))
        spectrum = tuple(m.get("spectrum") or (0.0,) * 24)
        # an unmeasured sound: the middle of its spectrum, 20 Hz..20 kHz
        hz = float(m.get("centroid") or 0) or _middle(spectrum)
        kind = type_of(e["name"], tags, cat)
        out.append(
            (
                source,
                e["name"],
                kind,
                genres_of(tags),
                e["patch"],
                fx,
                hz,
                spectrum,
                layered,
            )
        )

    for e in FACTORY:
        add("factory", e, shelf.get(e["name"], ""), (), measured.get(e["name"], e))
    for e in RECIPES:
        m = measured.get(e["name"], {})
        add("recipes", e, shelf.get(e["name"], ""), e["main_fx"], m, bool(e["layers"]))
    for e in instruments.SOUNDS:
        add("instrument", e, "keys", e["main_fx"], e)
    for e in LIBRARY:
        add("library", e, e["family"], (), e)
    for e in genre_bank().values():
        # (a pack's third tag was measured, and calls most of them "lead")
        add("library", {**e, "tags": e["tags"][:2]}, e["family"], (), e)
    return tuple(out)


def _middle(spectrum: tuple[float, ...]) -> float:
    total = sum(spectrum)
    if not total:
        return 600.0
    at = sum(i * v for i, v in enumerate(spectrum)) / total / max(1, len(spectrum) - 1)
    return 20.0 * 1000.0**at


@lru_cache(maxsize=1)
def _tone_edges() -> dict[str, tuple[float, float]]:
    """Each type's thirds, dark to bright, over what ships."""
    by: dict[str, list[float]] = {}
    for row in _raw():
        by.setdefault(row[2], []).append(row[6])
    return {
        t: (float(np.quantile(v, 1 / 3)), float(np.quantile(v, 2 / 3)))
        for t, v in by.items()
    }


@lru_cache(maxsize=1)
def facts() -> dict[str, Fact]:
    """Every shipped sound's facts by "<source>:<name>". Read once."""
    out = {}
    for source, name, kind, genres, patch, fx, hz, spectrum, layered in _raw():
        traits = (tone(hz, kind), *shape_traits(patch, fx))
        f = Fact(source, name, kind, genres, traits, hz, spectrum, layered)
        out[f.key] = f
    return out


def fact_of(source: str, name: str, tags: list[str] | tuple = ()) -> Fact:
    """A card's facts: a shipped sound's own, or (one of yours) what its
    name and tags say."""
    found = facts().get(f"{source}:{name}")
    if found:
        return found
    return Fact(source, name, type_of(name, tags), genres_of(tags), (), 0.0, ())


def index() -> dict[str, dict]:
    """The Sounds list's table, `sounds` {key: [type, genres, traits]}, and
    the words each of those is also found by (soundfind.js joins them: the
    words are said once, not a thousand times)."""
    genres = {
        g: f"{g} {label} {other} {GROUP_LABEL[GROUP_OF[g]]}".lower()
        for g, (label, other) in GENRE.items()
    }
    return {
        "sounds": {k: [f.type, f.genres, f.traits] for k, f in facts().items()},
        "types": {t: f"{t} {a} {b}".lower() for t, (a, b) in TYPES.items()},
        "genres": genres,
        "labels": {g: label for g, (label, _) in GENRE.items()},
        "traits": {t: f"{t} {w}" for t, w in TRAIT_WORDS.items()},
        "groups": {gid: list(gs) for gid, _, gs in GROUPS},
    }


@lru_cache(maxsize=1)
def genre_menu() -> list[tuple[str, str, int, list[tuple[str, str, int]]]]:
    """The genre menu: (group, label, sounds, [(genre, label, sounds)])."""
    every = facts().values()
    out = []
    for gid, label, gs in GROUPS:
        rows = [(g, GENRE[g][0], sum(g in f.genres for f in every)) for g in gs]
        total = sum(any(g in gs for g in f.genres) for f in every)
        out.append((gid, label, total, rows))
    return out


# --- what goes with it ---------------------------------------------------------

# what a part leaves room for, the first the most wanted
PARTNERS = {
    "bass": ("lead", "pad", "keys", "pluck", "voice", "bells"),
    "lead": ("bass", "pad", "keys", "pluck", "band"),
    "pad": ("bass", "pluck", "lead", "bells", "voice"),
    "keys": ("bass", "lead", "pad", "band", "guitar"),
    "pluck": ("bass", "pad", "lead", "voice", "band"),
    "guitar": ("bass", "keys", "pad", "band", "lead"),
    "bells": ("bass", "pad", "band", "voice", "lead"),
    "band": ("bass", "keys", "bells", "lead", "pluck"),
    "voice": ("bass", "keys", "pluck", "pad", "bells"),
    "fx": ("bass", "pad", "lead", "pluck", "fx"),
}
HOW = ("goes", "like")
SHOWN = 40


@lru_cache(maxsize=64)
def _measure(patch_json: str) -> tuple[float, tuple[float, ...]]:
    import json

    patch = Patch.from_dict(json.loads(patch_json))
    audio = Synth(patch).note("C3", note_duration(patch))
    return float(extract(audio).centroid), tuple(band_magnitudes(audio))


def current(patch: Patch, fx: list[dict] | tuple = ()) -> Fact:
    """The sound on Synths. As shipped, its own facts; edited or your own,
    measured now, with the type and genres its name still says."""
    import json

    named = next((f for f in facts().values() if f.name == patch.name), None)
    if named:
        stored = next(r[4] for r in _raw() if (r[0], r[1]) == named[:2])
        if isinstance(stored, Mapping):
            stored = Patch.from_dict(dict(stored))
        if stored.to_json() | {"name": ""} == patch.to_json() | {"name": ""}:
            return named
    hz, spectrum = _measure(json.dumps(patch.to_json(), sort_keys=True))
    shape = shape_traits(patch, fx)
    kind = named.type if named else type_of(patch.name, ())
    if not named and not re.search("|".join(TYPES), patch.name.lower()):
        kind = "bass" if hz < 180 else "pad" if "slow" in shape else kind
        kind = "pluck" if kind == "lead" and "short" in shape else kind
    genres = named.genres if named else ()
    return Fact("", patch.name, kind, genres, (tone(hz, kind), *shape), hz, spectrum)


def _style(a: Fact, b: Fact) -> tuple[float, str]:
    """How near two styles are, and the words for it."""
    same = [g for g in a.genres if g in b.genres]
    if same:
        return 1.0, GENRE[same[0]][0]
    if {GROUP_OF[g] for g in a.genres} & {GROUP_OF[g] for g in b.genres}:
        return 0.6, GENRE[b.genres[0]][0]
    if not a.genres and not b.genres:
        return 0.7, "any style"
    if not a.genres or not b.genres:
        return 0.45, "any style"
    return 0.0, GENRE[b.genres[0]][0]


def _octaves(a: Fact, b: Fact) -> float:
    return math.log2(max(b.centroid, 20.0) / max(a.centroid, 20.0))


def _shape(f: Fact) -> str:
    return next((t for t in f.traits if t in ("short", "held", "slow")), "held")


def match(me: Fact, how: str = "goes") -> list[tuple[Fact, str]]:
    """The sounds that go with `me` (its partners' types in turn, so the
    first few are a band and not eight basses) or are like it, best first,
    each with why."""
    if how == "like":
        ranked = sorted(
            (_unlike(me, f), f.key, f) for f in facts().values() if f.name != me.name
        )
        return [(f, _why_like(me, f)) for _, _, f in ranked[:SHOWN]]
    lanes = []
    for kind in PARTNERS[me.type]:
        lane = []
        for f in facts().values():
            if f.type != kind or f.name == me.name:
                continue
            style, _ = _style(me, f)
            room = min(abs(_octaves(me, f)) / 3, 1.0)
            contrast = 0.35 if _shape(f) != _shape(me) else 0.0
            busy = 0.15 if "moving" in f.traits and "moving" in me.traits else 0.0
            lane.append((-(1.6 * style + room + contrast - busy), f.key, f))
        lanes.append([f for _, _, f in sorted(lane)[:SHOWN]])
    out = [f for turn in zip(*lanes, strict=False) for f in turn]
    return [(f, _why_goes(me, f)) for f in out[:SHOWN]]


def _unlike(me: Fact, f: Fact) -> float:
    gap = min(abs(_octaves(me, f)) / 3, 1.5)
    spec = 0.5
    if me.spectrum and f.spectrum:
        spec = float(np.mean(np.abs(np.subtract(me.spectrum, f.spectrum))))
    odd = len(set(me.traits) ^ set(f.traits))
    return (
        gap
        + 1.5 * spec
        + 0.9 * (f.type != me.type)
        + 0.12 * odd
        - 0.2 * _style(me, f)[0]
    )


def _why_goes(me: Fact, f: Fact) -> str:
    up = _octaves(me, f)
    where = "sits above" if up > 0.5 else "sits below" if up < -0.5 else "same register"
    style = _style(me, f)[1]
    bits = [where] if style == "any style" else [style, where]
    if _shape(f) != _shape(me):
        bits.append(f"{_shape(f)} vs {_shape(me)}")
    return " · ".join(bits)


def _why_like(me: Fact, f: Fact) -> str:
    shared = [t for t in f.traits if t in me.traits]
    kind = TYPES[f.type][0].lower()
    return " · ".join([kind if f.type == me.type else f"but {kind}", *shared[:3]])
