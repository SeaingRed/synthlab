"""The arp on the grid (studio docs/loop-and-perform.md, "The arp on the
grid"): the grid arp's notes drawn over the chord (`arrange.arp_view`) are
the notes the loop plays — one walk, `_pattern_walk` — and a step is edited
by its notes (`POST /fragment/arp/step`)."""

from __future__ import annotations

import re
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from synthlab.studio import arppattern as ap
from synthlab.studio import arrange
from synthlab.studio.server import create_app
from synthlab.studio.state import Arrangement

HX = {"HX-Request": "true"}
TRIAD = Arrangement(
    bpm=120.0,
    bars=2,
    steps_per_bar=16,
    root="A1",
    scale_name="minor",
    cells=[["A2", 0], ["C3", 2], ["E3", 5]],
    velocities={"3": 0.5},
)


def pattern(**kw) -> dict:
    pat = ap.default()
    over = kw.pop("steps", None)
    if over is not None:
        pat["steps"] = [{**ap.STEP_DEFAULT, **o} for o in over]
    return {**pat, **kw}


def _drawn(arr) -> list[tuple]:
    """The view's hits as (start, pitch) in grid steps."""
    out = []
    for pitch, hits in arrange.arp_view(arr)["rows"].items():
        for h in hits:
            out.append((round(h["col"] + h["fx"] * h["span"], 2), pitch))
    return sorted(out)


def _played(arr) -> list[tuple]:
    step = arrange.bar_beats(arr) / arr.steps_per_bar
    tl = arrange._pattern_timeline(arrange._playing_steps(arr), arr, step, ())
    return sorted((round(at / step, 2), p) for at, _d, p, *_ in tl)


@pytest.mark.parametrize(
    "pat",
    [
        pattern(),
        pattern(rate="1/8T", mode="updown", oct=2),
        pattern(steps=[{"tr": 2}, {"on": False}, {"rep": 3}, {"gate": 0.3}]),
        pattern(steps=[{}, {}, {"tr": -1}], retrig="bar", rate="1/8"),
    ],
)
def test_the_notes_drawn_are_the_notes_played(pat):
    arr = replace(TRIAD, arp_mode="pattern", arp_pattern=pat, swing=0.2)
    assert _drawn(arr) == _played(arr)


def test_a_chancy_step_is_drawn_whole_and_marked():
    arr = replace(
        TRIAD, arp_mode="pattern", arp_pattern=pattern(steps=[{}, {"chance": 0.5}])
    )
    hits = [h for hs in arrange.arp_view(arr)["rows"].values() for h in hs]
    assert {h["i"] for h in hits if h["maybe"]} == {1}
    # every pass of step 1 drawn, though the loop rolls some away
    assert sum(h["i"] == 1 for h in hits) == sum(h["i"] == 0 for h in hits)


def test_no_view_without_a_pattern_of_its_own():
    assert arrange.arp_view(TRIAD) is None  # the arp off
    assert arrange.arp_view(replace(TRIAD, arp_mode="up")) is None
    held = pattern() | {"held": "plain"}
    assert (
        arrange.arp_view(replace(TRIAD, arp_mode="pattern", arp_pattern=held)) is None
    )


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(data_dir=tmp_path)) as c:
        yield c


def _st(client):
    s = client.app.state.studio
    s.arrangement = replace(TRIAD, arp_mode="pattern")
    return s


def _step(client, **data):
    return client.post("/fragment/arp/step", data=data, headers=HX)


def test_the_step_route_sets_one_field(client):
    s = _st(client)
    # A2 -> C3 in A minor: A, B, C — two tones up
    assert _step(client, i="1", **{"from": "A2", "to": "C3"}).status_code == 200
    assert ap.of(s.arrangement)["steps"][1]["tr"] == 2
    _step(client, i="1", **{"from": "C3", "to": "B2"})  # one back down
    assert ap.of(s.arrangement)["steps"][1]["tr"] == 1
    _step(client, i="0", gate="0.4")
    _step(client, i="2", on="0")
    _step(client, i="3", rep="3")
    _step(client, i="4", vel="7")  # a share: clamped to 1
    steps = ap.of(s.arrangement)["steps"]
    assert steps[0]["gate"] == pytest.approx(0.4)
    assert steps[2]["on"] is False and steps[3]["rep"] == 3 and steps[4]["vel"] == 1.0
    _step(client, i="2", on="1")
    assert ap.of(s.arrangement)["steps"][2]["on"] is True
    # a step past the pattern, or nothing to set: refused, nothing moved
    before = s.arrangement.arp_pattern
    assert _step(client, i="99", on="0").status_code == 422
    assert _step(client, i="0").status_code == 422
    assert _step(client, i="0", **{"from": "A2", "to": "nope"}).status_code == 422
    assert s.arrangement.arp_pattern == before


def test_the_switch_says_it_turns_the_arp_on_and_chord_puts_it_back(client):
    s = client.app.state.studio
    s.arrangement = replace(TRIAD, arp_mode="up")
    r = client.post("/fragment/arp/pattern", data={"action": "grid"}, headers=HX)
    assert s.arrangement.arp_mode == "pattern"
    assert "pattern" in r.headers.get("HX-Trigger", "") + r.text  # the toast says so
    # back to the mode it came from; a mode outside the list is refused
    client.post(
        "/fragment/arp/pattern", data={"action": "ungrid", "to": "bogus"}, headers=HX
    )
    assert s.arrangement.arp_mode == "pattern"
    client.post(
        "/fragment/arp/pattern", data={"action": "ungrid", "to": "up"}, headers=HX
    )
    assert s.arrangement.arp_mode == "up"
    # not on pattern (set by hand since): ungrid leaves it alone
    client.post(
        "/fragment/arp/pattern", data={"action": "ungrid", "to": "off"}, headers=HX
    )
    assert s.arrangement.arp_mode == "up"


def test_the_roll_draws_the_hits_and_the_strip(client):
    s = _st(client)
    s.arrangement = replace(
        s.arrangement,
        cells=[["A1", 0], ["C2", 2], ["E2", 5]],  # inside the roll's window
        arp_pattern=pattern(steps=[{}, {}, {}]),
    )
    html = client.get("/view/perform").text
    assert 'class="arp-hit' in html and 'data-i="2"' in html
    assert len(re.findall(r'class="arp-step[ "]', html)) == 3
    assert 'data-arp-edit="arp"' in html
    # the strip's controls are unnamed: nothing of it posts with #transport
    strip = html[html.index('class="arp-strip"') : html.index('class="arp-steps"')]
    assert " name=" not in strip
    s.arrangement = replace(s.arrangement, arp_mode="off")
    assert 'class="arp-hit' not in client.get("/view/perform").text
