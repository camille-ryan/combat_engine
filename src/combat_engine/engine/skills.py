"""Skill checks.

A check is d20 + the ability modifier + half level + **5 if trained** +
whatever modifiers are standing.

**That +5 is new, and this file used to say it could not be had.** The old
note read: *"There is no training model: `game.db` carries no skill list
per class, so nothing here decides who is trained and the +5 is not
applied by default ... a `Skills` component seeding it from the chassis is
the one thing this file is short of."* Both halves are now built --
`class_skill` in `game.db` carries 205 rows across all 25 classes, and
`components.Skills` is the set `chargen` fills from it. #565.

Training is **not** a `Mods` entry, and the distinction is load-bearing: it
is a property of the creature rather than an effect laid on it, so it must
not be ended, suspended, stacked with itself or scoped by a `when=`. It
also has to add to a card's own bonus rather than replace it --
`c.bonus("skill:stealth", 5)` and being trained in stealth are different
facts, and one key for both would have made the second quietly win.

The modifier key is `skill:<name>`, and a blanket `skill` modifier applies
to every check, which is what an armour penalty or a racial bonus to all of
them would be.

Passive checks are 10 + the same modifier, and that is the whole of the
rule: a row that has to beat somebody's notice without an opposed roll --
going unseen after a move -- asks `passive` rather than inventing a DC.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from .components import Mods, Skills, Stats
from .events import CheckDeclared, SkillCheck
from .types import Ability

if TYPE_CHECKING:
    from .ecs import World


#: What being trained in a skill is worth. The 4e number, and the only
#: reason it is a constant rather than a literal is that two places ask
#: -- the sum here, and `drivers.py` asserting it.
TRAINING = 5

#: Which ability each skill keys off. The one piece of rules data here, and
#: it is the same table for every class.
SKILLS: dict[str, Ability] = {
    "acrobatics": Ability.DEX,
    "arcana": Ability.INT,
    "athletics": Ability.STR,
    "bluff": Ability.CHA,
    "diplomacy": Ability.CHA,
    "dungeoneering": Ability.WIS,
    "endurance": Ability.CON,
    "heal": Ability.WIS,
    "history": Ability.INT,
    "insight": Ability.WIS,
    "intimidate": Ability.CHA,
    "nature": Ability.WIS,
    "perception": Ability.WIS,
    "religion": Ability.INT,
    "stealth": Ability.DEX,
    "streetwise": Ability.CHA,
    "thievery": Ability.DEX,
}


@dataclass
class CheckResult:
    """What one check came to.

    `__bool__` is whether it beat the DC, so `if c.check("history", 25):`
    reads as the card does -- the same arrangement `AttackResult` makes for
    `c.strike()`. `total` is there because one printed row halves the
    result rather than comparing it to anything.
    """

    skill: str
    natural: int = 0
    bonus: int = 0
    total: int = 0
    dc: int = 0
    success: bool = False

    def __bool__(self) -> bool:
        return self.success

    def __int__(self) -> int:
        return self.total


def modifier(
    world: World,
    eid: int,
    skill: str,
    target: int | None = None,
    natural: int | None = None,
    purpose: str = "",
) -> int:
    """The fixed part of a creature's check: ability, half level, modifiers.

    `target` is who the check is *about*, and it goes into the context so
    a modifier can be gated on it: "allies gain a +5 bonus to Heal checks
    to administer first aid **to you**" is a bonus on the ally's roll that
    only applies when the patient is the wearer. Without the key such a
    gate is silently false, which is this component's named failure mode.

    `natural` is **the die face, when this is a real check resolving** --
    `check()` and `ability_check()` pass it from inside their resolve
    callbacks and every other caller leaves it None. It is the other half
    of `CheckDeclared`: a row that called odd or even before the roll lays
    its bonus then and gates it on the face here, which is the only
    arrangement where the call is made in ignorance and the payment is
    made on the result. `f2804` is the row. #693.

    A standalone read -- `drivers.py` measuring what a check would come to,
    the page showing a skill list -- passes nothing, so a parity gate is
    **silently false** there rather than silently true. That is the right
    way round: the bonus is a contingency on a die that has not been
    thrown.
    """
    # **"Can make Acrobatics, Athletics, Endurance, or Stealth checks
    # using your modifier (not including any temporary bonuses or
    # penalties) in place of its own."** The untouched part of the
    # lender's check -- half level, ability, training -- stands in for
    # the borrower's, and the borrower's own `Mods` still apply below.
    # That is the same shape as `query.defence`'s loan and for the same
    # reason: a *difference* between the two creatures is right only
    # until either is modified.
    #
    # `f3777` laid exactly such a difference and said so in its own
    # docstring, with the caveat that it is correct at the moment the
    # trait arms. This replaces it.
    from .query import lends as _lends

    whose = _lends(world, eid, f"skill:{skill.lower()}")
    stats = world.get(whose if whose is not None else eid, Stats)
    ability = SKILLS.get(skill.lower())
    out = 0
    if stats is not None:
        out += stats.half_level
        if ability is not None:
            out += stats.mod(ability)
    # **The +5 this file said it was missing.** Read off `Skills.trained`,
    # which `chargen` fills from `class_skill` -- the table that did not
    # exist when the module docstring above was written.
    #
    # Not a `Mods` entry. Training is a property of the creature and not an
    # effect laid on it, so it must not be ended, suspended, stacked with
    # itself, or scoped by a `when=` -- and a `skill:<name>` modifier is all
    # four of those things. It also has to be distinguishable from a card's
    # own +5: `c.bonus("skill:stealth", 5)` and being trained in stealth are
    # different facts that add, and bucketing both under one key would make
    # the second silently replace the first.
    # Training follows the lent modifier, because it is part of the
    # number being lent rather than a temporary bonus on it.
    trained = world.get(whose if whose is not None else eid, Skills)
    if trained is not None and skill.lower() in trained.trained:
        out += TRAINING

    # **A condition's own penalty to this skill.** `#1440`. BLINDED's
    # third printed bullet and DEAFENED's second are both *"you take a -10
    # penalty to Perception checks"* (PHB p278), and `conditions.Rules`
    # had no field that touched a skill -- so a blinded creature rolled
    # Perception at its full modifier with three of BLINDED's four clauses
    # honoured.
    #
    # Read off the **creature being asked about**, not the lender: a
    # borrowed modifier lends *"half level, ability, training"* and a
    # condition on the borrower is the borrower's own, the same way its
    # `Mods` are. `f3777`'s loan is the precedent one block up.
    #
    # Summed rather than taking the worst, because two conditions each
    # printing a penalty are two penalties -- this is not the
    # non-stacking rule, which is about *modifiers* of a named kind.
    from .conditions import rules_for as _rules_for
    from .query import active as _active_conditions

    for live in _active_conditions(world, eid):
        out += _rules_for(world, eid, live).skills.get(skill.lower(), 0)

    mods = world.get(eid, Mods)
    if mods is not None:
        ctx: dict[str, object] = {
            "actor": eid, "skill": skill.lower(), "target": target,
            # **What the check is FOR, which `SkillCheck.purpose` carried and
            # no modifier could read.** The attribute was set and announced,
            # so a row *watching* a resolved check could gate on it --
            # `f946` does -- and a **standing bonus** could not, because this
            # context is what `Mods.total` is handed and `purpose` was not in
            # it.
            #
            # That is the gap one layer below two markers. `i2746x1`'s is
            # *"+2 to Athletics made to swim"* and `p13783`'s augment 1 is
            # *"+5 to Perception checks made to find hidden creatures"*, and
            # the second's note says it outright: *"a skill check carries no
            # such purpose to gate on -- the bonus would apply to every
            # Perception check"*. Both are the printed narrowing, and laying
            # the bonus unconditionally is a row stronger than its card.
            #
            # `""` for every caller that does not say, which is all but one
            # (`movement.walk` passes `"swim"`), so a predicate asking for a
            # purpose is False on an ordinary check rather than absent from
            # the context. #1111.
            "purpose": purpose,
        }
        if natural is not None:
            ctx["natural"] = natural
        out += mods.total(f"skill:{skill.lower()}", ctx) + mods.total("skill", ctx)
    # **The LENDER's armour, when a loan is standing.** `f3777` prints
    # *"the mount can make Acrobatics, Athletics, Endurance, or Stealth
    # checks using your modifier (**not including any temporary bonuses
    # or penalties**)"*, and an armour or shield check penalty is not
    # temporary -- it is a property of what is worn and held. So the
    # number lent is the rider's number, penalty and all.
    #
    # Read off the lender for exactly the reason training is: it is part
    # of the number being lent rather than a modifier laid on top. The
    # borrower's own armour does not also apply, because the loan is a
    # substitution and not an addition -- which is the same choice the
    # three terms above make.
    #
    # Found by `drivers.mount_uses_riders_numbers` going red when the
    # dealer started giving the rider a **heavy shield**: the mount read
    # 2 above the rider on acrobatics, athletics and stealth and level
    # on endurance, which is `SHIELD_CHECK["heavy"]` exactly and is the
    # one penalty that skips endurance. Latent until then -- the rule was
    # green while the rider wore scale (penalty 0) and no shield. #1644.
    return out + _armour_penalty(
        world, whose if whose is not None else eid, skill)


def ability_check(
    world: World, eid: int, ability: Ability, dc: int = 0, *, bonus: int = 0,
    purpose: str = "",
) -> CheckResult:
    """A raw ability check: d20 + ability modifier + half level.

    **Not a skill check**, and fourteen rows said so before this existed --
    `i1385x1`'s note was "a raw ability check is not a skill check and
    nothing rolls one". The cards keep the two apart deliberately, and one
    of them prints "ability check or skill check" as two things, so folding
    this into `check()` with an invented skill name would have made every
    rider that watches for a *skill* fire on it.

    So it announces the same `SkillCheck` event -- a row answering "you
    would make a check" has to be able to hear this one -- but under the key
    `ability:<name>`, which no skill key can collide with. `my_check
    ("stealth")` does not match it; a rider wanting any check can look at
    the prefix.

    The ability modifier is added in the resolve callback rather than before
    the emit, for the reason `check()` gives: the interrupt window runs
    first, so "when you would make the check" can still lay a bonus, and
    `skills.modifier` cannot be reused because its `SKILLS` lookup has no
    entry for a bare ability and would silently contribute half level only.

    **`purpose` is the printed circumstance**, as it is on `check()` -- and
    this function is where `#1111`'s gate had no way in. `modifier` has
    carried `"purpose"` in its context since then, so a *skill* bonus could
    be narrowed to "Athletics made to swim"; an **ability** check builds its
    own context eight lines below and had no such key, so `i1700x1`'s *"+5
    item bonus to Strength checks made to break objects"* was a gate that
    could never be satisfied -- the uniformly-dead kind, which looks exactly
    like a working one. #1391.
    """
    fixed = 0
    stats = world.get(eid, Stats)
    if stats is not None:
        fixed = stats.half_level + stats.mod(ability)
    key = f"ability:{ability.value}"
    # Announced here too, under the same `ability:<name>` key: a row that
    # wants "any check you are about to make" must hear this one, and
    # `f2804`'s own predicate is what narrows to a skill. #693.
    declared = world.bus.emit(
        CheckDeclared(actor=eid, skill=key, dc=dc, purpose=purpose))
    # Read back, for `check()`'s reason. Here it can change the *kind* of
    # check: a row standing History in for an Intelligence check turns the
    # raw ability roll into a skill roll, and `finish` below branches on
    # that rather than adding an ability modifier to a skill.
    key = declared.skill
    natural = world.rng.d20().total
    announced = SkillCheck(
        actor=eid,
        skill=key,
        dc=dc,
        natural=natural,
        bonus=bonus,
        total=natural + bonus,
        success=False,
        purpose=purpose,
    )

    def finish(ev: SkillCheck) -> None:
        if not ev.skill.startswith("ability:"):
            # **A skill was stood in for the ability check**, so this is a
            # skill check now and `fixed` is the wrong base -- it is this
            # ability's modifier, and the substitute skill has its own
            # (plus any training). `c.substitute_check` is the only route
            # here. Half level is inside `modifier`, so it is not lost.
            ev.bonus += modifier(world, eid, ev.skill, None, ev.natural,
                                 ev.purpose)
            ev.total = ev.natural + ev.bonus
            ev.success = ev.dc <= 0 or ev.total >= ev.dc
            return
        extra = 0
        mods = world.get(eid, Mods)
        if mods is not None:
            ctx = {"actor": eid, "skill": ev.skill,
                   "ability": ability.value, "natural": ev.natural,
                   # The key `modifier` has had since `#1111` and this
                   # branch did not, so an ability-check bonus could not be
                   # narrowed to what the check was for. Empty rather than
                   # absent, so a gate reads False instead of raising.
                   "purpose": ev.purpose}
            # Both keys are read here, which is what keeps them off
            # `lint.py`'s unread-modifier list: the narrow one for "+2 to
            # Strength checks" and the wide one for "+1 to ability checks".
            extra = mods.total(ev.skill, ctx) + mods.total("ability_check", ctx)
        ev.bonus += fixed + extra
        ev.total = ev.natural + ev.bonus
        ev.success = ev.dc <= 0 or ev.total >= ev.dc

    rolled = world.bus.emit(announced, finish)
    return CheckResult(
        skill=rolled.skill,
        natural=rolled.natural,
        bonus=rolled.bonus,
        total=rolled.total,
        dc=rolled.dc,
        success=rolled.success and not rolled.cancelled,
    )


#: The four skills an armour check penalty applies to. The printed list, and
#: it is short because the penalty is about moving in the stuff rather than
#: about being encumbered generally -- a Diplomacy check is not harder in
#: plate.
ENCUMBERED = ("acrobatics", "athletics", "stealth", "thievery")


def _armour_penalty(world: World, eid: int, skill: str) -> int:
    """What the armour and shield cost this check. Zero for most of them.

    **Nothing applied this.** `armour.check_penalty` has been in the database
    since #452 built the table and no reader outside `etl/` ever asked for
    it, so hide, chainmail, plate and a heavy shield were all free: a
    plate-wearing character rolled Stealth at the same number as one in
    cloth.

    Armour and shield **both** count and they add, which is the printed rule
    -- plate and a heavy shield is -2 and -2.

    Monsters are skipped. A stat block prints its skills as finished totals
    with whatever its gear costs already inside them, so subtracting again
    would charge it twice; `Gear.armour` is `"cloth"` for every creature
    `loader.spawn` makes anyway, which is the same answer by accident and
    not one to rely on. #452.
    """
    from .components import Defenses, Gear

    if skill.lower() not in ENCUMBERED:
        return 0
    # `Defenses.scale` is the discriminator, not `Stats` -- that is where
    # `loader.spawn` records a creature as a monster.
    defences = world.get(eid, Defenses)
    if defences is not None and defences.scale == "monster":
        return 0
    gear = world.get(eid, Gear)
    if gear is None:
        return 0
    from combat_engine.armour import ARMOUR_CHECK, SHIELD_CHECK

    out = ARMOUR_CHECK.get(gear.armour, 0)
    if gear.shield:
        out += SHIELD_CHECK.get("heavy" if gear.shield == 2 else "light", 0)
    return out


def passive(world: World, eid: int, skill: str) -> int:
    """10 plus the modifier -- what somebody notices without rolling."""
    return 10 + modifier(world, eid, skill)


def check(
    world: World, eid: int, skill: str, dc: int = 0, *, bonus: int = 0,
    target: int | None = None, purpose: str = "",
) -> CheckResult:
    """Roll one skill check and announce it.

    The die is rolled first and the modifiers are totalled **inside the
    resolve callback**, which runs after the interrupt window. That is what
    lets "Trigger: you would make an Athletics check" answer by laying a
    bonus: a row firing in that window is heard before the number is
    settled. A listener may also add to `ev.bonus` directly.
    """
    skill = skill.lower()
    # **Before the die, which is the whole point of the event.** A row that
    # has to call odd or even cannot be offered the choice by `SkillCheck`:
    # that one carries `natural` already. #693.
    declared = world.bus.emit(
        CheckDeclared(actor=eid, skill=skill, dc=dc, target=target,
                      # **On the declaration and not only the roll**, which
                      # is what `c.substitute_check` needs: it answers
                      # `CheckDeclared`, so a card narrowing the swap to one
                      # circumstance -- `f2246`'s "in place of your Athletics
                      # checks to climb walls" -- has to read the purpose
                      # before the d20. #1391.
                      purpose=purpose))
    # **Read back, because a row is invited to change it.** `Bus`'s own
    # docstring requires this -- *"fields a listener is invited to change:
    # read them back off the event rather than from the local you passed
    # in"* -- and this emitter discarded the answer, so `CheckDeclared` was
    # announced and nothing a listener did to it meant anything. That is
    # what made "you would make an Acrobatics check; make a Streetwise
    # check in place of it" unsayable: three rows said so in their
    # docstrings (*"`CheckDeclared` is a plain `Event` with nothing to
    # answer"*) and were describing this line.
    #
    # Only `skill` is read back, deliberately. `dc` and `target` are the
    # caller's statement of what is being attempted and no card changes
    # them from this window; widening that is a separate question and the
    # ones that move a DC do it through `Mods`.
    skill = declared.skill.lower()
    natural = world.rng.d20().total
    # **"Roll twice and use either result", read at the one site a check's
    # d20 is rolled.** `Powers.rolls_twice` is written by
    # `Cast.roll_twice`; four class-feature rows print this and the tree
    # had no reader for it -- `c.reroll_ones` and `c.reroll_faces` are both
    # about damage dice.
    #
    # The better of the two, because a headless run has to pick and the
    # offer carries no cost. Announced through `natural` rather than as a
    # second event: `SkillCheck` below carries the number that counted, so
    # a reader asking what was rolled gets the answer that was used.
    from .components import Powers as _Powers
    #
    # **Two spellings, since `#1276`.** A plain `"stealth"` is every
    # Stealth check and `"acrobatics@escape"` is one made as part of the
    # escape action -- `cf:rogue-thief-f18` prints the second shape and
    # refused to approximate it with the first, which would have rolled
    # twice on every climb. `purpose` was already a parameter here and
    # already reaches `modifier`; `escape.attempt` passes it now.
    _known = world.get(eid, _Powers)
    _wanted = {skill, f"{skill}@{purpose}"} if purpose else {skill}
    if _known is not None and _wanted & _known.rolls_twice:
        natural = max(natural, world.rng.d20().total)
    announced = SkillCheck(
        actor=eid,
        skill=skill,
        dc=dc,
        natural=natural,
        bonus=bonus,
        total=natural + bonus,
        success=False,
        target=target,
    )
    # **What the check was *for*, as a plain attribute and not a field.**
    # `#735` is the general version of this and is a scope call; this is the
    # narrow half Camille ruled in -- the printed in-combat circumstances.
    # A card can say "a Bluff check to gain combat advantage", which is a
    # *named action* rather than a vague intent, and without this a row
    # keyed to it fires on any successful Bluff check against anybody.
    #
    # **A declared field since `#1391`, and the paragraph above used to
    # argue for an attribute.** The wire cost it feared is not there -- an
    # event repr omits a defaulted field, so every fixture line is
    # byte-identical -- and the attribute cost three readers a
    # `getattr(ev, "purpose", "")`, which is this component's named failure
    # mode. `events.CheckDeclared.purpose` carries the full note.
    announced.purpose = purpose

    def finish(ev: SkillCheck) -> None:
        ev.bonus += modifier(world, eid, ev.skill, ev.target, ev.natural,
                             ev.purpose)
        ev.total = ev.natural + ev.bonus
        ev.success = ev.dc <= 0 or ev.total >= ev.dc

    rolled = world.bus.emit(announced, finish)
    return CheckResult(
        skill=rolled.skill,
        natural=rolled.natural,
        bonus=rolled.bonus,
        total=rolled.total,
        dc=rolled.dc,
        success=rolled.success and not rolled.cancelled,
    )
