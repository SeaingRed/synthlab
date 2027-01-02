"""The Song page's three asks: a part in plain words (`/song/ask`,
songask.py), takes stacked on one track (`/song/take/stack`, takestack.py)
and the words on a vocal clip (`/song/take/{clip}/words`, lyrics.py)."""

import copy
import io
import json
import types
import wave

import numpy as np
import pytest

from synthlab.studio import (
    clips,
    gemini,
    limits,
    lyrics,
    schema,
    songask,
    takestack,
)
from synthlab.studio import song_model as sm
from synthlab.studio.agent import context as actx
from synthlab.studio.agent.client import Reply
from synthlab.studio.agent.tools import TRACK_TOOLS
from synthlab.studio.clips import save_clip
from synthlab.studio.gen import build, styles
from tests.studio import test_song_routes as sr
from tests.studio.test_agent import FakeClient, calls
from tests.studio.test_song_routes import post, refused, song, trigger
from tests.studio.test_song_take import _take, _takes, _wav

client = sr.client
SR = 44100


@pytest.fixture(scope="module")
def trance():
    return build.start("trance", 1).song


def _one(text, s, **kw):
    plan = songask.read(text, s, **kw)
    assert len(plan.actions) == 1, plan
    return plan, plan.actions[0]


# --- what the words mean -----------------------------------------------------------


def _named(*names):
    s = sr.song_dict()
    first = s["sections"][0]
    s["sections"] = [
        {**copy.deepcopy(first), "id": f"n{i}", "name": n} for i, n in enumerate(names)
    ]
    return s


@pytest.mark.parametrize(
    ("words", "want"),
    [
        ("a pad in drop 1", ["n1", "n2"]),
        ("a pad in the first drop", ["n1", "n2"]),
        ("a pad in the second drop", ["n3"]),
        ("a pad in the last drop", ["n3"]),
        ("a pad in drop 1b", ["n2"]),
        ("a pad in the drops", ["n1", "n2", "n3"]),
        ("a pad in the whole song", ["n0", "n1", "n2", "n3"]),
        ("a pad", ["n0"]),
    ],
)
def test_the_section_the_words_name(words, want):
    s = _named("Intro", "Drop 1a", "Drop 1b", "Drop 2")
    plan, a = _one(words, s, section_id="n0")
    assert a["sections"] == want and a["kind"] == "pad"
    assert plan.sure


def test_nth_of_sections_without_numbers():
    # one the song has not got is said, never "all of them"
    s = _named("Drop 1", "Drop 2")
    assert songask.read("a pad in drop 5", s).missing == "drop 5"
    s = _named("Chorus", "Verse", "Chorus")
    assert _one("a pad in the last chorus", s)[1]["sections"] == ["n2"]
    assert _one("a pad in the first chorus", s)[1]["sections"] == ["n0"]


def test_a_place_the_song_lacks_is_said_not_guessed(client):
    before = copy.deepcopy(song(client))
    r = post(client, "/song/ask", {"q": "a bassline in the outro"})
    refused(r, "outro")
    assert song(client) == before


# --- doing it ----------------------------------------------------------------------


def test_a_part_is_written_played_and_is_one_undo_step(client):
    before = copy.deepcopy(song(client))
    r = post(client, "/song/ask", {"q": "a warm pad", "section_id": "s2"})
    assert r.status_code == 200, r.text[:300]
    t = trigger(r)
    assert t["song-asked"]["by"] == "studio" and t["song-asked"]["said"]
    assert t["song-autoplay"] == {"section": "s2"}
    new = [x for x in song(client)["tracks"] if x["id"] not in {"td", "t1", "t2", "ta"}]
    assert len(new) == 1
    sec = song(client)["sections"][1]
    assert song(client)["patterns"][sec["cells"][new[0]["id"]]]["cells"]
    # another go takes the last one back first: still one new track
    r = post(client, "/song/ask", {"q": "a warm pad", "section_id": "s2", "again": "1"})
    assert r.status_code == 200 and len(song(client)["tracks"]) == 5
    post(client, "/song/undo")
    assert song(client) == before


def _turns(client):
    """(undone, can be undone from the panel) a turn, as the page shows it."""
    a = client.app.state.svc.agent_context("song")
    return [(t.undone, t is a["undo"]) for t in a["turns"]]


def test_a_turn_follows_its_own_step_not_its_words(client):
    ask = {"q": "a warm pad", "section_id": "s2"}
    post(client, "/song/ask", ask)
    one = copy.deepcopy(song(client))
    post(client, "/song/ask", ask)
    assert _turns(client) == [(False, False), (False, True)]
    post(client, "/song/undo")  # Ctrl+Z
    assert song(client) == one
    assert _turns(client) == [(False, True), (True, False)]
    post(client, "/song/redo")
    assert _turns(client) == [(False, False), (False, True)]
    # the panel's Undo, pressed twice: the second is refused, not turn one's
    last = client.app.state.svc.agent.turns[-1].id
    r = post(client, "/fragment/agent/undo", {"turn": str(last)})
    assert r.status_code == 200 and song(client) == one
    refused(post(client, "/fragment/agent/undo", {"turn": str(last)}), "edited since")
    assert _turns(client) == [(False, True), (True, False)]
    # an edit after the undo: nothing to redo, and the turn stays undone
    post(client, "/song/section/add", {"name": "More"})
    assert _turns(client) == [(False, False), (True, False)]
    # "Another version" of words whose step is not the newest takes back nothing
    n = len(song(client)["tracks"])
    post(client, "/song/ask", ask | {"again": "1"})
    assert len(song(client)["tracks"]) == n + 1
    assert _turns(client) == [(False, False), (True, False), (False, True)]
    # and of the newest, that one
    post(client, "/song/ask", ask | {"again": "1"})
    assert [u for u, _ in _turns(client)] == [False, True, True, False]


def test_an_undone_turn_is_undone_in_the_log_too(client):
    post(client, "/song/ask", {"q": "a warm pad", "section_id": "s2"})
    post(client, "/song/undo")
    log = client.app.state.svc.agent.log_path
    assert json.loads(log.read_text("utf-8"))["turns"][-1]["undone"] is True
    r = post(client, "/song/redo")
    assert 'id="assistant-log"' in r.text and "Undone" not in r.text
    assert json.loads(log.read_text("utf-8"))["turns"][-1]["undone"] is False


def test_a_full_song_puts_the_part_on_the_track_that_sounds_like_it(trance):
    s = copy.deepcopy(trance)
    while sum(t["kind"] == "synth" for t in s["tracks"]) < limits.MAX_SYNTH_TRACKS:
        n = len(s["tracks"])
        sm.add_track(s, "synth", f"T{n}", role="bass")
        s["tracks"][-1]["name"] = "Rolling Sub"
    n = len(s["tracks"])
    plan = songask.read("another rolling bassline", s, s["sections"][0]["id"])
    said, _heard = songask.apply(s, plan.actions, 1, [s["sections"][0]["id"]])
    assert len(s["tracks"]) == n
    assert (
        "Rolling Sub" in said[0]
        and f"{limits.MAX_SYNTH_TRACKS} synth tracks" in said[0]
    )


@pytest.mark.parametrize(
    "words",
    [
        "a rolling bassline",
        "warm chords in the breakdown",
        "an arp, brighter",
        "a two step beat",
        "make the bass darker",
    ],
)
def test_what_is_written_is_a_song_the_store_keeps_whole(trance, words):
    s = copy.deepcopy(trance)
    here = s["sections"][2]["id"]
    songask.apply(s, songask.read(words, s, here).actions, 3, [here])
    stored = json.loads(json.dumps(s))
    assert schema.conform(copy.deepcopy(stored), schema.nodes().SONG) == stored


def _gemini(monkeypatch, answer):
    """A key, and a client that answers `answer` to anything."""
    sent = []

    def generate_content(**kw):
        sent.append(kw)
        return types.SimpleNamespace(text=json.dumps(answer), candidates=[])

    fake = types.SimpleNamespace(
        models=types.SimpleNamespace(generate_content=generate_content)
    )
    monkeypatch.setattr(gemini, "client_for", lambda *a, **k: fake)
    monkeypatch.setattr(gemini, "available", lambda *a, **k: None)
    return sent


def test_what_the_studio_is_not_sure_of_goes_to_gemini(client, monkeypatch):
    sent = _gemini(
        monkeypatch,
        {
            "reply": "A line that answers the bass.",
            "actions": [
                {
                    "op": "notes",
                    "role": "lead",
                    "name": "answer",
                    "bars": 1,
                    "track": "Lead",
                    "notes": [{"at": 1, "beats": 0.5, "pitch": "C4", "velocity": 0.7}],
                }
            ],
        },
    )
    # sure of it: nothing is sent
    post(client, "/song/ask", {"q": "a warm pad", "section_id": "s2"})
    assert not sent
    q = "a line that answers the bass on beat 2"
    r = post(client, "/song/ask", {"q": q, "section_id": "s2"})
    said = trigger(r)["song-asked"]
    assert len(sent) == 1 and said["by"] == "gemini" and "answers" in said["reply"]
    pid = song(client)["sections"][1]["cells"]["t2"]
    assert song(client)["patterns"][pid]["cells"]


def test_gemini_asked_for_the_impossible_changes_nothing(client, monkeypatch):
    _gemini(monkeypatch, {"reply": "", "actions": [{"op": "tone", "track": "Nobody"}]})
    before = copy.deepcopy(song(client))
    refused(post(client, "/song/ask", {"q": "why does it sound off?"}))
    assert song(client) == before


# --- a track's own sound --------------------------------------------------------------


def _agent(client, monkeypatch, *script, answer=None):
    """A key, the sound agent answering `script`, and the Song page's own call
    `answer`."""
    sent = _gemini(monkeypatch, answer or {"reply": "", "actions": []})
    svc = client.app.state.svc
    fake = FakeClient(script)
    monkeypatch.setattr(svc.agent, "client_factory", lambda cfg: fake)
    monkeypatch.setattr(svc.agent, "_client", None)
    return svc, fake, sent


WIDER = calls(
    ("set_params", {"params": {"unison": 5, "attack": 0.2}}),
    ("set_fx_chain", {"scope": "layer", "units": [{"kind": "chorus"}]}),
)


def _track(client, tid="t1"):
    return next(t for t in song(client)["tracks"] if t["id"] == tid)


def test_a_tracks_sound_is_redesigned_from_the_song_page(client, monkeypatch):
    svc, fake, sent = _agent(
        client, monkeypatch, WIDER, Reply("Wide and slow.", tokens=9)
    )
    s = svc.state
    was, session = copy.deepcopy(song(client)), actx.snapshot(s)
    r = post(client, "/song/ask", {"q": "make the bass wider", "section_id": "s2"})
    said = trigger(r)["song-asked"]
    assert said["said"] == ["Bass: Wide and slow."] and not sent
    now = _track(client)
    assert (now["patch"]["unison"], now["patch"]["attack"]) == (5, 0.2)
    assert [u["kind"] for u in now["fx"]] == ["chorus"]
    assert trigger(r)["song-autoplay"] == {"section": "s2"}
    # the loop's own sound, its layers and what is open are as they were
    assert actx.snapshot(s) == session and s.song_edit_track is None
    # it knows the track, hears nothing of it, and has only a track's tools
    first = fake.seen[0]
    assert "Track 'Bass'" in first["history"][0].text and not first["history"][0].audio
    assert {d["name"] for d in first["tools"]} == set(TRACK_TOOLS)
    # one turn of the chat with what it used, on the budget, one undo step
    turn = svc.agent.chat_turns()[-1]
    assert turn.where == "song" and turn.tokens == 109
    assert svc.agent.tokens_used == 109 and not svc.agent.busy
    post(client, "/song/undo")
    assert song(client) == was


def test_another_go_starts_from_the_sound_before_the_last(client, monkeypatch):
    up = calls(("add_mod_route", {"source": "lfo2", "target": "cutoff", "amount": 0.3}))
    svc, fake, _ = _agent(client, monkeypatch, WIDER, Reply("One."), up, Reply("Two."))
    was = copy.deepcopy(_track(client)["patch"])
    form = {"q": "make the bass wider", "section_id": "s2"}
    post(client, "/song/ask", form)
    r = post(client, "/song/ask", form | {"again": "1"})
    assert trigger(r)["song-asked"]["said"] == ["Bass: Two."]
    now = _track(client)
    assert now["patch"]["unison"] == was["unison"] and not now["fx"]
    assert now["patch"] != was


def test_a_sound_changed_while_it_worked_is_the_players(client, monkeypatch):
    svc, fake, _ = _agent(client, monkeypatch, WIDER, Reply("Done."))

    def edited():
        with svc.state.lock:
            _track(client)["patch"]["cutoff"] = 777.0

    fake.on_call = edited
    refused(post(client, "/song/ask", {"q": "make the bass wider"}), "yours stays")
    assert _track(client)["patch"]["cutoff"] == 777.0
    assert _track(client)["patch"]["unison"] != 5


def test_what_a_track_has_not_got_is_refused_to_the_model(client, monkeypatch):
    script = calls(
        ("add_layer", {"role": "sub"}),
        ("set_fx_chain", {"scope": "master", "units": [{"kind": "reverb"}]}),
        ("set_fx_chain", {"scope": "layer", "units": [{"kind": "reverb"}]}),
        ("set_params", {"params": {"unison": 5}}),
    )
    svc, fake, _ = _agent(client, monkeypatch, script, Reply("A hall."))
    r = post(client, "/song/ask", {"q": "more reverb on the drums"})
    assert trigger(r)["song-asked"]["said"] == ["Drums: A hall."]
    drums = _track(client, "td")
    assert [u["kind"] for u in drums["fx"]] == ["reverb"] and not drums.get("patch")
    oks = [res["ok"] for _c, res in fake.seen[1]["history"][-1].results]
    assert oks == [False, False, True, False]


def test_gemini_hands_a_sound_to_the_sound_agent(client, monkeypatch):
    answer = {
        "reply": "Wider, and a touch quieter.",
        "actions": [
            {"op": "level", "track": "Lead", "db": -3, "made": {"was": {}}},
            {"op": "sound", "track": "Lead", "sound": "wider", "made": {"was": {}}},
        ],
    }
    svc, fake, sent = _agent(client, monkeypatch, WIDER, Reply("Wide."), answer=answer)
    gain = _track(client, "t2")["gain"]
    q = "why is the lead so narrow? fix it and tuck it in"
    r = post(client, "/song/ask", {"q": q, "section_id": "s2"})
    assert len(sent) == 1 and "Request: wider" in fake.seen[0]["history"][0].text
    assert len(trigger(r)["song-asked"]["said"]) == 2
    lead = _track(client, "t2")
    assert lead["patch"]["unison"] == 5 and lead["gain"] < gain


@pytest.mark.parametrize(
    "words, op",
    [
        ("make the bass darker", "tone"),
        ("give the bass more movement", "busier"),
        ("a wide pad", "part"),
    ],
)
def test_what_the_studio_does_itself_stays_here(client, monkeypatch, words, op):
    plan = songask.read(words, song(client), section_id="s2")
    assert not plan.sound and [a["op"] for a in plan.actions] == [op]


def test_without_a_key_the_words_do_what_they_can(client):
    r = post(client, "/song/ask", {"q": "make the bass darker and wider"})
    said = trigger(r)["song-asked"]
    assert said["said"] == ["Bass is darker."] and "without Gemini" in said["note"]
    refused(post(client, "/song/ask", {"q": "make the bass wider"}), "Gemini")


# --- stacked takes -----------------------------------------------------------------


@pytest.fixture
def pile(client):
    """Three takes over s2 of Vox (120 bpm, 4/4): 4 s, 4 s and 2 s."""
    for level, secs in ((0.1, 4), (0.2, 4), (0.3, 2)):
        r = _take(
            client,
            {"section_id": "s2", "track_id": "ta", "at_bar": "0", "stack": "1"},
            _wav([level] * int(SR * secs)),
        )
        assert r.status_code == 200, r.text[:200]
    return client


def _stack(client):
    return (song(client)["sections"][1].get("stacks") or {}).get("ta") or []


def _heard(client):
    root = client.app.state.studio.data_dir
    s = song(client)
    lengths = {e["clip"]: clips.seconds(root, e["clip"]) for e in _stack(client)}
    lengths |= {a["clip"]: clips.seconds(root, a["clip"]) for a in _takes(client, "s2")}
    names = [e["clip"] for e in _stack(client)]
    out = []
    for a in _takes(client, "s2"):
        at = takestack.start(a, 4)
        out.append(
            (names.index(a["clip"]), at, at + takestack.beats(a, lengths, s["bpm"]))
        )
    return out


def test_a_take_over_another_stacks_and_the_new_one_is_heard(pile):
    assert len(_stack(pile)) == 3
    assert _heard(pile) == [(2, 0, 4), (1, 4, 8)]


def test_picking_beats_keeps_the_rest_and_undoes(pile):
    clip = _stack(pile)[0]["clip"]
    where = {"section_id": "s2", "track_id": "ta", "clip": clip, "op": "pick"}
    was = _heard(pile)
    assert post(pile, "/song/take/stack", {**where, "from": "2", "to": "6"}).is_success
    assert _heard(pile) == [(2, 0, 2), (0, 2, 6), (1, 6, 8)]
    # all of it again is the plain take it was
    post(pile, "/song/take/stack", where)
    (a,) = _takes(pile, "s2")
    assert a["clip"] == clip and "span" not in a and "skip" not in a
    post(pile, "/song/undo")
    assert _heard(pile) == was


def test_the_comp_is_what_the_song_plays(pile):
    """The render: each piece is its own take's audio, where it was sung."""
    r = pile.get("/song/cell/s2/ta.wav")
    assert r.status_code == 200
    with wave.open(io.BytesIO(r.content)) as w:
        x = np.frombuffer(w.readframes(w.getnframes()), "<i2").reshape(-1, 2)[:, 0]
    level = [
        np.abs(x[int(a * SR) : int(b * SR)]).mean() for a, b in ((0.5, 1.5), (2.5, 3.5))
    ]
    assert level[0] / level[1] == pytest.approx(1.5, rel=0.05)  # 0.3, then 0.2


def test_a_piece_plays_its_own_part_of_its_take(client):
    """A piece from the middle of a take is the middle of its audio (it was
    the take's start: level alone could not tell)."""
    x = np.r_[np.full(SR * 2, 0.1), np.full(SR * 2, 0.4)]
    at = {"section_id": "s2", "track_id": "ta", "at_bar": "0", "stack": "1"}
    _take(client, at, _wav(np.zeros(SR * 4)))
    _take(client, at, _wav(x))
    a, b = (e["clip"] for e in _stack(client))
    where = {"section_id": "s2", "track_id": "ta", "op": "pick"}
    post(client, "/song/take/stack", {**where, "clip": a})
    post(client, "/song/take/stack", {**where, "clip": b, "from": "5", "to": "6"})
    r = client.get("/song/cell/s2/ta.wav")
    y = np.frombuffer(r.content[44:], "<i2").reshape(-1, 2)[:, 0].astype(float)
    level = [np.abs(y[int(s * SR) : int(e * SR)]).mean() for s, e in _WINDOWS]
    assert level[0] < 1 and level[2] < 1
    assert level[1] == pytest.approx(max(abs(y)), rel=0.02)
    parts = sm.section_arrangement(song(client), song(client)["sections"][1])
    assert {"skip": 5.0, "span": 1.0}.items() <= parts.arr.clips[1].items()


_WINDOWS = ((0.1, 2.4), (2.55, 2.95), (3.1, 3.9))


def test_discard_and_keep(pile):
    a, b, c = (e["clip"] for e in _stack(pile))
    where = {"section_id": "s2", "track_id": "ta"}
    post(pile, "/song/take/stack", {**where, "op": "discard", "clip": c})
    assert [e["clip"] for e in _stack(pile)] == [a, b]
    root = pile.app.state.studio.data_dir
    assert (clips.clip_dir(root) / f"{c}.wav").exists()
    post(pile, "/song/take/stack", {**where, "op": "flatten"})
    assert not _stack(pile) and "stacks" not in song(pile)["sections"][1]
    assert _takes(pile, "s2")
    refused(post(pile, "/song/take/stack", {**where, "op": "flatten"}))


@pytest.mark.parametrize("bad", [{"op": "x"}, {}])
def test_an_unknown_op_is_refused(pile, bad):
    assert post(pile, "/song/take/stack", bad).status_code == 422


def test_hostile_places_are_refused(pile):
    where = {"section_id": "s2", "track_id": "ta", "clip": _stack(pile)[0]["clip"]}
    was = copy.deepcopy(song(pile))
    for lo, hi in (("nan", "4"), ("x", "4"), ("6", "2"), ("99", "120")):
        refused(
            post(
                pile, "/song/take/stack", {**where, "op": "pick", "from": lo, "to": hi}
            )
        )
    assert song(pile) == was


def test_loop_passes_stack_as_one_undo_step(client):
    """A looped recording: every pass a take, the last full one heard."""
    before = copy.deepcopy(song(client))
    for i in range(3):
        data = {"section_id": "s2", "track_id": "ta", "stack": "1", "run": "abc123"}
        if i != 2:
            data["heard"] = "0"
        assert _take(client, data, _wav([0.1 * (i + 1)] * SR * 4)).is_success
    assert len(_stack(client)) == 3
    assert _heard(client) == [(2, 0, 8)]
    post(client, "/song/undo")
    assert song(client) == before


def test_a_song_without_stacks_stores_none(client):
    _take(
        client, {"section_id": "s2", "track_id": "ta", "stack": "1"}, _wav([0.1] * SR)
    )
    assert "stacks" not in song(client)["sections"][1]
    (a,) = _takes(client, "s2")
    assert "skip" not in a and "span" not in a


# --- words -------------------------------------------------------------------------


def _sung(*spans, length=4.0):
    t = np.arange(int(length * SR)) / SR
    on = np.zeros_like(t)
    for a, b in spans:
        on[(t >= a) & (t < b)] = 1.0
    x = sum(np.sin(2 * np.pi * 220 * k * t) / k for k in range(1, 8))
    return 0.2 * x * on


def test_a_line_a_phrase_lands_on_its_phrase():
    spans = [(0.5, 1.5), (2.5, 3.5)]
    got = lyrics.align("hold the line\nno time", spans, 4.0)
    assert [w[0] for w in got] == ["hold", "the", "line", "no", "time"]
    assert got[2][2] <= 1.5 and got[3][1] >= 2.5
    rows = lyrics.lines(got, 0.0, 4.0)
    assert [r["text"] for r in rows] == ["hold the line", "no time"]
    assert all(type(r["at"]) is float for r in rows)
    # the part of the clip a piece plays shows only what it sings
    assert [r["text"] for r in lyrics.lines(got, 2.0, 4.0)] == ["no time"]


def test_editing_a_word_leaves_the_others_where_they_were():
    spans = [(0.0, 4.0)]
    was = lyrics.align("one two three four", spans, 4.0)
    now = lyrics.align("one two seven four", spans, 4.0, was)
    assert [w[0] for w in now] == ["one", "two", "seven", "four"]
    assert now[0] == was[0] and now[1] == was[1] and now[3] == was[3]


def test_words_typed_on_a_take_show_on_the_timeline(client):
    root = client.app.state.studio.data_dir
    save_clip(root, "vox", _sung((0.2, 1.2), (2.0, 3.2)))
    post(client, "/song/section/s2/clip", {"clip": "vox", "track_id": "ta"})
    r = post(client, "/song/take/vox/words", {"text": "hold the <b>line\nno time"})
    assert r.status_code == 200, r.text[:300]
    html = client.get("/view/song").text
    assert html.count('class="take-line"') == 2
    assert "hold the &lt;b&gt;line" in html and "the <b>line" not in html
    assert clips.read_meta(root, "vox")["words"][-1][0] == "time"
    post(client, "/song/take/vox/words", {"text": ""})
    assert "words" not in (clips.read_meta(root, "vox") or {})
    refused(post(client, "/song/take/nobody/words", {"text": "la"}))


def test_gemini_writes_a_tracks_words_down_once(client, monkeypatch):
    root = client.app.state.studio.data_dir
    for i, name in enumerate(("v1", "v2")):
        save_clip(root, name, _sung((0.2, 1.2), length=2.0))
        data = {"clip": name, "track_id": "ta", "at_bar": str(i)}
        post(client, "/song/section/s2/clip", data)
    # no key: said, nothing sent
    monkeypatch.setattr(gemini, "available", lambda *a, **k: "no key")
    refused(post(client, "/song/track/ta/hear"))
    line = {"text": "no time", "start": 0.2, "end": 1.2}
    sent = _gemini(monkeypatch, {"lines": [line]})
    r = post(client, "/song/track/ta/hear")
    assert r.status_code == 200 and len(sent) == 2
    assert "4 words on 2 clips" in trigger(r)["studio-toast"]["message"]
    refused(post(client, "/song/track/ta/hear"))
    assert len(sent) == 2  # they have their words: nothing is sent again
    assert post(client, "/song/take/v1/hear").status_code == 200 and len(sent) == 3


@pytest.mark.parametrize("style", list(styles.STYLES))
def test_what_the_assistant_suggests_is_understood_without_gemini(style):
    s = build.start(style, 1).song
    asks = songask.suggestions(s)
    assert len(asks) == 3
    for text in asks:
        plan = songask.read(text, s)
        assert plan.sure and plan.actions, text
    assert songask.suggestions({"sections": [], "tracks": []}) == []
