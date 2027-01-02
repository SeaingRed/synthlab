"""Beside a song that plays, the keys keep its time and the Perform pads bend it.

Proves: a key struck in the Sound tab's frame while a ramped section plays is
given that section's tempo, its start and its kicks, and synced envelope times
of its own; a held key played from renders is fetched again as the tempo moves;
once the song stops the keys keep the loop's again; a pad held in the frame
bends the song itself (a tape stop silences it) and lets it go. Does not
prove what any of it sounds like.
"""

from __future__ import annotations

from tests.browser.test_assistant import use
from tests.studio.test_song_routes import SHORT, song_dict

SPY = """() => {
  window.sent = [];
  const post = MessagePort.prototype.postMessage;
  MessagePort.prototype.postMessage = function (m, ...rest) {
    if (["clock", "noteOn", "noteOff"].includes(m?.type)) window.sent.push(m);
    return post.call(this, m, ...rest);
  };
}"""
SOUNDS = """() => synthlab.songClock().playing
  && !!synthlab.songClock().at(synthlab.getCtx().currentTime)"""


def _framed(studio, server, **track):
    song = song_dict()
    song["tracks"][1].update(track)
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
          Object.assign(p, { lfo_sync: "1/4", mod_lfo_rate: p.bpm / 60,
            filter_attack_sync: "1/4", filter_attack: 60 / p.bpm,
            filter_release_sync: "1/4", filter_release: 60 / p.bpm });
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
    low, high = sorted((60 / 90.0, 60 / plan["bpm"]))
    assert low <= note["filter_attack"] <= high  # a beat of the song, struck here
    # its LFO the voice paces itself, told what its rates were resolved at
    told = frame.evaluate("() => sent.filter((m) => m.type === 'clock' && m.at)")
    keys_bpm = frame.evaluate(
        "async () => (await (await fetch('/patch.json')).json()).bpm"
    )
    assert told and all(m["at"] == keys_bpm for m in told)
    page.wait_for_timeout(700)
    frame.evaluate("() => keys.port.postMessage({ type: 'noteOff', id: 'k' })")
    off = frame.evaluate("() => sent.findLast((m) => m.type === 'noteOff').p")
    assert low <= off["filter_release"] <= high
    assert off["filter_release"] > note["filter_attack"]  # the song slowed meanwhile
    page.click("#song-stop")
    frame.evaluate(
        "() => keys.port.postMessage({ type: 'noteOn', id: 'j', freq: 330, vel: 1 })"
    )
    frame.wait_for_function(
        "() => sent.findLast((m) => m.type === 'clock').tempo === null"
    )


def test_a_held_rendered_key_follows_the_ramp(studio, server):
    """A chain with an offline unit: the keys are renders (`/note`)."""
    sound = {**SHORT, "sustain": 0.8, "lfo_sync": "1/4", "mod1_src": "lfo",
             "mod1_dst": "osc1_level", "mod1_amt": 0.5}  # fmt: skip
    page, frame = _framed(
        studio, server, patch=sound, fx=[{"kind": "compress", "params": {}}]
    )
    asked = []
    page.on("request", lambda r: asked.append(r.url) if "/note/" in r.url else None)
    page.click("#song-play")
    page.wait_for_function(SOUNDS)
    frame.wait_for_function("() => synthlab.keyTempo() > 0")
    frame.evaluate("""async () => {
      window.held = await synthlab.playKey("C4", 1, { curve: 2 });
      window.first = held.entry.bpm;
    }""")
    frame.wait_for_function("() => held.entry.bpm < first - 8")
    assert frame.evaluate("() => !held.done && held.src.loop")
    steps = {u.split("bpm=")[1] for u in asked if "/note/C4.wav" in u and "bpm=" in u}
    assert len(steps) >= 3
    frame.evaluate("() => synthlab.releaseKey(held, 0.05)")
    page.click("#song-stop")
    frame.wait_for_function("() => synthlab.keyTempo() === null")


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
