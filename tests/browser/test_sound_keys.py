"""Save sound… keeps how the keys are set, loading it puts them back through
their own controls, and the switch beside Monitor turns that off."""

import json

NOW = """() => ({ room: +document.getElementById('space').value,
  strum: +document.getElementById('kbd-strum').value,
  human: +document.getElementById('kbd-human').value,
  vel: document.getElementById('kbd-vel').value,
  hold: document.getElementById('hold-toggle').getAttribute('aria-pressed'),
  plays: window.synthlab.plays.get(),
  kept: ['space', 'strum', 'kbdHumanAmt', 'kbdVel', 'hold', 'plays']
    .map((k) => localStorage.getItem(`synthlab.${k}`)) })"""


def _set(page, room, strum, human, vel, plays):
    page.evaluate(
        """([room, strum, human, vel, plays]) => {
      const go = (id, v, t) => { const el = document.getElementById(id);
        el.value = v; el.dispatchEvent(new Event(t, { bubbles: true })); };
      go('space', room, 'input'); go('kbd-strum', strum, 'input');
      go('kbd-human', human, 'input'); go('kbd-vel', vel, 'change');
      window.synthlab.plays.set(plays); }""",
        [room, strum, human, vel, plays],
    )


def _load(page, name):
    with page.expect_response("**/fragment/preset/load"):
        page.evaluate(
            "(name) => htmx.ajax('POST', '/fragment/preset/load',"
            " { values: { name }, target: 'body', swap: 'innerMorph' })",
            name,
        )
    page.wait_for_timeout(400)


def test_a_saved_sound_brings_its_keys_settings_back(studio):
    page = studio.open("editor")
    _set(page, "0.4", "25", "0.1", "0.7", "triad")
    page.click("#hold-toggle")
    mine = page.evaluate(NOW)
    page.click(".sb-save")
    page.fill("#save-dialog input[name=name]", "Mine")
    with page.expect_response("**/fragment/preset/save"):
        page.click("#save-dialog button[type=submit]")
    meta = next(studio.server.state.preset_dir().glob("Mine.meta.json"))
    assert json.loads(meta.read_text(encoding="utf-8"))["keys"] == {
        "room": 0.4,
        "strum": 25,
        "human": 0.1,
        "vel": 0.7,
        "hold": mine["hold"] == "true",
        "plays": "triad",
        "guitar": "",
    }
    # changed since: the sound puts them back, each kept by its own island
    _set(page, "0", "0", "0", "1", "note")
    page.click("#hold-toggle")
    other = page.evaluate(NOW)
    assert other != mine
    _load(page, "Mine")
    assert page.evaluate(NOW) == mine
    # the switch off: a load leaves the keys alone, and it is remembered
    page.click("#keys-recall")
    _set(page, "0", "0", "0", "1", "note")
    page.click("#hold-toggle")
    _load(page, "Mine")
    assert page.evaluate(NOW) == other
    page.reload()
    page.wait_for_selector("#keys-recall[aria-pressed=false]")
