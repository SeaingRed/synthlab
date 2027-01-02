"""An edit comes before the renders behind it: a request that changes
something is live work (`sequencer.live`) while it holds the studio lock, and
a background render stands aside at its next kernel. Held as order and
state — who may run while what runs — never as a time.
"""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from synthlab import sequencer as sq
from synthlab._native import kernel
from synthlab.core import SR
from synthlab.studio.server import create_app
from synthlab.synth import Patch, Synth
from tests.studio.test_oob_refresh import _hx


@pytest.fixture
def pool():
    with ThreadPoolExecutor(1, thread_name_prefix="stem") as p:
        yield p


def test_a_running_render_stands_aside_at_its_next_kernel(pool, monkeypatch):
    monkeypatch.setattr(sq, "LIVE_PAUSE_S", 60.0)
    started, go, past = threading.Event(), threading.Event(), threading.Event()

    def job():
        started.set()
        go.wait(10)
        kernel("adsr")
        past.set()

    done = pool.submit(job)
    assert started.wait(10)
    with sq.live():  # an edit arrives with the job half way
        go.set()
        assert not past.wait(0.3), "it went on under the edit"
    done.result(10)
    assert past.is_set()


def test_what_someone_waits_on_never_stands_aside(monkeypatch):
    monkeypatch.setattr(sq, "LIVE_PAUSE_S", 60.0)
    with sq.live():
        kernel("adsr")  # the edit's own render
        for name in ("live-stem", "AnyIO worker thread"):  # a key's note, a WAV
            with ThreadPoolExecutor(1, thread_name_prefix=name) as p:
                p.submit(kernel, "adsr").result(10)


def test_an_edit_that_waits_on_a_render_lets_it_go_on(pool, monkeypatch):
    """A paused job may hold what the edit needs (`render.once`)."""
    monkeypatch.setattr(sq, "LIVE_PAUSE_S", 60.0)
    with sq.live():
        job = pool.submit(kernel, "adsr")
        with sq.live_blocked():
            job.result(10)


def test_a_pause_ends_whatever_the_edit_does(pool, monkeypatch):
    """A lock nobody knows of: the pause is bounded from when the edit began,
    not a kernel at a time."""
    monkeypatch.setattr(sq, "LIVE_PAUSE_S", 0.05)
    with sq.live():
        pool.submit(lambda: [kernel("adsr") for _ in range(2000)]).result(10)


def test_a_live_job_on_a_shared_pool_stays_live(pool, monkeypatch):
    """`SongRender._warm` under an edit: its section jobs run on the shared
    pool and would hold back for the request that waits on them."""
    monkeypatch.setattr(sq, "LIVE_PAUSE_S", 60.0)
    monkeypatch.setattr(sq, "LIVE_YIELD_S", 60.0)

    def job(x):
        sq.yield_to_live()
        kernel("adsr")
        return x, sq.is_live()

    with sq.live():
        assert pool.submit(sq.carry_live(job), 3).result(10) == (3, True)
    assert sq.carry_live(job) is job, "nothing is live: nothing to carry"


def test_a_paused_render_is_the_same_audio(pool):
    """Standing aside moves no sample: nothing is dropped or begun again."""
    patch = Patch(osc1="saw", unison=3, cutoff=1400.0, release=0.2)
    alone = Synth(patch).note("C3", 0.5)
    stop = threading.Event()

    def edits():
        while not stop.is_set():
            with sq.live():
                stop.wait(0.002)
            stop.wait(0.001)

    t = threading.Thread(target=edits)
    t.start()
    try:
        got = pool.submit(lambda: Synth(patch).note("C3", 0.5)).result(30)
    finally:
        stop.set()
        t.join()
    assert len(got) >= SR // 2
    np.testing.assert_array_equal(got, alone)


def test_an_edit_is_live_and_a_read_is_not(tmp_path: Path, monkeypatch):
    client = TestClient(create_app(data_dir=tmp_path))
    client.post("/song/start", data={"style": "garage"}, headers=_hx("song"))
    svc = client.app.state.svc
    seen = []
    real = svc.watch_page
    monkeypatch.setattr(
        svc, "watch_page", lambda v: (seen.append(sq.is_live()), real(v))[1]
    )
    sec = svc.state.song["sections"][0]["id"]
    client.post(f"/song/section/{sec}/repeats", data={"repeats": "3"})
    assert seen and all(seen), "before the handler, and the regions after it"
    real_ctx, drawn = svc.page_context, []

    def context(*args, **kwargs):
        drawn.append(sq.is_live())
        return real_ctx(*args, **kwargs)

    monkeypatch.setattr(svc, "page_context", context)
    client.get("/view/song")
    assert drawn and not any(drawn)
    assert sq._live["n"] == 0


def test_an_edit_waiting_for_the_lock_pauses_nobody(tmp_path: Path):
    """What holds the lock may be a render: pausing it would be waiting for
    oneself."""
    client = TestClient(create_app(data_dir=tmp_path))
    svc = client.app.state.svc
    with ThreadPoolExecutor(1) as ex:
        with svc.state.lock:
            post = ex.submit(client.post, "/fragment/arrangement", data={"bpm": "111"})
            with pytest.raises(TimeoutError):
                post.result(0.5)
            assert sq._live["n"] == 0
        assert post.result(30).status_code == 200


def test_an_edit_lands_while_a_song_renders(tmp_path: Path, monkeypatch):
    """The plan renders with the lock released; the edit's answer does not
    wait for it, and the plan it was asked for is still whole."""
    client = TestClient(create_app(data_dir=tmp_path))
    client.post("/song/start", data={"style": "garage"}, headers=_hx("song"))
    svc = client.app.state.svc
    inside, leave = threading.Event(), threading.Event()
    real = type(svc)._warm

    def warm(self, *args):
        inside.set()
        assert leave.wait(60)
        return real(self, *args)

    monkeypatch.setattr(type(svc), "_warm", warm)
    sec = svc.state.song["sections"][0]["id"]
    with ThreadPoolExecutor(1) as ex:
        plan = ex.submit(client.get, "/song/plan.json")
        assert inside.wait(30)
        try:
            r = client.post(f"/song/section/{sec}/repeats", data={"repeats": "3"})
            assert r.status_code == 200
            assert not plan.done()
        finally:
            leave.set()
        was = plan.result(120).json()
    now = client.get("/song/plan.json").json()
    repeats = [
        next(s for s in p["sections"] if s["section_id"] == sec) for p in (was, now)
    ]
    assert [s["repeats"] for s in repeats] == [1, 3], "each plan is its own song's"


def test_an_edit_names_only_the_section_it_touched(tmp_path: Path, monkeypatch):
    """`_changed_ids` used to build and key every section of both songs."""
    from synthlab.studio.service import song as song_service

    client = TestClient(create_app(data_dir=tmp_path))
    client.post("/song/start", data={"style": "garage"}, headers=_hx("song"))
    svc = client.app.state.svc
    svc._song_idents(svc.state.song, svc.state.fx_master)  # (a plan was made)
    named = []
    real = song_service.section_key
    monkeypatch.setattr(
        song_service, "section_key", lambda *a: (named.append(1), real(*a))[1]
    )
    secs = svc.state.song["sections"]
    client.post(f"/song/section/{secs[2]['id']}/repeats", data={"repeats": "3"})
    assert len(named) == 1
    r = client.post(f"/song/section/{secs[0]['id']}/move", data={"delta": "1"})
    assert r.status_code == 200
    assert len(named) == 1, "a move makes no section anew"
    client.post("/song/undo")
    assert len(named) == 1
