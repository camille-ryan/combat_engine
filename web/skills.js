// The party's skills, each with whoever is best at it. #2402. One list for every page
// that shows it: it says what a hero can do, and never what a scene asks for.

import { hideCard, showCardAbove } from "./card.js";
import { div } from "./dom.js";

const capital = (text) => text[0].toUpperCase() + text.slice(1);
export const signed = (n) => `${n < 0 ? "\u2212" : "+"}${Math.abs(n)}`;

const names = (some) => some.map((one) => one.who).join(" and ");

/** Everybody's score, and why one of them can't use it now. */
function everybody(row) {
  const card = div("card-body");
  const head = div("card-head");
  head.append(div("card-name", capital(row.ref)));
  card.append(head);
  for (const { who, bonus, why } of row.each) card.append(div("", `${capital(who)} ${signed(bonus)}${why ? `. ${why}` : ""}`));
  if (row.untrained) card.append(div("card-reason", "Nobody is trained in it."));
  return card;
}

/** What a row says under the skill's name. `you` is the hero being made or gaining a level. */
function says(row) {
  if (row.why) return row.why;
  const best = row.best.length ? `${names(row.best)} ${signed(row.best[0].bonus)}` : "";
  if (row.you === undefined) return best || "nobody";
  return [`This hero ${signed(row.you)}`, best].filter(Boolean).join(", ");
}

/** What the party has nobody for, in one line. */
export function drawLacks(line, lacks) {
  line.hidden = !lacks.length;
  line.textContent = lacks.length ? `Your party has ${lacks.join(", ")}.`.replace(/, (?=[^,]*$)/, ", and ") : "";
}

/** Draw `rows` into `box`. `pick(row)` is a press on one that is still open. */
export function drawSkillList(box, rows, pick = null) {
  const now = JSON.stringify([rows, Boolean(pick)]);
  if (box.dataset.now === now) return;
  box.dataset.now = now;
  box.replaceChildren(...rows.map((row) => {
    const el = document.createElement(pick ? "button" : "div");
    el.className = `skill${row.why ? " skill-used" : ""}`;
    el.dataset.skill = row.ref;
    const name = document.createElement("b");
    name.textContent = capital(row.ref);
    const what = document.createElement("span");
    what.textContent = says(row);
    el.append(name, what);
    if (row.untrained) el.append(div("skill-gap", "Nobody is trained"));
    if (row.up) el.append(div("skill-up", `\u25b2 ${row.up} better for the party`));
    const show = () => showCardAbove(everybody(row), el);
    el.addEventListener("pointerenter", show);
    el.addEventListener("pointerleave", hideCard);
    el.addEventListener("focus", show);
    el.addEventListener("blur", hideCard);
    if (!pick) el.tabIndex = 0;
    else {
      el.type = "button";
      // Greyed and not disabled, or its card could not be read.
      el.setAttribute("aria-disabled", String(Boolean(row.why)));
      el.addEventListener("click", () => row.why || pick(row));
    }
    return el;
  }));
}
