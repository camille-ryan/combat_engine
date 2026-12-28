// Keeping a story's heroes as a group, for another story. #2446.

const $ = (id) => document.getElementById(id);
const now = () => document.querySelector("input[name=crew-how]:checked").value === "now";

/** `story()` is the id of the one on the page, and `kept` runs once a group is saved. */
export function createCrew(story, kept) {
  let people = [];
  const out = new Set(); // whom the player took out, by name

  function draw() {
    $("crew-who").replaceChildren(...people.map((p) => {
      const level = now() ? p.now : p.made;
      const label = document.createElement("label");
      const box = document.createElement("input");
      box.type = "checkbox";
      box.value = p.name;
      box.disabled = !level;
      box.checked = Boolean(level) && !out.has(p.name);
      box.addEventListener("change", () => {
        out[box.checked ? "delete" : "add"](p.name);
        ready();
      });
      const says = level ? `level ${level}` : "only as they were made";
      label.append(box, ` ${p.name}, ${p.what}, ${says}${p.where ? ` (${p.where})` : ""}`);
      return label;
    }));
    ready();
  }

  const picked = () => [...$("crew-who").querySelectorAll("input:checked")].map((b) => b.value);

  function ready() {
    $("crew-keep").disabled = !$("crew-name").value.trim() || !picked().length;
    $("crew-over").hidden = true;
  }

  async function open() {
    const res = await fetch(`/api/story/${story()}/crew`).catch(() => null);
    if (!res?.ok) return void ($("crew-says").textContent = "The heroes could not be read. Close this and open it again.");
    people = (await res.json()).people;
    out.clear();
    // The dead and the lost are there to be asked for, not put in unasked.
    for (const p of people) if (p.where) out.add(p.name);
    draw();
  }

  async function keep(over) {
    $("crew-keep").disabled = $("crew-over").disabled = true;
    const res = await fetch(`/api/story/${story()}/crew`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: $("crew-name").value, who: picked(), now: now(), over }),
    }).catch(() => null);
    const said = await res?.json().catch(() => null);
    $("crew-over").disabled = false;
    ready();
    if (res?.ok) {
      $("crew-says").textContent = `Kept as ${said.name}. You can pick it under "Who goes?" when you start a story.`;
      return kept();
    }
    $("crew-over").hidden = res?.status !== 409;
    $("crew-says").textContent = typeof said?.detail === "string" ? said.detail
      : "That did not work. Nothing was saved. Try again.";
  }

  $("crew").addEventListener("toggle", () => {
    $("crew-says").textContent = "";
    if ($("crew").open) open();
  });
  $("crew-name").addEventListener("input", ready);
  for (const way of document.querySelectorAll("input[name=crew-how]")) way.addEventListener("change", draw);
  $("crew-form").addEventListener("submit", (e) => {
    e.preventDefault();
    keep(false);
  });
  $("crew-over").addEventListener("click", () => keep(true));
}
