# Synths: the bench, chords, Bass check

The Synths page (`/view/editor`) and the other bench views: how the
page is laid out, the reference phrase bench views render, A/B
compare, vs beat, macros, the chord bar / chord mode and Bass check.
A sound's own knobs and variants (the macro rack's centred knobs, the
Sounds dock's chips) are in `sounds-and-breeding.md`, "Sound macros and
variants".
Browse / audition / Use is in `sounds-and-breeding.md`; the layer strip
in `lanes-and-layers.md`. Index: `README.md`.

## Synths is a bench, Perform is the sequencer

**Synths is a bench, Perform is the sequencer.** The note grid, the
velocity/slide lanes live in Perform (`fragments/transport.html`); the
song is arranged on the Song page. Synths keeps only what
shapes a *sound*, top to bottom: the sound strip
(`fragments/sound_bar.html`, `id="sound-bar"` — play, `sound_id.html`
name/"edited"/layer, compare A/B + morph, undo, Evolve, Send, the one
Save, the read-outs `#analysis`; the layer strip below or beside — see "The sound strip's layout" below and "Layer strip" in `lanes-and-layers.md`),
the signal-chain bar (`chain.html`,
`studio/chain.py`: one stage per panel in engine order + the active
modulators), the panels in signal order (`paramui.PARAM_GROUPS`: Source,
Filter, Vowel, Amp envelope, Character, Motion — full-word labels unique
across groups, `hint` tooltips, `SUBHEADS` row headings, mod slots drawn
as one `.route` line each; the FM4 operator panel, wavetable
picker and sync block are drawn rows of the same fields:
`sounds-and-breeding.md`, "Oscillator panels"), the two FX racks side by
side, the macros, and last the sticky `.keys-dock` — everything that
*plays* the sound is in its head ("The play bar and its deck" below) (piano, Monitor — `space`
and `volume`, **not** part of the patch; Room is saved beside it with the
other keys settings: `keys-and-midi.md`, "The keyboard dock" — and the
chord bar with its Play tools drawer). `#sound-id`, `#signal-chain` and
the three panel drawings are regions (`views-and-regions.md`): an edit that moves them
brings them back OOB, rendered from lean contexts (`sound_context()`,
`chain_context()`), never a `page_context`.
The Sounds dock is a `popover`: a sticky column on desktop, a bottom
sheet under 900px. **Its head stays put** (`.sounds-head`, sticky in the
scrolling dock: the title, ☰, ‹ and the filter `#dock-filter`, which
sits outside the refreshed `#preset-list`, so a refresh keeps what is
typed). **‹ folds it** (`.cockpit.dock-collapsed`, per browser:
`synthlab.dock`): the column goes to 0 at every width — the wide
layouts' `#view` columns read `--dock-w`, which the folded cockpit pins
to 0 over the splitter's inline value, and the list itself is
`display: none`: the bench's own `#view[data-view="editor"] > .dock` gives
it a display, so the hiding rule carries `#view` too, or a 15 px strip with
its scrollbar lies over the panels) — and the way back is **Sounds ›**, a
type's icon beside it (`.dock-quick`: the list, opened at that type), Alt+B
(`.view-head > .dock-expand`) at the top, left of the page's title,
where it is found at once, and the folded column keeps no width at any
size. **It moves** like any
module of the page (`synths.sounds`, taken by its title row —
`frontend.md`, "Workspace: modules you can move"; dropped beside another
module it takes a list's width, however wide it stood): under the FX racks,
beside the panels, tabbed with the macros; Reset puts it back at the
left. Moved, ‹ folds it where it stands (a column of its own goes; under
or tabbed with others it keeps its head, ‹ turned ›) and Sounds › opens
it in place; its head and filter stay put over its own scroll wherever
it is, and under 900 px it is the bottom sheet. A row loads its sound on any click, its tags
included — a tag never fills the filter, which would hide the list on a
click meant to load; a pointer's click gives the focus back to the page (audio.js),
and a button the mouse focused never blocks the typing keys (piano.js
`keysBlocked` blocks only a `:focus-visible` one), so the new sound plays
from the keys at once. **Load says what it replaces**: while
the layer strip holds more than one sound (`#layer-strip[data-stack]`)
or the card brings layers of its own (`data-layered`), a row's name asks
first, in the sound menu's popover under the row (`#sound-pick`,
soundmenu.js, no list) — replace this layer / replace the whole sound /
＋ add as a layer — and posts its own load route with `as`
(`StudioState.load_sound_as`; `lanes-and-layers.md`, "Layer strip").
The default is focused: Enter loads as a load always did (the whole
sound for a card with layers, this layer for any other). One sound and a
plain card ask nothing. **☰** (`#sounds-compact`, per browser,
`html[data-sounds-compact]`) is one line a sound, the tags hidden, in
either density; until it is pressed it starts on under a finger (a
two-line row is 80 px there). **The filter says when nothing matches**: each shelf
(`.dock-shelf`) counts what it shows ("2 of 18") and goes with its
heading when it shows none, and `#dock-none` names the query, Esc, and
the Library (sounddock.js `applyDockFilter`). **The genre holds**: picked
from the genre menu, it stays while its sounds are picked one after another
— a pick redraws the view, and its morph put the menu back to its one
server option; sounddock.js remembers the genre (`genreWant`) and
selects it again as it fills the menu. Save sound… saves the whole sound by default —
"include layers, FX & curves" starts ticked: every layer, its FX and
curves, the Recipes' format 2 (unticked: the edited layer's patch) — and
opens under its button (`#save-dialog.dialog`, `position-area`), its
name field 24ch wide and holding the sound's name, selected (audio.js,
on open: Enter keeps it, typing replaces it), Save the dialog's primary;
a save toasts where it went and lights the new row in
Yours (`.just-saved`, scrolled to once). Automation curves open in the row's own `.curve-slot`
(`hx-target="next .curve-slot"`; Done hits `GET /fragment/curve-close`). Its ▶ renders a fixed reference phrase
(`studio/audition.py:PHRASES`, chosen by the `phrase` radio, persisted as
`state.audition`) instead of the arrangement, so swapping patches never
swaps what you hear them play — `StudioService.render_inputs(view)`
(`service/loop.py`) makes that substitution and nothing else in the render
path changes.

### Finding a sound

`studio/soundfind.py` says what each of the 1,015 shipped sounds is, read
from what ships and never typed in: its **type** (ten, each an icon: the
Core shelf's category or the library family it stands on, else its name,
else its tags — a pack's measured third tag is not read: it called 312 of
600 sounds a lead), its **genres** (`GROUPS`: eight groups, the menu's
`optgroup`s, each with "All …" and its count; `SAME` joins one style under
two names) and its **character** (`TRAITS`: dark / warm / bright **by the
thirds of its own type**, short / held / slow, clean / gritty / wide,
still / moving, from the stored patch, its FX and its measured centroid).
A new genre tag needs a place in `GROUPS` and nothing else
(`tests/studio/test_soundfind.py` fails on one without).

The cards stand in as many columns as the panel holds (`auto-fill`: two at
its own width, one pulled in, three pulled out), the row's buttons over the
name under the pointer. `S.listStep` (sounddock.js) is where an arrow goes in
a list in columns; the Song page's list uses it too.

`GET /fragment/dock-index` carries the table and soundfind.js searches it:
every word typed must be found, in the name or in any name its type,
genres and character go by ("warm dnb pad", "303", "rhodes"). Type, genre
and one trait a row narrow together; a sound on two shelves shows once in
an answer. **Goes with** and **Like this** (`GET /fragment/dock-match`)
rank the list against the sound on Synths — as shipped, its stored facts;
edited or your own, one note measured — and say why on each row. *Goes
with* takes the types that partner it in turn (`PARTNERS`), each by style,
then the octaves between the two centroids, then a different shape; *Like
this* is the nearest in centroid, spectrum, type and character. The answer
holds while you hear, add (＋) or load from it; ✕ or a second press ends
it. It is arithmetic on measurements: nobody has judged the pairs by ear.

### The sound strip's layout

(The aim: no ragged rows — no Resample / → Song or Agent / Save wrapping
onto lines of their own, no Phrase / Beat / Key in three rows of
different lengths, no read-outs floating where they land.) The strip
(`views/editor.html` `.sound-strip` › `.ss-grid` › `.ss-sound` + the
layer strip; style.css 7a2) is two parts, each wrapping **whole**:

- **Identity**: ▶ · the name (`--fs-l`) over one line of facts — "Layer 1
  of 4 ▶ the phrase · hold · 1 bar" (`.sb-title`: `#sound-id` drawn as
  contents, so its `.sid-meta` and ▶'s `.play-cue` share the line) · the
  sound's waveform (soundwave.js) · A, the crossfader, B ("A/B compare") ·
  Undo · ⚄ Evolve ▾ ("The Evolve pad"; ▾ holds Mutate) · Send ▾ (every way
  out of the page: Bounce, Resample, → Song…) · Save sound….
- **The read-outs**: a **meter window** at the strip's end (`#analysis`: a
  well, each a value over its unit).
- **The layers**: under the sound, or **beside it from a 1500 px strip**
  (a container query on `.sound-strip`, `strip`: the sound list open or
  folded decides it as much as the window — a window media query at
  1600 would squeeze the sound to ~700 px with the list open). The
  sound keeps ~950 px there (the rail in two lines), the layers 560+.

A hairline stands between two groups (two cells) on a line, never at a
line's start or end: each rule sits half a gap outside its group and the
row clips (`overflow-x: clip`, a 4 px clip margin for the focus ring).
Laid out by the workspace, the form is a flex box of the same flow
(style.css 38). Measured (comfy, list open / folded, strip height px,
ragged rows → this layout): 1280 253 / 223 → 244 / 231; 1600 201 / 171 → 231 / 139;
1920 171 / 141 → 139 / 126; 2560 141 / 111 → 126 / 110; dense 1280 232 /
198 → 217 / 199, 1600 195 / 161 → 199 / 129, 1920 161 / 131 → 112 / 111,
2560 97 / 97 → 93 / 93. The taller cases are a stacked strip whose rail
fits on one line but for the read-outs, which take a line of their own at
the rail's end (comfy 1360 px +30, 1280 folded +8; dense 1310 +4).

### The play bar and its deck

**What plays the sound is at the keys** (the page used to hold the phrase
in the strip, a looper above the panels and a fold of play tools under
them). Two parts:

- **The play bar** (`fragments/play_bar.html`, region `play-bar`, in the
  keyboard dock's head; empty on every page but Synths): the deck's tabs,
  Two hands, Phrase (or Hear, on a song track's sound), Beat ▾ and its
  kit. It is a form of its own, `#play-bar`, outside `#view`: the patch
  form `hx-include`s it, and a view swap brings it out of band, as it does
  the dock's key. A script that wants the phrase reads `#play-bar`, never
  ▶'s own form (transport.js `playsOf`).
- **The play deck** (`#play-deck` in `views/editor.html`,
  `static/playdeck.js`): the looper, the XY pad, the Perform FX and the
  bass check, **one at a time over the keys, or none**. Which is open is
  `<html data-play>`, kept per browser (`synthlab.playdeck`; in the Song
  page's frame, which has no looper, `synthlab.playdeck.frame`). A pane put
  away goes on working — the looper's loops play round and Space still
  records — so its tab carries a lamp, and a recording begun with the deck
  shut opens it. The panes are not modules of the workspace.

On a narrower dock the tabs are icons alone (the open one keeps its name),
then the visualisers give the head up.

### The bench tiles the window

On a desktop window (> 900 px) Synths, Bass and Voice are one raised
surface cut by 1 px seams: no outer margin, no cards
(`style.css` section 17; selectors are `#view[data-view=…]` so the layout
holds in both densities, `dense.css` D17 only tightens sizes).
`tests/browser/test_bench.py` measures it: under 5 % bare `--bg` at 1440,
1920 and 2560, both themes. A wider window shows more modules, never
wider margins:

| width | Synths |
|---|---|
| 901+ | to 1200 px, the panels flow down balanced columns (`#patch`, CSS columns; the `.pcol` wrappers are `display: contents`) |
| 1200+ | the panels stand in **three `.pcol` columns** (to 1600, a grid: Source, Character \| Filter, Vowel \| Amp envelope, Mod matrix with Motion and Modulators under them), so Source, Filter and Amp head the first screen of a laptop window — the balanced columns put Filter under Source, below the fold, and headed the second with Vowel |
| 1600+ | **four `.pcol` columns**, set in `views/editor.html`'s `layout`: Source, Character \| Filter, Vowel \| Amp envelope, Mod matrix \| Motion, Modulators (a group `layout` does not name joins the last); three from 1600 to 2040 while the Assistant is open |
| 2200+ | the same four, each pane taller (the filter and envelope drawings grow, the folded sections open); two empty FX racks share the line half and half, one empty rack gives the other its room |

- **A row is a slider or a knob cell** (`fragments/param_row.html`,
  `dials`): the parameters that come in runs (an oscillator's level /
  octave / detune, the mixer, Character, each modulator's rate / depth /
  delay, a route's amount) are `.param-knob` cells, five to a line; the
  filter, the envelopes and the vowel stay sliders. Same
  `input[type=range]` either way. A group's heading (`SUBHEADS`) stands
  before its first row as `h4#sub-<name>` (the generated shape rule hides
  it with its rows); an OOB row never carries one.
- **Idle controls** (`paramui.idle`): a control the engine
  cannot hear under the patch's other settings — the breeder's own
  `params.live`, never a second copy — is drawn faint (`data-idle`) with
  why after its hint (`IDLE_WHY`: "needs 2 or more unison voices",
  "vibrato depth is 0"…); glide on a phrase with no slides (only `riff`
  has them: the loop glides into a slide, the keys note to note). The
  page draws it; after an edit `do_render` names the idle rows in its
  `patch-idle` trigger and audio.js moves the marks. Still usable.
  (Measured: unison detune and spread change nothing with one voice and
  glide nothing on hold / arp / stab.)
  **Idle because of a type picked is not drawn at all**
  (`paramui.HIDDEN_BY_TYPE`, one rule in style.css): no filter, no cutoff;
  a shape that cannot bend, no warp; noise, no octave or detune. The menu
  that brings a row back always stays, and a control idle because an amount
  is 0 is only faint — its amount is beside it. A rack does the same
  (`fxrack.unread`): a synced unit shows no rate or time of its own, an
  insert set to none no amount, a chromatic autotune no key.
- **The mod matrix is its own module** (`#panel-mod-matrix`: Motion's
  `modN_*` fields — 60 for its twelve slots, `paramui.ROUTE_FIELDS`,
  the Jinja global `route_fields` — same form). Its `#patchbay` is a *view* of the
  `.route` rows — source jacks, target jacks, one lead a route drawn
  by `static/bench.js` into `.pb-cables` (redrawn on a field's `input` /
  `change`, after a swap and on resize; never per frame). A drag from
  jack to jack sets the same fields (the first free slot of twelve, its
  switch put on); each row is lamp, **switch** (`modN_on`: on / off pills
  — off bypasses the route and keeps it: its lamp goes out, its controls
  stand back and its lead is drawn faint), source, target, amount, the
  **curve** on its source (`modN_curve`, a knob -1..1: up rises early,
  down late, `synth.route_curve`), ± (invert) and ✕ (source off).
  `aria-hidden`: the rows are the controls. **Twelve slots, dense**: routes 1-4 always stand
  (the ones the breeder and the mixes write); 5-12 (`data-extra`) stand
  only while they route, or once **+ route** opens the next (bench.js:
  `data-open`, kept until the next swap). Twelve source jacks; a target
  jack whose module can't be heard is hidden unless a lead is in it
  (editor.html's generated rules: filter 2's while it is off, cross FM
  with osc 2 off, sync pitch with sync off, the wavetable position / fm
  index / fm4 levels without their shape), so a plain saw's bay stays
  short; bench.js marks every plugged jack before it measures
  one. The other sources' leads: LFOs 2 / 3 amber as LFO 1, envelopes 3 / 4
  pale amber, the wheels the signal colour, key and random grey.
- **Filter 2** (`editor.html`, a `.f2-block` well under the
  filter envelope): its route as pills (off / serial / parallel — an id'd
  radio group, so the deck, MIDI learn and the menu step it), its type a
  select of the thirteen, cutoff / resonance / key track / env amount as
  knobs; the rows hide while it is off. Filter 1's type is a select
  too (thirteen types read as "Ladder 24", "Low 12", "Comb +"…,
  `paramui.FILTER_LABELS`). The filter drawing
  (`soundmeta.filter_response_svg`, region `filter-viz`, whose watch
  reads filter 2 while it plays) draws every type and filter 2 —
  serial the product, parallel the mean — at 160 points (a comb's
  teeth); the chain bar says "Low 12 · 500 Hz → High 12 · 900 Hz" (‖ for
  parallel).
- **The Modulators panel** (`paramui` group "Modulators", the
  last column under Motion): envelopes 3 and 4 (five knobs each: attack,
  decay, sustain, release — log knobs, 1 ms to 8 s — curve) and LFOs 2
  to 6 (rate and phase knobs, shape and sync selects, retrig / free
  pills). **A synced envelope stage**: the filter envelope's and
  envelopes 3 / 4's attack, decay and release rows each end in a small
  select (`<time>_sync`, `paramui.ENV_SYNC_FIELDS`, drawn by
  param_row.html in the time's own row — no row of its own, so a macro's
  OOB row carries it): "♩ off" plays the time; a division plays that many
  beats at the tempo and the time stands back. LFOs 4-6 rest folded to their headings while no route that
  plays reads them (their rows idle: `paramui._IDLE_HAND`), so the panel
  is as long as it was until one is used; fifteen source jacks in the
  bay. **A drawn LFO** (LFO 1 in Motion, 2 and 3 here):
  `fragments/lfo_draw.html` under the shape row, shown while the shape is
  "drawn" — a well with the cycle drawn (`oscfaces.draw_face`: the
  polyline the engine reads and a handle a point) over a hidden
  `<lfo>_draw` field the form posts (`forms.DRAWN`, cleaned by
  `core.clean_draw`). panelfaces.js edits it: press adds a point (or takes
  the one under the pointer) and drags it, double-click removes one, six
  starting shapes (triangle, ramps, steps, gate, swell) start over; each
  write is one `input`, so one post and one undo step. The mod wheel and
  aftertouch are two knobs under Motion's "Wheels" heading.
  **Mod mixes** (`studio/modmixes.py`, `POST /fragment/mod/mix`): the
  matrix in one move — the four routes and the assignable LFO (shape,
  sync, rate) — as one undo step whose toast says what it routed. The
  legend's **⚄ mix** draws a random one (`random_mix`: two to four routes
  from `POOL`, pairs that move a sound musically, no target twice, an LFO
  to match); its ⋯ holds the named `MIXES` (Wobble, Pluck sweep,
  Breathing, Velocity bite, PWM shimmer, Siren, Gate stutter, Analog
  drift, Vibrato swell, Growl — each `title` says what you will hear),
  ⚄ Random mix and ✕ Unplug all. A mix names every slot (one it does not
  use is unplugged), so mixes never stack. A ⋯ row closes its menu
  (audio.js; the body morph would keep it open).
- **Cables**: layer -> FX / master down the layer strip's right edge (one
  server-drawn `<svg preserveAspectRatio="none">` over the rows: a row is
  10 units whatever its height; `.off` = ▶ does not hear it); unit to
  unit across each FX scope (`fx_rack.html`: a pedalboard of `.fx-unit`
  modules whose parameters are `.knob`s with `data-default` — a choice,
  `FX_UNITS[kind]["choices"]` (the drive's mode), is a `<select>` in a
  `.fx-param.fx-choice` posting its index; each module's **★** opens its
  presets (`fxrack.FX_PRESETS`: a few named settings a kind — Reverb's
  Room / Hall / Cathedral / Ambient wash, Delay's Slapback / Eighth /
  Dotted eighth / Dub… — `unit_preset` is just the preset's parameters,
  `{}` for ↺ Defaults, and the recall's `clean_chain` fills every other
  one with its default) and ↺ Defaults, one set post (`name=recall`,
  `fxrack.edit_chain`); each row is a
  `data-menu`, so the module's right click lists them too; the leads between modules are
  drawn by `static/fxcables.js` from where the modules are laid out — a
  sleeve, a core and a sheen, a plug each end, a socket each side, beside
  or round and along the gap to the row below; the inline `lead()` keeps
  the room and is hidden once wired, `tests/browser/test_fx_cables.py`). Only the
  chain bar's leads glow with the level; these are static.
- **A unit's screen** (`.fx-screen`, first among its knobs): a picture of
  what it does at its settings (`studio/fxart.py` `picture(kind, params)`:
  one SVG path drawn by the server — a filter's or EQ's response, a
  drive's curve, a compressor's law, a room's decay, a delay's echoes; a
  kind without one shows none) over ◂ the preset it stands on ▸
  (`fxrack.preset_now`: its name, and the ones either side, the same
  recall post as ★). A new unit draws a picture if one says something.
- **One rack everywhere**: every FX rack's units are drawn
  by one macro, `templates/fragments/fx_units.html` `units(rows, r)` —
  the jacks and leads, each unit's header (label, ★ presets, ↺ Defaults,
  ‹ › ✕), its knobs, choice menus, pattern field and step editor (16 /
  32, a gate's rhythms) — from `fxrack.rack_rows`, and every rack's edit
  is `fxrack.edit_chain` (`_set_unit`: a parameter, the pattern, a step,
  the length, a rhythm, a recall). Three racks use it: this page's (and
  Drums', Mix's, Voice's: `fx_rack.html`, a route an op in
  `routes/fx.py`, the scope in `hx-vals`), a Song audio track's (the
  drawer, `POST /song/track/{id}/fx`) and the vocal booth's (`POST
  /voice/booth/fx`). The macro's `r` names a rack's url (one taking `op`,
  or one an op), its `hx-vals`, the swap of a value's post and of a move
  / remove, the popovers' id part, the commands' title and group, the
  out jack's label, and whether ‹ › are disabled at the ends (not here:
  the button pressed at an end keeps its `autofocus`). So fxcables.js
  wires all three. **A unit's power key** (the lamp before its name;
  `fx_units.html` `.fx-power`): off, the signal passes the unit by — it
  keeps its place, its settings and its lane. One set post (`name=on`,
  `value` 0 | 1, `fxrack._set_unit`; a press, so its own undo step) on
  every rack. Stored as `"off": true` on the unit and **only while it is
  off** (`clean_chain`), so a chain with every unit on is saved and keyed
  as it always was; the keys hash the clean chain, so a press is a new
  key. What runs is `fxrack.active(units)`: `build_chain`, `fxauto`, a
  return's `_wet`, the live keys' `fxlive.live_chain` (a bypassed offline
  unit no longer blocks the worklet) and the chain bar's line.
- **The deeper classics** (`FX_UNITS[kind]["added"]`): controls a
  unit gained after chains were stored — the reverb's `predelay` and
  `damping` (`effects.impulse_response`'s; the live IR URL names them
  when moved, `GET /fx/ir.wav` `damping` / `predelay`), the chorus's
  `voices` (1-6), `delay` (ms: the engine's `base`), `ensemble` (a fast 6.3 Hz
  vibrato on every voice, `effects.ENSEMBLE_HZ` / `ENSEMBLE_MS`: the
  string machine's shimmer; 0 is the plain chorus sample for sample) and
  `sync`, the phaser's `stages` (2-12) and `sync`, the flanger's `delay`
  and `sync`, the delay's `damping` (its echoes' tone). **An added
  control at its default is left out of the clean chain** (`clean_chain`,
  as `off` and `band`), so every stored chain, key and render is what it
  was: no `RENDER_REV`. `fxrack.unit_params(u)` fills them back in — what
  `resolve_unit`, the rack (`rack_rows`) and a mixer return read. A
  `sync` is `LFO_SYNC` (off: the rate in Hz), resolved from the tempo by
  `resolve_unit`; `FX_UNITS[kind]["whole"]` (voices, stages) steps the
  knob by one and stores it rounded. The live twins (fx-worklet.js) read
  the same numbers (parity cases `phaser_12`, `chorus_ensemble`…, <= 1e-6
  of peak). Breeding draws nothing for them (no `_FX_RANGES` entry) and the
  agent's catalogue leaves them out (`agent.tools.fx_catalogue`): it sets
  the unit, the rack its depth. Presets: Ensemble, Six voices, 12-stage
  sweep, Short comb, Dark echo, Dark hall, Slap room.
- **Undo of a rack edit**: every add / chain / move /
  remove / set on a session rack (`routes/fx.py`: the layer, master and
  drum-bus chains) is a step of the patch ring (`state.push_fx_undo`: the
  scope's chain before the edit, in place of a patch), so "Undo the last
  tweak" (Ctrl+Z here, the reset menu's ↩ on every page that has one)
  takes it back as it takes back a knob of the sound. A knob's drag is
  one step (posts with one key inside `UNDO_COALESCE_S`); a press (a
  preset, a step, the length, a rhythm, the power key, a band: `fxrack.RACK_PRESSES`) is a step
  of its own, and a patch tweak never joins an FX step. The ring is the
  edited slot's, so a master or drum-bus step pushed on layer 1 is undone
  from layer 1; a step is skipped outside the track edit it was taken in
  (`song_edit_track`: a drum track's kit edit swaps the drum bus without
  swapping the ring). A master chain's edit is a step of the song's ring
  as well, and is moved only while the chain is what that edit left
  (`song.md`, "Undo and redo": "The master effects"). **Not covered**:
  Ctrl+Z on Loops and on Drums is the pattern undo
  (the reset menu's ↩ takes a rack edit back); the vocal booth's rack
  has no undo (`voice_lab.json`, outside every ring). A Song audio
  track's rack is undoable too, one song edit each (`song.md`).
- **The modules' frame, measured** (style.css 17.3; comfy, 2560): every
  module's head is one strip — `--h-s` high, the caps lettering at
  `--track-caps`, `--s1` under it — at the same offset from its module's
  top: a seam is the **foot** of the module over it (`border-bottom`, as
  a panel's), never the top of the one under. The XY pad's name and ⊕
  are its head's strip; its well is the wells' radius (the pad stays
  a 320 px square, centred: as wide as a 400 px column it pushed the sub
  spectrum under the keys).
- **The pedalboard's spacing**: one gap (`--fx-gap`, 22 px) between two
  units, beside or below. The in jack stands in the rack's left gutter
  (`--fx-gutter`), so every row starts on one left edge; the out jack and
  its lead are one gap wide and end the last unit's row. In the six-
  column layout the units stand two a row, each half the rack (a unit's
  ‹ › show under the hand there; its right click lists them always), and
  an empty rack is one line: its head and "＋ Reverb".
- **Unassigned macros are one line**: while no macro has a target the
  rack is four "Macro n ＋" keys (each opens its assign form), not four
  dead dials; the first target brings the dials back (CSS, `:has`).
- **A section at rest folds to its heading** (bench.js 4): a run of rows
  under an `h4.subhead` — or a panel's rows down to its first one, so the
  whole Vowel panel — rests when every visible row is idle
  (`data-idle`) or a dial at 0: Tremolo at depth 0, an LFO nothing
  routes, the Mixer with nothing mixed in. It is drawn as its heading (▸;
  a button: click, Enter, Space) and its rows are `[data-rested]`. One
  opened, or one whose control was moved, stays open for the page's
  life: nothing folds under the hand. In a big window a column's spare
  height opens them (`frontend.md`, "One screen"). No state — the patch says what
  rests; the controls stay in the DOM (the deck, MIDI learn and the form
  post them as before).
- **No per-layer meter**: the loop is one mixed buffer and the live
  voice's `load` reports are CPU, not level — a meter per layer needs an
  analyser per layer. Not built.
- `bench.js` also: the `.player`.
  (A read-out you can type into is every view's — tweaktype.js — and
  the context menus are menu.js's: a layer, an FX unit, a route, a sound
  and a slice declare `data-ctx` and their buttons `data-menu`.)

## Bench views all render the phrase

**Bench views all render the phrase** (`views.BENCH_VIEWS` =
editor/library/breed/map/bass): they judge a *sound*, so they hear it
against a constant. Perform and Drums ARE the arrangement and keep it.
Rendering `s.arrangement` synth-only on a browsing view would be silence
whenever the Perform grid holds no synth notes — ▶ on a Library sound
would play it and Use would give nothing. Bass Lab's `bass`
view moves the phrase to its quick key's root (`state.bass_root`) inside
`render_inputs`, so its ▶, the quick key's preview and its panels agree.

**The sound bar's identity row never reflows** (A/B's Morph, the → Song
note and the beat picker must not push ✦ Agent and Save sound… onto a
second row): the morph keeps its slot while there is
nothing to morph toward (`.morph-slot`), → Song answers in a popover
under its button (`to_song_note.html` in `.to-song-note.pop`, opened by
audio.js when the answer lands; Perform's → Song the same), and Sounds,
✦ Agent and Save sound… are one `.sb-end` group, last in the row's
second half ("The sound strip's layout" above).
**⏺ Bounce says where it went**: a done toast, "Bounced “x” (1 bar,
1.9 s) to Clips." (`kept_as`'s `said`), named in the name popover
(`frontend.md`, "The stack"), the sound's name its default. **⤷ Resample
loop says what it replaced**: it stays a replace of the edited layer's
sound (a sampler of the Perform loop layered under the sound it was
taken from plays the loop at every note of the phrase), and its done
toast names the layer, what it took and its length, Source's chop and
the way back ("Ctrl+Z gives “Acid Alley” back"). **Resample ↻ bakes
the layer's rack and empties it**, one undo step giving back both
(`sampler-and-clips.md`, "Sampler instrument"). **"edited" follows
undo across a load**: a patch undo step keeps the "sound" baseline of
its moment (`state/history.py` `_SOUND_BASE`), and Ctrl+Z that lands on
exactly that baseline's patch restores it — save, Resample, Ctrl+Z is
the saved sound, not "edited" (a later save stays the baseline for any
other step). **A drag is one step, another control is another**:
a `/fragment/patch` post's step remembers the fields it
moved (`_MOVED`), and only a post moving the same ones joins it inside
`UNDO_COALESCE_S` — otherwise an unplug 0.4 s after a patch-bay drag
would fold into the drag's step (whose patch is already the unplugged
one), and Ctrl+Z would move nothing; a post that moves no field of the patch (the sound
bar's tempo) is no step at all. The other pushes (macros, the XY pad,
the panels) coalesce by time alone. **The mod matrix's amounts read in percent**, as the patch
bay's cables print them (`param_row.html`: `data-pct`), the source
column as wide as "Filter envelope"; ⚄ mix's toast says the routes in
the matrix's words ("LFO 1 → Noise level +29%", `modmixes.random_mix`).

## A/B compare

**A/B compare** (`routes/patch.py` `ab`, `fragments/ab_slots.html`):
the live patch is one slot (`state.ab_live`, session-only) or neither.
Only that slot is lit (`aria-pressed`); holding a sound is the ● dot,
never the lit look — lighting every filled slot made A and B both look
on. A filled slot: the edits go into the live one, then it plays. An
empty slot branches (stores the sound as it is; the live slot keeps its
own). ⇄ goes to the other slot; any load clears `ab_live`.

**The crossfader** (`POST /fragment/ab/fade`, crossfade.js,
`params.crossfade`): with both slots filled, the live sound is the one at
`ab_x` between them (`ab_live` "mix"). At an end it is that slot, every
field; between, numbers glide (log ones geometrically) and shapes, filter
types and the sample are the nearer end's. Held notes follow the drag
(`piano.mod`); the server is asked as it crosses the middle (`hold`) and
when it is let go. An edit is never dropped: made in a slot it is saved
into it first; made between, the fade runs on from it. A drag is one undo
step however slow (`ab_held`, `push_undo_step(joins=)`).

## The Evolve pad

**⚄ Evolve** opens `#evolve-pad` (`fragments/evolve_pad.html`,
evolvepad.js, `POST /fragment/evolve/{open,new,corner,move}`): the live
sound in the centre, another in each corner — a mutation at the breed
wildness, keeping locked panels, or slot A, slot B, the other hand's
sound. The puck's place is the sound: `params.pad_weights` and
`params.blend`, which evolvepad.js repeats line for line
(`tests/studio/test_evolve_pad.py`) to move the held notes during a drag;
shapes and filter types are the heaviest sound's. A drag is one undo step
(`more` marks its later posts). An edit, a load or an undo makes the sound
there the new centre and keeps the corners; a sound of another name draws
new ones. `state.evolve` is runtime only.

## Two hands

**Two hands** (`state/hands.py`, hands.js, `fragments/hands.html`,
`POST /fragment/hands`, `tests/studio/test_hands.py`,
`tests/browser/test_hands.py`): two whole sounds under one keyboard, each
with its own four layers, FX, master chain, macros and variants. Hand 0 is
**the working loop's sound**; hand 1 sounds beside it in the working loop, in songs and in
exports, on its own notes. The lit one is what Synths edits: the two trade places in the live
stack (`edit_hand`), so every panel, load and drag works on either with
nothing knowing about hands. The first press copies the sound, without its
notes; ✕ goes back to one and keeps the second.

- **Everywhere but Synths and Loops the working loop's stack is home**:
  `routing._hand_before` brings it back on another view, and lends it for one request to a path
  that works on the working loop itself (`_LOOPS_OWN`). A save writes it home too
  (`state.md`, "The second hand").
- **Which key is whose** (hands.js `other`, asked once a note): a typed key
  by its half of the keyboard, an on-screen or MIDI key by the split point
  (the typing rows' panel, C4 at first). ⇄ trades the halves, with what
  each plays and its octave. A half on the drums, chords or any other
  surface plays that (`keys-and-midi.md`, "Order and halves").
- **Both hands are live** (`live-voice.md`, "The other hand's layers"): a
  sound with a live version plays it on either hand, and a note held
  through a switch goes on. The pitch wheel, mod wheel and aftertouch
  reach both; the pedal's resonance follows the edited hand alone.
- **In the working loop** (`service/loop.py` `_both_hands`): the other hand's
  layers with notes of their own render beside the edited ones, each with
  its layer's FX and its own master chain; a solo counts across both hands.
  The working loop's master chain works on the whole mix, the second hand and the
  drums in it. **A session whose second hand has no notes renders under the
  keys it always had.** The Loops page shows the two hands in its head:
  the lit one is whose notes, layers and launcher the page shows; the beat is
  shared.
- **In a song**, → Song puts both hands' layers in the section, a track each
  (`state/song.py` `_loop_lanes`), and "Open in Perform" gives each its own
  back.
- **A take with both hands is two loops** (keyrec.js `oneHand`: `notes` and
  `notes2`; `loops.pair_up`), one a hand, over one recording: Edit opens
  both, → Song puts both in one section. When one hand alone played it is
  one loop, of that hand's sound. Recorded into a launcher slot, each goes
  to its own hand's (`loop-and-perform.md`, "Rec into a slot").
- **Undo is one ring** for both hands' notes, each step tagged with its
  hand; the other hand's step is refused in words until you switch to it.
- **A scene launches both** (`state/slots.py` `scene_hands`): the edited
  hand's cells of the row, the other's and the beat, on one grid, one undo
  step; the scene's button says what the other hand holds (◧ / ◨ and how
  many loops). An idea keeps both (`loop-and-perform.md`, "Ideas").
- Rows → sounds waits while two hands are on.

## vs beat

**vs beat** (`state.vs_beat`, sound-bar checkbox): bench views render
the reference phrase over the current drum lanes —
`phrase_arrangement(..., keep_drums=True)` + `_view_parts` appending
`"drums"`; ▶/Use agreement holds because both go through the same path.
The phrase is one bar, so over the beat the mix loops the beat's bars
(`loop_bars`: lcm(1, drum_bars)): ▶'s cue says so — "the phrase · Riff ·
2 bars + the beat" (transport.js `playsOf` reads the checkbox's
`data-bars`, never "1 bar" over a 2-bar loop).

### Beat ▾: pick the beat, play over it

**The beat is the working loop's beat.** Synths picks which beat loop to play
so the synths can be played over the top. There is no second beat for Synths: **Beat ▾** (`beatpick.py`, a
`.tcluster` beside the phrase in `play_bar.html`) sets the working
loop's drums layer — the one Perform's rack and the Drums page show, and
its `title` says so. Its choices, each the move another page already
makes, through the same state methods:

| choice | does | the same as |
|---|---|---|
| a variation (A–D, those with hits) | `beat_variation(letter)` | `POST /fragment/drums/var` |
| a bank slot | `bank_load(slot)` | `POST /fragment/drums/bank/load/{slot}` |
| a new beat (every `beatgen.STYLES`, grouped "new: house & techno"… by `beatgen.STYLE_FAMILIES`, each by `style_name`: "Filter house break"; Drums' style select the same) | `beatpick.roll_style` (cells + `dress` + the style's swing) | Drums' Randomise (`POST /fragment/drums/randomise` calls it) |
| none | "over the beat" off; the beat stays | the checkbox |

and a **kit** select beside it: `StudioState.apply_kit(keep_pattern=True)` —
as Drums' "Swap kit, keep beat" and kit menu (`POST /fragment/drums/kit`
`keep=pattern`).
Any pick but none turns "over the beat" on.

- **Each select posts itself** (`POST /fragment/beat/pick`,
  `routes/patch.py`, over `beatpick.apply` / `apply_kit`) with
  `hx-trigger="input consume"`: the select's own handler stops its
  `input` before it reaches the sound bar's form, whose post (and its
  `vs_beat`) would otherwise fire too and undo the pick; `hx-vals` blanks
  the other select, so a post carries one pick. Each select's first
  option is `""` — the beat as it is ("Filter House · B · 2 bars"; the
  kit, else "kit"), a post of it moves nothing — and the bar comes back
  by its region's watch (`beatpick.watch`) with `""` chosen again.
  `/fragment/arrangement` reads no pick.
- **A "new:" value carries its seed** (`style:<name>:<seed>`, drawn from
  `beat_seed` when the menu is drawn): the bar's form queues its posts, and
  a pick posted twice writes the same beat; the same state draws the same
  menu (the sound bar's watch holds `beatpick.watch`).
- A pick is one pattern undo step (`@pattern_edit`: Ctrl+Z on Perform /
  Drums; a kit's holds the kit, `apply_kit`); a beat too long for the tempo is refused before it is stored
  (`loop_refusal`) and nothing changes.
- **▶ beat** (`#play-beat`, `data-player="beat"`): the beat alone, looped
  at the working loop's tempo, to play the keys over just the drums. `GET
  /beat.wav` renders the Drums view's ▶ (`svc.render("drums")`: the drum
  layer, its kit, the drum bus and master FX, over its own bars) and
  redirects to its `/preview/{key}.wav`. The sound bar draws that key on
  `#play-beat` (`data-beat-key`, `svc.beat_key()`: a key, no render — the
  bar's watch holds it), and audio.js (a second looped player beside the
  loop) asks `/beat.wav` again only when the key or the page's tempo
  moved (a bpm typed into the bar is a post that never redraws it): a
  beat picked while it plays swaps in on its own wrap, and a sound edit
  asks nothing (fetching `/beat.wav` on every `preview-ready` would cost a
  locked key hash each). It claims `"beat"` on
  the transport (kind "Beat", label "the beat · Filter House · 2 bars",
  `beatpick.label`): ▶ stops it and it stops ▶. Its cue is the
  `output[data-cue-for="play-beat"]` beside it.
- **beat only** (the beat and no phrase): the Phrase pills' last, `audition.NO_PHRASE` (`"none"`,
  in `audition.CHOICES` and the schema's `audition` choice, not in
  `PHRASES`). Under it `render_inputs("editor")` — no `patch`,
  `arrangement` or `parts`, not a song track's edit — returns
  `render_inputs("drums")`: Synths' ▶ and Space play ▶ beat's very render
  (one cache entry), the cue is `beatpick.label` (transport.js `playsOf`
  reads `#play-beat`'s `data-plays`). Disabled while the working loop has no
  beat; a sound's audition and the other bench views fall back to
  `DEFAULT`; Beat ▾'s none (the phrase on its own) puts `DEFAULT` back.
- Not on a song track's edit (the Hear cluster replaces the phrase).

## Macros

**Macros** (`state.macros`, `/fragment/macro/{i}`): four knobs, each
driving up to three params — the XY pad generalised. Deliberately on
`StudioState`, not `Patch`: keeping them out of the genome leaves
breeding, serialization and every render path untouched. A move replies
with **OOB `param_row.html` fragments for the moved sliders only**;
swapping the body would rebuild ~2300 nodes per drag frame. A macro
targets `paramui.MACRO_PARAMS`: the continuous params less the
performance controls (`PERFORMANCE_PARAMS`, i.e. `pitch_bend` — the set
the XY pad refuses to write, `routes/macros.PERFORMANCE_AXES`). The menu
does not offer one, an assignment and the agent's `set_macro` drop it,
`apply_macro` skips it and the schema drops a saved one on load. The
four stand in one row where they fit, each knob beside its name.
`bend_range` is the sound's own setting and stays a target.

## The looper

**The looper** (`fragments/looper.html`, `static/looper.js`, its recorder
`static/looprec-worklet.js`, its audio in hand `static/looptake.js`; the
module `synths.looper`, a pane of the play deck): twelve slots, A-L, each a loop of
everything heard (or the keys alone), recorded on the loop's bar lines and played round
until stopped, at its own level — a whole song played live, layer on
layer. No route of its own but the set's (`POST /looper/song`, song.md,
"The looper's set") and no server state. **A page load starts clean**: no
slot, no set (what an earlier version kept as `synthlab.looper` is
dropped); each loop stays a take in the Loops list.
**It plays alone**: it never presses the page's ▶ (that played the Synths
working loop under the loops). With the player's ▶ playing it takes the
loop's bar lines; otherwise it runs its own silent clock at the page's
tempo, bar 1 where its first take or play starts, which the metronome
(click.js, `S.looperClock`) ticks.

- **Space** on the Synths page is always the looper's — never the
  phrase (its ▶ is a click; the status line says what Space does,
  `S.looper.idle`), the letters layout's Space tap too (letters.js asks
  `S.looper.space` before the transport): on the selected empty slot it
  records, the take starting on the next
  bar line (nothing playing: the looper's own clock); again, it stops on the
  bar line ahead — or on the one just gone, as heard, when the press is
  within an eighth of a bar past it (whole bars, never past
  `limits.MAX_LOOPER_SECONDS`, 240, or what fits
  `MAX_KEY_TAKE_UPLOAD_BYTES` at the device's rate) — and the selection moves to the next
  empty slot — Space, Space, Space builds layers. On a filled slot Space
  plays or stops it at the next bar line. A click selects a slot; the
  arrows move along the pads. Never from a field, a dialog, a grid or the
  keys (a focused button's Space is the looper's, as the transport took it);
  Shift+Space (or the rail's stop) stops every loop and the looper's
  clock, then goes on to the transport's stop-everything. looper.js loads
  before transport.js so its window listener runs first.
- **What it hears**: "All sound" (the default;
  `synthlab.looperSource`) is the master — the keys, the drums, the pads,
  a loop the player started — and "Keys only" what is played
  (audio.js `getPlayed`), as ⏺ Rec does; both through the Perform FX held.
  Never the loops themselves: they play in after the master
  (`S.getMix()`, audio.js: master -> mix -> the volume -> the limiter), so no
  loop records itself; the metronome goes to the destination, never
  recorded. The master is at unity now — the volume is `out`, after it —
  so a take "with the beat" (keyrec.js) is no longer scaled by the
  monitor volume.
- **Its own recorder**: an AudioWorklet node holding the raw samples
  between two context frames — from the take's first bar line plus the
  output latency (cut as heard, as keyrec.js cuts a take) for its whole
  bars. MediaRecorder needs about half a second to stop and decode, which
  would leave a gap before the first repeat. Nothing large is allocated
  on the audio thread: the samples come over in chunks of 4096 frames from
  a pool made in the constructor, the main thread copies each into the
  take it keeps and gives the pair back (`tests/studio/test_looper_rec.py`).
- **The first repeat is seamless**: at the stop the samples in hand start
  as a one-shot on the end bar line (a line already gone — a stop just
  past it — starts now, as far into the loop as it has gone); when the
  last samples arrive the looping source takes over at the same place, so
  the two are the same samples where they meet.
- **Each loop is kept** as a keys take (`POST /take/keys`: its WAV, the
  notes heard over it from keyrec.js's ⟲ Capture pool —
  `S.keyCapture.notesIn` —, bpm, bars), so it is in the Loops list too,
  editable as any take. The set remembers the clip each loop became
  (`X-Clip-Name`) by the loop's key — "A", then "A2", "A3"… when the slot
  is cleared and recorded again — and each play in the log names the loop
  it started, so a cleared loop still plays in the set's past; a loop
  whose take is not kept (refused, or still on its way) is left out of
  "Keep set → Song".
- **Playback**: one looping `AudioBufferSourceNode` a slot through its
  own gain (the level knob, 0..1.5, 1 = as recorded, smoothed 7 ms) to the
  master. On the page's clock the transport stopping stops every loop; ▶
  again (or a slot played, or a take begun, while it stands) brings back
  the ones that were playing on its first bar line, from their start.
- **The set**: from the first take's first bar line, a log of each slot's
  play (the take's own first bar: its first pass is the take), stop and
  level, in the set's bars to 1/16 of a bar. While nothing plays its clock
  stands at the bar line ahead (no gap in the song). "Keep set → Song"
  posts it; "New set" clears the slots and the log (each take stays in
  the Loops list).

- **The strip and the rows**: Record (never over a loop: the selected slot,
  or the first empty one), "Keep what I just played", play / stop all,
  Length (until stopped, or 1-32 bars), Count-in, what it hears. A slot
  with a loop is a row — its wave (drawn as it records), level, play, +
  (overdub), mute, clear — and an empty one its letter, after the rows.
  "Change" and "Set" open one panel at a time under them. Change acts on
  `tgt()`: the selected loop, else the last one touched, since a take done
  has already moved Space's selection to the next empty slot.
- **Keep what I just played** (Alt+K): from the first note a second
  recorder writes the last two minutes round a ring (`loopTake.Ring`).
  `loopTake.phrase` picks the bars: back from the last note to two bars of
  silence, from its bar line while a clock runs, else from its first note;
  1, 2 or 4 bars, then whole fours; or the last Length bars. Notes already
  kept are not kept again with the next phrase.
- **Changing a loop**: Half and Double keep a new take of the result, and
  an overdub mixes into it; each keeps what was before for "Undo change".
  "Undo clear" brings the last cleared loop back. Mute leaves it going
  round. Tests: `tests/studio/test_looper_take.py`
  (the arrays, under node), `tests/browser/test_looper.py` (played).

**Playing a loop live** (`static/loopshape.js`, its twin
`studio/loopshape.py`; Change, "Play", and every row's wave): a slot's
`shape` `{a, b, dir, speed}` — the part played (0..1 of the loop), forwards,
backwards or there and back, at ½, 1 or 2 times the speed, the pitch going
with it as tape's does. The recording is never touched.

- **On its bar line, always**: a change while it sounds swaps the source
  for one of the new cycle over 12 ms (`swap`), its place counted from the
  slot's own bar line (`s.at`), not from where the ear was. A part that is
  not whole bars goes round against the others, on purpose.
- **`cycle` is one definition in two languages**, held together by
  `tests/studio/test_loop_shape.py`: twice the speed is low-passed before it
  is thinned and half is filled in by the same half-band taps; the last 6 ms
  of a part fade into what comes before its start, so a cut in a note does
  not click; there-and-back has no seam. A cycle is at most 240 s, a part at
  least 20 ms. The whole loop, forwards at 1 is the recording itself.
- **The gesture** (`[data-loop-area]`): an end or the middle dragged, a part
  drawn across a wave that plays whole; sixteenths of a bar, Alt off the
  grid, double-click all of it. The Change panel's ends are sliders (arrows a
  sixteenth of a bar, with Shift a quarter).
- Overdub, Half and Double work on the recording, so they ask for "As
  recorded" first. Duplicate and the boards keep the shape.
- The auto pan's and the pulse's sine start on a bar line (`sweep`), so the
  Song can draw the same one.

**Tape start and stop** (a slot's `tape`, bars: off, ½, 1, 2; Change,
"Play"; "For every loop" gives them all it, so ■ All winds the mix down):
from the bar line a stopped loop slows to a standstill over them and a
played one comes up from one, landing where it would have been had it
started at full speed — in time from there on. The slowing audio is a
one-shot beside the source (`loopShape.tape`, a cubic read, faint once it
hardly moves; its twin `loopshape.tape`). Played again while it runs down,
the loop comes in on the next bar line and cuts it; Shift+Space cuts
everything at once, as ever. A change of shape while it comes up goes to
full speed.

**Split into 4** (`static/loopsplit.js`; Change, "Play"): four parts of one
recording at once — the loop as it was, its first half backwards an octave
down, its second half an octave up, its second quarter there and back, all
coming round with the loop. **They are four slots** (three must be empty)
sharing a `group`, each a `voice` 1-4 (its colour, turned from the signal's
hue): level, mute, sound, scenes, the log and the Song's tracks are the
slots' own. Change, "Play" shows a track a part; what is under them works on
the one picked. Only the first keeps the notes, so MIDI has them once.
"Join" clears the other three.

**Scenes** (`static/loopscenes.js`, the line under the loops): a scene is
the whole mix (`S.looper.mix()`): what plays, solo, and each slot's level,
sound (mute included) and shape. One is current and what is changed belongs
to it, written down when another takes over; every loop stopped is a pause,
not a change. "+ Scene" starts as a copy of the current one. A press
launches it (`S.looper.launch`): loops, levels, sound and shapes all on the
next bar line, and into the log. Cleared slots leave every scene (Undo clear
puts them back); a saved board holds them, an older board's on/off scenes
still load. Tests: `tests/browser/test_looper_live.py`.

**The board** (`static/loopboard.js`) is what is done with the loops off the
clock: saved boards, saved patterns browsed into a slot, a loop's versions,
live notes (and freezing or varying them), the MIDI file. looper.js owns the
slots, the clock, the takes and the set. **Everything else is built on
`S.looper`** (the list is at the foot of looper.js): `fill(slot, data)` puts a
saved loop in a slot and `pack(slot)` is what it takes back, whole (both
hands' notes, shape, tape, group, history), so Undo clear, a saved board, a
copy and Undo change cannot each forget a field; `enter(slot, at, clock)`
brings a loop in where its live notes were; `draw(well, slot)` is a slot's
wave as its own row has it now. Tests: `tests/browser/test_genre_board.py`.

Not built: tempo
changes inside a set, the beat in a loop, the looper on another page,
MIDI control of the pads.

## Perform FX

**The Perform FX strip** (`fragments/pfx.html`, `static/pfx.js`, module
`synths.pfx`, a pane of the play deck;
`tests/studio/test_perform_fx_strip.py`): six hold pads on **the whole
output, after the volume**. audio.js's `insertFx(a, b)` puts the strip
between `out` and the limiter, so the looper's loops (which come in at
`out`) bend with everything else. **A take and a
looper loop hold it, as heard**: `S.recTap(src)` gives a recorder its bus
through a second set of the same effects, moved with the first (the strip
itself is after the volume, and the volume is never recorded). It is not in
an export, because it is a performance, as Perform's loop FX are
(`loop-and-perform.md`, "Performance FX").

- **LP / HP sweep**: a resonant filter (Q 6) swept over a bar (18 kHz →
  220 Hz, or 30 Hz → 3.5 kHz).
- **Echo throw**: a dotted-1/8 send (feedback 0.55, through a 3 kHz
  low-pass). The send closes on release and the tail rings on.
- **Reverb wash**: a send into a 3.5 s room (a hashed-noise impulse,
  never a random stream). The room joins the graph only while it sounds:
  it is disconnected 4 s after the release.
- **Stutter**: from the next 1/16 of the clock, that 1/16 round and
  round (a delay fed for one slice, then fed back at 1).
- **Tape stop**: the speed falls to zero in a straight line over a beat
  (held to 0.4-1.5 s), then silence. It is a delay whose time is
  t² / 2T (`pfxPlan.tapeCurve`).

LP, HP, stutter and tape each **replace** the dry signal, so pressing one
lets the last go. Echo and wash add to it. **Hold** a pad to play it.
**Shift+press** latches it, as does a click with no pointer (the
keyboard's Enter, or the palette: each pad's `data-cmd`); the next press
lets it go. A page without the strip lets everything go
(`htmx:after:swap`). No keyboard letters, because typing plays the keys
on this page.

**The clock** is the looper's own clock while it runs, else the song's
while it plays (`S.songBeat`: the beat last passed and the tempo there),
else the page loop's while ▶ plays, else none (the page's tempo, from now).

**In the Song page's Sound tab** the strip is in a frame, whose output is
its own: each hold is passed on to the page round it (`S.outer().pfx.hold`),
whose set bends the song. A frame that closes with a pad held lets it go.

Native nodes only (biquads, delays, a convolver), built on the first
press and kept: no worklet, no route, no state. `pfxPlan` is the pure
half (grid, echo time, tape time and curve, the sweeps), which the test
runs under node.

## Chord bar

The chord bar (`#chord-bar`) is the keyboard dock's Play tools — the
note, chord and harmonic pads, the chord chart and the code line — and a
region watching root + scale: a key change re-sends it (morphed; its open
pad blocks survive, the chord chart refetches for the new key). What a
key plays, the strum and the typing rows are the dock's toolbar, outside
it; the key itself is in the top status strip (the bar does not say
"chord mode · A1 minor").

## Chord mode and Bass check

Chord mode (`studio/chords.py`, `static/chords.js`): the Synths
keyboard's "each key plays" (`#kbd-plays`, the dock's Play segments: a note, or a voicing —
`keys-and-midi.md`, "The keyboard dock"); anything but a note is chord
mode, which builds the in-scale chord the key stands for
(`chordkeys.js` `place`: `keys-and-midi.md`, "The chord a key plays") and
plays it through the same `window.synthlab.piano` bridge — so QWERTY, pointer
and MIDI all inherit it. `chords.js` intercepts in **window capture**
(`stopImmediatePropagation`) so piano.js never sees the single note.
Chord pads (I–VII, keys 1–7) and the code line (`C4`, `Am7`, `vi`)
come from `chord_sets` in `page_context`; **note pads** (`note_pads`,
`chords.scale_notes`: every tone of the key over octaves 3–4) sit above
them and follow "each key plays" (harmonics never become chords). Bass Lab is folded into the
Synths page as the play deck's "Bass check" (route `/view/bass` kept: the
page is "Bass check" too, linked from it as "Low roots ▸"; it has
the bench's ▶ — Space plays the phrase at the root in force, the quick key
pressed (`aria-pressed`) — because its keys move a render, `"bass"`'s,
that Synths' ▶ and meters never play; the sub spectrum is THE signal
graphic, `svg.sig`, and says when the sub holds nothing to draw).
**Bass Lab's quick keys never touch the grid**: they set `state.bass_root`
(schema'd, persisted), which only `render_inputs("bass")` reads — the
bench render (full chain) with the phrase moved down to that root. The panels, phone audition and quick-key preview all
render it; `bass_panels.html`'s root carries its own `hx-get`/`hx-trigger`
so it keeps refreshing after the placeholder is swapped away. On Synths
the Bass check and the sub spectrum are two modules
(`synths.bass`: the mono and phone cards, Low roots ▸; `synths.sub`,
`#bass-sub`) in the one pane of the play deck: asked from
Synths, `/fragment/bass` draws the two cards and sends `#bass-sub` out of
band (fragments/bass_sub.html, the plot fragments/sub_plot.html). Macros
is a module of the page (`synths.macros`), and so are the two FX racks
(`fx.layer`, `fx.master`) — `frontend.md`, "Workspace: modules you can
move".
