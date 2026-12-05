"""The rows layout's order (straight / snake) and split (the right half the
drums): static/keyorder.js, hooked into chords.js's rows. Which notes a key
plays is the browser's to prove (tests/browser); here the wiring and the
tables: the split's halves cover every letter key once, and the drum half
plays only rows a beat holds."""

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


def _left() -> dict[str, int]:
    body = re.search(r"const LEFT = \{(.*?)\}", JS).group(1)
    return {k: int(v) for k, v in re.findall(r"(\w+): (\d+)", body)}


def test_the_halves_split_every_letter_row_once():
    rows, left, drums = _chords_rows(), _left(), _drums()
    assert set(left) == {"top", "home", "low"}
    right = set()
    for name, codes in rows.items():
        assert codes[: left[name]][-1] in ("KeyT", "KeyG", "KeyB")  # Q–T, A–G, Z–B
        right |= set(codes[left[name] :])
    assert set(drums) == right  # every right-half key a drum, nothing else


def test_the_drum_half_plays_every_row_a_beat_holds():
    voices = set(_drums().values())
    assert voices <= set(ALL_DRUM_ROWS)
    assert voices == set(ALL_DRUM_ROWS)  # the acoustic kit's sixteen, each reachable


def test_chords_rows_take_their_keys_and_places_from_the_hooks():
    # every lookup of a row's keys goes through codesOf (the split), every
    # key -> place through at (the snake); the classic piano gives way
    assert "keyOrder?.codes(r, ROWS[r])" in CHORDS
    assert "keyOrder?.snake() && rank(r) % 2" in CHORDS
    assert "!window.synthlab.keyOrder?.on()" in CHORDS
    assert "ROWS[r].codes" not in CHORDS.replace("codes(r, ROWS[r])", "")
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
    for v in ("synth", "drums"):
        assert f'data-rowsplit="{v}"' in html
    assert 'data-cmd="Typing rows order: snake (every other row runs back)"' in html
    assert 'data-cmd="Typing rows: the right half plays the drums"' in html


def test_only_the_rows_layout_and_the_keys_gate():
    assert '(S.letters?.get?.() ?? "rows") === "rows"' in JS
    assert "S.typing?.(e)" in JS and "e.ctrlKey || e.metaKey || e.altKey" in JS
