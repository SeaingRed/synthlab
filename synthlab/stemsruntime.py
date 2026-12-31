"""ONNX Runtime for stem separation when this Python has none.

ONNX Runtime ships wheels for CPython 3.11 to 3.14 and the studio runs on
3.15, so `import onnxruntime` fails there. The graph then runs in a helper
process (`stemsworker.py`) under Python 3.14, in an environment of its own:

- **Per user, never in the repo**: `runtime_dir()` —
  `%LOCALAPPDATA%\\synthlab\\stems-runtime` beside the model files,
  `SYNTHLAB_STEMS_RUNTIME` overrides. A folder a revision (`REV`: the
  Python and the pinned packages), so a changed pin is a new environment
  and an old one is never half upgraded.
- **Made on the first use, by uv** (`setup`): `uv venv` with the
  architecture pinned, then `uv pip install --require-hashes` of `PINS`
  (wheels only: nothing is built, no setup script runs). Built in a temp
  folder, checked by importing ONNX Runtime in it, marked, then renamed: an
  environment is whole or absent. uv fetches Python 3.14 itself when the
  machine has none.
- **`RemoteSeparator`** is `stems.OnnxSeparator`'s twin (`run`, `sources`,
  `segment`, `provider`), plus `close()` and `kill()`: the helper lives as
  long as one separation. It ends by itself when its stdin closes, so not
  even a studio that crashed leaves one behind.

`stems.runtime()` (in process) always comes first; this is only what stands
in for it. When a cp315 wheel ships and the `stems` extra installs it
again, nothing here is reached.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from collections.abc import Callable
from pathlib import Path

import numpy as np

from . import stems, stemsworker

RUNTIME_ENV = "SYNTHLAB_STEMS_RUNTIME"
PYTHON = "3.14"
MEGABYTES = 32  # the wheels of `PINS` for Windows; the environment is ~95 on disk
PYTHON_MEGABYTES = 22  # uv's Python 3.14, fetched when the machine has none
STEPS = 3  # what `setup` reports: the environment, the packages, the check
MARKER = "ready.json"

# `uv pip compile` of onnxruntime for CPython 3.14, the wheels of the
# platforms ONNX Runtime ships for (Windows x64 and ARM64, Linux x86_64 and
# aarch64, macOS arm64), each file held to PyPI's SHA-256.
PINS = """\
onnxruntime==1.32.0 \\
    --hash=sha256:2b08ee990d00ab2ee129c5e039f7339963335a4d76f5bd22bfb4f896ae1cec0a \\
    --hash=sha256:b33d822c19d036944bd969491d20095fc8def8ad0f32a969f6376df7568c0344 \\
    --hash=sha256:48b878f9551d465aa79ee94ecaf49a1f6b5d27f2975efa775ded374db14d0af1 \\
    --hash=sha256:4135431395c1f37de0811f452c20a8b774f51812fda6c49611ed9899bbdbeeb4 \\
    --hash=sha256:ab327b736552324af8d2a38bef5a65ed773f67184a36ff642beec7f5b4e9b03f
numpy==2.6.0 \\
    --hash=sha256:5b527e3b2b601d6c9cd38ff18bdc06c8a78f22d79f2c691044d0e21302c57774 \\
    --hash=sha256:ee60e98bbfe58e55e8275f594e7b7dd4214c2ee15b1c54922c39500df88ea817 \\
    --hash=sha256:36bd76d5de4638a9e9557e867de74853b309235e7fb4861a41ad8cc88b8c800a \\
    --hash=sha256:06173679c7845830b4839f495f556175244b839af30ef1d73b7adce69b48fb0c \\
    --hash=sha256:d96563acaea8c14c3a68de06b2c9c89bea6a684add558b2e1397f569b83e63f5
protobuf==7.37.1 \\
    --hash=sha256:95e9203bdda228df098d4edee78602d00d31939189cddebd488e2c3990834cc8 \\
    --hash=sha256:4bd055200f6efc2ce1a7bdfc73c9849092b2c12b3a3f6be4d39cc1d1c4a7331d \\
    --hash=sha256:bd78ca54d30a0569dafd4230d20891906145c06a98343e83bf71b186fca81417 \\
    --hash=sha256:c494ba8431716cae99d878cf5c7bacb778e4037b0da3c9b060e93e799705801b \\
    --hash=sha256:e68478a816f168492354ee05fea56fd114ecf3d19014a9e8bd2afb15ecb82713
flatbuffers==26.12.11 \\
    --hash=sha256:d66fbef33012bcb895eed8254f91ced8c3d5ef4ed6019ae3fe96195edd53e6b3
packaging==26.4 \\
    --hash=sha256:81383611a09c1bc0b08b76e0fd5829d7c6824c65b27a6aee339da133f4233ea2
"""
REV = hashlib.sha256(f"{PYTHON}\n{PINS}".encode()).hexdigest()[:10]
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # Windows: no console flash


# --- the environment ----------------------------------------------------------


def runtime_dir() -> Path:
    """The helper environments' folder (`SYNTHLAB_STEMS_RUNTIME`, else
    `stems-runtime` beside the user's model cache)."""
    env = os.environ.get(RUNTIME_ENV)
    return Path(env) if env else stems.user_dir() / "stems-runtime"


def env_dir() -> Path:
    return runtime_dir() / f"py{PYTHON.replace('.', '')}-{REV}"


def python_of(folder: Path) -> Path:
    windows = sys.platform == "win32"
    return folder / ("Scripts/python.exe" if windows else "bin/python")


def ready() -> bool:
    """Is a finished environment of this revision here. Two `stat`s: a page
    asks every time it is drawn."""
    folder = env_dir()
    return (folder / MARKER).is_file() and python_of(folder).is_file()


def find_uv() -> str | None:
    """uv's path: on PATH, or where its installer puts it."""
    found = shutil.which("uv")
    if found:
        return found
    name = "uv.exe" if sys.platform == "win32" else "uv"
    for folder in (".local/bin", ".cargo/bin"):
        path = Path.home() / folder / name
        if path.is_file():
            return str(path)
    return None


def python_request() -> str:
    """The Python uv is asked for: on Windows with the architecture named,
    or an x64 build would run emulated on ARM."""
    if sys.platform != "win32":
        return PYTHON
    arm = platform.machine().upper() == "ARM64"
    return f"cpython-{PYTHON}-windows-{'aarch64' if arm else 'x86_64'}-none"


def child_env() -> dict[str, str]:
    """The environment uv runs in: ours without what would point it at
    another Python or project (a user-wide `UV_PYTHON`, an active venv)."""
    drop = {"UV_PYTHON", "UV_PROJECT", "UV_PROJECT_ENVIRONMENT", "VIRTUAL_ENV"}
    return {
        k: v
        for k, v in os.environ.items()
        if k.upper() not in drop and not k.upper().startswith("PYTHON")
    }


def _call(args: list[str], cancel: Callable[[], bool] | None = None) -> str:
    """Run a command to its end and return what it printed; killed when
    `cancel()` says so, a `StemsError` with its last line when it fails."""
    with tempfile.TemporaryFile() as log:
        proc = subprocess.Popen(
            args,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            env=child_env(),
            creationflags=_NO_WINDOW,
        )
        try:
            while proc.poll() is None:
                if cancel and cancel():
                    raise stems.Cancelled("Setup cancelled.")
                time.sleep(0.05)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
        log.seek(0)
        text = log.read().decode("utf-8", "replace").strip()
    if proc.returncode:
        last = text.splitlines()[-1][:300] if text else f"exit {proc.returncode}"
        raise stems.StemsError(f"Setting up the separation runtime failed: {last}")
    return text


def setup(
    progress: Callable[[int, int], None] | None = None,
    cancel: Callable[[], bool] | None = None,
) -> Path:
    """Make the helper's environment (or return at once when it is there):
    its folder. `progress(done, STEPS)` after each step."""
    final = env_dir()
    if ready():
        return final
    uv = find_uv()
    if uv is None:
        raise stems.StemsError(NO_UV)
    root = runtime_dir()
    root.mkdir(parents=True, exist_ok=True)
    tmp = root / f"new-{uuid.uuid4().hex[:12]}"
    pins = root / f"{tmp.name}.txt"

    def step(done: int) -> None:
        if progress:
            progress(done, STEPS)

    try:
        python = python_request()
        quiet = ["--no-config", "--no-project"]
        _call([uv, "venv", *quiet, "--python", python, str(tmp)], cancel)
        step(1)
        pins.write_text(PINS, encoding="utf-8")
        _call(
            [uv, "pip", "install", "--no-config", "--python", str(python_of(tmp)),
             "--require-hashes", "--only-binary", ":all:", "-r", str(pins)],
            cancel,
        )  # fmt: skip
        step(2)
        version = _call([*worker_command(tmp), "--check"], cancel)
        note = {"onnxruntime": version.splitlines()[-1] if version else "", "rev": REV}
        (tmp / MARKER).write_text(json.dumps(note), encoding="utf-8")
        shutil.rmtree(final, ignore_errors=True)  # an unmarked leftover
        for attempt in range(40):
            try:  # a scanner may still hold a file just written
                os.replace(tmp, final)
                break
            except PermissionError as err:
                if attempt == 39:
                    raise stems.StemsError(
                        "The separation runtime could not be moved into place: "
                        "another program is holding its files. Try again."
                    ) from err
                time.sleep(0.1)
        step(3)
    except OSError as err:
        raise stems.StemsError(
            f"Setting up the separation runtime failed: {err}"
        ) from err
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        pins.unlink(missing_ok=True)
    return final


NO_UV = (
    "Stem separation needs the onnxruntime package, which has no build for this "
    "Python, or uv to set up a helper that runs it (docs.astral.sh/uv)."
)


# --- the helper process -------------------------------------------------------


def worker_command(folder: Path) -> list[str]:
    """How the worker script is started: isolated, unbuffered."""
    return [str(python_of(folder)), "-I", "-u", str(Path(stemsworker.__file__))]


class RemoteSeparator:
    """`stems.OnnxSeparator` in another process: the same `run`, `sources`,
    `segment` and `provider`. `close()` it when done; `kill()` from any
    thread stops it in the middle of a segment (`run` then raises)."""

    def __init__(
        self,
        model: stems.Model = stems.HTDEMUCS,
        directory: Path | None = None,
        command: list[str] | None = None,
    ):
        path = stems.model_path(model, directory)
        if not stems.verify(path, model):
            raise stems.StemsError("The separation model is not downloaded yet.")
        self.model = model
        self.sources = model.sources
        self.segment = model.segment
        self._bytes = len(self.sources) * 2 * self.segment * 4
        self._log = tempfile.TemporaryFile()  # its stderr, for an honest error
        shape = [str(stems.threads()), str(len(self.sources)), str(self.segment)]
        try:
            self._proc = subprocess.Popen(
                [*(command or worker_command(env_dir())), str(path), *shape],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=self._log,
                env=child_env(),
                creationflags=_NO_WINDOW,
            )
        except OSError as err:
            self._log.close()
            raise stems.StemsError(
                f"The separation helper did not start: {err}"
            ) from err
        try:
            hello = json.loads(self._answer(b"J"))
            self.provider = str(hello.get("provider", ""))
        except stems.StemsError:
            self.close()
            raise
        except (ValueError, AttributeError) as err:
            self.close()
            raise stems.StemsError("The separation helper answered nonsense.") from err

    def _answer(self, kind: bytes) -> bytes:
        try:
            message = stemsworker.read_message(self._proc.stdout, self._bytes)
        except (ValueError, OSError) as err:
            raise stems.StemsError("The separation helper answered nonsense.") from err
        if message is None:
            raise stems.StemsError(f"The separation helper stopped{self._why()}.")
        got, payload = message
        if got == b"E":
            text = payload.decode("utf-8", "replace")
            raise stems.StemsError(f"The separation model failed: {text}")
        if got != kind:
            raise stems.StemsError("The separation helper answered nonsense.")
        return payload

    def _why(self) -> str:
        try:
            self._proc.wait(2)
            self._log.seek(0)
            lines = self._log.read().decode("utf-8", "replace").strip().splitlines()
        except OSError, ValueError, subprocess.TimeoutExpired:
            return ""
        return f": {lines[-1][:300]}" if lines else ""

    def run(self, chunk: np.ndarray) -> np.ndarray:
        """(2, segment) float32 -> (sources, 2, segment) float32."""
        x = np.ascontiguousarray(chunk, dtype="<f4")
        try:
            stemsworker.write_message(self._proc.stdin, b"A", x.tobytes())
        except (OSError, ValueError) as err:
            raise stems.StemsError(
                f"The separation helper stopped{self._why()}."
            ) from err
        out = np.frombuffer(self._answer(b"A"), dtype="<f4")
        if len(out) * 4 != self._bytes:
            raise stems.StemsError("The separation helper answered nonsense.")
        return out.reshape(len(self.sources), 2, self.segment)

    def kill(self) -> None:
        self._proc.kill()

    def close(self) -> None:
        """End the helper: its stdin closed (it leaves by itself), killed if
        it has not gone in two seconds. Safe to call twice."""
        for stream in (self._proc.stdin, self._proc.stdout):
            try:
                if stream:
                    stream.close()
            except OSError:
                pass  # it had already gone
        try:
            self._proc.wait(2)
        except subprocess.TimeoutExpired:
            self._proc.kill()
            self._proc.wait()
        self._log.close()


__all__ = [
    "MEGABYTES",
    "PYTHON_MEGABYTES",
    "RemoteSeparator",
    "find_uv",
    "ready",
    "runtime_dir",
    "setup",
]
