// The story page. Vanilla ES module, no build step, like the rest of web/.
//
// The server holds the campaign and plays one scene at a time on a worker
// thread; this polls it. Six endpoints, all hardcoded here the way
// `app.js` hardcodes its nine:
//
//   POST /api/story                start a campaign
//   GET  /api/story/{id}           where it is, and every line so far
//   POST /api/story/{id}/advance   play the next scene
//   POST /api/story/{id}/say       the line the person typed
//   GET  /api/story/{id}/next      the adventures this party could go on to
//   POST /api/story/{id}/play-on   go on to one of them
//
// **Every line carries a `kind`** -- scene, recall, roll, mine, dm, note,
// exit -- and the kind becomes a CSS class. That is the whole reason #930
// existed: who wrote a line governs how much a reader should trust it, and
// the page is where that has to be visible.

const POLL_MS = 700;

const state = {
  id: null,
  shown: 0,      // how many lines are already on the page
  timer: null,
  offered: false, // whether this ending's next adventures are already listed
};

const $ = (id) => document.getElementById(id);

// -- settings, beside the fight page's own localStorage keys ---------------

const KEYS = { god: "dnd4e.godmode", scripted: "dnd4e.scripted" };

function readSetting(key) {
  return localStorage.getItem(key) === "1";
}

function writeSetting(key, on) {
  localStorage.setItem(key, on ? "1" : "0");
}

function loadSettings() {
  $("opt-god").checked = readSetting(KEYS.god);
  $("opt-scripted").checked = readSetting(KEYS.scripted);
}

// -- drawing ---------------------------------------------------------------

function addLines(lines) {
  const box = $("transcript");
  for (const line of lines.slice(state.shown)) {
    const el = document.createElement("div");
    // `line-<kind>` is what `style.css` colours and what `browser.py`
    // asserts on. Renaming one is a two-file change.
    el.className = `line line-${line.kind}`;
    el.textContent = line.text;
    box.appendChild(el);
  }
  state.shown = lines.length;
  box.scrollTop = box.scrollHeight;
}

/** One hero: a name, a bar, and the numbers in words. */
function heroChip(hero) {
  const count = (n, what) => `${n} ${what}${n === 1 ? "" : "s"}`;
  const whole = hero.hp === null || hero.hp >= hero.hp_max;
  const chip = document.createElement("div");
  chip.className = `hero${hero.dead ? " hero-dead" : ""}`;
  const name = document.createElement("b");
  name.textContent = hero.name[0].toUpperCase() + hero.name.slice(1)
    + (hero.yours ? " (you)" : "");
  const bar = document.createElement("span");
  bar.className = "hero-bar";
  const full = document.createElement("i");
  full.style.width = `${whole ? 100 : Math.max(0, (100 * hero.hp) / hero.hp_max)}%`;
  bar.append(full);
  const says = document.createElement("span");
  says.textContent = hero.dead ? "dead" : [
    whole ? "unhurt" : `${hero.hp} of ${hero.hp_max} hit points`,
    hero.surges === null ? "all healing surges" : count(hero.surges, "healing surge"),
    ...(hero.items ? [count(hero.items, "item")] : []),
  ].join(", ");
  chip.append(name, bar, says);
  return chip;
}

function draw(st) {
  $("module-name").textContent = st.module || "Story";
  $("scene-line").textContent = st.scene_name
    ? `${st.scene_name} (${st.scene_kind})` : "";
  $("party-line").replaceChildren(...(st.heroes || []).map(heroChip));
  addLines(st.lines || []);

  const asking = Boolean(st.asking);
  $("asking").hidden = !asking;
  $("over").hidden = !st.over;
  $("over").textContent = st.ended === "wiped"
    ? "The adventure is over. None of the heroes lived." : "The adventure is over.";
  const onward = st.over && st.ended === "module";
  $("next").hidden = !onward;
  if (onward && !state.offered) offerNext(st);
  state.offered = onward;
  // "Continue" only when the server is idle and there is more to play.
  $("advance").hidden = asking || st.over;
  // Thinking: the model's own phase, not an inference. #931. The server
  // reports "thinking" while a reasoning model is still reasoning and
  // "content" from the first answer token, so this lasts exactly as long
  // as the thinking does.
  //
  // The fallback is the old inference and is load-bearing rather than
  // tidy: a model with NO reasoning phase never reports "thinking", and
  // for it the honest indicator is still "the worker is busy" -- which
  // is every default role, since the local 7B has no such phase.
  const thinking = st.phase === "thinking";
  const busy = !asking && !st.over;
  $("waiting").hidden = !(st.phase ? thinking : busy);
  $("waiting").textContent = thinking ? "thinking\u2026" : "working\u2026";
  if (asking) $("speech").focus();
}

// -- talking to the server -------------------------------------------------

async function call(path, body) {
  const res = await fetch(path, body
    ? { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body) }
    : { method: "POST" });
  if (!res.ok) {
    const said = await res.json().catch(() => ({}));
    throw new Error(typeof said.detail === "string" ? said.detail : `${path}: ${res.status}`);
  }
  return res.json();
}

async function poll() {
  if (!state.id) return;
  const res = await fetch(`/api/story/${state.id}`);
  if (res.ok) draw(await res.json());
}

function watch() {
  if (state.timer) clearInterval(state.timer);
  state.timer = setInterval(poll, POLL_MS);
}

async function start() {
  const body = {
    module: $("opt-module").value.trim(),
    seed: Number($("opt-seed").value) || 0,
    god: $("opt-god").checked,
    scripted: $("opt-scripted").checked,
  };
  writeSetting(KEYS.god, body.god);
  writeSetting(KEYS.scripted, body.scripted);
  const st = await call("/api/story", body);
  state.id = st.id;
  state.shown = 0;
  state.offered = false;
  $("transcript").textContent = "";
  $("settings").hidden = true;
  draw(st);
  await call(`/api/story/${state.id}/advance`);
  watch();
}

/** List what this party could play next. The server leaves out what it has finished. */
async function offerNext(st) {
  const res = await fetch(`/api/story/${st.id}/next`);
  const found = res.ok ? await res.json() : [];
  $("next-module").replaceChildren(...found.map(
    (f) => new Option(`${f.id} (level ${f.level})`, f.module)));
  $("next-module").disabled = $("play-on").disabled = !found.length;
  $("next-why").textContent = found.length
    ? `Your heroes are level ${st.level}. They start out rested.`
    : "There is no other adventure here to go on to.";
}

async function playOn() {
  $("play-on").disabled = true;
  try {
    draw(await call(`/api/story/${state.id}/play-on`, { module: $("next-module").value }));
    await advance();
  } catch (no) {
    $("next-why").textContent = `Could not go on: ${no.message}.`;
  } finally {
    $("play-on").disabled = false;
  }
}

async function send() {
  const said = $("speech").value.trim();
  if (!said || !state.id) return;
  $("speech").value = "";
  $("asking").hidden = true;
  draw(await call(`/api/story/${state.id}/say`, { speech: said, doing: "" }));
}

async function advance() {
  if (!state.id) return;
  $("advance").hidden = true;
  draw(await call(`/api/story/${state.id}/advance`));
}

// -- wiring ----------------------------------------------------------------

$("settings-open").addEventListener("click", () => { $("settings").hidden = false; });
$("settings-close").addEventListener("click", () => { $("settings").hidden = true; });
$("start").addEventListener("click", () => { start(); });
$("send").addEventListener("click", () => { send(); });
$("advance").addEventListener("click", () => { advance(); });
$("play-on").addEventListener("click", () => { playOn(); });
$("speech").addEventListener("keydown", (ev) => {
  if (ev.key === "Enter") send();
});

loadSettings();
// Nothing is playing until somebody starts one: a module is the user's own
// file and the server should not open one on a page load.
$("settings").hidden = false;
