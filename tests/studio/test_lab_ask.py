""" "Pull out…" in the Sample Lab: words into a plan (`labask.py`), a part
out of a stem (`labpull.py`, on drums the engine rendered a track at a
time, so what was kept and what was dropped can be measured), and the lane
it becomes (`labjobs.LabJobs.pull`, `POST /lab/ask`, `/lab/part`) — with a
fake separator and no network."""

from __future__ import annotations

import json
import threading
from types import SimpleNamespace

import numpy as np
import pytest
from fastapi.testclient import TestClient

from synthlab import Song, stems
from synthlab.audio import read_pcm16, wav_bytes
from synthlab.core import SR
from synthlab.studio import lab, labask, labpull, limits, sources, takecoach
from synthlab.studio.agent.client import AgentError
from synthlab.studio.agent.config import AgentConfig
from synthlab.studio.clips import list_clips
from synthlab.studio.server import create_app
from tests.songs import stems as tracks
from tests.studio.lab_helpers import (
    LAB,
    FilterBank,
    OneStem,
    SixBands,
    fake_separation,
    separate,
    song_wav,
    source_id,
    upload,
)

# --- the words ----------------------------------------------------------------

PLANS = {
    # one stem
    "the vocals": "vocals",
    "Vocals": "vocals",
    "vocls": "vocals",
    "can you isolate the singing from this song please": "vocals",
    "acapella": "vocals",
    "a cappella": "vocals",
    "drums": "drums",
    "the drum kit": "drums",
    "percusion": "drums",
    "bass line": "bass",
    "base": "bass",
    "just the bass guitar": "bass",
    "gtr": "guitar",
    "keys": "piano",
    "the rest": "other",
    # inside one
    "snare": "snare",
    "snair": "snare",
    "pull out the kick drum": "kick",
    "bass drum": "kick",
    "hi-hats": "hats",
    "hihat": "hats",
    "claps": "clap",
    "cymbals": "cymbals",
    "sub bass": "sub bass",
    "sub-bass": "sub bass",
    "the sub": "sub bass",
    "lead vocal": "lead vocals",
    "backing vocals": "backing vocals",
    "harmonies": "backing vocals",
    # several
    "drums and bass": "drums + bass",
    "bass & drums": "drums + bass",
    "the rhythm section": "drums + bass",
    "kick, snare": "kick + snare",
    "kick and drums": "drums",
    # less
    "everything but the drums": "everything but drums",
    "everything except the drums and the bass": "everything but drums and bass",
    "all but the guitar": "everything but guitar",
    "no drums": "everything but drums",
    "drumless": "everything but drums",
    "take out the drums": "everything but drums",
    "take the drums out": "everything but drums",
    "drums removed": "everything but drums",
    "whole mix minus the kick": "everything but kick",
    "the drums without the kick": "drums without kick",
    "vocals but not the backing vocals": "vocals without backing vocals",
    "vocals without drums": "vocals",
    "no drums, just bass": "bass",
    "instrumental": "instrumental",
    "karaoke version": "instrumental",
    "backing track": "instrumental",
    "without vocals": "instrumental",
}


@pytest.mark.parametrize("words", PLANS)
def test_words_become_a_plan_and_its_name_says_the_same(words):
    plan = labask.read(words)
    assert isinstance(plan, labask.Plan), plan
    assert plan.name == PLANS[words]
    assert labask.read(plan.name) == plan  # what the lane is called asks for it


@pytest.mark.parametrize(
    ("words", "nearest"),
    [
        ("strings", "other"),
        ("the trumpet", "other"),
        ("808", "sub bass"),
        ("crash", "cymbals"),
        ("tambourine", "drums"),
        ("guitar solo", "guitar"),
        ("everything but the synth", "other"),
        ("the wobbly bit", "vocals"),
        ("the vocals in the chorus", "vocals"),
        ("everything", "vocals"),
        ("kick without the drums", "kick"),
        ("", "vocals"),
        ("bus", "vocals"),  # short: never "corrected" into bass
    ],
)
def test_what_no_stem_holds_is_refused_with_the_nearest(words, nearest):
    no = labask.read(words)
    assert isinstance(no, labask.Refusal) and no.problem
    assert nearest in no.options
    for option in no.options:  # every option offered is one it can do
        assert isinstance(labask.read(option), labask.Plan)


def test_a_plan_names_its_model_and_its_pieces():
    six = stems.HTDEMUCS_6S.sources
    assert labask.read("guitar").six and labask.read("all but the piano").six
    assert not labask.read("instrumental").six
    of = labask.read("everything but the drums").of
    assert of(stems.SOURCES) == [(s, (), ()) for s in ("bass", "other", "vocals")]
    assert len(of(six)) == 5  # the same words on the 6-stem set
    assert labask.read("kick and vocals").of(stems.SOURCES) == [
        ("drums", ("kick",), ()),
        ("vocals", (), ()),
    ]
    assert labask.read("drums without the hats").of(stems.SOURCES) == [
        ("drums", (), ("hat",))
    ]
    assert labask.read("cymbals but not hats").of(stems.SOURCES) == [
        ("drums", ("ring",), ())
    ]
    assert labask.read("vocals").lane == "vocals" and not labask.read("vocals").about
    assert labask.read("kick").lane == "" and "approximate" in labask.read("kick").about


# --- Gemini, for other words --------------------------------------------------

CONFIG = AgentConfig(api_key="secret-key-123")


def _client(answer, seen=None):
    def generate_content(**kw):
        if seen is not None:
            seen.append(kw)
        if isinstance(answer, Exception):
            raise answer
        return SimpleNamespace(text=json.dumps(answer), usage_metadata=None)

    return SimpleNamespace(models=SimpleNamespace(generate_content=generate_content))


def test_gemini_maps_words_onto_the_vocabulary_and_nothing_else():
    pytest.importorskip("google.genai")
    seen: list = []
    answer = {"include": ["kick", "theremin"], "minus": [], "nearest": []}
    plan = labask.ask("the boom", config=CONFIG, client=_client(answer, seen))
    assert isinstance(plan, labask.Plan) and plan.include == ("kick",)
    assert seen[0]["contents"] == "They typed: the boom"  # the words alone
    none = {"include": [], "minus": [], "nearest": ["other"]}
    no = labask.ask("the oboe", config=CONFIG, client=_client(none))
    assert isinstance(no, labask.Refusal) and no.options == ("other",)
    with pytest.raises(AgentError) as err:
        labask.ask("x", config=CONFIG, client=_client(OSError("bad secret-key-123")))
    assert "secret-key-123" not in str(err.value)
    with pytest.raises(AgentError):
        labask.ask("x", config=CONFIG, client=_client(["not", "it"]))


# --- the audio ----------------------------------------------------------------

BEAT = {
    "kick": "x...x...x...x...",  # four on the floor: the clap is never alone
    "snare": "....x.......x...",
    "hat": "x.x.x.x.x.x.x.x.",
}


def _kit(rows: dict[str, str], bars: int = 4, bpm: float = 120):
    """(the mix, each drum's own track)."""
    song = Song(bpm=bpm)
    for voice, row in rows.items():
        song.drum(voice, voice, row, bars=bars, gain=0.4 if voice == "hat" else 0.7)
    parts = tracks(song, bars * 240.0 / bpm)
    return sum(parts.values()).astype(np.float32), parts


def _kept_db(out: np.ndarray, part: np.ndarray) -> float:
    """How much of a drum's own track is in `out`, in dB (0: all of it)."""
    share = float(np.sum(out * part) / np.sum(part * part))
    return 20.0 * float(np.log10(abs(share) + 1e-6))


def test_a_pulled_kick_keeps_the_kick_and_drops_the_rest():
    mix, parts = _kit(BEAT)
    out, note = labpull.take("drums", mix, ("kick",))
    assert out.shape == mix.shape and not note
    assert _kept_db(out, parts["kick"]) > -1.5  # measured -0.9
    assert _kept_db(out, parts["hat"]) < -30  # measured -64
    assert _kept_db(out, parts["snare"]) < -20  # measured -33


def test_hats_and_a_snare_that_is_always_on_a_kick():
    mix, parts = _kit(BEAT)
    hats, _ = labpull.take("drums", mix, ("hat",))
    assert _kept_db(hats, parts["hat"]) > -2  # measured -0.7
    assert max(_kept_db(hats, parts[p]) for p in ("kick", "snare")) < -18
    snare, _ = labpull.take("drums", mix, ("snare",))
    assert _kept_db(snare, parts["snare"]) > -6  # measured -3.7
    assert max(_kept_db(snare, parts[p]) for p in ("kick", "hat")) < -15


def test_the_parts_of_a_stem_sum_back_to_it():
    mix, _parts = _kit(BEAT)
    every = labpull.take("drums", mix, labpull.DRUM_CLASSES)[0]
    assert np.max(np.abs(every - mix)) < 1e-4


def test_a_drum_that_is_not_there_is_said_not_made_up():
    mix, _ = _kit({"kick": "x...x...x...x..."})
    with pytest.raises(labpull.PullError, match="No hi-hat"):
        labpull.take("drums", mix, ("hat",))
    apart, _ = _kit({"kick": "x.......x.......", "snare": "....x.......x..."})
    with pytest.raises(labpull.PullError, match="No clap"):
        labpull.take("drums", apart, ("clap",))
    with pytest.raises(labpull.PullError, match="silent"):
        labpull.take("drums", mix * 0, ("kick",))


def _tone(hz: float, seconds: float = 2.0) -> np.ndarray:
    return 0.3 * np.sin(2 * np.pi * hz * np.arange(int(seconds * SR)) / SR)


def test_sub_is_the_bass_under_ninety_hertz():
    low, high = _tone(45), _tone(400)
    out, _ = labpull.take("bass", np.column_stack([low + high] * 2), ("sub",))
    assert _kept_db(out[:, 0], low) > -0.5 and _kept_db(out[:, 0], high) < -60


def test_lead_is_the_middle_and_backing_the_sides():
    lead, left, right = _tone(440), _tone(660), _tone(880)
    x = np.column_stack([lead + left, lead + right]).astype(np.float32)
    out, _ = labpull.take("vocals", x, ("lead",))
    back, _ = labpull.take("vocals", x, ("backing",))
    assert _kept_db(out[:, 0], lead) > -0.5 and _kept_db(back[:, 0], lead) < -20
    assert _kept_db(back[:, 0], left) > -2 and _kept_db(out[:, 0], left) < -12
    assert np.allclose(out + back, x, atol=1e-5)
    with pytest.raises(labpull.PullError, match="mono"):
        labpull.take("vocals", np.column_stack([lead, lead]), ("backing",))


def test_cancel_stops_it():
    mix, _ = _kit(BEAT)
    with pytest.raises(stems.Cancelled):
        labpull.take("drums", mix, ("kick",), cancel=lambda: True)


# --- the page -----------------------------------------------------------------


@pytest.fixture(scope="module")
def wav() -> bytes:
    return song_wav(bars=4)


@pytest.fixture
def client(tmp_path, wav) -> TestClient:
    c = TestClient(create_app(data_dir=tmp_path))
    assert upload(c, wav).status_code == 200
    return c


def _meta(client) -> dict:
    return sources.list_sources(client.app.state.svc.data_dir)[0]


def _ask(client, text: str, **data):
    data = {"source": source_id(client), "text": text, **data}
    r = client.post("/lab/ask", data=data, headers=LAB)
    client.app.state.svc.lab.join()
    return r


def test_asking_on_a_song_not_separated_separates_and_finishes_by_itself(
    client, monkeypatch, tmp_path
):
    bank = fake_separation(client, monkeypatch)
    r = _ask(client, "everything but the drums")
    assert r.status_code == 200 and 'id="lab-job"' in r.text
    meta = _meta(client)
    assert meta["stems"]["model"] == stems.HTDEMUCS.id
    (part,) = meta["parts"]
    assert part["name"] == "everything but drums" and part["about"] == ""
    assert part["ask"] == "everything but the drums"
    assert meta["picked"] == [part["id"]] and lab.what(meta) == part["name"]
    # what is on disk is the other three stems, summed
    out = sources.read(tmp_path, meta, part["id"])
    want = sources.read_sum(tmp_path, meta, ["bass", "other", "vocals"])
    assert np.allclose(out, want, atol=1e-3)
    # the poll that finds the job over brings the lane and says so
    sid = meta["id"]
    done = client.get(f"/fragment/lab/job?watch=1&source={sid}", headers=LAB).text
    assert f'data-lane="{part["id"]}"' in done and "Pulled out" in done
    # heard, named, downloadable, and every next step of a stem's lane
    url = lab.source_context(tmp_path, meta, 120)["audio_url"]
    heard, _sr = read_pcm16(client.get(url).content)
    assert np.max(np.abs(heard)) > 0.01
    got = client.get(f"/lab/{sid}/stem/{part['id']}.flac")
    assert got.status_code == 200
    assert "everything but drums.flac" in got.headers["content-disposition"]
    kept = client.post("/lab/send", data={"source": sid, "target": "clip"}, headers=LAB)
    assert kept.headers["X-Clip-Name"].startswith("everything but drums bar")
    clip = list_clips(client.app.state.svc.state.data_dir)[0]
    assert clip["lab"]["parts"] == ["everything but drums"] and not clip["lab"]["stems"]
    # the same words again: the lane that is there, nothing run
    calls = bank.calls
    again = _ask(client, "no drums")
    assert "is what the selection plays now" in again.text and bank.calls == calls
    assert len(_meta(client)["parts"]) == 1


def test_one_whole_stem_is_its_own_lane_not_a_copy(client, monkeypatch):
    separate(client, monkeypatch)
    r = _ask(client, "the vocals")
    meta = _meta(client)
    assert meta["picked"] == ["vocals"] and not meta["parts"]
    assert "“vocals” is what the selection plays now" in r.text


def test_the_guitar_needs_the_other_model_and_keeps_the_first_set(client, monkeypatch):
    sid = separate(client, monkeypatch)
    fake_separation(client, monkeypatch, SixBands())
    _ask(client, "guitar")
    meta = _meta(client)
    assert meta["stems"]["model"] == stems.HTDEMUCS_6S.id
    assert meta["picked"] == ["guitar"]
    assert len(sources.models_on_disk(client.app.state.svc.data_dir, sid)) == 2


def test_a_kick_is_a_lane_that_says_it_is_approximate(tmp_path, monkeypatch):
    mix, parts = _kit(BEAT)
    c = TestClient(create_app(data_dir=tmp_path))
    upload(c, wav_bytes(mix * 0.8))
    fake_separation(c, monkeypatch, OneStem("drums"))
    _ask(c, "the kick")
    meta = _meta(c)
    part = meta["parts"][0]
    assert part["stems"] == ["drums"] and "approximate" in part["about"]
    page = c.get("/view/lab").text
    assert 'class="lab-lane lane-drums picked feeds"' in page and "lab-about" in page
    out = sources.read(tmp_path, meta, part["id"])
    assert _kept_db(out, parts["hat"][: len(out)]) < -30
    # its level is the lane's, its chop its own mix, by name
    form = {"source": meta["id"], "stems": "1", f"stem.{part['id']}": "on"}
    form[f"level.{part['id']}"] = "-6"
    c.post("/lab/region", data=form, headers=LAB)
    meta = _meta(c)
    assert meta["picked"] == [part["id"]]
    assert sources.levels(meta)[part["id"]] == -6.0
    c.post("/lab/chop", data={"source": meta["id"], "op": "add"}, headers=LAB)
    chop = _meta(c)["chops"][0]
    assert chop["stems"] == [part["id"]] and chop["name"].startswith("kick ")
    url = f"/lab/{meta['id']}/chop/{chop['id']}.wav"
    assert c.get(url).status_code == 200
    # removed: off the song and the disk; the chop says what it misses
    gone = {"source": meta["id"], "part": part["id"]}
    r = c.post("/lab/part", data=gone, headers=LAB)
    assert r.status_code == 200 and "needs a pulled part that was removed" in r.text
    assert not list((tmp_path / "sources" / meta["id"] / "parts").iterdir())
    assert c.get(url).status_code == 404
    assert c.post("/lab/part", data=gone, headers=LAB).status_code == 422


def test_a_part_that_is_not_there_ends_in_words(client, monkeypatch):
    fake_separation(client, monkeypatch, OneStem("other"))
    _ask(client, "the snare")
    assert client.app.state.svc.lab.last["error"] == "The drums stem is silent."
    meta = _meta(client)
    assert meta["stems"]["model"] and not meta["parts"]  # the stems stay
    assert "The drums stem is silent." in client.get("/view/lab").text


def test_a_refusal_stays_by_the_field_with_the_nearest_parts(client):
    r = _ask(client, "the strings")
    assert r.status_code == 200 and "No stem holds “strings” on its own" in r.text
    assert 'value="the strings"' in r.text and 'data-cmd="Pull out: other"' in r.text
    assert client.app.state.svc.lab.last is None  # nothing ran


def test_unknown_words_go_to_gemini_only_with_a_key(client, monkeypatch):
    separate(client, monkeypatch)
    assert "No part here is called “boomy”" in _ask(client, "the boomy thing").text
    asked = []

    def ask(text):
        asked.append(text)
        return labask.Plan(("bass",))

    monkeypatch.setattr(labask, "available", lambda: None)
    monkeypatch.setattr(labask, "ask", ask)
    _ask(client, "the boomy thing")
    assert asked == ["the boomy thing"] and _meta(client)["picked"] == ["bass"]
    _ask(client, "the drums")  # a word it knows never leaves the machine
    _ask(client, "strings")
    assert len(asked) == 1

    def fails(text):
        raise AgentError("Gemini could not be reached.")

    monkeypatch.setattr(labask, "ask", fails)
    r = _ask(client, "the boomy thing")
    assert r.status_code == 200 and "could not be reached" in r.text


def test_the_client_is_takecoachs_so_the_suites_guard_covers_it():
    with pytest.raises(AssertionError, match="real Gemini client"):
        takecoach.client_for(CONFIG)


def test_a_download_is_named_and_waits_for_a_yes(client, monkeypatch):
    jobs = client.app.state.svc.lab
    fake_separation(client, monkeypatch)
    have = {"model": False, "setup": 32}
    monkeypatch.setattr(
        jobs,
        "availability",
        lambda: {"runtime": True, "megabytes": 316, "reason": "", **have},
    )
    order = []

    def setup(progress, cancel):
        order.append("runtime")
        progress(1, 3)
        have["setup"] = 0

    def fetch(progress, cancel):
        order.append("model")
        have["model"] = True

    monkeypatch.setattr(jobs, "setup_runtime", setup)
    monkeypatch.setattr(jobs, "fetch_model", fetch)
    page = client.get("/view/lab").text  # the Separate button's own confirm
    assert "first downloads its model (316 MB) and the runtime" in page
    r = _ask(client, "drums and bass")
    assert "the 4-stem model (316 MB) and the runtime that runs it" in r.text
    assert "Download and pull" in r.text and order == [] and jobs.last is None
    _ask(client, "drums and bass", ok="1")
    assert order == ["runtime", "model"]
    assert _meta(client)["parts"][0]["name"] == "drums + bass"


def test_cancel_kills_the_helper_mid_segment_and_drops_the_request(client, monkeypatch):
    started, killed, closed = threading.Event(), threading.Event(), []

    class Slow(FilterBank):
        def run(self, chunk):
            started.set()
            assert killed.wait(20)
            raise stems.StemsError("The separation helper stopped.")

        def kill(self):
            killed.set()

        def close(self):
            closed.append(True)

    fake_separation(client, monkeypatch, Slow())
    data = {"source": source_id(client), "text": "the kick"}
    client.post("/lab/ask", data=data, headers=LAB)
    assert started.wait(20)
    assert "then “kick”" in client.get("/view/lab").text  # what it is for
    busy = client.post("/lab/ask", data=data, headers=LAB)
    assert busy.status_code == 422 and "one job at a time" in busy.text
    client.post("/lab/cancel", data=data, headers=LAB)
    jobs = client.app.state.svc.lab
    jobs.join()
    assert jobs.last["error"] == "Cancelled." and closed == [True]
    meta = _meta(client)
    assert not meta["stems"]["model"] and not meta["parts"]


def test_a_song_holds_only_so_many_parts(client, monkeypatch):
    separate(client, monkeypatch)
    monkeypatch.setattr(limits, "MAX_LAB_PARTS", 1)
    _ask(client, "drums and bass")
    r = _ask(client, "bass and vocals")
    assert r.status_code == 422 and "remove one first" in r.text
    assert len(_meta(client)["parts"]) == 1
    bad = {"source": "../x", "text": "bass"}
    assert client.post("/lab/ask", data=bad, headers=LAB).status_code == 422


def test_a_hostile_meta_draws_a_clean_page(client, monkeypatch, tmp_path):
    sid = separate(client, monkeypatch)
    path = tmp_path / "sources" / sid / "meta.json"
    raw = json.loads(path.read_text("utf-8"))
    raw["parts"] = [
        {"id": "../../x", "name": "a"},
        {"id": "part-0123456789", "name": "<b>'\"x</b>"},  # no file
        "junk",
        {"id": ["part-0123456789"]},
    ]
    raw["picked"] = ["part-0123456789", "vocals", {"a": 1}]
    path.write_text(json.dumps(raw), "utf-8")
    meta = _meta(client)
    assert meta["parts"] == [] and meta["picked"] == ["vocals"]
    assert client.get("/view/lab").status_code == 200
    assert client.get(f"/lab/{sid}/stem/part-0123456789.flac").status_code == 404
