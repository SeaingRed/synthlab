"""Undo: the patch ring, the step grids' ring and the song's ring.

The patch ring (`_history`, coalesced by `_history_at`) belongs to the
edited slot, and holds the session FX racks' edits too (`push_fx_undo`: a
step that is one scope's chain, not the patch): `Layers.select_layer` and
`SongBridge.edit_track` swap it out whole and `Persistence._apply` empties
it; only this module pushes to it or pops from it. The pattern ring
(`_pattern_undo`) is session-wide, each step tagged with the slot it was
taken on; a section opened in the loop is one step that holds the whole
loop (`SongBridge.restore_whole_loop`). Takes have their own undo
(`take_history`), which the song routes push and pop.

The song ring (`_song_undo` / `_song_redo`, studio `docs/song.md`, "Undo
and redo") holds whole songs: a step is the song as it was before one
edit. It is this module's alone. Nothing else has to tell it when the song
is replaced (a project import, a revert or reset of the "song" scope, the
v2 migration's note): it remembers which song object its steps lead to
(`_song_undo_head`) and empties itself when the session's song is another.

The master chain belongs to both: the loop and the song play through it. An
edit of it is a step of the patch ring AND of the song's (`push_fx_undo`),
each holding the chain before and after. A step moves the chain only while
the chain is what that step left, so an edit undone in one ring (or a chain
replaced since) is passed over in the other, and no undo takes two edits back.

A mixin: an undo step is a snapshot of `patch` / `arrangement`, and a pop
assigns them.
"""

from __future__ import annotations

import copy
import json
import math
from dataclasses import fields, replace
from pathlib import Path

from ...sequencer import midi as midi_of
from ...synth import Patch
from .. import lane as ln
from .. import song_model as sm
from .model import (
    DRUM_LANE,
    DRUM_LOOP_FIELDS,
    LOOP_FIELDS,
    NOTE_LANE,
    Arrangement,
    _map_song,
    _patch_from_json,
    _patch_to_json,
    loop_window,
    notes_window,
    song_clip_names,
)

# what a track's sound is (`SongBridge.mirror_patch_to_track` writes exactly
# these while it is edited): a synth track's patch, curves and FX; the drums
# track's kit and its bus FX. A track holds its own kind's keys only.
_TRACK_SOUND = (
    "patch",
    "curves",
    "fx",
    "drum_params",
    "drum_mix",
    "drum_samples",
    "drum_chokes",
    "drum_fx",
)


# what marks a step of the patch ring as an FX rack's (`push_fx_undo`): the
# scope whose chain it holds. A patch's JSON has no such key.
_FX_STEP = "fx_scope"

# what a patch step also keeps (`patch_snapshot`): the "sound" baseline as it
# was when the step was taken. A load moves the baseline (`load_sound`), so
# Ctrl+Z back across one — a resample, a picked sound — landed on the saved
# sound with "edited" still lit against the sound it had undone.
_SOUND_BASE = "sound_base"

# what a patch step also keeps when a form post took it (`push_history`'s
# `after`): the fields that post moved. Only a post moving the same fields
# joins it — a slider's drag — so a discrete edit landing inside the window
# (an unplug 0.4 s after a patch-bay drag) is a step of its own, not folded
# into the drag's step and left with nothing to undo.
_MOVED = "moved"

# what a patch step also keeps when one press replaced the patch AND emptied
# a rack (`push_undo_step(also_fx=)`: Resample ↻ bakes the layer's FX into
# the sample and empties the layer rack): that scope's chain as it was, so
# one Ctrl+Z gives both back — two steps would leave a sampler of baked FX
# playing through the FX again, or the old synth with no FX.
_FX_ALSO = "fx_also"

# what a patch step also keeps when a drag took it (`push_undo_step(key=)`: a
# sound macro moving a patch and its rack): the drag's key, so its next
# posts join the step rather than each being one
_KEY = "drag_key"
# the macros' knob positions before the step (`knob_positions`): a knob
# moves a patch, so undoing the patch puts the knob back with it
_KNOBS = "knobs"
# what a patch step also keeps when one press changed more of the sound than
# the patch (`StudioState.sound_step`: a Sound's load, which replaces the
# other lanes, the main lane's FX, the curves, the master chain, the
# macros): all of that as it was (`undo_stack`), so Ctrl+Z puts the whole
# sound back, not just its patch under the new lanes
_STACK = "stack"
# which step it is, one object for as long as anybody holds it: {"undone":
# bool}, as a song step's. Who made the step (a turn of the Assistant) keeps
# it, and knows by it whether its step is the newest and whether it stands
_STAMP = "stamp"


def _sound_of(track: dict) -> dict:
    return {k: track[k] for k in _TRACK_SOUND if k in track}


def monotonic() -> float:
    """The undo ring's clock, read off the package on every call: it has
    always been patchable as `synthlab.studio.state.monotonic`
    (tests/studio/test_reset.py), and stays so."""
    from . import monotonic as clock

    return clock()


class History:
    """The patch undo ring and the pattern undo ring."""

    # the session's fields this unit reads or writes (all set in
    # StudioState.__init__; test_state_split.py holds this list to the code)
    patch: Patch
    arrangement: Arrangement
    _history: list[dict]
    _history_at: float
    _pattern_undo: list[dict]
    _song_undo: list[dict]
    _song_redo: list[dict]
    _song_undo_at: float
    _song_undo_head: dict | None
    _song_undo_sound: dict | None
    fx_master: list
    active_layer: int
    baselines: dict
    macros: list[dict]
    beat_var: str
    song: dict
    song_edit_track: str | None
    loop_edit: dict[int, dict]
    hand_on: bool
    hand_live: int
    data_dir: Path
    grid_span: int
    grid_oct: int
    layers: list[dict]
    perform_slots: list[dict] | None

    def stash_for_load(self) -> None:
        """Before a load replaces the patch: the outgoing one goes to
        "before last load" *and* is its own undo step (never coalesced into
        a slider drag that happened a moment earlier)."""
        self.stash_prev()
        self._history_at = -1e9
        self.push_history()

    UNDO_CAP = 32
    UNDO_COALESCE_S = 1.0

    def push_history(self, after: Patch | None = None) -> None:
        """Snapshot the patch before a mutation. Pushes landing within
        UNDO_COALESCE_S of the last keep only the first snapshot — a slider
        drag posts every 150ms and must undo as ONE step. (Never into an FX
        step: a patch tweak just after a knob in a rack is a step of its
        own.) `after`, the patch a form post is about to set: only a push
        moving the same fields joins (`_MOVED`), and a post moving none
        is no step at all (Ctrl+Z would have undone nothing)."""
        moved = None
        if after is not None:
            moved = [
                f.name
                for f in fields(Patch)
                if getattr(after, f.name) != getattr(self.patch, f.name)
            ]
            if not moved:
                return
        now = monotonic()
        last = self._history[-1] if self._history else {}
        joins = last and _FX_STEP not in last and last.get(_MOVED) == moved
        if joins and now - self._history_at < self.UNDO_COALESCE_S:
            self._history_at = now
            return
        step = self.patch_snapshot()
        if moved is not None:
            step[_MOVED] = moved
        self._history.append(step)
        del self._history[: -self.UNDO_CAP]
        self._history_at = now

    def top_undo_step(self) -> dict | None:
        """The patch ring's newest step (a whole-loop pattern step keeps the
        one its load pushed: `restore_whole_loop` drops it again)."""
        return self._history[-1] if self._history else None

    def sound_undo_stamp(self) -> dict | None:
        """The stamp of the patch ring's newest step; None when it has none
        (or there is no step)."""
        return (self.top_undo_step() or {}).get(_STAMP)

    def drop_undo_step(self, stamp: dict) -> None:
        """The newest step goes unused when it is the one with `stamp`: what
        made it ended with the sound as it was."""
        if self.sound_undo_stamp() is stamp:
            self._history.pop()

    def patch_snapshot(self) -> dict:
        """The live patch as the undo ring stores it (see `push_undo_step`),
        with the "sound" baseline of the moment (`_SOUND_BASE`)."""
        return _patch_to_json(self.patch) | {
            _SOUND_BASE: self.baselines.get("sound"),
            _KNOBS: self.knob_positions(),
        }

    def knob_positions(self) -> list[dict]:
        """Each macro's knob value, with whose it is (owner, the sound it
        came with, its name): what `put_knobs_back` restores."""
        return [
            {
                "owner": m.get("owner", ""),
                "sound": m.get("sound", ""),
                "name": m.get("name", ""),
                "value": m.get("value", 0.0),
            }
            for m in self.macros
        ]

    def put_knobs_back(self, knobs) -> None:
        """Knob values from `knob_positions`, each only onto the macro that
        is still the same one (a load since then put other knobs there)."""
        for i, k in enumerate(knobs if isinstance(knobs, list) else []):
            if i >= len(self.macros) or not isinstance(k, dict):
                continue
            m = self.macros[i]
            same = all(m.get(f, "") == k.get(f, "") for f in ("owner", "sound", "name"))
            if same:
                m["value"] = min(1.0, max(0.0, float(k.get("value") or 0.0)))

    def push_undo_step(
        self,
        before: dict,
        also_fx: tuple[str, list] | None = None,
        *,
        key: str | None = None,
        joins: bool = False,
        stamp: dict | None = None,
    ) -> None:
        """`before` (a `patch_snapshot`) as ONE undo step of its own — never
        coalesced into a drag a moment earlier — when the patch has moved
        off it since. For the whole-scope actions (the reset menu's revert
        and defaults), which replace the patch without going through
        `push_history`: Ctrl+Z after them used to skip the pre-reset sound.
        `also_fx` (scope, a copy of its chain before the edit): the same
        step gives that rack back too (`_FX_ALSO`), kept when either the
        patch or the chain moved. `key` (a sound macro's drag, which moves
        a patch and its rack together): posts with the same key inside
        `UNDO_COALESCE_S` of the last join its step; `joins` (a later post
        of the same drag) does however long the drag takes. `stamp`: the
        step's own, for whoever made it (`_STAMP`, `sound_undo_stamp`)."""
        if key is not None:
            last = self._history[-1] if self._history else {}
            now = monotonic()
            recent = joins or now - self._history_at < self.UNDO_COALESCE_S
            if last.get(_KEY) == key and recent:
                self._history_at = now
                return
        patch_still = _patch_to_json(self.patch) == {
            k: v for k, v in before.items() if k not in (_SOUND_BASE, _KNOBS, _STACK)
        }
        if _KNOBS in before and before[_KNOBS] != self.knob_positions():
            patch_still = False
        if _STACK in before and before[_STACK] != self.undo_stack():
            patch_still = False
        if also_fx is not None:
            scope, chain = also_fx
            if self.fx_chain(scope) != chain:
                patch_still = False
                before = before | {
                    _FX_ALSO: {"scope": scope, "chain": copy.deepcopy(chain)}
                }
        if patch_still:
            return
        if key is not None:
            before = before | {_KEY: key}
        if stamp is not None:
            before = before | {_STAMP: stamp}
        self._history.append(before)
        del self._history[: -self.UNDO_CAP]
        # the next edit is a fresh step — unless it is this drag's next post
        self._history_at = monotonic() if key is not None else -1e9

    # what a pattern undo step holds: both grids' cells, lanes and shapes
    PATTERN_FIELDS = (
        "cells",
        "velocities",
        "slides",
        "cuts",
        "note_chance",  # the note grid's chance lane
        "bars",
        "steps_per_bar",
        "drums",
        "drum_vel",
        "drum_bars",
        "drum_steps",
        "drum_hits",
        "drum_row_swing",
        # the beat's kit and mics (a bank slot or a beat loads them)
        "drum_kit",
        "drum_mics",
        # the bar: a meter change is one step (`set_meter`), and undoing it
        # puts every grid back in the meter its steps are counted in
        "meter",
        # the loop's chord track (Perform's chord lane): its edits are steps too
        "chords",
        # the note grid's timing inside a step (free record's loops): it
        # goes back with the notes it sits on
        "note_nudge",
        # each note's own feel (a take as played): likewise
        "note_feel",
        # parameter locks: likewise
        "note_locks",
    )

    def pattern_snapshot(self) -> dict:
        """The step grids as one pattern undo step (`push_pattern_undo`),
        tagged with the layer whose cells `arrangement.cells` holds."""
        a = self.arrangement
        snap = {k: copy.deepcopy(getattr(a, k)) for k in self.PATTERN_FIELDS}
        # (and with the beat variation the drum grid held: `variation_undone`)
        out = {"layer": self.active_layer, "arr": snap, "var": self.beat_var}
        # (and with the hand whose lanes these are: absent for the loop's own)
        return out | ({"hand": self.hand_live} if self.hand_live else {})

    def push_pattern_undo(self, before: dict | None = None) -> None:
        """`before` (a `pattern_snapshot`, default: now) as one pattern undo
        step, unless the grids already equal the newest step."""
        before = before or self.pattern_snapshot()
        if self._pattern_undo and self._pattern_undo[-1] == before:
            return
        self._pattern_undo.append(before)
        del self._pattern_undo[: -self.UNDO_CAP]

    def pop_pattern_undo(self) -> str | None:
        """Put the grids back as the newest step had them. Returns why it
        could not (nothing to undo; the step belongs to another layer —
        its cells are that slot's, and the slot on screen is not it)."""
        while self._pattern_undo:
            if self._pattern_undo[-1].get("hand", 0) != self.hand_live:
                if self.hand_on:
                    return "That edit was on the other hand: edit that hand to undo it."
                self._pattern_undo.pop()  # (one sound again: nowhere to show it)
                continue
            step = self._pattern_undo.pop()
            for lane, e in list(self.loop_edit.items()):
                if step is e["mark"]:
                    # back past the step that opened a saved loop: the lane
                    # is the working loop's again, and the loop keeps what
                    # it had
                    del self.loop_edit[lane]
            if "slots" in step:
                # a slot of Perform's launcher filled, moved or cleared: the
                # launcher as it was (what plays is not touched)
                self.perform_slots = step["slots"]
                return None
            self.put_hand_notes(step.get("hand_notes"))  # (it replaced both hands')
            whole = step.get("whole")  # a section opened, a lane's sound
            kit = step.get("kit")  # a kit applied (`apply_kit`)
            same_kit = kit is None or kit == self.kit_snapshot()
            if (
                whole is None
                and "hand_notes" not in step
                and same_kit
                and step["arr"] == self.pattern_snapshot()["arr"]
            ):
                continue  # nothing to see: undo the one before it
            if whole is not None:
                # the loop as it was before a section or a lane's sound
                # replaced it whole — from the lane it was taken on, which
                # it holds (a lane head's new lane moved the edit away)
                if step["layer"] != self.active_layer:
                    self.select_layer(step["layer"])
                self.put_hand_whole(step.get("hand_whole"))  # (a launch: both hands')
                self.restore_whole_loop(whole)
                return None
            if step["layer"] != self.active_layer:
                self._pattern_undo.clear()
                return "That edit was on another layer — nothing to undo here."
            self.variation_undone(step.get("var"))
            was = self.arrangement.meter
            back = step["arr"].get("meter", was)
            if back != was:  # the lanes the step does not hold follow
                self.fit_other_lanes(was, back)
            self.arrangement = replace(self.arrangement, **step["arr"])
            if kit is not None:
                self.put_kit(kit)
            if "played" in step:  # a take's loop placed again by its length
                from .. import loops  # lazy: loops reads the model this package holds

                # (`/loop/length`): its notes as played back too
                name, played = step["played"]
                loops.update(self.data_dir, name, played=played)
            return None
        return "Nothing to undo in the pattern."

    def can_undo_pattern(self) -> bool:
        return bool(self._pattern_undo)

    def newest_pattern_step(self) -> dict | None:
        """The step Ctrl+Z would undo next (the loop coach's ↶ Reverse asks
        whether it is still the one its Accept pushed)."""
        return self._pattern_undo[-1] if self._pattern_undo else None

    def show_notes(self) -> None:
        """The piano roll's window (`grid_span`, `grid_oct`) moved to where
        the note grid's notes are — after anything that puts notes on the
        grid from elsewhere (a loop, a take, a section, a generated part),
        so none lands out of sight ("48 hidden notes"). The notes are never
        moved: the window is (`notes_window`). An empty grid keeps it."""
        # a cell each, so a window is chosen by how much of the notes it shows
        midis = sorted(midi_of(p) for p, _st in self.arrangement.cells)
        if midis:
            self.grid_span, self.grid_oct, _rows = notes_window(
                self.arrangement, midis, self.grid_span, self.grid_oct
            )

    # -- a saved loop on the grid (loops.py, routes/takes.py) ---------------------
    def loop_fields(self) -> dict:
        """What a saved loop keeps of the working arrangement (`LOOP_FIELDS`):
        the edited lane's notes, the tempo, the key, the meter."""
        a = self.arrangement
        return {k: copy.deepcopy(getattr(a, k)) for k in LOOP_FIELDS}

    # Saved loops open on the grids, ONE A LANE (`loop_edit`):
    # {lane: {name, layer, mark, base, row,
    # bars}} — `layer` the lane (a layer slot 0-3, or `DRUM_LANE`), `mark`
    # the pattern undo step that opened it, `base` what the lane held when
    # the file last did, `row` the launcher's row it was launched from
    # (None: Edit on a Loops row), `bars` the loop's own length (a slot
    # shorter than the grid repeats across it). Each lane is mirrored on its
    # own and only when it moved: a request writes at most the files of the
    # lanes it changed.
    def lane_state(self, lane: int) -> dict:
        """What a saved loop open on `lane` holds of the session now: a
        note lane's `NOTE_LANE` fields — the edited slot's from the
        arrangement, another slot's from its stash (its cells and `seq`) —
        or the drum lane's (`DRUM_LOOP_FIELDS`). A note lane's chance lane
        rides beside them (`note_chance`, {} when none: a loop keeps it in
        its file's `arr`, absent when empty)."""
        a = self.arrangement
        if lane == DRUM_LANE:
            return {k: copy.deepcopy(getattr(a, k)) for k in DRUM_LOOP_FIELDS}
        if lane == self.active_layer:
            notes = a
        else:
            lay = self.layers[lane]
            notes = (lay.get("seq") or {}) | {"cells": lay.get("cells")}
        return {
            "bars": a.bars,
            "steps_per_bar": a.steps_per_bar,
            **ln.placed(notes),
        }

    def _edit_state(self, e: dict) -> dict:
        """An open loop's lane as its mirror compares it: a loop opened by
        Edit keeps the tempo, key and meter too (`LOOP_FIELDS`); a slot of
        the launcher plays at the scene's, and keeps its notes alone."""
        now = self.lane_state(e["layer"])
        if e.get("row") is None and e["layer"] != DRUM_LANE:
            a = self.arrangement
            now |= {
                k: copy.deepcopy(getattr(a, k)) for k in LOOP_FIELDS[len(NOTE_LANE) :]
            }
        return now

    def open_loop_edit(
        self,
        name: str,
        lane: int | None = None,
        *,
        row: int | None = None,
        bars: int | None = None,
    ) -> None:
        """`lane` (default: the edited slot) is editing the saved loop
        `name` from now on: call it once the loop is on the lane and its
        pattern undo step pushed — that step (the newest) is the edit's
        mark: undoing it ends the edit (`pop_pattern_undo`). `row`: the
        launcher's row it plays from; `bars`: its own length."""
        lane = self.active_layer if lane is None else lane
        e = {"name": name, "layer": lane, "row": row, "bars": bars}
        e["hand"] = self.hand_live  # whose launcher `row` is in
        e["mark"] = self._pattern_undo[-1] if self._pattern_undo else None
        e["base"] = self._edit_state(e)
        self.loop_edit[lane] = e

    def loop_edit_of(self, lane: int | None = None) -> dict | None:
        """The saved loop open on `lane` (default: the edited slot), or None."""
        return self.loop_edit.get(self.active_layer if lane is None else lane)

    def loop_open(self, name: str) -> bool:
        """Is the saved loop `name` open on any lane (of either hand)?"""
        edits = (*self.loop_edit.values(), *self.aside_edits().values())
        return any(e["name"] == name for e in edits)

    def end_loop_edit(self, lane: int | None = None) -> str | None:
        """Stop editing the saved loop open on `lane` (default: the edited
        slot); the name it was editing, or None."""
        was = self.loop_edit.pop(self.active_layer if lane is None else lane, None)
        return was["name"] if was else None

    def end_loop_edits(self, name: str | None = None) -> list[str]:
        """Stop editing every open loop (`name`: that loop, wherever it is
        open); the names that were open."""
        out = []
        for edits in (self.loop_edit, self.aside_edits()):
            gone = [k for k, e in edits.items() if name in (None, e["name"])]
            out += [edits.pop(k)["name"] for k in gone]
        return out

    def rename_loop_edits(self, old: str, new: str) -> None:
        """A loop renamed in the store: wherever it is open, by its new name."""
        for e in (*self.loop_edit.values(), *self.aside_edits().values()):
            if e["name"] == old:
                e["name"] = new

    def loop_edit_synced(self) -> None:
        """The loops' files hold what the lanes hold now (a route wrote
        both, or moved a lane without editing it — a scene launch fitting
        the lanes to one grid): the next mirror has nothing to write."""
        for e in self.loop_edit.values():
            e["base"] = self._edit_state(e)

    def _written_lane(self, e: dict, now: dict) -> dict:
        """A slot's lane as its loop keeps it: its own bars when the grid
        repeats it across a longer loop, untouched, else the grid's whole
        length (an edit past its first bars makes the loop that long)."""
        bars, total = e.get("bars"), now["bars"]
        if e.get("row") is None or not bars or bars >= total:
            return now
        own = loop_window(now, bars)
        if loop_window(own, total) != now:
            e["bars"] = total  # edited past its own length: the loop grows
            return now
        return own

    def mirror_loop_edit(self) -> bool:
        """After a request (routing, every one that may change state): each
        lane's notes (an Edit's tempo, key and meter too; the drum lane's
        beat) written back into the saved loop open on it, when they moved
        since — the edit saves as it goes. Diffed a lane at a time: an
        untouched lane writes nothing. A loop gone from the store ends its
        edit. True when it wrote."""
        from .. import loops  # lazy: loops reads the model this package holds

        wrote = False
        for lane, e in list(self.loop_edit.items()):
            now = self._edit_state(e)
            if now == e["base"]:
                continue
            if lane == DRUM_LANE:
                # (the beat keeps the name the bank or its style gave it)
                was = loops.load(self.data_dir, e["name"]) or {}
                held = was.get("beat") or was.get("drums") or {}
                beat = self.pattern_from_arrangement(held.get("name") or e["name"])
                changes = {"beat": beat, "arr": {"bars": beat["bars"]}, "edited": True}
                if was.get("kind") == "notes":  # the beat its notes carry
                    changes = {"drums": beat}
            else:
                moved = any(
                    now.get(k) != e["base"].get(k)
                    for k in (*NOTE_LANE, "note_chance", "note_locks")
                )
                arr = self._written_lane(e, now)
                changes = {"arr": arr, "edited": True} if moved else {"arr": arr}
            if not loops.update(self.data_dir, e["name"], **changes):
                del self.loop_edit[lane]
                continue
            e["base"] = now
            wrote = True
        return wrote

    def knob_targets(self) -> list[dict]:
        """Each macro's targets, with whose it is: what an FX step that
        re-pointed them (a keys chain put in before the room) gives back."""
        return [
            {
                "owner": m.get("owner", ""),
                "sound": m.get("sound", ""),
                "name": m.get("name", ""),
                "targets": copy.deepcopy(m.get("targets") or []),
            }
            for m in self.macros
        ]

    def _put_knob_targets(self, knobs) -> None:
        for i, k in enumerate(knobs if isinstance(knobs, list) else []):
            if i >= len(self.macros) or not isinstance(k, dict):
                continue
            m = self.macros[i]
            if all(m.get(f, "") == k.get(f, "") for f in ("owner", "sound", "name")):
                m["targets"] = copy.deepcopy(k.get("targets") or [])

    def push_fx_undo(
        self,
        scope: str,
        before: list,
        key: str | None = None,
        *,
        knobs: list[dict] | None = None,
    ) -> None:
        """`before` (a copy of a session FX scope's chain, taken before an
        edit of the rack) as one step of the patch ring, when the chain has
        moved off it since — so "Undo the last tweak" (Ctrl+Z on Synths)
        takes back a rack edit as it takes back a knob of the sound. `key`
        (scope, unit and parameter) joins a knob's drag into one step, as
        `push_history` does for the patch; a press has none. `knobs` (a
        `knob_targets` from before the edit): the step gives the macros'
        targets back too. The step
        remembers the track whose sound was being edited (None: the
        loop's), and is skipped by an undo made outside that edit: a drum
        track's kit edit swaps the drum bus without swapping this ring. The
        master chain is the song's too: its edit is a step of the song's ring
        as well (`_song_master_step`), except under the second hand, whose
        master chain is its own."""
        chain = self.fx_chain(scope)
        if chain is None or chain == before:
            return
        if scope == "master" and not self.hand_live:
            self._song_master_step(before, key)
        now = monotonic()
        last = self._history[-1] if self._history else {}
        joins = key and _FX_STEP in last and last["key"] == key
        if joins and now - self._history_at < self.UNDO_COALESCE_S:
            self._history_at = now
            last["after"] = copy.deepcopy(chain)
            return
        self._history.append(
            {
                _FX_STEP: scope,
                "chain": copy.deepcopy(before),
                "after": copy.deepcopy(chain),
                "key": key,
                "track": self.song_edit_track,
                **({"knob_targets": knobs} if knobs is not None else {}),
            }
        )
        del self._history[: -self.UNDO_CAP]
        self._history_at = now

    def pop_history(self) -> bool:
        """Undo the newest step of the patch ring: the patch (with the rack
        the same press emptied, `_FX_ALSO`), or one FX scope's chain
        (`push_fx_undo`). False with nothing to undo."""
        while self._history:
            step = self._history.pop()
            self._history_at = -1e9  # the next edit is a fresh step
            if _FX_STEP not in step:
                step.pop(_MOVED, None)
                step.pop(_KEY, None)
                (step.pop(_STAMP, None) or {})["undone"] = True
                base = step.pop(_SOUND_BASE, None)
                also = step.pop(_FX_ALSO, None)
                stack = step.pop(_STACK, None)
                if stack is not None:  # before the knobs: it holds the macros
                    self.put_undo_stack(stack)
                self.put_knobs_back(step.pop(_KNOBS, None))
                self.patch = _patch_from_json(step) or self.patch
                if also is not None:
                    # the rack the same press emptied (the ring is the edited
                    # slot's, swapped with it: its "layer" chain is that slot's)
                    chain = self.fx_chain(also["scope"])
                    if chain is not None:
                        chain[:] = copy.deepcopy(also["chain"])
                # back on the sound that was the baseline then: it is again,
                # so "edited" reads against it (a later save stays the
                # baseline for any other step)
                if (
                    isinstance(base, dict)
                    and (base.get("data") or {}).get("patch") == step
                ):
                    self.baselines["sound"] = base
                return True
            chain = self.fx_chain(step[_FX_STEP])
            # the master chain moved on since (undone on the Mix page, edited
            # while another layer's ring was in): that edit is not this step's
            if step[_FX_STEP] == "master" and chain != step["after"]:
                continue
            if chain is not None and step["track"] == self.song_edit_track:
                chain[:] = copy.deepcopy(step["chain"])
                self.tidy_drum_fx()
                self._put_knob_targets(step.get("knob_targets"))
                return True
        return False

    # -- the song's ring ---------------------------------------------------------
    # A step is {label, key, song, size, stamp}: the whole song as it was before
    # one edit (the object the session held: an edit commits a fresh copy,
    # so keeping the old one costs no copy), what to call the edit, and the
    # control it came from. Undo swaps the session's song with the newest
    # step's and moves the step to the redo stack; a new edit empties that.
    # `stamp` is which step it is, one object from push to the end, however
    # often it is undone and redone: {"undone": bool}. Who made the edit keeps
    # it (a turn of the Assistant) and knows its step from another of the same
    # label, and whether it stands, after the ring has let go of it too.
    # An edit of the master chain is a step with `master` = {"before", "after"}
    # in place of a song (the song object is the same one): undo and redo put
    # that chain back, and pass over a step the chain has moved on from.

    SONG_UNDO_CAP = 48
    # the steps' songs as compact JSON, both stacks together. Measured: a
    # typical song (12 patterns, 6 sections) is 17 KB (87 KB as Python
    # objects), one at every cap (128 full patterns, 32 sections) 141 KB
    # (1.2 MB) — so 48 typical steps are under 1 MB and never meet this,
    # and a ring of cap-sized songs is cut at 29 steps (~34 MB of objects)
    # instead of 48 (~56 MB). The newest step always stays.
    # 8 MiB: a song may run 480 s and hold twelve tracks; a step is still
    # sized once, when pushed.
    SONG_UNDO_BYTES = 8 * 1024 * 1024

    def _song_ring(self, live: dict) -> None:
        """Before every use of the ring, with the song its steps should
        lead to. Another object means the song was replaced behind it (an
        import, a revert, a reset): the steps describe a song that is gone.
        Then the track-sound edit, if one was marked (`song_undo_sound`):
        Synths writes a track's sound into the song in place, outside any
        commit, so the difference since the mark becomes one step here."""
        if self._song_undo_head is not live:
            self._song_undo, self._song_redo = [], []
            self._song_undo_at = -math.inf
            self._song_undo_sound = None
            self._song_undo_head = live
        mark = self._song_undo_sound
        if mark is None:
            return
        i = sm.track_index(live, mark["track"])
        if i is None:
            self._song_undo_sound = None
            return
        now = _sound_of(live["tracks"][i])
        if now != mark["sound"]:
            before = copy.deepcopy(live)
            before["tracks"][i].update(copy.deepcopy(mark["sound"]))
            for gained in now.keys() - mark["sound"].keys():
                before["tracks"][i].pop(gained, None)
            self._song_step(before, mark["label"], None)
            self._song_undo_at = -math.inf
            mark["sound"] = now

    @staticmethod
    def _song_size(song: dict) -> int:
        return len(json.dumps(song, separators=(",", ":"), default=str))

    def _song_step(
        self,
        before: dict | None,
        label: str,
        key: str | None,
        master: dict | None = None,
    ) -> None:
        stamp = {"undone": False}
        step = {"label": label, "key": key, "song": before, "stamp": stamp}
        if master is not None:
            step["master"] = master
        self._song_undo.append({**step, "size": self._song_size(master or before)})
        self._song_redo = []
        del self._song_undo[: -self.SONG_UNDO_CAP]
        while (
            len(self._song_undo) > 1 and self.song_undo_bytes() > self.SONG_UNDO_BYTES
        ):
            del self._song_undo[0]

    def _song_master_step(self, before: list, key: str | None) -> None:
        """The master chain has just moved off `before`: one step of the
        song's ring, a knob's drag (`key`) joined as a fader's is."""
        self._song_ring(self.song)
        now = monotonic()
        top = self._song_undo[-1] if self._song_undo else {}
        joins = key is not None and "master" in top and top["key"] == key
        if joins and now - self._song_undo_at < self.UNDO_COALESCE_S:
            top["master"]["after"] = copy.deepcopy(self.fx_master)
        else:
            move = {"before": before, "after": self.fx_master}
            self._song_step(None, "master effects", key, copy.deepcopy(move))
        self._song_undo_at = now if key is not None else -math.inf

    def _song_stands(self, step: dict, side: str) -> bool:
        """Can this step still be moved? A song's always; the master chain's
        while the chain is the `side` ("after" to undo, "before" to redo)
        the step would move it from."""
        return "master" not in step or self.fx_master == step["master"][side]

    def _song_next(self, steps: list[dict], side: str) -> dict | None:
        """The step an undo (`side` "after") or a redo ("before") moves."""
        return next((s for s in reversed(steps) if self._song_stands(s, side)), None)

    def song_undo_relabel(self, label: str) -> None:
        """Name the newest step for what it now holds: a run of starters is
        one step, and "Undo: start: trance" after a Sixties start misled."""
        if self._song_undo:
            self._song_undo[-1]["label"] = label

    def song_undo_bytes(self) -> int:
        """The ring's size as its byte bound counts it."""
        return sum(step["size"] for step in self._song_undo + self._song_redo)

    def _song_sound_sync(self) -> None:
        """After the ring moved the song: the marked track's sound is
        whatever the song holds now (an undo is not a sound edit)."""
        mark = self._song_undo_sound
        if mark is None:
            return
        i = sm.track_index(self.song, mark["track"])
        if i is None:
            self._song_undo_sound = None
        else:
            track = self.song["tracks"][i]
            mark["sound"] = _sound_of(track)

    def song_undo_push(
        self,
        before: dict,
        label: str,
        key: str | None = None,
        window: float | None = None,
    ) -> None:
        """An edit has just replaced `before` with `self.song`: one undo
        step, unless it continues the newest one — same `key` (the control:
        a track's fader, one automation lane, one take), nothing undone
        since, and within `window` seconds of the last push with that key
        (default UNDO_COALESCE_S, the patch ring's; `math.inf` for a take,
        which posts once a loop wrap for as long as it records). A drag
        posts many times and must undo as ONE step."""
        self._song_ring(before)
        self._song_undo_head = self.song
        if self.song == before:
            return  # a commit that moved nothing is no step
        now = monotonic()
        window = self.UNDO_COALESCE_S if window is None else window
        top = self._song_undo[-1] if self._song_undo else None
        joins = key is not None and top is not None and top["key"] == key
        if not (joins and now - self._song_undo_at < window):
            self._song_step(before, label, key)
        self._song_undo_at = now if key is not None else -math.inf
        self._song_sound_sync()

    def _song_swap(self, undoing: bool) -> str | None:
        self._song_ring(self.song)  # (may replace either stack: read them after)
        source, sink = self._song_undo, self._song_redo
        have, want = "after", "before"
        if not undoing:
            source, sink, have, want = sink, source, want, have
        while source and not self._song_stands(source[-1], have):
            source.pop()
        if not source:
            return None
        step = source.pop()
        step["stamp"]["undone"] = undoing
        if "master" in step:
            self.fx_master[:] = copy.deepcopy(step["master"][want])
            sink.append(step)
            self._song_undo_at = -math.inf
            return step["label"]
        sink.append({**step, "song": self.song, "size": self._song_size(self.song)})
        self.song = self._song_undo_head = step["song"]
        self._song_undo_at = -math.inf  # the next edit is a fresh step
        self._song_sound_sync()
        return step["label"]

    def song_undo(self) -> str | None:
        """Put the song back as it was before the newest step's edit.
        Returns the step's label, or None when there is nothing to undo.
        A master chain's step puts that chain back and leaves the song object
        alone (which is how a route tells the two apart)."""
        return self._song_swap(True)

    def song_redo(self) -> str | None:
        """Take back the last undo. Returns its label, or None."""
        return self._song_swap(False)

    def song_undo_state(self) -> dict:
        """What the Song page's undo / redo buttons say: the label of the
        step each would move (None: nothing to move), how many steps there
        are, and the keys of the undone steps (a take whose step is undone
        has no undo of its own left: `routes/song.py`)."""
        self._song_ring(self.song)
        undo = self._song_next(self._song_undo, "after")
        redo = self._song_next(self._song_redo, "before")
        return {
            "undo": undo["label"] if undo else None,
            "redo": redo["label"] if redo else None,
            "depth": len(self._song_undo),
            "undone": [s["key"] for s in self._song_redo if s["key"]],
        }

    def song_undo_stamp(self) -> dict | None:
        """Which step is the newest: its own `stamp`, or None."""
        self._song_ring(self.song)
        step = self._song_next(self._song_undo, "after")
        return step["stamp"] if step else None

    def song_before(self) -> dict | None:
        """The song the newest step would bring back (read, never written);
        None when there is none, or the step is the master chain's."""
        self._song_ring(self.song)
        step = self._song_next(self._song_undo, "after")
        return step["song"] if step else None

    def song_undo_sound(self, track_id: str, label: str) -> None:
        """Synths is about to edit a track's sound in place: remember the
        sound as it is, so what the edit leaves is one undo step (taken the
        next time the ring is used — `_song_ring`)."""
        self._song_ring(self.song)
        self._song_undo_sound = {"track": track_id, "label": label, "sound": None}
        self._song_sound_sync()

    def song_undo_remap(self, fn) -> None:
        """A clip was renamed: every step's takes and one-shot slots follow
        (`rename_clip_refs` rewrites the live song in place), or an undo
        would bring back a name the clip store no longer has."""
        for step in self._song_undo + self._song_redo:
            if step["song"] is not None:
                _map_song(step["song"], fn)

    def song_undo_clips(self) -> dict[str, int]:
        """How many of the ring's steps (undo and redo) hold each clip, as
        a take or a drums track's one-shot: read only — it neither empties
        a ring whose song was replaced (those steps lead nowhere: nothing)
        nor takes the pending track-sound step. Deleting a clip asks this
        (`clip_usage`): Ctrl+Z would bring back a reference to a file that
        is gone, which then plays silence."""
        if self._song_undo_head is not self.song:
            return {}
        out: dict[str, int] = {}
        for step in self._song_undo + self._song_redo:
            if step["song"] is None:
                continue
            takes, shots = song_clip_names(step["song"])
            for c in set(takes) | set(shots):
                out[c] = out.get(c, 0) + 1
        return out

    def song_undo_long(self) -> dict[str, int]:
        """How many of the ring's steps hold a long audio item playing each
        Lab source (`song["long"]`), read only, as `song_undo_clips` is:
        what deleting a source in the Lab says first."""
        if self._song_undo_head is not self.song:
            return {}
        out: dict[str, int] = {}
        for step in self._song_undo + self._song_redo:
            for sid in {x["source"] for x in (step["song"] or {}).get("long") or ()}:
                out[sid] = out.get(sid, 0) + 1
        return out
