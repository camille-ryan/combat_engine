// The story page. Vanilla ES module, no build step, like the rest of web/.
//
// The server holds the campaign and plays one scene at a time on a worker
// thread; this polls it. The endpoints are all hardcoded here, the way
// `app.js` hardcodes its own; `gear.js` has the one for what a hero wears:
//
//   POST /api/story                start a campaign
//   GET  /api/story/{id}           where it is, and every line so far
//   POST /api/story/{id}/advance   play the next scene
//   POST /api/story/{id}/rest      stop between two scenes, for a while or a night
//   POST /api/story/{id}/raise     ask again about one of the dead
//   POST /api/story/{id}/cure      have a hero cured of a disease
//   POST /api/story/{id}/read      have a ritual read what nobody can
//   POST /api/story/{id}/wake      load the storyteller's model, while they read
//   POST /api/story/{id}/say       the line the person typed
//   POST /api/story/{id}/hero      a hero the story waits for (hero.js sends it)
//   GET  /api/story/{id}/next      the adventures this party could go on to
//   POST /api/story/{id}/play-on   go on to one of them
//
// **Every line carries a `kind`** -- scene, recall, roll, mine, dm, note,
// exit -- and the kind becomes a CSS class. That is the whole reason #930
// existed: who wrote a line governs how much a reader should trust it, and
// the page is where that has to be visible.

import { openFind, openForSale, openGear, openShop } from "./gear.js";
import { hideCard, showCardAbove } from "./card.js";
import { bookName, div } from "./dom.js";
import { createBars, whoTries } from "./speak.js";
import { createCrew } from "./crew.js";
import { drawHands, WHO, whoSays } from "./hands.js";
import { askSpends, mayThey, NO, YES } from "./spend.js";
import { dressed } from "./looks.js";
import { paintMini } from "./minis.js";
import { onFeedback } from "./feedback.js";
import { onRestart } from "./restart.js";
import { drawMap } from "./map.js";
import { drawLacks, drawSkillList, signed } from "./skills.js";

const POLL_MS = 700;

const state = {
  id: null,
  now: null,     // the story as it last came
  turn: 0,       // goes up with every answer, so that an older poll is known
  cards: {},      // what the party knows of each name in the lines
  shown: 0,      // how many lines are already on the page
  timer: null,
  choices: "",    // the question whose buttons are on the page
  rests: "",      // the rests whose buttons are on the page
  readies: "",    // the same for what is made ready after a night
  groups: [],     // the player's saved groups, with who is in each
  party: "",      // the heroes drawn at the top of the page
  offered: false, // whether this ending's next adventures are already listed
};

const $ = (id) => document.getElementById(id);

// -- settings, beside the fight page's own localStorage keys ---------------

const KEYS = { god: "dnd4e.godmode", scripted: "dnd4e.scripted", fights: "dnd4e.fights", death: "dnd4e.death" };

/** What each choice at the inn is called on its button. A person's says who they are. */
const INN = {
  yes: "Yes, that is who I mean",
  again: "Describe them again",
  name: "Another name",
  people: "Another ancestry",
  class: "Another class",
  nobody: "Nobody after all",
  friend: "Bring a friend you describe",
  make: "Make another hero",
  "set out": "Set out",
};

function readSetting(key) {
  return localStorage.getItem(key) === "1";
}

function writeSetting(key, on) {
  localStorage.setItem(key, on ? "1" : "0");
}

function loadSettings() {
  $("opt-god").checked = readSetting(KEYS.god);
  $("opt-scripted").checked = readSetting(KEYS.scripted);
  // One that is on must not hide: it changes the whole story.
  $("more").open = $("opt-god").checked || $("opt-scripted").checked;
  $("opt-fights").replaceChildren(...WHO.map(([value, words]) => new Option(words, value)));
  // The player's own hero is theirs unless they say otherwise. "" is from when nobody had to
  // say it, so it's no choice.
  const fights = localStorage.getItem(KEYS.fights);
  $("opt-fights").value = fights === "nobody" ? "" : fights === "all" ? "all" : "own";
  $("opt-death").value = localStorage.getItem(KEYS.death) === "companion" ? "companion" : "end";
}

// -- drawing ---------------------------------------------------------------

const KINDS = { hero: "One of your party", person: "A person", place: "A place", group: "A group", creature: "A creature", thing: "A thing", idea: "A belief" };

/** Put a line on the page with the first of each name in it marked. #2357. */
function markNames(el, text, names = []) {
  const found = [];
  for (const { word, key } of names) {
    // The dash may have been changed, so the server's words are looked for, not counted to.
    const safe = word.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    const at = text.search(new RegExp(`(?<![\\p{L}\\p{N}_])${safe}(?![\\p{L}\\p{N}_])`, "u"));
    if (at >= 0 && !found.some((f) => at < f.at + f.word.length && f.at < at + word.length)) found.push({ at, word, key });
  }
  let from = 0;
  for (const { at, word, key } of found.sort((a, b) => a.at - b.at)) {
    el.append(text.slice(from, at), nameMark(word, key));
    from = at + word.length;
  }
  el.append(text.slice(from));
}

function nameMark(word, key) {
  const mark = document.createElement("span");
  mark.className = `named named-${state.cards[key]?.kind || "other"}`;
  mark.textContent = word;
  mark.tabIndex = 0;
  mark.setAttribute("role", "button");
  mark.dataset.key = key;
  const show = () => {
    showCardAbove(nameCard(word, state.cards[key] || {}), mark);
    mark.setAttribute("aria-describedby", "card");
  };
  const hide = () => {
    hideCard();
    mark.removeAttribute("aria-describedby");
  };
  mark.addEventListener("pointerenter", show);
  mark.addEventListener("focus", show);
  mark.addEventListener("click", show);
  mark.addEventListener("pointerleave", hide);
  mark.addEventListener("blur", hide);
  mark.addEventListener("keydown", (e) => e.key === "Escape" && hide());
  return mark;
}

/** What the party knows of a name. The server sends only what they do know. */
function nameCard(word, { kind, says = [], rolls = [], first }) {
  const card = div("name-card");
  card.append(div("card-name", word));
  if (KINDS[kind]) card.append(div("card-lead", KINDS[kind]));
  for (const line of says) card.append(div("card-does", line));
  for (const roll of rolls) {
    card.append(div("card-kind", `${roll.who[0].toUpperCase()}${roll.who.slice(1)} knew this, by a roll of ${roll.skill[0].toUpperCase()}${roll.skill.slice(1)}:`));
    for (const line of roll.says) card.append(div("card-does", line));
  }
  if (first) card.append(div("card-kind", `First named in: ${first}`));
  return card;
}

/** What was just typed, as typed, until the story's own line of it comes. #2682. */
function showSent(text) {
  const el = div("line-mine line-sent", text);
  // A reader would hear it twice.
  el.setAttribute("aria-hidden", "true");
  $("transcript").append(el);
  $("transcript").scrollTop = $("transcript").scrollHeight;
}

const dropSent = () => { $("transcript").querySelector(".line-sent")?.remove(); };

function addLines(lines) {
  const box = $("transcript");
  if (lines.length !== state.shown) dropSent();
  for (const line of lines.slice(state.shown)) {
    const el = document.createElement("div");
    // `line-<kind>` is what `style.css` colours and what `browser.py`
    // asserts on. Renaming one is a two-file change.
    el.className = `line line-${line.kind}`;
    // Adventures are typed with two hyphens for a dash.
    markNames(el, line.text.replaceAll(" -- ", " \u2014 "), line.names);
    box.appendChild(el);
  }
  // Only for something new: the page asks again and again, and somebody may be reading back.
  if (lines.length !== state.shown) box.scrollTop = box.scrollHeight;
  state.shown = lines.length;
}

const unhurt = (hero) => hero.hp === null || hero.hp >= hero.hp_max;

/** How a hero is holding up, in words. */
function heroSays(hero) {
  const count = (n, what) => `${n} ${what}${n === 1 ? "" : "s"}`;
  return hero.dead ? "dead" : [
    unhurt(hero) ? "unhurt" : `${hero.hp} of ${hero.hp_max} hit points`,
    hero.surges === null ? "all healing surges"
      : hero.surges_max ? `${hero.surges} of ${count(hero.surges_max, "healing surge")}`
        : count(hero.surges, "healing surge"),
    ...(hero.beast ? [`with ${hero.beast}`] : []),
    ...(hero.items ? [count(hero.items, "item")] : []),
    ...(hero.weak ? ["still weak from being dead: -1 to attack, to save and to use a skill"] : []),
  ].join(", ");
}

/** Gold and experience in words. The sums, and what the next level takes, are the server's. #2460. */
function purseSays({ level, xp, next, ready, gold }) {
  const n = (x) => x.toLocaleString("en-US");
  return `Level ${level}, ${n(xp)}${next === null ? "" : ` of ${n(next)}`} XP${ready ? `, level ${level + 1} comes after this scene` : ""}, ${n(gold)} gold`;
}

const capital = (text) => text[0].toUpperCase() + text.slice(1);

/** One hero: a name, a bar, the numbers in words, and between scenes what they wear. */
function heroChip(hero, gear, leave) {
  const whole = unhurt(hero);
  const chip = document.createElement("div");
  chip.className = `hero${hero.dead ? " hero-dead" : ""}`;
  const name = document.createElement("b");
  name.textContent = hero.name[0].toUpperCase() + hero.name.slice(1)
    + (hero.yours ? " (you)" : "");
  const bar = document.createElement("span");
  bar.className = "hero-bar";
  const full = document.createElement("i");
  full.style.width = `${whole ? 100 : Math.max(0, (100 * hero.hp) / hero.hp_max)}%`;
  bar.append(full);
  const says = document.createElement("span");
  says.className = "hero-says";
  // At the inn who they are matters, and nobody is hurt yet.
  says.textContent = leave ? capital(leave.who) : heroSays(hero);
  const purse = document.createElement("span");
  purse.className = "hero-says hero-purse";
  purse.textContent = purseSays(hero);
  chip.append(name, bar, says, purse);
  if (leave) {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "hero-gear hero-leave";
    b.textContent = "Send away";
    b.setAttribute("aria-label", `Send away: ${hero.name}`);
    b.addEventListener("click", () => {
      for (const each of document.querySelectorAll(".hero-leave, .choice-button")) each.disabled = true;
      leave.act();
    });
    chip.append(b);
  }
  if (gear) {
    const b = document.createElement("button");
    b.type = "button";
    b.className = `hero-gear${hero.better || hero.asked ? " hero-better" : ""}`;
    b.textContent = hero.asked ? "Gear: something to choose" : hero.better ? "Gear: something better in the pack" : "Gear";
    b.setAttribute("aria-label", `Gear: ${hero.name}`);
    b.addEventListener("click", gear);
    chip.append(b);
  }
  return chip;
}

/** What somebody would be better at than anyone in the party, most of all first. #2403. */
function helpsWith(skills) {
  const most = [...skills].sort((a, b) => b.up - a.up);
  if (!most.length) return "";
  const said = most.slice(0, 4).map((s) => `${capital(s.ref)} ${signed(s.bonus)} (${s.up} better)`);
  const more = most.length - said.length;
  return `Raises your party in ${said.join(", ")}${more ? `, and ${more} more` : ""}.`;
}

/** A question answered with a button: who comes along, or a hero to make. */
function drawChoices(asked) {
  const hero = asked && asked.kind === "hero";
  const level = asked && asked.kind === "level";
  const check = asked && asked.kind === "try";
  const fight = asked && asked.kind === "fight";
  const door = asked && asked.kind === "door";
  const heir = asked && asked.kind === "heir";
  const raise = asked && asked.kind === "raise";
  const near = asked && asked.kind === "near";
  const spend = asked && asked.kind === "spend";
  const on = Boolean(asked) && (hero || level || check || fight || door || heir || raise || near || spend || asked.kind === "choose");
  $("choosing").hidden = !on;
  // Drawn once per question: a poll must not swap a button under a click.
  const now = on ? JSON.stringify([asked, state.fight, state.few, [...(state.mapped || [])]]) : "";
  if (now === state.choices) return;
  state.choices = now;
  if (!on) return;
  $("choosing-prompt").textContent = spend ? mayThey(asked.options[0]) : !fight ? asked.prompt
    : state.fight.over ? "The fight is over." : `A fight! ${state.few ? "Your hero is" : "Your heroes are"} waiting for you.`;
  const button = (words, more, act, mini, looks) => {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "choice-button";
    const head = document.createElement("b");
    head.textContent = words;
    if (mini) b.append(paintMini(dressed({ side: "pc", id: words, label: words, role: "", mini, looks })).face);
    b.append(head);
    if (more) b.append(more);
    b.addEventListener("click", () => {
      for (const each of $("choices").children) each.disabled = true;
      act();
    });
    return b;
  };
  const page = () => { location.href = `./hero.html?story=${state.id}`; };
  if (level) {
    $("choices").replaceChildren(
      button("Choose what they learn", "Powers, feats and the rest, one at a time.", page),
      button("Pick for me", "They learn what suits them best.", () => leaveIt()));
    return;
  }
  if (fight) {
    const board = () => { location.href = `./index.html?fight=${state.fight.id}&story=${state.id}`; };
    $("choices").replaceChildren(...(state.fight.over
      ? [button("Go on with the story", "", () => answer({ pick: 0 })),
        button("Look at the board", "See how it ended.", board)]
      : [button("Play the fight", state.few ? "Move your hero on the board." : "Move your heroes on the board.", board),
        button("Play it for me", "The computer fights the rest of it.", async () => {
          if (await askFirst(state.fight.spends)) return answer({ pick: 1 });
          state.choices = "";
          return drawChoices(asked);
        })]));
    return;
  }
  if (door) {
    // What is on the party's map is picked there. #1795.
    const ways = (back) => asked.options.map((o, i) => [o, i]).filter(([o, i]) => o.back === back && !state.mapped.has(i))
      .map(([o, i]) => button(o.says[0].toUpperCase() + o.says.slice(1), "", () => answer({ pick: i })));
    const behind = ways(true);
    if (behind.length) {
      const head = document.createElement("h3");
      head.textContent = "Go back to";
      behind.unshift(head);
    }
    const hint = document.createElement("p");
    hint.className = "choices-hint";
    hint.textContent = `${state.mapped.size ? "Pick a place on the map" : "Pick"} first. You can still rest, or stop for the night, before you go in.`;
    $("choices").replaceChildren(...ways(false), ...behind, hint);
    return;
  }
  if (spend) {
    $("choices").replaceChildren(button(YES, "", () => answer({ pick: 0 })), button(NO, "", () => answer({ pick: 1 })));
    return;
  }
  if (near) {
    $("choices").replaceChildren(...asked.options.map((o, i) => button(o.says, "", () => answer({ pick: i }))));
    return;
  }
  if (raise) {
    const [o] = asked.options;
    const hint = document.createElement("p");
    hint.className = "choices-hint";
    hint.textContent = o.penalty;
    $("choices").replaceChildren(
      button(`Bring ${o.name} back`, `${o.by} can do it. It costs ${o.price} of the party's ${o.purse} gold. ${o.takes}`, () => answer({ pick: 0 })),
      button("Not now", "You can still do it later, between scenes.", () => answer({ pick: 1 })), hint);
    return;
  }
  if (heir) {
    $("choices").replaceChildren(...asked.options.map((o, i) => {
      if (o.make) {
        return button("Make a new hero", `Level ${o.make}. They join the others here.`, async () => {
          await answer({ pick: i });
          if (state.asked === "hero") page();
        });
      }
      const said = heroSays(state.heroes[o.slot]);
      return button(o.name[0].toUpperCase() + o.name.slice(1),
        `${said[0].toUpperCase()}${said.slice(1)}.`, () => answer({ pick: i }), o.mini);
    }));
    return;
  }
  if (check) {
    const several = new Set(asked.options.map((o) => o.who)).size > 1;
    $("choices").replaceChildren(...asked.options.map((o, i) =>
      button(tryName(o, several), trySays(o), () => answer({ pick: i }))));
    return;
  }
  // A hero kept in a group may come to an inn too. #2427.
  const place = hero || asked.options.some((o) => o.ref === "make");
  const bring = place && state.groups.length
    ? [button(BRING, "They come as you last kept them.", () => bringOne(asked, button))] : [];
  $("choices").replaceChildren(...(hero
    ? [button("Make a hero", `Level ${asked.options[0].level}.`, page), ...bring]
    : asked.options.map((o, i) => {
      // Those already coming are sent away from beside their own name. #2344.
      if (o.ref.startsWith("leave ")) return null;
      // One of a long list says itself, and its ref means nothing to a player.
      if (o.key === "people" || o.key === "class") {
        return button(o.ref === "none" ? "None of these" : capital(o.text), "", () => answer({ pick: i }));
      }
      if (o.key === "friend") return button(INN[o.ref], "", () => answer({ pick: i }), o.mini);
      const person = o.ref.startsWith("ask ") && o.ref.slice(4);
      // "NAME, a such-and-such: what they do". The name is on the button already.
      const about = o.text.replace(`${person}, `, "");
      return button(person ? `Ask ${person} to join you` : INN[o.ref] || o.ref,
        person ? [`${capital(about)}.`.replace(/([.!?])\.$/, "$1"), helpsWith(o.skills)].filter(Boolean).join(" ") : o.ref === "set out" ? o.text[0].toUpperCase() + o.text.slice(1) : "",
        () => answer({ pick: i }), o.mini);
    }).filter(Boolean).concat(bring)));
}

const BRING = "Bring a hero you saved";

/** Every hero of the player's groups. One who can't come here says why when pressed. */
async function bringOne(asked, button) {
  const back = () => {
    state.choices = "";
    drawChoices(asked);
  };
  await savedGroups();
  const cards = state.groups.flatMap((g) => g.heroes.map((h, slot) =>
    button(h.name, `${capital(h.what)}, level ${h.level}. From ${g.name}.`, async () => {
      const res = await fetch(`/api/story/${state.id}/hero`, {
        method: "POST", headers: { "content-type": "application/json" },
        body: JSON.stringify({ group: g.name, slot }),
      });
      if (res.ok) return poll();
      const why = (await res.json().catch(() => ({}))).detail || "That did not work.";
      for (const each of $("choices").children) each.disabled = false;
      $("choosing-prompt").textContent = why;
    }, h.mini, h.looks)));
  $("choosing-prompt").textContent = "Which of your heroes comes along?";
  $("choices").replaceChildren(...cards, button("Back", "", back));
}

/** The groups a player has kept, and who is in each. */
async function savedGroups() {
  const res = await fetch("/api/party").catch(() => null);
  if (res?.ok) state.groups = (await res.json()).groups;
}

function tryName(o, several) {
  if (o.kind === "attack") return o.does[0].toUpperCase() + o.does.slice(1).replace(/\.$/, "");
  const does = o.kind === "help" ? `help ${o.leads} with ${o.ref}`
    : o.kind === "together" ? `${o.ref}, all together` : o.ref;
  const said = several && o.kind !== "together" ? `${o.who}: ${does}` : does;
  return said[0].toUpperCase() + said.slice(1);
}

/** What a choice in a skill challenge does, and how likely it is. The server works it out. */
function trySays(o) {
  if (o.kind === "attack") return "The talk ends here, and a fight begins.";
  if (o.kind === "help") {
    return `${o.leads}'s try works about ${o.theirs} times in 100. Your help works ${o.odds} times in 100 and makes it easier. If you slip, it gets harder.`;
  }
  const does = {
    lead: "",
    assist: `It only makes the next try easier, ${
      { nothing: "and a miss costs nothing", harder: "and a miss makes that harder" }[o.miss]
      || "but a miss still counts"}.`,
    together: "Everybody rolls, and enough of you must manage it.",
  }[o.kind];
  const words = (o.does || "").replace(/\.$/, "");
  const says = words ? `“${words[0].toUpperCase()}${words.slice(1)}.”` : "";
  return [says, `Works ${o.odds} times in 100.`, does].filter(Boolean).join(" ");
}

/** A skill challenge's score: a mark for every success it needs and every miss it allows. */
function drawTally(now) {
  $("tally").hidden = !now;
  if (!now) return;
  const row = (name, got, of, tone) => {
    const line = document.createElement("div");
    const marks = document.createElement("span");
    marks.className = "tally-marks";
    marks.setAttribute("aria-hidden", "true");
    marks.append(...Array.from({ length: of }, (_, i) => {
      const mark = document.createElement("i");
      mark.className = i < got ? `tally-${tone}` : "";
      return mark;
    }));
    line.append(`${name}: ${got} of ${of}`, marks);
    return line;
  };
  $("tally").replaceChildren(row("Successes", now.done, now.needs, "won"), row("Misses", now.failed, now.limit, "lost"));
}

/** Before the computer plays a hero of the player's own: may they use up what they carry? */
const askFirst = (heroes) => askSpends($("story-spend"), heroes, async (hero, yes) => {
  try {
    await call(`/api/encounter/${state.fight.id}/spend`, { actor_id: hero.id, yes });
    return true;
  } catch (no) {
    $("refused").textContent = `That did not work: ${no.message}`;
    $("refused").hidden = false;
    return false;
  }
});

/** Who plays whom in the fights, for this story. God mode has none to play. #2399. */
function drawWho(st) {
  const each = st.heroes.map((h, slot) => ({ slot, name: capital(h.name), plays: h.plays, dead: h.dead })).filter((h) => !h.dead);
  $("who-plays").hidden = st.god || st.over || !each.length;
  $("who-plays-sum").textContent = `In a fight, ${whoSays(each)}`;
  drawHands($("who-plays-list"), st.fights, each, async ({ who, one, plays }) => {
    delete $("who-plays-list").dataset.now;
    const handed = plays || who ? [] : (state.fight?.spends || [])
      .filter((h) => h.plays && (!one || capital(h.name) === one.name));
    if (!(await askFirst(handed))) return drawWho(st);
    await go("hands", one ? { slot: one.slot, plays } : { who });
  });
}

/** The map the party was given. It opens by itself when the story asks where to go. #1795. */
function drawTown(map, asked) {
  $("map").hidden = !map;
  if (!map) return;
  $("map-sum").textContent = map.title ? `The map: ${map.title}` : "The map";
  if (asked && !state.asking) $("map").open = true;
  state.asking = asked;
  drawMap($("map-box"), map, `/api/story/${state.id}/map?of=${encodeURIComponent(map.picture)}`,
    asked ? (option) => answer({ pick: option }) : null);
}

/** The party's skills in a challenge, closed until asked for. Pressing one only starts a
 *  line, for whoever is best at it: nothing is rolled from here. #2376, #2402. */
function drawSkills(skills, typing) {
  $("skills").hidden = !skills.length;
  const yours = ({ slot }) => state.heroes[slot]?.yours;
  drawSkillList($("skills-list"), skills, typing && ((row) => {
    const box = $("speech");
    const start = row.best.some(yours) ? `I use ${row.ref} to ` : `${row.best[0].who}, use ${row.ref} to `;
    box.value = [box.value.trim(), start].filter(Boolean).join(" ");
    hideCard();
    box.focus();
    typed();
  }));
}

/** What everybody has, and what the party got it for. #2460. */
function drawPurse(st) {
  const now = JSON.stringify([st.id, st.heroes, st.earned]);
  if (now === state.purse) return;
  state.purse = now;
  const rows = (texts) => texts.map((text) => {
    const li = document.createElement("li");
    li.textContent = text.replaceAll(" -- ", " \u2014 ");
    return li;
  });
  $("purse").hidden = !st.heroes.length;
  $("purse-heroes").replaceChildren(...rows(st.heroes.map((h) => `${capital(h.name)}: ${purseSays(h)}`)));
  $("purse-none").hidden = st.earned.length > 0;
  $("purse-earned").replaceChildren(...rows(st.earned));
}

/** What the party found and the player may pick. It can wait. */
function drawFinds(finds) {
  $("finds").hidden = !finds.length;
  const now = JSON.stringify([state.id, finds]);
  if (now === state.finds) return;
  state.finds = now;
  $("finds").replaceChildren(...finds.map(({ at, name, says }) => {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "choice-button";
    const head = document.createElement("b");
    head.textContent = `Pick what ${name} found`;
    b.append(head, says);
    b.addEventListener("click", () => openFind(state.id, at, draw));
    return b;
  }));
}

/** What a rest gives, said before it is pressed. */
const GIVES = {
  short: "Five minutes. Healing surges heal the hurt, and encounter powers come back.",
  night: "Health, healing surges and every power come back. Once a day.",
};

/** Who works the cure, what it costs, and how often it kills. Nobody presses without that. */
function cureSays(o) {
  if (o.missing) return o.missing;
  const pays = `${o.by} works the cure${o.scroll ? " from a scroll, which is used up" : ""}. It costs ${o.price} gold of the party's ${o.purse.toLocaleString("en")}.`;
  if (!o.kills) return `${pays} It can't kill ${o.name}.`;
  const risk = o.kills >= 100 ? `is sure to kill ${o.name}` : `kills ${o.name} ${o.kills} times in 100`;
  return `${pays} It ${risk}.${o.hurt ? " Rest first: the less hurt, the safer." : ""}`;
}

/** "the bowl, the lid and the axe" */
const all = (words) => [words.slice(0, -1).join(", "), words.at(-1)].filter(Boolean).join(" and ");

/** Who reads what nobody can, and what it costs. #1761. */
function readSays(o) {
  if (o.missing) return o.missing;
  const how = `${o.by} works a ritual${o.scroll ? " from a scroll, which is used up" : ""}, and can read it until the next night.`;
  return o.price ? `${how} It costs ${o.price} gold of the party's ${o.purse.toLocaleString("en")}.` : `${how} It costs nothing today.`;
}

/** The ways to pay whoever sells answers: gold, or a healing surge of one of the heroes. #2029. */
function answerWays({ who, gp, purse, left, missing, heroes }) {
  const more = `${who[0].toUpperCase()}${who.slice(1)} has ${left} more ${left === 1 ? "answer" : "answers"} to sell, until you move on.`;
  return [
    { label: `Buy an answer for ${gp} gold`, slot: null, missing,
      says: missing || `${more} The party has ${purse.toLocaleString("en")} gold.` },
    ...heroes.map(({ slot, name, surges }) => ({
      label: `Pay with a healing surge of ${name}`, slot,
      says: `${name} has ${surges} left. A night's sleep brings them back.`,
    })),
  ];
}

/** The two rests, between scenes. What one gives, or what stops it, is beside it. After them, any
 * of the dead who were left and can still be brought back, what the living can be cured of, what
 * nobody could read, and whoever sells answers. */
function drawRests(rests, raisable, ill, unread, selling) {
  $("rests").hidden = !rests;
  const now = JSON.stringify([rests, raisable, ill, unread, selling]);
  if (now === state.rests) return;
  state.rests = now;
  $("rests").replaceChildren(...(rests || []).flatMap(({ night, why }) => {
    const b = document.createElement("button");
    b.type = "button";
    b.textContent = night ? "Sleep for the night" : "Rest";
    b.disabled = Boolean(why);
    b.addEventListener("click", () => {
      for (const each of $("rests").querySelectorAll("button")) each.disabled = true;
      // One refused comes back just as it was, and has to be drawn again to be pressed.
      state.rests = "";
      rest(night);
    });
    const says = document.createElement("span");
    says.className = why ? "rest-why" : "rest-gives";
    says.textContent = why || GIVES[night ? "night" : "short"];
    return [b, says];
  }), ...raisable.map(({ at, name }) => {
    const b = document.createElement("button");
    b.type = "button";
    b.textContent = `Bring ${name} back to life`;
    b.addEventListener("click", async () => {
      b.disabled = true;
      state.rests = "";
      await go("raise", { at });
    });
    b.className = "rest-raise";
    return b;
  }), ...ill.flatMap((o) => {
    const b = document.createElement("button");
    b.type = "button";
    b.textContent = `Cure ${o.name} of ${o.called}`;
    b.disabled = Boolean(o.missing);
    b.addEventListener("click", async () => {
      b.disabled = true;
      state.rests = "";
      await go("cure", { slot: o.slot, ref: o.ref });
    });
    const says = document.createElement("span");
    says.className = o.missing ? "rest-why" : o.kills ? "rest-risk" : "rest-gives";
    says.textContent = cureSays(o);
    return [b, says];
  }), ...unread.flatMap((o) => {
    const b = document.createElement("button");
    b.type = "button";
    b.textContent = `Read the ${o.language.replace(/\b[a-z]/g, (c) => c.toUpperCase())} on ${all(o.about)}`;
    b.disabled = Boolean(o.missing);
    b.addEventListener("click", async () => {
      b.disabled = true;
      state.rests = "";
      await go("read", { language: o.language });
    });
    const says = document.createElement("span");
    says.className = o.missing ? "rest-why" : "rest-gives";
    says.textContent = readSays(o);
    return [b, says];
  }), ...(selling ? answerWays(selling) : []).flatMap(({ label, slot, missing, says }) => {
    const b = document.createElement("button");
    b.type = "button";
    b.textContent = label;
    b.disabled = Boolean(missing);
    b.addEventListener("click", async () => {
      b.disabled = true;
      state.rests = "";
      await go("ask", { slot });
    });
    const beside = document.createElement("span");
    beside.className = missing ? "rest-why" : "rest-gives";
    beside.textContent = says;
    return [b, beside];
  }));
}

/** A shop, between scenes, where the book has one. #2215. */
function drawShop(says, slot, waits) {
  $("shop").hidden = !says && !waits;
  const now = JSON.stringify([state.id, says, slot, waits]);
  if (now === state.shop) return;
  state.shop = now;
  const b = document.createElement("button");
  b.type = "button";
  b.textContent = "Go to the shop";
  b.addEventListener("click", () => openShop(state.id, slot));
  const line = document.createElement("span");
  line.className = "rest-gives";
  line.textContent = says;
  // What a dealer has can be looked at anywhere, not only in a shop. #2244.
  const look = document.createElement("button");
  look.type = "button";
  look.textContent = `Out for sale: ${waits}`;
  look.addEventListener("click", () => openForSale(state.id));
  const has = document.createElement("span");
  has.className = "rest-gives";
  has.textContent = "What the dealers have of yours, and how it stands.";
  $("shop").replaceChildren(...(says ? [b, line] : []), ...(waits ? [look, has] : []));
}

/** After a night's sleep: what each of the player's heroes has ready for the day. #2108. */
function drawReadies(readies) {
  $("readies").hidden = !readies.length;
  const now = JSON.stringify(readies);
  if (now === state.readies) return;
  state.readies = now;
  $("readies").replaceChildren(...readies.map(({ slot, name, places }) => {
    const one = div("ready-hero");
    one.append(div("ready-name", `${name} makes ready for the day`), ...places.map((place) => {
      const row = div("ready-place");
      row.setAttribute("role", "group");
      row.setAttribute("aria-label", place.kind === "poison" ? "A vial of" : "One of these");
      row.append(div("ready-says", place.kind === "poison" ? "A vial of:" : "One of these:"));
      for (const option of place.options) {
        const b = document.createElement("button");
        b.type = "button";
        b.textContent = option.name;
        b.setAttribute("aria-pressed", String(option.ref === place.now));
        b.addEventListener("click", async () => {
          if (option.ref === place.now) return;
          hideCard();
          await go("ready", { slot, place: place.id, ref: option.ref });
        });
        const show = () => option.does.length && showCardAbove(nameCard(option.name, { says: option.does }), b);
        b.addEventListener("mouseenter", show);
        b.addEventListener("focus", show);
        b.addEventListener("mouseleave", hideCard);
        b.addEventListener("blur", hideCard);
        row.append(b);
      }
      return row;
    }));
    return one;
  }));
}

/** Which of the player's heroes a riddle is for: `{ slot, name, of }`, or null with only
 * one of them standing. In a talk each has a bar of their own. #2444. */
function whoActs(st) {
  if (st.asking?.kind !== "puzzle") return null;
  const hero = st.heroes?.[st.asking.slot];
  if (!hero?.yours || st.heroes.filter((h) => h.yours && !h.dead).length < 2) return null;
  // "Ash, warlord", or the class alone for one nobody named.
  const at = hero.name.lastIndexOf(", ");
  return at < 0 ? { slot: st.asking.slot, name: `the ${hero.name}`, of: "" }
    : { slot: st.asking.slot, name: hero.name.slice(0, at), of: ` the ${hero.name.slice(at + 2)}` };
}

function draw(st) {
  $("module-name").textContent = bookName(st.module || "Story");
  // Between scenes the server is on the next one already, and its name gives it away.
  const between = st.dressing || st.gathering || ["door", "level", "heir", "raise"].includes(st.asking?.kind);
  $("scene-line").textContent = between ? "" : st.scene_name || "";
  // Drawn only when it changes: a poll must not swap a button under a click.
  // Who can still be sent away: "send away NAME, a such-and-such". #2344.
  const leaves = new Map((st.asking?.options || []).flatMap((o, i) => (o.ref?.startsWith("leave ")
    ? [[Number(o.ref.slice(6)), { who: o.text.slice(o.text.lastIndexOf(", ") + 2), act: () => answer({ pick: i }) }]] : [])));
  const party = JSON.stringify([st.id, st.dressing, st.heroes, [...leaves].map(([slot, l]) => [slot, l.who])]);
  if (party !== state.party) {
    state.party = party;
    $("party-line").replaceChildren(...(st.heroes || []).map((hero, slot) =>
      heroChip(hero, st.dressing && !hero.dead && (() => openGear(st.id, slot)), leaves.get(slot))));
  }
  state.now = st;
  const talk = bars.draw(st);
  const acts = whoActs(st);
  [...$("party-line").children].forEach((chip, slot) => {
    const on = slot === acts?.slot;
    chip.classList.toggle("hero-acts", on);
    if (on) chip.setAttribute("aria-current", "true");
    else chip.removeAttribute("aria-current");
  });
  state.cards = st.cards || {};
  if (st.asking || st.over) dropSent();
  addLines(st.lines || []);

  state.playing = !st.gathering && !st.over && (st.working || Boolean(st.asking));
  drawTally(st.challenge);
  state.asked = st.asking?.kind;
  state.fight = st.fight;
  state.heroes = st.heroes;
  drawLacks($("lacks"), st.lacks || []);
  drawPurse(st);
  $("crew").hidden = st.gathering || !st.heroes.length;
  drawSkills(st.skills || [], Boolean(st.asking) && st.asking.kind === "say");
  state.few = st.heroes.filter((h) => h.plays && !h.dead).length === 1;
  drawWho(st);
  // A door keeps its button beside the map: one press, as in a house with no map.
  state.mapped = new Set((st.map?.places || []).filter((p) => p.kind !== "door").map((p) => p.option).filter((o) => o !== null));
  drawTown(st.map, st.asking?.kind === "door");
  drawChoices(st.asking);
  drawFinds(st.finds || []);
  drawRests(st.rests, st.raisable || [], st.ill || [], st.unread || [], st.selling);
  drawReadies(st.readies || []);
  drawShop(st.shop || "", st.shopper || 0, st.for_sale || 0);
  const held = st.held || [];
  $("held").hidden = !held.length;
  $("held").replaceChildren(...held.map((words) => {
    const line = document.createElement("p");
    line.textContent = words;
    return line;
  }));
  const asking = Boolean(st.asking);
  const typing = asking && talk !== "busy" && ["say", "tell", "puzzle"].includes(st.asking.kind);
  const mayEnd = typing && st.asking.options.length > 0;
  $("asking").hidden = !typing;
  // A puzzle is kept in sight: guesses and hints push it up the page. #2207.
  const puzzle = typing && st.asking.kind === "puzzle";
  const fresh = puzzle && (st.lines || []).at(-1)?.text.trim() === st.asking.prompt.trim();
  // A riddle and the inn want the words. Only in a scene is there anything to do.
  const several = talk === "open";
  $("speech").hidden = several;
  $("how").hidden = !typing || several || st.asking.kind !== "say";
  if ($("how").hidden) showHeard({ speech: "", doing: "" });
  $("speech").placeholder = puzzle ? "say it in your own words" : acts ? `say something as ${acts.name}, or describe what they do` : "say something, or describe what you do";
  const what = several ? "What do your heroes do?" : "What would you like to do?";
  sends();
  $("asking-prompt").textContent = puzzle ? (!fresh ? st.asking.prompt : acts ? `What does ${acts.name}${acts.of} answer?` : "What is your answer?")
    : asking && st.asking.kind === "tell" ? st.asking.prompt : mayEnd ? `You may end the scene here, or go on. ${what}`
      : what;
  $("end-scene").hidden = !mayEnd;
  const theirs = typing && st.asking.kind === "say" ? st.moment || [] : [];
  $("moment").hidden = !theirs.length;
  $("moment").textContent = `${theirs.join(" ")} Speak first, or let them go on.`;
  // What the inn asks needs an answer. A talk goes on without one. #1776.
  $("listen").hidden = !typing || several || st.asking.kind !== "say";
  // Said anywhere else, it goes to the people who are there. #2363.
  $("hint").hidden = !typing || st.asking.kind !== "say" || st.scene_kind !== "skill_challenge";
  $("give-up").hidden = $("tries").hidden = !puzzle;
  $("tries").textContent = `You get ${st.tries} tries, and a wrong one may earn you a hint. If you give up, the story still goes on.`;
  $("over").hidden = !st.over || asking;
  $("over").textContent = {
    wiped: "The adventure is over. None of the heroes lived.",
    hero: "Your hero is dead. The story is over.",
    late: "Time ran out. The adventure is over.",
    taken: "Taken prisoner, and nobody came to the rescue. The story is over.",
  }[st.ended] || "The adventure is over.";
  const onward = st.over && !asking && st.ended === "module";
  $("next").hidden = !onward;
  if (onward && !state.offered) offerNext(st);
  state.offered = onward;
  // "Continue" only when the server is idle and there is more to play.
  $("advance").hidden = asking || st.over || st.working;
  // An inn nobody came out of can be walked into again.
  $("make-hero").href = st.gathering ? `./hero.html?story=${st.id}` : "./hero.html";
  $("advance").textContent = st.gathering ? "Find somebody to go" : "Continue";
  // The model's own phase, not an inference. #931. "thinking" is told only by one that
  // reasons first, and "content" from the first word of an answer. A line is shown when it
  // is whole, so the note stays while it is written. "content" is still told after the
  // answer, so that counts only while the server works. #2662.
  const thinking = st.phase === "thinking";
  const busy = st.working;
  $("waiting").hidden = !(thinking || busy || talk === "busy");
  $("waiting").textContent = st.waking ? "The storyteller is getting ready\u2026"
    : thinking ? "thinking\u2026" : st.phase === "content" ? "writing\u2026" : "working\u2026";
  // Whoever is on a button beside the box stays there.
  if (typing && !$("asking").contains(document.activeElement)) (several ? bars : $("speech")).focus();
}

// -- talking to the server -------------------------------------------------

async function call(path, body) {
  const res = await fetch(path, body
    ? { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body) }
    : { method: "POST" }).catch(() => { throw new Error("The game did not answer. Try again."); });
  if (!res.ok) {
    const said = await res.json().catch(() => ({}));
    throw new Error(typeof said.detail === "string" ? said.detail : `${path}: ${res.status}`);
  }
  return res.json();
}

async function poll() {
  if (!state.id) return;
  const at = state.turn;
  // Nobody answers in the middle of a restart. The next poll will.
  const res = await fetch(`/api/story/${state.id}`).catch(() => null);
  const st = res?.ok ? await res.json() : null;
  // Asked before the player's last answer, it would show the old question again.
  if (st && at === state.turn) draw(st);
}

function watch() {
  if (state.timer) clearInterval(state.timer);
  state.timer = setInterval(poll, POLL_MS);
}

async function start() {
  const body = {
    module: $("opt-module").value,
    seed: $("opt-seed").value === "" ? Math.floor(Math.random() * 1e6) : Number($("opt-seed").value) || 0,
    god: $("opt-god").checked,
    scripted: $("opt-scripted").checked,
    fights: $("opt-fights").value,
    on_death: $("opt-death").value,
    heroes: $("opt-heroes").value === "ready" ? "ready" : "own",
    group: $("opt-heroes").value.startsWith("group:") ? $("opt-heroes").value.slice(6) : "",
  };
  writeSetting(KEYS.god, body.god);
  writeSetting(KEYS.scripted, body.scripted);
  localStorage.setItem(KEYS.fights, body.fights || "nobody");
  localStorage.setItem(KEYS.death, body.on_death);
  $("start-why").textContent = "";
  let st;
  try {
    st = await call("/api/story", body);
  } catch (no) {
    $("start-why").textContent = `Could not start: ${no.message}`;
    return;
  }
  open(st);
  await advance();
}

/** Show this campaign from its first line. Its id goes in the address, to come back to. */
function open(st) {
  state.id = st.id;
  state.shown = 0;
  state.offered = false;
  state.choices = state.rests = "";
  history.replaceState(null, "", `?story=${st.id}`);
  $("transcript").textContent = "";
  $("settings").hidden = true;
  draw(st);
  watch();
  woken = 0;
  wake();
}

/** The stories to go on with, and a new one. With none open there is nothing to close it to. */
function showStart() {
  $("settings").hidden = false;
  $("settings-close").hidden = !state.id;
  listKept();
}

/** Back from making a hero, or from a reload. */
async function resume(id) {
  const res = await fetch(`/api/story/${encodeURIComponent(id)}`);
  if (res.ok) {
    open(await res.json());
    return;
  }
  showStart();
  if (res.status === 404) $("start-why").textContent = "That story is gone. Only the newest 30 are kept.";
}

/**
 * Send the story on, and draw where it is then. Whether it went. #2217.
 *
 * Refused, the reason is told and every button is drawn again: the one that was pressed
 * is grey by now, and would stay so.
 */
async function go(what, body) {
  state.turn += 1;
  try {
    const st = await call(`/api/story/${state.id}/${what}`, body);
    state.turn += 1;
    $("refused").hidden = true;
    draw(st);
    return true;
  } catch (no) {
    $("refused").textContent = `That did not work: ${no.message}`;
    $("refused").hidden = false;
    state.choices = state.rests = "";
    await poll();
    return false;
  }
}

async function answer(body) {
  return go("say", body);
}

/** The hero takes the suggestions for the level. */
async function leaveIt() {
  await go("hero");
}

/** The stories to go back to, the last one played first. #2243. */
async function listKept() {
  const res = await fetch("/api/stories");
  const found = (res.ok ? await res.json() : []).filter((k) => k.id !== state.id);
  $("kept").hidden = !found.length;
  $("kept-list").replaceChildren(...found.map((k) => {
    const link = document.createElement("a");
    const [name, says] = [document.createElement("b"), document.createElement("span")];
    link.href = `./story.html?story=${k.id}`;
    name.textContent = bookName(k.adventure) + (k.scene && !k.over ? `: ${k.scene}` : "");
    const when = new Date(k.when * 1000).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
    says.textContent = `${k.over ? "Finished. " : ""}${k.heroes.join(", ")}. Last played ${when}.`;
    link.append(name, says);
    return link;
  }));
}

const adventure = (f) => new Option(`${bookName(f.id)} (level ${f.level})`, f.module);

/** List what this party could play next. The server leaves out what it has finished. */
async function offerNext(st) {
  const res = await fetch(`/api/story/${st.id}/next`);
  const found = res.ok ? await res.json() : [];
  $("next-module").replaceChildren(...found.map(adventure));
  $("next-module").disabled = $("play-on").disabled = !found.length;
  $("next-why").textContent = found.length
    ? `Your heroes are level ${st.level}. They start out rested.`
    : "There is no other adventure here to go on to.";
}

async function playOn() {
  $("play-on").disabled = true;
  try {
    draw(await call(`/api/story/${state.id}/play-on`, { module: $("next-module").value }));
    await advance();
  } catch (no) {
    $("next-why").textContent = `Could not go on: ${no.message}.`;
  } finally {
    $("play-on").disabled = false;
  }
}

async function rest(night) {
  await go("rest", { night });
}

const bars = createBars($("bars"), { answer, again: () => draw(state.now), onType: wake, onChange: sends });

/** With a bar for each hero, sending them all empty is a choice, and the button says so. */
function sends() {
  $("send").textContent = !$("bars").hidden && bars.silent() ? "Everybody just listens" : "Send";
}

/** What the player says their line is, `say` or `do`. Empty is for the server to read. #2352. */
let how = "";
let reading = 0;
/** The player tries this line themselves, and not the companion it asks. #2381. */
let mine = false;

/** How the line in the box would be taken: both halves, where it is some of each. */
function showHeard({ speech, doing, who = [] }) {
  showWho(who);
  $("how-say").setAttribute("aria-pressed", String(Boolean(speech)));
  $("how-do").setAttribute("aria-pressed", String(Boolean(doing)));
  $("heard").hidden = !speech && !doing;
  $("heard").textContent = [speech && `You say: \u201c${speech}\u201d`, doing && `You do: ${doing}`].filter(Boolean).join("   ");
}

/** Which companion would try what the line asks, if it asks one. */
function showWho(who) {
  $("who-tries").hidden = !who.length;
  if (!who.length) return;
  $("who-tries-says").textContent = mine ? `You will try ${who.length > 1 ? "all of " : ""}this yourself.` : whoTries(who);
  $("try-myself").setAttribute("aria-pressed", String(mine));
}

async function hear() {
  const line = $("speech").value;
  const turn = ++reading;
  if (!line.trim()) [how, mine] = ["", false];
  if (!line.trim() || $("how").hidden) return showHeard({ speech: "", doing: "" });
  const got = await call("/api/heard", { line, how, story: state.id }).catch(() => null);
  // Typed on since, or sent. If the game did not answer, it reads the line when it is sent.
  if (got && turn === reading) showHeard(got);
}

/** Have the storyteller's model loaded by the time it is needed. The server asks for it once. */
let woken = 0;
function wake() {
  // A tab nobody is looking at has no use for it yet.
  if (!state.id || document.hidden || Date.now() - woken < 60000) return;
  woken = Date.now();
  fetch(`/api/story/${state.id}/wake`, { method: "POST" }).catch(() => {});
}

document.addEventListener("visibilitychange", () => { if (!woken) wake(); });

let pause = null;
function typed() {
  if ($("speech").value.trim()) wake();
  clearTimeout(pause);
  pause = setTimeout(hear, $("speech").value.trim() ? 150 : 0);
}

/** Say or Do, by hand. The same one again leaves it to the server. */
function take(as) {
  how = how === as ? "" : as;
  $("speech").focus();
  hear();
}

async function send() {
  const [line, as, own] = [$("speech").value.trim(), how, mine];
  if (!line || !state.id) return;
  $("speech").value = "";
  $("asking").hidden = true;
  typed();
  showSent(line);
  const took = await answer({ line, how: as, mine: own });
  if (!took) dropSent();
  if (!took && !$("speech").value) {
    $("speech").value = line;
    [how, mine] = [as, own];
    typed();
  }
}

/** Answer with a button. What is in the box stays there, for the next turn. */
async function press(body) {
  $("asking").hidden = true;
  await answer(body);
}

async function advance() {
  if (!state.id) return;
  $("advance").hidden = true;
  await go("advance");
}

// -- wiring ----------------------------------------------------------------

$("settings-open").addEventListener("click", showStart);
$("settings-close").addEventListener("click", () => { $("settings").hidden = true; });
$("start").addEventListener("click", () => { start(); });
$("send").addEventListener("click", () => { ($("bars").hidden ? { send } : bars).send(); });
$("end-scene").addEventListener("click", () => { press({ pick: 0 }); });
$("listen").addEventListener("click", () => { press({ speech: "", doing: "" }); });
$("hint").addEventListener("click", () => { press({ line: $("hint").textContent, how: "" }); });
$("give-up").addEventListener("click", () => { press({ speech: "we give up", doing: "" }); });
$("advance").addEventListener("click", () => { advance(); });
$("play-on").addEventListener("click", () => { playOn(); });
$("how-say").addEventListener("click", () => take("say"));
$("how-do").addEventListener("click", () => take("do"));
$("try-myself").addEventListener("click", () => {
  mine = !mine;
  $("speech").focus();
  hear();
});
$("speech").addEventListener("input", typed);
$("speech").addEventListener("keydown", (ev) => {
  if (ev.key === "Enter") send();
});

loadSettings();
// Nothing is playing until somebody starts one: a module is the user's own
// file and the server should not open one on a page load.
onFeedback(() => ({ story: state.id, lines: state.shown, asked: state.choices, playing: state.playing, fight: state.fight }));
onRestart({
  loses: () => (state.playing
    ? `You are in the middle of a ${state.fight ? "fight" : "scene"}. It would start over; everything before it is kept.` : ""),
});
const known = new URLSearchParams(location.search).get("story");
if (known) resume(known);
else showStart();
fetch("/api/adventures").then((res) => (res.ok ? res.json() : [])).then((found) => {
  const chosen = $("opt-module").value;
  if (found.length) $("opt-module").replaceChildren(...found.map(adventure));
  if (found.some((f) => f.module === chosen)) $("opt-module").value = chosen;
});
const listGroups = () => savedGroups().then(() => {
  for (const o of [...$("opt-heroes").options]) if (o.value.startsWith("group:")) o.remove();
  $("opt-heroes").append(...state.groups.map((g) => new Option(`My group: ${g.name}`, `group:${g.name}`)));
  // The inn may have asked before the groups were here.
  state.choices = "";
});
listGroups();
createCrew(() => state.id, listGroups);
