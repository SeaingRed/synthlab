"""An edit heard while the song plays, and a song that starts before all of it
has rendered (studio docs/song.md, "An edit while it plays")."""

from __future__ import annotations

import threading
import time

import numpy as np
import pytest

from synthlab import sequencer as sq
from synthlab.audio import read_pcm16
from synthlab.studio import render, song_play
from synthlab.studio.render import StemCache, live_render, once
from synthlab.studio.routes.songedit import _changed_ids
from tests.studio import test_song_routes as sr
from tests.studio.test_song_routes import song

client = sr.client  # Intro (s1): Beat + Riff; Verse (s2): Beat + Riff + Hook


def wav(r) -> np.ndarray:
    assert r.status_code == 200, r.text[:200]
    audio, _sr = read_pcm16(r.content)
    return np.asarray(audio, dtype=float)


def pan(client, tid="t1", to="0.5"):
    r = client.post(f"/song/mix/strip/{tid}", data={"pan": to})
    assert r.status_code == 200


def forbid_song_gain(client, monkeypatch):
    svc = client.app.state.svc
    monkeypatch.setattr(
        type(svc), "song_gain", lambda *a, **k: (_ for _ in ()).throw(AssertionError)
    )


def test_the_playing_pass_is_the_songs_own_at_the_level_it_plays_at(client):
    plan = client.get("/song/plan.json").json()
    for s in plan["sections"]:
        for url, loop in ((s["url"], ""), (s["loop_url"], "&loop=1")):
            live = f"/song/section/{s['section_id']}.wav?live={plan['gain']}{loop}"
            np.testing.assert_array_equal(wav(client.get(live)), wav(client.get(url)))


def test_an_edit_is_heard_without_the_rest_of_the_song(client, monkeypatch):
    plan = client.get("/song/plan.json").json()
    before = wav(client.get(plan["sections"][0]["url"]))
    pan(client)
    forbid_song_gain(client, monkeypatch)
    after = wav(client.get(f"/song/section/s1.wav?live={plan['gain']}"))
    assert after.shape == before.shape and not np.array_equal(after, before)


def test_a_live_level_never_clips_and_nonsense_is_refused(client):
    loud = wav(client.get("/song/section/s1.wav?live=64"))
    assert np.abs(loud).max() <= song_play.CEILING + 1e-3
    for bad in ("0", "-1", "nan", "inf", "65", "x"):
        assert client.get(f"/song/section/s1.wav?live={bad}").status_code == 422


def test_the_editors_loop_keeps_its_level_through_an_edit(client, monkeypatch):
    client.get("/song/plan.json")
    was = wav(client.get("/song/cell/s1/t1.wav?quick=1"))
    np.testing.assert_array_equal(was, wav(client.get("/song/cell/s1/t1.wav")))
    pan(client, "td")  # another track: this one sounds as it did
    forbid_song_gain(client, monkeypatch)
    np.testing.assert_array_equal(was, wav(client.get("/song/cell/s1/t1.wav?quick=1")))


def test_the_editors_loop_waits_for_no_other_section(client, monkeypatch):
    forbid_song_gain(client, monkeypatch)
    svc = client.app.state.svc
    monkeypatch.setattr(type(svc), "song_head_gain", svc.song_gain)
    assert np.abs(wav(client.get("/song/cell/s1/t1.wav?quick=1"))).max() > 0


def test_a_song_starts_from_the_section_asked_for(client):
    whole = song(client)["sections"]
    plan = client.get(f"/song/plan.json?head=1&at={whole[1]['id']}").json()
    assert plan["head"] is True
    (only,) = plan["sections"]
    assert only["section_id"] == whole[1]["id"]
    assert only["start_bar"] == whole[0]["bars"] * whole[0]["repeats"]
    head = client.get(only["url"])
    assert np.abs(wav(head)).max() > 0
    full = client.get("/song/plan.json?head=1").json()  # still a head start
    assert full["sections"][0]["section_id"] == whole[0]["id"]


def test_a_quiet_plan_shows_no_progress(client, monkeypatch):
    svc, said = client.app.state.svc, []
    task = svc.events.task
    monkeypatch.setattr(
        svc.events, "task", lambda label, *a: said.append(label) or task(label, *a)
    )
    assert client.get("/song/plan.json?quiet=1").status_code == 200
    assert "Rendering song" not in said


def test_a_render_someone_waits_on_is_not_held_back_by_its_own_wait(monkeypatch):
    """▶ on a page still preparing the song: ▶ waits for the background's
    section while the background held back for ▶, `LIVE_YIELD_S` a job."""
    monkeypatch.setattr(sq, "LIVE_YIELD_S", 5.0)
    cache, began = StemCache(), threading.Event()

    def background():
        began.set()
        time.sleep(0.2)  # ▶ has come for the same key by now
        for _ in range(3):
            sq.yield_to_live()
        return np.ones((4, 2))

    t = threading.Thread(target=lambda: once(cache, "k", background))
    t.start()
    began.wait(5)
    at = time.perf_counter()
    with live_render():
        got = once(cache, "k", lambda: np.zeros((4, 2)))
    t.join()
    assert time.perf_counter() - at < 2.5 and np.all(got == 1.0)


def test_a_source_an_edit_overtook_is_nothing_not_an_error(client):
    """A note drawn while the last one's audio is on its way: 204, never
    another edit's audio under that name, and no red line in the console."""
    sec = client.get("/song/plan.json?shape=1").json()["sections"][0]["section_id"]
    url = next(
        t["url"]
        for t in client.get(f"/song/live/{sec}.json").json()["tracks"]
        if t.get("url")
    )
    assert client.get(url).status_code == 200
    got = client.get(url.split("&k=")[0] + "&k=live:0000000000000000")
    assert got.status_code == 204 and not got.content


# --- what a page at rest asks for, and what an edit must not ask for ----------------


def test_a_newer_quiet_plan_ends_the_one_before_it(client, monkeypatch):
    """Each edit at rest asks for the song to be got ready: every ask but the
    newest stops before its next stem, and what it made is not made again."""
    svc = client.app.state.svc
    real, made = render.section_master_audio, []

    def once_then_overtaken(parts, *a, **k):
        out = real(parts, *a, **k)
        made.append(parts)
        if len(made) == 1:
            svc.quiet_plans += 1  # another ask arrives
        return out

    monkeypatch.setattr(
        "synthlab.studio.service.section_master_audio", once_then_overtaken
    )
    monkeypatch.setattr("synthlab.studio.service.song.section_pool", one_at_a_time)
    assert client.get("/song/plan.json?quiet=1").status_code == 204
    assert len(made) == 1
    monkeypatch.setattr(
        "synthlab.studio.service.section_master_audio",
        lambda parts, *a, **k: made.append(parts) or real(parts, *a, **k),
    )
    plan = client.get("/song/plan.json?quiet=1")
    assert plan.status_code == 200 and len(made) == 2  # two sections, each once


def one_at_a_time():
    from concurrent.futures import Future

    class Pool:
        def submit(self, fn, *a):
            f: Future = Future()
            try:
                f.set_result(fn(*a))
            except Exception as err:  # noqa: BLE001 - a pool keeps it for `result`
                f.set_exception(err)
            return f

    return Pool()


def test_a_plan_someone_waits_on_is_never_given_up(client, monkeypatch):
    svc = client.app.state.svc
    real = render.section_master_audio

    def overtaken(parts, *a, **k):
        svc.quiet_plans += 1
        return real(parts, *a, **k)

    monkeypatch.setattr("synthlab.studio.service.section_master_audio", overtaken)
    assert client.get("/song/plan.json").status_code == 200


def test_a_render_nobody_wants_stops_before_its_next_stem():
    ran = []
    with pytest.raises(render.Superseded), render.while_wanted(lambda: len(ran) < 1):
        for x in range(3):
            render._each(ran.append, [x])
    assert ran == [0]
    render._each(ran.append, [1, 2])  # (outside it, as ever)
    assert sorted(ran) == [0, 1, 2]


def test_the_songs_level_is_the_same_measured_side_by_side(client, monkeypatch):
    svc = client.app.state.svc
    gain = client.get("/song/plan.json").json()["gain"]
    monkeypatch.setattr(type(svc), "_warm", lambda *a: None)
    song, master = svc.song_snapshot()
    svc.reset_caches()
    assert svc.song_gain(song, master) == gain


def test_a_drag_of_a_level_names_no_render(client, monkeypatch):
    """A fader's or a pan's posts say which sections moved from the song alone,
    and say what naming every render would."""
    svc = client.app.state.svc
    for tid in ("td", "t1", "t2", "ta"):
        for url, data in (
            (f"/song/track/{tid}/mix", {"gain": "0.5"}),
            (f"/song/mix/strip/{tid}", {"pan": "-0.4"}),
        ):
            old = song(client)
            said = sr.changed(sr.post(client, url, data))
            assert said == _changed_ids(svc, old, song(client)), (tid, url)
    sr.post(client, "/song/track/t2/mix", {"mute": "on"})
    silent = sr.post(client, "/song/track/t2/mix", {"gain": "0.9"})
    assert sr.changed(silent) == []  # worked out in full: it is not heard

    monkeypatch.setattr(
        type(svc), "_song_idents", lambda *a: (_ for _ in ()).throw(AssertionError)
    )
    assert sr.changed(sr.post(client, "/song/track/t1/mix", {"gain": "0.7"}))
    assert sr.changed(sr.post(client, "/song/track/t1/mix", {"gain": "0.7"})) == []


def test_a_songs_notes_fit_the_note_memo():
    gb = 1 << 30
    assert render._note_memo_bytes(0) == 96 << 20
    assert render._note_memo_bytes(16 * gb) == 256 << 20
    assert render._note_memo_bytes(128 * gb) == 512 << 20


def test_a_faders_stem_reuses_its_notes(client):
    client.get("/song/plan.json")
    before = render.NOTE_MEMO.lru.stats()
    sr.post(client, "/song/track/t1/mix", {"gain": "0.37"})
    client.get("/song/plan.json")
    after = render.NOTE_MEMO.lru.stats()
    assert after["misses"] == before["misses"] and after["hits"] > before["hits"]


def test_a_song_still_rendering_asks_for_passes_past_the_sections_own(client):
    """A head start plays its first section round and round (`HEAD_PASSES`)
    until the rest is in: pass 5 of a section with one pass is that pass,
    not a 404 for it and every source of it."""
    sec = client.get("/song/plan.json?head=1").json()["sections"][0]
    assert sec["passes"] > 5
    own = client.get(f"/song/live/{sec['section_id']}.json?p=0").json()
    far = client.get(f"/song/live/{sec['section_id']}.json?p=5")
    assert far.status_code == 200
    n = client.get("/song/plan.json?shape=1").json()["sections"][0]["passes"]
    assert far.json()["pass"] == 5 % n
    assert [t["id"] for t in far.json()["tracks"]] == [t["id"] for t in own["tracks"]]
    url = next(t["url"] for t in far.json()["tracks"] if t.get("url"))
    assert client.get(url).status_code == 200
    assert client.get(url.replace("?p=", "?p=5&x=")).status_code == 200


def test_a_section_an_edit_removed_is_nothing_not_an_error(client):
    url = next(
        t["url"]
        for t in client.get("/song/live/s1.json").json()["tracks"]
        if t.get("url")
    )
    gone = url.replace("/s1/", "/s9/")
    for path in (
        "/song/live/s9.json",
        "/song/live/s9/kicks.json",
        "/song/live/s9/t1/voice.json",
        gone,
    ):
        got = client.get(path)
        assert got.status_code == 204 and not got.content, path


def test_a_key_over_the_song_is_told_the_passs_own_kicks(client):
    from synthlab.studio import song_model as sm
    from synthlab.studio.fxrack import kick_loop

    the_song = client.app.state.svc.state.song
    i = sm.section_index(the_song, "s1")
    parts = sm.section_arrangement(the_song, the_song["sections"][i])
    want = sorted(kick_loop(parts.flatten().arr)[0])
    assert want
    got = client.get("/song/live/s1/kicks.json").json()["hits"]
    assert got == pytest.approx(want)


def test_a_synced_note_under_a_ramp_plays_the_tempo_it_is_held_at():
    from synthlab.studio import meter, songlive
    from synthlab.synth import Patch, at_bpm

    p = at_bpm(Patch(lfo_sync="1/4"), 120.0)
    lane = [(0.0, 1.0, "C3", 1.0, False), (6.0, 1.0, "C3", 1.0, False)]
    ramp = meter.Clock(120.0, 4.0, (60.0, 8.0, 0.0))
    first, last = songlive._events(lane, ramp, p, "12-TET", None)
    assert 1.9 < first["p"]["mod_lfo_rate"] < 2.0  # a cycle a beat, at ~116 bpm
    assert 1.1 < last["p"]["mod_lfo_rate"] < 1.3
    steady = songlive._events(lane, meter.Clock(120.0), p, "12-TET", None)
    assert all("p" not in e for e in steady)
