"""A small grand piano for the tests (tests/test_piano.py, test_piano_live.py):
Salamander's file layout (`Data/region.txt`, `Data/notes.txt`,
`Samples/<note>v<layer>.flac` at 48 kHz), two sampled notes (A0, C4) and
three layers of decaying sines, each after `LEAD` s of silence."""

from __future__ import annotations

from pathlib import Path

import numpy as np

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
SECONDS = 1.5


def hz(key: float) -> float:
    return 440.0 * 2 ** ((key - 69) / 12)


# every key: A0 sampled up to B3, C4 from there (a phrase anywhere sounds)
WIDE = """<region> lokey=0 hikey=59 pitch_keycenter=21 sample=A0$VEL.$EXT
<region> lokey=60 hikey=127 pitch_keycenter=60 sample=C4$VEL.$EXT
"""


# the extras (`extras=True`): the retuned tuning, a cents a region (A0, C4)
TUNE_RET = """// Retuned
#define $TUNE01 30
#define $TUNE02 -20
"""
RETUNED = {21: 30.0, 60: -20.0}  # key centre -> cents


def make_piano(root: Path, wide: bool = False, extras: bool = False) -> Path:
    """The stand-in piano under `root`; `wide`: its two notes span every
    key, so a phrase in any register sounds; `extras`: the extras'
    files too (`make_extras`)."""
    import soundfile as sf

    (root / "Data").mkdir(parents=True)
    (root / "Samples").mkdir()
    (root / "Data" / "region.txt").write_text(
        WIDE if wide else REGION, encoding="utf-8"
    )
    (root / "Data" / "notes.txt").write_text(NOTES, encoding="utf-8")
    sr = 48000
    for name, key in (("A0", 21), ("C4", 60)):
        t = np.arange(int(SECONDS * sr)) / sr
        tone = np.sin(2 * np.pi * hz(key) * t) * np.exp(-t * 2)
        for layer, level in LEVEL.items():
            x = np.concatenate([np.zeros(int(LEAD * sr)), level * tone])
            path = root / "Samples" / f"{name}v{layer}.flac"
            sf.write(str(path), np.column_stack([x, x]), sr, subtype="PCM_24")
    if extras:
        make_extras(root)
    return root


def make_extras(root: Path) -> Path:
    """The extras' files under a stand-in piano: the retuned tuning."""
    (root / "Data" / "tune_ret.txt").write_text(TUNE_RET, encoding="utf-8")
    return root
