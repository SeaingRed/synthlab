"""Sound macros and variants (studio docs/sounds-and-breeding.md, "Sound
macros and variants"): a sound's own four knobs, centred on the sound —
each target at the sound's value at knob 0.5 — reaching Patch fields and
the sound's own rack; variants are named knob positions."""

from __future__ import annotations

import copy
import json
from dataclasses import replace

import pytest

from synthlab.studio import schema
from synthlab.studio.soundmacros import (
    author,
    fx_value,
    patch_value,
    three_point,
    variant_values,
)
from synthlab.studio.state import StudioState, preset_from_json
from synthlab.synth import Patch

# --- the maths and the schema ---------------------------------------------------


def test_three_point_hits_its_points():
    assert three_point(0.0, 0.3, 1.0, 0.0) == 0.0
    assert three_point(0.0, 0.3, 1.0, 0.5) == 0.3
    assert three_point(0.0, 0.3, 1.0, 1.0) == 1.0
    assert three_point(0.0, 0.3, 1.0, 0.25) == pytest.approx(0.15)
    assert three_point(0.0, 0.3, 1.0, 0.75) == pytest.approx(0.65)


def test_a_patch_target_at_the_centre_is_the_sounds_value():
    p = Patch(cutoff=3200.0)
    [m] = author(p, [], [{"name": "Tone", "targets": [("cutoff", 1200.0, 9000.0)]}])
    t = m["targets"][0]
    assert t == {"param": "cutoff", "lo": 1200.0, "at": 3200.0, "hi": 9000.0}
    assert patch_value(t, 0.5) == pytest.approx(3200.0)
    assert patch_value(t, 0.0) == pytest.approx(1200.0)
    assert patch_value(t, 1.0) == pytest.approx(9000.0)
    # the cutoff's log taper: a quarter turn is the geometric middle
    assert patch_value(t, 0.25) == pytest.approx((1200.0 * 3200.0) ** 0.5, rel=1e-3)


def test_an_fx_target_reads_its_unit_and_clamps():
    fx = [{"kind": "reverb", "params": {"mix": 0.2, "decay": 1.6, "size": 0.6}}]
    [m] = author(
        Patch(), fx, [{"name": "Room", "targets": [("fx", 0, "mix", 0.0, 0.6)]}]
    )
    t = m["targets"][0]
    assert (t["fx"], t["kind"], t["name"], t["at"]) == (0, "reverb", "mix", 0.2)
    assert fx_value(t, 1.0) == pytest.approx(0.6)
    assert fx_value(t, 0.25) == pytest.approx(0.1)
    # held to the unit's own range whatever the target says
    assert fx_value({**t, "hi": 7.0}, 1.0) == 1.0


def test_an_fx_target_on_a_param_the_unit_does_not_write_reads_its_default():
    fx = [{"kind": "chorus", "params": {}}]
    [m] = author(
        Patch(), fx, [{"name": "Width", "targets": [("fx", 0, "mix", 0.0, 0.9)]}]
    )
    assert m["targets"][0]["at"] == 0.45  # FX_UNITS["chorus"]'s default mix


@pytest.mark.parametrize(
    "spec",
    [
        [{"name": "Tone", "targets": [("cutoff", 4000.0, 9000.0)]}],  # 3200 outside
        [{"name": "Tone", "targets": [("pitch_bend", -1.0, 1.0)]}],  # not a macro param
        [{"name": "Room", "targets": [("fx", 3, "mix", 0.0, 0.5)]}],  # no unit 3
        [{"name": "Room", "targets": [("fx", 0, "nope", 0.0, 0.5)]}],  # not its param
    ],
)
def test_author_refuses_what_cannot_be_centred_on_the_sound(spec):
    fx = [{"kind": "reverb", "params": {"mix": 0.2}}]
    with pytest.raises(ValueError):
        author(Patch(cutoff=3200.0), fx, spec)


def test_variant_values():
    vs = [{"name": "Dark", "values": [0.1, 0.5, 0.5, 0.5]}]
    assert variant_values(vs, "Dark") == [0.1, 0.5, 0.5, 0.5]
    assert variant_values(vs, "nope") is None
    assert variant_values(vs, "") is None


def test_an_old_session_macro_conforms_unchanged():
    old = {"name": "Open", "value": 0.4, "targets": [{"param": "cutoff", "amt": 1.0}]}
    out = schema.conform([old], schema.nodes().MACROS)[0]
    assert out["targets"] == old["targets"]
    assert "owner" not in out and out["value"] == 0.4  # absent while unset


def test_a_sound_macro_round_trips_the_schema():
    m = {
        "name": "Room",
        "value": 0.5,
        "owner": "sound",
        "slot": 1,
        "sound": "Tine EP",
        "targets": [
            {"param": "cutoff", "lo": 1200.0, "at": 3200.0, "hi": 9000.0},
            {"fx": 0, "kind": "reverb", "name": "mix", "lo": 0.0, "at": 0.2, "hi": 0.6},
        ],
    }
    assert schema.conform([m], schema.nodes().MACROS)[0] == m


def test_hostile_targets_are_dropped_never_trusted():
    m = {
        "name": "X",
        "targets": [
            {"fx": 0, "kind": "nuke", "name": "mix", "lo": 0, "at": 0, "hi": 1},
            {"fx": "0", "kind": "reverb", "name": "mix", "lo": 0, "at": 0, "hi": 1},
            {"param": "cutoff", "lo": float("inf"), "at": 1.0, "hi": 2.0},
            {"param": "pitch_bend", "amt": 1.0},
            "cutoff",
        ],
    }
    assert schema.conform([m], schema.nodes().MACROS)[0]["targets"] == []


def test_a_target_no_unit_has_or_off_its_fields_range_is_never_trusted():
    """A preset or a session is an upload: an FX target naming a parameter
    its unit lacks is dropped, a Patch target's points are held to the
    field's cap (a cutoff of 0 would be log(0) in the taper)."""
    m = {
        "name": "X",
        "targets": [
            {"fx": 0, "kind": "reverb", "name": "bogus", "lo": 0, "at": 0.2, "hi": 1},
            {"fx": 0, "kind": "reverb", "name": "mix", "lo": -5, "at": 0.2, "hi": 9},
            {"param": "cutoff", "lo": 0.0, "at": 3200.0, "hi": 1e300},
        ],
    }
    [fx, cut] = schema.conform([m], schema.nodes().SOUND_MACROS)[0]["targets"]
    assert (fx["name"], fx["lo"], fx["hi"]) == ("mix", 0.0, 1.0)
    assert (cut["lo"], cut["hi"]) == (60.0, 16000.0)
    assert patch_value(cut, 0.0) == 60.0 and patch_value(cut, 1.0) == 16000.0


def test_a_stale_or_hostile_sound_never_500s_a_knob_or_a_save(client):
    s = client.app.state.studio
    s.macros[0]["targets"] = [
        {"fx": 0, "kind": "reverb", "name": "bogus", "lo": 0.0, "at": 0.2, "hi": 1.0}
    ]
    s.macros[1]["targets"] = [
        {"param": "resonance", "amt": 1.0}
    ]  # owner sound, absolute
    assert _turn(client, 0, 0.9).status_code == 200
    assert _turn(client, 1, 0.9).status_code == 200
    r = client.post(
        "/fragment/preset/save",
        data={"name": "Kept", "include_layers": "1"},
        headers=HX,
    )
    assert r.status_code < 500


def test_a_preset_without_macros_conforms_as_before():
    raw = {"patch": Patch().to_json(), "layers": [], "main_fx": [], "curves": {}}
    out = schema.conform(raw, schema.nodes().PRESET_V2)
    assert out["macros"] == [] and out["variants"] == []


def test_a_presets_macros_and_variants_conform():
    raw = {
        "patch": Patch().to_json(),
        "macros": [
            {
                "name": "Tone",
                "targets": [{"param": "cutoff", "lo": 1, "at": 2, "hi": 3}],
            }
        ]
        * 6,
        "variants": [{"name": "Dark", "values": [0.1, 2.0, -1, "x"]}],
    }
    out = schema.conform(raw, schema.nodes().PRESET_V2)
    assert len(out["macros"]) == 4
    # a knob position is 0..1; a bad one is the centre
    assert out["variants"] == [{"name": "Dark", "values": [0.1, 1.0, 0.0, 0.5]}]


# --- loading, clearing, saving ----------------------------------------------------


FX = [{"kind": "reverb", "params": {"decay": 1.6, "mix": 0.2, "size": 0.6}}]
SPEC = [
    {"name": "Tone", "targets": [("cutoff", 1200.0, 9000.0)]},
    {"name": "Room", "targets": [("fx", 0, "mix", 0.0, 0.6)]},
]
VARIANTS = [{"name": "Dark", "values": [0.1, 0.5, 0.5, 0.5]}]


def _sound(name="Tine Test", cutoff=3200.0, spec=SPEC, variants=VARIANTS):
    """A format-2 Sound with macros, as a file or a recipe gives it."""
    p = Patch(name=name, cutoff=cutoff)
    raw = {
        "format": 2,
        "patch": p.to_json(),
        "layers": [],
        "main_fx": FX,
        "curves": {},
        "macros": author(p, FX, spec) if spec else [],
        "variants": variants,
    }
    return preset_from_json(raw)


def _yours(s: StudioState, slot: int = 3) -> None:
    s.macros[slot] = {
        "name": "Mine",
        "value": 0.3,
        "targets": [{"param": "resonance", "amt": 1.0}],
    }


@pytest.fixture
def state(tmp_path) -> StudioState:
    return StudioState(tmp_path)


def test_loading_a_sound_with_macros_sets_them_at_the_centre(state):
    state.load_sound(*_sound(), label="Tine Test")
    tone, room, m2, m3 = state.macros
    assert (tone["name"], tone["owner"], tone["value"]) == ("Tone", "sound", 0.5)
    assert (tone["slot"], tone["sound"]) == (state.active_layer, "Tine Test")
    assert room["targets"][0]["kind"] == "reverb"
    assert not m2["targets"] and not m3["targets"] and m2.get("owner", "") == ""
    assert state.sound_variants == VARIANTS
    # the knobs at rest ARE the sound: loading moved nothing
    assert state.patch.cutoff == 3200.0
    assert state.layers[state.active_layer]["fx"][0]["params"]["mix"] == 0.2


def test_a_sound_keeps_your_macro_in_a_slot_it_does_not_use(state):
    _yours(state, 3)
    state.load_sound(*_sound(), label="Tine Test")
    assert state.macros[3]["name"] == "Mine"


def test_a_sound_without_macros_clears_only_the_sounds(state):
    state.load_sound(*_sound(), label="Tine Test")
    _yours(state, 3)
    state.load_sound(Patch(name="Plain"), None, label="Plain")
    assert [m["targets"] for m in state.macros[:3]] == [[], [], []]
    assert all(m.get("owner", "") == "" for m in state.macros)
    assert state.macros[3]["name"] == "Mine"
    assert state.sound_variants == []


def test_add_as_a_layer_leaves_the_macros_alone(state):
    state.load_sound(*_sound(), label="Tine Test")
    before = [dict(m) for m in state.macros]
    assert state.load_sound_as(
        *_sound("Other", spec=SPEC[:1]), how="add", label="Other"
    )
    assert state.macros == before


def test_before_last_load_brings_the_macros_back(state):
    state.load_sound(*_sound(), label="Tine Test")
    state.load_sound(Patch(name="Plain"), None, label="Plain")
    assert state.swap_prev()
    assert state.macros[0]["name"] == "Tone" and state.sound_variants == VARIANTS
    assert state.swap_prev()  # and twice is a no-op, never a loss
    assert not state.macros[0]["targets"]


def test_save_sound_writes_the_sounds_macros_and_reload_brings_them(state):
    state.load_sound(*_sound(), label="Tine Test")
    path = state.save_preset("Tine Saved", include_layers=True)
    loaded = preset_from_json(json.loads(path.read_text(encoding="utf-8")))
    assert [m["name"] for m in loaded[1]["macros"]] == ["Tone", "Room"]
    assert loaded[1]["variants"] == VARIANTS
    # save-as renamed the sound: its knobs stay live on it
    assert state.macros[0]["sound"] == "Tine Saved"


def test_a_v1_save_carries_no_macros(state):
    state.load_sound(*_sound(), label="Tine Test")
    path = state.save_preset("Flat", include_layers=False)
    assert "macros" not in json.loads(path.read_text(encoding="utf-8"))


def test_save_re_anchors_a_moved_target_so_the_reload_sits_at_the_centre(state):
    state.load_sound(*_sound(), label="Tine Test")
    state.patch = replace(state.patch, cutoff=10000.0)  # past the knob's top
    state.layers[state.active_layer]["fx"][0]["params"]["mix"] = 0.4
    path = state.save_preset("Moved", include_layers=True)
    tone, room = preset_from_json(json.loads(path.read_text(encoding="utf-8")))[1][
        "macros"
    ]
    assert tone["targets"][0] == {
        "param": "cutoff",
        "lo": 1200.0,
        "at": 10000.0,
        "hi": 10000.0,  # widened to hold it
    }
    assert room["targets"][0]["at"] == 0.4


# --- moving a sound macro ----------------------------------------------------------

HX = {"HX-Request": "true", "HX-Current-URL": "http://testserver/view/editor"}


@pytest.fixture
def client(tmp_path):
    from fastapi.testclient import TestClient

    from synthlab.studio.server import create_app

    with TestClient(create_app(data_dir=tmp_path)) as c:
        c.app.state.studio.load_sound(*_sound(), label="Tine Test")
        yield c


def _turn(client, i: int, v: float):
    return client.post(f"/fragment/macro/{i}", data={"value": str(v)}, headers=HX)


def _rack(client) -> list[dict]:
    s = client.app.state.studio
    return s.layers[s.active_layer]["fx"]


def test_a_sound_macro_moves_its_patch_field_from_the_sounds_value(client):
    s = client.app.state.studio
    assert _turn(client, 0, 0.0).status_code == 200
    assert s.patch.cutoff == pytest.approx(1200.0)
    _turn(client, 0, 1.0)
    assert s.patch.cutoff == pytest.approx(9000.0)
    _turn(client, 0, 0.5)
    assert s.patch.cutoff == pytest.approx(3200.0, rel=1e-6)


def test_a_sound_macro_moves_the_racks_unit_and_answers_with_the_rack(client):
    r = _turn(client, 1, 1.0)
    assert _rack(client)[0]["params"]["mix"] == pytest.approx(0.6)
    # the layer's own rack alone, morphed where it stands: never the
    # #fx-rack wrapper (on Synths a grid place whose two racks are modules
    # the workspace moves anywhere) nor the master's rack
    layer = r.text.split('id="fx-scope-layer"')
    assert (
        len(layer) == 2
        and 'hx-swap-oob="outerMorph"' in layer[0][-300:] + layer[1][:200]
    )
    assert 'id="fx-rack"' not in r.text and 'id="fx-scope-master"' not in r.text
    # a Patch-only macro leaves the rack out of the answer
    assert 'id="fx-scope-layer"' not in _turn(client, 0, 0.7).text


def test_renaming_the_loaded_sounds_preset_keeps_its_knobs_live(client):
    s = client.app.state.studio
    client.post(
        "/fragment/preset/save",
        data={"name": "My EP", "include_layers": "1"},
        headers=HX,
    )
    r = client.post(
        "/fragment/preset/rename", data={"name": "My EP", "new": "My EP 2"}, headers=HX
    )
    assert r.status_code == 200 and s.patch.name == "My EP 2"
    assert _turn(client, 0, 0.2).status_code == 200


def test_a_target_whose_unit_moved_is_skipped(client):
    s = client.app.state.studio
    s.layers[s.active_layer]["fx"][:] = [{"kind": "delay", "params": {}}]
    before = [dict(u) for u in _rack(client)]
    assert _turn(client, 1, 1.0).status_code == 200
    assert _rack(client) == before


def test_one_drag_is_one_undo_step(client):
    s = client.app.state.studio
    for v in (0.6, 0.8, 1.0):
        _turn(client, 1, v)
    _turn(client, 0, 0.9)  # another knob: a step of its own
    client.post("/fragment/undo", headers=HX)
    assert s.patch.cutoff == pytest.approx(3200.0, rel=1e-6)
    assert _rack(client)[0]["params"]["mix"] == pytest.approx(0.6)
    client.post("/fragment/undo", headers=HX)
    assert _rack(client)[0]["params"]["mix"] == pytest.approx(0.2)


def test_undo_puts_the_knob_back_with_its_sound(client):
    s = client.app.state.studio
    for v in (0.7, 0.9):
        _turn(client, 0, v)
    client.post("/fragment/undo", headers=HX)
    assert s.patch.cutoff == pytest.approx(3200.0, rel=1e-6)
    assert s.macros[0]["value"] == 0.5
    # the variant's step brings every knob it turned back too
    client.post("/fragment/macro/variant", data={"name": "Dark"}, headers=HX)
    client.post("/fragment/undo", headers=HX)
    assert [m["value"] for m in s.macros[:2]] == [0.5, 0.5]


def test_revert_puts_the_knobs_where_the_sound_was_loaded(client, tine):
    s = client.app.state.studio
    _use(client, variant="Dark")
    _turn(client, 0, 0.9)
    _turn(client, 1, 1.0)
    r = client.post("/fragment/reset", data={"scope": "sound"}, headers=HX)
    assert r.status_code == 200
    assert [m["value"] for m in s.macros[:2]] == [0.1, 0.5]
    assert s.patch.cutoff == patch_value(s.macros[0]["targets"][0], 0.1)


def test_assigning_a_sound_macro_makes_it_yours(client):
    s = client.app.state.studio
    r = client.post(
        "/fragment/macro/0/assign",
        data={"param": ["resonance"], "amt": ["0.5"], "name": "Mine"},
        headers=HX,
    )
    assert r.status_code == 200
    m = s.macros[0]
    assert m.get("owner", "") == "" and m["targets"] == [
        {"param": "resonance", "amt": 0.5}
    ]
    s.load_sound(Patch(name="Plain"), None, label="Plain")
    assert s.macros[0]["name"] == "Mine"  # yours: a load keeps it


def test_a_sound_macro_off_its_slot_or_sound_refuses_to_move(client):
    s = client.app.state.studio
    s.patch = replace(s.patch, name="Something Else")
    r = _turn(client, 0, 0.0)
    assert r.status_code == 409 and s.patch.cutoff == 3200.0
    s.patch = replace(s.patch, name="Tine Test")
    s.active_layer = (s.active_layer + 1) % len(s.layers)
    assert _turn(client, 0, 0.0).status_code == 409


# --- the macro rack ----------------------------------------------------------------


def _macros_html(client) -> str:
    html = client.get("/view/editor").text
    return html.split('id="macros"')[1].split("</section>")[0]


def test_the_rack_marks_a_sounds_knobs_and_names_their_targets(client):
    s = client.app.state.studio
    _yours(s, 3)
    rack = _macros_html(client)
    knobs = rack.split('<div class="macro ')[1:]
    tone, room, mine = knobs[0], knobs[1], knobs[3]
    assert 'data-owner="sound"' in tone and 'data-default="0.5"' in tone
    assert "Cutoff" in tone
    assert "Reverb mix" in room
    assert 'data-owner="sound"' not in mine and 'data-default="0"' in mine


def test_a_sound_knob_off_its_sound_is_greyed_and_says_where_it_lives(client):
    s = client.app.state.studio
    s.patch = replace(s.patch, name="Something Else")
    tone = _macros_html(client).split('<div class="macro ')[1]
    assert "disabled" in tone and "Tine Test" in tone and "layer 1" in tone


def test_a_target_whose_unit_is_gone_says_so(client):
    s = client.app.state.studio
    s.layers[s.active_layer]["fx"][:] = []
    room = _macros_html(client).split('<div class="macro ')[2]
    assert "gone" in room


# --- variants ----------------------------------------------------------------------

PLAIN_DARK = [
    {"name": "Dark", "values": [0.1, 0.5, 0.5, 0.5]},
    {"name": "Plain", "values": [0.5, 0.5, 0.5, 0.5]},
]


@pytest.fixture
def tine(monkeypatch):
    """A recipe with macros and variants on the shelf (Task 6's recipes
    are built the same way)."""
    from synthlab.studio import recipes
    from synthlab.studio.fxrack import clean_chain

    p = Patch(name="Tine Test", cutoff=3200.0)
    fx = clean_chain(copy.deepcopy(FX))
    entry = {
        "name": "Tine Test",
        "tags": ["keys"],
        "pitch": "C4",
        "bpm": 120.0,
        "how": "",
        "patch": p.to_json(),
        "layers": None,
        "main_fx": fx,
        "curves": {},
        "macros": author(p, fx, SPEC),
        "variants": PLAIN_DARK,
    }
    monkeypatch.setattr(recipes, "RECIPES", [*recipes.RECIPES, entry])
    monkeypatch.setattr(recipes, "_BY_NAME", {**recipes._BY_NAME, entry["name"]: entry})
    return entry


def _use(client, name="Tine Test", variant=None):
    data = {"name": name, **({"variant": variant} if variant is not None else {})}
    return client.post("/fragment/recipe/load", data=data, headers=HX)


def test_using_a_variant_loads_the_sound_with_its_knobs_turned(client, tine):
    s = client.app.state.studio
    assert _use(client, variant="Dark").status_code == 200
    tone = tine["macros"][0]["targets"][0]
    assert s.patch.cutoff == patch_value(tone, 0.1)
    assert [m["value"] for m in s.macros[:2]] == [0.1, 0.5]
    assert s.macros[0]["owner"] == "sound" and s.sound_variants == PLAIN_DARK
    # the variant IS the sound picked: not "edited", Revert returns here
    assert not s.is_dirty("sound")


def test_a_variants_centred_knobs_leave_their_targets_bit_for_bit(client, tine):
    from synthlab.studio.recipes import recipe_patch

    s = client.app.state.studio
    _use(client, variant="Plain")
    assert s.patch == recipe_patch(tine)
    assert _rack(client) == tine["main_fx"]
    _use(client, variant="Dark")
    assert replace(s.patch, cutoff=3200.0) == recipe_patch(tine)
    assert _rack(client) == tine["main_fx"]


def test_the_variant_route_turns_the_knobs_without_a_reload(client):
    s = client.app.state.studio
    _turn(client, 1, 1.0)  # Room all the way up by hand
    r = client.post("/fragment/macro/variant", data={"name": "Dark"}, headers=HX)
    assert r.status_code == 200
    assert [m["value"] for m in s.macros[:2]] == [0.1, 0.5]
    assert s.patch.cutoff == patch_value(s.macros[0]["targets"][0], 0.1)
    # every knob of the sound goes where the variant says: Room back to the sound
    assert _rack(client)[0]["params"]["mix"] == 0.2
    assert 'id="macros"' in r.text and "hx-swap-oob" in r.text
    # one undo step takes the whole variant back
    client.post("/fragment/undo", headers=HX)
    assert _rack(client)[0]["params"]["mix"] == pytest.approx(0.6)


@pytest.mark.parametrize("name", ["", "nope", "x" * 500, "<script>"])
def test_an_unknown_or_hostile_variant_is_refused(client, tine, name):
    s = client.app.state.studio
    before, knobs = s.patch, copy.deepcopy(s.macros)
    r = client.post("/fragment/macro/variant", data={"name": name}, headers=HX)
    assert r.status_code == 422
    assert s.patch == before and s.macros == knobs
    if name:
        r = _use(client, variant=name)
        assert "No such variant" in r.text
        assert s.patch == before and s.macros == knobs


def test_the_card_and_the_dock_offer_the_variants(client, tine):
    html = client.get("/view/library").text
    card = html.split('data-name="Tine Test"')[1].split("</article>")[0]
    assert 'hx-post="/fragment/recipe/load"' in card
    assert '"variant": "Dark"' in card
    assert 'data-cmd="Use Tine Test · Dark"' in card
    assert "/recipe/Tine%20Test/audition.wav?variant=Dark" in card
    _use(client)
    dock = client.get("/view/editor").text.split('id="sound-dock"')[1]
    dock = dock.split("</aside>")[0]
    assert 'hx-post="/fragment/macro/variant"' in dock and '"name": "Dark"' in dock
    # another patch under the knobs: no chips
    s = client.app.state.studio
    s.patch = replace(s.patch, name="Something Else")
    dock = client.get("/view/editor").text.split('id="sound-dock"')[1]
    assert "/fragment/macro/variant" not in dock.split("</aside>")[0]


def test_a_variant_auditions_without_touching_the_session(client, tine):
    s = client.app.state.studio
    before, knobs = s.patch, copy.deepcopy(s.macros)
    dark = client.get("/recipe/Tine Test/audition.wav?variant=Dark")
    plain = client.get("/recipe/Tine Test/audition.wav")
    assert dark.status_code == 200 and dark.headers["content-type"] == "audio/wav"
    assert dark.content != plain.content
    assert s.patch == before and s.macros == knobs
    assert client.get("/recipe/Tine Test/audition.wav?variant=nope").status_code == 404


# --- recipes carry them --------------------------------------------------------------


def test_a_recipe_authors_its_macros_on_its_own_values():
    from synthlab.studio.recipes import _recipe, preset_json

    p = Patch(name="Tine Test", cutoff=3200.0)
    e = _recipe(
        "Tine Test",
        ["keys"],
        "C4",
        120.0,
        p.to_json(),
        copy.deepcopy(FX),
        macros=SPEC,
        variants=PLAIN_DARK,
    )
    assert e["macros"] == author(p, e["main_fx"], SPEC)
    assert e["variants"] == PLAIN_DARK
    patch, chain = preset_from_json(preset_json(e))
    assert chain["macros"] == e["macros"] and chain["variants"] == PLAIN_DARK
    bare = _recipe("Bare", ["keys"], "C4", 120.0, p.to_json(), [])
    assert bare["macros"] == [] and bare["variants"] == []


def test_a_recipe_refuses_a_variant_with_the_wrong_knob_count():
    from synthlab.studio.recipes import _recipe

    p = Patch(name="Tine Test", cutoff=3200.0)
    with pytest.raises(ValueError):
        _recipe(
            "Tine Test",
            ["keys"],
            "C4",
            120.0,
            p.to_json(),
            copy.deepcopy(FX),
            macros=SPEC,
            variants=[{"name": "Dark", "values": [0.1]}],
        )


def test_one_click_macro_setup_wump_and_new_filters(client):
    import numpy as np

    from synthlab.core import filt, filter_response

    s = client.app.state.studio
    r = client.post("/fragment/macro/setup", data={"preset": "wump"}, headers=HX)
    assert r.status_code == 200
    assert any(m["name"] == "Wump" for m in s.macros)
    wump = next(m for m in s.macros if m["name"] == "Wump")
    assert [t["param"] for t in wump["targets"]] == ["cutoff", "resonance", "drive"]

    sig = np.sin(2 * np.pi * 220.0 * np.arange(512) / 48000.0)
    freqs = np.array([110.0, 440.0, 1760.0])
    for kind in ("chord_min", "chord_maj", "chord_7th", "filter_table"):
        y = filt(sig, kind, 440.0, 0.5, 1.0, 48000)
        assert y.shape == sig.shape and np.isfinite(y).all()
        resp = filter_response(kind, 440.0, 0.5, freqs, 48000)
        assert resp.shape == freqs.shape and np.isfinite(resp).all()
