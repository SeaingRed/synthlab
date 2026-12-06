"""The grand piano's download (synthlab/kits/fetch.py `PIANO`, its committed
manifest salamander.json; docs/engine.md, "The grand piano"): fetched on
request like the drum kit, into its own folder, which its own variable
overrides, never the kit's."""

from __future__ import annotations

import re

from synthlab.kits import fetch


def test_the_piano_is_pinned_to_a_commit_over_https():
    assert fetch.PIANO.base_url.startswith(
        "https://raw.githubusercontent.com/sfzinstruments/"
    )
    assert "/3382bf9496bba2486f5ab0de55a264d1dfc38404/" in fetch.PIANO.base_url


def test_its_manifest_holds_every_note_layer_and_the_map():
    files = {e["path"]: e for e in fetch.manifest(fetch.PIANO)}
    notes = [p for p in files if re.fullmatch(r"Samples/[A-G]#?\d+v\d+\.flac", p)]
    assert len(notes) == 480  # 30 notes x 16 layers
    for need in ("LICENSE", "README.md", "Data/notes.txt", "Data/region.txt"):
        assert need in files
    assert all(len(e["sha256"]) == 64 and e["size"] > 0 for e in files.values())
    assert 700e6 < sum(e["size"] for e in files.values()) < 760e6


def test_it_has_its_own_folder_and_variable(monkeypatch, tmp_path):
    monkeypatch.delenv(fetch.KIT_ENV, raising=False)
    monkeypatch.delenv(fetch.PIANO_ENV, raising=False)
    assert fetch.kit_dir(fetch.PIANO).name == "salamander-grand"
    monkeypatch.setenv(fetch.KIT_ENV, str(tmp_path / "drums"))
    # the drum kit's variable is the drum kit's alone
    assert fetch.kit_dir(fetch.PIANO) != tmp_path / "drums"
    monkeypatch.setenv(fetch.PIANO_ENV, str(tmp_path / "piano"))
    assert fetch.kit_dir(fetch.PIANO) == tmp_path / "piano"
    assert fetch.kit_dir(fetch.NAKED) == tmp_path / "drums"


def test_availability_says_what_is_left(monkeypatch, tmp_path):
    monkeypatch.setenv(fetch.PIANO_ENV, str(tmp_path))
    a = fetch.availability(fetch.PIANO)
    assert not a["ready"] and a["megabytes"] > 700
    assert "Salamander Grand Piano" in a["reason"]


# --- the extras: release, resonance and pedal samples, the retuned tuning ---


def test_the_extras_are_a_second_manifest_in_the_pianos_folder(monkeypatch, tmp_path):
    x = fetch.PIANO_EXTRAS
    assert x.base_url == fetch.PIANO.base_url and x.env == fetch.PIANO_ENV
    monkeypatch.setenv(fetch.PIANO_ENV, str(tmp_path / "piano"))
    assert fetch.kit_dir(x) == fetch.kit_dir(fetch.PIANO)


def test_the_extras_hold_the_release_resonance_pedal_samples_and_their_data():
    files = {e["path"]: e for e in fetch.manifest(fetch.PIANO_EXTRAS)}
    rel = [p for p in files if re.fullmatch(r"Samples/rel\d+\.flac", p)]
    harm = [p for p in files if re.fullmatch(r"Samples/harm[SL][A-G]#?\d\.flac", p)]
    pedal = [p for p in files if re.fullmatch(r"Samples/pedal[DU][12]\.flac", p)]
    assert len(rel) == 88 and len(pedal) == 4
    assert len(harm) == 2 * 23  # harmV3, a -58 dB peak, is left out
    for need in ("Data/hammer.txt", "Data/str_res.txt", "Data/pedal.txt"):
        assert need in files
    assert "Data/tune_ret.txt" in files
    assert len(files) == 88 + 46 + 4 + 4
    assert all(len(e["sha256"]) == 64 and e["size"] > 0 for e in files.values())
    assert 10e6 < sum(e["size"] for e in files.values()) < 30e6
    # nothing the piano itself already fetches
    assert not set(files) & {e["path"] for e in fetch.manifest(fetch.PIANO)}
