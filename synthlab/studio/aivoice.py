"""AI voices on the Voice page, made by Google: words said by a speech model
in any of its voices, or sung without instruments by a music model.

- `say(text, …)`: one line of text is one turn with a style of its own
  (`(whispered) we wait`), over the style asked for the whole; a line that
  starts `B:` is the second voice's, when there is one. Inline tags in angle
  brackets (`<breath>`, `<short pause>`) are the model's own.
- `sing(text, …)`: a solo voice in the song's key and tempo, and when each
  line is sung (the model says so), which puts the words on the take.
- `voices()`: Google's list — over a thousand, with gender, accent and a
  description — kept in `ai_voices.json` once fetched; before that, the
  thirty every key has. `design` makes a new one from a description (Google
  keeps it in the key's project); `forget` deletes one of those.

Only the words, the style and the description are sent. Every failure is an
`AgentError` in words. The key is the sound agent's (`.env`)."""

from __future__ import annotations

import io
import json
import os
import re
from math import gcd
from pathlib import Path

import numpy as np
from scipy import signal

from ..core import SR
from ..sampler import time_stretch
from . import lyrics, takecoach
from .agent.client import AgentError
from .agent.config import scrub

SAY_MODELS = ("gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts")
SING_MODELS = ("lyria-3-clip-preview",)
MAX_TEXT = 1500  # characters: about a minute and a half of talk
MAX_STYLE = 160
MAX_ABOUT = 400  # a new voice's description
VOICES_FILE = "ai_voices.json"
PAGES = 5  # of a thousand voices
SHOWN = 60  # voices one search lists
SINGERS = {"woman": "a woman", "man": "a man", "choir": "a small choir in unison"}
STYLES = (
    ("Robotic", "flat, robotic monotone, evenly spaced words"),
    ("Close", "low, close to the microphone, tired and quiet"),
    ("Whisper", "whispered"),
    ("Deep", "deep, slow and hypnotic"),
    ("Bright", "bright and excited"),
    ("Shout", "shouted, urgent"),
)
TAGS = ("<breath>", "<short pause>", "<long pause>", "<whispers>", "<sigh>", "<laugh>")
DEFAULTS = {
    "mode": "say",
    "text": "",
    "style": "",
    "voice": "Kore",
    "voice_b": "",
    "singer": "woman",
    "where": "new",
}
WHERE = ("new", "after", "at")

# the voices every key has: name, gender, what it is like
BUILT_IN = tuple(
    tuple(row.split("|"))
    for row in """Kore|female|firm
Puck|male|upbeat
Charon|male|informative
Aoede|female|breezy
Enceladus|male|breathy
Algenib|male|gravelly
Leda|female|youthful
Fenrir|male|excitable
Orus|male|firm
Zephyr|female|bright
Callirrhoe|female|easy-going
Autonoe|female|bright
Iapetus|male|clear
Umbriel|male|easy-going
Algieba|male|smooth
Despina|female|smooth
Erinome|female|clear
Rasalgethi|male|informative
Laomedeia|female|upbeat
Achernar|female|soft
Alnilam|male|firm
Schedar|male|even
Gacrux|female|mature
Pulcherrima|female|forward
Achird|male|friendly
Zubenelgenubi|male|casual
Vindemiatrix|female|gentle
Sadachbia|male|lively
Sadaltager|male|knowledgeable
Sulafat|female|warm""".splitlines()
)
NAMES = {n.lower(): n for n, _g, _l in BUILT_IN}


def _line(v, most: int) -> str:
    return " ".join(str(v or "").split())[:most]


def clean(raw, base: dict | None = None) -> dict:
    """What the form asks for, held to what there is; over `base`."""
    raw = {**(base or DEFAULTS), **(raw if isinstance(raw, dict) else {})}
    voice = _line(raw["voice"], 80)
    out = {
        "mode": raw["mode"] if raw["mode"] in ("say", "sing") else "say",
        "text": str(raw["text"] or "").replace("\r\n", "\n")[:MAX_TEXT],
        "style": _line(raw["style"], MAX_STYLE),
        "voice": voice if re.fullmatch(r"[\w.-]+", voice) else DEFAULTS["voice"],
        "voice_b": NAMES.get(str(raw["voice_b"]).lower(), ""),
        "singer": raw["singer"] if raw["singer"] in SINGERS else "woman",
        "where": raw["where"] if raw["where"] in WHERE else "new",
    }
    return out


# --- asking Google --------------------------------------------------------------------


def _client(config):
    from google import genai
    from google.genai import types

    return genai.Client(
        api_key=config.api_key,
        # the speech fields and the voices are v1beta's alone
        http_options=types.HttpOptions(
            api_version="v1beta", timeout=int(config.turn_deadline_s * 1000)
        ),
    )


def _ask(what, config, client):
    """`what(client)`, its failures in words."""
    config = config or takecoach.load_config()
    if client is None:
        if why := takecoach.available(config):
            raise AgentError(f"Google can't be asked: {why}", kind="unavailable")
        client = _client(config)
    try:
        return what(client)
    except AgentError:
        raise
    except Exception as err:  # the network, the SDK, a refusal: one message
        said = getattr(err, "message", None) or err
        said = " ".join(scrub(said, config.secrets()).split())[:240]
        code = getattr(err, "code", None) or getattr(err, "status_code", None)
        if code == 429:
            said = "the key's quota is used up for now. Try again later"
        raise AgentError(f"Google said no: {said}") from None


def _first(models, ask):
    """The first model that is there: a retired one answers 404."""
    for i, model in enumerate(models):
        try:
            return ask(model)
        except Exception as err:
            if getattr(err, "code", None) != 404 or i == len(models) - 1:
                raise


def _models(env: str, models: tuple) -> tuple:
    own = (os.environ.get(env) or "").strip()
    return (own, *models) if own else models


def audio_of(reply) -> tuple[np.ndarray, str]:
    """(the answer's audio, mono at SR; what it says beside it)."""
    import soundfile

    said, data = [], b""
    for cand in getattr(reply, "candidates", None) or []:
        for part in getattr(getattr(cand, "content", None), "parts", None) or []:
            blob = getattr(part, "inline_data", None)
            if blob is not None and blob.data:
                data = data or blob.data
            elif getattr(part, "text", None):
                said.append(part.text)
    if not data:
        raise AgentError(
            "Google sent no sound back. It may have refused the words: change them."
        )
    try:
        x, sr = soundfile.read(io.BytesIO(data), dtype="float64", always_2d=True)
    except Exception:
        raise AgentError("Google's sound could not be read.") from None
    x = x.mean(axis=1)
    if sr != SR:
        g = gcd(SR, sr)
        x = signal.resample_poly(x, SR // g, sr // g)
    return x, "\n".join(said)


def turns(text: str, style: str, duet: bool) -> list[tuple[str, str, str]]:
    """(speaker, style, words) of each line. `(…)` at a line's start is that
    line's own style; without a second voice a "B:" line is said as it is."""
    out: list[tuple[str, str, str]] = []
    for row in text.splitlines():
        row = row.strip()
        who = "A"
        if duet and (m := re.match(r"([AaBb])\s*:\s*", row)):
            who, row = m.group(1).upper(), row[m.end() :]
        how = style
        if m := re.match(r"\(([^)]{1,120})\)\s*", row):
            how, row = m.group(1), row[m.end() :]
        if not row:
            continue
        if out and out[-1][:2] == (who, how):
            out[-1] = (who, how, f"{out[-1][2]}\n{row}")
        else:
            out.append((who, how, row))
    return out


def spoken(text: str) -> str:
    """The words alone: no tags, styles or speakers."""
    rows = []
    for row in text.splitlines():
        row = re.sub(r"^\s*[ABab]\s*:\s*", "", row)
        row = re.sub(r"^\s*\([^)]*\)", "", row)
        rows.append(re.sub(r"<[^>]*>", " ", row))
    return "\n".join(rows)


def _trim(x: np.ndarray) -> np.ndarray:
    """The silence round it, all but a breath."""
    loud = np.flatnonzero(np.abs(x) > 0.004)
    if not len(loud):
        raise AgentError("Google sent back silence. Try again.")
    pad = int(0.06 * SR)
    return x[max(0, loud[0] - pad) : loud[-1] + pad]


def say(ask: dict, *, config=None, client=None) -> tuple[np.ndarray, list[list]]:
    """The words, spoken: (the take, its words timed)."""
    rows = turns(ask["text"], ask["style"], bool(ask["voice_b"]))
    if not rows:
        raise AgentError("Write what it should say first.")
    from google.genai import types as t

    duet = bool(ask["voice_b"]) and {r[0] for r in rows} == {"A", "B"}

    def part(who, how, words):
        meta = {"style": how} if how else {}
        if duet:
            meta["speaker"] = who
        return t.Part(
            text=words, speech_metadata=t.SpeechMetadata(**meta) if meta else None
        )

    if duet:
        # two voices in one go: the thirty built-in ones alone
        first = NAMES.get(ask["voice"].lower(), DEFAULTS["voice"])
        speech = t.SpeechConfig(
            multi_speaker_voice_config=t.MultiSpeakerVoiceConfig(
                speaker_voice_configs=[
                    t.SpeakerVoiceConfig(
                        speaker=who,
                        voice_config=t.VoiceConfig(
                            prebuilt_voice_config=t.PrebuiltVoiceConfig(voice_name=v)
                        ),
                    )
                    for who, v in (("A", first), ("B", ask["voice_b"]))
                ]
            )
        )
    else:
        speech = t.SpeechConfig(voice_config=t.VoiceConfig(voice=ask["voice"]))
    contents = [t.Content(role="user", parts=[part(*r) for r in rows])]

    def go(c):
        return _first(
            _models("SYNTHLAB_TTS_MODEL", SAY_MODELS),
            lambda model: c.models.generate_content(
                model=model,
                contents=contents,
                config=t.GenerateContentConfig(
                    response_modalities=["AUDIO"], speech_config=speech
                ),
            ),
        )

    x = _trim(audio_of(_ask(go, config, client))[0])
    words = lyrics.align(spoken(ask["text"]), lyrics.spans_of(x), len(x) / SR)
    return x, words


FIT_RANGE = (0.8, 1.25)  # how far a new line is stretched to an old one's length


def fitted(x: np.ndarray, words: list[list], seconds: float):
    """A new line as long as the one it takes over from, its pitch kept, as
    far as `FIT_RANGE` lets it: (the take, its words)."""
    lo, hi = FIT_RANGE
    by = min(hi, max(lo, seconds / max(len(x) / SR, 0.05)))
    if abs(by - 1.0) < 0.02:
        return x, words
    return time_stretch(x, by), [[w[0], w[1] * by, w[2] * by, *w[3:]] for w in words]


_TIMED = re.compile(r"\[\s*([\d.]+)\s*:\s*([\d.]+)\s*\]\s*(.+)")


def sing(ask: dict, key: str, bpm: float, *, config=None, client=None):
    """The words, sung: (the take, its words timed)."""
    words = spoken(ask["text"]).strip()
    if not words:
        raise AgentError("Write what it should sing first.")
    prompt = (
        f"A cappella: the solo voice of {SINGERS[ask['singer']]}, and nothing else. "
        "No instruments, no drums, no metronome, no count-in, no backing. A dry "
        f"studio recording, close to the microphone. Key of {key}, {bpm:g} bpm. "
        + (f"How it is sung: {ask['style']}. " if ask["style"] else "")
        + f"Sing exactly these words, once:\n{words}"
    )

    def go(c):
        return _first(
            _models("SYNTHLAB_SING_MODEL", SING_MODELS),
            lambda model: c.models.generate_content(model=model, contents=prompt),
        )

    x, said = audio_of(_ask(go, config, client))
    rows = [
        {"text": m[3], "start": float(m[1]), "end": float(m[2])}
        for m in map(_TIMED.search, said.splitlines())
        if m and re.fullmatch(r"\d+\.?\d*", m[1]) and re.fullmatch(r"\d+\.?\d*", m[2])
    ]
    length = len(x) / SR
    if rows and rows[0]["start"] < length:
        # from the first word to the last: what a count-in or a tail adds goes
        a = max(0.0, rows[0]["start"] - 0.15)
        b = min(length, max(rows[-1]["end"] + 1.2, a + 0.5))
        x = x[int(a * SR) : int(b * SR)]
        rows = [{**r, "start": r["start"] - a, "end": r["end"] - a} for r in rows]
        ramp = np.linspace(0.0, 1.0, min(len(x), int(0.05 * SR)))
        x[: len(ramp)] *= ramp
        x[len(x) - len(ramp) :] *= ramp[::-1]
        return x, lyrics.timed(rows, lyrics.spans_of(x), len(x) / SR)
    x = _trim(x)
    return x, lyrics.align(words, lyrics.spans_of(x), len(x) / SR)


# --- the voices -----------------------------------------------------------------------


def _row(v: dict) -> dict | None:
    """One voice as the page lists it."""
    vid = str(v.get("id") or "")
    if not re.fullmatch(r"[\w.-]{1,80}", vid):
        return None
    own = v.get("type") not in (None, "prebuilt")
    return {
        "id": NAMES.get(vid.lower(), vid),
        "name": _line(v.get("display_name") or vid, 60),
        "gender": _line(v.get("gender"), 12),
        "accent": _line(v.get("accent"), 40),
        "pitch": _line(v.get("pitch"), 12),
        "about": _line(v.get("description"), 160),
        "lang": _line(v.get("language_code"), 12),
        "own": own,
    }


def built_in() -> list[dict]:
    return [
        {
            "id": n,
            "name": n,
            "gender": g,
            "accent": "",
            "pitch": "",
            "about": like.capitalize() + ".",
            "lang": "",
            "own": False,
        }
        for n, g, like in BUILT_IN
    ]


def voices(data_dir: Path) -> tuple[list[dict], bool]:
    """(the voices known here, whether Google's whole list is among them)."""
    try:
        raw = json.loads((Path(data_dir) / VOICES_FILE).read_text(encoding="utf-8"))
        rows = [r for v in raw["voices"] if isinstance(v, dict) and (r := _row(v))]
    except OSError, ValueError, KeyError, TypeError, RecursionError:
        rows = []
    if not rows:
        return built_in(), False
    order = {n: i for i, (n, _g, _l) in enumerate(BUILT_IN)}
    rows.sort(key=lambda r: (not r["own"], order.get(r["id"], 99), r["name"]))
    return rows, True


def fetch(data_dir: Path, *, config=None, client=None) -> int:
    """Google's whole list, kept. How many there are."""

    def go(c):
        got, token = [], None
        for _ in range(PAGES):
            page = c.voices.list(
                page_size=1000, **({"page_token": token} if token else {})
            )
            got += [
                v.model_dump(mode="json", exclude_none=True) for v in page.voices or ()
            ]
            token = getattr(page, "next_page_token", None)
            if not token:
                break
        return got

    got = _ask(go, config, client)
    _keep(data_dir, got)
    return len(got)


def _keep(data_dir: Path, rows: list[dict]) -> None:
    path = Path(data_dir) / VOICES_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps({"voices": rows}), encoding="utf-8")
    os.replace(tmp, path)


def _said(r: dict) -> str:
    return (
        f"{r['name']} {r['gender']} {r['pitch']} pitch {r['accent']} "
        f"{r['about']} {r['lang']}".lower()
    )


# what somebody types -> what a voice says of itself (its accent is a city's)
SAME = {
    "irish": "en-ie",
    "scottish": "glasgow",
    "british": "en-gb",
    "australian": "en-au",
    "aussie": "en-au",
    "american": "en-us",
    "canadian": "en-ca",
    "kiwi": "en-nz",
    "south-african": "en-za",
    "deep": "low pitch",
}


def find(rows: list[dict], q: str, gender: str, accent: str, keep: str):
    """(the voices a search lists, how many there are): every word somewhere
    in what a voice says of itself. The picked one stays, first."""
    words = q.lower().split()
    hits = [
        r
        for r in rows
        if (not gender or r["gender"] == gender)
        and (not accent or r["accent"] == accent)
        and all(w in (said := _said(r)) or SAME.get(w, w) in said for w in words)
    ]
    shown = hits[:SHOWN]
    if not any(r["id"] == keep for r in shown):
        shown = [r for r in rows if r["id"] == keep] + shown
    return shown, len(hits)


def design(data_dir: Path, name: str, about: str, base: str = "", **kw) -> dict:
    """A new voice from a description, kept by Google under the key's
    project. Returns its row; the list here has it first."""
    about, name = _line(about, MAX_ABOUT), _line(name, 40)
    if len(about) < 8:
        raise AgentError("Describe the voice first: who it is and how it sounds.")
    prompted = {"input": about} | ({"base_voice": base} if base else {})
    voice = {
        "type": "prompted",
        "display_name": name or "My voice",
        "prompted": prompted,
    }
    made = _ask(
        lambda c: c.voices.create(store=True, voice=voice),
        kw.get("config"),
        kw.get("client"),
    )
    raw = made.model_dump(mode="json", exclude_none=True)
    raw = {"type": "prompted", "description": about, "display_name": name, **raw}
    row = _row(raw)
    if row is None:
        raise AgentError("Google made no voice. Try other words.")
    path = Path(data_dir) / VOICES_FILE
    try:
        held = json.loads(path.read_text(encoding="utf-8"))["voices"]
    except OSError, ValueError, KeyError, TypeError:
        held = [
            {
                "id": n,
                "display_name": n,
                "gender": g,
                "description": k.capitalize() + ".",
            }
            for n, g, k in BUILT_IN
        ]
    _keep(data_dir, [{k: raw[k] for k in raw if k != "sample_audio"}, *held])
    return row


def forget(data_dir: Path, vid: str, **kw) -> None:
    """Delete one of the user's own voices, at Google and here."""
    rows, _all = voices(data_dir)
    if not any(r["id"] == vid and r["own"] for r in rows):
        raise AgentError("Only a voice you made can be deleted.")
    _ask(lambda c: c.voices.delete(id=vid), kw.get("config"), kw.get("client"))
    held = json.loads((Path(data_dir) / VOICES_FILE).read_text(encoding="utf-8"))
    _keep(data_dir, [v for v in held["voices"] if v.get("id") != vid])
