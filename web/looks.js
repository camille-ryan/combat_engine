/**
 * How each hero's paper mini looks, picked by the player: hair, skin and colours.
 *
 * A saved hero brings its own in `actor.looks`, and they are kept with the group. Anybody
 * else is new every fight, so theirs are kept in this browser by label. Anything not
 * picked stays as rolled.
 */

import { clear, div } from "./dom.js";
import { choicesFor, paintMini, recipeFor, sketch } from "./minis.js";

const STORE_KEY = "dnd4e.looks";
const ROWS = [["skin", "Skin"], ["hair", "Hair"], ["cloth", "Clothes"], ["trim", "Trim"]];

let looks = read();

function read() {
  try {
    const kept = JSON.parse(localStorage.getItem(STORE_KEY));
    return kept && typeof kept === "object" ? kept : {};
  } catch {
    return {};
  }
}

function write() {
  try {
    localStorage.setItem(STORE_KEY, JSON.stringify(looks));
  } catch {
    /* storage off; the pick still holds until the page closes */
  }
}

/** A creature's recipe with the player's picks laid over it. */
export function dressed(actor) {
  const picked = actor.looks || (actor.side === "pc" && looks[actor.label]);
  const recipe = recipeFor(actor, picked?.beast);
  if (!picked || recipe.letters) return recipe;
  const can = choicesFor(actor.mini);
  for (const [part, value] of Object.entries(picked)) {
    // A hero of the same name may be of another race next fight, with other skins.
    if (can[part]?.includes(value)) recipe[part] = value;
  }
  return recipe;
}

/** All of how a hero looks now, picked or rolled, to save with them. */
export function wholeLook(actor) {
  const now = dressed(actor);
  const can = choicesFor(actor.mini);
  return Object.fromEntries(Object.keys(can).filter((part) => can[part].includes(now[part])).map((part) => [part, now[part]]));
}

function picture(recipe, title) {
  const { face } = paintMini(recipe);
  face.className = "look-mini";
  face.title = title;
  return face;
}

/** The choices that change the picture: most armor hides the clothes under it. */
function seen(can, now) {
  const paint = (part, value) => sketch({ ...now, [part]: value });
  const out = { ...can };
  for (const [part] of ROWS)
    if (can[part].length && paint(part, can[part][0]) === paint(part, can[part][1])) out[part] = [];
  // The style in use comes first, so it is the one kept of two that look alike.
  const styles = new Map();
  for (const style of [...can.style].sort((a, b) => (b === now.style) - (a === now.style))) {
    const face = paint("style", style);
    if (!styles.has(face)) styles.set(face, style);
  }
  out.style = styles.size > 1 ? [...styles.values()].sort() : [];
  if (can.beard.length && paint("beard", true) === paint("beard", false)) out.beard = [];
  return out;
}

/** Fill `dialog` with one card per hero. `onChange` is called after every pick, with whose it was. */
export function openLooks(dialog, heroes, onChange) {
  const draw = () => {
    clear(dialog);
    const cards = div("look-cards");
    for (const actor of heroes) cards.appendChild(card(actor));
    const done = document.createElement("button");
    done.type = "button";
    done.textContent = "Done";
    done.addEventListener("click", () => dialog.close());
    dialog.append(div("look-title", heroes.length > 1 ? "Choose how your heroes look" : "Choose how your hero looks"), cards, done);
  };

  const set = (actor, change) => {
    if (actor.looks) actor.looks = change ? { ...actor.looks, ...change } : {};
    else {
      if (change) looks[actor.label] = { ...looks[actor.label], ...change };
      else delete looks[actor.label];
      write();
    }
    draw();
    onChange(actor);
  };

  const button = (cls, name, on, pick) => {
    const b = document.createElement("button");
    b.type = "button";
    b.className = cls;
    b.setAttribute("aria-label", name);
    b.setAttribute("aria-pressed", String(on));
    b.addEventListener("click", pick);
    return b;
  };

  function card(actor) {
    const now = dressed(actor);
    const all = choicesFor(actor.mini);
    const can = seen(all, now);
    const box = div("look-card");
    box.dataset.hero = actor.label;
    box.append(div("look-name", actor.label), picture(now, actor.label));

    const styles = div("look-row");
    for (const style of can.style) {
      const b = button("look-style", `Style ${style + 1}`, now.style === style, () => set(actor, { style }));
      b.dataset.part = "style";
      b.appendChild(picture({ ...now, style }, `Style ${style + 1}`));
      styles.appendChild(b);
    }
    box.appendChild(styles);

    if (can.beast.length) {
      const row = div("look-row");
      row.appendChild(div("look-part", "Beast"));
      for (const beast of can.beast) {
        const b = button("look-style", `Turns into a ${beast}`, now.beast === beast, () => set(actor, { beast }));
        b.dataset.part = "beast";
        b.dataset.value = beast;
        b.appendChild(picture(recipeFor({ ...actor, mini: { ...actor.mini, shape: "beast" } }, beast), beast));
        row.appendChild(b);
      }
      box.appendChild(row);
    }

    for (const [part, name] of ROWS) {
      if (can[part].length < 2) continue;
      const row = div("look-row");
      row.appendChild(div("look-part", name));
      can[part].forEach((colour, i) => {
        const b = button("look-swatch", `${name} ${i + 1}`, now[part] === colour, () => set(actor, { [part]: colour }));
        b.dataset.part = part;
        b.dataset.value = colour;
        b.style.background = colour;
        row.appendChild(b);
      });
      box.appendChild(row);
    }

    const foot = div("look-row");
    if (can.beard.length) {
      const b = button("", "Beard", now.beard, () => set(actor, { beard: !now.beard }));
      b.textContent = now.beard ? "No beard" : "Beard";
      foot.appendChild(b);
    }
    const surprise = button("", "Surprise me", false, () => {
      const any = (list) => list[Math.floor(Math.random() * list.length)];
      set(actor, Object.fromEntries(Object.entries(all).filter(([, l]) => l.length).map(([k, l]) => [k, any(l)])));
    });
    surprise.textContent = "Surprise me";
    const reset = button("", "Reset", false, () => set(actor, null));
    reset.textContent = "Reset";
    foot.append(surprise, reset);
    box.appendChild(foot);
    return box;
  }

  draw();
  dialog.showModal();
}
