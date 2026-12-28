"""Seeker, level 0: the class features.

Two of the three are the rows the two seeker bonds hand over, and the class
page says choose one bond. So each carries `requires=on_leg(...)` for the
leg whose secondary its own riders spend -- Dexterity for one bond and
Strength for the other, which eight rows from level 1 to 7 print outright.
Gating in the header is what "choose one of the following" means here:
`chargen.loadout` deals a seeker both rows and the gate is what keeps the
one it did not choose out of reach. `cf:seeker-f1` is the rest of the
printed clause.
"""

from __future__ import annotations

from combat_engine.content.features.builds import on_leg
from combat_engine.engine import (
    EACH_ENEMY,
    ENCOUNTER,
    FREE,
    MINOR,
    ONE_CREATURE,
    PERSONAL,
    REACTION,
    SELF,
    Cast,
    CloseBurst,
    Melee,
    Miss,
    Trigger,
    When,
    World,
    both,
    by_me,
    by_melee,
    by_ranged,
    power,
    targets_me,
)
from combat_engine.engine.basic import RANGED

from . import PRIMAL, PRIMAL_WEAPON, has_thrown

#: The two bonds, as the derived leg each one's riders spend.
_THROWN_BOND = on_leg("second-str")
_CAGE_BOND = on_leg("second-dex")


def thrown_bond(world: World, eid: int) -> bool:
    """The bond *and* the weapon its printed Requirement names."""
    return _THROWN_BOND(world, eid) and has_thrown(world, eid)


@power(
    "p11462",
    level=0,
    cls="seeker",
    usage=ENCOUNTER,
    action=REACTION,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=PRIMAL_WEAPON,
    requires=thrown_bond,
    requires_text="needs the bond that hands this over, and a light or heavy thrown weapon",
    thrown_by_hand=True,
    trigger="an enemy misses you with a melee attack",
    on=Trigger(
        Miss,
        both(targets_me, by_melee),
        "an enemy misses you with a melee attack",
    ),
)
def p11462(c: Cast) -> None:
    """No attack roll is printed: the damage simply happens to the enemy that
    missed."""
    c.damage(c.w(), c.str_mod)
    c.push(1)


@power(
    "p9500",
    level=0,
    cls="seeker",
    usage=ENCOUNTER,
    action=MINOR,
    reach=CloseBurst(1),
    target=EACH_ENEMY,
    keywords=PRIMAL,
    requires=_CAGE_BOND,
    requires_text="needs the bond that hands this over",
)
def p9500(c: Cast) -> None:
    c.push(1)
    c.slowed(until=When.EONT)


def _repeating(c: Cast) -> bool:
    """Is this use running inside another use of the same row?

    Which is what `p12792` does to this one: it hands the use back and
    spends it again while the swing that missed is still on the stack. The
    swing the repeat makes is then the very swing being answered, so the
    in-flight guard has to stand aside for it -- and only then. Asked of
    the stack rather than of the row that did it, so nothing here has to
    know which rows can cause a repeat.
    """
    from combat_engine.engine.dsl import running_below

    seen: object = c
    while True:
        below = running_below(seen)
        if below is None or below is seen:
            return False
        if below.ref == c.ref:
            return True
        seen = below


@power(
    "p9501",
    level=0,
    cls="seeker",
    usage=ENCOUNTER,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    keywords=PRIMAL,
    trigger="you miss a creature with a ranged attack",
    on=Trigger(Miss, both(by_me, by_ranged), "you miss with a ranged attack"),
)
def p9501(c: Cast) -> None:
    """The shot is fired from the caster, and the reason is narrower than
    the old note said. `c.attack` and `c.strike` both take `from_=` --
    `ranger`'s beast rows use it -- but **`c.basic` does not**, and a
    basic attack is what this card grants. So the gap is one keyword on
    one verb rather than anything missing from the surface. #1341.

    Longhand through `c.attack(from_=)` is not the answer either: that
    rolls a declared attack line, and "a ranged basic attack" is
    whichever row the creature's basic actually is -- which is the whole
    reason `c.basic` exists.

    So:
    "using that creature's space as the origin square" is dropped and only
    the range it measures -- 5 squares from the creature missed -- is kept.
    Regaining the power on an action point is not modelled.

    The swing goes through `c.grant_attack` rather than `c.basic` for the
    one thing `c.basic` cannot pass: whether the guard against a row
    reaching itself applies. It does, every time but the repeat above.
    """
    missed = getattr(c.trigger, "target", None)
    if missed is None:
        return
    # **`f1817` widens this ring and the clause lives here**, which is #550:
    # a feat naming one power writes into that power rather than carrying a
    # rider nothing reads. The five was a literal and the feat sat marked
    # `todo` because "nothing rewrites the distance one named row measures"
    # -- true, and the wrong thing to want. The row that measures it can
    # just ask.
    ring = 10 if c.feat("f1817") else 5
    # **`f != missed` is load-bearing and was absent.** `c.within` centres
    # the circle on `of=` and *includes whoever is standing there*, so the
    # creature just missed was the first candidate every time -- the row
    # re-attacked it and the ring it measures never mattered. A card that
    # bothers to describe a radius around the creature you missed does not
    # mean "shoot that one again".
    #
    # Found by driving `f1817`: widening the ring from 5 to 10 changed
    # nothing observable, because the answer was never coming from the ring.
    # `side="other"` excludes the centre but cannot also say "enemy", so the
    # filter is here.
    foes = [
        f for f in c.within(ring, of=missed, side="enemy")
        if f != missed and c.can_see(f)
    ]
    foe = c.whom(foes, "who to shoot instead", to="swing",
                 ways=dict.fromkeys(foes, (RANGED,)))
    if foe is not None:
        c.grant_attack(c.me, on=foe, ref=RANGED, reentrant=_repeating(c))
