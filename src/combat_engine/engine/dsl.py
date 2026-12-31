"""The `@power` decorator, the registry, and the runner.

A row is a header plus a body. The header is data -- it is what the interface
needs in order to list a power, grey it out with a reason, and draw its range
without running anything. The body is code, and the engine never inspects it,
only calls it.

Monster abilities use the same decorator. There is no second mechanism for
them, which is the README's rule that abilities share ops, kept by there
being only one kind of thing to share.
"""

from __future__ import annotations

import contextlib
import re
from collections.abc import Callable, Generator, Iterable, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from enum import Enum
from functools import cache
from typing import TYPE_CHECKING, Any, Literal

from . import settle
from ._weapon_reach import BY_WEAPON, GIVES
from .cast import AttackLost, Cast, OutOfReach
from .components import Build, Gear, Mods, Position, Powers, Stats
from .grid import (
    Square,
    blast,
    blast_placements,
    distance,
    footprint,
    spread,
)
from .monster_math import NORMAL
from .query import action_barred as _barred
from .query import (
    alive,
    allies,
    attack_rolls_twice,
    can_act,
    # **Added to the existing module-level import, not a local one.**
    # `query` is already imported here at module scope, so this costs no
    # new edge and cannot create a cycle -- and `candidates` is on the
    # targeting hot path, where a function-local import would pay the
    # module-lookup on every menu draw. `#1390`.
    compelled_targets,
    creatures,
    cut_off,
    defence,
    enemies,
    is_,
    is_minion,
    line_of_effect,
    my_hits_this_turn,
    my_misses_this_turn,
    on_build,
    own_squares,
    quarry,
    scenery,
    squares,
    targetable,
)
from .query import distance_between as _apart
from .skills import SKILLS
from .triggers import Trigger
from .types import (
    Ability,
    ActionType,
    Condition,
    DamageType,
    Defense,
    Keyword,
    Relation,
    Size,
    Usage,
)
from .types import Relation as _Relation

if TYPE_CHECKING:
    from .ecs import World
    from .events import OpportunityWindow
    from .made import Share

Body = Callable[[Cast], None]


# --------------------------------------------------------------------------
# Range
# --------------------------------------------------------------------------

#: **"An area or a close attack power."** The question five content files were
#: each answering with their own tuple -- `_AREA_SHAPES`, `_SPREAD_OUT`,
#: `BURSTS`, `_SPREAD`, `_SPREADS` -- and four of the five left `"wall"` out.
#:
#: A wall **is** an area power, so the four were under-firing: a printed
#: "area and close attack powers" covers it, and `feats/sorcerer._SPREAD` was
#: the one that had it right. One row is affected in practice (`m5784a4` is
#: the only `wall` row in the tree that declares an attack line at all, 1 of
#: 9), which is what makes consolidating onto the wall-inclusive reading safe
#: as well as correct. #616.
#:
#: **Three neighbouring tuples are deliberately NOT this**, and folding them
#: in would be the "one symbol serving several needs" mistake:
#:
#: * `("ranged", "area_burst", "wall")` at `provokes_on`, `provokes` and
#:   `_legal_from` is *a line aimed away from you* -- it excludes close
#:   bursts and blasts precisely because those do not turn your back on
#:   anybody;
#: * `("close_burst", "close_blast", "area_burst")` in `_stretched` is the
#:   set whose size a `blast_size` modifier can grow, and a wall's size is
#:   its length rather than a radius;
#: * `MELEE_KINDS` and friends in content are the melee question.
AREA_OR_CLOSE = ("close_burst", "close_blast", "area_burst", "wall")


#: The states a printed range may switch size on. Closed, and
#: `Range.__post_init__` raises outside it.
#:
#: Three entries, from the four rows that print one. `aquatic` is **not** a
#: state of the creature at all -- it is a property of the encounter, which
#: `Cast.terrain` already reads and `World.terrain` already holds -- and it
#: is in the same set because it answers the same printed shape: a size the
#: range takes instead, decided by something other than the caster's choice.
#: `"heavy_blade"` is the fourth, and it is the extension point this
#: vocabulary's own error message describes: *"A new one is a line in
#: `OTHER_WHEN` plus a branch in `_other_holds`."* `p12305` prints *"if you
#: are wielding a heavy blade, the range is 10 squares"* and carried a
#: marker naming a whole new `Range` field -- `by_grip` -- where the state
#: switch already existed and wanted one word. #1295.
OTHER_WHEN = frozenset({"bloodied", "grabbing", "aquatic", "heavy_blade"})


def switched(world: World, actor: int, r: Range) -> Range:
    """The printed range with its state-switched size applied, if one holds.

    **The one place the switch happens, called by every site that reads a
    size and has a world.** `dsl.reach_of` is the door for reshapes; this is
    narrower and is needed in places that door does not cover -- `area_of`,
    which must see the unswapped `kind` before it stretches, and
    `_within_reach`, which the explicit-target arm reaches without going
    through `candidates` at all.

    A grant honoured at one site and missed at the next is `keywords_of`'s
    trap and this component's commonest bug, so this is a function rather
    than five copies of two lines. #657.

    Clears the two fields on the way out: the answer is a plain range, and
    leaving them set would let a second application switch an
    already-switched size.
    """
    if r.other_when and _other_holds(world, actor, r.other_when):
        r = replace(r, size=r.other_size, other_size=0, other_when="")
    return r


def _other_holds(world: World, actor: int, state: str) -> bool:
    """Is the state that switches a range's size in force for this creature?

    Every reading is about the **caster**, which is what each card says:
    "while *it* has a creature grabbed", "5 while *bloodied*", "if *you*
    are wielding a heavy blade". A version asking about the target would be
    a different mechanism and no card in the corpus prints one.
    """
    if state == "bloodied":
        from .components import Health

        hp = world.get(actor, Health)
        return hp is not None and hp.bloodied
    if state == "grabbing":
        from .types import Relation

        return bool(world.relations.targets(Relation.GRABBED_BY, actor))
    if state == "heavy_blade":
        # **The printed weapon group, asked of what is in hand.**
        # `query.holding` matches a group, a property, a category or the
        # weapon's own slug, so the printed words are the test and no
        # second vocabulary is minted. Of the caster, like the other three.
        from .query import holding

        # `bool(...)`, because `holding` answers a **list** of the matching
        # weapons and this function is annotated `-> bool`. Truthiness was
        # already correct, so this changes no behaviour -- it stops the
        # signature lying, which `ty` named the moment this file moved.
        return bool(holding(world, actor, "heavy blade"))
    if state == "aquatic":
        # **The encounter, not the creature.** `Cast.terrain`'s own note
        # records that `World.terrain` is empty today (#539), so this reads
        # False in every fight the harness builds -- which makes the row no
        # worse than it was and the clause correct the day a board sets it.
        # Said out loud because an always-False gate is indistinguishable
        # from a misspelled one, which is the fault `TERRAIN_WORDS` exists
        # to prevent.
        return "aquatic" in getattr(world, "terrain", frozenset())
    return False


@dataclass(frozen=True)
class Range:
    """How far a power reaches, and what shape it arrives in."""

    #: **Seven words, histogrammed off every row and every branch** -- this
    #: was a six-word comment omitting `wall`, and a first draft of
    #: `shape_of` guessed `area_wall` from it and matched nothing:
    #:
    #:     personal 10,359   melee 6,939   ranged 2,942   close_burst 1,761
    #:     close_blast 619   area_burst 577   wall 9
    #:
    #: `wall` is nine rows, which is exactly why a comment could lose it and
    #: nothing would notice. Count it off `REGISTRY` rather than trusting
    #: this list.
    kind: str
    size: int = 1
    #: For an area burst: how far away the origin square may be.
    within: int = 10
    #: "Area burst 1 within 40 (minimum range 10)": no nearer than this. #2737.
    minimum: int = 0
    #: The other half of a range line that prints two -- "Melee or Ranged
    #: weapon". Seventy-two rows in PHB1 do, across cleric, ranger, rogue
    #: and warlord, and a row that can only hold one of them is declared
    #: half-right with nothing to say so.
    alt: Range | None = None
    #: "Ranged weapon" -- the range is **the wielded weapon's**, not a
    #: number on the card. 110 rows print it and every one of them was
    #: given an invented fixed size instead: 20 on seventy-four, 10 on
    #: thirty-one, 5 on five. A ranger with a longbow was shooting 10
    #: squares where the weapon reaches 20, and `Weapon.ranged`'s second
    #: number -- the long range -- had no reader anywhere in the tree, so
    #: `resolve._long_range` could charge its -2 only for shots the
    #: targeting had already refused.
    #:
    #: `size` stays as the fallback for a creature holding nothing that
    #: shoots, which is what a monster's improvised throw comes to.
    by_weapon: bool = False
    #: The second number of "Ranged 20/40": past `size` and up to here, at -2. For a stat
    #: block, which holds no weapon to read it off. #2628.
    long: int = 0
    #: Whose square the range is measured from, when it is not the caster's.
    #: `"companion"` is the shaman's whole attack line -- "Melee spirit 1" --
    #: and 48 of its rows are that and nothing else. `c.strike(from_=)`
    #: already aimed the roll correctly; what refused the row was this
    #: measurement, taken before the body ever ran.
    from_: str = ""
    #: A size the range takes **instead** while a named state holds: "Close
    #: burst 2 (**5 while bloodied**)", "Melee 2, or 1 **while it has a
    #: creature grabbed**". Four rows, three heroic.
    #:
    #: **Not `alt`, which is a printed choice.** `m5193a2` really does print
    #: "Close blast 3 **or** area burst 3 within 10" and the caster picks;
    #: these four are not choices -- the state decides, and offering a
    #: branch would put a menu entry in front of the player the card does
    #: not have.
    #:
    #: **A word, not a callable**, so the header stays data. `dsl.reach_of`
    #: resolves it and is handed the world and the actor, which is what #614
    #: built it for. `Power.reach_of` still answers the print.
    #:
    #: All four rows declared the **permissive** size and narrowed in the
    #: body, with two docstrings arguing for it -- "the permissive reach is
    #: the one the chooser must offer". Measured: with an enemy at three
    #: squares, `m1826a4` and `m6683a0` both offered it unbloodied, where
    #: the card allows two. A header wider than the card offers an illegal
    #: target and the body then *redirects* the swing. #657.
    other_size: int = 0
    #: The state that forces `other_size`. A closed vocabulary --
    #: `OTHER_WHEN` -- and `Range.__post_init__` raises on anything else,
    #: for the reason `DIFFICULT_LABELS` does: a word nothing reads is a
    #: clause that never fires on a row that looks finished.
    other_when: str = ""

    #: **Squares ADDED to whatever this range resolves to**, fixed and by
    #: ability. Not a size -- which is the correction `#1315` turned on.
    #:
    #: Six augment reach overrides across four rows were written as a
    #: replacing size -- `Augment(1, reach=Melee(2))` for a card printing
    #: *"your reach increases by 1"* -- and **every one of them was
    #: discarded**. `_reach_of`'s by-weapon melee branch answers
    #: `(weapon reach) + GIVES[ref] + stretch` and never reads `size`, as
    #: its own docstring says of the `stretch` it once threw away. All four
    #: rows print *"Melee weapon"*, so all four took that branch.
    #:
    #: `p4313` is the row that works and shows why: it prints *"Melee
    #: weapon +1 reach"*, the ETL recorded the +1 in `GIVES`, and the sum
    #: above picks it up. `GIVES` is keyed by **ref**, so it can say what a
    #: card grants and not what one of its augments grants -- which is the
    #: gap these two fields fill.
    #:
    #: `grows_by` is the variable half and `p12422`'s Augment 2 is the only
    #: card in the corpus printing one: *"your reach increases by a number
    #: of squares equal to your Charisma modifier."* Censused across every
    #: spec table; two other hits were false positives (`f2650` is
    #: telepathy range, `f2706` is extra damage).
    #:
    #: Added at **both** of `_reach_of`'s return sites, because an increase
    #: means the same thing to a fixed-number row and a by-weapon one.
    grows: int = 0
    grows_by: Ability | None = None

    def __post_init__(self) -> None:
        if self.other_when and self.other_when not in OTHER_WHEN:
            raise ValueError(
                f"Range(other_when={self.other_when!r}) names no state"
                f" anything reads. Known: {', '.join(sorted(OTHER_WHEN))}."
                " A new one is a line in `OTHER_WHEN` plus a branch in"
                " `_other_holds`."
            )
        if bool(self.other_when) is not bool(self.other_size):
            raise ValueError(
                "Range: `other_size` and `other_when` go together -- one"
                " without the other is a size nothing switches to, or a"
                " state that switches to nothing."
            )

    def __str__(self) -> str:
        mine = {
            "melee": f"Melee {self.size}",
            "ranged": f"Ranged {self.size}" + (f"/{self.long}" if self.long else ""),
            "close_burst": f"Close burst {self.size}",
            "close_blast": f"Close blast {self.size}",
            "area_burst": (f"Ranged weapon, burst {self.size}" if self.by_weapon
                           else f"Area burst {self.size} within {self.within}"),
            "wall": f"Area wall {self.size} within {self.within}",
            "personal": "Personal",
            "sight": "Any distance you can see",
        }[self.kind]
        return f"{mine} or {self.alt}" if self.alt else mine

    def branch(self, which: int) -> Range:
        """One branch on its own. 0 is this range, 1 is the other.

        Branch 0 drops `alt`, so the thing handed round afterwards is a
        plain single range and nothing downstream has to keep remembering
        that it might be half of a pair.
        """
        if which and self.alt:
            return self.alt
        return (
            Range(
                self.kind,
                self.size,
                self.within,
                by_weapon=self.by_weapon,
                long=self.long,
                from_=self.from_,
            )
            if self.alt
            else self
        )

    @property
    def branches(self) -> tuple[int, ...]:
        return (0, 1) if self.alt else (0,)


def Melee(
    n: int = 1, *, by_weapon: bool = False, from_: str = "",
    other_size: int = 0, other_when: str = "",
    grows: int = 0, grows_by: Ability | None = None,
) -> Range:
    """`by_weapon` for a row the compendium does not list, which is `mba`.

    The melee branch of `_reach_of` decides by `BY_WEAPON`, a set
    `scripts/reaches.py --emit` derives from the compendium -- so an
    **engine-declared** row can never be in it however plainly its reach is the
    weapon's. `Ranged` has taken this argument all along for the same reason.
    """
    return Range("melee", n, by_weapon=by_weapon, from_=from_,
                 other_size=other_size, other_when=other_when,
                 grows=grows, grows_by=grows_by)


def Ranged(
    n: int, *, alt: int = 0, by_weapon: bool = False, from_: str = "",
    other_size: int = 0, other_when: str = "", long: int = 0,
) -> Range:
    """`long=` is the second number of "Ranged 20/40".

    **`alt` is a second printed range for the same kind of attack**, and
    it is the branch axis doing what it already does rather than a new one.

    `Range.branches` is `(0, 1) if self.alt else (0,)` -- it has never cared
    that the two halves were a melee and a ranged one, and `MeleeOrRanged`
    is a three-line factory over the same field. So a card printing one
    range in its header and another for one leg of its class's fork is two
    branches, gated the way every branch is: `requires` on branch 0 and
    `requires_alt` on branch 1, read by `Power.requires_of` and enforced by
    `can_branch`.

    `p3404` is the case -- *"Ranged 5"* with *"The range is 10 instead of
    5"* on the Dark Pact leg. Its marker asked for a
    `Power.range_from_build`, and the reason it gave was exact: the range
    "has to hold while the engine picks targets, and targeting is settled
    from the header before this body is entered". That is precisely what a
    branch is, so no new field was needed.

    **Exactly one branch is open per character**, because the two gates are
    complements -- so this does not add a redundant menu entry, and
    `usable` refuses the row only when *no* branch is open."""
    return Range("ranged", n, by_weapon=by_weapon, from_=from_, long=long,
                 other_size=other_size, other_when=other_when,
                 alt=Range("ranged", alt) if alt else None)


def CloseBurst(
    n: int, *, from_: str = "", other_size: int = 0, other_when: str = "",
) -> Range:
    return Range("close_burst", n, from_=from_,
                 other_size=other_size, other_when=other_when)


def CloseBlast(n: int, *, from_: str = "") -> Range:
    return Range("close_blast", n, from_=from_)


def AreaBurst(n: int, within: int, *, by_weapon: bool = False, minimum: int = 0) -> Range:
    """`by_weapon`: the square may be as far off as the weapon in hand shoots. #2335."""
    return Range("area_burst", n, within, by_weapon=by_weapon, minimum=minimum)


def Wall(n: int, within: int) -> Range:
    """"Area wall 5 within 10": `n` squares of barrier, laid within `within`.

    Its own kind rather than an area burst, because what it covers is not a
    template -- the caster picks a run of contiguous squares, which is the
    printed rule -- and because what it leaves behind stops movement and
    line of effect where a burst leaves nothing at all. `c.wall` raises it.
    """
    return Range("wall", n, within)


def MeleeOrRanged(
    melee: int = 1, ranged: int = 10, *, by_weapon: bool = False, long: int = 0
) -> Range:
    """"Melee or Ranged weapon" -- one printed line, two ways to use it.

    The two branches disagree about more than distance: whether using it
    provokes, which weapon it rolls, and often which ability attacks. Each
    is offered as its own option, so picking one is a thing the player does
    rather than something decided at declaration time.

    `by_weapon` lands on the **ranged half alone**. Only that half is the
    weapon's range; putting it on the melee half too would send
    `_reach_of` to `Gear.ranged` for a swing, and a ranger holding a
    longbow would reach forty squares with a sword.
    """
    return Range("melee", melee, alt=Range("ranged", ranged, by_weapon=by_weapon, long=long))


PERSONAL = Range("personal", 0)

#: "An enemy you can see", with no range line: any distance, and **not** a ranged
#: power, so using it draws no free attack. The size is only farther than any board.
#: #2457.
SIGHT = Range("sight", 200)

#: A personal reach with a **second branch**, for a card whose own Special
#: is a different action cost on the same power.
#:
#: Two branches of the same kind, which is what `Range.alt` has always
#: allowed -- the field has never cared that the halves were a melee and a
#: ranged one, and `MeleeOrRanged` is a three-line factory over it. Paired
#: with `Power.action_alt`, which is the one thing `_aiming_branch` still
#: took from the row rather than from the branch.
#:
#: A factory rather than exporting `Range` into `content/`: a row should not
#: have to know the constructor to say "this card prints two action costs".
def PersonalPair() -> Range:
    return Range("personal", 0, alt=Range("personal", 0))


def MeleePair(n: int = 1) -> Range:
    """A melee line with two branches at the same reach.

    `PersonalPair`'s melee sibling, and for the same reason: `branches` is
    read off `Range.alt`, so a card with **two action costs and one reach**
    needs a second branch to hang the second cost on. `m1171a1` and
    `m1178a1` both print *"standard or opportunity"* over one melee 1
    attack.

    **Not `Melee(alt=)`**, deliberately: `Melee` takes seven keyword
    arguments describing one reach, and an `alt` among them reads as a
    *different* reach -- which is what `Ranged(alt=)` means and is the
    opposite of this. A named constructor says "two branches, same line"
    once, where a kwarg would invite `Melee(1, alt=2)` and quietly change
    where the power reaches.
    """
    return Range("melee", n, alt=Range("melee", n))


#: `Power.moves_first`: how it goes, and how far, which may ask the user's build.
#: "charge" runs at whoever it is aimed at, and its distance is not read.
type MovesFirst = tuple[Literal["shift", "move", "teleport", "charge"],
                        int | Callable[[Any], int]]


@dataclass(frozen=True)
class Augment:
    """One printed "Augment N" clause, declared in the header.

    A psionic at-will prints its base effect and then one or two augments:
    spend that many power points **as you use it** and you get the
    augmented form instead. Most of those clauses are a different die or an
    extra rider and the body can say them on its own, asking
    `content.powers.augment.augment` how many points went. That is the
    older, body-side arrangement and it stays exactly as it was.

    This is for the clauses a body *cannot* say, which is every one that
    rewrites the header: a close burst where the base is a melee swing, a
    second target, a longer reach, a charge. **Targeting happens before the
    body runs**, so by the time a body could choose, the targets are
    already picked -- which is why twenty-nine of these were recorded in
    `docs/blocked.json` rather than written.

    So the spend is settled *before* targeting, the same way `branch`
    settles which half of a "Melee or Ranged" line is in play, and each
    affordable augment is offered as its own entry in the action menu.
    Picking one is then something the player does, and something a policy
    scores, rather than something the body decides after the fact.

    Every field left `None` falls through to the base row's, so an augment
    that only widens the burst names only `reach`.
    """

    #: Power points this form costs. 0 is legal: a handful of rows print
    #: "Augment 0", a free alternative form.
    cost: int
    reach: Range | None = None
    target: Target | None = None
    attack: Attack | None = None
    damage: Damage | None = None
    #: "You can shift and then charge, using this power in place of the
    #: charge's melee basic attack" -- the augmented form *is* a charge
    #: where the base is a standing swing. Read before the body, like the
    #: header field it shadows.
    charges: bool | None = None
    #: `Power.moves_first`, for a form that moves where the base stands still.
    moves_first: MovesFirst | None = None

    @property
    def rewrites_nothing(self) -> bool:
        """True when this form overrides no header line.

        `p2621` and `p11169` are why. Both print an Augment 1 whose entire
        content is the Special granting the opportunity-attack
        substitution: no Hit line, no new reach, no new target. So the form
        has to exist -- it costs a power point and it is what `Power.basic_at`
        points at -- while being worth nothing on an ordinary standard
        action, and `actions._aimings` skips it there so a policy cannot
        buy it for nothing.

        Reads the declaration and not the body, which is the limit worth
        knowing: a form that rewrites no header line but *is* read by the
        body would answer True here. Neither of the two does -- `p11169`
        asks only `c.augment == 2` and `p2621` only `augment(c, 2)` -- and
        a third row of that shape wants the body's own gate, not this.
        #1298.
        """
        return all(
            getattr(self, f) is None
            for f in ("reach", "target", "attack", "damage", "charges", "moves_first")
        )


@dataclass(frozen=True)
class Summon:
    """A creature a power puts on the board, defined by the power itself.

    Thirty-six rows across wizard, druid, invoker, psion and artificer
    print a stat block inline -- speed, defences, an attack line -- and give
    it no compendium id, so `c.summon(ref)` had nothing to name and every
    one of them was left out of the tree.

    It is spawned as a `Companion`, which is exactly the right shape and
    was built for the shaman: targetable, takes no turn, no vote on whether
    the fight is over. A 4e summon acts only when its summoner spends an
    action commanding it, so having no initiative slot is the rule rather
    than a simplification.

    The numbers default to the summoner's, because that is what most
    printed blocks say -- "its defences equal yours" -- and `defences` is an
    offset from them rather than an absolute, so a block printing "your
    defences +2" is `defences=2`.
    """

    #: Hit points. 0 means the summoner's healing surge value, which is the
    #: commonest printed line by a wide margin.
    hp: int = 0
    speed: int = 6
    #: Added to each of the summoner's defences. A block printing "+2 to
    #: AC and Fortitude" is not this -- pass `per_defence` instead, or
    #: Reflex and Will come out two too high, which happened to five rows.
    defences: int = 0
    #: One offset per defence, by name: `{"ac": 2, "fort": 2}`. Overrides
    #: `defences` for the ones it names.
    per_defence: dict[str, int] | None = None
    #: Large creatures arrive Large. Two druid blocks print one and both
    #: were spawned Medium, which is a square of footprint and a reach.
    size: str = "medium"
    #: Its own attack, for a block that prints one. Without it the summon
    #: rolls whatever row commands it, the way a conjuration does.
    attack: Attack | None = None
    damage: Damage | None = None
    #: Movement modes with their own speeds -- `{"fly": 6, "climb": 3}`.
    #: A bare tuple of names could not say "speed 0, fly 6", which three
    #: blocks print, and they had to correct it by hand in the body.
    modes: dict[str, int] | None = None
    #: What the creature does on a round nobody gave it an order -- the
    #: printed Instinctive Effect. Ten blocks print one and each prints a
    #: different priority list, so it is the block's own code rather than a
    #: flag: handed the cast driving it and the creature's id.
    #:
    #: `Cast.instinctive` is the only caller, and it rebinds the cast to
    #: the ref that did the summoning first, so `c.command` inside here
    #: reads this block's attack line and not the row spending the action.
    instinctive: Callable[[Cast, int], None] | None = None
    #: The printed commands beyond the shared `attack` line above, as
    #: `((cost, ref), ...)`. Each ref is **an ordinary row**, declared
    #: like any other and named here.
    #:
    #: **A row rather than a bundle of fields, because the printed commands
    #: differ in everything.** Six power rows gave the shared line more
    #: than it can say: `p3314`'s standard is a close burst 1 where its
    #: opportunity is melee 1; `p11840`'s takes one or two creatures;
    #: `p7641`'s is "melee 1 or ranged 5" and its opportunity marks;
    #: `p11842`'s turns the imp invisible and `p11296`'s heals an ally.
    #: No fixed set of fields says that last pair -- they are body code --
    #: so the command gets a body, which content already knows how to
    #: write.
    #:
    #: Three things make this cheap and each was measured rather than
    #: assumed. `actions.perform`'s `kind == "command"` branch already ends
    #: in `use(world, beast, action.ref, ...)` and has never been specific
    #: to `Powers.basic`. A summon already carries the summoner's `Stats`
    #: **identically**, so a command declared `Attack(WIS, vs=REF)` rolls
    #: the right numbers from the beast and none of `Cast.command`'s
    #: `bonus_for` machinery is reproduced. And `_aimings` reads the named
    #: row's reach and target line, so a burst command is aimed as a burst
    #: for free.
    #:
    #: `Cast.summon_inline` grants these into the creature's `Powers.known`
    #: -- without that `actions._commands` cannot offer them, since
    #: `dsl.use` refuses a row the creature does not know.
    #:
    #: Empty by default, so every summon that declares none keeps the
    #: single shared line and the `Powers.basic` path. #1360.
    commands: tuple[tuple[ActionType, str], ...] = ()
    label: str = ""



# --------------------------------------------------------------------------
# Targets
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Target:
    """Who a power may be aimed at.

    `side` filters the pool, `count` caps it, and `pick` says whether the user
    chooses (a single-target power) or the power simply takes everyone in the
    area (a burst).
    """

    side: str = "enemy"  # enemy | ally | any | other | self
    count: int = 1
    #: True when the area decides, so every legal creature is a target.
    everyone: bool = False
    label: str = ""
    #: A printed target line naming what the creature must have in hand:
    #: "one creature wielding a magic weapon or implement". Filtered through
    #: `query.holding`, so `"magic"` means an enhancement bonus and anything
    #: else is a weapon group or property. Without it the row is aimed at
    #: creatures that have nothing for it to do anything to.
    holding: str = ""
    #: The target must have **something to take away** -- a printed "one
    #: creature carrying equipment", where the effect animates or ruins what
    #: it finds.
    #:
    #: **Not `holding=""`**, which is the no-filter default: `query.holding`
    #: answers about what is *in hand*, so a creature in armour with a
    #: shield and no weapon drawn passes it by being unfiltered rather than
    #: by qualifying. This asks the wider question.
    #:
    #: Armour is deliberately **not** counted on its own: `Gear.armour`
    #: defaults to `"cloth"` for every creature in the game, so a filter
    #: that honoured it would pass everybody and read exactly like a filter
    #: that worked. Weapons in hand, weapons on the belt, and a shield are
    #: the things a card of this shape does something to.
    carrying: bool = False
    #: *"the nearest enemy to you that you can see"* -- a target line that
    #: names a position rather than a property. `cf:ranger-f1c0`'s quarry
    #: prints it and `cf:ranger-f1` was taking any creature, its note
    #: reading *"a choice the ranger makes and the interface offers, so the
    #: target comes in as `c.target` like any other"*. That is true of who
    #: *chooses*; it left the restriction unenforced, so the policy and the
    #: page could both name a far enemy.
    #:
    #: Read through `query.nearest_enemy`, which is where the ties and the
    #: one card that **widens** what counts both live -- `cf:shaman-f0s3`
    #: lets an ally count anything beside its spirit. So declaring this
    #: makes that clause mean something, which is why the two landed
    #: together. #1251.
    nearest: bool = False
    #: Not one a curse is on already, whoever laid it. #2457.
    uncursed: bool = False
    #: The target must be a creature of **this block**, by ref -- "up to
    #: four of its own kind", "each ally of its own kind".
    #:
    #: **Nine rows filtered this in their bodies and that is not the same
    #: thing.** A body check runs after the targeter has already chosen, so
    #: a row printing "up to four of its own kind" was offered any four
    #: allies, rejected the wrong ones one at a time and paid nothing for
    #: them -- the count is spent on candidates the card never allowed.
    #: Declared here instead, so `candidates()` and `use` agree, which is
    #: the whole reason `_stands_right` is one predicate (#381).
    #:
    #: A ref, never a name: `Ident.ref` is what a monster carries. The one
    #: special value is **`"own"`** -- "of its own kind", which is the
    #: commonest printing of this line and cannot be a literal, because
    #: the block being asked for is whichever creature is casting. Four of
    #: the eight rows print it that way, and two of those name a *different*
    #: block (`m858a2` wants `m499`), so the two spellings are not
    #: interchangeable and guessing from the row's own ref would be wrong.
    ident: str = ""
    #: Read `kinds` and `ident` as **either** rather than both.
    #:
    #: **Named narrowly on purpose, and the first version was not.** I
    #: called this `any_of`, and four rows already carry
    #: `dropped=("Target.any_of",)` meaning the *general* disjunction over
    #: any two fields -- `m6172a2` says it outright, "until `Target.any_of`
    #: can hold two alternatives", wanting flanked **or** prone, and
    #: `m5302a4` wants immobilised **or** grabbed. Taking that name for
    #: this narrower thing would have made the symbol exist without
    #: satisfying a single row that asked for it, which is exactly the
    #: fault `content/CLAUDE.md` states: a symbol doing duty for two needs
    #: cannot go red or green correctly for either.
    #:
    #: The general `Target.any_of` **landed in #656** and those four rows
    #: were written in the same wave; this comment said it was "still
    #: unbuilt and still wanted" for as long as that took, which is the
    #: hazard of arguing a gap in the place the gap is not. The naming
    #: argument above still holds and is why the two fields are two
    #: fields: this one says only what it does.
    #:
    #: Eight rows print one sentence that needs it: "allies of its own
    #: sort" counts an ally that carries the printed type word *or* one of
    #: the caster's own block. Nine with `m1138a4`, which says it the other
    #: way round -- an orc *or* its own block -- and was the last row still
    #: marked `Target.ident`. #570.
    #:
    #: **Neither test alone is right, and the data is why.** The type words
    #: are real -- 101 of them across `monster.keywords` -- but uneven: only
    #: 11 stat blocks carry `kobold`, and `m906`, whose card rallies
    #: kobolds, is not one of them. Its line reads `(reptile)`. So `kinds`
    #: alone narrows the offer to the 11 and **excludes the caster's own
    #: kin**, which is the one thing the card is certainly about; `ident`
    #: alone drops every other stat block of the same family. The cards
    #: print the union and so does this.
    #:
    #: **Scoped to those two tests on purpose.** A general "any of these
    #: filters" would be a different and much vaguer field: every other
    #: clause on a target line is a restriction that genuinely compounds --
    #: a Medium *and* unheld object, a bloodied *and* adjacent enemy -- and
    #: OR-ing those would widen pools no card widens.
    kind_or_ident: bool = False
    #: The two clauses an object target line prints on top of its side.
    #: `max_size` is "Medium or smaller"; `loose` is "not fastened in place
    #: or held by a creature". Fields rather than sides of their own,
    #: because they are two restrictions on one pool and not two pools.
    max_size: Size | None = None
    #: **The same clause pointed the other way**, which `max_size` had no
    #: sibling for. *"One adjacent Medium or larger enemy"* is `p16462`,
    #: whose whole body was written and whose target line could not be.
    #:
    #: Printed side by side across the corpus and meaning opposite things:
    #: *"Medium or smaller"* on a row that grabs or swallows, *"Medium or
    #: larger"* on one that hides behind its target or climbs it. **11 rows**
    #: print the second -- feats, an item and monster abilities -- so this is
    #: not one row's field.
    #:
    #: Inclusive at both ends, like `max_size`: *"Medium or larger"* admits
    #: Medium. Compared on `Size.order`, which is what makes the two
    #: comparable at all. #1319.
    min_size: Size | None = None
    #: **The same clause with no printed category: "of your size or
    #: smaller".** `max_size` holds an absolute band, so a relative line
    #: could not be declared at all -- the answer depends on who is using
    #: the row, and a header is read before any caster is known.
    #:
    #: **An offset in size categories and not a flag**, because only one of
    #: the two rows that print this says plain "or smaller". `p16573` is
    #: `0`; `p13437` prints *"your size, smaller than you, or one size
    #: category larger"*, which is `1`. A bool would have been written
    #: first and then found wanting by the second row -- `Size.order` is
    #: consecutive, so the offset is the whole generalisation.
    #:
    #: Compared against the **actor's** size, inclusive at the top, and it
    #: composes with the absolute bands rather than replacing them.
    #:
    #: It does **not** belong in the body, which is `Target.ident`'s own
    #: ruling: a body check runs after the targeter has chosen, so the row
    #: is offered creatures the card never allowed and spends its target
    #: count on them. #1341.
    max_size_relative: int | None = None
    loose: bool = False
    #: **The two weight clauses an object target line prints**, beside
    #: `max_size` and `loose` and for the same reason: they are further
    #: restrictions on one pool, not pools of their own.
    #:
    #: `max_weight` is a printed number -- `p11273`'s *"an object that
    #: weighs 400 pounds or less"*. `liftable` is the printed *phrase* --
    #: `p11358`'s *"one object you can lift"* -- which PHB p223 settles as
    #: Strength x 20, read per aimer by `query.lift_limit`. Two fields
    #: because one is a constant on the card and the other depends on who
    #: is doing the aiming.
    #:
    #: **An object with no weight recorded passes neither**, which is the
    #: whole reason `Scenery.weight` defaults to `0` meaning *unknown*: a
    #: crate nobody has weighed must not read as a feather. So both rows
    #: offer no object until a scene records one, which is correct
    #: behaviour rather than a gap -- the alternative is offering every
    #: statue in the room as liftable. #1307.
    max_weight: int = 0
    liftable: bool = False
    #: **"One creature **or** object"** -- the pool is the `side`'s
    #: creatures *plus* the scenery, which six rows print and none could
    #: say. `p465` ("one creature or object"), `p13128` ("one creature or
    #: unattended object"), `p11273`, `p11358`, `i1145p1` and `x2_117`.
    #:
    #: **A pool widening, not a filter, which is why it is not `any_of`.**
    #: That field's own note explains the difference and declines this very
    #: job: *"`side` is not part of an alternative ... Widening the outer
    #: side to `"any"` and testing the side per alternative would work and
    #: has not been built, because one row is not the evidence for putting
    #: a pool test inside a predicate that has never had one."* This keeps
    #: the pool test in the pool: `candidates` unions the two lists and
    #: `_stands_right` is untouched, so the predicate still has no notion
    #: of a side.
    #:
    #: **Therefore it is deliberately NOT in the relational guard list
    #: below.** That list decides whether `_stands_right` runs at all, and
    #: this field is not tested there -- naming it would run the predicate
    #: for rows that need none. The guard's own warning is about fields
    #: added *to the predicate*; this one never reaches it.
    #:
    #: Composes with the two clauses above rather than replacing them:
    #: `loose=True` reads as "unattended" and already passes creatures
    #: untouched, and `max_size` applies to whichever half is handed in.
    #: `side="object"` stays the spelling for a line that admits **only**
    #: an object, which `x2_117` and the one row already using it print.
    objects: bool = False
    #: A printed target line narrowed by how the creature stands **to the
    #: caster**: "one creature grabbed by it", "the creature marked by you".
    #: Measured outward from the caster -- `holds(relation, actor, target)` --
    #: because every one of these is asymmetric. "Grabbed by it" is not
    #: "grabbed", which is exactly the distinction a `Condition` cannot draw,
    #: and why these rows could not be written against `Conditions`.
    #:
    #: `HIDDEN_FROM` is the exception and is routed through `query.unseen_by`
    #: rather than read off the triple -- see `_stands_right`. Sight has two
    #: more inputs than the relation carries.
    relation: Relation | None = None
    #: Inverts `relation`. Three rows print the opposite -- "one creature
    #: **not** grabbed by it", "one creature that **can see** it" -- and
    #: without this they would silently become their own opposite, which is
    #: worse than being unwritten.
    without: bool = False
    #: "One creature granting combat advantage to it." Deliberately **not** a
    #: `relation` value, for two independent reasons. `Relation.GRANTS_CA_TO`
    #: is stored with its arguments the other way round (`query.py` reads
    #: `holds(GRANTS_CA_TO, target, attacker)`), so routed through the field
    #: above it is inverted and still returns a bool. And the stored relation
    #: is not the whole answer: flanking is computed and never stored, so only
    #: `query.has_combat_advantage` folds in the grant, the geometry and the
    #: clauses that suppress both.
    grants_ca: bool = False
    #: "One creature flanked by it", "one enemy it is flanking". **Narrower
    #: than `grants_ca` and not a spelling of it**: a prone or dazed creature
    #: grants combat advantage without being flanked, so a row that prints
    #: flanking and filters on combat advantage accepts targets its card
    #: refuses.
    flanked: bool = False
    #: A printed target line narrowed by what the creature is **suffering**:
    #: "one dazed creature", "any creature that is immobilized, stunned or
    #: unconscious".
    #:
    #: **Any of them, not all of them.** The printed line is a list of
    #: alternatives, and this is a set rather than a single `Condition` because
    #: 33 of the 62 rows that wanted it name two or more -- nine name four. A
    #: one-condition field would have been wrong for over half of them, and
    #: wrong in the direction that refuses legal targets.
    conditions: frozenset[Condition] = frozenset()
    #: "One bloodied creature", and the two rows printing the opposite.
    #:
    #: Tri-state on purpose: the field has to tell "must be bloodied" from
    #: "must not be" from "the card does not say". A bool can hold two of
    #: those, and the rows printing *nonbloodied* would have been unwritable --
    #: or worse, written as the thing they are not.
    bloodied: bool | None = None
    #: "One creature it hit this turn." Four rows print it as a **target
    #: line**, which is why this is a field and not a `requires=`: a
    #: Requirement allows the row and then lets it be aimed at anybody,
    #: and these cards narrow the pool itself.
    #:
    #: Plain bool rather than `bloodied`'s tri-state, because no card in
    #: the corpus prints the negation -- nothing says "a creature you have
    #: *not* hit this turn". Widen it if one turns up; do not widen it in
    #: advance, which is the mistake `conditions` records from the other
    #: direction.
    #:
    #: Reads `query.my_hits_this_turn`, the shared log walk. Six rows'
    #: docstrings claimed the turn's hits were unrecorded and all six were
    #: wrong -- `lurkers_sa._landed_with` had been reading them as a
    #: `requires=` gate the whole time. #576.
    hit_by_me_this_turn: bool = False
    #: "You must have **missed** an enemy with a melee attack during this
    #: turn", and then "the same enemy". `i1132p1`, and so far only it.
    #:
    #: A separate field rather than a tri-state on the one above, because
    #: the two are not opposites: a creature can be both hit and missed in
    #: one turn, so "not hit" and "missed" are different pools and a row
    #: asking for the second would silently get the first.
    missed_by_me_this_turn: bool = False
    #: The negative of `conditions`: a creature carrying **any** of these is
    #: refused. "One creature that is not grabbed", "blinded creatures are
    #: immune".
    #:
    #: Its own field rather than `without` reused, because `without` inverts
    #: `relation` and the two are different sentences. "Not grabbed *by it*" is
    #: the relation inverted and a creature held by somebody else passes it;
    #: "not grabbed" is this, and that creature does not. Three rows print the
    #: negative of a condition and one of them was nearly written as the other.
    conditions_without: frozenset[Condition] = frozenset()
    #: "One creature able to take actions", and its negative.
    #:
    #: Not expressible as `conditions_without`, which is why it is its own
    #: field: being able to act is not the absence of a fixed list. `query.
    #: can_act` folds in consciousness, every condition whose rules say
    #: `cannot_act`, and the exemption that lets a trap or a conjuration act at
    #: all -- so naming a set here would be guessing at something the engine
    #: already answers.
    can_act: bool | None = None
    #: A printed target line narrowed by the creature's **type words**: "each
    #: undead creature in the burst", "one living humanoid", "a beast or magical
    #: beast ally". Any of them, like `conditions`.
    #:
    #: Read through `query.kinds_of`, which was lifted off `Cast` for this --
    #: while it lived there the only place to ask was the body, so the row was
    #: offered against creatures it would then decline.
    #:
    #: **Any-of, so it cannot say "living humanoid".** That is a conjunction and
    #: this set accepts either word, which would take an undead humanoid and a
    #: living beast -- both of which such a card refuses. Those rows stay marked.
    #:
    #: **A positive word reaches a player character now**, which it did not
    #: until #542. `kinds_of` was empty for one -- a character has no stat
    #: block and its race was not on the board at all -- so `kinds={
    #: "humanoid"}` aimed at a party yielded an empty pool and the row was
    #: never offered. Every character carries `natural` and `humanoid` by
    #: default, so the asymmetry this note used to warn about is gone and a
    #: positive word is as safe aimed at the party as at a monster.
    kinds: frozenset[str] = frozenset()
    #: The negative: "nonplant creatures in the burst", "not elemental". Five of
    #: the thirty rows print it, so it is not an afterthought.
    kinds_without: frozenset[str] = frozenset()
    #: **"One living creature", which is not a set operation at all.** Seven
    #: rows print it and every one of them spelled it `kinds_without={
    #: "undead"}` with the remainder carried as a marker, because #411 found
    #: the exact test and no any-of negative can say it: *not undead, and
    #: not construct unless it carries living*. Twenty-five stat blocks
    #: carry both `living` and `construct` and their cards call them living,
    #: while a construct with neither word is not -- so the loose negative
    #: admits a non-living construct and the tight one refuses the
    #: twenty-five. `query.living` is the one `if` that says it.
    living: bool = False
    #: "One creature taking ongoing damage", with no type named. One row.
    ongoing: bool = False
    #: "One creature taking ongoing **poison** damage". Seven of the eight rows
    #: name a type, so the untyped form above is the rare one -- and filtering
    #: without the type would accept a creature alight from the wrong source.
    ongoing_types: frozenset[DamageType] = frozenset()
    #: "Targets a creature **affected by** `mNNNNaN`" -- the ref of another
    #: row of this creature's whose effect the target must be carrying.
    #:
    #: Five monster rows print it and every one of them names a *sibling
    #: ability of the same stat block*: a swarm that strikes what its own
    #: cloud has caught, a sickle that finishes what its own snare holds.
    #: So this is not "any effect" -- it is a named row, which is what makes
    #: it a header field rather than a body check.
    #:
    #: Read off `Effect.by`, the ref of the row that laid an effect, which
    #: has been there since #580 and is the same field
    #: `ConditionApplied.power` and `durations.keywords_of` read. No new
    #: state: the question was always answerable and nothing asked it.
    #:
    #: **`Cast.suffering` is the body-side half and is not a duplicate of
    #: this.** That returns the *list* of creatures carrying an effect the
    #: caster laid, for a body that iterates; this is a *filter*, so the
    #: offered menu only contains legal targets. Five rows had the
    #: restriction in their bodies and played correctly while the interface
    #: and `policy/` offered them against anybody -- which is what "header
    #: is data, body is code" exists to prevent.
    #:
    #: The two read different fields and that is deliberate: `suffering`
    #: matches a substring of `Effect.label`, this matches `Effect.by`
    #: exactly. `by` is the robust one -- #580 added it precisely because
    #: six `cast.py` sites label by content (`"ongoing 5"`,
    #: `"deals:fire:weapon"`) rather than by ref, so a label match answers
    #: nothing for those. Narrowing `suffering` to `by` would change a verb
    #: with live callers and is not done here.
    affected_by: str = ""
    #: *"Once anyone has used this power on an ally, that ally cannot be
    #: targeted by the power again until after he or she finishes an extended
    #: rest."* The ref whose day-lock the candidate must **not** be carrying.
    #:
    #: Reads `Powers.per_day`, which is the only store in the engine whose
    #: clock is an extended rest: `story._wear` mirrors it in per party
    #: member, `story.harvest` mirrors it back out, and only
    #: `sheet.per_day.clear()` on an *extended* rest empties it. So the
    #: printed clause needs no new state and no new duration -- the lock is
    #: written on the **ally** rather than the caster, which is what makes
    #: "once **anyone** has used this power" true without asking who did.
    #:
    #: **A header field rather than a body check, for `affected_by`'s
    #: reason**: a body that refused a locked ally would have spent the
    #: power to do it. Both arms read this predicate, so the locked ally is
    #: off the offered menu *and* refused when handed in explicitly.
    #:
    #: One row in the corpus prints it (`p14141`), measured over `power`,
    #: `feat`, `item`, `item_block`, `monster_power`, `class_feature` and
    #: `racial_trait` on four phrasings. It is a field and not a one-off
    #: because the two callers must not disagree -- which is the whole of
    #: `_stands_right`'s docstring -- and because the alternative spellings
    #: cannot say it: `conditions_without` wants a `Condition` and
    #: `affected_by` reads an `Effect`, and no effect outlives an encounter.
    day_locked_by: str = ""
    #: "While it has a creature grabbed, it can use this only against the
    #: grabbed creature."
    #:
    #: **Conditional, and that is the entire content of the field.** Holding
    #: nobody, the line is whatever the rest of the target says and nothing
    #: is narrowed; holding somebody, the pool is exactly those creatures.
    #:
    #: `relation=Relation.GRABBED_BY` is the plausible spelling and is
    #: wrong, which all four of the rows that wanted this said in their
    #: docstrings before it existed. That filter is unconditional, so it
    #: empties the pool whenever nothing is held -- and three of the four
    #: are the attack that *takes* the grab, so the row would be refused in
    #: exactly the situation it is printed for.
    #:
    #: The two readings are told apart on a board with nothing grabbed:
    #: `relation=` offers zero candidates there and this offers the whole
    #: pool. A rule asserting only the grabbing state cannot see the
    #: difference, which is the trap recorded against `cover_granters`.
    #:
    #: **Four rows narrowed in their bodies and that is not the same
    #: thing.** Each discarded `c.target` and swung at whoever was held
    #: instead, so the row was offered against anybody on the board and
    #: then hit somebody else: `policy/` chose a target it did not get and
    #: the page listed a menu the card forbids. #654.
    only_grabbed: bool = False
    #: **The general disjunction: a target line printing two alternatives
    #: that are not the same field.** "One bloodied **or** prone creature",
    #: "one creature it is flanking **or** one prone creature", "one
    #: immobilized creature **or** one grabbed by it".
    #:
    #: Each entry is a whole `Target`, and a creature stands right if it
    #: satisfies **any one of them** -- plus whatever this `Target`'s own
    #: clauses say, which still compound. So the printed sentence "one
    #: Medium or smaller creature that is bloodied or prone" is
    #: `max_size=MEDIUM, any_of=(Target(bloodied=True),
    #: Target(conditions={PRONE}))` and reads in that order.
    #:
    #: **Whole `Target`s rather than a list of field names**, because three
    #: of the five rows that want this pair fields from different places --
    #: `bloodied` with `conditions`, `flanked` with `conditions`,
    #: `conditions` with `relation` -- and because an alternative is
    #: sometimes itself a conjunction. Nothing new has to be taught about
    #: how a clause is tested: `_stands_right` recurses.
    #:
    #: **`kind_or_ident` stays, and is not this.** It is the narrow
    #: "`kinds` or `ident`" reading that nine rows print as one sentence,
    #: and its own note records that it deliberately refused *this* name so
    #: that `any_of` would not go green for the rows wanting the general
    #: thing. Both exist; neither is a spelling of the other.
    #:
    #: **An alternative's `side` is read, and that is how two alternatives
    #: sit on different sides.** The outer `side` builds the pool and an
    #: alternative narrows it, so "one ally, helpless enemy, or object that
    #: weighs 400 pounds or less" is `side="any", objects=True` with three
    #: alternatives naming `ally`, `enemy` and `object`. `p11273`.
    #:
    #: This note used to say the opposite -- that `side` is not part of an
    #: alternative and that widening it "has not been built, because one
    #: row is not the evidence for putting a pool test inside a predicate
    #: that has never had one". **Two rows were the evidence it asked
    #: for**, and the second, `m4766a3`, prints alternatives on genuinely
    #: different sides: "an adjacent allied natural beast … **or any
    #: creature** with a type keyword". It stays marked for
    #: `Target.ability_at_most`, which is a different gap.
    #:
    #: The pool test is not *inside* the predicate in the sense the old
    #: note feared: `_pool_for` is the same function `candidates` builds
    #: the outer pool with, so there is one definition of what `"ally"`
    #: means rather than two. #1313.
    #:
    #: **Not a general "any of these filters".** Every *other* clause on a
    #: printed target line compounds -- a Medium and unheld object, a
    #: bloodied and adjacent enemy -- and OR-ing those would widen pools no
    #: card widens. This field is only for the cards that print the word.
    any_of: tuple[Target, ...] = ()
    #: *"One creature or two creatures adjacent to each other."* The two
    #: chosen targets must stand together, which is a constraint **between**
    #: them rather than on either -- so `candidates` cannot express it: that
    #: pass filters one creature at a time and `count` then takes the first
    #: N off the front.
    #:
    #: Honoured by `pick_targets` instead, which is the one place the
    #: slicing happens now. `p8239` carried a marker for this and was
    #: **stronger than print** without it: its Augment 1 was offered any
    #: two creatures, which is Augment 2's line for one power point instead
    #: of two.
    #:
    #: Only meaningful with `count == 2`, which is the only shape printed.
    #: A larger count would want "all mutually adjacent", a different and
    #: unprinted rule, so this refuses to guess at it -- see
    #: `pick_targets`. #1294.
    adjacent_to_each_other: bool = False
    #: "Two different targets within 5 squares of each other." Two of them. #2737.
    near_each_other: int = 0
    #: "One minion ally" is `True`, "one nonminion" `False`. #2737.
    minion: bool | None = None
    #: "Targets enemies in the burst **touching the ground**", "affects only
    #: creatures **in contact with the ground**", and the row printing the
    #: negative -- "a **nonflying** creature's space".
    #:
    #: **Tri-state, for `bloodied`'s reason**: the field has to tell "must be
    #: on the floor" from "must not be" from "the card does not say", and a
    #: bool holds two of those. `m5741a5` prints the negation, so with a bool
    #: it would be unwritable or written as its own opposite.
    #:
    #: Reads `query.on_the_ground`, which is **two** inputs -- height and how
    #: the creature is moving. A hovering creature at height 0 is not
    #: touching the ground and a climbing one is holding a wall, so neither
    #: `falling.height` nor `falling.airborne` alone is the printed test.
    #: Five rows asked it in their bodies and spelled it four different ways
    #: between them, one of them with the wrong notion of airborne. #660.
    on_the_ground: bool | None = None
    #: What it must be standing on, in `grid.SURFACE_WORDS`: *"that is standing
    #: on soil or sand"*. A field so the menu offers nobody else. #2066.
    surface: tuple[str, ...] = ()
    #: "One creature in the burst the m3675 has **concealment or cover
    #: against**." One row, and it is a field rather than a body check for
    #: the usual reason: the page and `policy/` read the header.
    #:
    #: **Reads `query.sheltered_from`, one reader over both halves of the
    #: printed "or".** Not `any_of` over two fields, because concealment is
    #: a property of the caster alone and does not vary by candidate -- a
    #: field that answers the same for every creature in the pool is a
    #: Requirement in a target line's clothing, and OR-ing it with a real
    #: per-target test inside `any_of` would read as though both narrowed.
    sheltered_from: bool = False
    #: "One creature **grabbing it**", "one creature **hit by its claw this
    #: turn**": a limit one card prints and no field above says. Asked
    #: `(world, actor, target)` for each creature, and `label=` has to say it
    #: in words, since a function prints nothing. **Not for a limit a field
    #: can say**: the page and `policy/` can read a field. #2225.
    fits: Callable[[World, int, int], bool] | None = None

    def __str__(self) -> str:
        if self.label:
            return self.label
        if self.side == "self":
            return "You"
        # **`"team"` prints the caster, because that is the whole of what
        # makes it a different pool from `"ally"`.** It was missing from this
        # dict entirely, so printing a `team` target raised
        # `KeyError: 'team'` -- the same latent crash `candidates`' pool dict
        # had, in the second of the three places `"team"` has to be known.
        # `_SIDES` below listed it the whole time, which is exactly the drift
        # `_SIDES`' own comment says it exists to prevent and did not.
        if self.side == "team":
            if self.everyone:
                return "You and each ally in the area"
            return ("You or one ally" if self.count == 1
                    else f"You or up to {self.count} allies")
        who = {
            "enemy": "creature", "ally": "ally", "any": "creature",
            "other": "creature", "object": "object",
        }[self.side]
        # **`objects=` has to reach the label, because the label is what a
        # player is shown.** The pool is widened in `candidates` and a line
        # still reading "One creature" would offer a crate the print does
        # not mention -- the same drift `"team"` had in this dict, where the
        # pool knew a side the printed line did not. "Unattended" is left
        # out deliberately: `loose=` narrows only the scenery half, so
        # spelling it here would describe the creature half wrongly.
        if self.objects:
            who = f"{who} or object"
        if self.everyone:
            # A row that takes everybody chose between foes and all; one that takes
            # one says "creature" for the foes it is offered. #2410.
            who = who.replace("creature", "enemy") if self.side == "enemy" else who
            return f"Each {who} in the area"
        return f"One {who}" if self.count == 1 else f"Up to {self.count} {who}s"


#: Every `side` `candidates()` can build a pool for, plus `"self"`, which
#: it answers before reaching the pool. Declared here so the import-time
#: guard and the pool cannot drift apart -- the guard exists because they
#: could, and `KeyError: 'creature'` is what that looked like.
_SIDES = frozenset({
    "self", "enemy", "ally", "any", "other", "team", "object",
})

ONE_CREATURE = Target("enemy", 1)
#: *"the nearest enemy to you that you can see"*, which is one printed
#: target line and not a property of the creature. `cf:ranger-f1`'s quarry
#: is the row; `query.nearest_enemy` decides, so the shaman's clause that
#: widens what counts is felt here without this knowing about it. #1251.
NEAREST_ENEMY = Target("enemy", 1, nearest=True)
#: The same line on a card that adds *"you can't place"* it on somebody who has one
#: already, yours or anybody's.
NEAREST_UNCURSED = Target("enemy", 1, nearest=True, uncursed=True)
#: A power aimed at anybody at all. `ONE_CREATURE` is the *enemy* pool, so a
#: beneficial row pointed at it is unusable on the only creatures it is ever
#: meant for.
ANY_CREATURE = Target("any", 1)
#: "One ally", and the caster is **not** one of its own allies -- the printed
#: word, and what `Cast._side` has always answered on the body path.
#:
#: This comment used to say the opposite ("`ONE_ALLY`'s pool includes the
#: caster, which reads as 'you or one ally'"), and it was accurately
#: describing `candidates`, which disagreed with `_side` about the same
#: word. #364 flipped the pool; a row that means you as well now says
#: `YOU_OR_ONE_ALLY`.
ONE_ALLY = Target("ally", 1)
SELF = Target("self", 1)
EACH_ENEMY = Target("enemy", 99, everyone=True)
EACH_CREATURE = Target("any", 99, everyone=True)
#: Everyone in the area **except** the caster. A close burst declared with
#: `EACH_CREATURE` catches the creature standing at its centre, which is the
#: printed reading for some rows and plainly not for others.
EACH_OTHER = Target("other", 99, everyone=True)
EACH_ALLY = Target("ally", 99, everyone=True)
#: **"You or one ally", and "you and each ally".** The `team` pool is allies
#: *plus* the caster, and these two are the only honest way to declare a card
#: that prints the word "you" beside the word "ally".
#:
#: Named after the printed phrases rather than as `ONE_TEAM`/`EACH_TEAM`,
#: because the pool name answers "which creatures" and the printed line is
#: what an author is matching against. `YOU_AND_ALLIES` already existed as a
#: local constant in one content file, spelled with the `ally` pool, which is
#: the mistake these exist to stop.
#:
#: **Until #364 these could not be written.** `candidates`' pool dict had no
#: `"team"` key at all, so declaring it raised `KeyError` -- which is why 0
#: rows used it and why 170 rows printing "you and each ally" were declared
#: `ally` instead. They were correct only because `candidates` added the
#: caster to the `ally` pool, which is the disagreement #364 is about.
YOU_OR_ONE_ALLY = Target("team", 1)
YOU_AND_EACH_ALLY = Target("team", 99, everyone=True)
NO_TARGET = Target("self", 0, label="None")


def UpTo(n: int, side: str = "enemy", *,
         adjacent_to_each_other: bool = False, near_each_other: int = 0) -> Target:
    return Target(side, n, adjacent_to_each_other=adjacent_to_each_other,
                  near_each_other=near_each_other)


def pick_targets(world: World, pool: list[int], want: Target) -> list[int]:
    """Take the targets a row actually gets from the pool it may choose from.

    **One door, because the pairwise rule has to be honoured everywhere or
    nowhere.** Four places sliced `pool[: want.count]` -- two here and two
    in `actions.py` -- and a constraint applied at three of them is a rule
    nothing consults at the fourth. That is `keywords_of`'s lesson stated
    about targeting instead of keywords, and it is why this exists rather
    than a filter repeated four times.

    `everyone` takes the lot, which is a printed "each creature in the
    burst" and is checked by the callers before they get here.

    **`adjacent_to_each_other` is the one constraint between the chosen**:
    *"one creature or two creatures adjacent to each other"*. `candidates`
    filters one creature at a time, so it cannot say it. Here the pool is
    searched for a pair that stands together, in pool order so the choice
    stays deterministic, and a single target is always legal -- the card
    offers "one creature **or** two", so one is the fallback rather than a
    failure.

    Refuses to guess above two: a printed line asking for three mutually
    adjacent creatures does not exist in this tree, and "all pairwise
    adjacent" and "a connected chain" are different rules. A count above 2
    with the flag set takes the plain slice and leaves the rule unapplied
    rather than inventing one -- which is visible, where a silent reading
    would not be.
    """
    if want.everyone:
        return pool
    if not ((want.adjacent_to_each_other or want.near_each_other) and want.count == 2):
        return pool[: want.count]
    from .query import adjacent as _adjacent

    for n, first in enumerate(pool):
        for second in pool[n + 1:]:
            if (_adjacent(world, first, second) if want.adjacent_to_each_other
                    else _apart(world, first, second) <= want.near_each_other):
                return [first, second]
    # No pair stands together, so the printed "one creature" half applies.
    return pool[:1]


# --------------------------------------------------------------------------
# The row
# --------------------------------------------------------------------------


class Pick(Enum):
    """An attack line that names no ability, only how to choose one.

    A class row names its ability, because a class has one. **A theme does
    not know which class took it**, so its printed line says "Primary
    ability vs. AC" or "Highest ability modifier vs. Will" -- a rule for
    picking rather than a pick. That cannot be written as an `Ability` in a
    header, because the header is data evaluated at import and the answer
    depends on who is holding the row.

    So the header says the rule and `Attack.ability_for` answers it per
    caster. Kept out of `Ability` itself deliberately: that enum is the six
    scores, and a seventh member would appear in every loop over it and
    every score table in the game.

    `PRIMARY` reads the character's build. `HIGHEST` reads the sheet, and
    is also what `PRIMARY` falls back to for a creature with no build --
    which is the honest answer rather than a raise, since a monster or a
    companion holding such a row has no class to have a primary of.
    """

    PRIMARY = "primary"
    HIGHEST = "highest"
    #: What is in hand decides. The ranged basic attack is Dexterity with a
    #: bow or a light thrown weapon and **Strength with a heavy thrown
    #: one** -- one row, two abilities, chosen by the weapon rather than by
    #: the class or the sheet.
    BY_WEAPON = "by_weapon"


@dataclass(frozen=True)
class Check:
    """A printed `Check:` line that **gates the rest of the power**. `#1106`.

    The shape, from the 24 `kind = 'terrain power'` rows:

        Check: Athletics check (hard DC) to shove the rock.
        Success: <it happens, and usually makes an attack>

    **Why this cannot be a body line, which is the whole of `#1106`.**
    `dsl.use` runs a body **once per target**, so a check rolled there is
    rolled once per creature caught -- and a failure on the first target
    cannot stop the second. `c.first` guards a once-per-use line but gives
    no way to abandon the rest of the power. Measured on the corpus:

        24 terrain powers
        14 print a `Check:`
        20 print an `Attack:`
        11 print BOTH            <- the rows this unblocks

    **11, and `content/terrain_powers.py` said 21.** That note read "21 of
    24 print one", which is wrong: the specs are a single run of text
    rather than lines, and a line-anchored count gets a different answer
    from a run-anchored one. Corrected there too.

    A `band` rather than a DC, because the cards print bands -- `hard` 5,
    `moderate` 6, `easy` 3 of the 14 -- and `combat_engine/dc.py` is the
    90-number table they index. `dc` overrides it for a page that states a
    number outright, which is the same precedence `story.Lore` and
    `story.Affordance` already use and for the same reason: a band is
    lossy.

    The skills are `athletics` 12, `nature` 1, `thievery` 1.
    """

    #: Which skill. One of `engine.skills.SKILLS`, checked at declaration.
    #:
    #: Defaulted, because a `Check` may name an **ability** or a **list**
    #: instead -- see `ability` and `skills` below. Exactly one of the
    #: three has to be given and the declaration gate says so.
    skill: str = ""
    #: Which DC band, indexed into `dc.py` against the roller's level.
    band: str = "moderate"
    #: A stated DC, which wins over the band. 0 means "use the band".
    dc: int = 0
    #: **An ability check instead of a skill check**, by the printed word --
    #: `x2_118` is *"Strength check (DC 20) to overturn the x2_118"*.
    #:
    #: The cards keep the two apart deliberately and
    #: `skills.ability_check`'s own note records why folding them together
    #: is wrong: one card prints *"ability check or skill check"* as two
    #: things, so an invented skill name would make every rider watching
    #: for a **skill** fire on an ability roll. The roller already exists
    #: and announces `SkillCheck` under its own key; only the header could
    #: not say so.
    #:
    #: Exclusive with `skill`: a `Check` is one roll, and declaring both
    #: would leave the gate choosing.
    ability: str = ""
    #: **A choice of skills**, for a card that prints several --
    #: `x2_120` is *"Arcana, Nature, or Religion check (hard DC)"*.
    #:
    #: Resolved as **one roll against the best of them**, which is a
    #: reading and is written down as one. One roll because this tree has
    #: already paid for the alternative: `affliction.tick`'s first draft
    #: called `check` twice for one printed check and could clear one DC
    #: and fail the other on two different dice. Best because the choice
    #: is the character's and a player picks their best; `skills.modifier`
    #: is what ranks them.
    #:
    #: **And "best" is this file's own established reading, not a new
    #: one.** `Attack.ability` has taken a tuple since it existed, for the
    #: cards printing *"Strength or Dexterity vs. AC"*, and resolves it
    #: `max(self.ability, key=stats.mod)`. Same question, same answer, two
    #: fields apart.
    #:
    #: **Not "take the first", which is the thing deliberately refused
    #: elsewhere.** `affliction.printed()` drops a two-skill disease
    #: rather than guess, on the ground that *"a choice is a decision
    #: about which skill the character uses, not arithmetic"*. Taking the
    #: best is a different rule from taking the first: it is the one
    #: answer no character would argue with, and it is deterministic.
    #:
    #: `skill` stays the single-skill spelling and 13 of the 14 rows use
    #: it; this is for the one that prints a list.
    skills: tuple[str, ...] = ()


@dataclass(frozen=True)
class Attack:
    """A printed `Attack:` line.

    This sits in the header rather than in the body, and that is a deliberate
    choice with two payoffs. The body gets shorter -- `c.strike()` instead of
    repeating the numbers -- and a policy can work out the chance of hitting
    **without running the power**, which it otherwise could not, because a
    body is code and code cannot be read.

    A power whose attack bonus depends on the situation ignores this and
    calls `c.attack(...)` with whatever it worked out.

    A monster writes its line the other way round. A stat block prints a
    finished total -- `+6 vs. AC` -- with the creature's level already inside
    it, so `Attack(vs=AC, printed=6)` says exactly what the page says and the
    engine takes the level back out according to `world.scaling`. That keeps
    the two sides of a fight moving together when the treadmill is turned
    down, and it is less for an author to work out, not more.
    """

    #: A character's line names an ability. A monster's does not. A theme's
    #: names a `Pick` -- the rule for choosing one, resolved per caster.
    #:
    #: **A tuple is a printed choice between named abilities** -- "Charisma
    #: or Constitution vs. Reflex", "Strength, Constitution, or Dexterity".
    #: Resolved to whichever of them this creature is best at, which is the
    #: pick a player makes and the only one that can be made without asking
    #: mid-roll. Writing one of them and dropping the rest was worth up to
    #: four points of attack on the wrong character.
    ability: Ability | Pick | tuple[Ability, ...] | None = None
    vs: Defense = Defense.AC
    plus: int = 0
    #: A monster's finished attack bonus, level included, as printed.
    printed: int | None = None
    #: The printed total already has a charge's +1 in it, so charging with this line
    #: adds no more. A stat block shows it by printing one over its basic attack. #2389.
    charge_in: bool = False
    #: **The level of whoever uses it, plus this.** `#1105`. The printed
    #: line is `Attack: Level + 3 vs. Reflex`, which is neither of the two
    #: above:
    #:
    #: * `printed=` is a finished total with a level already inside it, so
    #:   `world.scaling.trim` takes that level back out. Here the level is
    #:   **unknown at declaration** -- it is the user's, not the feature's
    #:   -- so there is nothing to trim and trimming would be wrong twice.
    #: * `ability=` rolls a character's line, which adds proficiency and an
    #:   ability modifier the card does not mention. A patch of ground has
    #:   no Strength score.
    #:
    #: **Measured at 14 rows, which is more than the issue that asked for
    #: it knew.** `#1105` says 12 terrain powers and flags its own
    #: unchecked question -- whether anything else prints a level-relative
    #: attack. Two **traps** do, so this is not a terrain-only field:
    #:
    #:     terrain  12 rows   Attack: Level + 3
    #:     trap      2 rows   Attack: Level + 3
    #:
    #: All 14 print `+ 3`. `terrain.attack_level` holds the N; `trap` has
    #: no such column, so the ETL captures it for one of the two tables --
    #: a smaller gap, filed rather than fixed here.
    #:
    #: A header field and not a body computation, because `Attack` is read
    #: by the UI and the AI policy **without running anything**. That is
    #: the header-is-data rule, and it is why `c.strike(bonus=...)` is the
    #: wrong shape however convenient.
    level_plus: int | None = None
    #: Who rolls it, when it is not the creature using the row. `"companion"`
    #: is a ranger's beast: the printed line is "Beast's attack bonus vs.
    #: AC", which is the beast's numbers and not its owner's. `from_=` on
    #: `c.strike` moves only the square the swing is measured from, so a row
    #: written with it looked finished and rolled the ranger.
    by: str = ""
    #: "Ignoring the penalty imposed by partial cover and partial concealment", and the
    #: most that superior cover or total concealment may still cost. 0 is a row that
    #: prints no such thing. In the header so that the roll and the chance shown
    #: beforehand read the same line. #2336.
    past: int = 0

    def bonus_for(self, world: World, actor: int, ref: str = "", branch: int = 0) -> int:
        """The bonus to roll with, under whatever scaling is in force.

        `branch` reaches `_attack_bonus`, which needs it to know whether the
        weapon it should take proficiency from is the one in hand or the one
        being fired.
        """
        actor = roller(world, actor, self.by)
        if self.printed is not None:
            stats = world.get(actor, Stats)
            return world.scaling.trim(self.printed, stats.level if stats else 1)
        # **The user's level plus N, and deliberately NOT trimmed.** #1105.
        # `trim` exists to take a level back out of a finished total; this
        # number is already level-relative, so trimming it would remove a
        # level that was never added. Checked before `ability`, because a
        # row stating this states no ability.
        if self.level_plus is not None:
            stats = world.get(actor, Stats)
            return (stats.level if stats else 1) + self.level_plus
        if self.ability is None:
            raise ValueError(
                "an Attack needs an ability, a printed bonus or level_plus")
        # `ref` matters: proficiency applies to a weapon power and not to an
        # implement one, and `_attack_bonus` reads the keywords off it.
        probe = Cast(world=world, me=actor, ref=ref, branch=branch)
        return probe._attack_bonus(self.ability_for(world, actor, ref)) + self.plus

    def ability_for(self, world: World, actor: int, ref: str = "") -> Ability:
        """Which ability this line rolls, for this caster.

        A named one answers itself. A `Pick` is the theme case -- see its
        docstring -- and is resolved here rather than at declaration,
        because the header is data and the holder is not known then.

        `ref` is which row this line belongs to, and is only needed for the
        `c.rolls_with` override: without it a swap laid on a named row is
        silently not applied, so every caller that knows its ref passes it.
        """

        who = roller(world, actor, self.by)
        # **Before the header is read at all.** "You may use Dexterity
        # instead of Strength with this power" is a feat reaching into a row
        # it does not own, so it cannot be a header edit -- the header is
        # one object shared by everyone who ever holds the row.
        if ref:
            known = world.get(who, Powers)
            for ability, when in (known.rolls.get(ref, ()) if known else ()):
                if when is None or when(world, who):
                    return ability
        if isinstance(self.ability, Ability):
            return self.ability
        if self.ability is None:
            raise ValueError("an Attack needs either an ability or a printed bonus")
        if isinstance(self.ability, tuple):
            stats = world.get(who, Stats)
            if stats is None:
                return self.ability[0]
            return max(self.ability, key=stats.mod)
        if self.ability is Pick.BY_WEAPON:

            gear = world.get(who, Gear)
            heavy = bool(gear) and any(
                "heavy thrown" in prop
                for w in gear.swingable
                for prop in w.properties
            )
            return Ability.STR if heavy else Ability.DEX
        if self.ability is Pick.PRIMARY:
            held = world.get(who, Build)
            for choice in held.choices if held else ():
                if choice.startswith("primary:"):
                    with contextlib.suppress(ValueError):
                        return Ability(choice.split(":", 1)[1])
            # No build, so no primary. Falls through to the sheet.
        stats = world.get(who, Stats)
        if stats is None:
            return Ability.STR
        return max(Ability, key=stats.mod)

    def __str__(self) -> str:
        if self.printed is not None:
            return f"{self.printed:+d} vs. {self.vs.value.upper()}"
        # **As the card prints it: `Level + 3 vs. REF`.** `#1105`. Without
        # this the fall-through reads the ability, finds none and renders
        # `? vs. REF` -- and this string is what the page and the audit
        # show, so a reader would see a question mark where the card has a
        # rule. Same argument as the `Pick` branch below.
        if self.level_plus is not None:
            return f"Level {self.level_plus:+d} vs. {self.vs.value.upper()}"
        tail = f" {self.plus:+d}" if self.plus else ""
        if isinstance(self.ability, Pick):
            # As the card prints it, so the page and the audit both read the
            # rule rather than a resolved guess that is only true for one
            # character.
            name = {
                Pick.PRIMARY: "Primary ability",
                Pick.HIGHEST: "Highest ability modifier",
                Pick.BY_WEAPON: "Strength or Dexterity",
            }[self.ability]
        elif isinstance(self.ability, tuple):
            names = [a.value.title() for a in self.ability]
            if len(names) == 1:
                name = names[0]
            else:
                # "Strength, Constitution, or Dexterity" is how the card
                # prints three; two get no comma.
                join = ", " if len(names) > 2 else " "
                name = f"{', '.join(names[:-1])}{join}or {names[-1]}"
        else:
            name = self.ability.value.title() if self.ability else "?"
        return f"{name}{tail} vs. {self.vs.value.upper()}"


@dataclass(frozen=True)
class Damage:
    """A printed damage expression, in the header so it can be rescaled.

    The same move as `Attack`, for a sharper reason. Monster Manual 1 and 3
    are two different sets of maths, and converting between them is almost
    entirely a damage conversion -- see `engine/monster_math.py`. Damage
    written as a literal inside a body cannot be converted at all, so a row
    that wants to be convertible says its damage here and lets `c.hit()`
    apply it.

    A power doing something more involved still calls `c.damage(...)` in its
    body and simply is not rescalable. That is an honest limit and it will be
    the minority.

    Two payoffs beyond the conversion, both free: a policy can forecast
    damage instead of learning it from logs, and the card can print it.
    """

    dice: str = ""
    #: Added on top: a monster's flat bonus, a character's ability
    #: modifier named as a string -- "str", "dex" -- or a **rule for
    #: choosing one**, resolved at use.
    #:
    #: **The `Pick` is the damage side of what `Attack.ability` has always
    #: taken**, and for the identical reason: a header is data evaluated
    #: at import, so a line reading *"1d8 + your highest ability
    #: modifier"* cannot name the ability -- the answer depends on who
    #: holds the row. `i1066p1`'s inline summon prints exactly that.
    #:
    #: Written as a string it was not a word `Ability` knows, so
    #: `Cast._bonus_of` hit its `ValueError` and returned **0 silently**:
    #: the line was the dice and nothing. That reader resolves a `Pick`
    #: through `Attack.ability_for` now, the canonical one, rather than
    #: repeating its rules. #1580.
    bonus: str | int | Pick = 0
    #: The blow's type, or **a list of them** for the 88 rows printing one
    #: roll that is several -- "2d6 + 5 cold and necrotic damage". Written as
    #: one field rather than a scalar plus a second list, on Camille's call
    #: that two keywords is messy: an author says `dtype=[COLD, NECROTIC]`
    #: and `__post_init__` splits it.
    dtype: DamageType | Sequence[DamageType] = DamageType.UNTYPED
    #: The whole type, derived -- never written by an author. Empty is the
    #: ordinary case and means "just `dtype`".
    #:
    #: **The scalar cannot simply go away.** 172 sites read `.dtype` and
    #: expect one type, across 13 in the engine, 155 in content and 3 in the
    #: policy, and `resolve.deal_damage`'s own docstring states the
    #: invariant: `dtype` stays the blow's primary type, which is what the
    #: events carry and what every existing reader asks about. Making the
    #: field genuinely polymorphic would turn all 172 into "might be one,
    #: might be many"; normalising here gets the tidy call site for nothing.
    dtypes: tuple[DamageType, ...] = ()
    #: `normal`, `limited` (encounter or recharge) or `minion`. MM3 scales
    #: the three differently.
    kind: str = NORMAL
    #: Half on a miss, which most weapon dailies say.
    half_on_miss: bool = False

    def __post_init__(self) -> None:
        """Split a list of types into the primary plus the whole set.

        Duplicates are dropped and order is kept, so `[COLD, COLD]` is one
        type and `[FIRE, NECROTIC]` keeps fire as the primary -- the card
        prints the types in an order and the first of them is the one every
        scalar reader will see. An empty list means untyped rather than
        raising: a row that computes its own list should not explode on a
        board where the list comes out empty.
        """
        if isinstance(self.dtype, DamageType):
            return
        types = tuple(dict.fromkeys(self.dtype)) or (DamageType.UNTYPED,)
        object.__setattr__(self, "dtypes", types)
        object.__setattr__(self, "dtype", types[0])

    def __str__(self) -> str:
        tail = "" if not self.bonus else f" + {self.bonus}"
        # **A comma join with a final "and", because that is what the card
        # prints** -- "acid, cold, fire, lightning, and poison damage", not
        # four "and"s. `cards.py` compares this string against the printed
        # line, and two of the 88 rows name five types.
        # **`dtype` is itself `DamageType | Sequence[DamageType]`**, so a
        # one-tuple of it can hold a sequence and `k.value` is only
        # meaningful once it is known which. Flattened rather than
        # asserted, because both shapes are declared and both occur.
        #
        # `isinstance(one, DamageType)` and NOT `isinstance(one,
        # Sequence)`: `DamageType` is a `StrEnum`, so every member is a
        # `str` and therefore a `Sequence` -- the obvious test is true for
        # the single case too and would flatten a type into its letters.
        one = self.dtype
        listed: tuple[DamageType, ...] = (
            tuple(self.dtypes) if self.dtypes
            else (one,) if isinstance(one, DamageType)
            else tuple(one)
        )
        kinds = [k.value for k in listed if k is not DamageType.UNTYPED]
        if not kinds:
            kind = ""
        elif len(kinds) == 1:
            kind = f" {kinds[0]}"
        elif len(kinds) == 2:
            kind = f" {kinds[0]} and {kinds[1]}"
        else:
            kind = " " + ", ".join(kinds[:-1]) + f", and {kinds[-1]}"
        return f"{self.dice}{tail}{kind} damage"


@dataclass(frozen=True)
class SkillPowers:
    """What a feat does to the **skill powers** a character may choose.

    Two cards, and neither is skill training:

    * `f2618`: *"you gain a skill power of your level or lower from a
      skill in which you are trained"* -- one extra utility slot, drawn
      from the pool the character's training already opens. `extra=1`.
    * `f3548`: *"you can choose skill powers associated with Arcana,
      Dungeoneering, History, Nature, and Religion **as if** you were
      trained in those skills"* -- the eligible set widens and the
      character is **not** trained. `as_trained=(...)`.

    **A header field rather than a body**, which is `Swap`'s shape and
    for its reason: the whole effect is settled when the character is
    built, so a body would have nothing to do on a board and
    `chargen.loadout` is the one reader. `f2441` and its three siblings
    are the precedent -- a `swap=` row whose body is a docstring.

    **`as_trained` is deliberately not `Skills.trained`.** The card says
    *as if*, and adding to the training set would hand out the +5 a
    trained skill carries, which this card never grants. `#575` recorded
    that distinction and nothing could act on it.
    """

    #: How many extra skill powers this feat buys, beyond the slots the
    #: class table gives.
    extra: int = 0
    #: Skills whose powers become choosable **without** training.
    as_trained: tuple[str, ...] = ()


@dataclass(frozen=True)
class PowerChoice:
    """What a feat does to the **attack powers** a character may choose.

    Two cards, each opening one extra attack power from a class that is
    not necessarily the character's own:

    * `f3616`: *"choose one `c466` attack power of your level or lower.
      You gain that power."* -- one assassin power, bought with one fewer
      vial of assassin poison at an extended rest.
    * `f3646`: *"you can take a `c126` attack power at any level where you
      would normally gain an additional use of the `p15858` power. If you
      do so, you do not gain the additional use."* -- one druid power,
      bought with a use of the feature.

    `SkillPowers` beside this is the same shape for the **utility** pool
    and is where the argument for a header field rather than a body is
    written out: the whole effect is settled when the character is built,
    so a body would have nothing to do on a board, and `chargen.loadout`
    is the one reader.

    **`cls` may be the class word or its compendium ref**, because the
    cards print the ref and `chargen.class_word` already answers both --
    the same latitude `chargen.build_of` takes. Resolved once in
    `loadout`.

    **The printed COST is not here**, deliberately. Both cards pay for
    the power with a resource at an extended rest -- a poison vial, a use
    of a feature -- and neither resource is counted anywhere in this
    tree, so a field for it would be a number nothing could spend. Each
    row keeps a marker naming its own cost. #1453.
    """

    #: The class whose attack list this feat opens, by word or by ref.
    cls: str = ""
    #: How many of its attack powers the feat buys. One on both cards.
    extra: int = 1
    #: The level it is bought at, for a card that names a moment.
    at: int = 1


@dataclass(frozen=True)
class Swap:
    """The power a feat takes back in exchange for the card it hands over.

    Printed as "you can swap one of your 3rd-level **or higher** encounter
    attack powers for this one", so `level` is a floor and not a match.
    `utility` is the other half of the sentence and `Usage` alone cannot
    say it: a 3rd-level encounter *attack* power and a 2nd-level *utility*
    are both `ENCOUNTER`, and the printed line always distinguishes them.
    """

    level: int
    #: `None` for a utility, which is the one the printed line does not
    #: narrow: "one 6th-level or higher utility power" takes an at-will,
    #: an encounter or a daily, and only the attack lines name a usage.
    usage: Usage | None = None
    utility: bool = False
    #: Where the **incoming** power comes from, when the feat does not hand
    #: one over itself. `""` is every row that shipped before this: the
    #: card arrives with the feat and `power_swap` only has to decide what
    #: goes back.
    #:
    #: `"class"` is *"choose one martial daily attack power of your level
    #: or lower **from your class**"* -- four rows, `#1114`, where the feat
    #: prints no card of its own and the exchange is with the class list.
    #: `chargen.power_swap` draws it at the same level and usage as the
    #: power going out, which is the printed *"of the same level"*.
    #:
    #: A string rather than a flag because more than one pool is printed.
    #: Two values work:
    #:
    #: * `"class"` -- this character's own class list;
    #: * `"multiclass"` -- the class it multiclassed into, which
    #:   `Character.multiclass` records since `#1161`. The note here used
    #:   to say that pool was "**not** buildable yet ... nothing in
    #:   `chargen` records it at all", and that was the only thing
    #:   stopping it.
    #:
    #: **The skill-power list is buildable now, and this said it was
    #: not.** It read *"still not buildable: the skill-power list, which
    #: needs a prerequisite check per row"* -- and the check is
    #: `chargen.meets`, which answers a `{"skill": ...}` atom against the
    #: character's trained set and has for as long as `f2580` has been
    #: marked. The list is `power.prereq`: 76 powers are gated on a skill
    #: and all 76 are declared, and a level-4 rogue trained in two of them
    #: meets 8 after the level floor is applied.
    #:
    #: So what is missing for `f2580` is **not** the pool. It is that the
    #: card trades across kinds -- an attack power out, a utility in,
    #: where `power_swap` filters both halves through one
    #: `trade.utility` -- and that *"your bonus at-will attack power"*
    #: names one specific card whose provenance `Powers.known` does not
    #: keep. `#1558` holds the measurement.
    pool: str = ""
    #: The usage the **incoming** power is drawn at, when the card trades
    #: across kinds. `None` means "the same as `usage`", which is every
    #: card but two and is what the exchange has always done.
    #:
    #: **Two cards trade asymmetrically** and neither is sayable without
    #: this: one swaps an *encounter* attack power for an augmentable
    #: *at-will* from the multiclass, the other an at-will for an
    #: encounter. The filter matched `trade.usage` on both halves, so
    #: declaring either would have drawn the wrong kind of power in --
    #: quietly, since both halves are individually legal.
    incoming_usage: Usage | None = None
    #: Is the **incoming** power a utility, when the card trades across
    #: kinds? `None` means "the same as `utility`", which is every card
    #: but one and is what the exchange has always done.
    #:
    #: **`f2580` is the card and nothing could say it.** *"You can swap
    #: your bonus at-will attack power for a skill power"*: an **attack**
    #: power goes out and a **utility** comes in -- all 134 skill powers
    #: have `attack is None`, measured -- and `power_swap` filtered both
    #: halves through one `trade.utility`, so no single value is right.
    #: Exactly the shape `incoming_usage` above has, for exactly the
    #: reason that field records: both halves are individually legal, so
    #: declaring the row either way would have drawn the wrong KIND of
    #: power in and said nothing about it. `#1614`.
    incoming_utility: bool | None = None

    #: **Power points the trade costs or pays, as a SIGN.** `+1` gains
    #: them, `-1` spends them, `0` is every other row.
    #:
    #: Two cards print it and print the same table: *"you gain a number
    #: of power points based on the level of the at-will attack power:
    #: level 1-10, 2 power points; level 11-20, 4 power points; and
    #: level 21-30, 6 power points"* -- `f2698`, which gains, and
    #: `f2732`, which loses by the same bands.
    #:
    #: A sign rather than an amount, because the amount is a **band of
    #: the at-will's level** and the at-will is a different side of the
    #: trade on each card: `f2698` brings one in and `f2732` sends one
    #: out. `chargen.power_swap` knows which side is `AT_WILL` from
    #: `usage` and `incoming_usage`, so it is the one place that can
    #: price it -- and a second copy of the band table is what a literal
    #: amount here would become.
    points: int = 0
    #: Must the **outgoing** card be augmentable? And the **incoming**
    #: one? Two flags, because the three cards that ask differ on which
    #: half -- read off the printed sentences rather than assumed:
    #:
    #: * `f2697` "swap one of your **augmentable at-will** attack powers
    #:   for an **augmentable at-will** attack power" -- both;
    #: * `f2698` "swap one of your **encounter** attack powers for an
    #:   **augmentable at-will**" -- the incoming only;
    #: * `f2732` "swap one of your **augmentable at-will** attack powers
    #:   for an **encounter** attack power" -- the outgoing only.
    #:
    #: A single flag read as "both" and would have been wrong on two of
    #: the three, in opposite directions and silently: a swap whose halves
    #: are each individually legal reports nothing.
    #:
    #: Neither is a header question. Measured: **78** at-will attack rows
    #: are augmentable and only 22 declare `augments=`, the other 56
    #: calling `augment` in the body. `dsl.augmentable` is the reader.
    augmentable: bool = False
    incoming_augmentable: bool = False
    #: Is the **incoming** power drawn at the character's level or lower,
    #: rather than at the level of the one going back?
    #:
    #: `#1114`'s four feats print *"of the same level"*, which is what
    #: `chargen.power_swap` does by default. Ten **class features** print
    #: something different -- *"you can gain a new attack power of your
    #: level or lower. If you do so, this new power must replace one of
    #: the daily attack powers you already have from your class"* -- and
    #: that is a ceiling, not a match.
    #:
    #: The distinction is load-bearing rather than cosmetic. A paragon
    #: blackguard's lowest daily is 1st level, so the default would trade
    #: it for another **1st-level** daily; the printed clause lets it take
    #: the best its level allows. With the import at `MAX_POWER_LEVEL`
    #: that is a heroic row either way, but the *clause* is honoured
    #: exactly and the pool grows on its own when the ceiling moves.
    #: `#1276`.
    ceiling: bool = False



def _requirement_waived(world: World, actor: int, ref: str) -> bool:
    """Does this creature hold a waiver for this row's Requirement? #1424.

    `None` in the list is an unconditional waiver -- a card printing no
    condition. Anything else is a `(world, eid)` predicate, the same shape
    as `requires=` itself, so the waiver reads like the gate it answers.

    **Any one of them is enough**, because two feats both saying a
    requirement is met is not a requirement met twice.
    """
    from .components import Powers

    known = world.get(actor, Powers)
    if known is None:
        return False
    return any(when is None or when(world, actor)
               for when in known.waived_requires.get(ref, ()))

#: The closed set of words `Power.centred_on` takes -- where a declared
#: area is centred when it is not where the aim lands most.
#:
#: **One word, because one printed card asks for it.** `i1531p1`:
#: *"area burst 1 centered on the ally hit by the triggering attack"*.
#: The set exists so a misspelling raises at import rather than leaving
#: the row aiming exactly as it did, which is `#583`'s shape and the
#: reason `DIFFICULT_LABELS` and `LIQUID_WORDS` are closed too. #1474.
CENTRES: frozenset[str] = frozenset({"trigger_target"})


#: `Power.grabs` answered once per ref. The property walks an `ast`, and
#: a `Miss` handler asks it per blow.
_GRABS: dict[str, bool] = {}


@dataclass
class Power:
    ref: str
    body: Body
    level: int = 1
    cls: str = ""
    usage: Usage = Usage.AT_WILL
    action: ActionType = ActionType.STANDARD
    reach: Range = field(default_factory=lambda: Melee(1))
    target: Target = ONE_CREATURE
    keywords: tuple[Keyword, ...] = ()
    #: The printed Attack line, when there is one. Read by policies.
    attack: Attack | None = None
    #: **A printed `Check:` that gates the whole power.** `#1106`. Rolled
    #: once, before any target is walked, and a failure abandons the body
    #: -- see `Check` and the roll site in `use`.
    check: Check | None = None
    #: The printed damage, when the row is simple enough to declare it.
    damage: Damage | None = None
    #: The other branch's attack and damage, for a `MeleeOrRanged` row whose
    #: two halves differ -- "Strength vs. AC (melee) or Dexterity vs. AC
    #: (ranged)". Left unset when both branches roll the same line, which is
    #: every rogue row and no ranger one.
    attack_alt: Attack | None = None
    damage_alt: Damage | None = None
    #: A printed Requirement line, as a predicate on the caster.
    requires: Callable[[World, int], bool] | None = None
    requires_text: str = ""
    #: This row *is* a charge: it runs at somebody and then swings. Its
    #: reach is therefore reach plus speed when asking whether anybody can
    #: be caught -- measuring the melee reach before the run refused every
    #: such row in exactly the situation it exists for.
    charges: bool = False
    #: The user's own printed move before the attack: "Before the attack, you shift 2
    #: squares" is `("shift", 2)`. So somebody it can reach after that is offered too,
    #: and the body's own `c.shift` offers only squares that reach whoever was picked.
    #: `reached_after` and `Cast.must_close` read it. #2280, #2431.
    moves_first: MovesFirst | None = None
    #: The printed effect is a charge and nothing comes before it: "you charge an enemy".
    #: So it may be aimed only at somebody who can be charged now, and with nobody it is
    #: not offered. `charges` alone is "moves first, then swings". #2389.
    is_charge: bool = False
    #: This row reaches at range but is not *fired*: it hurls something off
    #: the weapon in hand. The ranged gate below asks for a bow, which is
    #: right for an arrow and wrong for a paladin throwing radiance five
    #: squares with a longsword -- that row could never be used at all.
    thrown_by_hand: bool = False
    #: This row **counts as** a basic attack: `"melee"` or `"ranged"`.
    #:
    #: **A header field and not per-character state**, which is the whole
    #: argument. Two authors reached for one independently -- *"the Special
    #: line ... has no header field"* and *"the header has no field that sets
    #: it"* -- and they were right: "counts as a melee basic attack" is a
    #: fact about the card, true for everybody who holds it, so the UI and
    #: `policy/` can read it without running a body. #522.
    #:
    #: **Different from `c.as_basic`, and 4e means them differently.**
    #: Camille's wording: *"'In place of a melee basic attack' means it could
    #: be used when a melee basic attack could be used, but it is NOT a melee
    #: basic attack. 'Counts as' or 'can be used as' a basic attack means
    #: that it would benefit from modifiers to basic attacks."* So this
    #: declares both halves -- the offer **and** the designation -- where
    #: `c.as_basic` declares only the offer and deliberately leaves
    #: `Powers.basic` alone.
    #:
    #: `dsl.basics_of` is the read, and both of its callers matter:
    #: `basic_options`, so a granted swing offers the row, and
    #: `resolve._is_basic`, so `ctx["basic"]` lets a modifier ask.
    basic: str = ""
    #: **A standing "in place of a basic attack", declared rather than laid.**
    #: The window the row stands in for -- `"charge"`, `"opportunity"`,
    #: `"challenge"`, `"ranged"`, or `"*"` for every melee one -- and `""`
    #: for the great majority that stand in for nothing.
    #:
    #: `c.as_basic` is the verb and does the same filing, and it is the right
    #: door for a row that *grants* the substitution to somebody -- a feat
    #: armed at the start of a fight, which is all 14 of its callers. It is
    #: the wrong door for a row whose **own card** says it: "When charging,
    #: it can use this power in place of a melee basic attack" is a property
    #: of the row, and a body that files it runs only when the row is used,
    #: which is after the charge menu has already been built. Three rows
    #: carried `c.as_basic(charge=)` for that, and the parameter was never
    #: the gap -- `window="charge"` has always existed. The gap was a *body*
    #: where a header was wanted, the same shape `basic=` above is in. #677.
    #:
    #: `basics_of` deliberately does **not** read this, and that is #522's
    #: distinction: a row swung *in place of* a basic attack is not one, so
    #: it must not pick up a basic-attack modifier. Only `basic_options`
    #: reads it, which is the offer and nothing else.
    #:
    #: **Several windows are a tuple.** Four cards name the charge and the swing their
    #: aegis gives, which is the window `"aegis"`, and no other. #2382.
    instead_of_basic: str | tuple[str, ...] = ""
    #: The same line printed for one build only, as window -> build: "Brawler Style: when
    #: making an opportunity attack, ...". Beside the line above, not instead. #2428.
    instead_on_leg: Mapping[str, str] = field(default_factory=dict)
    #: "As an opportunity attack against your <mark> target": the one foe the card may
    #: stand in against, asked `(world, holder, foe)` where the swing is handed out.
    instead_against: Callable[[World, int, int], bool] | None = None
    #: What the card adds to a charge made with this row, as `(world, who) -> number`:
    #: squares to the run, and AC against the opportunity attacks it draws. Both are asked
    #: before the row's body runs, which is why they are here. #2382.
    charge_run: Callable[[World, int], int] | None = None
    charge_ac: Callable[[World, int], int] | None = None
    #: *"Movement during a charge doesn't provoke"*, for a charge that ends in this row,
    #: while this is true of its user. #2412.
    charge_safe: Callable[[World, int], bool] | None = None
    #: **Which augment spends the two declarations above hold for.** `()` is
    #: every form, which is the great majority.
    #:
    #: Nine rows print one of those two lines and **every one of them is
    #: augmentable**, so the scope is not an edge case -- it is the whole
    #: population. Three printed shapes, counted off `power.spec`:
    #:
    #:     6 rows   "use this power unaugmented as a ... basic attack"
    #:     2 rows   the Special is the entire content of Augment 1
    #:     1 row    a Special in the base section, no form named
    #:
    #: So `(0,)` is "unaugmented", `(1,)` is "only when a point is spent",
    #: and `()` is the third. Declaring it wrong is a board difference in
    #: **both** directions: unscoped, an augmented use picks up every
    #: "with basic attacks" modifier it should not have, and the two
    #: Augment 1 rows would stand in at the opportunity window for free
    #: when the card charges a power point for the privilege.
    #:
    #: `basic_form` resolves it against what the creature can actually pay,
    #: and is the only thing that should read this directly. #1298.
    basic_at: tuple[int, ...] = ()
    #: The second branch's Requirement. A dual row's printed one is usually
    #: the two joined by "or" -- "two melee weapons **or** a ranged weapon"
    #: is the melee branch's requirement and the ranged branch's, and
    #: checking it whole says yes to both when only one is true.
    requires_alt: Callable[[World, int], bool] | None = None
    #: A second printed **action cost** for the second branch.
    #:
    #: `m1171a1` prints *"standard or opportunity action"* and `p14124`
    #: prints a Special that sustains a different kind of hold for a minor
    #: where its base line is a free action -- one card, two costs, and
    #: `Power.action` is a single `ActionType`.
    #:
    #: The branch axis already carried everything else a second printed
    #: form needs: `reach_of`, `attack_of`, `damage_of` and `requires_of`
    #: are all read off it, and `Range.alt` has never cared that the two
    #: halves were a melee and a ranged one. The cost was the one thing
    #: `_aiming_branch` still took from the row rather than from the
    #: branch, which is why `p14124`'s marker named this field.
    action_alt: ActionType | None = None
    #: **A skill check an adjacent ally may spend its own action on, to let
    #: this creature use the row for nothing.** `("skill:heal", 10)` is
    #: `p11546`'s *"As a standard action, an adjacent ally can make a DC 10
    #: Heal check to allow you to use this power without spending an action
    #: yourself."*
    #:
    #: **Not a `Cast` verb, which is where its marker pointed.** A body
    #: cannot reach this: the body runs once the row has already been used,
    #: and the clause is about who *pays* for using it. So it is a header
    #: field read by an offer in `actions`, the way `GRANTABLE`'s words
    #: are -- `actions._ally_unlocks` builds the offer and
    #: `actions.perform`'s `ally_check` branch runs it.
    #:
    #: `(skill, dc)`. The skill is a `skill:<name>` key like any other
    #: check; the DC is the printed number and is **not** read from
    #: `combat_engine.dc`, because this card prints a flat 10 rather than a
    #: band.
    by_ally_check: tuple[str, int] | None = None
    #: **A printed Effect line that runs BEFORE the row picks its
    #: targets.** `p12236`: *"Before the attack, you move your speed."* A
    #: burst settles its targets before any body runs -- `use` builds the
    #: `Cast` after `_auto_targets`, and an offered action is priced with
    #: resolved targets earlier still -- so a move taken in the body would
    #: attack whoever was adjacent **before** it.
    #:
    #: The shape `Power.check` is in, but it has to sit **earlier** than
    #: that field: `use` rolls the check after the target list is chosen,
    #: which is right for a gate and useless for a move that decides who
    #: is in the burst.
    #:
    #: **Pre-resolved targets are dropped for an "each" line.** A caller
    #: that already aimed the row -- the action menu does -- aimed it from
    #: the old position. Re-picked only when `target.count > 1`, which is
    #: the area shape (`EACH_ENEMY` is 99); a `count == 1` line is somebody
    #: choosing, and re-picking would overrule them.
    #:
    #: Takes the `Cast` and returns nothing. `Attack.bonus_for` already
    #: builds a throwaway `Cast` before the real one, so a pre-targeting
    #: `Cast` is established rather than new.
    effect_before: Callable[[Any], None] | None = None
    #: **A second printed body, for branch 1.** `p16497` prints a
    #: minor-action Effect and then a *"Special"* that is a different way
    #: of using the same card: no action, at the start of your turn, only
    #: while dominated, expending the row to roll one saving throw instead
    #: of laying the Effect's bonuses.
    #:
    #: The three other halves already existed -- `action_alt` for the cost,
    #: `requires_alt` for the condition, and `Trigger.branch` for which
    #: branch the printed Trigger line fires. This is the body.
    #:
    #: **Not a `pNb` second card**, which was built and reverted: `cls=""`
    #: means no draw deals it, `Powers.all` is `known` plus the basic
    #: attacks with no derivation, and `triggers._answers` offers only what
    #: is in that list -- so it could not fire, and a `drivers` rule
    #: calling the body directly cannot see that. Deriving `pNb` inside
    #: `Powers.all` catches **216** rows, 212 of which their parents
    #: already hand over under conditions of their own.
    #:
    #: Read where `body` is read, so a branch-1 use runs this and nothing
    #: else. `None` falls through to `body`, which is every row but the
    #: handful that print a second mode.
    body_alt: Callable[[Any], None] | None = None
    #: **Re-arm a row's carried-over state at the start of a fight.**
    #: `p14141` records three d20 results for an ally and the card ends
    #: them on an **extended rest**, not on the encounter -- so they
    #: outlive the fight that bought them, and the watches that spend them
    #: do not: a `c.watch` dies with its duration and its closure dies with
    #: the `World`.
    #:
    #: So the state persists (`Powers.kept_rolls`, mirrored to
    #: `story.Sheet`) and this re-hangs the watches over it.
    #: `Encounter.start` calls it for every creature carrying state for
    #: this ref, which is **not** the same as every creature that knows the
    #: row: `p14141`'s results sit on an ally who does not own the card.
    #:
    #: **Not `body`.** Re-running the body would record three fresh
    #: results, which is the thing that must not happen -- the printed
    #: effect is the same three faces until they are spent. `resume` reads
    #: the store and arms; it never fills it.
    #:
    #: Takes the `Cast` and returns nothing, like `effect_before` and
    #: `body_alt`.
    resume: Callable[[Any], None] | None = None
    #: A printed Trigger line. Set for immediate and opportunity actions.
    trigger: str = ""
    #: The same line in a form the dispatcher can act on. With it the row is
    #: offered when its trigger happens; without it `trigger` is prose and
    #: nothing reads it. See `engine/triggers.py`.
    on: Trigger | Sequence[Trigger] | None = None
    recharge: int = 0
    #: The printed "Recharge when ..." condition, in a form the dispatcher
    #: can act on -- `recharge` is the die half and this is the sentence.
    #:
    #: **440 cards print a condition and no die**, and for those `recharge=0`
    #: is the honest declaration, so this is the only thing that can give the
    #: row back. 204 of them carried `dropped=("Usage.RECHARGE(when=)",)`
    #: because there was nowhere to say it, and 169 more armed a watcher by
    #: hand from the body -- which works, and cannot be read by the wire or
    #: the policy without running the row. Header is data. #449, #488.
    recharge_when: Trigger | Sequence[Trigger] | None = None
    #: A recharge condition that is a **state, not a moment**, re-asked at
    #: the start of the creature's turn beside the d6. `recharge_when` takes
    #: a `Trigger` and so needs an event to watch; ten rows print a standing
    #: condition instead -- "recharges when no creature is affected by this
    #: power" -- which becomes true by any of five routes and has no single
    #: moment to subscribe to. See `query.lingers` and #489.
    #:
    #: All three forms coexist, because a card may print more than one:
    #: the die, a trigger, and a state.
    recharge_while: Callable[[World, int], bool] | None = None
    #: How many times per encounter. Two for the cleric's heal; one for
    #: everything else that is not at-will.
    uses: int = 1
    #: "A number of times per day equal to your X modifier (minimum 1)", in place of `uses`.
    #: Kept in `Powers.per_day`, so it goes from fight to fight. #2484.
    day_uses: Ability | None = None
    #: True when those uses may not be spent on the same round.
    once_per_round: bool = False
    #: True when they may not be spent on the same **turn**. `#1724`.
    #:
    #: **The sibling of the field above, and the two are not the same
    #: rule.** Camille's ruling on `#1713`:
    #:
    #: > *"Once per turn is not once per round [...] if a character has an
    #: > ability that can be used 'once per turn' and can trigger it
    #: > somehow on another characters turn, it can use it more than once
    #: > per round."*
    #:
    #: So a row printing *turn* declares this and a row printing *round*
    #: declares that one. Nine rows print *"once per turn"* and were
    #: declaring `once_per_round`, which refused a use the page grants --
    #: measured over all 16 spec tables, and `m5543a4` is the clearest:
    #: *"twice per encounter, but only once per turn"*.
    #:
    #: Read beside `Powers.once_per_turn` at the same two sites the
    #: per-round pair uses -- the refusal in `usable` and the recording in
    #: `use` -- so a row may declare it and a feature may lay it on a
    #: character, exactly as `#1713` arranged for the other.
    once_per_turn: bool = False
    #: Rows sharing a group share one budget. Several classes have a set of
    #: powers of which only one may be used per fight, and `uses` alone is
    #: per row and cannot say so.
    group: str = ""
    #: **Does this row's outcome turn on whether the attack roll was odd
    #: or even?**
    #:
    #: `p5845` is the only reader and the only reason this exists: *"you
    #: use a c128 power that works differently depending on whether the
    #: attack roll is odd or even"*. Its predicate could not ask the
    #: narrow question and so fired on **every** sorcerer attack power,
    #: spending an encounter power on cards where the choice changes
    #: nothing.
    #:
    #: Declared, not derived from whether the body mentions
    #: `AttackResult.parity`: the header is data, and a source scan would
    #: make a trigger depend on how a row happens to be written.
    #:
    #: **Set only where the clause actually fires.** Nine sorcerer rows
    #: print one, in three shapes -- seven gated on the `cf:sorcerer-f0s3` build,
    #: one on an active familiar, one unconditional -- and flagging a row
    #: whose clause is still dropped would offer `p5845` a choice that
    #: changes nothing, which is the bug it is meant to fix rather than a
    #: smaller version of it. #1302, #1303.
    reads_parity: bool = False
    #: Set on the few rows whose printed text says they do not provoke,
    #: despite being ranged or area.
    no_provoke: bool = False
    #: `"ranged"` for a row whose whole attack is "you make a ranged basic attack". The
    #: header says who is aimed at and from where; the roll is that of whatever basic
    #: attack the creature has, and the body makes it with `c.basic`. The chance to hit
    #: is then asked of that attack, `Attack.plus` on top, and the one opening the use
    #: leaves is that attack's: `c.basic` leaves no second. #2335.
    swings: str = ""
    #: **This row may be used by a creature that cannot act**, because its
    #: own card says so. *"If you are inside a creature that has swallowed
    #: you, and you release the seed"* -- `i3578p1`, and being swallowed
    #: is `Condition.REMOVED`, which is `cannot_act`, so `usable` refused
    #: the one row the sentence is about.
    #:
    #: **Header data and not a runtime allowance**, which is the
    #: distinction worth keeping. `Powers.acts_despite` names a *cost* a
    #: creature may spend and is laid by a card that grants it to
    #: somebody -- `i2656x1`'s minor while surprised. This names a *row*
    #: and belongs to the row, because nothing has to grant it: the card
    #: is its own permission, and a creature holding the seed needs no
    #: effect laid to be allowed to release it.
    #:
    #: Writing it as a cost allowance would have been wider than print in
    #: the obvious way -- a swallowed character could then spend its minor
    #: on anything. `#1473`.
    despite_cannot_act: bool = False
    #: **Where a declared area is centred, when it is not where the aim
    #: lands most.** One word, from a closed set, and `""` is the ordinary
    #: behaviour -- `_auto_targets` walking `aim_points` and keeping the
    #: origin that catches the most creatures.
    #:
    #: `i1531p1` is the card: *"area burst 1 centered on the ally hit by
    #: the triggering attack"*. The engine aimed it wherever it did most,
    #: which is a different square on most boards, and the row could not
    #: say otherwise -- the aim is settled by `_auto_targets` **before**
    #: any body runs, so `c.area_origin()` could never have been a verb a
    #: body calls. That is what this row's marker named and why it is a
    #: header field instead. #1474.
    #:
    #: `"trigger_target"` is the only word, because it is the only thing
    #: one printed card asks for. An unrecognised word **raises** at
    #: import, for `#583`'s reason: a word no reader looks for would be
    #: carried, cost nothing and leave the row aiming exactly as it did.
    centred_on: str = ""
    #: True for a row that does nothing in a fight and is not supposed to --
    #: a cantrip that lights a torch, a ritual. Declared rather than
    #: inferred, so `scripts/audit.py` can tell "deliberately inert" from
    #: "written wrong", which is a distinction nothing else can draw.
    out_of_combat: bool = False
    #: **The printed Trigger is a "Special:" clause BESIDE the action line,
    #: not instead of it.** One row prints both and it is the whole of
    #: `#1320`: `p16654` is an ordinary Daily standard action *and* -- "if
    #: it has not been used for the day, this power automatically triggers
    #: when you die".
    #:
    #: `actions._powers` refuses every row carrying a Trigger, and its own
    #: comment explains why at length: a triggered row is offered by
    #: `engine/triggers.py` when the thing happens, never from the list of
    #: what a creature may do on its turn, and taking that branch away made
    #: one brute cast the same row 22 times in a fight. That reading is
    #: right for every row where the Trigger line *replaces* the action
    #: line, which is all of them but this one.
    #:
    #: So this says the two doors are both real. Default False, so the 2,800
    #: rows with a printed Trigger keep exactly today's behaviour and the
    #: `#1215` fix is untouched.
    #:
    #: **Not a way to say "automatic".** The card's word is *automatically*
    #: and nothing in this engine expresses a mandatory trigger -- the row
    #: is offered when the trigger fires, the same as every other. The
    #: convention is settled by `p16656`, the same race's sibling, which
    #: prints "you die" and declares `Trigger(Died, about_me)` with no
    #: marker and no note. #1320.
    also_chosen: bool = False
    #: A creature this row puts on the board, defined here because the
    #: printed block gives it no compendium id. Header data, so the card
    #: can show what you are about to summon without running the body.
    summon: Summon | None = None
    #: What this row could not say, as the symbols it wanted.
    #:
    #: The old rule was that an unwritable row is left out entirely, and the
    #: reason was sound: an absence is counted and a half-row looks
    #: finished. But items and feats are four thousand rows against an
    #: engine that has never met either, so the absences would be the
    #: majority and the reason for each would live nowhere.
    #:
    #: So a row may now be written with the gap declared -- `todo=("c.deals
    #: ()",)`. Symbols, never prose: the same grammar `docs/blocked.json`
    #: uses, so `scripts/blocked.py` reads it with the parser it already
    #: has, and `power()` refuses anything that parser could not read.
    #:
    #: `usable` refuses such a row outright, which is the whole safety of
    #: the arrangement: it is exactly as inert in play as the absence it
    #: replaced, and says what it is waiting for.
    todo: tuple[str, ...] = ()
    #: A clause of this row that could not be written, where the rest of
    #: it could.
    #:
    #: The common case, and `todo=` was the wrong tool for it. A feat
    #: reading "+2 damage on a charge and +2 to bull rush attempts" has a
    #: first half the engine can say and a second half it cannot; marking
    #: the row `todo` refuses the whole thing in play and throws the
    #: working half away, so an author is pushed towards dropping the
    #: clause quietly in a docstring instead -- which is the silently-false
    #: failure this project exists to hunt, wearing a comment.
    #:
    #: So: `todo` means *nothing* here works and the row is refused.
    #: `dropped` means the row works and one named thing is missing. Both
    #: are symbols, both count as partial, both hold an issue open, both
    #: go red when the symbol arrives. Only `todo` makes the row inert.
    dropped: tuple[str, ...] = ()
    #: A clause of this row that is not absent -- it has no combat meaning
    #: at all. The per-clause form of `out_of_combat`.
    #:
    #: `dropped` was being used for this and is wrong about *why*. "+5 to
    #: pick a lock" is not waiting on `c.skill_circumstance()`; no board
    #: presents a lock, so that verb would be a mechanism nobody passes a
    #: purpose to, and a marker naming a symbol that must never be built
    #: sits in the queue forever. The marker grammar exists to stop exactly
    #: that.
    #:
    #: **This read "nothing ever rolls Thievery in a fight", and that is
    #: false** -- thievery is rolled three times in the tree and `i455p1`
    #: is an encounter free action triggered by one. The wide version of the
    #: claim is what 24 rows were inert on, each of them arguing about the
    #: *engine* where the honest argument is about the *card*. #691. The
    #: paragraph below already says the right thing and says it twice: the
    #: claim is about the circumstance, never about the skill.
    #:
    #: **Not a symbol, because there is no symbol.** An element is
    #: `skill:<name>` for one of the seventeen skills -- the same key
    #: `c.bonus` takes -- naming the skill whose *circumstance* is the
    #: narrative part. That is a closed vocabulary the guard checks against
    #: the engine's own table, so prose, an invented skill and a wishful
    #: verb are all refused at import, and a new kind of narrative clause
    #: costs an edit here rather than a sentence inline.
    #:
    #: The token says which skill; the body's docstring says why that
    #: narrowing has nothing to do with a fight, and `power()` refuses the
    #: row without one. Naming a skill the engine does consult is fine and
    #: common -- `skill:perception` -- because the claim is about the
    #: circumstance, never about the skill.
    #:
    #: Counted done, never red, and **audited like any other finished
    #: row**: a `dropped` row is exempt from the audit's run, so a row that
    #: claimed this and then did nothing in a fight would be caught silent.
    #: `scripts/todo.py` names these rows so the set stays readable.
    narrative: tuple[str, ...] = ()
    #: **A row the rules have superseded. Never offered, and not waiting.**
    #:
    #: The fourth marker, and the three before it could not say this. `todo=`
    #: means "nothing works yet", so `scripts/todo.py` reports the row ready the
    #: moment the symbol it names arrives -- which is exactly wrong for a row that
    #: will never be wanted, however much of the engine gets written. `dropped=`
    #: and `narrative=` both claim the row plays.
    #:
    #: The value is the reason, in plain words, because that is the only thing a
    #: later reader needs and there is no symbol to wait for.
    #:
    #: Refused by `usable`, like `todo=`, and excluded from every chargen draw --
    #: Camille's instruction being that an obsolete option is offered neither to a
    #: player nor to the dealer.
    obsolete: str = ""
    #: **We are not building this.** Not unfinished, not superseded, not a
    #: gap in the source -- a decision that the mechanism is out of scope.
    #:
    #: The sixth marker, and the five before it all say something false.
    #: `todo=` and `dropped=` name a symbol, so `todo.py` reports the row
    #: ready the moment that symbol lands -- exactly wrong for a row nobody
    #: intends to finish. `narrative=` claims it plays. `defect=` blames the
    #: compendium, which has the page. `obsolete=` is the closest and is the
    #: one worth keeping clean: that row was **retired by a rules change**,
    #: and writing a scope decision into it would blur the single word
    #: carrying that argument.
    #:
    #: The value is the reason in plain words, as `obsolete=` is and for the
    #: same reason -- there is no symbol to wait for, ever. Say whose call it
    #: was and when, because the next reader's question is "can this be
    #: revisited" and nothing else in the row answers it.
    #:
    #: Refused by `usable` and excluded from every chargen draw, exactly as
    #: `obsolete=` is: a declined option is offered neither to a player nor
    #: to the dealer.
    declined: str = ""
    #: Which of this row's **dropped clauses** we have decided not to build.
    #: A subset of `todo`/`dropped`, so the row still says the clause is
    #: missing and this says nobody is coming back for it.
    #:
    #: `declined=` above cannot do this: it refuses the **whole row**, and
    #: these rows play. `rt:r2-t3` is the first one -- its armour half is
    #: written and working, and its heavy-load half waits on an encumbrance
    #: model. Camille, asked directly on `#1242`, 2026-11-11:
    #:
    #:   > *"Let's not build an encumbrance system. And yeah, build a marker
    #:   > that indicates this."*
    #:
    #: **The counting half of this already existed and the visibility half
    #: did not**, which is worth saying because the two get confused.
    #: `blocked.DECLINED` has taken clause-level scope decisions out of the
    #: owed list since `#1039`, so the backlog was already right. What it
    #: could not do is tell a reader of the *row*: the decision lived in a
    #: set in `scripts/blocked.py`, nowhere near the header it governs, so
    #: `dropped=("Gear.load",)` read as ordinary unfinished work. This marker
    #: is the row saying it.
    #:
    #: Subtracted in `unfinished`, which is the one property `blocked.py` and
    #: `todo.py` both read -- so neither reports the clause as work owed and
    #: neither had to learn a new field.
    declined_clause: tuple[str, ...] = ()
    #: The row cannot be written because **the compendium is missing what it
    #: would be written from**. Not a gap in this engine: a gap in the source.
    #:
    #: The fifth marker, and the four before it all say the wrong thing here.
    #: `todo=` and `dropped=` name a symbol and so promise that somebody coming
    #: back with that symbol finishes the row -- and nobody can, because the
    #: sentence the row needs is not in the data. 30 rows carried
    #: `todo=("etl.monster.attack_defence()",)`, which told every reader to go
    #: and write a parser for text that is blank in both HTML dialects as
    #: shipped. `obsolete=` is the closest and still wrong: that row was retired
    #: by a rules change and this one was never imported properly.
    #:
    #: The value is the reason in plain words, as `obsolete=` is and for the same
    #: reason -- there is no symbol to wait for. **Plain words about the defect,
    #: never the card's own prose**: the one rule is unchanged here, and the
    #: whole point is that the prose is what is missing.
    #:
    #: Refused by `usable`, like `todo=` and `obsolete=`, so the row is as inert
    #: in play as an absence and says why.
    #:
    #: **The procedure, which is Camille's and is the reason this exists.** An
    #: authoring agent that cannot parse a printed line does not guess and does
    #: not invent: it refers the line back to the main session, which may read
    #: the compendium. If the compendium has it, the main session says what it
    #: says and the row gets written. If the compendium does not, the row is
    #: flagged here. Measured when this landed: blank attack defences run 5-11x
    #: the corpus rate of 0.86% in Dragon and Dungeon magazine imports, so the
    #: defect is concentrated in the periodicals rather than scattered. #360.
    defect: str = ""
    #: **What the missing thing has to do**, in one line of prose, beside the
    #: marker that names it.
    #:
    #: A marker stores a *name* and nothing else, deliberately -- prose is
    #: refused at import, which is what makes `blocked.py --group` rankable
    #: and `--refs` able to regenerate a brief. The cost is that ~1,500
    #: blocked rows carry a symbol and no description, so the tail cannot be
    #: analysed mechanically: clustering 949 symbols by name captured 471 of
    #: 1,185 verb-wants and no more. #549.
    #:
    #: **The two misreadings that prove names are not enough**, both caught
    #: in one hour: `c.race_option()` clustered as one symbol and was *six*
    #: unrelated gaps; `c.manifestation()` clustered as an engine facility
    #: and was an ETL extraction gap (#548). Both were plainly stated in the
    #: rows' own docstrings, so the information existed and nothing could
    #: read it.
    #:
    #: The symbol says what to **call** it; this says what it has to **do**.
    #: Same field `docs/blocked.json` already carries for its 50 entries, so
    #: the schema is settled rather than invented.
    #:
    #: **Filled going forward, not backfilled.** Camille's call on #549: a
    #: backfill of ~1,500 rows is a full fan-out wave and does not earn it --
    #: the two dense wins were identifiable from names alone, and building
    #: them reshapes the tail anyway. Required whenever a marker is created
    #: or re-pointed; `lint.py` refuses one set on a row with no marker, so
    #: the field cannot drift into meaning something else.
    wants: str = ""
    #: **This row's clause is written into another row's body**, naming that
    #: row. The convention is #550: a feat that names one power has its
    #: clause written into that power, gated on `c.feat("<this ref>")`.
    #:
    #: **Only when this row's body is empty**, which is narrower than this
    #: field first claimed and was found on the first migration. `f3188`
    #: and `f3234` each write a clause into a power *and* print a standing
    #: skill bonus of their own; marking either would stop `audit.py`
    #: firing a row with live clauses in it, which is the one thing the
    #: field must not do. A row that is half-migrated carries no marker at
    #: all -- it still has a body and still fires.
    #:
    #: It also used to say the clause should be laid with
    #: `label="<this ref>"` to keep the credit here. Both halves were
    #: wrong: `c.bonus` and `c.penalty` took no `label=`, and there is no
    #: credit to keep, because a row carrying this field is **not fired**
    #: by the sweep at all. `c.bonus(label=)` exists now and is for two
    #: penalties in one body, which is a stacking question and not this
    #: one.
    #:
    #: So the body is empty **and the clause is written**, which no other
    #: marker could say. `todo=` claims nothing works; `obsolete=`,
    #: `declined=` and `defect=` all refuse the row; `narrative=` and
    #: `out_of_combat=` claim it has no combat meaning, when it has one laid
    #: elsewhere.
    #:
    #: **`dropped=` is the one it combines with**, and it has to. A row has
    #: several clauses: this field says where the written ones live, and
    #: `dropped=` says a *different* clause is still owed. 13 of the 30
    #: rider-bearing feats are in exactly that state. Refusing the
    #: combination -- which the first version did -- made #550 one 58-row
    #: change that could not be staged, because a power's exclusivity
    #: `elif` needs every feat naming it to be inline, while a feat's
    #: marker needs every power *it* names to be finished. Neither side can
    #: go first. The mistake was reasoning from the markers' *names*
    #: instead of from the fact that a row has more than one clause --
    #: `c.race_option()` made the same one across six gaps.
    #:
    #: **It must not refuse the row**, which is the whole subtlety. The
    #: other five markers exclude a row from every chargen draw -- and a
    #: feat that is never dealt is a feat `c.feat()` answers False for, so
    #: the clause in the power would never fire and the migration would
    #: silently undo itself. `usable` therefore says nothing about this
    #: field.
    #:
    #: Reconciled by `lint.py`: **every** named row's source must actually
    #: mention `c.feat("<this ref>")`. A pointer at a power that no longer
    #: carries the clause is the obvious failure and would be silent, which
    #: is the fault #492 and #551 are both open about. #553.
    #:
    #: **A tuple, because one feat normally names several powers.** The
    #: first draft of this field took a single ref and was wrong for 28 of
    #: the 32 rider-bearing feats -- they ride two, three or four powers
    #: each, and the card is "you gain a benefit with any of the following
    #: exploits you possess". Caught on first use rather than by review.
    implemented_in: tuple[str, ...] = ()
    #: Base items this row lets a character carry, by weapon ref --
    #: `("w3607",)`. **Build-time data, never run.** "You gain
    #: proficiency with all hammers" cannot be a body: a `Cast` opens on a
    #: board with the gear already in hand, so the sentence has no moment
    #: to happen in. `chargen.proficiency` reads this when the character is
    #: made, and one ref stands for a whole printed group the way
    #: `chargen._arms` deals one weapon per proficiency line.
    proficiency: tuple[str, ...] = ()
    #: The deprivation causes this row lets a character survive **twice**
    #: as long before the first check falls due, by the page's own word --
    #: `("starvation", "thirst", "suffocation")`. **Build-time data, never
    #: run**, exactly like `proficiency=` above: "you can survive for twice
    #: the normal time period" has no moment in a fight to happen in, and
    #: the campaign's clock asks about it hours later.
    #:
    #: **The purposes, not the module's cause words.** A page prints
    #: *"starvation, thirst, or suffocation"*; a module declares `food` and
    #: `water`, and `run.PURPOSE_OF` maps between them. Naming the printed
    #: words keeps the row saying what its card says, which is the same
    #: call the `+5` half of that card's trait already made.
    #:
    #: **One row uses it today and that is measured, not assumed**: a
    #: corpus-wide search for a doubled or extended deprivation period
    #: finds exactly one printed card. The field exists anyway because the
    #: alternative is `story/run.py` knowing a particular trait's ref,
    #: which inverts the layering -- content declares its own properties
    #: and the campaign reads them, the way `chargen.armour_opened` reads
    #: `proficiency=`. #1140.
    grace_doubled: tuple[str, ...] = ()
    #: What taking this row costs, for a feat printed "you can swap one of
    #: your 3rd-level or higher encounter attack powers for this one". The
    #: card is handed over by the body; this is the half that goes back,
    #: and `chargen.power_swap` is what applies it.
    swap: Swap | None = None
    #: What this row does to the skill powers a character may
    #: choose, when that is its whole effect. `chargen.loadout` is
    #: the one reader. See `SkillPowers`.
    skill_powers: SkillPowers | None = None
    #: What this feat does to the attack powers a character may choose.
    #: `chargen.loadout` is the one reader. See `PowerChoice`.
    power_choice: PowerChoice | None = None
    #: What to ask whoever takes this feat: one prompt for each `c.pick` in the body, in
    #: order. The maker asks once and the sheet keeps the answer. #2448.
    asks: tuple[str, ...] = ()
    #: The printed "Augment N" clauses this row honours by rewriting its
    #: own header -- a wider burst, a second target, a longer reach. The
    #: spend is settled before targeting and each affordable one is a
    #: separate entry in the action menu. See `Augment`.
    #:
    #: **Not every augment belongs here.** One that only changes the dice
    #: or adds a rider is said in the body, through
    #: `content.powers.augment.augment`, and declaring it in both places
    #: would offer it twice. A row that declares any augment here declares
    #: *all* of them here, because the choice is then made once, before the
    #: body, and `Cast.augment` is what the body reads.
    augments: tuple[Augment, ...] = ()

    @property
    def grabs(self) -> bool:
        """Can this row's attack **grab** on a hit?

        `f2478` prints damage on a *missed* grab, and the rest of its
        phrase is *"a martial power that would have grabbed on a hit"* --
        a fact about the power that missed, asked at the moment of the
        `Miss`, when nothing landed and there is no grab to read a
        permission from. No header field said it. #1526.

        **Derived from the body rather than declared on 275 decorators**,
        which is both cheaper and safer: 275 declared attack rows call
        `c.grab`, and a field true on the handful a card happens to need
        would read as the other 271 not grabbing. Derived, it cannot
        drift from the code.

        The same `ast` walk `chargen._does_more_than_damage` uses, and
        for the reasons that function records: a docstring is a
        `Constant` and not an `Attribute`, so **prose cannot decide the
        answer**; every `c.<name>` is found wherever it sits; and a call
        split across lines survives a parse where a substring search
        does not.

        **The honest limit is the same one**, stated there and repeated
        here because it is the way this answers falsely: a row that grabs
        by calling a **helper** is invisible, so this can be False for a
        row that does grab. It is never True for one that does not, which
        is the direction that matters for a card paying damage out.

        Cached per ref, because a `Miss` handler asks it and an `ast`
        parse per blow is not free.
        """
        if self.attack is None:
            return False
        cached = _GRABS.get(self.ref)
        if cached is not None:
            return cached
        import ast
        import inspect
        import textwrap

        answer = False
        try:
            tree = ast.parse(textwrap.dedent(inspect.getsource(self.body)))
        except (OSError, TypeError, SyntaxError):
            tree = None
        if tree is not None:
            answer = any(
                isinstance(node, ast.Attribute)
                and isinstance(node.value, ast.Name)
                and node.value.id == "c"
                and node.attr == "grab"
                for node in ast.walk(tree)
            )
        _GRABS[self.ref] = answer
        return answer

    @property
    def unfinished(self) -> tuple[str, ...]:
        """Everything this row is waiting for, whichever way it is waiting.

        **A declined clause is not waiting.** `declined_clause` names the
        dropped clauses nobody is coming back for, so they come out here --
        the one property `blocked.py` and `todo.py` both read, which is why
        neither needed to learn the new field. A row whose only missing
        clause is declined therefore reads as finished to both, which is
        what it is: as done as it will ever be.
        """
        declined = frozenset(self.declined_clause)
        return tuple(w for w in self.todo + self.dropped if w not in declined)

    @property
    def is_attack(self) -> bool:
        return self.is_attack_at(0)

    def is_attack_at(self, augment: int = 0) -> bool:
        """Does *this form* aim at somebody? An augment can add a target
        line where the base card has none, and one does."""
        aim = self.target_of(augment)
        return aim.side != "self" or aim.count > 0

    # -- one branch of a two-branch row -------------------------------------
    #
    # A row printing "Melee or Ranged weapon" is two ways of using one power,
    # and they disagree about four independent things: how far it reaches,
    # whether it provokes, which weapon it rolls, and often which ability
    # attacks. Each of those is asked at a different place, so each asks by
    # branch rather than reading the header directly.

    @property
    def branches(self) -> tuple[int, ...]:
        return self.reach.branches

    @property
    def triggers(self) -> tuple[Trigger, ...]:
        """Every printed Trigger this row answers, as a tuple.

        A `Trigger` names one event class, and several printed lines name
        more than one thing -- "pushed, pulled, slid, **or knocked prone**"
        is a `ForcedMove` and a `ConditionApplied`. Declaring one of them
        left the row looking finished and quietly missing the rest, which is
        worse than leaving it out.

        `on=` therefore takes one or a sequence, and everything that reads it
        goes through here so neither form is special.
        """
        if self.on is None:
            return ()
        return (self.on,) if isinstance(self.on, Trigger) else tuple(self.on)

    @property
    def recharges(self) -> tuple[Trigger, ...]:
        """Every printed condition that gives this row back, as a tuple.

        Same shape as `triggers` and for the same reason: a card prints
        *"Recharge when the m4356 takes cold **or** fire damage"*, which is
        two event classes, and declaring one of them leaves the row looking
        finished while quietly missing half the sentence.

        **A condition, not a die.** 440 cards print "Recharge when ..." with
        no threshold at all, and `recharge=0` is the honest declaration for
        them -- so this is the only thing that can give those rows back. One
        card prints both (`m4356a2`: "recharge 6, **or** recharges when ...")
        and keeps its number as well as this. #449, #488.
        """
        if self.recharge_when is None:
            return ()
        return (
            (self.recharge_when,)
            if isinstance(self.recharge_when, Trigger)
            else tuple(self.recharge_when)
        )

    # -- one augment of an augmentable row ----------------------------------
    #
    # Same shape as a branch, one layer out: a printed "Augment 2" that
    # swaps the melee swing for a close burst disagrees with the base row
    # about reach, about who is caught and sometimes about what is rolled.
    # Everything that asks the header a targeting question therefore asks
    # it *of the form being used*, and `augment=0` -- the base card -- is
    # what every non-psionic row in the tree gets without asking.

    @property
    def augment_costs(self) -> tuple[int, ...]:
        """Every form of this row, cheapest first. `(0,)` for almost all."""
        return (0, *sorted({a.cost for a in self.augments if a.cost}))

    def augment_at(self, cost: int) -> Augment | None:
        """The declared clause bought with that many points, if there is one."""
        if not cost:
            return None
        for a in self.augments:
            if a.cost == cost:
                return a
        return None

    def reach_of(self, branch: int = 0, augment: int = 0) -> Range:
        bought = self.augment_at(augment)
        if bought is not None and bought.reach is not None:
            return bought.reach.branch(branch)
        return self.reach.branch(branch)

    def target_of(self, augment: int = 0) -> Target:
        bought = self.augment_at(augment)
        if bought is not None and bought.target is not None:
            return bought.target
        return self.target

    def charges_of(self, augment: int = 0) -> bool:
        bought = self.augment_at(augment)
        if bought is not None and bought.charges is not None:
            return bought.charges
        return self.charges

    def moves_first_of(self, augment: int = 0) -> MovesFirst | None:
        bought = self.augment_at(augment)
        if bought is not None and bought.moves_first is not None:
            return bought.moves_first
        return self.moves_first

    def attack_of(self, branch: int = 0, augment: int = 0) -> Attack | None:
        bought = self.augment_at(augment)
        if bought is not None and bought.attack is not None:
            return bought.attack
        return self.attack_alt or self.attack if branch else self.attack

    def damage_of(self, branch: int = 0, augment: int = 0) -> Damage | None:
        bought = self.augment_at(augment)
        if bought is not None and bought.damage is not None:
            return bought.damage
        return self.damage_alt or self.damage if branch else self.damage

    def requires_of(self, branch: int = 0) -> Callable[[World, int], bool] | None:
        """The Requirement gating one branch, and **no fallback between them**.

        This used to read `self.requires_alt or self.requires` for the
        ranged branch, so a dual-range row whose printed Requirement gates
        only the melee half -- "you must be wielding a light blade" -- also
        gated the half you throw, which the card does not say. Silently: the
        branch was simply never offered, indistinguishable from a row that
        does not have one.

        No row in the tree depended on the fallback. The seeker's six all
        carried a hand-written always-true predicate to defeat it, which is
        the tell that it was working against its authors rather than for
        them. A Requirement that really does gate both branches is written
        on both.
        """
        return self.requires_alt if branch else self.requires

    def action_of(self, branch: int = 0) -> ActionType:
        """What this branch costs to use.

        `action_alt or action` rather than bare `action_alt`, unlike
        `requires_of` above: a branch with no printed cost of its own costs
        what the card's action line says, where a branch with no printed
        Requirement genuinely has none. The two fields differ in what their
        absence means, which is why they read differently.
        """
        return (self.action_alt or self.action) if branch else self.action

    def body_of(self, branch: int = 0) -> Callable[[Any], None]:
        """Which body this branch runs.

        `body_alt or body` for branch 1, falling through for every row that
        prints no second mode -- the same shape `action_of` has, and for the
        same reason: a branch with no body of its own runs the card's.
        """
        return (self.body_alt or self.body) if branch else self.body

    def can_branch(self, world: World, actor: int, branch: int = 0) -> bool:
        """Is this branch open to this creature, given what it is holding?

        Two gates. The row's own Requirement for that branch, and the plain
        fact that you cannot fire without something to fire and cannot swing
        without something to swing -- which no printed line bothers to say
        and every one of them assumes.
        """
        from .components import Gear

        gate = self.requires_of(branch)
        if (gate is not None and not gate(world, actor)
                and not _requirement_waived(world, actor, self.ref)):
            # **A waiver for THIS row, if the creature carries one.** Three
            # printed lines say a Requirement is met by something its own
            # predicate will not accept -- `f2931` while bloodied, `f2933`
            # through the creature that triggered `p8278`, `f2338` with a
            # crossbow where the card demands a light blade -- and none of
            # them is a new gate. See `Powers.waived_requires`.
            #
            # Read **here** because this is the only place `requires_of` is
            # asked, and it already has the two arguments a waiver needs.
            #
            # Keyed on the ref, so it cannot widen into "requirements are
            # advisory": a waiver for `p9401` says nothing about any other
            # row, which is the property `usable`'s own waiver note argues
            # for in the opposite direction.
            return False
        if Keyword.WEAPON not in self.keywords:
            return True
        gear = world.get(actor, Gear)
        # Nothing carried means nothing to gate on. A monster's weapon
        # attack is its claws: the row carries `Keyword.WEAPON` and the
        # creature has no `Gear` to hold anything, and demanding one made
        # thirty-two perfectly good monster rows unusable.
        #
        # **An implement counts as nothing here**, and has to. A wizard
        # carrying no gear at all could always punch; give it the orb its
        # class page prints and the list stops being empty, the gate starts
        # being applied, and the punch it always had is refused -- an
        # implement being the one thing you cannot hit anybody with.
        if gear is None or not any(w.group != "implement" for w in gear.weapons):
            return True
        kind = self.reach_of(branch).kind
        # **A swing that NAMED its weapon is gated on THAT weapon**, not on
        # what happens to be in hand. `Cast.basic(with_=)` is the only
        # writer -- see `Gear.swinging` -- and this is the gate `f977`'s
        # clause needed: *"forgo the damage to make a ranged basic attack
        # with a heavy thrown weapon"*, where `basic.rba` declares
        # `Ranged(10)` and no `thrown_by_hand`, so the branch below asks
        # for `gear.ranged` and refuses every character the clause is
        # printed for -- each of them carrying a thrown *melee* weapon.
        #
        # Scoped as tightly as the override is: only a named weapon
        # reaches here, and a named one still has to be able to make the
        # kind of attack asked for. The throw count is checked for the
        # same reason the `thrown_by_hand` branch below checks it -- a
        # thrown weapon is spent when thrown, so the sixth throw of five
        # has nothing left to throw.
        named = (
            next((w for w in gear.weapons if w.ref == gear.swinging), None)
            if gear.swinging else None
        )
        if named is not None:
            if kind != "ranged":
                return True
            if named.thrown is not None:
                from .query import ready_to_throw

                return ready_to_throw(world, actor)
            return named.ranged is not None
        if kind == "ranged":
            # Unless it is thrown by hand, in which case a melee weapon is
            # exactly what it wants.
            # **And there has to be one left**, which is the same half the
            # load gate below carries and for the same reason: a thrown
            # weapon is spent when it is thrown, so the sixth throw of five
            # has nothing in the hand to throw. `ready_to_throw` answers
            # True for anything untracked, so this only ever refuses a
            # creature `chargen` stocked and that has thrown them all. #520.
            if self.thrown_by_hand:
                from .query import ready_to_throw

                return bool(gear.melee) and ready_to_throw(world, actor)
            if gear.ranged is None:
                # **"As long as it has something to throw OR shoot."**
                # The compendium's Basic Attack entry, verbatim, and this
                # branch only ever had the shooting half -- so a rogue
                # holding five throwing blades could not make a ranged
                # basic attack at all. `dsl._reach` has always disagreed
                # with it, substituting a thrown weapon's range for a
                # `Ranged weapon` row ("fired first, then thrown"), so
                # the engine computed a range for a branch this gate
                # would never open.
                #
                # **Opened only now because a throw finally costs
                # something.** `#838` built this, measured it and took it
                # back out: with the dagger free and infinite the policy
                # spammed the attack and played measurably worse at level
                # 10. `#520` is what fixed the premise --
                # `ammunition.hurl` spends a copy, `Gear.thrown_left`
                # holds the count, `THROWN = 5`, and `chargen` stocks
                # five per throwable -- so `ready_to_throw` refuses the
                # sixth. Camille's call on `#838`, 2026-11-23.
                from .query import ready_to_throw

                if gear.thrown is not None:
                    return ready_to_throw(world, actor)
                return False
            # **And it has to be loaded**, which is the half that makes the
            # load worth modelling at all. Three weapons print `load
            # minor`; firing one empties it and `actions` offers the
            # reload. A `load free` weapon and everything without a load
            # property answer True here always -- `ready_to_fire` carries
            # that, so this site does not have to remember it. #675, #725.
            from .query import ready_to_fire

            return ready_to_fire(world, actor, gear.ranged)
        if kind == "melee":
            return bool(gear.melee) or gear.barehanded(self.ref)
        return True

    def provokes_on(self, branch: int = 0, augment: int = 0) -> bool:
        """Does *this branch* leave an opening? The melee half does not."""
        if self.no_provoke:
            return False
        return self.reach_of(branch, augment).kind in PROVOKING_KINDS

    def label_of(self, branch: int = 0) -> str:
        """What to call this branch on the card. Empty for a single-branch row."""
        return "" if not self.reach.alt else self.reach_of(branch).kind

    @property
    def provokes(self) -> bool:
        """Does using this leave an opening for anyone standing next to you?

        The melee branch of a two-branch row does not, so a caller that
        knows which branch is in play should ask `provokes_on` instead.

        Ranged and area powers do; melee and close powers do not. Taking aim
        at something across the room is what turns your back on the creature
        already in your face, and a wizard who can stand next to a brute and
        fire into the far rank with impunity is a different game.

        Derived from the range line rather than declared per row, so nothing
        has to remember it. A power that says otherwise sets `no_provoke`.
        """
        if self.no_provoke:
            return False
        return self.reach.kind in PROVOKING_KINDS

    def hit_chance(
        self, world: World, actor: int, target: int, branch: int = 0, augment: int = 0,
        weapon: str = "", how: str = "", into: list[Share] | None = None,
    ) -> float | None:
        """Probability this power hits, or **None** when there is no attack line.

        `weapon` is the held one it would be shot or thrown with, by ref. `how` is
        "charge" or "opportunity" when it would be made as one. #2219. `into` is filled
        with what the situation adds and takes, a `Share` each.

        It used to return 0.5 for a row that declared none, described as an
        honest "no idea". It is not honest, because 0.5 is a *score*: the caller
        weighs it, and a row with nothing to hit was collecting `hit_chance` at
        3.0 and `expected_hits` at 4.0 for a total of +3.50 it had not earned.
        1,361 class rows have no attack line and do not attack -- mostly heals,
        buffs and zones -- and `expected_hits` sums over targets, so a buff on
        three allies took +1.5 rather than +0.5 and grew with the number of
        allies it helped.

        None instead, so a caller has to decide what no attack line means rather
        than being handed a middling number that competes. Same reasoning as
        `ratings.rating` returning None for an unrated option.

        Both `api/render.py` callers already guard on `attack is None` and are
        unaffected.
        """
        line = self.attack_of(branch, augment)
        if line is None:
            return None

        gear = world.get(actor, Gear) if weapon else None
        if gear is not None and gear.aiming != weapon:
            with gear.taking(weapon):
                return self.hit_chance(
                    world, actor, target, branch, augment, weapon, how, into)
        from combat_engine.engine.resolve import forecast_ctx, situational_attack

        row, flat = self, 0
        if self.swings:
            row, flat = swung(world, actor, self), line.plus
            line, branch, augment = row.attack_of(0) or line, 0, 0
        # The roll adds up the situation with the same call, so a mark, a prone
        # attacker and "+1 while you hold a staff" are in both. #2173.
        ctx = forecast_ctx(world, actor, target, row, line.vs, branch, augment, how)
        if row is not self:
            ctx |= {"granted_by": actor, "granted_via": self.ref}
        bonus = flat + line.bonus_for(world, actor, row.ref, branch) + situational_attack(
            world, actor, target, row.ref, ctx, ca=ctx["advantage"], charge=ctx["charge"],
            branch=branch, into=into)
        need = defence(world, target, line.vs, ctx) - bonus
        got = min(0.95, max(0.05, (21 - need) / 20))
        return 1 - (1 - got) ** 2 if attack_rolls_twice(world, actor, ctx) else got

    def __str__(self) -> str:
        return f"{self.ref} ({self.usage.value}, {self.action.value}, {self.reach})"


class _Rows(dict[str, Power]):
    """The declared rows, and how often that has changed.

    `changed` is what to keep a remembered answer about them under. The number of
    rows is not enough: one taken out and another put in leaves it the same.
    """

    changed = 0

    def __setitem__(self, ref: str, row: Power) -> None:
        self.changed += 1
        super().__setitem__(ref, row)

    def __delitem__(self, ref: str) -> None:
        self.changed += 1
        super().__delitem__(ref)

    def pop(self, *a: Any) -> Any:
        self.changed += 1
        return super().pop(*a)

    def update(self, *a: Any, **k: Any) -> None:
        self.changed += 1
        super().update(*a, **k)

    def clear(self) -> None:
        self.changed += 1
        super().clear()

    def _uncounted(self, *_: Any) -> Any:
        raise TypeError("set, pop or update a row instead: this would not be counted")

    setdefault = popitem = __ior__ = _uncounted


REGISTRY: _Rows = _Rows()

#: What a `todo=` element may look like. Either a dotted name --
#: `Keyword.RAGE`, `AttackResult.parity`, `c.deals` -- or any name with an
#: argument list, `enemy_within(n)`. Both forms are things a tool can go and
#: look for; a sentence is not, and 45 of `blocked.json`'s 46 entries were
#: sentences, which is why a quarter of that list went unchecked for weeks
#: while the summary read "0 ready".
_SYMBOL = re.compile(
    r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+\s*(?:\([^()]*\))?"
    r"|[A-Za-z_]\w*\s*\([^()]*\)"
    # **A compendium ref is a symbol too.** "This row is waiting on
    # another row" is a real and common state -- an item that grants a
    # named class power nobody has written yet -- and it is exactly as
    # checkable as a missing method: the tool looks in the registry
    # instead of on `Cast`. Without it such a row had no way to say what
    # it wanted, and two were left looking merely broken.
    # `rt:` is the same case as `cf:` and was left out of it: a racial
    # trait is a declared row like any other, and a feat riding on one
    # that is not written yet had no way to name what it waited for.
    #
    # **`x5_` is a disease**, and it is the third time this list has grown for
    # the same reason: a row waiting on something the database now holds had
    # no way to name it. Until `#389`'s table landed there was nothing behind
    # the ref, so the 47 rows that want one say `c.contract(ref)` -- naming
    # the *verb* and leaving the ref abstract, which is the only thing they
    # could do. With the table built the ref is nameable, and
    # `x5_\d+` is the shape the ETL mints.
    #
    # Deliberately narrow: `x\d+_\d+` in general would admit the 3,071 ritual
    # and deity tokens, which are **not** rows and would make a marker
    # unverifiable again -- the exact fault this pattern exists to prevent.
    r"|[pmifr]\d+[a-z]?\d*|(?:cf|rt):[\w-]+|x5_\d+"
)

#: What a `narrative=` element may look like -- `skill:thievery` or
#: `story:falling`. See `Power.narrative` for why this is a closed
#: vocabulary and not a symbol.
_NARRATIVE = re.compile(r"(?:skill|story):([a-z_]+)")

#: The **story-engine** narrative clauses, which are not skill
#: circumstances. `Power.narrative`'s own note provides for this -- *"a
#: new kind of narrative clause costs an edit here rather than a sentence
#: inline"* -- and this is the first one.
#:
#: Camille, asked on `#1520` whether the printed fall clause two rows
#: share should be marked, un-marked, or declined:
#:
#:     "treat these as having a climb speed in combat, and as a narrative
#:      function in the story engine.."
#:
#: So the clause is finished rather than declined, and its meaning lives
#: in the story engine rather than in a skill's circumstance. Closed for
#: `skill:`'s reason: prose, an invented word and a wishful verb all stay
#: refused at import.
STORY_CLAUSES = frozenset({
    # *"If you are not on a horizontal surface sufficient to bear your
    # weight at the end of your move, you fall"* -- `i3016x1` and
    # `p13061`. A grid square is a floor by construction and walking on
    # walls is a climb speed, so there is no square the grid calls
    # vertical and no moment this could fire. #1520.
    "falling",
})
#: A row's own ref, for `implemented_in=`. The shapes the tree actually
#: uses: a power, monster ability, item block, feat, class-feature leg or
#: racial trait. Checked rather than taken on trust so that a pointer at a
#: symbol or a sentence is refused where it is written, not discovered by
#: `lint.py` later. #553.
_REF = re.compile(r"(?:[pmif]\d+[a-z]?\d*[a-z]?\d*|cf:[\w-]+|rt:[\w:-]+)")

#: How much docstring counts as a reason. `out_of_combat` asks for one by
#: convention and gets one; `narrative=` is the easier field to reach for,
#: so it is asked for by the guard. A sentence clears this and a word does
#: not, which is the whole distinction being drawn.
_REASON = 40


def power(
    ref: str,
    *,
    level: int = 1,
    cls: str = "",
    usage: Usage = Usage.AT_WILL,
    action: ActionType = ActionType.STANDARD,
    reach: Range | None = None,
    target: Target = ONE_CREATURE,
    keywords: Iterable[Keyword] = (),
    attack: Attack | None = None,
    check: Check | None = None,
    damage: Damage | None = None,
    attack_alt: Attack | None = None,
    damage_alt: Damage | None = None,
    requires: Callable[[World, int], bool] | None = None,
    requires_text: str = "",
    charges: bool = False,
    moves_first: MovesFirst | None = None,
    is_charge: bool = False,
    thrown_by_hand: bool = False,
    basic: str = "",
    instead_of_basic: str | tuple[str, ...] = "",
    instead_on_leg: Mapping[str, str] | None = None,
    instead_against: Callable[[World, int, int], bool] | None = None,
    charge_run: Callable[[World, int], int] | None = None,
    charge_ac: Callable[[World, int], int] | None = None,
    charge_safe: Callable[[World, int], bool] | None = None,
    #: Which augment spends the two above hold for. See `Power.basic_at`:
    #: all nine rows printing either line are augmentable, so leaving this
    #: off is a declaration about every form. #1298.
    basic_at: tuple[int, ...] = (),
    #: Does the row's outcome turn on the roll's parity? See
    #: `Power.reads_parity` -- `p5845` is the only reader. #1302.
    reads_parity: bool = False,
    requires_alt: Callable[[World, int], bool] | None = None,
    action_alt: ActionType | None = None,
    by_ally_check: tuple[str, int] | None = None,
    effect_before: Callable[[Any], None] | None = None,
    body_alt: Callable[[Any], None] | None = None,
    resume: Callable[[Any], None] | None = None,
    trigger: str = "",
    on: Trigger | Sequence[Trigger] | None = None,
    recharge: int = 0,
    recharge_when: Trigger | Sequence[Trigger] | None = None,
    recharge_while: Callable[[World, int], bool] | None = None,
    uses: int = 1,
    day_uses: Ability | None = None,
    once_per_round: bool = False,
    once_per_turn: bool = False,
    group: str = "",
    no_provoke: bool = False,
    swings: str = "",
    despite_cannot_act: bool = False,
    centred_on: str = "",
    out_of_combat: bool = False,
    also_chosen: bool = False,
    summon: Summon | None = None,
    todo: Iterable[str] = (),
    dropped: Iterable[str] = (),
    narrative: Iterable[str] = (),
    obsolete: str = "",
    declined: str = "",
    declined_clause: Iterable[str] = (),
    defect: str = "",
    wants: str = "",
    implemented_in: Iterable[str] = (),
    proficiency: Iterable[str] = (),
    grace_doubled: Iterable[str] = (),
    swap: Swap | None = None,
    skill_powers: SkillPowers | None = None,
    power_choice: PowerChoice | None = None,
    asks: Iterable[str] = (),
    augments: Iterable[Augment] = (),
) -> Callable[[Body], Body]:
    """Declare one power or one monster ability.

    `ref` is the compendium id -- `p289`, or `m145a2` for a stat block's
    second ability. Never a name: the engine has no use for one, and the
    agent that wrote this function was never shown it.
    """
    # **A `Target.side` the pool has no entry for is refused here**, the
    # same bargain `c.bonus(once=)` struck in #544: an unrecognised key is
    # a typo, and the only question is whether it is reported at import or
    # raises in play. `candidates()` builds its pool as a dict literal and
    # subscripts it, so `Target("creature", 1)` -- a plausible spelling,
    # since a card's "one creature" is `ONE_CREATURE` and that is
    # `side="enemy"` -- got all the way to `KeyError: 'creature'` inside a
    # row the auditor was firing. Written by me, caught by `audit.py`
    # rather than by `lint.py`, which is one wide sweep too late.
    if target is not None and getattr(target, "side", "") not in _SIDES:
        raise ValueError(
            f"{ref}: target side {getattr(target, 'side', None)!r} is not one "
            f"of {sorted(_SIDES)}. A card's 'one creature' is `ONE_CREATURE`, "
            f"which is side='enemy'."
        )
    todo, dropped = tuple(todo), tuple(dropped)
    for want in (*todo, *dropped):
        if not _SYMBOL.fullmatch(want.strip()):
            raise ValueError(
                f"{ref}: todo={want!r} is prose. Name the symbol you wanted "
                f"-- c.deals(), query.speed(world, eid, ctx), Keyword.RAGE "
                f"-- so the tools can tell when it arrives."
            )
    if todo and out_of_combat:
        # One says "this row is finished and deliberately does nothing";
        # the other says "this row is unfinished". A row claiming both is
        # counted as fine by `audit.py`'s inert branch and never looked at
        # again, which is the exact hole the marker exists to close.
        raise ValueError(f"{ref}: out_of_combat and todo cannot both be set")
    if todo and dropped:
        # One says nothing here works, the other says the rest of it does.
        raise ValueError(f"{ref}: todo and dropped cannot both be set")
    if defect and (todo or dropped or obsolete or declined or out_of_combat):
        # `defect=` says no symbol will ever finish this row, because the
        # sentence it needs is not in the source. Every other marker promises
        # the opposite -- a symbol to wait for, a clause that plays, or a
        # deliberate retirement -- so a row claiming both tells the tools two
        # incompatible things and gets counted by whichever asks first.
        raise ValueError(
            f"{ref}: defect cannot be combined with todo, dropped, obsolete, declined "
            f"or out_of_combat -- it means no symbol can finish this row"
        )
    declined_clause = tuple(declined_clause)
    if declined_clause:
        # **It names a clause, so the clause has to be named.** Every entry
        # must also be in `todo=`/`dropped=`: the pair says "this is missing"
        # and "nobody is coming back for it", and an entry naming neither
        # would take a symbol out of `unfinished` that was never in it --
        # which reads as a row quietly declining work it never admitted to.
        stray = [w for w in declined_clause if w not in tuple(todo) + tuple(dropped)]
        if stray:
            raise ValueError(
                f"{ref}: declined_clause={stray!r} names no marked clause. "
                f"A declined clause is a dropped one nobody will finish, so "
                f"it must also appear in todo= or dropped= -- otherwise the "
                f"row subtracts work it never claimed."
            )
        if declined:
            # One refuses the whole row and the other says the row plays with
            # a clause nobody will write. A row claiming both is telling
            # `usable` to refuse it and `blocked.py` that it works.
            raise ValueError(
                f"{ref}: declined= and declined_clause= cannot both be set -- "
                f"the first refuses the whole row, the second says the row "
                f"plays and one of its clauses is a scope decision"
            )
    if wants and not (todo or dropped):
        # **`wants=` describes a *gap*, so it needs a gap to describe.** The
        # field is a sentence beside the symbol -- what the missing thing has
        # to do -- and the symbol lives in `todo=`/`dropped=`. On a finished
        # row there is nothing outstanding for it to be about, and a stray
        # one would be read by `blocked.py --group` as demand that does not
        # exist.
        #
        # Refused at import rather than linted, which is where every other
        # marker rule here lives and for the same reason: an invalid header
        # must not reach the registry at all. #549.
        raise ValueError(
            f"{ref}: wants= describes what a marker's symbol has to do, so it "
            f"needs todo= or dropped= to describe -- this row has neither"
        )
    implemented_in = tuple(implemented_in)
    if implemented_in:
        # **Finished, with the clause in another row.** Every other marker
        # says something incompatible: the two symbol lists promise a symbol
        # that will never arrive, the three refusals take the row out of play
        # *and out of every chargen draw* -- which would stop the feat being
        # dealt and so stop `c.feat()` in the implementing row ever answering
        # True -- and `narrative=`/`out_of_combat=` claim no combat meaning.
        # **`dropped=` is allowed beside it, and nothing else is.** The two
        # describe *different clauses* of the same row: "these clauses live
        # in those powers, and this symbol is still owed". 13 of the 30
        # rider-bearing feats are in exactly that state, and refusing the
        # combination -- which this did for an afternoon -- made #550's
        # migration one 58-row change that could not be staged, because a
        # power's exclusivity needs every feat naming it to be inline and a
        # feat's marker needs every power it names to be done.
        #
        # The first version reasoned from the markers' *names* rather than
        # from the fact that a row has several clauses, which is the same
        # mistake `c.race_option()` made at six times the scale.
        #
        # The other five stay refused and for unchanged reasons: `todo=`
        # says nothing here works, which contradicts a clause living
        # elsewhere; `narrative=` and `out_of_combat=` claim no combat
        # meaning; and `obsolete=`, `declined=` and `defect=` all refuse the
        # row, which would stop the feat being dealt and so stop the
        # `c.feat()` gate in the implementing power ever answering True.
        if todo or narrative or obsolete or declined or defect \
                or out_of_combat:
            raise ValueError(
                f"{ref}: implemented_in may be combined with dropped= and "
                f"nothing else -- it says this row's written clauses live in "
                f"{tuple(implemented_in)!r}, and the other markers each say "
                f"something incompatible with that"
            )
        for host in implemented_in:
            if not _REF.fullmatch(host.strip()):
                raise ValueError(
                    f"{ref}: implemented_in={host!r} is not a ref. Name the rows "
                    f"whose bodies carry this one's clauses, so the pair reads "
                    f"both ways and `lint.py` can check each clause is really "
                    f"there."
                )

    # **A gated `Check:` is validated at declaration, not at use.** `#1106`.
    # A misspelled skill would otherwise make the check unrollable and the
    # power silently inert -- `skills.check` of an unknown skill is a
    # modifier of nothing, which beats a low DC and so reads as a *pass*.
    # Refused here for the reason the marker gate refuses prose: so the
    # tools can tell.
    if check is not None:
        from combat_engine.dc import BANDS as _BANDS

        from .types import Ability as _Ability

        # **Exactly one of the three, refused at import rather than left to
        # the gate.** Two of them would make the gate choose which roll the
        # card meant, and none of them is a `Check` that cannot be rolled.
        named = [bool(check.skill), bool(check.ability), bool(check.skills)]
        if sum(named) != 1:
            raise ValueError(
                f"{ref}: a check names exactly one of skill=, ability= or "
                f"skills=; this names {sum(named)}. One roll, one source."
            )
        if check.ability:
            # By the ability's own name, which is what the card prints --
            # "Strength check (DC 20)".
            allowed = {a.value for a in _Ability} | {a.name.lower() for a in _Ability}
            if check.ability.lower() not in allowed:
                raise ValueError(
                    f"{ref}: check names ability {check.ability!r}, which is "
                    f"not one of {sorted(a.value for a in _Ability)}."
                )
        for one in (check.skills or ()):
            if one not in SKILLS:
                raise ValueError(
                    f"{ref}: check names {one!r} among skills=, which is not "
                    f"one of the {len(SKILLS)} skills."
                )
        if check.skill and check.skill not in SKILLS:
            raise ValueError(
                f"{ref}: check names {check.skill!r}, which is not one of "
                f"the {len(SKILLS)} skills. The printed line is "
                f"`Check: <skill> check (<band> DC)`."
            )
        if not check.dc and check.band not in _BANDS:
            raise ValueError(
                f"{ref}: check names band {check.band!r}, which is not one "
                f"of {', '.join(_BANDS)}. State a `dc=` instead when the "
                f"page prints a number rather than a band."
            )

    narrative = tuple(narrative)
    skills = []
    for clause in narrative:
        word = clause.strip()
        got = _NARRATIVE.fullmatch(word)
        known = (got is not None
                 and (got[1] in SKILLS if word.startswith("skill:")
                      else got[1] in STORY_CLAUSES))
        if not known:
            raise ValueError(
                f"{ref}: narrative={clause!r} is neither a skill nor a "
                f"story clause. An element is skill:<name> for one of the "
                f"{len(SKILLS)} skills -- skill:thievery -- naming the "
                f"skill whose circumstance has no combat meaning, or "
                f"story:<name> for one of "
                f"{sorted(STORY_CLAUSES)} where the meaning lives in the "
                f"story engine instead. Not a symbol: there is no symbol."
            )
        skills.append(got[1])
    if narrative and todo:
        # A `todo` row is refused in play, so it has no combat half for a
        # narrative clause to sit beside. Claiming both says the row both
        # does nothing and does the part that matters.
        raise ValueError(f"{ref}: todo and narrative cannot both be set")
    if narrative and out_of_combat:
        # The row is already declared narrative whole. Saying it again of
        # one clause draws a distinction against nothing, and a marker
        # that cannot be wrong is a marker nobody reads.
        raise ValueError(f"{ref}: out_of_combat and narrative cannot both be set")

    def wrap(body: Body) -> Body:
        if narrative:
            # The token says which skill, never why, and "why" is the only
            # part that can be checked by a person. `out_of_combat` asks
            # for this by convention; this field is the easier one to reach
            # for to make an awkward clause go away, so it is asked here.
            why = (body.__doc__ or "").strip()
            if len(why) < _REASON or not any(s in why.lower() for s in skills):
                raise ValueError(
                    f"{ref}: narrative= needs a docstring saying why the "
                    f"clause has no combat meaning, naming the skill or "
                    f"story clause ({', '.join(skills)}). A clause the "
                    f"engine is merely missing is dropped=, not narrative=."
                )
        if declined_clause:
            # **Whose call and when, in the row.** The same standard
            # `content/CLAUDE.md` sets for `declined=`, and for its reason:
            # the next reader's question is "can this be revisited" and
            # nothing else in the row answers it. A date is asked for
            # because a scope decision is the one marker that is *meant* to
            # outlive its symbol arriving -- without one, a reader cannot
            # tell a current decision from a stale one.
            why = (body.__doc__ or "").strip()
            if len(why) < _REASON or "202" not in why:
                raise ValueError(
                    f"{ref}: declined_clause= needs a docstring saying whose "
                    f"call it was and when -- a date, so a later reader can "
                    f"tell a live decision from a stale one. A clause the "
                    f"engine is merely missing is dropped= on its own."
                )
        if ref in REGISTRY:
            raise ValueError(f"{ref} declared twice")
        if centred_on and centred_on not in CENTRES:
            raise ValueError(
                f"{ref}: centred_on={centred_on!r} is a word no reader in"
                f" `dsl.use` looks for, so the row would aim exactly as it"
                f" does today and nothing would say so. One of"
                f" {sorted(CENTRES)}."
            )
        REGISTRY[ref] = Power(
            ref=ref,
            body=body,
            level=level,
            cls=cls,
            usage=usage,
            action=action,
            reach=reach or Melee(1),
            target=target,
            keywords=tuple(keywords),
            attack=attack,
            check=check,
            damage=damage,
            attack_alt=attack_alt,
            damage_alt=damage_alt,
            requires=requires,
            requires_text=requires_text,
        charges=charges or is_charge,
        is_charge=is_charge,
        thrown_by_hand=thrown_by_hand,
        basic=basic,
            instead_of_basic=instead_of_basic,
            instead_on_leg=dict(instead_on_leg or {}),
            instead_against=instead_against,
            moves_first=moves_first,
            charge_run=charge_run,
            charge_ac=charge_ac,
            charge_safe=charge_safe,
            basic_at=tuple(basic_at),
            reads_parity=reads_parity,
            requires_alt=requires_alt,
            action_alt=action_alt,
            by_ally_check=by_ally_check,
            effect_before=effect_before,
            body_alt=body_alt,
            resume=resume,
            trigger=trigger,
            on=on,
            recharge=recharge,
            recharge_when=recharge_when,
            recharge_while=recharge_while,
            uses=uses,
            day_uses=day_uses,
            once_per_round=once_per_round,
            once_per_turn=once_per_turn,
            group=group,
            no_provoke=no_provoke,
            swings=swings,
            despite_cannot_act=despite_cannot_act,
            centred_on=centred_on,
            out_of_combat=out_of_combat,
            also_chosen=also_chosen,
            summon=summon,
            todo=todo,
            dropped=dropped,
            narrative=narrative,
            obsolete=obsolete,
            declined=declined,
            declined_clause=declined_clause,
            defect=defect,
            wants=wants,
            implemented_in=implemented_in,
            proficiency=tuple(proficiency),
            grace_doubled=tuple(grace_doubled),
            swap=swap,
            skill_powers=skill_powers,
            power_choice=power_choice,
            asks=tuple(asks),
            augments=tuple(augments),
        )
        return body

    return wrap


def get(ref: str) -> Power | None:
    return REGISTRY.get(ref)


#: How a row's ref names the **compendium entry** it was printed in. One
#: entry is one page, and a page may print several rows:
#:
#: * `m1234a5` and `m1234c0a5` -- a stat block's abilities, so the entry is
#:   the creature. `m1234c0` is a conjuration printed inside an item's own
#:   page (#601) and is its own entry, which is why the `c<n>` is kept.
#: * `i601p1`, `i601x1` -- an item's Power and its Property. The unit of
#:   *work* is the block (`content/CLAUDE.md`), and the unit of **printing**
#:   is the item.
#: * `p123b` -- a second card printed inside another power's entry, 154 of
#:   them. The `b` is dropped, so the pair is one entry.
#:
#: Anything else -- `f959`, `cf:fighter-...`, `rt:r33-...`, `comp:...` -- is
#: its own entry and comes back unchanged. A feat pair is `f959`/`f960b`,
#: two *different* ids, so it is genuinely two entries and the convention
#: cannot be read off the ref.
_ENTRY = (
    re.compile(r"^(m\d+(?:c\d+)?)a\d+.*$"),
    re.compile(r"^(i\d+)[a-z]\d+[a-z]?$"),
    re.compile(r"^(p\d+)b$"),
)


def entry_of(ref: str) -> str:
    """The compendium entry a row was printed in. See `_ENTRY`."""
    for pattern in _ENTRY:
        hit = pattern.match(ref)
        if hit:
            return hit.group(1)
    return ref


def entry_defect(ref: str) -> str:
    """Why this row's whole **entry** is unfit to appear in the game.

    **Camille's rule, 2026-10-15, widened from the monster case:** *"the
    ENTIRE compendium entry should be dropped if any part of it is
    defective."*

    `defect=` already meant that for a stat block -- `loader.defective`
    derives it from the rows and `pick` stops offering the creature, because
    a monster fielded without the thing its card is about is wrong in every
    fight. The same argument holds for an item and for a power and nothing
    was doing it: a tome whose Power is defective was still dealt, still
    worn, and still paid out its Property, so a player held a working
    fraction of an object the compendium cannot describe.

    Derived from the rows and never listed again, for `loader.defective`'s
    reason: `defect=` on the row is the one place the fact lives, so a
    second list cannot go stale against it.

    Returns the offending row's reason prefixed with its ref, or `""`.

    **Indexed rather than walked.** `usable` is on the path of every
    power-use check, and a scan of 23,000 rows per call is not something to
    put there. `REGISTRY` is filled once at import and never afterwards, so
    the index is built on first ask; `_forget_defects` exists for the one
    caller that legitimately adds a row later, which is a plant test.
    """
    if _DEFECTS is None:
        _index_defects()
    assert _DEFECTS is not None
    return _DEFECTS.get(entry_of(ref), "")


#: Entry -> the first defective row in it and its reason. `None` until asked.
_DEFECTS: dict[str, str] | None = None


def _index_defects() -> None:
    """One pass over `REGISTRY`, keyed by entry. See `entry_defect`."""
    global _DEFECTS
    found: dict[str, str] = {}
    for row, p in sorted(REGISTRY.items()):
        if p.defect:
            found.setdefault(entry_of(row), f"{row}: {p.defect}")
    _DEFECTS = found


def _forget_defects() -> None:
    """Drop the index, for a test that declares a row after the first ask."""
    global _DEFECTS
    _DEFECTS = None


def declared() -> list[str]:
    return sorted(REGISTRY)


# --------------------------------------------------------------------------
# Working out what a power can be aimed at
# --------------------------------------------------------------------------


def area_of(
    world: World, actor: int, p: Power, origin: Square | None = None, branch: int = 0,
    augment: int = 0, source: frozenset[Square] | None = None, *,
    spare: bool = True,
) -> frozenset[Square]:
    """The squares a power covers, given where its origin was placed.

    Clipped to the board. A ranged 20 power on a board sixteen squares wide
    otherwise reports a reach that runs off the edge, and an interface that
    highlights what it is given lights up squares that are not there.

    **`branch` is resolved by `_aimed_shape`, not by `Power.reach_of`.** This
    read the header directly until #884, which made it answer for the printed
    aiming whatever aiming actually ran: an index past the printed ones
    *clamped* to the print, and an **optional** reshape was applied to the
    printed aiming -- the one thing `optional=` exists to prevent. The swap
    still lands below rather than inside the helper, because the
    `blast_size` stretch needs the unswapped `kind` first; that ordering is
    the reason this function does not come through `reach_of`'s door and it
    is unchanged.
    """
    r, swap = _aimed_shape(world, actor, p, branch, augment)
    # Every origin, unioned. One companion gives one origin and the same answer
    # as before; two give the area either of them could reach, which is what the
    # printed rule asks for on both of its sentences. See `origins`.
    # **`source` replaces the eyes, which is `#1127`.** A power coming out
    # of a terrain feature is centred on the feature, not on whoever
    # reached for it -- so the squares the shape is built from are its,
    # and `origins` (the actor plus any companion) is the default rather
    # than the only answer.
    if source is not None:
        mine = set(source)
    else:
        mine = set()
        for eye in origins(world, actor, r, p):
            mine |= squares(world, eye)
    stretch = _stretched(world, actor, r.kind,
                         {"power": p.ref, "range_kind": r.kind},
                         printed=r.size)
    # **Not applied to a melee or ranged range here**, because those go
    # through `_reach_of` below and it derives its own answer from the
    # weapon -- so a size raised here was read, overwritten and lost. See
    # `_reach_of`. The spread kinds have no such second opinion and take it
    # directly.
    if stretch and r.kind not in ("melee", "ranged"):
        r = replace(r, size=r.size + stretch)
    # **After the stretch, and it has the last word.** "Its area changed to
    # 1 square" is absolute, so a `blast_size` bonus standing at the same
    # moment is overridden rather than added to -- which is what the card
    # says and the opposite of what applying this first would do. No printed
    # pair of these is known; the order is stated so the answer is not an
    # accident of line order. #614.
    #
    # **Whichever reshape this branch names**, settled above: the replacing
    # one for a printed aiming, and for an index past the printed ones the
    # *particular* offered reshape that contributed that index. This line
    # used to ask `_reshaped` for the first match of either kind, so a
    # character holding an optional reshape had it imposed on the printed
    # aiming as well as offered beside it. #884.
    if swap is not None:
        r = swap(r)
    if r.kind in ("close_burst", "close_blast"):
        # **A close area is built from the creature's OWN footprint, not
        # from a mount's.** `query.squares` answers a rider the mount's
        # space, so that *"they can attack from any square on the horse"*
        # -- and Camille's ruling on `#1639` carries the exception in the
        # same breath: *"if they are using a close burst power, the area
        # does not become bigger."* A Medium rider's burst 1 is 9 squares
        # whether or not it is sitting on something Large.
        #
        # Only these two kinds. A melee or ranged reach is measured *from*
        # the space, which is the half the ruling's first sentence is
        # about, and an area burst is centred on a square rather than on
        # the caster at all.
        close = set()
        for eye in origins(world, actor, r, p) if source is None else ():
            close |= own_squares(world, eye)
        close = close or set(mine)
    if r.kind == "close_burst":
        out = world.grid.around(close, r.size)
    elif r.kind == "close_blast":
        aim = origin or next(iter(sorted(spread(close, 1) - close)))
        out = blast(close, r.size, aim) & world.grid.around(close, r.size)
    elif r.kind == "area_burst":
        out = world.grid.around({origin or next(iter(sorted(mine)))}, r.size)
    elif r.kind == "wall":
        # Everywhere the wall may be put, which is what an interface lights
        # up and what `c.wall` picks its run of squares out of.
        out = spread(mine, within_of(world, actor, r,
                                     {"power": p.ref, "range_kind": r.kind}))
    elif r.kind in ("melee", "ranged"):
        out = world.grid.around(mine, _reach_of(world, actor, r, p.ref, stretch=stretch))
    elif r.kind == "sight":
        return frozenset((x, y) for x in range(world.grid.width)
                         for y in range(world.grid.height))
    else:
        out = frozenset(mine)
    out = frozenset(sq for sq in out if world.grid.inside(sq))
    # **A hole punched in the area, which no reshape and no size bonus
    # could say.** Last, after the clip and after any reshape, because
    # the squares have to exist before one can be left out of them.
    allowed, adjacent = _spared(
        world, actor, {"power": p.ref, "range_kind": r.kind},
    )
    # **`spare=False` asks for the area BEFORE the hole**, which is what
    # `spared_count` diffs against. A parameter rather than a second code
    # path so the two answers cannot drift: the realised count is
    # `len(area_of(spare=False)) - len(area_of())`, both from here. `#1601`.
    if spare and allowed and r.kind in ("close_burst", "close_blast",
                                        "area_burst"):
        out = _without_spared(world, actor, out, allowed, adjacent, mine)
    return out


def _reach_of(
    world: World, actor: int, r: Range, ref: str = "", *,
    stretch: int | None = None,
) -> int:
    """How far this range actually carries.

    For a weapon range that is the **long** range, because a shot past
    the normal one is legal and merely takes the -2 that
    `resolve._long_range` charges. Capping the offer at the normal range
    made that penalty unreachable: the target was refused before it could
    be charged, so the whole of `_long_range` was dead code.

    **`stretch` is "the target's reach increases by 1", and it used to be
    thrown away here.** `area_of` computed it, added it to `r.size`, and
    then called this -- which answers a by-weapon range off the weapon and
    never looks at `r.size`. So the modifier was read, applied and
    discarded on the **common** path: 1,023 melee rows print "melee
    weapon" against 325 with a fixed number, and `mba` is on it too, so the
    melee basic attack ignored a reach bonus. #533.

    `None` means ask `_stretched` here. That is the default on purpose:
    `_within_reach`, `Cast.reach_of` and the three policy readers all call
    this without a stretch, and none of them applied one anywhere else --
    so the modifier reached the *area* a power offered and not the question
    "may I reach that creature". Computing it here is what makes those
    four agree with each other.
    """
    from .components import Gear

    gear = world.get(actor, Gear)
    if stretch is None:
        # **The weapon in hand goes into the context.** `c.as_ranged`'s
        # gate reads `range_kind` to enforce "melee", and one card narrows
        # further: `p2633` turns *"the next melee attack you make **with
        # that weapon**"* into a ranged one, which cannot be said without
        # knowing which weapon the swing is being measured for. `Gear` is
        # read on the line above for the reach itself, so this costs a key
        # rather than a lookup.
        held = (gear.main if gear is not None and not gear.barehanded(ref)
                else None)
        # Function-local: `resolve` imports this module, so a top-level
        # import here would close the cycle. The same dodge the four
        # engine->content call sites use.
        from .resolve import _implement_for

        stretch = _stretched(
            world, actor, r.kind,
            {
                "power": ref,
                "range_kind": r.kind,
                "weapon": getattr(held, "ref", ""),
                # **And the implement, which `weapon` cannot be.** `held`
                # is `gear.main` -- the main *weapon* -- so an implement
                # power measured here carried a key naming something it
                # was not cast through. `distant` (+2 range) and
                # `reaching` (+1 melee reach) are superior-implement
                # properties and both are read via `_stretched`. #1609.
                "implement": _implement_for(world, actor, ref),
            },
            # The printed number this row states, which is what a
            # proportional line doubles. The by-weapon branch below derives
            # its own reach and does not scale -- "double the range" is
            # printed on ranged and area rows, never on "Melee weapon".
            printed=r.long or r.size,
        )
    # **What the range itself adds**, fixed and by ability, folded into
    # `stretch` so it reaches **both** returns below. A reach increase means
    # the same thing to a fixed-number row and a by-weapon one, and six
    # augment overrides were silently discarded by being written as a
    # replacing `size` that the by-weapon branch never reads. See
    # `Range.grows`. #1315.
    #
    # Floored at the printed reach rather than allowed to shorten it: every
    # one of the five cards says *"increases by"*, so a Charisma of 8 adds
    # nothing instead of taking a square away.
    if r.grows or r.grows_by is not None:
        from .components import Stats
        from .types import modifier

        extra = r.grows
        if r.grows_by is not None:
            stats = world.get(actor, Stats)
            if stats is not None:
                extra += modifier(stats.score(r.grows_by))
        stretch += max(0, extra)
    if r.kind == "melee":
        if r.size >= SIGHT.size:
            # "Even if the target is outside your melee reach." `p13024`, #2388.
            return r.size
        # **A reach weapon reaches, which nothing here used to say.**
        # `Weapon.reach` was filled by the ETL, carried on the component and
        # read by no code in the engine, so a glaive was a reach-1 weapon in
        # play: 12 of 117 printed weapons have reach above 1 and every
        # character holding one was swinging short.
        #
        # **Only on a row that prints "Melee weapon."** A melee range is two
        # different things -- the weapon's reach, or a fixed number -- and both
        # arrive here as `Melee(1)`. `max(weapon, printed)` was the first attempt
        # and it over-extends the fixed ones: a "Melee touch" row would stretch
        # to two squares in a glaive's hand, which no printed line says. The
        # compendium knows which is which, 1,023 against 325, and
        # `scripts/reaches.py --emit` writes the set out.
        #
        # **Or the row says so itself**, which is what `r.by_weapon` is for and
        # what `mba` needs: the melee basic attack is declared in `engine/basic
        # .py` and has no compendium id, so it can never be in a set derived from
        # the compendium. Without this a glaive-wielder **threatened** two squares
        # and could not **choose** a basic attack at two -- `_threat` reads the
        # weapon and `candidates` read the printed 1. #294.
        if ref not in BY_WEAPON and not r.by_weapon:
            return r.size + stretch
        # **The weapon's reach plus what the card grants**, and neither `max` with
        # the printed size nor the weapon alone. Both of those were tried and both
        # were wrong, because the figure they needed had been thrown away upstream:
        # four of these rows print "Melee weapon +1 reach", the ETL kept only the
        # "melee weapon" half, and so the bonus could not be read from the row at
        # all. Fixed in the parser; `GIVES` is what it now records. One square
        # unarmed, which is what a fist reaches.
        held = getattr(gear, "main", None) if gear else None
        worn = getattr(held, "reach", None) if held else None
        return (worn or 1) + GIVES.get(ref, 0) + stretch
    if not r.by_weapon:
        return (r.long or r.size) + stretch
    # **The weapon's range, not the card's.** A row printing `Ranged weapon`
    # does not print a number, so the number the ETL wrote down is a stand-in
    # and must lose to the thing in hand. It used to be `max(weapon, printed)`,
    # which cannot be right in both directions and was wrong in both:
    #
    #   * a thrown weapon's range was not consulted at all, because `Gear.ranged`
    #     answers "can be fired" and a dagger cannot be -- so a javelin (10/20)
    #     reached only the 10 its card happened to carry, and 145 rows carrying
    #     20 would have let a dagger throw twice as far as a dagger goes;
    #   * and `max` floors every row at its stand-in, so a 3/6 trident in the
    #     hand of a row printing 20 still reached 20.
    #
    # Fired first, then thrown, because a character holding a bow *and* a dagger
    # is firing the bow -- the same precedence `Cast.w` uses to pick which dice
    # to roll. The printed size is what is left when the hand holds neither, and
    # there it is the only number there is.
    shot = getattr(gear, "ranged", None) if gear else None
    flies = getattr(shot, "ranged", None) if shot else None
    if flies is None:
        hurled = getattr(gear, "thrown", None) if gear else None
        flies = getattr(hurled, "thrown", None) if hurled else None
    return (flies[1] if flies else r.long or r.size) + stretch


#: The kinds of range that turn your back on somebody. One tuple, three
#: readers -- `Power.provokes`, `Power.provokes_on` and `provokes_for` below
#: -- where it used to be written out at each. A set spelled three times is
#: three chances to update two of them.
PROVOKING_KINDS = ("ranged", "area_burst", "wall")


def swung(world: World, actor: int, p: Power) -> Power:
    """The basic attack a `swings=` row makes, as this creature has it."""
    known = world.get(actor, Powers)
    if p.swings == "ranged":
        ref = (known.ranged if known else "") or "rba"
    else:
        ref = (known.basic if known else "") or "mba"
    return REGISTRY.get(ref, p)


def provokes_for(
    world: World, actor: int, p: Power, branch: int = 0, augment: int = 0
) -> bool:
    """Does **this creature's** use of this row leave an opening?

    `Power.provokes_on` is the printed line and takes no creature, so it
    cannot see a reshape. This is the same question asked where there is
    somebody to ask about, and it is a function rather than inline in `use`
    because the first version *was* inline -- which made it a second copy of
    `provokes_on`'s set, the drift fault this engine keeps paying for, and
    left `drivers.recast_range` asserting its own copy of the logic rather
    than the code that runs.

    A ranged power a feat lets you use as a melee attack must not turn your
    back on the brute in front of you. That is the whole of why the card is
    worth taking. #614.
    """
    return not p.no_provoke and reach_of(
        world, actor, p, branch, augment
    ).kind in PROVOKING_KINDS


def _opening(world: World, actor: int, ref: str, foe: int) -> OpportunityWindow:
    """The window that using `ref` opens for `foe`. Not announced here."""
    from .components import Gear as _Gear
    from .events import OpportunityWindow

    # `by` is the ranged power being used, so a card can tell this from a move. #880.
    window = OpportunityWindow(
        actor=foe, provoker=actor, why=f"{ref} is a ranged power"
    )
    window.by = ref  # ty: ignore[missing-attribute]
    # **And WHICH magic item was in hand**, which two rows ask for. A **set** of item
    # refs, because the engine has no notion of which implement a power went through:
    # the weapon of record is decided when the attack rolls, later than this. So it is
    # wider than print by one case, a character holding two (`i1949p1`, `i3085p2`).
    #
    # Attached rather than declared: `Event.wire` ships declared fields, and this class
    # is in committed fixtures.
    arms = world.get(actor, _Gear)
    window.through = frozenset(  # ty: ignore[missing-attribute]
        w.item for w in (arms.held if arms is not None else ()) if w.item
    )
    return window


def leaves_an_opening(
    world: World, actor: int, p: Power, branch: int = 0, augment: int = 0,
    foe: int | None = None,
) -> bool:
    """Would using this row here give `foe` a free attack? Asked before it is used. #2361.

    The range of `provokes_for`, less whatever `c.no_provoke` or `c.no_openings` calls
    off. Without a `foe` it is about anybody beside the actor who has an answer left, or
    somebody unknown if nobody is there.
    **It doesn't say `foe` is near enough or able**: that is the asker's to know.
    """
    if not provokes_for(world, actor, p, branch, augment):
        return False
    if foe is not None:
        who = [foe]
    else:
        from .query import can_answer
        from .query import squares as occupies

        near = world.grid.around(occupies(world, actor), 1)
        who = [f for f in enemies(world, actor) if occupies(world, f) & near]
        who = [f for f in who if can_answer(world, f)] if who else [0]
    return bool(not_refused(world, actor, p.ref, who))


def not_refused(world: World, actor: int, ref: str, foes: list[int]) -> list[int]:
    """Those of `foes` whose free attack at a shot with `ref` nothing calls off. #2350.

    `leaves_an_opening` without the range, for a caller who has asked `provokes_for`.
    """
    from .query import refusals

    said = refusals(world)
    if not said:
        return foes
    return [f for f in foes
            if not any(refuses(_opening(world, actor, ref, f)) for refuses in said)]


#: The `Range.kind` words that describe an **area**, as against a single
#: aimed attack. Multitarget by shape, whatever is standing on the board --
#: see `shape_of`, which is the only reader. `wall` is in it and is nine
#: rows; it was missing from `Range.kind`'s own comment, which is how a
#: first draft came to test for a word the corpus does not contain.
AREA_KINDS = frozenset({"close_burst", "close_blast", "area_burst", "wall"})


def shape_of(p: Power, branch: int = 0, augment: int = 0) -> tuple[str, ...]:
    """The printed shape of an attack: melee, multitarget, or both. `#1047`.

    One printed sentence needs this, verbatim from DMG2 p133, directly under
    the minion damage table `monster_math` reads:

        Artillery minions deal 25% less damage on multitarget and melee
        attacks.

    So it is the **third axis** of that table -- the other two, level and
    role, are properties of the creature, where this one is a property of
    the row being used. One cell has to answer differently for an artillery
    minion's melee swing and its ranged shot, which is why a third *value*
    keyed on role could not work.

    **Nothing new is recorded or measured.** `monster_math`'s own docstring
    said the rule was out of reach because *"nothing on this path carries
    whether the attack is melee or multitarget"*, which was true of that
    signature and false of the path: `reach_of` and `target_of` have
    answered both halves for as long as either existed, and `Cast.hit`
    already holds the `Power` because it has to read `damage_of(branch)`.
    This function is the derivation, in one place, so no caller has to
    re-decide what counts.

    **Melee** is `Range.kind`, and `branch` matters: a "Melee or Ranged
    weapon" row is melee on branch 0 and not on branch 1, and seventy-two
    PHB1 rows print exactly that. Asking the unbranched `reach` would
    discount every such row's ranged half.

    **Multitarget** is three separate printed things, and reading only one
    of them is the trap:

    * `Target.everyone` -- an area decides who is hit, so a burst with no
      count cap is still multitarget. **Measured: this is never the sole
      route.** Over every row and branch, 0 are multitarget by `everyone`
      alone, against 404 by `count` and 747 by shape -- every `everyone` row
      also has an area `kind`, which makes sense, since "the area decides"
      presupposes an area. Kept because a hand-built `Power` in a driver or
      a probe can set it without one, but **it is not load-bearing and a
      plant on it stays green**, so do not treat it as the test that proves
      this branch works;
    * `Target.count > 1` -- "two creatures", declared on the target line.
      404 rows are multitarget by this alone;
    * an **area or close shape** -- `AREA_KINDS`, which is histogrammed off
      the live corpus rather than read off a comment. A burst that happens
      to catch one creature
      on this board is still a multitarget attack, because the shape is what
      the printed word describes and not the head count. Deriving this from
      who is actually standing there would make the same row's damage move
      with the board, which is the kind of silent variance this component's
      own rules file warns about.

    A close burst is therefore multitarget **and** adjacent, which is why
    this returns a tuple rather than one word: the discount is the same
    either way, but a reader asking why a number moved gets the real answer
    rather than whichever test happened to run first.

    `personal` is neither, and a ranged single-target shot is neither --
    which is the whole point of the sentence it serves. An artillery minion
    is meant to be good at shooting and bad up close.
    """
    out: list[str] = []
    reach = p.reach_of(branch, augment)
    kind = reach.kind
    if kind == "melee":
        out.append("melee")
    aimed = p.target_of(augment)
    if (
        aimed.everyone
        or aimed.count > 1
        or kind in AREA_KINDS
    ):
        out.append("multitarget")
    return tuple(out)


def reach_of(
    world: World, actor: int, p: Power, branch: int = 0, augment: int = 0
) -> Range:
    """This row's range **for this creature**, reshape applied.

    `Power.reach_of` is the printed line: header data, one value fixed at
    import and shared by everybody who ever holds the row. Fifteen heroic
    rows print a per-character replacement of it -- a ranged power usable as
    a melee attack, a close blast offered as an area burst, a bow feat making
    a melee power ranged -- and a header cannot say that for one character
    only. #614.

    **This is `durations.keywords_of`'s shape, and that is not a coincidence
    -- it is the same problem.** That docstring records the trap and it is the
    whole reason this function exists rather than each site asking
    `_reshaped` for itself: *there were 22 sites reading the header, and a
    grant honoured at 21 is a modifier nothing consults at the 22nd.* So
    every reader that **has a world and an actor** must come through here.

    The ones that cannot are named, because a blind spot nobody has written
    down is indistinguishable from a bug:

    * `Power.provokes`, `Power.label_of` and `Range.branches` are header-only
      -- no world, no actor -- so they answer the printed line. `provokes_on`
      is the one a caller holding a world should prefer, and
      `Cast._would_provoke` already does.
    * `Power.usable_with` reads the kind to pick a weapon from `Gear`. It has
      a world, so it could come through here; it is left on the print
      deliberately, because a reshape changing which *weapon* a row demands
      is not a thing any of the fifteen cards says, and widening it would
      make a dagger feat refuse the dagger.

    **The five sites that used to read the header are routed through here,
    and the rule above is now true of `dsl.py`.** `#894` found them: three
    wrapped the print in `switched(...)`, which is *half* the resolution --
    it applies the state-switch and not the reshape -- and two read the
    `kind` straight off the print. Measured rather than argued, with a
    replacing reshape in force:

        p.reach_of(0)                 Area burst 1 within 10
        switched(p.reach_of(0))       Area burst 1 within 10
        reach_of(world, actor, ...)   Close burst 1

    So the `kind` itself moved, and the two sites branching on it --
    `_can_land`'s first and `_auto_targets` -- demanded an origin for a row
    that had become a close burst and needed none. `candidates` computed
    `aimed` the same wrong way. That is a live disagreement under any
    reshape, not a latent one, which is why this stopped being an
    enhancement.

    The sites are `candidates`, `_can_land` (both), `_within_reach` and
    `_auto_targets`. `_within_reach` is the one the **action menu** reads,
    so it is the site where a wrong answer is offered rather than merely
    computed -- and the reason this change owes a `winrate` reading and not
    only a plant.

    `_aimed_shape` is now the only reader of `Power.reach_of` in this module
    that holds a world, which is what makes the claim checkable: a sixth
    site would show up as a second one.

    `area_of` resolves its branch through `_aimed_shape` below, which is this
    function's first half factored out, and still applies the swap itself: it
    needs the unswapped `kind` first to decide whether a `blast_size` stretch
    applies at all, so the order there is stretch-then-swap and is documented
    on the spot. Before #884 it had a second copy of the resolution that read
    the header, and the two answered differently.
    """
    r, swap = _aimed_shape(world, actor, p, branch, augment)
    return swap(r) if swap is not None else r


def _aimed_shape(
    world: World, actor: int, p: Power, branch: int = 0, augment: int = 0
) -> tuple[Range, Callable[[Range], Range] | None]:
    """The shape a branch names for this creature, and the reshape owed it.

    **One door for branch resolution**, which is the whole of #884.
    `area_of` had its own copy reading `Power.reach_of` -- header data, which
    cannot know what this creature was offered -- so an index past the
    printed ones *clamped* to the print, and `Range.reach_of`'s clamp made
    that silent rather than loud. Two readings of one index, and the blind
    one was answering for all 456 `c.area()` call sites.

    Returned as a **pair** rather than a finished `Range` because the two
    callers need the swap at different moments: `reach_of` applies it at
    once, `area_of` must measure its stretch against the unswapped `kind`
    first. Handing back the callable is what lets them share the choice of
    *which* reshape without sharing the moment it lands.

    `switched` is applied on **every** path, including the extra index and
    the fallback. It was applied only to the printed branch, which this
    function's own argument says is wrong: a reshape replaces the line the
    creature is holding right now, so "close burst 2 (5 while bloodied)"
    has to be switched *before* the reshape sees it, whichever index asked.
    No row in the tree is both state-switched and reshaped, so this is
    inert today and correct rather than measured-as-different.
    """
    printed = p.branches
    if branch in printed:
        # **The state-switched size, before any reshape.** "Close burst 2 (5
        # while bloodied)" is the printed line for this creature right now,
        # and a reshape replaces *that* -- the card the feat is rewriting is
        # the one the creature is actually holding.
        r = switched(world, actor, p.reach_of(branch, augment))
        # A **replacing** reshape only. An optional one is reached through
        # its own index below, and applying it here as well would impose the
        # alternative on the printed aiming -- which is the whole thing
        # `optional=` exists to avoid.
        return r, _reshaped(world, actor,
                            {"power": p.ref, "range_kind": r.kind},
                            optional=False)

    # **An extra index**, contributed by an optional reshape in force for
    # this creature. Derived from the printed count rather than hard-coded:
    # a row with `reach.alt` already owns 0 and 1, so its first extra is 2.
    #
    # Applied to the row's **first** printed branch. Every one of the eleven
    # cards names one alternative to one printed shape; a card offering an
    # alternative to the *second* branch of a two-range row is not among
    # them, and inventing a rule for it here would be a second opinion about
    # what the pages say.
    base = switched(world, actor, p.reach_of(printed[0], augment))
    extras = _offered(world, actor, p)
    spot = branch - len(printed)
    if 0 <= spot < len(extras):
        return base, extras[spot]

    # A branch nothing offers. The print for branch 0, which is what every
    # caller that guessed an index got before any of this existed.
    #
    # **Still a clamp, and deliberately not a raise.** #884 asked for the
    # decision: `api.render` hands this an index chosen by the client, so
    # raising turns a crafted request into a 500, and `turns`/`policy` walk
    # `branches_for` in a loop where one bad index would stop a whole turn.
    # The honest guard is the one that already exists a layer up --
    # `can_branch_for` answers whether an aiming is open to this creature --
    # and the clamp is what a caller that did not ask gets.
    return base, None


def can_branch_for(world: World, actor: int, p: Power, branch: int = 0) -> bool:
    """Is this aiming open to this creature -- printed or contributed?

    `Power.can_branch` indexes the printed branches: `requires_of` is
    `requires_alt if branch else requires`, so handing it an extra index
    would read the *alternate* branch's Requirement on a row that has none
    and refuse an aiming the card allows.

    **An extra aiming carries the printed branch's Requirement**, because
    that is what the cards say. Every one of the eleven gates the *feat* --
    "when you are attacking with a greatbow and you have proficiency" --
    which is checked where the reshape is laid, not where it is aimed. The
    target row's own Requirement does not change because you chose the other
    shape. #614.
    """
    printed = p.branches
    return p.can_branch(world, actor, branch if branch in printed else printed[0])


def branches_for(world: World, actor: int, p: Power) -> tuple[int, ...]:
    """Which aimings **this creature** may choose between for this row.

    `Power.branches` is the printed line -- `(0, 1)` for a row printing two
    ranges, `(0,)` otherwise -- and header data cannot say that one character
    has a third option. Eleven heroic rows print exactly that: "you can
    **choose** to make it X **instead of** Y". #614.

    So each *optional* reshape in force adds an index past the printed ones,
    and `reach_of` resolves it. The printed aimings keep their indices and
    their shapes, which is the half that matters: a feat offering an
    alternative must not take the card's own shape away.

    **Every reader of `Power.branches` that has a creature must come through
    here**, for the reason `durations.keywords_of` records and `reach_of`
    repeats: a grant honoured at three sites and missed at the fourth is a
    modifier nothing consults. The four are `dsl.unusable`, `dsl.usable`,
    `dsl._within_reach` and `query.range_profile`.

    `Range.branches` itself stays header-only and is named as a blind spot on
    `reach_of`: it answers for the card, which is what the card asks.
    """
    return (*p.branches, *range(len(p.branches),
                                len(p.branches) + len(_offered(world, actor, p))))


def _offered(
    world: World, actor: int, p: Power
) -> tuple[Callable[[Range], Range], ...]:
    """Every *optional* reshape standing on `actor` for this row, in order.

    All of them, where `_reshaped` returns only the first. That difference is
    deliberate and is the one place the two semantics genuinely part: two
    cards both **replacing** one use is not a printed case and composing them
    would invent a rule, but two cards each **offering** an alternative is
    just a longer menu, and refusing the second would silently drop a feat
    the character has.

    Composing is still refused -- each extra applies to the printed shape,
    never to another extra's output.
    """
    out = []
    for eff in world.effects.of(actor):
        if eff.reshape is None or eff.suspended or not eff.reshape_optional:
            continue
        gate = eff.reshape_when
        r = p.reach_of(p.branches[0])
        if gate is not None and not gate(
            {"power": p.ref, "range_kind": r.kind}
        ):
            continue
        out.append(eff.reshape)
    return tuple(out)


def _spared(
    world: World, actor: int, ctx: dict[str, Any],
) -> tuple[int, bool]:
    """How many squares this creature may leave out of this area, and
    whether they have to be next to it.

    `_reshaped` beside this replaces the printed **shape** and
    `_stretched` grows its **size**; neither can punch a hole in one,
    because a `Range` is a kind and a size and the squares are worked out
    from it afterwards. That is `f3782`'s whole marker, in its own words.

    First match wins and the rest are ignored, the same way and for the
    same reason as `_reshaped`: no card prints two sparings over one use,
    and adding them would invent a rule no page states.

    **A read with no side effect**, which matters more here than it does
    for a reshape. `area_of` is a query -- the renderer calls it to
    highlight squares and `_aimings` calls it once per candidate origin
    -- so anything spent here would be spent drawing a preview.
    """
    for eff in world.effects.of(actor):
        if not eff.spared or eff.suspended:
            continue
        gate = eff.spared_when
        if gate is not None and not gate(ctx):
            continue
        return eff.spared, eff.spared_adjacent
    return 0, False


def _without_spared(
    world: World, actor: int, out: frozenset[Square], n: int,
    adjacent: bool, mine: set[Square],
) -> frozenset[Square]:
    """Drop up to `n` squares from an area, allies first.

    **Which squares is a POLICY decision and it is made here rather than
    asked**, because the two readers of `area_of` are a renderer and a
    targeting loop and neither has anybody to ask. Both printed cards
    exist to spare a friend caught in your own blast, so the candidates
    are squares holding the caster's allies -- nothing else is dropped,
    and an area with no ally in it is returned whole.

    **The caster's own squares are never candidates.** A close burst
    includes them, `candidates` already declines to aim a row at its own
    user where the target line says so, and dropping them here would
    change what the area *is* for every reader that draws it.

    Sorted, so the answer is the same on two calls with the same board --
    a renderer and the targeting pass must agree about which squares are
    lit, and a set's iteration order is not a promise.

    `adjacent` is `f3782`'s printed restriction: *"one square adjacent to
    you"*. Without it the feat spares any square in the burst, which is a
    wider card.
    """
    from .query import allies as _allies

    friends = set(_allies(world, actor))
    if not friends:
        return out
    near = spread(mine, 1) if adjacent else None
    spare = sorted(
        sq for sq in out
        if sq not in mine
        and (near is None or sq in near)
        and any(sq in squares(world, who) for who in friends)
    )
    return out - frozenset(spare[:n])


def _reshaped(
    world: World, actor: int, ctx: dict[str, Any], *, optional: bool | None = None
) -> Callable[[Range], Range] | None:
    """A standing replacement for this row's **shape**, if one is in force.

    `_stretched` beside this is the same arrangement one word smaller: it
    returns an `int` added to `r.size`, so it can grow a burst and can never
    make it a blast. Four of the six cards under #614 do exactly that, and
    the gap was never the reading -- it was that `Mod.value` is an integer.

    First match wins and the rest are ignored, deliberately. Two cards both
    reshaping one use is not a printed case, and *composing* them -- a blast
    to a burst and then that burst to a square -- would invent a rule no page
    states. The effects are walked in the order they were laid, so "first"
    means the earliest still standing.

    **A read, with no side effect.** `area_of` is a query: the renderer calls
    it to highlight squares and `_aimings` calls it once per candidate
    origin, so spending a one-shot here would burn it on a preview. A card
    reading "the next power you use" ends its own effect on the `PowerUsed`
    it was waiting for -- see `i2467p1`, which watches for its own
    qualifying use.
    """
    for eff in world.effects.of(actor):
        if eff.reshape is None or eff.suspended:
            continue
        # `optional=None` is "either", which is what `area_of` wants: it
        # draws the squares for the aiming actually in play, and by then the
        # branch has already selected which. `reach_of` passes `False`, so a
        # merely *offered* alternative never overwrites the printed shape.
        if optional is not None and eff.reshape_optional is not optional:
            continue
        gate = eff.reshape_when
        if gate is not None and not gate(ctx):
            continue
        return eff.reshape
    return None


def _wants_the_dead(p: Power, augment: int = 0) -> bool:
    """Does this row's printed target line name a dead creature?

    `Condition.DEAD` among the target's conditions, which is how `#399`
    made the dead targetable at all and what `candidates` already filters
    the pool by. Read through `target_of` so an augment that rewrites the
    target line is honoured, as every other read of it here is.

    Narrow on purpose: not "may a row touch a corpse" but "did this row
    ask for one", so a target that dies mid-resolution is still dropped
    for every row that did not.
    """
    from .types import Condition

    want = p.target_of(augment)
    return Condition.DEAD in (want.conditions or frozenset())


def target_of(
    world: World, actor: int, p: Power, augment: int = 0
) -> Target:
    """This row's target line **for this creature**, replacement applied.

    `Power.target_of` is the printed line; this is the per-creature door, the
    way `reach_of` is for the range. One mechanism writes it --
    `Cast.becomes_burst`, through `Effect.retarget` -- because a card that
    turns a single-target attack into an area says in the same sentence that
    each creature in the area is a target.

    **Read in `_auto_targets` and nowhere else, deliberately.** The other
    three readers of the printed line are `candidates` and `actions`, which
    offer and draw, and `Power.target_of`'s own caller inside `Power`. The
    widened line is strictly more permissive -- a bigger `count` and
    `everyone` -- so a site that keeps reading the print offers *fewer*
    targets than the card, never more, and `_stands_right` (the filter on an
    explicitly handed target) reads neither field. Pointing the offer path
    at this as well is a fair next step, and **it is needed by a row now**:
    `f3304` widens an offered minor action, so `c.extra_target` moves this
    door and the menu still shows the printed count. Tracked on `#1369`,
    which is where the live half of this went -- `#712` is closed, and a
    note deferring work to a closed issue reads exactly like one deferring
    it to open work.
    """
    printed = p.target_of(augment)
    for eff in world.effects.of(actor):
        if eff.retarget is None or eff.suspended:
            continue
        gate = eff.reshape_when
        if gate is not None and not gate(
            {"power": p.ref, "range_kind": p.reach_of(0, augment).kind}
        ):
            continue
        return eff.retarget
    return printed


def _stretched(
    world: World, actor: int, kind: str, ctx: dict[str, Any] | None = None,
    printed: int = 0,
) -> int:
    """How much longer than printed this creature's reach or range is.

    `Mods.total` was read for attack, damage, save, speed, forced, crit
    range and the defences, and for nothing about distance -- so "the
    target's reach increases by 1" and "add your Wisdom modifier to the
    range of your ranged powers" were stored and never consulted. Applied
    where the area is worked out, so the extra square decides what may be
    aimed at and not merely what a body may reach.

    Melee reads `"reach"` and a ranged line reads `"range"`. A blast or a
    burst reads `"blast_size"`: its size is the blast itself, so "increase
    the size of your blasts and bursts by 1" is that number and not the
    `within` an area burst may be placed at.

    **Two printed lines lengthen that `within`, and this docstring used to
    say none did.** `f1995` and `i2771x1` each state a range increase and
    then extend it to area powers in as many words, one with a worked
    example -- "an area burst 1 within 10 becomes an area burst 1 within
    12". They are a **third** kind, `"within"`, and not `"blast_size"`:
    laying their plus on the radius turns 9 squares into 49, which is a
    different and much stronger clause than print. Read through
    `within_of`, which is the one door all three placement readers use.
    #738.

    `ctx` carries the row being measured, so "the range of your **arcane**
    powers" is a gate on the modifier rather than a blanket stretch of
    everything the creature can throw.

    **`printed` is what a PROPORTIONAL line needs**, and it is why this
    takes a base it otherwise has no use for. *"You double the range of the
    triggering power"* (`p14125`) is not a number of squares -- a ranged 5
    becomes a ranged 10 and a ranged 20 becomes a ranged 40 -- so a `Mods`
    entry holding `+5` cannot say it. `c.multiply_range` lays the factor
    under a `"<key> times"` entry, read here, and the extra it is worth is
    `printed * (factor - 1)` added to whatever flat stretches apply.

    Folded in here rather than at the four call sites so a multiplier
    cannot apply at three of them -- the drift this function's own first
    paragraph is about. Callers that genuinely have no base to scale pass
    none, and a factor then changes nothing rather than guessing one.
    """

    mods = world.get(actor, Mods)
    if mods is None or not mods.items:
        return 0
    ctx = ctx or {}
    row = REGISTRY.get(ctx.get("power", ""))
    if row is not None and row.swings and kind == "area_burst":
        return 0  # Several shots at a square, and not an area power to widen.
    keys = {
        "melee": "reach",
        "ranged": "range",
        "close_burst": "blast_size",
        "close_blast": "blast_size",
        "area_burst": "blast_size",
        # **A wall's own term, not `blast_size`.** A wall's size is its
        # LENGTH where the three above are a radius, so one key serving
        # both would make "add 2 squares to a burst" and "add 2 squares
        # to a wall" the same modifier -- and `i526x1` prints them as
        # two things: *"the area of a zone **or a wall**"*. The call
        # site already applies whatever comes back to `Range.size` for
        # every kind but melee and ranged, so this entry is the whole
        # of what was missing. #1504.
        "wall": "wall_size",
        "within": "within",
    }
    key = keys.get(kind)
    if key is None:
        return 0
    extra = max(0, mods.total(key, ctx))
    # **A factor of 0 means "nobody laid one", not "multiply by nothing".**
    # `Mods.total` answers 0 for an absent key, and a row doubling a range
    # lays 2 -- so anything at or below 1 leaves the printed value alone.
    times = mods.total(f"{key} times", ctx)
    if times > 1 and printed > 0:
        extra += printed * (times - 1)
    return extra


def within_of(
    world: World, actor: int, r: Range, ctx: dict[str, Any] | None = None
) -> int:
    """How far from this creature an area line may be **placed**.

    `Range.within` plus whatever lengthens it. Three readers ask this
    question and before #738 all three read the field raw -- and one of
    them, `Cast.wall`, hand-rolled the `spread` as well. They have to agree
    or the longer range is offered and then refused one question later,
    which is the failure both waiting rows' notes describe from #533: a
    stretch that reached `area_of` and not the gate `actions.perform`
    re-asks was worth nothing.

    `aim_points` is the authority on whether a placement is legal -- it is
    what `actions.legal` offers from and what `use` refuses against -- so a
    stretch missing from it would light up a square the action then
    declined.
    """
    if r.by_weapon:
        return _reach_of(world, actor, Range("ranged", r.within, by_weapon=True),
                         (ctx or {}).get("power", ""))
    return max(0, r.within + _stretched(world, actor, "within", ctx,
                                        printed=r.within))


def _lenders(world: World, actor: int, r: Range,
             p: Power | None = None) -> list[int]:
    """Whose squares this actor may measure `r` from besides its own.

    The one place `c.cast_from`'s terms are read, so `measured_from` and
    `origins` cannot disagree about them -- they did read the proviso
    twice, in two copies that had already drifted apart once.

    Two words may ride on the relation's `via`, comma-joined:

        optional   the borrowed square is an ALTERNATIVE rather than a
                   replacement, so `origins` offers the actor's own too
        melee      a melee line may borrow as well
        kinds:a+b  the allowed set is EXACTLY these, replacing the three
                   below -- the only narrowing word among them
        companion  the borrow answers a line measured from a COMPANION,
                   and ONLY such a line

    **`melee` is a per-relation word and not a widening of the gate**, and
    that is the row's own reasoning rather than a choice made here:
    `p11769`'s stance says *"a square adjacent to you that is occupied by
    an enemy as the square of origin for your **weapon** attacks"*, where
    both rows already borrowing print *"your ranged and area attacks"*.
    Opening melee to every caller would make those two stronger than their
    cards.

    **`only` is a per-row restriction and wants `p`.** `p10265` prints
    *"your divine ranged or area **at-will or encounter** attacks"*, and
    this function is reached per **range kind**, not per row -- so without
    it every ranged or area attack the invoker makes borrows the origin
    while the hold lasts, which is **wider** than the card: a daily and a
    non-divine attack both get an origin the printed line withholds. That
    is the direction of error that earns a marker rather than being
    shrugged at.

    Written as `only:<word>[+<word>...]` among the `via` words, matched
    against the row's keywords and its usage, both lower-cased. A row that
    satisfies none of the words does not borrow. `p` absent means the
    caller could not say which row is being measured, and then an `only`
    borrow is **refused** rather than allowed -- failing closed, because
    the restriction exists to narrow and a borrow nobody can check is the
    wide reading.

    **`companion` is a filter in BOTH directions, which is the half a
    one-way reading gets wrong.** `i2927x1` prints *"when you use this
    weapon as an implement for a power that has a range of 'Melee
    spirit', you can choose to use your square as the origin"* -- so the
    borrow reaches a line `Range.from_` sends to the shaman's spirit,
    and reaches **nothing else**. A word that only opened the companion
    family would also have left the borrow answering every ordinary
    melee line the holder swings, which the card does not mention.

    So a borrow carrying `companion` is skipped on a line measured from
    the caster, and a borrow without it is skipped on a line measured
    from a companion. `melee` is still needed beside it, because the
    printed range *is* a melee one and the kind gate is a separate
    question from whose square it starts in.

    The rest of the proviso is unchanged: on the board, and in line of
    effect.
    """

    out: list[int] = []
    for lender in world.relations.targets(_Relation.CASTS_FROM, actor):
        words = set(
            world.relations.via(_Relation.CASTS_FROM, actor, lender).split(",")
        )
        allowed = ("ranged", "area_burst", "wall")
        if "melee" in words:
            allowed = (*allowed, "melee")
        # **A close blast is none of the three**, which is easy to miss
        # because "area" sounds like it covers it and `area_burst` is a
        # different kind. `i2339p1` prints "treat the affected creature as
        # the origin square of the blast" about a `close_blast`, so its
        # borrow was laid, stored and never consulted. Opened per caller,
        # like `melee`, so the rows printing "ranged and area" stay as
        # wide as their cards.
        if "blast" in words:
            allowed = (*allowed, "close_blast")
        # **And a close BURST is a sixth kind, missed for the same reason
        # the blast was.** `f1709b` prints *"you use `cf:artificer-f2`,
        # but your familiar is the origin square for the effect"*, and all
        # three cards that feature offers are Close burst 5 -- so the
        # borrow was laid, stored and never consulted, exactly as
        # `i2339p1`'s was before `blast` existed.
        #
        # Worth recording how long this hid: the row's marker read
        # `c.use_power(origin=)` for three re-pointings, and that forward
        # is inert here -- `dsl.use` honours an `origin` square only for
        # `area_burst` and `close_blast`, and `area_of` builds a
        # `close_burst` from `origins()` instead. Measured:
        # `candidates` for a close burst 5 answered `[caster]` both with
        # and without the square.
        #
        # Per caller like the other two, so the rows printing "ranged and
        # area" stay exactly as wide as their cards. #1450.
        if "burst" in words:
            allowed = (*allowed, "close_burst")
        # **`kinds:` NARROWS where every other word widens**, and that
        # asymmetry is the whole reason it exists. `melee` and `blast`
        # add a family to `ranged`, `area_burst` and `wall`, which is
        # right for cards printing *"your ranged and area attacks"* and
        # wrong for one that prints a family and no others: `i3085p2`
        # says *"the next sorcerer **close attack power** you use"*, and
        # an additive word would have left every ranged attack the
        # holder makes borrowing an origin the card never offers.
        # Measured on the first draft -- the sorcerer's ranged at-will
        # took the square and spent the one use the card gives.
        named = {
            k
            for w in words if w.startswith("kinds:")
            for k in w.split(":", 1)[1].split("+")
        }
        if named:
            allowed = tuple(named)
        if r.kind not in allowed:
            continue
        # The companion filter, both ways round: see the docstring.
        if ("companion" in words) != (r.from_ == "companion"):
            continue
        if not (world.get(lender, Position)
                and line_of_effect(world, actor, lender)):
            continue
        # **The distance proviso, which this check had none of.** A card
        # may bound the borrow -- `p10193` prints *"if the ally is within
        # 10 squares of you and you have line of effect to the ally"* --
        # and only the second half was ever asked, so a borrow reached as
        # far as sight does. Written as `within:<n>` among the `via` words;
        # absent means no limit, which is what every other caller prints.
        band = next(
            (int(w.split(":", 1)[1]) for w in words if w.startswith("within:")),
            0,
        )
        if band and _apart(world, actor, lender) > band:
            continue
        # **The named-row restriction.** `c.cast_from(rows=)`, written as
        # `rows:<ref>+<ref>`. Two cards move the origin for one row they
        # name, and `only:` below cannot pick one row out of the several
        # sharing its keywords and usage. Fails closed for the same reason
        # `only:` does: a borrow whose row cannot be named is the wide
        # reading, and the restriction exists to narrow.
        named = {
            ref
            for w in words if w.startswith("rows:")
            for ref in w.split(":", 1)[1].split("+")
        }
        if named and (p is None or p.ref not in named):
            continue
        # The per-row restriction. Fails closed when the caller could not
        # name the row: see the docstring.
        groups = [
            w.split(":", 1)[1].split("+") for w in words
            if w.startswith("only:")
        ]
        if groups:
            if p is None:
                continue
            said = {str(getattr(k, "value", k)).lower() for k in (p.keywords or ())}
            said.add(str(getattr(p.usage, "value", p.usage)).lower())
            # **And the row's class**, which is a third thing a printed
            # line narrows by and which neither of the other two can
            # stand in for: `i3085p2` says *"the next **sorcerer** close
            # attack power"*, and a sorcerer's close powers carry the
            # arcane keyword that every wizard power carries too.
            said.add(str(getattr(p.cls, "value", p.cls) or "").lower())
            # **Each group is an OR and the groups are an AND**, which is
            # the printed sentence's shape rather than a convenience:
            # `p10265` says "your **divine** ranged or area **at-will or
            # encounter** attacks", so a divine *daily* is excluded and so
            # is an arcane *encounter*. Folded into one set the keyword
            # alone would have admitted the daily -- measured, before this
            # was split.
            if any(not said & set(group) for group in groups):
                continue
        out.append(lender)
    return out


def _borrow_is_optional(world: World, actor: int, lenders: list[int]) -> bool:
    """Does any live borrow offer its square rather than impose it?"""
    from .types import Relation as _Relation

    return any(
        "optional" in world.relations.via(
            _Relation.CASTS_FROM, actor, lender,
        ).split(",")
        for lender in lenders
    )


def measured_from(world: World, actor: int, r: Range,
                  p: Power | None = None) -> int:
    """Whose square this range is taken from -- the caster, unless it says.

    "Melee spirit 1" is measured from the shaman's companion, and the row is
    refused or allowed on that distance long before the body runs. Falls
    back to the caster when the named thing is not on the board, so a shaman
    whose spirit has been dismissed is simply out of reach rather than
    throwing from inside `legal()`.
    """
    # A square lent by another creature -- `c.cast_from`. `_lenders`
    # holds the terms: which range kinds may borrow, whose line they
    # answer, and the proviso that the lender is on the board and in
    # sight.
    lent = _lenders(world, actor, r, p)
    if r.from_ != "companion":
        return lent[0] if lent else actor
    # **A companion line, and an OPTIONAL borrow does not take it over.**
    # `i2927x1` prints *"you **can choose** to use your square"*, so the
    # spirit stays the default and the caster's square is the second
    # entry `origins` offers. A plain borrow does replace it, which is
    # what "rather than" says on every other card using this.
    if lent and not _borrow_is_optional(world, actor, lent):
        return lent[0]
    from .components import Companion, Position

    for eid in world.having(Companion):
        # A companion that has been dismissed or killed keeps its component
        # for a moment but has no square, and measuring from it gave the
        # row an **empty area** -- so the page lit nothing up and the power
        # could not be aimed anywhere at all. Falling back to the caster
        # makes it merely out of reach, which is the honest answer.
        if (world.need(eid, Companion).owner == actor
                and world.get(eid, Position)):
            return eid
    # No spirit on the board. A borrow that named this family is then the
    # only square there is, and the caster's own is the last resort.
    return lent[0] if lent else actor


def origins(world: World, actor: int, r: Range,
            p: Power | None = None) -> list[int]:
    """Every square this range could be measured from, not just the first.

    The plural of `measured_from`, and the shaman's second spirit is why it
    exists. The printed rule is two sentences and they want different things:

    * "When you attack with a spirit power, you **choose** which spirit
      companion to use for the attack" -- so the menu has to offer whatever
      *either* spirit could reach, and the choice is made at use time;
    * "When an effect applies to creatures adjacent to your spirit companion,
      that effect applies to creatures adjacent to **both**" -- a union.

    Both come out of offering from every origin, which is what `area_of` and
    `candidates` do with this. **With one companion the list is one long and
    nothing changes**, which is every character that exists today: only `p3839`
    conjures a second.
    """
    if r.from_ != "companion":
        # **A borrowed origin the card offers as a *choice*.**
        # `c.cast_from(optional=True)` writes `"optional"` into the
        # relation's `via`, and a row printing *"you can use your space or
        # the shade's space as the origin of your attacks"* means both
        # squares are available per attack. Returning both is the whole of
        # it: every caller of this function already takes the best of the
        # list rather than the first, because the shaman's two spirits made
        # it do so.
        #
        # The plain `c.cast_from` is unchanged and still **replaces** the
        # origin, which is what "rather than from yourself" says.
        lent = _lenders(world, actor, r, p)
        if lent and _borrow_is_optional(world, actor, lent):
            return [actor, *lent]
        return [measured_from(world, actor, r, p)]
    from .components import Companion, Position

    mine = [
        eid
        for eid in world.having(Companion)
        if (world.need(eid, Companion).owner == actor
            and world.get(eid, Position))
    ]
    # **A borrow that named the companion family.** Optional, it is an
    # extra square beside every spirit -- *"you can choose to use your
    # square as the origin"*, which is a menu entry and not a move.
    # Plain, it replaces them, the same way it replaces the caster's own
    # square above.
    lent = _lenders(world, actor, r, p)
    if lent:
        if _borrow_is_optional(world, actor, lent):
            return [*mine, *lent] if mine else list(lent)
        return list(lent)
    return mine or [actor]


def roller(world: World, actor: int, by: str) -> int:
    """Whose numbers an attack line rolls -- the user's, unless it names one.

    The companion is found the way `measured_from` finds it, and falls back
    to the caster for the same reason: a ranger whose beast is dead rolls
    something rather than raising from inside a header.
    """
    if by != "companion":
        return actor
    from .components import Companion, Position

    for eid in world.having(Companion):
        if (world.need(eid, Companion).owner == actor
                and world.get(eid, Position)):
            return eid
    return actor


def aim_points(world: World, actor: int, p: Power, augment: int = 0,
               source: frozenset[Square] | None = None) -> list[Square]:
    """Every square this power can be pointed at.

    For a close blast these are the placement centres -- a blast 3 from a
    Medium creature gives the ring two squares out. For an area burst it is
    every square in range. Everything else aims at a creature rather than a
    square and gets an empty list.

    **`source` is where the power comes out of, which is not always its
    user.** `#1127`: a terrain feature's printed line is "close blast 3"
    emanating from the thing on the floor, and the placements belong to
    *its* square rather than the caster's. Default `None` means the actor,
    which is every other caller.

    The cached branch below keys on `mine`, so a different source is a
    different key by construction -- there is no staleness to invalidate,
    which is the one risk worth naming around this cache.
    """
    mine = source if source is not None else squares(world, actor)
    # The form being used, not the printed base: an augment that turns a
    # melee swing into an area burst has a `within` the base row has not
    # got, and asking the base here offered the burst nowhere to land.
    #
    # **Through `reach_of` and not `switched` alone**, which is the same
    # sentence one step further: `switched` applies a state-switched size and
    # `reach_of` is "the door for reshapes" in its own words, so asking
    # `switched` here saw a `c.reshape_area` that every other reader honoured.
    # Measured: a reshape turning a ranged line into an area burst gave
    # `reach_of` "Area burst 1 within 10" and `area_of` nine squares while
    # this returned **nothing at all** -- so `use` refused the placement one
    # question after the interface offered it, which is #533's failure and
    # #738's. #712.
    reach = reach_of(world, actor, p, 0, augment)
    if source is None:
        # "You can use your space or the double's space as the origin": a burst or a blast
        # may be laid from there too, and only ranged rows ever were. #2483.
        lent = origins(world, actor, reach, p)
        if lent != [actor]:
            return sorted({sq for one in lent for sq in aim_points(
                world, actor, p, augment, squares(world, one))})
    if reach.kind == "close_blast":
        return sorted(blast_placements(mine, reach.size))
    if reach.kind in ("area_burst", "wall"):
        far = within_of(world, actor, reach,
                        {"power": p.ref, "range_kind": reach.kind})
        # **`reach_of` and `within_of` still run every time.** They are where
        # every state-dependent answer is -- a reshape, a switched size, a
        # modifier that lengthens the `within` -- and the comment above is
        # the history of getting that wrong. Only the square enumeration
        # below is remembered, and its key holds everything it reads:
        # `mine`, `far`, the board's bounds (`inside`) and the blocking set
        # (`line_of_effect`). Nothing else enters the comprehension.
        grid = world.grid
        mine_key = frozenset(mine)
        key = (mine_key, far, grid.width, grid.height, frozenset(grid.blocking))
        hit = grid.aims.get(key)
        if hit is None:
            hit = tuple(sorted(
                sq
                for sq in spread(mine, far)
                # The near face of a wall counts as reached. Centred inside it, a
                # blast caught whoever was behind. #2319.
                if grid.inside(sq) and sq not in grid.blocking
                and any(grid.line_of_effect(src, sq) for src in mine)
            ))
            grid.aims[key] = hit
        # A fresh list, because callers get a mutable one today and
        # `actions.aimed` sorts and slices it. Handing out the cached tuple
        # would make one caller's edit the next caller's answer.
        if reach.minimum:
            near = spread(mine, reach.minimum - 1)
            return [sq for sq in hit if sq not in near]
        return list(hit)
    return []


def basic_form(world: World, actor: int, p: Power) -> int | None:
    """Which form of this row stands in for a basic attack, or None.

    `Power.basic_at` says which augment spends the row's `basic=` or
    `instead_of_basic=` declaration holds for, and this resolves that
    against what the creature can actually pay. `None` means the
    declaration is real and **unreachable right now** -- a battlemind out
    of power points cannot use its Augment 1 form as an opportunity
    attack, which is the printed restriction and not an implementation
    limit.

    The cheapest reachable form, because the scope is a list of the forms
    that carry the permission and spending more than the card asks for is
    nobody's intent. In practice every one of the nine rows names exactly
    one.

    An empty scope answers 0: the base form, which costs nothing and is
    what the great majority of rows mean. #1298.
    """
    if not p.basic_at:
        return 0
    can = affordable(world, actor, p)
    return next((n for n in sorted(p.basic_at) if n in can), None)


def basics_of(
    world: World, actor: int, window: str = "", augment: int = 0
) -> tuple[str, ...]:
    """Every ref that **is** a basic attack for this creature.

    The designated melee row (`Powers.basic`, which a monster points at one
    of its own abilities) and the ranged one, plus every row this creature
    knows whose header declares `basic=`. `window="ranged"` asks the ranged
    half alone and `"melee"` the melee half; the default asks both, which is
    what a "with basic attacks" modifier wants.

    **`Powers.instead` is deliberately absent.** A row swung *in place of* a
    basic attack is not one, so it must not pick up a basic-attack modifier
    -- that is the distinction #522 is about, and conflating them is the bug
    an implementation falls into. `drivers.counts_as_basic` asserts the
    negative half, which is the one that matters: a check asserting only
    that the designation works passes on an implementation that conflated
    the two.

    Scanned off `Powers.all` rather than read out of a second store, because
    the declaration is header data -- and a row the creature does not hold
    is not its basic attack however the card reads.

    **`augment` is which form is being asked about**, because six rows print
    *"you can use this power **unaugmented** as a ranged basic attack"* and
    the designation is the half that picks up modifiers. Default 0, which is
    the form every non-psionic row has and the only one those six name. See
    `Power.basic_at`.
    """

    known = world.get(actor, Powers)
    if known is None:
        return ()
    out: list[str] = []
    if window != "ranged":
        out.append(known.basic)
    if window != "melee":
        out.append(known.ranged)
    want = {"ranged"} if window == "ranged" else (
        {"melee"} if window == "melee" else {"melee", "ranged"}
    )
    for ref in known.all:
        p = get(ref)
        if p is None or p.basic not in want:
            continue
        # The declaration may be scoped to one form -- see `Power.basic_at`.
        if p.basic_at and augment not in p.basic_at:
            continue
        out.append(ref)
    return tuple(dict.fromkeys(r for r in out if r))


def _day_uses(world: World, actor: int, p: Power) -> int:
    """How often a day this creature may use a `day_uses` row. One it was lent is "once
    per day", which is all the feat that lends it says."""
    stats, powers = world.get(actor, Stats), world.get(actor, Powers)
    if p.day_uses is None or stats is None or (
            powers is not None and p.ref in powers.granted_by):
        return 1
    return max(1, stats.mod(p.day_uses))


def _stands_in(world: World, actor: int, p: Power, window: str) -> bool:
    """Does this row's own card let it stand in for a basic attack in this window?"""
    says = p.instead_of_basic
    windows = {w for w in ((says,) if isinstance(says, str) else says) if w}
    windows |= {w for w, leg in p.instead_on_leg.items() if on_build(world, actor, leg)}
    return window in windows or ("*" in windows and window != "ranged")


def standing_in(world: World, actor: int, p: Power) -> bool:
    """Is this row, right now, taking the place of an opportunity attack?

    "Instead of making the usual melee basic attack, you can use" a power that charges
    on its own card: it is made where you stand, at whoever provoked it. #2389.
    """
    window = world.provocation
    known = world.get(actor, Powers)
    return (window is not None and known is not None
            and getattr(window, "actor", None) == actor
            and p.ref in known.instead_of_basic("opportunity"))


def basic_options(world: World, actor: int, window: str, own: str = "") -> list[str]:
    """What may be swung where the game *grants* a basic attack.

    "You can use <this row> in place of a melee basic attack" is an
    option beside the ordinary swing and not a replacement for it, so
    the creature's own basic is always in the list. `c.as_basic` files
    the stand-ins; the three places that hand out a swing -- the charge
    menu, the opportunity window and a defender's punishment -- all ask
    here, so the two guards below are written once.

    **Ordered rather than sorted, because a headless run takes the
    first.** An at-will stand-in costs nothing and is the whole reason
    the card was taken, so it leads; the plain basic comes next; one
    that spends an encounter or a daily goes last, where nobody burns a
    daily on a riposte by default.
    """
    from .components import Powers

    known = world.get(actor, Powers)
    if known is None:
        return []
    # `own` is the caller's answer to "what is this creature's basic
    # attack": `c.basic` has already worked out the engine's fallbacks
    # and a PC's `Powers.ranged` is empty, so asking again here would
    # drop the bow out of its own list.
    own = own or (known.ranged if window == "ranged" else known.basic)
    free: list[str] = []
    costly: list[str] = []
    # **A row that counts as a basic attack is offered here too.** "Counts
    # as" implies the offer -- if a row *is* a ranged basic attack then it is
    # usable wherever one is handed out -- and the eleven rows printing that
    # line were in no store at all, so none of the 259 printed sites granting
    # a swing could reach them. A warlock whose ally granted a ranged basic
    # attack could not use its own at-will. #522.
    #
    # `basics_of` returns the designated row as well, which `own` above
    # already covers; the dedupe at the end is what keeps it from appearing
    # twice.
    # **At the form the row designates, not at the base.** `basics_of`
    # defaults to augment 0, which is right for the six rows printing
    # "unaugmented" and wrong for a scoped-elsewhere one; asking per row
    # keeps the two cases from needing different code here. #1298.
    half = "ranged" if window == "ranged" else "melee"
    designated = tuple(
        ref
        for ref in known.all
        if (row := get(ref)) is not None
        and row.basic == half
        and (spend := basic_form(world, actor, row)) is not None
        and ref in basics_of(world, actor, half, spend)
    )
    # **And the rows that declare the substitution in their own header.**
    # `Powers.instead` holds what somebody else *granted*; this is the row
    # whose card says it about itself, which a body cannot file in time --
    # it runs when the row is used, and the menu is built first. Scanned off
    # `Powers.all` for the reason `basics_of` gives: a row the creature does
    # not hold is not its stand-in however the card reads. #677.
    # **The empty declaration must not match the empty window**, and the
    # first version of this let it: `c.basic` asks with `window=""`, so
    # `"" in (window, "*")` was true of every row the creature knows and the
    # first at-will among them was swung in place of the basic attack.
    # `drivers.lent_basic` caught it -- "returned True; declared []" -- which
    # is a rule written for a different fault in the same function.
    # **And the scope, which is what makes the offer honest.** Eight of the
    # nine rows declaring either line name a single form -- six the base
    # ("unaugmented"), two the Augment 1 form -- so `basic_form` asks
    # whether the creature can reach the form that carries the permission.
    # `None` is a battlemind with no power points, whose card does not let
    # it stand in at all. #1298.
    declared = [
        ref
        for ref in known.all
        if (row := get(ref)) is not None
        and _stands_in(world, actor, row, window)
        and basic_form(world, actor, row) is not None
    ]
    for ref in dict.fromkeys(
        (*known.instead_of_basic(window), *declared, *designated)
    ):
        p = get(ref)
        # An associated-powers list names rows the character may not
        # possess, and `usable` is what says so -- along with refusing a
        # spent encounter power and an unfinished one.
        #
        # **Except where the card waives the spent half**, which is the
        # one thing a row cannot do for itself: *"even if you have
        # already used it this encounter"* is about whether the option
        # EXISTS, and a body handing the use back runs after the swing is
        # chosen. `spent_ok` waives the usage limits alone, so everything
        # else on that list still refuses. `c.as_basic(spent=True)`.
        #
        # **And a charge has its target already, at the far end of the run.** Asked for
        # somebody in reach, it was offered only to a creature with a foe beside it. #2382.
        if p is None or not usable(
            world, actor, p, spent_ok=ref in known.instead_when_spent,
            aimed=window == "charge" or (p.is_charge and window == "opportunity"),
        )[0]:
            continue
        (free if p.usage is Usage.AT_WILL else costly).append(ref)
    return list(dict.fromkeys([*free, *([own] if own else []), *costly]))


def arms_for(
    world: World, actor: int, p: Power, branch: int = 0, augment: int = 0,
) -> tuple[str, ...]:
    """The held weapons this attack may be made with, today's first. #2160.

    Asked of a ranged attack, and of a close one whose card says what to hold: "a
    crossbow, a light thrown weapon or a sling" is no short sword in the other hand.

    `("",)` where there is nothing to choose, which is nearly always. The row's
    Requirement is asked of each weapon with the others put away, because the weapon
    it names is the one the attack is made with. One that asks for something else,
    like two weapons, refuses them all that way and so is asked with both in hand.
    """
    from .components import Gear

    gear = world.get(actor, Gear)
    if (gear is None or len(gear.weapons) < 2 or gear.swinging
            or not p.is_attack_at(augment)):
        return ("",)
    held = gear.swingable
    if len(held) < 2 or Keyword.WEAPON not in keywords_of(world, actor, p):
        return ("",)
    kind = reach_of(world, actor, p, branch, augment).kind
    close = kind.startswith("close") and p.requires_of(branch) is not None
    if kind != "ranged" and not close:
        return ("",)
    arms = {w.ref: w for w in held if w.group != "implement"
            and (close or w.thrown or (w.ranged and not p.thrown_by_hand))}
    if len(arms) < 2:
        return ("",)
    with gear.taking(""):
        first = getattr(gear.main if close else gear.aimed, "ref", "")
    able, away = [], gear.stowed
    if close:
        # A Requirement that empty hands would meet says nothing about the weapon.
        gear.stowed = {w.ref for w in gear.weapons if not w.worn}
        try:
            close = not p.can_branch(world, actor, branch)
        finally:
            gear.stowed = away
        if not close:
            return ("",)
    for ref in arms:
        gear.stowed = {w.ref for w in gear.weapons if w.ref != ref and not w.worn}
        try:
            with gear.taking(ref):
                if p.can_branch(world, actor, branch):
                    able.append(ref)
        finally:
            gear.stowed = away
    if not able and not close:
        for ref in arms:
            with gear.taking(ref):
                if p.can_branch(world, actor, branch):
                    able.append(ref)
    if not able or able == [first]:
        return ("",)
    return tuple(sorted(able, key=lambda ref: ref != first))


def _arm_taken(
    world: World, actor: int, p: Power, targets: list[int] | None, branch: int,
    augment: int, **how: Any,
) -> str:
    """Which weapon, for a ranged attack that nobody chose off the menu."""
    from .components import Gear

    arms = arms_for(world, actor, p, branch, augment)
    if len(arms) > 1 and targets:
        gear, near = world.need(actor, Gear), []
        for ref in arms:
            with gear.taking(ref):
                if any(_within_reach(world, actor, p, t, branch, augment, **how)
                       for t in targets):
                    near.append(ref)
        arms = tuple(near) or arms
    return arms[0] if len(arms) < 2 else world.decide(
        actor, "weapon", list(arms), p.ref)


def candidates(
    world: World, actor: int, p: Power, origin: Square | None = None, branch: int = 0,
    augment: int = 0, source: frozenset[Square] | None = None,
) -> list[int]:
    """Everyone this power could legally be aimed at right now.

    An area power is checked at both ends. The **origin** has to be somewhere
    the power could be put: within its range, on the board, and with line of
    effect from the caster. Then each target needs line of effect **from the
    origin square**, not from the caster -- a burst thrown round a corner
    catches what is round the corner with it, not what the caster can see.

    Leaving the origin unchecked meant an "area burst 1 within 10" could be
    centred twenty squares away and still hit, which is a rule the printed
    range line states outright.
    """
    # **The printed line, deliberately, and `#1369` asked the question
    # this answers.** `_aiming_branch` was re-pointed at the per-creature
    # door and this was the other printed-line reader on the offer path --
    # and pointing it as well is a change no plant can redden today.
    # `retarget` has exactly two writers: `Cast.becomes_burst` lays
    # `EACH_ENEMY` and `Cast.extra_target` lays `replace(printed,
    # count=...)`. This function reads `side`, `count`, `objects` and
    # `loose`; `count` only in the `self`-with-no-target guard below. So
    # the widening changes nothing it looks at, and `becomes_burst`
    # applies to a basic attack whose `side` is already `enemy`.
    #
    # Reverting it rather than shipping it unexercised: the day a
    # `retarget` moves `side` or `objects`, this is the line to change,
    # and a rule that reddens for it is what should carry it in.
    aim = p.target_of(augment)
    if aim.side == "self" and aim.count == 0:
        return []
    if aim.side == "self":
        return [actor]
    pool = _pool_for(world, actor, aim.side, aim)
    if aim.objects and aim.side != "object":
        # **"One creature or object": the two pools, unioned here.** In the
        # pool and not in `_stands_right`, for the reason `any_of`'s note
        # gives -- the predicate has never had a notion of a side and this
        # does not give it one. `loose=` is passed the same way the
        # `"object"` entry above passes it, so "unattended" narrows the
        # scenery half; it already passes creatures untouched in the
        # predicate, which is what lets one field serve both halves.
        #: **Deduplicated, and that is not tidiness.** A *destructible*
        #: object carries `Health` and a `Position`, so `query.creatures`
        #: already holds it and the `"any"` pool already offered it -- only
        #: an indestructible one is missing, which is `Scenery`'s own
        #: documented common case ("a statue nobody can break"). Measured:
        #: with `side="any"` a 20hp crate is in the pool and a 0hp statue
        #: is not. So the union overlaps, and left as a plain concatenation
        #: an `everyone=True` row would land on the same crate twice.
        #:
        #: **`loose=` here is for symmetry with the `"object"` entry above,
        #: not because it is observable through `candidates`.** That entry's
        #: note says the pool decides *which scenery exists* and the
        #: predicate decides whether one handed in is allowed -- and
        #: `aim.loose` is in the relational guard below, so `_stands_right`
        #: runs and rejects a fastened object either way. Dropping it here
        #: reds nothing, which was planted and confirmed. It stays because
        #: building a pool you immediately filter is the shape the sibling
        #: line already rejected, and because the explicit-target arm reads
        #: the pool rather than the menu.
        already = set(pool)
        pool = [*pool, *(e for e in scenery(world, "object", loose=aim.loose)
                         if e not in already)]
    if p.attack is not None and not aim.everyone and aim.side in ("enemy", "any", "other"):
        # A hero may pick a trap that can be broken. Last, so nobody gets one by default,
        # and never as one of "each creature". #2076.
        from .traps import breakable

        pool = [*pool, *breakable(world, actor)]
    # **`holding` and `max_size` used to be filtered here and nowhere else**,
    # which made them the exact disagreement `_stands_right` exists to
    # prevent: 24 rows refused an oversized creature on the menu and struck
    # one handed in explicitly by another row's `c.command`. Moved into the
    # predicate and named in the guard list below. #658.
    if (
        aim.relation is not None
        or aim.grants_ca
        or aim.flanked
        or aim.conditions
        or aim.conditions_without
        or aim.can_act is not None
        or aim.kinds
        or aim.kinds_without
        or aim.living
        or aim.ongoing
        or aim.ongoing_types
        or aim.bloodied is not None
        # **A new `Target` field must be named here as well as tested in
        # `_stands_right`**, or the offer path skips it in silence. This
        # guard is a hand-kept list of "is any relational field set", so
        # adding one to the predicate alone leaves the explicit-target arm
        # honouring it and `candidates()` not -- which is #381's
        # disagreement arriving one field at a time. `ident` was written
        # that way and the driver caught it on its first run.
        or aim.ident
        or aim.kind_or_ident
        or aim.hit_by_me_this_turn
        or aim.missed_by_me_this_turn
        or aim.affected_by
        # Named here as well as tested in `_stands_right`, which this guard's
        # own comment demands: a target field tested in the predicate and
        # missing from this list leaves the explicit-target arm honouring it
        # and the offered menu silently not.
        or aim.day_locked_by
        or aim.only_grabbed
        or aim.nearest
        or aim.uncursed
        or aim.holding
        or aim.carrying
        or aim.max_size is not None
        or aim.max_size_relative is not None
        # Named here as well as tested in the predicate, which this guard's
        # own comment demands and `#1307` paid for learning: two fields
        # tested and not named left one row honouring them and another
        # silently not. #1319.
        or aim.min_size is not None
        or aim.loose
        # **The guard's own warning, paid.** `max_weight` and `liftable`
        # were tested in the predicate and not named here, so `p11273`
        # honoured its 400lb cap -- it carries `loose=True`, which is on
        # this list -- and `p11358` offered a 600lb statue as liftable,
        # because `liftable=True` was the only clause on its target line
        # and nothing switched the predicate on. Caught by the driver on
        # its first run, which is what this comment says happens. #1307.
        or aim.max_weight
        or aim.liftable
        or aim.any_of
        or aim.on_the_ground is not None
        or aim.surface
        or aim.sheltered_from
        or aim.fits is not None
    ):
        pool = [c for c in pool if _stands_right(world, actor, aim, c, p.ref)]

    # **Through the one door, not off the header.** A replacing reshape
    # changes the `kind` -- `i2467p1` turns an area into a single square --
    # so the print says "area burst" while this creature is holding a
    # close burst, and `aimed` came out True for a row that needs no
    # origin at all. #894.
    if p.is_charge and not standing_in(world, actor, p):
        from .charge import chargeable

        return [c for c in chargeable(world, actor, pool) if targetable(world, c)]

    reach = reach_of(world, actor, p, branch, augment)
    aimed = origin is not None and reach.kind in ("area_burst", "close_blast")
    if aimed and origin not in aim_points(world, actor, p, augment, source):
        return []

    area = area_of(world, actor, p, origin, branch, augment, source)
    # **A row asking for a corpse must have the corpse in its pool.**
    # `targetable` is "alive, or scenery" -- it already carves out scenery so
    # that "one Medium or smaller object" can be aimed at, and a target line
    # naming `Condition.DEAD` needs the same exception for the same reason.
    # Without it `Condition.DEAD` is a condition nothing can ever be filtered
    # on: `_die` applies it correctly and the pool drops the body first. #399.
    if Condition.DEAD in aim.conditions:
        from .query import is_

        def can_aim(c: int) -> bool:
            return targetable(world, c) or is_(world, c, Condition.DEAD)
    else:

        def can_aim(c: int) -> bool:
            return targetable(world, c)
    if reach.kind == "area_burst" and origin is not None:
        return [
            c
            for c in pool
            if can_aim(c)
            and squares(world, c) & area
            and any(world.grid.line_of_effect(origin, sq) for sq in squares(world, c))
            and (c == actor or not cut_off(world, actor, c))
        ]
    # Line of effect is traced from whatever the range was measured from, so
    # a spirit round the corner reaches what *it* can see rather than what
    # its shaman can.
    eyes = origins(world, actor, reach, p)
    # **"Can be behind blocking terrain or otherwise out of line of
    # effect"**, which two printed items say in as many words -- `i3146p1`
    # and `i660x1`. Read once here rather than inside `line_of_effect`,
    # because that function is also what traps, lenders and the renderer
    # ask, and none of those is what either card waives.
    from .components import Mods

    # **Asked per candidate, because one of the two cards is conditional on
    # the target.** `i3146p1` waives it outright; `i660x1` waives it only
    # "while you have line of effect to a square adjacent to an enemy", so
    # the gate needs to know which enemy.
    #
    # The existence check is a scan of `Mods.items` rather than a
    # `total()`, and that is the whole of what keeps this off the hot path:
    # `total` evaluates every gate, and this runs inside the targeting
    # filter. Nobody carries the key, so the scan answers False once and
    # the per-candidate call never happens.
    mine = world.get(actor, Mods)
    waived = mine is not None and any(
        m.what == "ignore_line_of_effect" for m in mine.items
    )

    # **Whom this creature is COMPELLED to attack**, if anything compels
    # it. `#1390`, and Camille's ruling is that this is a rules change
    # rather than advice to the AI:
    #
    # > *"limit the action space to only the valid targets and then bar
    # > any powers that don't meet that criteria"*
    #
    # Computed **once** per call rather than per candidate, like `said`
    # below, and behind the same existence scan `waived` uses -- a prefix
    # test over labels that are not there on any ordinary board, so the
    # distance measurements never happen. `compelled_targets` carries the
    # cost argument.
    #
    # **`None` and an empty set are different answers**, which is why
    # this is not a falsy test. `None` is "nothing compels this
    # creature"; empty is "compelled, and no legal target exists", so
    # every attack is barred. Collapsing them would let a compelled
    # creature with nobody in reach attack freely -- the opposite of the
    # ruling.
    compelled = compelled_targets(world, actor) if p.attack is not None else None

    def uncompelled(aim: int) -> bool:
        """Is `aim` legal for a creature compelled to attack somebody?

        **Only an ATTACK is compelled**, which is why the call above is
        gated on `p.attack is not None` rather than asked of every power.
        The printed sentences all say *attack* -- *"he must attack the
        nearest foe"*, *"the target attacks the nearest creature"* -- and
        a creature driven mad is not thereby stopped from drinking a
        potion or healing an ally. Narrowing every power would have
        refused those too, silently, and a utility that offers nobody
        looks exactly like a utility with no legal target.
        """
        return compelled is None or aim in compelled

    def unblocked(aim: int) -> bool:
        return bool(waived and mine is not None and mine.total(
            "ignore_line_of_effect", {"attacker": actor, "target": aim}) > 0)

    # **"The enemy cannot ... be the target of teleportation powers."**
    # `c.forbid(keyword=)` is the other half of that sentence and takes
    # *rows away from the creature it sits on*, so it cannot refuse
    # somebody else's power that names this one. This is that half:
    # a creature may hold `no_target:<keyword>` and is then not offered
    # to a row carrying it.
    #
    # Computed **once** rather than per candidate: `keywords_of` walks
    # the caster's granted keywords, and this function is on the
    # targeting hot path. An empty set is the ordinary case and costs a
    # set build.
    said = {
        str(getattr(k, "value", k)).lower()
        for k in keywords_of(world, actor, p)
    }

    def refuses(aim: int) -> bool:
        theirs = world.get(aim, Mods)
        if theirs is None or not said:
            return False
        return any(
            theirs.total(f"no_target:{word}", {"attacker": actor}) > 0
            for word in said
        )

    # "It cannot attack you": the blow would be called off, so it is not offered. #2746.
    kept_off = [e.bars for e in world.effects.of(actor)
                if e.bars is not None and not e.suspended] if p.attack is not None else []

    # **A creature the caster counts as nearer than it is.** The area is
    # a set of squares and a halving is a fact about a *pair*, so it
    # cannot be folded into the shape -- `area_of` has no target. Only a
    # melee or a ranged line has a reach to shorten; a burst's size is
    # not a distance to a creature, and `_within_reach` returns True for
    # every other kind for the same reason.
    nearer: set[int] = set()
    shape = reach_of(world, actor, p, branch, augment)
    if shape.kind in ("melee", "ranged"):
        reach = _reach_of(world, actor, shape, p.ref)
        nearer = {
            c for c in pool
            if c != actor and _apparent(world, actor, c, p.ref, shape.kind) <= reach
        }
    after = reached_after(world, actor, p, pool, branch, augment)

    return [
        c
        for c in pool
        if can_aim(c)
        and uncompelled(c)
        and not refuses(c)
        and not any(bars(c) for bars in kept_off)
        and (c in after
             or ((squares(world, c) & area or c in nearer)
                 and (shape.kind != "sight" or _within_reach(world, actor, p, c, branch))
                 and (unblocked(c)
                      or any(line_of_effect(world, eye, c) for eye in eyes))))
    ]


def _size_of(world: World, eid: int) -> Size:
    from .components import Position

    pos = world.get(eid, Position)
    return pos.size if pos is not None else Size.MEDIUM


def unmet_requirement(world: World, actor: int, p: Power) -> bool:
    """Is this row refused *because of its Requirement line* specifically?

    Asked instead of matching on the words of `usable`'s reason, which is
    the printed sentence whenever the row has one.
    """
    return not any(
        can_branch_for(world, actor, p, b) for b in branches_for(world, actor, p)
    )


def affordable(world: World, actor: int, p: Power) -> tuple[int, ...]:
    """Which forms of this row the creature can pay for, cheapest first.

    `(0,)` for every row that prints no Augment line, which is all but a
    handful -- so nothing non-psionic gains an entry in the action menu.
    """
    if not p.augments:
        return (0,)
    from .components import Powers as _Powers

    # **A row this creature may not augment is offered unaugmented and
    # nothing else.** `f2731` prints *"and you cannot augment it"*, and
    # this is the reader that decides what is offered -- see the
    # docstring above.
    #
    # **One read site, not two, and a plant is what settled that.** A
    # second refusal was written into `dsl.usable` so a row asking for
    # `augment=n` by hand would be refused as well -- and deleting it
    # reddened nothing, because `usable` already ends with
    # `if augment not in affordable(...)`. So the bar reaches a direct
    # ask through this function, and the extra branch was a second lock
    # on a door the first already holds: dead bookkeeping no plant can
    # redden. #1527.
    _barred = world.get(actor, _Powers)
    if _barred is not None and p.ref in _barred.no_augment:
        return (0,)
    from .components import PowerPoints

    pool = world.get(actor, PowerPoints)
    # **`temporary` counts, and leaving it out made `i1793p1` useless.**
    # That card grants a power point "until the end of your next turn"
    # and says it may be spent *only* to augment an attack power -- so an
    # augment is the one thing it is for. `PowerPoints.spend` takes
    # expiring points first, but this is the reader that decides which
    # augments are **offered**, so a point the menu cannot see cannot be
    # spent at all. The grant shipped before this did, and the row was
    # written against a point it could not use.
    # **An earmarked expiring point counts only for what it is for.**
    # `i1793p1`'s is *"only to augment a psionic attack power"*, and this
    # is the reader that decides which augments are **offered** -- so
    # counting it toward a utility augment would offer one the spend
    # then cannot pay for, and `PowerPoints.spend` would quietly reach
    # into the pool instead. `Power.attack is not None` is the printed
    # half the tag is matched against.
    spare = 0
    if pool is not None:
        want = "attack" if p.attack is not None else "utility"
        spare = (
            pool.temporary
            if not pool.temporary_for or pool.temporary_for == want
            else 0
        )
    have = (pool.points + spare) if pool is not None else 0
    return tuple(n for n in p.augment_costs if n <= have)



@cache
def augmentable(ref: str) -> bool:
    """Can this row be augmented with power points? `#1161`.

    **Not a header question, which is the whole reason this exists.**
    Measured over the declared corpus: **78** at-will attack rows are
    augmentable and only **22** say so in `augments=`. The other 56 say
    it inside the body, by calling `content.powers.augment.augment` --
    because a row whose augment only changes a number can offer the
    choice where the number is spent rather than declaring a variant.

    Three cards swap *an augmentable at-will* for another class's, so
    neither half of the exchange can be chosen without this, and all
    three sat refused in play naming it.

    **Read off the source with an `ast` walk**, which is
    `chargen._does_more_than_damage`'s technique and for its reasons:
    `#1093` records what a substring split got wrong -- the docstring
    counts as text so prose decided the answer, only the first call on a
    line was seen, and a call split across lines was missed. A parse has
    none of the three.

    Matched on the **call** and not on an import, so a module importing
    `augment` without using it is not counted, and matched by name rather
    than by resolving the function, so the helper's own module does not
    have to be imported here.

    Cached, because it parses a function's source: 78 answers over a
    corpus of 6,059 at-will attack rows, asked once per swap.

    The honest limit is the one `_does_more_than_damage` states: a row
    augmenting by calling some *other* helper that calls `augment` is
    invisible here. None does today -- the 78 split exactly two ways.
    """
    p = REGISTRY.get(ref)
    if p is None:
        return False
    if p.augments:
        return True
    if p.body is None:
        return False
    import ast
    import inspect
    import textwrap

    try:
        tree = ast.parse(textwrap.dedent(inspect.getsource(p.body)))
    except (OSError, SyntaxError, TypeError):
        return False
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            named = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
            if named == "augment":
                return True
    return False

def keywords_of(world: Any, actor: int | None, p: Any) -> frozenset[Keyword]:
    """Every keyword a row carries **for this creature**.

    The declared tuple plus whatever a feat granted. Read this, never
    `Power.keywords` directly: a row's keywords are header data -- one
    tuple, fixed at import, shared by everybody who ever holds the row --
    and 12 feats print "your <row> is considered an arcane attack power" or
    "gains the reliable keyword", which a header cannot say for one
    character only.

    **There were 22 sites reading the header** across `cast`, `dsl`,
    `resolve`, `triggers`, `durations`, `api/render` and `policy`. A grant
    honoured at 21 of them is a modifier nothing consults at the 22nd,
    which is this component's commonest bug, so they all come through here.

    `p` may be None -- a basic attack has no declared row -- and an actor
    with no `Powers` answers the header, which is every monster.
    """

    if p is None:
        return frozenset()
    declared = frozenset(p.keywords)
    known = world.get(actor, Powers) if actor is not None else None
    if known is None:
        return declared
    # **Two reserved keys say "every row" and "every attack row".**
    # `f1538` prints *"every attack you make gains the fear keyword"*,
    # which is about the creature and not about a named row -- and the
    # store is keyed by ref, so without these the sentence had nowhere to
    # live. `Powers.granted_keywords` documents the contract; a ref can
    # never collide with them because every ref starts with a letter.
    everything = known.granted_keywords.get("*", frozenset())
    on_attacks = (
        known.granted_keywords.get("*attack", frozenset())
        if p.attack is not None else frozenset()
    )
    return (declared | known.granted_keywords.get(p.ref, frozenset())
            | everything | on_attacks)


#: A block ref sitting on its item -- `i3309p1` -> `i3309`. The same
#: pattern `api.wire.item_of` uses, kept here rather than imported because
#: nothing in the package may import `api/`.
_BLOCK_ON_ITEM = re.compile(r"^(i\d+)[px]\d+$")


def _consumables_held(world: World, actor: int, ref: str) -> int:
    """How many copies of this block's item the creature is carrying.

    0 when the ref is not a block, when there is no `Gear`, or when the
    item is not carried -- all three of which mean "this is not a
    consumable budget" and leave the printed allowance alone. `#1238`.
    """
    from .components import Gear

    found = _BLOCK_ON_ITEM.match(ref)
    if not found:
        return 0
    gear = world.get(actor, Gear)
    if gear is None:
        return 0
    return list(gear.carried).count(found.group(1))

def turn_window(world: Any) -> object:
    """The initiative slot being played, as a key. `#1713`.

    **The same value `Cast.payment_window(per_turn=True)` returns**,
    because both are one line over `components.turn_window` -- they must
    agree or a row would be marked in one window and tested in another,
    and one implementation is how that is guaranteed rather than
    asserted. This wrapper exists because `usable` and `use` want it
    where there is no `Cast` at all.

    The round alone cannot name a turn: a solo with two turns in one
    round owns two slots. Neither can the actor, for the same reason.
    Falls back to the round outside an encounter, which is the only
    honest answer when there is no initiative to index.
    """
    from .components import turn_window as _window

    return _window(world, per_turn=True)



def usable(
    world: World, actor: int, p: Power, *, dying: bool = False, spent_ok: bool = False,
    augment: int = 0, aimed: bool = False, borrowed: bool = False,
    board: bool = False, ignoring: Condition | None = None,
) -> tuple[bool, str]:
    """Can this power be used, and if not, why not?

    The reason is returned rather than logged, because the interface shows it
    on the greyed-out card and a player who cannot see why is playing blind.

    `spent_ok` waives the usage limits alone. "The target repeats the attack"
    is not the target using the power again -- it is one use happening twice
    -- so an encounter attack that has just been spent would otherwise refuse
    the very repeat the card is printed to cause.
    """

    # **An unfinished row is refused outright**, and this is the whole
    # safety of letting one be written at all. A `todo` row is still in
    # `REGISTRY`, so without this it is offered, chosen, and plays whatever
    # fraction of its card got written -- which is worse than the absence
    # it replaced, because a wrong result is harder to see than a missing
    # one. Refused here, it is exactly as inert as being absent was, and it
    # says what it is waiting for.
    if p.obsolete:
        return False, "superseded by a rules change"
    if p.declined:
        # **Deliberately not built.** Refused for `obsolete=`'s reason and
        # not `todo=`'s: nothing is coming, so there is nothing to wait for,
        # and offering a fraction of it would be worse than the absence.
        return False, "not being built"
    if p.defect or entry_defect(p.ref):
        # **The compendium is missing what this row would be written from.**
        # Refused rather than offered half-written, for the reason above: a
        # wrong result is harder to see than a missing one. #360.
        #
        # **`entry_defect` as well as `p.defect`, which is Camille's rule of
        # 2026-10-15**: the entire entry is dropped if any part of it is
        # defective. It already worked that way for a stat block, through
        # `loader.defective`; an item whose Power was defective was still
        # dealt and still paid out its Property, so a player held a working
        # fraction of an object the compendium cannot describe. #600.
        return False, "the compendium is missing what this row needs"
    if p.todo:
        return False, "not finished yet"

    # `dying` is for the one row shape that answers its own downfall: a
    # death throe fires *because* the creature has dropped, so refusing it
    # for not being able to act refuses it for the very reason it exists.
    # A declared no-action row is the same exemption one step further out. It
    # is not an action, and at least one of them is printed *specifically* to
    # be used while stunned -- "Trigger: you start your turn stunned, dazed,
    # or unconscious" -- so the can-act gate refused it for the only
    # situation it exists for. A trait with no trigger keeps the gate: that
    # one is armed at the start of the fight, and nothing should re-arm it on
    # a creature that cannot move.
    # At that start it is armed whatever state the creature is in, short of dead. #2739.
    no_action = p.action is ActionType.NONE and (
        bool(p.triggers) or (world.arming == actor and not is_(world, actor, Condition.DEAD)))
    # **`ignoring` is one named condition the gate looks past**, for the
    # printed line that says so: `p14468` grants an attack *"even if the
    # target is dominated or stunned"*. `query.can_act` has taken the
    # argument all along and nothing could pass it from a row, which is
    # the narrower gap that row's marker named -- "the gate is reachable
    # and the door is not".
    # **And a row whose own card says it works while you cannot act.**
    # *"If you are inside a creature that has swallowed you, and you
    # release the seed"* -- `i3578p1`, where being swallowed is
    # `Condition.REMOVED` and so `cannot_act`, which refused the one row
    # the sentence is about. Header data rather than a laid allowance,
    # because nothing has to grant it: the card is its own permission.
    # `Powers.acts_despite` is the other half of `#1473` and names a
    # COST somebody granted you, which is a different sentence.
    if (not dying and not no_action and not p.despite_cannot_act
            and not can_act(world, actor, ignoring=ignoring)):
        return False, "cannot act"
    # **The stance you are already in.** A stance ends whatever you were
    # in and starts itself, so re-taking the same one is a no-op that
    # costs a minor -- and nothing refused it, because the policy has no
    # notion of a stance at all. Given a fighter who could reach one, it
    # thrashed: eighty-three swaps in a single fight and one row used
    # eighty-four times, which turned a twelve-round win into a
    # thirty-round stalemate. The bug predates the two-handed weapon that
    # exposed it; no fighter the tree dealt could take those rows before.
    if Keyword.STANCE in keywords_of(world, actor, p):
        standing = world.effects.stance_of(actor)
        if standing is not None and standing.label == p.ref:
            return False, "already in this stance"

    powers = world.get(actor, Powers)
    # "Even if you have used it": asked again by whoever answers the window, and by `use`.
    spent_ok = spent_ok or (powers is not None and p.ref in powers.instead_when_spent
                            and standing_in(world, actor, p))
    if powers is not None:
        # **`board` is the board's own power, which nobody knows.** A
        # terrain power belongs to a region rather than to a creature --
        # "any creature adjacent to it can use it" -- so it is in no
        # `Powers.all` and this gate refused every one of the 24 printed
        # rows. #980.
        #
        # It exempts **this gate only**, deliberately. Everything below --
        # the prohibitions, the barred keywords, the usage bans -- is about
        # what the *user* may do and applies in full: a creature barred from
        # fire powers may not shove a brazier over either. The single-use
        # limit is not here at all, because it is a property of the feature:
        # `Zone.power_uses`, decremented by `perform`.
        if p.ref not in powers.all and not board:
            return False, "not known"
        # **"Can only make a melee basic attack."** Checked before the
        # `forbidden` list below because it is the same kind of answer and
        # the narrower one: a creature under this may reach exactly the rows
        # named, and only where the row is an attack at all.
        # **"Cannot make opportunity attacks or immediate action
        # attacks."** The immediate half, asked here because it needs the
        # row: `query.can_react` is handed a creature and an `ActionType`,
        # so it cannot tell an immediate interrupt that attacks from one
        # that heals, and `c.no_immediate` without the narrowing takes both
        # away. `p12340` and `f2029` print it.
        #
        # The opportunity half is not here -- it is a cancelled
        # `OpportunityWindow`, which a dozen content sites already do.
        if (
            p.attack is not None
            and p.action in (ActionType.IMMEDIATE_INTERRUPT,
                             ActionType.IMMEDIATE_REACTION)
            and (held := world.get(actor, Mods)) is not None
            and bool(held.items)
            and held.total("no_immediate_attacks", {}) > 0
        ):
            return False, "cannot make immediate action attacks"
        # *"A swallowed creature can make only melee or close attacks"*: m2237a2. A row
        # with a melee form keeps it. #2388.
        if (
            (p.attack is not None or p.target_of(augment).side in ("enemy", "other"))
            and (held := world.get(actor, Mods)) is not None
            and bool(held.items)
            and held.total("near_only", {}) > 0
            and all(reach_of(world, actor, p, b).kind in ("ranged", "area_burst", "wall", "sight")
                    for b in p.branches)
        ):
            return False, "can make only melee or close attacks"
        if (powers.only_attacks and p.attack is not None
                and p.ref not in powers.only_attacks):
            return False, "it can only attack with another power"
        # **A repeat of a use-limited grant is let past, and nothing else
        # is.** `spent_out` is the subset of `forbidden` that is there
        # because a `grant_row(uses=)` allowance ran out, which is a spend
        # rather than a prohibition -- and `spent_ok` is exactly
        # `grant_attack(reentrant=True)`, whose docstring already promised
        # "the in-flight guard **and the usage limit** both have to stand
        # aside". They did not: this gate refused unconditionally, two
        # gates before the `spent_ok` one below, so a granted use-limited
        # row could never be repeated. `i2002p1` fired on 4 of 8 attempts
        # and did nothing on every one. #820.
        if p.ref in powers.forbidden and not (
                spent_ok and p.ref in powers.spent_out):
            return False, "cannot be used right now"
        # **Two keyword prohibitions, and they point opposite ways.** Read
        # through `keywords_of` rather than `p.keywords`, for #483's reason:
        # a feat can grant a keyword to one character's copy of a row, and a
        # refusal reading the header would ignore the grant.
        if powers.forbidden_keywords or powers.required_keywords:
            mine = keywords_of(world, actor, p)
            barred = mine & powers.forbidden_keywords
            if barred:
                return False, f"cannot use {sorted(barred)[0].value} powers"
            # The printed rule, read off the page rather than quoted from
            # memory -- this comment used to say "weapon or implement attack
            # powers", which is a different and narrower sentence than the
            # one that governs:
            #
            #   > "While you are in beast form, you can't use **attack,
            #   > utility, or feat powers** that lack the beast form
            #   > keyword, **although you can sustain such powers.**"
            #
            # The sustain exception is the half most easily dropped, and
            # dropping it cancels every zone and stance the character had
            # running when it changed shape -- so a row already standing is
            # exempt.
            #
            # **And a trait is not a power you "use".** `action is NONE`
            # means a row armed when the fight starts and never chosen --
            # `_powers` skips exactly these, with the same reading in its
            # own comment ("a trait; armed at the start of the fight, never
            # chosen"). The printed sentence bars three kinds of power one
            # *uses*; a static benefit is none of them.
            #
            # Found by a wide sweep, which is what the wide sweep is for:
            # two rows went **newly silent** and both are gated on being in
            # beast form, so the restriction was refusing rows in the only
            # circumstance they were printed to work in. `f2284`'s whole
            # card is *"Benefit: While you are in beast form, any time you
            # take the total defense action or use your second wind, you
            # gain resist 5"* -- no power block, no keyword line, no action
            # -- and `cf:druid-f1` is a class feature. Bisected to one
            # line, the `c.forbid` added by `#1130`.
            #
            # A triggered row is NOT exempt: an immediate reaction carries
            # its own `ActionType`, so it stays barred, which is right --
            # that one really is a power being used.
            if (powers.required_keywords and p.ref not in powers.sustainable
                    and p.action is not ActionType.NONE):
                missing = powers.required_keywords - mine
                if missing:
                    return False, (
                        f"needs the {sorted(missing)[0].value} keyword"
                    )
        # **A whole usage category, which `forbidden` could not say.** Two
        # monster cards print "cannot use encounter powers" and one narrows
        # it to attack powers, so the narrowing is its own set: an attack
        # power is one whose header declares an `Attack`, which is the same
        # question `blocked.py` and the audit ask of a row.
        if powers.forbidden_usages or powers.forbidden_attack_usages:
            if p.usage in powers.forbidden_usages:
                return False, f"cannot use {p.usage.value} powers"
            if (p.usage in powers.forbidden_attack_usages
                    and p.attack is not None):
                return False, f"cannot use {p.usage.value} attack powers"
        # **An action type, which is the same shape one category over.**
        # *"The only actions that the horse can take while riderless are
        # move actions and free actions"* -- `i1662p1`. The printed
        # sentence is an allow-list, so the row inverts it and this reads
        # what is left. `conditions.Rules` covers the condition-derived
        # cases -- `no_standard`, `one_action`, `cannot_act` -- and has no
        # entry for a minor, so nothing could lay this and nothing read
        # it.
        #
        # Here rather than in `actions.legal`: that path offers what this
        # allows, so one test covers the menu and every other caller.
        if powers.forbidden_actions and p.action in powers.forbidden_actions:
            return False, f"cannot take {p.action.value} actions"
        # **The allow-list half, and the reason `query.can_act` can say
        # True for a creature that cannot act.** `Powers.acts_despite`
        # names the only costs a surprised or swallowed creature may
        # spend; everything else is refused here, which is what keeps the
        # allowance from handing over a whole turn. Read beside the
        # deny-list above so the menu follows without learning anything.
        # `#1473`.
        # **Only while something is imposing `cannot_act`**, which is
        # `query.action_barred`. The allowance is a cap and every content
        # caller lays it unconditionally for the encounter, so refusing
        # on its mere presence made two brute stat blocks unable to use
        # their own printed attacks and capped a character wearing one
        # head item to minor actions. The condition is lifted out of
        # `can_act` so this, `actions.legal` and `can_act` cannot come to
        # hold three opinions. `#1686`.
        # **`only_actions` IS read here, and the escape was measured.**
        # `actions.legal` filters the menu by this set and `dsl.usable`
        # did not read it at all -- so a creature restricted to one
        # action kind could still fire a standard-action power through
        # any path that does not come through the menu. Demonstrated:
        # with `only_actions={"drop"}` laid, `m145a0` (a standard action)
        # stayed `usable=True` and `use()` **fired it**.
        #
        # Matched on the ref OR the kind, exactly as `actions.legal`
        # matches, so a whitelist naming one power's ref admits that
        # power and no other. `NONE` and `FREE` are exempt for the
        # reason both other allowance tests give: a free action is not
        # "taking an action" in the sense these cards mean.
        #
        # And it is read here **as well as** in the menu rather than
        # instead of it: `legal` offers plenty of actions that are not
        # declared rows -- drop, charge, delay, aid, `end` -- which this
        # function is never asked about. Two sites, deliberately. `#1687`.
        if (powers.only_actions
                and p.action not in (ActionType.NONE, ActionType.FREE)
                and p.ref not in powers.only_actions
                and "power" not in powers.only_actions):
            return False, (
                "may take only "
                f"{', '.join(sorted(powers.only_actions))}"
            )

        # **The condition KEY is not read here, deliberately.** `#1676`
        # adds `acts_despite_under`, and the obvious move is to test it
        # at all three readers. Measured: a non-matching key makes
        # `query.can_act` refuse, and this function refuses on `can_act`
        # several checks earlier -- so a copy here is **unreachable**, and
        # planting it red nothing. One reader owns the key, which is the
        # same argument `_burn_wins` makes about a second copy of a
        # supersession rule.
        if (powers.acts_despite and p.action not in powers.acts_despite
                and _barred(world, actor)):
            return False, (
                f"may take only "
                f"{', '.join(sorted(a.value for a in powers.acts_despite))}"
                f" actions right now"
            )
        # **A barred weapon, which is not a restriction on a row at all.**
        # *"While grabbing the target, you cannot make attacks with the
        # whip"* -- `f970b`. The row is perfectly legal; what it may not
        # come through is the thing in hand, so `c.forbid(weapon=)` writes
        # `Gear.barred` and `Gear.swingable` takes it out of `melee` and
        # `ranged`.
        #
        # Refused here only when **nothing is left to swing**: a character
        # holding a second weapon attacks with that one, which the
        # properties above have already arranged. Asked of `weapons`
        # rather than of `held`, so a creature that carries none -- every
        # monster using a natural attack -- is untouched.
        if p.attack is not None and Keyword.WEAPON in (p.keywords or ()):
            gear = world.get(actor, Gear)
            if (gear is not None and gear.barred and gear.weapons
                    and gear.main is None and gear.ranged is None
                    and not gear.barehanded(p.ref)):
                return False, "cannot attack with the weapon in hand"
        # Checked for every usage, because **every printed "1/round" rider
        # is on an at-will** -- and this lived inside the not-at-will branch,
        # so the guard was unreachable and the header field was decoration.
        if not spent_ok:
            # `Powers.once_per_round` beside the header field: a character
            # may carry the limit where the card does not. `#1713`.
            if ((p.once_per_round or p.ref in powers.once_per_round)
                    and powers.last_round.get(p.ref) == world.round):
                return False, "already used this round"
            # **And the per-TURN limit, which is not the same refusal.**
            # Camille's ruling on `#1713`: a row printed "once per turn"
            # may be used again on somebody else's turn, and keying it on
            # the round refuses that. Keyed on the initiative slot, so
            # the two limits can disagree -- which is the whole point.
            # `p.once_per_turn` is the row's own header and
            # `powers.once_per_turn` is a character-level grant, exactly
            # as the per-round pair above. `#1724` added the first.
            if ((p.once_per_turn or p.ref in powers.once_per_turn)
                    and powers.last_turn.get(p.ref) == turn_window(world)):
                return False, "already used this turn"
            if p.day_uses is not None:
                a_day = _day_uses(world, actor, p)
                if powers.per_day.get(p.ref, 0) >= a_day:
                    return False, f"used {a_day} of {a_day} today"
            elif p.usage is not Usage.AT_WILL:
                used = powers.times(p.ref)
                # **`Powers.extra_uses` is read here and nowhere else**,
                # which is the whole reason the field is safe: this is the
                # single site that compares `Power.uses` against what has
                # been spent, so a feature raising the allowance cannot be
                # honoured at one reader and ignored at another -- the
                # failure `granted_keywords` records across 22 sites.
                #
                # "You can still use it only once per turn" is the
                # `once_per_round` test a few lines above and is untouched
                # by this, so a raised allowance never becomes two in a
                # turn. #642.
                allowed = p.uses + powers.extra_uses.get(p.ref, 0)
                # **A consumable's budget is the OBJECT, not its printed
                # usage line.** `#1238`. A block's uses come from its
                # header, so a second vial of the same potion sits in
                # `Gear.carried` undrinkable and nothing reports it --
                # both halves individually correct.
                #
                # Read HERE, which is the single site that compares
                # `Power.uses` against what has been spent. The comment
                # above gives the reason and it is the same one: an
                # allowance honoured at one reader and ignored at another
                # is the `granted_keywords` failure across 22 sites.
                #
                # `Gear.carried` is a `list[str]` of item refs with one
                # entry per object, so `count` IS the budget -- the issue's
                # own measurement is `carried = ['i3309', 'i3309']`.
                # Reachable rather than hypothetical: a vial chassis draws
                # with `rng.choice` per vial, so two of the same is a legal
                # preparation.
                #
                # The block-to-item step is a **regex on the ref**, the
                # same one `api.wire.item_of` is, so this crosses no seam
                # and asks the database nothing.
                #
                # Only ever RAISES the allowance, and only for an item the
                # character is actually carrying: worn gear is not in
                # `carried`, so nothing else in the corpus moves.
                # `used + owned`, not `owned`: `carried` loses an entry as
                # each object is consumed, so `owned` is what is LEFT and
                # not the budget. Comparing `used` against the remainder
                # expends the second vial the moment the first is drunk,
                # which was my first version and reproduced the bug
                # exactly. Stated as the card does -- you may drink while
                # you still hold one -- this is `used + owned`.
                owned = _consumables_held(world, actor, p.ref)
                if owned:
                    allowed = max(allowed, used + owned)
                if used >= allowed:
                    return False, (
                        "expended" if allowed == 1
                        else f"used {used} of {allowed}"
                    )
                if p.group and _group_spent(world, actor, p):
                    return False, f"one {p.group} power per encounter"
                # **A class-wide daily budget**, which `cf:bard-skald-f1`
                # prints and nothing else in this file could say: every
                # other allowance here is per ref. Read at this site for
                # `extra_uses`' reason -- it is the one place a spend is
                # compared against an allowance.
                #
                # The tally is `used`, which only `turns.extended_rest`
                # clears, so for a daily it already means "spent today".
                cap = powers.daily_cap
                if (cap is not None and p.usage is Usage.DAILY
                        and p.is_attack and p.cls == cap[0]):
                    spent = [
                        other for other in powers.used
                        if (q := REGISTRY.get(other)) is not None
                        and q.usage is Usage.DAILY and q.is_attack
                        and q.cls == cap[0] and powers.times(other)
                    ]
                    if len(spent) >= cap[1]:
                        return False, (
                            f"{cap[1]} {cap[0]} daily attack power(s) a day"
                        )
                    # *"But no more than one of a particular level."*
                    if any((q := REGISTRY.get(other)) is not None
                           and q.level == p.level for other in spent):
                        return False, (
                            f"one {cap[0]} daily attack power of level"
                            f" {p.level} a day"
                        )
    if augment:
        # A form that was never declared is not a refusal to explain to a
        # player -- it is a caller asking for something that does not
        # exist, and saying yes would run the base card while charging
        # for the augment.
        if p.augment_at(augment) is None:
            return False, "no such augment"
        if augment not in affordable(world, actor, p):
            return False, "not enough power points"
    open_branches = [
        b for b in branches_for(world, actor, p)
        if can_branch_for(world, actor, p, b)
        # **A lent row's authority comes from the lender, so the borrower's
        # *build* is not what licenses it.** `Cast.use_power` already draws
        # this line for spending -- "a lent row is never spent, because the
        # item's own use is the cost" -- and drew it for nothing else, so a
        # row reproduced on an item was still measured against whoever
        # happened to be holding it. For most gates that is harmless,
        # because the holder can satisfy them; a **build leg** can never be
        # satisfied, because a build is fixed at creation. `i1825p1` prints
        # "as the warlock's p6855 power, which is reproduced below" and went
        # silent in a ranger's hands the moment that power gained its pact
        # gate. #1054.
        #
        # **Only a gate that is nothing but a leg test.** `features.on_leg`
        # records `.leg` on the callable it returns, and nothing else does
        # -- so a composite gate, a weapon requirement or a keyword test
        # carries no `.leg` and stays refused. Fail-closed, which is the
        # direction that matters: waiving the whole requirement would make
        # every `requires=` a suggestion for anybody willing to route
        # through `use_power`.
        or (borrowed and bool(getattr(p.requires_of(b), "leg", "")))
    ]
    if not open_branches:
        # The printed sentence when there is one, because it is what the
        # card shows. Callers that need to know *which* refusal this is
        # should ask `unmet_requirement`, not read these words -- a custom
        # `requires_text` hid the failure from `chargen.build_for`, which
        # then handed a bow-only row to a ranger holding two blades.
        return False, p.requires_text or "requirement not met"
    # **Skipped when the caller has already named who it is swinging at.** This
    # scan asks "is anybody hostile *to the swinger* within reach", which is the
    # wrong question for a forced attack: `c.basic(who=victim, on=<the victim's
    # own ally>)` makes the victim the swinger, so the row was refused unless
    # something hostile to the *victim* happened to stand nearby. Measured:
    # `usable(world, victim, "m145a0") -> (False, 'no enemy within 1 square; ...')`
    # on a swing the card describes exactly. **Every "turn them on each other"
    # row in the tree worked by accident.**
    #
    # Two questions, asked separately now: *can this creature make this attack*
    # stays here, and *is that particular target legal* is `_within_reach`,
    # which `use`'s explicit-target arm has enforced per target since #381. The
    # callers that do the offering -- `actions.legal`, the trigger dispatcher --
    # name no targets and so keep the scan and its greyed-card reason. #429.
    if p.is_charge and not aimed:
        from .charge import can_charge_somebody

        whom = (can_charge_somebody(world, actor) if p.target_of(augment).side == "self"
                else candidates(world, actor, p, None, 0, augment))
        aimed = p.target_of(augment).side == "self"
        if not whom:
            return False, _no_targets(world, actor, p)
    if p.is_attack_at(augment) and not aimed and not any(
        _can_land(world, actor, p, b, augment) for b in open_branches
    ):
        return False, _no_targets(world, actor, p)
    return True, ""


def _can_land(world: World, actor: int, p: Power, branch: int = 0, augment: int = 0) -> bool:
    """Is there any way to aim this that catches somebody?

    For an area power that means trying the placements, not the default one.
    Asking `candidates` with no origin centres a blast on an arbitrary
    adjacent square, and a blast that happens to point away from everybody
    reported itself unusable while three creatures stood in range.
    """
    # The reshaped kind, for the reason `candidates` records above: this
    # asks whether the row needs an origin, and a reshape is exactly what
    # can stop it needing one. #894.
    if reach_of(world, actor, p, branch, augment).kind in (
            "area_burst", "close_blast"):
        return any(
            candidates(world, actor, p, aim, branch, augment)
            for aim in aim_points(world, actor, p, augment)
        )
    if p.is_charge and not standing_in(world, actor, p):
        return bool(candidates(world, actor, p, None, branch, augment))
    if p.charges_of(augment):
        # A charge covers ground first, so the question is whether anybody
        # is within reach *after* the run. Asking about the printed melee
        # reach refused the row whenever the target was further off than a
        # sword -- which is every time a charge is the right thing to do.
        from .query import distance_between, speed

        # `switched` alone is half the resolution: it applies the
        # state-switch and not the reshape, so a reshaped size read as the
        # printed one. #894.
        # **Measured per foe, because the run can be longer against one
        # of them.** `i1333x1` prints "+2 to speed when charging an enemy
        # marked by you", so a single `far` computed outside the loop
        # would refuse the row against exactly the creature the card is
        # about -- or offer it against all of them if the bonus were
        # ungated. #1515.
        swung = reach_of(world, actor, p, branch, augment).size
        return any(
            distance_between(world, actor, foe)
            <= swung + speed(world, actor,
                             {"charge": True, "target": foe})
            for foe in quarry(world, actor)
        )
    return bool(candidates(world, actor, p, None, branch, augment))


#: The `side` words a card's *"for the purpose of any beneficial
#: effect"* is read as friendly. `self`, `ally` and `team` are the three
#: a row uses to help somebody; `enemy` is the one the clause exists to
#: keep a creature out of, and `any`/`other` are deliberately **not**
#: friendly -- they include enemies, so admitting the word there would
#: hand an anti-devil attack the free target the card withholds.
#:
#: See `Cast.set_origin(beneficial_only=)` for what this proxy does and
#: does not cover. Named here rather than inline because two call sites
#: in `_stands_right` ask it.
FRIENDLY_SIDES = frozenset({"self", "ally", "team"})


def _friendly(aim: Target) -> bool:
    """Is this target line one that helps whoever it finds?"""
    return aim.side in FRIENDLY_SIDES


def _pool_for(world: World, actor: int, side: str, aim: Target) -> list[int]:
    """The creatures (or scenery) a target line's `side` word names.

    **One definition, two readers**, which is `_stands_right`'s own argument
    one field over: `candidates` builds the outer pool from this, and an
    **alternative** inside `any_of` tests membership of it. Two copies of
    what `"ally"` means is the disagreement `#364` already paid for -- this
    dict said `[*allies(world, actor), actor]` while `Cast._side` said the
    caster is not its own ally, and the targeting half, the one a player
    sees, was the wrong one.

    `aim` is read only for `loose`, which decides *which scenery exists*
    rather than whether a candidate is allowed -- see the `"object"` entry.
    """
    return {
        "enemy": enemies(world, actor) if aim.everyone else quarry(world, actor),
        # **The caster is not its own ally**, which is the printed word and
        # is what `Cast._side` has always answered on the body path. This
        # line said `[*allies(world, actor), actor]`, so the two halves of
        # the engine disagreed about one word and the targeting half -- the
        # one a player sees -- was the wrong one. A row printing "each ally
        # in the burst shifts 1" moved the creature that is not a target,
        # and because the row fired and emitted events the audit called it
        # working. #364.
        #
        # A card that means you as well says "you and each ally", and that
        # is `"team"` below. 185 rows declare it now; before this flip they
        # could not, because `"team"` was absent from this dict and from
        # `Target.__str__`, so they were declared `ally` and were correct
        # only by the accident this line fixes.
        "ally": allies(world, actor),
        "any": creatures(world),
        "other": [c for c in creatures(world) if c != actor],
        # **`"other_ally"` is gone**, and its absence is the point. It
        # existed to say "the printed line excludes you" at a time when
        # `"ally"` did not; #364 made `"ally"` mean exactly that, so the two
        # were the same list and one of them was a trap -- a second spelling
        # of a settled question, which is what `vocab.py` warns near-synonyms
        # cost. 73 declarations retired into `ONE_ALLY`/`EACH_ALLY`, and
        # `_SIDES` no longer lists it so a row naming it raises at import
        # rather than quietly working.
        # **`"team"` was missing here entirely**, so a row declaring it
        # raised `KeyError` at targeting and no row in the tree used it --
        # which is why `_side`'s note that "a card meaning you as well says
        # you and each ally, and `team` is that pool" described something
        # unreachable. `Cast._side` has had it all along; this is the
        # targeting half catching up. #364.
        "team": [*allies(world, actor), actor],
        # Not a creature at all, and not in any of the pools above: scenery
        # has no `Side`, so every one of them is empty for it.
        # `loose=` is passed here as well as tested in `_stands_right`, and
        # that is not a duplicate: it decides *which scenery exists* for
        # this pool, where the predicate decides whether one handed in is
        # allowed. The second is the half that was missing.
        "object": scenery(world, "object", loose=aim.loose),
    }[side]


def _stands_right(world: World, actor: int, aim: Target, target: int, ref: str = "") -> bool:
    """Does that creature stand to the caster the way the target line demands?

    The three relational halves of a printed target line, in one predicate
    because **two callers must not disagree about it**: `candidates()`, which
    decides what is offered, and `use`'s explicit-target arm, which decides what
    connects. #381 was exactly that disagreement about reach -- at ten squares
    `candidates()` offered a target zero times and `use` rolled the attack --
    and a second copy of this logic would reproduce it one field over.
    """
    if aim.day_locked_by:
        from .components import Powers

        known = world.get(target, Powers)
        if known is not None and known.per_day.get(aim.day_locked_by, 0):
            # **Asked of the target, not the actor.** The printed sentence
            # is "once *anyone* has used this power on an ally", so the lock
            # belongs to the ally and any caster reads the same answer.
            return False
    if aim.minion is not None and is_minion(world, target) is not aim.minion:
        return False
    if aim.affected_by and not any(
        getattr(eff, "by", "") == aim.affected_by and not eff.suspended
        for eff in world.effects.of(target)
    ):
        # **A suspended effect does not count.** `#470` made suspension a
        # real state, and a creature whose snare is suspended is not held by
        # it -- the sickle row would otherwise finish something that is free.
        return False
    if aim.any_of and not any(
        target in _pool_for(world, actor, alt.side, alt)
        and _stands_right(world, actor, alt, target, ref)
        for alt in aim.any_of
    ):
        # **The disjunction is asked first and the rest of this predicate is
        # still asked after it**, because that is what the cards print: "one
        # Medium or smaller creature that is bloodied or prone" is one
        # restriction compounding with a choice of two. An alternative that
        # also fails its own clauses is simply not one of the ways in.
        #
        # **An alternative's own `side` is tested here, and the outer one is
        # not tested anywhere in this predicate.** That asymmetry is the
        # whole design: the outer `side` *builds* the pool in `candidates`,
        # so re-asking it here would reject every object a row unioned in
        # with `objects=True`. An alternative can only **narrow** what the
        # outer pool already holds, which is what the cards print -- "one
        # ally, helpless enemy, or object" is `side="any", objects=True`
        # with three alternatives that each name a side.
        #
        # **One field rather than a second spelling.** `Target.side`
        # already existed on every alternative and was simply ignored, and
        # the obvious fix -- a new `on_side=` so the old default could not
        # bite -- would have been two names for one question, which is what
        # `"other_ally"` cost before `#364` retired it. Reading the field
        # that is already there is safe because **all six rows using
        # `any_of` today declare the same side on every alternative as on
        # the outer target** (`p9328` says `ally` three times, the five
        # monster rows say `enemy`), so the test is a no-op for every one
        # of them. Measured before the change, not assumed: a pool diff
        # over all six is the control, and it is in
        # `drivers.alternatives_name_a_side`.
        #
        # `alt` rather than `aim` is passed to `_pool_for` so an
        # alternative naming `side="object"` gets its *own* `loose`, which
        # is what decides which scenery exists at all. #1313.
        return False
    if aim.max_size is not None and _size_of(world, target).order > aim.max_size.order:
        return False
    if (
        aim.max_size_relative is not None
        and _size_of(world, target).order
        > _size_of(world, actor).order + aim.max_size_relative
    ):
        return False
    if aim.min_size is not None and _size_of(world, target).order < aim.min_size.order:
        return False
    if aim.holding:
        from .query import holding

        if not holding(world, target, aim.holding):
            return False
    if aim.carrying:
        from .components import Gear

        kit = world.get(target, Gear)
        if kit is None or not (kit.weapons or kit.stowed or kit.shield):
            return False
    if aim.nearest:
        from .query import nearest_enemy

        # Asked of the **actor**, not of the target: the printed line is
        # "the nearest enemy to *you*". And membership rather than
        # equality, because enemies tie and because one card widens the
        # set -- see `query.nearest_enemy`.
        if target not in nearest_enemy(world, actor, seen=True):
            return False
    if aim.uncursed and world.relations.anyone(Relation.CURSED_BY, target):
        return False
    if aim.loose:
        from .components import Scenery

        thing = world.get(target, Scenery)
        # A creature is never fastened down and never in somebody's hands,
        # so the clause is about scenery and passes for anything else --
        # which is the pool's reading too: `loose=` only ever reaches
        # `scenery()`.
        if thing is not None and (thing.fastened or thing.by):
            return False
    if aim.max_weight or aim.liftable:
        from .components import Scenery

        # A creature has no `Scenery` and so is never weighed -- the clause
        # is about objects and passes for anything else, which is `loose`'s
        # reading above and the pool's.
        thing = world.get(target, Scenery)
        if thing is not None:
            if thing.weight <= 0:
                return False          # unweighed is unknown, never light
            if aim.max_weight and thing.weight > aim.max_weight:
                return False
            if aim.liftable:
                from .query import lift_limit

                if thing.weight > lift_limit(world, actor):
                    return False
    if aim.fits is not None and not aim.fits(world, actor, target):
        return False
    if aim.sheltered_from:
        from .query import sheltered_from

        if not sheltered_from(world, actor, target):
            return False
    if aim.on_the_ground is not None:
        from .query import on_the_ground

        if on_the_ground(world, target) is not aim.on_the_ground:
            return False
    if aim.surface:
        from .query import surface

        if not surface(world, target, *aim.surface):
            return False
    if aim.only_grabbed:
        # **Asked only when something is held.** An empty grip narrows
        # nothing, which is the field and not a shortcut: the three bites
        # that carry this are what establish the grab, so refusing them
        # here would refuse the row in its ordinary use.
        #
        # Outward from the caster, like the relational block below -- what
        # *it* is holding, never what is holding the target. A creature in
        # somebody else's grip is not this one's business.
        held = world.relations.targets(Relation.GRABBED_BY, actor)
        if held and target not in held:
            return False
    if aim.relation is Relation.HIDDEN_FROM:
        # **Sight is never the bare relation.** `query.unseen_by` subtracts
        # `sees_through` and folds in a capped sight range, and its own
        # docstring says it exists so that "the sight and the combat advantage
        # can never disagree" -- asked in one place rather than at each reader.
        # Reading the triple directly here would have made this a third reader
        # and wrong in both directions at once: too wide, accepting an enemy
        # that plainly sees the caster past its hiding, and too narrow,
        # refusing a *blinded* enemy -- including one blinded by the same stat
        # block for the sake of this very row. 37 content sites set
        # `see_invisible` or `sight_range`, so neither case is hypothetical.
        from .query import unseen_by

        if unseen_by(world, target, actor) is aim.without:
            return False
    # Outward from the caster, which is the direction every one of these is
    # stored in: `Cast.grab` files `(GRABBED_BY, holder, victim)`, and the mark,
    # the curse, the quarry and domination all put the imposer first. So
    # "grabbed by it" is `holds(kind, actor, target)` and never the reverse,
    # which would read as "grabbing it".
    elif (
        aim.relation is not None
        and world.relations.holds(aim.relation, actor, target) is aim.without
    ):
        return False
    if aim.grants_ca:
        from .query import has_combat_advantage

        if not has_combat_advantage(world, actor, target, ref):
            return False
    if aim.flanked:
        from .query import flanked_by

        if not flanked_by(world, target, actor):
            return False
    if aim.conditions or aim.conditions_without:
        from .query import is_

        # Any, not all. See the field.
        if aim.conditions and not any(is_(world, target, c) for c in aim.conditions):
            return False
        if any(is_(world, target, c) for c in aim.conditions_without):
            return False
    if aim.can_act is not None:
        from .query import can_act

        if can_act(world, target) is not aim.can_act:
            return False
    if aim.kinds or aim.kinds_without:
        from .query import kinds_of

        words = kinds_of(world, target, friendly=_friendly(aim))
        # `kinds_without` is an exclusion and compounds even under
        # `kind_or_ident`: "any ally of that sort, but never an undead
        # one" means
        # both, and no card prints an exclusion it also waives.
        if words & aim.kinds_without:
            return False
        # Under `kind_or_ident` the kind is one of two ways in, so failing it is
        # not a refusal -- `ident` below is asked instead.
        if (
            aim.kinds
            and not (words & aim.kinds)
            and not (aim.kind_or_ident and aim.ident)
        ):
            return False
    if aim.living:
        from .query import living

        if not living(world, target):
            return False
    if aim.ongoing or aim.ongoing_types:
        from .query import taking_ongoing

        if not taking_ongoing(world, target, aim.ongoing_types):
            return False
    if aim.bloodied is not None:
        from .components import Health
        from .query import bloodied as _bloodied

        hp = world.get(target, Health)
        # A creature with no `Health` is scenery, and scenery is neither
        # bloodied nor unbloodied -- so it fails either way round rather than
        # defaulting into one of them.
        #
        # **Through `query.bloodied` and not off `Health.bloodied`**, which
        # is what this read used to do -- so `c.considered_bloodied`'s "for
        # all purposes" reached 585 `c.bloodied` callers and not a single
        # target line. Its own docstring names that gap. With `actor` in
        # hand the asker is free, which is also what lets `p16001`'s
        # *"enemy attacks never treat you as being bloodied"* be said:
        # the concealing hold is read only when somebody has asked.
        if hp is None or _bloodied(world, target, asked_by=actor) is not (
            aim.bloodied
        ):
            return False
    if aim.hit_by_me_this_turn and target not in {
        # **`actor`, not the target.** "One creature **it** hit this turn"
        # is about who swung, and this predicate is handed both -- the one
        # place the distinction is free. Reading the target's own hits
        # would answer "a creature that hit something", which no card asks.
        hit.target for hit in my_hits_this_turn(world, actor)
    }:
        return False
    if aim.missed_by_me_this_turn and target not in {
        swing.target for swing in my_misses_this_turn(world, actor)
    }:
        return False
    if aim.ident:
        # Scenery and anything else with no `Ident` is not of any block, so
        # it fails rather than defaulting into the kind being asked for.
        from .components import Ident

        who = world.get(target, Ident)
        wanted = aim.ident
        if wanted == "own":
            # Resolved here because this is where the caster is known; a
            # header field cannot hold "whatever block I am".
            mine = world.get(actor, Ident)
            wanted = mine.ref if mine is not None else ""
        matched = who is not None and bool(wanted) and who.ref == wanted
        if not matched:
            if not aim.kind_or_ident or not aim.kinds:
                return False
            # **The union, and it is asked here rather than above because
            # this is the second of the two ways in.** The kind test let
            # the creature through to this point without deciding, so a
            # miss on both is the only refusal.
            from .query import kinds_of

            if not (kinds_of(world, target, friendly=_friendly(aim))
                    & aim.kinds):
                return False
    return True


#: Events whose whole point is that the creature is leaving, or has left.
#: A row answering one of these is *meant* to swing at something no longer in
#: reach -- "when an enemy leaves an adjacent square, make a melee basic attack
#: against it, **even if the enemy is shifting**" -- so the reach test is waived
#: when the target is the creature that event is about. 18 of the occurrences
#: measured for #381 are this, and this is why they are not faults.
_DEPARTING = ("AdjacencyLost", "MoveStart", "MoveEnd", "Moved")


def _apparent(world: World, actor: int, target: int, power: str = "", kind: str = "") -> int:
    """How far away that creature counts as, for this creature's ranges.

    *"Until the end of the encounter, this target is considered half as
    far away for the purpose of ranged attacks made with this orb"* --
    `i1949p1`, and the halving is the only form any card prints.

    **A property of the PAIR, which is why no existing carrier fits.**
    `_stretched` is asked per *range kind* with a context of `power` and
    `range_kind`, and `_within_reach` resolves one number for the power
    before it ever loops over candidates -- so a hold there says "every
    enemy is nearer", where the card names one creature chosen at use.
    Laying the stretch unnarrowed doubles the orb's reach to everybody
    for the rest of the encounter, which is the direction of error this
    tree marks rather than ships, and the row's own note refused it on
    exactly that ground.

    Held on the **attacker** and gated on `target`, which is a key the
    modifier context already carries everywhere else. Capped at four
    halvings, because a stacked hold is a loop and nothing prints two.
    """

    gap = _apart(world, actor, target)
    mods = world.get(actor, Mods)
    if mods is None or not mods.items:
        return gap
    for _ in range(min(
        mods.total("range_halved", {
            "target": target, "actor": actor, "power": power, "range_kind": kind}), 4,
    )):
        gap //= 2
    return gap


def _within_reach(
    world: World,
    actor: int,
    p: Power,
    target: int,
    branch: int = 0,
    augment: int = 0,
    *,
    trigger: Any = None,
    charge: bool = False,
    reached: bool = False,
) -> bool:
    """May this creature attack that one from where it stands?

    **The explicit-target arm of `use` had no reach test at all**, so
    `c.basic(on=x)` and `c.use_power(ref, on=x)` connected at any distance while
    `candidates()` -- which every offered action goes through -- refused the same
    target. The two disagreed outright: at ten squares `candidates()` offered a
    target zero times and `use` rolled the attack, hit, and dealt damage. 100
    out-of-reach melee swings were measured across the tree, 65 of them faults.
    #381.

    **Reach only, never `candidates()` membership.** Membership also filters by
    side, and two of the first three violations found were at distance 1 --
    legal, and excluded for a side reason. A guard built on membership refuses
    legal attacks.

    Measured from `origins()` rather than from `actor`, because a shaman's
    "Melee spirit 1" is measured from the spirit; and with `_reach_of` rather
    than `Range.size`, because that resolves `by_weapon` to the wielded weapon's
    long range. Getting either wrong breaks 39 rows.

    Three exemptions, and the shape of each matters:

    * **`charge`** is exempt because its legality is reach **plus speed** --
      `_can_land` says so, and the explicit-target arm never reaches
      `_can_land`, so it has to be restated here or every `c.charge_at` breaks.
    * **A departing trigger** is exempt when the target is the creature the
      event is about. Trigger-aware rather than a flag, so a row cannot claim
      the exemption by declaring itself special.
    * **`reached`** is for a mover that has already crossed the target's square
      -- trample, overrun. It carries *proof*: `c.overrun` returns the creatures
      whose squares were entered, and a caller passes this only for one of them.
      A bare opt-out is what the next author copies by habit.
    """
    # The whole resolution rather than the state-switch alone -- see #894.
    # This one is read by the action menu, so it is also the site where a
    # wrong answer is *offered* rather than merely computed.
    r = reach_of(world, actor, p, branch, augment)
    if r.kind == "sight":
        from .query import unseen_by

        return not unseen_by(world, actor, target)
    if r.kind not in ("melee", "ranged") or charge or reached:
        return True
    if trigger is not None and type(trigger).__name__ in _DEPARTING:
        for field in ("mover", "actor", "who", "target"):
            if getattr(trigger, field, None) == target:
                return True
    if p.is_charge and not standing_in(world, actor, p):
        from .charge import chargeable

        return target in chargeable(world, actor, [target])
    from .query import distance_between

    far = _reach_of(world, actor, r, p.ref)
    # **How far the target COUNTS as**, which is not always how far it
    # is -- see `_apparent`. Only from the caster's own square: a
    # borrowed or a companion origin is a different creature's distance
    # and the card is about this one's.
    return any(
        (_apparent(world, actor, target, p.ref, r.kind) if eye == actor
         else distance_between(world, eye, target)) <= far
        for eye in origins(world, actor, r, p)
    ) or target in reached_after(world, actor, p, [target], branch, augment)


def _steps_first(world: World, actor: int, p: Power, augment: int) -> frozenset[Square]:
    """Every square the row's own first move could end in."""
    first, stood = p.moves_first_of(augment), world.get(actor, Position)
    if first is None or stood is None:
        return frozenset()
    how, far = first
    if not isinstance(far, int):
        far = far(Cast(world=world, me=actor, ref=p.ref, augment=augment))
    if far <= 0:
        return frozenset()
    if how == "teleport":
        from .query import sees_square

        return frozenset(
            sq for sq in spread(squares(world, actor), far)
            if sees_square(world, actor, sq)
            and all(world.grid.passable(s) and world.grid.occupant(s) in (None, actor)
                   for s in footprint(sq, stood.size)))
    from .query import can_shift, can_walk

    if not (can_shift if how == "shift" else can_walk)(world, actor):
        return frozenset()
    if how == "shift":
        return frozenset(world.reachable_paths(
            actor, far, kind="shift", by=p.ref, granted_by=actor))
    return frozenset(world.reachable_paths(actor, far, by=p.ref, granted_by=actor))


def reached_from(world: World, actor: int, p: Power, spots: Iterable[Square], foe: int,
                 branch: int = 0, augment: int = 0) -> list[Square]:
    """Of `spots`, those this row would reach `foe` from. It must be melee or ranged."""
    stood, shape = world.get(actor, Position), reach_of(world, actor, p, branch, augment)
    if stood is None or shape.from_ or shape.kind not in ("melee", "ranged"):
        return []
    far, theirs = _reach_of(world, actor, shape, p.ref), squares(world, foe)
    return [
        sq for sq in spots
        if any(distance(a, b) <= far and world.grid.line_of_effect(a, b)
               for a in footprint(sq, stood.size) for b in theirs)]


def reached_after(world: World, actor: int, p: Power, foes: Iterable[int],
                  branch: int = 0, augment: int = 0) -> set[int]:
    """Whom of `foes` the row reaches once its own printed first move is made. #2280.

    Nobody once the row has begun: the move is the body's then, and where it stands
    is where it strikes from.
    """
    first = p.moves_first_of(augment)
    if first is None or (actor, p.ref) in world.in_flight:
        return set()
    if first[0] == "charge":
        from .charge import chargeable

        return set(chargeable(world, actor, foes, [p.ref]))
    spots = _steps_first(world, actor, p, augment)
    return {foe for foe in foes
            if foe != actor and reached_from(world, actor, p, spots, foe, branch, augment)}


def _group_spent(world: World, actor: int, p: Power) -> bool:
    """Has a sibling of this row already been used this fight?"""
    from .components import Powers

    powers = world.get(actor, Powers)
    if powers is None:
        return False
    return any(
        other != p.ref
        and (sib := REGISTRY.get(other)) is not None
        and sib.group == p.group
        and powers.times(other) > 0
        for other in powers.all
    )


def _no_targets(world: World, actor: int, p: Power) -> str:
    """Say how far short the power fell, not merely that it did.

    **This string is shown to the player** -- `actions.legal(include_blocked=True)`
    puts it on the greyed card -- so a wrong reason is a wrong sentence on screen.
    The pool is narrowed by the clauses `candidates` narrows it by, and the clause
    that emptied it is named rather than guessed at. #403.

    Distance is only the reason when nobody is in range. Somebody in range who still
    cannot be aimed at is behind a wall, or off limits, and "the nearest is 2 away"
    would be untrue as an explanation. #1912.
    """
    from .query import distance_between, is_, line_of_effect, speed

    if p.is_charge:
        return "There is nobody you can charge"
    aim = p.target
    pool = list(_pool_for(world, actor, aim.side, aim))
    if aim.objects and aim.side != "object":
        pool += [e for e in scenery(world, "object", loose=aim.loose) if e not in pool]
    corpse = Condition.DEAD in aim.conditions
    # The caster is left out because this only runs when the power can land on nobody,
    # them included. Counted, they are the nearest creature to themselves.
    live = [
        c for c in pool
        if c != actor and (targetable(world, c) or (corpse and is_(world, c, Condition.DEAD)))
    ]
    if not live:
        return "no targets"
    fits = [c for c in live if _stands_right(world, actor, aim, c, p.ref)]
    if not fits:
        # The printed wording, which is what `Target.__str__` returns when the
        # row carries a label -- so the card says the restriction the card
        # states, rather than a distance that has nothing to do with it.
        return f'nothing here is "{aim}"'
    compelled = compelled_targets(world, actor) if p.attack is not None else None
    if compelled is not None:
        fits = [c for c in fits if c in compelled]
        if not fits:
            return "something decides who you must attack, and this cannot be aimed at them"

    furthest, nearest = 0, None
    close: set[int] = set()
    seen: set[int] = set()
    for b in branches_for(world, actor, p):
        # Through the per-creature readers: a feat offering a longer aiming makes the
        # row reach further for *that* creature.
        r = reach_of(world, actor, p, b)
        far = _reach_of(world, actor, r, p.ref) if r.kind in ("melee", "ranged") else r.size
        if r.kind == "area_burst":
            far += r.within
        elif r.kind == "wall":
            far = r.within
        eyes = origins(world, actor, r, p)
        furthest = max(furthest, far)
        for c in fits:
            # A charge covers ground first, and `_can_land` allows it the same run.
            run = speed(world, actor, {"charge": True, "target": c}) if p.charges else 0
            away = min(
                (_apparent(world, actor, c, p.ref, r.kind)
                 if eye == actor and r.kind in ("melee", "ranged")
                 else distance_between(world, eye, c)) - run
                for eye in eyes
            )
            if away <= far:
                close.add(c)
            if any(line_of_effect(world, eye, c) for eye in eyes):
                seen.add(c)
            nearest = away + run if nearest is None else min(nearest, away + run)

    who = {"enemy": "enemy", "ally": "ally"}.get(aim.side, "")
    if len(fits) < len(live):
        # Somebody of that side may be nearer and not be what the card asks for.
        who = ""
    span = f"within {furthest} square{'' if furthest == 1 else 's'}"
    anybody = "nothing" if aim.objects else "nobody"
    nobody = f"no {who}" if who else f"{anybody} you can target"
    if furthest >= SIGHT.size:
        return f"{nobody} that you can see"
    if not close:
        return f"{nobody} {span}; the nearest is {nearest} away"
    if not close & seen:
        return f"something solid is in the way of everybody {span}"
    return "somebody is in range, but cannot be targeted from here"


# --------------------------------------------------------------------------
# Running one
# --------------------------------------------------------------------------


@contextmanager
def one_deeper(world: World, actor: int, ref: str) -> Generator[None]:
    """A blow a card gives in the middle of the same blow: *"when you hit, make a melee
    basic attack"*, and the hit was a basic attack.

    `World.in_flight` refused it, and nothing said so. One deep and no more, which is
    what keeps two cards from handing a blow back and forth for ever. #2388.
    """
    key = (actor, ref)
    if key not in world.in_flight or key in world.deeper:
        yield
        return
    world.in_flight.discard(key)
    world.deeper.add(key)
    try:
        yield
    finally:
        world.deeper.discard(key)
        world.in_flight.add(key)


def running_below(cast: Cast) -> Cast | None:
    """The use this one is nested inside, if any."""
    running = cast.world.running
    for i in range(len(running) - 1, -1, -1):
        if running[i] is cast:
            return running[i - 1] if i else None
    return running[-1] if running else None


def many_at_once(p: Power, branch: int = 0, augment: int = 0) -> bool:
    """Is this one attack on several creatures: a burst, a blast, "N creatures"?"""
    aim = p.target
    return bool((aim is not None and (aim.everyone or aim.count > 1))
                or p.reach_of(branch, augment).kind in AREA_OR_CLOSE)


def use(
    world: World,
    actor: int,
    ref: str,
    *,
    targets: list[int] | None = None,
    origin: Square | None = None,
    #: **Where the power comes out of, when that is not its user.** `#1127`:
    #: a terrain feature's "close blast 3" emanates from the thing on the
    #: floor, so the shape is built from its squares. `None` is the actor,
    #: which is every caller but the board.
    source: frozenset[Square] | None = None,
    spend: bool = True,
    #: **One condition the can-act gate looks past**, for the printed line
    #: that says so: `p14468` grants an attack *"even if the target is
    #: dominated or stunned"*. Handed to `usable`, which hands it to
    #: `query.can_act` -- an argument that existed with no way to reach it
    #: from a row. `None` for every other caller.
    ignoring: Condition | None = None,
    trigger: Any = None,
    opportunity: bool = False,
    charge: bool = False,
    granted_by: int = -1,
    granted_via: str = "",
    branch: int = 0,
    augment: int = 0,
    variant: int = 0,
    #: The held weapon to shoot or throw, by ref. `""` asks, if there are two. #2160.
    weapon: str = "",
    reentrant: bool = False,
    reached: bool = False,
    borrowed: bool = False,
    board: bool = False,
) -> bool:
    """Use a power. Returns False if it could not be used.

    The body runs once per target. A power with no targets runs once with
    `c.target` set to None, which is what a personal or zone-only power wants.

    `trigger` is the event being answered, for a row the dispatcher is
    offering. The body reads it as `c.trigger` and an interrupt stops it with
    `c.cancel()`.

    `granted_by`/`granted_via` are who handed this use over and through
    which row -- set by `c.grant_attack`, `c.basic` and `c.charge_at`,
    and by nothing else. A swing somebody was *given* was announced as
    an ordinary `mba`, so every card reading "the basic attack granted
    by X" had nothing to tell it apart from a swing taken freely.

    `branch` picks which half of a "Melee or Ranged weapon" line is being
    used. 0 is the printed first one and is what every single-branch row
    gets without asking.

    `augment` is how many power points this use is bought with, for a row
    that declares `augments=` in its header. **Settled here, above
    targeting**, because that is the whole reason the field exists: a
    clause that swaps a melee swing for a close burst cannot be chosen by
    a body that is only called once the targets are already picked. 0 is
    the printed base card and is what every other row in the tree gets.
    """
    from .components import Gear, Powers

    p = get(ref)
    if p is None:
        return False
    # **A granted swing uses the form that stands in for the basic attack.**
    # `basic_options` offered this row because one of its forms carries the
    # permission, and for `p2621` and `p11169` that form is Augment 1 --
    # the base card says nothing about the opportunity window at all. So
    # swinging it at `augment=0` would take a swing the card does not
    # license, and take it free.
    #
    # Resolved here rather than at the four call sites because `basic_options`
    # returns refs and they swing refs: threading a form through the charge
    # menu, `c.basic`, `c.charge_at` and `policy/` would put the same
    # derivation in four places and give a fifth caller a way to forget it.
    # Only when the caller asked for the base form, so an explicit
    # `augment=` from a player is never overridden. #1298.
    if (
        augment == 0
        and p.basic_at
        and 0 not in p.basic_at
        and (opportunity or charge or granted_by >= 0 or granted_via)
    ):
        picked = basic_form(world, actor, p)
        if picked is None:
            return False
        augment = picked
    # A death throe answers the actor's own `Dropped`. It fires *because*
    # the creature has gone down, so the ordinary "can it act?" gate would
    # always refuse it -- which is why no row of that shape had ever fired.
    dying = (
        trigger is not None
        and getattr(trigger, "actor", None) == actor
        and not alive(world, actor)
    )
    # `aimed=` because the caller below has already said who: see the scan in
    # `usable` that this turns off, and `_within_reach` further down, which is
    # the question that replaces it. #429.
    ok, _why = usable(world, actor, p, dying=dying, spent_ok=reentrant,
                      borrowed=borrowed, board=board, ignoring=ignoring,
                      augment=augment, aimed=targets is not None)
    if not ok:
        return False
    # **One weapon for the whole attack, settled before anybody is aimed at.** An
    # attack made inside this one asks for itself, and the hand is put back. #2160.
    gear = world.get(actor, Gear)
    if gear is not None and len(gear.weapons) > 1:
        arm = weapon or (gear.aiming if reentrant else "") or _arm_taken(
            world, actor, p, targets, branch, augment,
            trigger=trigger, charge=charge, reached=reached)
        if arm != gear.aiming:
            with gear.taking(arm):
                return use(
                    world, actor, ref, targets=targets, origin=origin, source=source,
                    spend=spend, ignoring=ignoring, trigger=trigger,
                    opportunity=opportunity, charge=charge, granted_by=granted_by,
                    granted_via=granted_via, branch=branch, augment=augment,
                    variant=variant, weapon=arm, reentrant=reentrant,
                    reached=reached, borrowed=borrowed, board=board)
    # **The points go before the targets are chosen.** An augmented form
    # is a different card -- different reach, different target line -- so
    # everything below has to be told which one is being used, and the
    # spend is what says so. Paid here rather than in the body: a body
    # runs once per target and would pay once per target with it.
    if p.augments:
        from .components import PowerPoints

        pool = world.get(actor, PowerPoints) or world.add(actor, PowerPoints())
        # **An alternative payer, consulted before the pool.** Two cards
        # buy an augment with something that is not power points -- a
        # healing surge, or a point banked in an item -- and this is the
        # only place the cost is ever taken, because the comment below is
        # the binding constraint: the points go before the targets are
        # chosen, so nothing reacting to a declared attack can pay for it
        # afterwards. A `Cast` verb could not have reached this.
        #
        # The row pays its own price and then declares the next augment
        # covered up to a cap, which is why one hold serves both cards
        # whatever they paid with. Spent here so it covers exactly one
        # augment.
        if augment and not pool.take_payer(augment):
            if pool.spend(augment) < augment:
                return False
            from .events import PointsSpent

            world.bus.emit(PointsSpent(who=actor, amount=augment,
                                       left=pool.points + pool.temporary, by=ref))
        if augment:
            pool.augmented[ref] = pool.augmented.get(ref, 0) + augment
        # Recorded for **every** use of an augmentable row, nought
        # included, because "when you augment this" has to be able to tell
        # this use from the last one -- and `augmented`, being the
        # encounter's running total, cannot.
        pool.last[ref] = augment
    # **A one-use item is spent by using it.** Paid here beside the augment
    # spend above and for the same stated reason: once per *use*, where a
    # body runs once per target and would pay once per target with it.
    #
    # Conditional on the used row's **entry** being a ref the creature
    # carries, which is what keeps this out of `UseSpent`'s prohibition --
    # that docstring forbids an event on the ordinary spend because it
    # "would announce every power use in the game and credit every row for
    # merely being used". This reaches only a row that *is* a carried
    # item's own block, and the item leaving the inventory is a state
    # change nothing else records.
    #
    # `entry_of` is the tree's own block-to-entry map, the same one
    # `entry_defect` uses, so `i472p1` finds `i472` without inventing a
    # convention here.
    #
    # **A Property is not a drink, and leaving that out ate the object.**
    # `turns.arm_traits` arms every `action=NONE` row at the start of the
    # fight with `use(..., spend=True)`, so the first draft consumed a
    # carried item whose block is an always-on Property before anybody had
    # touched it -- `i3468` left `carried` during arming, announced as
    # `ItemConsumed(by='i3468x1')`. Found by `replay.py`, on
    # `level-10-full`, and reproduced in nine lines.
    #
    # `action is NONE` is the exact test rather than a broader one: it is
    # the only shape `arm_traits` passes `spend=True` for, since it skips a
    # row with a declared trigger on its own argument. A *triggered*
    # consumable block still spends, which is right -- the potion that
    # works when you are hit is used up by working.
    if spend and p.action is not ActionType.NONE:
        from .components import Gear
        from .events import ItemConsumed

        gear = world.get(actor, Gear)
        if gear is not None and gear.carried:
            item = entry_of(ref)
            if item in gear.carried:
                gear.carried.remove(item)
                world.bus.emit(ItemConsumed(who=actor, item=item, by=ref))
    # `reentrant` is "the attacker repeats the attack": the row has to run a
    # second time inside itself, which is the one case the guard below is
    # wrong about. It is never the default -- the guard exists because two
    # rows can otherwise hand a swing back and forth until the stack dies.
    if not reentrant and (actor, ref) in world.in_flight:
        return False

    # **The printed Effect that runs before the row aims.** See
    # `Power.effect_before`. It is here and not lower because everything
    # below settles the target list, and the whole point of the clause is
    # that the move decides who is in the burst.
    if p.effect_before is not None:
        early = Cast(world=world, me=actor, ref=ref, branch=branch,
                     augment=augment)
        p.effect_before(early)
        # Anything the caller already aimed was aimed from the old square.
        # Re-picked only for an "each" line -- a `count == 1` line is
        # somebody's choice and re-picking would overrule them.
        if (targets is not None and p.target is not None
                and p.target.count > 1):
            targets = None

    # **The pre-targeting window.** Announced here and nowhere else: this
    # is the last point in `use` at which no square has been chosen, which
    # is exactly what `i1997p1` needs to punch a hole in the area of the
    # attack that triggered it rather than the next one. `PowerUsed`
    # carries the squares, so it is already too late by construction, and
    # `AttackDeclared` is later again and fires per target. `#1601`.
    #
    # Gated on the reach being an area or a close one, which is the
    # clause's own scope -- a window named for aiming a blast means
    # nothing on a melee swing. `use` is the hot path and this keeps the
    # emit off almost all of it.
    #
    # Before the `targets is not None` branch rather than inside the
    # `else`, so an explicitly-aimed area gets the same window as an
    # auto-aimed one: a body that passes its own targets has still not
    # settled the *squares*, and `area_of` is what reads the sparing.
    if p.reach_of(branch, augment).kind in AREA_OR_CLOSE and not p.swings:
        from .events import Targeting
        world.bus.emit(Targeting(actor=actor, power=ref, branch=branch,
                                 augment=augment))

    # A shot of a `swings=` row: aimed, and its opening left, when that row was used.
    lent = REGISTRY.get(granted_via) if granted_by == actor else None
    begun = lent is not None and bool(lent.swings)
    if targets is not None:
        chosen = [
            t
            for t in targets
            if begun or (_within_reach(world, actor, p, t, branch, augment,
                             trigger=trigger, charge=charge, reached=reached)
            # **The same predicate `candidates()` uses, for the same reason the
            # reach test is here.** A header saying "one creature grabbed by it"
            # is a restriction on what may be struck, not advice to whoever
            # aims: without this a body passing an explicit target connected
            # with anybody, while the offered list refused all but the victim.
            and _stands_right(world, actor, p.target, t, p.ref))
        ]
        if targets and not chosen:
            return False
    else:
        # **A card that names its own centre gets it before the aim.**
        # `_auto_targets` keeps whichever origin catches the most
        # creatures, which is right for every area power that prints no
        # centre and wrong for the one that does. Resolved here rather
        # than inside the aim so the aim keeps one job. #1474.
        if not origin and p.centred_on == "trigger_target":
            origin = _triggered_centre(world, trigger)
        chosen, origin = _auto_targets(world, actor, p, origin, branch, augment,
                                       source)
        chosen = list(chosen)

    # **Creatures a standing clause says this row ALSO targets.**
    # `Powers.pending_targets` is keyed by the row's ref and written by
    # `Cast.add_target(pending=)`; see that field for why a use which has
    # not begun cannot be reached by the append half of that verb.
    #
    # Unioned in with **no legality test**, deliberately: the card says
    # the attack *also targets* the creature, which is not an invitation
    # to re-ask whether it could have been aimed at. On `i2339p1` the
    # whole point is a creature standing at the blast's own origin, which
    # a close blast would never otherwise cover.
    #
    # After both branches, so a row whose targets were named explicitly
    # gets the addition too -- the printed sentence is about the row, not
    # about how its other targets were chosen. #1524.
    _owed = world.get(actor, Powers)
    if _owed is not None and _owed.pending_targets.get(ref):
        chosen = [*chosen, *(t for t in _owed.pending_targets[ref]
                             if t not in chosen)]
    # **"You cannot be forced to attack an ally under any circumstances."**
    # `cf:cleric-warpriest-f1s8`, and this is the one place the refusal can
    # live: a compelled swing reaches the board through `Cast.grant_attack`
    # *or* `Cast.basic(who=)`, and both pass `granted_by=self.me` into this
    # function. One reader at the choke point, rather than two that could
    # disagree -- the argument `Cast.more_uses` makes against
    # `granted_keywords`' 22 sites.
    #
    # **`granted_by != actor` is what tells forced from chosen**, which the
    # card insists on: *"You can attack an ally if you choose to do so."* A
    # self-grant -- a defender's punishment swing, eight feats' worth -- is
    # the creature's own doing and passes.
    #
    # Refusing here and not earlier is also what the printed sentence
    # wants: *"such an attempt automatically fails, although damage or
    # conditions associated with the effect ... can still affect you."* The
    # forcing row has already done the rest of its work by the time it
    # hands the swing over, so returning False loses the attack and nothing
    # else.
    if granted_by >= 0 and granted_by != actor and p.is_attack and chosen:
        from .components import Mods
        from .events import Note as _Note
        from .query import team as _team

        mods = world.get(actor, Mods)
        if mods is not None and mods.total("no_forced_ally_attack") > 0:
            mine = _team(world, actor)
            if any(_team(world, t) is mine for t in chosen):
                world.bus.emit(_Note(
                    text=f"{actor} cannot be forced to attack an ally"))
                return False
    cast = Cast(
        world=world,
        me=actor,
        ref=ref,
        # The **same** list the loop below walks, not a copy, so a target
        # added mid-run is one the body is then called for.
        targets=chosen,
        origin=origin,
        trigger=trigger,
        opportunity=opportunity,
        charge=charge,
        granted_by=granted_by,
        granted_via=granted_via,
        branch=branch,
        augment=augment,
        variant=variant,
    )
    # **The same hole as the `PowerResolved` emit at the bottom of this
    # function, on the other side of the body.** `cast.used()` announces
    # `PowerUsed`, the dispatcher offers rows to it, and one of those may
    # be a row that this one triggers in turn: two free item blocks each
    # reading "when you use a healing power other than me" handed the use
    # back and forth until the stack ran out. The guard eighteen lines
    # below is the thing meant to stop that and it is set too late to be
    # true for this emit -- so is `powers.note_use`, which means the
    # encounter limit does not stop it either. Taken and released the way
    # the emit below does, and for the same reason: the release has to be
    # in a `finally` or a body that raises leaves the row refused.
    guarded = (actor, ref) not in world.in_flight
    if guarded:
        world.in_flight.add((actor, ref))
    try:
        cast.used()
    finally:
        if guarded:
            world.in_flight.discard((actor, ref))

    if not begun and provokes_for(world, actor, p, branch, augment) and not _survive_provoking(
        world, actor, swung(world, actor, p).ref if p.swings else ref
    ):
        # Stopped before it went off -- stunned by an interrupt, or killed.
        # The power is *not* spent: the action was lost, not used.
        return False

    if spend:
        powers = world.get(actor, Powers)
        if powers is not None:
            if p.once_per_turn or ref in powers.once_per_turn:
                # Beside the two below rather than instead of them: a row
                # can be once-per-turn **and** have uses to count down,
                # which `cf:vampire-f13` is exactly -- two uses an
                # encounter, one a turn.
                powers.note_turn(ref, turn_window(world))
            if p.day_uses is not None:
                powers.per_day[ref] = powers.per_day.get(ref, 0) + 1
                powers.note_round(ref, world.round)
            elif p.usage is not Usage.AT_WILL:
                powers.note_use(ref, world.round)
            elif p.once_per_round or ref in powers.once_per_round:
                # An at-will has no uses to count down, only a round to
                # remember -- and nothing remembered it, so a "1/round"
                # at-will could be used all turn.
                powers.note_round(ref, world.round)

    # A reentrant run finds its own row already marked; leaving the mark
    # standing on the way out is what keeps the guard true for the outer one.
    # **The printed `Check:`, rolled ONCE and before any target.** `#1106`.
    #
    # Here rather than in the body because the body runs once per target:
    # a check rolled there is rolled per creature caught, and a failure on
    # the first cannot stop the second. 11 of the 24 terrain powers print
    # a `Check:` *and* an `Attack:`, so for those the per-target reading
    # is not merely untidy -- it rolls the shove once per victim.
    #
    # **After `cast.used()` deliberately.** The card spends the action and
    # the use whether the check lands or not -- *"Check: Athletics check
    # (hard DC) to shove the rock. Success: ..."* -- so a failure is an
    # attempt that came to nothing, not a refusal. `usable` is where a
    # refusal belongs and this is not one.
    #
    # Returns True on a failure for the same reason: the power was used.
    # The body simply does not run, which is the printed "nothing
    # happens", and `audit.py` sees a row that fired and did nothing on
    # that seed -- which is why its 8 seeds matter for a gated row.
    if p.check is not None:
        from combat_engine.dc import dc as _dc

        from .components import Stats as _Stats

        # Function-local, the way the twin emit at the bottom of this
        # function imports it, and for the file's standing reason: a
        # module-level `events` import here reopens the cycle.
        from .events import PowerResolved

        want = p.check.dc
        if not want:
            stats = world.get(actor, _Stats)
            want = _dc(stats.level if stats else 1, p.check.band)
        # **One roll, whichever of the three forms the card named.** Never
        # two: `affliction.tick`'s first draft rolled one printed check
        # twice -- once per DC -- and a character could clear one and fail
        # the other on different dice. The same trap with the same answer.
        if p.check.ability:
            from .types import Ability as _Ability

            want_ability = next(
                (a for a in _Ability
                 if p.check.ability.lower() in (a.value, a.name.lower())),
                None,
            )
            rolled = (
                want_ability is not None
                and cast.ability_check(want_ability, want)
            )
        elif p.check.skills:
            # **The best of the printed skills, one roll.** The choice is
            # the character's and a player picks their best;
            # `skills.modifier` is the fixed part of each check, so ranking
            # on it ranks the checks. See `Check.skills` for why this is
            # "best" rather than "first".
            from .skills import modifier as _modifier

            pick = max(
                p.check.skills,
                key=lambda one: _modifier(world, actor, one),
            )
            rolled = cast.check(pick, want)
        else:
            rolled = cast.check(p.check.skill, want)
        if not rolled:
            # **`PowerResolved` still fires**, with no rolls and the
            # targets that were aimed at. The power *was* used and came to
            # nothing, so a watcher waiting on the use completing must see
            # it -- and the emit is the same shape as the one at the
            # bottom of this function, deliberately, so a reader diffing
            # the two finds only `rolls`.
            # **Where this use was aimed**, a plain attribute for the
            # reason `Hit.origin` is one -- see `resolve.attack`. `f2152b`
            # pushes everybody the blast touched away from the origin
            # square and had nothing to read: this event carries `actor`,
            # `power`, `targets`, `rolls`, `trigger`, `granted_by` and
            # `granted_via`, and an area's aim is settled by
            # `_auto_targets` before any body runs.
            #
            # Set on **both** emits in this function, which its own note
            # above asks for: *"the emit is the same shape as the one at
            # the bottom of this function, deliberately, so a reader
            # diffing the two finds only `rolls`."* A reader finding the
            # origin on one path and not the other is this component's
            # commonest bug. #1426.
            _done = PowerResolved(
                actor=actor, power=ref, targets=list(chosen), rolls=[],
                trigger=trigger,
                granted_by=granted_by, granted_via=granted_via,
            )
            _done.origin = tuple(sorted(cast._origin_squares(actor)))
            world.bus.emit(_done)
            return True

    fresh = (actor, ref) not in world.in_flight
    world.in_flight.add((actor, ref))
    world.running.append(cast)
    rolls: list[Any] = []
    # **Every attack roll before any damage, for an area or a
    # several-targets line.** Camille's ruling on `#1394`:
    #
    # > *"every attack roll before any damage for an area or a
    # > several-targets line -- blast, burst, 'N creatures within M' --
    # > and not for a sequential one, where the second attack is
    # > conditional on the first having hit."*
    #
    # The loop below calls one body per target and the body does both the
    # attack and the damage, so this cannot be had by reordering it: a
    # Python function does not come apart. `Cast.deferring` makes
    # `c.damage` **queue**, and the queue is paid in the `finally` once
    # every target has been swung at.
    #
    # `everyone` is the area deciding -- blast, burst, wall -- and
    # `count > 1` is the printed *"N creatures within M"*. A **sequential**
    # line is neither: a secondary attack conditional on the primary is a
    # branch or a second body, and each use resolves its own targets, so
    # nothing here touches it. That is the half of the ruling that says
    # when NOT to do this.
    #
    # Two heroic rows are only expressible in this order and both said so
    # in their own notes: `f1123` (*"+2 to that power's damage rolls"* on
    # hitting two or more -- the first target's damage was already paid
    # when the second hit became known) and `f715` (*"reroll the attack
    # rolls against every target"* -- the others were resolved by the
    # time the reroll happened).
    deferred_here = bool(p.target is not None
                         and (p.target.everyone or p.target.count > 1))
    if deferred_here:
        cast.deferring = True

    def pay_up() -> None:
        # Cleared first, so the `c.damage` inside each thunk applies instead of
        # queueing itself again. A body that raised must not leave the queue standing
        # on the next use of the same row, so the `finally` asks as well.
        if deferred_here:
            cast.deferring = False
            cast._spared.clear()
            cast._moved.clear()
            owed, cast._deferred = list(cast._deferred), []
            for pay in owed:
                pay()

    # A row that finds its own targets in its body was aimed at nobody.
    one = settle.begin(world, actor, chosen if p.target.count else (),
                       many_at_once(p, branch, augment))
    try:
        if not chosen:
            p.body_of(branch)(cast)
        landed = False
        # By index rather than by iterator: `chosen` is `cast.targets`, and a
        # row answering this one may lengthen it while it is being walked.
        i = 0
        while i < len(chosen):
            t = chosen[i]
            cast.index = i
            i += 1
            # **A row whose target line names the dead is not asking about
            # a creature that *became* invalid.** `#1124`.
            #
            # `targetable` is `alive or Scenery`, and it is a re-check: the
            # pool was chosen by `candidates`, which honours the printed
            # target line, so this exists to drop a target that stopped
            # being one between being chosen and being run -- killed by the
            # first square of a burst, most often.
            #
            # For a card printing "one dead ally" that re-check is wrong in
            # the one case the card is about. The body was skipped for
            # every target and the row **still returned True and emitted
            # `PowerResolved`** -- a successful use that did nothing, with
            # no raise and nothing in the log to read.
            #
            # Exactly the fault `targetable`'s own docstring records
            # happening once before: *"a row aimed at a crate was dropped
            # between being chosen and being run without a word."* Scenery
            # was added to `targetable` then; the dead cannot join it the
            # same way, because a target killed mid-resolution must still
            # be dropped -- so the question is about this row's target line
            # rather than about the creature.
            if not targetable(world, t) and not _wants_the_dead(p, augment):
                continue
            cast.target = t
            cast.result = None
            del cast.swings[:]
            cast._spared.clear()
            cast._moved.clear()
            try:
                p.body_of(branch)(cast)
            except OutOfReach:
                cast.note(f"{ref}: the move did not bring it into reach")
            except AttackLost:
                pass  # said when it was lost
            # **Every swing the body made, not the last one it happened to
            # leave behind.** `cast.result` is written by `Cast.attack`, the
            # single funnel every attack roll goes through, so a body with
            # two roll sites overwrote the first and this sampled one entry
            # for two swings.
            #
            # `rolls` then said one result per *target*, where
            # `PowerResolved.rolls` is documented as every `AttackResult`
            # the use produced -- which is what "reroll every attack roll
            # you made with this power" has to be handed. Measured on a
            # two-swing power: two `AttackRolled` on the bus, one entry
            # here.
            #
            # And `landed` came off the same field, which is the part that
            # reached a player: a RELIABLE power is refunded below when
            # nothing landed, so a daily whose primary **hit** and whose
            # off-hand missed was handed back, because the miss was what
            # `result` ended as. Reproduced in all four cells; the one that
            # passed was "primary misses, off-hand hits", because there the
            # hit is last and survives. #810.
            made = list(cast.swings)
            if not made and cast.result is not None:
                # `c.use_power` sets `result` off the inner use's
                # `PowerResolved` without going through `Cast.attack`, so
                # it leaves no swing here. Kept as the fallback rather than
                # also appending there: those rolls belong to the inner
                # use's own announcement, and folding them into this one
                # would be a second change wearing this one's clothes.
                made = [cast.result]
            rolls.extend(made)
            landed = landed or any(r.hit for r in made)
        pay_up()
        # Whoever waited for the hit to be over answers now, before the use is. #2453.
        settle.play(one)
    finally:
        # **Paid before `world.running` is popped and before `PowerResolved`.**
        # A queued blow is still this use's damage, so everything reading
        # `dsl.running()` -- credit, the laying ref, a rider asking which
        # power dealt it -- has to see the same answer it would have seen
        # had the blow been immediate.
        try:
            pay_up()
        finally:
            settle.end(world, one)
        world.running.pop()
        if fresh:
            world.in_flight.discard((actor, ref))

    # **The use is over.** `PowerUsed` was announced before the body ran,
    # which is right for "when you use a power" and wrong for anything
    # reading a consequence -- a row repeating another resolved its
    # repeat before the first one's effects, and a row wanting every
    # attack roll a use made had only the last one to look at.
    from .events import PowerResolved

    # **Still holding the in-flight mark.** The guard above refuses to run
    # a row that is already running, and the `finally` releases it one
    # line before this emit -- so a row declared on `PowerResolved` and
    # triggered by its own caster answered its *own* resolution: firing
    # is a use, which resolves, which offers it again. The traceback
    # surfaced inside `query.can_act`, so it read as an engine fault
    # rather than a content one, and it accounted for thirty rows.
    #
    # Re-taken around the emit rather than moved inside the `try`,
    # because the release has to stay in a `finally`: a body that raises
    # must not leave the mark standing, or the row is refused for the
    # rest of the fight and looks merely unused.
    if fresh:
        world.in_flight.add((actor, ref))
    try:
        # The same attribute as the early emit above, and for the reason
        # that note gives: both paths or neither.
        _done = PowerResolved(
            actor=actor, power=ref, targets=list(chosen), rolls=rolls,
            trigger=trigger,
            granted_by=granted_by, granted_via=granted_via,
        )
        _done.origin = tuple(sorted(cast._origin_squares(actor)))
        world.bus.emit(_done)
    finally:
        if fresh:
            world.in_flight.discard((actor, ref))

    # Reliable: a daily that misses everything is not spent. The keyword was
    # declared and nothing read it, so the two fighter dailies that carry it
    # were costing a use per miss -- which is the entire point of the word.
    if spend and Keyword.RELIABLE in keywords_of(world, actor, p) and not landed:
        powers = world.get(actor, Powers)
        if powers is not None:
            powers.unuse(ref)
    return True


def _survive_provoking(world: World, actor: int, ref: str) -> bool:
    """Open an opportunity window for everyone standing next to the caster.

    Returns False if the caster cannot finish what it started -- an
    opportunity attack interrupts, so one that stuns or drops the caster
    stops the power rather than merely hurting them on the way.
    """
    from .components import Position
    from .query import can_act
    from .query import squares as occupies

    reach = world.grid.around(occupies(world, actor), 1)
    # **The other side test, and it has to move with `movement.step`'s.**
    # A stance reading "your allies provoke opportunity attacks from you"
    # that covered a walk and not a ranged power would be half a clause
    # looking finished -- so the watcher set is built the same way here:
    # everyone who threatens, filtered by side, plus whoever has opted in.
    from .query import provoked_by_allies

    watching = set(enemies(world, actor)) | {
        # The opt-in dict rather than every creature on the board: it names
        # exactly the candidates and is empty almost always, where
        # `creatures(world)` would be a full scan on every ranged use.
        watcher for watcher in world.ally_provokers
        if provoked_by_allies(world, watcher, actor)
    }
    for foe in sorted(watching):
        pos = world.get(foe, Position)
        if pos is not None and pos.squares & reach:
            # Parked on the world for the emit, so `resolve.attack` can carry it into
            # the attack context: "an opportunity attack you provoke when using a
            # ranged or an area power" is printed on four of #880's five rows.
            window = _opening(world, actor, ref, foe)
            # Saved and restored rather than cleared, because windows nest
            # -- see `movement.step`, where the same plant found it.
            prior = world.provocation
            world.provocation = window
            try:
                world.bus.emit(window)
            finally:
                world.provocation = prior
    return can_act(world, actor)


def _triggered_centre(world: World, trigger: Any) -> Square | None:
    """The square of the creature a trigger was about. `#1474`.

    `i1531p1` centres its burst *"on the ally hit by the triggering
    attack"*, so the centre is the trigger's **target** and not its
    actor: the event is somebody else being hit.

    `None` when the trigger carries no target or the creature has no
    square -- a power that cannot find its printed centre falls back to
    the ordinary aim rather than refusing, which keeps it weaker than its
    card and never stronger.
    """
    if trigger is None:
        return None
    from .query import squares as _squares_of

    who = getattr(trigger, "target", None)
    if not isinstance(who, int):
        return None
    held = _squares_of(world, who)
    return min(held) if held else None


def _auto_targets(
    world: World, actor: int, p: Power, origin: Square | None, branch: int = 0,
    augment: int = 0, source: frozenset[Square] | None = None,
) -> tuple[list[int], Square | None]:
    """Who this power lands on when the caller did not say, and where it aimed.

    An area power with no origin would otherwise centre on the caster's own
    square, which catches almost nothing and is never what was meant. The
    interface and any policy always pass an origin; this is the default for
    everything else, and it aims where the power does most.

    The aim comes back with the targets, and for a while it did not. The
    caster's `origin` stayed None while the targets were the ones standing
    round the square this picked, so a burst that leaves a zone behind
    dropped the zone on the caster's own feet and the damage somewhere else
    entirely. Two answers to "where is this power" is one too many.
    """
    want = target_of(world, actor, p, augment)
    # The reshaped kind: whether an origin must be chosen before targets is
    # the same question `_can_land` asks, and takes the same answer. #894.
    if origin is None and reach_of(world, actor, p, branch, augment).kind in (
            "area_burst", "close_blast"):
        best: list[int] = []
        chosen: Square | None = None
        for aim in aim_points(world, actor, p, augment, source):
            hit = candidates(world, actor, p, aim, branch, augment, source)
            if len(hit) > len(best):
                best, chosen = hit, aim
        if best:
            return pick_targets(world, best, want), chosen
    pool = candidates(world, actor, p, origin, branch, augment, source)
    return pick_targets(world, pool, want), origin
