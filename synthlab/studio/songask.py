"""Ask for a part: the Song page's chat bar. A line of plain words ("a
rolling bassline under Drop 1, darker") becomes a few ACTIONS on the song —
a part written by one of the generators on a new or an idle track, notes or
hits written out, a part made busier, a tone, a level — and `apply` checks
and does them on a copy of the song: one undo step.

Two readers make the same actions:

- `read`, the words themselves: no network, no key. It knows the generators
  (bass, chords, pad, arp, lead, a beat, a fill, a build), what a sound is
  called and is like (`soundfind`), the song's own sections and tracks, and
  busier / simpler / another / darker / brighter / louder / quieter / take
  it out;
- `ask`, one Gemini call when a key is set: the song as text goes, the
  actions come back as JSON (`schema`). It can also write the notes itself.
  Used when the words are more than `read` is sure of (`Plan.sure`).

What is sent is the song's tempo, key, chords, its sections, its tracks'
names, sounds and which play where, and the notes of the section the person
is on. No audio. The key, the model and the scrub are the sound agent's
(`gemini`), whose `client_for` the tests replace.

Nothing here trusts an action: a section or a track is matched by name, a
pitch is moved into the key (`takeclean`'s rule), a count is capped, and an
action that cannot be done is a sentence, never an exception."""

from __future__ import annotations

import copy
import random
import re
from dataclasses import dataclass, field

from ..sequencer import midi, name_of
from . import beatgen, gemini, meter, meterops, recipes, soundfind, takeclean
from . import song_model as sm
from .agent.client import AgentError
from .drumfactory import DRUM_KITS
from .drumlab import DRUM_VOICES
from .fxrack import FX_UNITS, MAX_UNITS, clean_chain
from .gen import build, chordtrack
from .gen import drums as dr
from .gen import notes as nt

MAX_WORDS = 400  # characters of a request
MAX_ACTIONS = 8
MAX_NOTES = 128  # in one written part
OPS = ("part", "notes", "hits", "busier", "sparser", "again", "tone", "level", "clear")
OPS += ("sound",)  # a track's own sound, by the sound agent (`AgentService.design`)
MAX_SOUNDS = 2  # a request: each is a turn of its own
KINDS = (
    "bass_rolling",
    "bass_root",
    "bass_offbeat",
    "bass_walk",
    "bass_2step",
    "chords",
    "pad",
    "arp",
    "lead",
    "beat",
    "fill",
    "build",
)
# what a kind is called, the role it plays and the type of sound it wants
WHAT = {
    "bass_rolling": ("rolling bass", "bass", "bass"),
    "bass_root": ("long bass notes", "bass", "bass"),
    "bass_offbeat": ("offbeat bass", "bass", "bass"),
    "bass_walk": ("walking bass", "bass", "bass"),
    "bass_2step": ("two-step sub", "bass", "bass"),
    "chords": ("chords", "chords", "keys"),
    "pad": ("pad", "pad", "pad"),
    "arp": ("arpeggio", "arp", "pluck"),
    "lead": ("melody", "lead", "lead"),
}
# the words a part goes by, the most particular first
_KIND_WORDS = tuple(
    (k, re.compile(rf"\b(?:{w})\b"))
    for k, w in (
        ("bass_rolling", r"roll(?:ing|er) (?:sub|bass\w*)|rolling"),
        ("bass_offbeat", r"off ?beat bass\w*|off-beat bass\w*"),
        ("bass_walk", r"(?:walking|funk\w*|slap) bass\w*"),
        ("bass_2step", r"(?:two|2)[ -]?step (?:sub|bass\w*)|garage bass\w*"),
        ("bass_root", r"sub(?: bass)?|drone|long bass\w*|held bass\w*|root notes?"),
        ("bass_rolling", r"bass ?lines?|bass"),
        ("fill", r"(?:drum )?fills?"),
        ("build", r"(?:drum |snare )?(?:build(?:[ -]?up)?|roll)"),
        ("beat", r"beats?|drums?|groove|kick|percussion|break ?beat"),
        ("arp", r"arps?|arpeggios?|arpeggiat\w+|pluck\w*"),
        ("pad", r"pads?|strings?|atmosphere|ambien\w+|bed|choir"),
        ("chords", r"chords?|stabs?|keys|piano|organ|guitar"),
        (
            "lead",
            r"leads?|melod\w+|riffs?|hooks?|toplines?|bells?|solo|counter ?melod\w+",
        ),
    )
)
_VERBS = (
    ("clear", r"remove|delete|take out|take .+ out|clear|drop out|mute|get rid of"),
    ("sparser", r"less busy|simpl\w+|spars\w+|fewer (?:notes|hits)|thin(?:ner)? out"),
    ("busier", r"busi\w+|more (?:notes|hits|movement|energy)|fill(?:ed)? it in"),
    ("again", r"different|another version|try again|re-?roll|something else|variation"),
)
_NEW = re.compile(r"\b(?:new|add|another|second|extra|layer|on top|also)\b")
_CHANGE = re.compile(r"\b(?:rewrite|replace|change|instead|swap|turn .+ into)\b")
_TONES = (("dark", -1.0, r"dark\w*|warm\w*|duller|muffled|deeper"),
          ("bright", 1.0, r"bright\w*|sharp\w*|crisp\w*|airy|airier"))  # fmt: skip
# what a sound is asked to be that no action here does
_SOUND = re.compile(
    r"\b(?:wid\w+|narrow\w*|mono|stereo|punch\w*|fat\w*|thick\w*|phat\w*|grit\w*|"
    r"dirt\w*|distort\w*|driv\w+|crunch\w*|saturat\w*|detun\w*|unison|wobbl\w*|"
    r"vibrato|tremolo|chorus(?:ed|y)|phas\w+|flang\w*|reverb\w*|echo\w*|delay\w*|"
    r"roomy|spac(?:y|ey|ious)|wet\w*|dr(?:y|ier)|attack|release|sustain|decay|pluckier|"
    r"snapp\w*|smooth\w*|glid\w+|filter\w*|resonan\w+|cutoff|vowel|metallic|glass\w*|"
    r"analog(?:ue)?|vintage|robotic|digital|glitch\w*|sidechain\w*|pump\w*|effects?|"
    r"(?:the|its|'s) (?:sound|tone|timbre))\b"
)
_LEVELS = ((-3.0, r"quiet\w*|soft\w*|lower|turn .+ down|down a bit"),
           (3.0, r"loud\w*|up a bit|turn .+ up"))  # fmt: skip
_ALL = re.compile(
    r"\b(?:whole song|everywhere|every section|all (?:of )?(?:the )?sections)\b"
)
_NOT_SURE = re.compile(
    r"\b(?:like|follow\w*|answer\w*|call|between|bar \d|beat \d|only|until|except|"
    r"syncopat\w+|triplets?|octaves?|notes? of|\d+(?:st|nd|rd|th)|same|copy|why|what|"
    r"how|sounds? off|then|and also)\b|\?"
)


# a place in a song by another name: the word people use, and what a song that
# has no such section calls it
_PLACES = {
    "drop": ("climax", "chorus", "hook", "main"),
    "chorus": ("drop", "hook", "climax"),
    "break": ("breakdown", "bridge", "mid"),
    "breakdown": ("break", "bridge", "mid"),
    "verse": ("groove", "main"),
    "bridge": ("break", "mid"),
    "intro": ("start",),
    "outro": ("end", "ending"),
}


@dataclass
class Plan:
    actions: list[dict] = field(default_factory=list)
    sure: bool = False  # every word that asks for something was understood
    missing: str = ""  # a section it names that the song does not have
    # the track whose sound the words are about, in more than dark or bright:
    # the sound agent's, and `actions` what the words alone can do of it
    sound: str = ""


# --- the words themselves -------------------------------------------------------------


def _named_sections(low: str, song: dict) -> list[str]:
    """The ids of the sections the words name: whole names first ("drop 1"),
    then the word sections share ("the drops"), which of them when the words
    say ("drop 1" of Drop 1a and 1b, "the first drop", "the last chorus")."""
    if _ALL.search(low):
        return [s["id"] for s in song["sections"]]
    names = {s["id"]: s["name"].lower() for s in song["sections"]}
    full = [i for i, n in names.items() if n and re.search(rf"\b{re.escape(n)}\b", low)]
    if full:
        longest = [  # "drop 1b" names itself, not "drop 1"
            i
            for i in full
            if not any(names[i] != names[j] and names[i] in names[j] for j in full)
        ]
        same = {names[i] for i in longest}  # three sections called Chorus
        return _narrowed(longest, names, *same, low) if len(same) == 1 else longest
    out: list[str] = []
    stems = {i: re.sub(r"[\W\d_]+.*$", "", n) for i, n in names.items()}
    for stem in dict.fromkeys(stems.values()):
        if len(stem) < 4 or not re.search(rf"\b{re.escape(stem)}(?:s|es)?\b", low):
            continue
        ids = [i for i in names if stems[i] == stem]
        ids = _narrowed(ids, names, stem, low)
        out += ids
    return out


def _narrowed(ids: list[str], names: dict[str, str], stem: str, low: str):
    """Which of the sections called `stem` the words mean."""
    which = re.search(_which(stem), low)
    if which:
        nth = next((_NTH[w] for w in which.groups() if w in _NTH), None)
        nth = nth or int(re.sub(r"\D", "", which[0]))
        numbers = {
            i: int(m[1])
            for i in ids
            if (m := re.match(rf"{re.escape(stem)}\W*(\d+)", names[i]))
        }
        if numbers:
            nth = max(numbers.values()) if nth < 0 else nth
            return [i for i in ids if numbers.get(i) == nth]
        at = nth - 1 if nth > 0 else len(ids) - 1
        return ids[at : at + 1]
    return ids


_NTH = {"first": 1, "second": 2, "third": 3, "fourth": 4, "last": -1, "final": -1}


def _which(stem: str) -> str:
    """ "drop 2", "2nd drop", "the second drop" """
    name = re.escape(stem)
    return rf"\b({'|'.join(_NTH)}|\d(?:st|nd|rd|th)) {name}\b|\b{name} \d+\b"


def _named_track(low: str, song: dict) -> dict | None:
    hits = [
        t
        for t in song["tracks"]
        if len(t["name"]) > 2 and re.search(rf"\b{re.escape(t['name'].lower())}\b", low)
    ]
    return max(hits, key=lambda t: len(t["name"]), default=None)


def read(text: str, song: dict, section_id=None, track_id=None) -> Plan:
    """What the words ask for, with the section and the track selected on
    the page as "here" and "it"."""
    low = " ".join(text.lower().replace("’", "'").split())
    named = _named_sections(low, song)
    missing = ""
    if not named and (place := re.search(rf"\b({'|'.join(_PLACES)})s?\b", low)):
        named = next(
            (got for w in _PLACES[place[1]] if (got := _named_sections(w, song))), []
        )
        missing = "" if named else place[1]
    here = [section_id] if sm.section_index(song, section_id) is not None else []
    secs = named or here or [s["id"] for s in song["sections"]]
    track = _named_track(low, song)
    rest = low
    for word in {
        re.sub(r"[\W\d_]+.*$", "", s["name"].lower()) for s in song["sections"]
    }:
        if len(word) >= 4:  # "the second drop" asks for no second anything
            if not named and (one := re.search(_which(word), low)):
                missing = one[0]
            rest = re.sub(_which(word), " ", rest)
    for s in song["sections"]:  # "Build" is a section's name, not a build
        rest = rest.replace(s["name"].lower(), " ") if s["id"] in named else rest
    kinds = [k for k, pattern in _KIND_WORDS if pattern.search(rest)]
    kinds = kinds or [k for k, pattern in _KIND_WORDS if pattern.search(low)]
    # "another lead" is not the track called Lead; "a melody on Lead" is
    if track and kinds and _NEW.search(rest):
        name = re.escape(track["name"].lower())
        if not re.search(rf"\b(?:on|onto|to|for|with)\b[^,]*\b{name}\b", low):
            track = None
    verb = next((v for v, p in _VERBS if re.search(rf"\b(?:{p})\b", rest)), None)
    tone = next((d for _n, d, p in _TONES if re.search(rf"\b(?:{p})\b", rest)), None)
    level = next((d for d, p in _LEVELS if re.search(rf"\b(?:{p})\b", rest)), None)
    it = track or next((t for t in song["tracks"] if t["id"] == track_id), None)
    plan = Plan(sure=not missing and not _NOT_SURE.search(rest), missing=missing)
    role = _role_of(kinds[0]) if kinds else None
    # words about something that is there: "make the bass darker", "less busy"
    makes = re.search(r"\b(?:make|turn|get|keep)\b|^\w+er\b", rest)
    about = track
    if role and not track and not _NEW.search(rest):
        about = _playing(song, role, secs) or (
            makes and next(iter(_tracks_of(song, role)), None)
        )
    # a sound in more words than this module has: "wider, with a slow filter"
    of = about or (None if kinds else it)
    about_sound = _SOUND.search(rest) and of and not _NEW.search(rest)
    if about_sound and verb in (None, "busier") and not _NOT_SURE.search(rest):
        plan.sound, verb = of["id"], None
        makes = True
    if verb and (about or it) and not (verb == "again" and _NEW.search(rest)):
        plan.actions.append(
            {"op": verb, "track": (about or it)["id"], "sections": secs}
        )
        return plan
    who = about or it
    if (
        (tone is not None or level is not None)
        and who
        and (not kinds or (about and makes))
    ):
        who = who["id"]
        if tone is not None:
            plan.actions.append({"op": "tone", "track": who, "amount": tone})
        if level is not None:
            plan.actions.append({"op": "level", "track": who, "db": level})
        return plan
    if plan.sound:
        plan.sure = False  # (nothing here can do it)
        return plan
    if kinds:
        plan.actions.append(
            {
                "op": "part",
                "kind": kinds[0],
                "sections": secs,
                "sound": rest,
                "track": track["id"] if track else "",
                # a sound asked for by its character is a new track: the one
                # that is there keeps its own
                "new": not track and (bool(_NEW.search(rest)) or bool(_traits(rest))),
                "change": bool(_CHANGE.search(rest)),
            }
        )
        return plan
    plan.sure = False
    return plan


def _role_of(kind: str) -> str:
    return WHAT[kind][1] if kind in WHAT else "drums"


def _tracks_of(song: dict, role: str) -> list[dict]:
    if role == "drums":
        return [t for t in song["tracks"] if t["kind"] == "drums"]
    return [
        t
        for t in song["tracks"]
        if t["kind"] == "synth"
        and (
            t.get("role") == role
            if t.get("role")
            else re.search(rf"\b{role}\b", t["name"].lower())
        )
    ]


def _playing(song: dict, role: str, secs: list[str]) -> dict | None:
    """The track in `role` that plays in one of `secs`."""
    for t in _tracks_of(song, role):
        if any(s["cells"].get(t["id"]) for s in song["sections"] if s["id"] in secs):
            return t
    return None


# --- a sound from words ---------------------------------------------------------------

_LIKE = {"darker": "dark", "brighter": "bright", "warmer": "warm", "wider": "wide",
         "distorted": "gritty", "dirty": "gritty", "aggressive": "gritty",
         "driven": "gritty", "plucky": "short", "stab": "short", "stabs": "short",
         "evolving": "moving", "wobble": "moving", "soft": "slow", "huge": "wide",
         "big": "wide", "smooth": "clean", "deep": "dark"}  # fmt: skip
_TYPE_WORDS = {"piano": "keys", "organ": "keys", "guitar": "guitar", "bell": "bells",
               "bells": "bells", "strings": "band", "choir": "voice", "brass": "band",
               "pluck": "pluck"}  # fmt: skip


def _traits(low: str) -> set[str]:
    toks = re.findall(r"[a-z0-9&]+", low)
    return {t for w in toks if (t := _LIKE.get(w, w)) in soundfind.TRAIT_WORDS}


def pick_sound(words: str, want: str, seed: int, song: dict) -> dict | None:
    """The recipe the words ask for: one named outright, else the sound of
    the wanted type that is most like them (its genre, its character), a
    near-tie settled by `seed` so another try is another sound."""
    low = " ".join(str(words).lower().replace("-", " ").split())
    toks = set(re.findall(r"[a-z0-9&]+", low))
    want = next((t for w, t in _TYPE_WORDS.items() if w in toks), want)
    traits = _traits(low)
    style = ((song.get("gen") or {}).get("params") or {}).get("style") or ""
    rows, named = [], []
    for f in soundfind.facts().values():
        if f.source != "recipes" or (entry := recipes.get_recipe(f.name)) is None:
            continue
        if len(f.name) > 5 and f.name.lower().replace("-", " ") in low:
            named.append((len(f.name), entry))
        if f.type != want:
            continue
        genres = set(f.genres)
        said = sum(g.replace("-", " ") in low for g in genres)
        score = 3.0 * said + 2.0 * len(traits & set(f.traits)) + (style in genres)
        name = set(re.findall(r"[a-z]+", f.name.lower()))
        score += 1.5 * len(name & (toks - {"bass", "pad", "lead", "a", "the"}))
        rows.append((score, f.name, entry))
    if named:
        return max(named, key=lambda x: x[0])[1]
    if not rows:
        return None
    top = max(s for s, _n, _e in rows)
    close = sorted((r for r in rows if r[0] >= top - 0.5), key=lambda r: r[1])
    return random.Random(seed).choice(close)[2]


def _new_track(song: dict, name: str, role: str, want: str, words: str, seed: int):
    entry = pick_sound(words, want, seed, song)
    init: dict = {}
    if entry:
        init = {
            "patch": copy.deepcopy(entry["patch"]),
            "fx": clean_chain(copy.deepcopy(entry["main_fx"])),
        }
    tid = sm.add_track(
        song,
        "synth",
        str(name or (entry or {}).get("name") or role.title())[:40],
        role=role,
        gain=build.ROLE_GAIN.get(role, 0.8),
        **init,
    )
    return sm._track(song, tid), entry


# --- the actions, checked and done ----------------------------------------------------


def _find(items: list[dict], ref) -> dict | None:
    """By id, then by name (any case)."""
    ref = str(ref or "").strip()
    low = ref.lower()
    return next((x for x in items if x["id"] == ref), None) or next(
        (x for x in items if low and x["name"].strip().lower() == low), None
    )


def sounds_asked(song: dict, actions: list[dict], words: str) -> list[tuple]:
    """(action, its track, what to change) of each `sound` among `actions`
    that the sound agent is to do; one too many, or about no track, says so
    when it is applied."""
    out = []
    for a in actions:
        if a.get("op") != "sound":
            continue
        track = _find(song["tracks"], a.get("track"))
        if track is not None and any(t is track for _a, t, _w in out):
            a["error"] = "one change of a sound a request"
        elif len(out) == MAX_SOUNDS:
            a["error"] = f"{MAX_SOUNDS} sounds a request is the most"
        elif track is not None:
            out.append((a, track, str(a.get("sound") or words)))
    return out


def suggestions(song: dict, gemini: bool = False) -> list[str]:
    """What to ask for in this song, in words `read` is sure of: a part it has
    no track for, a fill, a change to one that is there. With Gemini, one
    question of it."""
    secs = [s["name"] for s in song["sections"]]
    if not secs:
        return []

    def place(*words: str) -> str:
        low = [(w, n) for w in words for n in secs if w in n.lower()]
        return low[0][1] if low else secs[min(1, len(secs) - 1)]

    drop, calm = (
        place("drop", "climax", "chorus", "hook"),
        place("break", "bridge", "intro"),
    )
    out = []
    bass = next(iter(_tracks_of(song, "bass")), None)
    if bass:
        out.append(f"Make {bass['name']} darker")
    else:
        out.append(f"A rolling bassline under {drop}")
    if not _tracks_of(song, "pad"):
        out.append(f"A warm pad in {calm}")
    elif not _tracks_of(song, "arp"):
        out.append(f"An arpeggio in {drop}")
    else:
        out.append(f"A drum fill in {place('build', 'pre')}")
    out.append(f"What is missing from {drop}?" if gemini else f"A beat in {drop}")
    return out


def _sections(song: dict, refs, default: list[str]) -> list[dict]:
    refs = refs if isinstance(refs, list) else [refs] if refs else []
    if any(str(r).lower() in ("all", "*", "everywhere") for r in refs):
        return list(song["sections"])
    got = [s for r in refs if (s := _find(song["sections"], r)) is not None]
    if not got and refs:
        raise sm.SongError(f"No section called {str(refs[0])[:40]}.")
    got = got or [s for s in song["sections"] if s["id"] in default]
    if not got:
        raise sm.SongError("Add a section first: a part needs somewhere to play.")
    return [s for s in song["sections"] if any(s is g for g in got)]


def _where(secs: list[dict], song: dict) -> str:
    if len(secs) == len(song["sections"]) and len(secs) > 1:
        return "the whole song"
    names = list(dict.fromkeys(s["name"] for s in secs))
    if len(names) > 3:
        return f"{names[0]}, {names[1]} and {len(names) - 2} more"
    return " and ".join([", ".join(names[:-1]), names[-1]]) if names[1:] else names[0]


def _bars(secs: list[dict], most: int = build.PATTERN_BARS) -> int:
    """How long one pattern can be without growing any of the sections."""
    short = min(s["bars"] for s in secs)
    return max(b for b in (1, 2, 4, 8) if b <= min(short, most))


def _place(song: dict, track: dict, secs: list[dict], kind, name, data) -> None:
    pid = sm.add_pattern(song, kind, str(name)[:40], data)
    for s in secs:
        sm._drop_span(s, track["id"])
        sm.set_cell(song, s["id"], track["id"], pid)


def _drums(song: dict, words: str) -> tuple[dict, bool]:
    got = next((t for t in song["tracks"] if t["kind"] == "drums"), None)
    if got:
        return got, False
    kit = _style(words, song)[1]
    tid = sm.add_track(
        song, "drums", "Drums", role="drums", drum_params=copy.deepcopy(kit["params"])
    )
    return sm._track(song, tid), True


_BEATS = {"garage": "two-step", "ukg": "two-step", "2 step": "two-step",
          "house": "four-floor", "four on the floor": "four-floor", "breaks": "breaks",
          "breakbeat": "breaks", "hip hop": "boom-bap", "hiphop": "boom-bap",
          "jungle": "jungle", "drum and bass": "dnb", "drum & bass": "dnb",
          "lo fi": "lofi", "half time": "sparse", "psychedelic": "psych"}  # fmt: skip


def _style(words: str, song: dict) -> tuple[str, dict]:
    """The beat the words name (a style, a kit or another word for one) and
    a kit for it; else the song's own."""
    low = " " + " ".join(str(words).lower().replace("-", " ").split()) + " "
    names = {k.replace("-", " "): k for k in beatgen.STYLES} | _BEATS
    names |= {k.lower(): v["style"] for k, v in DRUM_KITS.items()}
    hit = max((n for n in names if f" {n} " in low), key=len, default=None)
    from .gen import styles

    own = ((song.get("gen") or {}).get("params") or {}).get("style")
    kit = DRUM_KITS[(styles.STYLES.get(own) or styles.STYLES[styles.DEFAULT])["kit"]]
    if hit is None:
        return kit["style"], kit
    style = names[hit]
    return style, next((k for k in DRUM_KITS.values() if k["style"] == style), kit)


def _track_for(song: dict, a: dict, role: str, want: str, secs, seed: int):
    """The track a part goes on: the one asked for; else one in that role
    that is silent there; else a new one, with the sound the words ask for.
    What a playing track holds is replaced only when that was asked for, or
    when the song has no room for another track — which the third value says."""
    ref = a.get("track")
    if ref and not a.get("new"):
        got = _find(song["tracks"], ref)
        if got is not None:
            if got["kind"] != "synth":
                raise sm.SongError(f"{got['name']} plays no notes: pick a synth track.")
            return got, None, ""
    if not a.get("new"):
        ids = {s["id"] for s in secs}
        for t in _tracks_of(song, role):
            busy = any(
                s["cells"].get(t["id"]) for s in song["sections"] if s["id"] in ids
            )
            if a.get("change") or not busy:
                return t, None, ""
    if sum(t["kind"] == "synth" for t in song["tracks"]) >= sm.TRACK_KINDS["synth"]:
        full = f"The song has its {sm.TRACK_KINDS['synth']} synth tracks"
        asked = set(re.findall(r"\w{3,}", f"{a.get('sound')} {a.get('name')}".lower()))
        t = max(  # the one the words sound most like
            _tracks_of(song, role),
            key=lambda t: len(asked & set(re.findall(r"\w{3,}", t["name"].lower()))),
            default=None,
        )
        if t is None:
            raise sm.SongError(
                f"{full}, and none of them plays a {role} part. Name the track to "
                "use, or delete one."
            )
        return t, None, f" {full}, so it took the place of what was there."
    name = str(a.get("name") or "").strip()
    words = str(a.get("sound") or "")
    return *_new_track(song, name, role, want, words, seed), ""


def _part(song: dict, a: dict, secs: list[dict], seed: int) -> str:
    kind = str(a.get("kind"))
    if kind == "beat":
        track, _new = _drums(song, a.get("sound") or "")
        style = _style(a.get("sound") or "", song)[0]
        m = sm.section_meter(song, secs[0])
        steps = meter.sixteenths_choice(m)
        lane = dr.beat(style, seed, min(2, _bars(secs)), steps, meter=m)
        if m != "4/4":
            lane = {**lane, "meter": m}
        gen = {"kind": "beat", "seed": seed, "params": {"style": style}}
        _place(song, track, secs, "drums", f"{style} beat", {**lane, "gen": gen})
        return f"A {style.replace('-', ' ')} beat in {_where(secs, song)}."
    if kind in ("fill", "build"):
        track, new = _drums(song, a.get("sound") or "")
        if new:
            raise sm.SongError("There are no drums to fill yet: ask for a beat first.")
        for s in secs:
            build.write(song, track["id"], kind, seed, None, s["id"])
        return f"A drum {kind} in {_where(secs, song)}."
    if kind not in WHAT:
        raise sm.SongError("That is not a part the studio can write.")
    said, role, want = WHAT[kind]
    track, entry, note = _track_for(song, a, role, want, secs, seed)
    params: dict = {}
    if kind == "lead":
        params["density"] = min(1.0, max(0.2, _num(a.get("density"), 0.6)))
    reg = "sub" if kind == "bass_2step" else nt.KIND_REGISTER[kind]
    gen = {
        "kind": kind,
        "seed": seed,
        "params": {**params, "part": f"t:{track['id']}", "reg": reg},
    }
    lane = build.note_lane(song, gen, _bars(secs), build._kick_of(song))
    m = sm.section_meter(song, secs[0])
    if m != "4/4":
        lane = {**meterops.beat_fit(lane, m), "meter": m}
    _place(song, track, secs, "notes", said, {**lane, "gen": gen})
    if not track.get("role"):
        track["role"] = role
    on = f"{track['name']}, a new track" if entry else track["name"]
    return f"{said.capitalize()} in {_where(secs, song)}, on {on}.{note}"


def _num(raw, default: float) -> float:
    try:
        v = float(raw)
    except TypeError, ValueError:
        return default
    return v if v == v and abs(v) < 1e6 else default


def _pitch(raw, key) -> str | None:
    """A note name in the song's key: the nearest note of the scale."""
    try:
        m = midi(str(raw))
    except KeyError, ValueError, IndexError, TypeError:
        return None
    if not 12 <= m <= 120:
        return None
    return name_of(takeclean.to_key(m, key))


def _written(song: dict, a: dict, secs: list[dict], seed: int) -> str:
    """Notes or hits Gemini wrote out: `at` and `beats` in beats from the
    part's start, on a sixteenth grid."""
    drums = a["op"] == "hits"
    m = sm.section_meter(song, secs[0])
    spb, per_beat = meter.sixteenths_choice(m), 4
    bars = _bars(secs, max(1, int(_num(a.get("bars"), 4))))
    total = bars * spb
    rows = [n for n in a.get("notes") or [] if isinstance(n, dict)][:MAX_NOTES]
    cells: dict[tuple[str, int], None] = {}
    vel: dict[str, float] = {}
    cuts: list[list] = []
    key = {(chordtrack.key_pc(song) + i) % 12 for i in chordtrack.scale_of(song)}
    for n in sorted(rows, key=lambda n: _num(n.get("at"), 0.0)):
        s = round(_num(n.get("at"), -1.0) * per_beat)
        if not 0 <= s < total:
            continue
        v = min(1.0, max(0.1, _num(n.get("velocity"), 0.8)))
        what = str(n.get("voice")) if drums else _pitch(n.get("pitch"), key)
        if what is None or (drums and what not in DRUM_VOICES):
            continue
        size = 1 if drums else max(1, round(_num(n.get("beats"), 1.0) * per_beat))
        if (what, s) in cells or (what, s - 1) in cells:
            # the note before it on this key stops where this one starts
            if not drums:
                cuts.append([what, s])
        for k in range(s, min(total, s + size)):
            cells[(what, k)] = None
        vel[str(s)] = max(v, vel.get(str(s), 0.0))
    if not cells:
        raise sm.SongError("Nothing in that part could be placed on the grid.")
    data: dict = {"meter": m} if m != "4/4" else {}
    if drums:
        track, _new = _drums(song, a.get("sound") or "")
        data |= {"bars": bars, "steps": spb, "drums": [list(c) for c in cells]}
        data["drum_vel"] = vel
        _place(song, track, secs, "drums", a.get("name") or "written beat", data)
        return f"{len(cells)} hits in {_where(secs, song)}, on {track['name']}."
    role = str(a.get("role") or "lead")
    role = role if role in ("bass", "chords", "pad", "arp", "lead") else "lead"
    want = {"chords": "keys", "arp": "pluck"}.get(role, role)
    track, entry, note = _track_for(song, a, role, want, secs, seed)
    data |= {
        "bars": bars,
        "steps_per_bar": spb,
        "cells": [list(c) for c in cells],
        "velocities": vel,
        "cuts": cuts,
    }
    _place(song, track, secs, "notes", a.get("name") or role, data)
    on = f"{track['name']}, a new track" if entry else track["name"]
    return f"A {bars}-bar {role} line in {_where(secs, song)}, on {on}.{note}"


def _own(song: dict, track: dict, secs: list[dict]) -> dict:
    """The song seen through `secs` alone, its patterns made theirs: what a
    whole-track tool changes stays in those sections."""
    ids = {s["id"] for s in secs}
    made: dict[str, str] = {}
    for s in secs:
        pid = s["cells"].get(track["id"])
        if not pid:
            continue
        if any(u not in ids for u in sm.pattern_usage(song, pid)):
            if pid not in made:
                made[pid] = sm.copy_pattern(song, pid)
            s["cells"][track["id"]] = made[pid]
    return {**song, "sections": secs}


def _plays(section: dict, tid: str) -> bool:
    return bool(section["cells"].get(tid)) or any(
        x["track_id"] == tid for x in section["audio"]
    )


def _change(song: dict, a: dict, secs: list[dict], seed: int) -> str:
    track = _find(song["tracks"], a.get("track"))
    if track is None:
        raise sm.SongError("Say which track, or click one of its blocks first.")
    op, name = a["op"], track["name"]
    if op == "sound":
        made = a.get("made")
        if not made:
            raise sm.SongError(
                f"{name}'s sound stays as it is: {a.get('error') or 'no change'}."
            )
        if any(track.get(k) != v for k, v in made["was"].items()):
            raise sm.SongError(f"You changed {name} while it worked: yours stays.")
        for k, v in made["sound"].items():
            if v is not None:
                track[k] = copy.deepcopy(v)
        return f"{name}: {a['said']}"
    if op == "tone":
        up = max(-1.0, min(1.0, _num(a.get("amount"), -1.0)))
        _tone(track, up)
        return f"{name} is {'brighter' if up > 0 else 'darker'}."
    if op == "level":
        db = max(-12.0, min(12.0, _num(a.get("db"), -3.0)))
        track["gain"] = round(min(1.5, max(0.0, track["gain"] * 10 ** (db / 20))), 3)
        return f"{name} {'up' if db > 0 else 'down'} {abs(db):g} dB."
    secs = [s for s in secs if _plays(s, track["id"])]
    if not secs:
        raise sm.SongError(f"{name} plays nothing there.")
    if op == "clear":
        for s in secs:
            if track["kind"] == "audio":
                s["audio"] = [x for x in s["audio"] if x["track_id"] != track["id"]]
            else:
                sm.set_cell(song, s["id"], track["id"], None)
        return f"{name} is out of {_where(secs, song)}."
    if track["kind"] == "audio":
        raise sm.SongError(f"{name} is a recording: it has no notes to change.")
    view = _own(song, track, secs)
    if op == "again":
        build.reroll(view, track["id"], seed)
        return f"Another {name} in {_where(secs, song)}."
    if not build.vary(view, track["id"], op, 0.35, seed):
        raise sm.SongError(f"{name} can't get any {op}.")
    return f"{name} is {op} in {_where(secs, song)}."


def _tone(track: dict, up: float) -> None:
    """Darker or brighter: the filter of a synth's own sound, and 4 dB of its
    EQ's top (one is added when the rack has room and none)."""
    patch = track.get("patch")
    if patch and isinstance(patch.get("cutoff"), int | float):
        patch["cutoff"] = min(18_000.0, max(120.0, patch["cutoff"] * 2 ** (0.7 * up)))
    fx = track.setdefault("fx", [])
    unit = next((u for u in fx if u["kind"] == "eq"), None)
    if unit is None and len(fx) < MAX_UNITS:
        fx.append({"kind": "eq", "params": {}})
        track["fx"] = fx = clean_chain(fx)
        unit = next((u for u in fx if u["kind"] == "eq"), None)
    if unit is not None:
        lo, hi, _d = FX_UNITS["eq"]["params"]["high"]
        was = float(unit["params"].get("high", 0.0))
        unit["params"]["high"] = min(hi, max(lo, was + 4.0 * up))


def apply(song: dict, actions, seed: int, default: list[str]) -> tuple[list[str], dict]:
    """Do the actions on `song` (in place): a sentence each, and where to
    listen ({"section": id}). `default`: the sections an action that names
    none is for. One that cannot be done is said and skipped; none that can
    is a SongError."""
    said: list[str] = []
    refused: list[str] = []
    heard: dict = {}
    for i, a in enumerate(list(actions or [])[:MAX_ACTIONS]):
        if not isinstance(a, dict) or a.get("op") not in OPS:
            continue
        work = copy.deepcopy(song)
        try:
            secs = _sections(work, a.get("sections"), default)
            fn = {"part": _part, "notes": _written, "hits": _written}.get(
                a["op"], _change
            )
            said.append(fn(work, a, secs, seed + i))
        except sm.SongError as err:
            refused.append(str(err))
            continue
        song.clear()
        song.update(work)
        if a["op"] == "sound":  # where it plays, here if it does
            tid = _find(song["tracks"], a["track"])["id"]
            on = [x for x in [*secs, *song["sections"]] if _plays(x, tid)]
            if on:
                heard.setdefault("section", on[0]["id"])
        elif a["op"] not in ("clear", "level"):
            heard.setdefault("section", secs[0]["id"])
    if not said:
        raise sm.SongError(
            refused[0]
            if refused
            else "Say what to add and where: “a rolling bassline under Drop 1”."
        )
    return said + refused, heard


# --- Gemini ---------------------------------------------------------------------------

SYSTEM = """You write parts into someone's song in a music studio. They type \
what they want in plain words; you answer with a few actions the studio carries \
out, and one short line about what you did, the way a producer would say it.

Actions (`op`):
- part: a part from the studio's own generators, which follow the song's chord \
track and lock to its kick. `kind` is one of the listed. Prefer this whenever \
a generator does what was asked. `sound` is words for the sound of a new track \
("dark rolling sub", "warm analog pad").
- notes: a part you write out: `role` (bass/chords/pad/arp/lead), `name` (2-3 \
words), `bars` (1, 2, 4 or 8: it repeats to fill the section), `notes` [{at, \
beats, pitch, velocity}] — `at` in beats from the part's start (0 is the first \
beat; sixteenths are 0.25), pitch like A2, velocity 0.1-1. Use it for a \
specific line, a call and response, something between other parts.
- hits: the same for drums: notes [{at, voice, velocity}].
- busier / sparser / again (another roll of its generator) / clear: what \
`track` plays in `sections`.
- sound: change how `track` sounds in any way (wider, more movement, a slower \
attack, grit, an effect): `sound` is what to change, in the user's words. A \
sound designer with the track's synth and effects does it. Prefer it to tone \
when they ask for more than darker or brighter; at most two a request.
- tone: `track`, `amount` -1 (darker) to 1 (brighter). level: `track`, `db`.

Rules:
- `sections` are names or ids from the list; leave it out for the section they \
are on. `track` is a track from the list when they mean one that exists; `new` \
true for a new track. A part for a role that already plays there goes on a new \
track unless they ask to change it.
- Stay in the key and on the chords; leave room for what already plays (keep a \
lead out of the vocal's way, one bass at a time).
- Only what they asked for. If they only ask a question, answer it in `reply` \
and return no actions."""


def schema() -> dict:
    s = {"type": "string"}
    n = {"type": "number"}
    return {
        "type": "object",
        "properties": {
            "reply": s,
            "actions": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "op": {"type": "string", "enum": list(OPS)},
                        "kind": {"type": "string", "enum": list(KINDS)},
                        "sections": {"type": "array", "items": s},
                        "track": s,
                        "new": {"type": "boolean"},
                        "change": {"type": "boolean"},
                        "name": s,
                        "sound": s,
                        "role": s,
                        "bars": {"type": "integer"},
                        "amount": n,
                        "db": n,
                        "notes": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "at": n,
                                    "beats": n,
                                    "pitch": s,
                                    "voice": s,
                                    "velocity": n,
                                },
                                "required": ["at"],
                            },
                        },
                    },
                    "required": ["op"],
                },
            },
        },
        "required": ["reply", "actions"],
    }


def _notes_line(p: dict) -> str:
    if p["kind"] == "drums":
        by: dict[str, list[str]] = {}
        for v, s in p["drums"]:
            by.setdefault(v, []).append(f"{int(s) * 4 / p['steps']:g}")
        return "; ".join(f"{v} at {' '.join(x)}" for v, x in by.items())[:900]
    per = p["steps_per_bar"] / 4
    return " ".join(
        f"{pitch}@{s / per:g}x{n / per:g}" for pitch, s, n in nt.runs(p)[:96]
    )[:1200]


def brief(song: dict, text: str, section_id=None, track_id=None) -> str:
    """The song as text, and what was asked."""
    at = sm.section_index(song, section_id)
    here = song["sections"][at] if at is not None else None
    lines = [
        f"Song: {song.get('title') or 'untitled'}. {song['bpm']:g} bpm, "
        f"{song.get('meter') or '4/4'}, key {song['root']} {song['scale_name']}.",
        f"Chord track: {chordtrack.label(song)}",
        "",
        "Sections in order (name, bars x repeats: the tracks that play):",
    ]
    names = {t["id"]: t["name"] for t in song["tracks"]}
    for s in song["sections"]:
        on = [names[t] for t, p in s["cells"].items() if p and t in names]
        on += dict.fromkeys(
            names[a["track_id"]] for a in s["audio"] if a["track_id"] in names
        )
        lines.append(
            f"- {s['name']} [{s['id']}], {s['bars']}x{s['repeats']}: "
            f"{', '.join(on) or 'nothing'}"
        )
    lines += ["", "Tracks (name, kind, role, sound):"]
    for t in song["tracks"]:
        sound = (t.get("patch") or {}).get("name") or t["kind"]
        lines.append(f"- {t['name']}, {t['kind']}, {t.get('role') or '-'}, {sound}")
    if here:
        lines += ["", f"What plays in {here['name']} (pitch@beat x beats, bars of 4):"]
        for tid, pid in here["cells"].items():
            if p := song["patterns"].get(pid or ""):
                lines.append(f"- {names.get(tid, tid)}: {_notes_line(p)}")
    lines += [
        "",
        f"They are on: {here['name'] if here else 'the whole song'}"
        + (f", track {names[track_id]}" if track_id in names else "")
        + ".",
        f"Generators for `kind`: {', '.join(KINDS)}.",
        f"Drum voices: {', '.join(DRUM_VOICES)}.",
        "",
        f"They ask: {text}",
    ]
    return "\n".join(lines)


def ask(text_brief: str, *, config=None, client=None) -> dict:
    """One Gemini call: {"actions", "reply", "tokens"}. AgentError (its
    message scrubbed) when it fails or answers something else."""
    got = gemini.ask(
        SYSTEM, text_brief, schema(), temperature=0.8, config=config, client=client
    )
    if not isinstance(got.data.get("actions"), list):
        raise AgentError("Gemini's answer was not the shape asked for.")
    return {
        "actions": [
            {k: v for k, v in a.items() if k not in ("made", "error", "said")}
            for a in got.dicts("actions")[:MAX_ACTIONS]
        ],
        "reply": got.text(got.data.get("reply")),
        **got.used,
    }
