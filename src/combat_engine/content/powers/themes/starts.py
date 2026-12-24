"""What twenty themes give at first level, on pages that print it as prose.

The other themes start with a printed power, which has a ref. These have none, so
a row here is named after its theme: `x7_872f0` belongs to `x7_872`. #2011.
"""

from __future__ import annotations

from typing import Any

from combat_engine.engine import (
    AC,
    AT_WILL,
    ENCOUNTER,
    FORT,
    MINOR,
    MOVE,
    NO_TARGET,
    ONE_CREATURE,
    PERSONAL,
    REF,
    STR,
    WILL,
    Ability,
    ActionType,
    Attack,
    AttackDeclared,
    AttackRolled,
    Cast,
    Condition,
    DamageType,
    EffectApplied,
    Gear,
    Health,
    Initiative,
    Keyword,
    Melee,
    Moved,
    Powers,
    PowerUsed,
    SavingThrow,
    Square,
    Stats,
    Summoned,
    Trigger,
    TurnStart,
    Usage,
    When,
    Window,
    World,
    by_me,
    distance,
    get,
    power,
    query,
)
from combat_engine.engine.actions import SPOT_PURPOSE
from combat_engine.engine.components import Companion, Ident
from combat_engine.engine.events import Died, SecondWind

DEFENCES = (AC, FORT, REF, WILL)


# -- x7_849 -----------------------------------------------------------------


@power("x7_849f0", level=0, cls="x7_849", usage=ENCOUNTER,
       action=ActionType.NONE, reach=PERSONAL, target=NO_TARGET)
def x7_849f0(c: Cast) -> None:
    """The formula is a build-time choice. The item is made at the end of a
    short rest, and every fight starts after one, so it is on the belt when the
    fight starts. Only one at a time: none is made while one is still held."""
    c.grant_row("f652", on=c.me)
    item = c.chosen_option(c.ref) or "i1564"
    gear = c.world.get(c.me, Gear)
    if gear is None:
        return
    if item not in gear.carried:
        c.restore_item(item, on=c.me)
    c.grant_row(f"{item}p1", on=c.me)


# -- x7_867 -----------------------------------------------------------------


@power("x7_867f0", level=0, cls="x7_867", usage=ENCOUNTER,
       action=ActionType.NONE, reach=PERSONAL, target=NO_TARGET)
def x7_867f0(c: Cast) -> None:
    """The theme gives an item, and `i1509x1` is what that item does for its
    owner at this level: one blessing, once an encounter. `i1509p1` only spends
    a blessing already held, so it adds nothing to a hero who holds one."""
    c.grant_row("i1509x1", on=c.me)


# -- x7_869 -----------------------------------------------------------------


def _i_use_p1449(world: World, me: int, ev: PowerUsed) -> bool:
    return ev.actor == me and ev.power == "p1449"


@power("x7_869f0", level=0, cls="x7_869", usage=AT_WILL,
       action=ActionType.NONE, reach=PERSONAL, target=NO_TARGET,
       keywords=[Keyword.TELEPORTATION],
       trigger="you use p1449",
       on=Trigger(PowerUsed, _i_use_p1449, "you use that racial power"))
def x7_869f0(c: Cast) -> None:
    """`PowerUsed` comes before the jump, so who is adjacent is read here and
    the ally follows once the hero has landed."""
    beside = [a for a in c.within(1, side="ally") if a != c.me]
    if not beside:
        return

    def landed(ev: Moved) -> None:
        if ev.actor != c.me or ev.kind_ != "teleport":
            return
        c.end_effect(watching)
        friend = c.choose([*beside, None], "which ally comes along")
        if friend is None:
            return
        c.teleport(
            max(1, c.distance(friend)) + 1, who=friend,
            into=lambda sq: distance(sq, ev.to) == 1)

    watching = c.watch(Moved, landed, on=c.me, until=When.EOT)


# -- x7_872 -----------------------------------------------------------------


@power("x7_872f0", level=0, cls="x7_872", usage=ENCOUNTER,
       action=ActionType.NONE, reach=PERSONAL, target=NO_TARGET)
def x7_872f0(c: Cast) -> None:
    c.resist(5 + c.level // 2, DamageType.POISON, on=c.me, until=When.ENCOUNTER)


# -- x7_876: one of three ----------------------------------------------------


@power("x7_876f0", level=0, cls="x7_876", usage=ENCOUNTER,
       action=ActionType.NONE, reach=PERSONAL, target=NO_TARGET)
def x7_876f0(c: Cast) -> None:
    """The one picked when the theme is taken. Each is a card of its own below."""
    c.grant_row(c.chosen_option(c.ref) or "x7_876f0a", on=c.me)


@power("x7_876f0a", level=0, usage=ENCOUNTER, action=MINOR, reach=PERSONAL,
       target=NO_TARGET, keywords=[Keyword.TELEPORTATION])
def x7_876f0a(c: Cast) -> None:
    c.teleport(2, who=c.me)


@power("x7_876f0b", level=0, usage=ENCOUNTER, action=ActionType.NONE, reach=PERSONAL,
       target=NO_TARGET, trigger="you fail a saving throw",
       on=Trigger(SavingThrow, lambda w, me, ev: ev.actor == me and not ev.saved,
                  "you fail a saving throw"))
def x7_876f0b(c: Cast) -> None:
    c.reroll_save(keep="new")


@power("x7_876f0c", level=0, usage=ENCOUNTER, action=MINOR, reach=PERSONAL,
       target=NO_TARGET)
def x7_876f0c(c: Cast) -> None:
    c.invisible(on=c.me, until=When.SONT)


# -- x7_889 -----------------------------------------------------------------


@power("x7_889f0", level=0, cls="x7_889", usage=ENCOUNTER,
       action=ActionType.NONE, reach=PERSONAL, target=NO_TARGET,
       declined=(
           "Fortune Cards are out of scope: "
           "Camille's call, 2026-10-09 (#482)"
       ))
def x7_889f0(c: Cast) -> None:
    """A hand of two cards, and a draw each turn. Declined with the rest of the
    theme: there is no deck."""


# -- x7_898 -----------------------------------------------------------------


@power("x7_898f0", level=0, cls="x7_898", usage=ENCOUNTER,
       action=ActionType.NONE, reach=PERSONAL, target=NO_TARGET,
       trigger="you roll a 1 on an attack roll or a saving throw",
       on=(
           Trigger(AttackRolled,
                   lambda w, me, ev: ev.attacker == me and ev.natural == 1,
                   "you roll a 1 on an attack"),
           Trigger(SavingThrow,
                   lambda w, me, ev: ev.actor == me and ev.natural == 1,
                   "you roll a 1 on a saving throw"),
       ))
def x7_898f0(c: Cast) -> None:
    if isinstance(c.trigger, SavingThrow):
        c.reroll_save(keep="new")
    else:
        c.reroll_attack(keep="new")


# -- x7_915: a beast that comes along ----------------------------------------


#: What each block prints that its loader does not read: the dice it hits for,
#: its scores (Str Con Dex Int Wis Cha), and a climb speed.
_BEASTS: dict[str, tuple[int, tuple[int, ...], int]] = {
    "x10_53": (8, (14, 17, 20, 2, 14, 6), 0),
    "x10_54": (8, (15, 16, 20, 2, 16, 6), 0),
    "x10_55": (8, (15, 15, 20, 2, 13, 6), 6),
    "x10_56": (12, (20, 17, 12, 2, 14, 6), 0),
}
#: The beast went away and the surge that brings it back is not paid yet. Kept in
#: `per_day`, which is what outlives a fight.
_AWAY = "x7_915f0:away"


def _call_beast(c: Cast, hp: int = 0) -> None:
    """Put the chosen beast beside the hero, at full hit points or at `hp`."""
    ref = c.chosen_option("x7_915f0") or "x10_53"
    for old in sorted(c.world.having(Companion)):
        mine = c.world.need(old, Companion)
        if mine.owner == c.me and mine.ref == ref:
            c.world.despawn(old)
    die, scores, climb = _BEASTS[ref]
    dice = f"{2 if c.level >= 21 else 1}d{die}"
    # A spirit or a familiar the hero already has stays where it is.
    pet = c.call_companion(
        ref, kind="beast", damage=dice, second=c.companion() is not None)
    if not pet:
        return
    c.world.need(pet, Powers).basic = "x7_915f0a"
    stats = c.world.need(pet, Stats)
    stats.scores.update(zip(
        (Ability.STR, Ability.CON, Ability.DEX, Ability.INT, Ability.WIS, Ability.CHA),
        scores, strict=True))
    if hp:
        c.world.need(pet, Health).hp = min(hp, c.world.need(pet, Health).max_hp)
    beast = Cast(world=c.world, me=pet, ref=c.ref)
    scaling = c.world.scaling
    beast.bonus(
        "attack", scaling.trim(c.level + 5, c.level) - scaling.pc(c.level) - stats.mod(STR),
        on=pet, until=When.ENCOUNTER, kind="untyped")
    beast.bonus(
        "skill:perception", c.passive("perception") + 2 - c.passive("perception", of=pet),
        on=pet, until=When.ENCOUNTER, kind="untyped")
    if climb:
        beast.mode("climb", climb, on=pet)
    (beast.darkvision if ref == "x10_56" else beast.low_light)(on=pet)
    c.surge_from(c.me, on=pet)
    _beast_aura(c, beast, ref)

    def second_wind(ev: SecondWind) -> None:
        if ev.actor == c.me and query.alive(c.world, pet):
            c.heal(c.surge_value(), on=pet)

    def gone(ev: Died) -> None:
        if ev.actor == pet:
            c.world.need(c.me, Powers).per_day[_AWAY] = 1
        elif ev.actor == c.me and query.alive(c.world, pet):
            c.world.need(c.me, Powers).per_day[_AWAY] = 1
            c.world.despawn(pet)

    c.watch(SecondWind, second_wind, on=c.me, until=When.ENCOUNTER)
    c.watch(Died, gone, on=c.me, until=When.ENCOUNTER)


def _beast_aura(c: Cast, beast: Cast, ref: str) -> None:
    """The aura each block prints. "Allies" are the beast's, so its owner is one
    and the beast is not."""
    pet, world = beast.me, c.world
    aura = beast.aura(1, label=ref, on=pet)
    if ref == "x10_54":
        for defence in DEFENCES:
            beast.grants_in(aura, defence, 1, side="ally", kind="power")
    elif ref == "x10_55":
        beast.grants_in(
            aura, "no_ca_gained", 1, side="enemy", kind="untyped",
            when=lambda ctx: ctx.get("target") in beast.allies())
    elif ref == "x10_53":
        for ally in beast.allies():
            beast.grant_row("x7_915f0c", on=ally)
    elif ref == "x10_56":
        def in_aura(ctx: dict[str, Any]) -> bool:
            foe = ctx.get("target")
            return (foe is not None and query.alive(world, pet)
                    and foe in beast.within(1, side="enemy"))

        def lend(ally: int) -> None:
            beast.bonus("damage", 2, on=ally, until=When.ENCOUNTER,
                        kind="power", when=in_aura)

        def joined(ev: Summoned) -> None:
            if ev.summon in beast.allies():
                lend(ev.summon)

        for ally in beast.allies():
            lend(ally)
        beast.watch(Summoned, joined, on=pet, until=When.ENCOUNTER)


@power("x7_915f0", level=0, cls="x7_915", usage=ENCOUNTER,
       action=ActionType.NONE, reach=PERSONAL, target=NO_TARGET)
def x7_915f0(c: Cast) -> None:
    """The beast is with the hero when a fight starts, at full hit points, since
    a rest came first. If it went away in the last fight, the surge that rest
    costs is paid here, and a hero with none left goes without.

    `per_day` is emptied by a night's rest, so after one the beast comes back
    free; the card asks a surge there too, out of a pool the night just filled.
    """
    known = c.world.need(c.me, Powers)
    if known.per_day.get(_AWAY):
        if not c.spend_surge(on=c.me):
            return
        known.per_day.pop(_AWAY, None)
    _call_beast(c)


@power("x7_915f0a", level=0, usage=AT_WILL, reach=Melee(1), target=ONE_CREATURE,
       attack=Attack(STR, vs=AC))
def x7_915f0a(c: Cast) -> None:
    """The beast's own attack: the four blocks print one line with four riders.

    Used by the beast. It has no turns, so "its next turn" is its owner's."""
    mine = c.world.get(c.me, Companion)
    if mine is None or not c.strike():
        return
    foe = c.target
    c.damage(mine.damage, c.level // 2)
    owner = Cast(world=c.world, me=mine.owner, ref=c.ref)
    if mine.ref == "x10_53":
        c.teleport(2)
    elif mine.ref == "x10_54":
        owner.conceal(on=c.me, until=When.EONT)
    elif mine.ref == "x10_55":
        owner.grants_advantage(on=foe, to="me", until=When.EONT)


def _surge_for_beast(world: World, me: int) -> bool:
    known, health = world.get(me, Powers), world.get(me, Health)
    return (known is not None and health is not None and health.surges > 0
            and bool(known.per_day.get(_AWAY)))


@power("x7_915f0b", level=0, cls="x7_915", usage=AT_WILL, action=MINOR,
       reach=PERSONAL, target=NO_TARGET, requires=_surge_for_beast,
       requires_text="your beast must be gone, and you need a healing surge")
def x7_915f0b(c: Cast) -> None:
    if c.spend_surge(on=c.me):
        c.world.need(c.me, Powers).per_day.pop(_AWAY, None)
        _call_beast(c, hp=c.surge_value())


def _can_move_in_aura(world: World, me: int) -> list[tuple[int, int]]:
    """Who this creature may move through a `x10_53`'s aura, with that beast:
    itself when it stands in one, and the beast when the beast is its own."""
    found = []
    for pet in sorted(world.having(Companion)):
        mine = world.need(pet, Companion)
        if (mine.ref != "x10_53" or not query.alive(world, pet)
                or query.team(world, pet) is not query.team(world, me)):
            continue
        if query.distance_between(world, me, pet) <= 1:
            found.append((me, pet))
        if mine.owner == me:
            found.append((pet, pet))
    return found


@power("x7_915f0c", level=0, usage=AT_WILL, action=MOVE, reach=PERSONAL,
       target=NO_TARGET, keywords=[Keyword.TELEPORTATION],
       requires=lambda world, me: bool(_can_move_in_aura(world, me)),
       requires_text="you must stand in the beast's aura")
def x7_915f0c(c: Cast) -> None:
    """The aura of `x10_53`: teleport to another square of it."""
    pairs = dict(_can_move_in_aura(c.world, c.me))
    who = c.choose(sorted(pairs, key=lambda e: e != c.me), "who teleports")
    if who is None:
        return
    middle = query.squares(c.world, pairs[who])

    def inside(sq: Square) -> bool:
        return (sq not in query.squares(c.world, who)
                and any(distance(sq, at) <= 1 for at in middle))

    c.teleport(2, who=who, into=inside)


# -- x7_917 -----------------------------------------------------------------


@power("x7_917f0", level=0, cls="x7_917", usage=ENCOUNTER,
       action=ActionType.NONE, reach=PERSONAL, target=NO_TARGET)
def x7_917f0(c: Cast) -> None:
    """One of two, picked when the theme is taken. Only the first has the bonus
    to death saves."""
    pick = c.chosen_option(c.ref) or "endurance"
    if pick == "endurance":
        c.bonus("save", 1, on=c.me, until=When.ENCOUNTER, kind="untyped",
                when=lambda ctx: ctx.get("label") == "death")
    c.roll_twice(pick, on=c.me)


# -- x7_920 -----------------------------------------------------------------


@power("x7_920f0", level=0, cls="x7_920", usage=ENCOUNTER,
       action=ActionType.NONE, reach=PERSONAL, target=NO_TARGET,
       proficiency=("w3630",))
def x7_920f0(c: Cast) -> None:
    """The weapon is the header's `proficiency=`, read when the hero is built."""
    c.grant_row("f30", on=c.me)


# -- x7_937 -----------------------------------------------------------------


@power("x7_937f0", level=0, cls="x7_937", usage=ENCOUNTER,
       action=ActionType.NONE, reach=PERSONAL, target=NO_TARGET)
def x7_937f0(c: Cast) -> None:
    c.ignore_cover(on=c.me, until=When.ENCOUNTER, partial=True, concealment_only=True)
    c.bonus("skill:perception", 2, on=c.me, until=When.ENCOUNTER, kind="untyped",
            when=lambda ctx: ctx.get("purpose") == SPOT_PURPOSE)


# -- x7_940 -----------------------------------------------------------------


@power("x7_940f0", level=0, cls="x7_940", usage=ENCOUNTER,
       action=ActionType.NONE, reach=PERSONAL, target=NO_TARGET)
def x7_940f0(c: Cast) -> None:
    """The weapon is this row's `BUILD_OPTIONS` answer, read when the hero is
    built."""
    c.grant_row("f30", on=c.me)


# -- x7_982 -----------------------------------------------------------------


@power("x7_982f0", level=0, cls="x7_982", usage=ENCOUNTER,
       action=ActionType.NONE, reach=PERSONAL, target=NO_TARGET,
       todo=("c.immune(disease=)",))
def x7_982f0(c: Cast) -> None:
    """No ageing, which nothing here does, and no disease of the hero's level or
    lower. `c.contract` and `c.expose` ask nobody before one is caught."""


# -- x7_997 -----------------------------------------------------------------


@power("x7_997f0", level=0, cls="x7_997", usage=ENCOUNTER,
       action=ActionType.NONE, reach=PERSONAL, target=NO_TARGET,
       declined="the theme is built around a ship and nothing models"
                " a vehicle; deferred until ship combat exists, if"
                " ever -- Camille, 2026-11-19, #1387")
def x7_997f0(c: Cast) -> None:
    """A bonus to checks aboard a ship, and a second roll for balance. Declined
    with the rest of the theme."""


# -- x7_999 -----------------------------------------------------------------


def _own_familiar(world: World, me: int) -> int | None:
    """The familiar this theme gave, if it stands."""
    pet = query.familiar_of(world, me)
    if pet is None or not query.alive(world, pet):
        return None
    return pet if world.need(pet, Ident).ref == "x7_999f0:familiar" else None


@power("x7_999f0", level=0, cls="x7_999", usage=ENCOUNTER,
       action=ActionType.NONE, reach=PERSONAL, target=NO_TARGET)
def x7_999f0(c: Cast) -> None:
    """`comp:113`, whose page is prose, so its two standing benefits are here and
    its minor action is `x7_999f0b`. Another familiar or companion costs the hero
    this one: none is called beside one, and `call_companion` sends this one off
    if one comes later."""
    if c.companion() is not None:
        return
    pet = c.call_companion(kind="familiar", speed=4)
    if not pet:
        return
    c.mode("climb", 4, on=pet)
    me, world = c.me, c.world

    def poison(ctx: dict[str, Any]) -> bool:
        return (bool(ctx.get("ongoing")) and DamageType.POISON in ctx.get("dtypes", ())
                and _own_familiar(world, me) is not None)

    c.bonus("save", 2, on=me, until=When.ENCOUNTER, kind="untyped", when=poison)

    def slowed_by_me(ctx: dict[str, Any]) -> bool:
        held = ctx.get("effect")
        row = get(getattr(held, "by", "") or getattr(held, "label", ""))
        return (held is not None and held.source == me and row is not None
                and row.attack is not None and Keyword.DIVINE in row.keywords
                and bool({Condition.IMMOBILIZED, Condition.SLOWED} & set(held.conditions))
                and _own_familiar(world, me) is not None)

    laid: set[int] = set()

    def held_down(ev: EffectApplied) -> None:
        if ev.source == me and ev.target in c.enemies() and ev.target not in laid:
            laid.add(ev.target)
            c.penalty("save", 1, on=ev.target, until=When.ENCOUNTER, when=slowed_by_me)

    c.watch(EffectApplied, held_down, on=me, until=When.ENCOUNTER)


def _poisoned_near(world: World, me: int) -> list[int]:
    """Creatures taking ongoing poison damage within 5 of an active familiar."""
    pet = _own_familiar(world, me)
    if pet is None or query.familiar_active(world, me) != pet:
        return []
    return [
        who for who in query.creatures(world)
        if query.alive(world, who) and query.distance_between(world, pet, who) <= 5
        and any(eff.ongoing is not None and DamageType.POISON in (
            eff.ongoing_types or (eff.ongoing[1],))
            for eff in world.effects.of(who))
    ]


@power("x7_999f0b", level=0, cls="x7_999", usage=AT_WILL, action=MINOR,
       reach=PERSONAL, target=NO_TARGET,
       requires=lambda world, me: bool(_poisoned_near(world, me)),
       requires_text="a creature within 5 squares of your active familiar must be"
                     " taking ongoing poison damage")
def x7_999f0b(c: Cast) -> None:
    near = _poisoned_near(c.world, c.me)
    foes = c.enemies()
    who = c.choose(sorted(near, key=lambda e: e not in foes), "who is slid")
    if who is not None:
        c.slide(1, on=who)


# -- x7_1008 ----------------------------------------------------------------


def _big_attack(ref: str) -> bool:
    row = get(ref)
    return row is not None and row.usage in (Usage.ENCOUNTER, Usage.DAILY)


@power("x7_1008f0", level=0, cls="x7_1008", usage=AT_WILL,
       action=ActionType.NONE, reach=PERSONAL, target=NO_TARGET,
       trigger="you use an encounter or a daily attack power",
       on=(
           Trigger(PowerUsed,
                   lambda w, me, ev: (ev.actor == me and _big_attack(ev.power)
                                      and get(ev.power).attack is not None),
                   "you use an encounter or a daily attack power"),
           # A row that rolls in its body has no attack line in its header.
           Trigger(AttackDeclared,
                   lambda w, me, ev: (by_me(w, me, ev) and _big_attack(ev.power)
                                      and get(ev.power).attack is None),
                   "you attack with an encounter or a daily power"),
       ))
def x7_1008f0(c: Cast) -> None:
    """Half of level 1 is nothing, so this first pays at level 2."""
    if c.level >= 2:
        c.temp_hp(c.level // 2, on=c.me)


# -- x7_1009 ----------------------------------------------------------------


@power("x7_1009f0", level=0, cls="x7_1009", usage=ENCOUNTER,
       action=ActionType.NONE, reach=PERSONAL, target=NO_TARGET)
def x7_1009f0(c: Cast) -> None:
    """`c.initiative` carries no bonus type, so this adds to another power bonus
    where the two should not stack.

    The move comes as the first turn of the fight begins, before that creature
    has done anything: only then is the whole order known."""
    c.initiative(2, on=c.me)

    def first(ev: TurnStart) -> None:
        c.end_effect(watching)
        mine = c.world.get(c.me, Initiative)
        rolls = [i.rolled for _, i in c.world.each(Initiative)]
        if mine is None or mine.rolled >= max(rolls) or not query.can_act(c.world, c.me):
            return
        foes = sorted(c.enemies(), key=lambda e: (c.distance(e), e))
        if c.may("move before the first turn"):
            c.move(c.speed_of(), toward=foes[0] if foes else None)

    watching = c.watch(TurnStart, first, on=c.me, until=When.ENCOUNTER,
                       window=Window.BEFORE)


# -- x7_1016 ----------------------------------------------------------------


@power("x7_1016f0", level=0, cls="x7_1016", usage=Usage.DAILY,
       action=ActionType.NONE, reach=PERSONAL, target=NO_TARGET,
       todo=("story.contacts()",))
def x7_1016f0(c: Cast) -> None:
    """Three to five people who can be asked for help once a day, and who answer
    hours later: +4 to a check, a tenth off a price, or a small favour. All of it
    is the story's, and the story keeps no such people. #2011."""


# -- x7_1017 ----------------------------------------------------------------


@power("x7_1017f0", level=0, cls="x7_1017", usage=ENCOUNTER,
       action=ActionType.NONE, reach=PERSONAL, target=NO_TARGET)
def x7_1017f0(c: Cast) -> None:
    c.roll_twice("diplomacy", on=c.me)


# -- x7_1019 ----------------------------------------------------------------


@power("x7_1019f0", level=0, cls="x7_1019", usage=ENCOUNTER,
       action=ActionType.NONE, reach=PERSONAL, target=NO_TARGET,
       out_of_combat=True)
def x7_1019f0(c: Cast) -> None:
    """+5 to Intimidate against those who know the hero for what the theme is.
    Only a story knows who does, and it does not tell a check."""
