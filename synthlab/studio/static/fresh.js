// synthlab/studio/static/fresh.js
// Reset everything (the Layout menu; POST /session/reset) and its way back:
// the browser's half. The server puts the session back to a new one's; every
// setting this browser keeps — layouts, theme, keys, typing rows, arp, room,
// recording, decks, MIDI map: any `synthlab…` key, and the page's cookies —
// goes here, set aside first (`synthlab.before`) so Undo can put it back.
//   - The answer says `studio-fresh` ("reset" | "undo"): the cookies move at
//     once (the server draws by them) and the page loads again. The keys move
//     at the start of that load, before any island runs: one that writes its
//     state as the page goes would write the old one back.
//   - Kept through both: `KEEP`, the looper's saved boards (work, not a
//     setting) and the flight recorder's mark.
//   - `html[data-before]`: there is a reset to undo (its row in the menu).
// Loaded WITHOUT defer, before colours.js: the first paint is the default's.
// Budget: <= 40 code lines.

(() => {
  "use strict";
  const FLAG = "synthlab.fresh", BEFORE = "synthlab.before", COOKIES = ["theme", "density", "pen", "clips", "hub_item", "synthlab_style"];
  const KEEP = /^synthlab\.(looper\.boards|flight|before)/;
  const held = () => { try { return JSON.parse(localStorage.getItem(BEFORE)) || null; } catch { return null; } };
  const cookie = (k, v) => { document.cookie = `${k}=${v ?? ""}; max-age=${v == null ? 0 : 31536000}; path=/; samesite=lax`; };
  const cookies = () => Object.fromEntries(document.cookie.split("; ").map((c) => c.split("=")).filter(([k]) => COOKIES.includes(k)));
  try {
    const { how, jar } = JSON.parse(sessionStorage.getItem(FLAG) || "{}");
    if (how) {
      sessionStorage.clear();
      const back = held(), now = Object.entries(localStorage).filter(([k]) => k.startsWith("synthlab") && !KEEP.test(k));
      for (const [k] of now) localStorage.removeItem(k);
      localStorage.removeItem(BEFORE);
      if (how === "undo") for (const [k, v] of Object.entries(back?.keys || {})) localStorage.setItem(k, v);
      else localStorage.setItem(BEFORE, JSON.stringify({ keys: Object.fromEntries(now), jar }));
    }
    document.documentElement.toggleAttribute("data-before", !!held());
  } catch { /* storage refused: there is nothing kept to reset */ }
  document.addEventListener("studio-fresh", (e) => {
    const how = e.detail?.value ?? e.detail, jar = cookies(), back = how === "undo" ? held()?.jar || {} : {};
    for (const k of COOKIES) cookie(k, back[k]);
    try { sessionStorage.setItem(FLAG, JSON.stringify({ how, jar })); } catch { /* the page alone */ }
    location.reload();
  });
})();
