// synthlab/studio/static/soundkeys.js
// A saved sound keeps how it was played: the keys settings — Room, strum,
// human, typing velocity, hold, what each key plays, the guitar shape — go with Save sound…
// (the form's `keys`; the preset's .meta.json) and come back when it is
// loaded (`sound-keys`, service/browse.py `adopt`), while the switch beside
// Monitor (#keys-recall, kept per browser: synthlab.keysRecall) is lit. Each
// is put back through its own control, so its own island hears it and keeps
// it. A sound with none (shipped, or saved before this) leaves the keys be.
// Budget: <= 46 code lines.
(() => {
  "use strict";
  const KEY = "synthlab.keysRecall", $ = (id) => document.getElementById(id);
  const on = () => localStorage.getItem(KEY) !== "0";
  const held = () => $("hold-toggle")?.getAttribute("aria-pressed") === "true";
  const show = () => $("keys-recall")?.setAttribute("aria-pressed", String(on()));
  const now = () => ({
    room: Number($("space")?.value || 0), strum: Number($("kbd-strum")?.value || 0),
    human: Number($("kbd-human")?.value || 0), vel: Number($("kbd-vel")?.value || 1),
    hold: held(), plays: window.synthlab.plays?.get() || "note", guitar: window.synthlab.guitar?.shape() || "", voicing: window.synthlab.chordKeys?.get().replace(/^g:.*/, "") || "",
  });
  // a slider or a menu, told as a hand tells it (its fill too: a range's --fill is its place)
  function put(id, value, type) {
    const el = $(id);
    if (!el || Number(el.value) === value) return;
    el.value = String(value);
    if (el.type === "range") el.style.setProperty("--fill", `${((el.value - el.min) / (el.max - el.min)) * 100}%`);
    el.dispatchEvent(new Event(type, { bubbles: true }));
  }
  document.addEventListener("sound-keys", (e) => {
    const k = e.detail;
    if (!on() || !k || !("plays" in k)) return;
    put("space", k.room, "input"); put("kbd-strum", k.strum, "input"); put("kbd-human", k.human, "input");
    put("kbd-vel", k.vel, "change");
    if (held() !== k.hold) $("hold-toggle")?.click();
    if (window.synthlab.plays?.get() !== k.plays) window.synthlab.plays?.set(k.plays);
    window.synthlab.chordKeys?.set(k.guitar ? `g:${k.guitar}` : k.voicing || "");
  });
  document.addEventListener("htmx:config:request", (e) => {
    const { sourceElement: el, request } = e.detail.ctx;
    if (el?.closest?.("#save-dialog")) request.body?.set?.("keys", JSON.stringify(now()));
  });
  document.addEventListener("click", (e) => {
    if (!e.target.closest?.("#keys-recall")) return;
    localStorage.setItem(KEY, on() ? "0" : "1");
    show();
  });
  document.addEventListener("DOMContentLoaded", show);
  document.addEventListener("htmx:after:settle", show);
})();
