"""The big blocks a page keeps through a whole-page answer.

A sound loaded, an undo, a reset answer with the whole page, morphed in
(`Page.full_view_page`) — and half of it was the Sounds list, a thousand
cards that had not changed. A kept block carries `data-kept`, a key of what
it draws; the page names the ones it holds on every request that morphs
(`X-Kept: <id>=<key> …`, shell.js), and the template then draws a stub in
the block's place, which the morph skips (shell.js again): the element
stays as it is, its filters, folds, scroll place and focus with it.

`page=<view>` says the page shows that view: a whole page's answer is then
the view alone, into `#view`, with the regions round it that moved — the
frame (the keyboard dock, the palette, the menus) is the page's already.

The key is of the block's inputs, so a block that did change — a sound
saved on another tab — is sent whole. A stub that meets no such block (the
page was swapped while the answer was on its way) loads it (`hx-trigger`).

**Only a block nothing else redraws in part may be kept**: an out-of-band
region inside one would change it under its key.
"""

from __future__ import annotations

import hashlib
import secrets

from fastapi import Request

from . import sounds

HEADER = "x-kept"
# the templates and the shipped sounds are fixed while the studio runs: a
# page left open over a restart gets every block once more
_RUN = secrets.token_hex(4)


def _key(*inputs) -> str:
    return hashlib.sha1(repr((_RUN, *inputs)).encode()).hexdigest()[:12]


def held(request: Request | None) -> dict[str, str]:
    """{block id: key}: what the asking page says it holds."""
    raw = request.headers.get(HEADER, "") if request is not None else ""
    pairs = (part.partition("=") for part in raw[:400].split())
    return {name: key for name, eq, key in pairs if eq}


def list_key(saved: list[dict]) -> str:
    """Synths' Sounds list (fragments/presets.html): yours, as
    `sounds.yours` lists them; the shelves under it ship with the studio."""
    return _key("list", saved)


def clips_key(view: str, lib: dict, loops: tuple, bars: dict) -> str:
    """The clip drawer's list (fragments/clip_list.html) as `library` drew
    it: every row, the Loops, the stems, the section Place puts a clip in —
    and not where the session uses a clip. Each step of the song's undo ring
    moves that, and the drawer's head says it beside the list
    (`#clip-uses`): seven hundred clips went with every song edit."""
    rows = [
        (g["key"], g["label"], [(c["name"], c["detail"], c["lab"]) for c in g["clips"]])
        for g in lib["groups"]
    ]
    section = lib["place"].get("section") if lib["place"] else None
    return _key("clips", view, lib["q"], rows, lib["stems"], section, loops, bars)


def menu_key(state, saved: list[dict]) -> str:
    """The one sound menu (fragments/sound_menu.html): yours and the ★."""
    return _key("menu", saved, sorted(sounds.favourites(state.data_dir)))
