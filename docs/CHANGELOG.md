# Changelog

## Unreleased

- **The keys arp starts evenly**: when the page was busy as you pressed, the
  first note came late by itself and the first gap was short, in what you heard
  and in what print kept. Every step is now the same length.
- **A whole stem can follow the song's tempo**: Follow tempo on its row
  stretches it at its own pitch, through sections with tempos of their own and
  through tempo ramps, with its drum hits kept sharp. One placed at another
  tempo follows from the start.
- **A whole stem goes through its track**: the track's effects, pan, sends and
  automation now reach it, without a break where a section repeats. A song that
  already had a pan, a send or effects on such a track will sound different:
  they were not heard on the stem before.
- **Undo on the Mix and Song pages covers the master effects**, and Ctrl+Z on
  the Mix page no longer takes back a sound tweak as well.
- **A strip's effects open over the strip on the Mix page**, for every track and
  return. While the song plays live, a synth's are heard as they change wherever
  the live voice can play its sound.
- **Sends can be automated**: throw a word or a hit into the reverb or delay, in
  the export, the stems and while the song plays live.
- **Effect names on the Mix page wrap** instead of being cut off; longer chains
  are counted, with the full list in the tooltip.
- **A saved loop can carry a beat under its notes**: keep the two together, hear,
  edit and launch them as one loop, and send them to the song as a drums track
  and a synth track. A beat made from a clip in the Clip hub is kept there too.
- **The jam launches sections with their own meter or tempo**, tempo ramps
  included. A whole scene changes the clock where it starts, a pad on another
  clock says why it waits, and what you write to the timeline keeps its time.
- **The note and drum grids show chance**: a note or hit that may rest is
  hatched, and those resting in the pass you hear are dimmed and dashed.
- **A project keeps all of its beat's variations**: B, C and D used to be lost
  when it was closed.
- **Opening a section in Perform says which tracks it leaves behind**.
- **An exported project takes the long stems its song plays**, with the
  recording they came from, so it opens whole on another computer. The file can
  be much larger for it.
- **Ring modulation with a sample on oscillator 2 no longer fails** when
  oscillator 1 is a plain waveform.
- **Edits on the Song page are quicker to come back**: an edit no longer resends
  the menus it did not change, about half of each answer.
- **The clip library's button counts clips and loops apart**, and "Drop for a
  new track" is no longer cut off.

- **One name for each thing on screen**: what you stack on the Loops page is a
  layer, a row of the song is a track, and a lane is only ever a row of values
  (velocity, chance, energy, automation). Audio placed in a section is an audio
  block wherever it came from; a take is only something you recorded. So
  "+ lane" on the Song page reads "+ track", "Lane inspector" reads "Layer
  inspector", and an audio track's Takes tab is Audio.
- **Keys played over the song keep its time**: synced effects and sounds
  follow the section that is playing, its tempo changes included, and a
  sidechain ducks on that section's kicks. A note held through a tempo change
  stays on the beat, and so do sounds whose keys are rendered ahead.
- **A sidechain on the keys follows kicks with a chance**: it used to duck
  on every kick that might play, even on a pass where it rested.
- **The Perform pads in the Song page's Sound tab bend the song**, not only
  what the tab itself plays.
- **No more red 404 lines** in the browser's console when a song first plays
  or a section is deleted while it plays.
- **The Assistant can redesign any sound in the song**: on the Song page, ask
  for a bass that is wider, grittier or slower to open and it works on that
  track's synth and effects as it does on Synths, in one undo step. It used to
  manage only darker, brighter, louder and quieter.
- **Ctrl+Z always takes back what the Assistant did**: a change to effects or
  layers alone used to leave no step, and the panel's Undo could wipe out an
  edit you had made since. The two are now the same undo.
- **Recordings land in time**: a take of the microphone on the song could sit
  70 ms late. Every recorder now starts on the same clock, and the count-in
  follows the song's meter.
- **Search finds the same things everywhere**: one rule for words in every
  search box.
- **Letter keys do one thing at a time**: a key that plays a note no longer
  sets off a shortcut as well.
- **Renaming a clip keeps every loop that plays it**, and deleting one says
  which loops and projects use it.
- **Each Gemini answer says what it used**, in tokens and money.
- **A loop with chance bounces as one loop**: Bounce, Resample and sending a
  beat to the song as audio made a recording four times as long as the loop.
- **A project opens with its own Voice page**: a project from before the Voice
  page was saved used to pick up whatever take was there, and a save then kept
  it. It opens empty now. An AI voice that arrives after you have opened
  another project is kept as a clip instead of landing in the wrong one, and
  renaming a clip the vocoder uses no longer breaks it.
- **Voice takes no longer pile up on disk**: one is kept when a project is
  saved, and takes no project or version uses are removed after a week.
- **Tempo changes inside a section reach everything synced**: a reverse delay
  turns on the beat, and a sound's own synced LFOs and envelopes keep time.
- **A delay's sync is a menu** of note lengths, where it was a knob from 0 to 5.
- **Kit and Mix line up**: the drum rows keep their height on a full HD
  screen with the crash row whole, and every strip's fader and knobs sit level.
- **The Assistant keeps to its page**: an answer that arrives after you have
  changed page no longer pulls you back, each request on the Song page undoes
  its own change even when you asked the same thing twice, and a suggestion
  leaves what you were typing alone. Its buttons are in reach in small windows,
  and it can be asked from a song track's Sound tab.
- **The Sound tab on the Song page has its XY pad, Effects and Bass check
  back**, and Check the song opens under its button.
- **Picking a sound on Synths is quicker**: the page stops for less than half
  as long, because the sound list and its menus are no longer sent and redrawn
  each time.
- **Editing a song while it renders is quicker**: your edit goes first and the
  background work waits, and with the clip drawer open an edit no longer sends
  every clip again.
- **A very short note always ends**: one let go of within a few milliseconds
  could be left on.
- **Everything you have saved drops onto the song**: sounds, beats, loops,
  transitions and recordings. Drop one on a lane it does not suit and it gets
  a lane it does, and the pointer says so first. The block shows the moment
  you let go, where a busy song used to show nothing for a few seconds.
- **Clips in the Song browser**: every transition and recording you have kept,
  and buttons that make a riser, a sweep, an impact or a drop in the song's
  tempo.
- **Record here**: right-click a lane in a section and record straight into
  it. The letters play notes for as long as the take runs.
- **Menus show what they do**: every list of choices has an icon and a short
  line for each one, in one calm dark style.
- **Synths is tidier**: what shapes the sound is on the page, and what plays
  it is at the keyboard — the phrase, the beat and two hands in its bar, and
  the looper, XY pad, effects and bass check as tabs that open over the keys
  and close again. Synths starts from the new default layout once: one you had
  arranged yourself is reset.
- **The Assistant**: one chat panel for Synths and Song, opened at the top
  right. Ask in your own words, see what changed, undo any single answer, and
  go back to earlier chats.
- **The Song page has one bar**: what you set once is under Song ▾, and Add,
  View and Export hold the rest. Track heads show their extra controls when
  you point at them, and the selection tools only while blocks are selected.
- **Twice as many sounds in view**: the sound lists on Synths and Song stand
  in two columns (three if you drag the panel wider), and the arrow keys move
  across as well as down. In the Song list Enter now plays the sound alone;
  → used to.
- **The playing line is on the notes**: a block on the Song timeline draws its
  notes over its own bars, where short blocks were up to a bar out. A pattern
  too long for its box has the line cross every step and scrolls along with
  it, and the looper and a block played alone follow what you hear.
- **A song is ready sooner after an edit**: several edits in a row no longer
  leave every earlier version of the song rendering behind the newest one, a
  song's notes are kept instead of made again for each section and each fader,
  and dragging a level or a pan answers several times faster. The first page
  after starting the studio comes up sooner too.
- **The typing keys climb**: A S D F G H J go up the chords of whatever key
  you are in. They used to play the chord nearest each key's own note, so in
  many keys one step right went down, or played the same chord twice.
- **Picking a key no longer makes strange sounds**: after you chose a key or
  scale from its menu, the letters you played also jumped the menu to other
  keys. The menu now gives the keyboard back.
- **The keys arp leaves no note on**: a note let go of just before its step
  used to start with nothing to end it. The strum had the same fault.
- **More chords and notes for the typing rows**: 6ths, add9, sus2, sus4,
  stacked fourths, borrowed chords, and the chords that lead into each
  (dominants, tritone subs, passing diminished); pentatonic, blues and bass
  notes. Six new setups: Harmony, Jazz, Cinematic, Fourths, Fourths in key
  and Chords + solo.
- **Chord shape**: play every chord in an inversion, spread out, drop 2,
  with a bass note, smoothly joined to the last one, or as a guitar grip. It
  is saved with a sound's keys.
- **Only the controls that do something**: no cutoff without a filter, no
  warp on a shape that cannot bend, no rate on an effect that follows the
  tempo, and the arp's panel shows what its mode reads and says what it does.
- **Resampling a layer no longer applies its curves twice**: a drawn bend or
  sweep is in the new sample, so it is cleared with the layer's effects, and
  one Ctrl+Z brings all of it back. Resampling the loop does the same.
- **A drum's chance rolls again every time round**, as a note's does: a hit
  or a row at 50 % used to rest in the same places on every repeat. The
  loop, a song section, its repeats and the MIDI file all vary the same way,
  and a sidechain ducks only under the kicks that play.
- **A project keeps its Voice page**: the take, its words and the page's
  settings are saved with a named project, its versions and the project zip,
  and come back when it is opened. A new project starts with the page empty.
- **Record into a section with its own meter, tempo or ramp**: the count-in
  and the metronome follow the section, and the notes land where you played
  them. Over a pattern written in another meter the take goes onto a copy.
- **Tempo-synced effects follow a section's tempo ramp**: the gate, the pump,
  synced wobbles and sweeps, beat repeats and tape stops stay on the beat as
  the song speeds up or slows down, and echoes keep the time of the tempo
  they were played at. They used to run at the section's opening tempo.
- **Space after clicking a button plays or stops**: with the song playing, a
  click on a mute and then Space used to press the mute again.
- **Both hands land in the launcher**: a two-hand take recorded into a slot
  plays both, each from its own hand's slot, in one undo step. A loop the
  other hand already had there is kept unless you chose replace.
- **Revert brings the meter back**: after a change of meter, Revert on the
  sequence or the pattern returned the notes but not the meter.
- **A loosely rolled chord is one chord** to an arp pattern that starts again
  on each note: keys up to a tenth of a second apart no longer restart it.
- **A delay or reverb rings to the end of a long loop** when its notes stop
  early, in the loop and in the song alike; it used to be cut a few seconds
  after the last note.
- **A note held over ten seconds into a song section follows its drawn
  curve**: at the point where a long section is split to render, the curve
  used to stand still for that note. Loops and songs render once more after
  this update.
- **Notes keep how they were played when their place changes**: changing the
  meter, growing a loop or cutting a song at a bar used to drop a note's
  timing, chance, locks or feel. A long note on a coarse grid is no longer
  chopped up on a finer one, and triplet timing lands where it was played.
- **A tempo that is not a whole number is kept**: a loop cut from a live
  take, or a song set to a stem's tempo, plays, clicks and records at its
  exact tempo. The page used to round it, so the metronome drifted, letting
  go of the volume knob changed the loop's tempo, and the song's name and
  key could no longer be edited. The dock's bpm now sets the song's tempo
  while you edit a song track.
- **The Mix page's ▶ and ⟳ loop stay lit while the song plays**: a mute, a
  pan or a send used to put them out.
- **An arrow key on a deck dial is one step** again, however fast you press.
- **A knob moved just as an undo lands is heard**: the cutoff could show the
  new value and sound like the old one.
- **⏺ resample records the Perform FX**, as its tooltip said.
- **Escape on the Song page undoes one thing at a time**: calling off a drag
  of an automation point, a take's end or a stacked take, or leaving a panel
  that fills the page, no longer closes the inspector as well.
- **Two-hand loops keep both hands** when you undo a clear or load a saved
  board in the looper.
- **A drag you think better of edits nothing**: Escape, or a second finger,
  calls off a drag on a song block's edge, the arp's notes, the free shaper,
  the loop cutter, the locks, the voice take and a drawn wavetable.
- **More to go back to**: adding the loop to the song, and putting the loop's
  kit on the song, keep a version like every other edit.
- **A saved sound remembers how you play it**: Room, strum, human, velocity,
  hold and what each key plays are saved with it and come back when you load
  it. “with the sound”, by the Room slider, turns that off.
- **The Synths page on one screen**: in a big window almost every sound now
  fits without scrolling. The sound list runs to the foot of the page, the
  macros are one row, the scope and spectrum are in the keyboard's head, and
  a column with room to spare opens its folded sections.
- **Rows → sounds plays the whole keyboard**: the typing rows run on from
  each other, low to high, each on its own layer's sound (every row used to
  start on the same note: the new order “level” still does). A row set to an
  empty layer plays the sound you are editing instead of nothing, and four
  rows of notes start low enough that the top one is not all squeaks.
- **Guitars**: 24 of them in the sounds list and on the Library's new guitar
  shelf — clean, jazz, surf, funk, wah, crunch, power chord, palm mute,
  fuzz, lead, slide, acoustic, twelve-string and two bass guitars — with
  three guitar amps to put on any sound.
- **A guitar that strums**: pick a guitar pattern in the note grid and its
  chords are played across six strings — campfire, folk, funk, reggae,
  fingerpicked, metal chug and more — as open, barre or power chords, in the
  loop, the song and the MIDI file. On the keys, a guitar shape turns any
  chord into one strum, and the keys arp's ⫽ mode strums the chord you hold.
- **A metal amp**: the Guitar amp effect takes a string from clean to high
  gain, with its own tone controls, three speakers and a second take on the
  other side. The power chord and palm mute guitars play through it, and
  Metal Rhythm (play softly for a palm mute, hard to let it ring) and Metal
  Lead are new.
- **Techno in six styles**: acid, dub techno, Detroit, minimal and hard
  techno join melodic, with 27 sounds, a kit each, seven beats and effect
  chains (Acid Box, Dub Echo, Kick Rumble, Warehouse Room).
- **Nine new genres**: rock, disco, deep house, amapiano, reggae, R&B,
  reggaeton, drill and afrobeats, each with its sounds, kit and beat; and
  nine solo instruments, saxophone and trumpet to violin and pan flute.
- **Start a song** in hard techno, acid, dub techno or rock.
- **Build a song from your loops**: the Song page has a shelf of every loop
  you have kept, with its waveform or notes, a name you can tell apart, a
  search and filters. Drag one onto the timeline, onto “+ lane” to stack it,
  or onto a section's head for a new section; ＋ lays it over the selected
  section. A recording with no notes goes in as audio, follows the song's
  tempo with its pitch kept, and goes round: pull its right edge for more
  or fewer turns.
- **Jam, rebuilt on the same loops**: big pads that show what they play,
  audio lanes included. Drop a loop on a pad, a new lane or a new scene
  while it plays and it comes in on the next bar. “Write to timeline” adds
  what you played after the song, or makes it the song.
- The Song page's top bar is shorter (recording's settings are under ▾), and
  the timeline uses the whole width until you open a block.
- **Record everything, then cut a loop out of it**: ⏺ 30s, beside Rec on the
  keyboard (Alt+E), records exactly what you hear for up to 30 seconds: the
  loop, both hands, pads, your voice and every effect. Then pull either end
  of the waveform back, hear it go round as you trim, and make it a loop.
  Nothing is stretched or played again: the loop is the recording.
- **A scene launches both hands**, and both hands play live: a note you hold
  carries on when you switch from one to the other.
- **Two hands, two sounds**: press Two hands on the Synths page and each half
  of the keyboard has its own sound, with its own layers and effects. ⇄
  trades sides, and either half can play drums, chords or any other choice
  instead. On-screen and MIDI keys change hands at a point you set. Both hands
  are in the loop, the song and the export: record them together and you get
  a loop for each, which open, edit and go to the song together.
- **Recordings hold everything you played, as you heard it**: ⏺ Rec now
  includes the Room, drum pads, the live vocal and the Perform effects; the
  looper includes the Perform effects too.
- **Reset everything** (⊞ Layout): the sound, the keys, the loop, every
  layout and every setting back to the start, with an undo. Your song and
  everything you saved are kept.
- The sounds list fills the space beside the keyboard, and the Stream Deck
  icon is centred in the rail.
- **Fade between A and B**: a wide fader moves the sound from one to the
  other while you hold a note.
- **The Evolve pad**: ⚄ Evolve opens a pad with your sound in the middle and
  four others in the corners. Drag to hear anything between them. One undo
  takes the drag back.
- **A tidier sound strip**: the sound's waveform beside its name, every way
  out under Send, and the key and tuning beside the keyboard they change.
- **Each half of the typing keyboard plays what you pick**: in the typing
  rows' panel (⚙), the left and the right half each have their own choice
  (drums, piano, notes, chords, any other surface, or nothing) and their own
  octave. The same choice sits on the same places on either side, so you can
  change one hand without moving the other, and ⇄ swaps them.
- **Silent after moving a live effect**: a sound or a live vocal with
  Harmonic Bands or RezSynth no longer silences the page when a setting
  moves, and the harmonizer takes a change while it holds a note.
- **The looper, made easier**: it sits right under the sound, one line until
  you record. **Keep what I just played** (Alt+K) turns the phrase you just
  played into a loop without having pressed Record. A loop can run up to
  four minutes, or stop itself after 1 to 32 bars. Each loop is a row with
  its waveform, level, play, overdub and mute. **Change** halves, doubles,
  copies, adds effects or edits notes, with an undo; **Set** holds scenes and
  saved boards. A cleared loop can be brought back.
- **The Synths page shows what plays**: envelopes 3 and 4, LFOs 2 and 3, the
  mod matrix, oscillator 2's controls and the warp amounts stay folded until
  the sound uses them; click a heading, or turn the part on, to open it.
- **Smoother**: the keyboard dock no longer holds the page up while it
  measures itself.
- **The finish**: by day, the chain bar, the layer strip, the read-outs and
  every small display are readable again; the Mix page's master fader and
  meters sit inside their well, beside the read-outs; the labels in the
  Loops and Kit rows are one size on one line; the Song page's energy
  numbers, chord repeats and block names stand clear of what is behind them.
- **Light that follows the note**: a played key sends light up into the
  panels above it, as bright as you struck it, rising and fading with the
  sound's own envelope; a drum pad flashes in its voice's own shape.
- **Hear edits**: while nothing plays, a step you place, a note you draw, a
  knob you let go and a sound you load each play once. The "hear edits"
  switch beside the keyboard's tempo turns it off.
- **Python 3.15**: the project now runs on Python 3.15 on both x86-64 and
  ARM64, with every dependency at its newest release (numpy 2.5, SciPy
  1.18, uvicorn 0.58, FastAPI and the rest). Recreate your environment:
  `uv self update`, then `uv venv --python cpython-3.15-windows-<arch>-none
  && uv sync --all-extras`. The Rust kernels need no rebuild (their wheel
  is built against Python's stable interface). **The Sample Lab's
  Separate is unavailable until ONNX Runtime ships a Python 3.15 build**;
  everything else in the Lab works.
- **New effects for the keys, all live**: a **reverse delay** (every
  sound comes back backwards as its own swell, synced to the beat or
  free); a **freeze** (let go of a chord and it hangs on as a pad,
  fading slowly, until you play the next one); a **shimmer hall** (a
  big room whose echoes climb an octave, a fifth or more, or fall an
  octave). Presets on each ★. The vocal compressor is now **Live comp**,
  the compressor that plays under the keys, with five keys presets
  (piano, EP, organ, pad, parallel).
- **The grand piano, closer up**: the key coming up, the strings ringing
  on as the damper falls and the pedal's own sound, all recorded from the
  same piano, plus its retuned tuning (the recording's small tuning
  errors evened out). The three grands play them; the piano card sets the
  tuning and each amount (off, half, full, double). They download with
  the piano (18 MB more); a piano already here is offered them alone. The
  pedal's sound plays on the live keys only.
- **A sampled grand piano**: Grand Piano, Soft Grand and Bright Grand on
  the Library's keys shelf, played from a concert grand recorded in
  sixteen velocity layers (Salamander Grand Piano, CC-BY 3.0). It
  downloads once (727 MB) from the sampler panel; the loop, the song and
  exports play every layer, and the live keys play six of them with
  shorter tails so the page stays light.
- **Perform FX on the Synths page**: six pads to hold over everything you
  hear (keys, drums, the looper's loops): a low-pass or high-pass sweep,
  an echo throw, a reverb wash, a stutter locked to the beat and a tape
  stop. Shift latches a pad. They sit after the looper, so a loop never
  records them.
- **Deeper classic effects**: the reverb gets pre-delay and damping (a
  dark hall, a slap room); the chorus up to six voices, its delay, tempo
  sync and an **ensemble** — the lush string-machine shimmer, made for
  electric pianos and pads; the phaser 2 to 12 stages and tempo sync;
  the flanger its delay and sync; the delay a tone knob for darker
  echoes. New presets on each ★. Every saved sound plays exactly as it
  did, and all of it plays live on the keys.
- **The looper starts clean and plays alone**: no loops come back on a
  reload, Space on the Synths page is always the looper's (never the
  phrase), it keeps its own silent beat (the metronome ticks it) and
  records everything you hear — drums, pads, keys — or the keys alone,
  never its own loops.
- **A live looper on the Synths page**: twelve slots, A to L. Space
  starts a loop on the next bar line;
  Space again ends it on the bar line ahead, and it keeps playing while
  you record the next — each with its own level, ▶ / ■ at the next bar.
  Each loop is also kept as a take in the Loops list. "Keep set → Song"
  puts the whole set on the Song page: each slot its own audio lane over
  the bars it played, its level moves as the lane's level. A song now
  holds twelve audio tracks.
- **The keys play with feel**: the keyboard dock's Velocity (hard,
  medium, soft, and a human touch) gives typing dynamics. On the keys
  shelf a softer note is darker and slower to speak, a repeated note is
  never quite the same (the same every time it is played back), a key
  makes its small noise as it comes up, and with the sustain pedal down
  (Left Shift or a pedal) the pianos' other strings ring along. A hard
  first strike is each sound as it was. All of it plays live.
- **A sound brings its own knobs**: the keys shelf's 28 sounds load with
  Tone, Room, Drive and Width on the macro rack (three where the sound has
  no unit for one; the Church Organ's Swell, the clavs' Snap and Wah),
  centred on the sound — the middle is the sound as made, double-click
  returns there — reaching its patch and its own FX rack in one undo
  step. A sound's knobs live on the layer it was loaded into; loading one
  without knobs clears only those, yours stay; Save sound keeps them.
- **Variants**: each keys sound has three or four named knob positions
  (Dark, Bright, Roomy or Driven, Wide) as chips on its Library card — ▶
  hears one, the name loads the sound turned there — and in the Synths
  dock, where a chip turns the knobs without a reload.
- **The mod wheel on the keys**: each keys sound routes the wheel to
  something musical — the electric pianos' tremolo, the organs' vibrato,
  the pianos' cutoff, the clavs' filter envelope. Nothing moves at rest.
- **Any chord type on the keys**: beside Play's triad / 7th / 9th / power
  / oct, a "more…" menu lists every chord type by family (m9, 7#9, dim7,
  6/9, 7alt…); each key then plays that exact chord on itself.
- **Effect chains for the keys**: thirteen in the chain browser's new
  Keys group — Suitcase, Stage EP, Wurli Bark, Dyno Shine, Clav Funk,
  Leslie Drive, Leslie Slow, Felt Piano, Lo-fi Keys, Pop Piano, Tine Echo,
  Ambient Keys, Vintage Tine. A keys chain goes in *before* the sound's
  room, so the room hears the treatment, and the sound's Room / Drive /
  Width knobs keep turning their units; one undo takes it out. Every unit
  plays live on the keys.

- **Sixteen more keys on the Core shelf** (12 -> 28): Soft, Stage and
  Phased Tine EP, Amp Reed EP, Electric Grand, Upright Piano, Honky-Tonk
  Piano, Toy Piano, Jazz, Gospel, Church and Combo Organ, Harmonium,
  Musette Accordion, Wah Clav and Poly Keys. Built from the existing
  engine (fm4, plucked strings, the organ table, the rotary, the
  auto-filter's envelope); every one plays live with its FX.
- **Adding an effect never starts the loop**: an empty FX rack's
  "＋ Reverb ▶" (a layer's, the master, a Song track's) put the reverb
  on and started the transport with the working loop, whatever was in it.
  It is now "＋ Reverb": the unit goes on, the transport is left alone.
- **The typing rows snake, and the keyboard splits synth | drums**: two
  choices in the typing rows' panel (rows layout). **Order → snake**:
  rows that carry on from each other turn back every other row, so the
  run goes Z → /, then ' → A, then Q → ], each row starting above where
  the last ended (straight, as before, runs every row left to right).
  **Right half → drums**: the left half (Q–T, A–G, Z–B) plays the rows —
  straight or snake — and the right half plays the beat's own kit: N M ,
  . / kick snare hat open hat clap; H J K L ; ' kick snare rim and three
  toms; Y U I O P [ ] two more toms, ride, two crashes, splash, china.
  Either one on, Q + A on piano become one chromatic run with Z instead of
  the classic two-row piano. The dock's strip shows ⇄ and ½ drums.
- **The flight recorder**: every page keeps its last two minutes in
  memory — errors (a repeat counted, not logged again), slow frames with
  the scripts behind them and the layout they forced, requests, every
  control changed, and once a second the main thread's lag, memory, the
  live voice's CPU and voices, and the keys held — and saves them to
  `studio_data/diagnostics/` 3 s after a new error or a run of slow
  frames, or at once on **Save diagnostics** (Ctrl+Alt+D, the pulse
  button in the top dock, the palette's Help group). Each file carries
  the server's request and render timings for the same moment.
  `uv run python tools/incidents.py` lists them; `--show latest` reads
  one. A bug that comes "at times, after a lot of keys and settings" can
  now be read afterwards instead of caught live in the console.
- **Fixed: the FX racks' leads could stop redrawing after a busy
  session**, with `Cannot read properties of null (reading 'isConnected')`
  repeating in the console: a module a swap had just removed still
  reported one resize, queued a rack that was not there, and the throw
  left it queued for every frame after. Removed modules are no longer
  queued, and the queue is emptied before drawing.
- **cryptography 51.0.1 on every platform** (the sound agent's
  dependency): it ships a Windows-on-ARM wheel again, so the 46.0.3 pin
  there — and its 13 advisories, which `uv audit` / `pip-audit`
  reported — is gone.
- **`studio.ps1` ignores a user-wide `UV_PYTHON`**: a pin set for another
  project (say 3.12) made `uv run` refuse to start the studio; the script
  now launches on `.venv` and puts the variable back after.

- **A take with the keys arp lands on the grid it was played on**: the
  note grid has triplets — 1/8T and 1/16T (12 and 24 steps a bar in 4/4;
  9 and 18 in 3/4; none in 6/8, 7/8 or 12/8, whose eighths already are
  their beat's triplets) — and a take placed as played picks the rate its
  notes sit on best, said in its toast ("on 1/8T (12 a bar)"): a 1/8T arp
  lands with every note on a line, a riff of sixteenths stays on 16. A
  take recorded with nothing playing now counts the keys arp from the
  take's own bars (it counted from each press, so no grid held it), and
  the live arp counts each bar from its line ("bar" retrigger restarts at
  every bar, as the grid's does). The drum grid keeps its straight steps;
  1/16T holds 8 bars at most. Loops already saved keep their rate.
- **Every row the notes use**: the roll's rows have a fourth range,
  "notes" — the key's rows from the lowest note to the highest (and any
  note's row out of the key), scrolling — and a loop or take whose notes no
  24-row window holds (a take over three octaves and more) opens on it.
- **Rec ▾ → Arp: its notes | the keys I held**: with "the keys I held", a
  take made while the keys arp plays keeps the keys you pressed — when,
  how long, how hard — and its loop plays them through the grid arp set as
  the keys arp was (its pattern, rate, direction, octaves, gate, swing), so
  the loop edits as a few held notes, not every note of the arpeggio; the
  same switch is in the keys arp's ⚙. Its render is the keys arp's notes,
  pitch for pitch and time for time. Nobody has listened.
- **The Loops page has one transport, the deck**: ■ and ▶ (Space) at the
  top of the page play what its source says — **Loop** (the selected
  cell's loop alone), **Scene** (that cell's row) or **Song** (an empty
  song made from the loop first: the old "▶ Whole song") — beside one
  ⏺ Rec, the keyboard dock's own, whose ▾ holds the length (free
  included), count-in, + beat, where the take lands (a new loop, or the
  selected cell overdubbed or replaced — always shown), "keep what I just
  played" and "record the mix as audio". A meter of lamps shows the bar
  playing, pulsing on the beat, and counts in while Rec is armed. Every
  other play button on the page is a hollow ▷ listen that never stops
  what plays. **One selection**: a cell's click opens its loop on its
  lane — the editor shows it ("saved"), it plays there from the next bar
  and every edit saves to it — and an empty cell's lane is a sketch ("not
  saved", Save as loop). Each lane's ■ and a lamp that lights while it
  sounds moved into its head; the playing cell turns a ring of its loop's
  position.
- **A take's loop plays at the level it was played at**: a ⏺ Rec take's
  loop — opened with Edit or playing in a launcher slot on Perform, a
  Loops row's ▶ at another tempo, a loop's bounced audio — plays where the
  keys put the same notes, not ~9 dB over them as a normalised render did.
  The render is untouched (no render key moved); the player applies the
  gain. The keys and every other sound keep their levels.
- **A take not of whole bars asks what to do**: recorded with nothing
  playing (or "to ■" off the grid), its answer offers **Keep N bars** (the
  gap before it repeats), **Trim to M bars** (the notes past the line cut
  at it) or **Fit the tempo** (the tempo at which the take is exactly
  whole bars, every note where it was played). Each is one undo step on
  the grid.
- **A take's audio sits on its notes**: the take was cut ~70 ms late
  against its notes in Chromium (the recorder's start event comes long
  after it begins, and the key bus's limiter delays the keys 6 ms); it is
  now measured, and the two agree within a few milliseconds.

- **A quieter Loops page**: a loop's row (the Loops panel, the clip
  drawer, the keyboard dock's strip) shows ▷ listen, its name, its facts
  and ★ — every other action (Edit, → Song, Quantise, clean-up, tags,
  rename, delete, ✂ Shape) is its right-click menu, with → Song and
  Quantise as submenus. Double-click a row (or Enter) to edit it; on the
  Loops page a loop that sits in a launcher cell selects that cell
  instead. The note grid's and the drum rack's toolbars are one line
  each — the tool, snap and Q, the bars and steps, the rows and octave
  window, ghosts, undo — with the rest behind **Tools ▾**, grouped (move,
  notes, length, velocity, write / generate, clipboard, view), every tool
  still a palette command and its shortcut. The key and the feel fit one
  line above it. The right column is the lane inspector alone: → Song
  moved to the launcher's head, and Play (pads, XY, FX, beats) opens from
  the keyboard dock's Tools ("Pads"), its keys playing it shut too.
  Saved layouts of the page are reset once.
- **Import SFZ**: a zip of an `.sfz` and its WAV / FLAC / OGG samples becomes
  a sampler sound with a zone a region (keys, velocities, root, tune, gain,
  loops, round-robin takes, the first region's amplitude envelope). Every
  opcode it does not read is listed in the toast with its count, never
  dropped silently; the archive is read by name, never extracted, with
  bounds on its size, entries, compression, text, includes and defines.
- **A spectral oscillator**: osc 1's "spectral" pill plays the sampler's
  sample resynthesised from its spectrum, with time and pitch apart — a
  scan position (drawable, a route target) and a scan rate (0.5 twice as
  long at the same pitch, 0 a freeze, negative backwards), a timbre shift
  that moves the formants without the pitch (riding the key, or kept
  where the recording has them), low and high partial cuts, and a
  transient keeper that holds attacks sharp when stretched. The sampler
  panel draws where the read goes. Deterministic, so renders cache; the
  keys play it from the server's render, not the live voice.
- **A take plays back exactly as it was played**: a ⏺ Rec take's loop is
  placed "as played" unasked, every press keeping its own start between
  the lines, its own release and its own velocity (a chord's notes each
  their own) — a per-note feel beside the grid's cells, played by the
  loop, Edit, → Song and the MIDI file alike, carried by every grid tool,
  drawn on the roll (its start off the line, its tail where it was let go)
  and dropped by the roll's new **snap**. Q still puts it on the steps at
  100 %.
- **Gestures and knob turns in a take**: the pitch bend, mod wheel,
  aftertouch, every Patch knob or slider (dragged, typed, a deck dial, a
  MIDI CC), the XY pad and the macros moved during ⏺ Rec are kept with the
  loop as automation from where the take began; what cannot be automated
  (envelope times, shapes, an FX unit's sliders) is named in the take's
  toast. The session's sound stays as you left it.
- **Tempo-synced envelopes**: the filter envelope's and envelopes 3 and
  4's attack, decay and release can each be a beat division (1/16, 1/4,
  a bar...) instead of seconds, following the tempo — in the loop and on
  the live keys alike.
- **LFOs to 1000 Hz**: the general LFOs' rates reach audio rate — FM and
  AM on the pitch, levels and other per-sample targets (a filter target
  reads it once a 64-sample block). Live on the keys for every shape but
  a stepped one past 30 Hz, which plays from the server's render.
- **LFOs 4, 5 and 6**: three more general LFOs in the Modulators panel
  (rate, shape, sync, phase, retrig / free, a drawing) and three more
  sources in the mod matrix. Folded away until a route uses one; they
  play on the live keys.
- **Chaotic LFO shapes**: every general LFO's shape menu gains Lorenz and
  Rössler — a line wandering round a chaotic flow, never repeating, the
  same on every render and on the live keys.
- **A route's switch and curve**: each mod-matrix row gains an on / off
  switch (off keeps the route but bypasses it) and a curve knob that bends
  its source before the amount — up rises early, down late. On and
  straight by default, so no sound changes; both play on the live keys.
- **A convolution unit**: pick any clip of up to 8 s as the impulse — a
  room, a cabinet, a body — with mix, predelay and a low and high cut.
  The clip is kept by its content, travels in a project bundle, and the
  keys play it live through the same impulse. A missing impulse passes
  the sound through untouched.
- **A utility unit**: gain, pan, width (mono to twice as wide), the lows
  made mono under a frequency, and each channel's polarity — on every
  rack, live on the keys, its gain and width automatable in a song.
- **A unit on part of the signal**: every rack unit but the limiter has a
  band select on its head — full, lows, mids, highs (the OTT's
  crossover) or mid / side. The unit works on that part; the rest passes
  and is summed back in phase. Live on the keys wherever the unit is.
  Nothing stored moves: a unit without a band is the unit it was.
- **Two warps at once**: each oscillator's warp block gains a second
  warp, bending the phase the first made (PD then mirror, a bend then
  quantize...), band-limited as one warp is. Off by default, so no sound
  changes; while it bends, the keys play from the server's render.
- **A third oscillator**: Synths' oscillator area gains osc 3 — its
  shape, level, octave, semitones, detune and its own warp — summed with
  the first two in every unison voice. Off at level 0 (its section folds
  away), so no sound changes; while it sounds, the keys play it from the
  server's render, not the live voice.
- **An arp pattern**: up to 16 steps, each on / off, velocity, transpose
  (tones of the loop's key), gate, chance and repeats, with a rate,
  direction (up, down, up-down, as played, random), octaves and a
  retrigger (per note, per bar, free) — one pattern both arps play: the
  grid arp's new "▦ pattern" mode renders it (the loop, a section, the
  MIDI file) and the keys arp's ▦ mode plays it live. An editor opens
  from the grid arp's ▦ on the Loops page and from the keys arp's ⚙,
  with 12 slots kept with the session. Nothing saved before moves.
- **A granular oscillator**: osc 1's "granular" pill plays the sampler's
  sample as a cloud of grains — position (drawable, a route target),
  size, density (up to 256 sounding), position and pitch spray, window,
  direction and scan — through the same envelope, filters and FX. The
  sampler panel draws where the grains read. Deterministic (every grain's
  draw a hash), so renders cache; the keys play it from the server's
  render, not the live voice.
- **The note grid holds 8 and 16 bars**: a take is placed on a grid as
  long as it was played (rounded up to 8 or 16 past 4 bars; 16 at 1/16,
  8 at 1/32), Edit shows and edits all of it, the bar chips and ×2 reach
  16, the roll scrolls rather than squeezing, and → Song makes one
  pattern of it ("Open in Perform" brings it back whole). The drum grid
  keeps 1-4 bars; nothing saved or rendered before changes.
- **Q "as played" keeps the timing**: below 100% each note of a take's
  loop sits on its nearest step with the rest of its timing kept inside
  it, and a held note ends where it was released — the loop plays back
  like the take, on the grid, in the song and in a bounce. 100% stays on
  the steps.
- **A loop sounds the same everywhere**: a test holds a loop's ▶, its
  Edit on the grid and its → Song section to the same notes, timing and
  sound (layers, FX, curves). One known gap: an effect's tail on a lane
  whose notes end early in a long loop is cut in ▶ and Edit but rings
  on in the song.
- **⏺ Rec runs to 60 s**, as a free take does (it stopped at 30 s): the
  length select offers 16 bars, and the take's audio is kept whole.
- **A long take reaches the song whole**: → Song on a loop recorded past
  its 4-bar grid lays out every bar played as sections in a row, each an
  editable pattern in the sound that played it. The take's toast, its row
  ("+n bars played") and Edit say what the grid holds.
- **Edit works from a following layer**: the loop opens on the main lane
  instead of being refused.
- **FX units have a power key**: the lamp before a unit's name bypasses it
  — it keeps its place, its settings and its automation lane — on every
  rack (Synths, Kit, Mix, Voice, a Song audio track, the vocal booth), in
  the render and on the live keys. One undo step.
- **Synths, tidied**: every module's head is one height with one
  lettering and one gap under it; seams no longer push a title down a
  pixel; FX units stand on one left edge with one gap beside and below,
  two a row in the wide layout; an empty rack is one line.
- **Unassigned macros are one line** of "Macro n ＋" keys until one has a
  target.
- **Sections at rest fold to their heading** (Tremolo at depth 0, the
  Vowel at amount 0, an LFO nothing routes…): a click opens one, and one
  you touch stays open.

## 0.1.0a1 — 2026-11-10

The first public release (alpha).

- **Synths**: oscillators (saw, square, triangle, sine, supersaw, noise, FM,
  4-operator FM, pluck, wavetables, a sampler with zones), filters,
  envelopes, LFOs, a mod matrix, macros, four layers and 47 FX units.
- **Kit**: synthesized drum kits and a step sequencer with per-hit
  velocity, chance, ratchet, nudge and tune; variations, fills, Euclidean
  rhythms, a mini-notation and 54 beat styles.
- **Loops**: note and drum grids, a chord lane, recording to an editable
  loop, quantise, a launcher.
- **Song**: a playlist arranger with automation, meter and tempo changes,
  a quantised clip launcher, recorded takes, and one-click song creation in
  18 styles.
- **Mix**: strips, returns and a master with live loudness, true peak,
  correlation, a spectrum and a goniometer.
- **Library, Breed, Map, Voice, Lab, Clips, Visuals**: browsing and
  breeding sounds, a vocoder and vocal booth, stem separation and chops,
  the clip hub, visualisers.
- **Control**: computer keys, pen, Web MIDI with MIDI learn, the Stream
  Deck + over WebHID.
- **Export**: WAV, FLAC, MP3, stems, MIDI and a one-file project.
