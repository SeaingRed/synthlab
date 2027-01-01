"""A pointer's drag from press to end, run under node from drag.js.

Seven islands drag with one pointer. Each had its own listeners, and each had
forgotten a part: a touch the browser took for a scroll left the drag on, a
second finger moved it, a pinch (zoom.js cancels with pointer -1) still
edited. Those are this file's cases; what an island does with them is its own.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

DRAG = Path("synthlab/studio/static/drag.js")
USERS = ("arpgrid", "livecut", "locks", "shaper", "songline", "voicelab", "wtdraw")

HARNESS = """
const target = () => {
  const on = {};
  return {
    addEventListener: (t, fn) => (on[t] ??= []).push(fn),
    fire: (t, e) => (on[t] || []).forEach((fn) => fn(e)),
  };
};
globalThis.window = Object.assign(target(), { synthlab: {} });
globalThis.document = target();
const fs = require("fs");
// eval, deliberately: a classic script, the browser's own file
eval(fs.readFileSync(process.argv[2], "utf8"));
const { opts, events } = JSON.parse(process.argv[3]);
const log = [];
const el = {
  isConnected: !opts?.gone,
  setPointerCapture: (id) => log.push(["capture", id]),
};
window.synthlab.drag(".x", () => (opts === null ? null : {
  ...opts,
  move: (_e, dx, dy) => log.push(["move", dx, dy]),
  end: (_e, moved) => log.push(["end", moved]),
  cancel: () => log.push(["cancel"]),
}));
for (const [type, id, x, y, more] of events) {
  const e = {
    pointerId: id, clientX: x, clientY: y, button: 0,
    target: { closest: (s) => (s === ".x" ? el : null) },
    preventDefault() {}, stopImmediatePropagation: () => log.push(["swallowed"]),
    ...more,
  };
  (type === "pointerdown" ? document : window).fire(type, e);
}
process.stdout.write(JSON.stringify(log));
"""

pytestmark = pytest.mark.skipif(
    shutil.which("node") is None, reason="node is needed to run drag.js's own code"
)


@pytest.fixture
def run(tmp_path):
    harness = tmp_path / "harness.cjs"
    harness.write_text(HARNESS, encoding="utf-8")

    def go(*events, **opts):
        refused = opts.pop("refused", False)
        rows = [[*e, *[0] * (4 - len(e))] if len(e) < 4 else list(e) for e in events]
        spec = json.dumps({"opts": None if refused else opts, "events": rows})
        out = subprocess.run(
            ["node", str(harness), str(DRAG), spec],
            capture_output=True, text=True, check=True, timeout=30,
        )  # fmt: skip
        return json.loads(out.stdout)

    return go


DOWN = ("pointerdown", 1, 10, 10)


def test_a_drag_moves_from_its_press_and_ends_once(run):
    got = run(DOWN, ("pointermove", 1, 15, 8), ("pointerup", 1), ("pointerup", 1))
    assert got == [["capture", 1], ["move", 5, -2], ["end", True]]


def test_a_press_that_hardly_moves_is_a_click(run):
    got = run(DOWN, ("pointermove", 1, 12, 10), ("pointerup", 1), slop=3)
    assert got == [["capture", 1], ["end", False]]
    # on one axis alone, a drift on the other is no drag
    got = run(DOWN, ("pointermove", 1, 11, 90), ("pointerup", 1), slop=3, axis="x")
    assert got == [["capture", 1], ["end", False]]


def test_a_late_drag_leaves_a_click_its_target(run):
    assert run(DOWN, ("pointerup", 1), late=True) == [["end", False]]
    got = run(DOWN, ("pointermove", 1, 11, 10), ("pointerup", 1), late=True)
    assert got == [["capture", 1], ["move", 1, 0], ["end", True]]


def test_a_second_finger_neither_moves_nor_ends_nor_starts_one(run):
    got = run(
        DOWN,
        ("pointerdown", 2, 50, 50),
        ("pointermove", 2, 70, 70),
        ("pointerup", 2),
        ("pointercancel", 2),
        ("pointermove", 1, 11, 10),
        ("pointerup", 1),
    )
    assert got == [["capture", 1], ["move", 1, 0], ["end", True]]


@pytest.mark.parametrize("pointer", [1, -1])  # the browser's; zoom.js's
def test_a_cancel_calls_it_off_and_the_release_after_it_edits_nothing(run, pointer):
    got = run(
        DOWN,
        ("pointermove", 1, 30, 10),
        ("pointercancel", pointer),
        ("pointermove", 1, 40, 10),
        ("pointerup", 1),
    )
    assert got == [["capture", 1], ["move", 20, 0], ["cancel"]]


def test_escape_calls_it_off_and_closes_nothing_else(run):
    escape = ("keydown", 0, 0, 0, {"key": "Escape"})
    assert run(DOWN, escape, ("pointerup", 1)) == [
        ["capture", 1],
        ["swallowed"],
        ["cancel"],
    ]
    assert run(escape) == []  # no drag: the page's own Escape
    assert run(DOWN, ("keydown", 0, 0, 0, {"key": "a"})) == [["capture", 1]]


def test_what_is_not_a_drag_is_left_alone(run):
    assert run(DOWN, ("pointermove", 1, 30, 10), ("pointerup", 1), refused=True) == []
    right = ("pointerdown", 1, 10, 10, {"button": 2})
    assert run(right, ("pointerup", 1)) == []


@pytest.mark.parametrize("name", USERS)
def test_an_island_that_drags_here_keeps_no_listeners_of_its_own(name):
    js = Path(f"synthlab/studio/static/{name}.js").read_text(encoding="utf-8")
    assert ".drag(" in js
    for gone in (
        '"pointermove"',
        '"pointerup"',
        '"pointercancel"',
        "setPointerCapture",
    ):
        assert gone not in js, gone


def test_a_press_that_redraws_what_it_pressed_still_drags(run):
    """An element out of the page throws on `setPointerCapture`."""
    log = run(
        ("pointerdown", 1), ("pointermove", 1, 9, 2), ("pointerup", 1, 9, 2), gone=True
    )
    assert log == [["move", 9, 2], ["end", True]]
