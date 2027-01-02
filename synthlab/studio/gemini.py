"""One question to Gemini, answered in a JSON shape we name.

The studio's single calls — a take's clean-up, the clip hub's morph, the
loop coach, a vocal's words, the Lab's "Pull out…", a part asked for on the
Song page — are all `ask`: what differs is the words, the shape and how
free the answer may be. The settings, the deadline, the errors in words, the
scrubbed secrets and the price are here, once. The sound agent's turns (a
conversation with tools, budgeted) are `agent/client.py`; speech and singing
are `aivoice.py`.

These calls do not count against the agent's budget; each says what it used
(`Answer.used`). `load_config`, `available` and `client_for` are read at call
time: the one place a test puts a fake (`tests/conftest.py` keeps the rest
off the network)."""

from __future__ import annotations

from dataclasses import dataclass, field

from .agent.client import (
    AgentError,
    Reply,
    json_answer,
    map_error,
    reply_cost,
    sdk_available,
    usage_split,
)
from .agent.config import AgentConfig, load_config, scrub
from .agent.service import money

__all__ = ["AgentError", "Answer", "ask", "available", "client_for", "load_config"]


@dataclass
class Answer:
    """The JSON object that came back, and what it used."""

    data: dict
    tokens: int = 0
    cost: float | None = None  # US dollars, None when the price is unknown
    model: str = ""
    secrets: tuple[str, ...] = field(default=(), repr=False)

    def text(self, raw: object, most: int = 300) -> str:
        """Words of the answer, safe to show."""
        return scrub(str(raw or ""), self.secrets)[:most]

    def texts(self, key: str, count: int, most: int) -> list[str]:
        """The list of lines at `key`, the empty ones left out."""
        raw = self.data.get(key)
        rows = raw if isinstance(raw, list) else []
        return [self.text(x, most) for x in rows if str(x).strip()][:count]

    def dicts(self, key: str) -> list[dict]:
        """The list of objects at `key`, each `why` safe to show."""
        raw = self.data.get(key)
        rows = [x for x in raw if isinstance(x, dict)] if isinstance(raw, list) else []
        for x in rows:
            if "why" in x:
                x["why"] = self.text(x["why"], 160)
        return rows

    @property
    def used(self) -> dict:
        """{"tokens", "cost"}: what every caller hands on to its page."""
        return {"tokens": self.tokens, "cost": self.cost}


def bill(tokens: int, cost: float | None = None) -> str:
    """What a call used, in words: "1,234 tokens, ≈ $0.0021"; "" for none."""
    if not tokens:
        return ""
    return f"{tokens:,} tokens" + ("" if cost is None else f", {money(cost)}")


def available(config: AgentConfig | None = None) -> str | None:
    """None when Gemini can be asked, else why not (a sentence)."""
    config = config or load_config()
    if not sdk_available():
        return "the Gemini SDK is not installed (uv sync --all-extras)"
    if not config.has_key:
        return "no GEMINI_API_KEY in .env"
    return None


def client_for(config: AgentConfig):
    """The SDK client (one per call: each of these is one request)."""
    from google import genai
    from google.genai import types

    return genai.Client(
        api_key=config.api_key,
        # one call: the whole turn's deadline, not one round's
        http_options=types.HttpOptions(timeout=int(config.turn_deadline_s * 1000)),
    )


def ask(
    system: str,
    said: str | list,
    schema: dict,
    *,
    temperature: float,
    seed: int | None = None,
    config: AgentConfig | None = None,
    client=None,
) -> Answer:
    """Ask once. `said`: a text, or a list of texts and (bytes, mime type)
    pairs. Raises `AgentError`, its message safe to show, when the call fails
    or what came back is not a JSON object."""
    config = config or load_config()
    try:
        from google.genai import types

        client = client or client_for(config)
        contents = (
            said
            if isinstance(said, str)
            else [
                types.Part.from_text(text=x)
                if isinstance(x, str)
                else types.Part.from_bytes(data=x[0], mime_type=x[1])
                for x in said
            ]
        )
        reply = client.models.generate_content(
            model=config.model,
            contents=contents,
            config=types.GenerateContentConfig(
                # as the agent's turns: no tool loop, little thinking (a
                # thinking model left alone ran past the 30 s deadline)
                automatic_function_calling=types.AutomaticFunctionCallingConfig(
                    disable=True
                ),
                thinking_config=types.ThinkingConfig(thinking_level="low"),
                system_instruction=system,
                response_mime_type="application/json",
                response_json_schema=schema,
                temperature=temperature,
                **({} if seed is None else {"seed": seed}),
            ),
        )
        data = json_answer(reply)
    except AgentError:
        raise
    except Exception as err:  # the network, the SDK: one message, in words
        raise map_error(err, config) from None
    if not isinstance(data, dict):
        raise AgentError("Gemini's answer was not the shape asked for.")
    usage = usage_split(getattr(reply, "usage_metadata", None))
    tokens = usage["tokens_in"] + usage["tokens_out"]
    model = str(getattr(reply, "model_version", "") or "")
    return Answer(
        data,
        tokens,
        reply_cost(Reply(text="", tokens=tokens, **usage), config.price(model or None)),
        model,
        config.secrets(),
    )
