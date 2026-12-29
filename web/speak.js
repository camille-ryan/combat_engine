// speak.js: a talk with several heroes of the player's own. Each has a bar to type in, and
// one Send gives all the lines. #2444.
//
// The server asks one hero at a time, in the party's order, and answers once it has asked
// them all. So the lines are held here and each is given when its hero is asked. The same
// hero asked again means the line was sent back: it stops there, and the rest are kept.

import { div } from "./dom.js";

const capital = (text) => text[0].toUpperCase() + text.slice(1);

const listed = (all, word) =>
  all.length > 2 ? `${all.slice(0, -1).join(", ")} ${word} ${all.at(-1)}` : all.join(` ${word} `);

/**
 * Which companions will try what a line asks. `who` has a list for each thing asked, of
 * those who might do it, and the names are the server's. #2381, #2380.
 */
export function whoTries(who) {
  const parts = who.map((some) => listed(some.map(capital), "or"));
  if (who.length === 1) {
    return who[0].length > 1 ? `${parts[0]} will try this, whoever is best at it.` : `${parts[0]} will try this.`;
  }
  if (who.every((some) => some.length === 1)) return `${listed(parts, "and")} will each try their own part.`;
  return `One part each: ${parts.join("; then ")}.`;
}

/**
 * `answer(body)` gives one line and says whether the game took it; `again()` draws the story
 * as it last stood; `onType` hears of every key. `draw(st)` is `null` where no bars are wanted,
 * and `busy` while lines are still being given.
 */
export function createBars(host, { answer, again, onType, onChange }) {
  let rows = new Map();
  let key = "";
  let giving = null;
  let now = null;

  const standing = (st) => st.heroes.map((h, slot) => ({ ...h, slot })).filter((h) => h.yours && !h.dead);
  const open = () => [...rows.values()].filter((r) => !r.input.disabled);

  function row({ slot, name }) {
    const el = div("bar-of-hero");
    el.dataset.slot = slot;
    const label = document.createElement("label");
    const input = document.createElement("input");
    input.type = "text";
    input.id = `speech-${slot}`;
    input.autocomplete = "off";
    label.htmlFor = input.id;
    label.textContent = capital(name);
    const how = document.createElement("span");
    how.className = "how";
    how.setAttribute("role", "group");
    how.setAttribute("aria-label", `How the line of ${name} is taken`);
    const why = div("bar-why");
    why.setAttribute("role", "status");
    const heard = div("choices-hint heard");
    heard.setAttribute("aria-live", "polite");
    const tries = div("choices-hint heard tries-this");
    tries.hidden = true;
    const triesSays = document.createElement("span");
    triesSays.setAttribute("aria-live", "polite");
    const myself = document.createElement("button");
    myself.type = "button";
    const short = capital(name.split(",")[0]);
    myself.textContent = `Let ${short} try it`;
    myself.addEventListener("click", () => { it.mine = !it.mine; input.focus(); hear(it); });
    tries.append(triesSays, " ", myself);
    const it = { slot, short, el, input, how: "", mine: false, why, heard, tries, triesSays, myself, reading: 0, buttons: {} };
    for (const [as, word, title] of [["say", "Say", "They say this out loud"], ["do", "Do", "They do this"]]) {
      const b = document.createElement("button");
      b.type = "button";
      b.textContent = word;
      b.title = title;
      b.setAttribute("aria-pressed", "false");
      // The same one again leaves it to the game.
      b.addEventListener("click", () => { it.how = it.how === as ? "" : as; input.focus(); hear(it); });
      it.buttons[as] = b;
      how.append(b);
    }
    input.addEventListener("input", () => {
      why.textContent = "";
      onType();
      onChange();
      clearTimeout(it.pause);
      it.pause = setTimeout(() => hear(it), input.value.trim() ? 150 : 0);
    });
    input.addEventListener("keydown", (ev) => {
      if (ev.key !== "Enter") return;
      const after = open()[open().indexOf(it) + 1];
      if (after) after.input.focus();
      else send();
    });
    el.append(label, input, how, why, heard, tries);
    return it;
  }

  function show(it, { speech, doing, who = [] }) {
    it.tries.hidden = !who.length;
    if (who.length) it.triesSays.textContent = it.mine ? `${it.short} will try ${who.length > 1 ? "all of " : ""}this.` : whoTries(who);
    it.myself.setAttribute("aria-pressed", String(it.mine));
    it.buttons.say.setAttribute("aria-pressed", String(Boolean(speech)));
    it.buttons.do.setAttribute("aria-pressed", String(Boolean(doing)));
    it.heard.textContent = [speech && `Says: \u201c${speech}\u201d`, doing && `Does: ${doing}`].filter(Boolean).join("   ");
  }

  /** How the line would be taken: both halves, where it is some of each. */
  async function hear(it) {
    const line = it.input.value;
    const mine = ++it.reading;
    if (!line.trim()) {
      it.how = "";
      it.mine = false;
      return show(it, {});
    }
    const res = await fetch("/api/heard", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ line, how: it.how, story: now?.id || "" }),
    }).catch(() => null);
    if (res?.ok && mine === it.reading) show(it, await res.json());
  }

  function empty(it) {
    it.input.value = "";
    it.why.textContent = "";
    clearTimeout(it.pause);
    hear(it);
  }

  async function give(slot) {
    const it = rows.get(slot);
    const line = it.input.value.trim();
    Object.assign(giving, { busy: true, last: slot, told: now.lines.length });
    giving.left.shift();
    const took = await answer(line ? { line, how: it.how, mine: it.mine } : { speech: "", doing: "" });
    if (took) giving.busy = false;
    else giving = null;
    again();
  }

  /** Whether lines are still being given, with the next one given if its hero is asked. */
  function going(st) {
    if (!giving || giving.busy) return Boolean(giving);
    const asked = st.asking;
    if (!asked && st.working) return true;
    if (asked?.kind === "say" && asked.slot === giving.last) {
      // One reason, or several hints.
      const told = st.lines.slice(giving.told).filter((l) => l.kind === "note").map((l) => l.text.trim()).join(" ");
      rows.get(giving.last).why.textContent = told || "This one came back. Try something else.";
      giving = null;
      return false;
    }
    empty(rows.get(giving.last));
    if (asked?.kind === "say" && asked.slot === giving.left[0]) {
      give(asked.slot);
      return true;
    }
    // Asked something else, so what is left waits in its bars.
    giving = null;
    return false;
  }

  function send() {
    if (giving || !now?.asking) return;
    giving = { left: open().map((r) => r.slot), busy: false };
    if (giving.left[0] === now.asking.slot) give(giving.left[0]);
    else giving = null;
    again();
  }

  function draw(st) {
    now = st;
    const own = standing(st);
    const wanted = JSON.stringify([st.id, own.map((h) => [h.slot, h.name])]);
    if (wanted !== key && !giving) {
      key = wanted;
      rows = new Map(own.map((h) => [h.slot, row(h)]));
      host.replaceChildren(...[...rows.values()].map((r) => r.el));
    }
    if (going(st)) return "busy";
    if (st.asking?.kind !== "say" || own.length < 2) {
      host.hidden = true;
      return null;
    }
    host.hidden = false;
    // Asked in the party's order, so whoever stands before the one asked now has answered.
    for (const it of rows.values()) {
      const had = it.slot < st.asking.slot;
      it.input.disabled = it.buttons.say.disabled = it.buttons.do.disabled = had;
      it.input.placeholder = had ? "has had a turn" : "say something, describe what they do, or leave it empty to listen";
    }
    return "open";
  }

  return {
    draw, send,
    focus: () => {
      const it = open()[0];
      it?.input.focus();
      // Typing puts another line in place of one that came back.
      if (it?.why.textContent) it.input.select();
    },
    silent: () => open().every((r) => !r.input.value.trim()),
  };
}
