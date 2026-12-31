"""The separation model in a process of its own: one ONNX session, fed
segments over stdin and answering over stdout.

`stemsruntime.RemoteSeparator` starts this file as a script under the
Python that has ONNX Runtime (`stemsruntime`'s own small environment) when
the studio's does not. It must run there with nothing but numpy and
onnxruntime, so it imports nothing of synthlab and is started with `-I`
(this folder, whose module names are common words, never joins its path).
`open_session` is the one definition of how the graph is run: the
in-process `stems.OnnxSeparator` uses it too.

    stemsworker.py --check                       the runtime's version, and exit
    stemsworker.py <model> <threads> <sources> <segment>

A message either way is a kind (one byte), a length (uint32, little
endian) and that many bytes:

    J  the worker is ready: JSON {"provider"}        worker -> studio
    A  float32: a segment (2, n) in, its stems (sources, 2, n) out
    E  what went wrong, in words; the worker then ends

When stdin closes — the studio is done, or gone — the process ends at
once, in the middle of a segment too: a worker never outlives its studio.
"""

from __future__ import annotations

import json
import os
import queue
import struct
import sys
import threading

import numpy as np

HEAD = struct.Struct("<cI")


def open_session(ort, path: str, threads: int):
    """The graph as an InferenceSession on the CPU.

    No graph optimisation. Measured on an i9-14900K: any optimisation level
    peaks at 4.7 GB while the session loads (constant folding) and 5.2 GB
    running; with none it is 0.6 GB loaded and ~2.2 GB running, the same
    output to 3e-7, and a segment takes 1.38 s instead of 1.17 s. A studio
    that takes 5 GB to split a song is not one a 16 GB laptop can keep
    open. (The memory arena stays on: without it the job peaked at 1.9 GB
    but took a third longer.)"""
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = threads
    opts.inter_op_num_threads = 1
    opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_DISABLE_ALL
    return ort.InferenceSession(
        path, sess_options=opts, providers=["CPUExecutionProvider"]
    )


def run_segment(session, chunk: np.ndarray) -> np.ndarray:
    """(2, segment) float32 -> (sources, 2, segment) float32."""
    return session.run(["stems"], {"mix": chunk[None]})[0][0]


def read_exactly(stream, size: int) -> bytes:
    """`size` bytes, or fewer when the stream ended first."""
    parts, left = [], size
    while left > 0:
        got = stream.read(left)
        if not got:
            break
        parts.append(got)
        left -= len(got)
    return b"".join(parts)


def read_message(stream, limit: int) -> tuple[bytes, bytes] | None:
    """The next (kind, payload), or None at the end of the stream (a cut
    message too). A length over `limit` is a `ValueError`: the other side
    is not speaking this protocol."""
    head = read_exactly(stream, HEAD.size)
    if len(head) < HEAD.size:
        return None
    kind, size = HEAD.unpack(head)
    if size > limit:
        raise ValueError(f"a message of {size} bytes")
    payload = read_exactly(stream, size)
    return (kind, payload) if len(payload) == size else None


def write_message(stream, kind: bytes, payload) -> None:
    stream.write(HEAD.pack(kind, len(payload)))
    stream.write(payload)
    stream.flush()


def serve(stdin, stdout, start, sources: int, segment: int) -> int:
    """Answer segments until stdin ends. `start()` makes `run(chunk)` and
    names its provider (the tests hand a stand-in)."""
    size = 2 * segment * 4
    inbox: queue.Queue = queue.Queue()

    def listen() -> None:
        # its own thread, so an end of stdin is seen during a segment
        while True:
            try:
                message = read_message(stdin, size)
            except ValueError, OSError:
                message = None
            if message is None:
                os._exit(0)
            inbox.put(message)

    try:
        run, provider = start()
        threading.Thread(target=listen, daemon=True).start()
        write_message(stdout, b"J", json.dumps({"provider": provider}).encode())
        while True:
            _kind, payload = inbox.get()
            chunk = np.frombuffer(payload, dtype="<f4").reshape(2, segment)
            out = np.asarray(run(chunk), dtype="<f4")
            if out.shape != (sources, 2, segment):
                raise ValueError(f"the model returned {out.shape}, not stems")
            write_message(stdout, b"A", out.tobytes())
    except BrokenPipeError:
        return 0
    except Exception as err:  # a corrupt graph, no memory: said, then over
        write_message(stdout, b"E", f"{type(err).__name__}: {err}".encode()[:2000])
        return 1


def main(argv: list[str]) -> int:
    if argv == ["--check"]:
        import onnxruntime

        print(onnxruntime.__version__)
        return 0
    path, threads, sources, segment = argv[0], *(int(a) for a in argv[1:4])
    # stdout is the protocol's alone: whatever a library prints goes to stderr
    out = os.fdopen(os.dup(1), "wb")
    os.dup2(2, 1)

    def start():
        import onnxruntime

        session = open_session(onnxruntime, path, threads)
        provider = session.get_providers()[0]
        return (lambda chunk: run_segment(session, chunk)), provider

    return serve(sys.stdin.buffer, out, start, sources, segment)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
