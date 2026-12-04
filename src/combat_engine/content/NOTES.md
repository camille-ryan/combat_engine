# Content — notes

The measurements and worked cases behind the rules in `CLAUDE.md`.

**`CLAUDE.md` is the only authority.** This file is **not** a rules file:
it holds the evidence for rules stated there, and a sentence here that reads
like a rule is a *superseded* one. Several were corrected by `#1748` --
`cast.py`'s length, the content module count, the marker set, which seam
has how many sites -- so **never act on a figure or a statement from this
file.** Read it to understand why a rule exists; obey `CLAUDE.md`.

Derived from the file as it stood at `357f721e`, keeping the blocks that
did **not** survive into the rewritten rules. The full original is
`git show 357f721e:src/combat_engine/content/CLAUDE.md`. Numbers are true as of the day each was measured
and are not maintained.

---


## The shape of a row

A decorated function. **The decorator header is data** — read by the UI and
the AI policy without running anything — and **the body is code** against a
`Cast` called `c`.

  **In a `target=NO_TARGET` row it is not a risk, it is a certainty**, and
  `lint.py` fails you for it now. There is no target, so a bare call acts
  on nobody: `c.bloodied()` is False in every fight, `c.held()` is an
  empty list. 20 rows were written that way and **all 20 audited green**,
  because each had a second clause — a heal, a shift, a summon — that did
  fire. The row fires, does something, and reports finished. #564 is the
  harder half: in a row that *has* a target the same call is usually
  right, and only the card can say.

## Markers — the case history

*(This heading said "six". There are seven; `CLAUDE.md` has the list.)*

* `todo=(symbols,)` — nothing works. Refused in play.
* `dropped=(symbols,)` — plays, one named clause missing.
* `narrative=("skill:name",)` — finished; the clause has no combat meaning.
* `obsolete="why"` — **superseded by a rules change. Never offered, not waiting.**
  A reason in plain words, because there is no symbol to wait for. The other three
  could not say this: `todo=` means "nothing works yet", so `todo.py` reports the
  row ready the moment its symbol arrives — exactly wrong for a row nobody will
  ever want. Refused by `usable` and excluded from every chargen draw, so it
  reaches neither a player's list nor the dealer's.
  Requires a docstring saying why.
* `declined="why"` — **we are not building this.** Not unfinished, not
  superseded, not a gap in the source: a decision that the mechanism is out of
  scope. A reason in plain words, and **say whose call it was and when** — the
  next reader's question is "can this be revisited" and nothing else in the row
  answers it. Refused by `usable` and excluded from every chargen draw, exactly
  as `obsolete=` is.

  The other five all say something false here. `todo=` and `dropped=` name a
  symbol, so `todo.py` reports the row ready the moment that symbol lands —
  exactly wrong for a row nobody intends to finish. `narrative=` claims it
  plays. `defect=` blames the compendium, which has the page. `obsolete=` is
  the closest and is the one worth keeping clean: that row was retired by a
  *rules change*, and writing a scope decision into it would blur the single
  word carrying that argument.

  Does not count toward `blocked.py`, which reads `todo + dropped` — a
  declined row is not work owed, and needs no bucket of its own there.

  **The unit is the thing, not the row.** First use was the 11 Fortune Card
  rows (Camille's call, 2026-10-09, #482), and the instructive one is
  `i3333x1`: it prints only a +1 to Bluff and names no card at all, and it
  is declined anyway, because `i3333p1` is a Fortune Card power and a bonus
  on an item nobody can otherwise use is not worth keeping. Decline the
  item, not the lines that happen to mention it.

  `declined=` cannot say this: it refuses the whole row, and these rows
  play. Camille, asked directly on `#1242`, 2026-11-11:

  `rt:r2-t3` is the first and the shape is typical — its armour half is
  written and working, its heavy-load half waits on an encumbrance model
  nobody is building.

  **This paragraph used to say the case was "built in `blocked.py` and
  removed", and that was half wrong in the direction that matters.**
  `blocked.DECLINED` came back on `#1039` and has kept clause-level
  decisions out of the owed list ever since, so the **count** was already
  right. What no mechanism could do was tell a reader of the *row*: the
  decision sat in a set in `scripts/blocked.py`, nowhere near the header
  it governed, so `dropped=("Gear.load",)` read as ordinary unfinished
  work. An ELI5 of mine told Camille the opposite — that such a clause
  "stays on the owed list" — and she ruled on that premise. The ruling
  stands and the reason given for it was wrong, which is worth recording
  separately.

  Subtracted in `Power.unfinished`, the one property `blocked.py` and
  `todo.py` both read, so neither learned a new field.
  `drivers.declined_clause` is the gate. The four terrain symbols stay in
  `blocked.DECLINED` rather than migrating: that decision reaches 13 rows
  across two files, so moving it is its own content change.
* `defect="why"` — **the compendium is missing what the row would be written
  from.** Not a gap in this engine: a gap in the source, so no symbol will ever
  close it and `todo=`/`dropped=` both lie by naming one. Refused by `usable`
  and excluded from every chargen draw, like `obsolete=`, and it **cannot** be
  combined with any other marker or with `out_of_combat`.

  **Only when nothing survives.** A blank defence on a row that never rolls that
  line still plays, and takes `dropped=` with the clause named. Of 26 rows with
  a blank attack defence, **23 play and 3 do not** — flagging all 26 would have
  refused 23 working rows.

  **It drops the whole compendium entry, whatever kind of entry that is.**
  Camille's rule, widened on **2026-10-15** from the monster case:

  A stat block already behaved that way and the argument generalises: a
  monster fielded without the ability its card is *about* is wrong in every
  fight, not merely incomplete, and so is a tome still paying out its
  Property while the Power it is named for cannot be written. Before the
  widening a defective item Power dropped only itself, so the item was
  still dealt and still worn.

  `dsl.entry_defect` is the one reader and `dsl.entry_of` is what counts as
  one entry: a stat block's abilities belong to the creature, an item's
  Power **and** Property belong to the item, and a `p…b` second card
  belongs to the power it was printed inside. A feat pair (`f959`/`f960b`)
  is two different printed ids and so genuinely two entries — the
  convention cannot be read off the ref. `loader.defective` is now one line
  over it, and that fixed a latent miss of its own: its old prefix walk
  looked for `m1932a…` and would never have matched a conjuration's
  `m1932c0a…`.

  `todo=` and `dropped=` do **not** do this, and that is the line worth
  holding: those mean unfinished, not wrong, so the rest of the creature
  plays and `todo.py` reports the row ready the day its symbol lands.
  `drivers.defective_entry` asserts both halves. #600.

## An at-will may be up before the fight starts. An encounter or daily may not

Camille, asked directly, 2026-11-17:

> *"as a rule, I think we can assume that characters can activate at-will
> abilities before combat, but not encounter/daily ones."*

So a clause whose only meaning is *before* the first roll is **writable on
an at-will row** and is not on an encounter or daily one. `p13591` is the
worked case: an at-will stance granting *"a +4 power bonus to initiative
checks"*, which was marked unwritable on the reasoning that a stance cannot
precede the encounter. Under the ruling it can, and the clause means what
it says.

**Hang it on the event, not on the body.** The distinction is not a gate on
how the row was used -- it is where the clause is written:

* in the body, `c.initiative(4)` takes effect immediately, so a stance
  assumed on turn one re-splices the initiative order *mid-fight*, which is
  stronger than a card that modifies a check already over;
* on a `c.watch(InitiativeRolled, ...)`, it pays out exactly when the
  stance preceded the roll -- the ruling's case -- and does nothing when it
  did not, which is print's case.

One mechanism, both readings correct, and nothing has to ask which happened.
The same shape fits any before-the-fight clause: find the event the card's
moment really is, and arm it.

**What the ruling does not say.** It is about what a character may *have
done*, not about a pre-combat phase existing in this engine -- nothing
calls a row before `Encounter.start()`. So an at-will clause written this
way is correct and may still be unreached until something assumes it
earlier. That is a story-engine question and belongs on an issue, not in a
marker on the row.

## What `usage=` means on an `action=NONE` trait, which is less than it looks

Measured on **2026-10-15**, after I corrected eight rows on a premise that
was false and had to go and check:

```
2,326 rows are action=NONE with usage=ENCOUNTER and no declared trigger
```

So `usage=ENCOUNTER` on a standing trait is the tree's **majority**
convention, not an error, and the claim that `AT_WILL` was the convention
"without exception" — which two of my own commit messages assert — is
wrong. Read this instead of those.

It is also nearly inert, and the reason is worth knowing because it decides
which of the two cases is a real fault:

* **No declared trigger.** `turns.arm_traits` arms the row at the start of
  the fight with `use(..., spend=True)`, so an `ENCOUNTER` usage is spent
  by the arming — after the trait has already done its work. Arming happens
  once per creature per encounter and the world is fresh each time, so the
  spend is never observed. Either value plays identically.
* **A declared trigger.** `arm_traits` deliberately skips these ("arming it
  at the start would fire it once, out of nowhere, and never again"), so the
  row fires on its trigger instead — and `ENCOUNTER` means **once per
  fight**. If the card prints no such limit, that is a real and silent
  narrowing. `lint.py` checks exactly this case and currently names 18 feats
  for it.

`cards.py` is the other half and only sees what the card prints: it reads a
usage from the **head** of the spec, so a trait whose text opens with
"(…; at-will)" is checked and the far commoner trait that prints no usage
word at all is not. That is why `m2022c0a1` was caught and six identical
siblings were not. A card that states nothing is never a fault there.

So: prefer `AT_WILL` on a trait when the card prints it or prints nothing —
it cannot be wrong, where `ENCOUNTER` becomes wrong the day the row grows a
trigger — but do not go changing existing rows over it, and do not call it
the convention.

**A marker names one gap.** A symbol doing duty for two different needs
cannot go red or green correctly for either: `c.ability_for(ref)` served
three, so twelve rows reported ready when a third of it landed. If two rows
wait on different things, they want different symbols.

1. **`docs/symbols/<category>.md`** — if you know what *kind* of symbol you
   want. Eleven files, generated from `Cast` and `query.py` and gated by
   `check.py`, so neither a verb nor a reader can be missing from them. Each
   `Cast` page ends with the near-misses that live in another file, because
   the category is not always where you would look: combat advantage is in
   `modifiers.md`, not `conditions.md`.
2. **`docs/symbols/reading.md` if the thing you want *asks* rather than
   does.** It is the only page not generated from `Cast`: `query.py`'s 75
   readers, which are the other half of what a row calls and were in no
   document at all until #648. **Three families in one session were marked
   as engine gaps when the reader already existed** — `f1296` said "nothing
   asks what cover a creature has" and `query.cover_between` had always been
   that, and `query.since_turn_began` was filed as a gap while 21 content
   helpers already wrapped it. If your clause reads the board rather than
   changing it, open this page before `--find`.
3. **`uv run scripts/vocab.py --find <word> <word>`** — if you do not.
   Searches what a symbol *says it does*. **Separate words, not a quoted
   phrase**: `--find ignore resistance` finds 36 places and
   `--find "ignore resistance"` finds none, because the arguments are ANDed
   and no docstring holds that literal string. Four verbs that exist were
   marked missing in one session over exactly this.
4. **`uv run scripts/vocab.py --brief`** — for the signature of something
   you have now found.
4. **`uv run scripts/blocked.py --group`** — to reuse the symbol other rows
   are already waiting on, rather than minting a synonym.

## A row's own store must live on the world

**Never `id(c.world)` as a dictionary key.** Ten rows in this tree kept a
"once per fight" latch in a module-level dict keyed on it — "keyed on the
world so a second encounter arms its own watch", which is what each author
meant and the opposite of what the code did. CPython hands a collected
object's address to the next allocation, and none of the ten ever removed an
entry, so a latch outlived its board and the next `World` at that address
read it as its own.

Measured on one `audit.audit` call: **48 boards, 45 distinct `id(world)`
values, 3 of them landing on an id already in the store.** The visible cost
was an audit verdict that moved on every call in one process — `fired` 24,
13, 23, 10, 1 — because a stale latch suppressed a row's arming and left an
unspent shroud lying about for the next row to find. #907.

So use the verb, which stores on the `World` and therefore cannot go stale:

## Write refs, never names

You *are* shown names, since **2026-10-12**: every spec ends with a
**glossary** listing each ref the card mentions beside its printed name, with
your row's own ref marked. Camille's call, because the old arrangement left a
row unable to tell when a clause meant **itself** — six monster rows sat
blocked asking for a facility to address another creature's aura when all six
meant their own.

So: **read the glossary to orient, copy from the body.** The body is still
all refs, which is what makes it safe to paste from. `leaks.py --cited` is in
`check.py` and fails if a file prints the name of a ref it cites; it will
name your file. Its first run found 20 real leaks the older tree-wide check
had called clean for its whole life — two of them in docstrings that *said*
they were writing around the name while printing it.

Searching the web for **a mechanic you do not understand is encouraged**.
Searching for a name is not. Reading `game.db` for **numbers** is fine;
reading it for names is not.

## By subdirectory

**Credit is `c.credit`, and this paragraph used to tell you to ignore it.**
It said *"credit is not the question either"*, which was true before the
mechanism existed and is now the most misleading sentence a migrator could
read. The shape:

**Two different things were wearing the word "credit"** and that is how the
old sentence came to be wrong rather than merely stale. The true half: the
feat *row* is not fired, because it carries `implemented_in=` and
`audit.py` buckets that separately. The false half: that this means nothing
has to say who a laid effect is for. It does, and `c.credit` is how.

**And `label=` is still not it.** `c.bonus`, `c.penalty`, `c.flat` and
`c.damage` take no `label=` at all, so the old instruction raised a
`TypeError` — and of the verbs such a clause needs, the two that *do* take
one put it on the `Mod`, for the non-stacking rule, not on the effect
`audit._claimed` reads. So a label could not be made to mean credit without
breaking what it already means. A block is one door all 148 effect verbs
reach; a keyword would have needed adding to six. It is a **stack**, so an
inner block gives the outer one back rather than clearing it.

See `docs/AUTHORING.md` for the one case where a label does still matter —
two *penalties* in one body, which collapse without one.

Said at this length because the 2026-11-03 wave recorded that *"the recipe
I handed out was wrong"* — it used `c.feat` where `c.declare` was required
— and `c.credit` appeared in **neither** this file nor
`docs/AUTHORING.md`, so the next wave would have inherited the same gap.

Three reasons, and the second is a rule the engine could otherwise break:

* **Nothing has to be pre-wired.** The rider shape only reached a power
  written to *ask*, and almost none were — 36 registrations against 12 read
  sites. `p1489` hard-coded `c.shift(1)` instead of `c.squares_for` and
  blocked three feats on a verb that already existed.
* **One feat per bracketed category applies to one use of a power.**
  `if c.feat(A): … elif c.feat(B): …` makes two impossible; two riders make
  it inevitable, and nothing gated it.

  **The category is in brackets after the printed name** —
  `[Arena Fighting]`, `[Lesser Style]`, `[Greater Style]`, or nothing.
  Camille's rule: one Arena Fighting, one Lesser Style, any number of
  unbracketed. So a body carries **one chain per category**, independent of
  each other, and an unbracketed feat is a plain `if` in neither. Off the
  compendium's `Associated Powers` lines: Arena Fighting 26 rows / 110
  edges, Lesser Style 17 / 51, Greater Style 57 / 140.

  **Never group by the last word of the printed name.** Arena Fighting and
  unbracketed feats are both printed "… Style", and that reading got four
  of the first five migrated rows wrong. The category **is** in `game.db`
  as `feat.category` since #557, and `scripts/spec.py` prints it in your
  brief.

**Moving a clause into a body changes what `chargen` reads about that
body**, and both readers are source-level. This is the cost that is easiest
to miss, because nothing about it looks like a feat problem:

The first is loud and the second is silent, which is why the second is worth
a line here. A clause landing in a damage-only body therefore **owes a
replay re-record** — a baseline write, so it belongs to whoever owns the
gate, not to an authoring agent. The 2026-11-03 wave skipped five otherwise
ready clauses for exactly this and said so on each.

The silent half has a worked case. `drivers.draw_cache_key` holds a fixed
example pair — a class and a ref whose build differs between the scored and
unscored draws — and migrating a clause into that ref's body made the two
draws agree, so the rule's premise failed and its five remaining assertions
went vacuous while still printing `ok`. Nothing about the red named a feat.

**The reader *had* worse faults than that and they are fixed, which is the
opposite of what this paragraph used to say.** It read: *"measured on #1093:
it splits on the substring `"c."` over the whole source including the
docstring, so the word 'etc.' in a docstring flips the verdict, and 460 of
23,068 bodies are classified wrongly today."* All of that was true when
`#1093` was filed and none of it is true now — `#1093` is what fixed it.
`_does_more_than_damage` walks an `ast`, and its own docstring says why that
kills all three bugs at once: *"a docstring is a `Constant` and not an
`Attribute`, every `c.<name>` is found wherever it sits, and line breaks do
not survive a parse."*

So **prose does not decide the draw**, and the two older faults are gone with
it: `split("c.", 1)` taking only the first verb on a line, and a call split
across lines never matching.

Said at this length because the stale version cost real time on 2026-11-20. A
batch had written `c.slide`, `c.within` and `c.me` into several docstrings,
a class feature went silent in the next wide sweep, and this paragraph made
"my comments moved the chargen draw" the leading hypothesis. It was refuted
by reading the function. The real cause was a row whose own first line
returns unless the draw picked its fork — `cf:warlord-marshal-f3`, measured
alternating across five consecutive sweeps.

The lesson the paragraph above still gets right: do not trust a comment about
what these readers skip. It now applies to this file as well as to `p1758`.

**The exception is a feat naming a class of powers** — "any implement
attack". There is no finite list of bodies to edit, so those keep
`c.pre_empt` / `c.instead_of`.

**And the second exception is a limit that spans the powers it names.**
"Once per encounter, when you use a power associated with this feat and
hit ..." is **one** hold across every power on the Associated Powers line —
`f3230` names four. Migrating such a clause into the bodies gives each body
its own hold, so the character gets the benefit once per *power* where the
card gives it once per encounter: strictly stronger than print, and nothing
reports it, because both halves are individually correct.

`c.once_per_board` cannot rescue it either — it keys on `(self.ref, *key)`,
the **calling row's** own ref, so four bodies are four keys by construction.

So these keep a trait-level watch, which is what `f3230` already does and
why it is right: `_on_hit_with(c, _F3230, opening, once=True)` is one
`c.watch(Hit, ..., once=True)` matching `ev.power in refs`, and `once=` on a
watch reads the log to see whether the handler *did* anything — so a hit
with the wrong power does not spend the hold. All four of `f3230`'s powers
and the feat itself fire today.

## Chargen has moved out

It used to live here as `chargen.py`. It is now
`src/combat_engine/chargen/`, its own package, because it is its own
component and six files *here* import it — which is the inversion that
argued for the move: content should be the thing chargen deals, not the
other way round.

What that means for you: `from combat_engine.chargen import LIGHT` rather
than `from combat_engine.content.chargen import LIGHT`. Six files in this
tree do that, all for a constant.

## Checking

Your own refs, by name:

One second, and it localises the blame to the author rather than the
reader. Observed in a five-agent wave: one transiently-written prose
marker --

```
i3525x1: todo='p13853:dice_for' is prose
```

-- and four agents' probes died for several minutes, each reading a tree
it had not touched and could not fix.

**The discipline that would have avoided it entirely** is to make the
write the *last* step after the decision is made, rather than an
edit-then-think loop. A half-written row is not private: it is the
shared state every other agent imports. That gate is **supposed** to
raise -- a symbol nobody waits for is a marker nobody honours -- and the
cost is the blast radius rather than the check.

**Above three agents, take a worktree each.** The discipline above makes a
small wave survivable; it does not make the shared import graph private.
Camille's call on `#1223`, asked whether a worktree per agent was worth it:

* a wave of **two or three** shares the tree, as today, with the
  import-your-own-file check above;
* **above that, one worktree each** -- and **its own `.venv`**, never the
  main checkout's;
* and whoever starts the wave checks the box is otherwise idle first,
  because the caveat is about the machine and not the count. Measured
  during that session: a single `drivers` suite ran **1h26m instead of
  ~25 minutes** with a game and a browser on the box, load average 5.5 of
  10 cores. Swap is the harder limit than CPU.

**Do not set one up by hand.** `uv run scripts/worktree.py --add <name>`
does it, and the reason it exists rather than four lines of instructions
here is that **two of the four worktrees on this machine were already
wrong** when it was written -- set up by hand, months apart, by someone
who knew the rules. The traps:

* sharing `.venv` re-points the shared editable install at the branch, so
  the **main** checkout starts importing branch code (`#1207`);
* an own `.venv` moves `db.ROOT` to the worktree, which has no
  `localization/` -- git-ignored, so a fresh worktree never does. An own
  venv is **necessary and not sufficient**: it fixes the import and breaks
  the vocabulary, and a live worktree on this machine spent three weeks
  with a leak gate that checked nothing;
* installing `-e .` from the main checkout while pointing `--python` at
  the worktree's venv installs the **main** tree into it, and it looks
  exactly like success.

`uv run scripts/worktree.py --check` audits every worktree git knows
about, including ones made before the script existed, and that is how
those two were found.

**And content is the one component this applies to, which is the point.**
The root file's *"Who runs the gates"* draws the general line: work is
delegable when it can be verified **without the shared suite**, and rows are
the case that can — they partition by file and check with `lint.py <file>`
and `audit.py <refs>`. Engine, ETL and instrument work verifies globally, so
it is batched behind one gate rather than handed out. Rebuild, wide sweep,
map record, baseline writes, merge and push have a single owner there, never
an agent.

`lint.py` takes paths for exactly that reason, and **it did not until #388**:
this file said "only its own file" and named a command that walked all 776 of
them, so the one tool the rule offered did the one thing the rule forbids. Four
waves in a single round each had to pick their own faults out of a tree-wide
report. With no argument it still lints everything, which is what `check.py`
wants.

Running it tree-wide while other agents are writing is its own trap: the walk
sees whatever half-finished state they are in. One wave reported a tree-wide
blocker that the owning agent had already fixed by the time anyone looked.
