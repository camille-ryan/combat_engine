# You are writing 4e-alike content as Python

Repo: `/Users/camille/proj/combat_engine`. Run everything with `uv run`.

## Who this is for

**A content author**, usually one of several working at the same time. That
changes two rules, and they are the two this page and `FEAT_BRIEF.md` used to
disagree about:

* **Lint only your own file** -- `uv run ruff check --fix <your file>`, then
  `uv run scripts/lint.py` to check the tree's structure without rewriting
  it. A tree-wide `ruff --fix` has destroyed another agent's work.
* **Do not touch git.** Not `add`, not `commit`, not `stash`. The session
  that dispatched you commits.

The main session does the opposite of both -- it lints the tree and it
commits. `CONTRIBUTING.md` describes that side; this page describes yours.

## The one rule that is not negotiable

**You write refs, never names.** Every row you write is identified by an id —
`p1004`, `m237a2` — and the body of every spec you get is mechanics only,
with each reference as a ref and the flavour text stripped out.

So: **do not** grep `game.db` for names, **do not** open the localisation
file, **do not** put a guessed name in a comment or a docstring or a
variable. If a spec says `m237` you write `m237`. This is the whole legal
basis of the project — a game system cannot be trademarked but the prose it
is printed in can.

### The glossary at the end of your spec

Since **2026-10-12** a spec ends with a glossary: every ref the card
mentions, beside its printed name, with **your row's own ref marked**. This
passage used to say you would never be told what anything is called; that was
Camille's instruction until the cost showed up, which is that **a row could
not tell when a clause meant itself.** "The zone lasts until the end of
m6233's next turn" reads the same whether `m6233` is the creature you are
writing or a different one, and authors guessed. Six rows sat blocked asking
for a facility to address another creature's aura when every one of them
meant its own.

The glossary is there for that one question — *which of these refs is me* —
and for nothing else. The rules text above it is still refs, so **copy from
the body, not from the glossary.**

`leaks.py --cited` fails the build if a file prints the name of a ref it
cites, and it is in `check.py`, so writing a glossary name into your row
turns the suite red and names your file. Its first run found 20 real leaks
that the older tree-wide check had reported clean for its whole life.

**Searching the web for a *mechanic* you do not understand is encouraged.
Searching for a *name* is forbidden.** Those are different questions and only
the second one is a leak: "how does a close burst measure from a Large
creature" is a rule, and rules are not protectable. This passage used to say
"do not search the web" flatly, which contradicted `FEAT_BRIEF.md` telling
authors to look a rule up — and since that file sends you here first, the
flat version was the one being overridden anyway.

You may read `game.db` for **numbers** (defences, hp, speed) if you need to,
though you almost never will: a monster's numbers load automatically.

## What you write

A row is a decorated function. The decorator header is **data** — the UI and
the AI policy read it without running anything. The body is plain Python
against a `Cast` context called `c`.

```python
@power(
    "p1004",                      # the id from the spec, nothing else
    level=1,
    cls="fighter",                # omit for monsters
    usage=ENCOUNTER,              # AT_WILL | ENCOUNTER | DAILY
    action=STANDARD,              # STANDARD | MOVE | MINOR | FREE | INTERRUPT | REACTION | OPPORTUNITY
    reach=Melee(1),               # Melee(n) | Ranged(n) | CloseBurst(n) | CloseBlast(n) | AreaBurst(n, within) | MeleeOrRanged(m, r) | PERSONAL
    target=ONE_CREATURE,
    keywords=[Keyword.MARTIAL, Keyword.WEAPON],
    attack=Attack(STR, vs=AC),    # for monsters: Attack(vs=AC, printed=6)
    damage=Damage("1d8", 3),      # monsters only -- see below
)
def p1004(c: Cast) -> None:
    """One or two lines on what it does and any judgement you had to make."""
    if c.strike():
        c.damage(c.w(), c.str_mod)
        c.prone()
```

**The body is called once per target.** `c.target` is the current one. Use
`c.first` to guard a line that should happen once for the whole power rather
than once per target.

Everything defaults to `c.target`; pass `on=` to aim somewhere else.

### A printed Trigger line must be declared, not just quoted

Many utility powers are immediate actions: "Trigger: An enemy attacks you
and has combat advantage against you." **`trigger="..."` alone is prose the
engine never reads** -- a row with only that can never fire. Declare it:

```python
@power(
    "p1122", ..., action=ActionType.IMMEDIATE_INTERRUPT,
    trigger="an enemy attacks you and has combat advantage against you",
    on=Trigger(AttackDeclared, targets_me, "an enemy attacks you"),
)
```

`on=Trigger(event, predicate, text)`. Ready-made predicates, all importable
from `combat_engine.engine`: `targets_me`, `by_me`, `about_me`, `not_me`,
`leaves_me_out`, `ally_within(n)`, `enemy_within(n)`,
`enemy_target_within(n)`, `by_melee`, `by_ranged`, `cursed_by_me`, and
`both(...)` to combine them. Events are in `engine/events.py`.

Inside the body, `c.trigger` is the event being answered and `c.cancel()`
stops it.

**Only an immediate interrupt may cancel an *attack*, and that is enforced.**
`c.cancel()` returns False if the row's declared action is anything else and
the event is `AttackDeclared`, `AttackRolled`, `Hit` or `Miss`. Everything
else a `Decision` carries -- forced movement, a move, the damage roll -- any
window may refuse, because the cards say so: "you ignore the triggering forced
movement" is a reaction and "you take half damage from the triggering attack"
is a free action. Measured over the tree: 13 of 13 rows refusing an attack
were already interrupts, so this breaks nothing and catches the next one. #444.

**"Reduced to 0 hit points: the triggering attack misses" does not go on
`Dropped`.** That event is an announcement -- the hit points are already gone
-- so `c.cancel()` answers False and the row does nothing, quietly. Declare on
**`DamageRolled`**, which is a `Decision`, carries the amount, and fires while
the hit points are still there, so "would be reduced to 0" is a predicate on
the number. Worked example: `i652p1` in `content/items/waist.py`. #445.

If no predicate expresses the printed sentence, **say so in your report**
rather than approximating it. Thirteen rows were once declared with prose
triggers nothing read, and they looked finished.

### Things that cost other people time

Every one of these is a real hour somebody lost. They are all the same
shape: **a thing that is silently false**, which looks exactly like a rule
that never applies.

* **`about_me` reads `ev.actor` and only `ev.actor`.** Events that name
  their subject `target` -- `ConditionApplied` is the common one -- are
  false under it forever. Use `targets_me` there. `lint.py` now catches this
  statically, so a bad one fails the run rather than shipping.

  **The four attack events are the exception worth memorising**: `AttackDeclared`,
  `AttackRolled`, `Hit` and `Miss` carry `attacker` and `target` and **no
  `actor`**, where `Bloodied` and `Dropped` carry `actor`. Three rows in one wave
  had it backwards. `not_me` and `by_me` cope -- both fall back to `attacker` --
  but `about_me` does not.

  And `lint.py` only caught this for a *bare* predicate until today: `both(...)`
  and `either(...)` return a closure, so **505 triggers were being skipped**. They
  declare their parts now and the walk unwraps them.
* **`query.scenery(..., within=N)` with no `of` returns nothing, silently.** The
  guard is `if within and (of is None or distance_between(...) > within)`, so an
  absent origin skips every candidate rather than defaulting to one. The
  module-level function exists precisely for a `requires=` gate, which is handed
  `(world, eid)` and no `Cast` -- so that is exactly where the parameter is easiest
  to forget. Pass `of=eid`.

  `c.scenery` is **not** affected: it fills `of=self.me` before calling through. A
  wave reported the bug against the `Cast` method and "fixed" two rows by passing
  `of=c.me` explicitly, which changed nothing -- the rows were silent because the
  audit board carries only `fire` and `object` scenery and they want a tree. Worth
  the distinction: the trap is real, and it is one function over from where it was
  reported.
* **`c.basic(who=X)` names the *attacker*, and the victim still defaults to
  `c.target`.** The two parameters are easy to conflate: `who` is who swings, `on`
  is who gets hit, and `_who(None)` returns `self.target`. So on a row whose header
  is `EACH_ALLY`, granting a basic attack without `on=` aims it at **the ally being
  iterated** -- friendly fire that looks like a grant -- and on a `NO_TARGET` row
  `c.target` is None and the attack simply does not happen. Four rows in one wave
  had it, found by the agent driving them rather than by any instrument. Pass `on=`
  explicitly whenever the row's own target is not the thing you mean to hit.
* **`Trigger()` takes no `once=`.** Its parameters are `event`, `when`, `text`,
  `window`, and passing anything else raises at **import**, which at least fails
  loudly. A printed "the first time X happens" on an at-will row needs a guard in
  the body -- a one-shot flag the watch closes over.
* **The condition shortcuts take no `escalate=`.** `c.weakened(...)`,
  `c.dazed(...)` and their siblings are convenience wrappers; only the generic
  `c.condition(Condition.X, ..., escalate=fn)` carries the "first failed save
  makes it worse" callback. Passing it to a shortcut raises when the row **runs**,
  not when it imports, so the audit is what finds it rather than the import.
* **Rewriting `eff.conditions` only works before the effect hands them
  over.** The field is public and mutable and reads like the obvious way to
  say "dazed instead of stunned", but `Effects.apply` reads it exactly once —
  to count each condition into the `Conditions` component — and `Effects.end`
  reads it again to count them back out. **Nothing re-reads it in between.**
  So a rewrite after the fact does three wrong things at once: the milder
  condition never lands, the original stays counted, and when the hold ends
  the original is never counted out either. Driven on a board: `stunned=1,
  dazed=0` on a row whose card says dazed instead.

  The timing is the whole distinction, and both halves of it are in the tree:

  * `p4913` declares on **`EffectApplied`**, which is emitted a few lines
    *before* the handover, and rewrites the tuple. That is correct, and it is
    why the row keeps the printed duration — "you are dazed instead" is the
    same effect wearing a lighter condition.
  * `m5997a2` answered **`ConditionApplied`**, which is emitted from *inside*
    the handover, so it was always too late. It goes through `c.cure` and
    `c.dazed` now. An `escalate=` callback is later still: it runs on a failed
    save, so the rewrite is never the lever there.

  Where a row genuinely must edit a live effect's conditions, the component
  has to move too — `level_03/controllers_sa.py` and `level_12/brutes.py` both
  hold a helper that does it, and `durations.remove` is the engine's own
  version: mutate the tuple, `conds.add`/`conds.remove`, emit the event, and
  end the effect if nothing is left on it.
* **`kind=` is the word the card prints before "bonus", and nothing else.**
  Not a default, not a guess, and **not "power" because most bonuses are**.
  A card that says "+2 bonus to AC" means untyped, and writing `kind="power"`
  there makes two bonuses fail to stack where the card stacks them. This is
  the single most repeated mistake of the monster sweep -- three rows a round,
  every round -- and `bonuses.py` catches every one, so it costs a correction
  rather than a bug. Where a card prints two numbers in two sentences, the type
  word belongs to the sentence it is in: "+1 **power** bonus to the attack
  roll, and 2 extra damage" is one typed call and one untyped one.
* **Do not return when the chooser aims you at the wrong creature -- redirect.**
  `Target` filters on side, count and size and **not** on what a creature is
  suffering, so a row whose printed line says "targets a prone creature" gets
  handed whoever is nearest. Returning throws the row away while somebody else
  in reach qualifies. `_restricted_to(c, reach, test)` is the settled answer
  across 112 rows, and `Target.kind` is the marker. Seven rows in two rounds
  returned instead, and each read as a row that does nothing.
* **Do not snapshot a window the card leaves open.** "+1 to its next attack
  against an enemy that hit it since its last turn" must ask *inside the gate*,
  when the swing happens -- not take the set when the action is spent. Taken
  early it is already stale if anybody hits in between, and returning on an
  empty set means the row does nothing at all when used *before* being hit,
  which is when a monster usually spends a minor action. `m915a4` is the shape.
* **An empty body is `todo=`, never `dropped=`.** The markers draw one
  distinction and that is it: `dropped=` means the row **plays** with one clause
  missing, `todo=` means nothing works and the row is refused in play. It is not
  cosmetic -- `audit.py` fires a `dropped=` row and counts it inside the headline
  `ok`, so seven rows were reported working while being empty. `lint.py` refuses
  the pair now.
* **Explaining a name is still writing it down.** Where you decline to use a
  printed word, name the **ref** and not the word. One file's module docstring
  quoted the two words it had carefully kept out of its rows, to say why -- and
  one of them was part of two creatures' names, so `leaks.py` reported the
  docstring. The rule lists the case: *not a comment, a docstring, a variable, a
  column.*
* **A gate on a key the context does not carry is false, not an error.**
  So the two lists below are load-bearing, and this passage was wrong
  about them for two sessions -- it said the damage side had no `ranged`
  and no `advantage`, and three separate rows dropped a clause on the
  strength of it. Read them from `resolve.py`, not from here, if you are
  about to mark a row.

  The **damage** context (`resolve.deal_damage`), all thirteen: `target`,
  `source`, `from_attack`, `power`, `opportunity`, `charge`,
  `granted_by`, `granted_via`, `dtype`, `crit`, `advantage`, `ranged`,
  `dtypes`.

  The **attack** context (`resolve.attack`) has all of those but the
  damage-only three, plus `attacker`, `action_point` and `branch`.

  **And one reader is narrower than either.** The gate on
  `c.resist(when=)` is built separately and carries six keys —
  `source`, `power`, `dtype`, `dtypes`, `opportunity`, `charge` — so a
  resist gated on `ranged`, `target`, `crit`, `advantage`, `from_attack`,
  `granted_by` or `granted_via` is simply False. `c.resist`'s own
  docstring offers "only when the damage is from ranged or area attacks"
  as the example, and that is one of the seven it cannot ask. #380.

  Two that still catch people. **`source`, not `attacker`, is who dealt
  it** — damage comes from ongoing ticks and zone burn as well as swings,
  and `from_attack` is how a gate tells those apart. (This page said for
  a while that the damage side had no equivalent at all; it has had one
  since #302.) And `power` on the damage side is
  the `detail` of whatever rolled the blow -- which is the *row's* ref,
  so a striker's extra damage arrives under `cf:rogue-scoundrel-f4` and
  not under the attack that carried it. That is a feature: it is how a
  rider knows which feature paid.
* **Defaults differ, and the split is about whose thing it is.**

  **Yours, so they default to the caster:** `c.resist`, `c.stance`,
  `c.mode`, `c.watch`, `c.immovable`, `c.spend_surge`, `c.grant_row`,
  `c.ignores_difficult`, `c.speed_of`, `c.surge_value`,
  `c.see_invisible`, `c.ignore_cover`, `c.shift_as`.

  **Theirs, so they follow `c.target`:** `c.may` (a heal asks whose surge
  is being spent), `c.save` ("*the target* makes a saving throw"),
  `c.bonus`, `c.penalty`, `c.forbid`, `c.condition`, `c.cure`, `c.immune`,
  `c.no_cover`, `c.grant_action`, `c.initiative`, `c.size_of`,
  `c.bloodied`, `c.height`, `c.fall`.

  **`c.size_of` is the one to watch in that list**, because it does not fail
  when there is no target: it falls through to `Size.MEDIUM`. On a
  `NO_TARGET` trait that is silent and wrong — a Large creature asking its
  own size got Medium and laid a one-square trail where its footprint
  should have been four. Pass `on=c.me` whenever the sentence is about the
  creature itself.

  For the wrong side of either, name it: `on=c.me`, or `on=<who>`.

  This list is worth trusting only because it has been wrong twice. It
  described a caster default for `c.resist` and `c.save` while the code did
  neither, and a rage consequently installed itself on the creature being
  hit. If a default surprises you, check the code and fix whichever is
  wrong -- the note is not authority.
* **"Did this attack have combat advantage?" is `ev.result.advantage`**,
  read off the `Hit`. Asking `has_combat_advantage` again is too late: a
  one-shot grant has already been spent. The live `AttackResult` rides on
  the attack events as a plain attribute.
* **`query.enemies` filters out the dead**, so `ev.actor in enemies(...)`
  on a `Dropped` is false every time. Compare `team()` directly.
* **`c.suffering(label)`** matches by substring and leaves the caster out
  unless you pass `include_self=True`.
* **A row whose printed Effect *is* a charge declares `charges=True`.**
  Without it the engine measures the weapon's reach before the run and
  refuses the row whenever the target is further off than a sword -- which
  is every situation a charge is for.
* **Ongoing damage of one type does not stack — the highest applies.**
  `c.ongoing` enforces it: a weaker burn of the same type is refused and
  the standing one is returned, a stronger one supersedes it. Different
  types stack normally. A row reading "if the target is already taking
  ongoing fire damage, increase it" therefore has exactly one hold to find.
* **A monster does not spend a healing surge unless its row says so.** It
  carries one per tier so that a leader line -- "an adjacent ally can spend
  a healing surge" -- has something to spend, and takes no second wind of
  its own. `c.spend_surge` and `c.surge` are the printed line saying so.
* **Two bonuses of the same `kind` do not add — the larger wins.** That is
  the printed stacking rule, and it makes "+1, or +2 while bloodied"
  written as a +1 plus a gated +1 come to **+1 forever**, which looks
  exactly like a working aura. It has to be a +1 and a gated **+2**.
* **`c.damage` maxes its dice on a critical.** A high-crit line that adds
  an extra *rolled* die inside the crit branch gets the maximum instead of
  a roll; `c.flat(c.roll("1d8"))` is the way to add one.
* **"Extra damage" on a watched hit takes `hit=ev`**: `c.damage("1d6",
  on=ev.target, hit=ev)`, or `c.flat(5, on=ev.target, hit=ev)`. Without it the
  extra is a blow of its own, and bonuses and resistance count twice. Leave it
  off where the card deals damage of its own, or to somebody else. #2516.
* **`MoveStart` fires before the creature has moved, and that cuts both
  ways.** A reaction declared on it resolves where nothing has happened yet,
  so "an enemy shifts *to somewhere*" wants `MoveEnd`, which carries `kind_`.
  But the defender shape — "an **adjacent** enemy marked by you moves" —
  wants `MoveStart`, because by `MoveEnd` the enemy has left and
  `c.adjacent(ev.actor)` is false *precisely when the row should fire*.
  `MoveStart` carries `kind_` too, and it is the interrupt window an
  opportunity attack belongs in. Three battlemind rows were silently inert
  on `MoveEnd` before this sentence had its second half. **Ask where the
  creature has to be for the row to be true, then pick the event.**
  `Moved` now carries `kind_` as well, and it is the only one of the three
  that also carries `from_` -- so "an ally adjacent to you **before** the
  teleport" is asked there and nowhere else.
* **A `requires=` on a trait does not gate it -- it can kill it.**
  `turns.arm_traits_of` arms every `action=NONE` row **through `dsl.use`**,
  which calls `usable`, which evaluates `requires` via `can_branch`. There is
  no exemption for a no-action row. So a trait whose Requirement is false at
  the moment of arming is **refused once and never armed again for the whole
  fight** -- and a Requirement that could become true later (a rider mounting,
  a shape being taken, an ally arriving) never gets the chance.

  So: ask the Requirement **in the body**, inside the watch, where it is
  re-read every time the clause might pay. `requires_text` alone is safe and
  is what the card shows; `requires=` on a trait is only safe when the
  Requirement is a fact that cannot change during a fight.

  (An earlier version of this entry said the opposite -- that `requires=` on a
  trait is never consulted, so writing it was harmless. That was wrong in both
  halves, and the advice would have silently killed any trait gated on
  something that starts false. `audit.py` makes it hard to see: its trait
  branch counts the row as fired without calling `use`, so a trait refused by
  its own Requirement reports **SILENT rather than UNUSED**, which reads as a
  board limitation.)
* **Two of those fields are set at emission, not declared on the event**, and
  reading the dataclass will tell you they do not exist. `movement.py` does
  `moved.kind_ = kind` on every emission -- the comment there says "so
  `ev.kind_` is never missing" -- and `resolve.attack` does
  `landed.among = among or (target,)`, which is the whole target list of one
  use. Both are real and both are safe to read. Two authors in one afternoon
  checked `dataclasses.fields(...)`, found them absent, and concluded one that
  a doc was wrong and the other that a clause was unaskable; one of them marked
  a finished row as blocked. **Check the emission site, not the declaration.**
* **`PowerUsed` is announced *before* the body runs, and it is the same
  trap.** `dsl.use` calls `cast.used()` above `p.body(cast)`, so a row
  watching `PowerUsed` sees a world in which the power has not happened
  yet -- two wild-shape rows watched it and found the *previous* form
  still on. Targets are chosen before the body, so `ev.targets` is
  trustworthy there; anything the body *does* is not. If the row turns on
  the consequence rather than the declaration, watch what the body emits
  (`Hit`, `EffectApplied`, `Moved`) instead.
* **`PowerUsed.trigger` is the event the power was used in answer to**,
  and `PowerResolved` carries it too. It is `None` for an ordinary use.
  Reach for it rather than `ev.targets` whenever the row says "the
  triggering enemy" or "the triggering ally": an immediate action is
  routinely `NO_TARGET`, or declares `target=ONE_CREATURE` and then aims
  itself at a creature off its own trigger, so `ev.targets` names
  somebody it never touched. Twenty-one rows were blocked on this.
* **`Hit` does not declare `opportunity`.** `resolve.attack` sets it as a
  plain attribute afterwards, so a row must ask
  `getattr(ev, "opportunity", False)`. Same shape as `charge`, `vs`,
  `action_point`, `branch`, `granted_by`, `granted_via` and `hand` --
  every one of them a plain attribute, deliberately, so that none of them
  reaches the wire or a replay fixture. `hand` is `"main"` or `"off"` and
  is what a two-weapon rider's "when you hit with your off-hand weapon"
  reads; it was in the attack context and on nothing that announced the
  outcome.
* **`Bloodied` carries `source`**, the way `Dropped` does -- whoever
  crossed the creature's half-hit-point line, or None when nothing did.
  `by_me` reads it, so "whenever you bloody an enemy" is a declared
  trigger and no longer has to be routed off `DamageApplied` and
  re-derive the threshold by hand.
* **`DamageApplied.absorbed` is temporary hit points and nothing else.**
  Resistance is `resisted`, which is the points the target's resistance
  and immunity took off before any of it reached hit points. A row gating
  on `absorbed > 0` to mean "my resistance ate some of this" is false in
  every fight without temp hp, which is nearly all of them.
* **`c.grant_action` understands `shift`, `stand`, `escape` and
  `second_wind`, and silently eats anything else.** A word it does not
  know "is carried, costs nothing and does nothing", so a row written
  with one is finished-looking and inert -- check `actions.legal`
  against the word before you use it.

  This passage used to name only `shift` and `stand`, and offered "you
  can escape a grab as a minor action" as its example of a clause that
  must be a `dropped=`. That is now precisely the clause that works,
  and a row was left marked on the strength of the sentence. The list
  above is the one in `actions.legal`; when it grows, this grows.
* **`c.end_effect(carrying=Condition.GRABBED)` cannot find a grab.**
  `carrying=` narrows by a condition *the effect imposes*, and `c.grab` lays
  a `Relation.GRABBED_BY` and no conditions at all -- `Condition.GRABBED` is
  only mirrored into the count. So the spelling reads exactly right and
  matches nothing; driven on a board, the creature stayed grabbed.
  **`c.cure(Condition.GRABBED, on=…)` is the one that works**, because
  `Effects.cure` handles the relational conditions explicitly: its own
  docstring names marked, grabbed and dominated as held by `relations` and
  only mirrored. The same trap is waiting for any `carrying=` naming a
  relational condition.
* **`c.move_zone(zone, 0, …)` is refused, and `to=` is measured from the
  zone's corner.** A zero distance returns `False` before doing anything, so
  "the zone moves with the creature" written as a zero-step reposition never
  moves. And `to=` is taken from `min(zone.squares)` rather than the centre,
  so handing it the creature's own square slides a burst off by its own
  radius. Move by the `Moved` delta with the step distance as `squares_`.
* **A bonus's `kind` is the word the card prints in front of "bonus".**
  Not a guess, not a default, and not the class's name. Two of the same
  kind do not stack and the larger wins, so a wrong one is a number that
  is quietly too small in every fight. A plain "+1 bonus" with no type
  word is **untyped** — leave `kind=` off.

### The vocabulary, beyond the basics

Grown one method at a time, each because a row was left out of the tree
naming it. **`uv run scripts/vocab.py` is the authority** -- it is generated
from the code, so it cannot be stale; this page can be and has been. (This
line used to cite a `vocab.txt`, which has never existed.)

* **An `AttackResult` is truthy when it hit.** `__bool__` returns `self.hit`
  (`resolve.py:101`), which is why `if c.strike():` and `if c.attack(...):`
  read the way they do. Worth knowing because the signature says
  `-> AttackResult` and nothing else said this, so a correct `if c.attack(...)`
  looks like it is testing an object for existence and invites being "fixed"
  into something that reads `.hit` by hand.
* **The live result can be changed from a plain watch, not only an
  interrupt.** `AttackRolled` carries the real `AttackResult` as `ev.result`,
  and after emitting it `resolve.attack` recomputes the outcome **from that
  object** rather than from its own locals -- its comment says "From the
  **result**, not from the local `natural`/`total`". So setting
  `ev.result.natural` or `ev.result.total` inside an ordinary
  `c.watch(AttackRolled, ...)` changes whether the blow hits and whether it
  crits. `c.reroll_attack` is the packaged form of this for an interrupt; the
  lever is not limited to one.

  Verified with both controls rather than inferred -- a forced `d20=2` announces
  `Miss`, and the same roll with a plain watch setting `natural=20` announces
  `Hit` with `critical=True`. Two level-8 rows use it for a shared mount-and-rider
  miss and for a printed crit rider.
* **`c.watch` defaults to `Window.AFTER`, which is too late to change the
  attack it is watching.** `Bus.emit(announced, roll)` runs the BEFORE
  listeners, then the resolver -- where `situational_attack` sums the
  modifiers -- then the AFTER listeners. So a bonus laid from an
  `AttackDeclared` watch at the default window is **silently inert**: the row
  fires, something happens, and the swing rolls plain.

  Measured on one board and seed, a `+10` to attack and nothing else changed:

  ```
  no bonus at all       : total 36
  laid at Window.AFTER  : total 36   <- the default
  laid at Window.BEFORE : total 46
  ```

  Pass `window=Window.BEFORE` whenever the watch is meant to affect the thing
  it answers. This is the opposite end of the lever above: the *result* can be
  rewritten late, because the outcome is recomputed from it; a *modifier* has
  to be in place early, because the sum is taken once.
* **A `todo=`/`dropped=` symbol naming a header field needs the dotted form.**
  `dsl._SYMBOL` reads a bare `reach_alt` as prose and **refuses the import with a
  `ValueError`**, not a lint warning. Write `Power.reach_alt`, the way
  `Dropped.source` already does.
* **Movement as a state:** `c.moving_as("climb")` -- what a creature is
  doing *now*, held past the end of the move, where `Movement.modes` only
  ever said what it *could* do. `query.moving_as(world, eid, mode)` is the
  same question from a `requires=` gate, which gets `(world, eid)` and no
  `Cast`.
* **Charge:** an action kind, with `charge` in the attack **and** damage
  contexts and on `AttackDeclared`/`AttackRolled`/`Hit`/`Miss`.
  `by_charge` is the predicate.
* **Sustain that pays out:** `until=When.SUSTAIN` with `sustain=MINOR`
  holds an effect; `c.on_sustain(effect, fn)` is what happens each time it
  is sustained. Without the second, the payout half of the printed line
  goes nowhere.
* **Relations:** `c.master`/`c.servants`/`c.bind`, `c.rider`/`c.mount`/
  `c.ride` (a mount carries its rider), `c.guard`/`c.guarding`/
  `c.is_guarded`. The audit board sets all three, so rows reading "its
  master" fire there.
* **Bringing things into a fight:** `c.summon(ref, at=)` puts a creature on
  the board **and** in the initiative order; `c.extra_turn(at=)` gives a
  solo a second slot.
* **One row reaching another:** `c.use_power(ref, on=, spend=, again=)`
  uses a row *now*, at this row's action cost -- "as the wizard's
  p1227 power", "use p377 as an immediate reaction". It lends the row
  if the creature has not got it, and it leaves the borrowed row's last
  attack in `c.result`, so `c.landed` answers the printed "if you hit".
  `c.expend_row(ref)` is the opposite half: it spends a use and the row
  **never runs**, which is the price three dozen cards charge, and its
  False is the Requirement they print. `c.restore_use` hands one back
  and `c.expended(group=)` reads which are gone.
* **Taking things away:** `c.forbid(ref, until=)` removes one row;
  `c.no_basic(until=)` removes what a row is *used as*, which is a
  different operation.
* **The rest:** `c.overrun(to=)` (trample), `c.shift(share=True)`,
  `Condition.SQUEEZING`, `c.phasing()`, `c.absorb(ev)`,
  `c.resist_forced(n)`, `c.half_healing()`, `c.bonus("crit_range", n)`,
  `c.zone(..., blocks_sight=True)` and the same on `c.hazard`,
  `ActionSpent(actor, cost)` from `Encounter.spend`.
* **`on=` takes one `Trigger` or a sequence**, so a printed line naming
  several things -- "pushed, pulled, slid, **or knocked prone**" -- declares
  all of it. Declaring half of it looks finished and is wrong.

### The full `Cast` surface

Run `uv run scripts/vocab.py`. It is generated from
the code, so it is current and complete. **If a method is not in it, it does
not exist.**

**But do not read all of it to answer one question.** 397 members in one
stream is more than a row needs, and reading the whole thing is not what
anybody does — so the failure mode is skimming it and concluding a verb is
absent. The order that actually works:

| | | |
|---|---|---|
| 1 | `docs/symbols/<category>.md` | you know what *kind* of symbol you want |
| 2 | `docs/symbols/reading.md` | the thing you want **asks** rather than does |
| 3 | `vocab.py --find <word> <word>` | you do not know the kind |
| 4 | `vocab.py --brief` | you have found it and want the signature |
| 5 | `blocked.py --group` | you are about to mark a gap, and want the symbol other rows already wait on |

Ten category files — `attacking`, `damage`, `movement`, `conditions`,
`effects`, `modifiers`, `asking`, `resources`, `rows`, `gates` — generated by
`scripts/symbols.py` from the same `Cast`, so a verb cannot be missing from
them: `check.py` fails on a member in no category, which is what keeps them
current as `Cast` grows.

**`reading.md` is the eleventh and the only one not generated from `Cast`.**
`query.py`'s 75 readers are the other half of what a row calls — 432 content
files import from it — and they were in no document at all, so an author
asking "does a reader for this exist" got a complete answer for the verbs
and none for the readers. Three families in one session were marked as
engine gaps when the reader already existed:

* `f1296` was marked *"nothing asks what cover a creature has"*;
  `query.cover_between` had been that reader the whole time, and the symbol
  it shared stood over five rows wanting two opposite things.
* `query.moved_this_turn` was filed as a missing reader while
  `query.since_turn_began` already bounded exactly that window — and its own
  docstring records 21 content helpers being consolidated into it.
* A save-order family's keyword halves were already writable off the context
  `Durations.save` builds.

Same two gates as the `Cast` side: a `query.py` function in no section fails
`check.py`, and a section naming a function `query.py` no longer has fails
it too. Fifteen of the 75 have no docstring; the page says so per entry and
`symbols.py` prints the count, which is #648's remaining half. Each one ends with the **near-misses**, the verbs
you would plausibly open that file for that live in another, because the
category is not always where you would look — combat advantage is in
`modifiers.md` and not `conditions.md`, and rerolling a damage die is too.

**`--find` takes separate words, not a quoted phrase.** The arguments are
ANDed against each docstring, so `--find ignore resistance` finds 36 places
and `--find "ignore resistance"` finds none. Four verbs that exist were
marked missing in one session after the quoted form came back empty, and the
first conclusion drawn was that the instrument was broken.

`docs/symbols/gates.md` is the one with no counterpart here: the ctx keys a
`when=` may read. There are 33, nothing validated them, and a key nothing
writes makes a gate that is never true — so the row lays its effect, audits
green, and does nothing. `check.py` refuses an unknown key now.

It ends with a **worked row per shape** — a declared trigger, a save-ends
rider, a charge, a monster header, a deliberately inert row. Those are real
rows picked out of the tree by what they are, so they are current too. They
are there so you do not go looking for a file to copy: **do not open a large
content file for style**. The examples are the style.

### Monsters specifically

* Numbers — hp, AC, Fort/Ref/Will, speed, ability scores, resistances —
  **load from the database. Never hand-write them.**
* **A monster carries no equipment, so the four gear verbs are permanently
  false for one.** `content/loader.py:156` spawns every stat block with a bare
  `Gear()`, because the compendium gives a monster no inventory to read.
  `c.wielding`, `c.held_item`, `c.has_weapon` and `c.gear` all exist and all
  answer "nothing" on a monster — no error, just a gate that never fires. So a
  card printing *"while armed with its handaxe"* cannot have its Requirement
  asked, and a row that writes the gate anyway is offered unconditionally while
  looking finished. Mark it `dropped=("etl.monster.weapon()",)` and say so in
  the docstring; three rows do. #366.
* The attack line goes in the header as `Attack(vs=AC, printed=6)`, printed
  exactly as the spec shows. The engine subtracts the level term itself.
* The damage line goes in the header as `Damage("1d10", 5)` and the body
  calls `c.hit()` to apply it. This matters: damage in the header is *data*,
  so an MM1 monster can be rescaled to MM3 maths later. Only reach for
  `c.damage(...)` in the body when the line is genuinely more complicated
  than one expression (e.g. "or 5 damage if it has combat advantage").
* A recharge power is `usage=Usage.RECHARGE, recharge=6` -- two fields, not
  a callable. `Damage(..., kind=LIMITED)` for a recharge or encounter power,
  `kind=MINION` for a minion's fixed damage. Import from
  `combat_engine.engine.monster_math`.
* **`half_on_miss=True` does nothing on its own. Write the branch.** The
  flag is declared data — `scripts/cards.py` reads it to check your header
  against the card, and **no line of the engine reads it at all.** The
  page's Miss sentence comes from the printed prose, not from the flag. So
  a row that sets it and writes a bare `if c.strike(): c.hit()` drops its
  Miss line in play and looks finished. Say it both ways:

  ```python
  damage=Damage("2d6", 4, half_on_miss=True),   # what the card prints
  ...
      if c.strike():
          c.hit()
      else:
          c.hit(half=True)                      # what actually happens
  ```

  Six rows had the header and not the branch. `lint.py` refuses that pair
  now, so you will be told rather than finding out in play.
* **`c.revives_unless` does not stand anything up.** Its own docstring says
  "declaration only — it implements nothing": it records the *fact* for the AI
  policy, because `threat_removed` writes off anything at or below 0 hit points
  and so a troll lying at 0 was worth nothing to finish. The creature actually
  getting back up is the row's own body — a `DamageApplied` watch remembering
  the damage type, and a `Dropped` watch healing inside that window, because
  `Dropped` says who struck the blow and not what with. Call both or the row
  audits SILENT. `level_02/soldiers_sa.py`'s `m3533a3` is the worked example.

  Two rows were written with the declaration alone and both reported SILENT;
  this is the same shape as `half_on_miss` above — a name that reads like
  machinery and is data.
* A **minion** deals its damage on a hit and takes none of this specially —
  its 1 hp is in the database.
* Auras, regeneration and "the first time each round" are all in
  `scripts/vocab.py`'s output.

### Magic items specifically

**A magic item is not a new kind of thing.** It is a base item the engine
already has, with properties laid on top: a magic longsword is the printed
longsword with an enhancement bonus and some rows attached. You never
declare a weapon, a weapon group or a suit of armour.

* **The numbers load from the database**, exactly as a monster's do. The
  level ladder, the enhancement bonus, the price, the slot, the critical
  rider and the base-item restriction are all columns, and `spec.py` prints
  them above the blocks with a line saying so. **Never hand-write one.** If
  your row's whole content is "+2 to attack and damage", there is nothing
  to write and the item is already finished by its columns.
* **The unit of work is a block, not an item.** An item's page has a
  Property and sometimes one or more Powers, and each is its own ref:
  `i601x1` for the first property, `i601p1` for the first power. Write the
  one you were given. An item with two powers is two pieces of work and
  either can land without the other.
* **An item's Power is an ordinary `@power` row** with `cls="item"`. It
  goes into `Powers.known` while the item is worn, so recharge, the action
  menu, the trigger dispatcher and `PowerUsed` all work on it unchanged —
  write it exactly as you would write a class power.
* **An always-on Property is `action=ActionType.NONE`** — a trait, armed
  once at the start of the fight. Not a chooseable row: a policy offered an
  at-will that re-applies its own state takes it every single turn, which
  once turned a twelve-round win into a thirty-round stalemate.
* "Critical: +1d6 damage per plus" is a column, not a body. So is the
  enhancement bonus. Both are already applied by `engine/equipment.py`.
* **A `Level 11:` or `Level 21:` line in a block is out of scope.** The
  page prints every tier and the project stops at 10, so write the
  heroic number and ignore the rest. Do not mark it `todo` — it is not a
  gap, it is paragon.

### Feats specifically

* **A feat is an ordinary row**, almost always a trait:
  `action=ActionType.NONE` with no trigger, armed once at the start of the
  fight.
* **`kind=` is whatever word the card prints in front of "bonus", and
  nothing else.** "A +2 feat bonus" is `kind="feat"`; "a +1 shield bonus"
  is `kind="shield"`; a plain "+1 bonus" with no type word is **untyped**,
  which is `c.bonus(...)` with no `kind=` at all. Only 9 of the first 80
  general feats printed the word "feat". Defaulting to it would have made
  eight untyped bonuses non-stacking and two typed ones the wrong type,
  in every fight, invisibly.
* **A feat that grants a power is a pair**: the feat's own ref, whose
  entire printed benefit is "you gain the `fNNNb` power", and the card
  `fNNNb` beside it. Write the card as an ordinary row and the parent as
  `c.grant_row("fNNNb")`. Both are in your brief; write both.
* **The prerequisite is not yours to write.** It is a column, parsed into a
  structured gate, and `chargen.meets` enforces it when the character is
  built. `Power.requires` is the wrong tool: that one is asked mid-fight of
  a creature on a board, and "you must be a fighter" does not change
  between rounds. Write the Benefit and nothing else.
* Your brief prints the gate above the benefit: `requires: dex>=13`,
  `has f173`, `has cf:cleric-templar-f0`, `trained acrobatics`,
  `proficient leather armor`, `level>=4`, joined with `&` and `|`. A
  clause shown as `q17` is one the engine cannot yet express, and
  `unparsed: 2` counts how many of those the gate has. **None of it is
  yours to write and none of it is a reason to skip the feat** — the
  Benefit is still worth writing whatever the gate says.
* **A feat that names one power writes its clause INTO that power.** This
  is the convention as of #550 and it replaced a rider mechanism, so the
  tree still holds examples of the old shape; follow this one.

      def p87(c: Cast) -> None:
          # before the attack, because the card says so
          style = c.declare("Lesser Style", "f2326", "f2343")
          arena = c.declare("Arena Fighting", "f974", "f977")
          if not c.strike():
              return
          c.damage(...)
          if arena == "f974":
              c.bonus(...)
          elif arena == "f977":
              ...
          if c.feat("f1298"):      # no bracket: stacks, no declaration
              ...

  **This block used to say `label="f974"` was not optional, and that example
  raised a `TypeError`.** `c.bonus`, `c.penalty`, `c.flat` and `c.damage`
  took no `label=` at all — only 15 `Cast` verbs do, and they are the
  watchers, zones, auras and stances. So the one instruction this convention
  gave about writing the clause named an argument that did not exist, on the
  day 20 rows were about to follow it.

  The credit argument was also wrong, and in a more interesting way. It is
  true that `audit._claimed` reads the **effect** label by prefix — but the
  feat row is **not fired** under this convention, because it carries
  `implemented_in=` and `audit.py` has its own bucket for that. There is
  nothing to credit. A modifier is labelled with the laying row's ref
  automatically, which is what you want: the clause is part of what that
  power did.

  **Where a label genuinely matters is two PENALTIES in one body.**
  `Mods.total` buckets penalties by label and takes the worse — 4e's "two
  from the same source do not add" — so a power's own penalty and a feat's
  penalty on the same key collapse to one. `c.bonus(label=)` exists for
  exactly that and for nothing else; it prefixes the row's ref, so credit is
  unaffected. `m238a3` was the live instance, silently -2 instead of -4 for
  its whole life, and `drivers.py penalties_by_source` is the gate. Bonuses
  need none of this — they bucket by `kind`.

  Three reasons it goes this way round rather than the feat reaching in:

  1. **Nothing has to be pre-wired.** The old shape only reached a power
     that had been written to *ask* — and almost none were: 36 registrations
     against 12 read sites, and 2 `squares_for`/`dice_for`/`amount_for` read
     sites in 23,009 rows. Two bugs came straight out of that gap in one
     day: `p1489` hard-coded `c.shift(1)` and blocked three feats on a verb
     that existed, and `c.aid_another` laid its +2 on a key nothing read, so
     the aid another action had never granted anything in any fight.
  2. **It makes the one-per-category rule unbreakable.** Written as
     `if c.feat(A): … elif c.feat(B): …` the engine *cannot* apply two. As
     independent riders it always could, and nothing gated it.

     **The category is printed in brackets after a feat's name** —
     `[Arena Fighting]`, `[Lesser Style]`, `[Greater Style]`, or nothing —
     and Camille's rule is **one Arena Fighting feat, one Lesser Style
     feat, and any number of unbracketed ones** per use of a power. So a
     body holds *one chain per bracketed category*, and the chains are
     independent of each other; an unbracketed feat is a plain `if` in
     neither.

     Measured off the compendium's own `Associated Powers` lines:

     ```
     Arena Fighting   26 rows named by 2+, 110 edges
     Lesser Style     17 rows named by 2+,  51 edges
     Greater Style    57 rows named by 2+, 140 edges   (encounter powers)
     no bracket        2 rows               — these stack, no chain
     ```

     **Do not group the feats by the last word of their printed names.**
     Both `[Arena Fighting]` and unbracketed feats are printed "… Style",
     so that reading is wrong, and it came out wrong on four of the first
     five rows migrated — denying clauses a character is entitled to on
     three of them and allowing two it is not on the fourth.

     **The category is in `game.db` as `feat.category`** since #557, and
     `scripts/spec.py` prints it in your brief as
     `category: [Arena Fighting]`. It used to be nowhere — the bracket
     lives in `compendium.sqlite`'s page title and the ETL dropped it —
     which is how the four rows above went wrong.

     **`c.declare(category, *feats)` is how a body picks, and it goes
     before `c.strike()`.** The printed rule is "you must declare which of
     each type you are using *before making the attack*", so the choice
     cannot depend on the roll. It asks the player when more than one is
     held, remembers the answer for the whole use, and returns `""` when
     none is.

     A branch then reads `if arena == "f974":` and **never
     `c.feat("f974")`**. `c.feat` answers "is it held", which is true of
     every feat the character owns and cannot say which is being applied —
     and a chain of `c.feat` tests *falls through*, so a character who
     declared a crit-only feat and then did not crit would quietly collect
     the next clause instead. More generous than the card, and what #554
     was open about. #550.
  3. One mechanism instead of two, and the `if` in the body was already the
     dominant one at 193 sites.

  **The exception is a feat naming a CLASS of powers** — "any implement
  attack", "your weapon attacks". There is no finite list of bodies to edit,
  so those still register with `c.pre_empt` / `c.instead_of`.

  Locality does invert: the feat's printed sentence lives in the power's
  file, and a power with seven feats carries seven branches. The feat row
  stays declared as a pointer. That cost is deliberate — the coupling
  already existed and was being paid as a missing read site, which is to say
  silently.

* A common shape is a rider on another row: "when you use *X*…". Declare
  it as `on=Trigger(PowerUsed, …)` against the ref the spec gives you,
  and read the note above about `PowerUsed` firing *before* the body.
  **This is for a feat that answers a moment** -- a trigger -- rather than
  one that adds a clause to a named power's own resolution; for that, see
  the bullet above.
* A feat whose whole benefit is a skill bonus or a ritual is
  `out_of_combat=True` with an empty body, like a cantrip that lights a
  torch. That is a finished row, not a skipped one.

## A row with no combat consequence at all

Some utility powers are **narrative only**: the whole printed Effect is a
ritual, or an hour of knowing where something is. Those are not failures to
write and they are not yours to invent a combat effect for.

Declare them with `out_of_combat=True` and an empty-ish body -- see
`content/powers/wizard/level_0.py`, where all four cantrips do this. The
flag is the difference between *deliberately inert* and *not written yet*:
`actions.legal` stops offering it in a fight and `written.py` still counts
it as done.

**"A bonus to a skill check" used to head that list and it was wrong.** It
was the single most expensive sentence in this file: a screen of every
`out_of_combat=True` row whose docstring states a premise found 45 of them,
and **24 said in some spelling that a fight rolls no skill check** (#691).
A fight rolls thirteen of them in sixty-three places in this tree, watches
them in thirty triggers, and contests a bluff against a passive insight in
eight rows. `engine/skills.py` is finished -- the ability table,
`TRAINING = 5`, `Skills` filled from `game.db`'s 205 `class_skill` rows, the
`skill:<name>` modifier key and `passive`.

So the test is not the skill, it is the **circumstance**:

| printed | write it |
|---|---|
| "+2 to Stealth checks" | `c.bonus("skill:stealth", 2)` -- a real modifier with a reader |
| "+2 to Thievery checks **to disable traps**" | inert: no board presents a trap |
| "roll twice on a knowledge check" | `c.reroll_check(keep="best")` on a `SkillCheck` watch |
| "+4 to Perception **to follow tracks**" | inert: no board presents a trail |

If your reason for a marker is a sentence about what the engine cannot do,
**check it against the engine before writing it down**. Nine of those 24 said
"no fight rolls <skill>" and every one was false; the ones that survived said
something about the *card* instead -- "the card states no mechanical change
either way", which is a claim about the page and cannot go stale.

And the claim is checked now. `audit.py` gives every `out_of_combat` row one
board and reports it **AWAKE** if it does anything, which fails the run
(#633). Two rows were caught by that on its first run: one declared itself
inert and rolled a skill check in the same body.

`out_of_combat` and `todo=` are opposites and setting both is refused at
import: one says "finished, and deliberately does nothing", the other says
"unfinished". A row claiming both would be waved through by the audit's
inert branch and never looked at again.

`out_of_combat` is **per row**, and most items print a narrative line beside
a combat one. For a row that fights and also does something inert, the field
is `narrative=` — see "When the clause is not missing", below.

**A Prerequisite is not the same thing.** A row that merely requires
training in a skill is usually an ordinary combat power with an entry
requirement, and should be written properly. It is narrative-only when the
*Effect itself* is a skill bonus and nothing else.

## When you cannot *read* the card — refer it up, never guess

**This one comes before everything else below**, because it is about the card
rather than about the engine.

If the spec you were handed is garbled, truncated or blank where a number or a
defence should be — `+6 vs ;` with no defence word, a damage expression that
stops mid-air, a Trigger that is half a sentence — **you do not guess, invent, or
reason it out from the monster's level.** You say so in your report and refer the
line back to the main session.

The main session can do something you cannot: **it may read the compendium.**
That is the only asymmetry in this arrangement, and it exists for exactly this.
It will come back with one of two answers:

* **the compendium has it** — you are told what it says, in mechanical terms, and
  you write the row normally;
* **the compendium does not have it** — the row is flagged
  `defect="<plain words>"`, and that is the end of it.

```python
@power("m850a2", ..., defect="the printed attack line names no defence")
def m850a2(c: Cast) -> None:
    """A real attack of this creature's own, and the card lost the word that
    says which defence it is against."""
```

**A roll the import made up is not a lost defence.** `+12 vs ; 2d6+5 damage..
The m959 makes two slam attacks.` is the card's own sentence with a pasted
roll in front, and the extra full stop is the mark of it.
`etl.monster._drop_pasted_roll` takes those out, so a spec should not show you
one. Write the sentence: it points to another power, and that power has the
roll. #612.

`defect=` is the fifth marker and the only one whose value is **plain words
rather than a symbol**, because there is no symbol: no verb anybody writes will
put a missing sentence back into the source. It refuses the row in play, like
`todo=`, and excludes it from every chargen draw, like `obsolete=`. It **cannot**
be combined with `todo=`, `dropped=`, `obsolete=` or `out_of_combat` — those all
promise that something could finish the row, and this says nothing can.

**Plain words about the defect, never the card's own prose.** The one rule is
unchanged by any of this. You are describing what is missing, not quoting what is
there.

**Only when nothing survives.** A blank defence on a row that never rolls that
line — one that hands out a basic attack, or whose content is an effect — is not
a defect that blocks anything. That row **plays**, and takes `dropped=` with the
clause named. Of 26 rows with a blank attack defence, 23 are in exactly that
state and only 3 have no surviving half; flagging all 26 would have refused 23
rows that were working. Check whether the body still does something before
reaching for this.

**On a monster, one defective row defects the whole stat block.** Camille's
rule, and it is not a tidiness one: a creature fielded without the ability its
card is *about* is wrong in every fight it appears in, with nothing saying so.
`content.loader.defective` derives it from the rows — so `defect=` on the row
stays the only place the fact lives — and `pick` then declines to offer the
creature at all, exactly as it already declines the two entries in `UNUSABLE`.
The three creatures this currently applies to cost 3 of 228, 167 and 189
monsters offered at their levels.

A `todo=` or `dropped=` row does **not** do this. Those say somebody can come
back and finish it, so the monster is unfinished rather than wrong.

Measured when this landed: blank attack defences run **5–11× the corpus rate of
0.86%** in Dragon and Dungeon magazine imports, so if a card looks garbled, look
at where it was published before assuming you misread it. #360.

## When you cannot say something

**Do not work around it and do not fake it.** Write the row anyway, and say
in the row itself what you could not say:

```python
@power("i601p0", ..., todo=("c.deals()",))
def _(c): ...
```

`todo=` takes **symbols, never prose** — `c.deals()`, `query.speed(world,
eid, ctx)`, `Keyword.RAGE`, `Dropped.source`. A sentence is refused at
import, because the whole point is that a tool can go and look for the
thing. Name every symbol you wanted, not just the first.

**Name what is missing, not what is there.** This is the single most repeated
marker fault of the monster sweep -- two a round, still, after the obvious advice
was written down -- and the obvious advice is not the problem. Everyone does grep
for the verb. The trap is one level in:

```python
todo=("c.extra_turn(at=)",)              # `at` IS a parameter. Resolves.
todo=("c.grant_action(what='move_zone')",)  # `what` IS a parameter. Resolves.
```

Both of those name something that already exists, so `blocked.py` answers *yes*
and `todo.py` reports the row **arrived** the moment the file lands. A marker that
cannot go from absent to present is not a marker.

The gap in each was narrower than the spelling suggested. `c.extra_turn(at)`
exists and wants an initiative count handed to it -- what is missing is any way to
roll a *second independent* one, so the symbol is `c.second_initiative()`. And
`actions._granted` is only ever read for five words (`instinctive`, `command`,
`stand`, `escape`, `shift`), so granting `move_zone` lays something nothing
consults -- `c.grant_action(move_zone)`, with no `what=`, names the unread word
and does not resolve.

So: after writing a marker, **check it answers False**:

```
uv run scripts/blocked.py --refs '<your symbol>'      names your row? good
uv run scripts/todo.py                                 silent? good. ARRIVED? re-aim
```

Six markers in two rounds, then two more in each of the next two, were caught by
`todo.py` after the fact. It is cheaper to ask before.

What that buys, and why it is not a stub:

* **It is refused in play.** `dsl.usable` returns `not finished yet` for any
  row with a `todo`, so it is exactly as inert as the absence it replaced —
  never offered, never chosen, never half-resolved.
* **It is counted partial and never done.** `written.py` prints three
  states and the percentage is done over total, so a marker cannot move the
  number.
* **It is named individually.** `audit.py` prints one `TODO` line per row,
  not a count.
* **It holds its issue open**, and `issues.py` lists the markers on the
  issue grouped by the symbol each wants.
* **It goes red when the gap closes.** `todo.py` fails the moment a named
  symbol exists, and fails if markers pass a tenth of the tree.

### When you can say *most* of it

The commonest case, and `todo=` is the wrong tool for it. A feat reading
"+2 damage when you charge, and +2 to bull rush attempts" has a first half
the engine can say and a second half it cannot. Marking the whole row
`todo` refuses it in play and throws the working half away.

So there is a second field, and it is the one you will reach for more
often:

```python
@power("f9", ..., dropped=("c.bull_rush()",))
def f9(c: Cast) -> None:
    """The bull rush half is dropped; nothing grants a bonus to one."""
    c.bonus("damage", 2, when=lambda ctx: ctx["charge"])
```

* **`todo=`** — nothing here works. The row is **refused in play**.
* **`dropped=`** — the row works and one named clause is missing. The row
  **is offered and does its job.**
* **`narrative=`** — the row works and one clause is not missing at all: it
  has no combat meaning. Counted done, never red, still listed. Below.

Both take symbols, both are counted partial and never done, both are named
by the audit, both hold their issue open, and both go red the day the
symbol arrives. The only difference is whether the row plays.

**Do not drop a clause silently in a docstring.** That was the old habit
and it is the exact failure this project is built to hunt: the row looks
finished, the count says finished, and a printed sentence is quietly gone.
A docstring is not queryable; `dropped=` is.

Setting both on one row is refused at import — they say opposite things.

Still put it in your final report, naming the symbol and what it should do.

### When the clause is not missing — it has nothing to do with a fight

`dropped=` says "this clause is absent and here is the symbol it waits on".
Some clauses are not waiting on anything. An item that gives a real bonus to
Will against illusions **and** +5 to picking a lock has a second half that is
not a gap: no board presents a lock, so a verb to hold the bonus would be a
mechanism nobody ever passes a purpose to — and a marker naming a symbol that
must never be built sits in the queue forever.

**This paragraph used to say "nothing in a fight ever rolls Thievery", and
that is false** — thievery is rolled three times in this tree and `i455p1` is
an encounter free action triggered by one. The claim that holds is the narrow
one: *picking a lock* is a circumstance no board presents. Reaching for the
wide version of it left 24 rows inert on a premise about the engine instead
of one about the card (#691), so say the circumstance and never the skill.

That is a third field:

```python
@power("i1", ..., narrative=("skill:thievery",))
def i1(c: Cast) -> None:
    """The Will half is exact. Opening a lock is the other clause, and no
    board presents a lock, so the bonus has nowhere to go and nothing is
    missing."""
    c.bonus(WILL, 2, ...)
```

* **It takes `skill:<name>`, not a symbol** — the same key `c.bonus` takes,
  one of the seventeen skills, naming the skill whose *circumstance* is the
  narrative part. There is no symbol to name, which is the whole point. A
  sentence, an invented skill and a wishful verb are all refused at import.
* **Naming a skill the engine does consult is fine.** `skill:perception` is
  common. The claim is about the circumstance — "to detect illusions" — and
  never about the skill.
* **A reason in the docstring is required, not hoped for.** It must name
  the skill and say why that narrowing has no combat meaning. `power()`
  refuses the row without one, because this is the easiest of the three
  fields to reach for to make an awkward clause go away.
* **It is counted done and never goes red** — there is nothing to come back
  for. There was a marker budget it did not spend either; that gate is gone,
  and `todo.py`'s docstring says why.
* **It is still named.** `todo.py` lists every such row under the skill it
  narrows, so the set stays readable and a skill collecting excuses is
  visible.
* **It is audited like any other finished row**, so one that claimed this and
  then did nothing in a fight is caught silent. So is a `dropped=` row: this
  said a `dropped=` row was "exempt from the audit's run" and it never has
  been -- `audit.py` fires it deliberately, because the half that works has to
  be checked like anything else. The audit prints the dropped count on its own
  line, so "fires and does something" is not read as "finished".

`narrative=` with `todo=` is refused — a `todo` row is refused in play and
has no combat half for the clause to sit beside. `narrative=` with
`out_of_combat=True` is refused too: the row is already declared narrative
whole, and saying it again per clause draws a distinction against nothing.

`narrative=` with `dropped=` **is** allowed, and is the honest answer for a
row with both kinds of absence: `i802x1` balances and climbs trees
(narrative) and also softens a fall, which the engine really is missing.

**The test.** If building the mechanism would be work worth doing, it is a
`dropped=`. If building it would mean inventing a roll the engine never
makes, it is a `narrative=`. When in doubt it is a `dropped=` — that one
stays in a queue somebody reads.

**Leave a row out entirely only when there is nothing to decorate** — no
ref, no card. Then, and only then, `docs/blocked.json` records the reason.

A row you half-wrote *without* the marker is worse than a row that is
absent, because the absence is counted and the unmarked half-row looks
finished. The marker is what makes the difference.

Equally: if you find something that looks like an **engine bug**, say so in
the report with the evidence. The last wave found a real one this way.

## Checking your work

```
uv run scripts/lint.py                     # must pass -- see below
uv run scripts/show.py <ref>               # renders one row's header
uv run scripts/audit.py p1004 p1008 ...    # YOUR refs -- this is the one to use
uv run scripts/audit.py <ref> --verbose    # what a row actually did
```

**Audit your own refs by name, not `--monsters` or `--class`.** Those fire
every row of that role or class -- several hundred now -- which costs twenty
to thirty seconds a run and tells you nothing about your batch that naming
your refs would not. Naming them takes under a second. `--class` is
repeatable if you really want a whole class.

`lint.py` is ruff plus two structural walks: a method defined twice in a
class (which ruff misses in a file the size of `cast.py`, and which once
silently disabled every conjuration in the game), and a declared trigger
whose predicate reads a field its event does not have.

`audit.py` is the one that matters. A row that raises is a bug; a row that
does **nothing** — no damage, no condition, no movement, no effect — is what
a wrong power looks like. **That check only started working recently**: the
board leaves effects live for its own setup, so every row counted as having
done something, and no row in the tree had ever actually been checked for
it. If yours reports SILENT, it is telling you something real. Get your rows to fire cleanly before you report.

### What checking should cost

Every tool call re-sends everything you have read and written so far, so the
call count is most of the bill. The last session ran 120 agents at a median
of 88 calls, and **no brief anywhere set a limit**. So:

* **Write a file in one `Write`.** Not a row at a time. A file built by
  twenty `Edit`s costs twenty passes over the whole context.
* **Read the spec, the vocabulary and this page. That is the reading.**
  Do not open a large content file to copy its style — `vocab.py` ends with
  worked rows for exactly that. Do not grep the tree for a row like yours.
* **Drive a row by hand only where a correct row and a broken one would look
  the same** — a trigger that may never fire, a default that may aim at the
  wrong creature. Not for every SILENT, and not for every UNUSED: a row the
  board simply cannot set up is fine, and saying so costs nothing.
* **About 150 tool calls for a class-sized batch.** If you pass it, stop and
  report what is left rather than pushing on. An unfinished batch is cheap to
  finish; an agent that ran twice as long as it needed to is not.

## Style (the repo owner's, and it is enforced)

* Concise. Comments only where something is non-obvious.
* Docstrings explain **judgement calls**, not restatements of the spec.
* Never create test files.
* Match the surrounding code.

## Your report

Return, as your final message:
1. The ids you wrote, and the count.
2. The ids you left out, each with the one-line reason and the named `Cast`
   method or header field that would fix it.
3. Anything you think is an engine bug.

Nothing else — no preamble, no summary of the task.
