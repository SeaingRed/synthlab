"""Where a recording starts (recorder.js): a click played at a known time must
be found at that time in the take. MediaRecorder's own start event fires
60-80 ms after its first sample, and two of the recorders trusted it: 70 ms
out in the Song page's and the sampler's takes, 77 ms in a vocal take."""

import pytest

pytestmark = pytest.mark.browser

# a 2 ms click into `node` at context time `t`, and where one sits in a buffer (seconds)
HELPERS = """
  const S = window.synthlab; S.ensureCtx(); const c = S.getCtx(); await c.resume();
  const click = (node, t) => {
    const n = Math.round(0.002 * c.sampleRate), b = c.createBuffer(1, n, c.sampleRate);
    const s = c.createBufferSource();
    b.getChannelData(0).fill(0.8); s.buffer = b; s.connect(node); s.start(t);
  };
  const found = (b) =>
    b.getChannelData(0).findIndex((v) => Math.abs(v) > 0.2) / b.sampleRate;
  const quiet = () => { // a microphone with nothing but what is clicked into it
    const mic = c.createMediaStreamDestination();
    const hum = new ConstantSourceNode(c, { offset: 1e-5 });
    hum.connect(mic); hum.start();
    navigator.mediaDevices.getUserMedia = async () => mic.stream; window.__mic = mic;
    return mic;
  };
  const wait = (s) => new Promise((go) => setTimeout(go, s * 1000));
"""


def test_a_mic_take_knows_when_its_first_sample_was_heard(studio):
    """The song's mic takes and the sampler's: voice.js `capture`. The mic is a
    stream the page makes itself, so the click's time is known (and that
    stream is 10-20 ms late of its own, as a microphone is)."""
    page = studio.open("song")
    studio.settle()
    off = page.evaluate(
        "async () => {"
        + HELPERS
        + """
  const mic = quiet();
  await wait(0.2);
  const take = await S.voice.capture(c), t = c.currentTime + 0.3;
  click(mic, t); await wait(0.8);
  return found(await take.stop()) - (t - take.began);
}"""
    )
    assert abs(off) < 0.03, f"the take is {off * 1000:.0f} ms out"


def test_a_vocal_take_starts_on_its_bar_line(studio):
    """vocal.js: the voice through its chain, cut from the bar line it began on."""
    page = studio.open("song")
    studio.settle()
    page.locator("#vox-open").click()
    page.evaluate("async () => {" + HELPERS + " quiet(); }")
    page.locator("#vox-btn").click()
    page.wait_for_selector('#vox-btn[aria-pressed="true"]', timeout=15_000)
    off = page.evaluate(
        "async () => {"
        + HELPERS
        + """
  const line = c.currentTime + 0.6;
  const own = __mic.stream.getAudioTracks()[0].getSettings().latency || 0;
  const lag = S.outLatency() + own;
  S.isPlaying = () => true; S.nextBar = () => line;
  let form = null; S.send = async (url, f) => { form = f; };
  const out = S.vocal.out();
  document.getElementById("vox-rec").click();
  click(out, line + lag + 0.5); await wait(1.6);
  document.getElementById("vox-rec").click();
  while (!form) await wait(0.1);
  return found(await c.decodeAudioData(await form.get("file").arrayBuffer())) - 0.5;
}"""
    )
    assert abs(off) < 0.005, f"the take is {off * 1000:.0f} ms out"


def test_the_count_in_is_a_bar_of_the_loops_meter(studio):
    """In 3/4 three ticks, the last a beat before the take: it was always four,
    the fourth on the take's own first beat."""
    page = studio.open("song")
    studio.settle()
    at = page.evaluate(
        "async () => {"
        + HELPERS
        + """
  const at = [], real = OscillatorNode.prototype.start;
  OscillatorNode.prototype.start = function (t) {
    at.push(t); return real.call(this, t);
  };
  S.barBeats = () => 3;
  S.clicks.countIn(c, 100, 0.5);
  return at;
}"""
    )
    assert at == [98.5, 99.0, 99.5]


def test_an_arps_note_is_taken_at_the_time_it_sounds(studio):
    """The keys arp posts its notes up to 60 ms ahead: a Song take stamps them
    where they sound, not where they were posted (songrec.js)."""
    page = studio.open("song")
    studio.settle()
    due = page.evaluate(
        "async () => {"
        + HELPERS
        + """
  const real = S.onNoteOn; let due = null;
  S.onNoteOn = (midi, vel, at) => { due = at - c.currentTime; real(midi, vel, at); };
  S.piano.noteOn("arp:1", 60, 0.8, c.currentTime + 0.05);
  S.piano.noteOff("arp:1", c.currentTime + 0.1);
  return due;
}"""
    )
    assert 0.02 < due <= 0.05
