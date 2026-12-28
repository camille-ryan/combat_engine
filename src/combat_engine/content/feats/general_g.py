"""General feats, the seventh batch: races, abilities and a few gates
that are nothing at all.

There is still no race on a character, and none of it matters for the
*benefit*: the prerequisite is a column `chargen.meets` enforces at
build time, and `AUTHORING.md` says outright that a gate the engine
cannot express is not a reason to skip a feat.

What decides each row is how the thing it rides on arrives. A **ref**
-- `p1449`, `p2473`, `p2480`, `p1831`, `p5599`, `m5139a3` -- makes a
rider on it an ordinary trigger, and the `has pNNNN` half of a gate
counts: it pins the power the benefit line only names. A power that
arrives as a **name** and nowhere else carries `c.on_racial_power()`.

Three smaller families come out of this batch.

*"While you are under the effect of your <racial power>"* was five rows
marked `c.effects_on()`, and the marker was wrong. An effect's **label
is the ref of the row that laid it** -- `durations.keywords_of` says so
and `c.bonus`, `c.condition` and `c.effect` all stamp it -- so
`c.suffering(ref, include_self=True)` has always answered the question.
All five are written, and so is the half of `f719` that was dropped for
the same reason.

*"You gain a benefit with any of the following exploits you possess"*
is nine rows whose page prints the preamble and the Associated Powers
list and **no clause per power**. There is a resolved list of refs and
nothing to hang on it, which is `feat.associated_powers` -- the same
marker `f974` carries for the same reason.

And `c.bonus("initiative", ...)` is not a thing: `c.initiative`'s own
docstring says the component is read before the d20 and a modifier is
never consulted. The two rows here that print an initiative bonus
call `c.initiative` instead.
"""

from __future__ import annotations

from typing import Any

from combat_engine.content.feats.exploits import _riders
from combat_engine.content.feats.styles import among
from combat_engine.engine import (
    AC,
    AT_WILL,
    DAILY,
    ENCOUNTER,
    FORT,
    NO_TARGET,
    ONE_CREATURE,
    PERSONAL,
    REF,
    SELF,
    WILL,
    Ability,
    ActionType,
    AreaBurst,
    Attack,
    AttackDeclared,
    AttackRolled,
    Bloodied,
    Cast,
    Condition,
    DamageApplied,
    DamageType,
    Defences,
    Dropped,
    Gear,
    Hit,
    Keyword,
    Melee,
    Miss,
    PowerResolved,
    Powers,
    PowerUsed,
    Rerolled,
    SavingThrow,
    SecondWind,
    Swap,
    Trigger,
    Usage,
    When,
    Window,
    about_me,
    by_me,
    power,
    rerolled_by,
)
from combat_engine.engine.dsl import get
from combat_engine.engine.query import (
    allies,
    distance_between,
    enemies,
    hidden_from,
    team,
)

#: A racial power the benefit line names in prose and no gate pins.
RACIAL = ("c.on_racial_power()",)
#: The thirteen racial powers of `r33`, one per elemental
#: manifestation. A character takes one, so "the racial power
#: associated with your manifestation" is whichever of these it uses.
R33 = (
    "p1766", "p1767", "p1769", "p1770", "p1828",
    "p10043", "p10044", "p10045", "p10046",
    "p14073", "p14074", "p14075", "p14076",
)
#: Which weapons and implements a character may pick up is settled when
#: it is built, and a `Cast` runs with the gear already in hand.
PROFICIENCY = ("chargen.proficiency()",)
#: The preamble and a list of refs, with no clause printed per ref.
ASSOCIATED = ("feat.associated_powers",)
#: **The clause a member of the list carries, which is thrown away.**
#: These cards set the list one member per line as `<name> : <clause>`,
#: and the clause *is* the feat -- the preamble says only "you gain a
#: benefit". `build._associated_refs` keeps `part.split(":")[0]` and
#: drops the rest, and it splits the list on commas where these are
#: split on newlines, so a clause's own commas are read as members.
#: What arrives is a list of refs and no rules at all.
CLAUSE = ("spec.associated_clause()",)


def _under(c: Cast, ref: str) -> bool:
    """Am I carrying a live effect my own named row laid?

    "While you are under the effect of your <power>." An effect's label
    is the ref of the row that laid it -- `durations.keywords_of` leans
    on the same fact -- so `c.suffering` answers this and nothing new
    was ever needed. `include_self=True` because the method leaves the
    caster out by default and the caster is the whole question here.
    """
    return c.me in c.suffering(ref, by=c.me, include_self=True)


def _in_my_zone(c: Cast, ref: str) -> bool:
    """Am I standing in a zone my own named row laid?

    `c.my_zones` gives ids and `c.in_my_aura` only answers for auras, so
    the squares are read off the zone. `Cast.zone` labels one with the
    ref that laid it when the row passes no `label=`, which is how
    `p2473` is found.
    """
    return any(
        zone.owner == c.me and zone.label == ref and c.here in zone.squares
        for _zid, zone in c.world.zones.all()
    )


def _used(ref: str):  # noqa: ANN202
    """A trigger predicate: I used that row."""

    def when(world, me: int, ev: Any) -> bool:  # noqa: ANN001
        return ev.actor == me and ev.power == ref

    return when


def _hit_with(ref: str):  # noqa: ANN202
    """A trigger predicate: I hit with that row."""

    def when(world, me: int, ev: Any) -> bool:  # noqa: ANN001
        return ev.attacker == me and ev.power == ref

    return when


def _has(ctx: dict[str, Any], *wanted: Keyword) -> bool:
    """Does the row being rolled carry any of these keywords?

    Both the attack and the damage context carry `power` as a ref, which
    is the only thing either carries about what is being used.
    """
    p = get(ctx.get("power", ""))
    return p is not None and any(k in p.keywords for k in wanted)


def _undead(c: Cast, who: int | None) -> bool:
    return who is not None and c.is_kind("undead", on=who)


def _holding_somebody(world, eid: int) -> bool:  # noqa: ANN001
    """"Target: one creature you have grabbed." A `requires=` is handed
    `(world, eid)` and no `Cast`, so the relation is read directly."""
    from combat_engine.engine import Relation

    return bool(world.relations.targets(Relation.GRABBED_BY, eid))


# -- resistances, which `c.resist` adds to rather than replaces -------------


def _arcane_row(ctx: dict[str, Any]) -> bool:
    """An arcane power, read off the row the context names."""
    p = get(ctx.get("power", ""))
    return p is not None and Keyword.ARCANE in p.keywords


@power("f615", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f615(c: Cast) -> None:
    """"Increase the resist value by 5" is the bare +5: `c.resist` adds to
    whatever is already standing on the creature rather than setting it.
    `c.element` is where a build's elemental choice is recorded, and with
    no choice there is nothing to increase -- which is the printed "(if
    any)" rather than a gap."""
    dt = c.element(on=c.me)
    if dt is not None:
        c.resist(5, dt, on=c.me)


@power("f632", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f632(c: Cast) -> None:
    """Three flat resistances "regardless of your manifestation", so
    unlike f615 nothing is read first."""
    for dt in (DamageType.COLD, DamageType.FIRE, DamageType.THUNDER):
        c.resist(5, dt, on=c.me)


@power("f920", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f920(c: Cast) -> None:
    """"If you have resistance to fire" is asked of `Defences.resist`,
    which is the flat table `c.resist` writes into.

    The save penalty is laid on each enemy rather than on me, because
    `durations` reads the *saving* creature's own modifiers -- and the
    context it builds carries the effect, so "ongoing fire damage from
    one of your powers" is three keys rather than a guess at a label.
    """
    me = c.me
    held = c.world.get(me, Defences)
    if held is not None and held.resist.get(DamageType.FIRE, 0) > 0:
        c.resist(2, DamageType.FIRE, on=me)

    def mine_and_burning(ctx: dict[str, Any]) -> bool:
        eff = ctx.get("effect")
        return (
            ctx.get("dtype") is DamageType.FIRE
            and eff is not None
            and getattr(eff, "source", None) == me
        )

    for foe in enemies(c.world, me):
        c.penalty("save", 1, on=foe, until=When.ENCOUNTER, when=mine_and_burning)


@power("f924", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f924(c: Cast) -> None:
    """Both halves now. The immunity was dropped while the context could not
    name the row laying the condition; `immune_to` takes a `power` and #309
    threads it from `durations.Effects.apply`, so the narrowing is askable.

    **The gate reads the keyword off the row, not off the context.** The ref is
    what travels -- the same arrangement `no_provoke` uses for `ctx["why"]` --
    so the keyword list stays on the row where it lives. A monster ability
    answers it as readily as a spell does: a stat block's ability is an
    ordinary declared row with its own keywords, which is what the printed
    "cold power" means.

    Empty `power` is the condition that came from no row -- a failed save, a
    trap, a zone's own clause -- and the gate is correctly False there rather
    than immune to everything.
    """
    held = c.world.get(c.me, Defences)
    if held is not None and held.resist.get(DamageType.COLD, 0) > 0:
        c.resist(3, DamageType.COLD, on=c.me)

    def chilled(ctx: dict[str, Any]) -> bool:
        row = get(ctx.get("power") or "")
        return row is not None and Keyword.COLD in row.keywords

    c.immune(Condition.SLOWED, Condition.IMMOBILIZED, on=c.me,
             until=When.ENCOUNTER, when=chilled)


@power("f1073", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1073(c: Cast) -> None:
    """The language is not a fight; the resistance is."""
    c.resist(2, DamageType.NECROTIC, on=c.me)


# -- standing bonuses -------------------------------------------------------


@power("f622", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f622(c: Cast) -> None:
    c.bonus(FORT, 1, on=c.me, until=When.ENCOUNTER, kind="feat")
    c.bonus(WILL, 1, on=c.me, until=When.ENCOUNTER, kind="feat")


@power("f625", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f625(c: Cast) -> None:
    """"Doesn't stack if more than one character with this feat is
    adjacent" is what `kind=` is for: two bonuses of a type do not add
    and the larger wins, so naming the kind after the row makes the
    printed restriction the ordinary stacking rule.

    Adjacency and the ally's state are asked per roll, not at arming:
    an ally goes down in the middle of a round and people move.
    """
    me = c.me
    for friend in allies(c.world, me):

        def needs(ctx: dict[str, Any], who: int = friend) -> bool:
            return c.adjacent(to=who) and (
                c.bloodied(on=who)
                or c.is_(Condition.UNCONSCIOUS, on=who)
                or c.is_(Condition.HELPLESS, on=who)
            )

        for what in (AC, FORT, REF, WILL, "save"):
            c.bonus(
                what, 2, on=friend, until=When.ENCOUNTER, kind=c.ref, when=needs
            )


@power("f626", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f626(c: Cast) -> None:
    """Asked per throw: a character that spends its point mid-fight is
    meant to gain this for the rest of the fight."""
    me = c.me
    c.bonus(
        "save", 2, on=me, until=When.ENCOUNTER,
        when=lambda ctx: c.action_points(of=me) == 0,
    )


@power("f927", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f927(c: Cast) -> None:
    """The Endurance half is not a fight. The save half reads the
    keywords of the row that laid the hold, and falls back on the burn's
    own type for an ongoing poison laid by a row that prints none."""
    c.bonus(
        "save", 4, on=c.me, until=When.ENCOUNTER, kind="feat",
        when=lambda ctx: Keyword.POISON in ctx.get("keywords", ())
        or ctx.get("dtype") is DamageType.POISON,
    )


@power("f934", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f934(c: Cast) -> None:
    """`c.is_kind` reads the creature's printed type words, which is what
    "the spider keyword" means on a monster."""
    me = c.me
    c.bonus(
        "damage", 2, on=me, until=When.ENCOUNTER,
        when=lambda ctx: (t := ctx.get("target")) is not None
        and c.is_kind("spider", on=t),
    )


@power("f1004", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, proficiency=("w3612",))
def f1004(c: Cast) -> None:
    """Both halves, as `f64` and `f69` now write the same sentence. One
    military two-handed weapon stands for the whole printed line, which
    is what the chassis does with a proficiency line of its own."""
    me = c.me

    def two_handed(ctx: dict[str, Any]) -> bool:
        gear = c.world.get(me, Gear)
        return (
            gear is not None
            and any(w.two_handed for w in gear.melee)
            and _has(ctx, Keyword.WEAPON)
        )

    c.bonus("damage", 2, on=me, until=When.ENCOUNTER, kind="feat", when=two_handed)


@power("f1076", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1076(c: Cast) -> None:
    """The Streetwise half is not a fight. `opportunity` is in the attack
    context precisely so "against opportunity attacks" is sayable, and
    `c.moving_as` holds what a creature is doing past the end of the
    move -- which is when the opening is taken."""
    me = c.me

    def running(ctx: dict[str, Any]) -> bool:
        return bool(ctx.get("opportunity", False)) and c.moving_as("run", on=me)

    c.bonus(AC, 2, on=me, until=When.ENCOUNTER, kind="feat", when=running)
    c.bonus(REF, 2, on=me, until=When.ENCOUNTER, kind="feat", when=running)


@power("f1090", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1090(c: Cast) -> None:
    """"Radiant prayers" is both keywords at once, so the two questions
    are asked separately rather than with one `any`."""
    me = c.me
    c.bonus(
        "attack", 1, on=me, until=When.ENCOUNTER,
        when=lambda ctx: _has(ctx, Keyword.DIVINE)
        and _has(ctx, Keyword.RADIANT)
        and _undead(c, ctx.get("target")),
    )


@power("f1092", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1092(c: Cast) -> None:
    """A damage type is a keyword as well as a type, which is why the
    gate reads the power's keywords rather than the context's `dtype`:
    the card says "a power that has the cold or necrotic keyword", not
    "damage that is cold"."""
    me = c.me
    c.bonus(
        "damage", 1, on=me, until=When.ENCOUNTER, kind="feat",
        when=lambda ctx: _has(ctx, Keyword.COLD, Keyword.NECROTIC),
    )


@power("f1104", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1104(c: Cast) -> None:
    c.bonus("speed", 1, on=c.me, until=When.ENCOUNTER, kind="feat")


@power("f1116", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1116(c: Cast) -> None:
    """"All your arcane encounter attack powers are expended" is asked
    per damage roll rather than once, because the card's own duration is
    "until you regain the use of one" -- a standing modifier laid at
    arming could never come back off."""
    me = c.me

    def dry(ctx: dict[str, Any]) -> bool:
        rolled = get(ctx.get("power", ""))
        if (
            rolled is None
            or rolled.attack is None
            or rolled.usage is not Usage.AT_WILL
            or Keyword.ARCANE not in rolled.keywords
        ):
            return False
        held = c.world.get(me, Powers)
        if held is None:
            return False
        encounters = [
            row
            for ref in held.known
            if (row := get(ref)) is not None
            and row.attack is not None
            and row.usage is Usage.ENCOUNTER
            and Keyword.ARCANE in row.keywords
        ]
        return bool(encounters) and all(
            held.used.get(row.ref, 0) >= row.uses for row in encounters
        )

    c.bonus("damage", 2, on=me, until=When.ENCOUNTER, when=dry)


@power("f1127", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1127(c: Cast) -> None:
    """"The off-hand implement's enhancement bonus" -- the smaller of the
    two, since the main hand is whichever the attack is already adding.
    Read at arming because a character does not swap hands mid-fight and
    `Gear` names no off hand to read per roll."""
    gear = c.world.get(c.me, Gear)
    magic = sorted(w.enhancement for w in (gear.held if gear else []) if w.enhancement)
    if len(magic) < 2:
        return
    c.bonus(
        "damage", magic[0], on=c.me, until=When.ENCOUNTER,
        when=lambda ctx: _has(ctx, Keyword.ARCANE),
    )








# -- initiative, which is a component rather than a modifier ----------------


@power("f1031", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1031(c: Cast) -> None:
    """`c.initiative`, not `c.bonus("initiative", ...)`: the component is
    read before the d20 and a modifier to it is never consulted.

    **The extra surge is written now.** It was marked `c.max_surges()` on
    the argument that nothing raises the pool. There is a door after all
    -- `c.ceiling`, which this and ten other sites were writing by hand
    (#1183) -- and it clamps and announces, which a field write does not.
    Latched per character, and the surge itself is handed over because a
    character arriving at the old ceiling is otherwise one short."""
    c.initiative(3, on=c.me)
    # The sentence is about the character sheet and a trait re-arms every
    # fight, so the ceiling has to move exactly once.
    if not c.once_per_board(c.me):
        return
    c.ceiling("surges", 1)
    c.regain_surge(1, on=c.me)


@power("f1074", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1074(c: Cast) -> None:
    """Rolling an Intimidate check twice is narrative; the initiative
    bonus is why this is not an `out_of_combat` row."""
    c.initiative(2, on=c.me)


# -- riders on a racial power that arrives as a ref -------------------------


@power("f616", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you use p1449",
       on=Trigger(PowerUsed, _used("p1449"), "you use that racial power"))
def f616(c: Cast) -> None:
    """Bloodied and alone. `query.allies` never includes the creature
    itself, so nothing has to be subtracted from the count."""
    me = c.me
    if not c.bloodied(on=me):
        return
    near = [
        friend
        for friend in allies(c.world, me)
        if distance_between(c.world, me, friend) <= 5
    ]
    if not near and c.may("spend a healing surge", who=me):
        c.surge(on=me)


@power("f628", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f628(c: Cast) -> None:
    """"Before you first become bloodied, and not again even if healed"
    is a fact about the whole fight, so this is a trait with two
    watchers rather than a triggered row: a row declared `on=` could ask
    whether the caster is bloodied *now* and would pay out again after a
    heal, which is the one case the card spells out."""
    me = c.me
    bled = [c.bloodied(on=me)]

    def remember(ev: Any) -> None:
        if ev.actor == me:
            bled[0] = True

    def spent(ev: Any) -> None:
        if ev.actor == me and ev.power == "p1449" and not bled[0]:
            for defence in (AC, FORT, REF, WILL):
                c.bonus(defence, 1, on=me, until=When.EONT)

    c.watch(Bloodied, remember, on=me, until=When.ENCOUNTER)
    c.watch(PowerUsed, spent, on=me, until=When.ENCOUNTER)


@power("f937", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you use p2473",
       on=Trigger(PowerUsed, _used("p2473"), "you use that racial power"))
def f937(c: Cast) -> None:
    """The benefit line names the power in prose, but the gate pins it as
    `has p2473` -- the same row, so this is an ordinary trigger rather
    than one of the `c.on_racial_power()` family."""
    c.shift(2)


@power("f1060", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you hit with p2480",
       on=Trigger(Hit, _hit_with("p2480"), "you hit with that racial power"))
def f1060(c: Cast) -> None:
    """Declared on the hit, not the use: "whenever you hit a target"."""
    c.push(1, on=c.trigger.target)


@power("f1122", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you hit with p1831",
       on=Trigger(Hit, _hit_with("p1831"), "you hit with that racial power"))
def f1122(c: Cast) -> None:
    """Twice the enhancement of the magic implement in hand. Whether it
    is one *your arcane class* may use needs nothing here: `chargen`
    deals a character only what it may carry, so anything in hand
    already answers the clause."""
    magic = [w.enhancement for w in c.held(what="magic") if w.enhancement]
    if magic:
        c.flat(2 * max(magic), on=c.trigger.target)


@power("f1059", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1059(c: Cast) -> None:
    """The critical rider and the wider burst.

    **The burst is written.** The marker said naming one row's range line
    was the gap, and it is already named: `dsl.area_of` hands `_stretched`
    a context carrying the ref being measured, so a gated
    `c.bonus("blast_size", ...)` widens exactly one power and leaves every
    other close attack alone -- which is what `c.widen_areas` could not
    do. p5599 is a close burst, one of the three kinds `_stretched` reads
    `blast_size` for. No type word printed, so untyped."""
    me = c.me
    c.bonus(
        "blast_size", 1, on=me, until=When.ENCOUNTER,
        when=lambda ctx: ctx.get("power") == "p5599",
    )

    def on_crit(ev: Any) -> None:
        if ev.attacker == me and ev.critical and ev.power == "p5599":
            c.ongoing(5, on=ev.target)

    c.watch(Hit, on_crit, on=me, until=When.ENCOUNTER)


@power("f1025", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       implemented_in=("p6189",))
def f1025(c: Cast) -> None:
    """"When you use your p6189 racial power, the enemy you hit also
    takes a -1 penalty to all defenses until the end of your next turn."

    **The clause is in `p6189`'s body now, and the declared trigger it
    used to carry could never fire.** It read
    `Trigger(Hit, _hit_with("p6189"))`, which waits for a `Hit` carrying
    that ref -- and `p6189` has no attack line, so it never calls
    `resolve.attack` and no `Hit` ever carries it. The old docstring
    argued the opposite, that *"only the ones it lands on take the
    penalty"* so the hit was the right event; the reasoning is sound
    about the card and wrong about which row emits the event. The
    triggering attack's own `Hit` is what landed, and `p6189`'s body
    reads it as `c.trigger`.

    `#550`'s convention, and `f1114` was already written that way in the
    same function -- so this is the shape the file was asking for.
    `#1409`.
    """


@power("f719", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you use p377",
       on=Trigger(PowerUsed, _used("p377"), "you use that racial power"))
def f719(c: Cast) -> None:
    """Attacking clears `HIDDEN_FROM` at the foot of `resolve.attack`, and
    the note there says a row that keeps its concealment hides again --
    so the concealment is remembered in the interrupt window and put back
    in the reaction window, which brackets the clear.

    Narrowed to p377's own hold: `clear_source` wipes the relation and
    leaves the `Effect` standing, so the label still names the row that
    laid it and this no longer preserves concealment from any source.
    Put back on p377's clock rather than `c.hide`'s default, which would
    outlive the power it is protecting.
    """
    me = c.me
    kept: list[int] = []

    def remember(ev: Any) -> None:
        kept.clear()
        if (
            ev.attacker == me
            and _has({"power": ev.power}, Keyword.ARCANE)
            and _under(c, "p377")
        ):
            kept.extend(hidden_from(c.world, me))

    def restore(ev: Any) -> None:
        if ev.attacker != me:
            return
        for watcher in kept:
            c.hide(from_=watcher, until=When.EONT)
        kept.clear()

    c.watch(AttackDeclared, remember, on=me, until=When.ENCOUNTER,
            window=Window.BEFORE)
    c.watch(AttackDeclared, restore, on=me, until=When.ENCOUNTER)


#: "An arcane attack power" -- read off the row in the registry, the way
#: `by_keyword` reads it, because `Miss` carries only the ref.
def _missed_with_arcane(world: object, me: int, ev: object) -> bool:
    from combat_engine.engine import get as _get

    row = _get(getattr(ev, "power", ""))
    return (
        getattr(ev, "attacker", None) == me
        and row is not None
        and Keyword.ARCANE in row.keywords
    )


@power("f714", level=1, cls="", usage=AT_WILL, action=ActionType.FREE,
       reach=PERSONAL, target=SELF, keywords=[Keyword.TELEPORTATION])
def f714(c: Cast) -> None:
    """Spends `p1449` to teleport an ally instead of yourself.
    `c.expend_row` is the price and the Requirement at once: the use
    goes, p1449's own teleport never happens, and the row does nothing
    when there is no use left.

    Judgement: the card picks the ally "within the area of effect
    targeted by the arcane power", and the row is used *before* that
    power, so the area does not exist yet to be asked about. An ally
    you can reach is the nearest honest reading -- `side="ally"`, which
    leaves the caster out, because the whole point is teleporting
    somebody else."""
    if not c.expend_row("p1449"):
        return
    mates = [a for a in c.within(10, side="ally") if c.can_see(a)]
    if not mates:
        return
    chosen = c.choose(mates, "which ally to teleport") or mates[0]
    c.teleport(3, who=chosen)


@power("f717", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you miss with an arcane attack power",
       on=Trigger(Miss, _missed_with_arcane,
                  "you miss with an arcane attack power"))
def f717(c: Cast) -> None:
    """`c.use_power` is both halves: p1628 is used here and now, and it
    is *aimed* at the creature this row missed rather than at whoever
    hit you, which is what `on=` is for. The card's "treat that target
    as the enemy that hit you" is exactly that redirection.

    `AT_WILL`, because a triggered `action=NONE` row spends a use every
    firing and the card prints no limit -- p1628's own encounter use
    is the limit, and using it spends it."""
    victim = getattr(c.trigger, "target", None)
    if victim is not None:
        c.use_power("p1628", on=victim)


@power("f1114", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, implemented_in=("p6189",))
def f1114(c: Cast) -> None:
    """Spreads `p6189`'s extra damage over every target of an area power.

    **Written in `p6189`, which is #550's convention** -- the card names
    one power, so the clause lives in that power's body gated on
    `c.feat`, and this row is the pointer.

    **`c.rider_targets()` was the wrong gap, and so was the premise under
    it.** The old note read `p6189` as laying a
    `c.bonus("damage", once=True)` whose pay-out had to be re-aimed. It
    lays no modifier at all: it deals the extra damage outright, inside
    the `Hit` it answers, so "all targets you hit with the power" is a
    second deal per target and not a rewrite of somebody's `Mod`. #619."""


@power("f997", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you are bloodied",
       on=Trigger(Bloodied, about_me, "you become bloodied"))
def f997(c: Cast) -> None:
    """`Bloodied` is announced on the crossing and only then, which is
    the printed "the first time"."""
    c.bonus("attack", 2, on=c.me, until=When.EONT)


@power("f936", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you reduce an enemy to 0 hit points",
       on=Trigger(Dropped, by_me, "you drop a creature"))
def f936(c: Cast) -> None:
    """`Dropped.source` is who struck the blow, which is what `by_me`
    reads here. `query.enemies` filters out the dead, so the side is
    compared with `team` directly -- the creature this is about is on
    the floor by the time the row runs."""
    me = c.me
    who = c.trigger.actor
    if team(c.world, who) != team(c.world, me):
        c.bonus("attack", 1, on=me, until=When.EONT, kind="feat")


@power("f1017", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you drop to 0 hit points or fewer",
       on=Trigger(Dropped, about_me, "you go down"))
def f1017(c: Cast) -> None:
    """`about_me` reads `ev.actor`, which on `Dropped` is the creature
    that went down -- the right field here, where `by_me` would read the
    killer."""
    c.bonus("attack", 2, on=c.me, until=When.ENCOUNTER)
    c.bonus("damage", 2, on=c.me, until=When.ENCOUNTER)


@power("f1014", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you make a saving throw",
       on=Trigger(SavingThrow, about_me, "you make a saving throw"))
def f1014(c: Cast) -> None:
    """"The first time each encounter" is `usage=ENCOUNTER`: a declared
    trigger goes through `dsl.usable` and `dsl.use` like any other row,
    so the one use is the once. `SavingThrow` is announced before it is
    acted on, which is what makes `c.reroll_save` mean anything."""
    c.reroll_save(keep="best")


@power("f1015", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you make an attack roll",
       on=Trigger(AttackRolled, by_me, "you make an attack roll"))
def f1015(c: Cast) -> None:
    """Same shape as f1014 from the attack side. "Use either result" is
    `keep="best"`; the other printed form is "use the new result even if
    it is worse", which is not this one."""
    c.reroll_attack(keep="best")


@power("f923", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, )
def f923(c: Cast) -> None:
    """The extra die plays, as a rolled modifier narrowed to one ref --
    `c.bonus(dice=)` re-rolls it each time the modifier is read, which is
    once per damage roll. Reliable is the dropped half: nothing adds a
    keyword to a row."""
    c.bonus(
        "damage", 0, dice="1d6", on=c.me, until=When.ENCOUNTER,
        when=among("p1766"),
    )
    # Reliable, recorded against the creature -- see `f921`.
    c.counts_as_keyword("p1766", Keyword.RELIABLE)
# -- the undead-hunting feats, where a clause per power is printed ---------
#
# **All seven clauses this section registered are written into the rows
# they name** (#550, and `p4542` is the worked pair): p1567, p841, p835
# twice -- two feats name it -- p1758, p620 and p87. f1097's other two are
# a third thing again: laid at arming, never registered in a window at all.
#
# `_p87` was the last and was here because its clause is about the whole
# use rather than a single blow. That is still true and was never a reason
# it could not move -- p87's body arms a `PowerResolved` watcher for the
# four clauses in that position and this is the fifth.


def _f1097_necrotic(using: Cast) -> None:
    """Resist necrotic in place of p889's whole ally benefit.

    The Charisma modifier of the character **using the prayer**, which is
    the one the card means -- the same reading f2081's helper gives for its
    own ladder. Until the end of the user's next turn, which is the duration
    every other rider on this family lays.
    """
    ally = using.target
    if ally is None:
        return
    using.resist(using.cha_mod, DamageType.NECROTIC, on=ally,
                 until=When.EONT)


@power("f1097", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1097(c: Cast) -> None:
    """The two riders that are not about landing a blow.

    **Declared here rather than through `_riders`, because its one
    single-blow clause has moved.** The p1567 rider is written into
    `p1567` now -- #550's convention, gated on `c.feat("f1097")` and
    wrapped in `c.credit("f1097")` -- so this row has no window table
    left and `_riders` with an empty one generates the docstring *"no
    clause of this card is writable yet; see the marker"*, which would be
    false twice over: both remaining clauses are written, and there is no
    marker.

    **No `implemented_in=("p1567",)`.** The migration is power by power,
    so a feat is inline in some of its rows and a rider in others while it
    runs -- and an `implemented_in=` row is bucketed ELSEWHERE by
    `audit.py` and never fired, which would take the two clauses below
    out of the audit for the sake of a pointer. `p2099`'s docstring
    settles the same question the same way: a feat that is not fully
    migrated takes no pointer.

    **The two below stay here, and not because nobody got to them.**
    Neither is a clause in one of `_riders`' six windows: both are laid at
    **arming**, which is a moment a power's body does not have. A `c.feat`
    branch inside `p889` could not carry the second one at all -- the
    substitution has to be standing *before* that row is offered, which is
    what `c.pre_empt` is, and `p889` is already written to ask
    `c.instead_of`. `content/CLAUDE.md`'s argument for #550 was that the
    rider shape "only reached a power written to ask, and almost none
    were"; p889 is one of the few that is.

    **`c.opt_in()` came off this card and the note that removed it dropped
    a clause.** It said f1097 has two riders, an addition and an exemption,
    and that "neither forgoes anything, so there is nothing to substitute".
    The card prints **three**, and the third is an explicit *instead*:
    "grant one ally resist necrotic [...] **instead of** granting temporary
    hit points or the ability to make a saving throw". So there was an opt-in
    in it; what was wrong was the verb, and `c.pre_empt` is the one. #750.

    * **p463** -- "your attack ignores the insubstantial trait" against an
      undead enemy. `c.ignore_resistance(insubstantial=True)` has existed
      all along; the gate is what makes it this card rather than a blanket
      exemption, and it reads the row and the victim's type words off the
      damage context.
    * **p889** -- one `c.pre_empt` against the whole benefit, because the
      card replaces both of its branches and p889 reads one clause word for
      the pair.

    Laid at arming rather than per use: a substitution has to be standing
    before the row is offered, which is `c.pre_empt`'s own reasoning, and
    an exemption gated on the power costs nothing when that power is not
    the one rolling.
    """
    c.ignore_resistance(
        insubstantial=True, until=When.ENCOUNTER,
        when=lambda ctx: ctx.get("power") == "p463"
        and _undead(c, ctx.get("target")),
    )
    c.pre_empt("p889", "ally_benefit", _f1097_necrotic)


@power("f1100", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       implemented_in=("p841", "p835"))
def f1100(c: Cast) -> None:
    """Both riders are written where they are read, so this is a pointer.

    #550's convention: a feat naming one power has its clause in that
    power, gated on `c.feat("f1100")` and wrapped in `c.credit("f1100")`,
    rather than registered through `_riders` from here. Both of this
    card's clauses are single-blow ones in the `Hit` window, so both
    moved -- `p841`'s push and `p835`'s bonus to Will -- and this is the
    first of the three feats in this section to be **fully** migrated.
    That is why it takes `implemented_in=` where `f1097` and `f1102` do
    not: a row carrying the pointer is bucketed ELSEWHERE by `audit.py`
    and never fired, which would hide a clause that is still a rider.

    The feat is **unbracketed** (`feat.category` is empty in `game.db`),
    so each host is a plain `if` and not a `c.declare` chain.

    The Stealth bonus is the row's own printed line and is a check, so
    nothing here is owed a body -- `f1817` and `f765` are declared the
    same way, and the row stays drawable so `c.feat` can answer True
    inside the two powers.
    """


# **Every clause of this card is written into the row it names** (#550):
# p835's swarm damage, p1758's natural-15 rider, p620's ally shift, and
# now p87's.
#
# p87's was the last and read as the hard one: "if you hit with both
# attacks" is a question about the whole use, which is the `resolved`
# window and nothing earlier, and that row's body runs once per *target*
# -- so with two targets neither run can see both swings. **The premise
# that there was no moment in the body to move it to was wrong.** That row
# already carries `_p87_both_swings`, a `PowerResolved` watcher armed on
# the first target for the four clauses in exactly this position, and this
# is the fifth. A body may open the window it needs; it is not limited to
# the moments it already passes through.
_riders("f1102", {}, implemented_in=("p1758", "p835", "p87", "p620"))


# -- the feats that grant a card -------------------------------------------


@power("f1103", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1103(c: Cast) -> None:
    """The Perception and Insight bonuses are checks, so the card's
    Special line is the only other half with a fight in it.

    **It is written, and it needed no new reader.** "Counts as a creature
    of that type for the purpose of effects that relate to it" is the
    printed shape `c.set_origin` exists for: it holds the word as a
    labelled effect, `query.kinds_of` reads it alongside a stat block's
    own `kind` and `origin` columns, and that is the one set `c.is_kind`
    and `Target.kinds` both answer from. So a target line restricting its
    pool to that type now reaches this character, which is what the
    sentence is for. The old marker wanted a `counts_as=` on the reader;
    the write goes on the creature instead.

    The word is a mechanical type and not a name -- it is the `kind`
    column of two stat blocks in the database."""
    c.set_origin("vampire", on=c.me, until=When.ENCOUNTER)
    c.grant_row("f1103b", on=c.me, until=When.ENCOUNTER)


@power("f1103b", level=1, cls="", usage=ENCOUNTER, action=ActionType.STANDARD,
       reach=Melee(1), target=ONE_CREATURE, keywords=[Keyword.HEALING],
       attack=Attack((Ability.STR, Ability.CON, Ability.DEX), vs=FORT, plus=2),
       requires=_holding_somebody,
       requires_text="you must have a creature grabbed",
       )
def f1103b(c: Cast) -> None:
    """"One living creature you have grabbed" is a Requirement rather
    than a guard in the body: `Target.holding` filters on what the
    *target* is carrying, not on who is holding it, and a body that
    returns early looks exactly like a row that does nothing.

    The printed three-way choice of attacking ability is now the header's
    own -- `Attack` takes a tuple and `ability_for` resolves it to
    whichever of the three this character is best at. The card settles the
    choice once at feat selection and never re-asks, so best-of is the
    same answer a player would write down, and it is the only one that can
    be given without a record of the pick.
    """
    if c.strike().hit:
        c.damage("1d4", c.con_mod)
        if c.may("spend a healing surge", who=c.me):
            c.surge(on=c.me)


@power("f1105", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, swap=Swap(10, utility=True))
def f1105(c: Cast) -> None:
    """Which utility the card is swapped for is a build choice; on the
    board the benefit is that the character has the row."""
    c.grant_row("f1105b", on=c.me, until=When.ENCOUNTER)


@power("f1105b", level=1, cls="", usage=DAILY, action=ActionType.STANDARD,
       reach=PERSONAL, target=SELF, keywords=[Keyword.POLYMORPH])
def f1105b(c: Cast) -> None:
    """Three holds at `When.SUSTAIN`, with the flight carrying the minor
    action that keeps them: only `c.hover` takes a `sustain=`, and the
    printed line sustains the whole shape at once.

    **`c.hover`'s first argument is a HEIGHT, not a fly speed.** Its body is
    `if squares_: self.rise(squares_)` and then `mv.using = "hover"`, so
    `c.hover(8)` lifted this creature 8 squares and granted it nothing to
    fly at. The printed speed needs `c.mode("fly", 8)`, which is the verb
    for "grant a way of moving ... for a while", and the hover state needs
    `c.hover()` with no height at all -- no card here prints an ascent.

    Found by following a Bin B agent's fix of `m1062a4`, which had the same
    fault; three other rows shared it.
    """
    c.insubstantial(on=c.me, until=When.SUSTAIN)
    c.cannot_attack(on=c.me, until=When.SUSTAIN)
    c.mode("fly", 8, on=c.me, until=When.SUSTAIN)
    c.hover(on=c.me, until=When.SUSTAIN, sustain=ActionType.MINOR)


@power("f1111", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1111(c: Cast) -> None:
    c.grant_row("f1111b", on=c.me, until=When.ENCOUNTER)


@power("f1111b", level=1, cls="", usage=ENCOUNTER, action=ActionType.FREE,
       reach=PERSONAL, target=SELF,
       keywords=[Keyword.DIVINE, Keyword.WEAPON],
       trigger="you make an opportunity attack")
def f1111b(c: Cast) -> None:
    """Swaps what an opportunity attack *is* for one of the character's
    own at-wills. The set is not an associated-powers list but a
    question asked of the character: `c.borrowed_rows` already filters
    to at-will melee attack rows, and the card narrows that to level 1
    and to a single target.

    `c.as_basic` takes no count, but the swap does not need one: the
    Trigger names one opportunity attack, so the offer is withdrawn the
    moment a swing is declared in that window. `AttackDeclared`'s AFTER
    window is where that is done -- ending it any earlier would remove
    the option before the swing that asked for it. The damage rider is
    `once=True` for the same one swing."""
    me = c.me
    picked = [
        r for r in c.borrowed_rows(me)
        if (p := get(r)) is not None and p.level <= 1 and p.target.count == 1
    ]
    if not picked:
        return
    swap = c.as_basic(*picked, window="opportunity")
    chosen = frozenset(picked)
    c.bonus(
        "damage", c.str_mod, on=me, until=When.ENCOUNTER, once=True,
        when=lambda ctx: (
            bool(ctx.get("opportunity")) and ctx.get("power") in chosen
        ),
    )

    done = [False]

    def spent(ev: Any) -> None:
        # Not `once=` on the watch: that spends on the first attack of
        # any kind, and an ordinary swing would retire the offer before
        # the opportunity one it exists for.
        if not done[0] and ev.attacker == me and getattr(ev, "opportunity", False):
            done[0] = True
            c.end_effect(swap, why=f"{c.ref}: the one opportunity attack")

    c.watch(AttackDeclared, spent, on=me, until=When.ENCOUNTER)


# -- not a fight ------------------------------------------------------------


@power("f634", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f634(c: Cast) -> None:
    """A floor under two named skill checks. `c.treat_roll_as` sets a
    roll's parity and nothing sets a floor, but neither skill is rolled
    in a fight, so this is narrative rather than a gap."""


@power("f926", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f926(c: Cast) -> None:
    """A cantrip that makes a noise, and a Bluff bonus for using it.
    The four wizard cantrips are written the same way."""


@power("f929", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f929(c: Cast) -> None:
    """Tracking, disguises and a skill challenge."""


@power("f1003", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f1003(c: Cast) -> None:
    """Two cantrips, both of which are already `out_of_combat` rows
    where they are written."""


@power("f1006", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True)
def f1006(c: Cast) -> None:
    """A Stealth bonus for the party, which is a check."""


@power("f1071", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       todo=("cast.TERRAIN_WORDS(ship)",))
def f1071(c: Cast) -> None:
    """A language and two skill bonuses, **every one of them aboard a ship**.

    *"You gain a +2 bonus to Acrobatics and Athletics checks made while
    aboard a ship. With a successful Athletics check, you can climb at your
    normal speed (rather than half speed) while aboard a ship."*

    **`todo=` rather than `out_of_combat=True`, and the marker is the
    change.** The old reading was right that nothing here can fire and
    wrong about why it may be declared inert: `#1300` made climbing a real
    check, so `lint.py` correctly reds a row that names one and claims to
    be complete. What actually holds this row is the **ship** --
    `c.terrain` has a closed vocabulary and no word for a deck, which is
    deliberate (`#544`: five keys were silently mis-spent because nothing
    checked them).

    So this is the one of the five `lint.py` found that is **not** writable
    by having a climb check. The other four were waiting on the roll; this
    one waits on somewhere to stand. Its climb clause is also not a bonus
    but a **budget**: climbing at full speed rather than half, which is
    `movement.climbs`' `mv.speed // 2` and would want a waiver there."""


# -- the Associated Powers family, whose clauses are thrown away ------------


def _associated(ref: str, *, listed: bool = True) -> None:
    """The preamble, a list of refs, and the rules discarded in transit.

    **Re-aimed twice, and the second time was to say the ETL is fine.**
    The first reading was that these cards print no benefit against any
    member of the list. They do: each member is set on its own line as
    `<name> : <clause>`, and the clause is the entire feat -- the preamble
    says only "you gain a benefit with any of the following".

    The second reading was that `_associated_refs` threw that clause away.
    **It does not, and has not for some time.** The spec carries
    `p4368 : Before and after the attack with this exploit, your beast
    companion can shift 1 square.` -- ref resolved, clause intact. Checked
    against the source: of 737 linked Associated-Powers members, 478 have a
    heroic row and **all 478 resolve correctly**.

    So `spec.associated_clause()` names an ETL gap that is not there. What
    is actually missing is that nobody has written these rows, and the
    pattern for writing them is already in the tree: `f1305` arms one
    watcher per window and picks the clause by which power fired.

    `listed=False` for the three that lose the whole block as well: an
    errata paragraph sits above the list and `etl/feat._benefit` breaks
    at an errata heading, taking the rest of that paragraph with it.
    """

    @power(ref, level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
           reach=PERSONAL, target=SELF,
           todo=CLAUSE if listed else (*ASSOCIATED, *CLAUSE))
    def feat(c: Cast) -> None: ...

    feat.__name__ = ref
    feat.__doc__ = _associated.__doc__


# **#299's ten are all written now, in `exploits.py`**, where the `_riders`
# machinery lives -- so this loop has nothing left to generate. Kept, rather
# than deleted with the list: `_associated` is still the right treatment for a
# card of this shape that nobody has reached, and the next one filed will want
# it. What it must not be used for again is a row whose clauses are writable,
# which was all ten of these.


def _two_keywords_hit(world, me: int, ev: Any) -> bool:  # noqa: ANN001
    """I hit with a power carrying **both** of the keywords `f1113` names.

    `_used_close_arcane` below is the same construction read the same
    way -- a printed phrase of the form "a close arcane attack power" is
    a shape and a keyword, not a list of rows.
    """
    row = get(getattr(ev, "power", ""))
    return (
        ev.attacker == me
        and row is not None
        and Keyword.ARCANE in row.keywords
        and Keyword.FIRE in row.keywords
    )


@power("f1113", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you hit with a power carrying both the arcane and the fire"
               " keyword",
       on=Trigger(Hit, _two_keywords_hit,
                  "I hit with an arcane power that is also fire"))
def f1113(c: Cast) -> None:
    """**The marker this replaces was wrong, and the reason is in its own
    first sentence.** It read: *"the ETL resolved the printed name in that
    sentence to the feat's own ref, which is how it reads when a feat
    names itself. So the clause is a rider on the feat's associated
    powers"*. The observation is right and the inference does not follow.
    The printed phrase is a **pair of keywords** whose words happen to
    spell this feat's own name, so the substitution made a keyword gate
    look like a self-reference.

    Settled off the source page, which carries no `Associated` section and
    links **zero** powers -- so an associated-powers reading had nothing
    behind it in the first place. 58 of the 622 arcane attack rows carry
    the second keyword too, so the gate is neither empty nor everything.
    `_used_close_arcane` below reads the identical construction this way
    already. #1483.

    **Two different keyword sets, which is the clause's whole shape.** The
    trigger wants both; the payout applies to *"the first **arcane
    attack** power you use against it"*, which is the one keyword and
    `from_attack`. Reading the trigger's pair on both halves would have
    narrowed the vulnerability to fire powers the card does not mention.

    **"The first" is a latch closed over by the gate**, not a dictionary
    anywhere: `spent` lives in this call's frame, the `when=` predicate
    reads it and the `DamageApplied` watch sets it, and both die with the
    effect at `When.EONT`. The content rules forbid `id(c.world)` as a
    key and this needs no key at all -- there is exactly one of these
    per trigger, and the pair of closures is the scope.

    `DamageApplied` rather than `Hit` for the consuming half: the
    vulnerability has to be read *into* the blow that spends it, so the
    latch may only close once the damage is off hit points. A `Hit` watch
    fires before `_scoped_vuln` is consulted and would have spent the
    clause on the attack it exists to help.
    """
    foe = getattr(c.trigger, "target", None)
    if foe is None:
        return
    me = c.me
    spent = False

    def first_arcane(ctx: dict[str, Any]) -> bool:
        if spent or ctx.get("source") != me or not ctx.get("from_attack"):
            return False
        row = get(ctx.get("power") or "")
        return row is not None and Keyword.ARCANE in row.keywords

    def consume(ev: Any) -> None:
        nonlocal spent
        if spent or ev.target != foe or ev.source != me:
            return
        row = get(getattr(ev, "detail", ""))
        if row is not None and Keyword.ARCANE in row.keywords:
            spent = True

    c.vulnerable(5, DamageType.COLD, on=foe, until=When.EONT,
                 when=first_arcane)
    c.watch(DamageApplied, consume, until=When.EONT)


# -- "while under the effect of your racial power" --------------------------


def _used_close_arcane(world, me: int, ev: Any) -> bool:  # noqa: ANN001
    """I used a close arcane attack power."""
    row = get(getattr(ev, "power", ""))
    return (
        ev.actor == me
        and row is not None
        and row.attack is not None
        and Keyword.ARCANE in row.keywords
        and row.reach.kind in ("close_burst", "close_blast")
    )


@power("f624", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f624(c: Cast) -> None:
    """"Within the effect of your p2473 power" is its **zone**, not a hold
    on the creature: that row lays one and labels it with its own ref.
    Asked per roll rather than at arming, because the caster walks in
    and out of it. No type word in front of the bonus, so untyped."""
    c.bonus(REF, 2, on=c.me, until=When.ENCOUNTER,
            when=lambda ctx: _in_my_zone(c, "p2473"))


@power("f724", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you use a close arcane attack power",
       on=Trigger(PowerUsed, _used_close_arcane,
                  "you use a close arcane attack power"))
def f724(c: Cast) -> None:
    """"Before or after using the power" -- `PowerUsed` is announced above
    the body, so this is the "before", which is the half that matters:
    it is the one that can move the burst's origin.

    `AT_WILL` because a triggered `action=NONE` row spends a use every
    firing and the card prints no limit."""
    if _under(c, "p2484"):
        c.shift(1)


@power("f1000", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1000(c: Cast) -> None:
    """The damage context carries `advantage` and `ranged` now -- both were
    absent when this row was first marked, and `AUTHORING.md` still says
    the damage side is thin. "Granting combat advantage to you" is the
    board's answer at damage time, which is right for every standing
    grant and blind to a one-shot one the roll has already spent."""
    c.bonus(
        "damage", 2, on=c.me, until=When.ENCOUNTER,
        when=lambda ctx: (
            bool(ctx.get("advantage"))
            and not ctx.get("ranged", False)
            and _has(ctx, Keyword.WEAPON)
            and _under(c, "p2484")
        ),
    )


@power("f1005", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1005(c: Cast) -> None:
    """`charge` is in the damage context and the racial power's hold is
    read off the effect's label, so both halves are gates on one
    modifier."""
    c.bonus(
        "damage", 3, on=c.me, until=When.ENCOUNTER,
        when=lambda ctx: bool(ctx.get("charge")) and _under(c, "p2483"),
    )


@power("f1136", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1136(c: Cast) -> None:
    """"One enemy adjacent to the target", which is never the target
    itself. The 11th and 21st level steps are out of scope, so 2."""
    me = c.me

    def splash(ev: Any) -> None:
        row = get(ev.power)
        if (
            ev.attacker != me
            or row is None
            or row.reach.kind != "ranged"
            or Keyword.ARCANE not in row.keywords
            or not _under(c, "p2483")
        ):
            return
        near = [
            foe for foe in enemies(c.world, me)
            if foe != ev.target and c.adjacent_to(foe, ev.target)
        ]
        foe = c.whom(near, "who else is hurt", to="harm", hp=2)
        if foe is not None:
            c.flat(2, on=foe)

    c.watch(Hit, splash, on=me, until=When.ENCOUNTER)


# -- the racial powers of r33, which are declared now -----------------------


def _used_any(*refs: str):  # noqa: ANN202
    """`PowerUsed` names its subject `actor`, which `by_me` never reads."""

    def when(world, me: int, ev: Any) -> bool:  # noqa: ANN001
        return ev.actor == me and ev.power in refs

    return when


def _arcane(ctx: dict[str, Any]) -> bool:
    """Both the attack and the damage context carry `power`."""
    row = get(ctx.get("power") or "")
    return row is not None and Keyword.ARCANE in row.keywords


@power("f925", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you use a r33 racial power",
       on=Trigger(PowerUsed, _used_any(*R33), "you use a r33 racial power"))
def f925(c: Cast) -> None:
    """The race's thirteen powers are declared, so "a r33 racial power"
    is a list of refs. "Successfully" is read as using it: `PowerUsed`
    is announced above the body, and none of the thirteen rolls an
    attack that could fail. The choice of modifier is the best of the
    three, which is the one a player takes."""
    c.temp_hp(5 + max(c.str_mod, c.con_mod, c.dex_mod), on=c.me)


@power("f1131", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=NO_TARGET,
       trigger="you use a r33 racial power",
       on=Trigger(PowerUsed, _used_any(*R33), "you use a r33 racial power"))
def f1131(c: Cast) -> None:
    """A character takes one manifestation, so "the racial power
    associated with your manifestation" is whichever of the race's
    thirteen it has. No type word in front of either bonus, so both are
    untyped. The 11th and 21st level steps are out of scope."""
    c.bonus("attack", 1, on=c.me, until=When.EONT, when=_arcane)
    c.bonus("damage", 2, on=c.me, until=When.EONT, when=_arcane)


# -- rerolls, which nothing announces ---------------------------------------


@power("f633", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you use p1450",
       on=Trigger(Rerolled, rerolled_by("p1450", roll="attack"),
                  "p1450 rolls your attack again"))
def f633(c: Cast) -> None:
    """+1d4 on the reroll `p1450` buys.

    **A die, so it cannot be a standing modifier** the way `f217`'s flat +2
    is -- `Mod.value` is an integer and this has to be rolled. So it answers
    the `Rerolled` moment and adds to the roll still in hand with
    `c.boost_roll`, which is why that verb had to land first (#495).

    `Rerolled` carries the live result as a plain attribute for exactly
    this, and `resolve` recomputes the outcome after the interrupt window,
    so a boost applied here is judged with the rest. #496.

    `AT_WILL`, because `lint.py` is right that a triggered trait declared
    per-encounter is spent on its first firing and this card prints no limit
    of its own -- the limit is `p1450`'s single encounter use.
    """
    c.boost_roll(c.roll("1d4"), kind="attack")


@power("f715", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f715(c: Cast) -> None:
    """*"You can use your `p1450` racial power to reroll the attack rolls
    of a single arcane attack power against every target you choose."*

    **Written for EVERY target now, and what unblocked the residue was
    the resolution order.** `dsl.use` rolls every attack of an area or
    several-targets line before any of its damage (Camille's ruling,
    `#1394`), so a roll that was turned from a hit into a miss costs
    that target nothing even though it rolled first. Until then the
    earlier targets' damage was already paid and there was nothing a
    reroll could change, which is what the marker named.

    **Written for every target from the triggering roll onward, which
    was the half that always worked.** `#1394`'s last comment asked for exactly
    this reading to be checked before the issue was planned against, and
    it holds: `p1450` is `on=Trigger(AttackRolled, by_me)` and `dsl.use`
    calls a body once per target, so an area power rolls **in sequence**
    and the later targets have not rolled when `p1450` fires. The note
    below's premise -- *"the others have already been resolved"* -- is
    true only of targets **earlier** in the loop, and those are the
    residue the marker still names.

    **One watch, in `Window.AFTER`.** `c.reroll_attack` records
    `result.rerolled_by` and announces `Rerolled`; it does **not** emit a
    second `AttackRolled`, so the reroll itself cannot recurse. Reading
    that list after the window is what tells this row `p1450` has just
    fired, because `Rerolled` carries no power and `AttackResult` has no
    `power` field -- `AttackRolled` is the only event with both.

    The `c.ref not in` guard is the one that matters: without it the row
    rerolls its own rerolls for ever.

    Keyed on the power's ref, which is the printed *"a single arcane
    attack power"*. `p1450` is an encounter power, so one power a fight.

    ## The diagnosis this replaces

    **Re-pointed: this was never the announcement gap (#496).**

    `c.reroll_attack` rerolls *the triggering roll* -- one roll, read off
    `c.trigger`. An area power rolls separately against every creature it
    touches, and this feat says the one reroll applies to all of them. There
    is no second roll to find: the others have already been resolved and
    their results are not on the triggering event.

    **Re-pointed to `dsl.use(attacks_before_damage)`, 2026-11-19: three
    feats, one cause -- and it is TWO now.** `f1858` was the third and its
    own note corrected the grouping: its sentence reads *"reducing the
    damage **to that target**"*, so it is per-target by print and the
    per-target loop is the order it wants. It is written and unmarked.
    This row and `f715` are the two that genuinely need the reordering.

    `dsl.use` sets `cast.target` and calls the body
    **once per target**, so a body that strikes and then damages does both
    for target one before target two is touched. The printed rules resolve
    an area power the other way -- every attack roll, then damage -- and
    both of these sentences are only expressible in that order:

    * `f1123` *"+2 to **that power's** damage rolls"* on hitting two or
      more: the first target's damage is already paid when the second hit
      becomes known;
    * `f715` *"reroll the attack rolls ... against **every** target"*: the
      others are resolved by the time the reroll happens.

    **`f1138` is the control and it needs none of this.** It prints nearly
    `f1123`'s sentence with the bonus on *later* attacks, is written, and
    carries no marker -- so counting hits across a use was never the gap.
    `f1123` differs from it by the words "that power's". `#1394`.
    """
    me = c.me
    #: Which arcane power `p1450` rerolled a roll of, so every later roll
    #: of the same one is rerolled too. A closure of this arming, so it
    #: cannot outlive the board -- the fault `c.once_per_board` exists for.
    spread: set[str] = set()

    def every_target(ev: AttackRolled) -> None:
        if getattr(ev, "attacker", None) != me:
            return
        result = getattr(ev, "result", None)
        if result is None:
            return
        power = getattr(ev, "power", "") or ""
        if power in spread:
            # A later target of the power `p1450` rerolled against.
            #
            # **No re-entry guard, and it was measured out rather than
            # argued out.** The obvious one is `if c.ref not in
            # result.rerolled_by`, and a plant removing it left this rule
            # green: `c.reroll_attack` announces `Rerolled` and records
            # `result.rerolled_by`, and it does **not** emit a second
            # `AttackRolled` -- so this handler is called once per roll and
            # cannot re-enter. Dead bookkeeping no plant can redden is
            # dead bookkeeping, which is the call `audit.board`'s own
            # clearing branch records.
            #
            # What would make it live: `reroll_attack` announcing
            # `AttackRolled` for the second roll. If that ever lands, this
            # row loops, and the guard is one line.
            with c.credit(c.ref):
                c.reroll_attack(ev=ev)
            return
        if "p1450" not in result.rerolled_by:
            return
        declared = get(power)
        if declared is None or declared.attack is None:
            return
        if Keyword.ARCANE not in (declared.keywords or ()):
            return
        spread.add(power)
        # **And the targets already rolled, which is the residue the
        # marker named.** `dsl.use` calls one body per target, so by the
        # time `p1450` fires the earlier targets of an area power have
        # rolled -- and until `#1394` their damage was already paid, so
        # there was nothing a reroll could still change. It is not now:
        # an area or several-targets line rolls every attack before any
        # of its damage, so an earlier roll turned from a hit into a miss
        # still costs that target nothing.
        #
        # Bounded by this use's own `PowerUsed`, walking back from the
        # end of the log, so a roll the same power made earlier in the
        # fight is not rerolled. `PowerUsed` is announced before the
        # body runs, which is what makes it the right fence.
        earlier: list[Any] = []
        for past in reversed(c.world.bus.log):
            if isinstance(past, PowerUsed) and past.actor == me \
                    and past.power == power:
                break
            if (isinstance(past, AttackRolled) and past.attacker == me
                    and past.power == power and past is not ev):
                earlier.append(past)
        for past in reversed(earlier):
            with c.credit(c.ref):
                c.reroll_attack(ev=past)

    c.watch(AttackRolled, every_target, on=me, until=When.ENCOUNTER,
            window=Window.AFTER, label=f"{c.ref} every target")


# -- build-time choices -----------------------------------------------------


@power("f922", level=1, cls="", usage=DAILY, action=ActionType.MINOR,
       reach=PERSONAL, target=SELF)
def f922(c: Cast) -> None:
    """Changes which elemental manifestation the character is on.

    **Written: the manifestation is a row, not a word.** The marker said
    there is no race on a character to hold one, and that is stale twice
    over -- `Build.race` exists, and `RaceLine.granted` puts exactly one
    of r33's thirteen powers into `Powers.known` because its block says to
    choose. So the manifestation *is* whichever of `R33` the creature
    holds, and changing it is `c.forbid` on the one it has and
    `c.grant_row` on the one it takes.

    Read off this creature's own `Powers.all`. `c.knows` answers who on
    the board holds a row, so it is true for a character merely standing
    next to another manifestation.

    The second sentence needs nothing extra: the new row is a different
    ref, so its own use is unspent whatever was done with the old one.
    Within one fight `When.ENCOUNTER` is the whole horizon, which is also
    why the once-a-day limit is the header's `DAILY` and not a counter."""
    known = c.world.get(c.me, Powers)
    if known is None:
        return
    held = [ref for ref in known.all if ref in R33]
    options = [r for r in R33 if r not in held and get(r) is not None]
    if not held or not options:
        return
    taken = c.choose(options, "which elemental manifestation now")
    if taken is None:
        return
    for ref in held:
        c.forbid(ref, on=c.me, until=When.ENCOUNTER)
    c.grant_row(taken, on=c.me, until=When.ENCOUNTER)


@power("f1115", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF, out_of_combat=True,
       proficiency=("w:wand",))
def f1115(c: Cast) -> None:
    """The whole benefit is "you can now use that kind of implement", and
    it lands when the character is built. Nothing is left for a fight,
    which is what `out_of_combat` says. The second sentence is about an
    implement that is *also a weapon*; a wand is not one, so it has no
    subject here."""


@power("f1125", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1125(c: Cast) -> None:
    """"The same damage type as your breath weapon" is read off the
    build's recorded element, which is the only place a character's
    chosen damage type lives. A damage type is also a keyword, so the
    gate asks the power's keywords -- the *attack* context carries no
    `dtype` and only the damage one does."""
    dt = c.element(on=c.me)
    if dt is None:
        return
    me = c.me
    matching = Keyword(dt.value)
    for what in ("attack", "damage"):
        c.bonus(
            what, 1, on=me, until=When.ENCOUNTER, kind="feat",
            when=lambda ctx: _has(ctx, Keyword.ARCANE) and _has(ctx, matching),
        )


# -- what a row's own header says, which nothing rewrites -------------------


@power("f621", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f621(c: Cast) -> None:
    """One named weapon rolls a d8, and becomes high crit.

    **The door exists now, and this said it did not.** `Weapon.properties`
    has had a reader since #240 -- `Cast._high_crit` pays a rolled extra
    `[W]` on a critical and looks for the printed word -- and the write
    itself was hand-rolled here on the argument that it "needs no door".
    `c.gains_property` is that door: `ref=` names one weapon, which is
    exactly the `weapon.ref == "w3627"` loop this replaces. It writes
    through `replace`, so `Weapon.__post_init__` runs and keeps `hands` in
    step with `properties` (#842), and it announces `WeaponChanged`, which
    the in-place union never did.

    A seventh site of the same idiom, found while closing #843 -- that
    issue listed six in `items/` and this one is in `feats/`. Arming the
    trait twice still says the same thing twice.

    Re-aimed three times before this. `c.bonus('crit_range')` **exists**
    and is wrong twice over -- high crit is extra damage on a critical,
    not a wider one, and the modifier sits on the wielder where the
    property belongs to the weapon. Then `Weapon.high_crit`, on the
    argument that nothing read the field, which stopped being true. Then
    `c.counts_as(property=)`, a new verb for a write a body can make."""
    c.weapon_dice("1d8", ref="w3627", on=c.me)
    c.gains_property("high crit", ref="w3627", on=c.me)


@power("f999", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f999(c: Cast) -> None:
    """The racial power adds a d8 to the roll it answers, not a d6.

    `p6186` reads its die through `c.dice_for`, so this is the one line. No
    gate: the card narrows by nothing, unlike f1836, which raises the same
    power's die only on a Nature check and has to say so."""
    c.change_dice("p6186", "1d8")


@power("f1061", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1061(c: Cast) -> None:
    """The racial attack rolls d8s for damage instead of d6s.

    One die, so "1d8" is the whole sentence; `p2480` asks `c.dice_for` for
    it rather than carrying the literal it used to."""
    c.change_dice("p2480", "1d8")


@power("f921", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       )
def f921(c: Cast) -> None:
    """Gives one named power damage it does not print, and the keyword that
    hands it back on a miss.

    The damage is written. `p1767` deals none on its card -- it is a knock-down
    burst -- so this is `c.change_dice` turning a die **on** rather than
    raising one: that row asks for a die defaulting to the empty string, and
    only this feat ever answers.

    **Reliable is what is dropped, and it is one named clause.** `dsl.use`
    reads `Keyword.RELIABLE in p.keywords` -- the row's *declared* keywords,
    which are the same tuple for every character holding it. Saying "this
    character's copy also has it" needs a per-creature set and a reader that
    consults it, which is the verb named above and not a sentence this row
    can write. The row plays without it; it simply spends on a miss.
    """
    c.change_dice("p1767", "1d8")
    # Reliable: recorded against the creature, because a row's keywords
    # are header data shared by everyone who holds it.
    c.counts_as_keyword("p1767", Keyword.RELIABLE)
@power("f725", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f725(c: Cast) -> None:
    """Written: the aiming is **offered**, which is what "instead of" means.

    The old note called this one row away and named the near miss exactly:
    a gated `blast_size` bonus rewrites a named row's range through
    `dsl._stretched`, but only the *size* of the kind the header declares,
    and this card changes the **kind** -- which decides provoking,
    `c.ranged`, `by_ranged` and the `ranged` context key, so a bigger blast
    would say the wrong rule as well as the wrong shape.

    `c.reshape_area` is that rewrite one word wider, and `optional=True` is
    the half the card insists on: "you can **choose** to make it an area
    burst 2 **instead of** a close blast 3" leaves the close blast on the
    menu. Replacing it would take the printed shape away from the only
    power this feat is about. #614.

    **The near miss is worth naming, because it is one row away.** A gated
    `c.bonus("blast_size", ...)` really does rewrite one named power's
    range line through `dsl._stretched` -- `f1059` above is written that
    way. But `_stretched` only adds to the size of the kind the header
    already declares, and this card changes the *kind*: `reach.kind`
    decides provoking, `c.ranged`, `by_ranged` and the `ranged` context
    key, so a bigger blast would say the wrong rule as well as the wrong
    shape.

    **Re-pointed off `c.recast(reach=)`, which was one symbol over two
    mechanisms.** This row rewrites a *named row's area* -- its size or
    its shape. `c.widen_areas` lays a `blast_size` modifier and
    `dsl._stretched` reads it, so growing every burst this caster throws
    is already sayable; what is not is naming **one** row, which is what
    all of these cards do. The other five rows on the old symbol wanted
    melee-as-ranged, which is a different rewrite -- see
    `c.recast(as_ranged=)`.
    """
    c.reshape_area(
        lambda _r: AreaBurst(2, within=10),
        ref="p1448",
        optional=True,
        on=c.me,
        until=When.ENCOUNTER,
    )


def _melee_or_close_at_me(world, me: int, ev: Any) -> bool:  # noqa: ANN001
    """I am the target of a melee or close attack."""
    row = get(getattr(ev, "power", ""))
    return (
        getattr(ev, "target", None) == me
        and row is not None
        and row.reach.kind in ("melee", "close_burst", "close_blast")
    )


@power("f935", level=1, cls="", usage=AT_WILL,
       action=ActionType.IMMEDIATE_REACTION, reach=PERSONAL, target=NO_TARGET,
       trigger="you are the target of a melee or close attack",
       on=Trigger(AttackDeclared, _melee_or_close_at_me,
                  "you are the target of a melee or close attack"))
def f935(c: Cast) -> None:
    """`c.recast` rewrites what a row costs and cannot give one a trigger,
    so the feat is written as the reaction itself and spends p2473
    through `c.use_power` -- which is the printed sentence, not an
    approximation of it.

    `AT_WILL`, because p2473's own encounter use is the limit the card
    prints and `c.use_power` spends it; a row of its own would refuse
    the second firing for the wrong reason."""
    c.use_power("p2473")


@power("f928", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f928(c: Cast) -> None:
    """A natural weapon with its own group, dice, proficiency and off-hand
    property, held whenever the hands are empty.

    **Written: `c.as_weapon` is the verb.** The marker said nothing puts a
    weapon into `Gear.weapons` from a row, and that is exactly what the
    verb does -- it was written for a shield that is also a weapon, which
    is the same shape. The profile is hand-written because the weapon
    table has no row for a claw, as the four item rows using the verb
    hand-write theirs.

    Two things the verb does not cover. The proficiency bonus is this
    card's own grant, so the ref is recorded in `Gear.trained`: otherwise
    `Cast._trained_with` withholds it from any creature that *has* a
    record, which is every built character. And "in each hand while you
    aren't holding anything" is a second profile with both in hand rather
    than on the belt -- `as_weapon` stows what it lays, which is right for
    a character already holding something, because then the claw is the
    draw `actions._wielding` offers.

    Enchanting them is not a fight."""
    gear = c.world.get(c.me, Gear)
    if gear is None:
        return
    empty = not gear.held
    for _ in range(2 if empty else 1):
        c.as_weapon(
            damage="1d6", group="light blade", proficiency=3,
            properties=frozenset({"off-hand"}), hands="one-handed",
            until=When.ENCOUNTER,
        )
    gear.trained = gear.trained | {c.ref}
    if empty:
        gear.stowed.discard(c.ref)


# -- the rest of the gaps ---------------------------------------------------


@power("f718", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f718(c: Cast) -> None:
    """+1 to the roll `p6186` is improving, when that roll belongs to an
    arcane power.

    **Written, and the row this one was waiting for has landed.** The
    marker asked for a modifier on the amount of somebody else's boost and
    named `i2295x1` as the same gap from the other side; that row is
    written, and its answer is the one line below. `p6186` asks
    `c.dice_for` for what it adds and `rng.roll` parses `NdM+K` with the
    flat term riding in the `Roll`, so "+1 to the triggering roll" is the
    same die with a `+1` on it. The context `p6186` hands over says which
    kind of roll it is and which power rolled it, so the narrowing is
    exact rather than every roll the race improves.

    Neither `c.boost_roll` nor `c.change_dice` alone would have said it:
    the first adds to a roll already made, and a bare `change_dice` swaps
    the die rather than adding to the result."""

    def arcane_attack(ctx: dict[str, Any]) -> bool:
        return ctx.get("roll_kind") == "attack" and _arcane_row(ctx)

    c.change_dice("p6186", "1d6+1", on=c.me, when=arcane_attack)


@power("f933", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f933(c: Cast) -> None:
    """No opportunity attacks for firing a hand crossbow in one hand with a
    light blade in the other. `c.no_provoke` takes a `when=` now.

    **"Ranged" needs no test here.** `Power.provokes_on` opens this window for
    `ranged`, `area_burst` and `wall` only, so a window that exists is already
    a ranged or area attack -- testing the shape again would be a second copy
    of that rule. What the gate adds is the grip the card names and the attack
    being made with a **weapon** rather than an implement.

    `ENCOUNTER` became `AT_WILL`: the card prints no limit and a triggered
    trait declared per-encounter is spent on its first firing, which `lint.py`
    checks for."""
    def firing_it(ctx: dict[str, Any]) -> bool:
        row = get(str(ctx.get("why", "")).split(" ", 1)[0])
        gear = c.world.get(c.me, Gear)
        if row is None or gear is None or Keyword.WEAPON not in row.keywords:
            return False
        held = gear.held
        return (any(w.ref == "w3627" for w in held)
                and any(w.group == "light blade" for w in held))

    c.no_provoke(on=c.me, until=When.ENCOUNTER, when=firing_it)


def _used_area_arcane(world, me: int, ev: Any) -> bool:  # noqa: ANN001
    """I used an area arcane attack power."""
    row = get(getattr(ev, "power", ""))
    return (
        ev.actor == me
        and row is not None
        and row.attack is not None
        and Keyword.ARCANE in row.keywords
        and row.reach.kind in ("area_burst", "wall")
    )


@power("f1149", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you use an area arcane attack power",
       on=Trigger(PowerUsed, _used_area_arcane,
                  "you use an area arcane attack power"))
def f1149(c: Cast) -> None:
    """Not `c.no_provoke(when=)` after all: `from_` names the creature
    whose opening is closed, which is exactly "the creatures you target
    with that power". `dsl.use` announces `PowerUsed` **above** the
    provoke check, so the immunity is laid in time, and targets are
    chosen before the body so `ev.targets` is trustworthy there.

    `AT_WILL` because a triggered `action=NONE` row spends a use every
    firing and the card prints no limit."""
    for foe in getattr(c.trigger, "targets", ()):
        c.no_provoke(from_=foe, on=c.me, until=When.EOT)


@power("f1021", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1021(c: Cast) -> None:
    """A trade offered on every implement attack: two off the roll for
    two radiant on a hit. Heroic tier, so 2 and 2.

    **Written, and `c.pre_empt(keyword=)` was never the shape.** The old
    note was right that `c.pre_empt` keys a substitute to a `(ref, what)`
    pair and would turn into its own menu entry, and wrong that a
    substitution was what the card wants at all. Nothing is replaced: the
    attack happens either way and the trade is a per-attack yes-or-no.
    `c.may` asks exactly that, from inside an `AttackDeclared` handler at
    `Window.BEFORE`, so the penalty is standing when the roll is made.
    `f2610` prints the same sentence over a weapon property and has been
    written this way all along; `powers/artificer/level_2.py` asks the
    same question in the same window.

    **The gate is the row's keyword and not the hand.** An implement
    attack is a row carrying `Keyword.IMPLEMENT`, read off the triggering
    ref -- where `c.wielding` would answer for a character holding an
    implement *and* a weapon, and so would take the trade on every swing.

    **The damage half waits for the hit**, for the reason `f2610`'s note
    gives: a `once=True` damage bonus is spent by `DamageRolled`, so laid
    at declaration it survives a clean miss and is collected by the next
    attack -- a -2 paid once buying the extra twice. `elected` is the one
    blow the question was asked about, so the payout can tell that blow
    from any other.

    Level 11 and 21 are paragon and out of scope."""
    me = c.me
    #: The (target, power) of the attack the trade was elected for.
    elected: list[tuple[int, str]] = []

    def offer(ev: AttackDeclared) -> None:
        # Cleared on every declaration, elected or not: a blow nobody paid
        # for must not collect the previous one's bonus.
        elected.clear()
        if ev.attacker != me or not _has({"power": ev.power},
                                         Keyword.IMPLEMENT):
            return
        if not c.may("take -2 to the attack for 2 extra radiant damage",
                     who=me, default=False):
            return
        c.penalty("attack", 2, on=me, until=When.EOT, once=True)
        elected.append((ev.target, ev.power))

    def pay(ev: Any) -> None:
        if ev.attacker == me and (ev.target, ev.power) in elected:
            elected.clear()
            c.bonus("damage", 2, on=me, until=When.EOT, once=True,
                    dtype=DamageType.RADIANT)

    c.watch(AttackDeclared, offer, until=When.ENCOUNTER, window=Window.BEFORE)
    c.watch(Hit, pay, until=When.ENCOUNTER)


@power("f1099", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       implemented_in=("p836", "p1580"))
def f1099(c: Cast) -> None:
    """The skill bonus is this row's own; both riders are written where
    they are read.

    **The old note located the work exactly and is why this was quick.**
    It said: *"what is missing is the read site, not the verb ... wrapping
    those is one line each in `powers/paladin/level_1.py` and
    `powers/cleric/level_1.py`, not here; registering from this side alone
    lays a substitute nothing reads and would look finished."* Correct in
    every part, and `#550`'s convention says the same thing in general --
    a feat naming one power writes its clause **into** that power, gated
    on `c.feat`, rather than registering a rider from here.

    So the clauses live in `p836` and `p1580` and this carries
    `implemented_in=`, which `audit.py` buckets separately rather than
    reporting the row silent. The feat is unbracketed (`feat.category` is
    empty in `game.db`), so each is a plain `if` and not a `c.declare`
    chain.

    `p1580`'s half is the one worth reading twice: the card trades the
    bonus granted to **an ally**, so the caster's own +1 is untouched.

    A plain "+2 bonus" with the word "bonus" and no type in front of it,
    so untyped.
    """
    c.bonus("skill:intimidate", 2, on=c.me, until=When.ENCOUNTER)


def _arcane_damage(ctx: dict[str, Any]) -> bool:
    """The blow being resolved came out of an arcane power."""
    p = get(ctx.get("power", ""))
    return p is not None and Keyword.ARCANE in p.keywords


@power("f1098", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       )
def f1098(c: Cast) -> None:
    """Re-aimed from `todo` to `dropped`: the p839 clause plays, so the
    row is offered rather than refused.

    Which ally p839 handed the opening to is a `c.choose` inside that
    row's body and nothing reports it -- but the ally it chose is the
    one now carrying an effect p839 laid, so `c.suffering("p839")`
    names them. Read on `PowerResolved`, which is emitted *below* the
    body: a `Hit` watcher fires while p839 is still mid-strike and the
    opening has not been handed over yet.

    **Dropped, and both for a read site rather than a verb.** p1458
    retypes one named row's damage against one kind of target, and
    `c.deals` is an override keyed only to `Keyword.WEAPON` or
    `Keyword.IMPLEMENT`: `Cast._retyped` reads that label and nothing
    else, so narrowing it to a ref -- let alone to the target's origin --
    is a change at `cast.py`'s own read site.

    **p833's half is written and `c.opt_in()` has come off.** This note
    located it exactly -- "the one line owed is in
    `powers/paladin/level_1.py`" -- and proposed `c.pre_empt` with p833
    asking `c.instead_of("temp_hp", ...)`. It went in as #550's shape
    instead: the gate is `c.feat` and the branch lives in p833, because
    that convention replaced the rider one for a feat naming a single
    power, and `content/CLAUDE.md` gives the reason -- the rider shape only
    ever reached a power written to *ask*, and almost none were.

    **And the p1458 half is written, which was the last of the three.**
    That read-site change landed as two label fields: `ref=` picks the one
    named row and `vs_kind=` is the card's "against undead targets". It is
    laid from this body rather than written into `p1458`, because
    `Cast._typed` reads a standing retype unconditionally -- #550's
    convention is for a clause the power must *ask* about, and this is not
    one.

    So the row carries no marker. All three printed clauses play: the
    Diplomacy bonus, p833's save in lieu of temporary hit points, and
    p1458's radiant.

    The Diplomacy bonus was called "a check" and left unwritten, which
    was wrong: `skill:` bonuses are consulted, and the sibling f1099
    writes the same sentence about Intimidate. Untyped, no type word."""
    me = c.me
    c.bonus("skill:diplomacy", 2, on=me, until=When.ENCOUNTER)
    # **The p1458 clause, laid from here rather than written into that
    # row.** #550's convention is for a clause the power has to *ask*
    # about -- `c.instead_of`, a branch gated on `c.feat` -- and this one
    # needs no asking: `Cast._typed` reads a standing retype
    # unconditionally at the moment the dice are rolled, so the row being
    # changed needs no cooperation at all. `ref=` picks it and
    # `vs_kind=` is the card's "against undead targets".
    c.deals(
        DamageType.RADIANT, from_=DamageType.FIRE, ref="p1458",
        vs_kind="undead", implement=True, on=me, until=When.ENCOUNTER,
    )

    def opening(ev: Any) -> None:
        if ev.actor != me or ev.power != "p839":
            return
        struck = [r.target for r in ev.rolls if r.hit and _undead(c, r.target)]
        if not struck:
            return
        foe = struck[0]
        for friend in c.suffering("p839", by=me):
            c.bonus(
                "damage", c.cha_mod, on=friend, until=When.ENCOUNTER,
                once=True, dtype=DamageType.RADIANT,
                when=lambda ctx, t=foe: ctx.get("target") == t,
            )

    c.watch(PowerResolved, opening, on=me, until=When.ENCOUNTER)


@power("f1101", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1101(c: Cast) -> None:
    """All three markers named things that were already there.

    `query.surge_value` reads `Mods.total("surge_value")`, so the printed
    bump is an ordinary `c.bonus` and reaches the second wind and the
    natural twenty on a death save alike. "When you use this exploit and
    miss" is `Miss`, which is an event like any other. And the swing a
    row hands an ally is `granted_by`/`granted_via`, which ride on
    `PowerUsed`.

    p1061's rider is armed and inert, and the fault is not here: that
    row's body only *notes* that it would grant a swing, so nothing ever
    carries `granted_via == "p1061"`. Written against the hook rather
    than approximated, so it starts paying the day p1061 does.

    p1567 already adds Wisdom when the target is marked by me, so the
    printed "Wisdom plus Charisma" is Charisma on top of it.
    """
    me = c.me
    c.bonus("surge_value", 1, on=me, until=When.ENCOUNTER)

    def struck(ev: Any) -> None:
        if ev.attacker != me or not _undead(c, ev.target):
            return
        if ev.power == "p917" and (
            c.feat("cf:ranger-f2") or c.feat("cf:warlock-f2")
        ):
            c.flat(c.attack_mod, on=ev.target)
        elif ev.power == "p1567" and c.marked(on=ev.target, by=me):
            c.flat(c.cha_mod, on=ev.target)

    def fumbled(ev: Any) -> None:
        if ev.attacker != me or ev.power != "p997":
            return
        near = [
            foe for foe in enemies(c.world, me)
            if foe != ev.target and c.adjacent(to=foe) and _undead(c, foe)
        ]
        hurt = c.str_mod if c.wielding("two-handed") else c.str_mod // 2
        foe = c.whom(near, "who else is hurt", to="harm", hp=hurt)
        if foe is not None:
            c.flat(hurt, on=foe)

    def handed(ev: Any) -> None:
        if (
            ev.granted_by == me
            and ev.actor != me
            and ev.granted_via == "p1061"
            and any(_undead(c, t) for t in ev.targets)
        ):
            c.bonus("attack", 2, on=ev.actor, until=When.EONT, once=True)

    c.watch(Hit, struck, on=me, until=When.ENCOUNTER)
    c.watch(Miss, fumbled, on=me, until=When.ENCOUNTER)
    c.watch(PowerUsed, handed, on=me, until=When.ENCOUNTER)


@power("f1063", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1063(c: Cast) -> None:
    """`c.as_basic(window="opportunity")` is the verb that files a stand-in
    for a granted swing -- `Powers.instead`, not `Powers.opportunity` --
    and `c.restore_use` is the printed "without expending it", handed
    back the moment the swing spends it. `Hit`/`Miss` carry
    `opportunity` as a plain attribute, which is the only place the
    window is legible from a watcher.

    **"Even if you have used it this encounter" is `spent=True`, and it
    is a different beat from the hand-back below.** The two sentences
    read alike and are not: `c.restore_use` is "without expending it",
    which happens *after* the swing, and this one is about whether the
    swing was ever offered. `dsl.basic_options` runs every stand-in past
    `usable`, so a spent encounter power was simply absent from the
    opportunity menu -- and the one swing the card exists for is the one
    taken when the use is already gone.

    The waiver is `usable(..., spent_ok=True)`, which drops the usage
    limits and nothing else, so `p2480` not being held, or the holder
    being unable to act, still refuses."""
    me = c.me
    c.as_basic("p2480", window="opportunity", spent=True, on=me)

    def unspend(ev: Any) -> None:
        if (
            ev.attacker == me
            and ev.power == "p2480"
            and getattr(ev, "opportunity", False)
        ):
            c.restore_use("p2480", on=me)

    for kind in (Hit, Miss):
        c.watch(kind, unspend, on=me, until=When.ENCOUNTER)


@power("f1066", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1066(c: Cast) -> None:
    """Both rolls of the basic attack the racial feature hands out.

    `rt:r24-t0` calls `c.basic`, so the swing carries that ref and
    the gate is the ref rather than "a basic attack", which would also
    pay for every ordinary one. No type word is printed.
    """
    gate = lambda ctx: (  # noqa: E731
        ctx.get("granted_via") == "rt:r24-t0"
        and ctx.get("granted_by") == c.me
    )
    c.bonus("attack", 2, on=c.me, until=When.ENCOUNTER, when=gate)
    c.bonus("damage", 2, on=c.me, until=When.ENCOUNTER, when=gate)


@power("f1026", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1026(c: Cast) -> None:
    """`resolve.attack` clears `Relation.HIDDEN_FROM` after it emits the
    `Miss` and still **inside** the `roll` callback, so the AFTER window
    of `AttackDeclared` is on the far side of the clear. Noting the
    concealment on the miss and putting it back there brackets the
    clear -- the same bracket `f719` uses -- where a watcher on `Miss`
    alone is undone a line later.

    `kept` is filled only by a miss, so a hit leaves the restore with
    nothing to do; it clears the list either way, which is what stops a
    stale miss from hiding the caster after a later swing."""
    me = c.me
    kept: list[int] = []

    def missed(ev: Any) -> None:
        row = get(ev.power)
        if ev.attacker == me and row is not None and row.reach.kind in (
            "ranged", "area_burst", "wall"
        ):
            kept.extend(hidden_from(c.world, me))

    def restore(ev: Any) -> None:
        if ev.attacker != me:
            return
        for watcher in kept:
            c.hide(from_=watcher)
        kept.clear()

    c.watch(Miss, missed, on=me, until=When.ENCOUNTER)
    c.watch(AttackDeclared, restore, on=me, until=When.ENCOUNTER)


@power("f1106", level=1, cls="", usage=ENCOUNTER, action=ActionType.NONE,
       reach=PERSONAL, target=SELF)
def f1106(c: Cast) -> None:
    """Low-light vision, which is neither `c.truesight` nor
    `c.see_invisible` -- it answers dim light and not darkness."""
    c.low_light()


@power("f1148", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you use your x_m5139a3 racial power",
       on=Trigger(PowerUsed,
                  lambda w, me, ev: ev.actor == me and ev.power == "x_m5139a3",
                  "you use that racial power"))
def f1148(c: Cast) -> None:
    """AT_WILL rather than ENCOUNTER: a triggered `action=NONE` row spends
    a use every firing and the card prints no limit.

    Laid on the caster, which is where an ignore lives -- it is the
    attacker's property, not a change to the creature being hit. No
    type, so it is every resistance, which is what "your enemies'
    resistances" says."""
    c.ignore_resistance(on=c.me, until=When.EONT, when=_arcane_damage)


@power("f1158", level=1, cls="", usage=AT_WILL, action=ActionType.NONE,
       reach=PERSONAL, target=SELF,
       trigger="you use your second wind",
       on=Trigger(SecondWind, about_me, "you use your second wind"))
def f1158(c: Cast) -> None:
    """"Before the end of your turn", not your next turn. Neither bonus
    prints a type word, so both are untyped."""
    me = c.me
    c.bonus("attack", 1, on=me, until=When.EOT, when=_arcane_row)
    c.bonus("damage", c.con_mod, on=me, until=When.EOT, when=_arcane_row)






