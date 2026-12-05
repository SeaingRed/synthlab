"""The looper's set as song sections (studio/looperset.py; studio
docs/song.md, "The looper's set"): each slot its own audio track, its loop
tiled over the bars it played, its level the take's gain or a gain lane."""

from __future__ import annotations

import json

import numpy as np
import pytest

from synthlab.studio import limits
from synthlab.studio import looperset as ls
from synthlab.studio import song_model as sm

SR = 8000
BPM = 120.0  # a 4/4 bar is 2 s


def _loop(bars: int, seed: int) -> np.ndarray:
    n = int(round(bars * 2.0 * SR))
    rng = np.random.default_rng(seed)
    return rng.uniform(-0.5, 0.5, (n, 2))


def _log(*events) -> str:
    return json.dumps(list(events))


def test_a_section_is_eight_bars_unless_that_would_pass_a_clip():
    assert ls.section_bars(120.0, 4.0) == 8  # 16 s
    assert ls.section_bars(60.0, 4.0) == 4  # 8 bars = 32 s > a clip's 30
    assert ls.section_bars(40.0, 7.0) == 2  # a 7-beat bar at 40: 10.5 s a bar


def test_parse_refuses_what_it_cannot_read():
    slots = json.dumps({"A": {"clip": "loop-a", "bars": 2}})
    with pytest.raises(sm.SongError):
        ls.parse("not json", slots, 8)
    with pytest.raises(sm.SongError):
        ls.parse(_log({"bar": 0, "slot": "Z", "op": "play", "v": 1}), slots, 8)
    with pytest.raises(sm.SongError):  # a slot the log plays has no loop
        ls.parse(_log({"bar": 0, "slot": "B", "op": "play", "v": 1}), slots, 8)
    with pytest.raises(sm.SongError):
        ls.parse(
            _log(*[{"bar": 0, "slot": "A", "op": "level", "v": 1}] * 5000), slots, 8
        )
    events, got = ls.parse(
        _log({"bar": 0, "slot": "A", "op": "play", "v": 3}), slots, 8
    )
    assert events[0]["v"] == 1.5  # a level is held to the take's gain range
    assert got == {"A": {"clip": "loop-a", "bars": 2}}


def test_a_loop_is_tiled_at_its_phase_with_silence_where_it_stopped():
    loop = _loop(2, 1)
    events = [
        {"bar": 1, "slot": "A", "op": "play", "v": 1.0},
        {"bar": 6, "slot": "A", "op": "stop"},
    ]
    parts = ls.plan(
        events, {"A": {"clip": "x", "bars": 2}}, 8, BPM, 4.0, {"A": (loop, SR)}
    )
    assert len(parts) == 1 and parts[0]["bars"] == 8
    (take,) = parts[0]["takes"]
    audio = take["audio"]
    bar = int(2.0 * SR)
    assert audio.shape == (8 * bar, 2)
    assert not audio[:bar].any()  # before it started
    assert np.array_equal(audio[bar : 3 * bar], loop)  # bars 1-2: its first pass
    assert np.array_equal(audio[3 * bar : 5 * bar], loop)  # bars 3-4: again
    assert np.array_equal(audio[5 * bar : 6 * bar], loop[:bar])  # bar 5: half a pass
    assert not audio[6 * bar :].any()  # stopped at bar 6


def test_the_same_pass_every_section_is_one_clip_and_a_repeat():
    loop = _loop(2, 2)
    events = [{"bar": 0, "slot": "A", "op": "play", "v": 0.8}]
    parts = ls.plan(
        events, {"A": {"clip": "x", "bars": 2}}, 32, BPM, 4.0, {"A": (loop, SR)}
    )
    assert len(parts) == 1 and parts[0]["repeats"] == 4  # 32 bars: 8 x 4
    (take,) = parts[0]["takes"]
    assert take["gain"] == pytest.approx(0.8) and take["points"] is None
    assert take["clip"].startswith("loop-a-")


def test_a_level_moved_inside_a_section_is_a_gain_lane():
    loop = _loop(1, 3)
    events = [
        {"bar": 0, "slot": "A", "op": "play", "v": 1.0},
        {"bar": 4, "slot": "A", "op": "level", "v": 0.5},
    ]
    parts = ls.plan(
        events, {"A": {"clip": "x", "bars": 1}}, 8, BPM, 4.0, {"A": (loop, SR)}
    )
    (take,) = parts[0]["takes"]
    assert take["gain"] == 1.0
    pts = take["points"]
    assert pts[0] == [0.0, 0.5] and pts[-1] == [1.0, 0.25]  # x1 then x0.5: v / 2
    assert any(abs(p[0] - 0.5) < 1e-6 and p[1] == 0.25 for p in pts)
    assert len(pts) <= 16


def test_two_slots_two_takes_and_a_silent_section_stays():
    a, b = _loop(2, 4), _loop(4, 5)
    events = [
        {"bar": 0, "slot": "A", "op": "play", "v": 1.0},
        {"bar": 8, "slot": "A", "op": "stop"},
        {"bar": 16, "slot": "B", "op": "play", "v": 1.0},
    ]
    slots = {"A": {"clip": "a", "bars": 2}, "B": {"clip": "b", "bars": 4}}
    parts = ls.plan(events, slots, 24, BPM, 4.0, {"A": (a, SR), "B": (b, SR)})
    assert [sorted(t["letter"] for t in p["takes"]) for p in parts] == [
        ["A"],
        [],
        ["B"],
    ]


def test_commit_adds_a_track_a_slot_and_sections_at_the_end():
    song = sm.new_song(BPM, "C", "minor")
    before = len(song["sections"])
    loop = _loop(2, 6)
    events = [
        {"bar": 0, "slot": "A", "op": "play", "v": 1.0},
        {"bar": 4, "slot": "A", "op": "level", "v": 0.5},
        {"bar": 8, "slot": "C", "op": "play", "v": 1.2},
    ]
    slots = {"A": {"clip": "a", "bars": 2}, "C": {"clip": "c", "bars": 2}}
    parts = ls.plan(events, slots, 16, BPM, 4.0, {"A": (loop, SR), "C": (loop, SR)})
    ids = ls.commit(song, parts, BPM, "4/4")
    assert len(song["sections"]) == before + len(ids) == before + 2
    names = {t["name"]: t for t in song["tracks"] if t["kind"] == "audio"}
    assert {"Loop A", "Loop C"} <= set(names)
    first = song["sections"][before]
    (take,) = first["audio"]
    assert take["track_id"] == names["Loop A"]["id"] and take["at_bar"] == 0
    lane = first["auto"][names["Loop A"]["id"]][0]
    assert lane["target"] == "gain"
    second = song["sections"][before + 1]
    gains = {t["track_id"]: t["gain"] for t in second["audio"]}
    assert gains[names["Loop C"]["id"]] == pytest.approx(1.2)
    # a second set reuses the slots' tracks
    ls.commit(song, parts, BPM, "4/4")
    assert sum(t["name"] == "Loop A" for t in song["tracks"]) == 1


def test_a_set_longer_than_a_song_is_refused_before_any_audio():
    loop = _loop(1, 7)
    events = [{"bar": 0, "slot": "A", "op": "play", "v": 1.0}]
    bars = int(limits.MAX_SONG_SECONDS / 2.0) + 1  # a 4/4 bar at 120 is 2 s
    with pytest.raises(sm.SongError, match="long"):
        ls.plan(
            events,
            {"A": {"clip": "x", "bars": 1}},
            bars,
            BPM,
            4.0,
            {"A": (loop, SR)},
            keep=lambda *a: pytest.fail("tiled"),
        )


def test_more_sections_than_a_song_holds_is_refused_as_it_goes():
    # a level moved every section: no two alike, so none fold into repeats
    loop = _loop(1, 8)
    n = limits.MAX_SECTIONS + 1
    events = [{"bar": 0, "slot": "A", "op": "play", "v": 1.0}] + [
        {"bar": 8 * k + 4, "slot": "A", "op": "level", "v": (k % 7) / 10 + 0.3}
        for k in range(n)
    ]
    kept = []
    with pytest.raises(sm.SongError, match="sections"):
        ls.plan(
            events,
            {"A": {"clip": "x", "bars": 1}},
            8 * n,
            200.0,
            4.0,
            {"A": (loop, SR)},
            keep=lambda *a: kept.append(a[0]),
        )
    assert len(kept) <= limits.MAX_SECTIONS + 1


def test_keep_takes_each_new_clip_once_and_parts_hold_no_audio():
    loop = _loop(2, 9)
    events = [{"bar": 0, "slot": "A", "op": "play", "v": 1.0}]
    kept = []
    parts = ls.plan(
        events,
        {"A": {"clip": "x", "bars": 2}},
        32,
        BPM,
        4.0,
        {"A": (loop, SR)},
        keep=lambda name, audio, sr: kept.append(name),
    )
    assert len(kept) == 1 and parts[0]["repeats"] == 4
    assert "audio" not in parts[0]["takes"][0]


def test_a_slot_recorded_again_tiles_each_loop_over_its_own_bars():
    # A played 2 bars of one loop, was cleared, then held another loop: the
    # play names the loop it started ("A", then "A2")
    first, second = _loop(1, 10), _loop(1, 11)
    events = [
        {"bar": 0, "slot": "A", "op": "play", "v": 1.0, "loop": "A"},
        {"bar": 2, "slot": "A", "op": "stop"},
        {"bar": 4, "slot": "A", "op": "play", "v": 1.0, "loop": "A2"},
    ]
    slots = {"A": {"clip": "a", "bars": 1}, "A2": {"clip": "a2", "bars": 1}}
    parts = ls.plan(events, slots, 8, BPM, 4.0, {"A": (first, SR), "A2": (second, SR)})
    (take,) = parts[0]["takes"]
    bar = int(2.0 * SR)
    assert np.array_equal(take["audio"][:bar], first)
    assert not take["audio"][2 * bar : 4 * bar].any()
    assert np.array_equal(take["audio"][4 * bar : 5 * bar], second)


def test_parse_keeps_a_plays_loop_and_refuses_one_it_lacks():
    slots = json.dumps({"A": {"clip": "a", "bars": 1}, "A2": {"clip": "b", "bars": 1}})
    log = _log({"bar": 0, "slot": "A", "op": "play", "v": 1, "loop": "A2"})
    events, got = ls.parse(log, slots, 8)
    assert events[0]["loop"] == "A2" and set(got) == {"A", "A2"}
    bad = _log({"bar": 0, "slot": "A", "op": "play", "v": 1, "loop": "A3"})
    with pytest.raises(sm.SongError):
        ls.parse(bad, slots, 8)
    with pytest.raises(sm.SongError):  # a loop key on another slot's letter
        ls.parse(_log({"bar": 0, "slot": "B", "op": "play", "loop": "A2"}), slots, 8)


def test_an_infinite_bar_is_refused_in_words():
    slots = json.dumps({"A": {"clip": "a", "bars": 1}})
    with pytest.raises(sm.SongError):
        ls.parse('[{"bar": Infinity, "slot": "A", "op": "play"}]', slots, 8)
    with pytest.raises(sm.SongError):
        ls.parse('[{"bar": 0, "slot": "A", "op": "play", "v": NaN}]', slots, 8)


def test_a_level_dragged_is_a_ramp_not_lost():
    # a fade over one bar, a change every 1/16: far more than a lane's points
    loop = _loop(1, 12)
    events = [{"bar": 0, "slot": "A", "op": "play", "v": 1.0}] + [
        {"bar": 2 + k / 16, "slot": "A", "op": "level", "v": 1.0 - k / 20}
        for k in range(1, 17)
    ]
    parts = ls.plan(events, {"A": {"clip": "x", "bars": 1}}, 8, BPM, 4.0,
                    {"A": (loop, SR)})  # fmt: skip
    (take,) = parts[0]["takes"]
    pts = take["points"]
    assert pts is not None and len(pts) <= limits.MAX_LANE_POINTS
    assert pts[0][1] == pytest.approx(0.5) and pts[-1][1] == pytest.approx(0.1)
    assert take["gain"] == 1.0


def test_a_set_holds_a_bounded_number_of_loops():
    held = {f"A{k}" if k > 1 else "A": {"clip": "a", "bars": 1}
            for k in range(1, ls.MAX_LOOPS + 2)}  # fmt: skip
    with pytest.raises(sm.SongError, match="loops"):
        ls.parse("[]", json.dumps(held), 8)
