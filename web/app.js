// app.js — the page. One encounter, four panels.
//
// Reads EncounterStateDTO / ActorDTO / OptionDTO / PowerDTO / EventDTO exactly
// as plans/20260921-api-contract.md defines them. The only write is
// POST /api/encounter/{id}/act with {actor_id, action_index}.
//
// No coordinate arithmetic lives here — see coords.js. No rules knowledge
// either, and the roster is where that line is easiest to cross: "2 squares
// closer" is computed in engine/actions.py and printed here, because working
// out what a power could reach from a square nobody is standing on is a rules
// question (#332).
//
// The hover card is card.js; `div` and `clear` are dom.js, shared with it.

import * as anim from "./anim.js";
import { askNext, nextTime, openAsks, redrawAsks } from "./asks.js";
import { closeTray, drawBar, entriesOf } from "./bar.js";
import {
  creatureCard,
  hideCard,
  moveCard,
  powerCard,
  showCard,
  showCardAbove,
  sumCard,
  zoneCard,
  thingCard,
} from "./card.js";
import {
  boardPixelSize,
  pointerSquare,
  squaresRect,
} from "./coords.js";
import {
  hovers,
  hpFraction,
  isDown,
  paintMovement,
  renderBoard as drawBoard,
  renderOrder,
  renderPendingSquares,
  shortLabel,
  tint,
  withNames,
} from "./board.js";
import { clear, div, refusal } from "./dom.js";
import { onFeedback } from "./feedback.js";
import { drawHands } from "./hands.js";
import { askSpends } from "./spend.js";
import { kept, onRestart, putBack } from "./restart.js";
import { createStage } from "./stage.js";

// Tells index.html this module resolved and ran. Without it, a module that
// 404s or throws on load leaves an empty page that looks exactly like a server
// that is not answering.
window.__dnd4e_app_loaded = true;

// What the form does *not* send. The party is a server-side default and naming
// it here would be a second copy that drifts — it already had, listing a party
// of one against the server's party of two. It also keeps the roster out of
// this file: the names of the creatures in the default fight are printed names,
// and a static asset is the last place they should be written down (#325).
//
// Level and the budget multiplier *are* sent, because those are the player's
// to choose (#338) — and only those. The defaults in `index.html` match the
// server's, so an untouched form asks for exactly what it always did.

// Cost buckets in the order a player thinks about them. Anything the engine
// hands back that is not in this list is appended after, in first-seen order.
// The two immediates are spelled as `ActionType` spells them — "immediate" is
// not a value anything emits, so both used to sort to the bottom.
const COST_ORDER = [
  "standard",
  "move",
  "minor",
  "immediate_interrupt",
  "immediate_reaction",
  "opportunity",
  "free",
  "none",
];

// What the wire calls ending your turn. `Action.kind` is "end" and both modes
// looked for "end_turn", so neither ever found it: the button was never lifted
// out of the buckets and sat at the bottom of "none", under every power and
// every square you could walk to, which is the one place it must not be.
const END_TURN = "end";

let state = null;
let stream = null;
// Counts the fights asked for, so that an answer to an older one is dropped. #2159.
let starts = 0;
let lastSeq = -1;
let lastNarration = -1;
let lastTold = -1;
let shownRound = null;
let busy = false;
// The newest state the server has sent, held back while the animator is
// playing the events that led to it.
let pendingState = null;
// The highest event seq already handed to the animator, so a reconnect that
// replays the log does not replay the fight.
let animatedThrough = -1;
// Freeform targeting: show the powers, let the player point. Remembered, like
// the board speed, because it is a way of playing rather than a setting you
// fiddle with mid-fight.
let freeform = readFreeform();
// What is waiting for a square: an index into `roster`, or one of the movement
// modes below. Movement is offered the same way a power is, because it is the
// same gesture and a player should not have to know that one of them is not a
// power.
//
// **Null means nothing is selected, and a click on the board does nothing.**
// It used to mean "walk there", so the first stray click on the map walked the
// party's fighter across the room and spent the move (#139). Moving is a thing
// you choose, exactly like attacking is.
let aiming = null;
// The square under the pointer. What the hint says when nobody is there, and what is picked.
let [pointed, onWhom] = [null, null];
let [hint, inHand] = ["", ""];
// Options that all fit the last thing pressed or clicked, waiting for a choice between them.
let offered = null;
// A power on "up to N creatures" while they are picked: `{ index, who }`, an option and ids. #2461.
let picking = null;
// A thing with nothing to aim, pressed once by its number key and waiting for the second.
let armed = null;

//: The ways of moving, as the page names them, against the `Action.kind`
//: each one resolves to. Walking is called "walk" here and "move" on the wire
//: because "move" is also the name of the action it costs.
const MOVE_MODES = { walk: "move", run: "run", shift: "shift", jump: "jump", climb: "climb" };

function isMoveMode(mode) {
  return typeof mode === "string" && Object.hasOwn(MOVE_MODES, mode);
}

//: The `Action.kind`s that are one-option-per-square. Both modes replace them
//: with the rows `movementRows` builds.
const MOVEMENT_KINDS = new Set(Object.values(MOVE_MODES));
// The power whose aim squares are on the board right now, and which of them
// is showing its footprint. Held because the aim squares are lit from the
// action list and the aim point is picked on the board, and the two gestures
// have no element in common.
let aimed = null;
let aimedAt = null;

function readFlag(name) {
  try {
    return localStorage.getItem(name) === "on";
  } catch {
    return false;
  }
}

function readFreeform() {
  try {
    return localStorage.getItem("dnd4e.freeform") === "on";
  } catch {
    return false;
  }
}
// The day, when there is one. Null for a single fight, which is why every
// reader of it asks first — a day is a thing that outlives an encounter, and
// most of this file only knows about encounters.
let day = null;

//: The 3D board, or null while the flat one is showing. See stage.js.
let table = null;

const el = {
  board: document.getElementById("board"),
  table: document.getElementById("table"),
  movement: document.getElementById("movement"),
  highlights: document.getElementById("highlights"),
  order: document.getElementById("order"),
  actions: document.getElementById("actions"),
  bar: document.getElementById("bar"),
  aimHint: document.getElementById("aim-hint"),
  log: document.getElementById("log"),
  status: document.getElementById("status"),
  turn: document.getElementById("turn"),
  hover: document.getElementById("hover"),
  day: document.getElementById("day"),
  dayLegs: document.getElementById("day-legs"),
  dayCurve: document.getElementById("day-curve"),
  dayFoot: document.getElementById("day-foot"),
};

// ---------------------------------------------------------------- utilities

const key = (sq) => `${sq[0]},${sq[1]}`;

async function getJSON(url) {
  const res = await fetch(url);
  if (!res.ok) throw new Error(await refusal(res, url));
  return res.json();
}

async function postJSON(url, body) {
  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error(await refusal(res, url));
  return res.json();
}

// True while the board is showing a snapshot the server has already moved
// past — the reply to an action arrives before the events that explain it,
// so the list on screen is held back until the animation catches up.
//
// An option index only means anything for the snapshot it came from, so
// acting on a held one sends an index the server has no record of. It did:
// "no option 111", every run, once dual-range roughly doubled the list.
function settling() {
  return busy || pendingState !== null;
}

function say(text, kind) {
  el.status.textContent = text || "";
  el.status.className = kind ? `status ${kind}` : "status";
}

// -------------------------------------------------------------------- board

// Draw the board, then the two overlays the live page adds on top of it.
//
// `board.renderBoard` is shared with the replay page and deliberately does not paint
// the movement range: on this page the range is the answer to having pressed Move, and
// a replay has nobody pressing anything.
function renderBoard(s) {
  // The aim squares went with the highlights layer, so nothing is aimed until
  // somebody lights them again -- otherwise the next mouse move over the board
  // redraws a power the player has already put down.
  aimed = null;
  aimedAt = null;
  drawBoard(s);
  const water = document.getElementById("water");
  water.textContent = s.board?.water || "";
  water.hidden = !water.textContent;
  renderMovement(s.movement);
  renderPendingSquares(s.pending);
  if (table) table.show(s);
}

// Where the acting creature may walk — drawn only while the player is asking.
//
// It used to be painted on every render, so the board carried a wash of
// forty highlighted squares from the moment a turn began, whether or not
// anybody was thinking about moving. Now `Move` is a thing you press, and
// the squares are the answer to having pressed it.
//
// Green is clear, yellow is "something happens on the way". **No rule is read
// here** — what provokes an opportunity attack and what a zone does to
// whoever walks through it are questions `engine/movement.risk_along` answers
// before this ever sees them. Which of the two lists a square is in is the
// whole of this function's knowledge.
function renderMovement(movement) {
  if (!movement || !isMoveMode(aiming)) return;
  paintMovement(movement, aiming);
}

// The squares one way of moving reaches, in two tones. Risky first, because
// `scripts/browser.py` clicks `.mv-free` and relies on knowing which order the
// overlay is built in.
// The route to the square under the pointer, drawn a step at a time.
//
// The server sends every route with the squares, because the line drawn has
// to be the line walked: working the path out again in JavaScript is how the
// two come to disagree, and the one a player can see is the one they trust.
let shownPath = null;

function previewPath(at) {
  if (!isMoveMode(aiming)) {
    shownPath = null;
    return;
  }
  const move = (state && state.movement) || {};
  const rolled = { jump: move.jumps, climb: move.climbs }[aiming];
  const leap = rolled?.[at];
  const path = !at ? null : rolled ? leap?.path : (move.paths || {})[at];
  if (at === shownPath) return;
  shownPath = at;
  clear(el.highlights);
  if (!path) return;
  for (const sq of path) tint(el.highlights, "hl hl-path", sq);
  const why = leap ? leap.says : (move.warnings || {})[at];
  if (why) say(why, leap && !leap.risky ? "" : "warn");
}

// Whether to show a creature as out of the fight.
//
// `dead` alone is not enough: a creature dropped to 0 or below is dying, not
// dead, and the engine keeps `dead` false for it. A whole 11-round fixture
// finished with two actors on negative hp and `dead` false throughout, so a
// panel keyed on `dead` never once marked anybody down — which is exactly the
// thing a player needs to see at a glance.
// Attach the hover card to anything. `build` is called on entry rather than
// up front, so a card is only assembled for the one thing being looked at —
// and so it reads whatever the latest snapshot says rather than whatever the
// board looked like when the element was made.
//
// `mousemove` as well as `mouseenter`: the card follows the pointer, which is
// what keeps it out of the way of the square underneath it on a board where
// tokens are two squares wide.
// The squares an option lights up as its target.
//
// `affected` is the *area*, and the engine only fills it in for bursts and
// blasts (actions.py:1089) — a single-target attack leaves it empty and names
// the victim in `targets` instead. Highlighting `affected` alone therefore
// lights up nothing for most attacks, which is the one hover a player most
// needs. Fall back to wherever the named targets are standing.
function affectedSquares(option) {
  if ((option.affected || []).length) return option.affected;
  return (option.targets || []).flatMap((t) => onBoard(t)?.squares || []);
}

/** A creature, a thing or a zone: whatever an option can be used on has squares. */
function onBoard(id) {
  const { things, zones } = state.board || {};
  return [state.actors, things, zones].flatMap((all) => all || []).find((one) => one.id === id);
}

/** An option's targets as the names on screen, not the ActorIds on the wire. */
function namedTargets(option) {
  return (option.targets || []).map((t) => onBoard(t)?.label).filter(Boolean);
}

// Hover highlighting. `path` is literally the squares to walk — the engine
// already computed it.
function highlight(option) {
  clear(el.highlights);
  aimed = null;
  aimedAt = null;
  if (!option) return;
  for (const sq of option.path || []) tint(el.highlights, "hl hl-path", sq);
  for (const sq of affectedSquares(option)) tint(el.highlights, "hl hl-affected", sq);
  if (option.origin) {
    tint(el.highlights, "hl hl-origin", option.origin);
  }
}

// -------------------------------------------------------------- turn order
//
// The turn order as a strip of unit icons along the top, which is how a table
// tracks it. `s.actors` arrives in initiative order, so the strip is the array
// — and it only does since render.py sorted it by `Encounter.order`. It used
// to arrive in the order the world spawned its creatures, which is party then
// monsters every time and looks enough like an order to be believed.
//
// It replaces a vertical list that repeated each creature's initiative bonus.
// That number decides the order once, at the start of the fight, and answers
// nothing afterwards — worse, two creatures that rolled the same total are
// indistinguishable by it, so the one thing it looked like it was telling you
// it could not tell you. The order is the information; this is the order.

// ------------------------------------------------------------------ actions

function renderActions(s) {
  clear(el.actions);

  // A question outranks everything. The action it belongs to has begun and
  // cannot be un-begun, so there is nothing else to show and nothing to cancel
  // — no end-turn button, no powers, no movement. Answering is the only move.
  if (s.pending) {
    renderPending(s.pending);
    return;
  }

  const options = s.options || [];
  if (freeform && s.awaiting_input && options.length) {
    renderFreeform(s);
    return;
  }
  if (!s.awaiting_input || options.length === 0) {
    const why = s.status === "finished"
      ? "Encounter over."
      : s.current
        ? "Waiting on the other side."
        : "Waiting…";
    el.actions.appendChild(div("empty", why));
    return;
  }

  // Everything goes in the section it belongs to. An out-of-reach power sits
  // under STANDARD beside the attacks you *can* make, greyed and carrying its
  // reason — that is the comparison a player is actually making, and a list of
  // unusable powers parked at the bottom of the page is not in front of them
  // when they make it (#332).
  const buckets = new Map();
  const put = (cost, entry) => {
    if (!buckets.has(cost)) buckets.set(cost, []);
    buckets.get(cost).push(entry);
  };
  // End turn goes first, not last. It is the one action a player reaches for
  // when nothing in the list is worth doing, and hunting for it past nine
  // powers and four movement options is the wrong way round. Pulled out of the
  // buckets entirely so it is not also listed under "none" further down.
  const ending = options.find((o) => o.kind === END_TURN);
  if (ending) el.actions.appendChild(optionButton(s, ending));
  // The second half of the gesture, said out loud. This mode used to have no
  // gesture at all — the board was dead and the destination was one of a
  // hundred buttons.
  if (isMoveMode(aiming)) {
    el.actions.appendChild(div("freeform-hint", "Now click a square."));
  }
  if (picking) pickRows(s);

  for (const o of options) {
    if (o === ending) continue;
    // Movement is three rows, not two hundred. See `movementRows`.
    if (MOVEMENT_KINDS.has(o.kind)) continue;
    put(o.cost || "none", { option: o });
  }
  for (const row of movementRows(s)) put("move", { movement: row });
  for (const p of s.roster || []) {
    // An available power is already in the list as its option(s); only the
    // ones that produced none need a row of their own. Traits never reach
    // here: the roster drops them and the creature card prints them instead.
    if (p.available) continue;
    put(p.cost || "none", { power: p });
  }

  const costs = [...buckets.keys()].sort((a, b) => {
    const ia = COST_ORDER.indexOf(a);
    const ib = COST_ORDER.indexOf(b);
    return (ia < 0 ? COST_ORDER.length : ia) - (ib < 0 ? COST_ORDER.length : ib);
  });

  for (const cost of costs) {
    const group = buckets.get(cost);
    el.actions.appendChild(costHead(s, cost));

    // Best first, within the section. The scorer has weighed every option on
    // every turn it has ever taken and the list was showing them in whatever
    // order the engine enumerated them, so the strongest attack could sit
    // under three weaker ones.
    //
    // Sorting the *rendering* only. `index` is the position in
    // `legal_actions` and is what a click posts, so it travels with the entry
    // and reordering the page cannot disturb it (#325).
    //
    // Unavailable powers have no score — there is no option to score — so they
    // settle below everything that can actually be done.
    group.sort((a, b) => scoreOf(b) - scoreOf(a));

    for (const entry of group) {
      if (entry.movement) {
        el.actions.appendChild(movementButton(...entry.movement, s));
      } else if (entry.option) {
        el.actions.appendChild(optionButton(s, entry.option));
      } else {
        el.actions.appendChild(unavailableRow(entry.power));
      }
    }
  }
}

/**
 * The question a half-taken action is waiting on.
 *
 * **Nothing here knows a rule.** The sentence at the top was written by the
 * server, every button's words came with it, and where each answer sits on the
 * board arrived as a list of squares — including the four a Large creature
 * fills, because working that out is a rule and this file must never answer
 * one. What goes back is the position of the button that was pressed.
 *
 * There is no cancel button because there is no cancel: an action that has
 * begun cannot be un-begun. The pre-selected answer is the engine's own, so a
 * player who does not care can press one thing and get the fight the engine
 * would have given them.
 */
function renderPending(p) {
  el.actions.appendChild(div("pending-prompt", withNames(p.prompt)));
  for (const a of p.answers || []) {
    const b = document.createElement("button");
    b.className = "option pending-answer";
    b.type = "button";
    b.disabled = settling();
    if (a.index === p.default) b.classList.add("suggested");
    const line = div("option-line");
    line.appendChild(div("option-label", withNames(a.label)));
    if (a.index === p.default) line.appendChild(div("option-usage", "the engine's pick"));
    b.appendChild(line);
    b.addEventListener("click", () => answer(p.chooser, a.index));
    b.addEventListener("mouseenter", () => highlightSquares(litBy(a)));
    b.addEventListener("mouseleave", () => highlight(null));
    el.actions.appendChild(b);
  }
  if (p.habit) el.actions.appendChild(nextTime(p.habit, sendHabit));
}

/** What lights up while an answer is pointed at. */
const litBy = (a) => (a.shows?.length ? a.shows : a.squares);

/** Light up a bare list of squares — an answer's place on the board. */
function highlightSquares(squares) {
  clear(el.highlights);
  for (const sq of squares || []) tint(el.highlights, "hl hl-affected", sq);
}

/** Every square any answer sits on, drawn so a player can see where to click. */
/**
 * Freeform: the powers, and nothing worked out for you.
 *
 * The enumerated list answers "which of these eleven attacks" and this answers
 * "what have I got" — the player supplies the target by pointing. Ending a
 * turn is still a button, because there is no square to point at for it.
 */
function renderFreeform(s) {
  // The bar asks this under the 3D table. Here there is no bar.
  if (picking) {
    pickRows(s);
  } else if (offered) {
    el.actions.appendChild(div("pending-prompt", askWhich(s)));
    for (const i of offered) {
      const b = optionButton(s, s.options[i]);
      if (priced(s, i)) b.appendChild(div("option-cost", priced(s, i)));
      el.actions.appendChild(b);
    }
  } else {
    for (const { label, squares, onPick } of otherWays(s)) {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "option other-way";
      b.textContent = label;
      b.disabled = settling();
      b.addEventListener("mouseenter", () => highlightSquares(squares));
      b.addEventListener("mouseleave", relight);
      b.addEventListener("click", onPick);
      el.actions.appendChild(b);
    }
  }
  const ending = (s.options || []).find((o) => o.kind === END_TURN);
  if (ending) el.actions.appendChild(optionButton(s, ending));

  el.actions.appendChild(
    div(
      "freeform-hint",
      aiming === null ? "Pick something, then click a square." : "Now click a square.",
    ),
  );

  // Grouped by what it costs, exactly as the enumerated mode groups. Freeform
  // used to show one flat "powers" heading, which hid the only question that
  // matters before you point at anything: what have I still got to spend. A
  // player with a standard left and a minor spent wants to see that.
  const buckets = new Map();
  const put = (cost, entry) => {
    if (!buckets.has(cost)) buckets.set(cost, []);
    buckets.get(cost).push(entry);
  };

  for (const row of movementRows(s)) put("move", { movement: row });

  for (const p of s.roster || []) put(p.cost || "none", { power: p });

  // Actions with nothing to point at — total defense, a second wind, a buff on
  // yourself. Freeform showed none of them, because it only ever rendered the
  // roster and the roster is powers. They are offered as plain buttons for the
  // same reason ending a turn is: there is no square, so there is no aiming
  // step, and making a player hunt for a mode in which they exist is worse
  // than showing a button.
  const aimable = new Set();
  for (const p of s.roster || []) for (const i of p.option_indices || []) aimable.add(i);
  for (const o of s.options || []) {
    if (o === ending || aimable.has(o.index)) continue;
    if (MOVEMENT_KINDS.has(o.kind)) continue;
    put(o.cost || "none", { option: o });
  }

  const costs = [...buckets.keys()].sort((a, b) => {
    const ia = COST_ORDER.indexOf(a);
    const ib = COST_ORDER.indexOf(b);
    return (ia < 0 ? COST_ORDER.length : ia) - (ib < 0 ? COST_ORDER.length : ib);
  });

  for (const cost of costs) {
    el.actions.appendChild(costHead(s, cost));
    for (const entry of buckets.get(cost)) {
      if (entry.movement) {
        el.actions.appendChild(movementButton(...entry.movement, s));
      } else if (entry.option) {
        el.actions.appendChild(optionButton(s, entry.option));
      } else {
        el.actions.appendChild(freeformPower(s, entry.power));
      }
    }
  }
}

/** One power in freeform: click it, then click a square. */
function freeformPower(s, p) {
  // Greyed only when it genuinely cannot be used. It used to also grey any
  // row with no aim squares, which greyed **263 burst and blast rows that
  // take no aim** — a channel divinity buffing everyone within 5 has
  // nowhere to point and is perfectly usable. Worse than greyed: the
  // plain-button fallback skips anything a roster row has claimed, so those
  // rows were unreachable in this mode altogether.
  if (!p.available) return unavailableRow(p);
  const aimless = !(p.squares || []).length;

  const i = (s.roster || []).indexOf(p);
  const b = document.createElement("button");
  b.className = "option";
  b.type = "button";
  b.disabled = p.affordable === false || settling();
  if (p.affordable === false) b.classList.add("unaffordable");
  if (i === aiming || i === aiming?.power) b.classList.add("aiming");

  const line = div("option-line");
  line.appendChild(div("option-label", p.name));
  line.appendChild(div("option-usage", p.usage || ""));
  b.appendChild(line);
  b.appendChild(usageBar(p));
  const foot = div("option-line");
  foot.appendChild(div("power-range", p.range_text || ""));
  const n = (aimless ? (p.shows || []) : p.squares).length;
  foot.appendChild(div(
    "power-link",
    aimless && !n ? "" : `${aimless ? "covers " : ""}${n} square${n === 1 ? "" : "s"}`,
  ));
  b.appendChild(foot);
  // Same sentence the enumerated list shows, for the same reason: freeform is
  // the surface being played, and it was the one with no price on it at all.
  if (p.cost_note) b.appendChild(div("option-cost", p.cost_note));

  // Back to whatever is actually picked, which may be nothing.
  const restore = () => {
    if (typeof aiming === "number") showAimable((s.roster || [])[aiming]);
    else highlight(null);
  };
  b.addEventListener("mouseenter", () => {
    showCard(powerCard(p));
    showAimable(p);
  });
  b.addEventListener("mousemove", moveCard);
  b.addEventListener("mouseleave", () => {
    hideCard();
    restore();
  });
  // Keyboard, tabbing down the list: the squares a power can be aimed at are
  // the whole of what the row does not say.
  b.addEventListener("focus", () => showAimable(p));
  b.addEventListener("blur", restore);
  b.addEventListener("click", () => {
    // Nothing to aim: fire it. Picking it and waiting for a square would
    // wait forever, since no square is one `Session.aim` accepts for a row
    // with neither an origin nor targets.
    if (aimless) {
      letGo();
      act(s.current, p.option_index);
      return;
    }
    const again = aiming === i;
    letGo();
    aiming = again ? null : i;
    render();
    if (typeof aiming === "number") showAimable((state.roster || [])[aiming]);
  });
  return b;
}

/**
 * Whether an action slot can still be paid for, by itself or by a bigger one.
 *
 * Both halves come from the server: `spent` is what this turn has used and
 * `buys` is what would stand in. The page only puts them together.
 */
function costPayable(s, cost) {
  const economy = s.economy || {};
  // `buys` is what each action that is left can pay for: a standard one buys a move too.
  return !(economy.spent || []).includes(cost)
    || Object.values(economy.buys || {}).some((what) => what.includes(cost));
}

/**
 * The movement rows, in both modes: one per way of moving, not one per square.
 *
 * The enumerated list used to print every one of these as its own button —
 * around ninety "move to (x, y)" rows and a hundred and twenty "run to" ones at
 * speed 6, which is the same complaint as #139 from the other end. A hundred
 * buttons is not a choice a player can see, and the destination is not the
 * decision; *which kind of movement* is. So both modes now offer the three
 * decisions and take the destination off the board.
 */
function movementRows(s) {
  const move = s.movement || {};
  const rows = [];
  const risky = (move.risky || []).length;
  const traded = ((s.economy || {}).spent || []).includes("move") ? ", for your standard action" : "";
  rows.push([
    "Move",
    "walk",
    [...(move.free || []), ...(move.risky || [])],
    (risky ? `${risky} of them provoke` : "anywhere you can reach") + traded,
  ]);
  if ((move.run || []).length) {
    rows.push(["Run", "run", move.run, `speed + 2, and you grant combat advantage${traded}`]);
  }
  if ((move.shift || []).length) {
    rows.push(["Shift", "shift", move.shift, `one square, provokes nothing${traded}`]);
  }
  const jumps = Object.values(move.jumps || {});
  if (jumps.length) {
    rows.push(["Jump", "jump", jumps.map((j) => j.path.at(-1)), `over a pit or another danger, with an Athletics check${traded}`]);
  }
  const climbs = Object.values(move.climbs || {});
  if (climbs.length) {
    rows.push(["Climb", "climb", climbs.map((j) => j.path.at(-1)), `up or down a side, with an Athletics check${traded}`]);
  }
  return rows;
}

/** Move, run or shift, offered the way a power is. */
function movementButton(name, mode, squares, note, s) {
  const b = document.createElement("button");
  b.className = "option";
  b.type = "button";
  // Freeform walks by pointing, so there is no option carrying a price — and
  // with both the move and the standard gone the server refuses the walk. It
  // used to be offered anyway and answered with an error (#373).
  b.disabled = settling() || !squares.length || !costPayable(s, "move");
  if (aiming === mode) b.classList.add("aiming");

  const line = div("option-line");
  line.appendChild(div("option-label", name));
  line.appendChild(div("option-usage", s.round ? "" : ""));
  b.appendChild(line);
  const foot = div("option-line");
  foot.appendChild(div("power-range", note));
  foot.appendChild(
    div("power-link", `${squares.length} square${squares.length === 1 ? "" : "s"}`),
  );
  b.appendChild(foot);

  // Hovering the row is a preview of pressing it: the squares appear, and
  // go again when the pointer leaves unless the row is the one being aimed.
  const light = () => paintMovement(s.movement, mode);
  b.addEventListener("mouseenter", light);
  // Back to whatever is *selected* on the way out — which is often nothing, and
  // a range left lit under nothing selected now says a click would walk there
  // when it would not.
  b.addEventListener("mouseleave", () => {
    if (isMoveMode(aiming)) paintMovement(s.movement, aiming);
    else {
      clear(el.movement);
      highlight(null);
    }
  });
  b.addEventListener("click", () => {
    const again = aiming === mode;
    letGo();
    aiming = again ? null : mode;
    render();
    if (aiming === mode) light();
    else clear(el.movement);
  });
  return b;
}

/**
 * Light the squares a power may be aimed at, and what one of them would hit.
 *
 * `at` is an aim square as `"x,y"`. For a blast or a burst the square you
 * click is not a square the power lands on — a blast 3 is aimed at the ring
 * two out and covers nine squares somewhere else entirely — so `footprints`
 * carries, per aim point, the squares it catches. **The server drew every one
 * of them**: which squares a shape covers is a rule, and none are read here.
 */
function showAimable(power, at) {
  clear(el.highlights);
  aimed = power || null;
  aimedAt = null;
  if (!power) return;
  // `shows` when there is nothing to aim: a non-attack burst covers an area
  // and takes no aim square, so `squares` is empty and the board used to
  // draw nothing at all for it. Never both — `shows` is only sent for the
  // rows `squares` is empty for, and these squares are not clickable.
  const lit = (power.squares || []).length ? power.squares : (power.shows || []);
  for (const sq of lit) tint(el.highlights, "hl hl-affected", sq);
  for (const sq of targetSquares(power)) tint(el.highlights, "hl hl-target", sq);
  const covers = at ? (power.footprints || {})[at] : null;
  if (!covers) return;
  aimedAt = at;
  // After the aim squares, so it draws over them: this is the more specific
  // answer, the same way a hovered path draws over the movement range.
  for (const sq of covers) tint(el.highlights, "hl hl-hit", sq);
}

/**
 * Where the creatures stand that this power may be used on, for one that picks a
 * creature and not a square. The rest of its lit squares are only its range.
 */
function targetSquares(power) {
  if (Object.keys(power.footprints || {}).length) return [];
  const mine = new Set(power.option_indices || []);
  const who = new Set((state.options || []).filter((o) => mine.has(o.index)).flatMap(usableOn));
  const lit = new Set((power.squares || []).map(key));
  return (state.actors || []).filter((a) => who.has(a.id)).flatMap((a) => a.squares || [])
    .filter((sq) => lit.has(key(sq)));
}

/** Show what the aim square under the pointer would catch, if anything. */
function previewFootprint(at) {
  if (!aimed) return;
  const covers = (aimed.footprints || {})[at];
  if (covers ? at === aimedAt : aimedAt === null) return; // nothing changed
  showAimable(aimed, covers ? at : null);
}

/**
 * One section heading, struck through when that action has been spent.
 *
 * Read from `economy.spent`, which is the server's own turn bookkeeping. The
 * page used to work it out from the options instead — "every option in here is
 * unaffordable" — and that inference was wrong in the one case that costs a
 * player something: with the move gone, every move option is still affordable,
 * because the standard action pays for it. So the heading said the move was
 * still in hand (#373).
 *
 * `buys[cost]` is which action would pay, when one still can. The server
 * decides that; this only prints it.
 */
function costHead(s, cost) {
  const economy = s.economy || {};
  // `cost` is an `ActionType` value, and two of them carry an underscore.
  const head = div("cost-head", cost.replace(/_/g, " "));
  if (!(economy.spent || []).includes(cost)) return head;
  head.classList.add("spent");
  const payer = (economy.buys || {})[cost];
  if (payer) head.appendChild(div("cost-buys", `${payer} pays`));
  return head;
}

/** An entry's score for ordering. Unavailable powers sink to the bottom. */
function scoreOf(entry) {
  // A movement row is not an option and has no score. Sorted as neutral rather
  // than as nothing, so it sits above the greyed-out rows instead of under
  // them: it is the one thing in the MOVE section anybody can always do.
  if (entry.movement) return 0;
  if (!entry.option) return -Infinity;
  return typeof entry.option.score === "number" ? entry.option.score : 0;
}

/** A power that produced no option: greyed, in its own section, with why. */
function unavailableRow(p) {
  const b = document.createElement("button");
  b.className = "option unavailable";
  b.type = "button";
  b.disabled = true;

  const line = div("option-line");
  line.appendChild(div("option-label", p.name));
  line.appendChild(div("option-usage", p.usage || ""));
  b.appendChild(line);
  b.appendChild(usageBar(p));

  const foot = div("option-line");
  foot.appendChild(div("power-range", p.range_text || ""));
  // `reason` is why the engine offered no option — out of reach, already
  // expended. `cost_note` is why the turn cannot pay for the one it did offer.
  // Either is a sentence; "not available now" is the fallback and says nothing,
  // which is what a spent action used to read as (#373).
  foot.appendChild(div("power-why", p.reason || p.cost_note || "not available now"));
  b.appendChild(foot);

  // `disabled` kills mouse events on a button in every browser, so the card
  // hangs off a wrapper that is still listening.
  const shell = div("option-shell");
  shell.appendChild(b);
  shell.addEventListener("mouseenter", (ev) => showCard(powerCard(p), ev));
  shell.addEventListener("mousemove", moveCard);
  shell.addEventListener("mouseleave", hideCard);
  return shell;
}

/**
 * The coloured rule under a power's name, as the sourcebooks print it: green
 * for at-will, red for encounter, grey for daily.
 *
 * Purely a reading of `usage`, which is the game's own vocabulary. A recharge
 * power is red — it comes back inside the fight, which is what the red band
 * means on the page.
 */
function usageBar(p) {
  // Hyphens folded to spaces before the match: the server sends `Usage`
  // verbatim and the enum reads "at-will", but the prose spelling "at will"
  // has been on the wire too. Reading only the prose one is why at-wills fell
  // through to the neutral rule and looked like dailies (#164).
  const usage = String(p.usage || "").toLowerCase().replace(/[-_]/g, " ");
  let tone = "other";
  if (usage.startsWith("at will")) tone = "at-will";
  else if (usage.startsWith("encounter") || usage.startsWith("recharge")) tone = "encounter";
  else if (usage.startsWith("daily")) tone = "daily";
  return div(`usage-bar usage-${tone}`);
}

function optionButton(s, o) {
  const b = document.createElement("button");
  b.className = "option";
  b.type = "button";
  // affordable is false once the cost is spent this turn. Show it, greyed —
  // "my standard is gone" is information, a shorter list is not.
  const affordable = o.affordable !== false;
  b.disabled = !affordable || settling();
  if (!affordable) b.classList.add("unaffordable");
  if (o.kind) b.dataset.kind = o.kind;

  const words = o.label || o.kind || `#${o.index}`;
  const label = words[0].toUpperCase() + words.slice(1);
  const line = div("option-line");
  line.appendChild(div("option-label", label));
  // `targets` holds wire ids, and most labels already read "Power → <the
  // creature>". Printing the raw ids beside that put "npc_1" next to the name
  // it stands for. Resolve to labels and keep only what the label does not
  // already say — which leaves the self-buffs and the multi-target powers,
  // the two cases where it tells you something.
  const extra = namedTargets(o).filter((t) => !label.includes(t));
  if (extra.length) line.appendChild(div("option-targets", extra.join(", ")));
  b.appendChild(line);

  // The sourcebook's coloured band, between the name and everything else.
  // Only for options that are a power — moving and ending your turn have no
  // usage to colour.
  const power = rosterFor(s, o.index);
  if (power) {
    line.appendChild(div("option-usage", power.usage || ""));
    b.appendChild(usageBar(power));
  }

  // forecast is null on anything that is not an attack.
  if (o.forecast && o.forecast.summary) {
    b.appendChild(div("option-summary", o.forecast.summary));
  }
  // What it really costs, when that is not the heading it is sitting under.
  // Before the click, which is the whole of #373: a move with the move action
  // gone is paid for out of the standard, and the player was finding that out
  // afterwards by looking for the attack they no longer had.
  if (o.cost_note) b.appendChild(div("option-cost", o.cost_note));
  if (o.text) b.appendChild(div("option-note", o.text));
  for (const n of o.notes || []) b.appendChild(div("option-note", n));

  b.addEventListener("mouseenter", (ev) => {
    highlight(o);
    // The power behind this option, if the roster has one for it — that is
    // where the stat-block text lives, and "50% to hit" does not say whether
    // the power dazes, slides or heals (#335).
    const p = rosterFor(s, o.index);
    if (p) showCard(powerCard(p), ev);
  });
  b.addEventListener("mousemove", moveCard);
  b.addEventListener("focus", () => highlight(o));
  b.addEventListener("mouseleave", () => {
    highlight(null);
    hideCard();
  });
  b.addEventListener("blur", () => highlight(null));
  b.addEventListener("click", () => choose(o.index));
  return b;
}

/** The roster entry this option came from, if any. A join, not a rule. */
function rosterFor(s, index) {
  return (s.roster || []).find((p) => (p.option_indices || []).includes(index)) || null;
}

// ---------------------------------------------------------------- action bar

/** More than this and the lit squares are easier to choose from than buttons. */
const MANY_ANSWERS = 12;

/** Put down whatever was picked. */
function letGo() {
  aiming = null;
  offered = null;
  armed = null;
  picking = null;
  highlight(null);
}

/** The player's own wish to put it down: Escape, or "Never mind" on the table. */
function putDown() {
  letGo();
  say("");
  render();
  relight();
}

/** Whether pointing at this square could mean this option. A join on what the server sent. */
function reaches(o, square) {
  const at = key(square);
  if (o.dest) return placesOf(o).some((sq) => key(sq) === at) || (o.kind !== "drag" && standsOn(o.targets, at));
  if (o.origin) return key(o.origin) === at;
  return standsOn(usableOn(o), at);
}

/**
 * Everybody an option may be used on. For "up to N creatures" that is more than it lists.
 * Whoever is dragged along is only taken there: the square is the choice. #2415.
 */
const usableOn = (o) => (o.kind === "drag" ? [] : o.pool?.length ? o.pool : o.targets || []);

/**
 * Take an option. One on "up to N creatures" asks for them first, and a creature that was
 * clicked to get here is the first of them. #2461.
 */
function choose(index, square = null) {
  const o = state.options[index];
  if (!(o?.pool?.length > 1)) return act(state.current, index);
  offered = null;
  picking = { index, who: [] };
  if (square && !o.origin) return pickAt(square);
  render();
  relight();
}

/** Whom the next click may pick. Whom one may stand beside is the server's word. */
function openToPick() {
  const { pool, beside } = state.options[picking.index];
  return pool.filter((id) => !picking.who.includes(id)
    && picking.who.every((other) => !beside?.[other] || beside[other].includes(id)));
}

/** A click while they are picked: one more, or one taken back. The last one uses it. */
function pickAt(square, who = null) {
  const at = key(square);
  const o = state.options[picking.index];
  const first = (ids) => ids.find((id) => id === who) || ids.find((id) => standsOn([id], at));
  const back = first(picking.who);
  const more = back === who && back ? null : first(openToPick());
  // Two can share a square, a rider and its mount: the second click takes the other one.
  if (more) picking.who = [...picking.who, more];
  else if (back) picking.who = picking.who.filter((id) => id !== back);
  else {
    say(standsOn(o.pool, at) ? "Not together with those already picked." : "Click somebody lit.", "warn");
    return;
  }
  say("");
  if (picking.who.length === o.most) act(state.current, picking.index, picking.who);
  else {
    render();
    relight();
  }
}

/** What is asked while they are picked, and the buttons under it. */
function pickWords(s) {
  const o = s.options[picking.index];
  const named = (ids) => ids.map((id) => onBoard(id)?.label || id).join(" and ");
  const { who } = picking;
  const power = (s.roster || []).find((p) => (p.option_indices || []).includes(o.index));
  const most = Math.min(o.most, o.pool.length);
  const answers = [];
  const use = (label, ids) => answers.push({
    label, squares: ids.flatMap((id) => onBoard(id)?.squares || []), onPick: () => act(s.current, o.index, ids),
  });
  if (who.length) use(`Use it on ${named(who)} only`, who);
  else if (o.pool.length <= o.most && !Object.keys(o.beside || {}).length) use(`Use it on ${named(o.pool)}`, o.pool);
  answers.push({ label: "Never mind", squares: [], onPick: putDown });
  return {
    prompt: `${power?.name || o.label}: ${who.length ? `${who.length} of ${most} picked. Click another, or one again to take it back.` : `pick up to ${most}. Click them one by one.`}${warned([o])}`,
    answers,
  };
}

/** The same in the list, which is all the flat board has. */
function pickRows(s) {
  const { prompt, answers } = pickWords(s);
  el.actions.appendChild(div("pending-prompt", prompt));
  for (const { label, squares, onPick } of answers) {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "option pick-answer";
    b.textContent = label;
    b.disabled = settling();
    if (squares.length) {
      b.addEventListener("mouseenter", () => highlightSquares(squares));
      b.addEventListener("mouseleave", relight);
    }
    b.addEventListener("click", onPick);
    el.actions.appendChild(b);
  }
}

/** Those who may still be picked, and in red those who are. */
function lightPicking() {
  clear(el.movement);
  highlight(null);
  const o = state.options[picking.index];
  for (const sq of o.affected || []) tint(el.highlights, "hl hl-affected", sq);
  const each = (ids, tone) => ids.forEach((id) => (onBoard(id)?.squares || []).forEach((sq) => tint(el.highlights, `hl ${tone}`, sq)));
  each(openToPick(), "hl-target");
  each(picking.who, "hl-hit");
}

/** Where it goes. For a door that fills squares that is all of them, however many. */
function placesOf({ kind, dest, side }) {
  if (side) return [dest];
  const door = /door|open_lock/.test(kind) && (state.board.doors || []).find((d) => !d.sides?.length && d.squares.some((sq) => key(sq) === key(dest)));
  return door ? door.squares : [dest];
}

/** Whether it is used on one place, so that a click on the map can mean it. */
function hasPlace({ dest, targets }) {
  return Boolean(dest || (targets?.length === 1 && onBoard(targets[0])?.squares?.length));
}

function standsOn(ids, at) {
  return (ids || []).some((id) => (onBoard(id)?.squares || []).some((sq) => key(sq) === at));
}

/**
 * One option for each label and each action that would pay, the one the server scores
 * best. Which action goes is the player's to say, so two prices stay two. #2172.
 */
function distinct(indices) {
  const best = new Map();
  for (const i of indices) {
    const o = state.options[i];
    if (o.affordable === false) continue;
    const way = `${o.label}|${o.pays}`;
    const had = best.get(way);
    if (had === undefined || o.score > state.options[had].score) best.set(way, i);
  }
  return [...best.values()];
}

/** Do the only option there is, or ask which. */
function settle(indices, none = "Not available now.", square = null) {
  const ways = distinct(indices);
  if (!ways.length) say(none, "warn");
  else if (ways.length === 1) choose(ways[0], square);
  else {
    offered = Object.assign(ways, { at: square });
    render();
    relight();
  }
}

/** The action that would pay, where the same thing is offered at another price as well. */
function priced(s, i) {
  const { label, pays } = s.options[i];
  return offered.some((j) => s.options[j].label === label && s.options[j].pays !== pays) ? `${pays} action` : "";
}

/** What to ask when a click could mean several things. */
function askWhich(s) {
  if (offered.every((i) => priced(s, i) && s.options[i].label === s.options[offered[0]].label)) return "Which action pays for it?";
  if (offered.length === 1) return "Are you sure?";
  const about = { drop: "End which?", sustain: "Keep up which?" }[state.options[offered[0]].kind];
  if (about) return about;
  const arms = new Set(offered.map((i) => s.options[i].weapon));
  return arms.size > 1 ? "Which weapon?" : "Which way?";
}

/** Light the board for what is picked. */
function relight() {
  if (picking) lightPicking();
  else if (typeof aiming === "number") showAimable((state.roster || [])[aiming]);
  else if (isMoveMode(aiming)) paintMovement(state.movement, aiming);
  else {
    clear(el.movement);
    highlight(null);
    renderPendingSquares(state.pending);
    if (aiming) lightOptions(aiming.options);
  }
}

/** Every place an option goes to, and brighter, everybody one can be used on. */
function lightOptions(indices) {
  const options = indices.map((i) => state.options[i]);
  const spots = new Map(options.filter((o) => o.dest).flatMap(placesOf).map((sq) => [key(sq), sq]));
  const who = new Set(options.flatMap(usableOn));
  // A thing that is sent somewhere: the squares are the choice.
  if (spots.size && !(state.actors || []).some((a) => who.has(a.id))) who.clear();
  // Red is for what gets hurt, and these only say where one ends up. #2415.
  const tone = options.every((o) => /^(drag|door|force_door|open_lock)$/.test(o.kind)) ? "hl-place" : "hl-affected";
  if (!who.size) for (const sq of spots.values()) tint(el.highlights, `hl ${tone}`, sq);
  for (const id of who) for (const sq of onBoard(id)?.squares || []) tint(el.highlights, "hl hl-target", sq);
}

/** What is picked, and what to click for it. The names of the lit are the server's options. */
function aimWords(s, entries) {
  const name = pickedName(entries);
  if (!name) return "";
  let who = [];
  if (typeof aiming === "number") {
    const power = s.roster[aiming];
    if (Object.keys(power.footprints || {}).length) {
      return `${name}: point at a lit square to see what it covers, and click to use it there.`;
    }
    if (targetSquares(power).length) who = power.option_indices;
  } else if (!isMoveMode(aiming)) who = aiming.options;
  const ids = new Set(who.flatMap((i) => usableOn(s.options[i])));
  const me = s.actors.find((a) => a.id === s.current);
  const lit = s.actors.filter((a) => ids.has(a.id));
  if (!lit.length) return `${name}: click a lit square.`;
  if (lit.length === 1 && lit[0] === me) return `${name}: click yourself to use it.`;
  const foes = lit.filter((a) => a.side !== me.side).length;
  const cost = warned(who.map((i) => s.options[i])).slice(2);
  if (foes === lit.length) return `${name}: click a lit enemy.${cost && ` It ${cost}.`}`;
  if (foes) return `${name}: click anybody lit.`;
  return `${name}: click a lit ally${ids.has(me.id) ? ", or yourself" : ""}.`;
}

function pickedName(entries) {
  const picked = entries.find(isPicked)?.name;
  return picked && aiming.doing ? `${picked}, ${aiming.doing}` : picked || "";
}

/** Of these options, the ones on whoever was pointed at, where two stand in one square. #2660. */
function onThem(ways, who) {
  const theirs = who ? ways.filter((i) => usableOn(state.options[i]).includes(who)) : [];
  return theirs.length ? theirs : ways;
}

/** The ways a click on this square, or on this one's figure, would use what is picked. */
function waysAt(square, who = null) {
  if (typeof aiming === "object") return onThem((aiming?.options || []).filter((i) => reaches(state.options[i], square)), who);
  const power = isMoveMode(aiming) ? null : state.roster?.[aiming];
  if (!power) return [];
  // One click can fit several ways of using it: with more power points, or on a pair.
  const fits = onThem(distinct(power.option_indices.filter((i) => reaches(state.options[i], square))), who);
  // Up close if that will do. From afar has to be asked for, where it costs something.
  const close = fits.filter((i) => state.options[i].way === "melee");
  return close.length ? close : fits;
}

/** The hint over the table: the odds of a click where the pointer is, or what to click. #2659 */
function sayHint() {
  const ways = hint && pointed ? distinct(waysAt(pointed, onWhom)).map((i) => state.options[i]) : [];
  const odds = new Set(ways.map((o) => o.forecast?.summary || ""));
  const cost = warned(ways).slice(2);
  const [first] = odds;
  el.aimHint.firstElementChild.textContent = odds.size === 1 && first
    ? `${inHand}: ${first}.${cost && ` It ${cost}.`}` : hint;
}

/**
 * The other way to use what is picked: throwing what would stab. One answer for each, with
 * what it costs. A click on somebody in reach is always the stab. #2338.
 */
function otherWays(s) {
  const from = aiming?.power ?? aiming;
  const power = typeof from === "number" ? s.roster[from] : null;
  if (!power?.two_ways) return [];
  const usable = power.option_indices.map((i) => s.options[i]).filter((o) => o.affordable !== false);
  if (typeof aiming === "number" && !usable.some((o) => o.way === "melee")) return [];
  const byWay = new Map();
  for (const o of usable) if ((o.way === "melee") === (typeof aiming === "object")) byWay.set(o.doing, [...(byWay.get(o.doing) || []), o]);
  return [...byWay].map(([doing, options]) => ({
    label: `${doing[0].toUpperCase()}${doing.slice(1)} instead${warned(options)}`,
    squares: options.flatMap(affectedSquares),
    onPick() {
      aiming = options[0].way === "melee" ? from : { options: options.map((o) => o.index), power: from, doing };
      render();
      relight();
    },
  }));
}

/** What all of these cost beyond the action, to go on the end of a button. */
function warned(options) {
  const notes = options.length ? (options[0].notes || []).filter((n) => options.every((o) => (o.notes || []).includes(n))) : [];
  return notes.length ? `: ${notes.join(", ")}` : "";
}

function isPicked({ pick: p }) {
  if (p.mode) return aiming === p.mode;
  if (p.power !== undefined) return aiming === p.power || aiming?.power === p.power;
  return Boolean(aiming && aiming.options && p.options.length && aiming.options[0] === p.options[0]);
}

/** `byKey` is a press off the keyboard, which is easy to do by accident. */
function press(entry, byKey) {
  if (settling() || !state.awaiting_input || state.pending) return;
  if (entry.reason) {
    if ((state.habits || []).some((h) => h.name === entry.name)) return openAsks(state.habits, entry.name, sendHabit);
    say(`${entry.name}: ${entry.reason}.`, "warn");
    return;
  }
  const again = isPicked(entry);
  const sure = armed === entry.name;
  letGo();
  say("");
  const { mode, power, options } = entry.pick;
  if (!again) {
    const ways = power === undefined ? options : entry.power.option_indices;
    const aimless = power === undefined
      ? options && !options.every((i) => hasPlace(state.options[i]))
      : !(entry.power.squares || []).length;
    if (aimless) {
      if (byKey && !sure && distinct(ways).length === 1) {
        render();
        armed = entry.name;
        say(`${entry.name}: press again to use it.`);
        return;
      }
      settle(ways);
      return;
    }
    aiming = mode || (power === undefined ? { options } : power);
  }
  render();
  relight();
}

const ONE_ACTION = [
  "Surprise round: one action.", "Surprise round: your one action is used.",
];

/** Why there is nothing to do but end the turn. A bar of grey icons alone looks broken. */
function whyStopped(s) {
  const me = (s.actors || []).find((a) => a.id === s.current);
  const why = me && ["surprised", "stunned", "unconscious", "dying", "dominated"]
    .find((c) => (me.conditions || []).includes(c));
  if (why) return `${me.label} is ${why} and can do nothing this turn. End the turn to go on.`;
  return me && s.economy?.surprise
    ? `${me.label} has used the one action of a surprise round. End the turn to go on.` : "";
}

function renderBar(s) {
  if (!el.bar) return;
  const economy = s.economy || {};
  const mine = Boolean(s.awaiting_input) && !s.pending;
  const moves = movementRows(s).map(([name, mode, squares, note]) => ({
    name, mode, squares, note,
    reason: !costPayable(s, "move") ? "no move action left" : squares.length ? null : s.movement?.why_not || "nowhere to go from here",
  }));
  let choices = null;
  if (s.pending) {
    const answers = s.pending.answers || [];
    // A question about the map is answered on the map.
    const onMap = answers.length > MANY_ANSWERS && answers.every((a) => !a.actor && (a.squares || []).length === 1);
    choices = {
      prompt: withNames(s.pending.prompt).replace(/([^.?!])$/, onMap ? "$1." : "$1") + (onMap ? " Click a lit square." : answers.some((a) => a.actor) ? " Pick here or on the map." : ""),
      answers: (onMap ? [] : answers).map((a) => ({
        label: withNames(a.label), squares: litBy(a), onPick: () => answer(s.pending.chooser, a.index),
      })),
      next: s.pending.habit && nextTime(s.pending.habit, sendHabit),
    };
  } else if (picking && mine) {
    choices = pickWords(s);
  } else if (offered && mine) {
    const odds = (o) => (o.forecast?.summary ? `: ${o.forecast.summary}` : "");
    choices = {
      prompt: askWhich(s),
      answers: offered.map((i) => ({
        label: s.options[i].label + (priced(s, i) && `, ${priced(s, i)}`) + odds(s.options[i]) + warned([s.options[i]]), squares: affectedSquares(s.options[i]), onPick: () => choose(i, offered.at),
      })),
    };
  }
  const entries = mine ? entriesOf(s, moves) : [];
  const words = aiming === null || choices ? "" : aimWords(s, entries);
  el.aimHint.hidden = !words;
  [hint, inHand] = [words, words && pickedName(entries)];
  sayHint();
  const ending = (s.options || []).find((o) => o.kind === END_TURN);
  const stopped = mine && !choices && ending && s.options.length === 1 && whyStopped(s);
  if (stopped) choices = { prompt: stopped, answers: [] };
  const others = mine && !choices ? otherWays(s) : [];
  // Free actions may be left once the one action is used.
  const surprise = mine && !choices && economy.surprise ? ONE_ACTION[Number((economy.spent || []).length > 2)] : "";
  if (others.length || surprise) choices = { prompt: surprise, answers: others };
  drawBar(el.bar, {
    who: s.current,
    entries,
    isPicked,
    busy: settling(),
    waiting: mine || choices ? "" : s.status === "finished" ? "Encounter over." : "Waiting on the other side.",
    choices,
    spent: economy.spent || [],
    asks: mine && s.habits?.length ? () => openAsks(s.habits, "", sendHabit) : null,
    end: mine && ending ? () => act(s.current, ending.index) : null,
    onPress: press,
    onPeek(entry) {
      if (settling()) return;
      relight();
      if (!entry) return;
      if (entry.power) showAimable(entry.power);
      else if (entry.pick.mode) paintMovement(s.movement, entry.pick.mode);
      else lightOptions(entry.pick.options);
    },
    onLight(squares) {
      if (squares) highlightSquares(squares);
      else relight();
    },
  });
}

el.aimHint?.lastElementChild.addEventListener("click", putDown);

document.addEventListener("keydown", (ev) => {
  if (/^(TEXTAREA|INPUT|SELECT)$/.test(ev.target.tagName) || ev.ctrlKey || ev.metaKey || ev.altKey) return;
  if (!state || !document.body.classList.contains("tabletop")) return;
  if (ev.key === "Escape" && (closeTray() || aiming !== null || offered || picking || armed)) putDown();
  else if (/^[1-9]$/.test(ev.key)) {
    const badge = [...el.bar.querySelectorAll(".bar-key")].find((n) => n.textContent === ev.key);
    if (badge) badge.parentNode.click();
  }
});

// ---------------------------------------------------------------------- log
//
// Two streams down one panel. `narration` frames are the fight as a reader
// wants it — one sentence per action, written server-side by
// content.render.plain_summary — and `encounter_event` frames are the engine
// talking to a developer. Both arrive in log order and are appended in arrival
// order, so the panel needs no sorting: the server closes a span and sends its
// sentence straight after the raw lines it summarises.
//
// No rules knowledge lives here. The client decides what is prominent; it
// never decides what happened.

function atLogBottom() {
  return el.log.scrollTop + el.log.clientHeight >= el.log.scrollHeight - 24;
}

function appendLog(row) {
  const stick = atLogBottom();
  el.log.appendChild(row);
  if (stick) el.log.scrollTop = el.log.scrollHeight;
}

function appendEvent(ev) {
  if (!ev) return;
  if (typeof ev.seq === "number") {
    if (ev.seq <= lastSeq) return; // replayed on reconnect
    lastSeq = ev.seq;
  }
  const row = div(`logline raw kind-${ev.kind || "event"}`);
  row.appendChild(div("log-seq", ev.seq ?? ""));
  row.appendChild(div("log-text", ev.text || ev.kind || ""));
  appendLog(row);
}

/** A line of the log. A roll or a damage number in it lists its parts when pointed at. */
function narrationLine(n) {
  if (!n.bits?.length) return div("narration", n.text);
  const line = div("narration");
  for (const bit of n.bits) {
    const piece = document.createElement("span");
    piece.textContent = bit.text;
    if (bit.sums.length) {
      piece.className = "sum";
      piece.tabIndex = 0;
      const show = () => showCardAbove(sumCard(bit.sums), piece);
      for (const on of ["mouseenter", "focus", "click"]) piece.addEventListener(on, show);
      for (const off of ["mouseleave", "blur"]) piece.addEventListener(off, hideCard);
    }
    line.appendChild(piece);
  }
  return line;
}

// A narration frame borrows the seq of the last event in its span, so two of
// them never share one and a strictly-increasing check dedupes a reconnect the
// same way `appendEvent` does. It is a separate counter because narration
// arrives *after* the event of the same seq, and one counter would swallow it.
function appendNarration(n) {
  if (!n || typeof n.text !== "string" || !n.text) return;
  if (typeof n.seq === "number") {
    if (n.seq <= lastNarration) return;
    lastNarration = n.seq;
  }
  // The only structure the raw log gave for free was `round_started`, and it
  // goes away with the raw lines. The round is on every narration frame, so
  // put the divider in when it changes.
  if (typeof n.round === "number" && n.round !== shownRound) {
    shownRound = n.round;
    tellLater(n.seq, div("log-round", `Round ${n.round}`));
  }
  tellLater(n.seq, narrationLine(n));
}

// Lines about what the table has still to act out, oldest first. Shown as they came, a
// line told how the round ended while the first mini was still walking.
let held = [];

/** Put a line in the log once the board has shown event `seq`. Without one, after the
 * line before it. */
function tellLater(seq, row) {
  if (!held.length && !anim.busy()) appendLog(row);
  else held.push({ seq: seq ?? held.at(-1)?.seq ?? animatedThrough, row });
}

function tellUpTo(seq) {
  while (held.length && held[0].seq <= seq) appendLog(held.shift().row);
}

function setRawShown(shown) {
  el.log.classList.toggle("with-raw", Boolean(shown));
}

// ---------------------------------------------------------------------- day
//
// The surge curve, which is the thing an adventuring day exists to reveal
// (#338). A short rest heals to full for exactly as long as there are surges
// to pay for it, so hit points come back flat and the whole of the attrition
// sits in the surge column — until the fight where it does not, which is the
// cliff.
//
// Nothing here is computed. Every number is a field of DayStateDTO and every
// sentence is the server's; this panel chooses layout, the same line the rest
// of the file draws.

function totals(party) {
  const hp = (party || []).reduce((n, s) => n + s.hp, 0);
  const hpMax = (party || []).reduce((n, s) => n + s.hp_max, 0);
  const surges = (party || []).reduce((n, s) => n + s.surges, 0);
  return { hp, hpMax, surges, pct: hpMax ? Math.round((100 * hp) / hpMax) : 0 };
}

function renderDay() {
  if (!day) {
    el.day.hidden = true;
    return;
  }
  el.day.hidden = false;
  clear(el.dayLegs);
  clear(el.dayCurve);
  clear(el.dayFoot);

  for (const leg of day.legs || []) {
    const chip = div(`leg leg-${leg.status}`);
    if (leg.index === day.leg && !day.finished) chip.classList.add("current");
    chip.appendChild(div("leg-n", `${leg.index + 1}`));
    chip.appendChild(div("leg-scale", `×${leg.scale}`));
    chip.appendChild(
      div("leg-note", leg.rounds ? `${leg.status}, ${leg.rounds} rounds` : leg.status),
    );
    el.dayLegs.appendChild(chip);
  }

  // One row per fight that has happened: what the party brought in, what the
  // fight left, and what the rest could buy back. The third minus the second
  // is what the fight actually cost, and it is usually the larger half.
  for (const leg of day.legs || []) {
    if (leg.status === "pending" || !leg.ended.length) continue;
    const row = div("curve-row");
    const inn = totals(leg.entering);
    const out = totals(leg.ended);
    const rest = totals(leg.rested);
    row.appendChild(div("curve-n", `fight ${leg.index + 1}`));
    row.appendChild(
      div(
        "curve-line",
        `${inn.pct}% hp / ${inn.surges} surges → ended ${out.pct}% → rested to ` +
          `${rest.pct}% (${rest.surges} left)`,
      ),
    );
    // Per character, because surges are **personal** and do not pool: the
    // party can hold five and be unable to spend one, since the character who
    // needs them is not the one holding them. That is invisible in the total
    // and it is the reason a day ends when it does.
    const who = div("curve-who");
    for (const s of leg.rested) {
      const pip = div("surge-pips");
      pip.appendChild(div("pip-name", s.label || s.id));
      const track = div("pip-track");
      for (let i = 0; i < s.surges_max; i++) {
        track.appendChild(div(i < s.surges ? "pip" : "pip spent"));
      }
      pip.appendChild(track);
      pip.appendChild(div("pip-count", `${s.surges}/${s.surges_max}`));
      pip.appendChild(div("pip-points", `${s.points} AP`)).title = `${s.points} action point${s.points === 1 ? "" : "s"} left`;
      if (!s.surges) pip.classList.add("dry");
      who.appendChild(pip);
    }
    row.appendChild(who);
    // Through the same rewriter an effect's text goes through. The server
    // writes the rest report with wire ids — deliberately, because an id is
    // what survives the name switch — and the line above it in this very panel
    // says "Dwarf Fighter", so leaving it would print two names for one
    // character two lines apart. With names off every label *is* its wire id
    // and this does nothing.
    if (leg.rest_text) row.appendChild(div("curve-rest", withNames(leg.rest_text)));
    if (leg.exhausted) {
      row.appendChild(div("curve-warn", "The surges to heal to full are gone."));
    }
    el.dayCurve.appendChild(row);
  }

  if (day.finished) {
    el.dayFoot.appendChild(div("day-outcome", day.outcome || "The day ends."));
    return;
  }
  if (day.awaiting_next) {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "day-next";
    b.textContent = `Walk into encounter ${day.leg + 1} (×${day.scales[day.leg]})`;
    b.addEventListener("click", nextEncounter);
    el.dayFoot.appendChild(b);
  }
}

async function refreshDay() {
  if (!day) return;
  try {
    day = await getJSON(`/api/day/${day.id}`);
  } catch (e) {
    say(`Could not read the day: ${e.message}`, "bad");
    return;
  }
  renderDay();
}

async function nextEncounter() {
  if (!day || busy) return;
  busy = true;
  say("Building the next encounter…");
  try {
    day = await postJSON(`/api/day/${day.id}/next`, {});
    renderDay();
    await openEncounter(day.encounter);
  } catch (e) {
    say(`Could not start the next encounter: ${e.message}`, "bad");
  } finally {
    busy = false;
  }
}

// -------------------------------------------------------------------- state

/**
 * Take a new snapshot, but not before the board has finished showing the last
 * one's events.
 *
 * The engine applies a whole turn at once, so the state frame for "the goblin
 * walked six squares and hit you" arrives in the same burst as the six `moved`
 * events. Rendering it straight away puts the goblin at its destination before
 * the walk has been drawn, and the walk then plays from a token that is
 * already there — which looks like nothing happening at all.
 *
 * So the snapshot waits, and `anim`'s idle callback lets it through. Nothing
 * is dropped: a newer snapshot simply replaces the one waiting, which is right,
 * because a snapshot is a whole picture and not a delta.
 */
function commit(next) {
  pendingState = next;
  if (skipping) skipAhead();
  else maybeCommit();
}

// Others' turns are acted out one by one, and a round of twenty takes over a minute.
// Only the player hurries it: by itself the board never jumps.
const skipButton = document.getElementById("skip-ahead");
let skipping = false;

function skipAhead() {
  skipping = !pendingState; // pressed before the server had finished: as soon as it has
  if (skipping) return;
  animatedThrough = Math.max(animatedThrough, pendingState.seq ?? 0);
  anim.reset();
  takeBoard();
}
skipButton.addEventListener("click", skipAhead);

/** Whose turn is being acted out. The board shown is still the one before it. */
function actingNow(actorId) {
  const who = (state?.actors || []).find((a) => a.id === actorId);
  if (!who) return;
  el.turn.textContent = `${who.label || who.id} is acting`;
  el.turn.className = "turn";
  skipButton.hidden = false;
  for (const chip of document.querySelectorAll("#order [data-actor]")) {
    chip.classList.toggle("current", chip.dataset.actor === actorId);
  }
}

// Let a held snapshot through once the board has caught up with it, or after
// this long if the events explaining it never arrive — a closed stream, or a
// turn that emitted nothing worth animating.
const CATCH_UP_MS = 1500;
let catchUp = null;

function maybeCommit() {
  if (!pendingState || anim.busy()) return;
  // `POST /act` answers with the state *after* the monsters have moved, and
  // beats its own events down the stream. Committing on arrival puts every
  // creature at its final square, and the walk then plays from a token that
  // is already there — which looks like nothing happening at all. So the
  // snapshot waits for the stream to reach the seq it was taken at.
  const behind = anim.stepMs() > 0 && animatedThrough < (pendingState.seq ?? 0);
  if (behind) {
    if (catchUp === null) waitFor(lastSeq);
    return;
  }
  force();
}

/** Give the events that long again, for as long as more of them come. The first of a stream
 *  may take longer: the server has the whole fight to tell. */
function waitFor(had, more = 6) {
  catchUp = setTimeout(() => {
    if (lastSeq > had) waitFor(lastSeq);
    else if (lastSeq < 0 && more) waitFor(had, more - 1);
    else force();
  }, CATCH_UP_MS);
}

function force() {
  if (catchUp !== null) {
    clearTimeout(catchUp);
    catchUp = null;
  }
  // The timer is a *stall* detector, not a deadline. It fired regardless, so
  // a monster round — four creatures, six squares each, two dozen steps — ran
  // past 1500ms and the snapshot was forced through mid-walk. `render` puts
  // every token on its real square, so the enemies stopped where they were
  // and reappeared at the far end: the whole monster turn animated for a
  // second and a half and then jumped. If the animator is still working it
  // has not stalled, so wait for it and come back.
  if (anim.busy()) {
    catchUp = setTimeout(force, CATCH_UP_MS);
    return;
  }
  takeBoard();
}

/** The held snapshot takes the board, whatever is still being acted out. */
function takeBoard() {
  if (!pendingState) return;
  // Whatever was half-aimed described the board before this snapshot. **Unless it is the
  // same board again**, which the stream sends when it connects: that one arrives after a
  // quick player has already pressed Move, and used to put the choice back down.
  const same = state && state.id === pendingState.id && state.seq === pendingState.seq;
  if (!same) aiming = picking = null;
  state = pendingState;
  pendingState = null;
  // What this board already shows is not acted out on top of it, however late it is told.
  animatedThrough = Math.max(animatedThrough, state.seq ?? 0);
  render();
}

function render() {
  const s = state;
  if (!s) return;
  // Every render puts each token at the square it actually stands on, with no
  // transform, so whatever the animator had slid them by is spent. Clearing it
  // here rather than beside one caller is the whole point: `act`, `done`,
  // `openEncounter` and the day panel all render, and any of them leaving a
  // stale total behind made the *next* walk start from it — a creature would
  // slide to a square it was not on while the game had it in the right one.
  anim.reset();
  tellUpTo(Infinity); // the board is about to show all of it
  skipButton.hidden = true;
  // A crosshair only while a click would actually do something. It used to be
  // on for the whole of a freeform turn, which was true when a bare click
  // walked and is a lie now that one does not.
  const ready = (aiming !== null || picking) && Boolean(s.awaiting_input) && !s.pending;
  el.board.classList.toggle("aiming", ready);
  // The board is a control while a question is open, in either mode: the
  // answers are squares and clicking one is how you give it.
  el.board.classList.toggle("deciding", Boolean(s.pending));
  el.table.classList.toggle("aiming", ready || Boolean(s.pending));
  // The card is built from a snapshot, so anything on screen from the last one
  // is about a board that no longer exists.
  hideCard();
  renderBoard(s);
  renderOrder(s);
  renderActions(s);
  renderBar(s);
  renderStoryBar(s);

  const current = (s.actors || []).find((a) => a.id === s.current);
  const who = current ? current.label || current.id : "—";
  const bits = [`Round ${s.round ?? "?"}`, `seed ${s.seed ?? "?"}`, `#${s.seq ?? 0}`];
  if (s.status === "finished") {
    bits.push(
      s.winner
        ? `${s.winner === "pc" ? "the party" : "the foes"} won in ${s.rounds ?? s.round ?? "?"} rounds`
        : "finished",
    );
    el.turn.textContent = "Encounter over";
    el.turn.className = "turn over";
  } else {
    if (s.pending) {
      const asked = (s.actors || []).find((a) => a.id === s.pending.chooser);
      el.turn.textContent = `${asked ? asked.label || asked.id : who} — your call`;
      el.turn.className = "turn yours deciding";
    } else {
      const by = s.ruled_by ? ` (${s.ruled_by} decides)` : "";
      el.turn.textContent = s.awaiting_input ? `Your turn — ${who}${by}` : `${who} is acting${by}`;
      el.turn.className = s.awaiting_input ? "turn yours" : "turn";
    }
  }
  document.getElementById("meta").textContent = bits.join("  ·  ");
}

/**
 * Freeform's write: point at a square.
 *
 * `powerIndex` null means "walk there". Both go to `POST /aim`, which resolves
 * to an ordinary option and applies it the same way a click on the action list
 * would — the two modes differ in what they show, not in what the engine
 * accepts.
 */
async function aimAt(square, powerIndex, mode) {
  if (busy || !state || !state.current) return;
  busy = true;
  render();
  say("");
  try {
    const body = { actor_id: state.current, square };
    if (typeof powerIndex === "number") body.power_index = powerIndex;
    if (mode) body.mode = mode;
    const reply = await postJSON(`/api/encounter/${state.id}/aim`, body);
    letGo();
    if (reply.status === "finished") await refreshDay();
    commit(reply);
  } catch (e) {
    say(`${e.message}`, "bad");
  } finally {
    busy = false;
    if (!anim.busy()) render();
  }
}

/**
 * Answer the question, and let the action finish.
 *
 * Its own call rather than a flag on `act`, because it is a different thing:
 * `act` starts something and this finishes something already started. The
 * reply is the ordinary snapshot — a second question if the power asks two,
 * otherwise the turn as it stands once the action has landed.
 */
/** When a power asks first. The board goes on as it was. #2447. */
async function sendHabit(body) {
  if (busy || !state) return false;
  const { id } = state;
  try {
    const { habits, pending } = await postJSON(`/api/encounter/${id}/habit`, body);
    if (state?.id !== id) return true;
    // Only this: the rest of the answer may be ahead of what the table has shown.
    state.habits = habits;
    if (state.pending?.habit && pending?.habit) state.pending.habit = pending.habit;
    redrawAsks(habits, sendHabit);
    if (!anim.busy()) render();
    return true;
  } catch (e) {
    say(e.message, "bad");
    return false;
  }
}

async function answer(actorId, index) {
  if (busy || !state || typeof index !== "number") return;
  busy = true;
  render();
  say("");
  try {
    const reply = await postJSON(`/api/encounter/${state.id}/decide`, {
      actor_id: actorId,
      answer_index: index,
    });
    highlight(null);
    if (reply.status === "finished") await refreshDay();
    commit(reply);
  } catch (e) {
    say(`${e.message}`, "bad");
  } finally {
    busy = false;
    if (!anim.busy()) render();
  }
}

async function act(actorId, index, whom = []) {
  if (busy || !state || !actorId || typeof index !== "number") return;
  busy = true;
  render();
  say("");
  try {
    // Through `commit`, not straight into `state`: this reply is the snapshot
    // *after* the monsters have taken their turns, and the events that explain
    // them are still arriving on the stream. Assigning it here would put every
    // creature at its final square before the board had shown a single step.
    const reply = await postJSON(`/api/encounter/${state.id}/act`, {
      actor_id: actorId,
      action_index: index,
      targets: whom,
    });
    // Whatever was picked has been spent. Left set, the movement range stayed
    // lit from the square the creature no longer stands on.
    letGo();
    // The server harvests and rests the instant the fight ends — inside this
    // very request — so by the time it answers, the day already knows what the
    // fight cost. Nothing to poll for.
    if (reply.status === "finished") await refreshDay();
    commit(reply);
  } catch (e) {
    // An option index is only meaningful for the snapshot it came from, and
    // the board can still be showing an older one while the animation
    // catches up — so a click can carry an index the server has already
    // moved past. That is not a failure worth shouting about; it is a stale
    // list. Fetch the current one and let the player pick again.
    if (/no option/i.test(e.message)) {
      commit(await getJSON(`/api/encounter/${state.id}`));
      say("That list was out of date — try again.", "warn");
    } else {
      say(`Action failed: ${e.message}`, "bad");
    }
  } finally {
    busy = false;
    if (!anim.busy()) render();
  }
}

function connect() {
  if (stream) stream.close();
  // `from` is exclusive and event seq is 1-based, so from=0 is the whole log
  // — the panel opens with the full story rather than joining mid-fight.
  // appendEvent still dedupes by seq because EventSource resends
  // Last-Event-ID on reconnect, which can overlap what we already have.
  stream = new EventSource(`/api/encounter/${state.id}/events?from=0`);

  stream.addEventListener("encounter_event", (e) => {
    try {
      const ev = JSON.parse(e.data);
      appendEvent(ev);
      // Only events newer than the cursor are worth watching. A reconnect
      // replays the whole log, and re-animating a fight the player has
      // already seen would strand them behind a wall of old movement.
      if (ev.seq > animatedThrough) {
        animatedThrough = ev.seq;
        anim.enqueue(ev);
        // The arrival may be the one a held snapshot was waiting for.
        maybeCommit();
      }
    } catch (err) {
      console.warn("bad event payload", err, e.data);
    }
  });

  stream.addEventListener("narration", (e) => {
    try {
      appendNarration(JSON.parse(e.data));
    } catch (err) {
      console.warn("bad narration payload", err, e.data);
    }
  });

  stream.addEventListener("told", (e) => {
    try {
      const { n, text, about } = JSON.parse(e.data);
      if (n <= lastTold) return; // said again on a reconnect
      lastTold = n;
      const row = div("narration told", text);
      if (about) row.append(" ", askNext(about, sendHabit));
      tellLater(null, row);
    } catch (err) {
      console.warn("bad story line", err, e.data);
    }
  });

  stream.addEventListener("state", (e) => {
    try {
      commit(JSON.parse(e.data));
      say("");
    } catch (err) {
      console.warn("bad state payload", err, e.data);
    }
  });

  stream.onerror = () => {
    if (stream && stream.readyState === EventSource.CLOSED) {
      say("Stream closed.", "bad");
    } else {
      say("Reconnecting…", "warn");
    }
  };
}

// --------------------------------------------------------------- the config
//
// Three numbers and a checkbox, which is the whole of #338's form: how strong
// the party is, how hard the fight is, and whether this is one fight or a day.
// Deliberately not a settings panel — everything else `POST /api/encounter`
// takes has a server-side default and the page is better for not restating it.

const cfg = {
  group: document.getElementById("group"),
  groupField: document.getElementById("group-field"),
  levelField: document.getElementById("level-field"),
  partyField: document.getElementById("party-field"),
  level: document.getElementById("level"),
  party: document.getElementById("party"),
  enemies: document.getElementById("enemies"),
  enemiesField: document.getElementById("enemies-field"),
  seed: document.getElementById("seed"),
  scale: document.getElementById("scale"),
  dayOn: document.getElementById("day-on"),
  dayScales: document.getElementById("day-scales"),
  scaleField: document.getElementById("scale-field"),
  form: document.getElementById("config"),
};

function number(input, fallback) {
  const v = Number.parseFloat(input.value);
  return Number.isFinite(v) ? v : fallback;
}

/** A comma-separated box as a list, or nothing at all when it is empty. */
function list(input) {
  const items = input.value
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);
  return items.length ? items : null;
}

/**
 * The body for `POST /api/encounter`.
 *
 * **A key is omitted rather than defaulted whenever its box is empty**, and
 * that is the whole shape of this function. Every field has a server-side
 * default and two of them are not constants — an empty `enemies` builds a
 * fight worth the party, an absent `seed` draws one and keeps it (#337). A
 * client that filled those in would be a second copy of the defaults, which
 * this file has already been wrong about once, and it would write the names
 * of the default party into a static asset (#325).
 */
function commonBody() {
  const body = {};
  const party = list(cfg.party);
  if (cfg.group.value) body.group = cfg.group.value;
  else {
    body.level = Math.round(number(cfg.level, 1));
    if (party) body.pcs = party;
  }
  const seed = Number.parseInt(cfg.seed.value, 10);
  if (Number.isFinite(seed)) body.seed = seed;
  return body;
}

function encounterBody() {
  const body = { ...commonBody(), scale: number(cfg.scale, 1.25) };
  const enemies = list(cfg.enemies);
  if (enemies) body.enemies = enemies;
  return body;
}

/**
 * The body for `POST /api/day`.
 *
 * Built from `commonBody` rather than from its own reading of the form. It
 * used to send `{level, scales}` and nothing else, so a day ignored the party
 * you typed and ran the default one — the form looked like it worked and
 * quietly did not.
 *
 * No `enemies`: a day builds each fight to a budget, so there is nothing for a
 * named monster to be. The box is hidden while the checkbox is ticked rather
 * than being sent and dropped on the floor.
 */
function dayBody() {
  return {
    ...commonBody(),
    scales: [...cfg.dayScales.querySelectorAll(".leg-scale")].map((i) => number(i, 1)),
  };
}

/** Show the four per-encounter multipliers only when they mean something. */
function syncConfig() {
  const on = cfg.dayOn.checked;
  cfg.dayScales.hidden = !on;
  // Hidden rather than disabled-in-place: with a day running, the single
  // multiplier is not "the same setting greyed out", it is a different
  // question, and the four boxes are the answer to it.
  cfg.scaleField.hidden = on;
  // A day has no enemies box to honour: every fight is built to a budget, so
  // a named monster has nowhere to go. Hidden rather than ignored.
  cfg.enemiesField.hidden = on;
  // A saved group has its own heroes, at their own level.
  cfg.levelField.hidden = cfg.partyField.hidden = Boolean(cfg.group.value);
  document.getElementById("restart").textContent = on ? "Start the day" : "Start";
}

/** Offer every saved group, and keep the one that is picked. */
async function readGroups() {
  let names = [];
  try {
    ({ names } = await getJSON("/api/party"));
  } catch {
    return; // no groups to offer; new heroes still work
  }
  const picked = cfg.group.value;
  cfg.group.replaceChildren(cfg.group.options[0], ...names.map((name) => new Option(name, name)));
  cfg.group.value = names.includes(picked) ? picked : "";
  cfg.groupField.hidden = !names.length;
  syncConfig();
}

/**
 * Show a fight whose board stands at `now`. The server has already played the turns before
 * the player's, so a new fight is shown as it began, the log acts those turns out, and `now`
 * takes the board when they are done. One that was opened before is shown as it stands, and
 * so is any fight when nothing is acted out. #2384.
 */
async function show(now, mine) {
  const first = anim.stepMs() > 0 ? await postJSON(`/api/encounter/${now.id}/open`) : now;
  if (mine !== starts) return;
  state = first.seq < now.seq ? first : now;
  lastSeq = -1;
  lastNarration = lastTold = -1;
  shownRound = null;
  held = [];
  pendingState = null;
  // Everything up to this board happened before the player was looking.
  // Without this the page opens by replaying the whole fight so far, one
  // step at a time, before it will accept a click.
  animatedThrough = state.seq ?? -1;
  clear(el.log);
  render();
  say("");
  if (state !== now) {
    // A table that came in the middle of a turn would drop the rest of it.
    await stageReady;
    if (mine !== starts) return;
  }
  connect();
  if (state === now) return;
  skipButton.hidden = false;
  commit(now);
}

/** Open one encounter — a standalone fight, or one leg of a day. */
async function openEncounter(encounterId) {
  say("Loading the encounter…");
  const mine = ++starts;
  try {
    const now = await getJSON(`/api/encounter/${encounterId}`);
    if (mine !== starts) return;
    await show(now, mine);
  } catch (e) {
    if (mine !== starts) return;
    say(`Could not read the encounter: ${e.message}`, "bad");
  }
}

/** A fight that belongs to a story: which one, and the way back to it. #2161. */
const asked = new URLSearchParams(location.search);
const tale = asked.get("fight") && asked.get("story")
  ? { fight: asked.get("fight"), story: asked.get("story") } : null;
const storyBar = Object.fromEntries(["story-bar", "story-says", "story-run", "story-ways", "story-who", "story-hands", "story-spend", "story-auto", "story-back"]
  .map((id) => [id.slice(6), document.getElementById(id)]));

const toStory = () => { location.href = `./story.html?story=${tale.story}`; };

function renderStoryBar(s) {
  if (!tale) return;
  const over = s.status === "finished";
  storyBar.bar.hidden = false;
  storyBar.auto.hidden = over;
  const run = s.run;
  storyBar.says.textContent = run?.left ? "You ran. The story is waiting for you."
    : over ? "The fight is over. The story is waiting for you."
      : run?.soon ? "Your party runs as soon as this turn is over." : "This fight is part of your story.";
  storyBar.run.hidden = over || !run || run.soon;
  storyBar.run.setAttribute("aria-disabled", String(Boolean(run?.why_not)));
  storyBar.run.title = run?.why_not || "";
  if (storyBar.run.hidden || run.why_not) runWays = false;
  drawRunWays(run);
  storyBar.who.hidden = over || !s.hands;
  storyBar.hands.hidden = storyBar.who.hidden || storyBar.who.getAttribute("aria-expanded") !== "true";
  if (s.hands) drawHands(storyBar.hands, s.hands.who, s.hands.each, changeHands);
  if (over) storyBar.spend.hidden = true;
  else askLate(s);
  storyBar.back.textContent = over ? "Go on with the story" : "Back to the story";
}

/** Asked of already, though nobody has said. */
const lately = new Set();

/** The fight has turned hard since the computer took them. #1102. */
function askLate(s) {
  const late = (s.spends || []).filter((h) => !h.plays && !lately.has(h.id));
  if (!late.length || !storyBar.spend.hidden) return;
  for (const h of late) lately.add(h.id);
  askFirst(late);
}

/** Is the choice of how to run open? */
let runWays = false;

/** How to run: who comes along, whether the foes follow, and what it costs. */
function drawRunWays(run) {
  const box = storyBar.ways;
  box.hidden = !runWays;
  clear(box);
  if (!runWays) return;
  const says = document.createElement("p");
  says.textContent = "Leave this fight? Nobody gets anything for it, and these foes will be ready for you next time.";
  box.append(says);
  for (const way of run.ways) {
    const go = document.createElement("button");
    go.type = "button";
    go.textContent = way.label;
    go.addEventListener("click", () => runAway(way.how));
    const about = document.createElement("span");
    about.textContent = way.says;
    const row = document.createElement("div");
    row.append(go, about);
    box.append(row);
  }
  const stay = document.createElement("button");
  stay.type = "button";
  stay.textContent = "Stay and fight";
  stay.addEventListener("click", () => { runWays = false; drawRunWays(run); });
  box.append(stay);
}

storyBar.who.addEventListener("click", () => {
  const open = storyBar.who.getAttribute("aria-expanded") !== "true";
  storyBar.who.setAttribute("aria-expanded", String(open));
  storyBar.hands.hidden = !open;
});

/** Before the computer plays a hero of the player's own: may they use up what they carry? */
const askFirst = (heroes) => askSpends(storyBar.spend, heroes, (hero, yes) => tellFight("spend", { actor_id: hero.id, yes }));

const changeHands = async ({ who, one, plays }) => {
  delete storyBar.hands.dataset.now; // refused or not, it shows what is so
  const handed = plays || who ? [] : (state.spends || []).filter((h) => h.plays && (!one || one.id === h.id));
  if (!(await askFirst(handed))) return render();
  delete storyBar.hands.dataset.now;
  return tellFight("hands", one ? { actor_id: one.id, plays } : { who });
};

const runAway = (how) => {
  runWays = false;
  return tellFight("run", { how });
};

/** Tell a story's fight something that is no move on the board. */
async function tellFight(what, body) {
  if (busy) return false;
  busy = true;
  render();
  say("");
  try {
    commit(await postJSON(`/api/encounter/${state.id}/${what}`, body));
    return true;
  } catch (e) {
    say(e.message, "bad");
    return false;
  } finally {
    busy = false;
    if (!anim.busy()) render();
  }
}

storyBar.run.addEventListener("click", () => {
  if (state.run?.why_not) return say(state.run.why_not, "bad");
  runWays = !runWays;
  drawRunWays(state.run);
});

/** Answer the story: 0 goes on once the fight is over, 1 lets the computer finish it. */
async function tellStory(pick) {
  storyBar.auto.disabled = storyBar.back.disabled = true;
  try {
    await postJSON(`/api/story/${tale.story}/say`, { pick });
  } catch (e) {
    console.warn("the story took no answer", e); // answered in another tab: just go there
  }
  toStory();
}

storyBar.auto.addEventListener("click", async () => {
  if (await askFirst(state.spends || [])) tellStory(1);
});
storyBar.back.addEventListener("click", () => (
  state?.status === "finished" ? tellStory(0) : toStory()));

async function openStoryFight() {
  cfg.form.hidden = true;
  await openEncounter(tale.fight);
  // Gone with a restart. The story page still knows where it was.
  if (!state) toStory();
}

/** `again` is the fight a restart ended: the same one, from its first turn. */
async function start(again = null) {
  const mine = ++starts;
  if (stream) {
    stream.close();
    stream = null;
  }
  anim.flush();
  animatedThrough = -1;
  if (cfg.dayOn.checked) {
    say("Building the day…");
    try {
      const fresh = await postJSON("/api/day", dayBody());
      if (mine !== starts) return;
      day = fresh;
    } catch (e) {
      if (mine !== starts) return;
      day = null;
      renderDay();
      say(`Could not start a day: ${e.message}`, "bad");
      return;
    }
    renderDay();
    await openEncounter(day.encounter);
    return;
  }
  day = null;
  renderDay();
  say("Starting encounter…");
  try {
    const fresh = await postJSON("/api/encounter", { ...encounterBody(), ...again });
    if (mine !== starts) return;
    await show(fresh, mine);
  } catch (e) {
    if (mine !== starts) return;
    say(`Could not start an encounter: ${e.message}`, "bad");
  }
}

// ----------------------------------------------------------------- settings

const gear = document.getElementById("settings-btn");
const settings = document.getElementById("settings");
const speedPicker = document.getElementById("speed");

for (const [name, spec] of Object.entries(anim.SPEEDS)) {
  const option = document.createElement("option");
  option.value = name;
  option.textContent = spec.label;
  speedPicker.appendChild(option);
}
speedPicker.value = anim.getSpeed();
speedPicker.addEventListener("change", () => anim.setSpeed(speedPicker.value));

const freeformBox = document.getElementById("freeform");
freeformBox.checked = freeform;
freeformBox.addEventListener("change", () => {
  freeform = freeformBox.checked;
  try {
    localStorage.setItem("dnd4e.freeform", freeform ? "on" : "off");
  } catch {
    /* storage off; the mode still works for this session */
  }
  // A power half-aimed in one mode means nothing in the other.
  letGo();
  render();
});

const listBox = document.getElementById("show-list");
const showList = () => document.body.classList.toggle("with-list", listBox.checked);
listBox.checked = readFlag("dnd4e.list");
showList();
listBox.addEventListener("change", () => {
  showList();
  try {
    localStorage.setItem("dnd4e.list", listBox.checked ? "on" : "off");
  } catch {
    /* storage off; it still works for this visit */
  }
});

gear.addEventListener("click", () => {
  settings.hidden = !settings.hidden;
});
// Click anywhere else to put it away. A settings panel that only closes by its
// own button is one more thing to remember.
document.addEventListener("click", (ev) => {
  if (!settings.hidden && !settings.contains(ev.target) && ev.target !== gear) {
    settings.hidden = true;
  }
});

// The animator needs two things from the page: how to find a token, and
// somewhere to hand the board back when it has finished playing.
anim.init({
  tokenFor: (actorId) =>
    el.board.querySelector(`.token[data-actor="${CSS.escape(actorId)}"], .thing[data-thing="${CSS.escape(actorId)}"]`),
  onReached: tellUpTo,
  onIdle() {
    tellUpTo(Infinity);
    maybeCommit();
    // Drawn while the page still waited, and nothing else is coming to draw it again.
    if (state && !settling() && el.bar?.classList.contains("busy")) render();
  },
  onTurn: actingNow,
});

// The board's one gesture: pick something, then click a square.
//
// **Nothing is selected by default and nothing happens on a bare click.**
// Clicking an empty board used to walk, which meant the map was a live control
// the moment a turn began: a click meant to dismiss a card, or aimed at a
// creature to read it, spent the move action and put the creature somewhere
// nobody chose (#139). Moving is now selected the same way an attack is.
//
// Live in both modes. The enumerated list resolves the square to the index of
// one of its own `move`/`run`/`shift` options and posts that, because in that
// mode the index is the interface and every other row posts one; freeform posts
// the square to `/aim` and lets the server resolve it. The two arrive at the
// same option either way — `movement` is now built out of those very options.
//
// No rules here. Which squares are legal came from the server (a power's
// `squares`, and `movement.free` / `movement.risky` / `movement.run`), and what
// a click means is decided by the server too; this only refuses to send one the
// server has already said is not on.
//
// Both boards end here with an engine square: the flat one works it out from the
// pointer, the 3D one from the camera.
function pick([x, y], who = null) {
  if (!state || busy) return;
  // A question turns the board into the answer sheet, in both modes. The
  // squares each answer covers came from the server — a Large creature fills
  // four of them and working out which four is a rule — so this is a lookup
  // and not a reading of the board.
  if (state.pending) {
    const there = (state.pending.answers || []).filter((a) =>
      (a.squares || []).some((s) => s[0] === x && s[1] === y),
    );
    const theirs = there.filter((a) => who && a.actor === who);
    const found = theirs.length ? theirs : there;
    if (found.length > 1) say("More than one is on that square. Pick by name.", "warn");
    else if (found.length) answer(state.pending.chooser, found[0].index);
    else say("Nothing to choose on that square.", "warn");
    return;
  }
  if (!state.awaiting_input) return;
  if (picking) {
    pickAt([x, y], who);
    return;
  }
  if (aiming === null) {
    say("Pick a way to move or a power first, then click a square.", "warn");
    return;
  }
  const square = [x, y];
  const here = (list) => (list || []).some((s) => s[0] === x && s[1] === y);

  if (isMoveMode(aiming)) {
    // Matched on `dest`, which is the option's own destination square. It used
    // to live only inside the label ("move to (3, 4)") and at `path[-1]`, so
    // this could not be written without parsing prose.
    const kind = MOVE_MODES[aiming];
    const ways = distinct((state.options || []).flatMap(
      (o, i) => (o.kind === kind && o.dest && o.dest[0] === x && o.dest[1] === y ? [i] : []),
    ));
    if (!ways.length) {
      say(
        aiming === "shift"
          ? "A shift is one square, and not onto somebody else."
          : aiming === "jump" ? "No jump lands there."
          : aiming === "climb" ? "No climb goes there."
          : "You cannot reach that square.",
        "warn",
      );
      return;
    }
    if (freeform && ways.length === 1) aimAt(square, null, aiming);
    else settle(ways);
    return;
  }
  if (typeof aiming === "object") {
    settle(waysAt(square, who), "Nothing to do there.", square);
    return;
  }
  const power = (state.roster || [])[aiming];
  const targets = power ? targetSquares(power) : [];
  if (targets.length && here(power.squares) && !here(targets)) {
    say("There is nobody there to aim at. Click a brightly lit creature.", "warn");
  } else if (power && here(power.squares)) {
    const ways = waysAt(square, who);
    if (ways.length > 1) settle(ways, "", square);
    else if (ways.length && power.two_ways && warned([state.options[ways[0]]])) {
      offered = Object.assign(ways, { at: square });
      render();
      relight();
    } else if (state.options[ways[0]]?.pool?.length > 1) choose(ways[0], square);
    // The server is told only the square, so one of two there goes by the option.
    else if (waysAt(square).length > ways.length) choose(ways[0], square);
    else aimAt(square, aiming);
  }
  else say("That power cannot be aimed there.", "warn");
}

/** The pointer is on this square, or on none. */
function point(square, who = null) {
  if (String(square) !== String(pointed) || who !== onWhom) {
    [pointed, onWhom] = [square, who];
    sayHint();
  }
  if (!square) {
    el.hover.textContent = "";
    previewFootprint(null);
    previewPath(null);
    return;
  }
  const [x, y] = square;
  el.hover.textContent = `(${x}, ${y})`;
  // Point at an aim square and the blast it would make appears under the
  // pointer. The board is the only place to do this: aiming is picked in the
  // action list and the aim point is a square, so there is nothing else to
  // hover.
  previewFootprint(`${x},${y}`);
  previewPath(`${x},${y}`);
}

const flatSquare = (ev) => {
  const { x, y } = pointerSquare(el.board, ev);
  return [x, y];
};
el.board.addEventListener("click", (ev) => pick(flatSquare(ev)));
el.board.addEventListener("mousemove", (ev) => point(flatSquare(ev)));
el.board.addEventListener("mouseleave", () => point(null));

//: One at a time, so the last look picked is the one kept.
let sending = Promise.resolve();

const stageReady = createStage({
  onLook(actor) {
    if (!actor.looks) return; // not a saved hero: this browser keeps it
    const [url, body] = [`/api/encounter/${state.id}/looks`, { actor_id: actor.id, looks: actor.looks }];
    sending = sending.then(() => postJSON(url, body)).then(
      ({ kept }) => kept || say("That look is for this fight only: the saved group has changed.", "bad"),
      (e) => say(`The look was not saved: ${e.message}`, "bad"),
    );
  },
  onPick: pick,
  onPoint: point,
  onFail: (why) => say(why, "bad"),
  onSwitch(now) {
    table = now;
    // Steps queued for the other board mean nothing to this one.
    anim.flush();
    render();
  },
});

const rawToggle = document.getElementById("show-raw");
rawToggle.addEventListener("change", () => setRawShown(rawToggle.checked));
setRawShown(rawToggle.checked);

cfg.dayOn.addEventListener("change", syncConfig);
cfg.group.addEventListener("change", syncConfig);
// A hero saved in another tab is there when the player comes back to this one.
window.addEventListener("focus", readGroups);
syncConfig();

// On the form's submit rather than the button's click, so Enter in any of the
// number fields starts the fight the same way the button does.
cfg.form.addEventListener("submit", (ev) => {
  ev.preventDefault();
  start();
});

onFeedback(() => ({
  fight: state?.id,
  story: tale?.story,
  day: day?.id,
  seed: state?.seed,
  seq: state?.seq,
  round: state?.round,
  turn: state?.actors?.find((a) => a.id === state.current)?.label,
  picking: picking && { ...picking },
  picked: typeof aiming === "number" ? state?.roster?.[aiming]?.name : aiming,
  offered: offered?.map((i) => state.options[i]?.label),
  asked: state?.pending && { prompt: state.pending.prompt, answers: state.pending.answers?.map((a) => a.label) },
  table: el.table?.dataset && { ...el.table.dataset },
}));
onRestart({
  loses: () => {
    if (day && !day.finished) return "You are in a day of fights. It would start over from the first one.";
    if (tale && state?.status === "active") return "You are in a story's fight. It would start over from its first turn. Nothing used in it is lost.";
    return state?.status === "active" ? "You are in a fight. It would start over from its first turn." : "";
  },
  keeps: () => ({
    fight: day || tale || !state ? null : { seed: state.seed },
    scales: [...cfg.dayScales.querySelectorAll(".leg-scale")].map((i) => i.value),
  }),
});
const typed = ["group", "level", "party", "enemies", "seed", "scale", "day-on"];
if (tale) openStoryFight();
else readGroups().then(() => putBack(typed)).then(() => {
  syncConfig();
  cfg.dayScales.querySelectorAll(".leg-scale").forEach((box, i) => {
    box.value = kept?.page.scales[i] ?? box.value;
  });
  start(kept?.page.fight);
});
