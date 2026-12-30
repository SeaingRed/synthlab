"""What every sound is, for finding one (studio/soundfind.py): each shipped
sound has a type, known genres and one trait a row; the search table and the
match route answer. Whether a pair sounds good together is the owner's ear."""

from __future__ import annotations

from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from synthlab.studio import soundfind, sounds
from synthlab.studio.app import create_app
from synthlab.studio.library import genre_bank, get_library
from synthlab.studio.recipes import GENRES
from synthlab.synth import Patch


def test_every_shipped_sound_has_its_facts():
    facts = soundfind.facts()
    assert sounds.shipped_keys() <= set(facts)
    for f in facts.values():
        assert f.type in soundfind.TYPES, f.key
        for row, traits in soundfind.TRAITS:
            if row != "body":  # wide goes with clean or gritty
                assert sum(t in f.traits for t in traits) == 1, (f.key, row)
    assert {f.type for f in facts.values()} == set(soundfind.TYPES)


def test_every_genre_tag_has_a_place_in_the_menu():
    used = (set(GENRES) - {"core"}) | {e["tags"][1] for e in genre_bank().values()}
    assert {soundfind.SAME.get(g, g) for g in used} == set(soundfind.GENRE)
    assert all(n for _, _, _, rows in soundfind.genre_menu() for _, _, n in rows)


@pytest.mark.parametrize(
    ("key", "kind"),
    [
        ("recipes:Marimba", "bells"),
        ("recipes:Harp", "pluck"),
        ("recipes:Synth Choir", "voice"),
        ("recipes:Solo Violin", "band"),
        ("recipes:Fingered Bass Guitar", "guitar"),
        ("recipes:Talking Bass", "bass"),
        ("factory:Acid Alley", "bass"),
        ("instrument:Grand Piano", "keys"),
        ("library:Neurofunk Orbit Bass", "bass"),
    ],
)
def test_a_sound_is_filed_as_what_it_is(key, kind):
    assert soundfind.facts()[key].type == kind


def test_a_bass_is_answered_with_a_band_of_its_own_style():
    me = soundfind.current(get_library("Neurofunk Orbit Bass"))
    assert (me.type, me.genres) == ("bass", ("neurofunk",))
    found = soundfind.match(me)
    assert len(found) == soundfind.SHOWN
    first = [f for f, _ in found[: len(soundfind.PARTNERS["bass"])]]
    assert [f.type for f in first] == list(soundfind.PARTNERS["bass"])
    assert all(f.genres == ("neurofunk",) for f in first[:4])
    like = [f for f, _ in soundfind.match(me, "like")]
    assert all(f.type == "bass" for f in like[:10])
    assert me.name not in {f.name for f in like} | {f.name for f, _ in found}


def test_an_edited_sound_is_measured_as_it_is_now():
    shipped = get_library("Neurofunk Orbit Bass")
    edited = soundfind.current(replace(shipped, attack=0.6))
    assert "slow" in edited.traits and edited.genres == ("neurofunk",)
    assert soundfind.match(soundfind.current(Patch()))  # a sound of no name


def test_the_routes_answer(tmp_path):
    with TestClient(create_app(data_dir=tmp_path / "data")) as c:
        got = c.get("/fragment/dock-index").json()
        assert len(got["packs"]) == len(genre_bank())
        kind, genres, traits = got["sounds"]["library:Neurofunk Orbit Bass"]
        assert kind == "bass" and "drum and bass" in got["genres"][genres[0]]
        assert all(t in got["traits"] for t in traits)
        for how in ("goes", "like", "nonsense"):
            r = c.get("/fragment/dock-match", params={"how": how})
            assert r.status_code == 200 and r.json()["sounds"]
