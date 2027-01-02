# Lanes and layers

What each synth layer plays in a loop and in a song section: per-layer
velocities / slides / arp, following layers, the main layer,
`loop_mix` (mute, solo, focus), the layer strip, and layers inside
sections. How a slot's belongings are stored is in `state.md`
("Layers"). Index: `README.md`.

## Every synth layer plays its own sequencing

**Every synth layer plays its own sequencing** — main or not, loop or
song section: its velocities, slides and arp (curves: main layer only).
- A layer's render dict carries them as `velocities` / `slides` /
  `arp_mode` + `arp_octaves` (and, in a tiled section cycle, `arp` =
  [pitches, start_step, period], like `SectionParts.arp`), written by
  one function, `song_bridge.lane_render`, and only when audible:
  velocities at the steps the layer reads (every step under an arp,
  else its note steps) that differ from the main layer's; slides on its
  note steps; the arp when on. So a plain layer's dict — and every
  loop, scene and migrated section key — is byte-identical to before.
- `arrange.build_song` reads them via `layer_arrangement`; a layer with
  an arp or slides goes through the main layer's `_lane_timeline` (arp
  sequence, slides, swing, velocities, breaks, the `arp` tuple), any
  other plays per row exactly as it always did.

### Velocities: absent means the main layer's

**Velocities: absent means the main layer's.** A layer dict without
`velocities`, a slot never stashed (`seq` None, an old save) and a
pool pattern with an empty velocity lane all play the main layer's —
the legacy render every migrated scene's key depends on. A stashed
slot's empty lane is its own (all 0.9), so `layer_note_data` writes
it into its pattern as explicit 0.9s where the main layer's would
differ, and `to_loop` gives a slot from an empty-lane pattern a copy
of the main layer's velocities. A slot never stashed also plays no arp
or slides (it takes over the live ones when first selected).

### Following layers

**Following layers** (`{"follow": {"octave": -2..+1}}`, optional
`role`: sub/pad/pluck/air — a bred Sound's layers, `studio/genome.py`,
or any slot whose strip Follow is on) ignore their own cells (kept,
for Follow off): they play the main layer's notes moved by
the octave, with its velocities, slides (on their note steps) and arp.
`arrange.follow_layer` resolves one into a plain layer dict at render
time — `_stem_jobs` does it before building the stem, so the stem's
cache payload carries the notes it plays and a main-grid edit
re-renders it; `build_song` does it too for direct callers. Both keys
are optional in `schema` (`drop_unset`): no older layer, preset or
render key gains one. `other_layers` counts a follower as sounding
(`sounds_in_loop`). `_loop_lanes` hands the song bridge materialised
copies (`state.materialise`, same render) — patterns hold notes, so a
section → loop round trip brings back plain layers. No state-version
bump: an older build reading a follower drops `follow` (unknown key)
and plays the slot's own cells there.

### The main layer

**The main layer** (`state.main_layer`, schema'd, `main_index()`) is
the slot followers follow. None (every older session) means the
active slot; `select_layer`, `set_follow` and `add_layer` pin it
before anything moves, so **selecting a layer never moves the main
layer or detaches a follower** (materialising every follower would leave
the stack on Synths silent). The main layer never
follows (the follow route refuses it with a toast; `main_index` skips
a following slot). **A following slot being edited keeps following**:
`_lane_over` gives the edited layer the main layer's notes at its octave
(`lane_arrangement()` in the working loop; Perform's transport shows a
`lane-follow-note` saying its own grid isn't what plays).
`main_arrangement()` is the main slot's cells + `seq` on the working loop's
clock when it isn't the edited one. Loads that replace the other layers
(a v2 preset / layered card with layers, `section_to_loop`) make the
edited slot the main again (`_make_active_main`). **The main layer's
notes never leave with it**: clearing the main slot (✕) hands them to
a follower — the edited one first, else the first with a sound — which
takes what it was playing as its own cells, stops following and is
pinned as the main layer; other followers' octaves are re-based on it
(`_inherit_main`). A Sound loaded with its layers into an edited
follower keeps them the same way. Neither leaves an empty grid as
the main layer: a silent loop. With no follower, clearing un-pins it.

### `loop_mix(src, bench=)`: the one mix rule; mute and solo

**`loop_mix(src, bench=)`** is the one mix rule, used by
`render_inputs`: `src` is the main layer's notes — `main_arrangement()`
in a loop, **the reference phrase on a bench view**, where the edited
layer plays the phrase (at its octave when it follows) *and so does the
main layer when another slot is edited*. Other plain slots play their
own cells — on a bench view, one with none plays the phrase (as the
main layer does there; `_render_slot`, `lanes`). When the main is the edited layer, followers keep the lazy
render-time path (render dicts and keys byte-identical to before);
otherwise they are resolved against `src` up front (`_render_slot`).
**Mute and solo** (`audible`): while any slot has `solo` only soloed
slots are heard; mute wins over solo. `solo` is a slot key (schema
`Opt(Bool)`, absent unless set, in `_LAYER_STATE_KEYS`: never render
input, never in a preset, scene or the song — monitoring).
`other_layers()` (presets, direct renders) ignores solo. Who is heard
is `StudioState.lanes` (via `audible_layers(state, view)`, which adds
"This layer" on bench views) — the one predicate for ▶ *and* the live
keys (`for_keys`: the key stands in for the main layer's notes, so
plain slots on their own patterns drop out; see "Live keys sound like
the loop" in `live-voice.md`).

### Layer strip

**Layer strip** (`fragments/layer_strip.html`, region `layer-strip`,
`svc.layer_context()`, outside `#sound-bar` because that form posts
on every input; morphed OOB so a clicked toggle keeps focus): one row
per slot — number + name (click = edit it; the edited row is amber
with "✎ editing" and `aria-current`), MAIN / role badge and what it
plays ("follows main −1 oct", "own notes (3)"), a speaker that says
whether ▶ hears it (its label says why not: muted / another layer is
soloed / ▶ is set to This layer; a slot with a sound and no notes of
its own plays the phrase on Synths — "plays the phrase (no notes of its
own)" — silent there, "All layers" would hear two of
three), level (`/fragment/layer/gain`, `change`; suppresses its own
strip), M, S (`/fragment/layer/solo`), Follow + octave
(`/fragment/layer/follow`, `on`/`octave`), ✕ (`/fragment/layer/clear`;
no confirm — the user asked for it gone. On the edited slot the panels
move to the nearest slot with a sound first and the whole page comes
back; only the one sound there is cannot be cleared). ＋ on a sound in
the list (`/fragment/layer/add` with a `source`) is never refused: with
every slot full, or while a song track's sound is edited, it loads over
the sound being edited (`svc.adopt`). Four
slots (`limits.LAYER_SLOTS`; the schema's `layers` pads a shorter
save rather than resetting it). Header: "▶ hears" All layers / This layer
(`/fragment/layer/focus`, `state.layer_focus`, persisted: a bench
render — and a card's "in your mix", so it still equals Use's landing
— drops the other layers and unmutes the edited one; loop views are
untouched. A load that brings its own layers — "Use with its layers",
a v2 preset — turns it off, and that Sound's "in your mix" keeps its
layers: left on, it silently swallowed the layers just picked) and
"+ Add layer" (`/fragment/layer/add`: a copy of the edited sound, or
`source`+`name` — the dock's ＋ on preset/factory cards, the
Library's "＋ Layer", which lands on Synths — into the first free
slot, following at ±0, and selected; a toast when every slot holds
a sound. **`own=1`** — Perform's layer heads (`loop-and-perform.md`,
"The layer heads"): the new slot does NOT follow — it has its own empty
grid and sounds as soon as a note is drawn — and the page stays where
it is. Perform also picks the edited layer (`/fragment/layer/select`)
and turns a follower's Follow off without leaving the page).

**On Perform the slots are the layer heads** (`loop-and-perform.md`,
"The layer heads"): the same slots, one
head each — its name selects it (`/fragment/layer/select`), M / S are
this strip's routes, and ▾ puts any sound in it (`POST
/fragment/perform/lane/sound`, `StudioState.lane_sound`: the layer
becomes the edited one, one pattern undo step holding the whole loop).
**A load says what it replaces** (`StudioState.load_sound_as`, `LOAD_AS`):
"" the plain load, `layer` the edited slot's sound alone (a
layered Sound's layers stay behind), `whole` the stack (its layers, or
the other slots emptied), `add` a free slot following at ±0. A card's
Load on Synths asks it too, whenever the strip holds more than one
sound (`data-stack` on the strip) or the card brings layers
(`data-layered`; `sounds.yours` reads each saved file's layers once a
version) — otherwise loading "Acid Alley" after adding "Nebula
Sweep" as layer 2 would silently swap Nebula out.

**The Library's Use asks it too** (soundmenu.js; main#view's `data-stack`,
a card's `data-layered`, `tests/studio/test_library_use.py`), the whole
sound focused — and there **whole is the sound as its card previewed it**:
the post carries `match=1`, so the whole load
(`load_sound_as(preview=True)`) takes the master chain off (the preview is
the sound on its own: no session FX) and sets the layer to full level, and
the page resets the keys' own touch (piano.js `keysMatch`: velocity hard,
human 0, Room 0, strum 0 — per browser, never in the session). The stack
stash the whole load takes holds the master chain too
(`_stack_snapshot`), so "before last load" brings everything back — and
so does Ctrl+Z on Synths: every load is one undo step holding all it
replaced (`StudioState.sound_step`, below). With
one sound and a card without layers nothing is asked: Use is that
whole load at once. "This layer" and "add" stay as on Synths and never
touch the master chain or the keys.

### Sections

Sections: `section_arrangement` adds each sounding layer's
`pattern_seq` (regridded like its cells); same-grid sections compare
velocities with the main layer's, tiled ones always carry them;
`_tile_layer` / `_crop_layer` tile and crop `velocities`, `slides`
and `arp` exactly as `_flat` / `window` do the main layer's.
