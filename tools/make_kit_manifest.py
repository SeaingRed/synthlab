"""Write a kit's manifest from a checkout of it.

The drums (synthlab/kits/naked_drums.json):

    git clone https://github.com/sfzinstruments/WilkinsonAudio.NakedDrums <dir>
    git -C <dir> checkout 407732a548606ac715ad8f3fbac63d9f4df77c0d
    uv run python tools/make_kit_manifest.py <dir>

The grand piano (synthlab/kits/salamander.json):

    git clone https://github.com/sfzinstruments/SalamanderGrandPiano <dir>
    git -C <dir> checkout 3382bf9496bba2486f5ab0de55a264d1dfc38404
    uv run python tools/make_kit_manifest.py <dir> --piano

and its extras (synthlab/kits/salamander_extras.json), from the same checkout:

    uv run python tools/make_kit_manifest.py <dir> --piano-extras

The manifest is text (path, size, SHA-256 of each file the studio needs);
no audio enters the repo. `synthlab.kits.fetch` downloads against it.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

from synthlab.kits.fetch import NAKED, PIANO, PIANO_EXTRAS

COMMIT = "407732a548606ac715ad8f3fbac63d9f4df77c0d"
ROOT = "Wilkinson Audio/Naked Drums"
OUT = Path(__file__).resolve().parents[1] / "synthlab" / "kits" / NAKED.manifest


def wanted(root: Path) -> list[str]:
    paths = {"LICENSE", "README.md"}
    for p in (root / ROOT / "Data").rglob("*"):
        if p.is_file():
            paths.add(p.relative_to(root).as_posix())
    for name in ("Naked Drums GM keymap.txt", "Naked Drums GM.sfz"):
        paths.add(f"{ROOT}/User/{name}")
    for p in (root / ROOT / "Samples").glob("*.flac"):
        paths.add(p.relative_to(root).as_posix())
    return sorted(paths)


def piano_wanted(root: Path) -> list[str]:
    """The 480 note samples ("A0v1.flac".."C8v16.flac") and the map's two
    data files: no release, resonance or pedal samples."""
    paths = {"LICENSE", "README.md", "Data/notes.txt", "Data/region.txt"}
    for p in (root / "Samples").glob("*.flac"):
        if re.fullmatch(r"[A-G]#?\d+v\d+\.flac", p.name):
            paths.add(p.relative_to(root).as_posix())
    return sorted(paths)


def piano_extras(root: Path) -> list[str]:
    """The release noises (rel1..rel88), the string resonance (harmS and
    harmL, 23 each: the quiet harmV3 set, a -58 dB peak, is left out), the
    pedal (pedalD1/2, pedalU1/2) and the data files that place them, with
    the retuned tuning."""
    paths = {f"Data/{n}" for n in ("hammer.txt", "str_res.txt", "pedal.txt")}
    paths.add("Data/tune_ret.txt")
    extra = r"(rel\d+|harm[SL][A-G]#?\d|pedal[DU][12])\.flac"
    for p in (root / "Samples").glob("*.flac"):
        if re.fullmatch(extra, p.name):
            paths.add(p.relative_to(root).as_posix())
    return sorted(paths)


PIANO_COMMIT = "3382bf9496bba2486f5ab0de55a264d1dfc38404"
PIANO_CREDIT = "Salamander Grand Piano V3 by Alexander Holm, CC-BY 3.0"


def entry(root: Path, rel: str) -> dict:
    data = (root / rel).read_bytes()
    return {"path": rel, "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def main(argv: list[str]) -> int:
    piano = "--piano" in argv
    extras = "--piano-extras" in argv
    args = [a for a in argv[1:] if a not in ("--piano", "--piano-extras")]
    if len(args) != 1:
        print(__doc__)
        return 2
    root = Path(args[0])
    if extras:
        files = [entry(root, rel) for rel in piano_extras(root)]
        doc = {
            "commit": PIANO_COMMIT,
            "base_url": PIANO_EXTRAS.base_url,
            "license": "CC-BY-3.0",
            "credit": PIANO_CREDIT,
            "files": files,
        }
        out = OUT.parent / PIANO_EXTRAS.manifest
    elif piano:
        files = [entry(root, rel) for rel in piano_wanted(root)]
        doc = {
            "commit": PIANO_COMMIT,
            "base_url": PIANO.base_url,
            "license": "CC-BY-3.0",
            "credit": PIANO_CREDIT,
            "files": files,
        }
        out = OUT.parent / PIANO.manifest
    else:
        files = [entry(root, rel) for rel in wanted(root)]
        doc = {
            "commit": COMMIT,
            "base_url": NAKED.base_url,
            "license": "CC-BY-4.0",
            "credit": "Naked Drums by Wilkinson Audio, CC-BY 4.0",
            "files": files,
        }
        out = OUT
    out.write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
    total = sum(f["size"] for f in files)
    print(f"{len(files)} files, {total / 1e6:.0f} MB -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
