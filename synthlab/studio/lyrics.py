"""The words of a vocal clip, and when each is sung: what a take on the Song
page shows under its waveform.

They live in the clip's meta — `"words": [[text, start, end], …]`, seconds
from the clip's start, `"line": True` ending a line as a fourth value — so
they go where the recording goes: another song, a project file, a rename.

- `align` puts typed words on the singing: the voiced spans of the clip
  (`analysis.voiced.syllables`) shared out by how many syllables each word
  has. An estimate: it knows where somebody sings, not which word it is.
  Words that were there before keep their times when the text is edited.
- `hear` asks Gemini to write down what is sung (the clip's audio is sent,
  and the button says so): lines with a rough start and end, whose words are
  then put on the voiced spans between those.
- `lines` is what a take draws: the lines inside the part of the clip it
  plays, each word placed."""

from __future__ import annotations

import difflib
import re

import numpy as np

from ..analysis import voiced
from ..core import SR
from . import clips, limits, takecoach
from .agent.client import AgentError, json_answer
from .agent.config import scrub

MAX_TEXT = 4000  # characters of one clip's lyrics
MAX_WORDS = 600
BREATH = 0.25  # s of silence between two sung phrases
GAP = 0.7  # s of silence that starts a new line where none was written


def syllable_count(word: str) -> int:
    """How many syllables a word has, near enough to share time by."""
    low = re.sub(r"[^a-zà-ÿ]", "", word.lower())
    n = len(re.findall(r"[aeiouyà-ÿ]+", low))
    if low.endswith("e") and not low.endswith(("le", "ee")) and n > 1:
        n -= 1
    return max(1, n)


def clean(raw) -> list[list]:
    """Stored words, checked: [text, start, end(, True)], in time order."""
    out: list[list] = []
    for w in raw if isinstance(raw, list) else ():
        if not isinstance(w, list) or not 3 <= len(w) <= 4 or len(out) >= MAX_WORDS:
            continue
        text, a, b = w[:3]
        ok = isinstance(text, str) and text.strip()
        if not ok or not clips.meta_number(a) or not clips.meta_number(b):
            continue
        if 0 <= a <= b <= 3600:
            row = [" ".join(text.split())[:40], round(float(a), 3), round(float(b), 3)]
            out.append(row + ([True] if w[3:] == [True] else []))
    return sorted(out, key=lambda w: w[1])


def text_of(words: list[list]) -> str:
    """The words as they are edited: a line a line."""
    out = ""
    for w in words:
        out += w[0] + ("\n" if len(w) > 3 else " ")
    return out.strip()


def _split(text: str) -> list[tuple[str, bool]]:
    """(word, ends its line), without "[Verse 1]" headings."""
    out: list[tuple[str, bool]] = []
    for line in str(text)[:MAX_TEXT].splitlines():
        row = re.sub(r"\[[^\]]*\]", " ", line).split()
        out += [(w[:40], i == len(row) - 1) for i, w in enumerate(row)]
    return out[:MAX_WORDS]


def spans_of(audio: np.ndarray, sr: int = SR) -> list[tuple[float, float]]:
    """Where the clip sings, in seconds; all of it when nothing says."""
    got = voiced.syllables(audio, max_spans=256, sr=sr)
    return [(a / sr, b / sr) for a, b in got] or [(0.0, len(audio) / sr)]


def _phrases(spans) -> list[tuple[float, float]]:
    """The spans joined into phrases: apart by a breath."""
    out: list[tuple[float, float]] = []
    for a, b in spans:
        if out and a - out[-1][1] < BREATH:
            out[-1] = (out[-1][0], b)
        else:
            out.append((a, b))
    return out


def _share(words, spans, lo: float, hi: float) -> list[list]:
    """The words over the voiced time in [lo, hi), by their syllables."""
    inside = [(max(a, lo), min(b, hi)) for a, b in spans if b > lo and a < hi]
    inside = inside or [(lo, hi)]
    ends = np.cumsum([b - a for a, b in inside])
    total = float(ends[-1])
    weight = np.cumsum([0, *(syllable_count(w) for w, _e in words)])

    def at(x: float, end: bool) -> float:
        i = int(np.searchsorted(ends, x - 1e-9 if end else x + 1e-9))
        i = min(i, len(inside) - 1)
        return float(inside[i][0] + x - (ends[i - 1] if i else 0.0))

    out = []
    for (w, last), a, b in zip(words, weight, weight[1:], strict=False):
        s = at(total * a / weight[-1], False)
        e = max(s, at(total * b / weight[-1], True))
        out.append([w, round(s, 3), round(e, 3)] + ([True] if last else []))
    return out


def align(text: str, spans, length: float, was=()) -> list[list]:
    """Typed words, timed. `was`: the clip's words before the edit — a run of
    the same words keeps its times, and only what changed is placed again,
    between its neighbours."""
    words = _split(text)
    if not words:
        return []
    was = list(was)
    if not was:
        rows: list[list] = [[]]
        for w in words:
            rows[-1].append(w)
            if w[1]:
                rows.append([])
        rows = [r for r in rows if r]
        sung = _phrases(spans)
        if len(rows) == len(sung):  # a line a phrase: each on its own
            return [
                w
                for r, (a, b) in zip(rows, sung, strict=True)
                for w in _share(r, spans, a, b)
            ]
        return _share(words, spans, 0.0, length)
    key = [re.sub(r"\W", "", w.lower()) for w, _e in words]
    old = [re.sub(r"\W", "", w[0].lower()) for w in was]
    out: list[list] = []
    match = difflib.SequenceMatcher(a=old, b=key, autojunk=False)
    for op, a, b, c, d in match.get_opcodes():
        if op == "equal":
            for w, (text_, last) in zip(was[a:b], words[c:d], strict=True):
                out.append([text_, w[1], w[2]] + ([True] if last else []))
        elif d > c:
            lo = was[a - 1][2] if a else 0.0
            hi = was[b][1] if b < len(was) else length
            out += _share(words[c:d], spans, lo, max(hi, lo + 0.05))
    return out


def lines(words: list[list], lo: float, hi: float) -> list[dict]:
    """The lines sung in the seconds [lo, hi) of a clip: `{text, at, len,
    room}`, the places as shares of that window (`room`: up to the next
    line). A line ends where one was written, or at a silence."""
    size = max(1e-6, hi - lo)
    rows: list[list[list]] = [[]]
    for w in words:
        if not lo <= (w[1] + w[2]) / 2 < hi:  # a word is where most of it is
            continue
        if rows[-1] and w[1] - rows[-1][-1][2] > GAP:
            rows.append([])
        rows[-1].append(w)
        if len(w) > 3:
            rows.append([])
    out = []
    for row in rows:
        if row:
            a, b = max(lo, row[0][1]), min(hi, row[-1][2])
            out.append(
                {
                    "text": " ".join(w[0] for w in row),
                    "at": (a - lo) / size,
                    "len": (b - a) / size,
                }
            )
    for x, y in zip(out, out[1:], strict=False):
        x["room"] = y["at"] - x["at"]  # as far as the next line
    if out:
        out[-1]["room"] = 1.0 - out[-1]["at"]
    return out


# --- Gemini writes them down ----------------------------------------------------------

SYSTEM = """You write down the words sung or spoken in a recording. Return the \
lines in order: `text` exactly as sung (no headings, no notes about the music, \
no words you are not sure were sung), `start` and `end` in seconds from the \
beginning of the recording. A new line where the singer breathes. If nobody \
sings or speaks, return no lines."""

SCHEMA = {
    "type": "object",
    "properties": {
        "lines": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "start": {"type": "number"},
                    "end": {"type": "number"},
                },
                "required": ["text", "start", "end"],
            },
        }
    },
    "required": ["lines"],
}


def _wav(audio: np.ndarray, sr: int) -> bytes:
    """The clip as the 16 kHz mono WAV that is sent: a voice needs no more."""
    from scipy.signal import resample_poly

    from ..audio import wav_bytes

    mono = audio.mean(axis=1) if audio.ndim == 2 else audio
    if sr > 16_000:
        g = np.gcd(sr, 16_000)
        mono = resample_poly(mono, 16_000 // g, sr // g)
        sr = 16_000
    return wav_bytes(mono, sr)


def hear(audio: np.ndarray, sr: int, *, config=None, client=None) -> list[list]:
    """What is sung in the clip, timed. AgentError when Gemini cannot say."""
    said = [(_wav(audio, sr), "audio/wav"), "Write down the words of this recording."]
    data = _ask(SYSTEM, said, SCHEMA, 0.0, config, client)
    if not isinstance(data, dict) or not isinstance(data.get("lines"), list):
        raise AgentError("Gemini's answer was not the shape asked for.")
    return timed(data["lines"], spans_of(audio, sr), len(audio) / sr)


def _ask(system: str, said: list, schema: dict, temperature: float, config, client):
    """Gemini's answer in `schema`. `said`: texts, and (bytes, mime) pairs."""
    config = config or takecoach.load_config()
    secrets = (config.api_key,) if config.api_key else ()
    try:
        from google.genai import types

        client = client or takecoach.client_for(config)
        reply = client.models.generate_content(
            model=config.model,
            contents=[
                types.Part.from_text(text=x)
                if isinstance(x, str)
                else types.Part.from_bytes(data=x[0], mime_type=x[1])
                for x in said
            ],
            config=types.GenerateContentConfig(
                automatic_function_calling=types.AutomaticFunctionCallingConfig(
                    disable=True
                ),
                thinking_config=types.ThinkingConfig(thinking_level="low"),
                system_instruction=system,
                response_mime_type="application/json",
                response_json_schema=schema,
                temperature=temperature,
            ),
        )
        return json_answer(reply)
    except AgentError:
        raise
    except Exception as err:  # the network, the SDK, the JSON: one message
        raise AgentError(
            scrub(f"Gemini could not be reached: {err}", secrets)
        ) from None


# what "Change the words" offers: (its button, what is asked)
PROMPTS = (
    ("Shorter", "say it in half the words"),
    ("Darker", "darker and colder"),
    ("Simpler", "plainer, everyday words"),
    ("Hypnotic", "a short phrase that repeats, like deep trance"),
    ("Robotic", "clipped and mechanical, almost no feeling"),
    ("Rhyme", "make the lines rhyme"),
    ("Same rhythm", "new words with the same syllables in each line"),
)

WRITE = """You write the words of a vocal for a singer. You get the words it has \
now (perhaps none), what is wanted, how long the clip is, and the other lines of \
the song. Return `lines`: only what is sung, a line a line, no headings, no \
notes, no quotation marks. Keep to what fits the time: about two and a half \
words a second at most, fewer when it is slow. Match the song's voice and its \
person; repeat its hook only when asked. Do not quote any existing song."""

LINES = {
    "type": "object",
    "properties": {"lines": {"type": "array", "items": {"type": "string"}}},
    "required": ["lines"],
}


def rewrite(
    text: str, how: str, seconds: float, others=(), *, config=None, client=None
) -> str:
    """New words for a clip `seconds` long: `text` changed as `how` asks
    (only words are sent, no audio)."""
    brief = [
        f"The words now:\n{text.strip() or '(none yet)'}",
        f"Wanted: {how.strip() or 'another way to say it'}",
        f"The clip is {seconds:.1f} seconds long.",
        "The other lines of the song:\n" + ("\n".join(others)[:3000] or "(none)"),
    ]
    data = _ask(WRITE, ["\n\n".join(brief)], LINES, 0.9, config, client)
    rows = data.get("lines") if isinstance(data, dict) else None
    rows = [" ".join(x.split()) for x in rows or () if isinstance(x, str) and x.strip()]
    if not rows:
        raise AgentError("Gemini wrote no words. Ask another way.")
    return "\n".join(rows[: limits.MAX_LYRIC_LINES])


def timed(got: list, spans, length: float) -> list[list]:
    """Gemini's lines, their words on the voiced spans each covers. Lines out
    of order, or past the clip, are held to it."""
    out: list[list] = []
    low = 0.0
    for x in got[: limits.MAX_LYRIC_LINES]:
        if not isinstance(x, dict) or not isinstance(x.get("text"), str):
            continue
        a, b = x.get("start"), x.get("end")
        if not clips.meta_number(a) or not clips.meta_number(b):
            continue
        words = _split(" ".join(x["text"].split()))
        a = min(max(low, float(a)), length)
        b = min(max(a + 0.05, float(b)), length)
        if not words or b <= a:
            continue
        out += _share(words, spans, a, b)
        low = b
    return out[:MAX_WORDS]
