from copy import deepcopy

import numpy as np
import pytest

from synthlab.effects import _mix_owned
from synthlab.studio import versions


def test_round_trip(tmp_path, monkeypatch):
    song = {
        "tracks": [{"id": "a", "kind": "synth", "pan": 0.4, "sends": [0.4]}],
        "sections": [1],
    }
    original = deepcopy(song)
    versions.save(tmp_path, "first", song)
    song["tracks"][0].update(pan=-1, sends=[0.2])
    song["sections"].append(2)
    saved = versions.read(tmp_path)["first"]
    versions.recall(song, saved, "strip", "a")
    assert song["tracks"][0]["pan"] == 0.4 and song["tracks"][0]["sends"] == [0.2]
    versions.recall(song, saved, "mix")
    assert song["sections"] == [1, 2] and song["tracks"] == original["tracks"]
    versions.recall(song, saved, "song")
    assert song == original
    with pytest.raises(versions.SongError):
        versions.save(tmp_path, "first", song)

    def fail(fd):
        raise OSError

    monkeypatch.setattr(versions.os, "fsync", fail)
    with pytest.raises(OSError):
        versions.save(tmp_path, "next", song)
    assert versions.read(tmp_path) == {"first": original}
    assert len(list(tmp_path.iterdir())) == 1


@pytest.mark.parametrize("shape", [(2048,), (2048, 2)])
@pytest.mark.parametrize("mix", [0.0, 0.38, 1.0])
def test_owned(shape, mix):
    rng = np.random.default_rng(18)
    dry, wet = rng.normal(size=(2, *shape))
    wet = wet.copy()
    before = dry.copy()
    expected = dry * (1 - mix) + wet * mix
    result = _mix_owned(dry, wet, mix)
    np.testing.assert_array_equal(result, expected)
    np.testing.assert_array_equal(dry, before)
    assert result is wet


def test_comp(tmp_path):
    from synthlab.studio import clips, takecomp

    sr = 44100
    a = np.zeros(sr)
    b = np.ones((sr, 2)) * 0.5
    result = takecomp.splice(a, b, sr, 0.2, 0.8)
    assert not result[:8821].any() and not result[35279:].any()
    assert (result[10000:34000] == 0.5).all()
    assert not a.any() and (b == 0.5).all()
    clips.save_clip(tmp_path, "A", a, sr)
    clips.save_clip(tmp_path, "B", b, sr)
    form = dict(base="A", donor="B", start=".2", end=".8")
    first = takecomp.combine(tmp_path, form)
    assert first != takecomp.combine(tmp_path, form)
    assert not clips.load_clip(tmp_path, "A")[0].any()
    with pytest.raises(versions.SongError):
        takecomp.combine(tmp_path, dict(form, end="nan"))


def test_pressure_budget():
    from synthlab.studio.render import _pressure_budget

    mb = 1 << 20
    assert _pressure_budget(1024 * mb, 500 * mb, 1024 * mb) == 768 * mb
    assert _pressure_budget(768 * mb, 0, 1024 * mb) == 768 * mb
    assert _pressure_budget(768 * mb, 2000 * mb, 1024 * mb) == 896 * mb
    assert _pressure_budget(128 * mb, 400 * mb, 128 * mb) == 128 * mb


def test_rolling_history(tmp_path):
    from types import SimpleNamespace

    state = SimpleNamespace(data_dir=tmp_path)
    for i in range(12):
        versions.checkpoint(state, {"tracks": [{"id": str(i)}]}, force=True)
    versions.checkpoint(state, {"tracks": [{"id": "ignored"}]})
    assert [s["tracks"][0]["id"] for s in versions.library(tmp_path).values()] == list(
        map(str, range(2, 12))
    )


def test_band_overlap():
    from synthlab.studio.mixguide import SR, measure, overlaps

    t = np.arange(SR) / SR
    a = measure(np.sin(2 * np.pi * 100 * t))
    b = measure(np.sin(2 * np.pi * 2000 * t))
    assert not overlaps([("a", a), ("b", b)])
    assert "35–150" in overlaps([("a", a), ("b", a)])[0]
    assert not overlaps([("a", a), ("silent", a * 0)])


def test_section_seed():
    from synthlab.studio.gen import build

    source = build.start("trance", 1).song
    section = max(source["sections"], key=lambda s: len(s["cells"]))
    a, b = deepcopy(source), deepcopy(source)
    for song in (a, b):
        versions.regenerate(song, section["id"], 873)

    def parts(song):
        target = next(s for s in song["sections"] if s["id"] == section["id"])
        return {
            tid: song["patterns"][p].get("cells") for tid, p in target["cells"].items()
        }

    assert parts(a) == parts(b) and parts(a) != parts(source)
    for old, new in zip(source["sections"], a["sections"], strict=True):
        if old != section:
            assert old == new
            for pid in old["cells"].values():
                assert source["patterns"][pid] == a["patterns"][pid]
