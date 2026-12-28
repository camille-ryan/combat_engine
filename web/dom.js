// dom.js — the two element helpers every panel builds out of, and `refusal`,
// which turns a failed request into a sentence.
//
// Here rather than in app.js because the hover card (card.js) builds elements
// too, and two copies of `div` is the sort of duplication that drifts one
// `textContent` into an `innerHTML`. It is a shorthand, not a framework.

/** A div with an optional class and optional text. Text, never markup. */
export function div(cls, text) {
  const d = document.createElement("div");
  if (cls) d.className = cls;
  if (text !== undefined && text !== null) d.textContent = String(text);
  return d;
}

/** Empty a node. */
export function clear(node) {
  while (node.firstChild) node.removeChild(node.firstChild);
}

/** Why the server said no: its own sentence when it wrote one, else the code. */
export async function refusal(res, url) {
  const { detail } = await res.json().catch(() => ({}));
  return typeof detail === "string" ? detail : `${res.status} ${res.statusText} — ${url}`;
}

/** "sunken-mill" is a file. "Sunken mill" is an adventure. */
export function bookName(id) {
  const words = id.replaceAll("-", " ");
  return words[0].toUpperCase() + words.slice(1);
}
