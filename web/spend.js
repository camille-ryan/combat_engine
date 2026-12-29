// Before the computer plays a hero of the player's own in a hard fight: may they use up
// what they carry? The fight's page and the story's page both ask it. #1102.

const and = (all) => (all.length < 2 ? all.join("") : `${all.slice(0, -1).join(", ")} and ${all.at(-1)}`);

export const mayThey = ({ name, what }) => `This is a hard fight. May ${name} use up what they carry? It is gone once used: ${and(what)}.`;
export const YES = "Yes, if it helps";
export const NO = "No, keep it";

/** Ask in `box`, one hero at a time. `send` tells each answer. True once all are said, and
 *  false if the player would rather leave things as they are. */
export async function askSpends(box, heroes, send) {
  for (const hero of heroes) {
    const said = await new Promise((done) => {
      const says = document.createElement("p");
      says.textContent = mayThey(hero);
      const row = document.createElement("div");
      for (const [words, answer] of [[YES, true], [NO, false], ["Never mind", null]]) {
        const b = document.createElement("button");
        b.type = "button";
        b.textContent = words;
        b.addEventListener("click", () => done(answer));
        row.append(b);
      }
      box.replaceChildren(says, row);
      box.hidden = false;
      row.firstChild.focus();
    });
    box.hidden = true;
    if (said === null || !(await send(hero, said))) return false;
  }
  return true;
}
