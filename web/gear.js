/**
 * What a hero wears, and what in the pack could go on. #2156. And what a find is, where
 * the book lets the player pick. #2216.
 *
 * Every rule is the server's: what goes where, why not, what comes off, and the numbers
 * before and after. Nothing is left out of the pack because it cannot be worn; it is
 * greyed, with the reason.
 */

import { clear, div, refusal } from "./dom.js";

const box = document.createElement("dialog");
box.id = "gear";
box.className = "gear-box";
document.body.append(box);
box.addEventListener("click", (ev) => { if (ev.target === box) box.close(); });

let at = "";
let show = draw;
let busy = false;

/** Open the panel for one hero of a story. */
export async function openGear(story, slot) {
  at = `/api/story/${story}/heroes/${slot}/gear`;
  show = draw;
  await opened();
}

/** Open the list of what a find may be. `picked` gets the story after a pick. */
export async function openFind(story, find, picked) {
  at = `/api/story/${story}/finds/${find}`;
  show = (page) => {
    if (page.items) { drawFind(page); return; }
    box.close();
    picked(page);
  };
  await opened();
}

async function opened() {
  clear(box);
  box.append(div("gear-wait", "Opening the pack\u2026"));
  if (!box.open) box.showModal();
  await ask();
}

/** Ask for the page, or make a change and get the page after it. */
async function ask(change) {
  if (busy) return;
  busy = true;
  for (const b of box.querySelectorAll(".gear-act")) b.disabled = true;
  try {
    const res = await fetch(at, change && {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(change),
    });
    if (res.ok) show(await res.json());
    else said(await refusal(res, at));
  } catch {
    said("The game did not answer. Try again.");
  } finally {
    busy = false;
    for (const b of box.querySelectorAll(".gear-act")) b.disabled = false;
  }
}

function said(words) {
  let line = box.querySelector(".gear-said");
  if (!line) {
    line = div("gear-said");
    line.setAttribute("role", "alert");
    box.prepend(line);
  }
  line.textContent = words;
}

function button(words, about, act) {
  const b = document.createElement("button");
  b.type = "button";
  b.className = "gear-act";
  b.textContent = words;
  b.setAttribute("aria-label", `${words}: ${about}`);
  b.addEventListener("click", act);
  return b;
}

const called = (item) => `${item.name}${item.plus ? ` +${item.plus}` : ""}`;

function rules(item) {
  return item.does.map((words) => div("gear-does", words));
}

function worn(place, yours) {
  const row = div("gear-place");
  row.dataset.place = place.id;
  const where = div("gear-where", place.label);
  // What it is under the magic: a longsword, scale armor.
  if (place.sort) where.append(div("gear-sort", place.sort));
  row.append(where);
  const what = div("gear-what");
  if (place.ref) {
    what.append(div("gear-name", called(place)), ...rules(place));
    if (yours) what.append(button("Take off", place.name, () => ask({ place: place.id })));
  } else what.append(div("gear-none", place.empty));
  row.append(what);
  return row;
}

function packed(item, yours) {
  const card = div(`gear-item${item.why_not ? " gear-not" : ""}`);
  card.dataset.ref = item.ref;
  card.append(div("gear-name", called(item) + (item.count > 1 ? `, ${item.count} of them` : "")));
  card.append(div("gear-where", item.label), ...rules(item));
  if (item.why_not) card.append(div("gear-why", item.why_not));
  for (const way of item.goes) {
    if (way.off.length) card.append(div("gear-off", `Takes off ${way.off.join(" and ")}.`));
    for (const [name, [now, then]] of Object.entries(way.changes)) {
      card.append(div(`gear-change ${then > now ? "up" : "down"}`, `${name} ${now} \u2192 ${then}`));
    }
    if (yours) card.append(button("Put on", item.name, () => ask({ ref: item.ref, place: way.id })));
  }
  return card;
}

function drawFind(page) {
  clear(box);
  const [top, shut] = heading(`What did ${page.name} find?`);
  const bar = div("gear-bar");
  const seek = document.createElement("input");
  seek.type = "search";
  seek.placeholder = "Look for a word";
  seek.setAttribute("aria-label", "Look for a word");
  const who = document.createElement("select");
  who.append(...page.heroes.map((h) => new Option(h.name, h.slot)));
  who.value = page.slot;
  const label = document.createElement("label");
  label.append("Give it to ", who);
  bar.append(seek, label);
  const none = div("gear-none", "Nothing here has that word.");
  const cards = page.items.map((item) => {
    const card = div(`gear-item${item.why_not ? " gear-not" : ""}`);
    card.dataset.ref = item.ref;
    card.append(div("gear-name", called(item)), div("gear-where", `${item.label}, level ${item.level}`), ...rules(item));
    if (item.helps.length) card.append(div("gear-change up", `Better than what they use now: ${item.helps.join(", ")}`));
    if (item.why_not) card.append(div("gear-why", `${page.name}: ${item.why_not}`));
    card.append(button("Pick this", item.name, () => ask({ ref: item.ref, slot: Number(who.value), open: page.open })));
    return card;
  });
  const sift = () => {
    const word = seek.value.trim().toLowerCase();
    for (const card of cards) card.hidden = !card.textContent.toLowerCase().includes(word);
    none.hidden = cards.some((card) => !card.hidden);
  };
  seek.addEventListener("input", sift);
  sift();
  const better = page.items.some((item) => item.helps.includes(page.name));
  const best = better ? `The best for ${page.name} come first.`
    : `By the numbers nothing here beats what ${page.name} wears now, but it may do something new.`;
  box.append(top, div("gear-note", `${page.says} ${best}`), bar, ...cards, none);
  shut.focus({ preventScroll: true });
}

function heading(words) {
  const head = document.createElement("h2");
  head.textContent = words;
  const shut = document.createElement("button");
  shut.type = "button";
  shut.className = "gear-close";
  shut.textContent = "Close";
  shut.addEventListener("click", () => box.close());
  const top = div("gear-head");
  top.append(head, shut);
  return [top, shut];
}

function draw(page) {
  const from = box.scrollTop;
  clear(box);
  const [top, shut] = heading(`What ${page.name} wears`);
  const wearing = div("gear-worn");
  wearing.append(...page.places.map((p) => worn(p, page.yours)));
  const pack = div("gear-pack");
  const title = document.createElement("h3");
  title.textContent = "In the pack";
  pack.append(title, ...page.pack.map((i) => packed(i, page.yours)));
  if (!page.pack.length) pack.append(div("gear-none", "Nothing to wear in here. Magic things you find go in the pack, and you put them on here."));
  if (page.others.length) {
    const more = document.createElement("h3");
    more.textContent = "Not worn";
    pack.append(more, ...page.others.map((i) => {
      const card = div(`gear-item${i.why_not ? " gear-not" : ""}`);
      card.dataset.ref = i.ref;
      card.append(div("gear-name", i.name + (i.count > 1 ? `, ${i.count} of them` : "")), ...rules(i));
      card.append(i.why_not ? div("gear-why", i.why_not) : div("gear-where", "Use it in a fight."));
      return card;
    }));
  }
  const both = div("gear-both");
  both.append(wearing, pack);
  box.append(top);
  if (!page.yours) box.append(div("gear-note", "This hero chooses their own gear. You can look."));
  box.append(both);
  // The button that was pressed is gone. Keep the place, for the eye and the keyboard.
  shut.focus({ preventScroll: true });
  box.scrollTop = from;
}
