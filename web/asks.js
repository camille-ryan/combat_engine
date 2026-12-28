// When a power that answers something asks first: use it, ask, or leave it. On the
// question, in a box of its own, and in the log. The server sorts the cases. #2447.

import { div } from "./dom.js";

const SAID = [["use", "Use it"], ["ask", "Ask me"], ["leave", "Leave it"]];

/** Three buttons for one case. `send` gets `{actor, power, line, said}`. */
function choice(actor, power, line, send) {
  const row = div("asks-choice");
  row.setAttribute("role", "group");
  row.setAttribute("aria-label", line.says);
  for (const [said, words] of SAID) {
    const b = document.createElement("button");
    b.type = "button";
    b.textContent = words;
    b.className = `asks-${said}`;
    b.setAttribute("aria-pressed", String(line.said === said));
    b.addEventListener("click", () => line.said !== said && send({ actor, power, line: line.line, said }));
    row.appendChild(b);
  }
  return row;
}

/** Under a question: what to do the next time this happens. */
export function nextTime({ actor, power, line, next }, send) {
  const row = div("asks-next");
  row.append(div("asks-says", `Next time ${next}:`), choice(actor, power, line, send));
  return row;
}

let box = null;
let shown = "";

function fill(habits, send) {
  const head = div("gear-head");
  const title = document.createElement("h2");
  title.textContent = "When to ask";
  const shut = document.createElement("button");
  shut.type = "button";
  shut.className = "hero-gear";
  shut.textContent = "Close";
  shut.addEventListener("click", () => box.close());
  head.append(title, shut);
  const open = new Set([...box.querySelectorAll("details[open]")].map((d) => d.dataset.power));
  const powers = habits.map((h) => {
    const one = document.createElement("details");
    one.dataset.power = h.power;
    one.open = open.has(h.power) || h.name === shown || habits.length === 1;
    const name = document.createElement("summary");
    name.textContent = h.name;
    one.append(name, ...h.lists.map((list) => {
      const part = div("asks-list");
      part.append(div("asks-title", list.title), ...list.lines.map((line) => {
        const row = div("asks-line");
        row.append(div("asks-says", line.says), choice(h.actor, h.power, line, send));
        return row;
      }));
      return part;
    }));
    return one;
  });
  const top = box.scrollTop;
  box.replaceChildren(head, div("asks-about", "Whom or where a power is aimed is still asked."), ...powers);
  box.scrollTop = top;
}

/** Open the box, at one power or at the list of them. */
export function openAsks(habits, name, send) {
  if (!box) {
    box = document.createElement("dialog");
    box.className = "gear-box asks-box";
    document.body.appendChild(box);
  }
  box.replaceChildren();
  shown = name;
  fill(habits, send);
  shown = "";
  if (!box.open) box.showModal();
  [...box.querySelectorAll("details")].find((d) => d.open)?.scrollIntoView({ block: "nearest" });
}

/** The state came again: an open box shows what is so. It shuts once the hero is not in hand. */
export function redrawAsks(habits, send) {
  if (!box?.open) return;
  if (habits.length) fill(habits, send);
  else box.close();
}

/** What went off, or stayed quiet, by itself. A press asks next time. */
export function askNext(about, send) {
  const b = document.createElement("button");
  b.type = "button";
  b.className = "asks-again";
  b.textContent = "Ask me next time";
  b.addEventListener("click", async () => {
    b.disabled = true;
    if (await send({ ...about, said: "ask" })) b.textContent = "It will ask";
    else b.disabled = false;
  });
  return b;
}
