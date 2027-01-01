"""A saved sound keeps the keys settings it was saved with (Room, strum,
human, velocity, hold, what each key plays): the save form's `keys`, held to
`schema.SOUND_KEYS`, kept in the preset's meta and handed back on Use."""

import json

import pytest
from fastapi.testclient import TestClient

from synthlab.studio.app import create_app

KEYS = {
    "room": 0.4,
    "strum": 25,
    "human": 0.1,
    "vel": 0.7,
    "hold": False,
    "plays": "triad",
    "voicing": "inv1",
    "guitar": "",
}


@pytest.fixture
def client(tmp_path):
    return TestClient(create_app(data_dir=tmp_path))


def _save(client, name, keys=None, **form):
    data = {"name": name, **form}
    if keys is not None:
        data["keys"] = keys if isinstance(keys, str) else json.dumps(keys)
    assert client.post("/fragment/preset/save", data=data).status_code == 200


def _loaded(client, name, how=""):
    r = client.post("/fragment/preset/load", data={"name": name, "as": how})
    assert r.status_code == 200
    return json.loads(r.headers["HX-Trigger"]).get("sound-keys")


@pytest.mark.parametrize("layers", [{}, {"include_layers": "on"}])
def test_saved_with_the_sound_and_handed_back(client, layers):
    _save(client, "Mine", KEYS, **layers)
    assert _loaded(client, "Mine") == KEYS
    # a star and a rename keep them; saving over it writes them afresh
    client.app.state.studio.toggle_star("Mine")
    client.post("/fragment/preset/rename", data={"name": "Mine", "new": "Ours"})
    assert _loaded(client, "Ours") == KEYS
    _save(client, "Ours", KEYS | {"room": 0.0})
    assert _loaded(client, "Ours")["room"] == 0.0


def test_a_sound_without_them_leaves_the_keys_alone(client):
    _save(client, "Plain")
    assert _loaded(client, "Plain") is None
    for bad in ("nope", "[1]", "[" * 5000):
        _save(client, "Bad", bad)
        assert _loaded(client, "Bad") is None


def test_added_as_a_layer_it_leaves_the_keys_alone(client):
    _save(client, "Mine", KEYS)
    assert _loaded(client, "Mine", "add") is None


def test_hostile_values_are_held_to_the_schema(client):
    _save(client, "Odd", {"room": 9, "strum": "x", "human": -4, "plays": "y" * 99})
    got = _loaded(client, "Odd")
    assert got["room"] == 1.0 and got["strum"] == 0 and got["human"] == 0.0
    assert len(got["plays"]) == 24
