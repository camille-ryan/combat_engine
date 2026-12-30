"""Beast form, and the shapes of sentence every file in this package repeats.

The class's own shape-change is `p5032` at the foot of this file; the other
doors into beast form are the nine rows printing "you assume the <shape>"
and the two at level 2 printing "you use wild shape".
Most rows carrying the printed Beast Form keyword are gated on being in one,
and the gate is `requires=`, so the interface refuses the row rather than the
body quietly doing nothing.

**Not all of them, and this file used to say otherwise.** It read "everything
carrying the keyword is gated on being in one -- that is what the keyword
means", and that premise is false: 21 rows carry the keyword with no gate, 0
carry the gate with no keyword, and three of the 21 roll an attack whose card
prints no Requirement at all. So the keyword is the wider and truer fact and
the gate is a subset of it. #744.

`Keyword.BEAST_FORM` exists -- this file claimed it did not, and so did two
rows that copied the claim -- so "with beast form powers" is asked as **"does
the row that is rolling print the keyword, or is it gated on
`in_beast_form`"**. Both, because #486 records 2,916 headers omitting a
keyword the database names: a row whose header lost it is still caught by its
gate.

Every form wears the same label. Each printed line ends the last one --
"until you use wild shape again" -- and `c.form` does not displace a
previous form the way `c.stance` displaces a stance, so the old shape is
ended by hand.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

from combat_engine.content.powers.cards import active
from combat_engine.engine import (
    AT_WILL,
    MINOR,
    PERSONAL,
    SELF,
    Cast,
    Condition,
    DamageType,
    Effect,
    Event,
    Keyword,
    TurnEnd,
    TurnStart,
    When,
    World,
    ZoneEntered,
    get,
    power,
)
from combat_engine.engine.events import Hit, PowerUsed, ZoneExited
from combat_engine.engine.query import in_form as in_a_form
from combat_engine.engine.query import shaped
from combat_engine.engine.types import ActionType
from combat_engine.engine.zones import Zone

#: The one label every druid form wears.
BEAST = "druid beast form"


# -- the keyword, as a gate -------------------------------------------------


def in_beast_form(world: World, eid: int) -> bool:
    """A printed Beast Form keyword, as a Requirement the interface reads.

    Three themes give the shape too. The engine's `in_form` alone says yes to somebody
    who has taken no shape at all, so `shaped` stands beside it.
    """
    return (any(e.label == BEAST for e in world.effects.of(eid))
            or (shaped(world, eid) and in_a_form(world, eid, "beast")))


def out_of_beast_form(world: World, eid: int) -> bool:
    return not in_beast_form(world, eid)


def in_form(ref: str) -> Callable[[World, int], bool]:
    """"Requirement: the p#### power must be active", on a shape's own attack.

    `cards.active` alone reads the wrong thing here. Every shape wears the
    one label, so the hold that tells them apart is the one the assuming row
    leaves behind under its own ref -- and being in beast form at all is
    asked as well, so the attack is recognisable as a beast form power by
    `beast_row` like any other.
    """
    behind = active(ref)

    def check(world: World, eid: int) -> bool:
        return in_beast_form(world, eid) and behind(world, eid)

    check.beast_form = True
    return check


def beast_row(
    ctx: dict[str, Any], *, world: Any = None, who: int | None = None
) -> bool:
    """Is the row rolling this one of the beast form ones?

    `ctx["power"]` is the ref of whatever is rolling -- the attack context
    spells it `power` and `Cast.damage` puts the same ref on the damage
    context, so one question serves both.

    **The printed keyword first, and the gate as well.** This used to read
    the gate alone, "because there is no keyword", and `Keyword.BEAST_FORM`
    has been in `types.py` all along with 68 rows declaring it. Measured:

    | | rows |
    |---|---|
    | keyword and gate | 47 |
    | keyword, no gate | 21 |
    | gate, no keyword | 0 |

    So the gate was a strict subset and **three printed beast form attacks
    were invisible to all five readings** -- `p16525b`, `p16530b` and
    `p16535b`, level 0, whose cards print no Requirement, so they were not
    merely missing a header their siblings carry. They under-paid the +1 and
    +2 damage riders silently. The other 18 are shape-assuming rows that
    roll nothing, so the damage gates never read them either way; they do
    now answer True to the two *use*-event readings, which is right -- a
    beast form stance is a beast form power by its own printed keyword.

    **The gate stays, and deleting it leaves the driver green.** 0 rows
    carry it without the keyword, so nothing in the tree needs it today --
    planting it away reddens nothing, which is the state a reader should
    know about before reading it as dead code. It is here for the header
    that loses its keyword: #486 records 2,916 headers omitting one the
    database names. The same arrangement, and the same warning,
    `Cast._rolled_above` writes down about its own pair of guards.

    **A keyword granted per character is reached now, and it needed the
    creature.** This note used to end *"that needs the creature and two of
    the five callers build a ctx holding only `power`. f2880 wants exactly
    that and is still marked"* -- which was the whole of that row's gap.
    `c.counts_as_keyword` writes `Powers.granted_keywords` and
    `dsl.keywords_of` reads it, so `world` and `who` are what this was
    missing; every caller had both to hand and simply was not passing
    them.

    **Reading `p.keywords` alone was the fault, and `dsl.keywords_of`'s own
    docstring names it**: *"Read this, never `Power.keywords` directly: a
    row's keywords are header data"*. The declared check stays first
    because it is a frozenset membership and answers for the 68 rows that
    print the keyword without touching the world.

    Both parameters default to `None` so a caller that genuinely has no
    creature -- a question about a row rather than about a use -- keeps
    today's answer rather than being made to invent one. `#744`, `#1029`,
    `#1112`.
    """
    p = get(ctx.get("power", "") or "")
    if p is None:
        return False
    if Keyword.BEAST_FORM in p.keywords:
        return True
    # The per-character grant: `f2880` treats a borrowed racial power as
    # though it had the keyword, which no header says and only
    # `keywords_of` can answer.
    actor = who if who is not None else (
        ctx.get("attacker") or ctx.get("actor") or ctx.get("source")
    )
    # **The pair-guard is defensive and planting it away reddens
    # nothing**, which is worth saying for the reason the gate paragraph
    # above says it of itself: `keywords_of` tolerates a `None` actor and
    # answers the declared set, so loosening this to `or` is
    # behaviourally identical and no assertion can tell the two apart. It
    # is here to avoid a pointless lookup, not to change an answer.
    if world is not None and actor is not None:
        from combat_engine.engine.dsl import keywords_of

        if Keyword.BEAST_FORM in keywords_of(world, actor, p):
            return True
    return p.requires is in_beast_form or getattr(p.requires, "beast_form", False)


def take_beast_form(
    c: Cast,
    *,
    conditions: Iterable[Condition] = (),
    modes: dict[str, int] | None = None,
) -> Effect:
    """Assume beast form, ending whichever shape was already worn.

    The row that assumed it also leaves its own ref behind, because the
    attack printed beside a shape asks for *that* shape by name and one
    shared label cannot answer. It ends when the shape does.
    """
    for effect in list(c.world.effects.of(c.me)):
        if effect.label == BEAST:
            c.world.effects.end(effect, "wild shape again")
    shape = c.form(
        conditions=conditions,
        modes=modes,
        until=When.ENCOUNTER,
        revert=ActionType.MINOR,
        label=BEAST,
    )
    # **The printed restriction, which the class power did not carry.**
    # `#1130`. The card says *"while you are in beast form, you can't use
    # weapon or implement attack powers that lack the beast form keyword,
    # although you can sustain such powers"* -- and this helper, which is
    # how all 13 of its callers get a druid into the shape, imposed
    # nothing. A feat's duplicate of the same card (`f3646b`) had the
    # `c.forbid` call; the power every dealt druid holds did not, so a
    # druid in beast form could swing anything.
    #
    # **Through `ends_with`, which is the whole reason that helper is
    # here.** `c.forbid` takes `until=When.ENCOUNTER` -- the longer of the
    # two printed clocks -- and the shorter one is the form itself. Laid
    # bare it would survive changing back, leaving a druid in humanoid
    # form barred from its own weapons. That is the bug `ends_with`'s
    # docstring already describes in the other direction: *"without it a
    # druid stepping out of the shape kept what the shape gave it."*
    #
    # `Keyword.BEAST_FORM` and not the wider *"keyword or the
    # `in_beast_form` gate"* test, and that is measured rather than
    # assumed: every row carrying the gate also declares the keyword (this
    # module's own note, #744), and **0 declared rows have lost it** -- 65
    # in the database against 68 declared, with `keywords.py` reporting no
    # omissions. So the bare keyword bars exactly the rows print bars.
    #
    # The *"although you can sustain such powers"* exception is already
    # honoured one layer down: `dsl.usable` exempts `powers.sustainable`.
    ends_with(c, shape,
              c.effect(c.ref, on=c.me, until=When.ENCOUNTER),
              c.forbid(lacking=Keyword.BEAST_FORM, on=c.me,
                       until=When.ENCOUNTER))
    return shape


def current_form(c: Cast) -> Effect | None:
    """The shape this druid is wearing, for a row that ends when it does."""
    for effect in c.world.effects.of(c.me):
        if effect.label == BEAST:
            return effect
    return None


def ends_with(c: Cast, shape: Effect | None, *holds: Effect | None) -> None:
    """Tie a while-in-this-form benefit to the form itself.

    The benefits are written `until=When.ENCOUNTER` because that is the
    longer of the two printed clocks; this is the shorter one, and without
    it a druid stepping out of the shape kept what the shape gave it.
    """
    if shape is None:
        return
    for hold in holds:
        if hold is not None:
            shape.on_end.append(lambda h=hold: c.world.effects.end(h, "the form ended"))


# -- the druid's second ability ---------------------------------------------


#: **The druid legs whose secondary ability is Constitution.** Read off
#: `chargen.BUILDS["druid"]`, which carries four legs named for the
#: features that print them -- `f1s0` and `f1s2` take `CON`, `f1s1` and
#: `f1s3` take `DEX`. Named here rather than imported because `chargen`
#: reads `content` and a module-level import the other way would close a
#: cycle. Re-check with:
#:
#:     [(b.name, b.secondary) for b in chargen.BUILDS["druid"]]
_CON_LEGS = ("f1s0", "f1s2")


def fork_mod(c: Cast) -> int:
    """"Your Constitution or Dexterity modifier" -- the fork, asked properly.

    **This used to take `max(c.con_mod, c.dex_mod)`**, on a premise stated
    at the top of `level_1_c.py`: that `chargen.BUILDS["druid"]` holds one
    build named `standard`, so there was no leg to ask about. It holds
    **four**, and none of them is called `standard` -- so the name that
    premise asserted does not exist, and `c.build("standard")` would have
    answered False for every druid ever dealt. #1349, #1346.

    The fork is the printed guardian/predator split and the legs already
    encode it: the two in `_CON_LEGS` carry Constitution as their
    secondary ability and the other two carry Dexterity. So the clause
    needs no build *name* at all -- it is a two-way question the data
    answers.

    **The larger is still the fallback, and only as a fallback.** A
    creature with no leg dealt -- a monster druid, a hand-built sheet --
    has no answer to give, and `max` is the number a character built on
    either leg would have had. It is now the exception rather than the
    rule, which is the whole correction: on a dealt druid the two differ,
    and taking the larger quietly handed the guardian the predator's
    Dexterity whenever it was higher.
    """
    if any(c.build(leg) for leg in _CON_LEGS):
        return c.con_mod
    if c.build("f1s1") or c.build("f1s3"):
        return c.dex_mod
    return max(c.con_mod, c.dex_mod)


# -- reading one use of a row across its targets ----------------------------


def hit_anybody(c: Cast) -> bool:
    """Did this use of this row land on anybody yet?

    The body runs once per target against one `Cast`, so a tally cannot live
    in a local. `use` stamps a `PowerUsed` first and every `Hit` after it
    belongs to this one use.
    """
    log = c.world.bus.log
    start = 0
    for i in range(len(log) - 1, -1, -1):
        ev = log[i]
        if isinstance(ev, PowerUsed) and ev.power == c.ref and ev.actor == c.me:
            start = i
            break
    return any(
        isinstance(ev, Hit) and ev.attacker == c.me and ev.power == c.ref
        for ev in log[start:]
    )


# -- ground that does something to whoever stands on it ---------------------


def zone_hold(
    c: Cast,
    zone: int,
    eligible: Callable[[int], bool],
    hold: Callable[[int], Effect | None],
    *,
    until: When = When.ENCOUNTER,
) -> int:
    """Occupants of a zone carry a hold for as long as they are inside.

    Membership is diffed by the zone rather than recomputed: `ZoneEntered`
    and `ZoneExited` are the two moments the hold goes on and comes off.
    Whoever is already standing inside is caught at the end, because making
    the zone refreshes membership before its id exists to be recognised.
    """
    held: dict[int, Effect] = {}

    def take(who: int) -> None:
        if who in held or not eligible(who):
            return
        effect = hold(who)
        if effect is not None:
            held[who] = effect

    def entered(ev: ZoneEntered) -> None:
        if ev.zone == zone:
            take(ev.actor)

    def left(ev: ZoneExited) -> None:
        effect = held.pop(ev.actor, None) if ev.zone == zone else None
        if effect is not None:
            c.world.effects.end(effect, "left the zone")

    c.watch(ZoneEntered, entered, until=until, on=c.me, label=f"{c.ref} in")
    c.watch(ZoneExited, left, until=until, on=c.me, label=f"{c.ref} out")
    for actor in c.world.zones.occupants(zone):
        take(actor)
    return zone


def aura_hold(
    c: Cast,
    radius: int,
    eligible: Callable[[int], bool],
    hold: Callable[[int], Effect | None],
    *,
    until: When = When.ENCOUNTER,
    difficult: str = "",
) -> int:
    """The same, for ground that follows the druid about.

    `difficult` names the sort of rough going the aura's squares are, for
    the rows printing "the aura is difficult terrain for your enemies".
    `c.aura` takes no such argument, so it is set on the `Zone` afterwards;
    whoever is exempt is given `c.ignores_difficult` with the same word.
    """
    ring = c.aura(radius, until=until)
    if difficult:
        zone = c.world.get(ring, Zone)
        if zone is not None:
            zone.difficult = difficult
    return zone_hold(c, ring, eligible, hold, until=until)


def rough_aura(c: Cast, radius: int, *, until: When = When.ENCOUNTER) -> int:
    """Ground that follows the druid and is hard going **for enemies**.

    Difficult terrain is a property of the square rather than of who is
    standing on it, so the sort of going is named and everybody on the
    druid's own side is excused from that name. `c.aura` takes no
    `difficult=` argument, which is why the `Zone` is written to directly.
    """
    ring = c.aura(radius, until=until)
    zone = c.world.get(ring, Zone)
    if zone is not None:
        zone.difficult = c.ref
    for friend in (c.me, *c.allies()):
        c.ignores_difficult(c.ref, on=friend, until=until)
    return ring


def burns_if(
    c: Cast,
    zone: int,
    amount: str | int,
    dtype: DamageType = DamageType.UNTYPED,
    *,
    ok: Callable[[int], bool] | None = None,
    until: When = When.ENCOUNTER,
) -> None:
    """`c.burns`, but only for some of the people standing in it.

    That method bites everybody, and a great many of these zones bite
    enemies only. The once-a-turn latch is the same one it keeps.
    """
    struck: dict[int, int] = {}

    def bite(who: int) -> None:
        if struck.get(who) == c.world.round or (ok is not None and not ok(who)):
            return
        struck[who] = c.world.round
        bit = c.roll(amount) if isinstance(amount, str) else amount
        c.world.damage(c.me, who, bit, dtype, detail=f"{c.ref} zone")

    def entered(ev: ZoneEntered) -> None:
        if ev.zone == zone:
            bite(ev.actor)

    def dawn(ev: TurnStart) -> None:
        if not ev.ghost and ev.actor in c.world.zones.occupants(zone):
            bite(ev.actor)

    c.watch(ZoneEntered, entered, until=until, on=c.me, label=f"{c.ref} bite")
    c.watch(TurnStart, dawn, until=until, on=c.me, label=f"{c.ref} bite dawn")


def burns_at_end(
    c: Cast,
    zone: int,
    amount: str | int,
    dtype: DamageType = DamageType.UNTYPED,
    *,
    ok: Callable[[int], bool] | None = None,
    until: When = When.ENCOUNTER,
) -> None:
    """"Any creature that **ends** its turn in the zone takes N."

    A different sentence from the one `c.burns` keeps -- that one is
    entering and starting -- and it is printed at least as often.
    """

    def dusk(ev: TurnEnd) -> None:
        who = ev.actor
        if ev.ghost or who not in c.world.zones.occupants(zone):
            return
        if ok is not None and not ok(who):
            return
        bit = c.roll(amount) if isinstance(amount, str) else amount
        c.world.damage(c.me, who, bit, dtype, detail=f"{c.ref} zone")

    c.watch(TurnEnd, dusk, until=until, on=c.me, label=f"{c.ref} bite dusk")


# -- windows measured on somebody else's turn -------------------------------


def at_end_of_its_next_turn(c: Cast, who: int, fn: Callable[[], None]) -> Effect:
    """Do this at the end of that creature's **next** turn, then stop.

    The hold is ended by hand on the first turn that ends rather than left
    to a duration: `When.EOTNT` expires on the same event, and which of the
    two goes first is not something a row should have to know.
    """
    held: list[Effect] = []

    def ending(ev: TurnEnd) -> None:
        if ev.actor != who or ev.ghost or not held:
            return
        fn()
        c.world.effects.end(held[0], "its next turn ended")

    held.append(
        c.watch(TurnEnd, ending, until=When.ENCOUNTER, on=who, label=f"{c.ref} window")
    )
    return held[0]


def during_its_next_turn(
    c: Cast, who: int, event: type[Event], fn: Callable[[Any], None]
) -> Effect:
    """Watch something for the length of that creature's next turn.

    "On its next turn the target takes damage when it attacks" is a window
    that opens now and shuts when the turn does, which no single duration
    names.
    """
    held = c.watch(event, fn, until=When.ENCOUNTER, on=who, label=f"{c.ref} window")

    def shut(ev: TurnEnd) -> None:
        if ev.actor != who or ev.ghost:
            return
        if not held.ended:
            c.world.effects.end(held, "its turn ended")

    closing = c.watch(TurnEnd, shut, until=When.ENCOUNTER, on=who, label=f"{c.ref} shut")
    held.on_end.append(
        lambda: c.world.effects.end(closing, "window closed") if not closing.ended else None
    )
    return held


@power(
    "p5032",
    level=0,
    cls="druid",
    usage=AT_WILL,
    action=MINOR,
    reach=PERSONAL,
    target=SELF,
    keywords=[Keyword.PRIMAL, Keyword.POLYMORPH],
    once_per_round=True,
)
def p5032(c: Cast) -> None:
    """The door itself: one row, both directions, which is what the printed
    "or vice versa" makes it.

    The shape is a bare `take_beast_form` with no conditions and no modes --
    the printed line says the form "normally doesn't change your game
    statistics", so the nine rows that name a shape are where the numbers
    come from. The equipment clauses are inventory bookkeeping and have no
    combat consequence, so nothing here reads them.
    """
    shape = current_form(c)
    if shape is None:
        take_beast_form(c)
        return
    c.world.effects.end(shape, c.ref)
    c.shift(1)
