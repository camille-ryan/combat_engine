# Content

Hand-written rows: what each power, monster ability, item block, feat, class
feature and racial power actually *does*. Written in the engine's DSL; reads
numbers from `data/game.db`; never generated.
`find . -name '*.py' | wc -l` for the module count.

Global rules are in the root `CLAUDE.md`. **`docs/AUTHORING.md` is the
long-form reference and must be read before writing rows** — the `Cast`
surface, and a list of the things that are *silently false* and have each
cost somebody an hour. This file is the rules; that one is the why.

## The shape of a row

A decorated function. **The decorator header is data** — read by the UI and
the AI policy without running anything — and **the body is code** against a
`Cast` called `c`.

* **The body runs once per target.** `c.first` guards a once-per-power line.
* **Almost every `Cast` method defaults to `c.target`, not `c.me`.** If the
  sentence is about the character, pass `on=c.me`. This is the commonest
  single mistake here.

  **In a `target=NO_TARGET` row it is a certainty, not a risk**, and
  `lint.py` fails you for it. There is no target, so a bare call acts on
  nobody — `c.bloodied()` is False in every fight. Rows written that way
  **audit green**, because each has a second clause that does fire: the row
  fires, does something, and reports finished. In a row that *has* a target
  the same call is usually right, and **only the card can say**. #564.
* **Naming the attacker does not name the victim.** `c.basic(who=other)`
  says who swings; `on=` is who gets hit, and it defaults the same way.
  `c.basic` returns False before it rolls, so "an ally can make a basic
  attack" silently never happens. `_foe_beside(c, who)` is the helper —
  adjacency to the **attacker**, since adjacency to the caster is the wrong
  question when somebody else is swinging.
* **A declared trigger must be `on=Trigger(event, predicate, text)`.**
  `trigger="..."` alone is prose the engine never reads, and the row will
  never fire.
* **A row holds either a printed trigger or standing modifiers, never
  both.** With `on=` declared the body runs only when the trigger fires, so
  modifiers laid there are never laid.

## Markers — seven, and three take plain words

A row is fully implemented before it is added, or it carries **one** marker
naming **one** gap.

| | |
|---|---|
| `todo=(symbols,)` | nothing works. Refused in play |
| `dropped=(symbols,)` | plays, one named clause missing |
| `narrative=("skill:name",)` | finished; the clause has no combat meaning |
| `declined_clause=(symbols,)` | one clause of a working row is a scope decision |
| `obsolete="why"` | superseded by a rules change. Never offered, not waiting |
| `declined="why"` | we are not building this |
| `defect="why"` | the compendium is missing what the row would be written from |

Plus `out_of_combat=True` for a row that is complete and inert in a fight.

**Symbols only for the first four — a sentence is refused at import.** The
last three take plain words, because there is no symbol to wait for.

* **`obsolete=`, `declined=` and `defect=` are all refused by `usable` and
  excluded from every chargen draw**, so they reach neither a player's list
  nor the dealer's. Each requires a docstring saying why.
* **`declined=` is a scope decision about the whole thing, and the unit is
  the thing, not the row.** Say **whose call it was and when** — the next
  reader's question is "can this be revisited" and nothing else answers it.
  Decline the item, not the lines that happen to mention it: a bonus on an
  item nobody can otherwise use goes with the item.
* **`declined_clause=` is for one clause of a row that plays.** A subset of
  the row's own `todo=`/`dropped=`, so the row still says the clause is
  missing and this says nobody is coming back for it. **Requires a docstring
  giving whose call it was and a date**, refused at import without one.
  Camille on `#1242`: *"Let's not build an encumbrance system. And yeah,
  build a marker that indicates this."* Subtracted in `Power.unfinished`,
  the one property `blocked.py` and `todo.py` both read.
* **Nothing else can say either of those.** `todo=`/`dropped=` name a
  symbol, so `todo.py` reports the row **ready** the moment that symbol
  lands — exactly wrong for a row nobody intends to finish. `narrative=`
  claims it plays. `defect=` blames the compendium, which has the page.
* **`defect=` only when nothing survives.** A blank defence on a row that
  never rolls that line still plays, and takes `dropped=` with the clause
  named. Most rows with a blank attack defence play; flagging them all would
  refuse working rows.
* **`defect=` drops the whole compendium entry**, whatever kind it is.
  Camille's rule, widened 2026-10-15 from the monster case:

  > *"defective entries should be dropped from the game… I mean that the
  > ENTIRE compendium entry should be dropped if any part of it is
  > defective."*

  A monster fielded without the ability its card is *about* is wrong in
  every fight, not merely incomplete, and so is a tome still paying its
  Property while the Power it is named for cannot be written.
  `dsl.entry_defect` is the one reader and `dsl.entry_of` decides what one
  entry is — a stat block's abilities belong to the creature, an item's
  Power **and** Property to the item, a `p…b` second card to the power it
  was printed inside. A feat pair is two printed ids and so two entries;
  **the convention cannot be read off the ref.** It cannot be combined with
  any other marker or with `out_of_combat`. #600.
* **You do not decide `defect=` yourself.** An authoring agent cannot read
  the compendium. Refer the garbled line up to the main session, which can,
  and which answers with what the page says or tells you to flag it. #360.
* **A marker names one gap.** A symbol doing duty for two different needs
  cannot go red or green correctly for either — one serving three needs made
  twelve rows report ready when a third of it landed. If two rows wait on
  different things, they want different symbols.
* **Reuse a symbol already in the tree** so the groups mean something:
  `uv run scripts/blocked.py --group`.

## Check the verb does not already exist before marking

Most gaps filed here have turned out to exist under another name. **In this
order**, and `grep` over `cast.py` is the last resort rather than the first
— it asks you to guess the name, which is the thing you do not know:

1. **`docs/symbols/<category>.md`** — if you know what *kind* of symbol you
   want. Generated from `Cast` and `query.py` and gated by `check.py`, so
   neither a verb nor a reader can be missing from them. Each `Cast` page
   ends with the near-misses that live in another file, because the category
   is not always where you would look: combat advantage is in
   `modifiers.md`, not `conditions.md`.
2. **`docs/symbols/reading.md` if the thing you want *asks* rather than
   does.** The only page not generated from `Cast`: `query.py`'s readers,
   which are the other half of what a row calls. Three families in one
   session were marked as engine gaps when the reader already existed. **If
   your clause reads the board rather than changing it, open this before
   `--find`.**
3. **`uv run scripts/vocab.py --find <word> <word>`** — searches what a
   symbol *says it does*. **Separate words, never a quoted phrase**: the
   arguments are ANDed and no docstring holds your literal string. Four
   verbs that exist were marked missing in one session over exactly this.
4. **`uv run scripts/vocab.py --brief`** — the signature of what you found.
5. **`uv run scripts/blocked.py --group`** — to reuse a symbol rather than
   mint a synonym.

`cast.py` holds hundreds of members with `as_basic`/`no_basic`/`counts_as`
and `instead_of`/`instead_of_now`/`pre_empt` sitting next to each other.

## A row's own store must live on the world

**Never `id(c.world)` as a dictionary key.** CPython hands a collected
object's address to the next allocation, so a latch in a module-level dict
keyed on it outlives its board and the next `World` at that address reads it
as its own. Measured on one audit call: three of 48 boards landed on an id
already in the store, and the verdict moved on every call in one process.
#907.

| the question | the verb |
|---|---|
| once on this board, ever | `c.once_per_board(c.me)` |
| once this round, or this turn | `c.latch` / `c.latched` |
| once per *use*, across its targets | `c.first` |

A **balanced** re-entrancy guard — added and `discard`ed in a `finally` — is
sound on `id(world)` and is deliberately left alone: its entry exists only
while that world is live, and a live object's address is not reused.
`drivers.board_latch` is the gate.

## Write refs, never names

**Nothing you write may contain a printed name** — not a docstring, not a
comment, not a variable, not a section header, not a string. A comment that
merely *described* a power, inferred from its keywords, has leaked a name.

**You are shown names**, since 2026-10-12: every spec ends with a
**glossary** listing each ref the card mentions beside its printed name,
with your row's own ref marked. Camille's call, because the old arrangement
left a row unable to tell when a clause meant **itself**.

So **read the glossary to orient, copy from the body.** The body is all
refs, which is what makes it safe to paste from. `leaks.py --cited` is in
`check.py`, fails if a file prints the name of a ref it cites, and will name
your file.

**Searching the web for a mechanic you do not understand is encouraged.
Searching for a name is not.** Reading `game.db` for numbers is fine;
reading it for names is not.

## By subdirectory

**`monsters/`** — numbers load from the database and are never hand-written.
A stat block prints a finished total, so `Attack(vs=AC, printed=6)` says
what the page says and the engine takes the level back out according to
`world.scaling`. Damage goes in the header as data so MM3 rescaling works.

**`items/`** — an item is a base item with properties laid on top. **The
unit of work is a block** (`i601p1`, `i601x1`), not an item. An item Power
is an ordinary `@power` with `cls="item"`; an always-on Property is
`action=NONE`. Crit riders and enhancement are columns, not body code.
`Level 11:` / `21:` lines are out of scope and **must not be marked
`todo`**.

**`feats/`** — a feat is usually a trait. `kind=` is the word the card
prints before "bonus" and nothing else. **A prerequisite is a column**
enforced by `chargen.meets`, never `Power.requires`. A power-granting feat
is a pair (`f959`/`f960b`) — the `b` suffix is the convention for a second
card with no ref of its own.

**`races/`** — `cls` holds a **race ref** (`r33`), not a class, for the same
reason a theme row holds `x7_642`: a printed name in that column is a leak.
A racial trait says its race in its own ref (`rt:r33-...`).

**`features/`** — class features, which no spec file lists. Distinct from
feats.

## A feat that names one power writes its clause into that power

Gated on `c.feat("<the feat>")`; the feat row stays declared as a pointer.
#550.

* **Credit the effect to the feat with `c.credit`.** Everything laid inside
  the block is that feat's doing rather than the power's — without it the
  effect is the *power's*, so its label and its `by` both say the power and
  the feat reports SILENT while working perfectly. Camille's call on `#550`.

  ```python
  if c.feat("f974"):
      with c.credit("f974"):
          c.penalty(AC, 2, on=victim, until=When.EONT)
  ```

  **`label=` is not it.** `c.bonus`, `c.penalty`, `c.flat` and `c.damage`
  take no `label=` at all; where one is accepted it sits on the `Mod`, for
  the non-stacking rule, not on the effect `audit._claimed` reads. A block
  is one door every effect verb reaches. It is a **stack**, so an inner
  block gives the outer one back rather than clearing it.
* **One feat per bracketed category applies to one use of a power.** The
  category is in brackets after the printed name, and **is** in `game.db` as
  `feat.category`; `scripts/spec.py` prints it in your brief. **Never group
  by the last word of the printed name** — two categories both print
  "… Style", and that reading got four of the first five migrated rows
  wrong. #557.
* **`c.declare(category, *feats)` picks the one, and it goes before
  `c.strike()`** — the card says to declare before making the attack, so the
  choice cannot depend on the roll. Then branch on `if arena == "f974":`,
  **never `c.feat("f974")`**: `c.feat` says only that it is held, and a
  chain of those *falls through*, paying a second feat's clause when the
  first one's condition missed. #554.
* **Nothing has to be pre-wired.** The old rider shape only reached a power
  written to *ask*, and almost none were.

**Two exceptions keep the old shape.** A feat naming a *class* of powers
("any implement attack") has no finite list of bodies to edit, so it keeps
`c.pre_empt`/`c.instead_of`. And **a limit that spans the powers it names**
— "once per encounter, when you use a power associated with this feat" — is
**one** hold across every power on that line, so migrating it gives each
body its own hold and the character gets it once per *power*: strictly
stronger than print, with nothing reporting it because both halves are
individually correct. `c.once_per_board` cannot rescue it either, since it
keys on the calling row's own ref. These keep a trait-level
`c.watch(Hit, ..., once=True)` matching `ev.power in refs`. **The tell is in
the printed sentence**: a clause that says "once per encounter" *and* names
several powers has one limit between them, and a limit is not divisible the
way an effect is. #924.

## Moving a clause into a body changes what chargen reads

Both readers are source-level, and this is the cost easiest to miss because
nothing about it looks like a feat problem:

| reader | what it decides | how it fails |
|---|---|---|
| `_does_more_than_damage` | the `has_a_rider` draw term | flips a damage-only body to a rider row, so the draw moves and **every replay fixture diverges** |
| `_leans_on` | a build's score | moves which build a class takes, which `replay` may not see at all |

The first is loud, the second silent. **A clause landing in a damage-only
body owes a replay re-record** — a baseline write, so it belongs to whoever
owns the gate, not to an authoring agent. Skip the clause and say so.

**Prose does not decide the draw.** `_does_more_than_damage` walks an `ast`,
so a docstring is a `Constant` and not an `Attribute` and line breaks do not
survive a parse. #1093.

**Do not trust a comment about what these readers skip.** One said
`_does_more_than_damage` "skips clauses gated on `c.feat`"; it does not, and
it is backwards — a `c.feat` gate pushes a body *into* the rider bucket.
#1092.

## Chargen has moved out

`src/combat_engine/chargen/`, its own package: content should be the thing
chargen deals, not the other way round. Import `from combat_engine.chargen
import LIGHT`. A prerequisite is still enforced by `chargen.meets` and is
still not yours to write.

## Checking

Your own refs, by name. **Not `--monsters`, not `--class`, not `check.py`.**

```
uv run scripts/lint.py <your file>
uv run scripts/audit.py <your refs>
uv run scripts/show.py <ref>       printed text beside emitted events
```

* **Import your own file first, and write the row only once you have
  decided.** Agents partition by **file** and share an **import graph**:
  `content.load()` walks every package, so a row that is syntactically valid
  and semantically invalid — a prose marker is the measured case — raises at
  *import* and takes down every other agent's probes along with your own.
  One transient prose marker killed four agents' probes for minutes.

  ```
  uv run python -c "import combat_engine.content.items.implement_b"
  ```

  **The discipline that avoids it entirely** is to make the write the *last*
  step after the decision, rather than an edit-then-think loop. A
  half-written row is not private: it is the shared state every other agent
  imports.
* **Above three agents, take a worktree each.** Camille on `#1223`: *"3 is
  fine as long as we're conscious of machine limitations."* So it is a
  number **and** a condition, and the condition is the operative half — a
  wave of two or three shares the tree; above that, one worktree each with
  **its own `.venv`**, never the main checkout's; and whoever starts the
  wave checks the box is otherwise idle first. Swap is the harder limit than
  CPU.
* **Do not set a worktree up by hand.** `uv run scripts/worktree.py --add
  <name>`, and `--check` audits every one git knows about. Two of four on
  this machine were already wrong when that was written, set up by hand by
  someone who knew the rules. The traps: sharing `.venv` re-points the
  editable install so the **main** checkout imports branch code (#1207); an
  own `.venv` moves `db.ROOT` to a tree with no `localization/`, so it is
  **necessary and not sufficient** and a live worktree spent three weeks
  with a leak gate that checked nothing; and installing `-e .` from the main
  checkout against the worktree's venv installs the **main** tree and looks
  exactly like success.
* **Who you are changes two rules.** A parallel content agent lints **only
  its own file** — a tree-wide `ruff --fix` has destroyed another agent's
  work — and never touches git. The main session lints the tree and commits.
  **Content is the one component this applies to**, and that is the point:
  the root file's *"Who runs the gates"* draws the general line, and rows
  are the case that verifies without the shared suite. Running `lint.py`
  tree-wide while other agents are writing sees whatever half-finished state
  they are in.
* **`audit` reporting `ok` is weaker than it looks** for a row hanging
  clauses on a `Hit` — it once credited the harness's own provocation to the
  row. If a row's verdict matters, prove it with a positive **and** a
  negative control.

---

**`NOTES.md` holds why each rule above is a rule and what it cost to
learn.** Read it when a rule here looks wrong, arbitrary, or more cautious
than it needs to be — not before.
