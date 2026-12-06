"""The grand piano on the live keys (synthlab/kits/piano.py's live set,
GET /sampler/piano/<id>.bin, static/sampler-worklet.js; docs/engine.md,
"The grand piano").

The keys play a lighter set than a render: six layers spread over the
kit's, each sample cut to its register's tail and faded. It is sent as
int16. The worklet reads it as a zone map, and that read is held here to
the engine's own zone render of the same live set, sample for sample (to
the int16 grid). What this cannot hold: how it sounds (nobody has
listened), or how a long held low note feels when its tail fades early.
"""

from __future__ import annotations

import json
import shutil
import struct
import subprocess
from pathlib import Path

import numpy as np
import pytest

from synthlab import sampler
from synthlab.core import SR
from synthlab.kits import fetch, piano
from synthlab.synth import Patch
from tests.pianokit import RETUNED, SECONDS, hz, make_piano

pytest.importorskip("soundfile")
STATIC = Path("synthlab/studio/static").resolve()
needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node runs it")


@pytest.fixture
def grand(tmp_path, monkeypatch):
    root = make_piano(tmp_path / "piano", extras=True)
    monkeypatch.setenv(fetch.PIANO_ENV, str(root))
    monkeypatch.setattr(piano, "ready", lambda instrument="salamander": True)
    monkeypatch.setattr(piano, "extras_ready", lambda instrument="salamander": True)
    piano.forget()
    yield root
    piano.forget()


def _split(body: bytes):
    n = struct.unpack("<I", body[:4])[0]
    assert (4 + n) % 4 == 0
    meta = json.loads(body[4 : 4 + n])
    return meta, np.frombuffer(body[4 + n :], dtype="<i2")


# ---- the set ----------------------------------------------------------------
def test_six_layers_spread_over_the_kits():
    assert piano.live_layers(16) == (1, 4, 7, 10, 13, 16)
    assert piano.live_layers(3) == (1, 2, 3)


def test_a_live_source_rings_until_it_falls_60_db_then_fades():
    t = np.arange(4 * SR) / SR
    tone = np.sin(2 * np.pi * 220 * t) * np.exp(-t * 3)  # -60 dB at 2.30 s
    x = np.column_stack([tone, tone]).astype(np.float32)
    cut = piano._cut(x)
    want = np.log(1000) / 3
    assert len(cut) / SR == pytest.approx(want, abs=0.01)
    n = len(cut) - int(piano.FADE * SR)
    assert np.allclose(cut[:n], x[:n])  # untouched before the fade
    assert np.abs(cut[-1]).max() == pytest.approx(0.0, abs=1e-6)
    whole = np.column_stack([tone[:SR], tone[:SR]]).astype(np.float32)
    assert len(piano._cut(whole)) == SR  # a file that ends first: all of it


def test_a_live_source_is_the_whole_ring_of_its_file(grand):
    full, cut = sampler.get("piano/C4v3"), sampler.get("piano/C4v3@live")
    assert len(cut) == len(full)  # the stand-in never falls 60 dB in its file
    assert np.allclose(cut[: SR // 2], full[: SR // 2])
    assert cut[-1].max() == pytest.approx(0.0, abs=1e-6)
    assert sampler.get("piano/C4v3@other") is None


def test_the_payload_is_the_live_map_in_int16(grand):
    meta, data = _split(piano.live_payload("salamander"))
    assert meta["fmt"] == "i16" and meta["vgain"] and meta["ch"] == 2
    zones = piano.zones("salamander", live=True)
    assert len(meta["zones"]) == len(zones) == 6  # 2 notes x 3 layers
    assert [(z["lo"], z["vlo"], z["vhi"]) for z in meta["zones"]] == [
        (z.lo, z.vlo, z.vhi) for z in zones
    ]
    assert len(data) == 2 * sum(s["n"] for s in meta["sources"])
    # the first source, its left channel, is the engine's to the int16 grid
    n0 = meta["sources"][0]["n"]
    src, _ = sampler._whole_source(sampler.get(zones[0].sample), sampler.Settings())
    assert np.abs(data[:n0] / 32767 - src.buf[:n0, 0]).max() <= 1 / 32767


# ---- the worklet ------------------------------------------------------------
HARNESS = """
const fs = require("fs");
const job = JSON.parse(fs.readFileSync(process.argv[3], "utf8"));
globalThis.sampleRate = job.sr;
// the shipped module, as the worklet scope holds it (eval: a classic script)
eval(fs.readFileSync(process.argv[2] + "/sampler-worklet.js", "utf8"));
const sb = fs.readFileSync(job.payload), sn = sb.readUInt32LE(0);
const meta = JSON.parse(sb.subarray(4, 4 + sn).toString("utf8"));
const raw = sb.buffer.slice(sb.byteOffset + 4 + sn, sb.byteOffset + sb.length);
const data = meta.fmt === "i16" ? new Int16Array(raw) : new Float32Array(raw);
const m = globalThis.synthlabSampler.set("u", meta, data, job.sr);
const n = job.n, L = new Float32Array(n), R = new Float32Array(n);
const F = new Float64Array(64).fill(job.hz);
const o = new Float64Array(64), oR = new Float64Array(64);
const v = { sp: [], target: job.hz, n: 0, freq: job.hz, vel: job.vel, rr: 0 };
const P = { T: job.T, F, port: null };
for (let i = 0; i < n; i += 64) {
  const c = Math.min(64, n - i);
  globalThis.synthlabSampler.read(m, job.T, v, 0, F, o, oR, c, P);
  L.set(o.subarray(0, c), i); R.set(oR.subarray(0, c), i);
}
const both = [Buffer.from(L.buffer), Buffer.from(R.buffer)];
fs.writeFileSync(job.out, Buffer.concat(both));
"""


def _live(tmp_path, key: int, vel: float, tuning: str = "natural") -> np.ndarray:
    (tmp_path / "p.bin").write_bytes(piano.live_bytes("salamander", tuning))
    p = Patch(osc1="sampler", sampler_instrument="salamander", piano_tuning=tuning)
    job = {
        "sr": SR,
        "n": int(SECONDS * SR),
        "hz": hz(key),
        "vel": vel,
        "payload": str(tmp_path / "p.bin"),
        "T": {k: v for k, v in p.to_json().items() if k.startswith("sampler")},
        "out": str(tmp_path / "o.f32"),
    }
    (tmp_path / "job.json").write_text(json.dumps(job), encoding="utf-8")
    (tmp_path / "h.cjs").write_text(HARNESS, encoding="utf-8")
    cmd = ["node", str(tmp_path / "h.cjs"), str(STATIC), str(tmp_path / "job.json")]
    subprocess.run(cmd, check=True, timeout=120)
    raw = np.fromfile(tmp_path / "o.f32", dtype=np.float32).astype(np.float64)
    return raw.reshape(2, -1).T


def _engine(key: int, vel: float, tuning: str = "natural") -> np.ndarray:
    n = int(SECONDS * SR)
    p = Patch(osc1="sampler", sampler_instrument="salamander", piano_tuning=tuning)
    st = sampler.Settings.of(p, vel)
    zones = piano.zones("salamander", live=True, tuning=tuning)
    return sampler._render_zones(np.full(n, hz(key)), n, SR, st, zones, hz(key))


@needs_node
@pytest.mark.parametrize(
    "key, vel, tuning",
    [
        (60, 1.0, "natural"),
        (61, 0.69, "natural"),
        (22, 0.3, "natural"),
        (58, 0.12, "natural"),
        (61, 0.69, "retuned"),
        (22, 0.3, "retuned"),
    ],
)
def test_the_worklet_plays_the_engines_live_map(grand, tmp_path, key, vel, tuning):
    want, got = _engine(key, vel, tuning), _live(tmp_path, key, vel, tuning)
    assert np.abs(want).max() > 0.05
    assert np.abs(got - want).max() <= 2e-4 * np.abs(want).max() + 1e-4


# ---- the wire ---------------------------------------------------------------
def test_patch_names_the_live_set_once_the_piano_is_here(grand, monkeypatch):
    p = Patch(osc1="sampler", sampler_instrument="salamander")
    url = sampler.live_url(p)
    assert url == f"/sampler/piano/salamander.bin?rev={piano.LIVE_REV}"
    assert sampler.live_ok(p)
    monkeypatch.setattr(piano, "ready", lambda instrument="salamander": False)
    assert sampler.live_url(p) is None and not sampler.live_ok(p)
    assert (
        sampler.live_url(
            Patch(
                osc1="sampler", sampler_instrument="salamander", sampler_mode="formant"
            )
        )
        is None
    )


def test_the_route_serves_it_built_once(grand, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from synthlab.studio.app import create_app

    client = TestClient(create_app(data_dir=tmp_path / "data"))
    r = client.get(f"/sampler/piano/salamander.bin?rev={piano.LIVE_REV}")
    assert r.status_code == 200 and "immutable" in r.headers["cache-control"]
    assert r.content == piano.live_payload("salamander")
    built = []
    monkeypatch.setattr(piano, "live_payload", lambda i: built.append(i) or b"")
    assert client.get("/sampler/piano/salamander.bin").content == r.content  # from disk
    assert not built
    assert client.get("/sampler/piano/nope.bin").status_code == 404
    monkeypatch.setattr(piano, "ready", lambda instrument="salamander": False)
    assert client.get("/sampler/piano/salamander.bin").status_code == 404


def test_the_page_reads_int16_and_hands_the_buffer_over():
    js = (STATIC / "livefx.js").read_text(encoding="utf-8")
    assert 'fmt === "i16"' in js and "Int16Array" in js
    # the piano's set (~420 MB) is held once: handed over whole, forgotten
    # by the page, and fetched again by a lane that found it gone
    assert "(smps.delete(url), d.data)" in js
    assert "!d.data.buffer.byteLength) return sampler(l, url, type, k)" in js


# ---- the retuned set ----------------------------------------------------------
def test_the_retuned_set_is_the_natural_one_with_its_cents(grand):
    meta_n, data_n = _split(piano.live_bytes("salamander"))
    meta_r, data_r = _split(piano.live_bytes("salamander", "retuned"))
    assert np.array_equal(data_n, data_r)  # the same samples, no second file
    assert {z["root"]: z["tune"] for z in meta_r["zones"]} == RETUNED
    assert {z["tune"] for z in meta_n["zones"]} == {0.0}
    assert not list((grand / "live").glob("*retuned*"))


def test_patch_names_the_retuned_set_while_the_extras_are_here(grand, monkeypatch):
    p = Patch(osc1="sampler", sampler_instrument="salamander", piano_tuning="retuned")
    url = sampler.live_url(p)
    assert url == f"/sampler/piano/salamander.bin?rev={piano.LIVE_REV}&tuning=retuned"
    monkeypatch.setattr(piano, "extras_ready", lambda instrument="salamander": False)
    assert sampler.live_url(p) is None and not sampler.live_ok(p)


def test_the_route_serves_the_retuned_set(grand, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from synthlab.studio.app import create_app

    client = TestClient(create_app(data_dir=tmp_path / "data"))
    r = client.get("/sampler/piano/salamander.bin?rev=1&tuning=retuned")
    assert r.status_code == 200 and r.content == piano.live_bytes(
        "salamander", "retuned"
    )
    assert client.get("/sampler/piano/salamander.bin?tuning=bent").status_code == 404
    monkeypatch.setattr(piano, "extras_ready", lambda instrument="salamander": False)
    assert client.get("/sampler/piano/salamander.bin?tuning=retuned").status_code == 404


# ---- the extras: the key-up noise and the string resonance ---------------------
UPS = """
const fs = require("fs");
const job = JSON.parse(fs.readFileSync(process.argv[3], "utf8"));
globalThis.sampleRate = job.sr;
eval(fs.readFileSync(process.argv[2] + "/sampler-worklet.js", "utf8"));
const sb = fs.readFileSync(job.payload), sn = sb.readUInt32LE(0);
const meta = JSON.parse(sb.subarray(4, 4 + sn).toString("utf8"));
const raw = sb.buffer.slice(sb.byteOffset + 4 + sn, sb.byteOffset + sb.length);
const S = globalThis.synthlabSampler;
const P = { ...S.set("u", meta, new Int16Array(raw), job.sr), extras: meta.extras };
const B = S.ups(P, job.T, job.key, job.vel, job.held);
const n = job.n, L = new Float32Array(n), R = new Float32Array(n);
for (let i = 0; i < n; i += 128) {
  const l = new Float32Array(128), r = new Float32Array(128);
  for (let b = 0; b < B.length; b++) if (B[b] && !S.mixUp(B[b], l, r, 128)) B[b] = null;
  const c = Math.min(128, n - i);
  L.set(l.subarray(0, c), i); R.set(r.subarray(0, c), i);
}
const both = [Buffer.from(L.buffer), Buffer.from(R.buffer)];
fs.writeFileSync(job.out, Buffer.concat(both));
"""


def _ups(tmp_path, key, vel, held, n, **amounts):
    (tmp_path / "x.bin").write_bytes(piano.extras_bytes("salamander"))
    p = Patch(osc1="sampler", sampler_instrument="salamander", osc1_level=0.7)
    p = Patch(**{**p.to_json(), **amounts})
    keep = ("piano_release", "piano_resonance", "osc1_level")
    job = {
        "sr": SR,
        "n": n,
        "key": key,
        "vel": vel,
        "held": held,
        "payload": str(tmp_path / "x.bin"),
        "T": {k: v for k, v in p.to_json().items() if k in keep},
        "out": str(tmp_path / "u.f32"),
    }
    (tmp_path / "job.json").write_text(json.dumps(job), encoding="utf-8")
    (tmp_path / "u.cjs").write_text(UPS, encoding="utf-8")
    cmd = ["node", str(tmp_path / "u.cjs"), str(STATIC), str(tmp_path / "job.json")]
    subprocess.run(cmd, check=True, timeout=120)
    raw = np.fromfile(tmp_path / "u.f32", dtype=np.float32).astype(np.float64)
    return raw.reshape(2, -1).T


def test_the_extras_payload_is_every_zone_in_int16(grand):
    meta, data = _split(piano.extras_payload("salamander"))
    assert meta["fmt"] == "i16" and meta["ch"] == 2
    kinds = [e["kind"] for e in meta["extras"]]
    assert kinds.count("release") == 7 and kinds.count("resonance") == 4  # no harmV3
    assert len(data) == 2 * sum(s["n"] for s in meta["sources"])
    first = meta["extras"][0]
    assert first["gain"] == pytest.approx(10 ** (-37 / 20)) and first["rt_decay"] == 2


@needs_node
@pytest.mark.parametrize(
    "key, vel, held, amounts",
    [
        (60, 1.0, 0.5, {"piano_release": 1.0}),
        (61, 0.3, 1.2, {"piano_resonance": 1.0}),
        (22, 0.8, 0.2, {"piano_release": 2.0, "piano_resonance": 0.5}),
    ],
)
def test_the_worklet_plays_the_engines_extras(grand, tmp_path, key, vel, held, amounts):
    n = int(2.5 * SR)
    got = _ups(tmp_path, key, vel, held, n, **amounts)
    want = np.zeros((n, 2))
    add = piano.release_sounds(
        "salamander",
        key,
        vel,
        held,
        amounts.get("piano_release", 0.0),
        amounts.get("piano_resonance", 0.0),
    )
    want[: len(add)] = add[:n] * 0.7
    assert np.abs(want).max() > 0.005
    assert np.abs(got - want).max() <= 2e-4 * np.abs(want).max() + 1e-4


def test_patch_names_the_extras_while_an_amount_is_up(grand, monkeypatch):
    p = Patch(osc1="sampler", sampler_instrument="salamander")
    assert sampler.extras_url(p) is None
    on = Patch(osc1="sampler", sampler_instrument="salamander", piano_resonance=1.0)
    want = f"/sampler/piano/salamander/extras.bin?rev={piano.LIVE_REV}"
    assert sampler.extras_url(on) == want
    monkeypatch.setattr(piano, "extras_ready", lambda instrument="salamander": False)
    assert sampler.extras_url(on) is None and not sampler.live_ok(on)
    assert sampler.live_ok(p)  # the extras' files are none of its business


def test_the_route_serves_the_extras_built_once(grand, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from synthlab.studio.app import create_app

    client = TestClient(create_app(data_dir=tmp_path / "data"))
    r = client.get(f"/sampler/piano/salamander/extras.bin?rev={piano.LIVE_REV}")
    assert r.status_code == 200 and "immutable" in r.headers["cache-control"]
    assert r.content == piano.extras_payload("salamander")
    monkeypatch.setattr(piano, "extras_payload", lambda i: b"")
    assert client.get("/sampler/piano/salamander/extras.bin").content == r.content
    assert client.get("/sampler/piano/nope/extras.bin").status_code == 404
    monkeypatch.setattr(piano, "extras_ready", lambda instrument="salamander": False)
    assert client.get("/sampler/piano/salamander/extras.bin").status_code == 404


def test_the_voice_bursts_the_extras_at_the_key_up():
    js = (STATIC / "voice-worklet.js").read_text(encoding="utf-8")
    assert 'm.type === "extras"' in js and "synthlabSampler.ups(" in js
    assert "synthlabSampler.mixUp(" in js
    fx = (STATIC / "livefx.js").read_text(encoding="utf-8")
    assert 'lp.piano_extras_live, "extras", "pex"' in fx


# ---- the pedal noises --------------------------------------------------------
def test_a_pedal_noise_is_its_take_at_salamanders_volume(grand):
    import io

    import soundfile as sf

    from tests.pianokit import PEDAL_HZ

    for name in PEDAL_HZ:
        x, sr = sf.read(io.BytesIO(piano.pedal_wav("salamander", name)))
        assert sr == SR
        want = 10 ** (piano.PEDAL_DB[name[0]] / 20)
        assert np.abs(x).max() == pytest.approx(want, rel=0.02)
    assert piano.pedal_wav("salamander", "D3") is None
    assert piano.pedal_wav("salamander", "../x") is None


def test_patch_names_the_pedal_noises_while_the_amount_is_up(grand, monkeypatch):
    off = Patch(osc1="sampler", sampler_instrument="salamander")
    assert sampler.pedal_url(off) is None
    on = Patch(**{**off.to_json(), "piano_pedal": 1.0})
    assert sampler.pedal_url(on) == f"/sampler/piano/salamander/pedal/{piano.LIVE_REV}"
    assert sampler.live_ok(on)  # the engine never reads it
    monkeypatch.setattr(piano, "extras_ready", lambda instrument="salamander": False)
    assert sampler.pedal_url(on) is None


def test_the_route_serves_a_pedal_noise(grand, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from synthlab.studio.app import create_app

    client = TestClient(create_app(data_dir=tmp_path / "data"))
    r = client.get("/sampler/piano/salamander/pedal/1/U2.wav")
    assert r.status_code == 200 and "immutable" in r.headers["cache-control"]
    assert r.content == piano.pedal_wav("salamander", "U2")
    assert client.get("/sampler/piano/salamander/pedal/1/X1.wav").status_code == 404
    monkeypatch.setattr(piano, "extras_ready", lambda instrument="salamander": False)
    assert client.get("/sampler/piano/salamander/pedal/1/U2.wav").status_code == 404


def test_the_engine_never_reads_the_pedal_noise(grand):
    from synthlab.synth import Synth

    p = Patch(osc1="sampler", sampler_instrument="salamander")
    a = Synth(p).note(60, 0.6, gate=0.4)
    b = Synth(Patch(**{**p.to_json(), "piano_pedal": 2.0})).note(60, 0.6, gate=0.4)
    assert np.array_equal(a, b)


def test_a_new_live_set_takes_the_old_revisions_file_away(grand):
    live = grand / "live"
    live.mkdir()
    (live / "salamander-1.bin").write_bytes(b"old")
    (live / "salamander-extras-1.bin").write_bytes(b"old")
    piano.live_bytes("salamander")
    names = sorted(p.name for p in live.glob("*.bin"))
    assert names == sorted(
        ["salamander-extras-1.bin", f"salamander-{piano.LIVE_REV}.bin"]
    )
    piano.extras_bytes("salamander")
    names = sorted(p.name for p in live.glob("*.bin"))
    rev = piano.LIVE_REV
    assert names == sorted([f"salamander-extras-{rev}.bin", f"salamander-{rev}.bin"])
