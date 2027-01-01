"""Idle controls (paramui.idle): a panel control the engine cannot hear
under the patch's other settings is drawn idle with why (otherwise a
section such as Character seems not to work at times): unison detune
and stereo spread do nothing with one voice, glide nothing on a phrase
without slides. The rule is `params.live`, the breeder's own; this holds
the reasons and the page to it."""

from __future__ import annotations

import json
import re
from dataclasses import replace
from pathlib import Path

from fastapi.testclient import TestClient

from synthlab import studio
from synthlab.params import GENES, live
from synthlab.studio.audition import PHRASES, has_slides
from synthlab.studio.paramui import (
    _IDLE_HAND,
    HIDDEN_BY_TYPE,
    IDLE_WHY,
    PARAM_GROUPS,
    idle,
)
from synthlab.studio.server import create_app
from synthlab.synth import Patch

ED = {"HX-Current-URL": "http://testserver/view/editor", "Origin": "http://testserver"}


def test_idle_is_the_engines_own_rule_with_a_reason():
    shown = {spec.name for _, specs in PARAM_GROUPS for spec in specs}
    for p in (
        Patch(),
        Patch(unison=3, osc2="saw", vibrato_depth=0.3),
        Patch(osc1="square"),
    ):
        got = idle(p)
        heard = live(p)
        # a gene the engine's rule leaves out, or a hand-made field idle by
        # a rule of its own (oscillator 3 at level 0: `_IDLE_HAND`)
        hand = {n for names, _rule, _why in _IDLE_HAND for n in names}
        assert all(
            n in shown and (n in GENES and n not in heard or n in hand) for n in got
        )
        # every idle control says why — never the bare fallback for these
        assert all(got[n] == IDLE_WHY[n] for n in got if n in IDLE_WHY)
    one, five = idle(Patch(unison=1)), idle(Patch(unison=5))
    assert one["unison_detune"] == "needs 2 or more unison voices"
    assert "unison_detune" not in five and "unison_spread" not in five
    assert "pwm_depth" not in idle(Patch(osc1="square"))
    # oscillator 3: idle while its level is 0, heard once it rises
    assert idle(Patch())["osc3_semi"] == "oscillator 3's level is 0"
    assert "osc3_level" not in idle(Patch())  # the on-ramp: a dial at 0
    assert "osc3_semi" not in idle(Patch(osc3_level=0.3))


def test_glide_is_idle_only_on_a_phrase_without_slides():
    assert [k for k in PHRASES if has_slides(k)] == ["riff"]
    p = Patch(glide=0.2)
    assert "glide" in idle(p, phrase_slides=False)
    assert "glide" not in idle(p, phrase_slides=True)
    assert "glide" not in idle(Patch(glide=0.0), phrase_slides=False)


def test_the_panel_draws_them_and_an_edit_names_them_again(tmp_path):
    client = TestClient(create_app(data_dir=tmp_path))
    s = client.app.state.studio
    s.patch = replace(s.patch, unison=1)
    page = client.get("/view/editor").text
    row = page[
        page.index('id="row-unison_detune"') - 200 : page.index(
            'id="row-unison_detune"'
        )
        + 400
    ]
    assert "data-idle" in row and "no effect now: needs 2 or more unison voices" in row
    # an edit that gives it voices: the response says it is no longer idle
    r = client.post("/fragment/patch", data={"unison": "4"}, headers=ED)
    assert r.status_code == 200
    trig = json.loads(r.headers["HX-Trigger"])
    assert "preview-ready" in trig and "unison_detune" not in trig["patch-idle"]


def test_a_row_its_type_does_not_read_is_gone_and_the_pick_stays():
    css = (Path(studio.__file__).parent / "static" / "style.css").read_text("utf-8")
    rule = css[css.index("paramui.HIDDEN_BY_TYPE") :]
    rule = rule[rule.index("*/") : rule.index("}")]
    assert "display: none" in rule
    assert set(re.findall(r"#row-(\w+)", rule)) == set(HIDDEN_BY_TYPE)
    # the menus that bring a row back are never of them
    assert not {"filter_type", "osc1", "osc2"} & set(HIDDEN_BY_TYPE)

    def gone(**kw) -> set[str]:
        return set(idle(Patch(**kw))) & set(HIDDEN_BY_TYPE)

    filt = {"cutoff", "resonance", "key_track", "filter_env"}
    warp = {f"osc1_{w}" for w in ("warp", "warp_amt", "warp2", "warp2_amt")}
    assert filt <= gone(filter_type="none")
    assert not filt & gone(filter_type="lowpass")
    assert warp <= gone(osc1="fm") and not warp & gone(osc1="saw")
    assert {"osc2_octave", "osc2_detune"} <= gone(osc2="noise")
    assert not {"osc2_octave", "osc2_detune"} & gone(osc2="saw")
    # a hard-synced oscillator 2 takes no warp
    assert "osc2_warp" in gone(osc2="saw", osc2_sync="on")
    # drift is its own switch: at 0 it is not idle
    assert "drift" not in idle(Patch())
