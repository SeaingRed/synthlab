"""What changed between two saved sessions, in words, and one change put back.

`changes(old, new)` compares two project payloads (`project_payload`) and
lists the net change a part at a time: a track, a pattern, a section, a song
setting, or a part of the session outside the song (the sound on Synths, the
loop, the master chain). Net: a value moved and moved back is no change.
`put_back(song, old, kind, id)` makes one of the song's parts what it was in
`old`, with what it needs (a section's patterns, a track's blocks). Pure: the
caller commits it (`StudioState.edit_song`, one undo step).
"""

from __future__ import annotations

from copy import deepcopy

from . import song_model as sm
from .fxrack import FX_UNITS
from .gen import chordtrack
from .song_model import SongError

# song fields said as one line each, in this order
SETTINGS = {
    "title": "Title",
    "bpm": "Tempo",
    "root": "Key",
    "scale_name": "Scale",
    "meter": "Time signature",
    "swing": "Swing",
    "drum_swing": "Drum swing",
    "drum_humanize": "Drum humanise",
    "chords": "Chords",
    "returns": "Return effects",
    "long": "Long recordings",
}
_SCALARS = (str, int, float, bool, type(None))
_QUIET = ("tracks", "sections", "patterns", "gen", "migration_note")  # not settings
# the session outside the song: (id, name, payload keys)
SESSION = (
    ("sound", "The sound on Synths", ("patch", "curves", "layers", "macros")),
    ("loop", "The loop and its beat", ("arrangement",)),
    ("master", "Master effects", ("fx_master",)),
    ("drumfx", "The loop's drum effects", ("fx_drums",)),
    ("beats", "Saved beats", ("drum_bank",)),
    ("voice", "The Voice page", ("voice",)),
)
SESSION_KEYS = {sid: keys for sid, _name, keys in SESSION}


def _pct(v) -> str:
    return f"{round(float(v or 0) * 100)}%"


def _val(v) -> str:
    if isinstance(v, bool):
        return "on" if v else "off"
    return f"{v:g}" if isinstance(v, (int, float)) else str(v if v else "none")


def _n(n: int, what: str) -> str:
    return f"{n} {what}{'' if n == 1 else 's'}"


def _moved(a: dict, b: dict, skip=()) -> list[str]:
    return [
        k for k in dict.fromkeys([*a, *b]) if k not in skip and a.get(k) != b.get(k)
    ]


def _counts(a: set, b: set, what: str) -> list[str]:
    out = []
    if b - a:
        out.append(f"{_n(len(b - a), what)} added")
    if a - b:
        out.append(f"{_n(len(a - b), what)} removed")
    return out


def _unit(u: dict) -> str:
    kind = str(u.get("kind"))
    return FX_UNITS[kind]["label"] if kind in FX_UNITS else kind


def _chords(song: dict) -> str:
    slots = (song.get("chords") or {}).get("slots") or ()
    said = [chordtrack.roman(song, s) for s in slots]
    return " ".join(said[:8]) + (" …" if len(said) > 8 else "") or "none"


def _fx(a: list, b: list) -> list[str]:
    def ids(chain):
        return {str(u.get("id") or (i, u.get("kind"))): u for i, u in enumerate(chain)}

    old, new = ids(a or []), ids(b or [])
    out = [f"{_unit(new[k])} added" for k in new if k not in old]
    out += [f"{_unit(old[k])} removed" for k in old if k not in new]
    out += [f"{_unit(new[k])} changed" for k in new if k in old and new[k] != old[k]]
    return out or ["effects reordered"]


def _sound(a: dict, b: dict) -> str:
    from .paramui import UI  # lazy: a big table, only for a sound that moved

    if a.get("name") != b.get("name"):
        return f"sound: {_val(a.get('name'))} → {_val(b.get('name'))}"
    names = [UI[k].label if k in UI else k for k in _moved(a, b)]
    more = f" and {len(names) - 3} more" if len(names) > 3 else ""
    return "sound: " + ", ".join(names[:3]) + more


def _track(a: dict, b: dict) -> list[str]:
    out = []
    for k in _moved(a, b, ("role", "id", "kind")):
        x, y = a.get(k), b.get(k)
        if k == "name":
            out.append(f"renamed from “{x}”")
        elif k == "gain":
            out.append(f"level {_pct(x)} → {_pct(y)}")
        elif k in ("mute", "solo"):
            out.append(f"{k} {'on' if y else 'off'}")
        elif k == "fx":
            out += _fx(x, y)
        elif k == "patch":
            out.append(_sound(x or {}, y or {}))
        elif k.startswith("drum_"):
            out.append("kit")
        elif isinstance(x, _SCALARS) and isinstance(y, _SCALARS):
            out.append(f"{k} {_val(x)} → {_val(y)}")
        else:
            out.append({"curves": "drawn curves"}.get(k, k.replace("_", " ")))
    return list(dict.fromkeys(out))


def _starts(p: dict) -> set:
    """A note pattern's notes: where each pitch's held run begins."""
    cells = {(c[0], c[1]) for c in p.get("cells") or ()}
    cuts = {tuple(c) if isinstance(c, list) else c for c in p.get("cuts") or ()}
    return {(n, s) for n, s in cells if (n, s - 1) not in cells or {(n, s), s} & cuts}


def _pattern(a: dict, b: dict) -> list[str]:
    drums = b.get("kind") == "drums"
    if drums:
        old, new = ({tuple(h) for h in p.get("drums") or ()} for p in (a, b))
        out = _counts(old, new, "hit")
    else:
        out = _counts(_starts(a), _starts(b), "note")
    rest = _moved(a, b, ("color", "gen", "id", "kind", "drums", "cells"))
    if not drums and not out and a.get("cells") != b.get("cells"):
        out.append("note lengths")
    if "name" in rest:
        out.append(f"renamed from “{a.get('name')}”")
    if "bars" in rest:
        out.append(f"length {a.get('bars')} → {_n(b.get('bars') or 0, 'bar')}")
    if {"steps", "steps_per_bar"} & set(rest):
        out.append("grid")
    if {"velocities", "drum_vel", "hits"} & set(rest) or any(
        k.startswith("note_") for k in rest
    ):
        out.append("velocity and feel")
    return out or (["settings"] if rest else [])


def _name(items: dict, key: str) -> str:
    return (items.get(key) or {}).get("name") or "another"


def _section(a: dict, b: dict, old: dict, new: dict) -> list[str]:
    tracks = {t["id"]: t for s in (old, new) for t in s["tracks"]}
    pats = {**old["patterns"], **new["patterns"]}
    out = []
    for k in _moved(a, b, ("id", "color")):
        x, y = a.get(k), b.get(k)
        if k == "name":
            out.append(f"renamed from “{x}”")
        elif k == "bars":
            out.append(f"length {x} → {_n(y, 'bar')}")
        elif k == "repeats":
            out.append(f"plays {x} → {_n(y, 'time')}")
        elif k == "cells":
            for t in _moved(x or {}, y or {}):
                p, q = (x or {}).get(t), (y or {}).get(t)
                said = (
                    f"“{_name(pats, q)}” added"
                    if not p
                    else f"“{_name(pats, p)}” removed"
                    if not q
                    else f"“{_name(pats, p)}” → “{_name(pats, q)}”"
                )
                out.append(f"{_name(tracks, t)}: {said}")
        elif k == "audio":
            for t in dict.fromkeys(c.get("track_id") for c in [*(x or ()), *(y or ())]):
                p, q = ([c for c in v or () if c.get("track_id") == t] for v in (x, y))
                if p != q:
                    more = len(q) - len(p)
                    said = (
                        f"{_n(abs(more), 'clip')} {'added' if more > 0 else 'removed'}"
                        if more
                        else "clips moved or changed"
                    )
                    out.append(f"{_name(tracks, t)}: {said}")
        elif k == "auto":
            on = [_name(tracks, t) for t in _moved(x or {}, y or {})]
            few = " and ".join(on) if len(on) < 3 else _n(len(on), "track")
            out.append(f"automation on {few}")
        else:
            out.append(k.replace("_", " "))
    return out


def _row(kind, id_, name, how, what=(), can=True) -> dict:
    return {
        "kind": kind,
        "id": id_,
        "name": name,
        "how": how,
        "what": list(what),
        "can": can,
    }


def _song(old: dict, new: dict) -> list[dict]:
    out = []
    for k in _moved(old, new, _QUIET):
        x, y = old.get(k), new.get(k)
        plain = isinstance(x, _SCALARS) and isinstance(y, _SCALARS)
        what = [f"{_val(x)} → {_val(y)}"] if plain else []
        if k == "chords":
            p, q = _chords(old), _chords(new)
            what = [f"{p} → {q}" if p != q else "lengths or voicing"]
        name = SETTINGS.get(k, k.replace("_", " ").capitalize())
        out.append(_row("setting", k, name, "changed", what))
    out.sort(key=lambda r: list(SETTINGS).index(r["id"]) if r["id"] in SETTINGS else 99)
    for kind, field in (("section", "sections"), ("track", "tracks")):
        a, b = ({x["id"]: x for x in s[field]} for s in (old, new))
        both = [i for i in b if i in a]
        for i in b:
            if i not in a:
                out.append(_row(kind, i, b[i]["name"], "added"))
            elif a[i] != b[i]:
                what = (
                    _track(a[i], b[i])
                    if kind == "track"
                    else _section(a[i], b[i], old, new)
                )
                if what:
                    out.append(_row(kind, i, b[i]["name"], "changed", what))
        out += [_row(kind, i, a[i]["name"], "removed") for i in a if i not in b]
        if both != [i for i in a if i in b]:
            out.append(_row("order", field, f"Order of the {field}", "changed"))
    a, b = old["patterns"], new["patterns"]
    for i in dict.fromkeys([*b, *a]):
        if i not in a:
            used = bool(sm.pattern_usage(new, i))
            out.append(_row("pattern", i, b[i]["name"], "added", can=not used))
        elif i not in b:
            out.append(_row("pattern", i, a[i]["name"], "removed"))
        elif a[i] != b[i] and (what := _pattern(a[i], b[i])):
            out.append(_row("pattern", i, b[i]["name"], "changed", what))
    return out


def changes(old: dict, new: dict) -> list[dict]:
    """The net change from payload `old` to payload `new`: rows of `kind`
    (setting, section, track, order, pattern, session), `id`, `name`, `how`
    (added, removed, changed), `what` (words) and `can` (it can be put back
    alone)."""
    out = []
    if old.get("song") and new.get("song"):
        out = _song(old["song"], new["song"])
    elif old.get("song") != new.get("song"):
        out = [_row("session", "song", "The song", "changed", can=False)]
    for sid, name, keys in SESSION:
        if any((old.get(k) or None) != (new.get(k) or None) for k in keys):
            out.append(_row("session", sid, name, "changed"))
    return out


def say(row: dict) -> str:
    """A row as one line."""
    if row["how"] != "changed":
        return f"{row['kind'].capitalize()} “{row['name']}” {row['how']}"
    what = ", ".join(row["what"][:3])
    more = f" and {len(row['what']) - 3} more" if len(row["what"]) > 3 else ""
    return f"{row['name']}: {what}{more}" if what else f"{row['name']} changed"


def brief(rows: list[dict]) -> list[str]:
    """All the rows in a line's worth: a few in full, many as counts."""
    if len(rows) <= 2:
        return [say(r) for r in rows]
    alone = [r["name"] for r in rows if r["kind"] in ("setting", "session")]
    out = alone[:3]
    if len(alone) > 3:
        out.append(f"{len(alone) - 3} more settings")
    for kind in ("section", "track", "pattern"):
        if n := sum(r["kind"] == kind for r in rows):
            out.append(_n(n, kind))
    if any(r["kind"] == "order" for r in rows):
        out.append("the order")
    return out


# -- one part put back ---------------------------------------------------------


def _patterns_for(song: dict, section: dict, old: dict) -> None:
    for pid in section["cells"].values():
        if pid and pid not in song["patterns"] and pid in old["patterns"]:
            song["patterns"][pid] = deepcopy(old["patterns"][pid])


def _only(section: dict, tracks: set) -> dict:
    """A section without what belongs to tracks that are not here."""
    out = {
        k: {t: v for t, v in x.items() if t in tracks} if k in _BY_TRACK else x
        for k, x in deepcopy(section).items()
    }
    out["audio"] = [c for c in out.get("audio") or () if c.get("track_id") in tracks]
    return out


_BY_TRACK = ("cells", "auto", "spans", "stacks")  # a section's fields keyed by track id


def _insert(items: list, item: dict, olds: list) -> None:
    """`item` after the nearest of the ones that stood before it."""
    ids = [x["id"] for x in olds]
    at = [x["id"] for x in items]
    before = [i for i in ids[: ids.index(item["id"])] if i in at]
    items.insert(at.index(before[-1]) + 1 if before else 0, item)


def _put_track(song: dict, old: dict, tid: str, was: dict | None) -> None:
    at = next((i for i, t in enumerate(song["tracks"]) if t["id"] == tid), None)
    if was and at is not None:
        song["tracks"][at] = deepcopy(was)
        return
    if not was:  # added since: out again, with its blocks
        for s in song["sections"]:
            for k in _BY_TRACK:
                (s.get(k) or {}).pop(tid, None)
            s["audio"] = [c for c in s["audio"] if c["track_id"] != tid]
        if using := sm.remove_track(song, tid):
            raise SongError(
                f"That track still plays {using[0]}: remove it there first."
            )
        return
    _insert(song["tracks"], deepcopy(was), old["tracks"])
    here = {s["id"]: s for s in song["sections"]}
    for s in old["sections"]:
        if (to := here.get(s["id"])) is None:
            continue
        for k in _BY_TRACK:
            if tid in (s.get(k) or {}):
                to.setdefault(k, {})[tid] = deepcopy(s[k][tid])
        to["audio"] += deepcopy([c for c in s["audio"] if c["track_id"] == tid])
        _patterns_for(song, to, old)


def put_back(song: dict, old: dict, kind: str, id_: str) -> None:
    """Make one part of `song` (edited in place) what it is in `old`."""
    if kind == "setting" and id_ not in _QUIET:
        if id_ in old:
            song[id_] = deepcopy(old[id_])
        else:
            song.pop(id_, None)
    elif kind == "order" and id_ in ("tracks", "sections"):
        was = {x["id"]: i for i, x in enumerate(old[id_])}
        kept = sorted(
            (x for x in song[id_] if x["id"] in was), key=lambda x: was[x["id"]]
        )
        turn = iter(kept)  # (one added since keeps its place)
        song[id_] = [next(turn) if x["id"] in was else x for x in song[id_]]
    elif kind == "pattern":
        if id_ in old["patterns"]:
            song["patterns"][id_] = deepcopy(old["patterns"][id_])
        elif using := sm.remove_pattern(song, id_):
            raise SongError(f"“{using[0]}” plays that pattern: put the section back.")
    elif kind == "track":
        was = next((t for t in old["tracks"] if t["id"] == id_), None)
        _put_track(song, old, id_, was)
    elif kind == "section":
        was = next((s for s in old["sections"] if s["id"] == id_), None)
        at = next((i for i, s in enumerate(song["sections"]) if s["id"] == id_), None)
        if was is None:
            sm.remove_section(song, id_)
            return
        was = _only(was, {t["id"] for t in song["tracks"]})
        if at is None:
            _insert(song["sections"], was, old["sections"])
        else:
            song["sections"][at] = was
        _patterns_for(song, was, old)
    else:
        raise SongError("That change can't be put back on its own.")
