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
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from synthlab.kits import fetch, piano
from synthlab.studio import instruments, sounds
from synthlab.studio.app import create_app
from synthlab.studio.recipes import core_cards

STATIC = Path("synthlab/studio/static")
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
    assert "Salamander Grand Piano" in card and "745 MB" in card  # with its extras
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
    assert "200/727 MB" in line  # (the fake's own total)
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


def _card(client):
    html = client.get("/view/editor").text
    return html.split('id="piano-card"')[1].split("</section>")[0]


def test_a_ready_piano_asks_for_nothing(client, monkeypatch):
    monkeypatch.setattr(piano, "ready", lambda instrument="salamander": True)
    monkeypatch.setattr(piano, "extras_ready", lambda instrument="salamander": True)
    _use(client)
    card = _card(client)
    assert "/fragment/piano/download" not in card
    assert "16 velocity layers" in card


def test_a_piano_without_its_extras_is_offered_them_alone(client, monkeypatch):
    monkeypatch.setattr(piano, "ready", lambda instrument="salamander": True)
    _use(client)
    card = _card(client)
    assert 'hx-post="/fragment/piano/download"' in card
    assert "release and pedal sounds (18 MB)" in card
    assert "the piano plays without them" in card
    assert "/fragment/piano/set" not in card


def test_one_download_fetches_the_piano_and_its_extras(client):
    svc = client.app.state.svc
    assert svc.pianos.kits() == (fetch.PIANO, fetch.PIANO_EXTRAS)
    assert svc.pianos.size() == sum(
        e["size"] for k in svc.pianos.kits() for e in fetch.manifest(k)
    )
    have = svc.pianos.availability()
    assert not have["ready"] and have["megabytes"] == 745


def test_the_card_sets_the_tuning_and_the_amounts(client, monkeypatch):
    monkeypatch.setattr(piano, "ready", lambda instrument="salamander": True)
    monkeypatch.setattr(piano, "extras_ready", lambda instrument="salamander": True)
    _use(client)
    card = _card(client)
    for field in ("piano_tuning", "piano_release", "piano_resonance", "piano_pedal"):
        assert f'"{field}"' in card
    svc = client.app.state.svc
    monkeypatch.setattr(svc, "do_render", lambda request, *a: client.app.state.ok)
    from fastapi.responses import Response

    client.app.state.ok = Response(status_code=204)
    post = lambda **d: client.post("/fragment/piano/set", data=d, headers=ED)  # noqa: E731
    # (2xx: the regions that moved ride along out of band)
    assert post(piano_tuning="retuned", piano_release="1").status_code < 300
    assert post(piano_resonance="5", piano_pedal="0.5").status_code < 300
    p = svc.state.patch
    assert (p.piano_tuning, p.piano_release) == ("retuned", 1.0)
    assert (p.piano_resonance, p.piano_pedal) == (2.0, 0.5)  # held to 0..2
    assert post(piano_tuning="bent").status_code == 422
    assert post(piano_release="nan").status_code == 422
    assert post().status_code == 422
    card = _card(client)
    assert 'aria-pressed="true"' in card.split('"piano_pedal": 0.5')[1][:400]


# --- the project ----------------------------------------------------------------


def test_a_project_playing_the_piano_carries_its_credit(client):
    def notes():
        z = zipfile.ZipFile(io.BytesIO(client.get("/project.zip").content))
        return z.read("NOTES.txt").decode() if "NOTES.txt" in z.namelist() else None

    assert notes() is None
    _use(client)
    text = notes()
    assert piano.CREDIT in text and piano.CREDIT_URL in text


# --- a page with the piano missing asks for nothing it cannot have --------------


def test_patch_json_says_what_is_missing_and_the_keys_warm_nothing(client, monkeypatch):
    _use(client)
    p = client.get("/patch.json?view=editor").json()
    assert "not downloaded" in p["missing"]
    js = (STATIC / "piano.js").read_text(encoding="utf-8")
    assert "if (!patch || patch.missing) return;" in js
    monkeypatch.setattr(piano, "ready", lambda instrument="salamander": True)
    p = client.get("/patch.json?view=editor").json()
    assert "extras" in p["missing"]  # the grands play them
    monkeypatch.setattr(piano, "extras_ready", lambda instrument="salamander": True)
    assert client.get("/patch.json?view=editor").json()["missing"] == ""


def test_the_bass_check_waits_quietly_for_the_piano(client):
    _use(client)
    r = client.get("/fragment/bass", headers=ED)
    assert r.status_code == 200 and "HX-Trigger" not in r.headers  # no toast
    assert 'id="bass-panels"' in r.text and "preview-ready from:body" in r.text
    assert "download" in r.text
