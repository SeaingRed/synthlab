"""Two hands: a second whole sound beside the loop's, one under each hand.

The session's sound is a stack: the edited slot's belongings (the live
`patch`, its notes in `arrangement`, `curves`, its undo ring...) and the
slots, master chain, macros and variants round them. Two hands keep two of
those. Hand 0 is **the loop's own**: what the file's own fields hold and
every other page finds. Hand 1 is the second: the keys play it, and with notes
of its own it plays in the loop beside hand 0's lanes (`hand_lanes`: each with
its own FX and then this stack's master chain, then the loop's master with the
rest of the mix), and goes into the song as tracks of its own.

One stack is live at a time and the other set aside whole (`_hand_aside`),
as a track-sound edit sets the loop's patch aside (`song.edit_track`):
`edit_hand` swaps them, so every route that edits "the sound" edits the hand
that is live and none has to know about hands. The rest of the session — the
key, the tempo, the grid's bars and steps, the beat (and a saved beat open on
it), the A/B slots, the song — is shared; so is the pattern undo ring, each
step tagged with its hand. The launcher (`perform_slots`) is a hand's own: its
columns are that hand's layers.

The loop reads the same whichever hand is live (`loop_stack`). The loop's
stack comes back for good (`hand_home`) at a request from any page but Synths
and Loops (routing), a track-sound edit, a section opened in the loop. The
file keeps both, each in its own place (`persist._live_payload`).

Which half of the keyboard plays which hand is the browser's (keyorder.js).
"""

from __future__ import annotations

import contextlib
import copy
from collections.abc import Iterator
from dataclasses import replace
from typing import Any

from ...synth import Patch
from .. import meterops, schema
from .layers import Layers
from .model import (
    DRUM_LANE,
    LAYER_SCOPES,
    Arrangement,
    _empty_layer,
    _patch_to_json,
    materialise,
    patch_from_json,
    seq_changes,
    seq_of,
)

# what of a stack the file keeps besides its slots (schema.PAYLOAD "hand")
_KEPT = (
    "layers",
    "active_layer",
    "main_layer",
    "layer_focus",
    "fx_master",
    "macros",
    "sound_variants",
    "perform_slots",
)
# what of a slot is what it plays, not its sound (`hand_notes`)
_LANE_KEYS = ("cells", "seq", "follow", "muted", "silent", "solo", "gain")


class Stack(Layers):
    """A stack that is not the session's, for `Layers`' readers (`lanes`,
    `audible`, `follows`...): what `hand_stack` returns, as attributes."""

    def __init__(self, kept: dict):
        self.__dict__.update(kept)


class Hands:
    """The second stack: on / off, which one is edited, what the file keeps."""

    patch: Patch
    arrangement: Arrangement
    slot_prev: Patch | None
    stack_prev: dict | None
    sound_brought: dict | None
    curves: dict
    baselines: dict
    layers: list[dict]
    active_layer: int
    main_layer: int | None
    layer_focus: bool
    fx_master: list
    macros: list
    sound_variants: list
    ab_live: str | None
    perform_slots: list[dict] | None
    loop_edit: dict[int, dict]
    hand_on: bool
    hand_live: int
    _hand_aside: dict | None
    _history: list[dict]
    _history_at: float
    _layer_undo: dict[int, dict]

    def _take_stack(self) -> dict:
        """The live stack, by reference: whoever sets it aside owns it."""
        arr = self.arrangement
        return {
            "patch": self.patch,
            "cells": arr.cells,
            "seq": seq_of(arr),
            "curves": self.curves,
            "layers": self.layers,
            "active_layer": self.active_layer,
            "main_layer": self.main_layer,
            "layer_focus": self.layer_focus,
            "fx_master": self.fx_master,
            "macros": self.macros,
            "sound_variants": self.sound_variants,
            "slot_prev": self.slot_prev,
            "stack_prev": self.stack_prev,
            "sound_brought": self.sound_brought,
            "history": self._history,
            "history_at": self._history_at,
            "layer_undo": self._layer_undo,
            "perform_slots": self.perform_slots,
            # the saved loops open on the grid are written back whenever it
            # moves (`mirror_loop_edit`): with the other hand's lane under
            # it that would overwrite them
            "loop_edit": self.loop_edit,
            "baselines": {k: self.baselines.get(k) for k in LAYER_SCOPES},
            "ab_live": self.ab_live,
        }

    def _put_stack(self, st: dict) -> None:
        self.patch = st["patch"]
        self.arrangement = replace(
            self.arrangement, cells=st["cells"], **seq_changes(st["seq"])
        )
        self.curves = st["curves"]
        self.layers, self.active_layer = st["layers"], st["active_layer"]
        self.main_layer, self.layer_focus = st["main_layer"], st["layer_focus"]
        self.fx_master = st["fx_master"]
        self.macros, self.sound_variants = st["macros"], st["sound_variants"]
        self.slot_prev, self.stack_prev = st["slot_prev"], st["stack_prev"]
        self.sound_brought = st["sound_brought"]
        self._history, self._history_at = st["history"], st["history_at"]
        self._layer_undo = st["layer_undo"]
        self.perform_slots = st["perform_slots"]
        self.loop_edit = st["loop_edit"]
        self.ab_live = st["ab_live"]
        # (a new dict: a payload being built may hold the old one)
        scopes = {k: v for k, v in st["baselines"].items() if v is not None}
        kept = {k: v for k, v in self.baselines.items() if k not in LAYER_SCOPES}
        self.baselines = kept | scopes

    def _swap_hands(self) -> None:
        aside, self._hand_aside = self._hand_aside, self._take_stack()
        # the beat is shared, so a saved beat open on it stays open
        beat = self.loop_edit.pop(DRUM_LANE, None)
        self._put_stack(aside)
        if beat is not None:
            self.loop_edit[DRUM_LANE] = beat
        self.hand_live = 1 - self.hand_live

    @contextlib.contextmanager
    def other_hand(self) -> Iterator[bool]:
        """The hand set aside live for the body (under the session's lock),
        as it was after: False, and nothing moved, when there is none."""
        if self._hand_aside is None:
            yield False
            return
        self._swap_hands()
        try:
            yield True
        finally:
            self._swap_hands()

    @contextlib.contextmanager
    def loop_stack(self) -> Iterator[None]:
        """The loop's own stack (hand 0) live for the body: how the loop is
        read — rendered, exported — whichever hand is being edited."""
        if not self.hand_live:
            yield
            return
        with self.other_hand():
            yield

    # -- the hands --------------------------------------------------------------
    def edit_hand(self, hand: int) -> bool:
        """Make `hand` (0 the loop's, 1 the second) the live sound. The
        second one starts as a copy of the loop's, so it sounds at once and
        the next sound picked is its own. False when nothing moved."""
        self.end_track_edit()
        self.hand_on = True
        if self._hand_aside is None:
            self._hand_aside = self._second_hand()
        if hand == self.hand_live:
            return False
        self._swap_hands()
        self._history_at = -1e9  # the next drag is a step of its own
        if not self.baselines.get("sound"):
            self.mark_baselines(LAYER_SCOPES, "Second hand")
        return True

    def hand_home(self) -> bool:
        """The loop's own stack live again (the second one kept)."""
        if not self.hand_live:
            return False
        self._swap_hands()
        return True

    def hands_off(self) -> None:
        """One sound on the whole keyboard again; the second hand's is kept
        for the next time."""
        self.hand_home()
        self.hand_on = False

    def _second_hand(self) -> dict:
        """The live stack as a second hand: a copy with no notes of its own
        (the loop plays on as it was) and an empty launcher."""
        st = copy.deepcopy(self.hand_stack(self._take_stack()))
        st["perform_slots"] = None
        for lay in st["layers"]:
            lay["cells"], lay["seq"] = [], None
        return self._stack_from(st)

    def _stack_from(self, kept: dict) -> dict:
        """A stack to set aside from what the file keeps of one (its edited
        slot holds the patch and curves, as a stashed slot does)."""
        lay = kept["layers"][kept["active_layer"]]
        return {
            **kept,
            "patch": patch_from_json(lay.get("patch")) or Patch(),
            "cells": lay.get("cells") or [],
            "seq": lay.get("seq") or seq_of(Arrangement()),
            "curves": copy.deepcopy(lay.get("curves") or {}),
            "slot_prev": None,
            "stack_prev": None,
            "sound_brought": None,
            "history": [],
            "history_at": -1e9,
            "layer_undo": {},
            "loop_edit": {},
            "baselines": {},
            "ab_live": None,
        }

    def hand_stack(self, st: dict | None = None) -> dict[str, Any] | None:
        """What the file (and the keys, `fxlive.hand_voices`; the loop,
        `hand_lanes`) take of the stack `st` — the one set aside: its slots
        with the edited one's patch, notes and curves in it, its master chain,
        macros, variants and launcher."""
        st = st or self._hand_aside
        if st is None:
            return None
        layers = [dict(lay) for lay in st["layers"]]
        layers[st["active_layer"]] |= {
            "patch": _patch_to_json(st["patch"]),
            "cells": st["cells"],
            "seq": st["seq"],
            "curves": st["curves"],
        }
        return {k: st[k] for k in _KEPT} | {"layers": layers}

    # -- the other hand's notes: in the loop, in the song ------------------------
    def hand_lanes(self, *, every: bool = False) -> list[dict]:
        """The lanes with notes of the hand set aside, as slots that play
        them: a following one with the notes it plays, each one's FX with its
        stack's master chain after them. Those its mute and solo let through,
        or `every` one (the song's: a muted track is a track). None while the
        keyboard plays one sound."""
        kept = self.hand_stack() if self.hand_on else None
        if kept is None:
            return []
        side = Stack(kept)
        main = side.layers[side.main_index()]
        src = replace(
            self.arrangement,
            cells=main.get("cells") or [],
            **seq_changes(main.get("seq") or seq_of(Arrangement())),
        )
        out = []
        for i, lay in enumerate(side.layers):
            if not lay.get("patch") or not (every or side.audible(i)):
                continue
            if side.follows(i):
                lay = materialise({**lay, "cells": [], "seq": None}, src)
            if lay.get("cells"):
                out.append({**lay, "fx": [*(lay.get("fx") or []), *side.fx_master]})
        return out

    def hand_notes(self) -> dict | None:
        """The notes of the hand set aside and the saved loops open on them:
        what an edit that replaces them keeps on its pattern undo step
        (`step["hand_notes"]`, `put_hand_notes`)."""
        kept = self.hand_stack()
        if kept is None:
            return None
        lanes = [
            {k: copy.deepcopy(lay[k]) for k in _LANE_KEYS if k in lay}
            for lay in kept["layers"]
        ]
        return {"lanes": lanes, "loop_edit": dict(self._hand_aside["loop_edit"])}

    def put_hand_notes(self, kept: dict | None) -> None:
        st = self._hand_aside
        if kept is None or st is None:
            return
        self._put_lanes(st, kept["lanes"])
        st["loop_edit"] = kept["loop_edit"]

    @staticmethod
    def _put_lanes(st: dict, lanes: list[dict]) -> None:
        """What each slot of the stack `st` plays (`_LANE_KEYS`, a key absent
        when unset), its sound left as it is."""
        st["layers"] = [
            {k: v for k, v in lay.items() if k not in _LANE_KEYS} | lane
            for lay, lane in zip(st["layers"], lanes, strict=True)
        ]
        act = lanes[st["active_layer"]]
        st["cells"] = act.get("cells") or []
        st["seq"] = act.get("seq") or seq_of(Arrangement())

    def take_section_lanes(self, lanes: list[dict]) -> list[dict]:
        """A section opened in the loop: of its lanes (conformed slots), those
        that are the second hand's sounds — a patch and the FX `hand_lanes`
        gave its track — go back on its slots, and its other slots play
        nothing; the rest are returned, the loop's own to place."""
        st = self._hand_aside
        if st is None or not self.hand_on:
            return lanes
        node = schema.nodes().LAYER
        slots = self.hand_stack()["layers"]
        rest, back = [], {}
        for lane in lanes:
            for i, lay in enumerate(slots):
                fx = [*(lay.get("fx") or []), *st["fx_master"]]
                sound = schema.conform({**lay, "fx": fx}, node)
                same = sound["patch"] == lane["patch"] and sound["fx"] == lane["fx"]
                if i not in back and lay.get("patch") and same:
                    back[i] = lane
                    break
            else:
                rest.append(lane)
        side = Stack(self.hand_stack())
        main = back.get(side.main_index()) or {}
        src = replace(
            self.arrangement,
            cells=main.get("cells") or [],
            **seq_changes(main.get("seq") or seq_of(Arrangement())),
        )
        lanes = []
        for i, lay in enumerate(slots):
            lane = back.get(i) or {}
            plays = {k: lay[k] for k in _LANE_KEYS if k in lay}
            plays |= {k: lane[k] for k in ("muted", "silent", "gain") if k in lane}
            if side.follows(i):
                follow = materialise({**lay, "cells": [], "seq": None}, src)
                if sorted(follow["cells"]) == sorted(lane.get("cells") or []):
                    lanes.append(plays)  # what it did: the main lane's notes
                    continue
                del plays["follow"]
            plays |= {"cells": lane.get("cells") or [], "seq": lane.get("seq")}
            lanes.append(plays)
        self._put_lanes(st, lanes)
        st["loop_edit"] = {}
        return rest

    def fit_hand(self, frm: str, to: str) -> None:
        """The notes of the hand set aside from meter `frm` into `to`."""
        st = self._hand_aside
        if st is None:
            return
        spb = self.arrangement.steps_per_bar
        act = meterops.fit_layer({"cells": st["cells"], "seq": st["seq"]}, spb, frm, to)
        st |= {
            "cells": act["cells"],
            "seq": act["seq"],
            "layers": [meterops.fit_layer(lay, spb, frm, to) for lay in st["layers"]],
        }

    def aside_edits(self) -> dict[int, dict]:
        """The saved loops open on the hand set aside (`loop_edit`)."""
        return self._hand_aside["loop_edit"] if self._hand_aside else {}

    def other_rows(self) -> list[dict]:
        """The launcher's rows of the hand not being edited (none while the
        keyboard plays one sound)."""
        aside = self._hand_aside if self.hand_on else None
        return copy.deepcopy((aside or {}).get("perform_slots") or [])

    def second_hand_chain(self) -> list[dict]:
        """The second hand's master chain, which its lanes play through."""
        aside = self._hand_aside
        if aside is None:
            return []
        return copy.deepcopy(self.fx_master if self.hand_live else aside["fx_master"])

    def has_second_hand(self) -> bool:
        """There is one, on or kept from before."""
        return self._hand_aside is not None

    def other_hand_patch(self) -> Patch | None:
        """The edited layer's sound of the hand that is not live."""
        return self._hand_aside["patch"] if self.hand_on and self._hand_aside else None

    def _hand_payload(self) -> dict | None:
        """The second hand as the file keeps it (called with the loop's own
        stack live). None: there has never been one."""
        kept = self.hand_stack()
        return None if kept is None else {"on": self.hand_on, **kept}

    def _load_hand(self, kept: dict | None) -> None:
        """Adopt a loaded session's second hand (conformed, or none)."""
        self.hand_live = 0
        self.hand_on = bool(kept and kept["on"])
        self._hand_aside = None
        if kept is not None:
            rest = {k: kept.get(k, []) for k in _KEPT}
            while not rest["layers"]:
                rest["layers"] = [_empty_layer()]
            self._hand_aside = self._stack_from(rest)
