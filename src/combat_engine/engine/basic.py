"""The basic attacks, which every creature has whether or not it knows any powers.

These live in the engine rather than in `content/` because they are not rows
out of the compendium -- they are part of the action economy. An opportunity
attack *is* a melee basic attack unless a creature has a power that replaces
it, so without these the opportunity window opens and nothing can ever go in
it, which is a failure that shows up as silence rather than as an error.

A monster's basic attack is usually one of its own declared abilities. It
says so by setting `Powers.basic` to that ability's id, and then these are
never reached.
"""

from __future__ import annotations

from .cast import Cast
from .dsl import ONE_CREATURE, Attack, Melee, Pick, Ranged, power
from .types import Ability, ActionType, Defense, Keyword, Usage

MELEE = "mba"
RANGED = "rba"
#: A beast companion's own melee basic attack. Here for the same reason the
#: other two are: its page prints no id for the line, an opportunity attack
#: *is* a melee basic attack, and `mba` would roll the die in the beast's
#: nonexistent hands rather than the one on its block.
BEAST = "bmba"


@power(
    MELEE,
    usage=Usage.AT_WILL,
    action=ActionType.STANDARD,
    # **The weapon's reach, not one square.** A melee basic attack is made with
    # whatever is in hand, so a glaive swings it at two -- and `_threat` already
    # knew that, which is how the inconsistency showed: the wielder threatened an
    # opportunity attack at two and could not choose a basic attack at two on its
    # own turn. `BY_WEAPON` is derived from the compendium and this row has no
    # compendium id, so it says so itself. #294.
    reach=Melee(1, by_weapon=True),
    target=ONE_CREATURE,
    keywords=[Keyword.WEAPON, Keyword.MELEE],
    attack=Attack(Ability.STR, vs=Defense.AC),
)
def _melee_basic(c: Cast) -> None:
    # `c.attack_mod`, not `c.str_mod`: the two are the same until something
    # swaps the ability this row rolls, and a feat that does is explicit
    # that it moves "the attack roll **and** the damage roll". Naming
    # Strength here moved half of it and said nothing about the other half.
    if c.strike():
        c.damage(c.w(1), c.attack_mod)


@power(
    RANGED,
    usage=Usage.AT_WILL,
    action=ActionType.STANDARD,
    # The weapon's range, as `mba` takes its reach. 10 is for a creature with no gear.
    reach=Ranged(10, by_weapon=True),
    target=ONE_CREATURE,
    keywords=[Keyword.WEAPON, Keyword.RANGED],
    #: **Not plain Dexterity.** A bow or a *light* thrown weapon is
    #: Dexterity; a **heavy thrown** weapon is Strength. One row, and the
    #: weapon in hand decides -- so the ability cannot be fixed at import
    #: the way a class row's can. It rolled Dexterity for everything, which
    #: made every heavy-thrown basic attack roll the wrong ability and made
    #: `f2455` -- "Dexterity instead of Strength when you throw" -- grant
    #: something that was already true.
    attack=Attack(Pick.BY_WEAPON, vs=Defense.AC),
)
def _ranged_basic(c: Cast) -> None:
    # See `_melee_basic` for why the damage reads `c.attack_mod`: it has to
    # follow whichever ability the line above resolved to.
    #
    # **The damage goes through `c.instead_of` so another row can replace
    # it**, which is what "instead of normal damage, each target hit takes
    # ongoing 5 fire damage" needs: the clause being replaced belongs to
    # *this* row, and `c.pre_empt` requires the row being changed to read
    # the clause by name. Two heroic weapon blocks print that sentence and
    # neither could be written. #712.
    #
    # Inert for everybody else, and that is the contract rather than a
    # hope: `instead_of` opens `if not self.variant: return default()`, and
    # `variant` is settled by `dsl.use` from the chosen menu entry before
    # the body runs -- so with nothing registered this is one attribute read
    # and no decision. A mid-body prompt here would have cost every basic
    # attack in every fight a choice.
    #
    # **And the SWING itself is replaceable, which is the outer key.**
    # *"Trigger: you make a ranged basic attack using this weapon. Effect:
    # you make a ranged at-will attack using this weapon instead."* --
    # `i2730p1`, and the whole swing is what "instead" governs there, not
    # the damage it would have dealt. Only the damage was named, so a card
    # replacing the attack had nothing to register against.
    #
    # Additive, by `instead_of`'s own rule: the variant names ONE clause
    # and every other clause of the row stays printed, so a `"damage"`
    # registration is unaffected by a `"swing"` one existing. `"swing"` is
    # the name already in use for this -- `features/racial.py` reads
    # `c.instead_of("swing", ...)` -- rather than a new word. #1502.
    #
    # `_melee_basic` deliberately does NOT get this yet: no card asks for
    # it, and an unregistered key is a key nothing looks up rather than
    # free generality.
    def printed() -> None:
        if c.strike():
            c.instead_of("damage", lambda: c.damage(c.w(1), c.attack_mod))

    c.instead_of("swing", printed)


@power(
    BEAST,
    usage=Usage.AT_WILL,
    action=ActionType.STANDARD,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.MELEE],
    attack=Attack(Ability.STR, vs=Defense.AC),
)
def _beast_basic(c: Cast) -> None:
    """`1[B]` and the beast's own modifier, both read off its block.

    No `Keyword.WEAPON`: the beast has no hands and adding proficiency for
    a weapon it is not holding is two points of attack from nowhere. The
    attack ability in the header is Strength because that is what every
    row written against a beast already names; the *printed* total arrives
    as a standing modifier laid on at spawn, so the header's ability only
    decides which modifier is already counted.
    """
    if c.strike():
        c.damage(c.b(1), c.b_mod())
