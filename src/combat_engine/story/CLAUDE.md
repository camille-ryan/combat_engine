# Story Engine

The campaign runner. It decides what the fights are *for*: roleplay, skill
challenges, encounter setup and teardown, persistence, and the party carried
between all of them. The combat engine is a thing this drives.

`docs/STORY_ENGINE.md` is the charter. Global rules are in the root
`CLAUDE.md`. This file is what is different here.

## What is where

| | |
|---|---|
| `__init__.py` | fields **one** encounter: `field_encounter`, `opposition`, the XP budget, `Party`/`Sheet`/`harvest`. Predates everything else here. |
| `module.py` | a module is a graph of scenes. Schema, loader, validator. **What is noticed before a fight goes in `notices`, never `obstacles`**: an obstacle costs an action, and the computer tries only one that gives something. **A letter, map or confession found once it is over goes in `finds`.** **Words in another language go in the `tongue` of either**, never in `says`: only a hero who has it is told. **What hurts whoever goes near it goes in `dangers`** (`danger.py`, `thrown.py`): the page's numbers, squares of our own. **An earthquake is a `quake`** (`quake.py`). **What the heroes can do there to weaken a foe is an obstacle that `weakens`** (`weaken.py`). **A gate or bars that shut one side out are `bars`** in a `gated` room (`bars.py`). **A page's "you have 8 hours" is a `deadlines`** (`deadline.py`), counted in nights. **A map's rooms list their `doors`** (`doors.py`), and `exits` stays the book's own order: a party nobody asks walks that. **A printed battle map goes in `map`** (`battlemap.py`), doors, and ledges and pits (`heights.py`). **A foe there who can't see the party is off the board until it sees or hears the fight** (`unaware.py`, one switch: `FOES_WAIT`), and only the page can say otherwise, in `joins`. |
| `importer.py` | an adventure you own, out of a PDF and into a draft worth filling in. |
| `cast_list.py` | *four of something goblin-ish* → refs. Name, then theme, then shape. |
| `reflavour.py` | wearing a stat block as something else. |
| `table.py` | a board with nobody to fight on it, so a conversation can roll. |
| `challenge.py`, `long.py` | successes against three failures; one that runs on between scenes (`spans`, `hurdles`), where **one check that counts settles a hurdle and none comes twice**. In a fight, **a hero somebody plays is asked, never spent for them** (`seat.py`). |
| `objective.py` | what a fight is *for*, and what counts as failing it. |
| `quits.py`, `rite.py`, `away.py` | a foe that runs or gives up, by the page; one busy with a rite; a party that runs, and who is caught (**only a player decides to run**). **It pays like a dead one**, and one held fast cannot run. One that got away can warn a later fight (`Scene.warned`). |
| `standing.py` | where the foes start, when the page says. **The page gives words and never squares**, so the notes say the squares are ours. |
| `loot.py` | what a scene hands the party, and the item refs they carry away. |
| `formation.py` | where the party is standing when a fight starts. |
| `tension.py`, `unquiet.py` | the party's recent record, read back into the next scene's numbers; what may break a rest, by the page's table. |
| `dc.py` | what a check has to beat, by level and band. |
| `beat.py`, `heard.py`, `meant.py`, `whosays.py`, `onrecord.py` | a roleplay scene, one exchange at a time: who speaks, what they try, what they know, what it changes; a typed line split into said and done, and **whoever it asks is who rolls** (`heard.asked_of`: a rule, never the model); whom the line is for, somebody there, a friend or nobody (`meant.py`: two one-letter questions, mixed with what a rule can see); the form a reply is written on, and what is wrong with one. **A new fault in a reply gets a check in `whosays`**, not a sentence in the prompt. |
| `graph.py` | what a campaign knows: entities, facts, and where each fact came from. `docs/STORY_GRAPH.md` is the design. |
| `shelf.py` | which pages of a book are an adventure and which only describe the world. By page, never by book. |
| `pictures.py`, `gist.py`, `meet.py`, `printed.py`, `printed_challenge.py`, `longer.py`, `printed_checks.py`, `quested.py`, `unscan.py`, `kinds.py`, `settled.py` | pages into scenes, run by `scripts/gist.py` after `scripts/convert.py`: who is there and who starts a fight; whom the party talks to, what they tell, ask and offer; what a page prints in a fixed shape (a foe's rank, a quest's XP, who may be surprised, a skill challenge, one that lasts, a check under its heading); where a quest is set and done; a scan read again off its pictures, and words a scanner misread; who has a name and who is "the guard"; who is at which numbered place of a town. **What a rule can read off the page is never asked of a model.** |
| `sight.py` | what the players are told on arriving in an imported scene: the book's read-aloud text, else its own sentences sorted by rule, else the title. **Never let a model write it**, and never leave `sets` empty: `Scene.seen` falls back to the DM's page. |
| `reached.py` | which pages a campaign has been to. **A scene it cannot place opens nothing**, never everything. `run._may_say` holds the rest back from the DM. |
| `hearsay.py` | which facts any local would tell a stranger, marked at import by `ingest.py --common`. An unmarked fact is held back, unless the whole book is unsorted. |
| `tabletalk.py` | takes page numbers and rules talk out of a fact before the DM reads it, and out of the reply. |
| `resolve.py` | which names mean the same thing. **Nothing in play calls it yet** (#1838). |
| `scripts/ingest.py` | an adventure's pages into a graph, locally, every fact quoted and checked against the page. |
| `llm.py` | the model. A `Role` per job, two backends, a URL that can be a Tailscale host. |
| `dm.py` | the Anthropic DM. Predates `llm.py` and is **unexercised live** (#794). |
| `maker.py` | a character built by answering questions instead of being dealt. |
| `clues.py` | what the players must work out, and the lines that point to it, each proved. A person writes the list. **Play does not read it yet** (#1949). |
| `tavern.py` | who comes along, asked before the first scene. **A name, race or tie must be the player's own word**, in any form; only a class may be the model's. **Whoever is described is shown to the player before they join**, and what `join` writes, `leave` takes back. |
| `save.py`, `run.py` | the campaign, written down and played one scene at a time. |
| `scripts/play.py` | the way in. `check.py` runs it. |

## The failure mode this component produces

**A party that is quietly weaker, or a fight that is quietly the wrong one.**
Not a crash. Every bug found while building this had the same shape — a number
that moved when nothing should have moved it, and output that read as correct:

* a **skill challenge spent the party's encounter powers**, because
  `table.py` needs a started encounter so feats arm, and harvesting carried
  that into the campaign;
* a **role hint emptied a pool**, most minions carrying `role = 'minion'`
  rather than a tactical role, so filtering on one returned nothing;
* a **plural resolved to the wrong word**, and the names fell through to the
  theme tier silently.

So: **after a change here, play a whole module and read the party line between
scenes.** `scripts/play.py --play <module>` prints it. A number that moves
when nothing happened is the bug.

## Rules

* **A module is the user's own and never enters the tree.** `modules/` and
  `saves/` are git-ignored. Everything this component writes about a specific
  adventure goes there. The fixture in `scripts/fixtures/modules/` is ours,
  invented, every word — it has to be, because `check.py` plays it.
* **Check invented prose against the localisation by hand.** Authoring flavour
  text into a tracked file is a third way to leak a name and neither gate
  covers it: `--cited` needs a cited ref and invented prose cites none, and
  the wide walk waives two ordinary words. The fixture's first draft invented
  a creature name that turned out to be printed. One query over all 37k names
  finds it; guessing which of your own inventions to doubt does not.
* **Read the compendium glossary before writing a rules table from memory.**
  Two tables here came out of it — the DC-by-level numbers and the skill
  challenge complexities — and the remembered drafts of both were wrong. It
  is `select Txt from Glossary where Name = '...'`, the entries are mechanical
  vocabulary rather than prose, and it is on every contributor's machine.
* **Do not reach into `engine/`.** A change there widens `audit.py` to the
  whole corpus; the impact map can narrow it, and `check.py` prints the cost
  — read it off the run rather than from any figure written down. Nothing in
  this component needed one: `c.set_origin`, `c.deals`, `c.resist` and
  `skills.check` already existed. When something is genuinely missing, file
  it — #795 is the pattern.
* **`--no-dm` and `--no-llm` are load-bearing, not fallbacks.** `check.py`
  runs `--solo --no-llm`, and the `--solo` half matters: without it every
  character defaults to human, nobody declares, and the beat loop spins
  empty exchanges -- driven without being exercised. An instrument that
  needs a network goes red for the wrong reason. Any feature added to the
  model path needs an answer for the path without one.
* **A driver that does need a model reports a skip and counts it.**
  `affordance_match` is the pattern: `llm.reachable()` first, `out.skip()`
  with the reason, and the arithmetic still reconciles. `scripts/CLAUDE.md`
  is explicit that a quiet skip is not a check.
* **A secret is withheld from a prompt, never forbidden in one.** `Npc.hides`
  is not in the prompt at all; a transition's `win` text is not in the fact
  list at all. A 7B told a secret and told not to tell it is one unlucky
  sample from telling it -- and the field *beside* a guarded one is where
  this has actually gone wrong (#805).
* **`--god-mode` hands over every fight and says so, every time.** It
  exists because the AI policy is the weak half right now and a campaign
  that loses in chapter 1 stops, so reading four scenes of conversation was
  costing four fights. No board is built -- which is the point and not a
  shortcut, because a fast fake fight would still spend powers and surges
  through `harvest` and the party would reach the next conversation quietly
  weaker. Nothing a god-mode run prints is evidence about combat, and the
  banner, the scene line and `Step.notes` all say so.
* **A clamp is printed.** When the budget cuts a module's stated count, or a
  creature is deferred for being out of tier, it goes in `Step.notes` and the
  CLI prints it. `scripts/CLAUDE.md`: a silent cap reads as "covered
  everything" when it did not.
* **Every scene draws from its own stream.** `Random(f"{seed}:{module}:{scene}")`.
  A single stream threaded through a campaign would make adding a conversation
  change the monsters in the fight after it.

## The model

**The module carries the judgement, the model carries the voice.** Measured
before anything was built on it: asked to *adjudicate* three intents freely
the 7B got one of three right; asked to *match* them against a closed list,
3 of 3 over three runs at temperature 0. So an affordance is matched by an
enum-constrained call, the DC comes from `dc.py`, the roll from
`skills.check`, and the only thing the DM may state is the affordance's own
`win`/`lose` text. **Nothing the model writes becomes true.**

* **Read a transcript after changing anything on this path.** A synthetic
  probe does not reproduce a fault this component produces — eight for
  eight, and replaying the real beat is not enough either. The instrument is
  `logs/<module>.campaign.jsonl`, read by eye. A probe is good only for
  something already deterministic, or for a quality that varies rather than
  a fault that is rare.
* **A list of names is an invitation, and no instruction above it outweighs
  that.** Spare NPCs and the party roster stay out of the prompt. Supplying
  the roster took party members named per reply from 0.72 to 2.67 against a
  prompt that forbids exactly that in two places.
* **Supply the constraint, do not request it.** Invention is wanted and
  becomes canon; contradiction is not. Camille on `#830`: *"it's actually
  intended behavior for the DM to make things up and them to become canon.
  However, the made up facts MUST be consistent with the rest of the
  story."* So the pages' own sentences go in under "already true",
  `Director.would_know` runs *before* invention, and what is invented is
  written down and binds the next beat.
* **Only the player's own line is mined.** Resolving a companion's intent
  feeds the model its own output back as a thing to be consistent with.
* **What is held back goes to `Director.settle` and never to the DM.**
* **Keep a measured prompt a verbatim literal.** Never assemble one by
  interpolation, `textwrap` or `dedent`. A *reflow* of word-for-word
  identical text flips this model 5/5 to a different stable answer, and it
  does not show in a diff. When a constant must appear in both a prompt and
  a schema, write it in both and have a driver assert the prompt still names
  it. When two runs of "the same" prompt disagree, diff the **raw** strings
  before concluding the model is unstable — stable-but-opposite is this
  bug's signature.
* **A slot added to a measured prompt renders byte-identical when it is
  empty.** Put the separator in the value, not in the literal, so a caller
  with nothing to say gets the prompt that was measured. **Prove it by
  evaluating both literals** — `ast.literal_eval` the old one out of
  `git show HEAD:<file>` and compare the rendered strings. A source diff
  lies here, because a `\` continuation inside the string is not in the
  value.
* **No arithmetic reaches a prompt.** A number in a prompt is a number the
  model quotes back. A ruling that rolled arrives as a derived word from a
  closed set (`MARGINS`, `beat.FIGHTS`), never as a total, a d20 or a DC.
* **A note to the writer is imperative; a fact is a declarative.** The
  prompt's headings are never echoed and its fact lines are. So anything
  handed over that must not be printed verbatim is phrased as an
  instruction the model cannot narrate as-is — `challenge.standing` is the
  worked case, and its first draft was a sentence about the world that came
  back as the last line of a player-facing paragraph.
* **A metric that cannot tell the two behaviours apart is not a
  measurement**, and **a judge needs a positive and a negative control
  before any arm runs.** A judge that cannot give a stable answer is
  deleted rather than tuned — one scored 0%, 11% and 22% on one transcript
  by prompt wording.
* **A prompt addition is not free.** Start from a reproduction, not from a
  paragraph: the clause that recovered two dropped facts relapsed the echo
  five-fold.
* **Reply length is not promptable**, and `max_tokens` covers thinking *and*
  answer — a budget sized for the answer alone has bought a page of thought
  and an empty reply. A cold load is minutes, not seconds; do not read a
  first-call timing as the model's speed.
* **A bigger model is not the fix.** Same coverage, twice the wait.

## Importing an adventure

Any edition, locally:

```
uv run scripts/convert.py <module>          pages into scenes
uv run scripts/gist.py <module> --url ...   people and fights into scenes
uv run scripts/openings.py <module> --arm v4   what the import lost; needs no model
```

* **No number carries over from another edition** but a count of bodies.
* **A fight starts by itself only if the page has somebody attack whatever
  the party does.** Everybody else is talked to, with the fight behind a
  choice or behind what sets them off.
* **One short question at a time.** Asked together, a 14B calls everything a
  fight, and an example in the prompt comes back as the answer.
* **What the page does not say is left blank, and `openings.py` flags it.** A
  fault in one adventure is mended in the import, never in that adventure.

## The graph

The point of it is that it can answer **no**. Top-k retrieval never returns
nothing, and a lookup resolving to `None` is what makes *"I never met him"*
a true answer instead of an invented biography. `docs/STORY_GRAPH.md` is the
design.

* **`Graph.find` is exact** after folding case, accents and a leading
  article. A near miss **misses on purpose**.
* **Every fact carries where it came from** — `page` with a verbatim quote,
  `earned` for a roll, `invented` for something the table made up. A
  provenance the loader cannot read is **refused, not defaulted**: guessing
  would launder an invention into canon or throw away a citation.
* **An empty `told_by` withholds.** Knowing and telling are different; only
  telling reaches a prompt.
* **The quote is the fact.** No gloss — asking for one returned the entity's
  own name in 38 of 38 cases.
* **Every edge is groundable in a span**, and **a derived edge is never
  written to the file.** Only stated edges persist; loading re-derives.
  Otherwise the file records a derivation rather than what the page said.
* **`RELATIONS` is a vocabulary, not a closed set.** An unrecognised relation
  passes through — it launders nothing, which is what the `kind` and `source`
  refusals are for.
* **Do not read degree as importance.** A node carrying a generic alias is
  over-connected for a grammatical reason.
* **A pair question is asked of one line, not the beat.** `seen` carries
  every name from every earlier intent, so pairing off it ties together two
  things nobody mentioned together.

## Scenes and kinds

* **A kind accepted but inert is the drawable-and-inert fault.** Refuse what
  is not built — four of DMG2's five vignette types are refused at load for
  exactly this.
* **The schema and the runner move together.** Either alone is useless: an
  author writes a field that is ignored, or beats run on a scene the schema
  will not let carry anybody.
* **A scene with nothing written is untouched**, byte for byte, so every
  converted module prints what it printed before. That is the first
  assertion, not an afterthought.
* **`sets` is where they are, and goes to the DM every time**; `details` are
  spent, one per beat, each once. What somebody tells goes in their `knows`.
  `details` belongs only to the kinds that **run beats**; a pool written and
  never read is worse than no pool.
* **Losing a scene costs something and the plot goes on.** Camille's
  standing ruling — *"Skill challenes should never prevent the plot from
  progressing"* — so a stuck puzzle, a lost challenge and an impasse all
  take the scene's ordinary exit. `Scene.cost` is the penalty: any kind of
  scene, **the stake said first** (a cost discovered afterwards is a
  punishment, one stated beforehand is a stake), the **exit untouched**, and
  a `rest` cost spent, not sticky. A `lasting` one is owed until `play_on`.
* **The dead stay dead on a revisit.** `Campaign.cleared` is a count **per
  ref**, not a set of cleared scenes, and `refs` and `flavours` are filtered
  in step — they are zipped downstream, so dropping a ref without its
  flavour dresses a survivor as whatever died.
* **A timed scene is a reachability root**, `unless` is read before `when`
  so a prevented event is retired rather than pending for ever, a
  cancellation is **announced**, and `says` is told to the players — a
  deadline is useless as pacing if it is a secret.
* **The party rests by itself after a fight, and sleeps when a player asks, or worn out
  if no hero is a player's** (`run.rest`; unset `control` is a player's). `no_rest` and `no_night` tell the
  players why not (`night_after`: the fights that end it; `night_costs`: they may, for that many surges,
  **warned once first**). **Only the page refuses a night**; a rest scene is then a short rest.
* **Beats run BEFORE the rest, and the ordering is load-bearing.**
  `Table.strike` harvests the board's counts back over every sheet, so beats
  after the restoration write a board's resource state on top of it.
* **A dying character does not speak at camp**, and the rest then stands
  them up — in that order.

## Challenges

* **Three failures, and that number does not move with complexity.** It
  matches the compendium and the adventure, which is the right pair to
  follow where the printed DMG table disagrees.
* **Complexity is no higher than the party is numerous, plus one**, checked
  in `parse` because party size is the module's and a scene does not know
  it.
* **An in-combat challenge is complexity 1 or 2, refused rather than
  clamped**, comes **out of the encounter budget** with the figure said
  aloud, and **every check costs a named action** — paid with
  `Encounter.spend` and refused rather than rolled free when the character
  cannot afford it. One standard-action check per round; move and minor
  unbounded. That bound is this engine's reading and is named as policy, not
  dressed up as printed.
* **A won fight with a lost challenge is a lost scene**, and it says so,
  unless a danger in it is `quenched`: burning on is then the whole price.
  An unfinished challenge counts as lost. The narrowing sits *after* the
  objective branch, so a scene may state an objective **and** run one.
* **One skill cannot carry a whole challenge.** `Scene.cap_for` defaults to
  the complexity, and **withholds itself when it would make a challenge
  unwinnable** — a stated cap gets the same check. `leading` never picks a
  capped skill and `attempt` refuses one, for a model that knows no caps.
  **What a player may pick comes from `offers`**, never from `_options`,
  which holds only what is sensible.
* **Each sentence is said once.** The text is a fact and a fact does not
  become true again on the second success with the same skill.
* **A phrasing that is just the skill name is refused**, and it is **all of
  them or none** — a half-phrased challenge leaves the rest unreachable by
  any intent, silently, which is a cap nobody printed.
* **`SECONDARY_GRANTS` is `("bonus",)`.** A module spelling `"success"` is
  refused rather than reinterpreted.

## Lore and what the party knows

* **Nothing is capped.** Each row rolls against its own DC, so the number
  arriving is the dice and the party's skills rather than a number to
  choose.
* **A one-key sort, by DC.** The DC is the author's statement of obscurity
  and is stable; how many of the party knew a fact is *this run's dice*, so
  ranking on it reorders the scene every campaign and no fixture can pin it.
  Knower-count survives only where it says what the DC cannot — "only
  `<name>` knows".
* **A stated DC wins over a band**, because bands are lossy: a printed 15
  has no band at level 1 and was being rounded up to hard.
* **A fact that must stay unavailable gets no `Lore` row at all.** Five
  characters rolling make a band a router, not a gate — somebody passes an
  easy check essentially always. It belongs to an NPC's `knows` or behind an
  affordance.
* **Knowledge the module gates behind doing something uses `Lore.after`.**
* **Monster knowledge is deliberately not implemented.** Camille, `#987`:
  *"For now, I think I want to leave monster knowledge checks unimplemented
  and have the combat board provide omniscient information."* So the board
  shows what it shows regardless of who is looking. **Do not build a gate in
  front of it, and do not file it as a gap** — it is a decision, and no
  issue is open to carry the note. This does not touch `beat._recall`,
  which rolls the same five skills against `Lore` for a different job.

## The fight a scene fields

* **`BAND = 3` either way, and widening it is refused.** Camille on `#966`:
  *"I think what I want here is to stay in the +3/-3 band for now. Still
  field monsters as written in modules."* This engine's bonuses scale with
  level, so a level reach is a to-hit reach. `BAND` narrows what the engine
  **invents** and never what a module **states**.
* **The name tier is tried first, and its hit rate is the measurement to
  keep** — not the elegance of whatever replaces it. Theme-matching is the
  fallback, for creatures we do not have.
* **The budget clamps to what the database holds, and says it did.** The
  ceiling comes from the database, never from `etl`'s constant — `story`
  importing `etl` breaks a contract `.importlinter` holds. It is **not**
  computed from the printed curve: a figure `cast_list` cannot spend is
  worse than a 0.
* **An objective that cannot be met is worse than one that does not
  exist.** `None` and `defeat_all` are different answers and both legal —
  collapsing them removes the only way to field a fight that does not go
  through the objective code.
* **The difficulty step is one band and it is printed.** Both `harder` and
  `easier` together is refused rather than cancelled out. **A scene stating
  its own `xp` is not re-priced** — a module that prints a number for its
  own encounter is more trustworthy than our curve.
* **A party of four loses one creature, as printed; three or fewer take the
  printed XP down by the head.** Only for a scene stating its own XP: without
  one it is already scaled through `per_head`.
* **A fight reached without a rest is scaled back.** Short or extended both
  count — an extended rest is strictly more, so distinguishing them would
  make a night's sleep worth less than five minutes. A conversation is not a
  rest. It composes with the footing and **the product is clamped**.
* **`tension.footing` is only ever -1, 0 or +1.** Bounded is the design, not
  a safeguard on it: an unbounded loop that eases after every loss converges
  on a game nobody can lose. A module's stated `xp` never moves.
* **Readiness states the state; the Stealth contest is skipped**, because a
  converted adventure says it in prose rather than asking the DM to roll. A
  free round is a balance lever in a fight the budget sized for a fair
  start, so it is printed. `alert` is accepted and does nothing yet, and
  that is asserted rather than implied.
* **Reinforcements must state `until`** — with no last round they are an
  unbounded fight and reward. `worth=False` earns nothing, and **an unpriced
  wave is said out loud**. **`when` is for an event only** (`WHENS`); a walk is
  a round, `at`. **`needs` names who brings it**; kill them and it is paid for
  and never comes. Waves are **not** in `refs`. An arrival needs all of
  `loader.spawn`, `Encounter.join`, `join(beside=)` and `apply_flavour`.
* **An ally is a `FoeSpec`**, deliberately the same type, so it is drawn by
  the same tiers. **It is there from the start**: a later one is refused.
  **`lived` names the fight they must have survived.** Drawn **before** a penny
  is spent; their worth is added to what the opposition may cost, at **their
  own XP**, not a standard monster each. The XP share divides by characters
  *plus* allies. An ally is no character: the party still holds its own sheets.
* **A dressed trap is priced as a standard monster** and paid for out of the
  budget. DMG2 prices a single-shot trap as a minion and an ongoing one as a
  standard — and since `#956` gave a trap a turn, about half of what `dress`
  arms is ongoing. The allowance is worked out *before* the board exists, so
  which kind each will be is unknowable: the cautious rate is the right one,
  because an allowance may be too small and must not overspend.
  `None` means "nobody worked it out", which keeps every arcade board as it
  was. **A scene that lists `traps` gets those, paid as printed; none are
  drawn there, nor for a printed price with named foes.**
* **A room's default does not move.** `bands_of(FLOOR)` reproduces the old
  constants and `line_up` is byte-identical to the expressions it replaced.
  A cut corner is **blocking squares**, the mechanism a pillar already uses.
* **`TEMPLATES` are asked for, not drawn.** Adopting the book's equal-weight
  roll would re-shape every arcade board and owe a re-record. **A role
  filter that empties the pool is dropped rather than obeyed.**
* **Formation is an order and a number, never coordinates** — a player knows
  "front" and does not know the board is 16x12. The default is byte-identical
  to the old expression, `by_role` is offered and not imposed, and a spread
  of zero falls back to the printed default rather than to one.
* **The dead leave the party and the dying are stood up.** Camille's two
  rulings, 2026-10-30, verbatim as the options read:

  > **The rest stabilises them.** A scene boundary brings a dying character
  > to 1 HP. No balance change, every fight starts full-strength, and nothing
  > else is needed. A house rule, not the printed one.

  > **They leave the party.** The character is out of the campaign. The party
  > plays on short-handed, and chargen can deal a replacement later.

  The line between them is `Sheet.down`, the death floor. **`bury` runs
  before any rest** — an extended rest sets `hp = None`, which erases the
  number that says somebody died. `personas`, `control` and `formation` run
  parallel to `sheets` by index, so the assertion is ordered tuples, never a
  length. **They wait in `Campaign.dead`** for `raising.py`. `falls.py` tends whoever drops outside a fight.
* **Exposure uses fixed DCs, not a level band.** `dc.py` scales because a
  challenge is pitched at the party; weather is not, and reading these off
  `dc(level, band)` would make frigid cold *easier* for a stronger party. A
  check **per danger**, and rolled on the board but spent **after it is
  struck** — `harvest` writes the board's surge count back over every sheet.

## XP, quests and treasure

* **Every figure is read off `game.db`, never written down.** A table here
  can disagree with what the monsters are actually worth, and then two
  numbers describe one rule.
* **`WORTH` must never touch an award.** A creature's row already carries
  its rank multiplier, so applying it to a reward pays five times over.
* **An encounter has to have been overcome, and overcoming is not killing** —
  killing, routing and capturing all pay. God mode therefore earns nothing,
  and that falls out of `made.enemies` being empty rather than being
  special-cased.
* **One level per character per scene boundary, and this component decides
  only *when*.** `chargen.advance` decides what the level brings. `xp.ready`
  compares against the character's *current* level, so nothing more is
  needed to stop the same level being taken twice — **a guard keyed on the
  character blocks every later level instead**, which capped a campaign at
  one level each (`#1836`).
* **A quest carries a state, not a flag** — `"" | "open" | "done" |
  "failed"` — because two active quests may be mutually exclusive, so
  completing one must be able to **fail** the other and a failed quest must
  stay failed. **Any kind of scene may grant one.** Its `xp` is the whole
  party's figure, it goes at the top of the module and never on a scene, and
  one resting on a fight needs the fight won.
* **A find goes in the pack, and `wear.py` puts it on**, between scenes only;
  a `shop` (`shop.py`) sells common items. It must fit, and what was used stays
  used. **The computer's heroes wear what is better at once; a player's hero
  never changes alone.** `Sheet.kit` is what a fight reads, never `carried`.
* **`ITEM_STEPS` descends**, because the page lists parcel 1 as the best.
  A parcel at a level the database prices nothing at is **dropped rather
  than retried elsewhere** — substituting would hide a gap in the corpus. An
  item goes to **one** character because an item is one object; coin divides
  because coin does. `shares` sums to the level's total exactly, with the
  overshoot taken **off** the largest parcel.
* **A caller cannot re-derive a parcel's level**, so `parcels_for` returns
  the step. The group-size table is **clamped at eight, not extrapolated**.
* **A purchase lands in `carried`, not worn**, and there is **no stock
  refusal** — the printed guidance is money and nothing else, so the absence
  is asserted as deliberately as the refusals that exist. The sale is
  one-fifth, exactly. An item is not one price: a purchase names a rung, and
  a level it has no rung at is 0 rather than the nearest one.

## People, things and the day

* **A recurring character is the same person each time.** `Module.cast`
  holds `wants`, `voice` and `looks`; `knows`, `hides` and `unseen` stay on
  the scene, because what somebody tells you depends on where you meet them.
  A contradiction is **refused, not resolved** — preferring one side is how
  the drift stayed invisible. A name not in the cast is a walk-on, so a typo
  still makes a second person quietly.
* **A thing handed over in prose has somewhere to go.** `Scene.grants` takes
  the page's name *or* the ref. **An unresolvable word is reported, never
  dropped** — swallowing it would reproduce the original bug inside its own
  fix. Round-robin from the first sheet: one consumable for four characters
  is one character carrying it. Nothing spends one, deliberately.
* **Resolution is not done at validation time.** `--validate` is the one
  command a converter runs before anything is built, so it must work with no
  database.
* **Two encounters are a milestone, and the count is weighted** — 0, 1 or 2,
  and only a `combat` scene counts at all. It lives on `Campaign`, not
  `Party`; `world.milestones` is set in `run._fight` **before**
  `encounter.start()`, because a trait reads it at arming; and the number is
  printed when non-zero, which is what makes it checkable at all.

## Seams

* **Import from `story/__init__.py` rather than changing it** — arcade mode
  is built in parallel. It is a rule with exceptions, so **the bar is a
  stated reason in the commit, not an unbroken record**, and `NOTES.md`
  carries the four taken so far with what each cost.
* **A new dealt field must be taught to BOTH dealers.** `Party.of` and
  `maker.dealt`, in the same commit; `drivers.chargen_defaults` asserts they
  produce the identical `Sheet` and has caught this exact shape six times.
* **`Campaign` is hand-serialised.** A field written in `to_dict` and not
  read in `from_dict` resets silently on every load. `Sheet` round-trips
  through `asdict` and does not have this problem.
* **An unobservable effect gets an event, never a harness that diffs
  state.** The board does not outlive the fight, so `Step.stood`,
  `Step.surprised`, `Step.traps` and `Step.room` record what it did.
* This component reaches into `chargen`, `content.loader`, `engine` and
  `policy` — the only one that touches all four, which makes it the
  integration point, the same position `api/` is in. **Prefer pushing a rule
  down to where it belongs over adding a fifth thing this layer knows.**
* Who imports `story/`: `grep -rl "combat_engine.story" --include=*.py .`

## Checking

```
uv run scripts/play.py --validate <module>         every problem at once
uv run scripts/play.py --play <module> --seed 7    a whole adventure
uv run scripts/play.py --play <module> --god-mode  the story half, no fights
uv run scripts/check.py --only play,drivers        the component's own cover
```

The driver list, what each one caught, and the traps in writing a new one
are in the **`check-story-change`** skill. `affordance_match` is the one that
needs a model and **skips** when none is serving; the rest run offline.

**Read the driver and assertion counts off the run, never off a file.**
`uv run scripts/drivers.py <names>` prints the total.

**Clear `__pycache__` between a break and its restore.** A restore landing
in the same second as the `.pyc` does not invalidate it, so the tree reads
correct and runs broken: `find . -name __pycache__ -type d -exec rm -rf {} +`.

---

**`NOTES.md` holds why each rule above is a rule and what it cost to
learn.** Read it when a rule here looks wrong, arbitrary, or more cautious
than it needs to be — not before.
