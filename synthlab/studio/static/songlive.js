// synthlab/studio/static/songlive.js
// The song played live: a section as one source a track through the
// browser's own mixer, instead of its finished render. song.js keeps the
// time (which pass, from when) and asks this file for a pass where it would
// play a WAV; routes/song_live.py and studio/songlive.py answer what a pass
// is made of.
//   - It takes over at the first touch while the song plays — a fader, pan,
//     send, mute or solo, a sound or an effect, a note — with a 40 ms
//     crossfade where the song stands (`enter`), and stays until ■. The
//     topbar's ◉ Live turns it on and off, and on, the next ▶ starts in it.
//     The finished render stays what the export writes.
//   - Graph, a track: its source (at its sound's match / the fader it was rendered at) ->
//     fader -> pan (effects.pan's law, two channel gains) -> mute -> the
//     sum -> the master chain -> the song's gain -> song.js's bus; past the
//     mute, a gain a send into each return's chain. A meter on each track,
//     return and strip reads what it plays (`[data-meter]`).
//   - An edit moves the key of the tracks it touches: their new sources are
//     fetched (one request a track at a time, the newest last) and crossed
//     into where the pass stands. Nothing else is fetched or rendered.
//   - THE LIVE VOICE: while a synth track's Sound or FX is open (`voiced`),
//     its source steps aside and its notes play through the keys' own voice
//     worklet and effects, scheduled a moment ahead, so a knob is heard as
//     it turns. A lane it cannot play (songlive.voice says why) and a
//     frozen track (❄) keep their rendered source.
// Sources ring past their pass (the tail is in the buffer), so nothing is
// folded and a pass cut short rings on as a stopped note does.
//   - A send's lane (a throw) is read along as its pass plays; the strip's
//     own level is back where the next pass has none.
// Budget: <= 446 code lines. (430 -> 436: a ramped pass's tempo; 446: a send's lane)

(() => {
  "use strict";
  const S = (window.synthlab ??= {}), $ = (id) => document.getElementById(id);

  // ---- the desk's levels (pure) --------------------------------------------------
  // what each track's nodes are set to: its fader, its pan (effects.pan's
  // law on a stereo signal, unity at the centre), whether it sounds
  // (song_model.audible) and its level into each return, past all three
  function gains(tracks, returns) {
    const solo = tracks.some((t) => t.solo);
    return tracks.map((t) => {
      const a = ((Math.min(1, Math.max(-1, t.pan)) + 1) * Math.PI) / 4;
      return { id: t.id, fader: t.gain, l: Math.cos(a) * Math.SQRT2, r: Math.sin(a) * Math.SQRT2,
        out: t.mute || (solo && !t.solo) ? 0 : 1, sends: returns.map((r) => [r.id, t.sends[r.id] ?? 0]) };
    });
  }
  S.songMix = { gains };
  if (typeof document === "undefined") return;
  if (window.top !== window) return; // the sound dock's own page mixes nothing
  const FADE = 0.04, AHEAD = 0.12, HAND = 1200, START_WAIT = 2500; // s a crossfade, s notes are sent ahead, ms the hand's value wins, ms ▶ waits for every track
  const store = (k, v) => { try { return v === undefined ? localStorage.getItem(k) : localStorage.setItem(k, v); } catch { return null; } };
  // `held`: the song's level from the first pass on, until ■. An answer that
  // knows it better (the whole song has rendered since) waits for the next ▶:
  // a level that moves as the song plays is heard as a fault
  let held = 0;
  let on = false, pinned = store("synthlab.songLive") === "1", ctx = null, graph = null, rev = 0, warm = 0;
  const mans = new Map(), bufs = new Map(), ready = new Map(), handles = new Set(), hand = new Map();
  const clock = () => S.songClock?.() ?? {};
  const now = () => ctx.currentTime;

  // ---- the graph ---------------------------------------------------------------
  function nodes() {
    if (graph) return graph;
    const g = { sum: ctx.createGain(), out: ctx.createGain(), chain: null, tracks: new Map(), returns: new Map(), bus: null };
    return (graph = g);
  }
  const stereo = () => new GainNode(ctx, { channelCount: 2, channelCountMode: "explicit" });
  const to = (param, v, s = 0.012) => param.setTargetAtTime(v, now(), s);
  function meter(from) { const an = new AnalyserNode(ctx, { fftSize: 1024 }); from.connect(an); return { an, pk: 0, rms: 0, held: 0, at: 0 }; }
  function track(id) {
    let t = nodes().tracks.get(id);
    if (t) return t;
    t = { in: stereo(), fader: stereo(), l: ctx.createGain(), r: ctx.createGain(), out: stereo(), sends: new Map() };
    const sp = ctx.createChannelSplitter(2), join = ctx.createChannelMerger(2);
    t.in.connect(t.fader).connect(sp);
    sp.connect(t.l, 0).connect(join, 0, 0); sp.connect(t.r, 1).connect(join, 0, 1);
    join.connect(t.out).connect(graph.sum);
    t.out.gain.value = 0;
    t.meter = meter(t.out);
    graph.tracks.set(id, t);
    return t;
  }
  // a return's chain sends echoes, never the dry track: a delay's wet path
  // carries its input too, and that direct part is the same delay without
  // its feedback, taken away (render._wet)
  function ret(id) {
    let r = nodes().returns.get(id);
    if (!r) {
      r = { in: stereo(), out: stereo(), segs: [], shape: "" };
      r.out.connect(graph.sum); r.meter = meter(r.out);
      graph.returns.set(id, r);
    }
    return r;
  }
  function retChain(r, units) {
    const parts = [];
    for (const u of units) if (u.kind === "delay") parts.push([u]); else if (parts.length && parts.at(-1)[0].kind !== "delay") parts.at(-1).push(u); else parts.push([u]);
    const shape = parts.map((p) => p.map((u) => `${u.kind}${u.band ?? ""}${u.ping_pong ? "p" : ""}`).join("+")).join(">");
    if (shape !== r.shape) {
      r.in.disconnect(); r.segs.forEach((s) => { S.live.unchain(s.a, s.in); S.live.unchain(s.b, s.dry); });
      let cur = r.in;
      r.segs = parts.map((p) => {
        const s = { in: stereo(), out: stereo(), a: null, b: null };
        cur.connect(s.in); cur = s.out;
        if (p[0].kind === "delay") {
          s.dry = stereo(); s.minus = new GainNode(ctx, { gain: -1 });
          s.tap = s.dry;
          if (p[0].ping_pong) { s.tap = ctx.createChannelSplitter(2); const j = ctx.createChannelMerger(2); s.tap.connect(j, 0, 0); j.connect(s.dry); } // its right line starts an echo late
          s.minus.connect(s.out);
        }
        return s;
      });
      cur.connect(r.out); r.shape = shape;
    }
    parts.forEach((p, i) => {
      const s = r.segs[i];
      s.a = S.live.chain(s.a, p, s.in, s.out);
      if (s.minus) { s.b = S.live.chain(s.b, [{ ...p[0], feedback: 0, mix: 1 }], s.dry, s.minus); s.in.connect(s.tap); } // (a rebuilt chain unplugs its input)
    });
  }
  // the hand is ahead of the server: what it just set wins over an answer
  // asked for before it
  function strip(t, asked) {
    const h = hand.get(t.id);
    if (!h) return t;
    const said = h.v.sends ? { ...h.v, sends: { ...t.sends, ...h.v.sends } } : h.v;
    const same = Object.entries(h.v).every(([k, v]) => (k === "sends" ? Object.entries(v).every(([r, x]) => Math.abs((t.sends[r] ?? 0) - x) < 0.006) : typeof v === "number" ? Math.abs(t[k] - v) < 0.006 : t[k] === v));
    if (same || asked > h.at + HAND) { hand.delete(t.id); return t; }
    return { ...t, ...said };
  }
  // the sends a lane moves in the pass that sounds: {"track return": its level
  // now}; it holds the send, and the last of one hands it back to the strip
  let thrown = new Map();
  setInterval(() => {
    if (!on || !graph) return;
    const t = now(), was = thrown, h = [...handles].find((x) => x.m && !x.dead && x.e.at <= t && t < x.e.at + x.e.dur);
    thrown = new Map();
    for (const tr of h?.m.tracks ?? []) for (const [rid, v] of Object.entries(tr.send_lanes ?? {})) thrown.set(`${tr.id} ${rid}`, v[Math.min(v.length - 1, Math.round((t - h.e.at + h.e.offset) * h.m.lane_hz))]);
    for (const [k, x] of thrown) { const [id, rid] = k.split(" "), s = graph.tracks.get(id)?.sends.get(rid); if (s) to(s.gain, x, 0.015); }
    if ([...was.keys()].some((k) => !thrown.has(k))) mix();
  }, 25);
  let desk = null; // the newest manifest: every strip as the server has it
  function mix() {
    if (!desk || !graph) return;
    const rows = desk.tracks.map((t) => strip(t, desk.asked));
    for (const g of gains(rows, desk.returns)) {
      const n = track(g.id);
      to(n.fader.gain, g.fader); to(n.l.gain, g.l); to(n.r.gain, g.r); to(n.out.gain, g.out);
      for (const [id, level] of g.sends) {
        let s = n.sends.get(id);
        if (!s) { s = new GainNode(ctx, { gain: 0 }); n.out.connect(s).connect(ret(id).in); n.sends.set(id, s); }
        to(s.gain, thrown.get(`${g.id} ${id}`) ?? level);
      }
    }
    for (const t of rows) if (voice?.tid === t.id) voice.level(t.gain, t.trim);
    for (const r of desk.returns) { if (desk.asked > (hand.get(r.id)?.at ?? 1e15) + HAND) hand.delete(r.id); to(ret(r.id).out.gain, hand.get(r.id)?.v.gain ?? r.gain); }
  }
  // the chains are a section's (its kicks duck them): set as its pass starts
  function chains(h) {
    const m = h.m, t0 = h.e.at - h.e.offset;
    if (!m || h.dead) return;
    try {
      graph.chain = S.live.chain(graph.chain, m.master.fx, graph.sum, graph.out);
      for (const r of m.returns) retChain(ret(r.id), r.fx);
    } catch (e) { console.warn("live mixer: a chain failed", e); }
    for (const c of [graph.chain, ...[...graph.returns.values()].flatMap((r) => r.segs.flatMap((s) => [s.a, s.b]))]) S.live.clocked(c, t0, rampOf(h.e));
    to(graph.out.gain, (held ||= clock().plan?.gain || m.gain));
    voice?.begin(h);
  }

  // a pass's tempo for its effects, when it moves (else theirs are resolved)
  function rampOf(e) {
    const plan = clock().plan, s = plan?.sections.find((x) => x.section_id === e.sid);
    return s?.ramp ? S.live.tempoOf(plan, s) : null;
  }

  // ---- what a pass is made of --------------------------------------------------
  // a manifest is a section's, or a pass's where no two are alike (`every`)
  const keysOf = (e) => [`${e.sid}`, `${e.sid}:${e.pass}`];
  const known = (e) => { for (const k of keysOf(e)) { const m = mans.get(k); if (m && (k.includes(":") || !m.every)) return m; } return null; };
  async function manifest(e) {
    const had = known(e);
    if (had?.rev === rev) return had;
    const my = rev, asked = performance.now();
    const res = await fetch(`/song/live/${encodeURIComponent(e.sid)}.json?p=${e.pass}`);
    if (res.status !== 200) throw Object.assign(new Error(`live ${res.status}`), { gone: res.status === 204 }); // (gone: an edit took the section away; the plan on its way says what plays)
    const m = Object.assign(await res.json(), { rev: my, asked });
    const [one, each] = keysOf(e);
    if (m.every) { mans.delete(one); mans.set(each, m); } else mans.set(one, m);
    if (!desk || m.asked >= desk.asked) { desk = m; if (graph) mix(); }
    return m;
  }
  function load(url) {
    if (!bufs.has(url)) {
      const work = S.fetchBuffer(url).then((b) => { ready.set(url, b); return b; }, (err) => { bufs.delete(url); throw err; });
      bufs.set(url, work);
    }
    return bufs.get(url);
  }
  function forget() { // sources no pass near now is made of
    const keep = new Set([...handles].flatMap((h) => h.m?.tracks.map((t) => t.url) ?? []));
    for (const m of mans.values()) if (m.rev === rev) for (const t of m.tracks) keep.add(t.url);
    for (const u of [...ready.keys()]) if (!keep.has(u)) { ready.delete(u); bufs.delete(u); }
    if (mans.size > 6) for (const [k, m] of [...mans].slice(0, mans.size - 6)) if (m !== desk) mans.delete(k);
  }

  // One pass playing: `srcs` its sources by track. song.js holds it where it
  // would hold a buffer source: `stop(when)` ends it, `fade(when)` crosses out
  function pass(e, bus, join = 0) {
    const g = nodes();
    if (g.bus !== bus) { g.out.disconnect(); g.out.connect(bus); g.bus = bus; }
    const h = { e, live: true, srcs: new Map(), dead: false, m: null, from: join, busy: new Set(),
      stop(at = 0) { h.dead = true; for (const s of h.srcs.values()) try { s.src.stop(at); } catch {} handles.delete(h); },
      fade(at) { h.dead = true; for (const s of h.srcs.values()) leave(s, at); handles.delete(h); } };
    handles.add(h);
    for (const x of [...handles]) if (x.e.at + x.e.dur * 2 < now()) handles.delete(x);
    const m = known(e);
    if (m) fill(h, m);
    if (m?.rev !== rev) manifest(e).then((x) => fill(h, x)).catch(() => {});
    return h;
  }
  function leave(s, at = now() + 0.01) {
    s.g.gain.cancelScheduledValues(at); s.g.gain.setValueAtTime(s.level, at); s.g.gain.linearRampToValueAtTime(0, at + FADE);
    try { s.src.stop(at + FADE + 0.02); } catch {}
  }
  function fill(h, m) {
    if (h.dead) return;
    const first = !h.m;
    h.m = m; mix(); voice?.ask(h);
    if (first) setTimeout(() => chains(h), Math.max(0, (h.e.at - now() - 0.01) * 1000)); else if (h.e.at <= now()) chains(h);
    const heard = (t) => !(t.mute || (m.tracks.some((x) => x.solo) && !t.solo));
    for (const t of [...m.tracks].sort((a, b) => heard(b) - heard(a))) put(h, t);
  }
  // a track's source in a pass: crossed in where the pass stands. A newer
  // key that arrives while one is fetched is fetched next, never beside it
  const levelOf = (t) => (t.trim || 1) / (t.ref || 1); // its stem's fader undone, its sound's match put on
  async function put(h, t) {
    const had = h.srcs.get(t.id);
    if (!t.url) { if (had) { leave(had); h.srcs.delete(t.id); } return; }
    if (had?.url === t.url && had.level === levelOf(t) || byVoice(h, t.id) || h.busy.has(t.id)) return;
    let buf = ready.get(t.url);
    if (!buf) {
      h.busy.add(t.id);
      try { buf = await load(t.url); } catch { buf = null; }
      h.busy.delete(t.id);
      if (h.dead) return;
      const latest = h.m.tracks.find((x) => x.id === t.id);
      if (latest?.url !== t.url) { if (buf) play(h, t, buf); if (latest) put(h, latest); return; }
      if (!buf) { if (h.m.rev === rev) setTimeout(() => again(h), 400); return; } // (204: the song moved on; its own answer is due)
    }
    play(h, t, buf);
  }
  const again = (h) => { if (!h.dead) { h.m.rev = -1; manifest(h.e).then((m) => fill(h, m)).catch(() => {}); } };
  function play(h, t, buf) {
    if (h.dead || byVoice(h, t.id)) return;
    const old = h.srcs.get(t.id), e = h.e, at = Math.max(e.at, h.from, now() + 0.01), into = e.offset + at - e.at;
    if (into >= buf.duration - 0.01) return;
    const src = new AudioBufferSourceNode(ctx, { buffer: buf }), level = levelOf(t), g = new GainNode(ctx, { gain: 0 });
    src.connect(g).connect(track(t.id).in);
    if (old || into > e.offset + 1e-6 || h.from) { g.gain.setValueAtTime(0, at); g.gain.linearRampToValueAtTime(level, at + FADE); } else g.gain.setValueAtTime(level, 0);
    src.start(at, into);
    src.onended = () => g.disconnect();
    if (old) leave(old, at);
    h.srcs.set(t.id, { src, g, level, url: t.url });
  }

  // ---- the live voice ------------------------------------------------------------
  const frozen = () => new Set((store("synthlab.frozen") || "").split(",").filter(Boolean));
  // the synth track whose Sound or FX is open (songinsp.js; on the Mix page
  // the strip's own rack, mixer.js), unless ❄
  function opened() {
    const rack = $("mix-rack"), id = $("song-dock")?.dataset.track;
    if (rack) return rack.matches(":popover-open") ? rack.dataset : {};
    return id && $("song-drawer") && ["sound", "fx"].includes($("view")?.dataset.insp) ? { track: id, kind: $(`trk-${id}`)?.dataset.kind } : {};
  }
  const voiced = () => { const { track: id, kind } = opened(); return on && kind === "synth" && !frozen().has(id) ? id : ""; };
  let voice = null; // {tid, now (the score it plays), ask(h), begin(h), level(g), push(field, value), end()}
  const byVoice = (h, id) => voice?.tid === id && !!h.score?.live;
  function makeVoice(tid) {
    const l = { node: null }, pre = ctx.createGain(), lane = ctx.createGain(), post = ctx.createGain(), touched = new Map();
    let chain = null, upto = now(), count = 0;
    lane.connect(post).connect(track(tid).in);
    const v = {
      tid, now: null,
      level(g, trim = 1) { const x = Math.max(g, 1e-3); to(pre.gain, x); to(post.gain, trim / x); }, // a fader is before its chain
      push(field, value) {
        touched.set(field, performance.now());
        for (const h of handles) if (h.score?.live) h.score.patch[field] = value;
        l.node?.port.postMessage({ type: "mod", param: field, value });
      },
      // a pass's score, asked for as the pass is queued and after each edit
      async ask(h) {
        const run = (h.asks = (h.asks ?? 0) + 1);
        let got = null;
        try { got = await (await fetch(`/song/live/${encodeURIComponent(h.e.sid)}/${encodeURIComponent(tid)}/voice.json?p=${h.e.pass}`)).json(); } catch { return; }
        if (run !== h.asks || voice !== v || h.dead) return;
        const was = h.score, late = h.e.at <= now();
        h.score = got;
        if (got.live) {
          for (const [k, at] of touched) if (performance.now() - at < 500) got.patch[k] = was?.patch?.[k] ?? got.patch[k]; else touched.delete(k);
          l.node ??= S.live.voice();
          const src = h.srcs.get(tid);
          if (src) { leave(src, Math.max(now() + 0.01, h.e.at)); h.srcs.delete(tid); }
          if (late) { v.begin(h); if (!was?.live) hold(h); }
        } else { if (was?.live) quiet(); refill(tid); if (late) v.begin(h); }
        paint();
      },
      begin(h) { // its pass starts (or was edited while it sounds): the sound and its effects
        const s = (v.now = h.score);
        if (!s?.live) return;
        if (!l.wired) { l.wired = true; l.node.connect(pre); }
        l.node.port.postMessage({ type: "params", p: s.patch });
        S.live.feed(l, s.patch.sampler_live); S.live.feed(l, s.patch.piano_extras_live, "extras", "pex"); S.live.feed(l, s.patch.wt_live, "wtable", "wtb");
        try { chain = S.live.chain(chain, s.fx, pre, lane); } catch (e) { console.warn("live voice: its chain failed", e); }
        S.live.clocked(chain, h.e.at - h.e.offset, rampOf(h.e));
        if (!s.lanes["@level"]) to(lane.gain, 1);
        paint();
      },
      end() {
        clearInterval(timer); quiet();
        for (const h of handles) { h.score = null; h.asks = (h.asks ?? 0) + 1; }
        setTimeout(() => { S.live.unchain(chain, pre); S.live.dropNode(l.node); lane.disconnect(); post.disconnect(); }, 400);
      },
    };
    const quiet = () => l.node?.port.postMessage({ type: "allOff" });
    function note(s, ev, at, left) {
      const id = `song:${count++}`, p = ev.p ? { ...s.patch, ...ev.p } : s.events.some((x) => x.p) ? s.patch : undefined; // (a step's locks, and back)
      l.node.port.postMessage({ type: "noteOn", id, freq: ev.f, vel: ev.v, at, hold: true, fromFreq: ev.from, glideTime: ev.glide, mute: ev.mute, p });
      l.node.port.postMessage({ type: "noteOff", id, at: at + left });
    }
    const span = (h) => [h.e.at - h.e.offset, h.e.at + h.e.dur - h.e.offset];
    function hold(h) { // the notes already sounding where the voice takes over
      const [t0, stop] = span(h), t = Math.max(upto, now());
      if (t < stop) for (const ev of h.score.events) if (t0 + ev.t < t && t0 + ev.t + ev.d - t > 0.05) note(h.score, ev, t + 0.005, t0 + ev.t + ev.d - t);
    }
    const timer = setInterval(() => {
      const end = now() + AHEAD;
      for (const h of handles) {
        const s = h.score;
        if (!s?.live || h.dead) continue;
        const [t0, stop] = span(h), into = now() - t0;
        for (const ev of s.events) { const at = t0 + ev.t; if (at >= upto && at < end && at < stop && at >= h.e.at - 1e-3) note(s, ev, at, ev.d); }
        if (into < 0 || now() >= stop) continue;
        for (const [field, vals] of Object.entries(s.lanes)) { // its lanes, read along
          const x = vals[Math.min(vals.length - 1, Math.max(0, Math.round(into * s.lane_hz)))];
          if (field === "@level") to(lane.gain, x, 0.015); else l.node.port.postMessage({ type: "mod", param: field, value: x });
        }
      }
      upto = Math.max(upto, end);
    }, 25);
    return v;
  }
  const refill = (tid) => { for (const h of handles) { const t = h.m?.tracks.find((x) => x.id === tid); if (t) put(h, t); } };
  function choose() { // which track the live voice plays: asked after every swap and tab
    const tid = voiced();
    if (tid === (voice?.tid ?? "")) return paint();
    const was = voice;
    voice = null;
    if (was) { was.end(); refill(was.tid); }
    if (tid && ctx) { voice = makeVoice(tid); const t = desk?.tracks.find((x) => x.id === tid); if (t) voice.level(strip(t, desk.asked).gain, t.trim); for (const h of handles) if (h.m) voice.ask(h); }
    paint();
  }

  // ---- in and out ------------------------------------------------------------------
  let entering = null;
  async function start() { ctx = S.getCtx(); await S.live.start(null); nodes(); }
  // the first touch: the pass that plays is fetched, then crossed to
  function enter() {
    if (on || entering || !clock().playing) return entering;
    return (entering = (async () => {
      try {
        await Promise.all([start(), clock().whole()]);
        const e = clock().at?.(now());
        if (!e) return;
        const m = await manifest(e);
        const solo = m.tracks.some((t) => t.solo);
        await Promise.all(m.tracks.filter((t) => t.url && !t.mute && (!solo || t.solo)).map((t) => load(t.url).catch(() => {})));
        if (!clock().playing) return;
        on = true; clock().relive(); choose();
      } catch (err) { if (!err?.gone) S.toast?.(`The live mixer could not start: ${err?.message || err}`); } finally { entering = null; paint(); }
    })());
  }
  function off() { on = false; held = 0; choose(); paint(); }
  function leaveLive() { if (clock().playing) clock().unlive(); else off(); } // (song.js calls `off` once the mix is here)
  // song.js, before a pass of the song's first ▶ in live mode
  // It waits for its tracks, but not past START_WAIT for the last of them: one
  // still rendering (a song never played) joins where the pass stands (`put`)
  let begun = Promise.resolve(); // the first pass's own sources are all here
  async function prep(e) {
    await start(); on = true;
    const m = await manifest(e), solo = m.tracks.some((t) => t.solo), due = m.tracks.filter((t) => t.url && !t.mute && (!solo || t.solo));
    const jobs = due.map((t) => load(t.url)), all = begun = Promise.allSettled(jobs);
    await Promise.race([all, new Promise((r) => setTimeout(r, START_WAIT))]);
    await Promise.any(jobs).catch(() => {}); // (one track at least)
    const late = due.filter((t) => !ready.has(t.url)).map((t) => t.name);
    if (late.length) S.toast?.(`First play: ${late.join(", ")} still rendering, joining in a moment.`);
    choose(); paint();
  }
  function ended() { // ■ or ⏸ (song.js's silence): sources die with their bus
    const old = [...handles];
    handles.clear(); on = false; held = 0; choose(); paint();
    setTimeout(() => old.forEach((h) => h.stop()), 90); // (song.js fades their bus first)
  }
  // song.js asks before it needs a pass: its sources on their way (none after a ■:
  // they would hold up the next edit's own requests; and never before the
  // first pass has all of its own: they share the connections and the cores)
  function soon(e) { if (on && ctx) begun.then(() => manifest(e)).then((m) => m.tracks.forEach((t) => on && t.url && t.id !== voice?.tid && load(t.url).catch(() => {}))).catch(() => {}); }
  // an edit (song.js's refresh): every pass sounding or queued asks again
  function edited() {
    rev++;
    for (const h of [...handles]) if (h.e.at + h.e.dur > now()) manifest(h.e).then((m) => fill(h, m)).catch(() => {});
    setTimeout(forget, 4000);
  }

  // ---- the hand ------------------------------------------------------------------
  function touch(id, v) {
    if (!clock().playing) return;
    const h = hand.get(id) ?? { v: {}, at: 0 };
    if (v.sends) v = { ...v, sends: { ...h.v.sends, ...v.sends } };
    hand.set(id, { v: { ...h.v, ...v }, at: performance.now() });
    if (on) mix(); else enter();
  }
  // a strip's controls name themselves: data-live="gain|pan|send:<return>"
  // under [data-strip] / [data-return], on a track head as on the Mix view
  const stripOf = (el) => { const s = el.closest("[data-strip], [data-return]"); return s && (s.dataset.strip || s.dataset.return); };
  document.addEventListener("input", (e) => {
    const el = e.target, what = el.dataset?.live, id = what && stripOf(el), x = Number(el.value);
    if (!id || !Number.isFinite(x)) return;
    touch(id, what.startsWith("send:") ? { sends: { [what.slice(5)]: x } } : { [what]: x });
  }, true);
  document.addEventListener("click", (e) => {
    const b = e.target.closest?.("[data-live-toggle]"), id = b && stripOf(b);
    if (id) touch(id, { [b.dataset.liveToggle]: b.getAttribute("aria-pressed") !== "true" });
    const f = e.target.closest?.("[data-freeze]")?.dataset.freeze;
    if (f) { const set = frozen(); set.delete(f) || set.add(f); store("synthlab.frozen", [...set].join(",")); choose(); }
    if (e.target.closest?.("#song-live")) {
      pinned = !(on || pinned); store("synthlab.songLive", pinned ? "1" : "0");
      if (pinned) enter(); else if (on) leaveLive();
      paint();
    }
  }, true);
  // the sound dock's knobs, as they turn: its page posts them on its own
  // time, and the voice hears them now
  function knobs(frame) {
    const doc = frame.contentDocument, w = frame.contentWindow;
    if (!doc || doc.liveKnobs) return;
    doc.liveKnobs = true;
    doc.addEventListener("input", (e) => {
      const el = e.target;
      if (!el.id?.startsWith("p-") || el.type !== "range") return;
      if (!on) { enter(); return; }
      const x = el.dataset.log ? w.synthlab.logVal(el) : Number(el.value);
      if (Number.isFinite(x)) voice?.push(el.id.slice(2), x);
    });
  }
  function wire() {
    const f = document.querySelector("#song-dock .dock-frame");
    if (f && !f.liveWired) { f.liveWired = true; f.addEventListener("load", () => knobs(f)); if (f.contentDocument?.readyState === "complete") knobs(f); }
    choose();
  }

  // ---- what the page shows ---------------------------------------------------------
  function paint() {
    const b = $("song-live"), ice = frozen();
    if (b) {
      b.setAttribute("aria-pressed", String(on || pinned)); b.classList.toggle("playing", on);
      const off = [...new Set([...(desk?.master.offline ?? []), ...(desk?.returns.flatMap((r) => r.offline) ?? [])])];
      b.title = on ? `Playing live: every track on its own through this page's mixer, so a fader, a knob or a note is heard at once.${off.length ? ` Not heard live: ${off.join(", ").replaceAll("_", " ")} (the export has it).` : ""} Click for the finished mix.`
        : "Play the song live: every track on its own, each move heard at once. It turns itself on when you touch something while the song plays.";
    }
    for (const x of document.querySelectorAll("[data-freeze]")) x.setAttribute("aria-pressed", String(ice.has(x.dataset.freeze)));
    for (const tr of document.querySelectorAll(".arr-track")) {
      const id = tr.id.slice(4);
      tr.toggleAttribute("data-voiced", !!voice?.now?.live && voice.tid === id); tr.toggleAttribute("data-frozen", ice.has(id));
    }
    const say = $("insp-live") ?? $("mix-rack-live");
    if (say) {
      const id = opened().track ?? $("song-dock")?.dataset.track, rendered = "It plays its render: a change is heard about a second later";
      const txt = !clock().playing ? "" : voice?.now?.live ? "live: heard as you turn it" : voice?.now?.why ? `rendered: ${voice.now.why}` : ice.has(id) ? "❄ frozen: it plays its render" : "";
      if (say.textContent !== txt) { say.textContent = txt; say.title = voice?.now?.why ? rendered : ""; }
    }
    if (on) meters ||= requestAnimationFrame(draw);
  }
  // the meters, ~30 a second, only while live plays
  let meters = 0, drawn = 0;
  const wave = new Float32Array(1024);
  function draw(t) {
    meters = 0;
    if (!on || !graph) { // each meter back to its page's own drawing (mixer.js asks its levels again)
      document.querySelectorAll("[data-meter].live").forEach((m) => { m.classList.remove("live"); S.meterPut?.(m, "--level", null); S.meterPut?.(m, "--peak", 0); });
      document.dispatchEvent(new Event("synthlab:liveoff"));
      return;
    }
    meters = requestAnimationFrame(draw);
    if (t - drawn < 32) return;
    drawn = t;
    for (const el of document.querySelectorAll("[data-meter]")) {
      const n = graph.tracks.get(el.dataset.meter) ?? graph.returns.get(el.dataset.meter);
      if (!n) continue;
      const k = n.meter;
      if (k.read !== t) {
        k.read = t; k.an.getFloatTimeDomainData(wave);
        let pk = 0;
        for (let i = 0; i < wave.length; i++) pk = Math.max(pk, Math.abs(wave[i]));
        k.pk = Math.max(pk, k.pk * 0.86); if (k.pk < 1e-3) k.pk = 0;
        if (k.pk >= k.held || t - k.at > 1200) { k.held = k.pk; k.at = t; }
      }
      el.classList.add("live");
      S.meterPut(el, "--level", k.pk); S.meterPut(el, "--peak", k.held);
      el.classList.toggle("clipped", k.held >= 1);
    }
  }

  // while the finished mix plays, what a touch will need is fetched quietly
  setInterval(() => {
    const c = clock();
    if (on || entering || !c.playing || !c.plan || c.plan.head || document.hidden) return;
    const t = S.getCtx().currentTime, e = c.at(t);
    if (!e || known(e)?.rev === rev && warm === rev + e.sid) return;
    warm = rev + e.sid;
    manifest(e).then(async (m) => { for (const x of m.tracks) if (x.url && !on && clock().playing) await load(x.url).catch(() => {}); forget(); }).catch(() => {});
  }, 1500);
  document.addEventListener("htmx:after:settle", wire);
  document.addEventListener("synthlab:insp", wire);
  document.addEventListener("toggle", (e) => { if (e.target.id === "mix-rack") wire(); }, true); // (the Mix page's rack opened or shut)
  document.addEventListener("DOMContentLoaded", () => { wire(); paint(); });
  Object.assign(S, { songLive: { pass, soon, prep, ended, edited, enter, off, get on() { return on; }, get pinned() { return pinned; } } });
})();
