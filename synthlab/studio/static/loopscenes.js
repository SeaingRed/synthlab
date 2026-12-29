// synthlab/studio/static/loopscenes.js
// The looper's scenes (looper.js; docs synths.md, "Scenes"): a scene is the
// whole mix — which loops play, and each one's level, sound and way of
// playing — not only what is on.
// - One is current. What is changed while it is belongs to it: it is written
//   down when another takes over (`keep`), so nothing has to be saved. Every
//   loop stopped is a pause, not a change to the scene.
// - "+ Scene" starts the next as a copy of the current one; a press on a scene
//   brings all of it in on the next bar line (`S.looper.launch`).
// - A slot cleared leaves every scene (`forget`, whose answer puts it back);
//   the saved boards hold them (`all` / `load`, an older board's too: those
//   knew only what was on).
// Budget: <= 90 code lines.

(() => {
  "use strict";
  const S = (window.synthlab ??= {}), MAX = 24;
  let list = [], cur = -1, due = 0;
  const copy = (x) => JSON.parse(JSON.stringify(x));
  const strip = () => document.getElementById("looper-scenes");
  function keep() {
    const scene = list[cur];
    if (!scene) return;
    const now = S.looper.mix();
    Object.assign(scene, now, now.on.some(Boolean) ? {} : { on: scene.on });
  }
  function name() {
    for (let n = 1; ; n++) if (!list.some((x) => x.name === `Scene ${n}`)) return `Scene ${n}`;
  }
  function add() {
    if (list.length >= MAX) return S.toast?.(`A set holds ${MAX} scenes: remove one first.`);
    keep();
    const from = list[cur] || S.looper.mix();
    if (!from.on.some(Boolean)) return S.toast?.("Play the loops this scene should hold first.");
    list.push({ ...copy(from), name: name() });
    cur = list.length - 1; due = 0;
    S.toast?.(cur ? `${list[cur].name} starts as a copy: what you change now is its own.` : `${list[cur].name} keeps this mix, and what you change while it is on.`);
  }
  async function go(i) {
    if (!list[i]) return;
    keep();
    const scene = list[i], at = await S.looper.launch(scene);
    if (at == null) return S.toast?.("Finish the take first, then change scene.");
    cur = list.indexOf(scene); due = at;
  }
  function rename() {
    if (!list[cur]) return;
    const said = prompt("Scene name (Intro, Verse, Chorus…)", list[cur].name)?.trim().slice(0, 24);
    if (said) list[cur].name = said;
  }
  async function remove() {
    const scene = list[cur];
    if (!scene || !(await S.ask(`Remove “${scene.name}”? Its loops stay in their slots.`, strip()))) return;
    list = list.filter((x) => x !== scene); cur = -1;
  }
  function forget(i) {
    const was = list.map((x) => [x, x.on[i], x.slots?.[i]]);
    for (const x of list) { x.on[i] = false; if (x.slots) x.slots[i] = null; }
    return () => { for (const [x, on, slot] of was) { x.on[i] = on; if (x.slots) x.slots[i] = slot; } };
  }
  function load(saved) {
    list = (saved || []).slice(0, MAX).map(([n, x]) => ({ ...copy(Array.isArray(x) ? { on: x, slots: null, solo: "" } : x), name: String(n) }));
    cur = -1; due = 0;
  }
  function all() {
    keep();
    return list.map(({ name: n, ...rest }) => [n, copy(rest)]);
  }
  function paint(now) {
    const box = strip(), sig = JSON.stringify([list.map((x) => x.name), cur, now < due]);
    if (!box || box.dataset.sig === sig) return;
    box.dataset.sig = sig;
    box.replaceChildren(...list.map((x, i) => {
      const b = Object.assign(document.createElement("button"), { type: "button", className: "btn btn-s looper-scene", textContent: x.name, title: `“${x.name}” from the next bar line: its loops, levels, sound and way of playing` });
      b.dataset.scene = i;
      b.setAttribute("aria-pressed", i === cur);
      if (i === cur && now < due) b.dataset.queued = "";
      return b;
    }));
    for (const b of document.querySelectorAll('#looper [data-scenes="rename"], #looper [data-scenes="remove"]')) b.hidden = cur < 0;
  }
  document.addEventListener("click", async (e) => {
    const b = e.target.closest?.("#looper :is([data-scene], [data-scenes])");
    if (!b) return;
    b.blur(); // Space stays the looper's
    if (b.dataset.scene) await go(+b.dataset.scene);
    else await { add, rename, remove }[b.dataset.scenes]();
    S.looper.paint();
  });
  S.loopScenes = { all, load, forget, paint, clear: () => load([]), current: () => list[cur]?.name || "" };
})();
