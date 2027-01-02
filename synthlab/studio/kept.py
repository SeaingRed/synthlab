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
import re
import secrets

from fastapi import Request
from jinja2 import pass_context

from . import sounds

HEADER = "x-kept"
MAX_HEADER = 8000  # a block is some 30 characters; a full song has 60 menus
# the templates and the shipped sounds are fixed while the studio runs: a
# page left open over a restart gets every block once more
_RUN = secrets.token_hex(4)


def _key(*inputs) -> str:
    return hashlib.sha1(repr((_RUN, *inputs)).encode()).hexdigest()[:12]


def held(request: Request | None) -> dict[str, str]:
    """{block id: key}: what the asking page says it holds."""
    raw = request.headers.get(HEADER, "") if request is not None else ""
    pairs = (part.partition("=") for part in raw[:MAX_HEADER].split())
    return {name: key for name, eq, key in pairs if eq}


_OPENS = re.compile(r"\s*<([a-z]+)([^>]*)>")


@pass_context
def keep(ctx, html: str, block: str) -> str:
    """The `keep` filter, round one element whose id is `block`: a block an
    edit seldom changes inside a region it does (a section's menu, the
    starter sheet), keyed by its own markup — so there are no inputs to
    list, and it is drawn here even when it is then not sent. The page holds
    that very markup: a stub of it, which shell.js puts the live element
    back in place of."""
    m = _OPENS.match(html)
    key = _key(html)
    if held(ctx.get("request")).get(block) == key:
        return f'<{m[1]} id="{block}" data-kept="{key}" data-stub></{m[1]}>'
    return f'<{m[1]}{m[2]} data-kept="{key}">{html[m.end() :]}'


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
