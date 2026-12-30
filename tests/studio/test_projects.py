"""Projects by name (`studio/projects.py`): nothing is lost by opening
another, a project comes back exactly as it was left, clips stay named and
warned about, and a bad file or name changes nothing."""

from __future__ import annotations

import io
import json
import zipfile

import pytest

from synthlab.studio import cliplib, projects
from tests.studio.test_song_routes import (  # noqa: F401
    client,
    post,
    refused,
    song,
    song_dict,
    use_song,
)


def _state(client):  # noqa: F811
    return client.app.state.studio


def _titled(client, title: str) -> None:  # noqa: F811
    assert post(client, "/song/meta", {"title": title}).status_code == 200


def _work(client) -> dict:  # noqa: F811
    return json.loads(json.dumps(projects._work(_state(client).project_payload())))


def _names(client) -> list[str]:  # noqa: F811
    return [p["name"] for p in projects.rows(_state(client).data_dir)]


def _id(client, name: str) -> str:  # noqa: F811
    rows = projects.rows(_state(client).data_dir)
    return next(p["id"] for p in rows if p["name"] == name)


def test_a_project_comes_back_exactly_and_the_one_left_is_saved(client):  # noqa: F811
    _titled(client, "First")
    r = post(client, "/projects/save", {})
    assert r.status_code == 200 and 'id="project-bar"' in r.text
    assert _names(client) == ["First"]  # named for the song
    first = _work(client)
    r = post(client, "/projects/new", {})
    assert r.headers["HX-Refresh"] == "true"
    assert (
        song(client)["sections"] == []
        and projects.current(_state(client).data_dir) is None
    )
    assert not projects.changed(_state(client))
    # a new session with work in it, left unsaved: opening the first keeps it
    use_song(client, song_dict())
    _titled(client, "Second")
    second = _work(client)
    assert post(client, f"/projects/{_id(client, 'First')}/open", {}).status_code == 200
    assert _work(client) == first and not projects.changed(_state(client))
    assert sorted(_names(client)) == ["First", "Second"]
    # an edit to the open one, never saved by hand, is there on the way back
    _titled(client, "First, edited")
    assert projects.changed(_state(client))
    edited = _work(client)
    post(client, f"/projects/{_id(client, 'Second')}/open", {})
    assert _work(client) == second
    post(client, f"/projects/{_id(client, 'First')}/open", {})
    assert _work(client) == edited


def test_an_empty_session_leaves_no_project_behind(client):  # noqa: F811
    post(client, "/projects/save", {})
    post(client, "/projects/new", {})
    post(client, "/projects/new", {})
    assert len(_names(client)) == 1


def test_undo_never_reaches_the_project_before(client):  # noqa: F811
    _titled(client, "A")
    post(client, "/projects/save", {})
    post(client, "/projects/save-as", {"name": "B"})
    _titled(client, "changed in B")
    post(client, f"/projects/{_id(client, 'A')}/open", {})
    post(client, "/song/undo", {})
    assert song(client)["title"] == "A"


def test_save_as_rename_duplicate_delete_and_put_back(client):  # noqa: F811
    root = _state(client).data_dir
    post(client, "/projects/save-as", {"name": "  My\tsong  "})
    post(client, "/projects/save-as", {"name": "my song"})
    assert sorted(_names(client)) == ["My song", "my song 2"]
    assert projects.current(root)["name"] == "my song 2"
    pid = _id(client, "My song")
    post(client, f"/projects/{pid}/rename", {"name": "Other"})
    post(client, f"/projects/{pid}/duplicate", {})
    assert sorted(_names(client)) == ["Other", "Other copy", "my song 2"]
    before = _work(client)
    r = post(client, f"/projects/{_id(client, 'my song 2')}/delete", {})
    assert "Put it back" in r.text and projects.current(root) is None
    assert _work(client) == before  # the session stays
    gone = projects.deleted(root)
    post(client, f"/projects/{gone['id']}/restore", {})
    assert "my song 2" in _names(client) and projects.deleted(root) is None


def test_projects_follow_a_clips_rename_and_warn_of_its_delete(client):  # noqa: F811
    s = _state(client)
    import numpy as np

    from synthlab.studio.clips import save_clip

    save_clip(s.data_dir, "hook", np.zeros((4410, 2)))
    sg = song_dict()
    sg["sections"][0]["audio"] = [{"clip": "hook", "at_bar": 0, "track_id": "ta"}]
    use_song(client, sg)
    post(client, "/projects/save-as", {"name": "Uses it"})
    post(client, "/projects/new", {})
    use = s.clip_usage()["hook"]
    assert use == {"projects": ["Uses it"]}
    assert "the saved project “Uses it”" in cliplib.where_used(use)
    assert s.rename_clip_everywhere("hook", "riff")
    assert s.clip_usage() == {"riff": {"projects": ["Uses it"]}}
    post(client, f"/projects/{_id(client, 'Uses it')}/open", {})
    assert song(client)["sections"][0]["audio"][0]["clip"] == "riff"


def test_a_file_opened_becomes_a_project_and_the_export_is_one(client):  # noqa: F811
    _titled(client, "Mine")
    post(client, "/projects/save", {})
    r = client.get(f"/projects/{_id(client, 'Mine')}/project.zip")
    assert 'filename="Mine.zip"' in r.headers["content-disposition"]
    assert "project.json" in zipfile.ZipFile(io.BytesIO(r.content)).namelist()
    _titled(client, "Mine, later")
    r = client.post(
        "/project/import",
        files={"file": ("From a friend.zip", r.content, "application/zip")},
        headers={"HX-Request": "true"},
    )
    assert r.headers["HX-Refresh"] == "true" and song(client)["title"] == "Mine"
    assert sorted(_names(client)) == ["From a friend", "Mine"]
    post(client, f"/projects/{_id(client, 'Mine')}/open", {})
    assert song(client)["title"] == "Mine, later"


@pytest.mark.parametrize(
    "body", ["", "[]", '{"meta": {"name": "x"},\n"project": {}}', "{"]
)
def test_a_damaged_file_changes_nothing(client, body):  # noqa: F811
    _titled(client, "Safe")
    post(client, "/projects/save", {})
    root = _state(client).data_dir
    (root / "projects" / "0badf00d.json").write_text(body, encoding="utf-8")
    before = _work(client)
    refused(post(client, "/projects/0badf00d/open", {}), "file")
    assert _work(client) == before
    assert projects.current(root)["name"] == "Safe"
    assert client.get("/fragment/projects").status_code == 200


def test_names_and_ids_from_outside_are_held(client):  # noqa: F811
    post(client, "/projects/save-as", {"name": "<b>" + "x" * 500})
    (row,) = projects.rows(_state(client).data_dir)
    assert len(row["name"]) <= 60
    assert "<b>x" not in client.get("/fragment/projects").text
    refused(post(client, f"/projects/{row['id']}/rename", {"name": " \x00 "}), "name")
    for pid in ("..%5Cstate", "ABCDEF12", "00000000"):
        assert post(client, f"/projects/{pid}/open", {}).status_code == 422
        assert client.get(f"/projects/{pid}/project.zip").status_code == 404
    assert post(client, f"/projects/{row['id']}/explode", {}).status_code == 404


def test_a_full_shelf_refuses_and_leaves_the_session(client, monkeypatch):  # noqa: F811
    monkeypatch.setattr(projects.limits, "MAX_PROJECTS", 1)
    post(client, "/projects/save-as", {"name": "one"})
    refused(post(client, "/projects/save-as", {"name": "two"}), "delete one")
    assert _names(client) == ["one"]
