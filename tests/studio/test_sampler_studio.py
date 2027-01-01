"""The sampler instrument in the studio: "Use as sampler" on a clip or a
take, Resample, the chops, render keys by content, the live-key path and
persistence (studio/samplerview.py, routes/sampler.py)."""

from __future__ import annotations

import copy
import json
from dataclasses import replace

import numpy as np
from fastapi.testclient import TestClient

from synthlab import sampler
from synthlab.core import SR
from synthlab.sequencer import midi
from synthlab.studio.clips import save_clip
from synthlab.studio.fxrack import clean_chain
from synthlab.studio.render import keyed_patch, patch_key
from synthlab.studio.server import create_app
from synthlab.studio.worklet import blockers
from synthlab.synth import Patch

HX = {"HX-Request": "true", "HX-Current-URL": "http://testserver/view/editor"}


def _hx(view: str) -> dict:
    return {**HX, "HX-Current-URL": f"http://testserver/view/{view}"}


def _tone(hz: float, seconds: float = 0.5) -> np.ndarray:
    t = np.arange(int(seconds * SR)) / SR
    x = np.sin(2 * np.pi * hz * t) * 0.5
    return np.column_stack([x, x])


def _client(tmp_path) -> TestClient:
    return TestClient(create_app(data_dir=tmp_path))


def _use(client, name: str, view: str = "editor"):
    return client.post("/fragment/sampler/clip", data={"name": name}, headers=_hx(view))


def test_use_as_sampler_makes_a_playable_sound_from_the_clip(tmp_path):
    client = _client(tmp_path)
    s = client.app.state.studio
    save_clip(tmp_path, "tone", _tone(220))
    r = _use(client, "tone")
    assert r.status_code == 200 and "preview-ready" in r.headers["HX-Trigger"]
    p = s.patch
    assert p.osc1 == "sampler" and sampler.valid_id(p.sampler_sample)
    assert (tmp_path / "samples" / f"{p.sampler_sample}.wav").is_file()
    assert p.name == "tone" and s.slot_prev is not None  # "before last load"
    # the page draws the sampler block with its waveform
    assert 'id="sampler-panel"' in r.text and "sampler-svg" in r.text
    # ▶ plays it
    audio = client.app.state.svc.render("editor").audio()
    assert np.abs(audio).max() > 0.05
    # one undo step back to the synth
    client.post("/fragment/undo", headers=HX)
    assert s.patch.osc1 == "saw"


def test_from_perform_or_the_song_it_lands_on_synths(tmp_path):
    client = _client(tmp_path)
    save_clip(tmp_path, "tone", _tone(220))
    for view in ("perform", "song"):
        r = _use(client, "tone", view)
        assert r.headers.get("HX-Push-Url") == "/view/editor", view
        assert 'data-view="editor"' in r.text


def test_silent_or_missing_audio_is_a_toast(tmp_path):
    client = _client(tmp_path)
    save_clip(tmp_path, "hush", np.zeros((4410, 2)))
    for name in ("hush", "nope"):
        r = _use(client, name)
        assert r.status_code == 422
    assert client.app.state.studio.patch.osc1 == "saw"


def test_the_clip_library_and_song_takes_offer_it(tmp_path):
    client = _client(tmp_path)
    save_clip(tmp_path, "tone", _tone(220))
    page = client.get("/view/editor").text
    assert 'hx-post="/fragment/sampler/clip"' in page
    assert 'hx-post="/fragment/sampler/resample"' in page  # the sound bar
    tpl = (
        client.app.state.svc.templates.get_template("fragments/take_forms.html")
    ).filename
    assert "/fragment/sampler/clip" in open(tpl, encoding="utf-8").read()


def test_the_render_key_carries_the_audio_by_content(tmp_path):
    """A re-recorded clip taken again is a new sample, and so a new key; the
    same audio under another name is the same sample and the same key."""
    client = _client(tmp_path)
    svc = client.app.state.svc
    save_clip(tmp_path, "take", _tone(220))
    _use(client, "take")
    first = (svc.state.patch.sampler_sample, svc.render_inputs("editor").key())
    save_clip(tmp_path, "take", _tone(330))  # re-recorded
    _use(client, "take")
    second = (svc.state.patch.sampler_sample, svc.render_inputs("editor").key())
    assert first[0] != second[0] and first[1] != second[1]
    save_clip(tmp_path, "copy", _tone(330))
    _use(client, "copy")
    svc.state.patch = replace(svc.state.patch, name="take")
    assert svc.state.patch.sampler_sample == second[0]
    assert svc.render_inputs("editor").key() == second[1]


def test_new_fields_stay_out_of_every_older_key():
    assert not [k for k in keyed_patch(Patch()) if k.startswith("sampler_")]
    moved = replace(Patch(), sampler_start=0.25)
    assert keyed_patch(moved)["sampler_start"] == 0.25
    assert patch_key(moved) != patch_key(Patch())


def test_resample_turns_a_render_into_the_sampler(tmp_path):
    client = _client(tmp_path)
    s = client.app.state.studio
    r = client.post("/fragment/sampler/resample", data={"source": "phrase"}, headers=HX)
    assert r.status_code == 200
    assert s.patch.osc1 == "sampler" and s.patch.name == "resampled phrase"
    assert sampler.seconds(s.patch.sampler_sample) > 1.0
    # "loop" is the Perform loop, drums and all
    r = client.post("/fragment/sampler/resample", data={"source": "loop"}, headers=HX)
    assert r.status_code == 200 and s.patch.name == "resampled loop"
    loop = client.app.state.svc.render("perform").audio()
    assert sampler.seconds(s.patch.sampler_sample) == len(loop) / SR
    # an empty loop is silence: a toast, the sound kept
    s.arrangement = replace(s.arrangement, cells=[], drums=[])
    for i, lay in enumerate(s.layers):
        s.layers[i] = {**lay, "cells": []}
    before = s.patch
    r = client.post("/fragment/sampler/resample", data={"source": "loop"}, headers=HX)
    assert r.status_code == 422 and s.patch == before


def test_resample_says_what_it_replaced_and_undo_clears_edited(tmp_path):
    """⤷ Resample loop replaces the edited layer's sound: the answer says
    so (a done toast naming the way back), and Ctrl+Z lands on the saved
    sound with "edited" off — the load had moved the baseline, and undo
    used to leave it on the resample."""
    client = _client(tmp_path)
    s = client.app.state.studio
    client.post("/fragment/preset/save", data={"name": "my acid"}, headers=HX)
    assert not s.is_dirty("sound")
    r = client.post("/fragment/sampler/resample", data={"source": "loop"}, headers=HX)
    toast = json.loads(r.headers["HX-Trigger"])["studio-toast"]
    assert toast["kind"] == "done"
    assert toast["message"].startswith("Layer 1 is now a sampler of the working loop (")
    assert "Ctrl+Z gives “my acid” back" in toast["message"]
    client.post("/fragment/undo", headers=HX)
    assert s.patch.name == "my acid" and not s.is_dirty("sound")


def _rack(s, *units):
    s.fx_chain("layer")[:] = clean_chain(list(units))
    return copy.deepcopy(s.fx_chain("layer"))


DRIVE = {"kind": "drive", "params": {"amount": 6.0}}
OFF_REVERB = {"kind": "reverb", "params": {}, "off": True}


def test_resample_chain_bakes_the_layer_rack_and_empties_it(tmp_path):
    """Resample ↻: the layer's phrase through its own rack becomes its
    sampler, rooted on the phrase's root, and the rack is emptied in the
    same step; a second press resamples the result (a new sample)."""
    client = _client(tmp_path)
    s = client.app.state.studio
    svc = client.app.state.svc
    _rack(s, DRIVE, OFF_REVERB)
    root = svc.render_inputs("editor").arr.root
    r = client.post("/fragment/sampler/rebake", headers=HX)
    assert r.status_code == 200
    toast = json.loads(r.headers["HX-Trigger"])["studio-toast"]
    assert toast["kind"] == "done" and "the rack emptied" in toast["message"]
    first = s.patch.sampler_sample
    assert s.patch.osc1 == "sampler" and sampler.valid_id(first)
    assert s.patch.sampler_root == midi(root) and s.patch.sampler_loop == "off"
    assert s.fx_chain("layer") == []
    r = client.post("/fragment/sampler/rebake", headers=HX)
    assert r.status_code == 200
    assert s.patch.osc1 == "sampler" and s.patch.sampler_sample != first
    assert s.patch.name.endswith(" ↻2")


def test_resample_chain_skips_bypassed_units_and_undoes_in_one_step(tmp_path):
    client = _client(tmp_path)
    s = client.app.state.studio
    patch = s.patch
    rack = _rack(s, DRIVE, OFF_REVERB)
    client.post("/fragment/sampler/rebake", headers=HX)
    with_off = s.patch.sampler_sample
    # one undo: the synth and its rack, both exactly as they were
    client.post("/fragment/undo", headers=HX)
    assert s.patch == patch and s.fx_chain("layer") == rack
    # the bypassed reverb was never heard: the drive alone bakes the same
    # audio, so the same content id
    _rack(s, DRIVE)
    client.post("/fragment/sampler/rebake", headers=HX)
    assert s.patch.sampler_sample == with_off


def _level_at(audio, hz: float) -> float:
    x = np.asarray(audio).mean(axis=1)
    spec = np.abs(np.fft.rfft(x * np.hanning(len(x))))
    at = round(hz * len(x) / SR)
    return float(spec[at - 8 : at + 9].max())


def test_resample_chain_applies_drawn_curves_once(tmp_path):
    """The curves are in the sample, so they go with the rack: left on, a
    drawn bend bent the take a second time. One Ctrl+Z gives all back."""
    client = _client(tmp_path)
    s, svc = client.app.state.studio, client.app.state.svc
    s.patch = replace(Patch(), osc1="sine", cutoff=18000.0, name="tone")
    rack = _rack(s, DRIVE)
    curves = {"pitch_bend": [[0.0, 1.0], [1.0, 1.0]]}
    s.curves = copy.deepcopy(curves)
    patch = s.patch
    root = 440.0 * 2 ** ((midi(svc.render_inputs("editor").arr.root) - 69) / 12)
    once, twice = root * 2 ** (2 / 12), root * 2 ** (4 / 12)
    take = svc.render("editor").audio()
    assert _level_at(take, once) > 5 * _level_at(take, twice)
    r = client.post("/fragment/sampler/rebake", headers=HX)
    toast = json.loads(r.headers["HX-Trigger"])["studio-toast"]["message"]
    assert "the curves cleared" in toast
    assert s.curves == {} and s.fx_chain("layer") == []
    take = svc.render("editor").audio()  # its root key plays the bent root
    assert _level_at(take, once) > 5 * _level_at(take, twice)
    client.post("/fragment/undo", headers=HX)
    assert s.patch == patch and s.curves == curves and s.fx_chain("layer") == rack


def test_resampling_the_loop_clears_what_its_audio_holds(tmp_path):
    """⤷ Resample: the edited layer's rack and curves are in that audio too;
    the master rack is the session's and stays."""
    client = _client(tmp_path)
    s = client.app.state.studio
    for source in ("loop", "phrase"):
        rack = _rack(s, DRIVE)
        s.curves = {"pitch_bend": [[0.0, 1.0], [1.0, 1.0]]}
        s.fx_master = clean_chain([DRIVE])
        patch, curves, master = s.patch, copy.deepcopy(s.curves), list(s.fx_master)
        client.post("/fragment/sampler/resample", data={"source": source}, headers=HX)
        assert s.patch.osc1 == "sampler"
        assert s.curves == {} and s.fx_chain("layer") == [], source
        assert s.fx_master == master
        client.post("/fragment/undo", headers=HX)
        assert s.patch == patch and s.curves == curves
        assert s.fx_chain("layer") == rack


def test_resample_chain_refuses_a_phrase_longer_than_a_sample(tmp_path, monkeypatch):
    client = _client(tmp_path)
    s = client.app.state.studio
    patch = s.patch
    rack = _rack(s, DRIVE)
    steps = len(s._history)
    monkeypatch.setattr(sampler, "MAX_SAMPLE_SECONDS", 0.5)  # the phrase is a bar
    r = client.post("/fragment/sampler/rebake", headers=HX)
    assert r.status_code == 422 and "a sample holds 0.5 s at most" in r.text
    assert s.patch == patch and s.fx_chain("layer") == rack
    assert len(s._history) == steps
    assert not list((tmp_path / "samples").glob("*.wav"))


def test_chops_map_slices_to_keys_and_slice_edits_are_undoable(tmp_path):
    client = _client(tmp_path)
    s = client.app.state.studio
    save_clip(tmp_path, "tone", _tone(220, 1.0))
    _use(client, "tone")
    r = client.post("/fragment/sampler/chop", data={"mode": "16"}, headers=HX)
    assert r.status_code == 200
    assert len(sampler.parse_slices(s.patch.sampler_slices)) == 16
    assert 'id="sampler-panel"' in r.text and 'hx-swap-oob="outerHTML"' in r.text
    assert r.text.count('class="slice') >= 16
    client.post(
        "/fragment/sampler/slice", data={"index": "3", "action": "reverse"}, headers=HX
    )
    client.post(
        "/fragment/sampler/slice", data={"index": "3", "action": "pitch_up"}, headers=HX
    )
    sl = sampler.parse_slices(s.patch.sampler_slices)[3]
    assert sl.rev and sl.pitch == 1
    before = sampler.parse_slices(s.patch.sampler_slices)
    client.post(
        "/fragment/sampler/slice",
        data={"index": "5", "action": "nudge_left"},
        headers=HX,
    )
    after = sampler.parse_slices(s.patch.sampler_slices)
    assert after[5].a < before[5].a and after[4].b == after[5].a
    client.post("/fragment/undo", headers=HX)
    assert sampler.parse_slices(s.patch.sampler_slices)[5].a == before[5].a
    # bad input is refused, not guessed at
    for data in ({"index": "x", "action": "reverse"}, {"index": "1", "action": "x"}):
        assert (
            client.post("/fragment/sampler/slice", data=data, headers=HX).status_code
            == 422
        )
    assert (
        client.post(
            "/fragment/sampler/chop", data={"mode": "7"}, headers=HX
        ).status_code
        == 422
    )
    client.post("/fragment/sampler/chop", data={"mode": "clear"}, headers=HX)
    assert s.patch.sampler_slices == ""


def test_the_chopped_instrument_is_saved_with_the_project(tmp_path):
    save_clip(tmp_path, "tone", _tone(220, 1.0))
    with _client(tmp_path) as client:
        _use(client, "tone")
        client.post("/fragment/sampler/chop", data={"mode": "8"}, headers=HX)
        client.post(
            "/fragment/sampler/slice",
            data={"index": "2", "action": "reverse"},
            headers=HX,
        )
        saved = client.app.state.studio.patch
        project = client.get("/project.json").json()
    assert project["patch"]["sampler_slices"] == saved.sampler_slices
    assert project["patch"]["sampler_sample"] == saved.sampler_sample
    with _client(tmp_path) as client:  # a restart: state.json
        assert client.app.state.studio.patch == saved
        # a fresh process-level cache still finds the audio on disk
        sampler._MEM._d.pop(saved.sampler_sample, None)
        assert np.abs(client.app.state.svc.render("editor").audio()).max() > 0.01
    # and a preset keeps it too
    with _client(tmp_path) as client:
        client.post("/fragment/preset/save", data={"name": "kit"}, headers=HX)
        client.app.state.studio.patch = Patch()
        client.post("/fragment/preset/load", data={"name": "kit"}, headers=HX)
        assert client.app.state.studio.patch.sampler_slices == saved.sampler_slices


def test_sampler_keys_take_the_server_rendered_path(tmp_path):
    """The live voice plays a sampler only as sampler.live_ok admits it
    (the tape read, or formant mode's grain train): the WSOLA stretch keeps
    the keys on /note renders, and /patch.json says which field. Sampler
    fields left on a synth block nothing — the engine never reads them
    there. (test_live_sampler.py: the sampler the worklet plays.)"""
    client = _client(tmp_path)
    save_clip(tmp_path, "tone", _tone(220, 1.0))
    _use(client, "tone")
    plain = client.app.state.studio.patch
    client.app.state.studio.patch = replace(plain, sampler_mode="formant")
    pj = client.get("/patch.json?view=editor").json()
    assert pj["worklet_ok"] is True and pj["sampler_live"]  # the grain train: live
    client.app.state.studio.patch = replace(plain, sampler_stretch=1.5)
    pj = client.get("/patch.json?view=editor").json()
    assert pj["worklet_ok"] is False and "sampler_stretch" in pj["worklet_blockers"]
    assert pj["sampler_live"] is None
    r = client.get("/note/A3.wav?view=editor")
    assert r.status_code == 200 and len(r.content) > 10_000
    p = client.app.state.studio.patch
    assert blockers(replace(p, osc1="saw")) == []
    assert json.loads(json.dumps(p.to_json()))["sampler_sample"] == p.sampler_sample


def test_the_sampler_block_hides_while_no_osc_samples(tmp_path):
    client = _client(tmp_path)
    page = client.get("/view/editor").text
    assert 'id="sampler-panel" class="sampler-panel" hidden' in page
    # the sampler rows are shape rows: hidden by the osc pills' CSS
    assert "#row-sampler_root" in page
    assert 'value="sampler"' in page  # the osc 1 pill


# --- pitch detection: the root follows the recording --------------------------


def _noise(seconds: float = 0.5) -> np.ndarray:
    x = np.random.default_rng(7).standard_normal(int(seconds * SR)) * 0.3
    return np.column_stack([x, x])


def test_a_pitched_sample_takes_its_detected_root(tmp_path):
    """220 Hz is A3 (57): the new sound's root is the recording's pitch, so
    formant mode and the keys start in tune; the panel says what it heard."""
    client = _client(tmp_path)
    save_clip(tmp_path, "tone", _tone(220))
    r = _use(client, "tone")
    assert client.app.state.studio.patch.sampler_root == 57
    assert "detected A3 · 100%" in r.text
    # the root already is it: "use" is there but has nothing to do
    assert 'hx-post="/fragment/sampler/root"' in r.text
    button = r.text.split('hx-post="/fragment/sampler/root"', 1)[1].split(">", 1)[0]
    assert "disabled" in button


def test_noise_keeps_the_default_root_and_says_so(tmp_path):
    client = _client(tmp_path)
    save_clip(tmp_path, "hiss", _noise())
    r = _use(client, "hiss")
    s = client.app.state.studio
    assert s.patch.osc1 == "sampler" and s.patch.sampler_root == 60
    assert "no clear pitch" in r.text
    assert 'hx-post="/fragment/sampler/root"' not in r.text
    # "use" posted anyway is a toast, and the root stays
    r = client.post("/fragment/sampler/root", headers=HX)
    assert r.status_code == 422 and s.patch.sampler_root == 60


def test_use_sets_the_root_as_one_undo_step_and_redraws_its_slider(tmp_path):
    client = _client(tmp_path)
    s = client.app.state.studio
    save_clip(tmp_path, "tone", _tone(330))  # E4 = 64
    _use(client, "tone")
    client.post("/fragment/patch", data={"sampler_root": "48"}, headers=HX)
    assert s.patch.sampler_root == 48
    page = client.get("/view/editor").text
    assert "detected E4" in page
    r = client.post("/fragment/sampler/root", headers=HX)
    assert r.status_code == 200 and "preview-ready" in r.headers["HX-Trigger"]
    assert s.patch.sampler_root == 64
    # the #patch form's root row comes back, or its next post undoes this
    assert 'id="row-sampler_root"' in r.text and "hx-swap-oob" in r.text
    client.post("/fragment/undo", headers=HX)
    assert s.patch.sampler_root == 48
    # not a sampler: refused
    s.patch = Patch()
    assert client.post("/fragment/sampler/root", headers=HX).status_code == 422


def test_resample_detects_too(tmp_path):
    """A resampled phrase goes through the same adopt: its root is either
    what the detector is sure of or the default, never something else."""
    client = _client(tmp_path)
    s = client.app.state.studio
    client.post("/fragment/sampler/resample", data={"source": "phrase"}, headers=HX)
    midi, confidence = sampler.sample_pitch(s.patch.sampler_sample)
    want = round(midi) if confidence >= 0.8 else 60
    assert s.patch.sampler_root == want


# --- slice markers: drag a chop's start -----------------------------------------


def _chopped_client(tmp_path, count: str = "8"):
    client = _client(tmp_path)
    save_clip(tmp_path, "tone", _tone(220, 1.0))
    _use(client, "tone")
    r = client.post("/fragment/sampler/chop", data={"mode": count}, headers=HX)
    return client, r


def _move(client, index, at):
    return client.post(
        "/fragment/sampler/slice",
        data={"index": str(index), "action": "move", "at": str(at)},
        headers=HX,
    )


def test_a_chop_is_its_own_undo_step(tmp_path):
    """Ctrl+Z after a chop unchops; it used to skip past the chop to the
    sound before the sampler (the step was pushed before the edit, when
    `push_undo_step` sees nothing moved and keeps nothing)."""
    client, _ = _chopped_client(tmp_path)
    s = client.app.state.studio
    assert s.patch.sampler_slices
    client.post("/fragment/undo", headers=HX)
    assert s.patch.osc1 == "sampler" and s.patch.sampler_slices == ""


def test_every_slice_start_is_a_focusable_marker(tmp_path):
    client, r = _chopped_client(tmp_path)
    assert r.text.count('class="slice-mark') == 8
    marks = r.text.split('class="slice-mark')[1:]
    third = marks[3]
    assert 'role="slider"' in third and 'tabindex="0"' in third
    assert 'data-index="3"' in third and 'data-at="0.375"' in third
    # it may go from the previous start to its own end, 10 ms short of each
    assert 'data-lo="0.26"' in third and 'data-hi="0.49"' in third
    assert 'style="left: 37.5%"' in third
    assert 'data-step="0.005"' in r.text  # 5 ms of this 1 s sample
    # unchopped: no markers
    r = client.post("/fragment/sampler/chop", data={"mode": "clear"}, headers=HX)
    assert "slice-mark" not in r.text


def test_a_dragged_marker_moves_its_start_and_the_neighbour_follows(tmp_path):
    client, _ = _chopped_client(tmp_path)
    s = client.app.state.studio
    before = sampler.parse_slices(s.patch.sampler_slices)
    r = _move(client, 3, 0.4)
    assert r.status_code == 200 and "preview-ready" in r.headers["HX-Trigger"]
    after = sampler.parse_slices(s.patch.sampler_slices)
    assert after[3].a == 0.4 and after[2].b == 0.4
    assert after[3].b == before[3].b and after[2].a == before[2].a
    untouched = [i for i in range(8) if i not in (2, 3)]
    assert [after[i] for i in untouched] == [before[i] for i in untouched]
    # the panel comes back with the marker where it now is
    assert 'data-at="0.4"' in r.text and 'id="sampler-panel"' in r.text
    # one undo step puts it back
    client.post("/fragment/undo", headers=HX)
    assert sampler.parse_slices(s.patch.sampler_slices) == before


def test_a_marker_is_clamped_to_its_neighbours_and_a_minimum_length(tmp_path):
    client, _ = _chopped_client(tmp_path)
    s = client.app.state.studio
    _move(client, 3, -5)  # past the previous slice's start
    sl = sampler.parse_slices(s.patch.sampler_slices)
    assert sl[3].a == 0.26 and sl[2].b == 0.26  # 0.25 + 10 ms of a 1 s sample
    _move(client, 3, 5)  # past its own end
    sl = sampler.parse_slices(s.patch.sampler_slices)
    assert sl[3].a == 0.49 and sl[3].b == 0.5
    _move(client, 0, -1)  # the first slice's start stops at the sample's start
    sl = sampler.parse_slices(s.patch.sampler_slices)
    assert sl[0].a == 0.0
    assert all(x.b - x.a >= 0.01 - 1e-9 for x in sl)  # none under 10 ms


def test_a_move_without_a_real_position_is_refused(tmp_path):
    client, _ = _chopped_client(tmp_path)
    s = client.app.state.studio
    before = s.patch.sampler_slices
    for data in (
        {"index": "3", "action": "move"},
        {"index": "3", "action": "move", "at": "x"},
        {"index": "3", "action": "move", "at": "nan"},
        {"index": "3", "action": "move", "at": "inf"},
    ):
        r = client.post("/fragment/sampler/slice", data=data, headers=HX)
        assert r.status_code == 422, data
    assert s.patch.sampler_slices == before
    _move(client, 99, 0.5)  # no such slice: nothing moves
    assert s.patch.sampler_slices == before


# --- the granular shape: the same sample as a cloud ----------------------------


def test_the_granular_shape_plays_the_sample_on_the_live_keys(tmp_path):
    """A pill away from the sampler: the same sample, its panel and its
    pitch tools stay, the cloud is drawn over the waveform, the chops and
    zones go (the sampler shape's alone). Its keys play live — the voice
    lays the engine's cloud (static/grain-worklet.js) over the sample as
    stored, `sampler_live` with `raw=1` — and the WAV still answers; its
    render key carries the grain fields only when they move."""
    client = _client(tmp_path)
    s = client.app.state.studio
    save_clip(tmp_path, "tone", _tone(220, 1.0))
    _use(client, "tone")
    r = client.post(
        "/fragment/patch",
        data={"osc1": "granular", "grain_pos": "0.4", "grain_spray": "0.3"},
        headers=HX,
    )
    assert r.status_code == 200
    assert s.patch.osc1 == "granular" and s.patch.grain_pos == 0.4
    page = client.get("/view/editor").text
    panel = page.split('id="sampler-panel"')[1].split('id="row-')[0]
    assert "sampler-svg" in panel and "sw-pos" in panel and "sw-spray" in panel
    assert "sw-grain" in panel and "Chop" not in panel and "＋ zone" not in panel
    assert "#row-grain_pos" in page and 'value="granular"' in page
    audio = client.app.state.svc.render("editor").audio()
    assert np.abs(audio).max() > 0.02
    pj = client.get("/patch.json?view=editor").json()
    assert pj["worklet_ok"] is True and pj["worklet_blockers"] == []
    assert pj["sampler_live"] == f"/sampler/live/{s.patch.sampler_sample}.bin?raw=1"
    assert client.get(pj["sampler_live"]).status_code == 200
    r = client.get("/note/A3.wav?view=editor")
    assert r.status_code == 200 and len(r.content) > 10_000
    # the grain fields left on a synth block nothing, and stay out of its key
    synth = replace(s.patch, osc1="saw")
    assert "grain_pos" not in blockers(synth)
    assert "grain_pos" in keyed_patch(s.patch)
    assert "grain_size" not in keyed_patch(s.patch)  # at its default
    # "use" the detected pitch works for the cloud too
    assert client.post("/fragment/sampler/root", headers=HX).status_code == 200


# --- the spectral shape: the same sample resynthesised ---------------------------


def test_the_spectral_shape_plays_the_sample_on_the_wav_path(tmp_path):
    """Another pill away: the same sample, its panel and pitch tools stay,
    the scan is drawn over the waveform (the position's line, what the scan
    crosses in a second), the chops and zones go. Its keys take the server
    WAV (`osc1` blocks, and every spectral field off its default:
    "default"; off the shape they block nothing), and its render key
    carries the spectral fields only when they move."""
    client = _client(tmp_path)
    s = client.app.state.studio
    save_clip(tmp_path, "tone", _tone(220, 1.0))
    _use(client, "tone")
    r = client.post(
        "/fragment/patch",
        data={"osc1": "spectral", "spectral_pos": "0.25", "spectral_scan": "0.5"},
        headers=HX,
    )
    assert r.status_code == 200
    assert s.patch.osc1 == "spectral" and s.patch.spectral_pos == 0.25
    page = client.get("/view/editor").text
    panel = page.split('id="sampler-panel"')[1].split('id="row-')[0]
    assert "sampler-svg" in panel and "sw-pos" in panel and "sw-scan" in panel
    assert "sw-grain" not in panel and "Chop" not in panel and "＋ zone" not in panel
    assert "#row-spectral_pos" in page and 'value="spectral"' in page
    audio = client.app.state.svc.render("editor").audio()
    assert np.abs(audio).max() > 0.02
    pj = client.get("/patch.json?view=editor").json()
    assert pj["worklet_ok"] is False
    assert pj["worklet_blockers"] == ["osc1", "spectral_pos", "spectral_scan"]
    assert pj["sampler_live"] is None
    r = client.get("/note/A3.wav?view=editor")
    assert r.status_code == 200 and len(r.content) > 10_000
    # the spectral fields left on a synth block nothing, and stay out of its key
    synth = replace(s.patch, osc1="saw")
    assert "spectral_pos" not in blockers(synth)
    assert "spectral_pos" in keyed_patch(s.patch)
    assert "spectral_timbre" not in keyed_patch(s.patch)  # at its default
    assert client.post("/fragment/sampler/root", headers=HX).status_code == 200


def test_the_scan_is_drawn_where_the_read_goes():
    from synthlab.studio import samplerview as sv

    sid = sampler.register(_tone(220, 2.0))
    base = Patch(osc1="spectral", osc2=None, sampler_sample=sid)
    c = sv.scan(replace(base, spectral_pos=0.25, spectral_scan=0.5))
    # a quarter in, a quarter of the 2 s sample crossed in the first second
    assert c["pos"] == 0.25 and not c["back"]
    assert c["spans"] == [(0.25, 0.25)]
    c = sv.scan(replace(base, spectral_pos=0.25, spectral_scan=-1.0))
    assert c["back"] and c["spans"] == [(0.0, 0.25)]  # held at the start
    looped = replace(base, sampler_loop="on", spectral_pos=0.75, spectral_scan=1.0)
    c = sv.scan(looped)  # the loop is the whole sample: round past its end
    assert [round(a, 6) for a, _ in c["spans"]] == [0.75, 0.0]
    assert sv.scan(replace(base, sampler_sample="")) is None
    assert sv.watch(base) != sv.watch(replace(base, spectral_scan=2.0))
