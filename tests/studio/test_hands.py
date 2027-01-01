"""Two hands (studio/state/hands.py): a second whole sound beside the
loop's. The keys get both; so do the loop and the song, once the second has
notes of its own, and the same whichever hand is being edited."""

from __future__ import annotations

import json
from dataclasses import replace
from urllib.parse import unquote

import numpy as np
import pytest
from fastapi.testclient import TestClient

from synthlab.audio import wav_bytes
from synthlab.studio import loops
from synthlab.studio.app import create_app
from synthlab.studio.limits import LAYER_SLOTS
from synthlab.studio.state import StudioState
from synthlab.synth import Patch

ED = {"HX-Request": "true", "HX-Current-URL": "http://testserver/view/editor"}
PERFORM = {"HX-Request": "true", "HX-Current-URL": "http://testserver/view/perform"}


@pytest.fixture
def c(tmp_path):
    client = TestClient(create_app(data_dir=tmp_path))
    client.s = client.app.state.svc.state
    return client


def hand(c, to):
    r = c.post("/fragment/hands", data={"to": str(to)}, headers=ED)
    assert r.status_code == 200
    return r


def pick(c, name):
    """A sound from the Library, as the sounds list loads it."""
    r = c.post("/fragment/factory/load", data={"name": name}, headers=ED)
    assert r.status_code == 200, r.text


def two(c):
    pick(c, "Acid Alley")
    hand(c, 1)
    pick(c, "Sub Bomb")


def without_hand(state):
    return {k: v for k, v in state._payload().items() if k != "hand"}


def test_one_hand_saves_what_it_always_did(c):
    assert "hand" not in c.s._payload()
    p = c.get("/patch.json?view=editor").json()
    assert p["hand"] is None and not any(x.get("hand") for x in p["layers"])


def test_the_loops_own_sound_is_kept_while_the_other_is_edited(c):
    pick(c, "Acid Alley")
    c.post("/fragment/fx/add", data={"scope": "master", "kind": "reverb"}, headers=ED)
    before = json.dumps(without_hand(c.s))
    hand(c, 1)
    assert c.s.patch.name == "Acid Alley"  # it starts as a copy
    pick(c, "Sub Bomb")
    c.post("/fragment/fx/add", data={"scope": "master", "kind": "delay"}, headers=ED)
    assert c.s.patch.name == "Sub Bomb"
    # the file's own fields are the loop's all the while
    assert json.dumps(without_hand(c.s)) == before
    hand(c, 0)
    assert c.s.patch.name == "Acid Alley"
    assert json.dumps(without_hand(c.s)) == before


def test_undo_never_crosses_the_hands(c):
    two(c)
    c.post("/fragment/undo", headers=ED)
    c.post("/fragment/undo", headers=ED)
    assert c.s.patch.name == "Acid Alley"  # its own first sound: the copy
    assert c.s.hand_live == 1
    hand(c, 0)
    assert c.s.patch.name == "Acid Alley" and c.s._history


def test_a_page_past_loops_finds_the_loops_sound(c):
    two(c)
    # a page looking on (a plain fetch, no page named) moves nothing
    c.get("/patch.json?view=editor")
    assert c.s.hand_live == 1
    c.get("/view/perform", headers=PERFORM)
    assert c.s.hand_live == 1  # (the Loops page edits either hand's notes)
    c.get(
        "/view/drums", headers={**ED, "HX-Current-URL": "http://testserver/view/drums"}
    )
    assert c.s.hand_live == 0 and c.s.patch.name == "Acid Alley"
    assert c.s.hand_on  # and the keys still play two
    layers = c.get("/patch.json?view=perform").json()["layers"]
    assert [x["name"] for x in layers if x.get("hand")] == ["Sub Bomb"]


def notes(state, *cells):
    state.arrangement = replace(state.arrangement, cells=[list(x) for x in cells])


def both(c):
    """Acid Alley with a note on step 0, Sub Bomb with one on step 2, edited."""
    pick(c, "Acid Alley")
    notes(c.s, ("A2", 0))
    hand(c, 1)
    pick(c, "Sub Bomb")
    notes(c.s, ("E2", 2))


def loop_key(c, view="perform"):
    return c.app.state.svc.render_inputs(view).key()


def track_names(c):
    return [t["patch"]["name"] for t in c.s.song["tracks"] if t.get("patch")]


def test_a_second_hand_without_notes_moves_no_key(c):
    pick(c, "Acid Alley")
    notes(c.s, ("A2", 0))
    before = loop_key(c)
    hand(c, 1)
    pick(c, "Sub Bomb")
    assert loop_key(c) == before
    hand(c, 0)
    assert loop_key(c) == before


def test_the_loop_is_the_same_whichever_hand_is_edited(c):
    both(c)
    inp = c.app.state.svc.render_inputs("perform")
    assert inp.patch.name == "Acid Alley" and inp.arr.cells == [["A2", 0]]
    assert [x["patch"]["name"] for x in inp.layers] == ["Sub Bomb"]
    assert inp.layers[0]["cells"] == [["E2", 2]]
    one = loop_key(c)
    hand(c, 0)
    assert loop_key(c) == one
    hand(c, "off")
    assert not c.app.state.svc.render_inputs("perform").layers
    assert c.s.has_second_hand()


def test_the_second_hand_is_heard_in_the_loop(c):
    both(c)
    svc = c.app.state.svc
    audio = svc.render("perform").audio()
    hand(c, "off")
    alone = svc.render("perform").audio()
    half = len(audio) * 2 // (c.s.arrangement.bars * c.s.arrangement.steps_per_bar)
    assert (
        abs(audio[half : half + 8000]).max() > 4 * abs(alone[half : half + 8000]).max()
    )


def test_its_lane_carries_its_own_master_chain(c):
    both(c)
    c.post("/fragment/fx/add", data={"scope": "master", "kind": "reverb"}, headers=ED)
    inp = c.app.state.svc.render_inputs("perform")
    assert [u["kind"] for u in inp.layers[0]["fx"]][-1] == "reverb"
    assert not inp.master_fx


def test_a_solo_counts_across_the_hands(c):
    both(c)
    c.s.set_layer_solo(c.s.active_layer, True)
    inp = c.app.state.svc.render_inputs("perform")
    assert inp.main_muted and len(inp.layers) == 1
    c.s.set_layer_solo(c.s.active_layer, False)
    hand(c, 0)
    c.s.set_layer_solo(c.s.active_layer, True)
    inp = c.app.state.svc.render_inputs("perform")
    assert not inp.main_muted and not inp.layers


def test_both_hands_go_to_the_song_and_come_back(c):
    both(c)
    c.post("/fragment/fx/add", data={"scope": "master", "kind": "reverb"}, headers=ED)
    key = loop_key(c)
    assert c.post("/song/from-loop", headers=ED).status_code == 200
    assert c.s.hand_live == 1 and c.s.patch.name == "Sub Bomb"  # given back
    assert track_names(c) == ["Acid Alley", "Sub Bomb"]
    notes(c.s, ("C3", 1))
    assert c.s.section_to_loop(c.s.song["sections"][0]["id"])
    assert c.s.hand_live == 0
    assert not any(x.get("patch") for x in c.s.layers[1:])  # not doubled
    assert loop_key(c) == key
    # again from the loop: the same tracks, nothing added
    c.post("/song/from-loop", headers=ED)
    assert track_names(c) == ["Acid Alley", "Sub Bomb"]
    # and undone, the notes the second hand had are back
    assert c.s.pop_pattern_undo() is None
    assert c.s.hand_lanes()[0]["cells"] == [["C3", 1]]


def test_an_undo_step_is_its_hands(c):
    both(c)
    c.s.push_pattern_undo()
    notes(c.s, ("E2", 2), ("G2", 1))
    hand(c, 0)
    assert "other hand" in c.s.pop_pattern_undo()
    assert c.s.arrangement.cells == [["A2", 0]]
    hand(c, 1)
    assert c.s.pop_pattern_undo() is None
    assert c.s.arrangement.cells == [["E2", 2]]


def test_a_meter_change_fits_both_hands(c):
    both(c)
    notes(c.s, ("E2", 0), ("E2", 3))  # the fourth beat goes in 3/4
    hand(c, 0)
    c.s.set_meter("3/4")
    assert c.s.hand_lanes()[0]["cells"] == [["E2", 0]]


def test_its_notes_and_launcher_are_in_the_file(c, tmp_path):
    both(c)
    c.s.set_slot(0, 1, "a loop")
    c.s.save()
    again = StudioState(tmp_path)
    assert again.perform_slots is None
    assert again.hand_lanes()[0]["cells"] == [["E2", 2]]
    c.s.slots_renamed("a loop", "b")
    hand(c, 0)
    c.s.slots_renamed("b", "c")
    hand(c, 1)
    assert c.s.slot_at(0, 1) == "c"


def take(c, one, two, **more):
    wav = wav_bytes(np.zeros((44100 * 2, 2)))
    data = {"name": "keys-20261224-101010", "bpm": "120", "bars": "1"}
    data |= {"notes": json.dumps(one), "notes2": json.dumps(two), **more}
    r = c.post("/take/keys", data=data, files={"file": ("t.wav", wav)}, headers=ED)
    assert r.status_code == 200, r.text
    return unquote(r.headers["X-Loop-Name"])


ONE, TWO = [[0.0, 1.0, 60, 0.8]], [[2.0, 1.0, 40, 0.8]]


def test_a_two_hand_take_is_a_loop_a_hand_and_edit_opens_both(c, tmp_path):
    two(c)  # Sub Bomb is edited
    made = take(c, ONE, TWO)
    loop = loops.load(tmp_path, made)
    pair = loops.pair_of(tmp_path, loop)
    assert loop["sound"][0].name == "Sub Bomb" and loop["take"]
    assert pair["sound"][0].name == "Acid Alley" and pair["take"] is None
    assert loop["lane"]["steps_per_bar"] == pair["lane"]["steps_per_bar"]
    c.post("/loop/rename", data={"name": pair["name"], "new": "left"}, headers=ED)
    pick(c, "Laser Zap")
    before = c.s.hand_lanes()[0]["cells"]
    r = c.post("/loop/edit", data={"name": made}, headers=ED)
    assert r.status_code == 200 and c.s.hand_live == 1
    assert c.s.patch.name == "Sub Bomb"
    assert c.s.other_hand_patch().name == "Acid Alley"
    assert len(c.s.arrangement.cells) and len(c.s.hand_lanes()) == 1
    assert c.s.loop_open(made) and c.s.loop_open("left")
    # one Ctrl+Z takes both off the grids
    assert c.s.pop_pattern_undo() is None
    assert c.s.hand_lanes()[0]["cells"] == before
    assert not c.s.loop_open(made) and not c.s.loop_open("left")


def test_a_two_hand_loop_goes_to_the_song_whole(c):
    two(c)
    made = take(c, ONE, TWO)
    r = c.post("/loop/song", data={"name": made}, headers=ED)
    assert r.status_code == 200
    assert sorted(track_names(c)) == ["Acid Alley", "Sub Bomb"]
    cells = c.s.song["sections"][0]["cells"]
    assert sum(bool(x) for x in cells.values()) == 2


def test_only_the_other_hand_played_is_in_its_own_sound(c, tmp_path):
    two(c)
    loop = loops.load(tmp_path, take(c, [], TWO))
    assert loop["sound"][0].name == "Acid Alley" and loop["pair"] is None


def test_the_loops_page_switches_hands(c):
    both(c)
    page = c.get("/view/perform", headers=PERFORM).text
    assert 'id="hand-1"' in page and "◧◨ Two hands" not in page
    r = c.post("/fragment/hands", data={"to": "0"}, headers=PERFORM)
    assert r.status_code == 200 and 'data-view="perform"' in r.text
    assert c.s.arrangement.cells == [["A2", 0]]


def test_both_hands_come_back_from_the_file(c, tmp_path):
    two(c)
    c.post("/fragment/fx/add", data={"scope": "layer", "kind": "delay"}, headers=ED)
    c.s.save()
    again = StudioState(tmp_path)
    assert again.hand_on and again.hand_live == 0
    assert again.patch.name == "Acid Alley"
    assert again.other_hand_patch().name == "Sub Bomb"
    assert again._payload() == c.s._payload()
    again.edit_hand(1)
    assert [u["kind"] for u in again.layers[again.active_layer]["fx"]][-1] == "delay"


def test_the_keys_get_the_other_hands_lanes_whichever_is_edited(c):
    two(c)
    for live, other in ((1, "Acid Alley"), (0, "Sub Bomb")):
        hand(c, live)
        p = c.get("/patch.json?view=editor").json()
        lanes = [x for x in p["layers"] if x.get("hand")]
        assert p["hand"] == live and [x["name"] for x in lanes] == [other]
        assert lanes[0]["slot"] > LAYER_SLOTS and lanes[0]["mode"] == "live"
        # (still served as a rendered note, for a key before the engine is up)
        r = c.get(f"/note/C3.wav?view=editor&layer={lanes[0]['slot']}")
        assert r.status_code == 200
        assert r.headers["X-Patch-Key"] == lanes[0]["note_key"]


def test_the_other_hands_master_chain_is_in_its_own_lane(c):
    pick(c, "Acid Alley")
    c.post("/fragment/fx/add", data={"scope": "master", "kind": "reverb"}, headers=ED)
    hand(c, 1)
    c.post("/fragment/fx/remove", data={"scope": "master", "index": "0"}, headers=ED)
    p = c.get("/patch.json?view=editor").json()
    lane = next(x for x in p["layers"] if x.get("hand"))
    # live: its own units, and the hand's master chain beside the lanes
    assert "reverb" not in [u["kind"] for u in lane["fx"]]
    assert [u["kind"] for u in p["hand_master"]] == ["reverb"]
    # a unit with no live twin: the lane is rendered, the chain baked in it
    with c.s.other_hand():
        c.s.fx_master = [{"kind": "shimmer", "on": True, "params": {}}]
    p = c.get("/patch.json?view=editor").json()
    lane = next(x for x in p["layers"] if x.get("hand"))
    assert lane["mode"] == "buffer" and not lane["live_ok"]
    assert [u["kind"] for u in lane["fx"]][-1] == "shimmer"
    assert p["worklet_ok"]  # and the hand edited keeps its live voice


def test_the_hand_with_no_live_voice_leaves_the_other_live(c):
    two(c)
    c.s.patch.osc1 = "spectral"
    p = c.get("/patch.json?view=editor").json()
    assert not p["worklet_ok"]
    assert [x["mode"] for x in p["layers"] if x.get("hand")] == ["live"]
    hand(c, 0)
    p = c.get("/patch.json?view=editor").json()
    assert p["worklet_ok"]
    assert [x["mode"] for x in p["layers"] if x.get("hand")] == ["buffer"]


def test_off_is_one_sound_again_and_the_second_is_kept(c):
    two(c)
    r = hand(c, "off")
    assert "Two hands" in r.text and c.s.patch.name == "Acid Alley"
    p = c.get("/patch.json?view=editor").json()
    assert p["hand"] is None and not any(x.get("hand") for x in p["layers"])
    assert c.get(f"/note/C3.wav?layer={LAYER_SLOTS + 1}").status_code == 404
    hand(c, 1)
    assert c.s.patch.name == "Sub Bomb"


def test_a_bad_hand_is_refused(c):
    r = c.post("/fragment/hands", data={"to": "2"}, headers=ED)
    assert r.status_code == 422 and not c.s.hand_on


# --- a scene launches both hands ---------------------------------------------------


def slot_loop(c, name, cells, steps=16, bars=1, sound=None):
    """A saved loop of notes in the launcher's store."""
    arr = replace(
        c.s.arrangement,
        cells=[list(x) for x in cells],
        steps_per_bar=steps,
        bars=bars,
        velocities={},
        slides=[],
        cuts=[],
    )
    payload = sound and {"format": 2, "patch": Patch(name=sound).to_json()}
    return loops.save(c.s.data_dir, name, arr, payload)


def scene(c):
    """Scene 1: the loop's own hand holds "own" on lane 1, the second hand
    "far" (two bars, a finer grid); the second is the one edited."""
    two(c)
    slot_loop(c, "far", [("E2", 5), ("G2", 40)], steps=32, bars=2, sound="Far")
    slot_loop(c, "own", [("A2", 0)], sound="Own")
    c.s.set_slot(0, 0, "far")
    hand(c, 0)
    c.s.set_slot(0, 0, "own")
    hand(c, 1)


def launch(c, row=0):
    r = c.post("/fragment/perform/scene/launch", data={"row": row}, headers=PERFORM)
    assert r.status_code == 200, r.text
    return json.loads(r.headers["HX-Trigger"])


def test_a_scene_launches_both_hands_on_one_grid_and_one_undo_takes_both_back(c):
    scene(c)
    c.s.perform_parts = ["synth"]
    svc, before = c.app.state.svc, loop_key(c)
    steps = len(c.s._pattern_undo)
    trig = launch(c)
    assert trig["preview-ready"]["queue"] and "both hands" in str(trig)
    assert len(c.s._pattern_undo) == steps + 1
    a = c.s.arrangement
    assert (a.bars, a.steps_per_bar) == (2, 32)
    assert c.s.patch.name == "Far" and c.s.other_hand_patch().name == "Own"
    inp = svc.render_inputs("perform")
    assert inp.patch.name == "Own"
    # the one-bar loop goes round again beside the two-bar one
    assert {st for _p, st in inp.arr.cells if st in (0, 32)} == {0, 32}
    assert [x["patch"]["name"] for x in inp.layers] == ["Far"]
    assert c.s.slot_playing(0) == 0
    with c.s.other_hand():
        assert c.s.slot_playing(0) == 0
    row = svc.slots_context()["rows"][0]
    assert row["on"] and row["other"]["loops"] == ["own"]
    assert c.s.pop_pattern_undo() is None
    assert loop_key(c) == before
    assert c.s.patch.name == "Sub Bomb" and not c.s.aside_edits()
    assert c.s.other_hand_patch().name == "Acid Alley"


def test_a_scene_of_the_other_hand_alone_launches_from_here(c):
    scene(c)
    c.s.set_slot(0, 0, None)
    row = c.app.state.svc.slots_context()["rows"][0]
    assert row["filled"] and not any(x["name"] for x in row["cells"])
    launch(c)
    assert c.s.other_hand_patch().name == "Own"


def test_stop_all_stops_both_hands(c):
    scene(c)
    launch(c)
    c.post("/fragment/perform/slot/stop", data={"lane": "all"}, headers=PERFORM)
    assert c.s.lane_stopped(0) and not c.s.hand_lanes()
    assert c.s.pop_pattern_undo() is None
    assert not c.s.lane_stopped(0) and c.s.hand_lanes()


def test_a_finer_loop_on_one_hand_takes_the_other_hands_notes_with_it(c):
    both(c)  # A2 on step 0, E2 on step 2: edited
    spb = c.s.arrangement.steps_per_bar
    hand(c, 0)
    slot_loop(c, "fine", [("C3", 1)], steps=2 * spb, sound="Fine")
    c.s.set_slot(1, 0, "fine")
    r = c.post(
        "/fragment/perform/slot/launch", data={"lane": 1, "row": 0}, headers=PERFORM
    )
    assert r.status_code == 200 and c.s.arrangement.steps_per_bar == 2 * spb
    assert c.s.hand_lanes()[0]["cells"][0] == ["E2", 4]
    assert c.s.pop_pattern_undo() is None
    assert c.s.hand_lanes()[0]["cells"] == [["E2", 2]]


def test_a_refused_scene_moves_neither_hand(c):
    scene(c)
    hand(c, 0)
    before = loop_key(c)
    loops.update(c.s.data_dir, "far", arr={"meter": "3/4"})
    r = c.post("/fragment/perform/scene/launch", data={"row": 0}, headers=PERFORM)
    assert "3/4" in r.text + str(r.headers)
    assert loop_key(c) == before and not c.s.loop_edit


def test_an_undo_finds_the_other_hands_edited_lane_again(c):
    scene(c)
    launch(c)
    hand(c, 0)
    c.s.select_layer(1)
    hand(c, 1)
    assert c.s.pop_pattern_undo() is None
    assert c.s.other_hand_patch().name == "Acid Alley"


def test_one_beat_for_both_hands(c):
    scene(c)
    beat = {"name": "b", "steps": [["kick", 0]], "bars": 1, "steps_per_bar": 16}
    loops.save_beat(c.s.data_dir, "beat", beat, c.s.arrangement)
    hand(c, 0)
    c.s.set_slot(c.s.DRUM_LANE, 0, "beat")
    hand(c, 1)
    launch(c)  # the other hand's launcher holds it
    assert c.s.arrangement.drums and not c.s.lane_stopped(c.s.DRUM_LANE)
    assert c.app.state.svc.slots_context()["rows"][0]["on"]
    c.s.set_slot(0, 1, "far")  # a scene without one stops it, whoever's it is
    launch(c, 1)
    assert c.s.lane_stopped(c.s.DRUM_LANE)


def test_an_idea_and_a_section_keep_both_hands(c):
    scene(c)
    c.post(
        "/fragment/perform/scene/keep", data={"row": 0, "new": "duo"}, headers=PERFORM
    )
    idea = loops.load(c.s.data_dir, "duo")
    assert idea["idea"][0] == "own" and idea["idea2"][0] == "far"
    r = c.post("/fragment/perform/scene/idea", data={"name": "duo"}, headers=PERFORM)
    assert r.status_code == 200
    assert c.s.slot_at(0, 1) == "far" and c.s.other_rows()[1]["slots"][0] == "own"
    c.s.fx_master = [{"kind": "delay", "on": True, "params": {}}]
    r = c.post("/fragment/perform/scene/song", data={"idea": "duo"}, headers=PERFORM)
    assert r.status_code == 200 and track_names(c) == ["Own", "Far"]
    fx = {t["patch"]["name"]: t["fx"] for t in c.s.song["tracks"] if t.get("patch")}
    assert not fx["Own"] and [u["kind"] for u in fx["Far"]] == ["delay"]


def test_captured_scenes_are_sections_with_both_hands(c):
    scene(c)
    slots = c.app.state.svc.slots_context()["rows"][0]["slots"]
    assert slots[0] == "own" and slots[5] == "far" and len(slots) == 10
    log = json.dumps([{"bar": 0, "slots": slots, "name": "one"}])
    r = c.post(
        "/fragment/perform/scene/capture",
        data={"events": log, "bars": "2"},
        headers=PERFORM,
    )
    assert r.status_code == 200 and track_names(c) == ["Own", "Far"]


def test_one_sound_again_leaves_the_second_launcher_out(c):
    scene(c)
    hand(c, "off")
    row = c.app.state.svc.slots_context()["rows"][0]
    assert row["other"] is None and len(row["slots"]) == 5
    launch(c)
    assert c.s.patch.name == "Own" and not c.s.aside_edits()


# --- a take with both hands into a launcher slot -----------------------------------


def _cells(c):
    """(the edited hand's notes, the other's), as (pitch, step)."""
    with c.s.other_hand():
        far = {(p, int(st)) for p, st in c.s.arrangement.cells}
    return {(p, int(st)) for p, st in c.s.arrangement.cells}, far


def _said(r):
    return json.loads(r.headers["HX-Trigger"])["studio-toast"]["message"]


def _into(c, one, two_, how="new", bar="0", row="0", bars="1"):
    wav = wav_bytes(np.zeros((44100 * 2, 2)))
    data = {"name": "keys-20261224-101010", "bpm": "120", "bars": bars}
    data |= {"notes": json.dumps(one), "notes2": json.dumps(two_)}
    data |= {"lane": "0", "row": row, "how": how, "bar": bar}
    files = {"file": ("t.wav", wav)}
    r = c.post("/take/keys", data=data, files=files, headers=PERFORM)
    assert r.status_code == 200, r.text
    return r


def test_a_two_hand_take_into_a_slot_plays_both_hands(c, tmp_path):
    two(c)
    steps = len(c.s._pattern_undo)
    r = _into(c, ONE, TWO)
    assert "both hands" in _said(r)
    near, far = _cells(c)
    assert ("C4", 0) in near and ("E2", 8) in far
    made = c.s.slot_at(0, 0)
    with c.s.other_hand():
        other = c.s.slot_at(0, 0)
        assert c.s.slot_playing(0) == 0
    assert loops.load(tmp_path, made)["pair"] == other
    # one Ctrl+Z takes both back
    assert len(c.s._pattern_undo) == steps + 1
    assert c.s.pop_pattern_undo() is None
    assert c.s.perform_slots is None and not c.s.other_rows()
    assert not c.s.aside_edits()


def test_the_other_hands_slot_is_kept_unless_the_take_replaces(c):
    two(c)
    hand(c, 0)
    slot_loop(c, "theirs", [("A2", 0)])
    c.s.set_slot(0, 0, "theirs")
    hand(c, 1)
    r = _into(c, ONE, TWO)
    assert "theirs" in _said(r) and ("E2", 8) in _cells(c)[1]  # heard, no slot
    with c.s.other_hand():
        assert c.s.slot_at(0, 0) == "theirs" and c.s.slot_playing(0) is None
    _into(c, ONE, TWO, how="replace")
    with c.s.other_hand():
        assert c.s.slot_at(0, 0) != "theirs" and c.s.slot_playing(0) == 0


def test_a_two_hand_overdub_merges_into_both_slots_and_undoes_as_one(c, tmp_path):
    scene(c)  # "far" (two bars, the edited hand's) beside "own"
    launch(c)
    before = _cells(c)
    steps = len(c.s._pattern_undo)
    _into(c, ONE, TWO, how="overdub")
    near, far = _cells(c)
    assert ("C4", 0) in near and before[0] <= near
    assert ("E2", 16) in far and before[1] <= far  # beat 3, 32 steps a bar
    saved = loops.load(tmp_path, "own")["lane"]["cells"]
    assert "E2" in {p for p, _st in saved}
    assert len(c.s._pattern_undo) == steps + 1
    c.post("/fragment/pattern/undo", headers=PERFORM)
    assert _cells(c) == before
    for name, gone in (("own", "E2"), ("far", "C4")):
        saved = loops.load(tmp_path, name)["lane"]["cells"]
        assert gone not in {p for p, _st in saved}


def test_an_overdub_gives_an_empty_other_slot_its_part_where_it_was_played(c, tmp_path):
    two(c)
    slot_loop(c, "long", [("G2", 0)], bars=2)
    c.s.set_slot(0, 0, "long")
    _into(c, ONE, TWO, how="overdub", bar="1")
    near, far = _cells(c)
    assert ("C4", 16) in near and ("G2", 0) in near
    assert ("E2", 24) in far and ("E2", 8) not in far  # bar 2, as played
    with c.s.other_hand():
        other = c.s.slot_at(0, 0)
    for _ in range(2):  # the merge, then the launch
        c.post("/fragment/pattern/undo", headers=PERFORM)
    with c.s.other_hand():
        assert c.s.slot_at(0, 0) is None
    assert loops.load(tmp_path, other)["lane"]["cells"]  # its loop keeps its notes
