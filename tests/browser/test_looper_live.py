"""A looper loop played another way as it sounds, and scenes of the whole mix
(docs synths.md, "Playing a loop live", "Scenes"), with a real pointer — and
the sound a slot is played through, Chrome's against the song's."""

# ruff: noqa: E501 (the page's own JavaScript)
from __future__ import annotations

import json

import numpy as np

from synthlab.studio import loopshape as shp
from tests.browser.test_looper import _act, _kept, _open, _play

STATE = """() => { const s = synthlab.looper.slots(); return s.map((x) => ({ on: x.on, level: x.level, at: x.at, shape: x.shape, fx: x.fx,
  len: x.src ? x.src.buffer.duration : 0, whole: x.buf?.duration || 0, live: x.live.length })); }"""


def _state(page, i=0):
    return page.evaluate(STATE)[i]


def _loop(page):
    _play(page)
    page.keyboard.press("Alt+k")
    _kept(page)


def _drag(page, selector, a, b):
    box = page.locator(selector).bounding_box()
    y = box["y"] + box["height"] / 2
    page.mouse.move(box["x"] + a * box["width"], y)
    page.mouse.down()
    page.mouse.move(box["x"] + (a + b) / 2 * box["width"], y, steps=4)
    page.mouse.move(box["x"] + b * box["width"], y, steps=4)
    page.mouse.up()


def _log(page):
    return page.evaluate("() => synthlab.looper.set().log")


def test_a_loop_is_played_another_way_as_it_sounds(studio):
    page = _open(studio)
    _loop(page)
    page.wait_for_timeout(2300)  # sounding, not waiting for its bar line
    was = _state(page)
    _drag(page, '#looper [data-slot="A"] .looper-well', 0.25, 0.5)
    page.wait_for_function("() => synthlab.looper.slots()[0].shape.a === 0.25")
    s = _state(page)
    assert s["on"] and s["at"] == was["at"], (was, s)  # the same bar line
    assert abs(s["shape"]["b"] - 0.5) < 1e-6
    assert abs(s["len"] - s["whole"] / 4) < 1e-3
    _act(page, "panel")
    page.click('#looper [data-way="rev"]')
    page.click('#looper [data-speed="0.5"]')
    s = _state(page)
    assert s["shape"]["dir"] == "rev" and abs(s["len"] - s["whole"] / 2) < 1e-3
    page.locator('#looper-area [data-edge="b"]').focus()
    page.keyboard.press("ArrowRight")
    assert _state(page)["shape"]["b"] > 0.5
    page.wait_for_timeout(200)
    level = page.evaluate(
        """async () => { const c = synthlab.getCtx(), a = c.createAnalyser(); a.fftSize = 32768; synthlab.getMix().connect(a);
        await new Promise((go) => setTimeout(go, 900)); const d = new Float32Array(a.fftSize); a.getFloatTimeDomainData(d); return Math.max(...d.map(Math.abs)); }"""
    )
    assert level > 0.005  # it is heard
    page.keyboard.press("ArrowRight")
    assert _state(page)["live"] <= 2  # the old ways are let go
    assert {e["op"] for e in _log(page)} >= {"play", "shape"}
    _act(page, "asRecorded")
    s = _state(page)
    assert s["len"] == s["whole"] and s["at"] == was["at"]


def test_a_scene_is_the_whole_mix_and_the_next_starts_as_its_copy(studio):
    page = _open(studio)
    _loop(page)
    page.wait_for_timeout(2300)
    page.click('#looper [data-scenes="add"]')
    page.click('#looper [data-scenes="add"]')
    assert page.locator("#looper-scenes [data-scene]").count() == 2
    page.evaluate(
        "() => synthlab.looper.shape(synthlab.looper.slots()[0], { dir: 'pong', speed: 2 })"
    )
    knob = page.locator('#looper [data-slot="A"] input[type="range"]')
    knob.evaluate(
        "(k) => { k.value = 0.4; k.dispatchEvent(new Event('input', { bubbles: true })); }"
    )
    _act(page, "mute", "A")
    page.click('#looper-scenes [data-scene="0"]')
    page.wait_for_selector('#looper-scenes [data-scene="0"][aria-pressed="true"]')
    one = _state(page)
    assert one["on"] and one["level"] == 1 and not one["fx"]["muted"], one
    assert one["shape"] == {"a": 0, "b": 1, "dir": "fwd", "speed": 1}
    page.wait_for_timeout(2300)
    page.click('#looper-scenes [data-scene="1"]')
    page.wait_for_selector('#looper-scenes [data-scene="1"][aria-pressed="true"]')
    two = _state(page)
    assert two["level"] == 0.4 and two["fx"]["muted"]
    assert two["shape"]["dir"] == "pong" and two["shape"]["speed"] == 2
    # every loop stopped is a pause: the scene still plays its loop after
    page.keyboard.press("Shift+Space")
    page.click('#looper-scenes [data-scene="1"]')
    page.wait_for_function("() => synthlab.looper.slots()[0].on")
    # what was heard is what the song gets
    log = _log(page)
    assert {"level", "fx", "shape"} <= {e["op"] for e in log}, log
    n = len(studio.server.state.song["sections"])
    page.wait_for_timeout(2300)
    _act(page, "keep")
    for _ in range(100):
        if len(studio.server.state.song["sections"]) > n:
            break
        page.wait_for_timeout(100)
    assert len(studio.server.state.song["sections"]) > n


def test_the_songs_sound_is_chromes(studio):
    """`loopshape.dress` against the same nodes in an OfflineAudioContext."""
    page = _open(studio)
    sr, n = 48000, 48000
    x = np.random.default_rng(5).uniform(-0.4, 0.4, (n, 2)).astype(np.float32)
    fx = shp.FX_PLAIN | {"pan": 30.0, "tone": 55.0, "swing": 60.0, "pulse": 80.0}
    got = page.evaluate(
        """async ([x, sr, fx]) => {
        const n = x[0].length, c = new OfflineAudioContext(2, n, sr), b = c.createBuffer(2, n, sr);
        x.forEach((d, i) => b.copyToChannel(Float32Array.from(d), i));
        const src = c.createBufferSource(), f = c.createBiquadFilter(), pan = c.createStereoPanner(), gate = c.createGain(), o = c.createOscillator(), pd = c.createGain(), gd = c.createGain();
        src.buffer = b; f.Q.value = -3; f.frequency.value = 45 * 500 ** (fx.tone / 100); pan.pan.value = fx.pan / 100;
        pd.gain.value = fx.swing / 100 * (1 - Math.abs(fx.pan / 100)); gd.gain.value = fx.pulse / 200; gate.gain.value = 1 - fx.pulse / 200; o.frequency.value = 2;
        o.connect(pd).connect(pan.pan); o.connect(gd).connect(gate.gain);
        src.connect(f).connect(pan).connect(gate).connect(c.destination); src.start(); o.start();
        const r = await c.startRendering(); return [0, 1].map((i) => [...r.getChannelData(i)]); }""",
        [x.T.tolist(), sr, fx],
    )
    ours = shp.dress(x.astype(np.float64), sr, [(0.0, fx, False)], 0, 0, 0.5)
    err = np.abs(np.array(got).T - ours).max()
    assert err < 2e-3, json.dumps({"err": float(err)})
