"""The helper that runs the separation model when this Python has no ONNX
Runtime (`stemsruntime.py`, `stemsworker.py`): its environment is made with
the commands it should be, whole or not at all; the protocol carries a
segment out and the stems back; and no helper is left running. The worker
here is this Python with a stand-in for the graph: no uv, no network, no
model."""

from __future__ import annotations

import json
import sys
import threading
import time
from pathlib import Path

import numpy as np
import pytest

from synthlab import stems, stemsruntime, stemsworker

SEGMENT = 2048
# the worker's own `serve`, its session swapped: stem i is the mix * (i + 1)
FAKE = """
import importlib.util, os, sys, time
spec = importlib.util.spec_from_file_location("w", {worker!r})
w = importlib.util.module_from_spec(spec)
spec.loader.exec_module(w)
_path, threads, sources, segment = sys.argv[1], *(int(a) for a in sys.argv[2:5])
out = os.fdopen(os.dup(1), "wb")
os.dup2(2, 1)
def start():
    {start}
    def run(chunk):
        print("noise on stdout must not reach the protocol")
        {run}
        return [[c * (i + 1) for c in chunk] for i in range(sources)]
    return run, "fake:%d" % threads
sys.exit(w.serve(sys.stdin.buffer, out, start, sources, segment))
"""


@pytest.fixture
def model(tmp_path):
    """A model file that verifies, of a small segment."""
    path = tmp_path / "tiny.onnx"
    path.write_bytes(b"graph")
    return stems.Model(
        id="tiny",
        url="https://example.invalid/tiny.onnx",
        sha256=stems.file_sha256(path),
        size=5,
        filename=path.name,
        segment=SEGMENT,
    )


@pytest.fixture
def helper(tmp_path, model):
    made = []

    def make(run: str = "pass", start: str = "pass"):
        script = tmp_path / f"fake{len(made)}.py"
        worker = stemsworker.__file__
        script.write_text(FAKE.format(worker=worker, run=run, start=start))
        command = [sys.executable, "-I", "-u", str(script)]
        sep = stemsruntime.RemoteSeparator(model, tmp_path, command)
        made.append(sep)
        return sep

    yield make
    for sep in made:
        sep.close()
        assert sep._proc.poll() is not None  # no orphan, however it ended


def _chunk(seed: int = 0) -> np.ndarray:
    return np.random.default_rng(seed).normal(0, 0.1, (2, SEGMENT)).astype(np.float32)


def test_a_segment_goes_out_and_its_stems_come_back_exactly(helper, monkeypatch):
    monkeypatch.setenv(stems.THREADS_ENV, "3")
    sep = helper()
    assert sep.sources == stems.SOURCES and sep.segment == SEGMENT
    assert sep.provider == "fake:3"  # the same thread count as in process
    for seed in range(3):
        x = _chunk(seed)
        out = sep.run(x)
        assert out.shape == (4, 2, SEGMENT) and out.dtype == np.float32
        for i in range(4):
            assert np.array_equal(out[i], x * np.float32(i + 1))


def test_separate_runs_on_it_as_on_the_session(helper):
    sep = helper()
    mix = np.random.default_rng(1).normal(0, 0.1, (9000, 2)).astype(np.float32)
    out = stems.separate(mix, sep.run, segment=sep.segment)
    assert np.allclose(out[0], mix - mix.mean(), atol=1e-5)


def test_a_model_that_fails_says_why_and_ends(helper):
    sep = helper(run="raise RuntimeError('no memory left')")
    with pytest.raises(stems.StemsError, match="no memory left"):
        sep.run(_chunk())
    with pytest.raises(stems.StemsError, match="will not load"):
        helper(start="raise OSError('will not load')")


def test_a_helper_that_dies_is_an_error_not_a_hang(helper):
    sep = helper(
        run="sys.stderr.write('segfault-ish'); sys.stderr.flush(); os._exit(9)"
    )
    with pytest.raises(stems.StemsError, match="stopped: .*segfault-ish"):
        sep.run(_chunk())


def test_kill_stops_it_in_the_middle_of_a_segment(helper):
    sep = helper(run="time.sleep(60)")
    threading.Timer(0.3, sep.kill).start()
    at = time.monotonic()
    with pytest.raises(stems.StemsError):
        sep.run(_chunk())
    assert time.monotonic() - at < 10


def test_it_leaves_by_itself_when_the_studio_goes_even_mid_segment(helper):
    """A studio that crashed never kills it: its closed stdin is enough."""
    sep = helper(run="time.sleep(60)")
    stemsworker.write_message(sep._proc.stdin, b"A", _chunk().tobytes())
    time.sleep(0.3)  # it is in the segment
    sep._proc.stdin.close()
    assert sep._proc.wait(10) == 0


def test_a_message_too_long_is_refused_unread():
    import io

    big = stemsworker.HEAD.pack(b"A", 4_000_000_000)
    with pytest.raises(ValueError):
        stemsworker.read_message(io.BytesIO(big), 1000)
    cut = stemsworker.HEAD.pack(b"A", 100) + b"short"
    assert stemsworker.read_message(io.BytesIO(cut), 1000) is None


# --- the environment ----------------------------------------------------------


@pytest.fixture
def uv(monkeypatch, tmp_path):
    """uv as a stand-in that makes the files it would, and what it was run
    with."""
    calls = []
    monkeypatch.setenv(stemsruntime.RUNTIME_ENV, str(tmp_path / "rt"))
    monkeypatch.setattr(stemsruntime, "find_uv", lambda: "uv")

    def call(args, cancel=None):
        if cancel and cancel():
            raise stems.Cancelled("Setup cancelled.")
        calls.append(args)
        if args[1] == "venv":
            python = stemsruntime.python_of(Path(args[-1]))
            python.parent.mkdir(parents=True)
            python.write_text("")
        if args[1] == "pip":
            calls[-1] = [*args, Path(args[-1]).read_text("utf-8")]
        return "1.32.0" if args[-1] == "--check" else ""

    monkeypatch.setattr(stemsruntime, "_call", call)
    return calls


def test_the_environment_is_pinned_hashed_and_whole_or_absent(uv, monkeypatch):
    steps = []
    assert not stemsruntime.ready()
    folder = stemsruntime.setup(lambda done, total: steps.append((done, total)))
    assert steps == [(1, 3), (2, 3), (3, 3)]
    assert stemsruntime.ready() and folder == stemsruntime.env_dir()
    venv, pip, check = uv
    assert venv[1] == "venv" and "3.14" in venv[venv.index("--python") + 1]
    if sys.platform == "win32":  # never whatever arch uv finds first
        assert venv[venv.index("--python") + 1].endswith("-none")
    assert "--require-hashes" in pip and ":all:" in pip
    pins = pip[-1]
    for line in pins.replace("\\\n", " ").splitlines():
        name, *hashes = line.split()
        assert "==" in name and hashes
        assert all(h.startswith("--hash=sha256:") and len(h) == 78 for h in hashes)
    assert check[1:3] == ["-I", "-u"] and check[-1] == "--check"
    # only the finished folder is left, and a second setup runs nothing
    assert [p.name for p in stemsruntime.runtime_dir().iterdir()] == [folder.name]
    note = json.loads((folder / stemsruntime.MARKER).read_text())
    assert note["onnxruntime"] == "1.32.0"
    stemsruntime.setup()
    assert len(uv) == 3


def test_a_setup_that_fails_or_is_cancelled_leaves_nothing(uv, monkeypatch):
    call = stemsruntime._call

    def fails(args, cancel=None):
        if args[1] == "pip":
            raise stems.StemsError("hash mismatch")
        return call(args, cancel)

    monkeypatch.setattr(stemsruntime, "_call", fails)
    with pytest.raises(stems.StemsError, match="hash mismatch"):
        stemsruntime.setup()
    with pytest.raises(stems.Cancelled):
        stemsruntime.setup(cancel=lambda: True)
    assert not stemsruntime.ready()
    assert list(stemsruntime.runtime_dir().iterdir()) == []


def test_uv_is_not_pointed_at_another_python(monkeypatch):
    for name in ("UV_PYTHON", "VIRTUAL_ENV", "PYTHONPATH", "PYTHONHOME"):
        monkeypatch.setenv(name, "3.12")
    monkeypatch.setenv("UV_HTTP_TIMEOUT", "60")  # a user's own setting stays
    env = {k.upper() for k in stemsruntime.child_env()}
    assert not env & {"UV_PYTHON", "VIRTUAL_ENV", "PYTHONPATH", "PYTHONHOME"}
    assert {"UV_HTTP_TIMEOUT", "PATH"} <= env


def test_what_is_missing_is_said(uv, monkeypatch, model, tmp_path):
    def missing():
        raise stems.StemsError("No onnxruntime here.")

    monkeypatch.setattr(stems, "runtime", missing)
    have = stems.availability(model, tmp_path)
    assert have["runtime"] and have["model"] and not have["reason"]
    assert have["setup"] == stemsruntime.MEGABYTES  # to download, and how much
    with pytest.raises(stems.StemsError):  # not set up yet
        stems.make_separator(model, tmp_path)
    stemsruntime.setup()
    assert stems.availability(model, tmp_path)["setup"] == 0
    monkeypatch.setattr(stemsruntime, "RemoteSeparator", lambda m, d: ("remote", m))
    assert stems.make_separator(model, tmp_path) == ("remote", model)
    monkeypatch.setattr(stems, "runtime", lambda: object())  # in process comes first
    monkeypatch.setattr(stems, "OnnxSeparator", lambda m, d: ("here", m))
    assert stems.make_separator(model, tmp_path) == ("here", model)
    assert stems.availability(model, tmp_path)["setup"] == 0


def test_no_uv_is_a_reason_the_button_can_show(monkeypatch, model, tmp_path):
    def missing():
        raise stems.StemsError("No onnxruntime here.")

    monkeypatch.setattr(stems, "runtime", missing)
    have = stems.availability(model, tmp_path)
    assert not have["runtime"] and "uv" in have["reason"]


def test_the_default_folder_is_the_users_never_the_checkouts(monkeypatch):
    monkeypatch.delenv(stemsruntime.RUNTIME_ENV, raising=False)
    repo = Path(__file__).resolve().parents[1]
    assert repo not in stemsruntime.runtime_dir().resolve().parents
    assert stemsruntime.runtime_dir().parent == stems.user_dir()
