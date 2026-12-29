"""The Evolve pad (routes/patch.py `evolve`): the live sound at a place
between the one at the centre and the four in the corners."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from synthlab.params import blend, pad_weights
from synthlab.studio.app import create_app
from synthlab.synth import Patch

ED = {"HX-Request": "true", "HX-Current-URL": "http://testserver/view/editor"}
PLACES = [(0, 0), (-1, 1), (1, 1), (-1, -1), (1, -1), (0.3, -0.7), (0, 0.5), (1, 0)]


@pytest.fixture
def c(tmp_path):
    client = TestClient(create_app(data_dir=tmp_path))
    client.s = client.app.state.svc.state
    client.post("/fragment/evolve/open", headers=ED)
    return client


def move(c, x, y, **more):
    at = {"x": str(x), "y": str(y), **more}
    r = c.post("/fragment/evolve/move", data=at, headers=ED)
    assert r.status_code == 200
    return r


def test_the_weights_share_one_sound():
    for x, y in PLACES:
        w = pad_weights(x, y)
        assert sum(w) == pytest.approx(1) and min(w) >= 0
    for i, at in enumerate(PLACES[:5]):
        assert pad_weights(*at)[i] == 1


def test_a_blend_at_a_corner_is_that_sound_and_between_glides():
    a, b = Patch(name="a", cutoff=100.0), Patch(name="b", cutoff=400.0, osc1="square")
    assert blend([a, b], [1, 0]) is a
    mid = blend([a, b], [0.4, 0.6])
    assert mid.osc1 == "square"
    assert mid.cutoff == pytest.approx(100 * 4**0.6)  # a log field: by ratio


def test_the_browser_weighs_as_the_server_does():
    if not (node := shutil.which("node")):
        pytest.skip("needs node")
    js = Path("synthlab/studio/static/evolvepad.js").read_text(encoding="utf-8")
    ends = [1, 100.0, 200.0, 400.0, 800.0, 50.0]
    js += f"""
const P = globalThis.synthlab.evolvePad;
console.log(JSON.stringify({json.dumps(PLACES)}.map(([x, y]) => {{
  const w = P.weights(x, y); return [w, P.mix({json.dumps(ends)}, w)]; }})));"""
    out = subprocess.run(
        [node, "-"],
        input=js,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
        timeout=30,
    )
    sounds = [Patch(cutoff=v) for v in ends[1:]]
    for (w, cut), at in zip(json.loads(out.stdout), PLACES, strict=True):
        assert w == pytest.approx(pad_weights(*at))
        assert cut == pytest.approx(blend(sounds, pad_weights(*at)).cutoff)


def test_the_puck_is_the_sound_and_the_centre_gives_it_back(c):
    home, corner = c.s.patch, c.s.evolve["corners"][1]
    r = move(c, 1, 1)
    assert c.s.patch.to_json() | {"name": ""} == corner.to_json() | {"name": ""}
    assert c.s.patch.name == home.name
    assert "hx-swap-oob" in r.text  # the rows it moved
    move(c, 0, 0)
    assert c.s.patch == home


def test_a_drag_is_one_undo_step(c):
    home = c.s.patch
    for x in (0.2, 0.6, 1):
        move(c, x, 1)
    c.post("/fragment/undo", headers=ED)
    assert c.s.patch == home


def test_a_slow_drag_is_one_step_and_the_next_drag_another(c):
    c.s.UNDO_COALESCE_S = 0
    home = c.s.patch
    move(c, 0.2, 1)
    move(c, 1, 1, more="1")
    first = c.s.patch
    move(c, -1, 0)
    c.post("/fragment/undo", headers=ED)
    assert c.s.patch == first
    c.post("/fragment/undo", headers=ED)
    assert c.s.patch == home


def test_an_edit_is_the_new_centre(c):
    corners = list(c.s.evolve["corners"])
    move(c, 0.5, 0.5)
    c.post("/fragment/chaos", headers=ED)
    edited = c.s.patch
    move(c, 0, 0)
    assert c.s.patch == edited
    assert c.s.evolve["corners"] == corners


def test_new_keeps_the_place_and_a_chosen_corner(c):
    c.post("/fragment/ab/slot_a", headers=ED)
    r = c.post("/fragment/evolve/corner", data={"i": "2", "kind": "a"}, headers=ED)
    assert r.status_code == 200 and c.s.evolve["corners"][2] == c.s.slot_a
    move(c, 0.5, 0.2)
    here = c.s.patch
    was = c.s.evolve["corners"][0]
    c.post("/fragment/evolve/new", data={"wildness": "wild"}, headers=ED)
    pad = c.s.evolve
    assert pad["base"] == here and (pad["x"], pad["y"]) == (0, 0)
    assert pad["corners"][0] != was and pad["corners"][2] == c.s.slot_a


@pytest.mark.parametrize("x", ["nan", "inf", "", "a"])
def test_a_bad_place_is_refused(c, x):
    r = c.post("/fragment/evolve/move", data={"x": x, "y": "0"}, headers=ED)
    assert r.status_code == 422
