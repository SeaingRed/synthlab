# Render pipeline and caches

`StudioService.render` (the one entry point), `render.py`'s stems and
their cache keys, how a loop is made to meet itself, the two WAV
caches and the note memo. Section and song rendering are in
`song-render-export.md`; what each layer plays in `lanes-and-layers.md`.
Index: `README.md`.

## One render entry point

**One render entry point** (`StudioService.render(view, *, patch=None,
chain=None, mix=None, post=None) -> RenderResult`): `render_inputs`
builds the inputs, `_ensure` caches under `RenderInputs.key()` and times
into `perf.record_render`. `do_render`, `preview_trigger`, the browse
auditions, Bass Lab's panels (`result.audio()`, decoded from the cached
WAV, so a reader hears exactly the bytes ▶ plays), its phone test
(`post="phone"`: `POSTS`, cached under the loop key + the post name)
and the clip bounce all go through it — none picks between
`render_loop`, `render_audio` and a cached lookup or builds inputs by
hand. The panels, the phone test and the bounce render the *requesting*
view's ▶ (`view_of`). `tests/studio/test_sound_sources.py::
test_every_listener_hears_the_views_play_render` holds all three to ▶
in every view. Don't call `render_loop`/`render_audio` from a route.

A render of something not in the session goes through it too, by
override, never by putting the session in its place and back: a browse
audition's `patch` / `chain` / `mix`, and a loop made
a clip (`routes/takes.py` `_bounce`) — `arrangement=` (the edited layer's notes, clock, tempo
and key, heard as the main layer; a loop view only) and `parts=` (the
parts heard instead of `view_parts`), with the loop's sound as `patch` /
`chain`. Neither override touches the session (`test_key_takes.py` holds
a bounce's session byte for byte).

**An edit's render goes first.** `_ensure` renders a loop under
`sequencer.live()` (`render.live_render`): its stems take `live-stem`
threads and its notes `live-note` threads, pools of their own, and while
one runs a background job about to start — a song section's stem or note
on the shared pools, a key's `/note` warm-up — waits for it
(`yield_to_live`, at most `LIVE_YIELD_S`, 2 s: never starved). On the
shared pools an edit's stems queued behind a whole song's, and ~30 song
threads took turns on the GIL with it: a knob posted while
`/song/plan.json` rendered took up to 1.3-1.65 s (54-84 ms otherwise),
now 0.40-0.51 s at worst. **A job already running stops at its next
kernel** (`sequencer.stand_aside`, called by `_native.kernel` at each
lookup): only on the shared pools' threads, and never later than
`LIVE_PAUSE_S` (1 s) after the live work began, so a lock a paused job
holds cannot deadlock the work that wants it. It pauses, and never
changes what is rendered or which plan is published. Live work that hands
jobs to another pool wraps them in `carry_live`, or they would stand
aside for the request waiting on them. An edit's whole request is live
too, not only its render (`routing-and-boundary.md`, "An edit comes
before the renders behind it").

## Render pipeline (`render.py`): stems and their keys

Render pipeline (`render.py`): the loop renders as **stems** (main layer,
each other layer, drums), each cached in `StemCache` keyed by content hash — a
live tweak re-renders only the section that changed. **The StemCache
holds float32** (`RENDER_REV` 4; it holds a song section's
master-processed cycle too): half float64's bytes, measured on a 480 s
song where the stems were ~1.0 GB of a 2.5 GB peak. A stem is rounded
once where it renders (`render.hold`), so a mix sums the same samples
whether the stem was just made or cached, with or without a cache; every
read (`get` / `peek`) is a read-only float64 copy, so the mixes, the FX
and the native kernels never see float32. The rounding is ~6e-8 of full
scale, under the 16-bit WAV's step. Per-layer FX chains
bake into their stem; master FX apply to the sum; one normalization at the
end.

**A song's renders outlive the studio** (`renderstore.py`,
`tests/studio/test_render_store.py`): what the StemCache holds of a song
(`KEPT`: a section's mastered cycle, a track's cycle, a return) is also
written to `<data dir>/render-cache/<engine>/`, one background thread, up
to 3 GB, least recently read out first, never with under 5 GB free. The
engine's name is a hash of every Python file, the kernels and the
libraries, so an update starts empty and `RENDER_REV` is not what guards
it. `reset_caches` empties it. The folder can be deleted at any time. It is
listed at the first write and then only when a running count says it is over
its bound: listing a full store (some 300 files) after every write held up
the song's own renders.
`once(cache, key, render)` is one render a key at a time, for stems,
sections, takes and returns alike.

**One list a stem: `STEM_READS`** names the `Arrangement` fields each kind
of stem (main, layer, drums, clips) reads, and `_stem_jobs` hands the key
and the build the same arrangement with every other field at its default
(`_reading`): a field a build reads and the list does not name cannot be
heard, so it cannot be missing from the key unnoticed.
`tests/studio/test_stem_reads.py` changes every `Arrangement` field in turn
and fails when a stem's audio moves and its key does not. A new field that
a stem reads goes on the list *and* in that stem's key payload.

**A stem key carries everything its render reads**
(`tests/studio/test_render_cache_keys.py`): a layer's includes the
main velocity lane (`_row_events` reads it when the layer has none of its
own) and the layer dict itself, which carries its own velocities, slides
and arp (see "Every synth layer plays its own sequencing", `lanes-and-layers.md`), and a stem whose FX hold a
Sidechain adds the kick hits and the drum clock (`_chain_clock`), since
`build_chain` reads them off the arrangement. Every FX chain is built
from `chain_arr(inp)`: the arrangement with `drums=[]` when drums aren't
among the parts, the same thing `RenderInputs.key()` drops — so a
sidechain does nothing without drums, in the render as in the key. **A
kick that does not sound does not duck** (`fxrack.kick_steps`, the one
list the render, the live keys' `fxlive.live_chain` and the stem key
read): hits hidden past a shrunk drum grid, a muted kick row and one
silenced by another row's solo (`state.drum_row_sounds`, which
`arrange.drum_hits` asks too) are left out — else a muted kick would
pump the synth. Mute and solo reach the stem key as the hits they
leave, so a session with neither keeps its keys. Chance is followed, a
hit's own and its row's (`arrange.drum_rests`, the schedule's own rolls:
each pass of a loop, each repeat of a section and every chunk of it),
on the grid (no swing, no humanise). A duck with no audible kick is the
`pump` unit. Per-hit drum data says when (`drums.md`, "The sidechain"):
a nudged kick ducks where it lands and a
ratcheted one on every retrigger — so `kick_steps`, and the `kicks` of
a stem's `_chain_clock`, may hold step numbers with a fraction, and
are whole numbers for a pattern without per-hit
data. **The drums stem's key gains `drum_hits` and `row_swing` only
when the arrangement has them** (`Arrangement.drum_hits` /
`.drum_row_swing`, absent when unset: `schema.arr_dict`): every stem
key and loop key from before them holds. **The main stem's key gains
`strum` only when it plays** (`arrange.strum_beats`: set, and no arp),
and a layer's dict carries its own the same way
(`song_bridge.lane_render`); the loop key holds it through `arr_dict`.
**So does the note grid's timing inside a step** (`note_nudge`, free
record's loops: `arrange.nudge_of` — set, and no arp; a
layer's only on its note steps): no key of a loop without one moved, and
`RENDER_REV` did not (`tests/studio/test_render_cache_keys.py`,
"timing inside a step"). **And each note's own feel** (`note_feel`, a
take as played: `notefeel.of` — set, and no arp; a layer's only on its
notes' starts, `song_bridge.lane_render`): absent from every key of a layer
without one (`tests/studio/test_note_feel.py`).
**A loop with chance is several passes** (`RenderInputs.passes`:
`song_model.loop_passes` at the end of `svc.render_inputs`
tiles a loop whose layers hold a chance lane, or whose beat rolls, to `LOOP_CHANCE_PASSES`
passes, each rolled afresh — `loop-and-perform.md`, "The chance lane"):
the key gains `"passes"` only then, so no loop without chance moved and
the one-pass key such a loop had is never served again — a version
folded into the keys that hold chance only, no `RENDER_REV` bump.
A render that plays a beat that rolls has `drum_chance` in its key too.
`RenderResult.passes` rides the result, and `render.preview_url` puts it
on the URL (`?passes=N`) for audio.js's playheads.
**A
section's FX-parameter lanes** (`song.md`, "FX-parameter lanes") are part
of the chain's run, so a cycle stem's key gains `"fx_auto"` — the lanes
that find their unit in its chain — and `section_key` gains the section's
`fx_auto`, both **only when set**; such a stem is cached as a
`render._LaneStem` (the stem and its second ring). A unit a lane targets
carries an `id` in the chain, and so in the keys that hash the chain;
every other chain, and every key made from one, is unchanged. The
meter's analysis is `analysis.meter` (one FFT: sub share and centroid),
not the full `extract`; section results carry none.

### A loop has to meet itself

**A loop has to meet itself** (`tests/studio/test_loop_assembly.py`).
Each section's FX run on the *un-tiled* render and `_wrap_tile` folds the
wet tail onto the start; running them on the already-tiled stem cut every
reverb and delay dead at the loop point. Master FX process **two repeats
and keep the second**, so the chain is in the steady state a looping
player hears (`_kick_times` therefore emits several loops of triggers, on
the drum machine's own clock rather than the synth grid's).
`normalize_master` scales by a high percentile of the mix and then limits,
because peak normalization handed the volume of everything to its single
loudest sample (`RenderResult.norm_gain_db` is the gain it applied: a
take's loop is played at the keys' level by undoing it in the player,
never in the render — `loop-and-perform.md`, "At the keys' level"); the limiter runs over two repeats too, or it ducks the
loop's opening attack and leaves a step in level at every wrap. Finished loops also cache as `RenderResult` in `RenderCache` keyed by
`RenderInputs.key()` (which must include *every* input that affects
audio — there is no free `render_key(...)` function, so an edit
reproducing the render pipeline by hand must call `RenderInputs.key()`).

### The loop key: `RENDER_REV`, and the drums layer only when it is read

A second hand's layers (`synths.md`, "Two hands") enter the loop's inputs as
more layers, only where they have notes: every other session keeps its keys.

**`render.RENDER_REV` is the one engine salt.** `/preview/{key}.wav` is
served `immutable` for a year, so a key must never come to mean different
audio. `RenderInputs.key()` carries `RENDER_REV`; a section key holds its
`RenderInputs` key and a post-processed loop's key (`POSTS`) is made from
the loop's, so all three move with it. **Bump it in the same change as
any edit — engine, `arrange.py`, an FX unit, `render.py` — that moves
what the same inputs render to**, and update the pinned literals
(`tests/studio/test_render.py` x3, `test_song_routes.py` x1). It replaces
a new salt per fix; the per-fix salts that exist (`layer_gain_v`,
`_cycle_fixes`) stay. Rev 1 is the release rule: a gated
note's release lasts the patch's release time; rev 4 is float32 stems
(above); rev 6 is a tuning that reaches every note, a choke group in the
drum stem's key and a duck as long as its audio; rev 7 is a layer's effects
ringing to its loop's end wherever its notes stop, and a section chunk's
curve read over its whole cycle. Stem keys, note keys and
the voice-take key do not carry it: they address in-memory caches and
`no-store` responses (a voice take rides `/preview` under a key that
holds the take's own content).

**A render without the drums part hashes none of the drums layer**
(`lane_fields("drum")`: grid, kit, clock, swing, humanise, velocities,
mixer, one-shot slots, the per-hit table and the rows' own swing) — and
with the drums part the last two are in the key only when set
(`schema.arr_dict`: what `RenderInputs.key()` hashes instead of
`asdict(arr)`), so a drum velocity edit does not re-key and
re-render the Synths bench and every card audition for identical audio.
What a chain still reads off the drum clock stays in, by the stem keys'
own rule: `RenderInputs._chain_clock()` is `_chain_clock` over
`chain_arr(inp)` for the master chain and, with the synth, the main
layer's and each other layer's — a beat repeat's or a tape stop's period (the
same two entries: gcd(bars, drum_bars),
whether or not the drums play) and a sidechain's kick list (empty
without drums) and grid. Absent from the key when no chain reads it
(`tests/studio/test_render_cache_keys.py`).

### Tuning, chokes and long ducks

- **A tuning** (`Arrangement.tuning`) is applied where a name becomes Hz
  and nowhere else: `Synth(patch, tuning=)`, handed on by `arrange._song`
  to every scheduler. Never convert a pitch to Hz before `Synth.note`: a
  number there is a MIDI note, so a converted one sounded near 30 MHz.
  `_timing` puts it in a synth stem's key and `NoteMemo.synth` in a note's,
  absent in 12-TET.
- **Choke groups** (`drum_chokes`) are in the drum stem's payload when set.
- **A sidechain or pump is built for its audio's length**
  (`fxrack.build_chain(span=)`): without it the triggers stop after eight
  drum loops.
`tests/studio/test_tuning_chokes_ducks.py` holds all three, warm cache
against cold.

## `arrange.py`

`arrange.py` — piano-roll grid → `Song`. Plain per-row scheduling normally;
arps and 303 slides switch a layer (main or not) to a time-ordered
timeline scheduler (`_lane_timeline`).

### Meter and ramp in the keys

`Arrangement.meter` and `.ramp` are ABSENT from `arr_dict` at 4/4 and no
ramp (`schema.ARR_NEUTRAL`, `arr_unset`), so no loop key, section key or
stem key moved; a stem key gains `meter` / `ramp` only when set
(`render._bar_clock`, in `_timing`, `_drum_timing`, the clip stems and
`_chain_clock`). `RENDER_REV` did not move: no key's audio did.

## Two WAV caches

**Two WAV caches** (`render.py`, `tests/studio/test_note_cache.py`):
`svc.cache` (`RenderCache`) holds **only** what `/preview/{key}.wav`
serves — loops, bounces, tile previews, voice takes, song sections — and
`svc.notes` (`NoteCache`) holds the one-shots that their own routes serve:
`/note/{pitch}.wav`, `/breed/note/{tid}.wav`, drum hits. Two caches,
because in one shared cache a burst of keys would evict the loop the
browser was about to fetch and `/preview` would 404. Both are `lru.LRU`s bounded in
**bytes as well as entries** (`max_bytes`/`sizeof`; RenderCache 256 /
192 MB, NoteCache 256 / 64 MB): WAVs range from a drum hit to a 72 s (the loop cap; a few seconds as a rule)
section, so a count bounds neither memory nor how many fit. A new route
that serves its own WAV puts it in `svc.notes`; anything announced via
`preview-ready` goes in `svc.cache`. `/debug/stats` reports both.

## The first page

A studio just started draws its first page without doing again what the last
one did (`tests/studio/test_first_page.py`; 2.8 -> 1.1 s under a profiler, the
plain request 1.4 -> 0.3): the compiled templates are kept in the user's cache
folder (`app.TemplateCache`, `%LOCALAPPDATA%\synthlab\templates`), each used
only for the source and the code that made it (`renderstore.engine`, so any
change of Python compiles them once more), and the agent's SDK is looked for,
not imported (`agent.client.sdk_available`).

## Note memo

**Note memo** (`arrange.NoteMemo`, `render.NOTE_MEMO`,
`tests/studio/test_note_memo.py`): the loop/section stems' notes by
(patch content, `_engine_sig()`, arguments), read-only arrays, in a
sixty-fourth of the RAM, 96 to 512 MB (`render._note_memo_bytes`: a song's
distinct notes are 150-250 MB, and at a flat 96 a fader or the next section
rendered them again — a garage starter's whole plan 7.7 -> 4.1 s). A
one-cell edit re-renders its stem but only the new note (a pluck loop's
fresh render 120-150 ms -> 12-16 ms). Opt-in via `build_song(memo=)`;
the engine sig holds the ids of `Synth.note`, `core.noise`,
`sequencer.render_each` and the native switches, so a test's spy or
swap misses rather than being served the real engine's notes.
`/debug/stats` reports `note_memo`.
