/**
 * Making a hero, one step at a time, with a pick already made in every one. #1950.
 * A hero who gains a level comes here too, for what the level gives: `draft.rising`. #1951.
 *
 * The page keeps only what the player picked. Every change sends all of it, and the server
 * answers with every step filled in: the player's picks, and its own for the rest. So
 * nothing is worked out here, and going back costs nothing.
 */

import { clear, div } from "./dom.js";
import { paintMini, recipeFor } from "./minis.js";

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
  draft: null,
  at: 0,
  name: "",
  //: How many of the server's names have been tried.
  named: 0,
  groups: [],
  //: Groups of choices whose whole list is showing, and what is typed to narrow one.
  open: new Set(),
  find: {},
  shelf: {},
  //: The numbers before the last pick, to show what it changed.
  before: null,
  saved: null,
};

/** The last step is the page's own: the server has no question for it. */
const NAME = { key: "name", title: "Name", note: "", groups: [] };
const LEVEL = { key: "level", title: "Level up", note: "This is what the new level brings.", groups: [] };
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

let asking = 0;
async function refresh() {
  const mine = ++asking;
  document.body.classList.add("busy");
  try {
    const draft = await call("/api/hero/draft", picks());
    if (mine !== asking) return; // a later pick is already on its way
    state.before = state.draft && new Map(state.draft.hero.numbers);
    state.draft = draft;
    state.level = draft.level;
    $("level").value = draft.level;
    state.answers = draft.answers;
    // The cards are drawn afresh: stay where the player was, on the button they pressed.
    const top = $("step").scrollTop;
    const on = document.activeElement?.dataset?.ref;
    draw();
    $("step").scrollTop = top;
    if (on) document.querySelector(`#groups [data-ref="${CSS.escape(on)}"]`)?.focus({ preventScroll: true });
  } catch (err) {
    say(`That did not work: ${err.message}`);
  } finally {
    if (mine === asking) document.body.classList.remove("busy");
  }
}

function say(text) {
  $("undone").textContent = text;
  $("undone").hidden = !text;
}

/** What the player picked in this group, in order. A suggestion is not a pick. */
const mine = (group) => group.slots.filter((s) => s.id in state.answers).map((s) => state.answers[s.id]);
const full = (group) => group.slots.length > 1 && mine(group).length >= group.slots.length;

/** Make these the group's picks, and leave its other slots open. */
function settle(group, refs) {
  group.slots.forEach((s, i) => {
    if (refs[i]) state.answers[s.id] = refs[i];
    else delete state.answers[s.id];
  });
  refresh();
}

/** Lists that close round the pick, so what it asks next is in sight. */
const CLOSES = { "race:": "Show the other people", "out:": "Show the others" };
const closes = (id) => Object.entries(CLOSES).find(([key]) => id.startsWith(key))?.[1];

/**
 * Pick `ref`, or put it back if it is picked. One pick alone is changed by picking another.
 * Of several, none is ever taken back for the player.
 */
function choose(group, ref) {
  const picked = mine(group);
  if (picked.includes(ref)) settle(group, picked.filter((r) => r !== ref));
  else if (full(group)) say("Unpick one first.");
  else if (closes(group.slots[0].id)) {
    state.open.delete(`${group.slots[0].id}/${group.title}`);
    settle(group, [ref]);
  }
  else settle(group, group.slots.length > 1 ? [...picked, ref] : [ref]);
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

function face(mini, label) {
  const { face: canvas } = paintMini(recipeFor({ side: "pc", id: label, label, role: "", mini }));
  return canvas;
}

function card(group, option) {
  // A weapon to learn is not a pick of its own: the feat that teaches it is.
  const costs = group.slots[0].id === "learn";
  const on = mine(group).includes(option.ref) || (costs && group.slots[0].picked === option.ref);
  const take = (fix) => {
    if (!on && full(group)) return say("Unpick one first.");
    for (const [slot, ref] of Object.entries(fix.answers)) {
      if (ref) state.answers[slot] = ref;
      else delete state.answers[slot];
    }
    if (on || costs) return refresh();
    return choose(group, option.ref);
  };
  // On a group that costs something, the card does what its first button says.
  const b = button("", "pick", () => {
    if (!costs) choose(group, option.ref);
    else if (option.fixes.length) take(option.fixes[0]);
  });
  b.dataset.ref = option.ref;
  if (option.why) b.classList.add("grey");
  b.setAttribute("aria-pressed", String(on));
  if (!on && full(group)) {
    b.setAttribute("aria-disabled", "true");
    b.title = "Unpick one first";
  }
  // What the hero gets here if the player leaves it.
  if (!on && group.slots.some((s) => s.picked === option.ref)) b.classList.add("would");
  if (option.mini) b.append(face(option.mini, option.label));
  const head = div("pick-head", option.label);
  if (group.suggested.includes(option.ref)) head.append(div("pick-tag", "Suggested"));
  if (option.follows) head.append(div("pick-tag", `Builds on ${option.follows}`));
  b.append(head);
  if (option.facts) b.append(div("pick-facts", option.facts));
  if (option.why) b.append(div("pick-why", option.why));
  for (const line of option.leads) b.append(div("pick-leads", line));
  if (option.text) b.append(div("pick-text", option.text));
  if (!option.fixes.length) return b;
  // Beside the card, not in it: a button cannot hold a button.
  const box = div("pick-box");
  const fixes = div("pick-fixes");
  for (const fix of option.fixes) {
    fixes.append(button(fix.label, "fix", () => take(fix)));
  }
  box.append(b, fixes);
  return box;
}

/** What to say above each part of a list. The first part needs no words. */
const PARTS = ["", "You can take these, but they do not play to this build's strengths:", "These need other gear:"];
const shelfOf = (o) => (o.why ? 2 : o.suits ? 0 : 1);

/** Every option of a group once: the suggested, then the rest as sent. A pick stays where it is. */
function listed(group) {
  const seen = new Map();
  for (const s of group.slots) for (const o of s.options) if (!seen.has(o.ref)) seen.set(o.ref, o);
  const rank = (o) =>
    group.suggested.includes(o.ref) ? 0 : o.follows ? 1 : shelfOf(o) + 2;
  return [...seen.values()].sort((a, b) => rank(a) - rank(b));
}

function choices(group) {
  return group.fold ? folded(group) : choicesOf(group);
}

function choicesOf(group) {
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
  const all = listed(group);
  const list = div("picks");
  // Every class, people and power is on the page, never behind a button.
  const short = id.startsWith("class:") || all.length <= FIRST;
  const whole = short || id.startsWith("power:") || id.startsWith("race:");
  const [picked] = mine(group);
  const shut = closes(id) && picked && !state.open.has(id);
  const fill = () => {
    clear(list);
    if (shut) {
      list.append(card(group, all.find((o) => o.ref === picked)));
      list.append(button(closes(id), "more", () => {
        state.open.add(id);
        draw();
      }));
      return;
    }
    const word = (state.find[id] || "").toLowerCase();
    const shelf = state.shelf[id] || "";
    const found = all.filter(
      (o) =>
        (!shelf || o.shelf === shelf) &&
        (!word || `${o.label} ${o.facts} ${o.why} ${o.leads.join(" ")} ${o.text}`.toLowerCase().includes(word)),
    );
    const shown = whole || state.open.has(id) ? found
      : found.filter((o, i) => i < FIRST || group.slots.some((s) => s.picked === o.ref));
    let part = 0;
    for (const o of shown) {
      if (shelfOf(o) > part && !group.suggested.includes(o.ref)) {
        part = shelfOf(o);
        list.append(div("picks-rest", PARTS[part]));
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
    const shelves = [...new Set(all.map((o) => o.shelf).filter(Boolean))].sort();
    if (shelves.length > 1) {
      const row = div("shelves");
      for (const name of ["", ...shelves]) {
        const chip = button(name || "All", "chip", () => {
          state.shelf[id] = name;
          for (const c of row.children) c.setAttribute("aria-pressed", String(c === chip));
          fill();
        });
        chip.setAttribute("aria-pressed", String(name === (state.shelf[id] || "")));
        row.append(chip);
      }
      box.append(row);
    }
  }
  fill();
  box.append(list);
  return box;
}

/** A group nobody has to open, under a lid that says what is in it. */
function folded(group) {
  const box = document.createElement("details");
  const lid = document.createElement("summary");
  lid.textContent = group.fold;
  box.className = "hero-fold";
  box.open = state.open.has(group.fold);
  box.addEventListener("toggle", () => state.open[box.open ? "add" : "delete"](group.fold));
  box.append(lid, choicesOf(group));
  return box;
}

/** The six numbers, a row each, with the abilities still free to take it. */
function abilities(groups) {
  const box = div("hero-group scores");
  for (const group of groups) {
    const [slot] = group.slots;
    const row = div("score");
    row.append(div("score-value", slot.prompt.match(/\d+/)[0]));
    for (const o of slot.options) {
      const b = button(o.label, "chip", () => place(group, slot, o.ref));
      b.dataset.ref = o.ref;
      b.setAttribute("aria-pressed", String(slot.picked === o.ref));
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
  if (state.story) return box;
  const group = field("Which group do they join?", document.createElement("input"));
  group.id = "hero-group";
  group.maxLength = 40;
  group.value = state.group;
  group.placeholder = "A new name starts a new group";
  group.setAttribute("list", "hero-groups");
  group.addEventListener("input", () => (state.group = group.value));
  const known = document.createElement("datalist");
  known.id = "hero-groups";
  for (const g of state.groups) known.append(new Option(g, g));
  box.append(known);
  if (state.saved) {
    box.append(div("saved", `${state.saved.name} has joined ${state.saved.group}: ${state.saved.heroes.join(", ")}.`));
    box.append(button("Make another", "more", again));
  }
  return box;
}

/** The last step of a new level: all it brings, and which of it nobody has looked at. */
function levelling() {
  const box = div("hero-group");
  const list = div("gains");
  for (const gain of state.draft.gains) {
    const row = div("gain");
    row.append(div("gain-what", gain.what), div("gain-name", gain.name));
    if (!gain.yours) row.append(div("pick-tag", "Suggested"));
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
    answers: {}, at: 0, name: "", saved: null, draft: null, before: null,
    seed: Math.floor(Math.random() * 1e6), open: new Set(), find: {}, shelf: {},
  });
  refresh();
}

function drawHero() {
  const { hero, rising } = state.draft;
  // A level is measured from the one before it, a new hero from the last pick.
  if (rising) state.before = new Map(state.draft.before);
  emptied($("hero-mini")).append(face(hero.mini, hero.title));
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
  const more = hero.unpicked ? `${hero.unpicked} ${hero.skills.length ? "more " : ""}to pick` : "";
  $("hero-skills").textContent = hero.skills.length || more
    ? `Trained in: ${[hero.skills.join(", "), more].filter(Boolean).join(", and ")}` : "";
}

function draw() {
  const all = steps();
  const now = all[state.at];
  const nav = emptied($("steps"));
  all.forEach((s, i) => {
    const b = button(s.title, i < state.at ? "done" : "", () => go(i));
    if (i === state.at) b.setAttribute("aria-current", "step");
    nav.append(b);
  });
  $("step-title").textContent = now.title;
  $("step-note").textContent = now.note;
  const undone = state.draft.undone;
  say(undone.length ? `That change undid these picks: ${undone.join(", ")}. A new one is suggested for each.` : "");
  const box = emptied($("groups"));
  if (now === LEVEL) box.append(levelling());
  else if (now === NAME) box.append(naming());
  else if (now.key === "ability") box.append(abilities(now.groups));
  else for (const g of now.groups) box.append(choices(g));
  drawHero();
  $("back").disabled = state.at === 0;
  $("rest").hidden = state.at === all.length - 1;
  const { rising, level } = state.draft;
  const done = rising ? `Go up to level ${level}` : state.story ? "Join the story" : "Save this hero";
  $("next").textContent = state.at === all.length - 1 ? done : "Next";
  if (rising) document.querySelector("header h1").textContent = document.title = "Level up";
  $("leave").textContent = rising ? "Back to the story" : "Never mind";
  $("level").parentElement.hidden = rising;
  $("next").disabled = Boolean(state.saved);
}

function go(at) {
  state.at = Math.max(0, Math.min(steps().length - 1, at));
  state.draft.undone = [];
  state.before = null;
  draw();
  $("step").scrollTop = 0;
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
    await join({ ...picks(), name: state.name });
    return;
  }
  if (!state.group.trim()) {
    say("Say which group they join first.");
    $("hero-group").focus();
    return;
  }
  $("next").disabled = true; // a second click would save a second hero
  try {
    state.saved = await call("/api/hero", { ...picks(), name: state.name });
    if (!state.groups.includes(state.saved.group)) state.groups.push(state.saved.group);
    draw();
  } catch (err) {
    $("next").disabled = false;
    say(`The hero was not saved: ${err.message}`);
  }
}

$("leave").hidden = !state.story;
$("leave").addEventListener("click", () => {
  // A level waits until it is picked. An inn is told that nobody is coming.
  if (state.draft?.rising) location.href = `./story.html?story=${state.story}`;
  else join(null);
});
$("level").disabled = Boolean(state.story);
$("back").addEventListener("click", () => go(state.at - 1));
$("rest").addEventListener("click", () => go(steps().length - 1));
$("next").addEventListener("click", () => (state.at === steps().length - 1 ? save() : go(state.at + 1)));
$("level").value = state.level;
$("level").addEventListener("change", () => {
  state.level = Math.min(10, Math.max(1, Math.round(Number($("level").value)) || 1));
  $("level").value = state.level;
  refresh();
});

call("/api/party").then((got) => (state.groups = got.names)).catch(() => {});
refresh();
