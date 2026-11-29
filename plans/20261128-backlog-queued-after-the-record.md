# Queued behind the map record, with each item's measurement already taken

Two long jobs are running and the tree is held for the second:

| | where | what it certifies |
|---|---|---|
| wide sweep | desktop, `b3b49ed36` | the batch's gate -- 25 issues' worth of engine, ETL, chargen and instrument changes |
| `impact.py --record` | here, pid 38667 | un-VOIDs the impact map, which the rebuild invalidated |

The record writes `logs/impact.json` only at the end, so the tree must not
move until it does. Everything below is measured and ready to write.

## Owed baseline writes, after the sweep

Read the **per-field** diff, not the headline.

* `audited.json` -- rows leaving `never_refs`: the 13 from the implement
  widening (`f3192b`, `f3193b`, `f3194b`, `f3207b`, `f3208b`, `f3211b`,
  `f3212b`, `f3213b` + 5, `m115819a1`, `m930a1`), plus `m6518a1`,
  `m4322a6`, `m4885a3`, `f1232`, `f3215`. Rows leaving `silent_refs`:
  `f3606`, `f3583`, `f2542`, `f910`. Entering `silent_refs`: `f3482`,
  and **its green was false** -- see `#1637`, its body never ran.
* `dead_triggers.json` -- 2 (`f1787`, `i3343p1`), reported by `lint.py`
  on every narrow run since the batch.

## Ready to land, each with its measurement

1. **`#1189`** -- `_hit_twice`'s docstring is false. Measured: `p87` aimed
   at **one** target resolves with **two** `rolls`, both `AttackRolled` at
   the same creature. So `rolls` is per **swing** and the commit message
   was right. Correct the docstring; the bus-log work-around is
   unnecessary but not wrong, and simplifying it owes a plant.
2. **`#1350`** -- `c.flat`'s note documents one of `from_attack`'s three
   jobs. The other two (whether combat advantage is read, whether the
   caster's `damage` modifiers apply) are unmentioned at the call site.
   Docstring only.
3. **`#1600`** -- stale in-code pointer: `content/feats/general_l.py:3947`
   still says in the present tense that *"the attack context carries no
   implement"*. `resolve._implement_for` has filled that key since
   `#1609`. One docstring; the other 30 rows are partitionable content
   work.
4. **`#1400`** -- `spend_check` spends a one-shot skill bonus on **any**
   `SkillCheck` by the owner without asking `mod.applies`, where the
   damage branch twenty lines up does ask. Needs the check's context
   built; `#1245` is the warning about which context.
5. **`#1275`** -- add the arm that would have caught it: **every attacker
   sees the same delta**. Re-measured today at 5 of 5 attackers x delta 4,
   so the symptom is gone and the property is still unasserted. The rule
   compares each attacker against its own baseline, which is what hides
   it.
6. **`#1440`** -- `conditions.Rules` has no skill term, so BLINDED's and
   DEAFENED's printed -10 to Perception is unmodelled. Confirmed by
   reading the dataclass: 19 fields, none of them a skill.
7. **`#1237`** -- an ignore-resistance modifier is spent twice when a
   creature holds both a flat and a gated resistance. **Reproduced line
   for line**: only the split case is wrong (20 where 15 is right), and
   all three single-source controls are correct. The ignore has to be
   *carried* between the two arms, not subtracted in both.

## Measured and deliberately not done

* **`#1226`** -- 625 rows carry neither keyword and call `c.damage`;
  **426 are monsters**, whose `Gear` is empty, so the fallback is dead
  code there. The live population is the 107 item rows. And
  `_enhancement_of` is also read by `Attack.bonus_for`'s probe, which
  reproduces printed monster totals -- so option (1) owes a check against
  that arithmetic, not only against damage lines.
* **`#1246`** -- 0 of 6 Small characters now hold a two-handed weapon
  (was 4 of 5) and **nothing in the dealer enforces the rule**. The
  symptom moved with the draw; the rule is still unasserted. Do not close
  on a sampled board.
* **`#1329`** -- re-measured identical: a creature removed from play is
  still targetable, still blocks its square, still in `combatants`.
* **`#1172`** -- parked as a question with an ELI5: whether to remember
  who infected a character so their own gear stops amplifying their
  disease.

## The ETL batch, for the next rebuild

`#1621` (four improvised weapon profiles into `weapon`, deleting
`weapons.IMPROVISED`), `#1401` (three items' `N Charges/Day`), `#1611`,
`#1617`+`#563` (**behind `#484`** -- 1,907 of 1,908 paragon features are
level 11+), `#1282`+`#457`+`#1537`'s theme terms (**`#457` is the root**:
no `theme` table at all).
