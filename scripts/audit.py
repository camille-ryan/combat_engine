#!/usr/bin/env python
"""Fire every declared row and report the two ways one can be wrong.

    uv run scripts/audit.py                          every row; ~10 minutes
    uv run scripts/audit.py --changed                rows in changed files
    uv run scripts/audit.py --calls 'c.shove()'      rows that name a verb
    uv run scripts/audit.py --verdicts               is the verdict honest?
    uv run scripts/audit.py --sample 300             a direction, cheaply
    uv run scripts/audit.py --class wizard
    uv run scripts/audit.py --level 1 --verbose

**Pick the narrowest one that is still honest.** A full sweep is ten
minutes across ten cores and is the right thing after a large content
wave, not after adding one verb -- `--calls` is seconds and is what a new
`Cast` method wants, since a row can only reach a verb by naming it.
`--changed` is what `check.py` runs, and it widens to everything by
design when `engine/` moves.

This is what makes writing a hundred powers at a time safe. Two failures
matter and nothing else does:

* **it raises.** A bug, printed with its traceback.
* **it does nothing.** No damage, no condition, no movement, no effect, no
  healing. A silent no-op is exactly what a wrongly written power looks
  like, it passes every other check in the repository, and it is invisible
  in a fight -- the power is simply never worth using and nobody can say
  why.

A row gets several attempts with different seeds before it is called silent,
because an attack power that misses three times running has done nothing and
is fine.

**Silence is graded against a baseline, by ref.** `fixtures/audited.json` holds
the refs that were silent at the last full sweep, and a run fails for a silent
row that is *not* on that list, for a listed row that does something now, or for
a raise. Carried rows are named and pass. Before this the verdict compared the
count against zero while the same file recorded `silent: 223` -- so the
instrument failed for finding exactly what it had written down, and `check.py`
reported `FAIL audit` on every run that reached any of them. A check that cannot
pass stops being read. #372.

Generated from the registry, like `show.py`. No per-row ceremony: writing a
power costs a function and nothing else, which is the entire arrangement
this repository is built on.
"""

from __future__ import annotations

import argparse
import ast
import contextlib
import inspect
import json
import os
import re
import textwrap
import traceback
import weakref
from collections.abc import Callable, Generator, Iterator
from dataclasses import dataclass, field
from functools import cache, lru_cache, wraps
from pathlib import Path
from typing import Any, NamedTuple
from unittest import mock

from combat_engine import chargen
from combat_engine.content import dummy, loader
from combat_engine.engine import (
    Bus,
    Cast,
    DamageType,
    Encounter,
    Grid,
    Keyword,
    Powers,
    Rng,
    Team,
    When,
    World,
    get,
    use,
)
from combat_engine.engine.dsl import REGISTRY, entry_defect
from combat_engine.engine.grid import Square
from combat_engine.engine.movement import place
from combat_engine.engine.query import alive, can_act, distance_between, takes_half
from combat_engine.engine.query import enemies as _foes
from combat_engine.engine.types import ActionType, Usage

# **The board deals unscored characters, deliberately.** `chargen.SCORED_CHOICES`
# makes a dealt character *plausible* -- a race whose bonuses suit the class, a
# feat worth taking -- and this board's job is the opposite one: to field
# whatever lets the row under test be used at all. It already overrides half a
# sheet for that reason, wounding the caster, hiding it from an enemy and
# putting the weapon a row names into its hand.
#
# Measured, not assumed. Scored dealing took **80 rows out of reach**, 36 of
# them the ranger's, and the cause was `chargen.build_for`: it picks a leg by
# *spawning a character on each* and taking the first the row is usable on, so
# a scored race draw inside that probe made the archer leg fail and the row was
# then fielded on a ranger on the two-blade leg, which could never use it.
# never-usable
# 808 -> 860 and silent 219 -> 247 with it.
chargen.SCORED_CHOICES = False

ROOT = Path(__file__).resolve().parents[1]


def _corpus() -> list[str]:
    """Every **game** row, which is not the same as every declared row.

    `content/dummy.py` declares two rows of its own -- the crash test dummy's
    melee and ranged basic attacks -- and they are this harness's furniture,
    not content. `REGISTRY` cannot tell the difference, so a wide sweep fed
    them to `board()`, which deals a *character* for the row's `cls`, and
    `chargen.CLASSES["dummy"]` raised `KeyError: 'dummy'` on both. Two raises
    in `check.py --all`, which is the one number this project treats as
    inviolable, for a row no player will ever hold.

    **Derived from `cls`, never listed.** A ref list would go stale the next
    time the dummy gained a row -- which is how it got these two, and the
    count moved 23,009 -> 23,011 with it. That jump is the whole signature:
    the corpus did not grow, the prop did.

    Excluded from the **scope and the totals both**, because the fullness test
    compares what a run reached against this number. Leaving the totals alone
    would have made a wide sweep reach 23,009 of 23,011 forever, never record
    itself as full, and so leave every later run paying for a debt it had
    already cleared -- the failure the `reached` comment below was written for.
    """
    return sorted(r for r, p in REGISTRY.items() if p.cls != "dummy")


#: Events that mean the power did something. A power that emits none of
#: these on any attempt has not been written, whatever the file says.
#: Rows that fire and do nothing **on this board**, with the reason each.
#:
#: The silent check was structurally incapable of firing until today -- the
#: board leaves effects live for its own setup, so every row counted as
#: having done something -- which means no row in the tree has ever actually
#: been checked for this. These ten are what it found on its first honest
#: run. Some are known board limits; the rest are unverified and tracked.
#:
#: A row not on this list that goes silent fails the run. That is the point:
#: the list is short, visible, and has to be argued with, where a check that
#: could not fire was none of those things.
#: Rows that fire on the hands that pose them and are silent on the hands
#: that do not -- the **third state** `audited.json` and `KNOWN_SILENT`
#: between them cannot say. `#1624`.
#:
#: Both existing answers redden about half the time, which is the thing
#: `scripts/CLAUDE.md` forbids outright:
#:
#: | the entry | on a hand that poses the row |
#: |---|---|
#: | nothing | `SILENT` -> red, and it is not silent |
#: | `KNOWN_SILENT` | `OUTGROWN` -> red, and the excuse is still true |
#:
#: `OUTGROWN` is in the verdict's `return 1`, so an excuse on a
#: draw-dependent row reddens every sweep whose draw lands -- and
#: `scripts/CLAUDE.md` records one being *"deleted on Monday and restored
#: on Wednesday"* for exactly that.
#:
#: **The population is why this is built rather than priced and left.**
#: `#1624` measured **three** and said a reader should price three before
#: building anything. One session of content work added **two** more, and
#: it will keep adding them: every one is a board *arrangement* -- an ally
#: standing where a flank exists, a provocation that happens to miss, a
#: wizard dealt one build rather than another -- and an arrangement moves
#: whenever anything upstream of the draw does. Three is a judgement call;
#: five that grow with ordinary work is a check that cannot pass.
#:
#: **An entry names the `drivers` rule that proves the row**, and the
#: verdict asserts that rule exists. That is what stops this being a
#: loophole: `scripts/CLAUDE.md`'s condition for excusing a draw-dependent
#: row at all is *"ask whether a driver proves the row where a draw cannot
#: move it"*, so the entry is admissible only with one, and a rule renamed
#: or deleted reddens rather than silently widening the allowance.
#:
#: Neither verdict is a regression for a ref in here. What IS still red:
#: a raise, and an entry whose rule has gone.
SOMETIMES: dict[str, tuple[str, str]] = {
    "i1271p1": (
        "flank_teleport_and_riposte",
        "teleports to a square from which it and an ALLY flank the"
        " target, so it needs an ally standing where a flank exists",
    ),
    "i1437p1": (
        "flank_teleport_and_riposte",
        "ripostes a melee MISS by the caster, so it needs the"
        " provocation to miss",
    ),
    "i3406p2": (
        "wand_threshold_and_flanked",
        "finishes a creature the wand left on 15 or fewer hit points, so"
        " it needs a blow that lands in that window -- a threshold, which"
        " is one of the two shapes `scripts/CLAUDE.md` names",
    ),
    "m2908a3": (
        "wand_threshold_and_flanked",
        "answers a flanker's swing, so it needs two enemies the draw"
        " happened to stand opposite each other -- a positional reaction,"
        " the other shape",
    ),
    "p13984": (
        "school_summon",
        "its branch needs a cf:wizard-mage-f4s3/s4 school benefit and"
        " the board's wizard is usually another build -- measured"
        " alternating across three runs in one session",
    ),
    "i465p1": (
        "stowed_item",
        "stows only a weapon coating, 6 of 193 in the pool, and a dealt"
        " hand is two items -- 0 of 78 hands held one",
    ),
    "p16040": (
        "reflected_hold",
        "fires only when a provocation lands a daze or a stun from a FOE,"
        " which is dice-dependent. The board's own save-ends effect"
        " carries no conditions AND is sourced from the caster, so it is"
        " double-locked against this row -- and `git show"
        " b78312f56:scripts/audit.py` holds the identical line, so the"
        " board never changed and #1692's sha-to-sha move was the draw",
    ),
    "cf:fighter-knight-f22": (
        "extra_picks",
        "grants level-0 stances, so it is silent on a hand that already"
        " holds them and fires on one that does not. The wide sweep at"
        " dcb907a4c had it quiet and the sweep 14 commits later reported"
        " OUTGROWN; two narrow runs in separate processes both fire. Its"
        " nine siblings in KNOWN_SILENT stay there -- only this one's"
        " board moved, and `scripts/CLAUDE.md` forbids clearing an excuse"
        " on the strength of one draw",
    ),
    "i2730p1": (
        "swing_replaced",
        "swaps a ranged basic for a ranged at-will, and the board hands the"
        " bow to a fighter, who holds one only when a feat brings it: 1 hand"
        " in 3 at 1978bf6e, 0 in 8 at 825a77e2",
    ),
}


KNOWN_SILENT = {
    # The speed line prints the same walk, so the creature has it before its trait is read.
    # Proved by `drivers.ground_walks`. #2669.
    "m2821a3": "its speed line already gives it the walk this trait spells out",
    "m2823a3": "its speed line already gives it the walk this trait spells out",
    "m5544a0": "its speed line already gives it the walk this trait spells out",
    # The board arms all nine of a cleric's domains at once.
    "p14277": "steps 1 square and strikes, and a domain carries this hero 4 squares "
              "off, where the blow is rightly refused. Proved by `drivers.effect_on_a_miss`",
    # **Two rows whose clause needs a TRAP ENTITY on the board, which
    # `board()` cannot stage.** It dresses terrain -- `_wants_terrain`
    # reads the spec and sets `world.terrain` -- and has no equivalent for
    # a trap, so a row whose whole sentence is *"while standing in <this
    # trap>"* has nothing to stand in and correctly does nothing.
    #
    # **Not a `_wants_trap` job, measured.** Exactly **one** declared row
    # in the corpus names a `t:` ref in its spec, so teaching the board to
    # place traps would serve one row. The other is `#1698`'s victim: its
    # spec cites the creature where the page names the trap, so it does
    # not name a `t:` ref at all and a spec-reading board could not have
    # found it either.
    #
    # Proved where the board DOES pose them, which is what makes these
    # statements about the board rather than about the rows:
    # `drivers.web_teleport` 4 of 4 and `drivers.shaman_hazard` 5 of 5,
    # both staging the scenery by hand and running the body.
    #
    # NOT in `SOMETIMES`: no draw can put a trap on a board, so there is
    # no hand that poses these. They are silent here always.
    "m1822a4": "commands a trap to attack and `board()` stages no trap"
               " entity -- see `drivers.shaman_hazard`",
    "p16040": "sends a save-ended daze back to whoever laid it, and the"
              " board's only save-ends effect carries no conditions and is"
              " sourced from the caster -- see `drivers.reflected_hold`",
    # **NOT in SOMETIMES, and the reason is the board rather than the
    # draw.** `board()` fields the caster plus copies of it, and the
    # caster is deliberately absent from its own 40-ref species set --
    # checked against the page: its printed type line names no species
    # and its printed name carries none. So no draw can put a qualifying
    # ally there and the row is silent here always.
    "m5878a5": "pays only allies of the species its card names, and the"
               " board fields copies of the caster, which is not one --"
               " see `drivers.species_buff`",
    "m2105a3": "steps between the squares of a trap and `board()` stages"
               " no trap entity -- see `drivers.web_teleport`",
    # **`#1556`'s two unexplained rows.** Both were firing at one sha and
    # silent at the next, and that issue ruled out the leading suspect
    # (`movement._into_hindering`, probed by forcing it False -- both
    # stayed silent) without finding a cause. Both have a shape
    # `scripts/CLAUDE.md` names as draw-dependent: a **threshold** and a
    # **positional reaction**.
    #
    # Proved where a draw cannot move them --
    # `drivers.wand_threshold_and_flanked`, 12 assertions and three
    # plants -- so these are statements about the board, and they are in
    # `SOMETIMES` as well: neither verdict is a regression for either.
    "i3406p2": "finishes a creature the wand left on 15 or fewer hit"
               " points, so it needs a blow that lands in that window --"
               " see `drivers.wand_threshold_and_flanked`",
    "m2908a3": "answers a flanker's swing, so it needs two enemies the"
               " draw stood opposite each other -- see"
               " `drivers.wand_threshold_and_flanked`",
    # **Two item dailies the board stopped arranging, and a rule that
    # proves both where a draw cannot reach.** Both went newly silent in
    # the wide sweep at `6db0db008`, both report `usable=True` on a fresh
    # board at every seed, and the clause each needs is an arrangement
    # rather than a state: an ally standing where a flank exists, and a
    # miss by the caster in melee against a creature still on its feet.
    #
    # `scripts/CLAUDE.md`'s rule for exactly this -- *"ask whether a
    # driver proves the row where a draw cannot move it ... if so the
    # entry is a statement about the board and belongs in `KNOWN_SILENT`
    # with the oscillation named"*. `drivers.flank_teleport_and_riposte`
    # stages both and carries four assertions and two plants.
    #
    # Named here rather than added to `silent_refs`, which may shrink and
    # never grow: a baseline entry would record these as debt, and what
    # moved is the hand the board deals. #1411.
    "i1271p1": "teleports to a square from which it and an ALLY flank the"
               " target; the board's allies are wherever the draw stood"
               " them -- see `drivers.flank_teleport_and_riposte`",
    "i1437p1": "ripostes a melee MISS by the caster, which the board"
               " arranges only when the provocation happens to miss --"
               " see `drivers.flank_teleport_and_riposte`",
    # **`i3037x1` pays only while its weapon is in the OFF hand, and the
    # board deals one weapon.** *"While you wield this weapon in your off
    # hand, you gain an item bonus to AC against opportunity attacks"* --
    # so `gear.off` is None here and the gate is correctly False.
    #
    # It is **newly** silent on purpose: the row used to lay the bonus for
    # any wielder, because `equipment._base_for` matched `onto` against
    # `Weapon.ref` and no caller could name the off hand at all -- the
    # commonest two-weapon hand this tree deals is two of the SAME ref,
    # where that match takes the main hand every time. So a gate would
    # have been False forever and the row over-applied instead. Camille's
    # ruling on `#1492` settled which way to fix it:
    #
    #   "we should be tracking what hand items are in. But for this
    #    specific item, it should only be dealt for `f173`
    #    loadouts, so that it is in the offhand."
    #
    # `drivers.off_hand_item` is the proof and stages the hard case -- two
    # identical refs -- measuring that the item lands in the main hand
    # with no selector and pays nothing there, and lands in the off hand
    # with `onto="off"` and pays its enhancement. Two plants, both red.
    # #1492.
    # **The pool this row picks from is the OPPOSITION's arcane attack
    # powers, and the board's enemies hold none.** Measured on
    # `audit.board("m6272a0", 1)`: its seven enemies hold 17 attack
    # powers between them and **0** carry `Keyword.ARCANE`. So the row
    # runs, finds nothing to be made proof against, and correctly does
    # nothing.
    #
    # **It oscillates with the draw**, which is said outright because
    # `scripts/CLAUDE.md` asks for it: a board that deals a wizard or a
    # sorcerer gives it a pool and it fires. `drivers.proof_against_a_power`
    # is the proof where no draw can move it -- it stages 0, 2 and 6
    # arcane attack powers opposite the creature and asserts 0, 2 and the
    # printed ceiling of 4. Do not delete this entry on the strength of
    # one green draw. #1517.
    "m6272a0": "is made proof against the OPPOSITION's arcane attack "
               "powers and the board's enemies hold none -- 17 attack "
               "powers, 0 arcane, measured. Oscillates with the draw; "
               "drivers.proof_against_a_power is the proof. #1517",
    # **`f1962` needs a SECOND feat, and the board deals one.** Its clause
    # is *"when you use the cf:cleric-templar-f0 power of a domain for
    # which you have the domain feat"*, so the bonus is keyed on a
    # `Domain` feat the character also holds. Measured on
    # `audit.board("f1962", 1)`:
    #
    #     feats held            1   -- f1962 itself
    #     Domain feats held     0
    #     cf:cleric-templar-f0 known   yes
    #
    # So the trigger is reachable and the body returns before laying
    # anything. That is an excuse about the *board* and not about the row,
    # which is the distinction `scripts/CLAUDE.md` draws -- and the thing
    # that makes it one rather than a bug filed as one is
    # `drivers.domain_at_wills`, which stages the second feat and asserts
    # the +2 lands on the four at-wills that domain names, **nothing** on
    # another domain's, and nothing on an unrelated power. It also stages
    # two domain feats and asserts only the chosen one pays, which is the
    # arm a plant found missing. #1481.
    "f1962": "is keyed on a Domain feat the character also holds and the "
             "board deals exactly one feat -- f1962 itself, 0 Domain, "
             "measured. drivers.domain_at_wills is the proof. #1481",
    # **`f3292` needs two things the board withholds, both measured.**
    # Its clause is *"when you use your p1217, you can spend 1 power point
    # to gain combat advantage ... against one enemy adjacent to the target
    # object or square"*, and on `audit.board("f3292", 1)`:
    #
    #   * the caster **does** hold `p1217` -- so that half is not the gap --
    #   * it has **no `PowerPoints` component at all**, so
    #     `c.spend_points(1)` returns 0 and the row correctly declines;
    #   * and nothing on a board emits `Aimed`, because no board action
    #     aims at a square.
    #
    # Both are properties of the harness rather than of the row, which is
    # what makes this an excuse about the *board* -- the distinction
    # `scripts/CLAUDE.md` draws. `#1411` is the board gap for the first.
    #
    # `drivers.aimed_square` is the proof and stages exactly what the board
    # cannot: points in the pool and an `Aimed` at a square with one enemy
    # beside it. Twelve arms, four plants, each red on its own arm --
    # including the one that matters here, laying the grant on every enemy
    # instead of the chosen one.
    #
    # It does **not** oscillate with the draw: the missing `PowerPoints` is
    # structural, not a hand the dealer sometimes gives. Delete this entry
    # when the board grants a feat's holder its class resources.
    "f3292": "spends a power point it has not got -- the board hands a "
             "feat's holder no `PowerPoints` at all, and nothing on a "
             "board emits `Aimed`, so the trigger never fires either. "
             "drivers.aimed_square stages both and is the proof. #1411",
    "i3037x1": "pays only while its weapon is in the off hand, and the "
               "board deals one weapon, so `gear.off` is None and the "
               "gate is correctly False. drivers.off_hand_item stages a "
               "two-weapon hand and is the proof. #1492",
    # A theme's first features. `drivers.themes_start` poses each one. #2011.
    "x7_1008f0": "temporary hit points of half the hero's level, and the board"
                 " is level 1. drivers.themes_start plays it at level 2.",
    "x7_915f0a": "the beast's own attack, and the board gives it to the hero."
                 " drivers.themes_start has the beast use it.",
    "x7_999f0": "calls no familiar beside another companion, and the board's"
                " hero has one. drivers.themes_start plays it without.",
    "i2730p1": "swaps a ranged basic for a ranged at-will, and the board's"
               " fighter seldom holds one -- see SOMETIMES."
               " drivers.swing_replaced hands one over and is the proof.",
    "i2413x1": "the card forbids a tremorsense bypass and there is no "
               "bypass: `query.sees_through` reads `sees_invisible` and "
               "`truesight*` only, so tremorsense finds no hidden "
               "creature with or without this armour. "
               "drivers.tremorsense_does_not_see_through_a_hide is the "
               "proof, with truesight as the control. #1501",
    # **Two cards printed inside another item's card, which this board
    # cannot pose.** `i3569p1:slide` and `i3569p1:pull` are the minor
    # actions two of that egg's seven printed varieties grant, declared
    # under coined refs on Camille's ruling (`#1484`, `#1494`). Each
    # finds its parent's zone by owner and label -- the parent lays it
    # with `label=c.ref` -- and the board lays no egg, so both return on
    # their first line.
    #
    # Nothing is wrong with either row and nothing about the board needs
    # changing: a granted row whose subject is a zone its parent laid
    # cannot be exercised by a harness that arms rows one at a time.
    #
    # `drivers.egg_granted_minor` is the proof, which is the condition
    # `scripts/CLAUDE.md` sets before a silent row may be recorded as
    # known. It uses the parent to lay the zone, grants each variety's
    # own action and measures both: the slide moves a slowed creature and
    # leaves an unslowed one, and the pull drags one four squares out two
    # closer while a creature one square from the centre falls prone
    # *instead* of moving. Six plants, all red. #1495.
    #
    # `i526p1` a few lines down is the same shape and the precedent --
    # *"reshapes a wall the caster cast; the board lays no wall"* -- so
    # this is an existing category rather than a new excuse.
    "i3569p1:slide": "a minor action printed inside the egg's own card; "
                     "it finds the parent's zone by label and the board "
                     "lays no egg -- drivers.egg_granted_minor is the "
                     "proof. #1495",
    "i3569p1:pull": "the other variety's granted minor action, silent "
                    "here for the same reason and proved by the same "
                    "rule. #1495",
    # **A feat whose whole effect is a second racial pick**, settled when
    # the character is built. `f604` prints *"select a new elemental
    # manifestation"*, and `chargen.MORE_MANIFESTATIONS` plus
    # `RaceLine.granted(extra=)` is where that happens -- the hand is
    # already dealt by the time a `Cast` opens, so the body has nothing
    # to do.
    #
    # Measured: `RaceLine.granted` for `r33` deals one manifestation
    # without the feat and two with it, out of a thirteen-row list.
    #
    # It keeps a marker for the other half of its card -- adopting one
    # manifestation instead of the other at a rest -- so this entry is
    # about the half that landed.
    #
    # `drivers.a_second_elemental_manifestation` is the proof and
    # measures the pick both ways, plus `f1848`'s payout for holding
    # two.
    # **A feat whose Requirement the board deliberately cannot pose.**
    # `f1709b` is *"you use `cf:artificer-f2`, but your familiar is the
    # origin square for the effect"*, so it refuses without an active
    # familiar -- and the companion pose above is gated on
    # `declared.cls`, which is `""` on all 2,536 feats. That gate is not
    # an oversight: widening it was tried and swept at corpus scale,
    # measured **+11 rows and -4**, and the four regressions are
    # triggered rows that must NOT have a companion already standing.
    # The long comment at the pose says so in full.
    #
    # So this is the board's measured limit rather than anything about
    # the row, and the proof lives where it can stage one:
    # `drivers.familiar_origin` poses an active familiar, puts every ally
    # outside the caster's own Close burst 5, and shows the heal landing
    # on one of them -- which it cannot do unless the origin moved. It
    # also plants the mechanism out and goes red.
    # **A feat whose whole effect is a header field read by the dealer.**
    # `f3616` prints *"choose one `c466` attack power of your level or
    # lower. You gain that power"*, and that is `Power.power_choice`,
    # which `chargen.loadout` reads -- so the hand is already dealt by
    # the time a `Cast` opens and the body is a docstring. Exactly the
    # position `f2618` and `f3548` are in above, for the same reason.
    #
    # Measured rather than assumed: a level-6 rogue is dealt 34 powers
    # and **no** assassin attack power, and 35 with the feat including
    # exactly one. `drivers.bought_power` is the proof and plants the
    # reader out.
    #
    # Its printed cost -- one fewer vial of assassin poison at an
    # extended rest -- is a resource nothing counts, so the row is
    # stronger than its card by that much. Recorded on `#1453`; it
    # carries no marker because `lint.py` refuses `dropped=` on a row
    # whose body does nothing, which is `f604`'s case.
    # **A feat whose whole effect reads what the BUILD recorded.**
    # `f1120` rewrites the ability a borrowed power attacks with, and
    # which powers were borrowed is `option:<feat>:<power>` on
    # `Build.choices` -- written by `chargen.power_swap` for the three
    # feats declaring `Swap.pool == "multiclass"`, which are themselves
    # `KNOWN_SILENT` above for the same kind of reason.
    #
    # The board poses neither the feat nor a recorded pick, so the row
    # reads SILENT for the harness's reason. `drivers.borrowed_ability`
    # stages both and measures all three arms -- feat and record, feat
    # alone, record alone. #1457.
    # **A row whose target is a wall the caster already cast.** `i526p1`
    # is *"reshape one existing wall effect that you cast"*, and the
    # board lays a zone of the caster's own but no **wall** -- the row
    # correctly reaches for nothing and reports SILENT for the harness's
    # reason.
    #
    # **Not posed, deliberately.** A wall writes into `Grid.blocking`,
    # so putting one on every board would change what every other row
    # can reach -- a far larger change than the floor and the poison
    # dose above, which are facts nothing in the movement path reads.
    # `drivers.reshaped_wall` lays one and measures the reshape, the
    # blocking moving with it, and a water wall staying passable. #1462.
    "p14561:grow": "reshapes the wall `p14561` leaves; the board lays no wall "
                   "-- see `drivers.missing_clauses`",
    "i526p1": "reshapes a wall the caster cast; the board lays no wall "
              "and one would change every row's pathing -- see "
              "`drivers.reshaped_wall`",
    "f3616": "buys an attack power at build time; nothing to do on a "
             "board -- see `drivers.bought_power`, and #1453 for the "
             "vial count its cost needs",
    "f1709b": "needs an active familiar, which the board cannot pose for "
              "a feat -- see the companion gate's +11/-4 measurement and "
              "`drivers.familiar_origin` for the proof",
    "f604": "deals a second racial pick at build time; nothing to do on "
            "a board -- see `drivers.a_second_elemental_manifestation`, "
            "and #1446 for its rest-time half",
    # **Two feats whose whole effect is which skill powers a character
    # may choose**, which is settled when the hand is dealt.
    #
    # `f2618` buys one extra utility slot out of the pool the
    # character's training opens; `f3548` widens that pool to five named
    # skills *"as if you were trained"*. Both are `Power.skill_powers`
    # header fields read by `chargen.loadout`, and neither has anything
    # to do on a board -- the hand is already in hand by the time a
    # `Cast` opens.
    #
    # Measured rather than assumed: `loadout` deals 49 powers to a
    # level-10 fighter, 50 with `f2618`, and with `f3548` the same 49
    # with a nature skill power in place of a fighter one. So the effect
    # is real and is entirely upstream of the board.
    #
    # **Not given a body to make them observable.** `f2441`'s precedent
    # -- `c.grant_row` on what the swap drew -- does not transfer:
    # `loadout` adds to a slot *count* rather than naming one power as
    # the feat's, and `f3548` has nothing to hand over at all. Teaching
    # the dealer to name one would be bookkeeping invented for the
    # harness.
    #
    # `drivers.a_feat_widens_the_skill_power_pool` is the proof and
    # measures the hand both ways for each.
    "f2580": "swaps a human's bonus at-will for a skill power dealt with the hand -- "
             "see `drivers.a_human_swaps_the_bonus_at_will`",
    "f2618": "buys an extra skill-power slot at deal time; nothing to do "
             "on a board -- see `drivers.a_feat_widens_the_skill_power_pool`",
    "f3548": "widens which skill powers may be chosen at deal time; "
             "nothing to do on a board -- see "
             "`drivers.a_feat_widens_the_skill_power_pool`",
    # **A weapon that splits in two, on a board that hands it a
    # greataxe.** `i2011p1` prints *"split the weapon into two identical
    # weapons, one in your primary hand and one in your off-hand"*, so
    # **the row** refuses a two-handed one. Not the verb: `f1237` prints
    # the opposite about the same mechanism -- a two-handed spiked chain
    # counting as both hands -- so one facility cannot hold both
    # readings and the card is what decides.
    #
    # Measured rather than assumed. The board attaches this item to
    # `w3612`, a two-handed greataxe -- `Weapon.item == "i2011"` on that
    # object and on nothing else -- so `c.my_weapon()` answers the axe
    # and the row correctly does nothing. The printed item is a
    # one-handed weapon; a splittable two-hander is not a case that
    # exists in print.
    #
    # `drivers.a_weapon_splits_into_two` is the proof and stages a
    # one-hander by hand, both directions, with the two-handed refusal
    # as its own arm.
    "i2011p1": "splits a one-handed weapon; the board attaches this item "
               "to a two-handed greataxe -- see "
               "`drivers.a_weapon_splits_into_two`",
    # **The three multiclass swap feats, on a board that deals no
    # multiclass.** Each one's whole effect is granting the power
    # `chargen.power_swap` drew from the class the character multiclassed
    # into, read back with `c.chosen_options`. The audit board deals no
    # multiclass, so nothing was recorded and there is nothing to grant.
    #
    # `drivers.multiclassed_into` is the proof and drives the whole chain
    # on a stocked hand: the outgoing augmentable at-will goes back, the
    # incoming one is recorded against the feat, it comes from the
    # multiclass and not the character's own class, and it is augmentable
    # -- which no header could have said, since 56 of the 78 say it in
    # the body. Its control is the half that matters: with no multiclass
    # nothing is drawn and the outgoing card is **put back**.
    "f2697": "grants what the multiclass swap drew; the board deals no "
             "multiclass -- see `drivers.multiclassed_into`",
    "f2698": "grants what the multiclass swap drew; the board deals no "
             "multiclass -- see `drivers.multiclassed_into`",
    "f2732": "grants what the multiclass swap drew; the board deals no "
             "multiclass -- see `drivers.multiclassed_into`",
    # The same three words on the cards for an encounter, a utility and a daily
    # power. `drivers.trading_feats` stands up a hero with each. #2009.
    "f339": "as `f2697` -- see `drivers.trading_feats`",
    "f340": "as `f2697` -- see `drivers.trading_feats`",
    "f341": "as `f2697` -- see `drivers.trading_feats`",
    # **An item row that banks power points, on a board with no pool to
    # bank from.** `i1980p1`'s whole Effect is moving 1 or 2 points out of
    # the character's pool into the orb, and `PowerPoints.spend` on an
    # empty pool moves nothing, so it fires 48 times and does nothing.
    #
    # The pool is empty because the row is an **item block**: the board
    # fields a fallback class for one, and it is not a psionic class, so
    # the creature has no `PowerPoints` at all. The sibling class rows
    # that move points -- `p2638`, `p11118` -- are dealt to psionic
    # characters and fire here normally, which is what tells this apart
    # from a broken row.
    #
    # `drivers.points_banked` is the proof: it stocks a pool, runs this
    # row's own body, and asserts the points leave the pool, the store is
    # announced attributably, it survives `refresh` and it ends with
    # `turns.extended_rest`. A statement about the board, not the row.
    "i1980p1": "an item row banking power points; the board's fallback "
               "class has no pool -- see `drivers.points_banked`",
    # Its sibling, for the same reason one step on: this one *spends* a
    # banked point to cover an augment, and nothing banked any -- the
    # board has no pool, so `c.store_points` put nothing in the orb and
    # the printed Requirement ("at least 1 power point stored inside the
    # orb") is correctly unmet. `drivers.points_banked` drives both the
    # banking and the payer it lays.
    "i1980p2": "spends a banked point, and the board's fallback class has "
               "no pool to have banked one -- see `drivers.points_banked`",
    # **No entry for `i1371p1` any more, and the board is why rather than
    # the row.** It carried one for the whole of `#1402`: the trap pose had
    # exactly one call site, at the top of `_provoke`, and `_provoke` is
    # not entered for a row that fires through the ordinary path --
    # instrumented at `_pose_a_trap called: 0` over a whole audit of that
    # ref. The pose is in `_pose` now, where the other poses are, and the
    # row emits `SkillCheck` and disables the trap.
    #
    # Kept as a note rather than deleted outright, because the second half
    # of that fix is the part a reader will not guess: moving the pose
    # alone changed **nothing**. `printed_trap` draws on `attack` and
    # `damage` and says nothing about a countermeasure, so the posed trap
    # arrived with no skill and no DC -- 501 of 631 printed traps have
    # none -- and every row asking how to disarm one still returned on its
    # first guard. `_pose_a_countermeasure` is the other half.
    #
    # `drivers.disable_a_trap` still proves the row where no board can
    # move it, which is why this was safe to excuse for as long as it was.
    # **The board provokes its all-missed `PowerResolved` with a BASIC
    # ATTACK, and a basic attack has no use to hand back.** `#1143`.
    #
    # The row is *"you miss every target with an attack using this
    # crossbow -> you do not expend the use"*, and its body is one line:
    # `c.restore_use(c.trigger.power)`. Traced on the board the audit
    # builds, the ref it is handed is **`rba`**:
    #
    #     restore_use calls (ref, times before, result)
    #       ('rba', 0, False)
    #       ('rba', 0, False)
    #
    # `rba` is the ranged basic attack -- a pseudo-ref, not a row in
    # `Powers`, so `powers.times('rba')` is 0 by construction and
    # `restore_use` returns False on exactly the branch that is the
    # printed Requirement. A correct row reports silent.
    #
    # **`#901`'s pose exists, matches, and does not reach this.**
    # `_restores_the_resolved("i1676p1")` is True and `_SPEND_FOR_REAL` is
    # set around `_provoke_passes` -- but the provoking calls traced through
    # `_use` are real powers with `spend=False`, and the one that actually
    # fires this trigger is the basic attack, which never goes through
    # `_use` at all. So lifting the spend cannot help: there is no use to
    # lift. The other row that pose was built for, `i3271p1`, fires **0**
    # times and is in `never_refs`.
    #
    # **Pre-existing, and newly visible rather than newly broken.** It sat
    # in `never_refs` -- never fired, so never asked -- until `#1114` made
    # four feats drawable and the changed draw gave it a board that fires
    # it. `never_refs` to `silent_refs` is never-fired to fired-and-silent,
    # which is strictly toward observability; the newly-silent check reads
    # membership of one list and so reports it as a regression. Nothing
    # about the row changed.
    # **`i1676p1` was here and `#1233` retired it.** The entry argued that
    # posing it "needs an all-missed resolution from a real power the
    # caster has spent", and the board had none -- its `PowerResolved`
    # came from a basic attack, whose `rba` pseudo-ref has no use to
    # restore. A dealt character now carries two consumables whose blocks
    # are real spendable rows, so the board has exactly that. Verified by
    # the event rather than by the count: it emits `UseRestored`.
    # **This row's premise is two things at once and the board poses one.**
    # It triggers on the caster becoming bloodied, and pays only if an enemy
    # is carrying a shroud *at that instant*. A shroud exists only after
    # `p9400` has been used, `p9400` is not one of this row's `_siblings`,
    # and nothing on the board uses it before `_provoke` wounds the caster.
    #
    # **It was green until #907, and that is the whole reason it is here.**
    # A module dict keyed on `id(c.world)` outlived its board, so a recycled
    # address made `p9400` return before installing its spend-watch and left
    # an unspent shroud lying about for this row to find. So its green
    # verdicts were bought by a bug -- `fired` read 24, 13, 23, 10, 1 across
    # ten calls in one process -- and fixing the bug made the row honestly
    # silent rather than newly broken. Nothing about the row changed.
    #
    # Proven by posing the premise by hand, on the board the audit builds:
    #
    #     no shroud, body run   nothing laid        (what the board poses)
    #     shroud laid on a foe  'f1788 damage+4'    the printed bonus
    #
    # So SILENT is a statement about the board. Posing it properly is board
    # work -- a pass that uses a class at-will *before* provoking, which is
    # #816's neighbourhood -- and not a fault in this row.
    # **Both of these were green for the wrong reason until #364**, which is
    # the only interesting thing about them. Each prints a condition on the
    # *ally* it heals or helps, and `candidates` used to put the caster in
    # its own ally list -- so the row acted on itself, the board poses a
    # bloodied caster, and the effect landed and counted. Excluding the
    # caster is what the cards say and it is what made them honest.
    #
    # Neither row is wrong. Proven by posing the precondition the board does
    # not:
    #
    #     m1585a6  ally bloodied to 67/202 -> Healed, ally 67 -> 82 (+15,
    #              which is the printed number)
    #     m5592a5  ally given a save-ends effect -> SavingThrow(actor=2,
    #              against='e42[probe: slowed, save ends]',
    #              granted_via='m5592a5')
    #
    # **`m1585a6` is gone from this list and `m5592a5` was never blocked by
    # what this note said.** #856 called the gap "the board's sibling is
    # always at full health", and it was half right:
    #
    # * the board **does** wound its ally -- a cleric spawned at half hit
    #   points -- but only for a caster with a class. A monster row's only
    #   ally is a second of its own kind, spawned full, and gets none of the
    #   states the board poses on a character's ally. That is what is now
    #   posed, per row, in `board`.
    # * `m5592a5` wants a save-ends effect on the ally, and `board` has laid
    #   one on the cleric ally since before this entry was written -- so the
    #   reason recorded here was never the live one. It is left on the list
    #   with its own cause, which is the same one: a monster row does not get
    #   that cleric.
    "m5592a5": ("grants a save to an ally carrying a save-ends effect; its "
                "only ally is a copy of itself, which carries none. Proven "
                "to roll one when it does"),
    # Summons one of two creatures, chosen by which school benefit the
    # character holds (Camille's ruling, 2026-10-21, #826). It fires 48
    # times and returns on its first gate, because **this board's wizard is
    # an arcanist/sha-ir build**: it holds `cf:wizard-arcanist-f0*` and
    # `cf:wizard-sha-ir-f*` and no `cf:wizard-mage-f4s*` at all, so neither
    # arm of the branch can be reached.
    #
    # So SILENT here is a statement about the board and not about the row.
    # The row is proved by `drivers.school_summon` instead, which grants the
    # feature and asserts through the body: necromancy summons `x10_27`,
    # nethermancy `x10_28`, neither summons nothing, and the level-19
    # `x10_29` never arrives. Planted by collapsing the branch to one
    # creature -- red on the nethermancy arm and on the negative control.
    #
    # **The general fix is a pose, not more entries like this one.** A knob
    # granting the `cf:`/feat ref a row gates on would reach this and
    # `i3036p1` (which returns unless the wearer holds `f650b`, and the
    # moved draw means this board's character does not) and every other row
    # whose gate is "do I hold this". It moves verdicts in bulk, so it is
    # not a change to make beside content work.
    # **Restored, and the retirement was the mistake rather than this.**
    # `#1233` deleted this entry because the row fired, which it did --
    # and it fired because the carried blocks had moved the wizard's draw
    # onto a build whose school benefit reaches the branch. Three commits
    # later the draw moved again and the row went silent, so the entry is
    # **true** and oscillates with the hand rather than with the row.
    #
    # Kept rather than argued with because the row is proved somewhere
    # that does not depend on a draw: `drivers.school_summon` runs its
    # body directly, 4 assertions, and names both creatures it can
    # summon. An excuse for a row with a driver behind it is a statement
    # about the board, which is what this list is for.
    # **The board essentially cannot stow one.** `i465x1` stows only an
    # alchemical item that goes on a weapon -- six of the 193 in the
    # consumable pool -- and a dealt hand is two items, so the chance is
    # about 6%. Measured over 26 classes x 3 seeds: **0 of 78 hands** held
    # one, so the Property stows nothing and this row fires and finds the
    # slot empty.
    #
    # Proved where a draw cannot move it: `drivers.stowed_item` stows
    # `i469` -- the first of the card's own two named examples -- by hand
    # and asserts the coating is applied, the item consumed and the slot
    # emptied, with a control for nothing stowed. #1233.
    # **`i3324p1`'s entry is gone, and every clause of it was false.** It
    # said *"the two are audited on separate boards -- `i3324x1` is level
    # 10, so `audit.board` does not grant it here"*. Measured on the
    # board: `i3324x1` **is** in `Powers.known`, `arm_traits` fires it
    # because it is `action=NONE`, and the slot is loaded on **7 of 12**
    # seeds -- the variable is whether the dealt hand holds an alchemical
    # item cheap enough for the Property's level gate, not whether the
    # Property is granted.
    #
    # The row really was silent when the entry was written, for a reason
    # the entry never names: its body called `c.use_stored` with a bare
    # `on=`, and `NO_TARGET` + `Cast._who` meant the verb returned False
    # before reading the slot. So this was an excuse covering a bug --
    # `an_audit_excuse_can_be_covering_a_bug` -- and the excuse is what
    # kept the bug from being read as one.
    #
    # It is **not** the `p13984` oscillation above: `_attempts` walks a
    # fixed 8 seeds, so a seeded draw makes this deterministic rather
    # than lucky, and seeds 1, 3 and 4 each load the slot.
    "i465p1": "stows only a weapon coating, 6 of 193 in the pool, and a"
              " dealt hand is two items -- 0 of 78 hands held one. Proved"
              " in drivers.stowed_item instead",
    "p13984": "its branch needs a cf:wizard-mage-f4s3/s4 school benefit and"
              " this board's wizard is usually an arcanist/sha-ir build --"
              " it fires on a draw that happens to land one, so this entry"
              " oscillates. Proved in drivers.school_summon instead",
    # **The third of the `p13984` shape, and the cleanest case of it yet
    # measured.** This row's own first line is
    # `if c.chosen_option("cf:warlord-marshal-f3") != "cf:warlord-marshal-f3":
    # return` -- it is one of three forks under a single ref (`#1296`,
    # Camille's "Do A"), so it does nothing at all unless the draw picked
    # *this* fork. The oscillation is therefore in the row's own gate rather
    # than anywhere in this instrument.
    #
    # Measured across five consecutive whole-corpus runs, which is why it is
    # being excused rather than chased:
    #
    #     baseline 14d0f927b   silent
    #     sweep 1              fires
    #     sweep 2              silent
    #     sweep 3              fires
    #     sweep 4              silent
    #
    # Alternating every time, on batches that touched neither the row nor
    # `chargen`. Acting on any single one of those readings would have
    # deleted an excuse on Monday and restored it on Wednesday, which is the
    # cost `scripts/CLAUDE.md` names for exactly this trap.
    #
    # Proved where a draw cannot move it: `drivers.the_marshals_two_choices`
    # asserts `chargen.deal_build_option(None, FORK)` returns this very ref
    # as the **fixed** answer, so a board with no stream sees the marshal as
    # it always was. An excuse for a row with a driver behind it is a
    # statement about the board, which is what this list is for. #1410.
    # **No entry for `cf:warlord-marshal-f3`, and the reason is that this
    # list has two states and the row has three.** One was added in
    # `4892bd0f` and taken out again here. Six consecutive whole-corpus
    # runs, alternating every time:
    #
    #     baseline silent | s1 fires | s2 silent | s3 fires | s4 silent |
    #     s5 fires
    #
    # An excuse is right on the silent trees and reports `OUTGROWN` on the
    # firing ones; no excuse is right on the firing trees and reports
    # "newly silent" on the others. **Either choice reddens half the
    # time**, and a check that cannot pass is the thing
    # `scripts/CLAUDE.md` forbids outright -- so the baseline records what
    # is true today and the oscillation is written down instead.
    #
    # It is not a row fault: its own first line is
    # `if c.chosen_option("cf:warlord-marshal-f3") != ...: return`, one of
    # three forks under a single ref (`#1296`), so the draw decides. And it
    # is proved where a draw cannot move it --
    # `drivers.the_marshals_two_choices` asserts this ref is the *fixed*
    # answer, 8 assertions. What is missing is a third state here, which is
    # the same gap as the `never` bucket having no report at all.
    # **The two rows #703 wrote, and the board cannot pose either.** Both
    # answer a `DamageRolled` -- `c.trigger` is `None` when the auditor
    # fires them, so `c.reroll_faces` is handed no event and there is
    # nothing to reroll. Measured: firing each body on the board emits no
    # `DamageRolled` at all.
    #
    # Each also gates on a property of *the blow* rather than of itself, so
    # even a posed roll has to be of the right shape: `p16373` wants an
    # arcane attack power, `i1756p1` a melee weapon attack. Proved working
    # in `drivers.reroll_after` instead -- 12 assertions, with the gates
    # plant-tested in both directions over 250 boards each.
    "p16373": "answers a DamageRolled the board never poses, and gates on"
              " the blow being arcane -- proved in drivers.reroll_after",
    # **The third of the family, and its cause is one step along from the
    # two above.** Those answer a `DamageRolled` the auditor never poses at
    # all. This one is posed -- `reroll_faces` is reached **66 times** on
    # one audit -- and still pays nothing, because of what the roll
    # carries:
    #
    #     roll is None   62 of 66      rerolled a die   2 of 66
    #
    # `audit.LOADED` pins the die at 20, so nearly every hit is a critical,
    # and a critical **maximises every face instead of rolling one** --
    # `_roll_damage_dice` returns `None` and `reroll_faces` returns 0 by
    # its own documented contract. The two rolls that did carry dice were
    # rerolled, so the verb works and the board is what cannot show it.
    #
    # Not fixed with an event, deliberately. `Rerolled` is scoped to the
    # d20 on purpose -- its docstring says the damage rerolls "are not
    # among them on purpose" -- so announcing one here would widen an
    # event against its own stated design to move one row off this list.
    # The family's evidence is `drivers.reroll_after`, which is where the
    # weapon-dice assertion for this row went. #835.
    "i1761p1": "answers a DamageRolled the board poses only as a critical,"
               " which maximises the faces and leaves no roll to redo"
               " (62 of 66) -- proved in drivers.reroll_after",
    "i1756p1": "answers a DamageRolled the board never poses, and gates on"
               " a melee weapon attack -- proved in drivers.reroll_after",
    # `p10044` was excused here -- "an interrupt on taking damage, and the
    # board poses no incoming blow" -- and the premise is **false now**.
    # Measured across its own attempt: **10 `DamageRolled` events**, the
    # board having gained ongoing-damage poses since the excuse was
    # written. So the entry is removed rather than reworded: its stated
    # reason is the thing that expired.
    #
    # **But it is not this list that proves the row works, and the
    # difference matters.** The event that makes it un-silent is a `TempHP`
    # from a sibling racial trait on the same board, not its own
    # `c.set_damage_faces` -- the attribution question #690 and #697 are
    # about. What proves the clause is `drivers.pinned_die`, which the old
    # entry already pointed at: every face of an incoming 4d8 set to 1, a
    # blow the caster is *dealing* left alone, and both halves plant red.
    #
    # So the row is covered either way, and by the instrument that can
    # actually see it. Losing the excuse loses nothing.
    # **`p10044` is back on this list, and the reason is measured rather
    # than inherited.** The note above removed its old entry because the
    # stated premise ("the board poses no incoming blow") had expired, and
    # observed that what made it un-silent was a *sibling racial trait's*
    # `TempHP` rather than its own clause. `#914` re-rolled two races, that
    # sibling left the board, and the row went silent -- so it never
    # regressed; it stopped being credited for somebody else's event.
    #
    # Instrumenting the verb across its own attempt, 48 calls:
    #
    #     DamageRolled with roll=None     48 of 48
    #     with a reprice recipe            0 of 48
    #
    # So there are no dice to rewrite and `c.set_damage_faces` returns 0 by
    # its own documented contract. Identical cause to `i1761p1` three
    # entries up -- `LOADED` pins the die at 20, so the board's blows are
    # criticals, and a critical maximises the faces instead of rolling
    # them.
    #
    # **The announcement half was still a real gap and is fixed**, not
    # excused: the verb edited `ev.amount` in place and said nothing, so
    # the row would have reported silent even on a board that did give it
    # dice. `DiceRewritten` is that moment and `drivers.pinned_die`
    # asserts it fires exactly once naming this row. #1067.
    "p10044": "sets the faces of an incoming blow, and the board poses only"
              " criticals, which maximise the faces and leave no roll to"
              " set (48 of 48) -- proved in drivers.pinned_die",
    "i3036p1": "returns early unless the wearer knows f650b, and the draw"
               " stopped dealing it between 81f5229a1 and 00429a9e4 -- #783",
    # `i1676p1` and `i3271p1` were excused here and are **not any more**: the
    # board spends for real while provoking them, so both emit `UseRestored`
    # and fire. #901, closed with the measurement. The history is worth the
    # four lines, because the excuse was wrong once before it was right:
    #
    # * it first said the board "poses no all-missed `PowerResolved`". It
    #   poses one -- instrumenting `c.restore_use` showed four reaches with a
    #   real ref off `c.trigger.power`. #899 measured that;
    # * the real cause was one line further in. `dsl.use` calls
    #   `powers.note_use` only inside its `if spend:` branch, so with the
    #   board's deliberate `spend=False` the use was never recorded,
    #   `powers.times(ref)` was 0, and `c.restore_use` returned False on
    #   exactly the branch that **is** the printed Requirement. Both rows were
    #   correct and had nothing to hand back.
    #
    # `_restores_the_resolved` is the gate that lifts the spend for these two
    # and nothing else; `_use` holds why that is a wrapper and not a flip.
    # "You bloody an enemy with an attack that uses **the augmented
    # weapon**", and the gate is written now that `Bloodied.weapon` exists
    # (#653). Two separate board facts keep it quiet, both measured:
    #
    # * the board puts a **different** item on the weapon. It equips the
    #   item under test through `chargen.magic_for`, and the character
    #   already holds `w3612` with `item='i1159'` from its own kit -- so
    #   `c.my_weapon()` answers None and the gate cannot pass whatever the
    #   blow does. #699.
    # * ~~the blow that bloodies is a **rider's**~~ -- **fixed, and this
    #   half of the excuse is retired.** It read `Bloodied(source=1,
    #   power='f274', weapon='')`, because a rider is a row of its own with
    #   no weapon keyword and stamped nothing. The swing now stamps
    #   `AttackResult.weapon` and every rider inside the attack inherits
    #   it, so a bloodying rider carries the weapon. #698.
    #
    #   Kept in the note rather than deleted: an excuse that quietly loses
    #   a premise is an excuse nobody can re-check, and this one still
    #   stands on the **first** premise alone.
    #
    # Driven by hand: with `i1688` put on the weapon in hand,
    # `c.my_weapon()` answers it and the row's gate reads the right ref.
    # The row is strictly narrower than it was -- it used to heal on any
    # bloodying this wielder did, which was wider than the card.
    # **Both premises are now gone and the entry with them.** The rider half
    # went in #698 when the swing started stamping `AttackResult.weapon`;
    # the first half -- "the board's weapon carries another item" -- was
    # #699, and the board lays the item under test on the weapon now even
    # when chargen already dealt a magic one. The hand-driven proof recorded
    # above (*"with `i1688` put on the weapon in hand, `c.my_weapon()`
    # answers it"*) is what the board does by itself.
    # "When you use your shifter racial power, the power's benefits extend to
    # one ally wielding a weapon affected by your `cf:artificer-f0s0`." Three
    # board facts have to line up at once and the board gives none of them:
    #
    # * the caster must be an **artificer of a shifter race** -- the prereq
    #   pairs a class with `p2483`/`p2484`, so the row needs a creature
    #   holding one race's power and another class's feature;
    # * an **ally** must be carrying the banked charge, which takes a
    #   `ShortRested` the board never emits;
    # * and the trigger must name one of those two powers. The row refuses
    #   any other `PowerUsed` on purpose -- neither branch is a safe default
    #   when the card says "the power's benefits" and there are two powers --
    #   so it fires and returns, which is this bucket.
    #
    # **Driven by hand, which is what this dict is for.**
    # `drivers.artificer_charge` rests the artificer, puts the charge in an
    # ally's hand, uses `p2483` and asserts all three of the lent holds, then
    # asserts they end when the ally spends the +2. #679.
    "f3044": "needs an artificer of a shifter race, a rest, and an ally"
             " carrying the charge; the board emits no ShortRested",
    # **Two entries were here and both excuses were false**, which is worth
    # keeping where the next excuse gets written rather than in a commit
    # message.
    #
    # `f635b` read "needs an ally to roll a social check; the board never
    # does", and said of `f608b` beside it that it "is on the silent list
    # for the same reason". `_rolls_checks` has rolled seventeen skills for
    # an ally since it was written -- the board posed it every time. What
    # the harness could not see was the **reroll**: `DID_SOMETHING` had no
    # `Rerolled`, so a row whose whole output is a changed number emitted
    # nothing it recognised. Admitting the event moved 105 rows out of the
    # silent set across `--calls 'c.reroll_'`, these two among them. #700.
    #
    # The lesson is the shape and not the rows: **an excuse that names a
    # board limitation has to be checked against the harness**, and this one
    # was argued from the card. Both of them were written by reading what
    # the row needed and never by grepping `audit.py` for the pass that
    # provides it.
    # ------------------------------------------------------------------
    # **`f1028` was here and `#663` retired it, which nobody noticed.** The
    # entry read "needs one named weapon; chargen dealt another from its
    # group" -- true when it was written, and the hand probe it records is
    # still the right reading of the row. What changed is the harness: the
    # third `_attempts` axis arms the weapon a row's **body** names, and
    # `f1028`'s body names `w3594` outright. So the board holds it now, the
    # gate passes, and `c.reshape_area` lays its aiming.
    #
    # Measured both ways before removing it, because the obvious suspect was
    # today's `Rerolled` admission crediting it for somebody else's reroll:
    # with those two events taken back out, `f1028` is still credited. The
    # #663 axis is what does it.
    #
    # The entry survived the change that killed it because `--calls` is
    # scoped: the commit that added the axis measured the four rows the
    # issue named and this one was not among them. An excuse is only
    # re-examined when something puts its row back in scope.
    # Its printed Requirement is an obscured square to vanish from, and the
    # board is lit everywhere -- so the row correctly declines. Enforcing
    # the Requirement is what made it silent; before the light model it was
    # offered at-will with the Requirement ignored, which was the wrong
    # trade. The dummy posing a darkened square would retire this (#437).
    "m6534a5": "needs an obscured square to vanish from; the board is lit",
    # Requires its own square to be dim or dark before it teleports, and
    # the board is lit everywhere -- so the row correctly declines and does
    # nothing. Written against `c.unlit`; the alternative was leaving the
    # Requirement unwritten, which would teleport her from anywhere.
    # Lends a nearby ally's senses, and the board fields this creature
    # alone -- so there is no ally to lend one and the row correctly does
    # nothing. Written against `c.has_sense` and right; the guess that
    # preceded it granted both senses unconditionally, which this list
    # would also have hidden. The real fix is the configurable dummy
    # posing an ally that has a sense (#437), not a wider board.
    "m4736a4": "lends an ally's senses; the board fields it alone",
    # Two minions whose whole trait is a 20-square tether to the block they
    # are fielded beside, found by `Ident.ref` because the sentence names a
    # creature and the name is not ours to write. The board fields each
    # alone, so there is no anchor and the rows correctly lay nothing: the
    # printed restriction is *conditional on the parent being present*, and
    # a tether to where the minion happens to stand would be a restriction
    # the card does not impose. Same board limit as `m4736a4` above and the
    # same fix -- a board that can pose the companion block (#437). #512.
    # **A two-mode card whose every branch needs a state the board cannot
    # pose**, and the entry exists because `#1637` stopped crediting it
    # with the board's own events. Measured: offered **48** times and
    # *neither* body runs once -- `body` 0, `body_alt` 0 -- so what it
    # used to be green on was the whole fight from `Encounter.start()`.
    #
    # Not a broken row, which is the test `scripts/CLAUDE.md` sets for
    # putting an entry here rather than deleting one: `drivers.second_mode`
    # builds a board that poses *"dominated and a save can end it"* and
    # holds **10 of 10** on it, including that the saving throw is the
    # row's own and that an unendable domination does not spend the card.
    # So this is a statement about the board.
    #
    # The board gap is `#437`'s, like the four entries below: a dummy that
    # can pose a printed Requirement. Here it would have to dominate the
    # caster with something a save can end.
    "p16497": "both printed modes need a save-endable domination; the board poses neither",
    "m5481a0": "tethers to the block it is fielded beside; the board fields it alone",
    "m5482a0": "tethers to the block it is fielded beside; the board fields it alone",
    # Its printed benefit holds only "while you're not wearing heavy armor",
    # and the board deals this character heavy armour -- so the row correctly
    # lays nothing. `f3722` is silent for the same sentence and the same
    # reason, and has been carried in `silent_refs` without one written down;
    # this is the entry that records it for both.
    #
    # Before #471 this row was `todo=` with an empty body, so it was *refused*
    # rather than silent, and the baseline never had to say anything about it.
    # Writing the clause is what made it visible, which is the right
    # direction. The dummy posing a character in light armour would retire
    # both entries (#437).
    # **Measured both ways before being excused here**, because an excuse
    # that blames the board is how a real bug hides. The board's barbarian
    # is dealt DEX 15, a modifier of exactly **+2**, and the card is "shift
    # your Dexterity modifier squares instead of 2" -- so at +2 it grants
    # nothing and the row returning is correct, not inert. Raised to DEX 18
    # on the same board it lays `f1878 moves move:shift +2` and emits
    # `EffectApplied`, gated to `cf:barbarian-f1s3` and refusing another
    # row's shift.
    #
    # The first probe of this read `Mods` and found nothing, which looked
    # like a dead row: `c.extend_every` delegates to `extend_move`, which
    # lays an **Effect** under the reserved `MOVE_KIND` key. Checking the
    # wrong store is the same trap as excusing without a measurement.
    "f1878": "shifts its Dexterity modifier instead of 2; the board's"
             " barbarian is dealt a modifier of exactly 2, so the card"
             " grants nothing",
    "f1873": "holds only out of heavy armour; the board deals heavy armour",
    # **Four shield rows, and the same shape as `f1873` above.** Each lays
    # its bonus only when a shield is held -- "your shield bonus also
    # applies to Fortitude", "to Will", "forgo the shield bonus for +1
    # damage", "the target gains the shield's bonuses and you lose them" --
    # and the board's fighter chassis carries none, so the rows correctly
    # lay nothing.
    #
    # All four were `todo=("query.shield_bonus()",)` with empty bodies
    # until the number became readable, so they were *refused* rather than
    # silent and the baseline never had to mention them. Writing the clause
    # is what made them visible, which is the right direction -- the same
    # note `f1873` carries.
    #
    # `drivers.shield_bonuses` is the cover: it sets the kind directly and
    # also proves a `chargen.spawn` character keeps it, which is the half
    # that was being flattened. A dummy posing a shield-bearer would retire
    # all four entries (#437), as it would `f1873`.
    # **The ranger's picks and the two aspect lists under them.** Ten rows
    # that moved out of `todo=` and `defect=` together, and every one of
    # them is silent here for a reason about this board rather than about
    # itself. `drivers.extra_picks` is the cover and proves all ten
    # against a dealt character, where a draw cannot move them.
    #
    # The eight `one additional X` rows have **no body at all**, and
    # correctly: the whole of what they do is add a pick to a fork, which
    # `chargen.EXTRA_PICKS` does before any row runs. They were `todo=`
    # before, so they were *refused* and the baseline never had to
    # mention them -- which is the same direction `f1873` and the four
    # shield rows record, and the right one.
    #
    # The two lists they add to grant their chosen powers, and grant
    # nothing here because the board already handed the character every
    # sibling of the row under test: all eight aspects are in the hand
    # before the body runs, so `c.grant_row` has nothing to add. A dummy
    # posing a ranger that holds only the feature would retire both, as
    # `#437` would the shield rows.
    "cf:ranger-hunter-f4": "adds a pick to another row's fork; the pick is"
                           " chargen's and this row has no body",
    "cf:ranger-hunter-f7": "adds a pick to another row's fork; the pick is"
                           " chargen's and this row has no body",
    "cf:ranger-hunter-f9": "adds a pick to another row's fork; the pick is"
                           " chargen's and this row has no body",
    "cf:ranger-hunter-f13": "adds a pick to another row's fork; the pick is"
                            " chargen's and this row has no body",
    "cf:ranger-scout-f5": "adds a pick to another row's fork; the pick is"
                          " chargen's and this row has no body",
    "cf:ranger-scout-f7": "adds a pick to another row's fork; the pick is"
                          " chargen's and this row has no body",
    "cf:ranger-scout-f8": "adds a pick to another row's fork; the pick is"
                          " chargen's and this row has no body",
    "cf:ranger-scout-f11": "adds a pick to another row's fork; the pick is"
                           " chargen's and this row has no body",
    "cf:ranger-hunter-f19": "grants the aspects it dealt; the board hands"
                            " the character all eight before the body runs",
    # **The three the hunter is given at 1st level**, and the board's
    # reason once more rather than a new one: all three are level 0, so
    # `loadout` hands over every level-0 power of the class before any
    # body runs and `c.grant_row` has nothing to add. Measured on this
    # row's own board -- all three are in `Powers.known` already.
    # `drivers.hunter_three` proves the grant against a dealt hunter,
    # which is what the board cannot show. It carried `defect=` until
    # `#1287` on the ground that its spec lists no powers; the spec does
    # not, the page does, and all three are imported.
    "cf:ranger-hunter-f1": "grants the three it was given; they are level"
                           " 0, so the board's ranger holds them already",
    "cf:ranger-scout-f16": "grants the aspects it dealt; the board hands"
                           " the character all eight before the body runs",
    # **The one rung of eleven that is silent, and for the board's
    # reason.** The other ten grant powers the board's wizard does not
    # already hold; the cantrips are level 0, so `loadout` hands them
    # over with the rest of the hand before any body runs and
    # `c.grant_row` has nothing to add. Its ten siblings fire, which is
    # what says the recovered list works. `drivers.mage_ladder` proves
    # this one against a dealt mage.
    "cf:wizard-mage-f12": "grants the cantrips it dealt; they are level 0,"
                          " so the board's wizard holds them already",
    # **The stances, the tricks and the bladesinger's cantrips**, which
    # are the same two reasons once more. Every recovered family here is
    # level 0 -- that is what makes it a family a character is *given*
    # rather than drawing -- so `loadout` hands the whole list over with
    # the rest of the hand and the granting body has nothing to add. The
    # rungs above them have no body at all, for `EXTRA_PICKS`' reason.
    # `drivers.extra_picks` proves all nine against a dealt character at
    # each level of each printed ladder.
    "cf:fighter-knight-f22": "grants the stances it dealt; they are level"
                             " 0, so the board's fighter holds them already",
    "cf:fighter-slayer-f18": "grants the stances it dealt; they are level"
                             " 0, so the board's fighter holds them already",
    "cf:rogue-thief-f22": "grants the tricks it dealt; they are level 0, so"
                          " the board's rogue holds them already",
    "cf:wizard-bladesinger-f1": "grants the cantrips it dealt; they are"
                                " level 0, so the board's wizard holds them"
                                " already",
    # **The bladespells, and the board's reason is sharper than `-f1`'s.**
    # These six are *excluded* from the generic wizard at-will pool by
    # keyword, so unlike the cantrips the board's wizard would not hold
    # them by accident -- it holds them because `board` grants every option
    # of the row under test, so all six land and `c.grant_row` has nothing
    # to add. `drivers.bladespells` proves the fork against a dealt
    # bladesinger, where exactly three arrive and the grant is real.
    "cf:wizard-bladesinger-f5": "grants the bladespells its own fork dealt;"
                                " the board hands the row under test every"
                                " option, so all six are already held",
    # **A trigger-arm pointer, which has no body by design.** `-f16` widens
    # the bladespells' printed trigger to a miss, and a trigger is header
    # data on the row that owns it -- so the work is six
    # `on=(BLADESPELL, BLADESPELL_MISSED)` headers plus
    # `_bladespell_missed`, which asks about this ref. `implemented_in=`
    # cannot say that: `lint.py` requires the named row's *body* to ask
    # `c.feat`, and here the reader is the predicate beside it. #553 is why
    # that guard exists and it is right; this is the case it does not fit.
    # `drivers.miss_bladespell` proves both arms and plants the gate.
    # **Five entries deleted here on 2026-11-13, and a note so the next
    # reader does not re-add them.** `cf:ranger-hunter-f20`,
    # `cf:ranger-scout-f17`, `cf:wizard-arcanist-f0`,
    # `cf:wizard-arcanist-f0s4` and `f1788` were all reported OUTGROWN by
    # the first wide sweep in 28 commits: every one does something on the
    # board its excuse said it could not reach.
    #
    # Each argument had become false rather than merely unlucky. Two said
    # *"the board's ranger holds all five knacks already"* -- it does not;
    # one said the board carries no save-ends effect of the caster's own
    # -- it does; one said the wizard holds no encounter attack to pay
    # with; and `f1788`'s said the board never lands a shroud before the
    # caster is bloodied.
    #
    # **Checked against the oscillation trap before deleting**, which
    # `scripts/CLAUDE.md` is explicit about: a healed row is not always a
    # fixed row, and three entries have been deleted on a Monday and
    # restored on a Wednesday because the hand had moved. All five fire
    # in the wide sweep and in three separate narrow runs. If any comes
    # back, it belongs here with the oscillation named rather than as a
    # bare allowance.
    # **A cap with nothing to cap.** `cf:bard-skald-f1` sets a budget
    # across the class's daily attack powers, and the board's skald knows
    # **none** of them -- measured -- so `Powers.daily_cap` is written and
    # no row is ever refused by it. The cap itself is the row's whole
    # content, and `drivers.skald_dailies` grants two of one level and one
    # of another to prove both halves of the printed rule.
    "cf:bard-skald-f1": "caps the class's daily attack powers per day;"
                        " the board's skald is dealt none of them",
    # **No entry for `f1887` any more, and its premise was false by one
    # commit rather than stale by months.** It argued that this board
    # *"fields no companion at all"* and that `audit.board` *"deliberately
    # does not spawn one"*. The second half was always a statement about
    # spawning a **second** body -- the pose stamps the companion the
    # board already fielded -- and the first half stopped being true when
    # `#1411`'s companion gate began reading the row's **call** instead of
    # its class. The sweep reported it `OUTGROWN` on the next run.
    #
    # `drivers.sure_footed_near` is still the proof, and still the reason
    # excusing it was safe while the board could not field a spirit.
    # **Nothing to share on a board where every implement is plain.**
    # `cf:warlock-hexblade-f3` hands the pact weapon the implement's
    # enhancement, item and properties, and `chargen` deals plain
    # implements -- `Weapon.enhancement` 0, no `item` -- so
    # `c.shares_magic` correctly answers False and lays nothing. The
    # clause pays the moment the hexblade holds a magic implement.
    # `drivers.pact_magic` gives it one, and plants the other arm: a plain
    # implement must leave the weapon untouched rather than blanking it.
    "cf:warlock-hexblade-f3": "shares a magic implement's enhancement,"
                              " item and properties; everything chargen"
                              " deals is plain, so there is nothing to"
                              " share",
    # **The orb's two options each need something the board does not
    # supply**, measured three ways while writing `drivers.orb_mastery`:
    # `c.suffering()` is empty, so there is no save-ends effect of this
    # caster's to designate; `c.wis_mod` is **0** on the board's wizard, so
    # even with one the penalty would be 0 and `c.penalty` lays nothing;
    # and no effect of the caster's stands at `When.EOT` from a wizard
    # at-will, which is the second option's printed filter. The rule poses
    # all three and both options pay.
    "cf:wizard-arcanist-f0c1": "offers a save penalty or a longer clock;"
                               " the board has no save-ends effect of this"
                               " caster's, 0 Wisdom modifier, and no EOT"
                               " at-will effect",
    # **"Proficiency with improvised weapons" has nothing to permit on a
    # dealt character**, which is the ordinary case rather than a board
    # artefact: `chargen` hands a character weapons from its own printed
    # bands, so every weapon it holds is one it is already trained with and
    # `c.improvised` correctly re-states none of them. The clause pays the
    # moment the character picks up somebody else's axe, which no board
    # does. `drivers.improvised_weapon` plants exactly that weapon.
    "rt:r69-t2": "grants proficiency with weapons the character is NOT"
                 " trained with; a dealt hand holds none of those",
    "cf:wizard-bladesinger-f16": "widens the six bladespells' trigger to a"
                                 " miss; a trigger is header data, so the"
                                 " work is in their headers and this row is"
                                 " the pointer",
    # **`f3190` is the same shape and the reader is one layer out from a
    # header**: it widens `p16699`'s trigger to an at-will or encounter
    # arcane attack bought with an action point, and the widening lives in
    # that row's `Trigger` **predicate**
    # (`features/arcane._opened_by_f3190`). A predicate is handed
    # `(world, me, ev)` and has no `Cast`, so it asks `query.feats_of` --
    # and `lint._dangling_implementations` wants the literal
    # `c.feat("f3190")` in the named row's source before it will accept an
    # `implemented_in=`. So this is the honest pair rather than a pointer
    # with no reader. `drivers.arcane_defiling` plants it: forcing the
    # predicate's `f3190` arm False stops the feature firing on an
    # action-point encounter attack. #1652.
    "f3190": "widens p16699's trigger to an action-point at-will or"
             " encounter; the reader is that row's trigger predicate, which"
             " has no Cast to ask c.feat with",
    # **`f3083` is the bladesinger shape one layer down, and `implemented_in=`
    # genuinely cannot express it.** Its clause is written into
    # `marks._slide_on_the_mark`, the single helper every divine sanction goes
    # through -- **22 call sites across nine files** -- so there is no one row
    # to point at: `lint._dangling_implementations` requires the *named* row's
    # own source to carry the literal `c.feat("f3083")`, and naming all 22
    # callers would be 22 pointers at bodies that do not carry the clause.
    # The honest pair is a plainly declared row plus this entry, which is what
    # `cf:wizard-bladesinger-f16` above already does.
    #
    # Proven on a board rather than argued: with the feat held, firing
    # `f2128b` slides all four adjacent marked enemies 1 square
    # (`ForcedMove`, `Moved kind_='slide'`); without it none moves; one marked
    # from 3 squares away is not slid. The row itself arms nothing by design.
    #
    # One sanction is missed and it is pre-existing: `p11049`
    # (`paladin/level_2_sa.py:84`) lays its mark with a bare `c.mark()`
    # instead of going through the helper. #1412.
    "f3083": "the clause is in `marks._slide_on_the_mark`, the one door all 22"
             " sanction call sites use, so no single row can be named in"
             " `implemented_in=`; the row itself arms nothing",
    "cf:fighter-knight-f10": "adds a pick to another row's fork; the pick is"
                             " chargen's and this row has no body",
    "cf:fighter-slayer-f6": "adds a pick to another row's fork; the pick is"
                            " chargen's and this row has no body",
    "cf:rogue-thief-f7": "adds a pick to another row's fork; the pick is"
                         " chargen's and this row has no body",
    "cf:rogue-thief-f9": "adds a pick to another row's fork; the pick is"
                         " chargen's and this row has no body",
    "cf:rogue-thief-f15": "adds a pick to another row's fork; the pick is"
                          " chargen's and this row has no body",
    "cf:fighter-knight-f16": "adds a pick to another row's fork; the pick"
                             " is chargen's and this row has no body",
    "cf:fighter-slayer-f11": "adds a pick to another row's fork; the pick"
                             " is chargen's and this row has no body",
    # **The forks themselves, where the board already holds what they
    # deal.** Same reason as the recovered lists above: these grant from
    # a family the hand carries, so the grant is a no-op here. Each is
    # proved against a dealt character by a rule that a draw cannot move
    # -- `drivers.extra_picks` for the two knack forks,
    # `drivers.sentinel_season` for the season.
    # **The recipes, the vials and the three book rungs**, which are the
    # same shape once more: everything these six cards do happens in
    # chargen, before any body runs, so each body is `pass` and correctly
    # so. `drivers.recipes_and_spellbook` proves all six against a dealt
    # character at every level of each printed ladder, with a control
    # that tells "gives nothing back" from "gives everything back".
    "cf:assassin-executioner-f3": "the recipes and the vial are dealt by"
                                  " chargen; this row has no body",
    "cf:assassin-executioner-f9": "the recipe and the vial are dealt by"
                                  " chargen; this row has no body",
    "cf:assassin-executioner-f13": "the recipe and the vial are dealt by"
                                   " chargen; this row has no body",
    "cf:wizard-bladesinger-f2": "the two powers and their daily usage are"
                                " dealt by chargen; this row has no body",
    "cf:wizard-bladesinger-f11": "the two powers and their daily usage are"
                                 " dealt by chargen; this row has no body",
    "cf:wizard-bladesinger-f14": "the two powers and their daily usage are"
                                 " dealt by chargen; this row has no body",
    # **Silent BECAUSE the fix landed**, which is the direction worth
    # naming. Its body grants the bonus feat it was dealt, and
    # `chargen.WAIVED_FEATS` now puts that feat in the hand during the
    # build -- which is the only moment a proficiency can reach the gear
    # -- so by the time the body runs there is nothing left to grant.
    # `drivers.waived_feat` proves the chain against a dealt character
    # and `drivers.executioner_guild` proves the grant itself on a
    # character the feat has been taken away from.
    # Its training is chargen's -- `chargen.FEATURE_TRAINS` -- and the
    # one clause left is the story runner's, so the body has nothing to
    # do in a fight. `drivers.feature_trains` proves the training.
    # **`f2624` has no body because neither half of it happens in a
    # fight.** The implement is a `BUILD_OPTIONS` pick that
    # `chargen.proficiency` arms, and its thirteen printed properties are
    # laid by `equipment.superior_properties` when `turns.arm_traits`
    # runs -- so by the time a `Cast` exists there is nothing left to do.
    # The same shape as the proficiency feats above and
    # `cf:wizard-bladesinger-f11` beside them.
    #
    # Not an excuse standing on its own: `drivers.superior_properties`
    # holds 16 arms over the real thing, including the one the printed
    # scope line is about -- the riders pay through **that** implement
    # and not another -- and three plants that red it. Earlier in this
    # row's life a `KNOWN_SILENT` entry here would have been covering a
    # real no-op: `shielding` laid nothing at all for several probes
    # because its `c.bonus` had no `on=`. The driver is what tells those
    # two states apart.
    "f2624": "its implement is dealt by chargen and the thirteen printed"
             " properties are laid at arming by"
             " equipment.superior_properties; the body has nothing to do."
             " drivers.superior_properties is the proof",
    "cf:rogue-thief-f4": "its extra trained skill is dealt by chargen; the"
                         " clause left is the story runner's",
    "cf:assassin-executioner-f5": "grants the bonus feat it dealt; chargen"
                                  " already put it in the hand",
    "cf:druid-protector-f2": "grants the attunements it dealt; they are"
                             " level 0, so the board's druid holds them"
                             " already",
    "cf:druid-sentinel-f13": "grants the options it dealt; the board's"
                             " druid holds them already",
    # The pact weapon's six options have no body at all: the weapon is
    # dealt by `chargen.PACT_BLADE`, which is the whole of their effect.
    # `drivers.pact_weapon` proves all six.
    "cf:warlock-hexblade-f3s0": "the weapon is dealt by chargen; this"
                                " option has no body",
    "cf:warlock-hexblade-f3s1": "the weapon is dealt by chargen; this"
                                " option has no body",
    "cf:warlock-hexblade-f3s2": "the weapon is dealt by chargen; this"
                                " option has no body",
    "cf:warlock-hexblade-f3s3": "the weapon is dealt by chargen; this"
                                " option has no body",
    "cf:warlock-hexblade-f3s4": "the weapon is dealt by chargen; this"
                                " option has no body",
    "cf:warlock-hexblade-f3s5": "the weapon is dealt by chargen; this"
                                " option has no body",
    "f1741": "applies a shield bonus; the board's fighter holds no shield",
    "f2860": "applies a shield bonus; the board's fighter holds no shield",
    "f949": "trades a shield bonus away; the board's fighter holds none",
    "i3207p1": "hands a shield's bonuses over; the board holds no shield",
    # `i1101x1` goes through `items.weapon._longer_range`, which writes
    # `range_short` and `range_long` straight onto the carried copy and
    # still announces nothing -- the one writer `WeaponChanged` has not
    # been threaded into. The honest fix is the same as the one that
    # worked here: give that helper the event, or promote it the way
    # `_gains_property` was promoted. It is not a board gap.
    "i1101x1": "lengthens a weapon's range through a writer that still announces nothing",
    # **Silent because its work is other rows'**, which is #553's shape and
    # the first row to land in this list through `Effect.by` (#580). Its
    # whole content is ending the oath hold `p3069` laid and spending
    # `p3069` again -- so the effect that appears belongs to `p3069`, whose
    # ref the effect now carries, and crediting `f2164b` for it was the
    # wholesale window being generous. The row is right; the observable is
    # somebody else's.
    "f2164b": "its clause is implemented by p3069, whose ref the effect now "
              "carries -- #553",
    # **Nineteen rows, and the same shape as `f1873` and the four above for
    # the third time -- so the shape is worth naming rather than re-deriving.**
    #
    # Every one of these was a marked row with an empty body at the last
    # full sweep, so it was *refused in play* and the baseline said nothing
    # about it. The wave of verb families and the eight-agent fan-out wrote
    # the clauses; writing them is what made these visible. Checked one by
    # one against the old sweep in a worktree at `227e2b0`: 14 were `TODO`
    # there and 5 fired, and none of the 19 was silent. So this is not a
    # regression, it is the cost of finishing rows, pointed the right way.
    #
    # **What they have in common is the finding worth keeping.** The harness
    # judges a row by five observables -- damage, a condition, movement, an
    # effect, healing. These rows pay in currencies that are none of those:
    # a surge pool, a power point, a weapon property, a weapon's range, an
    # initiative slot, a granted row, a `Note`. So the audit's definition of
    # "does something" has a blind spot that **widens every time a verb
    # family lands that writes to a pool or to gear instead of announcing an
    # event**, and three waves in a row have paid into it. That is an
    # argument for teaching the harness those currencies, not for a longer
    # list; filed so the list does not become the answer.
    #
    # Build-gated class-feature legs: `chargen` deals one build and each leg
    # checks its own, so four of the five always decline, and the one that
    # matches hands over a row -- which the log does not see either.
    # Its four siblings came off this list when `#1429` gave each arm a
    # header `on_leg` gate: `_class_of_leg` reads the same field, so the
    # board poses each on its own leg and four of the five fire. This one
    # still does not, and the excuse is kept because it is now a claim
    # about this arm rather than about the build that was dealt.
    "cf:monk-f0s0": "its clause needs more than its own leg being posed",
    # Pools. Both guards are deliberate and documented in the rows: a full
    # pool must not be raised, and `f3769`'s check comes first precisely so
    # a full pool does not cost a use of the row for nothing.
    # **`f131`'s excuse is GONE.** It read: "raises the surge pool; a
    # surge ceiling is not an observable and the board starts full". The
    # row calls `c.regain_surge`, which emits `SurgeRegained` since
    # `#1410`, so it emits `(Note, SurgeRegained)` and `audit` reported it
    # `OUTGROWN`. `f3769` below carries the same shape for power points
    # and is left in place as the control -- it calls no surge verb and is
    # still quiet in the same run.
    "f3769": "trades a use for a power point; the board's pool starts at its maximum",
    # Gear writes, which edit the per-character `replace(w)` copy rather
    # than announcing anything.
    # Boards that cannot pose the condition the card names. Each row's own
    # docstring says so, and `i1470p1`'s says the oil does nothing to an
    # enemy without the sense -- the card being odd, not the row wrong.
    "f3235": "needs a cursed enemy to fall with the pact leg's use already spent",
    "i1470p1": "hides from blindsight; the board fields no enemy that has it",
    # The same tome card at six other levels, all written to charge the
    # same printed price. `i744p1` has refused on this board since it was
    # written; the others refused only once they started charging, and a row
    # that declines because the cost cannot be paid is the card working, not
    # a row doing nothing. The borrowable set is also empty for the
    # summoning and lightning ones -- see `i2717p1`'s docstring.
    #
    # **Six of these eight are gone, and the one sentence they shared was
    # right.** It read: the board is a fighter, so the bearer holds no
    # wizard row at all and the price cannot be paid -- *"and the second
    # axis of `_attempts` cannot fix it, because posing the row differently
    # does not deal it a different class"*. True, and the answer was not a
    # pose: `board` lends the bearer a few of that class's dailies, for the
    # rows that ask. `i744p1`, `i1098p1`, `i1461p1`, `i2895p1`, `i2899p1`
    # and `i2900p1` all pay the price and act. #705.
    #
    # **The two below are re-stated, because the reason they shared is now
    # false for them.** The price *is* payable and cards *do* exist to
    # borrow -- measured per rung on each board:
    #
    #     i2717p1  rung 5: payable=2  borrowable=4
    #     i2898p1  rung 2: payable=1  borrowable=1
    #
    # So the refusal is further in than the class, and it is not the board
    # dealing the wrong one. Named as an unexplained observation rather
    # than given a reason I have not established, which is the shape
    # `m5466a2`'s entry had before #754 found its cause.
    "i2717p1": "borrows by keyword and still does nothing with the price "
               "payable and cards to borrow at the same rung -- measured, "
               "rung 5: payable=2 borrowable=4. Unexplained; not the class",
    "i2898p1": "borrows by keyword and still does nothing with the price "
               "payable and cards to borrow at the same rung -- measured, "
               "rung 2: payable=1 borrowable=1. Unexplained; not the class",
    # **`i3012p1` is deliberately NOT here, and that is the useful part.**
    # It was, and `audit.py` answered OUTGROWN on the next run: its price is
    # the widest of the seven -- a daily attack *or* utility -- so one of
    # the 48 dealt bearers holds a wizard daily it can pay with, and the row
    # lends a card and charges for it on the real `dsl.use` path. Which is
    # also the sharpest evidence the trade works outside the planted board.
    #
    # Not tomes: these two grant a *named* power rather than borrowing from
    # a set, and they charge the same printed price through
    # `implement_c._spend_unused`. Silent at every sweep since they were
    # written, and for the same reason as the six above -- now driven, which
    # is what moves them from unexplained to excused. #704.
    # **The standing-retype excuse is gone, and `_claimed` is why.** It read:
    # a retype lays a labelled effect and nothing else, the arming at
    # encounter start spends its own evidence, so the one event the row class
    # emits is subtracted as setup noise. True, and the cause was narrower
    # than "subtracted as noise" -- `c.deals` stamps a **keyed** label
    # (`deals:fire|implement|...`) rather than a ref, so `_claimed` could not
    # attribute it to anybody. Keyed labels are credited positionally inside
    # the row's own bounded slice now, and `i3343x1`, `i3147x1` and `i3170x1`
    # all do something. #710.
    #
    # `i2339x1` was named in the same group and did **not** heal, for an
    # unrelated reason worth not re-deriving: its body is gated on
    # `c.element()`, which is `None` on all eight seeds, so it correctly does
    # nothing on every board the harness can build. It stays on
    # `silent_refs`. #885.
    "m1526a2": "resets an adjacent sprung trap; the board fields none",
    "m6115a0": "lends its square to siblings of its own stock; the board fields it alone",
    # Sustains. Both narrow to holds whose printed cost is a minor, and the
    # harness fires each row on a fresh board, so nothing is being sustained.
    "i1964p1": "sustains one of its own minor-cost holds; a fresh board sustains nothing",
    "p14124": "sustains one of its own minor-cost holds; a fresh board sustains nothing",
    # **The reason here said "announces only a Note" and #899 falsified it.**
    # `c.restore_use` emits `UseRestored` now, which is in `DID_SOMETHING`,
    # so the announcement is no longer what stops this row being credited.
    #
    # The real cause, measured by wrapping the verb: it calls
    # `restore_use("cf:warlock-f1s4")` on all 48 attempts and the caster
    # **does not own that row** -- `ref in powers.all` is False -- so the
    # verb refuses before it reaches the spend question at all. The board
    # deals a character that is not a warlock on that pact leg.
    #
    # A different cause from `i1676p1`/`i3271p1` above, which *do* own their
    # ref and fail on `times() == 0` (#901). Worth keeping distinct: one is
    # "the board deals the wrong character", the other "the board never
    # spends".
    "i2318p1": "gives back a sibling's use the caster does not own, so the"
               " verb refuses before the spend question; the board deals no"
               " warlock on that pact leg",
    # An act at a count of its own. The board never comes round to that count.
    # `drivers.above_its_count` plays each in a fight. #2738.
    "m491a2": "acts at 10 above its initiative, which the board never comes to",
    "m494a1": "acts at 10 above its initiative, which the board never comes to",
    "m6117a1": "acts at 10 above its initiative, which the board never comes to",
    "m6558a2": "acts at 10 above its initiative, which the board never comes to",
    # Each played by `drivers.one_line_short`. #2737.
    "m6070a3": "halves what its victim deals, and no victim swings on this board",
    "m5833a3": "halves what its victim deals, and no victim swings on this board",
    "m3471a4": "says how m3471a2 is used while bloodied, and does nothing itself",
    "m3253a4": "waits for an attack with a save-ends effect, which no pose lands on it",
    # The initiative order is not one of the five observables.
    "m4448a4": "adds initiative slots; the order is not an observable",
    # Deliberately empty, and its docstring predicts this exact line:
    # "it will audit quiet, because there is nothing for a log to see".
    # Nothing in the engine refuses a charge by movement mode, so the
    # printed permission is already the rule. `m4005a4` is the precedent it
    # names.
    #
    # **It used to name `m5625a0` too, and that half is now wrong.** That
    # row's clause is "an enemy cannot enter its space by any means", and
    # the excuse argued collision already did it. Collision does not cover
    # a *phasing* enemy, which is the only case the clause is about, so the
    # row was silent because it was empty rather than because there was
    # nothing to do. `c.blocks_entry` is the verb and
    # `drivers.sealed_space` is the proof. This argument is still sound for
    # a charge by movement mode; it was not transferable.
    "m5303a0": "a printed permission the engine already allows; finished with an empty body",
    # Gives back the use of one named sibling row, and the harness fires
    # each row once on a fresh board -- so that sibling has never been
    # spent and there is nothing to give back. Driven by hand: with
    # `Powers.used["f960b"] = 1` the count goes back to 0.
    "f961b": "restores a sibling row nobody has spent on this board",
    # The five the magic item waves left. Each is a Requirement or a
    # trigger condition the board does not produce; none is a row fault.
    # The first four were driven by hand by the agent that wrote them and
    # reported working; `i3527p1` I read rather than drove, and its three
    # guards -- the kill, adjacency, and the target not being a minion --
    # are plainly what the card prints.
    "i2582p1": "escapes a grab; nothing on the board grabs the caster",
    "i3045p1": "cures surprised or unconscious; the board produces neither",
    "i608p1": "its Requirement is being marked, and nobody here marks",
    # **The relief is real and there is nothing here to relieve.** This
    # row clears a grab's `sustain_cost` and suspends the item's property,
    # and both were driven by hand: cost `minor` -> `None`, the hold
    # leaves `Effects.sustaining`, the property reads `suspended=True`.
    # What the board never produces is a **sustained grab laid by the
    # caster** -- `c.grab(sustain=)` arrived with `#1360` and only four
    # rows in the tree pass it, none of them dealt here. So the row finds
    # no hold to free and does nothing, correctly.
    "i2393p1": "needs a sustained grab of its own to relieve; the board"
               " lays none",
    # **A ONE-SQUARE zone with somebody standing in it**, which is the
    # board's limit rather than the row's. `p10278` lays its zone in the
    # square its target just vacated -- and the target was teleported out
    # of it, so nobody is inside at the end of the use. In play the zone's
    # own pull clause drags creatures in over the following round, which no
    # single use can show.
    #
    # Driven, so the row is proven where the board cannot reach it:
    # `drivers.granted_rows` stands a creature in the zone with
    # `movement.place`, throws it, puts it back and asks again -- a throw,
    # a refusal in the same round and a second throw in the next.
    "p10278c0": "needs a creature standing in a one-square zone whose own"
                " pull clause is what puts one there, over a round the"
                " board does not play; driven by drivers.granted_rows",
    "i3527p1": "wants an adjacent non-minion killed; the board's deaths are neither",
    # `i3036p1` was excused here -- "its bonus is f650b's, and the board's
    # wielder has no f650b" -- and the excuse has **outlived its subject**:
    # the row fires and lays an effect on this board now. Checked rather
    # than assumed, because `ConditionApplied, EffectApplied` on an item
    # power is also the signature of #579's false credit: hollowed, it is
    # credited with **nothing**, so the credit is the row's own. The list
    # may shrink and must never grow, so it goes.
    # Targets an undead creature and the board's dummies are not one.
    # Driven by hand against a real undead stat block: a healing surge
    # goes and the target takes that much radiant damage.
    "f1091b": "targets an undead creature; the board fields none",
    "m417a2": (
        "the same sentence as m135a3 -- it restores a destroyed undead minion, "
        "and the board has no dead ally. Verified by hand: with a felled m812 "
        "beside it the minion is healed to full and re-indexed in the square "
        "it fell in."
    ),
    "m3042a3": (
        "hands its allies a saving throw, and the only ally on the board "
        "carries nothing a save can end. Verified by hand: with a save-ends "
        "daze on that ally it rolls one at +5."
    ),
    "m3014a2": (
        "its whole content is opening opportunity windows, and the engine "
        "never decides what goes in one -- a controller answers. This board "
        "installs no policy, so the windows open and nobody swings. Verified "
        "by hand with policy.install: two windows, two opportunity attacks."
    ),
    "m3027a3": "unverified",
    "m4962a3": "unverified",
    "m3030a1": "unverified",
    # Takes one of six conditions off whoever it touches, and the creature
    # it gets aimed at here is carrying none of them -- the board's one
    # dazed ally is not in the pool this row is offered. Driven by hand:
    # aimed at a dazed fighter the daze goes and nothing else does.
    "p7240": "removes a condition; the creature it is aimed at here has none",
    # Hands a healing surge back, and its printed target line is allies
    # with two surges or fewer. Everybody on this board is untouched, so
    # the row passes over every candidate. Driven by hand: an ally set to
    # one surge comes out of it with two.
    "p2861": "its printed target must be down to two surges; nobody here is",
    # Its printed content is a penalty to the next save against one of the
    # caster's own save-ends effects, and the caster has laid none: the
    # harness fires each row once on a fresh board, so nothing it cast is
    # still standing. Driven by hand with a save-ends effect on an enemy:
    # -2 to that effect's save alone, 0 to any other, and spent by the one
    # throw it is for.
    # Renamed from `cf:wizard-implement` when 45 class features moved to
    # the database's own `-fN` spelling. A stale key here is silent in the
    # worst way: the row reappears in the SILENT list and the excuse that
    # was argued for it is still sitting in the file, unread.
    # Escaping a grab, on a board where nothing is holding the caster.
    # Grabbing it in `board()` is not the answer -- `Condition.GRABBED`
    # cannot move, which would make every movement row on every other
    # creature report wrongly. Driven by hand: the grab ends and the
    # relation clears.
    "p1515": "needs to be grabbed; grabbing the caster would break every movement row",
    # Slides everyone carrying ongoing damage *from one named sibling row*.
    # The board's burn comes from the harness, not from that row, and
    # firing the sibling first would need the harness to know which rows
    # feed which -- which is the content's business, not its own.
    "m4869a4": "slides creatures burning from a named sibling row; the board's burn is its own",
    # Drains every creature the m467 is holding, and the board holds nobody
    # -- the grabs come from its own minor action, which the harness does
    # not take first. Driven by hand: two limbs on one creature deal 10
    # necrotic and the m467 is healed by the same amount.
    "m467a2": "drains what it is grabbing; the harness never makes it grab",
    # **The level-5 wave's eight, and six of them are `m467a2`'s family.** A row
    # whose target line reads "one creature grabbed by it" needs the grab that a
    # *sibling row on the same stat block* lays, and the harness fires each row
    # once on a fresh board -- so the sibling has never run. Nothing here is a
    # row fault and nothing is fixable by widening the board: making the caster
    # grab before every row would change what every other row on the board is
    # being tested against. Each card's target line was read to confirm the
    # dependency rather than inferred from the verdict.
    "m5602a4": "commands a conjuration; m5602a3 is what conjures one",
    # **The corpse-raisers, and the board has no corpse.** Four rows read
    # `c.fallen` -- the verb added because `c.within` and every other finder
    # ends in `alive` and so can never hand one over -- and the harness fields
    # a live ally at full health, which is the right board for the thousands
    # of rows that mean a living target and the wrong one for these. Not a row
    # fault and not fixable by widening the board the way `m4736a4`'s entry
    # describes: a corpse on the standing board would change what every
    # creature-counting row is tested against. The evidence is
    # `drivers.raises_the_fallen`, which kills the ally first and then watches
    # all four. `m135a3` carries the same reason further up this table.
    # The two that are not a sibling dependency, and each is a different gap.
    # `m3291a4` rerolls an attack roll, so fired alone there is no roll behind
    # it to reroll -- the row is correct and the harness offers it nothing.
    # `m1113a2` hands an ally an immediate save against a save-ends effect, and
    # the board's single ally is a copy of the caster carrying no such effect:
    # both halves of its target line are absent at once.
    "m3291a4": "rerolls an attack roll; fired alone there is no roll behind it",
    "m1113a2": "an ally saves against a save-ends effect; the board's ally "
               "carries none",
    # **The level-6 wave's seventeen.** Four families, each read off the card
    # rather than guessed from the verdict. Three more rows reported silent in
    # the same run and are **not** here, because they were row faults and are
    # fixed instead: `_revenge_bonus` and `m4120a4` snapshotted "who has hit me"
    # when the minor action was spent and returned early on an empty set, which
    # is the shape `m915a4` settled by asking at the moment of the swing.
    #
    # A sibling's grab, aura or earlier attack. The harness fires each row once
    # on a fresh board, so the sibling never ran -- `m467a2`'s family.
    # **This reason was wrong and is the kind of wrong that matters.** I wrote it
    # in round 7 as "m6655a0 has not laid one here", which reads as a board gap.
    # Driven since, with the aura laid first: the row *does* widen it, 1 to 3. It
    # is silent because resizing a zone **announces nothing** -- the radius is a
    # plain field that `Zones.refresh` re-reads, so there is no event for
    # `DID_SOMETHING` to recognise. **Both of those are gone**: `c.resize_aura`
    # mutates and emits `ZoneResized`, so the two rows that widened an aura are
    # credited for it rather than excused. #375.
    "m3637a4": "rerolls an attack roll; fired alone there is no roll behind it",
    "m3473a2": "lets m3473a1 ignore its own Requirement; nothing has attacked "
               "this creature yet when it is fired",
    # A rider the board has nobody to be. Its one ally is a copy of the caster
    # at full health, so it is never hurt, never undead and never a minion.
    "m6675a3": "heals an undead ally; the board's one ally is a copy of the caster",
    "m1531a2": "heals allies in a burst; the board's one ally is at full health",
    "m6343a3": "commands a minion plant ally; the board has neither",
    "m3184a2": "grants its rider concealment; the board sets up no rider",
    "m4032a2": "grants its rider a bonus; the board sets up no rider",
    # A target state the board does not produce. `_provoke` makes an attack, not
    # a condition of the harness's choosing.
    #
    # **Narrower than it was, and the three left are the narrowing.** #707
    # poses whatever `Target.conditions` declares, so every row whose target
    # *line* names a state is now served and 30 entries went with it. What
    # is left here restricts some other way: a **mark**, which is a relation
    # rather than a condition, and **ongoing damage**, which is an effect on
    # the victim and not in the condition set at all.
    "m3465a1": "ends a mark on itself; nobody here marks",
    "m1741a1": "affects only creatures taking ongoing poison; none are",
    "m3473a1": "affects only creatures taking ongoing poison; none are",
    # Terrain the board has none of. It is a bare grid by design -- two entries
    # already record that dressing it would cost every other row its legal shift.
    # **Round 8's fifteen, and three rows that looked like these and were not.**
    # `m5373a3`/`m5373a5` returned when the chooser aimed them at a creature their
    # target line forbids, where `_restricted_to` redirects to one in reach that
    # qualifies -- the settled answer across 112 rows. `m4400a2` gated on
    # `c.wielding`, which is false in every fight because `loader.py` gives every
    # stat block an empty `Gear()` (#366). All three fire now and are not here.
    #
    # A target state `_provoke` does not produce. It makes an attack; it does not
    # daze, immobilise, knock prone or bring anybody to dying.
    "m5825a4": "finishes a dying humanoid; nobody here is dying",
    # The board drops its own hero by killing them outright. It counted only
    # while a second blow on somebody already down was a second drop. #2414.
    "p5119": "heals its user out of dropping, and the board only kills outright;"
             " the driver rule drops_once plays it",
    # A sibling's grab. The harness fires each row once on a fresh board, so the
    # row that does the grabbing never ran -- `m467a2`'s family again.
    "m4645a2": "grabbed target only; nothing here is grabbed",
    # Terrain and geometry the bare grid does not have.
    "m3993a7": "requires being submerged in water; the board has none",
    "m4148a7": "requires being submerged in water; the board has none",
    # Driven by hand rather than assumed: the board seats this creature *adjacent*
    # to the single bloodied enemy, and the best square its three squares of
    # shifting can reach is also adjacent, so "move closer to a bloodied
    # creature" correctly has nowhere to go. The row is right and the geometry
    # gives it nothing to do.
    "m5373a4": "shifts closer to a bloodied creature; it starts adjacent to the "
               "only one",
    # **Round 9's sixteen, and one row that looked like these and was not.**
    # `m4296a1` returned when the chooser aimed it at a creature its target line
    # forbids; it redirects with `_restricted_to` now. It stayed here because
    # nothing on the board was slowed or immobilized for the redirect to find
    # -- **and that is no longer true**: #707 poses what the target line
    # declares, the row fires, and its entry is gone.
    #
    # A grab a sibling row lays, which the harness never runs. `m467a2`'s family,
    # now the largest of these groups by some distance.
    "m5128a4": "sustains a grab; there is none to sustain",
    # A target state `_provoke` does not produce. It makes an attack; it does not
    # slow, immobilise, stun or mark -- and where the row's *target line*
    # declares the state, #707's pose now does. These three ask about a state
    # **this creature itself** caused or is carrying, which no target filter
    # can express and so no pose can be read off.
    "m5738a2": "redirects to a creature it has already slowed; it has not",
    "m4508a4": "cures a mark on itself; nobody here marks",
    # An ally or a board state the single full-health copy of the caster cannot be.
    "m2785a3": "a bonus while a natural beast ally is near; the board's one ally "
               "is a copy of the caster",
    "m946a3": "its Requirement is no enemy within 3; the board starts them adjacent",
    # Concealment and cover the bare grid does not provide.
    "m3675a2": "requires cover; no terrain here grants any",
    # **Round 10's twelve.** Checked individually against the `_restricted_to`
    # trap first; none of them is that shape. `m822a4` looked like it -- it
    # returns when its target is not undead -- but its header is `EACH_ALLY`, so
    # the body runs once per ally and the return is correct filtering.
    #
    # A target state `_provoke` does not produce.
    "m5494a5": "needs a bloodied creature it has already clawed this turn",
    "m115865a2": "attacks a creature grabbed by it; nothing here is grabbed",
    "m2303a2": "attacks a creature grabbed by it; nothing here is grabbed",
    # Nothing in flight to reroll. Both are free actions answering a roll that,
    # fired alone, has not happened.
    "m3290a4": "rerolls an attack roll; fired alone there is none behind it",
    "m3645a4": "rerolls an attack roll; fired alone there is none behind it",
    # **Re-stated, because the recorded reason was wrong.** This said "the
    # board's one ally is at full health, so a heal lands on nobody who
    # needs it" -- and the body never asks about hit points at all. It opens
    # `if not c.is_kind("undead", on=c.target): return`, so what stops it is
    # the ally's **kind**, not its health, and wounding the copy (#856) does
    # nothing for it. Checked by reading the body rather than trusting the
    # note, after the health half of this board limit was closed and this row
    # stayed silent.
    # Terrain a bare grid has not got.
    # Round 11: the board carries `fire` and `object` scenery and nothing else, so
    # a row wanting a tree has none to find. `m115702a2` is the same cause.
    "m3787a2": "teleports beside a tree; the board has no tree scenery",
    "m5183a1": "teleports beside a tree; the board has no tree scenery",
    # **Round 11's twenty-eight, and the grab family is now most of them.** Sixteen
    # of the twenty-eight want a creature the stat block's *own sibling row* has
    # grabbed, and the harness fires each row once on a fresh board, so the grab
    # never happened. `m467a2` opened this family and it has grown every round --
    # at this rate it is the single biggest structural limit of the monster board,
    # and worth a line in #214 rather than more entries here if it keeps growing.
    "m6092a2": "attacks a humanoid it has grabbed; nothing here is grabbed",
    "m1982a2": "hits each creature it has grabbed; it has grabbed none",
    "m1982a3": "sustains a grab as a free action; there is none to sustain",
    "m6172a2": "attacks a creature it has grabbed; nothing here is grabbed",
    # An ally of a kind the board's one ally cannot be. It is a copy of the caster,
    # so a row wanting an ally of a *different* kind finds none -- checked rather
    # than assumed: both casters below read as `humanoid`, never undead or animate.
    "m5625a2": "slides an allied minion of one kind; the board spawns none",
    # A target state `_provoke` does not produce.
    # **Round 13's ten, over 507 rows at level 11.** Nine of the ten are the
    # same shape this section already records -- the printed target carries a
    # condition `_provoke` never applies -- and every one was driven by hand
    # with the state set before it was admitted here, so each is a row proven
    # to work rather than a row assumed to.
    "m115868a3": "needs a stunned enemy. Driven with one: 31 damage",
    "m1565a2": "restrains whoever stands in its own roots; the board grows "
               "none. Driven with them: restrains two creatures",
    "m1565a4": "blinks into one of its own root squares, and on the audit seed "
               "both are occupied -- a Large creature cannot fit. Genuinely "
               "board-blocked rather than target-blocked",
    "m4322a5": "its printed gate is \"if the summoned body is not adjacent or "
               "closer\", and the body appears in the caster's own space, so "
               "returning nothing is the card. Driven after the summon: the "
               "gate is what stops it",
    # **Round 14's five, over 376 rows at levels 11 and 12.** Four were the
    # grab-or-condition family; each was driven with the state set. Three of
    # those four are gone -- #707 poses the condition their target line
    # declares -- and the grab one is left, because a grab is a relation.
    "m5124a4": "affects a creature it is grabbing. Driven with the relation "
               "set: hits, 10 damage, shares its space, restrained save-ends "
               "with ongoing 10",
    # #375's family, and the clearest case of it yet: the row's whole effect
    # is two extra initiative slots, and `Encounter.extra_turn` / `_splice`
    # announce nothing, so there is no event for the audit to count. Driven,
    # the caster's slot count in `encounter.order` goes 3 -> 5. The row works;
    # a log-based instrument cannot see state changed by assignment.
    "m3932a6": "grants itself two extra turns, and extra_turn emits no event "
               "to see it by (#375). Driven: slot count 3 -> 5",
    # **Round 15's fifteen, over 647 rows at level 12.** Every one needs a
    # target in a state this board does not arrange, and every one was driven
    # by hand with that state set before it was admitted. Where the state is
    # named below it was established by that run; where it is not, the run
    # established only that the row does real work once the gate is met, and
    # the entry says no more than that.
    "m1155a2": "needs a target state the board never applies. Driven: it "
               "dominates",
    "m115876a5": "needs a target state the board never applies. Driven: it "
                 "emits ForcedMove and pulls",
    "m2550a5": "needs a target state the board never applies. Driven: it emits "
               "Healed",
    "m3313a3": "needs a target state the board never applies. Driven: it emits "
               "SavingThrow",
    "m1910a4": "moves a creature it has buried; nothing here is. Driven: the "
               "puppet moves",
    "m3275a1": "needs its own bond laid on the target first, which the board "
               "never does. Driven after the bond: it fires",
    "m4727a1": "the same card as m3275a1 at a second ref, and silent for the "
               "same reason -- its bond is never laid here",
    "m2011a3": "needs an adjacent corpse to inhabit, and nothing here is dead "
               "beside it. Driven with one: it fires, and so do the rows the "
               "possession then grants",
    # `m5235a1`'s entry was here and is **deleted**, not amended: #542 gave
    # every character `humanoid`, so the board now carries the type word its
    # target line asks for and the row fires. The entry argued "no creature
    # on this board carries that type word (#387)" and had driven the row by
    # hand with the word granted to prove it worked -- so it diagnosed this
    # exact fix and was waiting for it. `audit.py` reported it as an
    # outlived excuse the moment the default landed, which is the list
    # working as intended: an excuse that can be deleted is the test of a
    # real fix, where one that must be reworded is the test of a patch.
    # Not a target state: the caster's own.
    "m6192a5": "it stands up, and the board never knocks the caster down. "
               "Driven with prone set: emits ConditionEnded(prone)",
    # **Round 17's seven, and the last of the monster sweep.** The whole
    # corpus is declared at this point -- 13,432 of 13,432 -- and these are
    # the final rows the board cannot stage. Every one needs a target in a
    # state `_provoke` does not produce, and every one was driven by hand with
    # that state set before it was admitted.
    "m6162a3": "needs a dominated creature adjacent, which the board never "
               "arranges. Driven with one: shifts, then slides the thrall "
               "back to adjacent",
    # **The reach guard's one casualty, and it is the board.** #381 closed the
    # explicit-target arm of `dsl.use`, which used to let a granted swing
    # connect at any distance. This row nominates an enemy within 10 squares of
    # the *warlord* and has an *ally* swing at it, so it needs the ally in
    # reach -- and `board()` does not put it there. Driven both ways: with the
    # ally six squares off nothing is announced, with the ally beside the enemy
    # it announces AttackDeclared, AttackRolled and Hit.
    # Not a condition: a footprint. `movement.overrun` builds `under` from
    # `grid.occupant` filtered on `who != eid`, and both this harness's board
    # and `show.py`'s place foes *inside* a Gargantuan caster's 4x4 footprint,
    # so the grid answers with the caster at those squares and the trample
    # finds nobody to tread on. Walked four squares through two enemies and
    # ended standing on a third. The row moves, which is the half that can be
    # seen; it cannot be exercised here.
    # #366's family: the target must be wearing or wielding an item, and
    # `loader.spawn` gives every stat block an empty `Gear()`.
    "m3448a1": "targets a creature wielding a magic item; no monster carries gear",
    # **Named with the driver that proves it, not with an argument.** This
    # is the one excuse in here whose row is *fully written* and whose
    # silence is purely the board's: it wants a second creature of its own
    # kind, within 10 squares, **whose regeneration is currently off**, and
    # the harness fires each row once on a fresh board. `m5625a0` is why
    # this entry carries a pointer rather than a case -- that excuse argued
    # the clause was already true of every creature by collision, which was
    # wrong, and it sat here for months being wrong. #602.
    "m2068a3": "switches an ally's suppressed regeneration back on; the "
               "board has one of its kind and nothing suppressed. Proved by "
               "`drivers.regeneration_resumed`, with both controls",
    # The remaining four, each its own shape.
    "m3288a6": "rerolls an attack roll; fired alone there is none behind it",
    # Three on creatures #612 brought back. Each was fired on a board that has
    # what it asks for, and did what its card says.
    "m1091a4": "only takes a humanoid that m1091a0 has already afflicted",
    "m1091a5": "rerolls a roll made by a creature that m1091a0 has afflicted; "
               "nothing here is",
    "m2043a4": "heals itself and helps allies next to it; it is unhurt here "
               "and stands alone",
    # **Round 12's fifty-five, over 1,127 rows.** Nineteen are the grab family,
    # which has led every round since `m467a2` and is now unambiguously the
    # board's biggest structural limit -- a row wanting a creature its own sibling
    # has grabbed, fired alone on a fresh board.
    "m4014a1": "attacks or acts on a creature it has grabbed; nothing here is grabbed",
    # A target state `_provoke` does not produce. It makes an attack; it does not
    # daze, slow, immobilise, stun, knock prone or mark.
    "m6365a1": "its target must carry a condition the board never applies",
    "m1172a4": "its target must carry a condition the board never applies",
    "m1173a3": "its target must carry a condition the board never applies",
    "m5543a4": "its target must carry a condition the board never applies",
    "m5596a2": "its target must carry a condition the board never applies",
    "m3253a5": "its target must carry a condition the board never applies",
    # **Not board limits -- #375's family.** Each of these changes real state by
    # assigning a field or rolling a number, and emits nothing for a log-based
    # check to see: a second initiative, an extra turn, a change of form. The rows
    # work; the audit cannot watch them. Same cause as the aura resize above.
    # **Three of this family's entries are GONE, and they are the ones that
    # named a second initiative.** `m6282a0`, `m5671a0` and `m790a5` all call
    # `c.initiative`, which emits `InitiativeChanged` since `#1410` -- so the
    # excuse's own sentence stopped being true of them and `audit` reported
    # all three `OUTGROWN` on the first wide sweep after it. Deleted rather
    # than kept, which is the direction this baseline is allowed to move.
    #
    # The four below are the control and they still hold: same excuse, same
    # family, no `c.initiative` between them, and all four still silent in
    # the same run. An excuse that stops being needed for three of seven rows
    # is evidence the excuse was accurate, not evidence the gate went blind.
    "m5875a0": "changes state without emitting anything for the audit to see (#375)",
    "m953a2": "changes state without emitting anything for the audit to see (#375)",
    "m4325a5": "changes state without emitting anything for the audit to see (#375)",
    "m5596a7": "changes state without emitting anything for the audit to see (#375)",
    # **`m5709a2`'s excuse is gone**, and it read: needs an effect a
    # *sibling row* laid and the harness never ran. True, and the sibling it
    # waits on is its own creature's other ability -- a shape `_siblings`
    # had no notion of until `_label_gated` read it off the row's own gate.
    # #869.
    "m6686a1": "acts on a creature carrying a sibling row's own effect",
    "m3295a3": "acts on a creature carrying a sibling row's own effect",
    "m2784a3": "acts on a creature carrying a sibling row's own effect",
    # Flanking, which the board's fixed layout does not arrange.
    "m5971a3": "its Requirement is flanking; the board does not set one up",
    "m6284a2": "its Requirement is flanking; the board does not set one up",
    # An ally of a kind the board's one ally cannot be -- it is a copy of the
    # caster, so a row wanting an ally of a *different* kind finds none.
    "m5787a8": "wants an ally of a kind its own copy is not",
    # Gated on a form change having happened first, which needs the sibling row
    # that performs it.
    "m5786a3": "its Requirement is a form the creature has not changed into",
    "m5596a5": "its Requirement is a form the creature has not changed into",
    "m5596a6": "its Requirement is a form the creature has not changed into",
    # The last three, each its own shape.
    # **`m1193a2`'s excuse is GONE.** It read: "douses a light source; the
    # board models no light". The row calls `c.douse`, which emits
    # `Doused` -- admitted to `DID_SOMETHING` in `333201f6` -- so the row
    # announces itself whether or not the board has a light model, and
    # `audit` reported it `OUTGROWN`. The light claim may still be true;
    # it is no longer the reason the row is invisible, which is all this
    # list is for.
    # **This said "contracts a disease; no disease system exists to carry
    # one" and was wrong twice over.** The disease system exists -- #515
    # built `c.expose`, #948 the dispatcher, and this row exposes `x5_27`
    # and settles it -- and that was never why the row is silent anyway:
    # `_m5596_form(c)` reads `human` on this board, so the body returns at
    # its first line and never reaches the attack. The same cause its
    # sibling `m5596a6` two lines up has recorded correctly all along.
    #
    # An excuse that names the wrong cause is worse than none: it reads as
    # a known limit of the engine when it is a limit of the pose, and it
    # survived #948 landing precisely because nobody re-read it.
    "m5596a3": "its Requirement is a form the creature has not changed into",
    # The one that is an instrument gap rather than a board gap, and is filed as
    # #374 rather than excused: `c.set_origin` labels its effect `origin:<word>`
    # because `kinds_of` reads the word back out of the label, so it cannot carry
    # the ref that `_claimed` credits by. Driven by hand: the effect *is* laid.
    # Left reporting silent on purpose -- waiving it here would hide the gap, and
    # three baseline rows share it.
    # Sends one of the m4967's own mossling minions running, and the board
    # spawns a second m4967 rather than a mossling. Driven by hand: with an
    # m4971 beside it the minion moves its full speed as a free action.
    "m4967a5": "moves a mossling minion; the board has none to move",
    # Sends a *bloodied* ally back in. The board's only creature on the
    # caster's own side is the second of its kind, spawned at full health --
    # the four wounded ones are all on the other team. Driven by hand: with
    # that ally at half hit points it is granted a melee attack and swings.
    # A long jump plus "+2 to your fly speed (if any)". The jump is a skill
    # check nothing rolls, and the board's ranger has no fly speed, so the
    # printed row correctly does nothing here -- "if any" is the card's own
    # word for it.
    "p13696": "its only combat clause is a fly-speed bonus; the board's ranger cannot fly",
    # **Two undead-only rows used to be excused here and both outgrew it.**
    # The excuse was that `_auto_targets` picks the nearest enemy and never
    # the board's one undead, so the rows correctly did nothing. #448 gave a
    # dealt character its items' rows, which changed what the board holds,
    # and the sweep reported both as `OUTGROWN` -- they do something now. The
    # entries are deleted rather than reworded, which is the tightening the
    # per-ref baseline exists to force. The third row the comment mentioned
    # has its own entry below and still earns it.
    # m5423a4 used to sit here -- "targets a dazed creature; the auto-targeter
    # aims by distance -- #361". It was the first of a family of 2,863 monster
    # abilities printing a condition-restricted target line, and the argument
    # for landing #361 rather than excusing them one at a time. `Target.conditions`
    # landed, so the filter is in the pool and `_auto_targets` can only pick a
    # creature the card accepts. The excuse is gone rather than re-aimed.
    # The trigger is **this creature's own** earlier bite burning somebody: the
    # row answers the ongoing poison its sibling laid. The harness fires each row
    # once on a fresh board, so that bite has never landed -- the same reason
    # `f961b` and `i1875p1` are excused. It does fire 3 of 8 attempts, on the
    # board's own ongoing poison, and then correctly declines: that poison is not
    # its bite's and the carrier is not adjacent.
    "m5537a1": "answers its own bite's ongoing poison; nothing has bitten yet",
    # **The row works and the engine says nothing about it.** `turns.extra_turn`
    # duplicates the creature's slot in `order` and emits no event at all, so
    # there is nothing for `DID_SOMETHING` to recognise -- the same shape as
    # `c.summon`, which `Cast.watch`'s docstring already records.
    #
    # Driven by hand with both controls by the agent that wrote it: the
    # two-slot creature gets `order == [1, 1, 2]` and a control monster beside
    # it gets one slot.
    #
    # The real fix is an event, not an excuse -- `DID_SOMETHING` cannot be
    # taught to see a list mutation. Until there is one this is the honest
    # verdict.
    "m3301a2": "its whole content is a second turn, and `extra_turn` emits nothing",
    # A mount's trait that pays its rider, gated on the rider being 5th level
    # or higher. The board's rider is level 1, so the body correctly declines.
    # Proved with a positive control by the agent that wrote it: raise the
    # board's rider to level 5 and the bonus lands, gated on the charge.
    #
    # It reports SILENT rather than UNUSED because **a trait's `requires=` is
    # never consulted** -- `turns.arm_traits_of` does not call `usable`, so the
    # gate is read by nothing and the row is armed regardless. That is why the
    # body has to ask the same question again, and why `requires=` on a trait
    # buys honest reporting and nothing else.
    # **Refused at arming, not silent in play.** Its mount is level 4 and the
    # card wants a rider of 5th or higher, so `requires=` is false when
    # `arm_traits_of` tries to arm it -- and `dsl.use` refuses it outright. It
    # reports SILENT rather than UNUSED only because the trait branch counts a
    # row as fired without calling `use`, which is its own defect.
    #
    # The board's rider is now levelled to the mount (see `board`), which fixed
    # the other five of this family; this one asks for a level above its own
    # mount's, so it is the single row the board cannot satisfy without
    # inventing a rider out of proportion to what it carries.
    "m1461a1": "wants a rider above its own mount's level; refused at arming",
    # **Three of #361's family.** Each has a printed target line the board has
    # nobody to satisfy -- the restriction is on another creature's state, so no
    # `requires=` can reach it and the body correctly declines. All three were
    # driven by hand by the agent that wrote them, patching one board ally to
    # qualify: they emitted `AttackDeclared`/`Hit`, `EffectApplied` and `Healed`
    # respectively. They stop needing an excuse the day #361 lands, because the
    # targeter will aim at a creature that qualifies.
    "m4644a4": "its target line qualifies nobody on this board -- #361",
    "m4687a2": "its target line qualifies nobody on this board -- #361",
    "m4766a3": "its target line qualifies nobody on this board -- #361",
    # Reduces a target's necrotic resistance, and nothing on the board has
    # any. Giving the undead some would change what every necrotic row in
    # the tree reports, which is a worse trade than one excused row.
    "p13970": "reduces necrotic resistance; nothing on the board has any",
    # Both make a *ranged* basic inside them, and the board's ranger is the
    # two-blade build with no bow. The chassis is right -- a two-blade
    # ranger genuinely cannot -- so this is the printed Requirement working.
    # Grants an ally a step and a swing, and the board's allies stand
    # behind the caster with nothing in reach after the step.
    "m2884a3": "grants an ally a step and a swing; no ally has anything in reach",
    # Clears difficult terrain in a close burst 1, and the only squares
    # beside the caster have to stay smooth so a one-square shift has
    # somewhere to go. The board's rough ground is further out.
    "p15856": "clears difficult terrain within 1; the caster's neighbours must stay smooth",
    # Steps inside a stone object, which here is any adjacent blocking
    # square, and the board keeps the caster's neighbours passable so that
    # a one-square shift always has somewhere to go. Driven by hand with a
    # blocking square beside the druid: it ends up in that square, line of
    # effect goes false in both directions, the hold carries the printed
    # minor action out of it, and ending it puts the druid in the nearest
    # free square with line of effect back.
    "p14508": "steps into an adjacent blocking square; the board keeps those clear",
    "p2530": "an ally must have a bloodied enemy beside it",
    "p4572": "an ally must have already spent an encounter attack power",
    # An escape attempt or a saving throw, on a board that holds the caster
    # with neither. The same reason as `p1515` above, and the same answer:
    # holding the caster in `board()` would break every movement row on
    # every other creature. Driven by hand both ways -- immobilised (save
    # ends) it rolls and shakes it off, grabbed it clears the relation.
    "p4911": "needs to be held or slowed; holding the caster would break every movement row",
    # Swaps an unexpended daily or utility for one of the same level out of
    # the spellbook. The board deals its caster the row under test and the
    # class features and nothing else, so the only same-level power it holds
    # is this one, and using it expends it -- there is correctly nothing to
    # trade. Driven by hand on a full level 6 wizard: p11035 goes back into
    # the book, p10145 comes out of it, and the +1 power bonus applies to
    # p10145 and to nothing else.
    # **`p7377` was here and `#1233` retired it.** The entry argued the
    # board "deals no second one" to swap to. It deals two consumables
    # now, whose blocks are in `Powers.known`, so there is a second power
    # to reach for. Emits `ConditionApplied` and `EffectApplied`.
    # **`p16380` was here and #680 retired it.** The entry read "dazes an
    # enemy affected by `p12577`; the board never uses that power", and that
    # was true, measured, and driven by hand with both controls when it was
    # written. What falsified it is the racial pick: the dealt character now
    # draws a power set that reaches `p12577`, so the pool the row selects
    # from is no longer empty.
    #
    # Measured both ways rather than inferred, because the obvious suspect
    # was the row being credited for somebody else's condition -- which is
    # the fault #900 had just found in a different family on the same day:
    #
    #     arrangements where c.suffering("p12577") is non-empty
    #       with #680's pick       6 of 16
    #       without it             0 of 16
    #
    # and the row calls `c.dazed(on=2)` **itself**, once, on the creature
    # actually carrying the effect. So it is credited for its own printed
    # daze and not for a neighbour's.
    #
    # **One seed said the opposite and was wrong.** A single probe at seed 1
    # reported `c.suffering("p12577") == []`, which reads exactly like
    # borrowed credit. `_attempts` sweeps 8 seeds and 2 poses; the three
    # seeds that pose it are 2, 4 and 8. An excuse must be retired against
    # the arrangements the harness actually tries, not against one of them.
    # **The only row in the tree whose whole mechanical clause is a header
    # field.** Its body is empty by design: the trade is `swap=Swap(2,
    # utility=True)`, spent by `chargen.power_swap` when the character is
    # built, and the rest of the card is a bonus to two skills nothing
    # rolls -- which is what its `narrative=` says. Of the 56 rows carrying
    # `swap=` this is the one with nothing else in the body, so the case
    # had never come up and the row went SILENT the day #620 stopped
    # refusing it.
    #
    # Driven by hand, both controls in one run: over a six-power pool of
    # level-10 utilities, `power_swap(pool, [])` keeps all six and
    # `power_swap(pool, ["f3725"])` keeps five, taking the lowest
    # qualifying one. The clause works; it is just spent where no event on
    # the board can see it.
    #
    # **An excuse rather than `out_of_combat=True`, which is the field that
    # sounds right.** `power()` refuses that beside `narrative=` -- and it
    # would be the wrong home anyway, because the inert branch below
    # `continue`s without running the row, so the claim could never go red.
    # Here the row is still executed every sweep and still has to say
    # nothing. #633 is the grammar gap.
    "f3725": "its only board clause is a chargen-time power swap, spent before the fight",
    # **Two rows the board decides, and it decides them differently.** Both
    # are silent here and both do real work on a character `chargen` built,
    # which is the distinction this list exists to record -- see the note at
    # the top of the file about a row and the board it is handed.
    #
    # `cf:wizard-arcanist-f0s4` trades a stored power for an unused one, and
    # the board's wizard has nothing to trade: it holds only `level=0` rows
    # and not one of them carries a header `Attack`, so
    # `c.unspent(cls="wizard", usage=ENCOUNTER, attacks=True)` is `[]` and
    # the walk finds no rung with both a card to lend and a price. A real
    # level-1 wizard holds `p1424` and a level-3 one `p1424` and `p173`,
    # measured; `drivers.stored_power` drives the row on one and asserts the
    # borrow, the expend, that the two are different rows, and that the
    # price is of the taken card's level or higher.
    # **Three recall rows, silent because nothing on the board is on the
    # floor.** `c.recall_weapon` fetches a weapon whose `Item.was` is the
    # caller, and a disarm is the only thing that puts one there -- which
    # the board never does to the creature under test. Driven in
    # `drivers.recall_weapon`: a foe disarms the caster, the item records
    # `was=caster` and `by=foe`, and the weapon comes back from nine squares
    # at `within=20` and not at `within=5`. #736.
    "f612": "nothing is on the floor to call back; a disarm is the only "
            "thing that drops a weapon and the board never does one. "
            "Driven: it fetches from nine squares at the printed twenty",
    # The swordmage's bond, same sentence at the card's own TEN squares --
    # which is what the driver pins, because gap 12 is inside `f612`'s
    # twenty and outside this one. Written off `#736`'s verb after its
    # marker had outlived the gap it named.
    "cf:swordmage-f0": "nothing is on the floor to call back; a disarm is "
                       "the only thing that drops a weapon and the board "
                       "never does one. Driven: it fetches at nine and "
                       "leaves it at twelve, the printed ten",
    # **Three rows #755 made reachable, and then showed doing nothing.**
    # Each was UNUSED before the total-defence and escape poses existed --
    # "this row cannot work" -- and each is now fired and judged. Two of the
    # three are the board declining to meet a printed gate, measured rather
    # than argued from the card; the third is unexplained and says so.
    "f2158": "its gate is \"while you have any concealment\" and "
             "`concealment_of` answers `Cover.NONE` on this board -- "
             "measured, so the row correctly declines. #755",
    "f1450b": "it refunds a use of `p1450` and this board's character "
              "does not know that row -- measured: `Powers.all` has no "
              "`p1450` and `times` is 0, so `c.restore_use` has nothing "
              "to restore. Reachable since #759's reroll pose, and "
              "correctly silent",
    # **`m5466a2`'s entry is gone and the unexplained thing is explained.**
    # It read "offered 48 times by the harness it shows nothing", with the
    # trigger, the predicate, the adjacency and the action budget each ruled
    # out -- an honest observation and the wrong place to look. The escape
    # pass forced its *failing* outcome with a loaded 1, and the row a
    # failed escape provokes is offered **synchronously inside `attempt`**,
    # so it rolled its own attack against that 1 and missed automatically
    # every time. The outcome is arranged with a negative bonus now. #754.
    # `i2127p1` is **right to be silent at a +1**, and says so itself --
    # "half of a +1 is nothing, which is what the card says at heroic." Its
    # whole body is `extra = c.enhancement // 2; if extra: c.shift(extra)`.
    # So whether it shows depends on which magic item the board's draw hands
    # it, and nothing about the row: it reported `EffectExpired, Moved` at
    # `b0ed304` and went silent at `1096e3d`, which moved the draw and
    # touched neither the row nor the shift. Excused rather than driven,
    # because the thing to assert is arithmetic the card states.
}


DID_SOMETHING = {
    "DamageApplied", "ConditionApplied", "Healed", "TempHP", "Moved",
    "ForcedMove", "RelationSet", "RelationCleared", "ZoneCreated",
    "EffectExpired", "EffectApplied", "ConditionEnded",
    "Bloodied", "Dropped", "Died", "SavingThrow", "SkillCheck", "Summoned",
    "SurgeSpent", "ActionGranted", "ZoneResized", "WeaponChanged",
    "EffectSuspended", "WeaponHeld", "Rerolled", "Boosted", "Cushioned",
    "CritChanged", "BlowTurned", "BlowRedirected", "UseRestored", "UseSpent",
    # **A refusal, which `Decision.cancel` announced as nothing.** `#1338`:
    # seven rows call `c.cancel` and no other verb, and six were silent at
    # the last full sweep for that reason alone -- a row that stops the
    # thing that triggered it has plainly done something.
    "Refused",
    # **Two verbs that mutated state and announced nothing**, so every row
    # whose whole Effect was one of them was silent by construction: 26
    # feat/item rows call `c.initiative` and nothing else, and 38 call
    # `c.as_implement` and nothing else. #1164 and `UseRestored`'s own
    # argument, #899.
    "InitiativeChanged", "WeaponIsImplement",
    # **A row whose whole printed Effect is "aimed at that square".**
    # `p1217` is a sound from a square the caster picks: it changes no
    # state at all, which is the card, and the only thing it *can* do is
    # say where. `Cast.aim_at` emits `Aimed` for the feat that reads it
    # (`f3292`), and without this line the row is silent by construction
    # in the same way `c.initiative` and `c.as_implement` were above.
    #
    # Admitted rather than waived, and the distinction from a `Note` is
    # the one this set already draws: `Aimed` carries `actor` and `ref`,
    # so it is attributable to the row that aimed. A `Note` is refused
    # here precisely because it is not.
    "Aimed",
    # **Two more of the same family, and the first of them was named by its
    # own verb's docstring.** `c.regain_surge` says a row handing a surge
    # back "announces nothing and audits as a row that did nothing at all",
    # and then emitted a `Note` -- which this set refuses, because a `Note`
    # carries no `by` and cannot be attributed to the row that paid.
    # `SurgeSpent` above has been admitted all along; only the giving-back
    # direction had no event. `c.shroud` was worse: it emitted nothing at
    # all, so eight rows whose only state-changing verb it is could not be
    # seen, seven of them on `silent_refs`. #1410.
    "SurgeRegained", "ShroudLaid",
    # **Three more `Note`-only verbs, prioritised by BLOCKED rows rather
    # than by call sites, which is the correction worth keeping.** The
    # census on `#1410` counted call sites and badly misranked the work:
    # `.amount +=` has 37 call sites and **2** blocked rows,
    # `c.spend_shrouds` has 3 and **0**, while `c.give` has 15 and **6**.
    # A verb is only worth an event where its rows have no other clause
    # that emits. Measured against the committed baseline:
    # give 6, prepare 5, grant_action_point 4+1 never.
    "OneShotGiven", "RowPrepared", "ActionPointGranted",
    # **`c.unlatch`, the last of the `Note`-only verbs with a blocked row
    # behind it.** `f807`'s whole card is the override -- the quarry
    # damage may be dealt a second time this round -- and the row did it
    # and then said so with a `c.note`, which this set refuses for the
    # reason the `Refused` and `SurgeRegained` entries above give. One
    # row, which is why it is last: the census on `#1410` ranks this
    # family by blocked rows and not by call sites.
    "PayoutReturned",
    # `Doused` was declared, carries `by` and `what`, and was never
    # admitted -- so a row whose whole printed Effect is putting a fire
    # out reported inert. 5 rows call `c.douse`, 2 of them blocked.
    "Doused",
    # `UsesRaised` and `RollsTwice` on `UseRestored`'s own argument: a row
    # whose entire effect is raising an allowance, or granting a second
    # d20 on a check, is silent without one. #642.
    "UsesRaised", "RollsTwice",
    "TargetAdded", "MarkHeld", "DiceRewritten", "CheckSubstituted",
    "ItemConsumed", "ItemDestroyed", "ItemRestored",
    "CompanionDestroyed", "RowStored", "DamageSpared", "PointsRegained",
    # **The other two directions a power point can move**, and both were
    # omitted by the commits that added them -- which is this set's own
    # standing lesson arriving twice in one day. `PointsSpent` replaced
    # the `Note` `c.spend_points` used to emit, and `PointsStored` is
    # `c.store_points`' only announcement, so a row whose whole Effect is
    # banking points in an item was silent by construction the moment it
    # was written. A new event is not observable until it is named here.
    "PointsSpent", "PointsStored",
    # **A resource ceiling, which is the size of the tank rather than the
    # level in it** -- so none of the four spend/regain events above could
    # stand in for it. Eleven content sites moved `Health.max_surges` or
    # `PowerPoints.maximum` by hand with no verb and no announcement, and
    # `diseases.lost_surges` is the row that proves the cost: reached from
    # 15 call sites and never observed here, looking credited only because
    # every row carrying it also lays a defence penalty at some stage.
    # #1183.
    "CeilingMoved",
}  # fmt: skip
# `PointsRegained` is the nineteenth, and it is `UseRestored`'s argument
# again -- a resource's inverse. `c.spend_points` announces a `Note`, and
# a `Note` carries no `by`, so a row whose whole printed Effect is *"you
# regain 2 power points"* fires, does exactly what the card says, and
# reports silent. `p2638` and `p11118` are the two, and both of their old
# markers started from the same false premise -- "there is no spendable
# store" -- when `PowerPoints` has been one the whole time and only the
# giving-back direction was missing.
#
# It carries `who`, `amount` and `by`, so it is attributable, which is the
# only test this set applies. `amount` is what actually went in, clamped
# at the pool's maximum, so a full pool emits nothing at all -- which is
# correct and is why the two rows are driven on a spent pool.
# `DamageSpared` is the eighteenth, and the shortest argument of the lot:
# it is `Cushioned` one event over. Seven rows print *"reduce the damage by
# N"*, write the number onto the `DamageRolled` they are interrupting --
# which works, the engine applies the smaller figure -- and announced a
# `c.note`. All seven read as inert. It carries `by`, `actor`, `target`,
# `amount` and `left`, so it is attributable, which is the only test this
# set applies. #1281.
#
# `RowStored` is the seventeenth, admitted on `UseRestored`'s argument
# like the three above it. `c.store_row` has existed since `#720` and
# six content files call it; for most the storing is a *gate* set up
# for a later clause, but `alchemical.i3324x1`'s whole printed
# Property is the link -- *"you must first link the item to another
# alchemical item"* -- so it stored correctly and read SILENT.
#
# It carries `holder`, `row`, `actor` and `by`, so it is attributable,
# which is the only test this set applies. #1233.
# `CompanionDestroyed` is the sixteenth, and it is here because
# `World.despawn` emits nothing: two cards pay their cost by
# destroying the caster's familiar and the clause was invisible, so
# `f1334b` read as finished on its other half and `f740b` carried a
# marker for the same sentence. Not `Died` or `Dropped` -- those are
# about a creature that reached zero hit points, and this one was in
# perfect health and was spent on purpose.
# `ItemRestored` is the fifteenth and is admitted on `UseRestored`'s
# argument, which is the one this file already made for a price's inverse:
# admitting one direction and not the other leaves a row whose whole
# effect is the inverse invisible. `f1983`'s entire printed Effect is
# *"that item is not expended"*, so without this it would fire, hand an
# item back and report SILENT.
# `ItemDestroyed` is the fourteenth and is `ItemConsumed`'s sibling rather
# than a second spelling of it: a potion drunk is the item doing its job,
# a suit of armour rusted through is the item being taken away. It carries
# `by` and the `by` is usually somebody *else's* row, which is the whole
# reason it is a separate event -- and why it does **not** inherit the
# `_awake` excuse `ItemConsumed` gets. Spending a thing you used is not a
# combat effect; being disarmed of it is.
#
# It replaced a bare `Note` in `c.destroy`, so four monster rows that
# destroy a weapon had that clause credited to nobody until now.
# `ItemConsumed` is the thirteenth and is admitted on `UseSpent`'s argument,
# which is the one two above it: a **price** is a real effect when it is
# attributable, and this carries `by` naming the row whose use paid it. A
# potion leaving `Gear.carried` is a change to the creature that no other
# event covers -- `UseSpent` is a power's budget and this is the object.
#
# It cannot inflate anything, which is the question to ask of any addition
# here. `dsl.use` emits it only when the used row's own entry is a ref the
# creature carries, so the only rows it can reach are the blocks of a
# carried item, and for those the spend genuinely happened. #1233.
# `CheckSubstituted` is the twelfth and is admitted on `DiceRewritten`'s
# argument. A row printed *"you make a History check in place of the
# knowledge check"* changes `CheckDeclared.skill` **in place**, so the only
# trace it leaves is that the following `SkillCheck` names a different
# skill -- which is indistinguishable from the caller having asked for that
# skill to begin with. `p11552` and `p9298` fired 48 out of 8 and reported
# silent.
#
# What keeps it an admission and not a loosening: the event is emitted only
# when a skill actually **changed**. The verb returns False without
# announcing when the trigger is not a declared check, when the card's
# `instead_of` list does not cover the check being made, and when the
# substitute is the skill already being rolled -- so this admits "rolled a
# different skill" rather than "was asked to and did nothing". Same line as
# the eleventh. #1210.
# `DiceRewritten` is the eleventh and is admitted for the reason the two
# before it were: `c.set_damage_faces` edits `ev.amount` **in place**, so a
# row whose entire Effect is that call changed a blow and left no moment in
# the log carrying a `by`. `p10044` fired 48 times out of 8 and reported
# silent. The event is emitted only when a face actually changed, so this
# admits "rewrote dice" and not "was asked to and did nothing" -- which is
# the line that keeps it an admission rather than a loosening. #1067.
# `BlowRedirected`, `UseRestored` and `UseSpent` are the **ninth and tenth**
# classes, and the first of them is the one that says something new about this
# list rather than just lengthening it.
#
# **`BlowRedirected` is `BlowTurned`'s sibling and shows that a green verdict
# here can be an accident.** Turning a blow aside got an event in #861; moving
# one did not, and `c.redirect` rewrote `ev.target` and `result.target` in
# place while announcing nothing. 69 rows call it. 26 read SILENT -- and the
# other **43 were credited with the redirected attack's own
# `DamageApplied`**, which lands inside the row's slice precisely *because*
# the row moved it there.
#
# That is the first entry admitted here where the rows on the **green** side
# were the worse finding. `m115864a5` was on neither list: an unrelated
# chargen change (#680/#743's racial pick) altered which power the board
# provokes with, the borrowed damage stopped landing in its window, and the
# row went silent while firing **21 times instead of 8**. Instrumenting its
# body shows every one of the 21 doing the whole job. So the verdict for this
# family was decided by whose damage fell in the slice, not by whether the row
# worked -- #690's shape, one window further out. #900.
#
# **`UseRestored` and `UseSpent` are the `Note` case**, which the note at the
# bottom of this comment predicted and which nothing had yet paid for.
# `c.restore_use` and `c.expend_row` each ended in a `Note`, deliberately
# refused here because a `Note` carries no `by`, so a row whose entire Effect
# is one of those two lines was **silent by construction**. Two events rather
# than one, for `RelationCleared`'s reason: admitting a direction and not its
# mirror is how a row whose whole effect is the inverse stayed invisible.
#
# `i3271p1` is why this took so long to see. Its whole body is one
# `c.restore_use`, and it was never on `silent_refs` -- it sat on **`UNUSED`**,
# "could not be used on the test board at all", for its entire life. The same
# chargen change made its trigger reachable and it went straight to silent.
# **A row can carry a defect in the `UNUSED` bucket indefinitely**, where the
# silent list would have named it, and that is worth knowing independently of
# these three events. #899.
# `BlowTurned` is the **eighth** class and `CritChanged`'s sibling one field
# over: five rows rewrite `AttackResult.hit` by hand, and `m6283a4` -- whose
# whole printed effect is that the blow misses -- reported SILENT for as long
# as it existed, while the other four turn a blow aside as a clause of
# something else and looked credited.
#
# **`m6283a4` is the row that proves the "nearly fits" rule in both
# directions.** It is also one of `CritChanged`'s 19, because it clears
# `critical` on the way -- and #861 deliberately did *not* re-point it, on
# the grounds that crediting it for announcing a crit change would retire it
# from the silent list on a clause nobody cares about and leave the real gap
# undetectable. It stayed silent for one more day and is now credited for
# the thing its card actually says. #862.
#
# `CritChanged` is the **seventh** class, and it is the shape the note below
# names rather than a new one: *a verb that changes a number already on the
# table*. "The attack becomes a normal hit" rewrites the criticality of a blow
# already announced, and 19 rows did it by hand at 38 sites with nothing
# saying so. Three of the 19 -- `f281b`, `i3101p1`, `m6283a4` -- are the rows
# whose **whole** printed effect is that rewrite, so they had no second clause
# to be visible by; the other sixteen demote or promote as a rider and looked
# credited while this clause of them was just as unobservable.
#
# `f281b` is the worked case and the warning: it was marked `c.uncrit()` and
# un-marked with the note *"nothing was missing"*. The writes were there. The
# announcement was not, and no instrument could tell the difference. #861.
#
# `Rerolled` and `Boosted` are the **sixth** class of correct row admitted
# here one at a time, and they arrived the way the note below predicts --
# except the shape to watch for turns out to be wider than "a verb that is a
# negation". It is **a verb that changes a number already on the table.**
#
# `c.reroll_attack`, `c.reroll_check`, `c.reroll_save`, `c.boost_roll` and
# `c.boost_check` all mutate a result in place; the only trace is the event
# that says so. A row whose whole printed Effect is one of those emitted
# nothing this set recognised, so it fired its 48 attempts and reported
# SILENT while working perfectly. `f635b` is the worked case: its excuse here
# read "needs an ally to roll a social check; the board never does", and
# `_rolls_checks` has rolled seventeen skills for an ally all along -- the
# board posed it, the row rerolled, and the harness could not see a reroll.
#
# **Attributable, which is what `Note` is not.** Both carry `by`, the ref
# that paid, and both are collected from the row's own slice -- bracketed by
# its `PowerUsed`/`PowerResolved` -- so a sibling's reroll is never counted.
# #700.
# `EffectSuspended` is the **fifth** class of correct row admitted here one at
# a time, and it arrived the way the note below predicts: a card whose verb is
# a negation. `i1014p1` puts out every light within 10 squares -- suppressed,
# not destroyed, which is what `Effects.suspend` is for (#470) -- and it fired
# 48 times with a lit carrier standing beside it and reported SILENT.
#
# **The engine was the first half of that and is fixed too.** `suspend` set a
# flag and called `_lift`, which announces what a *condition* leaving needs
# and nothing for a modifier, so suspension was an unobservable state change
# and there was no event for this set to recognise. It emits
# `EffectSuspended` now, both ways -- `back=True` on a resume -- which is the
# same correction `c.resize_aura` got when resizing a zone "announced
# nothing". Teaching the harness to diff state would have been the wrong fix
# for both. #686.
# `RelationCleared` for the same reason `ConditionEnded` is here and
# `RelationSet` already was: **taking a relation off is as much a thing as
# putting one on.** `RelationSet` was admitted and its mirror was not, so a row
# whose whole printed effect is *un*doing one was invisible. A level-13 row
# reads "mounts **or dismounts** its adjacent mount", and the board spawns that
# creature already mounted -- so every firing took the dismount branch, emitted
# `RelationCleared` alone, and reported SILENT. Driven both ways: dismounting
# emits `RelationCleared` and the relation really goes; cleared first, the same
# row emits `RelationSet` and mounts.
#
# This is the fourth class of correct row admitted here one at a time, which
# `docs/AUTHORING.md` predicted would keep happening. The shape to watch for is
# a card whose verb is a negation -- dismount, unbind, release a guard, break a
# hold -- because the engine says those by clearing.
# **`Note` is deliberately not here**, and used to be. Its own docstring says
# "engine commentary, carries no rules meaning", and it holds `text` and
# nothing else -- no actor, no source, no target -- so `_its_own_slice`
# has nothing to attribute it with and credits whichever note lands in the
# window. Five of the rows pinned in `--verdicts` were credited with
# `8 carries f336 (1 left)`, emitted by another creature arming its own feat,
# while `hollowed` had replaced their bodies with one that does nothing.
# Over a 300-row sample, 13 were credited by `Note` alone and **11 of those 13
# kept the credit with their body emptied**. See #245.
#
# A row whose only output is a log line has not done anything in the rules,
# and this project already has the word for that case: `narrative=`. Crediting
# it hid the rows that marker exists to describe.
# `ActionGranted` because "you can take an extra move action" is the
# whole printed content of a row, and `Cast.extra_action` used to add one
# to `Budget` and announce nothing -- so the row did exactly what its card
# says and was reported SILENT for it.
#
# **This set is hand-kept and the names are strings**, which is the same
# shape as two lint lists that shipped stale this week: rename an event
# class and the entry here goes quietly false, which reads as a row that
# does nothing. It cannot be *derived* -- deciding which events count as
# doing something is a judgement, and `AttackRolled` is the counter-example
# -- but it can be checked, and `main` refuses to run if a name here is
# not a declared event.
# `SurgeSpent` because a healing surge moving **is** the whole printed
# content of some rows -- "one ally loses a healing surge", "you gain
# two". Two correct item blocks were reported SILENT for doing exactly
# what their card says and nothing else.
# `SkillCheck` is here for the same reason `SavingThrow` is: a row whose
# printed content is "make a DC 25 check" has done the whole of what it
# says by rolling one, and failing is an outcome rather than a no-op.

#: An effect applied is also doing something, but it only shows in the log
#: when it *ends*, so the live effect table is checked too.
TRIES = 8

#: Somebody to stand in front of the caster: Medium, so a push has room.
DUMMY = "m145"

#: And one undead, for the rows that only affect those.
UNDEAD = "m416"

#: A monster ability's id. Spelled out rather than `startswith("m")`, which
#: also matches `mba` -- the engine's own melee basic attack -- and sent the
#: auditor looking for a monster called "mb".
#:
#: **The `c<n>` group is load-bearing and was missing.** A conjuration's
#: block (#601) is `m<item id>c<n>` and its abilities are `m1932c0a0`, which
#: this did not match -- so all 23 of those rows fell through to the
#: character branch and were fielded **on a fighter** rather than on their
#: own stat block. The verdicts came back clean and were evidence about the
#: wrong creature, which is the one kind of green worth distrusting.
MONSTER_ABILITY = re.compile(r"^m\d+(?:c\d+)?a\d+$")

#: A magic item block's ref: the item's own ref with a block on the end.
#: `i601x1` is its first Property, `i601p1` its first Power, and the two
#: are separate rows of the same object -- so one of them may need what
#: the other lays.
ITEM_BLOCK = re.compile(r"^(i\d+)[a-z]\d+[a-z]?$")

#: What a racial power puts in `cls`. A race is not a class and
#: `chargen.CLASSES` raises on one.
RACE_REF = re.compile(r"^r\d+$")
#: A theme's alias ref, which is what a theme power carries in `cls`.
THEME_REF = re.compile(r"^x\d+_\d+$")


@cache
def _worst_stage(ref: str) -> int:
    """The highest stage a disease prints, which is `stages - 1`.

    **`disease.stages` is a count, not a top index.** Measured across all
    69 rows: every one of them prints a stage 0 -- *"the target
    recovers"* -- so a page printing stages 0 to 3 stores `stages = 4`.
    `story.affliction.tick` carried the same off-by-one and could push a
    character to a stage with no printed paragraph.

    1 for anything the table does not price, which is the initial effect
    every disease prints and so is never a stage that does nothing.
    """
    from combat_engine.db import game

    row = game().execute(
        "SELECT stages FROM disease WHERE ref = ?", (ref,)
    ).fetchone()
    return max(1, int(row[0]) - 1) if row and row[0] else 1


@cache
def _skill_words() -> frozenset[str]:
    """The 17 printed skills, as the engine spells them.

    What a **skill power** carries in `cls` -- `#999`'s import decision, and
    the fourth thing in this file's `cls` column that is not a class. Read
    off `engine.skills.SKILLS` rather than listed here, because the ETL
    already validates every imported skill word against that same set and a
    second copy is a second place for the vocabulary to drift.

    A function rather than a module constant for the reason the imports
    inside `board` are function-local: this module is imported by
    instruments that do not want the engine pulled in for a name.
    """
    from combat_engine.engine.skills import SKILLS

    return frozenset(s.lower() for s in SKILLS)


def _event_names() -> set[str]:
    """Every event class the engine declares, by name.

    `DID_SOMETHING` is strings, and a string cannot go stale loudly.
    Rename an event and the entry here silently stops matching, so every
    row whose whole content is that event starts reporting SILENT and
    reads as unwritten.
    """
    from combat_engine.engine import events

    return {
        name
        for name, thing in vars(events).items()
        if isinstance(thing, type) and issubclass(thing, events.Event)
    }


def _is_trait(declared) -> bool:  # noqa: ANN001
    """Simply true of the creature: no action, and nothing to wait for.

    `turns.arm_traits_of` draws the line here and `audit` has to draw it
    in the same place, or the two disagree about which rows ever run.
    """
    return (
        declared is not None
        and declared.action is ActionType.NONE
        and not declared.triggers
    )


def _gates() -> dict[str, dict]:
    """Every feat's parsed prerequisite, by ref.

    Read once per process. `feat.prereq` is the only place a feat says
    which class, race and power it is written for -- `Power.cls` is empty
    on all 2,536 of them -- so the board has no other way to field one on
    a character that could have taken it.
    """
    import json

    if not _GATES:
        from combat_engine.db import game

        for row in game().execute("SELECT ref, prereq FROM feat WHERE prereq IS NOT NULL"):
            node = json.loads(row["prereq"]) if row["prereq"] else None
            if node:
                _GATES[row["ref"]] = node
    return _GATES


_GATES: dict[str, dict] = {}


def _atoms(node: object, key: str) -> list[str]:
    """Every value of one atom in a prerequisite tree, in printed order.

    `node: object` rather than `dict | None`, because the very next line
    is an `isinstance` test and so the function genuinely accepts anything
    -- the narrower annotation was a claim about the callers, and one of
    them (`facts.gate`) hands over an `object`.
    """
    if not isinstance(node, dict):
        return []
    if key in node:
        return [node[key]]
    out: list[str] = []
    for group in ("all", "any"):
        for sub in node.get(group, ()):
            out += _atoms(sub, key)
    return out


def _item_blocks() -> dict[str, list[str]]:
    """Declared rows grouped by the item they are blocks of."""
    if not _BLOCKS:
        for other in REGISTRY:
            found = ITEM_BLOCK.match(other)
            if found:
                _BLOCKS.setdefault(found.group(1), []).append(other)
    return _BLOCKS


_BLOCKS: dict[str, list[str]] = {}


@lru_cache(maxsize=1)
def _associated() -> dict[str, list[str]]:
    """Each feat's "Associated Powers" line, as refs, from `feat.spec`.

    **The rows a feat is a rider on, which `_siblings` did not have.** 219 rows in
    the never-usable set wait on `Hit`, and the single commonest thing their printed
    trigger narrows by is "a power associated with this feat" -- so the harness
    swinging a melee *basic* can never satisfy them however well they are written.
    The refs are right there on the card: `Associated Powers: p917, p1758, p1063`.

    Distinct from the `{"ref": ...}` gate `_siblings` already reads: that is the one
    card a feat is a *prerequisite* on, and this is the list it riders. A feat can
    have either, both or neither. #214.
    """
    from combat_engine.db import game

    out: dict[str, list[str]] = {}
    try:
        rows = game().execute("SELECT ref, spec FROM feat").fetchall()
    except Exception:
        return out
    for ref, spec in rows:
        for line in (spec or "").splitlines():
            if line.startswith("Associated Powers:"):
                out[ref] = re.findall(r"\b(?:p|i|cf:)[\w:-]*\d[\w:-]*\b",
                                      line.split(":", 1)[1])
                break
    return out


#: `ev.power == "<ref>"` inside a declared trigger predicate. The row's
#: moment *is* another named row being used, and the predicate says which.
_TRIGGER_REF = re.compile(
    r'ev\.power\s*==\s*["\']([pmifr]\d+[a-z]?\d*|(?:cf|rt):[\w-]+)["\']')

#: A ref written in a row's **printed** trigger, which the ETL resolved there.
#: The same alternation as `_TRIGGER_REF`'s capture, so the two sources agree
#: on what a ref looks like and neither invents a shape the other refuses.
_PRINTED_REF = re.compile(r'\b([pmifr]\d+[a-z]?\d*|(?:cf|rt):[\w-]+)\b')

#: Does the printed trigger say the **owner** is the one using the named row?
#: "you use <ref>" and a monster's "it uses <ref>", against "when an enemy
#: uses <ref>" -- firing somebody else's power as the caster poses a moment
#: that cannot happen, which is the illegal-swing fault one level up.
_TRIGGER_IS_MINE = re.compile(
    r"\b(?:you|it)\s+(?:use|uses|augment|augments|expend|expends|spend|spends)\b",
    re.I,
)


#: `cls="wizard"` in a row's source, or in a helper it calls.
_WANTS_CLASS = re.compile(r'cls\s*=\s*["\'](\w+)["\']')


@cache
def _priced_in_another_class(ref: str) -> str:
    """The class whose powers this row charges a price in, or `""`.

    Eight item rows charge a printed price in another class's power --
    *"expend an unused wizard daily attack power of equal or higher
    level"* -- and `audit.board` deals whatever class the dealer drew. On
    48 of 48 attempts that is not a wizard, so the rows fire, refuse
    correctly, and report silent. #705, and it is #663's argument in
    another vocabulary: *"a row naming a weapon its board does not hold can
    show nothing however it is posed"*, with `Powers.all` for
    `Gear.weapons`.

    **Two hops, because only two of the eight name the class themselves.**
    The other six call `implement_b._tome_trade`, and *that* is where
    `cls="wizard"` is written -- so reading the row alone finds nothing and
    would have left six of eight still silent with the fix apparently in.
    Same shape as `lint._clause_words` following a row into its helper.

    Only a word `chargen.CLASSES` knows, which is what keeps this from
    matching the `cls=ITEM` in every one of these rows' own headers -- that
    is the item's own slot, not a price.
    """
    row = REGISTRY.get(ref)
    src = _source_of(getattr(row, "body", None), ref)
    if not src:
        return ""
    import ast as _ast
    import textwrap as _tw

    reached = [src]
    try:
        for node in _ast.walk(_ast.parse(_tw.dedent(src))):
            if isinstance(node, _ast.Call) and isinstance(node.func, _ast.Name):
                helper = _helpers().get(node.func.id)
                if helper:
                    reached.append(helper)
    except (SyntaxError, ValueError):
        pass
    for text in reached:
        for word in _WANTS_CLASS.findall(text):
            if word in chargen.CLASSES and word != getattr(row, "cls", ""):
                return word
    return ""


@cache
def _helpers() -> dict[str, str]:
    """Every module-level function in `content/`, by name, as source.

    One pass, cached, because `_priced_in_another_class` asks about a
    helper per row and the alternative is re-reading the tree 23,060 times.
    """
    import ast as _ast

    out: dict[str, str] = {}
    for path in sorted((ROOT / "src" / "combat_engine" / "content").rglob("*.py")):
        try:
            text = path.read_text()
            tree = _ast.parse(text)
        except (SyntaxError, UnicodeDecodeError, OSError):
            continue
        lines = text.splitlines(keepends=True)
        for node in tree.body:
            if isinstance(node, _ast.FunctionDef) and node.name not in out:
                end = getattr(node, "end_lineno", node.lineno)
                out[node.name] = "".join(lines[node.lineno - 1:end])
    return out


@cache
def _helper_globals() -> tuple[dict, ...]:
    """Every `content/` module's namespace, for resolving a constant.

    `_wanted_groups` reads `w.group in BLADES` and has to turn the name
    into the set. The modules are already imported -- `audit` imports
    `combat_engine.content` to fill the registry -- so this is a walk of
    `sys.modules` rather than an import of anything.

    Cached, like `_helpers`, because the question is asked per row.
    """
    import sys as _sys

    return tuple(
        vars(mod) for name, mod in sorted(_sys.modules.items())
        if name.startswith("combat_engine.content") and mod is not None
    )


def _triggered_by(ref: str) -> list[str]:
    """Rows this one's declared trigger waits for, by ref.

    The fifth shape of sibling. `p16034` is `action=NONE` with
    `on=Trigger(PowerUsed, lambda w, me, ev: ... ev.power == "p16033", ...)`
    -- `turns.arm_traits` deliberately skips a row with a declared trigger,
    so it waits for its moment, and **its moment is another named row being
    used**, which the board never did. The verdict was about the board.
    #779.

    **The predicate is a closure and there is nothing to call**, which is
    what `_typed_lenders` says about reading a gate. But the predicate is
    written *inline in the decorator*, and `inspect.getsource` on a
    decorated function returns its decorators too -- so the ref is in the
    source even though it is not in any readable value. That is the one
    thing that makes this cheap rather than a facility.

    Measured: 8 rows name a literal ref this way, and `_siblings` already
    reached 2 of them through a feat's `requires={"ref": ...}`. The other
    six are what this adds, three of them reporting UNUSED.

    A text search rather than an `ast` walk, deliberately and unlike
    `_label_gated`: the pattern is `ev.power == "<ref>"`, which is already
    unambiguous, and the alternative is walking a `Lambda` inside a
    `keyword` inside a decorator `Call` to find the same comparison. The
    docstring risk `_label_gated` guards against does not arise either --
    no docstring writes `ev.power ==`.

    **And the declared `trigger=` text is a second source, which this read
    for a long time and did not.** The pattern above is a *body* search, so
    it finds a row whose predicate happens to be written as a literal
    comparison and misses every row that asks the same question through a
    helper, an `in` against a tuple, or a gate of its own. The printed
    trigger says the same thing in the author's own words and the ETL has
    already resolved the cross-reference in it, so the ref is sitting there
    as a ref.

    Measured: 46 rows on the silent list watch a power being used, and for
    **20 of them the power their own trigger names is not offered by any
    sibling pass**. `f1794` is the clearest -- its trigger names one power
    and `_siblings` was offering a different one.

    **Only when the trigger says the caster is the one using it.** A printed
    trigger is as often about an enemy's power as the owner's, and firing an
    enemy's power on the caster's behalf would pose a moment that cannot
    happen -- the fault `_swing_from_reach`'s docstring records for an
    illegal swing. 322 rows name another ref in their trigger and **217**
    read as the caster doing it, so the reading is what bounds this.
    """
    row = REGISTRY.get(ref)
    out = _TRIGGER_REF.findall(_source_of(getattr(row, "body", None), ref))
    printed = getattr(row, "trigger", "") or ""
    if _TRIGGER_IS_MINE.search(printed):
        out += _PRINTED_REF.findall(printed)
    return out


def _label_gated(ref: str) -> list[str]:
    """Rows whose **effect label** this one's body tests for, by ref.

    The fourth shape of sibling, and the one `_siblings` had no notion of:
    a creature's *own other ability*. `m6283a4`'s printed Requirement is
    that it be in the stance `m6283a3` raises, and its body opens

        if not any(e.label == "m6283a3" for e in c.world.effects.of(me)):
            return

    `audit.board` starts the fight and arms traits; it does not *use* a
    row, so the stance is never raised, the body returns at its first line,
    and the row reports SILENT whatever it does downstream. #869.

    **The ref the body names, not the creature's whole stat block.** Using
    every `m6283a*` would pose attacks nobody asked for and change the
    board under every later pass -- and most of them are irrelevant. The
    body names exactly one thing it is waiting for, so that is what gets
    posed, which makes this as narrow as the three shapes above it.

    **`ast`, not a text search**, for the reason `query.deals_damage` is an
    `ast` walk: a ref in a docstring explaining what a row waits for reads
    identically to a ref in the gate, and several of these rows have such a
    docstring. A `Compare` against an `Attribute` named `label` cannot sit
    in prose.

    Measured on the family this finds: 29 rows compare a label against a
    declared ref, and 10 of them are already reached -- a second card, an
    item's other block, a feat's named power -- by the shapes above. The
    rest are the monster pairs.
    """
    import ast as _ast
    import textwrap as _tw

    row = REGISTRY.get(ref)
    fn = getattr(row, "fn", None) or getattr(row, "body", None)
    if not callable(fn):
        return []
    try:
        tree = _ast.parse(_tw.dedent(inspect.getsource(fn)))
    except (OSError, TypeError, SyntaxError):
        return []
    out: list[str] = []
    for node in _ast.walk(tree):
        if not isinstance(node, _ast.Compare):
            continue
        sides = [node.left, *node.comparators]
        if not any(isinstance(s, _ast.Attribute) and s.attr == "label"
                   for s in sides):
            continue
        out += [s.value for s in sides
                if isinstance(s, _ast.Constant) and isinstance(s.value, str)]
    return out


def _siblings(ref: str) -> list[str]:
    """The rows this one is printed beside, and cannot work without.

    Three shapes, and all three were invisible to a board that dealt the
    row under test and nothing else:

    * **a second card.** 354 rows are the second stat block of an entry
      whose first block is a row of its own -- `p5576b` is the rider on
      `p5576` and says so by its ref.
    * **a feat's named power.** 619 heroic feats gate on `{"ref": ...}`,
      which is the exact card the feat is a rider on. Fielded without it
      the feat has nothing to watch.
    * **an item's other blocks.** 1,265 item rows belong to an object that
      prints more than one -- `i2864p2` answers the mark `i2864p1` lays --
      and the two arrive together because they are one object.
    """
    out: list[str] = []
    parent = chargen.second_card(ref)
    if parent:
        out.append(parent)
    out += _atoms(_gates().get(ref), "ref")
    out += _associated().get(ref, [])
    found = ITEM_BLOCK.match(ref)
    if found:
        out += _item_blocks().get(found.group(1), [])
    out += _label_gated(ref)
    out += _triggered_by(ref)
    seen: list[str] = []
    for other in out:
        if other != ref and other in REGISTRY and other not in seen:
            seen.append(other)
    return seen


@dataclass
class Result:
    ref: str
    fired: int = 0
    error: str = ""
    events: set[str] = field(default_factory=set)
    #: **Did the caster ever actually hold the row?** Recorded on the first
    #: board built for it, because that is the only place the hand exists.
    #:
    #: `_why_never` could not ask this and so reported the wrong reason for
    #: a whole class of rows: `board()` sweeps every level-0 feature of the
    #: class into the hand and `chargen.power_swap` then trades away **the
    #: row under test**, so 92 warlock and paladin dailies are filed under
    #: "waiting for a trigger" or "a Requirement the board cannot meet"
    #: when the truth is the caster was never given the card.
    #:
    #: `None` means no board was ever built -- a row refused before the
    #: harness got that far -- which is a third answer and not a False.
    held_it: bool | None = None
    #: `(attempted, legal, crit)` borrowed class swings, or None if the
    #: pass never ran for this row. `#1266`: without these three numbers
    #: "the borrowed power never crit" and "no borrowed power was ever
    #: legal" are the same silence, and only the first one is luck.
    #:
    #: Carried on the `Result` rather than read out of the module dict,
    #: because `audit` runs in a pool and the dict is per worker -- the
    #: parent that prints the diagnosis would have found it empty.
    class_swings: tuple[int, int, int] | None = None
    #: **How many times the row's BODY actually ran.** `fired` beside it
    #: counts attempts that reached the `use`, which is a different number
    #: and was the only one printed. Measured on `#1637`:
    #:
    #: ```
    #: f3482                  fired=21   body runs 0
    #: cf:fighter-knight-f15  fired= 6   body runs 0
    #: f1704                  fired= 1   body runs 1
    #: m6086a5                fired=80   body runs 80
    #: ```
    #:
    #: So *"fired 21 times and did nothing"* read as "the body ran 21
    #: times and declined", and for `f3482` the truth is that it never
    #: ran -- which changes the diagnosis completely. A reader deciding
    #: whether a silent row is a board limitation or a broken row asks
    #: exactly this, and the number that looked like the answer was a
    #: different number. #1647.
    #:
    #: Counted by wrapping `.body` for the duration of one audit, which is
    #: one list append per run. `_body_runs` had to build that wrapper to
    #: answer the question once; it reads this field now.
    runs: int = 0
    #: How many blows were rolled at the owner of a row that waits for one. #2559.
    struck: int = 0
    #: How often the row's own watch changed something while its owner was struck. #2648.
    answered: int = 0

    @property
    def silent(self) -> bool:
        return not self.error and not (self.events & DID_SOMETHING)

    @property
    def idle(self) -> bool:
        """It asks whether its owner is the one struck, was struck, and nothing came of it."""
        return bool(self.struck and not self.answered and not self.error
                    and not self.silent and _asks_after_its_owner(self.ref))


def _weapon_words() -> dict[str, str]:
    """Every word a `requires_text` can name a weapon by, longest first.

    The same four things `query.holding` matches on -- a group, a property, a
    category, or the weapon's own **slug** -- built from the 117 printed weapons
    rather than listed here, so a weapon added to the table becomes askable for
    without touching this.

    **It was the ref's own tail**, `w.ref.split(":", 1)[1]`, which worked only
    while a ref was `w:<slugified name>`. #339 made the ref the compendium id,
    and that expression then raised `IndexError` on every weapon: a full sweep
    reported **2,602 rows raising** against a watermark of 0. Loud, immediately,
    and from the one instrument that reads every row -- which is the argument
    for paying its ten minutes before committing an engine change.
    """
    out: dict[str, str] = {}
    for w in chargen.PRINTED.values():
        if w.slug:
            out.setdefault(w.slug.replace("-", " "), w.ref)
        if w.group:
            out.setdefault(w.group, w.ref)
        for prop in w.properties:
            out.setdefault(prop, w.ref)
        # **"a thrown weapon" is not a property and three rows ask for one.**
        # The table spells the properties `light thrown` and `heavy thrown`, so
        # a Requirement reading "you must be wielding a thrown weapon" matched
        # nothing and the board handed nothing over -- which was invisible for
        # as long as those rows applied no gate, and made all three unusable the
        # moment they did.
        #
        # **A heavy one, and that is not arbitrary.** This key is 13 characters
        # and `heavy thrown` is 12, so longest-match-wins hands it every row
        # reading "needs a heavy thrown weapon" as well -- `p4559` went unusable
        # the first time I wrote this, because a dagger answered it. A heavy
        # thrown weapon satisfies both sentences and a light one satisfies one,
        # so the stricter reading is the safe one to stock. The docstring above
        # already warned about exactly this pair.
        if w.thrown is not None and "heavy thrown" in w.properties:
            out.setdefault("thrown weapon", w.ref)
    return dict(sorted(out.items(), key=lambda kv: -len(kv[0])))


_WEAPON_WORDS: dict[str, str] | None = None


_WIELDS: dict[str, list[str]] | None = None


def _wields_of(ref: str) -> list[str]:
    """What `power.wields` says this row's own text is about, gates first.

    Gates before riders, because failing a gate means the row is refused and
    failing a rider only means a weaker version of it -- so if the board can
    only satisfy one, it should be the one that decides whether the row runs.
    """
    global _WIELDS
    if _WIELDS is None:
        import json

        from combat_engine.db import game

        _WIELDS = {}
        for row, raw in game().execute(
            "SELECT ref, wields FROM power WHERE wields IS NOT NULL"
        ):
            found = json.loads(raw)
            _WIELDS[row] = [
                *found["gate_groups"], *found["gate_shapes"],
                *found["rider_groups"], *found["rider_shapes"],
            ]
    return _WIELDS.get(ref, [])


def _put_in_hand(world, caster: int, ref: str) -> bool:  # noqa: ANN001
    """Put one printed weapon in the caster's hands and wield it.

    Lifted out of the prose path below, which reads a Requirement for a
    weapon *word*; `_wanted_weapon` reads the body for a *ref*, and both
    want the same three lines. A copy, for the reason `chargen.spawn` takes
    one: `chargen.PRINTED` holds module-level singletons and `Cast.decay`
    reduces enhancement in place.
    """
    from dataclasses import replace as _replace

    from combat_engine.engine import Gear

    gear = world.get(caster, Gear)
    # **`IMPLEMENTS` and `SUPERIOR` as well as `PRINTED`**, because an
    # implement is in none of them. `chargen.PRINTED` holds 117 weapons
    # and **0** implements -- all eight live in `IMPLEMENTS`, keyed by an
    # invented ref, and the 35 armable superior ones in `SUPERIOR` -- so
    # a row naming `w:tome` or `w:staff` was handed nothing and the knob
    # that found the ref could not act on it. `#1167`.
    #
    # Measured: 39 rows name an implement ref, 1 on `silent_refs` and 2
    # on `never_refs`, so the verdict upside is three rows. Worth the
    # four lines because the alternative is a knob that reads a ref and
    # then silently declines it, which is the shape `#1068` and `#629`
    # were each about.
    arm = (chargen.PRINTED.get(ref)
           or chargen.IMPLEMENTS.get(ref)
           or chargen.SUPERIOR.get(ref))
    if gear is None or arm is None:
        return False
    held = _replace(arm)
    gear.weapons.append(held)
    gear.wield(held)
    _train(gear, held)
    return True


def _train(gear: Any, held: Any) -> None:
    """Count the handed-over weapon as one this character is trained with.

    `Gear.trained` withholds a weapon's proficiency bonus from a creature not
    trained with it (#242), and everything this function hands over is handed
    over **because a row demands it** -- so the character it stands in for is
    one that took the feat and is trained. Without this the harness would
    under-roll all 257 of those rows by 2 or 3 to hit, which changed no verdict
    when measured but makes every one of them a slightly wrong question.
    """
    current = getattr(gear, "trained", frozenset())
    if current:
        gear.trained = current | {held.ref}


def _any_weapon(want: str):  # noqa: ANN202
    """A printed weapon matching a group or a category, or None for a shape."""
    for arm in chargen.PRINTED.values():
        if arm.group == want or arm.category == want:
            return arm
    return None


@cache
def _asks_about_own_gear_src(src: str) -> bool:
    """Does this body ask about the weapon or implement its item sits on?

    Walked as an `ast`, never as a substring, for `#1093`'s reason: these
    rows are exactly the ones whose *docstrings* discuss `c.my_weapon` and
    `mine=True` at length -- `i1884x1`'s own note names both -- so a
    substring test would answer True for every row that merely explains
    the mechanism and the gate would be no gate at all.

    Two spellings, because they are the two doors onto the same fact:
    `c.my_weapon()` reads it and `c.gains_property(mine=True)` writes it.
    Both resolve through `Cast._my_item`, so a row using either is a row
    whose own gear has to be in hand for the board to say anything.
    """
    try:
        tree = ast.parse(textwrap.dedent(src))
    except SyntaxError:
        return False
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr == "my_weapon":
            return True
        if isinstance(node, ast.Call):
            for kw in node.keywords:
                if kw.arg == "mine" and isinstance(kw.value, ast.Constant) \
                        and kw.value.value is True:
                    return True
    return False


def _asks_about_own_gear(declared: object) -> bool:
    """`_asks_about_own_gear_src` over a declared row's body."""
    body = getattr(declared, "body", None)
    if body is None:
        return False
    try:
        return _asks_about_own_gear_src(inspect.getsource(body))
    except (OSError, TypeError):
        return False


def _hand_it_the_weapon(world: World, caster: int, declared: object) -> None:
    """Wield whatever the row's own Requirement says it needs.

    **257 rows name a weapon they need** -- a whip, a net, a bola, a light
    blade, something two-handed -- and the board dealt the build's default
    kit, so every one of them was gated false for the board's reason rather
    than its own. #209 counted twelve; it is twenty times that.

    **Both `requires_text` and `trigger`.** 184 rows say it in the
    Requirement and a further **73 say it only in the printed trigger** --
    "when you hit with a weapon attack using a net" is a gate on gear just
    as much as a Requirement is, and reading only the first left the net and
    whip proficiency feats UNUSED on a board that was now holding the net.

    Read off our own strings, not off the printed card. Both live in the
    tree beside the gate, in our words, so matching them is not parsing the
    book -- and the vocabulary is generated from the weapon table, so it
    cannot drift from what `query.holding` will accept.

    Longest match wins, which is the whole of the care needed: "light
    thrown" and "heavy thrown" both contain "thrown", and a bola is not a
    net.

    Cheap on purpose -- one equip at board time, **not** another dimension
    in `_attempts`. Gear variants there would multiply the 24 attempts a
    failing row already costs by the number of kits, and the failing tail is
    exactly where all of this instrument's time already goes.
    """
    global _WEAPON_WORDS

    from dataclasses import replace as _replace

    from combat_engine.engine import Gear
    from combat_engine.engine.query import holding

    gear = world.get(caster, Gear)

    wanted = " ".join(
        (getattr(declared, "requires_text", "") or "",
         getattr(declared, "trigger", "") or "")
    ).lower()
    # **"A hand free" is a grip this could only ever fill.** Everything below
    # *draws* something, and 15 rows ask for the opposite -- so a board whose
    # character happened to be holding a shield reported one UNUSED, which is
    # indistinguishable from a row that cannot work at all. That is the same
    # argument `_grip_for` gives for existing.
    # **A shield, and a holy symbol**, neither of which the board carries and
    # both of which a Requirement names. `chargen.HOLY_SYMBOL` is a constant
    # written for exactly this absence -- "the two implements nobody was
    # carrying" -- and appending to `gear.weapons` is enough to hold it,
    # because `Gear.held` is the weapons that are not stowed.
    #
    # Before the empty-hand branch below, and skipped when that one matches:
    # "wielding a shield" and "nothing in the other hand" are opposite
    # sentences and a row saying the second must not be handed the first.
    # **An item in the bag, which is one line and a `set`.** `Gear.carried`
    # is what the gate reads and nothing fills it on this board.
    if gear is not None:
        found = _CARRIES_ITEM.search(
            getattr(declared, "requires_text", "") or ""
        )
        if found and found.group(1) not in gear.carried:
            # A `list[str]`, not a set -- `.add` raised on all three rows
            # the first time, which `audit.py`'s own raise count caught
            # immediately.
            gear.carried.append(found.group(1))
    if gear is not None and not _EMPTY_HAND.search(wanted):
        if _WANTS_SYMBOL.search(wanted) and not any(
            w.ref == chargen.HOLY_SYMBOL.ref for w in gear.weapons
        ):
            gear.weapons.append(_replace(chargen.HOLY_SYMBOL))
        if _WANTS_SHIELD.search(wanted) and not gear.shield:
            # 1 is a light shield -- the number is the printed AC and Reflex
            # bonus, which `Gear.shield`'s own note records.
            gear.shield = 1
    if _EMPTY_HAND.search(wanted) and gear is not None:
        gear.shield = False
        # A hero dealt no blade of its own, as most wizards are, is lent one. #1955.
        kept = next((w for w in gear.melee if not w.two_handed), None) or next(
            _replace(w) for _, w in sorted(chargen.PRINTED.items())
            if "one-handed" in w.properties and not w.ranged and not w.two_handed)
        gear.weapons = [kept]
        gear.__post_init__()
        return
    if not wanted.strip():
        return
    if _WEAPON_WORDS is None:
        _WEAPON_WORDS = _weapon_words()
    if gear is None:
        return
    for word, ref in _WEAPON_WORDS.items():
        if word not in wanted:
            continue
        # Already satisfied by the build's own kit: a rogue has a dagger and
        # does not need a second one wielded over it.
        if holding(world, caster, word):
            return
        arm = chargen.PRINTED.get(ref)
        if arm is not None:
            # A copy, for the reason `chargen.spawn` takes one: these are
            # module-level singletons and `Cast.decay` reduces enhancement
            # in place.
            held = _replace(arm)
            gear.weapons.append(held)
            gear.wield(held)
            _train(gear, held)
        return
    # **The sentence first, the column as the fallback, and that order is
    # measured.** `power.wields` records a *group* -- a Requirement naming one
    # weapon is filed under that weapon's group, which is right for scoring and
    # lossy here. Asking it first broke three rows gated on an exact weapon
    # (`p13794` a dagger, `p13796` a bola, `p15912` shuriken): the column said
    # "light blade", the board handed over a short sword, and the gate failed.
    # The words resolve a weapon exactly; the column is what sees the **riders**,
    # which are not requirements and so appear in no sentence this function reads.
    # #237.
    for want in _wields_of(getattr(declared, "ref", "")):
        if holding(world, caster, want):
            return
        arm = _any_weapon(want)
        if arm is not None:
            held = _replace(arm)
            gear.weapons.append(held)
            gear.wield(held)
            _train(gear, held)
            return


#: Rows whose source could not be read, and why. Reported at the end of a
#: run rather than swallowed -- `scripts/CLAUDE.md`'s rule that an
#: instrument must not skip itself quietly.
UNREADABLE: dict[str, str] = {}


#: The three verbs that ask the board for a companion. Calls, with the
#: bracket, so a row *mentioning* one in prose is not one asking for one --
#: which is the whole of why the companion pose can be widened at all.
#: `#1411`.
#:
#: `c.beast(` is in the list for `#1343`'s sake: that verb asks what the
#: companion **is**, so a row calling it needs one standing before the
#: question means anything, and the category pose has nothing to stamp
#: without one. None of the four casualties calls it either -- none of
#: them so much as has the word "companion" in its body source, which is
#: the measurement that retired the "both mention a companion" argument.
_COMPANION_CALLS = ("c.companion(", "c.mount(", "c.familiar(", "c.beast(")


def _reads_a_companion(declared: object) -> bool:
    """Does this row's body ask the board for a companion?

    `#1411`'s first sub-fault. The pose was gated on `declared.cls`, which
    is `""` on all 2,536 feats, so it had never fired for one -- and 34 of
    the 188 rows that call these verbs are feats.

    **Measured against the four rows widening it cost last time.**
    `f1425b`, `f1491`, `f2150` and `f3236` each went from firing to UNUSED
    when the knob was opened to every row, because two of them trigger on
    a companion being *called* and a pre-fielded one makes that call
    no-op. None of the four **calls** any of these verbs: all four merely
    mention a companion, in prose or in a trigger's text. So this gate
    excludes every casualty by construction.
    """
    return any(call in _source_of(getattr(declared, "body", None),
                                  getattr(declared, "ref", "") or "")
               for call in _COMPANION_CALLS)


def _source_of(body: object, ref: str = "") -> str:
    """`inspect.getsource`, or `""` and a note of why it could not be read.

    **`getsource` raises more than `OSError` and that killed a wide sweep.**
    Three call sites here guarded `(OSError, TypeError)` only, and
    `inspect.getblock` tokenises the file from the function's recorded
    offset -- so a file whose line numbers have moved under an
    already-imported module raises `tokenize.TokenError` or `SyntaxError`
    instead, which escaped and failed the whole run with an unterminated
    string literal nobody could find. It did not reproduce on a stable
    tree, exactly as this file's own note about editing the tree mid-sweep
    predicts.

    **Not a swallow.** Every one of these three sites uses the text only to
    *search* it -- for a needle, for "expended", to build a string of what
    a row asks for -- so a failed read means "I could not look", which is
    what the existing `src = ""` branch already meant. What was missing is
    that nobody was told, and a spurious raise in the one number this
    project treats as inviolable costs real time while a real one hidden
    among spurious ones costs more. So the ref is recorded and the count is
    printed.
    """
    import inspect as _inspect
    import tokenize as _tokenize

    if body is None:
        return ""
    try:
        got = _inspect.getsource(body)  # ty: ignore[invalid-argument-type]
    except (OSError, TypeError):
        return ""
    except (_tokenize.TokenError, SyntaxError, IndentationError) as why:
        if ref:
            UNREADABLE[ref] = f"{type(why).__name__}: {why}"
        return ""
    return got + _closed_over(body)


def _closed_over(body: object) -> str:
    """The strings a **factory-built** row closes over, as quoted literals.

    **A standing blind spot in every knob that reads a row's source.**
    `inspect.getsource` on a closure returns the *factory*, so a row built
    by `_feature(ref, what)` shows the parameter name and never the word
    -- and `_wanted_by_word`, `_wanted_by_field`, `_wants_an_element` and
    `_wants_terrain` all decide what to pose by searching that text.

    Measured over the registry: **474** rows are factory-built, **453**
    of them close over at least one string, and **41** of the 474 are on
    `silent_refs`. `#1411` reports 767; it is 474 now, and the figure
    moved because the number of factory-built rows is a fact about how
    content is written rather than about this file.

    Appended as `"<word>"` literals rather than merged into the source,
    so the two kinds of knob are unaffected differently and on purpose:

    * a knob matching an **attribute** -- `w.ranged`, `c.terrain(` --
      cannot match a bare string, so none of them widens;
    * a knob matching a printed **word** sees the word the row really
      names, which is the whole point.

    So the widening is exactly the word-matching knobs, which is where
    the blind spot was.

    Tuples and sets are flattened one level, because a run of rows
    sharing a marker is the `_feature(ref, what)` shape `content/CLAUDE.md`
    names as the one allowed factory, and `what` is usually a tuple.
    """
    cells = getattr(body, "__closure__", None)
    if not cells:
        return ""
    words: list[str] = []
    for cell in cells:
        try:
            value = cell.cell_contents
        except ValueError:          # an unbound cell, mid-definition
            continue
        if isinstance(value, str):
            words.append(value)
        elif isinstance(value, tuple | list | set | frozenset):
            words += [x for x in value if isinstance(x, str)]
    if not words:
        return ""
    # One per line, quoted, under a comment that says what it is -- so a
    # reader of a `--verbose` dump or a diagnostic can tell the synthetic
    # text from the row's own.
    return ("\n# closed-over values, appended by audit._closed_over\n"
            + "".join(f'"{w}"\n' for w in sorted(set(words))))


#: A ref as it appears inside a row's declared trigger **text**.
#:
#: Word-bounded rather than anchored, because this reads prose: a trigger
#: says "you use cf:warlock-f1c10" and the ref is one word of it. The text
#: is what names other rows here -- the one rule in this repo forbids
#: names -- so it is the honest place to look, and it is declared data
#: where the predicate beside it is a closure. #1053.
_REF_IN_TEXT = re.compile(r"\b((?:cf|rt):[\w-]+|[pfim]\d+[a-z0-9]*)\b")


def _class_of_leg(leg: str) -> str:
    """The one class that owns this build leg, or "" when it is shared.

    `on_leg` records its name on the gate it returns, so a row's
    `requires=` says which fork it wants without a character to ask. What
    it does **not** say is the class, and for an item or racial row that is
    the only clue there is -- see `board`.

    Shared names answer "", deliberately. 12 of 75 are shared and the
    positional `fNsM` ones reach four classes, so guessing one would field
    a warlock row on a shaman as often as not.
    """
    if not leg:
        return ""
    owners = [c for c, bs in chargen.BUILDS.items()
              if any(b.name == leg for b in bs)]
    return owners[0] if len(owners) == 1 else ""


#: The two standing allies, recorded rather than dealt. #1190.
PARTY = ROOT / "scripts" / "fixtures" / "board_party.json"

#: How many parties the fixture holds, which is `TRIES` -- `_attempts`
#: walks `range(TRIES)` and nothing in the sweep asks for a seed outside
#: it. A caller that does (several `drivers` rules pass a literal) is
#: folded with `% PARTIES`, so the party is one of the eight recorded
#: rather than a ninth nobody has seen.
PARTIES = TRIES


def _pinned(rec: dict) -> chargen.Character:
    """A `Character` with every dealt axis supplied, so `spawn` deals none.

    `chargen.spawn` reads each axis as `who.<axis> or deal_<axis>(...)` --
    `powers`, `gear`, `race`, `race2`, `worships`, `background`, `feats`,
    `skills` -- so a record that fills all of them turns the dealer off
    entirely. Measured: an unpinned `Character` calls `dealt_hand`,
    `loadout`, `legal_feats`, `deal_race` twice, `deal_deity`,
    `deal_background` and `treasure`; a fully pinned one calls **none**.
    """
    from combat_engine.chargen import Magic

    return chargen.Character(
        rec["cls"], rec["level"], list(rec["powers"]),
        build=chargen.build_for(rec["cls"], rec["leg"]),
        feats=list(rec["feats"]),
        race=rec["race"], race2=rec["race2"],
        gear=tuple(
            Magic(ref=m["ref"], slot=m["slot"], plus=m["plus"],
                  enh_to=m["enh_to"], crit=m["crit"],
                  powers=tuple(m["powers"]), base=tuple(m["base"]))
            for m in rec["gear"]),
        skills=tuple(rec["skills"]),
        worships=rec["worships"], background=rec["background"],
    )


@cache
def _party() -> list[dict]:
    """The recorded parties, by seed.

    **Why this is a fixture and not a draw.** `audit.board` builds two
    standing allies through `chargen`, so every row in the corpus -- a
    monster row included, since the monster's victims are these -- had its
    board depend on the dealer. That is why `chargen/` is in `WIDE`:
    23,250 rows re-audited for a change to how characters are made.

    Recorded, the dependency becomes one question asked once -- *does the
    dealer still produce these?* -- which `drivers.board_party_is_what_the`
    `_dealer_makes` asks in seconds. Camille's call on `#1190`: *"having a
    preset group of characters for board testing, so that we can separate
    the impact of chargen from the rest of the system."*

    **Raises rather than falling back to dealing.** A missing fixture that
    silently dealt would put the dependency back with nothing saying so,
    which is the shape of every silent-selector bug in this file's history.
    """
    import json

    if not PARTY.exists():
        msg = (f"no recorded party at {PARTY.name} -- run"
               f" `audit.py --record-party`. Not dealing one instead:"
               f" that would restore the chargen dependency silently.")
        raise SystemExit(msg)
    return json.loads(PARTY.read_text())["parties"]


def _body_runs(refs: list[str]) -> int:
    """Rows whose verdict is non-silent and whose body never ran. `#1637`.

    `f3482` audited **green for its whole life** with its body never
    executed once. Its credited event was a `ConditionApplied` it cannot
    have caused -- its two branches are `c.cancel()` and
    `c.cure(PRONE)` -- so the credit came from the raw window, where any
    event landing inside the row's slice counts. And the credit was
    **board luck**: four different ways of adding one more bus
    subscription each flipped the verdict to SILENT, because the extra
    listener shifted the provocation enough that the stray event landed
    outside the slice.

    A green that any unrelated board change can delete was never
    evidence about the row, and nothing distinguished it from a real
    one. This is the measurement `#1637` asked for and could not get
    from the verdict: wrap `.body` in a counter, audit, and report every
    ref that comes out non-silent having run **zero** times.

    **The counting moved into `audit` itself and this reads
    `Result.runs`.** It used to install its own `.body` wrapper, which is
    the right measurement in the wrong place: the number answers a
    question every SILENT verdict raises, so it belongs on the verdict
    rather than behind a flag. `#1647`. Verified on the known case before
    being trusted either way: `f3482` runs 0 of 21 firings, `f1704` runs
    once, and `m6086a5` runs 20 times and emits `DamageSpared`.

    About **0.95s a row**, so the whole corpus is a little over six
    hours and this takes a ref list. It is not in `check.py`: the
    question is "which greens are luck", which is asked after a change
    to the harness rather than per commit.
    """
    from combat_engine.engine.dsl import REGISTRY

    bad: list[tuple[str, int, list[str]]] = []
    looked = 0
    for ref in refs:
        row = REGISTRY.get(ref)
        if row is None or getattr(row, "body", None) is None:
            continue
        try:
            got = audit(ref)
        except Exception as exc:                 # a raising row reports itself
            print(f"  RAISED   {ref}: {exc}", flush=True)
            continue
        looked += 1
        if got.events and not got.runs:
            bad.append((ref, got.fired, sorted(got.events)))
            print(f"  GREEN, BODY NEVER RAN   {ref}  offered={got.fired}"
                  f"  credited={sorted(got.events)}", flush=True)
    print(f"\n{len(bad)} of {looked} row(s) audit non-silent with 0 body"
          f" runs -- each is a green nothing in the row earned")
    return 1 if bad else 0


def _record_party() -> int:
    """Write `fixtures/board_party.json` from what the dealer makes today.

    **Recorded from the dealer, not hand-written**, which is the half of
    `#1190` that keeps the fixture honest: every party in it is a party
    `chargen` really produces, so freezing it cannot smuggle in a
    character the game cannot make. The gaps the dealer leaves -- no
    psionic, no two-weapon wielder -- are a separate decision and belong
    in a hand-written *addition*, not in place of this.

    **Captured off the dealers' own return values**, by wrapping them for
    the length of one unpinned spawn, rather than read back off the
    components. The components hold the *result* -- `Powers.known` after
    arming, `Skills.trained` after a feat has added one -- and feeding
    those back as inputs would drift: a second recording would pin what
    the first one's arming produced. The dealt value is the input, and
    only the dealer knows it.

    A re-record is a baseline write: its own commit, and read the
    per-field diff. `drivers` fails the moment it stops matching the
    dealer, which is what makes a re-record a decision rather than a
    reflex.
    """
    import json

    out = [_deal_party(seed) for seed in range(PARTIES)]
    PARTY.write_text(json.dumps({"parties": out}, indent=1, sort_keys=True) + "\n")
    print(f"recorded {len(out)} parties to {PARTY.name}")
    for i, p in enumerate(out):
        print(f"  seed {i}: ally {len(p['ally']['powers'])} dealt powers,"
              f" {len(p['ally']['gear'])} gear;"
              f" second {len(p['second']['powers'])} dealt powers")
    return 0


def _deal_party(seed: int) -> dict:
    """What the dealer makes for one seed, in the fixture's own shape.

    **One function, two callers**, which is the point: `_record_party`
    writes it and `drivers.the_board_party_is_what_the_dealer_makes` reads
    it to check the fixture still matches. A gate that captured the dealer
    its own way could drift from the recorder and report a difference that
    was only ever a difference in how the two looked.
    """
    import combat_engine.chargen.choices as choices

    # **`SCORED_CHOICES` is pinned, and the full suite is what taught me
    # to pin it.** The flag changes which powers the dealer picks, this
    # module sets it `False` at import for the board's own reasons, and
    # several `drivers` rules flip it to `True` around their own work. So
    # a recording made in one mode and a comparison made in the other
    # disagree on all 16 parties -- which is exactly what happened: the
    # gate passed standalone and failed inside `check.py --all`, because
    # standalone was a different measurement.
    #
    # Pinned here rather than in the gate, so the recorder and the gate
    # cannot be in different modes from each other whatever ran before.
    was_scored = chargen.SCORED_CHOICES
    chargen.SCORED_CHOICES = False
    try:
        return _deal_party_unscored(choices, seed)
    finally:
        chargen.SCORED_CHOICES = was_scored


def _deal_party_unscored(choices: Any, seed: int) -> dict:
    """`_deal_party`'s body, with the scoring flag already pinned."""
    here: dict[str, dict] = {}
    for who, cls in (("ally", "cleric"), ("second", "fighter")):
            seen: dict[str, list[Any]] = {}
            originals: list[tuple[Any, str, Any]] = []
            # **`feats_for` is on this list and not read off `Powers`**, and
            # the distinction is this function's own documented design
            # rather than a preference: the components hold the *result*
            # after arming, and feeding a result back as an input drifts --
            # a second recording would pin what the first one's arming
            # produced. `feats_for` is the dealer, parallel to `dealt_hand`,
            # and *"the feats this character has taken, drawn like its
            # powers are"* is its own description of itself.
            #
            # The first draft of this change read `known.all` and filtered
            # for `f\d+b?`. It produced the right answer on all 8 seeds and
            # was still wrong, for the reason three lines up.
            for name in ("dealt_hand", "deal_race", "deal_deity",
                         "deal_background", "treasure", "feats_for"):
                for mod in (chargen, choices):
                    fn = getattr(mod, name, None)
                    if not callable(fn):
                        continue

                    def wrap(n: str = name, f: Any = fn,
                             into: dict = seen) -> Any:
                        def spy(*a: Any, **k: Any) -> Any:
                            got = f(*a, **k)
                            into.setdefault(n, []).append(got)
                            return got
                        return spy
                    originals.append((mod, name, fn))
                    setattr(mod, name, wrap())
            try:
                world = World(bus=Bus(), grid=Grid(20, 16), rng=Rng(seed))
                eid = chargen.spawn(
                    world, chargen.Character(cls, 1, []), (5, 8))
            finally:
                for mod, name, fn in originals:
                    setattr(mod, name, fn)
            races = seen.get("deal_race") or []
            gear = (seen.get("treasure") or [[]])[0]
            from combat_engine.engine.components import Powers, Skills

            known = world.get(eid, Powers)
            skills = world.get(eid, Skills)
            here[who] = {
                "cls": cls,
                "level": 1,
                "leg": "",
                "powers": sorted((seen.get("dealt_hand") or [[]])[0]),
                # **Read off the spawned character, because `[]` was a
                # recorded value that meant "not recorded".** The comment
                # here used to say feats *"come out of the hand the dealer
                # built, which is where `spawn` puts them -- there is no
                # separate deal"*, and every clause of that is true: a feat
                # is an ordinary row in `Powers.known`, which is what lets
                # one arm itself and answer a trigger with no machinery of
                # its own. What did not follow is the `[]`. The dealt hand
                # this records as `powers` is `dealt_hand`'s return, and
                # `spawn` adds the feats *after* it -- so they were on the
                # character and in neither field. Measured over all 8
                # seeds: every one of the 16 characters carries one or two.
                #
                # Recorded and **not acted on**, which is Camille's ruling
                # on `#1674` -- *"If filling it in is necessary to achieve
                # that goal, then do it. Otherwise, take option 2."* Seven
                # rows are reached today *because* the board carries no
                # applied feat, so dealing one would trade an honest field
                # for seven rows that stop being audited. The condition is
                # not met; the field is a record.
                #
                # `[0]` for `dealt_hand`'s reason: measured, `feats_for` is
                # called **once** per character and returns the whole list,
                # so there is no per-feat call to concatenate here.
                "feats": sorted((seen.get("feats_for") or [[]])[0]),
                "race": races[0] if races else "",
                "race2": races[1] if len(races) > 1 else "",
                "gear": [{"ref": m.ref, "slot": m.slot, "plus": m.plus,
                          "enh_to": m.enh_to, "crit": m.crit,
                          "powers": list(m.powers), "base": list(m.base)}
                         for m in gear],
                "skills": sorted(getattr(skills, "trained", ()) or ()),
                "worships": (seen.get("deal_deity") or [""])[0],
                "background": (seen.get("deal_background") or [""])[0],
                "_known_after_arming": len(known.known) if known else 0,
            }
    return here


@dataclass
class _Marks:
    """What `board` recorded about one board, for the verdict to read.

    **These were three attributes stamped onto the `World` itself**, which
    cost two things. `ty` reported six unresolved attributes -- the
    engine's `World` declares none of them and never will, because they
    are an instrument's bookkeeping and not a fact about a fight. And a
    reader of `World` could not see them at all.

    Kept in a `WeakKeyDictionary` rather than a dict keyed on
    `id(world)`, which is the trap `content/CLAUDE.md` records at length:
    CPython hands a collected object's address to the next allocation, so
    an `id`-keyed store reads another board's marks as its own -- measured
    there at 3 collisions in 45 boards in a single call. A weak key
    cannot do that: the entry goes when the board does.
    """

    #: The effects standing before any trait was armed.
    setup: set[Any] = field(default_factory=set)
    #: The effects standing after arming, before the provocation.
    armed: set[Any] = field(default_factory=set)
    #: Where in the bus log the fight proper begins.
    cursor: int = 0
    #: **Effects the harness laid while carrying the row's OWN ref**, which
    #: `setup` and `armed` cannot hold because they are snapshots taken
    #: before the provocation runs.
    #:
    #: Three provocation passes build a `Cast` with `ref=ref` on purpose --
    #: *"so a rider reading 'an effect **your** attack bestowed' has the
    #: ref it is looking for"* -- and that is right for the pass and a lie
    #: to the verdict, which attributes an effect by exactly that field
    #: (`Effect.by`, #580). Two of the three end their hold afterwards; the
    #: one that returns on success does not, so a forged `Condition.DAZED`
    #: was left standing and read as the row's own work.
    #:
    #: Measured: five of the six rows `#1637` names were credited
    #: `ConditionApplied` off it with their bodies run **0 times**, `f3482`
    #: on 0 of 21 firings. So the harness records what it forged and the
    #: verdict subtracts it -- which keeps the pass's reason intact rather
    #: than taking the ref away from it. #1637.
    staged: set[Any] = field(default_factory=set)


#: One entry per live board. See `_Marks`.
MARKS: weakref.WeakKeyDictionary[Any, _Marks] = weakref.WeakKeyDictionary()


def _make_marks(world: Any) -> _Marks:
    """This board's marks, **made** -- for `board` to fill in.

    `_make_marks` and not `_mark`: this module already has a `_mark()`
    taking no arguments, and the first version of this shadowed it --
    `TypeError: _mark() takes 0 positional arguments but 1 was given`,
    at import of the first board.
    """
    got = MARKS.get(world)
    if got is None:
        got = _Marks()
        MARKS[world] = got
    return got


def _marks(world: Any) -> _Marks:
    """This board's marks, **read** -- and a loud failure without them.

    Separate from `_mark` above on purpose. These three were attributes
    stamped on the `World`, so a verdict that somehow reached a board
    `board()` had not prepared raised `AttributeError` -- loudly, naming
    the attribute. A single make-on-first-ask accessor would have turned
    that into an empty set and a cursor of 0, which is a verdict reading
    nothing and reporting it as a pass: the shape `scripts/CLAUDE.md`
    names as a check that cannot fail.

    So the write path makes the entry and the read path insists on one.
    """
    got = MARKS.get(world)
    if got is None:
        raise AssertionError(
            "this board was never marked by `board()`, so the verdict "
            "would be read against an empty setup and a cursor of 0"
        )
    return got


def board(ref: str, seed: int, pose: bool = False,
          arm: str = "", element: bool = False,
          terrain: str = "", chassis: str = "") -> tuple[World, int, set[str]]:
    """The board, with `chargen.SCORED_CHOICES` pinned for the whole build.

    **A one-line wrapper, and the pin is the point.** `_board` below is the
    board; this exists so that every draw inside it -- the party, and the
    caster's own gear and powers -- happens in the mode this module
    documents at the top of the file, rather than in whatever mode the
    calling process left the flag in.

    Inside an `audit.py` run this is a **no-op**: the flag is already False
    throughout, set at import, so no verdict and no baseline can move.

    Inside `drivers` it is the fix for `#1362`. Every rule imports `audit`
    function-locally, so the *first* rule in a run to reach that import
    flipped the flag off for the rest of the process while
    `drivers.main` set it back to True before each rule -- which gave the
    first rule the unscored board and all the others the production one.
    Measured on `board("p3464", 1)`:

        SCORED_CHOICES=False   w3610, w3631, w:rod
        SCORED_CHOICES=True    w:ki-focus, w3678, w3631, w:rod, w3660, w3610

    With a ki focus in the main hand there is no weapon in it, so `usable`
    refuses any `Keyword.WEAPON` row for *"requirement not met"* -- which
    is how `drivers.narrow_params` came to pass standalone and fail in the
    suite, reporting a broken facility when the row had simply been refused
    for want of a weapon. Four rounds of diagnostics to find.

    **The existing pin around `_deal_party_unscored` is left alone**, and
    not because it is now redundant. It still guards that function when it
    is called directly, and this tree's rule is that a guard reported "no
    longer needed" is usually a check that stopped firing rather than a
    fault that went away. Two pins of the same flag cost nothing.

    A measurement that depends on what ran before it is not a measurement.
    """
    was_scored = chargen.SCORED_CHOICES
    chargen.SCORED_CHOICES = False
    try:
        return _board(ref, seed, pose, arm, element, terrain, chassis)
    finally:
        chargen.SCORED_CHOICES = was_scored


#: What `_board` needs to know about the caster a row should be fielded on.
#:
#: **Extracted from `_board` so the fingerprint and the board cannot
#: disagree**, which is `#1192`'s remaining half. `_caster_prints` derived
#: its key from the row's own `cls`, and that cannot reach the 7,070 rows
#: whose `cls` is a theme, a race, a skill, an item, a disease or a poison
#: -- every one of which still gets a dealt caster, from the fallback at
#: the bottom of this function. Deriving the key here means one answer in
#: one place, the same reason `query.action_barred` was lifted.
#:
#: Nine fields because `_board` reads nine of these locals after the
#: decision. `gate` is the gate OBJECT and not a flag, because
#: `_atoms(gate, "race")` reads it further down.
class CasterFacts(NamedTuple):
    cls: str
    carried: bool
    racial: bool
    skilled: bool
    diseased: bool
    skill_word: str
    worn_race: str
    gate: object
    leg_ref: str


#: Who casts through each kind of implement, and who does where the card names a source.
_CASTS_THROUGH = {
    "holy symbol": {"": "cleric"},
    "totem": {"": "druid"},
    "rod": {"": "warlock", "divine": "invoker"},
    "wand": {"": "wizard"},
    "tome": {"": "wizard"},
    "orb": {"": "wizard", "psionic": "psion"},
    "staff": {"": "wizard", "divine": "invoker", "primal": "druid", "psionic": "psion"},
}


#: A card about the wielder's own attacks or powers. The rest ("an enemy hits you", "use
#: this symbol as a totem") stay on the hero they always had.
_OWN_CASTING = re.compile(
    r"^(?!trigger: an (?:enemy|ally))"
    r".*(?:\byou (?:hit|miss|use|make|attack|score|reduce|deal|drop|daze)\b|\byour\b|"
    r"\b(?:powers?|attacks?|made|dealt) (?:through|using|with)\b|\battack with\b)", re.S)


@cache
def _caster_through(ref: str) -> str:
    """The class to try an implement's card on: one that casts through it, or "".

    They all went to a fighter or a ranger with two blades, who holds no orb and knows
    no spell. So a card that answers "a hit with this orb" was only ever tried with a
    sword, and passed. #1986.
    """
    from combat_engine.db import game

    row = game().execute(
        "SELECT i.base, b.spec FROM item_block b JOIN item i ON i.ref = b.item_ref "
        "WHERE b.ref = ? AND i.slot = 'implement'", (ref,)).fetchone()
    kinds = json.loads(row["base"] or "[]") if row is not None else []
    casters = _CASTS_THROUGH.get(kinds[0], {}) if kinds else {}
    said = (row["spec"] or "").lower() if casters else ""
    if not _OWN_CASTING.search(said):
        return ""
    return next((cls for source, cls in casters.items() if source and source in said),
                casters.get("", ""))


def caster_facts(ref: str, declared: Any) -> CasterFacts:
    """Which class `_board` fields a row on, and the flags it reads with it.

    Pure in `(ref, declared)`, which is what makes `#1192`'s fingerprint
    possible: the key can be computed for all 23,904 rows without building
    a single board.

    The body is `_board`'s own, moved verbatim -- every comment with it,
    because each one records a row that was fielded wrongly once.
    """
    # A classless row -- the engine's own basic attacks -- is fielded on
    # whoever can hold it. `rba` is a ranged basic attack and no fighter
    # build owns a bow, so fielding one refused the row for a reason
    # that says nothing about the row.
    # **`cls="item"` is not a class.** A magic item is a base item with
    # properties laid on top, so its rows belong to whoever is holding
    # it -- and boarding one as a character class put `"item"` straight
    # into `chargen.CLASSES` and raised, which is every row of the
    # weapon slot.
    carried = declared.cls == "item"
    # **A race is not a class either.** A racial power carries its race
    # in `cls` -- `r33` -- and `chargen.CLASSES[...]` raised on every
    # one of the 155 of them. The race is a `race=` on the character
    # and the class underneath it is free, so it takes the same
    # fighter-or-ranger fallback a classless row does.
    #
    # A racial *trait* says its race in its ref instead, `rt:r33-...`,
    # and carries no `cls` at all -- so it was being fielded on a
    # character of no race, which is the one thing a racial trait
    # needs.
    # By the shape of the ref, not by membership in `chargen.RACES`:
    # that holds the 46 a character may be, and `r67` is a race with
    # rows written for it that nobody can play. Fielded as a class it
    # raised; fielded as a race that does not exist it is a raceless
    # character, which is the honest answer.
    racial = bool(RACE_REF.match(declared.cls))
    # **Nor is a theme.** A theme power carries the theme's alias ref
    # in `cls` -- `x7_642` -- for exactly the reason a racial power
    # carries its race's: a printed name in that column would be a
    # leak. `chargen.CLASSES[...]` raised on every one of the 509 of
    # them, so the whole theme wave audited as broken rows rather
    # than as rows nobody could board. `wild talent` is the same
    # thing with no owner entity to alias, and is spelled in lower
    # case so it can never read as one of the 25 classes.
    #
    # Nothing selects a theme, so unlike a race there is nothing to
    # put on the character: it takes the classless fallback, which
    # is the honest answer for a row a character reaches by a route
    # that does not exist yet.
    themed = bool(THEME_REF.match(declared.cls)) or declared.cls == "wild talent"
    # **Nor is a skill.** A skill power carries the skill in `cls` --
    # `acrobatics` -- which is `#999`'s import decision and the only
    # thing that makes one identifiable, since the compendium gives them
    # no category and no empty class. `chargen.CLASSES[...]` would raise
    # on every one of the 134, exactly as it did for the races, themes
    # and item rows above, so all 134 would have reported as broken rows
    # rather than as rows needing a trained character.
    #
    # Unlike a theme, there **is** something to put on the character:
    # the row is held only by somebody trained in the skill, so the
    # training goes on as `skills=` below and the class underneath is
    # free. Off `engine.skills.SKILLS`, which is the vocabulary the ETL
    # already validates these against, rather than a second list here.
    # `getattr`, not `declared.cls`, for the reason the `gate_leg` read
    # below gives: `get(ref)` is typed `Power | None` and this branch has
    # no guard, so the neighbouring `declared.cls` reads are carried in
    # the `types` baseline and a new one is not. Two more blessed
    # diagnostics for a convenience is the wrong trade.
    skill_word = (getattr(declared, "cls", "") or "").lower()
    skilled = skill_word in _skill_words()
    # **Nor is a disease, which is the fifth thing in this column that
    # is not a class.** A disease row carries the literal word
    # `disease` in `cls` -- `#948`'s package design, lower case so it
    # can never read as one of the 25 -- and `chargen.CLASSES[...]`
    # raised on every one of them, exactly as it did for the items,
    # races, themes and skills above. Found by three authoring agents
    # independently, each reporting all five of its rows as RAISED.
    #
    # Unlike a theme there is something to put on the character: the
    # row is only ever run against a stage, so the stage goes on below
    # and the class underneath takes the classless fallback.
    diseased = skill_word == "disease"
    # **`cls="poison"` is a third word that is not a class**, beside
    # `"disease"` above and the skills before it. Without this the
    # fallback below fed `poison` to `chargen.spawn`, which looks a
    # class line up by word and died on `KeyError: 'poison'` -- all
    # seven rows in `content/poisons` reported RAISED for the
    # harness's reason rather than their own, which is exactly what
    # the disease note beside it records happening three times. #1452.
    dosed = skill_word == "poison"
    wears = ref[3:].split("-")[0] if ref.startswith("rt:") else declared.cls
    worn_race = wears if wears in chargen.RACES else ""
    gate = _gates().get(ref)
    # A feat carries no class of its own -- `Power.cls` is "" on all
    # 2,536 of them -- so this fell through to fighter or ranger every
    # time, and a feat printed "Prerequisite: cleric" was fielded on a
    # fighter that could never satisfy it. `feat.prereq` names the
    # class for 1,022 of them and every name it uses is a real one.
    gated = next((c for c in _atoms(gate, "class") if c in chargen.CLASSES), "")
    # **And the class a `requires=on_leg(...)` implies**, which is the
    # only thing that names it for an item row. A rod printing "one of
    # your primary vestiges" carries `cls="item"`, so it took the
    # fighter-or-ranger fallback and was posed on a striker who has no
    # such pact: the row fired, declined correctly, and reported SILENT
    # for the board's reason rather than its own. #1042.
    #
    # **Only where the leg name belongs to exactly one class.** Measured:
    # 63 of 75 leg names are owned by one class and 12 are shared --
    # `elemental` is shaman's and warlock's, and the `fNsM` positional
    # ones are up to four classes at once, which is #235's finding.
    # A shared name answers nothing, so it falls through to the existing
    # fallback rather than picking one, which is the fail-open direction.
    # `getattr` down the whole chain, because `get(ref)` is typed
    # `Power | None` and this branch has no guard -- the neighbouring
    # `declared.cls` reads are in the `types` baseline and a new one is
    # not, so the honest spelling is the defensive one.
    gate_leg = getattr(getattr(declared, "requires", None), "leg", "")
    # **And the leg named by the row this one's trigger waits on**, when
    # it declares none of its own. `#1042` taught this to read a leg off
    # a row's *own* `requires=`; one indirection put it back out of
    # reach. `f292` is a feat with no gate whose trigger is the star
    # pact's boon card -- only a star-leg warlock can use that card, so
    # only a star-leg warlock can make the feat fire, and the board had
    # nothing to read. It posed a warlock on whatever leg came first and
    # reported UNUSED on a correct row.
    #
    # **Two rows in the corpus**, measured: `f292` and `i3410p1`. Small,
    # and the shape is not -- a feat or an item riding a card that a
    # build leg gates is how every pact, oath, tradition and tactic is
    # written. `i3410p1` is the one that shows why this is worth the
    # lines: it is `cls="item"`, so with no leg to read it took the
    # fighter-or-ranger fallback and was posed on a class that cannot
    # hold the swordmage at-will its trigger names.
    #
    # Off the declared **trigger text**, not the predicate: the
    # predicate is a closure and the text is data. #1053.
    leg_ref = ref
    if not gate_leg:
        for named in _REF_IN_TEXT.findall(getattr(declared, "trigger", "")
                                          or ""):
            other = getattr(get(named), "requires", None)
            if (found := getattr(other, "leg", "")):
                gate_leg, leg_ref = found, named
                break
    legged = _class_of_leg(gate_leg) or (_caster_through(ref) if carried else "")
    cls = (not carried and not racial and not themed and not skilled
           and not diseased and not dosed and declared.cls) or (
        gated or legged
    ) or (
        "ranger" if declared.reach.kind in ("ranged", "area_burst") else "fighter"
    )
    return CasterFacts(cls, carried, racial, skilled, diseased, skill_word,
                       worn_race, gate, leg_ref)


def _board(ref: str, seed: int, pose: bool = False,
           arm: str = "", element: bool = False,
           terrain: str = "", chassis: str = "") -> tuple[World, int, set[str]]:
    """A caster with the row, four creatures in reach, and the fight started.

    The third value is what got emitted while the encounter was starting,
    which is where a trait does its work.

    `arm` puts one named weapon in the caster's hands, for the rows whose
    printed clause is "when you wield X, X gets better" -- see
    `_wanted_weapon` and `_attempts`. Off unless a row has already shown
    nothing on every other arrangement, so it carries no collateral.

    `terrain` dresses the floor with **one** printed terrain word, for the
    55 rows whose clause asks about the weather. Empty by default and the
    board stays what it has always been: dry, bare, and lit only by
    `#539`'s "bright unless a light word says otherwise". Off unless the
    row has shown nothing every other way, same as `arm`. #1087.
    """
    world = World(Grid(24, 16), Rng(seed), Bus())
    # **Before anything spawns.** `Encounter.start()` arms every trait, and
    # a trait gated on the weather has to find the weather already there --
    # dressing the floor afterwards would arm it on a dry board and then
    # flood it, which is the ordering fault `#976`'s rest-scene note
    # records in the other direction.
    if terrain:
        # A `set`, not a `frozenset`: `World.terrain` is declared `set[str]`
        # and `ty` refuses the narrower type. Nothing here mutates it, so
        # immutability bought nothing worth a diagnostic.
        world.terrain = {terrain}
    # **The floor is made of something**, for the same ordering reason as
    # the weather above. `Grid.ground` is `""` on an undressed board, and
    # `c.surface` is False on an unrecorded floor by design -- so a row
    # gated on what is underfoot reads SILENT for the board's reason
    # rather than its own, which is exactly the misreading
    # `audit-unused-means-the-board-never-asked` is about. `f3719` is the
    # row that found it.
    #
    # `stone` because it is the commonest word in `terrain._GROUND` and
    # because a dungeon floor is what most of these cards assume. A row
    # wanting a different material has to pose its own board; this is the
    # default, not a claim about every card.
    world.grid.ground = "stone"
    # **`REGISTRY[ref]`, not `get(ref)`.** `get` answers `Power | None`
    # and this function reads `declared.cls` and `declared.reach` in nine
    # places without a guard -- so a ref the registry does not hold used
    # to die on `AttributeError: 'NoneType' object has no attribute
    # 'cls'`, naming neither the ref nor the caller. Every caller walks
    # `REGISTRY` for its work list, so a miss is a caller bug and a
    # `KeyError` naming the ref is the right failure.
    declared = REGISTRY[ref]
    named: list[str] = []
    # Set before the branch, because the stage is put on the board well
    # after it and a monster row never reaches the `else` that computes
    # this. The first version read it unconditionally and `m145a0` --
    # which three `drivers` rules build a board from -- died on an
    # `UnboundLocalError` rather than on anything to do with diseases.
    diseased = False
    # Same hoist, same reason, and the two reads it feeds are 600 lines
    # below. The `else` branch computes the class the caster is actually
    # dealt -- which is never empty, since it falls back to fighter or
    # ranger -- and a monster row never reaches it. #1411.
    cls = ""

    if MONSTER_ABILITY.match(ref):
        caster = loader.spawn(world, ref.split("a")[0], (6, 8), team=Team.ENEMY)
        # Only if `loader.spawn` did not already know it, which it does for
        # every declared row. Appending regardless put the ref in twice, so
        # the dispatcher offered it twice and every triggered monster row
        # paid out twice in the log the log is read to count.
        known = world.need(caster, Powers).known
        if ref not in known:
            known.append(ref)
        # A second of its kind, so a row reading "an ally within 10" has
        # one. A lone monster on a board of enemies can never satisfy its
        # own trigger, and several rows are about their friends.
        mate = loader.spawn(world, ref.split("a")[0], (7, 9), team=Team.ENEMY)
        # **And wounded, for the rows that ask.** The copy is spawned at
        # full health, and a character caster's ally is not: `board` wounds
        # the cleric it spawns to half, because "a great many powers heal
        # one". A monster row gets neither that cleric nor that wound -- its
        # only ally is this copy -- so every monster row healing or helping
        # a *bloodied* ally landed on nobody who needed it.
        #
        # Three `KNOWN_SILENT` entries were paying for exactly this, each
        # with a by-hand proof already recorded beside it:
        #
        #     m1585a6   heals a bloodied ally -- proven to heal 15 when one is
        #     m350a2    grants a bloodied ally an attack -- proven to swing
        #
        # A third, `m822a4`, reads "heals undead allies in a burst; the
        # board's one ally is unhurt" and that reason is **wrong**: its body
        # gates on `c.is_kind("undead", on=c.target)` and never asks about
        # hit points at all. The gate below answers False for it, correctly
        # -- it belongs to the *kind* half of this board limit, which is a
        # different pose.
        #
        # **Only for the rows that ask**, which is the whole argument of
        # #856: the board poses the caster 48 ways and nobody else at all,
        # and wounding this copy for all ~15,000 monster rows to serve a
        # handful is a corpus-wide baseline move. `_wanted_weapon` is the
        # precedent -- a state posed per row, carrying no collateral for
        # anyone who did not name it.
        if mate is not None and _asks_a_bloodied_ally(ref):
            from combat_engine.engine import Health as _Health

            mate_health = world.need(mate, _Health)
            mate_health.hp = max(1, mate_health.max_hp // 2)
        # **And a creature type, for the rows that ask about their friend's.**
        # `#1124`. The ally is a copy of the caster, so a row helping an
        # undead ally is posed against a humanoid twin -- five excuses say
        # exactly that, one of them *"wants an ally of a kind its own copy is
        # not"*.
        #
        # Laid as an effect, which is what `query.kinds_of` reads: the same
        # mechanism `c.set_origin` and `dummy.spawn(types=)` use, so it needs
        # no second creature and no fake row in the monster table.
        #
        # The label leads with `audit:setup` deliberately -- `_claimed`
        # credits a label's first token, and the board laid this rather than
        # the row, so the row must not be credited for its own pose.
        wants = _asks_an_allys_kind(ref)
        if mate is not None and wants:
            kinder = Cast(world=world, me=caster, ref="audit:setup")
            for word in wants:
                kinder.effect(f"audit:setup origin:{word}",
                              until=When.ENCOUNTER, on=mate)
        # **And a body, for the rows that reach for one.** `#1124`, on
        # Camille's ruling that a corpse is a creature at or below
        # `dying_at` -- which is what `resolve._die` already produces, so
        # this poses the engine's own death rather than a new concept.
        #
        # A **third** creature, not the ally above: killing that one would
        # take away the live ally the kind pose exists to provide, and five
        # of these rows want a dead ally *of a kind*, so they need both at
        # once.
        #
        # Both halves set, or the board holds a half-corpse. `query.alive`
        # reads `hp > dying_at` and `_die` does the rest -- the DEAD
        # condition, the bereavement, and lifting the body off the grid so
        # a row may walk into its square. Setting hit points alone leaves a
        # corpse that is still an occupant.
        if _asks_for_a_corpse(ref):
            from combat_engine.engine import Health as _CorpseHealth
            from combat_engine.engine.resolve import _die

            body = loader.spawn(world, ref.split("a")[0], (8, 9),
                                team=Team.ENEMY)
            if body:
                corpse_health = world.need(body, _CorpseHealth)
                corpse_health.hp = corpse_health.dying_at
                _die(world, body)
                # The same kind words as the live ally: "raises a destroyed
                # **undead** ally" asks both questions of one creature.
                if wants:
                    kinder = Cast(world=world, me=caster, ref="audit:setup")
                    for word in wants:
                        kinder.effect(f"audit:setup origin:{word}",
                                      until=When.ENCOUNTER, on=body)
        foe_team = Team.PC
    else:
        facts = caster_facts(ref, declared)
        cls = facts.cls
        carried = facts.carried
        racial = facts.racial
        skilled = facts.skilled
        diseased = facts.diseased
        skill_word = facts.skill_word
        worn_race = facts.worn_race
        gate = facts.gate
        leg_ref = facts.leg_ref
        # Its class features come too. A row that triggers on a *cursed*
        # enemy dropping needs the thing that curses, and a caster holding
        # only the row under test can never satisfy its own precondition.
        #
        # **Not for a race.** A class's level-0 rows are features, and
        # every one of them is true of the character at once. A race's are
        # the *one* racial power the page tells you to choose -- `r33`
        # prints seven and you take one -- so sweeping them all in deals a
        # character seven encounter powers it never had. `chargen.spawn`
        # already hands over what the race actually grants, off
        # `RaceLine.granted`.
        # **And not another chassis's, which is `#1263`.** This line is
        # where "both chassis at once" came from, and the issue looked for
        # it in `chargen` -- measured there and the dealer is innocent:
        # `loadout` and `spawn` answer 8 blackguard rows or 9 cavalier
        # ones at every level and never mix. The caster held **8** `cf:`
        # rows at spawn and **70** after this board, 35 cavalier and 32
        # blackguard.
        #
        # The comment above is still right that a class's level-0 rows are
        # all true of the character at once. It is right **within** a
        # chassis: `cf:paladin-cavalier-f13` and
        # `cf:paladin-blackguard-f17` are the same trigger and the same
        # number pointing at opposite recipients, so a board holding both
        # reads as one row pointing both ways, which is how `#1263` was
        # found.
        #
        # Narrowed only when the ref **names** a chassis -- 693 rows
        # across 25 class/chassis pairs, 12 classes having more than one.
        # A power, feat or item of such a class names none, so there is no
        # answer in the ref and it keeps the union it has today. That
        # remainder is on the issue rather than guessed at here.
        # **Or the chassis this attempt names**, for a row whose own ref
        # carries no answer. `#1638`: 2,192 rows of a multi-chassis class
        # name none -- a power, a feat, an item -- because the class does
        # not belong to one chassis, so the union is what they got and
        # `#1263`'s four miscounting rules were the cost. Camille's call,
        # on the pick that restricts this to the rows that read a class
        # feature: *"your pick is good"*. The axis is in `_attempts`.
        mine = chassis or _chassis_of_ref(ref)
        features = [] if racial else sorted(
            p.ref for p in REGISTRY.values() if p.cls == cls and p.level == 0
            and (not mine or not _other_chassis(p.ref, cls, mine))
        )
        # **A feat goes in `feats=`, not in `powers=`.** Both end up in
        # `Powers.known`, so the difference is invisible until you look at
        # what reads the other field: `chargen.proficiency` hands over the
        # arms a feat grants and `chargen.power_swap` takes back the card
        # a feat trades for. Neither looks at `powers`, so the 54 feats
        # declaring `proficiency=("w3660",)` were audited on a character
        # that had never been given the weapon they exist to grant.
        a_feat = not carried and not declared.cls and ref.startswith("f")
        # And the race its prerequisite names, so `meets` and `c.build`
        # can answer honestly. A race is not dealt automatically for the
        # reason `Character.race` gives; naming one the card asked for is
        # a different thing.
        race = worn_race or next(iter(_atoms(gate, "race")), "")
        # An item asks in its body: "if you are an r4, this bow ...". #2388.
        if not race and declared.cls == "item":
            asked = re.search(r'c\.race_of\(on=c\.me\) == "(r\d+)"', _source_of(declared.body, ref))
            race = asked[1] if asked else ""
        # **Not for a trait.** A trait is credited with whatever effect is
        # live on the caster after arming, and a granted sibling arms at
        # the same moment -- so a trait that installs nothing would pass
        # on its neighbour's work. Traits are never UNUSED anyway, which
        # is what siblings are here to fix.
        named = [] if _is_trait(declared) else _siblings(ref)
        # **Bound once, and the narrowing is why.** `declared` is
        # `Power | None`, so every `declared.level` is a `types`
        # diagnostic; this file carries one for the `Character(...)` call
        # below already and a second read added another. One local serves
        # both and nets the file back to its baseline.
        at_level = max(1, declared.level if declared is not None else 1)
        # **And a power to trade, for a `Swap.pool` row.** `#1114`. The
        # hand below is composed rather than dealt, so it holds no daily
        # or encounter attack -- and a row whose whole effect is trading
        # one away then has nothing to do and reports silent. See
        # `_pooled_trade_for`; a row that does not ask this gets `""`.
        trade_bait = _pooled_trade_for(ref, cls, at_level)
        at_level = max(at_level, getattr(REGISTRY.get(trade_bait), "level", 1))
        # Siblings first, so a second card's parent is armed before it.
        #
        # **Deduplicated, and `#1263` found the one case.** `features` is
        # every level-0 row of the class, so a row that *is* one of those
        # was in the hand twice -- `cf:paladin-cavalier-f13` measured on
        # its own board arrived as two cards. `dict.fromkeys` keeps the
        # order, which is load-bearing: the comment above and the
        # `keep=` pin below both depend on it.
        hand = list(dict.fromkeys(
            [*named, *features] if a_feat else [ref, *named, *features]))
        if trade_bait and trade_bait not in hand:
            hand.append(trade_bait)
        # **The row under test is pinned out of the swap.** This hand holds
        # every level-0 feature of the class, six of which carry a `Swap`
        # that takes "the lowest qualifying power" -- and in a composed
        # hand that is the row being measured. 92 warlock and paladin
        # dailies were traded away by their own board and reported as
        # unusable. `chargen.power_swap(keep=)` has the argument and the
        # measurement behind choosing it over composing the hand
        # differently.
        caster = chargen.spawn(
            world,
            chargen.Character(
                cls, at_level, hand,
                build=chargen.build_for(cls, leg_ref),
                feats=[ref] if a_feat else [],
                race=race,
                # **The training a skill power needs to be held at all.**
                # Pinning `skills` also stops `spawn` dealing its own set,
                # which is what makes the pose answer the row's question
                # rather than the dealer's: a row gated on being trained in
                # one skill, audited on a character trained in whatever the
                # seed gave it, would report SILENT for the board's reason.
                skills=(skill_word,) if skilled else (),
            ),
            (6, 8),
            keep=frozenset({ref}),
        )
        # The item itself, at the bottom rung of its ladder, so that a body
        # reading "equal to the enhancement bonus" has a number to read and
        # `Weapon.item` says which magic the carried weapon is.
        #
        # **Its own columns, not a guess.** This hardcoded `slot="weapon"`
        # and `enh_to="attack_damage"` for every item in the game, and only
        # 447 of the 2,491 item rows are weapon-slot -- so a suit of armour
        # was audited as a sword. Worse, `enh_to` decides which half of
        # `equipment.equip` runs: forcing `attack_damage` meant
        # `_defence_mods` had never run once in the whole audit, so no
        # armour or neck item had ever laid the bonus it exists for.
        if carried:
            from combat_engine.engine.components import Magic
            from combat_engine.engine.equipment import equip

            block = ITEM_BLOCK.match(ref)
            item = block.group(1) if block else ref.split("x")[0].split("p")[0]
            # A ref `game.db` does not carry still has to be fielded, or
            # the row reports unusable for the importer's reasons rather
            # than its own.
            magic = chargen.magic_for(item, powers=(ref, *named)) or Magic(
                ref=item, plus=1, powers=(ref, *named)
            )
            equip(world, caster, magic)
            # **And something to loose it with.** A quiver of magic arrows
            # on a ranger holding two blades is never drawn -- `ammunition.nock`
            # asks what is in hand -- so every ammunition property
            # reported UNUSED for the board's reason rather than its own.
            # Exactly the `rba` case above: the build owns no bow.
            if magic.slot == "ammunition":
                from combat_engine.engine import Gear

                bow = chargen.launcher_for(next(iter(magic.base), ""))
                gear = world.get(caster, Gear)
                if bow is not None and gear is not None:
                    gear.weapons.append(bow)
                    gear.wield(bow)
            # **And onto the weapon, when chargen already dealt a magic
            # one.** `equipment.equip` puts a weapon-slot item on a weapon
            # that has no magic of its own; this build's axe already carries
            # chargen's, so the item under test reached no weapon at all and
            # `c.my_weapon()` -- "the weapon *this row's item* sits on" --
            # answered None. Every row phrased "using this weapon" was then
            # unprovable by construction, however it was posed.
            #
            # Measured on two boards, which is what shows it is the clash
            # and not the mechanism:
            #
            #     i1688p1  weapons=[('w3612', item='i2882')]  my_weapon=None
            #     i2842x1  weapons=[('w3612', item='i2842')]  my_weapon=w3612
            #
            # The second works because nothing else had claimed the axe. So
            # the item under test takes it: the board exists to exercise one
            # row, and the weapon it belongs to is the one that should carry
            # it. Chargen's own magic is what gives way, because it is
            # incidental here and the row under test is not. #699.
            # **Exactly one weapon, and a real one.** #1147. The loop here
            # stamped the first weapon whose item differed and stopped --
            # which is one stamp, but `equipment.equip` has already made
            # one of its own on a weapon that had no magic. With a single
            # weapon in hand those are the same weapon and nothing shows;
            # once the character carries two, the item under test ends up
            # on **both**:
            #
            #     i1150x1   w3612 item='i1150'   w:holy-symbol item='i1150'
            #
            # So a magic weapon's clause was laid on an implement as well,
            # and `c.gains_property(mine=True)` -- which matches on
            # `Weapon.item`, correctly -- paid twice. Measured on a random
            # sample of 120 of the 1,020 item rows: **7** boards in that
            # state, so on the order of 60 rows.
            #
            # `#1135` is what surfaced it, by reordering the chargen draw
            # so some characters take a feat granting an implement. The
            # board had been single-weapon for every one of these rows
            # until then, which is why `#699`'s note says "the one weapon
            # it deals" and was true when written.
            #
            # **A real weapon over an implement**, because a weapon-slot
            # item's clause is about something you hit with -- and because
            # which one gets it was previously decided by list order,
            # which is not a decision.
            if magic.slot == "weapon":
                from combat_engine.engine import Gear as _Gear

                gear = world.get(caster, _Gear)
                weapons = list(gear.weapons if gear is not None else [])
                takes_it = next(
                    (w for w in weapons if w.group != "implement"),
                    next(iter(weapons), None),
                )
                # **No clearing branch, and it was measured out rather
                # than argued out.** I wrote one -- "if another weapon
                # already carries the item under test, take it off" -- and
                # a plant disabling it left all 121 sampled boards
                # **byte-identical**. Naming the carrier is sufficient:
                # `equipment.equip` puts a weapon-slot item on a weapon
                # with no magic of its own, which is the same weapon this
                # picks, so a second carrier cannot arise once the choice
                # stops depending on list order. Dead bookkeeping no plant
                # can redden is dead bookkeeping.
                if takes_it is not None:
                    takes_it.item = magic.ref
                    takes_it.enhancement = max(
                        takes_it.enhancement, magic.plus)
                    # **And the bond, which two rows gate on.** *"During
                    # an extended rest, a creature possessing a sword of
                    # Tyr can bond with the weapon"* -- `i3411x1` and
                    # `i3412x1` are the bonded wielder's and refuse
                    # anybody else, so a board that staged the item and
                    # not the bond read "never usable here". The same
                    # one-liner `chargen` does at the deal, and for the
                    # same reason: this board is a rested character.
                    # Guarded here as well as at `weapons` above: that
                    # ternary narrowed its own expression and nothing
                    # after it, so this read as a possible None. #1277.
                    if gear is not None:
                        gear.bonded.add(magic.ref)
            # **And the same for an implement-slot item, which is the
            # larger half and was not staged at all.** `implement` is the
            # biggest slot in the table -- 412 items against `weapon`'s
            # 318 -- and the branch above reaches none of them, so a row
            # phrased "using this implement" was unprovable the way
            # `#1147`'s weapon rows were.
            #
            # Two steps rather than one, because the fielded character
            # need not be holding an implement at all: a level-8 caster on
            # seed 7 holds an axe and a blowgun, so there was nothing to
            # stamp even in principle. `chargen.HOLY_SYMBOL` is the
            # constant `_hand_it_the_weapon` already uses for exactly this
            # absence, and appending to `gear.weapons` is enough to hold
            # it, since `Gear.held` is the weapons that are not stowed.
            #
            # **Do not read a big win into this.** Measured off the
            # baseline before building it: implement-slot rows are 50
            # silent of 572 and weapon-slot rows 40 of 447 -- **9% each**,
            # so the gap costs a handful of rows that ask about their own
            # implement and not the 412 that merely belong to one. It is
            # here because it is the symmetric and honest fix for those,
            # not because it moves a number.
            elif magic.slot == "implement":
                from dataclasses import replace as _replace2

                from combat_engine.engine import Gear as _Gear

                gear = world.get(caster, _Gear)
                if gear is not None:
                    through = gear.implement
                    # **Appending one is gated on the row asking, and
                    # stamping is not.** Stamping an implement already in
                    # hand changes nothing about the board; putting one
                    # into an empty hand changes where the character
                    # stands, because a caster holding an implement is
                    # posed at range. That cost `i2624p1` -- a
                    # `CloseBurst(1)` which fired 10 times and found no
                    # enemy within 1, where before it had an adjacent one.
                    # It read as a clean regression and was: a provable
                    # row made unprovable by staging it did not ask for.
                    if through is None and _asks_about_own_gear(declared):
                        through = _replace2(chargen.HOLY_SYMBOL)
                        gear.weapons.append(through)
                    if through is not None:
                        through.item = magic.ref
                        through.enhancement = max(
                            through.enhancement, magic.plus)
        _hand_it_the_weapon(world, caster, declared)
        _hand_it_a_tome(world, caster, declared)
        # **A form up and its attack spent**, which is two uses deep
        # and the only state `p5591`'s Requirement accepts. `#1357`.
        _pose_a_spent_form(world, caster, declared)
        # **A Medium wooden object beside it**, which is a material
        # rather than a noun -- see `_stand_a_wooden_thing`. `#1357`.
        #
        # **Gated on `pose`, which it was not and which cost four
        # assertions.** `drivers.wooden_thing` measures whether
        # `p15831`'s Requirement reads the material, the size and the
        # adjacency, and it builds its bare board with `_board("p15831")`
        # -- `pose` defaulting to False. Ungated, this stood wood beside
        # the caster there too, so the row was already satisfied and all
        # three negative controls passed vacuously while the premise arm
        # read `usable True` where it asserts a refusal.
        #
        # `if pose and ...` is the convention two poses above already
        # follow (`_wants_milestone`, `_wants_climb`), and `audit` tries
        # posed attempts, so the row still reaches itself.
        if pose:
            _stand_a_wooden_thing(world, caster, declared)
        foe_team = Team.ENEMY

    # **An element on the bearer's own build, when the row reads one.**
    # `c.element()` reads `element:<type>` out of `Build.choices`, so arming
    # it is one string -- and that is the whole reason it is done this way.
    #
    # Two earlier versions of this switched the character instead: the class
    # to a sorcerer, or the build to an elemental leg. Both were net
    # negative and a run said so each time. `chargen.build_for` picks "the
    # build whose gear can actually hold this row", so replacing it silenced
    # `f2045`; moving the class silenced `p16381`, whose board is arranged
    # around its race. One row gained and two lost.
    #
    # Writing the choice leaves the class, the build, the gear, the race and
    # the draw exactly as they were -- nothing but `c.element()` reads this
    # key -- so the arming cannot cost another row anything. That is the
    # property the two previous attempts did not have. #885.
    # **And a remnant history, for the row that reads one.** `#1046`.
    # Written straight onto `Powers.vestiges_used` rather than by
    # calling `c.bargain` twice: a second bargain *ends the first*, by
    # the printed one-at-a-time rule, so bargaining twice leaves one
    # standing remnant and a history of two -- which is the state, but
    # reached by a route that depends on `bargain`'s internals holding
    # still. The record is the thing the row reads, so the record is
    # what this poses.
    #
    # Two, because the card says "any **other**" and excludes the
    # standing one. With a single entry the row correctly offers
    # nothing and reports silent.
    if _asks_a_rest_long_history(ref):
        from combat_engine.engine.components import Powers as _VPowers

        offered = Cast(world=world, me=caster, ref="audit:setup")
        held = (world.get(caster, _VPowers)
                or world.add(caster, _VPowers()))
        standing = offered.active_vestige() or ""
        # The leg's own remnants are the honest contents -- whatever
        # this warlock could really have bargained with. Falling back
        # to the board's two placeholders only when the leg offers
        # none, so the pose is never empty for a row that asked.
        pool = [v for v in offered.vestiges() if v and v != standing]
        for ref_ in (pool or ["audit:vestige-a", "audit:vestige-b"])[:2]:
            if ref_ not in held.vestiges_used:
                held.vestiges_used.append(ref_)

    # **And the same knob arms a recorded `option:<ref>:<value>`**, which
    # is the other half of "a build-time choice this row reads back".
    # `#1630` repointed nine rows off `c.element` -- which answers for a
    # *class* build and is set on 5 of 107 legs -- onto the choice
    # `BUILD_OPTIONS` records for the power the card actually names, and
    # two of them went SILENT because this knob only knew the one key.
    #
    # **It has to be here and not in `_pose`**, which is the thing that
    # cost an hour. `Encounter(world).start()` arms every `action=NONE`
    # trait, and it runs ~70 lines *above* the `_pose` call -- so a
    # choice written in a pose is written after the body that reads it
    # has already run. Measured: the option was recorded on 24 of 24
    # posed boards and the body saw `None` on all 48.
    if element:
        from combat_engine.engine.components import Build as _Build

        mine = world.get(caster, _Build)
        if mine is not None and not any(
                c.startswith("element:") for c in mine.choices):
            mine.choices.add(f"element:{_ARMED_ELEMENT}")
        if mine is not None:
            from combat_engine import chargen as _chargen

            for want in _reads_a_choice(ref):
                if want not in _chargen.BUILD_OPTIONS:
                    continue
                # Never overwrite: an entry already in `Build.choices` is
                # the draw's, so a row whose own prereq earned one --
                # `f2175`'s names `p1448` -- keeps it.
                if any(c.startswith(f"option:{want}:") for c in mine.choices):
                    continue
                # The resolver's **fixed** answer, with no stream, so the
                # arming is reproducible. `BUILD_OPTIONS`' own note on
                # `p1448` records that this is deliberate and is `acid`.
                took = _chargen.deal_build_option(None, want)
                if took:
                    mine.choices.add(f"option:{want}:{took}")

    # **A price in another class's power, for the rows that charge one.**
    # Eight item rows print "expend an unused wizard daily attack power of
    # an equal or higher level" and `audit.board` deals whatever class the
    # dealer drew -- not a wizard on 48 of 48 attempts -- so each fired,
    # refused correctly, and reported silent. #705.
    #
    # `i3012p1` is the control and was found by accident: its price is the
    # widest of the family, *a daily attack **or** utility*, so one of the
    # 48 dealt bearers happened to hold something it could pay with, and
    # `audit.py` answered OUTGROWN the moment an excuse was written for it.
    # The family was never un-poseable; it was one axis away.
    #
    # Lent rather than re-dealt: dealing a wizard would change the class
    # under every other reader on the board, where appending to
    # `Powers.known` touches only the question being asked -- the same
    # bargain `_typed_rows`, `_range_lenders` and `second_wind` already
    # strike here.
    #
    # Only for the rows that ask, which is what keeps it free of
    # collateral: `_priced_in_another_class` reads the class off the row
    # **and the helper it calls**, because six of the eight name it only
    # inside `implement_b._tome_trade`.
    priced = _priced_in_another_class(ref)
    if priced:
        from combat_engine.engine.actions import Usage as _Usage
        from combat_engine.engine.components import Powers as _Powers

        known = world.get(caster, _Powers)
        if known is not None:
            # Dailies at or below this row's level, both halves of the
            # attack line, because the family splits on it: one row wants
            # `attacks=True`, another `attacks=False`, and a third does not
            # narrow at all.
            swings = [
                other for other, row in REGISTRY.items()
                if row.cls == priced and not row.triggers
                and row.usage is _Usage.DAILY
                and row.level <= max(1, getattr(declared, "level", 1))
            ]
            with_line = [o for o in swings if REGISTRY[o].attack is not None]
            without = [o for o in swings if REGISTRY[o].attack is None]
            for other in [*sorted(with_line)[:3], *sorted(without)[:3]]:
                if other not in known.all:
                    known.known.append(other)

    from combat_engine.engine import Health

    # One of them undead, because a few rows only affect those and a board
    # without one makes them look silent when they are simply particular.
    # All four inside a close burst 2, which is the smallest area any row
    # here uses -- a creature one square outside it is no test at all.
    # And a fifth standing well back. All four of the above are inside a
    # close burst 2, which is right for testing an area and wrong for every
    # row that distinguishes near from far -- "enemies more than 5 squares
    # away", a ranged attacker, a row measuring the distance it closes. On
    # a board where every enemy is adjacent, those are silent while being
    # perfectly correct.
    for square, what in (
        ((7, 8), DUMMY), ((7, 9), UNDEAD), ((6, 9), DUMMY), ((5, 7), DUMMY),
        ((14, 8), DUMMY),
    ):
        hurt = loader.spawn(world, what, square, team=foe_team)
        world.need(hurt, Health).hp -= 5

    # A wounded ally, because a great many powers heal one and a board of
    # creatures at full health makes every one of them look silent.
    #
    # **Recorded, not dealt** (#1190). These two were the reason every row
    # in the corpus depended on `chargen` -- a monster row's victims are
    # these -- and so the reason `chargen/` is in `WIDE`. Pinned from
    # `fixtures/board_party.json`, `spawn` deals nothing and the board is
    # the same board whatever the dealer does.
    recorded = _party()[seed % PARTIES]
    ally = chargen.spawn(world, _pinned(recorded["ally"]), (5, 8))
    health = world.need(ally, Health)
    health.hp = max(1, health.max_hp // 2)
    # A second ally, standing apart from the first. A leader row reading
    # "each ally in the burst" or "another ally" could never show what it
    # does with exactly one friend on the board -- three warlord rows
    # reported silent while being correct, and the class is half made of
    # this shape.
    second = chargen.spawn(world, _pinned(recorded["second"]), (4, 9))
    world.need(second, Health).hp = max(1, world.need(second, Health).max_hp - 8)

    caster_health = world.need(caster, Health)
    caster_health.hp = max(1, caster_health.max_hp - 5)

    # A master, a rider and a guard, because the engine grew all three and
    # nothing on the board ever set one -- so every row reading "its master"
    # or "its rider" fired into an empty relation and reported itself silent
    # or unusable while being perfectly correct. The caster is the servant
    # in one and the mount in the other, which between them cover the way
    # the printed lines are worded.
    from combat_engine.engine.types import Relation

    world.relations.set(Relation.MASTER_OF, ally, caster)
    # **And the caster as master, which is the direction nothing filled.**
    # The line above makes the caster a *servant*, so "its master" works
    # and `relations.targets(MASTER_OF, caster)` is empty -- and a row
    # asking about the thing it keeps reads that side.
    # `skirmishers_sc._puppet_of` is the shape: *"the second body this
    # creature keeps, if it has one standing"*, over
    # `targets(MASTER_OF, eid)`.
    #
    # `m4322a6` is the measured case -- *"an attack damages the m4322
    # while its m4323 is beside it"* -- and `#1356` lost it to a pass
    # ordering change, then looked for the fix in leftover displacement.
    # It is not displacement: the ally already stands at distance 1, and
    # the only thing missing was this relation. With it set the row's own
    # predicate answers True on a damage event aimed at the caster.
    #
    # 13 rows reach `MASTER_OF` from a trigger predicate, counted by
    # following each `when=` into the helpers it calls.
    # **Unless the row asks for the thing to be GONE**, which is what
    # `m4322a3` prints -- *"the m4322's m4323 must be destroyed"*. The
    # two rows of that stat block are exact opposites: `a6` needs a live
    # puppet beside it and `a3` needs it dead, so a board that poses one
    # costs the other. Measured: the relation alone recovered three rows
    # and took `m4322a3` away, which the wide sweep named.
    #
    # `_NEGATED` does not match *"must be destroyed"* -- it reads
    # "must not", "no longer", "without", "is not" -- so the destroyed
    # wording is added here rather than widened there, where it would
    # change five other poses at once.
    _gone = re.search(r"\bmust be (?:destroyed|dead|gone)\b",
                      getattr(declared, "requires_text", "") or "", re.I)
    if not _gone:
        world.relations.set(Relation.MASTER_OF, caster, ally)
    world.relations.set(Relation.RIDDEN_BY, caster, ally)
    # For `_reseat_rider`: a field of the audit's own, on a board it made.
    world.seated = {caster: ally}  # ty: ignore[missing-attribute]
    world.relations.set(Relation.GUARDED_BY, caster, ally)
    # **And the caster riding something, which is the other half.** The
    # line above makes the caster a *mount*, so "its rider" works and
    # `c.mount()` is still None -- and "your mount" is the commoner
    # printed wording of the two. The second ally is the one carrying it,
    # so neither relation is a creature riding itself.
    world.relations.set(Relation.RIDDEN_BY, second, caster)

    # **And the rider is levelled up to the mount.** Every printed mount trait
    # is gated on "a friendly rider of Nth level or higher", and N tracks the
    # mount: 16 rows ask it, at levels 2, 3, 4, 5, 7 and 10. The board's ally is
    # level 1, so **all sixteen were unexercisable** -- five reported SILENT
    # together in one round, each correctly declining to hand a resistance or a
    # damage bonus to a rider too green to have it.
    #
    # Raised rather than excused, because the alternative is sixteen hand-argued
    # entries in `KNOWN_SILENT` for one missing number, and the family grows with
    # every level the sweep reaches.
    #
    # Only the *level* moves, and only upwards: the rider's own statistics are
    # whatever `chargen` dealt it, so nothing else about the board changes.
    from combat_engine.engine.components import Position
    from combat_engine.engine.components import Stats as _Stats

    _mount_stats = world.get(caster, _Stats)
    _rider_stats = world.get(ally, _Stats)
    if _mount_stats is not None and _rider_stats is not None:
        _rider_stats.level = max(_rider_stats.level, _mount_stats.level)

    # **And the rider is SEATED, not merely declared.** `#1356`.
    #
    # `movement.step` already treats a rider as sharing the mount's square
    # -- it lifts the passenger into `to` when the mount arrives, and its
    # own comment says why the square is not re-indexed: *"a rider is a
    # sharer like a flyer overhead"*. The board set the relation and left
    # the rider standing where it was placed, one square off, so a rider
    # and its mount disagreed about where they were from the first moment.
    #
    # `m5319a3` is the measured case and it is why `#1356` looked for the
    # cause in leftover displacement. Its clause is *"the rider makes a
    # basic attack against the target of the charge"*, and
    # `c.basic(who=rider, on=victim)` returned **False on all 48
    # attempts** -- the mount's own footprint reached the victim and the
    # rider at one square off did not. Nothing about that is displacement:
    # the rider was never in the saddle.
    #
    # Same two-step as `movement.step`, and deliberately not indexed for
    # the same reason: `grid.place` would refuse a square the mount is
    # already standing in.
    _saddle = world.get(caster, Position)
    _seat = world.get(ally, Position)
    if _saddle is not None and _seat is not None:
        world.grid.lift(ally)
        _seat.square = _saddle.square

    # Where everybody was put, so setup can be undone. Several things
    # between here and the return move creatures -- the caster's own
    # class features, an ally's, a companion arriving -- and a board that
    # has walked its own pieces about measures itself rather than the row.
    # An ally ended up three squares from where it was placed, which took
    # "grant an ally a basic attack" from working to impossible.
    from combat_engine.engine.query import creatures as _everyone

    spawned = {
        e: world.need(e, Position).square
        for e in _everyone(world)
        if world.get(e, Position) is not None
    }

    # A companion, because the board had none and roughly sixty rows across
    # shaman and ranger read "your spirit companion" or "your beast". Every
    # one of them reported UNUSED or SILENT while being correct -- the
    # failure the silent check exists to catch, produced by the instrument
    # rather than the content. Placed two squares off so "adjacent to your
    # companion" and "not adjacent" are both reachable.
    #
    # **`declared.cls`, and widening it to the derived `cls` is a NET LOSS of
    # the same shape as the prone clear below.** `declared.cls` is the *row's*
    # declared class and it is `""` on all 2,536 feats, so this knob has never
    # once fired for a feat -- which is why "roughly sixty rows" above was
    # never true of the feats that read "your beast" or "your spirit
    # companion". Measured: **185 rows tree-wide read a companion**
    # (`c.companion(` 127, `c.mount(` 37, `c.familiar(` 21) and
    # `c.companion()` returns `None` on every seed of every board.
    #
    # Widening it was tried and swept at corpus scale: **+11 rows and -4**.
    # The four are `f1425b`, `f1491`, `f2150`, `f3236`, each measured from
    # *firing* to UNUSED and each firing again the moment this is put back.
    #
    # The mechanism is why a row-blind pose cannot work here: all four are
    # **triggered** rows, and two of them trigger on a companion being
    # *called* -- `f3236` on `p6515` resolving, `f1491` on its covenant card.
    # Pre-fielding a companion makes that call refuse or no-op, so the
    # `PowerResolved` their trigger waits for never happens. A row that
    # *reads* a companion wants one standing; a row that is *about the call*
    # must not have one already there, and `_source_of(body)` cannot tell
    # those apart because both mention a companion.
    #
    # So this wants gating on the row's **trigger**, not on its class and not
    # on its body -- the same conclusion the prone clear reached, and the
    # reason both are left alone rather than half-fixed. A pose that makes the
    # board richer is not automatically safe: **156 `drivers` rules call
    # `audit.board` directly** too.
    #
    # And it is worth knowing that the sweep's own summary did **not** report
    # these four. `audit` prints a `silent_refs` departure and says nothing
    # when a row joins `never_refs`, so all four were invisible in a run that
    # read `0 raise, 2 newly silent` and only the per-ref diff of
    # `audited.json` found them. #1411.
    #
    # **The widening is in, on the CALL rather than on the class, and the
    # paragraph above says that cannot work. It was wrong.** It concluded
    # this "wants gating on the row's **trigger**, not on its class and not
    # on its body" because `_source_of(body)` "cannot tell those apart --
    # both mention a companion". Measured:
    #
    #     rows whose body CALLS c.companion/c.mount/c.familiar     188
    #     f1425b, f1491, f2150, f3236 -- reads a companion         0 of 4
    #
    # All four casualties *mention* one, in prose or in a trigger text, and
    # **none of them calls the verb**. So a gate on the call excludes every
    # one of them by construction, where the substring test the paragraph
    # argued against would indeed have caught them. The distinction is
    # mention against call, not body against trigger.
    #
    # Of the 188: 160 already fire, 17 silent, 6 never, 1 quiet, 4 refused
    # -- so the verdict upside is at most 23 rows, plus an amount of branch
    # coverage no verdict can show, which is `#1343`'s shape.
    #
    # And the cost is now measurable where it was not: `#1414` landed the
    # `never_refs` report, so a row this pose makes unusable is named and
    # reddens the run rather than being found by a hand diff.
    if declared.cls or _reads_a_companion(declared):
        pet = Cast(world=world, me=caster, ref="audit:setup")
        companion = pet.call_companion(at=(5, 9))
        # And something for it to shake off, for the same reason the caster
        # has one: "your beast companion makes a saving throw" is a whole
        # row, and a companion with nothing save-ends on it rolls no dice.
        if companion:
            pet.effect("audit:setup pet hold", until=When.SAVE_ENDS, on=companion)

    # **And the beast the row names, replacing that spirit.** Must come
    # AFTER the staging above, not with the other poses: `call_companion`
    # moves the companion you already have, so a beast posed earlier was
    # turned back into a `kind='spirit'` by this very call. The pose ran,
    # succeeded, and left no trace -- `call_beast` returned an entity id
    # and the board still ended up with a spirit. `#1357`.
    if pose:
        _call_the_beast_it_names(world, caster, declared)

    # Its class features, up front. They only ever fired inside `_provoke`,
    # so a *triggered* row saw them and a standard-action row did not --
    # and a bard's aura, a warlock's curse and an avenger's oath are all
    # level-0 rows that later rows read. Three bard rows reported SILENT
    # because the aura their card hangs an effect on had never been raised.
    #
    # **`declared.cls` here, NOT the derived `cls`, and the asymmetry with the
    # companion above is measured rather than tidy.** Widening this one looks
    # like the same one-word fix and is not: it buys the feat case -- a feat
    # gated on its own class's curse, quarry or mark had the thing that does
    # the cursing withheld from it -- and it **breaks three `drivers` rules,
    # seven assertions**:
    #
    #     holding_your_breath_costs_a_surge_in_a_round_you_are_hurt
    #     a_trait_given_up_for_a_turn_comes_back
    #     a_feat_granted_remnant_offers_pays_and_augments
    #
    # Each builds its board through `audit.board`, and `_use_class_features`
    # fires the caster's level-0 rows -- a curse, a mark, an aura, a heal --
    # so the hit points, the timers and the relations those rules assert on
    # all move. `a_feat_granted_remnant` asserts *which* cursed creature a
    # boon slid, and there is now another creature to slide.
    #
    # Bisected one guard at a time: with this one widened all three fail and
    # with it left alone all three pass, while the companion guard above is
    # widened in both arms and costs nothing. **156 `drivers` rules call
    # `audit.board` directly**, so a board change is a change to a sixth of
    # that suite -- which is the general lesson and the reason this is left
    # as it was rather than "fixed" to match its neighbour.
    #
    # The self-limiting argument for widening it still holds and was not the
    # problem: `_use_class_features` only fires rows the caster *already
    # knows*. Firing them is itself the perturbation. #1411.
    if declared.cls:
        foes_now = sorted(_foes(world, caster))
        if foes_now:
            _use_class_features(world, caster, foes_now[0], skip=ref)
        # And wound the ally again afterwards. A healing class feature --
        # a cleric's, a shaman's -- puts it back on its feet, and "one
        # bloodied ally" is a targeting restriction several rows carry.
        hurt_again = world.need(ally, Health)
        hurt_again.hp = max(1, hurt_again.max_hp // 2)

    # The caster is unseen by one enemy. A whole family of rows -- the
    # assassin's, and every lurker that only strikes what cannot see it --
    # gates on `HIDDEN_FROM`, and nothing on this board ever set it, so they
    # were refused outright. One creature rather than all of them, because
    # rows that need to *be* seen are just as real.
    unseen_by = sorted(_foes(world, caster))
    if unseen_by:
        world.relations.set(Relation.HIDDEN_FROM, caster, unseen_by[0])

    # A wall, so a row that needs cover or concealment has some. The board
    # was bare grid, so "one creature it is hidden from" could never be
    # satisfied and every such row reported itself unusable.
    world.grid.blocking.add((9, 8))
    # And a patch of rough ground, because "clear the difficult terrain"
    # had nothing to clear on a board where every square is smooth. Kept
    # away from the melee: the caster's only two free neighbours are
    # (6,7) and (7,7), and making those difficult cost a monster row its
    # one legal one-square shift. A close burst 1 therefore still cannot
    # reach any of this, which is why p15856 stays excused -- the two
    # wants are incompatible on one board and the shift is the commoner
    # shape.
    world.grid.difficult.update({(3, 10): "rough", (4, 10): "rough", (4, 11): "rough"})
    # And one dummy already burning, because several rows target "a creature
    # taking ongoing damage" and nothing on the board ever was.
    from combat_engine.engine.grid import spread
    from combat_engine.engine.types import Condition

    setup = Cast(world=world, me=caster, ref="audit:setup")
    lined_up = list(_foes(world, caster))
    if lined_up:
        setup.target = lined_up[0]
        # Deliberately small. Ongoing damage of one type does not stack --
        # the highest applies -- so a board burning for 5 made every row
        # that applies ongoing 5 fire look silent: its effect was correctly
        # refused as no worse than what was already there. Three rows
        # reported that way the moment the rule went in.
        setup.ongoing(2, DamageType.FIRE, on=lined_up[0], until=When.ENCOUNTER)
    # And a second one on poison rather than fire. Several rows name the
    # damage type -- "one creature taking ongoing poison damage" -- and a
    # board where every burn is fire could not satisfy any of them.
    if len(lined_up) > 1:
        setup.target = lined_up[1]
        setup.ongoing(2, DamageType.POISON, on=lined_up[1], until=When.ENCOUNTER)

    # A save-ends effect on the ally, because "the target makes a saving
    # throw" is a whole shape of utility power and a board where nobody had
    # anything to save against made every one of them look silent.
    setup.target = ally
    setup.condition(Condition.DAZED, on=ally, until=When.SAVE_ENDS)
    # **And the condition this row actually asks about, if it names one.**
    # `DAZED` above is the only save-ends condition on the board, so
    # `c.save(against="dazed")` is the one word of six that could ever be
    # satisfied -- a row asking about `blinded` or `immobilized` found
    # nothing and reported itself silent while being correct.
    #
    # Gated on the row's own `against="<word>"`, so it poses what the card
    # names and nothing else: 5 rows pass a condition word, 23,878 pay
    # nothing and keep exactly the board they had. Laid on the **caster** as
    # well as the ally, because these rows read `c.save()` with no `on=` as
    # often as with one.
    #
    # Measured before building: posing the named condition by hand takes
    # `i898p1` and `i2958p1` from nothing to
    # `SavingThrow, PowerUsed, PowerResolved`. `i803p1` stays silent and is
    # not this pose's business -- it wants a fear-**keyword** effect, and a
    # condition hold carries no keywords. #1408, #1411.
    # **On the ally always; on the caster only if it can still act.** Laying
    # it on both was the first draft and it cost `i891p1`: that row saves
    # against `dazed` and then `stunned`, so the pose STUNNED the caster, and
    # a `daily/minor` row on a creature that cannot act is refused outright --
    # `dsl.usable` answered `(False, 'cannot act')` and the row moved
    # **silent -> never**, which is the wrong direction.
    #
    # The restricting set is derived from `conditions.RULES` rather than
    # written out, so a condition that gains `cannot_act` later is excluded
    # without anybody remembering this line: `cannot_act` covers stunned,
    # unconscious, dying, petrified, removed, surrendered and surprised, and
    # `one_action`/`no_standard` cover dazed, dominated and shaped.
    #
    # The caster half is still worth having for the rest -- blinded,
    # deafened, immobilized, weakened -- because these rows read `c.save()`
    # with no `on=` as often as with one.
    from combat_engine.engine import conditions as _conds

    def _can_still_act(cond) -> bool:  # noqa: ANN001
        rule = getattr(_conds, "RULES", {}).get(cond)
        return not (rule is None or rule.cannot_act or rule.one_action
                    or rule.no_standard)

    for _word in _saves_against(ref):
        _named = next((c for c in Condition if c.value == _word), None)
        if _named is None or _named is Condition.DAZED:
            continue
        _on = [ally, caster] if _can_still_act(_named) else [ally]
        for _who in _on:
            setup.target = _who
            setup.condition(_named, on=_who, until=When.SAVE_ENDS)

    # And one on the caster, because "Effect: make a saving throw" is a whole
    # shape of utility power and the caster had nothing to save against --
    # so a correct row rolled no dice and reported itself silent. A bare
    # labelled hold rather than a condition: dazing the caster would refuse
    # it a standard action and break every row that needs one.
    setup.target = caster
    setup.effect("audit:setup hold", until=When.SAVE_ENDS, on=caster)

    # A mark laid by the caster. "One creature marked by you" is the whole
    # target line of a defender's follow-up rows, and a board where the
    # caster had marked nobody made every one of them silent -- correct
    # rows, aimed at a creature that could not exist here. The defender
    # class features that would lay one are not written yet, so the board
    # lays it instead.
    if lined_up:
        setup.target = lined_up[0]
        setup.mark(on=lined_up[0], until=When.ENCOUNTER)

    # And one of them rattled, because three rogue rows target "an enemy
    # that is rattled" and the keyword only landed today -- so the rows are
    # correct and had nothing on the board to aim at.
    if lined_up:
        # The *penalty*, not the keyword. `c.rattling` makes your attacks
        # rattling; `c.rattled` asks whether a creature is suffering one,
        # which `c.suffering` matches by the hold's label.
        setup.target = lined_up[0]
        setup.penalty("attack", 2, on=lined_up[0], until=When.ENCOUNTER)
        rattle = setup.effect("rattled", until=When.ENCOUNTER, on=lined_up[0])
        del rattle

    # A zone, for the rows that target one. "One conjuration or zone" had
    # nothing to aim at.
    setup.target = None
    setup.zone(spread({(3, 10)}, 1), label="audit:setup zone", until=When.ENCOUNTER)

    # And one belonging to an **enemy**, because "one conjuration or zone
    # created by an enemy" is a different target line -- a row that dispels
    # one had only the caster's own to look at, which it correctly refused,
    # and so reported itself silent while being right.
    if lined_up:
        foe_zone = Cast(world=world, me=lined_up[0], ref="audit:setup foe zone")
        foe_zone.zone(
            spread({(9, 6)}, 1), label="audit:setup foe zone", until=When.ENCOUNTER
        )

    # Something in the room that is not a creature: a loose Medium object
    # and a campfire beside the caster. "One Medium or smaller object" and
    # "you must be adjacent to a fire of campfire size or larger" are
    # printed target and Requirement lines, and a bare board could satisfy
    # neither -- so the rows that read them reported unusable rather than
    # unwritten. Deliberately *not* put in the occupancy index: scenery
    # stands in its square without owning it, the way a conjuration does,
    # so the caster keeps both of its free neighbours for a one-square
    # shift. A second fire further off, because "teleport to a square
    # adjacent to a fire" is a different square from the one you are
    # standing beside.
    from combat_engine.content.terrain import (
        object_defences as _object_defences,
    )
    from combat_engine.engine.components import (
        Health,
        Ident,
        Position,
        Scenery,
    )
    from combat_engine.engine.types import Size

    # **The object carries hit points and the fires do not**, which is
    # what makes it attackable: `resolve` refuses an attack on anything
    # `query.alive` answers False for, and `alive` reads `Health`. So a
    # row printing "one creature or object" could be *aimed* at the old
    # board's crate and never rolled against it -- `AttackDeclared` and
    # then nothing.
    #
    # 20 is the printed base for a Medium object (DMG page 65, the same
    # table `terrain.object_defences` transcribes), so the number is read
    # rather than chosen.
    #
    # Only the `"object"` kind. A fire is scenery nobody swings at, and
    # giving it `Health` would put it in `query.creatures` -- which is
    # the pool every "any" target reads, so it would widen rows that have
    # nothing to do with objects. #1233.
    for square, kind, size, hp in (
        ((8, 9), "object", Size.MEDIUM, 20),
        ((6, 7), "fire", Size.MEDIUM, 0),
        ((12, 10), "fire", Size.LARGE, 0),
    ):
        world.spawn(
            Ident(ref=f"audit:setup {kind}"),
            Position(square=square, size=size),
            Scenery(kind=kind),
            *([Health(hp=hp, max_hp=hp, dies_at_zero=True)] if hp else []),
            # **The printed defences, or an attack on it cannot be
            # rolled.** `query.defence` opens `Defenses` and five rows
            # carried `Scenery.defences` because a scenery entity had
            # none. `terrain.object_defences` is the DMG page-65 table by
            # size, and this board is the only place those rows can be
            # posed -- aiming at an object was already written. #1233.
            _object_defences(size),
        )

    # Bloodied, so a row gated on it can fire -- **on odd seeds only**.
    #
    # One board cannot answer both halves of this. Bloodying the caster is
    # what lets a row whose Requirement *is* "you must be bloodied" fire at
    # all, and it is also what makes every row whose Requirement is "you
    # must not be bloodied" unsatisfiable by construction -- the `f1347b`
    # family and about fifteen others, each reported UNUSED for a state
    # the instrument had chosen for them.
    #
    # So it is not one board: it is the seed. A seed is already "another
    # arrangement of the board, tried until the row can fire at all", and
    # `_attempts` stops the moment one works -- so this costs nothing for
    # a row that does not care and costs one extra board for a row that
    # does. Odd seeds keep the old behaviour, which is tried first,
    # because gating *on* bloodied is much the commoner shape.
    if seed % 2:
        caster_health.hp = max(1, caster_health.max_hp // 2 - 1)

    # One of the caster's own rows already spent, because "an expended
    # encounter power" and "an expended channel divinity power" are printed
    # target lines with nothing to name on a board where nobody has done
    # anything yet.
    #
    # **Only for the rows that ask.** Spending one unconditionally fixed
    # two rows and broke four -- a sibling this caster needed was the one
    # that got spent. The board cannot know which row matters, so it does
    # not guess: it looks at whether this row reads the expended list at
    # all, the way `_aims_at` reads a body to pick a blast origin.
    #
    # **Not a trait.** `Encounter.start()` arms every `action=NONE` row with
    # `spend=True` a few lines below, so a trait is on the expended list
    # either way and spending one here buys nothing -- while using up the
    # one deliberate spend the board gets. Class features sort before power
    # ids under `cf:`, so the moment a class gained its first `cf:` trait
    # the pick moved off the row that mattered: the invoker's channelled
    # invocation stopped being the expended one and the row that hands a
    # channelled use back reported silent while being correct.
    if _wants_expended(ref):
        # `need`, and the guard that was here said the same thing less
        # clearly: `mine.known if mine else []` kept the loop empty for a
        # casterless board, and then the body read `mine.basic` and
        # `mine.used` anyway. A board whose caster has no `Powers` is a
        # broken pose, so say so where it happens.
        mine = world.need(caster, Powers)
        for other in mine.known:
            spec = get(other)
            if other in (ref, mine.basic) or spec is None or spec.usage is Usage.AT_WILL:
                continue
            if spec.action is ActionType.NONE:
                continue
            mine.used[other] = mine.used.get(other, 0) + 1
            break

    mark = len(world.bus.log)
    # Effects the board set up for itself -- a dummy already burning, a
    # caster already bloodied. Snapshotted *before* `start()` arms the
    # traits, so a trait whose whole content is installing an effect is
    # still credited with having done something. Snapshotting after arming
    # reported a hundred and twenty-three correct traits as silent.
    # **Before the traits arm**, which is the whole point for `f2400`: it
    # is an `action=NONE` row, so it does its work as the encounter starts
    # and a weapon put in hand afterwards is one it never saw. #663.
    if arm:
        _put_in_hand(world, caster, arm)
    # **There is no `armour` axis, and it was built and measured before being
    # left out.** The board deals `scale` on every seed, so a row printing
    # "while wearing hide" or "in light armour" is never reached, and
    # `KNOWN_SILENT`'s `f1873` entry says *"the dummy posing a character in
    # light armour would retire this"*. The axis is 30 lines on
    # `_wants_terrain`'s shape -- a `_wants_armour(ref)` reader, a block in
    # `_attempts`, and `worn` set here before the traits arm.
    #
    # Three measurements stopped it, and the third is the one that matters:
    #
    # * **13 rows** compare `Gear.armour` against a word, of 111 that mention
    #   armour at all, and a quoted-literal matcher gives **16** an axis.
    # * The two rows it exists for are **not among them**. `f1873` tests
    #   `gear.armour in _HEAVY_ARMOUR` and `i3262x1` imports `LIGHT` from
    #   `chargen` -- both **named constants**, which a literal matcher cannot
    #   see. That is the third instance of this blindness in one batch, after
    #   `_wants_terrain` missing a word inside a `requires=` predicate and
    #   the 767 factory-built rows whose closure source shows only parameter
    #   names.
    # * And `f1839`, which the matcher **does** catch, emits **nothing under
    #   either armour** -- run directly with `Gear.armour` forced to `scale`
    #   and to `hide`, 0 events both times. Its clause lays the *difference*
    #   between two ability terms and only "when the difference is positive",
    #   which is a sheet question and not a wardrobe one.
    #
    # So armour is **not the binding constraint** for these rows, and the
    # 32-row figure on `#1411` overstates what the axis buys. Whoever builds
    # it should pick a row whose body gates on the word and nothing else, and
    # resolve module constants rather than matching literals. #1411.
    # **The day's milestone count, set before the traits arm**, beside `arm`
    # and for exactly its reason. `f3536` is an `action=NONE` row, so it does
    # its work as the encounter starts and a count raised afterwards is one
    # it never saw -- it went on reporting SILENT through all 48 attempts
    # with the knob in `_pose` firing correctly on every posed one of them.
    #
    # Safe this early in a way a dummy is not: this is one integer on the
    # `World`, with no placement, no team and no effect, so posing it cannot
    # take another row's shift with it. That is why it is hoisted and the
    # other two wants are not. #666.
    if pose and _wants_milestone(declared):
        world.milestones = 1
    # Hoisted here beside the milestone and for its reason: this is grid
    # state with no placement, no team and no effect, so posing it cannot
    # take another row's shift with it. See `_paint_a_wall`.
    if pose and _wants_climb(declared):
        _paint_a_wall(world)
    # **A pool of deep water beside the caster, for the rows that read
    # one.** Four rows read `Grid.liquid` -- `i1322x1`, `i3110x1` and
    # `m4356a5` for the permission to walk on it, `i3199p2` to freeze part
    # of it -- and the map is empty on every board, so each reported SILENT
    # for the board's reason rather than its own. `#1449`.
    #
    # **Inside the `pose` block, unlike the ground, the dose and the
    # mark, and that is what this pose cost to learn.** Those three are
    # readable facts with no reader in the movement path, so posing them
    # on every board cannot move a row they are not about. A liquid
    # square is priced by `World._wet_squares`, so it changes what every
    # creature can afford. Written unconditionally -- outside this block
    # -- it broke five movement rules outright:
    #
    #     a_shared_shift_ends_in_the_occupied_square
    #     the_board_walks_an_enemy_and_not_only_shifts
    #     wall_height
    #     zone_tax
    #     a_granted_shift_that_must_end_beside_somebody
    #
    # 120 of 120 arms green without the pool, 6 red with it. `drivers`
    # builds its boards with `pose=False`, so the `pose` half alone is
    # what fixes those five.
    #
    # An earlier version was worse still: it grew the pool from EVERY
    # free neighbour, so every printed `c.shift(1)` had nowhere it could
    # afford to go. `m3254a3` is `c.shift(1)` and nothing else; it went
    # silent, and `--sample 400` caught it as the one newly silent row.
    #
    # **`_wants_liquid` is NOT load-bearing on any measurement here, and
    # it is kept anyway.** Both plants pass: forcing it True leaves
    # `--sample 400` at 0 raise / 0 newly silent, and leaves the five
    # rules above green because `drivers` does not pose. So it buys no
    # red today -- what it buys is **scope**. A pool on every posed board
    # is a change to 23,890 audit boards that only a wide sweep could
    # clear, and narrowing it to the rows that read the map confines the
    # change to four. That is the batching discipline this work is under,
    # not a claim that an arm goes red without it.
    #
    # Gated by **source**, like `_wants_climb`, rather than on a list of
    # refs: a row written against this map later gets the pool without
    # anybody remembering to add it.
    if pose and _wants_liquid(declared):
        _fill_a_pool(world, caster)
    # **A disease needs a stage before anything arms it.** `cls="disease"`
    # rows are run by `turns.arm_afflictions`, off
    # `Afflictions.contracted`, which `Encounter.start()` below reaches --
    # so a board with no stage recorded arms nothing and every disease row
    # reports UNUSED for the harness's reason rather than its own.
    #
    # **The stage walks with the seed**, so the 48 attempts cover every
    # printed stage rather than asking about one. `disease.stages` counts
    # the stage-0 *"the target recovers"* paragraph, so the top printed
    # stage is one below it -- the same off-by-one
    # `story.affliction.tick` carried.
    #
    # Posing only the **worst** stage was the first version and it is
    # wrong in a way worth recording: a row whose top stage is the one
    # clause it had to mark `dropped=` reports SILENT while every earlier
    # stage works. Measured -- `x5_34` and `x5_93` both did, and both are
    # correct rows. The audit's question is whether the row does anything,
    # so it has to be asked at a stage the row writes.
    #
    # Hoisted here for the same reason the milestone above is: it is state
    # the row reads at arming, and set afterwards it is state the row
    # never saw.
    # **A dose of poison in the pack, and one in the vial.** Four rows read
    # one -- `i2061p1` loads it, `i2061p2` applies it, and `f1307`'s clause
    # on `p971` smears it instead of moving -- and `Gear.doses` is empty on
    # every dealt character, so each reported SILENT for the board's reason
    # rather than its own. The same kind of pose as the mark and the zone
    # above.
    #
    # `x4_2` is the simplest declared dose: one condition, one ongoing, no
    # escalation, so a row asking "did a poison land" gets a clean answer.
    #
    # The **vial** is filled as well as the pack, and that is not
    # redundant: `i2061p2` reads the vial, and the row that fills it is
    # `out_of_combat=True` -- the loading happens before a board exists, so
    # a board that only stocked the pack would leave the applying row with
    # nothing and report it silent. #1452.
    from combat_engine.engine import Gear as _Gear_for_doses

    _pouch = world.get(caster, _Gear_for_doses)
    if _pouch is not None:
        _pouch.doses.append("x4_2")
        if not _pouch.vial:
            _pouch.vial = "x4_2"

    if diseased:
        from combat_engine.engine.components import Afflictions

        caught = (world.get(caster, Afflictions)
                  or world.add(caster, Afflictions()))
        caught.contracted[ref] = 1 + (seed % _worst_stage(ref))
    _make_marks(world).setup = set(world.effects.live)
    # **The companion's category, before the arming and not after it.**
    # `_pose_beast` runs inside `_pose`, which is ~70 lines below
    # `Encounter.start()` -- and a `action=NONE` trait reading the
    # companion is armed BY that start. So `f824` saw
    # `Companion.ref == ""` on all 48 attempts, did nothing, and reported
    # SILENT; the stamp it was waiting for arrived after the only moment
    # it could read. Measured with a body spy: `c.beast(category="comp:2")`
    # was None 48 times out of 48.
    #
    # Hoisted here rather than moved, for the reason the disease stage and
    # the mark above are: it is state the row reads at arming, and set
    # afterwards it is state the row never saw. `_pose_beast` stamps one
    # field and is idempotent, so the call inside `_pose` is left where it
    # is -- a triggered row that reads the companion gets it there, and a
    # trait gets it here. #1628.
    if pose:
        _pose_beast(world, caster, declared)
    # **A price the harness spends on the row's behalf is given back.**
    # `#1636`. 30 rows pay with `c.expend_row(<ref>)`, and the harness's
    # own provocation spends exactly that sort of resource producing the
    # event the row is waiting for: `f3606` needs a kill with a heavy
    # blade, the killing swing fires the fighter's class feature, and the
    # feature spends `p12668` -- the very use the feat then asks for. By
    # the time the `Dropped` handler reads it, `times('p12668')` is 1 and
    # `expend_row` refuses. Correctly, which is the problem: the row is
    # right, the board cannot present the price.
    #
    # Keyed on `PowerResolved` and NOT on `UseSpent`, which is what makes
    # this narrow rather than a free budget. `c.expend_row` emits
    # `UseSpent` and `dsl.use` deliberately does not, so a restore hung on
    # an ordinary *use* can never undo the row's own payment. The row still
    # pays; only the harness's incidental spending is reversed.
    #
    # **`PowerResolved` and not `PowerUsed`, and the difference is the
    # whole fix.** `dsl.use` calls `cast.used()` -- which announces
    # `PowerUsed` -- about 30 lines ABOVE `powers.note_use`, and its own
    # comment says why: the in-flight guard is "set too late to be true
    # for this emit, so is `powers.note_use`". A refund hung there ran
    # before the spend and was overwritten by it; measured, `times` was
    # still 1 at the handler with two `PowerUsed` for the ref in the log.
    _refund_a_price(world, caster, ref)
    _hand_it_a_shooter(world, caster, declared)
    Encounter(world).start()
    # And again once every trait on the board is armed. Two snapshots,
    # because the two branches need different baselines: an ordinary row is
    # credited only with what it installs *after* arming, while a trait's
    # whole content may be the effect arming installed -- and every other
    # creature's traits arm at the same moment.
    # Back where they were put -- **after** arming, not before. Several
    # things between the spawns and here move creatures: the caster's own
    # class features, an ally's, and whatever a trait does as it arms. An
    # ally ended up three squares out of place, which took "grant an ally a
    # basic attack" from working to impossible. The companion is left where
    # it stands; it arrived after the snapshot and is not in it.
    for e, was in spawned.items():
        if world.get(e, Position) is not None:
            place(world, e, was)

    _make_marks(world).armed = set(world.effects.live)
    # **The hand holds every branch of a fork that prints "choose one", so
    # the branches cancel each other out.** `features` above sweeps in
    # every level-0 row of the class, on the stated ground that "every one
    # of them is true of the character at once". That is false for an
    # exclusive fork: the assassin's three guilds each grant their own
    # three cards and `c.forbid` the other six, so a caster holding all
    # three guilds has all nine forbidden and not one of them is usable.
    #
    # Measured: 21 of the 222 unusable rows were forbidden on their own
    # board -- assassin 12, shaman 8, fighter 1 -- and every one of them
    # is a card some legal character holds, because the character who
    # picked that branch holds exactly it.
    #
    # The row under test wins, which is `keep=`'s rule one layer up and
    # for the same reason: a board must not sabotage the measurement it
    # was built to make. Aimed off the **observed** state rather than off
    # a naming convention, so it covers the shaman and the fighter without
    # knowing anything about either -- and it is read at setup, before any
    # provocation, so a forbid a row earns *in play* is untouched. #1336.
    if (_held := world.get(caster, Powers)) is not None:
        _held.forbidden.discard(ref)
    armed = {e.kind for e in world.bus.log[mark:]} - START_NOISE
    world.turn = caster
    # Where the fight begins, which is **before** the opening initiative
    # rolls and not after them. `_fired` used to read the log from a
    # cursor taken after `start()` returned, and `turns._roll_initiative`
    # emits `InitiativeRolled` inside it -- so a row triggered on the roll
    # answered it correctly, was logged correctly, and then went unseen.
    # 28 rows could not be reported as working however well they worked.
    #
    # It is a second cursor rather than a move of the first, because the
    # two answer different questions. "Did this row go off?" wants the
    # whole fight. "What did it do?" for an ordinary row wants only what
    # followed its own use -- credited from the later cursor, or every row
    # in the tree would inherit the opening round's damage and conditions
    # and nothing could ever report SILENT again.
    _make_marks(world).cursor = mark
    # **The class the board dealt, for the one pass that needs to know.**
    # `Character.powers` is non-empty here by design -- the board hands the
    # caster the row under test, the refs it names and its class features,
    # and nothing else -- so `chargen.loadout` never runs and the caster
    # knows **no at-will attack of its own class**. That is why every attack
    # this instrument has ever made is a basic: `mba` is all it has.
    # `_provoke.class_attack` borrows one from here. #668.
    # `setattr`/`getattr` rather than a plain write, so the attribute does
    # not have to be declared on `World` for an instrument's convenience.
    # The three stashes above it -- `setup_effects`, `armed_effects`,
    # `fight_cursor` -- are each carried in `types.py`'s baseline for want
    # of exactly this, and the baseline is not something to add to.
    setattr(world, "audit_cls",  # noqa: B010
            "" if MONSTER_ABILITY.match(ref) else cls)
    if pose:
        _pose(world, caster, declared, foe_team)
    # **Give the row under test its own uses back.** Arming the board runs
    # every trait the caster holds, and one of them -- a theme row printing
    # "give up one of your encounter or daily powers" -- calls
    # `c.expend_row` on whatever `c.choose` hands it, which headless is the
    # **alphabetically first** encounter row the caster knows. On three
    # boards that was the row under test: `p1171`, `p11030` and `p251`
    # arrived already expended, `dsl.usable` answered "expended", and the
    # audit reported them in the bucket it cannot explain -- "no trigger
    # and no Requirement, and still unusable".
    #
    # Only the ref being measured, and only its uses: everything else the
    # arming spent stays spent, because a sibling's expenditure is part of
    # the board. This is the same argument `_provoke.probe` makes for
    # handing back the immediate action -- every row is measured on a board
    # of its own, and the one under test has to be available on it. #760.
    own = world.get(caster, Powers)
    if own is not None and own.times(ref):
        own.restore(ref)
    # **And a sibling the ARMING spent, which is a different thing from a
    # sibling that spent itself.** The paragraph above refuses to restore
    # siblings on the ground that "a sibling's expenditure is part of the
    # board", and that is right for the case it was written about -- a theme
    # row *choosing* to call `c.expend_row`. It is wrong for the spend
    # `turns.arm_traits` makes mechanically: it arms every `action=NONE` row
    # with no declared trigger using `use(..., spend=True)`, so a
    # limited-use sibling is spent before any pass can use it to set the row
    # up, and `_use_rows(_siblings(ref))` then gets `(False, 'expended')`.
    #
    # **In play that spend is never observed**, which is what makes this a
    # board artefact rather than a board fact. `content/CLAUDE.md` measured
    # it: arming happens once per creature per encounter and the world is
    # fresh each time, so `usage=ENCOUNTER` on such a trait "is nearly
    # inert" and either value plays identically. On this board it is not
    # inert -- it is the whole reason a row cannot be posed.
    #
    # Measured over the committed baseline: **86 rows** name a sibling that
    # arming spends -- 42 on `never_refs` and 44 on `silent_refs`. The two
    # commonest shapes are a feat pair (`f3211b` waiting on `f3211`) and the
    # channel-divinity features, where four class rows are spent at arming
    # and every row wanting an unspent one is stuck behind them.
    #
    # Scoped to exactly what `arm_traits` spends -- no action, no declared
    # trigger, not at-will -- so a sibling that spent itself for any other
    # reason stays spent and the paragraph above keeps its case.
    #
    # **Written, proven, and NOT landed, because it moves nothing today.**
    # The restore works: with it, `f3211`'s and the four channel-divinity
    # features' `times` go 1 -> 0 and `usable` goes
    # `(False, 'expended')` -> `(True, '')`. But all 86 rows stay exactly
    # where they were -- 42 never, 44 silent, 0 moved -- because the
    # expended sibling was never the binding constraint; they also want a
    # class lender, which `_TYPED_TRIGGER` and `class_attacks` do not
    # provide.
    #
    # So it is 86 changed boards for no gain, which is the trade that cost
    # this file the prone clear and the companion pose in the same batch.
    # Land it together with the lender, where it pays, and re-sweep once.
    # The code is four lines over `named`, gated on
    # `action is NONE and not triggers and usage is not AT_WILL`. #1411.
    return world, caster, armed


#: What a row needs the board to have *done to somebody* before it can show
#: itself, derived from the row rather than listed per ref.
#:
#: **This is #437's configurable dummy, aimed by the row's own text.**
#: `KNOWN_SILENT` is 231 hand-written excuses and a read of a random 20 found
#: 19 blaming the harness rather than the row. The largest single group is
#: **grabbed, 63 entries** -- *"attacks or acts on a creature it has grabbed;
#: nothing here is grabbed"* -- against 13 for a creature type, which was the
#: knob asked for first.
#:
#: Derived, not tabulated: **57 of those 63 name a grab in their own body**
#: and 35 again in their target line, so the harness can read what to pose.
#: A 63-entry table would go stale the first time a row was rewritten.
#: **A second knob: darkness.** `query.light_level` answers `BRIGHT` for
#: every square of a board that never mentions light, which is the right
#: default and means a row whose destination *must* be dim or dark has
#: nowhere legal to go. `f3066b` and `p14216` teleport only into darkness
#: and so correctly do nothing here -- 48 and 42 attempts, both silent, both
#: right. `query.light_level`'s own docstring counts 13 rows waiting on the
#: light model, so this is not two refs' worth of knob.
#:
#: Aimed by the row's own text like the grab. **`light_level` is the pattern
#: that matters** -- a row that reads the light is a row that wants a lit and
#: a dark square to tell apart, whichever way round its own test runs.
#: `p14216` is the case that settled it: it asks
#: `light_level(...) is not Light.BRIGHT`, so a pattern looking for `DIM` or
#: `DARK` missed it and it went on reporting silent while `f3066b` beside it
#: started firing. The printed phrases are kept as well, for a row that
#: states the requirement without reading it yet.
#:
#: "Dark" alone is deliberately not in here: it would catch every shadow
#: keyword in the tree.
#: **A third knob: the day.** `World.milestones` is 0 on every board this
#: harness builds, which is the right default for a standalone fight and
#: means a row whose clause only pays *after* a milestone can never show
#: itself. `f3536` lays nothing at all below one -- deliberately, because
#: three +0 modifiers would read as a working bonus -- so it reported
#: "fired 48/8 times and did nothing" the moment it stopped being marked.
#:
#: Aimed by the **read**, the pattern `light_level` established: a row that
#: asks `c.milestone()` is a row that wants a board which has reached one,
#: whichever way round its own test runs. There is no printed phrase here to
#: match on as well -- "milestone" in a card's prose is the mechanic itself,
#: so the read is the whole signal. #666.
#:
#: One, not two or four. Every one of the seven rows branches on "at least
#: one" or counts from zero, so one milestone separates both shapes from the
#: default; a larger number would pay more without testing anything further.
#:
#: **It is applied in `board` rather than here**, because `_pose` runs after
#: the traits arm and a passive row has already done its work by then. See
#: `_wants_milestone` below.
#: **A printed Requirement for a weapon held in two hands.** The board
#: deals its casters ONE weapon -- `w3610`, a one-handed heavy blade with
#: reach 1 -- so `_grip_for` has nothing to switch to and eight rows could
#: never meet their Requirement: five want "a two-handed reach weapon" and
#: three want "a melee weapon in two hands". Measured on `p4820`:
#: `(False, 'needs a melee weapon in two hands')` before, `(True, '')` after.
#:
#: `w3614` satisfies both shapes at once -- two-handed, reach 2 -- and is a
#: heavy blade, which is the group the board's casters are already trained
#: in, so the pose changes the Requirement and not the proficiency.
#:
#: **Matched on "two", never on "handed" alone.** `#1340`'s one-handed pose
#: is keyed on "one-handed melee" and the two must not both fire: a row
#: wanting a free hand and a row wanting both hands full are opposite
#: sentences. #1341.
_WANTS_TWO_HANDS = re.compile(
    r"two-handed|in two hands|both hands", re.I
)

#: **"A weapon in one hand and nothing in the other", said three ways.**
#: `_hand_it_the_weapon` matched the bare phrase "hand free" and two rows say
#: it differently -- `p14285`'s "one-handed melee weapon, other hand empty"
#: and `f2544`'s "a weapon in one hand and nothing in the other" -- so each
#: reported UNUSED on a board holding two weapons.
_EMPTY_HAND = re.compile(
    r"hand free|other hand (?:empty|free)|nothing in the other", re.I
)

#: A row whose gate is a shield. The board's characters carry none, so
#: `Gear.shield` is 0 and five rows are refused for it. Not matched when the
#: row wants a hand *empty*, which is the opposite sentence.
_WANTS_SHIELD = re.compile(r"\bshield\b", re.I)

#: A holy symbol, which `chargen` has a constant for and deals to nobody the
#: board fields. The cleric chassis here carries a greataxe.
_WANTS_SYMBOL = re.compile(r"holy symbol", re.I)

#: **A row that wants the caster on its own.** Five rows gate on nobody
#: being near -- "no ally within 5 squares", "no creature may be within 3
#: squares", "at least 5 squares away from your allies", "not adjacent to
#: any of your allies" -- and the board packs its party around the caster,
#: so three of the five were refused for the arrangement and not for
#: themselves. The inverse of every other pose here, and the same shape as
#: `_hand_it_the_weapon`'s "hand free" branch, which empties a grip for
#: the fifteen rows that ask for one.
_WANTS_SOLITUDE = re.compile(
    r"no all(?:y|ies)\b|no creature (?:may be |is )?within"
    r"|at least \d+ squares? away from|not adjacent to any",
    re.I,
)


#: Three Requirements the board never produces, each the *caster's* own
#: state rather than an enemy's. The grab one is the mirror of
#: `_WANTS["grab"]`, which spawns a dummy the caster is holding -- the
#: opposite direction, and the tree's own note calls that "the same
#: wrong-side mistake as the surge and condition poses".
#: **"held by something" is the same state said differently**, and the
#: first pattern missed it: `p10486`'s Requirement is "needs to be held
#: by something" -- our own words for a row whose two printed choices
#: both need a hold to shake off -- and it was refused while
#: `_grabbed_by_a_foe` would have satisfied it outright.
_WANTS_HELD = re.compile(
    r"you (?:must be|are) grabbed|while grabbed|held by something"
    r"|be (?:grabbed|restrained)",
    re.I,
)
_WANTS_WINDED = re.compile(r"used (?:your )?second wind", re.I)
_WANTS_A_KILL = re.compile(r"dropped (?:a|an) (?:real )?enemy", re.I)


#: Two more Requirements about where the caster stands or what it is in.
_WANTS_FLANK = re.compile(r"flank", re.I)
_WANTS_RAGE = re.compile(r"\braging\b", re.I)
#: The same question asked of the **body** instead of the printed text,
#: because no row carries the word in `requires_text` or `trigger` and 21
#: ask in code. See `_pose_rage`, which measured it.
_ASKS_IN_RAGE = re.compile(r"\b(?:in_rage|raging)\s*\(")


#: **The caster's OWN square in shadow**, which is the other side of
#: `_WANTS["dark"]`. That knob paints a patch three or four squares out
#: and stands a light-bearer away from it, deliberately -- "a row that must
#: land in darkness has to be able to tell the dark squares from the lit
#: ones". Four rows print the opposite: the Requirement is that *this
#: creature* is standing in dim light or darkness, and the patch is
#: precisely where it is not.
_WANTS_OWN_SHADOW = re.compile(
    r"(?:must be in|while in)\b[^.]{0,30}?(?:dim light|darkness|shadow)",
    re.I,
)


#: The two inverse light-and-companion Requirements: a row that wants a
#: lamp in hand, and one that wants the spirit gone.
_WANTS_A_LAMP = re.compile(r"carrying a light|light source", re.I)
_WANTS_NO_SPIRIT = re.compile(
    r"companion must not be present|must not have [^.]{0,20}companion", re.I
)


def _pose_lamp_and_spirit(world, caster: int, declared) -> None:  # noqa: ANN001
    """Give the caster a lamp, or take its spirit companion away.

    Two Requirements the board never arranges, and each is the inverse of
    something it does arrange:

    * **"you must be carrying a light source."** `_carries_light` reads a
      `light_radius` modifier "whatever laid it", so `c.light` is the
      whole of it. Labelled `audit:lamp` and **not** `audit:pose`, which
      matters: `_pose_own_shadow` puts out the board's torch by that
      label, and a lamp this pose laid must not be swept up by it. The two
      gates are different sentences and cannot both match.
    * **"your spirit companion must not be present."** The board fields
      one for a shaman, so the row is refused for the companion's
      presence. `c.dismiss_companion` is the printed verb -- "your spirit
      companion disappears" -- and is what the row itself would use.
    """
    want = getattr(declared, "requires_text", "") or ""
    if _NEGATED.search(want) and not _WANTS_NO_SPIRIT.search(want):
        return
    from combat_engine.engine.cast import Cast as _Cast

    if _WANTS_A_LAMP.search(want):
        with contextlib.suppress(Exception):
            _Cast(world, caster, "audit:lamp").light(5)
    if _WANTS_NO_SPIRIT.search(want):
        with contextlib.suppress(Exception):
            _Cast(world, caster, "audit:provoke").dismiss_companion()


#: A printed trigger about the caster spending a move action. Three rows
#: tree-wide, all three unreachable before this pass existed.
_WANTS_A_MOVE_ACTION = re.compile(
    r"\b(?:end|ends|take|takes|use|uses) a move action|\bmove action\b", re.I
)


def _the_caster_takes_a_move_action(world, caster: int, ref: str, cursor: int) -> bool:  # noqa: ANN001
    """Walk the caster one square, on its own turn, as a move action.

    **Nothing on this board moves the caster.** Every movement pass here
    moves a *foe* -- the shift loop, the walk pass, `_stand_off` -- and the
    one exception is `_springs_a_trap`, which walks the caster onto a trap
    for its own reason. So *"you end a move action"* was never true here,
    and the three rows tree-wide that print it all sat in `never_refs`.

    `p9341` fires. `f2255` and `f3055` are the other two.

    **This started out as a cover pass and the plant is what corrected
    it.** `p9341` reads "you end a move action **and have cover against at
    least one creature**", so the first version built the caster a wall --
    one blocking square between it and a foe two squares out, which
    `cover_between` confirmed gives cover 2. Then:

        the wall removed, the walk kept     p9341 still fires
        the wall kept, the walk removed     p9341 goes back to UNUSED

    So the cover was never what was missing: the caster already has cover
    against *somebody* on a board of eight creatures, because a ranged
    line is blocked by the target's own allies. The wall was dead weight
    perturbing every row whose text says "cover", and only the move was
    load-bearing.

    Two things worth keeping from the version that was wrong. Posing cover
    changed **no row's usability** -- of the five rows that ask about it,
    four are already usable and merely unprovoked. And `m3675a2`'s
    `KNOWN_SILENT` excuse, *"requires cover; no terrain here grants any"*,
    names a true fact about the board and the **wrong cause** for that
    row: it is refused for "nearest is 8 squares away". The same shape as
    `an_audit_excuse_can_be_covering_a_bug`.

    On its own turn and with the actions refreshed, because a move action
    is spent from a budget and an earlier pass has usually spent it.
    """
    from combat_engine.engine.components import Position
    from combat_engine.engine.movement import walk as _walk

    declared = get(ref)
    if declared is None or not declared.triggers:
        return False
    if not _WANTS_A_MOVE_ACTION.search(declared.trigger or ""):
        return False

    seat = world.get(caster, Position)
    if seat is None or seat.square is None:
        return False
    home = seat.square
    cx, cy = home
    _was_turn = world.turn
    try:
        _free_the_immediate(world, caster)
        _refresh_actions(world, caster)
        world.turn = caster
        for step in ((cx, cy + 1), (cx, cy - 1), (cx - 1, cy), (cx + 1, cy)):
            if not world.grid.inside(step):
                continue
            if world.grid.occupant(step) is not None:
                continue
            with contextlib.suppress(Exception):
                _walk(world, caster, [step])
                if _fired(world, ref, cursor):
                    return True
            _back_to(world, caster, home)
    finally:
        world.turn = _was_turn
        _back_to(world, caster, home)
    return False


#: A printed trigger about the caster SHIFTING. Four rows tree-wide.
#:
#: Distinct from `_WANTS_A_MOVE_ACTION` above because a shift is not a move
#: action -- and the distinction is the whole reason this pass exists.
#: `MoveEnd` carries a `kind_`, and `i2127p1`'s body opens
#: `if getattr(c.trigger, "kind_", "") != "shift": return`. Measured: the
#: board announced `('teleport', 2)` on **34 of 34** runs, so the row
#: returned on its first line with its arithmetic perfectly fine. #1744.
_WANTS_A_SHIFT = re.compile(r"\byou\b[^.]{0,40}\bshift\b", re.I)


def _the_caster_shifts(world, caster: int, ref: str, cursor: int) -> bool:  # noqa: ANN001
    """Shift the caster one square, on its own turn, as a shift.

    **Every movement this board produced for the caster was a walk or a
    teleport**, and `MoveEnd.kind_` is what tells the three apart. So a row
    gated on a shift could never pass its own first line, however well the
    rest of it worked -- `i2127p1` ran its body 34 times and claimed
    nothing.

    The sibling of `_the_caster_takes_a_move_action` above, gated the same
    way and for the same reason: four rows tree-wide print this trigger, two
    of them already fire through other arrangements, and the remaining two
    had nothing between them.

    `c.shift` rather than `movement.walk`, because the verb is what decides
    the `kind_` -- a walk to an adjacent square is geometrically identical
    and announces the wrong word, which is this repo's own memo about an
    event class not being a trigger.
    """
    declared = get(ref)
    if declared is None or not declared.triggers:
        return False
    if not _WANTS_A_SHIFT.search(declared.trigger or ""):
        return False
    from combat_engine.engine.cast import Cast as _Cast
    from combat_engine.engine.components import Position

    seat = world.get(caster, Position)
    if seat is None or seat.square is None:
        return False
    home = seat.square
    _was_turn = world.turn
    try:
        _free_the_immediate(world, caster)
        _refresh_actions(world, caster)
        world.turn = caster
        with contextlib.suppress(Exception):
            _Cast(world=world, me=caster, ref=ref).shift(1)
            if _fired(world, ref, cursor):
                return True
    finally:
        world.turn = _was_turn
        _back_to(world, caster, home)
    return False


#: A Requirement naming another row that has to be up before this one can
#: be used. Four printed spellings of the same idea, and the fifth --
#: "must be **resolving**" -- is deliberately not here: see below.
_WANTS_A_PARENT = re.compile(
    r"\bthe (p\d+[a-z]?) (?:power|stance|conjuration) must be "
    r"(?:active|activated|up|standing|expended)",
    re.I,
)


def _hand_it_a_shooter(world, caster: int, declared) -> None:  # noqa: ANN001
    """A ranged weapon, for a parent whose reach needs one and says so nowhere.

    `Range(kind="ranged", by_weapon=True)` is the printed `Ranged weapon`
    line. `dsl.usable` refuses such a row with the generic
    `'requirement not met'` when nothing in hand can be fired, and that
    string names no weapon -- so no board knob reading `requires_text`
    can satisfy it. `#1357`.

    Only when nothing already fires, so a board that armed a shooter for
    its own reasons is left exactly as it was.

    `Printed` is **not** `Weapon`: putting one into `Gear.weapons` raises
    inside `_survive_provoking` on `w.item`. Built field by field here for
    that reason, which is the cheapest lesson in this function.
    """
    if declared is None:
        return
    reach = getattr(declared, "reach", None)
    if not (getattr(reach, "by_weapon", False)
            and getattr(reach, "kind", "") == "ranged") \
            and "gear.ranged" not in (
                _source_of(getattr(declared, "body", None),
                           getattr(declared, "ref", "")) or ""):
        return

    from combat_engine.engine.components import Gear, Weapon

    gear = world.get(caster, Gear)
    if gear is None:
        return
    if any(getattr(w, "ranged", None) for w in gear.held):
        return
    from combat_engine import weapons as printed_weapons

    shot = next((p for p in printed_weapons.printed().values()
                 if p.slug == "longbow"), None)
    if shot is None:
        return
    bow = Weapon(
        ref=shot.ref, slug=shot.slug, damage=shot.damage,
        proficiency=shot.proficiency, reach=shot.reach, ranged=shot.ranged,
        thrown=shot.thrown, group=shot.group, category=shot.category,
        hands=shot.hands, properties=shot.properties)
    # **Appending is not enough, and that cost a measurement.** `Gear.held`
    # is a grip model rather than `weapons` minus `stowed`:
    # `__post_init__` wields one thing of each shape and stows the rest,
    # and it does not re-run on a later append. Measured on `p9507`'s
    # board -- `weapons=['mace', 'longbow', 'longbow', 'longbow']` and
    # `held=['mace']`, so three bows were in the kit and none in a hand.
    #
    # So the grip is rebuilt the way `loader._in_hand` builds one: one
    # melee weapon and one shooter, which `#1696` made legal, with
    # `stowed` cleared so nothing the board put away keeps a hand shut.
    gear.weapons = [*gear.weapons, bow]
    gear.stowed = set()


def _hand_it_a_tome(world, caster: int, declared) -> None:  # noqa: ANN001
    """A tome, for a row whose Requirement names one. `#1357`.

    `p10073` prints *"Requirement: You must be wielding a tome"* and no
    class line carries one -- across every class and every leg the
    implements dealt are `w:rod`, `w:staff`, `w:orb`, `w:totem` and
    `w:holy-symbol`, so a dealt wizard never holds the object its own
    card names. `chargen.TOME` exists and is dealt to nobody.

    Measured, which is how the second half of that row's problem was
    found: handing it the tome was **not** enough on its own, because the
    row's gate read `Gear.main` and `main` is documented to skip
    implements. That half is fixed in the row. This is the board half.

    Keyed on the Requirement text rather than on the class, for the same
    reason `_hand_it_the_weapon` is: one row asks this today and the next
    one to ask will say so the same way.
    """
    import re as _re

    if declared is None:
        return
    said = getattr(declared, "requires_text", "") or ""
    if not _re.search(r"\btomes?\b", said, _re.I):
        return

    from dataclasses import replace as _replace

    from combat_engine import chargen as _cg
    from combat_engine.engine.components import Gear

    gear = world.get(caster, Gear)
    if gear is None:
        return
    # Only when it has not already got one, so a board that armed a tome
    # for its own reasons is left exactly as it was.
    if any(getattr(w, "slug", "") == "tome" for w in gear.held):
        return
    # **Appending is not enough**, and this is the lesson `#1357` paid for
    # once already on `_hand_it_a_shooter`: `Gear.held` is a grip model
    # and `__post_init__` does not re-run on a later append, so an
    # appended tome sits in the kit with no hand on it. The grip is
    # rebuilt -- one melee weapon kept, the tome beside it, `stowed`
    # cleared so nothing the board put away holds a hand shut.
    melee = [w for w in gear.weapons
             if w.group != "implement" and not getattr(w, "ranged", None)][:1]
    gear.weapons = [*melee, _replace(_cg.TOME)]
    gear.stowed = set()


def _stand_a_wooden_thing(world, caster: int, declared) -> None:  # noqa: ANN001
    """A Medium wooden object beside the caster. `#1357`.

    `p15831` prints *"you must be adjacent to a Medium or larger tree or
    other wooden object, such as a door or a table"*, and `_beside_wood`
    reads it as a **material** rather than a noun -- the door, the table
    and the tree share nothing else. So the pose is one `terrain.put`
    with the two properties the gate asks about:

        query.scenery(world, within=1, of=eid,
                      material="wood", min_size=Size.MEDIUM)

    Keyed on `wooden`, which reaches **1** declared row. Deliberately not
    keyed on `tree`: five rows ask for a tree *specifically* -- *"a tree,
    treant, or a plant of Large size or bigger"* -- and a wooden door does
    not satisfy those. That row's own docstring makes the distinction and
    this key keeps it.

    Nothing is invented: `terrain.put` already takes `material=` and
    `size=`, so this stands an ordinary object in a square rather than
    painting a state.
    """
    import contextlib as _ctx
    import re as _re

    from combat_engine.content import terrain as _terrain
    from combat_engine.engine.components import Position as _Pos
    from combat_engine.engine.dsl import usable as _usable
    from combat_engine.engine.types import Size as _Size

    if declared is None:
        return
    said = getattr(declared, "requires_text", "") or ""
    if not _re.search(r"wooden", said, _re.I):
        return
    if _usable(world, caster, declared, board=True)[0]:
        return
    here = world.get(caster, _Pos)
    if here is None:
        return
    x, y = here.square
    for dx, dy in ((1, 0), (0, 1), (-1, 0), (0, -1)):
        square = (x + dx, y + dy)
        # `occupant` and `passable`, not a guessed `at` -- `Grid` has no
        # such method and the AttributeError escaped the suppression below
        # because it was raised in this condition rather than inside it.
        # One raise in the audit, which is the number this project treats
        # as inviolable.
        if (not world.grid.inside(square)
                or world.grid.occupant(square)
                or not world.grid.passable(square)):
            continue
        with _ctx.suppress(Exception):
            _terrain.put(world, square, kind="object", material="wood",
                         size=_Size.MEDIUM, hp=10, solid=True,
                         ref="audit:wood")
            return


def _call_the_beast_it_names(world, caster: int, declared) -> None:  # noqa: ANN001
    """The ranger's beast companion, of the category the row names. `#1357`.

    **19 declared rows are gated on a beast companion and the board gave
    none of them one.** Every board in the family carries a companion of
    `kind='spirit'` with an empty `ref`, and no ranger the board deals
    has a `beast:<ref>` choice on its `Build` -- so `c.call_beast` reads
    no category and returns 0. `p13697` is the row that found this.

    Nine of the 19 were *passing anyway*, which is the part worth
    knowing: `_has_beast` asks only whether the caster owns **a**
    companion, so a spirit satisfied *"you must have a beast
    companion"*. Those nine are deliberately left alone here -- see the
    refusal gate below -- because re-staging a board that already
    reaches its row can only move verdicts. The laxness itself is a
    content question and is filed as one.

    **The category comes off the row's own `requires_text`, never a
    blanket beast**, and that is this pose's whole design. `level_2_b`
    records the measurement: the ref-specific rows were once all gated
    on `_has_beast`, so *"fielding any beast made all nine usable and
    eight of them were wrong -- measured with a bear: 9 usable before,
    1 after"*. A pose that fields one beast for every row in the family
    would walk straight back into that. So `comp:91` is posed for the
    row that names `comp:91`, and `comp:1` -- the bear, the category
    `#235` implements -- only for a row that names none.

    All seven refs the family names were checked against the
    `companion` table before this was written: every one is present with
    a spec, so `call_beast` builds a printed block rather than a
    synthesised creature.

    Probed before being written, on each row's own board: `p13697`,
    `p13699` and `p13703` all read `usable -> (True, "")` afterwards,
    each with the beast it names, and the staged spirit is replaced
    rather than joined -- `call_companion` moves the one you have.
    """
    import contextlib as _ctx
    import re as _re

    from combat_engine.engine.cast import Cast as _Cast
    from combat_engine.engine.components import Build as _Build
    from combat_engine.engine.components import Position as _Pos
    from combat_engine.engine.dsl import usable as _usable

    if declared is None:
        return
    said = getattr(declared, "requires_text", "") or ""
    # **The predicate by name as well as the printed text**, because one
    # row in the family prints neither: `p12503` is gated on
    # `_bloodied_beast`, which wraps `_has_beast`, and its
    # `requires_text` says only "you must be bloodied".
    #
    # **A named set and not a `"beast" in` substring**, which is the
    # version this was written as first and it was wrong. Seventeen
    # druid rows are gated on `in_beast_form` or `out_of_beast_form` --
    # wild shape, a different mechanism that has nothing to do with a
    # companion -- and a substring test staged a beast companion for
    # every one of them. Over-application in a pose is the failure mode
    # this family has already paid for once (`_has_beast`, nine rows
    # usable where eight should not have been), so the names are listed.
    _COMPANION_GATES = frozenset(
        {"_has_beast", "_bloodied_beast", "has_beast_companion"}
    )
    gate = getattr(getattr(declared, "requires", None), "__name__", "") or ""
    if (not _re.search(r"beast companion", said, _re.I)
            and gate not in _COMPANION_GATES):
        return
    # Only when the row is actually refused. Nine rows in this family
    # already reach themselves on the staged spirit, and restaging them
    # would swap a companion's whole block under a green verdict.
    if _usable(world, caster, declared, board=True)[0]:
        return
    held = world.get(caster, _Build)
    here = world.get(caster, _Pos)
    if held is None or here is None:
        return
    # The row's own category, or the bear when it names none.
    named = _re.search(r"\b(comp:\d+)\b", said)
    ref = named.group(1) if named else "comp:1"
    x, y = here.square
    at = next(
        (
            (x + dx, y + dy)
            for dx, dy in ((1, 0), (0, 1), (-1, 0), (0, -1))
            # `occupant` and `passable`, not a guessed `at` -- `Grid` has
            # no such method, and the one time that was assumed the
            # AttributeError escaped a suppression by being raised in the
            # condition rather than inside it.
            if world.grid.inside((x + dx, y + dy))
            and not world.grid.occupant((x + dx, y + dy))
            and world.grid.passable((x + dx, y + dy))
        ),
        None,
    )
    if at is None:
        return
    with _ctx.suppress(Exception):
        held.choices = (
            *(c for c in held.choices if not c.startswith("beast:")),
            f"beast:{ref}",
        )
        _Cast(world=world, me=caster, ref=declared.ref).call_beast(at=at)


def _pose_a_spent_form(world, caster: int, declared) -> None:  # noqa: ANN001
    """A guardian form, with its own attack already used. `#1357`.

    `p5591` prints *"Requirement: you must be in a guardian form and have
    used its attack"* and the whole row is that Requirement's undoing --
    it hands the form's attack back. So the board has to reach a state two
    uses deep, which no knob built so far does: a form **up**, and the
    form's own attack **spent**.

    Both halves are needed and neither is paintable.
    `_spent_form_attack` derives the attack's ref from the effect the form
    leaves -- every warden form prints its attack as a second block and
    the importer mints it `<form>b` -- then asks `Powers.times(ref) > 0`.
    So nothing short of using both satisfies it, which is the same
    argument `_pose_the_parent_power` makes about a stance.

    Measured: **21** heroic warden forms carry a `b` sibling, all `daily`
    `minor`, and exactly **1** declared row asks this -- so the text key
    reaches one row, and the form is taken as the lowest of the 21 rather
    than from a list that would go stale the next time one lands.

    Probed before being written: on `audit.board("p5591", 1)` the row is
    refused with its own Requirement, and after granting and using
    `p5103` and `p5103b` it reads `usable -> (True, "")`.
    """
    import contextlib as _ctx
    import re as _re

    from combat_engine.engine.cast import Cast as _Cast
    from combat_engine.engine.components import Powers as _Powers
    from combat_engine.engine.dsl import REGISTRY as _REG
    from combat_engine.engine.dsl import usable as _usable
    from combat_engine.engine.dsl import use as _use

    if declared is None:
        return
    said = getattr(declared, "requires_text", "") or ""
    if not _re.search(r"guardian form.*used its attack", said, _re.I | _re.S):
        return
    # Only when the row is actually refused -- a board that reached this
    # state for its own reasons needs nothing doing.
    if _usable(world, caster, declared, board=True)[0]:
        return

    forms = sorted(
        r for r, pw in _REG.items()
        if getattr(pw, "cls", "") == "warden"
        and f"{r}b" in _REG
        and getattr(pw, "level", 99) <= 10
    )
    known = world.get(caster, _Powers)
    if not forms or known is None:
        return
    form = forms[0]
    spare = _Cast(world=world, me=caster, ref="audit:form")
    for ref in (form, f"{form}b"):
        if ref not in known.all:
            with _ctx.suppress(Exception):
                spare.grant_row(ref, on=caster)
    # **The form is USED and its attack is NOTED, and the asymmetry is
    # measured rather than stylistic.** Probed inside this pass:
    #
    #     use(p11072)   -> True     the form goes up
    #     use(p11072b)  -> False    its attack has nobody to hit
    #
    # This pose runs before the board places its foes, so the attack half
    # cannot be driven here -- and moving the pose later would put it after
    # the arming that reads the Requirement. `_spent_form_attack` asks
    # exactly one thing of the attack, `Powers.times(ref) > 0`, and
    # `note_use` is how the engine records that. So the form's effect is
    # real and the attack's spend is recorded the way a real use records
    # it, which is the same technique `drivers` uses for a spent power.
    with _ctx.suppress(Exception):
        _use(world, caster, form)
    with _ctx.suppress(Exception):
        known.note_use(f"{form}b", getattr(world, "round", 1))


def _pose_the_parent_power(world, caster: int, declared) -> None:  # noqa: ANN001
    """Use the row's parent power, for a second card that needs it up.

    A `...b` row is the second card printed inside another power, and a
    good many of them gate on the first being live -- *"the p10848 power
    must be active"*. The board deals the child and never the parent, so
    `usable()` refuses before any provocation runs and the row reports
    UNUSED with its own Requirement as the reason. Nine power rows in
    `never_refs` say this.

    So the parent is granted and **used**, which is the only way to put a
    stance up or a conjuration on the floor -- there is no state to paint.
    Measured over the nine:

        p10493b  "the p10493 stance must be up and a hand free"   usable
        p10848b  "the p10848 power must be active"                usable
        p13442b  "the p13442 conjuration must be standing"        usable
        p14510   "the p15852 power must be expended"              usable
        p10197b  "...active, its ally within 10 squares"          no
        p12787b  "the p12787 power must be active"                no
        p9507b   "the p9507 power must be activated"              no
        p464b    "the p464 power must be resolving"               no
        p465b    "the p465 power must be resolving"               no

    **"Resolving" is a window and not a state**, which is why
    `_WANTS_A_PARENT` does not match it. `p464b` and `p465b` want to be
    offered *while their parent is mid-resolution*, so nothing a pose can
    do reaches them -- the board would have to interrupt the parent's own
    body. They are the honest residue of this family rather than a gap in
    this function.

    `p12787b` and `p9507b` use their parent and are still refused, so
    whatever "active" means for those two is not set by using it; left
    alone rather than guessed at. `p10197b` wants a range band as well.

    Granted with `Powers.known` and left there: the parent is the row's own
    other half, so a board holding both is what the card describes. The
    *action* it spends is given back, because the child is frequently an
    immediate and the parent would otherwise have eaten its turn.
    """
    import contextlib as _ctx

    from combat_engine.engine.components import Powers
    from combat_engine.engine.dsl import usable as _usable
    from combat_engine.engine.dsl import use as _use

    if declared is None:
        return
    said = getattr(declared, "requires_text", "") or ""
    found = _WANTS_A_PARENT.search(said)
    # **The conjured-weapon case skips the `usable` gate below**, and the
    # distinction is the whole reason it is a separate branch. A
    # Requirement naming a parent makes `usable` answer False, so that
    # gate is a cheap "is anything actually wrong". A **trigger** naming
    # the weapon leaves `usable` perfectly happy -- the row is an
    # `action=NONE` interrupt -- and what is missing is a weapon in hand
    # for the provocation to swing with. Gated on `usable` these two rows
    # went on reading UNUSED.
    sibling = "" if found else _conjuring_sibling(declared)
    parent = found.group(1) if found else sibling
    if not parent:
        return
    if parent == getattr(declared, "ref", ""):
        return
    # Only when the row is actually refused -- a Requirement naming a
    # parent the board happens to have dealt needs nothing doing, and
    # using the parent anyway would spend a turn and credit the child with
    # whatever the parent emitted.
    if not sibling and _usable(world, caster, declared, board=True)[0]:
        return
    known = world.get(caster, Powers)
    if known is None:
        return
    if parent not in known.known:
        known.known.append(parent)
    # **The parent's own Requirement has to be met too**, and this is
    # where three sessions' worth of "whatever 'active' means is not set
    # by using the parent" came from. Running the parent's body directly
    # makes all four of the refused children usable, so the children are
    # fine; what fails is `_use` on a parent the board has not equipped --
    # and it fails inside the `suppress` below, so the child goes on
    # reporting UNUSED with the **child's** Requirement as the reason.
    #
    # `p12787` refuses for `'a bow'`. Measured: a longbow in
    # `Gear.weapons` makes it usable and using it makes `p12787b` usable.
    # `_hand_it_the_weapon` already reads a row's own weapon word out of
    # its `requires_text` and `trigger`; it was simply never asked about
    # the parent, only about the row under test. #1357.
    _hand_it_the_weapon(world, caster, REGISTRY.get(parent))
    # **And the parent's *reach* requirement, which no text names.**
    # `_hand_it_the_weapon` above reads a row's own `requires_text` and
    # `trigger` for a weapon word. `p9507` and `p10197` have neither:
    # their cards print `Ranged weapon`, so the requirement lives in
    # `reach=Range(kind="ranged", by_weapon=True)` and `usable` refuses
    # them with the generic `'requirement not met'` -- which is why three
    # sessions read the children's "must be active" and never saw the
    # parent needed a bow.
    #
    # Measured: a longbow in `Gear.weapons` makes both usable, and both
    # children usable after it.
    #
    # Scoped to the parent pose rather than folded into
    # `_hand_it_the_weapon`, deliberately: 115 declared rows carry a
    # ranged `by_weapon` reach and almost all of them already fire, so
    # arming every board that way would move verdicts nobody asked about.
    # Only a row the pose is already rescuing gets this.
    _hand_it_a_shooter(world, caster, REGISTRY.get(parent))
    if sibling:
        # **A hand has to be free, or the conjuring row refuses.** `p15895`
        # prints *"Requirement: you must have a hand free"* and the board
        # arms the caster -- so the pose granted the row, `use` answered
        # the Requirement, and both children went on reading UNUSED with a
        # weapon in hand and none conjured.
        #
        # Stowed rather than discarded: `Gear.held` is `weapons` minus
        # `stowed`, so this frees the hand without taking anything away,
        # and the conjured weapon's own teardown puts the board back. After the two
        # calls above, since the first lends a blade to whoever has none. #2580.
        from combat_engine.engine.components import Gear as _Gear

        gear = world.get(caster, _Gear)
        if gear is not None:
            gear.stowed.update(w.ref for w in gear.held)
    with _ctx.suppress(Exception):
        _use(world, caster, parent)
    _free_the_immediate(world, caster)
    _refresh_actions(world, caster)


#: A trigger that names a weapon the character had to conjure first.
#:
#: `p15899` and `p15900` print *"you hit an enemy ... using your <theme>
#: weapon"*, and the weapon comes from a **sibling row of the same
#: theme** rather than from a Requirement naming a ref. So
#: `_WANTS_A_PARENT` cannot match it -- there is no ref in the sentence --
#: and both rows read UNUSED the moment their trigger was narrowed
#: correctly: before the narrowing they fired on any hit, which is the
#: looser direction and the reason the clause was dropped.
_WANTS_A_CONJURED_WEAPON = re.compile(
    r"using your (?:\w+[- ])?weapon", re.I,
)


def _conjuring_sibling(declared) -> str:  # noqa: ANN001
    """The row of this one's class that conjures the weapon it names.

    Found off the **corpus** rather than from a table, because the link is
    "same class, and that one calls `c.conjure_weapon`" -- there is no ref
    in the printed trigger to read. One match or none: a theme that
    conjured two weapons would be ambiguous, and `""` is then the honest
    answer rather than a guess.
    """
    import inspect

    from combat_engine.engine.dsl import REGISTRY

    said = getattr(declared, "trigger", "") or ""
    if not _WANTS_A_CONJURED_WEAPON.search(said):
        return ""
    mine = getattr(declared, "cls", "")
    if not mine:
        return ""
    found = []
    for ref, row in REGISTRY.items():
        if ref == getattr(declared, "ref", "") or getattr(row, "cls", "") != mine:
            continue
        try:
            body = inspect.getsource(row.body)
        except (OSError, TypeError):
            continue
        if "conjure_weapon(" in body:
            found.append(ref)
    return found[0] if len(found) == 1 else ""


def _refresh_actions(world, caster: int) -> None:  # noqa: ANN001
    """Give back the standard, move and minor actions for this turn.

    Used after a pose has *spent* one. A pose is meant to be setup rather
    than a turn, so a row needing a standard action must not find it gone
    because the arrangement used one up.
    """
    from combat_engine.engine import Budget

    budget = world.get(caster, Budget)
    if budget is not None:
        budget.refresh()


def _pose_own_shadow(world, caster: int, declared) -> None:  # noqa: ANN001
    """Put the caster's own square, and its surrounds, in darkness.

    `Grid.light` is the map and `query.light_level` reads it, so this is
    the same mechanism `_WANTS["dark"]` uses -- painted terrain rather
    than a zone, for that knob's reason: a zone is an effect with an owner
    and a duration, and would show up in the row's own credit.

    The ring as well as the square, because a Large creature occupies more
    than one and `light_level` is asked of wherever it actually stands.

    Measured: `p13992` and `p16484` report `light=bright` on a fresh board
    and become usable the moment the square under the caster is `DARK`.
    """
    from combat_engine.engine.components import Position as _Pos
    from combat_engine.engine.types import Light as _Light

    want = getattr(declared, "requires_text", "") or ""
    if not _WANTS_OWN_SHADOW.search(want):
        return
    if _NEGATED.search(want):
        return
    here = world.get(caster, _Pos)
    if here is None:
        return
    cx, cy = here.square
    for dx in (-1, 0, 1):
        for dy in (-1, 0, 1):
            world.grid.light[(cx + dx, cy + dy)] = _Light.DARK
    # **And put out the board's own torch**, which is the whole reason a
    # painted square was not enough. `light_level` walks carriers after the
    # terrain -- "anything within that radius is bright however dark the
    # square itself is" -- and `_WANTS["dark"]` stands a bearer near the
    # caster on purpose, for the rows that put lights *out*. Measured: one
    # creature at `light_radius=2`, label `audit:pose`, adjacent to the
    # caster, so `grid.light` read `dark` and `light_level` read `bright`.
    #
    # Only the board's own, by label. A light a *row* laid is that row's
    # business and removing it would be the instrument editing the thing it
    # is measuring.
    from combat_engine.engine import Mods as _Mods

    for _eid, mods in world.each(_Mods):
        keep = [
            m for m in mods.items
            if not (m.what == "light_radius" and m.label == "audit:pose")
        ]
        if len(keep) != len(mods.items):
            mods.items[:] = keep


#: A row that wants a **wall** beside it, by its printed words or by the
#: read its predicate makes. `#1357` names `p13216` -- *"an enemy hits you
#: with a melee attack while you are beside blocking terrain"* -- and the
#: board lays **one** blocking square on the whole map, nowhere near the
#: caster.
_WANTS_BLOCKING = re.compile(r"blocking terrain", re.I)


def _pose_a_second_wearer(world, caster: int, declared) -> None:  # noqa: ANN001
    """An ally wearing the **same item** as the caster. `#1619`.

    `i1492` is printed as a pair of itself -- the partner is an ally
    wearing that very ref -- so a row answering for *any* ally in range is
    wider than print. Narrowing it needs a board with two wearers, and
    this one equips the row's own item on the caster alone.

    **Reachable in play, measured rather than assumed:** over 30 dealt
    parties **9** have two members wearing the same neck item, because
    `chargen.treasure` deals three items per character with nothing
    coordinating across the party.

    Gated on the row **reading** an ally's worn copy of its own item --
    the predicate or body has to mention `worn` and the item's own ref --
    so a row that merely has an item in a slot is untouched. One row asks
    today.

    The caster's own `Magic` is copied rather than a fresh one built: the
    pair is the *same* printed item, and a second object with different
    numbers would be a different card.
    """
    from combat_engine.engine.components import Gear as _Gear

    ref = getattr(declared, "ref", "") or ""
    item = re.match(r"^(i\d+)[px]\d+$", ref)
    if item is None:
        return
    mine = item.group(1)
    text = _source_of(getattr(declared, "body", None), ref)
    text += _source_of(getattr(getattr(declared, "on", None), "when", None))
    if "worn" not in text or mine not in text:
        return
    worn = getattr(world.get(caster, _Gear), "worn", None) or {}
    magic = next((m for m in worn.values()
                  if getattr(m, "ref", "") == mine), None)
    if magic is None:
        return
    for mate in sorted(_allies_of(world, caster)):
        if mate == caster:
            continue
        theirs = getattr(world.get(mate, _Gear), "worn", None)
        if theirs is None:
            continue
        theirs[getattr(magic, "slot", "neck") or "neck"] = magic
        return


def _pose_blocking(world, caster: int, declared) -> None:  # noqa: ANN001
    """Put a wall against the caster, for a row whose card names one.

    `Grid.blocking` is the map's own walls, which `terrain.dress` lays and
    `_beside_blocking` reads -- *"any sq in world.grid.blocking for sq in
    spread(mine, 1) - mine"*. So a single square touching the caster's
    footprint is the whole pose.

    **One square, not a wall**, and not under the caster: blocking the
    square it stands in is not a board any card describes, and a row that
    measures *away* from the wall needs somewhere to go.

    **`#1357` warned this might buy nothing**, because `c2c4da99` built a
    wall arrangement for the *cover* rows and removed it -- there the wall
    was dead weight and only the move was load-bearing. The difference
    here is that the sentence asks for the terrain itself rather than for
    what it provides, and the gate is the printed phrase. Two rows ask:
    `p13216` and `p10702`, both in `never_refs`.
    """
    from combat_engine.engine.components import Position as _Pos

    asking = " ".join((
        getattr(declared, "requires_text", "") or "",
        getattr(declared, "trigger", "") or "",
        getattr(getattr(declared, "on", None), "text", "") or "",
    ))
    if not _WANTS_BLOCKING.search(asking):
        return
    here = world.get(caster, _Pos)
    if here is None:
        return
    world.grid.blocking.add((here.square[0], here.square[1] - 1))


def _pose_flanking(world, caster: int, declared) -> None:  # noqa: ANN001
    """Put the caster and an ally on opposite sides of one enemy.

    Three rows print a flanking Requirement and the board arranges its
    creatures by the encounter rather than by the card, so flanking
    happens only by luck. `query.flanked_by` is the reader and
    `Grid.flanks` the geometry; neither needed anything, the board simply
    never stood anybody opposite anybody.

    Whoever is already in the two squares is moved out of the way first,
    and everything goes through `Grid.lift`/`Grid.place` -- the occupant
    index is a separate map, which is the correction `_stand_off` and
    `_stand_alone` both carry.
    """
    from combat_engine.engine.components import Position as _Position
    from combat_engine.engine.query import enemies as _foes

    if not _WANTS_FLANK.search(getattr(declared, "requires_text", "") or ""):
        return
    if _NEGATED.search(getattr(declared, "requires_text", "") or ""):
        return
    foes = [f for f in _foes(world, caster) if alive(world, f)]
    mates = [a for a in _allies_of(world, caster) if a != caster]
    if not foes or not mates:
        return
    seat = world.get(foes[0], _Position)
    if seat is None:
        return
    middle = seat.square

    def put(who: int, where: tuple[int, int]) -> None:
        if not world.grid.inside(where) or not world.grid.passable(where):
            return
        sitting = world.grid.occupant(where)
        if sitting is not None and sitting != who:
            spare = world.get(sitting, _Position)
            if spare is not None:
                world.grid.lift(sitting)
                spare.square = (1, 1)
                with contextlib.suppress(Exception):
                    world.grid.place(sitting, frozenset({(1, 1)}))
        here = world.get(who, _Position)
        if here is None:
            return
        world.grid.lift(who)
        here.square = where
        world.grid.place(who, frozenset({where}))

    put(caster, (middle[0] - 1, middle[1]))
    put(mates[0], (middle[0] + 1, middle[1]))


def _pose_rage(world, caster: int, declared) -> None:  # noqa: ANN001
    """Put the caster in a rage, for a row whose Requirement is one.

    `content.powers.barbarian.rage.RAGE` is the word the stance label
    carries and `raging()` is one `stance_of` read away, so this is the
    board using the class's own vocabulary rather than inventing a flag.

    **This was dead code, and the obvious repair is vacuous.** It gated on
    `requires_text` alone. Measured over the whole registry: **21 rows call
    `in_rage()`/`raging()` and 0 of them carry the word in `requires_text`**
    -- and the only 2 rows that do carry it never call either verb. So the
    pose fired exclusively for rows that did not want it.

    The obvious fix is to read `trigger` as well, which is what
    `_pose_own_history` does fifteen lines below and what the diagnostic
    sweep recommended. **It moves nothing**: the word is in neither field
    for all 21 rows -- measured, `requires_text` 0, `trigger` 0, neither 21.
    These rows do not *declare* a rage requirement at all; they ask in the
    body, as `in_rage(c)`.

    So the needle is the **body**, read through `_source_of` for the reason
    its own docstring gives. `requires_text` stays in the test because the
    2 rows that spell it out are entitled to the pose, and `_NEGATED` still
    guards a Requirement phrased the other way -- a body that merely *reads*
    `in_rage` has no negation to find, which is why that guard is left on
    the declared text only. #1411.
    """
    asked = _WANTS_RAGE.search(getattr(declared, "requires_text", "") or "")
    body = _source_of(getattr(declared, "body", None),
                      getattr(declared, "ref", ""))
    if not asked and not _ASKS_IN_RAGE.search(body):
        return
    if _NEGATED.search(getattr(declared, "requires_text", "") or ""):
        return
    from combat_engine.content.powers.barbarian.rage import RAGE
    from combat_engine.engine.cast import Cast as _Cast

    with contextlib.suppress(Exception):
        _Cast(world, caster, f"audit:{RAGE}").stance(label=f"{RAGE} audit")


def _pose_own_history(world, caster: int, declared) -> None:  # noqa: ANN001
    """Put the caster into a state its own Requirement asks for.

    Three gates, each about something the caster has done or had done to
    it, and none of them posed anywhere:

    * **"you must be grabbed"** -- `_grabbed_by_a_foe` exists and was
      reached by one pass only. `_WANTS["grab"]` poses the other
      direction, a dummy the caster is holding, which is right for "a
      creature it has grabbed" and reaches this not at all.
    * **"must have used your second wind during this encounter"** --
      `c.second_wind` is the verb and the board never spends one.
    * **"must have dropped an enemy this turn"** -- one `world.damage`
      past a foe's remaining hit points.

    Posed at board time rather than provoked, which is the whole reason
    they needed anything: all three are **Requirements**, so `usable`
    refuses the row before any provocation runs and the passes that
    produce these events later cannot help.
    """
    said = " ".join((
        getattr(declared, "requires_text", "") or "",
        getattr(declared, "trigger", "") or "",
    ))
    if _NEGATED.search(getattr(declared, "requires_text", "") or ""):
        return
    if _WANTS_HELD.search(said):
        _grabbed_by_a_foe(world, caster)
    if _WANTS_WINDED.search(said):
        from combat_engine.engine.cast import Cast as _Cast
        with contextlib.suppress(Exception):
            _Cast(world, caster, "audit:provoke").second_wind()
    if _WANTS_A_KILL.search(said):
        from combat_engine.engine import Health as _Health
        from combat_engine.engine.query import enemies as _foes

        for foe in _foes(world, caster):
            hurt = world.get(foe, _Health)
            if hurt is None or not alive(world, foe):
                continue
            world.damage(caster, foe, hurt.hp + hurt.max_hp)
            break


def _stand_alone(world, caster: int, declared) -> None:  # noqa: ANN001
    """Clear the ground around the caster, for a row whose gate is that.

    Everybody else goes to the squares **furthest from the caster** that
    the grid has, which on a 24x16 board is comfortably outside any radius
    these cards name -- the widest is 5.

    **Through `Grid.lift`/`Grid.place`, never `Position.square` alone**,
    which is the correction `_stand_off` carries for the same reason: the
    occupant index is a separate map and writing the component without
    re-indexing leaves one creature in two places for every pass after
    this one.

    A companion goes too. The printed lines say "no creature" and "no
    ally", and a spirit companion is both.
    """
    from combat_engine.engine.components import Position as _Position
    from combat_engine.engine.query import creatures as _creatures

    said = " ".join((
        getattr(declared, "requires_text", "") or "",
        getattr(declared, "trigger", "") or "",
    ))
    if not _WANTS_SOLITUDE.search(said):
        return
    spot = world.get(caster, _Position)
    if spot is None:
        return
    here = spot.square
    # `Grid` carries `width`/`height` and no iterator over its squares --
    # `squares_of` answers a *creature's* footprint, which is a different
    # question and is what the first draft reached for. It raised on all
    # three rows, which `audit.py`'s raise count named immediately.
    room = sorted(
        (
            (x, y)
            for x in range(world.grid.width)
            for y in range(world.grid.height)
            if world.grid.passable((x, y))
            and world.grid.occupant((x, y)) is None
        ),
        key=lambda sq: -max(abs(sq[0] - here[0]), abs(sq[1] - here[1])),
    )
    # **Only the creatures the sentence is about.** "No ally within 5
    # squares" says nothing about enemies, and clearing those away too
    # left `p2260` refused for `nearest is 17 squares away` -- its own
    # attack had nobody to aim at, so the pose met the Requirement and
    # took the row's target with it. "No creature within 3 squares" does
    # mean everybody, and `p2297` and `p16454` are posed on that reading.
    about_allies = re.search(r"all(?:y|ies)", said, re.I) and not re.search(
        r"\bcreature\b", said, re.I
    )
    mine = set(_allies_of(world, caster))
    for other in sorted(_creatures(world)):
        if other == caster or not room:
            continue
        if about_allies and other not in mine:
            continue
        seat = world.get(other, _Position)
        if seat is None:
            continue
        where = room.pop(0)
        world.grid.lift(other)
        seat.square = where
        world.grid.place(other, frozenset({where}))


#: **An item a Requirement says is on your person.** Three theme rows gate
#: on `ref in Gear.carried` and the board deals the character nothing, so
#: all three were refused for a bag rather than for anything they do. The
#: ref is read out of our own `requires_text`, which is where it is already
#: written -- not parsed out of the printed card.
_CARRIES_ITEM = re.compile(
    r"\b(i\d+)\b[^.]{0,40}?(?:on your person|in your possession|carried)",
    re.I,
)

#: What `_WANTS_TWO_HANDS` reaches for. A ref and not a group, because the
#: Requirement is about the grip rather than the family.
_TWO_HANDED_REACH = "w3614"

#: **The companion category a Requirement names.** Ten rows print "you
#: must have a `comp:N` beast companion" and the board fields a companion
#: with `ref = ''` -- a beast of no category at all, which is `#1343`.
#: The gate reads `Companion.ref`, so the category is one field and the
#: board simply never set it.
_WANTS_BEAST = re.compile(r"\b(comp:\d+)\b")

#: **Three printed Requirements about somebody's STATE that no knob posed.**
#: `_pose_conditions` reads `Target.conditions` and lays them on an enemy,
#: which reaches none of these: "bloodied" is a hit-point reading rather
#: than a `Condition`, "a dying ally" is on the caster's own side, and
#: "you must be marked" is about the caster. Six rows between them. #1341.
_WANTS_STATE = (
    ("bloodied_foe", re.compile(r"bloodied (?:enemy|creature|foe)", re.I)),
    ("dying_ally", re.compile(r"dying ally", re.I)),
    ("marked_me", re.compile(r"you must be marked|^must be marked", re.I)),
    # **A condition on the CASTER, which is the same wrong-side mistake
    # the surge poses were.** `_pose_conditions` reads `Target.conditions`
    # and lays them on an **enemy**, which is right for "targets a prone
    # creature" and reaches none of the seven rows whose printed Trigger
    # is *"you are dazed, stunned or weakened"*, *"you are surprised"*,
    # *"an effect dazes, dominates, or stuns you"*. Those are about the
    # caster.
    #
    # Matched out of the **trigger text**, which is the one place the
    # states are named: a Trigger is a printed sentence rather than a
    # declaration, so there is no `Target.conditions` to read and nothing
    # to keep in step. `_pose_conditions`' own rule -- read the
    # declaration -- does not apply where there is none.
    ("condition_me", re.compile(
        r"\byou are (?:dazed|stunned|weakened|surprised|grabbed|restrained"
        r"|immobilized|slowed|dominated|blinded)"
        r"|\byou are affected by a"
        r"|dazes, dominates, or stuns you"
        r"|(?:dazed|stunned|dominated) while you"
        # **"You must be prone", which is the caster's own state and is not
        # what `_pose_conditions` poses.** That one reads
        # `Target.conditions` and lays them on an **enemy**, which is right
        # for "targets a prone creature" and the wrong side entirely for a
        # row whose Requirement is that *you* have something to stand up
        # from. `p9295` is the acrobatic stand and was UNUSED for it.
        #
        # Anchored on "you", so "a prone creature" stays with the
        # enemy-side pose where it belongs.
        r"|\byou (?:must be|are) prone", re.I)),
    # **A fourth, because one row wants two of these at once.** `p9338`
    # prints "you must be marked, AND concealed from whoever marked you",
    # so marking it alone left it refused -- the pose has to satisfy the
    # whole sentence or it satisfies none of it.
    ("concealed_me", re.compile(r"conceal", re.I)),
)

_WANTS = (
    ("grab", re.compile(r"grabb|GRABBED|c\.grabbing")),
    ("dark", re.compile(
        r"light_level|light_radius|dim light|darkness"
        r"|Light\.DIM|Light\.DARK")),
)

#: The milestone read, matched the way the light one is: a row that asks
#: `c.milestone()` wants a board that has reached one, whichever way round
#: its own test runs. **Not in `_WANTS`**, because that table is applied
#: after the traits arm and this has to be set before them -- see `board`.
_WANTS_MILESTONE = re.compile(r"c\.milestone\(")


def _wants_milestone(declared) -> bool:  # noqa: ANN001
    """Does this row read the day's milestone count?"""
    if declared is None:
        return False
    src = _source_of(declared.body, getattr(declared, "ref", ""))
    return bool(_WANTS_MILESTONE.search(src))


#: **A fourth knob: a climbable surface.** `Grid.climb_dc` is empty on every
#: board this harness builds, which is the deliberate default -- a square
#: absent from it is not a wall, the same bargain `Grid.porous` and
#: `Grid.light` strike -- and it means a row that reduces a climb DC has no
#: square to reduce one on. `p10699` reported SILENT the moment it stopped
#: being marked, for the harness's reason and not its own.
#:
#: Aimed by the **read**, which is the pattern `light_level` established and
#: `c.milestone()` repeated: a row that touches the climb model wants a
#: board with a surface in it, whichever way round its own test runs. Two
#: rows match today and they are the whole printed population of the
#: mechanic, so this is not a knob built for one ref.
#:
#: **Painted clear of every creature**, which is what makes it as safe as
#: the milestone. `query.speed` consults `movement.climbs` when a creature
#: is standing on such a square, so a wall under somebody's feet would have
#: every creature on the board rolling athletics to move and falling when it
#: failed -- the loudest possible collateral. Placed where nobody stands,
#: the only thing that can find it is a row looking for it. #1300.
_WANTS_CLIMB = re.compile(r"climb_dc|movement\.climbs|\bclimbs\(")


#: Rows that read the deep-liquid map. Matched in the body's source, the
#: way `_WANTS_CLIMB` is, so a row written against `Grid.liquid` later is
#: posed a pool without anybody adding its ref here.
_WANTS_LIQUID = re.compile(r"crosses_liquid|liquid_body|grid\.liquid|c\.freeze\(")


def _wants_liquid(declared) -> bool:  # noqa: ANN001
    """Does this row read the deep-liquid map?"""
    if declared is None:
        return False
    src = _source_of(declared.body, getattr(declared, "ref", ""))
    return bool(_WANTS_LIQUID.search(src))


def _fill_a_pool(world, caster: int) -> None:  # noqa: ANN001
    """One body of deep water, reaching the caster by a single square.

    **Exactly ONE square of it touches the caster**, which the first
    version got wrong: grown from every free neighbour it wrapped each
    caster in water, and a liquid square costs 2 -- so every printed
    `c.shift(1)` had nowhere it could afford to go. `m3254a3` is
    `c.shift(1)` and nothing else; it went silent, and `--sample 400`
    caught it as the one newly silent row in the corpus.

    A pool reaching the caster by one mouth and growing *away* satisfies
    `i3199p2`'s printed adjacency -- *"you touch an adjacent container,
    pool, or other body of water"* -- and leaves seven of the eight
    neighbours dry.

    **Contiguous and four squares**, because that row freezes
    `1 + enhancement` *contiguous* squares and a scatter of singles would
    cap every freeze at one however good the wand is.

    Grown breadth-first over sorted neighbours, so the pool is the same
    four squares on every run: a set-iteration order here would freeze
    different squares on two sweeps of one row.
    """
    from combat_engine.engine.components import Position as _Seat
    from combat_engine.engine.grid import neighbours as _near

    def dry(sq: object) -> bool:
        return (world.grid.inside(sq)
                and world.grid.occupant(sq) is None
                and sq not in world.grid.blocking)

    seat = world.get(caster, _Seat)
    if seat is None:
        return
    beside = set(_near(seat.square))
    mouth = next((sq for sq in sorted(beside) if dry(sq)), None)
    if mouth is None:
        return
    pool = [mouth]
    seen = {mouth}
    queue = [mouth]
    while queue and len(pool) < 4:
        here = queue.pop(0)
        for nxt in sorted(_near(here)):
            if len(pool) >= 4:
                break
            if nxt in seen or nxt in beside or not dry(nxt):
                continue
            seen.add(nxt)
            pool.append(nxt)
            queue.append(nxt)
    for sq in pool:
        world.grid.liquid[sq] = "water"


def _wants_climb(declared) -> bool:  # noqa: ANN001
    """Does this row touch the climb model?"""
    if declared is None:
        return False
    src = _source_of(declared.body, getattr(declared, "ref", ""))
    return bool(_WANTS_CLIMB.search(src))


def _paint_a_wall(world) -> None:  # noqa: ANN001
    """Put a column of rough surface somewhere nobody is standing.

    `CLIMB_DC["rough"]` -- a brick wall, DC 20 -- because it is the printed
    table's hardest named surface and so the one a reduction is worth
    measuring against: a ladder is DC 0 and `c.climb_dc` floors at 0, so a
    row reducing one would be indistinguishable from a row doing nothing.

    Six squares, which is one more than `p10699`'s printed five, so the row
    picking fewer than it asked for is a finding rather than the board's
    fault.
    """
    from combat_engine.engine.components import Position
    from combat_engine.engine.grid import CLIMB_DC

    taken = {
        where.square
        for _, where in world.each(Position)
        if where.square is not None
    }
    # A column two squares clear of everybody, found rather than assumed:
    # the board's creatures move with the seed.
    for column in range(0, 40):
        patch = [(column, row) for row in range(6)]
        if any(
            abs(sq[0] - t[0]) <= 2 and abs(sq[1] - t[1]) <= 2
            for sq in patch
            for t in taken
        ):
            continue
        for sq in patch:
            world.grid.climb_dc[sq] = CLIMB_DC["rough"]
        return

#: A row whose **body** asks whether somebody is on the floor, for the cases
#: `_WANTED_CONDITIONS` cannot see: the restriction is in the code rather
#: than in the target line.
#:
#: **Matched on the read, never on the write.** `c.prone(` appears at 1,381
#: sites -- every row that *knocks* somebody down -- and posing a floored
#: enemy for those is collateral the other knobs are built to avoid. So this
#: looks for `is_(Condition.…`, which is exactly the 152 reader sites, plus
#: the printed phrases for a row that states the requirement without reading
#: it yet. The same care the dark knob needed, which had to look for
#: `light_level` rather than for the word.
_READS_FLOORED = re.compile(
    r"is_\(Condition\.(?:PRONE|IMMOBILIZED)"
    r"|\bprone or immobiliz|\bimmobilized or prone"
    r"|\balready prone\b|\bis prone\b|\bprone target\b"
    r"|\bimmobilized target\b"
)

#: A printed Requirement that wants the state *absent*. Posing it for one of
#: these refuses the row rather than arming it. See `_pose`.
_NEGATED = re.compile(r"\bmust not\b|\bno longer\b|\bwithout\b|\bis not\b", re.I)


#: A printed rest requirement, read off `requires_text` and nothing else.
#: 26 rows across every spec table carry one; two of them are powers.
_WANTS_REST = re.compile(r"taking (?:a|an) (?:short|extended) rest"
                         r"|during (?:a|an) (?:short|extended) rest", re.I)


def _pose_rest(world, caster: int, declared) -> None:  # noqa: ANN001
    """Open the between-fights window for a row that prints a rest.

    *"Requirement: You must be taking a short rest"* -- `p9307` and
    `p11540`. `World.resting` is the interval those read through
    `query.resting`, opened by `turns.short_rest` and closed by
    `Encounter.start`; a board has just started an encounter, so without
    this the Requirement is false and the row is never usable here.

    **Off `requires_text` alone, not the body**, which is the reasoning
    `_WANTS_TWO_HANDS` records a few lines down: a row that merely mentions
    a rest in a comment is not a row that needs one.

    **Set after `Encounter.start()`, which is where every pose runs** --
    see `_pose`'s own note. Start clears the flag, so the order is doing
    the work rather than being got away with.

    A fighting board where the party is also mid-rest is not a dealt
    situation, and this file already says that about the hand it composes:
    the board's job is to pose the printed Requirement so the row can be
    measured, not to be a position anybody could reach.
    """
    if declared is None:
        return
    asking = getattr(declared, "requires_text", "") or ""
    if not _WANTS_REST.search(asking):
        return
    # **A row can want the state ABSENT**, and posing it then turns a
    # measurable row into a refused one -- the `_WANTS` loop carries the
    # same guard and the note explaining what it cost there. No printed row
    # says "must not be resting" today; the guard is here because the loop
    # below proves the shape is real and the check is one line.
    if _NEGATED.search(asking):
        return
    world.resting = "short"


def _reaches_a_master(when: object) -> bool:
    """Does this trigger predicate ask about a master, owner or puppet?

    **Follows the helpers it calls, one level**, and the measurement is
    `9` against `14`: these predicates are two lines handing off to a
    module helper -- `_master_is_struck` calls `_master_of`,
    `_damaged_me_beside_puppet` calls `_puppet_of` -- and five of the
    fourteen keep the word only in the helper. `i567p1`, `m1742a5`,
    `m82a5`, `p13540` and `p16117` are those five.

    **Not "0 of the 14", which is what this said first.** `m4885a3`'s own
    predicate reads `owner` in its second line, so the shallow read finds
    it -- which is why removing the helper walk left the rule green and
    the plant said nothing. Corrected after the plant, not before.
    """
    if when is None:
        return False
    try:
        src = inspect.getsource(when)  # ty: ignore[invalid-argument-type]
    except (OSError, TypeError):
        return False
    import sys as _sys

    whole = src
    mod = _sys.modules.get(getattr(when, "__module__", "") or "")
    for name in re.findall(r"\b(_[a-z_]+)\(", src):
        helper = getattr(mod, name, None)
        if helper is None:
            continue
        try:
            whole += inspect.getsource(helper)
        except (OSError, TypeError):
            continue
    return bool(re.search(r"MASTER_OF|\bmaster\b|\bowner\b|\bpuppet\b", whole))


def _wants_a_hurt_master(ref: str) -> bool:
    """Is this row's printed trigger *somebody else* being hurt? `#1356`.

    The board's blows all land on the caster, so a row reading *"the
    master takes damage"* saw `ev.target == owner` false on every event
    the harness has ever produced -- `m4885a3` is the measured case and
    is one of `#1356`'s three.

    Gated on the event class as well, so this is 14 rows and not every
    row that mentions a master: a trait reading one standing has nothing
    to do with a blow landing on it.
    """
    declared = get(ref)
    trigger = getattr(declared, "on", None) if declared is not None else None
    event = getattr(trigger, "event", None)
    if getattr(event, "__name__", "") not in (
            "DamageRolled", "DamageApplied", "Hit"):
        return False
    return _reaches_a_master(getattr(trigger, "when", None))


#: Per row, how the borrowed class swings went: `(attempted, legal, crit)`.
#:
#: `#1266` is about one row's verdict moving on a die stream nobody touched
#: -- `f2470` triggers on a **critical** with a class attack power, and the
#: pass that swings one poses the critical only when the stream happens to
#: land a 20. Forcing the face was tried in `40dcbbcb` and reverted: it
#: cost 16 rows, because `LOADED = (None, 20, 1)` deliberately pins one
#: attempt per row to the face that MISSES.
#:
#: So the fragility stays and stops being invisible. Without these numbers
#: "the borrowed power never crit" and "no borrowed power was ever legal"
#: are the same silence, and only the first is luck.
_CLASS_SWINGS_SEEN: dict[str, tuple[int, int, int]] = {}


def _note_class_swing(ref: str, legal: bool, crit: bool) -> None:
    """Record one borrowed class swing against the row being provoked."""
    attempted, was_legal, was_crit = _CLASS_SWINGS_SEEN.get(ref, (0, 0, 0))
    _CLASS_SWINGS_SEEN[ref] = (
        attempted + 1, was_legal + int(legal), was_crit + int(crit),
    )


def _class_swing_outcome(world, attacker: int, swung: str,  # noqa: ANN001
                         mark: int) -> tuple[bool, bool]:
    """Did that borrowed swing happen at all, and did it crit?

    Read off the log from `mark`, which is the length taken immediately
    before the swing -- so this is that blow's own slice and not the
    board's history. `AttackRolled` is the legality half: `dsl.use` refuses
    a power the creature cannot pay for or cannot reach with, and a refusal
    emits no roll. `critical` on the roll is the other half.

    Both keyed on the attacker **and** the power, because the swing can
    provoke an opportunity attack from somebody else and that blow's
    critical is not this one's.
    """
    legal = crit = False
    for e in world.bus.log[mark:]:
        if e.kind not in ("AttackRolled", "Hit"):
            continue
        if getattr(e, "attacker", -1) != attacker:
            continue
        if str(getattr(e, "power", "") or "").split(" ")[0] != swung:
            continue
        legal = True
        if getattr(e, "critical", False):
            crit = True
    return legal, crit


def _reseat_rider(world, mount: int) -> None:  # noqa: ANN001
    """Put this creature's rider back in its square. `#1356`.

    `movement.step` already shares a square between a mount and its rider
    -- it lifts the passenger into `to` when the mount arrives, and says
    why it does not re-index: *"a rider is a sharer like a flyer
    overhead"*. This is the same two-step, for the case no move triggers:
    the board's own shift pass moves the pair independently and nothing
    puts them back together.

    Idempotent, and silent when the creature has no rider, so a pass can
    call it without asking first.
    """
    from combat_engine.engine.components import Position as _Position
    from combat_engine.engine.types import Relation as _Rel

    saddle = world.get(mount, _Position)
    if saddle is None:
        return
    # Shifted off on its own feet, it had really got off. #2598.
    if (gone := getattr(world, "seated", {}).get(mount)) is not None:
        world.relations.set(_Rel.RIDDEN_BY, mount, gone)
    for rider in sorted(world.relations.targets(_Rel.RIDDEN_BY, mount)):
        seat = world.get(rider, _Position)
        if seat is None or seat.square == saddle.square:
            continue
        world.grid.lift(rider)
        seat.square = saddle.square


def _wanted_chassis(ref: str) -> tuple[str, ...]:
    """The chassis this row should be measured against, one board each.

    `#1638`. Empty for all but **92** rows, which is the whole of why this
    axis is affordable. Three conditions, and dropping any one of them
    widens it by an order of magnitude:

    * the row's class declares **more than one** chassis -- 12 classes do;
    * its **ref names none**, so `_chassis_of_ref` has no answer and the
      board gives it the union (2,192 rows);
    * its **own source reaches a `cf:` ref or a feature reader**, so the
      union can actually change what it does (92 rows).

    The third is the restriction Camille approved rather than paying one
    board per chassis for all 2,192: *"your pick is good"*, `#1638`.

    **And it reads the row's CODE.** Measured at 156 extra boards (0.65%)
    when written; a batch replacing printed names with their refs took it
    to **501 (2.10%)** and red the rule that asserts under 2%, because
    every such rewrite puts a `cf:` match into a docstring. Stripping
    docstrings takes it to **297 (1.24%)** and drops 204 boards that
    could not have changed a verdict -- a docstring cannot reach a
    feature. Do not quote 156 either: it moves with the corpus.

    A row whose ref **does** name a chassis is already narrowed inside
    `_board` and gets nothing here -- it has one correct answer, not
    several.
    """
    declared = get(ref)
    if declared is None or _chassis_of_ref(ref):
        return ()
    # **The row's CODE, not its prose**, and the distinction is the third
    # condition's own wording: *"its own source reaches a `cf:` ref ... so
    # the union can actually change what it does"*. A docstring cannot
    # change what a row does.
    #
    # Measured the day a batch of printed names was replaced by their
    # refs -- which is correct work, and every such rewrite put a `cf:`
    # match into a row's prose:
    #
    #     reached       289 rows, 501 extra boards, 2.10% of the corpus
    #     prose-only    118 rows, 204 extra boards
    #     after this    297 extra boards, 1.24%
    #
    # `drivers.a_row_naming_no_chassis_gets_one_board_each` asserts the
    # axis costs under 2% and went red on exactly that batch. The
    # threshold was right and the reader was reading the wrong half of
    # the file -- so this is a tightening, not a threshold move: 204 of
    # the boards it drops could not have changed a verdict.
    #
    # `_wanted_weapon` strips docstrings before its own ref search and
    # records the same reason three times. #1638.
    src = _without_docstrings(
        _source_of(getattr(declared, "body", None), ref))
    if not (re.search(r"cf:[a-z]", src) or "c.feature(" in src
            or "c.chassis" in src):
        return ()
    from combat_engine import chargen

    def several(cls: str) -> tuple[str, ...]:
        try:
            every = sorted(chargen.declared_chassis(cls))
        except Exception:
            return ()
        return tuple(every) if len(every) > 1 else ()

    out: list[str] = list(several(getattr(declared, "cls", "") or ""))
    # **The class the SOURCE names, not only the row's own.** A feat
    # carries `cls=""` -- that is the convention, not an omission -- so
    # keying on the header alone missed `f3583`, which is the worked case
    # on `#1638`: it borrows one of six 7th-level fighter features and
    # reports SILENT because the board's fighter already holds all six, so
    # `c.borrow_row`'s `among=` filter leaves an empty pool. 92 rows by
    # the header, **252** counting the class a `cf:` ref in the body names.
    for named in sorted(set(re.findall(r"cf:([a-z]+)-", src))):
        out += [c for c in several(named) if c not in out]
    return tuple(out)


def _prices_of(ref: str) -> tuple[str, ...]:
    """Every ref this row names as a price. `#1636`.

    `c.expend_row("p12668")` is the printed *"instead of gaining the
    power's normal benefit"* and the False it returns is the Requirement,
    so a row that cannot pay refuses and reports SILENT.

    **The row's own source only, deliberately.** A one-hop read through
    `_called_helpers` was written here first, by analogy with the weapon
    knob -- and a plant that deleted it changed nothing, because all 30
    prices in the tree are written in the paying row's own body. Dead
    generality that no plant can red is worse than none: it reads as a
    checked capability. If a price ever moves into a helper, the hop comes
    back WITH a row that exercises it.
    """
    declared = get(ref)
    if declared is None:
        return ()
    text = _source_of(getattr(declared, "body", None), ref)
    return tuple(dict.fromkeys(re.findall(r'expend_row\(\s*"([^"]+)"', text)))


def _refund_a_price(world, caster: int, ref: str) -> None:  # noqa: ANN001
    """Give back a use the harness spends on this row's behalf. `#1636`.

    See the call site in `board` for why this is keyed on `PowerResolved`
    rather than on `UseSpent` -- the row's own payment goes through
    `c.expend_row`, which emits `UseSpent`, so nothing here can undo it --
    and why it is not `PowerUsed`, which `dsl.use` announces ~30 lines
    above the spend it would be undoing.

    Gated on the row naming a price, so it costs the other 23,867 rows
    nothing, and scoped to the refs that row names -- a blanket refund
    would hand every creature on the board an unlimited encounter budget
    and make a dozen *"once per encounter"* verdicts meaningless.
    """
    from combat_engine.engine.components import Powers as _Powers
    from combat_engine.engine.events import PowerResolved as _Resolved
    from combat_engine.engine.events import Window as _Window

    prices = _prices_of(ref)
    if not prices:
        return
    wanted = frozenset(prices)

    def give_back(ev: object) -> None:
        if getattr(ev, "power", "") not in wanted:
            return
        powers = world.get(getattr(ev, "actor", -1), _Powers)
        if powers is not None:
            powers.restore(getattr(ev, "power", ""))

    world.bus.on(_Resolved, give_back, late=True)

    # **And once more on the row's OWN trigger, in the BEFORE window**,
    # which is the only arrangement early enough for a triggered row.
    # `f3606` answers `Dropped`, and that fires *inside* the killing
    # attack -- so `note_use` has already run and `PowerResolved` has not,
    # and a refund keyed on either end of the use misses the window
    # entirely. Measured: `times` 1 at the `expend_row` call and 0 again
    # after the swing finished, with the refund working and useless.
    #
    # Scoped to the caster, because the payer is `c.me` unless a row says
    # otherwise, and to the refs that row names.
    declared = get(ref)
    triggers = getattr(declared, "triggers", ()) if declared is not None else ()
    for trigger in triggers:
        event = getattr(trigger, "event", None)
        if event is None:
            continue

        def before(_ev: object) -> None:
            powers = world.get(caster, _Powers)
            if powers is None:
                return
            for price in wanted:
                powers.restore(price)

        world.bus.on(event, before, window=_Window.BEFORE)


def _can_stamp_a_weapon(world, who: int, swing: str) -> bool:  # noqa: ANN001
    """Will a basic attack by `who` stamp `Dropped.weapon`? `#1204`.

    Two conditions, and the first is the one that made the weapon-drop
    pass worthless for a year. `Cast._swung_weapon` returns `""` unless
    the swinging row carries `Keyword.WEAPON` -- correctly, because an
    implement power held by somebody with a sword in the other hand must
    not claim the sword. A **monster's** basic is one of its own
    abilities, so `m6518a0` is keyworded `NECROTIC` and a kill through it
    stamps nothing however many weapons the creature is holding.

    The second is the obvious one: something has to be in hand.

    Asked of a named swing rather than derived here, because `Powers.basic`
    is what the pass will actually use and a second derivation could
    disagree with it.
    """
    from combat_engine.engine.components import Gear
    from combat_engine.engine.dsl import Keyword

    p = get(swing)
    if p is None or Keyword.WEAPON not in (p.keywords or ()):
        return False
    gear = world.get(who, Gear)
    return bool(gear and gear.held)


def _wants_a_weapon_drop(ref: str) -> bool:
    """Does this row ask **which weapon** dropped a creature? `#1204`.

    `events.Dropped` carries a `weapon`, set off `AttackResult.weapon` and
    so populated only by a weapon attack. Every kill in the `Dropped`
    family of passes is a bare `world.damage(...)`, which stamps none.

    Gated on the trigger **and** the source: the trigger says this row is
    about a creature going down, and the source says it narrows on the
    weapon. Either alone is far too wide -- hundreds of rows trigger on
    `Dropped` and the word `weapon` is everywhere.
    """
    declared = get(ref)
    trigger = getattr(declared, "on", None) if declared is not None else None
    event = getattr(trigger, "event", None)
    if getattr(event, "__name__", "") not in ("Dropped", "Died"):
        return False
    text = _source_of(getattr(declared, "body", None), ref)
    text += _source_of(getattr(trigger, "predicate", None))
    return bool(re.search(r"\.weapon\b", text))


def _chassis_of_ref(ref: str) -> str:
    """The chassis a `cf:` ref names, or `""`. `#1263`.

    `cf:paladin-cavalier-f13` names `cavalier`. Matched against
    `chargen.declared_chassis` **longest first**, because one chassis name
    can prefix another and a short match would claim the wrong rows.

    Only a `cf:` ref carries one. A power, a feat or an item of a
    multi-chassis class names none, and this answers `""` for those
    rather than guessing -- which is what leaves them with the union the
    board has always given them.
    """
    got = re.match(r"^cf:([a-z]+)-(.+)$", ref or "")
    if not got:
        return ""
    from combat_engine import chargen

    cls, rest = got.group(1), got.group(2)
    if cls not in chargen.CLASSES:
        return ""
    for name in sorted((c for c in chargen.declared_chassis(cls) if c),
                       key=len, reverse=True):
        if rest.startswith(f"{name}-"):
            return name
    return ""


def _other_chassis(ref: str, cls: str, mine: str) -> bool:
    """Does `ref` belong to a chassis of `cls` that is NOT `mine`?

    The question the hand composition asks, and it is deliberately not
    "does it belong to `mine`": a class's **chassis-less** rows --
    `cf:paladin-f0`, `cf:paladin-f1` -- are true of every paladin and must
    stay in the hand whichever chassis is under test. Asking the positive
    question would have dropped all three.
    """
    found = _chassis_of_ref(ref)
    return bool(found) and found != mine and ref.startswith(f"cf:{cls}-")


def _category_asked(declared) -> str:  # noqa: ANN001
    """A `comp:N` the row's **body** asks about, or `""`. `#1343`.

    The board fields a companion with no category at all, so
    `c.beast(category=K)` answers `None` for every one of the eight on
    every seed -- measured over fourteen. `_pose_beast` above stamps the
    category a printed **Requirement** names, and three of these rows name
    theirs in a *clause* instead: *"if the target is a bear or a boar"*.
    So the rider arm was unreachable on every board while the no-rider arm
    was the only one ever measured.

    **Resolved through the module's own constants, not matched in the
    source.** A regex over the body finds **0** rows: all five write
    `c.beast(category=_BEAR)` or loop `for kind in (_BOAR, _LIZARD)`, so
    the literal is in a module-level name and never in the function. The
    globals of the body's own module are where those live, and that is
    also what keeps this narrow -- a name another file happens to share
    cannot be read from here.

    The lowest category, so two rows naming overlapping sets get a stable
    answer and a fixture of either does not wobble.

    Five rows ask, and only `f824` is silent today: the other four fire on
    their no-rider arm, so `audit` cannot see this change and
    `drivers.beast_category` is the evidence. A pose whose only proof is a
    verdict that was already green is worth saying out loud.
    """
    import re as _re

    body = getattr(declared, "body", None)
    if body is None:
        return ""
    try:
        source = inspect.getsource(body)
    except (OSError, TypeError):
        return ""
    if "category" not in source:
        return ""
    held = getattr(body, "__globals__", {}) or {}
    named = sorted(
        value for name, value in held.items()
        if isinstance(value, str) and _WANTS_BEAST.fullmatch(value)
        and _re.search(rf"\b{_re.escape(name)}\b", source)
    )
    return named[0] if named else ""


def _pose_beast(world, caster: int, declared) -> None:  # noqa: ANN001
    """Give the caster's companion the category its Requirement names.

    Ten rows print "you must have a `comp:N` beast companion" and the
    board fields one whose `ref` is the empty string -- a beast of no
    category, which `#1343` is about. `Companion.ref` is what the gate
    reads, so the category is a single field the recipe never filled.

    **Stamped on the companion the board already fielded, not a spawned
    one.** A second companion would be a second body on the grid, and
    `c.companion()` answers with one because one is the printed rule --
    so spawning would make every other reader ambiguous.

    `kind` is moved to `"beast"` only when the Requirement says beast:
    the board's companion is a `"spirit"`, which is the shaman's word,
    and a row asking for a spirit must keep finding one.
    """
    from combat_engine.engine.components import Companion

    req = getattr(declared, "requires_text", "") or ""
    found = _WANTS_BEAST.search(req)
    want = found.group(1) if found else _category_asked(declared)
    if not want:
        return
    for who in list(world.having(Companion)):
        mine = world.get(who, Companion)
        if mine is None or mine.owner != caster:
            continue
        mine.ref = want
        if "beast" in req.lower():
            mine.kind = "beast"
        # **Standing the beast beside an enemy was tried and removed.**
        # `p13705` reads "while your beast is adjacent to the triggering
        # enemy" and stayed SILENT with the pose in place, because the
        # foe its trigger names is not the one a pose can pick in
        # advance. Measured both ways: 6 of 9 firing and the same two
        # silent, identical. A pose that buys nothing is cost.
        return


#: **Who the harness says laid a staged state, and it must not be the row
#: under test.** `_pose_state` built its `Cast` with
#: `getattr(declared, "ref", "")`, so the daze it lays to satisfy *"an
#: effect dazes you"* came out carrying `Effect.by == ref` -- and the
#: verdict's own attribution test, `{i for i, e in live if e.by == ref}`,
#: then read the harness's staging as the row's own work. Five of the six
#: rows `#1637` names were credited `ConditionApplied` that way, every one
#: with its body run **0 times**.
#:
#: The failure is exactly the one `audit.py` keeps re-learning in the other
#: direction: an attribution test is only as good as the thing being
#: attributed, and here the harness was *forging the signature*. `by` is
#: the exact test (#580) and it was asking the right question of a lie.
#:
#: `audit:` prefixed, like `audit:setup`, `audit:pose`, `audit:lamp` and
#: `audit:provoke`, so no attribution test anywhere can mistake it for a
#: declared row -- those four conventions existed and this one path did
#: not use them. #1637.
_POSED_BY = "audit:pose"


def _pose_state(world, caster: int, declared) -> None:  # noqa: ANN001
    """Put the board into a STATE a printed Requirement asks for.

    The sibling of `_pose_conditions`, which reads `Target.conditions` and
    lays them on an enemy. Three printed Requirements are outside what that
    can reach, and six rows sat in `never_refs` for it:

    * **"a bloodied enemy"** -- a hit-point reading, not a `Condition`, so
      there is nothing in `Target.conditions` to find. Posed by taking an
      enemy to half rather than by laying a state, because that is what
      being bloodied *is* and what every reader of it asks.
    * **"a dying ally"** -- on the caster's own side, where
      `_pose_conditions` deliberately works from the enemies.
    * **"you must be marked"** -- about the **caster**, not a target.

    Gated on the row being refused first, so a board that already satisfies
    the Requirement is left exactly as it was. Nothing here spawns: every
    creature touched is one the recipe already fielded, which is the lesson
    the grab knob paid 11 rows for.
    """
    from combat_engine.engine import Health
    from combat_engine.engine.cast import Cast as _Cast
    from combat_engine.engine.dsl import usable as _usable
    from combat_engine.engine.query import allies as _allies
    from combat_engine.engine.query import enemies as _enemies
    from combat_engine.engine.types import Condition as _Cond

    # **The Requirement AND the printed Trigger.** The first four states
    # here are Requirements; `condition_me` is a *trigger* sentence --
    # "you are surprised", "an effect dazes, dominates, or stuns you" --
    # and reading `requires_text` alone made that pose fire for nothing,
    # measured at 0 of 7.
    req = " ".join(
        x for x in (
            getattr(declared, "requires_text", "") or "",
            getattr(declared, "trigger", "") or "",
            # "Target: One bloodied creature", which the header holds as a flag.
            "bloodied creature" if declared.target.bloodied and declared.target.side == "enemy"
            else "",
        ) if x
    )
    if not req:
        return
    for what, pattern in _WANTS_STATE:
        if not pattern.search(req):
            continue
        # **The "already satisfied" gate is for a REQUIREMENT, not for a
        # trigger.** A triggered row reports usable whenever its other
        # gates pass -- its Trigger is answered by an event, not by
        # `usable` -- so skipping on it skipped `condition_me` every
        # time, measured at 0 of 7.
        if what != "condition_me" and _usable(
            world, caster, declared, board=True
        )[0]:
            continue
        if what == "bloodied_foe":
            for foe in _enemies(world, caster):
                hp = world.get(foe, Health)
                if hp is None or hp.hp <= 0:
                    continue
                # Half, less one: "bloodied" is at or below half, and
                # landing exactly on the boundary leaves the reading to
                # whichever comparison the reader happens to use.
                hp.hp = max(1, hp.max_hp // 2 - 1)
                break
        elif what == "dying_ally":
            for mate in _allies(world, caster):
                hp = world.get(mate, Health)
                if hp is None or mate == caster:
                    continue
                hp.hp = 0
                _Cast(world, caster, _POSED_BY).condition(
                    _Cond.DYING, on=mate, until=When.ENCOUNTER
                )
                break
        elif what == "condition_me":
            # Every state the sentence names, in one hold -- a creature is
            # in a set of conditions and one `c.condition` call is what a
            # card lays, which is `_pose_conditions`' own reasoning.
            # **Verb forms as well as adjectives.** `p8244`'s Trigger is
            # "an effect DAZES, DOMINATES, or STUNS you", so a table of
            # past participles alone found nothing in it and the row
            # stayed unusable while the other six moved.
            words = {
                "dazes": _Cond.DAZED, "stuns": _Cond.STUNNED,
                "dominates": _Cond.DOMINATED, "weakens": _Cond.WEAKENED,
                "immobilizes": _Cond.IMMOBILIZED, "slows": _Cond.SLOWED,
                "blinds": _Cond.BLINDED, "restrains": _Cond.RESTRAINED,
                "dazed": _Cond.DAZED, "stunned": _Cond.STUNNED,
                "weakened": _Cond.WEAKENED, "surprised": _Cond.SURPRISED,
                "grabbed": _Cond.GRABBED, "restrained": _Cond.RESTRAINED,
                "immobilized": _Cond.IMMOBILIZED, "slowed": _Cond.SLOWED,
                "dominated": _Cond.DOMINATED, "blinded": _Cond.BLINDED,
                "prone": _Cond.PRONE,
            }
            named = [c for w, c in words.items() if w in req.lower()]
            if named:
                _Cast(world, caster, _POSED_BY).condition(
                    *named, on=caster, until=When.ENCOUNTER
                )
        elif what == "concealed_me":
            _Cast(world, caster, _POSED_BY).conceal(
                until=When.ENCOUNTER
            )
        elif what == "marked_me":
            foes = _enemies(world, caster)
            if foes:
                # Marked **by an enemy**, which is the only direction the
                # printed sentence can mean: a creature does not mark
                # itself, and `c.mark` is relational.
                _Cast(world, foes[0], _POSED_BY).mark(
                    on=caster, until=When.ENCOUNTER
                )


def _pose_conditions(world, caster: int, declared, src: str) -> None:  # noqa: ANN001
    """Put one enemy into whatever state the row needs somebody to be in.

    **Read off the declaration, not matched out of the source.**
    `dsl.Target.conditions` is a frozenset the header carries and
    `dsl._restricted_to` filters the target pool on it -- *"any of them, not
    all of them"*, its own docstring says -- so there is nothing to guess
    and nothing to keep in step with a rewrite.

    **71 rows declare one and no board poses any of them.** 20 entries in
    `KNOWN_SILENT` are that sentence written out by hand -- "targets a prone
    creature; nothing here is prone", "needs an immobilized enemy within 5",
    "its Requirement is an immobilized, stunned or unconscious target" --
    and they span nine different conditions, which is why the first draft of
    this, a regex for two of them, reached only 4 of the 20.

    `Condition.DEAD` is left out. `_restricted_to` special-cases it already
    (#399), and killing a board creature to prove a coup de grace changes
    the fight rather than the target.

    The body-read half is narrower and needs `_READS_FLOORED`, because a
    restriction written in code has no field to read. `_NEGATED` applies to
    that half only: `Target.conditions` is always "must have one of these"
    -- `Target.without` inverts `relation`, not this -- so a declared
    condition cannot be a prohibition, while a printed Requirement can.

    One `c.condition` call rather than one per state: the conditions are a
    set the creature is in, and a single hold is what a card lays.
    """
    from combat_engine.engine.cast import Cast as _Cast
    from combat_engine.engine.query import enemies as _enemies
    from combat_engine.engine.types import Condition as _Cond

    aim = getattr(declared, "target", None)
    # **Annotated, because `getattr(..., ())` makes this `set[Never]`.**
    # The `|=` below then reads as unsupported between `set[Never]`
    # and `set[Condition]` -- which is the checker being right about
    # the inference rather than about the code. #1277.
    printed = getattr(aim, "conditions", ()) or ()
    wanted: set[_Cond] = {c for c in printed if c is not _Cond.DEAD}
    if _READS_FLOORED.search(src) and not _NEGATED.search(
        getattr(declared, "requires_text", "") or ""
    ):
        wanted |= {_Cond.PRONE, _Cond.IMMOBILIZED}
    if not wanted:
        return
    # **An enemy already on the board, not a spawned dummy.** The recipe
    # fields four or five in reach, so posing one of them cannot collide
    # with a placement -- which is what cost the grab knob 11 rows when its
    # dummy landed on the chargen ally's square. Read from the **caster's**
    # side, so it is the character's foe for a feat and the party for a
    # monster ability, which is the direction every one of these reads.
    #
    # Laid through `c.condition` rather than onto the component: the state is
    # written the way a card writes it, and a creature the recipe spawned may
    # lack `Conditions` entirely, in which case a direct write is a silent
    # no-op.
    #
    # `When.ENCOUNTER`, not `EONT`: `_pose` runs after `Encounter.start()`,
    # and a duration that can lapse on somebody's turn is a pose that is
    # sometimes not posed.
    floored = next(iter(sorted(_enemies(world, caster))), None)
    if floored is None:
        return
    _Cast(world=world, me=caster, ref="audit:pose").condition(
        *sorted(wanted, key=lambda c: c.value),
        on=floored, until=When.ENCOUNTER,
    )


#: A row whose **body** asks whether somebody is cursed.
#:
#: **Matched on the read, never on the write**, which is the discipline
#: `_READS_FLOORED` above had to learn: `c.curse(` is the writer and belongs
#: to every warlock row that *lays* one, where `c.cursed(` is the question
#: and is exactly the 46 read sites across 28 files. Posing a curse for the
#: writers would hand them a state their own clause is supposed to create.
_READS_CURSED = re.compile(r"c\.cursed\(")


def _pose_cursed(world, caster: int, declared, src: str) -> None:  # noqa: ANN001
    """Curse the caster's enemies when the row asks whether they are cursed.

    **Relational, so the direction is the whole of it.** `c.cursed` reads
    `Relation.CURSED_BY` between *this* caster and the creature -- two
    warlocks in a party curse separately and neither reads the other's -- so
    a curse laid by anybody else answers False and the pose would do nothing
    while looking like it had. It is laid from the caster's side for the same
    reason `_pose_conditions` reads the enemy list from there.

    Found by `i2339p1`, which fired on 4 of 8 attempts and did nothing every
    time: it is gated on "you hit a **cursed** target", every other gate
    passed, and nothing on any board had ever been cursed. 46 read sites were
    in the same position.

    `When.ENCOUNTER` rather than a shorter hold, and all the enemies rather
    than one: a curse is the warlock's standing mark on whatever it is
    fighting, and a row that reads it on its own target cannot be made to
    agree with a pose that picked a different creature.
    """
    from combat_engine.engine.cast import Cast as _Cast
    from combat_engine.engine.query import enemies as _enemies

    if not _READS_CURSED.search(src):
        return
    hex_ = _Cast(world=world, me=caster, ref="audit:pose")
    for foe in sorted(_enemies(world, caster)):
        hex_.curse(on=foe, until=When.ENCOUNTER)


def _pose_kinds(world, declared, foe_team) -> None:  # noqa: ANN001
    """Put a creature of the kind the row's Target names on the board.

    **Read off the declaration, never off a text pattern**, and that is the
    whole of why this is safe where `_WANTS` needed care. `#437`'s standing
    caution is that posing from a pattern *"fired for 428 rows to help 50
    and raised twice, because a text pattern cannot tell 'needs this state'
    from 'creates this state'"*. A `Target`'s `kinds` is not a guess about
    what a row needs: it is the filter the row's own target line declares,
    so a creature of that kind is exactly what makes the row posable and
    cannot be the other reading.

    That also bounds the cost, which was the open question on `#437`.
    Measured over all 23,068 declared rows:

        rows whose Target names a creature kind      16
        distinct kinds                                9
        kind occurrences                             18
        (humanoid 4, beast 3, kobold 2, undead 2, spider 2, plant 2,
         drow 1, orc 1, construct 1)

    **16 rows, not 18**, and the difference is the trap: 18 is the sum of
    per-kind occurrences and two rows name two kinds each, so counting the
    histogram instead of the rows overstates the population. Counted off
    `REGISTRY` by distinct ref.

    So sixteen rows gain a spawn and 23,052 are untouched -- there is no
    new retry axis and no measurable cost, because this rides the `posed`
    arm `_attempts` already pays for. The grab knob's 428-to-help-50 ratio
    does not arise.

    `#286` and `#437` both settled the mechanism: Camille, *"add variable
    creature type tags to the crash test dummy and use that"*, and then
    *"Do both? The dummy should be extensible to handle what is needed."*
    `dummy.spawn` has taken `types=` since the grab work and nothing wired
    it.

    **(6, 9), which is free of every other placement on this board.**
    `board` spawns the chargen ally at (5, 8) and `_pose`'s grab dummy
    takes (6, 7) -- the grab knob's own comment records 11 rows staying
    quiet because it first reused an occupied square and `grid.place`
    refused it silently.
    """
    target = getattr(declared, "target", None)
    kinds = tuple(getattr(target, "kinds", ()) or ())
    # **And the kinds the BODY names, which the declaration does not.**
    # `#1411`'s last sub-fault: a row with a plain `ONE_CREATURE` header
    # that asks `c.is_kind("undead")` inside its body never got aimed at
    # an undead, because this pose read only the target line.
    #
    # Measured: **207** rows gate on `c.is_kind("...")` in the body, every
    # one of them with an empty `Target.kinds`, and 18 of the 207 are on
    # `silent_refs` with 2 more on `never_refs`.
    #
    # **This is a text pattern and `#437`'s caution applies**, so the
    # argument for it being safe has to be made rather than assumed:
    #
    # * the needle is a **call to a reader**, not a word in prose.
    #   `c.is_kind(x)` cannot create a kind -- it is a question -- so the
    #   "needs this state" / "creates this state" ambiguity that cost the
    #   grab knob 428 rows to help 50 cannot arise here. The grab pose
    #   matched the word *grab*, which a row can both need and make;
    # * it **spawns beside** rather than changing anybody, exactly as the
    #   declared arm already does, so no existing creature's kind moves;
    # * and it rides the `posed` arm `_attempts` already pays for, so
    #   there is no new retry axis.
    #
    # The literal only -- `c.is_kind(word)` with a variable is skipped,
    # because the value is not readable here and guessing one would spawn
    # a creature of a kind no row asked about.
    kinds = kinds or _kinds_in_body(declared)
    if not kinds:
        return
    dummy.spawn(
        world, level=max(1, getattr(declared, "level", 1)),
        square=(6, 9), team=foe_team, types=kinds,
    )


_IS_KIND = re.compile(r'c\.is_kind\(\s*"([^"]+)"')
#: Placeholders a docstring writes where a row's card names a word -- so a
#: note *explaining* that a gate reads a kind does not spawn one. The
#: angle brackets are the tree's own convention for an elided word.
_KIND_PLACEHOLDERS = frozenset({"<word>", "<a race word>"})


def _kinds_in_body(declared: object) -> tuple[str, ...]:
    """Creature kinds this row's body asks about, by literal.

    Docstrings are **not** stripped, deliberately and unlike
    `_wants_an_element`: the needle is `c.is_kind("x")`, a call, and a
    docstring quoting one is quoting a call that the body makes a line
    later -- there is no row in the tree whose docstring names a kind its
    body does not. What a docstring *does* produce is a **placeholder**
    like `"<word>"`, and those are named in `_KIND_PLACEHOLDERS` rather
    than guessed at.
    """
    src = _source_of(getattr(declared, "body", None),
                     getattr(declared, "ref", ""))
    if not src:
        return ()
    found = {k for k in _IS_KIND.findall(src)
             if k not in _KIND_PLACEHOLDERS}
    return tuple(sorted(found))


def _read_text(path: str) -> str:
    """A tracked file's source, for a rule that asks about an argument."""
    import pathlib

    return pathlib.Path(path).read_text()


def _content_source() -> str:
    """Every content module's source, concatenated.

    For a rule asking about an **argument** that appears in several
    files. Cheap enough to do per call -- 677 modules read once is
    milliseconds against a rule's 2s -- and not cached, so a plant in any
    one of them is seen.
    """
    import pathlib

    root = pathlib.Path(__file__).resolve().parent.parent
    here = root / "src" / "combat_engine" / "content"
    return "\n".join(f.read_text() for f in sorted(here.rglob("*.py")))


def _weapon_rows() -> dict:
    """The `weapon` table by ref, for a rule checking a ref resolves."""
    from combat_engine.db import game

    return {r["ref"]: dict(r) for r in game().execute(
        "SELECT ref, slug, grp, hands, secondary_of FROM weapon")}


def _pose(world, caster: int, declared, foe_team) -> None:  # noqa: ANN001
    """Put a configured dummy on the board when the row asks for one.

    **Per row, never on the shared recipe**, and that is the whole design.
    `KNOWN_SILENT` records what widening the common board costs: a casual one
    *"took every other monster's legal shift with it"*. A dummy spawned for
    the row being audited cannot have that side effect, because this board is
    built fresh per `(ref, seed)` and nothing else sees it.
    """
    from combat_engine.engine import Health
    from combat_engine.engine.types import Light

    if declared is None:
        return
    src = _source_of(declared.body, getattr(declared, 'ref', ''))
    asking = f"{src} {getattr(declared, 'requires_text', '') or ''} " \
             f"{getattr(declared, 'target', '')}"
    _pose_conditions(world, caster, declared, src)
    _pose_kinds(world, declared, foe_team)
    # **Both hands on the haft, for a row whose Requirement asks.** Read
    # off `requires_text` alone and not off the body: the source of a row
    # that merely *mentions* two-handed weapons in a comment is not a row
    # that needs one, and `asking` folds the body in.
    if _WANTS_TWO_HANDS.search(getattr(declared, "requires_text", "") or ""):
        from combat_engine.engine.dsl import usable as _usable

        if not _usable(world, caster, declared, board=True)[0]:
            _put_in_hand(world, caster, _TWO_HANDED_REACH)
    _stand_alone(world, caster, declared)
    _pose_own_history(world, caster, declared)
    _pose_flanking(world, caster, declared)
    _pose_rage(world, caster, declared)
    _pose_state(world, caster, declared)
    _pose_beast(world, caster, declared)
    _pose_blocking(world, caster, declared)
    _pose_a_second_wearer(world, caster, declared)
    # **A trap on the floor is a pose, and it used to be a provocation.**
    # `#1402`: its one call site was inside `_provoke`, which a row that
    # already fires never reaches. Gated by `_wants_a_trap` as before, so
    # it reaches the same 84 rows and no others.
    _pose_a_trap(world, caster, getattr(declared, "ref", "") or "")
    _pose_rest(world, caster, declared)
    for what, pattern in _WANTS:
        if not pattern.search(asking):
            continue
        # **A row can want the state to be absent**, and posing it then
        # refuses the row outright. `m5124a4`'s Requirement is "must *not*
        # have a creature grabbed", so the derived pose turned a silent row
        # into a refused one -- the same shape as the casual board widening
        # `KNOWN_SILENT` records, inside a per-row pose that was supposed to
        # be immune to it. The negation is in the printed Requirement, which
        # is the one place it is stated plainly.
        if _NEGATED.search(getattr(declared, "requires_text", "") or ""):
            continue
        if what == "grab":
            # Adjacent, and **held by the caster** -- which is the direction
            # the excuses want: they read "a creature *it* has grabbed", so
            # the row's own creature must be the grabber.
            # **(6, 7), and the square matters.** The first version used
            # (5, 8) for a monster row, which is where `board` already
            # spawns the chargen ally -- so `grid.place` refused the dummy
            # and 11 of the 13 rows that stayed quiet went on reporting
            # "nothing here is grabbed" while something was. Adjacent to
            # the caster at (6, 8) and free of every other placement here.
            held = dummy.spawn(
                world, level=max(1, getattr(declared, "level", 1)),
                square=(6, 7), team=foe_team, grabbed_by=caster,
            )
            world.need(held, Health).hp -= 5
        if what == "dark":
            # **Painted into the terrain, not laid as a zone.** A zone is an
            # effect with an owner and a duration, so it would show up in
            # the row's own credit and in everybody else's reckoning of what
            # is on the board. `Grid.light` is the map, which is what a
            # board *being* dark means, and `light_level` reads it first.
            #
            # A patch rather than the whole board: a row that must land in
            # darkness has to be able to tell the dark squares from the lit
            # ones, and a uniformly dark board proves nothing about the
            # filter -- the same reason `drivers.phasing` records for its
            # own destination sets.
            #
            # Three squares out **from wherever the caster actually
            # stands**, so it is inside every printed range in the family (5
            # and up) and outside the caster's own square. The first version
            # hardcoded `(6, 8)`, which is where `board` puts a *monster*:
            # `f3066b` started firing and `p14216` stayed silent, because a
            # character is fielded somewhere else and the patch was out of
            # its six squares.
            from combat_engine.engine.components import Position as _Pos

            here = world.get(caster, _Pos)
            if here is None:
                continue
            cx, cy = here.square
            for dx in (3, 4):
                for dy in (0, 1):
                    world.grid.light[(cx + dx, cy + dy)] = Light.DARK
            # **And somebody carrying a light, well away from the patch.**
            # A row that *reads* the light wants a dark square; a row that
            # puts lights **out** wants one burning, and `i1014p1`
            # -- "all active light sources within 10 squares are
            # suppressed" -- fired 48 times on a board where nothing was
            # lit. Laid as an effect rather than as a bare `Mods` entry,
            # because that is what a carried light is and what a row
            # looking for one will find: `c.light` is the writer and the
            # pose uses it rather than keeping its own copy.
            #
            # On the far side of the caster from the dark squares, so the
            # two knobs do not cancel: a light within 2 of the patch would
            # brighten it again.
            from combat_engine.engine.cast import Cast as _Cast
            from combat_engine.engine.query import creatures as _creatures

            lit = next(
                (
                    o for o in sorted(_creatures(world))
                    if o != caster
                    and (pos := world.get(o, _Pos)) is not None
                    and pos.square[0] < cx
                ),
                None,
            )
            if lit is not None:
                _Cast(world=world, me=lit, ref="audit:pose").light(2, on=lit)

    # **Last, because the loop above spawns creatures.** A dummy placed for
    # the row under test is an enemy like any other and is usually the one
    # the provocation then swings at, so a curse laid before the spawn
    # reaches every creature except the one that matters: measured on
    # `i2339p1`, enemies 3-6 came back cursed and the dummy at 2 -- the foe
    # that was hit -- did not.
    _pose_cursed(world, caster, declared, src)
    # **Last, so it has the final word on the caster's own square.**
    # `_WANTS["dark"]` runs above and stands a light-bearer near the
    # caster on purpose -- a row that puts lights out wants one
    # burning -- which relit the square this pose had just darkened.
    # Measured: the caster read `light=bright` after the full setup
    # with this call placed before the loop, and `dark` after it.
    _pose_lamp_and_spirit(world, caster, declared)
    _pose_own_shadow(world, caster, declared)
    _pose_beast_form(world, caster, declared)
    _pose_a_dying_ally(world, caster, declared)
    _grant_a_keyworded_power(world, caster, declared)
    # **After every other pose**, because the parent power is *used* rather
    # than painted on: it swings, lays effects and spends an action, so a
    # pose running after it would be dressing a board the parent has
    # already moved. The light poses above are the clearest case -- a
    # parent that conjures something would relight a darkened square.
    _pose_the_parent_power(world, caster, declared)
    _pose_room_to_charge(world, caster, declared, src)


#: A body that makes somebody charge, and one that makes an ally do it.
_CHARGES = re.compile(r"\b(?:charge_one|charge_at|chargeable|can_charge|run_in|can_be_charged)\(")


def _charges_who_did_it(declared) -> bool:  # noqa: ANN001
    """Is somebody it could charge part of this row's trigger?"""
    def asks(check: object) -> bool:
        return (getattr(check, "__qualname__", "").startswith(
                    ("can_be_charged", "beside_or_charged"))
                or any(asks(part) for part in getattr(check, "parts", ())))

    on = getattr(declared, "on", None)
    return any(asks(getattr(t, "when", None))
               for t in (on if isinstance(on, tuple | list) else (on,)) if t)


def _pose_room_to_charge(world, caster: int, declared, src: str) -> None:  # noqa: ANN001
    """Stand the user, and its friends, where a charge can be made. #2389.

    The board starts foes beside the user, and nobody charges from there: a row whose
    card says "charge" is refused on it, rightly. Every foe that can be is put within a
    charge, since any of them may be the one a trigger names.
    """
    if not (getattr(declared, "is_charge", False) or _charges_who_did_it(declared)
            or _CHARGES.search(src)):
        return
    for who in (caster, *(a for a in _allies_of(world, caster) if a != caster)):
        _stand_to_charge(world, who, near=0 if who == caster else caster)


def _room_at(world, who: int, sq) -> bool:  # noqa: ANN001
    """Does all of it fit there, with nobody in the way?"""
    from combat_engine.engine.components import Position
    from combat_engine.engine.movement import _clear, standing_at

    return _clear(world, who, standing_at(world.need(who, Position), sq))


def _stand_to_charge(world, who: int, near: int = 0) -> None:  # noqa: ANN001
    """The free square from which it can charge the most foes, a friend's being close by."""
    from combat_engine.engine.charge import chargeable
    from combat_engine.engine.components import Position
    from combat_engine.engine.grid import distance, spread
    from combat_engine.engine.movement import place
    from combat_engine.engine.query import enemies

    spot = world.get(who, Position)
    foes = [f for f in enemies(world, who) if alive(world, f)]
    if spot is None or not foes:
        return
    lord = world.get(near, Position) if near else None
    if near and chargeable(world, who):
        return
    home = best = spot.square
    most = len(chargeable(world, who))
    for sq in sorted(spread(spot.squares, 4), key=lambda s: (distance(s, home), s)):
        if most == len(foes):
            break
        if (lord is not None and distance(sq, lord.square) > 4) or not _room_at(world, who, sq):
            continue
        place(world, who, sq)
        got = len(chargeable(world, who))
        if got > most:
            best, most = sq, got
    place(world, who, best)
    _reseat_rider(world, who)


def _pose_beast_form(world, caster: int, declared) -> None:  # noqa: ANN001
    """Put the caster in beast form, for a row whose Requirement is being in it.

    **68 rows carry the `beast form` keyword and three could not be used at
    all**, each refused `requirement not met` -- `content.powers.druid
    .forms.in_beast_form` tests for an effect labelled `druid beast form`
    and nothing on this board ever laid one. #1744.

    **Gated twice -- on the keyword and then on the refusal -- and only
    the first is load-bearing.** The keyword gate is what keeps this away
    from the rest of the tree: the printed rule bars *"attack, utility, or
    feat powers that lack the beast form keyword"*, so a form laid on an
    unrelated caster would refuse most of its hand.

    The `usable` gate is **defensive and a plant proved it so.** Removing
    it left 16 of the 62 already-usable beast rows green, and the reason is
    by construction: every row that reaches here carries the keyword, so
    the restriction it would trip cannot apply to it. Recorded rather than
    adjusted, because a plant that stays green is a finding either way --
    the gate buys not dressing a board that does not need it, and would
    matter the moment the keyword gate above it widened.

    Measured, all three:

        i1586p1   (False, 'requirement not met') -> (True, '')
        i2089p1   (False, 'requirement not met') -> (True, '')
        i2094p1   (False, 'requirement not met') -> (True, '')

    A plain labelled hold rather than using a shape-assuming power: the
    Requirement reads the label and nothing else, and a real polymorph
    would also swap the creature's attacks, which is a change to the board
    this pose has no business making.
    """
    if declared is None:
        return
    if not any(getattr(k, "value", "") == "beast form"
               for k in (getattr(declared, "keywords", None) or ())):
        return
    from combat_engine.engine.dsl import usable as _usable

    if _usable(world, caster, declared)[0]:
        return
    from combat_engine.content.powers.druid.forms import BEAST
    from combat_engine.engine.cast import Cast as _Cast

    with contextlib.suppress(Exception):
        _Cast(world=world, me=caster, ref="audit:beast").effect(
            BEAST, until=When.ENCOUNTER, on=caster)


def _pose_a_dying_ally(world, caster: int, declared) -> None:  # noqa: ANN001
    """Lay a dying ally beside the caster, for a row whose clause reads one.

    **Twenty rows read `Condition.DYING` in their bodies and nobody on this
    board is ever dying.** `#1744`. Four of them are affected -- `p4951` in
    `never_refs`, `i2273p1`, `i2784p1` and `m5490a3` in `silent_refs` -- and
    `i2273p1` is the worked case: its trigger fires perfectly well, because
    `_rolls_checks` already rolls a Heal check at DC 1 for the caster and
    `_steadied_somebody` wants only `skill == "heal"`, `dc > 0` and
    `success`. It is the **body** that returns, on

        down = [ally that is adjacent AND dying AND not stable]

    with nothing in it, 48 runs out of 48.

    So the missing thing is the subject rather than the roll, which is why
    this is a pose and not another pass.

    **Moved adjacent, because `c.adjacent` is the first clause of that
    test** and the board stands its allies wherever the formation put them.
    Restored by nothing: the ally stays where it is put for the rest of this
    board's life, which is what every other pose here does.

    **`DYING` and not damage.** Dropping a creature to a negative total
    would also spend its surges, rewrite its `Health` and emit a `Dropped`
    the rest of the board would react to -- a change to the fight rather
    than to the premise. The condition is what the clause reads.

    Gated on the body naming the condition, so the 23,899 rows that do not
    ask pay nothing and keep exactly the board they had.
    """
    if declared is None:
        return
    if "Condition.DYING" not in (
            _source_of(getattr(declared, "body", None),
                       getattr(declared, "ref", "")) or ""):
        return
    from combat_engine.engine.cast import Cast as _Cast
    from combat_engine.engine.components import Position
    from combat_engine.engine.types import Condition as _Cond

    mates = _allies_of(world, caster)
    seat = world.get(caster, Position)
    if not mates or seat is None or seat.square is None:
        return
    mate = mates[0]
    cx, cy = seat.square
    with contextlib.suppress(Exception):
        for spot in ((cx + 1, cy), (cx - 1, cy), (cx, cy + 1), (cx, cy - 1)):
            if not world.grid.inside(spot):
                continue
            if world.grid.occupant(spot) not in (None, mate):
                continue
            world.grid.lift(mate)
            world.need(mate, Position).square = spot
            world.grid.place(mate, spot)
            break
        _Cast(world=world, me=caster, ref="audit:dying").condition(
            _Cond.DYING, on=mate, until=When.ENCOUNTER)


#: A printed trigger about USING a power with a named pair of keywords.
#: One row tree-wide, and the pair is in its own printed sentence --
#: *"you use a primal power with the polymorph keyword"*. #1744.
_WANTS_A_KEYWORDED_USE = re.compile(
    r"\byou use a (primal) power with the (polymorph) keyword", re.I
)


def _grant_a_keyworded_power(world, caster: int, declared) -> None:  # noqa: ANN001
    """Put a power carrying both named keywords in hand, and use it.

    **Nothing on this board ever used a primal polymorph power**, so
    `i2101p1` sat in `never_refs` while being perfectly correct and
    perfectly usable -- `dsl.usable` answers `(True, '')` for it. Its
    trigger simply had nothing to watch. #1744.

    The grant is `#1734`'s shape and its lesson: a ref that carries the
    keywords is necessary and **not sufficient**, because the caster has
    to be allowed to use it. So the search asks `usable` after the grant
    and takes the grant back when the answer is no -- 58 rows carry the
    pair and four of them are usable by this caster.

    **Read out of the printed trigger rather than hard-coded**, so the
    pass says what it is for: the regex names the two keywords the one
    row prints, and a second row printing a different pair would need its
    own alternative rather than silently getting this one's.

    **The grant is the whole of it and a plant said so.** The first draft
    also *used* the granted power here; removing that call left the row
    firing, and disabling the grant took it back to `0 of 1, never
    usable`. So an ordinary provocation already uses what is in hand, and
    a second use here would spend an encounter power's one use for
    nothing. Dropped rather than kept -- a duplicate action is worse than
    a redundant guard, because it costs a resource.
    """
    if declared is None:
        return
    pair = _WANTS_A_KEYWORDED_USE.search(getattr(declared, "trigger", "") or "")
    if pair is None:
        return
    from combat_engine.engine.components import Powers as _Powers
    from combat_engine.engine.dsl import usable as _usable
    from combat_engine.engine.types import Keyword as _Kw

    try:
        want = {_Kw(pair.group(1).lower()), _Kw(pair.group(2).lower())}
    except ValueError:
        return
    known = world.get(caster, _Powers)
    if known is None:
        return
    for cand, row in REGISTRY.items():
        if not (want <= set(getattr(row, "keywords", None) or ())):
            continue
        if cand in known.known:
            return
        known.known.append(cand)
        if _usable(world, caster, row)[0]:
            return
        known.known.remove(cand)


#: What starting a fight emits no matter who is in it. Subtracted from what
#: a trait is credited with, or every trait would look busy.
START_NOISE = {"RoundStart", "TurnStart", "PowerUsed"}


#: Every d20 face worth forcing. None is "roll it"; 20 and 1 are the two
#: branches a random pass almost never reaches, and both are where a row
#: does something it does nowhere else.
LOADED = (None, 20, 1)


#: What the provocation itself emits. Subtracted so a triggered row is
#: credited only with what *it* did, not with being attacked.
def _swing_from_reach(
    world, attacker: int, target: int, ref: str, **kw: object  # noqa: ANN001
) -> None:
    """A basic attack made from somewhere it could legally be made.

    **This used to swing from wherever the creature stood.** `dsl.use`'s
    explicit-target arm applies no reach check -- that is #381 -- so
    `use(..., targets=[target])` here was delivering a *melee-1* basic attack
    at six squares. Two things were wrong with that, and the second is the
    serious one:

    * the harness was contributing its own occurrences to the very bug being
      measured, which is how #381's first count came out low;
    * a row answering "when an enemy hits you with a melee attack" was being
      provoked by an attack that could not have happened, so its verdict rested
      on an illegal event. A row is supposed to be proven by a legal swing.

    So the attacker is stepped beside the target when it cannot reach, and
    **put back afterwards** -- every later probe in `_provoke` measures from
    where the board was left, and this function already records once that an
    ally three squares out of place took "grant an ally a basic attack" from
    working to impossible.

    A ranged basic is left alone: it reaches across the board by design.
    """
    from combat_engine.engine.components import Position
    from combat_engine.engine.dsl import _reach_of, origins
    from combat_engine.engine.grid import spread
    from combat_engine.engine.query import distance_between, squares

    p = get(ref)
    here = world.get(attacker, Position)
    if p is None or here is None or p.reach.kind != "melee":
        _use(world, attacker, ref, targets=[target], spend=False, **kw)
        return

    far = _reach_of(world, attacker, p.reach, ref)
    if any(distance_between(world, o, target) <= far for o in origins(world, attacker, p.reach)):
        _use(world, attacker, ref, targets=[target], spend=False, **kw)
        return

    was = here.square
    beside = sorted(
        sq
        for sq in spread(squares(world, target), far)
        if world.grid.inside(sq) and world.grid.occupant(sq) in (None, attacker)
    )
    if not beside:
        return
    place(world, attacker, beside[0])
    try:
        _use(world, attacker, ref, targets=[target], spend=False, **kw)
    finally:
        place(world, attacker, was)


PROVOKE_NOISE = {
    "AttackDeclared", "AttackRolled", "Hit", "Miss", "DamageRolled",
    "DamageApplied", "OpportunityWindow", "TurnStart", "TurnEnd",
    # **`RelationCleared` is here because swinging emits one.**
    # `resolve.attack` ends the attacker's `HIDDEN_FROM` on every attack
    # (`why="attacked"`), so admitting the bare event name credited any row
    # that merely attacked while hidden. Three `KNOWN_SILENT` rows reported
    # OUTGROWN the moment the name was added, and all three were credited on
    # `RelationCleared kind=hidden_from why='attacked'` and nothing else --
    # borrowed evidence, the same shape as the 173 rows that once passed on
    # the harness's own provocation. `_own_unbinding` admits the real ones.
    "RelationCleared",
}


#: A relation this row took off, as against the one every attack takes off.
#:
#: Needed for the reason `_own_movement` is needed: clearing a relation is the
#: *whole content* of several rows -- "it dismounts", "the grab ends", "the
#: guard is released" -- so suppressing the name outright makes those rows
#: unprovable, and admitting it outright credits every hidden attacker.
#:
#: **Takes the row's own slice, not the window from the top of the fight**, and
#: this comment used to end "the engine's own housekeeping is the one that says
#: `why="attacked"`; anything else was asked for by a row." That was false
#: twice. `durations.py:587` clears an effect's relations with **the effect's
#: own `why`**, so `"died"`, `"start of turn"`, `"end of turn"` and `"saved"`
#: are housekeeping too -- and `f775`, a feat whose body is a docstring and
#: nothing else, was credited `RelationCleared why='start of turn'`. Worse, the
#: provocation can be a kill, which clears five relations with `why="died"`
#: before the row runs at all. #690.
def _own_unbinding(slice_: list) -> set[str]:
    for e in slice_:
        if e.kind == "RelationCleared" and getattr(e, "why", "") != "attacked":
            return {"RelationCleared"}
    return set()

#: Movement is the *whole content* of several triggered rows -- "it shifts 1
#: square" is what four of them do. Subtracting movement as provocation
#: noise therefore made it impossible for any of them to be credited with
#: anything, and they reported SILENT while firing correctly twelve times
#: out of eight. So movement by the row's own owner is not noise: it is the
#: answer.
#:
#: **Inside the row's own slice, though.** The old form read the whole window
#: from the top of the fight on the argument that "the provocation this harness
#: makes is an attack and a shift by somebody *else*" -- and for a row whose
#: trigger is "you kill an adjacent creature" the provocation is the **caster**
#: walking over and killing one. `p13813`, whose body is a single `c.note`, was
#: credited `Moved, MoveStart, MoveEnd` for that walk. #690.
def _own_movement(slice_: list, owner: int) -> set[str]:
    kinds = set()
    for e in slice_:
        if e.kind in ("Moved", "MoveStart", "MoveEnd") and getattr(e, "actor", None) == owner:
            kinds.add(e.kind)
    return kinds


def _decisions_are_honoured() -> list[str]:
    """Refusing a `Decision` must actually prevent it.

    Five events are proposals rather than announcements. A listener refuses
    one; the *emitter* has to honour that, and four separate bugs came from
    an emitter that announced something and then went ahead from its own
    local variables -- each of them silent, each found only when a content
    author happened to write a row that needed it.

    So this refuses each one and checks the consequence does not happen.
    That is a guarantee rather than a convention, and conventions are what
    failed all four times.
    """
    from combat_engine.engine.components import Health, Position
    from combat_engine.engine.events import (
        AttackDeclared,
        DamageRolled,
        Decision,
        ForcedMove,
        MoveStart,
        Window,
    )
    from combat_engine.engine.movement import forced, walk
    from combat_engine.engine.query import enemies
    from combat_engine.engine.resolve import attack, deal_damage
    from combat_engine.engine.types import Defense, Forced

    out: list[str] = []

    def board_():  # noqa: ANN202
        world, me, _ = board("m145a0", 1)
        return world, me, sorted(enemies(world, me))[0]

    # MoveStart: a refused walk covers no ground.
    world, me, _foe = board_()
    world.bus.on(MoveStart, lambda ev: ev.cancel("probe"), window=Window.BEFORE)
    here = world.get(me, Position).square
    if walk(world, me, [(here[0], here[1] - 1)]) != 0:
        out.append("MoveStart: refusing it did not stop the walk")

    # ForcedMove: a refused shove moves nobody.
    world, me, foe = board_()
    world.bus.on(ForcedMove, lambda ev: ev.cancel("probe"), window=Window.BEFORE)
    if forced(world, me, foe, Forced.PUSH, 3) != 0:
        out.append("ForcedMove: refusing it did not stop the push")

    # DamageRolled: a refused blow takes no hit points.
    world, me, foe = board_()
    world.bus.on(DamageRolled, lambda ev: ev.cancel("probe"), window=Window.BEFORE)
    before = world.need(foe, Health).hp
    deal_damage(world, me, foe, 10)
    if world.need(foe, Health).hp != before:
        out.append("DamageRolled: refusing it did not stop the damage")

    # AttackDeclared: a refused attack never rolls.
    world, me, foe = board_()
    world.bus.on(AttackDeclared, lambda ev: ev.cancel("probe"), window=Window.BEFORE)
    if not attack(world, me, foe, 30, Defense.AC, power="probe").cancelled:
        out.append("AttackDeclared: refusing it did not stop the attack")

    # And the other side of the split: a notification cannot be refused at
    # all, which is what keeps `cancel()` off the thirty classes that are
    # announcements. `Moved` is one -- by the time it is emitted the
    # creature has moved, and there is nothing left to argue about.
    from combat_engine.engine.events import Moved

    if issubclass(Moved, Decision) or hasattr(Moved, "cancel"):
        out.append("Moved is a notification and should not carry cancel()")
    return out


#: How many of a class's own at-will attacks `_provoke` will borrow.
#:
#: More than one, because a Requirement can refuse one -- the first by ref
#: for a fighter is `p1000`, "needs a shield", which the board's fighter does
#: not hold -- and because this pass is reached only by a row that has
#: already shown nothing on every other arrangement. The cost is bounded by
#: that, not by this number.
#:
#: **Eight, and it was four.** `f2470`'s trigger is *"a critical hit with a
#: `c3` attack power"*, so the pass has to land a **critical** with a
#: borrowed class power, and which borrowed power crits depends on the die
#: stream. `#642`'s chassis wave moved that stream -- a dealt fighter went
#: from holding dozens of rows to holding 92, and arming them draws
#: differently -- and `f2470` stopped being posable at all. It is a pinned
#: verdict, so `--verdicts` went red naming a row that had not changed.
#:
#: Measured over the boundary rather than nudged: 4, 5, 6 and 7 all leave
#: `f2470` unposable and 8 poses it, with 17 (every candidate) no better
#: than 8. It is also **faster** -- 28.6s against 32.9s -- because the row
#: fires sooner and the search stops, so this buys the verdict back at
#: negative cost.
#:
#: Not a loosening: no verdict was weakened, the pass was given more poses
#: of the same kind, which is this file's standing answer to a row that has
#: shown nothing. What it does not fix is the fragility itself -- the pass
#: still depends on which borrowed power happens to crit. #1266.
_CLASS_SWINGS = 8


#: A row whose trigger names an encounter or a daily attack, which is the
#: one case the class pass has to reach past its at-wills for. Four rows
#: print it -- `p11050` asks `p.usage in (ENCOUNTER, DAILY)` outright.
_WANTS_A_BIG_SWING = re.compile(r"\bencounter\b|\bdaily\b", re.I)


def _a_class_big_swing(row: object) -> bool:
    """An encounter or daily class attack, on a standard action.

    `_a_class_at_will`'s sibling, and the usage half of `#668`. That issue
    fixed "every swing the harness made was a basic carrying `cls=\"\"`"
    and left the usage: `class_attacks` offers at-wills only, so a row
    whose trigger names an **encounter or daily** attack could never be
    provoked however many swings went past.
    """
    return bool(
        row is not None
        and getattr(row, "cls", "") not in ("", "item")
        and getattr(row, "attack", None) is not None
        and getattr(row, "usage", None) in (Usage.ENCOUNTER, Usage.DAILY)
        and getattr(row, "action", None) is ActionType.STANDARD
        and not getattr(row, "triggers", None)
    )


def _a_class_at_will(row: object) -> bool:
    """An at-will attack belonging to a class, usable on a standard action.

    **Standard, which is narrower than it looks.** The one at-will class
    attack a fighter board knows is `p10469`, an *opportunity* attack --
    usable only inside a window `_provoke` is not in, so swinging it
    produced no `Hit` at all and the pass found nothing on the very board it
    was written for.
    """
    return bool(
        row is not None
        and getattr(row, "cls", "") not in ("", "item")
        and getattr(row, "attack", None) is not None
        and getattr(row, "usage", None) is Usage.AT_WILL
        and getattr(row, "action", None) is ActionType.STANDARD
        and not getattr(row, "todo", ())
    )


def _provoke(world, caster: int, ref: str, cursor: int,  # noqa: ANN001
             shot: bool = False) -> bool:
    """Provoke `ref`, with the board spending for real if the row needs it.

    A wrapper rather than a flag threaded through `_provoke`'s passes, because
    the passes do not choose: **the row does**, once, and every `_use` beneath
    this call should behave the same way. Restored in a `finally` so a raising
    row cannot leave the next one spending -- which, with `--sample` and
    `--changed` running many rows in one worker, would be a board that changes
    depending on what preceded it.
    """
    global _SPEND_FOR_REAL
    was, _SPEND_FOR_REAL = _SPEND_FOR_REAL, _restores_the_resolved(ref)
    try:
        fired = _provoke_passes(world, caster, ref, cursor, shot)
        if fired and _did_something(world, ref, cursor):
            return True
        return _second_look(world, caster, ref, cursor) or fired
    finally:
        _SPEND_FOR_REAL = was


#: What a row says when it waits on somebody else at the caster's side.
_WAITS_ON_AN_ALLY = re.compile(r"\b(?:ally|allies)\b", re.I)

#: Or on the caster using a power of one source, which a borrowed class may not hold.
_WAITS_ON_A_SOURCE = re.compile(
    r"\byou use an? (arcane|divine|martial|primal|psionic|shadow) (?:\w+ )?power", re.I)


def _second_look(world, caster: int, ref: str, cursor: int) -> bool:  # noqa: ANN001
    """The plain things an ally does, for a row that waits on one and has done nothing. #1955.

    The passes before this stop when the row goes off, paid or not, and by then
    it has spent its use, or the use of the row it calls. So each scene here
    starts with the caster's uses given back, and only a row that did something
    ends the search. Built from the row's own printed trigger and never from
    what the test heroes happen to hold: two rows went quiet each time those
    were dealt anew.
    """
    from combat_engine.engine import Budget
    from combat_engine.engine.cast import Cast as _Cast
    from combat_engine.engine.components import Position
    from combat_engine.engine.grid import distance, spread
    from combat_engine.engine.movement import place, walk
    from combat_engine.engine.query import enemies

    declared = get(ref)
    said = " ".join([(getattr(declared, "trigger", "") or ""),
                     *(t.text or "" for t in getattr(declared, "triggers", ()))])
    source = _WAITS_ON_A_SOURCE.search(said)
    if declared is None:
        return False
    if not _WAITS_ON_AN_ALLY.search(said) and not source:
        return False
    awaited = {t.event.__name__ for t in declared.triggers}
    foes = [f for f in sorted(enemies(world, caster)) if alive(world, f)]
    mates = [a for a in _allies_of(world, caster) if a != caster]
    known, me = world.get(caster, Powers), world.get(caster, Position)
    if not foes or not mates or known is None or me is None:
        return False
    mate = mates[0]
    before = {e: world.need(e, Position).square for e in [caster, mate, *foes]}

    # Its other answers stay quiet, or one of them takes the action or the use
    # this row needs. The rows it names itself are left to it.
    named = _source_of(getattr(declared, "body", None), ref) or ""
    rivals = {r for r in known.known
              if r != ref and f'"{r}"' not in named and (row := get(r)) is not None
              and row.triggers and (row.group or row.action.name in ("REACTION", "INTERRUPT"))
              } - known.forbidden

    def fresh() -> None:
        _revive_everyone(world, caster)
        for spent in list({*known.used, *known.last_round, *known.last_turn}):
            known.restore(spent)
        budget = world.get(caster, Budget)
        if budget is not None:
            budget.immediate_round = budget.opportunity_turn = -1

    def stand(who: int, by: int, near: int, far: int, off: int | None = None) -> bool:
        """`who` on a free square `near` to `far` from `by`, and well off `off`."""
        there = world.need(by, Position)
        for sq in sorted(spread(there.squares, far), key=lambda s: (distance(s, there.square), s)):
            if distance(sq, there.square) < near or not _room_at(world, who, sq):
                continue
            if off is not None and distance(sq, world.need(off, Position).square) < 5:
                continue
            place(world, who, sq)
            return True
        return False

    def an_ally_spends_a_point() -> Iterator[None]:
        hand = _Cast(world=world, me=mate, ref="audit:ally")
        hand.grant_action_point(on=mate)
        hand.action_point()
        yield

    def an_ally_walks_up() -> Iterator[None]:
        """One step, from two squares off to beside the foe the caster is beside."""
        if stand(foes[0], caster, 1, 1) and stand(mate, foes[0], 2, 2):
            foe, here = (world.need(e, Position).squares for e in (foes[0], mate))
            for sq in sorted((spread(foe, 1) - foe) & spread(here, 1)):
                if _room_at(world, mate, sq):
                    walk(world, mate, [sq])
                    yield
                    return

    def a_foe_hits_an_ally() -> Iterator[None]:
        if stand(mate, caster, 1, 3) and stand(foes[0], mate, 1, 1):
            world.rng.loaded = 18
            _use(world, foes[0], world.need(foes[0], Powers).basic, targets=[mate], spend=False)
            yield

    def an_ally_attacks_elsewhere() -> Iterator[None]:
        """One foe at the caster's side, and the ally's attack on another, well away."""
        if len(foes) < 2 or not stand(foes[0], caster, 1, 1):
            return
        if not stand(mate, caster, 5, 5) or not stand(foes[1], mate, 1, 1):
            return
        spreads = bool(re.search(r"\b(?:close|area|burst|blast)\b", said, re.I))
        for face in (3, 18):
            for swung in _ally_swings(world, mate, spreads)[:4]:
                fresh()
                world.rng.loaded = face
                kind = getattr(getattr(get(swung), "reach", None), "kind", "")
                if kind in ("close_blast", "area_burst"):
                    for aim in (_aims_at(world, mate, swung) or [None])[:2]:
                        _use(world, mate, swung, spend=False, origin=aim)
                else:
                    _use(world, mate, swung, spend=False)
                yield

    def the_caster_uses_one_of_that_source() -> Iterator[None]:
        for swung in _typed_lenders(Keyword(source.group(1).lower()))[:4] if source else ():
            fresh()
            world.rng.loaded = 18
            lent = swung not in known.known
            if lent:
                known.known.append(swung)
            _swing_from_reach(world, caster, foes[0], swung)
            if lent:
                known.known.remove(swung)
            yield

    scenes: list[Callable[[], Iterator[None]]] = []
    if source:
        scenes.append(the_caster_uses_one_of_that_source)
    if "ActionPointSpent" in awaited:
        scenes.append(an_ally_spends_a_point)
    if awaited & {"EnterSquare", "Moved", "MoveEnd"}:
        scenes.append(an_ally_walks_up)
    if awaited & {"Hit", "DamageApplied", "AttackDeclared"}:
        scenes += [a_foe_hits_an_ally, an_ally_attacks_elsewhere]
    was = getattr(world.rng, "loaded", None)
    known.forbidden |= rivals
    try:
        for scene in scenes:
            fresh()
            for _ in scene():
                if _did_something(world, ref, cursor):
                    return True
            world.rng.loaded = was
            for who, home in before.items():
                if alive(world, who) and _room_at(world, who, home):
                    place(world, who, home)
    finally:
        world.rng.loaded = was
        known.forbidden -= rivals
    return _fired(world, ref, cursor)


def _provoke_passes(world, caster: int, ref: str, cursor: int,  # noqa: ANN001
                    shot: bool = False) -> bool:
    """Make the thing happen that this row triggers off, and see if it fires.

    Three situations between them cover nearly every printed trigger at this
    tier: somebody swings at the row's owner, the owner swings at somebody,
    and somebody walks past. The row is offered by the real dispatcher, so
    its predicate and its action budget are exercised too -- which a direct
    call skips entirely.
    """
    from combat_engine.engine.components import Budget, Position, Powers
    from combat_engine.engine.movement import shift, walk
    from combat_engine.engine.query import enemies

    def basic(eid: int) -> str:
        """Whatever *this* creature swings with. Hardcoding the generic melee
        basic meant every attack in here was refused as "not known", because
        a monster's basic is one of its own abilities."""
        known = world.get(eid, Powers)
        return known.basic if known else ""

    def class_attacks(eid: int) -> list[str]:
        """At-will attacks of this creature's **class**, best candidates first.

        **Every attack this harness made was a basic**, and a basic carries
        `cls=""` -- so any predicate reading the power's class off the event
        was permanently false here. Counted inside one `audit` run by spying
        on `Hit` where the attacker is the caster:

            22  ('mba', cls='', critical=False)
             4  ('mba', cls='', critical=True)

        The criticals are real, which is why rows answering `_i_crit` work;
        what never happened is a swing with a class on it. `f2470`'s printed
        trigger is "a critical hit with a `c3` attack power" and it reported
        UNUSED -- the honest bucket, and a blind one. A floor of 56 trigger
        predicates in 39 files read a power's class. #668.

        **The board knows none of them, by design**, which is the thing that
        had to be found before this pass could work: `board` hands the caster
        the row under test, the refs it names and its class features, so
        `Character.powers` is non-empty and `chargen.loadout` never runs.
        Measured -- `loadout("fighter", 1)` deals `p997` and `p9993`, and
        `f2470`'s board knows neither. So the class's own rows are borrowed,
        the same bargain `second_wind` and `action_point` strike above and
        `_grip_for` strikes for a weapon: a character of this class really
        does know one of these.

        **A list rather than one pick, because a Requirement can refuse
        it.** The first draft took the first by ref and got `p1000`, which
        prints "needs a shield" -- and the board's fighter holds none, as
        three `KNOWN_SILENT` entries already record. One refusal is not an
        answer about the class.
        """
        known = world.get(eid, Powers)
        if known is None:
            return []
        # **The at-wills, plus the bigger usages when the row asks for
        # them.** Gated on the row under test rather than offered always:
        # an encounter or daily swing is a real spend and only four rows
        # print a trigger naming one.
        declared = get(ref)
        bigger = bool(
            declared is not None
            and _WANTS_A_BIG_SWING.search(getattr(declared, "trigger", "") or "")
        )

        def wanted(row: object) -> bool:
            return _a_class_at_will(row) or (bigger and _a_class_big_swing(row))

        mine = [r for r in known.known if wanted(get(r))]
        dealt = getattr(world, "audit_cls", "")
        if dealt:
            borrowed = [r for r in sorted(REGISTRY)
                        if (lambda row: row is not None and row.cls == dealt
                            and wanted(row))(get(r))]
            mine += [r for r in borrowed if r not in mine][:_CLASS_SWINGS]
        return mine

    def probe() -> bool:
        """Has the row gone off yet? And re-arm the caster if it has not.

        **One immediate action per round is the printed rule, and this
        harness never advances the round.** So the first triggered row a
        creature owns eats the budget and every other one of its rows is
        refused for the whole run -- `m1279a3` answers `DamageApplied`
        and goes off during the opening pass, and `m1279a5` answers
        `Hit` and could not be offered afterwards however well it worked.
        It reported UNUSED, which reads as "this row cannot work" rather
        than "its neighbour spent the action first".

        The limit is a fight's, and this is not a fight: every row is
        fired on a board of its own, in isolation, and the one being
        measured is the one that matters. Re-arming between passes is
        the instrument getting out of its own way -- the row is still
        offered by the real dispatcher, against its real predicate, with
        its real Requirement.
        """
        # **"Did it pay out", not "did it go off".** #821: this asked
        # `_fired`, which is the row's ref appearing on the bus -- its
        # *trigger* being satisfied and its action budget allowed. The
        # verdict the sweep reports is whether the row **did** something,
        # which is a different question, so the first pose that merely fired
        # the row ended the search and every later pose was never tried --
        # including one that would have paid.
        #
        # Measured before the change: `i2002p1` fired on 4 of 8 attempts and
        # `i2339p1` on 8 of 8, and neither did anything on any of them. Both
        # are gated on `Hit` + `Keyword.ARCANE`, and the keyword pass picks
        # the caster's *owned* arcane at-will first -- rightly -- so the
        # owned candidate fired the row and the lent ones behind it were
        # never swung.
        #
        # This is `a-driver-rule-must-run-the-rows-body` at the harness
        # level: firing proves the predicate and the budget, never the
        # clause. `_payout` is the verdict's own reader, so the two cannot
        # answer differently.
        if _fired(world, ref, cursor):
            credited, _own, _nested, _dealt = _payout(world, ref, cursor)
            if credited & DID_SOMETHING:
                return True
        budget = world.get(caster, Budget)
        if budget is not None:
            budget.immediate_round = -1
            budget.opportunity_turn = -1
        return False

    # Before anything is provoked at all: the row may already have gone
    # off during `Encounter.start()`. `InitiativeRolled` is announced
    # there, and a row that answered it has fired -- provoking it a
    # second time would credit it with the provocation's consequences on
    # top of its own.
    if probe():
        return True

    foes = [f for f in enemies(world, caster) if alive(world, f)]
    if not foes:
        return False

    if shot:
        # **Somebody shoots the caster, and this is the only pass that runs.**
        # `_provoke`'s area arm cannot fire in the foe->caster direction
        # because `_area_rows` reads a creature's **own** powers and the foe
        # on this board knows only `mba`; and there is no ranged arm at all.
        # Measured 0 in both directions on all six boards #816 sampled.
        #
        # **Alone on its own attempt, which is what makes it safe.** An
        # attack cannot be unwound -- the caster can end up bloodied,
        # conditioned or dead, and removing the lent row from
        # `Powers.known` does not take its consequences back. #816 measured
        # that as a pass inside a shared board three ways: beside the area
        # loops and before the death pass it reached 50 rows and silenced
        # 10 then 21 others, and at the very end it gained nothing at all,
        # because the death pass above had already killed `foes[0]`.
        #
        # So it is an axis rather than a pass: `_attempts` hands it a fresh
        # board, it is reached only by a row that has shown nothing through
        # every arrangement before it, and nothing else runs here -- which
        # is the collateral argument the weapon and element axes make. The
        # other passes were already tried on earlier attempts.
        known = world.get(foes[0], Powers)
        if known is None:
            return False
        for other in _range_lenders():
            if other == ref:
                continue
            lent = other not in known.all
            if lent:
                known.known.append(other)
            _swing_from_reach(world, foes[0], caster, other)
            hit = probe()
            if lent:
                with contextlib.suppress(ValueError):
                    known.known.remove(other)
            if hit:
                return True
        return False

    _grip_for(world, caster, ref)
    # **One hand on a blade and the other empty**, for the six bladespells
    # whose predicate ends in `len(gear.held) == 1`.
    #
    # **Beside `_grip_for` and not further down, because it is a pose and
    # not a provocation.** It changes what the caster is holding and then
    # lets the passes below do the swinging. Placed after the basic-attack
    # pairs first time round, where it posed a hand nothing went on to
    # swing, and all six rows still reported UNUSED -- a correct pose,
    # applied too late to be seen. #1340.
    #
    # **"one-handed melee", not "one-handed".** The looser gate caught three
    # feats reading *"a critical hit with a one-handed **axe**"*, and the
    # pose actively harmed them: it picks the first one-handed melee weapon
    # carried, which is a club, so it threw away the axe `_grip_for` had
    # just put in the hand. `f2713` went from green to silent on the first
    # run with the wide gate -- a pose helping six rows by breaking three.
    # A row that names a weapon or a group has `_grip_for` for that; this
    # pose is only for the rows whose printed trigger names no weapon at
    # all.
    # **One lookup, not two.** The guard was real and the checker could
    # not tie the two `get(ref)` calls together -- and a second lookup is
    # a second dict hit per row across the corpus for nothing. #1277.
    _row = get(ref)
    if "one-handed melee" in ((_row.trigger or "") if _row else "").lower():
        _bare_sword_hand(world, caster, ref)

    # **A trap on the floor, found, beside the caster.** A pose, so it goes
    # here with the others and not with the provocation that fires it:
    # `m1523a3`'s trigger is an *enemy moving* and its body then looks for
    # "a trap it is aware of within range", so the trap has to exist before
    # the movement passes below run. Armed late it posed nothing those
    # passes could use -- which is `#1340`'s lesson about a pose applied too
    # late, and `#1149`'s about a pass appended at the end.
    #
    # `found=True` because the printed line says *aware of*: `arm` leaves a
    # trap hidden, which is right for the board and wrong for this row.
    # Pressing `found` is posing the awareness, not inventing it -- the
    # search action is what sets it in play.
    laid_trap = _pose_a_trap(world, caster, ref)

    from combat_engine.engine import Health

    # The two things every creature can do that nothing here ever did.
    # A second wind is 41 declared triggers and emits `SurgeSpent` (19
    # more) and `Healed` (9) on its way; an action point is 26. Ninety-odd
    # rows for two lines, and every one of them had reported UNUSED --
    # "this row cannot work" -- for want of being asked.
    #
    # The hit points go back afterwards. A second wind heals a surge, and
    # the board bloodies the caster on purpose so that a row gated on
    # being bloodied can fire at all: healing it here and leaving it
    # healed would quietly close that gate for every pass below.
    mine = Cast(world=world, me=caster, ref="audit:provoke")
    caster_health = world.get(caster, Health)
    was = caster_health.hp if caster_health is not None else 0
    mine.second_wind(on=caster)
    if caster_health is not None:
        caster_health.hp = was
    if probe():
        return True

    # **And an ALLY's second wind, which is a different sentence.** Five
    # rows trigger on "an ally within 5 squares spends a healing surge"
    # and three more on an ally being healed; the caster's own wind above
    # emits `SurgeSpent` and `Healed` with the **caster** as the actor, so
    # none of them could ever answer it. The same shape as the escape
    # poses: the event was being produced from the wrong side of the
    # relation. #1341.
    #
    # Hit points go back here too, and for the stronger reason: an ally
    # left healed changes what every later pass is measuring, and the
    # board bloodies on purpose.
    from combat_engine.engine.query import allies as _mates

    for mate in _mates(world, caster):
        if mate == caster:
            continue
        mate_health = world.get(mate, Health)
        before = mate_health.hp if mate_health is not None else 0
        Cast(world=world, me=mate, ref="audit:provoke").second_wind(on=mate)
        if mate_health is not None:
            mate_health.hp = before
        if probe():
            return True

        # **And the ally healing the CASTER, which is a third sentence.**
        # "An ally heals you" and "an ally grants you the use of a healing
        # surge" are both about the caster receiving, where everything
        # above has the ally as both actor and subject. Two rows wanted
        # it and neither could be answered by any amount of the ally
        # tending itself.
        hurt = world.get(caster, Health)
        standing = hurt.hp if hurt is not None else 0
        if hurt is not None and hurt.hp > 1:
            hurt.hp = max(1, hurt.hp // 2)
        Cast(world=world, me=mate, ref="audit:provoke").heal(
            amount=1, on=caster
        )
        if hurt is not None:
            hurt.hp = standing
        if probe():
            return True
        break
    mine.action_point()
    if probe():
        return True

    # The rows this one is printed beside, used before any of the generic
    # passes. A second card answers its parent, a feat answers the power
    # its prerequisite names, and an item's second block answers its
    # first -- none of which any amount of swinging and walking produces.
    _use_rows(world, caster, _siblings(ref), foes[0], skip=ref)
    if probe():
        return True

    # Put the caster in the state its own class puts it in first. A
    # warlock's pact boon triggers on a *cursed* enemy dropping, and a
    # harness that only swings and walks can never curse anybody -- so
    # three correctly written rows reported themselves unusable.
    _use_class_features(world, caster, foes[0])
    if probe():
        return True

    # **Before the generic swinging**, not after it. A row that answers a
    # shaped attack is answered by nothing the basic passes produce, so
    # placement costs nothing here -- but #1149's lesson is that a pass
    # appended after one that already fires the row buys zero, and the
    # cheapest place to be right is beside the pass it resembles.
    _free_the_immediate(world, caster)
    if _throws_a_shaped_attack(world, caster, ref, cursor):
        return True
    _free_the_immediate(world, caster)
    if _rolls_checks(world, caster, ref, cursor):
        return True

    # After the checks, because a stabilisation is usually a check *on* a
    # dying creature -- so the dying ally has to be standing (or lying)
    # before the check pass can mean anything for it. #1226.
    _free_the_immediate(world, caster)
    if _lays_an_ally_dying(world, caster, ref, cursor):
        return True

    _free_the_immediate(world, caster)
    if _rolls_saves(world, caster, ref, cursor):
        return True

    # **These five run before the ordinary provocations, and the placement
    # is measured rather than argued.** They were moved to the end in
    # `19f379bc` on the reasoning that each perturbs the board
    # irreversibly -- which is true -- and the wide sweep at `005397ef`
    # then found 20 rows worse, 9 of them wanting these passes to run
    # while the board was still whole.
    #
    # Measured over the union of every row either arrangement has hurt,
    # 32 of them:
    #
    #     in-loop substitution, passes early     12
    #     deferred pairs, passes late            12
    #     deferred pairs, passes early           14
    #
    # So the deferred pairs are kept -- they cost no die-stream shift --
    # and the passes come back here. The union is a biased set by
    # construction, which is why this is confirmed against the corpus
    # rather than left on the 32.
    # **The parent power is NOT re-laid here, and the wide sweep is what
    # settled that.** A stance put up by `_pose_the_parent_power` at board
    # time does not survive the provocations: `usable()` reads True
    # immediately after the pose and False again by the time the late
    # passes run. `p10493b` is the row that wants it -- its pass was
    # reached three times, found the stance down each time, and reported
    # UNUSED for a reason that had nothing to do with the arrangement.
    #
    # So a `_pose_the_parent_power(world, caster, get(ref))` call sat here,
    # and the sweep at `c2c4da99` found it costing **`p16176b`**, which had
    # been firing since before this work started. One row for one row --
    # and the one it cost was already working, where `p10493b` has never
    # fired, so the trade is refused and `p10493b` stays on `#1357`'s list.
    #
    # Isolated by disabling each half of that commit in turn: with the
    # board-time pose off `p16176b` still failed, with the re-lay off it
    # fired, and with both off it fired. `p16176b` is a `...b` row whose
    # Requirement names its parent *and* whose trigger reads a mark, so it
    # is the one row where re-using the parent mid-provocation disturbs
    # what was already provoking it.
    # **An all-missed resolution from a real spent power, before any basic
    # attack.** `#1143`. Gated on `_restores_the_resolved` -- 2 rows -- and
    # first among these because the basic-attack passes below fire those
    # rows on a pseudo-ref and spend their daily use doing it.
    # **The gate is OUTSIDE the `_free_the_immediate`**, which the eight
    # passes below cannot be: each of those is reached by every row, so
    # the budget refresh belongs with them. This one serves 2 rows, and
    # an unconditional refresh here would be a board change the other
    # 23,895 pay for -- the exact shape `#663` states for every axis in
    # `_attempts`.
    if _restores_the_resolved(ref):
        _free_the_immediate(world, caster)
        if _misses_every_target(world, caster, ref, cursor):
            return True

    _free_the_immediate(world, caster)
    if _starts_a_turn_held(world, caster, ref, cursor):
        return True

    _free_the_immediate(world, caster)
    if _springs_a_trap(world, caster, ref, cursor):
        return True

    _free_the_immediate(world, caster)
    if _opens_with_surprise(world, caster, ref, cursor):
        return True

    _free_the_immediate(world, caster)
    if _an_ally_attacks(world, caster, ref, cursor):
        return True

    _free_the_immediate(world, caster)
    if _hit_against_a_defence(world, caster, ref, cursor):
        return True

    # **Three more of the same shape, and the placement is copied rather
    # than reasoned about again.** Each lends a row, loads the die or moves
    # two creatures, so each is irreversible in the way the five above are
    # -- and each is gated on a word in the row's own printed trigger, so a
    # row that does not say "mark", "opportunity" or a damage kind never
    # reaches them at all. That gate is what makes the position cheap: the
    # cost of these passes falls only on rows nothing else could fire.
    _free_the_immediate(world, caster)
    if _hit_by_a_named_kind(world, caster, ref, cursor):
        return True

    _free_the_immediate(world, caster)
    if _a_marked_foe_acts(world, caster, ref, cursor):
        return True

    _free_the_immediate(world, caster)
    if _an_opportunity_attack_lands(world, caster, ref, cursor):
        return True


    _free_the_immediate(world, caster)
    if _the_caster_takes_a_move_action(world, caster, ref, cursor):
        return True

    # Beside the move-action pass, because a shift is the third kind of
    # movement and `MoveEnd.kind_` is what separates them. #1744.
    if _the_caster_shifts(world, caster, ref, cursor):
        return True

    if _does_the_ordinary_things(world, caster, ref, cursor):
        return True

    # Bloodied as a **crossing**, not as a state. The board starts the
    # caster below half so that a row *gated* on being bloodied can fire --
    # which means the threshold is already behind it and `Bloodied` is
    # never announced during the run. Sixty-one rows fire on that event and
    # not one of them had ever been exercised: each reported UNUSED, which
    # reads as "this row cannot work" rather than "the board never asked".
    # The death pass below is no substitute -- it takes a creature from
    # full to well past 0 in a single blow.
    # Everybody in turn, not just the caster: "when an ally within 3 is
    # bloodied" is a printed trigger too, and which creature is close
    # enough to count is the board's business rather than this loop's.
    for victim in (caster, *foes[:3], *_allies_of(world, caster)):
        health = world.get(victim, Health)
        if health is None or health.max_hp < 4 or not alive(world, victim):
            continue
        health.hp = health.max_hp
        # An enemy does the bloodying where it can. "When an enemy bloodies
        # you" is a printed trigger, and the caster bloodying itself would
        # make `source` itself and read false.
        killer = foes[0] if victim != foes[0] else caster
        # Twice the blow for one who takes half of it, or three rows on "first
        # bloodied" are never asked. **One blow, never two**: hitting until it
        # was bloodied left eleven other rows unasked. #2202.
        blow = health.max_hp // 2 + 1
        if takes_half(world, victim, frozenset({DamageType.UNTYPED}), {}):
            blow *= 2
        world.damage(killer, victim, blow)
        if probe():
            return True


    # Somebody swings at the caster, the caster swings back, and -- the one
    # this harness could never arrange -- an enemy swings at an *ally*. A
    # leader's whole job is answering that, and "an enemy attacks an ally"
    # is the printed trigger on nine bard rows alone. Without it they report
    # UNUSED, which reads as "this row cannot work" rather than "the board
    # never asked it to".
    pairs = [(foes[0], caster), (caster, foes[0])]
    # **And the caster's companion, which nothing ever swung at.** "Your
    # spirit companion is hit by a melee attack" and "an enemy hits your
    # spirit companion" are printed Triggers, and a companion is
    # attackable on purpose -- `Companion`'s own docstring says so, and
    # that it carries `Health`, `Defences` and a `Side` for exactly this.
    # It was simply never in the pair list. #1341.
    from combat_engine.engine.components import Companion as _Comp

    for pet in list(world.having(_Comp)):
        held = world.get(pet, _Comp)
        if held is not None and held.owner == caster:
            pairs.append((foes[0], pet))
            break
    for mate in _allies_of(world, caster)[:2]:
        # Both directions: "an enemy attacks an ally" and "an ally misses
        # with a melee attack" are both printed triggers, and whether the
        # swing hits or misses is what the seed sweep in `_attempts` is for.
        pairs += [(foes[0], mate), (mate, foes[0])]
    #: Pairs this loop could not play because somebody in them was
    #: dead. Replayed at the bottom, after every ordinary provocation.
    unplayed: list[tuple[int, int]] = []
    for attacker, target in pairs:
        if not alive(world, target):
            continue
        # **A dead attacker swings nothing, and this pass only checked the
        # target.** `foes` is filtered for life once, at the top, and an
        # earlier pass can drop `foes[0]` before this one runs -- so the
        # swing was declared, refused for want of an attacker who can act,
        # and emitted no `AttackRolled` at all. Traced on `p5910`, whose
        # printed trigger is *"an enemy hits you with a melee attack"*: 33
        # swings in one provocation, **0 of them rolled at the caster**,
        # and the one aimed there had `alive=False, can_act=False`.
        #
        # So a standing foe is substituted rather than the pair skipped.
        # Skipping would be the honest minimum and would leave the trigger
        # unreachable whenever the first foe happens to die early, which is
        # the board luck #1149 is about. #1149.
        # **The substitution the paragraph above describes, which was
        # never written.** The code `continue`d instead, so a dead
        # `foes[0]` took every pair with it -- as attacker AND as target.
        # Measured on `p7250`: all seven pairs skipped, `alive(foes[0])`
        # False, and six of the seven involve it. The ally pairs are the
        # ones that never happen, which is why "an enemy hits your ally"
        # reported UNUSED for nine bard rows while the pass meant to
        # produce it ran every time. #1353.
        #
        # **It is paid in a trailing pass rather than here, and the pass
        # below says why.** It records that substituting a living attacker
        # *in this loop* "fixed `p5910` and four others and broke `f2470`
        # -- a pinned verdict -- because the extra attack shifts the die
        # stream and the class-attack pass then stops landing the critical
        # that row needs".
        #
        # That warning was read as being about `f2470` and checked against
        # `f2470`, which passed. It is about a **class**: substituting here
        # cost 8 further rows their verdict, and the wide sweep at
        # `77fda14f` is the only thing that saw them. Three `--sample 700`
        # runs reported 0 newly silent each.
        #
        # So the pair is remembered and replayed at the bottom of this
        # function, where the stream it shifts is already spent.
        if not alive(world, attacker) or not alive(world, target):
            unplayed.append((attacker, target))
            continue
        _swing_from_reach(world, attacker, target, basic(attacker))
        if probe():
            return True
        # **And a RANGED basic, which `basic()` never returns.** That
        # helper answers whichever row the creature's basic is, and the
        # board's creatures carry a melee one -- so "an enemy hits you
        # with a ranged attack" and "you are hit by a ranged weapon
        # attack" could not happen, however many melee basics went past.
        # The same shape as the close/area gap, one step smaller. #1341.
        # Granted first: `dsl.use` refuses a row the creature does not
        # know, and the board's creatures carry a melee basic only --
        # measured, the guard alone left all three rows dark.
        arms = world.get(attacker, Powers)
        if arms is not None:
            if _RANGED_BASIC not in arms.known:
                arms.known.append(_RANGED_BASIC)
            _swing_from_reach(world, attacker, target, _RANGED_BASIC)
            if probe():
                return True

    # The same pairs again, with a **class** power rather than a basic. See
    # `class_attacks`: a basic carries `cls=""`, so this is the only pass in
    # which a predicate reading the power's class can be true at all. #668.
    #
    # After the basic loop and not instead of it, for `_attempts`' reason: a
    # row that can show itself on the plainest provocation must never be
    # credited by a more elaborate one.
    #
    # **Everybody back on their feet first**, which is what made the
    # difference between this pass working and not. The loop above swings
    # with a loaded die, and on the critical face the basic *kills* the
    # target -- `dsl.use` against a corpse then returns True and emits no
    # `Hit` at all, so a class swing aimed at the same creature announced
    # nothing and read as "the board cannot swing a class power". Measured:
    # the foe at `hp -1` after the basic, and the identical swing at a
    # creature still standing produced `('p10332', critical=True)` which
    # `f2470`'s own predicate accepts. Same reasoning as the death-throe
    # pass below, which already reaches for this.
    _revive_everyone(world, caster)
    # **Including the caster, which `_revive_everyone` deliberately will
    # not.** By this point the harness has felled it -- measured at `hp -1`
    # -- and a dead creature uses no power, so every swing in this pass was
    # refused for the attacker rather than for the row. Put back to the hit
    # points the board dealt it, which are bloodied on purpose so that a row
    # gated on being bloodied can still fire: the same restore the
    # second-wind pass above makes, and for the same reason.
    if caster_health is not None and caster_health.hp <= 0:
        caster_health.hp = was
    for attacker, target in pairs:
        if not alive(world, target):
            continue
        # **Its own class, or nothing.** `class_attacks` borrows from
        # `world.audit_cls`, which is the *caster's* class -- so handing the
        # list to a foe gave a monster a fighter's power to swing. The point
        # of the pass is a swing with a class on it by somebody who could
        # have one.
        if attacker != caster:
            continue
        for swung in class_attacks(attacker):
            known = world.get(attacker, Powers)
            if known is not None and swung not in known.known:
                known.known.append(swung)
            # **The standard action back, first.** The basic-attack loop
            # above has already spent it, so `dsl.use` refused every class
            # power here and the pass produced no `Hit` at all -- which read
            # as "the board cannot swing a class power" when the truth was
            # "it had no action left to swing one with". Same argument
            # `probe` makes for the immediate budget: the limit is a
            # fight's, and this is not a fight -- every row is fired on a
            # board of its own and the one being measured is the one that
            # matters.
            spender = world.get(attacker, Budget)
            if spender is not None:
                spender.refresh()
            # **The face is forced, where it used to be hoped for.**
            # `#1266`: `f2470`'s printed trigger is a **critical** with a
            # class attack power, and this pass borrowed powers and swung
            # them, posing the critical only when the die stream happened
            # to land a 20. `_CLASS_SWINGS` was raised from 4 to 8 to make
            # that likelier, and the issue says plainly that the
            # fragility was untouched: the next thing to move the stream
            # takes the row away again and the symptom is a *pinned*
            # verdict going red on a row nobody touched.
            #
            # `LOADED` already pins the d20 at 20 for a whole attempt,
            # which is how every other critical-triggered row is posed.
            # This pass simply never did it for its own swing. Restored
            # afterwards, so the passes below read the stream they would
            # have read -- the pin is for this blow and not for the
            # board.
            # **The face is NOT forced here, and `#1266` asked for it.**
            # Forcing 20 for this swing was landed in `40dcbbcb` and is
            # reverted: `_attempts` walks `LOADED = (None, 20, 1)`, so
            # one attempt per row is deliberately pinned to **1** -- the
            # one that poses a MISS -- and overriding it took the pose
            # away from every row that needs this swing to miss.
            # Bisected over the batch's own shas:
            #
            #     1a0abe7d  17 of 17 fire
            #     174c1076  17 of 17
            #     40dcbbcb   1 of 17   <- forcing 20 unconditionally
            #     guarded on `loaded is None`   9 of 17, still -5
            #
            # And it bought nothing: `f2470` -- the row `#1266` is about
            # -- fires either way, and `--verdicts` holds 13 of 13 with
            # the pin gone. An instrument change that is load-bearing
            # nowhere does not belong in the tree, which is this file's
            # own rule.
            #
            # What `#1266` is right about is unchanged: whether this pass
            # poses a critical is luck. Its own second suggestion is the
            # safe half -- assert that one borrowed swing crits, so "no
            # borrowed power crit" and "no borrowed power was legal" stop
            # being the same observation.
            # **The two observations the pass used to collapse**, `#1266`.
            # Whether a borrowed class swing *crits* is luck -- forcing the
            # face was tried and cost 16 rows, see above -- so the issue's
            # other half is the one worth having: "no borrowed power crit"
            # and "no borrowed power was even legal" must stop reading the
            # same. Counted off this swing's own slice of the log, so the
            # numbers are about this blow and not about the board.
            _mark = len(world.bus.log)
            _swing_from_reach(world, attacker, target, swung)
            _legal, _crit = _class_swing_outcome(world, attacker, swung, _mark)
            _note_class_swing(ref, _legal, _crit)
            if probe():
                return True

    # **A foe who is still standing swings at the caster**, which the basic
    # loop above cannot guarantee: `foes` is filtered for life once, at the
    # top, and an earlier pass can drop `foes[0]` before that loop runs --
    # so the swing was declared, refused for want of somebody who could
    # act, and emitted no `AttackRolled` at all. Traced on `p5910`, whose
    # printed trigger is *"an enemy hits you with a melee attack"*: **33
    # swings in one provocation, 0 of them rolled at the caster**, and the
    # one aimed there had `alive=False, can_act=False`.
    #
    # **Here and not in that loop, which is the whole of why this is a pass
    # of its own.** Substituting a living attacker up there fixed `p5910`
    # and four others and broke `f2470` -- a pinned verdict -- because the
    # extra attack shifts the die stream and the class-attack pass then
    # stops landing the critical that row needs. Measured: `f2470`'s caster
    # finished `alive=False`, and 1 critical landed per seed on a monster
    # ability rather than on a class power.
    #
    # So every pass above sees exactly the board it saw before, and this
    # runs only if none of them fired the row. #1149.
    standing = next((f for f in foes if alive(world, f)), None)
    if standing is not None and standing != foes[0] and alive(world, caster):
        _swing_from_reach(world, standing, caster, basic(standing))
        if probe():
            return True

    # Shoved about. "When you are pushed, pulled or slid" and "when an enemy
    # knocks you prone" are printed triggers, and a harness that only swings
    # and walks produces neither -- so the rows reported UNUSED while being
    # perfectly correct.
    shove = Cast(world=world, me=foes[0], ref="audit:provoke")
    shove.target = caster
    for move in (shove.push, shove.pull, shove.slide):
        move(2, on=caster)
        if probe():
            return True
    shove.prone(on=caster)
    if probe():
        return True
    # **The prone pose is sticky, and clearing it here is a NET LOSS.** Every
    # pass below inherits it, so a row whose printed answer to being hurt is
    # a shift or a move meets a prone caster and returns False -- measured on
    # `i3441p1`, `c.shift(3)` False 48 of 48 with 45-48 routes available and
    # `Conditions == {prone}` on all 48, and popping the condition here turns
    # that row green.
    #
    # It was tried, swept at corpus scale, and reverted: **it heals that one
    # row and breaks three** -- `m2890a3`, `m2908a3` and `m5332a6`, each
    # bisected to this change and each firing again the moment it is taken
    # out. The reason is that prone is not only a condition to answer, it
    # **grants combat advantage**, so "hit by an enemy that has combat
    # advantage against it" and "attacks it while flanking" are printed
    # triggers the pose is quietly satisfying for somebody else.
    #
    # So a clear here has to be **gated on the row**, the way the poses above
    # are gated on their own printed text, rather than applied to every row.
    # Until then the pose stands, which is the arrangement 1 row prefers and
    # 3 rows require. #1411.

    # A point of damage of each printed type, dealt by an enemy. "When you
    # take cold damage", "the first time you take fire damage each round"
    # and the whole family of resistances and answers are printed triggers,
    # and **every blow this harness strikes is an untyped melee basic** --
    # so not one of them had ever been asked. One point rather than a
    # blow, because the trigger is the type and not the number, and a real
    # hit here would drop the caster before the passes below.
    for kind in DamageType:
        if kind is DamageType.UNTYPED:
            continue
        hurt = caster_health.hp if caster_health is not None else 0
        world.damage(foes[0], caster, 1, kind)
        # And straight back. Eleven types is eleven points, which is most
        # of a level 1 caster already bloodied on purpose -- so the loop
        # would kill the creature the passes below are about.
        if caster_health is not None:
            caster_health.hp = hurt
        if probe():
            return True

    # **And a point to the caster's MASTER**, for the rows whose printed
    # trigger is that somebody else is hurt. `#1356`'s `m4885a3` is the
    # case -- *"the master takes damage"* -- and every blow this harness
    # strikes lands on the caster, so `ev.target == owner` was false on
    # every event it has ever produced.
    #
    # One point and straight back, exactly as the loop above does and for
    # the same reason: the trigger is *that* damage happened and not how
    # much, and a real blow would drop a creature the passes below are
    # about. Measured: damaging the master makes `m4885a3`'s own
    # predicate answer True.
    #
    # Gated on the row, so the board is not perturbed for the corpus --
    # 14 damage-triggered rows read a master or an owner.
    if _wants_a_hurt_master(ref):
        from combat_engine.engine.types import Relation as _Rel

        for owner in sorted(world.relations.sources(_Rel.MASTER_OF,
                                                    caster)):
            held = world.get(owner, Health)
            if held is None or held.hp <= 0:
                continue
            was_hp = held.hp
            world.damage(foes[0], owner, 1, DamageType.FIRE)
            held.hp = was_hp
            if probe():
                return True

    # **A typed attack, not typed damage.** The loop above deals a point of
    # each type and emits `DamageApplied`; thirty-eight never-usable rows are
    # waiting on a `Hit` that *carries the keyword*, and every one of their
    # predicates reads `Keyword.X in p.keywords` of the power that landed --
    # not the damage it dealt. So no amount of typed damage reaches them, and
    # a typed weapon would not either: `Weapon.dtype` colours the damage and
    # leaves the power's keyword list alone. The harness has to use a row that
    # *has* the keyword, which the caster usually already knows -- a wizard
    # holding a cold at-will was never asked to cast it.
    #
    # Both directions, because five of the thirty-eight are monsters printing
    # "is hit by a cold attack" rather than "you hit with one".
    # **Everybody back on their feet first, and the guard reads both
    # creatures.** By this point the class-swing pass above has killed
    # `foes[0]`, and this loop guarded only `at` -- the *target*. So the
    # caster-side arm was skipped (its target was the corpse) and the
    # surviving arm swung **from** the corpse, which means the pass did
    # nothing for every row it exists for.
    #
    # Measured: inserting the revive turns `i2694p1`, `i1861p1` and
    # `i1510p1` from NEVER to firing with real events, and 6 of 8 more
    # sampled from the same family fire too. Population: 34 NEVER rows whose
    # trigger names a damage type, 30 of them heroic feat or item.
    #
    # The repair is the one 100 lines above, which does the same revive plus
    # the same manual caster restore and carries a comment about this same
    # bug; four other sites in this function already reach for it.
    # `_revive_everyone` will not touch the caster, by construction, so the
    # caster's own hit points are put back the way that pass puts them back.
    # #1411.
    for kw in _typed_wanted(ref):
        for who, at in ((caster, foes[0]), (foes[0], caster)):
            # **Revived before EACH direction, not once before the loop,
            # because this loop's own first direction kills the attacker
            # its second one needs.** `#1691`.
            #
            # The revive used to sit above `for kw`, which is the repair
            # `#1411` made for the *class-swing* pass further up -- and it
            # is not enough here. The outward direction swings the
            # caster's own typed rows at `foes[0]`; a level-11 controller
            # hitting a minion takes it from 33 hit points to **-35**, and
            # the inward direction -- the only one that can aim damage at
            # the caster -- is then skipped as unposable. Measured on
            # `m442a5`, whose printed trigger is *"a lightning effect
            # deals damage to the m442"*: the swing that would provoke it
            # (`p2848` from `foes[0]`) **hits** when posed, and the pass
            # never gets to pose it.
            #
            # Which is the same fault `#1411` names one pass up, recurring
            # *inside* the loop it fixed. The guard reads both creatures
            # and still cannot help: by the time it runs, one of them is a
            # corpse this loop made.
            _revive_everyone(world, caster)
            if caster_health is not None and caster_health.hp <= 0:
                caster_health.hp = was
            if not alive(world, at) or not alive(world, who):
                continue
            for other in _typed_rows(world, who, ref, kw):
                known = world.get(who, Powers)
                lent = known is not None and other not in known.all
                if lent:
                    known.known.append(other)
                _swing_from_reach(world, who, at, other)
                hit = probe()
                if lent:
                    with contextlib.suppress(ValueError):
                        known.known.remove(other)
                if hit:
                    return True

    # A burst or a blast of its own. "When the m5027 hits with a close or
    # area attack" is a common enough shape, and a harness that only ever
    # swings a basic can never produce one.
    #
    # Both directions, for the same reason the basic pass runs both ways:
    # "when an enemy hits you with a close or area attack" is a printed
    # trigger too, and the caster's own bursts can never satisfy it.
    for other in _area_rows(world, caster, ref):
        _use(world, caster, other, spend=False)
        if probe():
            return True
    for other in _area_rows(world, foes[0], ref):
        _use(world, foes[0], other, spend=False)
        if probe():
            return True
    # **The same three corrections the walk pass below already carries**,
    # which this loop never got. `#1337` records all of them for the walk:
    #
    # * `foes[:2]` is "the wrong two" -- these clauses are about a square
    #   being left *beside something the caster owns*, so the candidates
    #   are ordered by whether the foe starts adjacent to the caster or an
    #   ally, and the slice is taken after the sort rather than before it;
    # * the shift has to be on the foe's **own turn**, because the
    #   commonest predicate in the family asks `world.turn == ev.actor`
    #   -- 49 content predicates do;
    # * and the foe goes **back once the foe is done**, so the board every
    #   later pass measures from is the board it started with.
    #
    # **The third one was written as a restore between *attempts* and that
    # cost two rows.** `_back_to` is itself movement, so restoring after
    # every candidate square runs it up to eight times a foe and the churn
    # reaches every later pass: `f2271` ("you use p10439") and `m115787a4`
    # ("an enemy enters a square adjacent to it") both fire with one
    # trailing restore and are silent with a restore between attempts.
    # Measured against the pre-commit board -- 14 rows gained either way,
    # 5 lost with the inner restore and 3 without it.
    _ours_s = [caster, *_allies_of(world, caster)]
    _beside_s = {
        f for f in foes
        for o in _ours_s
        if (po := world.get(o, Position)) is not None
        and (pf := world.get(f, Position)) is not None
        and max(abs(po.square[0] - pf.square[0]),
                abs(po.square[1] - pf.square[1])) <= 1
    }
    # **Every foe, not a slice, and that is not an oversight.** Ordering
    # adjacent-first is right for a square being *left* and wrong for one
    # being *entered*: `m5067a2` reads "an enemy enters a square adjacent
    # to it", and a foe that is already adjacent cannot enter one. Slicing
    # to the adjacent three took its firing verdict away -- caught by a
    # `--sample 1500` diff, 30 never-usable against 31, one row.
    #
    # So the sort still puts the adjacent ones first, because they are the
    # commoner case and the loop returns on the first hit, and the distant
    # ones still get their turn.
    for foe in sorted(foes, key=lambda f: (f not in _beside_s, f)):
        if not alive(world, foe):
            continue
        _seat = world.get(foe, Position)
        if _seat is None:
            continue
        _was_sq = _seat.square
        _was_turn = world.turn
        world.turn = foe
        try:
            for sq in sorted(world.reachable_squares(foe, 1)):
                shift(world, foe, sq)
                if probe():
                    return True
        finally:
            world.turn = _was_turn
            _back_to(world, foe, _was_sq)

    # **A walk, which this board had never once produced.** The loop above
    # shifts, and a shift is the one kind of movement half these triggers
    # print themselves to exclude: *"an adjacent enemy marked by you moves
    # **without shifting**"*, *"an enemy leaves a square adjacent to your
    # spirit companion"*. Both kinds emit `MoveStart`, so the event class
    # says nothing -- the difference is `MoveStart.kind_`, `'shift'` against
    # `'walk'`, and **only a walk opens an `OpportunityWindow`**. Measured
    # on `p12865`'s own board: a shift emits `MoveStart(kind_='shift')` and
    # no window; a walk emits `MoveStart(kind_='walk')` and one.
    #
    # So a dozen rows reading the movement events were being provoked with
    # the single kind of movement their own clause rules out, and reported
    # UNUSED for it. Grouping by event class hid this for as long as it
    # lasted: `--never` counted them under `MoveStart`, which the board was
    # emitting all along.
    #
    # Gated on the declared trigger, like `_rolls_checks` and
    # `_rolls_saves`, so a row that never mentions moving pays nothing --
    # this is 15-odd walks a foe and `audit.py`'s runtime is the one number
    # in the repo documented as un-tunable.
    #
    # **Put back between attempts**, which the shift loop above does not
    # need to be: a walk is up to two squares and compounding them marches
    # a foe off the caster's side of the board, so the later passes --
    # every one of which reaches for `foes[0]` -- would be posing against a
    # creature that had wandered out of reach. #1337.
    _walk_wants = {
        t.event.__name__ for t in (getattr(get(ref), "triggers", None) or ())
    } & _WALK_EVENTS
    if _walk_wants:
        # **Which foe walks is the whole pass, and `foes[:2]` was the wrong
        # two.** These clauses are about a square being *left*, and the
        # square they mean is one adjacent to something the caster owns --
        # *"adjacent to your spirit companion"*, *"an adjacent enemy".* On
        # `p12865`'s board the companion stands at (5,9), the only foe
        # beside it is the third in ref order, and a flat `foes[:2]` took
        # the first two and walked them around the far side of the caster.
        # The pass ran, 30 walks happened, and not one of them left a
        # square the row cared about.
        #
        # So the candidates are ordered by whether the foe starts adjacent
        # to the caster or to one of its allies -- the companion is an ally
        # -- and the slice is taken after the sort rather than before it.
        _ours = [caster, *(_allies_of(world, caster))]
        _beside = {
            f for f in foes
            for o in _ours
            if (po := world.get(o, Position)) is not None
            and (pf := world.get(f, Position)) is not None
            and max(abs(po.square[0] - pf.square[0]),
                    abs(po.square[1] - pf.square[1])) <= 1
        }
        _walkers = sorted(foes, key=lambda f: (f not in _beside, f))[:3]
        for foe in _walkers:
            if not alive(world, foe):
                continue
            _home = world.get(foe, Position)
            if _home is None:
                continue
            _was = _home.square
            # **Only the squares that change who this foe stands beside.**
            # Every clause in this group is about adjacency moving -- a
            # square *left*, a square *entered*, an enemy that *moves
            # away* -- so a walk ending with the same neighbours is a walk
            # none of them can see. Unpruned this probed ~25 squares a foe
            # and `probe()` is the expensive call in the pass, not `walk`.
            _mine = {
                o for o in _ours
                if world.get(o, Position) is not None
            }

            def _beside_now(sq: tuple[int, int], mine: set[int] = _mine) -> frozenset[int]:
                return frozenset(
                    o for o in mine
                    if (po := world.get(o, Position)) is not None
                    and max(abs(po.square[0] - sq[0]),
                            abs(po.square[1] - sq[1])) <= 1
                )

            _start = _beside_now(_was)
            # **And it has to be the foe's OWN turn.** The commonest
            # predicate in this group reads *"an adjacent enemy marked by
            # you moves without shifting **on its turn**"*, and it asks
            # `world.turn == ev.actor` -- 49 content predicates do. The
            # board sets `world.turn = caster` once at setup and no pass
            # below ever moves it, so every walk this loop produced was a
            # walk on the *caster's* turn and the clause was false by its
            # last conjunct, however perfectly the first four were posed.
            #
            # Measured on the three battlemind stances, parent laid and a
            # marked foe walking: 0 of 3 fire with the turn as it was, 3 of
            # 3 with it set to the walker, same squares and same seeds.
            #
            # Put back in a `finally`, for the reason `_ends_a_turn_at`
            # records: every pass after this one needs the caster's turn to
            # be current, and leaving it elsewhere refuses their actions
            # rather than this one's.
            _turn_was = world.turn
            world.turn = foe
            try:
                for sq in sorted(world.reachable_squares(foe, 2)):
                    if _beside_now(sq) == _start:
                        continue
                    if walk(world, foe, [sq]) and probe():
                        return True
                    place(world, foe, _was)
                # **And once from beside the caster**, because half these
                # clauses say *"an **adjacent** enemy ... moves"* and the
                # adjacency is read at `MoveStart` -- which is to say where
                # the foe **starts**, not where it ends. The loop above
                # walks each foe from wherever the board left it, so that
                # conjunct was satisfied only by luck, and an earlier pass
                # killing whichever foe happened to stand beside the caster
                # removed the luck for every row behind it.
                #
                # Measured on `p2623b` with the stance up and the turn set:
                # foes 3 and 5 are alive and marked and **neither is
                # adjacent**, so every square they can reach keeps the same
                # neighbours and the prune above skips all of them -- the
                # pass runs, walks nobody who matters, and the row reports
                # unusable.
                #
                # `_stand_off(.., 1)` is the same helper the displaced legs
                # use, and `_back_to` puts the foe home whether or not the
                # row fired -- the loop above is careful about that for the
                # reason #1337 records, and this inherits it.
                if not _beside_now(_was) and _stand_off(world, caster, foe, 1):
                    _near = world.get(foe, Position)
                    _from = _near.square if _near is not None else _was
                    for sq in sorted(world.reachable_squares(foe, 2)):
                        if sq == _from:
                            continue
                        if walk(world, foe, [sq]) and probe():
                            return True
                        place(world, foe, _from)
                    _back_to(world, foe, _was)
            finally:
                world.turn = _turn_was

    # **A charge, which nothing on this board had ever run.** 29 rows print
    # a trigger about charging -- *"you hit a creature with a charge
    # attack"*, *"you charge an enemy"*, *"an ally within 10 squares of you
    # charges a creature"* -- and every one of them reported UNUSED. A
    # charge is not a walk plus a swing as far as a row is concerned: the
    # flag is what puts `charge` on the attack events and in both modifier
    # contexts, which is what every charge rider reads.
    #
    # `Cast.charge_at` keeps the rules of a charge, and the board's foes start
    # beside, so `_room_to_charge` steps the runner back first. #2389.
    #
    # **Gated on the trigger TEXT, not the event class**, and that is the
    # cost decision rather than a shortcut: these rows trigger on `Hit` and
    # `AttackDeclared`, which thousands of rows declare, so an event gate
    # would pay for the pass across the corpus to serve 29 rows. The same
    # reasoning `_typed_wanted` already records for damage keywords. #1339.
    _charge_row = get(ref)
    if "charg" in ((_charge_row.trigger or "") if _charge_row else "").lower():
        _mates_c = [a for a in _allies_of(world, caster) if a != caster]
        _runs = [(caster, foes[0])]
        if _mates_c:
            _runs.append((_mates_c[0], foes[0]))
        _runs.append((foes[0], caster))
        # **A loaded face, because three of these rows trigger on the
        # charge *landing*.** "You hit a creature with a charge attack" is
        # a `Hit` with `charge=True` on it, and an unloaded charge misses
        # as often as not -- so `p14145`, `p14312` and `p16402` reported
        # UNUSED while the pass that exists for them ran every time and
        # produced `MoveStart`, a miss, and nothing to answer.
        #
        # Measured: a hand charge at a loaded 20 fires all three. 20 first
        # and 3 second, because one row of the family triggers on the miss
        # instead, and `_rolls_saves` gives both faces for the same reason.
        _was_face = getattr(world.rng, "loaded", None)
        try:
            for _runner, _victim in _runs:
                _revive_everyone(world, caster)
                # **Back in the saddle, and the passes above are why.**
                # `#1356`. The board seats the rider on its mount, and
                # `movement.step` carries it faithfully through every
                # push, pull and slide -- measured, eight carries in a
                # row. Then the **shift** pass moves the rider and the
                # mount independently, as it must, and they end up one
                # square apart with no pass restoring them before this
                # one.
                #
                # `m5319a3`'s clause is *"the rider makes a basic attack
                # against the target of the charge"*, so a rider one
                # square off the saddle is out of melee reach of a victim
                # the mount's own footprint reaches, and
                # `c.basic(who=rider, ...)` returned False on all 48
                # attempts. That is what `#1356` was looking for in
                # leftover displacement: not displacement, a dismounted
                # rider.
                _reseat_rider(world, _runner)
                if not alive(world, _runner) or not alive(world, _victim):
                    continue
                # **The natural roll first, then the loaded faces.** A
                # loaded 20 is a *critical*, so on the foe-charges-caster
                # run it can drop the caster before it can answer
                # anything -- `i3015p1` and `p4875` both trigger on being
                # charged and both stopped firing when the load went in
                # (bisected to this commit). `None` leaves the die alone,
                # which is the arrangement they had.
                for _face in (None, 20, 3):
                    world.rng.loaded = _face
                    _room_to_charge(world, _runner, _victim)
                    Cast(
                        world=world, me=_runner, ref="audit:charge"
                    ).charge_at(_victim)
                    if probe():
                        return True
        finally:
            if _was_face is None:
                if hasattr(world.rng, "loaded"):
                    world.rng.loaded = None
            else:
                world.rng.loaded = _was_face

    # **"It charges whoever did that"**: the doer has to stand off, and every pass above
    # has its foes beside the user. So room first, and then the deed, by hand. #2389.
    if _charge_row is not None and _charges_who_did_it(_charge_row):
        from combat_engine.engine import Health
        from combat_engine.engine.types import DamageType as _Dtype
        from combat_engine.engine.types import Defense as _Def

        _friends = [a for a in _allies_of(world, caster) if a != caster]

        def _hurt(by: int, whom: int) -> None:
            """One hit, at range, that leaves its victim bloodied and standing."""
            health = world.need(whom, Health)
            health.hp = health.max_hp
            doer = Cast(world=world, me=by, ref="rba")
            doer.attack(60, _Def.AC, on=whom)
            doer.flat(max(1, health.hp - health.max_hp // 2), on=whom)
            doer.flat(1, dtype=_Dtype.PSYCHIC, on=whom)

        for foe in foes:
            _deeds: list[Callable[[], object]] = [
                lambda f=foe, w=w: _hurt(f, w) for w in (caster, *_friends)]
            _deeds += [lambda f=foe, w=w: _hurt(w, f) for w in (caster, *_friends)]
            _deeds += [lambda f=foe, w=w: (_room_to_charge(world, w, f),
                                           Cast(world=world, me=w, ref="audit:room").charge_at(f))
                       for w in _friends]
            for deed in _deeds:
                _revive_everyone(world, caster)
                if not alive(world, foe) or not _room_to_charge(world, caster, foe):
                    continue
                deed()
                if probe():
                    return True

    # An opportunity attack, swung by hand in both directions. Walking out
    # of reach opens the window and nothing comes of it: the engine never
    # decides what goes into one -- a policy does, and this board installs
    # none, which is why `m3014a2` is on `KNOWN_SILENT`. "When it makes an
    # opportunity attack" and "when one is made against it" are printed
    # triggers on a dozen rows, every one of which reported UNUSED.
    # **An ally swings one too**, which neither direction above can produce.
    # 1,100-odd rows print a trigger about somebody *else's* attack, and the
    # pair below is caster-and-foe only -- so *"an ally hits with an
    # attack"* was never true on this board and `i1104p1` reported UNUSED
    # for its whole life. The same shape as the ally killing blow further
    # down and found by the same route: #1149's four rows, re-audited after
    # that pass landed, left three still never offered.
    #
    # An ally against `foes[0]` specifically, for that pass's stated reason:
    # it is the creature the class features were aimed at.
    _mates = [a for a in _allies_of(world, caster) if a != caster]
    _pairs = [(caster, foes[0]), (foes[0], caster)]
    if _mates:
        _pairs.append((_mates[0], foes[0]))
    for attacker, target in _pairs:
        if not alive(world, target) or not alive(world, attacker):
            continue
        _swing_from_reach(
            world, attacker, target, basic(attacker), opportunity=True,
        )
        if probe():
            return True

    # Somebody goes down. Several rows trigger on a creature dropping --
    # a leader's rally, the warlock's pact boons -- and attacking and
    # walking about can never produce one, so the harness had no way to
    # reach them and reported every one of them unusable.

    # foes[0] included: it is the one the class features were aimed at,
    # so it is the cursed / quarried / marked one, and leaving it out of
    # the killing meant no row triggering on that ever fired.
    # The caster last, and only if nothing else worked: a death throe
    # triggers on its own downfall, and a harness that only ever kills
    # other people can never reach one. Three such rows were written and
    # none had ever been exercised.
    # **And an ALLY swings one**, which the pass above structurally cannot
    # produce: `killer` there is the caster, or `foes[0]` when the caster
    # is itself the victim, so `Dropped.source` is never somebody on the
    # caster's own side. #1149.
    #
    # 26 rows print *"an ally you can see reduces a creature to 0 hit
    # points"* and every one of them fired only when an ally happened to
    # land a killing blow during one of the other passes -- **20 of the 26
    # passed that way**, which is board luck rather than coverage. `#1135`
    # reordered the chargen draw, which changed the party's feats and so
    # their damage, and **four** rows changed bucket with their bodies
    # untouched: `i2838p1` went silent, and `p5002`, `p5910` and `i1104p1`
    # went from quiet-for-a-recorded-reason to never-offered.
    #
    # Everybody is revived first, for the same reason the caster's own
    # death throe needs it: by this point the loop above has killed the
    # whole board, so there is nobody left for an ally to be and nobody
    # left to kill.
    # **A kill through a WEAPON attack, for the rows that read which one.**
    # `#1204`. Every kill in this family is `world.damage(...)`, which
    # stamps no weapon, so `Dropped.weapon` -- set in `resolve` off
    # `AttackResult.weapon` -- was empty on every `Dropped` this harness
    # has ever produced. A row whose printed Trigger narrows to *being
    # dropped by a weapon attack* read correctly, refused correctly and
    # came out UNUSED.
    #
    # The victim is taken to 1 first and then struck, because a basic
    # attack does not reliably kill a foe at full health and the pose is
    # about **how** it dies rather than about the damage.
    #
    # **Gated on the row, which is the shape this file keeps arriving at.**
    # Three rows read it -- `m6518a1` (never), `f3606` (silent),
    # `m4197a2` (fires, and on borrowed evidence by the issue's own
    # account). An ungated pass would swing a real attack for all 23,896
    # and shift the die stream for every pass after it, which is `#1266`'s
    # complaint about this very function.
    #
    # **And the CASTER is usually the wrong creature to swing it**, which
    # is the half that made the pass above worthless on the row it was
    # written for. `_swung_weapon` returns `""` unless the swinging row
    # carries `Keyword.WEAPON`, and a monster's basic is one of its own
    # abilities -- `m6518a0` is keyworded `NECROTIC`, so the swing stamped
    # nothing and `m6518a1` stayed UNUSED with the pass in place. Traced
    # on that row: three calls into `_swung_weapon`, every one declaring
    # `m6518a0` and returning `""`.
    #
    # So the swinger is whoever on this board can actually stamp one, and
    # the caster is merely first in that list so a character board behaves
    # exactly as it did. The party the board already builds is where they
    # come from -- `m6518a1`'s board stands a cleric and a fighter with
    # weapons in hand, and the fighter's `mba` is `MELEE|WEAPON`.
    #
    # The victim is NOT moved, and the attacker is: these triggers are
    # about a creature going down *near the caster* (a close burst on
    # `m6518a1`), so dragging the victim into the swinger's reach can take
    # it out of the clause's range. `_swing_from_reach` steps the attacker
    # in and puts it back, which is the direction that leaves the pose
    # intact.
    if _wants_a_weapon_drop(ref):
        swingers = [who for who in (caster, *foes, *_allies_of(world, caster))
                    if _can_stamp_a_weapon(world, who, basic(who))]
        for swinger in swingers:
            for victim in (*foes, *_allies_of(world, caster), caster):
                if victim == swinger:
                    continue
                health = world.get(victim, Health)
                if health is None or health.hp <= 0:
                    continue
                health.hp = 1
                _swing_from_reach(world, swinger, victim, basic(swinger))
                if probe():
                    return True

    mates = [a for a in _allies_of(world, caster) if a != caster]
    if mates:
        _revive_everyone(world, caster)
        for victim in foes:
            health = world.get(victim, Health)
            if health is None or health.hp <= 0:
                continue
            world.damage(mates[0], victim, health.hp + health.max_hp)
            if probe():
                return True

    for victim in (*foes, *_allies_of(world, caster), caster):
        if victim == caster:
            # Put everybody else back on their feet first. A death throe is
            # an attack on whoever is still standing, and by this point the
            # harness has killed all of them -- so the burst declared
            # against an empty board and looked like a row that does
            # nothing. Three level-4 rows and one at level 3 failed this way.
            _revive_everyone(world, caster)
        health = world.get(victim, Health)
        if health is None or health.hp <= 0:
            continue
        # A foe swings the killing blow, not the caster. Killing the caster
        # *with the caster* made `source` itself, so "an enemy reduces you
        # to 0 hit points" -- a printed trigger on several rows -- could
        # never be true, and the row reported UNUSED as though it were
        # unwritable rather than unasked.
        # **An enemy swings it whenever the victim is on the caster's side**,
        # not only when the victim *is* the caster. This read
        # `foes[0] if victim == caster else caster`, so an ally was always
        # killed by the caster -- and *"an enemy reduces an ally to 0 hit
        # points"* is a printed trigger that could therefore never be true.
        # `p5002` reported UNUSED for its whole life on exactly that.
        #
        # The direction matters because `Dropped.source` is what these rows
        # read, and the caster killing its own ally is the one arrangement
        # the printed sentence excludes. #1149.
        friendly = victim == caster or victim in _allies_of(world, caster)
        killer = foes[0] if friendly else caster
        world.damage(killer, victim, health.hp + health.max_hp)
        if probe():
            return True

    # **The three arrangements below run LAST, and the placement is the
    # whole of what keeps them honest.** Each perturbs the board in a way
    # the plainer passes cannot undo: `_starts_a_turn_held` emits a
    # `TurnStart`, `_an_ally_attacks` swings real attacks and revives the
    # fallen between arrangements, `_hit_against_a_defence` lends a foe a
    # row and swings it. None of that is reversible the way a walk or a
    # shift is.
    #
    # They sat above `_does_the_ordinary_things` when written, and the wide
    # sweep at `77fda14f` is what found the cost: **10 rows went from
    # firing to SILENT and 11 more into UNUSED**, none of them anything to
    # do with the clauses these passes exist for. Three `--sample 700`
    # runs had each reported 0 raise and 0 newly silent, so only the corpus
    # could catch it.
    #
    # The pass at the bottom of the basic loop already records this rule
    # for the same reason -- "every pass above sees exactly the board it
    # saw before, and this runs only if none of them fired the row" -- and
    # `f2470` is the row that taught it. This is that rule applied to three
    # new passes rather than learnt a third time.
    #
    # It also keeps the ordering `_attempts` argues for: a row that can
    # show itself on the plainest provocation must never be credited by a
    # more elaborate one.
    # **The pairs the basic loop could not play, replayed on a board where
    # everybody is standing.** `foes` is filtered for life once at the top
    # and `foes[0]` is read at 35 sites, so an earlier pass killing it took
    # every pair naming it -- as attacker *and* as target -- and the ally
    # pairs are the ones that never happen. "An enemy hits your ally"
    # reported UNUSED for nine bard rows while the pass meant to produce it
    # ran every time. #1353.
    #
    # **Revived rather than substituted**, which is the correction the wide
    # sweep forced and is better than what it replaces for two separate
    # reasons:
    #
    # * substituting inside the loop shifts the die stream every later pass
    #   draws from -- 8 rows lost their verdict to that, see the loop;
    # * and a foe substituted into an **ally** slot changes what the pair
    #   means. `(foes[0], mate)` is "an enemy hits your ally"; with a dead
    #   `mate` replaced by a foe it becomes "an enemy hits an enemy", which
    #   is a different printed trigger and would have credited the wrong
    #   rows.
    #
    # Reviving asks the original question on a board that can answer it,
    # and costs nothing anywhere else because this runs only if no pass
    # above fired the row.
    #
    # **Three arrangements have been swept at corpus scale and this is the
    # best of them.** Do not re-litigate it from a narrow run:
    #
    #     substituting in the loop, passes early   20,774 fired, 601 never
    #     deferring, passes late                   20,774 fired, 605 never
    #     deferring, passes early  (this)          20,779 fired, 601 never
    #
    # It is a **trade and not a win on every row**, which is the part worth
    # writing down. Four rows fire under the in-loop substitution and are
    # silent here -- `f1504`, `f2874`, `m5661a4`, `p16013` of the eight the
    # `7db0e5fb` sweep named -- because what the substitution was really
    # worth was *volume*: 33 swings in one provocation against a handful,
    # and those rows need a particular lucky roll rather than a particular
    # arrangement. `p11580`'s whole printed effect is turning a hit that
    # cleared by one into a miss, so only more rolls can reach it.
    #
    # Replaying substituted pairs *here* was tried and bought none of the
    # four back, so the volume has to be early to help them and early is
    # what costs nine others. Net +5 rows, and the four are named so the
    # next reader knows the price rather than discovering it.
    if unplayed:
        _revive_everyone(world, caster)
        if caster_health is not None and caster_health.hp <= 0:
            caster_health.hp = was
        for attacker, target in unplayed:
            if attacker == target:
                continue
            if not alive(world, attacker) or not alive(world, target):
                continue
            _swing_from_reach(world, attacker, target, basic(attacker))
            if probe():
                return True

    # **A trap going off, which nothing on this board ever did.** `p11600`'s
    # whole printed Trigger is *"your Thievery check triggers a trap"*, and
    # until `events.TrapSprung` existed the row could not even be declared.
    # Now it can, and the board still has to produce the moment.
    #
    # Gated on the row's own printed trigger naming a trap, like the poses
    # above: arming one costs a spawn and an attack, and 23,000 rows have no
    # interest in it.
    #
    # **Last, deliberately, and measured rather than assumed.** `#1149`'s
    # lesson is that a new pass buys nothing if an earlier one already fires
    # the row -- so the targeted refs were counted with the pass here and
    # nothing else fires them, because nothing else emits `TrapSprung`. It
    # is cheap to move earlier if a row ever turns up that two passes can
    # reach.
    if laid_trap is not None:
        from combat_engine.engine import traps
        from combat_engine.engine.components import Trap

        if True:
            laid = laid_trap
            trap = world.get(laid, Trap)
            if trap is not None:
                # **Both ways it can fire, because the row may name either.**
                # `why="disable"` is the fumbled Thievery check, which is the
                # printed trigger of the row this pass was built for;
                # `why="stepped"` is a plate, which a row reading "a trap
                # attacks you" wants instead.
                #
                # The disable half is staged directly rather than by rolling
                # a check: `perform`'s branch needs the trap *found*, a
                # printed `disable_dc`, adjacency and a standard action, and
                # a pose that has to satisfy four conditions to produce one
                # event is a pose that fails silently. The event is the thing
                # under test.
                traps.fire(world, laid, caster, by=caster, why="disable")
                if probe():
                    return True
                traps.fire(world, laid, caster, by=caster, why="stepped")
                if probe():
                    return True

    # **Dead last, and the placement is the whole of what keeps it free.**
    # `#1657`: assuming beast form ends whatever shape the creature was in
    # and imposes the printed restriction on weapon and implement powers,
    # so it is the most perturbing thing in this function. Run earlier --
    # between the opportunity pass and the ordinary provocations, which is
    # where the first draft put it -- it moved two rows from *silent* to
    # *never*, because the restriction refused them before anything else
    # had tried. Here nothing reaches it that has not already failed every
    # cheaper arrangement, and it is gated on the row's own source reading
    # `in_beast_form` on top of that.
    _free_the_immediate(world, caster)
    if _the_caster_assumes_a_form(world, caster, ref, cursor):
        return True


    return _fired(world, ref, cursor)



@lru_cache(maxsize=1)
def _specs() -> dict[str, str]:
    """Every row's printed card, by ref, out of whichever table holds it.

    Asked of the schema rather than from a list of table names, because the
    list grows whenever an importer lands -- the root `CLAUDE.md` records a
    reader that diffed eleven spec tables when there were fifteen. Every
    table carrying both a `ref` and a `spec` column is one of them.
    """
    from combat_engine.db import game

    con = game()
    out: dict[str, str] = {}
    for (table,) in con.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table'"
    ).fetchall():
        columns = {row[1] for row in con.execute(f"PRAGMA table_info({table})")}
        if not {"ref", "spec"} <= columns:
            continue
        for ref, spec in con.execute(
            f"SELECT ref, spec FROM {table} WHERE spec IS NOT NULL"
        ):
            out.setdefault(ref, spec)
    return out


def _spec_of(ref: str) -> str:
    """The printed card for this ref, or "" for one with none."""
    return _specs().get(ref, "")


#: What a body says to say it is about a trap. Read as source text, which is
#: what `--calls` already does and the one thing the sanitiser cannot touch.
_TRAP_CALLS = ("c.spring_trap(", "c.is_trap(", "is_trap(", ", Trap)",
               "c.disable_trap(")


def _wants_a_trap(ref: str) -> bool:
    """Might this row be about a trap -- by its card or by its body?

    Gated like the other poses, and for their reason: arming one costs a
    spawn, and almost no row wants it.

    **The spec alone was wrong twice, in opposite directions.** First it read
    only the printed `trigger`, which missed `m1523a3` -- its trigger is
    *"when an enemy moves"* and the trap is in its **effect**. Widened to the
    whole card that caught it: 8 rows by trigger, 70 by spec, of 23,881.

    **Then the names rule defeated the widened version.** `m1526a5` is the
    same printed card as `m1523a3` and its spec reads *"the m1526 triggers a
    m1526 it is aware of"*: the trap's printed name happened to be the
    creature's own, so `scripts/spec.py` replaced it with a ref and the word
    "trap" is simply not in the text. A keyword gate over sanitised prose
    cannot see a row whose subject was a name.

    So the body is asked as well, by the calls it makes -- which is what
    `--calls` does, and the one signal sanitising cannot reach. A row
    *responding* to a trap still needs the card half, because its body names
    no trap verb at all.
    """
    text = (_spec_of(ref) or "").lower()
    if "trap" in text or "hazard" in text:
        return True
    declared = get(ref)
    body = getattr(declared, "body", None) if declared is not None else None
    if body is None:
        return False
    try:
        source = inspect.getsource(body)
    except (OSError, TypeError):
        return False
    return any(call in source for call in _TRAP_CALLS)


def _pose_a_trap(world: World, caster: int, ref: str) -> int | None:
    """Put a found trap on the floor beside the caster, or None.

    Returns the entity so the provocation further down fires *this* trap
    rather than arming a second one -- one pose, one trap, which is also
    what keeps `m1523a3`'s "a trap it is aware of" pointing at something the
    movement passes have already had a chance to walk onto.

    **Find-or-arm, and called from `_pose` as well, which is `#1402`.**
    This had exactly one call site, at the top of `_provoke` -- and
    `_provoke` is never entered for a row that already fires through its
    ordinary path. So `i1371p1` disarmed nothing on 48 boards and reported
    SILENT, its first guard walking `world.each(Trap)` and finding an empty
    floor. Measured: `_pose_a_trap` called **0** times on that ref's whole
    audit.

    It is a pose, not a provocation -- the row needs a *thing on the
    board*, like `_hand_it_the_weapon` -- so it belongs with the poses and
    is now called there. The `_provoke` call stays and finds the trap this
    one laid, because arming a second would give `m1523a3` two to be aware
    of.

    **And nothing that asks about taking a trap out of action could fire**,
    which is the half worth more than one row: `actions.py`'s own `disable`
    branch, with `traps.disable` behind it, is the engine's standard action
    for it.
    """
    if not _wants_a_trap(ref):
        return None
    from combat_engine.content.terrain import arm
    from combat_engine.engine.components import Position as _Pos
    from combat_engine.engine.components import Trap as _Trap

    # Already posed this board. Returned rather than re-armed: two traps
    # beside one caster is not a board any card describes, and
    # `m1523a3`'s "a trap it is aware of" would have a choice to make.
    #
    # **Stashed on the world, not recognised by ref.** The first version
    # matched `Trap.ref == "audit:trap"` -- the string `arm` is *called*
    # with -- and that is not what lands in the component: `arm` reads a
    # printed row and the ref comes out `t:10`. So the guard never
    # matched and the `_provoke` call armed a second trap behind the one
    # the pose had just laid. `audit_cls` above is carried the same way
    # and for the same reason.
    already = getattr(world, "audit_trap", None)
    if already is not None and world.get(already, _Trap) is not None:
        return already
    here = world.get(caster, _Pos)
    if here is None:
        return None
    laid = arm(world, (here.square[0] + 1, here.square[1]), level=5,
               ref="audit:trap")
    trap = world.get(laid, _Trap)
    if trap is None:
        return None
    # The printed "aware of". `arm` leaves it hidden, which is right for a
    # board and wrong for a row that asks about a trap it knows about.
    trap.found = True
    _pose_a_countermeasure(trap)
    setattr(world, "audit_trap", laid)  # noqa: B010
    return laid


def _pose_a_countermeasure(trap) -> None:  # noqa: ANN001
    """Give the posed trap a printed way of being taken out of action.

    **The second half of `#1402`, and moving the pose alone fixed
    nothing.** With a trap on the floor beside it, `i1371p1` still
    reported SILENT: `printed_trap` draws on `attack` and `damage` being
    present and says nothing about a countermeasure, so the posed trap
    came out with `disable_skill=''` and `disable_dc=None` and every row
    that asks how to disarm one returned on its first guard. Measured:
    **130 of the 631** printed traps carry a countermeasure, so 8 in 10
    poses could not pose the question.

    The numbers come off a printed row, like every other number on this
    board -- `(skill, DC)` from the trap table, taken at the **lowest
    printed DC** at or under this level. Lowest because that poses the
    check in *both* directions: a roll can beat it and the fail-by-5 rule
    is still reachable, where a high DC poses only failure. The issue
    recorded that choice before this was written.

    `thievery` at DC 10 is what the heroic band gives. Not written here,
    read: a literal would be a second claim about the table.
    """
    if trap.disable_dc is not None and (trap.disable_skill or ""):
        return
    from combat_engine.db import game

    try:
        row = game().execute(
            "SELECT disable_skill, disable_dc FROM trap "
            "WHERE disable_dc IS NOT NULL AND disable_skill IS NOT NULL "
            "AND disable_skill != '' ORDER BY disable_dc, ref LIMIT 1"
        ).fetchone()
    except Exception:            # no database, or a build without the table
        return
    if row is None:
        return
    trap.disable_skill, trap.disable_dc = row[0], row[1]


def _wants_expended(ref: str) -> bool:
    """Does this row read what the caster has already used up?

    **A wide question, and worth saying so here because it has been mistaken
    for a narrow one.** It is a substring test over a body, so it is true of
    **213 of 23,061** rows -- every row that so much as mentions the expended
    list. `#901`'s third attempt described itself as "gated on the existing
    `_wants_expended(ref)` so only these rows see it", and that premise is
    false by a factor of a hundred.

    **It would not have cost anything, though, and the first version of this
    note said it would.** Flipping the spend for all 213 and re-auditing them
    moves **0 of 213** verdicts, so gate *width* is not what made that attempt
    fail -- the pass choice was, which is the ordering constraint the issue
    recorded. Said plainly because the wrong reason is worse than no reason:
    the next reader would have widened the gate, found nothing, and distrusted
    the note.

    Use `_restores_the_resolved` when the question is about the *two* rows that
    hand back the use of whatever just resolved.
    """
    declared = REGISTRY.get(ref)
    if declared is None:
        return False
    body = _source_of(declared.body, ref)
    return "expended" in body or "restore_use" in body


def _restores_the_resolved(ref: str) -> bool:
    """Does this row hand back the use of the power whose resolution fired it?

    Two questions, both answered off the declaration rather than by matching
    prose, and together they name exactly **2 of 23,061** rows -- `i1676p1`
    and `i3271p1`:

    * the trigger is a `PowerResolved`, so **the board's own provocation is
      what produces the event**. That is what makes the spend the board's
      business rather than the row's;
    * the body restores `c.trigger.power` -- the ref the event carries --
      rather than a ref of its own, so the use that has to exist is the use
      of whatever the board just put through.

    Eight rows restore a use named by their own trigger; the other six answer
    `Bloodied`, `Dropped`, `PowerUsed`, `DamageApplied` and `Hit`, which the
    board reaches by other means and which already fire. Narrowing to the
    event class is what keeps this from becoming `_wants_expended` again.
    """
    declared = REGISTRY.get(ref)
    if declared is None:
        return False
    if not any(
        getattr(t.event, "__name__", "") == "PowerResolved"
        for t in (getattr(declared, "triggers", None) or ())
    ):
        return False
    body = _source_of(declared.body, ref)
    return bool(re.search(r"restore_use\(\s*ref\b", body)) and "trigger" in body


#: Set while provoking a row that hands back the use of whatever resolved.
#: Read by `_use`, which lifts the board's deliberate `spend=False` so that
#: there is a spent use for the row to give back.
#:
#: **The gate is confinement, not a measured necessity, and that is worth
#: being straight about.** Lifting the spend for *every* row moves 0 verdicts
#: on a 400-row sample -- and not vacuously: the provocation puts a non-at-will
#: power through `spend=False` on **113 of those 400**, so the change was
#: genuinely exercised 113 times and cost nothing. On the other 287 it is a
#: no-op by construction, because an at-will has no use to spend.
#:
#: It stays gated anyway, for one reason: 113 of 23,061 is 0.5% of the corpus,
#: and this file's own history is pose changes moving rows nobody was looking
#: at -- `#668`/`#663` are the precedent, and `#816` was reverted for costing
#: 13 newly-silent rows. A gate of 2 rows means the owed wide sweep can only
#: move 2 rows, which is checkable by reading them. An ungated flip would put
#: 0.5% of the corpus on a board nothing had swept.
#:
#: A module flag rather than a parameter threaded through six call sites
#: because `_provoke` sets it once around its own passes and the workers are
#: **processes** -- `_run_all` pools with `ProcessPoolExecutor`, so there is no
#: second row in this interpreter to see it.
_SPEND_FOR_REAL = False


def _use(world: World, who: int, ref: str, **kw: Any) -> bool:
    """`dsl.use`, with the board's `spend=False` lifted for the rows that need
    a real spend to have happened.

    **`**kw: Any` and not `**kw: object`, which is a correction rather than a
    loosening.** `dsl.use`'s keywords are typed -- `bool`, `list[int] | None`,
    `Square | None` -- and `object` is assignable to none of them, so the
    splat below reported one `invalid-argument-type` **per keyword parameter**
    of `use`. The count was therefore a function of `use`'s signature rather
    than of anything here: adding `board=` for `#980` took it from 13 to 14,
    and `types.py` refused to bless the growth -- correctly, since a baseline
    that only ever grows is not a baseline.

    `Any` is the accurate type for a pass-through splat. The return is `bool`
    because `use` returns one; `-> object` erased it, which is the same
    annotation fault this repo already has a note about.

    The board provokes with `spend=False` everywhere on purpose -- it is what
    lets a power be put through repeatedly without exhausting it. For
    `i1676p1` and `i3271p1` that deliberate choice is the thing under test:
    both read `c.trigger.power` and call `c.restore_use` on it, so with no use
    noted `powers.times(ref)` is 0, the verb returns False on exactly the
    branch that is the printed Requirement, and a correct row reports silent.

    The ordering `#901` identified is why nothing cheaper works: the clause
    needs the power **used and then spent, in that order**, and `dsl.use` is
    the only thing that does both -- `powers.note_use` lands before the
    `PowerResolved` emit. Marking it spent beforehand instead trips `use`'s
    own `usable()` gate and stops the resolution happening at all.
    """
    if _SPEND_FOR_REAL and kw.get("spend") is False:
        kw["spend"] = True
    return use(world, who, ref, **kw)


#: The damage keyword a printed trigger names, by the word the author wrote.
#: Only the ten that are damage types -- `weapon`, `martial` and the rest are
#: the `61` keyword/usage group and want a different lever.
_TYPED_TRIGGER = {
    "acid": Keyword.ACID, "cold": Keyword.COLD, "fire": Keyword.FIRE,
    "force": Keyword.FORCE, "lightning": Keyword.LIGHTNING,
    "necrotic": Keyword.NECROTIC, "poison": Keyword.POISON,
    "psychic": Keyword.PSYCHIC, "radiant": Keyword.RADIANT,
    "thunder": Keyword.THUNDER,
}


def _typed_wanted(ref: str) -> list[Keyword]:
    """Which damage keywords this row's own printed trigger names.

    **Read off `Trigger.text` rather than tried exhaustively**, and that is a
    cost decision, not a shortcut. Ten keywords in two directions is forty extra
    uses per row across 12,197 rows, and this instrument's ten minutes is the one
    number in the repo documented as un-tunable. One or two keywords is free, and
    the text is the author's own words sitting in a tracked file -- the same
    place `--never` already reads to group these.
    """
    row = get(ref)
    if row is None or not row.triggers:
        return []
    text = " ".join((t.text or "") for t in row.triggers).lower()
    return [kw for word, kw in _TYPED_TRIGGER.items()
            if re.search(rf"\b{word}\b", text)]


def _keyword_rows(world, caster: int, exclude: str, kw: Keyword) -> list[str]:  # noqa: ANN001
    """This creature's own attack rows carrying one keyword, cheapest first.

    `_area_rows`' sibling, and the same two exclusions for the same reasons: a
    triggered row cannot be used to order and the row under test must not
    provoke itself. `attack is None` as well -- an effect-only row emits no
    `Hit`, which is the whole event these callers are waiting for.
    """
    known = world.get(caster, Powers)
    if known is None:
        return []
    out = []
    for other in known.all:
        p = get(other)
        if p is None or other == exclude or p.triggers or p.attack is None:
            continue
        if kw in p.keywords:
            out.append(other)
    return out[:2]


@cache
def _wants_a_shot(ref: str) -> bool:
    """Does this row's trigger ask whether a **ranged or area** attack hit it?

    `triggers.by_ranged` is the one helper for both printed clauses -- it
    answers `kind in ("ranged", "area_burst")` -- so this gate covers the
    whole family rather than half of it.

    **Read off the trigger's predicate source, because a predicate is a
    closure and there is nothing else to read.** The same technique
    `_wanted_by_word` uses on a body. All 4,034 declared trigger predicates
    are source-readable, measured, so this is a count rather than a floor.

    **29 rows, which is not what either prior estimate said.** `by_ranged`'s
    own docstring claims 56 and `#816`'s body estimated 72 from a per-file
    grep that it correctly flagged as an upper bound. Measured per row,
    through the predicate: 29, and `by_ranged` appears in **no** row body,
    so there is no second population. 23 of the 29 already fire; the six
    that do not are what this axis is for. #816.
    """
    row = get(ref)
    if row is None or not row.triggers:
        return False
    for trig in row.triggers:
        when = getattr(trig, "when", None)
        if when is None:
            continue
        try:
            src = inspect.getsource(when)
        except (OSError, TypeError):
            continue
        if "by_ranged" in src:
            return True
    return False


@cache
def _range_lenders() -> tuple[str, ...]:
    """Declared at-will ranged or area attacks, one per class.

    `_typed_lenders`' argument applies unchanged: *"neither the caster nor
    its enemy knew a single row of the wanted keyword, so an owned-only pass
    fires none of them"*. The foe on an audit board knows `mba` and nothing
    else, so it can never make a ranged attack of its own -- which is why
    `_provoke`'s area arm measured **0** in both directions on all six
    boards #816 sampled.

    One per class for `_typed_lenders`' reason: a trigger may narrow further
    than the reach and a closure cannot be inspected to see how far.

    At-will and untriggered, also for its reasons: a daily would spend a
    resource the audit is measuring, and a triggered row cannot be used to
    order. Built once for the whole run, which matters because this is
    reached once per attempt by each row that gets this far.
    """
    found: list[tuple[int, str, str]] = []
    for ref, row in REGISTRY.items():
        if row.attack is None or row.triggers:
            continue
        if row.usage is not Usage.AT_WILL:
            continue
        reach = getattr(row, "reach", None)
        if getattr(reach, "kind", "") not in ("ranged", "area_burst"):
            continue
        found.append((row.level, row.cls, ref))
    found.sort()
    seen: set[str] = set()
    picked: list[str] = []
    for _, cls, ref in found:
        if cls in seen:
            continue
        seen.add(cls)
        picked.append(ref)
    return tuple(picked)


@cache
def _typed_lenders(kw: Keyword) -> tuple[str, ...]:
    """Declared at-will attacks carrying one damage keyword, one per class.

    **One per class, because several of these triggers narrow further than the
    keyword and the harness cannot see how far.** `wizard_b._wizard_hit_with`
    asks `p.cls == "wizard"` as well as the keyword, and a predicate is a
    closure -- there is nothing to read. Spreading the candidates across
    classes is the only way to satisfy a gate that cannot be inspected, and it
    costs a handful of uses rather than a sweep.

    At-will only, and no triggered rows: a daily would spend a resource the
    rest of the audit is measuring, and a triggered row cannot be used to order.
    """
    found: list[tuple[int, str, str]] = []
    for ref, row in REGISTRY.items():
        if row.attack is None or row.triggers or kw not in row.keywords:
            continue
        if row.usage is not Usage.AT_WILL:
            continue
        found.append((row.level, row.cls, ref))
    found.sort()
    seen: set[str] = set()
    picked: list[str] = []
    for _, cls, ref in found:
        if cls in seen:
            continue
        seen.add(cls)
        picked.append(ref)
    # **One per class and no cap beyond that.** A cap of six looked thrifty and
    # silently dropped the class the gate wanted: sorted by level then name,
    # `wizard` is last alphabetically, so `f1994`'s `p.cls == "wizard"` could
    # never be met however many cold rows existed. Ten classes at most carry a
    # given damage keyword, and this list is built once per keyword for the
    # whole run.
    return tuple(picked)


def _typed_rows(world, caster: int, exclude: str, kw: Keyword) -> list[str]:  # noqa: ANN001
    """What this creature can swing to make a typed hit -- owned first, then lent.

    Owned first because it is the realistic case and costs nothing: a wizard
    holding a cold at-will was simply never asked to cast it. **Lending is the
    half that does the work**, though -- measured across the 38 rows this pass
    exists for, neither the caster nor its enemy knew a single row of the wanted
    keyword, so an owned-only pass fires none of them.
    """
    owned = _keyword_rows(world, caster, exclude, kw)
    lent = [r for r in _typed_lenders(kw) if r != exclude and r not in owned]
    return owned + lent


def _area_rows(world, caster: int, exclude: str) -> list[str]:  # noqa: ANN001
    """This creature's own close and area attacks, cheapest first."""
    from combat_engine.engine.components import Powers

    known = world.get(caster, Powers)
    if known is None:
        return []
    out = []
    for other in known.all:
        p = get(other)
        if p is None or other == exclude or p.triggers:
            continue
        if p.reach.kind in ("close_burst", "close_blast", "area_burst"):
            out.append(other)
    return out[:2]


#: Kinds that only ever count when the row's own name is on them.
#:
#: **They cannot be taken from the window.** Every one of these fires
#: constantly for other creatures -- 37 `EffectApplied` land while a board is
#: being set up -- so crediting them positionally would hand a trait its
#: neighbours' work. They are stripped from the window and added back only by
#: `_claimed` below.
BY_NAME = {"EffectApplied", "ConditionEnded"}


def _used_inside(slice_: list | None) -> tuple[str, ...]:
    """The rows this row used, from inside its own slice.

    A row whose printed Effect is "<this creature> uses <another row>" --
    `m5527a5` is one, and 566 functions call `c.use_power` -- was credited
    with nothing, because the nested row stamps **its own** ref in
    `DamageApplied.detail` and in the label of everything it lays. So
    `"m5527a3"` did not start with `"m5527a5"` and the caller's whole content
    went unattributed. Measured on the baseline before #668: **108 of the
    1,020 silent rows call `c.use_power`**, which is the largest single
    explanation found for that set. #697.

    **The provocation cannot come in this way**, which is the property that
    makes it safe where the unbounded window of #690 was not: every
    `PowerUsed` left in the slice is *deeper* than the row's own --
    `_its_own_slice` stops at one at or above its depth -- so a sibling's or
    the harness's use is never collected.

    A row that uses another row is making a choice the card prints. Crediting
    it with the consequence is not borrowed evidence; it is the row's own
    doing, one level down.
    """
    if not slice_:
        return ()
    return tuple(
        str(getattr(e, "power", "") or "")
        for e in slice_
        if e.kind == "PowerUsed" and getattr(e, "power", "")
    )


def _dealt_by(world, refs: tuple[str, ...], cursor: int) -> bool:  # noqa: ANN001
    """Did any of `refs` deal damage in the window? See `_used_inside`."""
    if not refs:
        return False
    return any(
        str(getattr(e, "detail", "") or "").startswith(refs)
        # **Or an explicit credit**, for a feat's damage clause written into
        # the power it names: `detail` is the power's, so the feat would go
        # uncredited on the half of #550's clauses that deal damage rather
        # than lay an effect. Equality for the reason `_claimed` gives --
        # `credit` is one ref set by one block, where `detail` is free text
        # the prefix rule exists to cope with.
        or str(getattr(e, "credit", "") or "") in refs
        for e in world.bus.log[cursor:]
        if e.kind in ("DamageRolled", "DamageApplied")
    )


#: A label that is a row's ref, which is the convention `_claimed` rests on.
#: Anything else -- `deals:fire|implement|...` -- is a **keyed** label: a
#: composite key some verb reads back, carrying no ref at all.
_REF_LABEL = re.compile(r"(?:[pmifr]\d+[a-z]?\d*|(?:cf|rt):[\w-]+)")


#: A sub-option's ref is its parent's plus `s<digits>` -- `cf:shaman-f0s0`
#: is the first option of `cf:shaman-f0`, and `cf:wizard-mage-f6s5` the
#: sixth of `cf:wizard-mage-f6`. The root `CLAUDE.md` records the slug.
_SUB_OPTION = re.compile(r"(?:s\d+)+$")


def _its_own(by: str, ref: str) -> bool:
    """Was this effect laid by `ref`, or by one of `ref`'s own sub-options?

    **The second half is what makes the prefix rule sound rather than
    merely tighter.** A class feature's work is usually done by the option
    the character *chose*: `cf:shaman-f0`'s board carries ten live effects
    and every one is laid by `cf:shaman-f0s0` ... `s4`. The feature has no
    body that lays anything -- it delegates -- so crediting the parent is
    right, and **six class features reported SILENT** on a wide sweep when
    an exact `by == ref` test took that away.

    And it is still not a bare prefix, which is the bug this exists for:
    `f139` was credited for effects labelled `f1397 speed+1`, because
    `"f1397"` starts with `"f139"`. Two unrelated feats.

    The two cases are told apart by the **shape of the remainder**:

        cf:shaman-f0  + "s0"   its own sub-option   -> credit
        f139          + "7"    a different ref      -> do not

    So the remainder must be `s<digits>`, repeated for a nested option.
    Anything else -- a digit, a letter, more of a ref -- is somebody else.

    Only the **trait** path needs this. The item path below has used `by`
    exactly since `#580` and an item's second card is `i601p1`/`i601x1`,
    which is not an `s<digits>` suffix, so widening it there would buy
    nothing and risk the 23 rows its own note records.
    """
    if not by:
        return False
    if by == ref:
        return True
    if not by.startswith(ref):
        return False
    return bool(_SUB_OPTION.fullmatch(by[len(ref):]))


def _labelled(text: str, names: tuple[str, ...]) -> bool:
    """Does this label belong to one of `names`? A prefix **with a boundary**.

    The label convention is `"<ref>"` or `"<ref> <something>"` --
    `c.bonus` stamps `label or self.ref`, `half_damage` stamps
    `"<ref> (half)"`, a zone burn `"<ref> zone"` -- so a bare equality
    under-credits and a bare `startswith` **over**-credits whenever one
    ref is a prefix of another.

    That is not hypothetical and it is what this function was written for:
    `f139`'s emptied body was credited with `EffectApplied` from labels
    reading `f1397 speed+1` and `f1397 trigger`. A different feat, and
    `"f1397".startswith("f139")`. `audit.py`'s own comment two lines below
    the old test made exactly this argument about the `credit` field --
    *"Equality, not a prefix ... a prefix here would credit `f97` for
    `f974`'s clause"* -- and the label test beside it committed the error
    the comment names.

    The boundary is "the next character cannot be part of a ref". Refs
    carry letters, digits, `:` and `-` (`cf:ardent-f0`, `rt:r33-t1`,
    `m1932c0a`), so those continue a ref and anything else ends one. A
    space and an opening bracket are what the real labels use.

    Found by `#1094` widening the feat pool, which drew `f1397` onto a
    board that had never held it. So the bug is as old as the prefix rule
    and it took a draw change to show -- which is why this takes a
    boundary rather than a longer list of suffixes.

    **Measured: no working row loses credit.** Over a 500-row sample the
    counts are identical either way -- 428 of 457 fire, 0 newly silent --
    so this only removes credit nobody earned. That matters because the
    item path's note records an earlier label attempt that *"silenced 23
    working rows"*; this is the opposite direction and was checked rather
    than assumed.

    **What gates it, and the honest limit.** `audit.py --verdicts` is the
    gate: with the bare prefix it reports **12 of 13** pinned rows and with
    the boundary **13 of 13**. But it only catches this while a board
    happens to deal a ref that prefixes a pinned one -- `f1397` beside
    `f139` here -- so a future draw change could take the catch away
    without taking the bug back. Said rather than left implicit, because
    the alternative is a unit test and this tree does not have those.
    """
    for name in names:
        if not name or not text.startswith(name):
            continue
        rest = text[len(name):]
        if not rest or not (rest[0].isalnum() or rest[0] in ":-_"):
            return True
    return False


def _claimed(world, ref: str, cursor: int,  # noqa: ANN001
             also: tuple[str, ...] = (), own: list | None = None) -> set[str]:
    """The `BY_NAME` kinds this row can be shown to have caused.

    **Why these are needed at all.** `DID_SOMETHING` had `EffectExpired` and
    not `EffectApplied`, so a row was credited for an effect *ending* and not
    for laying one -- and a trait whose whole content is a standing bonus had
    to wait for its own effect to expire inside the window to count, which for
    an encounter-long modifier never happens. 153 of the 233 rows reporting
    SILENT lay a modifier, cure a condition, change the initiative order,
    write a word on a creature or hand over a row. All real, none of it
    visible.

    **Attributed by label, which is a convention this now depends on.** An
    effect's label is the ref of the row that laid it -- `c.effect`,
    `c.bonus` and `c.condition` all stamp `label or self.ref`, and
    `durations.keywords_of` documents it. Prefix rather than equality,
    because plenty of sites stamp `"<ref> riders"` or `"<ref> rolls ..."`.

    Deliberately **not** a new field on the event. `EffectApplied` is emitted
    from one place but `Effects.apply` has 187 call sites, so threading a
    `power=` through all of them to carry what the label already carries would
    be a large change for no new information.

    The cost of the convention is **under**-crediting: a row whose label does
    not begin with its ref reports silent and gets looked at. That is the safe
    direction; over-crediting is what #216 was.

    **And for one row class the under-crediting was total**, which is #710.
    A standing retype lays a labelled effect and emits nothing else, and
    `c.deals` stamps a **keyed** label rather than a ref --
    `deals:fire|implement|fire||||necrotic|` -- because `durations.py`,
    `dsl.py` and `cast.py` all read that key back and four sites test
    `label.startswith("deals:")`. So the one event the row class emits
    carried no ref, `EffectApplied` is in `BY_NAME` and stripped from the
    window, and the row reported silent while working perfectly. Measured
    on three rows whose own slice holds exactly one `EffectApplied` and
    whose `_claimed` came back empty.

    So a keyed label is credited **positionally, inside the row's own
    bounded slice** -- `own`, from `_its_own_slice`, which ends at this
    row's own `PowerResolved`. `BY_NAME`'s warning that these "cannot be
    taken from the window" is about the raw log, where 37 `EffectApplied`
    land while a board dresses itself; the bounded slice is a different
    object and only this row runs inside it.

    Narrow in the direction that keeps the convention load-bearing: a label
    that **is** a ref stays judged by ref, so an effect another row laid is
    still that row's and not this one's. Only a label naming no row at all
    -- which no row could ever claim by name -- falls through to position.
    """
    out: set[str] = set()
    # The row's own ref, plus any row it used from inside its own slice --
    # whose label and `why` carry *that* ref. See `_used_inside`. #697.
    names = (ref, *also)
    for e in world.bus.log[cursor:]:
        # **Or an explicit credit, which is the one case the label convention
        # cannot express.** A feat's clause written into the power it names is
        # laid by the power, so the label says the power and the feat reports
        # SILENT while working perfectly -- `#550`. `Cast.credit` stamps the
        # ref on the effect and `Effects.apply` carries it onto the event.
        #
        # Equality, not a prefix: `credit` is set from one ref by one block,
        # where a label is a free-text string the prefix rule exists to cope
        # with. A prefix here would credit `f97` for `f974`'s clause.
        if e.kind == "EffectApplied" and (
                _labelled(str(getattr(e, "label", "") or ""), names)
                or str(getattr(e, "credit", "") or "") in names):
            out.add("EffectApplied")
        # `ConditionEnded.why` is the ref for a cure: `c.cure` and
        # `Effects.end` both pass the caller's ref as the reason.
        elif e.kind == "ConditionEnded" and _labelled(
                str(getattr(e, "why", "") or ""), names):
            out.add("ConditionEnded")
    for e in own or ():
        if e.kind != "EffectApplied":
            continue
        label = str(getattr(e, "label", "") or "")
        if label and not _REF_LABEL.match(label):
            out.add("EffectApplied")
    return out


def _payout(
    world,  # noqa: ANN001
    ref: str,
    cursor: int,
) -> tuple[set[str], list | None, tuple[str, ...], bool]:
    """What this row is credited with since `cursor`: `(kinds, own, nested, dealt)`.

    **One reader, because there were about to be two.** The verdict builds
    this set inline, and `_provoke`'s `probe()` needs *the same answer* --
    #821 is precisely that it asked a different one. A second copy of the
    expression would drift from this one, which is the fault this file has
    paid for more than once (`_SPEC_TABLES`' three copies, `PROVOKE_NOISE`'s
    two readers).

    Returns the extras as well as the set because the caller needs them:
    `own` bounds the window every later read uses, `nested` names the rows
    this one used, and `dealt` is the by-name damage credit.
    """
    own = _its_own_slice(world, ref, cursor)
    if own is None:
        return set(), None, (), False
    mine = {e.kind for e in own}
    nested = _used_inside(own)
    dealt = _dealt_by(world, (ref, *nested), cursor)
    kinds = (mine - PROVOKE_NOISE - BY_NAME) | (
        {"DamageApplied"} if dealt else set()
    ) | _claimed(world, ref, cursor, nested, own=own)
    return kinds, own, nested, dealt


def _its_own_slice(world, ref: str, cursor: int) -> list | None:  # noqa: ANN001
    """The events in the row's own window, or `None` if it never ran.

    A triggered row is fired by provoking it, and the provocation is an
    attack -- which drops creatures, applies conditions and expires effects
    on its own account. Everything before the row ran is the provocation's.

    **What is after it is not all the row's**, which is what this used to
    assume and is #216. `resolve.attack` only rolls and announces `Hit`;
    the attacking power's body deals the damage *after* `attack()` returns,
    so for a row answering `Hit` the harness's own `DamageApplied`,
    `Bloodied`, `Dropped` and `Died` are all logged **after** the row's
    `PowerUsed`. Running to end-of-log credited the row with being attacked.

    So the right end is bounded by **`Event.depth`**, which `Bus.emit`
    already stamps on everything: the row's own events sit at the same depth
    as its `PowerUsed` -- `cast.used()` completes before the body runs -- and
    a nested `use()` inside the body emits deeper. The provocation resumes
    at a *shallower* depth once the trigger window unwinds, so the first
    event below the row's own depth is where the row stops and the attack
    that provoked it carries on.

    That costs nothing: no extra board, no engine change, and the field was
    there the whole time.

    **Depth alone does not bound a trait, and the docstring above said
    "bounded at both ends" while it was bounded at one.** The depth test is
    right for a *triggered* row, which the provocation resumes beneath once
    the trigger window unwinds. A trait is not nested in anything: every
    creature's traits arm from the same loop in `Encounter.start()`, so they
    all sit at the **same** depth, `depth < mine` never trips, and the slice
    ran to the end of the log -- crediting this trait with every creature
    that armed after it.

    That is #216's second half and #204's first arriving a third time, by
    the one route a depth bound cannot see: siblings, not children. It was
    worth 86 rows. A wide sweep reported silent 193 -> 107 with **all 86 of
    the difference credited with `RelationSet` and nothing else** -- six of
    which the board emits while dressing itself, and more than six once one
    more row becomes offerable and chargen deals a marking character on some
    seed. `f139`, whose whole body is `c.bonus("range", 5)`, was credited
    with setting a relation.

    So the end is **also** the next row starting at this depth or above. A
    `use()` nested inside this row's own body emits *deeper* and is still
    this row's doing, so `PowerUsed` at a greater depth does not stop it --
    only a sibling or a shallower one does.
    **One bound, read by everything that asks "did this row do it".** This was
    `_after_its_own_use`, returning the kinds -- and three terms beside it read
    the raw window instead and credited the row with the provocation's work
    (`_own_movement`, `_own_unbinding`, and a diff of live effects). So it
    returns the events now and the kinds are taken off it. #690.

    `None` rather than `[]` for "no mark found", because the two want different
    treatment: a caller that found no `PowerUsed` for this ref has no slice to
    narrow to and should keep whatever window it had, rather than silently
    crediting nothing.
    """
    log = world.bus.log[cursor:]
    # **Every one of the row's uses, not only its first**, which is
    # `#1645`'s second cause and the same confusion as its first one level
    # deeper. A provocation sequence offers a triggered row repeatedly --
    # `_provoke_passes` runs a dozen passes and each may fire it -- and
    # this loop used to `return` on the first `PowerUsed` it found. So a
    # row that was offered early, correctly declined, and then paid out on
    # a later pass was judged on the **empty** window of the decline.
    #
    # Measured on `f1971`, whose clause is *"when you hit with an
    # opportunity attack, push the target and shift into its square"*. In
    # the opportunity pass the hit lands with `opportunity=True` and the
    # row emits its own `ForcedMove` crediting itself -- and `_payout`
    # answered `own` of length **0**, because an earlier pass had offered
    # the row on an ordinary hit where it declined. Run with a cursor
    # taken just before the swing, the same call answers 28 events.
    #
    # The first **non-empty** slice wins, and the first slice is the
    # fallback so the "offered and did nothing" case still reads as
    # nothing. A union across uses would be the other option and is not
    # taken: `own` bounds the window `_claimed`, `_used_inside` and
    # `_dealt_by` all read, and those want one contiguous window.
    windows: list[list] = []
    for i, e in enumerate(log):
        if e.kind == "PowerUsed" and getattr(e, "power", None) == ref:
            mine = getattr(e, "depth", 0)
            rest = log[i + 1:]
            # **The row's own `PowerResolved` closes it, and that is a
            # better bound than the depth rules above could express.**
            # `use` announces `PowerUsed`, runs the body, then announces
            # `PowerResolved` -- so the body does **not** run inside its own
            # announcement, and a row that uses another row emits the nested
            # `PowerUsed` at the **same** depth. The paragraph above claims a
            # nested use "emits deeper"; it does not, so `PowerUsed at <=
            # mine` ended the slice at the nested use and the caller was
            # credited with nothing.
            #
            # Measured on `m5527a5`, whose whole printed Effect is "uses
            # m5527a3 against the triggering enemy": its slice came back
            # **empty** while the bus showed the nested row attacking and
            # hitting. **108 of the 1,020 silent rows call `c.use_power`.**
            # #697.
            #
            # Between the two announcements only this row's body runs -- the
            # engine is synchronous -- so nothing of the provocation's can be
            # in here: the provocation happened before `PowerUsed`, which is
            # the property #216 and #690 both turn on. A trigger answering
            # this row's own attack *is* inside, and is this row's doing.
            closed = next(
                (j for j, x in enumerate(rest)
                 if x.kind == "PowerResolved" and getattr(x, "power", None) == ref),
                None,
            )
            if closed is not None:
                window = _after_the_announcement(rest[:closed], mine)
            else:
                # No resolution announced -- a path that raised, or a row
                # used by something that does not go through `dsl.use`.
                # The depth rules are the fallback, exactly as before.
                out: list = []
                for x in rest:
                    at = getattr(x, "depth", 0)
                    if at < mine:
                        break
                    if x.kind == "PowerUsed" and at <= mine:
                        break
                    out.append(x)
                window = _after_the_announcement(out, mine)
            if window:
                return window
            windows.append(window)
    return windows[0] if windows else None


def _after_the_announcement(body: list, mine: int) -> list:
    """Drop the run of events that answered the announcement itself.

    **The thing `_its_own_slice` promised and did not do.** Its docstring
    says *"between the two announcements only this row's body runs -- the
    engine is synchronous -- so nothing of the provocation's can be in
    here"*, and the second clause is false: a listener on `PowerUsed` runs
    **inside** that emit, so whatever it does is logged after the
    announcement and before the body has run at all.

    Measured on `p13708`, a `Minor Action Personal` cleric utility whose
    whole printed Effect is a Perception bonus and whose whole body is a
    `c.note`. Its slice came back with two full walks in it -- `MoveStart`,
    `Moved`, `MoveEnd`, eight `AdjacencyLost` -- by **creatures 7 and 8**,
    every one at depth 1 where the row's own `PowerUsed` and its `Note`
    both sit at depth 0. `Moved` is in `DID_SOMETHING`, so the row was
    credited with somebody else's walk and reported AWAKE against a
    correct `out_of_combat=True`. `p16418` and `p3466` are the same shape.

    **The depth is the discriminator and it is exact, not a heuristic.**
    `dsl.use` announces `PowerUsed`, and only once that emit returns does
    the body run -- so the body's own events are at the *same* depth as the
    announcement, which is the property the docstring above already turns
    on, and a nested `use()` inside the body is at that same depth too
    (#697). Anything strictly deeper than `mine` that arrives **before**
    the body's first own-depth event therefore ran inside the emit, which
    means a listener answered the announcement. Nothing of the row's can be
    in that prefix.

    A prefix only. Once the body has spoken at its own depth, everything
    after it is kept exactly as before -- including the deeper events of
    its own `c.damage` or its own nested use -- so this narrows the one
    window it can prove is not the row's and leaves every other judgement
    alone.

    An empty list and not `None` when the whole slice is that prefix: the
    row ran and did nothing, which is a different answer from "no mark
    found, keep the window you had" and the two are the distinction
    `_its_own_slice` returns `None` to preserve.
    """
    first = next((j for j, x in enumerate(body)
                  if getattr(x, "depth", 0) <= mine), None)
    return [] if first is None else body[first:]


def _revive_everyone(world, except_: int) -> None:  # noqa: ANN001
    """Undo the harness's own killing, so the next probe has a board."""
    from combat_engine.engine import Conditions, Health
    from combat_engine.engine.types import Condition

    for eid, health in list(world.each(Health)):
        if eid == except_:
            continue
        health.hp = health.max_hp
        conds = world.get(eid, Conditions)
        if conds is not None:
            for cond in (Condition.DYING, Condition.UNCONSCIOUS, Condition.PRONE):
                conds.counts.pop(cond, None)


#: The event a row watches, against the thing that makes it happen. Gated
#: like `_rolls_checks` and `_rolls_saves`: each of these is cheap on its own
#: and running all four for every triggered row in the tree is not.
#:
#: **Each one was measured UNUSED before it was added** -- "could not be used
#: on the test board at all", which reads as *this row cannot work* and meant
#: *the board never asked*. The counts are rows whose declared trigger names
#: the event, heroic only:
#:
#:     TotalDefence   8    somebody takes the total defence action
#:     Fell          11    somebody falls
#:     Escaped        8    somebody escapes a grab
#:     WeaponHeld     1    somebody catches a disarmed weapon
#:     Rerolled       4    somebody rolls an attack again
#:
#: #755, and #753 is the same shape for a saving throw.
#: The events a **walk** produces that the shift loop cannot. `MoveStart` is
#: on the list even though a shift emits one too: the rows that want a walk
#: read `MoveStart.kind_`, so the class is the right gate and the kind is
#: what the pass supplies. `OpportunityWindow` has no other natural source
#: on this board at all -- the opportunity pass below swings one by hand.
_WALK_EVENTS = frozenset({
    "MoveStart", "MoveEnd", "Moved", "LeaveSquare", "EnterSquare",
    "OpportunityWindow", "AdjacencyLost", "AdjacencyGained",
})

_ORDINARY = ("TotalDefence", "Fell", "Escaped", "WeaponHeld",
              "Rerolled", "TurnEnd")


def _does_the_ordinary_things(
    world,  # noqa: ANN001
    caster: int,
    ref: str,
    cursor: int,
) -> bool:
    """Four things any creature can do that nothing here ever did.

    The siblings of the second wind and the action point two hundred lines
    up, found the same way and for the same reason: *"Ninety-odd rows for
    two lines, and every one of them had reported UNUSED -- 'this row cannot
    work' -- for want of being asked."*

    **Everything is put back.** A fall moves the creature and costs it hit
    points, a grab hangs a relation, and the board's arrangement is load
    bearing for every later pass -- the caster is deliberately bloodied so a
    gated row can fire, and deliberately placed so a reach row can swing.
    Leaving any of that changed would quietly break the passes below rather
    than this one.
    """
    from combat_engine.engine import Health, Position
    from combat_engine.engine.cast import Cast as _Cast
    from combat_engine.engine.query import enemies as _foes

    declared = get(ref)
    if declared is None:
        return False
    wants = {t.event.__name__ for t in declared.triggers} & set(_ORDINARY)
    if not wants:
        return False

    hand = _Cast(world=world, me=caster, ref="audit:ordinary")
    foes = [f for f in sorted(_foes(world, caster)) if alive(world, f)]

    def rearm() -> None:
        """Give the immediate action back between poses.

        **Each pose below is tried more than once** -- two rollers, two
        outcomes, two faces -- and one immediate action per round is the
        printed rule, so the first pose spends it and every later one is
        refused however well the row works. `probe()` in `_provoke` says
        why that is the instrument getting out of its own way rather than
        a rule being broken: every row is fired on a board of its own, in
        isolation, and the one being measured is the one that matters.

        Found by `m5466a2`, which wants a **failed** escape: the success
        pose ran first, its predicate refused it, and the failure pose
        could not be offered. Its body deals 31 damage when fired by hand.
        """
        from combat_engine.engine import Budget

        budget = world.get(caster, Budget)
        if budget is not None:
            budget.immediate_round = -1
            budget.opportunity_turn = -1

    # -- the total defence action ----------------------------------------
    #
    # Its own verb, which announces: "eight rows print 'when you take the
    # total defense action' and this was the one implementation saying
    # nothing". Both the caster and an ally, since "when an ally takes the
    # total defense action" is a printed trigger too.
    if "TotalDefence" in wants:
        for who in (caster, *_allies_of(world, caster)[:1]):
            if alive(world, who):
                rearm()
                hand.total_defence(on=who)
                if _fired(world, ref, cursor):
                    return True

    # -- a fall ----------------------------------------------------------
    #
    # `falling.drop` with the distance named rather than read off `height`:
    # nothing on this board is ever airborne, so the default is zero and the
    # function returns without announcing anything. Three squares is past
    # the one-square threshold that makes a fall a fall.
    if "Fell" in wants:
        from combat_engine.engine.falling import drop

        for who in (caster, *foes[:1], *_allies_of(world, caster)[:1]):
            health = world.get(who, Health)
            spot = world.get(who, Position)
            if health is None or spot is None or not alive(world, who):
                continue
            was_hp, was_at = health.hp, spot.square
            rearm()
            # **Three squares and then one**, because "you fall and take
            # no damage" is a *shorter* fall rather than a softened one.
            # `falling.drop` rolls `squares // SQUARES_PER_DIE` dice and
            # that constant is **2**, so three squares rolls one die for 5
            # damage and one square rolls none. `p11530`'s own predicate
            # reads the distance off the event for exactly this reason --
            # "`Fell` is announced before the roll and no event afterwards
            # says a fall hurt nobody" -- so the harness has to fall the
            # short way to satisfy it.
            #
            # The hurting fall stays first: a row gated on taking damage
            # must not be credited by the harmless one.
            for far in (3, 1):
                drop(world, who, far)
                if _fired(world, ref, cursor):
                    break
                health.hp = was_hp
                if spot.square != was_at:
                    world.grid.lift(who)
                    spot.square = was_at
                    world.grid.place(who, frozenset({was_at}))
            health.hp = was_hp
            # **Through the grid, not just `Position`.** A fall moves the
            # creature, and writing the old square back without re-indexing
            # leaves `Grid`'s occupant map naming where it landed -- so
            # every pass below this one reads a board where the creature is
            # in two places. `place` refuses to overwrite somebody else, so
            # the lift comes first.
            if spot.square != was_at:
                world.grid.lift(who)
                spot.square = was_at
                world.grid.place(who, frozenset({was_at}))
            if _fired(world, ref, cursor):
                return True

    # -- getting out of a grab -------------------------------------------
    #
    # Grabbed by a foe and then escaping, because `Escaped` is announced by
    # the attempt and there is nothing to attempt without a hold. The grab
    # is ended whether the escape succeeds or not, so no later pass runs
    # against a creature this one left held.
    if "Escaped" in wants and foes:
        from combat_engine.engine import Position as _Pos
        from combat_engine.engine.escape import attempt

        # **The caster is the GRABBER, which is what the cards say.** All
        # five heroic rows here read "a creature escapes *its* grab", "an
        # adjacent enemy fails to escape its grab", "a creature it is
        # grabbing attempts to escape" -- so grabbing the caster and having
        # *it* escape poses the mirror of the printed line and leaves every
        # one of them UNUSED. Measured that way round first, and all five
        # stayed unusable.
        #
        # Both outcomes, because the family splits on them: one row wants a
        # **failed** escape and two want the attempt either way. A 20 beats
        # a grabber's defence and a 1 does not.
        # **Adjacent, because two of these five say so.** "An enemy
        # adjacent to it attempts to escape its grab and fails" is an
        # attack on the triggering enemy, and a grab laid across the board
        # fires the trigger and then has nothing in reach to swing at -- so
        # the row showed as silent rather than as working. `place` is the
        # same lift-and-index the fall pass uses, and the square goes back.
        here = world.get(caster, _Pos)
        for victim in foes[:2]:
            for face in (20, 1):
                if not alive(world, victim):
                    continue
                spot = world.get(victim, _Pos)
                was_at = spot.square if spot is not None else None
                if spot is not None and here is not None:
                    beside = (here.square[0] + 1, here.square[1])
                    if spot.square != beside:
                        world.grid.lift(victim)
                        spot.square = beside
                        world.grid.place(victim, frozenset({beside}))
                held = hand.grab(on=victim, by=caster)
                if held is None:
                    continue
                rearm()
                # **A bonus on both poses, and no loaded die at all.**
                # The escape is rolled against the grabber's defence, and a
                # level-9 brute's beats a 20 outright -- so `m2619a2`, whose
                # card wants a creature that *succeeds*, stayed UNUSED
                # through a pose that could never let one. The bonus is the
                # instrument arranging the outcome the card names.
                #
                # **The failing pose used to force its outcome with a loaded
                # 1, and that made one row permanently unhittable.** The row
                # a failed escape provokes is offered **synchronously inside
                # `attempt`**, so it rolls its own attack while that 1 is
                # still loaded -- the `finally` that put the face back ran
                # afterwards, which is too late. `m5466a2` is an immediate
                # reaction that swings at the creature which failed: 48
                # offers, 48 natural 1s, an automatic miss every time.
                #
                # Measured at the moment of the offer: `loaded=1`, distance
                # 1, foe alive at 33 hp, `natural=1` and `total=14` against
                # a defence of 13 -- so the roll **beat** the defence and the
                # 1 refused it anyway. Releasing the face and re-rolling the
                # same three boards: natural 12, 7 and 20, all hits.
                #
                # A negative bonus arranges the failure without touching the
                # die, which is what the success arm was already doing. #754.
                attempt(world, victim, bonus=50 if face == 20 else -50)
                # Ended through the effect this pass laid, not by clearing
                # the relation: the hold *is* the effect, and a failed
                # escape leaves it standing for every pass below.
                if not held.ended:
                    world.effects.end(held, "audit: letting go again")
                fired = _fired(world, ref, cursor)
                if spot is not None and was_at is not None \
                        and spot.square != was_at:
                    world.grid.lift(victim)
                    spot.square = was_at
                    world.grid.place(victim, frozenset({was_at}))
                if fired:
                    return True

    # -- a roll made again ------------------------------------------------
    #
    # Four rows answer `Rerolled` -- "when the reroll it bought misses
    # anyway", "+1d4 on the reroll" -- and nothing here ever rolled anything
    # twice. `c.reroll_attack(ev=)` names the roll, which is what a banked
    # reroll needs and what this pass has: the attack is made first and
    # handed over afterwards.
    if "Rerolled" in wants and foes:
        from combat_engine.engine.events import AttackRolled

        # **A fresh swing for each outcome, not one swing rerolled twice.**
        # `AttackResult.rerolled_by` records who has already rerolled a
        # roll, so a second reroll of the same one is refused -- and a loop
        # that tried it left the row wanting a *missed* reroll reachable and
        # silent. One of the four refunds the reroll "when the reroll it
        # bought misses anyway", so both outcomes have to be real.
        for victim in foes[:1]:
            # **The miss first, and the order is not arbitrary.** With the
            # hit posed first, `f1697` -- which answers the reroll rather
            # than its outcome -- stopped being credited: the first pose
            # that fires spends what the second needed. Measured both ways
            # round; miss-then-hit credits three rows and hit-then-miss
            # credits two.
            for face in (1, 20):
                if not alive(world, victim):
                    continue
                rearm()
                # **`c.basic`, not a bare `strike()` on this pass's own
                # Cast.** `audit:ordinary` declares no attack line, so
                # `strike` raises -- which it did, on four rows. That verb
                # resolves whatever this creature's basic attack actually
                # is, the same reasoning the swing pairs below use for
                # `Powers.basic`.
                _Cast(world=world, me=caster, ref="audit:ordinary").basic(
                    on=victim
                )
                rolled = [
                    e for e in world.bus.log
                    if isinstance(e, AttackRolled)
                    and getattr(e, "attacker", None) == caster
                ]
                if not rolled:
                    continue
                rearm()
                was = getattr(world.rng, "loaded", None)
                world.rng.loaded = face
                try:
                    _Cast(
                        world=world, me=caster, ref="audit:ordinary"
                    ).reroll_attack(ev=rolled[-1])
                finally:
                    world.rng.loaded = was
                if _fired(world, ref, cursor):
                    return True

    # -- taking a weapon in hand -----------------------------------------
    #
    # **A catch, not a draw**, and the difference is the whole of it. The
    # one row answering `WeaponHeld` is a free swing with a weapon just
    # caught out of the air, and it reads `caught=` to tell that from an
    # ordinary draw (#745). Drawing would announce the event and leave the
    # row refusing it, which is worse than UNUSED: it would look posed.
    #
    # The victim is whoever on the board is holding something -- the
    # caster is usually a monster, and `loader.spawn` hands those `Gear()`
    # with an empty `weapons`, so there is nothing of its own to take.
    if "WeaponHeld" in wants:
        from combat_engine.engine import Gear

        for victim in (*foes, *_allies_of(world, caster)):
            gear = world.get(victim, Gear)
            if gear is None or not gear.held:
                continue
            rearm()
            hand.disarm(on=victim, catch=True)
            if _fired(world, ref, cursor):
                return True

    # -- the end of a turn -------------------------------------------------
    #
    # **23 rows declare `TurnEnd` and this harness never ended one**, so 21
    # of them reported UNUSED -- "this row cannot work" rather than "the
    # board never asked". The two that did fire are the proof the mechanism
    # works: `TurnEnd` is emitted in exactly one other place, inside the
    # saving-throw pass, so a predicate loose enough to match that one
    # incidental emission got offered and the other twenty-one did not.
    #
    # `Encounter.end_turn` rather than a bare `bus.emit`, because the
    # printed moment is more than the announcement: it settles a flyer,
    # runs `_uncommanded` so a companion its owner ignored acts before the
    # turn closes, and lets `Encounter._death_saves` run. A hand-rolled
    # `TurnEnd` would fire the trigger while skipping the half of the
    # moment some of these rows are about.
    #
    # **Three rollers, because the cards split on whose turn it is.** "At
    # the end of your turn", "at the end of an enemy's turn" and "at the
    # end of an ally's turn" are all printed, and one roller leaves two
    # thirds of the family unexercised -- the same reason the escape pass
    # above runs both outcomes.
    #
    # `world.turn` is saved and put back. `end_turn` reads it to decide
    # whose turn is ending and sets it to `None` on the way out, and every
    # pass after this one needs the caster's turn to be current -- leaving
    # it `None` would quietly refuse their actions rather than this one's.
    #
    # **And where the other creature is standing when the turn ends**, which
    # is a second axis on the same moment and the whole of #887. With the
    # pose above and no distance variation, 15 of the 23 fired and the 8 left
    # were every one of them a *distance* condition on top of the turn
    # ending -- "an enemy ends its turn adjacent to you", "within 5 but not
    # adjacent", "more than 10 squares away". `board` places a foe for
    # *swinging*, which is one of those distances, and they are mutually
    # exclusive: no single placement can offer more than one.
    #
    # `_TURN_END_RANGES` is four, chosen to straddle the printed thresholds
    # rather than to be a sweep: adjacent, inside 5 and not adjacent, inside
    # 10 and outside 5, and beyond 10. The last leg **moves the roller
    # during its own turn**, from inside 10 to outside it, because `p16020`
    # is about the *difference* between two moments -- "started its turn
    # within 10 squares, ends it farther away" -- and no static placement
    # can satisfy that.
    #
    # Scoped to rows that declare `TurnEnd`, so the cost is 23 rows paying
    # four placements each rather than a fifth axis on `_attempts`. That is
    # the lesson of #885: an axis that applies to every row buys its
    # coverage with collateral on rows it has nothing to do with.
    if "TurnEnd" in wants:
        enc = getattr(world, "encounter", None)
        if enc is not None:
            rollers = [who for who in
                       (caster, *foes[:1], *_allies_of(world, caster)[:1])
                       if alive(world, who)]
            # **The undisplaced legs first, all of them, exactly as #827
            # left them.** Distance is the *outer* loop and the roller the
            # inner one, which is not a tidiness choice: ending a turn
            # expires effects, so the legs added here cost the board
            # something, and spending that on the caster before the foe has
            # had its unmoved leg is enough to break a row that worked.
            #
            # It did. `p12871b` requires `p12871`'s zone to be standing and
            # triggers on an enemy ending its turn inside it; with the
            # rollers outermost, the caster's four extra turn-ends expired
            # the zone before the foe's first leg, and the row went from
            # firing to **UNUSED** -- not silent, unusable, which reads as
            # "this row cannot work". Deterministic, twice each way.
            #
            # So: every roller gets the old arrangement before any roller
            # gets a new one, and a row that already fired never reaches the
            # added legs at all.
            for far in _TURN_END_RANGES:
                for who in rollers:
                    if _ends_a_turn_at(world, caster, who, enc, ref, cursor,
                                       far, rearm):
                        return True
            # **A moving leg was written and removed**, and #887 argued
            # specifically for it: "`p16020` wants a **change** in distance
            # across one turn -- started within 10, ended farther -- so one
            # placement cannot satisfy it". Reasonable, and wrong. With the
            # four static placements in, `p16020` fires off the one at 12
            # and so does `p6994`; the moving leg fixed both only when the
            # static ones were absent. It cost an `Encounter._begin` call
            # from inside the `TurnEnd` pose -- a `TurnStart` emitted where
            # no row expects one -- to buy nothing, so it is out.
            # **A "began a turn and went nowhere" leg was written and
            # removed, and the reason is worth more than the leg.** "An
            # adjacent enemy does not move on its turn" needs a turn that
            # actually began, which none of the legs above give -- they
            # assign `world.turn` rather than beginning one -- so the leg
            # looked obviously owed. It moved **nothing**, because both rows
            # that print the clause (`m2256a4`, `m45a4`) are **level 12**:
            # paragon, outside the band this board poses at all, so their
            # UNUSED is correct and no pose can change it. A change that
            # does not move the number comes back out.
    return False


#: Where the roller stands when its turn ends, as a distance from the
#: caster. `None` is "wherever the board already put it", which is the
#: arrangement #827 posed and the one 15 rows already fire on -- kept first
#: so the cheap case stays cheap and nothing that worked stops working.
#:
#: `12` is outside every printed threshold in the family (the largest is 10)
#: and inside a 24x16 board from the caster's start square.
_TURN_END_RANGES: tuple[int | None, ...] = (None, 1, 3, 7, 12)


def _stand_off(world, caster: int, who: int, far: int) -> bool:  # noqa: ANN001
    """Put `who` exactly `far` squares east of the caster, through the grid.

    False when it will not fit -- off the board, or somebody else is already
    standing there. **Through `Grid.lift`/`Grid.place`, never
    `Position.square` alone**: the occupant index is a separate map, and
    writing the component without re-indexing leaves one creature in two
    places for every pass after this one. The falling pass above carries the
    same correction for the same reason.
    """
    from combat_engine.engine.components import Position as _Position

    spot = world.get(who, _Position)
    anchor = world.get(caster, _Position)
    if spot is None or anchor is None:
        return False
    want = (anchor.square[0] + far, anchor.square[1])
    if not world.grid.inside(want):
        return False
    held = world.grid.occupant(want)
    if held not in (None, who):
        return False
    world.grid.lift(who)
    spot.square = want
    world.grid.place(who, frozenset({want}))
    return True


def _room_to_charge(world, runner: int, victim: int) -> bool:  # noqa: ANN001
    """Put this creature where it could charge that one. False with no such square. #2389."""
    from combat_engine.engine import Conditions
    from combat_engine.engine.charge import chargeable
    from combat_engine.engine.components import Position
    from combat_engine.engine.grid import distance, spread
    from combat_engine.engine.movement import place
    from combat_engine.engine.types import Condition

    # An earlier pass may have floored it, and nobody charges from the floor.
    conds = world.get(runner, Conditions)
    if conds is not None:
        conds.counts.pop(Condition.PRONE, None)
    if chargeable(world, runner, [victim]):
        return True
    spot, there = world.get(runner, Position), world.get(victim, Position)
    if spot is None or there is None:
        return False
    home = spot.square
    for sq in sorted(spread(there.squares, 5), key=lambda s: (distance(s, there.square), s)):
        if distance(sq, there.square) > 2 and _room_at(world, runner, sq):
            place(world, runner, sq)
            _reseat_rider(world, runner)
            if chargeable(world, runner, [victim]):
                return True
    place(world, runner, home)
    _reseat_rider(world, runner)
    return False


def _back_to(world, who: int, home) -> None:  # noqa: ANN001
    """Put a displaced creature back, through the grid."""
    from combat_engine.engine.components import Position as _Position

    spot = world.get(who, _Position)
    if spot is None or spot.square == home:
        return
    world.grid.lift(who)
    spot.square = home
    world.grid.place(who, frozenset({home}))


def _ends_a_turn_at(world, caster: int, who: int, enc, ref: str,  # noqa: ANN001
                    cursor: int, far: int | None,
                    rearm: Callable[[], None]) -> bool:
    """End `who`'s turn, optionally from `far` squares off the caster.

    `far=None` is the arrangement #827 posed -- wherever the board already
    put everybody -- and it is what the caller runs for every roller before
    any displaced leg. See the caller for why that order is load-bearing.

    `world.turn` is saved and put back: `end_turn` reads it to decide whose
    turn is ending and sets it to `None` on the way out, and every pass
    after this one needs the caster's turn to be current -- leaving it
    `None` would quietly refuse their actions rather than this one's.
    """
    from combat_engine.engine.components import Position as _Position

    spot = world.get(who, _Position)
    if spot is None:
        return False
    home = spot.square
    if far is not None and (
            who == caster or not _stand_off(world, caster, who, far)):
        return False
    was_turn = world.turn
    world.turn = who
    # **`rearm` before every leg**, which the pose this replaced did and the
    # first draft of it dropped. One immediate action per round is the
    # printed rule, so leg 1 spends it and every later leg is refused
    # however well the row works -- and dropping the call made two rows
    # fire for the wrong reason, which only the plant found: with the range
    # list pinned to the undisplaced leg they still fired, so the "fix" was
    # the missing `rearm` rather than the distance.
    rearm()
    try:
        enc.end_turn()
    finally:
        world.turn = was_turn
        _back_to(world, who, home)
    return _fired(world, ref, cursor)


def _rolls_saves(world, caster: int, ref: str, cursor: int) -> bool:  # noqa: ANN001
    """Roll saving throws, for a row whose printed trigger is one.

    **75 rows watch `SavingThrow` and this harness had never announced
    one.** Everything it arranges -- a second wind, an action point, a
    sibling row, a class feature, a skill check, a bloodied crossing, four
    attack pairs, a walk past -- produces no save, because a save needs two
    things nothing here supplied: an effect that a save can end, and a turn
    for that creature to end. So the whole family reported UNUSED, which
    reads as "this row cannot work" rather than "the board never asked".

    The sibling of `_rolls_checks` above and gated the same way, for the
    same reason: the pass is three rollers by two outcomes and running it
    for every triggered row in the tree would be most of the audit's time.

    **Both outcomes, because the printed triggers split on them.** "You
    fail a saving throw" and "you succeed on a saving throw" are different
    cards -- `i1509p4` and `f1516` -- and a pass producing only one leaves
    half the family unexercised. A loaded 3 fails against the 10 the rules
    print and a loaded 18 passes.

    **Three rollers, because the cards name three.** "You make a saving
    throw" is the caster; "a creature within 5 squares makes a saving
    throw" is an ally; "an enemy fails a saving throw against one of your
    powers" is a foe, and that one cannot be reached by rolling the
    caster's own saves however many times.

    **The condition is laid by `c.condition` rather than written onto the
    component**, so the effect is a real `SAVE_ENDS` hold that
    `Effects.tick` will offer a throw for -- which is the thing being
    exercised. `DAZED` because it is the plainest one: it ends on a save,
    carries no ongoing damage to confuse a damage-side rider, and no row in
    this family gates on which condition it is.

    A **death** saving throw is a different roll -- `turns.py` rolls it off
    `Health.failures` -- and one row (`f1446b`) prints that trigger. It is
    not posed here; the throw this produces is the ordinary end-of-turn one.
    """
    from combat_engine.engine import When
    from combat_engine.engine.events import SavingThrow, TurnEnd
    from combat_engine.engine.query import enemies as _foes
    from combat_engine.engine.types import Condition

    declared = get(ref)
    if declared is None or not any(
        t.event is SavingThrow for t in declared.triggers
    ):
        return False

    from combat_engine.engine.cast import Cast as _Cast

    rollers = [caster, *_allies_of(world, caster)[:1],
               *[f for f in sorted(_foes(world, caster)) if alive(world, f)][:1]]
    was = getattr(world.rng, "loaded", None)
    # **Every arm, not the first that satisfies `_fired`.** `#1734`, and
    # it is `#1647`'s distinction arriving in a second place: `_fired`
    # counts attempts that reached the **use**, not body runs, so the
    # caster's arm "succeeded" on every row in this family and the ally
    # and foe arms -- the two the docstring above says cannot be reached
    # by rolling the caster's own saves -- were never reached on any row.
    #
    # Measured on `f1437b` by spying on its own trigger predicate:
    # 96 of 96 announced saves carried `actor == caster`, this function
    # returned True 48 times, and the body ran **0**.
    #
    # Over the whole family, both ways in one process:
    #
    #     rows whose only trigger is SavingThrow        57
    #       body never ran, first-arm-wins              29
    #       body never ran, every arm                   14
    #       GAINED a body run                           15
    #       LOST a body run                              0
    #
    # The cost is up to six `TurnEnd` emissions instead of one, on the 57
    # rows the gate above selects and on nothing else.
    fired = False
    try:
        for roller in rollers:
            if not alive(world, roller):
                continue
            for face in (3, 18):
                # Laid by the creature whose row is under test, so a rider
                # reading "an effect **your** attack bestowed" has the ref
                # it is looking for. `by=` on the hold is the laying row.
                hand = _Cast(world=world, me=caster, ref=ref)
                held = hand.condition(
                    Condition.DAZED, until=When.SAVE_ENDS, on=roller
                )
                if held is None:
                    continue
                # Forged with the row's ref, so the verdict is told. See
                # `_Marks.staged`. This is the pass that `return True`s
                # without ending its hold, which is why the forgery
                # outlives the provocation.
                # **By id, not by object.** `mine_eff` holds the keys of
                # `world.effects.live`, and an `Effect` is unhashable --
                # `TypeError` on the first row measured. One reverse
                # lookup, by identity, so the sets compare.
                _marks(world).staged.update(
                    i for i, e in world.effects.live.items() if e is held)
                world.rng.loaded = face
                world.bus.emit(TurnEnd(actor=roller, round=world.round))
                fired = _fired(world, ref, cursor) or fired
    finally:
        if was is None:
            if hasattr(world.rng, "loaded"):
                world.rng.loaded = None
        else:
            world.rng.loaded = was
    return fired


def _starts_a_turn_held(world, caster: int, ref: str, cursor: int) -> bool:  # noqa: ANN001
    """Start the caster's turn while something a save can end is on it.

    **Nothing on this board ever emitted a `TurnStart` for the caster**, and
    nothing ever laid a save-ends hold on it outside `_rolls_saves` -- which
    is gated on the row watching `SavingThrow`, a different event. So two
    families that print their trigger plainly had no pass at all between
    them:

    * *"you start your turn dazed, dominated or stunned"*, *"...held by an
      effect a save can end"*, *"...and you have ongoing damage"* -- nine
      power rows, every one UNUSED;
    * *"you are subjected to an effect that a save can end"* -- which is
      satisfied by the laying rather than the turn, because `c.condition`
      emits `EffectApplied` on the way in.

    The condition is laid by the row under test, as `_rolls_saves` does and
    for its reason: a rider reading *"an effect **your** attack bestowed"*
    then finds the ref it is looking for.

    **Six conditions rather than one**, because unlike `_rolls_saves` these
    cards name which: "held" is immobilized, "dazing or dominating" is two,
    and a row gating on one is not reached by any other. Ongoing damage is
    a seventh arrangement and a different verb.

    **Each attempt is unwound before the next**, which `_rolls_saves` does
    not need to be -- it ends on the roll either way. Here a stack of six
    conditions would reach the passes below with a caster that cannot act,
    and `_use_rows` already carries the correction for that exact fault
    arriving from the other direction.

    Gated on the declared event, like `_rolls_checks` and the walk pass:
    a row that never mentions a turn start or an effect landing pays
    nothing.
    """
    from combat_engine.engine import When
    from combat_engine.engine.cast import Cast as _Cast
    from combat_engine.engine.events import TurnStart
    from combat_engine.engine.types import Condition

    declared = get(ref)
    if declared is None:
        return False
    watched = {t.event.__name__ for t in (declared.triggers or ())}
    if not watched & {"TurnStart", "EffectApplied", "ConditionApplied"}:
        return False

    held: object | None
    for cond in (Condition.DAZED, Condition.IMMOBILIZED, Condition.SLOWED,
                 Condition.WEAKENED, Condition.STUNNED, Condition.DOMINATED):
        hand = _Cast(world=world, me=caster, ref=ref)
        held = hand.condition(cond, until=When.SAVE_ENDS, on=caster)
        if held is not None:
            # **By id, not by object.** `mine_eff` holds the keys of
            # `world.effects.live`, and an `Effect` is unhashable --
            # `TypeError` on the first row measured. One reverse
            # lookup, by identity, so the sets compare.
            _marks(world).staged.update(
                i for i, e in world.effects.live.items() if e is held)
        world.bus.emit(TurnStart(actor=caster, round=world.round))
        if _fired(world, ref, cursor):
            return True
        if held is not None:
            world.effects.end(held, "audit:probe")

    hand = _Cast(world=world, me=caster, ref=ref)
    held = hand.ongoing(5, on=caster, until=When.SAVE_ENDS)
    if held is not None:
        # **By id, not by object.** `mine_eff` holds the keys of
        # `world.effects.live`, and an `Effect` is unhashable --
        # `TypeError` on the first row measured. One reverse
        # lookup, by identity, so the sets compare.
        _marks(world).staged.update(
            i for i, e in world.effects.live.items() if e is held)
    world.bus.emit(TurnStart(actor=caster, round=world.round))
    if _fired(world, ref, cursor):
        return True
    if held is not None:
        world.effects.end(held, "audit:probe")
    return False


#: The `Range.kind` values that are a close or an area attack, for the rows
#: whose trigger says which -- *"an ally makes a close or an area attack"*.
_SPREAD = frozenset({"close_burst", "close_blast", "area_burst", "wall"})


def _ally_swings(world, mate: int, spread: bool) -> list[str]:  # noqa: ANN001
    """Up to eight of this ally's own attack rows, the asked-for shape first.

    An ally on this board is a dealt character and holds 25-odd attack rows
    of its own, which is the thing the pass below needed and the reason it
    does not borrow the caster's: `class_attacks` reads `world.audit_cls`,
    so handing that list to anybody else gives them another class's powers.
    """
    known = world.get(mate, Powers)
    if known is None:
        return []
    out = []
    for other in known.known:
        p = get(other)
        if p is None or not p.is_attack or p.triggers or p.reach is None:
            continue
        out.append((getattr(p.reach, "kind", "") not in _SPREAD, other))
    if spread:
        out = [row for row in out if not row[0]] or out
    return [other for _, other in sorted(out)][:8]


def _an_ally_attacks(world, caster: int, ref: str, cursor: int) -> bool:  # noqa: ANN001
    """Have an ALLY swing a power of its own, for a row whose trigger is one.

    **The class-attack pass refuses everybody but the caster** -- `if
    attacker != caster: continue`, and rightly, because the list it swings
    comes from `world.audit_cls`. So the only thing an ally has ever done
    on this board is a **basic** attack, and 345 rows print a trigger
    naming an ally doing something else: *"an ally makes a close or an area
    attack"*, *"an ally misses with an encounter or a daily attack"*, *"an
    ally within 5 squares scores a critical hit"*, *"an ally targets you
    with a power that does not include that ally"*.

    An ally does not need to borrow anything -- it is a dealt character
    carrying 25-odd attack rows of its own, which is what `_ally_swings`
    reads.

    **Every arrangement is taken from the sentence rather than tried
    through**, which is what keeps this affordable: a trigger saying "miss"
    loads a 3 and never an 18, one saying "close or area" is offered only
    those rows, and the caster joins the victims only for a trigger that
    says "you". Unaimed, this is 2 allies x 2 faces x 2 victims x 8 rows
    and the gate admits 1.4% of the corpus; aimed, most rows run one
    quarter of that.

    Measured over eleven rows whose trigger names an ally and which no pass
    could reach: 6 fire, and the two the loaded die buys -- `p10923` on a
    miss and `p5590` on a miss aimed at the caster -- are exactly the two
    the sentence predicts.
    """
    import contextlib as _ctx

    from combat_engine.engine.components import Position
    from combat_engine.engine.query import enemies as _foes

    declared = get(ref)
    if declared is None or not declared.triggers:
        return False
    said = (declared.trigger or "").lower()
    if "ally" not in said and "allies" not in said:
        return False

    foes = [f for f in _foes(world, caster) if alive(world, f)]
    mates = [a for a in _allies_of(world, caster) if a != caster][:2]
    if not foes or not mates:
        return False

    faces = []
    if "miss" in said:
        faces.append(3)
    if "hit" in said or "crit" in said:
        faces.append(18)
    victims = [foes[0]]
    if "you" in said:
        victims.append(caster)
    spread = any(w in said for w in ("close", "area", "burst", "blast"))

    def _rearm() -> None:
        """Give the caster its immediate action back between swings.

        **One immediate action per round is the printed rule**, and this
        pass runs last -- after the ordinary provocations have each had a
        go -- so the caster's is long spent by the time an ally throws
        anything. Every row here is an immediate action answering what the
        ally did, so without this the event fired and the row was refused
        for the budget rather than for itself.

        Measured on `p10941`: the ally's `p146` close burst announces an
        `AttackDeclared` the row's own predicate accepts, and the row
        still did not fire. `_does_the_ordinary_things` carries the same
        two lines and the same argument -- "every row is fired on a board
        of its own, in isolation, and the one being measured is the one
        that matters".
        """
        from combat_engine.engine import Budget

        budget = world.get(caster, Budget)
        if budget is not None:
            budget.immediate_round = -1
            budget.opportunity_turn = -1

    was = getattr(world.rng, "loaded", None)
    try:
        for mate in mates:
            rows = _ally_swings(world, mate, spread)
            for face in (faces or [18, 3]):
                for victim in victims:
                    _revive_everyone(world, caster)
                    _rearm()
                    world.rng.loaded = face
                    for swung in rows:
                        # Before **each** swing, not once per arrangement:
                        # the rows loop inside it and the first swing
                        # spends what the rest need.
                        _rearm()
                        # **An area power needs an aim, and a close burst
                        # needs the ally standing somewhere useful.**
                        # `_swing_from_reach` points one creature at
                        # another, which is right for a melee or ranged
                        # row and does nothing for a spread: `p12608` came
                        # out as `PowerUsed`/`PowerResolved` with no
                        # `AttackDeclared` at all, because the burst
                        # caught nobody and the row had no target to
                        # strike. So "an ally makes a close or an area
                        # attack" could not happen however many of the
                        # ally's own powers were thrown.
                        _swung = get(swung)
                        shape = getattr(
                            getattr(_swung, "reach", None), "kind", "")
                        if shape in ("close_blast", "area_burst"):
                            for aim in (_aims_at(world, mate, swung)
                                        or [None])[:2]:
                                with _ctx.suppress(Exception):
                                    _use(world, mate, swung, spend=False,
                                         origin=aim)
                                if _fired(world, ref, cursor):
                                    return True
                            continue
                        if shape == "close_burst":
                            # Centred on the thrower, so the thrower is
                            # what has to move -- but **from where it
                            # stands first**, because the board sometimes
                            # already put it in reach and `_stand_off`
                            # fails whenever the square beside the foe is
                            # taken. The first draft swung only after a
                            # successful stand-off and `continue`d
                            # otherwise, so `p146` -- an ally close burst
                            # that declares an attack perfectly well where
                            # it starts -- was never thrown at all.
                            with _ctx.suppress(Exception):
                                _use(world, mate, swung, spend=False)
                            if _fired(world, ref, cursor):
                                return True
                            spot = world.get(mate, Position)
                            home = spot.square if spot is not None else None
                            if home is not None and _stand_off(
                                world, victim, mate, 1
                            ):
                                with _ctx.suppress(Exception):
                                    _use(world, mate, swung, spend=False)
                                fired = _fired(world, ref, cursor)
                                _back_to(world, mate, home)
                                if fired:
                                    return True
                            continue
                        with _ctx.suppress(Exception):
                            _swing_from_reach(world, mate, victim, swung)
                        if _fired(world, ref, cursor):
                            return True
    finally:
        if was is None:
            if hasattr(world.rng, "loaded"):
                world.rng.loaded = None
        else:
            world.rng.loaded = was
    return False


#: A printed trigger names a defence in propcase -- *"an enemy hits your
#: Will"* -- and the lowercase word is the ordinary verb. Matching the
#: lowercase form admits 42 rows where this admits 33, and the nine extra
#: are sentences like "an ally will be adjacent"; same reasoning the tree
#: already applies to a power name being propcase in the source.
#: A row whose trigger is the surprise round beginning.
_WANTS_SURPRISE = re.compile(r"surprise", re.I)


def _opens_with_surprise(world, caster: int, ref: str, cursor: int) -> bool:  # noqa: ANN001
    """Begin a surprise round, for a row whose printed trigger is one.

    **The board starts its encounter without one.** `Encounter.start`
    takes `surprised` and `audit.board` passes nothing, so `_surprise` is
    False and the `RoundStart` the fight opens with has already gone by
    the time a row is provoked. Two rows print the trigger -- *"a surprise
    round begins, and you are conscious"*, *"a surprise round begins with
    an ally of yours surprised"* -- and both reported UNUSED.

    The condition is what the round *is*, which `Encounter.start` says
    outright: "the condition already says what being surprised means --
    grants combat advantage, cannot act, no reactions -- so the round
    falls out of applying it". So this applies it, sets the flag the
    encounter reads, and announces the round again.

    **An ally is surprised rather than the caster**, because one row wants
    the caster *conscious* and able to act and the other wants an ally
    caught out; surprising the caster would satisfy the second and refuse
    the first, and `Condition.SURPRISED` carries `cannot_act`.

    Put back afterwards: the flag and the hold both, so no pass below this
    one runs against a board that is still in a surprise round.
    """
    from combat_engine.engine import When as _When
    from combat_engine.engine.events import RoundStart as _RoundStart
    from combat_engine.engine.types import Condition as _C

    declared = get(ref)
    if declared is None or not declared.triggers:
        return False
    if not _WANTS_SURPRISE.search(declared.trigger or ""):
        return False
    mates = [a for a in _allies_of(world, caster) if a != caster]
    if not mates:
        return False
    enc = getattr(world, "encounter", None)
    held = world.effects.apply(
        mates[0], mates[0], _When.ENCOUNTER, label="surprised",
        conditions=[_C.SURPRISED],
    )
    was = getattr(enc, "_surprise", None)
    if enc is not None:
        enc._surprise = True
    try:
        world.bus.emit(_RoundStart(round=1))
        return _fired(world, ref, cursor)
    finally:
        if enc is not None and was is not None:
            enc._surprise = was
        if held is not None:
            world.effects.end(held, "the surprise round is over")


#: A row whose trigger names a trap or a hazard. Six rows do, and five of
#: them were unreachable: nothing on this board had ever put a trap down.
_WANTS_A_TRAP = re.compile(r"\btrap\b|\bhazard\b", re.I)


def _misses_every_target(world, caster: int, ref: str,  # noqa: ANN001
                         cursor: int) -> bool:
    """Fire a real spendable power of the caster's and miss with all of it.

    `#1143`. Two rows print *"you miss every target with an attack using
    this -> you do not expend the use"*, and their body is one line:
    `c.restore_use(c.trigger.power)`. The board's all-missed
    `PowerResolved` came from a **basic attack**, whose `rba` is a
    pseudo-ref with no row in `Powers` -- so `powers.times('rba')` is 0 by
    construction and `restore_use` returned False on exactly the branch
    that is the printed Requirement.

    Traced before this existed: `i1676p1` was handed `rba` on every
    attempt and `restore_use` answered False every time, while the row
    still reported *"fires and does something"* -- credited with
    `ItemPowerUsed` and `EffectExpired`, which is the firing and not the
    payload. So the verdict was green and the clause had never worked.

    **It runs before the basic-attack passes, and that is the whole
    point.** `#1149` measured the same shape and `#1143` says it outright:
    a row that fires and pays nothing does not stop the search, but it
    does spend the resource a later pass needs. `i1676p1` is a DAILY, so
    the basic attack's all-missed resolution fires it, pays nothing, and
    the use is gone before any real power is offered.

    Gated on `_restores_the_resolved`, which is **2 of 23,897** rows, so
    nothing else pays for the die load or the real spend.

    The die goes to 1 rather than the attack being arranged to miss:
    `LOADED` already pins a 1 for a whole attempt elsewhere, and a natural
    1 misses every defence in the game.
    """
    if not _restores_the_resolved(ref):
        return False
    from combat_engine.engine.components import Powers as _Powers
    from combat_engine.engine.types import Usage as _Usage

    known = world.get(caster, _Powers)
    if known is None:
        return False
    foe = _nearest_foe(world, caster)
    if foe is None:
        return False
    # A real, spendable, target-taking attack the caster owns. Spendable
    # because the clause hands a use **back**, so there has to be one to
    # hand; an at-will has nothing to count down and `restore_use` says so
    # itself.
    candidates = []
    for named in sorted(known.all):
        if named == ref:
            continue
        row = get(named)
        if row is None or row.usage is _Usage.AT_WILL or not row.attack:
            continue
        if known.times(named) >= (row.uses or 1):
            continue
        candidates.append(named)
    # **Granted when the hand has none, because the premise must be
    # STAGED rather than hoped for.** `#1734`'s sibling fault, found the
    # hard way: this pose searched the dealt hand, and the hand is a
    # draw. `#1730` made three printed weapon phrases resolvable, which
    # moved which feats are dealt, which moved the powers -- and
    # `i1676p1`'s caster came out with **0** spendable attack powers on
    # two of three seeds where it had one before. The pose then returned
    # False, the basic-attack pass fired the row with `rba`, and
    # `drivers.all_missed_real_power` went red on exactly the fault
    # `#1143` exists to prevent.
    #
    # The row was never broken. The board stopped offering the thing the
    # clause is about, which is the shape `audit`'s own notes call *"the
    # board never asked"* -- and a pose that depends on a draw is a pose
    # that goes quiet whenever anybody touches the dealer.
    #
    # Gated on `_restores_the_resolved`, so **2 rows** pay for the grant
    # and nothing else sees it.
    #
    # **Asked of `usable`, not picked by name.** The first draft granted
    # a fixed ref -- `p1004`, the one the sibling row is posed with --
    # and it answered `(False, 'requirement not met')`: a fighter
    # encounter power the caster could not use, so the grant changed
    # nothing and the rule stayed red. A ref that is spendable and
    # carries an attack is necessary and not sufficient; the caster has
    # to be allowed to use it. So the search is over `REGISTRY` and the
    # test is `usable` after the grant, with the grant taken back when
    # the answer is no.
    if not candidates:
        from combat_engine.engine.dsl import usable as _usable

        for _ref, _row in REGISTRY.items():
            if (not _ref.startswith("p") or not _row.attack
                    or _row.usage is _Usage.AT_WILL):
                continue
            # **`not in` first, because this pass runs per pose on a
            # world it may have granted on already.** The grant is kept
            # on success and taken back on failure, so a second visit
            # would append the same ref twice and `Powers.known` would
            # carry a duplicate. Measured: 21 calls in one `audit(ref)`.
            if _ref in known.known:
                candidates.append(_ref)
                break
            known.known.append(_ref)
            if _usable(world, caster, _row)[0]:
                candidates.append(_ref)
                break
            known.known.remove(_ref)
    was = getattr(world.rng, "loaded", None)
    try:
        for named in candidates[:4]:
            world.rng.loaded = 1
            _use(world, caster, named, targets=[foe], spend=True)
            if _fired(world, ref, cursor):
                return True
    finally:
        world.rng.loaded = was
    return False


def _springs_a_trap(world, caster: int, ref: str, cursor: int) -> bool:  # noqa: ANN001
    """Arm a trap beside the caster and walk it in.

    **Nothing on this board has ever put a trap down**, so six rows
    printing a trigger about one -- *"a trap attacks you"*, *"a hazard,
    object or trap within 5 squares of you triggers"*, *"a trap or hazard
    damages you while a nonminion is adjacent"* -- had no arrangement
    between them, and five reported UNUSED.

    `content.terrain.arm` is the door and does the whole thing: it puts a
    trap in a square and has it attack whoever steps on it, through
    `resolve.attack` **with the trap itself as the attacker** -- which is
    what `query.is_trap` asks and what every one of these predicates
    reads. So the arrangement is one `arm` and one `walk`.

    The square has to be free of *creatures* and the trap does not make it
    otherwise, which is `arm`'s own design note: "a trap that owned its
    square could never be walked into, and being walked into is the whole
    of how it goes off".

    **Squares beside another creature first**, for the row that wants a
    witness: `p16468` reads "while a nonminion is adjacent", so a trap
    sprung in an empty corner satisfies everything except the clause it is
    about. Measured: 2 of 3 fire from any free neighbour and the third only
    from one beside somebody.

    The level comes off the row, so a level-9 row springs a trap worth its
    board rather than the level-1 default.
    """
    from combat_engine.content.terrain import arm
    from combat_engine.engine.components import Position as _Position
    from combat_engine.engine.grid import neighbours
    from combat_engine.engine.movement import walk as _walk
    from combat_engine.engine.query import creatures as _creatures

    declared = get(ref)
    if declared is None or not declared.triggers:
        return False
    if not _WANTS_A_TRAP.search(declared.trigger or ""):
        return False
    spot = world.get(caster, _Position)
    if spot is None:
        return False
    home = spot.square
    others = [
        o for o in _creatures(world)
        if o != caster and world.get(o, _Position) is not None
    ]

    def beside_somebody(sq: tuple[int, int]) -> bool:
        return any(
            max(abs(world.get(o, _Position).square[0] - sq[0]),
                abs(world.get(o, _Position).square[1] - sq[1])) <= 1
            for o in others
        )

    free = [
        sq for sq in sorted(neighbours(home))
        if world.grid.inside(sq) and world.grid.occupant(sq) is None
    ]
    for where in sorted(free, key=lambda sq: (not beside_somebody(sq), sq))[:3]:
        arm(world, where, level=max(1, declared.level or 1))
        _walk(world, caster, [where])
        if _fired(world, ref, cursor):
            return True
        _back_to(world, caster, home)
    return False


_NAMED_DEFENCE = re.compile(r"\b(Will|Fortitude|Reflex)\b")

#: Plain low-level monster attacks that target something other than AC, to
#: lend a foe that has none. Every board foe holds exactly **one** attack
#: row and all of them are `vs ac`, so without this no provocation on this
#: board can produce a hit against another defence at all.
_DEFENCE_SWINGS = {
    "Will": ("m235a2", "m238a2", "m4991a2"),
    "Fortitude": ("m3054a1", "m376a1", "m235a1"),
    "Reflex": ("m4881a2", "m668a1", "m150a2"),
}


def _hit_against_a_defence(world, caster: int, ref: str, cursor: int) -> bool:  # noqa: ANN001
    """Have a foe hit the caster against the defence its trigger names.

    *"An enemy hits your Will with an attack"*, *"an enemy attack targets
    your Will"*, *"an enemy hits your Fortitude, Reflex or Will"* -- 33
    rows print one of these and none of them could ever fire, for a reason
    that is one line to check and was never checked: **every foe this
    board fields holds exactly one attack row, and all of them are `vs
    ac`.** The basic attack is `vs ac` too, so no arrangement of swinging
    on this board produces a hit against another defence.

    So the foe is lent one, which is `_range_lenders`' idiom in the same
    file and for the same kind of reason -- the board cannot field every
    shape a trigger names, and borrowing one row is cheaper and more
    honest than building a creature to carry it. Put back afterwards
    whether or not it fired.

    **Only the defences the sentence names.** A row reading "your Will"
    gets the Will swings and nothing else, so the common case is three
    swings rather than nine.

    Measured over nine rows in this family that no pass could reach: six
    fire.

    **The three that did not are now all nine, and two of them had been
    firing for a while with this docstring saying otherwise.** It read
    *"`p12364` wants no ally adjacent, `p9969` a melee attack
    specifically, `p1043` a hit read off `AttackRolled`"*; re-measured at
    `24e97043`, `p12364` and `p9969` fire and only `p1043` did not. So two
    of the three diagnoses were descriptions of a board that had since
    moved, and a reader would have gone looking for a melee-specific
    swing that was not needed.

    `p1043` wanted none of those things either: it wanted the caster to
    have an **immediate action left**. `_free_the_immediate` is the fix
    and it is planted -- neutering that helper is the one change that puts
    `p1043` back to UNUSED while these two stay green.
    """
    import contextlib as _ctx

    from combat_engine.engine.query import enemies as _foes

    declared = get(ref)
    if declared is None or not declared.triggers:
        return False
    said = declared.trigger or ""
    wanted = set(_NAMED_DEFENCE.findall(said))
    if not wanted:
        return False

    foes = [f for f in _foes(world, caster) if alive(world, f)]
    if not foes:
        return False
    known = world.get(foes[0], Powers)
    if known is None:
        return False

    was = getattr(world.rng, "loaded", None)
    try:
        for defence in sorted(wanted):
            for lend in _DEFENCE_SWINGS.get(defence, ()):
                lent = lend not in known.known
                if lent:
                    known.known.append(lend)
                try:
                    for face in (18, 3):
                        world.rng.loaded = face
                        _revive_everyone(world, caster)
                        _free_the_immediate(world, caster)
                        with _ctx.suppress(Exception):
                            _swing_from_reach(world, foes[0], caster, lend)
                        if _fired(world, ref, cursor):
                            return True
                finally:
                    if lent:
                        with _ctx.suppress(ValueError):
                            known.known.remove(lend)
    finally:
        if was is None:
            if hasattr(world.rng, "loaded"):
                world.rng.loaded = None
        else:
            world.rng.loaded = was
    return False


#: What a row watches that waits for a blow, on its owner or near it.
_BLOW = re.compile(r"\.watch\(\s*(?:events\.)?"
                   r"(?:AttackDeclared|AttackRolled|Hit|Miss|DamageRolled|DamageApplied"
                   r"|DamageSpared)\b")


def _waits_for_a_blow(ref: str) -> bool:
    """Does this row's body watch for an attack or for damage?"""
    declared = get(ref)
    return declared is not None and bool(
        _BLOW.search(_without_docstrings(_source_of(declared.body, ref))))


def _is_me(node: ast.expr) -> bool:
    return ast.unparse(node) in ("me", "c.me")


def _is_a_target(node: ast.expr) -> bool:
    return ast.unparse(node).endswith(".target") or (
        isinstance(node, ast.Call) and ast.unparse(node.func) == "getattr"
        and len(node.args) > 1 and ast.unparse(node.args[1]) == "'target'")


@cache
def _asks_after_its_owner(ref: str) -> bool:
    """Does a row that waits for a blow go on only if its owner is the target? #2648.

    Either `if target == me: ...`, or `if target != me: return`. The other way round, a
    row that leaves its owner *out* of it, is not one.
    """
    declared = get(ref)
    if declared is None or not _waits_for_a_blow(ref):
        return False
    try:
        tree = ast.parse(textwrap.dedent(_source_of(declared.body, ref)))
    except (SyntaxError, ValueError):
        return False
    guards = {id(sub) for node in ast.walk(tree) if isinstance(node, ast.If)
              and all(isinstance(line, ast.Return | ast.Continue) for line in node.body)
              for sub in ast.walk(node.test)}
    for node in ast.walk(tree):
        if not isinstance(node, ast.Compare) or len(node.ops) != 1:
            continue
        sides = (node.left, node.comparators[0])
        if any(map(_is_me, sides)) and any(map(_is_a_target, sides)):
            wanted = ast.NotEq if id(node) in guards else ast.Eq
            if isinstance(node.ops[0], wanted):
                return True
    return False


class _Answers:
    """Counts what one row's own watches change while `on` is set. #2648.

    A change is an event, an effect laid or ended, or a field of the blow rewritten: what
    `Cast.watch` itself asks for `once=`. A handler that only keeps a tally changed nothing.
    """

    def __init__(self, ref: str) -> None:
        self.ref, self.on, self.count = ref, False, 0

    @staticmethod
    def _look(world, ev: object) -> tuple:  # noqa: ANN001
        def flat(thing: object) -> dict:
            return {k: v.copy() if isinstance(v, dict | list | set) else v
                    for k, v in getattr(thing, "__dict__", {}).items()}

        return (len(world.bus.log), list(world.effects.live),
                flat(ev), flat(getattr(ev, "result", None)))

    def told(self, world, fn: Callable[[object], object]) -> Callable:  # noqa: ANN001
        @wraps(fn)
        def heard(ev: object) -> object:
            if not self.on:
                return fn(ev)
            was = self._look(world, ev)
            out = fn(ev)
            self.count += self._look(world, ev) != was
            return out

        return heard

    @contextlib.contextmanager
    def listening(self) -> Generator[None]:
        """Wrap whatever the row hands to `c.watch`, for as long as it is audited."""
        real = Cast.watch

        @wraps(real)
        def watch(c, event, fn, **how):  # noqa: ANN001, ANN003, ANN202
            return real(c, event, self.told(c.world, fn) if c.ref == self.ref else fn, **how)

        with mock.patch.object(Cast, "watch", watch):
            yield


def _strike_the_owner(world, caster: int) -> int:  # noqa: ANN001
    """Have a foe hit, crit and miss the caster, beside it, from range and with each kind
    of blow in `_KIND_SWINGS`, at full health and badly hurt. How many were rolled. #2559.

    A row that waits for a blow on its owner was laid and never answered one: 344 of them,
    and one crashed there. Nothing here is credited to the row, so no verdict can come out
    better for it, and nothing is caught, or it would not be seen. What the row's watch did
    about the blows is `Result.answered`.

    The next foe tries if the row has left the nearest one unable to strike.
    """
    from combat_engine.engine.events import AttackRolled

    was = getattr(world.rng, "loaded", None)
    try:
        for foe in sorted(_foes(world, caster),
                          key=lambda f: (distance_between(world, caster, f), f)):
            cursor = len(world.bus.log)
            _strikes_from(world, foe, caster)
            blows = sum(isinstance(e, AttackRolled) and e.target == caster
                        and e.attacker == foe for e in world.bus.log[cursor:])
            if blows:
                return blows
    finally:
        world.rng.loaded = was
    return 0


#: What the struck creature's hit points are raised to, so that no blow here ends it. A
#: minion fell to the first one, its watch went with it, and the other thirty-odd blows
#: struck a creature with nothing left to answer with. #2648.
_STURDY = 600


def _strikes_from(world, foe: int, caster: int) -> None:  # noqa: ANN001
    from combat_engine.engine import Conditions, Health

    health, known = world.get(caster, Health), world.get(foe, Powers)
    if health is None or known is None:
        return

    def blow(swing: str, hp: int, face: int) -> None:
        _revive_everyone(world, caster)
        conds = world.get(caster, Conditions)
        if conds is not None:
            conds.counts.clear()
        health.hp = hp
        world.rng.loaded = face
        _swing_from_reach(world, foe, caster, swing)

    shots = [r for r in _range_lenders() if (p := get(r)) is not None and p.level][:1]
    kinds = [lend for lend, *_ in _KIND_SWINGS.values()]
    printed = health.max_hp
    health.max_hp = max(printed, _STURDY)
    try:
        for swing in ("mba", *shots, *kinds):
            lent = swing not in known.known
            if lent:
                known.known.append(swing)
            try:
                for hurt in (False, True):
                    for face in (20, 17, 2):
                        # A reaction that turns blows aside does it once, and the rest land.
                        if not hurt:
                            _free_the_immediate(world, caster)
                        blow(swing, health.max_hp // 3 if hurt else health.max_hp, face)
            finally:
                if lent and swing in known.known:
                    known.known.remove(swing)
    finally:
        health.max_hp = printed
    # And one that ends it, last, for whatever waits for that.
    blow("mba", 1, 17)


def _free_the_immediate(world, caster: int) -> None:  # noqa: ANN001
    """Give the caster its immediate action back.

    **A pass that calls `_fired` instead of `probe` has to do this itself**,
    and the three passes below did not until `p7382` showed what it costs.
    `probe()` in `_provoke_passes` clears these two stamps after every
    attempt, so by the time a late pass runs the caster has usually spent
    its immediate action on some earlier provocation -- and a printed
    *interrupt* or *reaction* then cannot be offered however perfectly the
    board is arranged.

    It is invisible in the worst way: the arrangement is right, the
    triggering event is in the log, the row is simply not asked. `p7382`
    ("the creature you marked hits you") was traced to the mark held, the
    hit landed, and the row silent -- the only thing missing was an action
    to answer with.

    Both stamps, because the two limits are different: `immediate_round`
    is per round and `opportunity_turn` is per other creature's turn, and a
    row refused for either reads the same from outside. `-1` is the unspent
    value, which is what `probe()` writes.
    """
    from combat_engine.engine import Budget

    budget = world.get(caster, Budget)
    if budget is not None:
        budget.immediate_round = -1
        budget.opportunity_turn = -1


#: Lender rows for `_hit_by_a_named_kind`, one damage type or keyword each.
#: Every one is an at-will monster attack carrying that word, found off
#: `dsl.REGISTRY` rather than chosen -- the same bargain `_DEFENCE_SWINGS`
#: makes, and for the same reason: this board fields foes whose only
#: attack is an untyped `vs ac` basic, so no arrangement of swinging it
#: produces a hit of a named kind.
#:
#: **Five kinds, not the whole damage table.** These are the five the
#: unreachable rows actually name and the five whose lenders have been
#: driven. A sixth is two lines and a probe; adding one untested would put
#: a ref in here that may not carry the word its key claims.
_KIND_SWINGS = {
    "necrotic": ("m5053a1", "m382a1"),
    "radiant": ("m235a1", "m4592a2"),
    "charm": ("m4991a2", "m4692a1"),
    "psychic": ("m668a1", "m5034a2"),
    "fear": ("m235a2", "m4592a2"),
}

_WANTS_A_KIND = re.compile(
    r"\b(necrotic|radiant|charm|psychic|fear)\b", re.I
)


def _hit_by_a_named_kind(world, caster: int, ref: str, cursor: int) -> bool:  # noqa: ANN001
    """Have a foe hit the caster with an attack of the kind its trigger names.

    `_hit_against_a_defence`'s argument, one column over. That pass lends a
    row to reach a defence the board cannot roll against; this lends one to
    reach a *damage type or keyword* the board cannot deal, and the reason
    is the same line: every foe here holds one attack and it is an untyped
    `vs ac` basic.

    Measured over the four rows in this family that no pass could reach:

        p9336   "hit by a necrotic or a radiant attack"    fires
        p16438  "hit by a charm or a psychic attack"       fires
        p13693  "the target of an enemy's fear effect"     fires

    `p1043` ("hit by an attack against your Will") is **not** in this
    family and was never short of a lender -- the Will swings in
    `_hit_against_a_defence` had always reached it. What it lacked was an
    immediate action to answer with, which `_free_the_immediate` gives
    back. Said here because it sits one word away from this gate and the
    obvious guess is that it wants a kind.

    Planted: emptying `_KIND_SWINGS` puts all three above back to UNUSED.

    **Only the kinds the sentence names**, as the defence pass does, so the
    common case is two swings rather than ten.
    """
    import contextlib as _ctx

    from combat_engine.engine.components import Powers

    declared = get(ref)
    if declared is None or not declared.triggers:
        return False
    wanted = {w.lower() for w in _WANTS_A_KIND.findall(declared.trigger or "")}
    if not wanted:
        return False

    foes = [f for f in _foes(world, caster) if alive(world, f)]
    if not foes:
        return False
    known = world.get(foes[0], Powers)
    if known is None:
        return False

    was = getattr(world.rng, "loaded", None)
    try:
        for kind in sorted(wanted):
            for lend in _KIND_SWINGS.get(kind, ()):
                lent = lend not in known.known
                if lent:
                    known.known.append(lend)
                try:
                    world.rng.loaded = 20
                    _revive_everyone(world, caster)
                    _free_the_immediate(world, caster)
                    with _ctx.suppress(Exception):
                        _swing_from_reach(world, foes[0], caster, lend)
                    if _fired(world, ref, cursor):
                        return True
                finally:
                    if lent:
                        with _ctx.suppress(ValueError):
                            known.known.remove(lend)
    finally:
        if was is None:
            if hasattr(world.rng, "loaded"):
                world.rng.loaded = None
        else:
            world.rng.loaded = was
    return False


def _mark_for(world, marker: int, foe: int) -> Callable[[], None]:  # noqa: ANN001
    """Make sure `foe` is marked **by `marker`**, and hand back the undo.

    The counterpart to `_mark_if_unmarked` below, for the arrangements that
    need a *particular* marker rather than any. `p4380` reads "you hit an
    enemy an **ally** has marked", so a mark the caster holds makes that
    sentence false and has to be swapped out -- and `Relations` allows one
    marker at a time, so swapping is the only way to say it.

    Three cases, and the first is the one that keeps `p16176b` working:

    * `marker` already holds it -- **touch nothing**, which leaves the
      `via` as whatever row laid it. That is what the row reads.
    * somebody else holds it -- lay ours, and put theirs back afterwards
      with its original `via`.
    * nobody holds it -- lay ours and clear it afterwards.

    Returning a thunk rather than a bool because the restore is no longer
    one line: `clear` then `set` with the recorded `via`, in that order,
    since `set` supersedes.
    """
    from combat_engine.engine.types import Relation

    sources = list(world.relations.sources(Relation.MARKED_BY, foe))
    if marker in sources:
        return lambda: None
    prior = [
        (s, world.relations.via(Relation.MARKED_BY, s, foe)) for s in sources
    ]
    world.relations.set(Relation.MARKED_BY, marker, foe, via="audit:mark")

    def undo() -> None:
        world.relations.clear(Relation.MARKED_BY, marker, foe, "audit")
        for who, via in prior:
            world.relations.set(Relation.MARKED_BY, who, foe, via=via)

    return undo


def _mark_if_unmarked(world, marker: int, foe: int) -> bool:  # noqa: ANN001
    """Mark `foe` only if nobody has already, and say whether we did.

    **`relations.set` is destructive to a mark that already exists**, in two
    ways that both cost a row:

    * it supersedes another marker -- `Relations.set` clears any other
      source's `MARKED_BY` on the same target before laying its own, by
      design, because a creature allows one marker;
    * and on a mark the *same* source already holds it **overwrites the
      `via`**, which is the card the mark answers to. `c.marked(via=...)`
      compares exactly that string.

    So laying `via="audit:mark"` over a mark a row's own parent power had
    just laid leaves the relation intact and the row unable to recognise
    it. `p16176b` is the worked case and the wide sweep is what found it:
    its Requirement is "the p16176 power must be active" **and** its
    trigger is "the marked enemy moves willingly on its turn", so
    `_pose_the_parent_power` put the parent up, the parent marked a foe,
    and this pass then relabelled that mark as the harness's. The row had
    been firing and went to UNUSED.

    Returning whether we laid it is what keeps the caller's cleanup
    honest: clearing a mark we did not lay is the same destruction one
    step later.
    """
    from combat_engine.engine.types import Relation

    if world.relations.anyone(Relation.MARKED_BY, foe):
        return False
    world.relations.set(Relation.MARKED_BY, marker, foe, via="audit:mark")
    return True


def _a_marked_foe_acts(world, caster: int, ref: str, cursor: int) -> bool:  # noqa: ANN001
    """Mark a foe, then have it do the thing the row's trigger watches.

    **Nobody on this board marks.** The caster's hand is dealt and a mark
    is laid by a row's body, so unless the dealt hand happens to hold a
    marking power the relation is never set -- and `KNOWN_SILENT` has
    carried *"nobody here marks"* as an excuse for three rows for as long
    as it has existed. Five power rows print a trigger about a marked
    enemy and not one of them could ever fire.

    The mark goes on with `relations.set(Relation.MARKED_BY, ...)`, which
    is what `c.mark` reaches in the end, so the condition is derived and
    `resolve`'s -2 applies exactly as in play. Taken off afterwards
    whether or not it fired.

    Four arrangements, because the five sentences ask four different
    things. Measured:

        p13554  "a marked enemy shifts, or attacks an ally and not you"  fires
        p7258   "an enemy you marked attacks without you among targets"  fires
        p7382   "the creature you marked hits you"                       fires
        p4380   "you hit an enemy an ally has marked"                    fires
        p5094   "a marked enemy within 5 squares attacks, not you"       no

    **The mark itself is load-bearing for two of the four, not all four**,
    and the plant is what said so rather than the reasoning above. With
    every `relations.set` in here replaced by a no-op, `p7382` and `p4380`
    go back to UNUSED and `p13554` and `p7258` stay green -- so what
    reaches those two is the rest of what this pass does: a foe swinging
    at an **ally** on a loaded die, with the caster's immediate action
    given back. Neither of those existed for them before.

    Written down because the pass is named for the mark and a reader
    deleting the two `set` calls would see two rows hold and conclude the
    plant had failed.

    `p5094` is the one left, and the thing it adds over `p7258` is a range
    band -- so the arrangement it wants is the foe *kept* within 5 squares
    of the caster while swinging at somebody else, which `_swing_from_reach`
    undoes by stepping the attacker beside its target. Not chased here.
    """
    import contextlib as _ctx

    from combat_engine.engine.components import Position, Powers
    from combat_engine.engine.movement import shift
    from combat_engine.engine.types import Relation

    declared = get(ref)
    if declared is None or not declared.triggers:
        return False
    if "mark" not in (declared.trigger or "").lower():
        return False

    foes = [f for f in _foes(world, caster) if alive(world, f)]
    mates = [a for a in _allies_of(world, caster) if a != caster]
    if not foes or not mates:
        return False
    foe, mate = foes[0], mates[0]

    def swung(marker: int, attacker: int, target: int) -> bool:
        """One arrangement: `marker` marks `foe`, then `attacker` swings."""
        _revive_everyone(world, caster)
        _free_the_immediate(world, caster)
        undo = _mark_for(world, marker, foe)
        try:
            known = world.get(attacker, Powers)
            if known is None or not known.basic:
                return False
            world.rng.loaded = 20
            with _ctx.suppress(Exception):
                _swing_from_reach(world, attacker, target, known.basic)
            return _fired(world, ref, cursor)
        finally:
            world.rng.loaded = None
            undo()

    was = getattr(world.rng, "loaded", None)
    try:
        # The marked foe swings at an ally -- "attacks and not you" -- then
        # at the caster, which is the other half of the family. The caster
        # marks for both: these sentences say "an enemy you have marked".
        for target in (mate, caster):
            if swung(caster, foe, target):
                return True

        # **An ALLY marks, and the caster hits.** `p4380` reads "you hit an
        # enemy an ally has marked", so the marker has to be somebody else
        # -- a mark laid by the caster makes that sentence false, and the
        # relation allows one marker at a time, so this cannot be folded
        # into the loop above.
        if swung(mate, caster, foe):
            return True

        # A marked foe *moving*, which no swing produces. On its own turn,
        # for the reason the shift loop in `_provoke_passes` records: the
        # commonest predicate in the family asks `world.turn == ev.actor`.
        _revive_everyone(world, caster)
        _free_the_immediate(world, caster)
        _mine = _mark_if_unmarked(world, caster, foe)
        seat = world.get(foe, Position)
        _was_turn = world.turn
        try:
            if seat is not None:
                _home = seat.square
                world.turn = foe
                for sq in sorted(world.reachable_squares(foe, 1)):
                    shift(world, foe, sq)
                    if _fired(world, ref, cursor):
                        return True
                _back_to(world, foe, _home)
        finally:
            world.turn = _was_turn
            if _mine:
                world.relations.clear(Relation.MARKED_BY, caster, foe, "audit")
    finally:
        if was is None:
            if hasattr(world.rng, "loaded"):
                world.rng.loaded = None
        else:
            world.rng.loaded = was
    return False


def _the_caster_assumes_a_form(world, caster: int, ref: str, cursor: int) -> bool:  # noqa: ANN001
    """Put the caster in beast form, for a row whose body asks about it.

    **The board never assumed a shape and nothing said so.** `#1657`:
    `f1872` prints *"an enemy damages you with a melee attack"* and its
    body returns unless `in_beast_form`, so the trigger was provoked
    correctly, the body ran, and the row declined on its first line --
    reported SILENT while being right. Measured: 70 declared rows read
    `in_beast_form` and **59 fire**, which is why this looked like a row
    problem rather than a harness one. The 59 fire for other reasons --
    a modifier laid behind a `when=` is laid whether or not the gate is
    ever true -- so the count said nothing about the gate.

    `audit.py` has `_WANTS_BEAST`, and that is a different question: it
    matches `comp:N`, a beast **companion**, not the druid's shape.
    Nothing here applied `forms.BEAST` at all.

    **Late and gated on the word, which is what keeps it free.** The same
    arrangement `_an_opportunity_attack_lands` below carries and for the
    same reason: assuming a form ends the shape the creature was in and
    imposes the printed weapon restriction, so it is exactly the
    perturbation that cost `i3015p1` and `p4875` their verdicts when the
    charge pass did its work early. Only a row whose own source reads
    `in_beast_form` reaches it, and only when nothing above has already
    fired the row.

    The engine's own helper does the work, not a hand-laid effect:
    `forms.take_beast_form` is how all 13 of its callers get a druid into
    the shape, and it carries the printed restriction that a hand-laid
    label would skip.
    """
    import contextlib as _ctx

    declared = get(ref)
    if declared is None:
        return False
    try:
        body = inspect.getsource(declared.body)
    except Exception:
        return False
    if "in_beast_form" not in body:
        return False

    from combat_engine.content.powers.druid.forms import (
        in_beast_form,
        take_beast_form,
    )
    from combat_engine.engine.cast import Cast

    if in_beast_form(world, caster):
        return False
    with _ctx.suppress(Exception):
        take_beast_form(Cast(world=world, me=caster, ref=ref))
    if not in_beast_form(world, caster):
        return False
    # Everything the ordinary passes do, now that the shape is on. The
    # cheap ones only: this runs for 70 rows of 23,902 and the point is
    # the gate, not a second full sweep of provocations.
    _free_the_immediate(world, caster)
    if _does_the_ordinary_things(world, caster, ref, cursor):
        return True
    foes = [f for f in _foes(world, caster) if alive(world, f)]
    mates = [a for a in _allies_of(world, caster) if a != caster]
    # **Built as a list, which is `typecheck.py` catching a real crash.**
    # The first draft wrote this as a sum of conditional tuples, and the
    # `foes`-empty branch contributed a bare `()` -- so `for hitter,
    # victim in ((),)` raises *"not enough values to unpack"* on a board
    # with nobody to swing. `ty` named it `invalid-assignment` before any
    # such board was posed; it is the `pose()`-returning-`()` shape this
    # project has already paid for once.
    pairs: list[tuple[int, int]] = []
    if foes:
        pairs.append((foes[0], caster))
        pairs.append((caster, foes[0]))
        if mates:
            pairs.append((foes[0], mates[0]))
    for hitter, victim in pairs:
        _revive_everyone(world, caster)
        _free_the_immediate(world, caster)
        with _ctx.suppress(Exception):
            known = world.get(hitter, Powers)
            _swing_from_reach(world, hitter, victim,
                              known.basic if known else "mba")
        if _did_something(world, ref, cursor):
            return True
    return False


def _an_opportunity_attack_lands(world, caster: int, ref: str, cursor: int) -> bool:  # noqa: ANN001
    """The two opportunity attacks the pairs in `_provoke_passes` cannot make.

    That block swings three pairs -- caster at a foe, foe at the caster,
    and an ally at a foe -- which covers *making* one and *being hit by*
    one. Two printed sentences are answered by none of them:

        p10285  "an ally is hit by an opportunity attack"        fires
        p2538   "an adjacent enemy hits an ally with an OA"      fires
        p16630  "you hit an enemy with an opportunity attack"    fires

    The first wants a **foe swinging at an ally**, which is the one
    direction the pairs leave out. The second wants that *and* the foe
    adjacent to the caster, which `_swing_from_reach` will not produce on
    its own -- it steps the attacker beside its **target**, so a foe sent
    to hit an ally ends up beside the ally and nowhere near the caster.
    The third wants the caster's own opportunity attack to **hit**, and the
    pairs swing it on an unloaded die.

    So the ally is stood beside the caster and the foe diagonally beside
    both, which is the only arrangement that makes "adjacent enemy" and
    "hits an ally" true at once. Everybody goes back afterwards.

    **Late and gated on the word, which is what keeps it free.** Loading
    the die and moving two creatures is exactly the perturbation that cost
    `i3015p1` and `p4875` their verdicts when the charge pass did it
    early, so this runs only for a row whose own trigger says
    "opportunity" and only if nothing above fired it.
    """
    import contextlib as _ctx

    from combat_engine.engine.components import Position, Powers

    declared = get(ref)
    if declared is None or not declared.triggers:
        return False
    if "opportunity" not in (declared.trigger or "").lower():
        return False

    foes = [f for f in _foes(world, caster) if alive(world, f)]
    mates = [a for a in _allies_of(world, caster) if a != caster]
    if not foes or not mates:
        return False
    foe, mate = foes[0], mates[0]

    def basic_of(eid: int) -> str:
        known = world.get(eid, Powers)
        return known.basic if known else ""

    was = getattr(world.rng, "loaded", None)
    _seats = {
        who: seat.square
        for who in (caster, foe, mate)
        if (seat := world.get(who, Position)) is not None
    }
    try:
        # A foe's opportunity attack against an ally, plainly, and then
        # with the die loaded -- `p10285` has been seen to need each on a
        # different seed, so one is not a superset of the other.
        for face in (None, 20):
            _revive_everyone(world, caster)
            _free_the_immediate(world, caster)
            world.rng.loaded = face
            with _ctx.suppress(Exception):
                _swing_from_reach(world, foe, mate, basic_of(foe),
                                  opportunity=True)
            if _did_something(world, ref, cursor):
                return True

        # The caster's own, landed.
        _revive_everyone(world, caster)
        _free_the_immediate(world, caster)
        world.rng.loaded = 20
        with _ctx.suppress(Exception):
            _swing_from_reach(world, caster, foe, basic_of(caster),
                              opportunity=True)
        if _did_something(world, ref, cursor):
            return True

        # "An **adjacent** enemy hits an ally": the ally beside the caster
        # and the foe diagonally beside both, so the foe is already in
        # reach and `_swing_from_reach` moves nobody.
        if (home := _seats.get(caster)) is not None:
            _revive_everyone(world, caster)
            _free_the_immediate(world, caster)
            cx, cy = home
            with _ctx.suppress(Exception):
                place(world, mate, Square((cx + 1, cy)))
                place(world, foe, Square((cx + 1, cy + 1)))
                world.rng.loaded = 20
                _swing_from_reach(world, foe, mate, basic_of(foe),
                                  opportunity=True)
            if _did_something(world, ref, cursor):
                return True
    finally:
        if was is None:
            if hasattr(world.rng, "loaded"):
                world.rng.loaded = None
        else:
            world.rng.loaded = was
        for who, home in _seats.items():
            _back_to(world, who, home)
    return False


#: Set while `_lays_an_ally_dying` has an ally on the floor, because that
#: pass re-runs `_provoke_passes` and would otherwise reach itself forever.
_ALLY_IS_DYING = False


def _lays_an_ally_dying(world, caster: int, ref: str, cursor: int) -> bool:  # noqa: ANN001
    """Put an ally on the floor, for a row whose printed trigger is one.

    **Nobody on this board ever goes to dying**, and the excuse list has
    said so in prose since `m5825a4` -- *"finishes a dying humanoid; nobody
    here is dying"*. So every row printing "an adjacent dying ally", "a
    dying creature" or a stabilisation reported SILENT or UNUSED while
    being perfectly correct. `i2273p1` is the one that surfaced it: its
    probe heals a dying ally for the printed 5 plus a surge, and on this
    board it returns at its own guard.

    Gated on the row **mentioning** it, for `_rolls_checks`' reason: this
    costs a `Health` write and a re-provocation, and running it for every
    triggered row in the tree would be most of the audit's time. The gate
    is a source read rather than an event-class test, because a dying
    creature is a **state** and the rows that want it ask in a dozen
    different ways -- `c.dying`, `c.stabilise`, a `Health.hp` comparison --
    so there is no one event to key on. A text gate goes stale the day
    somebody spells it differently, which is the honest cost and is cheaper
    than the alternative of posing it always.

    Restored in a `finally`, so a row that raises cannot leave the next one
    looking at a corpse -- the hazard `_provoke`'s own wrapper records.

    **Re-entrant, and guarded for it.** This pass re-runs
    `_provoke_passes`, which reaches this pass again -- so without the
    flag it recurses until Python stops it, and the first version did. The
    guard is a module-level bool rather than a parameter for
    `_SPEND_FOR_REAL`'s reason: the passes beneath do not choose, the row
    does, once.
    """
    import inspect

    from combat_engine.engine.components import Health

    global _ALLY_IS_DYING
    if _ALLY_IS_DYING:
        return False
    declared = get(ref)
    if declared is None:
        return False
    try:
        body = inspect.getsource(declared.body)
    except (OSError, TypeError):
        return False
    if not any(w in body for w in ("dying", "stabilis", "dying_at")):
        return False

    mates = _allies_of(world, caster)
    if not mates:
        return False
    floored = mates[0]
    health = world.get(floored, Health)
    if health is None:
        return False
    was_hp, was_fails = health.hp, health.failures
    # **Adjacent, through the grid.** Most of these cards print "an
    # ADJACENT dying ally", so flooring whoever happens to stand furthest
    # away leaves the body returning at its own guard -- which is exactly
    # what `i2273p1` did: its predicate answered True on the aimed check
    # and the body then found nobody beside the caster. Moved with
    # `grid.place`, not by writing `Position.square`, because a direct
    # write leaves `Grid.occupants` stale and the board reads empty.
    from combat_engine.engine.components import Position
    from combat_engine.engine.query import squares as squares_of
    spot = world.get(floored, Position)
    here = sorted(squares_of(world, caster))
    was_square = spot.square if spot is not None else None
    if spot is not None and here:
        beside = (here[0][0] + 1, here[0][1])
        if world.grid.place(floored, frozenset({beside})):
            spot.square = beside
    # **Below zero, not at it.** `dying_at` is 0 for most creatures and a
    # negative number for a character with a bloodied value, and
    # `query.alive` reads `hp > dying_at` -- so parking it exactly on the
    # line would leave the creature dead rather than dying, which is a
    # different state and the wrong one for every card of this shape.
    # **Through `resolve._check_down`, not by writing `hp` alone.** The
    # rows that want this read `Condition.DYING`, which is a condition the
    # engine applies on the way down -- hand-setting the number leaves a
    # creature on negative hit points that nothing considers dying, and
    # `i2273p1`'s body returned at exactly that guard while its trigger
    # predicate answered True. Same lesson as moving a creature through the
    # grid rather than through `Position.square`: do not hand-write state
    # the engine derives.
    from combat_engine.engine.resolve import _check_down
    health.hp = health.dying_at + 1 if health.dying_at < 0 else 0
    _check_down(world, floored, health)
    _ALLY_IS_DYING = True
    try:
        # **A heal check AT the dying ally, which `_rolls_checks` cannot
        # make.** That pass rolls all 17 skills at two DCs and passes no
        # `target=`, so `SkillCheck.target` is None on every one of them --
        # and a row whose printed trigger is *"a Heal check to steady a
        # dying creature"* reads the target to find out who was steadied.
        # `i2273p1` is that row: it matched nothing until the check was
        # aimed. Both DCs, because the printed clause is about succeeding
        # and a failure is the control.
        from combat_engine.engine.skills import check as roll_check
        for dc in (1, 99):
            roll_check(world, caster, "heal", dc, target=floored)
            if _fired(world, ref, cursor):
                return True
        return _provoke_passes(world, caster, ref, cursor)
    finally:
        _ALLY_IS_DYING = False
        health.hp, health.failures = was_hp, was_fails
        if spot is not None and was_square is not None:
            world.grid.place(floored, frozenset({was_square}))
            spot.square = was_square


def _grabbed_by_a_foe(world, caster: int) -> bool:  # noqa: ANN001
    """Have an enemy take hold of the caster. True if one did.

    The mirror of the grab knob, which holds a spawned dummy
    `grabbed_by=caster`. Rows reading "an escape attempt" or "while you
    are grabbed" want the caster to be the one held, and nothing posed
    that. #1341.
    """
    from combat_engine.engine.cast import Cast as _Cast
    from combat_engine.engine.query import enemies as _foes

    foes = _foes(world, caster)
    if not foes:
        return False
    _Cast(world, foes[0], "audit:provoke").grab(on=caster)
    return True


def _release(world, caster: int) -> None:  # noqa: ANN001
    """Let the caster go again, so the hold does not outlive its pass.

    A creature left grabbed cannot walk, and every pass below this one
    measures a board where it can.
    """
    from combat_engine.engine.types import Relation

    for holder in list(world.relations.sources(Relation.GRABBED_BY, caster)):
        world.relations.clear(Relation.GRABBED_BY, holder, caster)


#: The generic ranged basic. Named rather than searched for: `basic()`
#: answers the creature's own basic, which on this board is always a melee
#: one, and three rows read a ranged attack coming in.
_RANGED_BASIC = "rba"

#: A printed Trigger answering an attack of a SHAPE the board never makes.
#: Every swing this harness throws is a basic -- its own note says "`mba` is
#: all it has" -- so "you are hit by a close or an area attack" could not
#: happen, however many basics went past. Six rows read it. #1341.
_WANTS_SHAPED_ATTACK = re.compile(
    r"close or an? area attack|area or a close attack"
    r"|hit by an? (?:close|area)|(?:close|area) attack hits"
    # **Three sentences this missed, and all three were one synonym
    # short.** The pass worked, the refs below were already proven to
    # catch the caster from the first enemy's square, and `p12162`,
    # `p1284` and `p9299` reported UNUSED for their whole lives because
    # the gate could not read what they printed:
    #
    #     "a burst or blast power that includes you"      p12162
    #     "targeted by a close attack or an area attack"  p1284
    #     "rolls an area or close attack that includes you"   p9299
    #
    # The first two alternatives above want the article -- "close or an
    # area attack" -- so "close attack or an area attack" and "area or
    # close attack" both fall through. All three fire once admitted.
    r"|burst or blast|(?:close|area) attack or an (?:close|area) attack"
    r"|area or close attack|(?:close|area) attack that includes",
    re.I
)

#: One close burst and one area burst, both proven to catch the board's
#: caster from the first enemy's square. Refs rather than a search, because
#: the search is the expensive half and the answer does not move.
_SHAPED_ATTACKS = ("p12949", "p10188")


def _throws_a_shaped_attack(world, caster: int, ref: str, cursor: int) -> bool:  # noqa: ANN001
    """Have an enemy make a close or an area attack, not a basic.

    Gated on the row's printed Trigger naming one, because granting a row
    to a foe and firing it is expensive and six rows want it.

    **Granted to the foe rather than swung bare.** `dsl.use` refuses a row
    the creature does not know -- measured, it returns False -- so the ref
    goes into its `Powers.known` first. That is the same bargain
    `_rolls_checks` makes when it rolls a skill nobody trained.
    """
    from combat_engine.engine.components import Powers
    from combat_engine.engine.query import enemies as _foes

    declared = get(ref)
    if declared is None or not _WANTS_SHAPED_ATTACK.search(
        getattr(declared, "trigger", "") or ""
    ):
        return False
    foes = [f for f in _foes(world, caster) if alive(world, f)]
    if not foes:
        return False
    for shape in _SHAPED_ATTACKS:
        known = world.get(foes[0], Powers)
        if known is None:
            continue
        if shape not in known.known:
            known.known.append(shape)
        use(world, foes[0], shape)
        if _fired(world, ref, cursor):
            return True
    return False


def _rolls_checks(world, caster: int, ref: str, cursor: int) -> bool:  # noqa: ANN001
    """Roll skill checks, for a row whose printed trigger is one.

    Nine rows answer a `SkillCheck` -- "you dislike the result", "an ally
    succeeds", "you or one ally fails" -- and a harness that only swings,
    shoves and walks rolls none, so every one of them reported UNUSED while
    being perfectly correct. Both outcomes are produced: a DC of 1 is beaten
    by any roll and a DC of 99 by none.

    Gated on the row actually watching the event, because the pass is 17
    skills by two DCs by two rollers and running it for every triggered row
    in the tree would be most of the audit's time.
    """
    from combat_engine.engine import Movement
    from combat_engine.engine.events import CheckDeclared, SkillCheck
    from combat_engine.engine.skills import SKILLS
    from combat_engine.engine.skills import ability_check as roll_ability
    from combat_engine.engine.skills import check as roll
    from combat_engine.engine.types import Ability

    declared = get(ref)
    # **`CheckDeclared` as well as `SkillCheck`, and the gate did not know
    # it.** That event is the moment *before* the d20, added in #693 so
    # `f2804` can call odd or even without the face in hand -- and a row
    # triggered on it was excluded here, so it reported UNUSED while the
    # harness rolled 68 checks a few lines further down. A gate listing
    # event classes by name goes stale the day one is added; this is that
    # day. #700.
    watched = (SkillCheck, CheckDeclared)
    if declared is None or not any(
        t.event in watched for t in declared.triggers
    ):
        return False

    # Climbing throughout. `Movement.using` is what a creature is doing
    # rather than what it can do, nothing on this board ever climbs, and one
    # row's trigger is an Athletics check made while on a wall.
    moves = world.get(caster, Movement)
    was = moves.using if moves is not None else ""
    if moves is not None:
        moves.using = "climb"
    try:
        for roller in (caster, *_allies_of(world, caster)[:1]):
            for dc in (1, 99):
                for skill in sorted(SKILLS):
                    roll(world, roller, skill, dc)
                    if _fired(world, ref, cursor):
                        return True
                # **A raw ability check as well, which this pass did not
                # roll.** `skills.ability_check` announces under the key
                # `ability:<name>` -- deliberately, so no skill key can
                # collide with it -- and nothing else in the harness rolls
                # one, so a row triggered on `my_check("ability:int")`
                # reported UNUSED while 68 skill checks went past it.
                # `p9349` is that row. Same staleness as the `CheckDeclared`
                # comment above and for the same reason: the harness knows
                # one of the two things that announce a check. #1210.
                for ability in Ability:
                    roll_ability(world, roller, ability, dc)
                    if _fired(world, ref, cursor):
                        return True
                # **A check WITH A PURPOSE and a check AGAINST SOMEBODY**,
                # both of which `skills.check` takes and this pass passed
                # neither of. Three rows read them and all three reported
                # UNUSED while 68 purposeless, targetless checks went by:
                #
                #   "you fail an athletics check by 5 or more when
                #    swimming or climbing"   -> ev.purpose in (swim, climb)
                #   "you fail a bluff check against a creature"
                #                            -> ev.target
                #
                # The same staleness the `CheckDeclared` and
                # `ability_check` comments above record, a third time: the
                # harness rolled the commonest shape of the event and not
                # the shapes the cards name. #1341.
                for purpose in ("climb", "swim"):
                    roll(world, roller, "athletics", dc, purpose=purpose)
                    if _fired(world, ref, cursor):
                        return True
                # **And an athletics check while something is holding the
                # caster**, which is how `escape.attempt` reads: it rolls
                # through `skills.check` and stamps no purpose, so being
                # held is the only thing that tells an escape from any
                # other athletics check -- `p16518`'s own predicate says
                # exactly that.
                #
                # The grab knob holds a DUMMY `grabbed_by=caster`, which
                # is the other side of the relation and reaches this not
                # at all. The same wrong-side mistake as the surge and
                # condition poses.
                if _grabbed_by_a_foe(world, caster):
                    try:
                        roll(world, roller, "athletics", dc)
                        if _fired(world, ref, cursor):
                            return True
                    finally:
                        _release(world, caster)
                from combat_engine.engine.query import enemies as _foes
                for foe in _foes(world, caster)[:1]:
                    for skill in sorted(SKILLS):
                        roll(world, roller, skill, dc, target=foe)
                        if _fired(world, ref, cursor):
                            return True
    finally:
        if moves is not None:
            moves.using = was
    return False


#: Weapon refs a row's **body** names, by ref.
#:
#: `f2400` says `c.weapon_dice("1d8", ref="w3635")`, and four rows in #663
#: name their weapon this way: every one of them says *"when you wield X, X
#: gets better"*, so `c.weapon_dice` / `c.gains_property` / `c.weapon_range`
#: walk `Gear.weapons` for a match and answer 0 when the board holds none.
#: All four fired the full 48 attempts and emitted nothing.
#:
#: **`proficiency=` is not the fix**, and that is #663's own argument: none of
#: these *grants* proficiency, so declaring it would make the header say
#: something the card does not and `chargen.proficiency` would hand the
#: character an arm it never paid for.
_WANTED_WEAPON: dict[str, tuple[str, ...]] = {}

_WEAPON_REF = re.compile(r'"(w[0-9]+|w:[a-z-]+)"')
#: The cache behind `_wanted_by_word`, the fourth weapon axis. #864.
_WANTED_BY_WORD: dict[str, tuple[str, ...]] = {}
#: A quoted lower-case phrase in a body, which is the shape a printed weapon
#: word takes when a gate names one -- `"heavy blade"`, `"high crit"`.
#: Matched against the printed vocabulary afterwards, never trusted alone.
_QUOTED_WORD = re.compile(r'"([a-z][a-z -]{2,20})"')


def _required_weapon(row: object) -> list[str]:
    """Weapon refs the row's `requires=` closure holds. #708.

    **13 rows name their weapon in the header rather than in the body** --
    `requires=_wielding("w3711")` -- and every one of them is refused before
    its body runs, so the body-source walk below cannot see them at all:

        usable: (False, 'wielding the weapon this chain names')

    `_wielding` is a factory, so `inspect.getsource` on what it returns gives
    the *inner* function, where the ref is a closure variable and not a
    literal. A regex over that source finds 9 of the 13 and misses the four
    that asked for this. The cells hold it, so the cells are what to read --
    a read of structured state instead of of source text, which is the same
    correction #707 needed on the same afternoon.

    Cells hold strings and tuples both, since a row may name a group.

    **And the callable's own source as well**, which is the other four:
    `f3485b`'s family and the `p134xx` run write the gate inline, so the ref
    is a literal where `_wielding`'s is a cell. Reading one and not the other
    found 9 of 13 either way round -- a different 9 each time.
    """
    req = getattr(row, "requires", None)
    if not callable(req):
        return []
    out: list[str] = []
    with contextlib.suppress(OSError, TypeError):
        out.extend(_WEAPON_REF.findall(inspect.getsource(req)))
    for cell in getattr(req, "__closure__", None) or ():
        try:
            held = cell.cell_contents
        except ValueError:          # an empty cell, mid-definition
            continue
        words = (
            [held] if isinstance(held, str)
            else list(held) if isinstance(held, (tuple, list, set, frozenset))
            else []
        )
        for word in words:
            if isinstance(word, str) and _WEAPON_REF.fullmatch(f'"{word}"'):
                out.append(word)
    return out


@cache
def _weapon_vocabulary() -> dict[str, str]:
    """Every printed weapon word, to **one** weapon ref that carries it.

    The word-to-weapon map `_any_weapon` is, widened in the one direction it
    was missing: it matched `arm.group` and `arm.category` and not
    `arm.properties`, so `versatile`, `high crit`, `reach`, `off-hand` and
    `heavy thrown` resolved to nothing even when the right word was in hand.
    11 of #864's 27 rows name one of those five.

    **One weapon per word, picked by sorted ref**, which is the whole reason
    this is a dict rather than a search. A body naming `heavy blade` must not
    multiply into every heavy blade in the table: the axis below already runs
    only for a row that showed nothing on every cheaper arrangement, and it
    costs 3 faces x 2 poses x 8 seeds per weapon. Deterministic so two runs of
    a seed arm the same thing.
    """
    out: dict[str, str] = {}
    for arm in sorted(chargen.PRINTED.values(), key=lambda a: a.ref):
        for word in (arm.group, arm.category, *(arm.properties or ())):
            if word and word not in out:
                out[word] = arm.ref
    return out


#: Printed `Weapon` columns a gate reads off what is in hand, and the
#: column that has to be set for the gate to pass.
_BY_FIELD = ("ranged", "thrown")

#: What `_shoots` asks of a ranged weapon beyond the column being set.
_PROJECTILE_GROUPS = frozenset({"bow", "crossbow", "sling"})


#: `c.element()` -- the build's chosen damage type, which only five legs name.
_ELEMENT_CALL = re.compile(r"\bc\.element\(")

#: What an armed bearer's build is bound to. Fire because it is the element
#: the most legs name and the one a row's own clause is likeliest to mention.
_ARMED_ELEMENT = "fire"


@cache
def _wants_an_element(ref: str) -> bool:
    """Does this row read `Build.element`, so it needs a bearer that has one?

    **The sixth arming knob, and the first about the bearer rather than the
    gear.** `_attempts` varies seed, die face, pose and weapon; it does not
    vary the *build*, so whether a character with an elemental leg turns up
    was left to whichever leg the seed's draw happened to pick. Only five
    legs carry one -- the warlock's elemental and the sorcerer's four -- and
    for an implement item the plausible classes have none, so `i2339x1`
    (`breath = c.element(); if breath is not None:`) took the early return
    on all eight seeds and read silent while being correct. #885.

    **Not more seeds.** `_changed`'s docstring is explicit that the sweep's
    cost has been measured and cannot be tuned away, and raising `TRIES`
    makes every row pay for the odds on a few. The row wants **one
    specific** board, which is what every knob in this family provides.

    Docstrings stripped before the search, the trap `_wanted_by_field` fell
    into and recorded: a note *explaining* that a row has no element would
    otherwise arm one.
    """
    if REGISTRY.get(ref) is None:
        return False
    for who in (ref, *_siblings(ref)):
        body = REGISTRY.get(who)
        if body is None:
            continue
        try:
            src = inspect.getsource(body.body)
        except (OSError, TypeError):
            continue
        code = _without_docstrings(src)
        if _ELEMENT_CALL.search(code):
            return True
        if _reads_a_choice(who):
            return True
    return False


#: A `c.chosen_option(ref)` / `c.chosen_options(ref)` read, by ref.
_CHOICE_CALL = re.compile(r'c\.chosen_options?\(\s*"([^"]+)"')
#: Content helpers that wrap one fixed `BUILD_OPTIONS` ref, so the ref is
#: in the helper and never at the call site. `_CHOICE_CALL` cannot see
#: those, and nine rows across eight files reach `p1448`'s chosen damage
#: type that way. #1630.
_CHOICE_HELPERS = {"breath_type(": "p1448"}


@cache
def _reads_a_choice(ref: str) -> tuple[str, ...]:
    """Which `BUILD_OPTIONS` refs this row reads a recorded choice for.

    The companion to `_ELEMENT_CALL` and part of the same knob: both
    questions are *"which build-time choice does this body read back"*,
    and the board has to have made it before `Encounter.start()` arms the
    row.

    Docstrings stripped, for the reason `_wants_an_element` strips them --
    a note *explaining* that a row reads a choice would otherwise arm
    one, and `#1630` wrote exactly such notes into nine rows.
    """
    body = REGISTRY.get(ref)
    if body is None:
        return ()
    try:
        src = _without_docstrings(inspect.getsource(body.body))
    except (OSError, TypeError):
        return ()
    found = set(_CHOICE_CALL.findall(src))
    found |= {want for call, want in _CHOICE_HELPERS.items() if call in src}
    return tuple(sorted(found))


def _without_docstrings(text: str) -> str:
    """`text` with every docstring removed. See `_wanted_by_field`'s `code`.

    Both imports are function-local, the convention this file keeps for a
    reason: a new module-level import in `audit.py` widens what the impact
    map has to re-record.
    """
    import ast
    import textwrap

    try:
        tree = ast.parse(textwrap.dedent(text))
    except (SyntaxError, ValueError):
        return text
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef | ast.ClassDef | ast.Module):
            doc = ast.get_docstring(node, clean=False)
            if doc:
                text = text.replace(doc, "")
    return text


@cache
def _wanted_by_field(ref: str) -> tuple[str, ...]:
    """Weapon refs for the printed `Weapon` **column** this row's gate reads.

    The fifth way to arm a weapon. `f139`'s whole body is
    `if _shoots(c): c.bonus("range", 5, ...)`, and `_shoots` reads
    `w.ranged and w.group in _PROJECTILE` off `Gear.held`; `f140` asks
    `_throws`, which reads `w.thrown`. Neither names a ref, a word, or
    anything in `requires_text` -- so all four existing knobs answered
    nothing and both rows sat on `silent_refs`.

    **The gate is in a helper, so the read is two hops**, the same as
    `_priced_in_another_class`: the row calls `_shoots`, and `_shoots` is
    where `w.ranged` appears. Reading the row alone finds nothing.

    #629 measured that all 35 of the silent rows which *lay* something are
    guarded on a board condition rather than broken, and named these two as
    the cheap confirmation: *"build the two weapon knobs first and watch
    whether `f139` and `f140` leave the list."*

    One weapon per column, cheapest first, and `ranged` additionally wants
    a projectile group because that is what `_shoots` asks -- a thrown
    dagger has a printed range and is not fired, which is the distinction
    `chargen` keeps two columns for and `_throws`' own docstring records
    getting wrong once.
    """
    row = REGISTRY.get(ref)
    src = _source_of(getattr(row, "body", None), ref)
    if not src:
        return ()
    import ast as _ast
    import textwrap as _tw

    def code(text: str) -> str:
        """`text` with its docstrings taken out.

        **`_throws`' own docstring says `w.ranged`** -- explaining that it
        used to read the wrong column -- so a text search over the helper
        handed `f140` a crossbow as well as a thrown blade. That is the
        trap `_label_gated` uses `ast` to avoid, and not applying it here
        cost a wrong arrangement on the first run.
        """
        try:
            tree = _ast.parse(_tw.dedent(text))
        except (SyntaxError, ValueError):
            return text
        for node in _ast.walk(tree):
            if isinstance(node, _ast.FunctionDef | _ast.ClassDef | _ast.Module):
                doc = _ast.get_docstring(node, clean=False)
                if doc:
                    text = text.replace(doc, "")
        return text

    reached = [code(src)]
    try:
        for node in _ast.walk(_ast.parse(_tw.dedent(src))):
            if isinstance(node, _ast.Call) and isinstance(node.func, _ast.Name):
                helper = _helpers().get(node.func.id)
                if helper:
                    reached.append(code(helper))
    except (SyntaxError, ValueError):
        pass
    text = "\n".join(reached)
    out: list[str] = []
    # **The POLARITY of the read, which this knob used to ignore.** A gate
    # saying `not weapon.ranged` wants a weapon that is **not** ranged, and
    # arming a projectile for it is arming the one thing it refuses. Both
    # bladesinger class features read exactly that -- *"a one-handed melee
    # weapon"*, written `not weapon.ranged and not weapon.two_handed` --
    # and both were handed a hand crossbow and sat on `silent_refs` for
    # it. `#1488`.
    #
    # Measured over the whole registry: **6** rows read a `_BY_FIELD`
    # column under `not`, and 2 of the 6 are on `silent_refs`. Small, and
    # the two are the ones `#1488` is about.
    #
    # **Asked together rather than one column per attempt**, which is the
    # other half. The loop appended one weapon per matched column
    # independently, so a gate wanting *not ranged* **and** *not
    # two-handed* got an attempt satisfying each alone and none
    # satisfying both. One weapon per polarity set is what a conjunction
    # needs.
    wanted: dict[str, bool] = {}
    for column in _BY_FIELD:
        # **`w.<field>`, not any `.<field>`.** The loose form matched
        # `p992` and `f1841`, which have nothing to do with how a weapon
        # reaches -- an over-broad knob costs every one of those rows a set
        # of extra attempts and can credit a row on an arrangement its gate
        # never asked for, which is the direction that matters.
        if not re.search(rf"\b(?:w|weapon|held|wp)\.{column}\b", text):
            continue
        negated = bool(re.search(
            rf"\bnot\s+(?:w|weapon|held|wp)\.{column}\b", text))
        plain = bool(re.search(
            rf"(?<!not )\b(?:w|weapon|held|wp)\.{column}\b", text))
        # Both spellings present means the helper reads it each way --
        # `_throws`' docstring did, which is why the docstrings are
        # stripped above. Take the plain reading, which is what this knob
        # did before and is the safe direction: it arms what the row can
        # use rather than what it refuses.
        wanted[column] = not (negated and not plain)
    if not wanted:
        return ()
    if all(wanted.values()):
        # The original behaviour, unchanged: one weapon per column.
        for column, _want in wanted.items():
            for other, weapon in sorted(chargen.PRINTED.items()):
                if not getattr(weapon, column, None):
                    continue
                if column == "ranged" and weapon.group not in _PROJECTILE_GROUPS:
                    continue
                out.append(other)
                break
        return tuple(out)
    # At least one column is read negated: one weapon satisfying the whole
    # set, plus the **groups** the gate names if it names any.
    groups = _wanted_groups(reached)
    for other, weapon in sorted(chargen.PRINTED.items()):
        if any(bool(getattr(weapon, col, None)) is not want
               for col, want in wanted.items()):
            continue
        if groups and (weapon.group or "") not in groups:
            continue
        out.append(other)
        break
    return tuple(out)


def _reads_a_negated_weapon_column(ref: str) -> tuple[str, ...]:
    """Which `_BY_FIELD` columns this row's gate reads under `not`.

    Public-ish so `drivers.weapon_polarity` can assert the population
    rather than quoting a number this file measured once. Six rows today.
    """
    row = REGISTRY.get(ref)
    src = _source_of(getattr(row, "body", None), ref)
    if not src:
        return ()
    import ast as _ast
    import textwrap as _tw

    reached = [src]
    try:
        for node in _ast.walk(_ast.parse(_tw.dedent(src))):
            if isinstance(node, _ast.Call) and isinstance(node.func, _ast.Name):
                helper = _helpers().get(node.func.id)
                if helper:
                    reached.append(helper)
    except (SyntaxError, ValueError):
        return ()
    text = "\n".join(reached)
    return tuple(
        col for col in _BY_FIELD
        if re.search(rf"\bnot\s+(?:w|weapon|held|wp)\.{col}\b", text)
        and not re.search(rf"(?<!not )\b(?:w|weapon|held|wp)\.{col}\b", text)
    )


def _wanted_groups(reached: list[str]) -> frozenset[str]:
    """The weapon groups a gate names through `w.group in <NAME>`.

    **36 rows read that shape**, measured over the registry, and the
    collection is always a module constant -- `BLADES`, `_SHOOTERS`,
    `_SNEAK_GROUPS`. So the groups are readable without running
    anything: resolve the name in the helper's own globals.

    Used only beside a negated column read, which is the one case where
    this knob has to pick a weapon satisfying a conjunction rather than
    one per column. `cf:wizard-bladesinger-f0` is the row that needs
    both halves: *"a one-handed melee weapon ... that is a light blade or
    a heavy blade"* is two negated columns and a group set, and any one
    of the three alone arms the wrong thing.
    """
    import ast as _ast
    import textwrap as _tw

    names: set[str] = set()
    for chunk in reached:
        try:
            tree = _ast.parse(_tw.dedent(chunk))
        except (SyntaxError, ValueError):
            continue
        for node in _ast.walk(tree):
            if not (isinstance(node, _ast.Compare) and node.ops
                    and isinstance(node.ops[0], _ast.In)):
                continue
            left = node.left
            if not (isinstance(left, _ast.Attribute)
                    and isinstance(left.value, _ast.Name)
                    and left.value.id in ("w", "weapon", "held", "wp")
                    and left.attr == "group"):
                continue
            right = node.comparators[0]
            if isinstance(right, _ast.Name):
                names.add(right.id)
    if not names:
        return frozenset()
    out: set[str] = set()
    for holder in _helper_globals():
        for name in names:
            got = holder.get(name)
            if isinstance(got, (set, frozenset, tuple, list)):
                out |= {str(x) for x in got if isinstance(x, str)}
    return frozenset(out)


def _wanted_by_declaration(ref: str) -> tuple[str, ...]:
    """A launcher for a row whose **header** says it reaches with a weapon.

    The sixth weapon axis, and the first to read the *declaration* rather
    than the body. `rba` -- the engine's own ranged basic -- is the row it
    exists for: its body is `c.strike()` and an `instead_of`, naming no
    weapon ref, no printed weapon word and no `Weapon` column, so all five
    knobs above answer nothing and the board offered it no launcher. It
    reported `could not be used on the board at all`, which took
    `--verdicts` to 12 of 13 and is a check that cannot pass. #1068.

    The signal is in the header and is data: `reach.kind == "ranged"` with
    an attack line that picks the ability **by weapon**. A ranged implement
    power resolves its ability from the class, so it does not match; a
    melee weapon row is already served by the arrangements above.

    **Measured before writing it, because "read the declaration" sounds
    corpus-wide and is not.** Over all 23,059 declared rows:

        ranged reach                          2,807
        attack line picks by weapon               1
        both -- this axis's whole scope           1   (`rba`)

    So it cannot move any board but `rba`'s. That is why it is a knob here
    rather than a change to `_provoke`: the narrow measurement is what
    makes it safe, and if a later row matches, it wants a launcher for the
    same reason.

    Returns the cheapest projectile weapon, chosen the way
    `_wanted_by_field` chooses one for the `ranged` column -- `PRINTED`
    order, and the group has to be a projectile, because a thrown dagger
    has a printed range and is not fired.
    """
    row = REGISTRY.get(ref)
    if row is None:
        return ()
    if getattr(getattr(row, "reach", None), "kind", "") != "ranged":
        return ()
    attack = getattr(row, "attack", None)
    if attack is None:
        return ()
    from combat_engine.engine.dsl import Pick

    # The field has been spelled differently over the life of `Attack`, so
    # ask for each rather than pin one: a rename here would otherwise make
    # this axis silently answer nothing, which is the failure it was built
    # to fix.
    picks = [getattr(attack, name, None) for name in ("ability", "pick", "by")]
    if not any(p is Pick.BY_WEAPON for p in picks):
        return ()
    for other, weapon in sorted(chargen.PRINTED.items()):
        if getattr(weapon, "ranged", None) and weapon.group in _PROJECTILE_GROUPS:
            return (other,)
    return ()


def _saves_against(ref: str) -> tuple[str, ...]:
    """The condition words this row passes to `c.save(against=)`.

    The board lays exactly one save-ends condition -- `DAZED` on the ally --
    so of the six condition words rows pass, five could never be satisfied.
    Measured: **5 rows** pass a condition word and 3 of them are blocked.

    A quoted `against="<word>"` only, matched against `Condition`'s own
    values, so prose cannot dress a board -- the discipline `_wants_terrain`
    and `_wants_armour` both needed. `DAZED` is excluded by the caller
    because the board already has one.

    Keyword words (`fire`, `poison`, `fear`, `charm`) are deliberately not
    here: they want an effect carrying that keyword, which is a different
    pose, and a condition hold carries no keywords. #1408.
    """
    from combat_engine.engine.types import Condition as _C

    row = get(ref)
    body = _source_of(getattr(row, "body", None), ref)
    if not body:
        return ()
    words = {c.value for c in _C}
    return tuple(sorted({
        w for w in re.findall(r'against\s*=\s*["\']([a-z]+)["\']', body)
        if w in words
    }))


def _wants_terrain(ref: str) -> tuple[str, ...]:
    """The printed terrain words this row's body names, if any.

    **The board is dry, bare and unlit, and nothing ever changed that.**
    `world.terrain` is an empty `set()` on every board `board()` builds, so
    of the **eighteen** words in `cast.TERRAIN_WORDS` exactly one --
    `bright` -- ever answers True, and only because `#539` made it the
    default when no light word is present. The other seventeen are False
    for every row in the corpus, so a clause gated on one has never once
    been reached.

    Thirteen when this was written; the five place words -- `outdoors`,
    `underground`, `urban`, `natural environment`, `natural world` -- were
    added for seven rows that could not spell what their cards print.
    Counting them here rather than restating a number that rots: this
    matches against the live set, so a word added tomorrow is dressed
    without touching this function.

    Measured: **64 rows** name `c.terrain(`. Most of them fire, because a
    row usually has a second clause that does not need the weather -- which
    is exactly why this was invisible. What was untested is the terrain
    clause, not the row.

    Matched against the printed vocabulary rather than guessed, the same way
    `_wanted_by_word` matches weapon words, so a quoted string that happens
    to read like weather cannot dress a board.

    Returns every word the row names, in the order the vocabulary lists
    them, so a row asking about two gets a board for each. Rows naming none
    get an empty tuple and never pay the axis. #1087.
    """
    from combat_engine.engine.cast import TERRAIN_WORDS

    row = get(ref)
    body = _source_of(getattr(row, "body", None), ref)
    # **The printed sentences as well as the body, because the card does
    # not always put the question in the body.** A terrain clause that is
    # part of a printed **Requirement** or **Trigger** belongs in the
    # header -- `requires=(world, eid)` has no `Cast` to ask, which is why
    # `query.terrain` exists -- and six rows write it there through a
    # helper, so `_source_of(row.body)` holds no `terrain(` call at all.
    #
    # Measured: `p11544` and `p11545` had their underground half written
    # and both went straight to UNUSED, because the board stayed dry. The
    # clause was right and nothing could reach it.
    #
    # A bare word is enough **in these two fields and not in the body**,
    # and the asymmetry is the point: `requires_text` and `trigger` are
    # the card's own sentences, so "underground" in one of them is the
    # printed condition. In a body it could be a docstring, which is the
    # case the `terrain("word")` form below exists to exclude.
    said = (f"{getattr(row, 'requires_text', '') or ''} "
            f"{getattr(row, 'trigger', '') or ''}").lower()
    # **And the `requires=` predicate's own source, which is a third place
    # the question lives and the only one nothing read.** A Requirement
    # printed as terrain is written as a gate, and a gate gets
    # `(world, eid)` and **no `Cast`** -- so it cannot call `c.terrain` and
    # the two tests above both miss it. Measured on `i1664p1`, `i1933p1` and
    # `i2022p1`: all three share one predicate, their `requires_text` prints
    # one word and the vocabulary word is a quoted literal in the code --
    # `"aquatic" in getattr(world, "terrain", frozenset())` -- so
    # `_wants_terrain` returned `()` and the board stayed dry.
    #
    # **The needle is the quoted word, not a `terrain(` call.** The sweep
    # that found this recommended matching the call form, which finds
    # nothing here for the reason above. A quoted literal is the same
    # discipline the body test applies for the same reason: it excludes the
    # word appearing in prose. The predicate's own docstring is the worked
    # case -- it says the printed word and never the vocabulary one, so a
    # bare-word match would have been right by luck and a docstring
    # mentioning any of the eighteen would have dressed a board. #1411.
    gate = _source_of(getattr(row, "requires", None), ref)
    if not body and not said.strip() and not gate:
        return ()
    return tuple(
        word for word in sorted(TERRAIN_WORDS)
        # The call, not the bare word: `c.terrain("ice")` dresses a board
        # and the word "ice" in a docstring does not.
        if f'terrain("{word}")' in body or f"terrain('{word}')" in body
        or f'"{word}"' in gate or f"'{word}'" in gate
        or word in said
    )


def _wanted_by_word(ref: str) -> tuple[str, ...]:
    """Weapon refs for the printed weapon **words** this row's body names.

    **The fourth way to arm a weapon, and the three that existed were all
    blind to a feat.** `_hand_it_the_weapon` reads `requires_text` and
    `trigger`; `_wields` reads `power.wields`, which has 333 entries and
    **none** for a feat, because the column is on the `power` table and a
    feat's card is in `feat`; `_wanted_weapon` reads the body for a *ref*.
    A feat whose body says `_holding(c, "heavy blade", prop="high crit")`
    falls through all three, and 27 rows on `silent_refs` are that shape --
    26 of them feats. #864.

    Matched against the printed vocabulary rather than guessed, so a quoted
    string that merely looks like a weapon word cannot arm anything.

    **Scored by how many of the row's words one weapon carries, not by
    picking a weapon per word.** A gate usually names several together --
    `f1841` says `off-hand` *and* `one-handed`, `f2708` says `heavy blade`
    *and* `high crit` -- and it wants **one** weapon satisfying the lot. The
    first draft took the two longest words and mapped each to its own
    weapon, which handed `f1841` a spear and a club and dropped `off-hand`
    entirely: the one word its gate turns on came third by length. Scoring
    finds the weapon the gate would actually accept.

    **Two at most, and they must be two *different* arrangements.** Taking
    the top two scorers outright gave `f1841` `w3604` and `w3606`, whose
    matched sets are identical -- both already print `heavy thrown` at 5/10,
    which is the very thing that row grants, so it correctly changed nothing
    on either and stayed silent through 144 attempts. The words a gate
    *reads* and the word a row *writes* both live in this vocabulary and
    cannot be told apart from the source, so the answer is to offer one
    weapon per distinct matched set: the best match, and then the best
    *other* match, which for that row is a weapon carrying `off-hand` and
    `one-handed` and no throwing range -- one the clause can actually
    change. 18 weapons are that shape.

    Ties break by ref, so two runs of a seed arm the same thing.
    """
    if ref in _WANTED_BY_WORD:
        return _WANTED_BY_WORD[ref]
    row = get(ref)
    src = _source_of(getattr(row, "body", None), ref)
    vocabulary = _weapon_vocabulary()
    named = {
        found for found in _QUOTED_WORD.findall(src) if found in vocabulary
    }
    # A ref in the body already arms through `_wanted_weapon`; this axis is
    # for the rows that name no ref at all, so it stands down rather than
    # doubling the attempts for a row the other axis covers.
    if _WEAPON_REF.search(src):
        named = set()
    best: dict[frozenset[str], tuple[int, str]] = {}
    for arm in chargen.PRINTED.values():
        hit = named & {arm.group, arm.category, *(arm.properties or ())}
        if not hit:
            continue
        key = frozenset(hit)
        if key not in best or arm.ref < best[key][1]:
            best[key] = (-len(hit), arm.ref)
    picked = tuple(
        ref for _score, ref in sorted(best.values())[:2]
    ) if named else ()
    _WANTED_BY_WORD[ref] = tuple(dict.fromkeys(picked))
    return _WANTED_BY_WORD[ref]


@cache
@cache
def _type_words() -> frozenset[str]:
    """Every creature type word the compendium prints, parens stripped.

    `monster.origin` and `monster.kind` store them bracketed -- `(aquatic)`,
    `(undead)` -- so a naive read matches nothing and the gate below would
    silently pose no row at all. Measured while writing it: of 15 words a
    first draft reported as "not a type word", **14 were type words** and
    the parentheses were the whole difference.

    The vocabulary is the gate's safety rail: a row may pass `c.is_kind` any
    string, and laying `origin:<anything>` on the board's ally would make
    the harness assert a kind the game does not have.
    """
    from combat_engine.db import game

    out: set[str] = set()
    for col in ("origin", "kind"):
        for row in game().execute(
            f"SELECT DISTINCT {col} AS w FROM monster WHERE {col} IS NOT NULL"
        ):
            for word in str(row["w"]).lower().replace(",", " ").split():
                out.add(word.strip("()"))
    out.discard("")
    return frozenset(out)


#: Only the **first positional** argument of `c.is_kind` is a type word.
#:
#: A first draft read every quoted string in the call and reported `target`
#: as a creature type 9 times -- it was coming out of
#: `c.is_kind("aquatic", on=ctx.get("target"))`, where the quoted word is
#: the name of a context key. So the pattern anchors the word to the first
#: argument and keeps the rest only to test it for `c.me`.
_KIND_CALL = re.compile(r'c\.is_kind\(\s*"([a-z ]+)"([^)]*)\)')


#: `c.fallen` and `c.reanimate` are the two verbs that reach for a body.
#:
#: Named rather than inferred from the prose, because the prose was wrong
#: for years: three rows were marked *"the board has no way to name a
#: corpse"* and dropped while a fourth hand-rolled the same comprehension
#: and worked. `c.fallen`'s own docstring records that -- *"the gap was
#: never in the board; `_die` keeps the body an entity and its `Position`.
#: It was in the vocabulary."*
_CORPSE_CALL = re.compile(r"c\.(?:fallen|reanimate)\(")


#: Does this row read the remnant history rather than the standing offers?
_SINCE_REST = re.compile(r"c\.vestiges\([^)]*since_rest")


def _asks_a_rest_long_history(ref: str) -> bool:
    """Does this row read what the caster has bargained with since a rest?

    The gate on giving the board's warlock one. `#1046`: the printed clause
    offers *"any other vestige that has been an active vestige for you
    since your last short rest or extended rest"*, and **"other"** is what
    makes this unposeable by accident -- the standing bargain is excluded,
    so the row needs **two** bargains to have happened and the board makes
    at most one.

    Opt-in per row, as the kind and corpse poses are. One row reads it
    today; the parameter is new, so the gate is written for the family
    rather than for the row.
    """
    src = _source_of(getattr(REGISTRY.get(ref), "body", None), ref)
    return bool(src) and bool(_SINCE_REST.search(src))


def _pooled_trade_for(ref: str, cls: str, level: int) -> str:
    """`_trades_for_a_pooled_power` for a feat, whose own `cls` is empty.

    `#1114`. Four feats print *"choose one martial daily attack power of
    your level or lower from your class"*, and `chargen.power_swap` can
    only draw the incoming card if there is an outgoing one to take. The
    board's hand is **composed** -- the row under test, its siblings and
    the class features -- so it holds at-wills and utilities and no daily
    or encounter attack.

    **All four need it.** `f2443` (utility) and `f2445` (at-will) used to
    do without, by trading away a class feature, and a class feature has no
    level for "of your level or lower" to be about. #2058.

    Takes `cls` because a feat carries `cls=""`: the class is the one the
    board chose for it, so the pool is read against that rather than
    against the row. Lowest qualifying level at or under the character's,
    which is the card a player would actually have -- or 2, where a class's
    first utility is.

    Returns one ref to add to the hand, or `""` for a row that does not
    ask this -- the same shape as `_asks_for_a_corpse` and
    `_asks_an_allys_kind`.
    """
    from combat_engine.engine.dsl import REGISTRY
    from combat_engine.engine.dsl import get as _get

    row = _get(ref)
    trade = getattr(row, "swap", None) if row is not None else None
    if trade is None or not trade.pool or not cls:
        return ""
    offer = [
        p
        for p, other in REGISTRY.items()
        if getattr(other, "cls", "") == cls
        and 1 <= other.level <= max(2 if trade.utility else 1, level)
        and (trade.usage is None or other.usage is trade.usage)
        and (other.attack is None) is trade.utility
    ]
    # **A local, not `REGISTRY[p].level` inside the key.** `Power | None`
    # is what the checker sees through a subscript, so the attribute read
    # was one `types` diagnostic above the baseline -- invisible to `ruff`,
    # and the third time this exact shortcut has cost a red run today.
    def _rank(ref_: str) -> tuple[int, str]:
        got_ = REGISTRY.get(ref_)
        return (got_.level if got_ is not None else 0, ref_)

    return min(offer, key=_rank) if offer else ""


def _asks_for_a_corpse(ref: str) -> bool:
    """Does this row reach for a dead creature?

    The gate on laying a body on the monster board. `#1124`, and Camille's
    ruling on what a corpse *is*:

      > *"I think A is the right choice, but most powers shouldn't interact
      > with it. Other use cases might be something like looting the body
      > during combat."*

    **A -- a creature at or below `dying_at`** -- which is what the engine
    already produces, so the pose needs no new concept. `resolve._die`
    keeps the entity and its `Position` and lifts it off the grid, and
    `query.alive` is `hp > dying_at`, so both halves have to be set or the
    board holds a half-corpse: dead to `alive()` and still an occupant.

    **"Most powers shouldn't interact with it" needs nothing here**, and
    that is worth recording rather than building. Every creature-finder in
    `Cast` ends in `alive(...)` and `query.enemies` filters the dead, so a
    corpse is already invisible to ordinary targeting -- `c.fallen` is the
    opt-in read, which is the shape the ruling asks for.

    Opt-in per row, as the two poses above are: **31** monster rows name
    one of the verbs, 5 of them carrying an excuse that says in words that
    the board has no corpse.
    """
    src = _source_of(getattr(REGISTRY.get(ref), "body", None), ref)
    return bool(src) and bool(_CORPSE_CALL.search(src))


def _asks_an_allys_kind(ref: str) -> tuple[str, ...]:
    """The type words this row asks about somebody **other than itself**.

    The gate on giving the monster board's one ally a creature type. `#1124`:
    that ally is `loader.spawn` of the caster's own ref -- a copy -- so a row
    helping an *undead* ally is posed against a humanoid twin and reaches
    nobody it was written for. Five `KNOWN_SILENT` excuses say so in those
    words, including *"wants an ally of a kind its own copy is not"*.

    **A type word is an effect, not a stat block.** `query.kinds_of` reads
    `origin:<word>` off any effect label as well as off the type line, which
    is the mechanism `c.set_origin` and `dummy.spawn(types=)` already use --
    so posing this needs no second creature and no fake monster row.

    Read off the body rather than the card, like `_asks_a_bloodied_ally`,
    and **opt-in per row** for that function's stated reason: the board
    poses the caster 48 ways and nobody else, so a state laid for all
    ~13,400 monster rows to serve a handful is a corpus-wide baseline move.
    Measured: **133** rows ask, and they name 87-word-vocabulary words only.

    Excluded, same as the sibling: a row asking only about `c.me`. The
    board already poses the caster's own kind.
    """
    row = REGISTRY.get(ref)
    src = _source_of(getattr(row, "body", None), ref)
    if not src:
        return ()
    vocab = _type_words()
    found = {
        word
        for word, rest in _KIND_CALL.findall(src)
        if "c.me" not in rest and word in vocab
    }
    return tuple(sorted(found))


def _asks_a_bloodied_ally(ref: str) -> bool:
    """Does this row's body ask whether somebody other than itself is hurt?

    The gate on wounding the monster board's one ally. Read off the body
    rather than the card, because the card is prose and the body is what
    actually takes the early return.

    `c.bloodied()` **bare** counts, and that is the case to get right: with
    no argument it asks about `c.target`, which for an ally-target row is
    the ally. A standing note of mine says eight rows once had that
    backwards, so the reading is deliberate rather than incidental here.

    Excluded: a body that only ever asks `c.bloodied(on=c.me)`. That is a
    row about its own state and wounding its friend serves it nothing --
    and the board already bloodies the caster on purpose, so the state it
    wants is there.

    Deliberately *not* also matching a row that names an ally's condition
    or kind. Those are the other halves of the same board limit -- an
    undead ally, a natural beast ally, a corpse -- and each wants a
    different pose; folding them in here would make one symbol serve three
    needs, which `content/CLAUDE.md` is explicit about.
    """
    import re as _re

    row = REGISTRY.get(ref)
    src = _source_of(getattr(row, "body", None), ref)
    if not src:
        return False
    asks = _re.findall(r"c\.(?:bloodied|hurt|wounded|missing_hp)\(([^)]*)\)", src)
    return any("c.me" not in arg for arg in asks)


def _called_helpers(src: str) -> list[str]:
    """The source of every `content/` helper this text calls by name.

    One hop, not transitive, which is what `_wanted_by_field` does
    inline. Hoisted so `_wanted_weapon` can make the same read rather
    than a second copy of the walk.
    """
    import ast as _ast
    import textwrap as _tw

    try:
        tree = _ast.parse(_tw.dedent(src))
    except (SyntaxError, ValueError):
        return []
    out: list[str] = []
    known = _helpers()
    for node in _ast.walk(tree):
        # **Any `Name` that resolves to a helper, not only a Call.** A
        # declared trigger's predicate is *passed* --
        # `on=Trigger(PowerUsed, _close_arcane_staff, ...)` -- so it is a
        # bare name in the decorator and never a call. `getsource` on a
        # decorated function returns its decorators, which is what makes
        # this readable at all, and `f3502`'s staff test is exactly there.
        if isinstance(node, _ast.Name):
            got = known.get(node.id)
            if got and got not in out:
                out.append(got)
    return out


def _wanted_weapon(ref: str) -> tuple[str, ...]:
    """Weapon refs this row names, in source order. Cached.

    The body first, then the `requires=` closure -- see `_required_weapon`
    for why the header half cannot be read off the source.
    """
    if ref in _WANTED_WEAPON:
        return _WANTED_WEAPON[ref]
    row = get(ref)
    seen: list[str] = []
    src = _source_of(getattr(row, "body", None), ref)
    # **And the helpers the body calls**, which is the two-hop read
    # `_wanted_by_field` already makes and for the same reason: a gate
    # written as `_holding_ref(c, "w:rod")` in a helper leaves no ref in
    # the row's own source. `f3502`'s staff test and
    # `cf:wizard-arcanist-f0s4`'s tome test are both one hop out.
    src += "\n" + "\n".join(_called_helpers(src))
    # **Docstrings stripped before the ref search**, which is the trap
    # `_wanted_by_field` and `_wants_an_element` both record: a note
    # *explaining* that a row reads a staff implement names `w:staff`,
    # and a substring match over the text then arms one. `f3501` is the
    # live case -- its card is the staff **weapon** and its sibling's
    # docstring, one hop away, spells the implement's ref to draw the
    # distinction.
    src = _without_docstrings(src)
    named = _WEAPON_REF.findall(src)
    # **Implement refs too, which `_WEAPON_REF` cannot match.** All eight
    # implements are keyed `w:<name>` -- a colon, where that pattern wants
    # `w\d+` -- and they are in `chargen.IMPLEMENTS` rather than
    # `PRINTED`, so a row naming one got nothing from either half of this
    # function. `#1167`.
    #
    # Read off the live table, so a ninth implement is offered without
    # anybody editing a pattern.
    named += [key for key in sorted(chargen.IMPLEMENTS)
              if f'"{key}"' in src]
    armable = {**chargen.PRINTED, **chargen.IMPLEMENTS}
    for found in [*named, *_required_weapon(row)]:
        if found not in seen and found in armable:
            seen.append(found)
    _WANTED_WEAPON[ref] = tuple(seen)
    return _WANTED_WEAPON[ref]


def _bare_sword_hand(world, caster: int, ref: str) -> bool:  # noqa: ANN001
    """Leave exactly one printed one-handed melee weapon in the caster's hands.

    The six bladespells read *"you hit an enemy with a **one-handed melee
    basic attack** on your turn"*, and their predicate ends in a
    `_sword_hand` test whose last clause is `len(gear.held) == 1` -- a
    one-handed melee weapon **and nothing in the other hand**. The board's
    wizard is dealt an orb as well as a blade, so that clause was false on
    every board and all six reported UNUSED.

    Wielding the blade is not enough and that was the first thing tried:
    `Gear.held` is `weapons` minus `stowed`, so `wield` leaves the orb in
    the off hand and the count at two. The off hand has to be **stowed**.

    Picked on the printed `one-handed` **property**, not on "not ranged and
    not two-handed" -- which was the second thing tried and selected the
    *orb*, an implement being neither. The pose then held the orb, kept the
    count at one, and still failed, which reads exactly like the row being
    broken.

    Per row off the row's own printed trigger, never on the shared recipe.
    The gate admits 9 rows in the whole corpus. #1340.
    """
    from combat_engine.engine import Gear

    gear = world.get(caster, Gear)
    if gear is None:
        return False
    blade = next(
        (w for w in gear.weapons
         if "one-handed" in (getattr(w, "properties", ()) or ())
         and not getattr(w, "ranged", None)),
        None,
    )
    if blade is None:
        return False
    for other in gear.weapons:
        if other.ref != blade.ref:
            gear.stowed.add(other.ref)
    gear.wield(blade)
    gear.shield = 0
    return True


def _grip_for(world, caster: int, ref: str) -> None:  # noqa: ANN001
    """Draw a weapon this row can actually be used with, before provoking it.

    `_use_with_any_grip` does this for rows the harness uses directly, and
    the triggered path had no equivalent: it went straight to the dispatcher,
    which refuses a ranged weapon row while the blades are out. The board's
    bard holds a mace, so **every triggered ranged-weapon row in the tree**
    reported UNUSED -- indistinguishable from a row that cannot fire at all,
    which is what this instrument exists to tell apart.
    """
    from combat_engine.engine import Gear
    from combat_engine.engine.dsl import REGISTRY

    power = REGISTRY.get(ref)
    gear = world.get(caster, Gear)
    if power is None or gear is None or len(gear.weapons) < 2:
        return
    if power.can_branch(world, caster):
        return
    # **Put the original grip back if no weapon helped.** This loop used to
    # run off the end still holding the last weapon it tried, and a row
    # whose `can_branch` is False for a reason that has nothing to do with
    # weapons -- an unmet Requirement, most often -- can never be satisfied
    # by any of them, so that is the *normal* exit rather than a corner.
    #
    # The board deals a longsword and a crossbow. The crossbow is
    # two-handed, so trying it stows the blade, and the caster spends the
    # whole of the rest of the provocation holding a bow it was never
    # given for this row. That refuses every melee weapon row after this
    # call -- including, for a second card, **its own parent**, which is
    # what the sibling pass exists to lay.
    #
    # Measured on `p2623b`: before the call the stance parent `p2623` is
    # usable and after it is `(False, 'requirement not met')`; re-gripping
    # the blade by hand makes it usable again. `held` derives from
    # `stowed`, so one set restores the grip exactly.
    was_stowed = set(gear.stowed)
    for weapon in gear.weapons:
        gear.wield(weapon)
        if power.can_branch(world, caster):
            return
    gear.stowed.clear()
    gear.stowed |= was_stowed


def _aims_at(world, caster: int, ref: str) -> list[Square]:  # noqa: ANN001
    """Where to point a blast or an area burst so it catches somebody.

    `area_of` falls back to the first square in sorted order, which for a
    close blast is always up and to the left -- so every blast row in the
    tree had only ever been fired in one direction, and a row that only
    affects undead reported itself silent because the board's undead
    stands the other way. Aimed at whichever legal origin catches the most
    creatures, which is what a player would do.
    """
    from combat_engine.engine.dsl import aim_points, candidates

    p = REGISTRY.get(ref)
    if p is None or p.reach.kind not in ("close_blast", "area_burst"):
        return []
    spots = aim_points(world, caster, p)
    if not spots:
        return []
    # Best first, so the commonest case costs one try. Several rather than
    # one, because "the most creatures" is not "the right creatures": a row
    # that only affects undead wants the blast pointed at the board's one
    # undead, and the fullest blast points the other way.
    # Ranked by **enemies** caught, not creatures. A board whose allies
    # cluster one way and whose enemies stand the other pointed every
    # blast at the allies, which is both the wrong reading of the card and
    # the reason a row that only affects the board's one undead reported
    # itself silent.
    foes = set(_foes(world, caster))
    ranked = sorted(
        spots,
        # `p=p` binds the narrowing: `p` is guarded non-None above, but a
        # closure re-reads the name and the guard does not reach inside it.
        key=lambda sq, p=p: -len(
            foes & set(candidates(world, caster, p, origin=sq))),
    )
    return ranked[:4]


def _use_with_any_grip(world, caster: int, ref: str) -> bool:  # noqa: ANN001
    """Use the row, drawing a different weapon first if that is what it needs.

    A creature holds one legal grip at a time, so a bow is on the belt while
    the blades are out. A ranged row is not unusable then -- it is one minor
    action away, which is exactly what a player would spend. Trying each
    grip is the difference between "this row does not work" and "this row
    needs the other weapon".
    """
    from combat_engine.engine import Gear

    aims = _aims_at(world, caster, ref) or [None]
    for aim in aims:
        if use(world, caster, ref, origin=aim):
            return True
    gear = world.get(caster, Gear)
    if gear is None or len(gear.weapons) < 2:
        return False
    for weapon in gear.weapons:
        gear.wield(weapon)
        for aim in aims:
            if use(world, caster, ref, origin=aim):
                return True
    return False


def _use_class_features(world, caster: int, foe: int, skip: str = "") -> None:  # noqa: ANN001
    """Fire the caster's own level-0 rows -- its curse, its quarry, its mark."""
    from combat_engine.engine.components import Powers

    known = world.get(caster, Powers)
    if known is None:
        return
    _use_rows(
        world, caster,
        [r for r in known.all if (p := get(r)) is not None and p.level == 0],
        foe, skip=skip,
    )


def _nearest_foe(world, caster: int) -> int | None:  # noqa: ANN001
    """Somebody to point a row at, or None on a board with nobody left."""
    standing = [f for f in sorted(_foes(world, caster)) if alive(world, f)]
    return standing[0] if standing else None


def _use_rows(world, caster: int, refs: list[str], foe: int | None, skip: str = "") -> None:  # noqa: ANN001
    """Use these rows on the caster's behalf, and put the board back.

    Split out of `_use_class_features` because the sibling pass wants the
    same three things it does: a target for an attack row, the trait and
    triggered rows left alone, and every creature returned to the square
    it was placed in.
    """
    from combat_engine.engine.components import Position

    # Everybody's square, not just the caster's. A level-0 row that slides
    # or teleports an *ally* moves it too, and one did: firing the warlord's
    # features walked an ally from (5,8) to (2,5), so no ally was adjacent
    # to an enemy any more and "grant an ally a basic attack" -- a whole
    # warlord shape -- could not land at all. The caster half of this was
    # fixed an hour ago and the ally half was not, which is the same bug
    # twice.
    from combat_engine.engine.query import creatures

    stood = {
        e: world.get(e, Position).square
        for e in creatures(world)
        if world.get(e, Position) is not None
    }
    # **A sibling the caster does not know cannot be used at all**, and
    # the board's hand does not hold one: `board` composes
    # `[ref, *named, *features]`, so a second card's parent is in the hand
    # only when it happens to be a level-0 row of the class. `dsl.use`
    # refuses an unknown ref, so the whole sibling pass was a no-op for
    # those -- `p13883` came back `not known` and laid nothing, which
    # reads as the second card being unreachable.
    #
    # Lent and taken back, which is `_range_lenders`' idiom in this file
    # and `_hit_against_a_defence`'s: the board cannot field every hand a
    # printed card assumes, and borrowing one row is cheaper than
    # composing a second character.
    from combat_engine.engine.components import Powers as _Powers

    known = world.get(caster, _Powers)
    lent = [
        other for other in refs
        if known is not None and other not in known.known
    ]
    for other in lent:
        known.known.append(other)
    try:
        _use_each(world, caster, refs, foe, skip, stood)
    finally:
        for other in lent:
            with contextlib.suppress(ValueError):
                known.known.remove(other)
    return


def _use_each(world, caster: int, refs: list[str], foe: int | None,  # noqa: ANN001
              skip: str, stood: dict) -> None:
    """The body of `_use_rows`, split out so the lend above can wrap it."""
    from combat_engine.engine.components import Position
    from combat_engine.engine.movement import place

    for other in list(refs):
        p = get(other)
        # Not a trait, and not a row that waits for a trigger either: a
        # triggered feature called directly gets no event to answer, returns
        # at its first line, and is then counted as having fired -- which
        # short-circuits the provocation that would have exercised it
        # properly. `_area_rows` already makes the same exclusion.
        # Never the row under test. A level-0 row fired during setup has
        # already spent whatever it arms -- the assassin's shrouds, the
        # druid's companion call -- so firing it again measures the
        # leftovers and reports the row silent.
        if other == skip or p is None or _is_trait(p) or p.triggers:
            continue
        if p.is_attack and foe is None:
            continue
        with contextlib.suppress(Exception):
            if p.is_attack and foe is not None:
                _swing_from_reach(world, caster, foe, other)
            else:
                _use(world, caster, other, spend=False)
        # **And undo it if it took the caster off the board.** `p10046`
        # is a level-0 minor action that removes its owner until the
        # start of its next turn; fired during setup it left a character
        # that could not act, so all six of that race's other rows
        # reported UNUSED and the fault read as theirs. Three agents
        # found it separately. Only what this row laid is unwound --
        # an effect's label is the ref of the row that laid it -- so a
        # daze the board put there on purpose stays.
        if not can_act(world, caster):
            for eff in list(world.effects.live.values()):
                if eff.owner == caster and eff.label.split(" ")[0] == other:
                    world.effects.end(eff, "audit:setup would not be able to act")
    # Put it back where it was standing. The rogue's level 0 is nine at-will
    # *move* utilities, and firing them walked the caster from (6,8) to
    # (0,1) -- seven squares from the nearest foe -- so the provocation that
    # follows never reached it and every triggered rogue row reported
    # UNUSED. The instrument was measuring its own setup.
    for e, was in stood.items():
        if world.get(e, Position) is not None:
            place(world, e, was)
    # **And unwind a setup row that REFUSES the row under test.** #1131, and
    # the third instance of the bug class the two notes above are about: a
    # setup row leaves a lasting effect that makes other rows unauditable,
    # and the fault reads as theirs.
    #
    # The case: a dealt druid holds the power that takes a beast form, #1130
    # correctly bars a power lacking that keyword while the shape is held,
    # and `usable` therefore refuses the row the board was built for.
    # Measured over all 180 declared druid power rows -- 90 of 174 firing
    # against 164 with the restriction made inert, so **75 rows** were
    # reporting UNUSED for a reason that is not theirs.
    #
    # `skip` is the ref under test at every call site, which is what makes
    # this answerable here rather than in the caller.
    #
    # **One effect at a time, stopping as soon as the row is usable.** Ending
    # the whole candidate set at once would tear down more of the pose than
    # the refusal called for, and would not say which row caused it. This
    # attributes it.
    #
    # **And only effects a setup row laid**, by the same label convention the
    # `p10046` guard above uses -- an effect's label begins with the ref of
    # the row that laid it -- so the holds the board places on purpose, and
    # anything a `Requirement` genuinely cannot meet, are untouched. A row
    # that is still refused afterwards reports UNUSED, which is the honest
    # answer and the one this must not start papering over.
    _unforbid(world, caster, skip, set(refs) - {skip})


def _unforbid(world, caster: int, under_test: str, fired: set[str]) -> None:  # noqa: ANN001
    """End setup-laid effects that refuse `under_test`, one at a time.

    Returns nothing and does nothing at all unless the row under test is
    refused, so the board every other row sees is unchanged. #1131.

    Separate from `_use_rows` because `_attempts` poses the same caster
    several ways and this is the question *"is the pose hiding the row"*,
    which is worth being able to read on its own.
    """
    from combat_engine.engine.dsl import get, usable

    if not under_test:
        return
    declared = get(under_test)
    if declared is None:
        return
    if usable(world, caster, declared, board=True)[0]:
        return
    for eff in list(world.effects.live.values()):
        if eff.owner != caster:
            continue
        if eff.label.split(" ")[0] not in fired:
            continue
        world.effects.end(eff, "audit:setup forbade the row under test")
        if usable(world, caster, declared, board=True)[0]:
            return


def _allies_of(world, caster: int) -> list[int]:  # noqa: ANN001
    from combat_engine.engine.query import allies

    return [a for a in allies(world, caster) if alive(world, a)]


def _fired(world, ref: str, cursor: int) -> bool:  # noqa: ANN001
    return any(
        getattr(e, "power", None) == ref or getattr(e, "ref", None) == ref
        for e in world.bus.log[cursor:]
    )


def _did_something(world, ref: str, cursor: int) -> bool:  # noqa: ANN001
    """Did the row **pay out**, rather than merely get offered? `#1645`.

    `_fired` answers *"any event since the cursor names this ref"*, which
    includes the `PowerUsed` the dispatcher emits before the body runs.
    As a *success* test for a provocation pass that is the wrong
    question, and it cost four rows their verdict:

    `f2476` prints *"whenever you hit a creature with an opportunity
    attack, you also knock that creature prone"* and its predicate is
    `ev.attacker == me`, which says nothing about opportunity. So the
    pass's **first** branch -- a foe swinging at an ally -- produced a
    hit the caster answered with an ordinary attack of its own, `f2476`
    was offered on that, `_fired` said True, and the pass returned
    before reaching the branch that swings the **caster's own**
    opportunity attack. The row then read
    `getattr(c.trigger, "opportunity", False)`, correctly declined, and
    reported SILENT.

    So a pass that keeps trying must ask whether the row did anything,
    which is the same question the verdict asks: `_payout`'s kind set,
    intersected with `DID_SOMETHING`. `#1637` is the general version of
    the confusion -- `fired` counts offers, not body runs.

    Falls back to `_fired` when the slice cannot be read: `_payout`
    answers an empty set both for a row that never ran and for one whose
    window is unreadable, and treating the second as a failure would
    make a pass retry forever.
    """
    kinds, own, _nested, _dealt = _payout(world, ref, cursor)
    if own is None:
        return _fired(world, ref, cursor)
    return bool(kinds & DID_SOMETHING)


#: Touching any of these changes how every row behaves, so a narrowed run
#: is not narrowed at all -- it is wrong.
WIDE = (
    "src/combat_engine/engine/",
    # **`etl/` builds the numbers every row reads.** A monster's attack bonus,
    # damage expression, defences and reach all load from `data/game.db` and are
    # never hand-written, so a parser change can move thousands of rows -- and
    # this list did not name it, so an `etl/`-only change selected **zero**.
    # Observed: `check.py` on a tree whose only change was `etl/feat.py` reported
    # `ok audit 0.8s`, having fired nothing, and still said "all 13 clean".
    #
    # Named here as a backstop. The real dependency is the database itself, which
    # `_database_moved` checks -- a rebuild moves every number with no `etl/`
    # edit at all, and no path test can see that. #409.
    "src/combat_engine/etl/",
    # **`chargen/` is wide and has to be named here now that it is its own
    # package.** The rule below that catches a cross-cutting file works by
    # shape -- under `content/`, declaring no `@power` -- and chargen was
    # caught by it while it lived there. Outside `content/` that test never
    # runs, so a chargen change would have selected *zero* rows again, which
    # is the bug that comment describes. It builds every sheet in the game, so
    # wide is the honest answer and saying it outright is better than relying
    # on a path it no longer matches.
    "src/combat_engine/chargen/",
    # **`story/` fields every board, so it has the property this list is
    # for.** It decides who is on the board and where they stand, which is
    # the input to every row's posing, and it was absent -- so a change
    # there selected **zero** rows by exactly the argument the two comments
    # above make for `etl/` and `chargen/`. Same shape, third instance: a
    # package outside `content/` is invisible to the cross-cutting
    # by-shape test, so it has to be named. #788.
    "src/combat_engine/story/",
    "scripts/audit.py",
)

#: **A skip, which is neither a pass nor a failure.** `check.py` read any
#: zero exit as `ok`, so an empty scope -- the normal state for "commit,
#: then verify" -- printed `ok audit 1.2s` under a headline of "N
#: instruments clean" while nothing had been checked. A third code keeps the
#: decision in the only code that knows the scope was empty, and leaves both
#: existing codes meaning what they meant. #466.
NOTHING_IN_SCOPE = 3

#: **Nothing. The exemption deleted itself when the file moved.**
#:
#: This used to name `engine/policy.py`: the AI policy cannot break a row -- it
#: decides what the AI *chooses* among options the rules already allow -- and
#: left inside `WIDE` it charged ten minutes for every policy change. #228's
#: argument was that the exemption was "a special case papering over a misplaced
#: file", and it was: `policy.py`, `doctrine.py` and `threat.py` are
#: `src/combat_engine/policy/` now, outside `WIDE` by being outside `engine/`,
#: and `doctrine.py` and `threat.py` were never in this list at all -- so every
#: change to either of them paid the ten minutes this was written to avoid.
#:
#: Kept as an empty tuple rather than removed, because the reasoning below still
#: holds and the next misplaced file will want it: **a policy change audits
#: nothing, and that is correct** -- this instrument is not its cover. `replay`
#: and `fight` are, both playing whole fights through the policy, and both run
#: in `check.py`.
#:
#: ## `story/`, and the dependency it turned out never to have
#:
#: **`story/` is in `WIDE` and this instrument cannot observe it.** `#788`
#: added it reasoning by analogy -- *"it builds the party and fields the
#: opposition, so a change there can move every board in the game"* -- off
#: the observation that a `story/` change selected 0 rows, which it read as
#: the `etl/` and `chargen/` bug a third time.
#:
#: The analogy does not hold, and nobody checked the dependency. `etl/`
#: moves `data/game.db`, which every row reads. `chargen/` builds every
#: sheet and this file **imports it**. `story/` fields the boards a
#: *campaign* plays on, and `_board` builds its own: a bare
#: `World(Grid(24, 16), Rng(seed), Bus())`, spawned and posed here.
#:
#: Measured rather than argued, by firing rows through `_audit_once` -- the
#: production path -- and asking what got imported:
#:
#:     4 rows posed:  28 `combat_engine.engine` modules, `chargen`,
#:                    and **zero** `combat_engine.story` modules.
#:
#: `scripts/audit.py` contains no `combat_engine.story` import, `content/`
#: contains none, and `.importlinter` layers `story` above both. So a
#: `story/` change cannot move a row this instrument fires, and the 0 rows
#: `#788` saw was the correct answer to the question it asked.
#:
#: **This instrument is not `story/`'s cover and never was.** `play` and
#: `play-god` are -- they play a whole adventure through a roleplay scene, a
#: skill challenge, a fight and a rest, carrying wounds and spent powers
#: between them -- and both run in `check.py` for about seven seconds
#: together. `beats.py` scores what the model wrote.
#:
#: **`_story_untouched` is what stops this going stale**, because the day
#: something here does reach into `story/` this exemption becomes `#788`'s
#: bug reintroduced, silently.
NARROW: tuple[str, ...] = ("src/combat_engine/story/",)

#: The one `WIDE` path whose dependency the board no longer has. #1190.
CHARGEN = "src/combat_engine/chargen/"


#: Where the dealer's own output is recorded, per `(class, level)`.
CASTERS = ROOT / "scripts" / "fixtures" / "casters.json"


def caster_key(ref: str, declared: Any) -> tuple[str, int] | None:
    """The `(class, level)` whose fingerprint speaks for this row, or `None`.

    **`None` means the fingerprint says nothing about this row**, so it
    keeps its place in any selection. Two reasons for that, and the second
    is the one `#1192`'s proposed fix would have got wrong:

    * not a heroic non-monster row at all;
    * **its caster is pinned beyond `(cls, level)`.** `_board` deals
      `chargen.Character(cls, at_level, hand, build=, feats=, race=,
      skills=)`, so a row that pins a feat, a race or a skill gets a
      *different* character from the one a bare `(cls, level)` recording
      describes. Measured: **2,940 of 10,450** non-monster rows pin one --
      2,536 feat rows, 270 a race, 134 a skill, 28% of them. Treating
      those as covered would drop them from the selection on a
      "nothing moved" verdict while their own caster could have moved,
      which is the fail-closed trap this issue warns about arriving inside
      its own fix.

    **The class comes from `caster_facts`, not from `declared.cls`**, which
    is the half `#1192` left open: the row's own `cls` is a theme, a race,
    a skill, an item, a disease or a poison for thousands of rows, and
    every one of them still gets a dealt caster from the fighter-or-ranger
    fallback. One derivation, one place, so the fingerprint and the board
    cannot disagree about which caster a row gets.

    Measured gain: coverage goes from **3,406 rows over 213 keys** to
    **6,365 over 216** -- 2,959 more rows for three more deals.
    """
    from combat_engine import chargen as _cg

    if MONSTER_ABILITY.match(ref):
        return None
    lvl = getattr(declared, "level", 0) or 0
    if not 1 <= lvl <= 10:
        return None
    facts = caster_facts(ref, declared)
    # A pinned caster is not the one the fingerprint recorded.
    if ref.startswith("f") or facts.worn_race or facts.skilled:
        return None
    if facts.cls not in _cg.BUILDS:
        return None
    return (facts.cls, lvl)


@cache
def _caster_keys() -> list[tuple[str, int]]:
    """Every `(class, level)` a fingerprintable non-monster row asks for."""
    out = {k for ref, d in REGISTRY.items()
           if (k := caster_key(ref, d)) is not None}
    return sorted(out)


def _caster_gear(cls: str, level: int, hand: list[str], leg) -> list[str]:  # noqa: ANN001
    """What this caster wears, holds and has on the belt, spawned as the board does.

    A sorted list, since a set prints in another order each run. #2148.
    """
    from random import Random

    from combat_engine import chargen as _cg
    from combat_engine.engine import Bus, Grid, World
    from combat_engine.engine.components import Gear
    from combat_engine.engine.rng import Rng

    world = World(Grid(12, 12), Rng(1), Bus())
    eid = _cg.spawn(world, _cg.Character(
        cls, level, hand, build=leg, feats=[],
        race=_cg.deal_race(Random(f"caster:{cls}:{level}:race"))), (6, 6))
    gear = world.need(eid, Gear)
    return [f"armour {gear.armour}", f"shield {gear.shield}", *sorted(
        f"{'belt' if w.ref in gear.stowed else 'held'} {w.ref} {w.damage} "
        f"{w.ranged or ''} {' '.join(sorted(w.properties))}".strip()
        for w in gear.weapons)]


@cache
def _caster_prints() -> dict[str, dict]:
    """What the dealer makes for each key, as a readable record.

    **Chargen's output, compared directly rather than re-audited** --
    `#1192`'s argument, and the same one `#1190` used to freeze the
    board's party. A caster is what chargen *produces*, and an output can
    be diffed.

    Every field is a **separate deal**, keyed the way `Party.of` keys
    them, so the record names which draw moved rather than only that
    something did. 213 keys, 5.4s to deal and record all of them.

    The full record rather than a hash, despite being 15x larger: 7 KB of
    hashes says *that* something moved, and this tree's baseline rule is
    *"read the per-field diff, never the headline"*, which a hash cannot
    answer.

    **`SCORED_CHOICES` is pinned to False for the whole recording**, the
    way `audit.board` pins it for a whole build -- and without this the
    record is meaningless rather than merely different.

    Found by `drivers.caster_fingerprint` failing in the suite and
    passing alone: **200 of 213 keys "moved"**. `drivers.main` sets
    `SCORED_CHOICES = name not in UNSCORED_DRAW` per rule, so a record
    written under one setting and compared under the other differs on
    nearly every key. The attribution hint `#1243` added is what named
    it -- *"ran under the SCORED chargen draw"*.

    `False` specifically, because that is the draw the audit itself uses:
    a fingerprint has to describe the character the board will build, not
    a different one.

    **Pinned here rather than in a helper.** The first fix split the
    pinning wrapper from the dealing body, and the docstring claimed that
    made the pin impossible to forget. It did the opposite -- it created
    an **unpinned entry point**, and the arm written to test the pin
    called it and failed. One function, one door.
    """
    from random import Random

    from combat_engine import chargen as _cg

    was_scored = _cg.SCORED_CHOICES
    _cg.SCORED_CHOICES = False
    out: dict[str, dict] = {}
    try:
        for cls, lvl in _caster_keys():
            seed = f"caster:{cls}:{lvl}"
            chassis = _cg.deal_chassis(Random(f"{seed}:chassis"), cls)
            leg = _cg.deal_build(Random(f"{seed}:build"), cls,
                                 chassis=chassis)
            hand = sorted(_cg.dealt_hand(seed, cls, lvl, leg, who_chassis=chassis))
            race = _cg.deal_race(Random(f"{seed}:race"))
            god = _cg.deal_deity(Random(f"{seed}:deity"), cls)
            out[f"{cls}:{lvl}"] = {
                "chassis": chassis,
                "leg": leg.name,
                "race": race,
                "worships": god,
                "background": _cg.deal_background(
                    Random(f"{seed}:background"),
                    _cg.Character(cls=cls, level=lvl, chassis=chassis, race=race,
                                  worships=god)),
                "skills": sorted(_cg.class_training(
                    cls, "", Random(f"{seed}:skills"), chassis=chassis)),
                "hand": hand,
                "gear": _caster_gear(cls, lvl, hand, leg),
            }
    finally:
        _cg.SCORED_CHOICES = was_scored
    return out


def _record_casters() -> int:
    """Write `fixtures/casters.json` and report what moved, per field.

    **Its own invocation and its own commit**, like every other fixture
    here, because a batch that moves several baselines at once cannot say
    which change moved which.

    Prints the diff by **field** rather than a count: the record exists so
    that a moved caster names the draw that moved -- chassis, leg, race,
    deity, background, skills or the hand -- and a headline of "12 keys
    moved" would throw that away. #1192.
    """
    import json as _json

    now = _caster_prints()
    was: dict[str, dict] = {}
    if CASTERS.exists():
        try:
            was = _json.loads(CASTERS.read_text())
        except (OSError, ValueError):
            was = {}
    gone = sorted(set(was) - set(now))
    fresh = sorted(set(now) - set(was))
    moved = sorted(k for k in set(was) & set(now) if was[k] != now[k])
    CASTERS.write_text(_json.dumps(now, indent=1, sort_keys=True) + "\n")
    print(f"recorded {len(now)} caster(s) in {CASTERS.name}")
    if fresh:
        print(f"  {len(fresh)} new key(s): {', '.join(fresh[:8])}")
    if gone:
        print(f"  {len(gone)} key(s) no longer asked for: "
              f"{', '.join(gone[:8])}")
    if moved:
        print(f"  {len(moved)} key(s) moved:")
        for key in moved[:12]:
            fields = sorted(f for f in now[key]
                            if was[key].get(f) != now[key][f])
            print(f"     {key}: {', '.join(fields)}")
    if not (fresh or gone or moved):
        print("  nothing moved")
    return 0


def _moved_casters() -> set[str] | None:
    """Keys whose dealt character differs from the recorded one.

    `None` means **the comparison could not be made** -- no fixture, an
    unreadable one, or a key set that has moved -- and the caller widens.
    That is `impact.py`'s shape and its reason: *"the map narrows on a
    recorded observation, so a forgotten narrowing costs nothing and a
    flag nobody remembers costs the whole saving."*

    **Fails open on a changed key set, deliberately.** A new
    `(class, level)` means rows exist the recording never saw, and
    "absent from the record" cannot be read as "unchanged" -- the same
    fail-closed trap `impact.selection` had for a function written after
    its map was recorded.
    """
    import json as _json

    if not CASTERS.exists():
        return None
    try:
        was = _json.loads(CASTERS.read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(was, dict) or not was:
        return None
    now = _caster_prints()
    if set(was) != set(now):
        return None
    return {key for key, record in now.items() if was.get(key) != record}


# **Not cached, and it used to be.** `@cache` was right while this was a
# pure function of the corpus; `#1192` made it read a **file**, and a
# cached answer then hides the fail-open paths -- an early `[]` would
# suppress a later widen for the rest of the process. Found by the rule
# that tests those paths: three states in one process all returned the
# first one's answer. The expensive half is cached instead, one level
# down, where it really is pure.
def _caster_rows() -> list[str]:
    """Rows whose board still has a `chargen`-built character on it.

    **Monster rows no longer do.** `audit.board` built two standing allies
    through the dealer, and a monster row's victims *are* those allies --
    which is why a change to how characters are made re-audited all 23,250
    rows. The party is `fixtures/board_party.json` now, so a monster board
    makes **zero** deal calls, measured; its caster comes from
    `loader.spawn` and its victims are pinned.

    What still deals is the **caster** of a non-monster row, and that is
    deliberate: for a character row the caster is the thing under test, so
    auditing it against a frozen hand would stop checking that the row
    works on a character the game can actually produce.

    So a chargen-only change selects these and not the corpus:

        13,454 monster rows   independent
         9,796 other rows     caster still dealt

    `drivers.the_board_party_is_what_the_dealer_makes` is what keeps this
    sound -- it asks, in seconds, the one question the wide sweep was
    answering. Camille's call on `#1190`.
    """
    rows = [ref for ref in _corpus() if not MONSTER_ABILITY.match(ref)]
    # **And narrowed again by the dealer's own output.** `#1192`: a
    # caster is what chargen *produces*, so comparing the output beats
    # re-auditing every row that has one. 213 `(class, level)` keys, 5.4s
    # to deal and record all of them, against ~10 minutes for the 9,796
    # rows below.
    #
    # Fails open exactly as the impact map does -- `_moved_casters()`
    # answers `None` when the comparison cannot be made, and the whole
    # set is returned. A stale recording therefore costs a wide sweep
    # rather than a wrong verdict, which is the only direction this may
    # fail in.
    moved = _moved_casters()
    if moved is None:
        return rows
    if not moved:
        return []
    # **Both sets hoisted out of the loop.** The first draft asked
    # `_caster_prints()` *inside* it -- 213 fresh deals per row, 9,796
    # times -- and the probe that found it ran for ten minutes without
    # finishing. A per-row call to a 5-second function is not a slow
    # loop, it is a hang.
    known_keys = {f"{cls}:{lvl}" for cls, lvl in _caster_keys()}
    keep = []
    for ref in rows:
        declared = REGISTRY.get(ref)
        if declared is None:
            keep.append(ref)
            continue
        # **The same `caster_key` the record was built from**, so the two
        # cannot disagree about which caster a row gets. `None` is a row
        # the fingerprint does not speak for -- a pinned caster, or not a
        # heroic non-monster row -- and it keeps its place.
        pair = caster_key(ref, declared)
        if pair is None:
            keep.append(ref)
            continue
        key = f"{pair[0]}:{pair[1]}"
        if key in moved or key not in known_keys:
            keep.append(ref)
    return keep


def _story_untouched() -> str:
    """`""` if nothing under `story/` was imported, else which modules were.

    **The guard on `NARROW`'s `story/` entry.** That exemption rests on a
    measurement -- a posed row loads `engine` and `chargen` and no `story`
    module -- and a measurement goes stale. The day anything this file
    imports reaches into `story/`, the exemption silently becomes `#788`'s
    bug: a change that *does* move a board selecting zero rows, under a
    `check.py` that says `ok audit`.

    Asked of `sys.modules` **after** the rows have fired, because an import
    inside a function is invisible until it runs -- which is how most of
    this file imports anything. Costs one set comprehension.

    Reported rather than raised: the run's own verdict is about rows, and a
    stale exemption is a fact about the instrument. `main` prints it and
    exits non-zero, which is the same shape as a red check.
    """
    import sys

    found = sorted(m for m in sys.modules
                   if m.startswith("combat_engine.story"))
    if not found:
        return ""
    return (
        "audit.NARROW exempts src/combat_engine/story/ because a posed row "
        "loads no story module, and this run loaded "
        + ", ".join(found[:4])
        + (f" and {len(found) - 4} more" if len(found) > 4 else "")
        + ".\nThat exemption is now wrong: a story change can move a board "
        "this instrument fires and would select zero rows -- #788's bug, "
        "reintroduced. Remove the NARROW entry or remove the import."
    )


#: One path per `WIDE` entry that must still widen, and one that must not.
#: Spelled out rather than derived from `WIDE`, because a guard built from
#: the thing it guards agrees with it by construction.
_MUST_WIDEN = (
    "src/combat_engine/engine/cast.py",
    "src/combat_engine/etl/build.py",
    "src/combat_engine/chargen/__init__.py",
    "scripts/audit.py",
)
#: **`engine/CLAUDE.md` and not `story/CLAUDE.md`.** The first draft used the
#: story one, and that is narrow for *two* reasons now -- the `NARROW` entry
#: and the `.md` suffix -- so deleting the suffix test left it green and the
#: control proved nothing. A `.md` under a `WIDE` path that is **not**
#: exempt is the only one that can see that rule go.
_MUST_NOT = (
    "src/combat_engine/story/beat.py",
    "src/combat_engine/policy/doctrine.py",
    "src/combat_engine/content/feats/general_l.py",
    "src/combat_engine/engine/CLAUDE.md",
)


def _widens_still() -> str:
    """`""` if the selector still selects, else what stopped. The blind plant.

    **An over-broad `NARROW` makes everything narrow and nothing notices.**
    Found by planting it: setting `NARROW` to `src/combat_engine/` took
    `engine/`, `etl/` and `chargen/` all to narrow at once, so a change to
    any of them would select the rows in its own changed files and nothing
    else -- `#409`'s and `#788`'s bug for every component simultaneously,
    under a run that exits 0 and prints a scope.

    `scripts/CLAUDE.md` asks for exactly this plant and says why the usual
    one cannot find it: **break the matcher, not the subject, and check the
    count rather than the verdict.** A selector choosing too few rows is
    this file's own recorded failure -- three instances in one afternoon,
    all in a merge rather than in anything that measures.

    Two directions, because one alone is half a control: an entry that stops
    widening is a loosening, and an entry that starts widening would charge
    the corpus for a `.md`.
    """
    broke = [f"{f} should widen and does not"
             for f in _MUST_WIDEN if not _is_wide(f)]
    broke += [f"{f} should not widen and does"
              for f in _MUST_NOT if _is_wide(f)]
    if not broke:
        return ""
    return ("audit's own selection is wrong, so every scope below is "
            "suspect:\n  " + "\n  ".join(broke))


def _is_wide(name: str) -> bool:
    """Does this changed file widen `--changed` to the whole corpus?

    Under one of `WIDE`'s paths, outside `NARROW`, **and not a `.md`**.

    The suffix test is the whole of what this adds, and it was costing
    real time: both callers used a bare `startswith(WIDE)`, so editing
    `src/combat_engine/story/CLAUDE.md` -- a documentation file -- selected
    all 21,495 rows and a 25-minute sweep. A component file cannot change
    what a row does, so the tax was on writing documentation in exactly
    the four components whose rules most need it.

    **`.md` specifically, not "anything that is not `.py`."** Measured:
    the entire non-Python surface under those four paths is three
    `CLAUDE.md` files and nothing else. Excluding only documentation means
    a data file added under `etl/` later still widens, which is the safe
    direction -- `etl/`'s own note in `WIDE` is about exactly that kind of
    dependency, and a suffix allow-list would have to be remembered.
    """
    return (name.startswith(WIDE) and not name.startswith(NARROW)
            and not name.endswith(".md"))



def _calls(symbols: list[str]) -> list[str]:
    """Rows that touch a named verb, plus the rows waiting for one.

    **For adding a verb, not for changing what one means.** `_changed`
    widens to all 12,197 rows the moment anything under `engine/` moves,
    which is right when a change moves every row at once -- a different
    attack resolution, a different arming order -- and far too wide for
    the commonest engine change there is, which is a new `Cast` method
    nothing called yesterday. A new verb can only reach a row that calls
    it, and that is a fact about the text.

    Two sets, because they fail differently:

    * rows whose **source** names it, which is the regression risk;
    * rows whose `todo=`/`dropped=` **marker** names it, which is the
      sweep -- those are the rows that should go from refused to firing,
      and auditing them is how you find out whether they did.

    The caveat is the whole of the honesty here: this is blind to a row
    that changes behaviour **without naming the verb** -- one calling
    something else that now routes through it, or reading state the verb
    writes. So a narrowed run is evidence a verb works, never evidence
    that nothing else broke. When a change is not purely additive, take
    the wide run and pay for it.
    """

    needles = [s.split("(")[0].strip() for s in symbols]
    needles = [n for n in needles if n]
    out: list[str] = []
    for ref, p in REGISTRY.items():
        if any(n in want for n in needles for want in p.unfinished):
            out.append(ref)
            continue
        body = getattr(p, "body", None)
        if body is None:
            continue
        source = _source_of(body, ref)
        if not source:
            continue
        if any(n in source for n in needles):
            out.append(ref)
    return sorted(set(out))


def _narrowed(symbols: list[str], changed: bool) -> list[str]:
    """`--calls` plus, if asked, the content rows `--changed` would pick.

    **Composed rather than exclusive, because the two miss different rows.**
    `--calls` alone drops a content file edited in the same commit -- and a
    commit that adds a verb almost always edits the rows that use it, so the
    exclusive version audited the verb and not the rows written against it.
    Measured on last night's commits: four of seven touched `engine/` and
    `content/` together.

    The `--changed` half runs with `widen=False`, so the engine files that
    would have pulled in all 21,000 rows contribute none. That is the trade
    `--calls` exists to make and `_calls`' docstring states its limit:
    evidence a verb works, never evidence that nothing else broke.
    """
    rows = set(_calls(symbols))
    if changed:
        rows |= set(_changed(widen=False))
    return sorted(rows)


def _changed(widen: bool = True) -> list[str]:
    """Rows declared in files that differ from HEAD.

    At about 160ms a row, auditing all 12,197 is **half an hour serial
    and around ten minutes across ten cores** -- the estimate this said
    when it was written ("twenty seconds today, five minutes once PHB1 is
    written") was overtaken long ago. Most runs have touched a handful of
    rows and re-firing the other twelve thousand buys nothing, which is
    exactly how the first attempt's suite grew until nobody could afford
    to run it.

    The cost is all in the tail: `_attempts` gives up as soon as a row
    fires, so a working row costs **one** board and a row that never
    fires costs all **24** -- three gear faces by eight seeds. The rows
    this instrument exists to find are the ones it spends its time on.

    **Do not try to tune the pool; it has been measured and there is
    nothing there.** On the 4-performance-plus-6-efficiency-core machine
    this was written on, `chunksize=8` across ten workers looked like the
    obvious suspect -- six workers a third as fast, and a pre-partitioned
    chunk landing on one stalls the whole map. Over a fixed 600-row sample:

        jobs 10, chunksize 8  (current)   40.8s
        jobs 10, chunksize 1              42.8s
        jobs 4 / 8 / 14 / 20              68.9 / 51.8 / 53.6 / 62.7s

    and repeat runs of the *same* config vary by 15%, so the first result
    was noise. The current setting is the best available. **Make the sweep
    rare, not fast**: `--verdicts` for the verdict itself, `--sample` for a
    direction, `--calls` for a new verb, `--changed` otherwise.

    An engine change that moves every row at once is not narrowable, so
    touching `engine/` widens this back to everything. **But most engine
    changes are additive** -- a new `Cast` verb nothing called yesterday
    -- and for those `--calls` is the narrow run, because a row can only
    use a verb by naming it. See `_calls`, including what it is blind to.
    """
    import re
    import subprocess

    done = subprocess.run(
        ["git", "status", "--porcelain", "-uall"],
        cwd=ROOT, capture_output=True, text=True,
    )
    if done.returncode != 0:
        return _corpus()
    files = [line[3:].strip() for line in done.stdout.splitlines() if line[3:].strip()]
    engine = [f for f in files if _is_wide(f)]
    widened: list[str] = []
    if engine and widen:
        # **A chargen-only widen is not the corpus any more.** #1190.
        if all(f.startswith(CHARGEN) for f in engine):
            widened = _caster_rows()
        else:
            return _corpus()
    # **`widen=False` is `--calls` asking for the content half only.** The
    # engine files are still changed and still unaudited; what the caller has
    # undertaken to do is name the verbs instead, and to say so. Suppressing
    # the widen without that undertaking would be loosening the instrument,
    # which is why nothing but `main`'s `--calls` branch passes False. #761.
    if _database_moved() and widen:
        return _corpus()

    refs: list[str] = []
    for name in files:
        if "/content/" not in name or not name.endswith(".py"):
            continue
        path = ROOT / name
        if not path.exists():
            continue
        found = re.findall(r'@power\(\s*"([^"]+)"', path.read_text())
        # **A content file that declares no rows is cross-cutting, and used to
        # audit nothing at all.** `loader.py` spawns every monster and
        # `terrain.py` dresses every board -- neither declares a `@power`, so
        # `--changed` selected *zero* rows after editing them and the routine
        # gate said nothing about a change that reaches every row in the game.
        # `chargen.py` was the third and is named in `WIDE` instead now that it
        # lives outside `content/` and this test cannot see it.
        #
        # Detected by shape rather than by a path list, so the next one is
        # caught without editing this: under `content/`, no rows declared means
        # everything depends on it.
        #
        # **And no *game* rows declared means the same thing**, which the test
        # above cannot see. `content/dummy.py` declares two rows and both are
        # the harness's own -- so it passed `if not found` and selected only
        # those two, which `_corpus` then removed, leaving a change to the
        # creature standing on every posed board auditing **nothing**. The
        # widening and the exclusion have to agree, or the exclusion becomes a
        # blind spot rather than a correction.
        if not set(found) & set(_corpus()):
            return _corpus()
        refs += found
    return sorted((set(refs) | set(widened)) & set(_corpus()))



#: What the last **full** sweep saw, and the commit it saw it at. Tracked, because
#: the whole point is to compare across commits; one object rather than a per-ref
#: map, since 12,205 hashes churning on every run is a megabyte of diff nobody
#: reads and Camille is short of disk.
WATERMARK = ROOT / "scripts" / "fixtures" / "audited.json"


def _database_moved() -> bool:
    """Has `data/game.db` been rebuilt since anything last swept the whole tree?

    **`git status` cannot answer this.** The database is git-ignored, so a
    rebuild is invisible to `--changed` -- and every monster number is read from
    it rather than hand-written, so a rebuild can move thousands of rows at once.
    An `etl/` path test is not enough either: `build.py` run against an unchanged
    tree, which is what a compendium update looks like, moves every number with
    no source edit to notice.

    The watermark is the only timestamp available for "when did anybody last look
    at everything", because only a bare sweep writes it. So if the database is
    newer than the watermark, nothing has audited the tree since the numbers
    moved, and the narrow scope would be a lie. #409.

    Conservative on purpose: a missing watermark or database returns False and
    leaves the existing path tests to decide, rather than forcing ten minutes on
    a fresh checkout that has nothing to compare against.
    """
    db = ROOT / "data" / "game.db"
    if not db.exists() or not WATERMARK.exists():
        return False
    return db.stat().st_mtime > WATERMARK.stat().st_mtime


def _mark() -> dict[str, object]:
    import json

    if not WATERMARK.exists():
        return {}
    try:
        return json.loads(WATERMARK.read_text())
    except (OSError, ValueError):
        return {}


def _behind(sha: str) -> int:
    """How many commits have landed since the last full sweep. -1 if unknowable."""
    import subprocess

    got = subprocess.run(["git", "rev-list", "--count", f"{sha}..HEAD"],
                         cwd=ROOT, capture_output=True, text=True)
    if got.returncode != 0:
        return -1
    try:
        return int(got.stdout.strip())
    except ValueError:
        return -1


def _since(sha: str) -> list[str]:
    """Rows in content files touched since `sha`, plus anything uncommitted.

    **`--changed`'s blind spot, which is #298.** That one reads `git status`, so
    it sees only what is uncommitted -- and the moment work is committed its rows
    fall out of scope and nothing looks at them again until somebody edits the
    file for an unrelated reason. Six silent rows were found that way on #275 and
    fourteen more on #278: roughly one surfaced per file touched, by accident.

    This closes it with one tracked number instead of a per-ref ledger. The same
    widening rules apply -- an `engine/` change is not narrowable and a content
    file declaring no rows is cross-cutting -- so this delegates both to
    `_changed`'s own logic by diffing the two revisions and reusing the shape
    tests.
    """
    import re
    import subprocess

    got = subprocess.run(["git", "diff", "--name-only", f"{sha}..HEAD"],
                         cwd=ROOT, capture_output=True, text=True)
    if got.returncode != 0:
        return _corpus()
    files = [f.strip() for f in got.stdout.splitlines() if f.strip()]
    # Same narrowing as `_changed`, and for the same reason: a chargen
    # change no longer moves a monster board. #1190.
    widening = [f for f in files if _is_wide(f)]
    since_wide: list[str] = []
    if widening:
        if all(f.startswith(CHARGEN) for f in widening):
            since_wide = _caster_rows()
        else:
            return _corpus()
    refs: list[str] = []
    for name in files:
        if "/content/" not in name or not name.endswith(".py"):
            continue
        path = ROOT / name
        if not path.exists():
            continue
        found = re.findall(r'@power\(\s*"([^"]+)"', path.read_text())
        if not found:
            return _corpus()
        refs += found
    # Uncommitted work too: a sweep is only honest about *now*.
    return sorted((set(refs) | set(since_wide) | set(_changed()))
                  & set(_corpus()))


def _run_all(refs: list[str], jobs: int = 0) -> list[Result]:
    """Fire every row, in parallel, in the order they were asked for.

    Each row builds its own `World` and shares nothing with any other, so
    this is embarrassingly parallel and was single-threaded -- a full sweep
    reached 189s at a thousand rows, on a machine with ten cores, and the
    content is not a third written. That curve is the one thing most likely
    to make this project unpleasant to work on, so it is worth the fifteen
    lines.

    Order is preserved rather than taken as results arrive: the report is
    read by eye and a list that reshuffles between runs is harder to diff.
    Serial with `--jobs 1`, which is what to use when a row is crashing and
    a traceback from the right process matters.
    """
    if jobs == 1 or len(refs) < 8:
        return [audit(ref) for ref in refs]

    import os
    import signal
    import sys
    import time
    from concurrent.futures import ProcessPoolExecutor

    # **A heartbeat, because ten minutes of silence and a stall look identical.**
    # #343 spent real time on a sweep that had hung, and the diagnosis that
    # looked obvious was wrong twice over: the parent sits at **0.0% CPU for the
    # whole of a healthy sweep** -- it is blocked in `pool.map` -- and the ten
    # processes doing the work have `multiprocessing.spawn` as their command
    # line, so neither `ps` on the instrument's name nor the parent's CPU says
    # anything. A line every 15 seconds does.
    #
    # To stderr, so `check.py`'s `_summary` -- which reads the last
    # non-`#` line of stdout -- is untouched, and a terminal still sees it.
    #
    # **And a signal takes the workers with it.** `pkill -f "scripts/audit.py"`
    # does not reach them: their command line is the multiprocessing bootstrap,
    # not this file, so they survive and are re-parented to init. Reproduced
    # today -- killing a sweep needed a second command nobody would guess
    # (`pkill -f multiprocessing.spawn`) -- and #343 records 40 orphans left
    # behind by two kill attempts.
    #
    # **By PID and not by process group**, which is where this went wrong on
    # the first attempt. `scripts/CLAUDE.md`'s fix for the spawned servers is
    # `killpg`, and it works there because `start_new_session=True` puts the
    # *server* in a group of its own. This process has no such luxury: it is
    # launched by `check.py` through `subprocess.run`, or by hand from a shell,
    # so its group is the caller's. `os.killpg(os.getpgid(0), ...)` duly killed
    # the test harness and the shell that ran it. `os.setsid()` would fix the
    # grouping and detach the controlling terminal with it, so Ctrl-C would stop
    # reaching an interactive run -- which is the thing most worth keeping.
    #
    # So the children are terminated individually. `pool._processes` is private
    # and is the only place the pool says who they are; the alternative is
    # guessing from parentage, which is worse.
    started = time.monotonic()
    done = 0
    out: list[Result] = []
    pool = ProcessPoolExecutor(max_workers=jobs or None)

    def _stop(signum: int, _frame: object) -> None:
        # **`or {}` and not `getattr(..., {})`**, which is the idiom this
        # was written with and which cannot work here.
        # `ProcessPoolExecutor._processes` **exists** and is `None` before
        # the first task spawns a worker and again once `shutdown` has run
        # its internals, so the default is never reached and `.values()`
        # raises `AttributeError: 'NoneType' object has no attribute
        # 'values'`.
        #
        # **And when it raises, the loop below never runs**, which is
        # precisely the orphaning the comment block above exists to
        # prevent: the pool's children survive, re-parented to init, with
        # a command line that `pkill -f "scripts/audit.py"` does not
        # match. Caught for real on 2026-11-30 -- a desktop sweep stopped
        # at 1,006s recorded `FAIL audit` with this traceback and its
        # workers had to be taken down by hand with two more commands.
        #
        # So a handler that cannot find the children must still shut the
        # pool down and re-raise, rather than dying inside the one path
        # that is supposed to clean up.
        children = list((getattr(pool, "_processes", None) or {}).values())
        pool.shutdown(wait=False, cancel_futures=True)
        for child in children:
            with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
                os.kill(child.pid, signal.SIGTERM)
        # Restored first, so re-raising kills this process rather than
        # re-entering here.
        signal.signal(signum, signal.SIG_DFL)
        os.kill(os.getpid(), signum)

    previous = [
        (sig, signal.signal(sig, _stop))
        for sig in (signal.SIGINT, signal.SIGTERM)
    ]
    try:
        for result in pool.map(audit, refs, chunksize=8):
            out.append(result)
            done += 1
            since = time.monotonic() - started
            if done % 200 == 0 or (done == len(refs) and len(refs) > 200):
                rate = done / since if since else 0.0
                left = (len(refs) - done) / rate if rate else 0.0
                print(f"#   {done}/{len(refs)} rows, {since:.0f}s elapsed, "
                      f"~{left:.0f}s left", file=sys.stderr, flush=True)
        pool.shutdown(wait=True)
    finally:
        for sig, handler in previous:
            signal.signal(sig, handler)
    return out


#: **One board for a row declared inert, not the full 48.** #633: the marker
#: "is a claim the audit can never contradict" -- the row was never run at
#: all, so all 814 carrying it were unexamined and one that grew a firing
#: body stayed in the inert bucket silently.
#:
#: Running them through `_attempts` would be honest and unaffordable: a row
#: that shows nothing pays every attempt, and an inert row shows nothing by
#: definition, so all 814 would pay 48 boards each -- about a 59% rise in
#: the tail that is already most of the sweep's cost.
#:
#: One board is enough for the question actually being asked. The claim is
#: *"this row has nothing to say in a fight"*; a single board cannot prove
#: it and can refuse it, which is the asymmetry #633 is about. A row that
#: does something will almost always do it on the first board, because an
#: inert-but-firing row is one that lays an effect unconditionally -- that
#: is what being mis-declared looks like.
def _attempts(out: Result):  # noqa: ANN202
    """`(seed, face, posed)`, giving up once the row has shown itself.

    **Unposed first, and every unposed attempt before any posed one.** A row
    that can show itself on a plain board must never meet a configured dummy:
    the first version posed inside `board()` for any row whose text mentioned
    a grab, which fired for **428 rows to help 50** -- 371 of them already
    working -- and two raised `KeyError: 'dummy'`. A pattern cannot tell "needs
    this state posed" from "creates this state", and it does not have to:
    `_attempts` already knows which rows have shown nothing, so the posed
    retry is free of collateral by construction.

    This is also what #437 says the cost shape is: *"`_attempts` already stops
    once a row shows itself, so the full 8 seeds x 3 faces is paid only by rows
    that never show anything"* -- 1,374 of 21,270. The posed pass is paid by
    the same few.
    """
    # Read off the row rather than from a set the caller fills, because
    # `_run_all` hands each ref to a **separate process** and a module
    # global would not travel. The header is data and every worker reads it.
    claimed = get(out.ref)
    if claimed is not None and claimed.out_of_combat:
        yield 1, None, False, "", False, False, "", ""
        return
    for posed in (False, True):
        for face in LOADED:
            for seed in range(1, TRIES + 1):
                if out.fired and (out.events & DID_SOMETHING):
                    return
                yield seed, face, posed, "", False, False, "", ""
    # **A third axis, on the same principle as the posed one.** A row naming
    # a weapon its board does not hold can show nothing however it is posed,
    # because the reader walks `Gear.weapons` and finds no match. Paid only
    # by a row that has already shown nothing through every arrangement
    # above, so it is free of collateral by construction -- #663.
    #
    # **Unposed first here too, then posed, and the pair is not optional.**
    # `f3184b` wants a weapon its header names *and* a target on the floor,
    # and with the weapon pass pinned to `posed=False` it stayed silent with
    # both halves of its answer built and neither meeting the other. Two
    # axes that each run alone compose for nobody. #708.
    # **The fourth axis**, and the three above it were all blind to a feat:
    # the header-string path reads `requires_text`/`trigger`, `_wields` has no
    # entry for any `f...` ref, and `_wanted_weapon` wants a ref. A body that
    # names a printed weapon *word* fell through all three, which is 27 rows
    # on `silent_refs`. Last, so a row that shows itself on a cheaper
    # arrangement is never credited by this one. #864.
    # **Fifth: the printed *field* a gate reads, not a word or a ref.**
    # `f139` asks `_shoots(c)` and `f140` asks `_throws(c)`, and those
    # helpers read `Weapon.ranged` and `Weapon.thrown` off what is in hand
    # -- a column, where `_wanted_by_word` matches a printed *word* and
    # `_wanted_weapon` a ref. Both rows fell through all four and sat on
    # `silent_refs`, and #629 names arming these two as its own cheapest
    # confirmation that the 35 guarded rows are guarded rather than broken.
    # Last again, for the reason the line above is last. #629.
    # **Sixth: the header says it reaches with a weapon.** `rba` names no
    # ref, no word and no column, so the five axes above all answered
    # nothing and the ranged basic could not be used on the board at all.
    # Reads the declaration, and measured at **1 row of 23,059** before
    # being written -- see `_wanted_by_declaration`. Last, like the two
    # above it, so a row that shows itself on a cheaper arrangement is
    # never credited by this one. #1068.
    for held in (*_wanted_weapon(out.ref), *_wanted_by_word(out.ref),
                 *_wanted_by_field(out.ref), *_wanted_by_declaration(out.ref)):
        for posed in (False, True):
            for face in LOADED:
                for seed in range(1, TRIES + 1):
                    if out.fired and (out.events & DID_SOMETHING):
                        return
                    yield seed, face, posed, held, False, False, "", ""
    # **Sixth: an element on the bearer's own build.** `c.element()` reads
    # `element:<type>` out of `Build.choices` and only five legs in the game
    # set one, so for a carried implement the draw never produces a bearer
    # that has one -- `i2339x1`'s whole body is `breath = c.element(); if
    # breath is not None:` and it took the early return on all eight seeds.
    #
    # **Last, and that placement is the whole of its safety.** Two earlier
    # versions of this armed from inside `board()` for any row that reads
    # the key, and both were net negative because they changed the
    # character: replacing the build `chargen.build_for` chose silenced
    # `f2045`, and switching the class silenced `p16381`, whose board is
    # arranged around its race. One row gained, two lost.
    #
    # Here it is paid only by a row that has already shown nothing through
    # every arrangement above -- the rule `#663` states for the weapon axes
    # and the reason they carry no collateral. A row that acts without an
    # element is never offered one, so it cannot be changed by this. #885.
    if _wants_an_element(out.ref):
        for posed in (False, True):
            for face in LOADED:
                for seed in range(1, TRIES + 1):
                    if out.fired and (out.events & DID_SOMETHING):
                        return
                    yield seed, face, posed, "", True, False, "", ""
    # **Seventh: somebody shoots the caster.** A row triggered on "a ranged
    # or area attack damages you" has nothing to answer on a board where no
    # creature can make one -- the foe knows `mba` and `_area_rows` reads
    # owned powers only. See `_provoke`'s `shot` arm for why this is an axis
    # and not another pass in there: an attack is the one provocation that
    # cannot be taken back, so it needs a board of its own.
    #
    # Last, for the reason every axis above it is last, and gated on the
    # trigger's own predicate so the other 23,034 rows never pay it. #816.
    if _wants_a_shot(out.ref):
        for posed in (False, True):
            for face in LOADED:
                for seed in range(1, TRIES + 1):
                    if out.fired and (out.events & DID_SOMETHING):
                        return
                    yield seed, face, posed, "", False, True, "", ""
    # **Eighth: the weather.** `world.terrain` is an empty `set()` on every
    # board this file builds, so all but one of `cast.TERRAIN_WORDS`
    # words answer False for the whole corpus and the thirteenth only
    # answers True because `#539` made `bright` the default. A clause gated
    # on one has never been reached.
    #
    # **55 rows ask**, `aquatic` 29 of them and `sunlight` 17, and most of
    # those rows already *fire* -- on a second clause that needs no weather,
    # which is exactly why this was invisible. What was untested is the
    # terrain clause, not the row.
    #
    # Last, and one word per board: dressing the floor with everything at
    # once would make a row asking for `darkness` find `sunlight` too, and
    # `TERRAIN_WORDS` holds mutually exclusive weather. A row naming two
    # gets a board for each. #1087.
    for weather in _wants_terrain(out.ref):
        for posed in (False, True):
            for face in LOADED:
                for seed in range(1, TRIES + 1):
                    if out.fired and (out.events & DID_SOMETHING):
                        return
                    yield seed, face, posed, "", False, False, weather, ""
    # **A chassis axis, for a row whose ref names none.** `#1638`.
    #
    # `_board` narrows the hand to one chassis when the ref says which --
    # 681 rows do -- and 2,192 rows of a multi-chassis class do not,
    # because a power, a feat or an item does not belong to a chassis.
    # Those got every chassis's level-0 features at once, which is what
    # `#1263` measured the cost of: four `drivers` rules read the board's
    # total where they meant one row's contribution, and `f3583` reports
    # SILENT because the board's fighter already holds all six of the
    # features it is supposed to borrow one of.
    #
    # Camille's call on the pick that restricts this rather than paying it
    # for all 2,192, `#1638`:
    #
    #   > *"your pick is good"*
    #
    # Measured: **92** of the 2,192 reach a `cf:` ref or a feature reader
    # in their own source, and one board per chassis for those is **156**
    # extra boards -- 0.65% of the corpus, against the 15-20% the issue
    # guessed before anybody counted.
    #
    # Last, and gated on having shown nothing through every arrangement
    # above, which is `#663`'s rule for every axis here: a row that
    # already fires pays none of this.
    for chassis in _wanted_chassis(out.ref):
        for posed in (False, True):
            for face in LOADED:
                for seed in range(1, TRIES + 1):
                    if out.fired and (out.events & DID_SOMETHING):
                        return
                    yield seed, face, posed, "", False, False, "", chassis


@contextlib.contextmanager
def hollowed(ref: str):  # noqa: ANN201
    """Run with this row's body replaced by one that does nothing.

    **The negative control.** A row is supposed to be credited with what
    *it* did, so replacing only its body must take all of its credit away:
    the offer still happens, the budget is still spent, `PowerUsed` is
    still emitted, and the log differs from the positive run by exactly the
    row's own output. Anything still credited afterwards was never the
    row's.

    Preferred over flipping `Trigger.when` or returning `""` from
    `world.decider`, both of which stop the row being *offered* and so
    change the shape of the run. This also works for a trait, which neither
    of those reaches: a trait is armed through `dsl.use` and never offered.

    Restores in a `finally` and it matters: `REGISTRY` is module-global and
    a pool worker handles about eight refs per chunk, so a leaked swap
    would quietly hollow somebody else's row.
    """
    p = get(ref)
    if p is None:
        yield
        return
    was = p.body

    def nothing(c: Cast) -> None:
        """Deliberately empty. See `hollowed`."""

    p.body = nothing
    try:
        yield
    finally:
        p.body = was


#: Rows with a **known** correct answer, for developing the verdict itself.
#:
#: Every one of these is run twice: as written, and `hollowed` -- its body
#: replaced by one that does nothing. The invariant is the whole of #216:
#:
#:     a row that does nothing must never report `ok`
#:
#: which needs no hand-edited gate and no judgement about what each row
#: ought to do. Chosen to cover every path through `audit`: a trait, a
#: `Hit`-triggered row, an ordinary attack, a burst, a mover, a healer.
#:
#: `f1305` is #216's own example -- the row whose gate was flipped to a
#: nonsense value by hand and which still reported
#: `ok  ConditionApplied, DamageApplied`.
VERDICT_ROWS = (
    # **`f1338`, where this was `f1305` until `#1174`.** The pin wants a
    # row that watches `Hit` from its own body and reports a verdict off
    # it; `#550` moved `f1305`'s last clause into `p2248`, so it carries
    # `implemented_in=` and `audit.py` does not fire it at all -- which
    # made the pin report `f1305 is credited with nothing as written`.
    # That is the fixture going stale, not the row going silent.
    #
    # `f1338`, `f1339`, `f1340` and `f1342` are the same shape and each
    # answers clean; the first is taken. A row named here must not be one
    # `#550` can migrate, or this recurs -- these four are unbracketed
    # and name no associated power, so none is a migration candidate.
    "f1338",     # the issue's example: watches Hit from its body
    "f2206",     # a trait laying a standing modifier
    "f2896",     # a trait laying a conditional one
    "p14271",    # an ordinary melee attack
    "p14262",    # a close burst that lays resist and vulnerability
    "mba",       # the engine's own melee basic
    # Moved out of `VERDICT_SILENT` by #629's weapon-column knob: its gate
    # is `_shoots(c)`, which reads `Weapon.ranged` off what is in hand, and
    # the board now arms a crossbow for it. Pinned on the firing side so
    # that losing the knob reds in seconds rather than at the next sweep --
    # the reason `f2470` is pinned, and the plant that found the hole in
    # this fixture.
    "f139",
    "rba",       # and the ranged one
    "p1333",     # an attack whose damage rides on the attack ability
    # **A row that can only be provoked by a swing with a class on it.**
    # Its printed trigger is "a critical hit with a `c3` attack power", and
    # every attack this harness made was a basic -- `cls=""` -- so it
    # reported UNUSED for its whole life. Pinned here because the pass that
    # reaches it (`_provoke.class_attacks`) has four moving parts, each of
    # which was wrong once: the board knows no class at-will, the first one
    # by ref needs a shield, the basic swing kills the target, and the
    # caster itself is dead by then. Remove any of them and this goes red
    # in seconds rather than at the next wide sweep. #668.
    "f2470",
)

#: Rows that **must** report silent, because the board cannot satisfy them.
#:
#: The other half of the fixture, and the half that proves the verdict has
#: not simply been loosened: #204 established that these are gated on a
#: two-weapon build the audit board never deals, so they install nothing
#: here. Before the verdict was fixed both reported `ok`, credited with the
#: board's own setup -- "a genuinely broken trait is currently
#: indistinguishable from these", as that issue put it. If either ever
#: reports credit again, the window has been widened back.
VERDICT_SILENT = (
    "f172",
    # **`f139` was pinned here and has moved to `VERDICT_ROWS`.** The
    # premise above still holds for `f172` and no longer holds for it:
    # #629's weapon-column knob arms a projectile weapon for the rows whose
    # gate reads `Weapon.ranged`, so `_shoots(c)` is true and the row lays
    # its bonus. Moved rather than deleted, which is the stronger end: a
    # row whose right answer is "fires" is checkable, where dropping it
    # would have left one fewer pin either way.
    #
    # The control this pair exists for is intact. `f172` is still gated on
    # the two-weapon build nobody deals, and `f775` and `p13813` below are
    # the stronger half by this fixture's own note -- bodies that "would
    # report credit on any board at all". Widening the window still reds.
    # **Two rows whose bodies do nothing observable anywhere**, which is a
    # stronger control than the pair above and was wanted for a reason. #204's
    # two install nothing *on this board* -- they are gated on a two-weapon
    # build the audit never deals -- so a widened window only shows up on them
    # if the board happens to be carrying the noise. These two would report
    # credit on any board at all.
    #
    # `f775`'s body is a docstring and nothing else. `p13813`'s is a single
    # `c.note`, and `Note` is deliberately outside `DID_SOMETHING` because it
    # has no actor to attribute.
    #
    # Both reported `ok` until #690: `f775` was credited
    # `RelationCleared why='start of turn'` -- an effect expiring, by the
    # engine's own housekeeping -- and `p13813` was credited `Moved`,
    # `RelationCleared` and `ConditionApplied` for the **caster's own walk to
    # the kill that provoked it**, the five relations the corpse dropped, and
    # the grab the provoking row laid. Found by #633's inert gate, which is
    # what a declared-inert row is good for: a control group for this
    # attribution.
    "f775",
    "p13813",
)

#: Pinned rows that do **not** verdict correctly, named so the rest can be a
#: gate. Red if one heals, red if anything joins it.
#:
#: **Empty, and that is the point of having had it.** It held `p14262` for
#: one day: the row kept `ConditionApplied, EffectApplied` after its body
#: was emptied, because an item's properties arm inside its own use and the
#: last-resort path credited the whole window. Two mechanisms were tried --
#: depth kept them (deeper is a row's own nested work) and label lost 23
#: working rows (`c.ongoing` labels `"ongoing 5"`). `Effect.by` made the
#: test exact rather than a guess, and the entry came straight back out.
#: #579, #580.
VERDICT_KNOWN: dict[str, str] = {}


def _a_crash_behind_a_blow_is_seen(ref: str = "f2206") -> list[str]:
    """Lay a watch that crashes once its owner is hit, and one that does nothing. #2559."""
    from combat_engine.engine.events import Hit

    def breaks(c: Cast) -> None:
        def struck(ev: Hit) -> None:
            if ev.target == c.me:
                raise RuntimeError("behind the blow")

        c.watch(Hit, struck)

    def holds(c: Cast) -> None:
        c.watch(Hit, lambda _ev: None)

    row, wrong = get(ref), []
    if row is None:
        return [f"{ref} is not a declared row"]
    was = row.body
    try:
        for body, seen in ((breaks, True), (holds, False)):
            row.body = body
            got = audit(ref)
            if ("behind the blow" in got.error) is not seen or (got.error and not seen):
                wrong.append(f"{ref}: a crash when its owner is hit is "
                             f"{'missed' if seen else 'reported where there is none'} "
                             f"({got.struck} blows)")
    finally:
        row.body = was
    return wrong


def _a_row_that_ignores_a_blow_is_named(ref: str = "f2206") -> list[str]:
    """Bodies that do nothing about a blow on their owner, and ones that do. #2648."""
    from combat_engine.engine import Window
    from combat_engine.engine.events import DamageRolled, Hit

    tally: list[int] = []

    # Each lays something of its own first, or the row is silent and not idle.
    def counts(c: Cast) -> None:
        def struck(ev: Hit) -> None:
            if ev.target == c.me:
                tally.append(1)

        c.bonus("damage", 1, on=c.me, until=When.ENCOUNTER)
        c.watch(Hit, struck, until=When.ENCOUNTER)

    def lays(c: Cast) -> None:
        def struck(ev: Hit) -> None:
            if ev.target == c.me:
                c.penalty("attack", 1, on=ev.attacker)

        c.bonus("damage", 1, on=c.me, until=When.ENCOUNTER)
        c.watch(Hit, struck, until=When.ENCOUNTER)

    def lays_after(c: Cast) -> None:
        def struck(ev: Hit) -> None:
            if ev.target == c.me:
                c.penalty("attack", 1, on=ev.attacker)

        c.bonus("damage", 1, on=c.me, until=When.ENCOUNTER)
        c.watch(Hit, struck, until=When.ENCOUNTER, waits=True)

    def shaves(c: Cast) -> None:
        def struck(ev: DamageRolled) -> None:
            if ev.target == c.me:
                ev.amount = max(0, ev.amount - 1)

        c.bonus("damage", 1, on=c.me, until=When.ENCOUNTER)
        c.watch(DamageRolled, struck, until=When.ENCOUNTER, window=Window.BEFORE)

    def another(c: Cast) -> None:
        def struck(ev: Hit) -> None:
            if ev.attacker == c.me:
                c.penalty("attack", 1, on=ev.target)

        c.bonus("damage", 1, on=c.me, until=When.ENCOUNTER)
        c.watch(Hit, struck, until=When.ENCOUNTER)

    def anybody_else(c: Cast) -> None:
        def struck(ev: Hit) -> None:
            if ev.attacker != c.me or ev.target == c.me:
                return
            c.penalty("attack", 1, on=ev.target)

        c.bonus("damage", 1, on=c.me, until=When.ENCOUNTER)
        c.watch(Hit, struck, until=When.ENCOUNTER)

    row, wrong = get(ref), []
    if row is None:
        return [f"{ref} is not a declared row"]
    was = row.body
    try:
        for body, idle, what in (
            (counts, True, "only keeps a tally of the blows"),
            (lays, False, "lays a penalty on whoever hit it"),
            (lays_after, False, "does so once the hit is over"),
            (shaves, False, "takes a point off the damage"),
            (another, False, "waits for its own hit, not for one on it,"),
            (anybody_else, False, "leaves its owner out of it"),
        ):
            row.body = body
            _asks_after_its_owner.cache_clear()
            got = audit(ref)
            if got.idle is not idle or got.error or not got.struck:
                wrong.append(f"{ref}: a row that {what} is {'' if got.idle else 'not '}called "
                             f"idle ({got.struck} blows, answered {got.answered})"
                             f"{got.error[-200:]}")
    finally:
        row.body = was
        _asks_after_its_owner.cache_clear()
    if not tally:
        wrong.append(f"{ref}: the watch that keeps a tally was never called")
    # A minion that answers a miss, and has one hit point to lose to the hits before it.
    if not (minion := audit("m4911a0")).answered:
        wrong.append(f"m4911a0: struck {minion.struck} times, and it never answered")
    return wrong


def verdicts(refs: tuple[str, ...] = VERDICT_ROWS) -> list[str]:
    """Check the verdict against rows whose right answer is known.

    Seconds rather than the ten minutes a full sweep costs, which is the
    point: `audit.py` is in `WIDE`, so every edit to it widens `--changed`
    back to all 12,197 rows and there is otherwise no way to iterate on the
    verdict at all.

    Returns the complaints. Empty is good.

    **This is the enforcement point, and deliberately not `audit` itself.**
    #216 suggests running the control for every row. Two reasons not to:
    it costs one extra board per row that fires -- about a quarter on top
    of a full sweep, which is the cost this file has just been taught to
    avoid -- and, worse, it is not sound in general. `out.events` is a
    **union across attempts** (`_attempts` stops as soon as a row shows
    itself, a hollowed row never does), so a hollowed run explores all 24
    attempts where the live run may have stopped at one, accumulates a
    larger set of nearby noise, and subtracting it could take away credit
    the row had genuinely earned.

    Against a pinned list that hazard is answerable by reading the result,
    which is why the control lives here. The attribution fixes in
    `_its_own_slice` and the trait branch are what make the ordinary
    verdict honest; this is what stops them being quietly widened again.
    """
    wrong: list[str] = []
    for ref in refs:
        if get(ref) is None:
            wrong.append(f"{ref} is not a declared row")
            continue
        live = audit(ref)
        with hollowed(ref):
            dead = audit(ref)
        if live.error:
            wrong.append(f"{ref} raises as written: {live.error.strip()[-200:]}")
        # The invariant. A hollowed row emits its `PowerUsed` and nothing
        # else, so anything in `DID_SOMETHING` here is credit the row did
        # not earn -- the harness's own provocation, or the board's setup.
        if not dead.silent:
            wrong.append(
                f"{ref} still credited with "
                f"{', '.join(sorted(dead.events & DID_SOMETHING))} "
                f"after its body was emptied"
            )
        # And the positive half, so the check cannot pass by crediting
        # nothing to anybody.
        #
        # **Two ways to fail it, and only one was asked.** `live.fired and
        # live.silent` says nothing at all about a row that never fired --
        # the `and` short-circuits -- so a pinned row sliding to UNUSED was
        # waved through. Found by a plant: `f2470` was pinned here *because*
        # a new pass in `_provoke` is what reaches it, the pass was then
        # removed, the row went back to UNUSED and this still reported 13 of
        # 13. A fixture of rows with a known correct answer has to notice
        # the answer going missing. #668.
        if not live.fired:
            wrong.append(f"{ref} could not be used on the board at all")
        elif live.silent and ref not in KNOWN_SILENT:
            wrong.append(f"{ref} is credited with nothing as written")
    for ref in VERDICT_SILENT:
        if get(ref) is None:
            wrong.append(f"{ref} is not a declared row")
            continue
        got = audit(ref)
        if not got.silent:
            wrong.append(
                f"{ref} is credited with "
                f"{', '.join(sorted(got.events & DID_SOMETHING))}, "
                f"but the board cannot satisfy it -- see VERDICT_SILENT"
            )
    return (wrong + _a_crash_behind_a_blow_is_seen()
            + _a_row_that_ignores_a_blow_is_named())


#: Set by `impact.py --record` to the base path for this run's coverage
#: data. Absent on every ordinary run, which is why the hook below costs one
#: `os.environ` lookup per row and nothing else.
IMPACT = "COMBAT_ENGINE_IMPACT"

#: Which directories to measure, `os.pathsep`-joined. `impact.NARROWABLE` is
#: the authority and hands it over here, so the two cannot drift. Absent
#: means the whole package, which is only what a hand-run would want.
IMPACT_SOURCE = "COMBAT_ENGINE_IMPACT_SOURCE"

#: This worker's `Coverage`, started lazily on its first row. One per
#: process, never shared -- `data_suffix=True` gives each its own file and
#: `coverage combine` merges them afterwards.
_RECORDER: Any = None


def _label_this_row(ref: str) -> None:
    """Tag everything this row executes with its ref, while recording.

    **The worker-side half of `impact.py`, and the half that did not exist.**
    That file declared this environment variable and said `audit.py` reads
    it; nothing did, so recording could only run in one process -- 1.0
    rows/s against the pool's 20, which is the 6.4 hours #853 measured.
    The instrumentation itself costs about 2x per worker; the rest was
    entirely the serial-ness.

    A measurement context has to be switched **inside the process doing the
    work**, so it cannot be done from the parent. Started here rather than
    in a pool `initializer` because `_run_all` runs serially for a small
    scope and `--jobs 1`, and a lazy start covers both without a second
    path.

    `atexit` is what saves it: `ProcessPoolExecutor` gives no per-worker
    teardown, and a worker that exits without saving contributes nothing --
    silently, which is the failure `impact.record`'s context count is there
    to catch.
    """
    global _RECORDER
    base = os.environ.get(IMPACT)
    if not base:
        return
    if _RECORDER is None:
        import atexit

        import coverage

        where = os.environ.get(IMPACT_SOURCE, "")
        _RECORDER = coverage.Coverage(
            data_file=base,
            data_suffix=True,
            source=(where.split(os.pathsep) if where
                    else [str(ROOT / "src" / "combat_engine")]),
            branch=False,
        )
        _RECORDER.start()
        atexit.register(_save_this_worker)
    _RECORDER.switch_context(ref)


def _save_this_worker() -> None:
    """Stop and write this worker's slice. Registered with `atexit`."""
    global _RECORDER
    if _RECORDER is None:
        return
    recorder, _RECORDER = _RECORDER, None
    with contextlib.suppress(Exception):
        recorder.stop()
        recorder.save()


def audit(ref: str) -> Result:
    """One row, audited, with its body runs counted.

    **The counter is here rather than behind a flag**, because the number
    it produces is the one a reader of a SILENT verdict wants and the one
    `fired` was being mistaken for. `#1647`:

    ```
    f3482                  fired=21   body runs 0
    cf:fighter-knight-f15  fired= 6   body runs 0
    f1704                  fired= 1   body runs 1
    ```

    `fired` counts attempts that reached the `use` -- three `out.fired +=
    1` sites, each after a successful `use`/`_provoke`/
    `_use_with_any_grip` -- so it is honest about what it counts and the
    prose around it was not. *"fired 21 times and did nothing"* reads as
    "ran 21 times and declined", and `f3482` never ran at all.

    Cheap, which is why it is not a flag: one list append per body run,
    and the wrapper is installed once per audited row. `--body-runs` costs
    0.95s a row because it audits **serially**, not because counting is
    expensive -- and it reads this field now instead of building its own
    wrapper.

    `get(ref) is REGISTRY[ref]`, so replacing `.body` reaches the object
    the harness fires. Restored in a `finally`, and the mutation is
    process-local: `audit` runs in a pool worker with its own registry.

    **`runs` is not "of `fired`" and can exceed it**, which is why no
    message prints them as a ratio. A body runs **once per target**, so
    one use of a burst runs it several times: `m6086a5` measures
    `offered=12, runs=20`. The two count different events and the only
    honest reading of the pair is side by side.
    """
    from combat_engine.engine.dsl import REGISTRY

    row = REGISTRY.get(ref)
    real = getattr(row, "body", None) if row is not None else None
    if real is None:
        return _audit_once(ref)
    runs: list[int] = []

    # **`functools.wraps`, and without it the counter changed the thing it
    # counts.** Six sites read `inspect.getsource(body)` -- `dsl` twice,
    # `query` twice (one of them `_does_more_than_damage`, which decides a
    # chargen draw term) -- so a bare wrapper hands all six **the
    # wrapper's** source instead of the row's. Measured: `f1742` came out
    # `offered 48` wrapped and `offered 96` unwrapped, so the number was
    # halved by the instrument.
    #
    # `wraps` sets `__wrapped__`, which `inspect.getsourcelines` follows
    # (`object = unwrap(object)`), so every one of those six reads the
    # row's real code again. Verified against the unwrapped run: the
    # offered counts match.
    @wraps(real)
    def counted(c: object, _real: Callable[[object], object] = real,
                _runs: list[int] = runs) -> object:
        _runs.append(1)
        return _real(c)

    # **`body_alt` too, or a two-branch row reports a body that never
    # ran.** `dsl` picks `(self.body_alt or self.body)` on the alt
    # branch, so that call bypasses a wrapper on `body` alone -- and the
    # verdict would then print "its body never ran" of a row that ran.
    # One row in the tree carries one today, which is exactly the size of
    # population a wrapper quietly misses.
    alt = getattr(row, "body_alt", None)
    if alt is not None:
        @wraps(alt)
        def counted_alt(c: object,
                        _real: Callable[[object], object] = alt,
                        _runs: list[int] = runs) -> object:
            _runs.append(1)
            return _real(c)

        object.__setattr__(row, "body_alt", counted_alt)
    object.__setattr__(row, "body", counted)
    try:
        if _waits_for_a_blow(ref):
            answers = _Answers(ref)
            with answers.listening():
                out = _audit_once(ref, runs, answers)
            out.answered = answers.count
        else:
            out = _audit_once(ref, runs)
    finally:
        object.__setattr__(row, "body", real)
        if alt is not None:
            object.__setattr__(row, "body_alt", alt)
    out.runs = len(runs)
    return out


def _audit_once(ref: str, runs: list[int] | None = None,
                answers: _Answers | None = None) -> Result:
    _label_this_row(ref)
    out = Result(ref=ref)
    declared = get(ref)
    # A trait is armed by `Encounter.start`, not taken as an action, so by
    # the time the board is built it is already in force and using it again
    # is correctly refused. Firing it a second time would report every trait
    # in the game as unusable, which is the instrument lying about the fix.
    #
    # **A row with a trigger is not a trait, whatever its action costs.**
    # This read `action is ActionType.NONE` alone, and the `if trait:`
    # branch below returns before the triggered branch is ever reached --
    # so every `action=NONE` row carrying a printed trigger was counted as
    # fired on the strength of board *setup*, and its body never ran once.
    # A body that raised outright still reported "fires and does
    # something". The whole feat corpus is written in exactly that shape,
    # so this was the gate on roughly four hundred rows and it was open.
    # `turns.arm_traits_of` has always drawn the line in the right place:
    # a trait is `action=NONE` **with no trigger**.
    trait = (
        declared is not None
        and declared.action is ActionType.NONE
        and not declared.triggers
    )
    # A row with a declared trigger reads the event it is answering. Calling
    # it as a plain action hands it no event, so its first line finds nothing
    # to respond to and it returns -- reported as silent, when what was wrong
    # was the way it was fired. These are played instead: the dispatcher is
    # allowed to offer them, in the situation the trigger names.
    triggered = declared is not None and bool(declared.triggers)
    # Seeds and faces do different jobs, so they stop for different reasons.
    #
    # A **face** is a branch of the row -- what it does on a critical, what
    # it does on a fumble -- and all three are always tried.
    #
    # A **seed** is another arrangement of the board, and seeds exist only to
    # find one where the row can fire at all. Once it has fired *and* done
    # something on this face, the rest re-prove the same thing. Eight of them
    # meant twenty-four boards for every row, and the audit builds a hundred
    # thousand boards.
    world, caster = None, 0
    for seed, face, posed, held, element, shot, weather, chassis in _attempts(out):
        try:
            world, caster, _armed = board(ref, seed, pose=posed, arm=held,
                                          element=element, terrain=weather,
                                          chassis=chassis)
            # **Whether the caster was given the row, asked once.** Sticky:
            # any board that held it answers the question for the row, so a
            # later attempt whose hand differs cannot erase the fact. See
            # `Result.held_it`.
            if out.held_it is not True:
                from combat_engine.engine.components import Powers as _Powers

                _known = world.get(caster, _Powers)
                out.held_it = bool(_known and ref in _known.all)
            world.rng.loaded = face
            if not (trait or triggered):
                # The rows this one is printed beside, **before** the
                # cursor. A second card's parent, the power a feat's
                # prerequisite names, an item's other block: each has to
                # have happened for the row to have anything to answer,
                # and none of it is the row's own work -- so it belongs
                # on the far side of the line the events are counted from
                # or every such row would pass on its sibling's doing.
                _use_rows(world, caster, _siblings(ref), _nearest_foe(world, caster),
                          skip=ref)
            cursor = len(world.bus.log)
            # Asking whether *any* effect was live was unconditionally true
            # -- the board burns a dummy -- so a row that installed nothing
            # at all still counted as having done something, and the silent
            # check could never fire through this branch.
            had = set(world.effects.live) if not (trait or triggered) else _marks(world).armed
            if trait:
                out.fired += 1
                # **Its own arming, not the whole of setup.** This was
                # `armed` -- every event between the spawns and the end of
                # `Encounter.start()`, minus three noise kinds -- which is
                # every creature's traits arming, the initiative rolls and
                # whatever the board did to dress itself. So a trait that
                # installed nothing was credited with its neighbours' work,
                # which is #216's second half and #204's first.
                #
                # The same depth-bounded slice the triggered branch uses,
                # from this trait's own `use()`. `dsl.use` emits `PowerUsed`
                # while arming, so there is a mark to find.
                own_now = _its_own_slice(world, ref, _marks(world).cursor)
                mine_now = {e.kind for e in own_now} if own_now is not None else set()
                nested_now = _used_inside(own_now)
                dealt_now = _dealt_by(world, (ref, *nested_now),
                                      _marks(world).cursor)
                out.events |= (mine_now - PROVOKE_NOISE - BY_NAME) | (
                    {"DamageApplied"} if dealt_now else set()
                ) | _claimed(world, ref, _marks(world).cursor,
                             nested_now, own=own_now) | _own_unbinding(
                    # **`None` is no evidence here too.** Every other term
                    # on this expression already treats a missing mark that
                    # way -- `mine_now` is `set()`, `_payout` returns an
                    # empty set -- and this one read the whole fight
                    # instead. `cf:fighter-knight-f15` was credited with
                    # `RelationCleared` and nothing else while its body ran
                    # **0 times out of 6 firings**, off a 190-event window
                    # that was every creature's work from
                    # `Encounter.start()` onward. #1637.
                    own_now if own_now is not None else []
                )
                # A trait's effect was installed by arming, so it is measured
                # against the board before that.
                #
                # **By label, not by `source`.** `e.source == caster` is the
                # caster's *entity*, and its class features arm at the same
                # moment and are sourced to it too -- so a trait that
                # installed nothing was credited with an effect one of its
                # neighbours laid. `durations.keywords_of` records the
                # **`Effect.by`, which is the laying ref outright (#580),
                # not the label.** This read `str(e.label).startswith(ref)`
                # and that is unsound in the direction that over-credits:
                # `f139`'s emptied body was credited `ConditionApplied` for
                # an effect labelled `f1397 speed+1`, because `"f1397"`
                # starts with `"f139"`. A different feat.
                #
                # The item path below already makes this exact argument and
                # already uses `by` -- *"`Effect.by` is the laying ref
                # outright (#580), so the same test is exact instead of a
                # guess"* -- so this is the established pattern in this
                # file arriving at the one path that still guessed.
                #
                # Exact rather than boundary-prefixed, because `by` holds
                # one ref and needs no convention. `_claimed` reads the
                # *event's* label, where there is no `by` to read, and
                # takes the boundary instead.
                mine_eff = {
                    i for i, e in world.effects.live.items()
                    if _its_own(str(getattr(e, "by", "") or ""), ref)
                } - _marks(world).staged
                if mine_eff - _marks(world).setup:
                    out.events.add("ConditionApplied")
                continue
            if triggered:
                # From the top of the fight, not from here. The dispatcher
                # is armed inside `Encounter.start()` and the opening
                # `InitiativeRolled` is announced there, so a row that
                # answers one has already fired by the time this line runs.
                cursor = _marks(world).cursor
                if not _provoke(world, caster, ref, cursor, shot=shot):
                    continue
                out.fired += 1
                # Only what happened *after* the row itself went off. The
                # old form subtracted a fixed list of event kinds, which
                # left `Dropped`, `Died`, `ConditionApplied` and
                # `EffectExpired` from the provocation credited to the row
                # -- so a row whose body could not act on this board still
                # passed, carrying the consequences of being attacked.
                # Damage the row itself dealt is credited even though the
                # provocation's damage is not: `PROVOKE_NOISE` drops both
                # kinds wholesale, so a triggered row whose *whole content*
                # is damage reported silent however well it worked.
                credited, own, _nested, _dealt = _payout(world, ref, cursor)
                # **Damage this row dealt, by name.** `PROVOKE_NOISE` drops
                # both damage kinds wholesale -- it has to, the provocation
                # is an attack -- so a triggered row whose whole content is
                # damage reported silent however well it worked. `detail` is
                # the channel: `Cast.damage` stamps `detail or self.ref`.
                #
                # **Prefix, not equality.** `half_damage` stamps
                # `"<ref> (half)"`, `absorb` `"<ref> (absorbed)"` and a zone
                # burn `"<ref> zone"`, so `== ref` missed every one of them.
                # Parenthesised. `-` binds tighter than `|`, so the old
                # `mine - PROVOKE_NOISE | (mine & {"DamageApplied"})` read as
                # `(mine - PROVOKE_NOISE) | (mine & {"DamageApplied"})` --
                # re-crediting **any** DamageApplied in the window whoever
                # dealt it, and making the `detail` test above dead code.
                # That one line is why #216's `f1305` reported
                # `ok  ConditionApplied, DamageApplied` with its gate false.
                out.events |= credited
                # **All three of these read the whole window and credited
                # the provocation**, which for a row triggered by "you kill
                # an adjacent creature" is the *caster* walking over and
                # killing one. `p13813`, whose entire body is a `c.note`, was
                # credited `Moved`, `RelationCleared` and `ConditionApplied`
                # for that walk, the five relations the corpse dropped, and
                # the grab the provoking row laid. #690, and it is #216
                # arriving a fourth time by the one route the depth bound
                # had been left out of.
                # **And `None` is no evidence, which is the fourth and last
                # place the raw window was reachable.** `own` comes from
                # `_payout`, which returns `None` when the row left no
                # `PowerUsed` mark -- and `cursor` here is
                # `_marks(world).cursor`, the top of the fight, so the
                # fallback was *every* event from `Encounter.start()`
                # onward. `p16483` and `i1805p2` were credited
                # `MoveStart, Moved, MoveEnd` off it while their bodies ran
                # **0 times**: the caster's own walk, attributed to them
                # because `_own_movement` asks about the creature and not
                # about the row. #1637.
                window = own if own is not None else []
                out.events |= _own_movement(window, caster)
                out.events |= _own_unbinding(window)
                # **By `Effect.by`, not by a diff of what is live.** The diff
                # counted any effect anybody laid, so the provocation's own
                # modifiers answered for the row. `Effect.by` is the laying
                # ref outright (#580) and the last-resort branch below
                # already uses it, for this exact fault on `p14262`.
                # **Minus what the harness forged**, which is the whole
                # of `#1637`: three provocation passes lay a hold carrying
                # this row's own ref, so `by == ref` is exact and asking
                # the right question of a staged lie. `_Marks.staged` is
                # where they say so.
                mine_eff = {
                    i for i, e in world.effects.live.items()
                    if getattr(e, "by", "") == ref
                } - _marks(world).staged
                if mine_eff - had:
                    out.events.add("ConditionApplied")
                continue
            if not _use_with_any_grip(world, caster, ref):
                continue
            out.fired += 1
            # This last-resort path credits every event name in the window
            # wholesale, which is deliberate and much looser than the two
            # above. Only `RelationCleared` is held back, and only because
            # every attack emits one: see `PROVOKE_NOISE`. Subtracting the
            # whole of `PROVOKE_NOISE` here would re-judge a great many rows
            # that have nothing to do with this change.
            #
            # **The two effect kinds are attributed, now that an effect says
            # who laid it.** `p14262` -- the tenth pinned row, and the one
            # failure `--verdicts` carried for its whole life -- was
            # credited with `ConditionApplied, EffectApplied` *after its
            # body was emptied*, because an **item's properties arm inside
            # the row's own use** and this path credited every event in the
            # window wholesale.
            #
            # An earlier attempt attributed by **label** and had to be
            # reverted: it reached 10 of 10 here and silenced **23 working
            # rows**, because `startswith(ref)` is not sound --
            # `c.ongoing` labels `"ongoing 5"`, `c.deals` labels
            # `"deals:fire:weapon"`, one monster file labels
            # `"{entity}:{ref}"`. `Effect.by` is the laying ref outright
            # (#580), so the same test is exact instead of a guess.
            mine_eff = {
                i for i, e in world.effects.live.items()
                if getattr(e, "by", "") == ref
            } - _marks(world).staged
            laid = bool(mine_eff - had)
            # **The row's own slice, not the raw window, and this branch
            # was the last one still reading the window wholesale.** Every
            # other path here attributes -- `_payout`, the trait branch,
            # `_claimed`, `_own_movement`, `_own_unbinding` -- and the
            # comment above admits this one was deferred because
            # narrowing it "would re-judge a great many rows". It does,
            # and that is the point: six rows declaring
            # `out_of_combat=True` were reported AWAKE off this line, and
            # every one of them had a slice holding nothing but its own
            # `Note`. `p15850`'s whole printed Effect is *"you ask a
            # question and receive a vague notion of the future"* during
            # an extended rest, and it was credited with `ActionGranted`,
            # `DamageApplied` and `EffectExpired` -- the board's, not
            # its. #216 and #690 arriving by the one route left open.
            #
            # `is not None`, not `or`, and the difference is load-bearing
            # now in a way it was not before: an **empty** slice means the
            # row ran and did nothing, where `None` means no mark was
            # found. `or` collapses the two, so the row that ran and did
            # nothing fell straight back to the whole window and was
            # credited with everything in it -- which is the exact failure
            # this change is about, reached by the shorter route.
            # `_its_own_slice`'s own docstring is about keeping those two
            # answers apart.
            # **And `None` credits nothing either, which is the last place
            # the raw window was still reachable.** The paragraph above
            # draws the line between an *empty* slice and a `None` one and
            # then sent `None` straight back to `world.bus.log[cursor:]`
            # -- which here is the whole fight from `Encounter.start()`,
            # every creature's `InitiativeRolled` included. Measured on
            # the six rows `#1637` names: all six take this branch, all
            # six get `None`, and their "slices" are **154 to 190
            # events** of other creatures' work. `f3482` was credited
            # with a `ConditionApplied` while its body ran **0 times out
            # of 21 firings**.
            #
            # `_payout` has done the right thing with `None` all along
            # (`return set(), None, (), False`), so this is the same rule
            # arriving at the branch that was exempted from it. A row
            # with no mark of its own has not been *shown* to do
            # anything, and a verdict that cannot tell that from a row
            # that did is the thing this instrument is for. #1637.
            own = _its_own_slice(world, ref, cursor)
            window = own if own is not None else []
            out.events |= (
                {e.kind for e in window}
                - {"RelationCleared", "EffectApplied"}
            ) | _own_unbinding(window)
            if laid:
                out.events |= {"ConditionApplied", "EffectApplied"}
        except Exception:  # the traceback is the finding
            out.error = traceback.format_exc()
            out.class_swings = _CLASS_SWINGS_SEEN.get(ref)
            return out
    out.class_swings = _CLASS_SWINGS_SEEN.get(ref)
    # On the board it was last played on, after everything it is judged by.
    if world is not None and out.fired and _waits_for_a_blow(ref):
        ran = len(runs or ())
        if answers is not None:
            answers.on = True
        try:
            out.struck = _strike_the_owner(world, caster)
        except Exception:  # the traceback is the finding
            out.error = traceback.format_exc()
        finally:
            if answers is not None:
                answers.on = False
        # What the blows set off is not the row being used.
        del (runs or [])[ran:]
    return out


def _why_never(never: list[Result]) -> None:
    """Group the rows the harness could not use by what is in the way.

    **A count is not a work queue**, which is why nobody had read this set: the
    figure has been printed for months and the refs never were. #214's own last
    comment names the interesting minority -- the rows that declare no trigger,
    carry no Requirement, and still could not be used -- and that group is only
    visible if the set is grouped rather than totalled.

    The order matters: a row with a trigger is waiting for something to fire and
    is explained, so it is reported first and dismissed. What is left is the
    diagnosable part.
    """
    from collections import Counter

    triggered: Counter = Counter()
    gated: list[str] = []
    bare: list[str] = []
    unheld: list[str] = []
    for r in never:
        row = REGISTRY.get(r.ref)
        if row is None:
            continue
        # **Asked before the trigger and before the Requirement, because it
        # strictly dominates both.** A row the caster never held could not
        # have been used however well it is written, so reporting it as
        # "waiting for a trigger" names a cause that is not the binding
        # one. Measured: the live hand says 94 rows are simply absent where
        # this function said 90 were "bare" and filed the rest under the
        # other two headings.
        if r.held_it is False:
            unheld.append(r.ref)
            continue
        if getattr(row, "on", None) is not None:
            # **`on=` may be a tuple of triggers**, and assuming one crashed this
            # on the full corpus -- so the flag worked on every narrow set it was
            # tried against and died the first time it was asked the question it
            # exists for. A row with two trigger events is counted under each,
            # because "what is this waiting for" has two answers and either
            # firing would explain it.
            for trig in (row.on if isinstance(row.on, tuple) else (row.on,)):
                event = getattr(trig, "event", None)
                if event is None:
                    continue
                triggered[event.__name__ if isinstance(event, type)
                          else type(event).__name__] += 1
        elif getattr(row, "requires", None) is not None or getattr(row, "requires_text", ""):
            gated.append(r.ref)
        else:
            bare.append(r.ref)
    if unheld:
        print(f"      **the caster never held the row: {len(unheld)}** -- it"
              f" could not have been used however well it is written, so"
              f" this is reported before any other cause")
        print("        " + ", ".join(sorted(unheld)[:16])
              + (" ..." if len(unheld) > 16 else ""))
    if triggered:
        print("      waiting for a trigger to fire, by event:")
        for name, n in triggered.most_common(8):
            print(f"        {name:<22} {n}")
    # **Two silences the pass used to collapse into one**, `#1266`. A row
    # waiting on a critical with a class attack power is posed only when
    # the die stream happens to land a 20 -- forcing it was tried and cost
    # 16 rows -- so the fragility stays and this is what stops it being
    # invisible. A row whose borrowed swings were all *illegal* is a board
    # fault worth fixing; a row whose swings were legal and never crit is
    # luck, and the two want opposite responses.
    never_legal = sorted(r.ref for r in never
                         if r.class_swings and r.class_swings[1] == 0)
    never_crit = sorted(r.ref for r in never
                        if r.class_swings and r.class_swings[1] > 0
                        and r.class_swings[2] == 0)
    if never_legal:
        print(f"      **no borrowed class swing was even LEGAL: "
              f"{len(never_legal)}** -- a board fault, not luck: the"
              f" creature could not pay for or reach with any power of its"
              f" own class")
        print("        " + ", ".join(never_legal[:10])
              + (" ..." if len(never_legal) > 10 else ""))
    if never_crit:
        print(f"      a borrowed class swing landed but none CRIT:"
              f" {len(never_crit)} -- luck, on this seed's die stream;"
              f" `LOADED` pins one attempt to the missing face on purpose")
        print("        " + ", ".join(never_crit[:10])
              + (" ..." if len(never_crit) > 10 else ""))
    if gated:
        print(f"      a Requirement the board cannot meet: {len(gated)}")
        print("        " + ", ".join(sorted(gated)[:10])
              + (" ..." if len(gated) > 10 else ""))
    if bare:
        print(f"      **no trigger and no Requirement, and still unusable: "
              f"{len(bare)}**")
        print("        " + ", ".join(sorted(bare)[:16])
              + (" ..." if len(bare) > 16 else ""))
    # **Every ref, not a sample of them.** A change to what the board hands a
    # row moves this set in both directions at once, and the last attempt at one
    # was net zero on the count while breaking four rows -- only diffing the
    # refs showed it. A truncated list cannot be diffed, so the whole set goes
    # to a file and the summary above stays readable.
    out = Path("logs") / "never.txt"
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text("\n".join(sorted(r.ref for r in never)) + "\n")
        print(f"      every ref: {out}")
    except OSError:
        pass



#: An event class as a reason would spell one: a capitalised word ending in
#: one of the suffixes this engine's events use. Narrow on purpose -- a bare
#: capitalised word in prose is not a claim about an event.
_EVENTISH = re.compile(
    r"\b([A-Z][A-Za-z]*(?:Applied|Rolled|Used|Resolved|Expired|Spent"
    r"|Changed|Resized))\b"
)


def _dead_premises() -> list[str]:
    """An excuse whose reason names a symbol the tree no longer has.

    **The conclusion is checked and the premise is not, which is #545's
    sharper finding.** `audit.py` already refuses an excuse naming an
    undeclared row, and already reports an excuse whose row has started
    firing -- both tests of the *verdict*. Neither reads the sentence. So an
    entry can stop being true while staying green: `i2318p1`'s reason said
    the verb *"announces only a Note"*, the verb was given two events, and
    the row stayed silent for an entirely different cause. Three stale
    reasons were found by hand in one day and none by a gate.

    This is the half of that which is mechanical: a reason naming `c.foo`,
    `query.foo` or an event class that does not exist cannot be true,
    whatever the row is doing.

    **Deliberately narrow, and the measurement says why.** Across 193
    entries the reasons name a symbol **4 times, in 3 of them** -- they are
    prose, not references -- so this gate is nearly vacuous today and will
    not catch the `i2318p1` shape, where every symbol named still existed. It
    earns its microseconds as a rename guard: one rename wave already
    produced a stale excuse (`cf:wizard-implement`), and the same wave
    hitting a verb named in a reason goes red here instead of silently
    describing something gone.

    The richer check #545 asks for -- *"a `KNOWN_SILENT` entry naming a verb
    or an event that no longer behaves as the text says"* -- is **not
    buildable against prose**, and that is the finding rather than a
    shortfall: making it checkable means the entries carrying a structured
    premise, which is an authoring convention for 193 of them and a call
    rather than a patch. Recorded on the issue.
    """
    from combat_engine.engine import query as _query
    from combat_engine.engine.cast import Cast as _Cast

    verbs = {n for n in dir(_Cast) if not n.startswith("__")}
    readers = {n for n in dir(_query) if not n.startswith("_")}
    events = _event_names()
    out: list[str] = []
    for ref, reason in sorted(KNOWN_SILENT.items()):
        text = reason if isinstance(reason, str) else str(reason)
        for name in re.findall(r"\bc\.([a-z_][a-z_0-9]*)", text):
            if name not in verbs:
                out.append(f"{ref}'s reason names c.{name}, which Cast has not")
        for name in re.findall(r"\bquery\.([a-z_][a-z_0-9]*)", text):
            if name not in readers:
                out.append(f"{ref}'s reason names query.{name}, which does not exist")
        for name in _EVENTISH.findall(text):
            if name not in events:
                out.append(f"{ref}'s reason names {name}, which is not an event class")
    return out


#: Rows in one run before it is a heavy job: about four minutes at the
#: ledger's wide-sweep rate. #1874.
HEAVY_ROWS = 4000


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("refs", nargs="*", help="rows to fire; default is all of them")
    ap.add_argument(
        "--class",
        dest="cls",
        action="append",
        help="only this class; repeatable. Without `append` a second one "
        "silently replaced the first, so `--class rogue --class ranger` "
        "quietly audited ranger alone and reported success.",
    )
    ap.add_argument("--level", type=int, help="only this level")
    ap.add_argument("--monsters", action="store_true", help="monster abilities only")
    ap.add_argument("--verbose", action="store_true", help="say what each row did")
    ap.add_argument("--changed", action="store_true",
                    help="only rows in content files that differ from HEAD")
    ap.add_argument("--since", action="store_true",
                    help="only rows in content files touched since the last "
                         "full sweep. `--changed` sees uncommitted work only, "
                         "so a committed row goes unlooked-at until its file is "
                         "edited again -- see #298 and `_since`")
    ap.add_argument("--never", action="store_true",
                    help="list the rows the harness could not use, grouped by why")
    ap.add_argument("--verdicts", action="store_true",
                    help="check the verdict against rows whose right answer is "
                         "known. Seconds, and the only way to iterate on "
                         "audit.py itself -- see `verdicts`")
    ap.add_argument("--sample", type=int, metavar="N",
                    help="a deterministic random N rows. For seeing whether a "
                         "number moved before paying for the exact one")
    ap.add_argument("--calls", action="append", metavar="SYMBOL",
                    help="only rows whose source or whose todo=/dropped= "
                         "marker names this verb; repeatable. For adding a "
                         "verb -- see `_calls` for when it is not enough")
    ap.add_argument("--record-party", action="store_true",
                    help="re-record fixtures/board_party.json from the dealer")
    ap.add_argument("--record-casters", action="store_true",
                    help="re-record fixtures/casters.json, the dealer's"
                         " output per (class, level) -- see #1192")
    ap.add_argument("--body-runs", action="store_true",
                    help="which of the named rows audit non-silent with "
                         "their body never run -- a green the row did not "
                         "earn. Takes a ref list; ~0.95s a row (#1637)")
    ap.add_argument("--jobs", type=int, default=0,
                    help="worker processes; 0 picks one per core, 1 stays serial")
    args = ap.parse_args()

    if args.record_party:
        return _record_party()

    if args.record_casters:
        return _record_casters()

    if args.body_runs:
        if not args.refs:
            print("--body-runs takes a ref list: the whole corpus is over"
                  " six hours at ~0.95s a row, and the question it asks is"
                  " about a change to this file rather than about a commit")
            return 2
        return _body_runs(list(args.refs))

    # **A ref list and a way of choosing refs are different arguments, and
    # nothing should be able to be read as both.** `wanted` below is
    # `args.refs or (...)`, so a positional silently wins and the flag is
    # discarded -- and every line explaining what a flag selected is guarded
    # by `not args.refs`, so the run says nothing about having ignored it.
    #
    # `--since` is the one that bit, and it bit the way a reader would
    # naturally use it: the header line prints the watermark sha, so
    # pasting it back -- `--since 5154dbdb5` -- reads as "since that
    # commit", and instead the sha went into the ref list, resolved to
    # nothing, and the run audited **zero rows** under a header announcing
    # the sweep it was measuring from. `--since` takes no argument by
    # design; the help says so and the help is not where anybody looks.
    #
    # All four selectors, not just that one, because they come through the
    # same `or` and lose the same way. `--class`, `--level` and
    # `--monsters` are **filters** -- applied inside the loop over `wanted`
    # -- so they compose with a ref list correctly and are left alone.
    #
    # `check.py` already does the right thing by hand: when the impact map
    # narrows, it builds the command as
    # `tuple(a for a in c.argv if a != "--changed") + tuple(mapped)`,
    # dropping the flag rather than letting the refs shadow it. #881, #544.
    _selectors = [
        name for name, on in (("--changed", args.changed),
                              ("--since", args.since),
                              ("--sample", args.sample is not None),
                              ("--calls", bool(args.calls)))
        if on
    ]
    if args.refs and _selectors:
        ap.error(
            f"{' and '.join(_selectors)} chooses the rows, and so does a ref "
            f"list -- {len(args.refs)} given: {' '.join(args.refs[:4])}"
            + (" ..." if len(args.refs) > 4 else "")
            + ". The refs would silently win and the flag be discarded. Drop"
              " one.\n  (--since takes no argument: it reads the watermark."
              " A sha passed to it is read as a ref.)"
        )

    if args.verdicts:
        wrong = verdicts()
        # **A named baseline, not a bare allowance**, which is what lets this
        # go into `check.py` at all. The same shape as `cards.KNOWN`,
        # `leaks.DEFERRED` and `localise.KNOWN_LABEL_DRIFT`: a new complaint
        # is red, and a *healed* one is red too, so the list can only be
        # tightened. `scripts/CLAUDE.md` forbids the version of this that
        # just raises a number until it passes.
        seen = {
            ref for ref in VERDICT_KNOWN
            if any(line.startswith(ref) for line in wrong)
        }
        fresh = [
            line for line in wrong
            if not any(line.startswith(r) for r in VERDICT_KNOWN)
        ]
        healed = sorted(set(VERDICT_KNOWN) - seen)
        for line in fresh:
            print(f"  FAIL  {line}")
        for line in wrong:
            if line not in fresh:
                print(f"  known {line}")
        for ref in healed:
            print(f"  FAIL  {ref} verdicts correctly now -- take it out of "
                  f"VERDICT_KNOWN; the list may only shrink")
        total = len(VERDICT_ROWS) + len(VERDICT_SILENT)
        print(f"\n{total - len(wrong)} of {total} pinned rows verdict correctly"
              + (f", {len(wrong) - len(fresh)} known" if wrong != fresh else ""))
        return 1 if (fresh or healed) else 0

    mark = _mark()
    # **The sha the sweep READ, taken now, not the one it finishes on.** A
    # full sweep is forty minutes and `git rev-parse HEAD` at the end names
    # whatever was committed in the meantime -- so the 2026-10-16 nightly
    # started at `9d79a18` and stamped `a60c4b6`, a commit made while it
    # ran. A sweep certifies the tree it read; stamping the finishing sha
    # claims a tree it never looked at, which is the same class of lie as a
    # narrow run writing a whole-tree baseline.
    #
    # It also matters for what the watermark is *for*: `_behind` counts
    # commits since that sha to decide whether a sweep is owed, so naming a
    # later commit undercounts the debt. #627.
    import subprocess as _sub

    _began = _sub.run(["git", "rev-parse", "HEAD"], cwd=ROOT,
                      capture_output=True, text=True)
    STARTED_AT = _began.stdout.strip() if _began.returncode == 0 else ""
    # **And whether the tree is that sha.** The comment above is careful
    # about *which* commit to name and said nothing about whether the files
    # match one, so a sweep over uncommitted work rewrote the whole-tree
    # baseline and labelled it with a commit it had not read.
    #
    # Measured: a sweep run at 19:53 on 2026-10-18 with #719 uncommitted
    # stamped `b0ed304db` and added six rows to `silent_refs`. At that sha
    # `i2127p1` fires and emits `EffectExpired, Moved`; it is silent only
    # with #719 applied. The fixture described a commit that did not exist.
    #
    # `nightly.sh` already refuses a dirty tree and says why -- "a sweep
    # over uncommitted edits certifies no commit" (#469) -- and this is that
    # rule where the other caller can reach it. The run still happens and
    # every narrow verdict it prints is still worth reading; it is the
    # fixture *write* that is a claim about a commit, and that is the only
    # thing withheld. No `--force`: numbers from a dirty sweep can be read
    # off the run, and what must not happen is their becoming the baseline.
    # #723.
    _dirty = _sub.run(["git", "status", "--porcelain"], cwd=ROOT,
                      capture_output=True, text=True)
    DIRTY = [
        ln for ln in _dirty.stdout.splitlines()
        if ln.strip() and not ln.endswith(WATERMARK.name)
    ]
    full = not (args.refs or args.calls or args.changed or args.since
                or args.sample or args.cls or args.level or args.monsters)
    # **Said on every run, the way `scorecard.py` says its baseline age.** #291's
    # point, and #298 asks for it here: a sweep nobody has run for 200 commits is
    # a coverage figure, and until it is printed it is not one.
    if mark.get("sha"):
        behind = _behind(mark["sha"])
        print(f"# last full sweep: {mark['sha'][:9]}"
              + (f", {behind} commit(s) ago" if behind >= 0 else "")
              + f" -- {mark.get('silent', '?')} silent of "
                f"{mark.get('fired', '?')} firing\n")
    elif not args.verdicts:
        print("# no full sweep on record. A bare `audit.py` writes one.\n")

    wanted = args.refs or (
        _narrowed(args.calls, args.changed) if args.calls
        else _changed() if args.changed
        else _since(mark["sha"]) if args.since and mark.get("sha")
        else _corpus()
    )
    if args.since and not mark.get("sha"):
        print("# --since has no watermark to work from; auditing everything.\n")
    elif args.since and not args.refs:
        print(f"# {len(wanted)} row(s) in files touched since the last full "
              f"sweep, plus anything uncommitted.\n")
    if args.sample and not args.refs:
        import random

        # Seeded, so two runs compare. A moving sample cannot show a number
        # moving.
        wanted = sorted(random.Random(0xA0D17).sample(wanted, min(args.sample, len(wanted))))
        print(f"# a {len(wanted)}-row sample of {len(_corpus())}. For a "
              f"direction, not a number.\n")
    if args.calls and not args.refs:
        print(f"# {len(wanted)} row(s) name {', '.join(args.calls)} -- in their "
              f"source or in a marker. --all is {len(_corpus())}.\n"
              f"# Blind to a row that changes without naming it, so this is "
              f"evidence the verb works, not that nothing else broke.\n")
    if args.changed and not args.refs:
        print(f"# {len(wanted)} row(s) in changed files. "
              f"--all is {len(_corpus())} and takes about "
              f"{len(_corpus()) * 0.05:.0f}s across ten cores.\n"
              f"# Adding a verb? `--calls <symbol>` is seconds.\n")
    chosen: list[str] = []
    inert: list[str] = []
    partial: list[tuple[str, tuple[str, ...], str]] = []
    retired: list[tuple[str, tuple[str, ...], str]] = []
    #: Rows finished with their clause in another row's body (#553). Its own
    #: bucket for the same reason `retired` is one: counted with the `todo`
    #: rows it would read as waiting for something, and counted among the
    #: firing rows it would claim to have done something here, which it did
    #: not -- it was not fired.
    implemented: list[tuple[str, tuple[str, ...], str]] = []
    #: Rows the selection actually reached, for the `# scope:` line below.
    reached = 0
    for ref in wanted:
        p = get(ref)
        if p is None:
            print(f"  {ref}: not declared")
            continue
        if args.cls and p.cls.lower() not in {c.lower() for c in args.cls}:
            continue
        if args.level is not None and p.level != args.level:
            continue
        if args.monsters and not ref.startswith("m"):
            continue
        # **Counted here and nowhere else.** See the `# scope:` line below for
        # what this answers. Summing the four buckets instead was wrong by the
        # number of `dropped=` rows, because a dropped row lands in `partial`
        # *and* falls through to `chosen` -- deliberately, so that it fires --
        # and a 40-row sample duly reported a scope of 44.
        reached += 1
        if p.obsolete:
            # **Retired by a rules change, not unfinished.** `usable` refuses it
            # for a different reason than `todo` does, and firing it would only
            # prove the refusal works. Its own bucket: counted with the `todo`
            # rows it would read as waiting for something, and counted done it
            # would read as playing.
            retired.append((ref, (p.obsolete,), "GONE"))
            continue
        if p.declined:
            # **Deliberately not built.** The same bucket as `obsolete=` and
            # for the same two reasons: counted with the `todo` rows it would
            # read as waiting for something, and counted done it would read
            # as playing. Neither is true of a row nobody intends to write.
            retired.append((ref, (p.declined,), "GONE"))
            continue
        if p.defect or (dropped := entry_defect(ref)):
            # **The source is missing what the row needs, so no symbol
            # finishes it.** Counted with `todo=` it would report ready the
            # moment some unrelated verb landed; counted done it would read as
            # playing. Its own bucket, like `obsolete=` above. #360.
            #
            # **`entry_defect` as well as its own `defect=`, and this was
            # the fourth reader to need it.** Camille's rule of 2026-10-15
            # drops the whole compendium entry when any part of it is
            # defective (#600), so a *sibling* of a defective row is refused
            # in play while carrying no marker of its own. `usable`, both
            # chargen draws and `loader.defective` were widened and this was
            # not, so the first wide sweep after it reported **7 rows newly
            # SILENT** -- m1469a1, m2346a2, m2515a3, m6341a0, m6570a0,
            # m936a4, m936a5, every one a sibling of one of the ten dropped
            # stat blocks. They are not silent; they are refused, which is
            # the whole point of the rule.
            partial.append((ref, (p.defect or dropped,), "DEFECT"))
            continue
        if p.implemented_in:
            # **Finished, with its clause in another row's body.** Firing it
            # here lays nothing and would report SILENT -- and it is not
            # silent, it is written somewhere else: the convention is that a
            # feat naming one power has its clause in that power, gated on
            # `c.feat()` (#550).
            #
            # Its own bucket rather than `KNOWN_SILENT`, which was the only
            # alternative and the wrong one twice over: 54 hand-written
            # excuses is the growth #545 argues against, and none of them
            # would be a *board* limitation, so the list would stop reading
            # as "what the board cannot pose".
            #
            # Not fired at all. The clause is exercised where it lives --
            # firing the implementing row with the feat held is what proves
            # it, and that is a `drivers.py` rule rather than this sweep.
            # `lint.py` is what checks the pointer still resolves. #553.
            #
            # **This branch sits before `dropped=`, and that ordering is
            # load-bearing.** A row may carry both: some clauses written
            # into other rows, one symbol still owed. A plain `dropped=`
            # row *is* fired, deliberately, because the part that works has
            # to be checked -- but a row that also points elsewhere has no
            # part left here to fire, so firing it would lay nothing and
            # report SILENT.
            #
            # The cost of the ordering, said out loud because the numbers
            # will not add up otherwise: such a row shows as ELSEWHERE and
            # **not** as DROP, so this sweep's dropped count runs below
            # `blocked.py`'s. `blocked.py` reads `Power.unfinished`, which
            # still carries the symbol, and it is the queue -- so the owed
            # work is counted in the one place that counts work.
            implemented.append((ref, tuple(p.implemented_in), "ELSEWHERE"))
            continue
        if p.todo:
            # Declared unfinished. `usable` refuses it, so firing it here
            # would only prove the refusal works -- and reporting it SILENT
            # would drown the real ones. Not fired, and **never counted
            # OK**: a marker that could pass the audit is a marker that
            # lets a class look finished by declaring that it is not.
            partial.append((ref, p.todo, "TODO"))
            continue
        if p.dropped:
            # A row that works with one clause missing. Unlike `todo` it
            # **is** fired, because the part that works has to be checked
            # like anything else -- and because it is in `chosen`, a dropped
            # row that fires **is counted in the headline**. That is correct:
            # the headline claims "fires and does something" and a dropped row
            # does both.
            #
            # This comment used to say it was "reported beside the `todo` rows
            # rather than counted done", which was false in the second half --
            # and `dropped=` is the marker a monster wave reaches for most, so
            # the figure is printed separately below rather than left to be
            # read as finished.
            #
            # **A `declined_clause=` row still shows as DROP here**, and the
            # divergence is deliberate for the same reason the `ELSEWHERE`
            # branch above states: this instrument reports what the markers
            # say and `blocked.py` is the queue. The clause really is
            # missing, so DROP is true; nobody is coming back for it, so it
            # is not owed, and `Power.unfinished` -- which `blocked.py` and
            # `todo.py` read -- subtracts it. Said out loud because the two
            # counts will not add up otherwise, which is the one way this
            # goes wrong silently. `rt:r2-t3`, #1242.
            partial.append((ref, p.dropped, "DROP"))
        if p.out_of_combat:
            # Declared inert. A cantrip that lights a torch is not a silent
            # power, it is a power with nothing to say in a fight.
            #
            # **And the claim is checked now rather than taken.** #633:
            # `out_of_combat=True` was "a claim the audit can never
            # contradict" -- the row was skipped, so 814 of them were
            # unexamined and one that grew a firing body stayed quietly in
            # this bucket. One board each, because the
            # question is whether the claim can be *refused*.
            #
            # Worth it because the claim goes stale in bulk: 29 rows were
            # found by hand in one session, 24 of them declaring that the
            # light model did not exist after it landed. A gate finds the
            # next 29 without anybody grepping docstrings.
            inert.append(ref)
            continue
        chosen.append(ref)

    refused = _decisions_are_honoured()
    # An excuse for a ref that no longer exists is the quietest failure in
    # this file: the row it was written for comes back into the SILENT
    # list under its new name and the argument for it is still sitting
    # here, read by nobody. One rename wave produced one of these --
    # `cf:wizard-implement` became `cf:wizard-arcanist-f0` -- and the
    # excuse was three sentences long.
    stale = sorted(k for k in KNOWN_SILENT if k not in REGISTRY)
    refused += [f"KNOWN_SILENT names {k}, which is not a declared row" for k in stale]
    refused += [
        f"DID_SOMETHING names {k}, which is not an event class"
        for k in sorted(DID_SOMETHING - _event_names())
    ]
    refused += _dead_premises()
    for line in refused:
        print(f"  IGNORED {line}")

    # **The inert claim, checked rather than taken.** #633: `out_of_combat=
    # True` was a claim "the audit can never contradict", so 814 rows were
    # unexamined. One board each -- see `_attempts` for why falsifying is
    # affordable where auditing is not -- and a row that *does* something
    # is reported as AWAKE, which is the inert twin of `OUTGROWN`.
    #
    # Red, for `OUTGROWN`'s reason: a claim that has stopped being true is
    # a loosening already in place. 29 such rows were found by hand in one
    # session, 24 of them declaring the light model absent after it landed.
    # **`ItemConsumed` does not wake a row, and that is a correction to this
    # check's definition rather than a waiver.** `out_of_combat=True` claims
    # the row has nothing to say *in a fight*; the object leaving the pack is
    # the **price** of using it, which is why the event is in
    # `DID_SOMETHING` at all -- so a row whose whole effect is out of combat
    # pays that price and still does nothing in the fight.
    #
    # Found by `#1233`, which made three rows AWAKE at once and none of them
    # wrongly marked. All three cards read, and all three are measured in
    # minutes: ashes that erase a campfire's tracks after five, a draught
    # that lets you speak with fey beasts for five, and a solution that
    # purifies 935 gallons after one. `i3306p1`, `i3512p1`, `i899p1`, each
    # emitting `ItemConsumed` and nothing else.
    #
    # Narrow on purpose: a row that heals, damages, moves anybody or applies
    # a condition still trips this, so the check is not loosened for any
    # other event. **Only** an event set that is `ItemConsumed` alone is
    # excused -- a row emitting it *and* a heal is still awake, which is the
    # case the subtraction below would have let through.
    # Here, where the row count is known: a wide `--changed` looks like a
    # narrow one until now. #1874.
    if len(chosen) + len(inert) > HEAVY_ROWS:
        import sys

        import heavy

        heavy.take("cpu", "audit.py " + " ".join(sys.argv[1:]))
    awake = [
        r for r in _run_all(inert, args.jobs)
        if not r.error
        and (r.events & DID_SOMETHING) - {"ItemConsumed"}
    ]

    broken, silent, never, known_quiet, outgrown = [], [], [], [], []
    blows: list[int] = []
    idle: set[str] = set()
    answered: set[str] = set()
    for r in _run_all(chosen, args.jobs):
        blows.append(r.struck)
        if r.idle:
            idle.add(r.ref)
        elif r.answered:
            answered.add(r.ref)
        if r.error:
            broken.append(r)
        elif r.fired == 0:
            never.append(r)
        elif r.silent and r.ref not in KNOWN_SILENT:
            silent.append(r)
        elif r.silent:
            known_quiet.append(r)
        else:
            # **An excuse that has stopped being true is a loosening already
            # in place.** `stale` above catches an entry naming a row that no
            # longer exists; nothing caught the commoner case -- the board
            # grew the thing the entry said it lacked, the row began working,
            # and the argument for it sat here unread, ready to swallow the
            # row again the day it broke.
            #
            # **Thirteen of the fifty-two entries were in that state** the
            # first time this ran, `p6990` among them: it argued that nothing
            # on the board swears an oath, and by then `_use_class_features`
            # was being called from `board()` and the oath was sworn on all
            # five seeds.
            #
            # The same shape as `todo.py` failing when a symbol it waits for
            # arrives. A row that works needs no argument for why it does not.
            # **A `SOMETIMES` ref firing is not an outgrown excuse.**
            # That is the whole of the third state: the row fires on the
            # hands that pose it, which the entry already says, so
            # neither verdict is a regression. `#1624`.
            if r.ref in KNOWN_SILENT and r.ref not in SOMETIMES:
                outgrown.append(r)
            if args.verbose:
                print(f"  ok      {r.ref:<10} {', '.join(sorted(r.events & DID_SOMETHING))}")

    for r in broken:
        print(f"\n  RAISED  {r.ref}")
        print("      " + r.error.strip().replace("\n", "\n      ")[-900:])
    # **The 223 are a measurement, and this used to treat them as a failure.**
    # The watermark recorded `silent: 223` and the verdict compared the count
    # against zero, so the instrument failed for finding exactly what it had
    # written down -- and `check.py` reported `FAIL audit` on every run whose
    # scope reached any of them, which since an `engine/` change widens to the
    # whole tree is most runs. A check that cannot pass stops being read.
    #
    # So the baseline is **per ref**, not a count, and that is strictly stricter
    # than the count ever was rather than looser. A count cannot tell a narrow
    # run anything: `--changed` over 600 rows finding 4 silent says nothing
    # about 223. Worse, a sweep where ten rows healed and ten different rows
    # broke reads as 223 and passes under any count-based gate. Per ref:
    #
    # * a silent row **in** the list is carried -- named, not a failure;
    # * a silent row **not in** it is a regression -- red, with the ref;
    # * a listed row that does something now is `leaks.DEFERRED`'s case -- the
    #   work landed, so say so and tighten the list. Also red, because a stale
    #   entry is a loosening already in place.
    #
    # Only refs actually audited this run are judged, or a narrow run would
    # report every absent baseline row as healed.
    def listed(key: str) -> set[str]:
        """One per-ref list out of the baseline, as a set of refs.

        **Four sites wrote `set(mark.get(key) or ())` and `ty` flagged
        every one**: `or ()` makes the fallback a `tuple[()]`, which it
        reads as `Iterable[Never]` against `set.__init__`. The call is
        correct -- `set(())` is an empty set -- so this is the checker's
        narrowing rather than a fault, and the honest fix is to say the
        type once instead of suppressing it four times.
        """
        return set(mark.get(key) or [])

    base = listed("silent_refs")
    graded = bool(base)
    fresh = [r for r in silent if r.ref not in base] if graded else list(silent)
    carried = [r for r in silent if r.ref in base] if graded else []
    looked = set(chosen)
    quiet_now = {r.ref for r in silent} | {r.ref for r in known_quiet}
    quiet_now |= {r.ref for r in never} | {r.ref for r in broken}
    # **A row refused in play has not healed; it has stopped being asked.**
    # `todo=`, or a sibling of a defective row -- which drops the whole
    # compendium entry -- is never offered, so it is absent from `silent`
    # for a reason that says nothing about the clause. Without this it
    # counted as `healed`, which is red, and the stated argument for that
    # redness is "a stale entry is a loosening already in place". It is not:
    # the entry describes a row nobody audits, and deleting it would lose
    # the record the moment the defect is repaired.
    #
    # `m1091a4` was the case. Its sibling `m1091a1` was marked defective, that
    # took the whole `m1091` block out, and the sweep of 2026-10-16 reported
    # the row as doing something now. The block is back since #612.
    healed = sorted((base & looked) - quiet_now) if graded else []

    # **The same per-ref question, asked of `never_refs`, which had no
    # report in either direction.** The file has stored the list since
    # `#1008` and only the *count* was ever compared, so a sweep could
    # not tell four rows becoming unusable from four others becoming
    # usable. Both directions bit within hours of each other: a
    # typed-keyword fix moved 25 rows out of `never` and printed no
    # headline, and a board pose took `f1425b`, `f1491`, `f2150` and
    # `f3236` from firing to UNUSED under a summary reading
    # `0 raise, 2 newly silent`. #1414.
    base_never = listed("never_refs")
    graded_never = bool(base_never)
    # **Every bucket that means "did nothing", not just `never`.** A row
    # moving `silent` -> `never` has not regressed in the sense this
    # section is about -- both buckets are the row doing nothing -- and
    # three diagnostic agents independently found that for a *triggered*
    # row the two are nearly one bucket, because a failed provocation
    # falls back to a plain action with no event. So moves between them
    # are common and are not faults; only a row that was **firing** and
    # now cannot be used at all is news.
    #
    # `refused_refs` is in here for `healed`'s reason one bucket over: a
    # row refused in play is not audited, so its absence from `never`
    # says nothing about the clause.
    was_quiet = (base | base_never
                 | listed("known_quiet_refs")
                 | listed("refused_refs"))
    never_now = {r.ref for r in never}
    refused_now = {ref for ref, _w, how in partial if how in ("TODO", "DEFECT")}
    broke_never = sorted(never_now - was_quiet) if graded_never else []
    moved_never = sorted((never_now - base_never) & was_quiet) if graded_never else []
    # Rows that were `never` and are not any more. A row now **raising**
    # is not usable again -- that is already red on its own line -- and a
    # row now refused in play has stopped being asked rather than healed.
    left_never = ((base_never & looked) - never_now - refused_now
                  - {r.ref for r in broken}) if graded_never else set()
    # `never -> silent` is progress and reads as a regression today: it
    # is the `f753` case in #1414, reported as "newly silent" for a row
    # that had got better. Named here instead, and taken out of `fresh`
    # below so the verdict stops calling it one.
    thawed = sorted(left_never & ({r.ref for r in silent}
                                  | {r.ref for r in known_quiet}))
    usable_now = sorted(left_never - set(thawed))
    if graded_never:
        fresh = [r for r in fresh if r.ref not in base_never]

    # **Held by ref like the silent rows**: a new one is red, and so is a listed one that
    # answers now. One that wasn't struck this time, or fell silent, is neither. #2648.
    base_idle = listed("idle_refs")
    graded_idle = "idle_refs" in mark
    fresh_idle = sorted(idle - base_idle) if graded_idle else []
    woke_idle = sorted(base_idle & answered) if graded_idle else []

    for r in fresh:
        # **"offered", not "fired", and the body-run count beside it.**
        # `fired` counts attempts that reached the use, so "fired 21 times
        # and did nothing" read as "ran 21 times and declined" -- and for
        # `f3482` the body ran **zero** times, which is a different
        # finding and a different fix. #1647.
        #
        # **And `/{TRIES}` is gone, because it was never a ratio.**
        # `fired` accumulates across every pose, so the line printed
        # `fired 48/8` -- forty-eight out of eight -- on five of the five
        # rows it was first read on. The denominator was `TRIES`, which
        # bounds the attempts within **one** pose and six poses run.
        ran = (f"body ran {r.runs}" if r.runs
               else "its body never ran -- it did not decline, it was "
                    "never reached")
        print(f"  SILENT  {r.ref:<10} offered {r.fired} time(s), {ran}")
    for r in carried:
        # **The body-run count on the carried line too**, which is where
        # most silent rows live -- 392 at the last sweep against 92 fresh.
        # A reader deciding whether a carried silence is a board
        # limitation or a broken row asks exactly this, and the line said
        # only that the silence was not new. #1647.
        print(f"  carried {r.ref:<10} offered {r.fired} time(s), "
              f"{'body ran ' + str(r.runs) if r.runs else 'body never ran'}"
              f" -- silent at the last full sweep too")
    for r in never:
        print(f"  UNUSED  {r.ref:<10} could not be used on the test board at all")
    for r in known_quiet:
        print(f"  quiet   {r.ref:<10} {KNOWN_SILENT[r.ref]}")
    for r in outgrown:
        print(f"  OUTGROWN {r.ref:<9} does something now -- delete its KNOWN_SILENT entry")
        print(f"      the entry still argues: {KNOWN_SILENT[r.ref]}")
    for r in awake:
        print(f"  AWAKE   {r.ref:<10} declared `out_of_combat=True` and does"
              f" something: {', '.join(sorted(r.events & DID_SOMETHING))}")
        print("      the claim is that it has nothing to say in a fight."
              " Either the body or the marker is wrong -- #633")
    # One line each, where `inert` gets a single summary line. Being
    # deliberately inert is a finished state; being unfinished is a debt,
    # and the length of the list is the pressure. A count would hide a
    # hundred of them behind a number nobody reads twice.
    # **`TODO` and `DROP` are not the same state and must not print the
    # same.** A `todo` row is refused in play; a `dropped` row works and
    # is missing one clause. Shown identically, a row that plays looked
    # exactly like one that had been set aside.
    for ref, wants, how in partial:
        print(f"  {how}    {ref:<10} wants {', '.join(wants)}")

    # **An excused row does not do something.** `known_quiet` was left in
    # this total, so every entry in `KNOWN_SILENT` was counted in the same
    # breath as the rows that work -- 38 of them, inside a headline that says
    # "fire and do something". Excusing a row is an argument for why the
    # board cannot exercise it, which is the opposite of the claim. Counted
    # on its own line below instead.
    ok = len(chosen) - len(broken) - len(silent) - len(never) - len(known_quiet)
    # **An empty scope is a skip, not a pass.** `--changed` reads `git status`, so
    # on a clean tree it selects nothing and this printed "0 of 0 rows fire and do
    # something" -- which `check.py` rendered as `ok audit 0.4s`, indistinguishable
    # from a sweep that found nothing wrong. That is the one thing
    # `scripts/CLAUDE.md` says an instrument must never do: report a skip as a
    # skip rather than passing. The exit code is unchanged -- nothing was wrong,
    # because nothing was looked at -- but the line now says which.
    # **For the ledger rather than for a reader.** `check.py` records the scope
    # of every run so that `--history` can price a wide sweep against a narrow
    # one directly. It had to bucket by *duration* to answer that, which is a
    # proxy that breaks the moment the machine or the corpus changes -- and the
    # answer mattered: wide sweeps turned out to be 36% of everything the suite
    # has ever cost, at 12x the per-catch price of a narrow run.
    #
    # **Rows this run reached, which is neither `chosen` nor `wanted`.** Both
    # were tried and both are wrong:
    #
    # * `chosen` drops the `todo=`, obsolete and out-of-combat rows, so a full
    #   sweep is 21,270 of 23,009 and `check.py` duly filed it as *narrow* --
    #   the one thing this line exists to get right.
    # * `wanted` is the selection before `--class`, `--level` and `--monsters`
    #   narrow it inside the loop above, so `--class wizard --level 1` would
    #   report the whole registry and be filed as *wide*.
    #
    # So it is counted in the loop, once per row that got past those filters.
    #
    # **Before the SKIPPED return**, so a run that covered nothing records a
    # zero rather than nothing: absent has to keep meaning "did not report".
    #
    # Keyed by this exact prefix, which makes it a contract: move it and the
    # recorded field goes absent rather than wrong, and `--history` says how
    # many runs are missing it instead of quietly averaging over them.
    print(f"\n# scope: {reached} of {len(_corpus())} declared rows")
    # **A run that reached every row has looked at every row**, whatever flag got
    # it there -- and it used not to be allowed to say so. `full` was false
    # whenever `--changed` was passed, including when `_changed` had widened the
    # selection back to the whole tree, so the watermark was never written;
    # `_database_moved` therefore stayed true and **every run after a rebuild
    # paid the full sweep and settled nothing.** 17 wide sweeps in 25 `check.py`
    # runs on one day, 4.3 hours, for a debt only a bare `audit.py` could clear.
    #
    # **Decided here, on `reached`, and not up beside the flag test.** The first
    # attempt asked `len(wanted) == len(REGISTRY)` before the loop, and
    # `--class`/`--level`/`--monsters` narrow *inside* the loop -- so
    # `--class wizard --level 1` passed that test and wrote a watermark claiming
    # 71 rows as a whole-tree sweep, **wiping a 205-ref baseline**. That is
    # exactly the lie the guard below exists to prevent, so the test has to use
    # the same number the line above reports and for the same reason.
    if reached == len(_corpus()):
        full = True
    if not chosen:
        # **Unless the inert rows were the scope.** A selection that is
        # entirely `out_of_combat` rows -- which is how #633's census is
        # taken -- checked something, and an AWAKE row in it must still
        # fail. The skip message was returning 0 over the top of four of
        # them. #633.
        if inert:
            print(f"\n  {len(inert)} inert rows checked and no live row in scope")
        else:
            print("\n  SKIPPED -- no row was in scope, so nothing was checked")
            print("  (`--changed` reads `git status`; on a clean tree use `--since` "
                  "for everything touched since the last full sweep)")
            # **A skip is not a pass, and returning 0 for one made the suite
            # claim otherwise.** `check.py` marked `ok` on any zero exit, so
            # a clean tree -- which is the *normal* state for "commit, then
            # verify" -- printed `ok audit 1.2s` and a headline of "N
            # instruments clean" while the row-firing instrument had looked
            # at nothing. That is `scripts/CLAUDE.md`'s first rule, broken
            # for the most expensive instrument in the suite.
            #
            # The decision belongs here rather than in `check.py` parsing
            # output: this is the only code that knows the scope was empty.
            # A third code, so neither existing caller changes meaning --
            # 0 is still "checked something and it was fine" and 1 is still
            # "something is wrong". #466.
            if not awake:
                return NOTHING_IN_SCOPE
        return 1 if awake else 0
    print(f"\n  {ok} of {len(chosen)} rows fire and do something")
    if any(blows):
        print(f"  {sum(map(bool, blows))} row(s) that wait for a blow had their owner struck, "
              f"{sum(blows)} blows in all")
    if idle:
        print(f"  {len(idle)} of them ask whether their owner was the target, and did nothing"
              f" about it: {', '.join(sorted(idle)[:6])}" + (" ..." if len(idle) > 6 else "")
              + ("" if graded_idle else f" (no `idle_refs` in {WATERMARK.name} yet)"))
    if fresh_idle:
        print(f"  {len(fresh_idle)} NEWLY IDLE, their owner is struck and nothing comes of it: "
              + ", ".join(fresh_idle))
    if woke_idle:
        print(f"  {len(woke_idle)} answer a blow now -- remove from `idle_refs` in "
              f"{WATERMARK.name}: " + ", ".join(woke_idle))
    # **Fires and does something is not the same as finished.** A `dropped=`
    # row is fired and lands in this total, which is honest about what it did
    # and silent about the clause that is missing. Printed on its own line so
    # the headline cannot be read as a completion figure.
    playing = sum(1 for ref, _w, how in partial if how == "DROP")
    if playing:
        print(f"  {playing} of those play with a clause missing -- "
              f"counted here because they fire, not because they are done")
    if inert:
        # **"not fired" was the old wording and it is no longer true.** Every
        # one of these gets a board now; what is reported is that none of
        # them did anything, which is the claim. #633.
        print(f"  {len(inert)} declared out of combat, {len(inert) - len(awake)}"
              f" of them silent on a board as claimed: {', '.join(inert[:6])}"
              + (" ..." if len(inert) > 6 else ""))
    if partial:
        # **Not all of them were skipped.** A `todo` row is refused in play
        # so it is never fired; a `dropped` row works and is fired like any
        # other. Saying "not fired" of both read as though a working row
        # had been quietly set aside.
        # Not `refused`: that name already belongs to the negotiable-event
        # check below, and shadowing it handed an int to `len()` -- which
        # took out the one check in this file that catches the engine
        # announcing a thing and then doing it anyway.
        inert_rows = sum(1 for _, _, how in partial if how in ("TODO", "DEFECT"))
        print(
            f"  {len(partial)} unfinished -- {inert_rows} refused in play, "
            f"{len(partial) - inert_rows} playing with a clause missing"
        )
    if retired:
        print(f"  {len(retired)} retired by a rules change, not fired: "
              + ", ".join(ref for ref, _, _ in retired[:6])
              + (" ..." if len(retired) > 6 else ""))
    if implemented:
        # Named with their implementing row, because the pair is the point:
        # a reader of this line should be able to go and look at the clause.
        print(f"  {len(implemented)} written into another row, not fired: "
              + ", ".join(f"{ref}->{','.join(where)}"
                          for ref, where, _ in implemented[:6])
              + (" ..." if len(implemented) > 6 else ""))
    if broken or silent:
        if graded:
            # **Named, not counted.** Every other line in this summary names
            # its rows and this one did not -- and it is the one a reader has
            # to act on, because a newly-silent row is the only verdict that
            # means something you just did broke something.
            #
            # The count alone sends you to a diff against `silent_refs`, and
            # that baseline is *routinely* stale: the watermark is withheld on
            # a dirty tree (#723), and a content commit that moves a marker
            # re-rolls the whole chargen draw through
            # `choices.carries_a_marker`. Measured cost: in #885 the stale
            # baseline said three rows were newly silent, the unchanged
            # instrument said one of them was mine, and two design iterations
            # went into fixing rows that were already silent before I
            # started. #892.
            fresh_refs = sorted(r.ref for r in fresh)
            named = (" (" + ", ".join(fresh_refs[:8])
                     + (" ..." if len(fresh_refs) > 8 else "") + ")"
                     if fresh_refs else "")
            print(f"  {len(broken)} raise, {len(fresh)} newly silent{named}"
                  f", {len(carried)} silent at the last full sweep too")
        else:
            print(f"  {len(broken)} raise, {len(silent)} silent")
    if healed:
        print(f"  {len(healed)} row(s) do something now -- remove from "
              f"`silent_refs` in {WATERMARK.name}: " + ", ".join(healed[:8])
              + (" ..." if len(healed) > 8 else ""))
    if not graded and silent:
        print(f"  (no per-ref baseline in {WATERMARK.name}, so every silent row "
              f"counts as new. A bare `audit.py` writes one.)")
    if never:
        print(f"  {len(never)} never usable here -- often a Requirement the board cannot meet")
        if args.never:
            _why_never(never)
    # **Symmetry with the three lines above, which is the whole of #1414.**
    # Red for the regression, green for the repair, and a third word for a
    # bucket move so that the common case stops wearing the other two's
    # clothes.
    if broke_never:
        print(f"  {len(broke_never)} row(s) can no longer be used at all -- "
              f"add to `never_refs` in {WATERMARK.name}: "
              + ", ".join(broke_never[:8])
              + (" ..." if len(broke_never) > 8 else ""))
    if usable_now:
        print(f"  {len(usable_now)} row(s) are usable now -- remove from "
              f"`never_refs` in {WATERMARK.name}: " + ", ".join(usable_now[:8])
              + (" ..." if len(usable_now) > 8 else ""))
    if thawed:
        print(f"  {len(thawed)} row(s) moved never -> silent, which is"
              f" progress and not a regression: " + ", ".join(thawed[:8])
              + (" ..." if len(thawed) > 8 else ""))
    if moved_never:
        print(f"  {len(moved_never)} row(s) moved silent -> never, which is"
              f" one quiet bucket for another: " + ", ".join(moved_never[:8])
              + (" ..." if len(moved_never) > 8 else ""))
    if not graded_never and never:
        print(f"  (no `never_refs` in {WATERMARK.name}, so a row becoming"
              f" unusable cannot be seen. A full sweep writes one.)")
    if refused:
        print(f"  {len(refused)} negotiable event(s) ignored a refusal")
    if known_quiet:
        print(f"  {len(known_quiet)} silent for a recorded reason, not counted above")
    # **Said out loud, not swallowed.** A row whose source could not be
    # tokenised is a row this run could not fully look at, and it used to
    # escape as a sweep-wide failure instead. Reported so a reader can tell
    # "I did not look" from "I looked and it was fine" -- the rule the
    # browser summary's `(of N asked)` exists for.
    if UNREADABLE:
        print(f"  {len(UNREADABLE)} row(s) whose source could not be read, so"
              f" the text searches above skipped them:")
        for ref, why in sorted(UNREADABLE.items())[:10]:
            print(f"      {ref}: {why}")
        print("  A stable tree reads clean; this is the mid-sweep edit "
              "hazard in `_changed`'s note.")
    if outgrown:
        print(f"  {len(outgrown)} excuse(s) outlived the thing they excused")

    # **The third state's own two gates, so it cannot become a bare
    # allowance.** `#1624`. An entry claims the row fires on some hands
    # and is silent on others; that claim is admissible only with a
    # driver proving the row where a draw cannot move it, which is
    # `scripts/CLAUDE.md`'s own condition for excusing one at all.
    #
    # Both are checked on every run rather than only a full one: they are
    # questions about the lists, which cost nothing and are wrong
    # whatever the scope.
    sometimes_broken: list[str] = []
    for ref, (rule, _why) in sorted(SOMETIMES.items()):
        if ref not in KNOWN_SILENT:
            sometimes_broken.append(
                f"{ref}: in SOMETIMES with no KNOWN_SILENT entry, so the"
                f" silent half of its claim is unexcused and reds")
        if ref not in REGISTRY:
            sometimes_broken.append(
                f"{ref}: in SOMETIMES and not declared, so the entry"
                f" excuses nothing")
        try:
            import drivers as _drivers

            if rule not in _drivers.DRIVERS:
                sometimes_broken.append(
                    f"{ref}: names `drivers.{rule}`, which does not"
                    f" exist -- the proof the entry rests on is gone")
        except ImportError:  # pragma: no cover -- drivers is a sibling
            pass
    if sometimes_broken:
        print(f"\n  {len(sometimes_broken)} SOMETIMES entr"
              f"{'y' if len(sometimes_broken) == 1 else 'ies'} is broken:")
        for line in sometimes_broken:
            print(f"      {line}")
        print("  An entry says a row fires on some hands and not others."
              " It is admissible only with a driver that proves the row"
              " where a draw cannot move it -- #1624.")
    elif SOMETIMES:
        print(f"  {len(SOMETIMES)} row(s) fire on some hands and not"
              f" others, each proved by a named driver rule -- neither"
              f" verdict is a regression for them (#1624)")
    # **A full sweep leaves its watermark.** Only a full one: a narrowed run
    # has not looked at the rest of the tree and recording it as though it had
    # is how a coverage number becomes a lie. Written whatever the verdict,
    # because the question it answers is "when did anybody last look", not
    # "did it pass".
    if full:
        import json

        _head, STARTED_AT = STARTED_AT, ("" if DIRTY else STARTED_AT)
        if STARTED_AT:
            # **The five buckets have to add up to the ref count, and the
            # file used to record four of them.** `refs 21627, fired 20106,
            # silent 260, never 1083` left **178** rows in a bucket the file
            # did not name, and the previous watermark left 180 -- so two
            # rows had changed bucket between sweeps and nothing said a
            # word. The missing one is `known_quiet`: a row silent for a
            # recorded reason, which is reported on screen and was never
            # stored.
            #
            # Not an arithmetic coincidence that it closes. `ok` is *defined*
            # at the top of this block as `len(chosen)` less the other four,
            # so the identity below is the definition read back -- which is
            # exactly why it is worth asserting. What it catches is somebody
            # changing what `ok` means, or adding a sixth bucket and not
            # telling the file.
            #
            # **If this fires, the buckets are wrong and not the assert.**
            # Raising a number to make it close would turn the one piece of
            # arithmetic that can see a silent migration into a formality.
            # #596.
            counted = (ok + len(broken) + len(silent) + len(never)
                       + len(known_quiet))
            if counted != len(chosen):
                raise AssertionError(
                    f"the watermark does not reconcile: fired {ok} + raises "
                    f"{len(broken)} + silent {len(silent)} + never "
                    f"{len(never)} + quiet {len(known_quiet)} = {counted}, "
                    f"but {len(chosen)} rows were audited. A bucket is "
                    f"missing from this sum or `ok` no longer means what it "
                    f"did -- fix the buckets, never this sum. #596"
                )
            WATERMARK.write_text(json.dumps({
                "sha": STARTED_AT,
                "refs": len(chosen),
                "fired": ok,
                "silent": len(silent),
                "never": len(never),
                # **By ref as well, which is what this bucket never had.**
                # A clean sweep moved `never` 848 -> 849 with `fired` and
                # `silent` both flat, and the file could not say which row
                # had become unposable: the count is one integer and the
                # two neighbouring buckets are per-ref lists. Answering it
                # at all took a **second** full sweep with `--never`, about
                # 20 minutes, to print the breakdown and dump the refs.
                #
                # Same shape and same argument as `silent_refs` and
                # `known_quiet_refs` below -- a count cannot see one row
                # arriving while another leaves, because the total does not
                # move. Written by a full sweep only, like the rest. #1008.
                "never_refs": sorted(r.ref for r in never),
                # **The bucket the file never named.** Stored as a count and
                # by ref, the same shape as `silent_refs` below and for the
                # same reason its note gives: a count cannot see one row
                # moving from `known_quiet` to `silent` while another moves
                # back, because both totals are unchanged. That is the
                # failure `silent_refs` exists to prevent, one bucket over.
                "known_quiet": len(known_quiet),
                "known_quiet_refs": sorted(r.ref for r in known_quiet),
                # Raises, which fail the run -- so this is 0 on every sweep
                # that wrote a watermark anybody trusted. Recorded anyway,
                # because the sum above cannot be checked by a reader
                # without it.
                "raises": len(broken),
                # **The refs, not just the count.** See the note beside `base`
                # above: a count cannot tell a narrow run whether its silent
                # rows are the known ones, and cannot see ten healing while
                # ten break. Written by a full sweep only, like the rest.
                "silent_refs": sorted(r.ref for r in silent),
                # **Why a ref leaves `silent_refs` matters, and the list
                # alone cannot say.** A row refused in play -- `todo=`, or a
                # sibling of a defective one, which drops the whole
                # compendium entry -- is never offered, so it is not audited
                # for silence and simply vanishes from the list above.
                #
                # `nightly.sh` diffs the two lists and called that "DO
                # SOMETHING now". On 2026-10-16 it said exactly that about
                # `m1091a4`, which did nothing of the kind: its sibling
                # `m1091a1` was marked defective, that took the whole
                # `m1091` block out, and the row stopped being
                # offered. An improvement and a withdrawal read identically
                # and only one of them is news.
                # Rows whose owner was struck and which did nothing about it. #2648.
                "idle_refs": sorted(idle),
                "refused_refs": sorted(
                    ref for ref, _w, how in partial if how in ("TODO", "DEFECT")
                ),
            }, indent=2) + "\n")
            print(f"\n  watermark written at {STARTED_AT[:9]}"
                  f" -- the sha this sweep read")
        elif DIRTY:
            print(f"\n  watermark WITHHELD: {len(DIRTY)} file(s) differ from"
                  f" {_head[:9]}, so this sweep certifies no commit. #723")
            for ln in DIRTY[:6]:
                print(f"    {ln}")
            if len(DIRTY) > 6:
                print(f"    ... and {len(DIRTY) - 6} more")

    # `refused` fails the run. An engine that announces a thing and then
    # does it anyway is a worse fault than any single row being wrong, and
    # it is the one that has been silent four times.
    # `fresh` rather than `silent`: a carried row is the recorded baseline,
    # and `healed` fails because a stale entry is a loosening already in place.
    # `awake` fails for `outgrown`'s reason and #633's: a row that declares
    # it has nothing to say in a fight and then does something has excused
    # itself from the audit on a claim that is no longer true.
    # `broke_never` joins them: a row that was firing and can no longer be
    # used at all is a regression of the same kind as a newly silent one,
    # and the four rows in #1414 were invisible under a summary that read
    # exactly like a clean sweep. `usable_now` and `thawed` are the other
    # direction and are green, deliberately -- a repair should not redden
    # the run that proves it, and a full sweep rewrites `never_refs`
    # anyway, so neither can go stale the way a `KNOWN_SILENT` entry can.
    # **After the rows, because a function-local import is invisible until
    # it runs.** This asks whether `NARROW`'s `story/` exemption is still
    # true rather than whether any row is wrong, so it is printed beside the
    # verdict and reddens the run on its own -- a stale exemption is a
    # loosening already in place, which is the same argument `healed` makes.
    import sys as _sys

    stale = "\n".join(x for x in (_widens_still(), _story_untouched()) if x)
    if stale:
        print(f"\n{stale}", file=_sys.stderr)
    return 1 if (stale or sometimes_broken
                 or broken or fresh or healed or refused or outgrown or awake
                 or broke_never or fresh_idle or woke_idle) else 0


if __name__ == "__main__":
    raise SystemExit(main())
