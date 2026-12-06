"""The grand piano in the engine (synthlab/kits/piano.py; the sampler's
`sampler_instrument`; docs/engine.md, "The grand piano").

A small piano stands in for Salamander: the same file layout (`Data/
region.txt`, `Data/notes.txt`, `Samples/<note>v<layer>.flac` at 48 kHz),
two sampled notes and three layers of sines. What this cannot hold: how
the real piano sounds (nobody has listened)."""

from __future__ import annotations

import math

import numpy as np
import pytest

from synthlab import sampler
from synthlab.core import SR
from synthlab.kits import fetch, piano

sf = pytest.importorskip("soundfile")

REGION = """group_label=$VEL

//Notes
<region> region_label=01 lokey=21 hikey=22 pitch_keycenter=21 sample=A0$VEL.$EXT
<region> region_label=02 lokey=58 hikey=62 pitch_keycenter=60 sample=C4$VEL.$EXT
"""
NOTES = """master_label=Notes

<group> #include "Data/vel_01.txt" lovel=1 hivel=40 #include "Data/region.txt"
<group> #include "Data/vel_02.txt" lovel=41 hivel=90 #include "Data/region.txt"
<group> #include "Data/vel_03.txt" lovel=91 hivel=127 #include "Data/region.txt"
"""
LEVEL = {1: 0.1, 2: 0.4, 3: 0.8}
LEAD = 0.010  # s of silence before each "hammer"


def _hz(key: int) -> float:
    return 440.0 * 2 ** ((key - 69) / 12)


@pytest.fixture
def grand(tmp_path, monkeypatch):
    root = tmp_path / "piano"
    (root / "Data").mkdir(parents=True)
    (root / "Samples").mkdir()
    (root / "Data" / "region.txt").write_text(REGION, encoding="utf-8")
    (root / "Data" / "notes.txt").write_text(NOTES, encoding="utf-8")
    sr = 48000
    for name, key in (("A0", 21), ("C4", 60)):
        t = np.arange(int(1.5 * sr)) / sr
        tone = np.sin(2 * np.pi * _hz(key) * t) * np.exp(-t * 2)
        for layer, level in LEVEL.items():
            x = np.concatenate([np.zeros(int(LEAD * sr)), level * tone])
            path = root / "Samples" / f"{name}v{layer}.flac"
            sf.write(str(path), np.column_stack([x, x]), sr, subtype="PCM_24")
    monkeypatch.setenv(fetch.PIANO_ENV, str(root))
    monkeypatch.setattr(piano, "ready", lambda instrument="salamander": True)
    piano.forget()
    yield root
    piano.forget()


def _f0(y: np.ndarray) -> float:
    x = y[:, 0] if y.ndim == 2 else y
    x = x[: SR // 2]
    spec = np.abs(np.fft.rfft(x * np.hanning(len(x)), 1 << 20))
    return float(np.argmax(spec)) * SR / (1 << 20)


def test_the_map_is_read_from_the_kits_own_files(grand):
    m = piano.read_map(grand)
    got = [(r.lo, r.hi, r.root, r.name) for r in m.regions]
    assert got == [(21, 22, 21, "A0"), (58, 62, 60, "C4")]
    assert m.layers == [(1, 40), (41, 90), (91, 127)]


def test_adjacent_layers_crossfade_from_centre_to_centre(grand):
    zones = piano.zones("salamander")
    assert len(zones) == 6
    c4 = [z for z in zones if z.root == 60]
    centres = [20, 65, 109]  # each layer's range, its middle (rounded half up)
    assert [(z.vlo, z.vhi) for z in c4] == [(0, 65), (20, 109), (65, 127)]
    on = sampler.pick_zones(zones, 60, centres[1], 0)
    assert len(on) == 1 and zones[on[0][0]].sample == "piano/C4v2"
    mid = sampler.pick_zones(zones, 60, 87, 0)  # between layers 2 and 3
    assert {zones[i].sample for i, _ in mid} == {"piano/C4v2", "piano/C4v3"}
    assert sum(w * w for _, w in mid) == pytest.approx(1.0)  # equal power


def test_a_file_is_resampled_and_starts_2ms_before_its_hammer(grand):
    x = sampler.get("piano/C4v3")
    assert x.dtype == np.float32 and x.shape[1] == 2
    assert len(x) == pytest.approx((1.5 + LEAD - (LEAD - 0.002)) * SR, abs=SR * 0.002)
    lead = np.argmax(np.abs(x[:, 0]) > 0.01 * np.abs(x).max()) / SR
    assert lead == pytest.approx(0.002, abs=0.0005)
    assert sampler.get("piano/../secret") is None  # only note files
    assert sampler.get("piano/C9v1") is None  # a note the piano lacks


def _patch(**kw):
    from synthlab.synth import Patch

    return Patch(osc1="sampler", sampler_instrument="salamander", **kw)


def test_a_key_plays_its_nearest_note_at_its_own_pitch(grand):
    for key in (58, 60, 62, 22):
        st = sampler.Settings.of(_patch(), 1.0)
        y = sampler.render(_hz(key), SR, SR, st)
        assert y.shape == (SR, 2)
        cents = 1200 * math.log2(_f0(y) / _hz(key))
        assert abs(cents) < 3, (key, cents)


def test_softer_is_a_softer_layer_and_sqrt_velocity_on_top(grand):
    def peak(v):
        st = sampler.Settings.of(_patch(), v)
        return float(np.abs(sampler.render(_hz(60), SR // 2, SR, st)).max())

    # at layer 3's centre (109): layer 3 alone, x v^-0.5 (the synth then x v)
    v = 109 / 127
    assert peak(v) == pytest.approx(LEVEL[3] / math.sqrt(v), rel=0.02)
    v = 20 / 127
    assert peak(v) == pytest.approx(LEVEL[1] / math.sqrt(v), rel=0.02)


def test_a_missing_piano_is_refused_never_silence(tmp_path, monkeypatch):
    monkeypatch.setenv(fetch.PIANO_ENV, str(tmp_path / "none"))
    piano.forget()
    st = sampler.Settings.of(_patch(), 1.0)
    with pytest.raises(fetch.KitError, match="not downloaded"):
        sampler.render(_hz(60), 100, SR, st)
    piano.forget()


def test_a_patch_without_the_instrument_never_reaches_it(grand, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("reached the piano")

    monkeypatch.setattr(piano, "zones", boom)
    from synthlab.synth import Patch

    st = sampler.Settings.of(Patch(osc1="sampler"), 1.0)
    sampler.render(_hz(60), 100, SR, st)
