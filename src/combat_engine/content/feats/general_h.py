"""General feats, eighth batch: no class gate.

The slice is mixed -- a run of multiclass feats, three exotic-weapon
chains, the "Associated Powers" family again, a fellowship family whose
bonus counts nearby allies who took the same feat, and the arcane
at-will riders. Five things decided most of the rows.

**A multiclass feat that names another class's feature by ref is one
`c.grant_row`.** It was not, because the refs -- `cf:swordmage-f0`,
`cf:wizard-arcanist-f0`, `cf:bard-f0`, `cf:warlock-f3` -- were not
declared anywhere in the tree and `grant_row` had nothing to hand over.
All four are declared now, and so is f1219 -- it prints its two features
by **name** rather than by ref, which read like "no ref exists" and was
not: `cf:bard-f5` and `cf:bard-f4` were both declared, and the brief's
phrasing is #340's residual. Resolved by keying the localisation index on
`(class, name)`, since 29 of the 290 feature names are shared by two or
more features and only the class tells them apart.

**The exotic-weapon chains follow `assassin/level_0.py`, not
`exotic.py`** -- and **the reason this paragraph gave is false, which the
file it cites has already said about itself.** It read that this file's
three exotic weapons "are not in the weapon table, so a `requires=` gate
on one is false forever and the card is never offered", so the printed
Requirement was to be carried as `requires_text` with no gate. All three
are in the table: `w3623` superior, flail group, 2d4, reach 2; `w3662`
superior, its own group, 1d4, load minor; `w3663` superior, its own group,
1d4, high crit. All three are priced. `assassin/level_0.py` carried the
identical claim about six weapons and corrected it under `#236` -- "the
weapons are in the table now, and this said they were not" -- because a
row showing a Requirement it does not apply is offered to anybody at all.

So the rows here are gated, and the code was already right: `_wielding`
below resolves the name through `query.holding`, which matches
`Weapon.slug`, and f1253b, f1254b and f1255b each carry the gate beside
the words. What is really missing is a **second entry in `Gear.melee`
for one object** -- two copies of one weapon for f1237, two unequal ends
for f1252 -- and those are the only exotic-weapon holds left here.

**"Each turn you maintain the grab" is a sustained effect**, not the
grab. `c.effect(until=When.SUSTAIN, sustain=...)` plus `c.on_sustain`
is the shape `p13793` uses for exactly this sentence, so the two
strangling cards pay out rather than dropping their payout clause.

**A saving throw's context carries `ongoing`, `dtype` and `keywords`.**
`durations.keywords_of` reads the last off the row that laid the effect,
so "against ongoing necrotic damage" and "against charm or fear effects"
are both sayable -- f1230, f1241, f1260 and f1328 all narrow this way.

**The Associated Powers rows here are no longer prose.** The label
matcher reads a bracketed class now, so thirteen of the fourteen cards
name their exploits by ref and eight of them have a clause that can be
hung. `exploits._riders` is the machine for that shape and they use it.
The six that stay marked are re-aimed at what the clause actually wants
-- only f1237, whose brackets carry a capitalised class, is still
waiting on a name.

A later sweep of the markers closed four more, and all four were a
docstring asserting a limit rather than a limit.

**A failed saving throw is answerable.** `Effect.escalate` is a field on
every effect, not only on one carrying a condition, and `durations.save`
runs it on any failure -- so the "First Failed Saving Throw" line on
f1295b hangs off the *modifier* that row lays. `c.penalty` takes no
`escalate=`, so it is set on the hold that comes back.

**A striker's extra damage names itself.** `extra_damage` stamps the
blow's `detail` with the label it was armed under, and any row may arm
it, so f1225 both grants `cf:warlock-f4` and answers "the first time you
deal the extra damage".

**A familiar's mode is a field.** `Companion.passive` is what
`c.familiar_mode` moves and a `requires=` gate can read, which is
f1334b's whole Requirement.

**Two markers named things that already existed** and are re-aimed:
`c.grants_ca_to(ally)` on f1270 (`c.grants_advantage(to=<eid>)` takes an
ally) and `c.on_shift_away()` on f1307 (`Moved` carries `kind_`, and
`"shift"` is one of its words).

**A standing state is a window, and f1282b's marker was the claim that it
is not.** That row read "nothing announces the moment it becomes true, so
the card has no window to open in", which is true about the first half and
does not follow: a `Trigger` splits into an event class that says *when to
look* and a predicate that says *what to look for*, so a state is sayable
the moment anything that can change it is announced -- which is what
`m5854a4` and `m983a3` have done with `query.flanked_by` since they were
written. And `on=` takes a **sequence**, so a printed Trigger naming two
things gets two windows rather than a choice between them. f1282b declares
three and shares one predicate across them.
"""

from __future__ import annotations

import re
from typing import Any

from combat_engine.content.feats.exotic import _swap
from combat_engine.content.feats.exploits import _riders
from combat_engine.engine import (
    AC,
    AT_WILL,
    DAILY,
    ENCOUNTER,
    FORT,
    FREE,
    MINOR,
    NO_TARGET,
    ONE_CREATURE,
    PERSONAL,
    REF,
    SELF,
    STANDARD,
    WILL,
    Ability,
    ActionPointSpent,
    ActionType,
    Attack,
    AttackDeclared,
    Bloodied,
    Cast,
    Condition,
    ConditionApplied,
    ConditionEnded,
    DamageRolled,
    DamageType,
    Effect,
    Fell,
    Hit,
    Keyword,
    Melee,
    Miss,
    Moved,
    MoveEnd,
    PowerResolved,
    PowerUsed,
    Ranged,
    Relation,
    RelationSet,
    SurgeSpent,
    Swap,
    Trigger,
    TurnStart,
    Usage,
    When,
    World,
    about_me,
    get,
    power,
    targets_me,
)
from combat_engine.engine.actions import BLUFF_FOR_ALLY
from combat_engine.engine.durations import keywords_of
from combat_engine.engine.query import (
    allies,
    bloodied,
    distance_between,
    enemies,
    flanked_by,
    has_combat_advantage,
    since_turn_began,
)
from combat_engine.engine.triggers import Window

#: The class feature f1225 hands over, and the label its extra damage is
#: filed under -- `features/strikers.py:extra_damage` stamps it as the
#: `detail` of the blow, which is how "the first time you deal the extra
#: damage" is recognised from outside the feature.
CURSE = "cf:warlock-f4"

#: Another class's feature **named in prose**, with no ref in the brief
#: and nothing in the tree answering to it. What is left of the old
#: `c.borrow_feature()` group once the declared features were swept: the
#: handing-over is `c.grant_row` and the choosing is `c.borrow_row`, so
#: the only rows still stuck are the ones with nothing to point at.
NAMED_FEATURE = ("spec.feature_ref()",)
#: Which weapons and implements a character may pick up is settled when
#: it is built, not on a board.
PROFICIENCY = ("chargen.proficiency()",)

WEAPON = [Keyword.WEAPON]
MARTIAL_WEAPON = [Keyword.MARTIAL, Keyword.WEAPON]

_ELEMENTS = (
    DamageType.ACID,
    DamageType.COLD,
    DamageType.FIRE,
    DamageType.FORCE,
    DamageType.LIGHTNING,
    DamageType.NECROTIC,
    DamageType.POISON,
    DamageType.PSYCHIC,
    DamageType.RADIANT,
    DamageType.THUNDER,
)

_DAMAGE_KEYWORDS = {k.value: k for k in DamageType}


def _trait(ref: str, *, usage: Any = ENCOUNTER, **header: Any):  # noqa: ANN202
    """The plain feat header, which is the same on nearly every row here.

    `usage` is AT_WILL on the three rows that carry a declared trigger:
    a triggered `action=NONE` row spends a use every time it fires, so
    an ENCOUNTER one answers once and is inert for the rest of the
    fight. None of the three prints a limit.
    """
    return power(ref, level=1, cls="", usage=usage, action=ActionType.NONE,
                 reach=PERSONAL, target=SELF, **header)


def _fellowship(c: Cast, base: int, cap: int = 5) -> int:
    """`base`, plus one for each ally within 10 squares holding the same
    feat, to a maximum.

    Counted once, when the trait is armed. The alternative is a `when=`
    that recounts per roll, which would be truer to the printed line and
    would also make the number move when an ally walks away mid-round --
    and these are printed as a warband's standing bond, not as a
    proximity aura.
    """
    me = c.me
    near = sum(
        1 for friend in allies(c.world, me)
        if friend != me
        and distance_between(c.world, me, friend) <= 10
        and c.feat(c.ref, on=friend)
    )
    return min(cap, base + near)


def _arcane_at_will(ref: str) -> bool:
    p = get(ref)
    return (
        p is not None
        and Keyword.ARCANE in p.keywords
        and p.usage == Usage.AT_WILL
    )


def _mod_of(c: Cast, ability: Ability | None) -> int:
    return getattr(c, f"{ability.value}_mod", 0) if ability is not None else 0


def _dtype_of(ref: str) -> DamageType:
    """The damage type a power's keywords name, if any.

    A card printing "fire" prints it as a keyword as well as rolling it,
    which is the only place a character power says its type in data --
    the number itself is worked out inside the body.
    """
    p = get(ref)
    for k in p.keywords if p is not None else ():
        found = _DAMAGE_KEYWORDS.get(getattr(k, "value", ""))
        if found is not None and found is not DamageType.UNTYPED:
            return found
    return DamageType.UNTYPED


# -- the multiclass feats ---------------------------------------------------


@_trait("f1218", proficiency=("w:wand",))
def f1218(c: Cast) -> None:
    """Skill training, another class's feature by ref, and that class's
    implements. The implements are header data `chargen` reads at build
    time and the training is not a fight, so the feature is the whole
    row -- and it is declared now, which makes it one `c.grant_row`."""
    c.grant_row("cf:bard-f0", on=c.me, until=When.ENCOUNTER)


@_trait("f1219")
def f1219(c: Cast) -> None:
    """Two more features of the same class, one `c.grant_row` each, exactly
    as `f1218` above does it for the third.

    **"No id in the tree answers to either" was wrong, and that was the
    whole of the marker.** Both are declared -- `cf:bard-f5` and
    `cf:bard-f4` -- and the brief printing them by name rather than by ref
    is #340's residual, not a missing row. Resolved by asking the
    localisation index for `(class, name)`: the class is the one the
    sentence itself names, which matters because **29 of the 290 feature
    names are shared by two or more features** and only the class tells
    them apart.

    `cf:bard-f5` carries its own `todo=`, so it is refused in play until
    that clears while the ref still lands in `Powers.known` -- which is
    what "you gain the class feature" reads, and the arrangement `f1220`
    below spells out.
    """
    c.grant_row("cf:bard-f5", on=c.me, until=When.ENCOUNTER)
    c.grant_row("cf:bard-f4", on=c.me, until=When.ENCOUNTER)


@_trait("f1220", proficiency=("w3610",))
def f1220(c: Cast) -> None:
    """`cf:swordmage-f0` is declared now, so the grant has something to
    hand over. That class's implement is a blade, which is why the
    proficiency is a weapon rather than one of the seven implements.

    The feature it hands over carries its own `todo`, so it is refused
    in play until that clears -- the ref still lands in `Powers.known`,
    which is what "you are considered to have the class feature" reads.
    """
    c.grant_row("cf:swordmage-f0", on=c.me, until=When.ENCOUNTER)


@_trait("f1221")
def f1221(c: Cast) -> None:
    """`cf:wizard-arcanist-f0` is declared now as well. Same as f1220,
    and this one's feature plays."""
    c.grant_row("cf:wizard-arcanist-f0", on=c.me, until=When.ENCOUNTER)


@_trait("f1222", out_of_combat=True)
def f1222(c: Cast) -> None:
    """Skill training, Ritual Casting and that class's implements. A
    ritual is not a fight and neither is a skill; which implement a
    character may hold is chargen's, and no part of this row is ever
    asked on a board."""


@_trait("f1223")
def f1223(c: Cast) -> None:
    """"Strength modifier **or** Dexterity modifier" is a standing
    choice with no downside, so it is the larger of the two. The 21st
    level step is paragon and out of scope. No type word is printed, so
    the bonus is untyped."""
    me = c.me
    mod = max(c.str_mod, c.dex_mod)
    c.bonus(
        "damage", mod, on=me, until=When.ENCOUNTER,
        when=lambda ctx: (p := get(ctx.get("power", ""))) is not None
        and Keyword.ARCANE in p.keywords,
    )


@_trait("f1224", proficiency=("w3594", "w:staff"))
def f1224(c: Cast) -> None:
    """"Choose a damage type" is a build choice. `c.element` is the one
    place a chassis records one, and where it has none the choice is put
    to the world's decider rather than defaulted -- a hard-coded fire
    would be inventing half the feat."""
    kind = c.element(on=c.me) or c.choose(list(_ELEMENTS), "resist 5 to what")
    if kind is not None:
        c.resist(5, kind, on=c.me, until=When.ENCOUNTER)



def _wielding(name: str):  # noqa: ANN202
    """A `requires=` gate on holding one named weapon.

    **These rows displayed a requirement they did not apply.** `usable` returns
    `requires_text` only as the words a refusal prints; with no `requires` beside
    it the card named a weapon and the row was offered to anybody at all. #236.

    `query.holding` matches by ref as well as by group, which is what makes this
    one line: `w3663` has a group holding only itself, and `w3611` shares `light
    blade` with thirteen other things, so the group is not the question.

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
    from combat_engine.engine.query import holding

    def gate(world, eid: int) -> bool:  # noqa: ANN001
        return bool(holding(world, eid, name))

    return gate


@power("f1225", level=1, cls="", usage=ENCOUNTER, action=MINOR,
       reach=Ranged(10), target=ONE_CREATURE, proficiency=("w:rod", "w:wand"))
def f1225(c: Cast) -> None:
    """The one row here that costs an action, and the whole of
    `cf:warlock-f4` once a fight: the curse, and the extra damage that
    comes with it.

    **The dropped clause is written.** It was held on the ground that the
    extra damage belongs to a feature this character has not got and that
    nothing announces it -- both halves are false now. `extra_damage` is
    an ordinary helper any row may arm, and it stamps the blow's `detail`
    with the label it was armed under, so "the first time you deal the
    extra damage" is a thing that can be recognised and answered.

    Armed here by hand rather than through `c.use_power(CURSE)`: that
    feature's own rider pays once a **round** for the rest of the fight,
    and this card's whole difference is that it pays once and then the
    curse is over. Using the row would leave its rider behind, still
    paying, after the curse this feat laid had ended.

    `c.total(f"{CURSE} damage")` is the same number the feature rolls, so
    a build feature that raises cf:warlock-f4 damage raises this too.
    """
    foe = c.target
    if foe is None:
        return
    me = c.me
    hold = c.curse(on=foe)
    paid = False

    def on_hit(ev: Hit) -> None:
        nonlocal paid
        if paid or ev.attacker != me or ev.target != foe:
            return
        paid = True
        c.damage("1d6", c.total(f"{CURSE} damage"), on=foe, detail=CURSE)
        c.end_effect(hold)

    c.watch(Hit, on_hit, until=When.ENCOUNTER, on=me, label=CURSE)


@_trait("f1226")
def f1226(c: Cast) -> None:
    """One more feature, and the spec names it by ref."""
    c.grant_row("cf:warlock-f3", on=c.me, until=When.ENCOUNTER)


# -- resistance, and saving throws against ongoing damage -------------------


@_trait("f1230")
def f1230(c: Cast) -> None:
    """The save half is narrowed on the context `durations` builds, which
    carries `ongoing` and the `dtype` of the burn -- which is exactly
    what "against ongoing necrotic damage" asks and nothing more."""
    me = c.me
    c.resist(5, DamageType.NECROTIC, on=me, until=When.ENCOUNTER)
    c.bonus(
        "save", 2, on=me, until=When.ENCOUNTER, kind="feat",
        when=lambda ctx: bool(ctx.get("ongoing"))
        and ctx.get("dtype") is DamageType.NECROTIC,
    )


@_trait("f1241")
def f1241(c: Cast) -> None:
    """The same shape as f1230, for cold."""
    me = c.me
    c.resist(5, DamageType.COLD, on=me, until=When.ENCOUNTER)
    c.bonus(
        "save", 2, on=me, until=When.ENCOUNTER, kind="feat",
        when=lambda ctx: bool(ctx.get("ongoing"))
        and ctx.get("dtype") is DamageType.COLD,
    )


@_trait("f1260")
def f1260(c: Cast) -> None:
    """Both halves of "a poison effect": the keywords of the row that laid
    the hold, and the burn's own type for an ongoing poison laid by a row
    that prints no keyword."""
    me = c.me
    c.bonus(
        "save", c.con_mod, on=me, until=When.ENCOUNTER, kind="feat",
        when=lambda ctx: Keyword.POISON in ctx.get("keywords", ())
        or ctx.get("dtype") is DamageType.POISON,
    )


@_trait("f1235")
def f1235(c: Cast) -> None:
    """The first 5 points of a target's necrotic resistance, walked
    through. Heroic tier, so 5. Laid on the caster: an ignore is the
    attacker's, not a change to the creature being hit."""
    c.ignore_resistance(5, DamageType.NECROTIC, on=c.me, until=When.ENCOUNTER)


@_trait("f1292")
def f1292(c: Cast) -> None:
    """The same as f1235 for poison, and the immunity clause with it:
    "treat a creature immune to poison as if it had resist poison 20" is
    what `immunity=20` says, and the five ignored points then come off
    that twenty.

    "Attacks that have a poison effect" is the blow being poison, which
    the damage context carries. The Thievery training is not a fight."""
    c.ignore_resistance(
        5, DamageType.POISON, on=c.me, until=When.ENCOUNTER, immunity=20,
        when=lambda ctx: ctx.get("dtype") is DamageType.POISON,
    )


@_trait("f1236")
def f1236(c: Cast) -> None:
    """Adds the Intelligence modifier to the distance `p2482` teleports.

    **Not a second teleport laid beside the first**, which this row's own
    note said before the verb existed: two hops of 3 and 4 are not one hop
    of 7 the moment anything is in the way. #502.
    """
    c.extend_move("p2482", c.int_mod)


# -- the standing bonuses ---------------------------------------------------


@_trait("f1238", usage=AT_WILL, trigger="you spend an action point",
        on=Trigger(ActionPointSpent, lambda w, me, ev: ev.actor == me,
                   "you spend an action point"))
def f1238(c: Cast) -> None:
    """"All rolls you make during the granted extra action" is every key
    a roll is totalled against: attack, damage, saving throw, and
    `"skill"`, which is the one `engine/skills.py` reads for a check of
    any name -- `"check"` is not a key anything consults and laying one
    there would be a line that quietly does nothing.

    Bloodied is asked here rather than in the predicate: the point may
    be spent by a creature that was whole when the trait was armed.
    """
    me = c.me
    if not c.bloodied(on=me):
        return
    for what in ("attack", "damage", "save", "skill"):
        c.bonus(what, 2, on=me, until=When.EOT)


@_trait("f1257")
def f1257(c: Cast) -> None:
    """Asked per query rather than at arming: being bloodied arrives in
    the middle of a fight, which is the whole of this feat."""
    me = c.me
    c.bonus(
        "speed", 1, on=me, until=When.ENCOUNTER,
        when=lambda ctx: c.bloodied(on=me),
    )


@_trait("f1261", usage=AT_WILL, trigger="you fall",
        on=Trigger(Fell, about_me, "you fall"))
def f1261(c: Cast) -> None:
    """`Fell` is announced before the landing and carries `soften`, which
    is what `c.cushion` adds to. The printed line is a replacement --
    the whole check result instead of half -- and the engine takes
    nothing off a fall for Acrobatics on its own, so the whole result is
    what goes on."""
    c.cushion(max(0, c.check("acrobatics").total))


@_trait("f1346")
def f1346(c: Cast) -> None:
    """Two clauses and only one of them prints a type word. The swap is
    written as the arithmetic difference between the two modifiers,
    added to the +2 the card names -- one adjustment rather than two,
    because the order is moved rather than a modifier laid.

    `c.initiative`, not `c.bonus("initiative", ...)`. `Initiative.bonus`
    is summed before the d20 and `Mods` is never consulted, so the
    modifier spelling sits in the table and no roll ever reads it --
    seven rows across four files were inert that way. `c.initiative`
    moves the creature in the order after the fact, which is the only
    thing a trait can do about a roll already made.
    """
    me = c.me
    c.initiative(2 + (c.wis_mod - c.dex_mod), on=me)


@_trait("f1256")
def f1256(c: Cast) -> None:
    """Use an alchemical item in place of the melee basic an opportunity
    attack would be.

    **Written, and the verb already existed.** `c.as_basic(*refs,
    window="opportunity")` is *"you can use <this row> in place of a melee
    basic attack"*, filed under the window that grants the swing, and
    `policy._opportunity_options` reads it through `dsl.basic_options` --
    *"the basic, plus whatever a feat has put in its place here"*. So the
    substitution half was never a gap; the `content/CLAUDE.md` rule about
    checking before marking is what found it.

    **And the old note's claim that one symbol served three rows was
    wrong**, which is why it is re-pointed here after all. Read against
    their cards, the three split two ways:

    * this row substitutes a **power** -- an item's own block -- which
      `c.as_basic` takes;
    * `general_d.f942` substitutes a **shift** and `general_l.f2607` a
      **bull rush**, and neither is a power ref.
      `_opportunity_options` builds only `Action(kind="power")`, so those
      two want the window to offer something that is not a power. They
      keep a shared symbol, now named for that.

    The second hold the note described was real and `#1233` closed it: a
    dealt character carries two consumables and their blocks are in
    `Powers.known`, so *"if you have an alchemical item in hand"* can be
    true.

    **`carried` is read as "in hand", and that is the engine's one notion
    of having a thing on you.** There is no in-hand/in-pack distinction
    for a consumable -- `Gear.stowed` is weapons -- so the narrower
    printed reading is not expressible and this is the whole of it.

    Nothing is filtered for usability here on purpose: `basic_options`
    drops a row the character cannot use **at the moment the swing is
    offered**, which is what makes this self-correcting when the flask is
    drunk mid-fight.

    **The second half of the old note was false and is now a symbol.** It
    said "alchemical items are not modelled". They are: `game.db` carries
    **75** of them in a category of their own, and `items/alchemical.py`
    writes the bodies with ordinary `Attack(printed=)` lines. What does
    not happen is anybody being *given* one -- `chargen.loadout` names
    neither "consumable" nor "alchemical", so a dealt character carries
    weapons, armour and a shield and no expendables. That is the gap
    `c.consume_item()` already names for nine rows, so it is reused rather
    than spelled again here, and it is a real second hold: with the
    substitution verb and no dose in hand this row's "if you have an
    alchemical item in hand" is false in every fight."""
    from combat_engine.engine import query as _q
    from combat_engine.engine.components import Gear as _Gear
    from combat_engine.engine.components import Powers as _Powers
    from combat_engine.engine.dsl import entry_of as _entry_of

    gear = c.world.get(c.me, _Gear)
    powers = c.world.get(c.me, _Powers)
    if gear is None or powers is None or not gear.carried:
        return
    cats = _q.block_categories()
    held = set(gear.carried)
    blocks = [
        r for r in powers.known
        if _entry_of(r) in held and cats.get(r, "") == "Alchemical Item"
    ]
    if blocks:
        c.as_basic(*blocks, window="opportunity", on=c.me)


#: The three holds f1259 answers, in the words the card prints.
_HELD = (Condition.GRABBED, Condition.IMMOBILIZED, Condition.RESTRAINED)


@_trait("f1259", usage=AT_WILL,
        trigger="you are grabbed, immobilized or restrained",
        on=Trigger(
            ConditionApplied,
            lambda w, me, ev: ev.target == me and ev.condition in _HELD,
            "you are grabbed, immobilized or restrained",
        ))
def f1259(c: Cast) -> None:
    """`c.use_power` is the verb this waited for: the teleport is used
    here and now, at this row's action cost rather than its own.

    `ConditionApplied` names its subject `target`, so the predicate is
    written on `ev.target` and not `about_me`, which reads `ev.actor`
    and would be false forever.

    `AT_WILL` and not `ENCOUNTER`: a triggered `action=NONE` row spends
    a use every firing, and the card prints no limit of its own -- the
    limit is p1449's, which using it spends."""
    c.use_power("p1449")


@_trait("f1270")
def f1270(c: Cast) -> None:
    """The skill bonus is written; handing the benefit to an ally is not.

    **`todo` became `dropped` and the old symbol was the claim that the
    action does not exist.** It did not when this was written -- the note
    here read "bluffing for combat advantage is a standard action
    `engine/actions.py` does not offer" -- and `actions._feinting` has
    offered it since: a standard action, one entry per adjacent enemy,
    once per encounter on `Powers.charges`, the check against the
    target's **passive** Insight. `f946` is the sibling written off it,
    and its own note says this row "names the same absence from the other
    side"; that absence is closed, so `actions.bluff()` would never have
    gone green and nothing would have said why.

    The +2 is an ordinary `skill:bluff` modifier, so it is read by the
    feint, by the hide check's opposition and by anything else that rolls
    the skill. `kind="feat"` is the word the card prints.

    **Both of those landed, and they turned out to be one key and one
    printed action.** The note here read: *"the feint lays its advantage
    with `on=actor` inside `actions.execute` and nothing reaches in, so
    'instead of for yourself' has no channel... And the card's second use,
    bluffing to create a diversion and hide, is not an action at all."*
    Both halves were exactly right about the state.

    What it got wrong was "two symbols because either could land without
    the other". The printed sentence is **one** sentence covering two
    actions, so the beneficiary is one key -- `actions.BLUFF_FOR_ALLY`,
    holding the printed radius -- read by both the feint's execute branch
    and the diversion's.

    And the second half was not a missing channel at all: **CREATE A
    DIVERSION TO HIDE is a printed action the engine did not offer**, read
    off the Bluff skill entry beside the feint. A standard action, once per
    encounter, one Bluff check opposing every watcher's passive Insight at
    once, then a Stealth check against the passive Perception of whoever
    was fooled. `actions._diverting` is that, and it is a general rules gap
    rather than anything this card needed -- any creature may do it.

    `actions._hiding` is deliberately untouched: it gates on superior cover
    or total concealment, which is the printed requirement for *becoming*
    hidden, and the diversion is the printed route that needs neither. The
    gate on the new action is being **seen**, which is the opposite
    condition.

    **"An ally who has this feat" is read as "an ally carrying the same
    key"**, not as a ref. The engine must not name a feat, and it does not
    have to: the card's own eligibility test is "holds the thing that
    grants this".

    Neither of them is the ally pool. "An ally who has this feat and is
    within 5 squares" is `c.feat(c.ref, on=friend)` and
    `distance_between`, which `_fellowship` above already counts that way,
    and the engine takes an ally's eid for the result --
    `c.grants_advantage(on=foe, to=<eid>)`. The old note was right about
    that half and it is still the half that is not missing.

    The silent signalling clause is left in words: it has no combat
    meaning, and `narrative=` would claim the whole row plays.
    """
    c.bonus("skill:bluff", 2, on=c.me, until=When.ENCOUNTER, kind="feat")
    # *"...for one ally who has this feat and is within 5 squares of you,
    # instead of for yourself."* The 5 is the printed radius and lives in
    # the value, so the engine reads a distance rather than carrying one.
    # Untyped and not a `kind=`: it is a permission, not a bonus to
    # anything, and giving it a type would make two holders of the same
    # feat collide under the non-stacking rule.
    c.bonus(BLUFF_FOR_ALLY, 5, on=c.me, until=When.ENCOUNTER)


# -- the exotic weapon chains -----------------------------------------------
#
# All three weapons are in the table -- `w3623`, `w3662`, `w3663`, each
# superior and priced -- so the printed Requirement is carried as a
# `requires=` gate **and** as `requires_text`, which is what
# `assassin/level_0.py` settled under #236. This comment used to say the
# opposite; see the module docstring for the measurement.


@_trait("f1252", proficiency=("w3623",))
def f1252(c: Cast) -> None:
    """The proficiency lands: the weapon table carries this one and
    `chargen` deals it. What is left is the four sentences that make it a
    *double* weapon -- two ends, two groups, two properties -- and a
    `Weapon` has one of each.

    **Re-pointed to `c.as_double_weapon()`, because the ETL symbol it
    carried is satisfied.** `weapon.secondary_of` exists and is filled
    for 11 rows, each printed double's off-hand end is its own `weapon`
    row with `priced=0`, and `build.py:2528` writes the link -- so this
    row was parked on a symbol that had already landed. The paragraph
    below had the direction right and the symbol one layer off. `f951`
    prints the same sentence about a different weapon and shares the new
    symbol, so it moves for both rows or neither. #1587.

    Said here so the next owner does not have to re-measure it:

    * `Weapon.hands` **already carries the word** -- `_HAND_COUNTS` is
      `("two-handed", "one-handed", "double")` and `__post_init__` mirrors
      it into `properties`, so 22 table rows read as double today and
      `c.wielding("double")` answers them. The gap is not a field that
      cannot say it.
    * The table even holds each double's off-hand end, as a row of its
      own with `priced=0`. What nothing does is **deal that end into
      `Gear.held`**: `general_l.f2794` measured exactly this and declares
      only the primary end for that reason.
    * So the owed work is in `Gear`/`chargen`, not on `Weapon`, and the
      printed consequences all follow from it -- a group per end, `stout`
      on the primary, `off-hand` on the secondary.

    And **not half-written from here.** `c.gains_property("double",
    ref="w3623")` would make `holding(..., "double")` true, which is the
    one live reader's first arm -- but it goes through `replace`, so
    `__post_init__` runs with `hands` still `"two-handed"` and the weapon
    ends up carrying two hand-count words at once. A contradictory weapon
    is worse than an unwritten clause, and it would still have one end.

    "Each end deals 2d4" needs nothing: that is `w3623`'s printed damage
    already."""
    c.as_double_weapon(
        "w3623", damage="2d4", group="light blade",
        primary=frozenset({"stout"}),
        secondary=frozenset({"off-hand"}),
    )



_swap("f1253", "f1253b", Swap(3, ENCOUNTER))


@power("f1253b", level=1, cls="", usage=ENCOUNTER, action=STANDARD,
       reach=Melee(1), target=ONE_CREATURE, keywords=MARTIAL_WEAPON,
       attack=Attack(Ability.DEX, vs=REF),
       requires=_wielding("w3623"),
       requires_text="must be wielding a spiked chain")
def f1253b(c: Cast) -> None:
    """The 11th and 21st steps are paragon and out of scope."""
    if c.strike():
        c.damage(c.w(), c.dex_mod)
        c.slide(2)
        c.prone()


_swap("f1254", "f1254b", Swap(6, utility=True))


@power("f1254b", level=1, cls="", usage=DAILY, action=MINOR, reach=PERSONAL,
       target=SELF, keywords=[Keyword.MARTIAL, Keyword.STANCE, Keyword.WEAPON],
       requires=_wielding("w3623"),
       requires_text="must be wielding a spiked chain")
def f1254b(c: Cast) -> None:
    """"You threaten all squares within your reach" is `c.threatens`,
    which raises the ring an opportunity window is opened from. Two
    squares is a spiked chain's reach; at adjacency the sentence would
    be saying nothing, which is why the card is printed for this
    weapon."""
    c.stance(on=c.me, label=c.ref)
    c.threatens(2, on=c.me, until=When.STANCE)


_swap("f1255", "f1255b", Swap(9, DAILY))


@power("f1255b", level=1, cls="", usage=DAILY, action=STANDARD,
       reach=Melee(1), target=ONE_CREATURE, keywords=MARTIAL_WEAPON,
       attack=Attack(Ability.DEX, vs=REF),
       requires=_wielding("w3623"),
       requires_text="must be wielding a spiked chain",
       )
def f1255b(c: Cast) -> None:
    """The grab lands on a hit and on a miss; only the damage differs.
    The sustained half is a named hold beside the grab rather than the
    grab itself, because only an effect carries a Sustain and its
    payout -- the same shape `p13793` uses.

    **Sliding the grabbed creature as a minor action lands now**, and the
    note under it had already worked out how: a word whose victim is
    *derivable* needs none of the carrier's three slots, which is how
    `pull_grabbed` works, "a slide rather than a pull, since a pull must
    end nearer the grabber and the card names no direction". That is
    exactly `slide_grabbed`, and the word and its reader landed together in
    `actions.py` as `drivers.granted_words` requires. `#1305`.

    **The shared symbol was the thing to undo first.** It read
    `actions.granted_target` and claimed "one gap across four rows" -- this
    one, `f3249`, `i3569p1` and `p1471`. Reading the four cards, it is four
    different gaps: two want a granted word with a derivable victim (this
    row's off the grab, `p1471`'s off `Relation.SUBJECT_OF`), `f3249` wants
    a *destination filter* on a `shift` of its own holder, and `i3569p1`
    wants an opportunity action triggered by a creature falling prone in a
    zone. Those last two are untouched by what landed and keep their own
    markers.

    `on=c.me` on the grant is not optional: `c.grant_action` follows
    `c.target`, so a bare call hands the licence to the grabbed creature.
    """
    victim = c.target
    if victim is None:
        return
    if c.strike():
        c.damage(c.w(), c.dex_mod)
    else:
        c.half_damage(c.w(), c.dex_mod)
    c.grab(on=victim)
    c.penalty("escape", 2, on=victim)
    hold = c.effect(f"{c.ref} grab", until=When.SUSTAIN, on=victim,
                    sustain=MINOR)
    c.on_sustain(hold, lambda: c.damage(c.w(), on=victim))
    # *"Until the target is no longer grabbed, you can slide the target 1
    # square as a minor action."* Hung on this hold's own ending, which is
    # what the printed duration says: the grab and the licence stop
    # together.
    licence = c.grant_action(
        "slide_grabbed", MINOR, on=c.me, until=When.ENCOUNTER,
    )
    if licence is not None and hold is not None:
        hold.on_end.append(
            lambda: c.world.effects.end(licence, "the grab ended")
        )


@_trait("f1277", proficiency=("w3662",))
def f1277(c: Cast) -> None:
    """Two of the three rewrites land. The proficiency always did.

    **The old note called this exactly right and is why the marker is
    precise now.** It said the clauses "are three different rewrites rather
    than one: the range (`Weapon.ranged`), the high crit property
    (`Weapon.properties`), and re-filing the weapon so a class feature and
    a group-gated power will take it (`Weapon.group`) ... a marker naming
    only the first would go quiet the day a range verb landed and two
    clauses would still be gone."

    A range verb has landed. So has the property one -- `c.gains_property`
    was promoted out of `feats.general_s` a while ago and nothing re-read
    these rows against it. `"high crit"` is a property with a live reader,
    `Cast._high_crit`, so that clause is not merely written but consulted.

The third has landed too: `c.weapon_group` re-files the
    weapon, which is the field that had no writer.

    **Two words, and only one of them can be the group.** The card names
    the powers that take a crossbow *or* a sling, so the first becomes the
    group and the second is laid as a property -- which costs nothing,
    because `query.holding` asks `what in w.properties or w.group == what`
    and answers to either. The weapon also keeps its own word, since
    `c.weapon_group` carries the old group across as a property for exactly
    this reason: measured, `holding("blowgun")` and `holding("crossbow")`
    both return it afterwards where only the first did before.

    **The "if you are a rogue" half is not enforced**, which is
    `c.as_implement`'s call on the identical sentence shape and its
    reasoning: nothing in `query` answers what class a creature is. The
    exposure is narrower than it sounds -- the clause only bites on a row
    that is group-gated in the first place -- but it is wider than print
    for a non-rogue holding a crossbow-gated power, and that is said here
    rather than left for somebody to find.

    The free-action reload is still not marked: nothing in the engine makes
    this weapon cost an action to load, so there is no cost to remove."""
    me = c.me
    c.weapon_range(ranged=(10, 20), ref="w3662", on=me)
    c.gains_property("high crit", ref="w3662", on=me)
    c.weapon_group("crossbow", ref="w3662", on=me)
    c.gains_property("sling", ref="w3662", on=me)


_swap("f1276", "f1276b", Swap(3, ENCOUNTER))


@power("f1276b", level=1, cls="", usage=ENCOUNTER, action=STANDARD,
       reach=Ranged(10, by_weapon=True), target=ONE_CREATURE, keywords=WEAPON,
       attack=Attack(Ability.DEX, vs=REF),
       requires=_wielding("w3662"),
       requires_text="must be wielding a blowgun")
def f1276b(c: Cast) -> None:
    """The Special line -- staying hidden on a miss -- is already true:
    nothing in `resolve` gives a hidden attacker away, so there is no
    revealing for the card to undo. The tier steps are out of scope."""
    if c.strike():
        c.damage(c.w(2), c.dex_mod)
        c.dazed()


_swap("f1278", "f1278b", Swap(6, utility=True))


@power("f1278b", level=1, cls="", usage=ENCOUNTER, action=MINOR,
       reach=PERSONAL, target=SELF,
       requires=_wielding("w3662"),
       requires_text="must be wielding a blowgun")
def f1278b(c: Cast) -> None:
    """"Your next attack" is `once=True` on both halves, so the pair is
    spent together on one swing rather than standing for the round.
    `dice=` is how a bonus carries `+1[W]` instead of a number."""
    me = c.me
    c.bonus("attack", 2, on=me, until=When.EONT, once=True)
    c.bonus("damage", 0, dice=c.w(), on=me, until=When.EONT, once=True)


_swap("f1279", "f1279b", Swap(9, DAILY))


@power("f1279b", level=1, cls="", usage=DAILY, action=STANDARD,
       reach=Ranged(10, by_weapon=True), target=ONE_CREATURE, keywords=WEAPON,
       attack=Attack(Ability.DEX, vs=AC),
       requires=_wielding("w3662"),
       requires_text="must be wielding a blowgun")
def f1279b(c: Cast) -> None:
    """The Aftereffect is `Effect.on_end`: the stun expires at the end of
    your next turn and the daze is laid as it goes. A second `c.dazed`
    written beside the stun would run at once and overlap it."""
    victim = c.target
    if victim is None:
        return
    if c.strike():
        c.damage(c.w(2), c.dex_mod)
        held = c.stunned(until=When.EONT)
        if held is not None:
            held.on_end.append(
                lambda: c.dazed(until=When.SAVE_ENDS, on=victim)
            )
    else:
        c.half_damage(c.w(2), c.dex_mod)
        c.dazed(until=When.SAVE_ENDS)


@_trait("f1288", usage=AT_WILL, proficiency=("w3663",))
def f1288(c: Cast) -> None:
    """The proficiency lands and the penalty hangs on the grab being made
    while that weapon is in hand -- `RelationSet` is the only event that
    names both ends of a grab.

    **"With two hands" is a fact about this weapon, and `c.two_handed()`
    was a marker for a question already answerable.** The old note said the
    clause "turns on the grip and not on the weapon". For `w3663` it is the
    weapon: `game.db` records it `hands = 'two-handed'`, and
    `Weapon.__post_init__` writes that word into `properties` as well --
    deliberately, so a row gets one answer whichever field it reads --
    which is the field `Weapon.two_handed` asks. So holding it *is* using
    it with both hands, and `f650b` already reads the property this way.
    It is asked rather than assumed, so the clause follows the weapon
    rather than a constant.

    **The grab is read, not sustained.** This module's own rule is that
    "each turn you maintain the grab" is a sustained effect -- and that is
    the rule for the rows that *make* the grab and pay for keeping it
    (`f1291b` lays one). This feat makes no grab and may not add a sustain
    cost to somebody else's, so what it needs is the standing record, which
    is the `GRABBED_BY` relation `c.grabbing` reads. A gate consulted at
    the moment of the swing is therefore true exactly while the grab is
    still held, which is what maintaining it comes to.

    `c.gains_advantage` rather than `c.grants_advantage`: the printed
    sentence is "**you** have combat advantage against the target you are
    grabbing", and the set it is about is whatever this character happens
    to be holding at the time, which is not knowable when the trait arms.

    One narrowing is not sayable and is **wider than print by nothing that
    can happen**: the context carries `attacker`, `target` and `power`, so
    "for the purpose of attacking again with the garrote" cannot be asked
    of the weapon. It does not need to be -- `w3663` takes both hands, so
    nothing else is in them, and every weapon attack made while the gate
    holds is made with it.

    The light-blade clause lands now. It re-files the weapon's group so
    `cf:rogue-scoundrel-f4` and the rogue's group-gated rows take it, which
    is `c.weapon_group` -- and **not** `c.counts_as(satisfies=, holding=)`,
    which waives a printed weapon *Requirement* read by `wielding`, where
    what this card buys is what `Weapon.is_light_blade` answers. That
    reader is literally `self.group == "light blade"`, so the group is the
    only field that can say it.

    The weapon keeps its own word too: `c.weapon_group` carries the old
    group across as a property, so a row asking for either answers.

    **The "if you are a rogue" half is not enforced**, for the reason
    `c.as_implement` gives on the identical sentence shape -- nothing in
    `query` answers a creature's class. `f1277` is the sibling with the
    same clause and the same caveat."""
    me = c.me
    c.weapon_group("light blade", ref="w3663", on=me)

    def garrote_in_both_hands() -> bool:
        return any(w.ref == "w3663" and w.two_handed for w in c.held(on=me))

    def seized(ev: Any) -> None:
        if ev.kind_ is not Relation.GRABBED_BY or ev.source != me:
            return
        if any(w.ref == "w3663" for w in c.held(on=me)):
            c.penalty("escape", 2, on=ev.target, until=When.ENCOUNTER)

    def still_holding_it(ctx: dict[str, Any]) -> bool:
        return ctx.get("target") in c.grabbing() and garrote_in_both_hands()

    c.watch(RelationSet, seized, until=When.ENCOUNTER, on=me)
    c.gains_advantage(still_holding_it, until=When.ENCOUNTER, on=me)


_swap("f1289", "f1289b", Swap(3, ENCOUNTER))


@power("f1289b", level=1, cls="", usage=ENCOUNTER, action=STANDARD,
       reach=Melee(1), target=ONE_CREATURE, keywords=WEAPON,
       attack=Attack(Ability.STR, vs=REF),
       requires=_wielding("w3663"),
       requires_text="must be wielding a garrote, against a creature you have "
                     "combat advantage against")
def f1289b(c: Cast) -> None:
    """"Choose Strength or Dexterity when you take this power" is a build
    choice nothing records, so it is taken as Strength -- one of the two,
    which is what choosing comes to."""
    if c.strike():
        c.damage(c.w(2), c.str_mod)
        c.dazed()
        c.grab()


_swap("f1290", "f1290b", Swap(6, utility=True))


@power("f1290b", level=1, cls="", usage=ENCOUNTER,
       action=ActionType.IMMEDIATE_INTERRUPT, reach=PERSONAL, target=NO_TARGET,
       keywords=WEAPON, requires=_wielding("w3663"),
                        requires_text="must be wielding a garrote",
       trigger="you are attacked while grabbing a creature",
       on=Trigger(AttackDeclared, targets_me, "an enemy attacks you"))
def f1290b(c: Cast) -> None:
    """"The creature you are grabbing becomes the attack's target" is
    `c.redirect`, which is what an interrupt may do to an attack it is
    answering. The grabbed creature is excluded when it is the attacker,
    which is the printed exception."""
    attacker = getattr(c.trigger, "attacker", None)
    shield = [v for v in c.grabbing() if v != attacker]
    if shield:
        c.redirect(to=shield[0])


_swap("f1291", "f1291b", Swap(9, DAILY))


@power("f1291b", level=1, cls="", usage=DAILY, action=STANDARD,
       reach=Melee(1), target=ONE_CREATURE,
       keywords=[Keyword.RELIABLE, Keyword.WEAPON],
       attack=Attack(Ability.STR, vs=REF),
       requires=_wielding("w3663"),
       requires_text="must be wielding a garrote, against a creature you have "
                     "combat advantage against")
def f1291b(c: Cast) -> None:
    """Two failed saving throws in sequence, which is `escalate` nested
    once: the daze replaces itself with a stun, and the stun with
    unconsciousness. The maintained-grab damage is the same sustained
    hold f1255b uses. Strength is taken for the same reason as f1289b.

    Each step ends the one before it, which the card prints as "instead
    of". Left standing, the lighter condition is invisible while the
    heavier one is on and then outlives it -- a target that saves
    against the stun is still dazed, off a line that said it would not
    be.
    """
    victim = c.target
    if victim is None:
        return

    def worse(eff: Effect) -> None:
        c.end_effect(eff)
        c.condition(Condition.UNCONSCIOUS, until=When.SAVE_ENDS, on=eff.owner)

    def stun(eff: Effect) -> None:
        c.end_effect(eff)
        c.condition(Condition.STUNNED, until=When.SAVE_ENDS, on=eff.owner,
                    escalate=worse)

    if not c.strike():
        return
    c.damage(c.w(2), c.str_mod)
    c.condition(Condition.DAZED, until=When.SAVE_ENDS, escalate=stun)
    c.grab(on=victim)
    hold = c.effect(f"{c.ref} grab", until=When.SUSTAIN, on=victim,
                    sustain=MINOR)
    c.on_sustain(hold, lambda: c.flat(c.str_mod, on=victim))


# -- the prey chain ---------------------------------------------------------


@power("f1280", level=1, cls="", usage=ENCOUNTER, action=MINOR,
       reach=Ranged(20), target=ONE_CREATURE)
def f1280(c: Cast) -> None:
    """The prey is carried as the quarry relation, which is the one thing
    on the board that means "the creature this character has singled
    out" -- and it is what `c.is_quarry` asks, so the three cards below
    that target "one creature that is your prey" have something to read.
    `c.quarry` lays the relation and nothing else, so the ranger's own
    damage rider does not come with it.

    The bonuses run to the end of your next turn as printed; the prey
    itself stands for the encounter, which is the longest of the three
    printed endings. The skill training is not a fight.
    """
    foe = c.target
    if foe is None:
        return
    c.quarry(on=foe, until=When.ENCOUNTER)
    for what in ("attack", "damage"):
        c.bonus(
            what, 2, on=c.me, until=When.EONT,
            when=lambda ctx, foe=foe: ctx.get("target") == foe,
        )


_swap("f1281", "f1281b", Swap(3, ENCOUNTER))


def _at_will_attack(c: Cast, *, melee: bool = True, ranged: bool = True) -> str:
    """One of the character's own at-will attack powers, chosen now.

    "Use a melee or ranged at-will attack power" is a choice among rows
    the character already has, and `c.borrowed_rows` filters exactly the
    way the printed line does -- an at-will, a standard action, carrying
    an attack. It takes one range at a time, so both are asked for and
    joined here; a card naming only one range passes the other as False.
    """
    options: list[str] = []
    if melee:
        options += c.borrowed_rows(c.me, melee=True)
    if ranged:
        options += c.borrowed_rows(c.me, melee=False)
    if not options:
        return ""
    return c.choose(options, "which at-will attack to use") or options[0]


def _extra_dice_of(c: Cast, chosen: str, how_many: int) -> None:
    """*"+N dice of damage"* -- N more of the dice the BORROWED row rolls.

    Three cards print this beside a `[W]` alternative and it was held for
    years on `c.damage_of(ref)`, on the ground that a row's damage
    expression cannot be read from outside it. **The first half of that is
    still true and the conclusion was wrong.** `REGISTRY[chosen].damage_of(0)`
    really is `None` for all 362 rows these cards can choose -- header
    damage is the monster convention and a class power rolls in its body --
    but the roll is readable *as it happens*: `resolve.deal_damage` hangs
    the `Roll` on the announcement as a plain attribute, carrying
    `expr='2d8'` and the faces it came up with.

    The old note enumerated `DamageRolled`'s **declared fields** --
    `amount`, `dtype`, `detail`, `dtypes` -- and concluded nothing could
    read the face. `roll` and `ctx` and `credit` are attributes rather than
    fields, deliberately (`#703`: a field would reach `wire()` and move 290
    fixture lines), so a list of fields is not a list of what an event
    carries. That is the same trap `SavingThrow`'s twelve-field list set.

    `Window.BEFORE`, so the addition lands before the total is read, and
    `once=True` because the card gives it to one attack. Scoped to
    `detail == chosen`: the borrowed row's own blow and not a rider some
    other feat pays on the same turn.
    """
    me = c.me

    def one_more(ev: Any) -> None:
        if ev.source != me or ev.detail != chosen:
            return
        roll = getattr(ev, "roll", None)
        faces = re.search(r"d(\d+)", getattr(roll, "expr", "") or "")
        if faces is None:
            # A power that rolled no dice at all -- a flat payout -- has no
            # die to add one of. Nothing rather than a guessed figure, which
            # is what `f1287b`'s invented `2d6` was.
            return
        ev.amount += c.world.rng.roll(
            f"{how_many}d{faces.group(1)}").total

    c.watch(DamageRolled, one_more, until=When.EOT, on=me,
            window=Window.BEFORE, once=True, label=c.ref)


@power("f1281b", level=1, cls="", usage=ENCOUNTER, action=STANDARD,
       reach=Melee(1), target=ONE_CREATURE, keywords=[Keyword.RATTLING])
def f1281b(c: Cast) -> None:
    """"Use a melee or ranged at-will attack power on the target" is
    `c.use_power` over a row the character already has;
    `_at_will_attack` is the choice, and it asks for both ranges because
    the card offers both.

    The extra [W] is laid **before** the borrowed row runs and spent by
    the first damage roll, so it needs no answer to "did it hit" -- if
    the attack missed there is no roll to spend it on.

    **"+1 die of damage if it is a nonweapon attack" is written now, and
    the old hold was half right.** Its measurement stands and is worth
    keeping: over the 362 rows these cards can choose from -- `c.borrowed_rows`:
    a class row, at-will, standard action, carrying an attack -- **0 carry
    header damage**, because header damage is the monster convention and a
    class power rolls its dice in its own body. So
    `REGISTRY[chosen].damage_of(0)` is `None` for every row that could be
    picked and the before-the-roll route really is closed.

    **Where it went wrong was the second half.** It said `DamageRolled`
    "carries `amount`, `dtype`, `detail` and `dtypes` and no dice
    expression, so nothing can read the face at any moment" -- a list of
    the event's **declared fields**. `resolve.deal_damage` hangs the `Roll`
    on the announcement as a plain *attribute*, carrying `expr` and the
    faces, precisely so it does **not** reach `wire()` (`#703`). So the
    face is readable during the roll, which is what `_extra_dice_of` above
    does. A field list is not a list of what an event carries -- the same
    trap `SavingThrow`'s twelve named fields set.

    `f2408` used to be cited here as the same hold and is not any more:
    `c.as_though_hit_by` was written for it, and that verb runs the named
    row's body with its attack forced to land -- the *whole* of its
    damage, once. "N extra dice of it" is a different question and this
    one is still open."""
    chosen = _at_will_attack(c)
    if not chosen:
        return
    # **The card's "or", read off the borrowed row.** `1[W]` when it is a
    # weapon attack and one more of its own dice when it is not -- two
    # branches of one printed sentence, so exactly one is laid.
    if Keyword.WEAPON in get(chosen).keywords:
        c.bonus("damage", 0, dice=c.w(), on=c.me, until=When.EOT, once=True)
    else:
        _extra_dice_of(c, chosen, 1)
    c.use_power(chosen, on=c.target)


_swap("f1282", "f1282b", Swap(6, utility=True))


_F1282B = "you are flanked, or your prey gains combat advantage against you"


def _f1282b_triggered(world: World, me: int) -> list[int]:
    """Which enemies have just set this card off, by the two printed routes.

    Clause one is geometry: *"you are flanked"*, which is every enemy
    `query.flanked_by` names -- plural on purpose, since a flank takes two
    and the Effect pays against *"those who triggered this power"* rather
    than against one creature.

    Clause two is narrower than clause one and not a subset of it: the prey
    gaining combat advantage **by any route**, which is
    `query.has_combat_advantage` and nothing else. Asked only of the quarry,
    because the card asks only about the quarry -- an ordinary enemy that
    has combat advantage some other way has not triggered anything, and
    reading the wider question for everybody would hand the character a
    blanket denial the card does not print.

    `Relation.QUARRY_OF` rather than `c.is_quarry`, because a Trigger
    predicate is handed `(world, me, event)` and has no `Cast` to ask --
    f1280 lays that relation and this reads the same side of it.
    """
    out: list[int] = []
    for foe in enemies(world, me):
        if flanked_by(world, me, foe) or (
            world.relations.holds(Relation.QUARRY_OF, me, foe)
            and has_combat_advantage(world, foe, me)
        ):
            out.append(foe)
    return out


def _f1282b_window(world: World, me: int, _ev: Any) -> bool:
    """The printed Trigger, asked of the board rather than of the event.

    Both printed clauses are **states**, so the predicate reads the state
    and the event only says when to look. That is why the same function
    serves all three declared windows.
    """
    return bool(_f1282b_triggered(world, me))


@power("f1282b", level=1, cls="", usage=ENCOUNTER, action=FREE,
       reach=PERSONAL, target=NO_TARGET, trigger=_F1282B,
       on=(Trigger(MoveEnd, _f1282b_window, _F1282B),
           Trigger(ConditionApplied, _f1282b_window, _F1282B),
           Trigger(ConditionEnded, _f1282b_window, _F1282B)))
def f1282b(c: Cast) -> None:
    """**Re-marked as written. The old note said the card had no window to
    open in and that was the wrong reading of a true observation.**

    What it got right: being flanked is standing geometry, and nothing
    emits a "you are now flanked" event. What it got wrong: a `Trigger`
    does not need one. `Trigger(event, predicate, text)` splits exactly
    this way -- the event class says *when to look* and the predicate says
    *what to look for* -- so a state becomes a window the moment something
    that can change it is announced. `m5854a4` and `m983a3` have both read
    `query.flanked_by` out of a movement event since they were written.

    **And `on=` takes a sequence**, which is the other half of why this is
    sayable: `Power.triggers` normalises one Trigger or several, so a
    printed line naming two things is two windows rather than a choice
    between them. All three here share one predicate, because both printed
    clauses are states:

    * `MoveEnd` -- somebody finished a move. The flank being established is
      this, nearly always, and so is the prey stepping somewhere it gains
      combat advantage from. Not `MoveStart` and not `Moved`: the question
      is about the square arrived in, which is the same argument `m983a3`
      records.
    * `ConditionApplied` -- the prey gaining combat advantage without
      anybody moving, which is the second clause's real content. A condition
      landing on *me* is what does it: `query.grants_ca` answers off the
      conditions standing on the creature, so prone, dazed or blinded hands
      every enemy the advantage at once and the prey is among them.
    * `ConditionEnded` -- a flanker that was furniture becoming a flanker.
      `flanked_by` requires `can_act` of **both** squares, so a stunned
      enemy in the far square is not a flank until the stun ends, and that
      moment is a move nobody made.

    The Effect is two sentences and both are narrow rather than blanket.
    `c.no_advantage(when=)` is handed the attacking pair, which is the
    printed *"to those who triggered this power"* -- the wider bare call
    would deny combat advantage to the whole board. `c.grants_advantage`
    defaults to `to="me"`, so the second sentence is one call once the prey
    is known to be in that set.

    `on=c.me` on both, because this row is `target=NO_TARGET` and a bare
    call in one of those acts on nobody at all.
    """
    me = c.me
    who = set(_f1282b_triggered(c.world, me))
    if not who:
        return
    c.no_advantage(
        on=me, until=When.EONT,
        when=lambda ctx: ctx.get("attacker") in who,
    )
    prey = next((foe for foe in sorted(who) if c.is_quarry(on=foe)), None)
    if prey is not None:
        c.grants_advantage(on=prey, until=When.EONT)


_swap("f1283", "f1283b", Swap(9, DAILY))


@power("f1283b", level=1, cls="", usage=DAILY, action=STANDARD,
       reach=Melee(1), target=ONE_CREATURE, keywords=[Keyword.RELIABLE])
def f1283b(c: Cast) -> None:
    """Same shape as f1281b, one tier up, plus a daze on a hit.

    `c.use_power` leaves the borrowed row's last attack in `c.result`,
    so `c.landed` below it is the printed "if the attack hits" -- there
    is no other way to ask, because the attack was rolled in the other
    row's own `Cast`."""
    chosen = _at_will_attack(c)
    if not chosen:
        return
    if Keyword.WEAPON in get(chosen).keywords:
        c.bonus("damage", 0, dice=c.w(2), on=c.me, until=When.EOT, once=True)
    else:
        _extra_dice_of(c, chosen, 2)
    c.use_power(chosen, on=c.target)
    if c.landed:
        c.dazed(until=When.SAVE_ENDS)


_swap("f1285", "f1285b", Swap(3, ENCOUNTER))


@power("f1285b", level=1, cls="", usage=ENCOUNTER,
       action=ActionType.IMMEDIATE_INTERRUPT, reach=Melee(1),
       target=ONE_CREATURE, keywords=[Keyword.RATTLING, Keyword.WEAPON],
       trigger="you or an ally is attacked",
       on=Trigger(AttackDeclared,
                  lambda w, me, ev: ev.target == me or ev.target in allies(w, me),
                  "you or an ally is attacked"),
       )
def f1285b(c: Cast) -> None:
    """The trigger is declared -- an attack on anyone on my side, which
    is what "you or an ally" is -- and `c.use_power` is the Effect.

    "Target: the attacking creature" is read off `c.trigger`, not off
    `c.target`: an immediate action is aimed at whoever set it off, and
    the header's own targeting knows nothing about that."""
    attacker = getattr(c.trigger, "attacker", None)
    if attacker is None:
        return
    chosen = _at_will_attack(c)
    if chosen:
        c.use_power(chosen, on=attacker)


_swap("f1286", "f1286b", Swap(6, utility=True))


@power("f1286b", level=1, cls="", usage=ENCOUNTER, action=MINOR,
       reach=Ranged(20), target=ONE_CREATURE)
def f1286b(c: Cast) -> None:
    """"Ranged sight" has no `Range` kind, so it is written as 20 -- past
    anything the boards are.

    The widened critical range is narrowed to this one creature with a
    `when=`, because the attack context carries the target and a bare
    `crit_range` bonus would widen every swing of the round.
    """
    foe = c.target
    if foe is None:
        return
    c.grants_advantage(on=foe, until=When.EONT, to="me")
    c.bonus(
        "crit_range", 1, on=c.me, until=When.EONT,
        when=lambda ctx, foe=foe: ctx.get("target") == foe,
    )


_swap("f1287", "f1287b", Swap(9, DAILY))


@power("f1287b", level=1, cls="", usage=DAILY, action=STANDARD,
       reach=Melee(1), target=ONE_CREATURE, keywords=[Keyword.RELIABLE])
def f1287b(c: Cast) -> None:
    """Same shape as f1281b, against a creature that cannot sense you --
    which is `c.is_hidden(from_=...)`, the engine's only reading of "does
    not know where you are".

    **The invented die is gone.** This row used to lay a flat `2d6`, and
    its own note said so at length: the card has no weapon branch at all --
    *"you deal 2 extra dice of damage"* and nothing else -- so `2d6` had no
    printed authority and was there to keep a daily from paying nothing.
    That note asked whoever landed the facility to replace it rather than
    check it, and this is that: two dice of **the borrowed row's own**
    size, read off the roll by `_extra_dice_of`.

    No weapon branch here, unlike `f1281b` and `f1283b`, because the card
    prints no alternative -- so the dice are the chosen row's whether it
    swings a weapon or not."""
    if not c.is_hidden(from_=c.target):
        return
    chosen = _at_will_attack(c)
    if not chosen:
        return
    _extra_dice_of(c, chosen, 2)
    c.use_power(chosen, on=c.target)


# -- the poison chain -------------------------------------------------------


_swap("f1293", "f1293b", Swap(3, ENCOUNTER))


@power("f1293b", level=1, cls="", usage=ENCOUNTER, action=STANDARD,
       reach=Melee(1), target=ONE_CREATURE, keywords=[Keyword.POISON])
def f1293b(c: Cast) -> None:
    """Runs an at-will attack power and rewrites the type it deals.

    `c.deals` is the rewrite: it is an override rather than an addition,
    which is what "change that damage type to poison" says, and it is
    held only to the end of this turn because the card changes one
    attack and not the fight. "If you deal typed damage" is the
    player's option, so it is `c.may`.

    The ongoing damage waits on `c.landed`, which `c.use_power` fills in
    from the borrowed row's own attack."""
    chosen = _at_will_attack(c)
    if not chosen:
        return
    if c.may("change the damage type to poison", who=c.me):
        c.deals(DamageType.POISON, until=When.EOT, on=c.me)
    c.use_power(chosen, on=c.target)
    if c.landed:
        c.ongoing(5, DamageType.POISON)


_swap("f1294", "f1294b", Swap(6, utility=True))


@power("f1294b", level=1, cls="", usage=ENCOUNTER, action=FREE,
       reach=PERSONAL, target=NO_TARGET, keywords=[Keyword.POISON],
       trigger="you miss with a poison attack",
       on=Trigger(Miss, lambda w, me, ev: (
           ev.attacker == me
           and (p := get(ev.power)) is not None
           and Keyword.POISON in p.keywords
       ), "you miss with a poison attack"))
def f1294b(c: Cast) -> None:
    """`Miss` carries the live `AttackResult` as a plain attribute, which
    is what `c.reroll_attack` reads -- so the reroll lands on the roll
    being answered rather than on the next one.

    The printed trigger is "the poison keyword **or** a poison effect";
    only the keyword is a thing a power declares, and a row whose poison
    is an untyped effect is the same power with the keyword left off.
    """
    c.reroll_attack()


_swap("f1295", "f1295b", Swap(9, DAILY))


@power("f1295b", level=1, cls="", usage=DAILY, action=STANDARD,
       reach=Melee(1), target=ONE_CREATURE, keywords=[Keyword.POISON])
def f1295b(c: Cast) -> None:
    """Same shape as f1293b, and it pays out on a miss as well, which is
    why the two branches are written rather than one guarded block.

    **The two aftereffects are written.** They were dropped on the
    reading that `escalate` only grows a condition a row already applied
    -- but `Effect.escalate` is a field on every effect, not only on one
    carrying a condition, and `durations.save` runs it on any failed
    save. A modifier is an effect, so the penalty this row lays can carry
    its own worsening; `c.penalty` takes no `escalate=` keyword, so it is
    set on the hold that comes back, which is how f1279b reaches
    `on_end` two rows up.

    **"Save ends both" is one hold now, and it was two.** The penalty and
    the burn were laid as separate save-ends effects, so the victim rolled
    twice against one printed sentence -- the thing `Effects.pin` exists
    to prevent and the reason this row sat in
    `drivers.one_save_ends_both`'s waiver list. The burn is laid first and
    the penalty is pinned onto it with `c.penalty(onto=)`.

    **"Blinded *instead of* taking the penalty" is why the waiver was
    there**, and it is what `#1648` built. On a merged hold the row's old
    `c.end_effect(eff)` would have stopped the **burn** too, which is
    strictly worse than the second saving throw it was getting -- so the
    row was deliberately left as two holds until there was a way to take
    one modifier off a hold without ending it. `c.unpin(eff, "attack")`
    is that way, and `c.worsen` adds the blindness to the same hold, so
    one saving throw governs all of it exactly as printed.

    Unlike f1291b's daze-into-stun, where the card prints "instead" and
    the heavier condition swallows the lighter one anyway.

    The printed "Miss: half damage" belongs to the borrowed row's own
    damage roll and is not this row's to halve."""
    chosen = _at_will_attack(c)
    if not chosen:
        return
    if c.may("change the damage type to poison", who=c.me):
        c.deals(DamageType.POISON, until=When.EOT, on=c.me)
    c.use_power(chosen, on=c.target)

    def twice_over(eff: Effect) -> None:
        c.worsen(eff, Condition.WEAKENED)

    def blinded_instead(eff: Effect) -> None:
        # The penalty comes off and the blindness goes on, both on the
        # SAME hold -- so the burn it also carries is untouched and one
        # saving throw still governs everything. `c.end_effect` here would
        # have taken the burn with it.
        c.unpin(eff, "attack")
        c.worsen(eff, Condition.BLINDED)
        eff.escalate = twice_over

    hold = c.ongoing(10 if c.landed else 5, DamageType.POISON)
    if hold is not None:
        c.penalty("attack", 2, onto=hold)
        hold.escalate = blinded_instead


# -- the Associated Powers family -------------------------------------------
#
# One printed shape: a line of preamble, then a clause per named exploit.
# `exploits._riders` is the machine -- a trait arming one `Hit` watcher,
# the clause picked by which power fired -- and every row here with a
# hangable clause uses it. Three things decided which clauses those were.
#
# **"The melee version of this exploit" is askable.** `resolve.attack`
# sets `branch` on the `Hit` as a plain attribute and `Power.reach_of`
# says which range that half printed, so a rider on a melee-or-ranged row
# tells the two apart instead of paying out on both.
#
# **A row's second swing says which it is.** The riposte four of these
# cards ride on is rolled longhand inside its own body, so its `Hit`
# carries the same `power` as the opening attack -- and a rider hung there
# used to pay on both, which is what `c.on_riposte()` named. p653 stamps
# `as_="riposte"` on the counter now and the attack context carries the
# same key (#501), so those clauses are written.
#
# **The damage context does not carry `as_`**, which is the half of it
# that is still not askable: a damage-side gate cannot say which swing it
# is. The one clause that adds to the counter's *damage roll* is laid at
# the counter's own `Hit` instead -- see `_riposte_off_kind`.
#
# **A clause that is not about hitting does not belong on `Hit`.** f1302's
# two writable clauses are about *the target of* the exploit, hit or not,
# so that row is written by hand on `PowerUsed` -- which is announced
# before the body and carries `targets`, both of which suit it.

# `_HELD_FAST` (the four holds f1300's clauses name together) and
# `_NAMED_KINDS` (the four creature types f1298's name together) were here.
# Both had one caller left -- the p1061 clause of each feat -- and both are
# written into p1061's body now (#550), with a copy of the tuple each, for
# the reason every other migration in this file gives: a body cannot reach
# a feat module's privates.


# `_melee_half` was here -- "was this the melee half of a melee-or-ranged
# row", off `Hit.branch` and `Power.reach_of`. Its last caller was
# `_extra_in_surprise`, f1306's clause on p87, which is written into that
# row's body now (#550): a body asks its own `Cast` for the branch through
# `c.ranged`, so the event reader had nowhere left to be read from.


# `_swings` was here -- "who a finished use hit, one entry per swing,
# oldest first", walked back over `world.bus.log` to the `PowerUsed` that
# opened the use. **Both clauses its docstring named as dependents now read
# `PowerResolved.rolls` instead**: `f1304`'s and `f1102`'s clauses on p87
# are written into that row's body (#550), inside `_p87_both_swings`, and
# `#810` measured `ev.rolls` at 2 for that row whether the two swings go
# into one creature or two -- which is the per-swing ordering this reader
# existed to supply. So it lost its last caller in an earlier wave and
# `lint._unreferenced_defs` named it the moment this file was next touched.
#
# Deleted rather than kept: its own docstring argued it should stay because
# "a clause in `general_g` still depends on that ordering", and `general_g`
# holds only a comment about f1102 now. Said at this length because that
# argument is the thing a reader would otherwise restore it on.


# `_surprise_round` was here and **is back**, beside f1306's third clause
# -- an enemy still holding `Condition.SURPRISED` *is* the surprise round,
# which `Encounter.start` lays and the round's end lifts. It was deleted
# when its two callers, f1306's clauses on p2248 and p87, went into those
# bodies (#550) with a copy of the reader each; the card's clause on p2105
# and p4542 is about the swing a charge offers and so cannot leave the
# feat, which gave the reader a caller here again. The encounter's own
# `_surprise` flag is still private and there is still no query for it,
# which is why all three copies exist. It is defined down beside
# `_f1306_setup` rather than up here, so the reader and its one caller
# read together.


# -- the clauses ------------------------------------------------------------


# `_slow_if_open` and `_slide_if_open` were here -- f1297's entries on p917
# and p2248 -- and are written into those two bodies now (#550). `c.ranged`
# replaces `_melee_half` there, because a body asks its own `Cast` for the
# branch rather than reading it off an event, and `c.result.advantage`
# replaces `c.had_advantage(ev)` for the same reason. `_melee_half` is gone
# with the last of them.


# `_is_named_kind` was here -- "is this creature one of the four kinds
# f1298 names" -- and its last caller was `_ally_adds_half_int`, that
# feat's clause on p1061, which is written into p1061's body now (#550).
# The body asks `c.is_kind` over its own copy of the tuple.


# `_temp_hp_off_kind` was here, called only by f1298's entry on p2099,
# which is written into p2099's body now (#550). `_extra_off_kind` was here
# too -- f1298's entry on p87 -- and is written into p87's body now, inside
# that row's swing loop, because p87 announces one `Hit` per swing and a
# clause outside the loop would pay once where the rider paid twice.
#
# `_riposte_off_kind` was the third -- f1298's entry on p653 -- and is
# written into that row's body now, inside the riposte closure, where the
# counter *is* the branch and `as_` is no longer the discriminator.
#
# `_is_named_kind` went with them. This said it stayed because
# `_ally_adds_half_int` read it and "that entry has not migrated because
# p1061 hands out no swing for it to read" -- p1061 grants the swing now,
# so that clause moved too and nothing here is left to ask the question.


# `_ongoing_if_alone` was here, called only by f1299's entry on p992,
# which is written into p992's body now (#550). `lint.py` named it.
#
# `_beast_shifts_if_open` was here as well -- f1297's entry on p4369, and
# the only one of this file's clauses that was in the `used=` window. It is
# written into p4369's body now, **above** that row's adjacency guard,
# which is where `PowerUsed` is: announced before the body, so a use whose
# target line fails still gave the beast its step.


# `_beast_ongoing_instead` was here -- f1299's entry on p4369, in the
# `resolved=` window because the hit is the *beast's* and `clauses` gates
# on `ev.attacker == me`. It is written into p4369's body now (#550), and
# the move is what made its **"instead of" half expressible**: its note
# here said the ongoing damage lands beside the Wisdom modifier it was
# meant to replace, that nothing can take a damage bonus back the way
# `ForcedMove` takes a shove back, and that `c.pre_empt(ref, clause)` was
# the symbol owed. In the body the Wisdom term is simply left out of the
# damage expression, so no verb is owed at all.
#
# `_slow_instead_of_push` was here too -- f1297's entry on p1000, the only
# clause in this family that *replaced* a clause of the row rather than
# adding to it. Out here that needed a one-shot `Window.BEFORE` veto of the
# row's own `ForcedMove`, because by the time a `Hit` rider runs the push
# has already happened. It is written into p1000's body now, where the
# substitution is the other arm of an `if` and there is nothing to cancel.


# Three more clauses about the counter p653 arms -- `_ongoing_on_riposte`
# (f1299), `_riposte_off_kind` (f1298) and `_cow_on_riposte` (f1304) -- were
# here and are written into p653's body now (#550), inside the riposte
# closure. Each of them had to tell the counter from the opening blow by
# reading `as_` off the `Hit`, because p653 rolls both longhand and both
# carry that row's `power`; inside the closure the branch *is* the counter.
#
# `_riposte_off_kind` is the one the move simplified rather than relocated.
# Its damage half could not be gated on `as_` at all -- the damage context
# does not carry it -- so it laid a one-shot damage modifier from a second
# `Hit` watcher closed over a latch. In the body it is `c.flat` on the
# counter's own hit, and the opening blow's "one of the four kinds" is a
# local read taken before the closure is built.


# `_extra_if_held` was here -- f1300's entry on p917 -- and is written into
# p917's body now (#550). `_HELD_FAST` went with `_ally_adds_con`, this
# feat's clause on the swing p1061 hands an ally: that one has moved as
# well, so the tuple has no reader left in this file.


# `_mark_the_hit` was here -- f1304's whole `clauses` leg, on p992 -- and
# is written into p992's body now (#550).


# `_advantage_in_surprise` and `_extra_in_surprise` were here -- f1306's
# entries on p2248 and p87 -- and both are written into those bodies now
# (#550), each with its own copy of `_surprise_round`. The note here said
# the p87 half had **deliberately not** moved, because it was the card's
# last live leg out here and migrating it would leave the trait arming no
# watcher, doing nothing, and reporting silent. That is answered by
# `implemented_in=` instead, which `audit.py` buckets as ELSEWHERE and does
# not fire -- the row is not silent, it is written somewhere else.
#
# `_splash_in_cloud` and `_rattle_in_cloud` were here, f1305's two clauses
# on p992 and p2248. Both are written into those bodies now (#550, #1174),
# each with its own copy of the `_others_in_cloud` reader, so nothing out
# here reads the cloud any more and the helpers went with the clauses.


# -- the rows ---------------------------------------------------------------


@_trait("f1237")
def f1237(c: Cast) -> None:
    """*"`p2104`/`p87`: if you are wielding a spiked chain, you can treat
    it as though you are wielding two melee weapons (the spiked chain is
    considered both your main hand and your off-hand weapon)."*

    **The both-hands clause is written here and not in those rows**,
    which is the one place it can be: both of them carry
    `requires=two_melee`, and a Requirement is read **before** the body
    runs. A split laid inside either body would be laid after the row had
    already been refused.

    `c.split_weapon("w3623")` is that clause exactly: a second `Weapon`
    with a derived ref, so `Gear.melee` holds two entries for one object
    and `Gear.off` and `Gear.two_weapon` -- both `melee[1]`-shaped reads
    off that list -- come out true. The old note said neither could be
    made true by one chain in one pair of hands, and that was the gap.

    **Not `Weapon.double`, which is close enough to be worth telling
    apart.** `f951` and `f1252` want a weapon with two **ends**, each
    with its own die, group and properties; this wants two copies of one
    weapon, one per hand. Both need a second entry in `Gear.melee` and
    they do not want the same thing in it.

    **Finished: the four clauses are written, each in the body of the row
    it names** (#550). What was missing was never a verb, and it was not
    a declaration either.

    * `p971` -- the chain satisfies the Requirement, a move *after* the
      attack, and the striker's dice recoloured necrotic
    * `p2104` and `p87` -- a shift of 1 in any one of three windows
    * `p4541` -- necrotic equal to Strength when the target hits you with
      the granted swing

    **The marker named `c.declare(f1237)` and that could never have come
    true.** `feat.category` for this row is `''` -- no printed brackets --
    so it is never a member of a declare chain, and the convention for an
    unbracketed feat is `c.feat` beside whichever chain feat paid.
    `f1296` and `f1304` are read exactly that way in two of the same four
    bodies, so the pattern was already there to copy. A ref-shaped marker
    on a chain this feat cannot join is a hard False for ever, silent in
    both directions, which is `#581`'s shape.

    *"Four power files this wave does not own"* was the real blocker and
    it is a fact about a **parallel content agent**, not about the tree:
    an agent lints only its own file and must not touch another's. The
    main session owns all four.

    Two readings worth keeping. `p971`'s recolour is gated on the damage
    context's `"power"`, which carries `strikers._pay`'s `detail=label`,
    so it retypes the striker's contribution and leaves the weapon damage
    alone -- `when=` and never `ref=`, which is `f1639`'s recorded trap.
    And the shift is offered in all three printed windows behind one
    latch, because `c.may` is consent rather than a resource test and
    three bare offers would hand out three squares."""
    chain = next((w for w in c.held(on=c.me) if w.ref == "w3623"), None)
    if chain is None:
        return
    c.split_weapon(chain.ref, on=c.me, until=When.ENCOUNTER)



@_trait("f1296", implemented_in=("p87", "p971"))
def f1296(c: Cast) -> None:
    """Both clauses written. The note below is the diagnosis the second
    one was written from, kept because every step of it held; what landed
    is at the end.

    **`p87`'s clause is written into `p87`'s body** (#550) and
    `c.forgo_attack()` is retired with it. That symbol said "nothing
    cancels a swing a row is already in the middle of taking", which was
    a true sentence about the wrong place: out here the row was already
    swinging, and in `p87`'s own body the second swing is a second pass
    round a `for` loop that is simply not taken. A `break` under `c.may`
    is the whole of it, and `Cast.hide`'s docstring settles the re-hide --
    *"it remains hidden if the attack misses"* is true from a power's body
    and false from a `Miss` watch, because `resolve.attack` clears the
    hidden relation **below** the `Hit`/`Miss` emit. Both halves of the
    printed sentence are there: the withdrawal in the swing loop, "miss
    with both" in `_p87_both_swings`, which is where every clause about
    that row's two swings together has to live.

    **The marker that stands is `p971`'s**, and the row still plays
    without it, so this is `dropped=` and no longer `todo=`.

    **Re-pointed off `c.cover_from()`, which was wrong about this row and was
    the last of five hanging on it.** That note read "nothing asks what cover
    a creature has", and `query.cover_between` has been exactly that reader
    all along -- so the symbol arriving would have said nothing here. The
    other four wanted a *writer* narrowed to the attack's shape, which
    landed as `c.cover(when=)` (#644), and `i778x1` wanted attribution,
    which landed as `query.cover_granters`. One name over three unrelated
    questions.

    What is wanted is **a change, not a state**. The card pays out for
    *gaining* cover before the shot, and the state reading is the wrong rule:
    a ranger standing permanently behind a pillar would collect this every
    turn without moving, which is strictly stronger than the card.

    **And the fact is derivable, so the marker says "no reader" and not "not
    recorded".** That distinction is the whole lesson of this family --
    `query.cover_between` was the reader a sibling row said did not exist.
    `query.since_turn_began` returns the events of this creature's turn so
    far and `Moved` carries **both ends of each step**, so the square the
    move began in is on the log; `Grid.cover` from the target to that square,
    against the same from the current square, is the comparison. Nobody has
    written it, which is a reader-shaped gap and what the symbol names.

    The rest of it is already here. `c.hide` makes the check, `c.passive`
    reads the target's passive Perception, and a free action is the usual
    `ActionType.FREE`. Per #550 the clause belongs **in `p971`** gated on
    `c.feat`, not in this body.

    **This symbol re-checked and it stands.** The reading is graded, not
    a flag -- `resolve.attack` takes `int(cover_between(...))` and
    subtracts it, so ordinary and superior are different numbers -- which
    is why "gain cover" is a *comparison of two readings* and not a
    boolean flip, and why no existing reader answers it. The one place
    cover is all-or-none is the **waiver**, `from_cover <=
    cover_waived(...)`, which is a different question from this card's.

    ## What landed

    `query.cover_gained_in_move(world, eid, against)`, following the
    recipe above exactly: `since_turn_began`, the first `Moved`'s `from_`,
    and `cover_between` read twice. **One function read twice, never two
    computations** -- `cover_between` gained a `target_at=` square
    override, so the tracing, the creature blockers and the carried cover
    cannot drift between the two readings. A second implementation of the
    "before" half is the obvious way to write this and the wrong one.

    **And the printed clause has two halves, so there are two readers.**
    *"If you move into an obscured space **or** gain cover"* --
    `obscurity_gained_in_move` is the first, a sibling rather than a
    widening, graded through `light_concealment` (which gained the same
    `target_at=`) because `Light` is a `StrEnum` with no numeric order.
    One function answering two printed conditions is the overloading this
    tree keeps paying for.

    Per #550 the clause is **in `p971`**, after the walk and before the
    swing -- the only place it can read what the walk changed -- and
    gated on `c.feat` rather than the `c.declare` chain, because
    `feat.category` for `f1296` is `''`. Read off the column, not
    assumed: unbracketed means "any number apply", so it stacks with
    whichever Arena Fighting feat paid.

    `implemented_in=` names both powers now.
    """


# **Every clause of this card is in the body of the row it names** (#550),
# so this is a pointer and nothing is armed. p917's, p2248's and p4369's
# moved earlier; p1000's was the last and was the only *substitution* in
# this family -- "slow the target **instead of** pushing it". Out here that
# had to be a one-shot `Window.BEFORE` veto of p1000's own `ForcedMove`,
# because a `Hit` rider runs after the push; in that body it is the other
# arm of an `if` and skips `c.instead_of` entirely, which is also what
# stops it stacking with the two registered substitutions for the same
# clause.
_riders("f1297", {}, implemented_in=("p917", "p1000", "p2248", "p4369"))

# `_ally_adds_half_int` (f1298 on p1061) and `_ally_adds_con` (f1300 on
# p1061) were here, in the `granted=` window, and both are written into
# p1061's body now (#550) -- the last two `granted=` clauses in the tree.
#
# **The move changed nothing about the reading and one thing about the
# window.** Both still lay the modifier on the *ally*, because it is read
# off whoever is rolling, and both are still one-shot and gated on this
# row's own grant. What `granted=` bought was running before the swing;
# in the body that is simply being written above `c.grant_attack`, which
# is where a modifier has to be laid for the sum to see it.


# `_ongoing_on_granted_hit` was here -- f1299's entry on p315, in the
# `landed=` table -- and is written into p315's body now (#550).
#
# **It could never have fired where it was.** `landed=` is keyed on
# `ev.granted_via` and gates on `ev.granted_by == me and ev.actor != me`,
# which is a swing the row *hands over*; p315 hands over no swing. What it
# gives an ally is a power bonus to that ally's next attack roll and damage
# roll against the target, so no event in any fight carried
# `granted_via == "p315"` and the clause paid nothing. In the body it is a
# `Hit` watcher on that ally and that target, inside the window the bonus
# itself holds for, which is what the card describes.
#
# `_cow_on_granted_hit` (f1304 on p4541) and `_cow_if_both_hit` (f1304 on
# p87) were here too, and both are in those bodies now. p4541 really does
# hand out two swings, so that one goes through
# `warlord/level_1_c._granted_hit` -- `c.grant_attack` reports that a row
# went off and not that it connected. p87's reads `PowerResolved.rolls`
# rather than walking the bus through `_swings`, which is what that
# function's own docstring points at.


# **p2099's, p87's and p653's clauses are in the bodies of those rows**
# (#550). p653's was the last to move and the migration simplified it: out
# here it fired on the *opening* blow and carried "one of the four kinds"
# forward to a counter rolled later, through a latch and a second `Hit`
# watcher, because the damage context carries no `as_` to gate on. Inside
# p653's riposte closure the fact is a local read and the damage half is
# `c.flat` on the counter's own hit.
#
# **p1061's has moved too, so this is a pointer and nothing is armed.**
# The note here said the leg had to stay because "p1061's body hands out
# nothing -- it records what would happen with `c.note` -- so a clause
# written there would be a branch that can never be true". That premise
# was false for three waves: `c.grant_attack` had always existed and takes
# the `damage_bonus=` p1061's own Effect line needs. The row grants the
# swing now, so "your ally can add half your Intelligence modifier to the
# attack roll" is a plain unbracketed `if` above that grant.
_riders("f1298", {}, implemented_in=("p87", "p653", "p1061", "p2099"))

# **Every clause of this card is in the body of the row it names** (#550),
# so this is a pointer and nothing is armed. p992's moved earlier; p653's,
# p315's and p4369's were the last three, and two of them were wrong where
# they sat. p315's `landed=` leg could never fire -- see
# `_ongoing_on_granted_hit` above -- and p4369's carried the whole "instead
# of adding your Wisdom modifier to the damage roll" half as an unwritable
# gap, because a rider cannot take a damage bonus back. In p4369's body the
# Wisdom term is left out of the damage expression, so the clause is
# faithful and owes no verb.
_riders("f1299", {}, implemented_in=("p315", "p653", "p992", "p4369"))

# p997's clause pays out **on a miss**, which a rider hung on `Hit` never
# sees -- and `_riders` has carried a `missed=` leg since the family was
# written, so the marker here was naming a verb for a window that already
# existed. The clause read `ev.target`, which `Miss` carries beside `Hit`,
# so one clause served both windows. p1061 is the granted attack.
#
# **p704's, p997's and p917's entries moved earlier and p1061's is the
# last**, so every clause of this card is in the body of the row it names
# and this is a pointer with nothing armed. The `missed=` note above went
# with p997's.
#
# The reason p1061's stayed was a false premise rather than a gap: the note
# in that body claimed granting an ally an attack was not expressible, so
# this comment read "that body hands out nothing at all, in fact". It hands
# out a real swing through `c.grant_attack`, and "your ally can add your
# Constitution modifier to the attack roll" is written above it.
#
# The withheld `implemented_in=` this comment used to argue for is now
# simply the pointer: with no live leg left there is nothing for `audit.py`
# to fire, so bucketing the row ELSEWHERE costs nothing and
# `lint._dangling_implementations` gains four hosts it can check.
_riders("f1300", {}, implemented_in=("p704", "p917", "p997", "p1061"))


@_trait("f1301")
def f1301(c: Cast) -> None:
    """Two clauses, each rewriting the movement its row prints. Both land.

    **`p919`: a move of 2 in place of its shift of 1.** Written as a
    substitution -- `p919` reads `c.instead_of("shift", ...)` at its own
    shift now -- rather than as a rider, which would have moved *and*
    shifted and given the ranger three squares where the card gives two.

    **`p971`: written, and `query.moved_this_turn()` was a dead symbol.**
    The note here read "nothing records whether a creature moved this
    turn", and the log held every `Moved` the whole time:
    `query.since_turn_began` bounds this creature's own turn off
    `world.bus.log`, which is `drivers.squares_moved`'s ruling and #645.

    **"You didn't move before the attack" is the whole turn, and that is
    where this parts company with `f1303`'s clause on the same row.** That
    card prints "chose not to move before the attack *while using this
    exploit*" -- `p971`'s own walk and nothing else -- where this one is
    unqualified, so a rogue who stepped in with a move action has moved
    before the attack and collects nothing here.

    `PowerResolved` is the printed "after the attack", and it is also the
    earliest window that can see whether `p971`'s own `c.move(2)` was
    taken: the use is announced *before* the body runs, so a `PowerUsed`
    rider would read the turn as it stood before the walk.
    """
    me = c.me
    c.pre_empt("p919", "shift", lambda using: using.move(2))

    def shift_after(ev: Any) -> None:
        if ev.actor != me or ev.power != "p971":
            return
        if any(isinstance(past, Moved) and past.actor == me
               for past in since_turn_began(c.world, me)):
            return
        # A free action costs nothing, so the printed "you can" is the only
        # gate -- `exploits._forgo_shift_instead` reads its twin the same way.
        if c.may("shift 1 square", who=me):
            c.shift(1, who=me)

    c.watch(PowerResolved, shift_after, on=me, until=When.ENCOUNTER)


@_trait("f1302")
def f1302(c: Cast) -> None:
    """Two of the four clauses are the same sentence on two rows: a
    defence bonus against *the target of* the exploit, which does not
    wait for a hit. So this row is written by hand on `PowerUsed` rather
    than through `_riders` -- the use is announced before the body and
    carries `targets`, and hanging it on `Hit` would pay out on hits
    only, which is less often than printed.

    "Against that enemy" is a `when=` on the attacker, which the defence
    query is handed. No type word is printed, so the bonus is untyped.

    **The other two clauses are written now.** `p971` prints "+Cha to
    defences against opportunity attacks provoked by **this movement**" and
    `p1505` prints the same for "opportunity attacks made against you
    **during that movement**", and the note this replaces said both were
    dropped because gating on `opportunity` alone "would also pay for the
    openings a ranged attack gives, which is more often than printed".

    `ctx["provoked_kind"]` answers it: it is `movement.step`'s own kind --
    `walk`, `shift`, `charge` -- and **empty when a row rather than a move
    opened the window**. So the move case is the non-empty one, and the
    ranged openings the old note worried about are excluded by
    construction. #880.

    Both clauses are the same gate, which is why they are one rider: the
    printed difference between them is *which* movement, and neither card
    narrows further than "the move this row is about". Hung on the same
    `PowerUsed` watch so the span matches the clause above it.
    """
    me = c.me
    guarded = {"p4541", "p2620"}
    moves = {"p971", "p1505"}

    def on_use(ev: Any) -> None:
        if ev.actor != me or c.cha_mod <= 0:
            return
        if ev.power in guarded:
            for foe in ev.targets:
                for defence in (AC, FORT, REF, WILL):
                    c.bonus(
                        defence, c.cha_mod, on=me, until=When.SONT,
                        when=lambda ctx, foe=foe: ctx.get("attacker") == foe,
                    )
        elif ev.power in moves:
            for defence in (AC, FORT, REF, WILL):
                c.bonus(
                    defence, c.cha_mod, on=me, until=When.SONT,
                    when=lambda ctx: bool(ctx.get("opportunity"))
                    and bool(ctx.get("provoked_kind")),
                )

    c.watch(PowerUsed, on_use, on=me, until=When.ENCOUNTER)


@_trait("f1303")
def f1303(c: Cast) -> None:
    """All four refs resolve. p2099 goes in the place of the melee basic a
    charge swings; p971 rewrites the movement its row prints and p620 the
    pool its Special line picks from.

    **p1505 is written, and the old marker was looking at the wrong
    thing.** It named a field on the opportunity window, and no field was
    needed: the window opens *while the provoker is still in the square it
    is leaving*, so "when you leave the first square adjacent to the
    target" is adjacency asked at veto time. `c.no_provoke`'s gate is read
    inside that veto, which is also the one place a latch is safe to close
    -- nothing evaluates it speculatively the way a `c.bonus` gate is
    evaluated.

    **"If you move after using this exploit" needs nothing recorded, and
    the note here said it did.** The waiver is laid from inside the
    `PowerUsed` handler, so it does not exist until the exploit is used --
    a character who had already walked in cannot have spent it, because
    there was nothing standing to spend. The ordering is the laying time
    and not a fact about the move.

    **p971: written, and `query.moved_this_turn()` was a dead symbol** --
    `query.since_turn_began` has bounded the turn off `world.bus.log` all
    along (`drivers.squares_moved`, #645). This card's gate is the
    narrower of the two printings: "chose not to move *while using this
    exploit*" is `p971`'s own `c.move(2)` declined and not the turn's
    travel, so the span walked back here is from that row's `PowerUsed` to
    its `PowerResolved` -- the only window the row's own walk can be in.
    `f1301` prints the unqualified sentence and reads the whole turn.

    **p620's clause is written now and `p620.ally_pool()` is retired.**
    "The ally you allow to shift can be within 2 squares of you, instead
    of adjacent to you or the target" rewrites the pool
    `warlord/level_1._beside` builds out of two literal `c.within(1, ...)`
    calls, and the marker's whole reasoning was that no modifier reaches a
    literal. True, and #550 is the answer: the clause does not have to
    reach the literal from outside, it replaces it from **inside** `p620`'s
    own body, which is where the pool is built. One `c.within(2,
    side="ally")` in that body, gated on `c.feat`.

    It is a **substitution** and the body writes it as one, which is the
    part the two symbols this row went through both got wrong.
    `c.within(extend=)` named the answer `#715` rejected -- a radius a
    modifier widens from outside -- and widening is not what the card
    says: within 2 of the caster **drops** the allies standing beside the
    target and more than 2 away, where a widened radius would have given
    "within 2 of you *or* of the target", wider than printed.

    **No `c.credit` block there, and it is the one #550 clause in this
    file that wants none.** `c.credit` stamps `Effects.apply` and a pool
    substitution lays no effect: the step is `p620`'s own Special line,
    which it would have given some other ally anyway. The stamp exists so
    a feat whose only work is inside another body does not report SILENT,
    and this row has three live legs of its own below.

    **No `implemented_in=` even though one clause is now elsewhere**, and
    that is deliberate: this row has three live legs of its own and
    `audit.py` does not fire an `implemented_in=` row at all, so claiming
    the pointer would buy `lint._dangling_implementations` one host and
    stop the sweep exercising the substitution and the two watchers. The
    pointer is for a row with nothing left to fire, which `f1296` is and
    this is not.

    No gate on possessing p2099: `dsl.basic_options` refuses a row the
    character does not have, which is the same question asked later and
    once."""
    c.as_basic("p2099", window="charge")
    me = c.me

    def moved_after(ev: Any) -> None:
        if ev.actor != me or ev.power != "p971":
            return
        for past in reversed(c.world.bus.log[:ev.seq]):
            if isinstance(past, Moved) and past.actor == me:
                return
            if (past.kind == "PowerUsed" and past.actor == me
                    and past.power == "p971"):
                break
        c.move(2, who=me)

    def hit_and_run(ev: Any) -> None:
        if ev.actor != me or ev.power != "p1505":
            return
        foes = tuple(ev.targets)
        if not foes:
            return
        spent: list[Any] = []

        # "From **any** enemy", so it is the square that is remembered and not the
        # first of them to ask.
        def leaving(ctx: dict[str, Any]) -> bool:
            if not ctx["to"] or not any(c.adjacent_to(foe, me) for foe in foes):
                return False
            if not spent:
                spent.append(c.here)
            return c.here == spent[0]

        c.no_provoke(on=me, until=When.EOT, when=leaving)

    c.watch(PowerUsed, hit_and_run, on=me, until=When.ENCOUNTER)
    c.watch(PowerResolved, moved_after, on=me, until=When.ENCOUNTER)


# **Every clause of this card is in the body of the row it names** (#550),
# so this is a pointer and nothing is armed. p992's moved earlier; p653's,
# p87's and p4541's were the last three, and each sat in a different window
# out here -- the riposte told apart by `as_`, both of p87's swings seen
# only by `resolved`, and p4541's granted basic attack read off `landed=`.
# In the bodies those three windows are the riposte closure,
# `PowerResolved.rolls` and `warlord/level_1_c._granted_hit`.
_riders("f1304", {}, implemented_in=("p87", "p653", "p992", "p4541"))

# All four clauses are about the zone `p2473` lays. The two splash ones
# are riders on a hit inside it and are written; p87's wants the zone to
# travel with its owner -- `c.move_zone` puts one on a named square and
# nothing ties it to a creature -- and p620's wants one named ally left
# out of a zone that is otherwise blinding everybody in it.
#
# **p992's entry has moved into p992's body** (#550), and `_others_in_cloud`
# went with it as a copy -- p2248's clause below still reads this one.
#
# **p2248's has moved now, and the fixture moved with it** (`#1174`).
# Migrating it emptied this card's last live leg, so the row is a pointer
# -- and `audit.VERDICT_ROWS` pinned `f1305` as its one example of a row
# watching `Hit` from its own body, which `implemented_in=` stops being
# true of. Measured before the swap: `audit.py --verdicts` reported 12 of
# 13 and `f1305 is credited with nothing as written`, the fixture going
# stale rather than the row going silent. `f1338` is the replacement and
# `f1339`, `f1340` and `f1342` each answer clean too.
#
# It waited for something else to touch `scripts/audit.py`, since that
# file is in `audit.WIDE` and a wide sweep is not worth one clause. This
# change is batched with that sweep.
#
# **`p620`'s clause is written and this pointer did not say so.** It has
# been in that row's body since `#1174`'s wave -- `Zone.exempt`, laid
# before the shift -- and only `p992` and `p2248` were named here, so
# `lint._dangling_implementations` was checking two of the three hosts that
# carry a clause of this card. Named now, which is what makes the pointer
# readable both ways.
#
# **Re-aimed off `c.move_zone(with_me=)`, which named a verb that already
# does the job.** `c.move_zone(zid, n, to=)` translates a zone keeping its
# shape and refuses only an aura, and `p2473` lays a plain zone -- so
# "the cloud moves with you" is that call with `to=` set to the step's own
# delta, from a `Moved` watch in `p87`'s body. The kwarg was never the gap.
#
# The gap is one layer down and it is in `p2473`: that row's blinding
# watch re-reads occupancy against the `area` tuple captured when the zone
# was cast, not against the zone's current squares. So a cloud this clause
# moved would block sight from its new footprint -- `Zone.squares` is what
# `query.cover_between` reads -- and go on blinding whoever stands in the
# **old** one. Writing the clause against that row as it is would have
# been a row green on half a card. The symbol names that read, by the ref,
# the way `p13853.dice_for()` does, and `races/powers_c.py` is one line's
# work: the `inside` set wants the matching zone's `squares`.
# **The read is fixed, so the marker is gone.** `p2473.refresh` now takes
# the matching zone's current `squares` from the same walk that collects
# `exempt`, so a cloud this card moves blinds its new footprint and stops
# blinding the old one. It was a bug in that row as much as a block on this
# one: `query.cover_between` reads `Zone.squares` for the sight half, so the
# two halves of the printed cloud disagreed about where it was.
_riders("f1305", {}, implemented_in=("p620", "p992", "p2248"))

def _surprise_round(c: Cast) -> bool:
    """Is this the surprise round?

    `Encounter.start` lays `Condition.SURPRISED` on whoever was caught and
    lifts every one of them when the round ends, so an enemy still holding
    it *is* the surprise round. The encounter's own `_surprise` flag is
    private and there is no query for it.

    **Back in this file, having been deleted with f1306's two migrated
    clauses.** `powers/ranger/level_1.py` and `powers/rogue/level_1_b.py`
    each hold a copy beside those clauses; this one serves the third
    clause of the same card, which is the one that cannot leave the feat.
    """
    return any(c.is_(Condition.SURPRISED, on=foe) for foe in c.enemies())


def _f1306_setup(c: Cast) -> None:
    """f1306's clause on p2105 and p4542: *"while you charge during the
    surprise round, you can use this exploit in place of a melee basic
    attack."*

    **Not in those bodies, and this is #550's stated exception rather than
    a shortcut.** The sentence is about the swing a charge *offers*, which
    `dsl.basic_options` reads off `Powers.instead` at the moment the charge
    hands one out -- so it has to be standing *before* either row is used,
    and neither body runs until after it has been chosen. `f1303` carries
    the same printed line and registers it the same way.

    **`When.SURPRISE` was the marker and the duration was never the
    gap.** `c.as_basic` already takes `until=`, and the span wanted is one
    turn: laid at the start of a turn in the surprise round and gone by
    the end of it, which `When.EOT` says exactly. What was missing was a
    moment to ask the question in.

    **It cannot be asked from `setup` itself**, which is the trap and is
    worth the line: `turns._arm_traits` runs *before* `Encounter.start`
    applies the `SURPRISED` effects, so a reading taken while the trait is
    being armed is False in every fight -- the swap would never be laid
    once. The caster's own `TurnStart` is past that, and is also the only
    window where "during the surprise round" and "this turn" are the same
    span.
    """
    me = c.me

    def opened(ev: Any) -> None:
        if ev.actor != me or not _surprise_round(c):
            return
        c.as_basic("p2105", "p4542", window="charge", until=When.EOT)

    c.watch(TurnStart, opened, on=me, until=When.ENCOUNTER,
            label="f1306 surprise charge")


# **p2248's and p87's entries are both in those bodies now** (#550), and
# p2105's and p4542's are the `setup=` above -- the one clause of this card
# that cannot live in the row it names, because it is about the swing a
# charge offers rather than about a use of either row.
#
# The pointer stays, so `lint._dangling_implementations` goes on checking
# the two hosts that do carry a clause. What it costs, said out loud: an
# `implemented_in=` row is **not fired** by `audit.py`, so the `setup=`
# here is the one clause in this file the sweep cannot reach, and a
# `drivers.py` rule is what has to prove it. The alternative is worse --
# dropping the pointer to buy a firing would retire the check on two hosts
# and report the row SILENT anyway, since the audit board holds nobody
# carrying `Condition.SURPRISED` for the clause to pay on.
_riders("f1306", {}, setup=_f1306_setup, implemented_in=("p87", "p2248"))


def _poisoned(c: Cast, who: int) -> bool:
    """Is this creature suffering a poison effect?

    `c.world.effects.of` is the holds standing on a creature and an
    effect's label is the ref of the row that laid it, so `keywords_of`
    reads that row's keywords back -- which makes this a keyword question
    rather than a label one, and `c.suffering` could only ask the second.
    A burn answers by its own damage type instead: a hold ticking poison
    is a poison effect whatever the row that laid it was keyworded.
    """
    for eff in c.world.effects.of(who):
        if eff.ended:
            continue
        if Keyword.POISON in keywords_of(eff):
            return True
        burn = eff.ongoing
        if burn is not None and DamageType.POISON in (
            eff.ongoing_types or (burn[1],)
        ):
            return True
    return False


@_trait("f1307")
def f1307(c: Cast) -> None:
    """Three of the four clauses still want the dose itself: two raise the
    attack roll of a secondary poison attack, which only exists once a
    dose has been applied and is not labelled when it is, and one trades a
    power's printed move for applying a poison you possess.

    **The fourth is written.** "The target suffers from a poison effect"
    is `_poisoned` above, off the holds on the creature; the shift is
    `MoveEnd.kind_`, which is the end of the move rather than the
    declaration of it. Asked at the shift and not at the hit: both halves
    of the printed sentence are about that moment, so a dose that lands
    in between still counts.

    **Two of the three have landed and the marker is re-pointed to what
    is genuinely left.** The old note was right about the state it
    described -- *"nothing is declared and nothing carries one"* -- and
    both halves of that have since been built: `content/poisons` declares
    the seven heroic doses that can go on a weapon and `Gear.doses` is
    where a character holds one. #1452.

    So the `p971` clause is **written**, in that row's body under `#550`:
    *"rather than moving 2 squares before the attack, you can apply a
    poison you possess to the weapon as a free action"* is the printed
    **substitution**, so the move is given up when the poison goes on.
    Measured three ways -- with the feat and a dose it coats and does not
    move, with the feat and no dose it moves, with a dose and no feat it
    moves and keeps the dose.

    **What is left is `p917`'s and `p1758`'s +2, and it has nothing to
    raise -- and that was measured against one table of six.** The note
    here said *"exactly one of the nineteen doses prints a Secondary
    Attack: `x4_14`, and it works only when inhaled"*, and named
    `poisons.ingested` as the symbol.

    The nineteen are the **`Poison` table**. Camille, asked directly on
    `#1599`, 2026-11-27:

    > *"[x4_2] would be an example. There are several that have that same
    > format. They don't appear to use the consumable keyword."*

    (Verbatim but for the bracket: Camille named a dose, and that phrase
    is the printed name of **both** `x4_2` and `m134` -- the creature it
    comes from -- so `leaks.py` refused it. The ref is substituted rather
    than the sentence paraphrased, so the quote stays checkable against a
    transcript. This is the case `CLAUDE.md`'s own note describes: the
    words that make a point concrete are the ones carrying a name.)

    Re-counted across every compendium table, `Secondary Attack` appears
    on **204** `Monster` rows, **350** `Power`, **16** `Item`, **19**
    `Trap`, 2 `Glossary` -- and 1 `Poison`. The doses that matter are
    `Alchemical Item` rows, which is exactly the "no consumable keyword"
    Camille points at:

        i715   level 3    declared i715p1
        i2591  level 10   declared i2591p1

    Both are in `game.db`, both are declared, neither is inhaled, and
    **both already make their secondary attack** -- `c.attack(6, FORT,
    on=ev.target)` inside the `bite` they hand `c.apply_poison`. So the
    `+2` has had something to raise all along.

    ## Written, into the two powers the card names

    `#550`'s convention: the clause lives in `p917` and `p1758`, gated on
    `c.feat("f1307")` and credited back with `c.credit`. The gate is
    `content.poisons.secondary_poison`, which needed **no engine key** --
    the attack context already distinguishes the two attacks by whose
    power is swinging. Measured on a board, with and without the clause:

        with     mba 3    i715p1 +2
        without  mba 3    i715p1  0

    so the bonus reaches the dose's attack and not the blow that
    delivered it, and `mba` holding at 3 across both is the control.

    **Laid before the strike**, because the bite is a watch on `Hit` and
    fires *during* `c.strike()`; a bonus laid after would pay nothing and
    raise nothing.

    `x4_14` stays undeclared and that part of the old note stands: a dose
    that only works inhaled still has no delivery. It is simply not the
    only dose with a secondary attack, which is what made this look
    blocked. #1599.
    """
    me = c.me

    def swung(ev: Hit) -> None:
        if ev.attacker != me or ev.power != "p1063":
            return
        foe = ev.target

        def shifted(move: Any) -> None:
            if move.actor == foe and move.kind_ == "shift" and _poisoned(c, foe):
                c.grants_advantage(on=foe, to="team", until=When.SONT)

        c.watch(MoveEnd, shifted, until=When.SONT, label=f"{c.ref} watches a shift")

    c.watch(Hit, swung, until=When.ENCOUNTER, on=me, label=f"{c.ref} riders")


@_trait("f1308")
def f1308(c: Cast) -> None:
    """Written by hand rather than through `_riders`: p4368's clause needs
    a memory of what happened on somebody else's turn, which a table of
    clauses has nowhere to keep.

    "During that enemy's turn" is `c.turn_of`, so an enemy's immediate
    action against me does not arm it. "During your next turn" is the
    round it was armed in or the one after, which is what "next turn"
    comes to whichever side of me the enemy acts on.

    p2620 goes in the place of the melee basic Combat Challenge allows,
    which is the window `c.as_basic` calls `"challenge"`.

    p1061's clause hands the ally combat advantage for the swing that
    row grants it, and the grant is readable now: the use carries who
    handed it over and through which row. `PowerUsed` is announced
    before the swing is rolled, which is exactly the window a one-shot
    grant of combat advantage has to be in.

    **Dropped, and the marker is re-aimed.** It said p653's clause rides
    the riposte and could not be told from the opening swing -- which is
    `c.on_riposte()`, and which p653's `as_="riposte"` answers now. That
    was never this card's clause. It does not hang anything on the
    counter: it **widens what provokes one**, from the target attacking me
    to the target attacking me *or any ally adjacent to me*.

    That cannot be written from out here. p653 arms its riposte inside its
    own body, behind a private latch, and reads nothing from outside -- so
    a watcher armed here would counter in *addition* to the row's own and
    hand the character two swings where the card prints one. The widening
    belongs in p653, which is `f985`'s gap from the other side: that row
    wants the same closure to let a feat decline the counter.

    **Kept as its own symbol rather than folded into theirs**, re-checked:
    `f985` and `f988` both carry `c.decline_trigger(ref=)` and both want
    to *refuse* the interrupt p653 arms -- one for a defence bonus, one
    for a racial power as a reaction. This row wants to **widen what
    provokes** it. Same closure, opposite edits, so they are two gaps in
    one body and a shared symbol would go green for one of them and be
    wrong for the other.
    """
    me = c.me
    c.as_basic("p2620", window="challenge")
    #: enemy -> the round in which it hit me or my beast, on its own turn.
    stung: dict[int, int] = {}
    #: (enemy, victim) -> the round in which it hit that victim, likewise.
    struck: dict[tuple[int, int], int] = {}

    def watch_hits(ev: Hit) -> None:
        if c.turn_of() == ev.attacker and ev.attacker != ev.target:
            struck[(ev.attacker, ev.target)] = c.world.round
        mine = {me, c.beast()} - {None}
        if ev.target in mine and ev.attacker not in mine:
            if c.turn_of() == ev.attacker:
                stung[ev.attacker] = c.world.round
            return
        if ev.attacker != me or ev.power != "p4368" or c.wis_mod <= 0:
            return
        armed = stung.get(ev.target)
        if armed is not None and c.world.round <= armed + 1:
            c.flat(c.wis_mod, on=ev.target)

    def on_grant(ev: Any) -> None:
        """"On its last turn" is the same window `stung` measures: the
        round the blow landed in, or the one before this."""
        if ev.granted_by != me or ev.actor == me or ev.granted_via != "p1061":
            return
        for foe in ev.targets:
            hit_then = struck.get((foe, ev.actor))
            if hit_then is not None and c.world.round <= hit_then + 1:
                c.grants_advantage(on=foe, to=ev.actor, once=True)

    c.watch(Hit, watch_hits, on=me, until=When.ENCOUNTER)
    c.watch(PowerUsed, on_grant, on=me, until=When.ENCOUNTER)


# -- the fellowship family --------------------------------------------------
#
# One printed shape: a bonus that grows by one for each ally within 10
# squares who took the same feat, capped at +5. `c.feat` answers that
# question of another creature, so the count is real rather than assumed.


@_trait("f1325")
def f1325(c: Cast) -> None:
    c.initiative(_fellowship(c, 2), on=c.me)


@_trait("f1327")
def f1327(c: Cast) -> None:
    """Both contexts carry `opportunity`, so the same gate serves the
    attack half and the damage half -- which is unusual, and the reason
    this one of the family is writable where a "when charging" twin
    would need care."""
    me = c.me
    amount = _fellowship(c, 1)
    for what in ("attack", "damage"):
        c.bonus(
            what, amount, on=me, until=When.ENCOUNTER, kind="feat",
            when=lambda ctx: bool(ctx.get("opportunity")),
        )


@_trait("f1328")
def f1328(c: Cast) -> None:
    """Counted once like the rest of the fellowship rows, so the cap is
    reached at three nearby allies holding the feat."""
    me = c.me
    c.bonus(
        "save", _fellowship(c, 2), on=me, until=When.ENCOUNTER, kind="feat",
        when=lambda ctx: bool(
            {Keyword.CHARM, Keyword.FEAR} & set(ctx.get("keywords", ()))
        ),
    )


@_trait("f1329", usage=AT_WILL, trigger="you spend a healing surge",
        on=Trigger(SurgeSpent, about_me, "you spend a healing surge"))
def f1329(c: Cast) -> None:
    """`SurgeSpent` is emitted from every site that decrements a surge,
    so the extra hit points land whatever spent it. The heal itself has
    already happened by then, which is right: this is "you regain N
    additional", not a replacement."""
    c.heal(_fellowship(c, 2), on=c.me)


@_trait("f1326", out_of_combat=True)
def f1326(c: Cast) -> None:
    """A Thievery bonus and nothing else."""


@_trait("f1330", out_of_combat=True)
def f1330(c: Cast) -> None:
    """An Intimidate bonus and nothing else."""


@_trait("f1331", out_of_combat=True)
def f1331(c: Cast) -> None:
    """An Athletics bonus and nothing else."""


@_trait("f1332", out_of_combat=True)
def f1332(c: Cast) -> None:
    """A Stealth bonus and nothing else."""


@_trait("f1333", out_of_combat=True)
def f1333(c: Cast) -> None:
    """A Perception bonus and nothing else."""


# -- skill feats that are only skills ---------------------------------------


@_trait("f1272", out_of_combat=True)
def f1272(c: Cast) -> None:
    """An Acrobatics bonus and a better aid-another between two
    characters who both took it. Checks, not a fight."""


@_trait("f1273", out_of_combat=True)
def f1273(c: Cast) -> None:
    """A Stealth bonus and a reroll of a Stealth check. Same."""


@_trait("f1274", out_of_combat=True)
def f1274(c: Cast) -> None:
    """A Streetwise bonus, and halving how long it takes to ask
    around."""


@_trait("f1275", out_of_combat=True)
def f1275(c: Cast) -> None:
    """An Athletics bonus and a better aid-another."""


# -- the familiar feats -----------------------------------------------------


def _familiar_is_active(world, eid: int) -> bool:  # noqa: ANN001
    """Does this creature keep a familiar, and is it on the board?

    A `requires=` gate gets `(world, eid)` and no `Cast`, so `c.familiar`
    is out of reach -- and `query.familiar_active` is the reader built for
    exactly that, since two of the four sites asking this question are
    gates of this shape.

    It replaces a hand-walk of the companions that asked owner, kind and
    not-passive: three conditions where the card wants four. A destroyed
    familiar keeps its `Companion` row, so the gate opened for a corpse.
    #620.
    """
    from combat_engine.engine.query import familiar_active

    return familiar_active(world, eid) is not None


@power("f1334b", level=1, cls="", usage=DAILY, action=FREE, reach=PERSONAL,
       target=SELF, keywords=[Keyword.ARCANE],
       requires=_familiar_is_active,
       requires_text="your familiar must be in its active state")
def f1334b(c: Cast) -> None:
    """Destroys the familiar for a damage bonus against whatever stood
    next to it.

    **The Requirement is askable.** `c.familiar_state()` named a verb
    that does not exist, but the state does: `Companion.passive` is the
    field `c.familiar_mode` moves, and a passive familiar is lifted off
    the grid entirely. So the printed "must be in its active state" is a
    `requires=` gate reading it, the same shape f1347b's "you must be
    not bloodied" uses at the foot of this file.

    Adjacency is read **before** the familiar goes, which is the printed
    "creatures that were adjacent". `side="other"` leaves the familiar
    itself out of its own circle.

    Destroyed rather than dismissed: `c.dismiss_companion` walks
    `c.companion`, which is whatever single body the caster keeps, and a
    sorcerer with both a familiar and something else would lose the
    wrong one. Coming back is a matter for the rest, not the board.
    """
    pet = c.familiar()
    if pet is None:
        return
    near = {who for who in c.within(1, of=pet, side="other") if who != c.me}
    # **`c.destroy(companion=)` rather than the bare despawn this used to
    # do.** `World.despawn` emits nothing, so the cost was invisible and
    # this row's verdict rested on its damage bonus alone -- and
    # `general_c.f740b` printed the identical sentence, carried a marker
    # for it, and was dropped. One spelling, one attributable event. The
    # verb walks `familiar()` before `companion()` for the reason this
    # docstring already gives. #1233.
    c.destroy(companion=True)
    if not near:
        return
    c.bonus(
        "damage", 5, on=c.me, until=When.EOT, kind="power",
        when=lambda ctx: ctx.get("target") in near,
    )


@_trait("f1336")
def f1336(c: Cast) -> None:
    """Moves the familiar for a minor action instead of a move action.

    **Re-pointed off `c.grant_action(familiar=)`, which named a keyword
    one layer above the gap.** `c.grant_action` changes what an *existing*
    menu line costs -- it lays a bonus under `"<what> as <cost>"` and
    `actions.GRANTABLE` is the authority on the words with readers -- so a
    keyword on it presupposes a line to re-price, and there is none:
    nothing in `engine/actions.py` offers moving a companion at all. The
    familiar walks only when a row calls `c.move_companion`, which is a
    body and not an action. `f2726`'s grant is the worked case of the
    difference -- a `mount` grant was close to a no-op because the action
    was already offered by default, and here the opposite is true.

    So the owed thing is the offer: a companion's move in the menu, its
    word in `GRANTABLE` and its reader beside it, landing together the way
    `pull_grabbed` did. Then "with a minor action instead of a move
    action" is one `c.grant_action` call from this body, and "once per
    turn" is the count that verb already carries.

    The old note's other half is still right and worth keeping: it used to
    say `c.grant_action` "understands `shift` and `stand` and silently
    eats anything else", which was #583's fault and is fixed -- an
    unrecognised word now **raises**, naming the set. So nothing here
    could have been half-written into a word nobody reads.

    **Written. The offer and the word landed together**, which is the
    rule `GRANTABLE` exists for: `move_companion` is in that set, the
    menu offers one entry per square the companion could walk to, and
    `execute` walks it through `movement.walk` rather than writing a
    `Position`.

    *"Once per turn"* is **not** a count on the grant -- `c.grant_action`
    carries squares, not uses -- so it is `Powers.latched` with
    `per_turn=True`, which is the store every other once-a-turn payout
    here uses. The latch is spent only when the companion actually
    moved, so a walk with nowhere to go does not burn the turn's use.

    `When.ENCOUNTER` rather than a stance: the card names no end, and
    the offer is harmless once the familiar is gone because the reader
    asks `c.companion()` live and offers nothing when there is none --
    the same argument `f970b`'s `pull_grabbed` grant records."""
    c.grant_action("move_companion", ActionType.MINOR, on=c.me,
                   until=When.ENCOUNTER)


@_trait("f1337")
def f1337(c: Cast) -> None:
    """"All movement modes it has" is what a speed modifier already means
    -- `query.speed` is asked per mode -- so the one bonus is the whole
    clause. A character with no familiar on the board gets its own half,
    which is the printed line."""
    me = c.me
    c.bonus("speed", 1, on=me, until=When.ENCOUNTER, kind="feat")
    pet = c.familiar()
    if pet is not None:
        c.bonus("speed", 1, on=pet, until=When.ENCOUNTER, kind="feat")


# -- the arcane at-will riders ----------------------------------------------


@_trait("f1338")
def f1338(c: Cast) -> None:
    """A trait with a `c.watch`, not a declared trigger: a row holds one
    or the other, and the defence bonuses have to be laid when the hit
    lands rather than at arming.

    "Against that enemy" is a `when=` on the attacker, which the defence
    query is handed -- this is the side of the engine that is rich.
    """
    me = c.me

    def on_hit(ev: Any) -> None:
        if ev.attacker != me or not _arcane_at_will(ev.power):
            return
        foe = ev.target
        for defence in (AC, FORT, REF, WILL):
            c.bonus(
                defence, 1, on=me, until=When.SONT,
                when=lambda ctx, foe=foe: ctx.get("attacker") == foe,
            )

    c.watch(Hit, on_hit, on=me, until=When.ENCOUNTER)


@_trait("f1339")
def f1339(c: Cast) -> None:
    """"The defense the attack power targeted" is not on `Hit` -- three
    other rows carry `Hit.vs` for wanting it -- but it is header data on
    the power that fired, which is the same answer for every row whose
    attack line is single."""
    me = c.me

    def on_hit(ev: Any) -> None:
        if ev.attacker != me or not _arcane_at_will(ev.power):
            return
        p = get(ev.power)
        if p is not None and p.attack is not None:
            c.penalty(p.attack.vs, 1, on=ev.target, until=When.EONT)

    c.watch(Hit, on_hit, on=me, until=When.ENCOUNTER)


@_trait("f1340")
def f1340(c: Cast) -> None:
    """"During a turn in which you hit" is the shift laid on the hit and
    expiring at the end of that turn, which is what `until=When.EOT`
    says. A stance-length grant would outlive the sentence."""
    me = c.me

    def on_hit(ev: Any) -> None:
        if ev.attacker == me and _arcane_at_will(ev.power):
            c.shift_as(MINOR, 1, on=me, until=When.EOT)

    c.watch(Hit, on_hit, on=me, until=When.ENCOUNTER)


@_trait("f1341")
def f1341(c: Cast) -> None:
    """"That enemy treats all squares adjacent to you as difficult terrain
    until the end of your next turn."

    **Re-pointed, not written.** `c.aura(difficult=)` works now -- the field
    was always there and `Zones.aura` simply did not pass it on -- so the
    old marker has arrived and would have made this row report ready.

    What this card needs is narrower than the aura: difficult terrain for
    **one enemy**, the one just hit, and ordinary ground for everybody else.
    The waiver is per *side* (`c.ignores_difficult_in(zone, side=)`), so
    laying the aura flat and exempting the caster's team would also make it
    difficult for every other enemy on the board -- which is wider than the
    card by the whole opposing side.

    Three theme powers print "for enemies" and are written with the pair;
    this is the one that names a creature, and `c.difficult_for(zone=)` is
    that -- the burden goes on the zone by id, so the other enemies standing
    in the same squares are on ordinary ground. #831.

    **An aura 1, because "adjacent to you" follows you.** `Zones.refresh`
    re-centres it every round, so the rough squares move with the character
    for as long as the clause is live -- which matters here, since the
    duration runs to the end of the character's *next* turn and the
    character acts inside it. A set of squares taken at the moment of the
    hit would have been right until they moved.

    The aura is laid once and stands for the encounter; what the hit does is
    add one enemy to it by name. So two hits on two enemies burden both
    independently, each on the same clock, and the aura is not re-laid.

    `_arcane_at_will` is the gate and was already in this file -- the card
    says "an arcane at-will attack power", which is a keyword and a usage."""
    me = c.me
    aura = c.aura(1, label=c.ref, on=me)

    def underfoot(hit: Hit) -> None:
        if hit.attacker != me or not _arcane_at_will(getattr(hit, "power", "")):
            return
        foe = getattr(hit, "target", None)
        if foe is None or foe not in c.enemies():
            return
        c.difficult_for(on=foe, zone=aura, until=When.EONT)

    c.watch(Hit, underfoot, until=When.ENCOUNTER, on=me, label=c.ref)


@_trait("f1342")
def f1342(c: Cast) -> None:
    """Three things the sentence needs and where each comes from: the
    damage type is the power's own damage keyword, the amount is the
    modifier of the ability its attack line rolls, and the window is
    `c.on_attack(by=)` watching that one enemy until the start of your
    next turn.

    A power with no damage keyword deals untyped, which is what a card
    printing no type deals.
    """
    me = c.me

    def on_hit(ev: Any) -> None:
        if ev.attacker != me or not _arcane_at_will(ev.power):
            return
        foe = ev.target
        p = get(ev.power)
        amount = _mod_of(c, p.attack.ability if p and p.attack else None)
        dtype = _dtype_of(ev.power)
        if amount <= 0:
            return

        def bites(att: Any) -> None:
            if att.target == me:
                c.flat(amount, dtype=dtype, on=foe)

        c.on_attack(bites, by=foe, until=When.SONT, label=f"{c.ref} sting")

    c.watch(Hit, on_hit, on=me, until=When.ENCOUNTER)


# -- the last pair ----------------------------------------------------------


_swap("f1347", "f1347b")


@power("f1347b", level=1, cls="", usage=DAILY, action=MINOR, reach=PERSONAL,
       target=SELF, keywords=[Keyword.STANCE],
       requires=lambda world, eid: not _is_bloodied(world, eid),
       requires_text="you must be not bloodied",
       )
def f1347b(c: Cast) -> None:
    """"Enemies take a -2 penalty to attack rolls made against you" is
    written as +2 to each of your defences, which is the same arithmetic
    and is the only form that reaches an enemy who walks onto the board
    after the stance is taken. A penalty laid on each enemy present
    would miss every latecomer.

    The Special line ends the stance the moment you are bloodied, and
    the four bonuses go with it -- they are separate effects clocked on
    the stance, and nothing else would come for them.

    The bright light it sheds within 6 squares is laid with the stance and
    clocked on it, so it goes out when the stance does.
    """
    holds = [c.stance(on=c.me, label=c.ref), c.light(6, on=c.me)]
    for defence in (AC, FORT, REF, WILL):
        holds.append(c.bonus(defence, 2, on=c.me, until=When.STANCE))

    def bled(ev: Bloodied) -> None:
        if ev.actor != c.me:
            return
        for hold in holds:
            c.end_effect(hold)

    holds.append(c.watch(Bloodied, bled, until=When.STANCE, on=c.me))


def _is_bloodied(world, eid: int) -> bool:  # noqa: ANN001

    return bloodied(world, eid)
