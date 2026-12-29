/**
 * Making a hero, one step at a time, with a pick already made in every one. #1950.
 * A hero who gains a level comes here too, for what the level gives: `draft.rising`. #1951.
 *
 * The page keeps only what the player picked. Every change sends all of it, and the server
 * answers with every step filled in: the player's picks, and its own for the rest. So
 * nothing is worked out here, and going back costs nothing.
 */

import { bookName, clear, div } from "./dom.js";
import { paintMini, recipeFor } from "./minis.js";
import { dressed, openLooks, wholeLook } from "./looks.js";
import { drawLacks, drawSkillList } from "./skills.js";
import { onFeedback } from "./feedback.js";
import { kept, onRestart } from "./restart.js";

/** How many choices to show before asking for the rest. */
const FIRST = 12;

const $ = (id) => document.getElementById(id);
const asked = new URLSearchParams(location.search);

const state = {
  level: Math.min(10, Math.max(1, Number(asked.get("level")) || 1)),
  seed: Number(asked.get("seed") || Math.floor(Math.random() * 1e6)),
  group: asked.get("group") || "",
  //: The story whose inn is waiting for this hero. It says the level.
  story: asked.get("story") || "",
  answers: {},
  looks: {},
  draft: null,
  at: 0,
  name: "",
  //: How many of the server's names have been tried.
  named: 0,
  groups: [],
  //: The parties at an inn that this hero could join.
  inns: [],
  //: Groups of choices whose whole list is showing, and what is typed to narrow one.
  open: new Set(),
  find: {},
  shelf: {},
  //: Lists the player asked to see from A to Z.
  az: new Set(),
  //: The card shown whole beside a list of small ones, by step.
  look: {},
  //: The numbers before the last pick, to show what it changed.
  before: null,
  saved: null,
  //: What the last press did besides the pick, in words.
  told: "",
  //: The player has seen where the six scores stand.
  scored: false,
};

/** The last step is the page's own: the server has no question for it. */
/** Lists that close on the pick, since it brings a question of its own. */
const SHUTS = /^(race|background|out):/;

const KINDS = { "at-will": "At-will", encounter: "Encounter", daily: "Daily" };

/** The order every sheet lists them in. */
const ABILITIES = ["Strength", "Constitution", "Dexterity", "Intelligence", "Wisdom", "Charisma"];

const SHELVES = [...ABILITIES, ...Object.values(KINDS), "Requires feat"];

const NAME = { key: "name", title: "Name", note: "", groups: [] };
/** The story that sent the player here, if one did. */
const AT_INN = asked.get("story") || "";
const LEVEL = { key: "level", title: "Level up", note: "This is what the new level brings.", groups: [] };
const EASY = "This level asks nothing of you. This is what it brings.";
const steps = () => [...state.draft.steps, state.draft.rising ? LEVEL : NAME];

async function call(path, body, method = body ? "POST" : "GET") {
  const res = await fetch(path, {
    method,
    ...(body && { headers: { "content-type": "application/json" }, body: JSON.stringify(body) }),
  });
  if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || `${path}: ${res.status}`);
  return res.json();
}

const picks = () => ({ level: state.level, seed: state.seed, group: state.group, story: state.story, answers: state.answers });

/** Draw again where the player is: same place on the page, same button in focus. */
function redraw() {
  const top = $("groups").scrollTop;
  const on = document.activeElement?.dataset?.ref;
  draw();
  $("groups").scrollTop = top;
  if (on) document.querySelector(`#groups [data-ref="${CSS.escape(on)}"]`)?.focus({ preventScroll: true });
}

let asking = 0;
/** Show the pick at once, then ask the server what it changes. */
async function refresh() {
  const mine = ++asking;
  if (state.draft) {
    state.draft.undone = [];
    redraw();
  }
  document.body.classList.add("busy");
  const slow = setTimeout(() => ($("thinking").hidden = false), 500);
  try {
    const draft = await call("/api/hero/draft", picks());
    if (mine !== asking) return; // a later pick is already on its way
    state.before = state.draft && new Map(state.draft.hero.numbers);
    state.draft = draft;
    state.level = draft.level;
    $("level").value = draft.level;
    state.answers = draft.answers;
    redraw();
  } catch (err) {
    say(`That did not work: ${err.message}`);
  } finally {
    clearTimeout(slow);
    if (mine === asking) {
      document.body.classList.remove("busy");
      $("thinking").hidden = true;
    }
  }
}

function say(text) {
  $("undone").textContent = text;
  $("undone").hidden = !text;
}

/** What the player picked in this group, in order. A suggestion is not a pick. */
const pickOf = (slot) => state.answers[slot.id] || slot.learnt;
const mine = (group) => group.slots.map(pickOf).filter(Boolean);
const full = (group) => group.slots.length > 1 && mine(group).length >= group.slots.length;

/** Make these the group's picks, and leave its other slots open. */
function settle(group, refs) {
  state.told = "";
  group.slots.forEach((s, i) => {
    if (refs[i]) state.answers[s.id] = refs[i];
    else delete state.answers[s.id];
  });
  refresh();
}

/**
 * Pick `ref`, or put it back if it is picked. One pick alone is changed by picking another.
 * Of several, none is ever taken back for the player.
 */
function choose(group, ref) {
  const picked = mine(group);
  const [slot] = group.slots;
  const card = slot.options.find((o) => o.ref === ref);
  // A weapon that needs a feat takes it, and gives it back when it goes. #2114.
  if (card?.asks) return pay(card.fixes[0]);
  if (slot.learnt) {
    const back = slot.options.find((o) => o.ref === slot.learnt).fixes[0];
    pay({ ...back, answers: { ...back.answers, [slot.id]: ref } });
  } else if (picked.includes(ref)) settle(group, picked.filter((r) => r !== ref));
  else if (full(group)) say("Unpick one first.");
  else if (SHUTS.test(group.slots[0].id)) {
    state.open.delete(`${group.slots[0].id}/${group.title}`);
    settle(group, [ref]);
  }
  else settle(group, group.slots.length > 1 ? [...picked, ref] : [ref]);
}

/** Set the answers a button stands for, and say what it did. */
function pay(fix) {
  answer(fix.answers);
  state.told = `${fix.label.replace(/^Take the/, "You also took the").replace(/^Give back the/, "You gave back the")}.`;
  refresh();
}

function answer(answers) {
  for (const [slot, ref] of Object.entries(answers)) {
    if (ref) state.answers[slot] = ref;
    else delete state.answers[slot];
  }
}

/** One ability in one place. Whatever had it gives it up. */
function place(group, slot, ref) {
  for (const s of state.draft.steps.flatMap((x) => x.groups).flatMap((g) => g.slots)) {
    if (s.id.startsWith("ability:") && state.answers[s.id] === ref) delete state.answers[s.id];
  }
  state.answers[slot.id] = ref;
  refresh();
}

// ------------------------------------------------------------------ drawing

function emptied(node) {
  clear(node);
  return node;
}

function button(text, className, onClick) {
  const b = document.createElement("button");
  b.type = "button";
  b.className = className;
  b.textContent = text;
  b.addEventListener("click", onClick);
  return b;
}

/** The hero being made, as the looks panel wants one. Rolled off the seed, so a new pick keeps it. */
function self() {
  const { hero, rising } = state.draft;
  return { side: "pc", id: `hero-${state.seed}`, label: "Your hero", role: "", mini: hero.mini, looks: rising ? hero.looks : state.looks };
}

function drawMini() {
  const { face: canvas } = paintMini(dressed(self()));
  emptied($("hero-mini")).append(canvas);
}

function face(mini, label) {
  const { face: canvas } = paintMini(recipeFor({ side: "pc", id: label, label, role: "", mini }));
  return canvas;
}

/** Do what a button beside a card says, and pick the card. */
function take(group, option, fix) {
  if (option.asks) return pay(fix);
  const on = mine(group).includes(option.ref);
  if (!on && full(group)) return say("Unpick one first.");
  answer(fix.answers);
  if (on) return refresh();
  return choose(group, option.ref);
}

function fixes(group, option) {
  const box = div("pick-fixes");
  for (const fix of option.fixes) box.append(button(fix.label, "fix", () => take(group, option, fix)));
  return box;
}

/** All a card says. */
function whole(b, group, option) {
  if (option.mini) b.append(face(option.mini, option.label));
  const head = option.usage ? band(option.label, option.usage) : div("pick-head", option.label);
  b.append(head);
  const tags = option.usage ? b : head;
  if (group.suggested.includes(option.ref)) tags.append(div("pick-tag", "Suggested"));
  if (option.both) tags.append(div("pick-tag both-tag", "Raises both"));
  if (option.follows) tags.append(div("pick-tag", `Builds on ${option.follows}`));
  if (option.combo) tags.append(div("pick-tag combo-tag", option.combo));
  if (option.facts) b.append(div("pick-facts", option.facts));
  for (const line of option.combos) b.append(div("pick-combo", line));
  if (option.wants) b.append(div("pick-wants", `Asks for: ${option.wants}`));
  if (option.unchecked) b.append(div("pick-unchecked", option.unchecked));
  if (option.why) b.append(div("pick-why", option.why));
  for (const line of option.leads) b.append(div("pick-leads", line));
  if (option.text) b.append(div("pick-text", option.text));
  for (const power of option.powers) {
    const own = div("pick-power");
    own.append(band(power.name, power.usage));
    if (power.text) own.append(div("pick-text", power.text));
    b.append(own);
  }
  return b;
}

/** The powers that come with picks made on other steps: nothing to press. #2442. */
function given(powers) {
  const box = div("given");
  box.append(div("group-title", "You also have these"));
  box.append(div("group-note", "They come with your other picks. There is nothing to choose here."));
  const list = div("picks");
  for (const p of powers) {
    const it = div("gift");
    it.dataset.ref = p.ref;
    it.append(p.usage ? band(p.name, p.usage) : div("pick-head", p.name), div("gift-by", p.by));
    if (p.facts) it.append(div("pick-facts", p.facts));
    if (p.text) it.append(div("pick-text", p.text));
    list.append(it);
  }
  box.append(list);
  return box;
}

function card(group, option) {
  const on = mine(group).includes(option.ref);
  const b = button("", "pick", () => {
    if (option.asks && option.closed) return;
    if (b.dataset.peek || option.closed) look(group, option);
    else choose(group, option.ref);
  });
  b.dataset.ref = option.ref;
  if (option.why) b.classList.add("grey");
  b.setAttribute("aria-pressed", String(on));
  if (!on && (option.closed || full(group))) {
    b.setAttribute("aria-disabled", "true");
    b.title = option.closed ? option.why : "Unpick one first";
  }
  // What the hero gets here if the player leaves it.
  if (!on && group.slots.some((s) => s.picked === option.ref)) b.classList.add("would");
  if (group.browse) return small(b, group, option);
  whole(b, group, option);
  if (option.asks) {
    b.classList.add("asks");
    b.prepend(div("ask-tag", option.asks));
    // The card itself does what its one button would.
    if (option.fixes.length < 2) return b;
  }
  if (!option.fixes.length) return b;
  // Beside the card, not in it: a button cannot hold a button.
  const box = div("pick-box");
  box.append(b, fixes(group, option));
  return box;
}

/** The top of a power's card, in the colour the fight gives that kind of power. */
function band(name, usage) {
  const top = div(`band usage-${usage}`, name);
  top.append(div("band-kind", KINDS[usage] || usage));
  return top;
}

/** A card with a line on it. The rest of it shows beside the list. */
function small(b, group, option) {
  b.classList.add("small");
  if (option.mini) b.append(face(option.mini, option.label));
  const words = div("small-words");
  if (option.usage) b.append(band(option.label, option.usage));
  else words.append(div("small-name", option.label));
  if (group.suggested.includes(option.ref)) words.append(div("pick-tag", "Suggested"));
  if (option.both) {
    b.classList.add("both");
    words.append(div("pick-tag both-tag", "Raises both"));
  }
  if (option.follows) words.append(div("pick-tag", `Builds on ${option.follows}`));
  if (option.combo) {
    b.classList.add("combo");
    words.append(div("pick-tag combo-tag", option.combo));
  }
  words.append(div("small-line", option.brief || option.facts));
  if (option.why) words.append(div("small-why", option.why));
  b.append(words);
  // A mouse on its way to the panel crosses other cards: wait for it to stop.
  let stop;
  // Moved, not entered: a list drawn again slides a new card under a mouse at rest.
  b.addEventListener("pointermove", (e) => {
    clearTimeout(stop);
    if (e.pointerType !== "touch") stop = setTimeout(() => look(group, option), 90);
  });
  b.addEventListener("pointerleave", () => clearTimeout(stop));
  b.addEventListener("focus", () => look(group, option));
  // A finger cannot point: its first tap shows the card, and a second picks it.
  b.addEventListener("pointerdown", (e) => {
    const shown = $("detail-card").firstChild?.dataset.ref === option.ref;
    if (e.pointerType === "touch" && !shown) b.dataset.peek = "1";
    else delete b.dataset.peek;
  });
  return b;
}

/** Show one card whole beside the list. */
function look(group, option) {
  const step = steps()[state.at].key;
  state.look[step] = [group.slots[0].id, option.ref];
  const box = emptied($("detail-card"));
  const sheet = div("sheet");
  sheet.dataset.ref = option.ref;
  box.append(whole(sheet, group, option));
  if (option.fixes.length) sheet.append(fixes(group, option));
  box.scrollTop = 0;
  const pick = $("detail-pick");
  const on = mine(group).includes(option.ref);
  pick.textContent = on ? "Unpick" : option.closed ? "Cannot be picked" : full(group) ? "Unpick one first" : `Pick ${option.label}`;
  pick.disabled = !on && (option.closed || full(group));
  pick.onclick = () => choose(group, option.ref);
  below();
}

/** Say so when the card runs on past the bottom of the panel. */
function below() {
  const box = $("detail-card");
  $("detail-more").classList.toggle("on", box.scrollHeight - box.scrollTop - box.clientHeight > 8);
}

/** What the panel shows before anything is pointed at: the last card, a pick, or a suggestion. */
function lookAgain(now) {
  const groups = now.groups.filter((g) => g.browse);
  $("detail").hidden = !groups.length;
  emptied($("detail-card"));
  if (!groups.length) return;
  const [slot, ref] = state.look[now.key] || [];
  const group = groups.find((g) => g.slots[0].id === slot) || groups[0];
  const all = listed(group);
  const by = (r) => r && all.find((o) => o.ref === r);
  look(group, by(ref) || by(mine(group)[0]) || by(group.suggested[0]) || all[0]);
}

/** What to say above each part of a list. The first part needs no words. */
const PARTS = ["", "You can take these, but they do not play to this build's strengths:", "These need other gear:"];
const NO_FEAT = "These cost a feat, and you have none left. You can give one back on the Feats step:";
const shelfOf = (o) => (o.why ? 2 : o.suits ? 0 : 1);

/** Every option of a group once: the suggested, what goes with the party, then the rest as sent. A pick stays where it is. */
function listed(group) {
  const seen = new Map();
  for (const s of group.slots) for (const o of s.options) if (!seen.has(o.ref)) seen.set(o.ref, o);
  const rank = (o) =>
    group.suggested.includes(o.ref) ? 0 : o.follows ? 1 : 2 * shelfOf(o) + (o.combo ? 2 : 3);
  return [...seen.values()].sort((a, b) => rank(a) - rank(b));
}

function choices(group) {
  const box = div("hero-group");
  const many = group.slots.length;
  // By title as well: a feat can be picked on two steps.
  const id = `${group.slots[0].id}/${group.title}`;
  box.append(div("group-title", group.title));
  if (many > 1) {
    const count = div("group-count", `Pick ${many}. ${mine(group).length} picked.`);
    if (group.suggested.some((r) => !mine(group).includes(r)))
      count.append(button("Use the suggested ones", "chip", () => settle(group, group.suggested)));
    box.append(count);
  }
  if (group.note) box.append(div("group-note", group.note));
  const abc = group.browse && state.az.has(id);
  const all = listed(group);
  if (abc) all.sort((a, b) => a.label.localeCompare(b.label));
  else if (!group.ranked)
    all.sort((a, b) => (b.ref === "none") - (a.ref === "none") || shelfOf(a) - shelfOf(b) || a.label.localeCompare(b.label));
  const list = div(group.browse ? "picks browse" : "picks");
  // Every class, ancestry and power is on the page, never behind a button.
  const short = id.startsWith("class:") || all.length <= FIRST;
  const whole = short || /^(power|known|fork):/.test(id) || id.startsWith("race:");
  // Once one is picked, what it asks next should be in sight, not under the rest.
  const [picked] = mine(group);
  const shut = SHUTS.test(id) && picked && !state.open.has(id);
  const sum = group.browse && !shut ? div("sum") : null;
  const fill = () => {
    clear(list);
    if (shut) {
      list.append(card(group, all.find((o) => o.ref === picked)));
      list.append(button("Show the others", "more", () => {
        state.open.add(id);
        draw();
      }));
      return;
    }
    const word = (state.find[id] || "").toLowerCase();
    const shelf = state.shelf[id] || "";
    const found = all.filter(
      (o) =>
        (!shelf || o.shelf === shelf || o.shelves.includes(shelf)) &&
        (!word || `${o.label} ${o.shelf} ${o.facts} ${o.why} ${o.wants} ${o.leads.join(" ")} ${o.combos.join(" ")} ${o.text} ${o.powers.map((p) => `${p.name} ${p.text}`).join(" ")}`.toLowerCase().includes(word)),
    );
    const shown = whole || state.open.has(id) ? found
      : found.filter((o, i) => i < FIRST || group.slots.some((s) => s.picked === o.ref));
    if (sum) sum.textContent = shown.length < all.length ? `Showing ${shown.length} of ${all.length}.` : `All ${all.length} are showing.`;
    let part = 0;
    let heading = "";
    for (const o of shown) {
      if (!abc && o.heading !== heading) {
        heading = o.heading;
        list.append(div("picks-rest", heading));
      }
      if (!abc && shelfOf(o) > part && !group.suggested.includes(o.ref)) {
        part = shelfOf(o);
        list.append(div("picks-rest", o.asks ? NO_FEAT : id.startsWith("feat:") && part > 1 ? "You can't take these yet:" : group.ranked && !id.startsWith("background:") ? PARTS[part] : "These ask for something this hero is not:"));
      }
      list.append(card(group, o));
    }
    if (shown.length < found.length) {
      list.append(button(`Show all ${found.length}`, "more", () => {
        state.open.add(id);
        fill();
      }));
    }
    if (!found.length) list.append(div("picks-rest", "Nothing here has that word in it."));
  };
  if (!short && !shut) {
    const find = document.createElement("input");
    find.type = "search";
    find.placeholder = `Find a word in these ${all.length}`;
    find.setAttribute("aria-label", find.placeholder);
    find.value = state.find[id] || "";
    find.addEventListener("input", () => {
      state.find[id] = find.value;
      fill();
    });
    box.append(find);
    const shelves = [...new Set(all.flatMap((o) => [o.shelf, ...o.shelves]).filter(Boolean))].sort(
      (a, b) => SHELVES.indexOf(a) - SHELVES.indexOf(b) || a.localeCompare(b));
    if (shelves.length > 1) {
      const row = div("shelves");
      for (const name of ["", ...shelves]) {
        const chip = button(ABILITIES.includes(name) ? name.slice(0, 3) : name || "All", "chip", () => {
          state.shelf[id] = name;
          for (const c of row.children) c.setAttribute("aria-pressed", String(c === chip));
          fill();
        });
        chip.setAttribute("aria-pressed", String(name === (state.shelf[id] || "")));
        if (ABILITIES.includes(name)) chip.title = `Raises ${name}`;
        row.append(chip);
      }
      box.append(row);
    }
    if (group.browse) {
      const row = div("sorts");
      for (const [text, on] of !group.ranked ? [] : [["Best for this hero first", false], ["A to Z", true]]) {
        const chip = button(text, "chip", () => {
          state.az[on ? "add" : "delete"](id);
          draw();
        });
        chip.setAttribute("aria-pressed", String(on === abc));
        row.append(chip);
      }
      row.append(sum);
      box.append(row);
    }
  }
  fill();
  box.append(list);
  return box;
}

/** A group nobody has to open, under a lid that says what is in it. */

/** The six numbers, a row each, with the abilities still free to take it. */
/** Go over to buying, from the scores as they stand, or back to the six numbers. */
function scoreBy(way, groups) {
  const now = groups.filter((g) => g.slots[0].id.startsWith("ability:"))
    .map(({ slots: [s] }) => [`buy:${pickOf(s) || s.picked}:0`, s.prompt.match(/\d+/)[0]]);
  for (const id of Object.keys(state.answers)) if (/^(ability|buy):/.test(id)) delete state.answers[id];
  answer({ "way:0": way, ...(way === "bought" ? Object.fromEntries(now) : {}) });
  refresh();
}

/** Six scores, each with a minus and a plus. What a press costs, and why not, is the server's. */
function buying({ points, left, scores, fresh }) {
  const box = div("hero-group buying");
  const count = div("group-count", left ? `${left} of ${points} points left to spend.` : `All ${points} points are spent.`);
  count.classList.toggle("unspent", left > 0);
  count.append(button("Start over", "chip", () => (answer(fresh), refresh())));
  box.append(count);
  const set = (score, by) => {
    // All six, so that none is moved to make room for this one.
    answer(Object.fromEntries(scores.map((s) => [s.slot, String(s.value + (s === score ? by : 0))])));
    refresh();
  };
  for (const s of scores) {
    const row = div("score");
    row.dataset.slot = s.slot;
    const press = (text, by, why, says) => {
      const b = button(text, "chip step", () => set(s, by));
      b.disabled = Boolean(why);
      b.title = why || says;
      b.setAttribute("aria-label", says);
      return b;
    };
    row.append(div("score-name", s.label),
      press("−", -1, s.no_down, `Lower ${s.label}`), div("score-value", s.value),
      press("+", 1, s.no_up, `Raise ${s.label}`),
      div("score-cost", s.cost ? `Next costs ${s.cost}` : "At the top"),
      div("score-total", `${s.total} on the sheet, ${s.modifier < 0 ? "−" : "+"}${Math.abs(s.modifier)}`));
    box.append(row);
  }
  return box;
}

function abilities({ groups, buying: shop }) {
  const box = div("hero-group scores");
  const way = groups.find((g) => g.slots[0].id === "way:0")?.slots[0];
  if (way) {
    const row = div("ways");
    for (const o of way.options) {
      const b = button(o.label, "chip", () => way.picked === o.ref || scoreBy(o.ref, groups));
      b.dataset.ref = o.ref;
      b.setAttribute("aria-pressed", String(way.picked === o.ref));
      row.append(b);
    }
    box.append(row);
  }
  if (shop) return box.append(buying(shop)), box;
  for (const group of groups) {
    const [slot] = group.slots;
    if (slot === way) continue;
    const row = div("score");
    row.append(div("score-value", slot.prompt.match(/\d+/)[0]));
    for (const o of slot.options) {
      const b = button(o.label, "chip", () => place(group, slot, o.ref));
      b.dataset.ref = o.ref;
      b.setAttribute("aria-pressed", String((state.answers[slot.id] || slot.picked) === o.ref));
      row.append(b);
    }
    box.append(row);
  }
  return box;
}

function naming() {
  const box = div("hero-group naming");
  const field = (text, input) => {
    const label = document.createElement("label");
    label.append(text, input);
    box.append(label);
    return input;
  };
  const name = field("What is your hero called?", document.createElement("input"));
  name.id = "hero-name";
  name.maxLength = 40;
  name.value = state.name;
  name.addEventListener("input", () => (state.name = name.value));
  box.append(button("Give me a name", "more", () => {
    const { names } = state.draft;
    if (names.length) name.value = state.name = names[state.named++ % names.length];
  }));
  if (AT_INN) return box;
  const known = state.groups.some((g) => g.name === state.group);
  const list = div("joins");
  list.setAttribute("role", "group");
  list.setAttribute("aria-label", "Who do they join?");
  const entry = (what, more, on, act) => {
    const b = button(what, "join", act);
    b.setAttribute("aria-pressed", String(on));
    b.append(div("join-more", more));
    b.disabled = Boolean(state.saved);
    list.append(b);
  };
  for (const inn of state.inns) {
    entry(inn.heroes.length ? `Join ${company(inn.heroes)} at the inn` : "Be the first hero at the inn",
      `${bookName(inn.adventure)}, level ${inn.level}. ${inn.left} ${inn.left === 1 ? "place" : "places"} left.`,
      state.story === inn.story, () => joining({ story: inn.story }));
  }
  for (const g of state.groups) {
    entry(g.name, `Your group: ${g.heroes.map((h) => h.name).join(", ")}.`, !state.story && state.group === g.name,
      () => joining({ group: g.name }));
  }
  box.append(div("group-title", "Who do they join?"), list);
  const fresh = field("Or start a new group", document.createElement("input"));
  fresh.id = "hero-group";
  fresh.maxLength = 40;
  fresh.value = known || state.story ? "" : state.group;
  fresh.placeholder = "A name for the group";
  fresh.disabled = Boolean(state.saved);
  fresh.addEventListener("input", () => {
    // Whoever was picked above is not, once a name is typed.
    Object.assign(state, { story: "", group: fresh.value });
    sending();
    for (const b of list.children) b.setAttribute("aria-pressed", "false");
  });
  box.append(div("join-more", `A group is heroes you keep, to start a new story with.${state.groups.length ? "" : " You have none yet, so give this one a name."}`));
  if (state.saved) {
    box.append(div("saved", `${state.saved.name} has joined ${state.saved.group}: ${state.saved.heroes.join(", ")}.`));
    box.append(button("Make another", "more", again));
  }
  return box;
}

/** "Asel", "Asel and Wren", "Asel and two others". */
function company([first, ...others]) {
  if (!others.length) return first;
  return `${first} and ${others.length === 1 ? others[0] : `${["two", "three", "four"][others.length - 2] ?? others.length} others`}`;
}

/** Pick who this hero goes with. A party at an inn says the level. */
function joining({ story = "", group = "" }) {
  const [was, fits] = [state.level, state.inns.find((i) => i.story === story)?.level];
  Object.assign(state, { story, group });
  if (fits) state.level = fits;
  state.told = fits && fits !== was ? `They are level ${fits}, so your hero is too. Look over the picks again.` : "";
  refresh();
}

/** What the last button does, by who the hero joins. */
function sending() {
  const { rising, level } = state.draft;
  const done = rising ? `Go up to level ${level}` : state.story ? "Join the story" : "Save this hero";
  $("next").textContent = state.at === steps().length - 1 ? done : "Next";
  $("level").disabled = Boolean(state.story);
}

/** The last step of a new level: all it brings, and which of it nobody has looked at. */
function levelling() {
  const box = div("hero-group");
  const list = div("gains");
  for (const gain of state.draft.gains) {
    const row = div("gain");
    row.append(div("gain-what", gain.what), div("gain-name", gain.name));
    if (gain.guess) row.append(div("pick-tag", "Suggested"));
    if (gain.text) row.append(div("gain-text", gain.text));
    list.append(row);
  }
  const table = document.createElement("table");
  table.id = "before-after";
  const head = table.insertRow();
  for (const word of ["", `Level ${state.draft.level - 1}`, `Level ${state.draft.level}`]) head.insertCell().textContent = word;
  const now = new Map(state.draft.hero.numbers);
  for (const [label, value] of state.draft.before) {
    const row = table.insertRow();
    for (const word of [label, value, now.get(label)]) row.insertCell().textContent = word;
    if (now.get(label) !== value) row.className = "moved";
  }
  box.append(list, div("group-title", "Before and after"), table);
  return box;
}

function again() {
  Object.assign(state, {
    answers: {}, looks: {}, at: 0, name: "", saved: null, draft: null, before: null, told: "", scored: false,
    seed: Math.floor(Math.random() * 1e6), open: new Set(), find: {}, shelf: {},
  });
  refresh();
}

function drawHero() {
  const { hero, rising } = state.draft;
  // A level is measured from the one before it, a new hero from the last pick.
  if (rising) state.before = new Map(state.draft.before);
  drawMini();
  $("hero-looks").hidden = rising || hero.mini.shape !== "person";
  $("hero-title").textContent = hero.title;
  const table = emptied($("hero-numbers"));
  for (const [label, value] of hero.numbers) {
    const row = table.insertRow();
    row.insertCell().textContent = label;
    const cell = row.insertCell();
    cell.textContent = value;
    const moved = value - (state.before?.get(label) ?? value);
    if (moved) cell.append(div(moved > 0 ? "up" : "down", `${moved > 0 ? "▲" : "▼"} ${Math.abs(moved)}`));
  }
  $("hero-holds").textContent = hero.holds ? `In hand: ${hero.holds}` : "";
  $("hero-belt").textContent = hero.belt ? `On the belt: ${hero.belt}` : "";
  const warn = emptied($("warnings"));
  for (const line of state.draft.warnings) warn.append(div("warning", line));
  $("hero-skills").textContent = certain("Trained in", hero.skills, hero.unpicked);
  $("hero-god").textContent = hero.god ? `Follows ${hero.god}` : "";
  $("hero-beast").textContent = hero.beast ? `Goes with ${hero.beast}` : "";
  $("hero-speaks").textContent = certain("Speaks", hero.speaks, hero.unspoken);
  $("skills").hidden = !state.draft.skills.length;
  drawSkillList($("skills-list"), state.draft.skills);
  drawLacks($("lacks"), state.draft.lacks);
}

/** What a hero has for certain, and how much more of it there is to pick. */
function certain(what, has, open) {
  const more = open ? `${open} ${has.length ? "more " : ""}to pick` : "";
  return has.length || more ? `${what}: ${[has.join(", "), more].filter(Boolean).join(", and ")}` : "";
}

/** How many picks a step asks for, and how many of them are still a guess. */
function toPick(step) {
  const slots = (step.groups ?? []).flatMap((g) => g.slots);
  // Nobody has to trade. Giving a thing up does ask what comes in its place.
  if (step.key === "swap" && !slots.some((s) => s.id.startsWith("in:"))) return [0, 0];
  const real = slots
    .filter((s) => s.id !== "way:0" && (s.learnt || s.options.filter((o) => !o.asks).length > 1));
  // The six scores always stand somewhere: seen or moved is settled. #2112.
  const seen = step.key === "ability" && (state.scored || real.some(pickOf));
  return [real.length, seen ? 0 : real.filter((s) => !pickOf(s)).length];
}

function draw() {
  const all = steps();
  const now = all[state.at];
  const nav = emptied($("steps"));
  all.forEach((s, i) => {
    const [asked, left] = toPick(s);
    const b = button(s.title, !left && (asked || i < state.at) ? "done" : "", () => go(i));
    if (left && i < state.at) b.append(div("left", `${left} to pick`));
    if (i === state.at) b.setAttribute("aria-current", "step");
    nav.append(b);
  });
  $("step-title").textContent = now.title;
  const asks = all.some((s) => s.key !== "swap" && s.groups?.length);
  $("step-note").textContent = now === LEVEL && !asks ? EASY : now.note;
  const link = emptied($("step-link"));
  if (now.link)
    link.append(button(now.link.label, "more", () => go(all.findIndex((s) => s.key === now.link.step))));
  const undone = state.draft.undone;
  say(undone.length ? `That change undid these picks: ${undone.join(", ")}. Pick again, or keep what is suggested.` : state.told);
  const box = emptied($("groups"));
  if (now === LEVEL) box.append(levelling());
  else if (now === NAME) box.append(naming());
  else if (now.key === "ability") box.append(abilities(now));
  else for (const g of now.groups) box.append(choices(g));
  if (now.given?.length) box.append(given(now.given));
  lookAgain(now);
  drawHero();
  $("back").disabled = state.at === 0;
  $("rest").hidden = state.at === all.length - 1;
  const { rising } = state.draft;
  sending();
  if (rising) document.querySelector("header h1").textContent = document.title = "Level up";
  $("leave").textContent = rising ? "Back to the story" : "Never mind";
  $("level").parentElement.hidden = rising;
  $("next").disabled = Boolean(state.saved);
}

function go(at) {
  if (steps()[state.at].key === "ability") state.scored = true;
  state.told = "";
  state.at = Math.max(0, Math.min(steps().length - 1, at));
  state.draft.undone = [];
  state.before = null;
  draw();
  $("groups").scrollTop = 0;
}

/** Send the inn its hero, or word that nobody is coming, and go back there. */
async function join(hero) {
  try {
    await call(`/api/story/${state.story}/hero`, hero, "POST");
    location.href = `./story.html?story=${state.story}`;
  } catch (err) {
    $("next").disabled = false;
    say(`That did not work: ${err.message}`);
  }
}

async function save() {
  if (state.story) {
    $("next").disabled = true;
    await join({ ...picks(), name: state.name, looks: wholeLook(self()) });
    return;
  }
  if (!state.group.trim()) {
    say("Say who they join first: pick one, or give a new group a name.");
    (document.querySelector(".join") ?? $("hero-group")).focus();
    return;
  }
  $("next").disabled = true; // a second click would save a second hero
  try {
    state.saved = await call("/api/hero", { ...picks(), name: state.name, looks: wholeLook(self()) });
    await joinable();
    draw();
  } catch (err) {
    $("next").disabled = false;
    say(`The hero was not saved: ${err.message}`);
  }
}

$("hero-looks").addEventListener("click", () => {
  openLooks($("looks-panel"), [self()], (hero) => {
    state.looks = hero.looks;
    drawMini();
  });
});
$("detail-card").addEventListener("scroll", below);
addEventListener("resize", below);
$("leave").hidden = !AT_INN;
$("leave").addEventListener("click", () => {
  // A level waits until it is picked. An inn is told that nobody is coming.
  if (state.draft?.rising) location.href = `./story.html?story=${state.story}`;
  else join(null);
});
$("back").addEventListener("click", () => go(state.at - 1));
$("rest").addEventListener("click", () => go(steps().length - 1));
$("next").addEventListener("click", () => (state.at === steps().length - 1 ? save() : go(state.at + 1)));
$("level").value = state.level;
$("level").addEventListener("change", () => {
  state.level = Math.min(10, Math.max(1, Math.round(Number($("level").value)) || 1));
  $("level").value = state.level;
  refresh();
});

onFeedback(() => ({ ...picks(), hero: state.name, looks: state.looks, step: state.at, open: state.look }));
onRestart({ keeps: () => ({ ...picks(), looks: state.looks, name: state.name, at: state.at, scored: state.scored }) });
if (kept?.page) {
  Object.assign(state, kept.page);
  $("level").value = state.level;
}
/** Who this hero could join: a party at an inn, or a group of the player's own. #2427. */
async function joinable() {
  try {
    const { groups, inns } = await call("/api/party");
    Object.assign(state, { groups, inns });
    if (state.draft && steps()[state.at] === NAME && !document.activeElement?.closest(".naming")) draw();
  } catch { /* A new group can still be named. */ }
}
if (!AT_INN) joinable();
refresh();
