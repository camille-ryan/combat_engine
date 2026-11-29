# The feat/item tail: all 32, and who owns each

Written 2026-11-26, after finishing `i3221p1` and `f2472` took the tail
from 34 to 32. The point of this file is that **the triage behind "the
tail is blocked" should not have to be re-derived**, because deriving it
cost most of a session and three of its findings were corrections to
notes rather than new work.

Verified at the top of this session: `gh issue view N --json state` on
every blocker cited by these rows, and a local grep over all 241 open
issue bodies to ask whether each marker's facility is tracked anywhere.

**A method note that changed answers.** `gh search issues` on a symbol is
unreliable here: it returned **0 open issues** for `wielded_as` while
`#1563` -- open -- names it in its body, because GitHub tokenises
underscores. Every "untracked" verdict below comes from a local grep over
fetched bodies. Same lesson as the small-caps table heading in the root
`CLAUDE.md`: a failed search is not an absence.

## Camille owns these: a ruling, not work

Nothing should be built on any of these without an answer. All five carry
a plain-language version as the last comment; `questions.py` reports 5
parked, 0 answered-and-waiting, 0 without one.

| row | marker | issue |
|---|---|---|
| `i1839p1` | `c.steer()` | **#1602** -- `#1578` recorded the design question and closed without making it. Three readings of *"you determine the first square"*; my pick is constraining the offer, the only one that cannot produce the two non-raising failures (walking through a wall, extra movement) |
| `f3435` | `cf:sorcerer-f0s3` | **#1606** -- the symbol **cannot finish the row**: the `cf:sorcerer-f0s3` mechanism is already in `cf:sorcerer-f0`'s `wild` arm. What is left is per-attack vs per-rest |
| `i2305p1` | `c.decline_boon()` | **#1536** -- may the boon pay late |
| `f1307` | `poisons.ingested` | **#1599** |
| `i2301x1` | `resolve.attack(implement)` | **#1600** |
| `i1997p1` | `dsl.use(...)`, `dsl.area_of(...)` | **#1601** |
| `i469p1` | `ammunition.nock(group_identity)` | **#1437** |

## Camille has already ruled: parked, with the quote

* **`f3447`, `i693x1`, `i1246x1`** -- `story.skill_use()`. `#787` is open
  and its title says that symbol *"was the wrong answer"*; the real need
  is a faction model. Standing instruction, 2026-11-07:

  > *"I do want social play. Park this one until I do a planning session
  > with you about it."*

  and 2026-11-24, asked whether to keep it parked: *"Drop the question
  tag"* -- so it is ordinary deferred work, not an open ask. **Nobody
  should guess a faction model off that issue.**
* **`f979`, `f1071`** -- ship combat. `#1387` is open and deferred;
  nothing models a vehicle.
* **`i1700x1`** -- `etl.rules_break`. Camille picked option 2 on `#1471`:
  the break-object DC tables are deferred.

## The compendium does not print it

Not work anybody can do here; the page is the limit.

* **`i694x1`** -- `compendium.character_power_absent`
* **`i3475p1`** -- `compendium.creature_maker`
* **`f3425`** -- `compendium.associated_powers(f3425)`
* **`i509x1`** -- moot regardless. Its own note says building
  `c.deals(chosen=)` would not make the row reachable, and
  `dsl.entry_defect("i509x1")` confirms it: `i509p1`'s summoned block has
  zeroed defences with no printed derivation, so the **whole item** is
  dropped. The only entry-defective row in the tail.

## ETL, which the batching ruling defers

`f1962` (`etl.feat.associated_powers()`), `f2263` (`etl.paragon_path`),
`i2611p1` (`etl.item.second_base`), and `f2624` (`chargen.SUPERIOR_IMPLEMENTS`,
which needs the 39 superior implements imported first -- `#1561`, `#1581`).

An ETL change costs WIDE **plus** a rebuild, and a rebuild must happen on
`master`, so these are exactly the work the "batch intelligently" caveat
is about. They are one batch, not four.

## Genuine facilities, and none is small

These are the ones a session could pick up today. Each is a real
component change whose verification is global, so each costs a wide sweep
and they should be **batched**.

| row | what is actually needed |
|---|---|
| `i2345p1` | a chargen store for a pick from the character's **own hand** -- *"a daily power you know"*. `Build.choices` + `query.build_choice` is the precedent (`f3568`'s racial-power pick, `race2_power:`), so the read-back exists; the deal-time picker over a dealt hand does not. The only one of ten claimants with this shape -- a pool chooser would report it ready wrongly |
| `f1120` | **paragon multiclassing.** Checked: not merely unimplemented but unmodelled -- `Character` has no field, and paragon *paths* are not imported either (`f2263`, `#1590`), so it sits behind the same ETL gap. The rest of the row is written; the racial and multiclass-feat limbs both landed |
| `f3646` | **#1603** -- nothing counts per-level extra uses of a named power, so the printed trade cannot be paid. `LADDER_SKIPS` is keyed on skipped *slots* |
| `f2580` | `chargen.power_swap(pool=)` |
| `i1492p1` | `chargen.item_pairing` |
| `f1843` | `chargen.IMPROVISED` |
| `f3626` | `cf:vampire-f1` **and** `chargen.class_surges` -- two gaps |
| `i1751p1` | `story.terrain_words` |
| `i3504p1` | `terrain.dress(scenery=)`. **Not just the dresser**: applying the printed restriction with no plants on the board filters every destination away, so the row would become a daily refused in play. Whether `dress` should reliably field one is a board-design call before it is code |
| `i1145p1` | `Scenery.item_ref`. One field, and then nothing writes it: there is no unequip, doff or stow action in `actions.py`, so no fight produces an unattended magic item. The card's "standing magical effect" half may be the reachable one |
| `f3015b` | `Scenery.wielded_as` / `query.wearer_of()` -- an identity link from a thing on the floor to gear. Note corrected this session: *"no caller passes `by=`"* is false now (`i3221p1` does), but the verdict holds, because `by` is who **placed** it |

## Two things this session proved about the tail as a whole

Both are negative results, and both are worth not repeating:

* **No marker names a ref that has since landed.** Swept all of them;
  `f3435`'s `cf:sorcerer-f0s3` is genuinely undeclared (and the wrong
  symbol anyway), and `f3646`'s `p15858` is declared and finished with the
  gap elsewhere.
* **Exactly one names a facility that already exists** -- `i509x1`'s
  `c.deals(chosen=)`, where `Cast.deals` is real and the marker is about a
  keyword argument. Worth checking, because "a marker over-prices its
  conclusion" has held eight times in this session; here the row is moot
  behind the entry defect regardless.

So the two rows that finished today did so because a **premise** had gone
stale, not because a facility arrived -- `p1217` losing `out_of_combat`
unblocked `rt:r20-t2` and `f2472` without either row citing the ruling
that did it. That is the cheapest thing to re-check and the easiest to
miss: a ruling can unblock rows that never mentioned it, and nothing
re-checks those.
