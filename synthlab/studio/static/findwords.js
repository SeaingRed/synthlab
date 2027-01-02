// synthlab/studio/static/findwords.js
// What a search box means, in every list: each word typed must be found.
// A word is found where a word starts ("ep" is no "deep", "24" no "124");
// one of four letters or more anywhere. Case, hyphens and brackets do not
// count ("lo-fi" is lo and fi). Six lists had their own copy, and only the
// Sounds dock's knew about short words.
//   S.words.of(text)            the words of a query
//   S.words.in(text, words)     are they all in this text?
//   S.words.rows(id, rows, words, more)   a list whose rows carry
//     `data-find`, filtered by one style rule (#id) so a redraw comes back
//     filtered; `more`: selectors a row must match as well. -> {shown, all}
//   S.words.attr(name, value)   such a selector, quoted
// Budget: <= 30 code lines.
(() => {
  "use strict";
  const S = (globalThis.window ??= globalThis).synthlab ??= {};
  const GAPS = [" ", "-", "_", "("]; // what a word may start after
  const clean = (s) => String(s ?? "").toLowerCase().replace(/[-_()\s]+/g, " ").trim();
  const quote = (s) => `"${s.replace(/["\\]/g, "\\$&")}"`;
  const long = (w) => w.length > 3;
  const has = (text, w) => text.startsWith(w) || text.includes(" " + w) || (long(w) && text.includes(w));
  // the same rule as a selector
  const rule = (w) => (long(w) ? `[data-find*=${quote(w)}]` : `:is([data-find^=${quote(w)}], ${GAPS.map((g) => `[data-find*=${quote(g + w)}]`).join(", ")})`);
  const attr = (name, value, op = "=") => `[${name}${op}${quote(value)}]`;
  function rows(id, sel, words, more = []) {
    const need = [...words.map(rule), ...more];
    const style = document.getElementById(id) || document.head.appendChild(Object.assign(document.createElement("style"), { id }));
    style.textContent = need.length ? need.map((n) => `${sel}:not(${n})`).join(",") + " { display: none; }" : "";
    const all = [...document.querySelectorAll(sel)];
    return { all: all.length, shown: need.length ? all.filter((r) => need.every((n) => r.matches(n))).length : all.length };
  }
  S.words = { of: (q) => clean(q).split(" ").filter(Boolean), in: (text, words) => { const t = clean(text); return words.every((w) => has(t, w)); }, rows, attr };
})();
