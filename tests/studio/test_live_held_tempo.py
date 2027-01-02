"""A key held over a tempo ramp (studio docs/live-voice.md, "A tempo that
moves"): the live voice's synced LFOs keep the song's beat for as long as the
note is down, and a key played from a render is rendered at the song's tempo."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from synthlab.core import SR, note_to_hz
from synthlab.studio import fxlive, meter, voicetables, worklet
from synthlab.studio.server import create_app
from synthlab.studio.state import Arrangement
from synthlab.synth import Patch, at_bpm
from tests.studio.test_live_parity_corpus import HARNESS, WASM, WORKLET
from tests.studio.test_live_prerender import _setup

node = pytest.mark.skipif(shutil.which("node") is None, reason="node runs the voice")
KEYS = Path("synthlab/studio/static/keys.js")
TEMPO = Path("synthlab/studio/static/keytempo.js")
START = "v.port.onmessage({ data: on });"
BLOCK = "let n = Math.min(128, total - i);"
assert HARNESS.count(START) == HARNESS.count(BLOCK) == 1
CLOCKED = HARNESS.replace(
    START,
    """globalThis.currentTime = 0;
    if (job.clock) v.port.onmessage({ data: { type: "clock", t0: 0, ...job.clock } });
    """
    + START,
).replace(
    BLOCK,
    BLOCK
    + """
      globalThis.currentTime = i / 44100;
      if (job.stop && i >= job.stop) {
        v.port.onmessage({ data: { type: "clock", t0: 0, tempo: null } });
        job.stop = 0;
      }""",
)
SLOW = {"bpm": 90.0, "to": 90.0, "over": 8.0}
# a held sine whose level a 1/4 LFO swings, half to full
SWELL = Patch(
    osc1="sine", osc2=None, sub_level=0.0, noise_level=0.0, filter_type="none",
    attack=0.002, decay=0.01, sustain=1.0, release=0.05, osc1_level=0.5, lfo_sync="1/4",
    mod1_src="lfo", mod1_dst="osc1_level", mod1_amt=0.4,
)  # fmt: skip


def _play(tmp: Path, jobs: list[tuple[Patch, dict]], seconds: float, wasm: bool):
    n, specs = round(seconds * SR), []
    for i, (p, extra) in enumerate(jobs):
        made = {**p.to_json(), **worklet.voice_tables(), "sampler_live": None}
        specs.append(
            {"freq": note_to_hz("A3"), "vel": 1.0, "p": made, "gate": n, "total": n,
             "seeds": [7], "out": str(tmp / f"{i}.f32"), **extra}
        )  # fmt: skip
    (tmp / "jobs.json").write_text(json.dumps(specs), encoding="utf-8")
    (tmp / "h.cjs").write_text(CLOCKED, encoding="utf-8")
    (tmp / "tables.bin").write_bytes(voicetables.payload())
    cmd = ["node", str(tmp / "h.cjs"), str(WORKLET), str(tmp / "jobs.json"),
           str(tmp / "tables.bin"), *([str(WASM)] if wasm else [])]  # fmt: skip
    subprocess.run(cmd, check=True, timeout=120)
    ext = ".wasm" if wasm else ".js"
    return [
        np.fromfile(s["out"] + ext, dtype="<f4").reshape(2, -1)[0].astype(float)
        for s in specs
    ]


@node
@pytest.mark.parametrize("wasm", [False, True], ids=["js", "wasm"])
def test_a_voice_at_the_songs_tempo_is_the_patch_made_at_it(tmp_path, wasm):
    """Every kind of synced LFO, the stepped ones too: the keys' patch made at
    120 under a song at 90 plays what the same patch made at 90 plays."""
    base = SWELL.tweak(
        osc1="saw", filter_type="lowpass", cutoff=900.0, filter_lfo_depth=700.0,
        filter_lfo_shape="noise", filter_lfo_sync="1/8", lfo2_sync="1/8",
        lfo2_shape="noise", mod2_src="lfo2", mod2_dst="osc1_level", mod2_amt=0.2,
    )  # fmt: skip
    plain = base.tweak(mod1_src="none", mod2_src="none")  # the module's control pass
    jobs = []
    for p in (base, base.tweak(lfo_shape="noise"), plain):
        jobs.append((at_bpm(p, 120.0), {"clock": {"tempo": SLOW, "at": 120.0}}))
        jobs.append((at_bpm(p, 90.0), {}))
        jobs.append((at_bpm(p, 120.0), {}))
    got = _play(tmp_path, jobs, 2.0, wasm)
    for live, want, unpaced in zip(got[::3], got[1::3], got[2::3], strict=True):
        peak = np.max(np.abs(want))
        assert np.max(np.abs(unpaced - want)) > 0.1 * peak  # the tempo is heard
        assert np.max(np.abs(live - want)) < 1e-3 * peak


@node
@pytest.mark.parametrize("to", [60.0, 190.0])
def test_a_held_note_keeps_the_beat_of_a_ramp(tmp_path, to):
    arr = Arrangement(bpm=120.0, bars=2, ramp=[to, 8.0, 0.0])
    clock = meter.arr_clock(arr)
    seconds = clock.at(8.0)
    tempo = {"bpm": 120.0, "to": to, "over": 8.0}
    (x,) = _play(
        tmp_path,
        [(at_bpm(SWELL, 120.0), {"clock": {"tempo": tempo, "at": 120.0}})],
        seconds,
        False,
    )
    hop = 441
    t = (np.arange(len(x) // hop) + 0.5) * hop / SR
    level = np.sqrt(np.mean(x[: len(t) * hop].reshape(-1, hop) ** 2, axis=1))
    beats = np.array([clock.beat_at(s) for s in t])
    keep = (t > 0.1) & (t < seconds - 0.1)

    def like(cycles):
        return np.corrcoef(level[keep], np.sin(2 * np.pi * cycles[keep]))[0, 1]

    assert like(beats) > 0.99  # a cycle a beat, to the last one
    assert like(2.0 * t) < 0.7  # the rate it was struck at runs off


@node
def test_a_held_note_goes_back_to_the_loops_tempo(tmp_path):
    p = at_bpm(SWELL, 120.0)
    clock = {"tempo": SLOW, "at": 120.0}
    (x,) = _play(tmp_path, [(p, {"clock": clock, "stop": 2 * SR})], 4.0, False)
    hop = 441
    level = np.sqrt(np.mean(x.reshape(-1, hop) ** 2, axis=1))[205:395]
    turns = np.abs(np.fft.rfft(level - level.mean(), 4000))
    assert np.argmax(turns) * 100 / 4000 == pytest.approx(2.0, abs=0.1)  # 120 bpm


ENDS = """
globalThis.sampleRate = 44100; globalThis.currentTime = 0;
globalThis.AudioWorkletProcessor = class {
  constructor() { this.port = { onmessage: null, postMessage() {} }; } };
let Voice; globalThis.registerProcessor = (_n, c) => { Voice = c; };
const fs = require("fs"), { p, runs } = JSON.parse(fs.readFileSync(process.argv[3]));
for (const f of ["voice", "sampler", "grain"])
  (0, eval)(fs.readFileSync(process.argv[2] + "/" + f + "-worklet.js", "utf8"));
process.stdout.write(JSON.stringify(runs.map((r) => {
  const v = new Voice(), post = (data) => v.port.onmessage({ data });
  const out = [[new Float32Array(128), new Float32Array(128)]];
  const at = r.clocks.map((c) => ({ ...c }));
  let on = false;
  for (let i = 0; i * 128 < (r.end + 0.1) * 44100; i++) {
    globalThis.currentTime = i * 128 / 44100;
    while (at.length && at[0].t0 <= currentTime) post({ type: "clock", ...at.shift() });
    if (!on) post({ type: "noteOn", id: "k", freq: 220, vel: 1, p,
      ...(r.own ? { end: r.end } : {}) });
    on = true;
    if (!r.own && !r.off && currentTime >= r.end) {
      post({ type: "noteOff", id: "k" }); r.off = true; }
    v.process([], out);
  }
  return ["filter", "env3", "env4"].map((e) => v.T[e + "_release"]);
})));
"""


@node
@pytest.mark.parametrize("own", [True, False], ids=["arp", "key"])
def test_a_release_lasts_its_beats_from_where_the_note_ends(tmp_path, own):
    """An arp's note carries its own end (`end`), a key is let go: either way a
    synced release is the song's beats from there, over the ramp's end too, in
    the next pass at that one's tempo, and at the loop's once the song stops."""
    p = at_bpm(
        SWELL.tweak(
            release=0.3, filter_release_sync="1/4", env3_release_sync="1/16",
            env4_release=0.4,
        ),
        120.0,
    )  # fmt: skip
    clock = meter.arr_clock(Arrangement(bpm=120.0, bars=1, ramp=[60.0, 4.0, 0.0]))
    over = clock.at(4.0)
    ramp = {"t0": 0, "at": 120.0, "tempo": {"bpm": 120.0, "to": 60.0, "over": 4.0}}
    fast = {"t0": over, "at": 120.0, "tempo": {"bpm": 150.0, "to": 150.0, "over": 4.0}}
    stop = {"t0": 1.0, "at": 120.0, "tempo": None}
    late = over - 0.3
    runs = [
        {"end": 1.2, "clocks": [ramp]},
        {"end": late, "clocks": [ramp]},
        {"end": over + 0.2, "clocks": [ramp, fast]},
        {"end": 1.5, "clocks": [ramp, stop]},
        {"end": 1.5, "clocks": []},
    ]
    spec = {"p": p.to_json(), "runs": [{**r, "own": own} for r in runs]}
    (tmp_path / "e.cjs").write_text(ENDS, encoding="utf-8")
    (tmp_path / "e.json").write_text(json.dumps(spec), encoding="utf-8")
    cmd = [
        "node",
        str(tmp_path / "e.cjs"),
        str(WORKLET.parent),
        str(tmp_path / "e.json"),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=True, timeout=30)
    got = json.loads(res.stdout)

    def beats(n, t):
        return clock.at(clock.beat_at(t) + n) - t

    left = 4.0 - clock.beat_at(late)  # of the quarter, before the ramp ends
    near = {"abs": 0.004}  # the block a note ends on
    assert got[0] == pytest.approx([beats(1, 1.2), beats(0.25, 1.2), 0.4], **near)
    assert got[1][0] == pytest.approx(0.3 + (1 - left), **near)  # then 60 bpm
    assert got[2] == pytest.approx([0.4, 0.1, 0.4], **near)
    assert got[3] == pytest.approx([0.5, 0.125, 0.4])
    assert got[4] == got[3]
    assert got[0][0] > 0.6  # not the half second it was struck with


@pytest.fixture
def client(tmp_path):
    return TestClient(create_app(data_dir=tmp_path))


def test_a_rendered_key_is_made_at_the_songs_tempo(client):
    s = client.app.state.svc.state
    _setup(s, fx=[{"kind": "delay", "params": {"sync": 1, "mix": 0.5}}])
    s.patch = s.patch.tweak(lfo_sync="1/4", mod1_src="lfo", mod1_dst="osc1_level",
                            mod1_amt=0.5)  # fmt: skip
    own = client.get("/patch.json?view=editor").json()
    assert own["timed"] is True and "at_tempo" not in own
    keys = client.get("/note/keys.json?view=editor").json()
    assert keys == {"": own["note_key"], "2": own["layers"][0]["note_key"]}
    there = client.get("/note/keys.json?view=editor&tempo=75").json()
    assert there.keys() == keys.keys() and all(there[k] != keys[k] for k in keys)
    beside = client.get("/patch.json?view=editor&tempo=75").json()
    assert beside["at_tempo"] == {"bpm": 75.0, "keys": there}
    assert {**beside, "at_tempo": 0} == {**own, "at_tempo": 0}  # the live half stays
    for slot, q in (("", ""), ("2", "&layer=2")):
        r = client.get(f"/note/C4.wav?view=editor&bpm=75{q}")
        assert r.headers["x-patch-key"] == there[slot]
        mine = client.get(f"/note/C4.wav?view=editor{q}")
        assert mine.headers["x-patch-key"] == keys[slot] and mine.content != r.content
    # it is the render a session at that tempo makes
    at75 = client.get("/note/C4.wav?view=editor&bpm=75&layer=2").content
    s.arrangement = s.arrangement.__class__(**{**vars(s.arrangement), "bpm": 75.0})
    assert client.get("/note/C4.wav?view=editor&layer=2").content == at75
    assert client.get("/note/C4.wav?bpm=5").status_code == 422


def test_a_sound_with_nothing_synced_asks_for_nothing(client):
    _setup(client.app.state.svc.state, fx=[])
    assert client.get("/patch.json?view=editor").json()["timed"] is False
    s = client.app.state.svc.state
    a, b = (fxlive.note_keys(s, fxlive.key_lanes(s, "editor"), t) for t in (None, 77))
    assert a == b


SWAP = """
globalThis.window = { synthlab: {} };
globalThis.document = { addEventListener() {}, querySelector() { return null; } };
const fs = require("fs"), S = window.synthlab, asked = [], starts = [];
let now = 0, hold = null;
const param = () => ({ value: 1, setValueAtTime() {}, linearRampToValueAtTime() {},
  cancelScheduledValues() {}, setTargetAtTime() {} });
const part = (o) => ({ gain: param(), frequency: param(), connect(x) { return x; },
  disconnect() {}, ...o });
globalThis.BiquadFilterNode = globalThis.DynamicsCompressorNode = function () {
  return part(); };
const ctx = { state: "running", get currentTime() { return now; },
  createGain: () => part(),
  createBufferSource: () => part({ playbackRate: param(), stop() {},
    start(at, off) { starts.push(off ?? 0); } }),
  decodeAudioData: async () => ({ duration: 9, sampleRate: 44100 }) };
S.getCtx = S.ensureCtx = () => ctx; S.liveOut = () => part();
globalThis.fetch = async (url) => { asked.push(url);
  const bpm = new URL(url, "http://x").searchParams.get("bpm");
  return { ok: true, status: 200, arrayBuffer: async () => null,
    headers: { get: (h) => (h === "X-Loop" ? "2,8,8.5" : `k${bpm}`) } }; };
eval(fs.readFileSync(process.argv[2], "utf8"));
eval(fs.readFileSync(process.argv[3], "utf8"));
const tick = () => new Promise((r) => setTimeout(r, 5));
(async () => {
  S.setKeyPatch({ note_key: "knull", bpm: 120, sustain: 1 }, [], true, true);
  await S.playKey("C4", 1, { curve: 2 });
  now = 1.5; S.setKeyTempo(100, { "": "k100" }, false); await tick();
  now = 3.0; S.setKeyTempo(75, { "": "k75" }, false); await tick();
  S.setKeyTempo(75, { "": "k75" }, false); await tick(); // nothing moved
  const steps = [null, { bpm: 97.3, moving: false }, { bpm: 96.5, moving: true },
    { bpm: 97.3, moving: true }, { bpm: 103, moving: true }].map(S.stepOf);
  process.stdout.write(JSON.stringify({ asked, starts, steps }));
  process.exit(0);
})();
"""


@node
def test_a_held_render_moves_on_at_the_same_beat(tmp_path):
    (tmp_path / "s.cjs").write_text(SWAP, encoding="utf-8")
    cmd = ["node", str(tmp_path / "s.cjs"), str(KEYS), str(TEMPO)]
    res = subprocess.run(cmd, capture_output=True, text=True, check=True, timeout=30)
    got = json.loads(res.stdout)
    assert [("bpm=" in u) and u.split("bpm=")[1] for u in got["asked"]] == [
        False, "100", "75"]  # fmt: skip
    # 1.5 s at 120 is 3 beats: 1.8 s in at 100. 1.5 s later it is at 3.3 s (5.5
    # beats), 4.4 s in at 75
    assert got["starts"] == pytest.approx([0, 1.8, 4.4])
    none, still, *moving = got["steps"]
    assert none is None and still == 97.3
    assert moving[0] == moving[1] != moving[2]  # steps of 2 %
    assert all(
        abs(a - b) / b < 0.0101 for a, b in zip(moving, (96.5, 97.3, 103), strict=True)
    )
