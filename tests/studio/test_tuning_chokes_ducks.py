"""A tuning, the choke groups and a long duck, in what is heard: the loop,
a cached loop, a song. Each was right on its own page and wrong somewhere
the sound went next (a tuned note was sent to the oscillator as a MIDI
number; a cached beat ignored a new choke; a duck stopped after 8 beats'
loops)."""

from dataclasses import replace

import numpy as np
import pytest

from synthlab import core
from synthlab.studio import fxlive, fxrack, render, schema, song_bridge
from synthlab.studio import song_model as sm
from synthlab.studio.render import RenderInputs, StemCache
from synthlab.studio.state import Arrangement, StudioState
from synthlab.synth import Patch, Synth

JUST = "Just Intonation"
P = Patch(osc1="sine", osc2="sine", osc2_level=0.0, sub_level=0.0)
RIFF = Arrangement(
    bpm=120.0,
    bars=1,
    steps_per_bar=16,
    cells=[["G3", 0], ["E4", 4], ["D4", 8]],
)


def _stems(arr, patch=P, parts=("synth",), cache=None, **kw) -> np.ndarray:
    inp = RenderInputs(patch=patch, arr=arr, parts=parts, **kw)
    out = render.render_stems(inp, cache=cache or StemCache())
    out = out[0] if isinstance(out, tuple) else out
    return sum(x for _, x in out)


def _hz(x: np.ndarray) -> float:
    """The loudest partial of a held tone, between its bins."""
    x = x.mean(axis=1) if x.ndim == 2 else x
    spec = np.abs(np.fft.rfft(x * np.hanning(len(x)), 1 << 19))
    k = int(np.argmax(spec))
    a, b, c = np.log(spec[k - 1 : k + 2])
    return (k + 0.5 * (a - c) / (a - 2 * b + c)) * core.SR / (1 << 19)


# --- tuning ----------------------------------------------------------------------


def test_a_tuned_note_sounds_at_its_tuned_pitch():
    want = core.note_to_hz("E4", JUST)
    assert abs(1200 * np.log2(want / core.note_to_hz("E4"))) > 10  # another pitch
    arr = replace(RIFF, cells=[["E4", s] for s in range(8)], tuning=JUST)
    assert _hz(_stems(arr)) == pytest.approx(want, rel=2e-4)
    assert _hz(Synth(P, tuning=JUST).note("E4", 1.0)) == pytest.approx(want, rel=2e-4)


WAYS = {
    "plain": ({}, {}, {}),
    "mono": ({}, {"voice_mode": "mono"}, {}),
    "legato": ({}, {"voice_mode": "legato", "glide": 0.05}, {}),
    "slides": ({"slides": [4, 8]}, {}, {}),
    "strum": ({"strum": 0.5}, {}, {}),
    "arp": ({"arp_mode": "up"}, {}, {}),
    "guitar": ({"guitar": {"pattern": "rock"}}, {}, {}),
    "nudged": ({"note_nudge": {"E4:4": 0.3}}, {}, {}),
    "drawn": ({}, {}, {"curves": {"cutoff": [[0.0, 0.2], [1.0, 0.9]]}}),
    "layer": (
        {"cells": []},
        {},
        {"layers": [{"patch": P.to_json(), "cells": [["E4", 0]], "gain": 1.0}]},
    ),
}


@pytest.mark.parametrize("way", WAYS)
def test_a_tuning_is_heard_however_the_notes_are_played(way):
    arr_kw, patch_kw, kw = WAYS[way]
    arr, patch = replace(RIFF, **arr_kw), replace(P, **patch_kw)
    tuned = replace(arr, tuning=JUST)
    cache = StemCache()
    before = _stems(arr, patch, cache=cache, **kw)
    assert np.abs(before).max() > 0.01
    warm = _stems(tuned, patch, cache=cache, **kw)  # after the untuned one
    cold = _stems(tuned, patch, **kw)
    n = min(len(before), len(cold))
    assert np.abs(before[:n] - cold[:n]).max() > 0.05
    np.testing.assert_array_equal(warm, cold)
    # still notes: as loud as before, not a tone past hearing
    assert np.std(cold) == pytest.approx(np.std(before), rel=0.2)


def test_the_keys_and_the_note_wav_play_the_tuning(tmp_path):
    s = StudioState(tmp_path)
    plain = fxlive.voices_key([], None)
    assert plain == fxlive.voices_key([], None, "12-TET")
    assert plain != fxlive.voices_key([], None, JUST)
    s.arrangement = replace(s.arrangement, tuning=JUST)
    assert fxlive.keys_arr(s).tuning == JUST


def test_a_song_carries_its_tuning_into_every_section(tmp_path):
    s = StudioState(tmp_path)
    s.arrangement = replace(RIFF)
    s.patch = P
    sid = s.loop_to_section("A")
    assert "tuning" not in s.song  # absent in 12-TET: no stored song moved
    song = schema.conform({**s.song, "tuning": JUST}, schema.nodes().SONG)
    assert song["tuning"] == JUST
    sec = next(x for x in song["sections"] if x["id"] == sid)
    assert sm.section_arrangement(song, sec).arr.tuning == JUST
    assert "tuning" not in schema.conform(
        {**song, "tuning": "12-TET"}, schema.nodes().SONG
    )


# --- chokes ----------------------------------------------------------------------

HATS = Arrangement(
    bpm=120.0, bars=1, drum_bars=1, cells=[], drums=[["ohat", 0], ["rim", 1]]
)
CHOKED = replace(HATS, drum_chokes={"ohat": "A", "rim": "A"})


def test_a_new_choke_is_heard_over_a_cached_beat():
    cache = StemCache()
    open_ = _stems(HATS, parts=("drums",), cache=cache)
    warm = _stems(CHOKED, parts=("drums",), cache=cache)
    assert np.abs(open_ - warm).max() > 0.01
    np.testing.assert_array_equal(warm, _stems(CHOKED, parts=("drums",)))


def test_a_beat_sent_to_a_song_keeps_its_chokes(tmp_path):
    s = StudioState(tmp_path)
    s.arrangement = replace(CHOKED)
    sid = s.loop_to_section("A")
    song = schema.conform(s.song, schema.nodes().SONG)
    drums = next(t for t in song["tracks"] if t["kind"] == "drums")
    assert drums["drum_chokes"] == CHOKED.drum_chokes
    assert song_bridge.kit_of(drums)["drum_chokes"] == CHOKED.drum_chokes
    sec = next(x for x in song["sections"] if x["id"] == sid)
    assert sm.section_arrangement(song, sec).arr.drum_chokes == CHOKED.drum_chokes


# --- ducks -----------------------------------------------------------------------


def _late_duck(master, bars, **kw) -> float:
    """How far a rack pulls the last bar of a held chord down (0..1)."""
    held = [["A3", i] for i in range(bars * 4)]
    arr = Arrangement(
        bpm=120.0,
        bars=bars,
        steps_per_bar=4,
        cells=held,
        cuts=[["A3", b * 4] for b in range(1, bars)],  # struck again each bar
        drums=[["kick", s] for s in (0, 4, 8, 12)],
        drum_bars=1,
    )
    x = _stems(arr, main_fx=master, **kw)
    bar = 2 * core.SR
    last = np.abs(x[(bars - 1) * bar : bars * bar]).max(axis=1)
    hop = core.SR // 50
    level = last[: len(last) // hop * hop].reshape(-1, hop).max(axis=1)
    return 1 - float(level.min() / level.max())


@pytest.mark.parametrize(
    "kind,params",
    [("sidechain", {"depth": 0.9}), ("pump", {"depth": 0.9})],
)
def test_a_duck_lasts_to_the_end_of_a_long_loop(kind, params):
    unit = [{"kind": kind, "params": params}]
    short, long_ = _late_duck(unit, 1), _late_duck(unit, 16)
    assert short > 0.4
    assert long_ == pytest.approx(short, abs=0.1)


@pytest.mark.parametrize("meter,steps", [("4/4", 16), ("3/4", 12), ("7/8", 14)])
def test_the_keys_duck_on_the_loops_own_kicks(meter, steps):
    arr = Arrangement(
        bpm=120.0,
        meter=meter,
        drum_bars=1,
        drum_steps=steps,
        drums=[["kick", 0], ["kick", steps // 2]],
    )
    unit = [{"kind": "sidechain", "params": {"depth": 0.9}}]
    (live,) = fxlive.live_chain(unit, arr, True)
    n = len(live["hits"])
    want = fxrack._kick_times(arr)
    assert live["hits"] == pytest.approx(want[:n])
    assert live["loop"] == pytest.approx(want[n] - want[0])


def test_a_song_tracks_sound_is_heard_at_the_songs_tempo(tmp_path):
    s = StudioState(tmp_path)
    s.arrangement = replace(RIFF)
    s.loop_to_section("A")
    s.song = {**s.song, "bpm": 90.0, "tuning": JUST}
    assert fxlive.keys_arr(s) is s.arrangement  # the loop's own keys
    synth = next(t["id"] for t in s.song["tracks"] if t["kind"] == "synth")
    assert s.edit_track(synth)
    arr = fxlive.keys_arr(s)
    assert (arr.bpm, arr.tuning) == (90.0, JUST)
    assert fxlive.keys_bpm(s) == 90.0
