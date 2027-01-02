"""What a search box means by a word (static/findwords.js), the same in every
list: six had a copy of it and disagreed about short words."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC = Path("synthlab/studio/static").resolve()

RUN = """
require(process.argv[1]);
const W = globalThis.synthlab.words;
const ask = (text, q) => W.in(text, W.of(q));
console.log(JSON.stringify([
  ask("Deep House bass", "ep"), ask("EP 80s keys", "ep"),
  ask("Deep House bass", "house deep"), ask("Sub Bassline", "line"),
  ask("lo-fi beat", "lo fi"), ask("Lo Fi beat", "lo-fi"),
  ask("124 bpm", "24"), ask("anything", ""), ask("bass", "bass lead"),
]));
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_each_word_is_found_where_a_word_starts_or_anywhere_when_long():
    out = subprocess.run(
        ["node", "-e", RUN, str(STATIC / "findwords.js")],
        check=True,
        capture_output=True,
        text=True,
        timeout=60,
    ).stdout
    assert json.loads(out) == [
        False,
        True,
        True,
        True,
        True,
        True,
        False,
        True,
        False,
    ]


def test_no_list_has_a_matcher_of_its_own():
    own = re.compile(r"(words|tokens)\.every\(|\[data-find\*=")
    found = [
        p.name
        for p in STATIC.glob("*.js")
        if p.name != "findwords.js" and own.search(p.read_text(encoding="utf-8"))
    ]
    assert found == []
