// synthlab/studio/static/loopboard.js
// The looper's board (looper.js; docs synths.md, "The looper"): what is done
// with the twelve loops as things, none of it on the looper's clock.
// - Saved boards (Saved sets): the slots and the scenes, by name, in this
//   browser; a slot renamed, or copied into an empty one.
// - Saved patterns browsed into an empty slot, with their own sound or the
//   current one; "Make a version", a loop's copy through an effect.
// - Live notes: a stopped loop's notes played through the sound being edited
//   now, 75 ms ahead, on the clock that runs or a phase of their own. Freeze
//   renders them into an empty slot, which takes over at the next cycle
//   (`S.looper.enter`); Auto freeze does it when the voices strain. The notes
//   changed (transpose, chance, ratchet, Euclid, rate) and put back.
// - Notes out: the MIDI file (loop-midi.js) and Notes -> Song.
// looper.js owns the slots, the clock and the set: it is asked through
// S.looper, and calls `silence`, `playing` and `paint` here.
// Budget: <= 275 code lines.

(() => {
  "use strict";
  const S = (window.synthlab ??= {}), KEY = "synthlab.looper.boards.1";
  const $ = (id) => document.getElementById(id), root = () => $("looper"), now = () => S.getCtx?.()?.currentTime ?? 0;
  const slots = () => S.looper.slots(), filled = (s) => !!(s.buf || s.clip), free = () => slots().find((s) => !filled(s));
  const bb = () => S.barBeats?.() || 4;
  const named = (res) => { const n = res?.headers.get("X-Clip-Name"); return n && decodeURIComponent(n); };

  // ---- live notes ----------------------------------------------------------------
  const voices = new Map(); // slot -> its notes going round
  let serial = 0, asked = 0, timer = null, hotSince = 0, retryAfter = 0, freezing = false;
  function gone(slot) {
    voices.delete(slot);
    if (!voices.size) { clearInterval(timer); timer = null; hotSince = 0; }
  }
  // (no slot: all of them)
  function silence(slot) {
    asked++;
    for (const [key, voice] of voices) {
      if (slot && key !== slot) continue;
      for (const [id, event] of voice.active) S.loopVoice.release(id, Math.max(now(), event.at + .005));
      gone(key);
    }
    S.looper.paint();
  }
  async function listen(slot) {
    if (voices.has(slot)) return silence(slot);
    const token = ++asked;
    if (S.looper.busy() || !slot || slot.on || slot.stopAt > now() || !slot.notes?.length)
      return S.toast?.("Select a stopped keys recording with captured notes.");
    if (!await S.loopVoice?.ready()) return S.toast?.("Live playback unavailable. Use Add with current synth.");
    if (token !== asked || slot.on || S.looper.busy() || !slot.notes?.length) return;
    const first = voices.values().next().value, t = now();
    const bar = first?.bar || S.looper.clock()?.bar || S.looper.bar();
    const start = S.looper.line() ?? (first ? first.anchor + Math.max(0, Math.ceil((t + .03 - first.anchor) / bar)) * bar : t + .05);
    voices.set(slot, {slot, bar, anchor:start, start, notes:slot.notes,
      length:slot.bars * bar, beat:bar / bb(), index:0, active:new Map()});
    timer ??= setInterval(pump, 20);
    pump();
    S.looper.paint();
  }
  function pump() {
    for (const voice of voices.values()) schedule(voice);
    watch();
  }
  function schedule(a) {
    if (!root() || S.looper.busy() || a.slot.on || a.slot.notes !== a.notes) return silence(a.slot);
    const t = now();
    if (a.freeze) {
      const {dest, at, buf} = a.freeze;
      if (dest.buf !== buf || dest.on) a.freeze = null;
      else if (t + .075 >= at) {
        S.looper.enter(dest, at, {bar:a.bar, bpm:60 / a.beat});
        gone(a.slot);
        return S.looper.paint();
      }
    }
    for (const [id, event] of a.active) if (event.end <= t) a.active.delete(id);
    if (a.start + a.length < t) {
      a.start += Math.floor((t - a.start) / a.length) * a.length;
      a.index = 0;
    }
    for (let i = 0; i < 800; i++) {
      const [offset, duration, midi, velocity] = a.notes[a.index];
      const at = a.start + offset * a.beat;
      if (at > t + .075) break;
      const end = Math.min(at + duration * a.beat, a.start + a.length);
      if (at >= t - .02 && end > t && a.slot.level > 0) {
        const id = "loop-preview-" + (++serial);
        if (!S.loopVoice.play(id, midi, Math.min(1, velocity * a.slot.level), at, end)) {
          silence();
          return S.toast?.("This patch needs rendered playback.");
        }
        a.active.set(id, {at, end});
      }
      if (++a.index === a.notes.length) { a.start += a.length; a.index = 0; }
    }
  }
  // Auto freeze: two seconds over 80 % of the processor, and one of them becomes audio
  function watch() {
    const t = performance.now(), load = S.liveLoad;
    if (!$("board-auto")?.checked || !voices.size || !load || t - load.at > 1000 ||
        load.cpu < 80 || t < retryAfter || freezing || !free()) {
      hotSince = 0;
      return;
    }
    hotSince ||= t;
    if (t - hotSince < 2000) return;
    const candidate = [...voices.values()].find(a => a.slot.clip && !a.freeze && !a.slot.originalNotes);
    if (candidate) void freeze(candidate, true);
    retryAfter = t + 10000;
    hotSince = 0;
  }
  async function freeze(a, automatic = false) {
    if (a?.slot.originalNotes) return S.toast?.("Restore original notes before freezing.");
    if (freezing || !a?.slot.clip || a.freeze) return S.toast?.("Start live notes on a saved slot first.");
    const dest = free();
    if (!dest) return S.toast?.("Leave a slot empty for the frozen audio.");
    freezing = true;
    const form = new FormData(), src = a.slot, clip = src.clip;
    form.set("take", clip);
    form.set("bpm", String(60 / a.beat));
    form.set("current", "1");
    form.set("meter", root().dataset.meter);
    try {
      const name = named(await S.send("/loop/board-render", form));
      if (!name) return;
      const buf = await S.fetchBuffer("/clip/" + encodeURIComponent(name) + ".wav");
      if (!buf || voices.get(src) !== a || src.clip !== clip || filled(dest) ||
          (automatic && !$("board-auto")?.checked)) return S.toast?.("Render kept in Clips.");
      if (Math.abs(buf.duration - a.length) > .02) return S.toast?.("Render length changed. Audio kept in Clips.");
      S.looper.fill(dest, {clip:name, bars:src.bars, label:"Frozen " + (src.label || src.letter), level:src.level, buf});
      const at = a.anchor + Math.max(1, Math.ceil((now() + .12 - a.anchor) / a.length)) * a.length;
      a.freeze = {dest, at, buf};
      S.toast?.("Slot " + src.letter + " switches to audio in " + dest.letter + " next cycle.");
    } catch (err) { S.toast?.(String(err), "error"); }
    finally { freezing = false; }
  }
  function vary(s, restore) {
    if (S.looper.busy() || !s?.notes?.length) return S.toast?.("Select a recorded note slot.");
    const source = s.originalNotes || s.notes;
    if (restore) {
      silence(s);
      s.notes = source;
      s.originalNotes = null;
      return;
    }
    const value = (id,lo,hi) => Math.max(lo,Math.min(hi,Math.round(Number($("board-"+id).value) || 0)));
    const shift = value("shift",-24,24), chance = value("chance",0,100);
    const repeat = value("repeat",1,8), hits = value("hits",0,16);
    const rate = Number($("board-speed").value), length = s.bars * bb();
    const result = [];
    function add(pos,dur,note,velocity) {
      if (pos >= length || Math.random()*100 >= chance) return;
      const step = Math.min(dur,length-pos) / repeat;
      for (let k=0; k<repeat && result.length<=2400; k++) {
        result.push([pos + k*step, step*(repeat>1 ? .85 : 1), Math.max(0,Math.min(127,note+shift)),velocity]);
      }
    }
    if (hits) {
      let i=0;
      for (let k=0; k<16*s.bars*rate; k++) {
        if ((k*hits)%16 >= hits) continue;
        const [,dur,note,vel] = source[i++ % source.length];
        add(k*bb()/16/rate, Math.min(dur,bb()/hits)/rate, note,vel);
      }
    } else {
      for (let pass=0; pass<rate; pass++) {
        for (const [pos,dur,note,vel] of source) add((pass*length+pos)/rate,dur/rate,note,vel);
      }
    }
    if (!result.length || result.length>2400) return S.toast?.("Choose settings that give 1 to 2400 notes.");
    silence(s);
    s.originalNotes = source;
    s.notes = result.sort((a,b) => a[0]-b[0]);
  }
  window.addEventListener("pagehide", () => silence());

  // ---- saved patterns, and a loop's versions ---------------------------------------
  let rows = [], rendering = false;
  function filterRows() {
    const needle = $("board-search").value.toLowerCase();
    $("board-list").replaceChildren(...rows.flatMap(row => {
      const label = [row.star ? "★" : "", row.title, row.sound, row.kind, row.root, row.scale,
        row.bpm + " bpm", row.bars + " bars", ...row.tags].join(" ");
      return (label + row.name).toLowerCase().includes(needle) ? [new Option(label, row.name)] : [];
    }));
  }
  // one request at a time
  async function alone(work) {
    if (rendering) return;
    rendering = true;
    try { await work(); }
    catch (err) { S.toast?.(String(err), "error"); }
    finally { rendering = false; }
  }
  const browse = () => alone(async () => {
    const response = await S.send("/loop/board-list", new FormData());
    if (response && $("board-list")) { rows = JSON.parse(response.text); filterRows(); }
  });
  // a clip the server makes, into the empty slot: false when there is none to put it in any more
  async function made(path, fields, target, label) {
    const set = S.looper.set(), bar = S.looper.bar(), form = new FormData();
    for (const [k, v] of Object.entries({ ...fields, meter: root().dataset.meter, bpm: String(S.tempo?.() || 120) })) form.set(k, v);
    const response = await S.send(path, form), clip = named(response);
    if (!clip) return false;
    if (filled(target) || S.looper.busy() || S.looper.set() !== set || bar !== S.looper.bar()) return void S.toast?.("Board changed. Render saved in Clips.");
    S.looper.fill(target, {clip, bars:Number(response.headers.get("X-Board-Bars")), level:1, label});
    S.looper.turnTo(target, true);
    S.looper.paint();
    return true;
  }
  const pattern = (current) => alone(async () => {
    const target = free(), name = $("board-list").value;
    if (!target || S.looper.busy() || !name) return S.toast?.("Select a pattern and leave a slot free after recording.");
    await made("/loop/board-render", { name, current }, target);
  });
  const version = (s) => alone(async () => {
    const target = free(), effect = $("board-effect");
    if (!s?.clip) return S.toast?.("Select a saved recording first.");
    if (!target || S.looper.busy()) return S.toast?.("Leave a slot free, and finish the take first.");
    const label = `${s.label || "Loop " + s.letter} ${effect.selectedOptions[0].text.toLowerCase()}`;
    if (await made("/loop/board-effect", { name: $("board-list").value, current: "0", effect: effect.value, clip: s.clip, bars: String(s.bars) }, target, label)) S.toast?.(`In slot ${target.letter}: ▶ plays it.`);
  });
  document.addEventListener("input", e => { if (e.target.id === "board-search") filterRows(); });
  document.addEventListener("toggle", e => {
    if (e.target.matches?.("#looper .board-browser[open]")) void browse();
  }, true);

  // ---- a slot's name and copy, the saved boards ---------------------------------------
  function rename(s) {
    const name = s && prompt("Slot name", s.label || "");
    if (typeof name === "string") s.label = name.trim().slice(0,48);
  }
  function copy(s) {
    const target = free();
    if (!s?.clip || !target) return S.toast?.("Select a saved loop and leave one slot empty.");
    S.looper.fill(target, {...S.looper.pack(s), group:"", voice:0, buf:s.buf});
    S.looper.turnTo(target);
  }
  const boards = () => new Map(JSON.parse(localStorage.getItem(KEY) || "[]"));
  async function save() {
    const kept = boards(), name = prompt("Save the loops and scenes as", $("board-name").value || "Session")?.trim();
    if (!name) return;
    if (kept.has(name) && !(await S.ask("Replace the saved board “" + name + "”?", root()))) return;
    kept.set(name, {bar:S.looper.bar(), scenes:S.loopScenes.all(), slots:slots().map(S.looper.pack)});
    localStorage.setItem(KEY, JSON.stringify([...kept]));
    S.toast?.("Board saved in this browser."); names(name);
  }
  async function open() {
    const name = $("board-name").value.trim(), data = name && boards().get(name);
    if (!name) return;
    if (!data) return S.toast?.("Board not found.");
    if (Math.abs(data.bar - S.looper.bar()) > .001) return S.toast?.("Match the saved bar length: " + data.bar.toFixed(3) + " seconds.");
    if ((S.looper.set().live || slots().some(filled)) && !(await S.ask("Load “" + name + "” and discard the current performance log?", root()))) return;
    S.looper.reset();
    S.loopScenes.load(data.scenes);
    data.slots.forEach((d,i) => d.clip ? S.looper.fill(slots()[i],d) : null);
  }
  function names(pick) {
    const el = $("board-name");
    if (!el) return;
    let list = [];
    try { list = [...boards().keys()]; } catch {}
    const sig = JSON.stringify(list);
    if (el.dataset.sig !== sig) { el.replaceChildren(...list.map((n) => new Option(n))); el.dataset.sig = sig; }
    if (pick) el.value = pick;
    el.disabled = !list.length;
  }
  // (none of these while a take is going in, or on its way to the clips)
  async function settled(work, s) {
    if (S.looper.busy() || slots().some(x => x.buf && !x.clip)) return S.toast?.("Wait for recorded takes to save.");
    try { await work(s); S.looper.paint(); }
    catch (error) { S.toast?.(String(error), "error"); }
  }

  // ---- the keys --------------------------------------------------------------------
  const DOES = {
    browse, original: () => pattern("0"), revoice: () => pattern("1"), effect: version,
    rename: (s) => settled(rename, s), copy: (s) => settled(copy, s), saveBoard: () => settled(save), loadBoard: () => settled(open),
    liveNotes: listen, stopNotes: () => silence(), freezeNotes: (s) => freeze(voices.get(s)),
    vary: (s) => vary(s), undoVary: (s) => vary(s, true),
    midi: () => S.exportLoopMidi(slots(), root().dataset.meter, bb()),
    noteSong(s) {
      if (!s?.notes?.length || !s.clip) S.toast?.("Select a saved keys recording.");
      else globalThis.htmx.ajax("POST", "/loop/song", {values:{take:s.clip, as:"pattern"}, swap:"none"});
    },
  };
  // (looper.js, whose listener comes after this one, draws)
  document.addEventListener("click", (e) => {
    const what = e.target.closest?.("#looper [data-looper]")?.dataset.looper;
    if (!Object.hasOwn(DOES, what ?? "")) return;
    e.target.closest("button")?.blur(); // Space stays the looper's
    void DOES[what](S.looper.slotAt());
  });
  // `s`: the loop the Change panel works on
  function paint(s) {
    const key = (cmd) => root().querySelector(`[data-looper="${cmd}"]`), notes = key("liveNotes"), on = String(voices.has(s));
    for (const cmd of ["rename", "copy", "effect", "liveNotes", "vary", "undoVary", "freezeNotes", "noteSong"]) if (key(cmd)) key(cmd).disabled = !s.clip;
    if (notes && notes.getAttribute("aria-pressed") !== on) { notes.setAttribute("aria-pressed", on); notes.textContent = on === "true" ? "Stop live notes" : "Live notes"; }
    names();
  }
  S.loopBoard = { silence, paint, playing: (s) => voices.has(s) };
})();
