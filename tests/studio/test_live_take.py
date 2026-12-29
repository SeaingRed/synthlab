"""A live recording (⏺ 30s): everything heard, trimmed into a loop.

- `POST /take/live` keeps it with no notes, with both hands' notes (the
  other's by index) and each hand's sound, at most 30 s of it;
- `POST /take/live/cut` keeps exactly those samples (`livetake.cut`: the
  seam alone is touched, and livecut.js's `cut` is the same, sample for
  sample) at the tempo that makes them whole bars; the notes inside it land
  on the grid, the other hand's in a loop beside it;
- the Loops list shows the recording until a loop is cut from it, then the
  loop, whose ✂ Cut opens where it was cut;
- the cutter's first guess and its bars (livecut.js, under node).
"""

from __future__ import annotations

import io
import json
import shutil
import subprocess
import wave
from pathlib import Path
from urllib.parse import unquote

import numpy as np
import pytest
from fastapi.testclient import TestClient

from synthlab.studio import clips, keytakes, looplib, loops
from synthlab.studio.routes import livetake
from synthlab.studio.server import create_app

SR = 44100
NAME = "keys-20261224-101010"


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(data_dir=tmp_path)) as c:
        yield c


def _st(client):
    return client.app.state.studio


def _hx(view="editor") -> dict:
    return {"HX-Request": "true", "HX-Current-URL": f"http://testserver/view/{view}"}


def _wav(x: np.ndarray) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((x * 32767).astype("<i2").tobytes())
    return buf.getvalue()


def _noise(seconds: float) -> np.ndarray:
    return np.random.default_rng(3).uniform(-0.5, 0.5, (int(seconds * SR), 2))


def _record(client, seconds=5.0, notes=(), notes2=(), **over):
    data = {"name": NAME, "bpm": "120", "line": "0.5"}
    data |= {"notes": json.dumps(list(notes)), "notes2": json.dumps(list(notes2))}
    files = {"file": ("live.wav", _wav(_noise(seconds)), "audio/wav")}
    return client.post("/take/live", data=data | over, files=files, headers=_hx())


def _cut(client, **over):
    data = {"take": NAME, "a": "0.5", "b": "4.5", "bars": "2", "seam": "0.01"}
    return client.post("/take/live/cut", data=data | over, headers=_hx())


def _rows(client) -> list[dict]:
    return [r for r in looplib.rows(_st(client).data_dir) if r["kind"] != "lib"]


def _cutter(client, **params) -> dict:
    r = client.get("/fragment/live/cutter", params=params, headers=_hx())
    assert r.status_code == 200, r.text
    raw = r.text.split("data-cutter='")[1].split("'")[0]
    return json.loads(raw.replace("&#34;", '"'))


def test_a_recording_with_no_notes_is_kept_and_opens_the_cutter(client):
    r = _record(client)
    assert r.status_code == 200, r.text
    assert json.loads(r.headers["HX-Trigger"])["live-cut"] == {"take": NAME}
    d = _st(client).data_dir
    assert keytakes.read_meta(d, NAME)["live"] is True
    (row,) = _rows(client)
    assert row["kind"] == "take" and row["cut"] == NAME
    assert row["title"] == "Live recording" and row["shape"] == ""
    data = _cutter(client, take=NAME)
    assert data["line"] == 0.5 and data["notes"] == [] and data["at"] is None


def test_a_recording_is_at_most_thirty_seconds(client):
    _record(client, seconds=31.0)
    assert clips.seconds(_st(client).data_dir, NAME) == pytest.approx(30.0, abs=0.01)


def test_the_cut_is_the_recording_itself_at_the_tempo_that_makes_whole_bars(client):
    _record(client)
    r = _cut(client)
    assert r.status_code == 200, r.text
    d = _st(client).data_dir
    loop = loops.load(d, unquote(r.headers["X-Loop-Name"]))
    assert loop["key"]["bpm"] == 120.0 and loop["lane"]["bars"] == 2
    got, sr = clips.load_clip(d, loop["take"])
    raw, _ = clips.load_clip(d, NAME)
    a, n, x = SR // 2, 4 * SR, int(0.01 * SR)
    assert sr == SR and len(got) == n
    np.testing.assert_allclose(got[: n - x], raw[a : a + n - x], atol=1e-4)
    # the seam: its last sample is the one before the start
    np.testing.assert_allclose(got[-1], raw[a - 1], atol=1e-4)
    # one row: the loop, which opens the cutter where it was cut
    (row,) = _rows(client)
    assert row["kind"] == "loop" and row["cut"] == NAME and row["audio"] == loop["take"]
    at = _cutter(client, take=NAME, cut=loop["take"])["at"]
    assert at == {"a": 0.5, "b": 4.5, "seam": 0.01, "bars": 2}


def test_another_length_is_another_tempo_and_never_a_stretch(client):
    _record(client)
    r = _cut(client, b="4.2")
    d = _st(client).data_dir
    loop = loops.load(d, unquote(r.headers["X-Loop-Name"]))
    assert loop["key"]["bpm"] == pytest.approx(2 * 4 * 60 / 3.7, abs=0.001)
    assert clips.seconds(d, loop["take"]) == pytest.approx(3.7, abs=1e-3)


def test_the_notes_inside_the_cut_go_with_it(client):
    # beats at 120: one before the cut, one a beat into it, one past its end
    _record(client, notes=[[0, 0.5, 57, 0.8], [3, 1, 60, 0.7], [9.5, 0.4, 64, 1]])
    r = _cut(client)
    loop = loops.load(_st(client).data_dir, unquote(r.headers["X-Loop-Name"]))
    assert loop["played"] == [[2.0, 1.0, 60, 0.7]]
    assert loop["lane"]["cells"][0][:2] == ["C4", 8]


def test_both_hands_come_back_as_a_pair(client):
    s = _st(client)
    s.edit_hand(1)
    s.edit_hand(0)
    _record(client, notes=[[1, 1, 60, 0.7]], notes2=[[2, 1, 40, 0.7]])
    doc = keytakes.read_notes(s.data_dir, NAME)
    assert [doc["notes"][i][2] for i in doc["other"]] == [40]
    r = _cut(client)
    loop = loops.load(s.data_dir, unquote(r.headers["X-Loop-Name"]))
    two = loops.pair_of(s.data_dir, loop)
    assert [n[2] for n in loop["played"]] == [60]
    assert [n[2] for n in two["played"]] == [40] and two["take"] is None


def test_a_cut_that_cannot_be_a_loop_says_so_and_keeps_nothing(client):
    _record(client)
    for over in (
        {"bars": "16"},  # 960 bpm
        {"bars": "5"},
        {"a": "4", "b": "3"},
        {"b": "99"},
        {"a": "nan"},
        {"take": "gone"},
    ):
        assert _cut(client, **over).status_code == 422, over
    assert len(_rows(client)) == 1
    r = client.get("/fragment/live/cutter", params={"take": "x"}, headers=_hx())
    assert r.status_code == 422


NODE = """
const fs = require("fs");
globalThis.window = globalThis;
eval(fs.readFileSync(process.argv[2], "utf8"));
const c = JSON.parse(fs.readFileSync(process.argv[3], "utf8"));
const L = globalThis.synthlab.liveCut;
const chs = c.chs.map((d) => Float32Array.from(d));
console.log(JSON.stringify({
  cuts: c.cuts.map(([a, b, s]) => L.cut(chs, 1000, a, b, s).map((d) => [...d])),
  edges: L.edges([Float32Array.from(c.quiet)], 1000),
  first: c.first.map(([o, heard, secs, guess]) => L.firstCut(o, heard, secs, guess)),
}));
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node runs livecut.js")
def test_the_page_plays_the_cut_the_server_keeps(tmp_path):
    x = np.random.default_rng(1).uniform(-1, 1, (2000, 2))
    # inside, from the very start, past the end, a seam longer than half
    cuts = [(0.5, 1.5, 0.05), (0.0, 1.0, 0.02), (1.2, 2.4, 0.1), (0.3, 0.4, 0.25)]
    quiet = np.zeros(3000)
    quiet[500:2000] = 0.5
    o = {"bar_beats": 4, "bpm": 120, "line": None, "bpm_range": [40, 200]}
    o["bars"] = list(loops.GRID_BARS)
    first = [
        [o | {"line": 0.7}, [0.0, 9.9], 10.0, None],  # over a loop
        [o | {"line": 0.7}, [3.0, 6.5], 10.0, None],  # it began late
        [o, [1.0, 9.0], 12.0, None],  # nothing playing: what is heard
        [o, [1.0, 9.0], 12.0, 60],  # ... at the tempo the notes say
        [o, [0.2, 0.4], 0.5, None],  # shorter than any bar
    ]
    case = {"chs": x.T.tolist(), "cuts": cuts, "quiet": quiet.tolist(), "first": first}
    (tmp_path / "t.cjs").write_text(NODE, encoding="utf-8")
    (tmp_path / "c.json").write_text(json.dumps(case), encoding="utf-8")
    js = Path("synthlab/studio/static/livecut.js").resolve()
    run = subprocess.run(
        ["node", str(tmp_path / "t.cjs"), str(js), str(tmp_path / "c.json")],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
    )
    assert run.returncode == 0, run.stderr
    got = json.loads(run.stdout)
    for (a, b, seam), page in zip(cuts, got["cuts"], strict=True):
        kept = livetake.cut(x, 1000, a, b, seam)
        np.testing.assert_allclose(np.array(page).T, kept, atol=1e-6)
    assert got["edges"] == [0.5, 2.0]
    loop, late, plain, slow, tiny = got["first"]
    assert loop == {"a": 0.7, "b": pytest.approx(8.7), "bars": 4, "hold": True}
    assert late["a"] == pytest.approx(2.7) and late["bars"] == 2
    assert plain == {"a": 1.0, "b": 9.0, "bars": 4, "hold": False}
    assert slow["bars"] == 2
    assert tiny["bars"] == 1 and tiny["b"] - tiny["a"] == pytest.approx(1.2)
