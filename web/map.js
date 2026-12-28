// The map a party was given: where they are, where they've been, and where they may go
// next. #1795. The server says all of that; nothing here works out a way.

import { div } from "./dom.js";

/** A way nobody has taken yet. Its words are its name: all of them are called the same. */
const isDoor = (place) => place.kind === "door";
const called = (place) => (isDoor(place) && place.looks) || place.name;
const been = (place) => (isDoor(place) ? "Not taken yet" : place.been ? "You've been here" : "Not visited yet");

/** The roads the party knows, for a sheet with no picture on it. */
function roads(ways, at) {
  const NS = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("viewBox", "0 0 100 100");
  svg.setAttribute("preserveAspectRatio", "none");
  svg.setAttribute("class", "map-roads");
  for (const [from, to] of ways) {
    if (!at.has(from) || !at.has(to)) continue;
    const line = document.createElementNS(NS, "line");
    const [[x1, y1], [x2, y2]] = [at.get(from), at.get(to)];
    for (const [k, v] of Object.entries({ x1, y1, x2, y2 })) line.setAttribute(k, 100 * v);
    svg.append(line);
  }
  return svg;
}

/** What a player knows of one place, and the button that goes there. */
function told(place, here, go) {
  const box = div("map-place");
  const name = document.createElement("h3");
  name.textContent = called(place);
  box.append(name, div("map-been", here ? "You are here." : `${been(place)}.`));
  if (place.looks && !isDoor(place)) box.append(div("map-looks", place.looks));
  for (const note of place.notes) box.append(div("map-note", note));
  if (go && place.option !== null) {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "map-go";
    b.textContent = here ? "Stay here" : isDoor(place) ? "Go this way" : "Go here";
    b.addEventListener("click", () => {
      b.disabled = true;
      go(place.option);
    });
    box.append(b);
  } else if (place.why) box.append(div("map-why", place.why));
  return box;
}

/**
 * Draw `map` into `box`. `src` is where its picture is. `go(option)` answers "Where do you
 * go?", and is null while nobody asks. The place looked at is kept from one drawing to the
 * next, in `box.dataset.place`.
 */
export function drawMap(box, map, src, go = null) {
  const now = JSON.stringify([map, src, Boolean(go)]);
  if (box.dataset.now === now) return;
  box.dataset.now = now;
  // Nobody makes up where a place is: with none of them placed the list has to do.
  const at = new Map(map.places.filter((p) => p.at).map((p) => [p.id, p.at]));
  const sheet = div(`map-sheet${map.picture ? "" : " map-plain"}`);
  if (map.picture) {
    const img = document.createElement("img");
    [img.width, img.height] = map.size;
    img.src = src;
    img.alt = map.title || "The map you were given";
    sheet.append(img);
  } else {
    if (map.title) sheet.append(div("map-title", map.title));
    sheet.append(roads(map.ways, at));
  }
  const list = div("map-list");
  const card = div("map-card");
  card.setAttribute("aria-live", "polite");

  const look = (id) => {
    box.dataset.place = id;
    for (const b of box.querySelectorAll("[data-place]")) b.setAttribute("aria-pressed", String(b.dataset.place === id));
    const place = map.places.find((p) => p.id === id);
    card.replaceChildren(place ? told(place, place.id === map.here, go)
      : div("map-been", go ? "Pick a place to see what you know of it." : "You can look, and go on when you're asked where to."));
  };
  const button = (cls, place) => {
    const b = document.createElement("button");
    b.type = "button";
    b.className = cls;
    b.classList.toggle("been-done", place.been);
    b.classList.toggle("map-door", isDoor(place));
    b.dataset.place = place.id;
    b.classList.toggle("map-here", place.id === map.here);
    b.classList.toggle("map-shut", Boolean(go) && place.option === null && place.id !== map.here);
    b.addEventListener("click", () => look(place.id));
    return b;
  };
  // Where they may go first, as that is what's asked. Otherwise the order they came in.
  const first = (place) => Number(!isDoor(place));
  for (const place of [...map.places].sort((a, b) => first(a) - first(b))) {
    if (at.has(place.id)) {
      const [x, y] = at.get(place.id);
      const pin = button("map-pin", place);
      pin.style.left = `${100 * x}%`;
      pin.style.top = `${100 * y}%`;
      pin.setAttribute("aria-label", called(place));
      if (map.picture || isDoor(place)) pin.title = called(place);
      if (isDoor(place)) pin.append("?");
      else if (!map.picture) pin.append(div("map-name", place.name));
      sheet.append(pin);
    }
    const row = button("map-row", place);
    const name = document.createElement("b");
    name.textContent = called(place);
    row.append(name, div("", place.id === map.here ? "You are here" : been(place)));
    list.append(row);
  }
  box.replaceChildren(...(map.picture || at.size ? [sheet] : []), card, list);
  look(map.places.some((p) => p.id === box.dataset.place) ? box.dataset.place : "");
}
