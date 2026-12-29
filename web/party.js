/**
 * The saved-party page: the rest-time power swap, which is the only
 * mechanic in this engine a human could not reach. `#1445`.
 *
 * Camille's ruling on `#1441` is why this page exists and why it is
 * separate from the AI's path entirely:
 *
 * > *"I don't think AI ever needs to take this feat or make a swap. It
 * > depends heavily on campaign and scouting. I would still like, however,
 * > to have it available for human players and for them to have the
 * > ability to make that swap."*
 *
 * So `policy/` has no term that reaches for it and this is its only
 * consumer.
 *
 * Rules of the house that apply here: **the server decides and the page
 * draws**, so nothing below works out which card a trade would take or
 * whether it is legal -- the route refuses with a 400 and the message is
 * shown. And every readable name arrives already resolved, so with
 * `CE_NAMES=off` the labels are refs and this page still works.
 *
 * **Why the whole party is re-read after every click.** The apply route
 * answers with every character's swaps rather than the one that changed,
 * and this redraws from that answer. A page that flipped its own local
 * copy would be the bug `#1707` was about, one layer up: the thing on
 * screen agreeing with itself and not with the file.
 */

import { clear, div } from "./dom.js";
import { putBack } from "./restart.js";

const state = {
  /** Which save is open. Empty until the picker is filled. */
  name: "",
  /** The last answer from either party route, redrawn from verbatim. */
  party: null,
};

const $ = (id) => document.getElementById(id);

async function get(path) {
  const res = await fetch(path);
  if (!res.ok) throw new Error(`${path} -> ${res.status}`);
  return res.json();
}

/**
 * A POST whose refusal is meaningful.
 *
 * The apply route has three: an unknown save, an index the party does not
 * have, and a feat that records no swap. All three are the server's
 * judgement and the message is the printed reason, so this hands the text
 * back rather than inventing one.
 */
async function post(path, body) {
  const res = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const text = await res.text();
  if (!res.ok) {
    let why = text;
    try {
      why = JSON.parse(text).detail ?? text;
    } catch {
      // A non-JSON body is a server that fell over rather than refused;
      // show it as-is instead of swallowing it into "something failed".
    }
    throw new Error(why);
  }
  return JSON.parse(text);
}

// ------------------------------------------------------------------ drawing

/**
 * One swap, as a row with a button.
 *
 * The button's verb names **which direction this click goes**, not the
 * mechanic. `holding_drawn` is the toggle the printed rule turns, so a
 * button reading "swap" either way would leave the player guessing which
 * card they are about to be holding -- which is the same complaint
 * `SwapDTO`'s docstring makes about serving the swap without the flag.
 */
function swapRow(sheet, swap) {
  const row = div("swap-row");
  const holding = swap.holding_drawn ? swap.drawn : swap.original;
  const taking = swap.holding_drawn ? swap.original : swap.drawn;
  const holdingLabel = swap.holding_drawn
    ? swap.drawn_label
    : swap.original_label;
  const takingLabel = swap.holding_drawn
    ? swap.original_label
    : swap.drawn_label;

  row.appendChild(div("swap-feat", swap.feat_label));
  row.appendChild(div("swap-holding", `holding ${holdingLabel}`));

  const button = document.createElement("button");
  button.type = "button";
  button.className = "swap-apply";
  button.textContent = `take ${takingLabel} back`;
  // Both refs on the node, because `browser.py` asserts on the DOM and a
  // label is a name under `CE_NAMES=on` -- so a check keyed on the label
  // would pass in one naming mode and fail in the other.
  button.dataset.feat = swap.feat;
  button.dataset.who = String(sheet.who);
  button.dataset.holding = holding;
  button.dataset.taking = taking;
  button.addEventListener("click", () => apply(sheet.who, swap.feat, button));
  row.appendChild(button);
  return row;
}

function sheetBlock(sheet) {
  const block = div("party-sheet");
  const head = div(
    "sheet-head",
    `${sheet.cls} ${sheet.build_label} — level ${sheet.level}`,
  );
  block.appendChild(head);
  for (const swap of sheet.swaps) block.appendChild(swapRow(sheet, swap));
  return block;
}

function render() {
  const host = $("sheets");
  clear(host);
  const party = state.party?.party ?? [];
  // **Only characters that have one.** Four feats in the corpus trade a
  // power, so most sheets answer with an empty list and a block per
  // character would be a page of headings with nothing under them.
  const carrying = party.filter((s) => s.swaps.length > 0);
  for (const sheet of carrying) host.appendChild(sheetBlock(sheet));
  $("empty").hidden = carrying.length > 0;
  const swaps = carrying.reduce((n, s) => n + s.swaps.length, 0);
  $("status").textContent = state.name
    ? `${state.name} — ${swaps} swap${swaps === 1 ? "" : "s"}`
    : "no saved parties";
}

// ------------------------------------------------------------------- acting

async function apply(who, feat, button) {
  // Disabled for the round trip, because the house rule about asking
  // whether a control is enabled cuts both ways: a second click while the
  // first is in flight would write the toggle twice and land back where
  // it started, looking exactly like a button that does nothing.
  button.disabled = true;
  $("status").textContent = "resting…";
  try {
    state.party = await post(
      `/api/party/${encodeURIComponent(state.name)}/swaps`,
      { who, feat },
    );
    render();
  } catch (err) {
    $("status").textContent = `refused: ${err.message}`;
    button.disabled = false;
  }
}

async function openParty(name) {
  state.name = name;
  state.party = await get(`/api/party/${encodeURIComponent(name)}/swaps`);
  render();
}

async function main() {
  const picker = $("party");
  const { names } = await get("/api/party");
  clear(picker);
  for (const name of names) {
    const opt = document.createElement("option");
    opt.value = name;
    opt.textContent = name;
    picker.appendChild(opt);
  }
  picker.addEventListener("change", () => openParty(picker.value));
  if (names.length === 0) {
    $("status").textContent = "no saved parties";
    $("empty").textContent = "No party is saved yet.";
    $("empty").hidden = false;
    return;
  }
  await openParty(names[0]);
}

main().then(() => putBack(["party"]));
