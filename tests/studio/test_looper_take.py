"""The looper's audio in hand (static/looptake.js; docs synths.md, "The
looper"), run under node: a take grown as it arrives, the ring behind "Keep
what I just played", which bars that is, half / double, the WAV — and a take
longer than a keys take through the server."""

# ruff: noqa: E501 (the harness is JavaScript)
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from synthlab.audio import wav_bytes
from synthlab.core import SR
from synthlab.studio import limits
from synthlab.studio.server import create_app

HX = {"HX-Request": "true"}
MODULE = Path("synthlab/studio/static/looptake.js").resolve()

HARNESS = r"""
require(process.argv[2]);
const { Take, Ring, phrase, half, twice, wav } = globalThis.synthlab.loopTake;
const ramp = (a, n) => Float32Array.from({ length: n }, (_, i) => a + i);
const t = new Take(3e6);
const start = t.L.length;
for (let at = 0; at < 2e6; at += 4096) t.put([ramp(at, 4096), ramp(-at, 4096)], 4096, at);
const short = new Take(5000);
for (let at = 0; at < 8192; at += 4096) short.put([ramp(at, 4096), ramp(at, 4096)], 4096, at);
const r = new Ring(10000, 500);
for (let at = 0; at < 25000; at += 1000) r.put([ramp(500 + at, 1000), ramp(500 + at, 1000)], 1000, at);
const cut = r.cut(20000, 3000)[0], early = r.cut(r.oldest - 10, 20)[0];
const line = (x) => Math.floor(x / 2 + 1e-6) * 2;
const notes = [[0.1, 0.4], [20.05, 20.5], [21, 21.5], [25.2, 26.05]];
(async () => {
  const w = new Uint8Array(await (await wav([Float32Array.of(0, 1, -1), Float32Array.of(0, 0.5, 2)], 48000)).arrayBuffer());
  console.log(JSON.stringify({
    start, got: t.got, right: t.L[1999999], grown: t.L.length, capped: [short.got, short.L.length, short.L[4999]],
    ring: [r.oldest, r.end, cut[0], cut[2999]], early: [early[9], early[10]],
    clock: phrase(notes, 2, line, 0, 0), free: phrase(notes, 2, null, 0, 0),
    want: phrase(notes, 2, line, 1, 0), lost: phrase(notes, 2, line, 0, 21),
    hair: phrase([[5, 5.5]], 2, null, 0, 5.1), none: phrase([], 2, line, 0, 0),
    half: half([ramp(0, 4), ramp(4, 4)]).map((x) => [...x]), twice: twice([ramp(0, 2)]).map((x) => [...x]),
    wav: [...w],
  }));
})();
"""


@pytest.fixture(scope="module")
def got(tmp_path_factory):
    if shutil.which("node") is None:
        pytest.skip("needs node")
    h = tmp_path_factory.mktemp("take") / "h.cjs"
    h.write_text(HARNESS, encoding="utf-8")
    out = subprocess.run(
        ["node", str(h), str(MODULE)],
        check=True,
        capture_output=True,
        text=True,
        timeout=60,
    )
    return json.loads(out.stdout)


def test_a_take_grows_and_stops_at_its_limit(got):
    assert got["start"] < 1e6  # nothing the size of the limit up front
    assert got["got"] >= 2e6 and got["right"] == 1999999
    assert got["grown"] <= 3e6
    assert got["capped"] == [5000, 5000, 4999]


def test_the_ring_holds_the_last_of_what_was_heard(got):
    assert got["ring"] == [15500, 25500, 20000, 22999]
    assert got["early"] == [0, 15500]  # silence where it holds none


def test_what_was_just_played_is_whole_bars_back_to_a_silence(got):
    assert got["clock"] == {"start": 20, "bars": 4}  # from the bar line, 3 -> 4
    assert got["free"] == {"start": 20.05, "bars": 4}  # from its first note
    assert got["want"]["bars"] == 1 and got["want"]["start"] >= 24
    assert got["lost"]["start"] == 22  # never from before the ring
    assert got["hair"]["start"] == 5  # a hair late keeps its first bar
    assert got["none"] is None


def test_half_double_and_the_wav(got):
    assert got["half"] == [[0, 1], [4, 5]] and got["twice"] == [[0, 1, 0, 1]]
    w = bytes(got["wav"])
    assert w[:4] == b"RIFF" and w[8:16] == b"WAVEfmt " and len(w) == 44 + 12
    pcm = np.frombuffer(w[44:], "<i2")
    assert pcm.tolist() == [0, 0, 32767, 16383, -32767, 32767]


def _take(client, seconds, **extra):
    n = int(seconds * SR)
    audio = np.column_stack([np.linspace(-0.2, 0.2, n)] * 2)
    bars = round(seconds / 2)  # 4/4 at 120
    return client.post(
        "/take/keys",
        files={"file": ("t.wav", wav_bytes(audio), "audio/wav")},
        data={"bpm": "120", "bars": str(bars), "notes": "[]", **extra},
        headers=HX,
    )


def test_a_looper_take_may_run_for_minutes(tmp_path):
    assert limits.MAX_LOOPER_SECONDS == 240
    with TestClient(create_app(data_dir=tmp_path)) as c:
        r = _take(c, 160, looper="1")
        assert r.status_code == 200, r.text[:300]
        assert "x-clip-name" in r.headers
