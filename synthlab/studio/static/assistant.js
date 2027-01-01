// synthlab/studio/static/assistant.js
// The Assistant (fragments/assistant.html, in base.html; the chat itself is
// the region #assistant-log, the server's).
// - Open or shut is <html data-ai="open"> and the cookie `ai`, which the
//   server reads for the first paint; the page's canvases re-fit.
// - What a request is about: on Song the open block, else the selected
//   section, which ride the form as "here" and "it"; on Synths the sound.
// - A request shows at once, over three dots, until the server's own chat
//   replaces it; refused, its words go back in the box.
// - Enter sends, Shift+Enter is a new line, Up in an empty box brings the
//   last request back, Esc shuts the panel.
// - The microphone is the browser's own speech recognition.
// Budget: <= 130 code lines.
(() => {
  "use strict";
  const S = (window.synthlab ??= {}), root = document.documentElement;
  if (typeof document === "undefined") return;
  const $ = (id) => document.getElementById(id), view = () => $("view")?.dataset.view;
  const SAYS = {
    song: ["A rolling bassline under the drop", "Your notes and names may go to Gemini, never the audio"],
    editor: ["Darker and wider, with more movement", "Its settings and a two-second clip go to Gemini"],
  };
  const Speech = window.SpeechRecognition || window.webkitSpeechRecognition;
  let last = "", from = null, hear = null;

  function open(on) {
    if (on) { root.dataset.ai = "open"; from = document.activeElement; } else delete root.dataset.ai;
    document.cookie = `ai=${on ? "open" : ""}; max-age=${on ? 31536000 : 0}; path=/; samesite=lax`;
    paint();
    window.dispatchEvent(new Event("synthlab-geometry"));
    if (on) { $("ai-text").focus(); foot(); } else if (from?.isConnected) from.focus();
  }
  const isOpen = () => root.dataset.ai === "open";
  const foot = () => { const log = $("assistant-log"); if (log) log.scrollTop = log.scrollHeight; };

  function set(el, key, value) { if (el && el[key] !== value) el[key] = value; }
  const text = (el, sel) => el?.querySelector(sel)?.textContent.trim() || "";
  function about() {
    if (view() !== "song") return [text($("sound-id"), ".sid-name"), text($("sound-id"), ".sid-meta")].filter(Boolean).join(", ");
    const td = S.songGrid?.cursor(), here = td && S.songGrid.at(td), sid = S.songClock?.().sel || here?.section_id || "";
    const tid = (here?.section_id === sid && here?.track_id) || "";
    set($("ai-section"), "value", sid); set($("ai-track"), "value", tid);
    return [text($(`trk-${tid}`), ".track-name"), text($(`sec-${sid}`), ".section-name")].filter(Boolean).join(", ") || "The whole song";
  }
  const page = () => { if (view()) set(root.dataset, "page", view()); }; // what the styles read: this panel's page or not
  function paint() {
    page();
    const says = SAYS[view()], box = $("ai-text");
    for (const b of document.querySelectorAll("[data-ai-toggle]:not(.ai-head *)")) set(b, "ariaPressed", String(isOpen()));
    set($("ai-mic"), "hidden", !Speech); // (a whole-page morph puts the server's `hidden` back)
    if (!says || !isOpen() || !box) return;
    set($("ai-about"), "textContent", about());
    set(box, "placeholder", says[0]); set($("ai-privacy"), "textContent", says[1]);
  }

  // ---- asking --------------------------------------------------------------
  function ask(words, again = false) {
    $("ai-text").value = words;
    $("ai-again").value = again ? "1" : "";
    $("ai-form").requestSubmit();
  }
  function pending(words) {
    const log = $("assistant-log"), box = Object.assign(document.createElement("div"), { className: "ai-turn ai-wait", id: "ai-wait" });
    const me = Object.assign(document.createElement("p"), { className: "ai-me", textContent: words });
    const dots = Object.assign(document.createElement("p"), { className: "ai-dots", ariaLabel: "Working on it" });
    dots.append(...[0, 1, 2].map(() => document.createElement("i")));
    box.append(me, dots);
    (log.querySelector(".ai-turns") || log).append(box);
    log.dataset.waiting = "";
    foot();
  }
  const settled = () => { $("ai-wait")?.remove(); const log = $("assistant-log"); if (log) delete log.dataset.waiting; };
  document.addEventListener("submit", (e) => {
    if (e.target.id !== "ai-form") return;
    const box = $("ai-text"), words = box.value.trim();
    if (!words || $("ai-wait")) { e.preventDefault(); e.stopImmediatePropagation(); return; }
    about();
    last = words;
  }, true);
  document.addEventListener("htmx:before:request", (e) => {
    if (e.target.id !== "ai-form") return;
    pending(last); $("ai-text").value = ""; $("ai-again").value = "";
  });
  document.addEventListener("htmx:finally:request", (e) => {
    if (e.target.id !== "ai-form") return;
    settled();
    const status = e.detail?.ctx?.response?.status;
    if ((!status || status >= 400) && !$("ai-text").value) $("ai-text").value = last;
    foot();
  });

  // ---- the microphone --------------------------------------------------------
  function listen() {
    if (hear) return void hear.stop();
    const box = $("ai-text"), before = box.value;
    hear = Object.assign(new Speech(), { interimResults: true, lang: navigator.language });
    $("ai-mic").ariaPressed = "true";
    hear.onresult = (e) => { box.value = [before, [...e.results].map((r) => r[0].transcript).join("")].filter(Boolean).join(" ").slice(0, 400); };
    hear.onend = () => { hear = null; $("ai-mic").ariaPressed = "false"; box.focus(); };
    hear.onerror = (e) => { if (e.error === "not-allowed") S.toast?.("The browser was not allowed to use the microphone."); };
    hear.start();
  }

  document.addEventListener("click", (e) => {
    const b = e.target.closest?.("[data-ai-toggle], [data-ai-open], [data-ai-say], [data-ai-again], #ai-mic");
    if (!b) return;
    if (b.id === "ai-mic") listen();
    else if ("aiSay" in b.dataset) ask(b.dataset.aiSay);
    else if ("aiAgain" in b.dataset) ask(b.dataset.aiAgain, true);
    else open("aiOpen" in b.dataset || !isOpen());
  });
  document.addEventListener("keydown", (e) => {
    if (!e.target.closest?.("#assistant")) return;
    const box = e.target.id === "ai-text" && e.target;
    if (e.key === "Escape" && !e.defaultPrevented && !document.querySelector("#assistant [popover]:popover-open")) open(false);
    else if (box && e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); $("ai-form").requestSubmit(); }
    else if (box && e.key === "ArrowUp" && !box.value && last) { e.preventDefault(); box.value = last; }
  });
  document.addEventListener("focusin", (e) => { if (isOpen() && e.target.closest?.("#assistant, #song-arranger")) paint(); });
  document.addEventListener("pointerup", () => { if (isOpen()) setTimeout(paint); });
  document.addEventListener("htmx:after:swap", page);
  document.addEventListener("htmx:after:settle", paint);
  addEventListener("DOMContentLoaded", () => { paint(); foot(); });
  S.assistant = { open, ask };
})();
