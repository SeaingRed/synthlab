"""The one structured call to Gemini (studio/gemini.py): what every caller
gets for free, tested through its interface with a fake client."""

import types

import pytest

from synthlab.studio import gemini
from synthlab.studio.agent.config import AgentConfig

CONFIG = AgentConfig(api_key="k-secret", source="env")


class Fake:
    def __init__(self, text="{}", fail=None, model="gemini-2.5-flash"):
        self.models, self.text, self.fail, self.model = self, text, fail, model

    def generate_content(self, **asked):
        self.asked = asked
        if self.fail:
            raise self.fail
        usage = types.SimpleNamespace(
            prompt_token_count=1000, candidates_token_count=200
        )
        return types.SimpleNamespace(
            text=self.text, usage_metadata=usage, model_version=self.model
        )


def ask(fake, said="words"):
    return gemini.ask("sys", said, {}, temperature=0.1, config=CONFIG, client=fake)


def test_an_answer_says_what_it_used_and_never_the_key():
    fake = Fake('{"a": ["one k-secret", " "], "b": [{"why": "k-secret"}, 3]}')
    got = ask(fake)
    assert got.used["tokens"] == 1200 and got.used == {
        "tokens": got.tokens,
        "cost": got.cost,
    }
    assert got.texts("a", 4, 99) == ["one [redacted]"]
    assert got.dicts("b") == [{"why": "[redacted]"}]
    assert got.texts("nothing", 4, 99) == [] and got.dicts("a") == []
    assert fake.asked["contents"] == "words"


def test_sound_goes_as_sound_beside_the_words():
    fake = Fake()
    ask(fake, ["listen", (b"RIFF", "audio/wav")])
    words, sound = fake.asked["contents"]
    assert words.text == "listen" and sound.inline_data.mime_type == "audio/wav"


@pytest.mark.parametrize("text", ["", "[1, 2]", '{"cut', "3"])
def test_what_is_not_the_shape_is_refused_in_words(text):
    with pytest.raises(gemini.AgentError):
        ask(Fake(text))


def test_a_failure_says_what_to_do():
    class Quota(Exception):
        code = 429

    with pytest.raises(gemini.AgentError, match="quota") as err:
        ask(Fake(fail=Quota("k-secret")))
    assert "k-secret" not in str(err.value)


def test_the_bill_in_words():
    assert gemini.bill(0) == "" and gemini.bill(1234) == "1,234 tokens"
    assert gemini.bill(1234, 0.0021) == "1,234 tokens, ≈ $0.0021"
