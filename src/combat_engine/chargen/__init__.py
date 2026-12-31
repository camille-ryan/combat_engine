"""Building a character.

Derived numbers, not stored ones. A level 1 fighter's AC is ten, plus half
its level, plus its armour, plus its shield, and writing that out is shorter
and more honest than recording an 18 that nothing can check.

All eight Player's Handbook classes, to level 10.
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections import Counter
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from functools import cache, partial
from random import Random
from typing import Any, NamedTuple, cast

from combat_engine.armour import ARMOUR, ARMOUR_SPEED
from combat_engine.engine import (
    AC,
    CHA,
    CON,
    DEX,
    FORT,
    INT,
    REF,
    STR,
    WILL,
    WIS,
    Ability,
    ActionPoints,
    Budget,
    Conditions,
    DamageType,
    Defenses,
    Gear,
    Health,
    Ident,
    Initiative,
    Magic,
    Mods,
    Movement,
    Position,
    PowerPoints,
    Powers,
    Side,
    Size,
    Skills,
    Stats,
    Team,
    Weapon,
    World,
)
from combat_engine.engine import Build as BuildState
from combat_engine.engine.equipment import equip
from combat_engine.engine.movement import place
from combat_engine.engine.skills import SKILLS
from combat_engine.engine.types import Usage
from combat_engine.levels import level_of

from .backgrounds import BENEFITS, Benefit
from .picks import kinds_of, recast, taken_for, teachers
from .themes import deal_theme, gives, later

#: The printed armour table lives **below** chargen now, in
#: `combat_engine/armour.py`. Five other readers wanted it and one was the
#: kernel, which made `engine -> chargen` the only edge of its kind in the
#: tree and a documented seam claim false transitively. #852.

#: Armour that lets you add a modifier to AC. Heavy armour does not.
LIGHT = {"cloth", "leather", "hide"}


@dataclass(frozen=True)
class ClassLine:
    """One class's chassis, as its page in the book prints it.

    Every number here was read off the compendium rather than remembered.
    `defences` is a dict because the paladin adds one to all three and a
    single field could not say so.
    """

    name: str
    hp_first: int
    hp_per_level: int
    surges: int
    #: Class bonus per defence: `{"fort": 2}`, or three entries for a paladin.
    defences: dict[str, int]
    armour: str
    #: 0 none, 1 light shield, 2 heavy shield.
    shield: int
    weapons: tuple[Weapon, ...]
    #: The ability most of its powers attack with.
    key: Ability
    scores: dict[Ability, int] = field(default_factory=dict)
    #: The printed proficiency line as bands -- `{"simple:melee",
    #: "military:melee"}`. `weapons` above is one representative weapon per
    #: entry, which answers what a character *holds*; this answers what it is
    #: allowed to hold, which is a different question and the one `#285` was
    #: about. Defaulted because the three hardcoded lines below predate it.
    bands: frozenset[str] = frozenset()
    #: The compendium's own id for this class -- `c3`. `class.ref` has carried
    #: it since `30e72c6`, which was step 1 of #339; this is what lets anything
    #: resolve a class *by* it, which is step 2.
    ref: str = ""
    #: Power points at first level, for a class that augments its powers. What comes
    #: with level is in `POINTS_GAINED`.
    power_points: int = 0
    #: How many rows a slot holds in the spellbook -- what a wizard owns
    #: per prepared power. 0 for a class that prepares nothing.
    spellbook: int = 0
    #: What the class is *for*: defender, striker, leader or controller.
    #: Off the compendium, which carries it on every one of the 25 classes --
    #: 5 defenders, 8 strikers, 7 leaders, 5 controllers -- and `SELECT *`
    #: was already fetching the column and dropping it on the floor.
    #:
    #: The monster half of the same idea is `Monster.role` (artillery, brute,
    #: soldier and the rest), and the pair is what lets either side ask "which
    #: of them is dangerous" instead of only "which of them is hurt".
    role: str = ""
    #: The weapon groups it casts through, for a class whose implement is a blade.
    casts_through: frozenset[str] = frozenset()

    @property
    def armour_bonus(self) -> int:
        return ARMOUR.get(self.armour, 0)

    @property
    def weapon(self) -> Weapon | None:
        return self.weapons[0] if self.weapons else None


# **No `slug` on any of these.** `_table` reads the slug off the `weapon`
# table, which is where the printed name belongs; writing it here would put
# one in tracked source for the sake of a fallback that only runs when there
# is no database at all. The cost is that `query.holding("<weapon>")` cannot
# match by name in that state, which is a luxury when the database is missing.
LONGSWORD = Weapon(ref="w3610", category="military", damage="1d8", proficiency=3,
                   group="heavy blade", hands="one-handed")
MACE = Weapon(ref="w3596",
              category="simple", damage="1d8", proficiency=2, group="mace",
              hands="one-handed")
DAGGER = Weapon(ref="w3594",
                category="simple", damage="1d4", proficiency=3, group="light blade",
                thrown=(5, 10), hands="one-handed",
                properties=frozenset({"light blade", "off-hand"}))
SHORTSWORD = Weapon(ref="w3611",
                    category="military", damage="1d6", proficiency=3,
                    group="light blade", hands="one-handed",
                    properties=frozenset({"light blade", "off-hand"}))
LONGBOW = Weapon(ref="w3631",
                 category="military", damage="1d10", proficiency=2, group="bow",
                 ranged=(20, 40), properties=frozenset({"two-handed"}))
CROSSBOW = Weapon(ref="w3629", category="simple", damage="1d8", proficiency=2,
                  group="crossbow", ranged=(15, 30),
                  properties=frozenset({"two-handed"}))
#: The only crossbow a rogue's page prints. #2151.
HAND_CROSSBOW = Weapon(ref="w3627", category="simple", damage="1d6", proficiency=2,
                       group="crossbow", ranged=(10, 20), hands="one-handed",
                       properties=frozenset({"load free"}))
#: **No `hands=` on an implement, and that is the printed state rather than
#: an omission.** `Weapon.hands` must hold a word the printed weapon table
#: uses, and that table has **no row at all** for any of the eight
#: implements below, nor for the bare fist `w:unarmed` -- only for `w3678`,
#: which is a stat-blocked weapon and does record its grip. There is no
#: `implement` table in `game.db` either, so the number does not exist to
#: copy, and inventing one would be a fact this project did not get from
#: the page.
#:
#: The `w:` refs here are this project's own, for the things the compendium
#: prices as gear rather than tabulating as weapons. That is why the slugs
#: beside them are not lookups into anything.
#:
#: Nothing asks, either: the only reader that wants a hand count is
#: `Gear.suits`, matching a *weapon* proficiency band like the assassin's
#: "simple one-handed melee", and an implement carries no `category` to form
#: such a band from. #562, where the other 10 blanks were real and are now
#: filled.
ROD = Weapon(ref="w:rod", damage="1d4", proficiency=0, group="implement")
#: The two implements nobody was carrying. The class pages print one for
#: the wizard (orbs, staffs, wands, tomes) and one for the cleric and the
#: paladin (holy symbols), and neither chassis held anything -- the wizard
#: held nothing at all. That cost nothing while every implement was plain,
#: and costs an enhancement bonus per fight the moment one is magic, which
#: is the largest bucket of magic items there is.
ORB = Weapon(ref="w:orb", damage="1d4", proficiency=0, group="implement")
HOLY_SYMBOL = Weapon(ref="w:holy-symbol", damage="1d4", proficiency=0,
                     group="implement", worn=True)

#: The three printed weapon categories, longest first so "simple one-handed
#: melee" is read as `simple` and not matched on a bare word.
_CATEGORIES = ("superior", "military", "simple")


def _bands(printed: str) -> frozenset[str]:
    """The printed proficiency line as **bands**, which is what it is.

    `_arms` below turns this same line into one representative weapon per
    entry, which is right for deciding what a character *holds* and wrong for
    deciding what it is *allowed* to hold -- so a fighter dealt a longsword and
    a greataxe was recorded as trained with those two and refused the bonus on
    a warhammer its page plainly grants. #285.

    **A band stays a band and is never expanded into the weapons it covers**,
    which is Camille's call on #436: "if a character has proficiency in all
    simple and military weapons, that should hold true and not be parsed into
    individual proficiencies." So this returns tokens, and
    `Gear.proficient_with` decides coverage against `Weapon`'s own columns.

    Nineteen distinct terms appear across the 25 classes, in three shapes:

        simple melee / military ranged      a category and a reach
        military light blade                a category and a weapon group
        dagger, sling, longsword            one weapon, by its slug

    A bare weapon word is a **slug**, not a name -- `weapon.slug` holds exactly
    these, thirty of them are in `sanitise.RULES_TERMS`, and none is in
    `names.json`. That is this project's own ruling that a weapon type is
    mechanics (#339), which is why matching on the word here is not a leak.

    `simple one-handed melee` is the assassin's and keeps its middle word: it
    is narrower than `simple melee` and reading it as that would hand the
    class two-handed weapons the page withholds.
    """
    out: set[str] = set()
    for part in re.split(r",|\band\b", printed.lower()):
        term = part.strip().rstrip(".")
        if not term:
            continue
        for cat in _CATEGORIES:
            if term.startswith(cat):
                rest = term[len(cat):].strip()
                # A category with nothing after it is every weapon in it.
                out.add(f"{cat}:{rest}" if rest else f"{cat}:")
                break
        else:
            # Not a category, so a single weapon by its printed word.
            out.add(f"weapon:{term.replace(' ', '-')}")
    return frozenset(out)


#: The eight Player's Handbook classes. Numbers off the class pages.
CLASSES: dict[str, ClassLine] = {
    "fighter": ClassLine(
        "fighter", 15, 6, 9, {"fort": 2}, "scale", 2, (LONGSWORD,), STR,
        {STR: 18, CON: 14, DEX: 13, INT: 10, WIS: 12, CHA: 8},
        # "Simple melee, military melee, simple ranged, military ranged"
        bands=_bands("simple melee, military melee, simple ranged, military ranged"),
        ref="c3",
        role="defender",
    ),
    "cleric": ClassLine(
        "cleric", 12, 5, 7, {"will": 2}, "chain", 0, (MACE, HOLY_SYMBOL), WIS,
        {STR: 14, CON: 13, DEX: 10, INT: 8, WIS: 18, CHA: 12},
        bands=_bands("simple melee, simple ranged"),
        ref="c2",
        role="leader",
    ),
    "rogue": ClassLine(
        "rogue", 12, 5, 6, {"ref": 2}, "leather", 0, (DAGGER, HAND_CROSSBOW), DEX,
        {STR: 12, CON: 13, DEX: 18, INT: 10, WIS: 8, CHA: 14},
        # "Dagger, hand crossbow, short sword, shuriken, sling" -- five
        # named weapons and no band, which is the rogue's whole list.
        bands=_bands("dagger, hand crossbow, short sword, shuriken, sling"),
        ref="c6",
        role="striker",
    ),
    "wizard": ClassLine(
        "wizard", 10, 4, 6, {"will": 2}, "cloth", 0, (ORB,), INT,
        {STR: 10, CON: 13, DEX: 14, INT: 18, WIS: 12, CHA: 8},
        bands=_bands("dagger, quarterstaff"),
        ref="c9",
        role="controller",
    ),
    "paladin": ClassLine(
        "paladin", 15, 6, 10, {"fort": 1, "ref": 1, "will": 1}, "plate", 2,
        (LONGSWORD, HOLY_SYMBOL), STR,
        {STR: 16, CON: 13, DEX: 10, INT: 8, WIS: 12, CHA: 16},
        bands=_bands("simple melee, military melee, simple ranged"),
        ref="c4",
        role="defender",
    ),
    # Two blades and a bow. The two-weapon build is the one several of its
    # level 1 rows require outright, and a ranger carrying one sword could
    # never use them.
    "ranger": ClassLine(
        "ranger", 12, 5, 6, {"fort": 1, "ref": 1}, "hide", 0,
        (SHORTSWORD, SHORTSWORD, LONGBOW), DEX,
        {STR: 14, CON: 13, DEX: 18, INT: 8, WIS: 12, CHA: 10},
        bands=_bands("simple melee, military melee, simple ranged, military ranged"),
        ref="c5",
        role="striker",
    ),
    "warlock": ClassLine(
        "warlock", 12, 5, 6, {"ref": 1, "will": 1}, "leather", 0, (ROD,), CHA,
        {STR: 10, CON: 14, DEX: 13, INT: 12, WIS: 8, CHA: 18},
        bands=_bands("simple melee, simple ranged"),
        ref="c7",
        role="striker",
    ),
    "warlord": ClassLine(
        "warlord", 12, 5, 7, {"fort": 1, "will": 1}, "chain", 1, (LONGSWORD,), STR,
        {STR: 18, CON: 12, DEX: 10, INT: 14, WIS: 8, CHA: 13},
        bands=_bands("simple melee, military melee, simple ranged"),
        ref="c8",
        role="leader",
    ),
}


#: A few more weapons, for the classes that arrived with phase C.
GREATAXE = Weapon(ref="w3612", category="military", damage="1d12", proficiency=2,
                  group="axe", properties=frozenset({"two-handed"}))
QUARTERSTAFF = Weapon(ref="w3601",
                      category="simple", damage="1d8", proficiency=2,
                      group="staff", properties=frozenset({"two-handed"}))
LONGSPEAR = Weapon(ref="w3617", category="military", damage="1d10", proficiency=2,
                   group="spear", properties=frozenset({"two-handed", "reach"}))
#: **The monk's strike, under the ref the database already has for it.** This was
#: `w:unarmed`, which `game.db` does not contain -- and its 1d8 and +3 are
#: `w3678`'s numbers exactly, so the two were always one weapon
#: under two spellings. Dealt only on the proficiency line that names the monk
#: strike, which is how the duplicate went unnoticed. #282.
#: **`natural=True` is the printed *"you must have a hand free"***, and the
#: group cannot carry it: `w3635` and `w3724` are unarmed-group weapons a
#: character buys and holds, so refusing the group for a full hand would
#: refuse those wrongly. `Gear.melee` withholds this one when both hands
#: are full, `Gear.hands_free` does not count it as occupying one, and
#: `Gear.wield` never stows it. Set here rather than by the ETL because
#: `game.db` has no column for it and the compendium's `x_m6475a0` is a
#: glossary ref with no table behind it. `#1276`.
MONK_STRIKE = Weapon(ref="w3678", category="simple", damage="1d8",
                     proficiency=3, group="unarmed", hands="one-handed",
                     natural=True,
                     properties=frozenset({"off-hand"}))
#: **A bare fist**, which the tree had none of: every row in the `unarmed` group is
#: a *better* fist than a bare one, so "the damage die of your unarmed attack
#: increases to 1d6" was a sentence about a weapon that did not exist -- and
#: aiming it at the group *lowered* the monk's d8.
#:
#: The numbers are the compendium's rather than mine. Its Improvised Weapons entry
#: gives a one-handed improvised melee attack as **Prof. --, Damage 1d4, Group
#: "None or unarmed"**, and its Basic Attack entry says a creature with no weapon
#: makes a melee basic "using an unarmed strike (such as a kick or punch) or
#: another improvised weapon". So: 1d4, no proficiency bonus, no properties.
#:
#: Keeps the `w:unarmed` ref, which is now what it says: the plain one. Nothing
#: in the database claims it.
UNARMED = Weapon(ref="w:unarmed", category="", damage="1d4", proficiency=0,
                 group="unarmed")
STAFF = Weapon(ref="w:staff", damage="1d8", proficiency=0, group="implement")
TOTEM = Weapon(ref="w:totem", damage="1d4", proficiency=0, group="implement")
#: The last two implements nothing was carrying. Declared rather than
#: derived for the reason the five above are: an implement prints no
#: damage die and no proficiency bonus, so there is no stat line to load.
WAND = Weapon(ref="w:wand", damage="1d4", proficiency=0, group="implement")
#: **`lends_natural=True` is `cf:monk-f1`'s second printed clause**, read
#: from the other side: *"your `w3678` can benefit from an `i1775`."* The
#: fact is declared here because this is where the printed family is known
#: -- `Cast._enhancement_of` reads the flag, since `engine` must neither
#: name an item nor import `chargen`. `#1276`.
KI_FOCUS = Weapon(ref="w:ki-focus", damage="1d4", proficiency=0,
                  group="implement", lends_natural=True, worn=True)
#: The eighth, and the only one a feat asked for before anything carried
#: it: `f3736` narrows its accuracy to a tome and there was no tome to
#: narrow to. #517.
TOME = Weapon(ref="w:tome", damage="1d4", proficiency=0, group="implement")

IMPLEMENTS = {
    w.ref: w
    for w in (ROD, ORB, HOLY_SYMBOL, STAFF, TOTEM, TOME, WAND, KI_FOCUS)
}


#: The superior implements, **transcribed from the printed tables** rather
#: than parsed out of `item.spec`, and keyed by ref because the names are
#: trademarked.
#:
#: Camille asked why a regex is used where an LLM is already reading the
#: cards, and for this table the answer is that it should not be. The
#: argument for deriving -- `_printed_weapons` above states it: *"a
#: hand-typed damage die is a number nothing can check"* -- holds for
#: 3,752 item rows and not for a closed table of 27 printed cells. The
#: 16 base weapons and the 8 implements above are hand-written for the
#: same reason, and so are `armour.py` and `dc.py`.
#:
#: And deriving it was measurably worse here. A regex over the extracted
#: text returned 10 property words with **three of the printed ones
#: missing** (undeniable, unerring, unstoppable) and three that are not
#: properties at all (`Light Thrown`, `Hand`, from the daggers' weapon
#: line). Reading the page gave the right answer.
#:
#: Provenance, because this is exactly what the root `CLAUDE.md` asks a
#: transcribed table to record:
#:
#: * **27 entries** -- `resources/Players Handbook 3.pdf` p195, the seven
#:   printed type groups.
#: * **8 ki focuses** -- `resources/Psionic Power.pdf` p151, which is a
#:   separate table and carries its own extra rule; see
#:   `KI_FOCUS_ONE_AT_A_TIME` below.
#: * **4 light blades** -- `i3706`-`i3709`. **Their page is not in
#:   `resources/`**, searched; their properties come from `item.spec`
#:   alone, which is a weaker provenance than the other 35 and is recorded
#:   here rather than hidden.
#:
#: Cross-checked against the database rather than trusted: for all 20
#: two-property PHB3 entries the second property the spec carries matches
#: what the page prints, and all 7 single-property entries carry none.
#: The ki focuses check 8 of 8 the same way. That is an independent test
#: of the ref mapping, which is the half a transcription really can get
#: wrong -- the property words were never in doubt, which *row* they
#: belong to was.
#:
#: `energized:<type>` carries the damage type the printed cell names in
#: brackets, because the property is worth nothing without it: the bonus
#: applies only to a power whose keyword matches.
SUPERIOR_IMPLEMENTS: dict[str, tuple[str, ...]] = {
    # Holy symbols -- PHB3 p195
    "i3679": ("accurate",),
    "i3680": ("distant", "energized:radiant"),
    "i3681": ("shielding", "unstoppable"),
    "i3682": ("empowered_crit", "undeniable"),
    # Orbs
    "i3683": ("accurate",),
    "i3684": ("energized:psychic", "undeniable"),
    "i3685": ("energized:acid", "unstoppable"),
    "i3686": ("energized:force", "forceful"),
    # Rods
    "i3687": ("accurate",),
    "i3688": ("energized:fire", "unerring"),
    "i3689": ("energized:necrotic", "undeniable"),
    "i3690": ("energized:radiant", "shielding"),
    # Staffs
    "i3691": ("accurate",),
    "i3692": ("energized:force", "shielding"),
    "i3693": ("distant", "energized:psychic"),
    "i3694": ("energized:thunder", "forceful"),
    # Tomes -- three, not four, which is what the page prints
    "i3695": ("distant", "unerring"),
    "i3696": ("deadly", "unstoppable"),
    "i3697": ("empowered_crit", "undeniable"),
    # Totems
    "i3698": ("accurate",),
    "i3699": ("deadly", "distant"),
    "i3700": ("empowered_crit", "energized:cold"),
    "i3701": ("energized:thunder", "unstoppable"),
    # Wands
    "i3702": ("accurate",),
    "i3703": ("empowered_crit", "energized:fire"),
    "i3704": ("deadly", "unerring"),
    "i3705": ("distant", "energized:lightning"),
    # Light blades -- page NOT found in `resources/`; from `item.spec`.
    # Their weapon properties (light thrown, off-hand) are the base
    # dagger's and are not superior-implement properties, so they are
    # deliberately absent here.
    "i3706": ("accurate",),
    "i3707": ("energized:fire", "unerring"),
    "i3708": ("empowered_crit", "energized:lightning"),
    "i3709": ("energized:thunder", "forceful"),
    # Ki focuses -- Psionic Power p151
    "i3731": ("accurate",),
    "i3732": ("mobile", "shielding"),
    "i3733": ("energized:force", "unstoppable"),
    "i3734": ("deadly", "forceful"),
    "i3735": ("empowered_crit", "unerring"),
    "i3736": ("forceful", "shielding"),
    "i3737": ("energized:psychic", "undeniable"),
    "i3738": ("blinking", "reaching"),
}

#: Which base implement each superior one is, from the printed table's own
#: group headings -- Holy Symbols, Orbs, Rods, Staffs, Tomes, Totems,
#: Wands, Ki Focuses. Hand-written beside the properties because it comes
#: off the same page and a superior implement **is** one of the eight with
#: extra properties, not a ninth kind of thing.
#:
#: The four light blades are the exception and carry `""`: they are
#: daggers, so their base is a *weapon* in `PRINTED` rather than an
#: implement, and the printed sentence that makes them implements at all
#: is *"They affect only implement powers, even if an implement can be
#: used to make weapon attacks"* (PHB3 p195). Left out rather than
#: guessed at -- see `SUPERIOR_IMPLEMENTS`' note on their provenance.
SUPERIOR_BASE: dict[str, str] = {
    **dict.fromkeys(("i3679", "i3680", "i3681", "i3682"), "w:holy-symbol"),
    **dict.fromkeys(("i3683", "i3684", "i3685", "i3686"), "w:orb"),
    **dict.fromkeys(("i3687", "i3688", "i3689", "i3690"), "w:rod"),
    **dict.fromkeys(("i3691", "i3692", "i3693", "i3694"), "w:staff"),
    **dict.fromkeys(("i3695", "i3696", "i3697"), "w:tome"),
    **dict.fromkeys(("i3698", "i3699", "i3700", "i3701"), "w:totem"),
    **dict.fromkeys(("i3702", "i3703", "i3704", "i3705"), "w:wand"),
    **dict.fromkeys(("i3706", "i3707", "i3708", "i3709"), ""),
    **dict.fromkeys(("i3731", "i3732", "i3733", "i3734",
                     "i3735", "i3736", "i3737", "i3738"), "w:ki-focus"),
}


#: The ki focus table prints a rule the PHB3 one does not, quoted because
#: it changes what a row must do rather than only what it reads:
#:
#:     "You can take the feat multiple times to channel additional
#:      superior properties through a single ki focus. You cannot use
#:      multiple properties at the same time, and you cannot channel
#:      properties from more than one superior ki focus during the same
#:      attack. Before you make an attack, you decide which superior ki
#:      focus property you will use for the attack."
#:
#: So a ki focus's properties are **one per attack, chosen**, where a
#: PHB3 implement's simply apply. Recorded here and not implemented: the
#: two readings need different machinery and only the second is written.
KI_FOCUS_ONE_AT_A_TIME = frozenset({
    "i3731", "i3732", "i3733", "i3734",
    "i3735", "i3736", "i3737", "i3738",
})


def _superior_implements() -> dict[str, Weapon]:
    """Each superior implement as a `Weapon`, built off its base.

    A superior implement **is** one of the eight base implements with extra
    properties -- PHB3 p195: *"Each type of superior implement has one or
    more properties that enhance its wielder's attack powers ... These
    properties are comparable to the properties that many weapons have."*
    So this is `replace(base, ...)` and not a new kind of thing, which is
    what lets `Gear`, `outfit` and `_role` treat one exactly as they treat
    a plain implement.

    **The four light blades are excluded, and that is a scope statement
    rather than an oversight.** Their base is a dagger -- a *weapon* in
    `PRINTED` -- and the printed line that makes them implements at all is
    *"They affect only implement powers, even if an implement can be used
    to make weapon attacks"*. Arming one means deciding what it is for
    both purposes, and their page is not in `resources/` to settle it. So
    35 of the 39 are armable and the other four are in
    `SUPERIOR_IMPLEMENTS` for their properties without being offered.

    The base's own properties are kept and the printed ones unioned on
    top: nothing in the table removes a property.
    """
    out: dict[str, Weapon] = {}
    for ref, props in SUPERIOR_IMPLEMENTS.items():
        base_ref = SUPERIOR_BASE.get(ref, "")
        base = IMPLEMENTS.get(base_ref) if base_ref else None
        if base is None:
            continue
        out[ref] = replace(
            base, ref=ref, properties=frozenset(base.properties) | set(props),
            # `_from_the_table` runs later, so the base has no word to copy yet.
            slug=base_ref.removeprefix("w:"),
        )
    return out


SUPERIOR: dict[str, Weapon] = _superior_implements()


def _printed_weapons() -> dict[str, Weapon]:
    """Every base weapon the book prints, by ref, off the `weapon` table.

    The sixteen constants above were transcribed by hand and are left
    alone: three chassis are built on their exact `properties`, and a
    `group` that moved underneath them would change what every gated row
    reads. Everything new is derived instead, for the reason the
    seventeen derived classes are -- a hand-typed damage die is a number
    nothing can check, and a wrong one leaves every power working and the
    character quietly weaker.

    **The read and the mapping moved out and this is now a loop over
    them.** They were here, correctly and in detail, for as long as
    `chargen` was the only reader; `combat_engine.weapons` holds the
    columns and `components.weapon_from_printed` builds the `Weapon`,
    because `engine -> chargen` is contractually zero and
    `Cast.as_weapon(base=)` wanted the same table. Same `#852` argument
    as `armour.py`, one table over -- and the behaviour is identical,
    which the baseline diff is the evidence for.

    The notes that moved with it: the `melee` flag splitting `ranged`
    from `thrown` (`#214`), a weapon filed under two printed groups
    keeping the first as its `group` and the rest as properties, and the
    slug being the printed word a card names a weapon by (`#339`). All
    three are in `weapons.Printed` now.
    """
    from combat_engine import weapons
    from combat_engine.engine.components import weapon_from_printed

    out: dict[str, Weapon] = {}
    for ref in weapons.printed():
        arm = weapon_from_printed(ref)
        if arm is not None:
            out[ref] = arm
    return out


PRINTED: dict[str, Weapon] = _printed_weapons()

#: **`w3678` is the monk's own body and the table cannot say so**, which is
#: why this one row is patched after the load. `Weapon.natural` has no
#: column in `game.db` and the compendium's `x_m6475a0` is a glossary ref
#: with no table behind it -- so the fact is declared here, once, where
#: `MONK_STRIKE` below also declares it.
#:
#: **Patched rather than left to `MONK_STRIKE` alone**, because they are one
#: weapon under two spellings (#282) and two objects for one ref is how the
#: flag goes missing: `f3699` hands `w3678` over through
#: `Power.proficiency`, which reads **this** dict, so a monk got the
#: free-hand rule and a swordmage taking the feat did not. Measured.
#: `#1276`.
if "w3678" in PRINTED:
    PRINTED["w3678"] = replace(PRINTED["w3678"], natural=True)


#: Every field of `Weapon` the compendium's own table is the authority on.
#: `ref` is the key and `slug` is handled separately below, because a slug has
#: to be derivable for the invented implement refs the table does not carry.
_FROM_TABLE = (
    "damage", "proficiency", "reach", "ranged", "thrown",
    "group", "category", "hands", "properties",
)
#: **`enhancement` and `item` are deliberately not in it.** Both are
#: per-character: `magic_for` writes them when a magic weapon is dealt, and
#: the table carries a plain weapon's zero. Copying them here would be a
#: no-op at import and a trap for any reader who takes the tuple to mean
#: "every field", so the exclusion is named rather than implied.


def _from_the_table() -> None:
    """Give the hand-written constants what the compendium's table says.

    **The constants are what a character actually carries**, not a fallback --
    `ClassLine.weapons` references them by name -- so they need every field a
    gate reads. `Weapon.slug` is the printed word a card can name a weapon by,
    and `chargen.meets`' `weapon_prof` test and `query.holding` both ask for it.

    Nothing is written beside the constants, because a slug is a printed name
    and the constants are tracked source. Read off the `weapon` table instead,
    which is where the name belongs and the only place it is kept.

    Measured when the slug was missing: four rows went from usable to *never
    usable here* -- `audit.py` read 776 against a watermark of 772 -- because
    their printed Requirement names one weapon and nothing on the character
    could answer which weapon it was holding. That is the whole reason this
    exists; a `slug=""` on a dealt weapon is a silently un-gateable row.

    **This was called `_with_slugs` and copied the slug alone**, while the
    paragraph above promised every field a gate reads. The hand-written values
    beside the constants disagreed with the table in **10 places across 8 of
    the 20 weapons `chargen` deals**, and six of those were a property the page
    prints and the constant omitted:

    ```
    w3612  properties  missing 'high crit'    <- the fighter's greataxe
    w3596  properties  missing 'versatile'
    w3610  properties  missing 'versatile'
    w3617  properties  missing 'spear'
    w3629  properties  missing 'load minor'
    w3631  properties  missing 'load free'
    w3594  properties  'light blade' for 'light thrown'
    w3611  properties  'light blade', which is its group
    w3617  reach       1, left at the default, where the table says 2
    w3617  group       'spear', where the table says 'polearm'
    ```

    None of it showed as a failure. `Cast._high_crit` is `if weapon is None or
    "high crit" not in weapon.properties: return 0`, so a critical hit through
    the only greataxe a fighter is dealt paid **no high-crit die at all** while
    `engine/expect.py` priced one. Ten content sites gate on `versatile` and
    five on `spear`. A gate that is never true lays its effect, audits green
    and does nothing.

    `group` is the one to read twice: the constant called `w3617` a spear and
    the table calls it a polearm with `spear` among its **properties**, so the
    five `c.wielding("spear")` gates matched through the group and keep
    matching through the property -- `wielding` tests both. Fixing one without
    the other would have broken them.

    **Set in place rather than rebound.** `CLASSES` and `IMPLEMENTS` are built
    above this and hold the constant *objects*, so replacing the module globals
    with copies left every one of those references on the original -- which
    looked fixed from the outside and was not. `Weapon` is not frozen, so one
    assignment reaches every holder. That was true of the slug and is true of
    all of it. #724.
    """
    for value in list(globals().values()):
        if not isinstance(value, Weapon):
            continue
        table = PRINTED.get(value.ref)
        if table is None:
            # **An implement, and the ref already is the word.** The compendium's
            # weapon table carries no implements -- an orb has no damage die and
            # no proficiency bonus -- so these refs were invented here, out of
            # words that are in `sanitise.RULES_TERMS` and are mechanics. Taking
            # the slug from the ref writes no new name down.
            if not value.slug and value.ref.startswith("w:"):
                value.slug = value.ref.removeprefix("w:")
            continue
        if table.slug and not value.slug:
            value.slug = table.slug
        # `column`, not `field`: `dataclasses.field` is imported at the top
        # of this module and a loop variable of that name shadows it.
        for column in _FROM_TABLE:
            setattr(value, column, getattr(table, column))


_from_the_table()

#: The arms the chassis dealt none of, and that a printed benefit names.
#:
#: Named for the **group** where the sentence is "you gain proficiency
#: with all hammers" and the engine needs one weapon to stand for the
#: line, and for the weapon where the card names a weapon. One per line,
#: the way `_arms` deals one per proficiency line: a character holds one
#: thing, and a second hammer would only be a second way to be the same.
HAMMER = PRINTED.get("w3607")
POLEARM = PRINTED.get("w3615")
FLAIL = PRINTED.get("w3605")
PICK = PRINTED.get("w3608")
AXE = PRINTED.get("w3603")
SPEAR = PRINTED.get("w3598")
FALCHION = PRINTED.get("w3633")
SHORTBOW = PRINTED.get("w3630")
SLING = PRINTED.get("w3628")
BASTARD_SWORD = PRINTED.get("w3621")
SPIKED_CHAIN = PRINTED.get("w3623")
SCIMITAR = PRINTED.get("w3609")
SICKLE = PRINTED.get("w3597")
SCYTHE = PRINTED.get("w3602")
BLOWGUN = PRINTED.get("w3662")
GARROTE = PRINTED.get("w3663")
BOLA = PRINTED.get("w3661")
NET = PRINTED.get("w3660")
WHIP = PRINTED.get("w3622")


def _from_the_book() -> dict[str, ClassLine]:
    """The classes phase C brought in, read off the `class` table.

    The eight above were transcribed by hand and are left alone -- they
    carry judgement the table cannot hold, like the ranger's two blades
    *and* a bow, which several of its rows require outright.

    These seventeen are derived instead. Seventeen chassis by hand is
    seventeen chances to mistype a number that nothing would catch: every
    power would work and the character would quietly be wrong. The
    derivation was checked against all eight hand-written lines first --
    hit points, per level and surges agree exactly -- which is the only
    reason to trust it for the rest.
    """
    from combat_engine.db import game

    picks = {
        "cloth": (), "leather": (), "hide": (),
    }
    del picks
    out: dict[str, ClassLine] = {}
    try:
        rows = list(game().execute("SELECT * FROM class ORDER BY name"))
    except Exception:            # no database yet; the eight still work
        return out

    for row in rows:
        name = row["name"].lower()
        if name in CLASSES or not row["hp_first"]:
            continue
        out[name] = ClassLine(
            name,
            row["hp_first"],
            row["hp_per_level"],
            row["surges"],
            _defences(row["defences"] or ""),
            _heaviest(row["armour"] or ""),
            _best_shield(row["armour"] or ""),
            _arms(row["weapons"] or "", row["implements"] or ""),
            _abilities(row["abilities"] or "")[0],
            _spread(_abilities(row["abilities"] or "")),
            bands=_bands(row["weapons"] or ""),
            ref=row["ref"] or "",
            role=(row["role"] or "").lower(),
            casts_through=_blades_cast(row["implements"] or ""),
        )
    return out


def _defences(printed: str) -> dict[str, int]:
    """"+1 Reflex, +1 Will" -> {"ref": 1, "will": 1}."""
    short = {"fortitude": "fort", "reflex": "ref", "will": "will"}
    out: dict[str, int] = {}
    for m in re.finditer(r"\+(\d)\s*(Fortitude|Reflex|Will)", printed, re.I):
        out[short[m.group(2).lower()]] = int(m.group(1))
    return out


def armour_opened(feats: list[str]) -> tuple[frozenset[str], int]:
    """The armour categories and best shield this character's feats open up.

    **A build-time sentence, like the weapon half one function down.** "You
    gain proficiency with scale armor" has no moment in a fight to happen
    in -- the gear is already on when the first initiative is rolled -- so
    it is read off the feat's own `proficiency=` header here rather than
    being a verb nothing could call. `#568`.

    Split from `proficiency` rather than folded into it because that one
    returns `Weapon`s and an armour ref is not one: `PRINTED.get(want) or
    IMPLEMENTS.get(want)` are both weapon tables, so an `a...` ref yielded
    **nothing, silently**, which is the fault `#568` is filed on.

    A ref naming no armour row contributes nothing rather than raising --
    the same honest direction `proficiency` takes, where the row keeps its
    marker and `blocked.py` keeps saying so.
    """
    from combat_engine.armour import category_of, shield_weight
    from combat_engine.engine.dsl import REGISTRY

    words: set[str] = set()
    shield = 0
    for ref in feats:
        declared = REGISTRY.get(ref)
        for want in getattr(declared, "proficiency", ()) or ():
            if not want.startswith("a"):
                continue
            printed = category_of(want)
            if not printed:
                continue
            if printed.endswith("shields"):
                shield = max(shield, shield_weight(want))
            else:
                words.add(printed)
    return frozenset(words), shield


def grace_doubled(who: Character) -> frozenset[str]:
    """The deprivation purposes this character survives twice as long of.

    **Read off the rows' own `grace_doubled=` headers**, the way
    `armour_opened` one function up reads `proficiency=` -- a build-time
    sentence with no moment in a fight to happen in, and the campaign's
    clock asks about it hours later.

    Takes a `Character` rather than a ref list, because the rows that carry
    this are **racial traits**: a character's feats are a list it holds and
    its traits come from its race, so the caller cannot hand them over
    without knowing how to enumerate them. `_racial_trait_refs` is that,
    and it is the same question `spawn` already answers when it arms them.

    Empty for every character but the one race that prints it, so the
    caller's arithmetic is unchanged by default -- which is what keeps
    `#971`'s shared clock and shared DC ladder exactly as they were. #1140.
    """
    from combat_engine.engine.dsl import REGISTRY

    out: set[str] = set()
    for ref in _racial_trait_refs(who.race):
        declared = REGISTRY.get(ref)
        out |= {str(w).strip().lower()
                for w in (getattr(declared, "grace_doubled", ()) or ())}
    return frozenset(out)


@cache
def _racial_trait_refs(race: str) -> tuple[str, ...]:
    """Every declared racial-trait ref a race carries.

    Off the registry rather than the database, for `_declared_chassis`'s
    reason: a row the tree has not written cannot carry a header, so the
    database's wider list would only add refs with nothing to read.
    """
    if not race:
        return ()
    import combat_engine.content
    from combat_engine.engine.dsl import REGISTRY

    want = f"rt:{race}-"
    return tuple(sorted(r for r in REGISTRY if r.startswith(want)))


def _heaviest(printed: str) -> str:
    """The best armour the class is trained in, which is what it wears."""
    for kind in ("plate", "scale", "chain", "hide", "leather", "cloth"):
        if kind in printed.lower():
            return kind
    return "cloth"


def _best_shield(printed: str) -> int:
    """The best shield the class is trained in: 0 none, 1 light, 2 heavy.

    `_shield_for` takes it away from a build with no hand for one.
    """
    text = printed.lower()
    return 2 if "heavy shield" in text else int("light shield" in text)


def _blades_cast(implements: str) -> frozenset[str]:
    """The kinds of blade a class casts through: *"Any light blade or heavy blade"*."""
    return frozenset(g for g in ("light blade", "heavy blade") if g in implements.lower())


def _arms(weapons: str, implements: str) -> tuple[Weapon, ...]:
    """Something to fight with, and something to cast through.

    One representative weapon per proficiency line rather than the whole
    list: a character holds one thing, and `chargen.loadout` picks from
    what it is given.
    """
    text = weapons.lower()
    held: list[Weapon] = []
    if "monk unarmed" in text:
        held.append(MONK_STRIKE)
    elif "longspear" in text:
        # The one-handed kind, where the other hand has a totem to hold. #1968.
        held.append(PRINTED["w3598"] if implements and "simple melee" in text else LONGSPEAR)
    # Blades before the generic lines, because three classes print a
    # blade proficiency *and* a simple-melee one, and falling through to
    # the simple line handed them a mace. That made `warding()` -- which
    # needs "a light blade or a heavy blade" in hand -- read 0 on every
    # swordmage the tree deals, so a feature written today was inert
    # before it shipped. The assassin was worse: it prints "simple
    # **one-handed** melee", which the `simple melee` test does not
    # match, so it was dealt no melee weapon at all and swung a crossbow.
    #
    # A named weapon wins over a group, and a light blade over a heavy
    # one: the only rows in the tree that gate on a group want
    # `light blade`, and nothing yet asks for a heavy one specifically.
    elif "longsword" in text:
        held.append(LONGSWORD)
    elif "light blade" in text or "short sword" in text:
        held.append(SHORTSWORD)
    elif "heavy blade" in text or "military melee" in text:
        held.append(LONGSWORD)
    elif "simple melee" in text:
        # A class that casts through a dagger carries one. #1943.
        held.append(DAGGER if "dagger" in implements.lower() else MACE)
    # A longbow is *military* ranged and a crossbow is simple, so a class
    # printed with military ranged proficiency gets the bow. Handing every
    # ranged class a crossbow left the seeker -- a bow controller whose rows
    # say "Requirement: you must be wielding a bow" -- unable to use five of
    # its own powers, and the audit could only report them unusable.
    if "military ranged" in text:
        held.append(LONGBOW)
    elif "simple ranged" in text:
        held.append(CROSSBOW)
    # **All eight implements, not two.** `#1723`: this recognised `staff`
    # and `totem` and sent *everything else* to `ROD`, so seven classes
    # cast through a rod their page does not print. That stopped being
    # cosmetic with `#1718`: `_fits_base` now honours `Weapon.slug`, so
    # the implement a class carries decides which items it can be dealt
    # -- 44 to 80 of them per implement.
    #
    # **Staff and totem keep priority deliberately**, which is the shape
    # `#1723` suggested and the reason this moves seven classes rather
    # than twelve. Taking the *first printed* word instead would move the
    # artificer, invoker, psion and wizard off `staff` -- their columns
    # read "Rods, staffs, wands", "Rods, staffs", "Orbs, Staffs" and
    # "Orbs, staffs, wands, tomes" -- and "first in the column" is a fact
    # about how the page was typeset rather than a rule. Those four are
    # already defensible and are left alone.
    #
    # So: the printed word only where today's answer is the fallback.
    # Measured, it moves exactly these seven and no others:
    #
    #     assassin  monk            -> ki focus
    #     avenger  cleric  paladin
    #     vampire                   -> holy symbol
    #     bard                      -> wand
    #
    # **Two of `#1723`'s own eight are NOT among them**, and its table was
    # wrong about both. The warlock prints *"Rods, wands"* -- rod first --
    # so its rod is already right. The swordmage prints *"Any light blade
    # or heavy blade"* and gets nothing here: `ClassLine.casts_through` is
    # how it casts through the blade it holds. #2045.
    #
    # Longest-first among the multi-word names, so `holy symbol` is not
    # missed by a search for a shorter word sitting inside it, and
    # EARLIEST-in-the-column among the rest for the one class that prints
    # two of them.
    low = implements.lower()
    if "staff" in low:
        held.append(STAFF)
    elif "totem" in low:
        held.append(TOTEM)
    elif implements.strip() and not _blades_cast(implements):
        rest = (("ki focus", KI_FOCUS), ("holy symbol", HOLY_SYMBOL),
                ("tome", TOME), ("wand", WAND), ("orb", ORB), ("rod", ROD))
        found = [(low.index(word), arm) for word, arm in rest if word in low]
        held.append(min(found)[1] if found else ROD)
    return tuple(held)


def _abilities(printed: str) -> list[Ability]:
    """"Wisdom, Dexterity, Constitution" -> [WIS, DEX, CON], in that order.

    Matched on the first three letters: the enum's values are `str`, `con`,
    `dex` and the book prints the words in full, so an exact comparison
    found nothing at all and every class silently came out a Strength class.
    """
    by_name = {a.value.lower()[:3]: a for a in Ability}
    found = []
    for word in re.split(r"[,;]", printed):
        got = by_name.get(word.strip().lower()[:3])
        if got is not None and got not in found:
            found.append(got)
    return found or [STR]


#: The standard array, **before any racial bonus**. 16 is the top, and a race
#: raising the primary takes it to 18 for a +4.
#:
#: A class page prints its recommended array *after* the racial bonus -- an 18
#: at the top -- and those numbers were being used as the base while `spawn`
#: then added the racial +2 on top of them. A fighter of a Strength race came
#: out with **20**, a +5, one point of attack and one of damage above what the
#: game allows at first level, on every character that had ever been dealt.
#: **Camille's ruling, #992**, quoted because the placement below is not
#: derivable from the numbers alone:
#:
#:     "For now, just use 16, 14, 14, 13, 10, 10. The 16 should go in the
#:     primary ability score, a 14 should go in the secondary, and the other
#:     14 should shore up the last defense, if possible. For example, a
#:     swordmage with the assault option should put the 16 in intelligence,
#:     the 14 in strength, and the other 14 in wisdom or charisma to get a
#:     better will save. Might want to refine much later."
#:
#: What this replaced was `(16, 14, 14, 13, 10, 8)` -- a **maximal Method 2
#: point buy**, spending all 22 points to the point, which is a legal array
#: and is not the book's Method 1 (`16, 14, 13, 12, 11, 10`). The `8` was
#: the only part that made it maximal.
STANDARD_ARRAY = (16, 14, 14, 13, 10, 10)


#: What a player who buys their scores has to spend. The book gives 22; Camille chose
#: 24, which is what `STANDARD_ARRAY` costs: *"24 points is good"*. #2347.
BUY_POINTS = 24
#: What a score costs, counted from 10. PHB p.17.
SCORE_COST = {8: -2, 9: -1, 10: 0, 11: 1, 12: 2, 13: 3, 14: 5, 15: 7, 16: 9, 17: 12, 18: 16}


def points_spent(scores: Iterable[int]) -> int:
    """What six scores cost. A buyer starts from five 10s and one 8."""
    return sum(SCORE_COST[v] for v in scores) - SCORE_COST[8]


def can_buy(scores: Sequence[int]) -> bool:
    """Whether these scores, up to six of them, leave a way to buy the rest.

    Only the score that starts at 8 may stay under 10.
    """
    low = sum(v < 10 for v in scores)
    rest = [10] * (len(Ability) - len(scores))
    if rest and not low:
        rest[0] = 8
    return low <= 1 and points_spent([*scores, *rest]) <= BUY_POINTS


def _spread(order: list[Ability]) -> dict[Ability, int]:
    """The standard array, best score to the class's first-named ability."""
    rest = [a for a in Ability if a not in order]
    return dict(zip([*order, *rest], STANDARD_ARRAY, strict=False))


#: A class's fork, as its own page draws it.
#:
#: Every PHB1 class arranges three ability scores in an **A** or a **V** and
#: asks you to take one leg. An A shares its primary -- a wizard is Int
#: whatever it does, and the fork is which secondary it leans on. A V shares
#: its secondary and forks on the *primary*, which is why a battle cleric and
#: a devoted cleric barely play the same class.
#:
#: A character takes **one leg and stays on it.** That is what makes the fork
#: mean anything: its powers come off that leg, its best score is that leg's
#: primary, and a row whose rider applies on the other side simply does not
#: apply.
@dataclass(frozen=True)
class Build:
    name: str
    primary: Ability
    secondary: Ability
    #: What it fights with, when the fork changes that. A ranger on the
    #: two-blade leg and one on the archer leg are not carrying the same
    #: things.
    weapons: tuple[Weapon, ...] = ()
    #: The damage type a leg is sworn to, for the one fork that is a
    #: choice of element rather than of ability. `c.element()` reads it.
    element: DamageType | None = None
    #: The beast companion category this leg comes with, by ref. One leg in
    #: the game has one, and it is part of the same single choice the way
    #: the element is: taking the style *is* gaining the creature.
    companion: str = ""
    #: The leg fights with a hand empty, so it carries no shield.
    free_hand: bool = False
    #: `(held, treated as)`, the shape `Gear.counts_as` holds: what this
    #: leg's own feature lets a weapon pass for. The feature lays it when the
    #: fight starts, which is after the powers are dealt.
    counts_as: tuple[tuple[str, str], ...] = ()


BUILDS: dict[str, tuple[Build, ...]] = {
    # A -- Strength either way, and the fork is what backs it up.
    # Six legs, which is what the class page lists. Each names one of the
    # six printed talents, so `cf:fighter-weaponmaster-f3` has something to ask about
    # and the two that are only a talent are no longer folded into a leg
    # that does not mean them. The scores are the page's own: where it
    # offers a choice of tertiary it is not recorded, and where it names no
    # secondary at all -- the brawling leg -- the second is the ability the
    # feature that leg is handed actually reads.
    # The first leg carries a two-handed weapon because its talent is about
    # holding one; without it the great-weapon half of `cf:fighter-weaponmaster-f3`
    # was unreachable and the leg was a great-weapon build holding a
    # longsword.
    "fighter": (
        Build("great-weapon", STR, CON, (GREATAXE,)),
        Build("guardian", STR, WIS),
        Build("arena", STR, DEX),
        Build("battlerager", STR, CON),
        Build("brawling", STR, DEX, free_hand=True),
        Build("tempest", STR, WIS, (SHORTSWORD, SHORTSWORD)),
    ),
    # V -- the fork is the primary, and the two halves share Wisdom.
    "cleric": (Build("devoted", WIS, CHA), Build("battle", STR, WIS, (MACE,))),
    # A -- Dexterity either way, and five legs, which is what the class
    # page lists. Each names one of the four printed tactics, two of them
    # sharing one; the page gives a secondary for every leg but the one
    # that is about going unseen, which leans on Wisdom here because that
    # is the ability its own check keys off.
    # The tactic that trains the rogue in two heavier weapon groups carries
    # the mace, which is the one of the two `chargen` has a weapon for. It
    # is Charisma rather than Strength on the page, with Strength third --
    # Strength is what the tactic's own rider reads, not what the leg is.
    "rogue": (
        Build("brawny", DEX, STR),
        Build("trickster", DEX, CHA),
        Build("aerialist", DEX, CHA),
        Build("shadowy", DEX, WIS),
        Build("cutthroat", DEX, CHA, (MACE, HAND_CROSSBOW),
              counts_as=(("mace", "light blade"),)),
    ),
    # A -- Intelligence either way.
    # **Two chassis, two sets of legs.** `control` and `war` are the
    # arcanist's printed build options (`b:c9-0`, `b:c9-3`), and
    # `cf:wizard-arcanist-f0` branches on both in its body. The six after
    # them are the **mage's** schools of magic, which is what its level-1
    # feature chooses among. `legs_for` keeps the two sets apart; without
    # that split a mage could be dealt `control` and get no school.
    #
    # **The school fixes no ability, so all six share the class's own
    # pair.** `class.abilities` for the wizard reads one primary and a
    # choice of three seconds, and `build_option` carries four printed
    # builds that are all the arcanist's -- none per school. So the second
    # is the first of the three the page offers, taken rather than derived,
    # and the leg is about which school's row is dealt. The same shape as
    # the sorcerer's four elemental legs, which also share Cha/Con.
    #
    # Six, which is `cf:wizard-mage-f0`'s own count: the refs are
    # zero-based `s0`..`s5`, and `#1085` records a session that read that
    # as five and was corrected. #1247.
    "wizard": (
        Build("control", INT, WIS),
        Build("war", INT, DEX),
        Build("enchantment", INT, CON),
        Build("evocation", INT, CON),
        Build("illusion", INT, CON),
        Build("necromancy", INT, CON),
        Build("nethermancy", INT, CON),
        Build("pyromancy", INT, CON),
    ),
    # V -- swinging or shining.
    #
    # The second leg's secondary is **Strength, off its own page** -- it says
    # "choose Strength for your second-best score, and Wisdom as your third".
    # It was Wisdom here, which is the third. #235.
    "paladin": (Build("avenging", STR, CHA), Build("protecting", CHA, STR)),
    # V -- two blades or a bow, and they are different weapons as well as
    # different scores.
    #
    # Four legs, one per printed fighting style that a row can ask about.
    # The page's own build sections name the style each one takes, and two
    # of the four were missing: the style that replaces the shared ranged
    # bonus with a bonus for running, and the one that trades a feat and a
    # step of speed for the off hand. Neither had a leg, so
    # `cf:ranger-f3` could only be kept apart from `cf:ranger-f2`
    # by sharing a bonus type, and `cf:ranger-f0` could not be written.
    #
    # The page gives no ability line for either of the two new ones -- it
    # says only which build each resembles -- so each takes the scores and
    # the arms of the leg it is described against. The fifth style is the
    # companion, and it now has one: the creature exists, its numbers load
    # from the `companion` table, and the leg carries the category so that
    # taking the style and gaining the beast stay one choice.
    #
    # The page offers eight categories and the leg names one, the way the
    # warlock's elemental leg names one damage type. It is last so that a
    # `Character` that names no build still takes the first leg and every
    # ranger already dealt stays the ranger it was.
    "ranger": (
        # **Wisdom is the ranger's third ability, not its second**, and the
        # first two legs had it as the second. Each page section names the
        # other of the pair: the melee leg leans on Dexterity for its AC and
        # the ranged one on Strength for the melee it still ends up in. The
        # three legs below were written against these two and are left alone
        # until their own sections are read. #235.
        Build("two-blade", STR, DEX, (SHORTSWORD, SHORTSWORD)),
        Build("archer", DEX, STR, (LONGBOW, SHORTSWORD)),
        Build("hunter", DEX, WIS, (LONGBOW, SHORTSWORD)),
        Build("marauder", STR, WIS, (SHORTSWORD, SHORTSWORD)),
        # Dexterity, off this leg's own section: "you count on Dexterity for
        # your AC and occasional ranged attacks, so your secondary focus is on
        # that ability score". Its page states no primary, so Strength stays.
        #
        # **Found by `legs.py`'s new check on its first run**, and missed
        # by the hand pass that found the other five: that pass only compared a
        # leg whose page stated *both* abilities, and this one states only the
        # secondary. 35 of the 90 entries state one or neither. #235.
        # **The beast is `comp:1`, and it is the only category implemented.**
        # The machinery is category-agnostic -- `loader.companion` reads any of
        # the eleven blocks and `call_companion` fields it -- so every category
        # would work the moment a ranger could choose one. **A ranger cannot.**
        # The category is one printed choice *with* the fighting style, and
        # `chargen` has no second axis to put it on, which is the same gap as
        # the warlock's pacts and the wizard's implements (#432). So the leg
        # names one, the way the warlock's elemental leg names one damage type.
        #
        # Camille's call: the bear, and only the bear. It is the toughest and
        # slowest printed category, and the numbers come off its own block
        # rather than from here -- measured against the wolf this used to name,
        # same seeds, nothing else changed:
        #
        #     bear comp:1   1d12   hp 16 + 10/level   speed 5   Str 16
        #     wolf comp:8   1d8    hp 14 +  8/level   speed 7   Str 14
        #     at level 10:  116 hp against 94, and 2d12 against 2d8 on a
        #                   beast power -- 17 against 7 on one shared seed
        #
        # So the category is genuinely exercised rather than nominally
        # present: swap the ref and every beast power swings differently.
        Build("companion", STR, DEX, (SHORTSWORD, SHORTSWORD), companion="comp:1"),
    ),
    # V -- which pact was made. Two more pacts arrived with the later books
    # and each prints a boon row of its own, so each needs a leg for the
    # row's Prerequisite to be answerable. The elemental one is the only
    # fork in the game that is a choice of *damage type* rather than of
    # ability, which is what `Build.element` is for.
    # The three the page lists by name. Derived legs gave this class two,
    # and it prints three wards -- so one ward could never belong to a leg
    # and all three were dealt to every swordmage, which is the opposite
    # of "choose one". Which ward goes with which leg is read off the
    # wards themselves and not guessed: one teleports *you* to the target
    # and swings, one reduces the damage, one teleports *the target* to
    # you. The scores are the derived pair, because the page prints build
    # names without ability lines.
    "swordmage": (
        # The free hand is `cf:swordmage-f2`'s, worth 2 more AC. #2045.
        Build("assault", INT, STR, free_hand=True),
        Build("shielding", INT, CON, free_hand=True),
        Build("ensnarement", INT, CON, free_hand=True),
    ),
    # Six classes whose rows were written against legs nobody added, so
    # every `c.build(...)` in them answered False in every fight: 82
    # riders across the invoker's covenants, the warden's four, the
    # shaman's spirits, the avenger's censures, the warlord's commands
    # and two barbarian rages. `scripts/legs.py` is what found them and
    # what keeps them found.
    #
    # Named for what the **rows** ask about, which is the feature option
    # rather than the build headline -- a row says `c.build("wrath")`
    # where the page's build line prints a two-word title (`b:c127-2`). The
    # rows were
    # written first and are the consumers; renaming them to match the
    # headline would be churn for nothing.
    #
    # Scores are the derived pair reused: the pages print build names
    # without ability lines, so a third leg takes the secondary of
    # whichever printed option it sits closest to.
    "avenger": (
        Build("pursuit", WIS, DEX),
        Build("retribution", WIS, INT),
        Build("unity", WIS, INT),
    ),
    "invoker": (
        Build("wrath", WIS, CON),
        Build("preservation", WIS, INT),
        Build("malediction", WIS, INT),
    ),
    "shaman": (
        Build("protector", WIS, CON),
        Build("stalker", WIS, INT),
        Build("watcher", WIS, INT),
        Build("elemental", WIS, CON),
        Build("world speaker", WIS, CON),
    ),
    # Named `fNsM` like the other 29 sub-option legs, so the slug *is* the
    # suffix `wire.build` already resolves and no table has to pair the two.
    # These four carried the printed names instead, and the pairing written to
    # reconcile them had the middle two crossed: the page's options are
    # Constitution, **Wisdom**, **Constitution**, Wisdom, and the secondaries
    # here were Con, Con, Wis, Wis. #337.
    "warden": (
        Build("f1s0", STR, CON),
        Build("f1s1", STR, WIS),
        Build("f1s2", STR, CON),
        Build("f1s3", STR, WIS),
    ),
    # Seven pacts are printed and four had a leg, so three pact rows were
    # refused in play and their at-wills reached nobody. The three names
    # are the ones `features/warlock.py` was already written against.
    #
    # **Eight now, and the eighth is not on the base class's page at
    # all.** `CHASSIS_LEGS` is what makes that safe: the pact belongs to
    # the hexblade and the binder, both of which print a headed section
    # for it under each of their pact features, and the base warlock's
    # page prints none -- so it is in those two
    # pools and not in `original`'s. Without an eighth leg its rows were
    # unreachable rather than unwritten: three pact-weapon powers, a
    # boon, a reward, a lore and six binder encounter powers all keyed to
    # a pact nothing could deal. #730.
    "warlock": (
        Build("infernal", CON, CHA),
        Build("fey", CHA, CON),
        Build("dark", CON, CHA),
        Build("elemental", CHA, CON, element=DamageType.FIRE),
        # Intelligence, not Constitution: this pact's own section says
        # "Intelligence is best as your secondary ability score". #235.
        Build("sorcerer-king", CHA, INT),
        Build("star", CHA, CON),
        Build("vestige", CHA, CON),
        # **Dexterity, and said plainly: the page prints no "best as your
        # secondary ability score" line for this pact.** Every other leg
        # here has one, on the base class's page, and this pact is not on
        # that page. The nearest printed source is its own damage-bonus
        # section -- "the bonus equals your Dexterity modifier", which
        # `features/hexblade.py`'s `_F2_ABILITY` already reads as `dex`
        # and which agrees with the page on all five pacts. That is a
        # rider's ability rather than a stated secondary, so this is the
        # one leg in the warlock's list whose secondary is read off an
        # adjacent sentence instead of its own.
        Build("gloom", CHA, DEX),
    ),
    # A -- Strength either way, and a third leg for the leader feature that
    # is a shield and a granted row rather than a score.
    "warlord": (
        Build("inspiring", STR, CHA),
        Build("tactical", STR, INT),
        Build("bravura", STR, CHA),
        Build("insightful", STR, INT),
        Build("resourceful", STR, INT),
        # **This key is not one of the six the page prints**, and it is the
        # printed name of a leg of a *different* class -- the swordmage's. So
        # `c.build()` resolves it against the character's own class, the gate
        # answers True, and the three rows that ask for it have never looked
        # wrong. `legs.py` cannot see it either: that check asks whether a
        # gated leg *exists*, and this one does.
        #
        # Left in place deliberately. Renaming it to the sixth printed option
        # moves three content gates, and `PRINTED_LEG` below is what records
        # that it has no entry until somebody does that work. #235.
        Build("shielding", STR, CHA),
    ),
    # V -- which soul. The two share Charisma and differ on the secondary
    # exactly as the derived `second-<ability>` pair did, so the order here
    # keeps the first leg the same character it always was.
    #
    # The page prints four sources and these are the two whose feature is
    # written. The other two have no leg on purpose: see
    # `cf:sorcerer-soul-rest` in `docs/blocked.json`.
    #
    # The four after them are the second feature set the class page prints,
    # which is a different pair of abilities -- Charisma over Constitution --
    # and one leg per elemental specialty, because the specialty is a single
    # choice that fixes the damage type the whole build is sworn to. They are
    # last so that a row leaning on Dexterity or Strength still audits on the
    # leg it always did. `features/sorcerer.py` reads them.
    "sorcerer": (
        Build("wild", CHA, DEX),
        Build("dragon", CHA, STR),
        Build("air", CHA, CON, element=DamageType.LIGHTNING),
        Build("earth", CHA, CON, element=DamageType.ACID),
        Build("fire", CHA, CON, element=DamageType.FIRE),
        Build("water", CHA, CON, element=DamageType.COLD),
        # **All four printed sources now, and the third and fourth are
        # named rather than spelled as a ref.** This was `Build("f0s2",
        # CHA, DEX)` plus nothing for the fourth, with a comment saying
        # Dexterity was chosen "because that is the modifier its own
        # damage clause spends" -- a derived pair, where the page prints
        # one. `build_option` carries all four with their abilities, and
        # the two added here are read off it rather than reasoned to.
        #
        # They matter now because `#1191` made the original sorcerer a
        # dealable chassis. While it was unreachable an ungated soul row
        # cost nothing; dealt, a base sorcerer held **two** sources at
        # once -- `cf:sorcerer-f0s0` and `-f0s2` together -- which is
        # `#851`'s "one character being two sub-classes" inside one
        # chassis. A leg per source is what stops that, and it is the
        # same arrangement the elementalist's four already use.
        Build("storm", CHA, DEX),
        Build("cosmic", CHA, STR),
    ),
    # A -- Strength either way, and the fork is which second ability the
    # rages lean on. The derivation had already found the right pair off
    # the ability line; what it could not find is what each leg is called,
    # and the page's build sections name both along with the class feature
    # each one takes. Two of the four printed builds are here: the other
    # two give no ability order at all, so a leg for either would be an
    # invented pair of scores.
    # Four printed rages plus the Essentials one, which its own rows name.
    # The page prints no starting gear, so each leg carries what its rows ask
    # for: two hands on one weapon, two weapons, or two hands and reach. #1943.
    "barbarian": (
        Build("rageblood", STR, CON, (GREATAXE,)),
        Build("thaneborn", STR, CHA, (GREATAXE,)),
        Build("thunderborn", STR, CON, (GREATAXE,)),
        Build("whirling", STR, CHA, tuple(a for a in (AXE, AXE) if a)),
        Build("berserker", STR, CON, tuple(a for a in (POLEARM,) if a)),
    ),
    # Eight more classes whose page prints more options than the class had
    # legs, so every option armed for every character of the class and the
    # printed word *one* meant nothing. One leg per option.
    #
    # **Named for the ref of the option each leg takes**, not for what the
    # page calls it: `f0s1` is the leg that takes `cf:<class>-f0s1`. The
    # eleven classes above are named for the word their rows were already
    # written against, and renaming those would be churn; these are new, so
    # they are named the way a ref is and `leaks.py` stays honest.
    #
    # The secondary is the ability the **option's own text** spends -- a
    # mantle that pays a Wisdom modifier is the Wisdom leg. Where the
    # option names no ability, the leg keeps the class's first derived
    # secondary, which is the one every character of that class already
    # had; that keeps a leg from inventing an ability line the page does
    # not print.
    "ardent": (
        Build("f0s0", CHA, WIS),
        Build("f0s1", CHA, CON),
        Build("f0s2", CHA, CON),
    ),
    "assassin": (
        Build("f1s0", DEX, CON),
        Build("f1s1", DEX, CHA),
        Build("f1s2", DEX, CHA),
    ),
    "bard": (
        Build("f1s0", CHA, INT),
        Build("f1s1", CHA, WIS),
        Build("f1s2", CHA, CON),
    ),
    "battlemind": (
        Build("f2s0", CON, WIS),
        Build("f2s1", CON, WIS),
        Build("f2s2", CON, CHA),
        Build("f2s3", CON, CHA),
    ),
    "druid": (
        Build("f1s0", WIS, CON),
        Build("f1s1", WIS, DEX),
        Build("f1s2", WIS, CON),
        Build("f1s3", WIS, DEX),
    ),
    "monk": (
        Build("f0s0", DEX, STR),
        Build("f0s1", DEX, STR),
        Build("f0s2", DEX, STR),
        Build("f0s3", DEX, STR),
        Build("f0s4", DEX, STR),
    ),
    # Three legs, and the middle one's secondary is **Wisdom off its own
    # page** -- the other two are Charisma and it was given theirs. #235.
    "psion": (
        Build("f0s0", INT, CHA),
        Build("f0s1", INT, WIS),
        Build("f0s2", INT, CHA),
    ),
    # The second leg is the one that trades the chassis's armour for a
    # heavier blade, so it carries the blade. The armour half is not a
    # field a `Build` has -- `cf:runepriest-tradition-rest` records it.
    "runepriest": (
        Build("f2s0", STR, WIS),
        Build("f2s1", STR, WIS, (LONGSWORD, CROSSBOW)),
        Build("f2s2", STR, CON),
    ),
}
#: Which printed entry each leg is, by the `b:` ref `build_option` holds (#438).
#:
#: **A ledger beside `BUILDS` rather than a field on `Build`, because what is
#: missing from it is the point.** 70 of the 97 legs map to an entry on their
#: class's own page; the 27 that do not are four shapes and not 27 oversights:
#:
#: * **~17 are a second, orthogonal choice folded into the build field** -- a
#:   warlock's pacts, a shaman's spirits, a sorcerer's elements (which are a
#:   variant page's, not the base class's) and an avenger's censures. Content
#:   rows gate on every one of them, so none can simply go: dropping a leg does
#:   not break a build, it makes `c.build(...)` answer False forever.
#: * **5 are sub-options their page does not list as builds at all.** The monk
#:   prints three legs naming sub-options 0, 3 and 4; the assassin two naming 0
#:   and 2; the druid three naming 0, 1 and 2; the runepriest two naming 0 and
#:   2. The rest are sub-options of the feature and not legs.
#: * **4 are the derived `second-<ability>` fallback** on two classes whose
#:   pages have printed legs all along.
#: * **1 is a key the book does not have.** See `BUILDS["warlord"]`.
#:
#: A field defaulting to `""` on 97 rows would hide all four. A dict of 70
#: states them, and `scripts/legs.py` fails if a mapped leg's fork disagrees
#: with the page or if the mapping shrinks. #235.
PRINTED_LEG: dict[str, dict[str, str]] = {
    "ardent": {
        "f0s0": "b:c529-0",
        "f0s1": "b:c529-1",
        "f0s2": "b:c529-2",
    },
    "assassin": {
        "f1s0": "b:c466-0",
        "f1s2": "b:c466-1",
    },
    "avenger": {
        "pursuit": "b:c129-2",
    },
    "barbarian": {
        "rageblood": "b:c148-0",
        "thaneborn": "b:c148-1",
        "thunderborn": "b:c148-2",
        "whirling": "b:c148-3",
    },
    "bard": {
        "f1s0": "b:c104-0",
        "f1s1": "b:c104-1",
        "f1s2": "b:c104-2",
    },
    "battlemind": {
        "f2s0": "b:c124-2",
        "f2s1": "b:c124-0",
        "f2s2": "b:c124-1",
        "f2s3": "b:c124-3",
    },
    "cleric": {
        "devoted": "b:c2-1",
        "battle": "b:c2-0",
    },
    "druid": {
        "f1s0": "b:c126-0",
        "f1s1": "b:c126-1",
        "f1s2": "b:c126-2",
    },
    "fighter": {
        "great-weapon": "b:c3-3",
        "guardian": "b:c3-4",
        "arena": "b:c3-0",
        "battlerager": "b:c3-1",
        "brawling": "b:c3-2",
        "tempest": "b:c3-5",
    },
    "invoker": {
        "wrath": "b:c127-2",
        "preservation": "b:c127-1",
        "malediction": "b:c127-0",
    },
    "monk": {
        "f0s0": "b:c362-0",
        "f0s3": "b:c362-1",
        "f0s4": "b:c362-2",
    },
    "paladin": {
        "avenging": "b:c4-1",
        "protecting": "b:c4-2",
    },
    "psion": {
        "f0s0": "b:c437-0",
        "f0s1": "b:c437-1",
        "f0s2": "b:c437-2",
    },
    "ranger": {
        "two-blade": "b:c5-4",
        "archer": "b:c5-0",
        "hunter": "b:c5-2",
        "marauder": "b:c5-3",
        "companion": "b:c5-1",
    },
    "rogue": {
        "brawny": "b:c6-1",
        "trickster": "b:c6-4",
        "aerialist": "b:c6-0",
        "shadowy": "b:c6-3",
        "cutthroat": "b:c6-2",
    },
    "runepriest": {
        "f2s0": "b:c602-0",
        "f2s2": "b:c602-1",
    },
    "shaman": {
        "world speaker": "b:c147-4",
    },
    "sorcerer": {
        "wild": "b:c128-0",
        "cosmic": "b:c128-1",
        "dragon": "b:c128-2",
        "storm": "b:c128-3",
    },
    "swordmage": {
        "assault": "b:c53-0",
        "shielding": "b:c53-2",
        "ensnarement": "b:c53-1",
    },
    "warden": {
        "f1s0": "b:c134-0",
        "f1s1": "b:c134-1",
        "f1s2": "b:c134-2",
        "f1s3": "b:c134-3",
    },
    "warlock": {
        "sorcerer-king": "b:c7-2",
    },
    "warlord": {
        "inspiring": "b:c8-2",
        "tactical": "b:c8-5",
        "bravura": "b:c8-0",
        "insightful": "b:c8-1",
        "resourceful": "b:c8-3",
    },
    "wizard": {
        "control": "b:c9-0",
        "war": "b:c9-3",
    },
}


#: The classes phase C brought in, folded in beneath the eight.
#:
#: A derived line never overwrites a hand-written one: the eight above hold
#: judgement the table cannot, and a ranger carrying two blades *and* a bow
#: is the clearest case -- several of its level 1 rows require the pair
#: outright.
CLASSES.update(_from_the_book())

#: The classes that augment their powers with a pool of points. Named
#: rather than derived, because the psionic *keyword* is on the monk's rows
#: too and a monk has no points to spend.
PSIONIC = ("ardent", "battlemind", "psion")

#: The points they gain after 1st level, by the level they gain them at. All three print
#: the same line. #2563.
POINTS_GAINED = {3: 2, 7: 2, 13: 1, 17: 2, 21: 2, 23: 2, 27: 2}

for _psi in PSIONIC:
    if _psi in CLASSES:
        CLASSES[_psi] = replace(CLASSES[_psi], power_points=2)

#: The one class that holds more than it prepares. Two per slot, which is
#: what the printed feature gives.
CLASSES["wizard"] = replace(CLASSES["wizard"], spellbook=2)

#: A build per secondary, from the class's own ability line.
#:
#: Every class page names three abilities -- a primary and two seconds --
#: and the fork *is* the choice between those two: a `cf:druid-f1s1` druid
#: against a `cf:druid-f1s0`, a dragon sorcerer against a wild one. The
#: names here are `second-<ability>` rather than the printed ones, because
#: the printed ones are prose and this file may not carry it.
#:
#: One build was not enough: three classes in a row reported rows whose
#: whole extra sentence is a fork rider, with no leg for `c.build(...)` to
#: answer about. A row gated on something finer than which secondary was
#: taken is still a real gap and belongs in `docs/blocked.json`.
for _name, _line in CLASSES.items():
    if _name in BUILDS:
        continue
    _order = [a for a, _ in sorted(_line.scores.items(), key=lambda kv: -kv[1])]
    _seconds = _order[1:3] or [CON]
    BUILDS[_name] = tuple(
        Build(f"second-{second.value}", _order[0], second) for second in _seconds
    )


#: Class ref -> the class word, built once from `CLASSES` itself so there is
#: no second list to go stale.
_BY_REF: dict[str, str] = {}


def class_word(key: str) -> str:
    """The class word for either spelling -- `"fighter"` or `"c3"`.

    **Step 2 of #339**, which is "teach `wire` and `chargen` to resolve either
    form". The migration rewrites 9,249 `cls=` sites from a word to a ref, and
    every one of them is only safe to change once both spellings answer.

    **Not aliases on `CLASSES`**, which is the obvious implementation and is
    wrong: four places iterate that dict as "the 25 class words" -- three of
    them in `etl/build.py`, matching compendium pages by name -- so adding
    `c3` as a key would have those match a page called `c3` and quietly change
    what the build reads.

    An unknown key comes back unchanged. That keeps this usable as a filter on
    a `cls` column that also holds `item`, a race ref and a theme ref, which
    is what `audit.py` and `show.py` already have to cope with.
    """
    if not _BY_REF:
        _BY_REF.update({line.ref: word for word, line in CLASSES.items() if line.ref})
    return _BY_REF.get(key, key)


#: The weapons a kind of a class is trained with, where its own page prints another
#: line than the class's. The other kinds print the same. #2096.
KIND_BANDS: dict[tuple[str, str], frozenset[str]] = {
    ("assassin", "executioner"): _bands(
        "simple one-handed melee, military one-handed melee, simple ranged,"
        " blowgun, bola, garrote, shortbow"),
    ("paladin", "blackguard"): _bands(
        "simple melee, military melee, simple ranged, military ranged"),
    ("paladin", "cavalier"): _bands(
        "simple melee, military melee, simple ranged, military ranged"),
    ("rogue", "thief"): _bands("dagger, hand crossbow, short sword, shortbow, sling"),
    ("warlock", "hexblade"): _bands("simple melee, military melee, simple ranged"),
    ("wizard", "bladesinger"): _bands(
        "simple melee, military melee, simple ranged, military ranged"),
}


#: The armour and the best shield of a kind whose page prints others than its
#: class's. The page wins where it is worse, too. #2150.
KIND_ARMOUR: dict[tuple[str, str], tuple[str, int]] = {
    ("assassin", "executioner"): ("leather", 0),
    ("barbarian", "berserker"): ("hide", 1),
    ("cleric", "warpriest"): ("chain", 2),
    ("druid", "sentinel"): ("hide", 1),
    ("fighter", "knight"): ("plate", 2),
    ("fighter", "slayer"): ("scale", 0),
    ("ranger", "hunter"): ("leather", 0),
    ("warlock", "hexblade"): ("chain", 0),
    ("wizard", "bladesinger"): ("leather", 0),
}


def class_line(key: str) -> ClassLine | None:
    """One class's chassis, by word or by ref. `None` if it is neither."""
    return CLASSES.get(class_word(key))


def kind_line(word: str, chassis: str) -> ClassLine:
    """The class's line, with the weapons and armour this kind's own page prints."""
    printed = CLASSES[word]
    if own := KIND_BANDS.get((word, chassis)):
        printed = replace(printed, bands=own)
    if worn := KIND_ARMOUR.get((word, chassis)):
        printed = replace(printed, armour=worn[0], shield=worn[1])
    return printed


def build_of(cls: str, name: str = "", chassis: str = "") -> Build:
    """One class's build, by name, or the first it lists.

    `cls` may be the word or the compendium ref -- see `class_word` (#339).
    """
    cls = class_word(cls)
    options = BUILDS.get(cls) or ()
    if not options:
        return Build("", CLASSES[cls].key, CON)
    found = next((b for b in options if b.name == name), options[0])
    return kind_build(cls, chassis, found)


#: What a kind of a class carries in place of its class's arms, where its own page
#: hands it a power they cannot make. #2091.
KIND_ARMS: dict[tuple[str, str], tuple[Weapon, ...]] = {
    # Cast through, one hand kept empty: `cf:wizard-bladesinger-f0`, `-f6`, `p14285`.
    ("wizard", "bladesinger"): (replace(LONGSWORD, as_implement=True),),
    ("ranger", "hunter"): (LONGBOW, SHORTSWORD),     # p13588 is a shot
    ("ranger", "scout"): (SHORTSWORD, SHORTSWORD),   # p13619 needs two
}


def kind_build(cls: str, chassis: str, build: Build) -> Build:
    """The build as this kind of the class is armed."""
    arms = KIND_ARMS.get((class_word(cls), chassis))
    if arms is None:
        return build
    # An archer who is a scout still owns the bow, and an old save's knows shots.
    if not any(w.ranged for w in arms):
        arms += tuple(w for w in build.weapons if w.ranged)
    return replace(build, weapons=arms,
                   free_hand=build.free_hand or any(w.as_implement for w in arms))


@cache
def _chassis_map() -> dict[str, str]:
    """Every class-feature ref, beside the chassis it belongs to.

    Read off `class_feature.build`, which is the authority: the ETL mints
    `cf:{class}-{slug}` from exactly this column (`etl/build.py:1781`), so
    the column and the ref cannot disagree. Slugged here because the column
    holds the **printed** sub-class name with printed punctuation, and the
    ref spelling is the one the tree uses everywhere else.

    A blank means class-wide -- every character of the class has it,
    whatever chassis it took.

    **A ref absent from the table is nobody's**, and `made_up` is how a
    dealer asks. Four hand-coined rows used to be read as class-wide, like a
    blank: all four were copies of a printed feature, so every barbarian had
    the berserker's aura and every avenger two oaths. #2385, #2400.

    Cached on the database, which does not change inside a process. A
    rebuild is a new process.
    """
    from combat_engine.db import game

    return {row["ref"]: _slug_chassis(row["build"])
            for row in game().execute("SELECT ref, build FROM class_feature")}


def made_up(ref: str) -> bool:
    """A class feature that no printed table lists. Never dealt to anybody.

    A row that needs one says who gets it with `c.grant_row`, or is declared
    with `cls=""`.
    """
    return ref.startswith("cf:") and ref not in _chassis_map()


#: What each removed copy stood for, by class: `(copy, build, printed row)`.
#: A blank build is any build. Nothing listed means nothing is owed.
_COPIES: dict[str, tuple[tuple[str, str, str], ...]] = {
    "avenger": (("cf:avenger-oath", "", "p3069"),),
    "barbarian": (("cf:barbarian-aura", "berserker", "cf:barbarian-berserker-f1"),),
    "rogue": (
        ("cf:rogue-tactic-stealth", "shadowy", "cf:rogue-scoundrel-f1s2"),
        ("cf:rogue-tactic-club", "cutthroat", "cf:rogue-scoundrel-f1s3"),
    ),
}


def mended(cls: str, build: str, powers: list[str]) -> list[str]:
    """A saved hero's hand, without features that were never printed.

    A save keeps the hand it was dealt, so a hero made before #2400 and #2385
    still holds a hand-written copy. It comes off, and the printed row goes on
    once if this build is owed it. A rogue holding another build's tactic
    loses that too: the page says to choose one.

    The same hand back when there is nothing to do, and an empty hand stays
    empty, since that means "deal me one".
    """
    hand = list(powers)
    for copy, leg, printed in _COPIES.get(class_word(cls), ()):
        if copy not in hand:
            continue
        owed = leg in ("", build)
        if owed and printed not in hand:
            hand[hand.index(copy)] = printed
        if not owed and class_word(cls) == "rogue":
            hand = [p for p in hand if p != printed]
        hand = [p for p in hand if p != copy]
    return hand


@cache
def _granted_map() -> dict[str, frozenset[str]]:
    """Every power ref a chassis GRANTS, beside the `class:chassis` pairs.

    `_chassis_map` above is the same question for a **class feature** and
    cannot answer this one: it is built from `class_feature.build`, so a
    `p` ref is absent from it, `.get(ref, "")` returns `""`, and `""`
    means class-wide. Measured on the dealer before `power.granted_by`
    existed: a fighter **weaponmaster** was dealt `p12660` and `p12668` on
    every seed and is granted neither. `#1259`.

    **A set per ref, because three of the four sharp cases are shared
    across classes.** `p1455` is granted by Cleric/Templar,
    Cleric/Warpriest *and* Druid/Sentinel, so a single string would
    withhold it from a cleric who should have it while no narrowing at all
    hands it to a druid who is not a Sentinel.

    Absent means **no narrowing**, which is both the common case -- 105 of
    the corpus's power rows carry the column -- and the safe direction:
    `etl._granted_by` writes NULL the moment any *granting* feature is
    class-wide.

    Cached on the database, which does not change inside a process. A
    rebuild is a new process, the same bargain `_chassis_map` strikes.
    """
    import json as _json
    import sqlite3 as _sqlite3

    from combat_engine.db import game

    out: dict[str, frozenset[str]] = {}
    try:
        rows = game().execute(
            "SELECT ref, granted_by FROM power WHERE granted_by IS NOT NULL"
        ).fetchall()
    except _sqlite3.OperationalError:
        # **A database built before the column existed**, which `game.db`
        # being git-ignored makes a real state for anybody who has not
        # rebuilt. Empty means no narrowing, which is exactly the
        # behaviour before `#1259` -- so an old database deals the old
        # hand rather than raising halfway through a character.
        #
        # Silent here and **loud in the gate**:
        # `drivers.granted_by_narrows` asserts the column exists and is
        # populated, so a stale database is caught by a check rather than
        # by the narrowing quietly doing nothing. That is the split this
        # project asks for when an exception has to be swallowed.
        return out
    for row in rows:
        try:
            pairs = _json.loads(row["granted_by"] or "[]")
        except ValueError:
            continue
        if pairs:
            out[row["ref"]] = frozenset(str(x).lower() for x in pairs)
    return out


def granted_to(ref: str, cls: str, chassis: str) -> bool:
    """May a character of this class and chassis be dealt that power?

    True for everything the column says nothing about, which is almost
    the whole corpus. For a row a chassis grants, the character's own
    `class:chassis` has to be among them.

    **A character on the plain ladder is refused**, which is the printed
    reading: a row granted only by the Knight is not something the plain
    fighter has.

    The second half of this paragraph used to read *"`chassis_of` answers
    `""` only for a class with no named chassis at all -- in which case no
    row of that class carries the column either"*, and that is false in
    both halves. `loadout` turns `chassis == ORIGINAL` into `""`
    deliberately -- that is the spelling for the plain ladder, which
    `#1191` is about -- and the cleric is the counter-example: it has
    warpriest rows carrying the column and `chassis_of("cleric")` answers
    `'templar'`.

    Measured, which is how the claim came apart:

        cleric, chassis=''           p12601 not dealt, hand 23
        cleric, chassis='templar'    not dealt, hand 23
        cleric, chassis='warpriest'  DEALT,     hand 39

    So a warpriest still gets its own rows and nobody else does. The
    behaviour was right and the explanation was not.
    """
    if ref in gone_with_the_old_line(cls, chassis):
        return False
    pairs = _granted_map().get(ref)
    if not pairs:
        return True
    return f"{cls.lower()}:{chassis.lower()}" in pairs


@cache
def gone_with_the_old_line(cls: str, chassis: str) -> frozenset[str]:
    """Powers named by the features this line replaces and by none it has. #2505.

    The feature that hands one over is gone, on `superseded_for`'s ruling, so the power
    is too. Read off the class page. One with a level of its own may still be picked.
    """
    old = superseded_for(cls, chassis)
    if not old:
        return frozenset()
    from combat_engine.db import game

    out, kept = set(), set()
    for row in game().execute(
            "SELECT ref, build, spec FROM class_feature WHERE lower(class) = ?", (cls.lower(),)):
        named = re.findall(r"\bp\d+\b", row["spec"] or "")
        if row["ref"] in old:
            out.update(named)
        elif not (row["build"] or "").strip() or _slug_chassis(row["build"]) == chassis:
            kept.update(named)
    free = {r["ref"] for r in game().execute("SELECT ref FROM power WHERE level = 0")}
    return frozenset((out - kept) & free)


@cache
def superseded_for(cls: str, chassis: str) -> frozenset[str]:
    """Class-wide feature refs a **named** chassis replaces. #1136.

    Camille, asked directly:

    > *"A character should only get what its class says, so for example the
    > hexblade should not get the features of the standard warlock and vice
    > versa. IIRC the major thing they share is just power selection."*

    `class_feature.build` is empty for the original ladder, and empty read
    as *"every character of this class"* -- so a character on an Essentials
    chassis held **both** ladders. Measured on the warlock: 69 rows of one
    chassis, 60 of another, and 29 class-wide ones that are the first
    book's own pact ladder, all seven pacts included. Twice the character.

    **The compendium is inconsistent about this rather than silent, which
    is the fact that decides the rule.** Of the 12 classes carrying more
    than one chassis, **4 name the base one** -- so for those every row
    already says which chassis it belongs to and nothing leaks. The other
    8 leave it blank. There is nothing to invent: the data names the base
    chassis where it bothered to.

    **The rule is level coverage, not a per-class table**, and that is
    measurable rather than a judgement. A chassis that *replaces* the
    ladder has a row at every `ord` the blank one occupies. Measured over
    all 12 pairings:

        blank ords a named chassis does NOT cover:  0, in 11 of 12
        the exception: bard -- Skald covers 0-5, the blank ladder has 6

    So a blank row applies only where the chosen chassis has no row at
    that `ord`. That drops **144** blank rows across the 12 pairings and
    keeps exactly **2** -- `cf:bard-f6` and `cf:bard-f6c0`, at the one
    uncovered level.

    **And those two are a power grant**, which is the one thing Camille
    named as shared -- `cf:bard-f6`'s whole spec is *"You gain the p2887
    power"*. So the rule and the ruling agree on the only case where a
    blanket "drop every blank" would have been wrong, which is why the
    coverage test is the rule rather than a carve-out beside it.

    **Empty when the chassis is blank**, deliberately: a class with no
    named chassis has the blank rows *as* its ladder, and dropping them
    would leave a character with no features at all. Half of the 26
    classes are in that state.
    """
    if not chassis:
        return frozenset()
    from combat_engine.db import game

    rows = game().execute(
        "SELECT ref, ord, build FROM class_feature WHERE lower(class) = ?",
        (cls.lower(),),
    ).fetchall()
    covered = {r["ord"] for r in rows
               if _slug_chassis(r["build"] or "") == chassis}
    return frozenset(r["ref"] for r in rows
                     if not (r["build"] or "").strip()
                     and r["ord"] in covered)


def _slug_chassis(name: str) -> str:
    """The ref spelling of a printed chassis name. Mirrors `etl/build._slug`."""
    import re

    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


#: The name of a class's **original** ladder -- the rows whose
#: `class_feature.build` is blank, which is the first printing.
#:
#: Camille's ruling on `#1191`, asked whether the original should be a name
#: or a fallback, 2026-11-10, verbatim:
#:
#:   > *"make the original a named option."*
#:
#: The bug it settles: blank meant two things at once -- *"this row belongs
#: to every character of the class"* and *"this character took no named
#: chassis"* -- so once a class had one named chassis there was no way left
#: to ask for the plain one. Measured on the sorcerer: `elementalist` is its
#: only declared name, `superseded_for` drops all three of its class-wide
#: rows, and **every dealt sorcerer was an elementalist**.
#:
#: A generic English word rather than a printed one, because the compendium
#: prints no build name for a first printing: 8 of the 12 multi-chassis
#: classes leave the column blank, which is `superseded_for`'s own
#: measurement. The other 4 name theirs and need none of this.
#:
#: It is a **name for the blank**, not a third state: `loadout` resolves it
#: straight back to `""` before either filter reads it, so the rows a
#: character gets are identical to what the blank gave. What changes is
#: that it can be *asked for*, and that `Sheet.chassis` can record it.
ORIGINAL = "original"


#: A class feature that is one option *of* another -- `cf:X-f4s2`. The
#: distinction `ladder_row` turns on: a sub-option has siblings and so
#: must be chosen among, a parent does not.
#:
#: **Named `_FEATURE_` because `_SUB_OPTION` is taken**, by the racial-trait
#: one 230 lines down (`^rt:...-s(\d+)$`). Written as the bare name this
#: was silently shadowed by it, so the test answered **False for every
#: class feature** and `ladder_row` dealt all six Apprentice schools at
#: once -- `#851`'s exact bug, introduced by the guard against it.
_FEATURE_SUB_OPTION = re.compile(r"-f\d+s\d+$")

#: Feats that buy one more pick from a race's "choose one" list.
#:
#: `f604` is the only card: *"select a new `r33` elemental
#: manifestation. When you take a short rest or an extended rest, you can
#: adopt this new elemental manifestation instead of the one you had been
#: exhibiting."* -- and *"you can take this feat multiple times"*.
#:
#: **A table here rather than a header field**, which is the opposite of
#: `Power.skill_powers`' call and for a stated reason: the thing being
#: widened is a **race line**, not a power pool, and `RaceLine` is
#: chargen's own object -- a header field would have content declaring a
#: fact about a table only chargen reads. `ARMS_IN_THE_HAND` below is the
#: same shape for the same reason.
#:
#: The swap-at-a-rest half of that card is not here: adopting one
#: manifestation *instead of* another is a rest-time re-tune, which is
#: `chargen.retrain_on_rest`'s territory and a different sentence.
MORE_MANIFESTATIONS: frozenset[str] = frozenset({"f604"})


#: Forks whose chosen arm is a row the character **holds**, rather than one
#: its parent hands over or never grants at all.
#:
#: **Named rather than derived, because the cards differ and nothing in
#: them is readable.** `ladder_row` refuses a sub-option whose parent is a
#: `BUILD_OPTIONS` entry -- right for the warlock's pacts, where
#: `drivers.hexblade_pacts` asserts outright that *"a dealt hexblade is
#: handed NONE of the fork options"*, and wrong for these two, where the
#: arms are ordinary traits with no gate of their own and nothing else
#: puts them in a hand.
#:
#: Measured, which is why the list has exactly two entries: adding
#: `BUILD_OPTIONS` entries for 21 parents took **8 arms** to zero hands
#: -- `cf:artificer-f0s0`, `f0s1` and all six `cf:wizard-arcanist-f0sN`
#: -- and `drivers.rest_reaches_a_row` went red, because the artificer's
#: reservoir is one of them. Every other fork's arms were already
#: unreached before that change and are not this list's business.
#:
#: Tried and rejected: asking whether the parent's body calls
#: `c.grant_row`. Measured over all 24 such parents, **4** do and the
#: hexblade's is not among them -- so the test would have dealt the
#: hexblade its arms, which is the thing the guard exists to prevent.
ARMS_IN_THE_HAND = frozenset({
    "cf:artificer-f0",
    "cf:wizard-arcanist-f0",
})

#: Features with one arm per domain, vice or virtue, whose own body reads the
#: choice off another feature and grants the one arm. Dealing the arms as well
#: switched on all of them: a warpriest had nine domains' features. #1923.
ANSWERS_ELSEWHERE = frozenset({
    *(f"cf:cleric-warpriest-f{n}" for n in (0, 3, 5, 6, 8, 9, 10, 11, 12)),
    "cf:paladin-blackguard-f5", "cf:paladin-blackguard-f11",
    "cf:paladin-cavalier-f6", "cf:paladin-cavalier-f10",
})


def feature_level(ref: str) -> int:
    """The printed level a class feature is gained at.

    The symbol 32 rows carried as `chargen.feature_level()`, and the thing
    `#1261` is about: `class_feature` has no level column, so nothing in
    `game.db` can answer this. `combat_engine.levels` is the printed map --
    169 of its 395 rungs come from the compendium's own name (which begins
    `Level N `), the rest from the class pages' progression tables and
    `Level N:` headings, with the provenance on every line.

    Lives here rather than in `levels.py` because a *row* asks it, and a
    row reaches `chargen`; `levels.py` stays a table with one resolver and
    no knowledge of who is asking. A sub-option resolves to its parent, so
    `cf:X-f9s2` and `cf:X-f9` cannot disagree.

    Answers **1** for anything the map has not got -- see `level_of`. So a
    row asking about a plain-class feature gets the honest "as early as it
    can be" rather than a zero that reads as "never".
    """
    return level_of(ref)


def ladder_row(p, level: int = 1) -> bool:  # noqa: ANN001
    """Is this class-feature row part of the chassis ladder a character of
    `level` is dealt?

    **`p.level == 0` was the whole test, and it left one written chassis
    undealable.** Every other chassis declares its ladder at level 0,
    which is this tree's spelling for "from the start". `cf:wizard-mage`
    declares its rows at their **printed** levels -- 1, 4, 5, 8, 10 -- so
    none was selected and a level-10 mage came out with **0** class
    features. 24 written, unmarked rows, reachable by nobody. #1247.

    Three clauses, and each one is load-bearing:

    * **at or below the character's level.** A level-1 mage gets the
      level-1 school and not the 10th-level one.
    * **not an attack power.** The other 4 rows above level 0 in the tree
      -- `cf:warlock-f1c10`..`c12` and `cf:barbarian-f2c0` -- are at-will
      and daily *attacks* (`is_attack=True`), and `loadout`'s `deal`
      already hands them out from the power gains: `cf:warlock-f1c11` is
      in a dealt vestige warlock's list today. Selecting one here would
      spend a **feature** on a card the attack line was going to deal, so
      the character comes out one attack power short with nothing failing.
      The split is exact: 24 traits, all the mage's, and 4 attacks, none
      of them.
    * **names a leg.** A row above level 0 is dealt only if the character's
      fork chose it. Without this, `p.level <= level` deals a level-5 mage
      all **six** Expert schools at once, which is `#851`'s "one character
      being two sub-classes" one level down and worse than dealing none --
      measured, and recorded on `declared_chassis` before this existed.
      The mage's later groups (`f3`, `f4`, `f5`, `f6`) are **dependent**
      choices -- *"a school different from the one you chose"*, *"one for
      which you have Apprentice"* -- which no leg can express, so they stay
      ungated and stay undealt. `#1247` holds that half.

    The caller still applies the leg *match* (`leg_named_by(p) in ("",
    build.name)`), so this only asks whether a leg was named at all.
    """
    # **A sub-option whose parent CHOOSES among them is not dealt**, at any
    # level, because the parent grants the one it chose. Without this a
    # level-0 sub-option with no leg gate is dealt to every character of
    # the chassis -- measured on the witch, whose two covens both arrived
    # at level 1, which is `#851` exactly.
    #
    # The leg is the other way of choosing and is tested below; this is the
    # `BUILD_OPTIONS` way, for a fork the legs cannot carry because they
    # are already spent. #642.
    #
    # **A leg-keyed fork is one the legs DO carry, so the refusal does not
    # reach it** -- which is the distinction the paragraph above draws and
    # `#1427`'s first fix then broke. Giving thirteen leg-decided forks a
    # `BUILD_OPTIONS` entry brought them under this guard, and their arm
    # rows stopped being dealt at all: a cosmic sorcerer was no longer
    # dealt its cosmic arm, so a written, unmarked, audited row simply
    # stopped running for every character that takes it. `drivers.chassis`
    # caught it and names the sorcerer's four legs; nothing else did,
    # because a row that is never dealt is silent rather than wrong.
    #
    # Dealing it is safe precisely because the leg gates it -- the caller
    # applies `leg_named_by(p) in ("", build.name)`, so only the arm whose
    # leg the character took is ever handed over.
    #
    # **The test is the arm's OWN header gate, not whether its fork is
    # leg-keyed**, and the broader version was wrong. A first attempt
    # exempted every arm of a fork all of whose arms are in
    # `OPTION_PACT`, which is true of the warlock's pact forks -- where
    # the parent really does grant the one it chose, so a hexblade was
    # dealt arm rows on top of the parent's copy. `drivers.hexblade_pacts`
    # names it: "a dealt hexblade is handed NONE of the fork options".
    #
    # `leg_named_by` is the difference, and it is exactly the distinction
    # the paragraph above draws: `cf:sorcerer-f0s0` answers 'cosmic' and
    # `cf:warlock-hexblade-f1s0` answers '', because the first is gated by
    # the leg that took it and the second is handed over by its parent.
    if _FEATURE_SUB_OPTION.search(p.ref) and not leg_named_by(p):
        parent = _FEATURE_SUB_OPTION.sub(
            lambda m: m.group(0).split("s")[0], p.ref)
        if ((parent in BUILD_OPTIONS and parent not in ARMS_IN_THE_HAND)
                or parent in ANSWERS_ELSEWHERE):
            return False
    # **The PRINTED level, which `Power.level` does not carry.**
    # `class_feature` has no level column (`#1261`), so every class feature
    # imports at level 0 and this branch used to be a bare `return True` --
    # which dealt a 1st-level character its chassis's whole ladder.
    # Measured: a dealt fighter held **26** knight rungs, 27th-level
    # features included, and `audit.board`'s caster carried 92 known rows.
    #
    # `combat_engine.levels` is the printed map, read off the page and
    # carrying its provenance per entry. It answers 1 for anything it has
    # never seen, so a plain-class feature and a rung declared after it was
    # written behave exactly as they did before -- this narrows what is
    # dealt and can never withhold a row the map does not know about.
    if p.level == 0:
        return feature_level(p.ref) <= level
    # **A numbered power is a pick, never a feature.** `is_attack` alone let
    # every utility and every attack with no attack line through, free: a
    # level-10 wizard held 52 numbered powers where the page gives 11. #1923.
    if p.level > level or p.is_attack or not p.ref.startswith("cf:"):
        return False
    # **A PARENT feature above level 0 is dealt without naming a leg**, and
    # the leg clause was about sub-options all along. The risk it guards is
    # `#851`'s -- six Apprentice schools at once -- and that needs
    # *siblings*: a parent has none, so dealing one cannot over-grant. It
    # is then free to read a build-time choice and grant among its own
    # options, which is what `cf:wizard-mage-f3` does for the second
    # school a leg cannot express.
    #
    # Measured before relaxing it: of the 28 declared rows above level 0,
    # **24 are sub-options and the other 4 are attack powers** already
    # refused by the clause above. So this moved nothing on the day it
    # landed and opens the one shape that was stuck. #1247.
    return bool(leg_named_by(p)) or not _FEATURE_SUB_OPTION.search(p.ref)


def chassis_of(cls: str, named: str = "") -> str:
    """The chassis a character of this class has, defaulting to its first.

    **Only chassis the tree has actually declared are candidates, and
    getting that wrong broke eight classes in the first draft.** The
    database lists every chassis the books print, including the 17 nobody
    has written (#642). Choosing the first of *those* gave a fighter
    `knight`, which has no declared row at all, so the filter in `loadout`
    excluded the eight `weaponmaster` features it does have and the fighter
    came out with no class features whatsoever. Same for the assassin,
    barbarian, bard, druid, paladin, ranger and warlock. A wizard-only test
    could not see it; only the whole-corpus control could.

    So the candidates are chassis with a declared level-0 row, which also
    makes this self-correcting as #642 lands: a chassis becomes choosable
    exactly when it becomes real.

    **First in ref order, deliberate rather than arbitrary.** 23 of the 25
    classes declare exactly one chassis, so "first" and "only" are the same
    string and nothing is being chosen. The sorcerer declares one name plus
    class-wide rows, which is also unambiguous.

    The wizard is the single class where this is a real choice -- it declares
    `arcanist` (ten rows) and `sha-ir` (three) and has been dealt **both**,
    so every wizard carried two sub-classes' features. Ref order picks
    `arcanist`, which is right on the merits too: the class's main chassis
    and the larger ladder. `sha-ir` stays reachable by naming it, and
    `scripts/fight.py` does.

    An unknown name is returned as given rather than corrected. A caller
    asking for a chassis this class has not got gets a character with no
    chassis rows, which is louder than silently substituting the default.
    """
    if named:
        return named
    return _declared_chassis().get(cls, "")


@cache
def _declared_chassis() -> dict[str, str]:
    """Each class's default chassis: the first it has a declared row for.

    Keyed on the registry rather than the database, for the reason
    `chassis_of` gives at length. Cached on both, neither of which changes
    inside a process.
    """
    import combat_engine.content
    from combat_engine.engine.dsl import REGISTRY

    belongs = _chassis_map()
    found: dict[str, set[str]] = {}
    for ref, power in REGISTRY.items():
        if not ref.startswith("cf:") or power.level != 0:
            continue
        chassis = belongs.get(ref, "")
        if chassis:
            found.setdefault(power.cls, set()).add(chassis)
    return {cls: sorted(names)[0] for cls, names in found.items()}


def scores_for(line: ClassLine, build: Build) -> dict[Ability, int]:
    """The class's own numbers, rearranged so the build's leg is the good one.

    What the build changes is *which ability gets which*. A battle cleric and
    a devoted cleric are the same six numbers in a different order, which is
    exactly what picking a leg means.

    **The class page's own numbers give the order, not the values.** The page
    prints its recommendation with the racial bonus already in it -- an 18 at
    the top -- so using them as a base and then adding the race again made a
    20. The ranking is what the page is really saying, and `STANDARD_ARRAY`
    supplies the values a character actually buys.
    """
    values = list(STANDARD_ARRAY)
    out: dict[Ability, int] = {}

    # 16 to the primary, the first 14 to the secondary.
    head: list[Ability] = []
    for ability in (build.primary, build.secondary):
        if ability is not None and ability not in head:
            head.append(ability)
    for ability, value in zip(head, values, strict=False):
        out[ability] = value

    # **The second 14 shores up the weakest defence**, which is the half of
    # Camille's ruling the old code could not express: it handed the third
    # value to the class page's third-ranked ability instead, so a build
    # whose page ranks a third attack stat got nothing for its worst save.
    spent = len(head)
    if spent < len(values):
        # For the shield it carries, which is not always the one it knows.
        shore = _shores_up(replace(line, shield=_shield_for(
            line, list(build.weapons or line.weapons), build.free_hand)), out)
        if shore is not None:
            out[shore] = values[spent]
            spent += 1

    # The rest in the page's own ranking, then printed order for anything it
    # does not name. **A fixed order, never a random one** -- Camille left
    # this open ("either assigning ability scores 3 to 6 randomly, or always
    # doing it on a particular order are fine") and determinism decides it:
    # `dealt_hand` keys on `seed:cls:build.name` and the replay fixtures pin
    # the party, so a random tiebreak would add a second source of variation
    # to something that has to replay identically, and would need a
    # distribution to gate where a fixed order needs one expected sheet.
    rest = [a for a in line.scores if a not in out]
    rest += [a for a in Ability if a not in out and a not in rest]
    for ability, value in zip(rest, values[spent:], strict=False):
        out[ability] = value
    return out


def base_scores(who: Character, line: ClassLine,
                build: Build) -> dict[Ability, int]:
    """The array this character CHOSE, or the one the dealer arranges.

    `#793`'s item (3). `scores_for` reads the class page's ranking and
    arranges `STANDARD_ARRAY` by it, which is the right answer for a
    dealt character and the wrong one for a person who wants the 16
    somewhere else.

    **The base array, before the race.** `scores_at` is the one reader and adds
    the racial +2s, so a field holding the final numbers would count the race
    twice. What a person assigns is the base.

    `who.scores` is keyed on `Ability.value` for the `Sheet` round-trip
    -- see the field -- so the enum is rebuilt here rather than at each
    site. An unknown key would raise `ValueError` from `Ability`, which
    is the honest direction: a saved sheet naming an ability this build
    does not know should not quietly read as a 10.
    """
    if who.scores:
        return {Ability(k): v for k, v in who.scores.items()}
    return scores_for(line, build)


#: The levels at which two abilities go up by one.
RISES = (4, 8)


def raised(who: Character, build: Build) -> list[Ability]:
    """Every +1 the levels so far have given, in order: two at each of `RISES`.

    The player's own pick where there is one, else the main and second ability.
    """
    out: list[Ability] = []
    for at, step in enumerate(RISES):
        if who.level >= step:
            own = who.rises[2 * at:2 * at + 2]
            out += [Ability(a) for a in own] or [build.primary, build.secondary]
    return out


def scores_at(who: Character, line: ClassLine, build: Build) -> dict[Ability, int]:
    """The scores this character has at its level: the array, the race, the increases.

    What the board, the sheet and a feat's prerequisite all read. PHB p.28 raises
    the scores before it hands out the feat: *"If you increased an ability score,
    you might meet the prerequisites for some feats that you didn't qualify for
    before."* #1989.
    """
    scores = base_scores(who, line, build)
    race = RACES.get(who.race) if who.race else None
    if race is not None:
        for ability in race.taken(build, who.race_up):
            scores[ability] = scores.get(ability, 10) + 2
    # Level 4, 8 and so on raise two scores by one. Applied here rather than
    # recorded, so a level 8 character is derivable from its class and level.
    #
    # **Primary and secondary, which is Camille's ruling on `#1013`:**
    #
    #   > *"Almost always, the character should be improving their primary
    #   > and secondary abilities. The primary would be what their attack
    #   > rolls key off and the secondary is what their riders key off.
    #   > Adjust that for autogen."*
    #
    # This was `primary` and **CON**, which is a defensible house pick -- it
    # buys hit points and surges -- and not what the autogen should want: a
    # character's riders key off the secondary, so raising CON instead left
    # every rider a point behind for the whole paragon tier.
    #
    # No fallback needed and that was checked rather than assumed:
    # `Build.secondary` is not optional, and across all **99** declared
    # builds it is never unset and never equal to the primary.
    #
    # The printed rule lets a *player* pick any two, which is `rises`. #1951.
    for ability in raised(who, build):
        scores[ability] += 1
    return scores


def _shores_up(line: ClassLine, placed: dict[Ability, int]) -> Ability | None:
    """Which unplaced ability most needs the second 14. `#992`.

    *"the other 14 should shore up the last defense, if possible"* -- so this
    finds the weakest of the three ability defences given what is placed so
    far, and returns a free ability backing it.

    **Asked of `defences` rather than re-derived**, which matters: a class
    adds `+2` to the defence it is good at and a shield adds to Reflex, so
    the weakest defence is not simply the pair with the lowest scores.
    Re-computing `max(mod(STR), mod(CON))` here would have ignored both and
    picked the wrong save for every class with a defence bonus.

    Unplaced abilities read as 10 through `defences`' own `.get(a, 10)`,
    which is the floor the remaining `13, 10, 10` cannot go below.

    Ties broken by a fixed order and never randomly -- see `scores_for`.
    Between the two abilities backing a defence, the class page's own ranking
    wins, because that is the class stating which of the pair it would
    rather have; printed order settles what the page does not name.
    """
    pairs: dict[object, tuple[Ability, ...]] = {
        FORT: (STR, CON),
        REF: (DEX, INT),
        WILL: (WIS, CHA),
    }
    standing = defences(line, placed, 1)
    # **Will first, and Camille's own worked example is why.** The ruling's
    # swordmage puts its second 14 "in wisdom or charisma to get a better
    # will save" -- and measured, that build's Fortitude and Will are
    # **tied at 12**, because the swordmage already carries a printed +2
    # Will that the example does not mention. So the example is not a
    # statement about which defence is lowest; it is the one piece of
    # evidence about which way a *tie* should go, and it says Will.
    #
    # Fortitude before Reflex for the rest of the order, on the one asymmetry
    # this engine has: `defences` adds the shield to Reflex and to nothing
    # else, so Reflex is the least likely of the three to be the real weak
    # point. No evidence either way beyond that, and a fixed order is the
    # delegated decision.
    order = [WILL, FORT, REF]
    weakest = min(order, key=lambda d: (standing[d], order.index(d)))
    free = [a for a in pairs[weakest] if a not in placed]
    if not free:
        return None
    ranked = [a for a in line.scores if a in free]
    return ranked[0] if ranked else free[0]


#: A race's page, the way `ClassLine` is a class's.
#:
#: Every number is read off the `race` table -- the size and the ability
#: scores are columns, and the speed, the fly speed, the skill bonuses and
#: the healing-surge step are parsed out of the printed block the way
#: `content/loader.py` parses a companion's. Nothing here is transcribed:
#: a hand-typed +2 is a number nothing can check, and a wrong one leaves
#: every power working and the character quietly wrong.
#: A race's "choose one" sub-option row: `rt:<race>-s<N>`, as
#: `etl.item.sub_options` mints them. Distinct from a plain trait's
#: `rt:<race>-t<N>`, and the distinction is load-bearing -- see
#: `RaceLine.manifestations` for what collecting both together would cost.
_SUB_OPTION = re.compile(r"^rt:[a-z0-9]+-s(\d+)$")


def _sub_option_order(ref: str) -> int:
    """Printed order, from the ref. `-s10` sorts after `-s9`, not before.

    A plain `sorted()` is alphabetical, which puts `-s10` between `-s1` and
    `-s2`. One race prints thirteen of these, so the wrong order is not
    hypothetical -- and the number is the page's order, which is the only
    thing the ref carries.
    """
    found = _SUB_OPTION.match(ref)
    return int(found.group(1)) if found else -1


@cache
def _trait_refs(rows: int, *, choices: bool = False) -> tuple[str, ...]:
    """Every racial trait row, read once per size of the registry.

    `spawn` asks for each hero, and reading all the rows each time was two
    thirds of its cost. `rows` is only the key: a new row makes a new answer.
    """
    from combat_engine.engine.dsl import REGISTRY

    return tuple(r for r in REGISTRY
                 if r.startswith("rt:") and bool(_SUB_OPTION.match(r)) == choices)


@dataclass(frozen=True)
class RaceLine:
    ref: str
    size: Size
    speed: int
    #: Extra movement modes and their speeds, e.g. `{"fly": 6}`.
    modes: dict[str, int]
    #: The printed ceiling on how high this race may fly -- *"(altitude
    #: limit 1)"* -- or `0` for none.
    #:
    #: **On the sheet and not in a trait row**, for `initiative`'s reason
    #: one field down and for one of its own: `features/racial.py`'s
    #: charter puts a fly speed *"on the sheet or in `RaceLine.granted`"*,
    #: and a ceiling that lived anywhere else would be read off a
    #: different place from the speed it limits.
    #:
    #: `falling._altitude_limit` is the only reader, and it takes the
    #: **lowest** standing limit rather than the sum -- so `f3788` raising
    #: this to 2 has to displace the 1 rather than add to it. #1508.
    altitude: int
    #: The printed word -- "Normal", "Low-light", "Darkvision". `_born_sight` lays it.
    vision: str
    #: The +2s the page always gives.
    fixed: tuple[Ability, ...]
    #: The "+2 X **or** +2 Y" pair, of which one is taken. Empty for a race
    #: whose two bonuses are both fixed.
    choices: tuple[Ability, ...]
    #: "+2 History, +2 Intimidate" -> (("history", 2), ("intimidate", 2)).
    skills: tuple[tuple[str, int], ...]
    #: The healing surges the race adds or takes away, and it is usually 0.
    surges: int
    #: "+2 racial bonus to initiative checks", which three races print.
    #:
    #: A **number on the sheet**, not a trait row, because a trait cannot
    #: reach it: `Encounter.start` rolls initiative and *then* arms traits,
    #: so a row laying this bonus would lay it on a roll already made. It
    #: is the same reason the skill bonuses are laid in `spawn`.
    initiative: int
    #: The race's own racial powers, by ref.
    #:
    #: Read off the `power` table -- `kind='Racial'`, `class=<this race>`,
    #: `level=0` -- and **not** off the block's prose. Fifteen races name
    #: their power in words the importer stripped, so a spec-only reading
    #: found nothing for a third of them; the higher levels are the racial
    #: *utility* powers a character takes at 2, 6 and 10, which are slots
    #: and not something the race hands over. The ones the block does name
    #: come first, because that is the order the page offers them in.
    powers: tuple[str, ...]
    #: **Which refs the printed fork offers**, or `()` when the block
    #: prints no choice at all. `granted` picks one of these.
    #:
    #: A `bool` until #914, and the boolean could say *that* a race chooses
    #: without saying *what between* -- so for three races whose other leg
    #: is a **trait** rather than a power the candidate list held one
    #: option, and 40 seeds dealt 40 identical characters. A member may be
    #: a trait ref or a power ref; `_fork_members` derives it and carries
    #: the three rules.
    #:
    #: For the five races whose alternatives are all racial powers this is
    #: exactly `powers`, which is what keeps them dealing the same
    #: characters they dealt before.
    one_of: tuple[str, ...]
    #: The race this one is a **variant of**, or `""` for a race of its own.
    #:
    #: Nine of the 55 imported races carry no sheet numbers at all --
    #: `size=''` and `scores='{}'` -- and were skipped outright, so none of
    #: them could be named or dealt. They are not thin imports: **all 21 of
    #: their traits print a "replaces" clause**, so they are variants by
    #: construction and the page expects them to inherit.
    #:
    #: Derived rather than imported, because the clause names its target by
    #: **ref** in the stored spec and every one of the nine resolves to
    #: exactly one parent:
    #:
    #:     r54 r55 -> r2      r56 r57 r64 -> r3
    #:     r58 r59 -> r4      r67 r68     -> r1
    #:
    #: so no ETL change and no rebuild was needed for it. #896.
    parent: str = ""
    #: What this variant's traits say they **replace**, by ref, in three
    #: forms the pages actually use: a trait (`rt:r1-t0`), the ability-score
    #: pair (a bare `r1` -- "replaces the normal racial ability score
    #: bonuses for r1"), and a granted power (`p1448`).
    #:
    #: `traits` drops a named trait; the second pass of `_races_from_the_book`
    #: has already swapped the scores, the skills and the power. #896, #1979.
    replaces: tuple[str, ...] = ()
    #: The race whose printed skill training this one has: its parent's, or
    #: `""` where that is one of the things replaced. #1979.
    trains_as: str = ""

    @property
    def traits(self) -> list[str]:
        """The trait rows written for this race, by ref.

        Found by naming rather than listed, for the reason `loadout` draws
        from the registry: a list beside the rows goes stale the moment one
        lands. A racial trait is `rt:<race>-<what it does>`, and the dash is
        part of the prefix so that `r1` does not collect `r10`'s.

        A variant has its parent's too, less the ones its own replace. #1979.
        """
        # Imported for the side effect: this is what registers the rows.
        import combat_engine.content
        from combat_engine.engine.dsl import REGISTRY

        rows = _trait_refs(len(REGISTRY))
        kin = [r for r in rows if self.parent and r.startswith(f"rt:{self.parent}-")
               and r not in self.replaces]
        return sorted([*kin, *(r for r in rows if r.startswith(f"rt:{self.ref}-"))])

    @property
    def manifestations(self) -> list[str]:
        """The race's "choose one" trait rows, by ref, in printed order.

        **Kept out of `traits` deliberately, and this is a guard rather
        than tidiness.** `traits` collects by prefix, so the moment a
        `rt:<race>-s<N>` row is declared it would be picked up with the
        rest -- and these are *alternatives*. One race prints thirteen, so
        a character would carry +1 Reflex **and** +1 Fortitude, resist 5
        fire **and** resist 5 lightning, and breathe underwater. That is
        `m5808a0`'s rule at the scale of a whole race: a row stronger than
        its printed line is worse than an absent one.

        Empty today -- none of the 18 is declared, #548 -- which is why
        this lands before them rather than after.
        """
        import combat_engine.content
        from combat_engine.engine.dsl import REGISTRY

        return sorted(
            (r for r in _trait_refs(len(REGISTRY), choices=True)
             if r.startswith(f"rt:{self.ref}-")),
            key=_sub_option_order,
        )

    def granted(self, pick: Random | None = None,
                extra: int = 0, pinned: Iterable[str] = ()) -> list[str]:
        """The rows a character of this race carries into a fight.

        Its traits, and its racial powers -- or **one** of them where the
        block says to choose, which is the difference between a race that
        prints two powers and one that prints thirteen manifestations and
        asks for one.

        **`extra` is how many MORE of a "choose one" list the character
        may carry**, and one feat prints it: `f604` -- *"select a new
        elemental manifestation"*, and *"you can take this feat multiple
        times"*. `MORE_MANIFESTATIONS` is what the dealer counts it
        from.

        Capped at the list, so a feat held by a race with nothing left to
        choose grants nothing rather than raising, and `0` is every
        character that does not hold it.

        **A manifestation is one choice with two halves**, so the chosen
        sub-option *trait* comes in beside the chosen *power* rather than
        being picked separately. The pairing is read off the sub-option's
        own spec, which names its card -- that is what
        `etl.item.sub_options` identifies the family *by*, "the power each
        one grants, not a list of headings" -- so there is nothing to
        record and no second decision to get out of step.

        **`pinned` is the sheet's own answer and overrides the draw**, in
        exactly the shape `power_swap(pinned=)` already has and for the
        same reason `#1707` gives there: without it a re-tune is undone on
        the next spawn, because the draw picks again and the choice a
        person made is gone. The records are `manifest:<race>:<ref>` and
        `spawn` writes them.

        **It TOPS UP rather than replacing, which is the half that would be
        easy to get wrong.** `f604` can be held more than once, so a sheet
        may pin one manifestation while the feat count says two: the pins
        come first, in their recorded order, and the draw fills whatever
        is left. Pinning more than the character may carry takes the first
        `want` of them rather than raising, which is the same clamp the
        `extra` cap above applies.

        Only a pin naming a row in this race's own `one_of` counts, so a
        sheet carrying another race's manifestation -- a hybrid reloaded
        against one of its two lines -- is ignored rather than granted
        something this race does not have. `#1446`.
        """
        from combat_engine.engine.dsl import REGISTRY

        written = [p for p in self.powers if p in REGISTRY]
        if not self.one_of:
            return [*self.traits, *written]
        # **`pick` makes the choice a choice.** Without one this answered
        # `written[:1]` for every character of the race, so a half-elf
        # always borrowed the same power of two, an `r33` always the same
        # manifestation of thirteen, and an `r44` always the same aspect of
        # three. Nothing dealt it and nothing recorded it, which is what
        # left nine feats keyed to the borrowed row unreachable: the row
        # they key on was never the one dealt.
        #
        # Seeded and uniform rather than scored. Every other build decision
        # goes through `choices.sample` against a scored option list, and
        # there is no scorer for a racial power yet -- so this is the same
        # fallback `deal_race` takes when `SCORED_CHOICES` is off, which is
        # honest about being a draw rather than a judgement. A scorer is
        # `race_options`-shaped work and can replace this without moving
        # the signature.
        #
        # `pick=None` keeps the old answer exactly, which is what lets
        # `choices.race_options` go on ranking a **race** without a
        # particular pick entering the ranking. #680.
        # **The options are `one_of`, which may name a trait.** This read
        # `self.powers`, so a fork whose other leg is a trait offered one
        # option and chose it every time -- `r6` gave the same answer for
        # 40 seeds, and nine feats keyed to the trait it never chose. #914.
        #
        # Only declared refs are offered: `r6`'s second leg is an entry
        # reading "you have the <power> power" and carries no row, so the
        # power is the playable half and the entry drops out here.
        options = [m for m in self.one_of if m in REGISTRY]
        if not options:
            return [*self.traits, *written]
        want = min(1 + max(extra, 0), len(options))
        # **The pins first, then the draw fills the rest.** The draw is
        # taken either way, so `pick` advances identically whether or not
        # a sheet carries pins -- the rule every dealer here follows, and
        # what keeps a pinned character on the same stream as a fresh one.
        keep = [r for r in options if f"manifest:{self.ref}:{r}" in set(pinned)]
        drawn = (options[:want] if pick is None
                 else sorted(pick.sample(options, want)))
        chosen = [*keep[:want],
                  *(r for r in drawn if r not in keep)][:want]
        # **And the legs not taken come off.** A trait leg is in `traits`
        # and would otherwise be handed over beside the power that was
        # chosen instead -- which is what the tree works around today, with
        # `rt:r6-t3` opening `if _holds(c, "p13689"): return` because the
        # dealer gave it both. That guard is now belt as well as braces.
        spurned = set(self.one_of) - set(chosen)
        kept = [t for t in self.traits if t not in spurned]
        taken = [p for p in chosen if p in self.powers]
        return [*kept, *self._manifestation_for(taken), *taken]

    def one_power(self, pick: Random | None = None) -> str:
        """The **one** racial power a character of this race carries.

        `granted` above answers the whole question -- traits and powers
        together, with a "choose one" fork resolved -- and one card needs
        only the power half, for a race the character is **not**:
        `f3568`, *"you gain the racial power of the race you chose with
        your rt:r47-t1 racial feature (if that race has more than one
        racial power, choose one of the powers, and you gain only that
        one)"*.

        The parenthetical is what makes this its own method. Measured over
        the 46 races with no `parent`, which is the set `deal_race` draws
        from and so the set `race2` can hold: 39 print exactly one racial
        power, 6 print more than one (`r1`, `r14`, `r16`, `r33`, `r44`,
        `r61`) and one prints none (`r41`). So the choice is real for 6,
        forced for 39, and `""` for the one -- and `""` is a card outcome
        rather than a failure, since a race with no racial power grants
        nothing to gain.

        Over all **55** entries it is 7, because the variant `r68` prints
        two as well. Said because this method does not check for a parent
        and a caller handing it a variant gets a real answer; it is the
        *dealer* that keeps the draw to the 46.

        **Off the declared powers and deliberately NOT narrowed by
        `one_of` first, which the first draft did.** That draft preferred
        the race's own printed fork on the reasoning that this card's
        parenthetical should not second-guess it -- and the branch is
        **dead**: measured over all 55 races, there is not one where
        `one_of` names a strict subset or a different order of the
        declared powers, so `forked or written` was `written` every time.
        Found by planting it and watching every arm stay green. If a race
        ever forks *within* its powers, this is where that goes, and
        `granted` is the method that already resolves such a fork.

        `pick=None` takes the first, which is what every `granted` caller
        without a `Random` already gets.
        """
        from combat_engine.engine.dsl import REGISTRY

        options = [p for p in self.powers if p in REGISTRY]
        if not options:
            return ""
        if pick is None or len(options) == 1:
            return options[0]
        return str(pick.sample(options, 1)[0])

    def _manifestation_for(self, chosen: list[str]) -> list[str]:
        """The sub-option trait that goes with the power picked, if any.

        Returns at most one. An unwritten sub-option, or a power no
        sub-option names, gives nothing -- which is the state today and
        leaves `granted` exactly as it was.
        """
        if not chosen:
            return []
        mine = self.manifestations
        if not mine:
            return []
        from combat_engine.db import game

        held = {
            ref: spec or ""
            for ref, spec in game().execute(
                "SELECT ref, spec FROM racial_trait WHERE race = ?",
                (self.ref,),
            )
        }
        want = chosen[0]
        for ref in mine:
            if re.search(rf"\b{re.escape(want)}\b", held.get(ref, "")):
                return [ref]
        return []

    @property
    def raises(self) -> tuple[Ability, ...]:
        """What the player's own +2 may go on, or `()` where the page fixes both."""
        return self.choices or (() if self.fixed else tuple(Ability))

    @property
    def fork(self) -> tuple[str, ...]:
        """The traits and powers of which a player takes one, or `()`."""
        from combat_engine.engine.dsl import REGISTRY

        legs = tuple(m for m in self.one_of if m in REGISTRY)
        return legs if len(legs) > 1 else ()

    def taken(self, build: Build, chosen: str = "") -> list[Ability]:
        """Which abilities actually go up, for a character on this leg.

        The fixed ones always, plus the one of the printed pair that the
        build is built on -- which is the choice a player makes and the
        only part of the line that is not already decided. A race whose
        whole line is "+2 to one ability score of your choice" puts it on
        the primary, for the same reason. `chosen` is a player's own answer. #1950.
        """
        out = list(self.fixed)
        if chosen and Ability(chosen) in self.raises:
            return [*out, Ability(chosen)]
        if self.choices:
            out.append(
                next(
                    (a for a in (build.primary, build.secondary) if a in self.choices),
                    self.choices[0],
                )
            )
        elif not out:
            out.append(build.primary)
        return out


_SPEED_LINE = re.compile(r"^Speed\s*:\s*(.+)$", re.M)
#: A movement mode and its speed, in **either** printed spelling.
#:
#: `Fly 6 squares` is the one the `Speed:` line uses; `a flight speed of 6
#: squares` is the one a racial trait's Benefits line uses, and reading only
#: the first gave **1 of 55** races any movement mode at all. `r67` and
#: `r68` print the second and are variants, so their own line is the only
#: place it appears -- the parent's `Speed:` line says nothing about wings.
#:
#: Read over the **whole spec** rather than the `Speed:` line, which is
#: what the second spelling needs. Measured before loosening it: exactly
#: three races match anywhere in their spec (`r61`, `r67`, `r68`) and all
#: three are the real thing, so the wider read admits no false positive
#: today. The near miss it has to survive is in the same sentence --
#: *"you cannot use this fly speed if you are carrying more than a normal
#: load"* -- and it carries no number, so neither branch matches it.
#:
#: `flight` rather than `fly` in the second branch because that is the noun
#: the page uses there, and the mode is still keyed `fly`. #1508.
_MODE = re.compile(
    r"\b(?:(fly|swim|climb|burrow)\s+(\d+)\s+squares"
    r"|(flight|swim|climb|burrow)(?:ing)?\s+speed\s+of\s+(\d+)\s+squares)",
    re.I,
)

#: The printed ceiling on how high a flier may go -- *"(altitude limit 1)"*.
#:
#: All three races that print a mode print this too, and `r61` has had its
#: fly speed all along with no ceiling, so it is **not** only new races
#: that were stronger than the page. `falling._altitude_limit` is the
#: reader and `0` means no limit. #1508.
_ALTITUDE = re.compile(r"altitude\s+limit\s+(\d+)", re.I)


def _modes_of(spec: str) -> dict[str, int]:
    """Every movement mode this race's block prints, keyed by mode word.

    Both `_MODE` branches land in one dict, with `flight` normalised to
    `fly` -- `Movement.modes` is keyed on the mode word the engine uses
    and not on the noun the page happened to pick.
    """
    out: dict[str, int] = {}
    for one, speed_one, two, speed_two in _MODE.findall(spec):
        word = (one or two).lower()
        if word == "flight":
            word = "fly"
        out[word] = int(speed_one or speed_two)
    return out
_VISION_LINE = re.compile(r"^Vision\s*:\s*(.+)$", re.M)
_SKILL_LINE = re.compile(r"^Skill Bonuses\s*:\s*(.+)$", re.M)
_SKILL = re.compile(r"\+(\d+)\s+([A-Z][a-z]+)")
#: A power's id, in a sentence that calls it a power. The qualifier is what
#: keeps a **trait's** label out: a block heading is a bare id on its own
#: line -- "x_m1031a4 : You gain a +1 racial bonus to attack rolls" -- and
#: collecting those would deal every character a row that does not exist.
_RACIAL_POWER = re.compile(r"\b(p\d+|x_m\d+a\d+)\b")
_MORE_SURGES = re.compile(r"one additional healing surge|healing surges by one", re.I)
_FEWER_SURGES = re.compile(r"one fewer healing surge", re.I)
_INITIATIVE = re.compile(r"\+(\d+)\s+racial bonus to initiative", re.I)
#: "Choose one", in the four spellings the blocks that mean it use. The
#: wording matters: it separates the race that prints two powers and
#: means both from the one that prints thirteen and means one.
_ONE_OF = ("choose one", "your choice of either",
           "select an option", "choose an option")

#: One `<ref> : <text>` entry in a race block, which is how the importer
#: lays a block's traits and racial powers out.
_RACE_ENTRY = re.compile(r"^\s*((?:rt:)?r\d+(?:-[ts]\d+)?|p\d+)\s*:\s*(.*)$")


def _racial_powers(spec: str, carded: list[str]) -> tuple[str, ...]:
    """The race's own racial powers, in the order the block offers them.

    Lifted out of the `RaceLine(...)` literal by #914 so that `one_of` can
    be derived from the same answer rather than from a second copy of this
    expression -- two readings of "which powers does this race print" that
    could drift apart is exactly the shape that made `one_of` wrong.

    The block's own order first, because that is the order the page offers
    them in, then anything the power table has that the prose did not name.
    """
    named = [
        ref
        for ln in spec.splitlines()
        if "power" in ln.lower()
        for ref in _RACIAL_POWER.findall(ln)
        if ref in carded
    ]
    return tuple(dict.fromkeys([*named, *carded]))


def _variant_powers(row: Mapping[str, Any], cards: Mapping[str, list[str]],
                    stock: RaceLine) -> tuple[str, ...]:
    """A variant's own racial powers, else its parent's less any it replaces.

    Two variants replace the parent's power with a trait, so they have none. #1979.
    """
    _kin, swapped = _variant_of(row["ref"])
    return tuple(cards.get(row["ref"], ())) or tuple(
        p for p in stock.powers if p not in swapped)


#: "a +2 bonus to Insight checks and Streetwise checks", on a variant's page.
_SWAP_SKILLS = re.compile(r"You gain a \+(\d+) bonus to ([A-Z][a-z]+) checks"
                          r"(?: and ([A-Z][a-z]+) checks)?")
#: "replaces the normal r3 skill bonuses to Arcana and History".
_LOST_SKILLS = re.compile(r"replaces the normal r\d+ skill bonus(?:es)? to "
                          r"([A-Z][a-z]+)(?: and ([A-Z][a-z]+))?")
#: "a +2 bonus to your Dexterity and Charisma ability scores".
_SWAP_SCORES = re.compile(r"\+2 bonus to your ([A-Z][a-z]+) and ([A-Z][a-z]+) ability scores")


def _swapped_sheet(spec: str, stock: RaceLine) -> dict[str, Any]:
    """The skill bonuses and ability scores a variant prints in place of its parent's. #1979."""
    out: dict[str, Any] = {}
    gained = _SWAP_SKILLS.search(spec)
    lost = _LOST_SKILLS.search(spec)
    if gained and lost:
        gone = {s.lower() for s in lost.groups() if s}
        out["skills"] = (
            *(pair for pair in stock.skills if pair[0] not in gone),
            *((s.lower(), int(gained.group(1))) for s in gained.groups()[1:] if s))
    if scores := _SWAP_SCORES.search(spec):
        out["fixed"] = tuple(Ability(a[:3].lower()) for a in scores.groups())
        out["choices"] = ()
    return out


def _training_from(kin: str, swapped: tuple[str, ...]) -> str:
    """`kin`, unless the trait of its that trains a skill is one of those replaced."""
    from combat_engine.db import game

    gone = any(
        "gain training" in (row["spec"] or "")
        for ref in swapped
        for row in game().execute("SELECT spec FROM racial_trait WHERE ref = ?", (ref,)))
    return "" if gone else kin


def _training_ref(race: str) -> str:
    """The race whose `trains` columns to read for this one. #1979."""
    line = RACES.get(race)
    return line.trains_as if line is not None and line.parent else race


def _fork_members(spec: str, powers: tuple[str, ...]) -> tuple[str, ...]:
    """The refs a race's printed fork offers a character, or `()` for none.

    **This replaced a boolean, and the boolean could not say what the fork
    was between.** `one_of` used to be `any(word in spec)`, which is enough
    while every alternative is a racial *power* -- `granted` then chose from
    `powers`. Three races print a fork whose other leg is a **trait**, so
    the candidate list held one option and 40 seeds gave 40 identical
    characters. #914, and #743's comment had named it first.

    Three rules, in order, and the ordering is what keeps the five working
    races byte-identical:

    1. **No choice phrase in the block, no fork.** This is what finally
       stops `r67` claiming one: it is a *variant*, it inherited the flag
       from its parent through `replace()`, and its own block prints no
       choice at all -- its entries are benefit swaps.
    2. **More than one racial power: the fork is those powers.** The five
       races that already worked, unchanged, which is #914's own prescription
       -- *"the flag becomes a list, and for five races that list is just
       `powers`"*. Load-bearing: `r44` prints three sub-option traits after
       its heading, so rule 3 would offer six options where the card offers
       three, and re-roll a race nobody asked to re-roll.
    3. **Otherwise: the entries printed after the heading, plus the
       powers.** The genuine mixed fork. The union matters because the
       heading's legs are not all declared rows -- `r6`'s second leg is an
       entry reading "you have the <power> power", which carries no row of
       its own, so the *power* is the playable half and has to come in from
       `powers`.

    Returns refs in printed order with duplicates dropped, so a seeded
    `choice` over it is stable.
    """
    low = spec.lower()
    if not any(word in low for word in _ONE_OF):
        return ()
    if len(powers) > 1:
        return powers
    after: list[str] = []
    seen_heading = False
    for line in spec.splitlines():
        found = _RACE_ENTRY.match(line)
        if found is None:
            continue
        ref, text = found.group(1), found.group(2).lower()
        if seen_heading:
            # **An entry that names its own ref is scaffolding, not an
            # option.** `rt:r6-t4`'s whole text is *"You have the rt:r6-t4
            # power"* -- it restates its sibling power rather than offering
            # anything, and the self-reference is an artefact of the name
            # scrub: the trait and the power share a printed name, so the
            # substitution matched the trait's own ref for both.
            #
            # Dropped here rather than filtered later, because `one_of` is
            # what a reader of the fork sees. `chargen.granted` already
            # discards it -- silently, on `m in REGISTRY` -- so a printed
            # three-way choice was *dealt* two-way while `one_of` reported
            # three. `lint._narrowed_forks` existed to report exactly that
            # gap and this closes it at the source.
            #
            # **Derived, not listed.** Exactly one row in the whole
            # `racial_trait` table has this shape today, and a hard-coded
            # ref would not catch the next one. Measured: of all 29 fork
            # options across 7 races, `rt:r6-t4` is the only entry whose
            # text mentions its own ref. #1084.
            if ref.lower() not in text:
                after.append(ref)
        elif any(word in text for word in _ONE_OF):
            # The heading itself is not one of its own options.
            seen_heading = True
    return tuple(dict.fromkeys([*after, *powers]))


def _races_from_the_book() -> dict[str, RaceLine]:
    """The playable races, read off the `race` table.

    Nine of the 55 rows carry no size and no ability scores: they are the
    **sub-race trait packages** -- "this benefit replaces that one" -- and
    not races anybody can be. A row with no size is skipped rather than
    dealt as a race with no numbers at all.
    """
    from combat_engine.db import game

    out: dict[str, RaceLine] = {}
    try:
        rows = list(game().execute("SELECT * FROM race ORDER BY id"))
        cards: dict[str, list[str]] = {}
        for card in game().execute(
            "SELECT ref, class FROM power "
            "WHERE kind = 'Racial' AND level = 0 ORDER BY ref"
        ):
            cards.setdefault(card["class"], []).append(card["ref"])
    except Exception:            # no database yet; a character is raceless
        return out

    for row in rows:
        if not row["size"]:
            continue
        spec = row["spec"] or ""
        named = [Ability(a) for a in json.loads(row["scores"] or "{}")]
        # Three scores is always "+2 A, +2 B **or** +2 C" and two is always
        # both -- checked across all 46 rows, and the JSON keeps the
        # printed order, so the first of three is the one that is not a
        # choice.
        fixed = tuple(named[:1] if len(named) == 3 else named)
        choices = tuple(named[1:] if len(named) == 3 else ())
        line = _SPEED_LINE.search(spec)
        printed = line.group(1) if line else ""
        found = re.match(r"\s*(\d+)", printed)
        vision = _VISION_LINE.search(spec)
        skills = _SKILL_LINE.search(spec)
        out[row["ref"]] = RaceLine(
            ref=row["ref"],
            size=Size(row["size"]),
            speed=int(found.group(1)) if found else 6,
            modes=_modes_of(spec),
            altitude=int(alt.group(1)) if (alt := _ALTITUDE.search(spec)) else 0,
            vision=(vision.group(1).strip() if vision else "").removesuffix(" vision"),
            fixed=fixed,
            choices=choices,
            skills=tuple(
                (name.lower(), int(value))
                for value, name in _SKILL.findall(skills.group(1) if skills else "")
            ),
            surges=sum(
                1 if _MORE_SURGES.search(ln) else -1
                for ln in spec.splitlines()
                if _MORE_SURGES.search(ln) or _FEWER_SURGES.search(ln)
            ),
            # Only the character's own. One sub-race grants the bonus to
            # *allies within 10 squares*, which is a different sentence
            # and belongs to a row rather than to the sheet.
            initiative=max(
                (
                    int(m.group(1))
                    for ln in spec.splitlines()
                    if "allies" not in ln.lower() and (m := _INITIATIVE.search(ln))
                ),
                default=0,
            ),
            powers=_racial_powers(spec, cards.get(row["ref"], [])),
            one_of=_fork_members(
                spec, _racial_powers(spec, cards.get(row["ref"], []))
            ),
        )

    # **The nine variants, inheriting the parent their own traits name.**
    # They carry no sheet numbers, so the loop above skipped them and none
    # could be named or dealt. All 21 of their traits print a "replaces"
    # clause naming a ref, which is what makes the parent derivable here
    # instead of needing a column: every one resolves to exactly one.
    #
    # Second pass rather than inline, because a variant needs its parent
    # already built and `ORDER BY id` is not a promise about that. #896.
    for row in rows:
        if row["size"] or row["ref"] in out:
            continue
        kin, swapped = _variant_of(row["ref"])
        stock = out.get(kin)
        if stock is None:
            continue
        out[row["ref"]] = replace(
            stock, ref=row["ref"], parent=kin, replaces=swapped,
            trains_as=_training_from(kin, swapped),
            **_swapped_sheet(row["spec"] or "", stock),
            # **Its own movement modes on top of the parent's**, which is
            # the only place two of them appear: `r67` and `r68` print *"a
            # flight speed of 6 squares (altitude limit 1)"* on their own
            # trait's Benefits line, and the parent's `Speed:` line says
            # nothing about wings. Inheriting `modes` wholesale therefore
            # dealt both races as ordinary walkers -- which is why **1 of
            # 55** races came out of here with any mode at all.
            #
            # Merged rather than replaced: the trait prints *"this benefit
            # replaces rt:r1-t1"*, which swaps a **trait** and says nothing
            # about speed, so the flight is an addition.
            modes={**stock.modes, **_modes_of(row["spec"] or "")},
            # Its own ceiling when it prints one, else the parent's. Both
            # of these print `altitude limit 1` in the same sentence as the
            # speed, and shipping the speed without the ceiling would make
            # them stronger than the page -- the one direction `#1508` says
            # to avoid.
            altitude=(
                int(alt.group(1))
                if (alt := _ALTITUDE.search(row["spec"] or ""))
                else stock.altitude
            ),
            powers=_variant_powers(row, cards, stock),
            # **Its own fork, and the parent's only where the parent's
            # heading is what offers it.** `replace()` used to carry
            # `one_of` straight down as a flag, which made `r67` claim a
            # choice it does not print.
            #
            # `r68` prints two powers and no choice: *"You gain the p16655
            # **and** p16656 powers."* It was read as a fork until #1979.
            one_of=_fork_members(
                row["spec"] or "", _variant_powers(row, cards, stock)),
        )
    return out


#: Which ref a `replaces` clause points at: a trait, a race, or a power.
_REPLACED = re.compile(
    r"replaces?\s+(?:the\s+)?(?:normal\s+)?[^.]*?\b((?:rt:)?r\d+(?:-t\d+)?|p\d+)\b",
    re.I,
)


def _variant_of(ref: str) -> tuple[str, tuple[str, ...]]:
    """The race this one varies, and every ref its traits say it replaces.

    Read off `racial_trait.spec`, because that is where the compendium puts
    it: *"This benefit replaces rt:r1-t1."* The parent is whichever `rN` the
    clauses name, and all nine variants name exactly one -- checked, which
    is the only reason this is a derivation rather than a guess.

    Returns `("", ())` for anything that names none, so a genuinely thin
    import stays skipped rather than being adopted by the first race it
    happens to mention.
    """
    from combat_engine.db import game

    swapped: list[str] = []
    try:
        rows = game().execute(
            "SELECT spec FROM racial_trait WHERE ref LIKE ? ORDER BY ref",
            (f"rt:{ref}-%",),
        )
    except Exception:            # no database yet
        return "", ()
    for row in rows:
        swapped += _REPLACED.findall(row["spec"] or "")
    kin = {
        m.group(1)
        for named in swapped
        if (m := re.match(r"(?:rt:)?(r\d+)$|(?:rt:)?(r\d+)-t\d+$", named))
        and (m := re.match(r"(?:rt:)?(r\d+)", named))
    }
    # **One parent or none.** Two would mean the derivation is reading
    # something it should not, and adopting the lower-numbered one would be
    # a guess dressed as a rule.
    return (next(iter(kin)) if len(kin) == 1 else ""), tuple(dict.fromkeys(swapped))


#: The 46 races a character can be, by ref.
RACES: dict[str, RaceLine] = _races_from_the_book()

#: Deal a race to a `Character` that names none.
#:
#: **On.** A race is +2 to two ability scores, a size, a speed and a
#: handful of traits, so dealing one moves every number on every sheet and
#: with them every roll in every fight. The six fixtures were re-recorded
#: in the commit that flipped this, on purpose and with nothing else in
#: it, because that divergence is indistinguishable from a real regression
#: and re-recording under it in a mixed commit would hide one.
DEAL_RACES = True

#: The one race whose printed trait grants a second race. #1029.
#:
#: Held as a ref rather than a name, like `HUMAN` above it and for the
#: same reason. `rt:r47-t1` is the trait and its text is quoted on
#: `Character.race2`; no other race in the 46 prints anything of the
#: shape, which is why this is a constant and not a column.
SECOND_RACE_FROM = "r47"

#: Deal every character a deity. `#454`, on Camille's option B.
#:
#: **A flag for the same reason `DEAL_RACES` is one**, and a much smaller
#: one: a deity is not a number on the sheet, so it changes no score and no
#: roll. What it changes is which **feats** a character may take -- 194 of
#: them carry a worship prerequisite -- so the feat pool moves and with it
#: the draw.
#:
#: The eight `replay` fixtures pin `feats` and `powers`, so a pool change
#: cannot reach them; that is checked rather than assumed in the commit
#: that turns this on.
#:
#: **Every class, not only the divine ones.** The book lets anyone worship,
#: and the feats that care already carry `{"source": "divine"}` beside the
#: worship clause -- so gating the deal on the class as well would be the
#: same test twice and would wrongly refuse a non-divine character the few
#: feats that ask for worship alone.
DEAL_DEITY = True

#: Score the build choices instead of drawing them uniformly. `choices.py`
#: holds the terms and the weights.
#:
#: A flag for the same reason `DEAL_RACES` is one: it changes what every dealt
#: character is, so all six `fixtures/` move and are re-recorded in a commit
#: with nothing else in it. That divergence is indistinguishable from a real
#: regression and re-recording under it in a mixed commit would hide one.
#: The six fixtures were re-recorded in the commit that flipped this, with
#: nothing else in it and with `--redraw`, for the reason `DEAL_RACES` gives
#: above: every dealt character changes, so every roll after the first changes
#: with it, and that divergence is indistinguishable from a real regression.
#: **Annotated `bool`, not left to infer `Literal[True]`.** Three instruments
#: write it -- `audit.py` at import time, `expect.py` from a flag, and
#: `drivers.py`'s own board helper -- and without the annotation every one of
#: those assignments is a type error. #721.
SCORED_CHOICES: bool = True

#: Deal the **build leg** instead of always taking the first one listed.
#:
#: `build_of(cls, "")` returns `options[0]`, and every dealer asked for that
#: -- so a dealt character took the first leg of its class, always. Measured
#: before this flag existed, over 26 classes x 8 seeds:
#:
#:     classes with more than one leg              26
#:     of those, where only ONE leg was ever dealt 26
#:     legs never dealt                            73
#:     declared rows gated on a leg                50
#:     of those, unreachable                       42   (84%)
#:
#: Six of the warlock's seven pacts were unreachable; every dealt warlock was
#: infernal. **40 of those 42 rows are written** -- only two still carry a
#: marker -- so this is not new content, it is content that existed and could
#: not be reached. `#1244` holds the measurement and `#235` the modelling.
#:
#: **Uniform, not scored.** No scorer for legs exists -- `SCORED_CHOICES`
#: above is about the choices made *within* a build, and `choices._build_of`
#: is a one-line call to the default. `deal_race`'s own argument applies
#: here unchanged: *"a player picks for flavour at least as often as for the
#: numbers, and a draw that always took the best pair would make every
#: fighter the same two races."*
#:
#: A flag for the reason `DEAL_RACES` is one -- it changes what a dealt
#: character **is** -- but **not** with the same blast radius, and I wrote
#: the opposite here before measuring it. `replay verify` is 8 of 8
#: identical across this change.
#:
#: The reason is worth knowing, because it also says what this flag does
#: *not* reach. Two party paths exist:
#:
#:     story.Party.of              deals the leg        <- this flag
#:     story.field_encounter's     Character(key, level, ...) with no
#:     no-party fallback           `build=`, so the resolver's first leg
#:
#: The fallback is what `fight.build` uses, and `replay` and `winrate`
#: both go through that -- so the fixtures are pinned to the first leg and
#: stay pinned, which is what a fixture is for. `fight.py`'s own CLI uses
#: `Party.of`, so playing a fight does vary the leg.
#:
#: **The cost of that split is that `winrate` measures one leg per class.**
#: Balance is read off `fight.build`, so the 73 legs this flag opened are
#: not in that number. Changing the fallback would move all eight fixtures
#: and belongs in its own commit, with `--redraw`, for the reason
#: `SCORED_CHOICES` gives.
DEAL_BUILDS: bool = True

#: Whether the draw also consults `ratings.py` -- the community guides' colour
#: ratings for 5,240 options. Separate from `SCORED_CHOICES` so the two can be
#: measured apart: `scripts/winrate.py --draw scored` against `--draw rated` is
#: the comparison, and a fixture movement can be attributed to one of them
#: rather than to both at once.
#:
#: **On**, and it was off because turning it on cost win rate. That is no
#: longer true, and both reasons it was true have been fixed:
#:
#: * #234 was the dominant confound -- `loadout` dealt one level's worth of
#:   powers, so a quarter of the party swung a 1d4 whip and no feat term could
#:   be read over it. Characters hold full hands now and the weapon choice is
#:   scored.
#: * #256 was costing this seven points on its own. 1,529 (ref, class) pairs
#:   were contested -- one class, two answers -- and the table kept the better
#:   of the two, which is wrong for both builds. `rating()` declines for those
#:   now, and the rated draw went +3% to +10% against the chassis purely from
#:   withdrawing them.
#:
#: Re-measured at 100 seeds, level 5, which is the power #257's own comment
#: says this needs (about 80 for the effect it was arguing about):
#:
#:     draw      win   rounds  party hit%  moved-away provocations
#:     chassis   81%     7.0      61%            177
#:     scored    89%     6.0      60%            122
#:     rated     93%     6.0      63%            159
#:
#: So three of #257's findings invert: the rated draw is **best** rather than
#: worst, it is a round **shorter** rather than longer, and the scored draw
#: walks away from adjacent enemies **least** rather than most. Only "hit rate
#: does not move" survives, which it does -- 61/60/63.
#:
#: Still separate from `SCORED_CHOICES` so the two can be measured apart, which
#: is how the seven points above were attributed to one of them.
USE_RATINGS = True

#: The rated average on the community six-colour scale. An item a guide put
#: below this is refused outright; see `_pick_item`.
BLACK = 3.0


def deal_race(rng: Random, cls: str = "", build: Build | None = None,
              *, other_than: str = "") -> str:
    """A race, drawn like a hand of powers is.

    **Weighted towards the ones whose scores suit the class, and not decided
    by them.** This used to be uniform over all 46, and its own docstring gave
    the reason to keep some of that: a player picks for flavour at least as
    often as for the numbers, and a draw that always took the best pair would
    make every fighter the same two races. So the score ranks and `sample`
    draws. **Only among those that raise the build's main ability**: a third
    of all heroes had one that did not. #2024.

    `cls` is optional so the old one-argument call still answers; without it
    there is no build to score against and the draw stays uniform.

    `other_than` drops one ref from the pool **before** the draw, for
    `rt:r47-t1`'s printed *"Select a race other than r47"*. See the note
    at the sample below for why it is not a filter applied afterwards.
    """
    # **Variants are selectable and not dealt.** Their traits are written now
    # (#1979), so dropping this filter is one line -- and a commit of its own,
    # since it moves every sheet and all the fixtures with them.
    pool = sorted(r for r, line in RACES.items()
                  if not line.parent and r != other_than)
    if not pool:
        return ""
    if not SCORED_CHOICES or not cls:
        return rng.choice(pool)
    from .choices import race_options, sample

    # **`other_than` is excluded before the draw, never after it.** #1029.
    # `rt:r47-t1` prints *"Select a race other than r47"*, and a result
    # discarded afterwards would spend a different number of values from
    # the stream depending on what came out -- so the same seed would
    # deal a different character depending on a race it did not take.
    # The same hazard `_trained_skills` records about drawing for a pinned
    # set and throwing the answer away.
    offered = [o for o in race_options(cls, build=build)
               if getattr(o, "ref", "") != other_than]
    if not other_than:
        # A second race gives traits and no scores, so it is not asked this.
        leg = build or build_of(cls)
        offered = [o for o in offered if leg.primary in RACES[o.ref].taken(leg)]
    drawn = sample(offered, rng)
    return drawn.ref if drawn is not None else rng.choice(pool)


@cache
def declared_chassis(cls: str) -> tuple[str, ...]:
    """Every chassis of this class a character can actually be dealt.

    **A row `ladder_row` would deal at level 1** is the test, and it is
    the same function `loadout` selects with -- so the two cannot drift
    into disagreeing about what a chassis *is*. It still excludes the
    chassis nobody has written, which is the hazard `chassis_of` records
    at length: choosing `knight` gave a fighter no class features at all,
    because it has no declared row.

    **It used to be `p.level == 0`, and `cf:wizard-mage` was the chassis
    that cost.** The mage has 24 written, unmarked rows and not one at
    level 0 -- its school choice is printed at level 1, with later
    benefits at 4, 5, 8 and 10 -- so it was offered to nobody and a
    level-10 mage came out with **0** class features.

    **Widening the test to "any declared row" was my first answer and was
    wrong**, and the reason is why `ladder_row`'s third clause exists: an
    ungated sub-option row dealt by level alone gives a level-1 mage all
    **six** Apprentice schools at once, which is `#851`'s "one character
    being two sub-classes" one level down and worse than dealing none. The
    six carry `on_leg` headers now, one per school, so the leg picks one --
    the same arrangement the sorcerer's elemental specialties use. The
    mage's *later* groups are dependent choices (*"a school different from
    the one you chose"*) that no leg can express; they stay ungated and
    undealt, and `#1247` holds that half.

    A chassis whose ladder starts **above** level 1 would need a level
    argument here. None does -- measured over every declared `cf:` row --
    so this asks at level 1 and says so rather than taking one.

    **And `ORIGINAL` is among them when the class has one**, which is
    `#1191`'s ruling. The test for that is *not* "has a blank level-0 row",
    the rogue was why: it had two hand-coined rows no table lists, and an
    `original` built on them would have been a character with **two** class
    features where the scoundrel gets nine. `made_up` drops such rows now.

    The test is **`superseded_for`'s printed coverage**: a blank ladder is a
    chassis exactly when some named chassis of the class covers the `ord`s
    it occupies, because that coverage is the page saying the two are
    alternatives. Measured:

        sorcerer   3 blank rows, elementalist covers all 3   -> ORIGINAL
        warlock   12 blank rows, no named chassis declared   -> ORIGINAL

    The warlock is the third case and the one `#1191` was filed for: with no
    named chassis declared, the blank ladder is the only ladder, so naming
    it costs nothing today and the name is already there when `#642`'s
    Essentials wave lands. Without it, declaring Hexblade makes
    `superseded_for` drop all **12** of the plain warlock's rows and the
    plain warlock stops existing -- silently, which is what Camille asked
    not to happen on `#730`:

        > *"But the other warlocks getting weaker? This shouldn't affect
        > non hexblade warlocks"*

    So: 6 classes have a written chassis and **three** have a dealable
    choice -- cleric (templar, warpriest), sorcerer (elementalist,
    original) and wizard (arcanist, mage, sha-ir).
    """
    import combat_engine.content
    from combat_engine.engine.dsl import REGISTRY

    belongs = _chassis_map()
    mine = [(ref, belongs.get(ref, ""))
            for ref, power in REGISTRY.items()
            if ref.startswith("cf:") and power.cls == class_word(cls)
            and not made_up(ref) and ladder_row(power, 1)]
    named = tuple(sorted({c for _, c in mine if c}))
    blank = [ref for ref, c in mine if not c]
    if blank and (not named
                  or any(set(blank) & superseded_for(cls, c) for c in named)):
        return tuple(sorted((*named, ORIGINAL)))
    return named


def deal_chassis(rng: Random, cls: str = "") -> str:
    """Which written chassis this character is, drawn rather than defaulted.

    `chassis_of(cls, "")` answers `_declared_chassis()[cls]` -- the first
    in sorted order -- so every dealt cleric was a templar and every dealt
    wizard an arcanist. Measured: **36 declared rows** sat on a chassis
    that was never dealt, 9 on `warpriest`, 24 on `mage` and 3 on
    `sha-ir`.

    Uniform over `declared_chassis`, for `deal_build`'s reason: a chassis
    is a way of being the class rather than a better or worse one, and
    nothing scores one. A class with one written chassis, or none, answers
    what the resolver would -- so this is safe for any class and only moves
    the two that had a choice nobody was making.

    **`chassis_of` is left alone**, exactly as `build_of` was: it is the
    resolver `audit.board` and `loadout` need to answer the same way every
    time for a given ref. See `DEAL_BUILDS`.
    """
    options = declared_chassis(cls)
    if not options:
        return chassis_of(cls)
    # **One option answers that option, not the resolver.** `chassis_of`
    # resolves a blank to the first *named* chassis, so for a class whose
    # only option is `ORIGINAL` -- the warlock, and 12 others -- it would
    # hand back `""` and `Sheet.chassis` would record nothing. That is the
    # ambiguity `#1191`'s ruling removes, so the dealer must not reintroduce
    # it. For a class with one named chassis the two agree, which is 23 of
    # the 25.
    if len(options) == 1:
        return options[0]
    return rng.choice(list(options))


#: How much likelier a leg is when the race's ability bonuses line up with
#: it. Camille's ruling on `#1244`, 2026-11-11, verbatim:
#:
#:   > *"For class/race combos, prefer legs which align with the selected
#:   > race's ability score bonuses. 3x chance if both ability scores
#:   > match. 2x chance if the primary only. 1.5x if secondary only. 1x if
#:   > neither."*
#:
#: `1x if neither` is as load-bearing as the `3x`: every leg keeps a
#: non-zero weight, so this cannot make one unreachable and `#1244`'s
#: reachability result survives it.
LEG_WEIGHTS = {(True, True): 3.0, (True, False): 2.0,
               (False, True): 1.5, (False, False): 1.0}


def deal_build(rng: Random, cls: str = "", chassis: str = "",
               race: str = "") -> Build:
    """One leg of a class's fork, drawn rather than defaulted.

    `build_of(cls, "")` answers `options[0]`, which is the right answer for
    a **resolver** -- `audit.board` and `_build_for` both want a fixed leg
    for a fixed ref -- and the wrong one for a **dealer**. Every dealer
    asked the resolver, so every dealt character took the first leg and 73
    legs were never dealt at all. See `DEAL_BUILDS`.

    Uniform over the class's own list, for `deal_race`'s stated reason: a
    leg is a way of playing the class rather than a better or worse set of
    numbers, and nothing scores one. A class with one leg, or none, answers
    exactly what the resolver would -- so this is safe to call for any
    class and only changes the ones that had a choice nobody was making.

    Its own `Random`, keyed like every other deal in `Party.of`
    (`f"{seed}:{key}:build"`), so drawing a leg moves neither the hand nor
    the feats nor the fight's dice.

    **`chassis` narrows the pool, and without it the two draws contradict
    each other.** `BUILDS` is keyed by **class**, so a class whose chassis
    print different forks had one pool for both and the leg draw could not
    see which chassis the chassis draw had just made. Camille, 2026-11-11,
    on the sorcerer:

      > *"Elementalist Sorcerer Chassis: this should be separate from teh
      > base sorcerer. Air, water, earth, fire"*

    Measured after `#1191` made the original sorcerer dealable: of 8 legs,
    4 are the elementalist's specialties and 4 are the base sorcerer's
    printed sources, and either chassis could draw any of them. A base
    sorcerer on `fire` got **no** source and an elementalist on `cosmic`
    got **no** specialty -- a character missing the one feature its fork
    exists to choose.

    See `legs_for` for how a leg is attributed and what falls open.

    **`race` weights the draw rather than filtering it**, which is
    Camille's ruling -- see `LEG_WEIGHTS` for the quote and the numbers.

    **What counts as a match is the race's *possible* bonuses, not the one
    it ended up with**, and that is her call too. Asked whether "the
    race's ability score bonuses" meant the bonus a race grants outright
    or that plus the one it lets you choose, 2026-11-11:

      > *"the free plus one of the two. I guess this requires choose race,
      > then choose class, then choose race bonuses."*

    It matters: measured over the 46 dealable races, only **8** grant two
    bonuses outright while **37** grant one plus a choice of two. On the
    narrow reading **53 of 106 legs** could never reach the 3x tier from
    any race; on hers, all 106 can.

    Reading what the race *can* give also removes the circularity her
    ordering sentence is about: the weight never consults the bonus
    actually chosen, so nothing has to be decided twice.
    `RaceLine.taken(build)` then puts the choosable bonus on whichever of
    the leg's two abilities is among the options -- her third step, which
    was already implemented.

    **A pool of exactly one leg answers that leg, and this used to answer
    the wrong one.** The short-circuit was `len(options) <= 1 ->
    build_of(cls, "")`, which is `options[0]` of the **whole class pool**
    and not of the narrowed one -- so a chassis whose pool narrows to a
    single leg was dealt the base class's first leg instead. Silent until
    `#642`'s berserker, the first chassis with one leg of its own: a dealt
    berserker took `rageblood`, every one of its eight rows refused itself
    on `on_leg("berserker")`, and the character came out with **one**
    class feature. The sorcerer could not show it -- both its pools hold
    four.

    The no-leg case still defers to the resolver, which is what it is
    for: `build_of` invents a `Build` for a class `BUILDS` has no entry
    for, and there is nothing here to choose.
    """
    options = legs_for(cls, chassis)
    if len(options) == 1:
        return options[0]
    if not options:
        return build_of(cls, "", chassis)
    if not race:
        return rng.choice(list(options))
    line = RACES.get(race)
    if line is None:
        return rng.choice(list(options))
    have = set(line.fixed) | set(line.choices)
    weights = [LEG_WEIGHTS[(b.primary in have, b.secondary in have)]
               for b in options]
    return rng.choices(list(options), weights=weights, k=1)[0]


def legs_for(cls: str, chassis: str = "") -> tuple[Build, ...]:
    """The legs a character on this chassis can be dealt, armed as it is."""
    return tuple(kind_build(cls, chassis, b) for b in _legs_for(cls, chassis))


@cache
def _legs_for(cls: str, chassis: str = "") -> tuple[Build, ...]:
    """The legs a character on this chassis can be dealt.

    A leg belongs to a chassis when a declared row **of that chassis**
    names it in its header, which `leg_named_by` reads off `on_leg`. Where
    no row attributes a leg it stays in every pool -- **fail open**, for
    the same reason `impact.selection` does: a leg wrongly excluded is a
    character that cannot be built, where a leg wrongly included is the
    behaviour this function was added to improve on.

    Measured over all 26 classes: **100 legs, 42 attributed by a header,
    58 open.** Only **one** class narrows, and it narrows to exactly the
    two lists Camille gave:

        sorcerer  elementalist   air, earth, fire, water
        sorcerer  original       cosmic, dragon, storm, wild

    Every other class returns its whole pool, because `declared_chassis`
    gives it one option or none and the question does not arise. No pool
    is empty for any class on any of its chassis -- asserted, because an
    empty pool is a character that cannot be built and is the one way
    this can do real harm.

    **Two legs fall open where they should not, and the reason is worth
    naming because it bounds what this can ever see.** `wild` and `dragon`
    are the base sorcerer's other two sources and they are dispatched in a
    **body** -- `powers/sorcerer/souls.py` holds one row, `cf:sorcerer-f0`,
    that implements both and branches on `c.build("dragon")` /
    `c.build("wild")` inside itself. One row cannot carry two `on_leg`
    headers, so there is nothing for this to read. `LEG_CHASSIS` names
    them.

    **This used to claim `drivers.deal_legs` asserts that table covers
    exactly the legs inference misses, and it does not** -- that rule
    asserts the pools are disjoint, non-empty, and that no chassis is
    dealt a leg outside its own, which is a different and weaker thing.
    The table *cannot* cover every missed leg, and the druid is why: a leg
    shared by two chassis has no entry here, because this maps a leg to
    **one** chassis and the only way to say "both" is to leave it out and
    let the fail-open rule above carry it. `drivers.protector_circle`
    pins the druid's four, and `drivers.berserker_fury` the barbarian's
    five, by naming the pools outright.
    """
    pool = BUILDS.get(class_word(cls)) or ()
    if not pool or len(declared_chassis(cls)) <= 1:
        return tuple(pool)
    # **An explicit pool wins over inference**, for the case inference
    # cannot reach: two chassis with overlapping but different lists. See
    # `CHASSIS_LEGS`, which has the warlock's three and why no
    # leg-to-one-chassis mapping gives them. Fails open per chassis, so a
    # class with an entry for one chassis and not another still infers the
    # rest.
    written = CHASSIS_LEGS.get(class_word(cls), {}).get(
        chassis or chassis_of(cls))
    if written:
        named = tuple(b for b in pool if b.name in written)
        # Still `or tuple(pool)`, which is `legs_for`'s own last rule: an
        # empty pool is a character nobody can be dealt, and that is the
        # one way a narrowing selector does real harm. A written pool
        # naming only legs `BUILDS` does not hold would otherwise empty
        # it silently.
        return named or tuple(pool)
    import combat_engine.content
    from combat_engine.engine.dsl import REGISTRY

    belongs = _chassis_map()
    owner = dict(LEG_CHASSIS.get(class_word(cls), {}))
    for ref, power in REGISTRY.items():
        if not ref.startswith("cf:") or power.cls != class_word(cls):
            continue
        leg = leg_named_by(power)
        if not leg:
            continue
        mine_chassis = belongs.get(ref, "")
        # **A chassis-less row falls back to `ORIGINAL` only where
        # `ORIGINAL` is on offer.** Handing the leg to a chassis the class is
        # not offered would leave it belonging to nobody. Skipping leaves it
        # **open**, as the druid's two shared circles are: a leg no declared
        # chassis claims is a leg every chassis may draw.
        if not mine_chassis and ORIGINAL not in declared_chassis(cls):
            continue
        owner.setdefault(leg, mine_chassis or ORIGINAL)
    want = chassis or chassis_of(cls)
    mine = tuple(b for b in pool if owner.get(b.name, want) == want)
    # **A chassis every leg is attributed away from keeps the whole pool**,
    # which is the fail-open discipline above taken to its last case. The
    # sha'ir is it: once `control` and `war` went to the arcanist and the
    # six schools to the mage, nothing was left and `legs_for` returned
    # **nothing** -- a character nobody can be dealt, which is the one way
    # a narrowing selector does real harm and is what `drivers.deal_legs`
    # asserts against. A chassis with no fork of its own has no leg to be
    # wrong about: the leg still steers which powers are drawn, so any of
    # them is as good as another.
    return mine or tuple(pool)


#: Legs whose chassis `legs_for` cannot infer, because the row that
#: implements them gates in its **body** rather than in an `on_leg` header.
#: One row serving two legs cannot carry two headers, so this is a real
#: blind spot rather than a missing gate.
#:
#: Keyed `class -> leg -> chassis`, and `ORIGINAL` is spelled out rather
#: than left blank for `#1191`'s reason.
LEG_CHASSIS: dict[str, dict[str, str]] = {
    # `cf:sorcerer-f0` is one row implementing two of the four printed
    # sources, branching on `c.build("dragon")` / `c.build("wild")` in
    # `powers/sorcerer/souls.py`. The other two sources -- `cosmic` and
    # `storm` -- are rows of their own and carry `on_leg` headers, so
    # inference finds those without help.
    "sorcerer": {"dragon": ORIGINAL, "wild": ORIGINAL},
    # `cf:wizard-arcanist-f0` is one row implementing both of the
    # arcanist's printed build options, branching on `c.build("war")` and
    # `c.build("control")` in `content/features/controllers.py`. The
    # mage's six schools are rows of their own with `on_leg` headers, so
    # inference finds those without help -- and without this entry a mage
    # could be dealt the arcanist's legs and get no school.
    "wizard": {"control": "arcanist", "war": "arcanist"},
    # The berserker's own leg carries `on_leg` headers, so inference finds
    # it. These four are the base class's and are dispatched in the
    # **bodies** of `cf:barbarian-f1` and the rows beside it -- `c.build(
    # "rageblood")` and friends -- so there is no header to read and
    # without this entry a berserker could be dealt `thaneborn` and get
    # neither fork's feature.
    "barbarian": {"rageblood": ORIGINAL, "thaneborn": ORIGINAL,
                  "thunderborn": ORIGINAL, "whirling": ORIGINAL},
    # The druid's four aspects are all dispatched in one body,
    # `cf:druid-f1`, so inference sees none of them. Only the two the
    # protector does **not** have are named: its two circles are the other
    # two aspects, and a leg left out of this table falls open to every
    # chassis, which is the one way "belongs to both" can be said here.
    "druid": {"f1s2": ORIGINAL, "f1s3": ORIGINAL},
    # The weaponmaster's fork is all six, and four of them carry `on_leg`
    # headers on `cf:fighter-weaponmaster-f3sN` so inference finds those.
    # These two do not, and without them the **slayer** -- whose own fork
    # is `BUILD_OPTIONS` and not a leg -- came out with a pool of exactly
    # these two: the four attributed away and two fallen open, which is
    # the worst of both answers. Named, the slayer's pool empties and
    # `legs_for` hands back the whole pool, which is the sha'ir case and
    # the right one: a chassis with no fork of its own has no leg to be
    # wrong about.
    "fighter": {"great-weapon": "weaponmaster", "guardian": "weaponmaster"},
}


#: A chassis's **whole** leg pool, written out, for the case
#: `LEG_CHASSIS` cannot say.
#:
#: That table maps a leg to **one** chassis, so the only way it can say
#: "both" is to leave a leg out and let `legs_for`'s fail-open rule carry
#: it -- which is right for the druid's two shared circles and wrong the
#: moment two chassis have *overlapping but different* pools. The warlock
#: is that case and nothing could express it:
#:
#:     original   infernal, fey, dark, elemental, sorcerer-king, star,
#:                vestige                                      -- 7
#:     hexblade   elemental, fey, gloom, infernal, star         -- 5
#:     binder     fey, gloom, star                             -- 3
#:
#: `fey` and `star` are in all three and `gloom` in two, so no leg-to-one-
#: chassis mapping gives those three pools, and inference gave all three
#: chassis the same seven. Read off each chassis's own class page, which
#: prints one headed section per pact it offers, under each of its pact
#: features, so the pool is the set of pacts those headings name and not
#: a judgement.
#:
#: **This is load-bearing rather than tidying, and `OPTION_PACT` is why.**
#: Once a pact-keyed build option is dealt *by the pact*, a chassis dealt
#: a leg its page prints no section for gets **no option at all** --
#: where the old uniform draw at least gave it the wrong one. A binder on
#: `infernal` would come out with no pact boon, no pact lore and no pact
#: encounter power: a character missing the one feature its fork exists
#: to choose, which is the fault `deal_build`'s docstring records for the
#: sorcerer.
#:
#: Fails open exactly as `legs_for` does: a class or a chassis with no
#: entry here is unchanged.
CHASSIS_LEGS: dict[str, dict[str, tuple[str, ...]]] = {
    "warlock": {
        ORIGINAL: ("infernal", "fey", "dark", "elemental",
                   "sorcerer-king", "star", "vestige"),
        "hexblade": ("elemental", "fey", "gloom", "infernal", "star"),
        "binder": ("fey", "gloom", "star"),
    },
    # Its page hands over `p12677`, which asks for a shield. #1943.
    "fighter": {
        "knight": ("guardian", "arena", "battlerager"),
    },
}


@dataclass
class Character:
    cls: str
    level: int = 1
    powers: list[str] = field(default_factory=list)
    team: Team = Team.PC
    #: Which leg of the fork. Empty takes the first the class lists.
    build: str = ""
    #: The feats taken, by ref. Empty means "deal me some", the same as
    #: `powers`. A feat is an ordinary row, so it lands in `Powers.known`
    #: with everything else and arms itself at the top of the fight.
    feats: list[str] = field(default_factory=list)
    #: The race, by ref -- `r3`. Empty means raceless, which is what every
    #: character was before `RACES` existed and is still the default.
    #:
    #: Naming one is now the whole of it: `spawn` reads its size, speed,
    #: movement modes, ability scores, skill bonuses and healing surges off
    #: `RaceLine`, puts its trait rows and its racial power in
    #: `Powers.known`, and carries `race:<ref>` on `Build.choices` the way
    #: it carries the warlock's element. `meets` answers a race
    #: prerequisite off this field, which is 690 of the heroic feats.
    #:
    #: **A character that names none is dealt one**, because `DEAL_RACES`
    #: is on -- see `spawn`, which `replace`s this field before anything
    #: below reads it. This comment said the opposite ("why one is not
    #: dealt to a character that names none"), which is what the flag meant
    #: while it was off, and it cost a real confusion: a `drivers.py` rule
    #: used `race=""` as its raceless control and the control had a race.
    #: #688.
    race: str = ""
    #: Which ability a player put the race's own +2 on, or `""` for the
    #: dealer's pick. #1950.
    race_up: str = ""
    #: The abilities a player raised at levels 4 and 8, two for each, or `()`
    #: for the dealer's. #1951.
    rises: tuple[str, ...] = ()
    #: **The theme this character took, as its `x7_` ref, or `""` for
    #: none.** `#1282`: 509 declared rows carry a theme ref in `cls=` and
    #: not one could reach a board, because nothing held the choice.
    #:
    #: **Honoured when set and never dealt**, which is the whole scope of
    #: this field. Whether the dealer should pick one for every character
    #: is a balance decision -- a theme is optional in print -- and it is
    #: Camille's, so the default leaves every existing draw exactly as it
    #: was: no `casters.json` key moves, no replay fixture diverges.
    #:
    #: The pool needs no table. 114 distinct theme refs are derivable from
    #: `dsl.REGISTRY`, and each theme's rows carry their own printed
    #: levels -- `x7_918` runs 0, 2, 3, 5, 6, 10 -- so "what this theme
    #: gives at this level" is a filter and not a transcription. That is
    #: why this costs a field and a filter rather than an importer.
    theme: str = ""
    #: **A second race, counted for prerequisites only.** #1029.
    #:
    #: One printed trait asks for this and no other does. `rt:r47-t1`:
    #:
    #:     "Select a race other than r47. You are also considered a member
    #:      of that race for the purpose of meeting prerequisites, such as
    #:      feat or paragon path prerequisites."
    #:
    #: Camille, asked directly: *"This is a special case for revenants.
    #: Read the revenant race. I think it should make sense then."* It
    #: does -- the printed clause is **scoped to prerequisites** and to
    #: nothing else, so this is one scalar read by `meets` and not a
    #: second `RaceLine`.
    #:
    #: **Deliberately NOT read by `spawn`.** A second race does not bring
    #: its size, its speed, its scores, its skill bonuses, its surges, its
    #: trait rows or its racial power -- the trait grants none of those,
    #: and `f3568` exists precisely because the **power** needs a separate
    #: feat to come across. Widening this to the rest of `RaceLine` would
    #: hand every revenant a second race's whole chassis, which is the
    #: drawable-and-inert fault pointed the other way: a field doing more
    #: than its card says.
    #:
    #: Empty for every character but a revenant, and empty is what every
    #: reader already answers for.
    race2: str = ""
    #: **Which** racial power of `race2` was taken, or `""`.
    #:
    #: `race2` alone is not enough for the card that asked for it.
    #: `f3568` prints *"you gain the racial power of the race you chose
    #: ... (if that race has more than one racial power, choose one of
    #: the powers, and you gain only that one)"*, and the parenthetical
    #: is a second decision: 6 of the 46 drawable races print more than
    #: one. So the feat's marker moved to this field rather than the row
    #: landing, and `#1029`'s note said plainly that *"nothing records
    #: which power was taken"*.
    #:
    #: Drawn beside `race2` and from the same stream, because it is the
    #: second half of one decision and a stream of its own would make the
    #: pick move whenever anything else was added. `""` for every
    #: character but a revenant, and `""` for a revenant whose second
    #: race prints no racial power -- which `r41` does, so that is a real
    #: outcome and not a hole.
    race2_power: str = ""
    #: The class this character multiclassed **into**, or `""`. `#1161`.
    #:
    #: **One fact, not a model of multiclassing.** Four rows are blocked
    #: below the symbols they name and every one needs only this: three
    #: swap a power for one "from the class you multiclassed into", and
    #: `f1120` rolls Charisma for "any attack power gained through a
    #: multiclass feat". No feature ladder, no power progression, no
    #: paragon multiclassing is implied or wanted here -- the same stated
    #: narrow reach `race2` carries above, which is the precedent
    #: (`#1029`: "a second race, for prerequisites and nothing else").
    #:
    #: **Derived from the dealt feats rather than drawn.** A character
    #: multiclasses by taking the feat, so the fact follows from the hand:
    #: `feat.category` reads `Multiclass <Class>` for the 105 feats that
    #: grant one, and `multiclass_from` is the reader. Nothing is dealt
    #: for a character whose feats include none, which is almost all of
    #: them -- so this does not become a second class everybody has.
    multiclass: str = ""
    #: The magic items this character arrives wearing, as `Magic` records.
    #: None means "deal me a kit", and empty that they wear nothing: a story's
    #: hero who took it all off was dealt a new one by the next fight. #2611.
    #:
    #: **A record and not a request, which is why it holds `Magic` and not
    #: refs.** `treasure` settles four things per item -- the slot, the
    #: enhancement, the critical dice and *which power rows the item grants*
    #: -- and `magic_for(ref, plus=...)` re-derives only the first three.
    #: Measured over 4 classes x 3 levels: a refs-only pin brings every item
    #: back with `powers=()` and an implement back as a `weapon`, so the
    #: character keeps the enhancement bonus and silently loses every item
    #: power. That is the version of this fix that looks right and removes
    #: the thing it was built for. #1101.
    gear: tuple[Magic, ...] | None = None
    #: One-use items on this character's person, by ref -- the entry, not
    #: the block. Empty deals two, which is Camille's ruling on `#1233`.
    #:
    #: **Refs and not `Magic`, which is the opposite of `gear` above and
    #: for the reason that docstring gives.** `treasure` settles four
    #: things per worn item and `magic_for` re-derives only three, so a
    #: refs-only pin silently loses an item's powers. A consumable has
    #: none of those four: no slot, no enhancement, no critical dice, and
    #: its power rows come from `item_block` by ref. There is nothing a
    #: `Magic` record would carry that the ref does not, so a ref is the
    #: whole of it.
    #:
    #: **A pin and not only a request**, which is what `#1101` is about
    #: one field over. Dealt per fight off `world.rng.seed` a party walks
    #: into every encounter with different potions -- and worse than for
    #: worn items, because a drunk one would come back. `story.Party.of`
    #: deals them once onto `Sheet.carried` and `harvest` writes back what
    #: survived, so a spent potion stays spent for the rest of the day.
    #:
    #: **`None` is "nobody keeps track", and `()` is "nothing left".** They were
    #: one value, so whoever drank their last potion was dealt two more by the
    #: next fight, every time. #2242.
    carried: tuple[str, ...] | None = None
    #: The weapons this character chose to start with, by ref, in place of the
    #: leg's own. Empty is the leg's. An implement is never named here, and
    #: `EMPTY_HAND` among them is a hand kept free of a shield, and
    #: `LIGHT_SHIELD` a light one where a heavy one was open. #1950.
    arms: tuple[str, ...] = ()
    #: What this character is trained in. Empty deals it, which is what
    #: every character got before this and still gets. #793.
    #:
    #: **The whole trained set, not the pool picks**, which is the same
    #: shape `gear` above takes and for the same reason: a pin has to
    #: reproduce what the deal produced, and a class's granted skills, a
    #: feat's training and a racial trait's all arrive through the same
    #: `_trained_skills` call. Pinning only the choices would need the
    #: stream re-walked to recover the rest, and recovering it means
    #: re-dealing it.
    #:
    #: The *question* layer composes this -- ask for `skill_choices` picks,
    #: add what the class and race grant, pin the union. That is the step-4
    #: order the book prints and the reason `#793` calls skills the piece
    #: that unblocks the others.
    #:
    #: **And it is a bug fix, not only a field.** `_trained_skills` is
    #: called from `spawn`, keyed on `world.rng.seed` -- the **fight's**
    #: seed -- so a campaign character re-rolled its training every
    #: encounter. Measured on four fully-pinned characters across four
    #: fight seeds: **4 of 4 differed**, with only the granted skills
    #: stable. Exactly `#1101`'s kit bug one field over, and `Party.of`
    #: now pins this the way it pins the kit.
    skills: tuple[str, ...] = ()
    #: Which deity this character worships, as the deity's **ref**. `#454`.
    #:
    #: Camille's ruling was option B -- the mechanical half lands and the
    #: flavour stays for campaign data:
    #:
    #:   > *"B is fine. I looked at the deities though and I think the most
    #:   > mechanical portion is their domains."*
    #:
    #: A **ref and not a name**, which is what makes her next sentence
    #: cheap: *"eventually [I] want some kind of mapping from domain to
    #: [feat] prereq instead of them having deity specific."* A ref reaches
    #: `deity.domains`, so the domain test is a lookup -- and it is needed
    #: **now**, because 34 of the 90 printed prerequisites already name a
    #: domain instead of a god.
    #:
    #: Empty means "worships nobody", which is the honest default: 54 of
    #: the clauses name a specific god and a character with none meets none
    #: of them.
    worships: str = ''
    #: The background this character was dealt, as a ref. `#1078`.
    #:
    #: A ref because the printed name is campaign flavour and the
    #: mechanical half is the **associated skills**, which `background`
    #: already carries as a JSON column -- so a ref reaches the benefit by
    #: lookup, exactly as `worships` reaches `deity.domains`.
    #:
    #: Empty means none was dealt, which is what every pinned character
    #: and every monster has.
    background: str = ''
    #: **The ability array this character chose**, keyed on
    #: `Ability.value`, or empty for one the dealer should arrange.
    #: `#793`'s item (3).
    #:
    #: The **base** assignment, before the race's +2s -- which is the one
    #: thing here that is easy to get backwards. All three readers of
    #: `scores_for` add the racial bonus on top of what it returns, so a
    #: field holding the *final* numbers would have the race counted
    #: twice. This is what a person assigns; the race still applies.
    #:
    #: `dict[str, int]` and not `dict[Ability, int]`, because `Sheet`
    #: round-trips through `asdict` and JSON, and every other field there
    #: is a plain type -- `skills` a list of str, `choices` a list of str.
    #: The enum is rebuilt at the three read sites.
    scores: dict[str, int] = field(default_factory=dict)
    #: Which **feature chassis** this character has, as the ref spells it --
    #: `arcanist`, `templar`, `warpriest`. Empty takes the class's first,
    #: which is `chassis_of`'s business and is the only chassis for 23 of
    #: the 25 classes.
    #:
    #: **A different question from `build` above, and conflating them cost a
    #: wrong issue.** A build is the ability-score leg a class's own page
    #: prints -- `two-blade`, `archer` -- and it decides which powers get
    #: drawn. A chassis is a whole second feature ladder for the same class,
    #: which is what the Essentials line added. `class_feature.build` is
    #: where the database keeps it, and the two namespaces share words
    #: without sharing meaning: a ranger can take the `hunter` *build* and
    #: the `hunter` *chassis* is a different thing it has never had.
    #:
    #: Needed because `loadout` deals every level-0 row of a class to every
    #: character of it, so a class with two declared chassis deals both at
    #: once -- one character being two sub-classes. #851, and #319 is the
    #: same fault at six rows. `legs.chassis_clash` is the gate.
    chassis: str = ""
    #: The `option:`/`swapped:`/`points:` records a previous deal settled,
    #: pinned so a **re-tune survives being reloaded**. `#1707`.
    #:
    #: Empty means "deal them", which is every character built from
    #: scratch and every save written before `save.VERSION` 2 -- so the
    #: default is the old behaviour exactly, and `spawn` re-derives as it
    #: always did.
    #:
    #: **Why a pin is the only thing that can express a retrain.**
    #: `power_swap` removes the original from the hand and records
    #: `option:<feat>:<drawn>`; the feat's body hands the card over with
    #: `c.grant_row` at board time. So the hand alone cannot say which way
    #: a trade currently sits, and re-deriving from it undoes the choice:
    #: `power_swap` sees the original back in hand and trades it away
    #: again. Measured on the seed-4 rogue -- a flip to `holding_drawn
    #: =False` read back as `True`, and a second swap vanished from the
    #: list entirely, 2 swaps becoming 1.
    #:
    #: The same argument `skills` above makes, and `#1156`'s `background`
    #: before it: a choice a human made that a re-derivation would
    #: otherwise overwrite.
    choices_pinned: tuple[str, ...] = ()
    #: The `option:` records drawn **before** the feats, which narrow what
    #: this character is proficient with. `#1330`, and Camille's ruling:
    #:
    #: > *"Feats should be selected after build options. Importantly, on
    #: > level up, more feats are selected and should respect the character
    #: > so far. Reorder."*
    #:
    #: **A separate field from `choices_pinned` beside it, deliberately.**
    #: That one holds a human's re-tune and is persisted; this one is a
    #: drawn narrowing recomputed every spawn. Folding them would overload
    #: one word with two meanings, which is the `#1358` mistake this tree
    #: keeps recording.
    #:
    #: Empty means "not narrowed", which is every caller that does not know
    #: its options yet -- the advisor, and a hand-built character. That
    #: keeps the old answer exactly.
    line_options: tuple[str, ...] = ()
    #: The languages picked, as `story.Sheet.languages` has them. No fight reads it.
    languages: tuple[str, ...] = ()

    @property
    def chosen(self) -> Build:
        return armed_build(build_of(self.cls, self.build, self.chassis), self.arms)

    @property
    def choices(self) -> set[str]:
        """What a power's `c.build(...)` rider asks about.

        The element goes in beside the name rather than in a component of
        its own: it is part of the same single choice, and `c.element()`
        reads it back out.
        """
        leg = self.chosen
        out = {leg.name} - {""}
        # Two legs that are one printed option answer to each other's name, so no row
        # has to ask for both. #2485.
        for arm, legs in OPTION_PACT.items():
            if (not isinstance(legs, str) and leg.name in legs
                    and arm.startswith(f"cf:{self.cls}")):
                out.update(legs)
        # **The ability the class attacks with**, for a row whose printed
        # line is "Primary ability vs. AC" rather than a named one. A theme
        # does not know which class took it, so `dsl.Pick.PRIMARY` reads
        # this back out -- the same arrangement as the element, and for the
        # same reason: the choice belongs to the build, and a header cannot
        # know the holder.
        out.add(f"primary:{leg.primary.value}")
        if leg.element is not None:
            out.add(f"element:{leg.element.value}")
        if leg.companion:
            out.add(f"beast:{leg.companion}")
        if self.race:
            # A variant counts as its parent wherever a card asks; its own ref
            # rides beside it. #1979.
            kin = RACES[self.race].parent if self.race in RACES else ""
            out.add(f"race:{kin or self.race}")
            if kin:
                out.add(f"variant:{self.race}")
        # **The second race, under its own key.** #1029. `race2:<ref>`
        # rather than a second `race:<ref>`, because a reader asking "is
        # this character an r3" and a reader asking "which race did the
        # revenant trait pick" are different questions -- and folding them
        # would make `Cast.chosen_option`-style reads answer the first
        # with the second. `chargen.meets` is what unites them, and only
        # for a prerequisite.
        #
        # Carried at all because `f3568` has to read it from the board:
        # *"You gain the racial power of the race you chose with your
        # rt:r47-t1 racial feature"*. Written here rather than left on
        # `Character` alone, since a `Character` does not outlive the
        # deal and a `Build` does.
        if self.race2:
            out.add(f"race2:{self.race2}")
        # **And which of its powers**, under its own key again, because
        # `f3568`'s parenthetical is a second decision and the race alone
        # does not answer it for the 6 races that print more than one.
        # `query.build_choice` is what reads a prefix like these three
        # back -- until it existed, every key here could only be
        # confirmed by a reader that already knew the value, which is
        # exactly what this row and `f1120` cannot do.
        if self.race2_power:
            out.add(f"race2_power:{self.race2_power}")
        # **The multiclass, under its own key**, for `race2`'s reason one
        # field over: a reader asking "is this character a rogue" and one
        # asking "which class did it multiclass into" are different
        # questions, and `cls:` already answers the first. `#1161`.
        #
        # Carried at all because the fact has to reach the **board**:
        # `f1120` rolls Charisma for "any attack power gained through a
        # multiclass feat", which is a question asked mid-fight, and a
        # `Character` does not outlive the deal where a `Build` does.
        if self.multiclass:
            out.add(f"multiclass:{self.multiclass}")
        return out

    @property
    def line(self) -> ClassLine:
        """The printed class line, **narrowed by the build options**. `#1330`.

        `chargen.meets`' `armour_prof` and `shield_prof` read this, and
        they read the *unnarrowed* line until now -- so an archer marshal
        could satisfy a prerequisite reading *"proficient with
        chainmail"*, which its own build option says it is not. 27
        requirements were that generous.

        **And the reorder this needed was already there.** `#1330`'s own
        diagnosis was that `spawn` *"chooses feats BEFORE it draws build
        options ... so when this runs the archer option does not exist
        yet"*, and that is no longer true: `spawn` draws a `from_hand`
        pass over the hand before `feats_for`, and the marshal's option
        is in it -- measured, `option:cf:warlord-marshal-f0:*` is drawn
        pre-feat. So Camille's *"reorder"* describes an ordering the code
        already has; what was missing was anything **reading** it.

        That is why this costs no draw movement, where the issue priced it
        at re-dealing every character in the game.

        Narrowed only when `line_options` is set, so every caller that
        does not know its options keeps the old answer.
        """
        word = class_word(self.cls)
        printed = kind_line(word, self.chassis)
        if not self.line_options:
            return printed
        return narrowed_line(printed, self.line_options)

    @property
    def ref(self) -> str:
        return f"c:{self.cls}"


#: **The level at which each power is gained, because a character keeps every
#: one it has ever gained.** This replaced a single table of level-1 slot counts
#: used with a `p.level == level` filter, which kept one year's worth of powers
#: and threw away the rest -- including the at-wills, gained at first level and
#: swung every round for the whole of a career. Level 10 prints no attack rows
#: for any class, so a level-10 character was dealt nothing to attack with at
#: all. See #244.
#:
#: A repeated level means two powers are chosen there: two at-wills at first.
#: Heroic tier only, which is as far as the tree goes.
ATTACK_GAINS: dict[Usage, tuple[int, ...]] = {
    Usage.AT_WILL: (1, 1),
    Usage.ENCOUNTER: (1, 3, 7),
    Usage.DAILY: (1, 5, 9),
}

#: **What a kind of hero picks when its own page prints a different table**:
#: at-will, encounter and daily attacks, then utilities, by level.
#:
#: The later books give most kinds fixed features where a first-book class
#: picks. A knight picks no attack power at all; it was dealt the ordinary
#: 2, 1 and 1 on top of its stances. Read off each kind's *Heroic Tier*
#: table, or its class page. #1923.
#:
#: The empty ones pick too, but their features print each pick, so
#: `EXTRA_GAINS` deals them. Both at once was every pick twice.
PAGE_GAINS: dict[tuple[str, str], tuple[tuple[int, ...], ...]] = {
    ("fighter", "knight"): ((), (), (), (2, 6, 10)),
    ("fighter", "slayer"): ((), (), (), (2, 6, 10)),
    ("rogue", "thief"): ((), (), (), (2, 6, 10)),
    ("ranger", "hunter"): ((), (), (), (2, 6, 10)),
    ("ranger", "scout"): ((), (), (), (2, 6, 10)),
    ("sorcerer", "elementalist"): ((), (), (), (2, 6, 10)),
    ("cleric", "warpriest"): ((), (), (1, 5, 9), (2, 6, 10)),
    ("druid", "sentinel"): ((1,), (), (1, 5, 9), (2, 6, 10)),
    ("paladin", "cavalier"): ((), (), (5, 9), (6, 10)),
    ("warlock", "hexblade"): ((), (), (1, 5), (2, 6, 10)),
    # Its attacks come out of its book, one ready for each two it writes. `SPELLBOOK`.
    ("wizard", "bladesinger"): ((), (), (), (2, 6, 10)),
    ("warlock", "binder"): ((), (), (), ()),
    ("assassin", "executioner"): ((), (), (), ()),
    ("paladin", "blackguard"): ((), (), (), ()),
    ("vampire", ""): ((), (), (), ()),
    # Its own rows hold the lists it picks from: `mage_ladder._printed_list`.
    ("wizard", "mage"): ((), (), (), ()),
    # *"You gain this power as well as another at-will power as determined by
    # your"* pact, so it picks none. #2442.
    ("warlock", ""): ((), (1, 3, 7), (1, 5, 9), (2, 6, 10)),
    # Its spirit gives one: *"you choose a second at-will attack power as normal."*
    ("shaman", ""): ((1,), (1, 3, 7), (1, 5, 9), (2, 6, 10)),
    # *"You begin with three at-will attack powers."* See `BEAST_SHARE`.
    ("druid", ""): ((1, 1, 1), (1, 3, 7), (1, 5, 9), (2, 6, 10)),
}

#: How many of a hero's at-wills must work in beast form, fewest and most:
#: *"at least one of those powers, and no more than two."*
BEAST_SHARE: dict[tuple[str, str], tuple[int, int]] = {("druid", ""): (1, 2)}

#: The feature that gives a druid beast form. The later kinds print another in its place.
WILD_SHAPE = "cf:druid-f3"


#: The rows that print *"you gain one of the following powers of your choice"* for a kind
#: whose table gives a pick at that level. It is one pick: `loadout` deals it off this
#: list, and a player sees the list first. The row used to hand over a second. #2445.
PICKED_BY_LEVEL = frozenset({
    *(f"cf:cleric-warpriest-f{n}" for n in range(13, 19)),
    *(f"cf:druid-sentinel-f{n}" for n in range(14, 21)),
    *(f"cf:fighter-knight-f{n}" for n in (23, 24, 25)),
    *(f"cf:fighter-slayer-f{n}" for n in (19, 20, 22)),
    *(f"cf:paladin-cavalier-f{n}" for n in range(18, 22)),
    *(f"cf:ranger-hunter-f{n}" for n in (21, 22, 23)),
    *(f"cf:ranger-scout-f{n}" for n in (18, 19, 20)),
    *(f"cf:rogue-thief-f{n}" for n in (23, 24, 25)),
    *(f"cf:warlock-hexblade-f{n}" for n in range(11, 16)),
})


def page_lists(held: Iterable[str]) -> dict[tuple[int, Usage | None], frozenset[str]]:
    """The powers each of those rows prints, by level and by how often they are used. A
    utility goes by level alone, as in `loadout`."""
    from combat_engine.engine.dsl import get

    out = {}
    for ref in PICKED_BY_LEVEL.intersection(held):
        offers = options_for(ref)
        if (row := get(offers[0])) is not None:
            usage = None if row.level in UTILITY_GAINS else row.usage
            out[row.level, usage] = frozenset(offers)
    return out


#: **Gains a class feature takes away**, keyed by the feature's ref.
#:
#: `cf:druid-protector-f3` prints *"because of this feature, you do not
#: gain a `c126` attack power at level 5, 9, 15, 19, 25, or 29"*, and it
#: carried `chargen.ladder_swap(daily)` for it. Every table above is
#: **additive** and none was keyed by a feature that removes a rung, which
#: the marker was right about -- and the sibling it was pointed at answers
#: a different question: `chargen.power_swap` is a 1:1 trade at a level
#: floor, so one entry removes one power and this card removes two inside
#: the tier.
#:
#: `superseded_for` is the other near miss and is about feature **rows** a
#: chassis replaces, by `ord` coverage; it says nothing about power gains.
#:
#: The mirror of `EXTRA_GAINS`, down to being read against the hand rather
#: than against a per-class list, so the skip follows the row. Levels above
#: `MAX_POWER_LEVEL` are listed as the card prints them and cost nothing:
#: the loop skips any gain above the character's level anyway. `#1276`.
LADDER_SKIPS: dict[str, tuple[tuple[Usage, tuple[int, ...]], ...]] = {
    "cf:druid-protector-f3": (
        (Usage.DAILY, (5, 9, 15, 19, 25, 29)),
    ),
}

#: Extra power gains a **class feature** prints, beyond the table above.
#:
#: `cf:sorcerer-elementalist-f1` ends *"you gain an extra at-will attack
#: power of your choice at 9th level and again at 19th"*, which is a gain
#: and not a pick from a named list -- so it is neither `BUILD_OPTIONS`
#: nor anything a body can do. The row carried
#: `dropped=("chargen.power_choice()",)` and its note said so: *"a pick
#: made when the character is built, and no body can make it."*
#:
#: Keyed by the **feature's ref**, read against the features already in
#: the hand, so a character gets the extra gain exactly when it has the
#: row -- an elementalist and nobody else. 19th is past where the tree
#: goes; `ATTACK_GAINS` above says "heroic tier only" for the same reason
#: and this follows it.
#:
#: **Three numbers, not two, and two was a silent no-op.** The entry says
#: *(usage, the level the gain happens at, the level of the pool it comes
#: from)*. Written as `(AT_WILL, 9)` -- reading the second as both -- it
#: dealt **nothing**: `deal` filters `p.level == at`, and no at-will
#: attack power is printed at 9th level in this corpus. An extra at-will
#: comes from the **1st-level** list, which is what the card means by *"of
#: your choice"*. Measured by A/B-ing the entry: 28 refs either way, and
#: the difference an empty set. #1112.
#: **`Usage | None`, and the annotation said `Usage`.** Nine of the
#: thirteen entries pass `None` on purpose -- the comments below say so in
#: as many words, *"`usage=None` rather than a `Usage`"* -- so the declared
#: type never matched the data it describes, and `deal`'s own parameter has
#: been `Usage | None` all along. `CEILING_GAINS` beside it was written
#: with the right type. `#1278`.
EXTRA_GAINS: dict[str, tuple[tuple[Usage | None, int, int], ...]] = {
    "cf:sorcerer-elementalist-f1": ((Usage.AT_WILL, 9, 1),),
    # **Three more, and only three, because only three of the 39 rows on
    # `chargen.power_choice()` state their own level.** The rest read "a
    # new power of your level or lower" or name a family with no level at
    # all, and `class_feature` carries none -- `#1261`. An entry invented
    # for those would be a guess about when the gain happens.
    #
    # `usage=None` rather than a `Usage`, which `UTILITY_GAINS` above
    # already uses and which is what keeps these three free of a second
    # guess: the cards say *utility* and *attack* rather than naming a
    # slot, and at these levels the pool answers for itself -- level 2
    # holds the class's utilities and level 1 holds no utility at all.
    #
    # Keyed by the feature's ref and read against the hand, so the gain
    # lands on a character that has the row and nobody else. #642, #1112.
    "cf:warlock-binder-f0": ((Usage.DAILY, 1, 1),),
    # *"At 3rd level, you choose a new at-will attack power from this
    # class."* #1923.
    "cf:ardent-f2": ((Usage.AT_WILL, 3, 3),),
    "cf:battlemind-f0": ((Usage.AT_WILL, 3, 3),),
    "cf:psion-f1": ((Usage.AT_WILL, 3, 3),),
    # *"Two 1st-level daily attack powers"*, and its body caps the use.
    "cf:bard-skald-f1": ((Usage.DAILY, 1, 1),),
    "cf:warlock-binder-f6": ((None, 2, 2),),
    "cf:assassin-executioner-f6": ((None, 2, 2),),
    # **The same printed sentence a third time**, word for word with the
    # two above -- *"you gain a 2nd-level <class> utility power of your
    # choice"* -- so it takes the same entry and needs none of the
    # reasoning the nine below do. Measured: three features in the corpus
    # print that sentence and this was the one without an entry.
    "cf:vampire-f8": ((None, 2, 2),),
    # **Nine more, and the thing that was missing was the level.** The note
    # above says "only three of the 39 rows state their own level ... an
    # entry invented for those would be a guess about when the gain
    # happens", and it was right while `class_feature` carried no level.
    # `combat_engine.levels` carries it now (`#1261`), so the gain level is
    # read rather than guessed.
    #
    # Each of these prints *"you gain a new c<N> attack/utility power of
    # your level or lower"*. Two readings follow from `deal`'s own
    # docstring -- *"the level is what makes it a utility"*:
    #
    #   a UTILITY gain  -> `usage=None` at a level in `UTILITY_GAINS`
    #                      (2, 6, 10), where the pool is utilities by print
    #   an ATTACK gain  -> the slot, because attack levels are shared.
    #                      5 and 9 are `ATTACK_GAINS[DAILY]`, so DAILY
    #
    # `from_level` is the feature's own level, which is one reading of *"of
    # your level or lower"* and the only one a single number can carry.
    # **Checked against an empty pool for each**, which is `#1112`'s trap:
    # every one of the nine has rows of its class printed at that level, so
    # none is the silent no-op that entry was.
    "cf:assassin-executioner-f10": ((None, 6, 6),),
    "cf:assassin-executioner-f14": ((None, 10, 10),),
    "cf:paladin-blackguard-f10": ((None, 6, 6),),
    "cf:paladin-blackguard-f13": ((None, 10, 10),),
    "cf:warlock-binder-f10": ((None, 6, 6),),
    "cf:warlock-binder-f13": ((None, 10, 10),),
    "cf:paladin-blackguard-f9": ((Usage.DAILY, 5, 5),),
    "cf:warlock-binder-f9": ((Usage.DAILY, 5, 5),),
    "cf:paladin-blackguard-f12": ((Usage.DAILY, 9, 9),),
}

#: **A gain whose pool is a CEILING rather than a rung.** *(usage, the
#: level the gain happens at, the highest level it may come from)*.
#:
#: The sibling of `EXTRA_GAINS` above, and the difference is one printed
#: word. That table is *"you gain a new power **at** 6th level"*; these
#: three cards read *"you gain a new c4 attack power of your level **or
#: lower**"*, which is a maximum. Written as an `EXTRA_GAINS` entry they
#: would deal **nothing**: `deal` filters `p.level == at` and no power
#: above `etl.MAX_POWER_LEVEL` is imported, so a 15th-level gain finds an
#: empty pool -- the same silent no-op `#1112` was.
#:
#: All three rows carried `chargen.power_choice()`, whose note said an
#: entry *"would be a guess about when the gain happens"*. That was true
#: while `class_feature` had no level; `combat_engine.levels` carries it
#: now (`#1261`) and every one of these three is a **verified** entry
#: there, so the level is read.
#:
#: **`usage=None` for all three, and it is measured rather than assumed.**
#: Counted off `compendium.sqlite` for all four affected classes:
#:
#:     L13 17 23 27   Attack / Encounter only
#:     L15 19 25 29   Attack / Daily only
#:     L16 22         Utility only
#:
#: So the pool answers for itself at every level these cards name -- the
#: identical argument the nine heroic `EXTRA_GAINS` entries make, and the
#: reason none of them had to guess a slot either.
#:
#: `drivers.paragon_gains_and_swaps` is the gate. `#1276`.
CEILING_GAINS: dict[str, tuple[tuple[Usage | None, int, int], ...]] = {
    "cf:paladin-blackguard-f15": ((None, 15, 15),),
    "cf:paladin-blackguard-f16": ((None, 16, 16),),
    "cf:warlock-binder-f16": ((None, 16, 16),),
}

#: Utility powers are gained on their own levels and are not attack powers, so
#: they are drawn without regard to usage -- a utility may be at-will,
#: encounter or daily, and the level is what says it is a utility. These were
#: dealt to nobody before, for the same reason the attack rows above were lost.
UTILITY_GAINS = (2, 6, 10)


def second_card(ref: str) -> str:
    """The row this one is printed beside, or "" if it is not a second card.

    Three hundred and seventy-five compendium entries print two stat blocks
    under one id, and the importer mints the second a ref of its own with a
    letter on the end -- `p5106b` -- because the parent's columns are wrong
    for it. Those are not separate choices: the card comes whole, so the
    second block rides along with the first rather than competing with it
    for a slot. Dealt from the pool instead, a monk could be handed two
    movement techniques and nothing to attack with.
    """
    from combat_engine.engine.dsl import REGISTRY

    return ref[:-1] if ref[-1:].isalpha() and ref[:-1] in REGISTRY else ""


@dataclass(frozen=True)
class PowerSlot:
    """One power a person may choose, and everything that could fill it. #1960."""

    #: `at-will`, `encounter`, `daily`, or `utility` for whatever is printed there.
    kind: str
    level: int
    offers: tuple[str, ...]
    #: Those of `offers` that suit this build. The rest are legal and worse at it.
    suits: frozenset[str]
    #: What the dealer would put here, or `""` where it would leave the slot empty.
    dealt: str
    #: What the dealer would put in all the slots like this one.
    usual: tuple[str, ...] = ()
    #: Which of several alike this is, from 0, and how many there are.
    nth: int = 0
    of: int = 1


def loadout(
    cls: str, level: int = 1, build: Build | None = None, rng: Random | None = None,
    who_chassis: str = "", trained: Iterable[str] = (),
    feats: Iterable[str] = (), race: str = "", theme: str = "",
    choose: Callable[[PowerSlot], str] | None = None,
    arms: Iterable[str] = (), lean: str = "",
) -> list[str]:
    """What one character knows, drawn from the leg of the fork it took.

    Worked out from the registry rather than listed. A hand-written list of
    ids goes stale the moment a row lands -- and did, twice, in two files
    that had drifted apart: the party the web server dealt out had no class
    features at all, so its rogue had no extra damage and its fighter could
    not mark.

    Powers are filtered to the ones that attack with **this build's primary
    ability**, which is what taking one leg and staying on it means. A row
    with no attack line at all -- a heal, a buff, a zone -- belongs to any
    build and is always in the pool. If a leg turns out to be too thin to
    fill a slot, the rest of the class makes up the difference rather than
    the character going short.

    `trained` is the skills this character is trained in, and it widens the
    **utility** pool with the skill powers those skills open. Empty is the
    honest default for a caller that has not settled training yet: it deals
    a class-only hand, which is what every caller got before `#1162`.

    **`feats` is read for `Power.skill_powers` and nothing else.** Two
    cards change which skill powers a character may choose and neither is
    skill training:

    * `f3548` -- *"you can choose skill powers associated with Arcana,
      Dungeoneering, History, Nature, and Religion **as if** you were
      trained in those skills"*. Those skills join the set that opens the
      pool and do **not** join `Skills.trained`, which would hand out the
      +5 the card never grants. `#575` recorded that distinction and
      nothing could act on it.
    * `f2618` -- *"you gain a skill power of your level or lower from a
      skill in which you are trained"*. One extra utility slot, drawn from
      the pool the character's own training already opens, so a character
      trained in nothing gains nothing.

    Empty by default, so every existing caller deals exactly the hand it
    did. See `dsl.SkillPowers`.

    **`choose` is asked for each power a player would pick**, after the dealer
    has drawn its own, so answering with `PowerSlot.dealt` every time is the
    dealt hand. Class features and what a feat buys are not asked about. #1960.

    `lean` is a power dealt in the first slot that may hold it: what `odd_gear`
    chose the arms for.
    """
    # Imported for the side effect: this is what registers the rows.
    import combat_engine.content
    from combat_engine.engine.dsl import REGISTRY

    pick = rng or Random(0)
    build = build or build_of(cls)
    mine = [p for p in REGISTRY.values()
            if p.cls == cls and p.ref not in NEVER_DRAWN]
    # **Skill powers, whose `cls` is a skill rather than a class.** `#999`'s
    # import decision and the only thing that makes one identifiable, so it
    # is also what selects them here. A character holds none unless it is
    # trained in the skill, which is the printed gate and the first of the
    # four clauses on PHB3 p164.
    # **The feats' own contribution, read off the header.** `as_trained`
    # widens the pool without widening training; `extra` buys slots. See
    # the docstring and `dsl.SkillPowers`.
    said = [
        REGISTRY[f].skill_powers for f in feats
        if f in REGISTRY and REGISTRY[f].skill_powers is not None
    ]
    as_if = {
        word.lower()
        for grant in said if grant is not None
        for word in grant.as_trained
    }
    spare_slots = sum(grant.extra for grant in said if grant is not None)
    #: Spent once across the whole draw, not once per utility level --
    #: see where it is read.
    bought_extra: list[bool] = []
    opened = {s.lower() for s in trained} | as_if
    by_skill = [p for p in REGISTRY.values() if p.cls.lower() in opened] if opened else []
    # **The printed prerequisite, for the atoms this moment can answer.**
    # `power.prereq` was imported and read by nobody; `_refused_by_prereq`
    # has the measurement and `_READABLE_ATOMS` has the reason only two of
    # the four kinds are asked. `#1680`.
    #
    # Applied to `mine` and to `by_skill` rather than inside `deal`, so
    # the **top-up** path is covered too: `spare` is drawn from `here`,
    # which is `mine` filtered by level, so a gate applied only to `pool`
    # would hand a refused row back whenever a leg was thin -- which is
    # exactly the path a rare row travels.
    refused = _refused_by_prereq(cls, level, build.name if build else "",
                                 race, opened)
    if refused:
        mine = [p for p in mine if p.ref not in refused]
        by_skill = [p for p in by_skill if p.ref not in refused]
    riders: dict[str, list[str]] = {}
    for p in list(mine):
        printed_beside = second_card(p.ref)
        if printed_beside:
            riders.setdefault(printed_beside, []).append(p.ref)
            mine.remove(p)

    # **A subclass's rows are not every character's.** #319. A level-0 row carries
    # the *base* class in `cls`, so `loadout` dealt six bladespells to every wizard
    # -- rows whose printed trigger is "you hit with a one-handed melee basic attack
    # while your other hand holds no weapon or shield", which is one subclass's whole
    # premise and something no build here can do. They were never usable, they padded
    # the pool so the rows a wizard *can* use were less likely to be drawn, and they
    # sat in the policy's menu to be scored and chosen.
    #
    # Excluded outright rather than gated on a build, because the subclass these
    # belong to has no leg to gate on: `BUILDS["wizard"]` holds two, and neither is
    # it. When one is added this becomes "unless the build is that one", and the
    # keyword is what it will ask.
    # **And the general form of the same fault, which the keyword test above
    # is one hand-cut instance of.** A class's level-0 rows are its *feature
    # chassis*, and the Essentials line gave most classes a second one --
    # 529 rows of it, #642. Dealing every level-0 row deals every chassis, so
    # a cleric would hold the templar's four features and the warpriest's
    # 101 at once, being two sub-classes. Harmless-looking: nothing fails, the
    # character simply has twice what it should.
    #
    # It was already live for the wizard, which held the arcanist's ten *and*
    # the sha'ir's three. `legs.chassis_clash` is the gate that catches the
    # next one; this is the fix. #851.
    #
    # A blank chassis, or a ref the `class_feature` table does not list, is
    # class-wide and belongs to every character of the class -- see
    # `_chassis_map`.
    from combat_engine.engine.types import Keyword as _Kw

    # **And a level-0 row that names a leg belongs to that leg only.** This
    # path does not go through `_fits`, so it was unconditional: measured
    # before `#1051`, every one of the warlock's seven pact features sat in
    # **84 of 84** warlock hands -- all seven legs at once -- and the same
    # held for every class whose chassis carries a gated feature. Harmless
    # in play, because `Power.requires` refuses them mid-fight, and wrong
    # everywhere it is read: the sheet, the page, and the policy's menu.
    chassis = chassis_of(cls, who_chassis)
    # **`ORIGINAL` resolves to the blank here**, so neither filter below
    # has to know about it, and asking for the original is then exactly as
    # expressive as asking for a named chassis -- `#1191`'s ruling.
    #
    # **It does NOT deal what `who_chassis=""` deals, and saying so was my
    # first version of this comment.** A blank *argument* means "the
    # default", which `chassis_of` answers with the first named chassis, so
    # the two differ for all 6 classes that have one -- measured, every
    # leg, every class. That difference is the whole bug: there was one
    # spelling for "the usual one" and none for "the plain one". What is
    # identical is the filter's behaviour on the resolved value.
    if chassis == ORIGINAL:
        chassis = ""
    if chassis == "witch":
        # Her coven hands one of these over beside her pick, never as it. #1923.
        mine = [p for p in mine if p.ref not in {"p14542", "p14543"}]
    belongs = _chassis_map()
    handed = handed_over()
    # **And a named chassis REPLACES the class-wide ladder rather than
    # adding to it**, which `in ("", chassis)` above does not say.
    # Camille's ruling on `#1136`:
    #
    #   > *"A character should only get what its class says, so for example
    #   > the hexblade should not get the features of the standard warlock
    #   > and vice versa."*
    #
    # It was worth twice the character: a warlock on either Essentials
    # chassis held its own 60-or-69 rows **and** the first book's 29,
    # all seven pacts among them. `superseded_for` is the rule and the
    # measurement behind it -- level coverage, 144 rows dropped across the
    # 12 pairings, 2 kept.
    replaced = superseded_for(cls, chassis)
    out = sorted(p.ref for p in mine
                 if ladder_row(p, level) and not made_up(p.ref)
                 and _Kw.BLADESPELL not in (p.keywords or ())
                 and leg_named_by(p) in ("", build.name)
                 and belongs.get(p.ref, "") in ("", chassis)
                 # **And a power a chassis GRANTS is that chassis's**,
                 # which the line above cannot say: `belongs` is built
                 # from `class_feature.build`, so a `p` ref is absent from
                 # it and `""` reads as class-wide. `#1259`.
                 and granted_to(p.ref, cls, chassis)
                 and p.ref not in replaced)
    # Not already dealt: a class whose heal is itself a level-0 row was
    # handed it twice, so `Powers.known` carried the ref twice over. The
    # bard and the ardent are the two.
    out += sorted(p.ref for p in mine if _is_class_heal(p) and p.ref not in out
                  and granted_to(p.ref, cls, chassis))
    if cls == "druid" and WILD_SHAPE not in out:
        # Two later kinds have no such feature, so no shape and nothing that needs one.
        out = [ref for ref in out if ref != "p5032"]
        mine = [p for p in mine if _Kw.BEAST_FORM not in (p.keywords or ())]
    listed = page_lists(out)

    # **Only what this leg's own gear can make.** A slot this leaves short
    # stays short: `drivers.a_dealt_hero_can_make_its_powers` counts them. #1943.
    line = CLASSES.get(cls)
    arms = tuple(arms)
    build = armed_build(build, arms)
    if line is not None:
        line = _with_shield(line, arms)
    held = starting_arms(line, build, race, arms) if line is not None else []
    shield = (_shield_for(line, held, build.free_hand, LIGHT_SHIELD in arms)
              if line is not None else 0)

    def makes(ref: str) -> bool:
        return line is None or gear_cost(
            ref, held, (), shield, build.counts_as) < NEVER

    def deal(at: int, usage: Usage | None, count: int,
             ceiling: bool = False) -> list[str]:
        """`count` rows printed at level `at`, on this build's leg if it can be.

        `usage` of None means "whatever is printed here", which is what a utility
        level wants: a utility may be at-will, encounter or daily and the level is
        what makes it a utility.

        **`ceiling` makes `at` a maximum rather than a match**, which is
        what *"a new attack power of your level or lower"* prints --
        three class features say it and `CEILING_GAINS` is where they
        live. The default stays an exact match because every caller that
        shipped before it is a **rung**: `ATTACK_GAINS` says a daily is
        gained *at* 5th, and drawing one at or below 5th would hand a
        5th-level character a second 1st-level daily instead.

        `p.level > 0` either way, and only the ceiling branch needed it:
        level 0 is this tree's spelling for a class feature and for a
        monster's ability, so an unbounded `<=` would deal those as
        powers. The exact branch was never at risk because no rung is 0.
        """
        here = [p for p in mine
                if (p.level <= at if ceiling else p.level == at)
                and p.level > 0
                and (usage is None or p.usage is usage)]
        # **"of the same level as or lower in level than the class power you
        # would have gained"** -- the third of the four printed clauses, and
        # the one a level-equality filter silently drops. At level 10 a
        # trained character may take a level-2 or level-6 skill power, so the
        # pool is every opened row **at or below** this level, not at it.
        #
        # Only at a utility level, which is what `usage is None` says here:
        # a skill power is a utility power by print, so it never competes for
        # an attack slot. `UTILITY_GAINS` is the only caller passing None.
        if usage is None:
            here = here + [p for p in by_skill if p.level <= at]
            # **`f2618`'s extra slot, ONCE.** The card says *"you gain a
            # skill power"* -- one, not one per utility level. This
            # closure is called per level, so without the latch a
            # level-10 character took three. Measured: 52 powers against
            # 49, where the card buys one.
            #
            # Added to the count rather than appended to the hand, so
            # the same chooser picks it and a duplicate cannot arise.
            if spare_slots and by_skill and not bought_extra:
                count += spare_slots
                bought_extra.append(True)
        # `build` is guaranteed by the branch this sits in; spelled so
        # `ty` can see it rather than left for a reader to re-derive.
        if usage is not None:
            here = [p for p in here if p.ref not in handed]
        printed = here
        here = [p for p in here if makes(p.ref)]
        on_leg = [p for p in here if build is not None and _fits(p, build)]
        # *"One of the following powers of your choice"*: the page's own list first, and
        # the rest of the class after it. #2445.
        if page := frozenset() if ceiling else listed.get((at, usage), frozenset()):
            on_leg = [p for p in here if p.ref in page] or on_leg
        pool = sorted(p.ref for p in (on_leg or here) if p.ref not in out)
        spare = sorted(p.ref for p in here if p.ref not in out and p.ref not in pool)
        chosen = _best_of(pool, count, cls, build, pick)
        if chosen and lean in pool and lean not in chosen:
            chosen[-1] = lean
        few, most = BEAST_SHARE.get((cls, chassis), (0, 0)) if usage is Usage.AT_WILL else (0, 0)
        beasts = {p.ref for p in here if _Kw.BEAST_FORM in (p.keywords or ())}
        if most:
            # The best that keep to the page's share of beast powers.
            ranked = [r for r in _best_of(pool, len(pool), cls, build, pick)]
            ranked = [*chosen, *(r for r in ranked if r not in chosen), *spare]
            tame = [r for r in ranked if r not in beasts]
            wild = [r for r in ranked if r in beasts]
            n = min(most, max(few, sum(1 for r in chosen if r in beasts)))
            chosen = [*wild[:n], *tame[:count - n]]
        # A row not finished yet is refused in play, so nobody is offered one.
        offers = [r for r in (*pool, *spare)
                  if r in chosen or not REGISTRY[r].unfinished]
        suits = frozenset(pool)
        # A thin leg is topped up from the rest of the class rather than
        # leaving the character with one at-will.
        while len(chosen) < count and spare:
            chosen.append(spare.pop(0))
            offers += [r for r in chosen if r not in offers]
        if choose is not None:
            # **A player is offered the ones this gear cannot make as well.**
            # Only the dealer leaves them out. #1950.
            offers += sorted(p.ref for p in printed if p.ref not in offers
                             and p.ref not in out and not p.unfinished)
            # Only in a slot the class has: a psion gains no encounter powers. #2468.
            offers += [r for r in (later(theme) if printed else ())
                       if REGISTRY[r].level <= at and r not in out
                       and r not in refused
                       and (REGISTRY[r].level in UTILITY_GAINS) == (usage is None)
                       and usage in (None, REGISTRY[r].usage)]
            slots = min(count, len(offers))
            picked: list[str] = []
            for nth in range(slots):
                left = tuple(r for r in offers if r not in picked)
                if most:
                    held_wild = sum(1 for r in picked if r in beasts)
                    if held_wild >= most:
                        left = tuple(r for r in left if r not in beasts)
                    elif few - held_wild >= slots - nth:
                        left = tuple(r for r in left if r in beasts)
                dealt = next((r for r in (*chosen, *left)
                              if r not in picked and r in left), "")
                said = choose(PowerSlot(
                    usage.value if usage is not None else "utility", at,
                    left, suits, dealt, tuple(chosen), nth, slots))
                if said in left or dealt:
                    picked.append(said if said in left else dealt)
            chosen = picked
        return sorted(chosen)

    # **And the gains a dealt class feature takes AWAY.** Read against
    # `out`, which already holds this character's features, so the skip
    # lands on the character that has the row and on nobody else -- the
    # same arrangement `EXTRA_GAINS` has below, pointed the other way.
    skipped: set[tuple[Usage, int]] = {
        (usage, at)
        for ref in out
        for usage, levels in LADDER_SKIPS.get(ref, ())
        for at in levels
    }
    *attacks, utilities = PAGE_GAINS.get(
        (cls, chassis), (*ATTACK_GAINS.values(), UTILITY_GAINS))
    for usage, gains in zip(ATTACK_GAINS, attacks, strict=True):
        for at in sorted(set(gains)):
            if at > level or (usage, at) in skipped:
                continue
            out += deal(at, usage, sum(1 for g in gains if g == at))
    # **And the extra gains a dealt class feature prints.** Read against
    # `out`, which already holds this character's features by here, so the
    # gain lands on the character that has the row and on nobody else.
    # `deal` skips anything already dealt, so "an extra at-will of your
    # choice" is a different one rather than a second copy. #1112.
    for ref in list(out):
        for usage, when, from_level in EXTRA_GAINS.get(ref, ()):
            if when <= level:
                out += deal(from_level, usage, 1)
        # **And the gains whose pool is a ceiling.** Same arrangement,
        # one printed word apart -- *"of your level or lower"* rather
        # than *"at 6th level"*. See `CEILING_GAINS`.
        for usage, when, upto in CEILING_GAINS.get(ref, ()):
            if when <= level:
                out += deal(upto, usage, 1, ceiling=True)

    # **And a feat that buys an attack power from ANOTHER class's list.**
    # `f3616` takes an assassin power and `f3646` a druid one, and neither
    # character is necessarily of that class -- so the pool cannot come
    # from `mine`, which is this character's own rows. `Power.power_choice`
    # carries the class and the count; see `dsl.PowerChoice` for why this
    # is a header field and not a body.
    #
    # Read **after** the ladder above, so the bought power is an addition
    # to a full hand rather than something competing for a printed slot --
    # which is what *"you gain that power"* says. `_best_of` ranks it the
    # same way the ladder's own picks are ranked.
    #
    # `ref not in out` because a character of that very class may already
    # have been dealt the row, and the card buys a power rather than a
    # duplicate. #1453.
    for ref in list(feats):
        grant = REGISTRY[ref].power_choice if ref in REGISTRY else None
        if grant is None or grant.extra <= 0:
            continue
        word = class_word(grant.cls)
        theirs = sorted(
            p.ref for p in REGISTRY.values()
            # An **attack** power, which is what both cards print, and
            # `Power.attack` is what distinguishes one from a utility.
            if p.cls == word and 0 < p.level <= level
            and p.attack is not None and p.ref not in out
            and makes(p.ref)
        )
        if theirs:
            out += _best_of(theirs, grant.extra, word, build, pick)
    for at in utilities:
        if at <= level:
            out += deal(at, None, 1)
    # **The theme's rows, when the character has one.** `#1282`: 509
    # declared rows carry a theme ref in `cls=` and not one could reach a
    # board, because nothing held the choice. `Character.theme` holds it
    # now and this is the half that hands the rows over.
    #
    # **Only what it gives by this level.** Its later powers are picked in place
    # of a class power, so `deal` offers them to a player and the dealer leaves
    # them. Handing over every row gave a level 10 hero three utilities over. #1740.
    out += gives(theme, level)
    return out + sorted(r for ref in out for r in riders.get(ref, []))


def dealt_hand(seed: int | str, cls: str, level: int,
               build: Build, who_chassis: str = "", race: str = "",
               trained: Iterable[str] | None = None,
               feats: Iterable[str] = (), theme: str = "",
               pinned: tuple[str, ...] = (),
               choose: Callable[[PowerSlot], str] | None = None,
               arms: Iterable[str] = (), lean: str = "") -> list[str]:
    """The hand a seed deals this class, **before** `power_swap` takes its
    card back. One derivation, for everybody who needs to predict it.

    `build` is **required**, where `loadout`'s is optional: the key this
    derives is `f"{seed}:{cls}:{build.name}"`, so there is no honest answer
    without one and inventing a name for the `None` case would mint a key no
    caller wants. All three callers already hold a `Build`.

    `spawn` and `Party.of` each wrote `Random(f"{seed}:{cls}:{build.name}")`
    out by hand, which is two copies of a key that has to agree or a party
    changes shape between the sheet and the board -- the drift `Party.of`'s
    own comment is about. `replay.py` needs a third copy to pin a fixture's
    powers (#783), so the derivation moves here instead of being written a
    third time.

    **Pre-swap on purpose.** `power_swap` is not idempotent -- it removes the
    lowest qualifying row once per feat that trades one -- so a hand recorded
    *after* the swap and then fed back through `spawn` would lose another row
    every time. Pinning the pre-swap hand lets the single swap in `spawn` run
    exactly as it always has, which is what makes the pin behaviour-neutral.

    **`trained` defaults rather than being required, and that is what stops
    the dealers diverging.** A skill power is drawn from the character's
    trained skills (`#1162`), so the hand now depends on a third fact about
    the character -- and three dealers plus `replay.py` would each have had
    to derive it. `None` means "derive it here", on the same key and from the
    same helper `Party.of` and `maker.dealt` already use for the pre-feat
    set, so a caller that passes nothing gets the answer they would compute.
    `spawn` passes its own, because it must honour a pinned `Character.skills`
    over any derivation.

    The set is the **pre-feat** one, which is a stated narrowing: a feat that
    trains a skill cannot open that skill's powers, because feats are drawn
    after the hand (`feats_for` reads it) and the printed step order puts
    skills before feats and powers after both. Reordering that is a draw move
    of its own and is not this.
    """
    if trained is None:
        # `who_chassis` is already the chassis this hand is being dealt for,
        # so the skill pool and the powers now agree about which build the
        # character is -- they did not before `#1423`.
        trained = class_training(cls, race, Random(f"{seed}:{cls}:skills"),
                                 chassis=who_chassis)
    # **`theme` is NOT in the seed key**, deliberately. The key decides
    # what the random draw picks; a theme's rows are not drawn, they are
    # granted by level, so adding it would reshuffle every class's hand
    # for a character that took one and change nothing for the rest. The
    # key stays `f"{seed}:{cls}:{build.name}"`, which is what keeps this
    # addition behaviour-neutral for every existing draw. #1282.
    hand = loadout(cls, level, build, Random(f"{seed}:{cls}:{build.name}"),
                   who_chassis=who_chassis, trained=trained, feats=feats,
                   race=race, theme=theme, choose=choose, arms=arms, lean=lean)
    # The same key `spawn` and `Party.of` record the options on, so the powers
    # kept are the ones the sheet says were chosen. #1923.
    return settle(hand, _build_options(
        hand, None, build.name, key=f"{seed}:{cls}:build-option",
        pinned=pinned))


#: How often a dealt hero starts with other gear than their build's. Our number, not
#: a page's: seldom enough that a class still looks like itself.
ODD_GEAR = 0.1


def odd_gear(seed: int | str, cls: str, level: int, build: Build, chassis: str = "",
             race: str = "", trained: Iterable[str] = (), theme: str = "",
             ) -> tuple[tuple[str, ...], str]:
    """Now and then, other gear to start with, and the power it is for. #1958.

    Some powers of a class ask for gear that none of its builds starts with, though its
    page trains them in it. So this picks one such power that suits the build, and gear
    that can make it: a weapon for far away beside the usual ones, else one beside the
    main one, else another main one. `((), "")` nearly always, and where nothing is left
    out or the hero would have no slot for it.
    """
    from combat_engine.engine.dsl import REGISTRY

    rng = Random(f"{seed}:{cls}:odd-gear")
    if rng.random() >= ODD_GEAR:
        return (), ""
    line = Character(cls=cls, level=level, build=build.name, chassis=chassis).line
    usual = starting_arms(line, build, race)

    def makes(ref: str, arms: list[Weapon]) -> bool:
        return gear_cost(ref, arms, (), _shield_for(line, arms, build.free_hand),
                         build.counts_as) < NEVER

    left = sorted(p.ref for p in REGISTRY.values()
                  if p.cls == cls and 0 < p.level <= level
                  and not p.unfinished and p.ref not in NEVER_DRAWN
                  and _fits(p, build) and not makes(p.ref, usual))
    near = [w.ref for w in usual if not w.ranged and w.group != "implement"]
    far = [w.ref for w in usual if w.ranged]
    known = sorted(trained_arms(line, build, race), key=hurts)
    shots = [w.ref for w in known if w.ranged and not w.natural]
    blades = [w for w in known if not w.ranged and not w.natural]
    ways = [(*near, s) for s in shots]
    if len(near) == 1 and PRINTED[near[0]].hands == "one-handed":
        ways += [(near[0], w.ref, *far) for w in blades if "off-hand" in w.properties]
    if len(near) > 1:
        ways += [(w.ref, near[1], *far) for w in blades if w.hands == "one-handed"]
    ways += [(w.ref, *far) for w in blades]
    rng.shuffle(left)
    for ref in left:
        for arms in ways:
            if makes(ref, starting_arms(line, build, race, arms)):
                hand = dealt_hand(seed, cls, level, build, chassis, race, trained,
                                  theme=theme, arms=arms, lean=ref)
                if ref in hand:
                    return arms, ref
                break
    return (), ""


def hurts(arm: Weapon) -> tuple[float, str]:
    """Hits often, then hits hard. The best first."""
    dice, _, sides = arm.damage.partition("d")
    mean = int(dice) * (int(sides) + 1) / 2 if dice.isdigit() and sides.isdigit() else 0
    return -(mean + arm.proficiency), arm.slug


def armed_with(build: Build, arms: Iterable[str]) -> Build:
    """The build as if it started with these, for whoever rates feats by its weapons."""
    picked = [PRINTED[r] for r in arms if r in PRINTED]
    return replace(build, weapons=(
        *picked, *(w for w in build.weapons if w.group == "implement"))) if picked else build


#: The prerequisite atoms a **power** draw can answer, and the shortest
#: honest statement of why the other two cannot. `#1680`.
#:
#: `spawn`'s step order is **powers -> build options -> feats**, so when
#: `loadout` runs:
#:
#: * `skill` (77 atoms) is knowable -- `loadout(trained=)` already has it,
#:   and `f3548`'s as-if widening is folded in the same way the skill-power
#:   pool folds it;
#: * `race` (5) is knowable only if the caller says so, which is why
#:   `loadout` grew a `race=` keyword with an honest empty default;
#: * `ref` (37) is **not** -- every one of the 37 names a feat (33) or a
#:   `cf:` sub-option (4) and **none names another power**, so both are
#:   decided after this runs. This is the same wall `#1310` records on the
#:   `armour_prof` atom, pointed the other way and one step worse: powers
#:   are first, not last;
#: * `term` (20) is not, for `#1537`'s reasons.
#:
#: So an unreadable atom is **waived**, not refused. Refusing would drop 33
#: avenger and 4 warlock rows from every draw on a question the deal cannot
#: ask yet, which is a balance change dressed as a correctness fix.
_READABLE_ATOMS = frozenset({"skill", "race"})


def _gate_met(node: dict | None, who: Character, *, strict: bool) -> bool:
    """`meets`, restricted to the atoms a power draw can answer.

    `strict` is what `race` costs: False waives a `race` atom, because a
    caller that did not say which race cannot be asked to satisfy one.

    Structure (`all`/`any`) is honoured; a leaf whose atom is not readable
    here answers **True**, which is the waive. That is the opposite
    direction from `meets`, deliberately -- see `_READABLE_ATOMS`.
    """
    if not node:
        return True
    if "all" in node:
        return all(_gate_met(n, who, strict=strict) for n in node["all"])
    if "any" in node:
        return any(_gate_met(n, who, strict=strict) for n in node["any"])
    asks = {k for k in node if k in _ATOM_KEYS}
    readable = asks & _READABLE_ATOMS
    if not readable or (not strict and "race" in readable):
        return True
    if readable != asks:
        # A leaf carrying a readable atom **and** an unreadable one has to
        # satisfy both, and one of them cannot be asked -- so the whole
        # leaf is waived rather than half-enforced.
        #
        # **Unreachable today and kept anyway**: measured over all 137
        # gated rows, no leaf node carries two atoms at all. `p13774` is
        # the row that looks like the exception and is not -- it is
        # `all: [{race}, {term}]`, two leaves, so the race half IS
        # enforced and the term half waived, which is the right answer
        # and the one the structure above already gives.
        return True
    return meets(node, who, [])


def _refused_by_prereq(
    cls: str, level: int, build: str, race: str, skills: set[str]
) -> frozenset[str]:
    """The powers whose printed prerequisite this character fails.

    **`power.prereq` was imported and read by nothing**, so 136 declared
    heroic powers were dealt without their printed gate -- `p13773` prints
    a race requirement and was dealt to a fighter of another race. The
    reader was already written and already correct; what was missing was a
    call site. `#1680`.

    Here rather than in `_fits`, which takes no character, and **not** in
    `_best_of`'s draw loop: the issue argued for the loop on the grounds
    that a gate can name another power, and measured over all 37 `ref`
    atoms, **none does**. So nothing here depends on what has already been
    drawn, and a static filter is both correct and cheaper.
    """
    from .choices import power_gates

    who = Character(cls=cls, level=level, build=build, race=race,
                    skills=tuple(sorted(skills)))
    return frozenset(
        ref for ref, node in power_gates().items()
        if not _gate_met(node, who, strict=bool(race))
    )


def _best_of(
    pool: list[str], count: int, cls: str, build: Build, pick: Random
) -> list[str]:
    """`count` powers out of `pool`, ranked and then sampled.

    **The sixth and last of the build choices to be scored**, and the largest by
    volume: a level-10 character takes about ten cards and took all of them with
    `rng.sample` over whatever passed `_fits`, which is a boolean. #234.

    `choices.sample` draws one at a time, so this draws repeatedly and drops
    what it has taken -- the same thing `rng.sample` was doing, with the odds
    weighted. Falls back to the uniform draw when `SCORED_CHOICES` is off, which
    is what that flag is for.
    """
    if not SCORED_CHOICES:
        return pick.sample(pool, min(count, len(pool)))

    from .choices import POWER_TOP, power_options, sample

    left = list(pool)
    taken: list[str] = []
    while len(taken) < count and left:
        drawn = sample(power_options(left, cls, build), pick, top=POWER_TOP)
        if drawn is None:
            break
        taken.append(drawn.ref)
        left.remove(drawn.ref)
    return taken


def feat_slots(level: int, race: str = "") -> int:
    """How many feats a character of this level has taken.

    One at first level and one more at every even level after, which is
    six by level 10. A human takes one more at first level, and that is
    the one printed exception -- named by ref, because a name would be
    prose and this file is tracked.
    """
    return 1 + level // 2 + (1 if race == HUMAN else 0)


#: The one race whose extra first-level feat is a rule rather than a
#: trait. Held as a ref for the same reason everything else is.
HUMAN = "r7"
#: A hero whose people are not picked yet: none, and none dealt. #1950.
NO_RACE = "none"


_FEATURE_ALIAS: dict[str, str] | None = None


def feature_alias() -> dict[str, str]:
    """Each class-feature ref that is really another row, by `duplicate_of`.

    The importer records this when a `cf:` ref and a `p` ref are **one
    printed card**: `cf:paladin-f1c0` and `p805` are the same power, the
    feature granting it and the card itself. A character is dealt the
    card, so a prerequisite naming the feature side is asking a question
    the hand answers under the other name.

    Read once and cached, the shape `feat_gates` uses and for its reason.
    """
    global _FEATURE_ALIAS

    if _FEATURE_ALIAS is None:
        from combat_engine.db import game

        _FEATURE_ALIAS = {
            row["ref"]: row["duplicate_of"]
            for row in game().execute(
                "SELECT ref, duplicate_of FROM class_feature"
                " WHERE duplicate_of IS NOT NULL AND duplicate_of != ''"
            )
        }
    return _FEATURE_ALIAS


#: Every key `meets` treats as an **atom** -- a claim about the character
#: that must hold on its own. `all` and `any` are structure, not atoms, and
#: `min` is a modifier of `ability` rather than a claim of its own.
#:
#: Read by the multi-atom branch at the top of `meets`: a node carrying two
#: of these has to satisfy both, and the chain below returns on the first
#: one it recognises. Four nodes in the database carry two, and all four
#: were answered on `class` alone. #1537.
_ATOM_KEYS = frozenset({
    "ability", "armour_prof", "background", "build", "class", "companion",
    "deity",
    "deity_domain",
    "leg", "level", "multiclass", "paragon_multiclass", "race", "ref",
    "role", "shield_prof",
    "size",
    "skill", "source", "term", "trait", "weapon", "weapon_prof",
})


@cache
def _weapons_called(word: str) -> tuple[Weapon, ...]:
    """Every printed weapon a prerequisite's word names. `#1730`.

    A `weapon_prof` atom holds the phrase the page prints, and the 41 feats
    carrying one print **eighteen distinct** phrases in four shapes. Only
    the first was ever resolved:

        mace, quarterstaff        one column value -- a group or a slug
        rapiers                   the PLURAL of a slug
        one-handed pick           a handedness AND a group
        superior weapon           a category and a word no column holds

    So the match is against a weapon's own **vocabulary** -- its group, its
    category, its slug, its handedness and its properties -- and a
    two-part phrase matches when each part is a value of its own. That
    resolves `one-handed pick` to the three one-handed picks and not to the
    two-handed one, which a substring test would have got wrong in both
    directions.

    Measured over the eighteen: `one-handed pick` 3, `two-handed axe` 5,
    `two-handed polearm` 8, `rapiers` 1, `mace` 6.

    **Three of the four phrases this used to leave alone resolve now**,
    and the paragraph here was wrong about why they did not. It said
    `light thrown weapon` and `melee light blade` were *"property
    vocabulary this tree does not index"*; `properties` holds
    `light thrown` on 8 weapons and `grp` holds `light blade` on 22, so
    the words were indexed all along. Two mechanical things stopped the
    match -- a trailing bare `weapon`, and no melee/ranged word -- and
    both are fixed above:

        superior weapon         57   category
        melee light blade       18   grp + the melee half
        light thrown weapon      8   properties
        one-handed pick          3   unchanged
        two-handed axe           5   unchanged
        two-handed polearm       8   unchanged
        rapiers                  1   unchanged
        mace                     6   unchanged

    `superior weapon` was also sent to the `weapon` atom here as *"the
    feat that grants one"*. That is a second route rather than the only
    one, and the two compose: the `weapon_prof` branch reads the bands
    **and** what a feat opened up.

    **What genuinely still resolves to nothing**, each a different
    question rather than a missing split: `shield` and `holy symbols` are
    not weapons at all and want `shield_prof` and an implement reader,
    and `light` has no `light`/`heavy` axis in the table -- `hands` holds
    one-handed/two-handed/double, which is not that distinction. `#1730`.

    Cached on the word: `PRINTED` does not change inside a process, and
    `meets` is called once per candidate feat per draw.
    """
    want = (word or "").strip().lower()
    if not want:
        return ()
    # **A trailing bare "weapon" is a value of no column**, and it alone
    # was stopping three of the four phrases this docstring used to call
    # unresolvable. `#1730`. The two-part split tries `superior` +
    # `weapon` and gets nothing for the second half, while `superior` is
    # right there in `category`.
    #
    # Only a TRAILING bare word, which is what keeps it from widening
    # anything: `two-handed axe` has none, so it stays at its five axes
    # rather than becoming every axe. Those five phrases are the control
    # and all five are unmoved -- 3, 5, 8, 1, 6.
    for _tail in (" weapons", " weapon"):
        if want.endswith(_tail):
            want = want[: -len(_tail)]
            break

    def vocabulary(arm: Weapon) -> set[str]:
        slug = arm.slug.replace("-", " ").lower()
        out = {
            (arm.group or "").lower(),
            (arm.category or "").lower(),
            slug,
            # **The plural, and only of the slug.** `f2076` prints
            # *"rapiers"* where the column holds `rapier`. Not applied to
            # the group or the category, where a plural could plausibly
            # mean something wider.
            slug + "s",
            (getattr(arm, "hands", "") or "").lower(),
        }
        out |= {p.lower() for p in (arm.properties or ())}
        # **And whether it is swung or fired**, which is a column rather
        # than a value, so no vocabulary held it -- `melee light blade`
        # wants `melee` + `light blade`, and only the second half was
        # ever a word a weapon owned. `#1730`.
        out.add("ranged" if arm.ranged is not None else "melee")
        return {w for w in out if w}

    found: list[Weapon] = []
    for arm in PRINTED.values():
        words = vocabulary(arm)
        if want in words:
            found.append(arm)
            continue
        parts = want.split()
        for i in range(1, len(parts)):
            if " ".join(parts[:i]) in words and " ".join(parts[i:]) in words:
                found.append(arm)
                break
    return tuple(found)


#: The one class feature whose sub-option row the beast category hangs off.
#: `#1541`, on Camille's ruling: *"inventing a name for it is fine."*
#:
#: **A ref invented for the choice, which is what the ruling permits.** No
#: ranger class feature names a `comp:` ref -- measured, 0 of them -- so
#: there is nothing in the compendium to key the draw on, and the two
#: routes were an invented key or teaching `Build.companion` to be a pool.
#: The second is a second mechanism doing what `BUILD_OPTIONS` already
#: does, which is how two things drift apart here.
#
#: **A WORD and not a ref**, which is the shape this dict already allows:
#: `i2775x1`'s own entry notes that *"the values are kind words rather than
#: refs ... nothing resolves a value to a row"*, and the same is true of a
#: key -- `_eligible`'s sub-option guard reads only `cf:...s<N>` shapes, so
#: a word cannot withhold a row.
#:
#: A ref was the first draft and it does not work: `cf:ranger-f0s1` is a
#: **plain-ladder** feature and a dealt ranger is on a chassis, so that ref
#: is never in its hand and `_build_options` -- which iterates the hand --
#: drew nothing for six seeds running. The choice belongs to the BUILD LEG,
#: which is what the issue says all along: *"it is a field on the build leg
#: itself."* So `spawn` puts this word in the list it hands the draw when
#: the leg carries a companion, and nothing else does.
BEAST_CHOICE = "beast-category"


def _companion_options() -> tuple[str, ...]:
    """Every beast category a ranger may be dealt, by `comp:` ref.

    **A column read and not a hand-written list**, which is `#1541`'s
    second blocker dissolving on measurement: the issue says *"the
    ranger's six are a printed list and want naming, not filtering by a
    column that may not exist"*, and the column exists --
    `companion.kind` is `'familiar'` for 94 rows and `'companion'` for 11.
    A hand-written list goes stale the day a twelfth is imported; this
    cannot.

    **Eleven and not the printed eight, deliberately.** Pages 39-41 of the
    class's own book hold eight blocks and the three extras come from
    later sources -- and all three are real printed categories a ranger
    may have, which is why `prereq_term` names two of them (a horse and a
    simian) in terms of their own. Restricting the draw to the first
    book's eight would make those two terms unsatisfiable by construction,
    which is the state this issue exists to end.
    """
    from combat_engine.db import game

    return tuple(
        ref for (ref,) in game().execute(
            "SELECT ref FROM companion WHERE kind = 'companion' ORDER BY ref"
        )
    )


def beast_said(who: Character | None) -> tuple[str, ...]:
    """The record of the beast this character has, or nothing where nobody said."""
    if who is None:
        return ()
    want = f"option:{BEAST_CHOICE}:"
    return tuple(c for c in (*who.line_options, *who.choices_pinned) if c.startswith(want))[:1]


def born_with(who: Character) -> frozenset[str]:
    """The powers and traits this character's race gives. #2719.

    They join the hand only on the board, after the feats are picked. Of a "choose one"
    only what was said counts: a feat for a power the hero lacks would do nothing.
    """
    line = RACES.get(who.race)
    if line is None:
        return frozenset()
    said = {c.rpartition(f"manifest:{who.race}:")[2] for c in manifest_said(who)}
    return frozenset(({*line.traits, *line.powers} - set(line.one_of)) | said)


def manifest_said(who: Character | None) -> tuple[str, ...]:
    """The records of what this character took of its race's "choose one"."""
    if who is None:
        return ()
    return tuple(c for c in (*who.line_options, *who.choices_pinned)
                 if c.startswith(f"manifest:{who.race}:"))


def beast_of(who: Character) -> str:
    """This character's beast category, by `comp:` ref, or `""`.

    What was picked or dealt first, and the build leg second. `#1541`: a prerequisite
    asks this, so reading the leg first would hand a feat printed for one animal to a
    ranger that has another. The leg is also what a sheet from before #2440 goes by, on
    the board as well: its feats were dealt for that one.
    """
    if said := beast_said(who):
        return option_value(said[0])
    return who.chosen.companion or ""


def beast_fork(build: Build, seed: int | str, cls: str) -> Fork | None:
    """Which beast, for the one build that has one. Asked once, when the hero is made:
    the book lets you send a beast away and gives no way to come by another. #2440."""
    if not build.companion:
        return None
    dealt = _build_options([], None, build.name, key=f"{seed}:{cls}:build-option")
    return Fork(BEAST_CHOICE, options_for(BEAST_CHOICE), tuple(map(option_value, dealt)))


def meets(node: dict | None, who: Character, powers: list[str]) -> bool:
    """Does this character satisfy a printed prerequisite?

    A **build-time** question, which is why it is here and not a
    `Power.requires`: that one is asked mid-fight of a creature on a
    board, and "you must be a fighter" is not a thing that changes
    between rounds.

    The tree is `etl/feat.py`'s, and every atom it cannot answer is
    answered **False**. That is the honest direction: a feat whose gate
    the engine cannot read is one nobody can be shown to qualify for, and
    handing it out anyway would give characters feats they have not
    earned and hide the gap. 690 of the 1,675 heroic feats gate on a race
    and are unreachable this way until there is one -- which is the
    number that makes a race worth building, and it should stay visible.
    """
    if not node:
        return True
    if "all" in node:
        return all(meets(n, who, powers) for n in node["all"])
    if "any" in node:
        return any(meets(n, who, powers) for n in node["any"])
    # **A node carrying more than one atom must satisfy ALL of them**, and
    # the chain below returns on the first key it recognises -- so a second
    # atom in the same dict was silently ignored.
    #
    # Measured over every prereq tree in the database: **four** nodes carry
    # two atoms and all four are `{"class": ..., "build": ...}`. The chain
    # answered on `class` alone, so `f3616` -- whose whole gate is
    # `{"all": [{"class": "assassin", "build": "executioner"}]}` -- was
    # offered to **every** assassin rather than to an executioner. A
    # wrongly dealt feat fires its clauses, which is the direction that
    # matters.
    #
    # The non-atom keys travel with each copy, which is what keeps
    # `{"ability": ..., "min": ...}` working: `min` is a modifier of
    # `ability` rather than a second atom, and splitting them would make
    # every ability prerequisite ask for a missing `min`. #1537.
    mine = {k for k in node if k in _ATOM_KEYS}
    if len(mine) > 1:
        carried = {k: v for k, v in node.items() if k not in _ATOM_KEYS}
        return all(meets({**carried, one: node[one]}, who, powers)
                   for one in sorted(mine))
    if "class" in node:
        return node["class"] == who.cls
    if "level" in node:
        return who.level >= node["level"]
    if "ability" in node:
        scores = scores_at(who, who.line, who.chosen)
        return scores.get(Ability(node["ability"]), 10) >= node["min"]
    if "race" in node:
        # **Either race answers, and only here.** #1029. `rt:r47-t1` is
        # the one printed trait that grants a second race, and its clause
        # is scoped to exactly this question:
        #
        #     "You are also considered a member of that race for the
        #      purpose of meeting prerequisites, such as feat or paragon
        #      path prerequisites."
        #
        # So the widening belongs in `meets` and nowhere else -- `spawn`
        # must keep reading `race` alone, or a revenant would arrive
        # wearing a second race's size, speed, scores and traits, none of
        # which the trait grants.
        #
        # `race2` is `""` for every character but a revenant, and `""`
        # never equals a prerequisite's named ref, so this costs nothing
        # for the other 45 races.
        kin = RACES[who.race].parent if who.race in RACES else ""
        return node["race"] in (who.race, who.race2, kin or who.race)
    if "background" in node:
        # **Eleven printed prerequisites name a region**, and the
        # background table holds all 817 of them keyed `x6_`. `#1537`.
        # `Character.background` has carried the ref since `#1078`, so
        # this is one comparison and no new state.
        #
        # **Satisfiable only since `#1745`.** `spawn` used to deal a
        # background into a `replace`d local, so the caller's
        # `Character` never learned it -- 40 spawns, 40 blank -- and
        # `drivers.prereq_term` refused all eleven entries as *never
        # satisfiable*. That arm was right and the entries waited for the
        # write-back rather than the rule being loosened.
        return bool(who.background) and node["background"] == who.background
    if "ref" in node:
        # **A ref the hand holds under its other name.** `duplicate_of`
        # marks a `cf:` row that is the same printed card as a `p` row --
        # `cf:paladin-f1c0` is `p805` -- and the dealer hands out the card,
        # so a prerequisite naming the feature side was a hard False for a
        # character who demonstrably has the power. Three feats are blocked
        # by nothing else and their alias is in the hand, measured through
        # `dealt_hand`. #1447.
        #
        # **Only the recorded alias, never the ref's shape.** A `cf:...sN`
        # leg is a *build* fork, and granting it from its parent would hand
        # a bard on one leg a feat printed for another -- so the 38 feats
        # gated on one wait for `#235`'s axis rather than being let in
        # here. A wrongly dealt feat fires its clauses.
        if node["ref"] in powers or node["ref"] in born_with(who):
            return True
        alias = feature_alias().get(node["ref"], "")
        return bool(alias) and alias in powers
    # **Armour and shields, which used to arrive as `weapon_prof` and be
    # answered against weapons.** `#568`. A class's printed Armor
    # Proficiencies line is cumulative -- *"Cloth, leather, hide,
    # chainmail"* -- so one word is enough to answer any rung at or below
    # it, which is what `armour.trains_in` does and why the ETL's collapse
    # to a single word costs nothing here.
    # **The chassis line *and* what a feat opened up**, which this read in
    # one half only. `armour_opened` has existed since `045878ee` and
    # `spawn` consults it; `meets` did not, so a feat granting plate could
    # not satisfy a feat gated on plate. `#568`'s own plan said *"meets
    # answers `armour_prof` off `line.armour` + armour_opened"* and only the
    # first half shipped.
    #
    # **Composed exactly as `spawn` composes it** -- `_heaviest` over the
    # line and the opened categories joined -- rather than comparing a
    # category against the ladder directly. That is not tidiness: the two
    # vocabularies differ. `category_of` answers `chainmail` where `LADDER`
    # holds `chain`, so `trains_in("chain", "chainmail")` is **False**, and
    # a second composition here would have refused every chain feat while
    # looking right. `_heaviest` matches as a substring, which is what makes
    # the one reading work for both. #1014's rule: one reading, not two.
    #
    # `powers` is every ref the character holds, feats included -- see the
    # `ref` atom above -- and `feats_for` takes feats one at a time
    # precisely so a feat can satisfy another taken in the same career.
    if "armour_prof" in node:
        from combat_engine.armour import trains_in

        opened, _shield = armour_opened(list(powers))
        # **Not narrowed by a build option here, and the reason is
        # ORDERING rather than plumbing.** `#1310` asks that this atom read
        # the narrowed line, and it cannot: `spawn` chooses feats at
        # `feats = who.feats or feats_for(...)` and draws build options
        # forty lines **later**, so when this runs the archer option does
        # not exist yet. `Character` carries no options field either.
        #
        # The consequence, stated rather than hidden: an archer marshal can
        # satisfy a feat prerequisite reading *"proficient with
        # chainmail"*, which its own option says it is not. Fixing it means
        # drawing options before feats, which moves the draw for every
        # character in the game -- so it is filed and not smuggled in here.
        best = _heaviest(" ".join([who.line.armour or "", *sorted(opened)]))
        return trains_in(best, str(node["armour_prof"]).lower())
    # `ClassLine.shield` is already 0, 1 or 2 -- see `Gear.shield`, which
    # records the kind and not merely whether -- so a printed *"heavy
    # shields"* is a comparison and not a lookup. The feat half goes through
    # `max` the same way `spawn` does it.
    if "shield_prof" in node:
        try:
            want = int(node["shield_prof"])
        except (TypeError, ValueError):
            return False
        _opened, opened_shield = armour_opened(list(powers))
        # Unnarrowed, for the reason the atom above gives at length.
        return max(int(getattr(who.line, "shield", 0) or 0),
                   opened_shield) >= want
    # **One named weapon, by REF.** `weapon_prof` above matches a group, a
    # category or a slug, and a slug is the printed **name** -- which may
    # not enter a tracked file, so a term naming one weapon cannot be
    # paired through it. The ref can: `ClassLine.weapons` holds `Weapon`
    # objects and every one carries its own.
    #
    # Reached only through a `term` atom. The eight that use it are
    # superior weapons whose prerequisite is *"proficiency with <that
    # weapon>"*, and a feat granting the proficiency is the ordinary way
    # to meet it -- which `armour_opened`'s shape does for armour and
    # nothing yet does for a weapon, so this reads the class line only and
    # says so. #1537.
    if "weapon" in node:
        want_ref = str(node["weapon"]).strip()
        # **The chassis line AND what a feat opened up**, composed the way
        # the `armour_prof` atom composes its two sources -- and here that
        # is not belt-and-braces, it is the only source that answers.
        # Measured: **no class line carries any of the eight** superior
        # weapons these terms name, so reading the line alone would have
        # been a code path with no effect, which `#1447` paid for once
        # already. `proficiency()` reads each held feat's own
        # `proficiency=` header.
        #
        # **And a chosen OPTION, which is the THIRD reader to have missed
        # this list.** `#718` fixed it for a class feature's sub-option and
        # `#1538` for `spawn`'s `from_options`; this one still asked only
        # about headers. `f178` draws its weapon from `BUILD_OPTIONS`
        # (`#1749`) rather than naming one, so with the draw recorded as
        # `option:f178:wNNNN` in the hand this atom answered **False** --
        # measured, against `True` for the bare ref -- and the twenty feats
        # whose prerequisite names a superior weapon stayed undealable for
        # a character that had genuinely earned one.
        #
        # `option_value` and not a split: both halves of the key carry
        # their own colons, which is the trap this file records four times.
        chosen = [v for v in map(option_value, powers) if v]
        return any(
            getattr(w, "ref", "") == want_ref
            for w in [*who.line.weapons,
                      *proficiency([*powers, *chosen])]
        )
    if "weapon_prof" in node:
        wanted = node["weapon_prof"].lower()
        # **The BANDS, because `line.weapons` is not the proficiency set.**
        # `#1730`. `_arms`' own docstring says what that field is -- *"one
        # representative weapon per proficiency line rather than the whole
        # list: a character holds one thing"* -- so 26 class lines hold 58
        # weapon refs between them against a table of 121, and two hold no
        # weapon at all. Asking them what a class is *allowed* to hold is
        # the wrong question, and it answered False for most of the table:
        #
        #     printed word    classes True on the exemplars    on the line
        #     quarterstaff                 0                       24
        #     spear                        0                       23
        #     mace                         9                       23
        #     axe                          0                        9
        #
        # Eleven of fifteen measured words answered True for **zero** of
        # the 26 classes, and 33 of the 41 feats carrying this atom could
        # be dealt to nobody. The sharpest case: a wizard's printed line is
        # *"Dagger, quarterstaff"* and it answered False for both.
        #
        # `ClassLine.bands` is the printed line parsed into bands and
        # `Gear.proficient_with` already decides coverage against
        # `Weapon`'s own columns, honouring Camille's `#436` ruling that a
        # band stays a band. So this is the existing reader asked the
        # existing question; `#285` drew exactly this distinction and fixed
        # it for the *bonus* reader, and this one was not moved with it.
        named = _weapons_called(wanted)
        if named:
            # A throwaway `Gear` so the one coverage reader is used rather
            # than a second copy of its three shapes -- which is the drift
            # `_bands`' own note is about.
            probe = Gear(bands=who.line.bands)
            if any(probe.proficient_with(arm) for arm in named):
                return True
            # **And what a FEAT opened up**, which is how the `weapon` atom
            # beside this one composes its two sources and is not
            # belt-and-braces here either. A *superior* weapon is in no
            # class's bands by design -- the page sells it for a feat --
            # so 13 of the 41 feats on this atom name one and are
            # correctly unreachable until that feat is held. Reading the
            # bands alone left them unreachable for ever, which is the
            # same fault one layer in.
            opened = {a.ref for a in proficiency(list(powers))}
            if opened & {a.ref for a in named}:
                return True
        # **The exemplar read is KEPT as the fallback**, for a printed word
        # that names no weapon in the table at all -- *"superior weapon"*,
        # *"light thrown weapon"*, *"melee light blade"* are among the 41
        # and resolve to no `w` ref. So this is strictly more permissive
        # than before and never less, which is the safe direction for an
        # atom that was refusing feats the page grants.
        return any(
            # `slug`, not the ref -- see `Weapon.slug`. The ref is the
            # compendium id now and un-slugging it would match nothing. #339.
            wanted in (w.group, w.category, w.slug.replace("-", " "))
            for w in who.line.weapons
        )
    # **The power source**, which 300 feat prerequisites ask about.
    # Camille's call on `#1094`, option C.
    #
    # `class.power` since the same issue -- *arcane*, *martial*, *divine*,
    # *primal*, *psionic*, *shadow*. `#1094`'s body said this data
    # *"exists nowhere"* and the reason it looked that way is a column
    # collision: `class.source` has always been populated and holds the
    # **book**. One column in one SELECT, not a hand-written table.
    #
    # Derivable from `cls` alone, which is what makes it safe to answer
    # here: `choices._legal_feats` is memoised on a key that already holds
    # `cls`, so this cannot give two answers for one key.
    if "source" in node:
        return str(node["source"]).strip().lower() == power_source(who.cls)
    # **The role, which is `source`'s twin in every respect** -- one
    # column, derivable from `cls` alone, so it cannot give two answers
    # for one memo key. Reached only through a `term` atom today, because
    # the compendium prints *"controller role"* as a prerequisite **term**
    # rather than as a role field. #1537.
    if "role" in node:
        return str(node["role"]).strip().lower() == class_role(who.cls)
    # **`build` names a CHASSIS, not a leg**, which is worth saying
    # because the word points the other way. Measured over every prereq
    # tree in the database: the atom appears **four** times -- `f3583`
    # weaponmaster, `f3585` arcanist, `f3589` templar, `f3616`
    # executioner -- and all four are a chassis of the class named beside
    # them and none is a leg of it. So this reads `Character.chassis`.
    #
    # It answered **False for all four** until now: `meets` had no branch
    # for the atom at all, so four declared, unmarked heroic feats were
    # dealt to nobody and nothing said so. #1537.
    if "build" in node:
        return (str(node["build"]).strip().lower()
                == (who.chassis or "").strip().lower())
    # **`leg` is the build LEG, where `build` above is the chassis**, and
    # the two are different choices: one class in this tree declares
    # three chassis and six legs, and they do not line up.
    # `Character.build` holds
    # the leg, which is the field name the rest of `chargen` uses, so the
    # atom is spelled for the thing rather than for the field.
    #
    # Not an atom the importer produces -- no prereq tree carries one. It
    # exists for `TERM_MEANS`, where three printed terms name a class and
    # one of its legs together. #1537.
    if "leg" in node:
        return (str(node["leg"]).strip().lower()
                == (who.build or "").strip().lower())
    # **The race's printed size.** `RaceLine.size` is a `Size`, and the
    # atom's value is the enum's own word -- compared as a string so a
    # term table never has to import the enum.
    #
    # A character with no race answers False rather than defaulting to
    # medium: *"you must be Small"* is a real narrowing and guessing it
    # would deal a feat to somebody whose size nothing recorded.
    # **Which beast companion this character has, by `comp:` ref.**
    # `#1541`, and it is the atom 23 printed terms want: eleven name an
    # animal outright and twelve name the class feature with one or two
    # animals in brackets.
    #
    # **Read off the DEALT option first and the leg second**, which is the
    # whole point of the issue: the leg hard-codes one ref, so pairing a
    # term to the leg would hand a feat printed for one animal to a ranger
    # that chose another, and the issue's own "did NOT do" section is a
    # warning about exactly that. `line_options` carries the pre-feat draw
    # -- `choices._legal_feats` sets it -- so by the time a prerequisite is
    # asked the choice already exists.
    #
    # The leg remains the fallback for a hand-built `Character` that names
    # no options, which is every caller that did not draw: `""` for a
    # character with no companion at all, and False is then the answer
    # rather than a guess.
    if "companion" in node:
        return str(node["companion"]) == beast_of(who)
    if "size" in node:
        line = RACES.get(who.race)
        return line is not None and str(line.size.value).strip().lower() == \
            str(node["size"]).strip().lower()
    # **Which class the character multiclassed into**, or any at all with
    # `"*"`. Reached only through a `term` atom: the compendium prints
    # *"any multiclass fighter feat"* as a prerequisite **term** and there
    # is no multiclass field for it to be an atom of.
    #
    # `multiclass_from` is the reader and needs no new data -- a character
    # multiclasses by taking the feat and `feat.category` already says
    # which class. `powers` is the whole hand, feats included, and
    # `feats_for` takes feats one at a time precisely so a multiclass feat
    # taken earlier in a career satisfies a later one. #1537.
    if "multiclass" in node:
        took = multiclass_from(powers)
        want = str(node["multiclass"]).strip().lower()
        return bool(took) if want == "*" else took == want
    # **Paragon multiclassing, which nothing records, so this is False and
    # says why.** `#1679`. A character paragon-multiclasses *instead of*
    # taking a paragon path at 11th level, and chargen models neither: no
    # paragon path is in `game.db` at all (`#563`) and `Character` carries
    # no field for the choice.
    #
    # So this is **not** `multiclass` with a different word. Holding a
    # multiclass feat is the condition above and it is satisfiable today;
    # this one cannot be, and reading the 15 terms as the other atom would
    # hand 15 paragon-tier feats to level-1 characters -- they are all
    # declared `level=1` and nothing downstream reads that.
    #
    # Written as its own atom rather than left unmapped so that the
    # protection is a **stated** False instead of a term nobody listed:
    # the previous state was indistinguishable from an oversight, and
    # `#1537`'s slice list was about to read these as ordinary multiclass
    # terms. The right trigger to revisit is the paragon tier landing.
    if "paragon_multiclass" in node:
        return False
    # **A prerequisite TERM, which is an alias for a node this function
    # can already read.** `prereq_term` holds 247 of them with a `kind`
    # apiece and no machine-readable referent, so the pairing is
    # hand-written in `TERM_MEANS` -- one entry per term, refs only, for
    # `OPTION_PACT`'s reasons.
    #
    # **Unlisted terms still answer False**, which is the whole design:
    # 286 heroic feats are dealt to nobody on this atom and admitting it
    # unconditionally would deal every one of them to characters that do
    # not qualify. A wrongly dealt feat fires its clauses. So this grows
    # a kind at a time, each slice with its own negative control. #1537.
    if "trait" in node:
        # One leg of a race's "choose one". Nobody said: it is not ruled out.
        took = manifest_said(who)
        return not took or f"manifest:{who.race}:{node['trait']}" in took
    if "term" in node:
        stands_for = TERM_MEANS.get(str(node["term"]))
        return meets(stands_for, who, powers) if stands_for else False
    # **A trained skill, on the set that is DERIVABLE and not on the pool
    # picks.** `#1113`, and the narrowing is deliberate and measured.
    #
    # The set is class-granted (`class_skill.granted = 1`) plus the one
    # racial trait that trains a skill **outright** -- measured, and not
    # the three `_trained_skills` names: `r3` and `r7` both *choose* one,
    # which needs a stream. That is the **non-circular** reading
    # `#1113` argued for, minus the explicit request, and the minus is
    # forced by where this function is called from:
    #
    # * `choices._legal_feats` builds its own
    #   `Character(cls=, level=, build=, race=)` with **no `skills=`**, so
    #   `who.skills` is empty on that path whatever the caller pinned;
    # * and it is memoised on `(cls, level, leg_name, race, taken)`. A
    #   reader that consulted `who.skills` would make the pool depend on
    #   something absent from the key, which is the order-dependent cache
    #   bug where the first caller's answer freezes for the process.
    #
    # Granted-plus-race depends only on `cls` and `race`, both in that
    # key, so it is answerable without touching the cache.
    #
    # **What that reaches, measured: 39 of the 87 feats**, on six skills
    # -- arcana, dungeoneering, nature, religion, stealth, thievery. The
    # other 48 ask for skills no class is *given* (intimidate alone is 18)
    # and so need the pool picks, which needs them computed before the
    # feats are dealt and threaded into `legal_feats`. That is the book's
    # own step order and it is `#1113`'s remaining half.
    #
    # A feat-trained skill deliberately does **not** count toward another
    # feat's prerequisite: `meets` is asked *while* feats are being chosen,
    # so reading them would be circular, and the book puts skills at step
    # 4, before feats, for that reason.
    if "skill" in node:
        # **A pinned character answers off its own training.** `#1113`.
        #
        # `who.skills` is the union a previous deal produced -- granted,
        # pool picks, race and feat-granted -- so for a campaign party or
        # the advisor this is the real answer and reaches the 67 feats the
        # granted set cannot. `choices.legal_feats` carries it into the
        # cache key, which is what makes reading it here safe.
        #
        # Empty is the **dealer's** path and keeps the old answer exactly: a
        # character mid-build does not know its pool picks yet, so the
        # derivable half is all there is. The remaining half of `#1113` is
        # the draw-order change that would give the dealer them too, and it
        # is not free -- see the issue.
        wanted = str(node["skill"]).strip().lower()
        if who.skills:
            return wanted in {s.strip().lower() for s in who.skills}
        return wanted in given_skills(who.cls, who.race)
    # **Worship, as a ref and as a domain.** `#454`, and both read through
    # `domains_of` so Camille's eventual *"mapping from domain to prereq"*
    # is a change of atom rather than of reader.
    #
    # 54 clauses name a god and 34 name a domain, measured -- so the second
    # is not a refinement of the first, it is a third of the family.
    if "deity" in node:
        return bool(who.worships) and who.worships == node["deity"]
    if "deity_domain" in node:
        return str(node["deity_domain"]).strip().lower() in domains_of(
            who.worships)
    # **term: still answered False, and it is now `#1160` and nothing
    # else.** This said *"586 feats ... `#1094`/`#1044` carry what each kind
    # would need"* and both halves were wrong:
    #
    # * **both issues are closed.** `#1094` fixed `source` and `skill` --
    #   the two atoms that were in this same state -- and `term` stayed
    #   behind, so the sentence sent a reader to two dead issues. The
    #   in-code variant of the stale-pointer problem the root `CLAUDE.md`
    #   opens with, and exactly as hard to notice.
    # * **586 is not the count.** Measured: **392 feats** carry a `term`
    #   atom, 430 atoms, 230 distinct values, and **0** are satisfied for
    #   any of ten classes.
    #
    # Failing closed is still right, and the docstring above says why. The
    # work is an ETL one rather than a `chargen` one: every value is a `q…`
    # glossary ref -- a printed *phrase* and not a structured fact -- so it
    # wants the treatment `#279` gave the Glossary. A handful name a thing
    # the engine already holds -- one is a racial trait, by ref, and would
    # resolve mechanically -- and most of the rest carry only a
    # description, which is prose.
    #
    # **No example quoted here, deliberately.** The first draft of this
    # note gave the resolvable one as a phrase to make the point concrete,
    # and the phrase *is* that trait's printed name: `hooks/commit-msg`
    # refused the commit and HEAD did not move. Describe the shape and cite
    # the ref -- the same correction this tree's own notes record twice, in
    # the paragraphs that explain the rule.
    return False


@cache
def _all_deities() -> tuple[str, ...]:
    """Every deity ref, sorted. `#454`.

    Sorted so a seed picks the same one every time -- the ordering a
    database returns is not a promise, and `_trained_skills` records the
    same reasoning about its own pool.
    """
    from combat_engine.db import game

    try:
        return tuple(sorted(
            r["ref"] for r in game().execute("SELECT ref FROM deity")))
    except Exception:
        return ()


def deal_second_race(rng: Random, race: str, cls: str, build: Build) -> tuple[str, str]:
    """The other race of an `r47` and which of its powers, or two blanks.

    **The power comes out of the same stream**, after the race: it is the
    second half of one printed decision, `f3568`'s *"if that race has more than
    one racial power, choose one"*.
    """
    if not DEAL_RACES or race != SECOND_RACE_FROM:
        return "", ""
    drew = deal_race(rng, cls, build, other_than=race)
    return drew, RACES[drew].one_power(rng) if drew in RACES else ""


def deal_deity(rng: Random, cls: str = "") -> str:
    """Pick a deity for a character that names none. `#454`.

    Uniform over every god who isn't evil (#2345): a paladin's or an invoker's
    page wants an alignment that matches, and nothing here says a dealt hero is
    evil. A player may still pick one who is. **Which** god a
    character follows is campaign flavour, and Camille's ruling put that
    half in campaign data -- *"Deities are campaign specific and should go
    in the graphrag for a campaign."* What the mechanics need is only that
    a character **has** one, so 194 worship prerequisites become answerable
    either way.

    `cls` is taken and deliberately unused: no class's page narrows the
    gods any further. Named in the signature so the one place to add it
    later is obvious, and said here so the next reader does not take its
    absence for an oversight.
    """
    pool = [g for g in _all_deities() if "evil" not in alignment_of(g)]
    return rng.choice(pool) if pool else ""


@cache
def alignment_of(deity: str) -> str:
    """`good`, `lawful good`, `unaligned`, `evil` or `chaotic evil`. #2345."""
    from combat_engine.db import game

    row = game().execute("SELECT alignment FROM deity WHERE ref = ?", (deity,)).fetchone()
    return str(row["alignment"] or "") if row is not None else ""


#: Deal a background, like `DEAL_DEITY`. Separate so the two can be
#: measured apart -- a background grants a **skill bonus**, so turning it
#: on moves every character's skill numbers where a deity moves only which
#: prerequisites are answerable.
DEAL_BACKGROUND = True

#: What the printed background benefit is worth, and which one of the four
#: this takes. PHB2 p178, verbatim:
#:
#: > *"Regardless of how many background elements you use, when you create
#: > a character you can (with your DM's consent) select **one** of the
#: > following background benefits:*
#: > * *Gain a +2 bonus to checks with a skill associated with your
#: >   background.*
#: > * *Add a skill associated with your background to your class's skills
#: >   list before you choose your trained skills.*
#: > * *Choose one language connected to your background [...]*
#: > * *If you are using a campaign setting that offers regional benefits
#: >   [...] gain a regional benefit."*
#:
#: **The +2, and the choice is Camille's ruling on `#456`** -- *"If they
#: give skill bonuses, then they are eventually consumed in skill
#: challenges."*
#:
#: It is also the only one of the four this project can take cleanly. The
#: second has an ordering in its own sentence -- *"before you choose your
#: trained skills"* -- so it widens the pool the trained-skill draw reads
#: and would have to land ahead of that draw. A language has no combat or
#: challenge meaning. A regional benefit needs a campaign setting, and
#: `general` is this project's default, so there is nothing to grant.
BACKGROUND_BONUS = 2


@cache
def _background_pool() -> tuple[tuple[str, tuple[str, ...]], ...]:
    """Backgrounds a character with no setting may be **dealt**, with skills.

    A player picks from `background_picks`, which has them all. #2419.

    Camille's ruling on `#456` is *"drawn at random from **valid options
    for the character**"*, and three filters are what "valid" can honestly
    mean off this table:

    ```
    general = 1           not tied to a published setting -- 516
    skills != '[]'        names at least one engine skill -- 711
    kind != 'Racial'      209 of the 511 that pass both
    ```

    **The racial exclusion is the one that needs saying.** A racial
    background belongs to one race, and `background` has **no race
    column** -- so there is no way to tell whether a given one is valid
    for a given character. Dealing them anyway would hand a dwarf an
    elf's history, so they are out until the table can say. That leaves
    **302**.

    `kind` is NULL on 123 of the 302 and they are kept: a missing category
    is the importer not classifying the page, not a claim that the
    background is race-specific.
    """
    import json as _json

    from combat_engine import db as _db

    got: list[tuple[str, tuple[str, ...]]] = []
    for row in _db.game().execute(
            "SELECT ref, skills FROM background"
            " WHERE general = 1 AND skills IS NOT NULL AND skills != '[]'"
            " AND (kind IS NULL OR kind != 'Racial') ORDER BY ref"):
        try:
            skills = tuple(_json.loads(row["skills"]) or ())
        except Exception:
            continue
        if skills:
            got.append((row["ref"], skills))
    return tuple(got)


@cache
def background_picks() -> dict[str, tuple[str, ...]]:
    """Every background a player may look at, with the skills it lists. #2419.

    All 817: the ones of a setting, the ones of a race, and the few that list
    no skill the engine has. `background_lacks` says which a hero may have.
    """
    import json as _json

    from combat_engine import db as _db

    return {
        row["ref"]: tuple(_json.loads(row["skills"] or "[]"))
        for row in _db.game().execute("SELECT ref, skills FROM background ORDER BY id")
    }


@cache
def _background_needs() -> dict[str, dict]:
    """Who may take each, for those that say. #2421.

    Empty on a table built before the column was.
    """
    import json as _json

    from combat_engine import db as _db

    table = _db.game()
    if "prereq" not in {row[1] for row in table.execute("PRAGMA table_info(background)")}:
        return {}
    return {
        row["ref"]: _json.loads(row["prereq"]) for row in table.execute(
            "SELECT ref, prereq FROM background WHERE prereq IS NOT NULL")
    }


def background_lacks(ref: str, who: Character) -> tuple[str, ...]:
    """What this hero is missing for a background; empty when it may be theirs.

    Any of `race`, `class`, `source`, `deity` and `feat`. The words for it are the
    page's own line, `prerequisite` in the localisation. For a pick or a deal:
    a hero who already has one keeps it, whatever this says. #2421.
    """
    wants = _background_needs().get(ref, {}).get("all", ())
    missing = []
    for node in wants:
        if not meets(node, who, list(who.feats)):
            kind = next(iter(node.get("any", (node,))[0]))
            missing.append("feat" if kind == "ref" else kind)
    return tuple(missing)


def deal_background(rng: Random, who: Character | None = None) -> str:
    """Pick a background for a character that has none. `#1078`.

    Uniform over `_background_pool`, which is the honest default for the
    same reason `deal_deity` is: **which** history a character has is
    campaign flavour, and what the mechanics need is that it has one so
    the skill bonus exists to be consumed in a challenge.

    Ordered by ref inside the pool, so the same seed deals the same
    background twice.

    `who` is the hero it is for. One they may not have is drawn again, so a
    seed that dealt a fitting one deals it still. #2421.
    """
    pool = _background_pool()
    if not pool:
        return ""
    ref = rng.choice(pool)[0]
    while who is not None and background_lacks(ref, who):
        ref = rng.choice(pool)[0]
    return ref


def background_skills(ref: str) -> tuple[str, ...]:
    """The skills a background's page lists, any one of which gets the +2."""
    return background_picks().get(ref, ())


def background_gift(ref: str, pinned: Iterable[str] = ()) -> tuple[str, str]:
    """Which of the book's gifts a background gives, and the skill it is about.

    One of three, the player's pick, kept in `pinned`. #1762, #2419.

    * `background:<ref>:<skill>`: `("bonus", skill)`, +2 to it.
    * `background:<ref>:learn:<skill>`: `("learn", skill)`, on the class's list
      before the trained skills are picked.
    * `background:<ref>:language`: `("language", "")`. Which one is kept with the
      hero's other languages.

    Nobody asked is the +2, on the first skill printed: reproducible, and it
    needs no scoring. A page with languages and no skill gives the language, and
    `("", "")` is for one with neither.
    """
    from .languages import TONGUES

    skills = background_skills(ref)
    for said in pinned:
        if said == f"background:{ref}:language" and ref in TONGUES:
            return "language", ""
        if said.startswith(f"background:{ref}:"):
            _, _, *how, skill = said.split(":")
            if skill in skills:
                return "learn" if how == ["learn"] else "bonus", skill
    return ("bonus", skills[0]) if skills else ("language" if ref in TONGUES else "", "")


def background_skill(ref: str, pinned: Iterable[str] = ()) -> str:
    """The skill the background's +2 lands on, or `""`."""
    gift, skill = background_gift(ref, pinned)
    return skill if gift == "bonus" else ""


def background_learned(ref: str, pinned: Iterable[str] = ()) -> tuple[str, ...]:
    """The skills the background puts on the class's list: picked, and printed."""
    gift, skill = background_gift(ref, pinned)
    return (*((skill,) if gift == "learn" else ()), *background_benefit(ref).learns)


def background_benefit(ref: str) -> Benefit:
    """What the page's own "Benefit:" gives, and what of it does not work yet."""
    return BENEFITS.get(ref) or Benefit()


def background_learnable(ref: str, cls: str, chassis: str = "") -> tuple[str, ...]:
    """The skills it could add: those the class does not have on its list yet."""
    has = {r["skill"] for r in _skill_rows(cls.strip().lower(), chassis)}
    return tuple(s for s in background_skills(ref) if s not in has)


@cache
def domains_of(deity: str) -> frozenset[str]:
    """The domains this deity carries, lower-cased. `#454`.

    Off `deity.domains`, which the importer already fills as a JSON list on
    every one of the 134 rows -- so the domain half of the worship
    prerequisites needs no new import at all. That is the measurement
    behind Camille's *"the most mechanical portion is their domains"*.

    Empty for a character who worships nobody, and for a ref the table does
    not carry: a prerequisite then matches nothing rather than raising,
    which is the direction every other atom in `meets` takes.
    """
    if not deity:
        return frozenset()
    import json

    from combat_engine.db import game

    try:
        row = game().execute(
            "SELECT domains FROM deity WHERE ref = ?", (deity,)).fetchone()
    except Exception:
        return frozenset()
    if row is None:
        return frozenset()
    return frozenset(str(w).strip().lower()
                     for w in json.loads(row["domains"] or "[]"))


#: What a printed prerequisite **term** stands for, as a node `meets`
#: already reads.
#:
#: `prereq_term` holds 247 terms with a `kind` apiece and **no
#: machine-readable referent** -- the printed name is the only thing that
#: says which race or which role a given `qN` is, and a name may not enter
#: a tracked file. So the pairing is hand-written here, refs and system
#: words only, exactly as `OPTION_PACT` and `feature_alias()` are. A ref
#: is not a name.
#:
#: **Unlisted terms answer False**, which is the design and not a gap:
#: 286 heroic feats are dealt to nobody on this atom (`#1537`), and
#: admitting it unconditionally would deal every one of them to characters
#: that do not qualify. It grows a kind at a time, each slice with its own
#: negative control.
#:
#: **And ~25 of them will never be listed, on Camille's ruling.** Their
#: prerequisite is a *campaign* fact rather than a sheet one -- something
#: that happened to the character in play -- and nothing a sheet carries
#: could answer it. Camille, asked directly on `#1537`:
#:
#: > *"For now refuse them and write down why."*
#:
#: So this is the why, written where the refusal happens rather than only
#: on the issue. The three options were: refuse them (this), admit them
#: (which ignores a printed prerequisite and hands out feats a character
#: has not earned), or give a `Character` a list of campaign facts that
#: the story side writes and this reader consults. The third is the only
#: correct one and is deferred -- 25 feats did not justify starting it,
#: and the ruling says "for now".
#:
#: What that means for a reader of this table: an absent term is **two**
#: different states and they are not distinguished here. Most are a slice
#: nobody has written yet; about 25 are a slice nobody can write until a
#: character can carry what happened to it. Both answer False, which is
#: the honest answer either way -- the difference is only whether the
#: entry is coming.
#:
#: This slice is three kinds, 24 of the 247 terms and 67 of the 453 uses:
#:
#: * **role** -- 4 terms. `class_role` is the reader, derived from `cls`
#:   the way `power_source` is, so there is no table to drift.
#: * **size** -- 3 terms, read off `RaceLine.size`.
#: * **racial** -- 17 terms, each naming a racial **trait**. Every one is
#:   paired by matching the term's printed name against `racial_trait`'s,
#:   and the trait's own `race` column gives the race -- so these are
#:   derived rather than guessed, and the two that several races print
#:   (`q101`, `q126`) come out as a real `any`. The answer is the `race`
#:   atom, **not** hand membership: a racial trait is deliberately not a
#:   declared row -- `features/racial.py`'s charter puts the mechanics on
#:   the sheet -- so asking the hand would be a hard False for ever.
#:
#: **Four `racial` terms are deliberately absent.** `q72`, `q119`, `q228`
#: and `q229` match no trait name: two name a *choice made within* a
#: trait (*"you must have chosen a melee attack power for your
#: dilettante"*), which is a build option rather than a race, and two name
#: a feature whose trait is spelled differently or absent. They stay
#: unlisted and keep failing closed rather than being approximated to the
#: race that has the trait, which would hand a feat to a character who
#: made the other choice.
TERM_MEANS: dict[str, dict[str, Any]] = {
    # -- companion: which beast category the ranger has ------------------
    #
    # **23 terms, and ALL of them name an animal** -- none says merely "an
    # animal companion", which is worth knowing before reading Camille's
    # ruling as a licence to alias them to the leg:
    #
    #   > *"inventing a name for it is fine. Use display name "lizard
    #   > companion" instead of "animal companion" for example. But ensure
    #   > that feats depending on having an animal companion are available
    #   > for every choice."*
    #
    # "Available for every choice" is therefore satisfied by the *draw*
    # existing -- `BUILD_OPTIONS[BEAST_CHOICE]` -- and not by widening a
    # term: a feat printed for a spider is for a ranger with a spider, and
    # the ruling's own example is a per-animal display name. `#1541`.
    #
    # The pairing is one column read away and is exact: the eight core
    # categories are `comp:1`..`comp:8` in printed page order, and the two
    # later ones the terms name are `comp:90` and `comp:91`. `comp:54` is
    # a category no term names.
    #
    # **Two shapes, and the second is an `any`.** Eleven terms name one
    # animal; twelve name the class feature with one or two in brackets,
    # and a two-animal term is `{"any": [...]}` rather than two entries --
    # `meets` has had that structure all along and a printed "bear or
    # wolf" is one term either way.
    "q226": {"companion": "comp:8"},
    "q230": {"companion": "comp:1"},
    "q231": {"companion": "comp:2"},
    "q232": {"companion": "comp:3"},
    "q233": {"companion": "comp:90"},
    "q234": {"companion": "comp:4"},
    "q235": {"companion": "comp:5"},
    "q236": {"companion": "comp:6"},
    "q237": {"companion": "comp:91"},
    "q238": {"companion": "comp:7"},
    "q239": {"companion": "comp:8"},
    "q46": {"any": [{"companion": "comp:1"}, {"companion": "comp:8"}]},
    "q47": {"companion": "comp:1"},
    "q48": {"any": [{"companion": "comp:2"}, {"companion": "comp:4"}]},
    "q49": {"companion": "comp:2"},
    "q50": {"any": [{"companion": "comp:3"}, {"companion": "comp:5"}]},
    "q51": {"companion": "comp:3"},
    "q52": {"companion": "comp:4"},
    "q53": {"companion": "comp:5"},
    "q54": {"any": [{"companion": "comp:6"}, {"companion": "comp:7"}]},
    "q55": {"companion": "comp:6"},
    "q56": {"companion": "comp:7"},
    "q57": {"companion": "comp:8"},
    # -- feature: a class feature named by its printed title -------------
    #
    # **One term, one ref, and it is the only `feature`-kind term left.**
    # `#1537`'s slice list called the remaining kinds *"entries plus a
    # `posed()` branch apiece rather than mechanism"*, and this is the one
    # that really is -- the `ref` atom has existed all along and the
    # pairing is a title read off `class_feature`.
    #
    # **And it is INERT for the draw today, which is worth saying rather
    # than counting as a win.** `q243` gates a *power* (`p15916`) and no
    # feat, and a power draw goes through `_gate_met`, whose
    # `_READABLE_ATOMS` is `{"skill", "race"}` -- so a `term` leaf is
    # **waived** there. Both directions are correct through `meets`
    # itself: True with `cf:assassin-executioner-f12` in the hand and
    # False without. What this buys is that the mapping is exact when a
    # strict reader asks, not a row that starts being dealt.
    "q243": {"ref": "cf:assassin-executioner-f12"},
    # -- role: the class's printed role ----------------------------------
    "q73": {"role": "controller"},
    "q77": {"role": "defender"},
    "q128": {"role": "leader"},
    "q203": {"role": "striker"},
    # -- size: the race's printed size -----------------------------------
    "q143": {"size": "medium"},
    "q200": {"size": "small"},
    "q201": {"size": "small"},
    # -- `other`, which is 94 terms and is where the shapes vary ----------
    # Read for `#1537` rather than guessed at. These are the ones the
    # atoms above already answer; what is NOT here is listed on that
    # issue with the reason, and the two biggest are `q227` (25 uses --
    # a mark nothing in this tree records, which `#1537` names) and a
    # count over a category rather than one named thing.
    #
    # **`q197` is the single biggest term in the whole table at 19
    # uses**, and it is a race family: the printed word is one race's
    # second word and two races carry it, so the alias is a real `any`.
    "q197": {"any": [{"race": "r27"}, {"race": "r30"}]},
    # A role, which `class_role` answers -- *"any defender"* and *"any
    # defender class"* are the same claim spelled twice.
    "q14": {"role": "defender"},
    "q15": {"role": "defender"},
    # The size atom, on its one `other`-kind user.
    "q199": {"size": "small"},
    # A race AND a class, which is two atoms in one node -- the shape
    # `meets` used to answer on the first key alone, fixed above.
    "q113": {"all": [{"race": "r5"}, {"class": "ranger"}]},
    "q114": {"all": [{"race": "r5"}, {"class": "rogue"}]},
    "q117": {"all": [{"race": "r7"}, {"class": "fighter"}]},
    "q118": {"all": [{"race": "r7"}, {"class": "warlord"}]},
    "q89": {"all": [{"race": "r16"}, {"class": "ranger"}]},
    "q90": {"all": [{"race": "r16"}, {"class": "rogue"}]},
    # Either grade of shield, which is "at least the lighter one" and so
    # is `shield_prof`'s `>=`. `Gear.shield` records the grade and not
    # merely whether, so 1 is the lighter and 2 the heavier.
    "q195": {"shield_prof": 1},
    # A class and one of its **legs**. `build` is a chassis, so the leg
    # goes through the `leg` atom instead, keyed on the words
    # `chargen.BUILDS` already uses for that class.
    "q206": {"all": [{"class": "swordmage"}, {"leg": "assault"}]},
    "q207": {"all": [{"class": "swordmage"}, {"leg": "shielding"}]},
    # One class's first leg, the one `#1533` and `#1535` are both about.
    "q222": {"all": [{"class": "sorcerer"}, {"leg": "wild"}]},
    # ---- terms naming a CLASS FEATURE every chassis of the class has --
    #
    # **`{"class": ...}` and not a list of refs**, which is a judgement
    # and was checked per class rather than assumed. Each of these names
    # a feature that exists on **every** chassis of its class under a
    # different ref, so a character of the class has one by construction
    # and a ref list would have to enumerate the forks and be re-counted
    # whenever a chassis lands:
    #
    #   the monk's flurry   5 refs, one per `cf:monk-f0` arm
    #   the fighter's       3, and the weaponmaster's is itself a fork
    #                       arm (one-handed / two-handed)
    #   the wizard's book   3, one per chassis
    #
    # 25 feats between them, which is the largest answerable slice left
    # on `#1537` -- the monk term alone is used by 15.
    "q107": {"class": "monk"},
    "q108": {"class": "monk"},
    "q103": {"class": "fighter"},
    "q202": {"class": "wizard"},
    # ---- terms naming one POWER, by ref ------------------------------
    #
    # The `ref` atom answers "does this character hold that row", which
    # is what each of these terms says. Three are the artificer's
    # `cf:artificer-f2` options and one is the cleric's channelled row --
    # `f1089`'s own body gates on it, which is how the ref was confirmed
    # rather than matched on a name alone.
    "q69": {"ref": "p146"},
    "q196": {"ref": "p10187"},
    "q75": {"ref": "p4128"},
    "q193": {"ref": "p7635"},
    # ---- a feature printed on several chassis but not all of them ----
    #
    # Here a ref list IS right, and the difference from the four above is
    # the point: these are printed on *some* chassis, so `{"class": ...}`
    # would deal the feat to a character the card excludes. Both levels
    # of each are listed because the heroic one is the level-3 rung and
    # the paragon one is level 13.
    "q124": {"any": [{"ref": "cf:rogue-thief-f6"},
                     {"ref": "cf:rogue-thief-f12"}]},
    "q125": {"any": [{"ref": "cf:fighter-knight-f6"},
                     {"ref": "cf:fighter-knight-f13"},
                     {"ref": "cf:fighter-slayer-f3"},
                     {"ref": "cf:fighter-slayer-f8"},
                     {"ref": "cf:ranger-scout-f4"}]},
    # -- one `other` term that is plainly a race --------------------------
    # **`q60` is kind `other` and is a race**, which is worth one line
    # because it shows what that bucket holds. It did not match a race
    # name outright: the term is one word and the race's printed name is
    # two, so the pairing is a containment and exactly one race matches
    # it. Checked both directions -- the other race carrying the same
    # second word is named by the `{"race": "r68"}` branch sitting beside
    # this term in `f3788`'s own `any`, so the card reads "either of the
    # two" and now does.
    "q60": {"race": "r67"},
    # "Training in chosen skill": trained in any will do, and the feat's own question
    # offers no other. #2448.
    "q215": {"any": [{"skill": s} for s in sorted(SKILLS)]},
    # -- proficiency: one named weapon, by ref ----------------------------
    # Each of these prints *"proficiency with <weapon>"* for one superior
    # weapon, and each resolves to exactly one `weapon` row. Paired by
    # **ref** and not by slug: a slug is the printed name.
    #
    # **Six of the fourteen `proficiency` terms are NOT here**, and they
    # are a different question rather than an oversight: *"any heavy
    # blade that has the high crit property"*, *"any nonspear polearm"*,
    # *"any one-handed hammer"* and two more are predicates over a group
    # **and** a property, which neither this atom nor `weapon_prof`
    # expresses -- `weapon_prof` matches one word against group, category
    # or slug.
    "q184": {"weapon": "w3711"},
    "q185": {"weapon": "w3716"},
    "q186": {"weapon": "w3719"},
    "q187": {"weapon": "w3658"},
    "q188": {"weapon": "w3720"},
    "q189": {"weapon": "w3721"},
    "q190": {"weapon": "w3739"},
    "q191": {"weapon": "w3623"},
    # -- multiclass: which class the character multiclassed into ----------
    # *"Any multiclass fighter feat"*, which `multiclass_from` answers off
    # `feat.category` with no new data. Every one of these pairs by
    # containment against the 26 printed class names and exactly one class
    # matches each.
    #
    # **`"*"` for the three that name no class** -- *"any class-specific
    # multiclass feat"* -- which is the printed sentence rather than an
    # approximation: it asks that the character multiclassed, not into
    # what. `q10`, `q11` and `q7` are a *fourth* shape and are **absent**:
    # their printed text is *"any class-specific multiclass feat for a
    # class that ..."*, a narrowing on the class's own properties that
    # neither this atom nor any other can read, and admitting them as
    # `"*"` would widen the card.
    "q17": {"multiclass": "avenger"},
    "q18": {"multiclass": "bard"},
    "q19": {"multiclass": "battlemind"},
    "q20": {"multiclass": "cleric"},
    "q21": {"multiclass": "fighter"},
    "q22": {"multiclass": "invoker"},
    "q23": {"multiclass": "monk"},
    "q24": {"multiclass": "paladin"},
    "q25": {"multiclass": "psion"},
    "q26": {"multiclass": "ranger"},
    "q27": {"multiclass": "rogue"},
    "q28": {"multiclass": "sorcerer"},
    "q29": {"multiclass": "swordmage"},
    "q30": {"multiclass": "warlock"},
    "q31": {"multiclass": "warlord"},
    "q32": {"multiclass": "wizard"},
    "q9": {"multiclass": "*"},
    # -- paragon multiclassing, which is a DIFFERENT condition ------------
    # **Fifteen terms, one per class, and mapping them onto `multiclass`
    # would be wrong twice.** `#1679`.
    #
    # Wrong *mechanic*: paragon multiclassing is what a character takes
    # instead of a paragon path at 11th level. Holding a multiclass feat
    # is a different fact, and that is the one `multiclass_from(powers)`
    # answers off `feat.category`.
    #
    # Wrong *tier*: the 15 feats that name these terms are all declared
    # `level=1`, and nothing downstream reads a declared feat's level --
    # `choices._legal_feats` asks `meets` and never `REGISTRY[ref].level`,
    # measured -- so a level-1 character would be offered them.
    #
    # Listed here rather than left unmapped so the gap has a **reason**
    # instead of an absence: `#1537`'s slice list reads the unread
    # `multiclass` terms as table entries against an existing reader, and
    # these are the ones that must not be.
    "q162": {"paragon_multiclass": "bard"},
    "q163": {"paragon_multiclass": "battlemind"},
    "q164": {"paragon_multiclass": "cleric"},
    "q165": {"paragon_multiclass": "fighter"},
    "q166": {"paragon_multiclass": "paladin"},
    "q167": {"paragon_multiclass": "ranger"},
    "q168": {"paragon_multiclass": "rogue"},
    "q169": {"paragon_multiclass": "sorcerer"},
    "q170": {"paragon_multiclass": "swordmage"},
    "q171": {"paragon_multiclass": "warlock"},
    "q172": {"paragon_multiclass": "warlord"},
    "q173": {"paragon_multiclass": "wizard"},
    "q174": {"paragon_multiclass": "avenger"},
    "q175": {"paragon_multiclass": "invoker"},
    "q176": {"paragon_multiclass": "assassin"},
    # -- racial: the races that print the named trait ---------------------
    # Paired off `racial_trait.race`, one line per term, with the trait
    # ref in the comment so the pairing is checkable without a name.
    "q38": {"race": "r67"},                      # rt:r67-t0
    "q40": {"race": "r35"},                      # rt:r35-t1
    "q59": {"race": "r8"},                       # rt:r8-t0
    "q65": {"race": "r68"},                      # rt:r68-t3
    "q74": {"race": "r49"},                      # rt:r49-t0
    "q78": {"race": "r6"},                       # rt:r6-t3
    "q88": {"race": "r1"},                       # rt:r1-t1
    "q99": {"race": "r24"},                      # rt:r24-t0
    "q101": {"any": [{"race": "r3"},             # rt:r3-t3
                     {"race": "r4"},             # rt:r4-t2
                     {"race": "r16"}]},          # rt:r16-t0
    "q111": {"race": "r6"},                      # rt:r6-t1
    "q112": {"race": "r36"},                     # rt:r36-t1
    "q126": {"any": [{"race": "r67"},            # rt:r67-t1
                     {"race": "r68"}]},          # rt:r68-t0
    "q130": {"race": "r16"},                     # rt:r16-t1
    "q152": {"race": "r44"},                     # rt:r44-t2
    "q192": {"race": "r69"},                     # rt:r69-t1
    "q198": {"race": "r18"},                     # rt:r18-t3
    "q211": {"race": "r49"},                     # rt:r49-t4
    # -- deity: the god the character worships, by ref -------------------
    #
    # **One term, and it is the only one of five candidate slices that
    # survived a dealer check.** `#1537` lists several kinds as cheap
    # table work. Four of them resolve perfectly and then answer False
    # for ever, each for a different reason:
    #
    #   background   11 of 11 resolve; 0 of 11 are in `_background_pool`,
    #                which filters `general = 1`, and all 11 are
    #                setting-specific
    #   class option  9 `rt:r33-sN` resolve to one power each; the racial
    #                power never enters the hand -- 0 of 20 `dealt_hand`
    #                calls carried one, which this dict's own `racial`
    #                note already warned of
    #   theme        10 resolve by name; chargen deals no theme at all
    #                (#1282), so a theme term cannot be True
    #   power         5 resolve to a single ref; 2 are racial powers and
    #                so dead the same way, and `p463`/`p13506` are in 0
    #                of 960 and 0 of 480 hands at every heroic level
    #
    # So: **ask the dealer before writing the entry.** A referent
    # resolving says what a term means, never that anything can hold it.
    #
    # `q149` passes that check. `deal_deity` reaches 119 distinct refs
    # over 300 draws x 3 classes and `x1_32` is among them, and
    # `who.worships` is a real field the `deity` atom already reads.
    #
    # It unblocks `f597`, whose gate also wants one of four class-feature
    # refs -- so the hand has to carry one. Measured through `meets`:
    #
    #   right god + the feature    False -> True
    #   other god + the feature    False        control
    #   no god    + the feature    False        control
    #   right god, no feature      False        control
    #
    # **Paired on a name prefix, which is the weak link and is said
    # out loud.** The printed term is one word and the `deity` row's name
    # is two; there was exactly one candidate in 134 rows. Every other
    # entry in this dict is paired structurally, so this is the one to
    # re-check if `f597` ever looks wrong.
    # -- #1537's second slice: ten terms, every one dealer-checked -------
    #
    # **Each was asked of the dealer before it was written**, which is the
    # rule the `deity` note above records after four of five candidate
    # slices *"resolved perfectly and then answered False for ever"*. Every
    # entry below answers True for at least one character the dealer can
    # make, and False for a control.
    #
    # **`cf:` features by REF, found through the localisation rather than a
    # name search.** `class_feature` has no name column -- the names are in
    # `localization/` -- so the pairing is a printed-name lookup there and
    # the ref is what lands here.
    "q67": {"ref": "p1589"},        # the cleric's level-0 channel row
    "q68": {"ref": "p1746"},        # the paladin's
    # **`q71` is the druid-sentinel's own attack and reaches exactly that
    # chassis**, which is what print says. Measured:
    #
    #     chassis sentinel   p13506 in hand   True    meets  True
    #     chassis guardian                    False          False
    #     no chassis                          False          False
    #     a wizard                            False          False
    #
    # **And the first version of this note said the opposite, which is
    # worth keeping.** It read *"a plain druid holds it too -- 80 of 80
    # hands"*, written off a probe that passed no `who_chassis`; the hand
    # it measured was a sentinel's for another reason and the claim did not
    # survive being asked again with the chassis varied. The dealer check
    # below is what caught it, by failing on the one case the note had got
    # wrong -- which is the whole reason this dict's `deity` note demands
    # one.
    #
    # So the `q149` note's *"`p13506` is in 0 of 480 hands"* is right about
    # a druid with no chassis and wrong only about a sentinel, and I had
    # "corrected" it on the strength of the bad probe.
    "q71": {"ref": "p13506"},
    # **A racial power rather than the trait**, because a trait never
    # enters the hand -- this dict's own `racial` note says so and it is
    # still true: a dealt `r7` character carries no `rt:` ref at all,
    # measured. So `q119` pairs on the RACE, which every human has
    # unless it took the other leg of its choice. #1614.
    "q119": {"all": [{"race": "r7"}, {"trait": "rt:r7-t4"}]},
    "q72": {"race": "r67"},         # p16654, an r67 racial power
    # -- themes, via each theme's own level-0 row -------------------------
    #
    # **Ten terms, 32 feat uses, and no new atom.** `#1537` recorded these
    # as blocked on `#1282`, which has landed: `Character.theme` holds the
    # `x7_` ref and `loadout(theme=)` hands over that theme's rows,
    # filtered on each row's own printed level.
    #
    # So a theme term is answerable through the `ref` atom already here,
    # and the referent is the theme's **level-0 row** -- the one thing
    # every character with that theme holds at every level, since the
    # filter is `row.level <= level`. Measured: all ten themes carry
    # exactly one level-0 row and none of the ten is marked.
    #
    # Proved end to end before being written, positive and negative:
    #
    #     loadout("fighter", 1, theme="x7_642")   p11749 in hand   True
    #     loadout("fighter", 1)                                    False
    #     meets({"ref": "p11749"}, with the theme)                 True
    #     meets({"ref": "p11749"}, without it)                     False
    #
    # **Resolved longest-name-first, which is not a formality here.** Two
    # of the ten (`q153`, `q178`) matched two themes on a plain substring
    # test, and in both cases the second theme's printed name sits
    # *inside* the first's -- the same trap `_weapon_list` and
    # `build._creature_reprints` both carry a note about. Longest-first
    # gives `x7_658` and `x7_661`, and the one-word themes those shorter
    # matches named are different themes entirely.
    #
    # **What this does NOT do**, said here because the count invites the
    # wrong reading: it does not make 32 feats dealable today.
    # `choices._legal_feats` builds its own `Character` with no `theme=`
    # and is memoised on a key that does not include one, so on the
    # dealing path these answer False exactly as an unlisted term does.
    # What changes is that the atom is now *correct* for any caller that
    # passes a theme -- the campaign, once `#1740` deals one -- where
    # before it was false by omission. A reader checking the dealer and
    # finding no movement is seeing the right answer, not a dead entry.
    "q44": {"ref": "p11749"},
    "q91": {"ref": "p11778"},
    "q96": {"ref": "p11804"},
    "q109": {"ref": "p11868"},
    "q153": {"ref": "p12244"},
    "q178": {"ref": "p12258"},
    "q212": {"ref": "p12315"},
    "q219": {"ref": "p12338"},
    "q221": {"ref": "p12360"},
    "q223": {"ref": "p12375"},
    # -- a named power, where the term names ONE row --------------------
    #
    # **One entry of ten, and the other nine are three different
    # problems.** `#1537`'s `power` kind holds ten unmapped terms over 29
    # uses, and only this one survives the test `TERM_MEANS`' own `deity`
    # note demands: a referent that resolves to a single ref **and** that
    # a dealt character actually holds. Measured through
    # `_dealt_holding`'s search:
    #
    #     q244  p5032   druid, bare        <- this entry, 8 uses
    #     q63   p7249   None               a paladin level-2 power; no
    #     q246  p463    None               chassis of 40 seeds deals
    #                                      either, so both would answer
    #                                      False for ever
    #     q241  p2473   not a class: r16   a RACIAL power -- below
    #     q245  p1449   not a class: r3
    #
    # The remaining five name a **category** of power rather than one --
    # a usage, a keyword, a source -- and this issue's own history says
    # what happens if those are written as a ref: widening the same shape
    # once bought 4 right swaps for 14 wrong, because a category word
    # resolves to a class. They want a keyword/usage atom, not this one.
    "q244": {"ref": "p5032"},
    # **And the two racial ones go through `race`, not `ref`**, for the
    # reason the `racial` note above already records: a trait never
    # enters the hand, so a dealt character carries no such ref at all
    # and a `ref` entry here would resolve and then answer False for
    # ever. `q119` and `q72` are listed this way for the same reason.
    # Both proved positive and negative -- True as that race, False as
    # `r2`.
    "q241": {"race": "r16"},        # p2473, an r16 racial power
    "q245": {"race": "r3"},         # p1449, an r3 racial power
    # -- backgrounds, each a region the page names ----------------------
    #
    # **Eleven terms, 24 heroic feats, and all eleven resolve to exactly
    # one row.** `#1537`. Each term's printed phrase is a region plus one
    # of `regional background`, `regional benefit` or `background`;
    # stripping that suffix and matching the remainder against the
    # `background` table's 817 names gives a single **exact** hit apiece.
    #
    # **Exact, not longest-prefix**, and that is not a formality:
    # `q145`'s region also prefixes a second background's name, so a
    # `startswith` test resolves it two ways. The themes block above hit
    # that trap twice, and `_weapon_list` and `build._creature_reprints`
    # both carry a note about it.
    #
    # Each verified three ways rather than one: the named background
    # True, a DIFFERENT background False, and no background False, 11 of
    # 11. The atom needs no separate plant, because `meets` answers False
    # for any atom it does not know -- so eleven Trues can only mean the
    # branch ran.
    "q209": {"background": "x6_272"},
    "q224": {"background": "x6_276"},
    "q4": {"background": "x6_2"},
    "q123": {"background": "x6_17"},
    "q145": {"background": "x6_20"},
    "q3": {"background": "x6_251"},
    "q5": {"background": "x6_3"},
    "q94": {"background": "x6_12"},
    "q217": {"background": "x6_26"},
    "q147": {"background": "x6_245"},
    "q208": {"background": "x6_248"},
    # -- source and class, where a printed word names a whole family -----
    "q36": {"source": "shadow"},
    # **The psionic-augmentation split, and `PSIONIC` is the right list
    # rather than `power_source == "psionic"`.** The monk's rows carry the
    # psionic keyword and a monk has **no points to spend** -- this file's
    # own `PSIONIC` note -- so the printed term *"a class that has the
    # psionic augmentation class feature"* is the three with a pool and
    # not the four with the source.
    "q11": {"any": [{"multiclass": c} for c in PSIONIC]},
    "q7": {"any": [{"multiclass": c} for c in PSIONIC]},
    "q10": {"any": [{"multiclass": c} for c in CLASSES if c not in PSIONIC]},
    "q8": {"any": [{"class": c} for c in CLASSES if c not in PSIONIC]},
    "q149": {"deity": "x1_32"},
    #
    # **`q150` is deliberately absent and is not a mapping gap.** Its god
    # appears in exactly one other place in the whole localisation -- an
    # item's flavour text -- and in **no** row of the 134-row `deity`
    # table. So the referent was never imported and no entry here could
    # reach it. That is `defect=` territory, not a pairing.
}


@cache


def class_role(cls: str) -> str:
    """Which role a class plays -- *controller*, *defender*, *leader*,
    *striker* -- or `""`. The twin of `power_source` below, and the same
    argument: one column in one SELECT rather than a hand-written table
    that drifts from the import.

    Off `class.role`, which the compendium populates for all 25. Matched
    case-insensitively against `Character.cls`, which is a slug where the
    table's key is the printed word -- `#339`'s reason, and the same
    lookup `power_source` does.

    An unknown class answers `""`, which matches no prerequisite rather
    than raising: a monster has no entry here and is not meant to. #1537.
    """
    from combat_engine.db import game

    want = (cls or "").strip().lower()
    if not want:
        return ""
    for row in game().execute("SELECT name, role FROM class"):
        if (row["name"] or "").strip().lower() == want:
            return (row["role"] or "").strip().lower()
    return ""


def power_source(cls: str) -> str:
    """Which power source a class draws on, or `""`. `#1094`.

    Off `class.power`, which is the compendium's `Class.Power` -- **not**
    `class.source`, which is the book citation and is the collision that
    made this data look absent.

    Matched case-insensitively for the same `#339` reason `_trained_skills`
    gives: `Character.cls` is a slug and the table's key is the printed
    word. An unknown class answers `""`, which matches no prerequisite
    rather than raising -- a monster has no entry here and is not meant to.
    """
    from combat_engine.db import game

    want = (cls or "").strip().lower()
    if not want:
        return ""
    for row in game().execute("SELECT name, power FROM class"):
        if (row["name"] or "").strip().lower() == want:
            return (row["power"] or "").strip().lower()
    return ""


@cache
def given_skills(cls: str, race: str = "", chassis: str = "") -> frozenset[str]:
    """The skills this class and race are **given**, never the pool picks.

    The derivable half of `_trained_skills`, split out because `meets`
    needs exactly this half and cannot have the other -- see the `skill`
    branch of `meets` for why the pool picks are out of reach there.

    Lower-cased on both sides, like every other class lookup here.

    **Not a second copy of `_trained_skills`' granted branch**: that
    function calls this one, so the two cannot drift. Measured over the 25
    dealt classes: 17 of them are given at least one skill, and six
    distinct skills are given by some class.
    """
    from combat_engine.db import game

    want = (cls or "").strip().lower()
    out: set[str] = set()
    if chassis:
        out |= {r["skill"].lower() for r in _skill_rows(cls, chassis) if r["granted"]}
    elif want:
        for row in game().execute(
                "SELECT class, skill FROM class_skill WHERE granted = 1"):
            if (row["class"] or "").strip().lower() == want:
                out.add((row["skill"] or "").strip().lower())
    out |= {s.lower() for s in _race_skills(race)}
    return frozenset(out)


def skill_pool(cls: str, chassis: str = "", learned: Iterable[str] = ()
               ) -> tuple[tuple[str, ...], int]:
    """The skills this class may **choose** between, and how many it takes.

    The other half of `given_skills`, and it exists for the same reason:
    a caller that has to *ask* needs the pool and the count, and both are
    computed inside `_trained_skills` where nothing outside can see them.

    `#793`'s remaining skills item is exactly this -- the `Character.skills`
    docstring already says what the question layer must do, *"ask for
    `skill_choices` picks, add what the class and race grant, pin the
    union"*, and `story/maker.py` could not do the first half.

    Off the same rows `class_training` reads, so a kind with a list of its
    own offers that one. #2086.

    Returns the pool **sorted and with the granted skills removed**, which
    is the set `rng.sample` is taken from, so a caller offering it offers
    exactly the dealer's options in the dealer's order.

    `learned` is what a background put on the list. #2419.
    """
    from combat_engine.db import game

    db = game()
    want = (cls or "").strip().lower()
    rows = _skill_rows(want, chassis)
    if not rows:
        return (), 0
    row = db.execute(
        "SELECT skill_choices FROM class WHERE lower(name) = ?", (want,)
    ).fetchone()
    picks = int((row["skill_choices"] if row else 0) or 0)
    given = {r["skill"] for r in rows if r["granted"]}
    pool = sorted(({r["skill"] for r in rows if not r["granted"]} | set(learned)) - given)
    return tuple(pool), picks


#: Sub-choices a row's card asks the player to make **when it is taken**,
#: by ref, in the order the card prints them.
#:
#: Hand-written, one entry per row, like every other table here: the card
#: says which options there are and no column records it, so there is
#: nothing to derive this from. `_build_options` deals the **first** one,
#: which is what the rows named on #758 were already assuming in prose --
#: so filling this in records the choice without moving a single number,
#: and the recorded value is what a row reads instead of guessing.
#:
#: Only the one family so far, deliberately. #758 asks for the key and the
#: dealer to prove themselves on one kind before the other twelve proxies
#: are switched over, because each switch changes what a character does.
#: **What a build option takes off its own class line**, keyed by the whole
#: `option:<parent>:<value>` string and giving the `ClassLine` fields to
#: rewrite.
#:
#: `cf:warlord-marshal-f0`'s archer option is the only entry and the only
#: row in the corpus printing *"you lose proficiency with"* -- chainmail
#: and light shields. The warlord's printed line is `armour="chain"`,
#: `shield=1`, and `ClassLine.armour` is the **heaviest** word rather than
#: a list, so taking chainmail away is `armour="hide"`: `trains_in` then
#: answers yes to cloth, leather and hide and no to chain, which is the
#: printed sentence.
#:
#: **A narrowing of the CLASS GRANT, not a subtraction from the total**, and
#: that distinction is the whole of `#1310`. Camille, asked directly,
#: 2026-11-15:
#:
#:     "warlord armor proficiency is maybe the wrong approach. For example,
#:     if you take this optionn, then later take a feat to gain that armor
#:     proficiency, the option doesn't *remove* it again. It just modifies
#:     the armor proficiency granted by the class."
#:
#: So this is applied to `line` **before** `armour_opened` widens it, and a
#: feat taken later simply wins -- `_heaviest` and `max` are both
#: monotonic, so nothing has to special-case the re-acquisition. The
#: subtraction this replaced would have left an archer who took a chainmail
#: feat at level 4 *still* unable to wear chainmail, which no printed line
#: says.
NARROWS_LINE: dict[str, dict[str, object]] = {
    "option:cf:warlord-marshal-f0:archer": {"armour": "hide", "shield": 0},
}


#: **The implement a build option's specialty is about**, keyed the same
#: way `NARROWS_LINE` is. Camille's ruling on `#1718`, asked which class
#: lines should carry the three implements no line carried:
#:
#: > *"Give it the one its specialty changes."*
#:
#: `cf:wizard-arcanist-f0` is implement mastery -- *"You specialize in the
#: use of one kind of implement to gain additional abilities when you
#: wield it"* -- so a wizard that took the tome mastery carries a tome.
#: Which implement each sub-option is about is read off its **printed
#: name**, not guessed: two are orb masteries, two are tome, one staff,
#: one wand.
#:
#: That is what makes the 18 tome items dealable. Before it,
#: `_fits_base('["tome"]', ...)` was False for every implement every class
#: line carried at every leg, so `treasure` could never pick one and its
#: `if not pool: continue` skipped the slot in silence.
#:
#: **A widening, where `NARROWS_LINE` is a narrowing**, and kept in its own
#: table for that reason: one rewrites the class's printed grant downward
#: and this adds what a specialty implies. Mixing them would blur which
#: direction an entry travels, and `#1310`'s whole content is that the
#: direction matters.
#:
#: `w:ki-focus` is still carried by no line. It is a monk implement and no
#: wizard mastery names it, so it is a second measurement rather than part
#: of this ruling -- `#1718` says the shape is three implements wide and
#: this closes two of the three.
SPECIALTY_IMPLEMENT: dict[str, str] = {
    "option:cf:wizard-arcanist-f0:cf:wizard-arcanist-f0s0": "w:orb",
    "option:cf:wizard-arcanist-f0:cf:wizard-arcanist-f0s1": "w:orb",
    "option:cf:wizard-arcanist-f0:cf:wizard-arcanist-f0s2": "w:staff",
    "option:cf:wizard-arcanist-f0:cf:wizard-arcanist-f0s3": "w:tome",
    "option:cf:wizard-arcanist-f0:cf:wizard-arcanist-f0s4": "w:tome",
    "option:cf:wizard-arcanist-f0:cf:wizard-arcanist-f0s5": "w:wand",
}


def _specialty_of(took_options: Iterable[str]) -> str:
    """The implement ref a character's build options specialise in. `#1718`."""
    want = ""
    for opt in sorted(took_options):
        want = SPECIALTY_IMPLEMENT.get(opt, want)
    return want


def specialised_arms(carried: list[Weapon],
                     took_options: Iterable[str]) -> list[Weapon]:
    """The loadout with the implement its specialty names. `#1718`.

    **Applied to the carried list and NOT to the `ClassLine`**, which the
    first attempt got wrong and the measurement caught: `carried` is built
    from `build.weapons or line.weapons` about 180 lines before
    `took_options` is drawn, so rewriting the line afterwards changed
    nothing a character ends up holding. Measured -- a wizard that drew
    the tome mastery still carried `w:orb` at four seeds.

    That ordering is deliberate and documented elsewhere in `spawn`
    (*"`took_options` is drawn a hundred lines below"*), so the fix is to
    act where the answer is known rather than to move the draw.

    **Replaces the implement rather than joining it**, because a specialty
    is a choice of *one kind*: a wizard specialising in the tome wields a
    tome, and leaving the chassis's orb beside it would hand it two and
    let `treasure` pick either. Weapons that are not implements are
    untouched -- which matters for the hexblade shape, where a pact blade
    is appended *beside* an implement and must not be swept up.

    Returns the list unchanged when no option names one, which is every
    character but a wizard.
    """
    want = ""
    for opt in sorted(took_options):
        want = SPECIALTY_IMPLEMENT.get(opt, want)
    if not want:
        return carried
    arm = IMPLEMENTS.get(want)
    if arm is None:
        return carried
    return [*(w for w in carried if w.group != "implement"), replace(arm)]


def narrowed_line(line: ClassLine, took_options: Iterable[str]) -> ClassLine:
    """The class line as this character's build options leave it. `#1310`.

    Applied where `line` is read and **before** any feat widens it, which
    is what makes a later feat granting the same proficiency win: both
    widenings are monotonic (`_heaviest`, `max`), so a narrowed grant plus
    a feat's grant is the feat's.

    Returns the line unchanged when no option narrows it, which is every
    character but a marshal who drew `"archer"` -- so this costs one dict
    lookup per option held and changes nothing for anybody else.
    """
    fields: dict[str, object] = {}
    for opt in sorted(took_options):
        fields.update(NARROWS_LINE.get(opt, {}))
    return replace(line, **fields) if fields else line


def _dailies_of(cls: str, keyword: str, ceiling: int) -> tuple[str, ...]:
    """Every daily attack power of one class, keyword and level ceiling.

    The pool two tomes draw from: *"this tome contains two wizard daily
    cold powers. Both powers must be of a level equal to or lower than
    that of the tome. Choose these powers when you acquire the tome;
    they cannot be changed later."*

    **The keyword is a WORD, not a `Keyword` member**, which is the one
    thing this signature could get wrong cheaply: `chargen` imports no
    `Keyword` at module level and adding one for a dict literal would
    pull the enum in for two entries. The word is matched against each
    row's own `Keyword.value`, lower-cased.

    **A function in `BUILD_OPTIONS` rather than a literal**, because the
    set is the registry's and `chargen` cannot read content at module
    level -- the import cycle `_build_options` already works around by
    importing inside itself. Called once per draw, which is once per
    character.

    Sorted, so the same seed draws the same pair twice.
    """
    # Imported for the side effect, the way `loadout` does it: this is
    # what registers the rows, and without it the pool is empty and the
    # tome contains nothing. Measured -- both pools came back `()`.
    import combat_engine.content
    from combat_engine.engine.dsl import REGISTRY

    return tuple(sorted(
        p.ref for p in REGISTRY.values()
        if p.cls == cls
        and str(getattr(p.usage, "value", p.usage)).lower() == "daily"
        and p.attack is not None
        and keyword in {
            str(getattr(k, "value", k)).lower() for k in (p.keywords or ())
        }
        and not p.ref.endswith("b")      # a card's second half is no power of its own
        and 0 < (p.level or 0) <= ceiling
    ))


#: The two tomes' pools, by the item row that reads them back.
#:
#: The ceiling is the tome's own `base_level` -- 3 and 2 -- which is the
#: printed *"a level equal to or lower than that of the tome"*. Both
#: scale (`scaling: 1`), so a higher-plus copy of the same tome is a
#: higher-level item and would widen this; the base level is what the
#: engine deals and is the honest floor.
#:
#: **The cold pool holds ONE power at that ceiling and the card deals
#: two.** `deal_build_options` caps the draw at the list, so the tome
#: contains one -- weaker than print rather than stronger, which is the
#: direction this tree asks for, and it is the import's shortfall rather
#: than this table's: wizard dailies land at levels 1, 5 and 9, so a
#: level-3 ceiling admits only the level-1 ones and the import holds a
#: single cold daily among them.
def _copy_level(block: str, held: Iterable[str], least: int) -> int:
    """The level of the copy in hand, which goes up with its bonus. #2521."""
    said = f"level:{block}:"
    return max((int(h[len(said):]) for h in held if h.startswith(said)), default=least)


def item_facts(kit: Iterable[Any], knows: Iterable[str] = ()) -> set[str]:
    """What an item's choice may hang on, for `options_for`'s `held`: the powers and feats
    its owner has, and the level of each copy. `kit` is `Magic`, or the same as a dict."""
    from combat_engine.db import game

    out = set(knows)
    for one in kit:
        ref, plus, blocks = (one["ref"], one["plus"], one["powers"]) if isinstance(
            one, dict) else (one.ref, one.plus, one.powers)
        if not (asks := item_asks(blocks)):
            continue
        row = game().execute("SELECT level FROM item_step WHERE ref = ? AND plus = ?",
                             (ref, plus)).fetchone()
        if row is not None:
            out |= {f"level:{block}:{row['level']}" for block in asks}
    return out


def _bound_vestige_pool(held: frozenset[str]) -> tuple[str, ...]:
    """The daily powers in this hand that grant a vestige. `i2345x1`.

    Imported at call time, for the reason `options_for`'s note gives:
    `chargen` cannot read `content` at module level without reopening the
    import cycle.

    Sorted, so the same hand offers the same order twice -- an unordered
    pool would make the recorded pick depend on set iteration, which a
    replay fixture notices and nothing else does.
    """
    from combat_engine.content.features.warlock import _GRANTED_VESTIGES

    return tuple(sorted(set(held) & set(_GRANTED_VESTIGES)))


#: One feature that asks two questions, so the second has a word of its own.
#: `_build_options` asks it of whoever holds the feature. #1923.
SECOND_PRAYER = "cf:cleric-templar-f0+"

#: Every cantrip a wizard may pick.
CANTRIPS = ("p1217", "p1225", "p1227", "p1930", "p12731",
            "p13970", "p13971", "p15851", "p16272", "p16273")

BUILD_OPTIONS: dict[
    str,
    tuple[str, ...]
    | Callable[[], tuple[str, ...]]
    # **And a one-argument form**, handed this character's hand --
    # `options_for`'s `held`. A pool that is a filter over the hand
    # cannot be a tuple or an argument-less function.
    | Callable[[frozenset[str]], tuple[str, ...]],
] = {
    # **An item's choice made when it is acquired, not per use.**
    # `i2775x1` prints "when this item is <bequeathed>, choose angel,
    # demon, devil, dragon, or giant", and the chosen kind is then what
    # `p146` may be aimed at. Written as a `c.choose` inside the power's
    # body first, which let the holder pick whichever kind was standing in
    # front of them -- strictly stronger than a choice fixed at
    # acquisition, and the kind of "both halves individually legal"
    # over-generosity nothing reports.
    #
    # The values are **kind words rather than refs**, which this dict
    # allows: `deal_build_options` picks from the tuple and nothing
    # resolves a value to a row. `_eligible`'s sub-option guard reads only
    # `cf:...s<N>` shapes, so a word cannot collide with it.
    "i2775x1": ("angel", "demon", "devil", "dragon", "giant"),
    # **"A single weapon of your choice", drawn from the SUPERIOR table**
    # and not from every weapon printed. `#1749`, on Camille's ruling:
    # *"f178 let's you get proficiency in any weapon."*
    #
    # The page does say any weapon, and the pool is narrower on purpose:
    # a class line already carries its own simple and military arms, so a
    # draw landing on one of those grants a permission the character has
    # and the feat does nothing. **Superior is the only category no
    # printed class line carries** -- measured, over every class and every
    # leg -- so it is exactly the set of choices that are not a no-op.
    # That is a derivation from the printed categories rather than a
    # house rule: nothing here overrides a number a page states.
    #
    # It is also what makes `#1749`'s 20 prerequisite feats reachable at
    # all, since each names a superior weapon and no other route opens
    # one. `proficiency` picks this up at its `SUPERIOR.get(ref) or
    # PRINTED.get(ref)` branch, which already exists for `f1960` and
    # `f2624` -- a `wNNNN` option value cannot collide with a feat ref.
    #
    # **Not scored, and that is a real limit.** `choices.py` reads a
    # feat's `proficiency=` HEADER to price `better_weapon`
    # and `weapon_no_better`, and a `BUILD_OPTIONS` pick is not a header --
    # so taking this feat is priced as though it opened nothing. `#1749`
    # carries the measurement.
    "f178": lambda: tuple(sorted(_of_category("superior"))),
    # **The ranger's beast category, as `comp:` refs.** `#1541`, on
    # Camille's ruling *"inventing a name for it is fine"* -- there is no
    # printed key to hang this on, because no ranger class feature names a
    # `comp:` ref and the category is one printed choice **with** the
    # fighting style. `BEAST_CHOICE` is the invented key and this is the
    # pool.
    #
    # A CALLABLE because the pool is a column read -- `companion.kind` --
    # so a twelfth printed category appears here the moment it is
    # imported. The alternative the issue weighed was a hand-written list
    # of eight, which goes stale silently.
    #
    # **This is what makes the other ten animals exist at all.** Before
    # it, `Build("companion", ..., companion="comp:1")` hard-coded one and
    # every dealt ranger had the same beast -- 116 hit points and 2d12 at
    # level 10 where the wolf has 94 and 2d8, so the choice is not
    # cosmetic. `beast_of` reads the draw and the leg is the
    # fallback.
    BEAST_CHOICE: _companion_options,
    # **The 21 class features whose sub-options nothing offered**, added for
    # `#1427`. Each is a fork a character really takes -- the rows are
    # declared and unmarked -- and 166 written, unmarked heroic feats print
    # a prerequisite naming one. With no entry here no `option:` was ever
    # drawn for them, so every one of those feats was refused by
    # `choices.legal_feats` and reported finished by every other gate.
    #
    # **This used to list only the sub-options that are declared, and that
    # was wrong in both directions.** The note here said a fork with no row
    # was "a content gap rather than this one and is not papered over by
    # naming a ref nothing registers". But an option value is never
    # resolved to a row -- `chosen_options` hands back strings and the
    # prerequisite is a plain membership test -- so the value is a record
    # of **what the character chose**, not a claim that a row implements
    # it. Thirteen of these forks are arms of a feature the parent row
    # lays itself, on `features/primal_divine.py`'s stated reasoning:
    # declaring a second row for one would stack a duplicate untyped
    # bonus. A character on that leg really does have the arm, so leaving
    # the ref out made 29 written feats unreachable for a prerequisite the
    # character met.
    #
    # Every printed arm is listed now, and `OPTION_PACT` is what makes
    # that safe: for a leg-keyed fork the leg picks the arm and no draw
    # happens, so an arm with no row reaches only the character whose leg
    # is that arm.
    #: 2 feat(s) print a prerequisite naming one of these.
    "cf:ardent-f0": (
        "cf:ardent-f0s0",
        "cf:ardent-f0s1",
        "cf:ardent-f0s2",
    ),
    #: 5 feat(s) print a prerequisite naming one of these.
    "cf:artificer-f0": (
        "cf:artificer-f0s0",
        "cf:artificer-f0s1",
    ),
    #: 3 feat(s) print a prerequisite naming one of these.
    "cf:avenger-f1": (
        "cf:avenger-f1s0",
        "cf:avenger-f1s1",
        "cf:avenger-f1s2",
    ),
    #: 7 feat(s) print a prerequisite naming one of these.
    "cf:barbarian-f1": (
        "cf:barbarian-f1s0",
        "cf:barbarian-f1s1",
        "cf:barbarian-f1s2",
        "cf:barbarian-f1s3",
    ),
    #: 3 feat(s) print a prerequisite naming one of these.
    "cf:bard-f1": (
        "cf:bard-f1s0",
        "cf:bard-f1s1",
        "cf:bard-f1s2",
    ),
    #: 2 feat(s) print a prerequisite naming one of these.
    "cf:battlemind-f2": (
        "cf:battlemind-f2s0",
        "cf:battlemind-f2s1",
        "cf:battlemind-f2s2",
        "cf:battlemind-f2s3",
    ),
    #: 1 feat(s) print a prerequisite naming one of these.
    "cf:druid-f1": (
        "cf:druid-f1s0",
        "cf:druid-f1s1",
        "cf:druid-f1s2",
        "cf:druid-f1s3",
    ),
    #: 8 feat(s) print a prerequisite naming one of these.
    "cf:fighter-weaponmaster-f3": (
        "cf:fighter-weaponmaster-f3s0",
        "cf:fighter-weaponmaster-f3s1",
        "cf:fighter-weaponmaster-f3s2",
        "cf:fighter-weaponmaster-f3s3",
        "cf:fighter-weaponmaster-f3s4",
        "cf:fighter-weaponmaster-f3s5",
    ),
    #: 12 feat(s) print a prerequisite naming one of these.
    "cf:invoker-f1": (
        "cf:invoker-f1s0",
        "cf:invoker-f1s1",
        "cf:invoker-f1s2",
    ),
    #: 2 feat(s) print a prerequisite naming one of these.
    "cf:monk-f0": (
        "cf:monk-f0s0",
        "cf:monk-f0s1",
        "cf:monk-f0s2",
        "cf:monk-f0s3",
        "cf:monk-f0s4",
    ),
    #: 1 feat(s) print a prerequisite naming one of these.
    "cf:psion-f0": (
        "cf:psion-f0s0",
        "cf:psion-f0s1",
        "cf:psion-f0s2",
    ),
    #: 26 feat(s) print a prerequisite naming one of these.
    "cf:ranger-f0": (
        "cf:ranger-f0s0",
        "cf:ranger-f0s1",
        "cf:ranger-f0s3",
        "cf:ranger-f0s4",
    ),
    #: 4 feat(s) print a prerequisite naming one of these.
    "cf:rogue-scoundrel-f1": (
        "cf:rogue-scoundrel-f1s0",
        "cf:rogue-scoundrel-f1s1",
        "cf:rogue-scoundrel-f1s2",
        "cf:rogue-scoundrel-f1s3",
    ),
    #: 1 feat(s) print a prerequisite naming one of these.
    "cf:seeker-f1": (
        "cf:seeker-f1s0",
        "cf:seeker-f1s1",
    ),
    #: 12 feat(s) print a prerequisite naming one of these.
    "cf:shaman-f0": (
        "cf:shaman-f0s0",
        "cf:shaman-f0s1",
        "cf:shaman-f0s2",
        "cf:shaman-f0s3",
        "cf:shaman-f0s4",
    ),
    #: 5 feat(s) print a prerequisite naming one of these.
    "cf:sorcerer-f0": (
        "cf:sorcerer-f0s0",
        "cf:sorcerer-f0s1",
        "cf:sorcerer-f0s2",
        "cf:sorcerer-f0s3",
    ),
    #: 1 feat(s) print a prerequisite naming one of these.
    "cf:swordmage-f1": (
        "cf:swordmage-f1s0",
        "cf:swordmage-f1s1",
        "cf:swordmage-f1s2",
    ),
    #: 8 feat(s) print a prerequisite naming one of these.
    "cf:warden-f1": (
        "cf:warden-f1s0",
        "cf:warden-f1s1",
        "cf:warden-f1s2",
        "cf:warden-f1s3",
    ),
    #: 35 feat(s) print a prerequisite naming one of these.
    "cf:warlock-f1": (
        "cf:warlock-f1s0",
        "cf:warlock-f1s1",
        "cf:warlock-f1s2",
        "cf:warlock-f1s3",
        "cf:warlock-f1s4",
        "cf:warlock-f1s5",
        "cf:warlock-f1s6",
    ),
    #: 26 feat(s) print a prerequisite naming one of these.
    "cf:warlord-marshal-f4": (
        "cf:warlord-marshal-f4s0",
        "cf:warlord-marshal-f4s1",
        "cf:warlord-marshal-f4s2",
        "cf:warlord-marshal-f4s3",
        "cf:warlord-marshal-f4s4",
        "cf:warlord-marshal-f4s5",
    ),
    #: 2 feat(s) print a prerequisite naming one of these.
    "cf:wizard-arcanist-f0": (
        "cf:wizard-arcanist-f0s0",
        "cf:wizard-arcanist-f0s1",
        "cf:wizard-arcanist-f0s2",
        "cf:wizard-arcanist-f0s3",
        "cf:wizard-arcanist-f0s4",
        "cf:wizard-arcanist-f0s5",
    ),
    # **The marshal's two independent choices, on Camille's ruling.** Asked
    # on `#1296` -- three options, of which A was "two separate choices: one
    # leader feature, plus archer yes or no" -- and answered:
    #
    #     Camille, #1296: "Do A."
    #
    # The page supports it: `cf:warlord-marshal-f1` and `-f2` each print
    # *"this class feature replaces your cf:warlord-marshal-f3 class
    # feature"*, so the three are one choice, while `-f0` never mentions
    # any of them and takes away armour proficiencies instead -- a second,
    # independent axis. Camille, earlier on the same thread: *"the original
    # was combat leader, and splatbooks gave replacement options"*, which
    # is why `-f3` is first and so is the fixed answer.
    #
    # **All four were firing on every dealt marshal**, which is `#1286`: a
    # marshal held a feature and both of its stated replacements, one of
    # them granting heavy shields while another took light shields away.
    #
    # **Deliberately NOT leg-keyed, and that is the ruling's content.**
    # `-f1` was gated on `c.build("shielding")` and `-f3` yielded to the
    # same leg, which made the leader feature a consequence of the presence
    # choice. "Two separate choices" is the opposite, and a leg mapping
    # would have had to invent one for each of the other five legs -- the
    # page prints no such mapping. So the leg decides a presence and this
    # fork decides a leader, which is what was asked and answered.
    # **A POWER's own printed choice, and the first non-feature entry.**
    # `p1448`'s Special: *"When you create your character, choose Strength,
    # Constitution, or Dexterity as the ability score you use when making
    # attack rolls with this power. You also choose the power's damage
    # type: acid, cold, fire, lightning, or poison."*
    #
    # **Keyed on the power and not on the race**, which is the correction
    # `#1325` came to. The row carried `dropped=("c.race_option(damage_type=)",)`
    # and its docstring argued the gap was that "a race has no leg the way
    # a class does, so there is nowhere to record which option within the
    # race was taken". But the card does not attach the choice to the race
    # at all -- it attaches it to **this power**, at character creation,
    # which is the exact sentence this dict's own docstring quotes as its
    # purpose. No race modelling is needed and none is added.
    #
    # The five printed types, in the printed order, so the fixed answer --
    # the first, with no rng -- is reproducible and is `acid`.
    #
    # **The ability half is NOT here, and cannot be**: this dict holds one
    # tuple per ref, so two independent axes need two keys and there is no
    # second ref to hang one on (the marshal's two axes are two different
    # feature refs). `Attack((STR, CON, DEX))` resolves to whichever the
    # creature is best at, which is a proxy for a recorded choice rather
    # than the choice -- see the row's docstring.
    "p1448": ("acid", "cold", "fire", "lightning", "poison"),
    # **`f1646`'s own choice, from the breath's menu.** Its card prints
    # *"**Choose** a damage type available in the dragon breath `r1`
    # racial power"* -- a separate choice -- where the eight sibling rows
    # print *"the type you chose for your `p1448`"* and want the entry
    # above. With no entry of its own the feat read the breath's, so its
    # `p1448` clause retyped the breath to the type it already dealt: a
    # no-op rather than a wrong answer, and a narrowing left on the table.
    #
    # The same five words as `p1448`, deliberately -- the card says
    # "available in" that power, so the **menu** is the breath's and only
    # the choice is not.
    #
    # Safe for the arms guard: `ladder_row` refuses a sub-option whose
    # parent is a `BUILD_OPTIONS` entry unless the parent is in
    # `ARMS_IN_THE_HAND`, and adding entries for 21 parents once took 8
    # arms to zero hands. `f1646` has **no** `f1646sN` rows, so there is
    # no arm to refuse. #1631.
    "f1646": ("acid", "cold", "fire", "lightning", "poison"),
    "cf:warlord-marshal-f3": (
        "cf:warlord-marshal-f3",
        "cf:warlord-marshal-f1",
        "cf:warlord-marshal-f2",
    ),
    # The second axis. Plain words rather than refs because the question is
    # about the row itself, and `"plain"` leads so the fixed answer -- the
    # resolver's -- leaves a marshal as it is.
    #
    # **Named, not `("no", "yes")`, and the row asks `chosen_options`.**
    # `audit.board` records *both* options for a row it is testing -- its
    # job is to field whatever lets the row be used at all -- and
    # `chosen_option` answers the first of the recorded set in sorted
    # order, which was `"no"`. So the archer clause was silent on the one
    # board that audits it. Asking whether `"archer"` is **among** the
    # recorded options is exact on a real character, where exactly one is
    # recorded, and lets the board pose the clause.
    # The archer gives up the shield, so not beside a power that needs one. #2097.
    "cf:warlord-marshal-f0": lambda held: (
        ("plain",) if any(map(_needs_a_shield, held)) else ("plain", "archer")),
    # **The two tomes, whose options are POWERS drawn from the
    # registry.** Callables rather than literals -- see `_dailies_of`
    # and the note above this dict. Both deal two, which
    # `OPTION_PICKS` carries.
    "i2899x1": lambda held: _dailies_of("wizard", "cold", _copy_level("i2899x1", held, 3)),
    "i2900x1": lambda held: _dailies_of("wizard", "fire", _copy_level("i2900x1", held, 2)),
    # **The three forks that deal TWO.** `OPTION_PICKS` carries the
    # count; these are the sets it draws from. All three print *"you
    # gain two of the following"* and had no entry at all, so the
    # options were never dealt and the rows read nothing.
    "cf:druid-sentinel-f13": tuple(
        f"cf:druid-sentinel-f13s{_i}" for _i in range(5)),
    "cf:ranger-hunter-f20": tuple(
        f"cf:ranger-hunter-f20s{_i}" for _i in range(5)),
    "cf:ranger-scout-f17": tuple(
        f"cf:ranger-scout-f17s{_i}" for _i in range(5)),
    # `cf:warlock-hexblade-f7`'s entry was here and has moved down beside
    # the other warlock forks, where it is narrowed to the hexblade's own
    # six allies. It was `range(9)` -- all nine, the binder's three
    # included -- which is the duplication this key would otherwise have
    # had twice in one literal. `#1268`, `#1264`.
    # **The 37 printed lists the import dropped.** `#1268`: each of
    # these rows prints *"you gain one of the following powers of
    # your choice"* and its spec lists nothing, while the class page
    # prints the list straight after the sentence and every power in
    # it is already imported. Recovered by joining the page's
    # `LEVEL N <CHASSIS> <USAGE> POWER` banner against
    # `combat_engine.levels` on the feature, and refusing wherever
    # the feature count at a level did not match the printed section
    # count -- the sentinel prints two level-1 banners and an earlier
    # pass gave both its features the first list.
    #
    # Options are POWER refs, which `c.grant_row` grants as readily
    # as a feature ref -- `cf:assassin-executioner-f5`'s feats are
    # the existing precedent for a non-feature option.
    "cf:cleric-warpriest-f13": (
        "p12603",
        "p12604",
        "p12605",
    ),
    "cf:cleric-warpriest-f14": (
        "p12607",
        "p665",
        "p945",
    ),
    "cf:cleric-warpriest-f15": (
        "p12609",
        "p12610",
        "p1406",
    ),
    "cf:cleric-warpriest-f16": (
        "p12612",
        "p12613",
        "p652",
    ),
    "cf:cleric-warpriest-f17": (
        "p12615",
        "p12616",
        "p12617",
        "p929",
    ),
    "cf:cleric-warpriest-f18": (
        "p12618",
        "p12619",
        "p12620",
    ),
    "cf:druid-sentinel-f14": (
        "p13507",
        "p13508",
        "p13509",
    ),
    "cf:druid-sentinel-f15": (
        "p13510",
        "p13511",
        "p13512",
    ),
    "cf:druid-sentinel-f16": (
        "p13513",
        "p13514",
        "p13515",
        "p13516",
    ),
    "cf:druid-sentinel-f17": (
        "p13517",
        "p13518",
        "p13519",
    ),
    "cf:druid-sentinel-f18": (
        "p13520",
        "p13521",
        "p13522",
        "p7393",
    ),
    "cf:druid-sentinel-f19": (
        "p13525",
        "p13526",
        "p13527",
    ),
    "cf:druid-sentinel-f20": (
        "p13528",
        "p13529",
        "p9667",
    ),
    "cf:fighter-knight-f23": (
        "p12669",
        "p12670",
        "p12671",
        "p12672",
    ),
    "cf:fighter-knight-f24": (
        "p12673",
        "p12674",
        "p12675",
        "p12676",
    ),
    "cf:fighter-knight-f25": (
        "p12678",
        "p12679",
        "p12680",
        "p12681",
    ),
    "cf:fighter-slayer-f19": (
        "p12671",
        "p12693",
        "p12695",
        "p12696",
    ),
    "cf:fighter-slayer-f20": (
        "p12698",
        "p12699",
        "p12700",
        "p12701",
    ),
    "cf:fighter-slayer-f22": (
        "p12702",
        "p12703",
        "p12704",
        "p12705",
    ),
    "cf:paladin-cavalier-f18": ('p13558', 'p13559'),
    "cf:paladin-cavalier-f19": ('p1279', 'p13560'),
    "cf:paladin-cavalier-f20": ('p13562', 'p13563'),
    "cf:paladin-cavalier-f21": ('p13564', 'p13565'),
    "cf:ranger-hunter-f21": (
        "p13597",
        "p13598",
        "p13599",
    ),
    # **The two aspect lists, and they are not the same list.** Both
    # chassis print a level-1 feature reading *"you gain two of the
    # following powers of your choice"* and then eight stance powers --
    # and the two sets overlap in five and differ in three each, so one
    # shared entry would hand a hunter three powers its page does not
    # print. Recovered the way `_printed_pick` describes: the section is
    # bounded by the printed banner and the options are this class's
    # already-imported power names found inside it.
    #
    # Both rows carried `defect=` saying the spec "lists nothing, so
    # there is no set to choose from". The spec lists nothing; the page
    # lists eight. `#1268`'s mistake, twice more, and worse here than
    # there: `defect=` refuses the row, so a level-1 ranger of either
    # chassis had **no aspect at all** and four later rows printing "one
    # additional aspect" had nothing to add to.
    "cf:ranger-hunter-f19": (
        "p13589",
        "p13590",
        "p13591",
        "p13592",
        "p13593",
        "p13594",
        "p13595",
        "p13596",
    ),
    "cf:ranger-scout-f16": (
        "p13589",
        "p13590",
        "p13593",
        "p13594",
        "p13596",
        "p13620",
        "p13621",
        "p13622",
    ),
    # **The mage's eleven recovered lists.** Every one printed *"you add
    # two of the following powers to your spellbook"* or *"you gain
    # two/three of the following powers of your choice"* and then, in the
    # import, nothing -- so all eleven carried `defect=` and a mage was
    # **refused** every ladder rung it has. Not a thin character: no
    # at-will, no cantrip, no daily, no utility, nothing at any level.
    #
    # The page prints each list under an ALL-CAPS banner naming the level
    # and the usage, and each feature's printed NAME names the same two
    # things -- so the pairing is read rather than guessed, which is the
    # third time in this chassis work that the printed name held what the
    # columns did not. Options are this class's already-imported power
    # names found inside the banner's own section, so a boundary read
    # wrongly cannot invent a power; second cards (`p…b`) are excluded,
    # being a card rather than a choice. `#1268`.
    # level 1, daily: 3 printed, 2 taken.
    "cf:wizard-mage-f9": (
        "p12740",
        "p3216",
        "p451",
    ),
    # level 1, encounter: 3 printed, 2 taken.
    "cf:wizard-mage-f10": (
        "p10138",
        "p12739",
        "p159",
    ),
    # level 1, at-will: 6 printed, 2 taken.
    "cf:wizard-mage-f11": (
        "p12732",
        "p12733",
        "p12734",
        "p12735",
        "p12736",
        "p12737",
    ),
    # level 0, cantrip: 5 printed, 3 taken.
    "cf:wizard-mage-f12": (
        "p1217",
        "p1225",
        "p1227",
        "p12731",
        "p1930",
    ),
    # level 2, utility: 4 printed, 2 taken.
    "cf:wizard-mage-f13": (
        "p10143",
        "p1212",
        "p1235",
        "p12742",
    ),
    # level 3, encounter: 3 printed, 2 taken.
    "cf:wizard-mage-f14": (
        "p12743",
        "p1530",
        "p3218",
    ),
    # level 5, daily: 3 printed, 2 taken.
    "cf:wizard-mage-f15": (
        "p12744",
        "p1553",
        "p4074",
    ),
    # level 6, utility: 4 printed, 2 taken.
    "cf:wizard-mage-f16": (
        "p1208",
        "p1229",
        "p2273",
        "p6902",
    ),
    # level 7, encounter: 3 printed, 2 taken.
    "cf:wizard-mage-f17": (
        "p10146",
        "p12745",
        "p251",
    ),
    # level 9, daily: 3 printed, 2 taken.
    "cf:wizard-mage-f18": (
        "p12746",
        "p12748",
        "p191",
    ),
    # level 10, utility: 5 printed, 2 taken.
    "cf:wizard-mage-f19": (
        "p12749",
        "p1543",
        "p2274",
        "p2838",
        "p513",
    ),
    # **Four more lists the page prints and the import dropped**, every
    # one a level-0 family a character is GIVEN rather than drawing: the
    # two fighter stance lists, the thief's tricks and the bladesinger's
    # cantrips. Three of the four carried `defect=` and so were refused
    # outright -- a knight with no stance, a slayer with no stance, a
    # thief with no trick -- and the rows printing *"one additional"*
    # above them had nothing to add to. Recovered exactly as the mage's
    # eleven were. `#1268`.
    # the knight's seven stances.
    "cf:fighter-knight-f22": (
        "p12662",
        "p12663",
        "p12664",
        "p13774",
        "p12665",
        "p12666",
        "p12667",
    ),
    # the slayer's six stances -- two shared with the knight's, four its own.
    "cf:fighter-slayer-f18": (
        "p12662",
        "p12688",
        "p12689",
        "p12690",
        "p12667",
        "p12692",
    ),
    # the thief's nine tricks.
    "cf:rogue-thief-f22": (
        "p12711",
        "p12712",
        "p12713",
        "p12714",
        "p12715",
        "p12716",
        "p12717",
        "p12718",
        "p12719",
    ),
    # the bladesinger's five cantrips -- the same five the mage prints.
    "cf:wizard-bladesinger-f1": (
        "p1217",
        "p1225",
        "p1227",
        "p1930",
        "p12731",
    ),
    # **The bladesinger's three bladespells**, and this one is derived
    # rather than transcribed off a page: the card reads *"you gain three
    # wizard at-will attack powers that have the bladespell keyword"*, and
    # `Keyword.BLADESPELL` matches exactly these six rows -- all
    # `cls="wizard"`, level 0, at-will, attack, none of them marked.
    #
    # The keyword is how the family is **found**, not a facility the draw
    # lacks, which is what `chargen.power_choice(keyword=)` claimed for it.
    # The only keyword machinery `loadout` has is the opposite one: it
    # *excludes* all six from the generic wizard at-will pool, so they
    # reach a bladesinger through this fork and no other way.
    #
    # Listed here rather than derived at runtime because `chargen` must not
    # walk the registry to build its own tables -- and `drivers.bladespells`
    # is the gate that keeps the list honest, asserting it equals the
    # keyword-matching set on every run.
    "cf:wizard-bladesinger-f5": (
        "p14286",
        "p14287",
        "p14288",
        "p14289",
        "p14290",
        "p14291",
    ),
    # **The executioner's six 1st-level poisons.** Its card reads *"you
    # learn the recipes for two 1st-level assassin poisons of your
    # choice"* and listed nothing, so three rungs carried
    # `chargen.poison_recipes()`.
    #
    # The six are ordinary `Consumable` items, imported, and every one of
    # their twelve power blocks is written and unmarked -- so the content
    # was never the gap. Found by asking the compendium's `Item` table
    # for level-1 entries whose text says "assassin poison", which is
    # where the printed list lives; the 19-row `poison` table that
    # `features/executioner.py` named is a different printed set at
    # levels 5 to 25, and that note is corrected.
    "cf:assassin-executioner-f3": (
        "i710",
        "i835",
        "i1483",
        "i1595",
        "i1919",
        "i2955",
    ),
    # **The protector's five attunements.** *"You gain three Primal
    # Attunement powers of your choice"* and the import listed none, so
    # the row carried `chargen.power_choice()` -- a symbol for a facility
    # that would have had to invent a family from a category name. The
    # family is five printed powers, all level 0, all declared and
    # unmarked, listed under the sentence on the chassis's own page.
    "cf:druid-protector-f2": (
        "p15853",
        "p15854",
        "p15855",
        "p15856",
        "p15857",
    ),
    "cf:ranger-hunter-f22": ('p13607', 'p13609'),
    "cf:ranger-hunter-f23": (
        "p13610",
        "p13611",
        "p13612",
    ),
    "cf:ranger-scout-f18": (
        "p13623",
        "p13624",
        "p13625",
    ),
    "cf:ranger-scout-f19": ('p13607', 'p13626'),
    "cf:ranger-scout-f20": (
        "p13610",
        "p13612",
        "p13627",
    ),
    "cf:rogue-thief-f23": (
        "p10169",
        "p1038",
        "p12721",
        "p1395",
    ),
    "cf:rogue-thief-f24": (
        "p10172",
        "p12724",
        "p365",
        "p7399",
    ),
    "cf:rogue-thief-f25": (
        "p12725",
        "p12726",
        "p12727",
        "p1396",
    ),
    "cf:warlock-hexblade-f11": (
        "p13635",
        "p13636",
        "p13637",
    ),
    "cf:warlock-hexblade-f12": (
        "p13638",
        "p13640",
        "p1923",
    ),
    "cf:warlock-hexblade-f13": (
        "p13642b",
        "p13644",
        "p13645",
    ),
    "cf:warlock-hexblade-f14": (
        "p13646",
        "p13648",
        "p2264",
    ),
    "cf:warlock-hexblade-f15": (
        "p13650b",
        "p13652",
        "p13653",
    ),
    "f2743": ("necrotic", "cold"),
    # **Refs rather than printed words, which this table had not held
    # before.** `f2694` says *"choose one of the monk's Flurry of Blows
    # powers"* and there are five; the choice is between **rows**, not
    # between values, and `Cast.chosen_option` hands back whatever string
    # is here -- so `c.grant_row` takes it directly.
    #
    # **A copy of `content.powers.monk.level_0.FLURRIES`, deliberately.**
    # `chargen` cannot import `content` -- content imports chargen, so the
    # edge would be a cycle -- which is the same bind `etl.feat._ARMOUR_RUNG`
    # is in against `armour.LADDER`. Same answer: copy it, and gate the copy.
    # `drivers.build_options_mirror` asserts the two are equal, so a sixth
    # flurry landing in the monk file reddens here rather than being
    # silently unavailable to this feat.
    #
    # Which of the five is a **scoring** question, not a printed one, and
    # `_build_options` below takes the first by design -- see its docstring.
    # `#314` is where choosing well lives.
    # **`f2624`: "one superior implement of your choice", and the pool is
    # the printed table.** The feat may be taken more than once for a
    # different implement each time, so the grant is a *selection* among a
    # category and cannot be a `proficiency=` header tuple -- that is
    # fixed when the row is written.
    #
    # A callable rather than a literal so it cannot drift from
    # `SUPERIOR`, and it offers the **35 armable** ones rather than all
    # 39: the four light blades are in the printed table but have no base
    # implement here, so offering one would record a choice that grants
    # nothing. See `_superior_implements`.
    #
    # Safe against the sub-option guard above, checked rather than
    # assumed: that guard reads `cf:...s<N>` shapes and suppresses a
    # *class feature parent's* arms. `f2624` is a feat with no arms, so
    # `ARMS_IN_THE_HAND` has no business here.
    "f2624": lambda: tuple(sorted(SUPERIOR)),
    # **"one military weapon of your choice"**, which is `f1960`'s own
    # printed words and the only weapon-choice feat whose pool the card
    # names unambiguously. `#1538`: the seven superior proficiencies its
    # prerequisite terms want had no route at all, and this is the shape
    # the page gives -- a generic proficiency feat whose choice is made at
    # build time.
    #
    # A **callable**, exactly as `f2624` above is, because the pool is a
    # category rather than a hand-written list and a category grows when
    # the weapon table does. `chargen.proficiency` already reads a chosen
    # option -- *"a ref that IS an arm, which is how a chosen one
    # arrives"* -- so the reader half needed nothing.
    #
    # `f178` prints *"a single weapon of your choice"* with **no**
    # category, so its pool is every printed weapon and a uniform draw
    # over 117 of them opens something useless far more often than not.
    # That is the scoring question `#1538` asks to be settled rather than
    # assumed, so it is deliberately absent here.
    "f1960": lambda: tuple(sorted(
        ref for ref, arm in PRINTED.items()
        if getattr(arm, "category", "") == "military")),
    # **A pool that is a filter over THIS character's hand**, which is
    # why `options_for` grew a `held` parameter. `i2345x1` prints *"when
    # you acquire a rod of this sort, choose one daily power you know
    # that has a cf:warlock-f1s6 entry"* -- so the options are the
    # powers the character holds, and no tuple can hold them.
    #
    # The vestige-granting dailies are `content`'s knowledge, not this
    # file's: the pact page says the set is open -- *"other pact boons
    # are described in the daily attack powers that give you access to
    # new vestiges"* -- so the list lives beside those rows and is
    # imported at call time, which is what a callable entry is for.
    "i2345x1": _bound_vestige_pool,
    "f2694": ("p7448", "p11207", "p13123", "p16131", "p16132"),
    # **An ITEM power, and the second entry here that names rows rather
    # than values.** `i1392p1` says *"you can use the racial encounter
    # power associated with the armor's elemental manifestation"* -- the
    # armour's, settled when it was made, which is exactly what
    # `Build.choices` records as `option:<ref>:<value>` and what
    # `Cast.chosen_option` reads back. `_build_options` already fills this
    # for an item power and not only for a feat (`#1112` widened it), and
    # the entry was the one thing missing.
    #
    # A copy of `content.races.powers_a.MANIFESTATIONS` for `f2694`'s
    # reason -- `chargen` cannot import `content` -- and gated the same
    # way, so a sixth manifestation reddens `drivers.build_options_mirror`
    # instead of being quietly unavailable to the armour.
    "i1392p1": ("p10043", "p10046", "p14075", "p1766", "p1770"),
    # **`cf:artificer-f2` is here now, and what unblocked it was the
    # chooser rather than the scorer.** The note this replaces said the
    # entry could not be added because *"`_build_options` records the
    # first option unconditionally and by design, so an exclusion written
    # in either direction fires for every dealt artificer and the other
    # card of the pair is unreachable by anybody"* -- measured, with
    # `audit.py` moving `p10187` and `f3023` to UNUSED.
    #
    # Every word of that was true and the conclusion -- *"`#314` is where
    # choosing well lives and is what unblocks it"* -- pointed one issue
    # too far. **Choosing well is not needed; choosing at all is.**
    # `deal_build_option` below draws, so each half of the pair is the
    # dealt answer for some artificer and neither card is unreachable.
    # `#1085`, which is retitled to exactly that gap.
    #
    # Printed default first, which is what `rng=None` answers and what
    # `audit.board` therefore fields: the card reads *"you can choose to
    # take `p10187` **in place of** `p7635`"*, so `p7635` is the one a
    # character has unless it swaps.
    "cf:artificer-f2": ("p7635", "p10187"),
    # *"You gain four cantrips of your choice"*, on two pages, and three on
    # the third. The pages print no list, so it is every cantrip the class
    # has: a later book's say *"these powers are among your options"*. #1923.
    # A templar knows one of three prayers and one of two. The class page
    # does not say so and the books that do are not in `resources/`: this is a
    # fan wiki's summary, recorded on the issue. #1923.
    "cf:cleric-templar-f0": ("p146", "p7885", "p14293"),
    SECOND_PRAYER: ("p1589", "p14292"),
    "cf:wizard-arcanist-f3": CANTRIPS,
    "cf:wizard-sha-ir-f2": CANTRIPS,
    "cf:wizard-witch-f2": CANTRIPS,
    # *"You gain either the p16231 or the p16235 power."* #1923.
    "cf:sorcerer-elementalist-f2s0": ("p16231", "p16235"),
    "cf:sorcerer-elementalist-f2s1": ("p16230", "p16234"),
    "cf:sorcerer-elementalist-f2s2": ("p16228", "p16233"),
    "cf:sorcerer-elementalist-f2s3": ("p16229", "p16232"),
    # *"Your p1566 class feature can be replaced by the p8097 or the p7240
    # class feature."* #1923.
    "cf:paladin-f2": ("p1566", "p7240", "p8097"),
    # **The mage's SECOND school**, which is the one choice a leg cannot
    # carry: *"Choose a school of magic **different** from the one you
    # chose at 1st level"*, where the first is the leg. A character takes
    # one leg and stays on it, so the second school needs the other axis
    # -- which is this table. `#1247`, and `cf:warlord-marshal-f0`'s
    # `chargen.second_fork()` is the same gap from the other end.
    #
    # Three and not six: the compendium declares `Apprentice (Secondary)`
    # rows for three of the schools only, so those are the three a second
    # school can be. The *exclusion* is enforced by the row rather than
    # here -- this table has no idea what leg the character took, and
    # `cf:wizard-mage-f3` does.
    "cf:wizard-mage-f3": ("cf:wizard-mage-f3s0", "cf:wizard-mage-f3s1",
                          "cf:wizard-mage-f3s2"),
    # **The witch's coven**, `cf:wizard-witch-f1`'s own fork. Same reason
    # it is here and not a leg as the mage's second school: the wizard's
    # legs are spent on the arcanist's two and the mage's six schools, and
    # a character takes one leg. #642.
    "cf:wizard-witch-f1": ("cf:wizard-witch-f1s0", "cf:wizard-witch-f1s1"),
    # **The berserker's heartland.** Here for the same reason as the two
    # above and arrived at from the other side: `berserker` *is* the
    # chassis, so the leg is spent on the chassis itself and the fork
    # inside it has nowhere else to go. #642.
    "cf:barbarian-berserker-f4": ("cf:barbarian-berserker-f4s0",
                                  "cf:barbarian-berserker-f4s1",
                                  "cf:barbarian-berserker-f4s2"),
    # **The slayer's weapon mastery.** Three riders on `p12668`, each keyed
    # to a weapon group rather than to a build -- and the fighter's six
    # legs are the weaponmaster's fork, which a slayer does not take. #642.
    "cf:fighter-slayer-f21": ("cf:fighter-slayer-f21s0",
                              "cf:fighter-slayer-f21s1",
                              "cf:fighter-slayer-f21s2"),
    # **The executioner's guild.** Three options, each granting three of
    # nine level-0 assassin rows and forbidding the other six -- which is
    # the whole content of the fork, since `loadout` deals all nine. The
    # assassin's three legs are the base class's. #642.
    "cf:assassin-executioner-f2": ("cf:assassin-executioner-f2s0",
                                   "cf:assassin-executioner-f2s1",
                                   "cf:assassin-executioner-f2s2"),
    # **A bonus feat, one of two named.** The only entry in this table
    # whose options are feats rather than rows of the class -- `c.grant_row`
    # grants either, because a feat is an ordinary row in `Powers.known`.
    "cf:assassin-executioner-f5": ("f162", "f172"),
    # **The knight's benefit.** Three riders on `p12668`, one per weapon
    # group -- the same arrangement `cf:fighter-slayer-f21` has, on the
    # same row, with different groups and different effects. #642.
    "cf:fighter-knight-f9": ("cf:fighter-knight-f9s0",
                             "cf:fighter-knight-f9s1",
                             "cf:fighter-knight-f9s2"),
    # **The blackguard's vice, and exactly ONE entry for it.** Four of its
    # parents print "associated with your vice" -- `-f3`, `-f5`, `-f11` and
    # `-f19` -- and four entries here would be four independent draws, so a
    # blackguard could hold one vice's benefit beside the other's at-will.
    # The other three parents read this ref's answer instead;
    # `features/blackguard.py` has the argument and
    # `drivers.blackguard_vice` asserts they never disagree. #642, #851.
    "cf:paladin-blackguard-f3": ("cf:paladin-blackguard-f3s0",
                                 "cf:paladin-blackguard-f3s1"),
    # **The scout's two off-hand forks, and they are TWO entries.** Both
    # choose between a light blade and an axe, and `-f21` is not a reader
    # of `-f3`'s answer the way the blackguard's vice parents are: what
    # both really gate on is what is in the off hand right now, and the
    # two benefits differ, so a scout carrying an axe should get the axe
    # one from both. `features/scout.py` has the argument. #642.
    "cf:ranger-scout-f3": ("cf:ranger-scout-f3s0", "cf:ranger-scout-f3s1"),
    "cf:ranger-scout-f21": ("cf:ranger-scout-f21s0",
                            "cf:ranger-scout-f21s1"),
    # **The cavalier's virtue, and ONE entry for the same reason the
    # blackguard's vice gets one.** Four parents print "associated with
    # your virtue" and the other three read this ref's answer. #642, #851.
    "cf:paladin-cavalier-f4": ("cf:paladin-cavalier-f4s0",
                               "cf:paladin-cavalier-f4s1"),
    # **The hunter's two ranged-weapon forks.** Two entries and not one,
    # for `cf:ranger-scout-f3`'s reason: both gate on what is in the
    # ranged slot now and the benefits differ. #642.
    "cf:ranger-hunter-f11": ("cf:ranger-hunter-f11s0",
                             "cf:ranger-hunter-f11s1"),
    "cf:ranger-hunter-f18": ("cf:ranger-hunter-f18s0",
                             "cf:ranger-hunter-f18s1"),
    # **The sentinel's season, and ONE entry for four readers.** `-f1`,
    # `-f9`, `-f10` and `-f12` all read this ref's answer rather than
    # drawing their own, which is the blackguard's arrangement with one
    # more option and one more reader. #642, #851.
    "cf:druid-sentinel-f0": ("cf:druid-sentinel-f0s0",
                             "cf:druid-sentinel-f0s1",
                             "cf:druid-sentinel-f0s2"),
    # **The hexblade's pact forks**, five entries rather than four: the
    # pact weapon joins them, where it used to have a dealer of its own.
    #
    # They still cannot share ONE entry the way the blackguard's vice or
    # the sentinel's season do -- the forks have 5, 5, 6, 9 and 9 options
    # and there is no common answer for them to agree about. What has
    # changed is the *reason*, and the old note had it wrong: it said
    # "the option-to-pact mapping is absent from the import", and
    # `OPTION_PACT` is that mapping, read off each option's own printed
    # name. They are keyed to the same pact, so they agree through the
    # character's leg instead of through a shared entry. #642, #1264.
    "cf:warlock-hexblade-f1": ("cf:warlock-hexblade-f1s0",
                               "cf:warlock-hexblade-f1s1",
                               "cf:warlock-hexblade-f1s2",
                               "cf:warlock-hexblade-f1s3",
                               "cf:warlock-hexblade-f1s4"),
    "cf:warlock-hexblade-f2": ("cf:warlock-hexblade-f2s0",
                               "cf:warlock-hexblade-f2s1",
                               "cf:warlock-hexblade-f2s2",
                               "cf:warlock-hexblade-f2s3",
                               "cf:warlock-hexblade-f2s4"),
    # The pact weapon. **An entry at last, and only because the draw can
    # now see the leg**: `_build_options` is handed a hand, so an entry
    # here used to mean any of the six weapons to any pact -- an infernal
    # hexblade manifesting the gloom pact's, which refuses all fifteen of
    # the rows that require one while looking like a character holding
    # its blade. `OPTION_PACT` is what makes it safe. #730.
    "cf:warlock-hexblade-f3": tuple(
        f"cf:warlock-hexblade-f3s{n}" for n in range(6)),
    # **`cf:warlock-hexblade-f6` is deliberately NOT an entry here**, and
    # it had one for an hour. It is the rider the pact weapon carries,
    # keyed to the same six pacts in the same printed order, so a second
    # entry is a second independent draw -- and the fey pact is printed
    # TWICE, a plain section and a variant, so the two draws disagree on
    # exactly that pact. Measured: a fey hexblade came out holding the
    # plain weapon and carrying the variant's rider.
    #
    # This is the arrangement `content/CLAUDE.md` already describes for
    # the blackguard's vice, the cavalier's virtue and the sentinel's
    # season -- one choice read by several parents gets ONE entry so the
    # readers cannot disagree. `-f6`'s body reads `-f3`'s answer.
    # **The hexblade's own six allies, s3 to s8.** The compendium entry
    # lists all nine -- the binder's three and the hexblade's six -- and
    # the ETL minted a sub-option per entry under each parent, so these
    # parents offered a binder's creature to a hexblade. Each chassis has
    # only its own printed list.
    **{f"cf:warlock-hexblade-f{n}": tuple(
        f"cf:warlock-hexblade-f{n}s{i}" for i in range(3, 9))
       for n in (7, 10)},
    # **The binder's nine pact forks and its two summon forks.** Nine
    # where the hexblade has five, all keyed by `OPTION_PACT`, and the
    # summon pair narrowed to the binder's own three allies for the
    # reason just above. #642, #1264.
    **{f"cf:warlock-binder-f{n}": tuple(
        f"cf:warlock-binder-f{n}s{i}" for i in range(3))
       for n in (1, 2, 7, 8, 11, 14, 17, 20, 22, 12, 21)},
    # **The warpriest's domain, and ONE entry for ten readers.** `-f0`,
    # `-f3`, `-f5`, `-f6`, `-f8`, `-f9`, `-f10`, `-f11` and `-f12` all read
    # this ref's answer BY INDEX -- measured: nine forks run 0-8 and two
    # run 0-7, so option index is domain index. Unlike the warlock's pacts
    # (`#1264`) the mapping is derivable, which is why there is one entry
    # here and eleven there. #642.
    "cf:cleric-warpriest-f1": tuple(
        f"cf:cleric-warpriest-f1s{i}" for i in range(9)),
    # **Five themes whose first feature is a choice.** #2011.
    # The first-level alchemical item whose formula the hero knows.
    "x7_849f0": ("i1564", "i3309", "i3314", "i3323", "i3482", "i470", "i471",
                 "i472", "i521", "i898", "i899"),
    # Which blessing its item has. #2119.
    "x7_867f0": ("i1509p2", "i1509p3", "i1509p4"),
    # Which of its three small tricks.
    "x7_876f0": ("x7_876f0a", "x7_876f0b", "x7_876f0c"),
    # Which of the four printed beasts.
    "x7_915f0": ("x10_53", "x10_54", "x10_55", "x10_56"),
    # Which skill is rolled twice.
    "x7_917f0": ("endurance", "athletics"),
    # What a second wind brings.
    "x7_917f5": ("x7_917f5a", "x7_917f5b"),
    "x7_936f10": ("bluff", "intimidate"),
    # The land it knows. #2744.
    "x7_864f5": ("forest", "desert", "mountain", "swamp", "snow"),
    # *"One military melee weapon of your choice."*
    "x7_940f0": lambda: tuple(sorted(
        ref for ref, arm in PRINTED.items()
        if arm.category == "military" and arm.ranged is None)),
}


#: Choices whose list hangs on the hero, so none is drawn for one nobody asked: the row
#: takes the usual one. `maker.theme_offer` makes the list. #2011.
OPEN_PICKS = ("p15895", "x7_854f5", "x7_867f5", "x7_876f10", "x7_917f10", "x7_935f10",
              "x7_989f5")


#: How many of its options a fork deals, where the card says more than one.
#:
#: `BUILD_OPTIONS` deals **one**, which is what nearly every fork prints.
#: Four rows print *"you gain **two** of the following"* and had no way to
#: say so: `cf:druid-sentinel-f13`, the two rangers' wilderness knacks, and
#: `cf:ranger-hunter-f20`'s sibling.
#:
#: **A second entry is not the alternative, and that is why this is a count
#: rather than a second fork.** Two entries are two *independent* draws, so
#: a character could draw the same option twice or a pair the page does not
#: offer together -- which is what `drivers.sentinel_season` and
#: `drivers.cavalier_virtue` both assert against, and `#851` is the same
#: failure from the other end. `_build_options` draws `pick` **distinct**
#: options with one `rng.sample`, so neither can happen.
#:
#: Absent means one. Nothing has to be added for the 60-odd forks that
#: deal one, and a fork whose count is 1 is spelled by leaving it out.
OPTION_PICKS: dict[str, int] = {
    # *"This tome contains two wizard daily cold powers."* Capped at the
    # pool by `deal_build_options`, which matters here: the cold pool
    # holds one power at the tome's level.
    "i2899x1": 2,
    "i2900x1": 2,
    "cf:druid-sentinel-f13": 2,
    "cf:ranger-hunter-f20": 2,
    "cf:ranger-scout-f17": 2,
    # *"You gain **two** of the following powers of your choice."* The
    # aspect lists, one per ranger chassis -- see `BUILD_OPTIONS`.
    "cf:ranger-hunter-f19": 2,
    "cf:ranger-scout-f16": 2,
    # *"the recipes for TWO 1st-level assassin poisons."*
    "cf:assassin-executioner-f3": 2,
    # *"three `cf:druid-protector-f2` powers of your choice."*
    "cf:druid-protector-f2": 3,
    # The stances, the tricks and the cantrips.
    "cf:fighter-knight-f22": 2,
    "cf:fighter-slayer-f18": 2,
    "cf:rogue-thief-f22": 2,
    "cf:wizard-bladesinger-f1": 3,
    "cf:wizard-arcanist-f3": 4,
    "cf:wizard-sha-ir-f2": 4,
    "cf:wizard-witch-f2": 3,
    # *"You gain three wizard at-will attack powers"* -- three of the six.
    "cf:wizard-bladesinger-f5": 3,
    # The mage's ladder -- see `BUILD_OPTIONS`.
    "cf:wizard-mage-f9": 2,
    "cf:wizard-mage-f10": 2,
    "cf:wizard-mage-f11": 2,
    "cf:wizard-mage-f12": 3,
    "cf:wizard-mage-f13": 2,
    "cf:wizard-mage-f14": 2,
    "cf:wizard-mage-f15": 2,
    "cf:wizard-mage-f16": 2,
    "cf:wizard-mage-f17": 2,
    "cf:wizard-mage-f18": 2,
    "cf:wizard-mage-f19": 2,
}


#: A row whose whole printed content is *"you gain one additional X"*,
#: beside the fork it takes that extra pick from.
#:
#: `OPTION_PICKS` is a count per fork and cannot say this: the extra pick
#: is granted by a **different row**, at a level the character has to
#: reach, so the number is a property of the hand rather than of the
#: fork. A ranger picks two knacks at 1st, a third at 4th and a fourth at
#: 8th, and the rows granting the third and the fourth are ordinary
#: class features that may or may not be held.
#:
#: Read off the printed text, which names the fork in so many words --
#: one of them says *"chosen from the options given at level 1"*, which
#: is the same fork spelled out. Both ranger chassis print the same
#: ladder and neither shares a fork with the other, so there are four
#: entries and not two.
#:
#: `_build_options` counts the holders and hands the total to
#: `deal_build_options`; a character without the granting row is
#: unaffected, which is what makes this safe to apply to every fork.
EXTRA_PICKS: dict[str, str] = {
    # The knacks: two at 1st, a third at 4th, a fourth at 8th.
    "cf:ranger-hunter-f4": "cf:ranger-hunter-f20",
    "cf:ranger-hunter-f9": "cf:ranger-hunter-f20",
    "cf:ranger-scout-f5": "cf:ranger-scout-f17",
    "cf:ranger-scout-f8": "cf:ranger-scout-f17",
    # The aspects: two at 1st, a third at 7th, a fourth at 17th. Each
    # chassis adds to its own fork, because the two printed lists are
    # not the same list -- see `BUILD_OPTIONS`.
    "cf:ranger-hunter-f7": "cf:ranger-hunter-f19",
    "cf:ranger-hunter-f13": "cf:ranger-hunter-f19",
    "cf:ranger-scout-f7": "cf:ranger-scout-f16",
    "cf:ranger-scout-f11": "cf:ranger-scout-f16",
    # The fighter's stances: two at 1st, a third at 7th. Each chassis
    # adds to its own list, which share two members and differ in the
    # rest.
    "cf:fighter-knight-f10": "cf:fighter-knight-f22",
    "cf:fighter-slayer-f6": "cf:fighter-slayer-f18",
    # **The fighter's own 17th-level rungs are deliberately NOT here**,
    # and the reason is a board rather than a scope call. Both are above
    # `MAX_POWER_LEVEL`, so neither buys a playable pick -- and entering
    # them moves the draw enough that `audit.board` fields a creature
    # whose move-provoked opportunity swing is rolled against a defence
    # 2 higher than its siblings', which reds `drivers.provoked_by` on a
    # discrepancy that has nothing to do with stances. Measured:
    # attackers 2, 3 and 4 read 18 -> 22 and attacker 5 reads 20 -> 22,
    # where the rider pays a flat +4.
    #
    # The ranger's and the thief's 17th-level rungs ARE entered, because
    # they move no board. That is an inconsistency and it is stated
    # rather than tidied away: the honest fix is the discrepancy, not the
    # table. #1275.
    # The executioner's recipes: two at 1st, a third at 5th, a fourth
    # at 9th. Each rung also raises how many vials it prepares -- see
    # `POISON_VIALS`, which is the other half of the same card.
    "cf:assassin-executioner-f9": "cf:assassin-executioner-f3",
    "cf:assassin-executioner-f13": "cf:assassin-executioner-f3",
    # The thief's tricks: two at 1st, a third at 4th, a fourth at 7th
    # and a fifth at 17th.
    "cf:rogue-thief-f7": "cf:rogue-thief-f22",
    "cf:rogue-thief-f9": "cf:rogue-thief-f22",
    "cf:rogue-thief-f15": "cf:rogue-thief-f22",
}


#: Every pact-keyed build option, beside the pact its printed name names.
#:
#: **The pact is in the option's own printed NAME**, which is the whole
#: finding. Every one of them begins with its pact; the per-level forks
#: carry their level there too, exactly as `#1261`'s rungs do; and the
#: one pact whose section is printed twice says in the name which of the
#: two a given option is. Sixteen forks, 61 options, and **all 61 say
#: it** -- checked against `db.localisation()` by `drivers.pact_weapon`
#: on every run, so the transcription is gated rather than trusted.
#:
#: **No example is written out anywhere in this tree, and that cost a
#: red gate to learn.** The first draft of this note quoted three option
#: names to make the finding concrete, and `leaks.py --cited` failed the
#: file that did it -- a printed name, in the paragraph explaining that
#: the printed name is what must not be written. The shape of the names
#: is described instead; the names themselves are in git-ignored
#: `localization/`, which is where the check reads them from.
#:
#: `#1264` said the mapping was "absent from the import" and thirteen
#: parents carried `chargen.pact_option_map()` on that premise. The
#: *columns* do not carry it -- `class_feature` has `ref`, `class`,
#: `ord`, `build`, `spec`, `duplicate_of` and none of them is the pact --
#: and neither does the spec text. The name does, and the name lives in
#: git-ignored `localization/`, which is why nobody greps there and why
#: `chargen` cannot read it at runtime. Exactly the shape `#1261`'s level
#: turned out to have, with the same answer: transcribe it into a tracked
#: table. `levels.py` is the precedent.
#:
#: Two things the table has to say that a name alone does not:
#:
#: * the **fey** pact's weapon is printed twice, a plain section and a
#:   variant, so two options carry `fey` and a fey character may be dealt
#:   either. That is the card, not a collision.
#: * the four **summon** forks list all NINE creatures under each parent
#:   -- the binder's three and the hexblade's six -- because the
#:   compendium entry lists nine and the ETL minted a sub-option per
#:   entry per parent. Each chassis may only have its own, so this table
#:   holds the three for the binder's forks and the six for the
#:   hexblade's, and `BUILD_OPTIONS` is narrowed to match. Without that a
#:   binder could be dealt a hexblade's creature.
#:
#: Read by `deal_build_options`, which narrows a pact-keyed fork to the
#: character's own leg before drawing. A fork whose options are **not**
#: all in here is drawn uniformly, exactly as before.
def legs_of_arm(arm: str) -> tuple[str, ...]:
    """The legs `OPTION_PACT` pairs this arm with -- usually one.

    **Several, because a printed arm can serve more than one leg.**
    `cf:rogue-scoundrel-f1`'s Charisma arm is the one its parent lays for
    `trickster` *and* `aerialist` -- `c.build("trickster") or
    c.build("aerialist")` in one branch, spending `cha_mod` -- so a table
    mapping one arm to one leg could not express it, and the whole fork
    stayed uniform rather than being half-keyed on partial information.
    That is why `f750` and `f763` were the last two feats of `#1427`
    still reachable by nobody.

    A bare string is still the normal entry and reads as one leg.
    """
    legs = OPTION_PACT[arm]
    return (legs,) if isinstance(legs, str) else tuple(legs)


def multiclass_from(feats: Iterable[str]) -> str:
    """Which class these feats multiclass into, or `""`. `#1161`.

    **Read off `feat.category`, which already says it.** 105 feats carry
    `Multiclass <Class>` and the class half is the answer -- so there is
    no table here to drift from the import, and a feat added later is
    picked up without being listed.

    **Filtered against `CLASSES`, which is load-bearing rather than
    defensive.** 42 of the categories begin with the multiclass word and
    only 26 of those name a class. The other 16 describe what the feat
    *does* with a multiclass, or which weapon it reaches, rather than a
    class to multiclass into -- `f341`, `f2697` and `f340` are the three
    keyed to a power's usage, and `f967`, `f1277`, `f959`, `f963`,
    `f1288` and `f1252` the six keyed to a weapon. `f3389` names **three**
    classes at once, and a card offering a choice of three is not a fact
    this field can hold.

    All 16 are excluded by the test against `CLASSES` rather than by a
    list -- and they are cited by **ref** rather than by category, which
    `leaks.py --categories` is the gate on: six of these labels are a
    printed class or weapon name, so writing them here is a tier-2 leak.
    This docstring carried four of them until `leaks.py --categories`
    caught it. #1552.

    The first in sorted order wins when a character somehow holds two,
    which no dealt character does: `feats_for` draws one feat per slot
    from a pool already filtered by prerequisite, and the multiclass
    feats each print an ability minimum. Said rather than left to chance
    because "the first" is otherwise dictionary order.
    """
    from combat_engine import db

    refs = [r for r in feats if r]
    if not refs:
        return ""
    con = db.game()
    marks = ",".join("?" * len(refs))
    rows = con.execute(
        f"select ref, category from feat where ref in ({marks})"
        " and category like 'Multiclass %'", refs).fetchall()
    # Sorted **by the ref**, not by the row: `db.game()` hands back
    # `sqlite3.Row`, which has no ordering, so `sorted(rows)` raises the
    # moment a hand holds two of these -- the one case the paragraph above
    # is about. It only ever ran on one before.
    for _ref, cat in sorted(rows, key=lambda r: r[0]):
        name = cat[len("Multiclass "):].strip().lower()
        if name in CLASSES:
            return name
    return ""


OPTION_PACT: dict[str, str | tuple[str, ...]] = {
    # **The thirteen class forks whose arm is decided by the LEG**, added
    # for `#1427`. These are not pacts, and the table is keyed by leg
    # rather than by pact for exactly that reason -- a warlock's pact is
    # one kind of leg and these are the rest.
    #
    # Without an entry here `deal_build_options` draws **uniformly**, and
    # the draw does not look at the character: all four sorcerer legs were
    # dealt `cf:sorcerer-f0s2`, so three of four held an arm the parent row
    # does not lay for them. That is the same over-permissive fault
    # `#1427` was filed about, re-introduced by its own first fix -- an
    # entry in `BUILD_OPTIONS` with no entry here offers a feat gated on
    # one arm to a character that took another.
    #
    # Each pairing says where it came from, and none is a guess:
    #
    #   gate  the arm's own row gates on that leg -- `on_leg(...).leg`,
    #         which the closure exposes for precisely this question
    #   body  its row asks `c.build("<leg>")` in the body instead
    #   name  the leg IS the ref suffix, which is the convention
    #         `BUILDS` states: "named `fNsM` ... so no table has to pair
    #         the two"
    #   read  no row carries it, so it is read off the printed arm and the
    #         parent's own branch. Nine of the 54, named below.
    #
    # 40 of the 54 are therefore derived from the rows themselves, and
    # every leg was checked against the class's real leg set before being
    # written here -- a first pass defaulted avenger's and barbarian's to
    # the `fNsM` convention their classes do not use, and the validation
    # is what caught it.
    #: cf:ardent-f0
    "cf:ardent-f0s0": "f0s0",                       # name
    "cf:ardent-f0s1": "f0s1",                       # body
    "cf:ardent-f0s2": "f0s2",                       # body
    #: cf:avenger-f1 -- `read`: `cf:avenger-f1`'s own branches are the
    #: evidence. Its docstring pairs the leg whose secondary is Dexterity
    #: with the arm worked out from Dexterity, and likewise Intelligence;
    #: s0 is the "+2 + Dex when it moves away" arm and s1 the "+Int when
    #: another enemy hits you" one.
    "cf:avenger-f1s0": "pursuit",                   # read
    "cf:avenger-f1s1": "retribution",               # read
    "cf:avenger-f1s2": "unity",                     # body
    #: cf:barbarian-f1 -- `read`: s0 is the only unpaired arm and
    #: `rageblood` the only unpaired leg the parent branches on.
    "cf:barbarian-f1s0": "rageblood",               # read
    "cf:barbarian-f1s1": "thaneborn",               # body
    "cf:barbarian-f1s2": "thunderborn",             # body
    "cf:barbarian-f1s3": "whirling",                # body
    #: cf:battlemind-f2, cf:psion-f0, cf:shaman-f0 -- **three forks this
    #: table classified by the wrong end.** `#1427`'s split asked whether
    #: the *parent* row reads `c.build(...)`, and these three parents do
    #: not; their **arms** do, every one of them, so the fork is
    #: leg-decided and the uniform draw could hand a shaman the stalker's
    #: option while dealing it the elemental's row. Derived from each
    #: arm's own gate, which `legs.option_arms` now checks.
    "cf:battlemind-f2s0": "f2s0",                   # gate
    "cf:battlemind-f2s1": "f2s1",                   # gate
    "cf:battlemind-f2s2": "f2s2",                   # gate
    "cf:battlemind-f2s3": "f2s3",                   # gate
    "cf:psion-f0s0": "f0s0",                        # gate
    "cf:psion-f0s1": "f0s1",                        # gate
    "cf:psion-f0s2": "f0s2",                        # gate
    "cf:shaman-f0s0": "elemental",                  # gate
    "cf:shaman-f0s1": "protector",                  # gate
    "cf:shaman-f0s2": "stalker",                    # gate
    "cf:shaman-f0s3": "watcher",                    # gate
    "cf:shaman-f0s4": "world speaker",              # gate
    #: cf:bard-f1
    "cf:bard-f1s0": "f1s0",                         # name
    "cf:bard-f1s1": "f1s1",                         # body
    "cf:bard-f1s2": "f1s2",                         # name
    #: cf:druid-f1
    "cf:druid-f1s0": "f1s0",                        # name
    "cf:druid-f1s1": "f1s1",                        # name
    "cf:druid-f1s2": "f1s2",                        # body
    "cf:druid-f1s3": "f1s3",                        # body
    #: cf:fighter-weaponmaster-f3 -- `read`: s5 prints "when using a
    #: two-handed weapon" and s3 "when using a one-handed weapon", which
    #: leaves the two unpaired legs in only one order.
    "cf:fighter-weaponmaster-f3s0": "arena",        # gate
    "cf:fighter-weaponmaster-f3s1": "battlerager",  # gate
    "cf:fighter-weaponmaster-f3s2": "brawling",     # gate
    "cf:fighter-weaponmaster-f3s3": "guardian",     # read
    "cf:fighter-weaponmaster-f3s4": "tempest",      # gate
    "cf:fighter-weaponmaster-f3s5": "great-weapon", # read
    #: cf:invoker-f1 -- `read` by elimination: s0 and s2 are gated, so
    #: `preservation` is the one leg and s1 the one arm left. s1 is also
    #: the only one of the three that helps an ally, which is what its
    #: printed manifestation does (slide an ally 1 square).
    #:
    #: **Do not re-pair these off the flavour sentence.** Reading it put
    #: s0 with `wrath` -- it opens on the gods' war against the
    #: primordials -- where the mechanical clause settles it the other
    #: way: s0 pushes a target, s2 is the per-enemy damage bonus.
    "cf:invoker-f1s0": "malediction",               # gate
    "cf:invoker-f1s1": "preservation",              # read
    "cf:invoker-f1s2": "wrath",                     # gate
    #: cf:monk-f0
    "cf:monk-f0s0": "f0s0",                         # body
    "cf:monk-f0s1": "f0s1",                         # body
    "cf:monk-f0s2": "f0s2",                         # body
    "cf:monk-f0s3": "f0s3",                         # body
    "cf:monk-f0s4": "f0s4",                         # body
    #: cf:ranger-f0 -- s1 and s3 carried an `on_leg` gate already; s0 and
    #: s4 say which leg they are in their printed first clause, and the
    #: legs' own weapons agree. s0 opens "because of your focus on RANGED
    #: attacks" against the leg that carries a bow; s4 opens "because of
    #: your focus on TWO-WEAPON MELEE attacks" against the leg carrying
    #: two light blades. The fifth leg has no arm of its own, which
    #: `deal_build_options` answers with nothing -- the printed answer.
    "cf:ranger-f0s0": "archer",                     # read
    "cf:ranger-f0s1": "companion",                  # gate
    "cf:ranger-f0s3": "marauder",                   # gate
    "cf:ranger-f0s4": "two-blade",                  # read
    #: cf:rogue-scoundrel-f1 -- `read`, and the parent's own branches are
    #: the evidence rather than the flavour: `c.build("brawny")` spends
    #: `c.str_mod`, which is the arm whose bonus is a Strength modifier,
    #: and `c.build("trickster") or c.build("aerialist")` spends
    #: `c.cha_mod`, which is the Charisma one -- two legs, one arm. The
    #: remaining two go by elimination, and their printed clauses agree:
    #: the Stealth arm with the leg whose secondary is Wisdom, and the
    #: club-and-mace proficiency with the last.
    "cf:rogue-scoundrel-f1s0": ("trickster", "aerialist"),  # read
    "cf:rogue-scoundrel-f1s1": "brawny",            # read
    "cf:rogue-scoundrel-f1s2": "shadowy",           # read
    "cf:rogue-scoundrel-f1s3": "cutthroat",         # read
    #: cf:seeker-f1 -- `read` by elimination: s1 is gated on
    #: `second-str`, and it is the arm with the thrown-weapon attack
    #: bonus, which is the Strength one.
    "cf:seeker-f1s0": "second-dex",                 # read
    "cf:seeker-f1s1": "second-str",                 # gate
    #: cf:sorcerer-f0 -- `read`: the two unpaired arms name their own
    #: source outright. s1 opens "the elemental power of dragons flows
    #: through you" and s3 "you draw your spells from the entropic forces
    #: of the Elemental Chaos", against the `dragon` and `wild` legs.
    "cf:sorcerer-f0s0": "cosmic",                   # gate
    "cf:sorcerer-f0s1": "dragon",                   # read
    "cf:sorcerer-f0s2": "storm",                    # gate
    "cf:sorcerer-f0s3": "wild",                     # read
    #: cf:warden-f1
    "cf:warden-f1s0": "f1s0",                       # gate
    "cf:warden-f1s1": "f1s1",                       # gate
    "cf:warden-f1s2": "f1s2",                       # gate
    "cf:warden-f1s3": "f1s3",                       # gate
    #: cf:warlock-f1 -- the pact itself, and the one fork in this block
    #: the table's name actually fits.
    "cf:warlock-f1s0": "dark",                      # gate
    "cf:warlock-f1s1": "elemental",                 # gate
    "cf:warlock-f1s2": "fey",                       # gate
    "cf:warlock-f1s3": "infernal",                  # gate
    "cf:warlock-f1s4": "sorcerer-king",             # gate
    "cf:warlock-f1s5": "star",                      # gate
    "cf:warlock-f1s6": "vestige",                   # gate
    #: cf:warlord-marshal-f4
    "cf:warlord-marshal-f4s0": "bravura",           # gate
    "cf:warlord-marshal-f4s1": "shielding",         # gate
    "cf:warlord-marshal-f4s2": "inspiring",         # gate
    "cf:warlord-marshal-f4s3": "resourceful",       # gate
    "cf:warlord-marshal-f4s4": "insightful",        # gate
    "cf:warlord-marshal-f4s5": "tactical",          # gate
    # cf:warlock-binder-f1
    "cf:warlock-binder-f1s0": "fey",
    "cf:warlock-binder-f1s1": "gloom",
    "cf:warlock-binder-f1s2": "star",
    # cf:warlock-binder-f2
    "cf:warlock-binder-f2s0": "fey",
    "cf:warlock-binder-f2s1": "gloom",
    "cf:warlock-binder-f2s2": "star",
    # cf:warlock-binder-f7
    "cf:warlock-binder-f7s0": "fey",
    "cf:warlock-binder-f7s1": "gloom",
    "cf:warlock-binder-f7s2": "star",
    # cf:warlock-binder-f8
    "cf:warlock-binder-f8s0": "fey",
    "cf:warlock-binder-f8s1": "gloom",
    "cf:warlock-binder-f8s2": "star",
    # cf:warlock-binder-f11
    "cf:warlock-binder-f11s0": "fey",
    "cf:warlock-binder-f11s1": "gloom",
    "cf:warlock-binder-f11s2": "star",
    # cf:warlock-binder-f14
    "cf:warlock-binder-f14s0": "fey",
    "cf:warlock-binder-f14s1": "gloom",
    "cf:warlock-binder-f14s2": "star",
    # cf:warlock-binder-f17
    "cf:warlock-binder-f17s0": "fey",
    "cf:warlock-binder-f17s1": "gloom",
    "cf:warlock-binder-f17s2": "star",
    # cf:warlock-binder-f20
    "cf:warlock-binder-f20s0": "fey",
    "cf:warlock-binder-f20s1": "gloom",
    "cf:warlock-binder-f20s2": "star",
    # cf:warlock-binder-f22
    "cf:warlock-binder-f22s0": "fey",
    "cf:warlock-binder-f22s1": "gloom",
    "cf:warlock-binder-f22s2": "star",
    # cf:warlock-binder-f12  (its own three; s3-s8 are the hexblade's)
    "cf:warlock-binder-f12s0": "fey",
    "cf:warlock-binder-f12s1": "gloom",
    "cf:warlock-binder-f12s2": "star",
    # cf:warlock-binder-f21  (its own three; s3-s8 are the hexblade's)
    "cf:warlock-binder-f21s0": "fey",
    "cf:warlock-binder-f21s1": "gloom",
    "cf:warlock-binder-f21s2": "star",
    # cf:warlock-hexblade-f1
    "cf:warlock-hexblade-f1s0": "elemental",
    "cf:warlock-hexblade-f1s1": "fey",
    "cf:warlock-hexblade-f1s2": "gloom",
    "cf:warlock-hexblade-f1s3": "infernal",
    "cf:warlock-hexblade-f1s4": "star",
    # cf:warlock-hexblade-f2
    "cf:warlock-hexblade-f2s0": "elemental",
    "cf:warlock-hexblade-f2s1": "fey",
    "cf:warlock-hexblade-f2s2": "gloom",
    "cf:warlock-hexblade-f2s3": "infernal",
    "cf:warlock-hexblade-f2s4": "star",
    # cf:warlock-hexblade-f3  (s2 is the fey pact's printed variant)
    "cf:warlock-hexblade-f3s0": "elemental",
    "cf:warlock-hexblade-f3s1": "fey",
    "cf:warlock-hexblade-f3s2": "fey",
    "cf:warlock-hexblade-f3s3": "gloom",
    "cf:warlock-hexblade-f3s4": "infernal",
    "cf:warlock-hexblade-f3s5": "star",
    # cf:warlock-hexblade-f7  (its own six; s0-s2 are the binder's)
    "cf:warlock-hexblade-f7s3": "elemental",
    "cf:warlock-hexblade-f7s4": "fey",
    "cf:warlock-hexblade-f7s5": "gloom",
    "cf:warlock-hexblade-f7s6": "infernal",
    "cf:warlock-hexblade-f7s7": "star",
    "cf:warlock-hexblade-f7s8": "fey",
    # cf:warlock-hexblade-f10  (its own six; s0-s2 are the binder's)
    "cf:warlock-hexblade-f10s3": "elemental",
    "cf:warlock-hexblade-f10s4": "fey",
    "cf:warlock-hexblade-f10s5": "gloom",
    "cf:warlock-hexblade-f10s6": "infernal",
    "cf:warlock-hexblade-f10s7": "star",
    "cf:warlock-hexblade-f10s8": "fey",
}


#: Rows whose printed text grants a bonus feat **and waives its
#: prerequisite**, by the row, with the feat read off the option dealt.
#:
#: *"You choose a bonus feat, either `f162` or `f172`. You don't have to
#: meet the feat's prerequisite."* Two things have to happen and only
#: one did: `BUILD_OPTIONS` records which of the two was chosen, and
#: nothing ever put it in the character's hand -- measured over three
#: seeds, the option was recorded every time and the feat was held none.
#: So the choice decided nothing.
#:
#: **The waiver is the reason this is a table and not a feat draw.**
#: `feats_for` goes through `choices.legal_feats`, which asks
#: `chargen.meets`; both of these feats print an ability minimum and one
#: of them a second feat as well, so a character that chose it and did
#: not meet the line would be refused the thing its own class feature
#: grants outright. Granted here, past that gate, which is what *"you
#: don't have to meet the feat's prerequisite"* says.
#:
#: Only rows that waive belong here. A bonus feat whose prerequisite
#: still applies is an ordinary draw and `legal_feats` is right about it.
WAIVED_FEATS: frozenset[str] = frozenset({
    "cf:assassin-executioner-f5",
})

@cache
def implements_of(cls: str) -> tuple[str, ...]:
    """The kinds of implement a class may use, off its own printed line."""
    from combat_engine.db import game

    row = game().execute(
        "SELECT implements FROM class WHERE lower(name) = ?", (cls,)).fetchone()
    printed = (row["implements"] or "").lower() if row is not None else ""
    return tuple(ref for ref in IMPLEMENTS
                 if ref.removeprefix("w:").replace("-", " ") in printed)


def superiors_for(cls: str, build: Build, race: str = "", arms: Iterable[str] = (),
                  feats: Iterable[str] = (), *, every: bool = False) -> tuple[str, ...]:
    """What `f2624` may teach: *"The implement must be of a type you are already
    able to use."* The kind in hand if there is one, else any the class or a feat
    allows. `every` is all of them, the kind in hand first: a player's list. #2122.
    """
    line = CLASSES.get(cls)
    held = [w.ref for w in starting_arms(line, build, race, tuple(arms))
            if w.ref in IMPLEMENTS] if line is not None else []
    opened = [w.ref for w in proficiency(list(feats)) if w.ref in IMPLEMENTS]
    kinds = list(dict.fromkeys([*held, *implements_of(cls), *opened]))
    if held and not every:
        kinds = held
    return tuple(ref for kind in kinds for ref in SUPERIOR if SUPERIOR_BASE[ref] == kind)


def _build_options(taken: list[str], rng: Random | None = None,
                   leg: str = "", *, key: str = "",
                   pinned: tuple[str, ...] = (),
                   usable: tuple[str, ...] | None = None,
                   also: Iterable[str] = ()) -> set[str]:
    """`option:<ref>:<value>` for every row the build took that asks one.

    **`leg` is passed through for the pact-keyed forks**, which is the one
    kind of fork where the answer is not this pass's to draw -- the
    character's build leg decides it. `deal_build_options` has the whole
    argument; without it this pass is build-blind and an infernal warlock
    is as likely to be dealt the gloom pact's option as its own. Omitting
    it keeps the uniform draw, which is what a caller with no build does.

    **`taken`, not `feats`, because a feat is not the only kind of row that
    asks.** This read only the feat list, so a **class feature** or an
    **item power** with a `BUILD_OPTIONS` entry got no option and the row
    could never read one -- measured on `#1112`'s ten claimants, three of
    them are not feats (`cf:artificer-f2`,
    `cf:sorcerer-elementalist-f1`, `i2345p1`).
    `Powers.known` holds `cf:` rows and item powers alike, so the caller
    passes the hand as well and the dict decides what is asked.

    **`rng` draws; without one the first printed option is taken.** The
    old note said a stream was *"on purpose"* because taking the first
    *"is the reading the rows already had, so the character is unchanged
    and `replay` is the proof of it"*. That was the right default while
    nothing could act on the answer, and it is what made
    `cf:artificer-f2` unwritable: its card prints an **exclusion** --
    *"if you choose it you cannot create [the other] at all"* -- and an
    exclusion written against an option recorded unconditionally fires for
    **every** dealt artificer, which `audit.py` measured by moving both
    `p10187` and `f3023`, the feat whose whole subject is the other card.

    So the fault was never the exclusion; it was a chooser that never
    chose. `#1085`, retitled to exactly that.

    Uniform, for `deal_build`'s stated reason: these are ways of playing a
    row rather than better or worse ones, and nothing scores them.
    Scoring is still a separate change and still moves every character
    holding one of these rows.

    **The caller passes its own keyed stream**, like every other dealer
    here, so drawing an option cannot move the dice the fight is about to
    roll. Omitting it keeps the old answer, which is what the two callers
    that have no seed do.

    **`pinned` is the character's own answer, and it wins per FORK.**
    `#1727`: both `spawn` callers key their stream on the *fight's* seed,
    so a character's forks were re-drawn every encounter and 12 of 32
    pinned characters came out of each fight different -- not only their
    kit. A runepriest's rune and a druid's three summon picks are its
    **hand**, and those moved too.

    Keyed per fork rather than all-or-nothing, which is what a level-up
    needs: a sheet that has answered three forks and is now asked a
    fourth keeps its three and draws the new one, where a blanket "use
    the pinned list" would answer the fourth with nothing.

    **The stream is untouched for an unpinned fork.** Each fork already
    reads `Random(f"{key}:{ref}")` -- its own stream, per `#1334` -- so
    skipping a draw for one fork cannot move another's. That is what
    makes this safe to apply inside the comprehension rather than around
    it.

    `also` is what a pool may read besides `taken`, and is asked nothing itself.

    `usable` is `superiors_for`: what `f2624` may teach this hero. `None` is a
    caller who does not know, and gets the whole table.

    Empty means nothing is pinned, which is every caller that has no
    sheet: the advisor, a hand-built character, and `spawn` before
    `Party.of` wrote any. That keeps the old answer exactly.
    """
    if "cf:cleric-templar-f0" in taken:
        taken = [*taken, SECOND_PRAYER]
    # The beast hangs on the leg and on no row, so whoever deals the choices deals it
    # here. The two that make a sheet left it out, and every fight drew another. #2440.
    if any(b.companion for legs in BUILDS.values() for b in legs if b.name == leg):
        taken = [*taken, BEAST_CHOICE]
    held = {*taken, *also}
    #: The pinned answer per fork, off `option:<fork>:<value>`. Cut at the
    #: **first** colon after `option:` and not with `rsplit`, because both
    #: halves carry colons -- `option:cf:wizard-arcanist-f0:cf:...-f0s5`
    #: -- and `rsplit(":", 1)` yields a fork ref nothing registers. The
    #: same cut `spawn`'s `forks` list makes, for the same reason.
    #: **A LIST per fork, not one value.** A fork can be dealt several
    #: picks -- `cf:druid-sentinel-f0s2`'s three summons are one fork and
    #: three records -- so pinning one value per fork would silently drop
    #: two of the three. `EXTRA_PICKS` is the mechanism that makes this
    #: possible and its own note says so.
    was: dict[str, list[str]] = {}
    for record in pinned:
        if not record.startswith("option:"):
            continue
        rest = record[len("option:"):]
        for fork in BUILD_OPTIONS:
            if rest.startswith(f"{fork}:"):
                was.setdefault(fork, []).append(rest[len(fork) + 1:])
                break
    # A rung of the book may not repeat another's, so they are drawn together. The stream is
    # the one they had when each fight drew them; a sheet from before that is kept has one
    # draw of its own from now on. #2466.
    book = _spellbook_picks(
        taken, Random(f"{leg}:spellbook" if pinned else
                      f"{key.removesuffix('build-option')}{leg}:spellbook"), was)
    return {
        f"option:{ref}:{took}"
        # **Each fork once, however many copies of its ref `taken`
        # holds.** `taken` is a list and one fork is in it twice:
        # `cf:warlord-marshal-f3` is the fork's key *and* one of its own
        # three options, so the hand carries both and this comprehension
        # drew it twice -- two independent draws recording two values
        # under one single-pick key. The row then read whichever the set
        # iterated first, which is salted per process, and that is the
        # whole of `#1598`'s every-other-sweep flip.
        #
        # **`dict.fromkeys`, not `set` and NOT `sorted`, because these
        # draws share one stream.** Every fork's `deal_build_options`
        # consumes from the same `rng`, so the iteration ORDER decides
        # which numbers each fork gets. `sorted(set(taken))` was the
        # first version and it re-rolled the option of every fork on
        # every character -- `drivers.build_option` caught it, asserting
        # that a dealt avenger records the first of its two printed
        # damage types and finding the other one.
        #
        # First-seen order drops the duplicate draw and leaves every
        # other fork reading the same stream position it always did, so
        # a character with no duplicated fork is byte-identical.
        # Measured: 1 of the 90 forks is one of its own options.
        #
        # `replay` is green either way and is no evidence here -- its
        # no-party path builds each character with no `build=`, so it is
        # blind to the draw. `scripts/CLAUDE.md` has the measurement.
        for ref in dict.fromkeys(taken) if ref in BUILD_OPTIONS and ref not in SPELLBOOK
        # Asked as a power of that level. An old sheet keeps the one it was given.
        and (ref not in PICKED_BY_LEVEL or ref in was)
        # **The pinned answer short-circuits the draw**, which is why it
        # is a call and not a filter over the result: not drawing is the
        # point, since the draw is what the fight's seed was deciding.
        # `#1727`.
        for took in (_topped_up(ref, was[ref], taken) if ref in was
                     else deal_build_options(
            # **A stream per ref, not one stream for the class.** `#1334`.
            # One shared `rng` makes every fork's draw depend on how many
            # forks were asked *before* it, so adding a `BUILD_OPTIONS`
            # entry that iterates early re-draws every later one. Measured
            # on the ranger, which holds six: adding one entry changed
            # **7** records, 6 of them nothing to do with the new entry.
            # Keyed per ref it changes 1, which is the new entry alone.
            #
            # `key` rather than reusing `rng`: the callers in `spawn`
            # already compose `<seed>:<class>:build-option`, so the ref is
            # the only thing missing, and a caller that passes no `key`
            # keeps the old single stream rather than silently changing.
            (Random(f"{key}:{ref}") if key else rng), ref, leg,
            # The hand, for a pool that is a filter over it rather than a
            # fixed list -- see `options_for`'s `held`.
            held=held,
            only=usable if ref == "f2624" else None,
            # Every *held* row that grants one more pick of this fork.
            # Counted from the hand rather than from the level, because
            # a row the character does not have grants nothing -- and a
            # level is not the same question, as `cf:ranger-hunter-f9`'s
            # own text shows by naming the fork instead of a level.
            extra=sum(1 for adder, fork in EXTRA_PICKS.items()
                      if fork == ref and adder in held)))
    } | {f"option:{ref}:{got}" for ref, two in book.items() for got in two}


def item_asks(blocks: Iterable[str]) -> list[str]:
    """Those that print a choice made when the item is made or got: *"choose angel, demon,
    devil, dragon, or giant."* #2441."""
    return [ref for ref in dict.fromkeys(blocks) if ref in BUILD_OPTIONS]


def item_choices(blocks: Iterable[str], leg: str, key: str,
                 pinned: tuple[str, ...] = (), held: Iterable[str] = ()) -> set[str]:
    """The records for what is worn. Apart from the hand's: the kit is dealt after it.
    `held` is `item_facts`."""
    return _build_options(item_asks(blocks), None, leg, key=key or f"{leg}:item", pinned=pinned,
                          also=held)


def _topped_up(ref: str, pinned: list[str], hand: list[str]) -> list[str]:
    """A sheet's own answers, plus the pick a later level added.

    `advance` puts a knight's third stance in the hand and the sheet's record
    still names two, so the third is read back off the hand. #1923.

    A knack or a poison is on no hand, so there it is the first one not held. #2109.
    """
    owed = (OPTION_PICKS.get(ref, 1) - len(pinned)
            + sum(1 for adder, fork in EXTRA_PICKS.items()
                  if fork == ref and adder in hand))
    on_hand = any(o in hand for o in pinned)
    more = [o for o in options_for(ref, hand)
            if o not in pinned and (o in hand or not on_hand)] if owed > 0 else []
    return [*pinned, *more[:owed]]


def options_for(ref: str, held: Iterable[str] = ()) -> tuple[str, ...]:
    """The printed options a row offers, with a pool entry resolved.

    `BUILD_OPTIONS[ref]` is usually a tuple and is sometimes a function
    -- *"this tome contains two wizard daily cold powers ... of a level
    equal to or lower than that of the tome"* is a set only the registry
    can answer, and `chargen` cannot read content at module level.

    **Every reader goes through here rather than subscripting the
    dict.** Two did not, and the moment a callable entry landed they
    raised: `drivers.a_build_time_option_is_drawn_and_both_halves_are_
    dealt` called `len()` on a function. One door is what keeps that
    from happening again.

    `()` for a ref with no entry, which is what a membership test
    already means.

    **`held` is for a pool that depends on THIS character's hand**, which
    a bare callable cannot express. `i2345x1` prints *"choose one daily
    power you know that has a cf:warlock-f1s6 entry"* -- the options are
    the powers this character holds, so no tuple and no argument-less
    function can answer it. A callable that takes one parameter gets the
    hand; the existing zero-argument ones are called as before and are
    untouched.

    Arity rather than a second dict, because the two kinds of pool are
    the same *question* asked with more or less context -- and a second
    dict is the thing this file has twice watched go stale against the
    first.
    """
    entry = BUILD_OPTIONS.get(ref, ())
    if not callable(entry):
        return tuple(entry)
    import inspect

    wants = len(inspect.signature(entry).parameters)
    # **Called through a local of each arity**, which is three lines where
    # one conditional expression was -- and the conditional cannot be
    # typed: `BUILD_OPTIONS` holds tuples and callables of two arities, so
    # `ty` sees a union of three things and every call site is wrong for
    # two of them. Splitting the branches lets each call be checked
    # against the shape that reaches it, and the two `cast`s say which
    # that is rather than silencing the question -- `cast`, because the
    # arity was just **measured** at runtime and no annotation can carry
    # that fact forward.
    if wants:
        one = cast("Callable[[frozenset[str]], tuple[str, ...]]", entry)
        return tuple(one(frozenset(held)))
    none = cast("Callable[[], tuple[str, ...]]", entry)
    return tuple(none())


def deal_build_option(rng: Random | None, ref: str) -> str:
    """Which of a row's printed build-time options this character took.

    The draw `#1085` is about. `BUILD_OPTIONS[ref]` is the printed pair or
    list, `Cast.chosen_option` is the reader, and this is the half that was
    missing: the value was recorded as `options[0]` unconditionally, so a
    row could read the answer and every character gave the same one.

    `rng` of `None` answers the first, which is what the resolver wants and
    what every caller without a seed had before. Same split as
    `build_of`/`deal_build` and `chassis_of`/`deal_chassis`, and for the
    same reason: `audit.board` needs one fixed answer per ref or the sweep
    wobbles.

    **`""` for an empty pool, where this used to raise.** It was
    `options[0]` with no guard, which was safe only while every entry was
    a fixed list -- and a pool that is a *filter over the hand* can be
    legitimately empty: `i2345x1` offers the vestige-granting dailies a
    character knows, and a character knowing none is offered nothing.
    Called with no hand, as the resolver does, that is the normal answer
    and not an error.

    An empty string rather than `None` because every caller treats the
    result as a value to record, and `option_value` already reads a
    missing tail as `""`. `drivers.a_build_time_option_is_drawn_and_both_
    halves_are_dealt` is what caught the raise, by calling this twenty
    times over every entry.
    """
    drawn = deal_build_options(rng, ref)
    return drawn[0] if drawn else ""


def option_value(key: str) -> str:
    """The value half of an `option:{parent}:{value}` key, or `""`.

    **Both halves carry their own colons**, which is why this is a lookup
    against `BUILD_OPTIONS` rather than a split. `rsplit(":", 1)` is the
    trap this file has recorded four times -- on a `cf:` value it yields
    `wizard-witch-f1s1`, matching no ref. `rindex(":cf:") + 1` is the fix
    for that case and is wrong for the **other** kind: an option's value is
    often a power or an item, so
    `option:cf:assassin-executioner-f3:i1483` has one `:cf:` and that cut
    returns the whole thing unchanged.

    Both were live. The `rindex` form was written into the proficiency
    pass and produced `cf:assassin-executioner-f3:i1483` as a ref --
    harmless, because it matches nothing, and exactly the shape that stays
    harmless until the day it collides with something real.

    So the parent is found by asking which `BUILD_OPTIONS` ref the key
    actually names, which cannot be wrong for either kind, and an
    unrecognised key answers `""` rather than a guess.

    `_trained_skills` carries the `rindex` form still. It is sound there
    for a narrower reason -- `FEATURE_TRAINS.get()` on a malformed ref
    answers `None` -- and moving it is a separate change to a function
    with its own fixtures.
    """
    body = key.removeprefix("option:")
    if body == key:
        return ""
    for parent in BUILD_OPTIONS:
        if body.startswith(parent + ":"):
            return body[len(parent) + 1:]
    return ""


def deal_build_options(rng: Random | None, ref: str, leg: str = "", *,
                       extra: int = 0,
                       held: Iterable[str] = (),
                       only: tuple[str, ...] | None = None) -> tuple[str, ...]:
    """Every option this character took for `ref`, which is usually one.

    `OPTION_PICKS` says how many the card deals; absent means one, so the
    sixty-odd forks that deal one need no entry.

    **`rng.sample`, so the picks are distinct.** That is the whole reason
    this is a count on one fork rather than a second `BUILD_OPTIONS` entry:
    two entries are two independent draws and could hand the same option
    over twice, or hand over a pair the page does not offer together.

    **`leg` narrows a leg-keyed fork before the draw**, which is a
    choice the character does not get to make: a warlock's pact decides
    which option of these forks it has, and the page prints one headed
    section per pact under each. `OPTION_PACT` is the mapping, read off
    each option's own printed name, and a fork is leg-keyed only when
    **every** one of its options is in that table -- so the sixty-odd
    ordinary forks are untouched and a half-mapped fork stays uniform
    rather than being quietly narrowed on partial information.

    **A pact is one kind of leg and not the only one.** This said
    "pact-keyed" throughout while the table held nothing but pacts, and
    that reading is what let `#1427`'s first fix give thirteen
    leg-decided forks a `BUILD_OPTIONS` entry and no entry here: their
    arms were then drawn uniformly, so three of four sorcerer legs held
    an arm their own parent row does not lay. The half-mapped rule above
    is what makes that safe to fix incrementally, and it is why the
    thirteen were added to `OPTION_PACT` in full rather than arm by arm.

    A leg with no option under a pact-keyed fork answers **nothing**,
    which is the printed answer rather than a gap: the page prints no
    section for that pact. `CHASSIS_LEGS` is what stops that being a
    character with no features -- it keeps a chassis to the pacts its own
    page prints, and its docstring has the argument.

    `rng` of `None` answers the **first `pick`** printed, which keeps
    `audit.board`'s one fixed answer per ref -- the same reason
    `deal_build_option` had that branch. It is applied *after* the
    narrowing, so a fixed answer for a pact-keyed fork is that pact's
    option and not the first of all of them.
    """
    # **A callable entry is a pool the REGISTRY answers**, resolved
    # here rather than at import: `chargen` cannot read content at
    # module level without reopening the import cycle, and two cards
    # name a set no literal can hold -- *"this tome contains two wizard
    # daily cold powers ... of a level equal to or lower than that of
    # the tome"*. Every existing entry is a tuple and is untouched.
    options = [o for o in _open_to(ref, leg, held) if only is None or o in only]
    # **Capped at the list**, which is not a formality: a ranger holding
    # both knack rows picks four of five, and one more rung would ask for
    # six of five and raise inside `rng.sample`.
    pick = min(OPTION_PICKS.get(ref, 1) + extra, len(options))
    if rng is None:
        return tuple(options[:pick])
    return tuple(sorted(rng.sample(options, pick)))


def _open_to(ref: str, leg: str, held: Iterable[str]) -> list[str]:
    """The options of a choice that this build may take."""
    options = list(options_for(ref, held))
    if leg and all(o in OPTION_PACT for o in options):
        options = [o for o in options if leg in legs_of_arm(o)]
    return options


@dataclass(frozen=True)
class Fork:
    """A choice printed inside a class: which stances, which domain. #2008."""

    ref: str
    offers: tuple[str, ...]
    #: What the dealer takes, and so how many are taken.
    dealt: tuple[str, ...]


def class_forks(cls: str, level: int, build: Build, chassis: str, race: str,
                seed: int | str) -> list[Fork]:
    """The choices this kind of hero makes. Powers go by level and by how often.

    Left out: one the build has settled, and a list of powers that a kind which
    picks by level is asked for as a power of that level.
    """
    from combat_engine.engine.dsl import get

    hand = dealt_hand(seed, cls, level, build, chassis, race)
    rows = [get(ref) for ref in hand]
    held = [ref for ref, row in zip(hand, rows, strict=True)
            if ref.startswith("cf:") and row is not None]
    dealt: dict[str, list[str]] = {}
    for record in sorted(_build_options(
            held, None, build.name, key=f"{seed}:{cls}:build-option")):
        value = option_value(record)
        dealt.setdefault(record[len("option:"):-len(value) - 1], []).append(value)
    out = []
    for ref in dict.fromkeys([*held, SECOND_PRAYER]):
        took = dealt.get(ref, [])
        offers = _open_to(ref, build.name, hand)
        if len(offers) > len(took) > 0 and ref not in PICKED_BY_LEVEL:
            out.append(Fork(ref, tuple(offers), tuple(took)))

    def when(fork: Fork) -> tuple[int, int]:
        row = get(fork.offers[0])
        if row is None or not fork.offers[0].startswith("p"):
            return 0, 0
        return row.level, list(ATTACK_GAINS).index(row.usage) \
            if row.usage in ATTACK_GAINS else 0

    return sorted(out, key=when)


def forks_gained(up: Character, before: Iterable[str], seed: int | str) -> list[Fork]:
    """What a new level lets this character choose inside its class. #1951.

    Only the new picks, out of what is not held yet. `dealt` is what `advance` gave.
    `before` is the hand the level started with.
    """
    out = []
    pinned = {ref: [option_value(c) for c in up.choices_pinned if c.startswith(f"option:{ref}:")]
              for ref in SPELLBOOK}
    had = _spellbook_picks(before, Random(f"{up.chosen.name}:spellbook"), pinned)
    found: dict[str, list[str]] = {}
    for fork in class_forks(up.cls, up.level, up.chosen, up.chassis, up.race, seed):
        said = [o for o in fork.offers if f"option:{fork.ref}:{o}" in up.choices_pinned]
        if fork.ref in SPELLBOOK:
            # *"Two NEW"* powers: what another rung wrote is not offered again. One that a
            # hero from before the book was kept is asked for now, with the two it has
            # been using as the usual answer. #2466.
            if len(said) < 2:
                other = {o for ref, refs in (pinned | found).items() if ref != fork.ref
                         for o in refs}
                left = tuple(o for o in fork.offers if o not in other)
                usual = [o for o in had.get(fork.ref, fork.dealt) if o in left]
                usual += [o for o in left if o not in usual][:2 - len(usual)]
                found[fork.ref] = usual
                out.append(Fork(fork.ref, left, tuple(usual)))
            continue
        held = said or [o for o in fork.offers if o in before]
        need = len(fork.dealt) - len(held)
        if need <= 0:
            continue
        gave = _topped_up(fork.ref, held, [*up.powers, *before])[len(held):] if held else [
            o for o in fork.offers if o in up.powers]
        usual = [*gave, *(o for o in fork.dealt if o not in gave and o not in held)][:need]
        out.append(Fork(fork.ref, tuple(o for o in fork.offers if o not in held),
                        tuple(usual)))
    return out


def picks_instead(powers: list[str], forks: list[Fork], records: Iterable[str]) -> list[str]:
    """The hand with what was picked in place of what was dealt."""
    took = {option_value(r) for r in records}
    out = list(powers)
    for fork in forks:
        if fork.ref in SPELLBOOK:
            continue  # in the book, and never in the hand
        for gone in (o for o in fork.dealt if o not in took):
            lost = {gone, *CHOICE_POWERS.get(gone, ())}
            out = [p for p in out if p not in lost]
        for new in (o for o in fork.offers if o in took and o not in fork.dealt):
            # A mage's spells and a knack are on no hand: the record brings them.
            brings = [new] if any(o in powers for o in fork.dealt) else []
            out += [p for p in (*brings, *CHOICE_POWERS.get(new, ())) if p not in out]
    return out


#: Which weapon each pact-weapon option manifests, by ref.
#:
#: The six are `cf:warlock-hexblade-f3s0`..`s5`, the sub-options of the
#: hexblade's pact-weapon feature, in the order `features/hexblade.py`
#: declares them. Written out rather than imported, because content is
#: the thing chargen deals.
#:
#: **Which option a character gets is not this table's business** --
#: `OPTION_PACT` keys all six to their pact and `deal_build_options`
#: narrows the fork to the character's leg, exactly as it does for the
#: other fifteen pact-keyed forks. This used to sit beside a `PACT_WEAPON`
#: table and a `deal_pact_weapon` of its own, which existed only because
#: the option pass could not see a build. It can, so they are gone and
#: the chassis test comes for free: only a hexblade holds
#: `cf:warlock-hexblade-f3`, so only a hexblade is asked. #730, #1264.
#: The fork those six options belong to -- the hexblade's pact-weapon
#: feature. Named because `spawn` matches the whole `option:` key and a
#: literal spelled out there would be a second copy of this ref.
PACT_WEAPON_FORK = "cf:warlock-hexblade-f3"

PACT_BLADE: dict[str, str] = {
    "cf:warlock-hexblade-f3s0": "w3752",
    "cf:warlock-hexblade-f3s1": "w3740",
    "cf:warlock-hexblade-f3s2": "w3743",
    "cf:warlock-hexblade-f3s3": "w3744",
    "cf:warlock-hexblade-f3s4": "w3741",
    "cf:warlock-hexblade-f3s5": "w3742",
}

#: Weapons that a choice's own powers name and the class does not start with: *"You
#: must use this power with a garrote."* All are ones the hero is trained with. They
#: go on the belt; an executioner swaps weapons for free, by
#: `cf:assassin-executioner-f4`. #2091.
CHOICE_ARMS: dict[str, tuple[str, ...]] = {
    "cf:assassin-executioner-f2s0": ("w3661", "w3662", "w3627"),
    "cf:assassin-executioner-f2s1": ("w3663", "w3594"),
    "cf:assassin-executioner-f2s2": ("w3632", "w3750"),
    "cf:seeker-f1s1": ("w3595",),   # p11462 wants one to throw
    # *"You gain proficiency with military ranged weapons"*, and shoots a bow. #2097.
    "option:cf:warlord-marshal-f0:archer": ("w3631",),
}

#: What each printed choice hands over: *"You gain the p4809 power."* Read by
#: `settle`, so a hero holds its own choice's powers and nobody else's.
#: A key is an option in `BUILD_OPTIONS`, or a row dealt to one leg or
#: chassis only. A fork whose options are powers needs no entry. #1923.
CHOICE_POWERS: dict[str, tuple[str, ...]] = {
    "cf:ardent-f0s0": ("p10272",),
    "cf:ardent-f0s1": ("p11060",),
    "cf:ardent-f0s2": ("p12931",),
    # One guild of the first assassin, and the whole executioner.
    "cf:assassin-f1s1": ("p13799",),
    "cf:assassin-executioner-f0": ("p13799",),
    "cf:assassin-executioner-f2s0": ("p13796", "p13797", "p13798"),
    "cf:assassin-executioner-f2s1": ("p13793", "p13794", "p13795"),
    "cf:assassin-executioner-f2s2": ("p15911", "p15912", "p15913"),
    "cf:barbarian-f1s0": ("p4809",),
    "cf:barbarian-f1s1": ("p4932",),
    "cf:barbarian-f1s2": ("p9556",),
    "cf:barbarian-f1s3": ("p5249",),
    "cf:battlemind-f2s0": ("p11155",),
    "cf:battlemind-f2s1": ("p13024",),
    "cf:battlemind-f2s2": ("p10441",),
    "cf:battlemind-f2s3": ("p12418",),
    # The channel power of each domain. `cf:cleric-warpriest-f0` hands over
    # the seven that carry a level.
    "cf:cleric-warpriest-f1s2": ("p16415",),
    "cf:cleric-warpriest-f1s6": ("p12638",),
    # The season's companion power.
    "cf:druid-sentinel-f0s0": ("p13540",),
    "cf:druid-sentinel-f0s1": ("p13541",),
    "cf:druid-sentinel-f0s2": ("p16117",),
    "cf:invoker-f1s0": ("p7150",),
    "cf:monk-f0s0": ("p7448",),
    "cf:monk-f0s1": ("p16131",),
    "cf:monk-f0s2": ("p16132",),
    "cf:monk-f0s3": ("p13123",),
    "cf:monk-f0s4": ("p11207",),
    "p7240": ("p7240",),
    "cf:psion-f0s0": ("p13300", "p13301"),
    "cf:psion-f0s1": ("p11267", "p11268"),
    "cf:psion-f0s2": ("p8224", "p8225"),
    # The three shots of the hunter, which every ranger was dealt. #2351.
    "cf:ranger-hunter-f1": ("p13585", "p13586", "p13587"),
    "cf:seeker-f1s0": ("p9500",),
    "cf:seeker-f1s1": ("p11462",),
    "cf:shaman-f0s0": ("p12865", "p12866"),
    "cf:shaman-f0s1": ("p5389", "p6521"),
    "cf:shaman-f0s2": ("p5388", "p5510"),
    "cf:shaman-f0s3": ("p9732", "p9734"),
    "cf:shaman-f0s4": ("p9733", "p9736"),
    "cf:sorcerer-elementalist-f2s0": ("p16224",),
    "cf:sorcerer-elementalist-f2s1": ("p16225",),
    "cf:sorcerer-elementalist-f2s2": ("p16226",),
    "cf:sorcerer-elementalist-f2s3": ("p16227",),
    # The one every first-book warlock has, then each pact's own at-will and
    # boon. #2442.
    "cf:warlock-f0": ("p1333",),
    "cf:warlock-f1s0": ("p3403", "p4311"),
    "cf:warlock-f1s1": ("p16256", "p16254"),
    "cf:warlock-f1s2": ("p1456", "p2094"),
    "cf:warlock-f1s3": ("p1458", "p2095"),
    "cf:warlock-f1s4": ("p12887",),
    "cf:warlock-f1s5": ("p1457", "cf:warlock-f1c10"),
    "cf:warlock-f1s6": ("cf:warlock-f1c11", "cf:warlock-f1c12"),
    "cf:warlock-binder-f2s0": ("p16348", "p16349"),
    "cf:warlock-binder-f2s1": ("p13903",),
    "cf:warlock-binder-f2s2": ("p13912", "p13913"),
    "cf:warlock-hexblade-f1s0": ("p16257",),
    "cf:warlock-hexblade-f1s1": ("p13669",),
    "cf:warlock-hexblade-f1s2": ("p13962",),
    "cf:warlock-hexblade-f1s3": ("p13679",),
    "cf:warlock-hexblade-f1s4": ("p13721",),
    # Each blade's two, read off each card's own Requirement. #1921.
    "cf:warlock-hexblade-f3s0": ("p16258", "p16259"),
    "cf:warlock-hexblade-f3s1": ("p13670", "p13671"),
    "cf:warlock-hexblade-f3s2": ("p13746", "p13747"),
    "cf:warlock-hexblade-f3s3": ("p13963", "p13964"),
    "cf:warlock-hexblade-f3s4": ("p13680", "p13681"),
    "cf:warlock-hexblade-f3s5": ("p13722", "p13723"),
}

def handed_over() -> frozenset[str]:
    """Every power some feature or choice gives, so nobody picks one. #2442."""
    return frozenset(p for brought in CHOICE_POWERS.values() for p in brought)


def spare_at_wills(cls: str, chassis: str, build: str) -> list[str]:
    """The level 1 at-will attacks a hero may take as one extra, by its page.

    *"You know one extra 1st level at-will attack power from your class"*: not one
    it has already, nor one printed for another kind of the class, nor one that
    needs a companion of another kind. Another pact's is a power of the class. #2442.
    """
    from combat_engine.engine.dsl import REGISTRY
    from combat_engine.engine.types import Usage

    kind = chassis_of(cls, chassis)
    kind = "" if kind == ORIGINAL else kind
    has: set[str] = set()
    for ref, brought in CHOICE_POWERS.items():
        row = REGISTRY.get(ref)
        if row is None or row.cls != cls:
            continue
        leg = leg_named_by(row)
        if cls == "shaman" or (leg in ("", build) and _chassis_map().get(ref, "") == kind):
            has |= set(brought)
    return sorted(
        r for r, p in REGISTRY.items()
        if p.cls == cls and p.level == 1 and p.usage is Usage.AT_WILL
        and p.attack is not None and not p.unfinished and r[1:].isdigit()
        and r not in has and granted_to(r, cls, kind))


#: What `loadout` never deals or draws. The third power of each blade is
#: printed at 7th, and the six options that hand one over would all be dealt:
#: `cf:warlock-hexblade-f6` gives the right one. #1921. `p7240` is a choice
#: declared at level 1, so it could be drawn as a daily, and `p14372` is
#: printed for a hybrid character, which nobody here is. `p5981` is one
#: paragon path's 11th-level feature. The last group is printed for one
#: domain or one feature, and an attack slot could draw it: a utility at a
#: level that gives no utility, and `p12649`, which only lights a room. #1923.
NEVER_DRAWN = frozenset(
    {"p13672", "p13682", "p13724", "p13752", "p13965", "p16260",
     "p7240", "p14372", "p5981",
     "p12636", "p12649", "p12651", "p13600", "p13708", "p13710", "p13941",
     "p13943", "p14231", "p14235", "p14245", "p14248", "p14260", "p14262",
     "p14273", "p14275", "p16418"}) | {
    f"cf:warlock-hexblade-f6s{n}" for n in range(6)}


def settle(powers: Iterable[str], options: Iterable[str], *,
           add: bool = True) -> list[str]:
    """The hand with every choice's powers cut to the choice that was made.

    `loadout` deals every level-0 power of a class, the options nobody took
    included. `options` is what `_build_options` recorded for this hand.
    `add=False` only takes away, for a hand a sheet already holds: a feat may
    have traded one of these. #1923.
    """
    from combat_engine.engine.dsl import get

    hand = list(powers)
    # A second stat block goes where its card goes.
    beside = {p: second_card(p) for p in hand if second_card(p)}
    took = {v for v in map(option_value, options) if v}
    forked = {o for ref, offer in BUILD_OPTIONS.items()
              if ref.startswith("cf:") and not callable(offer) for o in offer}
    brings = dict(CHOICE_POWERS)
    # *"Choose one of the following forms"*: the arms are rows themselves.
    for o in options_for("cf:wizard-arcanist-f0"):
        brings[o] = (o,)
    for o in forked:
        row = get(o)
        if not o.startswith("cf:") and row is not None and row.level == 0:
            brings[o] = (o,)
    # A row dealt to everybody was taken only if the record says so. A row
    # no fork offers, or one dealt to a single leg, was taken if it is held.
    def chosen(ref: str) -> bool:
        if ref in took:
            return True
        row = get(ref)
        one_leg = row is not None and bool(leg_named_by(row))
        return ref in hand and (one_leg or ref not in forked)

    mine = {p for ref, brought in brings.items() if chosen(ref)
            for p in brought}
    others = {p for brought in brings.values() for p in brought} - mine
    out = [p for p in hand if beside.get(p, p) not in others]
    if add:
        out += sorted(p for p in mine if p not in out and get(p) is not None)
    return out


def feats_for(
    cls: str, level: int = 1, build: Build | None = None,
    rng: Random | None = None, powers: list[str] | None = None,
    race: str = "", skills: Sequence[str] = (), worships: str = "",
    options: Sequence[str] = (), like: Character | None = None,
    choose: Callable[[int, str, list[str]], str] | None = None,
) -> list[str]:
    """The feats this character has taken, drawn like its powers are.

    `choose` is a person taking the slot instead: it is told which slot, what would
    be dealt, and everything held so far, and answers with a feat or nothing. So the
    dealer and the hero maker ask one function. `like` is `legal_feats`'s.

    Only feats that are **written**, that are not a card some other feat hands
    over, and whose prerequisite this character **meets** -- so the draw cannot
    hand out a row that does nothing, one the book would not allow, or one that
    is not a choice at all. `choices.legal_feats` is that pool and is shared
    with the advisor; see its docstring for what the "not a card" clause cost
    before it existed.

    Taken one at a time rather than sampled, so that a feat naming another feat
    as its prerequisite can be taken in the same career as the one it needs.
    """
    # Imported for the side effect: this is what registers the rows.
    import combat_engine.content

    from .choices import legal_feats

    pick = rng or Random(0)
    race_ref = race
    held = list(powers or [])

    taken: list[str] = []
    # **Each slot is judged at the level it was TAKEN, not at the final
    # one.** Camille's ruling on `#1135`, second half: *"Then each level
    # should be done iteratively instead of dealt at the end."*
    #
    # This looped `feat_slots(level, race)` times and passed `level` to
    # every call, so a level-10 character's **first** feat was chosen
    # from the pool a level-10 character can see -- including feats whose
    # printed prerequisite it did not meet when that slot was filled.
    #
    # `_feat_levels` is the slot-to-level map and its length is
    # `feat_slots` by construction, checked at every level 1..30 for both
    # a human and everybody else.
    for at in _feat_levels(level, race_ref):
        # **`options` through to the pool, which is what `#1330` came
        # to.** The build options narrow `Character.line`, so a feat
        # gated on heavy armour is refused to an archer marshal whose
        # own option says hide. Empty keeps the old, generous answer.
        #
        # Inside the per-level loop deliberately: Camille's ruling says
        # *"on level up, more feats are selected and should respect the
        # character so far"*, and the options are part of "so far".
        legal = legal_feats(cls, at, build, race_ref, taken=held + taken,
                            skills=skills, worships=worships,
                            options=options, like=like)
        # A caller with no hand is asking about the rules, not about a hero.
        if held:
            broke = cannot_pay(legal, held, taken, cls)
            legal = [f for f in legal if f not in broke]
        dealt = _one_feat(legal, cls, build, pick, held,
                          learned_arms(race_ref, taken), taken,
                          like.chassis if like else "") if legal else ""
        took = choose(len(taken), dealt, held + taken) if choose else dealt
        if not took:
            break
        taken.append(took)
    return sorted(taken)


def _feat_levels(level: int, race: str = "") -> list[int]:
    """The level each feat slot is taken at, in order. `#1148`.

    One at first level and one more at every even level after, which is
    what `feat_slots` counts -- this says *when* rather than *how many*,
    so `feats_for` can score each slot against the character that existed
    when it was filled.

    A human's extra first-level feat is a second entry at **1**, not an
    entry at some later level: the rule gives it at character creation.

    **Its length is `feat_slots(level, race)` and that is the invariant
    worth stating**, because a map one short silently drops a feat and a
    map one long raises on the pool. Verified for every level 1 to 30,
    human and not: 0 disagreements.
    """
    out = [1]
    if race == HUMAN:
        out.append(1)
    out.extend(n for n in range(2, level + 1) if n % 2 == 0)
    return out


def _one_feat(
    legal: list[str], cls: str, build: Build | None, pick: Random,
    known: Sequence[str] = (), owns: Sequence[Weapon] = (), taken: Sequence[str] = (),
    chassis: str = "",
) -> str:
    """One feat from the legal pool -- scored and sampled, or uniform.

    Drawn one slot at a time rather than all at once, which is what
    `feats_for` was already doing and what lets a feat naming another as its
    prerequisite be taken in the same career: the pool is re-scored after each
    pick, so `unlocks_other_feats` pays out and then the feat it unlocked
    becomes legal.
    """
    if not SCORED_CHOICES:
        return pick.choice(legal)
    from .choices import FEAT_TOP, feat_options, sample

    drawn = sample(feat_options(legal, cls, build, known, owns, taken, chassis), pick, top=FEAT_TOP)
    return drawn.ref if drawn is not None else pick.choice(legal)


#: The feats whose printed benefit is *"one weapon of your choice"*, and
#: which CATEGORY each one admits. `""` admits any.
#:
#: **Camille's ruling on `#1538`, verbatim:**
#:
#:   > *"Characters should generally have a primary weapon loadout, and
#:   > potentially a second one to cover some gap. This would be like a
#:   > melee fighter having a greatsword and a backup longbow in case it
#:   > can't close the distance. In this situation, the expertise feat
#:   > should only be for its primary loadout. In some situations, a
#:   > character's primary loadout may be two one handed weapons. If I
#:   > recall correctly, there are some powers which require this. In this
#:   > case, the expertise feat should be for the main hand weapon.
#:   > Optionally, later on it could be for the offhand as well, but in
#:   > most cases the feat is better spent elsewhere."*
#:
#: **For an expertise feat the choice is DERIVED and not drawn**, which is
#: what dissolves `#1538`'s second open question. That issue asked whether
#: a drawn weapon should be scored -- *"a uniform draw will often open
#: something the character cannot use"* -- and for a feat that boosts what
#: is already in hand the ruling answers that it is not a draw at all.
#:
#: **That answer does not carry to a proficiency feat**, and `f178` is the
#: case that showed it: see below. So the entry that is derived here has no
#: pool, and `f178`'s lives in `BUILD_OPTIONS`. `#1538`'s open question is
#: therefore still open for a drawn weapon, and `#1749` records what is and
#: is not priced.
#:
#: **Searched for *"of your choice"* beside *"weapon"* across every printed
#: feat.** `f2624`'s is a superior *implement* and belongs to the
#: `SUPERIOR` table instead; `f3545b` is a power and `f3664` chooses a
#: skill.
#: **`f178` is NOT here, and the quote above is why.** Camille's ruling
#: names the *expertise* feat three times and says nothing about a
#: proficiency feat -- and the two want opposite answers. An expertise feat
#: boosts a weapon you already swing, so the main hand is exactly right.
#: `f178` grants **proficiency**, whose whole printed purpose is a weapon
#: you cannot currently use: resolving it to the main hand grants a
#: permission the character already has.
#:
#: Measured over 24 (class, seed) pairs through `spawn`: **0 weapons
#: opened** before, 24 of 24 after, every one of them superior.
#:
#: **It is inert, not harmful, and the difference took a control.** The
#: first measurement also showed a weapon *lost* in 7 of the 24 and read
#: as a feat that costs a weapon and grants nothing. It is not: `f173` and
#: `f233`, which carry no gear grant of any kind, lose a weapon in the
#: same **7 of 24**. Adding any feat re-rolls the hand, so comparing a
#: character with the feat against one without it compares two different
#: draws. Hold the feat list length fixed or the gear diff means nothing.
#:
#: So `f178` draws from `BUILD_OPTIONS` instead. `#1749`, on Camille's
#: ruling: *"f178 let's you get proficiency in any weapon."*
CHOOSES_A_WEAPON: dict[str, str] = {
    #: *"...light shields and with one military weapon of your choice."*
    "f1960": "military",
}


@cache
def _of_category(want: str) -> frozenset[str]:
    """Every printed weapon ref of that category. `""` is all of them."""
    from combat_engine.db import game

    rows = game().execute(
        "SELECT ref FROM weapon" + (" WHERE category = ?" if want else ""),
        (want,) if want else (),
    )
    return frozenset(ref for (ref,) in rows)


def proficiency(feats: list[str],
                carried: Iterable[Weapon] = ()) -> list[Weapon]:
    """The arms a character's feats let it carry, beyond its chassis.

    "You gain proficiency with all spears" is a **build-time** sentence
    and nothing a `Cast` can answer: the fight opens with the gear
    already in hand, so the clause has no moment to happen in. The feat
    says which base items it opens up in its own header --
    `proficiency=("w3607",)` -- and this is what reads them, the
    way `feats_for` reads the registry rather than keeping a list beside
    it that would go stale.

    A ref nothing carries yields nothing rather than raising. That is the
    honest direction: the row keeps its marker and `blocked.py` keeps
    saying so, where a silent invention would look finished.

    **A copy, and this handed out the module-level object for its whole
    life.** `PRINTED` and `IMPLEMENTS` are process-wide dicts, so a
    character armed from one held the *same* `Weapon` every other character
    in the process held -- and `c.weapon_range`, `c.gains_property` and
    `c.weapon_dice` all edit the weapon in place. Those three say in their
    own docstrings that they need no reader because "`Gear.weapons` holds
    `replace(w)` copies made per character by `chargen.spawn`, never the
    module-level weapons". True of the chassis; false of everything this
    function added.

    What it cost: `f1277` rewrites `w3662`'s range and gives it high crit,
    and it is the *only* row the audit board equips that weapon for.
    Audited three times in one process:

        audit #1: fired= 1 silent=False events=[... 'WeaponChanged']
        audit #2: fired=48 silent=True  events=['PowerResolved']
        audit #3: fired=48 silent=True  events=['PowerResolved']

    The first run rewrote the shared weapon; every later board found the
    rewrite already done, so the verbs announced nothing and the row read
    silent. In a wide sweep that is a coin flip on whether the worker had
    already touched the weapon -- which is #652, 4 silent of 9 sweeps, and
    the reason it was never reproducible narrow. #662.
    """
    from combat_engine.engine.dsl import REGISTRY

    out: dict[str, Weapon] = {}
    for ref in feats:
        declared = REGISTRY.get(ref)
        for want in getattr(declared, "proficiency", ()) or ():
            arm = PRINTED.get(want) or IMPLEMENTS.get(want)
            if arm is not None:
                out.setdefault(arm.ref, replace(arm))
        # **A ref that IS an arm, which is how a chosen one arrives.**
        # `f2624` prints *"one superior implement of your choice"*, so the
        # pick cannot be a header tuple -- it is a `BUILD_OPTIONS` value,
        # and `spawn` already feeds `from_options` into this function. A
        # feat ref never collides with an `iNNNN` one, so this is reached
        # only by a pick. PHB3 p195 is explicit that the feat is what
        # makes the properties work at all: *"If you wield a superior
        # implement and don't have the feat for it, you don't gain the
        # benefits of its properties."*
        # **`PRINTED` as well as `SUPERIOR`, because a chosen WEAPON is
        # not a superior implement.** This looked only in `SUPERIOR`, so
        # `f1960`'s *"one military weapon of your choice"* recorded its
        # pick and opened nothing: measured, `option:f1960:w3640` in the
        # hand and `proficiency` returning an empty list. `#1538` names
        # this half -- *"`chargen.proficiency()` wants to read the chosen
        # option as well as the header"* -- and it is the half the
        # superior-implement work did not need.
        #
        # The no-collision argument above holds for the same reason: a
        # feat ref is `fNNNN` and a weapon ref `wNNNN`, so this branch is
        # still reached only by a pick.
        chosen = SUPERIOR.get(ref) or PRINTED.get(ref) or IMPLEMENTS.get(ref)
        if chosen is not None:
            out.setdefault(chosen.ref, replace(chosen))
        # **"One weapon of your choice" is the MAIN HAND of the primary
        # loadout**, which is Camille's ruling on `#1538` -- see
        # `CHOOSES_A_WEAPON`. Derived rather than drawn, so the same
        # character always makes the same choice and nothing has to score
        # a pool.
        #
        # `carried` arrives in loadout order, so the first member that the
        # feat's category admits IS the main hand: `Gear.main` is "the
        # first weapon that can be swung" off the same list. Asked of the
        # list rather than of `Gear`, because this runs before a `Gear`
        # exists.
        #
        # A caller that passes no `carried` gets exactly the old answer,
        # which is every caller but `spawn`.
        if (want := CHOOSES_A_WEAPON.get(ref)) is not None:
            admits = _of_category(want)
            took = next((w for w in carried if w.ref in admits), None)
            if took is not None:
                out.setdefault(took.ref, replace(took))
    return list(out.values())


def _role(w: Weapon) -> str:
    """What job a weapon is carried for: casting, shooting or swinging."""
    if w.group == "implement":
        return "implement"
    return "ranged" if w.ranged else "melee"


def outfit(
    carried: list[Weapon],
    granted: list[Weapon],
    known: Sequence[str] = (),
    *,
    spent: set[str] | None = None,
    shield: Callable[[list[Weapon]], int] = lambda _arms: 0,
    counts_as: Iterable[tuple[str, str]] = (),
    settled: bool = False,
    wanted: Iterable[str] = (),
    free_hand: bool = False,
) -> list[Weapon]:
    """What the character ends up holding, and what goes on its belt.

    **This is the build choice that used to have nowhere to live.** A granted
    arm was taken in hand only when the character had nothing at all for that
    job, and benched otherwise -- so a fighter that spent its one feat on a
    spiked chain owned the chain, swung the greataxe, and every row gated on a
    flail was dead. The reason given here was that "which of the weapons a
    character *may* carry it actually wields is a build choice, and nothing
    records one". `choices.wield_options` records one.

    The tempting rule is still wrong and is still not what this does. Swing
    whichever hits hardest and a rogue puts its dagger away for the chain,
    taking every light-blade Requirement its own class rows are written against
    with it. So the score counts those rows -- `keeps_class_rows` -- and a
    weapon has to beat them, not ignore them. `known` is what makes that
    possible.

    `spent` names the arms a **feat** opened, which is not the same as
    `granted`: a race trains a character in weapons through the same header
    field, and pricing a racial longsword as a spent feat slot was enough to
    take a ranger's second short sword out of its hand. Defaults to all of
    `granted`, which is right for a caller that has only one kind.

    **The number of arms per job is preserved, and only which ones changes.**
    A ranger carries two short swords -- the same ref twice -- and collapsing
    that to one would turn `Gear.two_weapon` false and every "wielding two
    melee weapons" Requirement with it. `_shield_for` counts the same list to
    decide whether a hand is free, so the count is load-bearing twice over.

    **A power beats a feat's weapon.** An arm takes over a job only when no
    power in `known`, nor the basic swing, gets harder to make for it; otherwise it goes on the
    belt. `shield` says what shield a set of arms leaves room for. #1943.

    `wanted` is what a player took a feat to hold. It goes in the hand, better
    or not, and the page says which powers that costs. #2022.

    `settled` is a player who chose what to hold: a feat's weapon then goes on
    the belt unless there is nothing for its job, or it is `wanted`. #1950, #2113.

    `free_hand`: the other hand is no help with a versatile weapon. #2037.

    Returns the belt; `carried` is edited in place.
    """
    belt: list[Weapon] = []
    if settled or not SCORED_CHOICES:
        for arm in granted:
            if any(w.ref == arm.ref for w in carried):
                continue
            if settled and arm.ref in set(wanted):
                belt += [w for w in carried if _role(w) == _role(arm)]
                carried[:] = [arm, *(w for w in carried if _role(w) != _role(arm))]
                continue
            if any(_role(w) == _role(arm) or (
                    w.as_implement and _role(arm) == "implement") for w in carried):
                belt.append(arm)
            else:
                carried.append(arm)
        return belt

    from .choices import beats, hand_to_spare, wield_options

    wanted = set(wanted)
    bought = ({w.ref for w in granted} if spent is None else set(spent)) | wanted
    # Every arm the character may use, by the job it does. Duplicates inside
    # `carried` are kept -- see the docstring; a granted one that duplicates
    # something already owned is not a second option.
    pool: dict[str, list[Weapon]] = {}
    for arm in carried:
        pool.setdefault(_role(arm), []).append(arm)
    jobs = list(pool)
    owned = {w.ref for w in carried}
    casts = any(w.as_implement for w in carried)
    for arm in granted:
        if arm.ref in owned:
            continue
        owned.add(arm.ref)
        job = _role(arm)
        # **Only a weapon a feat bought competes for a hand that is full.**
        # Camille's rule is about the feat -- "if the character has taken the
        # feat, it should almost certainly be taking that weapon as well" --
        # and a race costs nothing, so its weapon has no claim on a hand the
        # chassis already filled. Left competing, a racial longsword displaced
        # a ranger's short sword on score alone and took **36 ranger rows**
        # out of the audit's reach with it. It still fills an empty job, which
        # is what this function always did with a granted arm.
        if job in pool and arm.ref not in bought:
            belt.append(arm)
            continue
        # A blade that is cast through wants no staff beside it, and is not put
        # away for a weapon that cannot do both. #2045.
        if casts and not arm.as_implement and not arm.ranged and arm.ref not in wanted:
            belt.append(arm)
            continue
        # **Nor does a feat's, unless it is the better weapon** or a power of
        # the hero's own cannot be made without it. A net took the hand from a
        # longsword for having cost a feat. #2022.
        own_arms = [w for w in carried if _role(w) == job]
        # Nor one that fills the hand this hero keeps empty: a ward asks for it.
        if (free_hand and "two-handed" in arm.properties and arm.ref not in wanted
                and any("two-handed" not in w.properties for w in own_arms)):
            belt.append(arm)
            continue
        # Fists need no hand, so they put no weapon away. #1966. Nor does a symbol or a
        # ki focus, which is worn and works from the belt as well. #1968.
        if own_arms and (arm.natural or arm.worn) and arm.ref not in wanted:
            belt.append(arm)
            continue
        if (job != "implement" and own_arms and arm.ref not in wanted
                and not beats(arm, own_arms, shield, hand_to_spare(carried, free_hand))
                and not any(gear_cost(ref, own_arms, (), 0, counts_as) >= NEVER
                            > gear_cost(ref, [arm], (), 0, counts_as)
                            for ref in known if ref in _asks_for_gear())):
            belt.append(arm)
            continue
        pool.setdefault(job, []).append(arm)

    # Hands per job: what the chassis already filled, and one for a job it had
    # nothing for -- which is the old behaviour for that case, kept.
    hands = {
        role: max(1, sum(1 for w in carried if _role(w) == role)) for role in pool
    }
    # **A declared matching pair is not displaced.** Camille's call on
    # `#727`, asked twice and reaffirmed after the measurement below:
    #
    #   > *"A"* -- keep a matching pair over a single better weapon, for
    #   > the builds whose whole premise is two weapons.
    #
    # Four legs declare the **same ref twice** -- the tempest fighter and
    # the ranger's two-blade, marauder and companion -- and that duplicate
    # is the leg saying what it is for. The ranking did not know: at level
    # 10 a marauder carries three feat-bought arms, the two best of them
    # outrank a short sword, and **both** twins went on the belt. The
    # build whose premise is two matching blades held a whip and a
    # garrote.
    #
    # Measured through `outfit` at the two levels:
    #
    #     L1   carried=[w3611, w3611]  granted=[whip]
    #          held=[whip, w3611]                 one twin survives
    #     L10  carried=[w3611, w3611]  granted=[garrote, flail, whip]
    #          held=[whip, garrote]               neither does
    #
    # **Read off `carried`, not off the `Build`.** `outfit` is handed the
    # list rather than the leg, and a duplicated ref in it *is* the
    # declaration -- the same fact, one layer nearer the decision, and it
    # keeps this function taking no new argument.
    pairs = {
        role: ref
        for role in pool
        for ref in {w.ref for w in carried if _role(w) == role}
        if sum(1 for w in carried if w.ref == ref and _role(w) == role) > 1
    }
    asks = [BASIC, *(ref for ref in known if ref in _asks_for_gear())]
    waived = tuple(counts_as)
    own = {role: [w for w in carried if _role(w) == role] for role in pool}
    # What fills each job so far; a job not reached yet still has its own.
    filled = {role: list(arms) for role, arms in own.items()}

    def costs(jobs: dict[str, list[Weapon]]) -> list[int]:
        arms = [w for _job, those in sorted(jobs.items()) for w in those]
        rest = [w for w in (*carried, *granted)
                if all(w.ref != a.ref for a in arms)]
        room = shield(arms)
        # What the hands hold first; the belt only for what they cannot do.
        near = [gear_cost(ref, arms, (), room, waived) for ref in asks]
        return [cost if cost < NEVER
                else NEVER + gear_cost(ref, arms, rest, room, waived)
                for ref, cost in zip(asks, near, strict=True)]

    held: list[Weapon] = []
    for role, arms in sorted(pool.items()):
        ranked = wield_options(arms, bought, list(known))
        order = {choice.ref: i for i, choice in enumerate(ranked)}
        # The pair first, then the ranking. A leg that declared no pair is
        # untouched, which is 95 of the 99 legs.
        pair = pairs.get(role, "")
        arms.sort(key=lambda w: (w.ref != pair,
                                 order.get(w.ref, len(order)), w.ref))
        keep = hands[role]
        trial = {**filled, role: arms[:keep]}
        if not any(w.ref in wanted for w in arms[:keep]) and any(
                new > old for new, old in
                zip(costs(trial), costs(filled), strict=True)):
            mine = {id(w) for w in own[role]}
            arms.sort(key=lambda w: id(w) not in mine)
            keep = len(mine)
        filled[role] = arms[:keep]
        held.extend(arms[:keep])
        belt.extend(arms[keep:])
    # **A ref cannot be held and stowed at once.** `Gear.stowed` is a set of
    # refs, so a ranger's second short sword going on the belt stowed the twin
    # in its hand as well -- two arms became one and `two_weapon` went false.
    # Anything already in hand is simply not on the belt.
    in_hand = {w.ref for w in held}
    # In the leg's own order of jobs, which `lead_with` settles a tie by: an
    # archer's bow comes before its sword. #2093.
    held.sort(key=lambda w: jobs.index(_role(w)) if _role(w) in jobs else len(jobs))
    carried[:] = held
    return [w for w in belt if w.ref not in in_hand]


def _stock_quiver(gear: Gear | None) -> None:
    """Put ordinary ammunition in the quiver for each launcher owned.

    Camille's ruling on `#520`, 2026-10-28: a character with mundane
    ammunition has **50** of it. The number is supplied rather than printed
    and `ammunition.MUNDANE` carries the quote.

    **One entry per *kind*, not per weapon.** A character holding two bows
    does not carry two separate bundles of arrows, and `loaded` walks the
    quiver looking for something that `fits` the launcher's group -- so a
    second entry of the same kind would simply never be reached. Keyed off
    `FIRES`, the printed launcher-to-ammunition table.

    **Weapons, not `held`.** A stowed crossbow still has bolts; what decides
    whether ammunition is carried is owning the launcher, not having it in
    hand this second.

    Does nothing for a character that fires nothing, which is most of them:
    `FIRES` has three entries and every melee weapon and implement is absent
    from it.
    """
    from combat_engine.engine.ammunition import FIRES, MUNDANE
    from combat_engine.engine.components import Ammo

    if gear is None:
        return
    kinds = {FIRES[w.group] for w in gear.weapons if w.group in FIRES}
    have = {a.kind for a in gear.quiver}
    for kind in sorted(kinds - have):
        gear.quiver.append(Ammo(ref="", kind=kind, count=MUNDANE))


#: How many consumables a dealt character carries. Camille's ruling on
#: `#1233`, 2026-11-10, verbatim:
#:
#:   > *"For characters generated automatically, for now let's just give
#:   > them two random potions of their level or lower. For player
#:   > generated characters don't do that. We'll actually have item
#:   > shopping."*
#:
#: So this is the **automatic** path only. There is no player-driven path to
#: exclude yet (`#793`), which is why nothing here tests for one -- the
#: second half of the ruling constrains whoever builds that.
DEALT_CONSUMABLES = 2


#: The recipe rungs, each of which has an executioner walk in with one
#: more vial of a poison it knows.
#:
#: The other half of the card `BUILD_OPTIONS["cf:assassin-executioner-f3"]`
#: deals the recipes for. Each rung prints both halves in one breath --
#: *"you learn the recipe for another 1st-level assassin poison... during
#: an extended rest, you can now prepare two vials"* -- which is why the
#: three rows shared one symbol: a recipe with nowhere to prepare it is
#: inert and a vial allowance with no recipe is empty.
#:
#: **Prepared, not conjured.** The card's vials come out of an extended
#: rest and a dealt character has had one, exactly as it has had its
#: ammunition counted out and its potions bought. That is Camille's
#: ruling on `#520` applied one item over: a dealt character carries the
#: consumables its own sheet says it would have.
POISON_VIALS: tuple[str, ...] = (
    "cf:assassin-executioner-f3",
    "cf:assassin-executioner-f9",
    "cf:assassin-executioner-f13",
)


def brewed(held: set[str], records: Iterable[str]) -> dict[str, str]:
    """One vial per poison rung held, by rung, of a recipe this character knows.

    What the sheet says is ready, and a draw for a rung nobody has chosen for, which
    goes by the recipes known and so is the same in every fight. Empty
    when the character holds no rung or knows no recipe -- both of which are
    every character that is not an executioner. #2111.

    **Drawn rather than taken in order**, so a character holding two
    recipes and two rungs is not always carrying two of the first one.
    `rng.choice` per vial and not `sample`: the card says how many vials,
    not how many *different* ones, and two of the same poison is a legal
    and sometimes sensible preparation.
    """
    records = set(records)
    start = "option:cf:assassin-executioner-f3:"
    knows = sorted(c[len(start):] for c in records if c.startswith(start))
    if not knows:
        return {}
    rng = Random(":".join(knows))
    out: dict[str, str] = {}
    for rung in POISON_VIALS:
        if rung in held:
            drawn = rng.choice(knows)
            out[rung] = next((r for r in knows if f"ready:{rung}:{r}" in records), drawn)
    return out


#: The book a bladesinger writes into rungs, and the level each caps its pick at.
#:
#: Three cards, each *"you add two wizard encounter attack powers to your
#: spellbook"* with a level ceiling and the clause this table's other
#: half is about: *"the two function as daily attack powers for you"*.
#:
#: **A `BUILD_OPTIONS` entry that is a function**, `_book_pool`: the pool is a whole
#: class's encounter attacks at or below a level, and the ceiling is the only thing the
#: card adds to it. Its picks are drawn apart from the other choices, since no two rungs
#: may write the same one, and a sheet keeps them like any other choice. #2466.
#: **Seven rungs, not three, and the four added are paragon and epic.**
#: `-f17`, `-f19`, `-f22` and `-f23` print the identical sentence with
#: ceilings of 13, 17, 23 and 27, and all four carried
#: `chargen.spellbook(encounter_as_daily=)` -- naming this table, which
#: already did the whole of what they ask. The purest case in this
#: chassis work of a marker naming a facility that exists.
#:
#: **They are not inert, which is why they are worth adding rather than
#: deferring to `#484`.** The ceiling is *"of 13th level or lower"*, and
#: `_spellbook_picks` queries `level<=cap`, so a cap of 13 draws from the
#: heroic wizard encounter attacks that **are** imported. A paragon
#: bladesinger therefore gets two real powers per rung today, where a
#: card reading *"a 15th-level poison"* exactly could not -- which is the
#: line between these four and the executioner's four.
#:
#: The pool is distinct across the whole book (*"two NEW powers"*), so
#: seven rungs take fourteen different rows and the later ones are the
#: first to run short. `drivers.bladesinger_book` measures that.
SPELLBOOK: dict[str, int] = {
    "cf:wizard-bladesinger-f2": 1,
    "cf:wizard-bladesinger-f11": 3,
    "cf:wizard-bladesinger-f14": 7,
    "cf:wizard-bladesinger-f17": 13,
    "cf:wizard-bladesinger-f19": 17,
    "cf:wizard-bladesinger-f22": 23,
    "cf:wizard-bladesinger-f23": 27,
}


def _book_pool(ref: str) -> tuple[str, ...]:
    """What one rung of the book may be written from: the class's encounter attacks up to
    its ceiling, those that can be used."""
    from combat_engine.db import game
    from combat_engine.engine.dsl import get

    return tuple(sorted(
        r for r, in game().execute(
            "select ref from power where class='Wizard' "
            "and usage='encounter' and kind='Attack' "
            "and level>0 and level<=?", (SPELLBOOK[ref],))
        if (row := get(r)) is not None and not row.unfinished))


BUILD_OPTIONS |= {_rung: partial(_book_pool, _rung) for _rung in SPELLBOOK}
OPTION_PICKS |= dict.fromkeys(SPELLBOOK, 2)


def power_level(ref: str) -> int:
    from combat_engine.engine.dsl import get

    row = get(ref)
    return row.level if row is not None else 0


def book_ready(records: Iterable[str]) -> dict[str, str]:
    """Which spell of each rung is ready, by rung: the player's (`ready:`), or the first.

    Its page prints how many a day: one at 1st level, two at 5th and three from 9th on.
    And *"you cannot prepare more than one attack power ... of any given level on the
    same day"*, so a rung whose two are of a level that is taken has none. #2498.
    """
    records = set(records)
    out: dict[str, str] = {}
    for rung in SPELLBOOK:
        wrote = sorted(c[len(f"option:{rung}:"):] for c in records
                       if c.startswith(f"option:{rung}:"))
        taken = {power_level(ref) for ref in out.values()}
        free = [ref for ref in wrote if power_level(ref) not in taken]
        if free and len(out) < 3:
            out[rung] = next((r for r in free if f"ready:{rung}:{r}" in records), free[0])
    return out


def _spellbook_picks(held: Iterable[str], rng: Random,
                     said: Mapping[str, Sequence[str]]) -> dict[str, list[str]]:
    """Two wizard encounter attack powers per rung held, by rung. `said` is the player's.

    **Distinct across the whole spellbook**, not merely within a rung:
    the later cards say *"two NEW wizard encounter attack powers"*, so a
    rung may not hand over one an earlier rung already wrote in. Drawn
    lowest rung first so the ceilings nest the way the levels do.
    """
    out: dict[str, list[str]] = {}
    taken = {r for refs in said.values() for r in refs}
    for ref in sorted(set(held) & set(SPELLBOOK), key=lambda r: SPELLBOOK[r]):
        got = list(said.get(ref, ()))[:2]
        pool = [r for r in _book_pool(ref) if r not in taken]
        # Of the best level it may: two of one level are never ready on the same day.
        best = [r for r in pool if power_level(r) == SPELLBOOK[ref]]
        pool = best if len(best) >= 2 else pool
        if len(got) < 2 <= len(got) + len(pool):
            got += rng.sample(pool, 2 - len(got))
            taken.update(got)
        if got:
            out[ref] = sorted(got)
    return out


#: **Mundane kit a character needs to do its own job.** Camille's ruling on
#: `#1324`, asked because one row's Requirement names a piece of ordinary
#: equipment and no character ever held one:
#:
#:     "characters at 1st level start with 100gp. We can actually model
#:      that later. For now, yes give the character a musical instrument
#:      (I assume it's a bard?) It should be dealt the same way mundane
#:      arms and armor are dealt. Divine characters should start with a
#:      holy symbol. Characters should get the things necessary to do
#:      their jobs."
#:
#: So the test is the last sentence: a character gets the kit its own
#: printed rows require. Two needs today.
#:
#: **Dealt like arms and armour means dealt off the chassis, deterministic
#: and unconditional** -- not drawn and not left to a scene. That is also
#: the only safe way to add it: `#1334` is the measurement of what a new
#: *draw* costs, and this consumes no rng at all, so no other dealer moves.
#:
#: **The 100gp is deliberately not modelled**, per the ruling's own first
#: sentence. A purse and a price list is a bigger change and this is the
#: part the rows need.
#:
#: Keyed by race ref as well as class, because the row that asked is
#: **racial** -- `p15845` is `r62`, not the bard Camille guessed. The
#: parallel to a printed arms line is therefore the race's line, not a
#: class's.
KIT_BY_RACE: dict[str, tuple[str, ...]] = {
    #: `i247`, a drum -- the first of the five printed instruments, which
    #: is reproducible where a draw would not be. Any of `INSTRUMENTS`
    #: satisfies the Requirement, so which one is dealt carries no
    #: mechanical weight. `p15845`.
    "r62": ("i247",),
}

#: The five mundane instruments the `Equipment` import carries, by ref.
#: *"You must be playing a musical instrument"* is satisfied by any of
#: them, so a row asks the set rather than the one that was dealt.
#:
#: `#876` imported `Category = 'Equipment'` (233 rows) and is what gave
#: these refs at all; before it the instrument this card needs did not
#: exist to be asked for.
INSTRUMENTS: tuple[str, ...] = ("i247", "i248", "i249", "i250", "i251")

#: The mundane holy symbol. Camille: *"Divine characters should start with
#: a holy symbol."*
#:
#: **Dealt only to a divine character that is not already holding one**,
#: which is three of the five: `cleric` and `paladin` carry `HOLY_SYMBOL`
#: in their printed arms line as an implement, and `avenger`, `invoker`
#: and `runepriest` carry a rod, a staff and nothing respectively. So this
#: fills the gap without touching a printed proficiency line -- the
#: printed row wins, and a carried symbol is kit rather than a claim about
#: what the page trains them in.
HOLY_SYMBOL_KIT = "i192"


def kit_for(cls: str, race: str, holding: Iterable[str]) -> tuple[str, ...]:
    """The mundane kit this character needs, by item ref. `#1324`.

    `holding` is what it already has -- weapon slugs and carried refs
    together -- so a class whose printed arms line already includes a holy
    symbol is not handed a second one.

    Deterministic and rng-free, which is the whole shape of it: see
    `KIT_BY_RACE` for why a draw here would be the wrong mechanism and
    `#1334` for what one costs.
    """
    out: list[str] = list(KIT_BY_RACE.get(race, ()))
    if power_source(cls) == "divine" and not any(
        "holy" in str(h) for h in holding
    ):
        out.append(HOLY_SYMBOL_KIT)
    return tuple(out)


def _stock_consumables(
    gear: Gear | None,
    powers: Powers | None,
    level: int,
    rng: Random,
    pinned: tuple[str, ...] | None = None,
) -> None:
    """Put two consumables of this character's level or lower on its person.

    **Why this exists at all.** `treasure` deals the three enhancement
    categories -- `attack_damage`, `ac`, `defences` -- because its job is to
    stop a character running its own numbers cold. A consumable carries no
    `enh_to`, so all 118 of them sat outside that pool by construction and
    **nobody was ever dealt one**, which left `c.consume_item()`'s ten rows
    and `chargen.deals_consumables`' rows with no character who could hold
    what they are about. `#877` asked whether that should change and was
    closed without an answer; `#1233` is the answer.

    **Carried, not worn.** `Gear.carried` is a list of refs rather than
    `Magic` objects in `worn`: a slot holds one thing for the whole fight
    and a potion occupies no slot, there can be two of the same kind, and it
    is spent rather than taken off. That is the second of `#877`'s two
    questions, which was mine rather than Camille's.

    **Both one-use categories, which took a second ruling.** The first said
    "potions" and this drew `Consumable` alone, 118 items. Measured against
    the ten rows the change was for, **seven of them are explicitly about
    *alchemical* items** -- "an alchemical item in hand", "+2 to attack
    rolls with alchemical items" -- so the narrow reading unblocked three at
    most. Camille, asked again with that count, 2026-11-10:

      > *"ah, random from any consumable"*

    So the pool is `Consumable` **and** `Alchemical Item`: 193 items, still
    two of them per character, so nobody is stronger than the first ruling
    intended.

    **Level or lower, off `item_step`.** An item's level lives there and not
    on `item`, so the join is the same one `treasure` makes. Measured over
    the corpus: 18 of the 193 are available at level 1, 103 by level 5, all
    193 by level 10 -- so the pool is never empty, and **every one of the
    193 has at least one declared block**, meaning a dealt item is never an
    inert object.

    **Sampled without replacement, and never two of a kind.** This first
    fell back to `rng.choice` repeats on a pool smaller than two, reasoning
    that two of the same potion is a legitimate hand. **It is not a hand
    this engine can play**: a block's budget is its printed `usage=`, so
    `i3309p1` is `daily` and `usable` returns `(False, 'expended')` after
    the first drink -- the second copy sits in `carried` undrinkable. The
    object ought to be the budget for a consumable rather than the power
    line, and that is a ruling and a wider change, so `#1238` holds it.

    Measured, the branch was also dead: the pool is **18 at level 1**, 26 at
    2, 49 at 3, all 193 by level 10 -- never below two. So it was dead code
    whose only possible output was a broken hand, which is worse than no
    fallback. `min(DEALT_CONSUMABLES, len(pool))` deals fewer instead, and
    no path can now mint a copy that cannot be drunk.

    **And its blocks go into `Powers.known`, which is what makes it an item
    rather than a souvenir.** Carrying a potion that cannot be drunk was the
    first half of this ruling and it moved no row: the ten rows are about
    *using* an alchemical item, so the facility they name is a usable one.
    `equipment.equip` does the same three lines for a worn item and
    `_blocks_of` is the same declared-only filter `treasure` uses -- a
    `Powers.known` holding an undeclared ref is a card the engine cannot
    resolve.

    **Not through `equip`,** deliberately. That lays enhancement, defence
    mods and a crit rider off the item's columns and files it in a `worn`
    slot, all four of which are wrong for a thing on your belt. The powers
    loop is the only part of it a carried item wants.

    Takes `rng` rather than reaching for module state, so a dealt character
    stays reproducible from its seed. That is the same contract
    `_pick_item` keeps.
    """
    from combat_engine.db import game

    if gear is None:
        return
    # **A pin is a record, so it is put back rather than re-dealt.** The
    # `#1101` argument, one field over: a party dealt fresh potions each
    # fight walks into every encounter with different ones, and a drunk
    # one comes back. No pin means nobody is tracking this character
    # across a day, which is every single-encounter caller.
    if pinned is not None:
        gear.carried.extend(pinned)
        _offer_carried(gear, powers, pinned)
        return
    picks = deal_consumables(level, rng)
    gear.carried.extend(picks)
    _offer_carried(gear, powers, picks)


def deal_consumables(level: int, rng: Random) -> tuple[str, ...]:
    """Two one-use items of this level or lower, by entry ref.

    **Public and separate from `_stock_consumables`, because there are two
    callers and one pool.** This one puts them straight onto a board;
    `story.Party.of` pins them on a `Sheet` instead, so a party holds the
    same potions all day and a drunk one stays drunk. Both need the same
    query and the same ruling, and a second copy of the SQL is the drift
    fault this tree keeps paying for.

    The pool, the sampling and the levels are documented on
    `_stock_consumables`, which is where the ruling is quoted.
    """
    from combat_engine.db import game

    pool = [
        row["ref"]
        for row in game().execute(
            "SELECT DISTINCT i.ref FROM item i JOIN item_step s ON s.ref = i.ref "
            "WHERE i.category IN ('Consumable', 'Alchemical Item') "
            "AND s.level <= ? ORDER BY i.ref",
            (level,),
        )
    ]
    if not pool:
        return ()
    return tuple(rng.sample(pool, min(DEALT_CONSUMABLES, len(pool))))


def _offer_carried(
    gear: Gear, powers: Powers | None, items: Sequence[str]
) -> None:
    """Put each carried item's own rows into `Powers.known`.

    The three lines `equipment.equip` does for a worn item, and what makes
    a carried one an item rather than a souvenir: the ten rows `#1233`
    unblocks are about *using* an alchemical item, so a list of refs no
    menu offers moves none of them.

    Its own function because both arms of `_stock_consumables` need it --
    the dealt one and the pinned one -- and a second copy is the drift
    fault this tree keeps paying for.

    **Not through `equip`,** deliberately: that lays enhancement, defence
    mods and a crit rider off the item's columns and files it in a `worn`
    slot, all four wrong for something on your belt. The powers loop is
    the only part of it a carried item wants.

    `_blocks_of` is the declared-only filter `treasure` uses -- a
    `Powers.known` holding an undeclared ref is a card the engine cannot
    resolve.
    """
    if powers is None:
        return
    for item in items:
        for block in _blocks_of(item):
            if block not in powers.known:
                powers.known.append(block)


def _stock_thrown(gear: Gear | None) -> None:
    """Record how many copies of each throwable weapon the character has.

    Camille's ruling on `#520`, 2026-10-28: **5**, where mundane ammunition
    is 50. `ammunition.THROWN` carries the quote and the reason the two
    numbers differ.

    **Keyed by weapon ref, one entry per throwable owned** -- unlike the
    quiver, which is one entry per *kind*, because two bows draw on one
    bundle of arrows and two throwables are two different weapons with two
    separate counts.

    `Weapon.thrown` is the test and it is the printed field: 17 weapons
    carry a thrown range and the rest carry `None`, so no vocabulary is
    invented here either. `weapons` rather than `held` for the same reason
    as the quiver -- a stowed javelin is still carried.

    Never overwrites a count that is already there, so a character rebuilt
    mid-fight does not get a refilled set of spares.
    """
    from combat_engine.engine.ammunition import THROWN

    if gear is None:
        return
    for arm in gear.weapons:
        if arm.thrown is not None:
            gear.thrown_left.setdefault(arm.ref, THROWN)


def hands_over(feat: str) -> bool:
    """Does this feat bring a card of its own and take a power for it?"""
    from combat_engine.engine.dsl import REGISTRY

    trade = getattr(REGISTRY.get(feat), "swap", None)
    return trade is not None and not trade.pool


def tradable(trade: Any, powers: Iterable[str], cls: str = "",
             keep: frozenset[str] = frozenset()) -> list[str]:
    """The powers of a hand that this trade may take."""
    from combat_engine.engine.dsl import REGISTRY, augmentable

    return [
        p
        for p in powers
        # **`keep` is off the table before anything else is asked.**
        # A caller that has pinned a card is not offering it, so it
        # cannot be the one traded away -- see `power_swap`'s note.
        if p not in keep
        and (row := REGISTRY.get(p)) is not None
        # A power with no level is a class feature or comes with one, and no
        # card trades those. #2058.
        and row.level >= max(1, trade.level)
        and (trade.pool != "class" or not cls or row.cls == cls)
        and (trade.usage is None or row.usage is trade.usage)
        # A utility is a row with nothing to attack with, which is how
        # `spellbook` tells the two apart as well.
        and (row.attack is None) is trade.utility
        # **The card names the outgoing half too.** "Swap one of your
        # augmentable at-will attack powers for an augmentable
        # at-will attack power" -- both, so the filter is on both.
        # `dsl.augmentable` is the reader; 56 of the 78 say it in the
        # body, where no header filter could see it.
        and (not trade.augmentable or augmentable(p))
    ]


def cannot_pay(feats: Iterable[str], powers: Iterable[str], taken: Iterable[str],
               cls: str) -> set[str]:
    """Of these feats, those whose own card has to be traded for by a hero with
    nothing to trade. `powers` have not yet paid for `taken`. #2023."""
    from combat_engine.engine.dsl import REGISTRY

    left = power_swap(list(powers), list(taken), cls=cls)
    return {f for f in feats if hands_over(f)
            and not tradable(REGISTRY[f].swap, left, cls)}


def deal_fork(race: str, feats: Iterable[str], key: str, chosen: str = "",
              also: str = "") -> set[str]:
    """Which of a race's "choose one" rows a character has, as `manifest:` records.

    Pinned when the character is made. Left to `spawn` it was drawn off each
    fight's seed, so a hero changed between fights. #1990. `chosen` is a
    player's own answer, and comes first. `also` is the one a feat adds. #2448.
    """
    line = RACES.get(race)
    if line is None or not line.fork:
        return set()
    legs = list(line.fork)
    Random(f"{key}:{race}:racial").shuffle(legs)
    legs.sort(key=lambda leg: (leg != chosen, leg != also))
    more = sum(1 for f in feats if f in MORE_MANIFESTATIONS)
    return {f"manifest:{race}:{leg}" for leg in legs[:1 + more]}


def power_buys(powers: list[str], feats: Iterable[str], level: int, build: Build,
               key: str, *, record: set[str] | None = None,
               choose: Callable[[str, str, list[str], str], str] | None = None,
               skills: Iterable[str] = (), cls: str = "",
               race: str = "") -> list[str]:
    """The hand with what its feats buy outright: "choose one attack power, you gain it".

    `loadout` deals this for a hero with no hand yet. A sheet's hand is dealt before its
    feats, so without this such a feat gave a party's hero nothing. #2448.

    `skills` is what the hero is trained in, for the two that teach a skill power.
    #1614.
    """
    from combat_engine.engine.dsl import REGISTRY
    from combat_engine.engine.types import Keyword

    out, feats = list(powers), list(feats)
    opened = {s.lower() for s in skills}
    for ref in feats:
        if wider := getattr(REGISTRY.get(ref), "skill_powers", None):
            opened |= {s.lower() for s in wider.as_trained}
    for ref in feats:
        grant = getattr(REGISTRY.get(ref), "power_choice", None)
        taught = getattr(REGISTRY.get(ref), "skill_powers", None)
        if grant is not None and grant.extra > 0 and level >= grant.at:
            word, words = class_word(grant.cls), {class_word(grant.cls)}
            refused: frozenset[str] = frozenset()
        elif taught is not None and taught.extra > 0 and opened:
            word, words = cls, opened
            refused = _refused_by_prereq(cls, level, build.name, race, opened)
        else:
            continue
        offer = sorted(
            p.ref for p in REGISTRY.values()
            if p.cls.lower() in words and 0 < p.level <= level
            and (p.attack is None) is (grant is None)
            and p.ref not in out and p.ref not in refused and re.fullmatch(r"p\d+", p.ref)
            and (WILD_SHAPE in out or Keyword.BEAST_FORM not in (p.keywords or ()))
            and not (p.todo or p.obsolete or p.declined or p.defect))
        if not offer:
            continue
        took = _best_of(offer, 1, word, build, Random(f"{key}:{ref}:buys"))[0]
        if choose is not None:
            took = choose(ref, "buy", [took, *(p for p in offer if p != took)], took)
        out.append(took)
        if record is not None:
            record.add(f"bought:{ref}:{took}")
    return out


def power_swap(powers: list[str], feats: list[str], *,
               cls: str = "", level: int = 0,
               multiclass: str = "",
               record: set[str] | None = None,
               pinned: Iterable[str] = (),
               keep: frozenset[str] = frozenset(),
               makes: Callable[[str], bool] = lambda _ref: True,
               choose: Callable[[str, str, list[str], str], str] | None = None,
               ) -> list[str]:
    """The hand that is left after the feats that trade a card for one.

    `choose(feat, "out" or "in", offer, usual)` asks a player which power goes, and
    which one comes where the feat lets them pick. Nothing back for "in" means nobody
    said, and that trade is left for the fight to draw, as it is with no `choose`. #2448.

    "You can swap one of your 3rd-level or higher encounter attack powers
    for this one" is an exchange made when the character is built. The
    card arrives with the feat -- its body hands it over -- and this is
    the other half: something goes back.

    The **lowest** qualifying power goes, which is the one a player gives
    up, and ties break by ref so that the same seed deals the same
    character twice. A feat whose trade finds nothing to take costs
    nothing, which is what happens to a character too junior to have one.

    **And for `Swap.pool`, something also comes in.** `#1114`'s four rows
    print no card of their own -- *"choose one martial daily attack power
    of your level or lower from your class"* -- so the incoming power is
    drawn from the class list rather than handed over by the feat. Drawn
    at the **same level and usage** as the power going out, which is the
    printed *"of the same level"*, and excluding what the character
    already knows, because a trade for a card already in hand is not a
    trade.

    **`keep` pins a card so it is never the one given up**, and it exists
    for a measuring harness rather than for a character. `audit.board`
    composes a hand out of the row under test plus *every* level-0 feature
    of its class -- a hand no real character holds -- and six of those
    features carry a `Swap`:

        cf:warlock-binder-f15/f18/f23      Swap(level=1, DAILY, pool='class')
        cf:paladin-blackguard-f18/f21/f23  Swap(level=1, DAILY, pool='class')

    The only level>=1 daily in that hand is usually the row being measured,
    so `min(pool)` picked it and the board traded away its own subject. 92
    warlock and paladin dailies were unusable for that reason and reported
    as "a Requirement the board cannot meet".

    **Here rather than in the harness**, and the alternative was measured:
    composing the hand without the swapping features changes what *every*
    warlock and paladin row is audited against, and feeding the trade a
    decoy daily rescues only 86 of the 92 -- six rows have fewer than three
    same-class dailies sorting before them and cannot be rescued by a decoy
    at all. Pinning the one card changes exactly the 92.

    `makes` refuses an incoming card the character's gear cannot use. #1943.

    Empty by default, so every existing caller gets precisely the old
    behaviour -- the contract `cls` and `level` already state one line up.

    **No stream, and the pick is the highest-rated rather than random.**
    Every other dealer here takes an rng of its own so that dealing a
    character cannot move the dice the fight is about to roll. This needs
    none: `ratings.score` is a static table, so the choice is
    deterministic for a given hand and the character is reproducible
    without one. It also answers the printed *"you **can** swap"* the way
    the removal half already does -- by making the beneficial trade -- and
    a default of "do not swap" would leave four drawable feats inert,
    which this repo treats as a fault rather than a safe no-op.

    `cls` and `level` are keyword-only and default to nothing, so a caller
    that does not pass them gets exactly the old behaviour and a `pool`
    row finds no pool to draw from. That is the honest direction and the
    same one `chargen.proficiency` takes about itself: the row does nothing
    and keeps its marker, where an invention would look finished.
    """
    from combat_engine import ratings
    from combat_engine.engine.dsl import REGISTRY, augmentable

    out = list(powers)
    # **Class features trade too, and only feats were read.** Ten class
    # features print *"you can gain a new attack power of your level or
    # lower. If you do so, this new power must replace one of the daily
    # attack powers you already have from your class"* -- the same
    # exchange, declared the same way, on a row that arrives in `powers`
    # rather than in `feats`. They carried `chargen.power_swap(daily)`
    # and `power_swap(encounter)` for it, which named this facility while
    # this loop could not see them. `#1276`.
    #
    # Scoped to `cf:` rather than all of `powers`, so an ordinary power
    # growing a `swap=` header later does not silently start trading.
    was = list(pinned)
    for ref in (*feats, *(p for p in powers if p.startswith("cf:"))):
        trade = getattr(REGISTRY.get(ref), "swap", None)
        if trade is None:
            continue
        # **A pinned record wins over the draw, which is the whole of
        # `#1707`.** A sheet that has been re-tuned carries its own
        # answer for this feat; re-deriving would read the original back
        # in the hand and trade it away again, undoing the choice a human
        # made. So the pair is replayed rather than redrawn.
        #
        # Keyed per FEAT, not all-or-nothing: a sheet pinned for `f2441`
        # and silent about `f2445` deals the second normally, which is
        # what a save written before one of the two was ever offered
        # needs.
        held = next(
            (c.split(":", 2)[2] for c in was
             if c.startswith(f"swapped:{ref}:")),
            "",
        )
        if held:
            old_gone, _, old_took = held.partition("+")
            if old_gone and old_took:
                live = f"option:{ref}:{old_took}" in was
                if record is not None:
                    record.add(f"swapped:{ref}:{old_gone}+{old_took}")
                    if live:
                        record.add(f"option:{ref}:{old_took}")
                    # The price rides with the grant: a trade put back is
                    # not paid for. Replayed from the pin rather than
                    # recomputed, so the band cannot move under a sheet.
                    for c in was:
                        if c.startswith(f"points:{ref}:") and live:
                            record.add(c)
                # The hand follows the record. `option:` present means the
                # drawn card is live, so the original is not in the hand;
                # absent means the player kept the original and nothing
                # leaves.
                if live and old_gone in out:
                    out.remove(old_gone)
                elif not live and old_gone not in out:
                    out.append(old_gone)
                continue
        # A feat that hands over its own card is paid for once. The hand on a
        # sheet has already paid, and paying again on the board took a second
        # power. #1991.
        paid = next((c for c in was if c.startswith(f"traded:{ref}:")), "")
        if paid:
            gone = paid.split(":", 2)[2]
            if gone in out:
                out.remove(gone)
            if record is not None:
                record.add(paid)
            continue
        pool = tradable(trade, out, cls, keep)
        if not pool:
            continue
        # **Which list the incoming power is drawn from.** `"class"` is
        # this character's own; `"multiclass"` is the class it
        # multiclassed into, which `Character.multiclass` records since
        # `#1161` and which three cards name -- "an at-will attack power
        # of the same level or lower **from the class you multiclassed
        # into**". An unknown pool, or a character with no multiclass,
        # puts the outgoing card back exactly as an empty offer does.
        from_list = {"class": cls, "multiclass": multiclass}.get(trade.pool, "")

        def comes(gone: str, trade: Any = trade, from_list: str = from_list) -> list[str]:
            """What may come in for this one."""
            # **The incoming half.** Same level as the one that went, same
            # usage, this character's class, and not already in hand.
            # **`want` is the level of the one that went for `#1114`'s four,
            # and a CEILING for the ten class features.** Those print *"of
            # your level or lower"*, so the incoming is drawn from
            # everything up to the character's own level rather than matched
            # to the card going back -- see `Swap.ceiling`. Without it a
            # paragon blackguard trades its 1st-level daily for another
            # 1st-level daily, which is not what the sentence says.
            want = REGISTRY[gone].level
            # **The incoming kind, which need not be the outgoing one.**
            # Two cards trade across kinds -- an encounter power for an
            # augmentable at-will, and the reverse -- and this filter
            # matched `trade.usage` on both halves, so declaring either
            # would have drawn the wrong sort of power in. Quietly, since
            # both halves are individually legal.
            incoming = trade.incoming_usage or trade.usage
            top = (level or want) if trade.ceiling else want
            return [
                p
                for p, row in REGISTRY.items()
                if (p not in out or p == gone)
                and re.fullmatch(r"p\d+", p)
                and not (row.todo or row.obsolete or row.declined or row.defect)
                and makes(p)
                and getattr(row, "cls", "") == from_list
                and (not trade.incoming_augmentable or augmentable(p))
                # A floor on the ceiling branch: what comes in has a level, as what
                # goes out does. On the other, `want` is that level. #1276, #2058.
                # `0 < row.level <= top`, not `row.level <= top > 0`: the
                # first draft of the fix chained the wrong operand and gated
                # on the CEILING being positive, which lets a level-0 row
                # through on any paragon trade.
                and (0 < row.level <= top if trade.ceiling
                     else row.level == want)
                and row.level <= (level or want)
                and (incoming is None or row.usage is incoming)
                # **The INCOMING kind, which may differ from the outgoing
                # one.** `#1614`: `f2580` takes an attack power out and brings
                # a utility in, and this read `trade.utility` for both halves
                # -- so no single value was right and declaring the row either
                # way would have drawn the wrong kind of power in, quietly,
                # since both halves are individually legal. Exactly the shape
                # `incoming_usage` one line up already has, and `None` is
                # every card but one.
                and (row.attack is None) is (
                    trade.utility if trade.incoming_utility is None
                    else trade.incoming_utility)
            ]

        gone = min(pool, key=lambda p: (REGISTRY[p].level, p))
        if choose is not None and (from_list or not trade.pool):
            # One that nothing could come in for is not worth asking about.
            may = [p for p in pool if not trade.pool or set(comes(p)) - {p}]
            if may:
                gone = choose(ref, "out", may, gone if gone in may else may[0])
        out.remove(gone)
        if trade.pool and not from_list:
            # **Put it back, exactly as an empty offer does below.** A
            # pool that cannot resolve is the same situation as a pool
            # with nothing in it: there is no incoming card, so losing the
            # outgoing one would leave the character a power down for
            # nothing.
            #
            # This path was unreachable in practice before `"multiclass"`
            # existed -- `pool="class"` resolves for every dealt
            # character, since `cls` is always set -- and it became the
            # **common** case the moment a pool could point at a class
            # most characters do not have. Caught by the control in
            # `drivers.multiclassed_into`, which asserted the put-back
            # rather than the draw.
            out.append(gone)
            continue
        if not trade.pool:
            # A row with no pool at all is the pre-`#1114` shape: the feat
            # hands over a specific card and the removal is its price, so
            # there is nothing to put back.
            if record is not None:
                record.add(f"traded:{ref}:{gone}")
            continue
        offer = comes(gone)
        if not offer:
            # Nothing to draw is not a reason to lose the power as well:
            # put it back, so a class with no alternative at that level is
            # left exactly as it was rather than a card down.
            out.append(gone)
            continue
        took = max(offer, key=lambda p: (ratings.score(p, cls), p))
        if choose is not None:
            offer = sorted((p for p in offer if p != gone),
                           key=lambda p: (ratings.score(p, cls), p), reverse=True)
            took = choose(ref, "in", offer, offer[0]) if offer else ""
            if not took:
                out.append(gone)
                continue
        # **Recorded, not put in the hand, and that is what makes the row
        # writable.** The hand is the wrong place: a row whose whole
        # effect is a header field has an empty body, and **0 of the
        # 23,000 rows in this tree are drawable with an empty body** --
        # every one carries a marker. So a silent hand edit would leave
        # four feats drawable and inert, which `lint` refuses outright and
        # is right to.
        #
        # Written as `option:<feat>:<power>` instead, which is the
        # convention `#758` established and `Cast.chosen_option` already
        # reads. The feat's body then hands the card over with
        # `c.grant_row`, exactly as `_granted` does for the rows whose
        # card arrives with the feat -- same shape, same verb, and
        # observable, where a hand edit is not.
        if record is not None:
            record.add(f"option:{ref}:{took}")
            # **The PAIR, which nothing recorded.** The four `#1114`
            # rows print a second sentence -- *"you can substitute the
            # original power back in after another extended rest"* --
            # and "the original" is the card that left.
            #
            # Both refs in one record, and that is not redundancy with
            # `option:` above: the re-tune **drops** the `option:` entry
            # when it puts the original back, because that entry is the
            # live grant. If the drawn card's ref lived only there, the
            # next rest would have nothing to swap forward to. Measured
            # -- the second rest raised.
            record.add(f"swapped:{ref}:{gone}+{took}")
            # **The power points the trade costs or pays.** `Swap.points`
            # is a sign and the amount is a band of the **at-will's**
            # level -- *"level 1-10, 2 power points; level 11-20, 4;
            # and level 21-30, 6"*, printed identically on both cards.
            #
            # Which side is the at-will differs per card: `f2698` brings
            # one in and `f2732` sends one out, so this is the only place
            # that can price it. `#1112`.
            if trade.points:
                at_will = (
                    took if trade.incoming_usage is Usage.AT_WILL else gone
                )
                row = REGISTRY.get(at_will)
                band = 2 * ((min(max(row.level if row else 1, 1), 30) - 1)
                            // 10 + 1)
                record.add(f"points:{ref}:{trade.points * band}")
    return out


class SwapOnRest(NamedTuple):
    """One re-tunable swap on a sheet, and which card is live right now."""

    #: The feat whose printed line offers the substitution.
    feat: str
    #: The power the build gave up -- *"the original"*.
    original: str
    #: The card the feat handed over in exchange.
    drawn: str
    #: True while the **drawn** card is the one in play, so the next
    #: extended rest would put the original back; False the other way.
    holding_drawn: bool


def swaps_on_rest(
    who: Character, *, choices: Iterable[str],
) -> list[SwapOnRest]:
    """Every swap this sheet could re-tune at an extended rest.

    **The surface half of `#1441`'s ruling**, which `retrain_on_rest`
    could already act on and nothing could offer: *"I would still like,
    however, to have it available for human players and for them to have
    the ability to make that swap."* A caller cannot offer a choice it
    cannot enumerate, and until this there was no way to ask a sheet which
    swaps it carries.

    **Read entirely off `choices`, which is where both cards live.**
    `power_swap` writes two records and they say different things:

        swapped:<feat>:<gone>+<drawn>   the pair, kept for good
        option:<feat>:<took>            the live grant, present only
                                        while the drawn card is held

    So the pair names both powers and the presence of `option:` says which
    way round the trade currently sits. Nothing has to be re-derived from
    the class list, and in particular **this does not look at
    `who.powers`** -- `retrain_on_rest` does, to decide which direction to
    flip, but for *reporting* the `option:` record is the authority and is
    the one that survives a sheet being reloaded.

    Deliberately returns an empty list rather than raising when a sheet has
    no swaps, which is almost every sheet: four rows in the corpus carry
    one (`f2441`, `f2443`, `f2445`, `f2446`), so a caller asks this of
    every character and acts on the few that answer.

    Ordered by feat ref so a page's list does not reshuffle between
    requests for no reason.
    """
    said = list(choices)
    live = {c.split(":", 2)[1] for c in said if c.startswith("option:")}
    out: list[SwapOnRest] = []
    for record in said:
        if not record.startswith("swapped:"):
            continue
        _, feat, pair = record.split(":", 2)
        gone, _, drawn = pair.partition("+")
        if not gone or not drawn:
            continue
        out.append(SwapOnRest(feat, gone, drawn, feat in live))
    return sorted(out, key=lambda s: s.feat)


#: The highest level this tree deals, and every piece of evidence for it
#: points at the same number.
#:
#: * `ATTACK_GAINS`' own note says *"heroic tier only"* and its highest
#:   entry is a 9th-level daily -- so no table here offers a power above
#:   the heroic band;
#: * `CEILING_GAINS` beside it says the same, in the same words;
#: * `etl.item.MAX_ITEM_LEVEL` is 10 and is why the compendium import
#:   stops there -- read as evidence rather than imported, because
#:   `chargen` importing `etl` would be a new seam edge for a literal.
#:
#: **Not derived from the gains tables**, which would give 9: the tables
#: say where the last *power* arrives, and a 10th-level character is one
#: the corpus holds rows and items for. Named here so a reader who widens
#: the corpus finds one place to change. `#1013`.
HEROIC_TOP = 10


def _cards_gained(who: Character, at: int, seed: int | str, feats: list[str],
                  choose: Callable[[PowerSlot], str] | None) -> list[str]:
    """What level `at` adds to a pinned hand: its new slots, and its features. #1973.

    **Only the new slots.** A fresh deal at the next level also fills the old
    slots its own way, and adding those left a level 10 hero up to eight powers
    over. So the dealer runs at both levels, each old slot is answered with
    what the hero holds there, and what is left over is the gain.
    """
    from combat_engine.engine.dsl import REGISTRY

    build, held = who.chosen, set(who.powers)
    had: Counter[tuple[str, int]] = Counter()

    def deal(level: int, taken: list[str], new: list[str] | None) -> set[str]:
        """The rows that come with the class, once every slot is answered."""
        seen: Counter[tuple[str, int]] = Counter()
        free, answered = set(held), set()

        def answer(slot: PowerSlot) -> str:
            key = (slot.kind, slot.level)
            seen[key] += 1
            if new is None or seen[key] <= had[key]:
                mine = [r for r in slot.offers if r in free]
                # A class power of the slot's own level before a skill power, which
                # a later slot could hold as well.
                own = next((r for r in mine if REGISTRY[r].level == slot.level
                            and REGISTRY[r].cls == who.cls), mine[0] if mine else "")
                free.discard(own)
                took = own or slot.dealt
            else:
                left = [r for r in slot.offers if r not in held and r not in new]
                fits = [r for r in left if r in slot.suits]
                dealt = slot.dealt if slot.dealt in left else next(iter(_best_of(
                    sorted(fits or left), 1, who.cls, build,
                    Random(f"{seed}:{who.cls}:{at}:gain"))), "")
                offer = replace(slot, offers=tuple(left), dealt=dealt)
                said = choose(offer) if choose is not None and left else dealt
                took = said if said in left else dealt
                if took:
                    new.append(took)
            answered.add(took)
            return took

        hand = dealt_hand(seed, who.cls, level, build, who.chassis, who.race,
                          trained=who.skills or None, feats=taken, theme=who.theme,
                          choose=answer, arms=who.arms)
        if new is None:
            had.update(seen)
        return {r for r in hand if r not in answered}

    before = deal(who.level, who.feats, None)
    new: list[str] = []
    after = deal(at, feats, new)
    # What a feat buys is `power_buys`' to add, once.
    bought = {class_word(buys.cls) for f in feats
              if f in REGISTRY and (buys := REGISTRY[f].power_choice)}
    comes = sorted(r for r in after - before - held - set(new)
                   if not (REGISTRY[r].cls in bought and REGISTRY[r].level))
    return [*new, *comes]


def advance(who: Character, *, seed: int | str = 0,
            power: Callable[[PowerSlot], str] | None = None,
            feat: Callable[[list[str], str], str] | None = None,
            trade: Callable[[str, str, list[str], str], str] | None = None) -> Character:
    """One level up: what the next level brings, ADDED to what is held. #1013.

    The printed rule is that you keep what you have, and a power is given up
    only by `retrain`. Re-dealing the hand at the next level would take cards
    away, because `dealt_hand` is not monotone.

    `power` and `feat` ask a player, for a new slot, out of what is offered.
    `feat` is handed the legal feats and the one that would be dealt. An answer
    that was not offered takes the dealer's. #1951. `trade` is `power_swap`'s `choose`.

    A levelled character is not the same as one dealt at that level: it holds
    what it kept plus what the step added. It holds as many of each kind.

    A **new** `Character`, so a caller can offer the level and keep the old
    sheet. Raises at `HEROIC_TOP`: a silent no-op would hand back a sheet that
    looks advanced and is not.
    """
    from combat_engine.engine.dsl import REGISTRY

    from .choices import legal_feats

    at = who.level + 1
    if at > HEROIC_TOP:
        raise ValueError(
            f"level {who.level} is the highest this tree deals, so there "
            f"is no level {at} to advance to"
        )
    build = who.chosen
    key = f"{seed}:{who.cls}:{build.name}:feats"
    # The feats a dealt character has at a level hold every lower level's, so
    # the difference is the dealer's pick for the new slots.
    kind = Character(who.cls, chassis=who.chassis, choices_pinned=beast_said(who))
    had = feats_for(who.cls, who.level, build, Random(key),
                    list(who.powers), who.race, skills=who.skills, like=kind)
    now = feats_for(who.cls, at, build, Random(key),
                    list(who.powers), who.race, skills=who.skills, like=kind)
    dealt = [f for f in now if f not in set(had) and f not in who.feats]
    feats = list(who.feats)
    for _ in range(feat_slots(at, who.race) - feat_slots(who.level, who.race)):
        legal = legal_feats(who.cls, at, build, who.race,
                            taken=[*who.powers, *feats], skills=who.skills, like=who)
        if who.powers:
            broke = cannot_pay(legal, who.powers,
                               [f for f in feats if f not in who.feats], who.cls)
            legal = [f for f in legal if f not in broke]
        usual = next((f for f in dealt if f in legal), next(iter(legal), ""))
        dealt = [f for f in dealt if f != usual]
        said = feat(legal, usual) if feat is not None else usual
        took = said if said in legal else usual
        if took:
            feats.append(took)
    powers = ([*who.powers, *_cards_gained(who, at, seed, feats, power)]
              if who.powers else
              dealt_hand(seed, who.cls, at, build, who.chassis, who.race,
                         feats=who.feats, arms=who.arms))
    # A new feat that hands over a card takes one back now, once. #1991.
    paid: set[str] = set()
    trades = [f for f in feats if f not in who.feats and (
        hands_over(f) or (trade is not None and getattr(REGISTRY.get(f), "swap", None)))]
    if trades:
        held = powers
        if trade is None:
            powers = power_swap(powers, trades, record=paid)
        else:
            powers = power_swap(
                powers, trades, record=paid, cls=who.cls, level=at, choose=trade,
                multiclass=who.multiclass or multiclass_from(feats))
        powers = keep_swapped(held, powers, paid)
    buys = [f for f in feats if f in REGISTRY and (grant := REGISTRY[f].power_choice)
            and (f not in who.feats or grant.at == at)]
    powers = power_buys(powers, buys, at, build,
                        f"{seed}:{who.cls}", record=paid, choose=trade)
    return replace(who, level=at, feats=feats, powers=powers, choices_pinned=(
        *who.choices_pinned, *sorted(paid)))


def manifest_on_rest(
    who: Character, *, choices: Iterable[str], out: str, into: str,
) -> tuple[Character, frozenset[str]]:
    """*"When you take a short rest or an extended rest, you can adopt this
    new elemental manifestation instead of the one you had been
    exhibiting."* -- `f604`.

    The sentence `#1446` was filed for. The feat's *other* sentence --
    selecting a new manifestation at all -- landed with
    `MORE_MANIFESTATIONS` and `RaceLine.granted(extra=)`; this is the one
    that lets a rest change which of them the character exhibits.

    **`retrain_on_rest` beside this is the wrong shape and the issue said
    so**, which is why this is its own verb rather than a branch in that
    one. That function flips a **feat's** `Swap.pool` trade off two
    records -- `option:<feat>:<in>` and `swapped:<feat>:<out>+<in>` -- and
    a manifestation is not a trade: there is no original to put back and
    no card the feat grants. It is one of a list of thirteen, and which
    one is a single record.

    **So the record is `manifest:<race>:<ref>`**, written by `spawn` and
    read by `RaceLine.granted(pinned=)`. The issue measured the absence of
    exactly that: *"`RaceLine.granted` returns the picked rows and records
    no pair"*, and *"`Character` carries `race` and `race2` and no field
    for which 'choose one' rows were picked, so a re-tune has nothing to
    read or rewrite."* Both halves exist now.

    **Returns the sheet AND the choices that go with it**, the same
    arrangement `retrain_on_rest` has and for the same reason: the pin
    lives on the `Character` and the record lives in the set that becomes
    `Build.choices`, so a caller that writes one and not the other loses
    the change on the next load.

    **A SHORT rest counts, which is the clause nothing else in the tree
    distinguishes.** The issue names that as a third gap -- *"the card is
    about a short rest as well as an extended one, and nothing in the tree
    distinguishes the two for a build-time pick"* -- and the honest
    resolution is that this function does not need to: it is a pure
    rewrite of a sheet, so **the caller's rest is the rest**. Naming a
    duration here would invent a distinction the card does not ask for,
    since `f604` permits both. `retrain_on_rest` is extended-only because
    its four cards say so, and that difference is in the cards rather than
    in the mechanism.

    **Raises rather than returning the sheet unchanged**, exactly as
    `retrain` and `retrain_on_rest` do and for their stated reason: a
    silent no-op hands back a character that looks re-tuned and is not.
    """
    line = RACES.get(who.race)
    if line is None:
        raise ValueError(f"{who.race or 'a raceless character'} has no race line")
    options = set(line.one_of)
    if out not in options or into not in options:
        raise ValueError(
            f"{out!r} and {into!r} are not both 'choose one' rows of "
            f"{who.race}, which offers {sorted(options)}"
        )
    said = set(choices)
    gone = f"manifest:{line.ref}:{out}"
    if gone not in said:
        raise ValueError(
            f"this sheet does not record exhibiting {out}, so there is "
            f"nothing to adopt {into} instead of"
        )
    if into == out:
        raise ValueError(f"{into} is already what this character exhibits")
    kept = frozenset({*(said - {gone}), f"manifest:{line.ref}:{into}"})
    # **EVERY manifestation this sheet records is pinned, not only the new
    # one, and getting that wrong is what the first version of this did.**
    # `granted` tops the pins up from the draw, and the draw is the same
    # stream it always was -- so pinning one of two left the second slot
    # to be refilled, and it refilled with **the manifestation just
    # given up**. Measured: an `r33` exhibiting `p14076` and `p1766`
    # adopted `p1767` and came back exhibiting `p1767` and `p14076`, which
    # is the opposite of the clause.
    #
    # The sheet's records are the authority rather than
    # `who.choices_pinned`, which is empty for every character built from
    # scratch -- so reading the pin would carry nothing forward. That is
    # the same choice `retrain_on_rest` makes for the same reason: *"for
    # reporting the `option:` record is the authority and is the one that
    # survives a sheet being reloaded."*
    mine = f"manifest:{line.ref}:"
    now = sorted(
        f"{mine}{into}" if c == gone else c
        for c in said if c.startswith(mine)
    )
    pins = [c for c in who.choices_pinned if not c.startswith(mine)]
    return replace(who, choices_pinned=(*pins, *now)), kept


def keep_swapped(before: list[str], after: list[str], records: Iterable[str]) -> list[str]:
    """A sheet still lists a power that a rest may bring back. The fight takes it out
    by the `swapped:` record, as `retrain_on_rest` expects."""
    back = {r.split(":", 2)[2].partition("+")[0] for r in records if r.startswith("swapped:")}
    return [p for p in before if p in after or p in back]


def retrain_on_rest(
    who: Character, feat: str, *, choices: Iterable[str],
) -> tuple[Character, frozenset[str]]:
    """*"You can substitute the original power back in after another
    extended rest."* -- `f2441`, `f2443`, `f2445`, `f2446`.

    Flips one `Swap.pool` feat's trade: the card the build drew goes
    back and the original returns, or the other way round.

    **Returns the sheet AND the choices that go with it**, because the
    trade is recorded in two places and only one of them is the hand.
    `power_swap` removes the original from `powers` and does **not** add
    the drawn card there -- it writes `option:<feat>:<power>` and the
    feat's own body hands the card over with `c.grant_row` at board
    time, which is `#758`'s convention. So putting the original back
    means restoring it to the hand *and* dropping the `option:` record,
    or nothing would change: the feat would go on granting the card the
    player just gave up.

    A **new** `Character` either way, the way `retrain` beside it
    promises, so a caller can offer the change and keep the old sheet if
    the player declines.

    **The AI never calls this, and that is Camille's ruling rather than
    an omission.** Asked on `#1441`, 2026-11-22:

    > *"you've diagnosed this correctly. Even as a human player I'd have
    > a hard time using this feat. Beyond forcing a change to test that
    > it works, I don't think AI ever needs to take this feat or make a
    > swap. It depends heavily on campaign and scouting.*
    >
    > *I would still like, however, to have it available for human
    > players and for them to have the ability to make that swap."*

    So the facility exists and is reachable, and `policy/` has no term
    that reaches for it. The reason it would be useless to the AI is
    worth writing down: the swap is chosen by a fixed rating table, so
    asking the same question the next day returns the same answer and
    the character would never swap back. What would change the answer --
    what tomorrow's adventure needs -- is campaign knowledge the table
    cannot see.

    **Both halves are PASSED IN**, because the live records are a
    component on a spawned entity rather than anything a `Character`
    holds: `power_swap` writes `option:<feat>:<in>` and
    `swapped:<feat>:<out>` into the set that becomes `Build.choices`.
    So the caller hands over what it recorded.

    **And the caller must write BOTH halves back, which is `#1707`.**
    This said the records were *"what `story/save.py` persists"* and that
    was false when written -- `Sheet` had no field for them, so a re-tune
    was re-derived away on the next load. It is true now:
    `Sheet.choices` holds them and `Character.choices_pinned` carries
    them back into `power_swap(pinned=)`. A caller that writes only
    `powers` still loses the choice, because the hand cannot express
    which way a trade sits.

    Without the `swapped:` half the original is unrecoverable, which is
    why it is recorded beside the first rather than derived: the sheet's
    `powers` is the hand *after* the trade, so re-running `power_swap`
    on it answers a different question.

    Raises rather than returning the sheet unchanged, exactly as
    `retrain` does and for its stated reason: a silent no-op hands back
    a character that looks re-tuned and is not.
    """
    said = list(choices)
    took = next(
        (c.split(":", 2)[2] for c in said
         if c.startswith(f"option:{feat}:")),
        "",
    )
    pair = next(
        (c.split(":", 2)[2] for c in said
         if c.startswith(f"swapped:{feat}:")),
        "",
    )
    gone, _, drawn = pair.partition("+")
    # `option:` is the live grant and is dropped when the original goes
    # back, so the drawn ref is read from the pair rather than from it.
    took = took or drawn
    if not gone or not took:
        raise ValueError(
            f"{feat} recorded no swap on this sheet, so there is nothing "
            f"to substitute back"
        )
    granted = f"option:{feat}:{took}"
    kept = frozenset(said)
    # **The DIRECTION comes from the `option:` record, not from the hand**,
    # and this read `if gone in who.powers:` until `#1707`. That is the
    # same authority `swaps_on_rest` already uses -- *"for reporting the
    # `option:` record is the authority and is the one that survives a
    # sheet being reloaded"* -- and the two disagreeing is what made an
    # apply route unbuildable rather than merely unbuilt.
    #
    # The hand test gives the **opposite** answer for the hand a caller
    # actually has. Measured on the seed-4 rogue, `f2441`:
    #
    #     sheet.character.powers    holds the original   -> "take the drawn"
    #     the LIVE spawned hand     holds neither        -> "put it back"
    #
    # `Sheet.powers` is the hand *before* `power_swap` runs, because
    # `power_swap` runs inside `spawn`; so a route handing over
    # `sheet.character` -- the only `Character` it has -- took the first
    # branch, removed a card already recorded as traded away, and returned
    # records **byte-identical** to the ones passed in. That is the silent
    # no-op this function's own docstring promises to raise on, reached by
    # the one call a caller can make.
    #
    # The record cannot drift that way: `option:` is present exactly while
    # the drawn card is the live one, which is what the player sees.
    holding_drawn = granted in kept
    if not holding_drawn and gone not in who.powers:
        # Neither half is accounted for, which is the state the old
        # second branch raised on. Kept, and still a raise: a sheet whose
        # record says "holding the original" while the hand does not hold
        # it is corrupt rather than re-tunable.
        raise ValueError(
            f"{feat} has neither its original nor its drawn power on "
            f"this sheet, so there is nothing to substitute"
        )
    if holding_drawn:
        # The drawn card is live by grant, so this rest puts the original
        # back and stops the grant. Idempotent on the hand: a sheet that
        # already lists the original is left alone rather than given it
        # twice, which the old shape could do once the branches were
        # reachable from either hand.
        return (
            replace(who,
                    powers=list(who.powers) if gone in who.powers
                    else [*who.powers, gone]),
            frozenset(c for c in kept if c != granted),
        )
    # The original is live, so this rest takes the drawn card again: out
    # the original goes and the grant comes back.
    return (
        replace(who, powers=[p for p in who.powers if p != gone]),
        kept | {granted},
    )


@cache
def builds_on(feat: str) -> frozenset[str]:
    """The feats and features this feat asks for. #1951."""
    import json

    from combat_engine.db import game

    row = game().execute("SELECT prereq FROM feat WHERE ref = ?", (feat,)).fetchone()
    return frozenset(_refs_named(json.loads(row["prereq"]))
                     if row is not None and row["prereq"] else ())


def _needed_by(who: Character, named: Callable[[object], set[str]]) -> set[str]:
    """What the feats held name in their prerequisites, so cannot be given up."""
    import json

    from combat_engine.db import game

    out: set[str] = set()
    for ref in who.feats:
        row = game().execute("SELECT prereq FROM feat WHERE ref = ?", (ref,)).fetchone()
        if row is not None and row["prereq"]:
            out |= named(json.loads(row["prereq"]))
    return out


def _power_swaps(who: Character, seed: int | str) -> dict[str, list[str]]:
    """Each power this character picked, and what `retrain` would take for it.

    Only what fills a slot was picked: a class feature is in no slot's list.
    """
    from combat_engine.db import game

    rows = {r["ref"]: r for r in game().execute(
        "SELECT ref, class, kind, usage, level FROM power")}
    found: set[str] = set()

    def look(slot: PowerSlot) -> str:
        found.update(r for r in slot.offers if r in rows)
        return slot.dealt

    dealt_hand(seed, who.cls, who.level, who.chosen, who.chassis, who.race,
               trained=who.skills or None, feats=who.feats, theme=who.theme,
               choose=look, arms=who.arms)

    def like(a: str, b: str) -> bool:
        return all((rows[a][k] or "").lower() == (rows[b][k] or "").lower()
                   for k in ("class", "kind", "usage"))

    # A power a feat took is spent. It cannot come back this way.
    found -= {c.split(":", 2)[2] for c in who.choices_pinned if c.startswith("traded:")}
    # The highest first: a swap down is allowed and seldom wanted.
    return {
        mine: sorted((r for r in found if r not in who.powers and like(r, mine)
                      and rows[r]["level"] <= rows[mine]["level"]),
                     key=lambda r: (-rows[r]["level"], r))
        for mine in who.powers if mine in found}


def _learned(who: Character) -> tuple[str, ...]:
    return background_learned(who.background, who.choices_pinned)


def droppable(who: Character, *, seed: int | str = 0) -> list[str]:
    """What this character picked and could trade: feats, powers, skills. #1951."""
    given = {s.lower() for s in given_skills(who.cls, who.race, who.chassis)}
    pool = {s.lower() for s in skill_pool(who.cls, who.chassis, _learned(who))[0]}
    refs, words = _needed_by(who, _refs_named), _needed_by(who, _skills_named)
    return [
        *(f for f in who.feats if f not in refs),
        *(p for p, takes in _power_swaps(who, seed).items() if takes),
        *(s for s in who.skills if s.lower() in pool - given - words),
    ]


def swaps_for(who: Character, drop: str, *, seed: int | str = 0) -> list[str]:
    """What `retrain` would take for `drop`, for a player to pick from. #1951."""
    from .choices import legal_feats

    if drop in who.feats:
        kept = [f for f in who.feats if f != drop]
        return [f for f in legal_feats(who.cls, who.level, who.chosen, who.race,
                                       taken=[*who.powers, *kept], like=who)
                if f not in who.feats]
    if drop in who.skills:
        given = set(given_skills(who.cls, who.race, who.chassis))
        return [s for s in skill_pool(who.cls, who.chassis, _learned(who))[0]
                if s not in who.skills and s not in given]
    return _power_swaps(who, seed).get(drop, [])


def retrain(who: Character, drop: str, take: str) -> Character:
    """Change one feat, power or skill the character already chose. #991.

    > *"Every time you gain a level, you can retrain your character: change
    > one feat, power, or skill selection you made previously. You can make
    > only one change at each level. When your class table tells you to
    > replace a power you know with a different power of a higher level,
    > that doesn't count as retraining."*

    Returns a **new** `Character`; the one handed in is untouched, so a
    caller can offer the swap, show it, and keep the old sheet if the player
    declines.

    **The allowance is not spent here**, deliberately. *"Only one change at
    each level"* is a fact about levelling, and nothing applies a level yet
    -- `#1013`, where `xp.ready()` says a character has earned one and
    `story/run.py:1893` only narrates it. So the caller that grants the
    level is the thing that may call this once, and putting a counter here
    would be a second place recording what a level is.

    **Which of the three it is, is read off `drop` rather than passed in.**
    A ref is a feat, a power or a skill word and cannot be two of them, so
    an argument saying which could only ever disagree with the ref -- and
    `power_swap`'s neighbours in this file take the same view.

    ## Every refusal below is printed, and raises rather than returning

    A silent no-op would hand back a character that looks retrained and is
    not, which is the failure this component's notes keep naming. The
    message quotes the reason.

    **A feat** may be swapped for one whose prerequisites are met, and not
    if it is itself a prerequisite for something the character has.
    `choices.legal_feats` is the pool -- written, not marked, gate met,
    not a second card -- asked with the dropped feat **already removed**, so
    a feat that only qualified because of the one being dropped is refused
    by construction rather than by a second rule.

    *"A feature of the class rather than a choice"* needs no check: a class
    feature is a `cf:` ref and lands in `Powers.known` through the chassis,
    never in `Character.feats`, so it cannot be named here. Said rather than
    coded, because a check that can never fire reads as a guarantee.

    **A power** may be swapped for one of the **same usage**, the **same
    level or lower**, and the **same class**. Three columns -- `power.usage`,
    `power.level`, `power.class` -- and a fourth refusal that is not a
    column: a `cf:` ref is a class feature and not a known power.

    **Lower is allowed and higher is not**, which is the asymmetry worth
    stating: the printed words are *"of the same level or lower"*, and the
    higher-level case is the class table's own replacement, which the rule
    says explicitly *"doesn't count as retraining"*. Two mechanisms that
    look like one.

    **A skill** may be swapped for another on the class list, and not if the
    one dropped is *granted*. `class_skill.granted` is that distinction --
    the first printed sentence against the second -- and a granted skill is
    *"predetermined by the class"* in the rule's words.

    A skill required by a held feat is also refused, read off `feat.prereq`
    directly rather than through `meets`: that function answers every
    `skill` atom False today (`#1113`), so asking it would refuse nothing.
    """
    import json

    from combat_engine.db import game

    from .choices import legal_feats

    db = game()

    if drop in who.feats:
        if take in who.feats:
            raise ValueError(f"{take} is already taken")
        # **What depends on it**, read straight off the prerequisite trees of
        # everything else held. `meets` evaluates a tree against a
        # character; this is the reverse question and the same data.
        for other in who.feats:
            if other == drop:
                continue
            row = db.execute(
                "SELECT prereq FROM feat WHERE ref = ?", (other,)).fetchone()
            if row is None or not row["prereq"]:
                continue
            try:
                node = json.loads(row["prereq"])
            except (TypeError, ValueError):
                continue
            if drop in _refs_named(node):
                raise ValueError(
                    f"{drop} cannot be retrained: {other} requires it")
        kept = [f for f in who.feats if f != drop]
        if take not in legal_feats(
                who.cls, who.level, build_of(who.cls, who.build),
                who.race, taken=[*who.powers, *kept], skills=who.skills, like=who):
            raise ValueError(
                f"{take} is not a feat this character may take")
        return replace(who, feats=[*kept, take])

    if drop in who.powers:
        if take in who.powers:
            raise ValueError(f"{take} is already known")
        if drop.startswith("cf:") or take.startswith("cf:"):
            raise ValueError(
                "a class feature is not a power selection and cannot be "
                "retrained")
        was = db.execute(
            "SELECT class, level, usage FROM power WHERE ref = ?",
            (drop,)).fetchone()
        now = db.execute(
            "SELECT class, level, usage FROM power WHERE ref = ?",
            (take,)).fetchone()
        if was is None or now is None:
            raise ValueError(
                f"{drop if was is None else take} is not a printed power")
        if (now["usage"] or "").lower() != (was["usage"] or "").lower():
            raise ValueError(
                f"{take} is {now['usage']} and {drop} is {was['usage']}: a "
                "power is replaced by one of the same type")
        if (now["class"] or "").lower() != (was["class"] or "").lower():
            raise ValueError(
                f"{take} is a {now['class']} power and {drop} is a "
                f"{was['class']} one: a power is replaced from the same class")
        if int(now["level"] or 0) > int(was["level"] or 0):
            raise ValueError(
                f"{take} is level {now['level']} and {drop} is level "
                f"{was['level']}: a power is replaced by one of the same "
                "level or lower")
        return replace(who, powers=[p for p in who.powers if p != drop]
                       + [take])

    if drop in who.skills:
        if take in who.skills:
            raise ValueError(f"{take} is already trained")
        rows = db.execute(
            "SELECT skill, granted FROM class_skill WHERE lower(class) = ?",
            (who.cls.lower(),)).fetchall()
        if not rows:
            raise ValueError(f"{who.cls} prints no skill list to retrain in")
        if any(r["skill"] == drop and r["granted"] for r in rows):
            raise ValueError(
                f"{drop} is trained by the class itself and is not a "
                "selection")
        if take not in {r["skill"] for r in rows if not r["granted"]}:
            raise ValueError(
                f"{take} is not on the {who.cls} skill list")
        for ref in who.feats:
            row = db.execute(
                "SELECT prereq FROM feat WHERE ref = ?", (ref,)).fetchone()
            if row is None or not row["prereq"]:
                continue
            try:
                node = json.loads(row["prereq"])
            except (TypeError, ValueError):
                continue
            if drop.lower() in _skills_named(node):
                raise ValueError(
                    f"{drop} cannot be retrained: {ref} requires it")
        return replace(
            who,
            skills=(*(s for s in who.skills if s != drop), take))

    raise ValueError(
        f"{drop} is not a feat, power or skill this character chose")


def _refs_named(node: object) -> set[str]:
    """Every `ref` a prerequisite tree names, at any depth."""
    out: set[str] = set()
    if isinstance(node, dict):
        for key, value in node.items():
            if key in ("all", "any"):
                for child in value or ():
                    out |= _refs_named(child)
            elif key == "ref" and isinstance(value, str):
                out.add(value)
    return out


def _skills_named(node: object) -> set[str]:
    """Every `skill` a prerequisite tree names, case-folded, at any depth.

    Read here rather than through `meets` because that function answers
    every `skill` atom False (`#1113`), so it would refuse nothing.
    """
    out: set[str] = set()
    if isinstance(node, dict):
        for key, value in node.items():
            if key in ("all", "any"):
                for child in value or ():
                    out |= _skills_named(child)
            elif key == "skill" and isinstance(value, str):
                out.add(value.strip().lower())
    return out


#: What the printed maths assumes you are holding. Enhancement runs in
#: five-level bands, and 4e's own advice is blunt about the floor: by the
#: end of level 5 everyone needs a +1 weapon, +1 armour and a +1 neck
#: item, and a +2 of each by level 10. Monster defences are set against
#: exactly that, so a party without it runs one to two points cold all
#: through heroic -- which `engine/scaling.py` cannot see, because it
#: models the *level* term on both sides and the *item* term on neither.
def band(level: int) -> int:
    """The enhancement bonus a character of this level is assumed to have."""
    return max(1, min(6, (level + 4) // 5))


def _has_trait(who: Character, wanted: str | None) -> bool:
    """Does this character have the racial trait an item's Requirement names?

    Fifteen items print *"You must have the <trait> racial trait to use
    this item"*, and `item.requires_trait` has held the ref since
    `7e4216da`. `chargen.treasure`'s pool read it by **nothing**, so
    `#1575` measured the gated items dealt identically to a character of
    the right race and one of the wrong one -- the same three refs both
    times.

    **The empty case answers True first**, so the ordinary item reads
    nothing: this sits inside a pool filter that runs per candidate, and
    every item but fifteen has no Requirement.

    **The trait ref carries the race** -- `rt:<race>-t<n>` -- so no second
    table is needed and no join is added to the query above.

    **A second race counts**, because a hybrid carries both lines' traits
    and the printed Requirement names a *trait*, not a race. #1575, #1678.
    """
    if not wanted:
        return True
    mine = {r for r in (who.race, getattr(who, "race2", "")) if r}
    return any(wanted.startswith(f"rt:{r}-") for r in mine)


def treasure(who: Character, rng: Random, *,
             implement: str = "",
             choose: Callable[[list, dict], dict] | None = None) -> list:
    """The three items the maths assumes, as `Magic` records.

    A weapon or an implement depending on what the class attacks with, a
    suit of armour, and something round the neck. Not a parcel table: the
    parcel rule is about what a party *finds* over a level of play, and
    what the arithmetic depends on is much simpler and much tighter.

    The base-item restriction is honoured rather than ignored, which is
    the owner's rule in force -- an item that says "Weapon: heavy blade
    or light blade" may only be laid on a heavy or light blade the
    character is actually carrying.

    **`choose=` is how a HUMAN takes this slot instead**, and it is
    `#793`'s item (4). Handed the slot's whole pool and the row this
    function would have dealt, it returns the row to use; returning the
    one it was given, or `None`, is the dealer's own answer.

    **A callback rather than a second function that rebuilds the pool**,
    which is the property the whole `maker.py` interview is built around:
    *"the default is the dealer's own pick, slot by slot, so taking every
    default reproduces `Party.of` field for field."* Two code paths
    building the same pool is exactly the fork `drivers.chargen_defaults`
    exists to catch, and the kit comment in `maker.interview` records it
    catching one -- `#1101` pinned the kit in `Party.of` and left the
    maker dealing none.

    So there is one pool, one rung ladder, one `_fits_base`, one trait
    filter and one `_pick_item`, and the only thing a caller can change
    is which of the candidates is taken. With no callback this function
    is byte-identical to what it was.
    """
    from combat_engine.db import game

    # **One level per slot, highest first.** Camille's ruling on `#1419`:
    #
    # > *"the rule is the characters starting at higher levels get items at
    # > level+1, level, level -1 AND gold equivalent to a level-1 which they
    # > can use to buy other items, consumables, etc."*
    #
    # This dealt every slot at one `band(who.level)`, so the printed ladder
    # was flat.
    #
    # **Four slots, not three, and that is also ruled.** A class that both
    # swings a weapon and holds an implement gets a fourth `attack_damage`
    # slot -- 144 of 321 characters over every class and leg at levels 2, 5
    # and 10, so 45% rather than an edge case. Three printed levels do not
    # divide four slots, and Camille's call on `#1442`:
    #
    # > *"IIRC wisdom clerics preference implement powers and strength
    # > clerics preference weapon powers. For now it's fine to just deal 4
    # > items like #2. We'll do another pass on this when building out
    # > policy for spending gold."*
    #
    # So the fourth takes the lowest rung rather than the slot being
    # removed, and the build-preference refinement she describes -- which
    # arm a wisdom or a strength cleric would rather have the good item in
    # -- waits for that pass. Written down so it is not re-derived.
    #
    # The gold half is deliberately absent: its spender is `#1443`, which is
    # AI policy, and a purse nothing can spend is this component's commonest
    # bug by its own issue's words.
    # **A level-1 character is dealt NO magic item.** Camille's ruling on
    # `#1716`, and it is the printed state rather than a simplification:
    # the parcel ladder starts a level above the party, so at level 1
    # there is no rung below the character at all and every slot was being
    # filled from a pool of **one** -- every level-1 character wearing the
    # same armour and the same neck item, which is what that issue
    # reports.
    #
    # Clamping the rung to 1 was the first answer (`8f01ffcd`) and it
    # restored the *slots* while leaving the variety gone: item-power
    # entries 59 -> 17 over the party fixture. Dealing nothing is the
    # ruling, and it is the honest reading -- a level-1 party has not
    # found anything yet.
    #
    # **The character is NOT disarmed**, which is what this looks like
    # from the wrong board. Measured on a character-posed board either
    # side: the mace, the holy symbol and the chain are all still there,
    # with `enhancement` 1 -> 0 and `item` '' -- so this is the
    # enchantment and not the gear. A monster board shows empty hands
    # either way and reading one of those is how I first got this wrong.
    #
    # **The harness has none either, deliberately.** `audit.board` deals a
    # level-1 character, so this empties the rig as well. That is the
    # second half of the ruling and Camille's stated reason for preferring
    # it over raising the rig to level 2: *"a level-1 character in the
    # game and a level-1 character in the test rig are the same thing,
    # which is easier to reason about."*
    #
    # The AC is unaffected: `plus` is `band(1)` = 1 at level 1 and level
    # 2 alike, so this is item variety and item *powers*, not the
    # arithmetic the ladder exists to fix.
    if who.level <= 1:
        return []
    rungs = (who.level + 1, who.level, who.level - 1, who.level - 1)
    carried = (starting_arms(who.line, who.chosen, who.race, who.arms) if who.arms
               else list(who.chosen.weapons or who.line.weapons))
    # **The specialty's implement, when the caller knows it.** `#1718`:
    # a wizard's implement mastery rides a **build option**, and a
    # `Character` records no options -- so this function cannot derive
    # it and the caller that drew it has to say. Without this the gear
    # pool was keyed on the chassis's orb and `_fits_base('["tome"]')`
    # was False for every slot, so none of the 18 tome items could ever
    # be picked and `if not pool: continue` skipped the slot in silence.
    #
    # Measured: a wizard carried the tome *implement* and still no tome
    # *item*, because this list is rebuilt here from the `Character`
    # rather than taken from `spawn`'s own.
    if implement:
        arm_for = IMPLEMENTS.get(implement)
        if arm_for is not None:
            carried = [*(w for w in carried if w.group != "implement"),
                       replace(arm_for)]
    carried = recast(who.line, who.chosen, who.race, carried, who.choices_pinned)[1]
    swung = next((w for w in carried if w.group != "implement"), None)
    held = next((w for w in carried if w.group == "implement"), None)
    # **Both, for a class that carries both.** A cleric attacks with a
    # mace on some rows and a holy symbol on most, and giving it only one
    # magic arm leaves half its card running a band cold -- which is
    # exactly the invisible shortfall this whole function exists to close.
    # The printed advice agrees: a weapon *and* an implement are separate
    # lines on the same list of what everybody needs.
    wanted = [("ac", None), ("defences", None)]
    for arm in (held, swung):
        if arm is not None:
            wanted.insert(0, ("attack_damage", arm))

    # **Items whose printed clause is about the OFF hand**, and which are
    # therefore dealt only to a character carrying two weapons. Camille's
    # ruling, #1492:
    #
    #   "Yeah, we should be tracking what hand items are in. But for this
    #    specific item, it should only be dealt for `f173`
    #    loadouts, so that it is in the offhand."
    #
    # `i3037`: *"while you wield this weapon in your off hand, you gain an
    # item bonus to AC against opportunity attacks"*. Dealt to a
    # single-weapon character it sat in the main hand and its clause could
    # never be true -- and the row paid out anyway, which is the direction
    # that matters.
    #
    # A set rather than a column, because one item prints this today and
    # the general facility -- tracking which hand everything is in -- is
    # the other half of her ruling and is not this function's job.
    out = []
    for slot, (enh_to, arm) in enumerate(wanted):
        # Beyond the fourth -- which no class reaches today -- keep the
        # lowest rung rather than going below it.
        #
        # **And never below 1, because there is no level-0 item to find.**
        # The ladder is `level+1, level, level-1, level-1`, so a level-1
        # character's lower two rungs are **0** -- and `s.level <= 0`
        # selects nothing, so `if not pool` below dropped those slots
        # ENTIRELY and silently. Measured on the party fixture: 56 gear
        # rows became 32, every character lost its neck slot and every
        # two-armed one lost its armour as well, which is the opposite of
        # what this function exists to guarantee. The ruling behind the
        # ladder is explicitly about *"characters starting at higher
        # levels"*, so clamping the bottom rung is reading it rather than
        # overriding it: at level 1 all four slots sit at rung 1, which is
        # what this dealt before the ladder landed.
        rung = max(1, rungs[min(slot, len(rungs) - 1)])
        plus = band(rung)
        pool = [
            row
            for row in game().execute(
                "SELECT i.ref, i.slot, i.base, i.crit, s.plus, "
                "i.requires_trait FROM item i "
                "JOIN item_step s ON s.ref = i.ref "
                "WHERE i.enh_to = ? AND s.plus = ? AND s.level <= ? "
                "ORDER BY i.ref",
                (enh_to, plus, rung),
            )
            if goes_on(row, arm, who.line.armour, who.cls)
            and _has_trait(who, row["requires_trait"])
        ]
        if not pool:
            continue
        row = _pick_item(pool, who.cls, rng)
        if row is None:
            continue
        if choose is not None:
            # **The dealer still draws first**, so `rng` is advanced
            # identically whether or not anybody is asked -- which is what
            # keeps a half-answered interview on the same stream as the
            # dealt character, and what makes the default reproducible.
            row = choose(pool, row) or row
        magic = magic_for(
            row["ref"], plus=row["plus"], powers=_blocks_of(row["ref"])
        )
        if magic is None:
            continue
        if arm is held and arm is not None:
            magic = replace(magic, slot="implement")
        out.append(magic)
    return out


def _blocks_of(ref: str) -> tuple[str, ...]:
    """An item's own rows -- its Properties and its Powers -- in printed order.

    `Magic.powers` has always been documented as "the item's own rows ... which
    go into `Powers.known` while it is worn", and `equipment.equip` has read it
    since it was written. Nothing filled it: `treasure` called `magic_for` with
    no `powers=`, so every character was dealt the *numbers* of three magic
    items -- enhancement, critical rider, defence bonus, all columns `equip`
    reads directly -- and none of their text. 285 declared blocks across 64
    dealt characters, 0 of them in a power list. #448.

    **Only rows the tree declares.** `item_block` lists every printed Property
    and Power including the ones nobody has written, and a `Powers.known`
    holding a ref with no declared row is a card the engine cannot resolve.
    A declared row carrying a marker is granted and then refused by `usable`,
    which is right: the character does own that property, and the reason it
    does nothing is the marker rather than the grant.
    """
    from combat_engine.db import game
    from combat_engine.engine.dsl import REGISTRY

    rows = game().execute(
        "SELECT ref FROM item_block WHERE item_ref = ? ORDER BY idx", (ref,)
    )
    return tuple(r["ref"] for r in rows if r["ref"] in REGISTRY)


#: Items whose printed clause is about the **off** hand, dealt only to a
#: character carrying two weapons and equipped into that hand. Camille's
#: ruling, `#1492`:
#:
#:   *"Yeah, we should be tracking what hand items are in. But for this
#:    specific item, it should only be dealt for `f173`
#:    loadouts, so that it is in the offhand."*
#:
#: `i3037`: *"while you wield this weapon in your off hand, you gain an
#: item bonus to AC against opportunity attacks"*. Dealt to a
#: single-weapon character it sat in the main hand and its clause could
#: never be true -- and `i3037x1` paid out anyway, which is the direction
#: that matters.
#:
#: Read by `spawn`, which passes `onto="off"` when it equips one. A set
#: rather than a column, because two items print this today and the
#: general facility -- tracking which hand everything is in -- is the
#: other half of that ruling and is not chargen's to build.
#:
#: **It deliberately does NOT filter the dealing pool, and that is a
#: measured decision rather than an omission.** A filter was written --
#: keep such an item out of a one-weapon character's pool -- and a plant
#: removing it changed nothing: `i3037` was dealt 2 times to two-weapon
#: loadouts and **0 times to one-weapon ones either way**, because
#: `_fits_base` already matches the item's printed base against what the
#: character carries. So the filter was a code path with no effect, which
#: is worse than none -- `#1447` reverted one for the same reason. The
#: half that does something is the hand.
OFF_HAND_ONLY = frozenset({"i2188", "i3037"})


def _pick_item(pool: list, cls: str, rng: Random):  # noqa: ANN202
    """One item from the pool, weighted by what a guide thought of it.

    Camille's rule: **nothing rated below black**, and unrated items stay in the
    pool. Rated items are weighted by their score and unrated ones at `UNRATED`,
    so a recommendation is preferred without a slot ever emptying.

    **The effect today is very nearly nothing, and that is worth saying rather
    than discovering.** Item coverage is the thinnest part of `ratings.py`: a
    fighter's level-1 weapon slot is 124 candidates of which *one* is rated, and
    a warden has no rated item in any slot. Every rated item in those pools is
    already black or better, so the floor currently excludes nothing at all. One
    rated blue against 123 unrated is a 1.3% draw. This is scaffolding for when
    the guides' item coverage grows, not a lever that moves anything now.
    """
    if not USE_RATINGS:
        return pool[rng.randrange(len(pool))]
    from combat_engine.ratings import UNRATED, rating

    weighted = []
    for row in pool:
        got = rating(row["ref"], cls)
        if got is not None and got < BLACK:
            continue                     # a guide said not to take this
        weighted.append((row, UNRATED if got is None else got))
    if not weighted:
        # Every candidate was rated below black. Refusing outright would leave
        # the character a band cold, which is the shortfall `treasure` exists to
        # close, so the least-bad rated item is taken and nothing is silent.
        return max(pool, key=lambda r: rating(r["ref"], cls) or 0.0)
    total = sum(w for _r, w in weighted)
    cut = rng.random() * total
    for row, w in weighted:
        cut -= w
        if cut <= 0:
            return row
    return weighted[-1][0]


def magic_for(ref: str, *, plus: int = 0, powers: tuple[str, ...] = ()) -> Magic | None:
    """One **named** item, as a `Magic` record read off its own columns.

    The same columns `treasure` selects, asked of a ref instead of a slot.
    Split out because there are two callers now and only one of them is
    dealing treasure: anything that already knows which item it wants --
    a power body picking a thing off the floor, `scripts/audit.py`
    fielding the item a row belongs to -- needs the *printed* slot,
    `enh_to` and critical rider rather than a guess. Guessing them is not
    a small error: `enh_to="attack_damage"` on an item whose column says
    `ac` routes it through `_onto_weapon` instead of `_defence_mods`, so
    the armour bonus the item exists for is never laid at all.

    `plus` defaults to the bottom rung of the item's ladder, which is the
    heroic floor, and to 1 for an item with no ladder -- a body reading
    "equal to the enhancement bonus" wants a number either way.
    """
    from combat_engine.db import game

    row = game().execute(
        "SELECT i.ref, i.slot, i.crit, i.enh_to, i.base, "
        "(SELECT MIN(s.plus) FROM item_step s WHERE s.ref = i.ref) AS plus "
        "FROM item i WHERE i.ref = ?",
        (ref,),
    ).fetchone()
    if row is None:
        return None
    return Magic(
        ref=row["ref"],
        slot=row["slot"] or "",
        plus=plus or row["plus"] or 1,
        enh_to=row["enh_to"] or "",
        crit=_crit_dice(row["crit"]),
        crit_more=_crit_conditional(row["crit"]),
        powers=tuple(powers),
        base=_base_items(row["base"]),
    )


def _base_items(column: str | None) -> tuple[str, ...]:
    """The base-item restriction as a tuple. `["any"]` is no restriction."""
    import json

    try:
        names = json.loads(column or "[]")
    except ValueError:
        return ()
    return tuple(n for n in names if isinstance(n, str) and n != "any")


def _shapes(arm: Weapon) -> set[str]:
    """The wider words a magic weapon's card may use for this one. #2282.

    72 cards say `any melee` or the like, and no weapon has that as its group or its
    name. Not an implement, which is held and not swung, and not a bare fist, which
    is nothing an item could be.
    """
    if arm.group == "implement" or arm.natural:
        return set()
    said = {"any ranged" if arm.ranged else "any melee", f"{arm.group}s"}
    if arm.thrown or any("thrown" in p for p in arm.properties):
        said.add("any thrown")
    if arm.hands == "one-handed":
        said.add("any one-handed weapon")
        if not arm.ranged:
            said.add("any one-handed melee")
    if not arm.ranged and arm.reach < 2:
        said.add("any melee except reach weapon")
    return said


#: What an item of no weapon or implement kind is cast through by, off its page: *"Bards
#: can use this item as an implement for bard powers."* In anybody else's hands it is no
#: magic arm at all. #2218.
CAST_BY: dict[str, str] = {
    **dict.fromkeys(("i1107", "i1328", "i1768", "i2996", "i2998", "i3557"), "bard"),
    "i2843": "wizard",
}

#: The one implement whose kinds are on its Requirement line, so its `base` is empty.
_REQUIRES: dict[str, str] = {"i2002": '["orb", "rod", "staff", "wand"]'}


def goes_on(row: Any, arm: Weapon | None, armour: str, cls: str) -> bool:
    """May this magic item be the magic on that arm, or on that armour? #2218.

    `_fits_base` takes an empty line for "anything", and "any" weapon for any arm. So
    a rogue's dagger was a magic orb, and a holy symbol a magic sword.
    """
    base = _REQUIRES.get(row["ref"], row["base"])
    if arm is not None:
        cast = arm.group == "implement"
        if row["slot"] == "wondrous":
            return cast and CAST_BY.get(row["ref"]) == class_word(cls)
        if row["slot"] == "ammunition":
            return False
        if row["slot"] == "weapon" and cast and '"any"' in base:
            return False
    return _fits_base(base, arm, armour)


def _fits_base(printed: str, arm: Weapon | None, armour: str) -> bool:
    """Does this item go on what the character is actually carrying?

    An empty restriction goes on anything. Otherwise the printed line
    names base items -- "Heavy blade or light blade", "Chain, scale or
    plate" -- and the answer is whether one of them is the group, the
    category or the armour the character has. This is the whole of what
    makes a magic weapon "a longsword with properties" rather than a new
    weapon: the item says which longswords it may be.
    """
    named = [n.lower() for n in json.loads(printed or "[]")]
    if not named or "any" in named:
        return True
    if arm is not None:
        # **`slug` as well, and without it no implement item with a named
        # base could EVER be worn.** An implement's `group` is the word
        # `"implement"` for all eight of them and its `category` is empty,
        # so a base line reading `["tome"]` was compared against
        # `{"implement", ""}` and answered False -- for a tome, an orb, a
        # staff, everything. The kind lives in `slug`.
        #
        # `#1718` read this as "no class line carries a tome", which was
        # true and was not the whole of it: a line that *did* carry one
        # still got nothing. Measured over every item with a named base:
        #
        #     w:tome   +18    exactly the 18 that issue counts
        #     w:staff  +80    w:rod +58    w:wand +55
        #     w:totem  +46    w:orb +44
        #     w:holy-symbol, w:ki-focus  +0
        #
        # So 301 implement items were unreachable rather than 18.
        #
        # **And that `+0` had a cause, which the measurement recorded and
        # did not explain.** `#1723`: the two-word implements are
        # hyphenated in their slug and SPACED on the page --
        # `w:holy-symbol` against a base line reading `["holy symbol"]`,
        # `w:ki-focus` against `["ki focus"]` -- so the exact match could
        # never land for either, where every single-word implement matched
        # at once. That is why those two are the only zeroes in the table.
        #
        # Normalised both ways, which turns the zeroes into
        #
        #     w:holy-symbol  +73    w:ki-focus  +46
        #
        # and reaches no other arm: nothing else in the vocabulary differs
        # only by a separator, so this widens exactly the two it is for.
        # Found by `#1723`'s own payoff failing to appear -- six of the
        # seven classes it corrects point at one of these two, and a
        # dealt cleric still carried no holy symbol.
        #
        # The weapon side widens too and correctly: 10 of 400 sampled,
        # each by items naming that weapon's own slug -- a dagger gains
        # the 12 that print `["dagger"]`. That is this docstring's own
        # sentence working, *"the item says which longswords it may
        # be"*, which `group` and `category` could only answer for a
        # whole family.
        def plain(word: str) -> str:
            """A separator-insensitive key: `ki-focus` and `ki focus`."""
            return word.replace("-", " ").replace("_", " ").strip()

        mine = {plain(w) for w in
                (arm.group, arm.category, arm.slug, *arm.properties) if w}
        mine |= {plain(w) for w in _shapes(arm)}
        return any(plain(n) in mine for n in named)
    return armour.lower() in named or any(armour.lower() in n for n in named)


def _crit_dice(printed: str) -> str:
    """The dice out of "+1d6 damage per plus".

    Only the dice: "per plus" is the multiplier and `equipment` applies
    it, and the damage type is dropped because a crit rider that types
    its damage is rare enough to be an item's own written block rather
    than something read off a column.

    **The FIRST expression, and the second one is `_crit_conditional`'s.**
    This used to be the whole of what was read, and 43 rows print a second
    conditional expression -- so the bigger die was dropped on all of them.
    That is `#1608` and the reason the two functions sit together: whoever
    changes one has to look at the other.
    """
    found = re.search(r"(\d+d\d+)", printed or "")
    return found.group(1) if found else ""


#: The damage types a second crit expression can print, lowercase. Asked of
#: the enum rather than listed, because a word that is not a damage type is
#: the first word of the **condition** -- `+2d12 against shapechangers`
#: reads `against` where `+1d10 cold damage per plus` reads a type, and a
#: permissive `[a-z]+` ate the word and left `shapechangers` as the whole
#: condition.
_CRIT_TYPES = frozenset(d.value.lower() for d in DamageType)

#: `+1d10 cold damage per plus`, as far as the condition. The type is
#: optional and `damage` and `per plus` are both optional and either order,
#: because the column prints all of `+1d8 damage per plus when ...`,
#: `+1d8 per plus when ...` and a bare `+2d12 against ...`.
_CRIT_SECOND = re.compile(
    r"^\+?(\d+d\d+)(?:\s+([a-z]+))?(?:\s+damage)?(?:\s+per\s+plus)?\s*",
    re.I)


def _crit_conditional(printed: str) -> tuple[str, ...]:
    """`(dice, damage type, printed condition)` for the second expression.

    `tuple[str, ...]` rather than `tuple[str, str, str]`, which is what it
    said: the empty return is the ordinary answer -- most items print no
    second expression -- and a three-tuple annotation made `return ()` a
    lie at four sites. Same correction `Magic.crit_more` needed beside it.

    43 heroic items print *"+1d6 damage per plus, **or** +1d12 damage per
    plus against dragons"*. `_crit_dice` above takes the first and this
    takes the second, which was dropped entirely until `#1608`.

    **Only when the two dice differ**, which is what excludes the three
    rows that print a *clause* after the comma rather than a bigger die:

    ```
    i1214   "... or the target is restrained until the end of your next turn"
    i2954   "... or the target is dazed (save ends)"
    i581    "... or +10 damage per plus against objects and animates"
    ```

    The first two carry no second dice at all and the third's second half
    is a flat number, so a rider laid off any of them would be a gate on a
    row with nothing conditional about its dice. They want their own
    written block, which is `#1608`'s own note on them.

    The condition is returned as **the page's words**, lowercased and with
    the typographic apostrophe folded, because the engine is what turns it
    into a predicate and the engine may not read `game.db`. Folding the
    apostrophe here rather than there: the column prints `while you're
    bloodied` with U+2019 and a gate table keyed on a character nobody can
    type is a table nobody can extend.
    """
    whole = (printed or "").replace("\u2019", "'")
    _, sep, tail = whole.partition(", or ")
    if not sep:
        return ()
    dice = re.findall(r"\d+d\d+", whole)
    if len(set(dice)) < 2:
        return ()
    got = _CRIT_SECOND.match(tail.strip())
    if got is None:
        return ()
    second, word = got.group(1), (got.group(2) or "").lower()
    dtype = word if word in _CRIT_TYPES else ""
    rest = tail.strip()[got.end():].strip()
    if word and not dtype:
        # Not a damage type, so it was the condition's first word.
        rest = f"{word} {rest}".strip()
    # `damage` and `per plus` survive in the orders the regex above cannot
    # take in one pass -- `+1d8 per plus when ...` leaves `plus when ...`
    # when `per` is consumed by the optional group and `plus` is not.
    for lead in ("damage ", "per plus ", "plus ", "damage"):
        if rest.startswith(lead):
            rest = rest[len(lead):].strip()
            break
    rest = rest.rstrip(".").strip().lower()
    return (second, dtype, rest) if rest else ()


def spellbook(cls: str, level: int, prepared: list[str], held: int = 2) -> list[str]:
    """What a character owns and has not prepared.

    The same pool `loadout` drew from, minus what it dealt. A spellbook
    holds dailies and utilities -- an at-will is not prepared and a class
    feature is not a choice -- and `held` is how many per slot the chassis
    says, so the book is that many levels' worth of the ones left over.

    Drawn from the registry for the same reason the loadout is: a written
    list of ids goes stale the moment a row lands.
    """
    # Imported for the side effect: this is what registers the rows.
    import combat_engine.content
    from combat_engine.engine.dsl import REGISTRY

    out: list[str] = []
    for slot in (Usage.DAILY, Usage.ENCOUNTER):
        spare = [
            p
            for p in REGISTRY.values()
            if p.cls == cls
            and 0 < p.level <= level
            and p.usage is slot
            and p.ref not in prepared
            # A utility is a row with nothing to attack with; an encounter
            # *attack* power is a slot the book has no say over.
            and (slot is Usage.DAILY or p.attack is None)
            # A second stat block is not a power to prepare on its own.
            and not second_card(p.ref)
        ]
        # The character's own level first. A swap is "another power of the
        # same level", so a book stocked from the bottom of the list has
        # nothing the top slot can trade for.
        spare.sort(key=lambda p: (-p.level, p.ref))
        out += [p.ref for p in spare[: max(0, held - 1)]]
    return out


def leg_named_by(p) -> str:  # noqa: ANN001
    """The build leg this row's own `requires=` names, or `""`.

    `features.on_leg` records the name on the gate it returns, so the leg
    is readable **without a character to ask** -- which is the whole point
    here, because the draw has no world and `Power.requires` is a
    mid-fight question. `audit._class_of_leg` already relies on the same
    field.

    Read rather than called, deliberately. Calling the gate needs a
    `World` and an entity id; the name is a string sitting on it.
    """
    gate = getattr(p, "requires", None)
    return getattr(gate, "leg", "") if gate is not None else ""


def _fits(p, build: Build) -> bool:  # noqa: ANN001
    """Is this power on the build's leg?

    **A declared leg wins over ability fit, and until `#1051` this function
    only asked about the ability** -- which is what its own first line has
    always claimed to be doing and was not. The gap was not academic:
    `cf:warlock-f1c10` declares `requires=on_leg("star")` and
    `requires_text="needs the pact that prints it"`, and it was dealt to
    19% of infernal and 14% of dark hands and **0%** of star ones, because
    it is a Constitution attack and those are the Constitution legs. The
    pact's own at-will went to six legs and never to its own.

    `Power.requires` is asked mid-fight, so the card was dealt and then
    refused in play -- a dead at-will in the hand, and for the ungated twin
    a card whose augment lines key off a remnant its holder cannot have.
    49 declared rows across 8 classes carry such a gate, so this is not a
    warlock problem.

    No attack line means no ability to be wrong about -- those are open to
    everybody, which is how a cleric of either leg still gets its heals.
    """
    leg = leg_named_by(p)
    if leg:
        # The row says which fork it belongs to, which is a stronger
        # statement than which ability it rolls: a pact's own card is for
        # that pact whether or not the ability happens to line up.
        return leg == build.name
    if p.attack is None or p.attack.ability is None:
        return True
    from combat_engine.engine.dsl import Pick

    # A line may offer several, or take its holder's own. #2728.
    offers = p.attack.ability
    return build.primary in (offers if isinstance(offers, tuple) else (offers,)) \
        or isinstance(offers, Pick)


def _leans_on(declared, build: Build) -> int:  # noqa: ANN001
    """Does this row name the ability this build is good at?

    Read off the row's own source, which is the only place the dependency
    is written down -- a body saying `c.int_mod` needs Intelligence and no
    header field says so.
    """
    from .choices import source_of

    try:
        body = source_of(declared.body)
    except (OSError, TypeError):
        return 0
    return sum(f"c.{a.value}_mod" in body for a in (build.primary, build.secondary))


def launcher_for(kind: str) -> Weapon | None:
    """Something that looses that kind of ammunition, from the printed list.

    The cheapest proficiency band that fires it, so a character handed a
    quiver is not also handed a superior weapon it could not use. An
    empty kind -- the two ammunition items that name no base item -- gets
    a bow, which is what the commonest launcher is.
    """
    from combat_engine.engine.ammunition import FIRES

    wanted = {g for g, k in FIRES.items() if k == kind} or {"bow"}
    order = {"simple": 0, "military": 1, "superior": 2}
    pool = sorted(
        (w for w in PRINTED.values() if w.group in wanted),
        key=lambda w: (order.get(w.category, 3), w.ref),
    )
    return pool[0] if pool else None


@cache
def _build_for(cls: str, ref: str, scored: bool) -> str:
    """The build whose gear can actually hold this row.

    A class's builds carry different weapons -- a ranger on the two-blade leg
    owns no bow at all -- so a ranged row fielded on the wrong one is refused for a
    reason that has nothing to do with the row. Lives here rather than in a
    script because choosing a build is character creation, and two scripts
    were about to want it.

    **Cached, and it is the cheapest 13% in the sweep.** This probes each of
    the class's builds by spawning a throwaway character into a throwaway
    `World`, so one call is ~15ms, and `audit.board` calls it **once per
    board**. A row that never fires pays 48 boards -- `_attempts` only stops
    when something fires -- with the *same* `(cls, ref)` every time, so the
    answer was recomputed 48 times for one row. Measured: 144 calls and 2.23s
    over three silent rows, 13% of their total.

    Safe to memoise because it is a pure function of two strings **and the
    draw flag**: `BUILDS` is a module constant, `REGISTRY` is fixed once
    content has imported, the probe `World` is built with a fixed `Rng(1)`
    and discarded, and the return is a `str`.

    **`scored` is in the key and is otherwise unused, which is `#1082`.**
    This list used to end at "two strings", and the omission was not
    academic: `spawn` below is character creation, which reads
    `SCORED_CHOICES`, so the answer depends on it -- measured,
    `("ranger", "p1758")` is `hunter` scored and `marauder` unscored. With
    the flag outside the key, whichever draw mode asked a pair first won for
    the whole process and a caller in the other mode was answered from it.

    **And the old verification could not have caught it**: *"60 pairs, 0
    disagreements between two calls"* compared two calls in the **same**
    mode, and a cache insensitive to the mode agrees with itself perfectly.
    `drivers.draw_cache_key` asserts across the two modes now.

    **The parameter DRIVES the body, it is not only a key.** A first version
    left it key-only, reasoning that `spawn` reads the live global and
    `build_for` always passes that same value, so the two agree by
    construction. A plant refuted it: with the parameter inert,
    `_build_for(cls, ref, False)` called while the global is `True` computes
    the **scored** answer and files it under the unscored key -- the cache
    poisoned through its own front door, and invisible to any assertion that
    reads `build_for` alone. So the flag is pinned for the body and put
    back, which makes the key and the answer one claim.

    The pin is a **no-op in production**: `build_for` passes the live value,
    so it sets the flag to what it already is. It exists for a direct
    caller, which today is `drivers.draw_cache_key` asserting exactly this.
    `try/finally` covers every exit, including the early `return`.

    **Never cache a board or a `World`** -- `audit._run_all` requires each row
    to share nothing with any other, and a shared mutable world is the sweep
    flake that is hardest to find. This caches the *answer*, not the probe.
    """
    global SCORED_CHOICES

    was_drawn, SCORED_CHOICES = SCORED_CHOICES, scored
    try:
        from combat_engine.engine import Bus, Grid, Rng, World, usable
        from combat_engine.engine.dsl import get, unmet_requirement

        declared = get(ref)
        if declared is None:
            return ""
        # The build whose *secondary* ability the row leans on, first. Several
        # rows read "a number of squares equal to your Intelligence modifier",
        # and a warlord who took the other leg has Intelligence 10 -- so the row
        # does nothing, correctly, and reads as broken. The fork is exactly the
        # choice of which secondary is good; picking the wrong leg to test on
        # says nothing about the row.
        # And before that, a build whose own weapons will do. The one dealt
        # below may have a crossbow from a feat, and the next one not.
        line = CLASSES.get(cls)

        def needs_luck(b: Build) -> bool:
            if line is None:
                return False
            arms = starting_arms(line, b)
            return _probe_gear(declared, arms, (), _shield_for(line, arms, b.free_hand),
                               tuple(b.counts_as)) == NEVER

        options = sorted(
            BUILDS.get(cls, ()),
            key=lambda b: (needs_luck(b), -_leans_on(declared, b)),
        )
        for build in options:
            probe = World(Grid(8, 8), Rng(1), Bus())
            who = spawn(
                probe, Character(cls, max(1, declared.level), [ref], build=build.name), (1, 1)
            )
            ok, _why = usable(probe, who, declared)
            if ok or not unmet_requirement(probe, who, declared):
                return build.name
        return ""
    finally:
        SCORED_CHOICES = was_drawn


def build_for(cls: str, ref: str) -> str:
    """The build whose gear can hold this row, under the live draw. #1082.

    **The public signature is unchanged on purpose.** Six callers across
    four layers ask `build_for(cls, ref)` and none of them knows or should
    know about `SCORED_CHOICES` -- it is a module global that
    `scripts/audit.py` sets and `drivers._board` pins and restores. So the
    flag is read here, at the boundary, and passed into the key; no call
    site moves and no `Cast` surface changes.

    See `_build_for` for why it has to be in the key at all.
    """
    return _build_for(cls, ref, SCORED_CHOICES)


def _is_class_heal(p) -> bool:  # noqa: ANN001
    """The leader's signature heal: a minor action, healing, twice a fight.

    It is a class feature printed at level 1 and does not spend a slot. A
    cleric choosing between healing the party and attacking anything is not
    a choice the book asks it to make.
    """
    from combat_engine.engine.types import ActionType, Keyword

    return (
        p.level <= 1
        and Keyword.HEALING in p.keywords
        and p.action is ActionType.MINOR
        and p.uses > 1
    )


def _shield_for(line: ClassLine, weapons: list[Weapon],
                free_hand: bool = False, chosen: bool = False) -> int:
    """A shield, unless what the build carries makes one impossible.

    `shield` is on the chassis, and the chassis is right about a class --
    a fighter is trained with one. It is wrong about a *build*: the
    great-weapon leg carries a greataxe and the tempest leg carries two
    blades, and neither of them has a hand left. Both were being given a
    heavy shield's +2 to AC and Reflex anyway, and the tempest leg was
    worse off than that -- `Gear.two_weapon` reads
    `len(melee) > 1 and not shield`, so a shield it could not be holding
    made every "wielding two melee weapons" Requirement false.

    Derived rather than declared: a new `Build.shield` field would have
    to be remembered on every future leg, and this cannot be forgotten.

    Nor for a class that casts through one hand and swings with the other: no
    attack comes through what a shield's hand holds. `chosen` is a player, or a
    feat, that wants the shield all the same. #2150.
    """
    melee = [w for w in weapons if not w.ranged and w.group != "implement"]
    if melee and not chosen and any(w.group == "implement" and not w.worn
                                    for w in line.weapons):
        return 0
    if (free_hand or len(melee) > 1
            or any("two-handed" in w.properties for w in melee)):
        return 0
    return line.shield


#: What a Small character carries in place of a leg's two-handed weapon: one
#: with the printed `small` property, which it uses as a Medium one would.
SMALL_FOR: dict[str, str] = {
    "w3612": "w3641", "w3615": "w3748", "w3631": "w3630", "w3629": "w3627",
}


def _too_big(arm: Weapon) -> bool:
    """A Small character cannot use this. #1246."""
    return arm.hands == "two-handed" and "small" not in arm.properties


def cast_through(line: ClassLine, arms: Iterable[Weapon]) -> list[Weapon]:
    """These weapons, each marked if this class casts through its kind. #2045."""
    return [replace(w, as_implement=w.as_implement
                    or not line.casts_through.isdisjoint(kinds_of(w)))
            for w in arms]


def starting_arms(line: ClassLine, build: Build | None,
                  race: str = "", chosen: Iterable[str] = ()) -> list[Weapon]:
    """What this leg carries before any feat, sized for who carries it.

    `chosen` is `Character.arms`: it replaces the leg's weapons and leaves its
    implements. #1950.
    """
    arms = list((build.weapons if build is not None else ()) or line.weapons)
    picked = [PRINTED[r] for r in chosen if r in PRINTED]
    if picked:
        arms = [*picked, *(w for w in arms if w.group == "implement")]
    size = RACES.get(race)
    if size is None or str(size.size.value).strip().lower() != "small":
        return cast_through(line, arms)
    fitted = [PRINTED.get(SMALL_FOR.get(w.ref, ""), w) if _too_big(w) else w
              for w in arms]
    return cast_through(line, (w for w in fitted if not _too_big(w)))


#: Among `Character.arms`: the other hand holds nothing, not even a shield.
EMPTY_HAND = "empty"
#: Among them too: the lighter shield, though the heavy one is known.
LIGHT_SHIELD = "light-shield"


def armed_build(build: Build, arms: Iterable[str]) -> Build:
    """The build, with a hand kept free when that is what was chosen."""
    return replace(build, free_hand=True) if EMPTY_HAND in arms else build


def _with_shield(line: ClassLine, arms: Iterable[str], known: int = 0) -> ClassLine:
    """The line with the shield it carries: the best one known, or the light one."""
    best = max(line.shield, known)
    return replace(line, shield=min(best, 1) if LIGHT_SHIELD in arms else best)


@cache
def _bought_weapons() -> frozenset[str]:
    """Weapons with a price. The rest are magic blades and stand-ins, and the
    second end of a double weapon."""
    from combat_engine.db import game

    return frozenset(r["ref"] for r in game().execute(
        "SELECT ref FROM weapon WHERE priced = 1 AND secondary_of IS NULL"))


def learned_arms(race: str, feats: Iterable[str]) -> list[Weapon]:
    """The weapons a hero's ancestry and feats teach them, whatever their class."""
    return proficiency([*(RACES[race].granted() if race in RACES else ()), *feats])


def trained_arms(line: ClassLine, build: Build | None,
                 race: str = "") -> list[Weapon]:
    """Every printed weapon this character can start with and knows how to use."""
    small = race in RACES and str(RACES[race].size.value).lower() == "small"
    own = {w.ref for w in starting_arms(line, build, race)}
    folk = {w.ref for w in proficiency(RACES[race].granted())} if race in RACES else set()
    probe = Gear(bands=line.bands)
    bought = _bought_weapons()
    return [w for w in PRINTED.values()
            if w.ref in own or (not (small and _too_big(w)) and (
                f"weapon:{w.slug}" in line.bands
                or (w.ref in bought and (w.ref in folk or probe.proficient_with(w)))))]


#: Never worth holding: no draw and no sheathe makes the power usable.
NEVER = 2

#: Features that hand a gear-bound power over when the fight starts, too late
#: for the hand to list it.
HANDS_OVER: dict[str, str] = {
    "cf:fighter-knight-f11": "p12677",
    "cf:assassin-executioner-f11": "p13806",
}

#: A swing with a weapon, which no gear may take away either.
BASIC = "mba"

_GEAR_COST: dict[tuple[object, ...], int] = {}
_GEAR_CAN: dict[str, bool] = {}


def _asks_for_gear() -> dict[str, frozenset[str]]:
    """Each power whose Requirement names gear, and the groups it names."""
    global _GEAR_GATES
    if _GEAR_GATES is None:
        from combat_engine.db import game

        _GEAR_GATES = {}
        for ref, raw in game().execute(
                "SELECT ref, wields FROM power WHERE wields IS NOT NULL"):
            said = json.loads(raw)
            if said["gate_groups"] or said["gate_shapes"]:
                _GEAR_GATES[ref] = frozenset(said["gate_groups"])
        # A feat's own card is not in that table; its row asks for the weapon.
        import combat_engine.content
        from combat_engine.engine.dsl import REGISTRY
        from combat_engine.engine.types import Keyword

        for feat in [r for r in REGISTRY if hands_over(r)]:
            card = REGISTRY.get(f"{feat}b")
            if card is not None and card.requires is not None:
                _GEAR_GATES[card.ref] = frozenset()
        # Nor does a shot always print a Requirement: "Ranged weapon" is one. #2094.
        for ref, row in REGISTRY.items():
            if (row.reach.kind == "ranged" and row.reach.alt is None
                    and Keyword.WEAPON in row.keywords and row.cls in CLASSES):
                _GEAR_GATES.setdefault(ref, frozenset())
    return _GEAR_GATES


_GEAR_GATES: dict[str, frozenset[str]] | None = None


def gear_cost(ref: str, held: Sequence[Weapon], belt: Sequence[Weapon] = (),
              shield: int = 0,
              counts_as: Iterable[tuple[str, str]] = ()) -> int:
    """How many minor actions until this gear meets the power's Requirement.

    0 as it stands, 1 for one draw or one sheathe, `NEVER` for no way at all.
    The row's own `requires` is asked, so this cannot disagree with the
    fight. #1943.

    A Requirement no weapon in the table meets is about something else as
    well -- who can see you, what is granting an advantage. Only its printed
    groups are read then, and a row that names none is let through.
    """
    from combat_engine.engine.dsl import get

    groups = frozenset() if ref == BASIC else _asks_for_gear().get(ref)
    row = get(ref)
    if groups is None or row is None:
        return 0
    waived = tuple(counts_as)
    key = (ref, tuple(w.ref for w in held), tuple(w.ref for w in belt),
           shield, waived)
    if key not in _GEAR_COST:
        cost = _probe_gear(row, held, belt, shield, waived)
        if cost == NEVER and not _some_gear_meets(row):
            words = groups | {w for w, as_ in waived if as_ in groups}
            fits = [any(w.of_group(g) for g in words)
                    for w in (*held, *belt)]
            cost = (0 if not groups or any(fits[:len(held)])
                    else 1 if any(fits) else NEVER)
        _GEAR_COST[key] = cost
    return _GEAR_COST[key]


def _probe_gear(row, held: Sequence[Weapon], belt: Sequence[Weapon],  # noqa: ANN001
                shield: int, waived: tuple[tuple[str, str], ...],
                *, draws: bool = True) -> int:
    """`gear_cost` for one row, asked of a creature holding just this."""
    from combat_engine.engine import Bus, Grid, Rng, World
    from combat_engine.engine.dsl import unmet_requirement

    world = World(bus=Bus(), grid=Grid(4, 4), rng=Rng(1))
    gear = Gear(weapons=[replace(w) for w in held], shield=shield)
    gear.weapons += [replace(w) for w in belt]
    gear.stowed |= {w.ref for w in belt}
    gear.counts_as += waived
    eid = world.spawn(Ident(ref="gear"), Position(square=(1, 1)),
                      Side(team=Team.PC), Stats(level=1), gear)

    def works() -> bool:
        # A punch is open to anybody and is not worth keeping a weapon for.
        return (not unmet_requirement(world, eid, row)
                and not gear.barehanded(row.ref))

    if works():
        return 0
    if not draws:
        return NEVER
    away = set(gear.stowed)
    for arm in gear.weapons:
        gear.stowed = set(away)
        if arm.ref in away:
            gear.wield(arm)
        elif not arm.natural:
            gear.stowed.add(arm.ref)
        if works():
            return 1
    return NEVER


def lead_with(carried: list[Weapon], belt: Sequence[Weapon],
              known: Iterable[str], shield: int,
              counts_as: Iterable[tuple[str, str]] = ()) -> None:
    """Put first the weapon that most of these attacks can be made with.

    `Gear` takes up the first weapon listed, and a seeker's was its mace
    where all but a few of its attacks want the bow. #1943. In place; a tie
    keeps the order it had.
    """
    from combat_engine.engine.dsl import get

    arms = [w for w in carried if w.group != "implement" and not w.natural]
    # The basic attack of the weapon this leg lists first: an archer shoots.
    # #2093.
    basic = "rba" if arms and arms[0].ranged else BASIC
    rows = [get(basic), *(
        # A power the class page itself hands over is level 0, and counts where it
        # says what to hold: a scout's needs two blades. The basic attacks do not, nor a
        # row whose roll is one. #2335.
        p for ref in known if (p := get(ref)) is not None and not p.swings
        and ((p.level > 0 and p.attack is not None) or p.requires is not None))]
    waived = tuple(counts_as)

    def dead(order: list[Weapon]) -> tuple[int, bool]:
        """How many powers it cannot make, and on a tie the basic attack."""
        lost = [_probe_gear(p, order, belt, shield, waived, draws=False) > 0
                for p in rows]
        return sum(lost[1:]), lost[0]

    def first(*those: Weapon) -> list[Weapon]:
        return [*those, *(w for w in carried if all(w is not x for x in those))]

    if len({w.ref for w in arms}) > 1:
        best = min(arms, key=lambda w: dead(first(w)))
        if dead(first(best)) < dead(first(arms[0])):
            carried[:] = first(best)

    # A hero whose attacks are mostly made through an implement holds it, beside a
    # weapon that leaves a hand for it, if no power is lost that way. #1968.
    from .choices import _shares

    tool = next((w for w in carried if w.group == "implement"), None)

    def casts(order: list[Weapon]) -> bool:
        gear = Gear(weapons=[replace(w) for w in order], shield=shield)
        return any((w.group == "implement" or w.as_implement)
                   and w is not gear.in_shield_hand for w in gear.held)

    if tool and not casts(carried) and _shares(list(known)).get("implement", 0) > 0.5:
        ways = [way for w in arms if casts(way := first(w, tool))
                and dead(way)[0] <= dead(carried)[0]]
        if ways:
            carried[:] = min(ways, key=dead)


def _needs_a_shield(ref: str) -> bool:
    return ref in _asks_for_gear() and (
        gear_cost(ref, [LONGSWORD]) == NEVER > gear_cost(ref, [LONGSWORD], (), 1))


def _some_gear_meets(row) -> bool:  # noqa: ANN001
    """Can any printed weapon, pair or shield meet this Requirement?"""
    if row.ref not in _GEAR_CAN:
        _GEAR_CAN[row.ref] = any(
            _probe_gear(row, arms, (), shield, ()) != NEVER
            for arm in PRINTED.values()
            for arms, shield in (((arm,), 0), ((arm,), 2), ((arm, arm), 0)))
    return _GEAR_CAN[row.ref]


def defences(line: ClassLine, scores: dict[Ability, int], level: int) -> dict:
    """The four defences, worked out rather than recorded.

    Light armour adds the better of Dexterity and Intelligence to AC; heavy
    armour adds neither. The other three take the better of their pair, and
    the class adds two to the one it is good at.

    **The level term is not here.** `engine/scaling.py` supplies it, so that
    turning the treadmill down turns it down for defences as well as attacks,
    from one place. `level` is still a parameter because retraining and
    score bumps depend on it.
    """
    from combat_engine.engine.types import modifier

    def mod(a: Ability) -> int:
        return modifier(scores.get(a, 10))

    shield = line.shield
    ac = 10 + line.armour_bonus + shield
    if line.armour in LIGHT:
        ac += max(mod(DEX), mod(INT))
    return {
        AC: ac,
        FORT: 10 + max(mod(STR), mod(CON)) + line.defences.get("fort", 0),
        REF: 10 + max(mod(DEX), mod(INT)) + shield + line.defences.get("ref", 0),
        WILL: 10 + max(mod(WIS), mod(CHA)) + line.defences.get("will", 0),
    }


def _from_class_list(db: sqlite3.Connection, printed: str,
                     rng: Random) -> set[str]:
    """One skill from the class list a feat names. 32 feats print this.

    `feat.trains_from` holds the printed words, unresolved, because four of
    the 32 name a **build** rather than a class -- "executioner assassin",
    "blackguard paladin", "cavalier paladin", "binder warlock". Deciding
    what to do about that is this function's job and not the extractor's.

    **The build case was deliberately refused and is now resolved**, which
    is the same judgement rather than a reversal of it. The refusal was
    right: taking the last word gives the parent class, whose list is a
    *superset* of the build's, so a character could be trained in a skill
    the card does not offer, and one printed sentence silently becoming a
    wider one is the fault this repo keeps finding. What changed is that the
    build's own printed list exists -- `class_skill.build`, `#1423` -- so
    the narrow answer can be given instead of none. The four rows'
    markers come off with it. #548, #575.

    Matched case-insensitively against `class_skill.class`, like
    `_trained_skills` below and for the same #339 reason: the table's key
    is the printed word and `Character.cls` is a slug.
    """
    pool = sorted(_class_skill_pool(db, printed))
    return {rng.choice(pool)} if pool else set()


def _class_skill_pool(db: sqlite3.Connection, printed: str) -> set[str]:
    """Every skill on the class list a page names, by printed words.

    Split out of `_from_class_list` so `_plus_race` can read the pool
    without also taking the draw: a race picking from the character's own
    list has to exclude what it already has, which means seeing the pool
    rather than one sample of it. #688.

    **A build is resolved now, where it used to return the empty set.**
    Four of the 32 feats printing this name a build rather than a class --
    `"blackguard paladin"`, `"cavalier paladin"`, `"executioner assassin"`,
    `"binder warlock"` -- and `#1423` put the build's own printed list in
    `class_skill.build`, so the narrowing `_from_class_list` argued for is
    available instead of merely refused. Two words, build first, which is
    how every one of the four is printed.

    Still never the parent's wider list: a build with no row of its own
    returns empty here rather than falling back, because this reader
    answers *"the list this card names"* and a superset is the fault the
    refusal existed to prevent. That is the opposite of
    `class_training`'s fallback, which answers "what is this character
    trained in" and must not come back with nothing.
    """
    words = printed.lower().split()
    if len(words) == 2:
        rows = db.execute(
            "SELECT skill FROM class_skill"
            " WHERE lower(class) = ? AND build = ? ORDER BY skill",
            (words[1], words[0]),
        ).fetchall()
        return {r["skill"] for r in rows}
    # **The class's OWN list, not the union of its builds.** `class_skill`
    # carries a row set per printed variant since `#1423`, so a bare
    # `lower(class) = 'paladin'` matches the paladin, the blackguard and the
    # cavalier at once and comes back with **11** skills where the paladin
    # prints 7 -- four of them from lists this card does not name. That is
    # the superset fault this function's own note is about, arriving from
    # the other side.
    #
    # `build = ''` first, then the variant `class` itself describes, for
    # `class_training`'s reason: five classes are printed only as builds and
    # have no `build = ''` row at all.
    rows = db.execute(
        "SELECT skill FROM class_skill"
        " WHERE lower(class) = ? AND build = '' ORDER BY skill",
        (printed.lower(),),
    ).fetchall()
    if not rows:
        rows = db.execute(
            "SELECT s.skill FROM class_skill s JOIN class c ON c.ref = s.ref"
            " WHERE lower(c.name) = ? ORDER BY s.skill",
            (printed.lower(),),
        ).fetchall()
    return {r["skill"] for r in rows}


#: Skills a **class feature** trains, by the row, since the import
#: carries no column for it.
#:
#: `feat` has `trains`, `trains_choice` and `trains_from`;
#: `class_feature` has `ref`, `class`, `ord`, `build`, `spec` and
#: `duplicate_of`, and none of those is a skill. So four rows printing
#: *"you gain training in the Intimidate skill"* in plain words had
#: nowhere for that to land, and three of them carried
#: `c.gains_training()` -- a symbol for a verb, where what was wanted is
#: a build-time fact. Training is settled before the first initiative is
#: rolled; no verb could have been the answer.
#:
#: Transcribed from each row's own printed text, which is `levels.py`'s
#: precedent and the fourth time this session the thing was printed and
#: the column was empty.
#:
#: **Granted and chosen are kept apart**, exactly as `_trained_skills`
#: already keeps them apart for feats: reading a choice as a grant would
#: train one character in every option a card offers between, which is
#: what `#574` measured on `f1222`. A tuple is granted; a frozenset is
#: a choice of one.
FEATURE_TRAINS: dict[str, tuple[str, ...] | frozenset[str]] = {
    "cf:cleric-warpriest-f1s2": ("intimidate",),
    "cf:wizard-witch-f1s0": ("intimidate",),
    "cf:wizard-witch-f1s1": ("heal",),
    # *"an additional trained skill, chosen from the following list."*
    "cf:rogue-thief-f4": frozenset({
        "bluff", "dungeoneering", "insight", "intimidate", "perception",
        "stealth",
    }),
}

def _trained_skills(cls: str, feats: list[str], rng: Random,
                    race: str = "",
                    wanted: Sequence[str] = (),
                    features: Sequence[str] = (),
                    chassis: str = "", learned: Iterable[str] = ()) -> frozenset[str]:
    """Which skills this character is trained in: the given, plus the chosen.

    Off `class_skill`, which `etl/build.py` fills from the two sentences
    every class page prints -- "Trained Skills: Stealth, Thievery." and
    "Class Skills: ...". `granted=1` is the first sentence, `granted=0` the
    pool, and `class.skill_choices` is how many of the pool to take. #565.

    **And off the race, which was missing entirely.** Three racial traits
    print skill training -- `rt:r3-t0`, `rt:r7-t1`, `rt:r52-t3` -- and this
    was the only writer of `Skills.trained` with no race among its sources,
    so every character of those races was short one trained skill. That is
    **+5** on it (`skills.TRAINING`), and for `rt:r52-t3` it is +5 to
    Stealth, which `query.hidden_from` consumes inside a fight. #688.

    The three rows themselves stay inert and are not at fault: where
    training is granted is chargen and not a body, because the sheet is
    made before the board is.

    **Matched case-insensitively on purpose.** `Character.cls` is a slug
    (`"fighter"`) and the table's key is the printed word (`"Fighter"`),
    which is the same mismatch #339 is about. Asking `lower()` of both is
    what keeps this working either side of that rename.

    Ordered before it is sampled, and sampled from its own stream, so a
    character's training is settled by its seed and not by how many dice
    the fight has rolled. An unknown class trains in nothing rather than
    raising -- a monster has no entry here and is not meant to.
    """
    # **A pinned set is returned whole and the stream is not touched.**
    # `Character.skills` records what a previous deal produced, so there is
    # nothing left to draw -- and drawing anyway would be worse than
    # pointless here, because this function is the *last* reader of its own
    # `Random`: it is constructed per character in `spawn`
    # (`"{seed}:{ref}:{level}:skills"`) and nothing else reads it after.
    # So short-circuiting moves no other decision, which is the opposite of
    # the pool sample below -- see the note there.
    #
    # **But a class feature's GRANTED training is not a draw, and returning
    # the pin whole was dropping it.** `FEATURE_TRAINS` landed after this
    # short-circuit and below it, so a character holding one of those
    # features was trained by it on a fresh deal and **not** when its
    # skills came back pinned -- which is the path every saved campaign
    # character takes (`Party.of` deals once, `Sheet.character` hands the
    # set back). Measured on seed 32, a warpriest cleric drawing
    # `cf:cleric-warpriest-f1s2` both times:
    #
    #     fresh    arcana diplomacy heal intimidate religion
    #     pinned   arcana diplomacy heal            religion
    #
    # Same character, same feature, one skill different, and nothing said
    # so. `#1258`.
    #
    # Only the **tuple** grants are folded in, for the reason this file
    # already keeps the two apart: a tuple is granted outright and needs no
    # dice, so adding it cannot re-roll anything and cannot move a later
    # decision. A `frozenset` is a *choice of one* and does need the
    # stream, so it stays pinned -- re-drawing it here would be the exact
    # per-encounter re-roll the pin exists to stop.
    if wanted:
        granted_by_feature: set[str] = set()
        for ref in features:
            grant = FEATURE_TRAINS.get(ref)
            if grant is not None and not isinstance(grant, frozenset):
                granted_by_feature |= set(grant)
        return frozenset(set(wanted) | granted_by_feature)

    # **The class and the race are settled first, which is the printed step
    # order and is what `#1135` moved.** Skills are step 4 of building a
    # character and feats are step 5, in that order precisely so that a
    # feat asking *"are you trained in Thievery"* has something to read.
    # Drawn through the same helper `spawn` calls before it picks the
    # feats, so the two cannot disagree about what the pool handed out:
    # same key, same stream, same prefix of draws.
    before = class_training(cls, race, rng, chassis=chassis, learned=learned)
    # A feat training a skill the class also offers is one training, not
    # two -- the set does that for free -- and it does **not** buy a free
    # pick in exchange, which is the printed rule and is why the union
    # happens here rather than the pool being sampled from
    # `pool - from_feats`.
    return before | skills_taught(feats, rng, features, before)


def skills_taught(feats: Iterable[str], rng: Random,
                  features: Iterable[str] = (),
                  has: Collection[str] = ()) -> frozenset[str]:
    """What these feats and class features train.

    `rng` is the stream `class_training` drew from, carried on: a card may offer a
    choice.
    """
    from_feats: set[str] = set()
    # **And the feats apply even to a class with no entry.** A multiclass feat's "you
    # gain training in Nature" is training however the character was built. A list to
    # choose from gives one, and never one the character has: that pick was lost. #2448.
    for ref in feats:
        offered, choice = skills_offered(ref)
        if choice and offered:
            new = [s for s in offered if s not in from_feats and s not in has]
            from_feats.add(rng.choice(sorted(new or offered)))
        else:
            from_feats |= set(offered)
    # **And what a class feature trains**, which no column carries -- see
    # `FEATURE_TRAINS`. Folded in here rather than beside the class pool
    # so it gets the same treatment a feat's does: one training and not
    # a free pick in exchange.
    for ref in features:
        grant = FEATURE_TRAINS.get(ref)
        if grant is None:
            continue
        if isinstance(grant, frozenset):
            # A choice of one, drawn from the same stream the feats'
            # choices use so a character's training stays settled by its
            # seed.
            from_feats.add(rng.choice(sorted(grant)))
        else:
            from_feats |= set(grant)
    return frozenset(from_feats)


#: *"One skill, which doesn't need to be on your class skills list."* No column has it.
TRAINS_ANY = ("f166",)


def skills_offered(feat: str) -> tuple[tuple[str, ...], bool]:
    """The skills a feat trains, and whether it is a choice of one of them. #2130."""
    from combat_engine.db import game

    db = game()
    got = db.execute("SELECT trains, trains_choice, trains_from FROM feat WHERE ref = ?",
                     (feat,)).fetchone()
    if got is None:
        return (), False
    if got["trains"]:
        return tuple(sorted(s for s in got["trains"].split(",") if s)), False
    if feat in TRAINS_ANY:
        return tuple(sorted(SKILLS)), True
    pool = {s for s in (got["trains_choice"] or "").split(",") if s}
    if got["trains_from"]:
        pool |= _class_skill_pool(db, got["trains_from"])
    return tuple(sorted(pool)), True


def skills_due(who: Character) -> list[str]:
    """The feats whose training this hero never got, the newest last. #2130.

    For one that offers a choice there is no knowing which it gave, so it is
    counted: what the class and ancestry give, and one more for each such feat.
    `trained:<feat>:<skill>` in the records says a feat has paid.
    """
    if not who.skills:
        return []
    # What a theme taught pays for no feat.
    has = {s.lower() for s in who.skills} - {
        c.split(":")[2] for c in who.choices_pinned if c.startswith("trained:x7_")}
    paid = {c.split(":")[1] for c in who.choices_pinned if c.startswith("trained:")}
    open_, fixed = [], set()
    for ref in who.feats:
        offered, choice = skills_offered(ref)
        if choice and offered:
            open_.append(ref)
        else:
            fixed |= set(offered)
    start = (len(given_skills(who.cls, who.race, who.chassis))
             + skill_pool(who.cls, who.chassis)[1]
             + bool(race_skill_pool(who.cls, who.race, who.chassis)))
    more = max(0, len(has) - len(fixed & has) - start)
    waiting = [ref for ref in open_ if ref not in paid]
    owed = max(0, len(open_) - more)
    return [*(ref for ref in who.feats if ref not in paid and not skills_offered(ref)[1]
              and set(skills_offered(ref)[0]) - has),
            *(waiting[-owed:] if owed else [])]


def _skill_rows(cls: str, chassis: str = "") -> list[sqlite3.Row]:
    """`skill, granted` off this kind's page, or off the class's own."""
    from combat_engine.db import game

    db = game()
    # **The build's own printed list where there is one, the class's
    # otherwise.** The compendium files a build as its own `Class` entry and
    # prints a `Class Skills` line on all 25 of them; for 18 that list is
    # the base class's, and for **seven** it is not. Every one of the seven
    # is a chassis `declared_chassis` deals, so before `#1423` a blackguard
    # drew from the paladin pool -- four of its printed skills were never
    # drawable and three it never printed were.
    #
    # `'original'` is `chargen`'s word for "the class's own", and `''` is the
    # database's, so the one is mapped onto the other here rather than
    # stored twice.
    want = "" if chassis.lower() in ("", "original") else chassis.lower()
    rows = []
    if want:
        rows = db.execute(
            "SELECT skill, granted FROM class_skill"
            " WHERE lower(class) = ? AND build = ? ORDER BY skill",
            (cls.lower(), want),
        ).fetchall()
    # **Falls back rather than returning nothing.** 18 of the 25 variants
    # print the base list, and a build with no row of its own is one of
    # those or is a chassis the content tree named and the compendium does
    # not -- either way the class's list is the right answer and an empty
    # set would train the character in nothing.
    #
    # **And the fallback joins `class.ref`, not `build = ''`, because five
    # classes have no base entry at all.** `cleric`, `fighter`, `rogue`,
    # `warlord` and `wizard` are printed only as builds -- there is no plain
    # `Cleric` page -- so they have no `build = ''` row and a fallback
    # looking for one returned **nothing**: every one of those five trained
    # in no skills whatever. Four of the five are in the replay fixtures.
    #
    # `class` still holds one row per class, the earliest printing, and its
    # `ref` names which variant that is. Joining it reproduces exactly the
    # list this function returned before `#1423` for a caller that names no
    # chassis, and it cannot drift from `class.skill_choices`, which is read
    # ten lines down off the same row.
    if not rows:
        rows = db.execute(
            "SELECT s.skill, s.granted FROM class_skill s"
            " JOIN class c ON c.ref = s.ref"
            " WHERE lower(c.name) = ? ORDER BY s.skill",
            (cls.lower(),),
        ).fetchall()
    return rows


def class_training(cls: str, race: str, rng: Random,
                   db: sqlite3.Connection | None = None,
                   chassis: str = "", learned: Iterable[str] = ()) -> frozenset[str]:
    """The skills a character has **before it picks a feat**. #1135.

    `learned` is what a background put on the class's list. #2419.

    Steps 2 and 4 of building a character: what the race trains it in, what
    the class grants outright, and what it chooses from the class's own
    list. Feats are step 5 and are added by `_trained_skills`.

    **Split out so one draw can serve two readers.** `spawn` needs this set
    *before* `feats_for`, because 67 of the 87 feats that say *"you must be
    trained in X"* name a skill a character **chooses** rather than one it
    is given -- so with the feats drawn first the question was unanswerable
    and those rows could never be dealt. Camille's call on `#1135`:

    > *"At first level, skills should be chosen before feats."*

    It is the same function and the same stream key both times, so the
    pre-feat answer and the final one cannot disagree about the pool: this
    is the identical prefix of draws off `"{seed}:{ref}:{level}:skills"`,
    and `_trained_skills` simply carries on from where this stopped.

    **What moved, and it is the cost Camille accepted when she called it.**
    The feat branch used to draw first, so putting the class sample ahead of
    it changes what the stream hands out and **every dealt character's
    skills change** -- not only the gated ones. A campaign party is
    unaffected: `Party.of` pins its training and the pinned path returns
    whole without touching the stream (`#1113`).

    **And `_plus_race` can no longer see the feats**, which is correct
    rather than a loss. Its *"one additional skill"* reading picks from what
    is left, and at step 2 a character has no feats to collide with -- so a
    feat that trains the same skill now wastes the feat's training rather
    than the race's. That is the direction the two cards already disagree
    in: the feat branch's own rule is that overlap buys no free pick, and
    the race's is that it does.
    """
    if db is None:
        from combat_engine.db import game

        db = game()
    rows = _skill_rows(cls, chassis)
    if not rows:
        # An unknown class trains in nothing and takes no race pick either
        # -- which is what this did before the split, and is not a
        # behaviour worth changing here: the only caller with no
        # `class_skill` row is a monster, and a monster has no `race` ref,
        # so `_plus_race` would return the empty set regardless.
        return frozenset()
    row = db.execute(
        "SELECT skill_choices FROM class WHERE lower(name) = ?", (cls.lower(),)
    ).fetchone()
    picks = int((row["skill_choices"] if row else 0) or 0)
    given = {r["skill"] for r in rows if r["granted"]}
    pool = sorted(({r["skill"] for r in rows if not r["granted"]} | set(learned)) - given)
    chosen = set(rng.sample(pool, min(picks, len(pool))))
    # **The race last within this half**, which is `_plus_race`'s own first
    # reason and still holds: a draw taken before `rng.sample` would shift
    # the class picks.
    return frozenset(_plus_race(db, cls, race, given | chosen, rng, chassis, learned))


@cache
def _race_skills(race: str) -> frozenset[str]:
    """The skills a race is **given** outright. No choice, so no rng.

    `race.trains` only, and **measured: one race, not the three that train
    anything.** `_trained_skills`' docstring names three racial traits and
    all three are real, but only `rt:r52-t3` is a *grant* -- `r52.trains`
    is `stealth`. The other two are picks: `r3` chooses one of seventeen
    skills and `r7` chooses from the character's own class list. A pick
    needs a stream, which is exactly the half `meets` cannot have, so a
    character of either answers on its class alone.

    Said at this length because "three racial traits train a skill" is
    true, and reading it as "three races contribute here" is wrong -- the
    first draft of this function did exactly that.

    **One reader, called by both `given_skills` and `_plus_race`'s granted
    branch**, so the two cannot answer differently about the same column.
    """
    from combat_engine.db import game

    if not race:
        return frozenset()
    got = game().execute(
        "SELECT trains FROM race WHERE ref = ?", (_training_ref(race),)).fetchone()
    if got is None or not got["trains"]:
        return frozenset()
    return frozenset(s for s in got["trains"].split(",") if s)


def _plus_race(db: sqlite3.Connection, cls: str, race: str,
               already: set[str], rng: Random, chassis: str = "",
               learned: Iterable[str] = ()) -> set[str]:
    """Add the race's printed training to a set already holding the rest.

    The same three branches `_trained_skills` reads a feat with, because
    `race.trains` / `trains_choice` / `trains_from` are the same three
    columns: granted, chosen-from-a-pool and chosen-from-a-class-list are
    three different sentences, and folding them would train one character in
    every option a page offers between -- #574 measured that on the feat
    side. #688.

    **Last, and the two reasons are different.**

    *It must not perturb the class sample.* A draw taken before
    `rng.sample` shifts it, so adding this moved which skills every elf and
    human got from their class list -- a second change, hidden inside the
    first. Taken here, the class picks are what they always were.

    *"One additional skill" means additional.* `rt:r7-t1` picks from the
    character's own class list, which is the pool the class just sampled, so
    a collision is the common case rather than the rare one -- and reading
    it as "no extra skill" would make the trait worth nothing to a human
    about half the time. So the choice is made from what is left.

    That is **not** how the feat branch behaves, deliberately: a feat
    training a skill the class also offers is one training and does not buy
    a free pick, which is the printed rule there and is documented where it
    happens. The difference is in the two cards, not in the two readers.
    """
    if not race:
        return already
    got = db.execute(
        "SELECT trains, trains_choice, trains_from FROM race WHERE ref = ?",
        (_training_ref(race),),
    ).fetchone()
    if got is None:
        return already
    out = set(already)
    # Granted outright: no choice to make, so a collision is just one
    # training rather than a wasted pick.
    #
    # Through `_race_skills` rather than re-splitting the column, so this
    # and `given_skills` -- which `chargen.meets` reads for the `skill`
    # prerequisite -- cannot disagree about what a race is *given*. #1113.
    out |= set(_race_skills(race))
    offered = [s for s in (got["trains_choice"] or "").split(",") if s]
    if got["trains_from"]:
        # `"class"` is the one value of that column which is not a printed
        # class: the page says "your class skills list" and names none,
        # because the character supplies it. See `race.trains_from`.
        printed = cls if got["trains_from"] == "class" else got["trains_from"]
        offered = sorted(_class_skill_pool(db, printed))
        if got["trains_from"] == "class" and chassis:
            offered = sorted({r["skill"] for r in _skill_rows(cls, chassis)})
        if got["trains_from"] == "class":
            offered = sorted({*offered, *learned})
    left = sorted(set(offered) - out)
    if left:
        out.add(rng.choice(left))
    return out


def race_skill_pool(cls: str, race: str, chassis: str = "", learned: Iterable[str] = ()
                    ) -> tuple[str, ...]:
    """The skills a race lets a player pick one more from, or `()`."""
    from combat_engine.db import game

    got = game().execute(
        "SELECT trains_choice, trains_from FROM race WHERE ref = ?",
        (_training_ref(race),)).fetchone()
    if got is None:
        return ()
    if got["trains_from"]:
        return skill_pool(cls, chassis, learned)[0]
    return tuple(sorted(s for s in (got["trains_choice"] or "").split(",") if s))


def _is_small(who: Character) -> bool:
    """Is this character Small? `#1246`.

    Read off `RaceLine.size`, which is the printed column -- the same
    source `chargen.meets`' `size` atom reads, and compared the same way.

    **False for a character with no race**, which is deliberate and
    matches that atom's own note: guessing medium would silently let a
    size rule through for somebody whose size nothing recorded. The
    direction is the safe one here too -- a raceless character keeps what
    it was dealt rather than losing a weapon on a guess.
    """
    line = RACES.get(getattr(who, "race", "") or "")
    return line is not None and str(line.size.value).strip().lower() == "small"


def _born_sight(printed: str) -> list[Any]:
    """What a race's page says it sees in the dark: `query.sees_in`. #2144."""
    from combat_engine.engine.components import Mod
    from combat_engine.engine.query import UNLIMITED_SENSE

    sense = {"low": "low_light", "dar": "darkvision"}.get(printed.lower()[:3])
    return [Mod(what=sense, value=UNLIMITED_SENSE, label="race")] if sense else []


def spawn(world: World, who: Character, square: tuple[int, int], *,
          keep: frozenset[str] = frozenset()) -> int:
    """Put a character on the board and return its entity id.

    `keep` pins cards out of the feat trades -- see `power_swap(keep=)`,
    which has the argument and the measurement. It is a **harness**
    parameter rather than a character attribute, which is why it is here
    and not on `Character`: a pinned card says something about who is
    asking, not about who the character is, and a field would reach the
    sheet, the wire and every replay fixture to say it.

    Empty by default, so every caller but `audit.board` is unchanged.
    """
    from combat_engine.engine.types import modifier

    # **The object the caller handed us**, kept because every deal below
    # rebinds `who` with `replace` and the caller would otherwise learn
    # none of them. `#1745`. Written back at the end of the dealing, not
    # here.
    asked = who
    line = who.line
    build = who.chosen
    # Its own stream, like the loadout's and the feats', and settled first
    # because everything below reads it: a race is two ability scores, a
    # size, a speed, a surge or two and a handful of rows.
    if DEAL_RACES and not who.race:
        who = replace(
            who,
            race=deal_race(
                Random(f"{world.rng.seed}:{who.cls}:{build.name}:race"),
                who.cls,
                build,
            ),
        )
    # **A revenant picks its second race, and only a revenant.** #1029.
    # `rt:r47-t1` prints *"Select a race other than r47"*, so the choice
    # is the trait's and has to be made for it: a field nothing fills is
    # the drawable-and-inert fault, and the trait would stay as dead as
    # the `_inert` marker it carries today.
    #
    # **Its own stream**, like the race's above and the deity's below, so
    # adding this draw moves no other decision's dice -- and keyed on the
    # race rather than on the class, because it exists only for one race
    # and a key naming the class would shift if the class list moved.
    #
    # `other_than=` rather than filtering afterwards: `deal_race`'s own
    # sample is weighted, and dropping a result after the draw would spend
    # a different number of values from the stream depending on what came
    # out, which is the hazard `_trained_skills` records about a pinned
    # set.
    if DEAL_RACES and who.race == SECOND_RACE_FROM and not who.race2:
        drew, picked = deal_second_race(
            Random(f"{world.rng.seed}:{who.race}:second-race"), who.race, who.cls, build)
        who = replace(who, race2=drew, race2_power=picked)
    # Its own stream, like the race's above and for the same reason: adding
    # this draw must not move the dice every other decision reads. `#454`.
    if DEAL_DEITY and not who.worships:
        who = replace(
            who,
            worships=deal_deity(
                Random(f"{world.rng.seed}:{who.cls}:{build.name}:deity"),
                who.cls,
            ),
        )
    # Its own stream again, for the third time and the same reason. `#1078`.
    if DEAL_BACKGROUND and not who.background:
        who = replace(
            who,
            background=deal_background(
                Random(f"{world.rng.seed}:{who.cls}:{build.name}:background"), who,
            ),
        )
    race = RACES.get(who.race)
    # **A copy each, always.** `LONGSWORD` and its siblings are module-level
    # singletons, so every fighter ever built shared one object -- and
    # `Cast.decay` reduces a magic weapon's enhancement *in place*. The
    # moment treasure exists, one character's sword rusting rusts every
    # sword in the game, in this fight and every later one, and nothing
    # anywhere would say so.
    carried = starting_arms(line, build, who.race, who.arms)
    # **The hexblade's pact weapon, appended rather than substituted.** The
    # feature manifests the blade *beside* the implement -- its card reads
    # "while you hold your implement in your other hand" -- so putting it
    # in `Build.weapons` would have taken the rod instead of joining it,
    # because the line above reads `build.weapons or line.weapons` and the
    # `or` is a replacement. Measured on the first attempt: four of the
    # seven warlock legs came out holding a blade and **no implement**,
    # which is every implement power the class has. #730.
    # It is appended further down, once the options have been dealt --
    # see `_pact_weapons`, which reads the option actually recorded
    # rather than drawing a second answer that could disagree with it.
    scores = scores_at(who, line, build)

    # Its own stream, like the loadout's and for the same reason: dealing
    # a character's feats must not move the dice the fight is about to
    # roll, or adding one would change every later roll in the game.
    # **Skills before feats, which is the book's own step order.** Steps 4
    # and 5, in that order precisely so a feat reading *"you must be
    # trained in Thievery"* has an answer. `#1135`, on Camille's call:
    #
    #   > *"At first level, skills should be chosen before feats."*
    #
    # The same key and the same helper `_trained_skills` uses below, so the
    # set the feats are judged against is the set the character ends up
    # with -- plus whatever the feats themselves train, which is additive.
    # A pinned character skips this: its training is already decided and
    # `Party.of` recorded it (`#1113`).
    #
    # **And it is settled before the hand now, not after it**, because a
    # skill power is drawn from the trained set (`#1162`). The book agrees --
    # skills are step 4 and powers step 7 -- and it costs no draw movement
    # of its own: this is a stream of its own on a key of its own, so
    # hoisting the call above the deal changes neither set.
    skills_key = f"{world.rng.seed}:{who.ref}:{who.level}:skills"
    before_feats = who.skills or sorted(
        class_training(who.cls, who.race, Random(skills_key),
                       chassis=getattr(who, "chassis", ""),
                       learned=_learned(who))
    )
    # An empty power list means "deal me a hand", which is what both callers
    # want and what neither of them used to do: each kept its own list of
    # ids and both had gone stale. The draw is seeded off the fight, so the
    # same seed deals the same character, and off a stream of its own, so
    # dealing one does not move the dice the fight is about to roll.
    #
    # `trained` is passed rather than left to `dealt_hand`'s own derivation
    # because a **pinned** `Character.skills` has to win: a sheet dealt by
    # `Party.of` recorded its training, and re-deriving it here would hand
    # the board a character trained in one set and holding powers opened by
    # another.
    # **`feats=who.feats`, which two cards need read before the hand.**
    # `f2618` buys an extra skill-power slot and `f3548` widens which
    # skill powers may be chosen, and both are settled when the hand is
    # dealt -- so a hand drawn in ignorance of the sheet's feats cannot
    # honour either. The feats a *draw* would add are decided below and
    # are not available here; a pinned character's own list is, which is
    # every character `Party.of` deals. Same ordering lesson as `#1427`.
    powers = who.powers or dealt_hand(
        world.rng.seed, who.cls, who.level, build, who_chassis=who.chassis,
        race=who.race, trained=before_feats, feats=who.feats,
        theme=who.theme, pinned=who.choices_pinned, arms=who.arms,
    )
    # **The options the HAND implies, drawn before the feats and handed to
    # them.** 166 written, unmarked heroic feats print a prerequisite naming
    # a sub-option of a class feature -- `cf:warlock-f1s3` -- and not one
    # could ever be offered: `took_options` is drawn a hundred lines below
    # this, so `feats_for` asked `choices.legal_feats` about a character
    # whose forks did not exist yet. Every one of them reported finished by
    # `audit`, `lint` and `blocked.py` and was never dealt. #1427.
    #
    # **The hand only, which is what keeps this out of the cycle.**
    # `_build_options` is handed `[*feats, *powers]` below because a *feat*
    # can ask an option too -- so options genuinely depend on feats and
    # feats cannot simply be moved after them. The forks these 166 want are
    # sub-options of `cf:` rows in the hand, which is settled four lines
    # up, so this pass needs no feat and the full pass below is unchanged.
    #
    # **The same stream as the full pass**, so a fork drawn here and drawn
    # again there is the same fork rather than two rolls of one choice.
    pins = who.choices_pinned
    if who.powers and pins and build.companion and not beast_said(who):
        # A sheet from before the beast was kept: one beast from now on. #2440.
        pins = (*pins, f"option:{BEAST_CHOICE}:{build.companion}")
    from_hand = _build_options(
        list(powers),
        Random(f"{world.rng.seed}:{who.cls}:build-option"),
        build.name,
        key=f"{world.rng.seed}:{who.cls}:build-option",
        # **The sheet's own answer, which both calls must honour.**
        # `#1727`: this key is the FIGHT's seed, so a character's forks
        # were re-drawn every encounter -- 12 of 32 pinned characters came
        # out of each fight different, and not only in their kit: a
        # runepriest's rune and a druid's three summon picks are its hand.
        #
        # Passed to BOTH calls deliberately. `spawn` draws options twice
        # on the same stream on purpose, *"so a fork drawn here and drawn
        # again there is the same fork rather than two rolls of one
        # choice"* -- pinning only one of them would reintroduce exactly
        # the split that comment prevents.
        pinned=pins,
    )
    # A sheet saved before `settle` holds every option's powers. A hand somebody
    # wrote out by hand has no pinned choices, and is left alone. #1923.
    if who.powers and who.choices_pinned:
        powers = settle(powers, from_hand, add=False)
    # The ref each option settled on, which is the shape a prerequisite
    # names. `_trained_skills` already recovers them this way -- cut at the
    # LAST `:cf:`, because `option:{parent}:{value}` carries colons in both
    # halves and `rsplit(":", 1)` yields a ref nothing registers.
    forks = [c[c.rindex(":cf:") + 1:] for c in from_hand if ":cf:" in c]
    feats = who.feats or feats_for(
        who.cls, who.level, build,
        Random(f"{world.rng.seed}:{who.cls}:{build.name}:feats"),
        [*powers, *forks], who.race,
        # **The pre-feat options, so a prerequisite reads the NARROWED
        # line.** `#1330`: `meets`' `armour_prof` and `shield_prof` read
        # the printed class line, so an archer marshal satisfied
        # *"proficient with chainmail"* which its own option denies -- 27
        # requirements that generous.
        #
        # `from_hand` is the pass four lines up, and it already holds the
        # marshal's option: that is why Camille's *"reorder"* needed no
        # reorder. The ordering exists; nothing read it.
        options=tuple(sorted(from_hand)),
        # Which kind, for the training its own page prints. #2096.
        like=Character(who.cls, chassis=who.chassis, race=who.race,
                       choices_pinned=manifest_said(who)),
        # **The pin when there is one, and the fresh draw otherwise.**
        # `#1113` answered this off a pinned set only, so a character dealt
        # from scratch passed nothing and 67 skill-gated feats could never
        # be dealt to one. `#1135` is the other half.
        skills=before_feats,
        # **Unlike skills, this one was always known by now**: the deal four
        # lines up settles it before the feats are drawn, which is the step
        # order skills now have too. `#454`.
        worships=who.worships,
    )
    # **The multiclass follows from the hand**, so it is settled the moment
    # the feats are. `#1161`: nothing recorded which class a character
    # multiclassed into, and four rows are blocked a layer below the
    # symbols they name for want of exactly this one fact.
    #
    # Derived rather than drawn, which is why it costs no stream and
    # cannot move an existing draw: a character multiclasses by taking the
    # feat, and `feat.category` already says which class. A hand with no
    # such feat answers `""`, which every reader of the field answers for
    # -- the same arrangement `race2` has.
    #
    # `who.multiclass or ...` so a hand-built character keeps what it was
    # given, like `who.feats` and `who.powers` above.
    if not who.multiclass:
        who = replace(who, multiclass=multiclass_from(feats))
    # **And now the caller learns what was dealt.** `#1745`. Every deal
    # above binds a NEW `Character` through `replace`, so the object the
    # caller passed in kept its blanks -- measured before this, 40 spawns
    # and 40 blank backgrounds, and not one field changed on the caller's
    # object.
    #
    # That is not cosmetic. It makes a whole class of printed
    # prerequisite unanswerable in practice: `#1537`'s eleven background
    # terms resolve to one row apiece and `drivers.prereq_term` refused
    # all eleven as *never satisfiable*, because no character the dealer
    # produces says where it is from.
    #
    # **Assignment rather than a returned copy**, because `Character` is
    # not frozen and `replace` was never needed to set these -- and
    # because the alternative changes a signature every caller reads.
    #
    # **Only what was blank**, which is automatic: each deal above is
    # already gated on `not who.<field>`, so a hand-built character keeps
    # what it was given and this copies back only what the dealer chose.
    #
    # The consequence worth stating: a `Character` reused across two
    # spawns now carries the first spawn's answers into the second rather
    # than being re-dealt. That is `#1727`'s argument -- a drawn answer
    # should survive, since 12 of 32 pinned characters came out of each
    # fight different before it -- applied to the five fields that ruling
    # did not reach.
    for _field in ("race", "race2", "race2_power", "worships",
                   "background", "multiclass"):
        if not getattr(asked, _field, "") and getattr(who, _field, ""):
            setattr(asked, _field, getattr(who, _field))
    # A feat that hands over a card takes one back, and both halves happen
    # here: a `Cast` opens on a board with the hand already dealt.
    #
    # `cls` and `level` because `Swap.pool` rows draw the **incoming**
    # power from the class list rather than being handed one. Passing them
    # cannot move an existing draw: every row that shipped before `#1114`
    # has `pool=""` and never reaches the branch that reads them.
    #: `option:<feat>:<power>` for each `Swap.pool` row, filled by the
    #: call below and spliced into `BuildState.choices` further down so
    #: the feat's body can read what it drew. #1114.
    swapped_in: set[str] = set()
    powers = power_swap(list(powers), list(feats), cls=who.cls,
                        level=who.level, multiclass=who.multiclass,
                        record=swapped_in,
                        # **The sheet's own answer, when it has one.**
                        # `#1707`: without this a re-tune is undone on the
                        # next spawn, because the draw reads the original
                        # back in the hand and trades it away again. Empty
                        # for a character built from scratch, which is the
                        # old behaviour exactly.
                        pinned=pins,
                        keep=keep,
                        makes=lambda ref: gear_cost(
                            ref, carried, (),
                            _shield_for(line, carried, build.free_hand,
                                        LIGHT_SHIELD in who.arms),
                            build.counts_as) < NEVER)
    # **The build-time options, drawn ONCE here rather than inside the
    # component list.** Two readers want them -- `BuildState.choices`,
    # and the loadout, because the hexblade's pact weapon is one of these
    # forks -- and drawing twice from a stream this pass shares across
    # every asking row would give the two readers different answers. The
    # weapon a character holds disagreeing with the option its sheet
    # records is the kind of fault neither side would report.
    #
    # **Its own keyed stream**, so a drawn option cannot move the dice the
    # fight is about to roll -- the rule every dealer here follows.
    # Without one `_build_options` takes the first printed option, which
    # is what it did before anything could act on the answer. #1085.
    #
    # **The leg goes in**, so a pact-keyed fork is narrowed to the pact
    # this character actually has rather than drawn uniformly across all
    # of them. `OPTION_PACT`. #1264.
    took_options = _build_options(
        [*feats, *powers],
        Random(f"{world.rng.seed}:{who.cls}:build-option"),
        build.name,
        key=f"{world.rng.seed}:{who.cls}:build-option",
        # **The sheet's own answer, which both calls must honour.**
        # `#1727`: this key is the FIGHT's seed, so a character's forks
        # were re-drawn every encounter -- 12 of 32 pinned characters came
        # out of each fight different, and not only in their kit: a
        # runepriest's rune and a druid's three summon picks are its hand.
        #
        # Passed to BOTH calls deliberately. `spawn` draws options twice
        # on the same stream on purpose, *"so a fork drawn here and drawn
        # again there is the same fork rather than two rolls of one
        # choice"* -- pinning only one of them would reintroduce exactly
        # the split that comment prevents.
        pinned=pins,
        usable=superiors_for(who.cls, build, who.race, who.arms, teachers(feats, pins)),
    )
    # **Which beast category the draw settled on.** `#1541`, and it is
    # read off `took_options` rather than drawn again: the two
    # `_build_options` calls share a key precisely so a fork asked twice
    # gives one answer, and drawing here would be a third roll of one
    # choice.
    _beast_drawn = next(
        (c[len(f"option:{BEAST_CHOICE}:"):] for c in sorted(took_options)
         if c.startswith(f"option:{BEAST_CHOICE}:")),
        "",
    )
    # **The implement the specialty names**, now that the option is
    # known. `carried` was built from `build.weapons or line.weapons`
    # before the draw, so this is the first moment the answer exists.
    # `#1718`.
    carried = specialised_arms(carried, took_options)
    # The kind of implement a feat was taken for. #2443.
    cast_line, carried, laid_by = recast(line, build, who.race, carried, pins)
    # **A bonus feat whose prerequisite the card waives**, read off the
    # option its row was dealt. Past `choices.legal_feats` deliberately:
    # that pass asks `chargen.meets`, and both of the feats this reaches
    # print an ability minimum the character need not have. See
    # `WAIVED_FEATS`.
    waived = sorted({
        c.rsplit(":", 1)[-1] for c in sorted(took_options)
        if c.startswith("option:") and any(
            c.startswith(f"option:{row}:") for row in WAIVED_FEATS)
    })
    # The pact weapon, appended to the loadout the page's own way: the
    # feature manifests it *beside* the implement -- "while you hold your
    # implement in your other hand" -- so this must never substitute.
    # `Build.weapons` would have: `carried` above reads
    # `build.weapons or line.weapons` and that `or` is a replacement, so
    # the first attempt gave four of the seven warlock legs a weapon and
    # **no implement**, which is every implement power the class has.
    # #730.
    #
    # **Matched on the whole key, not by splitting one off the end.** An
    # `option:` key is `option:{parent}:{value}` and both halves are refs
    # carrying their own colons, so `rsplit(":", 1)` recovers
    # `warlock-hexblade-f3s4` rather than `cf:warlock-hexblade-f3s4` and
    # finds nothing. It fails *silently* -- the option is recorded, the
    # sheet is right, and the character simply walks in without the
    # weapon its own feature grants.
    for _opt, _ref in sorted(PACT_BLADE.items()):
        if f"option:{PACT_WEAPON_FORK}:{_opt}" not in took_options:
            continue
        _blade = PRINTED.get(_ref)
        if _blade is not None:
            carried.append(replace(_blade))
    # A race's traits and its one racial power are known rows like any
    # other: a trait arms itself at the top of the fight and a racial
    # power goes on the action menu, with no machinery of their own.
    # **Its own stream**, like the loadout's and the feats' above and for
    # the same reason: choosing which racial power a character carries must
    # not move the dice the fight is about to roll. The character still
    # changes -- that is the point, and #680 accepts the fixture re-record
    # it costs -- but it changes through the hand rather than through the
    # roll order. #680.
    # **`extra` is the feats that buy another "choose one" pick.** One
    # card prints it -- `f604`, *"select a new elemental manifestation"*,
    # *"you can take this feat multiple times"* -- and a sheet's feat
    # list holds it once, so this counts one per held feat in the table.
    # See `MORE_MANIFESTATIONS` and `RaceLine.granted`.
    racial = race.granted(
        Random(f"{world.rng.seed}:{who.race}:racial"),
        extra=sum(1 for f in who.feats if f in MORE_MANIFESTATIONS),
        # **The sheet's own answer, when it has one**, for the reason
        # `#1707` gives at the two `power_swap(pinned=)` calls above:
        # without it a person's re-tune is undone on the next spawn,
        # because this draw picks again. `#1446`.
        pinned=who.choices_pinned,
    ) if race is not None else []
    # **And what it chose is RECORDED, which is what `#1446` was really
    # missing.** The issue measured it as *"`Character` carries `race` and
    # `race2` and no field for which 'choose one' rows were picked, so a
    # re-tune has nothing to read or rewrite"*. `choices_pinned` is the
    # field now and these are the records that fill it -- derived by
    # intersecting what `granted` returned with the race's own `one_of`
    # rather than by drawing a second time, which would be a different
    # answer on the same stream.
    manifests = (
        [f"manifest:{race.ref}:{r}" for r in racial if r in set(race.one_of)]
        if race is not None else []
    )
    # Proficiency is the same kind of sentence, and it has to be settled
    # before the shield is, because what is in the other hand decides
    # whether there is room for one. A race trains a character in weapons
    # exactly as a feat does, and says so in the same header field.
    # A feat and a race both open weapons up through the same header field, and
    # only the feat cost a slot -- see `outfit`'s `spent`.
    #
    # **And a class feature does too, which this read two of the three lists
    # for.** A `cf:` row lands in `powers`, so `cf:rogue-scoundrel-f1s3`'s
    # `proficiency=("w3593", "w3596")` was dropped on the floor -- the reader
    # worked and was never reached. Priced like a race rather than a feat and
    # for the reason `outfit`'s `spent=` gives: only a feat costs a slot, so
    # only a feat's weapon may displace one the chassis already chose. #718.
    # **`waived` is folded in here**, not only into `Powers.known`.
    # A bonus feat whose benefit is a *proficiency* has to reach this
    # pass or the permission it grants is lost: the first version
    # added it to the hand afterwards, and an executioner that chose
    # light-shield proficiency came out with no shield and no shield
    # training on four seeds of four.
    # **And a chosen OPTION does too, which is the third list this pass
    # was missing.** A `BUILD_OPTIONS` option never lands in `powers`: it
    # lands in `took_options` as `option:{parent}:{value}`, so
    # `cf:assassin-executioner-f2s2`'s `proficiency=("w3632", "w3750")`
    # was as unreachable as `cf:rogue-scoundrel-f1s3`'s was before `#718`
    # -- and for the same reason, a list the reader never saw.
    #
    # Cut at the **last** `:cf:`, which is what `_trained_skills` does a
    # hundred lines below and for the reason stated there: both halves of
    # an `option:` key carry their own colons, so `rsplit(":", 1)` yields
    # a tail that matches no ref and grants nothing.
    from_options = [v for v in map(option_value, sorted(took_options)) if v]
    from_feats = proficiency([*teachers(feats, pins), *waived], carried)
    from_race = proficiency([*racial, *powers, *from_options])
    from_choice = [
        replace(PRINTED[w])
        for ref in dict.fromkeys((*powers, *from_options, *sorted(took_options)))
        for w in CHOICE_ARMS.get(ref, ()) if w in PRINTED]
    if _is_small(who):
        from_choice = [replace(PRINTED.get(SMALL_FOR.get(w.ref, ""), w))
                       if _too_big(w) else w for w in from_choice]
    fits = cast_through(cast_line, (w for w in (*laid_by, *from_feats, *from_race, *from_choice)
                               if not (_is_small(who) and _too_big(w))))
    belt = outfit(
        carried,
        fits,
        [*powers, *(HANDS_OVER[p] for p in powers if p in HANDS_OVER),
         *(f"{f}b" for f in feats if hands_over(f))],
        # A kind learned later leaves the magic one in hand where it is. #2443.
        spent={w.ref for w in from_feats if w.ref not in teachers(["f1115"], pins)
               or f"hold:{w.ref}" in pins},
        shield=lambda arms: _shield_for(line, arms, build.free_hand,
                                        LIGHT_SHIELD in who.arms),
        counts_as=build.counts_as,
        settled=bool(who.arms),
        free_hand=build.free_hand or _is_small(who),
        wanted={c.removeprefix("hold:") for c in who.choices_pinned
                if c.startswith("hold:")},
    )
    # **A Small character cannot use a two-handed weapon.** `#1246`.
    # PHB Deluxe p.220, the *Weapons and Size* glossary entry, read out of
    # `resources/`:
    #
    #   > *"Small characters use the same weapons that Medium creatures
    #   > do. However, a Small character (such as a halfling) can't use a
    #   > two-handed weapon."*
    #
    # No melee/ranged qualifier -- *"a two-handed weapon"* -- and the
    # weapon tables mark a crossbow Two-Handed.
    #
    # **After `outfit`, not before it**, and that placement is the whole
    # of getting this right. Filtering the class line alone left a Small
    # rogue carrying `w3663` -- a two-handed superior weapon granted by a
    # *proficiency*, which `outfit` appends here. Measured: the early
    # filter dropped `w3629` and missed `w3663` entirely.
    #
    # Nothing enforced any of it before: grepped, the dealer held no size
    # test and the only `two-handed` reads were weapon definitions. The
    # symptom came and went with the draw -- 4 of 5 Small characters held
    # one when `#1246` was filed and 0 of 6 the day it was fixed -- so the
    # guard is asserted against the dealer rather than sampled, which is
    # what that issue's re-measurement argues for.
    #
    # Dropped rather than substituted: a proficiency line offers one
    # representative weapon, so a Small character keeps whatever else it
    # offered and simply does not get the two-handed one. Substituting
    # would invent a weapon the page does not grant.
    if _is_small(who):
        carried[:] = [w for w in carried if not _too_big(w)]
        belt = [w for w in belt if not _too_big(w)]
    # **A feat's armour proficiency widens the chassis's, and this is where
    # it lands.** `#568`: two rows are dealt with the clause inert because
    # nothing read it. The shield goes through `_shield_for` on a widened
    # line rather than past it, so a feat cannot hand a shield to a
    # character whose hands are full -- that rule stays in one place.
    # **Narrowed first, widened after**, which is `#1310`'s whole content:
    # a build option rewrites the class's own grant and a feat then widens
    # from there, so a later feat granting the proficiency back wins.
    line = narrowed_line(line, took_options)
    opened_armour, opened_shield = armour_opened([*feats, *waived, *racial])
    carried_shield = _shield_for(
        _with_shield(line, who.arms, opened_shield), carried,
        build.free_hand, opened_shield > 0 or LIGHT_SHIELD in who.arms,
    )
    lead_with(carried, belt, powers, carried_shield, build.counts_as)

    # First level takes the whole Constitution *score*; every level after
    # takes the class's flat step. Surges take the modifier, not the score.
    con = modifier(scores[CON])
    max_hp = line.hp_first + scores[CON] + line.hp_per_level * (who.level - 1)
    # Heavy armour costs a square whatever the character is, so the race's
    # printed speed is what the penalty comes off -- a 5-square race in
    # scale walks 4. Raceless is the 6 it has always been.
    speed = race.speed if race is not None else 6

    eid = world.spawn(
        Ident(ref=who.ref, role=line.role),
        Position(square=square, size=race.size if race is not None else Size.MEDIUM),
        Side(team=who.team),
        Stats(level=who.level, scores=scores),
        Defenses(values=defences(replace(line, shield=carried_shield), scores, who.level)),
        Health(
            max_hp=max_hp,
            surges=line.surges + con + (race.surges if race is not None else 0),
        ),
        Movement(
            # **Off the table, not a pair of names.** This read
            # `in ("scale", "plate")` and the page gives chainmail a -1 as
            # well, so every chainmail-wearing character has been moving one
            # square too fast. #452.
            speed=speed + ARMOUR_SPEED.get(line.armour, 0),
            modes=dict(race.modes) if race is not None else {},
        ),
        # Level term via scaling.
        Initiative(
            bonus=modifier(scores[DEX]) + (race.initiative if race is not None else 0)
            + background_benefit(who.background).bonus.get("initiative", 0)
        ),
        Conditions(),
        Mods(_born_sight(race.vision) if race is not None else []),
        Budget(),
        # Every character can make a ranged basic attack if it is holding
        # something to make it with; `can_branch` refuses the row to anyone
        # who is not. A monster leaves this empty -- its ranged attacks are
        # its own printed rows.
        Powers(
            known=[*powers, *feats, *racial, *waived],
            ranged="rba",
            owned=spellbook(who.cls, who.level, list(powers), line.spellbook)
            if line.spellbook
            else [],
        ),
        # Everybody has one action point and may spend one a fight. A row
        # that hands out a second says so; the pool is not a class feature.
        ActionPoints(points=1),
        # **Plus the arms the build settled on**, as `chose:<ref>`, beside the
        # leg's name the way `element:` and `beast:` sit there -- a build-time
        # choice with a `Cast` reader and no component of its own.
        #
        # "You select two weapons as your X weapons" is the printed sentence,
        # and it cannot be answered in a fight: the gear is already in hand
        # when the first round opens. What is *held at spawn* is the
        # selection, and deliberately not `Gear.weapons` read live --
        # `c.draw` takes a stowed weapon up mid-fight, so a reader over the
        # hand would be a gate that cannot be false.
        #
        # **`chose:` and not `weapon:`**, which was the first spelling:
        # `Gear.bands` already uses `weapon:<slug>` for a class whose page
        # names weapons one at a time, and two keys that differ only in which
        # identifier they carry is the kind of near-collision that gets read
        # as the same fact. #719.
        # **And the sub-choices the taken rows ask for**, as
        # `option:<ref>:<value>`, from the same reasoning one step on: a
        # feat printing "choose necrotic or cold" asks a question that has
        # no moment in a fight either, because the feat was taken before
        # the character walked in. #758.
        BuildState(
            choices={
                # **The leg's `beast:` record is taken OUT and the drawn
                # one put in.** `#1541`. `who.choices` is a property on the
                # request and cannot see a draw that happens inside this
                # function, so it contributes `beast:<leg.companion>` --
                # the hard-code every dealt ranger used to get.
                #
                # One record either way: `beast:comp:N` is what
                # `c.call_beast` and `loader.companion` both read, so two
                # of them would put two animals on the board.
                *(c for c in who.choices
                  if not (_beast_drawn and c.startswith("beast:"))),
                *([f"beast:{_beast_drawn}"] if _beast_drawn else []),
                *(f"chose:{w.ref}" for w in carried),
                # The hand as well as the feats: a class feature or an
                # item power may ask a build-time question too, and
                # reading only `feats` meant three of `#1112`'s ten
                # claimants could never be answered.
                # **Its own keyed stream**, so a drawn option cannot move
                # the dice the fight is about to roll -- the rule every
                # dealer above follows. Without it `_build_options` takes
                # the first printed option, which is what it did before
                # anything could act on the answer. #1085.
                *took_options,
                # A power a racial trait borrows, picked by a player. #1950.
                *(c for c in who.choices_pinned if c.startswith(
                    ("option:rt:", *(f"option:{ref}:" for ref in OPEN_PICKS)))
                  # What each feat was taken for. #2443, #2448.
                  or taken_for(c, feats)),
                # Which spell of two in the book a mage has ready. #2008.
                *(c for c in who.choices_pinned if c.startswith("ready:")),
                # The pool draw above, under the same `option:` key, so
                # one reader (`Cast.chosen_option`) answers both. #1114.
                *swapped_in,
                # **Which "choose one" racial rows this character carries.**
                # `manifest:<race>:<ref>`, so `Sheet.choices` persists them
                # and `RaceLine.granted(pinned=)` reads them back --
                # the two halves `#1446` needed in order for a rest to
                # change one.
                *manifests,
            }
        ),
        # **Training, which nothing recorded until #565.** Its own stream,
        # like the loadout's and the gear's, so which skills a character is
        # trained in is a property of its seed rather than of how many dice
        # the fight has rolled by the time it is spawned.
        Skills(
            trained=_trained_skills(
                who.cls,
                feats,
                # **A fresh stream on the same key as the pre-feat draw
                # above.** Both start from the same place and the class
                # half is the same prefix of draws, so the set the feats
                # were judged against is the set the character keeps.
                # #1135.
                Random(skills_key),
                who.race,
                # **The pin, and it is why this seed no longer decides a
                # campaign character's training.** The stream above is keyed
                # on `world.rng.seed` -- the *fight's* seed -- so without a
                # pinned set a party re-rolled its skills every encounter.
                # Measured: 4 of 4 fully-pinned characters differed across
                # four fight seeds. `Party.of` deals this once and
                # `Sheet.character` hands it back, exactly as `#1101` did
                # for the kit.
                who.skills,
                # **The class features it holds AND the ones its forks
                # chose**, which train skills no column carries -- see
                # `FEATURE_TRAINS`. Both, because a fork's sub-option is
                # recorded under `option:` and is **not** put in the
                # hand: three of the four rows here are sub-options, and
                # reading the hand alone found none of them.
                [r for r in powers if r.startswith("cf:")]
                #
                # **Cut at the LAST `:cf:`, not with `rsplit`.** An
                # `option:` key is `option:{parent}:{value}` and both
                # halves carry their own colons, so `rsplit(":", 1)`
                # yields `wizard-witch-f1s1` -- which matches no ref and
                # trains nobody. Fourth time this shape has bitten in
                # this file.
                + [c[c.rindex(":cf:") + 1:] for c in sorted(took_options)
                   if ":cf:" in c],
                # **Which build, so the pool is the one the build prints.**
                # Seven of the chassis `declared_chassis` deals print their
                # own `Class Skills` line and used to be trained from the
                # base class's -- a blackguard could never draw four of its
                # printed skills and could draw three it never had. #1423.
                chassis=getattr(who, "chassis", ""),
                learned=_learned(who),
            )
        ),
        Gear(
            weapons=carried,
            # **Every magic item the character possesses is bonded**,
            # which is the printed condition and nothing more: *"during
            # an extended rest, a creature **possessing** a sword of Tyr
            # can bond with the weapon"*, and `chargen` deals a rested
            # character.
            #
            # Wider than the two cards that read it and harmlessly so:
            # `Gear.bonded` is consulted only by a row whose own card
            # asks about a bond, and an item that prints none never
            # looks. The alternative -- bonding only the refs those two
            # rows name -- would put content refs in the dealer, which
            # is the coupling `#758` exists to avoid.
            #
            # **Weapons only, because this is where the weapons are.**
            # `Gear.worn` and `Gear.carried` are filled elsewhere, so a
            # bond to a non-weapon item has to be formed through
            # `c.bond` -- and no card prints one. Both rows reading this
            # are a weapon's.
            #
            # *"Each sword can have only one bonded wielder"* holds by
            # construction: every character carries its own copy. That
            # is the line to re-read the day two characters share one.
            bonded={w.item for w in (*carried, *belt) if w.item},
            # **The kind, not merely whether.** `_shield_for` already
            # returns 0, 1 or 2 and this used to `bool()` it, which is where
            # nine rows' "your shield bonus" went missing. See `Gear.shield`.
            shield=carried_shield,
            # The heaviest of what the chassis trains in and what the
            # feats opened up. `_heaviest` picks by printed word, so
            # joining them is the whole of the comparison. `#568`.
            armour=_heaviest(" ".join([line.armour, *sorted(opened_armour)])),
            # **What this character is trained with**, which nothing recorded
            # before: the chassis's printed lines, plus what its feats and its
            # race opened up. `_attack_bonus` was awarding a weapon's
            # proficiency for merely holding it, so a superior weapon -- whose
            # entire cost is a feat -- was free. #242.
            trained=frozenset(
                w.ref for w in (*line.weapons, *carried, *belt,
                                *from_feats, *from_race)
            ),
            # **And what the page allows, not just what was dealt.** The two
            # answer different questions and #285 is the gap between them:
            # `trained` is this character's own weapons, `bands` is its
            # class's printed proficiency line, so a human picking a
            # different military weapon gets the bonus the book grants.
            bands=line.bands,
            # And the armour half of the same line, which nothing carried
            # before: `Cast.grant_armor` had only the *worn* read, which is
            # an under-grant its own docstring admits and which `p16411`
            # made total -- that row requires you to be unarmoured, so the
            # worn read could only ever answer `cloth`.
            armour_trained=line.armour,
        ),
    )
    # Owned, not held. `Gear.__post_init__` works the grip out from an
    # empty `stowed`, so what a feat let the character carry but not swing
    # is added afterwards -- adding it above would have it counted as a
    # hand in use.
    if belt:
        # `need`: this is inside `spawn`, which put the `Gear` on a few
        # lines up, so a `None` here is a broken build and the `+=` below
        # would raise on it anyway.
        gear = world.need(eid, Gear)
        # Kept in a pocket: worn, it would be cast through ahead of the blade. #2045.
        gear.weapons += [replace(w, worn=w.worn and not line.casts_through) for w in belt]
        gear.stowed |= {w.ref for w in belt if not w.worn or line.casts_through}
    # **Ordinary ammunition for whatever launcher it owns.** Camille's
    # ruling on #520, 2026-10-28 -- 50 pieces, a supplied number because the
    # page prints none for a character. `ammunition.MUNDANE` carries the
    # quote and the reasoning.
    #
    # **Owned, not held**, and after the belt for the same reason the belt
    # is: a crossbow a feat bought and stowed still has bolts for it, and a
    # character that fires nothing gets nothing. Keyed off the launcher's
    # own group through `FIRES`, which is the printed table -- a bow takes
    # arrows and a crossbow does not -- so no vocabulary is invented here.
    #
    # `ref=""` is what makes a mundane piece mundane: `nock` returns the
    # drawn piece's ref onto `ev.ammo`, and an empty one is the honest
    # answer that no *item* rode the shot, which is what `fired_with`
    # already reads. The count still comes down, which is the whole of #520.
    _stock_quiver(world.get(eid, Gear))
    # The thrown half of the same ruling, 5 rather than 50. Not folded into
    # the call above: the quiver is one entry per kind of ammunition and
    # this is one count per weapon, which are different keys for the reason
    # `_stock_thrown` gives.
    _stock_thrown(world.get(eid, Gear))
    # Two consumables on the person, Camille's ruling on #1233. **Its own
    # stream**, like the race's and the feats' above, and that is not
    # decoration: a shared stream would move every draw downstream of it,
    # so dealing potions would silently re-roll the skills and the feats of
    # every character in the tree and cost a replay re-record for a change
    # that adds to the margin. A dedicated key means this adds a hand and
    # moves nothing else.
    #
    # **`who.carried` wins when it is given**, which is `#1101`'s rule one
    # field over: a pinned list is a record of what the party is holding
    # and must not be re-dealt, or a party walks into every encounter with
    # different potions and a drunk one comes back. `story.Party.of` is
    # what pins it. Dealt here only when nothing pinned it, which is every
    # single-encounter caller -- the audit board, `fight.py`, `winrate`.
    # **The mundane kit its own rows require**, on Camille's `#1324`
    # ruling -- an instrument for the race that needs one, a holy symbol
    # for a divine character holding none. Unconditional and rng-free, so
    # it moves no other dealer; `kit_for` has the ruling verbatim.
    #
    # Before the consumables, so a kit item is in `carried` whichever way
    # that call goes -- a pinned party returns early from it.
    _kit = world.get(eid, Gear)
    if _kit is not None:
        for _ref in kit_for(
            who.cls, who.race, [w.slug for w in _kit.weapons] + _kit.carried
        ):
            if _ref not in _kit.carried:
                _kit.carried.append(_ref)
    _stock_consumables(
        world.get(eid, Gear),
        world.get(eid, Powers),
        who.level,
        Random(f"{world.rng.seed}:{who.cls}:{build.name}:consumables"),
        pinned=who.carried,
    )
    # **The executioner's prepared vials**, which are the other half of
    # the card its recipes come from -- see `POISON_VIALS`.
    vials = brewed({*powers, *feats}, {*took_options, *pins})
    if vials and (_gear := world.get(eid, Gear)) is not None:
        _gear.carried.extend(vials.values())
        _offer_carried(_gear, world.get(eid, Powers), list(vials.values()))
    # **The three book rungs**, both halves of each card together:
    # the powers go into the hand and into `Powers.as_daily`, so a short
    # rest does not give them back. Dealing them without the second half
    # would hand the character encounter powers where its own card gives
    # it dailies -- stronger than print, and silent. `SPELLBOOK`.
    #
    # `_build_options` chose them, or the player did.
    _book = {ref: [c[len(f"option:{ref}:"):] for c in took_options
                   if c.startswith(f"option:{ref}:")] for ref in SPELLBOOK}
    if any(_book.values()):
        from combat_engine.engine.dsl import get

        _known = world.get(eid, Powers)
        if _known is not None:
            _ready = set(book_ready([*took_options, *pins]).values())
            _wrote = sorted({r for v in _book.values() for r in v})
            _known.as_daily.update(_wrote)
            _known.known += [r for r in _wrote if r in _ready and r not in _known.known]
            # The rest waits in the book. It holds none of the class's own dailies, which
            # this kind never learns. #2498.
            _known.owned = [r for r in _wrote if r not in _ready] + [
                r for r in _known.owned
                if (row := get(r)) is not None and row.usage is not Usage.DAILY]
    # A racial skill bonus is a sheet number and not a thing that happens
    # in a fight, so it is laid straight into `Mods` where the armour
    # penalty and the enhancement bonus already live -- `engine/skills.py`
    # reads `skill:<name>` off exactly this list. A trait row could not say
    # it: a row is armed at the top of an encounter and a skill check is
    # rolled outside one.
    #
    # **Still `Mods` now that `Skills` exists, and deliberately.** That
    # component is *training* -- a yes or no worth a flat 5 -- and a racial
    # +2 is a bonus on top of it. They add, so they are different stores;
    # folding the race in would have made a trained dwarf and an untrained
    # one indistinguishable.
    if race is not None and race.skills:
        from combat_engine.engine.components import Mod

        mods = world.need(eid, Mods)
        for skill, value in race.skills:
            mods.items.append(
                Mod(what=f"skill:{skill}", value=value, kind="racial", label=race.ref)
            )
    # **The printed altitude limit, in `Mods` for the racial bonus's
    # reasons and one of its own.** All three races that print a fly speed
    # print *"(altitude limit 1)"* in the same sentence, and
    # `falling._altitude_limit` reads `what == "altitude_limit"` straight
    # off this list -- deliberately not through `Mods.total`, because two
    # cards each capping a height both apply and the **stricter** binds.
    #
    # So this cannot be a trait row: a row arms at the top of an encounter
    # and a character may be lifted before one starts, and `r61` has had
    # its fly speed with no ceiling for as long as it has been dealt --
    # which made it stronger than its own page rather than only the two
    # races this change gives wings to. #1508.
    if race is not None and race.altitude:
        from combat_engine.engine.components import Mod as _AltMod

        world.need(eid, Mods).items.append(
            _AltMod(what="altitude_limit", value=race.altitude,
                    kind="racial", label=race.ref)
        )
    # **The background's +2, in `Mods` for every reason the racial bonus
    # is**: it is a sheet number rather than a thing that happens in a
    # fight, `engine/skills.py` reads `skill:<name>` off exactly this list,
    # and a row could not say it because a row arms at the top of an
    # encounter while a skill check is rolled outside one. `#1078`.
    #
    # `kind="background"` and not `"racial"`, so the two are
    # distinguishable on a sheet and so a later house rule can switch one
    # off without the other.
    if who.background:
        from combat_engine.engine.components import Mod as _Mod

        skill = background_skill(who.background, who.choices_pinned)
        if skill:
            # `need`, not `get`: the latter is `Mods | None` and the
            # attribute read is a `types` diagnostic the baseline does not
            # hold. `spawn` added `Mods()` above, so there is one.
            world.need(eid, Mods).items.append(
                _Mod(what=f"skill:{skill}", value=BACKGROUND_BONUS,
                     kind="background", label=who.background)
            )
        for what, value in background_benefit(who.background).bonus.items():
            if what != "initiative":  # That one is on `Initiative`, above.
                world.need(eid, Mods).items.append(
                    _Mod(what=f"skill:{what}", value=value,
                         kind="background", label=who.background))
    # **What a multiclass swap paid or cost.** `power_swap` records
    # `points:<feat>:<delta>` for the two cards that print one --
    # `f2698` gains by the at-will's level band, `f2732` loses by the
    # same bands -- and this is where the pool exists to adjust.
    #
    # Added to the **maximum** as well as the pool: the card says the
    # character *gains* points, not that it starts a day with extra, so
    # a rest must refill to the larger number. Floored at zero, because
    # a class with no points of its own that somehow took `f2732` must
    # not end up owing them.
    traded = sum(
        int(c.rsplit(":", 1)[1])
        for c in swapped_in if c.startswith("points:")
    )
    pool = line.power_points + traded
    if line.power_points:
        pool += sum(more for at, more in POINTS_GAINED.items() if at <= who.level)
    if line.power_points or traded:
        world.add(eid, PowerPoints(points=max(pool, 0),
                                   maximum=max(pool, 0)))
    # Gear last, so it has a `Gear` and a `Mods` to write into. Its own
    # stream again -- dealing treasure must not move the fight's dice.
    # **The pinned kit if the caller brought one, dealt here if not.** Exactly
    # the shape of `who.powers or dealt_hand(...)` above, and for the identical
    # reason -- `Party.of`'s own docstring says it about the hand:
    #
    #     The hand is dealt once, now, off `seed` rather than off whichever
    #     fight the party walks into [...] so leaving it to the fight meant a
    #     party that changed shape between two encounters.
    #
    # Gear was left out of that fix. `world.rng.seed` is the FIGHT's seed, so
    # a party walked into every encounter with a different kit -- measured
    # over four fights in one day, **zero item overlap** -- which silently
    # refreshed every item daily and made `story._wear`'s `spent` filter drop
    # every item spend as belonging to a row the character no longer held.
    # #1101.
    worn: tuple[str, ...] = ()
    copies: list[Magic] = []
    for magic in (who.gear if who.gear is not None else treasure(
            who, Random(f"{world.rng.seed}:{who.ref}:{who.level}:gear"),
            implement=_specialty_of(took_options))):
        # **The off hand is named by the reserved selector, not by a
        # ref.** `equipment._base_for` matches `Weapon.ref`, and the
        # commonest two-weapon hand this tree deals is two of the SAME
        # ref -- where that match takes the main hand every time, which
        # is why `i3037x1`'s clause was unreachable. #1492.
        equip(world, eid, magic,
              onto="off" if magic.ref in OFF_HAND_ONLY else "")
        worn += magic.powers
        copies.append(magic)
    if asks := [ref for ref in item_asks(worn) if ref not in {*powers, *feats}]:
        # Off the sheet if it is there. One found since is settled by who wears it and not
        # by the fight, so it stays what it is. #2441.
        world.need(eid, BuildState).choices.update(item_choices(
            asks, build.name, "" if pins else f"{world.rng.seed}:{who.cls}:build-option",
            pins, item_facts(copies, [*powers, *feats])))
    place(world, eid, square)
    return eid


def sheet(who: Character) -> str:
    """Every number a player would have written down. For reading, not play.

    **The scores are built the way `spawn` builds them, and this used to
    read `dict(line.scores)` raw.** That is the class page's own
    recommendation, which is three transformations short of what a dealt
    character actually has: `scores_for` re-ranks it onto the build's leg
    and swaps in `STANDARD_ARRAY`'s values, the race adds its +2, and
    levels 4 and 8 each raise two scores. So the sheet a human reads
    disagreed with the character the engine fields -- every ability, its
    modifier, the hit points off CON, the surges off CON and all four
    defences.

    `#793`'s item 6, and the only plain bug in that issue. `scores_at` is
    the one place they are added, and `drivers.chargen_sheet` asserts this
    against a really-spawned creature.

    **The skills line prints `-` for a character whose skills are not
    pinned, and that is correct rather than missing.** `Character.skills` is
    an input: `spawn` writes the dealt set into the creature's `Skills`
    component and never writes back to the `Character`. Deriving them here
    is not available either -- `_trained_skills` takes the fight's `Random`,
    so the *chosen* half of a character's training is only decided at spawn.
    So a pinned character -- the `maker.interview` path, which is what this
    function is for -- names its skills, and a dealt one says `-`.
    """
    from combat_engine.engine.types import modifier

    line = who.line
    build = build_of(who.cls, who.build)
    scores = scores_at(who, line, build)
    con = modifier(scores[CON])
    d = defences(line, scores, who.level)
    step = who.level // 2  # what scaling adds at full strength
    return "\n".join(
        [
            f"{who.ref}  level {who.level}",
            "  " + "  ".join(f"{a.value.upper()} {v} ({modifier(v):+d})"
                             for a, v in scores.items()),
            f"  HP {line.hp_first + scores[CON] + line.hp_per_level * (who.level - 1)}"
            f"   surges {line.surges + con}",
            f"  AC {d[AC] + step}  Fort {d[FORT] + step}  "
            f"Ref {d[REF] + step}  Will {d[WILL] + step}"
            + (f"   (level adds {step:+d}, off under bounded scaling)" if step else ""),
            f"  {line.armour}"
            + ("  heavy shield" if line.shield == 2 else "  light shield" if line.shield else "")
            + (f"  {line.weapon.damage} weapon (+{line.weapon.proficiency} prof)"
               if line.weapon else "  implement"),
            f"  powers: {', '.join(who.powers) or '-'}",
            # **Both of these were missing, and both are things a player
            # writes down.** `#793` item 2 is about choosing skills and
            # this is the half that only had to be printed.
            f"  feats: {', '.join(who.feats) or '-'}",
            f"  skills: {', '.join(sorted(who.skills)) or '-'}",
        ]
    )
