"""Everything that names a clip, in one table (`clipnames.py`): a rename is
followed by each holder, whichever page it was made on, and each that plays
the clip is said before it is deleted."""

from __future__ import annotations

import numpy as np
import pytest
from fastapi.testclient import TestClient

from synthlab.studio import keytakes, loops
from synthlab.studio.clips import clip_dir, read_meta, save_clip, write_meta
from synthlab.studio.server import create_app

HEAD = {"HX-Request": "true", "HX-Current-URL": "http://testserver/view/song"}


@pytest.fixture
def s(tmp_path):
    with TestClient(create_app(data_dir=tmp_path)) as c:
        state = c.app.state.studio
        state.client = c
        save_clip(tmp_path, "old", np.full(4410, 0.1))
        yield state


def _loop(s, name="riff", **more):
    return loops.save(s.data_dir, name, s.arrangement, s.sound_payload(), **more)


def _take(s):
    _loop(s, take="old")
    return lambda: loops.load(s.data_dir, "riff")["take"]


def _free(s):
    save_clip(s.data_dir, "shaped", np.full(4410, 0.1))
    _loop(s, take="shaped", free={"take": "old", "swing": 0.0})
    return lambda: loops.load(s.data_dir, "riff")["free"]["take"]


def _cut(s):
    save_clip(s.data_dir, "piece", np.full(4410, 0.1))
    meta = read_meta(s.data_dir, "piece") or {}
    write_meta(
        s.data_dir,
        "piece",
        {**meta, "source": "keys", "kept": True, "cut": {"of": "old", "at": 1.0}},
    )
    return lambda: keytakes.cut_of(read_meta(s.data_dir, "piece"))


HOLDERS = {"a loop's audio": _take, "a loop's free take": _free, "a cut": _cut}


@pytest.mark.parametrize("hold", HOLDERS.values(), ids=HOLDERS)
@pytest.mark.parametrize(
    "path, form",
    [
        ("/song/take/old/rename", {"name": "new"}),
        ("/fragment/clip/rename", {"name": "old", "new": "new"}),
    ],
    ids=["song", "library"],
)
def test_a_rename_is_followed(s, hold, path, form):
    named = hold(s)
    assert named() == "old"
    assert s.client.post(path, data=form, headers=HEAD).status_code == 200
    assert named() == "new"


@pytest.mark.parametrize("hold", [_take, _free], ids=["audio", "free take"])
def test_a_loop_counts_as_a_use(s, hold):
    hold(s)
    assert s.clip_usage()["old"]["loops"] == ["riff"]


def test_deleting_one_loop_keeps_the_audio_another_plays(s):
    _loop(s, "one", take="old")
    _loop(s, "two", take="old")
    wav = clip_dir(s.data_dir) / "old.wav"
    r = s.client.post("/loop/delete", data={"name": "one", "audio": "1"}, headers=HEAD)
    assert r.status_code == 200 and wav.exists()
    s.client.post("/loop/delete", data={"name": "two", "audio": "1"}, headers=HEAD)
    assert not wav.exists()  # nobody's now
