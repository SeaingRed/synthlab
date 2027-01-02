"""Who a plain letter is for (static/shortcuts.js), run under node."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC = Path("synthlab/studio/static")
HARNESS = """
const on = [];
const S = {};
globalThis.window = { synthlab: S, addEventListener: (_t, fn) => on.push(fn) };
eval(require("fs").readFileSync(process.argv[2], "utf8"));
const o = JSON.parse(process.argv[3]), log = [];
S.isTypingTarget = (t) => t === "field";
if (o.take) S.songTake = () => ({ kind: o.take });
if (o.drums) S.drumKey = (k) => "asd".includes(k);
S.shortcuts({ s: () => log.push("grid") }, (t) => t === "grid");
const page = () => log.push("page");
S.shortcuts({ s: page, b: page }, (t) => t !== "elsewhere");
const e = {
  key: "s", target: "grid", preventDefault() {},
  stopImmediatePropagation: () => log.push("stopped"), ...o.e,
};
const claimed = S.claimed(e);
on.forEach((fn) => fn(e));
process.stdout.write(JSON.stringify([claimed, log]));
"""

pytestmark = pytest.mark.skipif(
    shutil.which("node") is None, reason="node is needed to run shortcuts.js"
)


@pytest.fixture(scope="module")
def press(tmp_path_factory):
    file = tmp_path_factory.mktemp("keys") / "harness.js"
    file.write_text(HARNESS, encoding="utf-8")

    def run(**o):
        got = subprocess.run(
            ["node", str(file), str(STATIC / "shortcuts.js"), json.dumps(o)],
            capture_output=True,
            text=True,
            check=True,
        )
        return json.loads(got.stdout)

    return run


NOT_OURS = [False, []]  # the keyboard's: a note


@pytest.mark.parametrize(
    "given, want",
    [
        ({}, [True, ["stopped", "grid"]]),  # the first whose place it is, alone
        ({"e": {"target": "body"}}, [True, ["stopped", "page"]]),
        ({"e": {"target": "elsewhere"}}, NOT_OURS),
        ({"e": {"target": "field"}}, NOT_OURS),
        ({"e": {"repeat": True}}, [True, ["stopped"]]),  # held: once, and no note
        ({"e": {"ctrlKey": True}}, NOT_OURS),
        ({"e": {"shiftKey": True}}, NOT_OURS),
        ({"take": "notes"}, NOT_OURS),
        (
            {"take": "mic"},
            [True, ["stopped", "grid"]],
        ),  # the letters make no sound in it
        ({"drums": True}, NOT_OURS),
        ({"drums": True, "e": {"key": "b"}}, [True, ["stopped", "page"]]),
    ],
)
def test_one_owner(press, given, want):
    assert press(**given) == want


def test_it_loads_before_every_island_that_declares():
    page = Path("synthlab/studio/templates/base.html").read_text(encoding="utf-8")
    order = re.findall(r"/static/([\w.-]+\.js)'", page)
    users = [
        p.name
        for p in STATIC.glob("*.js")
        if "shortcuts({" in p.read_text(encoding="utf-8") and p.name != "shortcuts.js"
    ]
    assert len(users) >= 5
    assert all(order.index("shortcuts.js") < order.index(u) for u in users)
