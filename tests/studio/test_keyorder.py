"""The rows layout's order (straight / snake) and halves (the left hand's
keys and the right hand's, each playing its own choice): static/keyorder.js,
hooked into chords.js's rows. Which notes a key plays is the browser's to
prove (tests/browser/test_key_halves.py); here the wiring and the tables:
every letter key has a drum, the same on the same place of either half."""

import re
from pathlib import Path

from fastapi.testclient import TestClient

from synthlab.studio.server import create_app
from synthlab.studio.state.model import ALL_DRUM_ROWS

STATIC = Path("synthlab/studio/static")
JS = (STATIC / "keyorder.js").read_text(encoding="utf-8")
CHORDS = (STATIC / "chords.js").read_text(encoding="utf-8")


def _chords_rows() -> dict[str, list[str]]:
    rows = {}
    for name in ("top", "home", "low"):
        m = re.search(rf'{name}: \{{ codes: "([^"]+)"\.split', CHORDS)
        rows[name] = m.group(1).split()
    return rows


def _drums() -> dict[str, str]:
    body = re.search(r"const DRUMS = \{(.*?)\};", JS, re.S).group(1)
    return dict(re.findall(r'(\w+): "(\w+)"', body))


def test_a_drum_sits_on_the_same_place_of_either_half():
    rows, drums = _chords_rows(), _drums()
    assert re.search(r"const WIDE = 5;", JS)
    for codes in rows.values():
        left, right = codes[:5], codes[5:]
        assert left[-1] in ("KeyT", "KeyG", "KeyB")  # Q–T, A–G, Z–B
        assert [drums[c] for c in left] == [drums[c] for c in right[:5]]
    assert set(drums) == {c for codes in rows.values() for c in codes}


def test_a_half_counts_its_rows_as_wide_as_they_are():
    # five keys for a row of six or seven played the next row's first twice
    assert "wide: codes.length" in JS and "wide: cut(s)" not in JS


def test_the_drums_play_every_row_a_beat_holds():
    # the acoustic kit's sixteen, each reachable (tom3, splash and china on
    # the right half's keys past the fifth)
    assert set(_drums().values()) == set(ALL_DRUM_ROWS)


def test_chords_rows_take_their_keys_and_places_from_the_hooks():
    # every lookup of a row's keys goes through codesOf (the halves), every
    # key -> place through at (the snake); the classic piano gives way
    assert "order()?.strip(s, ROWS[rowName(s)])" in CHORDS
    assert "order()?.snake() && rank(r) % 2" in CHORDS
    assert "!window.synthlab.keyOrder?.on()" in CHORDS
    assert "ROWS[r].codes" not in CHORDS
    assert "startOf(r) + i" not in CHORDS


def test_loaded_before_chords_with_both_choices_in_the_panel(tmp_path):
    html = TestClient(create_app(data_dir=tmp_path)).get("/").text
    order = [
        html.index(f"/static/{n}.js")
        for n in ("letters", "columns", "keyorder", "chords")
    ]
    assert order == sorted(order)
    for v in ("straight", "snake"):
        assert f'data-roworder="{v}"' in html
    for h in ("left", "right"):
        pick = html.split(f'data-half="{h}" data-set="plays"')[1].split("</select>")[0]
        choices = re.findall(r'<option value="(\w+)"', pick)
        assert {"rows", "drums", "piano", "notes", "chords", "off"} <= set(choices)
    assert 'data-cmd="Typing rows order: snake (every other row runs back)"' in html
    assert 'data-cmd="Typing rows: swap the left and right halves"' in html


def test_only_the_rows_layout_and_the_keys_gate():
    assert '(S.letters?.get?.() ?? "rows") === "rows"' in JS
    assert "S.typing?.(e)" in JS and "e.ctrlKey || e.metaKey || e.altKey" in JS
