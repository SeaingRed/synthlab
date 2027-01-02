"""Beside a song that plays, the keys keep its time and the Perform pads bend it.

Proves: a key struck in the Sound tab's frame while a ramped section plays is
given that section's tempo, its start and its kicks, and a synced rate of its
own; once the song stops the keys keep the loop's again; a pad held in the
frame bends the song itself (a tape stop silences it) and lets it go. Does not
prove what any of it sounds like.
"""

from __future__ import annotations

from tests.browser.test_assistant import use
from tests.studio.test_song_routes import song_dict

SPY = """() => {
  window.sent = [];
  const post = MessagePort.prototype.postMessage;
  MessagePort.prototype.postMessage = function (m, ...rest) {
    if (["clock", "noteOn"].includes(m?.type)) window.sent.push(m);
    return post.call(this, m, ...rest);
  };
}"""
SOUNDS = """() => synthlab.songClock().playing
  && !!synthlab.songClock().at(synthlab.getCtx().currentTime)"""


def _framed(studio, server):
    song = song_dict()
    song["sections"][0]["ramp"] = 90.0
    use(server, song)
    page = studio.page
    page.set_viewport_size({"width": 1920, "height": 1080})
    studio.open("song")
    page.evaluate("() => synthlab.inspect('t1', 'sound')")
    page.frame_locator(".dock-frame").locator("#pd-fx").wait_for()
    studio.quiet()
    frame = next(f for f in page.frames if f != page.main_frame)
    frame.wait_for_function("() => window.synthlab?.live && synthlab.pfx")
    return page, frame


def test_a_key_over_a_ramp_keeps_the_songs_time(studio, server):
    page, frame = _framed(studio, server)
    frame.evaluate(SPY)
    page.click("#song-play")
    page.wait_for_function(SOUNDS)
    frame.evaluate(
        """async () => {
          synthlab.ensureCtx();
          const p = await (await fetch("/patch.json?view=editor")).json();
          Object.assign(p, { lfo_sync: "1/4", mod_lfo_rate: p.bpm / 60 });
          const fx = { kind: "sidechain", depth: 0.5, attack: 0.01, release: 0.1,
            loop: 2, hits: [] };
          p.master = [fx];
          window.keys = await synthlab.live.start(p);
          keys.port.postMessage({ type: "noteOn", id: "k", freq: 220, vel: 1, p });
        }"""
    )
    frame.wait_for_function(
        "() => sent.some((m) => m.type === 'clock' && m.tempo?.kicks?.length)"
    )
    clock = frame.evaluate("() => sent.findLast((m) => m.type === 'clock').tempo")
    plan = page.evaluate("() => synthlab.songClock().plan.sections[0]")
    assert clock["to"] == 90.0 and clock["bpm"] == plan["bpm"] != 90.0
    assert clock["over"] == plan["cycle_bars"] * plan["bar_beats"]
    note = frame.evaluate("() => sent.find((m) => m.type === 'noteOn').p")
    low, high = sorted((90.0 / 60, plan["bpm"] / 60))
    assert low <= note["mod_lfo_rate"] <= high
    page.click("#song-stop")
    frame.evaluate(
        "() => keys.port.postMessage({ type: 'noteOn', id: 'j', freq: 330, vel: 1 })"
    )
    frame.wait_for_function(
        "() => sent.findLast((m) => m.type === 'clock').tempo === null"
    )


def test_a_pad_in_the_frame_bends_the_song(studio, server):
    page, frame = _framed(studio, server)
    page.click("#song-loop")
    page.wait_for_function(SOUNDS)
    studio.wait_sound()
    frame.locator("#pd-fx").click()
    pad = frame.locator("#pfx [data-pfx=tape]")
    pad.click(modifiers=["Shift"])  # latched
    page.wait_for_function("() => synthlab.pfx.held().includes('tape')")
    studio.wait_silence()
    assert page.evaluate("() => synthlab.songClock().playing")
    pad.click()
    page.wait_for_function("() => !synthlab.pfx.held().length")
    studio.wait_sound()
    # the frame goes with a pad down: the song is let go
    pad.click(modifiers=["Shift"])
    page.wait_for_function("() => synthlab.pfx.held().length === 1")
    page.evaluate("() => document.querySelector('.dock-frame').remove()")
    page.wait_for_function("() => !synthlab.pfx.held().length")
