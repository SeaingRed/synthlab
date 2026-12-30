"""A saved song's versions (`songhistory.py`, `songdiff.py`): a save never
writes over the only copy, what changed is said a part at a time, and one
part or all of it comes back."""

from __future__ import annotations

import copy
import json

from synthlab.studio import projects, songdiff, songhistory
from tests.studio.test_projects import _id, _state, _titled, _work
from tests.studio.test_song_routes import (  # noqa: F401
    client,
    post,
    song,
    song_dict,
    use_song,
)


def _versions(client) -> list[dict]:  # noqa: F811
    root = _state(client).data_dir
    return songhistory.rows(root, projects.current(root)["id"])


def _saved(client, title="First") -> dict:  # noqa: F811
    use_song(client, song_dict())
    _titled(client, title)
    post(client, "/projects/save", {"note": "the original"})
    return _work(client)


def test_every_save_is_kept_and_going_back_loses_nothing(client):  # noqa: F811
    first = _saved(client)
    post(client, "/song/meta", {"title": "Second", "bpm": "133"})
    post(client, "/projects/save", {})
    post(client, "/projects/save", {})  # nothing moved: no version
    v2, v1 = _versions(client)
    assert v1["note"] == "the original" and len(v2["changes"]) == 2
    assert any("133" in line for line in v2["changes"])
    _titled(client, "Never saved")
    third = _work(client)
    r = post(client, f"/history/{v1['id']}/back", {})
    assert r.headers["HX-Refresh"] == "true" and _work(client) == first
    rows = _versions(client)
    assert rows[0]["note"] == "Back to: the original" and rows[1]["by"] == "auto"
    assert len(rows) == 4 and not projects.changed(_state(client))
    post(client, f"/history/{rows[1]['id']}/back", {})
    assert _work(client) == third


def test_leaving_a_song_keeps_the_save_before_it(client):  # noqa: F811
    first = _saved(client)
    _titled(client, "Spoiled")
    post(client, "/projects/new", {})
    post(client, f"/projects/{_id(client, 'First')}/open", {})
    assert song(client)["title"] == "Spoiled"
    post(client, f"/history/{_versions(client)[-1]['id']}/back", {})
    assert _work(client) == first


def test_one_change_put_back_leaves_the_others(client):  # noqa: F811
    _saved(client)
    s = _state(client)
    was = copy.deepcopy(s.song)
    pid = next(iter(s.song["patterns"]))
    track = s.song["tracks"][1]["id"]

    def spoil(sg):
        sg["patterns"][pid]["name"] = "Spoiled"
        sg["tracks"][1]["gain"] = 0.1
        sg["bpm"] = 99.0

    s.edit_song(spoil)
    (v,) = _versions(client)
    text = client.get(f"/fragment/history/{v['id']}").text
    assert "Changed since: 3" in text and "level" in text and "Tempo" in text
    r = post(client, f"/history/{v['id']}/put", {"kind": "track", "id": track})
    assert r.status_code == 200 and s.song["tracks"] == was["tracks"]
    assert s.song["bpm"] == 99.0 and s.song["patterns"][pid]["name"] == "Spoiled"
    post(client, "/song/undo", {})  # one step
    assert s.song["tracks"][1]["gain"] == 0.1
    for kind, id_ in (("track", track), ("pattern", pid), ("setting", "bpm")):
        post(client, f"/history/{v['id']}/put", {"kind": kind, "id": id_})
    assert s.song == was


def test_what_was_removed_comes_back_whole_and_what_was_added_goes(client):  # noqa: F811
    use_song(client, song_dict())
    s = _state(client)
    was = json.loads(json.dumps(s.song))
    for gone in range(len(was["sections"])):
        now = copy.deepcopy(was)
        sid = now["sections"].pop(gone)["id"]
        now["patterns"].clear()  # its patterns gone with it
        for x in now["sections"]:
            x["cells"] = {}
        songdiff.put_back(now, was, "section", sid)
        assert [x["id"] for x in now["sections"]] == [x["id"] for x in was["sections"]]
        back = now["sections"][gone]
        assert back == was["sections"][gone]
        assert {p for p in back["cells"].values() if p} <= set(now["patterns"])
    for i, t in enumerate(was["tracks"]):
        now = copy.deepcopy(was)
        now["tracks"].pop(i)
        for x in now["sections"]:
            for k in songdiff._BY_TRACK:
                (x.get(k) or {}).pop(t["id"], None)
            x["audio"] = [c for c in x["audio"] if c["track_id"] != t["id"]]
        less = copy.deepcopy(now)
        songdiff.put_back(now, was, "track", t["id"])
        assert not songdiff.changes({"song": was}, {"song": now})
        songdiff.put_back(now, less, "track", t["id"])  # added since: out again
        assert t["id"] not in json.dumps(now["sections"])
        assert now["tracks"] == less["tracks"]
    now = copy.deepcopy(was)
    now["sections"].reverse()
    assert [r["kind"] for r in songdiff.changes({"song": was}, {"song": now})] == (
        ["order"] if len(was["sections"]) > 1 else []
    )
    songdiff.put_back(now, was, "order", "sections")
    assert now == was


def test_the_sound_on_synths_comes_back_alone(client):  # noqa: F811
    _saved(client)
    cutoff = _state(client).patch.cutoff
    post(client, "/fragment/patch", {"cutoff": "432"})
    _titled(client, "Kept")
    (v,) = _versions(client)
    r = post(client, f"/history/{v['id']}/put", {"kind": "session", "id": "sound"})
    assert r.headers["HX-Refresh"] == "true"
    assert _state(client).patch.cutoff == cutoff and song(client)["title"] == "Kept"


def test_work_is_versioned_by_itself(client, monkeypatch):  # noqa: F811
    s, clock = _state(client), [1000.0]
    monkeypatch.setattr(projects, "monotonic", lambda: clock[0])
    monkeypatch.setattr(songhistory, "AUTOS", 3)
    use_song(client, song_dict())
    s.version_due = 0.0
    s.save()  # the first edit: the clock starts
    assert projects.current(s.data_dir) is None
    for i in range(6):
        clock[0] += songhistory.AUTO_S + 1
        s.song["title"] = f"take {i}"
        s.save()
        s.save()  # not due again
        if i == 0:  # a song in no project became one
            post(client, "/projects/save", {"note": "by hand"})
    rows = _versions(client)
    assert [v["by"] for v in rows] == ["auto"] * 3 + ["save"]
    assert rows[-1]["note"] == "by hand" and projects.changed(s)


def test_a_song_saved_before_versions_starts_with_that_save(client):  # noqa: F811
    first = _saved(client)
    root = _state(client).data_dir
    for path in songhistory.root(root, projects.current(root)["id"]).iterdir():
        path.unlink()
    _titled(client, "Later")
    post(client, "/projects/save", {})
    rows = _versions(client)
    assert [v["note"] for v in rows] == ["", "First version"]
    post(client, f"/history/{rows[1]['id']}/back", {})
    assert _work(client) == first


def test_a_version_named_made_a_song_and_bad_ids(client):  # noqa: F811
    _saved(client)
    (v,) = _versions(client)
    r = post(client, f"/history/{v['id']}/name", {"note": " <b>Good\n one "})
    assert "&lt;b&gt;Good one" in r.text
    assert "Made a new song" in post(client, f"/history/{v['id']}/copy", {}).headers[
        "HX-Trigger"
    ].encode().decode("unicode_escape")
    before = _work(client)
    for vid in ("0" * 12, "..", "x"):
        post(client, f"/history/{vid}/back", {})
        client.get(f"/fragment/history/{vid}")
    post(client, f"/history/{v['id']}/put", {"kind": "track", "id": "nope"})
    post(client, f"/history/{v['id']}/put", {"kind": "what", "id": "nope"})
    assert _work(client) == before


def test_a_clip_only_an_old_version_plays_is_still_in_use(client):  # noqa: F811
    s = _state(client)
    sg = song_dict()
    sg["sections"][0]["audio"] = [{"clip": "hook", "at_bar": 0, "track_id": "ta"}]
    use_song(client, sg)
    post(client, "/projects/save-as", {"name": "Uses it"})
    s.song["sections"][0]["audio"] = []
    post(client, "/projects/save", {})
    assert projects.using(s.data_dir) == {"hook": ["Uses it"]}
    projects.remap_clips(s.data_dir, lambda c: "riff" if c == "hook" else c)
    assert projects.using(s.data_dir) == {"riff": ["Uses it"]}
    post(client, f"/history/{_versions(client)[-1]['id']}/back", {})
    assert song(client)["sections"][0]["audio"][0]["clip"] == "riff"
