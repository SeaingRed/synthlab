"""The voice lab: the take edited, every step kept, and the AI voices.

Google is a stand-in here (`_Google`): no test sends anything anywhere, and
one holds that the take's audio is never in what an AI voice asks with.
"""

import io
from types import SimpleNamespace as NS

import numpy as np
import pytest
import soundfile
from fastapi.testclient import TestClient

from synthlab.core import SR
from synthlab.studio import aivoice, voice, voicetake
from synthlab.studio.agent.client import AgentError
from synthlab.studio.server import create_app
from synthlab.studio.state import Arrangement

ARR = Arrangement()
HX = {"HX-Request": "true"}


def _tone(seconds=2.0, hz=220.0, level=0.4):
    return np.sin(2 * np.pi * hz * np.arange(int(SR * seconds)) / SR) * level


def _wav(x, sr=SR):
    buf = io.BytesIO()
    soundfile.write(buf, x, sr, format="WAV", subtype="PCM_16")
    return buf.getvalue()


def _edit(x, op, a=0.0, b=0.0, amount=0.0):
    return voicetake.edit(x, op, a, b, amount, ARR)


# --- the edits ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "op,a,b,amount,seconds",
    [
        ("trim", 0.5, 1.5, 0, 1.0),
        ("cut", 0.5, 1.5, 0, 1.0),
        ("silence", 0.5, 1.5, 0, 2.0),
        ("pause", 1.0, 1.0, 0.5, 2.5),
        ("reverse", 0.5, 1.5, 0, 2.0),
        ("pitch", 0.5, 1.5, -5, 2.0),
        ("pitch", 0.0, 0.0, 7, 2.0),
        ("tune", 0.5, 1.5, 0, 2.0),
        ("speed", 0.0, 0.0, 2.0, 1.0),
        ("speed", 0.5, 1.5, 0.5, 3.0),
    ],
)
def test_an_edit_leaves_the_length_it_says(op, a, b, amount, seconds):
    y = _edit(_tone(), op, a, b, amount).audio
    assert len(y) / SR == pytest.approx(seconds, abs=0.03)
    assert np.isfinite(y).all() and np.abs(y).max() <= 1.0


def test_an_edit_of_a_part_leaves_the_rest_alone():
    x = _tone()
    for op, amount in (("gain", -6), ("silence", 0), ("reverse", 0), ("pitch", 3)):
        y = _edit(x, op, 0.5, 1.0, amount).audio
        away = np.r_[0 : int(0.45 * SR), int(1.05 * SR) : len(x)]
        np.testing.assert_allclose(y[away], x[away], atol=1e-9, err_msg=op)
        assert not np.allclose(y[int(0.6 * SR) : int(0.9 * SR)], 0) or op == "silence"


def test_a_pitch_moves_by_what_it_says():
    y = _edit(_tone(hz=220), "pitch", amount=12).audio
    mag = np.abs(np.fft.rfft(y[SR // 2 : SR // 2 + SR]))
    assert abs(int(mag.argmax()) - 440) <= 6


def test_cleaning_lowers_the_hiss_and_keeps_the_voice():
    rng = np.random.default_rng(1)
    x = _tone(3.0) * (np.arange(3 * SR) > SR) + rng.standard_normal(3 * SR) * 0.01
    y = _edit(x, "clean").audio
    rms = lambda z: float(np.sqrt(np.mean(z**2)))  # noqa: E731
    assert rms(y[: SR // 2]) < rms(x[: SR // 2]) * 0.25
    assert rms(y[2 * SR :]) == pytest.approx(rms(x[2 * SR :]), rel=0.1)


def test_an_edit_that_cannot_be_done_says_so():
    for op, a, b in (("trim", 0, 0), ("cut", 0, 2), ("nope", 0, 1), ("tighten", 0, 0)):
        with pytest.raises(voicetake.EditError):
            _edit(_tone(), op, a, b)


def test_the_words_follow_an_edit():
    words = [["one", 0.1, 0.4], ["two", 0.6, 0.9], ["three", 1.2, 1.6]]
    got = voicetake.words_after(words, _edit(_tone(), "cut", 0.5, 1.0).at)
    assert [w[0] for w in got] == ["one", "three"]
    assert got[1][1] == pytest.approx(0.7, abs=0.03)
    # a cut that clips a word's end leaves the word; one through most of it not
    got = voicetake.words_after(words, _edit(_tone(), "cut", 0.38, 0.85).at)
    assert [w[0] for w in got] == ["one", "three"]
    got = voicetake.words_after(words, _edit(_tone(), "speed", amount=2.0).at)
    assert got[2][1] == pytest.approx(0.6, abs=0.03)


# --- the page: edits, history, where new audio lands ----------------------------------


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr("synthlab.studio.agent.config.ENV_FILE", tmp_path / "none")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    return TestClient(create_app(data_dir=tmp_path))


def _take(client, x, **form):
    r = client.post(
        "/voice/take",
        files={"file": ("t.wav", _wav(x), "audio/wav")},
        data=form,
        headers=HX,
    )
    assert r.status_code == 200, r.text[:200]
    return r


@pytest.fixture
def data(client, tmp_path):
    return tmp_path


def test_every_edit_can_be_undone_and_gone_back_to(client, data):
    _take(client, _tone(2.0))
    post = lambda url, **d: client.post(url, data=d, headers=HX)  # noqa: E731
    seconds = lambda: len(voice.load_take(data)) / SR  # noqa: E731
    post("/voice/edit", op="cut", a="0.5", b="1.0")
    assert seconds() == pytest.approx(1.5, abs=0.03)
    post("/voice/edit", op="pause:0.5", a="0.2", b="0.2")
    assert seconds() == pytest.approx(2.0, abs=0.03)
    post("/voice/history", to="undo")
    assert seconds() == pytest.approx(1.5, abs=0.03)
    post("/voice/history", to="undo")
    assert seconds() == pytest.approx(2.0, abs=0.001)
    assert "Nothing to go back" in post("/voice/history", to="undo").text
    post("/voice/history", to="redo")
    assert seconds() == pytest.approx(1.5, abs=0.03)
    # another edit from here: the branch left behind is still in the list
    post("/voice/edit", op="reverse")
    rows = voice.history(data).view()["rows"]
    assert len(rows) == 4
    kept = next(r for r in rows if "silence" in r["said"])
    post("/voice/history", to=kept["id"])
    assert seconds() == pytest.approx(2.0, abs=0.03)


def test_new_audio_lands_where_it_is_told(client, data):
    seconds = lambda: len(voice.load_take(data)) / SR  # noqa: E731
    _take(client, _tone(2.0))
    _take(client, _tone(1.0), where="after")
    assert seconds() == pytest.approx(3.2, abs=0.05)
    _take(client, _tone(0.5), where="at", a="1.0", b="2.0")  # a punch-in
    assert seconds() == pytest.approx(2.7, abs=0.05)
    _take(client, _tone(1.0), where="new")
    assert seconds() == pytest.approx(1.0, abs=0.01)
    assert len(voice.history(data).view()["rows"]) == 4


def test_landing_words_keep_their_places(tmp_path):
    words = [["one", 0.1, 0.5], ["two", 1.5, 1.9]]
    voice.land(tmp_path, _tone(2.0), "a", {}, words=words)
    form = {"where": "at", "a": "0.6", "b": "1.4"}
    voice.land(tmp_path, _tone(1.0), "b", form, words=[["mid", 0.2, 0.6]])
    got = voice.history(tmp_path).view()["words"]
    assert [w[0] for w in got] == ["one", "mid", "two"]
    assert got[1][1] == pytest.approx(0.8, abs=0.03)
    assert got[2][1] == pytest.approx(1.7, abs=0.03)


def test_the_take_goes_onto_the_song_with_its_words(client, data):
    client.post("/song/section/add", data={}, headers=HX)
    voice.land(data, _tone(1.0), "a", {}, words=[["one", 0.1, 0.5]])
    r = client.post(
        "/voice/take/song", headers={**HX, "HX-Prompt": "my words"}, data={}
    )
    assert r.status_code == 200, r.text[:300]
    from synthlab.studio import clips

    assert clips.read_meta(data, "my words")["words"] == [["one", 0.1, 0.5]]


# --- Google, stood in for ---------------------------------------------------------


class _Google:
    def __init__(self, x=None, text=None):
        self.asked = []
        blob = NS(
            inline_data=NS(data=_wav(_tone(24000 / SR) if x is None else x, 24000))
        )
        parts = [blob] + ([NS(inline_data=None, text=text)] if text else [])
        self.reply = NS(candidates=[NS(content=NS(parts=parts))])
        self.models = NS(generate_content=self._go)
        self.voices = NS(list=self._list, create=self._make, delete=self._del)

    def _go(self, **kw):
        self.asked.append(kw)
        return self.reply

    def _list(self, **kw):
        row = lambda i, a, lang: NS(  # noqa: E731
            model_dump=lambda **_: {
                "id": f"v{i}",
                "display_name": f"Voice {i}",
                "type": "prebuilt",
                "gender": "male" if i % 2 else "female",
                "pitch": "low",
                "accent": a,
                "language_code": lang,
                "description": "A storyteller.",
            }
        )
        if kw.get("page_token"):
            return NS(voices=[row(3, "Sydney English", "en-AU")], next_page_token=None)
        return NS(
            voices=[row(1, "Dublin English", "en-IE"), row(2, "German", "de-DE")],
            next_page_token="more",
        )

    def _make(self, **kw):
        self.asked.append(kw)
        return NS(model_dump=lambda **_: {"id": "own-1"})

    def _del(self, **kw):
        self.asked.append(kw)


def _ask(**over):
    return aivoice.clean({"text": "the river turns to silver", **over})


def test_words_are_said_in_the_picked_voice_and_timed():
    g = _Google()
    x, words = aivoice.say(_ask(voice="Puck", style="whispered"), client=g)
    assert len(x) / SR == pytest.approx(1.0, abs=0.1)
    assert " ".join(w[0] for w in words) == "the river turns to silver"
    asked = g.asked[0]
    assert asked["config"].speech_config.voice_config.voice == "Puck"
    part = asked["contents"][0].parts[0]
    assert part.text == "the river turns to silver"
    assert part.speech_metadata.style == "whispered"
    assert all(p.inline_data is None for p in asked["contents"][0].parts)  # no audio


def test_a_line_has_its_own_style_and_a_second_voice_answers():
    g = _Google()
    aivoice.say(_ask(text="(slow) hello\nB: who is it", voice_b="Kore"), client=g)
    parts = g.asked[0]["contents"][0].parts
    assert [(p.speech_metadata.speaker, p.text) for p in parts] == [
        ("A", "hello"),
        ("B", "who is it"),
    ]
    assert parts[0].speech_metadata.style == "slow"


def test_singing_is_cut_to_its_words():
    x = np.concatenate([np.zeros(2 * SR), _tone(2.0), np.zeros(2 * SR)])
    x = np.interp(np.arange(0, len(x), SR / 24000), np.arange(len(x)), x)
    g = _Google(x, "[2.0:4.0] the river turns")
    got, words = aivoice.sing(_ask(text="the river turns"), "A minor", 124, client=g)
    assert len(got) / SR == pytest.approx(3.35, abs=0.2)  # no count-in left
    assert words[0][1] < 0.5 and [w[0] for w in words] == ["the", "river", "turns"]
    assert "A minor" in g.asked[0]["contents"] and "124" in g.asked[0]["contents"]


def test_a_refusal_is_said_in_words_and_never_shows_the_key():
    class Refused(Exception):
        message = "bad key SECRETKEY1234567890"

    g = _Google()
    g.models = NS(generate_content=lambda **_: (_ for _ in ()).throw(Refused()))
    config = NS(api_key="SECRETKEY1234567890", secrets=lambda: ["SECRETKEY1234567890"])
    with pytest.raises(AgentError) as err:
        aivoice.say(_ask(), client=g, config=config)
    assert "Google said no" in str(err.value) and "SECRETKEY" not in str(err.value)


def test_every_voice_is_fetched_and_found_by_what_people_say(tmp_path):
    assert len(aivoice.voices(tmp_path)[0]) == 30  # what every key has
    assert aivoice.fetch(tmp_path, client=_Google()) == 3
    rows, every = aivoice.voices(tmp_path)
    assert every
    find = lambda q, **k: {  # noqa: E731
        r["id"]
        for r in aivoice.find(rows, q, k.get("gender", ""), k.get("accent", ""), "")[0]
    }
    assert find("deep irish") == {"v1"} and find("australian storyteller") == {"v3"}
    assert find("", gender="female") == {"v2"}
    assert find("", accent="German") == {"v2"}


def test_a_voice_is_made_and_only_ones_own_is_deleted(tmp_path):
    g = _Google()
    row = aivoice.design(tmp_path, "Driver", "low and gravelly", client=g)
    assert row["own"] and row["name"] == "Driver"
    assert aivoice.voices(tmp_path)[0][0]["id"] == "own-1"
    with pytest.raises(AgentError):
        aivoice.forget(tmp_path, "Kore", client=g)
    aivoice.forget(tmp_path, "own-1", client=g)
    assert g.asked[-1] == {"id": "own-1"}
    assert all(r["id"] != "own-1" for r in aivoice.voices(tmp_path)[0])


def test_the_page_makes_a_voice_and_puts_its_words_under_the_wave(
    client, data, monkeypatch
):
    monkeypatch.setenv("GEMINI_API_KEY", "k" * 20)
    monkeypatch.setattr(aivoice, "_client", lambda config: _Google())
    r = client.post("/voice/ai", data={"text": "hello there"}, headers=HX)
    assert r.status_code == 200 and "voice-made" in r.headers["HX-Trigger"]
    assert r.text.count('class="ve-word"') == 2
    assert "AI voice: hello there" in r.text
    # what was asked stays in the box on the next visit
    assert ">hello there</textarea>" in client.get("/view/voice").text


def test_without_a_key_the_page_says_so(client):
    assert "Can't be asked" in client.get("/view/voice").text
    r = client.post("/voice/ai", data={"text": "hello"}, headers=HX)
    assert r.status_code == 422 and "be asked" in r.text
