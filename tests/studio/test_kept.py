"""What a page keeps through an answer (studio/kept.py): the Sounds list and
the sound menu through a sound load, the clip drawer's list through a song
edit — and a whole page's answer to a page that already shows the view.

The answers are pinned by what they hold and a size they stay under, never
by a time.
"""

from __future__ import annotations

import json
import re
from html import unescape
from html.parser import HTMLParser
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from synthlab.studio.clips import save_clip
from synthlab.studio.factory import FACTORY
from synthlab.studio.server import create_app
from synthlab.studio.service import PAGE_REGIONS
from tests.studio.test_oob_refresh import CASES, _hx, _url

KEPT = re.compile(r'id="([\w-]+)"[^>]*?data-kept="(\w+)"')


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    return TestClient(create_app(data_dir=tmp_path))


def _view(client, name: str = "editor") -> str:
    """A page opened, its clip drawer shut (so without the drawer's list)."""
    return client.get(f"/view/{name}", headers={"X-Clip-Drawer": "shut"}).text


def _holding(html: str, view: str | None = "editor", only=()) -> dict:
    """The headers of a page that was sent `html`, as shell.js says them."""
    held = [f"{i}={k}" for i, k in KEPT.findall(html) if not only or i in only]
    if view:
        held.append(f"page={view}")
    return {**_hx(view or "song"), "X-Kept": " ".join(held)}


def _load(client, name: str, headers: dict):
    r = client.post("/fragment/factory/load", data={"name": name}, headers=headers)
    assert r.status_code == 200
    return r


NAMES = [p["name"] for p in FACTORY[:3]]


# --- a sound load ---------------------------------------------------------------


def test_a_sound_load_leaves_the_list_out(client):
    page = _view(client)
    assert len(KEPT.findall(page)) == 2, "the Sounds list and the sound menu"
    r = _load(client, NAMES[0], _holding(page))
    assert r.headers["HX-Retarget"] == "#view"
    assert r.headers["HX-Reswap"] == "outerMorph"
    assert "sound-card" not in r.text, "no card of the list"
    assert r.text.count("data-stub") == 1, "the menu is outside the view"
    assert len(r.content) < 650_000, "it was 1.9 MB"
    # the same key: the page holds it still, whatever it loads next
    assert set(KEPT.findall(r.text)) < set(KEPT.findall(page))
    # what it loaded is in it
    assert NAMES[0] in r.text
    assert "preview-ready" in r.headers["HX-Trigger"]


def test_a_page_that_says_nothing_gets_everything(client):
    page = _view(client)
    r = _load(client, NAMES[0], _hx("editor"))
    assert "HX-Retarget" not in r.headers
    assert r.text.count("sound-card") == page.count("sound-card") > 450
    assert "data-stub" not in r.text


def test_a_load_from_another_page_is_the_whole_page(client):
    """The Library's "Use" lands on Synths: nothing of it is there to keep."""
    library = _view(client, "library")
    r = _load(client, NAMES[0], _holding(library, "library"))
    assert "HX-Retarget" not in r.headers
    assert 'id="view"' in r.text


@pytest.mark.parametrize(
    "change",
    [
        ("/fragment/preset/save", {"name": "mine"}),
        ("/fragment/preset/rename", {"name": "zap", "new": "zip"}),
        ("/fragment/preset/delete", {"name": "zap"}),
    ],
    ids=["save", "rename", "delete"],
)
def test_yours_moves_the_lists_key(client, change):
    """A sound saved, renamed or deleted — on another tab, too — and the list
    this page holds is an old one: the next answer sends it whole."""
    client.post("/fragment/preset/save", data={"name": "zap"}, headers=_hx("editor"))
    page = _view(client)
    path, data = change
    r = client.post(path, data=data, headers=_hx("editor"))
    assert r.status_code == 200
    now = _view(client)
    assert dict(KEPT.findall(now)) != dict(KEPT.findall(page))
    r = _load(client, NAMES[1], _holding(page))
    assert "sound-card" in r.text, "the list went with it"
    assert '<template id="lane-sounds"' in r.text, "and so did the sound menu"
    assert set(KEPT.findall(r.text)) == set(KEPT.findall(now))
    # ...and with the keys it brought, the one after leaves it out again
    assert "sound-card" not in _load(client, NAMES[2], _holding(r.text)).text


def test_an_undo_is_kept_from_too(client):
    page = _view(client)
    _load(client, NAMES[0], _holding(page))
    r = client.post("/fragment/undo", headers=_holding(page))
    assert r.status_code == 200
    assert "sound-card" not in r.text
    assert len(r.content) < 650_000


def test_the_stubs_ask_for_what_they_stand_for(client):
    """A stub that met no list (the page was swapped meanwhile) loads it."""
    page = _view(client)
    r = _load(client, NAMES[0], _holding(page))
    keys = dict(KEPT.findall(page))
    stubs = re.findall(r"<[^>]*data-stub[^>]*>", r.text)
    for tag in stubs:
        block, url = (
            re.search(a, tag)[1] for a in (r'id="([\w-]+)"', r'hx-get="(.*?)"')
        )
        got = client.get(url, headers=_hx("editor"))
        assert got.status_code == 200
        assert f'data-kept="{keys[block]}"' in got.text
        assert "data-stub" not in got.text


class _Around(HTMLParser):
    """A page less `#view` and the named regions: its frame."""

    VOID = frozenset("area base br col embed hr img input link meta source".split())

    def __init__(self, without) -> None:
        super().__init__(convert_charrefs=True)
        self.without, self.out, self.skip = without, [], 0

    def handle_starttag(self, tag, attrs):
        if self.skip:
            self.skip += tag not in self.VOID
        elif dict(attrs).get("id") in self.without:
            self.skip = 1
        else:
            self.out.append((tag, tuple(attrs)))

    def handle_startendtag(self, tag, attrs):
        if not self.skip:
            self.out.append((tag, tuple(attrs)))

    def handle_endtag(self, tag):
        if self.skip:
            self.skip -= tag not in self.VOID

    def handle_data(self, data):
        if not self.skip and data.strip():
            self.out.append(data.strip())


def _frame(html: str, view: str) -> list:
    p = _Around({"view", "clip-library", *PAGE_REGIONS[view]})
    p.feed(html)
    return p.out


# the routes that answer with the whole page, and the page they are posted from
WHOLE = {
    "editor": "ab/load ab/slot_a agent/ab agent/apply agent/undo chaos dna"
    " factory/load hands layer/add layer/select mod/mix model panel/dice"
    " panel/lock panel/preset/load panel/reset preset/load recipe/load reset"
    " restore_prev sampler/clip sampler/rebake sampler/record sampler/resample"
    " sampler/sfz sampler/zone/add sampler/zones/map undo wavetable/clip"
    " wavetable/draw",
    "drums": "drums/bank/factory drums/kit drums/source",
    "perform": "layer/add layer/select /loop/edit /take/keys/notes",
    "map": "load",
    "clips": "/hub/keep /hub/tune/keep /hub/tune/update",
}
WHOLE_CASES = [
    c
    for c in CASES
    if c.path
    in {p if p[0] == "/" else f"/fragment/{p}" for p in WHOLE.get(c.view, "").split()}
]


@pytest.mark.parametrize("case", WHOLE_CASES, ids=[c.id for c in WHOLE_CASES])
def test_what_is_round_the_view_follows(tmp_path: Path, case):
    """The answer is the view alone: whatever an answer changes outside
    `#view` is a region, and comes with it. (A page's frame, less those, is
    the same before and after.)"""
    client = TestClient(create_app(data_dir=tmp_path))
    case.setup(client)
    before = client.get(f"/view/{case.view}").text
    data = case.data(client) if callable(case.data) else case.data
    files = case.files(client) if case.files else None
    r = client.post(
        _url(case, client), data=data, files=files, headers=_holding(before, case.view)
    )
    if r.headers.get("HX-Retarget") != "#view":
        pytest.skip("no whole page")
    after = client.get(f"/view/{case.view}").text
    a, b = _frame(before, case.view), _frame(after, case.view)
    assert a == b, [x for x in zip(a, b, strict=False) if x[0] != x[1]][:3]


# --- a song edit ----------------------------------------------------------------


def _song_page(client, clips: int = 40) -> str:
    """A song, a store of clips, and the Song page's drawer, open."""
    client.post("/song/start", data={"style": "melodic_techno"}, headers=_hx("song"))
    for i in range(clips):
        save_clip(client.app.state.studio.data_dir, f"hit {i:02d}", np.zeros(2205))
    return client.get("/fragment/clips?whole=1", headers=_hx("song")).text


def _uses(html: str) -> dict:
    return json.loads(
        unescape(re.search(r'id="clip-uses"[^>]*data-uses="(.*?)"', html)[1])
    )


def test_a_song_edit_leaves_the_clips_out(client):
    """The drawer's head follows every edit (an undo step holds a clip); its
    seven hundred rows do not go with it. It was 2.3 MB an edit."""
    drawer = _song_page(client)
    song = client.app.state.studio.song
    sec, hold = song["sections"][1]["id"], _holding(drawer, None)
    empty = len(
        client.post(
            f"/song/section/{sec}/repeats",
            data={"repeats": "3"},
            headers=hold | {"X-Clip-Drawer": "shut"},
        ).content
    )
    for path, data in [
        (f"/song/section/{sec}/clip", {"clip": "hit 03", "at_bar": "0"}),
        (f"/song/section/{sec}/repeats", {"repeats": "2"}),
        (f"/song/section/{sec}/duplicate", {}),
        ("/song/undo", {}),
        ("/song/undo", {}),
    ]:
        r = client.post(path, data=data, headers=hold)
        assert r.status_code == 200, (path, r.text[:200])
        assert "cd-clip" not in r.text, path
        assert len(r.content) < empty * 1.3, path
    # the drop is one of the song's takes now and a delete says so, without
    # the rows having been drawn again
    client.post(
        f"/song/section/{sec}/clip",
        data={"clip": "hit 03", "at_bar": "0"},
        headers=hold,
    )
    r = client.post(f"/song/section/{sec}/repeats", data={"repeats": "4"}, headers=hold)
    assert 'id="clip-rows"' in r.text and "data-stub" in r.text
    assert "audio blocks in the song" in _uses(r.text)["hit 03"]
    assert "hit 04" not in _uses(r.text)


def test_a_clip_come_or_gone_sends_the_list(client):
    drawer = _song_page(client, 6)
    hold = _holding(drawer, None)
    sec = client.app.state.studio.song["sections"][1]["id"]
    save_clip(client.app.state.studio.data_dir, "fresh", np.zeros(2205))
    r = client.post(f"/song/section/{sec}/clip", data={"clip": "fresh"}, headers=hold)
    assert 'data-name="fresh"' in r.text
    # a page that holds nothing (it never opened the drawer) gets the rows too
    r = client.post(
        f"/song/section/{sec}/clip", data={"clip": "fresh"}, headers=_hx("song")
    )
    assert 'data-name="fresh"' in r.text


def test_a_search_is_always_answered_with_rows(client):
    """Its rows replace the list: never a stub, whatever the page holds."""
    drawer = _song_page(client, 6)
    r = client.get("/fragment/clips", headers=_holding(drawer, None))
    assert r.text.count('<li class="cd-clip"') >= 6
    assert "data-stub" not in r.text
    found = client.get("/fragment/clips?q=hit 03", headers=_hx("song")).text
    assert KEPT.findall(found) != KEPT.findall(drawer), "a search is another list"


def test_a_song_edit_leaves_out_the_menus_it_did_not_change(client):
    """A section's menu, a track's and the starter sheet, in regions that are
    sent whole: a stub each while the page holds that very markup
    (`kept.keep`), and a menu the edit did change as it now is."""
    hx = _hx("song")
    client.post("/song/start", data={"style": "trance", "seed": "1"}, headers=hx)
    page = _view(client, "song")
    held = {k: v for k, v in KEPT.findall(page) if "menu-" in k or "sheet" in k}
    song = client.app.state.svc.state.song
    assert len(held) == len(song["sections"]) + len(song["tracks"]) + 1
    sid = song["sections"][1]["id"]
    say = {"X-Kept": " ".join(f"{k}={v}" for k, v in held.items())}
    r = client.post(
        f"/song/section/{sid}/repeats", data={"delta": "1"}, headers={**hx, **say}
    )
    stubs = re.findall(r'id="([\w-]+)" data-kept="\w+" data-stub', r.text)
    assert set(stubs) == set(held) - {f"secmenu-{sid}"}
    assert f'id="secmenu-{sid}" class=' in r.text
    client.post("/song/undo", headers=hx)
    whole = client.post(f"/song/section/{sid}/repeats", data={"delta": "1"}, headers=hx)
    assert "data-stub" not in whole.text
    assert len(r.text) < 0.7 * len(whole.text)
