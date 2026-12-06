"""The grand piano in the studio (synthlab/kits/piano.py; the sampler panel's
piano card, `KitJobs` over `fetch.PIANO`, the three grands on the Core keys
shelf: `studio/instruments.py`; studio docs/sampler-and-clips.md, "The grand
piano").

No network and, except where a test builds the small stand-in piano
(tests/pianokit.py), no piano on disk. What this cannot hold: how the
grands sound (nobody has listened)."""

from __future__ import annotations

import io
import threading
import zipfile

import pytest
from fastapi.testclient import TestClient

from synthlab.kits import fetch, piano
from synthlab.studio import instruments, sounds
from synthlab.studio.app import create_app
from synthlab.studio.recipes import core_cards

HX = {"HX-Request": "true", "HX-Current-URL": "http://testserver/view/library"}
ED = {"HX-Request": "true", "HX-Current-URL": "http://testserver/view/editor"}


@pytest.fixture
def no_piano(tmp_path, monkeypatch):
    monkeypatch.setenv(fetch.PIANO_ENV, str(tmp_path / "no-piano"))
    piano.forget()
    yield
    piano.forget()


@pytest.fixture
def client(tmp_path, no_piano):
    with TestClient(create_app(data_dir=tmp_path / "data")) as c:
        yield c


def _use(c, name="Grand Piano", headers=HX):
    return c.post("/fragment/instrument/load", data={"name": name}, headers=headers)


# --- the sounds -----------------------------------------------------------------


def test_three_grands_sit_on_the_core_keys_shelf():
    keys = dict(core_cards())["keys"]
    grands = [c for c in keys if c["kind"] == "instrument"]
    assert sorted(c["name"] for c in grands) == [
        "Bright Grand",
        "Grand Piano",
        "Soft Grand",
    ]
    for c in grands:
        assert "core" in c["tags"] and c["centroid"] > 0 and len(c["spectrum"]) == 24
    by = {c["name"]: c["centroid"] for c in grands}
    assert by["Soft Grand"] < by["Grand Piano"] < by["Bright Grand"]
    assert "instrument:Grand Piano" in sounds.shipped_keys()


def test_each_grand_plays_the_piano_live(client):
    for e in instruments.SOUNDS:
        p = instruments.patch(e)
        assert p.osc1 == "sampler" and p.sampler_instrument == "salamander"
        assert p.attack <= 0.002 and p.sustain == 1.0
        from synthlab import sampler

        assert sampler.live_instrument_ok(p)
    assert instruments.get("Nope") is None
    assert sounds.find(client.app.state.svc, "instrument", "Nope") is None


def test_use_from_the_shelf_lands_the_piano_on_synths(client):
    r = _use(client, "Soft Grand")
    assert r.status_code == 200 and r.headers["HX-Push-Url"] == "/view/editor"
    s = client.app.state.studio
    assert s.patch.name == "Soft Grand"
    assert s.patch.sampler_instrument == "salamander"
    fx = s.layers[s.active_layer]["fx"]
    assert [u["kind"] for u in fx] == ["reverb"]  # its room


def test_the_library_card_hears_and_uses_the_instrument(client):
    html = client.get("/view/library").text
    card = html.split('data-name="Grand Piano"')[1].split("</article>")[0]
    assert 'data-note="/instrument/Grand%20Piano/audition.wav?mix=1"' in card
    assert 'hx-post="/fragment/instrument/load"' in card


# --- not downloaded -------------------------------------------------------------


def test_a_render_without_the_piano_is_a_toast_not_silence(client):
    _use(client)
    r = client.post("/fragment/preview", headers=ED)
    assert r.status_code == 422
    assert "not downloaded" in r.text
    assert client.get("/instrument/Grand%20Piano/audition.wav").status_code == 422


def test_the_sampler_panel_offers_the_download(client):
    _use(client)
    html = client.get("/view/editor").text
    card = html.split('id="piano-card"')[1].split("</section>")[0]
    assert "Salamander Grand Piano" in card and "727 MB" in card
    assert 'hx-post="/fragment/piano/download"' in card
    assert "Alexander Holm" in card and "CC-BY 3.0" in card
    # the one sample's tools are not the piano's
    panel = html.split('id="sampler-panel"')[1].split('id="piano-card"')[0]
    assert "No sample yet" not in html.split('id="sampler-panel"')[1][:4000]
    assert "Chop" not in panel


class _Fake:
    def __init__(self):
        self.gate, self.ran = threading.Event(), 0

    def __call__(self, progress, cancel):
        self.ran += 1
        progress(200_000_000, 727_000_000)
        self.gate.wait(5)
        if cancel():
            raise fetch.Cancelled("Download cancelled.")


def test_the_download_runs_once_and_the_card_polls_until_it_lands(client, monkeypatch):
    svc = client.app.state.svc
    assert svc.pianos.kit is fetch.PIANO
    fake = _Fake()
    monkeypatch.setattr(svc.pianos, "fetch_kit", fake)
    forgot = []
    real = piano.forget
    monkeypatch.setattr(piano, "forget", lambda: forgot.append(1) or real())
    _use(client)
    r = client.post("/fragment/piano/download", headers=ED)
    assert r.status_code == 200 and 'id="piano-card"' in r.text
    assert "/fragment/piano/job?watch=1" in r.text and "every 1s" in r.text
    assert (
        "already downloading"
        in client.post("/fragment/piano/download", headers=ED).text
    )
    line = client.get("/fragment/piano/job?watch=1").text
    assert "200/727 MB" in line
    fake.gate.set()
    svc.pianos.join()
    assert fake.ran == 1 and forgot  # the piano's 2 s belief is dropped
    monkeypatch.setattr(piano, "ready", lambda instrument="salamander": True)
    ended = client.get("/fragment/piano/job?watch=1").text
    assert "every 1s" not in ended
    # the page asks for its sound again: /patch.json now names the live set
    assert 'hx-post="/fragment/preview"' in ended and 'hx-trigger="load"' in ended


def test_cancel_stops_the_download(client, monkeypatch):
    svc = client.app.state.svc
    fake = _Fake()
    monkeypatch.setattr(svc.pianos, "fetch_kit", fake)
    _use(client)
    client.post("/fragment/piano/download", headers=ED)
    client.post("/fragment/piano/cancel", headers=ED)
    fake.gate.set()
    svc.pianos.join()
    assert svc.pianos.last_error() == "Cancelled."
    assert "Cancelled." in client.get("/fragment/piano/job?watch=1").text


def test_a_ready_piano_asks_for_nothing(client, monkeypatch):
    monkeypatch.setattr(piano, "ready", lambda instrument="salamander": True)
    _use(client)
    html = client.get("/view/editor").text
    card = html.split('id="piano-card"')[1].split("</section>")[0]
    assert "/fragment/piano/download" not in card
    assert "16 velocity layers" in card


# --- the project ----------------------------------------------------------------


def test_a_project_playing_the_piano_carries_its_credit(client):
    def notes():
        z = zipfile.ZipFile(io.BytesIO(client.get("/project.zip").content))
        return z.read("NOTES.txt").decode() if "NOTES.txt" in z.namelist() else None

    assert notes() is None
    _use(client)
    text = notes()
    assert piano.CREDIT in text and piano.CREDIT_URL in text
