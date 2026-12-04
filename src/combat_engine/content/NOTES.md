# Content — notes

Why each rule in `CLAUDE.md` is a rule, and what it cost to learn.

**`CLAUDE.md` beside this file is what must be obeyed.** Read this when a
rule there looks wrong, arbitrary, or more cautious than it needs to be —
not before. Nothing here is operative on its own.

This is the file as it stood at `357f721e`, verbatim and complete, before
`#1748` distilled the rules out of it. It holds both the rules and the
reasoning, so nothing was lost in the split; the rules are maintained in
`CLAUDE.md` and **the numbers here are true as of the day each was measured
and are not maintained**.

---

# Content

677 modules of hand-written rows: what each power, monster ability, item
block, feat, class feature and racial power actually *does*. Written in the
engine's DSL; read numbers from `data/game.db`; never generated.

Global rules are in the root `CLAUDE.md`. **`docs/AUTHORING.md` is the
long-form reference and must be read before writing rows** — the `Cast`
surface, and a list of the things that are *silently false* and have each
cost somebody an hour. This file is the rules; that one is the why.

## The shape of a row

A decorated function. **The decorator header is data** — read by the UI and
the AI policy without running anything — and **the body is code** against a
`Cast` called `c`.

* The body runs **once per target**. `c.first` guards a once-per-power line.
* Almost every `Cast` method defaults to `c.target`, not `c.me`. If the
  sentence is about the character, pass `on=c.me`. This is the commonest
  single mistake here.

  **In a `target=NO_TARGET` row it is not a risk, it is a certainty**, and
  `lint.py` fails you for it now. There is no target, so a bare call acts
  on nobody: `c.bloodied()` is False in every fight, `c.held()` is an
  empty list. 20 rows were written that way and **all 20 audited green**,
  because each had a second clause — a heal, a shift, a summon — that did
  fire. The row fires, does something, and reports finished. #564 is the
  harder half: in a row that *has* a target the same call is usually
  right, and only the card can say.

  **Naming the attacker does not name the victim.** `c.basic(who=other)`
  says who swings; `on=` is who gets hit, and it defaults the same way.
  Ten rows lent a swing with no `on=`, and `c.basic` returns False before
  it rolls — so "an ally can make a basic attack" never happened once.
  `_foe_beside(c, who)` in `monsters/level_01/skirmishers_sa.py` is the
  helper: adjacency to the **attacker**, since adjacency to the caster is
  the wrong question when somebody else is swinging.
* A declared trigger must be `on=Trigger(event, predicate, text)`.
  `trigger="..."` **alone is prose the engine never reads** — the row will
  never fire.
* A row holds either a printed trigger **or** standing modifiers, not both:
  declared `on=`, the body runs only when the trigger fires, so modifiers
  laid there are never laid.

## Markers — six, and three of them take words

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

  So it is **not** the marker for "one clause of a working row is declined".
  That case has its own marker now, below.
* `declined_clause=(symbols,)` — **one clause of a working row is a scope
  decision.** A subset of the row's `todo=`/`dropped=`, so the row still
  says the clause is missing and this says nobody is coming back for it.
  Requires a docstring giving whose call it was **and a date**, refused at
  import without one.

  `declined=` cannot say this: it refuses the whole row, and these rows
  play. Camille, asked directly on `#1242`, 2026-11-11:

  > *"Let's not build an encumbrance system. And yeah, build a marker that
  > indicates this."*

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

  > *"defective entries should be dropped from the game… I mean that the
  > ENTIRE compendium entry should be dropped if any part of it is
  > defective."*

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

  **You do not decide this yourself.** An authoring agent cannot read the
  compendium. Refer the garbled line up to the main session, which can, and
  which answers with what the page says or tells you to flag it. See
  `docs/AUTHORING.md`, "When you cannot *read* the card". #360.

Plus `out_of_combat=True` for a row that is complete and inert in a fight.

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

**Symbols only, never prose** — a sentence is refused at import. Reuse a
symbol already in the tree so the groups mean something:
`uv run scripts/blocked.py --group`.

**A marker names one gap.** A symbol doing duty for two different needs
cannot go red or green correctly for either: `c.ability_for(ref)` served
three, so twelve rows reported ready when a third of it landed. If two rows
wait on different things, they want different symbols.

**Check the verb does not already exist before marking.** Most gaps filed
here have turned out to exist under another name, and this line used to say
`grep -n "def verb" ../engine/cast.py` — which asks you to guess the name,
which is the thing you do not know. **In this order:**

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

`grep` over `cast.py` is the last resort, not the first: 397 members across
12,017 lines, with `as_basic`/`no_basic`/`counts_as` and
`instead_of`/`instead_of_now`/`pre_empt` sitting next to each other.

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

| the question | the verb |
|---|---|
| once on this board, ever | `c.once_per_board(c.me)` |
| once this round, or this turn | `c.latch` / `c.latched` |
| once per *use*, across its targets | `c.first` |

A **balanced** re-entrancy guard — added and `discard`ed in a `finally`, as
`engine/falling.py` and `monsters/level_13/misc_sa.py` do — is sound on
`id(world)` and is deliberately left alone: its entry exists only while that
world is live, and a live object's address is not reused.
`drivers.board_latch` is the gate.

## Write refs, never names

**Nothing you write may contain a printed name** — not a docstring, not a
comment, not a variable, not a section header, not a string. Two theme files
leaked a feat's name through a comment that merely *described* a power,
inferred from its keywords.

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

**`monsters/`** — numbers load from the database and are never hand-written.
A stat block prints a finished total, so `Attack(vs=AC, printed=6)` says what
the page says and the engine takes the level back out according to
`world.scaling`. Damage goes in the header as data so MM3 rescaling works.

**`items/`** — an item is a base item with properties laid on top. **The unit
of work is a block** (`i601p1`, `i601x1`), not an item. An item Power is an
ordinary `@power` with `cls="item"`; an always-on Property is `action=NONE`.
Crit riders and enhancement are columns, not body code. `Level 11:` / `21:`
lines are out of scope and must not be marked `todo`.

**`feats/`** — a feat is usually a trait. `kind=` is the word the card prints
before "bonus" and nothing else. A prerequisite is a **column** enforced by
`chargen.meets`, never `Power.requires`. A power-granting feat is a pair
(`f959` / `f960b`) — the `b` suffix is the convention for a second card with
no ref of its own.

**A feat that names one power writes its clause into that power**, gated on
`c.feat("<the feat>")`. The feat row stays declared as a pointer. #550, and
the tree still holds the old rider shape in places. `p704` is the worked
example.

**Credit is `c.credit`, and this paragraph used to tell you to ignore it.**
It said *"credit is not the question either"*, which was true before the
mechanism existed and is now the most misleading sentence a migrator could
read. The shape:

```python
if c.feat("f974"):
    with c.credit("f974"):
        c.penalty(AC, 2, on=victim, until=When.EONT)
```

Everything laid inside the block is that feat's doing rather than the
power's. Without it the effect is the *power's*, so its label and its `by`
both say the power and the feat reports SILENT while working perfectly.
Camille's call on `#550`.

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

  **`c.declare(category, *feats)` picks the one, and it goes before
  `c.strike()`** — the card says "declare which of each type you are using
  before making the attack", so the choice cannot depend on the roll. A
  branch then reads `if arena == "f974":`, never `c.feat("f974")`:
  `c.feat` says only that it is held, and a chain of those *falls
  through*, paying a second feat's clause when the first one's condition
  missed. #554.
* One mechanism rather than two, and the `if` was already the common one.

**Moving a clause into a body changes what `chargen` reads about that
body**, and both readers are source-level. This is the cost that is easiest
to miss, because nothing about it looks like a feat problem:

| reader | what it decides | how it fails |
|---|---|---|
| `_does_more_than_damage` | the `has_a_rider` draw term | flips a damage-only body to a rider row, so the draw moves and **every replay fixture diverges** |
| `_leans_on` | a build's score | moves which build a class takes, which `replay` may not see at all |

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

And **do not trust a comment about what these readers skip.** `p1758`'s said
`_does_more_than_damage` "skips clauses gated on `c.feat`"; it does not, and
it is backwards — a `c.feat` gate pushes a body *into* the rider bucket.
#1092.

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

**The tell is in the printed sentence**: a clause that says "once per
encounter" *and* names several powers has one limit between them, and a
limit is not divisible the way an effect is. #924 is where this was worked
out, after a note in `p997` had claimed the opposite twice.

**`races/`** — `cls` holds a **race ref** (`r33`), not a class, for the same
reason a theme row holds `x7_642`: a printed name in that column is a leak.
A racial trait says its race in its own ref (`rt:r33-...`).

**`features/`** — class features, which no spec file lists. Distinct from
feats.

## Chargen has moved out

It used to live here as `chargen.py`. It is now
`src/combat_engine/chargen/`, its own package, because it is its own
component and six files *here* import it — which is the inversion that
argued for the move: content should be the thing chargen deals, not the
other way round.

What that means for you: `from combat_engine.chargen import LIGHT` rather
than `from combat_engine.content.chargen import LIGHT`. Six files in this
tree do that, all for a constant.

A prerequisite is still enforced by `chargen.meets` and is still not yours
to write — see above.

## Checking

Your own refs, by name:

```
uv run scripts/lint.py <your file>
uv run scripts/audit.py <your refs>
uv run scripts/show.py <ref>       printed text beside emitted events
```

Not `--monsters`, not `--class`, not `check.py`.

**Import your own file first, and write the row only once you have
decided.** `#1223`. Agents partition by **file** and share an **import
graph**: `content.load()` walks every package, so a row that is
syntactically valid and semantically invalid -- a prose marker is the
measured case -- raises at *import* and takes down every other agent's
probes along with your own.

```
uv run python -c "import combat_engine.content.items.implement_b"
```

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

> *"3 is fine as long as we're conscious of machine limitations."*

So the threshold is a number *and* a condition, and the condition is the
operative half:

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

**Who you are changes two rules.** A parallel content agent lints **only its
own file** — a tree-wide `ruff --fix` has destroyed another agent's work —
and never touches git. The main session lints the tree and commits.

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

`audit` reporting `ok` is weaker than it looks for a row hanging clauses on
a `Hit`: it once credited the harness's own provocation to the row. Fixed,
but if a row's verdict matters, prove it with a positive **and** a negative
control.
