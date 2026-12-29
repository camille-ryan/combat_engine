/**
 * The bar that says the game is about to restart, and the way back afterwards. #2025.
 *
 * Every page loads this. The server counts down and decides; the page shows it, passes
 * on what the player says, and loads itself again once a new server answers.
 */

import "./feedback.js";

const PAGE = crypto.randomUUID();
const HEADERS = { "x-combat-engine": "page", "x-page": PAGE };
const KEPT = "dnd4e.kept";
const EVERY = 2000;

let boot = "";
let asked = null;
let endsAt = 0;
/** What this page would lose, in words, and what it wants handed back. */
let page = { loses: () => "", keeps: () => null };

/** What this page put aside before the restart, once, or null. */
export const kept = (() => {
  const raw = sessionStorage.getItem(KEPT);
  sessionStorage.removeItem(KEPT);
  const was = raw && JSON.parse(raw);
  return was && was.path === location.pathname ? was : null;
})();

export function onRestart(hooks) {
  page = { ...page, ...hooks };
}

const bar = document.createElement("div");
bar.id = "restart-bar";
bar.hidden = true;
const words = document.createElement("div");
const head = document.createElement("b");
const why = document.createElement("span");
const loses = document.createElement("span");
loses.className = "restart-loses";
words.append(head, why, loses);
const press = (text, say) => {
  const b = document.createElement("button");
  b.type = "button";
  b.textContent = text;
  b.addEventListener("click", () => answer(say));
  return b;
};
const buttons = [press("Not now", "no"), press("Restart now", "now")];
bar.append(words, ...buttons);
// Read out once, not every second.
const aloud = document.createElement("div");
aloud.className = "restart-aloud";
aloud.setAttribute("role", "status");
// Beside the page and not in it, so it takes room of its own on every layout.
document.body.before(bar, aloud);

function show(text, more = "", lost = "", ask = false) {
  bar.hidden = !text;
  head.textContent = text;
  why.textContent = more;
  loses.textContent = lost;
  for (const b of buttons) b.hidden = !ask;
  document.documentElement.style.setProperty("--restart-bar", `${bar.offsetHeight}px`);
}

function draw() {
  if (!asked || asked.said === "no") {
    show("");
    return;
  }
  const left = Math.max(0, Math.ceil((endsAt - performance.now()) / 1000));
  if (asked.said || !left) {
    show("The game is restarting.", "This page comes back by itself.");
    return;
  }
  const clock = `${Math.floor(left / 60)}:${String(left % 60).padStart(2, "0")}`;
  show(`The game will restart in ${clock}.`, asked.why, page.loses(), true);
}

function take(got) {
  if (boot && got.boot !== boot) {
    comeBack();
    return;
  }
  boot = got.boot;
  const fresh = got.asked && !got.asked.said && got.asked.id !== asked?.id;
  asked = got.asked;
  if (asked) endsAt = performance.now() + asked.left * 1000;
  draw();
  if (fresh) {
    aloud.textContent = [head.textContent, asked.why, loses.textContent].join(" ");
  }
}

/** The new server is up. Its files are new too, so load the page again where it was. */
function comeBack() {
  clearInterval(polling);
  const boxes = [...document.querySelectorAll("input[id], select[id], textarea[id]")]
    .map((e) => [e.id, e.type === "checkbox" ? e.checked : e.value]);
  sessionStorage.setItem(KEPT, JSON.stringify({
    path: location.pathname, page: page.keeps(), boxes, down: scrollY,
  }));
  location.reload();
}

/** Put back what was typed. A list may still be filling, so it gets a few seconds. */
export async function putBack(ids) {
  for (const [id, value] of kept?.boxes || []) {
    const box = document.getElementById(id);
    if (!box || !ids.includes(id)) continue;
    const gone = () => box.tagName === "SELECT" && ![...box.options].some((o) => o.value === value);
    for (let i = 0; i < 50 && gone(); i += 1) {
      await new Promise((done) => setTimeout(done, 100));
    }
    // What was picked may have been deleted since. The page keeps its own choice then.
    if (gone()) continue;
    if (box.type === "checkbox" ? box.checked === value : box.value === value) continue;
    if (box.type === "checkbox") box.checked = value;
    else box.value = value;
    box.dispatchEvent(new Event("change", { bubbles: true }));
  }
}

async function poll() {
  try {
    const res = await fetch("/api/restart", { headers: HEADERS, cache: "no-store" });
    if (res.ok) take(await res.json());
  } catch {
    draw(); // it is down: the bar already says it is restarting
  }
}

async function answer(say) {
  for (const b of buttons) b.disabled = true;
  try {
    const res = await fetch("/api/restart/answer", {
      method: "POST",
      headers: { ...HEADERS, "content-type": "application/json" },
      body: JSON.stringify({ id: asked.id, say }),
    });
    if (res.ok) take(await res.json());
    else await poll();
  } finally {
    for (const b of buttons) b.disabled = false;
  }
}

addEventListener("pagehide", () => {
  // The one call a closing tab is sure to get out. It cannot carry a header.
  navigator.sendBeacon(`/api/restart/bye?page=${PAGE}`);
});
addEventListener("pageshow", (ev) => ev.persisted && poll());
addEventListener("visibilitychange", () => document.hidden || poll());
addEventListener("resize", draw);
setInterval(() => asked && draw(), 250);
const polling = setInterval(poll, EVERY);
poll();
