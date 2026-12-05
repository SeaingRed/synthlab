"""Pedal resonance (static/pedalres.js, Patch `pedal_res`; studio
docs/keys-and-midi.md, "Pedal resonance"): while the sustain pedal is
down the live voices feed the strings' impulse at pedal_res x 0.6, up in
30 ms and down in 250 ms. The engine never reads the field."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from synthlab.synth import Patch, Synth

STATIC = Path("synthlab/studio/static")

HARNESS = r"""
globalThis.window = {};
const log = [];
let conv = null, taps = 0;
const gain = { value: 0, cancelScheduledValues() {},
  setTargetAtTime(v, t, tau) { log.push([v, tau]); } };
const ctx = { sampleRate: 44100, currentTime: 0,
  createBuffer: (c, n, sr) => ({ sampleRate: sr,
    d: [new Float32Array(n), new Float32Array(n)],
    getChannelData(i) { return this.d[i]; } }),
  createGain: () => ({ gain, connect() {}, context: ctx }),
  createConvolver: () => (conv = { connect() {}, context: ctx }) };
let res = Number(process.argv[3]);
// livefx.js's, one node; a chain rebuilt cuts every output (inp.disconnect())
const masterIn = { wired: false, connect() { taps++; this.wired = true; },
  disconnect() { this.wired = false; } };
window.synthlab = { getCtx: () => ctx, keyBus: () => ({}),
  live: { tap: () => masterIn },
  piano: { patch: () => ({ pedal_res: res }) } };
require(process.argv[2]);
const P = window.synthlab.pedalRes;
P("shift", true); P("midi", true); P("shift", false); P("midi", false);
masterIn.disconnect(); // a sound with another master chain loaded
P("shift", true); const after = masterIn.wired; P("shift", false);
let energy = null, finite = null, len = 0;
if (conv) {
  const L = conv.buffer.getChannelData(0), R = conv.buffer.getChannelData(1);
  let ss = 0;
  for (let i = 0; i < L.length; i++) ss += (L[i] * L[i] + R[i] * R[i]) / 2;
  energy = ss; len = L.length;
  finite = L.every(Number.isFinite) && R.every(Number.isFinite);
}
const normalize = conv?.normalize;
console.log(JSON.stringify({ log, energy, finite, len, taps, normalize, after }));
"""

needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="needs node")


def _run(tmp_path, res: float) -> dict:
    h = tmp_path / "h.cjs"
    h.write_text(HARNESS, encoding="utf-8")
    out = subprocess.run(
        ["node", str(h), str((STATIC / "pedalres.js").resolve()), str(res)],
        check=True,
        capture_output=True,
        text=True,
        timeout=60,
    )
    return json.loads(out.stdout)


@needs_node
def test_the_pedal_lifts_the_strings_and_lets_them_fall(tmp_path):
    r = _run(tmp_path, 0.5)
    # down (30 ms), held by the second source, still held when Shift is up,
    # then down (250 ms)
    want = [0.3, 0.01, 0.3, 0.01, 0.3, 0.01, 0.0, 0.25 / 3]
    assert [x for step in r["log"] for x in step][:8] == pytest.approx(want)
    assert r["taps"] >= 1
    assert r["finite"] and r["energy"] == pytest.approx(1.0, rel=1e-3)
    assert r["len"] == round(1.6 * 44100) and r["normalize"] is False


@needs_node
def test_a_rebuilt_chain_never_cuts_the_strings_off(tmp_path):
    # livefx.js's chain() disconnects masterIn's every output when a chain
    # changes shape: the next pedal down taps it again
    assert _run(tmp_path, 0.5)["after"] is True


@needs_node
def test_a_sound_without_resonance_builds_nothing(tmp_path):
    r = _run(tmp_path, 0.0)
    assert r["energy"] is None and r["taps"] == 0 and r["after"] is False


def test_both_pedals_reach_it():
    assert 'pedalRes?.("shift", true)' in (STATIC / "piano.js").read_text("utf-8")
    assert 'pedalRes?.("shift", false)' in (STATIC / "piano.js").read_text("utf-8")
    midi = (STATIC / "midi.js").read_text("utf-8")
    assert 'pedalRes?.("midi", sustain !== null)' in midi
    assert 'pedalRes?.("midi", false)' in midi  # a port let go lets its pedal up


def test_the_engine_never_reads_it():
    p = Patch(release=0.3)
    a = Synth(p).note(60, 0.6, gate=0.4)
    b = Synth(p.tweak(pedal_res=1.0)).note(60, 0.6, gate=0.4)
    assert np.array_equal(a, b)


SYNC = r"""
globalThis.window = {};
const log = [], idle = [];
let conv = null, built = 0;
const gain = { value: 0, cancelScheduledValues() {},
  setTargetAtTime(v, t, tau) { log.push([v, tau]); } };
const ctx = { sampleRate: 8000, currentTime: 0,
  createBuffer: (c, n, sr) => { built++; return { sampleRate: sr,
    d: [new Float32Array(n), new Float32Array(n)],
    getChannelData(i) { return this.d[i]; } }; },
  createGain: () => ({ gain, connect() {}, context: ctx }),
  createConvolver: () => (conv = { connect() {}, context: ctx }) };
const masterIn = { wired: false, connect() { this.wired = true; },
  disconnect() { this.wired = false; } };
let patch = { pedal_res: 0.5 };
window.requestIdleCallback = (fn) => idle.push(fn);
window.synthlab = { getCtx: () => ctx, keyBus: () => ({}),
  live: { tap: () => masterIn }, piano: { patch: () => patch } };
require(process.argv[2]);
const S = window.synthlab, out = {};
// a resonant sound loads (livefx.js setStack): its impulse waits for idle
S.pedalResSync({ pedal_res: 0.5 });
out.before_idle = built; idle.splice(0).forEach((f) => f()); out.after_idle = built;
S.pedalRes("shift", true);
out.built_once = built;
// a chain rebuilt under the held pedal (masterIn's outputs cut), then synced
masterIn.disconnect(); S.pedalResSync({ pedal_res: 0.5 });
out.rewired = masterIn.wired;
// a sound with no resonance loaded under the held pedal: the send falls
patch = { pedal_res: 0 }; S.pedalResSync(patch);
out.last = log[log.length - 1];
console.log(JSON.stringify(out));
"""


@needs_node
def test_it_follows_the_sound_and_the_chain_and_builds_at_idle(tmp_path):
    h = tmp_path / "sync.cjs"
    h.write_text(SYNC, encoding="utf-8")
    r = json.loads(
        subprocess.run(
            ["node", str(h), str((STATIC / "pedalres.js").resolve())],
            check=True,
            capture_output=True,
            text=True,
            timeout=60,
        ).stdout
    )
    assert r["before_idle"] == 0 and r["after_idle"] == 1  # built at idle
    assert r["built_once"] == 1  # the pedal found it ready
    assert r["rewired"] is True
    assert r["last"] == pytest.approx([0.0, 0.25 / 3])  # falls as at pedal up


def test_livefx_syncs_it_on_every_stack():
    js = (STATIC / "livefx.js").read_text("utf-8")
    assert "S.pedalResSync?.(p)" in js
