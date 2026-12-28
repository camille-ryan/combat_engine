// Who plays whom in a story's fights: one choice for everybody, and a tick for each
// hero. The fight's page and the story's page both draw it. #2399.

export const WHO = [
  ["", "The computer plays everybody"],
  ["own", "I play my own hero"],
  ["all", "I play the whole party"],
];

/** The choice in a few words. Ticks that differ from it are counted, not hidden. */
export function whoSays(each) {
  const party = each.filter((h) => !h.ally);
  const mine = each.filter((h) => h.plays);
  if (!mine.length) return "the computer plays everybody";
  if (party.every((h) => h.plays)) return "you play the whole party";
  return `you play ${mine.map((h) => h.name).join(", ")}`;
}

/** Draw both into `box`. `send` gets `{who}` or `{one, plays}`. */
export function drawHands(box, who, each, send) {
  const now = JSON.stringify([who, each]);
  if (box.dataset.now === now) return;
  box.dataset.now = now;
  const pick = document.createElement("select");
  pick.setAttribute("aria-label", "Who plays in the fights?");
  for (const [value, words] of WHO) pick.append(new Option(words, value, false, value === who));
  pick.addEventListener("change", () => send({ who: pick.value }));
  const ticks = each.map((hero) => {
    const label = document.createElement("label");
    const tick = document.createElement("input");
    tick.type = "checkbox";
    tick.checked = hero.plays;
    tick.addEventListener("change", () => send({ one: hero, plays: tick.checked }));
    label.append(tick, ` ${hero.name}${hero.ally ? " (here for this fight)" : ""}`);
    return label;
  });
  const says = document.createElement("p");
  says.textContent = "Ticked: you play them. It counts from their next turn, and only in fights.";
  box.replaceChildren(pick, ...ticks, says);
}
