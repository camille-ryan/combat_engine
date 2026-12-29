/**
 * The button on every page that keeps what the player says, with a picture. #2348.
 *
 * The picture is the page drawn over again inside an SVG: nothing leaves this machine,
 * and the browser asks for no leave to share the screen. `restart.js` loads this, so
 * every page has it.
 */

const HEADERS = { "content-type": "application/json", "x-combat-engine": "page" };
const XHTML = "http://www.w3.org/1999/xhtml";
const SVG = "http://www.w3.org/2000/svg";

/** The last things that went wrong on this page. */
const errors = [];
const wrong = (text) => {
  errors.push(`${new Date().toLocaleTimeString()} ${text}`.slice(0, 1000));
  errors.splice(0, errors.length - 20);
};
addEventListener("error", (ev) => wrong(`${ev.message} ${ev.filename || ""}:${ev.lineno || ""}`));
addEventListener("unhandledrejection", (ev) => wrong(ev.reason?.stack || String(ev.reason)));
const complain = console.error;
console.error = (...said) => {
  wrong(said.map(String).join(" "));
  complain(...said);
};

/** What the page knows about where the player is, in plain values. */
let about = () => ({});
export function onFeedback(tells) {
  about = tells;
}

// ------------------------------------------------------------ the picture

const sheets = Promise.all([...document.querySelectorAll('link[rel="stylesheet"]')]
  .map((link) => fetch(link.href).then((got) => got.text()).catch(() => "")));

/** A canvas as it looks now, at the size it is shown. */
function still(canvas) {
  const { width, height } = canvas.getBoundingClientRect();
  if (!width || !height || !canvas.width || !canvas.height) return "";
  const small = document.createElement("canvas");
  small.width = Math.round(width);
  small.height = Math.round(height);
  small.getContext("2d").drawImage(canvas, 0, 0, small.width, small.height);
  return small.toDataURL();
}

/**
 * A copy of the page that looks the same with nobody at it: a copied box forgets what was
 * typed in it and how far it was scrolled, and a copied canvas is blank.
 */
function copyPage() {
  // The 3D table's canvas is empty but for the moment it is drawn, so it draws now.
  dispatchEvent(new Event("picture"));
  const page = document.documentElement;
  const copy = page.cloneNode(true);
  const pairs = [...page.querySelectorAll("*")].map((from, i) => [from, i]);
  const copies = [...copy.querySelectorAll("*")];
  for (const [from, i] of pairs) {
    const to = copies[i];
    if (from instanceof HTMLCanvasElement) {
      const picture = document.createElement("img");
      const { width, height } = from.getBoundingClientRect();
      // Rules for a `canvas` do not reach an `img`.
      const { display, margin, position } = getComputedStyle(from);
      picture.className = from.className;
      picture.id = from.id;
      picture.setAttribute("style", `${from.getAttribute("style") || ""};width:${width}px;height:${height}px;display:${display};margin:${margin};position:${position}`);
      picture.src = still(from);
      if (picture.getAttribute("src")) to.replaceWith(picture);
      continue;
    }
    if (from instanceof HTMLInputElement) {
      to.setAttribute("value", from.value);
      to.toggleAttribute("checked", from.checked);
    } else if (from instanceof HTMLTextAreaElement) to.textContent = from.value;
    else if (from instanceof HTMLOptionElement) to.toggleAttribute("selected", from.selected);
    else if (from instanceof HTMLDialogElement && from.matches(":modal")) {
      const { left, top, width, height } = from.getBoundingClientRect();
      to.setAttribute("style", `position:fixed;margin:0;z-index:99;left:${left}px;top:${top}px;width:${width}px;height:${height}px`);
    }
    if (from.scrollTop && from !== page && to.firstElementChild) {
      const margin = parseFloat(getComputedStyle(from.firstElementChild).marginTop) || 0;
      to.firstElementChild.style.marginTop = `${margin - from.scrollTop}px`;
    }
    if (getComputedStyle(from).position === "sticky") {
      const kept = from.style.position;
      const { top } = from.getBoundingClientRect();
      from.style.position = "static";
      const moved = top - from.getBoundingClientRect().top;
      from.style.position = kept;
      to.style.position = "relative";
      to.style.top = `${moved}px`;
      to.style.bottom = "auto";
    }
  }
  for (const gone of copy.querySelectorAll("script, head, #feedback, #feedback-box")) gone.remove();
  // XML allows no "--" in a comment.
  const notes = document.createTreeWalker(copy, NodeFilter.SHOW_COMMENT), all = [];
  while (notes.nextNode()) all.push(notes.currentNode);
  for (const note of all) note.remove();
  copy.style.display = "block";
  copy.style.marginTop = `${-scrollY}px`;
  return copy;
}

async function picture() {
  const copy = copyPage();
  const [wide, high] = [innerWidth, innerHeight];
  const style = document.createElementNS(XHTML, "style");
  style.textContent = [...(await sheets), ...[...document.querySelectorAll("style")].map((s) => s.textContent)].join("\n");
  const svg = document.createElementNS(SVG, "svg");
  svg.setAttribute("width", wide);
  svg.setAttribute("height", high);
  const inside = document.createElementNS(SVG, "foreignObject");
  inside.setAttribute("width", "100%");
  inside.setAttribute("height", "100%");
  const room = document.createElementNS(XHTML, "div");
  room.setAttribute("style", `width:${wide}px;height:${high}px;overflow:hidden;background:${getComputedStyle(document.body).backgroundColor}`);
  room.append(style, copy);
  inside.append(room);
  svg.append(inside);
  // XML has no room for most control characters, and one in a log would lose the picture.
  // eslint-disable-next-line no-control-regex
  const drawn = new XMLSerializer().serializeToString(svg).replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f]/g, "");
  const bytes = new TextEncoder().encode(drawn);
  let text = "";
  for (let i = 0; i < bytes.length; i += 32768) text += String.fromCharCode(...bytes.subarray(i, i + 32768));
  const source = `data:image/svg+xml;base64,${btoa(text)}`;
  const image = new Image();
  image.src = source;
  try {
    await image.decode();
    const canvas = document.createElement("canvas");
    canvas.width = wide;
    canvas.height = high;
    canvas.getContext("2d").drawImage(image, 0, 0);
    return canvas.toDataURL("image/png");
  } catch (e) {
    // Some browsers will not hand such a picture back. The drawing itself can be kept.
    wrong(`the picture was kept as a drawing: ${e.message}`);
    return source;
  }
}

// ------------------------------------------------------- the button and box

const open = document.createElement("button");
open.id = "feedback";
open.type = "button";
open.textContent = "Feedback";
open.title = "Say what is wrong or what you would like (Shift+F)";

const box = document.createElement("dialog");
box.id = "feedback-box";
box.setAttribute("aria-label", "Feedback");
const words = document.createElement("textarea");
words.rows = 6;
words.placeholder = "What is wrong here, or what would you like?";
const seen = document.createElement("img");
seen.alt = "The screen as it will be sent";
const said = document.createElement("div");
said.setAttribute("role", "status");
const button = (text, act) => {
  const b = document.createElement("button");
  b.type = "button";
  b.textContent = text;
  b.addEventListener("click", act);
  return b;
};
const send = button("Send", keep);
const row = document.createElement("div");
row.className = "feedback-row";
row.append(said, button("Cancel", () => box.close()), send);
box.append(words, seen, row);
document.body.append(open, box);

let shot = null;
let was = null;

function ask() {
  if (box.open) return;
  // Before the box is over the page, and before anything on it moves.
  try {
    was = JSON.parse(JSON.stringify(about()));
  } catch (e) {
    was = {};
    wrong(`what was going on is not known: ${e.message}`);
  }
  shot = picture().catch((e) => {
    wrong(`no picture: ${e.message}`);
    return "";
  });
  const mine = shot;
  seen.hidden = true;
  said.textContent = "";
  box.showModal();
  words.focus();
  shot.then((url) => {
    if (mine !== shot) return;
    seen.src = url;
    seen.hidden = !url;
    if (!url) said.textContent = "No picture could be taken. Your words are still kept.";
  });
}

async function keep() {
  if (!words.value.trim()) {
    said.textContent = "Say a few words first.";
    words.focus();
    return;
  }
  send.disabled = true;
  try {
    const reply = await fetch("/api/feedback", {
      method: "POST",
      headers: HEADERS,
      body: JSON.stringify({ words: words.value, picture: await shot, screen: location.href, about: was, errors }),
    });
    if (!reply.ok) throw new Error((await reply.json().catch(() => ({}))).detail || reply.statusText);
    words.value = "";
    said.textContent = "Saved. Thank you.";
    setTimeout(() => box.close(), 900);
  } catch (e) {
    said.textContent = `Not saved: ${e.message}. Your words are still here.`;
  } finally {
    send.disabled = false;
  }
}

open.addEventListener("click", ask);
// While a dialog is up nothing outside it can be clicked, so the button goes inside. One that
// fills itself anew drops it, and gets it back. #2494.
new MutationObserver(() => {
  const up = [...document.querySelectorAll("dialog:modal")].filter((d) => d !== box);
  const home = up.at(-1) || document.body;
  if (open.parentNode !== home) home.append(open);
}).observe(document.body, { subtree: true, childList: true, attributeFilter: ["open"] });
// The page has keys of its own, and none of them is meant while somebody is writing.
box.addEventListener("keydown", (ev) => {
  ev.stopPropagation();
  if (ev.key === "Enter" && (ev.metaKey || ev.ctrlKey)) keep();
});
document.addEventListener("keydown", (ev) => {
  const typing = ev.target instanceof Element && ev.target.closest("input:not([type=checkbox]), textarea, select");
  if (ev.key !== "F" || !ev.shiftKey || ev.metaKey || ev.ctrlKey || ev.altKey || typing) return;
  ev.preventDefault();
  ask();
});
