"""The flight recorder: the page's report (static/flightrec.js) saved by
POST /debug/incident into <data dir>/diagnostics/ with the server's
timings beside it (studio/flightrec.py)."""

import json
import re
from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from synthlab.studio import flightrec, limits
from synthlab.studio.server import create_app

JS = Path("synthlab/studio/static/flightrec.js")


def _report(**extra):
    return json.dumps(
        {"reason": "error", "page": "/view/perform", "errors": [], "events": []} | extra
    )


def test_an_incident_is_saved_with_the_server_snapshot(tmp_path):
    client = TestClient(create_app(data_dir=tmp_path))
    r = client.post(
        "/debug/incident", data={"report": _report(events=[{"t": 1, "k": "tick"}])}
    )
    assert r.status_code == 204
    name = r.headers["X-Incident"]
    assert re.fullmatch(r"\d{8}-\d{6}-\d{3}-error\.json", name)
    saved = json.loads((tmp_path / "diagnostics" / name).read_text(encoding="utf-8"))
    assert saved["client"]["events"] == [{"t": 1, "k": "tick"}]
    # the server's side of the same moment, as /debug/stats has it
    for key in (
        "requests",
        "renders",
        "render_cache",
        "note_cache",
        "stem_cache",
        "events",
    ):
        assert key in saved["server"], key


def test_always_on_without_debug(tmp_path, monkeypatch):
    monkeypatch.delenv("SYNTHLAB_DEBUG", raising=False)
    client = TestClient(create_app(data_dir=tmp_path))
    assert client.post("/debug/incident", data={"report": _report()}).status_code == 204


@pytest.mark.parametrize("text", ["", "not json", "[1, 2]", '"a string"'])
def test_a_report_that_is_not_a_json_object_is_refused(tmp_path, text):
    client = TestClient(create_app(data_dir=tmp_path))
    assert client.post("/debug/incident", data={"report": text}).status_code == 422
    assert not list((tmp_path / "diagnostics").glob("*.json"))


def test_size_caps(tmp_path, monkeypatch):
    monkeypatch.setattr(limits, "MAX_INCIDENT_BYTES", 2000)
    with pytest.raises(flightrec.BadReport):
        flightrec.save(tmp_path, _report(pad="x" * 3000), {})
    # the body's own cap, before any parsing
    monkeypatch.setattr(limits, "MAX_INCIDENT_UPLOAD_BYTES", 1000)
    client = TestClient(create_app(data_dir=tmp_path))
    assert (
        client.post(
            "/debug/incident", data={"report": _report(pad="x" * 1500)}
        ).status_code
        == 413
    )


def test_the_reason_is_cleaned_for_the_file_name(tmp_path):
    when = datetime(2026, 12, 5, 9, 30, 1, 250000)
    path = flightrec.save(tmp_path, _report(reason="../../Evil Name!!"), {}, now=when)
    assert path.parent == tmp_path / "diagnostics"
    assert path.name == "20261205-093001-250-evil-name.json"
    again = flightrec.save(tmp_path, _report(reason="../../Evil Name!!"), {}, now=when)
    assert again.name == "20261205-093001-250-evil-name-2.json"
    assert flightrec.save(tmp_path, _report(reason=""), {}, now=when).name.endswith(
        "-incident.json"
    )


def test_only_the_newest_are_kept(tmp_path, monkeypatch):
    monkeypatch.setattr(limits, "MAX_INCIDENTS", 3)
    for s in range(5):
        flightrec.save(tmp_path, _report(), {}, now=datetime(2026, 12, 5, 9, 0, s))
    names = sorted(p.name for p in (tmp_path / "diagnostics").glob("*.json"))
    assert [n[9:15] for n in names] == ["090002", "090003", "090004"]


def test_loaded_first_of_the_deferred_scripts_with_its_command(tmp_path):
    html = TestClient(create_app(data_dir=tmp_path)).get("/").text
    deferred = re.findall(r'<script src="/static/([\w.-]+?)\.js[^"]*" defer>', html)
    assert deferred[0] == "flightrec", deferred[:3]
    assert 'id="diag-btn"' in html and 'data-cmd="Save diagnostics"' in html
    assert 'data-keys="Ctrl+Alt+D"' in html


def test_the_page_side_posts_without_send_and_hears_every_kind():
    js = JS.read_text(encoding="utf-8")
    assert 'fetch("/debug/incident"' in js and "synthlab.send(" not in js.replace(
        "Not synthlab.send", ""
    )
    for part in (
        "unhandledrejection",
        "htmx:error",
        "long-animation-frame",
        "longtask",
        "liveLoad",
        "X-Incident",
    ):
        assert part in js, part
    # the live voice's load is handed over by livefx.js's meter
    assert "S.liveLoad = " in Path("synthlab/studio/static/livefx.js").read_text(
        encoding="utf-8"
    )
