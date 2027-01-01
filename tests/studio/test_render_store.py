"""The song's renders on disk (`studio/renderstore.py`): what a restart reads
back is what was rendered, and nothing outlives the code or the samples that
made it."""

from __future__ import annotations

import numpy as np

from synthlab.studio import renderstore
from synthlab.studio.render import SectionAudio, StemCache
from synthlab.studio.renderstore import RenderStore


def audio(seed=0, n=400):
    return np.random.default_rng(seed).standard_normal((n, 2)).astype(np.float32)


def fresh(root):
    return StemCache(store=RenderStore(root))


def test_a_section_comes_back_sample_for_sample(tmp_path):
    a = fresh(tmp_path)
    made = SectionAudio(base=audio(1), tail=audio(2, 90), levels={"synth": (0.5, 0.1)})
    a.put("master-section:abc", made)
    a.store.settle()
    got = fresh(tmp_path).get("master-section:abc")
    np.testing.assert_array_equal(got.base, made.base)
    np.testing.assert_array_equal(got.tail, made.tail)
    assert {k: tuple(v) for k, v in got.levels.items()} == made.levels


def test_the_loops_own_stems_are_never_written(tmp_path):
    a = fresh(tmp_path)
    a.put("synth:abc", audio())
    a.store.settle()
    assert fresh(tmp_path).get("synth:abc") is None


def test_another_engine_finds_nothing_and_its_folder_goes(tmp_path, monkeypatch):
    a = fresh(tmp_path)
    a.put("cycle-abc", audio())
    a.store.settle()
    was = a.store.dir
    monkeypatch.setattr(renderstore, "engine", lambda: "another")
    b = fresh(tmp_path)
    assert b.get("cycle-abc") is None
    b.put("cycle-new", audio())  # its first write sweeps the others out
    b.store.settle()
    assert not was.exists()


def test_a_broken_file_is_a_miss(tmp_path):
    a = fresh(tmp_path)
    a.put("cycle-abc", audio())
    a.store.settle()
    files = [f for f in a.store.dir.iterdir() if f.is_file()]
    assert files
    for f in files:
        f.write_bytes(b"not audio")
    assert fresh(tmp_path).get("cycle-abc") is None


def test_clear_empties_the_disk_too(tmp_path):
    a = fresh(tmp_path)
    a.put("cycle-abc", audio())
    a.store.settle()
    a.store.clear()
    a.store.settle()
    assert fresh(tmp_path).get("cycle-abc") is None


def test_nothing_is_written_to_a_nearly_full_disk(tmp_path, monkeypatch):
    monkeypatch.setattr(renderstore, "MIN_FREE", 1 << 60)
    a = fresh(tmp_path)
    a.put("cycle-abc", audio())
    a.store.settle()
    assert fresh(tmp_path).get("cycle-abc") is None


def test_the_folder_is_listed_once_until_it_is_full(tmp_path, monkeypatch):
    a = fresh(tmp_path)
    a.put("cycle-0", audio())
    a.store.settle()
    size = next(a.store.dir.glob("*.npz")).stat().st_size
    listed = []
    real = type(a.store.dir).glob
    monkeypatch.setattr(
        type(a.store.dir), "glob", lambda p, x: listed.append(x) or real(p, x)
    )
    for i in range(1, 5):
        a.put(f"cycle-{i}", audio(i))
    a.store.settle()
    assert listed == []
    a.store.max_bytes = 3 * size  # over it: listed, and the oldest go
    a.put("cycle-5", audio(5))
    a.store.settle()
    assert listed == ["*.npz"]
    assert len(list(real(a.store.dir, "*.npz"))) == 3
    assert fresh(tmp_path).get("cycle-5") is not None
