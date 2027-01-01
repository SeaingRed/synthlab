def test_pack_and_board(studio):
    page = studio.open("library")
    page.select_option("select[name=pack]", "neurofunk", timeout=5000)
    page.click("button:has-text('Load bank')", timeout=5000)
    page.wait_for_selector("text=Neurofunk Orbit Bass", state="attached", timeout=5000)
    studio.open()
    page.on("dialog", lambda dialog: dialog.accept("Orbit"))
    page.evaluate(
        "() => Object.assign(synthlab.looper.slots()[0],"
        " {clip:'Fixture', bars:2, id:'A', n:1}) && synthlab.looper.paint()"
    )
    for cmd in ("rename", "copy", "saveBoard"):
        page.locator(f'[data-looper="{cmd}"]').evaluate("(el) => el.click()")
    page.reload()
    assert page.locator("#board-name").input_value() == "Orbit"
    page.locator('[data-looper="loadBoard"]').evaluate("(el) => el.click()")
    assert page.evaluate(
        "() => synthlab.looper.slots().slice(0,2).map(s=>s.label)"
    ) == ["Orbit", "Orbit"]


def test_sound_dna_ui(studio):
    page = studio.open()
    page.click('[popovertarget="evolve-menu"]')
    page.locator('[popovertarget="dna-panel"]').first.click(timeout=4000)
    page.locator("#dna-panel [name=madness]").fill("72", timeout=4000)
    with page.expect_response("**/fragment/dna", timeout=6000) as response:
        page.locator("#dna-panel button[type=submit]").click(timeout=4000)
    assert response.value.ok


def test_live_note_loop(studio):
    page = studio.open()
    page.evaluate("""() => {
        const s = window.synthlab;
        Object.assign(s.looper.slots()[0], {clip:"Test", bars:1, notes:[[0,.5,60,.8]]});
        window.synthlab.looper.paint();
        window.calls = [];
        s.loopVoice = {
          ready: async () => { s.ensureCtx(); await s.getCtx().resume(); return true; },
          play: (...args) => { window.calls.push(args); return true; },
          release: () => window.released = true
        };
        document.querySelector('[data-looper=liveNotes]').click();
    }""")
    page.wait_for_function("() => window.calls.length > 0", timeout=4000)
    assert page.evaluate("() => window.calls[0].slice(1,3)") == [60, 0.8]
    page.evaluate("() => document.querySelector('[data-looper=liveNotes]').click()")
    assert page.evaluate("() => window.released")


def test_live_notes_reach_master(studio):
    page = studio.open()
    studio.settle()
    page.evaluate("""() => {
        Object.assign(window.synthlab.looper.slots()[0], {
          clip:"Recorded", bars:1, notes:[[0,1,60,.8],[2,1,67,.7]]
        });
        window.synthlab.looper.paint();
        document.querySelector('[data-looper=liveNotes]').click();
    }""")
    studio.wait_sound()
    page.evaluate("() => document.querySelector('[data-looper=liveNotes]').click()")
    assert (
        page.locator("[data-looper=liveNotes]").get_attribute("aria-pressed") == "false"
    )


def test_multitrack_notes(studio):
    page = studio.open()
    page.evaluate("""() => {
        const s = window.synthlab;
        for (const i of [0,1]) Object.assign(s.looper.slots()[i], {
          clip:"Test"+i, bars:1, notes:[[0,.5,60+i,.8]]
        });
        window.synthlab.looper.paint();
        window.calls = [];
        s.loopVoice = {
          ready: async () => { s.ensureCtx(); await s.getCtx().resume(); return true; },
          play: (...args) => { window.calls.push(args); return true; },
          release: () => {}
        };
        document.querySelector('[data-looper=liveNotes]').click();
    }""")
    page.wait_for_function("() => window.calls.length > 0")
    page.evaluate("""() => {
        document.querySelector('#looper [data-slot=B]').click();
        document.querySelector('[data-looper=liveNotes]').click();
    }""")
    page.wait_for_function(
        "() => window.calls.some(x=>x[1]===61)"
        " && window.calls.filter(x=>x[1]===60).length>=2",
        timeout=6500,
    )
    with page.expect_download(timeout=4000) as download:
        page.locator("[data-looper=midi]").evaluate("(el) => el.click()")
    data = download.value.path().read_bytes()
    assert data[:4] == b"MThd" and data.count(b"MTrk") == 3
    page.locator("[data-looper=stopNotes]").evaluate("(el) => el.click()")


def test_audio_fx(studio):
    page = studio.open()
    page.evaluate("""async () => {
      const s = window.synthlab;
      s.ensureCtx();
      const c = s.getCtx();
      await c.resume();
      const buf = c.createBuffer(2,2*c.sampleRate,c.sampleRate);
      Object.assign(s.looper.slots()[0], {clip:"Test",bars:1,buf,id:"A"});
      document.querySelector('[data-looper=rename]').closest('#looper')
        .querySelector('[data-slot=A] [data-looper=play]').disabled=false;
      document.querySelector('#looper [data-slot=A] [data-looper=play]').click();
    }""")
    page.wait_for_function("() => !!synthlab.looper.slots()[0].fxGraph", timeout=3000)
    page.locator("[data-looper=muteFx]").evaluate("(el) => el.click()")
    page.wait_for_function(
        "() => synthlab.looper.slots()[0].fxGraph.gate.gain.value < .01", timeout=3000
    )
    page.locator("[data-looper=resetFx]").evaluate("(el) => el.click()")
    page.wait_for_function(
        "() => synthlab.looper.slots()[0].fxGraph.gate.gain.value > .99", timeout=3000
    )


def test_note_variations(studio):
    page = studio.open()
    result = page.evaluate("""() => {
      const s = window.synthlab.looper.slots()[0];
      Object.assign(s, {clip:"Original",bars:1,notes:[[0,1,60,.75]]});
      window.synthlab.looper.paint();
      document.getElementById("board-shift").value = 12;
      document.getElementById("board-hits").value = 5;
      document.getElementById("board-repeat").value = 2;
      document.querySelector("[data-looper=vary]").click();
      const changed = s.notes;
      document.querySelector("[data-looper=undoVary]").click();
      return [changed.length, changed[0][2], s.notes, s.clip];
    }""")
    assert result == [10, 72, [[0, 1, 60, 0.75]], "Original"]


def test_a_cleared_loop_and_a_saved_board_keep_both_hands_notes(studio):
    page = studio.open()
    page.on("dialog", lambda dialog: dialog.accept("Hands"))
    page.evaluate("""() => {
      Object.assign(synthlab.looper.slots()[0], {
        clip:"Two", bars:1, id:"A", n:1, notes:[[0,1,60,.8]], notes2:[[1,1,40,.6]]});
      synthlab.looper.paint();
    }""")
    both = "() => { const s = synthlab.looper.slots()[0]; return [s.notes, s.notes2]; }"
    want = [[[0, 1, 60, 0.8]], [[1, 1, 40, 0.6]]]
    press = "(c) => document.querySelector(`#looper [data-looper=${c}]`).click()"
    page.evaluate(press, "clear")
    assert page.evaluate("() => synthlab.looper.slots()[0].clip") == ""
    page.evaluate(press, "unclear")
    assert page.evaluate(both) == want
    page.evaluate(press, "saveBoard")
    page.reload()
    page.evaluate(press, "loadBoard")
    assert page.evaluate(both) == want


def test_frozen_notes_take_over_in_the_empty_slot(studio):
    """The live notes rendered (the server and the voice stood in for): the
    audio comes in on the next cycle, the notes stop, and the set has it."""
    page = studio.open()
    page.evaluate("""() => {
      const s = window.synthlab, bar = 60 / s.tempo() * (s.barBeats?.() || 4);
      Object.assign(s.looper.slots()[0], {clip:"Keys", bars:1, notes:[[0,.5,60,.8]]});
      s.looper.paint();
      s.loopVoice = {
        ready: async () => { s.ensureCtx(); await s.getCtx().resume(); return true; },
        play: () => true, release: () => {}
      };
      s.send = async (path) => ({ headers: new Headers({"X-Clip-Name": "Froz%20en"}) });
      s.fetchBuffer = async () => {
        const c = s.getCtx();
        return c.createBuffer(2, Math.round(bar * c.sampleRate), c.sampleRate);
      };
      document.querySelector("[data-looper=liveNotes]").click();
    }""")
    live = '[data-looper=liveNotes][aria-pressed="true"]'
    page.wait_for_selector(live, state="attached")
    page.evaluate("() => document.querySelector('[data-looper=freezeNotes]').click()")
    page.wait_for_function("() => synthlab.looper.slots()[1].on", timeout=8000)
    assert page.evaluate("""() => {
      const b = synthlab.looper.slots()[1], log = synthlab.looper.set().log;
      return [b.clip, b.label, !!b.src, log.map((e) => [e.op, e.slot, e.bar])];
    }""") == ["Froz en", "Frozen A", True, [["play", "B", 0]]]
    page.wait_for_selector(live, state="detached")


def test_a_version_of_a_loop_goes_into_the_empty_slot(studio):
    page = studio.open()
    page.evaluate("""() => {
      const s = window.synthlab;
      Object.assign(s.looper.slots()[0], {clip:"Keys", bars:2, label:"Riff"});
      s.looper.paint();
      s.send = async (path, form) => {
        window.sent = [path, form.get("clip"), form.get("bars"), !!form.get("effect")];
        return { headers: new Headers({"X-Clip-Name": "New", "X-Board-Bars": "4"}) };
      };
      document.querySelector("#looper [data-looper=effect]").click();
    }""")
    page.wait_for_function("() => synthlab.looper.slots()[1].clip === 'New'")
    assert page.evaluate("() => window.sent") == [
        "/loop/board-effect",
        "Keys",
        "2",
        True,
    ]
    bars, label = page.evaluate(
        "() => { const b = synthlab.looper.slots()[1]; return [b.bars, b.label]; }"
    )
    assert bars == 4 and label.startswith("Riff ")
