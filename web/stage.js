/**
 * The 3D table standing in for the flat board, on any page that has both.
 *
 * **The flat board stays the authority, hidden.** It decides which squares are lit; this
 * copies its two overlay layers onto the table, and hands back the square the pointer is
 * on. So a rule about what a click means is written once, for both boards.
 *
 * The page needs `#table`, `.board-wrap`, `#order`, `#tabletop` and `#dice` (checkboxes) and the
 * three `.table-tools` buttons.
 */

import * as anim from "./anim.js";
import { actorsById, showReach, withNames } from "./board.js";
import { openLooks } from "./looks.js";
import { creatureCard, groundCard, hideCard, moveCard, showCard, thingCard, zoneCard } from "./card.js";

const STORE_KEY = "dnd4e.tabletop";
//: Off unless somebody ticked it. #2329.
const DICE_KEY = "dnd4e.dice";
const at = (id) => document.getElementById(id);

function wanted() {
  try {
    return localStorage.getItem(STORE_KEY) !== "off";
  } catch {
    return true;
  }
}

function hoverCard({ actor, zone, thing, ground }) {
  if (actor) return creatureCard(actor, withNames);
  if (thing) return thingCard(thing);
  if (ground) return groundCard(ground);
  return zoneCard(zone, (actorsById().get(zone.owner) || {}).label || zone.owner);
}

/** What the flat board has lit: `[{ square, tone }]`, in the order it draws them. */
function lit() {
  return [...document.querySelectorAll("#movement > [data-sq], #highlights > [data-sq]")].map(
    (node) => ({ square: node.dataset.sq.split(",").map(Number), tone: node.classList[1] }),
  );
}

/**
 * `onSwitch(table)` is told when the boards swap, with null for the flat one, and has to
 * draw. `onPoint(square)` and `onPick(square)` are the pointer; leave them out on a page
 * that only watches. `onLook(actor)` is told when the player changes how one looks.
 */
export function createStage({ onSwitch, onPoint, onPick, onLook = () => {}, onFail = () => {} }) {
  const host = at("table");
  const box = at("tabletop");
  const rolls = at("dice");
  let table = null;
  let built = null;

  async function build() {
    // Fetched on first use, so a reader of the flat board never downloads the library.
    const { createTable } = await import("./table.js");
    let over = null;
    built = createTable(host, {
      onPoint,
      onPick,
      showsDice: () => rolls.checked,
      onHover(found, ev) {
        const now = found && (found.actor || found.zone || found.thing || found.ground);
        if (now && now === over) moveCard(ev);
        else if (now) showCard(hoverCard(found), ev);
        else hideCard();
        if (now !== over) showReach(found && found.thing);
        over = now;
      },
    });
    const copy = () => built.light(lit());
    const watch = new MutationObserver(copy);
    for (const id of ["movement", "highlights"]) watch.observe(at(id), { childList: true });
    copy();
  }

  async function use(on) {
    if (on && !built) {
      host.hidden = false;
      try {
        await build();
      } catch (err) {
        onFail(`no 3D board here: ${err.message || err}`);
        box.checked = false;
      }
      on = box.checked;
    }
    table = on ? built : null;
    host.hidden = !on;
    document.querySelector(".board-wrap").hidden = on;
    document.body.classList.toggle("tabletop", on);
    anim.setStage(table && table.play);
    onSwitch(table);
  }

  at("turn-left").addEventListener("click", () => table?.rotate(-1));
  at("turn-right").addEventListener("click", () => table?.rotate(1));
  at("recentre").addEventListener("click", () => table?.recentre());
  // Only the page that is played on has this button.
  at("looks")?.addEventListener("click", () => {
    const heroes = [...actorsById().values()].filter((a) => a.side === "pc" && (a.mini?.shape === "person" || a.mini?.shape === "beast"));
    openLooks(at("looks-panel"), heroes, (actor) => {
      onSwitch(table);
      onLook(actor);
    });
  });
  document.addEventListener("keydown", (ev) => {
    if (/^(TEXTAREA|INPUT|SELECT)$/.test(ev.target.tagName) || ev.ctrlKey || ev.metaKey) return;
    if (ev.key === "q") table?.rotate(-1);
    if (ev.key === "e") table?.rotate(1);
  });
  for (const [name, on] of [["mouseover", true], ["mouseout", false]]) {
    at("order").addEventListener(name, (ev) => {
      const chip = ev.target.closest("[data-actor]");
      if (chip) table?.peek(on ? chip.dataset.actor : null);
    });
  }
  box.addEventListener("change", () => {
    try {
      localStorage.setItem(STORE_KEY, box.checked ? "on" : "off");
    } catch {
      /* storage off; the switch still works for this visit */
    }
    use(box.checked);
  });
  try {
    rolls.checked = localStorage.getItem(DICE_KEY) === "on";
  } catch {
    /* storage off: no dice, as for anybody new */
  }
  rolls.addEventListener("change", () => {
    try {
      localStorage.setItem(DICE_KEY, rolls.checked ? "on" : "off");
    } catch {
      /* the switch still works for this visit */
    }
  });
  box.checked = wanted();
  // Kept when the table is there, or is not to be.
  return box.checked ? use(true) : Promise.resolve();
}
