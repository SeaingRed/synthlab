// synthlab/studio/static/songask.js
// The Song page's chat bar (fragments/song_ask.html, POST /song/ask).
// - What is selected on the timeline (the open block, else the selected
//   section) rides the form as "here" and is named in the bar.
// - `song-asked`: what was done, under the bar, with ⚄ Another (the same
//   words again, the last answer taken back first) and ↶ Undo; it goes when
//   ✕, Esc or the next request says so. The part plays by itself
//   (`song-autoplay`, song.js).
// - ↑ in the empty bar brings the last request back to edit.
// Budget: <= 75 code lines.
(() => {
  "use strict";
  const S = (window.synthlab ??= {});
  if (typeof document === "undefined") return;
  const $ = (id) => document.getElementById(id);
  let last = "";

  function place() {
    const form = $("song-ask");
    if (!form) return;
    const td = S.songGrid.cursor(), here = td && S.songGrid.at(td), sid = S.songClock?.().sel || here?.section_id || "", tid = (here?.section_id === sid && here?.track_id) || "";
    if ($("ask-section").value !== sid) $("ask-section").value = sid;
    if ($("ask-track").value !== tid) $("ask-track").value = tid;
    const name = (el, sel) => el?.querySelector(sel)?.textContent.trim() || "";
    const at = [name($(`sec-${sid}`), ".section-name"), name($(`trk-${tid}`), ".track-name")].filter(Boolean).join(" · ") || "whole song";
    if ($("ask-at").textContent !== at) $("ask-at").textContent = at;
    form.hidden = !document.querySelector(".arr-section");
  }

  const button = (word, tip, fn, cls = "") => {
    const b = Object.assign(document.createElement("button"), { type: "button", className: `btn btn-s ${cls}`, textContent: word, title: tip });
    b.addEventListener("click", fn);
    return b;
  };
  const shut = () => { if ($("ask-said")) $("ask-said").hidden = true; };
  function send(again) {
    $("ask-again").value = again ? "1" : "";
    $("song-ask").requestSubmit();
  }

  document.addEventListener("song-asked", (e) => {
    const box = $("ask-said"), d = e.detail || {};
    if (!box) return;
    last = d.q || last;
    const p = (text, cls) => Object.assign(document.createElement("p"), { textContent: text, className: cls });
    const lines = [...(d.reply ? [p(d.reply, "ask-reply")] : []), ...(d.said || []).map((x) => p(x, "ask-did")), ...(d.note ? [p(d.note, "ask-note")] : [])];
    const row = Object.assign(document.createElement("div"), { className: "ask-do" });
    if (d.said?.length) row.append(
      button("⚄ Another", "The same words again: this one is taken back first", () => { $("ask-q").value = last; send(true); }),
      button("↶ Undo", "Take it back (Ctrl+Z)", () => { $("song-undo")?.click(); shut(); }));
    row.append(button("✕", "Close this", shut, "btn-icon btn-ghost"));
    box.replaceChildren(...lines, row);
    box.hidden = false;
    $("ask-q").value = "";
  });
  document.addEventListener("submit", (e) => { if (e.target.id === "song-ask") { place(); if (e.submitter) $("ask-again").value = ""; } }, true);
  document.addEventListener("keydown", (e) => {
    if (e.target.id !== "ask-q") return;
    if (e.key === "Escape") { shut(); e.target.blur(); }
    else if (e.key === "Enter") $("ask-again").value = "";
    else if (e.key === "ArrowUp" && !e.target.value && last) { e.preventDefault(); e.target.value = last; }
  });
  document.addEventListener("click", (e) => { if (e.target.closest?.(".ask-mark")) $("ask-q").focus(); });
  document.addEventListener("focusin", (e) => { if (e.target.closest?.("#song-ask, #song-arranger")) place(); });
  document.addEventListener("pointerup", () => setTimeout(place));
  document.addEventListener("htmx:after:settle", place);
  addEventListener("DOMContentLoaded", place);
})();
