"""A looper loop played another way, live (static/loopshape.js) and in the
song (studio/loopshape.py): the two make the same samples, an area does not
click where it comes round, and the set keeps shape and sound."""

# ruff: noqa: E501 (the harness is JavaScript)
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from synthlab.studio import looperset as ls
from synthlab.studio import loopshape as shp
from synthlab.studio import song_model as sm

MODULE = Path("synthlab/studio/static/loopshape.js").resolve()
SR = 8000
BPM = 120.0
BAR = 2 * SR

SHAPES = [
    {"a": a, "b": b, "dir": way, "speed": speed}
    for a, b in ((0.0, 1.0), (0.25, 0.5), (0.0, 0.3), (0.9, 1.0), (0.5, 0.5001))
    for way in shp.DIRS
    for speed in shp.SPEEDS
]

HARNESS = r"""
require(process.argv[2]);
const { cycle, clean, seconds } = globalThis.synthlab.loopShape;
const { x, sr, shapes } = JSON.parse(require("fs").readFileSync(0, "utf8"));
const f = Float32Array.from(x);
console.log(JSON.stringify(shapes.map((s) => { const y = cycle([f, f], sr, clean(s)); return { y: [...y[1]], s: seconds(f.length, sr, clean(s)) }; })));
"""


def test_the_page_and_the_song_make_the_same_samples(tmp_path):
    if shutil.which("node") is None:
        pytest.skip("needs node")
    h = tmp_path / "h.cjs"
    h.write_text(HARNESS, encoding="utf-8")
    x = np.random.default_rng(3).uniform(-0.5, 0.5, 4001).astype(np.float32)
    sent = json.dumps({"x": x.tolist(), "sr": SR, "shapes": SHAPES})
    run = subprocess.run(
        ["node", str(h), str(MODULE)],
        input=sent,
        check=True,
        capture_output=True,
        text=True,
        timeout=60,
    )
    loop = np.column_stack([x, x]).astype(np.float64)
    for shape, page in zip(SHAPES, json.loads(run.stdout), strict=True):
        song = shp.cycle(loop, SR, shp.clean_shape(shape))
        assert len(page["y"]) == len(song), shape
        assert page["s"] == pytest.approx(len(song) / SR), shape
        assert np.abs(np.array(page["y"]) - song[:, 1]).max() < 1e-6, shape


TAPE = r"""
require(process.argv[2]);
const { tape } = globalThis.synthlab.loopShape;
const { x, runs } = JSON.parse(require("fs").readFileSync(0, "utf8"));
const f = Float32Array.from(x);
console.log(JSON.stringify(runs.map(([offset, n, count, up]) => [...tape([f, f], offset, n, count, up)[1]])));
"""


def test_the_pages_tape_is_the_songs(tmp_path):
    if shutil.which("node") is None:
        pytest.skip("needs node")
    h = tmp_path / "t.cjs"
    h.write_text(TAPE, encoding="utf-8")
    x = np.random.default_rng(4).uniform(-0.5, 0.5, 3001).astype(np.float32)
    runs = [[0, 8000.0, 8100, True], [0, 1234.5, 1500, True]]
    runs += [[2999, 8000.0, 8000, False], [17, 1234.5, 1235, False]]
    run = subprocess.run(
        ["node", str(h), str(MODULE)],
        input=json.dumps({"x": x.tolist(), "runs": runs}),
        check=True,
        capture_output=True,
        text=True,
        timeout=60,
    )
    loop = np.column_stack([x, x]).astype(np.float64)
    for (offset, n, count, up), page in zip(runs, json.loads(run.stdout), strict=True):
        k = np.arange(count)
        song = shp.tape(loop, offset, k[k < n], n, up)[:, 1]
        assert np.abs(np.array(page)[: len(song)] - song).max() < 1e-6
        if up:  # and past it, the loop where it would have been
            assert (
                np.abs(np.array(page)[len(song) :] - x[k[k >= n] % 3001]).max() < 1e-6
            )


def _tone(hz, seconds=2.0):
    x = 0.5 * np.sin(2 * np.pi * hz * np.arange(int(seconds * SR)) / SR)
    return np.column_stack([x, x])


@pytest.mark.parametrize("way", shp.DIRS)
def test_an_area_comes_round_without_a_click(way):
    # cut where the tone is at its height: a bare cut steps by its full level
    loop = _tone(101.3)
    shape = {"a": 0.21234, "b": 0.6321, "dir": way, "speed": 1.0}
    y = shp.cycle(loop, SR, shape)
    twice = np.concatenate([y, y])[:, 0]
    natural = np.abs(np.diff(loop[:, 0])).max()
    assert np.abs(np.diff(twice)).max() < 1.6 * natural


def test_speed_moves_the_pitch_and_twice_does_not_fold():
    def peak(y):
        return np.argmax(np.abs(np.fft.rfft(y[:, 0]))) * SR / len(y)

    loop = _tone(500.0)
    assert peak(shp.cycle(loop, SR, shp.PLAIN | {"speed": 2.0})) == 1000
    assert peak(shp.cycle(loop, SR, shp.PLAIN | {"speed": 0.5})) == 250
    folded = shp.cycle(_tone(3000.0), SR, shp.PLAIN | {"speed": 2.0})
    assert np.sqrt((folded**2).mean()) < 0.01  # 6 kHz has no place at 8 kHz


# ---- in the set ------------------------------------------------------------------

SLOTS = json.dumps({"A": {"clip": "x", "bars": 2}})


def _plan(events, loop, bars=8):
    got, slots = ls.parse(json.dumps(events), SLOTS, bars)
    return ls.plan(got, slots, bars, BPM, 4.0, {"A": (loop, SR)})


def _play(bar=0, **more):
    return {"bar": bar, "slot": "A", "op": "play", "v": 1.0, **more}


def _noise(seed=1):
    return np.random.default_rng(seed).uniform(-0.5, 0.5, (2 * BAR, 2))


def test_a_loop_reshaped_as_it_sounds_stays_on_its_bar_line():
    loop, rev = _noise(), {"a": 0, "b": 1, "dir": "rev", "speed": 1}
    events = [_play(), {"bar": 2.5, "slot": "A", "op": "shape", "shape": rev}]
    audio = _plan(events, loop)[0]["takes"][0]["audio"]
    at, fade = int(2.5 * BAR), round(shp.SWAP_S * SR)
    assert np.array_equal(audio[:at], np.concatenate([loop, loop])[:at])
    back = np.tile(loop[::-1], (4, 1))  # still counted from bar 0
    assert np.array_equal(audio[at + fade :], back[at + fade : 8 * BAR])


def test_a_part_of_a_loop_goes_round_on_its_own():
    loop, part = _noise(), {"a": 0.25, "b": 0.75, "dir": "fwd", "speed": 1}
    audio = _plan([_play(shape=part)], loop)[0]["takes"][0]["audio"]
    assert np.array_equal(audio[: BAR - 100], loop[BAR // 2 :][: BAR - 100])
    assert np.array_equal(audio[:BAR], audio[BAR : 2 * BAR])


def test_the_sound_is_in_the_song_and_a_plain_one_costs_nothing():
    loop = _noise()
    plain = _plan([_play()], loop)[0]["takes"][0]["audio"]
    assert np.array_equal(plain, np.tile(loop, (4, 1)))
    hard = _plan([_play(fx={"pan": -100})], loop)[0]["takes"][0]["audio"]
    assert np.abs(hard[:, 1]).max() < 1e-9
    assert np.allclose(hard[:, 0], plain.sum(axis=1))
    dark = _plan([_play(fx={"tone": 30})], loop)[0]["takes"][0]["audio"]
    assert np.sqrt((dark**2).mean()) < 0.5 * np.sqrt((plain**2).mean())


def test_a_mute_is_silence_from_its_bar_and_all_muted_is_no_take():
    loop, mute = _noise(), {"muted": True}
    events = [_play(), {"bar": 4, "slot": "A", "op": "fx", "fx": mute}]
    audio = _plan(events, loop)[0]["takes"][0]["audio"]
    assert np.abs(audio[: 4 * BAR]).max() > 0.4
    assert np.abs(audio[4 * BAR + SR // 5 :]).max() < 1e-6
    assert _plan([_play(fx=mute)], loop)[0]["takes"] == []


def test_the_same_pass_through_a_sound_still_folds_into_repeats():
    parts = _plan([_play(fx={"pan": 40, "swing": 30, "pulse": 50})], _noise(), 32)
    assert [p["repeats"] for p in parts] == [4]


def test_a_dragged_low_pass_is_a_line_and_a_set_one_a_step():
    steps = [(0.0, shp.FX_PLAIN, False)]
    steps += [
        (b, shp.FX_PLAIN | {"tone": t}, True) for b, t in ((1.0, 80), (1.125, 60))
    ]
    bars = np.linspace(0, 2, 2 * BAR, endpoint=False)
    lane = shp._lane(steps, "tone", bars, SR)
    assert lane[BAR - 1] == pytest.approx(100, abs=0.1)  # held until it moved
    assert 66 < lane[int(1.0625 * BAR)] < 74  # half way along the drag
    assert lane[-1] == pytest.approx(60, abs=0.1)


def _stop(bar, **more):
    return {"bar": bar, "slot": "A", "op": "stop", **more}


def _step(x):
    return np.abs(np.diff(x[:, 0])).max()


def test_a_tape_start_lands_on_the_beat_and_a_tape_stop_runs_past_the_line():
    loop = _tone(200.0, 4.0)
    plain = _plan([_play(), _stop(4)], loop)[0]["takes"][0]["audio"]
    audio = _plan([_play(tape=1), _stop(4, tape=1)], loop)[0]["takes"][0]["audio"]
    assert np.array_equal(audio[BAR : 4 * BAR], plain[BAR : 4 * BAR])
    assert np.abs(audio[:400]).max() < 0.1  # from a standstill
    tail = audio[4 * BAR : 5 * BAR]
    assert np.abs(tail[: BAR // 2]).max() > 0.4 and np.abs(tail[-100:]).max() < 0.03
    assert not audio[5 * BAR :].any() and not plain[4 * BAR :].any()
    assert _step(audio) <= 1.05 * _step(loop)  # no click where they join


def test_a_tape_stop_goes_on_into_the_next_section():
    parts = _plan([_play(), _stop(8, tape=2)], _tone(200.0, 4.0), 16)
    after = parts[1]["takes"][0]["audio"]
    assert np.abs(after[:BAR]).max() > 0.4 and not after[2 * BAR :].any()


def test_a_loop_running_down_is_cut_by_what_comes_next():
    loop = _noise()
    audio = _plan([_play(), _stop(2, tape=2), _play(3)], loop)[0]["takes"][0]["audio"]
    assert np.array_equal(audio[3 * BAR : 5 * BAR], loop)
    cut = _plan([_play(), _stop(2, tape=2), _stop(3)], loop)[0]["takes"][0]["audio"]
    assert cut[2 * BAR : 3 * BAR].any() and not cut[3 * BAR :].any()


def test_a_loop_reshaped_on_its_first_bar_line_keeps_its_tape_start():
    half = {"a": 0, "b": 0.5}
    events = [_play(tape=1), {"bar": 0, "slot": "A", "op": "shape", "shape": half}]
    got = _plan(events, _noise())[0]["takes"][0]["audio"]
    want = _plan([_play(tape=1, shape=half)], _noise())[0]["takes"][0]["audio"]
    assert np.array_equal(got, want)


@pytest.mark.parametrize(
    "bad",
    [
        {"op": "shape"},
        {"op": "shape", "shape": {"a": 0.5, "b": 0.5}},
        {"op": "shape", "shape": {"dir": "up"}},
        {"op": "shape", "shape": {"speed": 3}},
        {"op": "shape", "shape": {"a": "Infinity"}},
        {"op": "fx", "fx": [1]},
        {"op": "fx", "fx": {"pan": "NaN"}},
        {"op": "play", "fx": None},
        {"op": "play", "tape": "Infinity"},
        {"op": "stop", "tape": []},
    ],
)
def test_a_way_of_playing_it_cannot_read_is_refused(bad):
    with pytest.raises(sm.SongError):
        ls.parse(json.dumps([{"bar": 0, "slot": "A", **bad}]), SLOTS, 8)
