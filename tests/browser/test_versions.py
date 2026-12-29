from tests.browser.test_input_matrix_mixer import _open, _wait, track


def test_versions(studio, server):
    page = _open(studio, server)
    page.click("#version-open")
    page.fill("#version-body input[name=name]", "Verse")
    page.get_by_text("Save version", exact=True).click()
    page.get_by_text("Saved Verse", exact=True).wait_for()
    initial = track(server, "t1").get("pan")
    server.state.edit_song(
        lambda song: next(t for t in song["tracks"] if t["id"] == "t1").update(
            pan=0.673
        ),
        label="pan",
    )
    page.get_by_text("Recall mix", exact=True).click()
    _wait(page, lambda: track(server, "t1").get("pan") == initial, "restore")


def test_overlap(studio, server):
    page = _open(studio, server)
    page.click("#version-open")
    page.get_by_text("Check frequency overlap", exact=True).click()
    page.locator("#band-report small").wait_for()
    assert "Pre-master stems" in page.locator("#band-report").inner_text()


def test_compare(studio, server):
    page = _open(studio, server)
    page.click("#version-open")
    page.fill("#version-body input[name=name]", "A")
    page.get_by_text("Save version", exact=True).click()
    page.get_by_text("Compare mixes", exact=True).click()
    page.wait_for_function(
        "() => document.querySelector('#compare-result audio')?.duration > 0"
    )


def test_restore_pattern(studio, server):
    page = _open(studio, server)
    original = set(server.state.song["patterns"])
    page.click("#version-open")
    page.fill("#version-body input[name=name]", "Branch")
    page.get_by_text("Save version", exact=True).click()
    page.get_by_text("Browse saved patterns", exact=True).click()
    page.get_by_text("Copy to pattern pool", exact=True).click()
    _wait(
        page,
        lambda: len(server.state.song["patterns"]) == len(original) + 1,
        "new pattern",
    )
    assert original <= server.state.song["patterns"].keys()


def test_split_passes(studio, server):
    from synthlab.studio.clips import list_clips
    from tests.browser.test_song_playlist import use
    from tests.studio.test_song_routes import song_dict

    use(server, song_dict())
    page = studio.open("song")
    page.click('[popovertarget="song-rec-pop"]')
    page.check("#rec-passes")
    page.keyboard.press("Escape")
    page.evaluate("""async () => {
        const S=window.synthlab;
        S.ensureCtx();
        const c=S.getCtx(), b=c.createBuffer(1,c.sampleRate*2.5,c.sampleRate);
        b.getChannelData(0).fill(0.2);
        await S.songMic.close({sid:"s2",tid:"ta",at0:0,dur:1,passes:true,
          mic:{began:S.outLatency()||0,input:0,stop:async()=>b}},2.5);
    }""")
    clips = [c for c in list_clips(server.state.data_dir) if "-pass-" in c["name"]]
    assert sorted(round(c["seconds"], 1) for c in clips) == [0.5, 1, 1]
    sec = next(s for s in server.state.song["sections"] if s["id"] == "s2")
    assert any("pass-02" in a["clip"] for a in sec["audio"])


def test_backup_and_branch(studio, server):
    from copy import deepcopy

    from synthlab.studio.gen import build
    from tests.browser.test_song_playlist import use

    use(server, build.start("trance", 1).song)
    page = studio.open("mixer")
    page.click("#version-open")
    page.get_by_text("Project backups", exact=True).click()
    page.get_by_text("Save project backup", exact=True).click()
    page.locator("#version-body [role=status]").get_by_text(
        "Project backup ready", exact=False
    ).wait_for()
    page.get_by_text("Regenerate a section", exact=True).click()
    original = deepcopy(server.state.song)
    sid = max(original["sections"], key=lambda s: len(s["cells"]))["id"]
    page.select_option("#version-body select[name=section]", sid)
    page.fill("#version-body input[name=seed]", "873")
    page.get_by_text("Regenerate section", exact=True).click()
    _wait(page, lambda: server.state.song != original, "section change")
