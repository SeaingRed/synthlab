"""Words into a plan: what "Pull out…" in the Sample Lab was asked for.

`read(text)` is pure and offline: a small grammar over a closed vocabulary
(`PARTS`) — a stem, a narrower part of one, several, "everything but X",
"X without Y", "instrumental" — with synonyms and typos. It answers a
`Plan` (which parts, less which; the stem model it needs; what is
approximate about it) or a `Refusal` that says why and names the nearest
parts there are. It never guesses past the vocabulary: a word it does not
know, or a thing no stem holds by itself (strings, a shaker), is a refusal,
not the closest thing passed off as it.

`ask` is the one call to Gemini, for words outside the vocabulary and only
with a key: it maps them onto `PARTS` and nothing else — its answer is
checked against the same list and becomes the same `Plan`. The key, the
client, the scrubbing and the test guard are `takecoach`'s. What is sent is
the typed words. No audio, no song name.

What a plan does to audio is `labpull.py`; the job is `labjobs.py`'s.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass

from . import takecoach
from .agent.client import AgentError, json_answer
from .agent.config import AgentConfig, load_config, scrub

MAX_CHARS = 120
ALL = "everything"
# part -> (its name, its stem, the classes of `labpull.take` or () = whole)
PARTS: dict[str, tuple[str, str, tuple[str, ...]]] = {
    "vocals": ("vocals", "vocals", ()),
    "drums": ("drums", "drums", ()),
    "bass": ("bass", "bass", ()),
    "other": ("other", "other", ()),
    "guitar": ("guitar", "guitar", ()),
    "piano": ("piano", "piano", ()),
    "kick": ("kick", "drums", ("kick",)),
    "snare": ("snare", "drums", ("snare",)),
    "clap": ("clap", "drums", ("clap",)),
    "hats": ("hats", "drums", ("hat",)),
    "cymbals": ("cymbals", "drums", ("hat", "ring")),
    "sub": ("sub bass", "bass", ("sub",)),
    "lead": ("lead vocals", "vocals", ("lead",)),
    "backing": ("backing vocals", "vocals", ("backing",)),
}
SIX = ("guitar", "piano")  # only the 6-stem model makes these
# what is approximate about a part, for the lane's ≈ (a hint: few words)
ABOUT = {
    "drums": "approximate: told apart inside the drums stem by hit and spectrum",
    "bass": "approximate: the bass stem under 90 Hz",
    "vocals": "approximate: told apart by stereo width, so a centred harmony "
    "stays with the lead",
}
# the chips under the field, and what a blank or unknown request offers
SUGGESTIONS = (
    "vocals",
    "kick",
    "sub bass",
    "backing vocals",
    "everything but the drums",
)

_WORDS = {
    "vocals": "vocal vocals voice voices vox singing singer sung vocalist acapella "
    "acappella lyrics rap rapper rapping|a cappella|a capella|singing voice",
    "drums": "drum drums drumkit drummer beat beats percussion perc break breaks "
    "breakbeat|drum kit|drum set|drum part|drum loop",
    "bass": "bass base bassline basslines|bass line|bass guitar|bass synth|base line"
    "|low end",
    "other": "other others|other stuff|everything else|the rest|rest",
    "guitar": "guitar guitars gtr|electric guitar|acoustic guitar",
    "piano": "piano pianos keys keyboard keyboards|grand piano|electric piano",
    "kick": "kick kicks kik kickdrum bd|kick drum|bass drum",
    "snare": "snare snares|snare drum",
    "clap": "clap claps handclap handclaps|hand clap|hand claps",
    "hats": "hat hats hihat hihats highhat highhats hh|hi hat|hi hats|high hat"
    "|high hats|closed hat|closed hats|open hat|open hats",
    "cymbals": "cymbal cymbals",
    "sub": "sub subs subbass|sub bass|bass sub|deep bass",
    "lead": "|lead vocal|lead vocals|lead voice|lead vox|lead singer|main vocal"
    "|main vocals|main voice|main singer",
    "backing": "bv bvs bgv bgvs harmonies harmony|backing vocal|backing vocals"
    "|backing vox|backing voice|backing voices|backing singers|background vocal"
    "|background vocals|background voices|background singers|backup vocal"
    "|backup vocals|backup singers|back vocals|vocal harmonies|vocal harmony"
    "|harmony vocals",
}
# things people ask for that no stem holds by itself: the nearest parts
_NEAR: dict[tuple[str, ...], str] = {
    ("other",): "synth synths synthesizer pad pads strings string violin violins cello "
    "viola brass horn horns trumpet sax saxophone organ flute bell bells arp pluck "
    "plucks harp accordion woodwind orchestra fx effect effects riser risers sample "
    "samples marimba|lead synth|synth lead|synth pad|synth pads",
    ("other", "vocals", "guitar", "piano"): "melody melodies chord chords lead leads "
    "hook riff",
    (
        "drums",
        "cymbals",
    ): "crash ride shaker shakers tambourine|crash cymbal|ride cymbal",
    ("drums",): "tom toms bongo bongos conga congas rim rims rimshot cowbell triangle "
    "fill fills click clicks snap snaps",
    ("bass", "sub", "kick"): "808 808s",
    ("backing", "vocals"): "choir adlib adlibs doubles|ad lib|ad libs",
    ("guitar",): "|lead guitar|rhythm guitar|guitar solo",
    ("vocals", "other"): "reverb echo crowd noise breath breaths",
}
_INSTRUMENTAL = (
    "instrumental instrumentals karaoke instruments music"
    "|backing track|backing tracks|the band"
)
_RHYTHM = "|rhythm section"
_LESS = (
    "but except excluding without minus no not remove removing mute delete less sans "
    "strip|apart from|other than|get rid of|take out|take away|cut out|but not|but no"
)
_AND = "and plus with also just only keep n"
_ALL = "all everything|whole song|whole track|whole mix|full mix|entire song|the lot"
_AFTER = "removed gone muted off free|taken out"  # "the vocals removed"
_FILLER = frozenset(
    "the a an of from in out for me my i id like want would to please pull get give "
    "take extract isolate separate solo hear can could you make lets let us part parts "
    "stem stems track tracks song mix audio sound sounds this that these those it its "
    "s is some any version".split()
)


def _table() -> dict[str, tuple[str, object]]:
    out: dict[str, tuple[str, object]] = {}

    def put(words: str, kind: str, value: object) -> None:
        singles, *phrases = words.split("|")
        for w in (*singles.split(), *phrases):
            assert w not in out, w
            out[w] = (kind, value)

    for part, words in _WORDS.items():
        put(words, "part", (part,))
    for near, words in _NEAR.items():
        put(words, "near", near)
    put(_INSTRUMENTAL, "instrumental", None)
    put(_RHYTHM, "part", ("drums", "bass"))
    put(_LESS, "less", None)
    put(_AND, "and", None)
    put(_ALL, "all", None)
    put(_AFTER, "after", None)
    return out


_TABLE = _table()
_LONGEST = max(len(k.split()) for k in _TABLE)
_SPELL = sorted({w for k in _TABLE for w in k.split() if len(w) > 3})


@dataclass(frozen=True)
class Plan:
    """What to take: `include` less `minus`, both of `PARTS` (`include` may
    be `ALL`). Two plans that say the same thing are equal."""

    include: tuple[str, ...]
    minus: tuple[str, ...] = ()

    @property
    def name(self) -> str:
        """What the lane is called: "kick", "drums + bass", "everything but
        drums", "drums without kick", "instrumental"."""
        less = " and ".join(PARTS[p][0] for p in self.minus)
        if self.include == (ALL,):
            return (
                "instrumental"
                if self.minus == ("vocals",)
                else f"everything but {less}"
            )
        kept = " + ".join(PARTS[p][0] for p in self.include)
        return f"{kept} without {less}" if less else kept

    @property
    def lane(self) -> str:
        """The stem this is, when it is exactly one whole stem, else ""."""
        one = self.include[0] if len(self.include) == 1 else ALL
        return one if not self.minus and one != ALL and not PARTS[one][2] else ""

    @property
    def six(self) -> bool:
        """Does it need the 6-stem model."""
        return any(p in SIX for p in (*self.include, *self.minus))

    @property
    def about(self) -> str:
        """What is approximate about it, "" when it is whole stems."""
        stems = [PARTS[p][1] for p in (*self.include, *self.minus) if self._fine(p)]
        return "; ".join(ABOUT[s] for s in dict.fromkeys(stems))

    @staticmethod
    def _fine(part: str) -> bool:
        return part != ALL and bool(PARTS[part][2])

    def of(self, stems) -> list[tuple[str, tuple[str, ...], tuple[str, ...]]]:
        """[(stem, the classes to take or () = whole, the classes to leave
        out)] over a set's `stems`: what the audio is the sum of."""
        out = []
        for stem in stems:
            if stem in self.minus:
                continue
            fine = {
                kind: [
                    c for p in parts if self._fine(p) and PARTS[p][1] == stem
                    for c in PARTS[p][2]
                ]
                for kind, parts in (("take", self.include), ("leave", self.minus))
            }  # fmt: skip
            leave = tuple(dict.fromkeys(fine["leave"]))
            if stem in self.include or self.include == (ALL,):
                out.append((stem, (), leave))
            else:
                take = tuple(c for c in dict.fromkeys(fine["take"]) if c not in leave)
                if take:
                    out.append((stem, take, ()))
        return out


@dataclass(frozen=True)
class Refusal:
    """Why not, in a sentence, and the nearest parts (names to ask for)."""

    problem: str
    options: tuple[str, ...] = ()
    words: tuple[str, ...] = ()  # the words nothing here knows


def _names(parts) -> tuple[str, ...]:
    return tuple(dict.fromkeys(PARTS[p][0] for p in parts if p in PARTS))


def plan(include, minus) -> Plan | Refusal:
    """A `Plan` from parts in any order, repeats and the pointless dropped
    (the kick beside the drums, a stem taken away that was never in)."""
    include = [p for p in PARTS if p in include] if ALL not in include else [ALL]
    minus = [p for p in PARTS if p in minus]
    if not include:
        include = [ALL]
    if include != [ALL]:
        include = [p for p in include if not (PARTS[p][2] and PARTS[p][1] in include)]
        if "cymbals" in include and "hats" in include:
            include.remove("hats")
        kept = {PARTS[p][1] for p in include}
        minus = [p for p in minus if PARTS[p][1] in kept]
        # what a narrow part never had is not taken off it (the kick less the
        # snare is the kick); the hats are in the cymbals
        minus = [
            p
            for p in minus
            if not PARTS[p][2]
            or PARTS[p][1] in include
            or p in include
            or (p == "hats" and "cymbals" in include)
        ]
    minus = [p for p in minus if not (PARTS[p][2] and PARTS[p][1] in minus)]
    if "cymbals" in minus and "hats" in minus:
        minus.remove("hats")
    made = Plan(tuple(include), tuple(minus))
    if include == [ALL] and not minus:
        return Refusal(
            "That is the whole song: the mix lane plays it.", _names(PARTS)[:4]
        )
    if not made.of(("drums", "bass", "other", "vocals", *SIX)):
        return Refusal("That leaves nothing to play.", _names(include))
    return made


def _spelled(word: str) -> str:
    """A word as the vocabulary spells it: itself, or the one it is a slip
    of. Short words are never corrected ("bus" is not "bass")."""
    if word in _TABLE or word in _FILLER or len(word) < 4 or word.isdigit():
        return word
    near = difflib.get_close_matches(word, _SPELL, 1, 0.78)
    return near[0] if near else word


def read(text: str) -> Plan | Refusal:
    """What was asked for, from the words alone (the module's docstring)."""
    low = text[:MAX_CHARS].lower().replace("'", "").replace("’", "")
    low = re.sub(r"\b(\w+?)s?less\b", lambda m: _less_word(m), low)
    tokens = re.findall(r"[a-z0-9]+|[&+,/]", low)
    words = [_spelled(t) for t in tokens]
    include: list[str] = []
    minus: list[str] = []
    near: list[tuple[str, tuple[str, ...]]] = []
    unknown: list[str] = []
    into, i = include, 0
    if words[:1] == ["take"] and "out" in words[2:]:
        into = minus  # "take the drums out"
    while i < len(words):
        for size in range(min(_LONGEST, len(words) - i), 0, -1):
            phrase = " ".join(words[i : i + size])
            if phrase in _TABLE:
                kind, value = _TABLE[phrase]
                break
        else:
            size, kind, value = 1, "", None
        word = " ".join(tokens[i : i + size])
        i += size
        if kind == "part":
            into.extend(value)
        elif kind == "near":
            near.append((word, value))
        elif kind == "instrumental":
            minus.append("vocals")
            include.append(ALL)
        elif kind == "all":
            if words[i - size : i] != ["all"] or into is include:
                include.append(ALL)
        elif kind == "less":
            into = minus
        elif kind == "and" and word in ("just", "only", "keep"):
            into = include
        elif kind == "after":
            minus.extend(include)
            include.clear()
        elif not kind and word not in _FILLER and word not in "&+,/":
            unknown.append(word)
    if unknown:
        said = ", ".join(f"“{w}”" for w in unknown[:3])
        known = _names([*include, *minus]) or SUGGESTIONS[:4]
        return Refusal(f"No part here is called {said}.", known, tuple(unknown))
    if near:
        word, parts = near[0]
        return Refusal(f"No stem holds “{word}” on its own. Nearest:", _names(parts))
    if not include and not minus:
        return Refusal("Say which part to pull out.", SUGGESTIONS[:4])
    return plan(include, minus)


def _less_word(m: re.Match) -> str:
    """ "drumless" is "no drum"; "regardless" is left alone."""
    stem = m.group(1)
    known = _TABLE.get(stem) or _TABLE.get(stem + "s")
    return f"no {stem}" if known and known[0] == "part" else m.group(0)


# --- Gemini, for the words nothing here knows ---------------------------------

SYSTEM = """You translate a musician's words into parts of a mixed song that \
a stem separator can give them. Answer only with parts from the list. \
`include` is what they want to hear, `minus` what they want taken away; \
"everything" in `include` is the whole song. If what they mean is not one of \
the parts, or you are not sure, leave `include` and `minus` empty and put the \
closest parts in `nearest`. Never stretch a word to fit: a trumpet is not \
"other", it is something no part holds by itself.

Parts: vocals, drums, bass, guitar, piano, other (every other instrument \
together), kick, snare, clap, hats, cymbals, sub (the lowest bass), lead \
(lead vocals), backing (backing vocals)."""

_LIST = {
    "type": "array",
    "items": {"type": "string", "enum": list(PARTS)},
    "maxItems": 6,
}
SCHEMA = {
    "type": "object",
    "properties": {
        "include": {
            "type": "array",
            "items": {"type": "string", "enum": [ALL, *PARTS]},
            "maxItems": 6,
        },
        "minus": _LIST,
        "nearest": _LIST,
    },
    "required": ["include", "minus", "nearest"],
}


def available(config: AgentConfig | None = None) -> str | None:
    """None when Gemini can be asked, else why not (`takecoach`'s rule)."""
    return takecoach.available(config)


def ask(text: str, *, config: AgentConfig | None = None, client=None) -> Plan | Refusal:
    """The words mapped onto `PARTS` by Gemini. Raises `AgentError` (its
    message scrubbed) when the call fails or the answer is not the JSON
    asked for; anything in it outside the vocabulary is dropped."""
    config = config or load_config()
    secrets = (config.api_key,) if config.api_key else ()
    text = " ".join(text.split())[:MAX_CHARS]
    try:
        from google.genai import types

        client = client or takecoach.client_for(config)
        reply = client.models.generate_content(
            model=config.model,
            contents=f"They typed: {text}",
            config=types.GenerateContentConfig(
                automatic_function_calling=types.AutomaticFunctionCallingConfig(
                    disable=True
                ),
                thinking_config=types.ThinkingConfig(thinking_level="low"),
                system_instruction=SYSTEM,
                response_mime_type="application/json",
                response_json_schema=SCHEMA,
                temperature=0.0,
            ),
        )
        data = json_answer(reply)
    except AgentError:
        raise
    except Exception as err:  # the network, the SDK, the JSON: one message
        raise AgentError(
            scrub(f"Gemini could not be reached: {err}", secrets)
        ) from None
    if not isinstance(data, dict):
        raise AgentError("Gemini's answer was not the shape asked for.")

    def parts(key: str, extra=()) -> list[str]:
        got = data.get(key)
        got = got if isinstance(got, list) else []
        return [p for p in got if isinstance(p, str) and (p in PARTS or p in extra)]

    include, minus = parts("include", (ALL,)), parts("minus")
    if include or minus:
        return plan(include, minus)
    nearest = _names(parts("nearest")) or SUGGESTIONS[:4]
    return Refusal(f"No stem holds “{text[:60]}” on its own. Nearest:", nearest)
