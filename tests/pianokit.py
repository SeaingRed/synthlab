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


# the key-up noises: Salamander's group (volume, velocity tracking, decay
# while held), a region a key for the stand-in's keys
HAMMER = """master_label=HammerNoise
group=3

<group>
group_label=rel
amp_veltrack=82
volume=-37
rt_decay=2

<region> region_label=01 key=21 sample=rel1.$EXT
<region> region_label=02 key=22 sample=rel2.$EXT
""" + "".join(
    f"<region> region_label={k - 20:02d} key={k} sample=rel{k - 20}.$EXT\n"
    for k in range(58, 63)
)
# the string resonance: soft (S, to 44) and loud (L, from 45), A0 and C4's
# zones; and the quiet third set, which the studio leaves out
STR_RES = """master_label=Release string resonances
group=4

<group> group_label=harmL volume=-4 amp_veltrack=94 rt_decay=6 lovel=45
<region> region_label=01 lokey=21 hikey=22 pitch_keycenter=21 sample=harmLA0.$EXT
<region> region_label=14 lokey=58 hikey=62 pitch_keycenter=60 sample=harmLC4.$EXT
//--------------------------------------
<group> group_label=harmS amp_veltrack=95 rt_decay=7 hivel=44
<region> region_label=01 lokey=21 hikey=22 pitch_keycenter=21 sample=harmSA0.$EXT
<region> region_label=14 lokey=58 hikey=62 pitch_keycenter=60 sample=harmSC4.$EXT
//========================
<group> group_label=harmV3 amp_veltrack=96 rt_decay=2 group=5
<region> region_label=01 lokey=21 hikey=22 pitch_keycenter=21 sample=harmV3A0.$EXT
"""
REL_HZ = 3000.0  # a key-up noise: a 0.2 s burst of this sine at full scale
HARM_S, HARM_L = 0.25, 0.5  # a resonance: its root's octave, 1 s, this loud
PEDAL_HZ = {"D1": 200.0, "D2": 250.0, "U1": 400.0, "U2": 500.0}  # 0.3 s, full scale


def make_extras(root: Path) -> Path:
    """The extras' files under a stand-in piano: the retuned tuning, the
    key-up noises and the string resonance (as Salamander lays them out)."""
    import soundfile as sf

    data = root / "Data"
    (data / "tune_ret.txt").write_text(TUNE_RET, encoding="utf-8")
    (data / "hammer.txt").write_text(HAMMER, encoding="utf-8")
    (data / "str_res.txt").write_text(STR_RES, encoding="utf-8")
    sr = 48000
    t = np.arange(int(0.2 * sr)) / sr
    burst = np.sin(2 * np.pi * REL_HZ * t) * np.exp(-t * 10)
    for k in (21, 22, *range(58, 63)):
        x = np.column_stack([burst, burst])
        sf.write(str(root / "Samples" / f"rel{k - 20}.flac"), x, sr, subtype="PCM_24")
    for k, hz_ in PEDAL_HZ.items():  # the pedal: down and up, two takes each
        t = np.arange(int(0.3 * sr)) / sr
        x = np.sin(2 * np.pi * hz_ * t) * np.exp(-t * 8)
        sf.write(str(root / "Samples" / f"pedal{k}.flac"), np.column_stack([x, x]), sr)
    t = np.arange(sr) / sr
    for name, key in (("A0", 21), ("C4", 60)):
        tone = np.sin(2 * np.pi * 2 * hz(key) * t) * np.exp(-t * 3)
        for kind, level in (("S", HARM_S), ("L", HARM_L), ("V3", 0.01)):
            x = level * np.column_stack([tone, tone])
            path = root / "Samples" / f"harm{kind}{name}.flac"
            sf.write(str(path), x, sr, subtype="PCM_24")
    return root
