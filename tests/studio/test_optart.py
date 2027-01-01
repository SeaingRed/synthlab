# tests/studio/test_optart.py
"""The menus' pictures and lines (studio/optart.py, static/menus.css)."""

import re
from pathlib import Path

import pytest

from synthlab import params
from synthlab.studio import optart

CSS = Path(optart.__file__).parent / "static" / "menus.css"


def test_every_icon_a_choice_names_is_drawn():
    drawn = set(re.findall(r'\[data-i="([\w-]+)"\]', CSS.read_text(encoding="utf-8")))
    named = {icon for table in optart.KINDS.values() for icon, _ in table.values()}
    assert named - drawn == set()


@pytest.mark.parametrize("field", ["osc1", "osc2", "filter_type", "lfo_shape"])
def test_every_choice_of_a_sounds_own_menus_has_a_picture_and_a_line(field):
    bare = [
        c
        for c in (params.PARAMS[field].cap or params.PARAMS[field].gene)
        if 'data-d="' not in optart.oa(field, c)
    ]
    assert bare == []


def test_a_choice_no_table_knows_is_a_plain_row():
    assert optart.oa("osc1", "never heard of it") == ""
    assert optart.oa("no such menu", "saw") == ""


def test_a_line_is_escaped(monkeypatch):
    monkeypatch.setitem(optart.KINDS, "x", {"a": ("off", 'say "<hi>"')})
    assert '"<hi>' not in optart.oa("x", "a")
