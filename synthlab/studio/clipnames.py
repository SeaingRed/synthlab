"""Everything on disk that names a clip, in one place.

A clip is known by its name, so whatever keeps one has to follow a rename
and has to be asked before a delete. The session's own places (the song, the
clip lane, drum rows, revert points, undo) are `state/persist.py`'s; the
files' are here, and `StudioState.follow_clip_rename` and `clip_usage` put
the two together. A new file that keeps a clip's name is added to both
functions; `tests/studio/test_clip_names.py` has a case for each holder.

- a loop: its audio (`take`) and the free take it was shaped from
  (`free.take`);
- a clip cut from a live recording (`cut.of` in its meta): followed, never a
  use, because deleting the recording leaves the cut as it is;
- the Lab chop a clip was kept from: followed, not a use, as a cut's is;
- the Voice page's carrier: followed, not a use (another is picked there);
- the saved projects and their versions.
"""

from __future__ import annotations

from pathlib import Path

from . import keytakes, labchops, loops, projects, voice


def follow(data_dir: Path, old: str, new: str) -> None:
    """The clip `old` is now `new` (`clips.rename_clip` has moved it)."""
    loops.clip_renamed(data_dir, old, new)
    keytakes.clip_renamed(data_dir, old, new)
    labchops.clip_renamed(data_dir, old, new)
    voice.clip_renamed(data_dir, old, new)
    projects.remap_clips(data_dir, lambda c: new if c == old else c)


def used(data_dir: Path) -> dict[str, dict[str, list[str]]]:
    """What plays each clip: `{clip: {"loops": names, "projects": names}}`,
    a key only where there are any."""
    out: dict[str, dict[str, list[str]]] = {}
    for where, held in (
        ("loops", loops.using_clips(data_dir)),
        ("projects", projects.using(data_dir)),
    ):
        for clip, names in held.items():
            out.setdefault(clip, {})[where] = names
    return out
