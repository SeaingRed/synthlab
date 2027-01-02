"""The Voice page in a project (`studio/voicekeep.py`): its take, the take's
words and its settings are saved with a named project and carried by the
project zip; a project from before this opens on an empty page, and a hostile
one is held to the page's own rules."""

from __future__ import annotations

import io
import json
import time
import zipfile

import numpy as np
import pytest
from fastapi.testclient import TestClient

from synthlab.core import SR
from synthlab.studio import projects, projectzip, voice, voicekeep
from synthlab.studio.clips import save_clip
from synthlab.studio.routes import voicelab
from synthlab.studio.server import create_app

HX = {"HX-Request": "true", "HX-Current-URL": "http://testserver/view/voice"}
WORDS = [["hello", 0.1, 0.4], ["there", 0.4, 0.5]]


def _client(root) -> TestClient:
    return TestClient(create_app(data_dir=root))


def _tone(hz: float, seconds: float = 0.5) -> np.ndarray:
    return 0.4 * np.sin(2 * np.pi * hz * np.arange(int(seconds * SR)) / SR)


def _sing(root, hz: float = 220.0, **settings) -> bytes:
    """A take on the page with words and settings; its WAV."""
    voice.put_take(root, _tone(hz), f"{hz:g} Hz", WORDS)
    voice.write_lab(
        root,
        settings=voice.clean_settings({"bands": 32, "notes": "Am F", **settings}),
        booth=voice.booth.clean_booth({"moves": {"reverse": True}}),
    )
    return voice.take_path(root).read_bytes()


def _page(root) -> dict:
    lab = voice.read_lab(root)
    take = voice.take_path(root)
    return {
        "take": take.read_bytes() if take.is_file() else None,
        "words": voice.history(root).view()["words"],
        **{k: lab[k] for k in ("take", "settings", "booth", "live", "ai")},
        "audio": take.read_bytes() if take.is_file() else None,
    }


def test_a_named_project_brings_its_voice_page_back(tmp_path):
    client = _client(tmp_path)
    s = client.app.state.studio
    _sing(tmp_path)
    one = _page(tmp_path)
    made = projects.save(s, "One")
    assert not projects.changed(s)
    projects.start(s)  # a new project: an empty page
    empty = _page(tmp_path)
    assert empty["audio"] is None and empty["words"] == []
    assert empty["settings"] == voice.DEFAULTS and not projects.changed(s)
    _sing(tmp_path, 330.0, bands=8)
    two = _page(tmp_path)
    assert projects.changed(s)
    kept = projects.open_(s, made["id"])  # the one left is kept with its take
    assert _page(tmp_path) == one
    projects.open_(s, kept["id"])
    assert _page(tmp_path) == two
    # the takes went through the page's history, each once
    rows = voice.history(tmp_path).view()["rows"]
    assert len(rows) == 2


def test_a_changed_voice_page_is_named_and_put_back_from_a_version(tmp_path):
    client = _client(tmp_path)
    s = client.app.state.studio
    _sing(tmp_path)
    one = _page(tmp_path)
    made = projects.save(s, "One", note="first")
    vid = projects.songhistory.rows(tmp_path, made["id"])[0]["id"]
    assert projects.unsaved(s) == []
    _sing(tmp_path, 330.0)
    assert [r["id"] for r in projects.unsaved(s)] == ["voice"]
    projects.put_session(s, vid, "voice")
    assert _page(tmp_path) == one


def test_the_zip_carries_the_take_and_its_carrier_clip(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    client = _client(a)
    save_clip(a, "choir", np.column_stack([_tone(440.0)] * 2))
    wav = _sing(a, carrier="clip", clip="choir")
    page = _page(a)
    bundle = client.get("/project.zip").content
    tid = voicekeep.take_id(wav)
    with zipfile.ZipFile(io.BytesIO(bundle)) as z:
        assert z.read(f"voice/{tid}.wav") == wav
        assert "clips/choir.wav" in z.namelist()
    other = _client(b)
    save_clip(b, "choir", np.column_stack([_tone(550.0)] * 2))  # another choir
    r = other.post(
        "/project/import",
        files={"file": ("song.zip", bundle, "application/zip")},
        headers=HX,
    )
    assert r.status_code == 200
    got = _page(b)
    assert got["settings"].pop("clip") == "choir 2"  # the one that came with it
    page["settings"].pop("clip")
    assert got == page
    # ... and the project it became holds it all
    now = projects.current(b)
    _meta, held = projects.payload(b, now["id"])
    assert held["voice"]["take"] == tid
    assert held["voice"]["settings"]["clip"] == "choir 2"


def _before(root, pid) -> None:
    """Project `pid`'s file as one saved before the page was kept."""
    path = projects._path(root, pid)
    data = projects._load(path)
    data["project"].pop("voice")
    projects._put(path, data["meta"], data["project"])


def test_a_project_from_before_opens_on_an_empty_page_and_takes_no_others(tmp_path):
    s = _client(tmp_path).app.state.studio
    old = projects.save(s, "Old")
    _before(tmp_path, old["id"])
    _sing(tmp_path)
    page = _page(tmp_path)
    mine = projects.save(s, "Mine", new=True)
    projects.open_(s, old["id"])
    assert _page(tmp_path)["audio"] is None
    assert projects.unsaved(s) == [] and not projects.changed(s)
    projects.open_(s, mine["id"])  # leaving it saves nothing of Mine's in it
    assert _page(tmp_path) == page
    assert not projects.payload(tmp_path, old["id"])[1].get("voice")


def test_only_a_save_or_an_export_keeps_the_take(tmp_path):
    client = _client(tmp_path)
    kept = tmp_path / voicekeep.FOLDER
    for hz in (220.0, 330.0, 440.0):
        _sing(tmp_path, hz)
        assert client.get("/fragment/projects", headers=HX).status_code == 200
    assert not list(kept.glob("*.wav"))
    projects.save(client.app.state.studio, "One")
    assert len(list(kept.glob("*.wav"))) == 1


def test_a_take_in_no_project_goes_after_its_week(tmp_path):
    s = _client(tmp_path).app.state.studio
    ids = []
    for hz in (220.0, 330.0):  # the first is only in a version now
        ids.append(voicekeep.take_id(_sing(tmp_path, hz)))
        made = projects.save(s, "One", note=f"{hz:g}")
    spare = voicekeep.store(tmp_path, _sing(tmp_path, 440.0))
    later = time.time() + voicekeep.SPARE_S + 60
    assert voicekeep.sweep(tmp_path) == 0  # its week is not over
    bad = tmp_path / "projects" / "versions" / made["id"] / f"{'0' * 12}.json.gz"
    bad.write_bytes(b"half a file")
    assert voicekeep.sweep(tmp_path, later) == 0  # it might name any of them
    bad.unlink()
    projects.delete(tmp_path, made["id"])  # a deleted one can come back
    assert voicekeep.sweep(tmp_path, later) == 1
    assert voicekeep.audio(tmp_path, spare) is None
    assert all(voicekeep.audio(tmp_path, tid) for tid in ids)


def test_a_renamed_carrier_clip_is_followed_by_the_page_and_its_project(tmp_path):
    s = _client(tmp_path).app.state.studio
    save_clip(tmp_path, "pad", np.column_stack([_tone(440.0)] * 2))
    _sing(tmp_path, carrier="clip", clip="pad")
    made = projects.save(s, "One")
    assert s.rename_clip_everywhere("pad", "warm")
    assert voice.read_lab(tmp_path)["settings"]["clip"] == "warm"
    projects.save(s)
    held = projects.payload(tmp_path, made["id"])[1]["voice"]
    assert held["settings"]["clip"] == "warm"


def test_an_ai_voice_made_for_another_project_is_a_clip_not_its_take(
    tmp_path, monkeypatch
):
    client = _client(tmp_path)
    s = client.app.state.studio
    other = projects.save(s, "Other")
    _sing(tmp_path)
    projects.save(s, "Mine", new=True)

    def say(*_a, **_k):  # the answer comes once another project is open
        projects.open_(s, other["id"])
        return _tone(550.0), []

    monkeypatch.setattr(voicelab.aivoice, "say", say)
    monkeypatch.setattr(voicelab.takecoach, "available", lambda _c: "")
    r = client.post("/voice/ai", data={"text": "hello"}, headers=HX)
    assert r.status_code == 200 and "AI voice" in r.headers["HX-Trigger"]
    assert _page(tmp_path)["audio"] is None
    assert (tmp_path / "clips" / "AI voice.wav").is_file()


@pytest.mark.parametrize(
    "held",
    [
        [],
        "x",
        {"take": "../../state", "words": 4, "settings": [], "booth": "x"},
        {"take": "0" * 16, "origin": 9, "live": 3, "ai": {"singer": []}},
        {"take": 7, "settings": {"bands": "many", "notes": [1], "shift": 1e999}},
    ],
)
def test_a_hostile_voice_page_is_held_to_the_pages_rules(tmp_path, held):
    client = _client(tmp_path)
    s = client.app.state.studio
    _sing(tmp_path)
    s.load_project({**json.loads(json.dumps(s.project_payload())), "voice": held})
    got = _page(tmp_path)
    assert got["audio"] is None and got["settings"] == voice.DEFAULTS
    # what it replaced is in the history, so nothing was lost
    assert len(voice.history(tmp_path).view()["rows"]) == 1
    assert client.get("/view/voice").status_code == 200


def test_a_bundles_take_must_be_one_and_match_its_name(tmp_path):
    client = _client(tmp_path / "a")
    wav = _sing(tmp_path / "a")
    bundle = client.get("/project.zip").content

    def swapped(name: str, data: bytes) -> bytes:
        out = io.BytesIO()
        with (
            zipfile.ZipFile(io.BytesIO(bundle)) as z,
            zipfile.ZipFile(out, "w") as to,
        ):
            for i in z.infolist():
                if not i.filename.startswith("voice/"):
                    to.writestr(i.filename, z.read(i))
            to.writestr(name, data)
        return out.getvalue()

    tid = voicekeep.take_id(wav)
    for name, data in (
        (f"voice/{tid}.wav", b"RIFFnonsense"),
        ("voice/../x.wav", wav),
        ("voice/take.wav", wav),
    ):
        with pytest.raises(projectzip.BundleError):
            projectzip.read(swapped(name, data))
    other = _client(tmp_path / "b")
    s = other.app.state.studio
    wrong = projectzip.read(swapped(f"voice/{'0' * 16}.wav", wav))
    s.load_project(wrong.project)
    projectzip.install(wrong, s)
    assert not list((tmp_path / "b").rglob("voice_kept/*.wav"))
    assert _page(tmp_path / "b")["audio"] is None
