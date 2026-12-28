// The map a party was given: where they are, where they've been, and where they may go
// next. #1795. The server says all of that; nothing here works out a way.

import { div } from "./dom.js";

const been = (place) => (place.been ? "You've been here" : "Not visited yet");

/** Spots for the places nobody has put on a map: a ring, in the order they were heard of. */
function spots(places) {
  const loose = places.filter((p) => !p.at);
  return new Map(places.map((p) => {
    if (p.at) return [p.id, p.at];
    const turn = (2 * Math.PI * loose.indexOf(p)) / loose.length - Math.PI / 2;
    return [p.id, loose.length === 1 ? [0.5, 0.5] : [0.5 + 0.36 * Math.cos(turn), 0.5 + 0.36 * Math.sin(turn)]];
  }));
}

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
  name.textContent = place.name;
  box.append(name, div("map-been", here ? "You are here." : `${been(place)}.`));
  if (place.looks) box.append(div("map-looks", place.looks));
  for (const note of place.notes) box.append(div("map-note", note));
  if (go && place.option !== null) {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "map-go";
    b.textContent = here ? "Stay here" : "Go here";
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
  const at = spots(map.places);
  const sheet = div(`map-sheet${map.picture ? "" : " map-plain"}`);
  if (map.picture) {
    const img = document.createElement("img");
    [img.width, img.height] = map.size;
    img.src = src;
    img.alt = map.title || "The map you were given";
    sheet.append(img);
  } else sheet.append(roads(map.ways, at));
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
    b.dataset.place = place.id;
    b.classList.toggle("map-here", place.id === map.here);
    b.classList.toggle("map-shut", Boolean(go) && place.option === null && place.id !== map.here);
    b.addEventListener("click", () => look(place.id));
    return b;
  };
  for (const place of map.places) {
    const [x, y] = at.get(place.id);
    // One nobody has put on the picture is in the list alone.
    if (place.at || !map.picture) {
      const pin = button("map-pin", place);
      pin.style.left = `${100 * x}%`;
      pin.style.top = `${100 * y}%`;
      pin.setAttribute("aria-label", place.name);
      if (map.picture) pin.title = place.name;
      else pin.append(div("map-name", place.name));
      sheet.append(pin);
    }
    const row = button("map-row", place);
    const name = document.createElement("b");
    name.textContent = place.name;
    row.append(name, div("", place.id === map.here ? "You are here" : been(place)));
    list.append(row);
  }
  box.replaceChildren(sheet, card, list);
  look(map.places.some((p) => p.id === box.dataset.place) ? box.dataset.place : "");
}
