"""Putting a monster on the board.

Its numbers come out of `game.db` by id and are never hand-written -- that is
the whole division of labour. Its *behaviour* is whichever of its abilities
somebody has written as a function; anything not yet written simply is not in
its power list, so the monster fights with what it has and the gap shows up
in `scripts/written.py` rather than in a broken fight.
"""

from __future__ import annotations

import json
import re
import threading
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

from combat_engine.db import FROM_A_BOOK, game
from combat_engine.engine import (
    AC,
    FORT,
    REF,
    WILL,
    Ability,
    ActionPoints,
    Budget,
    Conditions,
    Defences,
    Defenses,
    Gear,
    Health,
    Ident,
    Initiative,
    Mods,
    Movement,
    Position,
    Powers,
    Side,
    Size,
    Stats,
    Team,
    Weapon,
    World,
)
from combat_engine.engine.dsl import REGISTRY, entry_defect, entry_of
from combat_engine.engine.movement import place
from combat_engine.engine.types import ActionType, Condition, DamageType, Keyword

SIZES = {
    "tiny": Size.TINY, "small": Size.SMALL, "medium": Size.MEDIUM,
    "large": Size.LARGE, "huge": Size.HUGE, "gargantuan": Size.GARGANTUAN,
}  # fmt: skip


@dataclass
class Stock:
    """One monster's numbers, as read from the database."""

    ref: str
    row: dict
    abilities: list[dict]

    @property
    def level(self) -> int:
        return self.row["level"]

    @property
    def role(self) -> str:
        return self.row["role"]

    @property
    def book(self) -> str:
        """Which Monster Manual printed it, so its maths can be converted."""
        return self.row["book"] or ""

    @property
    def rank(self) -> str:
        return self.row["rank"] or "standard"

    @property
    def declared(self) -> list[str]:
        return [a["ref"] for a in self.abilities if a["ref"] in REGISTRY]

    @property
    def missing(self) -> list[str]:
        return [a["ref"] for a in self.abilities if a["ref"] not in REGISTRY]


def load(ref: str) -> Stock:
    db = game()
    row = db.execute("SELECT * FROM monster WHERE ref = ?", (ref,)).fetchone()
    if row is None:
        raise KeyError(f"no monster {ref}")
    abilities = db.execute(
        "SELECT * FROM monster_power WHERE monster_ref = ? ORDER BY idx", (ref,)
    ).fetchall()
    return Stock(ref=ref, row=dict(row), abilities=[dict(a) for a in abilities])


_cards = threading.local()


def card(ref: str) -> Mapping[str, Any]:
    """A monster's row, read once and kept: a fight asks for it hundreds of times a turn.

    Nobody can write in it. Kept a thread, as `db.game`'s connection is, so it lasts as
    long as the file it was read from.
    """
    kept = _cards.__dict__.setdefault("rows", {})
    if ref not in kept:
        kept[ref] = MappingProxyType(load(ref).row)
    return kept[ref]


def _by_type(printed: str | None) -> dict[DamageType, int]:
    """A `resist` or `vulnerable` column. "all" is every type not named. #2083."""
    said = json.loads(printed or "{}")
    every = dict.fromkeys(DamageType, said["all"]) if "all" in said else {}
    named = {DamageType(k): v for k, v in said.items()
             if k in DamageType._value2member_map_}
    return {k: v for k, v in (every | named).items() if v}


#: What each printed walk lets a creature cross as if it were open ground, by
#: `cast.DIFFICULT_LABELS`. Glossary, *Forest Walk* and its like. A jungle walk is in no
#: rulebook, and a jungle is a forest. #2669.
_GROWTH = frozenset({"forest", "trees", "underbrush", "plants", "natural growth"})
WALKS = {
    "forest": _GROWTH,
    "jungle": _GROWTH,
    "ice": frozenset({"ice", "snow"}),
    "swamp": frozenset({"mud", "shallow water"}),
    "earth": frozenset({"rubble", "uneven stone", "earth", "earthen construction"}),
}


def _walks(row: dict) -> set[str]:
    """The rough ground its speed line lets it cross for nothing."""
    return {label for walk in json.loads(row.get("walks") or "[]") for label in WALKS[walk]}


def spawn(world: World, ref: str, square: tuple[int, int], *, team: Team = Team.ENEMY) -> int:
    stock = load(ref)
    row = stock.row
    scores = {Ability(k): v for k, v in json.loads(row["scores"] or "{}").items()}
    modes = json.loads(row["modes"] or "{}")
    resist = _by_type(row["resist"])
    vulnerable = _by_type(row["vulnerable"])
    # **Split on `;` here too, which the keyword set fifteen lines below
    # has always done and this one never learned.** The importer crams a
    # whole printed line into one token -- `["disease", "poison; resist 10
    # necrotic; vulnerable 5 radiant"]` is one row -- so the damage type
    # is not always the whole string, and asking for an exact match
    # dropped **337** printed immunities. `m80` prints *"Immune poison"*
    # and took 20 of 20 poison damage.
    #
    # The membership filter is kept exactly as it was, which is the half
    # that makes this safe: a fragment like `"10 radiant"` or `"resist 10
    # necrotic"` still matches nothing, so this reaches `"poison"` inside
    # a crammed token without starting to parse the tail. The tail is a
    # separate extraction fault -- `#1659` for the cramming, `#1684` for
    # the phantom resistance it also produces -- and is still left alone
    # rather than guessed at.
    #
    # The keyword set's 85 recoveries are the evidence this is the right
    # shape: the same split, against a different vocabulary, has been
    # working there since `#560`. #1683.
    immune = {
        DamageType(part)
        for token in json.loads(row["immune"] or "[]")
        for raw in str(token).split(";")
        if (part := raw.strip().lower()) in DamageType._value2member_map_
    }
    # **The other half of the same column, which was being dropped.** A
    # printed "Immune fear" is an immunity to a whole class of effect rather
    # than to damage, and the filter above keeps only `DamageType` members --
    # so disease on 488 monsters, fear on 61, gaze on 36, sleep on 31 and
    # charm on 27 were read out of `game.db` and thrown away, while two feats
    # sat marked for want of the reader. #560.
    #
    # Split on `;` because the importer crams more than one fact into a
    # token -- `["disease", "poison; resist 10 necrotic"]` is one row's
    # worth -- so the keyword is not always the whole string. The
    # resist/vulnerable text that arrives here is a separate extraction
    # fault and is left alone rather than guessed at: matching against the
    # `Keyword` vocabulary means a token this does not understand is
    # ignored, never invented.
    immune_keywords = {
        Keyword(part)
        for token in json.loads(row["immune"] or "[]")
        for raw in token.split(";")
        if (part := raw.strip().lower()) in Keyword._value2member_map_
        and part not in DamageType._value2member_map_
    }

    # **The third vocabulary out of the same column.** Damage types are
    # read above and keywords beside them; a `Condition` named on a
    # printed Immune line had nowhere to go and was dropped, exactly as
    # the keywords were before `#560`. Same `;` split and the same
    # "ignored, never invented" rule: a token this does not recognise
    # falls through all three sets.
    #
    # Excludes anything already taken as a damage type or a keyword, so
    # the three sets partition the column rather than overlapping -- the
    # reasoning `Defences.immune`'s own note gives for keeping them
    # apart. #1685.
    immune_conditions = frozenset(
        Condition(part)
        for token in json.loads(row["immune"] or "[]")
        for raw in str(token).split(";")
        if (part := raw.strip().lower()) in Condition._value2member_map_
        and part not in DamageType._value2member_map_
        and part not in Keyword._value2member_map_
        and part not in _NOT_AN_IMMUNITY
    )

    known = stock.declared
    printed = world.scaling.printed_monster(row["level"])
    points = _action_points(ref, row)
    eid = world.spawn(
        Ident(ref=ref, book=row["book"] or "",
              role=(row["role"] or "").strip().lower()),
        Position(square=square, size=SIZES.get(row["size"], Size.MEDIUM)),
        Side(team=team),
        Stats(level=row["level"], scores=scores),
        # A stat block prints totals with the level already in them, so the
        # level term comes back out here and `scaling` decides how much of it
        # to put back. See `engine/scaling.py`.
        Defenses(
            values={
                AC: row["ac"] - printed,
                FORT: row["fort"] - printed,
                REF: row["ref_def"] - printed,
                WILL: row["will"] - printed,
            },
            scale="monster",
        ),
        # One surge per tier: heroic 1, paragon 2, epic 3. The compendium
        # records none, and zero made every printed leader line of the form
        # "an adjacent ally can spend a healing surge" inert between
        # monsters -- the row fired and did nothing, which is what a wrong
        # row looks like.
        Health(
            max_hp=max(1, row["hp"]),
            surges=1 + max(0, row["level"] - 1) // 10,
            dies_at_zero=True,
        ),
        Movement(speed=row["speed"], modes=modes, ignores=_walks(row)),
        # A creature with two may still spend only one in a round, which
        # `_action_points` enforces off `spent_round`.
        *([ActionPoints(points=points, limit=points)] if points else []),
        Defences(resist=resist, vulnerable=vulnerable, immune=immune,
                 immune_keywords=immune_keywords,
                 immune_conditions=immune_conditions),
        Initiative(bonus=row["initiative"] - printed, scale="monster"),
        Conditions(),
        Mods(),
        Budget(),
        Powers(known=known, basic=_basic(stock), ranged=_ranged_basic(stock)),
        _in_hand(stock, row),
    )
    place(world, eid, square)
    _lay_regeneration(world, eid, ref, row)
    _lay_saves(world, eid, ref, row)
    _lay_standing(world, eid, ref, row)
    return eid


def _in_hand(stock: Stock, row) -> Gear:  # noqa: ANN001
    """What the printed `Equipment :` line puts in this creature's hands.

    **Camille's ruling on `#1655`, which was option 2 of four:** *"2nd."* --
    hold the weapon whose shape matches how the creature attacks, falling
    back to empty hands where nothing carried matches.

    `monster.equipment` has held the parsed line for 1,466 blocks since
    `519f036f` and nothing read it, so `c.wielding`, `c.held` and
    `Gear.main` were False for every monster in the game and
    `actions._loading` could never offer a reload -- `WeaponLoaded` has
    never fired for a monster.

    **An `Equipment :` line is inventory, not a grip**, which is the whole
    difficulty and why the two obvious placements were measured and
    rejected on `#1655`:

        equipment put IN HAND    3 newly silent, 10 newly unusable (sample
                                 3000) -- about 100 rows across the corpus
        equipment STOWED         158 newly unusable
        the column alone         0, 0, 0

    `m3770` carries only a sling and its printed attack is a reach-2
    melee; `m3784` carries a scimitar and delegates to a ranged 10. Hold
    everything and the wrong weapon is in the wrong hand.

    **So the match is made against the creature's own attack shape**, which
    `_basic` and `_ranged_basic` above already read off the declared rows'
    `reach.kind` -- no second rule and no re-parse of the spec text.

    **Nothing is stowed, deliberately, and that is the half that would be
    easy to get backwards.** `Gear.held` is `weapons` minus `stowed`, so
    the engine is *not* neutral between "no gear" and "gear, all stowed":
    an empty `Gear` reads as unarmed and every monster attack works, while
    a stowed sword reads as a creature standing there unable to fight --
    the 158 rows above. The rest of the line therefore stays where it
    already is, in the column, rather than going on a belt the engine
    reads as a refusal.

    **Armour and shield are left alone**, for a reason that is about the
    numbers rather than the hands: a stat block prints its AC with its
    armour already in it, and `spawn` above takes the level term back out
    and leaves the rest. Setting `Gear.armour` or `Gear.shield` would have
    `query.shield_bonus` and the armour table add a bonus the printed AC
    already includes, which is a silent double-count no row would raise on.
    """
    from combat_engine import weapons as printed_weapons

    try:
        carried = json.loads(row["equipment"] or "[]")
    except (TypeError, ValueError, json.JSONDecodeError):
        return Gear()
    slugs = [e.get("slug") for e in carried
             if isinstance(e, dict) and e.get("kind") == "weapon"]
    if not slugs:
        return Gear()
    by_slug = {p.slug: p for p in printed_weapons.printed().values() if p.slug}
    mine = [by_slug[s] for s in slugs if s in by_slug]
    if not mine:
        return Gear()

    # **Every declared attack's reach, not just the two basics.**
    #
    # This asked `_basic` and `_ranged_basic`, and both require
    # `action is ActionType.STANDARD` -- so a creature whose ranged attack
    # is a **minor** read as melee-only, got armed with its melee weapon,
    # and its printed ranged row then refused. The wide sweep at
    # `99882f423` found exactly two: `m2614a2` and `m5361a2`, both
    # `reach=ranged` on `action=minor`, both `usable=False requirement
    # not met`. A `--sample 3000` had not reached either.
    #
    # So the shape question is about the creature's **whole card**, which
    # is what the `Equipment :` line is about too. `_basic` and
    # `_ranged_basic` stay what they are -- they answer "which row is its
    # basic attack", a different question with its own `STANDARD` reason.
    shapes = {
        getattr(declared.reach, "kind", "")
        for a in stock.abilities
        if (declared := REGISTRY.get(a["ref"])) is not None
        and declared.attack is not None
    }
    want_melee = bool(shapes & {"melee", "reach"})
    want_ranged = bool(shapes & {"ranged", "area_burst", "close_blast"})
    melee = [p for p in mine if p.melee][:1]
    # **`thrown` as well as `ranged`, which is `#1747`.** `Weapon.ranged`
    # is *"can this be fired"* and `Weapon.thrown` is *"how far does it go
    # when thrown"* -- `Gear.thrown`'s docstring says the two are
    # deliberately different questions, and they are, everywhere else. The
    # question HERE is a third one: does this printed line cover the ranged
    # shape? A javelin, a handaxe, a trident and a dagger cannot be fired
    # and are a perfectly good ranged attack, so for this question they do.
    #
    # Measured: of the 413 heroic blocks the both-shapes rule empties,
    # **191** carry a throwable weapon and were being read as having no way
    # to attack at range at all. `m2053` carries a dagger and a rapier,
    # which is why `#1703`'s three real rows -- two wanting the rapier, one
    # a scimitar -- held nothing rather than holding the wrong thing.
    #
    # **A weapon that fires is still preferred**, so a line carrying a bow
    # and a dagger grips the bow: the firing weapons are taken first and
    # the throwable ones only as a fallback. Without that ordering a
    # creature with both would have thrown its dagger while the bow sat on
    # the belt, which is worse than the state this fixes.
    shot = ([p for p in mine if p.ranged is not None]
            or [p for p in mine if p.thrown])[:1]

    # **Every shape the creature attacks in has to be covered, or it holds
    # nothing**, and this is the half the first draft got wrong. Measured
    # at `audit --sample 3000` with a per-shape grip instead:
    #
    #     1 newly silent, 9 newly unusable, 0 raises
    #
    # and **8 of the 9 were the same thing** -- a `reach=ranged` row on a
    # creature whose line carries only a melee weapon (`m2643a1` with a
    # katar, `m4374a2` with a scimitar, `m5084a2` with a battleaxe).
    # Empty-handed those rows fall back to the engine's generic ranged
    # basic and work; hand the creature an axe and the printed shot
    # refuses, because you cannot fire an axe.
    #
    # So the `Equipment :` line is not merely inventory -- it is
    # **incomplete**, and a block whose ranged attack names no ranged
    # weapon is the common case. Covering one shape and stranding the
    # other makes the creature strictly worse off than the empty hands it
    # had before, which is a regression however correct it looks locally.
    #
    # This is the ruling's own fallback read across *all* of how the
    # creature attacks rather than one shape of it: *"falling back to the
    # third for creatures where nothing carried matches how they
    # attack."*
    # **One weapon, and only when the creature attacks in one shape.**
    #
    # `Gear.__post_init__` wields the first thing that can be swung or
    # fired and **stows the rest** -- by design and rightly, because a pair
    # of hands makes one grip, and `#268` records what happened when it did
    # not (a fighter holding two implements with every melee row refused).
    #
    # So handing a creature a melee weapon *and* a bow does not arm it
    # twice: one goes on the belt, and `Gear.held` is `weapons` minus
    # `stowed`, so that shape's rows refuse. Measured on `m168`, which
    # carries a warhammer and a crossbow: the crossbow is two-handed, it
    # is the one stowed, and the creature's printed ranged attack is then
    # unusable where empty hands left it working.
    #
    # Giving it both is therefore strictly worse than giving it one, and
    # giving it one is worse than nothing whenever the other shape is
    # printed -- which is why this arms only the creatures that attack in
    # a single shape. Measured at `audit --sample 3000`, the
    # cover-one-shape version cost 1 newly silent and 9 newly unusable,
    # and 8 of those 9 were a `reach=ranged` row on a creature carrying
    # only a melee weapon.
    #
    # This is the ruling's own fallback -- *"falling back to the third for
    # creatures where nothing carried matches how they attack"* -- read
    # across all of how the creature attacks rather than one shape of it.
    # **Both shapes, and now it depends on what the line carries.**
    # `#1696` gave `Gear` a slung state: a shooter costs no hand, so a
    # blade can be wielded beside it and BOTH printed lines work. That was
    # impossible before -- one grip meant whichever hand you filled
    # refused the other shape, which is why this emptied the hands.
    #
    # **Only when the line actually carries both**, which is what the
    # `#1655` measurement above is really about. Its "9 newly unusable"
    # were 8 of one thing: a creature whose line carries only a melee
    # weapon and whose printed shot then refuses, because you cannot fire
    # an axe. Slinging cannot help those -- there is no shooter to sling
    # -- so an incomplete line keeps its empty hands and the generic
    # ranged basic it falls back to.
    #
    # Measured: of the 717 two-shape blocks this used to empty, **184**
    # carry both kinds (161 heroic) and 533 carry one.
    if want_melee and want_ranged and not (melee and shot):
        return Gear()
    # **One weapon may serve both shapes**, which `thrown` makes possible
    # and `ranged` never did: a dagger is swung or thrown, so `melee` and
    # `shot` can be the same printed weapon and handing it over twice would
    # put two of it in `Gear.weapons`. `m4592` and `m5029` carry exactly
    # one dagger and are the worked cases.
    hands: list = ([*melee, *(p for p in shot if p not in melee)]
                   if want_melee and want_ranged
                   else melee if want_melee else shot if want_ranged else [])
    if not hands:
        # Nothing carried matches how this creature attacks, so there is
        # no honest grip to put it in -- and empty hands is the state the
        # engine already treats as fine.
        return Gear()
    # **`properties` is NOT carried across, and that is a printed-number
    # rule rather than caution.** A stat block prints its own damage and a
    # monster critical is max dice plus the modifier; the book's monster
    # math does not apply weapon properties. `m4851a2` is the worked case
    # and `replay` caught it: its printed damage is `1d12 + 4`, so a crit
    # is 16, and handing it the greataxe it carries -- which is
    # `high crit` -- made the same crit roll **27**. That is eleven points
    # the page does not print, on every greataxe-carrying monster in the
    # game, which is the root `CLAUDE.md`'s *"the printed row wins"* read
    # from the losing side.
    #
    # What the grip is **for** is that the creature is holding the thing:
    # `c.wielding`, `Gear.main`, a Requirement naming a weapon, and the
    # reload `#1220` wants. None of those need the property set, and
    # `damage` and `proficiency` are carried only because a monster
    # attack never reads them -- `replay`'s one other divergence is
    # `AttackResult.weapon` going from `''` to the ref, with the same
    # natural, the same total and the same damage.
    #
    # **THE REST OF THE LINE GOES ON THE BELT RATHER THAN NOWHERE**, which
    # is `#1706`'s step two and `#1703`'s whole ask. Camille's ruling,
    # verbatim:
    #
    #   > *"I think we need to make rules for humanoid monsters to actually
    #   > use the equipment in their statblock. It should follow similar
    #   > rules to characters. Drawing a weapon is a minor action.
    #   > Sheathing a weapon is a minor action."*
    #
    # Under that ruling what a creature holds is **state that changes
    # during the fight**, so `melee[:1]` and `shot[:1]` stop being a
    # decision about which weapon the creature owns and become only a
    # decision about which one starts in its hand. `m934` carries a sling,
    # a short sword and a pike; it opens holding the first of each kind and
    # the pike is a minor action away, where before it did not exist.
    #
    # **`stowed` is non-empty, which is what keeps `__post_init__` out of
    # it.** That method wields `weapons[0]` and stows the rest *only when
    # nothing is stowed yet* -- so passing the grip explicitly is the whole
    # mechanism, and `Gear.held` is `weapons` minus `stowed`, so the hand
    # is exactly what the shape match chose.
    #
    # **This changes no creature's grip**, which is the measurement that
    # makes it safe: `held` is the same set it was, the extras are
    # reachable rather than held, and the docstring's own warning -- *"a
    # stowed sword reads as a creature standing there unable to fight"* --
    # was about stowing EVERYTHING, which is the `return Gear()` branches
    # above and is untouched.
    grip = {p.ref for p in hands}
    carried = [*hands, *(p for p in mine if p.ref not in grip)]
    return Gear(
        weapons=[
            Weapon(ref=p.ref, slug=p.slug, damage=p.damage,
                   proficiency=p.proficiency, reach=p.reach, ranged=p.ranged,
                   thrown=p.thrown, group=p.group, category=p.category)
            for p in carried
        ],
        stowed={p.ref for p in carried if p.ref not in grip},
    )


def _lay_regeneration(world: World, eid: int, ref: str, row) -> None:  # noqa: ANN001
    """A printed `Regeneration N`, applied where the stat block prints it.

    **Camille's call, and it corrects an argument I had made against it.**
    I had proposed a `query.printed_regeneration` each trait row would read,
    on the grounds that a loader-applied version would double-pay beside
    rows writing their own. Camille's read was that regeneration is a
    property of the creature like `resist`, `vulnerable` and `immune`, and
    belongs stored and applied the same way. Measured afterwards, which is
    the order it should have been done in:

        69 monsters print a Regeneration
        62 `c.regeneration(` call sites in content/
         1 sits on a creature that prints one -- `m2068a3`, which SUPPRESSES it
         0 rows on those 69 write their own amount

    So there was nothing to double-pay and nothing to migrate, and the state
    being fixed is worse than the one I was guarding against: **all 69
    regenerated not at all**, silently, and the row whose clause suppresses
    its own regeneration had nothing to suppress.

    **One mechanism, not two.** This calls the same `c.regeneration` the 62
    content rows call rather than growing a parallel component the turn loop
    would also have to read -- so `while_bloodied`, the `ev.ghost` guard and
    the suppression flag behave identically whether a stat block printed the
    line or a power granted it. The ref is synthetic (`<ref>:regen`) because
    the printed line is a trait with no card of its own, and `drivers.py`
    builds Casts the same way.

    The suppression comes out of the database beside the amount, which is
    what makes this honest rather than over-applying: of the 40 that print a
    clause, 23 name a damage type and 11 a weapon property. The 6 printing
    "while exposed to direct sunlight" get the unconditional amount and are
    named in `etl.monster.SUNLIGHT` as a known exception, because nothing on
    the board models sunlight and every fight this engine runs is indoors.
    """
    amount = row["regeneration"] or 0
    if not amount:
        return
    from combat_engine.engine.cast import Cast
    from combat_engine.engine.durations import When

    types = tuple(
        DamageType(t)
        for t in json.loads(row["regen_unless_damaged_by"] or "[]")
        if t in DamageType._value2member_map_
    )
    Cast(world=world, me=eid, ref=f"{ref}:regen").regeneration(
        amount,
        until=When.ENCOUNTER,
        unless_damaged_by=types,
        unless_struck_by=row["regen_unless_struck_by"] or "",
    )


#: Printed, stored, and never paid: no creature here ever saves against being
#: thrown off a mount. One card prints it (m4031). #2048.
_NEVER_SAVED_AGAINST = frozenset({"dismounted"})


def _saves_against(word: str, ctx: dict) -> bool:
    """Is this throw against what the printed line calls `word`?"""
    if word == "ongoing":
        return bool(ctx.get("ongoing"))
    if word in ("charm", "fear", "poison"):
        return Keyword(word) in ctx.get("keywords", ()) or (
            word == "poison" and DamageType.POISON in ctx.get("dtypes", ()))
    return Condition(word) in ctx.get("conditions", ())


def _action_points(ref: str, row) -> int:  # noqa: ANN001
    """The card's own number, and by rank where it prints none. #2054.

    16 elites and one solo of level 13 or under have no such line. 15 of the 17
    have no saving throw line either, and the other 676 elites and solos all
    print a number. So a missing line reads as a page left short and not as
    "none", but nothing here can prove it.
    """
    if "action_points" not in row:
        raise RuntimeError(
            "data/game.db is older than this code (no monster.action_points):"
            " rebuild it")
    if row["action_points"] is not None:
        return row["action_points"]
    return 2 if row["solo"] else 1 if row["elite"] else 0


def rank_of(ref: str) -> str:
    """`minion`, `elite`, `solo` or `standard`, by the stat block."""
    try:
        row = load(ref).row
    except KeyError:
        return "standard"
    return next((name for name in ("minion", "elite", "solo") if row.get(name)), "standard")


def _lay_saves(world: World, eid: int, ref: str, row) -> None:  # noqa: ANN001
    """The printed `Saving Throws` line, as standing bonuses. #2048.

    Each number is the whole bonus to that throw, so "+2 (+7 against charm)"
    is 7 against a charm and not 9. The narrower one is laid as the 5 it adds.
    """
    from combat_engine.engine.components import Mod

    if "saves" not in row:
        raise RuntimeError(
            "data/game.db is older than this code (no monster.saves):"
            " rebuild it")
    printed = json.loads(row["saves"] or "{}")
    plain = printed.pop("all", 0)
    narrow = {w: n for w, n in printed.items() if w not in _NEVER_SAVED_AGAINST}
    # Asked now, so a word nobody can test stops the spawn and not a throw.
    for word in narrow:
        _saves_against(word, {})

    def best(ctx: dict) -> int:
        return max((n for w, n in narrow.items() if _saves_against(w, ctx)),
                   default=plain)

    mods = world.need(eid, Mods).items
    if plain:
        mods.append(Mod(what="save", value=plain, label=f"{ref}:saves"))
    for total in sorted(set(narrow.values())):
        mods.append(Mod(
            what="save", value=total - plain, label=f"{ref}:saves",
            when=lambda ctx, total=total: best(ctx) == total))


#: What a variable resistance may be to, by the glossary. #2202.
_VARIES = (DamageType.ACID, DamageType.COLD, DamageType.FIRE,
           DamageType.LIGHTNING, DamageType.THUNDER)


def _lay_standing(world: World, eid: int, ref: str, row) -> None:  # noqa: ANN001
    """What the `Resist` line prints beside types of damage. #2202.

    **A variable resistance is taken up once a blow of such a type has landed**,
    for that type. The glossary lets the creature choose at any time; this is
    how the later cards print it, and nobody has to guess what is coming. The
    next use replaces the last: only one type at a time.
    """
    if "standing" not in row:
        raise RuntimeError(
            "data/game.db is older than this code (no monster.standing):"
            " rebuild it")
    printed = json.loads(row["standing"] or "{}")
    if not printed:
        return
    from combat_engine.engine.cast import Cast
    from combat_engine.engine.durations import When
    from combat_engine.engine.events import DamageApplied
    from combat_engine.engine.query import alive

    if printed.get("insubstantial"):
        Cast(world=world, me=eid, ref=f"{ref}:insubstantial").insubstantial(
            on=eid, until=When.ENCOUNTER)
    amount = printed.get("variable", 0)
    if not amount:
        return
    left, now = printed["uses"], None
    cast = Cast(world=world, me=eid, ref=f"{ref}:variable")

    def struck(ev: DamageApplied) -> None:
        nonlocal left, now
        if ev.target != eid or ev.amount <= 0 or left <= 0 or not alive(world, eid):
            return
        held = world.need(eid, Defences)
        kind = next((t for t in ev.types() if t in _VARIES and t not in held.immune
                     and held.resist.get(t, 0) < amount and not held.vulnerable.get(t)),
                    None)
        if kind is None:
            return
        if now is not None:
            world.effects.end(now, "another type")
        left -= 1
        now = cast.resist(amount, kind, until=When.ENCOUNTER)

    world.bus.on(DamageApplied, struck, owner=eid)


def _basic(stock: Stock) -> str:
    """Which of a monster's abilities is its basic attack.

    An opportunity attack is a melee basic attack, so a monster with nothing
    declared has to fall back on the engine's own -- which uses Strength and
    a notional weapon, and will be wrong for an artillery monster. Better
    wrong than silent: the alternative is a monster that never once responds
    to somebody walking away from it, and nothing in a log says so.
    """
    from combat_engine.engine.basic import MELEE

    for a in stock.abilities:
        if a["ref"] in REGISTRY and a["section"] == "standard":
            declared = REGISTRY[a["ref"]]
            # It has to *be* an attack. A stat block whose only standard
            # melee row is an Effect line got that row named as its basic,
            # which dropped the engine's own melee basic out of `Powers.all`
            # -- so the creature had no attack at all, not even an
            # opportunity attack, which is the exact silence this exists to
            # prevent. And a body calling `c.basic()` called itself.
            if (
                declared.action is ActionType.STANDARD
                and declared.reach.kind == "melee"
                and declared.attack is not None
            ):
                return a["ref"]
    return MELEE


def _ranged_basic(stock: Stock) -> str:
    """Which of a monster's abilities is its *ranged* basic attack.

    `Powers.ranged` existed and its docstring said "Empty for a monster, whose
    ranged attacks are its own printed rows" -- which is true of where the rows
    live and wrong as a conclusion. In the stat-block convention a monster's
    at-will attacks **are** its basic attacks: the melee at-will is its melee
    basic and the ranged at-will its ranged basic. So the information was always
    there and only the read was missing, and every row saying "it makes a ranged
    basic attack" swung the engine's generic bow instead. #397.

    Empty where the creature prints no ranged at-will, which leaves
    `Cast.basic`'s existing fallback in place -- the same "better wrong than
    silent" trade `_basic` makes above, and for a far rarer case: a creature
    with no ranged attack is not often told to make one.

    First in `stock.abilities` order where there are two, matching `_basic`
    exactly rather than inventing a second rule.
    """
    for a in stock.abilities:
        if a["ref"] in REGISTRY and a["section"] == "standard":
            declared = REGISTRY[a["ref"]]
            if (
                declared.action is ActionType.STANDARD
                and declared.reach.kind == "ranged"
                and declared.attack is not None
            ):
                return a["ref"]
    return ""


# -- a beast companion, whose numbers are a formula rather than a total ------


#: The printed stat block of one beast companion category, parsed.
#:
#: A companion's page is written as a *formula* -- "AC 14 + level", "Hit
#: Points: 14 + 8 per level", "Attack Bonus: Level + 4" -- where a monster's
#: is a finished total. That is the only real difference, and it is why this
#: cannot go through `load`/`spawn`: there is no level on the page to take
#: back out, so the constant is already the level-free number the engine
#: wants.
@dataclass
class Block:
    ref: str
    scores: dict[Ability, int]
    size: Size
    speed: int
    modes: dict[str, int]
    defences: dict[object, int]
    hp_base: int
    hp_per_level: int
    attack: int
    damage: str
    ability: Ability
    trained: frozenset[str] = frozenset()


_SCORES = (
    ("Strength", Ability.STR), ("Constitution", Ability.CON),
    ("Dexterity", Ability.DEX), ("Intelligence", Ability.INT),
    ("Wisdom", Ability.WIS), ("Charisma", Ability.CHA),
)  # fmt: skip
_DEFENCES = (("AC", AC), ("Fortitude", FORT), ("Reflex", REF), ("Will", WILL))


def companion(ref: str) -> Block:
    """One companion category's numbers, read off its printed block."""
    db = game()
    row = db.execute(
        "SELECT spec FROM companion WHERE ref = ? AND kind = 'companion'", (ref,)
    ).fetchone()
    if row is None:
        raise KeyError(f"no companion {ref}")
    spec = row["spec"]

    def one(pattern: str, default: int = 0) -> int:
        found = re.search(pattern, spec)
        return int(found.group(1)) if found else default

    hp = re.search(r"Hit Points: (\d+) \+ (\d+) per level", spec)
    die = re.search(r"Damage: (\d+d\d+)", spec)
    # Which ability its own damage line adds. Three of the eight categories
    # are Dexterity and the rest Strength, and taking Strength for all of
    # them is a point or two of damage quietly missing on the fast ones.
    mod = re.search(r"\+ (Strength|Dexterity|Constitution|Wisdom) modifier damage", spec)
    size = re.search(r"Size: (\w+)", spec)
    skills = re.search(r"Trained Skills?: (\w+(?:, \w+)*)", spec)
    return Block(
        ref=ref,
        scores={a: one(word + r" (\d+)", 10) for word, a in _SCORES},
        size=SIZES.get((size.group(1) if size else "medium").lower(), Size.MEDIUM),
        speed=one(r"Speed: (\d+) squares", 6),
        modes={
            k.lower(): int(v)
            for k, v in re.findall(r"(fly|swim|climb|burrow) (\d+)", spec, re.I)
        },
        defences={d: one(word + r" (\d+) \+ level", 10) for word, d in _DEFENCES},
        hp_base=int(hp.group(1)) if hp else 10,
        hp_per_level=int(hp.group(2)) if hp else 8,
        attack=one(r"Attack Bonus: Level \+ (\d+)", 4),
        damage=die.group(1) if die else "1d8",
        ability=Ability.DEX if mod and mod.group(1) == "Dexterity" else Ability.STR,
        trained=frozenset(skills.group(1).lower().split(", ")) if skills else frozenset(),
    )


#: How a block's printed hit points read. Four expressions cover all 88 and
#: three of them are **relative to the summoner**, which is why `hp` is a text
#: column and this is a lookup rather than an int. #459.
_AS_HP = {
    "your bloodied value": lambda h: max(1, h.max_hp // 2),
    "your healing surge value": lambda h: max(1, h.surge_value),
}
#: "your defenses + 2", "your defenses -2", or "your defenses, not
#: including..." -- the offset, or 0.
#:
#: **The sign is captured.** The first version read `\+\s*(\d+)` and silently
#: missed the two blocks that print a *penalty*, giving a summon two points
#: more defence than its page allows on every defence it has. 16 print a
#: plus, 2 a minus, 61 no offset at all.
_AS_BONUS = re.compile(r"your defenses\s*([+-])\s*(\d+)", re.I)


def spawn_associate(
    world: World,
    ref: str,
    square: tuple[int, int],
    *,
    of: int,
    team: Team | None = None,
) -> int:
    """Put a summon, mount or companion on the board from its own block. #459.

    **Its numbers are the summoner's**, which is the whole reason this cannot
    be `spawn`. 79 of the 88 blocks print "Defenses your defenses + 2" and 67
    print "HP your bloodied value" -- so the block is a *rule for deriving*
    a stat line, and the creature it derives from is not known until something
    summons it.

    So `of` is required rather than defaulted. A summon with nobody to read
    is not a summon, and defaulting it would produce a creature with the
    engine's own floor numbers and no sign anything was wrong.

    The 9 blocks that print absolute defences use them, and `scale="monster"`
    for the same reason `spawn_companion` does: the page gives a finished
    total and `Scaling` decides what the level term is worth.
    """
    from combat_engine.engine.basic import BEAST
    from combat_engine.engine.components import (
        Conditions,
        Defences,
        Mods,
        Summon,
    )
    from combat_engine.engine.query import team as side_of

    db = game()
    row = db.execute(
        "SELECT kind, size, hp, defences, ac, fort, ref_def, will, speed"
        " FROM associate WHERE ref = ?", (ref,)
    ).fetchone()
    if row is None:
        raise KeyError(f"no associate {ref}")

    mine = world.get(of, Health)
    theirs = world.get(of, Defenses)
    level = (st.level if (st := world.get(of, Stats)) else 1)

    printed = (row["hp"] or "").strip().lower()
    if printed in _AS_HP and mine is not None:
        hp = _AS_HP[printed](mine)
    elif printed.isdigit():
        hp = max(1, int(printed))
    else:
        # **1, not the engine's floor.** Twelve elemental companions print
        # "HP 1; a missed attack never damages the companion" and the rest of
        # the unparsed tail is prose. A creature whose block says 1 has 1.
        hp = 1

    if row["ac"] is not None:
        values = {AC: row["ac"], FORT: row["fort"],
                  REF: row["ref_def"], WILL: row["will"]}
        scale = "monster"
    else:
        m = _AS_BONUS.search(row["defences"] or "")
        bonus = (int(m.group(2)) * (-1 if m.group(1) == "-" else 1)) if m else 0
        base = theirs.values if theirs is not None else {}
        values = {d: base.get(d, 10) + bonus for d in (AC, FORT, REF, WILL)}
        scale = theirs.scale if theirs is not None else "pc"

    eid = world.spawn(
        Ident(ref=ref, role=(row["kind"] or "").strip().lower()),
        Position(square=square,
                 size=SIZES.get((row["size"] or "medium").lower(), Size.MEDIUM)),
        Side(team=team or side_of(world, of) or Team.PC),
        Stats(level=level, scores={}),
        Defenses(values=values, scale=scale),
        Health(max_hp=max(1, hp), surges=0, dies_at_zero=True),
        Movement(speed=row["speed"] or 6),
        Defences(),
        Conditions(),
        Mods(),
        Budget(),
        Powers(known=[], basic=BEAST),
    )
    place(world, eid, square)
    # **Only a summoned creature gets `Summon`, which `#1289` asked for as
    # one unconditional line.** `Cast` adds it at both of its own summon
    # paths, and a row calling this directly -- correctly, since `c.summon`
    # also joins the initiative order and a creature printing "it lacks
    # actions of its own" must not -- produced a summon that
    # `query.is_summoned` answered False about.
    #
    # Unconditional would have been wrong, and `is_summoned`'s own
    # docstring says why: `i3422p1` lists a beast and a summoned creature
    # as **two different things**, so the wider "every companion and
    # servant" reading cannot be what the card means. This table holds
    # both -- 62 `summoned creature` against 6 `mount`, 4 `animal
    # companion`, 12 `elemental companion` and 4 `fey beast companion` --
    # so 26 of the 88 would have started answering True to a question
    # about summons.
    #
    # The `kind` is already read for `Ident.role` above, so this costs no
    # second query.
    #
    # **`ref` is the associate block's, not the calling row's, and that
    # differs from `Cast`'s two paths on purpose.** `Cast` records
    # `Summon(by=self.me, ref=self.ref)` -- the row that summoned -- and
    # this function does not know its caller. `by` is what `is_summoned`
    # narrows on (*"a creature **you** summoned"*), and that is exact
    # either way; `ref` is informational here. A row that wants its own
    # ref recorded can add the component after calling this, which
    # `i2714p1` already does and which overwrites rather than duplicating.
    if (row["kind"] or "").strip().lower() == "summoned creature":
        world.add(eid, Summon(by=of, ref=ref))
    return eid


def spawn_companion(
    world: World,
    ref: str,
    square: tuple[int, int],
    *,
    team: Team = Team.PC,
    level: int = 1,
) -> int:
    """Put a beast companion on the board with the numbers off its page.

    Its defences are stored the way a monster's are -- `scale="monster"`, so
    `Scaling` decides what the level term is worth -- which needs the
    constant the printed formula would give at level 1. "AC 14 + level" is
    15 at level 1 and `printed_monster(1)` is 0, so the stored number is the
    constant plus one.

    The attack line is the one thing the engine cannot take straight. A
    character's bonus is built up from parts (`_attack_bonus`) and this page
    prints a finished total, so the difference is laid on as a standing
    untyped modifier: the beast then rolls "Level + 4" and nothing else has
    to know the block exists.
    """
    from combat_engine.engine.basic import BEAST
    from combat_engine.engine.components import Mod, Skills

    block = companion(ref)
    hp = max(1, block.hp_base + block.hp_per_level * level)
    printed = world.scaling.trim(level + block.attack, level)
    built = world.scaling.pc(level) + (block.scores[block.ability] - 10) // 2
    eid = world.spawn(
        Ident(ref=ref),
        Position(square=square, size=block.size),
        Side(team=team),
        Stats(level=level, scores=dict(block.scores)),
        Defenses(values={d: v + 1 for d, v in block.defences.items()}, scale="monster"),
        Health(max_hp=hp, surges=1, dies_at_zero=True),
        Movement(speed=block.speed, modes=dict(block.modes)),
        Defences(),
        Conditions(),
        Mods(items=[Mod(what="attack", value=printed - built, label=ref)]),
        Budget(),
        Powers(known=[], basic=BEAST),
        Skills(trained=block.trained),
    )
    place(world, eid, square)
    return eid


#: Monsters nothing may field, and why. **Checked against the compendium
#: before being listed here**, because the importer reading a block wrongly
#: and the block itself being odd are different faults with different fixes.
#:
#: `m3561` is deliberately *not* here. It is a level 4 minion with AC 32 and
#: attack +13, which reads as an extraction fault and is not one -- the page
#: prints exactly those numbers. An outlier in the source is somebody else's
#: decision and this engine's job is to reproduce it.
UNUSABLE: dict[str, str] = {
    # Every number zero -- AC, all three non-AC defences, and hit points --
    # with no role. Not an empty row: four of its abilities parsed, so the
    # block yielded its powers and nothing for its stat line. A creature with
    # AC 0 and 0 hit points is not a fight.
    "m5452": "stat line parsed to all zeroes, including hit points",
    # Level 4 minion carrying AC 30 and non-AC defences of 26-28, which is
    # paragon maths twelve above where level 4 sits. Unlike `m3561` the page
    # does not print these, so something read the wrong block.
    "m3640": "defences are twelve above its level and the page does not say so",
    # A conjured block (#601) whose card states every number as an
    # expression in its conjurer's -- "HP your bloodied value",
    # "Initiative as conjurer", "+Intelligence +2 vs AC". So the zeroes
    # are truthful and the block is a *rule for deriving* a stat line.
    #
    # **This entry is documentation, not a gate**: `usable` is read by
    # `pick` and `loader.spawn` does not check it, so what keeps this
    # creature off a board of its own is that nothing draws it directly --
    # `i509p1` summons it through `Cast.summon_inline`, which derives the
    # numbers rather than reading them.
    #
    # **The note here used to say the defences were printed nowhere, and
    # that was wrong twice.** `#603` concluded "no derivation anywhere" on
    # searches run over the **item's entry**; `compendium.Glossary` entry
    # 85, *Summoning*, prints *"the summoned creature's defenses equal the
    # summoner's"* and *"maximum hit points equal the summoner's bloodied
    # value"*. And `dsl.Summon` has implemented exactly that all along --
    # `defences` is an **offset** from the summoner's, so a printed
    # `AC 0, Fortitude 0, Reflex 0, Will 0` is an offset of zero and not a
    # missing number. `i509p1`'s `defect=` is gone and the item is back in
    # play.
    "m509c0": "its stat line is a derivation from its conjurer, not numbers of "
              "its own -- so it is not a creature to field alone; #603",
}


def defective(ref: str) -> str:
    """Why this monster cannot be fielded, when one of its own rows cannot be.

    **Camille's rule: a defective ability defects the whole monster.** A stat
    block with one ability the compendium never gave us is not a monster missing
    a detail -- it is a monster that would walk onto every board without the
    thing its card is *about*, with nothing saying so. That is the silently-false
    shape this repository is organised against, and the three creatures it
    currently applies to each have the defect on an attack.

    **Derived from the rows, never listed again.** `defect=` on the row is the
    one place the fact lives, so a second list cannot go stale against it -- the
    mistake `UNUSABLE` would invite if a human had to keep both in step. Returns
    the row's own reason, prefixed with the ref, or `""`.

    A `todo=` or `dropped=` row does **not** reach here, deliberately: those say
    somebody can finish the row, so the monster is unfinished rather than wrong.
    #360.

    **This used to add "and `pick` already declines to offer a stat block
    whose abilities are not all written", which was false for `todo=`.**
    `pick` tested `usable()` and `load().missing`, and a marked row passes
    both -- so 40 of 2,601 offered creatures carried an ability refused in
    play. `unfinished` is that test, added in `#1694`; the division of
    labour this docstring argues for is right, it just had no second half.

    **Now one line over `dsl.entry_defect`**, which generalised this rule to
    every kind of entry on Camille's call (#600). The prefix walk this used
    to do also missed a conjuration: `startswith("m1932c0a")` is right but
    `startswith("m1932a")` matched nothing for `m1932c0`'s rows, so a
    defective conjured ability would not have defected its block.
    """
    return entry_defect(ref)


_UNFINISHED: dict[str, str] | None = None


def _index_unfinished() -> None:
    """One pass over `REGISTRY`, keyed by entry. See `unfinished`."""
    global _UNFINISHED
    found: dict[str, str] = {}
    for row, p in sorted(REGISTRY.items()):
        if p.todo:
            found.setdefault(entry_of(row), f"{row}: {', '.join(p.todo)}")
    _UNFINISHED = found


def forget_unfinished() -> None:
    """Drop the index, for a plant that adds or clears a `todo=` row."""
    global _UNFINISHED
    _UNFINISHED = None


def unfinished(ref: str) -> str:
    """Why this entry is not finished enough to field, or `""`.

    **Unfinished, not wrong, which is why this is not in `usable`.** That
    function composes three judgements that all mean *this is wrong* --
    `UNUSABLE`, `defective`, `entry_defect_column`. A `todo=` row says the
    opposite: somebody can finish it. So the two belong apart, and
    `defective`'s own docstring is where the division is argued.

    What it is for is the half that docstring **claimed `pick` already
    did**: *"`pick` already declines to offer a stat block whose abilities
    are not all written."* It did not. `todo=` is refused at play time and
    the row still has a function, so `usable()` and `load().missing` both
    pass it, and the creature walked onto boards with the ability its card
    is about contributing nothing and nothing saying so. Measured before
    this existed: **40 of the 2,601 creatures `pick` offers** carried one.
    `#1694`.

    **`dropped=` is deliberately NOT here**, and that is the whole scope of
    the fix. A dropped row plays with one clause missing, so the creature
    is approximately the printed thing; a `todo=` row is refused outright,
    so it is not. 119 offered creatures carry a `dropped=` ability and all
    119 stay.

    **The cost was measured per level and per rank before landing**, because
    a band with one solo in it could have emptied. It does not: the worst
    cell is level-8 solo at 8 offered and 1 lost, and no cell drops below 7.
    40 of 2,601 overall, 1.5%.

    Keyed by entry via `entry_of`, so a conjuration's rows answer for the
    conjuration rather than for a parent that is not a monster row --
    `m1663c0a0` keys on `m1663c0`, which is the row `monster` actually
    holds. Indexed once on first ask for `entry_defect`'s reason: `pick`
    walks every creature in a level band, so a scan of 23,000 rows per
    candidate is not something to put there.

    Returns the offending row's reason prefixed with its ref, or `""`.
    """
    if _UNFINISHED is None:
        _index_unfinished()
    assert _UNFINISHED is not None
    return _UNFINISHED.get(entry_of(ref), "")


def entry_defect_column(ref: str) -> str:
    """What the ETL recorded against this whole stat block, or `""`.

    **The third source of "unfit", and the only one that can speak for an
    entry with no rows written.** `UNUSABLE` is hand-kept and `defective`
    derives from `defect=` on a row; both need somebody to have looked at the
    creature. A real attack that lost its defence's name is visible in the
    compendium before any row exists, so `etl/build._malformed_attack` writes
    it at import.

    Most of what it used to mark was a roll the import had made up, in front
    of a card that points to another power. Those came back on 2026-12-23,
    #612:

    > *"There is no problem with these, and it makes me concerned that others
    > of the same pattern were excluded. The reason that these have no attack
    > roll is because they direct to another power which does."*
    """
    row = game().execute(
        "SELECT defect FROM monster WHERE ref = ?", (ref,)
    ).fetchone()
    return (row["defect"] or "") if row else ""


#: Tokens that reach `monster.immune` and are **never** an immunity.
#:
#: `insubstantial` is in the `Condition` enum -- the engine models being
#: insubstantial as a condition -- so it matches the vocabulary and would
#: be read as *"immune to being made insubstantial"*. It is nothing of the
#: kind. Measured over every row whose column yields a bare
#: `insubstantial` segment:
#:
#:     printed AFTER the word `Resist`   22 of 22
#:     printed before it                  0
#:
#: The lines read *"Immune disease, poison; Resist 10 necrotic,
#: insubstantial; Vulnerable 5 radiant"* -- the creature **is**
#: insubstantial, which is a defensive property, and the comma and
#: semicolon split dragged the token into the immune list.
#:
#: **It is INERT as of the capture bound, measured.** The rebuild that
#: landed `#1659`/`#1684` took the rows yielding a bare `insubstantial`
#: token from **22 to 0**, because the Resist clause no longer arrives
#: inside the Immune one. Kept rather than deleted, for the reason the
#: `;` split above it is kept: it costs nothing and it is the thing that
#: would catch the next import that crams something. Its arm in
#: `drivers.crammed_immune` now passes for the right reason instead of
#: the stopgap one.
#:
#: **The history, and why the set existed.** The real fault was `#1659`:
#: the importer captures the Immune clause to the end of the line, so the
#: Resist and Vulnerable clauses arrive inside it. Once that bound lands
#: there will be no resist tokens here and this set becomes inert -- which
#: is why `drivers.crammed_immune` asserts the exclusion rather than
#: leaving it to be noticed. Removing it before the bound lands would hand
#: 22 creatures an immunity no page prints. #1685.
_NOT_AN_IMMUNITY = frozenset({"insubstantial"})


def usable(ref: str) -> bool:
    """Is this monster fit to put on a board?

    Three ways to be unfit and they answer different questions: `UNUSABLE` is
    a stat line somebody judged wrong by hand, `defective` is a row whose own
    `defect=` says it could never be written, and `entry_defect_column` is
    what the ETL saw on the page before anybody wrote a row at all.
    """
    return (
        ref not in UNUSABLE
        and not defective(ref)
        and not entry_defect_column(ref)
    )


def pick(
    level: int, *, role: str | None = None, limit: int = 20,
    rank: str | None = None, minion: bool = False, band: int = 0,
) -> list[str]:
    """Monsters at a level whose abilities are all written.

    **`limit=0` means all of them**, and the caller that fields an encounter
    wants that. The default truncates to the first 20 **by ref**, which is a
    deterministic slice rather than a sample: at level 10 that was 20 of 41
    usable monsters, so four fifths of the written content could never appear
    in a fight. See `story.opposition`.

    A monster is only offered once every ability on its stat block has a
    function, so a fight never quietly leaves out the thing that makes a
    monster interesting -- and never if it is in `UNUSABLE`, which is the
    stronger statement: those are not unfinished, they are wrong.

    **"Has a function" was never the right test and this sentence was false
    for 40 creatures until `#1694`.** A `todo=` row *has* a function -- the
    marker hangs off it -- so `usable()` and `load().missing` both passed
    the creature while the row itself was refused at play time. `unfinished`
    is the third test and asks the question this paragraph was promising.
    `dropped=` still passes, deliberately: that row plays with one clause
    missing, which is approximately the printed creature.

    Conjurations are left out too, and for a third reason again: they are
    perfectly good rows and simply are not encounters.
    """
    db = game()
    # **Not a conjuration.** The book gives some creatures no combat role at
    # all -- what an item conjures, what a ritual calls up, what somebody
    # rides -- and those are not an encounter. 159 of them, nearly all out of
    # `Adventurer's Vault`, and they were eligible until now.
    # **A band, not one level.** Camille's call: a fight may field anything within
    # three levels either way, which is what the printed encounter-building rules
    # allow and is the difference between "two usable solos" and a real choice.
    #
    # **But the band does not cross a tier boundary.** Camille's call,
    # 2026-10-15: *"there's a kind of step change going into paragon tier which
    # makes lvl+3 monsters appropriate WITHIN heroic tier, but not going across
    # to paragon."* Without this the band quietly ignored the step: a level-8
    # party drew up to level 11, a level-10 party up to 13, and a paragon party
    # at 11 reached back down to 8. Three levels of slack is variety inside a
    # tier and a different kind of fight across one.
    lo, hi = max(1, level - band), level + band
    floor_ = (max(1, level) - 1) // 10 * 10 + 1      # 1, 11, 21
    lo, hi = max(lo, floor_), min(hi, floor_ + 9)    # ...10, 20, 30
    sql = ("SELECT ref FROM monster "
           f"WHERE level BETWEEN ? AND ? AND minion = {1 if minion else 0} "
           f"AND conjuration = 0 AND id < {FROM_A_BOOK}")
    params: list = [lo, hi]
    if role:
        sql += " AND role = ?"
        params.append(role)
    # **`rank` is how an encounter paradigm asks for two elites or one solo.**
    # A standard's rank is spelled either way in the source, so the standard case
    # accepts both rather than normalising a column the ETL owns.
    if rank == "standard":
        sql += " AND (rank IS NULL OR rank = 'standard')"
    elif rank:
        sql += " AND rank = ?"
        params.append(rank)
    out = []
    for row in db.execute(sql + " ORDER BY ref", params):
        if (usable(row["ref"]) and not load(row["ref"]).missing
                and not unfinished(row["ref"])):
            out.append(row["ref"])
        if limit > 0 and len(out) >= limit:
            break
    return out
