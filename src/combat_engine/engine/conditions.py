"""What each condition actually does.

One table. Every rule that reads "a dazed creature ..." reads it from here,
so a condition's consequences are in one place rather than scattered across
the attack pipeline, the movement system and the action economy.

Relational conditions appear here too, for the half of their meaning that is
about the afflicted creature. The other half -- *by whom* -- lives in
`relations`, and the marked penalty is applied in `resolve` because it is the
only one that depends on who is being attacked.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any

from .types import DEFENCES, Condition, Defense


@dataclass(frozen=True)
class Rules:
    #: The creature grants combat advantage to everyone.
    grants_ca: bool = False
    #: ...unless this is set, and then only to a **melee** attacker.
    #:
    #: `#1201`. One member, `PRONE`, whose printed bullet reads *"you grant
    #: combat advantage to enemies making melee attacks against you"*.
    #: `BLINDED`, `DAZED`, `DOMINATED`, `DYING`, `HELPLESS`, `RESTRAINED`
    #: and `STUNNED` all print the sentence with no restriction, so this
    #: cannot be a reading of `grants_ca` and has to be its own axis.
    #:
    #: A second flag rather than a `grants_ca_when=` gate, which is the
    #: same call `ranged_defences` above makes about itself and for the
    #: same reason: one printed instance, so a closed list beats an
    #: extension point nobody else reaches.
    #:
    #: **It narrows and never grants.** A condition with this set and
    #: `grants_ca=False` grants nothing at all, which is what the field
    #: name says and what `query.grants_ca` relies on.
    melee_ca_only: bool = False
    #: Penalty to the creature's own attack rolls.
    attack: int = 0
    #: Change to a named skill's checks, by the skill's bare name.
    #:
    #: `#1440`. Two printed conditions charge a Perception check --
    #: BLINDED's third bullet and DEAFENED's second, both *"you take a -10
    #: penalty to Perception checks"* (PHB p278) -- and `Rules` had no
    #: field that touched a skill, so there was nowhere to write it and
    #: nothing in `skills.modifier` to read it. A blinded creature rolled
    #: Perception at its full modifier with three of BLINDED's four
    #: clauses honoured.
    #:
    #: **The bare name, which is the key `skills.py` is keyed on.** `#1399`
    #: is the issue about the other spelling: `SKILLS.get("skill:perception")`
    #: is `None`, so a prefixed key here would be read by nothing.
    #:
    #: **A field and not a verb.** Every other skill modifier already
    #: lands in `skills.modifier`'s sum, and a condition's penalty is a
    #: property of the condition rather than an effect somebody laid --
    #: the same argument this file's `attack` and `defences` make, and the
    #: same one `skills.modifier` makes for training not being a `Mods`
    #: entry.
    #:
    #: `default_factory`, so this leaves no class attribute for
    #: `blocked.py` to find -- the trap `Defences.immune` already carries,
    #: recorded on `#1440` before the work.
    skills: dict[str, int] = field(default_factory=dict)
    #: Flat change to the creature's defences, applied to every attack.
    #: One user -- `UNCONSCIOUS: {AC: -5}`.
    defences: dict[Defense, int] = field(default_factory=dict)
    #: Change to the creature's defences **against a ranged attack from a
    #: nonadjacent enemy**, and against nothing else.
    #:
    #: A second dict rather than a gate on `defences`, because there is
    #: exactly one printed instance of this shape and a general
    #: `defences_when=` would be a mechanism with one caller. The same call
    #: `_NEUTRAL` makes about itself: a closed list beats an extension
    #: point nobody else reaches.
    #:
    #: **Why prone cannot use `defences`.** `query.defence` sums that one
    #: for every active condition and never looks at the context, so a `+2`
    #: there would raise the prone creature's defences against melee and
    #: against adjacent ranged attacks too -- both of which the printed
    #: rule excludes. Camille, asked directly, 2026-11-09:
    #:
    #:   *"Being prone grants a +2 bonus to your defenses against ranged
    #:   attacks coming from non-adjacent enemies."*
    #:
    #: Read in `query.defence` off the attack context, which already
    #: carries `attacker`, `target` and `ranged`. #1198.
    ranged_defences: dict[Defense, int] = field(default_factory=dict)
    #: No actions at all.
    cannot_act: bool = False
    #: One action per turn instead of the full budget.
    one_action: bool = False
    #: No immediate or opportunity actions.
    no_reactions: bool = False
    #: **Off the board, not merely unable to act.** `#1329`: `REMOVED`
    #: carried `cannot_act` and `cannot_move` and nothing else, which is
    #: indistinguishable from stunned-and-immobilised -- a creature
    #: removed from play could be attacked, blocked the square it was
    #: standing in, and had line of effect traced to it.
    #:
    #: Read in two places and no more: `Effects` lifts the footprint off
    #: the grid while the condition stands and puts it back, and
    #: `query.targetable` answers False. `Position` is deliberately
    #: **kept**, which is what lets `c.reappear(at=)` read the vacated
    #: square back -- the same half-present state `terrain.put`'s
    #: `solid=False` branch already relies on, and its note is where the
    #: distinction is spelled out.
    #:
    #: `query.combatants` is deliberately NOT gated on this: a swallowed
    #: character is still in the fight and must not let the encounter
    #: end. That was the third of the issue's three questions and it is
    #: the one whose answer was already right.
    off_the_board: bool = False
    #: No standard actions. A shape you assume rather than a thing
    #: done to you -- it still moves, and it still acts otherwise.
    no_standard: bool = False
    cannot_move: bool = False
    #: Speed is capped at this many squares.
    speed_cap: int | None = None
    #: Half speed rather than a cap. Squeezing is the only thing that does
    #: this, and it is a fraction of whatever the speed happens to be.
    halve_speed: bool = False
    #: Damage the creature deals is halved.
    weakened: bool = False
    #: Treated as helpless: a coup de grace target.
    helpless: bool = False
    #: Cannot flank, and cannot draw line of sight.
    blind: bool = False
    #: Damage the creature *takes* is halved. Distinct from resistance: it
    #: applies to everything, and it is a property of the creature rather
    #: than of the damage type.
    insubstantial: bool = False
    #: Prone and may not stand up yet. Prone itself is the other half.
    no_stand: bool = False
    #: May still walk, but may not shift. Several powers bar the one without
    #: barring the other, and `cannot_move` is the wrong card for them --
    #: it stops walking too.
    no_shift: bool = False
    #: The crawl is **half** speed, which is a cost of being prone rather
    #: than a property of crawling -- so it is a field here and not a
    #: literal in `actions._movement`, where it used to be.
    #:
    #: `f3764` prints *"you can crawl at your normal speed"*, and its note
    #: worked out why none of the obvious doors fit: `c.bonus("speed")` is
    #: read by `query.speed` for every kind of movement at once, which is
    #: not the sentence, and `c.extend_every("crawl", n)` is read by
    #: `c.shift` and `c.teleport` and never by an action the menu builds,
    #: so it would be a modifier nothing consults.
    halve_crawl: bool = False


NOTHING = Rules()

RULES: dict[Condition, Rules] = {
    # The third printed bullet, which had nowhere to go until `#1440`:
    # *"you take a -10 penalty to Perception checks"*.
    # Its -5 to hit is for not seeing the target: `resolve.situational_attack`. #2644.
    Condition.BLINDED: Rules(grants_ca=True, blind=True,
                             skills={"perception": -10}),
    Condition.DAZED: Rules(grants_ca=True, one_action=True, no_reactions=True),
    # **Was a bare `Rules()`, so an entirely inert condition** -- 70
    # content sites apply it and neither printed clause was written.
    # `#1440` pays the Perception half; *"you can't hear anything"* is the
    # other and is not a modifier, so it stays unwritten and is named here
    # rather than looking paid.
    Condition.DEAFENED: Rules(skills={"perception": -10}),
    Condition.DOMINATED: Rules(grants_ca=True, one_action=True, no_reactions=True),
    Condition.DYING: Rules(cannot_act=True, cannot_move=True, grants_ca=True, helpless=True),
    Condition.GRABBED: Rules(cannot_move=True),
    Condition.HELPLESS: Rules(grants_ca=True, helpless=True),
    Condition.IMMOBILIZED: Rules(cannot_move=True),
    Condition.INSUBSTANTIAL: Rules(insubstantial=True),
    Condition.MARKED: Rules(),  # the -2 needs to know who is being attacked
    Condition.PETRIFIED: Rules(cannot_act=True, cannot_move=True, helpless=True),
    Condition.PINNED: Rules(no_stand=True),
    Condition.SHAPED: Rules(no_standard=True),
    # **`one_action` ALONE**, which is the whole point of the member: the two
    # conditions that carry it otherwise also grant combat advantage and bar
    # reactions. `drivers.one_action_alone` plants exactly that parity.
    Condition.ONE_ACTION: Rules(one_action=True),
    # `no_shift` because the printed line is "you can't move from your space,
    # although you can teleport, crawl, or be forced to move by a pull, a push
    # or a slide" -- and a shift is none of those. `actions._movement` already
    # withholds the option at the action layer, so a creature on its own turn
    # was never offered one; `c.shift()` reaches past that, and a row saying
    # "the target shifts" moved a prone creature one square, or three.
    #
    # Forced movement is untouched by this: a slide is not a shift, and
    # `movement.forced` does not go through `can_shift`.
    # **The defence bonus is the printed bullet this table was missing**,
    # and it is not small: without it every prone creature in every fight
    # was 2 easier to shoot from range than the page says. #1198.
    #
    # **And the grant is to a MELEE attacker only**, which is the other
    # half of the same printed bullet list and is `#1201`. It said the
    # half was not fixable here, because `query.grants_ca` is a
    # creature-level question and `_has_combat_advantage` did not know
    # whether the attack was melee or ranged. The second clause was
    # wrong: `resolve.attack` -- the one caller that decides a roll --
    # already has `power`, `hand` **and** `branch`, so the mode is one
    # `_reach_kind` call away and now travels as `mode=`.
    #
    # The three cases this makes correct together, which the issue is
    # right that nothing else does:
    #
    #   a melee attacker            gets the combat-advantage +2
    #   a nonadjacent ranged one    meets the +2 defences from #1198
    #   an ADJACENT ranged one      gets neither
    #
    # Only the middle one was right before.
    Condition.PRONE: Rules(
        grants_ca=True, melee_ca_only=True, attack=-2, no_shift=True,
        halve_crawl=True,
        ranged_defences={d: 2 for d in DEFENCES},
    ),
    Condition.REMOVED: Rules(cannot_act=True, cannot_move=True,
                             off_the_board=True),
    Condition.RESTRAINED: Rules(grants_ca=True, attack=-2, cannot_move=True),
    # "Cannot shift" on its own. Named for what it does rather than
    # after any one power, because three classes impose it.
    Condition.CANNOT_SHIFT: Rules(no_shift=True),
    Condition.SLOWED: Rules(speed_cap=2),
    # A big creature folding itself into a small space: half speed, -5 to
    # attack, and it grants combat advantage to everybody.
    Condition.SQUEEZING: Rules(grants_ca=True, attack=-5, halve_speed=True),
    Condition.STUNNED: Rules(grants_ca=True, cannot_act=True, no_reactions=True),
    # **A creature that has given up acts not at all, and is no easier to
    # hit.** `cannot_act` alone, deliberately: a stun grants combat
    # advantage and a daze costs an action, and neither is what surrender
    # is. Camille's call on the shape, 2026-11-19 -- see
    # `Condition.SURRENDERED`.
    Condition.SURRENDERED: Rules(cannot_act=True),
    Condition.SURPRISED: Rules(grants_ca=True, cannot_act=True, no_reactions=True),
    Condition.UNCONSCIOUS: Rules(
        grants_ca=True,
        cannot_act=True,
        cannot_move=True,
        helpless=True,
        defences={Defense.AC: -5},
    ),
    Condition.WEAKENED: Rules(weakened=True),
}


def rules(c: Condition) -> Rules:
    return RULES.get(c, NOTHING)


def rules_for(world: Any, eid: int, c: Condition) -> Rules:
    """This condition's rules **as they apply to this creature**.

    The table above is what the book prints. A dozen rows print a waiver on
    part of it -- "you take no penalty to attack rolls while squeezing", "you
    move at full speed" -- and a waiver is not the same as not having the
    condition: you are still squeezing, and still fit where only a squeezing
    creature fits. See `Conditions.waived`.

    Returns the shared table object untouched when nothing is waived, which
    is every creature almost always -- this is on the path of every speed
    and every attack. #508.
    """
    from combat_engine.engine.components import Conditions

    base = RULES.get(c, NOTHING)
    held = world.get(eid, Conditions)
    waived = held.waived.get(c) if held is not None else None
    if not waived:
        return base
    return replace(base, **{k: _NEUTRAL[k] for k in waived if k in _NEUTRAL})


#: What each waivable field becomes when a card switches it off. Only the
#: fields a printed waiver actually names: `cannot_act` and the rest are not
#: things a feat relaxes, and listing them would invite a row to try.
#:
#: **Public as `WAIVABLE`, which is the half a marker could not name.**
#: `f2604`'s note worked this out and is worth reading: the facility
#: existed, the *word* was the gap, and no marker could say so while this
#: was private -- `blocked._surface` indexes public names only, so the row
#: had to name either `c.waive(no_shift)` (read as a missing keyword on a
#: verb that takes positional strings, so it would have waited for ever)
#: or `conditions.Rules.no_shift` (which exists, so it reported ARRIVED on
#: a row nobody could write).
#:
#: `no_shift` is the fifth word, for `f2604`: *"you can shift while
#: prone"*. It is a printed one-sentence waiver of exactly that field and
#: nothing else, which is the counter-example the closed-list argument
#: above invited.
WAIVABLE: dict[str, Any] = {
    "attack": 0,
    "halve_speed": False,
    "grants_ca": False,
    "speed_cap": None,
    "no_shift": False,
    #: `f3764`'s word, and the sixth. The same shape as `no_shift` above --
    #: a printed one-sentence waiver of one field of `Condition.PRONE` --
    #: and the reason both are here rather than in a closed four-word list
    #: is that the cards kept turning out to name them.
    "halve_crawl": False,
}

#: The old private name, kept as an alias because `rules_for` and `c.waive`
#: both read it and neither should have to change to make the set public.
_NEUTRAL = WAIVABLE


#: Conditions that always arrive together. Dropping to 0 hit points gives all
#: three, and nothing else in the engine should be assembling that set.
DROPPED = (Condition.UNCONSCIOUS, Condition.PRONE, Condition.DYING)
