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
/** What the shop's list is held to. It stays as it is when something is bought. */
let sifted = { word: "", all: false };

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

/** Open the shop for one hero of a story. */
export async function openShop(story, slot) {
  at = `/api/story/${story}/heroes/${slot}/shop`;
  show = (page) => drawShop(page, story);
  sifted = { word: "", all: false };
  await opened("Going to the shop\u2026");
}

/** What is with a dealer to be sold. */
export async function openForSale(story) {
  at = `/api/story/${story}/for-sale`;
  show = (page) => drawForSale(page.things);
  await opened("Asking the dealers\u2026");
}

async function opened(wait = "Opening the pack\u2026") {
  clear(box);
  box.append(div("gear-wait", wait));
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

/** What an item asks its owner. It is asked once, so the pick is pressed and then kept. */
function chosen(one) {
  const card = div("gear-item gear-asks");
  card.dataset.row = one.row;
  const many = one.picks > 1;
  const name = (ref) => one.options.find((o) => o.ref === ref)?.name || ref;
  card.append(div("gear-name", one.item), div("gear-does", many ? `${one.says} Pick ${one.picks}.` : one.says));
  const picked = new Set();
  const row = div("ready-place");
  const about = div("gear-about");
  const tell = (o) => about.replaceChildren(div("gear-name", o.name), ...rules(o));
  const keep = button(many ? "Keep these" : "Keep this", one.item, () => ask({ row: one.row, picked: [...picked] }));
  const mark = () => {
    for (const b of row.children) b.setAttribute("aria-pressed", String(picked.has(b.dataset.ref)));
    keep.hidden = picked.size !== one.picks;
  };
  for (const o of one.options) {
    const b = document.createElement("button");
    b.type = "button";
    b.textContent = o.name;
    b.dataset.ref = o.ref;
    b.addEventListener("click", () => {
      if (!picked.delete(o.ref)) {
        // One too many lets go of the one picked first.
        if (picked.size === one.picks) picked.delete([...picked][0]);
        picked.add(o.ref);
      }
      mark();
    });
    if (o.does.length) for (const ev of ["mouseenter", "focus"]) b.addEventListener(ev, () => tell(o));
    row.append(b);
  }
  const until = one.usual.length ? ` Until then it is ${one.usual.map(name).join(" and ")}.` : "";
  card.append(row, about, div("gear-off", `You choose this once, and it can wait.${until}`), keep);
  mark();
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

const gold = (n) => `${n.toLocaleString("en-US")} gold`;

function forSale(item) {
  const card = div(`gear-item${item.why_not ? " gear-not" : ""}`);
  card.dataset.ref = item.ref;
  card.dataset.level = item.level;
  card.append(
    div("gear-name", `${called(item)}: ${gold(item.price)}`),
    div("gear-where", `${item.label}, level ${item.level}`), ...rules(item),
  );
  if (item.helps) card.append(div("gear-change up", item.helps));
  if (item.why_not) card.append(div("gear-why", item.why_not));
  else {
    card.append(button("Buy", item.name, () => ask({ ref: item.ref, level: item.level })));
    card.append(div("gear-off", `Leaves ${gold(item.left)}.`));
  }
  return card;
}

function toSell(item) {
  const card = div(`gear-item${item.why_not ? " gear-not" : ""}`);
  card.dataset.ref = item.ref;
  card.append(
    div("gear-name", called(item) + (item.count > 1 ? `, ${item.count} of them` : "")),
    div("gear-where", item.label), ...rules(item),
  );
  if (item.who) card.append(div("gear-off", `${item.who} carries it, and nobody in the party can use it.`));
  if (item.why_not) card.append(div("gear-why", item.why_not));
  else if (item.offers.length) card.append(...item.offers.map((offer) => dealt(item, offer)));
  else card.append(button(`Sell one for ${gold(item.pays)}`, item.name, () => sell(item, { sells: true })));
  return card;
}

/** Sell one thing. A companion's goes from their pack, and the page stays the player's. */
let sell = () => {};

/** One dealer's offer for a rare thing: what they do, what it brings, and when. */
function dealt(item, offer) {
  const box = div("shop-offer");
  const go = (more = {}) => sell(item, { dealer: offer.dealer, way: offer.way, ...more });
  const name = offer.dealer[0].toUpperCase() + offer.dealer.slice(1);
  box.append(div("shop-dealer", name + (offer.way === "auction" ? ": an auction" : "")));
  if (offer.why_not) {
    box.append(div("gear-why", offer.why_not));
    return box;
  }
  if (offer.way === "now") {
    box.append(div("gear-does", offer.terms), button(`Sell it for ${gold(offer.gold)}`, item.name, () => go()));
  } else if (offer.way === "auction") {
    const least = document.createElement("input");
    least.type = "number";
    least.min = 0;
    least.max = offer.most;
    least.placeholder = "any price";
    const label = document.createElement("label");
    label.append("Sell for no less than ", least);
    box.append(
      div("gear-does", `${offer.terms} For this one you end up with ${offer.least.toLocaleString("en-US")} to ${gold(offer.most)}. If nobody bids your lowest price, you get it back.`),
      label, button("Hand it over for the auction", item.name, () => go({ least: Math.max(0, Math.round(Number(least.value) || 0)) })),
    );
  } else {
    box.append(
      div("gear-does", `${offer.terms} Until then you can come and ask for it back.`),
      button(`Hand it over, for ${gold(offer.gold)} later`, item.name, () => go()),
    );
  }
  return box;
}

/** Looking for one more buyer: who asks, how likely it is, and what came of it. */
function another(page, story) {
  const box = div("shop-asking");
  const { who, odds, why_not: done } = page.asking;
  if (page.told || done) {
    box.append(div("gear-note", page.told || done));
    return box;
  }
  box.append(
    div("gear-note", `${who} can ask around for somebody who pays more for rare things. It works ${odds} times in 100, and can be tried once on this visit.`),
    button("Ask around for a buyer", who, () => {
      at = `/api/story/${story}/heroes/${page.slot}/ask-around`;
      return ask({});
    }),
  );
  return box;
}

function drawForSale(things) {
  clear(box);
  const [top, shut] = heading("Out for sale");
  box.append(top, ...things.map((item) => {
    const card = div("gear-item");
    card.dataset.id = item.id;
    card.append(
      div("gear-name", called(item)), div("gear-where", `${item.who}'s. ${item.since}`), ...rules(item),
      div("gear-change", item.state),
    );
    if (!item.why_not) card.append(div("gear-does", item.where), button("Ask for it back", item.name, () => ask({ id: item.id })));
    else if (!item.sold) card.append(div("gear-why", item.why_not));
    return card;
  }));
  if (!things.length) box.append(div("gear-none", "Nothing is out for sale."));
  shut.focus({ preventScroll: true });
}

/** The shop. Only what this hero can buy is listed at first: it may have a thousand things. */
function drawShop(page, story) {
  const from = box.scrollTop;
  clear(box);
  at = `/api/story/${story}/heroes/${page.slot}/shop`;
  const me = page.heroes.find((h) => h.slot === page.slot);
  const [top, shut] = heading(`The shop: ${me.name} has ${gold(page.gold)}`);
  const bar = div("gear-bar");
  const seek = document.createElement("input");
  seek.type = "search";
  seek.placeholder = "Look for a word";
  seek.setAttribute("aria-label", "Look for a word");
  seek.value = sifted.word;
  const all = document.createElement("input");
  all.type = "checkbox";
  all.checked = sifted.all;
  const every = document.createElement("label");
  every.append(all, ` Show also what ${me.name} can't buy`);
  bar.append(seek, every);
  if (page.heroes.length > 1) {
    const who = document.createElement("select");
    who.append(...page.heroes.map((h) => new Option(h.name, h.slot)));
    who.value = page.slot;
    who.addEventListener("change", () => openShop(story, Number(who.value)));
    const label = document.createElement("label");
    label.append("Buy for ", who);
    bar.append(label);
  }
  const stock = div("gear-worn");
  const list = div("shop-stock");
  const none = div("gear-none");
  const sift = () => {
    sifted = { word: seek.value, all: all.checked };
    const word = seek.value.trim().toLowerCase();
    const buys = page.stock.filter((i) => all.checked || !i.why_not);
    const found = buys.filter((i) => `${called(i)} ${i.label} ${i.does.join(" ")}`.toLowerCase().includes(word));
    // A long list is drawn in part. The search finds the rest.
    list.replaceChildren(...found.slice(0, MOST).map(forSale));
    if (found.length > MOST) list.append(div("gear-none", `And ${found.length - MOST} more. Look for a word to find them.`));
    none.textContent = found.length ? "" : buys.length ? "Nothing here has that word."
      : `${me.name} can't buy anything here${page.gold ? "" : " without gold"}. Gold comes from adventures.`;
  };
  seek.addEventListener("input", sift);
  all.addEventListener("change", sift);
  const title = document.createElement("h3");
  title.textContent = "For sale";
  stock.append(title, bar, list, none);
  const pack = div("gear-pack");
  const mine = document.createElement("h3");
  mine.textContent = "In the pack";
  pack.append(mine);
  if (page.pack.length) pack.append(div("gear-note", "To put something on, close the shop and press Gear."));
  sell = (item, deal) => {
    // Their own pack, and then this page again.
    at = `/api/story/${story}/heroes/${item.slot ?? page.slot}/shop`;
    return ask({ ref: item.ref, page: page.slot, ...deal });
  };
  for (const d of page.dealers) {
    const line = div("gear-note", `${d.name[0].toUpperCase()}${d.name.slice(1)} deals in rare things, ${d.place}. ${d.says}`.trim());
    line.dataset.dealer = d.name;
    pack.append(line);
  }
  if (page.asking) pack.append(another(page, story));
  pack.append(...page.pack.map(toSell));
  if (!page.pack.length) pack.append(div("gear-none", "Nothing to sell. To sell something worn, take it off first, under Gear."));
  if (page.spare.length) {
    const others = document.createElement("h3");
    others.textContent = "What the others can't use";
    pack.append(others, div("gear-note", "It is sold only if you say so. The gold goes to whoever carries it."), ...page.spare.map(toSell));
  }
  const both = div("gear-both");
  both.append(stock, pack);
  box.append(top, div("gear-note", page.says), both);
  sift();
  shut.focus({ preventScroll: true });
  box.scrollTop = from;
}

/** How many things for sale are drawn at once. */
const MOST = 60;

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
  box.append(top, ...page.asks.map(chosen));
  if (!page.yours) box.append(div("gear-note", "This hero chooses their own gear. You can look."));
  box.append(both);
  // The button that was pressed is gone. Keep the place, for the eye and the keyboard.
  shut.focus({ preventScroll: true });
  box.scrollTop = from;
}
