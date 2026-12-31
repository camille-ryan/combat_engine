"""Weapon-slot magic items, heroic tier: the second wave of blocks.

Nothing here declares a weapon. The ladder, the enhancement bonus, the
critical rider and the base-item restriction are columns in `game.db` and
are laid on by `engine/equipment.py`; what is written here is only the part
that needs a body.

Three judgements run through the whole file.

* **The damage context carries no weapon.** "While using this weapon" is
  therefore never a gate: the character is holding the item for as long as
  the property is armed, so every swing is treated as the item's. That
  over-applies only for a character wielding two weapons of which one is
  magical.
* **"Extra <type> damage" that rides on somebody else's attack roll has no
  type.** `c.bonus` adds a number to the blow and the blow keeps its own
  type; where a card names one, the clause is marked `c.bonus(dtype=)`
  rather than quietly typed or quietly dropped. Where the card instead
  deals a separate packet -- "the target *takes* 1d8 cold damage" -- it is
  `c.damage(dtype=...)` and there is nothing missing.
* **"When you hit an enemy with this weapon"** aims at `c.target`.
  `Triggers._at` sends a single-target enemy row triggered by your own
  `Hit` at the creature you hit, so no helper digs it back out of the
  event. Rows triggered by *somebody else's* event read the event directly,
  because `_at` would aim them at the attacker.

The item's own level is read off its header with `get(c.ref).level` for the
handful of cards printing "the weapon's level + 3" as an attack bonus. That
is the declared datum, not a hand-written number, and `Attack(printed=)` is
the wrong tool -- it takes the *character's* level back out again.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from combat_engine.content.features.builds import SWORDMAGE_F1_OPTIONS
from combat_engine.content.items.feet import _grabbing
from combat_engine.content.items.weapon import (
    by_this,
    recoloured,
    with_this,
)
from combat_engine.content.powers.monk.level_0 import FLURRIES
from combat_engine.content.powers.warden import in_any_form
from combat_engine.engine import (
    AC,
    AREA_OR_CLOSE,
    CHA,
    DAILY,
    DEX,
    EACH_ALLY,
    EACH_ENEMY,
    EACH_OTHER,
    ENCOUNTER,
    FORT,
    FREE,
    MINOR,
    MOVE,
    NO_TARGET,
    ONE_CREATURE,
    PERSONAL,
    REF,
    SELF,
    STANDARD,
    STR,
    WILL,
    ActionType,
    Attack,
    AttackDeclared,
    AttackRolled,
    Bloodied,
    Cast,
    CloseBlast,
    CloseBurst,
    Companion,
    Condition,
    ConditionApplied,
    Cover,
    DamageApplied,
    DamageRolled,
    DamageType,
    Defense,
    Dropped,
    Effect,
    EffectApplied,
    Forced,
    ForcedMove,
    Gear,
    Healed,
    Hit,
    Keyword,
    Melee,
    Miss,
    Mod,
    MoveStart,
    OpportunityWindow,
    Position,
    PowerResolved,
    PowerUsed,
    Ranged,
    Relation,
    SavingThrow,
    SecondWind,
    Size,
    SkillCheck,
    Target,
    Trigger,
    TurnEnd,
    TurnStart,
    UpTo,
    Usage,
    When,
    Window,
    World,
    ally_within,
    both,
    by_keyword,
    by_me,
    by_melee,
    by_opportunity,
    by_ranged,
    cursed_by_me,
    either,
    get,
    power,
    query,
    spread,
    targets_me,
)
from combat_engine.engine.components import Mods
from combat_engine.engine.dsl import keywords_of
from combat_engine.engine.query import types_in
from combat_engine.engine.triggers import beside_me
from combat_engine.engine.types import Light
from combat_engine.engine.zones import Zone
from combat_engine.weapons import melee as melee_weapons

ITEM = "item"

#: The five keywords the "acid, cold, fire, lightning, or thunder" cards
#: all print as one list.
_ELEMENTAL = (
    Keyword.ACID,
    Keyword.COLD,
    Keyword.FIRE,
    Keyword.LIGHTNING,
    Keyword.THUNDER,
)

#: Size order, for "Large or larger". `Size` is a `StrEnum`, so its members
#: do not compare by rank on their own.
_SIZES = (
    Size.TINY,
    Size.SMALL,
    Size.MEDIUM,
    Size.LARGE,
    Size.HUGE,
    Size.GARGANTUAN,
)


def _rank(size: Size) -> int:
    return _SIZES.index(size)


# -- gates on the damage context --------------------------------------------


def _kinds(c: Cast, ctx: dict[str, Any]) -> frozenset[str]:
    foe = ctx.get("target")
    return c.kinds_of(on=foe) if foe is not None else frozenset()


def _against(c: Cast, *words: str):  # noqa: ANN202
    """Gate: the creature taking this damage is one of these kinds."""

    def gate(ctx: dict[str, Any]) -> bool:
        return bool(_kinds(c, ctx) & set(words))

    return gate


def _struck_kind(word: str):  # noqa: ANN202
    """Predicate: the creature I hit is one of these. In the trigger and not the body, so
    the row is not spent on somebody else."""

    def pred(world: World, me: int, ev: Any) -> bool:
        return word in query.kinds_of(world, ev.target)

    return pred


def _of_type(dtype: DamageType):  # noqa: ANN202
    def gate(ctx: dict[str, Any]) -> bool:
        return dtype in types_in(ctx)

    return gate


def _of_keyword(*words: Keyword):  # noqa: ANN202
    """Gate: the power this damage came out of prints one of these words."""

    def gate(ctx: dict[str, Any]) -> bool:
        p = get(ctx.get("power") or "")
        return p is not None and bool(set(words) & set(p.keywords))

    return gate


def _charging(ctx: dict[str, Any]) -> bool:
    return bool(ctx.get("charge"))


def _melee_damage(ctx: dict[str, Any]) -> bool:
    p = get(ctx.get("power") or "")
    return p is not None and p.reach is not None and p.reach.kind == "melee"


def _aimed_at(who: int):  # noqa: ANN202
    def gate(ctx: dict[str, Any]) -> bool:
        return ctx.get("target") == who

    return gate


def _swung_by(who: int):  # noqa: ANN202
    """Gate on a *defence* read: whoever is attacking me. The attack
    context is what `query.defence` is handed, and it carries `attacker`."""

    def gate(ctx: dict[str, Any]) -> bool:
        return ctx.get("attacker") == who

    return gate


# -- predicates -------------------------------------------------------------


def _auras_owned_by(world: World, who: int) -> list[tuple[int, Zone]]:
    """That creature's live **auras**, id and zone -- not what it conjured.

    `Zone.aura` is the radius and a plain zone's is 0, which is the only
    thing telling an aura from a patch of ground the same creature laid;
    `c.made_by` answers the owner half alone, and a body asking only that
    reaches both. `c.my_aura` draws the same distinction for the caster's
    own and says so in its own note.
    """
    return [(zid, z) for zid, z in world.zones.all() if z.aura and z.owner == who]


def _hit_a_creature_with_an_aura(world: World, me: int, ev: Any) -> bool:
    """My blow landed on something that has an aura standing right now."""
    if not by_me(world, me, ev):
        return False
    foe = getattr(ev, "target", None)
    return foe is not None and bool(_auras_owned_by(world, foe))


def _provoked_by_a_ranged_power(ev: Any, cls: str = "") -> bool:
    """Did a ranged or area row open the window this blow came through?

    `ev.provoked_by` is the ref that provoked, attached by `resolve.attack`
    and **empty when a move opened the window** -- which is the distinction
    `opportunity` alone could not draw, and the reason two rows here had
    their clause dropped. #880.

    The shape is asked of the row rather than taken from the event, because
    only the ctx carries `provoked_reach`; a trigger gets the ref and looks
    it up, the way `powers/battlemind/level_2.py` already does.

    `cls` narrows further for the row whose card names a class.
    """
    ref = str(getattr(ev, "provoked_by", "") or "")
    if not ref:
        return False
    p = get(ref)
    if p is None or (cls and p.cls != cls):
        return False
    kind = p.reach_of(getattr(ev, "branch", 0)).kind
    return kind == "ranged" or kind in AREA_OR_CLOSE


def _ranged_sorcery_provoked(world: World, me: int, ev: Any) -> bool:
    """The trigger half of the above, for `i3085p1`'s printed class and
    its printed implement.

    *"...through this dagger"* is `ev.provoked_weapon`, the magic items
    in the provoker's hand when the window opened. A **set**, because
    the engine has no notion of which implement a power went through --
    see `dsl._survive_provoking`, which records it -- so this asks
    whether the dagger was among them. Exact for a sorcerer holding one
    magic implement, wider by one case for a sorcerer holding two.
    """
    if not _provoked_by_a_ranged_power(ev, "sorcerer"):
        return False
    return "i3085" in frozenset(getattr(ev, "provoked_weapon", ()) or ())


def _crit_by_me(world: World, me: int, ev: Any) -> bool:
    return getattr(ev, "attacker", None) == me and getattr(ev, "critical", False)


def _crit_on_me(world: World, me: int, ev: Any) -> bool:
    return getattr(ev, "target", None) == me and getattr(ev, "critical", False)


def _miss_coming(world: World, me: int, ev: Any) -> bool:
    """My attack is rolled and, as things stand, misses.

    Answering `Miss` is too late to reroll usefully: the comparison has been
    made and the damage branch is already chosen. `AttackRolled`'s interrupt
    window is where a reroll belongs.
    """
    result = getattr(ev, "result", None)
    return (
        getattr(ev, "attacker", None) == me
        and result is not None
        and not result.hit
    )


def _melee_miss_coming(world: World, me: int, ev: Any) -> bool:
    return _miss_coming(world, me, ev) and by_melee(world, me, ev)


def _killed_by_me(world: World, me: int, ev: Any) -> bool:
    return getattr(ev, "source", None) == me


def _my_bloodying(world: World, me: int, ev: Any) -> bool:
    return (
        getattr(ev, "source", None) == me
        and query.team(world, ev.actor) is not query.team(world, me)
    )


def _my_marked_melee(world: World, me: int, ev: Any) -> bool:
    """Damage reached me from a creature I have marked."""
    return getattr(ev, "target", None) == me and world.relations.holds(
        Relation.MARKED_BY, me, getattr(ev, "source", None)
    )


def _covered_target(world: World, me: int, ev: Any) -> bool:
    """I am about to attack something that cover or concealment is helping."""
    foe = getattr(ev, "target", None)
    if getattr(ev, "attacker", None) != me or foe is None:
        return False
    return (
        query.cover_between(world, me, foe) is not Cover.NONE
        or query.concealment_of(world, foe) is not Cover.NONE
    )


def _adjacent_shift(world: World, me: int, ev: Any) -> bool:
    """An enemy standing next to me is starting a shift.

    Asked on `MoveStart` rather than `MoveEnd`: by the end of the shift it
    has gone, and the adjacency the card names is false precisely when the
    row should fire.
    """
    who = getattr(ev, "actor", None)
    if who is None or who == me or getattr(ev, "kind_", "") != "shift":
        return False
    return who in query.enemies(world, me) and query.adjacent(world, me, who)


def _shoved_by_me(world: World, me: int, ev: Any) -> bool:
    return getattr(ev, "source", None) == me and getattr(ev, "how", None) in (
        Forced.PUSH,
        Forced.SLIDE,
    )


def _moved_with(ref: str, shove: Callable[[World, int, Any], bool]):  # noqa: ANN202
    """`shove`, by an attack made with the weapon `ref` is on.

    A push names the power behind it and not the weapon, so the blow it came of is
    looked up: my last hit or miss with that power. #1986.
    """

    def check(world: World, me: int, ev: Any) -> bool:
        if not shove(world, me, ev):
            return False
        blow = next((e for e in reversed(world.bus.log) if isinstance(e, (Hit, Miss))
                     and e.attacker == me and e.power == ev.power), None)
        return blow is not None and by_this(ref)(world, me, blow)

    return check


def _pushed_by_me(world: World, me: int, ev: Any) -> bool:
    return (
        getattr(ev, "source", None) == me
        and getattr(ev, "how", None) is Forced.PUSH
    )


def _type_words(world: World, who: int | None) -> frozenset[str]:
    """A creature's type words, asked from a predicate.

    `c.kinds_of` is the verb and a predicate is handed `(world, me, ev)`
    with no `Cast` to call it on, so one is built the way `Attack.bonus_for`
    already builds a probe.
    """
    if who is None:
        return frozenset()
    return Cast(world=world, me=who, ref="").kinds_of(on=who)


def _giant_forces(world: World, me: int, ev: Any) -> bool:
    return getattr(ev, "target", None) == me and "giant" in _type_words(
        world, getattr(ev, "source", None)
    )


def _giant_condition(world: World, me: int, ev: Any) -> bool:
    return (
        getattr(ev, "target", None) == me
        and getattr(ev, "condition", None) in (Condition.STUNNED, Condition.PRONE)
        and "giant" in _type_words(world, getattr(ev, "source", None))
    )


def _ally_swings(world: World, me: int, ev: Any) -> bool:
    who = getattr(ev, "attacker", None)
    return who is not None and who != me and who in query.allies(world, me)


def _ally_flank_hit(world: World, me: int, ev: Any) -> bool:
    """*"You and an allied beast or summoned creature flank an enemy, and
    the enemy is hit by the ally."*

    **The ally has to be one of those two kinds**, which the board can
    answer now. It used to arm on *any* flanking ally, with the note that
    "which sort of ally it is -- a beast or a summoned creature -- is not a
    question the board answers". A summon is `query.is_summoned` (#1218)
    and a beast is `Companion.kind`, which `c.call_companion` has always
    set.

    A familiar and a spirit are deliberately **not** included: the card
    names two kinds and those are two others. This is the card listing
    alternatives, so the two are OR-ed -- unlike every other clause on a
    target line, which compounds.
    """
    who = getattr(ev, "attacker", None)
    foe = getattr(ev, "target", None)
    if who is None or foe is None or who == me or who not in query.allies(world, me):
        return False
    if not query.flanked_by(world, foe, me):
        return False
    beast = world.get(who, Companion)
    return query.is_summoned(world, who, me) or (
        beast is not None and beast.kind == "beast")


def _hurt_bloodied_ally(world: World, me: int, ev: Any) -> bool:
    foe = getattr(ev, "target", None)
    if foe is None or foe == me or foe not in query.allies(world, me):
        return False
    if query.distance_between(world, me, foe) > 10:
        return False
    from combat_engine.engine import Health

    hp = world.get(foe, Health)
    # `hp` and `max_hp`, not `current`/`maximum`: `Health` has never had
    # those names, and this predicate raised every time it was asked.
    return hp is not None and hp.hp <= hp.max_hp // 2


def _odd_arcane_at_will(world: World, me: int, ev: Any) -> bool:
    """My arcane ranged at-will just came up odd, before the roll is used."""
    if getattr(ev, "attacker", None) != me:
        return False
    if getattr(ev, "natural", 0) % 2 == 0:
        return False
    p = get(getattr(ev, "power", "") or "")
    return (
        p is not None
        and p.usage is Usage.AT_WILL
        and Keyword.ARCANE in p.keywords
        and by_ranged(world, me, ev)
    )


# -- small shared bodies ----------------------------------------------------


def _square_of(c: Cast, who: int):  # noqa: ANN202
    pos = c.world.get(who, Position)
    return pos.square if pos is not None else None


def _my_weapon_hits(c: Cast) -> list[Any]:
    """The weapon blows this wielder has landed since its turn began,
    oldest first.

    `query.my_hits_this_turn` is the shared log walk; `Keyword.WEAPON` on
    the hit's own power header is the "with a weapon" half, which is what
    the card names rather than what `Gear` is holding.
    """
    from combat_engine.engine.dsl import get
    from combat_engine.engine.query import my_hits_this_turn

    return [
        hit for hit in my_hits_this_turn(c.world, c.me)
        if (row := get(hit.power)) is not None and Keyword.WEAPON in row.keywords
    ]


def _hit_a_weapon_blow_this_turn(world: World, eid: int) -> bool:
    """The same question as a `requires=`, which is handed `(world, eid)`
    rather than a `Cast`."""
    from combat_engine.engine.dsl import get
    from combat_engine.engine.query import my_hits_this_turn

    for hit in my_hits_this_turn(world, eid):
        row = get(hit.power)
        if row is not None and Keyword.WEAPON in row.keywords:
            return True
    return False


def _free_beside(c: Cast, who: int) -> list[Any]:
    """Empty squares next to a creature, for a row that names one."""
    here = _square_of(c, who)
    if here is None:
        return []
    return c.seen([s for s in spread({here}, 1)
                   if s != here and c.world.grid.passable(s) and not c.in_squares([s])],
                  rest=True)


def _burning(world: World, me: int, ev: Any) -> bool:
    """Already, that is: not from this very hit."""
    return any(e.ongoing is not None for e in world.effects.of(ev.target))


def _raise_ongoing(c: Cast, who: int, extra: int) -> bool:
    """Lift the worst burn standing on a creature by `extra`.

    Ongoing damage of one type does not stack -- the highest applies -- so
    "increase the ongoing damage" is written by reading what is there and
    laying a stronger one of the same type, which supersedes it.

    **Never the wielder's own burn**, which is `#1172`. A disease is armed
    by `turns.arm_afflictions` with the **diseased character as the
    caster** -- the only creature on the board it relates to, since
    whatever infected it is usually absent and often never existed -- so
    every effect a stage lays is sourced to its own victim. An
    `EffectApplied` watcher gated on `ev.source == c.me` therefore fires
    for the disease eating the wielder, and this helper raised it:

        the stage lays            ongoing 5
        immediately superseded    ongoing 7, labelled `by i1633x1`

    A weapon property helping the thing attacking you, silently, on the
    non-stacking rule. Camille's ruling:

    > *"I think attributing it to the original caster is risky because
    > diseases persist outside of combat. Do fix the extra modifiers on it
    > though."*

    So the source stays the victim -- recording an infector is state
    nothing else needs and a creature that no longer exists cannot be one
    -- and the fix is here, at the **one helper all three of these cards
    share**, rather than as a gate repeated per item. Every printed line
    this serves says *"ongoing damage you deal"* or raises what the
    wielder inflicted; none of them is about the wielder's own suffering,
    so the guard is the cards' own reading and not a special case for
    diseases.
    """
    if who == c.me:
        return False
    standing = [e for e in c.world.effects.of(who) if e.ongoing is not None]
    if not standing:
        return False
    worst = max(standing, key=lambda e: e.ongoing[0])
    amount, dtype = worst.ongoing
    return c.ongoing(amount + extra, dtype, on=who) is not None


def _reach(c: Cast) -> int:
    held = c.held(on=c.me)
    return held[0].reach if held else 1


def _by_row(ref: str):  # noqa: ANN202
    """"You hit an enemy with your <ref> power using this weapon."

    The spec names the row outright on four cards here, so the trigger is a
    comparison on `Hit.power` and never a question about a class.
    """

    def pred(world: World, me: int, ev: Any) -> bool:
        return getattr(ev, "attacker", None) == me and getattr(ev, "power", "") == ref

    return pred


def _of_class(cls: str, *, attacking: bool = False, keyword: Keyword | None = None):  # noqa: ANN202
    """"a bard power", "a sorcerer attack power", "a bard thunder power".

    Which class a row belongs to is `Power.cls`, a declared header field
    `get` reads off the ref the event carries. Nine blocks in this file were
    marked for a predicate that did not need writing.
    """

    def pred(world: World, me: int, ev: Any) -> bool:
        if getattr(ev, "attacker", None) != me:
            return False
        p = get(getattr(ev, "power", "") or "")
        return (
            p is not None
            and p.cls == cls
            and (not attacking or p.attack is not None)
            and (keyword is None or keyword in p.keywords)
        )

    return pred


def _vs_ongoing(*dtypes: DamageType):  # noqa: ANN202
    """A gate on the saving-throw context: "against ongoing <type> damage".

    `durations.save` hands the roll `ongoing`, `dtype` and `dtypes`, so
    which burn is being saved against is readable even though
    `EffectApplied` never said. `Cast.save(bare=True)` builds the same
    context *without* `dtypes`, so the pair is read defensively.
    """

    def gate(ctx: dict[str, Any]) -> bool:
        if not ctx.get("ongoing"):
            return False
        one = ctx.get("dtype")
        many = ctx.get("dtypes") or ((one,) if one is not None else ())
        return any(d in many for d in dtypes)

    return gate


def _vs_kind(c: Cast, word: str):  # noqa: ANN202
    """"A bonus to saving throws against the attacks of <kind>."

    The saving-throw context carries the `Effect` itself and an effect names
    the creature that laid it, so who is being saved against is a question
    the roll can answer.
    """

    def gate(ctx: dict[str, Any]) -> bool:
        source = getattr(ctx.get("effect"), "source", None)
        return source is not None and word in c.kinds_of(source)

    return gate


def _bloodied_by_me(c: Cast, fn) -> None:  # noqa: ANN001
    """Arm `fn(event, power_ref)` for "whenever **you** bloody an enemy".

    `Bloodied.source` is the striker. Which *row* dealt the blow is not on
    it, so the `DamageApplied` emitted immediately before -- same blow,
    nothing in between -- is still watched for the power ref.
    """
    last: dict[str, Any] = {"target": -1, "power": ""}

    def saw(ev: DamageApplied) -> None:
        last["target"], last["power"] = ev.target, ev.detail

    def crossed(ev: Bloodied) -> None:
        if ev.source == c.me and last["target"] == ev.actor:
            fn(ev, last["power"])

    c.watch(DamageApplied, saw, until=When.ENCOUNTER)
    c.watch(Bloodied, crossed, until=When.ENCOUNTER)


def _surprise_round(c: Cast) -> bool:
    """Is this the surprise round?

    `Encounter.start` lays a `"surprised"` hold on whoever was caught and
    `_end_surprise` lifts every one of them when the round is over, so the
    holds standing on the board *are* the round.
    """
    return any(e.label == "surprised" for e in c.world.effects.live.values())


def _ac_attack_by_me(world: World, me: int, ev: Any) -> bool:
    return getattr(ev, "attacker", None) == me and getattr(ev, "vs", None) == AC


def _a_top_face_rolled(ev: Any) -> bool:
    """Did **at least one** of the dice behind this blow come up at its own
    highest face?

    `implement_c._maximum_damage` is the same read with `all` where this has
    `any` -- *"the maximum result on at least one"* against *"the maximum
    result on its damage dice"* -- and its docstring carries the evidence
    for every step: `DamageRolled` holds the live `rng.Roll` as a plain
    attribute since `#703`, `roll.dice` is the faces that came up, and the
    face count is read off `roll.expr` because `cast._faces_of` is private
    to that module. That is the **fourth** hand-rolled split of an
    expression, not the first -- `powers/seeker.extra_dice` and
    `implement_b._one_more_die` are the other two -- which is what the
    marker that stood on `i834x1` had wrong.

    A **critical** is the printed case and not an approximation of it: it
    maximises every face before anything is rolled, so no `Roll` comes back
    at all and the tell is `ev.ctx["crit"]`, which the emit site hangs on
    the event beside the roll. Every face at its highest certainly includes
    one of them.

    `roll.bonus`, the enhancement and the flat terms are not looked at --
    they cannot roll high -- which is also why the total is no use here: it
    carries modifiers the dice know nothing about. A line with no dice
    answers False, so a flat payout, an ongoing tick and a minion's damage
    are never "the maximum result".
    """
    ctx = getattr(ev, "ctx", None) or {}
    if ctx.get("crit"):
        return True
    roll = getattr(ev, "roll", None)
    if roll is None or not roll.dice:
        return False
    _, _, rest = str(roll.expr).partition("d")
    face, sign, _tail = rest.partition("+")
    if not sign:
        face, _sign, _tail = rest.partition("-")
    return face.isdigit() and any(d == int(face) for d in roll.dice)


# -- level 3 ----------------------------------------------------------------


def _my_second_wind(world: World, me: int, ev: Any) -> bool:
    """"You use your second wind **on your turn**." The clause matters: a
    leader row can hand you one in the middle of somebody else's."""
    return getattr(ev, "actor", None) == me and world.turn == me


@power(
    "i1335p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=STANDARD,
    reach=CloseBurst(5),
    target=EACH_ENEMY,
)
def i1335p1(c: Cast) -> None:
    """"That you can see" is a real filter, not flavour: a burst otherwise
    marks through a wall."""
    if c.can_see():
        c.mark(until=When.EONT)


@power(
    "i1337p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(20),
    no_provoke=True,
    target=ONE_CREATURE,
    trigger="you would attack an enemy benefiting from concealment or cover",
    on=Trigger(
        AttackDeclared,
        _covered_target,
        "you would attack an enemy behind cover",
        window=Window.BEFORE,
        creature=True,
    ),
)
def i1337p1(c: Cast) -> None:
    """Declared in the `BEFORE` window so both halves are installed before
    the triggering attack reads cover and advantage."""
    c.no_cover(until=When.EOT)
    c.grants_advantage(until=When.EOT, once=True)


@power(
    "i1361x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1361x1(c: Cast) -> None:
    """The extra damage is cold and carries its own type, so it meets a
    cold resistance the axe's own damage does not."""
    c.bonus(
        "damage",
        c.con_mod,
        on=c.me,
        until=When.ENCOUNTER,
        dtype=DamageType.COLD,
        when=lambda ctx: c.bloodied(on=c.me),
    )


@power(
    "i1363p1",
    level=3,
    cls=ITEM,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.COLD],
)
def i1363p1(c: Cast) -> None:
    """"Another free action returns the damage to normal" is `c.endable`:
    the retyping is an ordinary effect, and an effect carrying a drop cost
    is offered back to its owner as that action. The other six cards of
    this shape in the file are written the same way.

    `Cast._dtype` overrides only what the power left untyped, which is
    every weapon line that names no type of its own -- so "all damage" is
    all of it in practice, and a card that does name a type keeps it.
    """
    c.endable(c.deals(DamageType.COLD, on=c.me, until=When.ENCOUNTER), FREE)


@power(
    "i1363p2",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(20),
    no_provoke=True,
    target=ONE_CREATURE,
    keywords=[Keyword.COLD],
    trigger="you hit with the weapon",
    on=Trigger(Hit, by_this("i1363p2"), "you hit with the weapon"),
)
def i1363p2(c: Cast) -> None:
    c.damage("1d8", dtype=DamageType.COLD)
    c.slowed(until=When.EONT)


@power(
    "i1397x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1397x1(c: Cast) -> None:
    """Total concealment is the superior grade of the same scale, so the
    question has an answer rather than needing a new verb."""

    def on_swing(ev: AttackDeclared) -> None:
        if not by_this("i1397x1")(c.world, c.me, ev):
            return
        if query.concealment_of(c.world, c.me) is not Cover.SUPERIOR:
            return
        for d in (AC, FORT, REF, WILL):
            c.bonus(d, 2, on=c.me, until=When.SONT)

    c.watch(AttackDeclared, on_swing, until=When.ENCOUNTER)


@power(
    "i1397p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=ActionType.IMMEDIATE_REACTION,
    reach=Melee(1),
    target=ONE_CREATURE,
    trigger="you take damage from a melee attack by an enemy marked by you",
    on=Trigger(
        DamageApplied,
        both(_my_marked_melee, by_melee),
        "an enemy you marked hurts you in melee",
    ),
    keywords=[Keyword.AUGMENTABLE],
)
def i1397p1(c: Cast) -> None:
    foe = c.target
    if foe is None:
        return
    more = c.bonus("damage", 0, dice=c.w(), on=c.me, until=When.EOT, once=True,
                   when=lambda ctx: ctx.get("target") == foe,
                   ) if c.augment_with(2) else None
    c.basic(on=foe)
    if more is not None:
        c.end_effect(more)
    c.shift(c.enhancement)


@power(
    "i1473x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1473x1(c: Cast) -> None:
    """A critical rider is its own modifier key, read only when a blow
    crits. "Cumulative until the end of the encounter" is taken at its
    word: the stack is not spent by the crit that collects it."""

    def on_crit(ev: Hit) -> None:
        if by_this("i1473x1")(c.world, c.me, ev) and ev.critical:
            c.bonus("crit_damage", 0, dice=c.w(), on=c.me, until=When.ENCOUNTER)

    c.watch(Hit, on_crit, until=When.ENCOUNTER)


@power(
    "i1473p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=ActionType.IMMEDIATE_REACTION,
    reach=Melee(1),
    target=ONE_CREATURE,
    trigger="an enemy adjacent to you scores a critical hit against you",
    on=Trigger(Hit, both(_crit_on_me, beside_me), "an enemy beside you crits you"),
)
def i1473p1(c: Cast) -> None:
    """"This weapon's critical damage dice, including the property" is
    exactly the `crit_damage` modifier the column and the row above both
    write into, so it is read rather than rebuilt."""
    c.flat(c.total("crit_damage"), on=c.trigger.attacker)


@power(
    "i1489p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.FIRE],
    trigger="you hit an enemy with your p5093 power using this weapon",
    on=Trigger(Hit, both(_by_row("p5093"), by_this("i1489p1")), "you hit with your p5093 power",
               creature=True),
)
def i1489p1(c: Cast) -> None:
    """The spec names the row outright, so the trigger is a comparison on
    `Hit.power`; there was never a class to ask about."""
    c.ongoing(5 + c.str_mod, DamageType.FIRE)


@power(
    "i1497p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    trigger="you hit a target with a weapon power using this weapon",
    on=Trigger(
        Hit, both(by_this("i1497p1"), by_keyword(Keyword.WEAPON)),
        "you hit with this weapon", at_once=True,
        creature=True,
    ),
)
def i1497p1(c: Cast) -> None:
    c.flat(c.str_mod + c.enhancement, hit=c.trigger)


@power(
    "i1510x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1510x1(c: Cast) -> None:
    c.as_implement(only=("bard",), on=c.me)


@power(
    "i1510p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=PERSONAL,
    target=NO_TARGET,
    trigger="you hit an enemy with a thunder power using this blade",
    on=Trigger(
        Hit,
        both(by_this("i1510p1"), _of_class("bard", keyword=Keyword.THUNDER)),
        "you hit with a bard thunder power",
        creature=True,
    ),
)
def i1510p1(c: Cast) -> None:
    """Both halves of the printed trigger are header fields on the row that
    hit -- `Power.cls` and `Power.keywords` -- so `get` answers them."""
    foe = c.trigger.target
    for e in c.within(2, of=foe, side="enemy"):
        if e != foe:
            c.dazed(on=e, until=When.EONT)


@power(
    "i1556x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1556x1(c: Cast) -> None:
    """`c.initiative` carries no bonus type, and nothing reads an
    `"initiative"` modifier -- so a typed `c.bonus` would be silently
    ignored rather than slightly too generous."""
    c.initiative(c.enhancement, on=c.me, kind="item")


@power(
    "i1556p1",
    level=3,
    cls=ITEM,
    action=FREE,
    reach=PERSONAL,
    target=NO_TARGET,
    once_per_turn=True,
)
def i1556p1(c: Cast) -> None:
    """Draw or sheathe this weapon, once a turn.

    **"Drawing and stowing are not modelled" was half the reason and it
    stopped being true** -- `c.draw` and `c.stow` are the two doors, and
    the printed free action is what this row is.

    The other half still holds: "the vanishing is a search, not a fight". A
    sheathed weapon only the wielder can find changes nothing on a board,
    so it is neither written nor marked.

    Sheathing first, which is the card's own order and the opposite of
    `i1052p1` -- and `c.stow` answers False with nothing in hand, so the
    draw is a fallback rather than a second question."""
    if not c.stow():
        c.draw()


@power(
    "i1618p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    trigger="you push or slide an enemy with an attack using this weapon",
    on=Trigger(ForcedMove, _moved_with("i1618p1", _shoved_by_me),
               "you push or slide an enemy"),
    keywords=[Keyword.AUGMENTABLE],
)
def i1618p1(c: Cast) -> None:
    """Declared `SELF`, because the shove event names neither an attacker
    nor an actor and the auto-targeter would pick a stranger."""
    shoved = getattr(c.trigger, "target", None)
    for e in c.within(1, side="enemy"):
        if e != shoved:
            c.push(1, on=e)
    if shoved is not None and c.augment_with(2):
        c.damage("1d10", dtype=DamageType.FORCE, on=shoved)


@power(
    "i1619x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1619x1(c: Cast) -> None:
    """No type word on the card, so the running bonus is untyped. The stack
    is held per target and torn down the moment you swing at somebody else
    or land one, which is the whole of the printed ending clause."""
    count: dict[int, int] = {}
    holds: dict[int, Effect] = {}

    def drop(keep: int | None) -> None:
        for who in list(holds):
            if who != keep:
                c.world.effects.end(holds.pop(who), "i1619x1")
                count.pop(who, None)

    def on_miss(ev: Miss) -> None:
        if not by_this("i1619x1")(c.world, c.me, ev):
            return
        foe = ev.target
        drop(foe)
        if count.get(foe, 0) >= max(1, c.enhancement):
            return
        old = holds.pop(foe, None)
        if old is not None:
            c.world.effects.end(old, "i1619x1")
        count[foe] = count.get(foe, 0) + 1
        fresh = c.bonus(
            "attack", count[foe], on=c.me, until=When.ENCOUNTER, when=with_this(c, _aimed_at(foe)),
        )
        if fresh is not None:
            holds[foe] = fresh

    def on_hit(ev: Hit) -> None:
        if by_this("i1619x1")(c.world, c.me, ev):
            drop(None)

    c.watch(Miss, on_miss, until=When.ENCOUNTER)
    c.watch(Hit, on_hit, until=When.ENCOUNTER)


@power(
    "i1621p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(20),
    no_provoke=True,
    target=ONE_CREATURE,
    keywords=[Keyword.FIRE],
    trigger="you hit a target with an attack made with this weapon",
    on=Trigger(Hit, by_this("i1621p1"), "you hit with this weapon", creature=True),
)
def i1621p1(c: Cast) -> None:
    """Ongoing fire, and when it stops the burn jumps to a nearby enemy.

    The aftereffect lands on a *different* creature -- "one enemy within 2
    squares of the original target" -- so the victim is captured now and the
    neighbour is chosen at the moment the burn ends, which is when the card
    says to look.
    """
    victim = c.target
    burn = c.ongoing(5, DamageType.FIRE)

    def spreads() -> None:
        near = [w for w in sorted(c.enemies())
                if w != victim
                and query.distance_between(c.world, w, victim) <= 2]
        foe = c.whom(near, "who catches fire", to="harm", hp=5)
        if foe is not None:
            c.ongoing(5, DamageType.FIRE, on=foe)

    c.aftereffect(burn, spreads)


@power(
    "i1630p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=MINOR,
    reach=CloseBurst(1),
    target=EACH_ALLY,
)
def i1630p1(c: Cast) -> None:
    c.bonus("damage", c.enhancement, kind="power", until=When.EONT)


@power(
    "i1690x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1690x1(c: Cast) -> None:
    """**`spec.power_ref()` is refuted: the tree already holds the refs.**
    The marker said the spec prints the named row's *name* where every
    other block prints a ref, so there was no id to compare
    `PowerUsed.power` against. True of the spec and false of the tree --
    `powers/monk/level_0.FLURRIES` is the canonical list of the five rows
    one of which every such character is granted, and `monk/level_2.py`,
    `monk/level_5.py`, `feats/general_q.py` and `items/implement_b.py`
    already import it. So nothing is guessed and no spec or ETL change is
    owed; the list is imported rather than retyped.

    **The same shape as `i1588p1`, one file over**: the extra damage is a
    `c.bonus("damage", ...)` gated on `ctx.get("power") in FLURRIES`, not
    `once=True`, because *"its targets"* is plural and a spent bonus would
    pay the first of them only.

    **The difference is that this card prints a limit, and the limit is
    where the obvious spelling goes vacuous.** A bonus laid `until=EOT` on
    a `PowerUsed` watch pays every flurry still to come in the turn, so a
    `c.latch` guarding only the *laying* could not be observed: the second
    use would ride the first laying. So the hold is ended when the use it
    belongs to resolves -- `PowerResolved` is announced after the body,
    which is `i1588p1`'s own measurement of these events -- and the
    per-turn latch is then the thing that refuses a second helping.

    That second use is reachable: all five flurries are `once_per_round`,
    and `i1197p1` spends one with `again=True`, which waives exactly that.
    """
    me = c.me
    label = c.ref

    def used(ev: PowerUsed) -> None:
        if ev.actor != me or ev.power not in FLURRIES:
            return
        if c.latched(label, per_turn=True):
            return
        c.latch(label, per_turn=True)
        extra = c.bonus(
            "damage", 2, on=me, until=When.EOT,
            when=lambda ctx: ctx.get("power") in FLURRIES,
        )
        if extra is None:
            return

        def spent(done: PowerResolved) -> None:
            if done.actor == me and done.power in FLURRIES:
                c.world.effects.end(extra, "the flurry it rode on resolved")

        c.watch(PowerResolved, spent, until=When.EOT, label=label)

    c.watch(PowerUsed, used, until=When.ENCOUNTER, label=label)


@power(
    "i1757p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    trigger="you make an attack roll with this weapon and dislike the result",
    on=Trigger(
        AttackRolled,
        _miss_coming,
        "your attack roll is down and would miss",
        window=Window.BEFORE,
    ),
)
def i1757p1(c: Cast) -> None:
    """"Don't like the result" is a player's judgement; the closest thing
    the engine can answer is a roll that as things stand misses. `keep` is
    `new`, because the card insists on the second result even if lower."""
    c.reroll_attack(keep="new")


@power(
    "i2005x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2005x1(c: Cast) -> None:
    """The spite half answers a *declared* attack, not a hit: the card pays
    out whether or not the swing lands."""
    c.as_implement(only=("warlock",), on=c.me)
    plus = c.enhancement

    def on_swing(ev: AttackDeclared) -> None:
        if ev.target != c.me or not c.cursed(on=ev.attacker):
            return
        p = get(ev.power)
        if p is not None and p.reach is not None and p.reach.kind == "melee":
            c.flat(plus, on=ev.attacker)

    c.watch(AttackDeclared, on_swing, until=When.ENCOUNTER)


@power(
    "i2006x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2006x1(c: Cast) -> None:
    c.as_implement(only=("warlock",), on=c.me)
    plus = c.enhancement

    def on_swing(ev: AttackDeclared) -> None:
        if ev.target != c.me or not c.cursed(on=ev.attacker):
            return
        p = get(ev.power)
        if p is not None and p.reach is not None and p.reach.kind == "melee":
            c.flat(plus, on=ev.attacker)

    c.watch(AttackDeclared, on_swing, until=When.ENCOUNTER)


@power(
    "i2007x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2007x1(c: Cast) -> None:
    c.as_implement(only=("warlock",), on=c.me)
    plus = c.enhancement

    def on_swing(ev: AttackDeclared) -> None:
        if ev.target != c.me or not c.cursed(on=ev.attacker):
            return
        p = get(ev.power)
        if p is not None and p.reach is not None and p.reach.kind == "melee":
            c.flat(plus, on=ev.attacker)

    c.watch(AttackDeclared, on_swing, until=When.ENCOUNTER)


@power(
    "i2011p1",
    level=3,
    cls=ITEM,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
)
def i2011p1(c: Cast) -> None:
    """*"Split the weapon into two identical weapons, one in your primary
    hand and one in your off-hand. You can spend another minor action to
    recombine the weapons into one. If you have the `f157` feat, you can
    split or recombine the weapon as a free action."*

    **`Gear` held what was carried and nothing divided an item**, which
    is what the old note said. `c.split_weapon` appends a second
    `Weapon` -- the same dataclass with a derived ref -- and wields both,
    so every reader that counts what is in hand sees two and
    `Gear.two_weapon` is true of the wielder.

    **One row, both directions.** The card's recombine is another minor
    action, so the row looks for its own split first and ends it rather
    than splitting again: a second call with a split standing is the
    recombine, which is what *"another minor action"* describes and what
    keeps the pair from drifting into two rows.

    **A two-handed weapon is refused here and not in the verb.** The
    card says one per hand; `f1237` prints the opposite about the same
    mechanism, so the restriction is the row's rather than the
    facility's.

    **`c.my_weapon()` and not whatever is in hand.** The card is about
    *this weapon*, and `Weapon.item` is what says which -- a character
    carrying this and a second magic weapon splits the right one.

    **`f157` is not written and is said rather than marked.** The printed
    discount is an action cost -- minor to free -- and the header carries
    one `action=`, which `dsl.use` spends before the body runs. That is a
    gap in the action economy rather than in this row, it costs the
    holder one minor action a fight, and no symbol here could reach it.
    """
    held = next(
        (e for e in c.world.effects.of(c.me)
         if str(e.label).startswith(f"{c.ref} split ")),
        None,
    )
    if held is not None:
        c.end_effect(held, on=c.me)
        return
    # **This item's own weapon, not whatever happens to be in hand.**
    # `c.my_weapon` matches on `Weapon.item`, so a character carrying
    # this and a second magic weapon splits the right one. Measured: on
    # the audit board the character also holds a two-handed `w3612`, and
    # a bare call found that one and refused -- a row that fired and did
    # nothing.
    mine = c.my_weapon()
    if mine is None or mine.two_handed:
        # **The printed restriction, and it lives here rather than in the
        # verb.** *"One in your primary hand and one in your off-hand"*
        # is a one-handed weapon; `f1237` prints the opposite about the
        # same mechanism -- a two-handed spiked chain counting as both
        # hands -- so one verb cannot hold both readings and the card is
        # what decides.
        return
    c.split_weapon(mine.ref, on=c.me, until=When.ENCOUNTER)


@power(
    "i2060x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2060x1(c: Cast) -> None:
    """The openings a *move* gives no longer pay. `ctx["provoked_reach"]`
    is the provoking row's shape, so "provoked by making a ranged attack"
    is exact and walking away -- which carries no provoking row at all --
    is excluded by construction. #880.

    **And *"with this weapon"* is asked too.**
    `ctx["provoked_weapon"]` is the magic items that were in hand when
    the window opened, recorded by `dsl._survive_provoking`.

    A **set**, and the one place this is wider than print: the weapon of
    record is a parameter to `resolve.attack`, decided when the attack
    rolls -- strictly later than the use that opened the window -- so the
    engine has no notion of which weapon a power went through. This asks
    whether the weapon was among those in hand: exact for a character
    holding one magic weapon, wider by one case for a character holding
    two. The same hole `i1949p1` and `i3085p2` record.
    """
    def provoked_by_a_ranged_attack(ctx: dict[str, Any]) -> bool:
        if not ctx.get("opportunity"):
            return False
        shape = ctx.get("provoked_reach", "")
        if not (shape == "ranged" or shape in AREA_OR_CLOSE):
            return False
        # *"...with this weapon"*, which is `provoked_weapon`: the magic
        # items in hand when the window opened. A set, because nothing
        # knows which one a power went through -- see
        # `dsl._survive_provoking`.
        return "i2060" in frozenset(ctx.get("provoked_weapon") or ())

    c.bonus(
        AC,
        2,
        kind="item",
        on=c.me,
        until=When.ENCOUNTER,
        when=provoked_by_a_ranged_attack,
    )


@power(
    "i2060p1",
    level=3,
    cls=ITEM,
    usage=ENCOUNTER,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
)
def i2060p1(c: Cast) -> None:
    c.no_provoke(on=c.me, until=When.EOT)


@power(
    "i2116p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(20),
    no_provoke=True,
    target=ONE_CREATURE,
    trigger="you hit a target with this weapon",
    on=Trigger(Hit, by_this("i2116p1"), "you hit with this weapon", creature=True),
)
def i2116p1(c: Cast) -> None:
    """"A target of your choice" is any enemy, including the one just hit."""
    foes = c.enemies()
    if foes:
        c.basic(on=c.choose(foes, "who the extra swing goes to"))


@power(
    "i2154p1",
    level=3,
    cls=ITEM,
    usage=ENCOUNTER,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
)
def i2154p1(c: Cast) -> None:
    """Declared before the swing, so the damage bonus is laid with
    `once=True` and spent on the roll it was bought for."""
    c.bonus(
        "damage", 2 * c.enhancement, kind="power", on=c.me, until=When.EOT, once=True,
        when=lambda ctx: not ctx.get("ranged"),
    )
    c.penalty(AC, 2, on=c.me, until=When.EONT)


@power(
    "i2188x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2188x1(c: Cast) -> None:
    """"Increases by 1", so it asks for a shield bonus to increase: `f172`'s, say. A
    shield itself fills the off hand and leaves no room for this. #2388."""
    gear, mine = c.world.get(c.me, Gear), c.my_weapon()
    if gear is None or mine is None or gear.off is not mine:
        return
    # The raised bonus whole, and of its own kind: the larger of two shield bonuses counts.
    mods = c.world.need(c.me, Mods)
    for defence in (AC, REF):
        mine_, standing = f"{c.ref} raised", [0]

        def raised(ctx: dict[str, Any], d: str = defence.value,
                   it: str = mine_, best: list[int] = standing) -> bool:
            best[0] = max((m.amount() for m in mods.items if m.what == d and m.kind == "shield"
                           and m.by != it and m.applies(ctx)), default=0)
            return best[0] > 0

        held = c.bonus(defence, 1, kind="shield", on=c.me, until=When.ENCOUNTER, when=raised)
        for _, mod in held.mods if held is not None else ():
            mod.by, mod.roll = mine_, lambda best=standing: best[0]


@power(
    "i2402p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(20),
    no_provoke=True,
    target=ONE_CREATURE,
    trigger="you hit with the weapon",
    on=Trigger(Hit, by_this("i2402p1"), "you hit with the weapon", at_once=True),
)
def i2402p1(c: Cast) -> None:
    if "reptile" in c.kinds_of():
        c.damage("1d20", hit=c.trigger)
    else:
        c.damage("1d4", hit=c.trigger)


@power(
    "i2504x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2504x1(c: Cast) -> None:
    """The light it sheds unaffixed is not a combat effect. "Radiant
    attacks" is the keyword on the power, read off the damage context."""
    c.bonus(
        "damage",
        1,
        on=c.me,
        until=When.ENCOUNTER,
        when=_of_keyword(Keyword.RADIANT),
    )


@power(
    "i2505x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2505x1(c: Cast) -> None:
    c.bonus(
        "damage",
        1,
        on=c.me,
        until=When.ENCOUNTER,
        when=_of_keyword(Keyword.IMPLEMENT),
    )


@power(
    "i2523p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    trigger="you hit a target with this weapon",
    on=Trigger(Hit, by_this("i2523p1"), "you hit with this weapon", creature=True),
)
def i2523p1(c: Cast) -> None:
    c.immobilized(until=When.SAVE_ENDS)


@power(
    "i2554x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2554x1(c: Cast) -> None:
    c.as_implement(only=("bard",), on=c.me)


@power(
    "i2554p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(20),
    no_provoke=True,
    target=ONE_CREATURE,
    keywords=[Keyword.ILLUSION],
    trigger="you hit an enemy with a bard power using this weapon",
    on=Trigger(Hit, _of_class("bard"), "you hit an enemy with a bard power", creature=True),
)
def i2554p1(c: Cast) -> None:
    c.invisible(to=c.target, on=c.me, until=When.EONT)


@power(
    "i2709p1",
    level=3,
    cls=ITEM,
    usage=ENCOUNTER,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
)
def i2709p1(c: Cast) -> None:
    """Not `c.cure`: the weakness is still standing and still has to be
    saved against. Suppressing the condition is exactly what "you do not
    deal half damage while weakened" asks for, because halving is read off
    the live condition."""
    c.ignore_condition(Condition.WEAKENED, on=c.me, until=When.EONT)


@power(
    "i2711x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2711x1(c: Cast) -> None:
    """The damage context has no `advantage` key, so the question is asked
    of the board again when the modifier is read. A one-shot grant already
    spent on the attack roll will therefore not pay here, which is the one
    case this is thinner than the card."""
    c.bonus(
        "damage",
        c.enhancement,
        kind="item",
        on=c.me,
        until=When.ENCOUNTER,
        when=with_this(c, lambda ctx: ctx.get("target") is not None
                       and query.has_combat_advantage(c.world, c.me, ctx["target"])),
    )


@power(
    "i2744x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    out_of_combat=True,
)
def i2744x1(c: Cast) -> None:
    """Loading is not an action the engine charges for, so waiving its cost
    is deliberately inert rather than unfinished."""
    c.note("i2744x1: loading costs a free action")


@power(
    "i2744p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=MINOR,
    reach=Ranged(20),
    target=ONE_CREATURE,
    keywords=[Keyword.WEAPON],
)
def i2744p1(c: Cast) -> None:
    c.basic(on=c.target, ranged=True)


@power(
    "i2821p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(20),
    no_provoke=True,
    target=ONE_CREATURE,
    trigger="you hit an enemy with an attack using this weapon",
    on=Trigger(Hit, by_this("i2821p1"), "you hit an enemy with this weapon", creature=True),
)
def i2821p1(c: Cast) -> None:
    """A standing "roll twice and use either" against one creature.

    `c.reroll_attack(ev=)` is the shape: the premise this row rested on --
    that the verb only mends the roll being answered -- is retired by that
    parameter, and the verb is attacker-agnostic (it re-totals the
    modifiers for `ctx["attacker"]`), so an ally's roll is mended with the
    ally's numbers. `keep="best"` is *"use either result"*, which is the
    holder picking, and not `"new"`.

    No `once=`: the card puts no limit on how many of those rolls get the
    second die, only a window and a victim."""
    foe = c.target

    def twice(ev: AttackRolled) -> None:
        if getattr(ev, "target", None) != foe:
            return
        if getattr(ev, "attacker", None) not in {c.me, *c.allies()}:
            return
        c.reroll_attack(ev=ev, keep="best")

    c.watch(AttackRolled, twice, until=When.EONT)


@power(
    "i2882p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(20),
    no_provoke=True,
    target=ONE_CREATURE,
    keywords=[Keyword.THUNDER],
    trigger="you hit with the weapon",
    on=Trigger(Hit, by_this("i2882p1"), "you hit with the weapon"),
)
def i2882p1(c: Cast) -> None:
    c.damage("1d8", dtype=DamageType.THUNDER)
    c.push(1)


@power(
    "i2965x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2965x1(c: Cast) -> None:
    """`charge` is in the damage context, so this is one gate rather than a
    guess at which row a charge happens to be."""
    c.bonus("damage", 0, dice="1d8", on=c.me, until=When.ENCOUNTER, when=_charging)


@power(
    "i2965p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
)
def i2965p1(c: Cast) -> None:
    """A minor action spent before the run, so the payout waits on the
    charge landing. `once=True` on the watch keeps it to one charge."""

    def on_charge(ev: Hit) -> None:
        if ev.attacker != c.me or not getattr(ev, "charge", False):
            return
        for a in c.within(10, side="ally"):
            c.bonus("attack", 1, on=a, until=When.SONT)
            c.bonus("damage", c.cha_mod, on=a, until=When.SONT)

    c.watch(Hit, on_charge, until=When.EONT, once=True)


@power(
    "i2978x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2978x1(c: Cast) -> None:
    c.as_implement(only=("bard",), on=c.me)


@power(
    "i2978p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.POISON],
    trigger="you hit an enemy using this weapon",
    on=Trigger(Hit, by_this("i2978p1"), "you hit an enemy with this weapon", creature=True),
)
def i2978p1(c: Cast) -> None:
    c.weakened(until=When.SAVE_ENDS)


@power(
    "i2979x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2979x1(c: Cast) -> None:
    c.as_implement(only=("bard",), on=c.me)


@power(
    "i2979p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(20),
    no_provoke=True,
    target=ONE_CREATURE,
    keywords=[Keyword.POISON],
    trigger="you hit an enemy using this weapon",
    on=Trigger(Hit, by_this("i2979p1"), "you hit an enemy with this weapon", creature=True),
)
def i2979p1(c: Cast) -> None:
    c.ongoing(5, DamageType.POISON)


@power(
    "i3002p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.ACID],
    trigger="you hit with an attack using this weapon",
    on=Trigger(Hit, by_this("i3002p1"), "you hit with this weapon"),
)
def i3002p1(c: Cast) -> None:
    """"All creatures adjacent to the target" -- allies included, which is
    why the sweep is not filtered by side."""
    foe = c.target
    if foe is None:
        return
    for e in c.within(1, of=foe):
        if e != foe:
            c.flat(c.enhancement, dtype=DamageType.ACID, on=e)


@power(
    "i3044x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i3044x1(c: Cast) -> None:
    """`c.initiative` carries no bonus type; nothing reads an
    `"initiative"` modifier, so a typed `c.bonus` would be ignored."""
    c.initiative(2, on=c.me, kind="item")


@power(
    "i3044p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=ActionType.IMMEDIATE_INTERRUPT,
    reach=Melee(1),
    target=ONE_CREATURE,
    trigger="an enemy adjacent to you shifts",
    on=Trigger(MoveStart, _adjacent_shift, "an adjacent enemy shifts"),
)
def i3044p1(c: Cast) -> None:
    """Asked on the start of the move: by the end of a shift the enemy is
    no longer adjacent, which is the moment the row is for."""
    c.basic(on=c.target)


@power(
    "i3066p1",
    level=3,
    cls=ITEM,
    usage=ENCOUNTER,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.WEAPON],
    attack=Attack(STR, vs=AC),
    trigger="you hit a target with a weapon power using this weapon",
    on=Trigger(
        Hit, both(by_this("i3066p1"), by_keyword(Keyword.WEAPON)),
        "you hit with this weapon",
        creature=True,
    ),
)
def i3066p1(c: Cast) -> None:
    """Declared as its own attack rather than routed through `c.basic`,
    because the printed swing deals no damage and `c.basic` always does."""
    if c.strike():
        c.grants_advantage(until=When.EONT)


@power(
    "i3146p1",
    level=3,
    cls=ITEM,
    usage=ENCOUNTER,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
)
def i3146p1(c: Cast) -> None:
    """Shooting round blocking terrain is a waiver of line of effect, which
    `query.line_of_effect` answers and nothing sets aside. The cover and
    concealment half is a verb, so it is written -- `c.ignore_cover` is
    "cover **and** concealment" by its own docstring, and `once=True` is the
    printed "the next target you attack", spent on the roll that uses it
    rather than standing until the end of the next turn."""
    # "Can be behind blocking terrain or otherwise out of line of effect",
    # which is the half `c.ignore_cover` is not: cover is a penalty on a
    # roll against a target that was legal to pick, and this is about
    # whether it may be picked at all.
    c.ignore_line_of_effect(on=c.me, until=When.EONT, once=True)
    c.ignore_cover(on=c.me, until=When.EONT, once=True)


@power(
    "i3147x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i3147x1(c: Cast) -> None:
    """"All untyped damage dealt by ranged attacks using this weapon changes
    to lightning" -- both halves of the narrowing, as arguments.

    **`c.deals` used to do the untyped-only half by accident and it was a
    bug**: `_typed` recoloured a blow only where the card had named no type,
    so "all damage" quietly meant "the untyped part", and every item
    printing the loud sentence got the small one. Removing it was right.
    This card prints the narrow sentence, so it asks for it -- `from_=`
    names the type being replaced and an unnamed one replaces everything,
    which is the difference between a default and an option. #613.

    `ranged=True` is the other half, read off `self.ranged` -- the same flag
    that decides which weapon `_weapon_dtype` is talking about.
    """
    c.deals(DamageType.LIGHTNING, on=c.me, until=When.ENCOUNTER,
            from_=DamageType.UNTYPED, ranged=True)


@power(
    "i3147p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=MINOR,
    reach=CloseBlast(5),
    target=UpTo(3),
    keywords=[Keyword.LIGHTNING],
)
def i3147p1(c: Cast) -> None:
    """"The weapon's level + 3" is a flat number rather than an ability, so
    the roll is made in the body. `Attack(printed=)` is the wrong tool: it
    takes the *character's* level term back out, which is a monster's
    arithmetic and not an item's."""
    if c.attack(get(c.ref).level + 3, REF).hit:
        c.damage("1d8", dtype=DamageType.LIGHTNING)


@power(
    "i3154p1",
    level=3,
    cls=ITEM,
    usage=ENCOUNTER,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.TELEPORTATION],
    trigger="you hit an adjacent enemy with an attack using this weapon",
    on=Trigger(Hit, both(by_this("i3154p1"), beside_me),
               "you hit an adjacent enemy with this weapon", creature=True),
)
def i3154p1(c: Cast) -> None:
    """The destination is named by the card, so it is worked out rather
    than left to the mover's own decider, which would happily pick a square
    nowhere near the enemy."""
    foe = c.trigger.target
    spots = [s for s in _free_beside(c, foe) if s != c.here]
    if spots:
        c.teleport(2, to=c.choose(spots, "where you reappear"))


@power(
    "i3155p1",
    level=3,
    cls=ITEM,
    usage=ENCOUNTER,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
)
def i3155p1(c: Cast) -> None:
    c.bonus("attack", 2, kind="power", on=c.me, until=When.ENCOUNTER, once=True,
            when=with_this(c))


@power(
    "i3422p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    trigger="an ally flanking with you hits the enemy you are both flanking",
    on=Trigger(Hit, _ally_flank_hit, "an ally you flank with hits"),
)
def i3422p1(c: Cast) -> None:
    """Declared `SELF`: the event's attacker is the ally, so a single-target
    enemy row would be aimed at your own side. Which sort of ally it is --
    a beast or a summoned creature -- is not a question the board answers,
    so any flanking ally arms it."""
    foe = getattr(c.trigger, "target", None)
    if foe is not None:
        c.basic(on=foe)


@power(
    "i3422p2",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    trigger="you hit an enemy with an attack using this weapon",
    on=Trigger(Hit, by_this("i3422p2"), "you hit an enemy with this weapon", creature=True),
)
def i3422p2(c: Cast) -> None:
    """A beast or a summoned creature is a companion or a servant, which
    the board does answer -- so this one needs no marker."""
    foe = c.target
    kin = [*c.companions(), *c.servants()]
    near = [
        k for k in kin if c.adjacent(k) or (foe is not None and c.adjacent_to(foe, k))
    ]
    if near:
        c.shift(c.enhancement, who=c.choose(near, "which of yours steps"))


@power(
    "i3459p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    trigger="you make an arcane ranged at-will attack and roll an odd number",
    on=Trigger(
        AttackRolled,
        _odd_arcane_at_will,
        "your arcane ranged at-will comes up odd",
    ),
)
def i3459p1(c: Cast) -> None:
    """The repeat is the *same* row fired again, which is what
    `c.grant_attack(ref=)` is for; `reentrant` is the printed "use the
    power again" and the guard against a row handing itself back and forth
    would otherwise refuse it."""
    ev = c.trigger
    first = getattr(ev, "target", None)
    others = [e for e in c.enemies() if e != first]
    if not others:
        return
    c.grant_attack(
        c.me,
        on=c.choose(others, "who the second casting goes to"),
        ref=getattr(ev, "power", ""),
        attack_bonus=c.enhancement,
        reentrant=True,
    )


@power(
    "i3558x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    out_of_combat=True,
)
def i3558x1(c: Cast) -> None:
    """A skill bonus to ritual checks, and rituals are not fights. Inert by
    choice rather than unfinished."""
    c.note("i3558x1: paired with its companion blade, a bonus to ritual checks")


@power(
    "i3558p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    trigger="you miss with a melee or close attack made with this item",
    on=Trigger(
        AttackRolled,
        _melee_miss_coming,
        "your melee or close attack would miss",
        window=Window.BEFORE,
    ),
)
def i3558p1(c: Cast) -> None:
    """Answered while the roll is still open rather than on the miss: by
    the time `Miss` is emitted the damage branch has been chosen and a
    reroll changes nothing."""
    c.reroll_attack(keep="best")


@power(
    "i457p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=MINOR,
    reach=CloseBurst(3),
    target=EACH_ENEMY,
)
def i457p1(c: Cast) -> None:
    """Re-pointed a second time, because the premise behind
    `chargen.feature_choice()` is measurably false and that symbol has
    been retired underneath this row.

    The note here said *"nothing records a class-feature sub-choice"*.
    **It is recorded, and one line reads it.** The three aegises are the
    sub-options of `cf:swordmage-f1`, each header-gated on a named build
    leg, and `features.builds.SWORDMAGE_F1_OPTIONS` maps the three refs to
    the three legs; `cf:swordmage-f1`'s own body already reads the pick
    with `c.build(leg)` to forbid the two that were not taken. Measured on
    three dealt swordmages, one per leg:

        build='assault'      -> c.build('assault') True, others False
        build='ensnarement'  -> c.build('ensnarement') True, others False
        build='shielding'    -> c.build('shielding') True, others False

    Exactly one leg true each time, so `next(ref for ref, leg in
    SWORDMAGE_F1_OPTIONS.items() if c.build(leg))` is the chosen aegis.
    `feats.general_r` retired the symbol for the same reason on `#1085` --
    *"a per-character sub-choice store that did not need to exist"* -- and
    this row was the last claimant left on it.

    **What actually holds the row is one field, and the engine already
    says so.** `Cast.marked`'s own docstring: *"whoever un-blocks `i457p1`
    wants a `via` of its own on `Effect`, not this shortcut"*. Today
    `durations._install_state` fills a mark's `via` from `eff.by`, so the
    laying row and the row the mark counts as are the same string and
    cannot be told apart. Hijacking `by` is the shortcut that note
    refuses, and it refuses it for a measured reason: `durations.keywords_of`
    reads `by` for the effect's keywords, so the mark would start answering
    the aegis's keyword gates as well.

    Named `durations.Effect.via` rather than `Effect.via` on purpose --
    `blocked._surface` indexes engine classes under their module, so the
    bare spelling is a symbol that could never resolve in either
    direction.

    The work that comes with the field is content, not another facility,
    so it is not a second symbol: the three aegis bodies each close over
    one `victim` and release the previous mark, so a second aegis target
    is unreachable until they read the mark instead -- `c.marked(via=)` is
    already the reader for that.

    ## What landed

    `durations.Effect.via` is the field, exactly as `Cast.marked`'s own
    docstring asked for it -- *"whoever un-blocks `i457p1` wants a `via`
    of its own on `Effect`, not this shortcut"*. `by` stays the row that
    laid the mark and `via` is the row it **counts as**, so
    `durations.keywords_of` goes on reading `by` and the mark does not
    start answering the aegis's keyword gates. `_install_state` prefers
    `via` and falls back to `by`, so every effect that is its own doing
    behaves exactly as before.

    So this row marks and tags: *"treat each mark as if you applied it
    with your chosen aegis"* is `via=` naming that aegis, and
    `c.marked(via=)` is the reader every card asking about one already
    goes through. The chosen aegis is read off the build leg, which the
    measurement above settled.

    **The aegis bodies' own limit is theirs and is recorded there**, not
    here: each closes over one `victim`, so a swordmage holding two of
    these marks still has one aegis target. That is a fact about those
    three rows rather than an unfinished clause of this one, and this row
    does what its card prints."""
    aegis = next(
        (ref for ref, leg in SWORDMAGE_F1_OPTIONS.items() if c.build(leg)),
        "",
    )
    c.mark(until=When.SAVE_ENDS, via=aegis)


@power(
    "i478x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i478x1(c: Cast) -> None:
    """Skill modifiers are read under `skill:<name>`, so the check bonus is
    a real modifier rather than an inert note."""
    c.bonus("skill:nature", c.enhancement, kind="item", on=c.me, until=When.ENCOUNTER)
    c.as_implement(only=("druid", "shaman"), on=c.me)


@power(
    "i478p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=ActionType.NONE,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.POISON, Keyword.PSYCHIC],
    trigger="you score a critical hit against an enemy with this spear",
    on=Trigger(Hit, _crit_by_me, "you score a critical hit"),
)
def i478p1(c: Cast) -> None:
    c.dazed(until=When.EOTNT)


@power(
    "i510p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.AUGMENTABLE],
)
def i510p1(c: Cast) -> None:
    """"Your next attack that hits an aberrant creature" is a gated
    one-shot: the gate picks the creature and `once=True` spends it."""
    dice = c.w(2 if c.augment_with(2) else 1)
    c.bonus(
        "damage",
        0,
        dice=dice,
        on=c.me,
        until=When.ENCOUNTER,
        once=True,
        when=with_this(c, _against(c, "aberrant")),
    )


@power(
    "i517x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i517x1(c: Cast) -> None:
    """"Whenever you reduce an enemy to 0 hit points" is the downfall
    event, which names who struck the blow -- so it is one predicate rather
    than a guess off the damage."""
    c.bonus(
        "attack",
        1,
        kind="item",
        on=c.me,
        until=When.ENCOUNTER,
        when=with_this(c, _against(c, "undead")),
    )
    plus = c.enhancement

    def on_kill(ev: Dropped) -> None:
        if not by_this("i517x1")(c.world, c.me, ev):
            return
        who = [a for a in c.within(5, side="ally") if c.bloodied(on=a)]
        if c.bloodied(on=c.me):
            who.append(c.me)
        if who:
            c.heal(plus, on=c.choose(who, "who is mended"))

    c.watch(Dropped, on_kill, until=When.ENCOUNTER)


@power(
    "i529x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    out_of_combat=True,
)
def i529x1(c: Cast) -> None:
    """How many hands a weapon needs and whether it eats ammunition are
    columns the engine never charges for. Inert by choice."""
    c.note("i529x1: one-handed, and it needs no bolts")


@power(
    "i567p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    trigger="you hit an enemy that has an aura with this weapon",
    on=Trigger(
        Hit, both(_hit_a_creature_with_an_aura, by_this("i567p1")),
        "you hit an enemy that has an aura",
        creature=True,
    ),
)
def i567p1(c: Cast) -> None:
    """Both halves land, and **the body used to reach further than the
    card**, which is the fault that was hiding under the marker.

    The old reading was "an aura is a thing on the board with an owner, so
    ending it is `c.dispel`" -- true of the verb and one question short:
    owner alone also matches every zone and conjuration that creature laid,
    so a daily printed against an aura was ending a wall or a patch of
    ground. `_auras_owned_by` asks `Zone.aura` as well, which is the
    distinction `c.my_aura` already draws for the caster's own.

    **The marker's premise was that nothing forbids a trait, only a row,
    and the premise does not hold.** `c.forbid(ref=)` adds to
    `Powers.forbidden` and `usable` reads it for *any* row the creature
    has, trait or power; the only thing missing was the ref, and an aura
    carries it -- `c.aura` labels with `label or self.ref`, which is the
    same convention `query.lingers` reads. `c.knows` confirms the foe
    really holds that row before the hold is laid, so a zone labelled by
    hand rather than by a ref cannot produce a refusal aimed at nothing.

    The printed Trigger names the aura too, so it is in the predicate
    rather than the body: a daily free action offered on every hit is a
    daily the AI spends on nothing. That is why this row reads NEVER on
    the audit board -- no creature there has an aura to kill -- where
    before it fired by dispelling the harness's own foe zone.
    """
    foe = c.target
    if foe is None:
        return
    for zid, zone in _auras_owned_by(c.world, foe):
        laid = zone.label.split()[0] if zone.label else ""
        c.dispel(zid)
        if laid and c.knows(laid) == foe:
            c.forbid(ref=laid, on=foe, until=When.SAVE_ENDS)


@power(
    "i691p1",
    level=3,
    cls=ITEM,
    usage=ENCOUNTER,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
)
def i691p1(c: Cast) -> None:
    """Written. "Bloodied for all purposes" is a state now rather than an
    arithmetic result: `c.considered_bloodied` lays a hold and
    `query.bloodied` is the question that reads it.

    **"All purposes" is the part that needed the work, and it is true.**
    The old note said being bloodied is read off `Health` everywhere, which
    it was -- 62 sites in `content/` asked the component directly, in five
    spellings. All 62 go through `query.bloodied` now, so a card that says
    the creature counts as bloodied is answered the same way by every row
    that asks, including the beneficial ones the card names.

    `When.EONT` is the printed window."""
    c.considered_bloodied(on=c.me, until=When.EONT)


@power(
    "i828p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    trigger="you hit with an attack using the weapon",
    on=Trigger(Hit, by_this("i828p1"), "you hit with the weapon"),
)
def i828p1(c: Cast) -> None:
    """"Cannot teleport" is `c.forbid(keyword=Keyword.TELEPORTATION)`, the
    half of that verb that bars rows *having* the keyword. It hangs on the
    aberrant branch and on the restraint's own clock, as printed."""
    c.dazed(until=When.EONT)
    if "aberrant" in c.kinds_of():
        c.condition(Condition.RESTRAINED, until=When.EONT)
        c.forbid(keyword=Keyword.TELEPORTATION, until=When.EONT)


@power(
    "i834x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i834x1(c: Cast) -> None:
    """Pays out when one of the weapon's dice comes up at its highest face.

    **Written, and the marker's last standing objection was a count that
    was wrong.** It said parsing `Roll.expr` for the face count *"would be
    the first copy"* of a read `rng.normalise` exists to stop. It is the
    **fourth**: `implement_c._maximum_damage` does exactly this read and
    its own docstring names `powers/seeker.extra_dice` and
    `implement_b._one_more_die` as the other two. `_a_top_face_rolled`
    above is that read with `any` for `all`, which is the only difference
    between this card and that one. If the duplication is the real
    objection the answer is a public `faces_of` reader, which is an engine
    change and not a row's to make -- it is not a reason to refuse the
    row, and it was a marker (`rng.Roll.faces`) that could never have gone
    green, since `blocked._one` reads the public surface.

    The earlier half of the re-pointing already stood: `DamageRolled`
    carries its live `Roll` as a plain attribute since `#703`, which
    `c.reroll_faces` and `c.set_damage_faces` both read off it.

    **A separate packet, not a bigger roll.** *"The target takes extra
    damage"* is this file's `c.flat`/`c.damage` case rather than its
    `c.bonus` one, and twice the enhancement is a fixed number, so
    `c.flat` and not `c.damage`. Untyped, because the card names no type.

    `ev.target` and not `c.target`: this is armed as a standing watch on a
    Property, so there is no target of its own -- the creature that took
    the blow is on the event. The weapon itself is not gated, per the
    file's first judgement: the damage context carries no weapon and the
    character is holding this one for as long as the Property is armed.
    """
    me = c.me

    def rolled_high(ev: DamageRolled) -> None:
        if ev.source != me or not _a_top_face_rolled(ev):
            return
        # Read in the handler rather than closed over at arming: the
        # enhancement is the held weapon's, and what is held can change.
        c.flat(2 * c.enhancement, on=ev.target, hit=ev)

    c.watch(DamageRolled, rolled_high, until=When.ENCOUNTER, label=c.ref)


@power(
    "i845p1",
    level=3,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    trigger="you hit an enemy with a primal attack power using this weapon",
    on=Trigger(
        Hit, both(by_this("i845p1"), by_keyword(Keyword.PRIMAL)), "you hit with a primal power",
        creature=True,
    ),
)
def i845p1(c: Cast) -> None:
    c.push(1)
    c.shift(1)
    for a in c.within(5, side="team"):
        c.shift(1, who=a)


@power(
    "i867x1",
    level=3,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i867x1(c: Cast) -> None:
    """The moment of granting needs no event: the attack context carries
    `granted_by`, so the bonus sits on each ally and is gated on the swing
    having been handed over by the wielder."""
    for ally in c.allies():
        c.bonus(
            "attack",
            1,
            kind="item",
            on=ally,
            until=When.ENCOUNTER,
            when=lambda ctx: ctx["granted_by"] == c.me,
        )


# -- level 4 ----------------------------------------------------------------


@power(
    "i1043p1",
    level=4,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(20),
    no_provoke=True,
    target=ONE_CREATURE,
    keywords=[Keyword.NECROTIC],
    trigger="you hit with the weapon",
    on=Trigger(Hit, by_this("i1043p1"), "you hit with the weapon"),
)
def i1043p1(c: Cast) -> None:
    """The burn and the penalty to its saves are one hold, not two: applied
    separately the victim would get two saving throws."""
    c.condition(
        until=When.SAVE_ENDS, save_mod=-2, ongoing=(5, DamageType.NECROTIC)
    )


@power(
    "i1096p1",
    level=4,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.TELEPORTATION, Keyword.AUGMENTABLE],
    trigger="you hit an enemy with an attack using this weapon",
    on=Trigger(Hit, by_this("i1096p1"), "you hit an enemy with this weapon", creature=True),
)
def i1096p1(c: Cast) -> None:
    """The destination is named, so the square is worked out here rather
    than left to the mover's decider. The augment only restates the
    combat-advantage clause the base effect already has."""
    foe = c.target
    if foe is None:
        return
    allies = c.allies()
    if allies:
        ally = c.choose(allies, "who the enemy lands beside")
        spots = _free_beside(c, ally)
        if spots:
            c.teleport(20, who=foe, to=spots[0])
    c.grants_advantage(until=When.EONT)


@power(
    "i1174x1",
    level=4,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1174x1(c: Cast) -> None:
    c.as_implement(only=("bard",), on=c.me)


@power(
    "i1231x1",
    level=4,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1231x1(c: Cast) -> None:
    """Fire and necrotic, but only against a creature already vulnerable
    to one of them.

    **The old note said this was unwritable and it was right about the
    reason and wrong about the fix.** It read: *"the recolour is decided by
    the target, and `c.deals` retypes every swing from the attacker's side,
    which no gate on the attacker can fix"* (#613). The hold does still sit
    on the attacker -- that part was never the problem. What was missing is
    that nothing *asked about the blow* once it was laid: every narrowing
    `c.deals` had lived in its pipe-delimited label, and a label cannot
    hold a question.

    `when=` is that question, asked inside `_retyped` as the blow is
    coloured, with the victim in the context. So the same standing hold
    answers differently for the next creature, which is what the card
    prints.

    **Both types, not a choice between them.** `dtypes=` is the "several
    types at once" form -- `types = tuple(dict.fromkeys(dtypes)) or
    (dtype,)` -- so the blow is fire *and* necrotic, and a creature
    vulnerable to either takes it as both. Reading it as a pick would have
    paid the lower of the two vulnerabilities on a creature that has both.

    `c.vulnerabilities(on=)` is the reader, and it answers for the live
    creature rather than the printed stat block, so a vulnerability laid
    mid-fight counts.
    """
    me = c.me

    def already_vulnerable(ctx: dict) -> bool:
        """Does the creature being hit have either vulnerability?

        Reads `ctx["target"]` rather than `c.target`, because the hold
        outlives the use that laid it and `c.target` would be whoever was
        being hit *then*.
        """
        victim = ctx.get("target")
        if not isinstance(victim, int):
            return False
        held = c.vulnerabilities(on=victim)
        return bool(held.get(DamageType.FIRE) or held.get(DamageType.NECROTIC))

    c.deals(
        dtypes=(DamageType.FIRE, DamageType.NECROTIC),
        on=me,
        when=already_vulnerable,
    )


@power(
    "i1231p1",
    level=4,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(20),
    no_provoke=True,
    target=ONE_CREATURE,
    keywords=[Keyword.FIRE, Keyword.NECROTIC],
    trigger="you hit an enemy with this weapon",
    on=Trigger(Hit, by_this("i1231p1"), "you hit an enemy with this weapon", at_once=True,
               creature=True),
)
def i1231p1(c: Cast) -> None:
    """One blow that is fire and necrotic at once -- shrugged off only as
    far as the target resists both, which is the printed rule."""
    c.flat(2 * c.enhancement, dtypes=(DamageType.FIRE, DamageType.NECROTIC), hit=c.trigger)
    c.dazed(until=When.EONT)


@power(
    "i1460p1",
    level=4,
    cls=ITEM,
    usage=DAILY,
    action=ActionType.IMMEDIATE_REACTION,
    reach=Melee(1),
    target=ONE_CREATURE,
    trigger="you hit with a melee attack using this weapon",
    on=Trigger(Hit, both(by_this("i1460p1"), by_melee), "you hit with a melee attack"),
)
def i1460p1(c: Cast) -> None:
    c.immobilized(until=When.SONT)
    c.immobilized(on=c.me, until=When.SONT)


@power(
    "i1502x1",
    level=4,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1502x1(c: Cast) -> None:
    def on_kill(ev: Dropped) -> None:
        if not by_this("i1502x1")(c.world, c.me, ev):
            return
        for e in c.within(1, side="enemy"):
            c.prone(on=e)

    c.watch(Dropped, on_kill, until=When.ENCOUNTER, waits=True)


@power(
    "i1507x1",
    level=4,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1507x1(c: Cast) -> None:
    """`hand` rides the `Hit` as a plain attribute, like `opportunity`, so
    it is read with `getattr`. The tally is per turn and per enemy, and the
    penalty is installed on the enemy gated on the attack coming back at
    the wielder -- an "attack" modifier is read off the attacker."""
    me = c.me
    struck: dict[int, set[str]] = {}

    def landed(ev: Hit) -> None:
        if ev.attacker != me:
            return
        hands = struck.setdefault(ev.target, set())
        hand = getattr(ev, "hand", "main")
        if hand in hands:
            return
        hands.add(hand)
        if len(hands) > 1:
            c.penalty("attack", 2, on=ev.target, until=When.EONT,
                      when=lambda ctx: ctx["target"] == me)

    def fresh(ev: TurnStart) -> None:
        if ev.actor == me:
            struck.clear()

    c.watch(Hit, landed, until=When.ENCOUNTER)
    c.watch(TurnStart, fresh, until=When.ENCOUNTER)


@power(
    "i1633x1",
    level=4,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1633x1(c: Cast) -> None:
    """Answered on the hold landing rather than on the hit: the burn is
    applied by the attack's *body*, which runs after `Hit` has been
    announced, so a watch on the hit finds nothing yet to raise. The
    re-entry guard matters -- lifting a burn lays another hold, which is
    the same event again."""
    plus = c.enhancement
    busy = {"in": False}

    def on_hold(ev: EffectApplied) -> None:
        if ev.source != c.me or busy["in"]:
            return
        busy["in"] = True
        try:
            _raise_ongoing(c, ev.target, plus)
        finally:
            busy["in"] = False

    c.watch(EffectApplied, on_hold, until=When.ENCOUNTER)


@power(
    "i1699x1",
    level=4,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1699x1(c: Cast) -> None:
    """`c.forces` is handed `how`, so a push can be lengthened without also
    lengthening pulls and slides, which the card does not grant."""
    c.forces(
        1,
        on=c.me,
        until=When.ENCOUNTER,
        when=lambda ctx: ctx.get("how") == Forced.PUSH,
    )


@power(
    "i1699p1",
    level=4,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    trigger="you push a target with a weapon power or a critical hit",
    on=Trigger(ForcedMove, _moved_with("i1699p1", _pushed_by_me),
               "you push a target"),
)
def i1699p1(c: Cast) -> None:
    """Declared `SELF`: the shove event names no attacker, so a
    single-target enemy row would be aimed by the auto-targeter."""
    shoved = getattr(c.trigger, "target", None)
    if shoved is not None:
        c.prone(on=shoved)


@power(
    "i1762p1",
    level=4,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.SLEEP],
    trigger="you hit with the weapon",
    on=Trigger(Hit, by_this("i1762p1"), "you hit with the weapon"),
)
def i1762p1(c: Cast) -> None:
    """The secondary attack has a flat bonus rather than an ability, so it
    is rolled in the body. `escalate` is the printed "first failed save",
    and it fires on every failed save rather than only the first -- a
    difference that costs the target nothing it was not already going to
    suffer on the next one."""
    plus = get(c.ref).level + c.enhancement
    foe = c.target
    if foe is None or not c.attack(plus, WILL).hit:
        return
    c.condition(
        Condition.SLOWED,
        until=When.SAVE_ENDS,
        escalate=lambda eff: c.unconscious(on=foe, until=When.SAVE_ENDS),
    )


@power(
    "i1820x1",
    level=4,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1820x1(c: Cast) -> None:
    """A basic attack is at-will, so the two halves of the printed list are
    one gate. Whether a stance is up is asked when the modifier is read,
    which is the moment the card means."""

    def gate(ctx: dict[str, Any]) -> bool:
        if c.world.effects.stance_of(c.me) is None:
            return False
        p = get(ctx.get("power") or "")
        return p is not None and p.usage is Usage.AT_WILL

    c.bonus("attack", 1, on=c.me, until=When.ENCOUNTER, when=with_this(c, gate))


@power(
    "i1820p1",
    level=4,
    cls=ITEM,
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
)
def i1820p1(c: Cast) -> None:
    """Two stances at once.

    **The marker named a parameter and the card is an allowance.**
    `c.stance(keep=)` would be a flag on one call, which is the wrong
    shape twice over: the rows that take a stance are somebody else's and
    must not change, and the permission outlives any one of them -- *"you
    can have two stances active at the same time"* is a standing fact
    about the wielder for the rest of the encounter.

    So `c.stance` reads an allowance -- one, plus `c.more_stances` --
    and sheds the **oldest** stances until what is standing fits. Oldest,
    because the printed sentence is about keeping what you have while
    adding to it; shedding the stance just taken would make the second
    one unreachable.

    **"While you wield this weapon" is a closure and not a context
    read.** `c.stance` asks with an empty context -- a stance is assumed
    by a body, not resolved against a swing -- so a gate reading a key
    could only ever be False. The closure asks the hand instead, and is
    re-asked every time another stance is taken, which is what *while*
    means: put the weapon away and the next stance sheds the first.

    `c.my_weapon()` is the object this block sits on, matched by
    `Weapon.item` rather than by whatever magic is in hand, and `Gear.held`
    is what says it is still in a hand rather than on the belt.
    """
    def still_wielded(_ctx: dict[str, Any]) -> bool:
        mine = c.my_weapon()
        gear = c.world.get(c.me, Gear)
        if mine is None or gear is None:
            return False
        return any(w.ref == mine.ref for w in gear.held)

    c.more_stances(1, on=c.me, until=When.ENCOUNTER, when=still_wielded)


@power(
    "i1840x1",
    level=4,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1840x1(c: Cast) -> None:
    """Pays out only while a particular kind of shape is held.

    **Written, and the marker's last reason was still half wrong.** The
    note here used to say this row asks "whether a *power* belongs to a
    class's form, which is a keyword on the power rather than a state on
    the creature". It is the other way round: the card reads "while you're
    in a **guardian form**", which is a state, and nothing in the tree
    grants one.

    `Keyword.GUARDIAN_FORM` exists and **0 rows carry it**. The reason given
    here was that "every power that prints it is level 11+ and the tier
    filter cuts them before they reach a row -- #484", and **that is false**.
    Measured against the compendium, keyword line by keyword line:

        guardian form, on a printed keyword line      0 powers, any level
        beast form, the same question               107 powers

    So the enum member has no printed basis at all and this is not a tier
    casualty. 21 heroic powers do print the phrase -- which is what made the
    old reading look right -- but they print it as **prose in their Effect
    line**, "you assume the guardian form of <x>", and their keyword lines
    read `Polymorph, Primal`.

    **Those 21 are written and finished**, and they are what this card means.
    They lay the form through one door, `warden.assume`, as
    `c.stance(label=c.ref)` -- so a live guardian form is a stance labelled
    with the *power's own ref* and nothing records that it belongs to a
    family.

    So the question is a **membership test over those twenty refs**, which
    wanted no facility at all: `warden.in_any_form` is `warden.in_form`'s
    single-ref check over `warden.FORMS`, beside the rows that are the
    family and in the one file that already holds the single-ref version.

    `query.in_form` is **not** that reader and is not used here -- it
    answers **True when no shape is recorded**, by a documented and correct
    convention, so a bare call would pay this item out for every character
    who has never changed shape. That is the wide-direction fault
    `i1093p1` was fixed for in the same issue.

    The form is read in the `when=` closure rather than gating the body:
    the bonus stands for the fight and comes and goes as the shape does,
    which is `p2724`'s shape for the same sentence. Untyped, because the
    card prints no type word in front of the number. #478.
    """
    me = c.me
    c.bonus(
        "damage", c.con_mod, on=me, until=When.ENCOUNTER,
        when=with_this(c, lambda ctx: in_any_form(c.world, me)),
    )


@power(
    "i1846x1",
    level=4,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1846x1(c: Cast) -> None:
    """A Channel Divinity power is not a keyword -- it is the shared
    `group=` allowance the four classes' rows declare and `dsl._group_spent`
    enforces, so `get(ref).group` recognises one off `PowerUsed`."""
    from combat_engine.content.features import CHANNEL_DIVINITY

    amount = c.cha_mod + c.enhancement

    def on_use(ev: PowerUsed) -> None:
        if ev.actor != c.me:
            return
        p = get(ev.power or "")
        if p is None or p.group != CHANNEL_DIVINITY:
            return
        near = c.within(10, side="ally")
        if near:
            c.heal(amount, on=c.choose(near, "who is mended"))

    c.watch(PowerUsed, on_use, until=When.ENCOUNTER)


@power(
    "i1846p1",
    level=4,
    cls=ITEM,
    usage=DAILY,
    action=STANDARD,
    reach=PERSONAL,
    target=SELF,
)
def i1846p1(c: Cast) -> None:
    """"An additional use of Channel Divinity" is the shared `group=`
    allowance, and `c.expended(group=)` was written for exactly this: it
    names the ref `c.restore_use` needs. `dsl._group_spent` reads the same
    tally, so handing one row back opens the budget again."""
    from combat_engine.content.features import CHANNEL_DIVINITY

    spent = c.expended(group=CHANNEL_DIVINITY)
    if spent:
        pick = c.choose(spent, "which one comes back")
        if pick is not None:
            c.restore_use(pick)


@power(
    "i1924p1",
    level=4,
    cls=ITEM,
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
)
def i1924p1(c: Cast) -> None:
    """"Per plus" is the item's own enhancement, never a written number."""
    c.bonus(
        "damage",
        0,
        dice=f"{max(1, c.enhancement)}d6",
        on=c.me,
        until=When.ENCOUNTER,
        once=True,
        when=lambda ctx: ctx.get("target") is not None
        and c.marked(on=ctx["target"]),
    )


@power(
    "i1935p1",
    level=4,
    cls=ITEM,
    usage=DAILY,
    action=ActionType.IMMEDIATE_REACTION,
    reach=PERSONAL,
    target=SELF,
    trigger="an enemy provokes an opportunity attack",
    on=Trigger(
        OpportunityWindow,
        lambda world, me, ev: ev.actor == me,
        "an enemy provokes you",
    ),
)
def i1935p1(c: Cast) -> None:
    """The window names both ends, so the extra swing goes at the creature
    that provoked and nowhere else."""
    who = getattr(c.trigger, "provoker", None)
    if who is not None:
        c.basic(on=who)


@power(
    "i2185p1",
    level=4,
    cls=ITEM,
    usage=DAILY,
    action=ActionType.IMMEDIATE_REACTION,
    reach=Ranged(20),
    no_provoke=True,
    target=ONE_CREATURE,
    trigger="an enemy hits you with a melee or a close attack",
    on=Trigger(Hit, both(targets_me, by_melee), "an enemy hits you in melee"),
)
def i2185p1(c: Cast) -> None:
    """`by_melee` counts close bursts and blasts as melee, which is the
    printed pair."""
    foe = c.target
    if foe is None:
        return
    c.no_provoke(on=c.me, until=When.EOT)
    if c.basic(on=foe, ranged=True) and c.landed:
        c.push(2, on=foe)


@power(
    "i2409x1",
    level=4,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2409x1(c: Cast) -> None:
    """A holy symbol is an implement by another name."""
    c.as_implement(only=("divine", "vampire"), on=c.me)


@power(
    "i2409p1",
    level=4,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    trigger="you score a critical hit against a target",
    on=Trigger(Hit, _crit_by_me, "you score a critical hit", at_once=True),
)
def i2409p1(c: Cast) -> None:
    """Both halves of the trade now. **The marker said "nothing declines a
    critical" and `c.crit_becomes` is exactly that door** -- #861 built it
    for `feats.general.f281b`, whose whole printed effect is the same
    demotion, and this row was left paying the hold *and* keeping the
    critical. Strictly stronger than print, which is the fault worth
    naming: the card trades the one for the other.

    **The window is the half that had to be checked rather than assumed.**
    `c.crit_becomes` writes `AttackResult.critical`, and that is only worth
    anything while the dice are still unrolled. `resolve.attack` announces
    `Hit` after `settle` and *before* the body's damage line, and
    `triggers.WINDOW_OF` puts a `FREE` action in `Window.AFTER` of its
    event -- which is still inside the emit, so the demotion lands before
    anything reads `c.crit`. Measured on one forced natural 20, the row
    held against the row forbidden: **13 damage against 39**, with
    `CritChanged(by='i2409p1', critical=False)` in the log only on the
    first and the hold landing only on the first.

    Demoted, not merely stripped of the item rider: `f281b`'s note is that
    clearing the flag is "ordinary dice, and none of the riders a critical
    pays", and the printed sentence gives up the whole of a critical's
    extra damage rather than one source of it."""
    c.crit_becomes(False)
    c.condition(Condition.DOMINATED, until=When.EONT)


@power(
    "i2418x1",
    level=4,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2418x1(c: Cast) -> None:
    """"An attack power that doesn't have a damage type" is `from_=UNTYPED`
    -- see `i3147x1` for why that is an argument rather than the default,
    and #613. Unlike that card this one is not scoped to ranged attacks, so
    it names no scope."""
    c.deals(DamageType.THUNDER, on=c.me, until=When.ENCOUNTER,
            from_=DamageType.UNTYPED, when=with_this(c))

    def on_hit(ev: Hit) -> None:
        p = get(ev.power)
        typed = p is not None and any(
            w.value in {d.value for d in DamageType} for w in keywords_of(c.world, c.me, p))
        if not typed and by_this("i2418x1")(c.world, c.me, ev):
            c.condition(Condition.DEAFENED, on=ev.target, until=When.EONT)

    c.watch(Hit, on_hit, until=When.ENCOUNTER)


@power(
    "i2418p1",
    level=4,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(20),
    no_provoke=True,
    target=ONE_CREATURE,
    trigger="you hit an enemy with this weapon",
    on=Trigger(Hit, by_this("i2418p1"), "you hit an enemy with this weapon", creature=True),
)
def i2418p1(c: Cast) -> None:
    foe = c.target
    if foe is None:
        return
    c.vulnerable(5, DamageType.THUNDER, until=When.SAVE_ENDS)
    for e in c.within(1, of=foe):
        if e == foe:
            continue
        c.condition(Condition.DEAFENED, on=e, until=When.EONT)
        c.vulnerable(5, DamageType.THUNDER, on=e, until=When.EONT)


@power(
    "i2486x1",
    level=4,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2486x1(c: Cast) -> None:
    c.bonus(AC, 1, kind="shield", on=c.me, until=When.ENCOUNTER)


@power(
    "i2694p1",
    level=4,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.LIGHTNING],
    trigger="you hit an enemy with a lightning or thunder power",
    on=Trigger(
        Hit,
        both(by_this("i2694p1"),
             either(by_keyword(Keyword.LIGHTNING), by_keyword(Keyword.THUNDER))),
        "you hit with a lightning or thunder power",
        creature=True,
    ),
)
def i2694p1(c: Cast) -> None:
    """"Save ends both" is one hold carrying the condition and the burn
    together, so a single throw shakes off both or neither."""
    c.prone()
    c.condition(
        Condition.DEAFENED,
        until=When.SAVE_ENDS,
        ongoing=(5, DamageType.LIGHTNING),
    )


@power(
    "i2723x1",
    level=4,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
)
def i2723x1(c: Cast) -> None:
    """Bright light out to 20 squares, or dim light at a range you choose.

    **"Light and darkness are not modelled. Inert by choice" was the whole
    docstring and it stopped being true.** `query.light_level` reads
    `Grid.light`, darkening zones and carried radii, and
    `light_concealment` turns a level into a `Cover` the attack path takes
    the larger of. #686.

    The bright half is `c.light`, and on a board nothing has darkened it is
    inert -- which is the honest answer for a torch in daylight and is
    `c.light`'s own stated position, not a reason to declare the row inert.
    The moment anything darkens a square it plays.

    **"You control the brightness and range" is written now** (#687), and
    it is a real choice rather than a formality: dim light conceals, so a
    wielder who wants to be hard to hit would choose it over the bright 20.

    The card gives a ceiling -- "up to 20 squares" -- and no steps, so the
    settings offered are the ones the other cards in this family print: the
    full 20, a close 5, and off, at each brightness. Offering every integer
    from 1 to 20 twice over would be a menu nobody reads and no card asks
    for."""
    c.illuminate((Light.BRIGHT, 20), (Light.BRIGHT, 5),
                 (Light.DIM, 20), (Light.DIM, 5), None,
                 on=c.me, until=When.ENCOUNTER)


@power(
    "i2723p1",
    level=4,
    cls=ITEM,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.RADIANT],
)
def i2723p1(c: Cast) -> None:
    c.endable(c.deals(DamageType.RADIANT, on=c.me, until=When.ENCOUNTER), FREE)


@power(
    "i2723p2",
    level=4,
    cls=ITEM,
    usage=DAILY,
    action=STANDARD,
    reach=CloseBurst(1),
    target=EACH_ENEMY,
    keywords=[Keyword.RADIANT, Keyword.WEAPON],
    attack=Attack(STR, vs=REF),
)
def i2723p2(c: Cast) -> None:
    """The enhancement rides on the roll as a printed extra, which
    `c.strike(plus=)` takes without inventing a modifier for it."""
    if c.strike(plus=c.enhancement):
        c.damage("1d8", dtype=DamageType.RADIANT)


@power(
    "i2729p1",
    level=4,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(20),
    no_provoke=True,
    target=ONE_CREATURE,
    trigger="you hit an enemy with a ranged attack using this weapon",
    on=Trigger(Hit, both(by_this("i2729p1"), by_ranged), "you hit with a ranged attack",
               creature=True),
)
def i2729p1(c: Cast) -> None:
    """`c.cannot_attack` bars everything or one named victim and takes no
    gate, but it is only an `AttackDeclared` veto -- so the same veto is
    written here with the distance in it, measured from the anchor at the
    moment of the swing rather than at the moment of the hold."""
    anchor = c.target
    if anchor is None:
        return
    for foe in c.within(3, of=anchor, side="enemy"):

        def refuse(ev: AttackDeclared, who: int = foe) -> None:
            p = get(ev.power or "")
            reaching = p is not None and p.reach.kind in (
                "ranged",
                "area_burst",
            )
            if (
                ev.attacker == who
                and reaching
                and ev.target != anchor
                and ev.target not in c.within(3, of=anchor)
            ):
                ev.cancel("too far from the pinned enemy")

        c.watch(
            AttackDeclared,
            refuse,
            until=When.EONT,
            window=Window.BEFORE,
            on=foe,
        )


@power(
    "i2842x1",
    level=4,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2842x1(c: Cast) -> None:
    """"Add the proficiency bonus and enhancement bonus of this weapon to
    your attack roll when making a bull rush."

    **The point of the sentence is that a bull rush gets neither.** It is
    Strength against Fortitude with no weapon modifiers at all -- `c.bull_rush`
    rolls `c.attack(c.str_, FORT)` longhand for exactly that reason -- so this
    property is not a bonus on top of the usual weapon terms, it is the only
    place they appear. An implementation that added a flat +2 would be right
    for a common weapon and wrong for every other, which is the quiet way to
    get this one wrong.

    `c.my_weapon()` is the read: both numbers come off the one object this
    block is enchanting, matched by `Weapon.item`, rather than off whatever
    magic is in the other hand.

    Laid as a `when=` gate on `as_` and not as a trigger, because there is no
    moment here -- it is a standing term that answers only when the attack
    being rolled is a bull rush.

    **Two calls, because the card names two bonus types.** Written first as
    one `kind="item"` bonus of the sum, which `bonuses.py` caught against the
    printed words -- and it was right to: proficiency and enhancement are
    separate types, and folding them into a third makes the pair stack with
    anything typed that a later row lays on the same roll. Nothing collides
    on a bull rush today, since the manoeuvre takes no weapon terms at all;
    the stacking rule is what keeps that true tomorrow.
    """
    own = c.my_weapon()
    if own is None:
        return
    bull_rush = lambda ctx: ctx.get("as_") == "bull_rush"  # noqa: E731
    c.bonus("attack", own.proficiency, kind="proficiency", on=c.me,
            until=When.ENCOUNTER, when=bull_rush)
    c.bonus("attack", own.enhancement, kind="enhancement", on=c.me,
            until=When.ENCOUNTER, when=bull_rush)


@power(
    "i2842p1",
    level=4,
    cls=ITEM,
    usage=DAILY,
    action=STANDARD,
    reach=CloseBurst(2),
    target=EACH_OTHER,
    keywords=[Keyword.WEAPON],
    attack=Attack(STR, vs=FORT),
)
def i2842p1(c: Cast) -> None:
    if c.strike(plus=c.enhancement):
        c.prone()


@power(
    "i2853p1",
    level=4,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(20),
    no_provoke=True,
    target=ONE_CREATURE,
    keywords=[Keyword.FEAR],
    trigger="you hit with the weapon",
    on=Trigger(Hit, by_this("i2853p1"), "you hit with the weapon"),
)
def i2853p1(c: Cast) -> None:
    """A penalty takes no bonus type, by the rule."""
    for d in (AC, FORT, REF, WILL):
        c.penalty(d, 2, until=When.SAVE_ENDS)


@power(
    "i2878p1",
    level=4,
    cls=ITEM,
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.THUNDER],
)
def i2878p1(c: Cast) -> None:
    """The same card as `i1300p1` a level up, against Fortitude and with
    the weapon's own damage rather than an ongoing burn. Written with it:
    see that row for why `c.next_attack_becomes()` was two mechanisms and
    this is the other one.

    **"Thunder damage equal to the normal damage" is a replacement and not
    a retype**, which is why it goes through `damage=` rather than
    `c.deals(dtypes=)`. The two read the same on this card and would come
    apart on the next: a retype standing on the creature would also colour
    the *next* basic attack, and the hold here is spent by this one.

    The recipe is `_ranged_basic`'s own -- `c.w(1)` and `c.attack_mod`, read
    off the `Cast` of the attack being made rather than off this row's, so
    it follows whichever ability the weapon in hand resolved to and
    whichever weapon that is. Writing the numbers here would have frozen
    both at the moment the daily was spent.

    The burst stays 1: `burst 2` is Level 14 and `burst 3` is Level 24,
    which is out of band. #712."""
    c.becomes_burst(
        1,
        vs=Defense.FORT,
        damage=lambda using: using.damage(
            using.w(1), using.attack_mod, dtype=DamageType.THUNDER
        ),
    )


@power(
    "i2901p1",
    level=4,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    trigger="you hit an enemy with a sorcerer attack power using this dagger",
    on=Trigger(
        Hit, _of_class("sorcerer", attacking=True), "you hit with a sorcerer attack",
        creature=True,
    ),
)
def i2901p1(c: Cast) -> None:
    """The parity is chosen when the daily is spent rather than per later
    hit, because a hold cannot ask a question at the moment it is read."""
    pick = c.choose(["even", "odd"], "which way the rolls should read")
    if pick is not None:
        c.treat_roll_as(pick, on=c.me, until=When.ENCOUNTER)


@power(
    "i2941x1",
    level=4,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2941x1(c: Cast) -> None:
    """**Written.** The whole content of this property is the material,
    and a material is a weapon property: `c.gains_property` writes it onto
    the per-character `Gear.weapons` copy, where `_high_crit`,
    `_weapon_is` and `regeneration(unless_struck_by=)` all read it. The
    marker blamed the compendium, which prints the sentence in full."""
    own = c.my_weapon()
    if own is not None:
        c.gains_property("silvered", ref=own.ref, on=c.me)


@power(
    "i2941p1",
    level=4,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    trigger="you make an attack with this weapon",
    on=Trigger(
        AttackDeclared, by_this("i2941p1"), "you make an attack", window=Window.BEFORE
    ),
)
def i2941p1(c: Cast) -> None:
    """`AttackDeclared.vs` is mutable and read back after the window, so the
    defence moves; `c.restore_use` is the "not expended" half, hung on the
    `Miss` the same swing produces. Declared FREE rather than the printed
    standard action because it answers a swing already under way -- a
    standard action of its own would cost the attack it is modifying."""
    ev = c.trigger
    if ev is None:
        return
    pick = c.choose([FORT, REF], "which defence the blade finds")
    ev.vs = pick if pick is not None else FORT

    def missed(m: Miss) -> None:
        if m.attacker == c.me:
            c.restore_use(c.ref)

    c.watch(Miss, missed, until=When.EOT, once=True)


@power(
    "i2946x1",
    level=4,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2946x1(c: Cast) -> None:
    """Which burn the save is against *is* readable: `durations.save` hands
    the roll a context naming the ongoing damage and its types, so the
    penalty bites only on the printed one."""
    c.as_implement(only=("bard",), on=c.me)
    plus = c.enhancement

    def on_hit(ev: Hit) -> None:
        if by_this("i2946x1")(c.world, c.me, ev):
            c.penalty(
                "save",
                plus,
                on=ev.target,
                until=When.ENCOUNTER,
                once=True,
                when=_vs_ongoing(DamageType.THUNDER),
            )

    c.watch(Hit, on_hit, until=When.ENCOUNTER)


@power(
    "i2946p1",
    level=4,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.THUNDER],
    trigger="you hit an enemy using this weapon",
    on=Trigger(Hit, by_this("i2946p1"), "you hit an enemy with this weapon", creature=True),
)
def i2946p1(c: Cast) -> None:
    """"While the target is taking this damage" is the burn's own hold now,
    so the span is exact rather than the same in every case but one.

    The docstring used to name that exception itself -- *"the same span in
    every case but a save that ends it early"* -- and a save ending it
    early is the commonest way a burn goes. `c.bonus(onto=)` (#1312) hangs
    the modifier on the burn, and `Effects.pin` takes the holder
    separately from the hold, so the bonus sits on **this wielder** while
    its clock is the **victim's** saving throw. #1326."""
    foe = c.target
    if foe is None:
        return
    burn = c.ongoing(5, DamageType.THUNDER)
    if burn is None:
        return
    c.bonus("attack", 2, kind="item", on=c.me, onto=burn, when=_aimed_at(foe))


@power(
    "i2959x1",
    level=4,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2959x1(c: Cast) -> None:
    """`Bloodied` names only the creature, but `resolve.hurt` emits the
    `DamageApplied` that crossed the line immediately before it and with
    nothing in between -- and that one carries `source` and the row. Which
    class the row belonged to is `get(ref).cls`."""

    def crossed(ev: Any, ref: str) -> None:
        p = get(ref or "")
        if p is not None and p.cls == "seeker" and p.reach.kind == "ranged":
            c.shift(1)

    _bloodied_by_me(c, crossed)


@power(
    "i2959p1",
    level=4,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(20),
    no_provoke=True,
    target=ONE_CREATURE,
    trigger="you hit an enemy with an attack using this weapon",
    on=Trigger(Hit, by_me, "you hit an enemy with this weapon", at_once=True, creature=True),
)
def i2959p1(c: Cast) -> None:
    """"The attack ignores the enemy's immunities and resistances", so it
    is gated on that enemy. Held to the end of the turn rather than to
    the one blow: `Hit` is announced before the body rolls its damage, so
    the free action answering it lands in time, and a seeker power with
    two damage lines would otherwise cover only the first."""
    foe = c.trigger.target
    c.ignore_resistance(
        None, on=c.me, until=When.EOT, immunity=True,
        when=lambda ctx: ctx.get("target") == foe,
    )


@power(
    "i2990x1",
    level=4,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2990x1(c: Cast) -> None:
    c.as_implement(only=("paladin", "avenger"), on=c.me)


@power(
    "i2990p1",
    level=4,
    cls=ITEM,
    action=MINOR,
    reach=PERSONAL,
    target=NO_TARGET,
)
def i2990p1(c: Cast) -> None:
    """Bright light out to 4 squares until ended.

    **"Light is not modelled. Inert by choice" was the whole docstring and
    it stopped being true** -- see `i2723x1` beside this and #686.

    "Until you end this effect as a minor action" is the encounter horizon
    plus `c.endable`, which is the standing verb for a hold its owner can
    drop. Inert on a lit board and real on a darkened one, which is what
    bright light is."""
    held = c.light(4, on=c.me, until=When.ENCOUNTER)
    if held is not None:
        c.endable(held, ActionType.MINOR)


@power(
    "i2990p2",
    level=4,
    cls=ITEM,
    usage=ENCOUNTER,
    action=ActionType.IMMEDIATE_REACTION,
    reach=PERSONAL,
    target=SELF,
    trigger="an ally adjacent to you is attacked by an enemy adjacent to you",
    on=Trigger(
        AttackDeclared,
        lambda world, me, ev: (
            ev.target != me
            and ev.target in query.allies(world, me)
            and query.adjacent(world, me, ev.target)
            and query.adjacent(world, me, ev.attacker)
        ),
        "an adjacent enemy swings at an adjacent ally",
        window=Window.BEFORE,
    ),
)
def i2990p2(c: Cast) -> None:
    """Declared `SELF`, because the printed effect is about you and the
    ally rather than about the attacker the auto-targeter would pick."""
    ev = c.trigger
    ally = getattr(ev, "target", None)
    foe = getattr(ev, "attacker", None)
    if ally is not None:
        c.swap(ally)
    if foe is not None:
        c.grants_advantage(on=foe, until=When.EONT)


@power(
    "i3053p1",
    level=4,
    cls=ITEM,
    usage=ENCOUNTER,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    trigger="you hit an enemy with an arcane attack power using this weapon",
    on=Trigger(
        Hit, both(by_this("i3053p1"), by_keyword(Keyword.ARCANE)), "you hit with an arcane power",
        creature=True,
    ),
)
def i3053p1(c: Cast) -> None:
    c.mark(until=When.SAVE_ENDS)


@power(
    "i3058p1",
    level=4,
    cls=ITEM,
    action=STANDARD,
    reach=Melee(2),
    target=ONE_CREATURE,
    keywords=[Keyword.WEAPON, Keyword.LIGHTNING],
    attack=Attack(STR, vs=AC),
)
def i3058p1(c: Cast) -> None:
    """"Reach one greater than normal" is the row's own reach line, so it
    is declared rather than granted. Routed through `c.strike` rather than
    `c.basic`, because the extra square and the damage type are both
    properties of *this* swing."""
    if c.strike():
        c.damage(c.w(), c.str_mod, dtype=DamageType.LIGHTNING)


@power(
    "i3058p2",
    level=4,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.LIGHTNING],
    trigger="you hit with the weapon",
    on=Trigger(Hit, by_this("i3058p2"), "you hit with the weapon"),
)
def i3058p2(c: Cast) -> None:
    foe = c.target
    if foe is None:
        return
    c.push(2)
    c.damage("1d8", dtype=DamageType.LIGHTNING)
    for e in c.within(1, of=foe):
        if e != foe:
            c.damage("1d8", dtype=DamageType.LIGHTNING, on=e)


@power(
    "i3059x1",
    level=4,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i3059x1(c: Cast) -> None:
    """The oath is held as a named effect the avenger lays, and `oath.sworn`
    answers whether a creature is the one sworn against -- the same question
    the class's own rows ask, so there was nothing to add."""
    from combat_engine.content.powers.avenger.oath import sworn

    c.as_implement(only=("avenger",), on=c.me)
    dice = f"{max(1, c.enhancement)}d6"

    def on_kill(ev: Dropped) -> None:
        if ev.source == c.me and sworn(c.world, c.me, ev.actor):
            c.bonus("damage", 0, dice=dice, on=c.me, until=When.EONT, once=True,
                    when=with_this(c))

    c.watch(Dropped, on_kill, until=When.ENCOUNTER)


@power(
    "i3092x1",
    level=4,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i3092x1(c: Cast) -> None:
    """The hold does not announce what it carries, but the saving throw
    does: `durations.save` builds the roll a context naming the burn and
    its type. So the penalty is laid on whoever is hit and gated there,
    which also drops the recursion this row needed when it was matched off
    `EffectApplied` -- the penalty is no longer save-ends itself."""
    plus = c.enhancement

    def on_hit(ev: Hit) -> None:
        if by_this("i3092x1")(c.world, c.me, ev):
            c.penalty(
                "save",
                plus,
                on=ev.target,
                until=When.ENCOUNTER,
                when=_vs_ongoing(DamageType.UNTYPED),
            )

    c.watch(Hit, on_hit, until=When.ENCOUNTER)


@power(
    "i3092p1",
    level=4,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(20),
    no_provoke=True,
    target=ONE_CREATURE,
    trigger="you hit with the weapon",
    on=Trigger(Hit, by_this("i3092p1"), "you hit with the weapon"),
)
def i3092p1(c: Cast) -> None:
    c.ongoing(5)


@power(
    "i3141x1",
    level=4,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i3141x1(c: Cast) -> None:
    plus = c.enhancement

    def on_kill(ev: Dropped) -> None:
        if by_this("i3141x1")(c.world, c.me, ev):
            c.temp_hp(5 + plus, on=c.me)

    c.watch(Dropped, on_kill, until=When.ENCOUNTER)


@power(
    "i3141p1",
    level=4,
    cls=ITEM,
    usage=DAILY,
    action=ActionType.NONE,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.HEALING, Keyword.NECROTIC],
    trigger="you hit an enemy with an attack using this weapon",
    on=Trigger(Hit, by_this("i3141p1"), "you hit an enemy with this weapon", at_once=True,
               creature=True),
)
def i3141p1(c: Cast) -> None:
    """The heal is the damage the card actually dealt, not the number it
    was asked for -- resistance and immunity come off first."""
    dealt = c.flat(2 + c.enhancement, dtype=DamageType.NECROTIC, hit=c.trigger)
    c.heal(dealt, on=c.me)


@power(
    "i3150x1",
    level=4,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i3150x1(c: Cast) -> None:
    c.bonus(
        "skill:perception", c.enhancement, kind="item", on=c.me, until=When.ENCOUNTER
    )


@power(
    "i3150p1",
    level=4,
    cls=ITEM,
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
)
def i3150p1(c: Cast) -> None:
    """Knowing where the hidden are is truesight with a radius. Both verbs
    return the `Effect` they laid, and a sustain is `When.SUSTAIN` plus a
    cost on that effect -- the same two fields `c.effect(sustain=)` sets,
    so the printed "Sustain Minor" does have somewhere to attach."""
    for eff in (
        c.see_invisible(on=c.me, until=When.SUSTAIN),
        c.truesight(5, on=c.me, until=When.SUSTAIN),
    ):
        if eff is not None:
            eff.sustain_cost = MINOR


@power(
    "i3151p1",
    level=4,
    cls=ITEM,
    usage=ENCOUNTER,
    action=MOVE,
    reach=CloseBurst(5),
    target=Target(side="ally", count=2),
    keywords=[Keyword.TELEPORTATION],
    requires=_hit_a_weapon_blow_this_turn,
    requires_text="you must have hit an enemy with a weapon this turn",
)
def i3151p1(c: Cast) -> None:
    """Both halves hang on the same remembered blow, and both are written
    now.

    The note this replaces said the turn's hits were "a fact about
    nothing records, so the row is freely usable and the enemy is chosen
    rather than remembered". The log records it --
    `query.my_hits_this_turn` -- and the difference matters twice over:
    the Requirement was unenforced, **and** `c.choose` was picking any
    enemy where the card says *"the enemy you hit this turn"*. A free
    choice is strictly better than the printed line, since the remembered
    enemy may be the inconvenient one.

    **The most recent hit, not the first.** The card's "the enemy you hit
    this turn" is singular and the reader returns them oldest-first, so a
    turn with two blows takes the last -- the one the wielder just landed,
    which is what the sentence means when it is read beside a move
    action.

    "With this weapon" is as narrow as the engine can be here: the hit's
    power carries `Keyword.WEAPON`, and which *weapon* swung is not on the
    event. The wielder is holding this one -- it is the item's own power --
    so the only reading this misses is a character with a second weapon
    who hit with that instead. Named rather than silently widened."""
    hits = _my_weapon_hits(c)
    if not hits:
        return
    foe = hits[-1].target
    spots = _free_beside(c, foe)
    if spots and c.target is not None:
        c.teleport(20, who=c.target, to=spots[0])


@power(
    "i3152x1",
    level=4,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i3152x1(c: Cast) -> None:
    c.resist(1, on=c.me, until=When.ENCOUNTER)


@power(
    "i3152p1",
    level=4,
    cls=ITEM,
    usage=DAILY,
    action=ActionType.IMMEDIATE_INTERRUPT,
    reach=PERSONAL,
    target=SELF,
    trigger="you take damage from a melee attack that hits you",
    on=Trigger(
        DamageRolled,
        both(targets_me, by_melee),
        "a melee attack is about to hurt you",
        window=Window.BEFORE,
    ),
)
def i3152p1(c: Cast) -> None:
    """Answered on the roll rather than on the application: by the time
    the damage has landed there is nothing left to halve."""
    c.halve()


@power(
    "i3153p1",
    level=4,
    cls=ITEM,
    usage=DAILY,
    action=ActionType.NONE,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.FEAR],
    trigger="you hit an adjacent enemy with an attack using this weapon",
    on=Trigger(Hit, by_this("i3153p1"), "you hit an adjacent enemy with this weapon",
               creature=True),
)
def i3153p1(c: Cast) -> None:
    c.push(5)
    c.immobilized(until=When.SAVE_ENDS)


@power(
    "i3427x1",
    level=4,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i3427x1(c: Cast) -> None:
    """"One or more targets" needs no once-per-use guard: temporary hit
    points do not add, the larger simply stands."""
    plus = c.enhancement

    def on_hit(ev: Hit) -> None:
        if not by_this("i3427x1")(c.world, c.me, ev):
            return
        p = get(ev.power)
        if p is not None and set(_ELEMENTAL) & set(p.keywords):
            c.temp_hp(1 + plus, on=c.me)

    c.watch(Hit, on_hit, until=When.ENCOUNTER)


@power(
    "i3427p1",
    level=4,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=CloseBurst(2),
    target=NO_TARGET,
    keywords=[Keyword.ZONE],
    trigger="you use your second wind on your turn",
    on=Trigger(SecondWind, _my_second_wind, "you use your second wind"),
)
def i3427p1(c: Cast) -> None:
    """"For your enemies" is the zone plus a waiver for your own side --
    difficult going is the ground's property and has no side of its own."""
    z = c.zone(spread({c.here}, 2), difficult=True, until=When.EONT)
    c.ignores_difficult_in(z, side="team")


@power(
    "i3428x1",
    level=4,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i3428x1(c: Cast) -> None:
    plus = c.enhancement

    def on_hit(ev: Hit) -> None:
        if not by_this("i3428x1")(c.world, c.me, ev):
            return
        p = get(ev.power)
        if p is None or Keyword.FIRE not in p.keywords:
            return
        foe = c.whom(c.within(1, side="enemy"), "who else is hurt", to="harm", hp=1 + plus)
        if foe is not None:
            c.flat(1 + plus, dtype=DamageType.FIRE, on=foe)

    c.watch(Hit, on_hit, until=When.ENCOUNTER)


@power(
    "i3428p1",
    level=4,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.FIRE],
    trigger="you use your second wind on your turn",
    on=Trigger(SecondWind, _my_second_wind, "you use your second wind"),
)
def i3428p1(c: Cast) -> None:
    """The melee half of the gate is readable off the power's reach, and
    the extra damage is fire and carries that type."""
    c.bonus(
        "damage", c.enhancement, on=c.me, until=When.EONT,
        dtype=DamageType.FIRE, when=with_this(c, _melee_damage)
    )


@power(
    "i3430x1",
    level=4,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i3430x1(c: Cast) -> None:
    """"You can", so it is offered rather than forced."""
    step = max(1, c.enhancement // 2)

    def on_hit(ev: Hit) -> None:
        if not by_this("i3430x1")(c.world, c.me, ev):
            return
        p = get(ev.power)
        if p is not None and set(_ELEMENTAL) & set(p.keywords) and c.may("shift"):
            c.shift(step)

    c.watch(Hit, on_hit, until=When.ENCOUNTER, waits=True)


@power(
    "i3430p1",
    level=4,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    trigger="you use your second wind on your turn",
    on=Trigger(SecondWind, _my_second_wind, "you use your second wind"),
)
def i3430p1(c: Cast) -> None:
    near = [w for w in c.within(5) if w != c.me]
    if near:
        c.pull(4, on=c.choose(near, "who is dragged in"))


@power(
    "i3486x1",
    level=4,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i3486x1(c: Cast) -> None:
    """A natural 1 is read off the roll, which carries it.

    **The halving against one sort of creature is written.** `c.half_damage`
    was the wrong neighbour -- that is the "Miss: half damage" line and
    takes no gate -- but `c.halve(ev)` takes the event outright and
    `DamageRolled.amount` is writable, which is how `c.half_healing` does it
    internally and how `p14189` does it in content. So the blow is halved on
    `DamageRolled` in the BEFORE window, where the number is rolled and not
    yet dealt, and the gate is this file's own `kinds_of` question asked of
    the creature taking it."""
    c.bonus(
        "damage",
        0,
        dice=c.w(),
        on=c.me,
        until=When.ENCOUNTER,
        when=with_this(c, _against(c, "undead")),
    )

    def fumble(ev: AttackRolled) -> None:
        if not by_this("i3486x1")(c.world, c.me, ev) or ev.natural != 1:
            return
        # "save ends both" -- one hold, so one saving throw. #1326.
        burn = c.condition(on=c.me, until=When.SAVE_ENDS,
                           ongoing=(10, DamageType.UNTYPED))
        if burn is not None:
            c.penalty("attack", 2, on=c.me, onto=burn)

    def construct(ev: DamageRolled) -> None:
        if not by_this("i3486x1")(c.world, c.me, ev) or ev.target is None:
            return
        if "construct" in c.kinds_of(on=ev.target):
            c.halve(ev)

    c.watch(AttackRolled, fumble, until=When.ENCOUNTER)
    c.watch(DamageRolled, construct, until=When.ENCOUNTER, window=Window.BEFORE)


@power(
    "i3486p1",
    level=4,
    cls=ITEM,
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=Melee(1),
    target=ONE_CREATURE,
    trigger="you hit a creature with a melee attack using this weapon",
    on=Trigger(Hit, both(by_this("i3486p1"), by_melee), "you hit with a melee attack",
               creature=True),
)
def i3486p1(c: Cast) -> None:
    c.ongoing(5)


@power(
    "i3505x1",
    level=4,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i3505x1(c: Cast) -> None:
    """The retaliation is armed per heal and torn down with the duration
    the card gives it, so two heals in a round do not compound."""
    c.as_implement(only=("divine", "primal"), on=c.me)
    plus = c.enhancement

    def on_heal(ev: Healed) -> None:
        if ev.source != c.me or ev.target == c.me:
            return
        mended = ev.target

        def spite(hit: Hit) -> None:
            if hit.target != mended:
                return
            p = get(hit.power)
            if p is not None and p.reach is not None and p.reach.kind == "melee":
                c.flat(plus, on=hit.attacker)

        c.watch(Hit, spite, until=When.EONT)

    c.watch(Healed, on_heal, until=When.ENCOUNTER)


@power(
    "i447p1",
    level=4,
    cls=ITEM,
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Melee(5),
    target=ONE_CREATURE,
    keywords=[Keyword.WEAPON, Keyword.ACID],
    attack=Attack(STR, vs=AC),
)
def i447p1(c: Cast) -> None:
    """Declared as its own melee row with the printed reach rather than
    routed through `c.basic`, because the reach and the damage type are
    both this swing's."""
    if c.strike():
        c.damage(c.w(), c.str_mod, dtype=DamageType.ACID)


@power(
    "i447p2",
    level=4,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.ACID],
    trigger="you hit with the weapon",
    on=Trigger(Hit, by_this("i447p2"), "you hit with the weapon"),
)
def i447p2(c: Cast) -> None:
    c.ongoing(5, DamageType.ACID)


@power(
    "i571x1",
    level=4,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i571x1(c: Cast) -> None:
    c.bonus("damage", 0, dice=c.w(), on=c.me, until=When.ENCOUNTER,
            when=with_this(c, _charging))


@power(
    "i605p1",
    level=4,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.FIRE],
    trigger="you hit a target with the weapon",
    on=Trigger(Hit, by_this("i605p1"), "you hit with the weapon", creature=True),
)
def i605p1(c: Cast) -> None:
    """"Each creature adjacent to *you*" -- friend and foe alike, and the
    wielder's own square is not adjacent to itself."""
    for e in c.within(1):
        if e != c.me:
            c.flat(5, dtype=DamageType.FIRE, on=e)
    c.push(1)


@power(
    "i625x1",
    level=4,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i625x1(c: Cast) -> None:
    c.bonus(
        "damage",
        0,
        dice="1d6",
        on=c.me,
        until=When.ENCOUNTER,
        when=with_this(c, lambda ctx: c.bloodied(on=c.me)),
    )


@power(
    "i625p1",
    level=4,
    cls=ITEM,
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
)
def i625p1(c: Cast) -> None:
    """Written. The self-harm was always the half that landed; the state it
    buys is `c.considered_bloodied` now, so a wielder who does not cross
    the line by cutting itself gets the benefit anyway -- which is the
    whole point of a card that charges you half your level for it.

    The card names its own Property among the beneficial effects, and that
    Property asks `c.bloodied`, so it is one of the readers this answers."""
    # "ignoring any resistances" is the printed clause, and the point of
    # it: the cost is elected and resisting it would be keeping what it
    # bought for free.
    c.flat(c.level // 2, on=c.me, unpreventable=True)
    c.considered_bloodied(on=c.me, until=When.EONT)


@power(
    "i939p1",
    level=4,
    cls=ITEM,
    action=FREE,
    reach=Ranged(5),
    no_provoke=True,
    target=NO_TARGET,
    trigger="an ally within 5 squares makes a d20 roll",
    on=(
        Trigger(AttackRolled, ally_within(5), "an ally makes an attack roll"),
        Trigger(SavingThrow, ally_within(5), "an ally makes a saving throw"),
        Trigger(SkillCheck, ally_within(5), "an ally makes a skill check"),
    ),
)
def i939p1(c: Cast) -> None:
    """A +1 power bonus to a d20 an ally within 5 has already rolled.

    **The printed allowance is written.** "A number of times a day equal to
    the enhancement bonus of the weapon" does not need a header that takes
    a column, which is what the old marker asked for: `c.spend_per_day`
    takes its limit as a runtime `int` -- its own docstring says that limit
    is often a modifier -- and `c.enhancement` is the column, read off the
    item this row belongs to. So the allowance is spent in the body, and the
    False it returns when the day's uses are gone is what refuses the
    boost. #495."""
    if not c.spend_per_day(c.ref, c.enhancement):
        return
    c.boost_roll(1)


# -- level 5 ----------------------------------------------------------------


@power(
    "i1167x1",
    level=5,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1167x1(c: Cast) -> None:
    """Answered on the hold landing rather than on the hit, and guarded
    against re-entry: raising a burn lays another hold, which is the same
    event again."""
    busy = {"in": False}

    def on_hold(ev: EffectApplied) -> None:
        if ev.source != c.me or busy["in"]:
            return
        busy["in"] = True
        try:
            _raise_ongoing(c, ev.target, 2)
        finally:
            busy["in"] = False

    c.watch(EffectApplied, on_hold, until=When.ENCOUNTER)


@power(
    "i1266p1",
    level=5,
    cls=ITEM,
    usage=ENCOUNTER,
    action=STANDARD,
    reach=Ranged(20),
    target=ONE_CREATURE,
    keywords=[Keyword.WEAPON],
    attack=Attack(STR, vs=AC),
    thrown_by_hand=True,
)
def i1266p1(c: Cast) -> None:
    """Declared as a ranged row with the melee weapon's own dice rather
    than routed through `c.basic(ranged=True)`, which would look for a
    ranged weapon the wielder does not have."""
    if c.strike():
        c.damage(c.w(), c.str_mod)


@power(
    "i1266p2",
    level=5,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.TELEPORTATION],
    trigger="you hit an enemy with an attack using this weapon",
    on=Trigger(Hit, by_this("i1266p2"), "you hit an enemy with this weapon", creature=True),
)
def i1266p2(c: Cast) -> None:
    foe = c.target
    spots = _free_beside(c, c.me)
    if foe is not None and spots:
        c.teleport(10, who=foe, to=spots[0])


@power(
    "i1284p1",
    level=5,
    cls=ITEM,
    usage=DAILY,
    action=ActionType.IMMEDIATE_REACTION,
    reach=Melee(1),
    target=ONE_CREATURE,
    trigger="an enemy hits you with a melee attack",
    on=Trigger(Hit, both(targets_me, by_melee), "an enemy hits you in melee"),
)
def i1284p1(c: Cast) -> None:
    c.basic(on=c.target)


@power(
    "i1306p1",
    level=5,
    cls=ITEM,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.FIRE],
)
def i1306p1(c: Cast) -> None:
    """The card says "all **untyped** damage", which is exactly the reach
    `Cast._dtype` gives `c.deals`."""
    c.endable(c.deals(DamageType.FIRE, on=c.me, until=When.ENCOUNTER), FREE)


@power(
    "i1306p2",
    level=5,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(20),
    no_provoke=True,
    target=ONE_CREATURE,
    keywords=[Keyword.FIRE],
    trigger="you hit with the weapon",
    on=Trigger(Hit, by_this("i1306p2"), "you hit with the weapon", at_once=True),
)
def i1306p2(c: Cast) -> None:
    c.damage("1d6", dtype=DamageType.FIRE, hit=c.trigger)
    c.ongoing(5, DamageType.FIRE)


@power(
    "i1317p1",
    level=5,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    trigger="you hit with the weapon",
    on=Trigger(Hit, by_this("i1317p1"), "you hit with the weapon"),
)
def i1317p1(c: Cast) -> None:
    """Written, and this is the one of the three that aims the state at
    somebody else: "**the target** is considered bloodied even if it has
    more hit points than its bloodied value (save ends)".

    `c.considered_bloodied` defaults to the caster, because the other two
    cards in the family are about the creature using them -- so this one
    passes `on=` explicitly. Both halves share the printed save, which is
    one duration and not two: the burn and the state end together.

    The target is read off the trigger rather than from `c.target`: the
    card is a free action used *when you hit*, so the creature struck is
    the one `Hit` carries."""
    foe = getattr(c.trigger, "target", None)
    if foe is None:
        return
    c.ongoing(5, on=foe)
    c.considered_bloodied(on=foe, until=When.SAVE_ENDS)


@power(
    "i1711x1",
    level=5,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1711x1(c: Cast) -> None:
    """Two halves, both per target. The miss stack is torn down the moment
    you swing at somebody else or land one; the hit bonus is a one-shot
    spent on the next roll against the same creature."""
    count: dict[int, int] = {}
    holds: dict[int, Effect] = {}
    # "Your next attack": a hit is heard before its own damage is rolled, so each bonus
    # knows how many attacks there had been when it was laid.
    swung: list[int] = []

    def drop(keep: int | None) -> None:
        for who in list(holds):
            if who != keep:
                c.world.effects.end(holds.pop(who), "i1711x1")
                count.pop(who, None)

    def on_miss(ev: Miss) -> None:
        if not by_this("i1711x1")(c.world, c.me, ev):
            return
        foe = ev.target
        drop(foe)
        if count.get(foe, 0) >= max(1, c.enhancement):
            return
        old = holds.pop(foe, None)
        if old is not None:
            c.world.effects.end(old, "i1711x1")
        count[foe] = count.get(foe, 0) + 1
        fresh = c.bonus(
            "attack",
            count[foe],
            kind="power",
            on=c.me,
            until=When.ENCOUNTER,
            when=with_this(c, _aimed_at(foe)),
        )
        if fresh is not None:
            holds[foe] = fresh

    def on_hit(ev: Hit) -> None:
        if not by_this("i1711x1")(c.world, c.me, ev):
            return
        drop(None)
        foe, before = ev.target, len(swung)
        c.bonus(
            "damage",
            2,
            kind="power",
            on=c.me,
            until=When.EONT,
            once=True,
            when=with_this(c, lambda ctx: len(swung) > before and ctx.get("target") == foe),
        )

    def swings(ev: AttackDeclared) -> None:
        if ev.attacker == c.me:
            swung.append(ev.target)

    c.watch(AttackDeclared, swings, until=When.ENCOUNTER, window=Window.BEFORE)
    c.watch(Miss, on_miss, until=When.ENCOUNTER)
    c.watch(Hit, on_hit, until=When.ENCOUNTER)


@power(
    "i1730x1",
    level=5,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1730x1(c: Cast) -> None:
    """The downfall event names who struck the blow but not with what; the
    item is melee-only, so the melee half of the line is the base item's
    restriction rather than a gate."""

    def on_kill(ev: Dropped) -> None:
        if by_this("i1730x1")(c.world, c.me, ev):
            c.temp_hp(5, on=c.me)

    c.watch(Dropped, on_kill, until=When.ENCOUNTER)


@power(
    "i1739p1",
    level=5,
    cls=ITEM,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.LIGHTNING],
)
def i1739p1(c: Cast) -> None:
    c.endable(c.deals(DamageType.LIGHTNING, on=c.me, until=When.ENCOUNTER), FREE)


@power(
    "i1739p2",
    level=5,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(20),
    no_provoke=True,
    target=ONE_CREATURE,
    keywords=[Keyword.LIGHTNING],
    trigger="you hit with the weapon",
    on=Trigger(Hit, by_this("i1739p2"), "you hit with the weapon"),
)
def i1739p2(c: Cast) -> None:
    foe = c.target
    if foe is None:
        return
    c.damage("1d6", dtype=DamageType.LIGHTNING)
    for e in c.within(2, of=foe, side="enemy"):
        if e != foe:
            c.damage("1d6", dtype=DamageType.LIGHTNING, on=e)


@power(
    "i1861x1",
    level=5,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1861x1(c: Cast) -> None:
    c.bonus(
        "damage",
        2,
        kind="item",
        on=c.me,
        until=When.ENCOUNTER,
        when=with_this(c, _of_keyword(Keyword.PSYCHIC)),
    )


@power(
    "i1861p1",
    level=5,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.PSYCHIC],
    trigger="you hit an enemy with a psychic attack using this weapon",
    on=Trigger(
        Hit, both(by_this("i1861p1"), by_keyword(Keyword.PSYCHIC)), "you hit with a psychic power",
        creature=True,
    ),
)
def i1861p1(c: Cast) -> None:
    c.ongoing(5, DamageType.PSYCHIC)


@power(
    "i1905x1",
    level=5,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1905x1(c: Cast) -> None:
    """The attack context has no `vs`, so which defence is being attacked
    is read off the power's own printed line."""

    def gate(ctx: dict[str, Any]) -> bool:
        p = get(ctx.get("power") or "")
        if p is None or p.attack is None or p.attack.vs is not FORT:
            return False
        foe = ctx.get("target")
        if foe is None:
            return False
        return not (c.kinds_of(on=foe) & {"undead", "construct"})

    c.bonus("attack", 1, on=c.me, until=When.ENCOUNTER, when=with_this(c, gate))


@power(
    "i1905p1",
    level=5,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.NECROTIC],
    trigger="you hit with the weapon",
    on=Trigger(Hit, by_this("i1905p1"), "you hit with the weapon", at_once=True),
)
def i1905p1(c: Cast) -> None:
    c.damage("1d8", dtype=DamageType.NECROTIC, hit=c.trigger)
    c.weakened(until=When.EONT)


@power(
    "i2062p1",
    level=5,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(20),
    no_provoke=True,
    target=ONE_CREATURE,
    keywords=[Keyword.POISON],
    trigger="you hit with the weapon",
    on=Trigger(Hit, by_this("i2062p1"), "you hit with the weapon"),
)
def i2062p1(c: Cast) -> None:
    """"Save ends both" is one hold carrying the condition and the burn."""
    c.condition(
        Condition.WEAKENED,
        until=When.SAVE_ENDS,
        ongoing=(5, DamageType.POISON),
    )


@power(
    "i2132x1",
    level=5,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2132x1(c: Cast) -> None:
    """The surprise round is readable after all: `Encounter.start` lays a
    `"surprised"` hold on whoever was caught and lifts all of them together
    when the round ends, so the holds on the board are the round."""
    c.bonus(
        "attack",
        2,
        kind="item",
        on=c.me,
        until=When.ENCOUNTER,
        when=with_this(c, lambda ctx: _surprise_round(c)),
    )

    def swung(ev: AttackDeclared) -> None:
        if by_this("i2132x1")(c.world, c.me, ev) and _surprise_round(c):
            c.shift_as(FREE, 3, on=c.me, until=When.EOT)

    c.watch(AttackDeclared, swung, until=When.ENCOUNTER)


@power(
    "i2357x1",
    level=5,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2357x1(c: Cast) -> None:
    """`c.grant_action` understands standing up, which is the one thing
    this hands out; anything else it would silently swallow."""

    def on_hit(ev: Hit) -> None:
        if not by_this("i2357x1")(c.world, c.me, ev):
            return
        for a in c.allies():
            if c.can_see(a):
                c.grant_action("stand", ActionType.FREE, on=a, until=When.EOT)

    c.watch(Hit, on_hit, until=When.ENCOUNTER)


@power(
    "i2367x1",
    level=5,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2367x1(c: Cast) -> None:
    plus = c.enhancement

    def on_hit(ev: Hit) -> None:
        if not by_this("i2367x1")(c.world, c.me, ev):
            return
        p = get(ev.power)
        if p is not None and Keyword.ARCANE in p.keywords:
            c.temp_hp(plus, on=c.me)

    c.watch(Hit, on_hit, until=When.ENCOUNTER)


@power(
    "i2437p1",
    level=5,
    cls=ITEM,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.CONJURATION],
    trigger="you slay a living creature with an attack using this weapon",
    on=Trigger(Dropped, by_this("i2437p1"), "you drop an enemy with this weapon", creature=True),
)
def i2437p1(c: Cast) -> None:
    """Written. The card's whole second paragraph is one parameter now:

    > The shade can be attacked, and all of its defenses are 10. It has no
    > hit points, but if it is hit by an attack that deals damage, it is
    > destroyed. It is otherwise immune to attacks' effects.

    `defences=10` gives it those four numbers, a side so its creator's
    enemies may aim at it, and **one hit point** -- which is the printed
    sentence rather than an approximation of it, because a hit dealing any
    damage destroys it and an attack with no damage line leaves it standing.
    See `c.conjure`.

    "Otherwise immune to attacks' effects" needs nothing: a conjuration has
    no `Conditions`, so a condition laid on it lands nowhere.

    The old note said a body with defences and no hit points "cannot be
    said". `c.wall(hp=)` had been saying it for walls the whole time -- the
    shape is a `Side` without a turn, and `query.allies` spells out why a
    wall gets one."""
    slain = getattr(c.trigger, "actor", None)
    if slain is None:
        return
    spots = _free_beside(c, slain)
    c.conjure(
        at=spots[0] if spots else None,
        label=c.ref,
        until=When.ENCOUNTER,
        sustain=None,
        speed=5,
        solid=True,
        defences=10,
    )


@power(
    "i2437p2",
    level=5,
    cls=ITEM,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.NECROTIC],
)
def i2437p2(c: Cast) -> None:
    """Everything the wielder has standing on the board is taken to be one
    of these: nothing reads a conjuration's label back."""
    standing = c.my_zones()
    caught = {
        w
        for z in standing
        for w in (*c.enemies(), *c.allies(), c.me)
        if c.adjacent_to(z, w)
    }
    for w in caught:
        c.flat(5, dtype=DamageType.NECROTIC, on=w)
    for z in standing:
        c.dispel(z)


@power(
    "i2855x1",
    level=5,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2855x1(c: Cast) -> None:
    def on_kill(ev: Dropped) -> None:
        if not by_this("i2855x1")(c.world, c.me, ev):
            return
        for w in (c.me, *c.within(1, side="ally")):
            c.bonus(
                "attack", 2, kind="item", on=w, until=When.ENCOUNTER, once=True
            )

    c.watch(Dropped, on_kill, until=When.ENCOUNTER)


@power(
    "i2866p1",
    level=5,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    trigger="you hit an enemy that is taking ongoing damage",
    on=Trigger(Hit, both(by_this("i2866p1"), _burning),
               "you hit an enemy that is taking ongoing damage", creature=True),
)
def i2866p1(c: Cast) -> None:
    """"Increase it by 5" is written by reading what is standing and laying
    a stronger burn of the same type, which supersedes it -- the only hold
    the stacking rule leaves."""
    foe = c.target
    if foe is not None:
        _raise_ongoing(c, foe, 5)


@power(
    "i2867p1",
    level=5,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
)
def i2867p1(c: Cast) -> None:
    """A Thievery check against an adjacent creature, at this weapon's
    enhancement bonus.

    **It said "picking a pocket has no combat consequence, so the row is
    deliberately inert -- but the check is still rolled", and those two
    halves contradict each other.** #633's gate is what made that visible:
    the row declared `out_of_combat=True` and emitted a `SkillCheck`, which
    is the one thing the claim denies.

    The marker was the wrong half. **A skill check is a moment other rows
    watch**: `i455p1` is an encounter free action triggered by a thievery or
    dungeoneering check -- four rows below this one -- and `p16414` by an
    intimidate one, so rolling one in a fight has reach whatever the pocket
    is worth. `narrative=("skill:thievery",)` would have
    been the other candidate and is wrong for the same reason -- its own
    note is that "nothing ever rolls Thievery in a fight", and something
    does."""
    c.check("thievery", bonus=c.enhancement)


@power(
    "i2871p1",
    level=5,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.PSYCHIC, Keyword.AUGMENTABLE],
    trigger="you hit an enemy with an attack using this weapon",
    on=Trigger(Hit, by_this("i2871p1"), "you hit an enemy with this weapon", creature=True),
)
def i2871p1(c: Cast) -> None:
    amount = c.enhancement
    if c.augment_with(2):
        amount += c.roll("1d10")
    for e in c.enemies():
        if c.marked(on=e):
            c.flat(amount, dtype=DamageType.PSYCHIC, on=e)


@power(
    "i2976p1",
    level=5,
    cls=ITEM,
    usage=ENCOUNTER,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    trigger="an attack hits a bloodied ally within 10 squares of you",
    on=Trigger(Hit, _hurt_bloodied_ally, "a bloodied ally near you is hit"),
)
def i2976p1(c: Cast) -> None:
    """Declared `SELF`: the event's target is the ally, so a single-target
    enemy row would be aimed at the wrong end of it."""
    foe = getattr(c.trigger, "attacker", None)
    if foe is None:
        return
    c.bonus(
        "attack", 2, kind="power", on=c.me, until=When.EONT,
        when=with_this(c, _aimed_at(foe)),
    )
    c.bonus(
        "damage",
        0,
        dice="1d10",
        kind="power",
        on=c.me,
        until=When.EONT,
        when=with_this(c, _aimed_at(foe)),
    )


@power(
    "i3056p1",
    level=5,
    cls=ITEM,
    usage=ENCOUNTER,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    trigger="you hit with an opportunity attack",
    on=Trigger(
        Hit, both(by_me, by_opportunity), "you hit with an opportunity attack", at_once=True
    ),
)
def i3056p1(c: Cast) -> None:
    # The page prints a die for each five levels, and so does the bonus.
    c.damage(f"{max(1, c.enhancement)}d8", hit=c.trigger)


@power(
    "i3085p1",
    level=5,
    cls=ITEM,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    trigger="an enemy hits you with an opportunity attack",
    on=Trigger(
        Hit,
        both(targets_me, by_opportunity, _ranged_sorcery_provoked),
        "an opportunity attack provoked by a ranged or area power hits you",
    ),
)
def i3085p1(c: Cast) -> None:
    """*"Trigger: an enemy hits you with an opportunity attack when you
    use a sorcerer ranged or area attack power through this dagger."*

    All three halves of that are asked now. `provoked_by` gives the row
    that opened the window and its class and shape; `provoked_weapon`
    gives the magic items that were in the provoker's hand at that
    moment, which is the *"through this dagger"* half.

    **A set, and the one place this is wider than print.** The weapon of
    record is a parameter to `resolve.attack`, decided when the attack
    rolls -- strictly later than the use that opened the window -- so the
    engine has no notion of which implement a power went through.
    `dsl._survive_provoking` records what was in hand instead, and this
    asks whether the dagger was among them. Exact for a sorcerer holding
    one magic implement; wider by one case for a sorcerer holding two,
    which is the same hole `i1949p1` and `i3085p2` record and is a gap in
    the engine rather than in this row.
    """
    c.flat(5)


@power(
    "i3085p2",
    level=5,
    cls=ITEM,
    usage=DAILY,
    action=MINOR,
    reach=Ranged(10),
    no_provoke=True,
    target=ONE_CREATURE,
)
def i3085p2(c: Cast) -> None:
    """*"Choose one enemy within 10 squares of you that you can see. The
    next sorcerer close attack power you use through this dagger before
    the end of the encounter treats a square adjacent to that enemy as
    its origin square."*

    **Written, and the old note had the three gaps located exactly.** It
    said a `c.cast_from(foe)` borrow "lands in the right place and covers
    the wrong family", and the first half was false in three ways at
    once: the lender was the **creature**, so the square was the enemy's
    own rather than one beside it; `dsl._lenders` admitted only `ranged`,
    `area_burst` and `wall`, so a **close** power never consulted the
    borrow at all; and it stood for the whole encounter over every ranged
    and area power the holder had, where the card gives **one** use of
    one class's close powers.

    All three are parameters now and none of them is a new verb.
    `c.cast_from_square` was already here -- `p10203` picks *"a square
    adjacent to the target"* and files the relation against a marker
    standing in it -- and it takes the narrowing words `c.cast_from`
    takes:

    * `kinds=("close_burst", "close_blast")` is *"close attack power"*
      -- a burst and a blast, **and no other family**. It is the one
      narrowing word on this relation and had to be: `melee` and `blast`
      widen a default of `ranged`, `area_burst` and `wall`, so an
      additive word left the sorcerer's ranged at-will borrowing the
      square too, and spending the single use the card gives. Measured
      on the first draft, not reasoned;
    * `only=(("sorcerer",),)` is the class, matched off `Power.cls`. A
      keyword could not have said it -- a sorcerer's close powers carry
      arcane, and so does every wizard power the holder might also know;
    * `once=True` is *"the next"*: the borrow ends the first time a row
      that could actually have used it is used, with `until=` bounding
      the other side at the encounter.

    **The one printed qualifier not enforced is "through this dagger".**
    Nothing ties a power's use to the implement it was used through --
    `c.as_implement` says a weapon *may* be one and no event records
    which was picked -- so a sorcerer holding this and casting a close
    power barehanded gets the borrow too. That is wider than print by
    exactly one case, it is the same gap every "through this weapon"
    item in the tree has, and it is a hole in the engine rather than in
    this row. Said here rather than marked, because the row's own clause
    is delivered.

    The square is a **choice** among those adjacent to the enemy, which
    is what the card says: it names a square beside the target, not the
    target's own, and the one square a creature cannot stand in is its
    own.
    """
    foe = c.target
    there = c.there
    if foe is None or there is None:
        return
    spots = sorted(
        sq for sq in spread({there}, 1)
        if c.world.grid.inside(sq) and sq != there
    )
    spot = c.choose(spots, f"{c.ref}: the new point of origin")
    if spot is None:
        return
    c.cast_from_square(
        spot, kinds=("close_burst", "close_blast"), once=True,
        only=(("sorcerer",),), until=When.ENCOUNTER,
    )


@power(
    "i3157x1",
    level=5,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i3157x1(c: Cast) -> None:
    """`c.initiative` carries no bonus type; nothing reads an
    `"initiative"` modifier, so a typed `c.bonus` would be ignored."""
    c.initiative(c.enhancement, on=c.me, kind="item")


@power(
    "i3157p1",
    level=5,
    cls=ITEM,
    usage=ENCOUNTER,
    action=MINOR,
    reach=Ranged(20),
    target=ONE_CREATURE,
    keywords=[Keyword.WEAPON],
)
def i3157p1(c: Cast) -> None:
    c.basic(on=c.target, ranged=True)


@power(
    "i3408x1",
    level=5,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i3408x1(c: Cast) -> None:
    """A holy symbol is an implement by another name. The ritual bonus is
    not a fight and is left as a note."""
    c.as_implement(only=("divine", "vampire"), on=c.me)
    c.note("i3408x1: a bonus to skill checks made as part of a ritual")


@power(
    "i3408p1",
    level=5,
    cls=ITEM,
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.POISON],
    trigger="you hit an enemy with an attack using this dagger",
    on=Trigger(Hit, by_me, "you hit an enemy with this dagger", creature=True),
)
def i3408p1(c: Cast) -> None:
    """The burn is dealt with the wielder as its source, so an ignore laid
    on the wielder reaches it. Gated on the burning creature: the burn's
    `detail` is the effect's description rather than a ref, so the target
    is what identifies it."""
    foe = c.target
    c.ongoing(5, DamageType.POISON)
    if foe is not None:
        c.ignore_resistance(
            None, DamageType.POISON, on=c.me, until=When.ENCOUNTER,
            immunity=True, when=lambda ctx: ctx.get("target") == foe,
        )


@power(
    "i3408p2",
    level=5,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=PERSONAL,
    target=NO_TARGET,
    out_of_combat=True,
)
def i3408p2(c: Cast) -> None:
    """The whole payout is a bonus to a ritual performed later. Inert by
    choice."""
    c.note("i3408p2: a bonus to the next ritual's skill checks")


@power(
    "i3452x1",
    level=5,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i3452x1(c: Cast) -> None:
    """Whether a creature was a minion is not asked: its hit points are in
    the database and the downfall event says nothing about them."""
    c.initiative(c.enhancement, on=c.me, kind="item")
    plus = c.enhancement

    def on_kill(ev: Dropped) -> None:
        if by_this("i3452x1")(c.world, c.me, ev) and not c.is_minion(on=ev.actor):
            c.temp_hp(5 + plus, on=c.me)

    c.watch(Dropped, on_kill, until=When.ENCOUNTER)


@power(
    "i3452p1",
    level=5,
    cls=ITEM,
    usage=ENCOUNTER,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    trigger="you hit an enemy with an attack using this weapon",
    on=Trigger(Hit, by_this("i3452p1"), "you hit an enemy with this weapon", creature=True),
)
def i3452p1(c: Cast) -> None:
    """"Against the enemy" is a gate on a defence read, and the attack
    context handed to `query.defence` carries who is swinging."""
    foe = c.target
    if foe is None:
        return
    for d in (AC, FORT, REF, WILL):
        c.bonus(d, 2, kind="power", on=c.me, until=When.EONT, when=_swung_by(foe))


@power(
    "i3487x1",
    level=5,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i3487x1(c: Cast) -> None:
    """A natural 1 is read off the roll, which carries it. The victim is
    drawn from the world's own dice rather than offered as a choice: the
    card says random, and a policy asked to choose would pick the best."""

    def fumble(ev: AttackRolled) -> None:
        if ev.attacker != c.me or ev.natural != 1:
            return
        near = [w for w in c.within(5)]
        if not near:
            return
        pick = near[c.world.rng.roll(f"1d{len(near)}").total - 1]
        c.basic(on=pick, ranged=True)

    c.watch(AttackRolled, fumble, until=When.ENCOUNTER)


@power(
    "i3487p1",
    level=5,
    cls=ITEM,
    action=STANDARD,
    reach=Ranged(20),
    target=ONE_CREATURE,
    keywords=[Keyword.FIRE],
)
def i3487p1(c: Cast) -> None:
    """A flat attack bonus off the item's own level, rolled in the body --
    `Attack(printed=)` would take the character's level term back out."""
    if c.attack(get(c.ref).level + 3, REF).hit:
        c.damage("2d8", dtype=DamageType.FIRE)


@power(
    "i456p1",
    level=5,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    trigger="you drop an undead enemy to 0 hit points",
    on=Trigger(Dropped, _killed_by_me, "you drop an enemy", creature=True),
)
def i456p1(c: Cast) -> None:
    """Declared `SELF`: the downfall event names the fallen creature as its
    actor, and a single-target enemy row would be aimed at a corpse."""
    slain = getattr(c.trigger, "actor", None)
    if slain is not None and "undead" in c.kinds_of(on=slain):
        c.regain_surge(1, on=c.me)


@power(
    "i694x1",
    level=5,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
    implemented_in=("p16699",),
)
def i694x1(c: Cast) -> None:
    """*"When you use the <arcane feature> power, you gain a +2 item bonus
    to the rerolled attack roll."*

    A pointer. The clause lives in `p16699`'s body, gated on this weapon
    being in hand, which is the arrangement `#550` settled for a card that
    names one power: the power is the only place that knows a reroll is
    happening, and `c.reroll_attack(bonus=)` takes the number at the
    moment the die is thrown.

    **This carried `todo=("compendium.character_power_absent",)` and the
    marker was right until Camille supplied the page.** The measurement
    behind it holds and is worth keeping, because it is the reason this
    row sat still for so long: no character-side row for the mechanic
    exists anywhere in the import --

        compendium `Power` rows naming it      0
        every other table, by name             0
        tables citing it in their text         Feat 9, Item 6, Monster 4,
                                               ParagonPath 3, EpicDestiny 2,
                                               Power 2, Terrain 2, Trap 1

    -- and every one of those citations is a prerequisite or a rider,
    which is evidence the mechanic exists and never evidence of what it
    does. The one full text in the import is a **creature's** triggered
    action carrying that stat block's own necrotic damage and square
    count, so writing a character's version off it would have invented
    two numbers no page prints. The marker was re-aimed twice before it
    settled, and both earlier spellings blamed the wrong thing:
    `spec.power_ref()` (as though the spec withheld an id the tree holds)
    and `etl.power.absent` (which blamed the importer for a missing
    page).

    What closed it was not work on this side. Camille, on `#1618`:

    > *"I just dropped p16699 in the resources folder as a .txt"*

    so the page is in `resources/` -- git-ignored, which is where printed
    prose belongs -- and `features/arcane.py` is written from it.

    The old note also recorded that `defect=` was considered and refused
    here, which is still the right call for the right reason:
    `dsl.entry_defect` drops the whole **entry** on Camille's 2026-10-15
    rule, and `i694p1` beside this one is written and works, so defecting
    to mark one property would have taken a working Power out of the
    game. #1546, #1618.
    """

@power(
    "i694p1",
    level=5,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.NECROTIC],
    trigger="you hit an enemy with an attack using this weapon",
    on=Trigger(Hit, by_this("i694p1"), "you hit an enemy with this weapon", creature=True),
)
def i694p1(c: Cast) -> None:
    """"Your lowest-level arcane encounter attack power" is a question the
    spent list and the registry answer between them."""
    c.flat(2 * c.enhancement, dtype=DamageType.NECROTIC)
    spent = []
    for ref in c.expended():
        p = get(ref)
        if (
            p is not None
            and p.usage is Usage.ENCOUNTER
            and p.attack is not None
            and Keyword.ARCANE in p.keywords
        ):
            spent.append(p)
    if spent:
        c.restore_use(min(spent, key=lambda p: p.level).ref)


@power(
    "i778x1",
    level=5,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i778x1(c: Cast) -> None:
    """Written: `query.cover_granters` answers *who*, which nothing did.

    The note here used to read "damage to whichever creatures were granting
    the target cover cannot be said: `query.cover_between` answers how much
    cover there is, never who is giving it." That was true and it was the
    only thing missing -- so the reader was built rather than a door opened,
    which is why this row shared no gap with the three that print "you gain
    partial cover against ranged attacks". One symbol had been standing for
    both questions. #644.

    Attribution is asked the only way it can be: take each of the target's
    allies out of the blockers and see whether the cover falls. **Every
    creature whose removal matters is charged**, which is the printed reading
    -- two allies either side of a corridor are both granting it -- and not a
    minimal sufficient set, which would have to pick one of them at random.

    Three gates besides, all printed: the swing must **miss**, the row must
    be an **encounter or daily ranged attack** power, and the cover must come
    from **allies** rather than from terrain. The last is free:
    `cover_granters` returns entities, and a pillar is not one.
    """
    from combat_engine.engine.dsl import get
    from combat_engine.engine.query import cover_granters

    plus = c.enhancement
    me = c.me

    def missed_behind_a_friend(ev: Miss) -> None:
        if ev.attacker != me:
            return
        p = get(ev.power)
        if p is None or p.attack is None:
            return
        if p.usage not in (ENCOUNTER, Usage.DAILY):
            return
        if p.reach is None or p.reach.branch(getattr(ev, "branch", 0)).kind != "ranged":
            return
        for granter in cover_granters(c.world, me, ev.target):
            c.flat(plus, on=granter)

    c.watch(Miss, missed_behind_a_friend, until=When.ENCOUNTER)



@power(
    "i848p1",
    level=5,
    cls=ITEM,
    usage=DAILY,
    action=MINOR,
    reach=Melee(5),
    target=ONE_CREATURE,
    keywords=[Keyword.WEAPON],
    attack=Attack(STR, vs=AC),
)
def i848p1(c: Cast) -> None:
    """Declared as its own melee row with the printed reach rather than
    routed through `c.basic`, which would measure the weapon's."""
    if c.strike():
        c.damage(c.w(), c.str_mod)
        c.prone()


# -- level 6 ----------------------------------------------------------------


@power(
    "i1153p1",
    level=6,
    cls=ITEM,
    usage=ENCOUNTER,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.POLYMORPH],
)
def i1153p1(c: Cast) -> None:
    """Becomes any printed melee weapon until the encounter ends, or until
    the wielder ends it.

    **The marker named two gaps and one of them was not a gap.** The real
    half was a reversible whole-weapon swap: the four existing writers
    each set one column and are one-way, where this card moves the dice,
    the group, the category, the proficiency, the reach and the properties
    together and hands the old profile back. That is
    `c.as_weapon(base=)`, which `i553p1` wanted for the same mechanism and
    which landed with this.

    The half that was not: *the choice*. `c.choose` has offered a list of
    refs to the player for years. What was true is narrower and belonged
    to the swap -- nothing **read** the `weapon` table into a `Weapon`
    outside `chargen`, and `engine -> chargen` is contractually zero.

    **"Any melee category (simple, military, or superior)" is every melee
    weapon**, which is worth saying because it reads like a narrowing and
    is not: the table carries exactly those three categories and nothing
    else, so the three words are 102 of 117 rows and the 15 left out are
    the ranged ones. `weapons.melee()` is named with all three anyway, so
    the call says what the card says rather than what the data happens to
    make of it.

    "Or until you end it as a minor action" is `c.endable`, whose default
    cost is already a minor.
    """
    pick = c.choose(list(melee_weapons("simple", "military", "superior")),
                    "which weapon to become")
    if pick:
        c.endable(c.as_weapon(base=pick, until=When.ENCOUNTER))


@power(
    "i1468x1",
    level=6,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1468x1(c: Cast) -> None:
    """"There is no roll for a modifier to reach" was looking at `c.grab`,
    which is the applying half. The *grab action* is `c.grab_attempt`: it
    rolls Strength against Reflex with `as_="grab"`, and `resolve` puts
    `as_` in the attack context, which is the key the bull rush modifiers
    already gate on.

    "You can use this weapon to grab" is the free hand waived, for a polearm
    leaves none. #1969. Nothing here stops a grabber attacking what it holds."""
    c.bonus("grab_handless", 1, on=c.me, until=When.ENCOUNTER, kind="item")
    c.bonus(
        "attack", c.enhancement, on=c.me, until=When.ENCOUNTER, kind="enhancement",
        when=_grabbing,
    )


@power(
    "i1468p1",
    level=6,
    cls=ITEM,
    usage=ENCOUNTER,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    trigger="you hit with the weapon",
    on=Trigger(Hit, by_this("i1468p1"), "you hit with the weapon"),
)
def i1468p1(c: Cast) -> None:
    c.pull(1)
    c.grab()


@power(
    "i2373p1",
    level=6,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    trigger="you hit with the weapon",
    on=Trigger(Hit, by_this("i2373p1"), "you hit with the weapon"),
)
def i2373p1(c: Cast) -> None:
    """The surge is spent and pays nothing back, which is exactly
    `c.spend_surge` rather than `c.surge`."""
    c.spend_surge(on=c.me)
    c.weakened(until=When.EONT)


# -- level 7 ----------------------------------------------------------------


@power(
    "i1078x1",
    level=7,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1078x1(c: Cast) -> None:
    """"Your melee reach" is the weapon in hand, read off it rather than
    assumed to be one square -- this base item has two. A curse is a
    relation the board keeps, so the rest of the line is exact."""
    span = _reach(c)

    def on_turn(ev: TurnStart) -> None:
        if ev.actor != c.me:
            return
        for e in c.within(span, side="enemy"):
            if c.cursed(on=e):
                c.flat(c.int_mod, dtype=DamageType.FIRE, on=e)

    c.watch(TurnStart, on_turn, until=When.ENCOUNTER)


@power(
    "i1078p1",
    level=7,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(2),
    target=ONE_CREATURE,
    trigger="you hit a cursed creature with this weapon",
    on=Trigger(Hit, both(by_me, cursed_by_me), "you hit a cursed enemy", creature=True),
)
def i1078p1(c: Cast) -> None:
    """"To all creatures" is as wide as the relation goes: it names one
    beneficiary at a time and `allies` is you and your side."""
    c.grants_advantage(until=When.SAVE_ENDS, to="team")


@power(
    "i1079x1",
    level=7,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1079x1(c: Cast) -> None:
    """A saving throw does know what it is saving against: the context
    carries the `Effect` itself, and an effect names the creature that laid
    it, so the type line of whoever attacked is the gate."""
    c.bonus(
        "save",
        c.enhancement,
        on=c.me,
        until=When.ENCOUNTER,
        when=_vs_kind(c, "devil"),
    )


@power(
    "i1079p1",
    level=7,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.RADIANT],
    trigger="you hit a devil with the weapon",
    on=Trigger(Hit, both(by_this("i1079p1"), _struck_kind("devil")), "you hit with the weapon",
        at_once=True),
)
def i1079p1(c: Cast) -> None:
    """The creature's type words are the gate, and the board carries
    them."""
    c.damage("1d8", dtype=DamageType.RADIANT, hit=c.trigger)
    c.blinded(until=When.SAVE_ENDS)


@power(
    "i1566x1",
    level=7,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1566x1(c: Cast) -> None:
    """`partial=True` is the lesser grade of the same scale, which is what
    "partial concealment" names."""
    c.ignore_cover(on=c.me, until=When.ENCOUNTER, partial=True)


@power(
    "i1566p1",
    level=7,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
)
def i1566p1(c: Cast) -> None:
    """"The next attack" has no one-shot on this verb, so it is held to the
    end of the turn instead -- the same span for every attack routine and
    one shot too generous for two swings in a round."""
    c.ignore_cover(on=c.me, until=When.EOT, partial=True)


@power(
    "i1623p1",
    level=7,
    cls=ITEM,
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
)
def i1623p1(c: Cast) -> None:
    """**Re-pointed: `Mod.roll` already counts afresh at each read.** The
    old note said a modifier carries a fixed number or a die expression and
    nothing else, so the count had to be taken once when the minor action
    was spent. `Mod.roll` is a callable consulted inside `Mod.amount`, and
    both `Mods.total` and `Mods.split` read through that -- so it is called
    once per time the modifier is read, which is once per roll, and a crowd
    that changes between swings is counted at each one.

    `c.bonus` only reaches `roll` through a dice string, which cannot say
    "count the enemies". A body may build its own `Mod` and hand it to
    `effects.apply(mods=)` instead; `features/sorcerer.py` does exactly this
    for the same printed shape ("a bonus equal to the number of conscious
    enemies adjacent to you") and nothing on `Cast` was in the way.

    Untyped and `value=0`: the whole number comes out of `roll`."""
    me = c.me

    def crowd() -> int:
        return len(c.within(1, side="enemy"))

    c.condition(
        on=me, until=When.EOT,
        mods=[(me, Mod(what="damage", value=0, label=c.ref, roll=crowd))],
    )


@power(
    "i2052p1",
    level=7,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(2),
    target=ONE_CREATURE,
    trigger="you hit a target with this weapon",
    on=Trigger(Hit, by_this("i2052p1"), "you hit with this weapon", creature=True),
)
def i2052p1(c: Cast) -> None:
    c.ongoing(c.dex_mod + c.enhancement)


@power(
    "i2114x1",
    level=7,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    out_of_combat=True,
)
def i2114x1(c: Cast) -> None:
    """Underwater penalties and ammunition are neither of them modelled.
    Inert by choice."""
    c.note("i2114x1: no underwater penalty, and it needs no arrows")


@power(
    "i2114p1",
    level=7,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(20),
    no_provoke=True,
    target=ONE_CREATURE,
    trigger="you hit with a ranged attack using this weapon",
    on=Trigger(Hit, both(by_this("i2114p1"), by_ranged), "you hit with a ranged attack"),
)
def i2114p1(c: Cast) -> None:
    c.push(2)
    c.prone()


@power(
    "i2183x1",
    level=7,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2183x1(c: Cast) -> None:
    """"Per plus" is the item's own enhancement, never a written number."""
    dice = f"{max(1, c.enhancement)}d6"

    def on_crit(ev: Hit) -> None:
        if ev.target != c.me or not ev.critical:
            return
        c.bonus(
            "damage",
            0,
            dice=dice,
            on=c.me,
            until=When.EONT,
            once=True,
            when=with_this(c, _aimed_at(ev.attacker)),
        )

    c.watch(Hit, on_crit, until=When.ENCOUNTER)


@power(
    "i2579p1",
    level=7,
    cls=ITEM,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.POISON],
)
def i2579p1(c: Cast) -> None:
    c.endable(recoloured(c, DamageType.POISON), FREE)


@power(
    "i2579p2",
    level=7,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    trigger="you hit with the weapon",
    on=Trigger(Hit, by_this("i2579p2"), "you hit with the weapon"),
)
def i2579p2(c: Cast) -> None:
    """`escalate` is the printed "First Failed Save", and it fires on every
    failed save rather than only the first -- which costs the target
    nothing it was not already going to suffer."""
    foe = c.target
    if foe is None:
        return
    c.condition(
        Condition.SLOWED,
        until=When.SAVE_ENDS,
        escalate=lambda eff: c.immobilized(on=foe, until=When.SAVE_ENDS),
    )


@power(
    "i2590p1",
    level=7,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    trigger="you hit with the weapon",
    on=Trigger(Hit, by_this("i2590p1"), "you hit with the weapon"),
)
def i2590p1(c: Cast) -> None:
    foe = c.target
    if foe is None:
        return
    near = [e for e in c.within(1, of=foe, side="enemy") if e != foe]
    if near:
        c.flat(c.dex_mod + c.enhancement, on=c.choose(near, "who else is caught"))


@power(
    "i2931p1",
    level=7,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    trigger="you hit with the weapon",
    on=Trigger(Hit, by_this("i2931p1"), "you hit with the weapon"),
)
def i2931p1(c: Cast) -> None:
    """"Continues to run its course as normal" is what moving the hold
    intact means, so this is `c.transfer` rather than a cure and a fresh
    application, which would restart the duration."""
    foe = c.target
    if foe is None:
        return
    mine = [
        e
        for e in c.world.effects.of(c.me)
        if e.conditions or e.ongoing is not None
    ]
    if mine:
        c.transfer(c.choose(mine, "what you pass on"), to=foe)


@power(
    "i2981x1",
    level=7,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2981x1(c: Cast) -> None:
    """Which class a row belongs to is `get(ref).cls`. "Twice with one
    power" is tallied here, keyed by the row and the creature and cleared
    at the start of each turn, because nothing counts a use's hits -- as a
    trait it can hold that state, which the daily beside it cannot."""
    tally: dict[tuple[str, int], int] = {}

    def fresh(ev: TurnStart) -> None:
        tally.clear()

    def landed(ev: Hit) -> None:
        if ev.attacker != c.me:
            return
        p = get(ev.power or "")
        if p is None or p.cls != "ranger":
            return
        key = (ev.power, ev.target)
        tally[key] = tally.get(key, 0) + 1
        if tally[key] == 2:
            c.shift(1)

    c.watch(TurnStart, fresh, until=When.ENCOUNTER)
    c.watch(Hit, landed, until=When.ENCOUNTER, waits=True)


def _hit_twice(world: World, ev: Any) -> int | None:
    """The one creature a finished use hit with two separate attacks.

    **`PowerResolved.rolls` WOULD answer this, and the paragraph that
    stood here said the opposite.** `#1189` is the issue: it put this
    docstring beside `309dc530`'s commit message, which said *"p87
    resolves with 2 rolls at one target and 2 at two"*, and observed that
    both could not be true of one field. Re-measured on a board:

        p87 aimed at 1 target    PowerResolved(targets=1, rolls=2)
                                 AttackRolled at [2, 2]
        p87 aimed at 2 targets   PowerResolved(targets=2, rolls=2)
                                 AttackRolled at [2, 3]

    One target, **two** rolls, both `AttackRolled` naming the same
    creature. So `rolls` is one entry per **swing**, not per target, and
    it does distinguish two swings into one creature from one swing. The
    old claim -- *"one roll per target, so two swings into one creature
    leave one roll behind"* -- is false, and the "Measured" it cited is
    the measurement that refutes it.

    **The bus walk below is kept anyway**, which is a deliberate choice
    rather than inertia: it gives the same answer by reading the use's own
    span of the log, and swapping it for `rolls` is a behaviour-preserving
    change that still owes a plant -- "the same answer by a different
    route" is exactly the shape a weak assertion passes. So the route
    stays and the docstring stops being the reason.

    How the walk works: back to the `PowerUsed` that opened the use, which
    is announced before the body. A row cannot nest inside itself
    (`world.in_flight`), so the first one found walking back is this use's.

    The property beside this tallies hits by hand across `Hit`s and a
    turn, which is the same conclusion reached from the other end -- but
    a declared trigger has no trait to keep a tally in, and this needs
    none.
    """
    seen: list[int] = []
    for past in reversed(world.bus.log[:ev.seq]):
        same = getattr(past, "power", "") == ev.power
        if past.kind == "PowerUsed" and same and past.actor == ev.actor:
            break
        if past.kind == "Hit" and same and past.attacker == ev.actor:
            if past.target in seen:
                return past.target
            seen.append(past.target)
    return None


def _two_melee_in_hand(world: World, eid: int) -> bool:
    """"A power that requires two melee weapons", asked of the character.

    Nothing on a row says what its weapon requirement *is* -- `requires`
    is a callable and `requires_text` is prose -- so the printed condition
    is read off the hands instead. A melee weapon is one that is not
    fired, which is how every ranger row counting the pair reads it, and
    `Gear.held` is what is in hand rather than what is on the belt.

    The two questions part company only for a row that *permits* the pair
    without requiring it, and a character holding two melee weapons
    cannot have taken such a row's ranged leg: a bow takes both hands.
    """
    gear = world.get(eid, Gear)
    if gear is None:
        return False
    return len([w for w in gear.held if w.ranged is None]) >= 2


def _ranger_pair_twice(world: World, me: int, ev: Any) -> bool:
    if ev.actor != me or not _two_melee_in_hand(world, me):
        return False
    row = get(ev.power or "")
    return (
        row is not None
        and row.cls == "ranger"
        and _hit_twice(world, ev) is not None
    )


@power(
    "i2981p1",
    level=7,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    trigger="you hit one target twice with a ranger power needing two "
            "melee weapons",
    on=Trigger(PowerResolved, _ranger_pair_twice,
               "you hit one target twice with that power"),
)
def i2981p1(c: Cast) -> None:
    """The class half is `get(ref).cls`. The second hit **is** declarable:
    the old note said a `Trigger` predicate is handed one event and no
    history, and the history is in the bus log -- `PowerResolved` is
    emitted once the use is over, so the whole use is behind it. See
    `_hit_twice`, which does not trust that event's own `rolls`.

    "Grants combat advantage" with nobody named is the whole side, which
    is `to="team"`.
    """
    foe = _hit_twice(c.world, c.trigger)
    if foe is not None:
        c.grants_advantage(on=foe, until=When.SAVE_ENDS, to="team")


@power(
    "i3136x1",
    level=7,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i3136x1(c: Cast) -> None:
    """`Size` is a string enum, so "Large or larger" is a rank comparison
    rather than a `>`."""

    def gate(ctx: dict[str, Any]) -> bool:
        foe = ctx.get("target")
        if foe is None or "humanoid" not in c.kinds_of(on=foe):
            return False
        return _rank(c.size_of(on=foe)) > _rank(Size.MEDIUM)

    c.bonus(
        "damage", c.enhancement, kind="item", on=c.me, until=When.ENCOUNTER, when=gate
    )


@power(
    "i3136p1",
    level=7,
    cls=ITEM,
    usage=ENCOUNTER,
    action=ActionType.IMMEDIATE_INTERRUPT,
    reach=PERSONAL,
    target=SELF,
    trigger="a giant tries to push you, stun you, or knock you prone",
    on=(
        Trigger(ForcedMove, _giant_forces, "a giant pushes you", window=Window.BEFORE),
        Trigger(
            ConditionApplied,
            _giant_condition,
            "a giant stuns you or knocks you prone",
        ),
    ),
)
def i3136p1(c: Cast) -> None:
    """The printed line names three things, so all three are declared. The
    shove is a proposal and is refused outright; the two conditions are
    only announced after the fact, so they are lifted and then barred for
    the rest of the turn."""
    ev = c.trigger
    cond = getattr(ev, "condition", None)
    if cond is None:
        c.cancel()
        return
    c.cure(cond, on=c.me)
    c.immune(cond, on=c.me, until=When.EOT)


@power(
    "i3488x1",
    level=7,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i3488x1(c: Cast) -> None:
    """The item's level is its own header datum, read back rather than
    written out. Ammunition is not modelled."""
    hurt = get(c.ref).level

    def fumble(ev: AttackRolled) -> None:
        if ev.attacker != c.me or ev.natural != 1:
            return
        c.flat(hurt, on=c.me)
        c.condition(on=c.me, until=When.SAVE_ENDS, ongoing=(5, DamageType.UNTYPED))

    c.watch(AttackRolled, fumble, until=When.ENCOUNTER)


@power(
    "i3488p1",
    level=7,
    cls=ITEM,
    action=STANDARD,
    reach=CloseBlast(3),
    target=EACH_OTHER,
)
def i3488p1(c: Cast) -> None:
    """A flat attack bonus off the item's own level, rolled in the body."""
    if c.attack(get(c.ref).level + 3, AC).hit:
        c.damage("2d8")
        c.ongoing(5)


@power(
    "i709p1",
    level=7,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    trigger="you bloody an enemy with an attack that is not a critical hit",
    on=Trigger(Bloodied, _my_bloodying, "you bloody an enemy", at_once=True, creature=True),

)
def i709p1(c: Cast) -> None:
    """*"You bloody an enemy with an attack that is not a critical hit:
    you deal extra damage equal to your bonus critical damage."*

    **Both of the old note's premises were wrong, and each in a way worth
    naming.**

    It said the `crit_damage` mods are summed inside `resolve.deal_damage`'s
    own crit branch and *"nothing outside that branch can ask for the
    total"*. `c.total` is the general reader for any modifier key, and
    `crit_damage` is an ordinary one -- measured on a board, it answers 13
    and takes a laid +5 to 18. So the Effect is one call.

    It also said `Bloodied` carries no attack, so a critical hit could not
    be excluded. `Bloodied` does carry `source` and `power` and not
    `critical` -- but `Hit` carries `critical`, and the blow that bloodied
    this creature is the nearest preceding `Hit` on the bus from the same
    striker at the same target. Reading the log backwards is the idiom four
    other rows use for exactly this kind of lookback.

    **Found at the `Hit`, not assumed from its absence.** If no such `Hit`
    is on the log the row pays nothing: ongoing damage ticks a creature
    past the line with no attack at all -- which `Bloodied.source`'s own
    docstring names -- and that is not "an attack that is not a critical
    hit", it is no attack. #1221.
    """
    ev = c.trigger
    victim = getattr(ev, "actor", None)
    if victim is None:
        return
    blow = None
    for past in reversed(c.world.bus.log):
        if past.seq >= getattr(ev, "seq", 0):
            continue
        if (isinstance(past, Hit) and past.attacker == c.me
                and past.target == victim):
            blow = past
            break
    if blow is None or blow.critical:
        return
    extra = c.total("crit_damage", on=c.me)
    if extra > 0:
        # **`c.flat`, not `c.damage`.** The card says extra damage *equal
        # to* a number it names, and `c.damage` with a flat argument still
        # collects this creature's damage modifiers on top -- measured,
        # `c.damage(7)` landed 9 on the board. `from_attack` stays True:
        # it is part of the blow that bloodied the target, so resistance
        # and the weapon's keywords apply as they did to the hit.
        c.flat(extra, on=victim)


@power(
    "i734p1",
    level=7,
    cls=ITEM,
    usage=DAILY,
    action=STANDARD,
    reach=CloseBlast(3),
    target=EACH_OTHER,
    keywords=[Keyword.WEAPON],
    attack=Attack(DEX, vs=AC),
)
def i734p1(c: Cast) -> None:
    """Declared as its own blast rather than routed through `c.basic`,
    which makes one swing at one creature."""
    if c.strike():
        c.damage(c.w(ranged=True), c.dex_mod)


# -- level 8 ----------------------------------------------------------------


@power(
    "i1048x1",
    level=8,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1048x1(c: Cast) -> None:
    def on_crit(ev: Hit) -> None:
        if ev.attacker == c.me and ev.critical:
            c.penalty(WILL, 2, on=ev.target, until=When.EONT)

    c.watch(Hit, on_crit, until=When.ENCOUNTER)


@power(
    "i1048p1",
    level=8,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    trigger="you hit with the weapon",
    on=Trigger(Hit, by_this("i1048p1"), "you hit with the weapon"),
)
def i1048p1(c: Cast) -> None:
    c.penalty(WILL, 2, until=When.EONT)


@power(
    "i1075x1",
    level=8,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1075x1(c: Cast) -> None:
    """`dsl._stretched` reads a `"range"` modifier when a ranged line is
    measured, so lengthening the throw is an ordinary bonus and the column
    is left alone. The engine keeps one range number, so "and long range"
    is the same one. No type word on the card, so untyped."""
    c.bonus("range", max(c.str_mod, c.dex_mod), on=c.me, until=When.ENCOUNTER)


@power(
    "i1075p1",
    level=8,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(20),
    no_provoke=True,
    target=ONE_CREATURE,
    trigger="you miss with a ranged attack using this weapon",
    on=Trigger(Miss, both(by_this("i1075p1"), by_ranged), "you miss with a ranged attack"),
)
def i1075p1(c: Cast) -> None:
    """The weapon not returning is bookkeeping with no consequence here.
    The delayed shot waits on the victim's own turn beginning, which is a
    watch rather than a duration."""
    foe = c.target
    if foe is None:
        return

    def later(ev: TurnStart) -> None:
        if ev.actor == foe:
            c.basic(on=foe, ranged=True)

    c.watch(TurnStart, later, until=When.EOTNT, once=True)


@power(
    "i1100x1",
    level=8,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1100x1(c: Cast) -> None:
    """A holy symbol is an implement by another name. The extra critical
    damage is a `crit_damage` modifier, which is the same key the printed
    column writes into, and it takes the damage context's gate."""
    c.as_implement(only=("divine", "vampire"), on=c.me)
    c.bonus(
        "crit_damage",
        0,
        dice="2d10",
        on=c.me,
        until=When.ENCOUNTER,
        when=_against(c, "undead"),
    )


@power(
    "i1100p1",
    level=8,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.RADIANT],
    trigger="you hit an undead creature with this weapon",
    on=Trigger(Hit, both(by_this("i1100p1"), _struck_kind("undead")), "you hit with this weapon",
        at_once=True, creature=True),
)
def i1100p1(c: Cast) -> None:
    c.damage("2d10", dtype=DamageType.RADIANT)


@power(
    "i1128x1",
    level=8,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1128x1(c: Cast) -> None:
    """"And checks" is the blanket `"skill"` key: `skills.modifier` totals
    `"skill"` as well as `"skill:<name>"`, so one modifier covers every
    check rather than needing one per skill."""
    plus = c.enhancement

    def on_crit(ev: Hit) -> None:
        if ev.attacker != c.me or not ev.critical:
            return
        for d in (AC, FORT, REF, WILL):
            c.penalty(d, plus, on=ev.target, until=When.EONT)
        c.penalty("skill", plus, on=ev.target, until=When.EONT)

    c.watch(Hit, on_crit, until=When.ENCOUNTER)


@power(
    "i1128p1",
    level=8,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(20),
    no_provoke=True,
    target=ONE_CREATURE,
    keywords=[Keyword.FEAR],
    trigger="you hit with this weapon",
    on=Trigger(Hit, by_this("i1128p1"), "you hit with this weapon"),
)
def i1128p1(c: Cast) -> None:
    """Same shape as the property above, and the same blanket skill key."""
    for d in (AC, FORT, REF, WILL):
        c.penalty(d, c.enhancement, until=When.EONT)
    c.penalty("skill", c.enhancement, until=When.EONT)


@power(
    "i1159x1",
    level=8,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1159x1(c: Cast) -> None:
    def on_crit(ev: Hit) -> None:
        if ev.attacker != c.me or not ev.critical:
            return
        if c.kinds_of(on=ev.target) & {"earth", "plant"}:
            c.dazed(on=ev.target, until=When.EONT)

    c.watch(Hit, on_crit, until=When.ENCOUNTER)


@power(
    "i1159p1",
    level=8,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    trigger="you hit with the weapon",
    on=Trigger(Hit, by_this("i1159p1"), "you hit with the weapon"),
)
def i1159p1(c: Cast) -> None:
    """The penalty is part of the same hold rather than a second effect, so
    it is read by the saving throw that hold provokes."""
    earthy = bool(c.kinds_of() & {"earth", "plant"})
    c.condition(
        Condition.RESTRAINED,
        until=When.SAVE_ENDS,
        save_mod=-5 if earthy else 0,
    )


@power(
    "i1308p1",
    level=8,
    cls=ITEM,
    usage=DAILY,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
)
def i1308p1(c: Cast) -> None:
    """`c.can_flank` is the modifier the flanking question reads to make an
    exception of somebody, which is exactly "you count as flanking whenever
    an ally is also adjacent"."""
    c.can_flank(on=c.me, until=When.EONT)


@power(
    "i1346p1",
    level=8,
    cls=ITEM,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.FORCE],
)
def i1346p1(c: Cast) -> None:
    c.endable(c.deals(DamageType.FORCE, on=c.me, until=When.ENCOUNTER), FREE)


@power(
    "i1346p2",
    level=8,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(20),
    no_provoke=True,
    target=ONE_CREATURE,
    keywords=[Keyword.FORCE],
    trigger="you hit with the weapon",
    on=Trigger(Hit, by_this("i1346p2"), "you hit with the weapon"),
)
def i1346p2(c: Cast) -> None:
    c.slide(1)
    c.condition(Condition.RESTRAINED, until=When.EONT)


@power(
    "i1466p1",
    level=8,
    cls=ITEM,
    usage=DAILY,
    action=ActionType.IMMEDIATE_REACTION,
    reach=Melee(2),
    target=ONE_CREATURE,
    trigger="an enemy within your reach makes a melee attack against you",
    on=Trigger(
        AttackDeclared,
        both(targets_me, by_melee),
        "an enemy swings at you in melee",
    ),
)
def i1466p1(c: Cast) -> None:
    c.basic(on=c.target)


@power(
    "i1467x1",
    level=8,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1467x1(c: Cast) -> None:
    """The darkvision plays -- the card grants it to whoever is wielding the
    weapon, which is the caster of an item trait.

    **The brutal property is written.** Brutal 1 is "reroll each damage die
    that comes up 1", which is `c.reroll_ones(below=2)` exactly -- read
    inside `_roll_damage`, per die, with the rest of the roll standing.

    The gate is laid on the modifier the verb returned, which is `f2705`'s
    idiom and for the same reason: `c.reroll_ones` takes no `when=` and
    `c.bonus` always has. **But `_reroll_floor` reads the hold with no
    context at all**, so the gate cannot be handed the target -- which is
    the whole of "against bloodied enemies". So the blow in flight is
    tracked instead: `AttackDeclared` in the BEFORE window records whether
    this swing's victim is a bloodied enemy, and the gate reads that.
    """
    c.darkvision()
    me = c.me
    bloodied: list[bool] = []

    def aiming(ev: AttackDeclared) -> None:
        bloodied.clear()
        if ev.attacker == me and c.bloodied(on=ev.target) and ev.target in c.enemies():
            bloodied.append(True)

    c.watch(
        AttackDeclared, aiming, until=When.ENCOUNTER, window=Window.BEFORE,
    )
    held = c.reroll_ones(on=me)
    for _owner, mod in held.mods if held is not None else ():
        mod.when = lambda _ctx: bool(bloodied)


@power(
    "i1467p1",
    level=8,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.NECROTIC],
    trigger="you hit with a melee attack",
    on=Trigger(Hit, both(by_me, by_melee), "you hit with a melee attack"),
)
def i1467p1(c: Cast) -> None:
    for e in c.within(1):
        if e != c.me:
            c.flat(5, dtype=DamageType.NECROTIC, on=e)


@power(
    "i1557x1",
    level=8,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1557x1(c: Cast) -> None:
    c.bonus(
        "skill:intimidate", c.enhancement, kind="item", on=c.me, until=When.ENCOUNTER
    )


@power(
    "i1557p1",
    level=8,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=CloseBurst(2),
    target=EACH_ENEMY,
    keywords=[Keyword.FEAR, Keyword.WEAPON],
    attack=Attack(CHA, vs=WILL),
    trigger="you reduce an enemy to 0 hit points with this weapon",
    on=Trigger(Dropped, by_this("i1557p1"), "you drop an enemy with this weapon", creature=True),
)
def i1557p1(c: Cast) -> None:
    """The printed "+2 and the enhancement" rides on the roll rather than
    becoming a modifier. The daze is conditional on where the target ends
    its turn, which is a watch on the turn ending and not a duration."""
    if not c.strike(plus=2 + c.enhancement):
        return
    foe = c.target
    if foe is None:
        return
    held = c.penalty("attack", 2, on=foe, until=When.SAVE_ENDS)
    if held is None:
        return

    def at_end(ev: TurnEnd) -> None:
        if ev.actor == foe and c.adjacent(foe):
            c.dazed(on=foe, until=When.EOTNT)

    watcher = c.watch(TurnEnd, at_end, until=When.ENCOUNTER)
    held.on_end.append(lambda: c.world.effects.end(watcher, "the target saved"))


@power(
    "i1672p1",
    level=8,
    cls=ITEM,
    usage=ENCOUNTER,
    action=ActionType.OPPORTUNITY,
    reach=Melee(1),
    target=ONE_CREATURE,
    trigger="an enemy misses you with a melee attack",
    on=Trigger(Miss, both(targets_me, by_melee), "an enemy misses you in melee"),
)
def i1672p1(c: Cast) -> None:
    c.weakened(until=When.EOTNT)


@power(
    "i1687p1",
    level=8,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    trigger="you score a critical hit against an enemy",
    on=Trigger(Hit, _crit_by_me, "you score a critical hit"),
)
def i1687p1(c: Cast) -> None:
    c.vulnerable(5, DamageType.NECROTIC, until=When.SAVE_ENDS)


@power(
    "i1688p1",
    level=8,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.HEALING],
    trigger="you bloody an enemy with an attack",
    on=Trigger(Bloodied, _my_bloodying, "you bloody an enemy", creature=True),
)
def i1688p1(c: Cast) -> None:
    """Healing, when the blow that bloodied came through **this** weapon.

    `Bloodied.power` was added for the four rows printing the blow's
    *shape* -- "bloodied from a melee attack" -- and `by_melee_only`
    answers those. This card asks a different question: *"an attack that
    uses the augmented weapon"*, which is **which weapon the blow came
    through**, and the ref of the row cannot say -- a weapon power and a
    basic attack can both be swung with either hand.

    **`Bloodied.weapon` exists now** (#653), stamped by the `Cast` that
    struck, which is the only thing that knows. The gate is in the body
    rather than in the `on=` predicate because the comparison needs
    `c.my_weapon()` -- the weapon this row's item sits on -- and a
    predicate is handed no `Cast`.

    Without the gate any bloodying this wielder did paid out, which was
    wider than the card. Paragon steps are out of scope."""
    mine = c.my_weapon()
    if mine is None or getattr(c.trigger, "weapon", "") != mine.ref:
        return
    c.heal(10, on=c.me)


@power(
    "i1839p1",
    level=8,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    trigger="you hit with the weapon",
    on=Trigger(Hit, by_this("i1839p1"), "you hit with the weapon"),
)
def i1839p1(c: Cast) -> None:
    """"You determine the first square the creature moves to."

    **The chokepoint is one place, and the note above was wrong about
    why.** It said *"a move is proposed and refused, never
    redirected"*. Refusal is indeed all a `Decision` offers, and
    `MoveStart` is the wrong lever twice over: its `to` is documented as
    *"the end of the move, not the next square"*, and it is emitted once
    per move action rather than per square. So nothing there can reach a
    first square.

    `walk`'s own step loop can. It is `for n, sq in enumerate(leg)`, so
    `n == 0` **is** the first square, named and in one function, and
    every piece the clause needs is already built:

    * `World.decide(actor, kind, options, prompt)` takes the deciding
      creature as its first argument, so the *holder* can be asked about
      somebody else's move -- which is the whole shape of this card;
    * `Grid.passable` says which neighbours are legal choices;
    * `Movement` is where a per-creature movement fact lives, and an
      `Effect` with `on_end` restoring the default is the ordinary way
      to give it the printed duration;
    * `walk` and `shift` are separate functions from `teleport`, so
      *"other than teleportation"* costs nothing to honour, and
      `world.turn == eid` is *"on its turn"*.

    **What was genuinely hard was not the hook, it was reconnection.**
    `walk` is handed a whole `path` by its caller. Substituting `leg[0]`
    leaves the rest of that path starting from a square the creature is
    no longer on, so the remainder may not connect -- and a wrong fix
    there either walks a creature through a wall or hands it more squares
    than its speed, neither of which raises. That was the design question
    and it is why this row waited.

    ## Written: the ruling moved the question, it did not answer it

    Camille, asked directly on `#1602`, 2026-11-27:

    > *"choose the square at time of power usage, and then only offer the
    > enemy routes which pass through that square first."*

    That dissolves the reconnection problem rather than solving it. The
    square is chosen **now**, while this power resolves, and the clause
    then **filters what is offered** instead of rewriting a chosen path --
    so no path is ever edited and nothing can disconnect. The hook moved
    from `walk`'s step loop to the end of `movement.reachable`, beside the
    tether and the keep-away filter, which are the same shape.

    Three consequences worth stating, none of them obvious from the
    ruling:

    * **Teleports are exempt without a test.** `actions._teleports`
      enumerates with `spread` over a range and never calls `reachable`,
      so *"other than teleportation"* costs nothing -- the old note
      guessed this and it turned out to be true for a different reason
      than the one it gave.
    * **A shove still works**, and should: push, pull and slide do not
      come through `reachable` either. The holder steers where the
      creature *chooses* to go, which is exactly the distinction
      `kept_away_from` already draws about the printed word "willingly".
    * **"On its turn" needs no test here.** `reachable` is asked when the
      mover is choosing, so the filter can only bite a creature taking its
      own move.

    `c.steer()` asks the **holder** -- `c.choose(..., who=c.me)` -- which
    is the one thing about this card that has no sibling in the tree: a
    decision about somebody else's movement, made by the creature that hit
    them. Measured on the audit board: a foe with **35** routes has **7**
    once steered, every one of them starting on the chosen square, and the
    chosen square itself still offered as a one-square move.

    #1578, #1602."""
    c.steer()
    if "construct" in c.kinds_of():
        c.damage("1d10")


@power(
    "i1874x1",
    level=8,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i1874x1(c: Cast) -> None:
    """One square on every blink, which is the whole card.

    **"Any teleport you make" is `c.extend_every`, and the old note was
    stale.** It said `c.extend_move` keys on one row's ref so a blanket line
    has nothing to aim at -- true of that verb, and `c.extend_every` is the
    other one: `Cast.teleport` reads `_extra_every(mover, "teleport")`
    unconditionally, so the row needs no cooperation from the teleporting
    power at all. The verb knows the kind because the row called
    `c.teleport`; the row never has to say. #551's recorded verdict, which
    had been sitting unapplied.

    The old note reached for `c.forces`, which lengthens a push, a pull or
    a slide -- the forced-movement family, and a blink is none of those.
    That was the right reading of the wrong verb."""
    c.extend_every("teleport", 1)


@power(
    "i1874p1",
    level=8,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.TELEPORTATION],
    trigger="you hit with the weapon",
    on=Trigger(Hit, by_this("i1874p1"), "you hit with the weapon"),
)
def i1874p1(c: Cast) -> None:
    foe = c.target
    if foe is not None:
        c.teleport(2, who=foe)


@power(
    "i1890p1",
    level=8,
    cls=ITEM,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.ACID, Keyword.POISON],
)
def i1890p1(c: Cast) -> None:
    """Written. The whole clause is one `c.deals(dtypes=)`: "all damage
    dealt by this weapon is acid damage **and** poison damage" is one blow
    that is both, not acid with a poison rider, and the printed rule
    resists it only as far as the target resists *every* type in it.
    `resolve.deal_damage` has done that arithmetic since #420; the standing
    retype was the half that could not reach it, and this row was laid as
    acid alone.

    The free action back is `c.endable` over the hold, which is what
    `i2595p1` beside it already does."""
    c.endable(
        c.deals(
            dtypes=(DamageType.ACID, DamageType.POISON),
            on=c.me, until=When.ENCOUNTER,
        ),
        FREE,
    )


@power(
    "i1890p2",
    level=8,
    cls=ITEM,
    usage=DAILY,
    action=STANDARD,
    reach=CloseBlast(3),
    target=EACH_ENEMY,
    keywords=[Keyword.ACID, Keyword.POISON],
    attack=Attack(STR, vs=FORT),
)
def i1890p2(c: Cast) -> None:
    """One blow that is acid and poison at once, not two rolls: `dtypes=`
    carries both and resistance has to cover both to count."""
    if c.strike():
        c.damage("2d8", c.str_mod, dtypes=(DamageType.ACID, DamageType.POISON))


@power(
    "i2030x1",
    level=8,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2030x1(c: Cast) -> None:
    c.as_implement(only=("bard",), on=c.me)


@power(
    "i2030p1",
    level=8,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    trigger="you hit an enemy with a bard attack power using this blade",
    on=Trigger(Hit, _of_class("bard", attacking=True), "you hit with a bard attack", creature=True),
)
def i2030p1(c: Cast) -> None:
    foe = c.target
    if foe is None:
        return
    seers = [a for a in c.allies() if c.can_see(a)]
    if seers:
        c.bonus(
            "attack",
            4,
            kind="power",
            on=c.choose(seers, "who takes the opening"),
            until=When.ENCOUNTER,
            once=True,
            when=_aimed_at(foe),
        )


@power(
    "i2139x1",
    level=8,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2139x1(c: Cast) -> None:
    """Whether a creature was a minion is not asked: its hit points are in
    the database and the downfall event says nothing about them. "Either"
    is a genuine choice, so it is offered."""

    def on_kill(ev: Dropped) -> None:
        if not by_this("i2139x1")(c.world, c.me, ev) or c.is_minion(on=ev.actor):
            return
        if c.may("spend a healing surge", who=c.me):
            c.surge(on=c.me)
        else:
            c.save(on=c.me)

    c.watch(Dropped, on_kill, until=When.ENCOUNTER)


@power(
    "i2358p1",
    level=8,
    cls=ITEM,
    usage=DAILY,
    action=ActionType.IMMEDIATE_INTERRUPT,
    reach=PERSONAL,
    target=SELF,
    trigger="an ally you can see makes an attack roll",
    on=Trigger(
        AttackDeclared,
        _ally_swings,
        "an ally swings",
        window=Window.BEFORE,
    ),
)
def i2358p1(c: Cast) -> None:
    """Answered on the declaration rather than on the roll, so the bonus is
    installed before the die is read.

    *"Which other items the ally is wearing is not a question the board
    answers"* is what the marker said, and `item_set` answers it now:
    `i2358` is the fourth of `i433`'s five, and the +2 is asked of the
    **ally** rather than of the wearer. `Gear.worn` is where it is counted
    from, which is why a set spanning a blade and a holy symbol is one
    read -- see `query.set_items_on`.

    The whole bonus is one number, so the increase is folded into
    `amount` rather than laid as a second modifier: two `kind=`-less
    bonuses on one key would stack, and the card prints one bonus that is
    larger, not two bonuses."""
    ally = getattr(c.trigger, "attacker", None)
    if ally is None:
        return
    amount = max(c.cha_mod, c.str_mod)
    if c.item_set(on=ally):
        amount += 2
    c.bonus("attack", amount, on=ally, until=When.EOT, once=True)
    c.bonus("damage", amount, on=ally, until=When.EOT, once=True)


@power(
    "i2359x1",
    level=8,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2359x1(c: Cast) -> None:
    """The square lands; the bonded-weapon penalty does not.

    **"Any teleport you make" is `c.extend_every`, and the old note was
    stale.** It said `c.extend_move` keys on one row's ref so a blanket line
    has nothing to aim at -- true of that verb, and `c.extend_every` is the
    other one: `Cast.teleport` reads `_extra_every(mover, "teleport")`
    unconditionally, so the row needs no cooperation from the teleporting
    power at all. The verb knows the kind because the row called
    `c.teleport`; the row never has to say. #551's recorded verdict, which
    had been sitting unapplied.

    **`dropped=` and not `todo=`, and the marker moved for that reason.**
    The card's other sentence is a -2 for *any other creature* attacking
    with this weapon while it is bonded to the wearer -- a fact about who is
    holding the item, which nothing asks, and `cf:swordmage-f0`'s bond is
    not recorded anywhere a penalty could read. That clause is a benefit
    withheld from an enemy rather than one this row's holder loses, so the
    row plays correctly short of it; `ranger_b.f2361`'s reading.

    **Re-pointed to `Gear.owned`, which is the thing that is missing.**
    The note above already named it -- the bond is not recorded -- and
    `cf:swordmage-f0` carries `Gear.owned` for exactly that, so this row
    joins its group rather than keeping a private spelling that also
    bundled the penalty half. Once the record exists the penalty is
    ordinary `c.penalty` gated on whether the wielder is the owner; there
    was never a second gap to name.

    **And the clause IS reachable, which I had doubted in writing.** The
    worry was that nothing hands a character's weapon to another
    creature, so the penalty would be a clause no board could fire --
    the trap `i1145p1`'s note names from the other side.
    `c.disarm(catch=True)` refutes it: it knocks a weapon out of a hand
    and puts it into the catcher's, which is exactly the printed *"any
    other creature"* attacking with this blade. So this is worth
    building rather than a candidate for declining.

    What is still open is **where the modifier lives**, and that is a
    design question rather than a gap: a penalty is carried by a
    creature, and this one belongs to the **weapon** -- it should follow
    the blade to whoever picks it up rather than sit on a list of
    everybody who might. Settle that before writing it. #1574.

    **And it is deliberately NOT `c.bonded()`**, which two rows in
    `weapon_c.py` carry. Those print a different bond: one made during an
    extended rest, specific to the item, with one bonded wielder at a time
    and the item's powers locked to that wielder. This row's bond is the
    **swordmage class feature's**, which the card names by ref. Same word,
    two mechanisms -- so two symbols is right here, and collapsing them
    would be the mistake rather than the fix. Checked by reading all three
    cards, because `blocked.py --group` shows only the spellings."""
    c.extend_every("teleport", 1)
    # **The bond, recorded on the blade rather than on its owner.** The
    # card's condition is *"while this weapon is bonded to you with the
    # swordmage cf:swordmage-f0 class feature"*, so the gate is whether
    # this holder has that feature -- the bond itself is an hour of
    # meditation between fights and has no moment in a fight to happen in.
    #
    # Written here and not in `cf:swordmage-f0` because the penalty is
    # **this item's** clause: another swordmage's bonded blade penalises
    # nobody unless it is also this item. Writing it into the class
    # feature would hand the clause to every bonded weapon in the game.
    #
    # `Weapon.bonded_to` and not a `Gear` set, because the record has to
    # survive the blade changing hands -- see its own note, and
    # `Cast._attack_bonus` for the read.
    blade = c.my_weapon()
    if blade is not None and c.feat("cf:swordmage-f0"):
        blade.bonded_to = c.me


@power(
    "i2359p1",
    level=8,
    cls=ITEM,
    usage=DAILY,
    action=MOVE,
    reach=CloseBurst(5),
    target=Target(side="team", count=2),
    keywords=[Keyword.TELEPORTATION],
)
def i2359p1(c: Cast) -> None:
    """`c.first` carries the once-per-power half: the wielder goes with
    them, not once per ally."""
    if c.first:
        c.teleport(5)
    if c.target is not None:
        c.teleport(5, who=c.target)


@power(
    "i2389x1",
    level=8,
    cls=ITEM,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=SELF,
)
def i2389x1(c: Cast) -> None:
    def on_kill(ev: Dropped) -> None:
        if by_this("i2389x1")(c.world, c.me, ev):
            c.conceal(on=c.me, until=When.EONT)

    c.watch(Dropped, on_kill, until=When.ENCOUNTER)


@power(
    "i2389p1",
    level=8,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    keywords=[Keyword.ZONE],
    trigger="you hit an enemy with this weapon",
    on=Trigger(Hit, by_this("i2389p1"), "you hit an enemy with this weapon", creature=True),
)
def i2389p1(c: Cast) -> None:
    """"Heavily obscured" is a zone that sight does not cross. Dismissing
    it early is a free action with nothing to hold it, and the zone simply
    runs to the end of the fight."""
    foe = c.target
    if foe is None:
        return
    here = _square_of(c, foe)
    if here is not None:
        c.endable(c.zone(spread({here}, 2), blocks_sight=True, until=When.ENCOUNTER),
                  ActionType.FREE)


@power(
    "i2416p1",
    level=8,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Ranged(20),
    no_provoke=True,
    target=ONE_CREATURE,
    trigger="you hit an enemy with an attack using this weapon",
    on=Trigger(Hit, by_this("i2416p1"), "you hit an enemy with this weapon", creature=True),
)
def i2416p1(c: Cast) -> None:
    """`c.ignore_cover` takes a gate, so the waiver is held to the one
    creature the card names rather than to everything you shoot at."""
    foe = c.target
    if foe is not None:
        c.ignore_cover(on=c.me, until=When.ENCOUNTER, when=_aimed_at(foe))


@power(
    "i2435p1",
    level=8,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(1),
    target=ONE_CREATURE,
    trigger="you hit an enemy with an attack using this weapon",
    on=Trigger(Hit, by_this("i2435p1"), "you hit an enemy with this weapon", at_once=True,
               creature=True),
    keywords=[Keyword.AUGMENTABLE],
)
def i2435p1(c: Cast) -> None:
    c.damage("2d6" if c.augment_with(1) else "1d6", hit=c.trigger)


@power(
    "i2495p1",
    level=8,
    cls=ITEM,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.COLD],
)
def i2495p1(c: Cast) -> None:
    c.endable(c.deals(DamageType.COLD, on=c.me, until=When.ENCOUNTER), FREE)


@power(
    "i2495p2",
    level=8,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=Melee(2),
    target=ONE_CREATURE,
    keywords=[Keyword.COLD],
    trigger="you hit with the weapon",
    on=Trigger(Hit, by_this("i2495p2"), "you hit with the weapon", at_once=True),
)
def i2495p2(c: Cast) -> None:
    c.damage("1d8", dtype=DamageType.COLD, hit=c.trigger)
    c.slowed(until=When.EONT)


@power(
    "i2703p1",
    level=8,
    cls=ITEM,
    usage=DAILY,
    action=FREE,
    reach=PERSONAL,
    target=SELF,
    trigger="you make an attack against AC with this weapon",
    on=Trigger(
        AttackDeclared,
        _ac_attack_by_me,
        "you attack against AC",
        window=Window.BEFORE,
    ),
)
def i2703p1(c: Cast) -> None:
    """`AttackDeclared.vs` is mutable and `resolve.attack` reads it back off
    the event after the window rather than off the parameter it was called
    with -- the docstring there says so outright -- so moving the defence
    is an assignment and needs no verb."""
    ev = c.trigger
    if ev is not None:
        ev.vs = FORT
