"""⏺ 30s in Chromium: what is recorded is what came out of the speakers,
and the cutter makes a loop of it (routes/livetake.py, liverec.js,
livecut.js).

The page's own output is recorded beside the recorder (after the limiter,
the volume at 1) and the clip kept is held to it, sample against sample —
the loop playing, keys over it. Nobody has listened.
"""

from __future__ import annotations

import base64
from urllib.parse import unquote

import numpy as np

from synthlab.studio import clips, keytakes, loops

# a second recorder on what goes to the speakers: S.heardOut() its samples
_SPY = """async () => {
  const S = window.synthlab, c = S.getCtx();
  await c.audioWorklet.addModule(S.worklet('looprec-worklet.js'));
  const n = new AudioWorkletNode(c, 'loop-rec', { numberOfInputs: 1,
    numberOfOutputs: 1, outputChannelCount: [1], channelCount: 2,
    channelCountMode: 'explicit' });
  S.getAnalyser().connect(n).connect(c.destination);
  const take = new S.loopTake.Take(c.sampleRate * 20);
  n.port.onmessage = ({ data: m }) => {
    if (m.chunk) { take.put(m.chunk, m.k, m.at); n.port.postMessage(
      { give: m.chunk }); }
    if (m.done != null) window.__out = take.L.slice(0, m.done);
  };
  n.port.postMessage({ arm: Math.round((c.currentTime + 0.05) * c.sampleRate),
    max: c.sampleRate * 20 });
  window.__stopOut = () => n.port.postMessage({ end: 0 });
}"""

_OUT = """() => { const b = new Uint8Array(window.__out.buffer); let s = '';
  for (let i = 0; i < b.length; i += 8192)
    s += String.fromCharCode(...b.subarray(i, i + 8192));
  return btoa(s); }"""


def _still(page, box) -> None:
    last, still = None, 0
    for _ in range(60):
        now = box.bounding_box()
        still = still + 1 if now == last else 0
        last = now
        if still >= 3:
            return
        page.wait_for_timeout(50)


def _play_keys(page, keys=("KeyD", "KeyG", "KeyF")) -> None:
    for k in keys:
        page.keyboard.down(k)
        page.wait_for_timeout(260)
        page.keyboard.up(k)
        page.wait_for_timeout(180)


def _handle(page, end: str):
    b = page.locator(f'#live-cutter [data-end="{end}"].cut-grip').bounding_box()
    return b["x"] + b["width"] / 2, b["y"] + 80


def _drag(page, end: str, dx: float) -> None:
    x, y = _handle(page, end)
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + dx, y, steps=6)
    page.mouse.up()


def _size(page) -> str:
    return page.locator('#live-cutter [data-cut-out="size"]').text_content()


def test_it_records_what_came_out_and_trims_into_a_loop(studio, server):
    page = studio.open("perform")
    page.locator(".view-head h1").click()
    page.evaluate(
        """() => { const v = document.getElementById('volume'); v.value = 1;
        v.dispatchEvent(new Event('input', { bubbles: true })); }"""
    )
    page.keyboard.press("Space")  # the loop
    page.wait_for_function("() => window.synthlab.isPlaying()")
    page.wait_for_timeout(700)
    page.evaluate(_SPY)
    page.hover("#live-rec")  # (what wires it: its limiter settles before the press)
    page.wait_for_timeout(300)
    page.click("#live-rec")
    page.wait_for_function(
        "() => document.getElementById('live-rec').textContent.startsWith('■')"
    )
    _play_keys(page)
    page.wait_for_timeout(3600)
    with page.expect_response("**/take/live") as answer:
        page.click("#live-rec")
    assert answer.value.ok, answer.value.text()
    page.evaluate("() => window.__stopOut()")
    page.wait_for_function("() => window.__out")
    name = unquote(answer.value.headers["x-clip-name"])
    d = server.data_dir
    meta = keytakes.read_meta(d, name)
    assert meta["live"] is True and "line" in meta
    assert len(keytakes.read_notes(d, name)["notes"]) == 3
    # like for like: the clip is the output, sample for sample
    out = np.frombuffer(base64.b64decode(page.evaluate(_OUT)), "<f4").astype(float)
    out = np.clip(out, -1, 1)  # as the device does
    kept, _sr = clips.load_clip(d, name)
    kept = kept[:, 0] if kept.ndim == 2 else kept
    n = min(len(kept), 3 * 44100)
    size = len(out) + n
    corr = np.fft.irfft(
        np.fft.rfft(out, size) * np.conj(np.fft.rfft(kept[:n], size)), size
    )
    at = int(np.argmax(corr[: len(out) - n]))
    diff = out[at : at + n] - kept[:n]
    assert np.abs(out).max() > 0.05
    assert np.sqrt(np.mean(diff**2)) < 0.002 * np.sqrt(np.mean(out**2))

    # the cutter: whole bars of the loop's tempo, from a bar line
    page.wait_for_selector("#live-cutter:popover-open .cut-path", state="attached")
    _still(page, page.locator("#live-cutter"))
    bpm = server.state.arrangement.bpm
    assert f"at {bpm:g} bpm" in _size(page)
    # hold off: the end cut back is another tempo; undo; hold: it slides
    page.click('#live-cutter [data-cut-do="hold"]')
    page.click('#live-cutter [data-cut-do="snap"]')
    was = _size(page)
    _drag(page, "b", -60)
    assert _size(page) != was
    page.keyboard.press("Control+z")
    assert _size(page) == was
    _drag(page, "a", 40)
    assert _size(page) != was
    # = the page's tempo: the end moves to whole bars of it
    page.click('#live-cutter [data-cut-do="page"]')
    assert f"at {bpm:g} bpm" in _size(page)
    # ▶ hear, and a trim while it plays goes on playing
    page.click('#live-cutter [data-cut-do="hear"]')
    page.wait_for_timeout(300)
    assert studio.level() > 1e-3
    assert not page.evaluate("() => window.synthlab.isPlaying()")  # not twice
    page.focus("#live-cutter [data-cut-wave]")
    page.keyboard.press("ArrowRight")
    page.wait_for_timeout(400)
    assert studio.level() > 1e-3
    page.keyboard.press("Space")
    pressed = page.locator('#live-cutter [data-cut-do="hear"]')
    assert pressed.get_attribute("aria-pressed") == "false"
    with page.expect_response("**/take/live/cut") as made:
        page.click('#live-cutter [data-cut-make=""]')
    assert made.value.ok, made.value.text()
    loop = loops.load(d, unquote(made.value.headers["x-loop-name"]))
    assert loop["key"]["bpm"] == bpm
    long = loop["lane"]["bars"] * 4 * 60 / bpm
    cut, sr = clips.load_clip(d, loop["take"])
    assert abs(len(cut) / sr - long) < 1e-3
    page.wait_for_selector("#live-cutter:not(:popover-open)", state="attached")


def test_from_silence_across_a_page_change_into_the_looper(studio, server):
    page = studio.open("perform")
    page.locator(".view-head h1").click()
    page.keyboard.press("Alt+e")
    page.wait_for_function(
        "() => document.getElementById('live-rec').textContent.startsWith('■')"
    )
    page.wait_for_timeout(500)
    _play_keys(page)
    studio.nav("editor")
    page.locator(".view-head h1, h1").first.click()
    _play_keys(page)
    with page.expect_response("**/take/live") as answer:
        page.keyboard.press("Alt+e")
    name = unquote(answer.value.headers["x-clip-name"])
    assert len(keytakes.read_notes(server.data_dir, name)["notes"]) == 6
    page.wait_for_selector("#live-cutter:popover-open .cut-path", state="attached")
    _still(page, page.locator("#live-cutter"))
    # the silence before the first note is already trimmed off
    x, _y = _handle(page, "a")
    assert x > page.locator("#live-cutter [data-cut-wave]").bounding_box()["x"] + 20
    with page.expect_response("**/take/live/cut") as made:
        page.click('#live-cutter [data-cut-make="looper"]')
    clip = unquote(made.value.headers["x-clip-name"])
    page.wait_for_function(
        "(c) => window.synthlab.looper.slots().some((s) => s.clip === c && s.on)",
        arg=clip,
    )
    page.wait_for_timeout(600)
    assert studio.level() > 1e-3
