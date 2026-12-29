"""General feats, ninth batch: the divine channellers and their riders.

Three shapes fill this slice and two of them already have a machine.

**The granted pair.** Twenty-nine feats here print nothing but "you gain
the `cf:avenger-f2` power `fNNNb`". `_granted` is `general_b.py`'s helper,
rewritten here rather than imported so the two batches stay independent,
and every card carries `group=CHANNEL_DIVINITY` -- the printed "only one
per encounter" is a budget shared across every such row a character owns,
not a usage limit on the row. `f1452`'s card falls outside this slice and
is handed over by ref all the same; `c.grant_row` is right the day it
lands.

**The associated-power rider with a skill bonus on top.** Sixteen feats
print "+2 feat bonus to <skill>" and then a clause that fires on the
powers the card associates. `exploits.py`'s `_riders` says the second
half and not the first, so `_divine` here is `_riders` plus the skill
modifier -- `skill:<name>` is an ordinary key, so the bonus is real work
rather than flavour. The two that once printed no list at all --
`f1361` and `f1433` -- carry one now: the errata block that swallowed it
has been fixed in the ETL, so both riders are written and neither
`feat.associated_powers` marker survives.

A note on the riders that read "hit **one or more** enemies": a `Hit` is
announced per target, so a burst pays out once per creature it caught.
Each of those clauses is written so a second payment is harmless -- a
`kind="power"` bonus that does not stack with itself, temporary hit
points where the highest wins, or `stacks=False`.

**The rest** are ordinary standing feats. The gaps they leave are named
on the rows.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from combat_engine.content.features import CHANNEL_DIVINITY
from combat_engine.engine import (
    AC,
    AT_WILL,
    EACH_ALLY,
    EACH_ENEMY,
    ENCOUNTER,
    FORT,
    FREE,
    MINOR,
    NO_TARGET,
    ONE_ALLY,
    ONE_CREATURE,
    PERSONAL,
    REF,
    SELF,
    STANDARD,
    WILL,
    YOU_AND_EACH_ALLY,
    YOU_OR_ONE_ALLY,
    Ability,
    ActionPointSpent,
    ActionType,
    Attack,
    AttackDeclared,
    Cast,
    CloseBlast,
    CloseBurst,
    Condition,
    ConditionEnded,
    DamageRolled,
    DamageType,
    Dropped,
    Healed,
    Hit,
    Keyword,
    Melee,
    Miss,
    Moved,
    PowerResolved,
    PowerUsed,
    Ranged,
    Rerolled,
    SavingThrow,
    SkillCheck,
    Trigger,
    TurnEnd,
    TurnStart,
    Usage,
    When,
    World,
    get,
    power,
)
from combat_engine.engine.components import Gear, Health
from combat_engine.engine.durations import keywords_of
from combat_engine.engine.grid import spread
from combat_engine.engine.query import (
    distance_between,
    has_combat_advantage,
    struck_with,
    team,
)
from combat_engine.engine.resolve import MARK_PENALTY as MARK_KEY

DIVINE = [Keyword.DIVINE]
DIVINE_HEAL = [Keyword.DIVINE, Keyword.HEALING]

#: Every defence, for the cards that say "all defenses".
DEFENCES = (AC, FORT, REF, WILL)

#: The five damage types f1425b lets you pick between.
ELEMENTS = (
    DamageType.ACID,
    DamageType.COLD,
    DamageType.FIRE,
    DamageType.LIGHTNING,
    DamageType.THUNDER,
)

#: One clause: given the trait's cast and the triggering `Hit`, do it.
Clause = Callable[[Cast, Any], None]


# -- the machines -----------------------------------------------------------


def _save_against(c: Cast, who: int, *words: Keyword) -> bool:
    """One saving throw against a hold whose source row printed one of
    these keywords.

    `c.save(against=)` picks by label fragment, and a keyword is not one --
    but an effect's label is the ref of the row that laid it, so
    `durations.keywords_of` turns "a charm effect" into the label to ask
    for. Without this the throw takes whichever save-ends hold comes first,
    which may well be a burn.
    """
    wanted = set(words)
    for eff in c.world.effects.of(who):
        # `keywords_of` answers a *tuple* whatever its annotation says.
        if eff.when is When.SAVE_ENDS and wanted & set(keywords_of(eff)):
            return c.save(on=who, against=eff.label)
    return False


def _granted(ref: str, card: str):  # noqa: ANN202
    """The parent half of a feat whose whole benefit is the card beside it."""

    @power(ref, level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
           reach=PERSONAL, target=SELF)
    def parent(c: Cast) -> None:
        c.grant_row(card, on=c.me, until=When.ENCOUNTER)

    parent.__name__ = ref
    parent.__doc__ = f"Hands over {card}, which is the whole of the feat."
    return parent


def _divine(
    ref: str,
    skill: str,
    *,
    clauses: dict[str, Clause] | None = None,
    also: Callable[[Cast], None] | None = None,
    **header: Any,
) -> None:
    """A skill bonus, and a clause on each power the card associates.

    One watcher rather than one subscription per named power: the list is
    four long at most, and picking the clause inside the handler keeps the
    comparison against `ev.power` in a single place.
    """

    @power(ref, level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
           reach=PERSONAL, target=SELF, **header)
    def feat(c: Cast) -> None:
        me = c.me
        c.bonus(f"skill:{skill}", 2, on=me, until=When.ENCOUNTER, kind="feat")
        if clauses:
            def on_hit(ev: Any) -> None:
                if ev.attacker != me:
                    return
                clause = clauses.get(ev.power)
                if clause is not None:
                    clause(c, ev)

            c.watch(Hit, on_hit, until=When.ENCOUNTER, on=me,
                    label=f"{ref} riders")
        if also is not None:
            also(c)

    feat.__name__ = ref
    feat.__doc__ = (
        f"+2 feat bonus to {skill}"
        + (", and riders on " + ", ".join(sorted(clauses)) if clauses else "")
        + "."
    )


def _keywords(ref: str) -> tuple[Keyword, ...]:
    p = get(ref or "")
    return tuple(p.keywords) if p is not None else ()


def _usage(ref: str) -> Usage | None:
    p = get(ref or "")
    return p.usage if p is not None else None


def _unconscious(world: Any, eid: int) -> bool:
    """Asked of the live holds rather than of a component: a condition is
    only ever a hold's contents here."""
    return any(
        Condition.UNCONSCIOUS in eff.conditions for eff in world.effects.of(eid)
    )


def _wielding(c: Cast, *groups: str) -> bool:
    gear = c.world.get(c.me, Gear)
    return gear is not None and any(w.group in groups for w in gear.melee)


# -- the associated-power feats ---------------------------------------------


def _bloodied_allies_attack(c: Cast, ev: Any) -> None:
    for friend in c.within(10, side="ally"):
        if friend != c.me and c.bloodied(on=friend):
            c.bonus("attack", 1, on=friend, until=When.SONT, kind="power")


def _conceal_self(c: Cast, ev: Any) -> None:
    """"Against the next attack made against you" is narrowed only by the
    duration; nothing spends concealment on one roll."""
    c.conceal(on=c.me, until=When.EONT)


def _damage_vs_bloodied(c: Cast, ev: Any) -> None:
    if c.bloodied(on=ev.target):
        c.bonus("damage", 2, on=c.me, until=When.EOT, once=True)


def _damage_vs_unbloodied(c: Cast, ev: Any) -> None:
    """The mirror of the above. Asked on the `Hit`, which is announced
    before the damage is rolled, so "unbloodied" means unbloodied when the
    blow landed rather than after it."""
    if not c.bloodied(on=ev.target):
        c.bonus("damage", 2, on=c.me, until=When.EOT, once=True)


def _ac_for_one(c: Cast, ev: Any) -> None:
    """"You or an ally of your choice within 5 squares." A power bonus does
    not stack with itself, so the second payment a multi-target burst makes
    costs nothing."""
    pool = [c.me, *[f for f in c.within(5, side="ally") if f != c.me]]
    who = c.choose(pool, f"{c.ref}: who gains the bonus") if len(pool) > 1 else c.me
    c.bonus(AC, 1, on=who if who is not None else c.me, until=When.EONT,
            kind="power")


def _slow_until_sont(c: Cast, ev: Any) -> None:
    c.slowed(on=ev.target, until=When.SONT)


def _save_boost(c: Cast, ev: Any) -> None:
    """"You or an ally": whoever is actually carrying something a save can
    end, and the caster when nobody is."""
    pool = [c.me, *[f for f in c.within(5, side="ally") if f != c.me]]
    who = next(
        (
            w
            for w in pool
            if any(e.when is When.SAVE_ENDS for e in c.world.effects.of(w))
        ),
        c.me,
    )
    c.bonus("save", 2, on=who, until=When.SONT, once=True, stacks=False)


def _ally_attack(c: Cast, ev: Any) -> None:
    for friend in c.within(5, side="ally"):
        if friend != c.me:
            c.bonus("attack", 1, on=friend, until=When.SONT,
                    kind="power", once=True)
            return


def _all_defences(c: Cast, ev: Any) -> None:
    for defence in DEFENCES:
        c.bonus(defence, 1, on=c.me, until=When.SONT, kind="power")


def _ally_temp_three(c: Cast, ev: Any) -> None:
    for friend in c.within(10, side="ally"):
        if friend != c.me:
            c.temp_hp(3, on=friend)
            return


def _two_allies_temp(c: Cast, ev: Any) -> None:
    """The temporary hit points are *bought* with the blow, and the price
    is the whole of the clause -- paying them out unconditionally, which is
    what this did, is a strictly better feat than the one printed.

    `Hit` is announced before the damage is rolled, so the seam exists: a
    one-shot `DamageRolled` watcher keyed on this power's own ref takes the
    number to nothing before it lands. `default=False` so an engine with
    nobody playing deals the damage, which is the printed default."""
    friends = [f for f in c.within(5, side="ally") if f != c.me][:2]
    if not friends:
        return
    fired = ev.power
    label = f"{c.ref} forgoes {fired}"
    # "One or more enemies": a burst announces a `Hit` per creature, and
    # the choice is made once for the use, not once per victim.
    if any(e.label == label for e in c.world.effects.of(c.me)):
        return
    if not c.may("deal no damage", who=c.me, default=False):
        return

    def forgo(blow: Any) -> None:
        if blow.source == c.me and blow.detail == fired:
            c.reduce(blow.amount, blow)

    c.watch(DamageRolled, forgo, on=c.me, until=When.EOT, label=label)
    for friend in friends:
        c.temp_hp(5, on=friend)


def _attack_penalty(c: Cast, ev: Any) -> None:
    c.penalty("attack", 1, on=ev.target, until=When.EONT)


_F1424 = ("p2848", "p841", "p2894", "p3687")
_F1426 = ("p833", "p2848", "p3423", "p7072")
_F1436 = ("p8286", "p2847", "p5333", "p1567")
_F1449 = ("p6980", "p1567", "p841", "p2849")


def _arcane_after(c: Cast) -> None:
    """"After using the power" -- so it is hung on the use and not on the
    hit, unlike every clause above.

    The card's first sentence makes an associated row **arcane as well as
    divine**, and the bonus is then "to attack rolls with arcane powers" --
    so the four refs count themselves. Written as the keyword test alone the
    bonus paid nothing: a divine character's rows carry no `Keyword.ARCANE`,
    and the sentence that would have given them one is this row's.
    """
    me = c.me

    def on_used(ev: Any) -> None:
        if ev.actor == me and ev.power in _F1424:
            c.bonus(
                "attack", 1, on=me, until=When.EONT,
                when=lambda ctx: (
                    ctx.get("power") in _F1424
                    or Keyword.ARCANE in _keywords(ctx.get("power", ""))
                ),
            )

    c.watch(PowerUsed, on_used, on=me, until=When.ENCOUNTER)


def _next_big_attack(c: Cast) -> None:
    """The bonus is spent on the *next* encounter or daily power, so the
    triggering row is excluded by ref -- `PowerUsed` is announced before
    the body runs, and without that guard the associated power would eat
    its own bonus."""
    me = c.me

    def on_used(ev: Any) -> None:
        if ev.actor != me or ev.power not in _F1426:
            return
        fired = ev.power
        c.bonus(
            "attack", 1, on=me, until=When.EONT, once=True,
            when=lambda ctx: (
                ctx.get("power") != fired
                and _usage(ctx.get("power", "")) in (Usage.ENCOUNTER, Usage.DAILY)
            ),
        )

    c.watch(PowerUsed, on_used, on=me, until=When.ENCOUNTER)


def _bonus_vs_bloodied(c: Cast) -> None:
    """A bonus to the attack *roll*, so it cannot be a rider on the hit --
    it is a standing modifier the attack context answers."""
    c.bonus(
        "attack", 1, on=c.me, until=When.ENCOUNTER,
        when=lambda ctx: (
            ctx.get("power") in _F1436
            and ctx.get("target") is not None
            and c.bloodied(on=ctx["target"])
        ),
    )


def _wider_crit(c: Cast) -> None:
    """19-20 on the associated rows only. `crit_range` is read with the
    attack context, which carries the ref."""
    c.bonus(
        "crit_range", 1, on=c.me, until=When.ENCOUNTER,
        when=lambda ctx: ctx.get("power") in _F1449,
    )


_divine("f1361", "religion", clauses={
    "p833": _ac_for_one,
    "p2850": _ac_for_one,
    "p2894": _ac_for_one,
    "p839": _ac_for_one,
})
_divine("f1363", "insight", clauses={
    "p6980": _bloodied_allies_attack,
    "p7152": _bloodied_allies_attack,
    "p839": _bloodied_allies_attack,
    "p3687": _bloodied_allies_attack,
})
_divine("f1424", "arcana", also=_arcane_after)
_divine("f1426", "thievery", also=_next_big_attack)
_divine("f1429", "stealth", clauses={
    "p7241": _conceal_self,
    "p3423": _conceal_self,
    "p1580": _conceal_self,
    "p7153": _conceal_self,
})
_divine("f1431", "religion", clauses={
    "p836": _damage_vs_bloodied,
    "p2894": _damage_vs_bloodied,
    "p839": _damage_vs_bloodied,
    "p7153": _damage_vs_bloodied,
})
_divine("f1433", "intimidate", clauses={
    "p7241": _damage_vs_unbloodied,
    "p6980": _damage_vs_unbloodied,
    "p2850": _damage_vs_unbloodied,
    "p839": _damage_vs_unbloodied,
})
_divine("f1434", "athletics", clauses={
    "p833": _slow_until_sont,
    "p3423": _slow_until_sont,
    "p7072": _slow_until_sont,
    "p7153": _slow_until_sont,
})
_divine("f1436", "insight", also=_bonus_vs_bloodied)
_divine("f1438", "acrobatics", clauses={
    "p1567": _save_boost,
    "p569": _save_boost,
    "p839": _save_boost,
    "p2849": _save_boost,
})
_divine("f1440", "diplomacy", clauses={
    "p2847": _ally_attack,
    "p569": _ally_attack,
    "p839": _ally_attack,
    "p835": _ally_attack,
})
_divine("f1443", "history", clauses={
    "p8286": _all_defences,
    "p2850": _all_defences,
    "p569": _all_defences,
    "p3687": _all_defences,
})
_divine("f1445", "heal", clauses={
    "p8286": _ally_temp_three,
    "p2847": _ally_temp_three,
    "p833": _ally_temp_three,
    "p2894": _ally_temp_three,
})
_divine("f1447", "diplomacy", clauses={
    "p2894": _two_allies_temp,
    "p7072": _two_allies_temp,
    "p5137": _two_allies_temp,
    "p3687": _two_allies_temp,
})
_divine("f1449", "acrobatics", also=_wider_crit)
_divine("f1451", "bluff", clauses={
    "p836": _attack_penalty,
    "p3423": _attack_penalty,
    "p839": _attack_penalty,
    "p7153": _attack_penalty,
})


# -- the channelled cards ---------------------------------------------------


def _item_daily(world: Any, me: int, ev: Any) -> bool:
    p = get(ev.power)
    return (
        ev.actor == me
        and p is not None
        and p.cls == "item"
        and p.usage is Usage.DAILY
    )


def _my_check(world: Any, me: int, ev: Any) -> bool:
    return ev.actor == me


def _ally_dropped_by_enemy(world: Any, me: int, ev: Any) -> bool:
    return (
        ev.source is not None
        and team(world, ev.actor) == team(world, me)
        and team(world, ev.source) != team(world, me)
        and distance_between(world, me, ev.source) <= 10
    )


def _hurt_my_unconscious_ally(world: Any, me: int, ev: Any) -> bool:
    return (
        team(world, ev.target) == team(world, me)
        and team(world, ev.source) != team(world, me)
        and distance_between(world, me, ev.source) <= 10
        and _unconscious(world, ev.target)
    )


def _overheals_my_ally(world: Any, me: int, ev: Any) -> bool:
    health = world.get(ev.target, Health)
    return (
        health is not None
        and ev.amount > 0
        and team(world, ev.target) == team(world, me)
        and distance_between(world, me, ev.target) <= 5
        and ev.hp + ev.amount >= health.max_hp
    )


def _my_melee_hit(world: Any, me: int, ev: Any) -> bool:
    p = get(ev.power)
    return ev.attacker == me and p is not None and p.reach.kind == "melee"


def _my_miss(world: Any, me: int, ev: Any) -> bool:
    p = get(ev.power)
    return ev.attacker == me and p is not None and p.reach.kind in ("melee", "ranged")


def _enemy_damages_me(world: Any, me: int, ev: Any) -> bool:
    return ev.target == me and team(world, ev.source) != team(world, me)


def _elemental_hit_on_me(world: Any, me: int, ev: Any) -> bool:
    return ev.target == me and any(
        Keyword(t.value) in _keywords(ev.power) for t in ELEMENTS
    )


def _save_near_me(world: Any, me: int, ev: Any) -> bool:
    return ev.against != "death" and distance_between(world, me, ev.actor) <= 5


def _death_save_near_me(world: Any, me: int, ev: Any) -> bool:
    return ev.against == "death" and distance_between(world, me, ev.actor) <= 10


def _revived_near_me(world: Any, me: int, ev: Any) -> bool:
    """"Regains consciousness after being reduced to 0 hit points."

    `resolve._revive` ends the `dropped` hold, and `Effects.end` announces
    a `ConditionEnded` per condition it carried -- so the moment is
    `Condition.UNCONSCIOUS` ending with `why == "healed"`. The `why`
    narrows it to the revival: waking from a sleep power is the same
    condition ending and is not what this card pays for.
    """
    return (
        ev.condition is Condition.UNCONSCIOUS
        and ev.why == "healed"
        and team(world, ev.target) == team(world, me)
        and distance_between(world, me, ev.target) <= 10
    )


def _ally_takes_damage(world: Any, me: int, ev: Any) -> bool:
    return (
        ev.target != me
        and team(world, ev.target) == team(world, me)
        and distance_between(world, me, ev.target) <= 5
    )


_granted("f1362", "f1362b")


@power("f1362b", level=1, cls="", usage=ENCOUNTER, action=FREE,
       reach=PERSONAL, target=NO_TARGET, keywords=DIVINE,
       group=CHANNEL_DIVINITY,
       trigger="you use a magic item's daily power",
       on=Trigger(PowerResolved, _item_daily, "you use an item's daily power"))
def f1362b(c: Cast) -> None:
    """Declared on `PowerResolved` rather than `PowerUsed`, and that is the
    whole of the row's correctness: `Cast.used` announces `PowerUsed`
    *above* `powers.note_use`, so a use handed back there is spent again a
    line later. `PowerResolved` is the first moment the expenditure has
    actually happened."""
    if c.roll("1d20") >= 10:
        c.restore_use(c.trigger.power, on=c.me)


_granted("f1364", "f1364b")


@power("f1364b", level=1, cls="", usage=ENCOUNTER,
       action=ActionType.IMMEDIATE_REACTION, reach=Ranged(10),
       target=ONE_CREATURE, keywords=[Keyword.DIVINE, Keyword.RADIANT],
       group=CHANNEL_DIVINITY,
       trigger="an enemy drops your ally or damages your unconscious ally",
       on=(
           Trigger(Dropped, _ally_dropped_by_enemy, "an enemy drops an ally"),
           Trigger(DamageRolled, _hurt_my_unconscious_ally,
                   "an enemy damages your unconscious ally"),
       ))
def f1364b(c: Cast) -> None:
    """Both printed halves are declared. `Dropped` carries `source`, so the
    triggering enemy is nameable from the first; the second is asked of
    `DamageRolled`, whose `source` is the same field."""
    c.flat(5 + c.level // 2, dtype=DamageType.RADIANT, on=c.trigger.source)


_granted("f1374", "f1374b")


@power("f1374b", level=1, cls="", usage=ENCOUNTER, action=FREE,
       reach=PERSONAL, target=NO_TARGET, keywords=DIVINE,
       group=CHANNEL_DIVINITY,
       trigger="you make a skill check and dislike the result",
       on=Trigger(SkillCheck, _my_check, "you make a skill check"))
def f1374b(c: Cast) -> None:
    """`SkillCheck` is a `Decision`, so the die is down but the outcome is
    not yet acted on -- which is exactly where `c.boost_check` belongs."""
    c.boost_check(c.wis_mod)


_granted("f1375", "f1375b")


@power("f1375b", level=1, cls="", usage=ENCOUNTER, action=MINOR,
       reach=CloseBurst(10), target=ONE_ALLY, keywords=DIVINE_HEAL,
       group=CHANNEL_DIVINITY)
def f1375b(c: Cast) -> None:
    """"Can spend a healing surge" -- theirs, so `c.may` asks them."""
    if c.may("spend a healing surge", who=c.target):
        c.surge(on=c.target)
    for defence in DEFENCES:
        c.bonus(defence, 2, on=c.target, until=When.EONT, kind="power")


_granted("f1376", "f1376b")


#: See `general_c._KNOWLEDGE`: the five skills the card means by the word.
_KNOWLEDGE = ("arcana", "dungeoneering", "history", "nature", "religion")


@power("f1376b", level=1, cls="", usage=ENCOUNTER, action=FREE,
       reach=PERSONAL, target=SELF, keywords=DIVINE, group=CHANNEL_DIVINITY)
def f1376b(c: Cast) -> None:
    """Two rolls and the higher on every knowledge check, until the end of
    your next turn.

    **"Two rolls on a knowledge check. Nothing in a fight turns on one" was
    the whole reason and it is false** -- see `f617b`, and #691 for the
    census. A fight rolls these.

    **A watch, not a modifier**, because the clause is about *how* a later
    roll is made rather than what it adds, and the rolls it applies to have
    not happened yet. `c.reroll_check(keep="best")` is "roll twice and use
    the higher result" exactly: the second die is rolled and the better of
    the two is kept, which is the same arithmetic as rolling two at once.
    The subscription expires with the effect, so the clock is the duration
    and nothing has to remember it.

    `ev=` is required here and is the whole reason `c.reroll_check` takes it
    -- a watch handler closes over this row's `Cast`, whose `trigger` is not
    the roll being watched.

    The default `Window.AFTER` is right and not an oversight:
    `c.boost_check`'s own note records that "`skills.check` builds its result
    from the event **after** the bus has finished with it", so a row answering
    in the after-window still decides what the check came to."""
    def twice(ev: Any) -> None:
        if getattr(ev, "skill", "") in _KNOWLEDGE:
            c.reroll_check(keep="best", ev=ev)

    c.watch(SkillCheck, twice, until=When.EONT)


_granted("f1377", "f1377b")


@power("f1377b", level=1, cls="", usage=ENCOUNTER, action=MINOR,
       reach=Ranged(5), target=ONE_CREATURE, keywords=DIVINE,
       group=CHANNEL_DIVINITY)
def f1377b(c: Cast) -> None:
    """"The next attack that hits the target" is a one-shot watcher rather
    than `c.vulnerable`: vulnerability is a standing property and would pay
    out on every blow, and the dice are rolled when the blow lands rather
    than now."""
    victim = c.target
    if victim is None:
        return

    def on_hit(ev: Any) -> None:
        if ev.target == victim:
            c.flat(c.roll("1d6"), on=victim)

    c.watch(Hit, on_hit, on=c.me, until=When.EONT, once=True,
            label=f"{c.ref} mark")


_granted("f1378", "f1378b")


@power("f1378b", level=1, cls="", usage=ENCOUNTER, action=MINOR,
       reach=CloseBurst(5), target=YOU_AND_EACH_ALLY,
       keywords=[Keyword.DIVINE, Keyword.RADIANT], group=CHANNEL_DIVINITY,
       )
def f1378b(c: Cast) -> None:
    """Each ally rerolls a 1 or a 2 on a radiant power's damage dice.

    **Writable, and the first pass mis-pointed it.** "A radiant attack
    power" is a *keyword*, which `c.reroll_ones(keyword=)` scopes directly
    -- unlike `f3122`'s axe, which is a weapon group and has no scope yet.

    `below=3` is the printed "a 1 or a 2". Laid on each target rather than
    on the caster, because the card hands it to the allies too, and until
    the end of the caster's next turn.

    Not `c.reroll_damage`, which rolls the whole expression twice and keeps
    the higher -- a different and stronger rule that six rows in this family
    were marked for by mistake.

    The light is scenery: it lights squares and changes nothing a row reads.
    """
    for friend in [c.me, *c.within(5, side="ally")]:
        c.reroll_ones(below=3, keyword=Keyword.RADIANT, on=friend,
                      until=When.EONT)
_granted("f1379", "f1379b")


@power("f1379b", level=1, cls="", usage=ENCOUNTER, action=MINOR,
       reach=CloseBurst(1), target=YOU_AND_EACH_ALLY, keywords=DIVINE,
       group=CHANNEL_DIVINITY)
def f1379b(c: Cast) -> None:
    """"You and each ally in the burst": the ally pool already holds the
    caster, so there is no separate `c.first` line for yourself."""
    for defence in DEFENCES:
        c.bonus(defence, 2, on=c.target, until=When.SONT, kind="power")


_granted("f1385", "f1385b")


@power("f1385b", level=1, cls="", usage=ENCOUNTER, action=FREE,
       reach=CloseBurst(5), target=ONE_ALLY, keywords=DIVINE,
       group=CHANNEL_DIVINITY,
       trigger="a healing power restores an ally to maximum hit points",
       on=Trigger(Healed, _overheals_my_ally, "an ally is healed to full"))
def f1385b(c: Cast) -> None:
    """The surplus is only knowable *before* the hit points go on, and
    `resolve.heal` announces `Healed` exactly there -- `ev.hp` is the total
    before and `ev.amount` the offer, so the overflow is arithmetic. A
    moment later the event has been rewritten to what actually landed and
    the surplus is gone."""
    ev = c.trigger
    health = c.world.get(ev.target, Health)
    if health is None:
        return
    excess = ev.amount - (health.max_hp - ev.hp)
    if excess > 0:
        c.temp_hp(excess, on=ev.target)


_granted("f1386", "f1386b")


@power("f1386b", level=1, cls="", usage=ENCOUNTER, action=MINOR,
       reach=Ranged(5), target=NO_TARGET,
       keywords=[Keyword.DIVINE, Keyword.HEALING, Keyword.IMPLEMENT,
                 Keyword.ZONE],
       group=CHANNEL_DIVINITY)
def f1386b(c: Cast) -> None:
    """One square of zone, placed where it does most good: an unoccupied
    square within 5 with the most allies standing beside it, since an ally
    has to step in and end its turn there. The payout is a `TurnEnd`
    watcher because nothing else announces "ends its turn within"."""
    c.spend_surge(on=c.me)
    value = c.surge_value()
    here = c.here
    free = [sq for sq in spread({here}, 5) if not c.in_squares([sq])]
    spot = max(
        free,
        key=lambda sq: len(c.in_squares(spread({sq}, 1), side="ally")),
        default=here,
    )
    c.zone([spot], label=c.ref, until=When.EONT)

    def on_turn_end(ev: Any) -> None:
        if ev.actor in c.in_squares([spot], side="ally"):
            c.heal(value, on=ev.actor)

    c.watch(TurnEnd, on_turn_end, on=c.me, until=When.EONT,
            label=f"{c.ref} light")


_granted("f1401", "f1401b")


@power("f1401b", level=1, cls="", usage=ENCOUNTER, action=FREE,
       reach=PERSONAL, target=SELF, keywords=DIVINE, group=CHANNEL_DIVINITY,
       trigger="you hit an enemy with a melee attack",
       on=Trigger(Hit, _my_melee_hit, "you hit with a melee attack", creature=True))
def f1401b(c: Cast) -> None:
    c.temp_hp(5, on=c.me)
    c.bonus("skill:athletics", 5, on=c.me, until=When.EONT, kind="power")


_granted("f1403", "f1403b")


@power("f1403b", level=1, cls="", usage=ENCOUNTER, action=FREE,
       reach=CloseBurst(2), target=YOU_OR_ONE_ALLY,
       keywords=[Keyword.DIVINE, Keyword.FIRE], group=CHANNEL_DIVINITY,
       trigger="you miss an enemy with a melee or ranged attack",
       on=Trigger(Miss, _my_miss, "you miss with a melee or ranged attack", creature=True))
def f1403b(c: Cast) -> None:
    """"You or one ally", so the caster is the answer when the burst is
    empty. The extra damage is fire and carries its own type, so it meets
    a fire resistance the target has and the target's own damage does
    not."""
    who = c.target if c.target is not None else c.me
    c.bonus(WILL, 2, on=who, until=When.EONT)
    c.bonus("damage", 2, on=who, until=When.EONT, dtype=DamageType.FIRE)


_granted("f1407", "f1407b")


@power("f1407b", level=1, cls="", usage=ENCOUNTER, action=MINOR,
       reach=CloseBurst(3), target=YOU_AND_EACH_ALLY, keywords=DIVINE,
       group=CHANNEL_DIVINITY)
def f1407b(c: Cast) -> None:
    """The narrowing to a charm, fear or psychic effect plays now. Those
    are keywords on the row that laid the hold rather than conditions on
    the hold itself, and an effect's label is that row's ref -- so
    `keywords_of` picks the right hold and `c.save(against=)` rolls
    against it by label."""
    who = c.target
    if who is not None and _save_against(
        c, who, Keyword.CHARM, Keyword.FEAR, Keyword.PSYCHIC
    ):
        c.temp_hp(c.cha_mod, on=who)


_granted("f1409", "f1409b")


@power("f1409b", level=1, cls="", usage=ENCOUNTER,
       action=ActionType.IMMEDIATE_REACTION, reach=CloseBurst(10),
       target=ONE_ALLY, keywords=DIVINE, group=CHANNEL_DIVINITY,
       trigger="an enemy damages you",
       on=Trigger(DamageRolled, _enemy_damages_me, "an enemy damages you"))
def f1409b(c: Cast) -> None:
    c.temp_hp(5, on=c.target)


_granted("f1413", "f1413b")


@power("f1413b", level=1, cls="", usage=ENCOUNTER, action=STANDARD,
       reach=CloseBurst(3), target=EACH_ALLY, keywords=DIVINE,
       group=CHANNEL_DIVINITY)
def f1413b(c: Cast) -> None:
    c.cure(Condition.MARKED, on=c.target)
    c.shift(1, who=c.target)


_granted("f1414", "f1414b")


@power("f1414b", level=1, cls="", usage=ENCOUNTER, action=STANDARD,
       reach=CloseBlast(3), target=ONE_CREATURE,
       keywords=[Keyword.CHARM, Keyword.DIVINE, Keyword.IMPLEMENT],
       group=CHANNEL_DIVINITY, attack=Attack(Ability.WIS, vs=WILL))
def f1414b(c: Cast) -> None:
    """The card itself omits the one-per-encounter line that every other
    card in this batch prints, but its parent calls it a `cf:avenger-f2`
    power, so it draws on the same budget and carries the group.

    Undead only, so the blast is declared over one creature and the row
    passes over anything else."""
    if not c.is_kind("undead"):
        return
    if c.strike():
        c.condition(Condition.DOMINATED, until=When.EONT)


_granted("f1425", "f1425b")


@power("f1425b", level=1, cls="", usage=ENCOUNTER,
       action=ActionType.IMMEDIATE_INTERRUPT, reach=PERSONAL,
       target=NO_TARGET, keywords=DIVINE, group=CHANNEL_DIVINITY,
       trigger="you are hit by an attack that deals elemental damage",
       on=Trigger(Hit, _elemental_hit_on_me,
                  "you are hit by an elemental attack"))
def f1425b(c: Cast) -> None:
    """The damage type is read off the attacking power's keywords: `Hit`
    is announced before the damage is rolled, so there is no `dtype` on
    the event to ask."""
    pick = c.choose(list(ELEMENTS), "resist which type")
    if pick is not None:
        c.resist(5, pick, on=c.me, until=When.EONT)


_granted("f1427", "f1427b")


@power("f1427b", level=1, cls="", usage=ENCOUNTER, action=MINOR,
       reach=Melee(1), target=ONE_ALLY, keywords=DIVINE,
       group=CHANNEL_DIVINITY)
def f1427b(c: Cast) -> None:
    """"From the target to yourself or vice versa": theirs first, because
    that is what the card is for. `c.transfer` rebuilds the hold rather
    than ending it and writing a fresh one, which is why the save it is
    still owed survives the move."""
    if c.target is None:
        return
    theirs = [e for e in c.world.effects.of(c.target) if e.when is When.SAVE_ENDS]
    if theirs:
        c.transfer(theirs[0], to=c.me)
        return
    mine = [e for e in c.world.effects.of(c.me) if e.when is When.SAVE_ENDS]
    if mine:
        c.transfer(mine[0], to=c.target)


_granted("f1430", "f1430b")


@power("f1430b", level=1, cls="", usage=ENCOUNTER, action=MINOR,
       reach=CloseBurst(1), target=YOU_AND_EACH_ALLY, keywords=DIVINE,
       group=CHANNEL_DIVINITY)
def f1430b(c: Cast) -> None:
    c.conceal(on=c.target, until=When.EONT)


_granted("f1432", "f1432b")


@power("f1432b", level=1, cls="", usage=ENCOUNTER, action=MINOR,
       reach=Melee(1), target=ONE_CREATURE, keywords=DIVINE,
       group=CHANNEL_DIVINITY)
def f1432b(c: Cast) -> None:
    """Bloodied only, and the kill is the creature's remaining hit points
    taken as untyped damage rather than a separate verb, so everything
    that watches a creature going down still fires.

    The "otherwise" clause is the group budget handed back, and it is two
    verbs rather than the one nothing provides: `dsl._group_spent` asks
    whether any sibling has been used, so `c.restore_use` on this row
    clears the block, and `c.forbid` then keeps *this* row spent. The use
    is noted above the body in `dsl.use`, so there is something to hand
    back by the time this runs."""
    if c.target is None or not c.bloodied():
        return
    health = c.world.get(c.target, Health)
    if health is not None and 0 < health.hp <= 5 + c.level // 2:
        c.flat(health.hp, on=c.target)
        return
    if c.restore_use(c.ref, on=c.me):
        c.forbid(c.ref, on=c.me, until=When.ENCOUNTER)


_granted("f1435", "f1435b")


@power("f1435b", level=1, cls="", usage=ENCOUNTER, action=MINOR,
       reach=CloseBurst(2), target=EACH_ENEMY, keywords=DIVINE,
       group=CHANNEL_DIVINITY)
def f1435b(c: Cast) -> None:
    """"You and each enemy in the burst", and the two halves are different
    conditions, so the enemy pool is declared and the caster's own
    immobilisation is the once-per-power line."""
    if c.first:
        c.immobilized(on=c.me, until=When.EONT)
    if c.target is not None:
        c.slowed(on=c.target, until=When.EONT)


_granted("f1437", "f1437b")


@power("f1437b", level=1, cls="", usage=ENCOUNTER,
       action=ActionType.IMMEDIATE_REACTION, reach=Ranged(5),
       target=ONE_CREATURE, keywords=DIVINE, group=CHANNEL_DIVINITY,
       trigger="a creature within 5 squares makes a saving throw",
       on=Trigger(SavingThrow, _save_near_me, "a creature makes a save"))
def f1437b(c: Cast) -> None:
    """Both branches are printed and both are laid on the triggering
    creature, not on `c.target` -- the card says "the triggering creature"
    and the burst would otherwise pick somebody else."""
    who = c.trigger.actor
    if c.trigger.saved:
        c.bonus("save", 2, on=who, until=When.ENCOUNTER, once=True)
    else:
        c.penalty("save", 2, on=who, until=When.ENCOUNTER, once=True)


_granted("f1439", "f1439b")


@power("f1439b", level=1, cls="", usage=ENCOUNTER, action=MINOR,
       reach=CloseBurst(5), target=EACH_ALLY, keywords=DIVINE,
       group=CHANNEL_DIVINITY)
def f1439b(c: Cast) -> None:
    """Both halves of the printed choice, and the ally is only offered the
    one it could actually take -- a target holding neither a grab nor one
    of the three effects has nothing to choose between.

    The three named effects are picked by asking whether the ally is
    actually carrying one of those conditions, not by `c.save(against=)`:
    that matches a fragment of the hold's *label*, which is the ref of
    whatever laid it, so the condition's own word never appears there."""
    who = c.target
    if who is None:
        return
    wanted = (Condition.IMMOBILIZED, Condition.RESTRAINED, Condition.SLOWED)
    offered = []
    if c.grabbed_by(on=who):
        offered.append("escape")
    if any(c.is_(cond, on=who) for cond in wanted):
        offered.append("save")
    picked = offered[0] if len(offered) == 1 else (
        c.choose(offered, f"{c.ref}: which one") if offered else None
    )
    if picked == "escape":
        c.escape(on=who)
    elif picked == "save":
        c.save(on=who)


_granted("f1441", "f1441b")


@power("f1441b", level=1, cls="", usage=ENCOUNTER, action=FREE,
       reach=CloseBurst(10), target=NO_TARGET, keywords=DIVINE,
       group=CHANNEL_DIVINITY,
       trigger="you or an ally within 10 squares regains consciousness",
       on=Trigger(ConditionEnded, _revived_near_me,
                  "somebody regains consciousness"))
def f1441b(c: Cast) -> None:
    """The moment does exist: `resolve._revive` ends the `dropped` hold
    and `Effects.end` announces every condition it took off, so the
    unconscious condition ending with `why == "healed"` is the printed
    sentence. `f609` is marked for the same read.

    `NO_TARGET`: the card aims at the triggering character, which the
    burst would not pick."""
    who = c.trigger.target
    c.bonus("attack", 2, on=who, until=When.EOTNT, kind="power")
    c.bonus("save", 2, on=who, until=When.EOTNT, kind="power")
    for defence in DEFENCES:
        c.bonus(defence, 2, on=who, until=When.EOTNT, kind="power")


_granted("f1444", "f1444b")


@power("f1444b", level=1, cls="", usage=ENCOUNTER, action=FREE,
       reach=Ranged(5), target=YOU_OR_ONE_ALLY, keywords=DIVINE,
       group=CHANNEL_DIVINITY, out_of_combat=True)
def f1444b(c: Cast) -> None:
    """Rerolls a knowledge check. A check, not a fight."""


_granted("f1446", "f1446b")


@power("f1446b", level=1, cls="", usage=ENCOUNTER,
       action=ActionType.IMMEDIATE_INTERRUPT, reach=Ranged(10),
       target=ONE_CREATURE, keywords=DIVINE, group=CHANNEL_DIVINITY,
       trigger="a creature within 10 squares makes a death saving throw",
       on=Trigger(SavingThrow, _death_save_near_me, "a death saving throw"))
def f1446b(c: Cast) -> None:
    """`turns.py` rolls the death save with `against="death"`, which is the
    only thing that tells one apart from an ordinary save. The bonus is
    applied the way `f600b` applies one -- the die is already down when the
    event is announced, so it is rerolled with the bonus on."""
    c.reroll_save(bonus=10)


_granted("f1448", "f1448b")


@power("f1448b", level=1, cls="", usage=ENCOUNTER,
       action=ActionType.IMMEDIATE_INTERRUPT, reach=Ranged(5),
       target=ONE_ALLY, keywords=DIVINE, group=CHANNEL_DIVINITY,
       trigger="an ally within 5 squares takes damage",
       on=Trigger(DamageRolled, _ally_takes_damage, "an ally takes damage"))
def f1448b(c: Cast) -> None:
    """`DamageRolled` is the interrupt window: the number exists and has
    not landed. "Can't be reduced in any way" is `unpreventable=True`: a
    plain `c.flat` still meets resistance."""
    c.reduce(5, c.trigger)
    c.flat(5, on=c.me, unpreventable=True)



_granted("f1450", "f1450b")


def _my_worse_reroll(world: World, me: int, ev: Any) -> bool:
    """A reroll of mine that came out lower than the roll it replaced.

    The printed trigger is "you use a power that gives you a reroll, and
    the reroll is lower than the original roll" -- so it narrows on neither
    a ref nor a kind of roll, which is why it reads `Rerolled` bare where
    the racial-power feats use `rerolled_by`. `die` and not `new`: a power that
    keeps the better of two never counts the lower one. The faces are compared, not
    the totals: a total carries modifiers the card does not mention, and
    `f217`'s +2 would make a worse die look like a better roll. #496.
    """
    return (
        getattr(ev, "actor", None) == me
        and getattr(ev, "die", 0) < getattr(ev, "old", 0)
    )


@power("f1450b", level=1, cls="", usage=ENCOUNTER, action=FREE,
       reach=PERSONAL, target=SELF, keywords=DIVINE, group=CHANNEL_DIVINITY,
       trigger="a reroll of yours comes out lower than the original roll",
       on=Trigger(Rerolled, _my_worse_reroll,
                  "your reroll came out lower"))
def f1450b(c: Cast) -> None:
    """Hands back the use of whatever power granted the reroll.

    `ev.by` is the ref of that power, which is why `Rerolled` carries it:
    the card says "the power that gave you the reroll" and the row has no
    other way to know which one that was. #496.
    """
    c.restore_use(str(getattr(c.trigger, "by", "")), on=c.me)


_granted("f1452", "f1452b")


# -- the standalone feats ---------------------------------------------------


@power("f1366", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f1366(c: Cast) -> None:
    """Adds an option to a hybrid class entry, and the marker it used to
    carry named `chargen.BUILDS`, which exists now and was never the gap:
    the whole printed benefit is a choice made while the character is
    built. Nothing happens in a fight, so the row is deliberately inert
    rather than unfinished."""


def _daily_hit(me: int):  # noqa: ANN202
    def when(ev: Any) -> bool:
        return ev.attacker == me and _usage(ev.power) is Usage.DAILY

    return when


@power("f1367", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1367(c: Cast) -> None:
    """"Saving throws against ongoing damage" is a real narrowing here and
    not a guess: `Cast.save` hands the modifier lookup a context carrying
    `ongoing`, so the penalty can ask."""
    me = c.me
    daily = _daily_hit(me)

    def on_hit(ev: Any) -> None:
        if daily(ev):
            c.penalty("save", 2, on=ev.target, until=When.ENCOUNTER,
                      when=lambda ctx: bool(ctx.get("ongoing")))

    c.watch(Hit, on_hit, on=me, until=When.ENCOUNTER)


@power("f1368", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1368(c: Cast) -> None:
    me = c.me
    daily = _daily_hit(me)

    def on_hit(ev: Any) -> None:
        if daily(ev):
            c.penalty(WILL, 2, on=ev.target, until=When.ENCOUNTER)

    c.watch(Hit, on_hit, on=me, until=When.ENCOUNTER)


@power("f1369", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1369(c: Cast) -> None:
    """"Against you" only, which the attack context answers through its
    target. The fear keyword is flavour with nothing reading it here."""
    me = c.me
    daily = _daily_hit(me)

    def on_hit(ev: Any) -> None:
        if daily(ev):
            c.penalty("attack", 1, on=ev.target, until=When.ENCOUNTER,
                      when=lambda ctx: ctx.get("target") == me)

    c.watch(Hit, on_hit, on=me, until=When.ENCOUNTER)


@power("f1371", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f1371(c: Cast) -> None:
    """Knowing two arcane utility powers of each level and choosing between
    them after an extended rest. The card says in so many words that it
    changes nothing about how many are usable in a day, so the benefit is
    entirely which rows the chassis is built with -- inert in a fight, not
    waiting on `chargen.BUILDS`, which exists."""


@power("f1372", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1372(c: Cast) -> None:
    """A trait with a watcher rather than a declared trigger: the damage
    bonus stands all fight and only the attack half waits on a point."""
    me = c.me
    necrotic = lambda ctx: Keyword.NECROTIC in _keywords(ctx.get("power", ""))  # noqa: E731
    c.bonus("damage", 1, on=me, until=When.ENCOUNTER, kind="feat",
            when=necrotic)

    def on_point(ev: Any) -> None:
        if ev.actor == me:
            c.bonus("attack", 1, on=me, until=When.EONT, kind="feat",
                    when=necrotic)

    c.watch(ActionPointSpent, on_point, on=me, until=When.ENCOUNTER)


@power("f1383", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f1383(c: Cast) -> None:
    """Relays telepathy between allies. Communication, not a fight."""


@power("f1387", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f1387(c: Cast) -> None:
    """Two rolls on Perception, sensing magic, and a list of rituals."""


@power("f1388", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1388(c: Cast) -> None:
    """Declared on `Moved` and not on `MoveStart`: the square this row
    steps into is the one the enemy just left, and only `Moved` carries
    `from_`. Adjacency is asked of that square rather than of where the
    enemy now stands, which is the whole point of the printed line."""
    me = c.me

    def on_move(ev: Any) -> None:
        if getattr(ev, "kind_", "") != "shift" or ev.actor == me:
            return
        if team(c.world, ev.actor) == team(c.world, me):
            return
        if not has_combat_advantage(c.world, me, ev.actor):
            return
        if ev.from_ in spread({c.here}, 1):
            c.shift(1, to=ev.from_)

    c.watch(Moved, on_move, on=me, until=When.ENCOUNTER, action=ActionType.FREE)


@power("f1389", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1389(c: Cast) -> None:
    """"As if you had" another feat now reaches the spec as `f30` rather
    than as a printed name, so the clause is one `c.grant_row`: the ref
    lands in `Powers.known`, which is what "you are considered to have
    it" reads. `f30` carries markers of its own and is refused in play
    until they clear; handing it over is still the printed sentence, the
    way `f1423` hands over a marked class feature. The two rituals in the
    last line are not a fight.

    Armed once, so a mount taken later in the fight does not get the
    bonus; the printed line is a standing property of the pair."""
    c.grant_row("f30", on=c.me, until=When.ENCOUNTER)
    for beast in [c.mount(), *c.companions()]:
        if beast is None:
            continue
        if not c.is_kind("natural", on=beast) and not c.is_kind("beast", on=beast):
            continue
        c.bonus("speed", 2, on=beast, until=When.ENCOUNTER, kind="feat")
        c.bonus(AC, 1, on=beast, until=When.ENCOUNTER, kind="feat")


@power("f1390", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1390(c: Cast) -> None:
    """*"Whenever you use a healing power on an ally or use Heal to allow
    an ally to spend his or her second wind, that ally can also make a
    saving throw."*

    The healing-power half plays off `Healed`, whose `source` is the
    healer.

    **The Heal-check half was dropped and is written now.** Its reason was
    exact: *"`SecondWind` says that a second wind happened, but nothing
    says a Heal check is what allowed it, and paying on every ally's own
    second wind is a different feat."* That is still the right distinction
    -- the card pays for **your** Heal check, not for an ally taking its
    own second wind -- and `actions._first_aid` is what made it askable:
    it rolls the check with `purpose="second wind"`, which `skills.check`
    stamps on the event. So the gate is the purpose, and an ally's own
    second wind still pays nothing because no Heal check of mine preceded
    it.

    Gated on `success` as well, since a failed check allows no second wind
    and so allows nothing to ride on it."""
    me = c.me

    def on_heal(ev: Any) -> None:
        if (
            ev.source == me
            and ev.target != me
            and team(c.world, ev.target) == team(c.world, me)
        ):
            c.save(on=ev.target)

    def on_first_aid(ev: SkillCheck) -> None:
        if (
            getattr(ev, "actor", None) != me
            or getattr(ev, "skill", "") != "heal"
            or getattr(ev, "purpose", "") != "second wind"
            or not getattr(ev, "success", False)
        ):
            return
        subject = getattr(ev, "target", None)
        if subject is not None and subject != me:
            c.save(on=subject)

    c.watch(Healed, on_heal, on=me, until=When.ENCOUNTER)
    c.watch(SkillCheck, on_first_aid, on=me, until=When.ENCOUNTER,
            label=f"{c.ref} first aid")


@power("f1391", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f1391(c: Cast) -> None:
    """Healing during a short rest. A rest is between fights."""


@power("f1392", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f1392(c: Cast) -> None:
    """Rituals and alchemy. A workshop, not a fight."""


@power("f1393", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1393(c: Cast) -> None:
    """One extra square on every shift and every teleport a power grants.

    The plainest of the eight rows `c.extend_every` was built for -- two
    clauses, no gate on either, and the card's "whenever **one of your
    powers** lets you" is the verb's own scope rather than a condition:
    the squares are read inside `c.shift` and `c.teleport`, which are
    only ever reached from a row's body.

    **Two calls, not one.** The two kinds do not pool -- a shift is
    lengthened by the shift clause and nothing else -- which is the
    distinction the old `any_of` symbol could not draw and the reason it
    sat on this row rather than being written around.

    The ritual clause has no combat meaning. It takes no marker: the
    `narrative=` vocabulary is `skill:` only, and `f1394` below shows the
    shape for a card that is *entirely* out of combat, which this is
    not."""
    c.extend_every("shift", 1)
    c.extend_every("teleport", 1)


@power("f1394", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f1394(c: Cast) -> None:
    """Languages, a Diplomacy bonus, rituals and scribing."""


@power("f1395", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1395(c: Cast) -> None:
    """"Before or after" the opportunity attack, and after is the half an
    event can answer -- so both outcomes are watched, since a missed
    opportunity attack still buys the step. `opportunity` rides on `Hit`
    and `Miss` as a plain attribute, not a field."""
    me = c.me

    def on_swing(ev: Any) -> None:
        if ev.attacker == me and getattr(ev, "opportunity", False):
            c.shift(1)

    c.watch(Hit, on_swing, on=me, until=When.ENCOUNTER, waits=True)
    c.watch(Miss, on_swing, on=me, until=When.ENCOUNTER, waits=True)


@power("f1396", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1396(c: Cast) -> None:
    """"Whenever you make an attack and miss every target while hidden, you
    remain hidden" -- and the same sentence again for invisible, which is the
    same held state here (`c.hide` is `c.invisible` with a named watcher).

    **The seam this row said did not exist is `AttackDeclared`'s AFTER
    window.** It was marked `c.stay_hidden()`, a verb nobody will ever write:
    the clear sits below the loop that emits `Hit`/`Miss` and cannot move --
    being hidden grants combat advantage and a striker's extra damage asks for
    that live, at the moment of the hit -- so the fix is a window, not a call.
    A marker naming a verb that will never arrive is invisible to `todo.py`,
    which fires when a *named symbol* appears. #390, #446.

    The idiom is `m2304a5`'s, and the three watches are each load-bearing:
    who you were hidden from is taken BEFORE, while the answer is still the
    one the card means; `Hit` clears the flag so "miss **every** target" is
    what is tested rather than "missed the last one"; AFTER is the first
    moment past the clear.

    The ritual clause has no combat meaning and needs no marker: the row is
    not `out_of_combat`, because the half above is a fight rule."""
    from combat_engine.engine.query import alive, hidden_from
    from combat_engine.engine.types import Window

    me = c.me
    was: list[int] = []
    missed = [False]

    def before(ev: AttackDeclared) -> None:
        if ev.attacker != me:
            return
        was[:] = list(hidden_from(c.world, me))
        missed[0] = True

    def landed(ev: Hit) -> None:
        if ev.attacker == me:
            missed[0] = False

    def after(ev: AttackDeclared) -> None:
        if ev.attacker != me or not missed[0]:
            return
        for watcher in was:
            if alive(c.world, watcher):
                c.hide(from_=watcher, until=When.ENCOUNTER)

    c.watch(AttackDeclared, before, until=When.ENCOUNTER, window=Window.BEFORE,
            on=me, label=f"{c.ref} sighting")
    c.watch(Hit, landed, until=When.ENCOUNTER, on=me, label=f"{c.ref} hit")
    c.watch(AttackDeclared, after, until=When.ENCOUNTER, window=Window.AFTER,
            on=me, label=c.ref)


@power("f1397", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1397(c: Cast) -> None:
    """The flying half is gated on `c.moving_as`, which is the live
    question -- `Movement.modes` would only say the character *could*
    fly."""
    me = c.me
    c.bonus("speed", 1, on=me, until=When.ENCOUNTER,
            when=lambda ctx: c.moving_as("fly", on=me))

    def on_hit(ev: Any) -> None:
        if ev.attacker != me:
            return
        words = _keywords(ev.power)
        if Keyword.THUNDER in words or Keyword.LIGHTNING in words:
            c.slide(1, on=ev.target)

    c.watch(Hit, on_hit, on=me, until=When.ENCOUNTER, waits=True)


@power("f1398", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
)
def f1398(c: Cast) -> None:
    """The mark half is written; raising every defence bonus is not.

    **`todo` to `dropped`, because one of the two clauses plays now.** The
    old note said the mark's -2 "is a constant in `conditions.Rules` rather
    than a modifier a row can reach" -- it was in `resolve._mark_penalty`,
    and it is read off the marker now through `query.granted_amount`, so
    "a -3 penalty ... instead of the normal -2" is the number said once.

    No gate: this card asks nothing of the holder, unlike `f2411`'s grip
    and `f2456`'s racial hold.

    Still missing, and it is the other printed sentence: *"whenever one of
    your powers grants a bonus to a defence, increase that bonus by 1"* --
    editing a modifier **somebody else laid**, which `c.change_amount`
    cannot do because it names a mechanic rather than an effect. The ritual
    line is out of the fight.

    **Re-pointed off `c.amplify_bonus()`, which two other rows have
    stopped needing (#715).** Both of those name **one** leg each, and the
    answer for them is for that leg to read a raise -- `c.amount_for`, the
    shape `f790` already uses. This card names no leg: it is *every*
    defence bonus from *any* of the character's rows, most of them bodies
    nobody has written yet, so there is nothing to teach to read a raise.
    A different mechanism and now a different symbol.

    ## Written

    `c.raise_defence_bonus()` is that mechanism: laid on the holder, read
    inside `c.bonus` at the moment a defence bonus is laid, so it reaches
    every row without any of them asking. No gate and no `when=`, because
    the card narrows nothing -- *any* of your powers, *any* defence.
    `#1503`.

    The one limit, from the verb's own note: a raise does not reach a
    bonus **already standing**. This is a trait, armed at the start of the
    fight before any power has granted anything, so it does not notice.
    """
    c.change_amount(MARK_KEY, 3, on=c.me, until=When.ENCOUNTER)
    c.raise_defence_bonus(1, on=c.me, until=When.ENCOUNTER)


@power("f1402", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1402(c: Cast) -> None:
    """"Until you move" is held as a flag the gate reads rather than an
    effect something has to end: `Moved` sets it and `TurnStart` clears
    it, so the bonus is live from the top of the turn until the first
    step and comes back next turn without being re-laid."""
    me = c.me
    moved = {"yes": False}

    def on_move(ev: Any) -> None:
        if ev.actor == me:
            moved["yes"] = True

    def on_turn(ev: Any) -> None:
        if ev.actor == me:
            moved["yes"] = False

    c.watch(Moved, on_move, on=me, until=When.ENCOUNTER)
    c.watch(TurnStart, on_turn, on=me, until=When.ENCOUNTER)
    c.bonus(
        "attack", 1, on=me, until=When.ENCOUNTER, kind="feat",
        when=lambda ctx: not moved["yes"] and struck_with(
            c.world, me, ctx, "axe", "hammer"),
    )


@power("f1405", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1405(c: Cast) -> None:
    c.resist(5 + c.level // 2, DamageType.PSYCHIC, on=c.me,
             until=When.ENCOUNTER)


@power("f1406", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
)
def f1406(c: Cast) -> None:
    """A minor-action escape, and neither combat advantage nor an attack
    penalty while squeezing.

    The two squeezing clauses are one `c.waive` now. It replaces the
    hand-rolled `c.no_advantage` gate as well as supplying the half that was
    dropped -- the waiver says both in the place the rule is actually read,
    where the gate said one of them a layer later. #508.
    """
    me = c.me
    c.grant_action("escape", MINOR, on=me, until=When.ENCOUNTER)
    c.waive(Condition.SQUEEZING, "attack", "grants_ca", on=me)


def _used_racial(world, me: int, ev: Any) -> bool:  # noqa: ANN001
    """The two racial powers the gate's race pair hands out."""
    return ev.actor == me and ev.power in ("p2483", "p2484")


@power("f1408", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you use p2483 or p2484",
       on=Trigger(PowerUsed, _used_racial, "you use that racial power"))
def f1408(c: Cast) -> None:
    """The gate's race is the pair `r27` and `r30`, whose racial powers
    are `p2483` and `p2484` -- both declared. "Until the racial power
    ends" is the end of the encounter: that is how long each of the two
    holds its own effects."""
    for skill in ("acrobatics", "athletics"):
        c.bonus(f"skill:{skill}", 5, on=c.me, until=When.ENCOUNTER,
                kind="feat")


@power("f1410", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you use p2483 or p2484",
       on=Trigger(PowerUsed, _used_racial, "you use that racial power"))
def f1410(c: Cast) -> None:
    """Same pair of refs as f1408. The 11th and 21st level steps are out
    of scope."""
    c.temp_hp(5, on=c.me)


#: Weapon training: proficiency and a +2 feat bonus to damage with a named
#: set. **Refs, never slugs.** `Gear.proficient_with` takes a
#: `weapon:<slug>` band and that is the wrong road here: `talenta boomerang`,
#: `talenta tangat` and `drow long knife` are all in `names.json` under their
#: `w` refs, so a slug in this file would be a printed name in tracked
#: source. `Gear.trained` is a set of refs and `Cast._trained_with` reads it,
#: so the grant is sayable without one. #506.
_TALENTA = ("w3670", "w3667", "w3666")
_XENDRIK = ("w3665", "w3671")


def _weapon_training(c: Cast, refs: tuple[str, ...]) -> None:
    """Proficiency with these, and +2 damage while one of them is in hand."""
    gear = c.world.get(c.me, Gear)
    if gear is None:
        return
    gear.trained = gear.trained | frozenset(refs)
    c.bonus("damage", 2, kind="feat", on=c.me, until=When.ENCOUNTER,
            when=lambda ctx: any(w.ref in refs for w in gear.held))


@power("f1411", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1411(c: Cast) -> None:
    """Proficiency and +2 damage with three weapons, named by ref.

    **The marker said the spec gives no ref to gate on, and that was never
    the obstacle.** `general_s.f3794` has been doing exactly this -- a +2
    feat damage bonus gated on `_holding_ref(c, "w3597", "w3602")` -- for
    another weapon-training card the whole time. The refs come off the
    `weapon` table; nothing has to be resolved out of the spec text.

    The prerequisite is a column `chargen.meets` enforces, not this row's
    business.
    """
    _weapon_training(c, _TALENTA)


@power("f1415", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1415(c: Cast) -> None:
    """Two weapons, the same shape as `f1411`."""
    _weapon_training(c, _XENDRIK)


@power("f1423", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1423(c: Cast) -> None:
    """Multiclass: a skill, an implement permission, and one use of
    another class's feature. The other two clauses are build-time, so
    the feature is the whole row -- and `cf:artificer-f2` is declared
    now, which makes it one `c.grant_row`.

    That feature carries a `todo` of its own and so is refused in play
    until it clears. Handing it over is still the printed sentence and
    still worth saying: the ref lands in `Powers.known`, which is what
    "you are considered to have the class feature" reads. The last line
    -- the infusion cannot be replenished -- is about a clause that
    feature has not got yet."""
    c.grant_row("cf:artificer-f2", on=c.me, until=When.ENCOUNTER)
