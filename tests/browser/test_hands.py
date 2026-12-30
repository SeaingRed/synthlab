"""Two hands and the Evolve pad (hands.js, evolvepad.js), in Chromium.

What these journeys prove: with two hands each half of the typing rows
and each side of the split plays its own sound and nothing of the
other's, both are heard at once, and ⇄ trades them; the second hand
sounds while the first is on rendered keys, and beside drums on the other
half; a row plays its own layer with rows → sounds; the pad moves a note
that is being held, and one undo takes the drag back. Which sound played is read off
what the voices were sent. Nobody has listened.
"""

from __future__ import annotations

# every note started from here on: the names of the sounds that got it
SPY = """() => {
  window.heard = [];
  const post = MessagePort.prototype.postMessage;
  MessagePort.prototype.postMessage = function (m, ...r) {
    if (m?.type === "noteOn") window.heard.push(m.p.name);
    return post.call(this, m, ...r);
  };
  const S = window.synthlab, on = S.laneOn;
  S.laneOn = (id, lanes, ...r) => {
    lanes.forEach((l) => window.heard.push(l.name));
    return on(id, lanes, ...r);
  };
}"""


def _load(studio, name: str) -> None:
    r = studio.page.request.post(
        studio.server.url + "/fragment/factory/load",
        form={"name": name},
        headers={"HX-Request": "true", "Origin": studio.server.url},
    )
    assert r.ok


def _ready(studio, page) -> None:
    studio.settle()
    page.locator(".view-head h1").click()
    page.keyboard.press("KeyA")  # the first key starts the engine
    page.wait_for_function("() => window.synthlab.live.ready()")
    page.wait_for_timeout(400)
    page.evaluate(SPY)


def _two(studio):
    """Acid Alley on the left (the loop's), Sub Bomb on the right, edited."""
    page = studio.open("editor")
    _load(studio, "Acid Alley")
    page.reload()
    studio.settle()
    page.click("#hands button")
    page.wait_for_function("() => synthlab.piano.patch().hand === 1")
    _load(studio, "Sub Bomb")
    page.reload()
    _ready(studio, page)
    return page


def _heard(page, *keys: str) -> list[str]:
    page.evaluate("() => { window.heard = []; }")
    for k in keys:
        page.keyboard.down(k)
    page.wait_for_timeout(250)
    for k in keys:
        page.keyboard.up(k)
    page.wait_for_timeout(100)
    return page.evaluate("() => window.heard")


def test_each_half_plays_its_own_sound_and_swap_trades_them(studio):
    page = _two(studio)
    for key, name in (("KeyA", "Acid Alley"), ("KeyJ", "Sub Bomb")):
        page.evaluate("() => { window.heard = []; }")
        page.keyboard.down(key)
        page.wait_for_timeout(120)
        assert studio.level(4) > 1e-3, f"{key} is silent"
        page.keyboard.up(key)
        page.wait_for_timeout(600)
        assert page.evaluate("() => window.heard") == [name]
    assert sorted(_heard(page, "KeyA", "KeyJ")) == ["Acid Alley", "Sub Bomb"]
    page.click("[data-hands-swap]")
    assert _heard(page, "KeyA") == ["Sub Bomb"]
    assert _heard(page, "KeyJ") == ["Acid Alley"]


def test_the_split_point_parts_the_on_screen_keys(studio):
    page = _two(studio)
    keys = page.locator('.pkey[data-side="left"]')
    page.locator("#hand-split").evaluate(
        """(s) => { s.value = '65';
          s.dispatchEvent(new Event('change', {bubbles: true})); }"""
    )
    assert keys.count() == 65 - 21  # A0..E4 of the whole keyboard
    for side, name in (("left", "Acid Alley"), ("right", "Sub Bomb")):
        page.evaluate("() => { window.heard = []; }")
        studio.pointer_down(f'.octave:not([hidden]) .pkey[data-side="{side}"]')
        page.wait_for_timeout(150)
        studio.pointer_up()
        assert page.evaluate("() => window.heard") == [name]


def test_the_other_hand_sounds_beside_rendered_keys_and_drums(studio, server):
    page = _two(studio)
    # drums on the right half: the left still plays its own sound
    plays = page.locator('select[data-half="right"][data-set="plays"]')
    plays.evaluate(
        """(s) => { s.value = 'drums';
          s.dispatchEvent(new Event('change', {bubbles: true})); }"""
    )
    studio.settle()
    assert _heard(page, "KeyA", "KeyJ") == ["Acid Alley"]
    plays.evaluate(
        """(s) => { s.value = 'rows';
          s.dispatchEvent(new Event('change', {bubbles: true})); }"""
    )
    # the edited hand on rendered keys (spectral has no live voice)
    server.app.state.studio.patch.osc1 = "spectral"
    page.reload()
    _ready(studio, page)
    assert not page.evaluate("() => synthlab.piano.patch().worklet_ok")
    page.evaluate("() => { window.heard = []; }")
    page.keyboard.down("KeyA")
    page.wait_for_timeout(300)
    assert studio.level(4) > 1e-3
    page.keyboard.up("KeyA")
    assert page.evaluate("() => window.heard") == ["Acid Alley"]


def test_a_row_plays_its_own_layer(studio, server):
    page = studio.open("editor")
    _load(studio, "Acid Alley")
    r = page.request.post(
        server.url + "/fragment/layer/add",
        headers={"HX-Request": "true", "Origin": server.url},
    )
    assert r.ok, r.status
    _load(studio, "Sub Bomb")  # onto layer 2, the one now edited
    page.evaluate("() => localStorage.setItem('synthlab.rowsBy', '1')")
    page.reload()
    _ready(studio, page)
    names = page.evaluate(
        """() => { const p = synthlab.piano.patch();
          return [p, ...p.layers].map((l) => [l.slot, l.name]); }"""
    )
    by_slot = dict(names)
    assert len(by_slot) == 2, names
    page.evaluate(
        """() => localStorage.setItem('synthlab.rowLanes',
          JSON.stringify({num: 1, top: 1, home: 2, low: 2}))"""
    )
    page.reload()
    _ready(studio, page)
    assert _heard(page, "KeyQ") == [by_slot[1]]
    assert _heard(page, "KeyA") == [by_slot[2]]


def test_the_evolve_pad_moves_a_held_note_and_undoes_in_one(studio, server):
    page = studio.open("editor")
    _load(studio, "Acid Alley")
    page.reload()
    _ready(studio, page)
    before = server.state.patch
    page.click(".sb-evolve")
    page.wait_for_selector("#evolve-pad:popover-open #ev-pad")
    page.wait_for_timeout(400)
    page.evaluate(
        "() => { window.mods = 0; const p = MessagePort.prototype.postMessage;"
        " MessagePort.prototype.postMessage = function (m, ...r) {"
        " if (m?.type === 'mod') window.mods++; return p.call(this, m, ...r); }; }"
    )
    page.keyboard.down("KeyA")
    box = page.locator("#ev-pad").bounding_box()
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.mouse.down()
    page.mouse.move(box["x"] + box["width"] - 20, box["y"] + 20, steps=8)
    assert page.evaluate("() => window.mods") > 0  # the held note follows
    page.mouse.up()
    page.keyboard.up("KeyA")
    studio.settle()
    page.wait_for_timeout(500)
    moved = server.state.patch
    assert moved != before
    page.keyboard.press("Escape")
    page.locator(".view-head h1").click()
    page.keyboard.press("Control+z")
    studio.settle()
    page.wait_for_timeout(500)
    assert server.state.patch == before


def _sends(page) -> list[dict]:
    """Every message the voices got since the last ask."""
    return page.evaluate("() => { const m = window.sent; window.sent = []; return m; }")


def test_both_hands_are_live_and_a_held_note_outlives_the_switch(studio):
    page = _two(studio)
    lanes = "() => synthlab.piano.patch().layers.filter((l) => l.hand)"
    assert page.evaluate(f"({lanes})().map((l) => l.mode)") == ["live"]
    # no rendered note is fetched for the other hand, and the wheel and the
    # pressure reach both hands' voices
    page.evaluate(
        """() => { window.sent = []; const post = MessagePort.prototype.postMessage;
          MessagePort.prototype.postMessage = function (m, ...r) {
            if (["noteOn", "noteOff", "allOff", "dispose", "wheel", "aftertouch"]
              .includes(m?.type)) window.sent.push({type: m.type, id: m.id});
            return post.call(this, m, ...r); }; }"""
    )
    page.keyboard.down("KeyA")
    page.keyboard.down("KeyJ")
    page.wait_for_timeout(300)
    assert [m["type"] for m in _sends(page)] == ["noteOn", "noteOn"]
    page.evaluate("() => { synthlab.piano.wheel(0.5); synthlab.piano.aftertouch(1); }")
    assert [m["type"] for m in _sends(page)] == ["wheel"] * 2 + ["aftertouch"] * 2
    # the other hand edited while both notes are held: neither voice ends
    page.evaluate("() => synthlab.post('/fragment/hands', { to: '0' })")
    page.wait_for_function("() => synthlab.piano.patch().hand === 0")
    page.wait_for_timeout(300)
    got = [m["type"] for m in _sends(page)]
    assert not {"noteOff", "allOff", "dispose"} & set(got)
    assert studio.level(4) > 1e-3
    page.keyboard.up("KeyA")
    page.keyboard.up("KeyJ")
    page.wait_for_timeout(100)
    assert "noteOff" in [m["type"] for m in _sends(page)]
    assert _heard(page, "KeyA") == ["Acid Alley"]
    assert _heard(page, "KeyJ") == ["Sub Bomb"]
