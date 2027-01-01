"""The looper played (docs synths.md, "The looper"): keep what was just
played, record one, change it, clear it and bring it back — with a real
keyboard, against the page's own objects."""

# ruff: noqa: E501 (the page's own JavaScript)
from __future__ import annotations

SLOT = "() => { const s = synthlab.looper.slots(); return s.map((x) => ({ bars: x.bars, on: x.on, clip: x.clip, len: x.buf?.duration || 0, notes: (x.notes || []).length, top: x.buf ? x.buf.getChannelData(0).reduce((a, v) => Math.max(a, Math.abs(v)), 0) : 0 })); }"


def _play(page, keys="adgk", hold=140, gap=60):
    for k in keys:
        page.keyboard.down(k)
        page.wait_for_timeout(hold)
        page.keyboard.up(k)
        page.wait_for_timeout(gap)


def _slot(page, i=0):
    return page.evaluate(SLOT)[i]


def _kept(page, i=0):
    page.wait_for_function(f"() => !!synthlab.looper.slots()[{i}].clip", timeout=15000)


def _act(page, name, slot=None):
    where = f'[data-slot="{slot}"] ' if slot else ""
    page.click(f'#looper {where}[data-looper="{name}"]')


def _open(studio):
    page = studio.open()
    page.locator(".view-head h1").click()
    studio.settle()
    page.click("#pd-looper")  # its tab at the keys
    page.wait_for_timeout(400)
    return page


def test_what_was_just_played_becomes_a_loop(studio):
    page = _open(studio)
    _play(page)
    page.keyboard.press("Alt+k")
    _kept(page)
    s = _slot(page)
    assert s["on"] and s["bars"] >= 1 and s["notes"] == 4, s
    assert s["top"] > 0.01
    # it starts where the first note did: sound within its first tenth
    head = page.evaluate(
        "() => { const d = synthlab.looper.slots()[0].buf, n = Math.round(d.sampleRate / 10);"
        " return d.getChannelData(0).subarray(0, n).reduce((a, v) => Math.max(a, Math.abs(v)), 0); }"
    )
    assert head > 0.01
    # a second phrase stacks as the next loop, on the first one's bars
    page.wait_for_timeout(300)
    _play(page, "sf")
    _act(page, "keepPlayed")
    _kept(page, 1)
    a, b = page.evaluate(SLOT)[:2]
    assert a["on"] and b["on"]
    assert b["notes"] == 2  # not the first phrase again
    bar = a["len"] / a["bars"]
    assert abs(b["len"] / b["bars"] - bar) < 1e-3


def test_record_until_stopped_then_change_it(studio):
    page = _open(studio)
    _act(page, "rec")
    page.wait_for_selector('#looper-rec[data-state="rec"]', timeout=8000)
    _play(page)
    _act(page, "rec")
    _kept(page)
    s = _slot(page)
    assert s["on"] and s["bars"] >= 1 and s["notes"] >= 3, s
    _act(page, "panel")
    page.wait_for_selector('[data-looper-panel="change"]:not([hidden])')
    page.click('#looper [data-tab="shape"]')
    _act(page, "twice")
    page.wait_for_function(f"() => synthlab.looper.slots()[0].bars === {s['bars'] * 2}")
    d = _slot(page)
    assert abs(d["len"] - 2 * s["len"]) < 1e-3 and d["on"]
    _kept(page)
    _act(page, "half")
    page.wait_for_function(f"() => synthlab.looper.slots()[0].bars === {s['bars']}")
    _kept(page)
    _act(page, "undoDub")
    page.wait_for_function(f"() => synthlab.looper.slots()[0].bars === {s['bars'] * 2}")
    # mute goes on round; clear, then back
    _act(page, "mute", "A")
    assert _slot(page)["on"]
    assert page.locator('#looper [data-slot="A"][data-muted]').count() == 1
    _act(page, "mute", "A")
    _act(page, "clear", "A")
    page.wait_for_function("() => !synthlab.looper.slots()[0].bars")
    _act(page, "unclear")
    page.wait_for_function(f"() => synthlab.looper.slots()[0].bars === {s['bars'] * 2}")


def test_a_set_length_stops_itself_and_plays_on(studio):
    page = _open(studio)
    page.select_option("#looper-len", "1")
    page.keyboard.press("Space")
    page.wait_for_selector('#looper-rec[data-state="rec"]', timeout=8000)
    _play(page, "ad")
    _kept(page)
    s = _slot(page)
    assert s["bars"] == 1 and s["on"]
    assert page.locator('#looper-rec[data-state=""]').count() == 1
    page.keyboard.press("Shift+Space")
    page.wait_for_function("() => !synthlab.looper.slots()[0].on")


def test_scenes_and_the_set_become_a_song(studio):
    page = _open(studio)
    _play(page)
    page.keyboard.press("Alt+k")
    _kept(page)
    page.click('#looper [data-scenes="add"]')
    page.wait_for_selector("#looper-scenes [data-scene]")
    n = len(studio.server.state.song["sections"])
    page.wait_for_timeout(2300)
    _act(page, "keep")
    page.wait_for_function("() => true")
    for _ in range(100):
        if len(studio.server.state.song["sections"]) > n:
            break
        page.wait_for_timeout(100)
    assert len(studio.server.state.song["sections"]) > n


def test_what_is_not_used_folds_and_opens(studio):
    page = _open(studio)
    assert not page.is_visible("#patchbay")
    page.locator("#panel-mod-matrix > legend .panel-name").click()
    page.wait_for_selector("#patchbay", state="visible")
    assert not page.is_visible("#row-osc2_level")
    assert not page.is_visible("#row-osc1_warp_amt")
    page.select_option("#row-osc1_warp select", index=1)
    page.wait_for_selector("#row-osc1_warp_amt", state="visible")
    assert not page.is_visible("#row-env3_attack")
