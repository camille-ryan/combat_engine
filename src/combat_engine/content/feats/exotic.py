"""The exotic weapon chains: a proficiency feat and three powers each.

Every one of these is printed the same way. One feat grants proficiency
with a weapon and a rider on hitting with it; three more each "swap a
power you know" for a named card. The swap is 4e's retraining and means
"you have this power instead", so the parent is a plain `c.grant_row`
and the card beside it is an ordinary attack row.

**None of them carry a marker, and every one of them will report
UNUSED.** That is correct and is worth stating plainly, because the two
look alike from the summary line. The rows are complete: the attack, the
damage, the condition and the Requirement are all written. What is
missing is the *weapon* -- `chargen` deals sixteen and none of them is a
bola, a net or a whip -- so the Requirement is false for every character
the engine can currently build.

That is a chassis gap rather than a row gap, so it is tracked once as an
issue rather than marked on twelve rows. A `todo=` here would be a lie in
the other direction: it would say the engine cannot express these, and it
plainly can.
"""

from __future__ import annotations

from combat_engine.engine import (
    AC,
    AT_WILL,
    DAILY,
    EACH_OTHER,
    ENCOUNTER,
    FORT,
    MINOR,
    NO_TARGET,
    ONE_CREATURE,
    PERSONAL,
    REF,
    SELF,
    STANDARD,
    Ability,
    ActionType,
    Attack,
    Cast,
    CloseBurst,
    Condition,
    Hit,
    Keyword,
    Melee,
    Ranged,
    Swap,
    Trigger,
    When,
    power,
)
from combat_engine.engine.components import Gear
from combat_engine.engine.query import holding, swung_by

WEAPON = [Keyword.WEAPON]


def _hit_with(what: str):  # noqa: ANN202
    """A hit landed with one named weapon, for a feat's own rider.

    With it, not while holding it: a net in the other hand is no part of a
    sword's hit.
    """

    def when(world, me: int, ev) -> bool:  # noqa: ANN001
        if ev.attacker != me:
            return False
        gear = world.get(me, Gear)
        used = (gear.off if gear is not None and ev.hand == "off"
                else swung_by(world, ev))
        return used is not None and used in holding(world, me, what)

    return when


_hit_with_a_net = _hit_with("net")
_hit_with_a_whip = _hit_with("whip")


def _wielding(what: str):  # noqa: ANN202
    """A printed Requirement naming one weapon, by **ref**.

    False for every character `chargen` can build today, because it deals
    no such weapon -- which is why every row using this reports UNUSED
    rather than silent.

    **The argument is a REF, and it was the printed name.** `holding`
    falls back to `w.slug`, and a slug *is* the name with its spaces
    hyphenated -- so the name worked and was a tier-2 leak behaving
    correctly, which is why neither leak gate saw it: one ordinary word
    or two is the tree-wide walk's blind spot, and `--cited` could not
    look because the file cited no weapon ref. Measured, the collision a
    name invites: the word behind `w3594` is the printed name of **185**
    refs and the one behind `w3611` of 151. `drivers.wielding_ref` is
    the gate. `#1412`, `#1632`.
    """

    def gate(world, eid: int) -> bool:  # noqa: ANN001
        return bool(holding(world, eid, what))

    return gate


def _swap(ref: str, card: str, trade: Swap | None = None):  # noqa: ANN202
    """"You can swap a power you know for X" -- you have X instead.

    `trade` is what goes back, and `chargen.power_swap` takes it. None is a gift.
    """

    @power(ref, level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
           reach=PERSONAL, target=SELF, swap=trade)
    def parent(c: Cast) -> None:
        c.grant_row(card, on=c.me, until=When.ENCOUNTER)

    parent.__name__ = ref
    parent.__doc__ = f"Hands over {card} in place of a power of that level."
    return parent


# -- the bola ---------------------------------------------------------------


@power("f959", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       proficiency=("w3661",))
def f959(c: Cast) -> None:
    """The trade is registered on the **weapon**, which is what #928 built.

    `c.pre_empt(weapon="w3661", ...)` keys the clause on the weapon in hand
    rather than on a named row, so it reaches every attack made with it
    without being written into any of them. Both halves ride inside the one
    registration -- the immobilise and the critical's knockdown are the same
    clause -- which is what the paragraph below says they have to be.

    **Both halves play now, and the last blocker was NOT the one this
    note named.** It said the missing half was a read at a central damage
    site, filed as `#954`. That landed -- `c.damage` carries the central
    read and its own comment says so -- and the row still did nothing,
    which is why `#954`'s closing comment asked for this look rather than
    assuming the clear.

    What was actually left was the **menu**. `c.pre_empt` registrations
    are elected as variants, by its own design: *"each registration
    becomes its own entry in the action menu, because a question put
    halfway through a body cannot be clicked on a card"*. And
    `actions._variants` counted only registrations whose key equalled the
    row's own ref -- so a `weapon=` one, keyed `"weapon:w3661"`, matched
    nothing and **no variant was ever offered for it**. The clause was
    stored, the central read would have found it, and nothing could elect
    it. It counts over `Cast._clause_keys` now, which is the helper that
    existed for exactly this agreement. #1530.

    Measured, on the ranged basic with the bola drawn:

        variant 0   25 damage, nothing else      the card as printed
        variant 1    0 damage, immobilized and prone

    Both halves, in one registration, which is what this note has always
    said they have to be -- the prone is the critical's and the die was
    loaded to 20.rker means. Un-marking it would make it drawable
    and inert on every weapon power, which is a fault rather than progress.

    What follows is why the trade cannot be split, which still holds.

    The weapon exists now and `chargen` deals it. What is left is the
    shape of the rider: the immobilise is bought by giving the damage up,
    and the critical's knockdown rides inside that same choice, so
    neither half can be laid without the trade.

    **Re-pointed to #928, off #780, because the premise differs.** #780 was
    *"a row cannot decline its own damage"*, and that is false -- two of its
    three rows are written and they decline it by simply not calling
    `c.damage`, which `c.strike()` never charged for. This row is the third
    and its gap is elsewhere: the clause applies to **any** weapon attack
    made with this weapon, so there is no ref to key on, while
    `c.pre_empt` is keyed `(ref, what)` for one named row. Writing it into
    each reachable power is no answer either -- the set is every weapon
    power in the tree.

    The symbol stays as it is: what is wanted really is a `pre_empt` that
    can be keyed on the weapon in hand rather than on a row."""
    def instead(using: Cast) -> None:
        using.condition(Condition.IMMOBILIZED, until=When.EONT)
        if using.crit:
            using.prone()

    c.pre_empt("", "damage", instead, weapon="w3661")


_swap("f960", "f960b", Swap(3, ENCOUNTER))


@power("f960b", level=1, cls="", usage=ENCOUNTER, action=STANDARD,
       reach=Ranged(10, by_weapon=True), target=ONE_CREATURE, keywords=WEAPON,
       attack=Attack(Ability.DEX, vs=REF),
       requires=_wielding("w3661"), requires_text="you must be wielding a bola")
def f960b(c: Cast) -> None:
    """The 11th and 21st steps are out of scope."""
    if c.strike().hit:
        c.damage(c.w(2), c.dex_mod)
        c.condition(Condition.IMMOBILIZED, until=When.EONT)
        if c.crit:
            c.prone()


_swap("f961", "f961b", Swap(6, utility=True))


@power("f961b", level=1, cls="", usage=ENCOUNTER, action=MINOR,
       reach=PERSONAL, target=SELF)
def f961b(c: Cast) -> None:
    """Regain the use of the other card in the chain."""
    c.restore_use("f960b")


_swap("f962", "f962b", Swap(9, DAILY))


@power("f962b", level=1, cls="", usage=DAILY, action=STANDARD,
       reach=Ranged(10, by_weapon=True), target=ONE_CREATURE, keywords=WEAPON,
       attack=Attack(Ability.DEX, vs=REF),
       requires=_wielding("w3661"), requires_text="you must be wielding a bola")
def f962b(c: Cast) -> None:
    """"Knocked prone and cannot stand" is prone plus the rooted-to-the-
    floor half, which is what `Condition.PINNED` says."""
    if c.strike().hit:
        c.damage(c.w(2), c.dex_mod + c.str_mod)
        c.prone()
        c.condition(Condition.PINNED, until=When.SAVE_ENDS)
    else:
        c.half_damage(c.w(2), c.dex_mod + c.str_mod)
        c.prone()
        c.condition(Condition.PINNED, until=When.EONT)


# -- the net ----------------------------------------------------------------


@power("f963", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you hit with a weapon attack using a net",
       on=Trigger(Hit, _hit_with_a_net, "you hit with a net"),
       proficiency=("w3660",))
def f963(c: Cast) -> None:
    """Both halves. `AT_WILL` because the card prints no limit, and an
    encounter budget on "when you hit" would spend the feat on the first
    blow of the fight."""
    c.condition(Condition.SLOWED, on=c.trigger.target, until=When.EONT)


_swap("f964", "f964b", Swap(3, ENCOUNTER))


@power("f964b", level=1, cls="", usage=ENCOUNTER, action=STANDARD,
       reach=CloseBurst(1), target=EACH_OTHER, keywords=WEAPON,
       attack=Attack(Ability.STR, vs=FORT),
       requires=_wielding("w3660"), requires_text="you must be wielding a net")
def f964b(c: Cast) -> None:
    if c.strike().hit:
        c.damage(c.w(1), c.str_mod)
        c.condition(Condition.SLOWED, until=When.EONT)
        c.penalty("attack", 2, until=When.EONT)


_swap("f965", "f965b", Swap(6, utility=True))


@power("f965b", level=1, cls="", usage=ENCOUNTER, action=MINOR,
       reach=PERSONAL, target=SELF, keywords=WEAPON,
       requires=_wielding("w3660"), requires_text="you must be wielding a net")
def f965b(c: Cast) -> None:
    c.bonus(AC, 2, on=c.me, until=When.EONT, kind="power")
    c.bonus(REF, 2, on=c.me, until=When.EONT, kind="power")


_swap("f966", "f966b", Swap(9, DAILY))


@power("f966b", level=1, cls="", usage=DAILY, action=STANDARD,
       reach=Melee(5), target=ONE_CREATURE, keywords=WEAPON,
       attack=Attack(Ability.STR, vs=REF),
       requires=_wielding("w3660"), requires_text="you must be wielding a net")
def f966b(c: Cast) -> None:
    """Reach 5 whatever the weapon says, which is the header's: the printed Special line."""
    victim = c.target
    if victim is None:
        return
    if not c.strike().hit:
        c.half_damage(c.w(1), c.str_mod)
        c.condition(Condition.IMMOBILIZED, until=When.EONT)
        return
    c.damage(c.w(1), c.str_mod)
    held = c.grab(on=victim, escape_penalty=5, within=5)
    if held is None:
        return
    c.penalty("attack", 5, on=victim, onto=held)
    bar = c.forbid(weapon="w3660", on=c.me, until=When.ENCOUNTER)
    held.on_end.append(lambda: c.end_effect(bar))
    held.on_end.append(lambda: c.slowed(on=victim, until=When.EONT))


# -- the whip ---------------------------------------------------------------


@power("f967", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you hit a target with a whip",
       on=Trigger(Hit, _hit_with_a_whip, "you hit with a whip", creature=True),
       once_per_round=True,
       proficiency=("w3622",))
def f967(c: Cast) -> None:
    """The penalty, narrowed to the one creature it protects.

    **`proficiency=` was missing.** The card opens "You gain proficiency
    with the whip", and its two siblings -- `f959` for the bola, `f963` for
    the net -- both declare theirs. So a character taking this one was
    handed the rider and never the weapon, and `_hit_with_a_whip` could not
    be true of it. The first clause of the card was simply not written.

    "Against a target of your choice" was dropped for wanting an
    `against=` argument, and it does not need one. A penalty is a
    modifier laid on the creature that suffers it, and `c.penalty`
    passes `when=` through to `c.bonus`; the attack context carries the
    defender under `target`, so "only against that one" is the ordinary
    gate every "+2 against a creature you have cursed" row uses. Laid
    ungated this was the whip's victim's whole attack routine, which is
    much wider than the card.

    "Once per round" is the header's own field.
    """
    foe = c.trigger.target
    protected = c.choose(
        [c.me, *c.allies()], f"{c.ref}: whom the whip's victim cannot hit"
    )
    if protected is None:
        return
    c.penalty(
        "attack", 2, on=foe, until=When.EONT,
        when=lambda ctx: ctx.get("target") == protected,
    )


_swap("f968", "f968b", Swap(3, ENCOUNTER))


@power("f968b", level=1, cls="", usage=ENCOUNTER, action=STANDARD,
       reach=Melee(2), target=ONE_CREATURE, keywords=WEAPON,
       attack=Attack(Ability.DEX, vs=REF),
       requires=_wielding("w3622"), requires_text="you must be wielding a whip")
def f968b(c: Cast) -> None:
    """"Knock prone **or** pull 1" is a choice, and the scorer has no way
    to weigh one against the other -- prone is taken, because it costs the
    target its whole move to undo and a single square does not."""
    if c.strike().hit:
        c.damage(c.w(2), c.dex_mod)
        c.prone()
