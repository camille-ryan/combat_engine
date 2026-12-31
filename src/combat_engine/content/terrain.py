"""Dressing a board with something to fight over.

Every real board in the repository is bare. `Grid` has carried
`blocking`, `difficult` and `elevation` for a long time, `api/render`
already ships the first two to the client, and the only board that ever
sets any of them is the audit harness. So cover, concealment, hiding and
difficult terrain were all modelled and none of them ever came up in a
fight.

Laid from the encounter's own seed, so a board is reproducible from the
same two numbers everything else is: the fight is still decided by one
generator and `--seed 7` is still `--seed 7`.

Deliberately sparse. The point is that cover exists somewhere, not that
the room is a maze -- a board too full of it stops the two sides ever
meeting, which is its own kind of wrong fight.

Traps are laid here too, for the same reason and under the same rule.
`Trap` was a component nothing ever constructed, so the rows that give a
bonus to defences against one, and the row that arms the traps in an
area, were asking about a thing no board had.
"""

from __future__ import annotations

import json
from collections.abc import Collection
from collections.abc import Set as AbstractSet
from random import Random
from typing import Any

from combat_engine.engine import AC, FORT, REF, WILL, World, traps
from combat_engine.engine.components import (
    Condition,
    Defences,
    Defenses,
    Health,
    Ident,
    Initiative,
    Position,
    Scenery,
    Trap,
)
from combat_engine.engine.durations import When
from combat_engine.engine.events import (
    EnterSquare,
    ObjectPlaced,
    RoundStart,
    TurnStart,
)
from combat_engine.engine.grid import Square
from combat_engine.engine.movement import place
from combat_engine.engine.traps import suppressed
from combat_engine.engine.types import DamageType, Size

#: What rough going is made of. `Grid.difficult` carries a label and
#: `c.ignores_difficult(kind)` reads it, so a board where every rough
#: square says the same word leaves a row that is at home in mud with
#: nothing to be at home in. Weighted, so the labelled kinds are the
#: exception a row can be exempt from rather than the whole floor.
_ROUGH = ("rubble", "rubble", "mud", "shallow water")

#: What a dressed board's floor is made of, for `Grid.ground`. Stone and
#: earth twice over because a dungeon or a field is what most fights are
#: had on, and the two are what the cards asking about a surface name.
#:
#: Every word must be in `grid.SURFACE_WORDS` or the board's floor is a
#: material no gate can match -- a silent dead gate rather than a raise,
#: because `c.surface` validates the words a *row* asks for and not the one
#: the board carries. `drivers.board_surface` asserts the containment, which
#: is the half a reader of this tuple cannot check.
_GROUND = ("stone", "stone", "earth", "earth", "wood", "sand")

#: The word a trap block prints for what it attacks, to the enum. A block
#: that names something else -- or names nothing, which 226 of them do -- is
#: Reflex, which is what a trap attacks when the page does not say.
_DEFENCES = {"ac": AC, "fortitude": FORT, "reflex": REF, "will": WILL}


_TRAP_COLUMNS = (
    "ref, level, perception_dc, attack, defence, damage, damage_types, "
    "initiative, disable_skill, disable_dc, rider, "
    "secondary_attack, secondary_defence, secondary_rider, "
    "shape, size, range, aims, spares, wakes, woken_by, hp, hp_each, body, plain")

#: The older cards whose sentence with the hit points is about the whole trap: once that
#: is broken, the trap is over. The rest print a part of several, and can't be attacked
#: yet (#2579). #2076.
BREAKS = frozenset({
    "t:10", "t:20", "t:22", "t:25", "t:37", "t:39", "t:40", "t:42", "t:45", "t:46", "t:47",
    "t:48", "t:57", "t:58", "t:92", "t:94", "t:96", "t:97", "t:98", "t:141", "t:159", "t:160",
    "t:169", "t:170",
    "t:173", "t:179", "t:205", "t:206", "t:208", "t:263", "t:264", "t:265", "t:266", "t:268",
    "t:270", "t:273", "t:274", "t:278", "t:286", "t:292", "t:299", "t:301", "t:308", "t:316",
    "t:317", "t:319",
    "t:322", "t:356", "t:361", "t:367", "t:368", "t:371", "t:372", "t:373", "t:374", "t:382",
    "t:383", "t:385", "t:415", "t:421", "t:429", "t:445", "t:461", "t:467", "t:468", "t:469",
    "t:470", "t:472",
    "t:479",
    "t:484", "t:510", "t:511", "t:512", "t:513", "t:514", "t:515", "t:516", "t:522", "t:528",
    "t:529", "t:531",
})
#: And those where it is one square of it.
BREAKS_BY_SQUARE = frozenset({
    "t:14", "t:29", "t:67", "t:86", "t:198", "t:259", "t:311", "t:365", "t:366", "t:375", "t:376",
    "t:397", "t:398", "t:414", "t:431", "t:446", "t:471", "t:490", "t:524", "t:527",
})
#: Stat blocks whose hit points are one part's of several, or that need more than this.
NOT_YET_BROKEN = frozenset({"t:902", "t:1023", "t:1103"})
#: What a trap does as it breaks, in the words of `traps._breaks`. #2579.
WHEN_BROKEN: dict[str, tuple[tuple[Any, ...], ...]] = {
    "t:25": (("attack", {"shape": "burst", "size": 8, "damage_types": ("radiant",),
                         "on_a_hit": (("stunned", "save"),)}),),
    "t:37": (("attack", {}), ("rubble", 3)),
    "t:42": (("attack", {"defence": "reflex", "damage": "2d10+5",
                         "on_a_hit": (("push", 2),)}),),
    "t:86": (("rubble", 1),),
    # The last of its eight attacks, whose petrifying has no save this time.
    "t:92": (("attack", {"defence": "reflex", "on_a_hit": (("hold", "slowed", "save", {
        "worse": ("hold", "immobilized", "save", {"worse": ("petrified", "fight")})}),)}),),
    "t:160": (("attack", {}),),
    "t:169": (("attack", {}),),
    "t:263": (("attack", {}), ("rubble", 5)),
    "t:268": (("attack", {"defence": "reflex", "damage": "2d10+5",
                          "on_a_hit": (("push", 2),)}),),
    "t:273": (("attack", {}),),
    "t:292": (("attack", {"shape": "burst", "size": 8, "damage": "4d10+5",
                          "damage_types": ("radiant",),
                          "on_a_hit": (("stunned", "save"),)}),),
    "t:356": (("falls",),),
    "t:361": (("attack", {}),),
    "t:421": (("attack", {"shape": "burst", "size": 8, "damage_types": ("radiant",),
                          "on_a_hit": (("ongoing", 30, "radiant"),)}),),
    "t:431": (("rubble", 0),),
    "t:445": (("attack", {"shape": "burst", "size": 8,
                          "damage_types": ("radiant",),
                          "on_a_hit": (("stunned", "save"),)}),),
    "t:1032": (("attack", {}),),
    "t:1055": (("attack", {"shape": "burst", "size": 2}),),
    "t:1107": (("free", ("damage", "bloodied value", ""), ("dazed", "save")),),
    "t:1115": (("attack", {}),),
}
#: And what an attack on it brings, in the words of `traps._answers`.
WHEN_STRUCK: dict[str, tuple[tuple[Any, ...], ...]] = {
    "t:385": (("attack",),),
    "t:415": (("draws", 2),),
    "t:429": (("attack", {"shape": "ranged", "range": 10, "size": 0, "defence": "will",
                          "damage": "1d8+4", "damage_types": ("psychic",),
                          "on_a_hit": ()}),),
    "t:467": (("wake",),),
    "t:469": (("hurts", 5, "psychic", 5),),
}
#: The powers that aren't plain skill at arms.
_MAGIC = ("arcane", "divine", "primal", "psionic", "shadow", "elemental")
_ENERGY = ("cold", "fire", "lightning", "necrotic", "radiant", "thunder")
#: *"It then enters the initiative order directly after the creature that triggered it,
#: attacking each round"*: where it comes and for how many turns, for `traps.keeps_on`.
GOES_ON: dict[str, tuple[str, int]] = {
    "t:53": ("after", 0),
    "t:56": ("after", 0),
    "t:67": ("after", 0),
    "t:189": ("after", 5),
    "t:138": ("after", 3),    # four rounds, the first among them
    "t:194": ("after", 0),
    "t:206": ("first", 0),
}
#: What sets off a card that waits for more than a step on its square, or for something
#: else altogether, in the words of `traps.listen`. #2252.
WOKEN_ON: dict[str, tuple[tuple[Any, ...], ...]] = {
    "t:53": (("opens", ("picked",)),),
    "t:56": (("opens", ("broken",)),),
    "t:100": (("opens", ()),),
    "t:138": (("opens", ()),),
    "t:143": (("opens", ()),),
    "t:364": (("opens", ()),),
    "t:487": (("opens", ()),),
    "t:1067": (("step",), ("opens", ()), ("again", "turn")),
    "t:1076": (("opens", ()),),
    "t:1078": (("step",), ("opens", ()), ("again", "turn")),
    "t:1146": (("opens", ()),),
    "t:23": (("step",), ("uses", ("arcane",), 0), ("again", "turn")),
    "t:77": (("uses", _MAGIC, 0), ("caught", _MAGIC), ("again", "turn")),
    "t:91": (("uses", (*_ENERGY, "acid", "force", "poison", "psychic"), 0), ("again", "turn")),
    "t:156": (("bloodied", False),),
    "t:169": (("uses", _ENERGY, 10), ("struck", _ENERGY, 10), ("at once",), ("same type",)),
    "t:199": (("bloodied", True),),
    "t:273": (("uses", _ENERGY, 10), ("struck", _ENERGY, 10), ("at once",), ("same type",)),
    "t:275": (("bloodied", True),),
    "t:306": (("uses", ("arcane",), 0),),
    "t:310": (("attacks", None),),
    "t:351": (("caught", ("fire", "lightning")),),
    "t:356": (("broken",),),
    "t:357": (("caught", ()),),
    "t:382": (("uses", ("fire", "radiant"), None),),
    "t:409": (("leaves",), ("attacks", 0), ("struck", (), 0), ("again", "turn")),
    "t:416": (("step",), ("uses", ("arcane",), 3), ("again", "turn")),
    "t:468": (("hurt", 1, "demon"), ("again", "round")),
    "t:1043": (("ends", 1), ("again", "turn")),
    "t:504": (("uses", (*_MAGIC, "item"), 0), ("again", "turn")),
    "t:506": (("uses", (*_MAGIC, "item"), 3), ("again", "turn")),
    "t:1005": (("step",), ("uses", ("arcane",), 0), ("again", "turn")),
}
#: The other attacks of a card that prints more than one, in the words of `traps.also`,
#: with what is different from the first. #2110.
ALSO: dict[str, tuple[tuple[Any, ...], ...]] = {
    "t:29": (("near", {"shape": "melee", "size": 1, "attack": 9, "damage": "2d6+5",
                       "on_a_hit": (("hold", "immobilized", "fight", {"escape": 16}),)}),),
    "t:147": (("starts", 1, "turn", {"shape": "melee"}),),
    "t:283": (("then", {"shape": "burst", "size": 2, "defence": "fortitude",
                        "damage_types": ("thunder",), "on_a_hit": (("prone",),),
                        "half_on_a_miss": True}),),
    "t:461": (("enters", 1, "turn", {"shape": "melee"}),),
    "t:521": (("starts", 0, "turn", {
        "defence": "fortitude", "damage": "4d6+3", "on_a_miss": (),
        "on_a_hit": (("hold", "restrained", "fight", {"escape": 19}),)}),),
    "t:944": (("enters", 0, "turn", {"shape": "melee", "defence": "fortitude",
                                     "damage": "2d8+9"}),),
    "t:1033": (("enters", 1, "once", {
        "shape": "burst", "size": 1, "attack": 6, "defence": "reflex", "damage": "2d6+10",
        "on_a_hit": (("prone",),), "half_on_a_miss": True}),),
    "t:1043": (("stays", 10, "turn", {"shape": "ranged", "range": 10}),),
    "t:1141": (("leaves", 1, "turn", {}),),
}
#: A card with several kinds of one trap: each on the board is one of them.
ONE_OF: dict[str, tuple[dict[str, Any], ...]] = {
    "t:431": (
        {},
        {"defence": "reflex", "damage": "", "rider": (0, ""),
         "on_a_hit": (("hold", "immobilized", "save", {}),),
         "on_a_miss": (("slowed", "turn"),)},
        {"defence": "reflex", "damage": "", "rider": (0, ""), "on_a_hit": (("prone",),)}),
    "t:1104": (
        {"shape": "burst", "size": 1},
        {"aims": "nobody"},     # only a noise
        {"shape": "ranged", "range": 5, "attack": 6, "defence": "ac", "damage": "1d8+3"},
        {"shape": "melee", "size": 1, "attack": 6, "defence": "ac", "damage": "1d8+4"}),
}
#: The damage is of a kind rolled each time.
ANY_TYPE = {"t:944": ("acid", "cold", "fire", "force", "lightning", "thunder")}
#: Those that attack only somebody bloodied, and those that are gone once nobody is.
ONLY_BLOODIED = frozenset({"t:156"})
WHILE_BLOODIED = frozenset({"t:199", "t:275"})
#: A haze that lies round its middle and attacks all in it or beside it, where the card's
#: "Area burst 10" was read as a shot. Its middle can be hit once it is set off.
_HAZE = {"shape": "burst", "size": 11, "range": 0, "hit_awake": True}
#: What a card says of the trap that no column holds.
ALSO_IS: dict[str, dict[str, Any]] = {
    "t:169": _HAZE, "t:273": _HAZE, "t:301": {"slow_escape": True},
    "t:138": {"lies": frozenset()}, "t:147": {"rough": 1},
    "t:142": {"disable_skill": "thievery", "disable_dc": 28, "grows": (
        ("enters", 1, "turn", {"shape": "melee"}), ("starts", 1, "turn", {"shape": "melee"}))}}
#: *"The burst area becomes difficult terrain"*, and how long, in `Trap.roughens`'s words.
#: Not here: `t:406` is never laid, `t:64` prints no size, and the burst of `t:317`, `t:401`
#: and `t:402` comes with an attack nothing makes yet. #2734.
ROUGHENS = {
    "t:19": "fight", "t:120": "wakes", "t:138": "fight", "t:147": "wakes",
    "t:172": "fight", "t:301": "fight", "t:307": "fight",
    "t:356": "fight", "t:519": "fight", "t:901": "fight", "t:944": "turn",
    "t:1018": "fight", "t:1019": "fight", "t:1027": "fight", "t:1088": "fight",
    "t:1098": "fight", "t:1150": "fight"}
#: The one kind of damage that hurts it.
HURT_ONLY_BY = {"t:67": "radiant", "t:198": "radiant", "t:471": "fire"}
#: The kinds of attack that do it half damage.
HALF_FROM = {"t:397": ("melee", "ranged"), "t:398": ("melee", "ranged"),
             "t:513": ("ranged",), "t:514": ("ranged",)}
#: No attack reaches a defence the card has none of.
_OUT_OF_REACH = 99


def _embody(world: World, eid: int, printed: dict) -> None:
    """Let a trap be attacked, if its card says what that takes. #2076."""
    from combat_engine.content.loader import _by_type

    ref, said = printed["ref"], json.loads(printed.get("body") or "null")
    whole = ref in BREAKS or (printed.get("hp") is not None and ref not in NOT_YET_BROKEN)
    if said is None or not (whole or ref in BREAKS_BY_SQUARE):
        return
    level = world.scaling.printed_monster(printed["level"] or 1)
    trap = world.need(eid, Trap)
    trap.when_broken, trap.when_struck = WHEN_BROKEN.get(ref, ()), WHEN_STRUCK.get(ref, ())
    traps.give_body(world, eid, (
        Health(max_hp=said["hp"], dies_at_zero=True),
        Defenses(values={d: said[key] - level if said[key] is not None else _OUT_OF_REACH
                         for d, key in ((AC, "ac"), (FORT, "fort"), (REF, "ref"),
                                        (WILL, "will"))}, scale="monster"),
        Defences(
            resist=_by_type(json.dumps(said["resist"])),
            vulnerable=_by_type(json.dumps(said["vulnerable"])),
            immune={d for d in DamageType if d.value != HURT_ONLY_BY[ref]}
            if ref in HURT_ONLY_BY else
            {DamageType(w) for w in said["immune"] if w in DamageType._value2member_map_},
            immune_conditions=frozenset(Condition)),
    ), no_miss=said["no_miss"], half_from=HALF_FROM.get(ref, ()))
    trap.each_square = ref in BREAKS_BY_SQUARE or (
        "square" in (printed.get("hp_each") or ""))



def named_trap(ref: str) -> dict | None:
    """One printed trap by its ref, or None if it cannot be armed.

    None for a ref nobody knows, for a row with no attack, and for one with no damage
    unless `ON_A_HIT` says what it does instead: `arm` would invent the number. #2002.
    """
    from combat_engine.db import game

    row = game().execute(
        f"SELECT {_TRAP_COLUMNS} FROM trap WHERE ref = ? "
        "AND attack IS NOT NULL", (ref,)).fetchone()
    return dict(row) if row and (row["damage"] or ref in ON_A_HIT) else None


def lay_named(
    world: World, refs: list[str], seed: int, *,
    awake: AbstractSet[str] = frozenset(), spares: AbstractSet[str] = frozenset(),
) -> None:
    """Arm these printed traps when the fight starts, between the two sides.

    A page says where its traps are and our boards are not its map, so each
    goes on a free square of the scene's own draw. **Its own stream**, so a
    board with traps named keeps the floor it had without them. #2002.

    `awake` are the refs that act from the first round, whatever their card waits for,
    and `spares` the ones that leave the scene's monsters alone. #2250.
    """
    pick = Random(seed ^ 0x7A4B5)
    width, height = world.grid.width, world.grid.height
    spare = _band(0, 4, height) | _band(width - 4, width, height)

    def lay(_: RoundStart) -> None:
        for ref in refs:
            row = named_trap(ref)
            square = _open(world, pick, spare)
            if row is None or square is None:
                continue
            spare.add(square)
            eid = arm(world, square, level=row["level"] or 1, pick=pick, printed=row)
            if ref in spares:
                traps.spare_foes(world, eid)
            if ref in awake:
                traps.wake(world, eid)

    world.bus.on(RoundStart, lay, once=True)


def printed_trap(level: int, pick: Random | None = None) -> dict | None:
    """A printed trap worth this board's level, or None if the table is unread.

    Bounded by level so a level-1 floor cannot arm a paragon-tier trap, and
    **drawn from every eligible row** rather than taking the first: a
    deterministic pick gave every board in the game the same trap, which is
    the shape of the bug this whole change is about -- one invented answer
    standing in for 631 real ones.

    `pick` is the board's own generator, so a board is still reproducible
    from its seed. Without one the lowest eligible row is taken, which is
    what a caller with no seed deserves and is at least in range.

    Rows whose Hit line named no dice are excluded: they would fall back to
    the invented curve for half their numbers.

    Returns a plain dict rather than a component, so `arm` stays the only
    thing that knows which columns it wants.
    """
    from combat_engine.db import game

    try:
        rows = list(game().execute(
            f"SELECT {_TRAP_COLUMNS} FROM trap "
            "WHERE attack IS NOT NULL AND level IS NOT NULL "
            "AND damage IS NOT NULL AND level <= ? ORDER BY level DESC, ref",
            (max(1, level),),
        ))
    except Exception as why:     # no database, or a build without the table
        # A missing column is an old database under new code. Said out loud,
        # because the fallback is made-up numbers on every board. #2005.
        if "no such column" in str(why):
            raise RuntimeError(
                f"data/game.db is older than this code ({why}): rebuild it"
            ) from why
        return None
    if not rows:
        return None
    # Within a tier rather than across all of them: a level-10 board should
    # not arm a level-1 pit just because the draw landed there.
    top = rows[0]["level"]
    tier = [r for r in rows if r["level"] >= min(top, max(1, level - 2))]
    chosen = pick.choice(tier) if pick is not None else tier[0]
    return dict(chosen)


def _flood(world: World, pick: Random, spare: set[Square]) -> None:
    """Put one body of deep water on an aquatic board. `#1449`.

    **One pool rather than scattered squares**, because `i3199p2` freezes
    *contiguous* squares of it: a scatter of singles would cap every
    freeze at one square however good the wand is, which would read as a
    working row paying a tenth of its card.

    Grown by breadth-first walk from one seed square, away from the two
    starting bands, so the two sides are not standing in it when the
    fight begins -- the same reason `dress` keeps its pillars out of
    them, and a sharper one here: a creature that starts in deep water
    pays the surcharge on its first step every round.

    Nine squares, which is a pool worth routing around on the 20-odd
    square boards this dresser builds and small enough to leave a dry way
    past. Not a share of the floor, because a liquid square is priced in
    the movement path and a quarter of a board being wet changes every
    path on it.
    """
    from combat_engine.engine.grid import neighbours

    width, height = world.grid.width, world.grid.height
    for _ in range(12):
        seed = (pick.randrange(width), pick.randrange(height))
        if seed not in spare and seed not in world.grid.blocking:
            break
    else:
        return
    pool = [seed]
    seen = {seed}
    queue = [seed]
    while queue and len(pool) < 9:
        here = queue.pop(0)
        for nxt in sorted(neighbours(here)):
            if len(pool) >= 9:
                break
            if (nxt in seen or nxt in spare
                    or not world.grid.inside(nxt)
                    or nxt in world.grid.blocking):
                continue
            seen.add(nxt)
            pool.append(nxt)
            queue.append(nxt)
    for sq in pool:
        world.grid.liquid[sq] = "water"
        # Deep water is not *also* rough going -- `World.crossing` takes
        # the larger of the two and would charge the same either way, but
        # a `"shallow water"` label left under a pool would answer True
        # to `c.ignores_difficult("shallow water")` and let a wading
        # waiver pay for a walk on water.
        world.grid.difficult.pop(sq, None)


def dress(
    world: World, seed: int, *, density: float = 0.06, level: int = 1,
    traps: int | None = None, solid: Collection[Square] | None = None,
) -> None:
    """Put pillars, rough ground and the odd trap on an empty floor.

    `density` is the share of squares that become something, split
    roughly two to one between rough going and hard cover. `level` is
    what a trap on this board is worth; boards are built before anybody
    is spawned, so nothing here can work it out for itself.

    `traps` caps how many are armed, and the caller is `story.cast_list`,
    which is the only thing that knows there is an **encounter budget**.
    Left `None` -- arcade mode, where there is no budget -- the draw below
    stands exactly as it did. #958.

    `solid` is where this room's own pillars go, in place of the drawn ones;
    `None` keeps those. #2057.
    """
    pick = Random(seed ^ 0x7E44A1)
    walls = set(world.grid.blocking)
    width, height = world.grid.width, world.grid.height
    # The two starting bands are left clear. A pillar dropped on top of a
    # creature at setup leaves it Position-present and index-absent --
    # `grid.place` refuses to overwrite, and says so now, but the honest
    # fix is not to put one there.
    spare = {sq for sq in _band(0, 4, height) } | {sq for sq in _band(width - 4, width, height)}
    for _ in range(int(width * height * density)):
        sq = (pick.randrange(width), pick.randrange(height))
        if sq in spare or world.grid.occupant(sq) is not None:
            continue
        if pick.random() < 0.34:
            world.grid.blocking.add(sq)
        else:
            world.grid.difficult[sq] = pick.choice(_ROUGH)

    if solid is not None:
        world.grid.blocking = walls | set(solid)
        for sq in solid:
            world.grid.difficult.pop(sq, None)

    # **Deep water, on an aquatic board only.** `Grid.liquid` is a surface
    # you would go *through*, which `_ROUGH`'s `"shallow water"` is not --
    # that one is wading, and four rows print the other thing. `#1449`.
    #
    # **Gated, and the gate draws nothing when it is False.** Every
    # decision below this point comes out of `pick`, so an unconditional
    # draw would move the rough ground and the trap on every board in the
    # tree and diverge all eight replay fixtures. A dry board therefore
    # must not touch `pick` at all -- not even to discard a roll, which is
    # the trick the trap count above uses for the opposite reason.
    if "aquatic" in getattr(world, "terrain", frozenset()):
        _flood(world, pick, spare)

    # Not every board, and never more than two. A trap is one square the
    # fight has to route around and one attack nobody rolled for, which is
    # the same argument the scatter above makes about cover: a floor with
    # several of them stops the two sides meeting rather than making the
    # crossing cost something.
    #
    # **The draw happens either way**, even when the caller has capped it
    # to nothing: it is one of this dresser's `pick` calls, and skipping
    # it would move every random decision after it, so two boards that
    # differ only in how much budget was left would differ in their rough
    # ground too. Drawn, then cut.
    how_many = pick.choice((0, 1, 1, 2))
    if traps is not None:
        how_many = min(how_many, max(0, traps))
    chosen = [_open(world, pick, spare) for _ in range(how_many)]

    # Laid when the fight starts rather than here. A board is dressed
    # before anybody is standing on it -- which is why the occupancy check
    # above can never fire -- so this is the first moment the floor can be
    # asked whether a square is free. It also keeps a trap's entity id
    # behind every creature's, and an id that shuffles the whole roster is
    # a diff nobody can read.
    def lay(_: RoundStart) -> None:
        for sq in chosen:
            if sq is not None and world.grid.occupant(sq) is None:
                arm(world, sq, level=level, pick=pick)

    world.bus.on(RoundStart, lay, once=True)

    # **Its own keyed stream, drawn last, so no existing board moves.** A
    # `pick.choice` here would shift every random decision made after it and
    # re-roll the rough ground, the pillars and the trap on every board in
    # the game -- the same argument the trap count above makes for drawing
    # and then discarding. Keyed off the same seed, so a board is still
    # reproducible from it.
    #
    # Proved rather than argued: `replay verify` is 8 of 8 across this
    # change, and those fixtures are dressed boards.
    world.grid.ground = Random(seed ^ 0x51DE_0C7A).choice(_GROUND)

    # **Greenery, and the whole point of it is that a printed destination
    # filter has something to find.** `#1613`: `i3504p1` teleports *"to
    # any square containing a plant"* and `c.teleport(into=)` is exactly
    # that filter -- but `dress` constructed **no `Scenery` at all**, so
    # the restriction as printed would empty every destination on every
    # board and the row would stop teleporting. The clause was dropped
    # rather than narrowed, and this is the half that had to change.
    #
    # **`solid=False`, which is what keeps this free.** A non-solid thing
    # gets its `Position.square` set and is **not** indexed into
    # `grid.occupants` -- `put`'s own note, *"a crate blocks its square, a
    # campfire is stood in"* -- so nothing is blocked, no footprint joins a
    # burst, and `squares_of` stays empty for it. `query.scenery` reads
    # `Position` directly rather than the grid index, so the filter finds
    # it anyway. That is the one asymmetry this depends on and it is
    # `query.scenery`'s own construction.
    #
    # **Its own keyed stream, like `ground` above and for the same
    # reason**: a draw out of `pick` here would re-roll the rough ground,
    # the pillars and the trap on every board in the game.
    # **And placed on the first round, not here, which is the trap's own
    # arrangement and for the trap's own reason.** `World.spawn` hands out
    # the next entity id, so a plant placed during dressing takes id 1 and
    # pushes every creature's id up by one -- *"an id that shuffles the
    # whole roster is a diff nobody can read"*, which is why the trap
    # defers. Measured before deferring: all eight replay fixtures
    # diverged at `thing=1`.
    #
    # Registered **after** the trap's own `RoundStart` handler so the ids
    # stay in that order: creatures, then traps, then greenery.
    greens = Random(seed ^ 0x9A1E_7B03)
    how_many_plants = greens.choice((1, 2, 2, 3))
    where = [(greens.randrange(width), greens.randrange(height))
             for _ in range(how_many_plants)]

    def sow(_: RoundStart) -> None:
        for sq in where:
            if sq in spare or world.grid.occupant(sq) is not None:
                continue
            # `kind` is the printed word `c.scenery(kind)` matches on, so
            # it is the one field that has to be right.
            put(world, sq, kind="plant", solid=False)

    world.bus.on(RoundStart, sow, once=True)


def printed_region(level: int = 1, pick: Random | None = None) -> dict | None:
    """A printed hindering region worth this board's tier, or None. `#1039`.

    **The region half of the table, which had no reader at all.** `#1039`
    and `#458` are both about this: 145 terrain rows are in `game.db` and
    before this the whole package read the table in **zero** places -- the
    one `FROM terrain` in the tree was a driver rule counting rows. The trap
    half has had `printed_trap` -> `arm` for a while; the region half had
    nothing, so a printed region could not reach a board by any route.

    **Only the rows that carry damage**, which is 47 of the 121 fantastic
    rows, because `hindering` is the one `Zone` field a database column can
    fill on its own. The other 74 want either a mechanism that does not
    exist yet or a `narrative=` marker, and `#1039`'s comment thread has the
    row-by-row read -- six of the residue are one modifier seam, eight are
    flavour, and two are genuinely novel. Nothing here guesses at them.

    **Bounded by tier, not level**, because that is the column the table
    has: `damage_tier` is 1 for heroic, and a heroic board must not lay a
    paragon region. The root rule is *"the level band does not cross a tier
    boundary"* and this is the same arithmetic one table over.

    `pick` is the board's own generator, so a board stays reproducible from
    its seed; without one the lowest eligible row is taken, which is what a
    caller with no seed deserves and is at least in range. Both choices are
    `printed_trap`'s, deliberately -- the two halves of one table should not
    draw differently.

    Returns a plain dict, so `lay` stays the only thing that knows which
    columns it wants. Again `printed_trap`'s shape.
    """
    from combat_engine.db import game

    tier = max(1, min(3, (max(1, level) + 9) // 10))
    try:
        rows = list(game().execute(
            "SELECT ref, effect, damage, damage_type, damage_tier "
            "FROM terrain "
            "WHERE kind = 'fantastic terrain' "
            "  AND damage IS NOT NULL AND damage != '' "
            "  AND damage_tier IS NOT NULL AND damage_tier <= ? "
            "ORDER BY damage_tier DESC, ref",
            (tier,),
        ))
    except Exception:            # no database, or a build without the table
        return None
    if not rows:
        return None
    return dict(pick.choice(rows) if pick is not None else rows[0])


def lay(world: World, row: dict, squares: set[Square] | frozenset[Square],
        *, until: When = When.ENCOUNTER) -> int:
    """Put a printed region on the floor as a hindering zone. `#1039`.

    **The first casterless `hindering` zone, and it needed an engine move to
    work at all.** `c.zone(hindering=)` wired its burn in `Cast._hinders`,
    which only a row could reach -- so laying one from here would have
    recorded the field and burned nobody, which is this component's named
    *silently false* failure. The handlers now live in `Zones._burns` and
    take the damage policy from the caller. Measured before moving it:
    **zero** content rows call `c.zone(hindering=)`, so `#952`'s facility
    had no caller and this is its first.

    `owner=0`, because nobody laid it. That is not a sentinel creature: it
    is read back only for `deal_damage`'s source, and the floor burning you
    has no attacker. `label` is the **ref**, so the burn is attributed to
    the printed row rather than to a card.

    **`damage_type` may name two types** -- one row prints a region dealing
    damage of two kinds at once -- and this passes the column through
    unchanged. `Zones._burns` falls back to untyped on a word it does not
    recognise rather than raising, which is the right side to fail on for a
    database string: a region that burns untyped is nearer the printed row
    than one that refuses to exist. The two-type case is **not** modelled
    here and wants `deal_damage`'s `dtypes=`, which this path has no way to
    reach yet.
    """
    return world.zones.create(
        0,
        str(row.get("ref") or "terrain"),
        frozenset(squares),
        until,
        hindering=str(row.get("damage") or ""),
        hindering_type=str(row.get("damage_type") or ""),
    )


#: An object's AC, Fortitude and Reflex by size, with its base hit points.
#: **DMG page 65, the "Object Properties" table, read in `resources/` and
#: transcribed cell for cell** rather than derived from anything:
#:
#:     Size        AC/Reflex  Fortitude  base HP  example
#:     Tiny            10         5         5     bottle, book
#:     Small            8         8        10     treasure chest
#:     Medium           5        10        20     door, statue
#:     Large            4        12        40     wagon, vault door
#:     Huge             3        15       100     big statue
#:     Gargantuan       2        20       200     even bigger statue
#:
#: **AC and Reflex are ONE column on the page**, which is why they are one
#: value here rather than two that happen to agree: an object neither
#: parries nor dodges, so the page prices both the same.
#:
#: **And the page prints no Will.** `Defenses.base` answers 10 for a key it
#: does not hold, so an attack against an object's Will reads 10 -- a
#: number the page does not give. Recorded rather than invented: the
#: printed table has three columns and this holds three, and a row aiming
#: at an object's Will is a case 4e does not price.
#:
#: The hit points are **not** applied by `put()`, whose `hp` is the
#: caller's for the reason its own docstring gives -- a module or an
#: objective states what a thing can take. They are kept here because the
#: table is one table and splitting it invites a second transcription.
OBJECT_DEFENCES: dict[Size, tuple[int, int, int]] = {
    Size.TINY: (10, 5, 5),
    Size.SMALL: (8, 8, 10),
    Size.MEDIUM: (5, 10, 20),
    Size.LARGE: (4, 12, 40),
    Size.HUGE: (3, 15, 100),
    Size.GARGANTUAN: (2, 20, 200),
}


def object_defences(size: Size) -> Defenses:
    """The printed defences for an object of that size, flat.

    `scale="none"` is the whole reason this is a component rather than a
    curve: the page gives one number per size and no level term, so
    neither the character build-up nor the monster take-out applies.
    `engine/scaling.py` reads that field.

    **Five rows waited on this and every one said the same thing** --
    *"a `Scenery` carries no defences, so there is nothing for an attack
    against it to roll against: `query.defence` opens
    `world.need(eid, Defenses)`"*. Aiming at an object was already written
    (`Target(objects=True)` unions `query.scenery` into the pool and
    `loose=` is the printed word); what was missing was something to hit.

    An unknown size falls back to Medium -- the middle row and the
    commonest printed example, a door -- rather than raising, because a
    spawner that cannot name a size should still produce a thing that can
    be attacked.
    """
    ac_ref, fort, _hp = OBJECT_DEFENCES.get(size, OBJECT_DEFENCES[Size.MEDIUM])
    return Defenses(values={AC: ac_ref, REF: ac_ref, FORT: fort}, scale="none")


def _item_defences(item_ref: str, size: Size) -> Defenses:
    """DMG page 65 by size, or the card's own number for a magic item.

    Two printed rules, and `object_defences` above is only the first.
    `i1145p1` prints *"use a Reflex defense of 10 + the level of the
    object or effect"* for an unattended magic item -- so a Medium crate
    is REF 5 and a level-10 item is REF 20, and taking the size table for
    both would make every magic item on the floor as easy to hit as a
    door. `#1615`.

    **`FORT` stays the size table's**, because the card gives a Reflex and
    says nothing about anything else -- the same restraint
    `object_defences` shows by not inventing hit points. `AC` follows the
    Reflex, as it does in the size table, where the two share a column.

    An item with no level, or no row at all, falls back to the size table:
    the level is what the printed rule adds to, and a thing without one is
    not the case the sentence is about.
    """
    base = object_defences(size)
    if not item_ref:
        return base
    from combat_engine.db import game

    # `base_level`, which is the column -- there is no `level` on `item`.
    # The ladder's rungs are `item_step`; this is the bottom one, which is
    # the level a thing on the floor was placed as unless a module says
    # otherwise.
    row = game().execute(
        "SELECT base_level FROM item WHERE ref = ?", (item_ref,)).fetchone()
    level = int(row["base_level"]) if row is not None and row["base_level"] else 0
    if not level:
        return base
    return Defenses(
        values={AC: 10 + level, REF: 10 + level, FORT: base.values[FORT]},
        scale="none",
    )


def put(world: World, square: Square, *, kind: str = "object",
        hp: int = 0, size: Size = Size.MEDIUM, fastened: bool = False,
        solid: bool = True, by: int = 0, ref: str = "",
        weight: int = 0, category: str = "", material: str = "",
        from_power: str = "", take_cost: str = "minor",
        item_ref: str = "", takeable: bool = False) -> int:
    """Stand something in the room that no power put there. #988.

    A crate, a statue, a barricade. `Scenery` has been declared and
    documented since `#714` and **constructed nowhere** -- zero call sites
    outside its own definition, which is what `#988` is filed about and
    what kept four encounter objectives unbuildable: destroy the thing,
    carry the thing, escort a ward, protect another.

    **`hp` is what makes it destructible, and it is opt-in.** With `hp=0`
    the thing has no `Health`, which is `Scenery`'s documented default --
    *"no turn, no initiative slot, no vote on whether the fight is over,
    and nothing can attack it"*. A statue nobody can break is the common
    case and costs nothing.

    With `hp`, it gets `Health` so it can be aimed at and broken -- and
    `query.combatants` subtracts `Scenery` for exactly that reason, the
    fourth subtraction after a companion, a barrier and a conjuration.
    Without that subtraction a crate with hit points lands in the
    initiative roster and is asked what it wants to do.

    **No `Side`, ever.** That is what keeps it out of
    `Encounter.winner`'s reckoning: `team()` answers `None` for a thing
    with no side and `None` is discarded, so a crate left standing cannot
    stop a fight ending.

    **`weight` is in pounds and is the caller's too, for the same reason**:
    no printed table gives what a crate weighs, and PHB p223 says outright
    that *"you don't need to calculate the weight ... unless it's likely to
    matter"*. Two rows make it matter -- *"an object that weighs 400 pounds
    or less"* and *"one object you can lift"* -- and `query.lift_limit` is
    the printed threshold they read against (Strength x 20). `0` is **not
    recorded**, never weightless, so a row may not treat an unweighted
    thing as liftable. `#1307`.

    `hp` is the caller's, not a curve: the printed DCs for breaking a thing
    are **flat rather than by level** -- 16 for a wooden door at every tier
    -- so there is no level maths to apply here and inventing one would be
    the fabrication this repo keeps warning about. A module or an
    objective states what the thing can take.
    """
    bits: list[object] = [
        Ident(ref=ref or f"scenery:{kind}"),
        Position(square=square, size=size),
        # `from_power` is the ROW that dropped this, where `by` is the
        # creature. A monster with two object-dropping rows needs the
        # difference: *"recharge this power by picking them up"* is about
        # the thing that power left, and `by` alone names the wrong one.
        # #1641.
        Scenery(kind=kind, fastened=fastened, by=by, weight=weight,
                category=category, material=material,
                from_power=from_power, take_cost=take_cost,
                item_ref=item_ref, takeable=takeable),
        # **The printed defences, so the thing can be attacked at
        # all.** Five rows carried `Scenery.defences` and each said
        # the same: aiming at an object was written and there was
        # nothing to roll against. DMG page 65, by size.
        #
        # **Size-derived, which is right for a crate and wrong for a card
        # that prints a number.** `x2_117` states *"(AC 5)"* and `x2_156`
        # *"all defenses 10"*, and neither is a size default -- so those
        # rows are still blocked, and on the region interface rather than
        # on this call: a printed region is laid with a set of squares and
        # nothing else. `#1393` holds the six markers that come to.
        #
        # The issue number here used to read `#1233`, which is an issue
        # about magic consumables being dealt to nobody. Corrected rather
        # than removed, because a wrong pointer reads exactly like a right
        # one -- which is the fault the root `CLAUDE.md` opens with.
        # **A magic item on the floor gets the card's number, not the
        # size table.** `i1145p1` prints *"use a Reflex defense of 10 +
        # the level of the object or effect"* for an unattended magic
        # item, which is a different printed rule from DMG page 65's
        # by-size row -- a Medium crate is REF 5 and a level-10 item is
        # REF 20. `_item_defences` is where the two part.
        _item_defences(item_ref, size),
    ]
    # **And the `Magic` goes on beside it**, built by the same
    # `chargen.magic_for` that fills `Gear.worn`, so a row reading an
    # unattended item's powers makes the identical read it makes for a
    # worn one rather than a second one for the floor. Here because this
    # is `content/` and the engine may not open `game.db`. `#1615`.
    if item_ref:
        from combat_engine.chargen import _blocks_of, magic_for

        magic = magic_for(item_ref, powers=_blocks_of(item_ref))
        if magic is not None:
            bits.append(magic)
    if hp > 0:
        bits.append(Health(hp=hp, max_hp=hp, dies_at_zero=True))
    eid = world.spawn(*bits)
    if solid:
        place(world, eid, square)
    else:
        # **The square is where it is, not something it owns** -- the
        # conjuration spawner's words, and the same distinction: a crate
        # blocks its square, a campfire is stood in. Setting `Position`
        # without indexing `grid.occupants` is the whole difference, and
        # indexing is what the index is for -- `Position.square` alone
        # leaves `squares_of` empty while the position names the square.
        world.need(eid, Position).square = square
    # **Announced, because a spawn is otherwise invisible.** `Summoned`
    # carries the same argument for a creature: nothing emits on
    # `World.spawn`, so a row whose printed Effect is "you put a thing
    # down" audits SILENT while working. Harmless to the room-dressing
    # callers that predate this -- they run before any listener is armed --
    # and it is what lets a row place one mid-fight and be seen doing it.
    # #1594.
    world.bus.emit(ObjectPlaced(
        actor=by, thing=eid, square=square, thing_kind=kind, by=by,
        ref=ref or f"scenery:{kind}",
    ))
    return eid


#: The traps whose first attack does half damage on a miss, read off each card. #2249.
#:
#: Not here: ten cards where the line belongs to a later attack, which nothing makes
#: yet, one that rolls on a table, and one with no attack bonus. What a miss does
#: beside the damage is `ON_A_MISS`.
HALF_ON_A_MISS = frozenset({
    "t:15", "t:17", "t:19", "t:21", "t:23", "t:28", "t:31", "t:33", "t:34", "t:40", "t:45",
    "t:47", "t:53", "t:56", "t:59", "t:61", "t:62", "t:64", "t:67", "t:71", "t:77", "t:81",
    "t:83", "t:85", "t:87", "t:91", "t:93", "t:96", "t:97", "t:102", "t:109", "t:117", "t:120",
    "t:121", "t:124", "t:126", "t:127", "t:128", "t:129", "t:130", "t:138", "t:143", "t:146",
    "t:156", "t:158", "t:162", "t:163", "t:164", "t:165", "t:169", "t:170", "t:171", "t:173",
    "t:174", "t:180", "t:181", "t:186", "t:209", "t:260", "t:261", "t:265", "t:266", "t:270",
    "t:272", "t:273", "t:274", "t:286", "t:298", "t:302", "t:309", "t:315", "t:326", "t:336",
    "t:337", "t:346", "t:356", "t:364", "t:379", "t:383", "t:393", "t:394", "t:396", "t:401",
    "t:402", "t:408", "t:415", "t:416", "t:418", "t:420", "t:422", "t:424", "t:425", "t:448",
    "t:460", "t:478", "t:501", "t:502", "t:519", "t:523", "t:526", "t:529", "t:901", "t:909",
    "t:925", "t:928", "t:929", "t:930", "t:932", "t:955", "t:1001", "t:1002", "t:1004", "t:1005",
    "t:1010", "t:1013", "t:1017", "t:1018", "t:1019", "t:1020", "t:1021", "t:1025", "t:1027",
    "t:1030", "t:1032", "t:1036", "t:1043", "t:1044", "t:1058", "t:1063", "t:1064", "t:1065",
    "t:1076", "t:1088", "t:1100", "t:1108", "t:1109", "t:1110", "t:1114", "t:1115", "t:1126",
    "t:1127", "t:1132", "t:1146",
})


def _held(words: str, *then: str, last: str = "save", **more: Any) -> tuple[Any, ...]:
    """Held until a save, and each failed save puts the next of `then` in its place."""
    if then:
        more["worse"] = _held(*then, last=last)
        return ("hold", words, "save", more)
    return ("hold", words, last, more)


#: Into a pit: flat on its back, and there the move ends. The damage is the trap's own.
_PIT = (("prone",), ("stop",))

#: "The target returns to the last square it occupied, and its movement ends." Pits.
_BACK = (("back",),)

#: What a hit does after its damage, each read off its card. `traps._play` plays it, and
#: it stands in place of the card's `rider` and `TRAP_CONDITION`. #2573.
#:
#: Some print no damage at all, and one of those is laid only if it is here. #2253. Cards
#: are left out that need words this hasn't got: downhill, toward a named thing, an effect
#: rolled on a table, a teleport.
#:
#: `("roll", 6, (4, step), (6, step))` rolls a d6 and plays the last line it reached,
#: which may hold several steps. It comes last: the card's text reads on from it.
#:
#: `("teleport", "1d4")` is that far in a direction nobody chooses.
#:
#: `("already", "slowed", ...)` stands in place of the rest for a target who already was,
#: and `("spared", ...)` in place of the damage too. #2575.
ON_A_HIT: dict[str, tuple[tuple[Any, ...], ...]] = {
    "t:5": (_held("", burn=(5, "poison")), *_PIT,),
    "t:11": (("spared", "prone", ("over",)), ("prone",),),
    "t:14": (("spared", "bloodied", ("damage", "3d10+5", ""),
              _held("immobilized", last="fight", escape=20)),
             _held("immobilized", last="fight", escape=20),),
    "t:17": (("crit", _held("stunned")),),
    "t:18": (_held("dazed", last="turn", after=_held("dazed", last="turn")),),
    "t:20": (_held("dominated", after=_held("dazed")),),
    "t:22": (("push", 3), ("prone",),),
    "t:23": (_held("dazed"),),
    "t:24": (_held("slowed", last="start", after=_held("immobilized", burn=(15, "psychic"))),),
    "t:25": (_held("stunned", burn=(5, "radiant"), after=_held("dazed")),),
    "t:27": (_held("restrained", last="fight", burn=(3, ""), escape=19),),
    "t:28": (_held("restrained", last="fight", burn=(5, ""), escape=17),),
    "t:29": (("pull", 1), _held("immobilized", last="fight", escape=16),),
    "t:31": (("spared", "prone", ("over",)), ("prone",),
             _held("restrained", last="fight", escape=19),),
    "t:34": (("prone",),),
    "t:36": (("slide", 1), ("prone",),),
    "t:39": (("prone",),),
    "t:40": (_held("blinded", last="turn"),),
    # Neither says how long it slows. As long as the zone the same burst makes.
    "t:42": (("pull", 4), _held("slowed", last="next"),),
    "t:45": (("push", 1),),
    "t:48": (("slide", 3), ("roll", 6, (4, ("prone",)), (6, _held("slowed"))),),
    "t:56": (("push", 1),),
    "t:57": (_held("restrained", escape=18, after=("prone",)),),
    "t:58": (("already", "slowed", ("damage", "1d8", "acid"), _held("slowed", last="trap")),
             _held("slowed", last="trap"),),
    "t:59": (_held("immobilized", last="start"),),
    "t:60": (_held("restrained", after=_held("slowed")),),
    "t:65": _PIT,
    "t:71": (_held("dazed", last="turn"),),
    "t:73": (("spared", "prone", ("over",)), ("prone",),),
    "t:75": (_held("slowed", last="start", after=_held("immobilized", burn=(10, "psychic"))),),
    "t:76": (("push", 3), ("prone",),),
    "t:77": (_held("dazed"),),
    "t:80": (("grab", 19, 10, "fire necrotic"),),
    "t:83": (("prone",),),
    "t:85": (_held("slowed"),),
    "t:86": (("grab", 36),),
    "t:88": (_held("", burn=(10, "")), ("push", 2), ("prone",),),
    "t:89": (*_PIT, ("surge",),),
    "t:92": (_held("dazed", last="turn"),),
    "t:93": (_held("blinded"),),
    "t:97": (_held("immobilized", burn=(10, "")),),
    "t:102": (("crit", ("both", ("prone",), _held("slowed"))),),
    "t:104": (_held("blinded", last="turn",
                    after=_held("", last="turn", less=(2, "attack checks"))),),
    "t:105": _PIT,
    "t:106": (("already", "advantage", ("damage", "2d8", ""), ("prone",)), ("prone",),),
    "t:110": (("already", "slowed", _held("immobilized")), _held("slowed"),),
    "t:111": (("push", 3), ("prone",),),
    "t:112": (("pull", 3), _held("dazed"),),
    "t:114": (("push", 3, "random"), ("prone",),),
    "t:116": (("heal", 10), _held("unconscious", after=_held("weakened slowed")),),
    "t:117": (_held("", burn=(5, "psychic")), _held("dazed", last="trap"),),
    # Its damage comes with the aftereffect, and the hit has none.
    "t:118": (_held("dominated", after=("both", ("damage", "2d10+5", "cold"),
                                        _held("immobilized"))),),
    "t:121": (_held("dazed"), ("push", 3), ("prone",),),
    "t:125": (_held("", burn=(15, "acid"), after=_held("dazed", last="turn")),),
    "t:127": (_held("stunned"),),
    "t:128": (_held("", burn=(10, "radiant fire")),),
    "t:136": (("grab", 15),),
    "t:137": (("pull", 5), ("near", 1, ("grab", 16))),
    "t:144": (("prone",), ("push", 2, "pit")),
    "t:147": (("twice", ("near", 0, ("prone",), ("pull", 2))),),
    "t:143": (_held("slowed"),),
    "t:145": (_held("immobilized", open_=True),),
    "t:146": (_held("dazed"),),
    "t:149": (_held("restrained", last="fight", burn=(5, ""), escape=24),),
    "t:151": (("push", 3),),
    "t:153": (("pull", 5),),
    "t:156": (_held("removed", last="next", after=_held("", burn=(5, "necrotic"))),),
    "t:159": (("slide", 3), _held("immobilized", last="trap"),),
    "t:160": (("push", 2), _held("", burn=(5, "necrotic")),),
    "t:161": (("prone",),),
    "t:163": (("crit", ("surge",)),),
    "t:164": (_held("dazed", burn=(5, "lightning")),),
    "t:165": (_held("", weak=(10, "cold")),),
    "t:166": (("already", "stunned", ("drops",)), ("already", "dazed bloodied", _held("stunned")),
              _held("dazed"),),
    "t:168": (_held("immobilized", after=_held("slowed")),),
    "t:169": (_held("dazed", last="turn"),),
    "t:170": (("damage", "4d8+3", ""),
              _held("immobilized", "restrained", "petrified", last="fight")),
    "t:171": (("prone",),),
    "t:179": (_held("dominated", after=_held("dazed")),),
    "t:180": (_held("immobilized", fails=("damage", 5, "")),),
    "t:182": (_held("slowed", less=(2, "saves")),),
    "t:186": (_held("", burn=(10, "fire")), ("stop",),),
    "t:187": (_held("", less=(2, "defences")), ("slide", 4),),
    "t:197": (("pull", 5), _held("immobilized", last="turn")),
    "t:207": (_held("dazed", last="turn", after=_held("dazed", last="turn")),),
    "t:208": (_held("dominated", last="trap", after=_held("dazed", last="trap")),),
    "t:256": (("spared", "prone", ("over",)), ("prone",),),
    "t:259": (("spared", "bloodied", ("damage", "3d10+5", ""),
               _held("immobilized", last="fight", escape=20)),
              _held("immobilized", last="fight", escape=20),),
    "t:262": (("slide", 2), ("prone",),),
    "t:264": (("prone",),),
    "t:265": (_held("blinded", last="turn"),),
    "t:266": (_held("blinded", last="turn"),),
    "t:268": (("pull", 4), _held("slowed", last="next"), ("prone",),),
    "t:272": (_held("immobilized", after=_held("slowed")),),
    "t:273": (_held("dazed", last="turn"),),
    "t:274": (("damage", "4d8+3", ""),
              ("hold", "immobilized", "save", {"saves": -2, "worse": (
                  "hold", "restrained", "save",
                  {"saves": -2, "worse": _held("petrified", last="fight")})})),
    "t:278": (_held("weakened immobilized"),),
    "t:282": (_held("dazed"),),
    "t:283": (_held("weakened", last="trap"),),
    "t:285": (_held("", burn=(10, "fire")), ("prone",),),
    "t:287": (_held("dominated", after=_held("dazed")),),
    "t:288": (("push", 3), ("prone",),),
    "t:289": (("pull", 3), _held("immobilized"),),
    "t:290": (_held("slowed", after=_held("immobilized", burn=(15, "psychic"))),),
    "t:292": (_held("stunned", burn=(10, "radiant"), after=_held("dazed")),),
    "t:300": (("already", "prone", ("damage", "1d6", ""), ("slide", 1)),
              ("slide", 1), ("prone",),),
    "t:301": (("prone",), _held("restrained pinned", last="fight", burn=(5, ""), escape=18,
                                after=("ongoing", 5, "")),),
    "t:302": (("damage", "1d6+3", "necrotic"), _held("", burn=(5, "fire necrotic")),),
    "t:303": _PIT,
    "t:312": (("push", 2),),
    "t:315": (_held("blinded"),),
    "t:318": (_held("weakened slowed"),),
    "t:319": (_held("", burn=(10, "psychic"), less=(2, "checks")),),
    "t:320": (_held("", burn=(10, "necrotic"), worse=_held(
        "", burn=(15, "necrotic"), worse=("both", ("surge",), _held("", burn=(15, "necrotic"))))),),
    "t:324": (("prone",), _held("dazed"),),
    "t:325": (("push", 4),),
    "t:326": (("crit", _held("stunned"), _held("dazed")),),
    "t:339": (("pull", 3), _held("dazed"),),
    "t:340": (_held("dazed", burn=(5, "cold fire lightning")),),
    "t:341": (_held("dazed", after=_held("weakened", burn=(10, "psychic"))),),
    "t:342": (_held("slowed weakened", burn=(5, "psychic"), after=_held("slowed")),),
    "t:344": (("prone",),),
    "t:359": (("teleport", "1d4"), _held("stunned", last="turn", unseen=True),),
    "t:360": (("teleport", "1d4"), _held("stunned"), _held("", last="turn", unseen=True),),
    "t:365": (("already", "slowed", _held("dazed")), _held("slowed", less=(2, "will")),),
    "t:366": (("already", "slowed", _held("dazed")), _held("slowed", less=(2, "will")),),
    "t:367": (("slide", 2),),
    "t:368": (("slide", 2),),
    "t:371": (("pull", 3), _held("slowed", last="turn"),),
    "t:372": (("pull", 3), _held("slowed", last="turn"),),
    "t:373": (("pull", 3), _held("slowed", last="turn"),),
    "t:374": (("pull", 3), _held("slowed", last="turn"),),
    "t:375": (("grab", 29),),
    "t:376": (("grab", 29),),
    "t:380": (_held("immobilized"),),
    "t:384": (("slide", 1),),
    "t:385": (("push", 3), _held("deafened"),),
    "t:392": (_held("immobilized", "restrained", "petrified", last="fight"),),
    "t:415": (_held("immobilized", "restrained", "petrified", last="fight"),),
    "t:416": (_held("dazed"),),
    "t:421": (_held("stunned", burn=(5, "radiant"), after=_held("dazed")),),
    "t:423": (_held("dazed", last="turn"),),
    "t:424": (_held("dazed", last="turn"),),
    "t:425": (_held("dazed", last="turn"),),
    "t:429": (("push", 3),),
    "t:445": (_held("stunned", burn=(5, "psychic"), after=_held("dazed")),),
    "t:447": (("push", 3), ("prone",),),
    "t:450": (("grab", 10),),
    "t:451": (("pull", 1), _held("restrained")),
    "t:456": (_held("immobilized", last="turn"),),
    "t:457": (("push", 2),),
    "t:458": (("prone",),),
    "t:459": (_held("", burn=(10, "poison"), after=_held("slowed")),),
    "t:460": (_held("immobilized"),),
    "t:463": (_held("", burn=(5, "poison")), *_PIT,),
    "t:469": (_held("dazed immobilized", "dominated"),),
    "t:474": (("pull", 3),),
    "t:475": (("spared", "prone", ("slide", 1, "random")), ("prone",), ("slide", 2, "random"),),
    "t:477": (_held("dazed", worse=_held(
        "unconscious", worse=_held("unconscious", burn=(10, "psychic")))),),
    "t:478": (_held("slowed"),),
    "t:484": (_held("slowed", open_=True, worse=_held("unconscious")),),
    "t:487": (("prone",), _held("slowed", last="turn"),),
    "t:490": (("hold", "slowed", "save", {"burn": (10, ""), "worse": (
        "hold", "immobilized", "save",
        {"burn": (10, ""), "worse": _held("petrified", last="fight")})}),),
    "t:494": (_held("unconscious"),),
    "t:496": (("damage", "3d10", ""), *_PIT,),
    "t:497": (("hold", "slowed", "save", {"worse": (
        "hold", "restrained", "save", {"worse": (
            "hold", "unconscious", "save", {"worse": ("dies",)})})}),),
    "t:501": _PIT,
    "t:504": (_held("dazed", last="turn"),),
    "t:505": (("hold", "stunned", "save", {"worse": ("hold", "unconscious", "save",
              {"worse": ("dies",)})}),),
    "t:506": (_held("dazed", burn=(10, "necrotic")),),
    "t:509": (("push", 1), _held("dazed", last="turn"),),
    "t:511": (_held("", burn=(5, "")), *_BACK,),
    "t:512": (_held("", burn=(10, "")), *_BACK,),
    "t:513": (_held("restrained"),),
    "t:514": (_held("restrained"),),
    "t:516": (("prone",),),
    "t:519": (("already", "prone", _held("slowed", last="turn")), ("prone",),),
    "t:524": (("already", "prone", _held("dazed", last="turn")),
              ("prone",), _held("", burn=(10, "")),),
    "t:526": (_held("", weak=(10, ""), worse=("both", ("surge",), _held(
        "", weak=(10, ""), worse=_held("", weak=(10, ""), last="fight")))),),
    "t:527": (_held("slowed", burn=(5, ""), after=_held("weakened")),),
    "t:900": _PIT,
    "t:904": (_held("", burn=(5, "")), ("push", 1), ("prone",),),
    "t:909": (("prone",), _held("slowed", burn=(5, "")),),
    "t:912": (_held("dazed", after=("damage", "4d6+4", "psychic")),),
    "t:914": (("damage", "1d10", "poison"), *_PIT,),
    "t:915": (("push", 1), ("prone",), _held("", burn=(5, "")),),
    "t:916": (_held("immobilized", last="turn"),),
    "t:917": (("push", "speed"),),
    "t:918": (("push", 2),),
    "t:920": (("prone",), ("hold", "restrained", "save", {
        "worse": _held("restrained", burn=(5, ""))})),
    "t:921": (("hold", "immobilized", "save", {"worse": _held("immobilized", burn=(5,
              "poison"))}),),
    "t:925": (("teleport", "1d4"),),
    "t:926": (("push", 1),),
    "t:931": (("prone",), _held("immobilized", last="fight", escape=15),),
    "t:932": (("push", "out"), ("prone",), _held("dazed", last="turn")),
    "t:935": (("slide", 2),),
    "t:937": (_held("immobilized", "restrained", "removed"),),
    "t:940": (("grab", 15, 5, ""), ("pull", 1),),
    "t:947": (_held("immobilized"), ("prone",),),
    "t:952": (("fall", 2),),
    "t:955": (("push", 2),),
    "t:1002": (("crit", _held("stunned")),),
    "t:1003": (_held("dazed", last="turn"),),
    "t:1006": (_held("stunned", burn=(10, "radiant"),
                     after=_held("dazed", burn=(5, "radiant"))),),
    "t:1008": (("slide", 2, "random"),),
    "t:1016": _PIT,
    "t:1019": (("prone",),),
    "t:1022": (("pull", 4),),
    "t:1023": (_held("dominated", worse=_held("dominated", saves=-2, worse=_held(
        "dominated", saves=-4, worse=("drops",)))),),
    "t:1025": (("slide", 2), ("prone",),),
    "t:1027": (("prone",),),
    "t:1031": (("pull", 1), _held("restrained", burn=(10, "cold")), *_PIT,),
    "t:1038": _PIT,
    "t:1044": (("push", 1), ("prone",),),
    "t:1055": (_held("", burn=(10, "fire poison")),),
    "t:1060": (("grab", 23, 10, ""),),
    "t:1061": (_held("", less=(2, "attack"), open_=True),),
    "t:1063": (("prone",),),
    "t:1064": (_held("", burn=(10, "poison necrotic")),
               ("crit", _held("restrained", after=("damage", "2d8+6", ""))),),
    "t:1067": (_held("slowed", "unconscious"),),
    "t:1073": (_held("blinded", "blinded dazed"),),
    "t:1074": (_held("dazed"),),
    "t:1078": (_held("weakened", burn=(15, "necrotic")),),
    "t:1079": (("push", 2), ("prone",),),
    "t:1083": (_held("restrained", last="fight", burn=(5, ""), escape=20),),
    "t:1084": (("grab", 12),),
    "t:1086": (("slide", 5), ("grab", 23),),
    "t:1094": (("prone",),),
    "t:1097": (_held("dominated", after=_held("dominated")),),
    "t:1098": (_held("slowed", "immobilized"),),
    "t:1100": (_held("", less=(2, "attack")),),
    "t:1101": (_held("", less=(2, "attack"), after=("damage", "4d6+4", "necrotic")),),
    "t:1102": (_held("", burn=(20, "poison")),),
    "t:1105": (_held("dazed"), *_PIT,),
    "t:1107": (_held("removed", after=_held("dazed", last="start")),),
    "t:1112": (_held("petrified", last="fight"),),
    "t:1120": (_held("", burn=(5, "poison")), ("prone",),),
    "t:1121": (_held("immobilized", "restrained", "petrified"),),
    "t:1125": _PIT,
    "t:1128": (("prone",),),
    "t:1130": (("damage", "3d6", "poison"),),
    "t:1131": _PIT,
    "t:1135": (_held("restrained", after=_held("slowed")),),
    "t:1136": (("pull", 2), ("grab", 15, 5, "poison")),
    "t:1146": (("prone",),),
    "t:1147": (("slide", 3),),
    "t:1148": (("grab", 26, 40, ""),),
}

#: What a miss by the trap's first attack does beside half damage, read off each card.
#: `traps._play` plays it. A condition lasts until saved against (`save`), to the end of
#: its next turn (`turn`), or to the start of it (`start`). #2522.
#:
#: Not here, for want of a way to say it: `t:183` slides
#: toward a pillar, `t:928` slides downhill, `t:1055` burns with two kinds of damage at
#: once, `t:1069` keeps somebody from a door, `t:151` turns on the next nearest, and
#: `t:1012` and `t:1137` change or cage them.
ON_A_MISS: dict[str, tuple[tuple[str | int, ...], ...]] = {
    "t:5": _BACK,
    "t:36": _BACK,
    "t:89": _BACK,
    "t:105": _BACK,
    "t:178": _BACK,
    "t:191": _BACK,
    "t:262": _BACK,
    "t:463": _BACK,
    "t:491": _BACK,
    "t:511": _BACK,
    "t:512": _BACK,
    "t:520": _BACK,
    "t:900": _BACK,
    "t:913": _BACK,
    "t:952": _BACK,
    "t:953": _BACK,
    "t:1016": _BACK,
    "t:1038": _BACK,
    "t:1089": _BACK,
    "t:1120": _BACK,
    "t:1125": _BACK,
    "t:1131": _BACK,
    "t:914": (("slide", 1),),
    "t:1048": (("slide", 1),),
    "t:1148": (("slide", 1),),
    "t:409": (("slide", 1),),
    "t:948": (("slide", 1),),
    "t:1018": (("slide", 2),),
    "t:44": (("slide", 1), ("prone",)),
    "t:925": (("slide", 1, "random"),),
    "t:926": (("push", 1),),
    "t:1019": (("push", 1),),
    "t:121": (("push", 2),),
    "t:947": (("push", 4),),
    "t:301": (("push", "out"),),
    "t:932": (("push", "out"), ("prone",)),
    "t:473": (("damage", "15", "psychic"), ("push", 2)),
    "t:474": (("pull", 3),),
    "t:190": (("damage", "1d4+2", ""),),
    "t:279": (("damage", "1d6", "fire"),),
    "t:496": (("damage", "1d8", "force"),),
    "t:1078": (("ongoing", 10, "necrotic"),),
    "t:1102": (("ongoing", 10, "poison"),),
    "t:1055": (("ongoing", 5, "fire poison"),),
    "t:298": (("prone",),),
    "t:379": (("prone",),),
    "t:501": (("prone",),),
    "t:23": (("dazed", "save"),),
    "t:416": (("dazed", "save"),),
    "t:1005": (("dazed", "save"),),
    "t:1070": (("weakened", "save"),),
    "t:144": (("push", 1, "pit"),),
    "t:145": (("slowed", "save"),),
    "t:384": (("slowed", "save"),),
    "t:392": (("slowed", "save"),),
    "t:1121": (("slowed", "save"),),
    "t:90": (("dazed", "turn"),),
    "t:469": (("dazed", "turn"),),
    "t:1015": (("dazed", "start"),),
    "t:170": (("slowed", "turn"),),
    "t:182": (("slowed", "turn"),),
    "t:274": (("slowed", "turn"),),
    "t:478": (("slowed", "turn"),),
    "t:521": (("slowed", "turn"),),
    "t:460": (("immobilized", "turn"),),
}


#: The save-ends **condition** a trap's clause imposes, by ref.
#:
#: `trap.rider` carries the ongoing-damage half and `etl._trap_riders`
#: extracts it. This is the other half and is **not** an ETL column, which
#: is the component rule rather than a preference: deciding which clause a
#: `(save ends)` parenthesis governs is a reading of what the text means,
#: and ETL is *"extraction, never rules"*. So it lives here, beside the
#: reader, and no rebuild is owed for it. Camille's ruling on `#1367`:
#:
#:     "I think by hand is probably the right call. We did it for powers.
#:      Btw, poison 5 (save ends), and you fall prone means that save ends
#:      applies only to poison. If poison 5 and falls prone (save ends
#:      both) it's a compound effect."
#:
#: **Decomposed before being written**, because a window is untrustworthy
#: on both sides of the parenthesis. Over the 302 traps that print one:
#:
#:     "(save ends both)" -- explicitly compound             47
#:     condition only, no ongoing in the clause             125
#:     an ongoing clause BEFORE the condition                 8  hand-read
#:     an ongoing clause BETWEEN it and the parenthesis       6  hand-read
#:     condition only AFTER the parenthesis                  19  NOT save-ends
#:     no condition either side                              97  ongoing only
#:                                                          ---
#:                                                          302
#:
#: The entries below are the buckets with a condition **before** the
#: parenthesis and none after -- generated from that rule, then sampled:
#: ten read correctly, including `t:518`'s `both` and `t:385`, where a
#: push precedes the condition and only the condition is save-ends.
#:
#: **The 14 hand-read ones are in by verdict, not by rule** -- four are
#: ongoing-only and absent, one is a two-clause row and absent,
#: `t:1089`'s `ongoing` is being *cancelled*, and seven are compound
#: without printing `both`. See `#1367`.
#:
#: **Deliberately absent: the ~74 with a condition on BOTH sides** of the
#: parenthesis. Those need reading and have not been read; absent is
#: `Trap.condition`'s honest default and costs a rider rather than
#: inventing one.
TRAP_CONDITION: dict[str, tuple[str, ...]] = {
    "t:16": ("BLINDED",),
    "t:17": ("STUNNED",),
    "t:24": ("IMMOBILIZED",),
    "t:25": ("DAZED",),
    "t:35": ("IMMOBILIZED",),
    "t:41": ("SLOWED",),
    "t:50": ("RESTRAINED",),
    "t:75": ("IMMOBILIZED",),
    "t:84": ("DOMINATED",),
    "t:91": ("DAZED",),
    "t:99": ("IMMOBILIZED",),
    "t:102": ("SLOWED",),
    "t:109": ("IMMOBILIZED",),
    "t:118": ("DOMINATED",),
    "t:119": ("IMMOBILIZED",),
    "t:138": ("IMMOBILIZED",),
    "t:140": ("DAZED",),
    "t:142": ("DAZED",),
    "t:152": ("BLINDED",),
    "t:155": ("SLOWED",),
    "t:158": ("DAZED",),
    "t:159": ("STUNNED",),
    "t:174": ("WEAKENED",),
    "t:178": ("SLOWED",),
    "t:183": ("IMMOBILIZED",),
    "t:194": ("BLINDED",),
    "t:204": ("IMMOBILIZED",),
    "t:205": ("WEAKENED",),
    "t:261": ("STUNNED",),
    "t:267": ("SLOWED",),
    "t:274": ("IMMOBILIZED",),
    "t:277": ("IMMOBILIZED",),
    "t:278": ("IMMOBILIZED",),
    "t:282": ("DAZED",),
    "t:289": ("IMMOBILIZED",),
    "t:290": ("SLOWED",),
    "t:311": ("SLOWED",),
    "t:317": ("SLOWED",),
    "t:318": ("SLOWED",),
    "t:323": ("DAZED",),
    "t:324": ("DAZED",),
    "t:327": ("SLOWED",),
    "t:328": ("IMMOBILIZED",),
    "t:329": ("SLOWED",),
    "t:333": ("IMMOBILIZED",),
    "t:339": ("DAZED",),
    "t:340": ("DAZED",),
    "t:343": ("DAZED",),
    "t:345": ("DAZED",),
    "t:346": ("IMMOBILIZED",),
    "t:380": ("IMMOBILIZED",),
    "t:381": ("WEAKENED",),
    "t:382": ("RESTRAINED",),
    "t:384": ("SLOWED",),
    "t:385": ("DEAFENED",),
    "t:427": ("DAZED",),
    "t:442": ("BLINDED",),
    "t:451": ("RESTRAINED",),
    "t:472": ("IMMOBILIZED",),
    "t:479": ("IMMOBILIZED",),
    "t:486": ("DOMINATED",),
    "t:489": ("DOMINATED",),
    "t:495": ("DAZED",),
    "t:497": ("SLOWED",),
    "t:499": ("DOMINATED",),
    "t:502": ("DAZED",),
    "t:506": ("DAZED",),
    "t:507": ("DAZED",),
    "t:508": ("RESTRAINED",),
    "t:513": ("RESTRAINED",),
    "t:514": ("RESTRAINED",),
    "t:518": ("BLINDED",),
    "t:522": ("WEAKENED",),
    "t:523": ("PRONE",),
    "t:525": ("BLINDED",),
    "t:527": ("SLOWED",),
    "t:530": ("IMMOBILIZED",),
    "t:531": ("RESTRAINED",),
    "t:909": ("SLOWED",),
    "t:912": ("DAZED",),
    "t:923": ("SLOWED",),
    "t:943": ("BLINDED",),
    "t:944": ("SLOWED",),
    "t:946": ("SLOWED",),
    "t:948": ("IMMOBILIZED",),
    "t:1002": ("STUNNED",),
    "t:1005": ("DAZED",),
    "t:1009": ("STUNNED",),
    "t:1018": ("IMMOBILIZED",),
    "t:1035": ("UNCONSCIOUS",),
    "t:1041": ("RESTRAINED",),
    "t:1051": ("PRONE",),
    "t:1065": ("STUNNED",),
    "t:1076": ("DAZED",),
    "t:1089": ("BLINDED",),
    "t:1091": ("SLOWED",),
    "t:1095": ("BLINDED",),
    "t:1109": ("RESTRAINED",),
    "t:1123": ("RESTRAINED",),
    "t:1124": ("STUNNED",),
}


def _printed_secondary(printed: object) -> tuple[int, str]:
    """`(secondary_attack, secondary_defence)`, or `(0, "")`. `#1709`.

    `0` is "this block prints no secondary", which is 614 of the 631 and
    is what `traps.fire` tests -- an attack bonus of nought is not a
    printed bonus here, because a trap that attacks at +0 would still
    carry a defence word.
    """
    if not printed:
        return (0, "")
    bonus = (printed or {}).get("secondary_attack")
    where = ((printed or {}).get("secondary_defence") or "")
    if bonus is None:
        return (0, "")
    return (int(bonus), str(where).lower())


def _printed_rider(printed: object, column: str = "rider") -> tuple[int, str]:
    """`trap.rider` as `(amount, type)`, or `(0, "")`.

    JSON in the column and a tuple on the component, which is the same
    shape `deity.domains` and `background.skills` take: a list is what
    sqlite can hold and a tuple is what a component compares by value.

    An unparseable or absent value is `(0, "")` rather than a raise --
    the honest direction here, because the column is NULL for 540 of the
    631 rows by design and a trap with no printed burn is the ordinary
    case rather than a fault.
    """
    import json as _json

    raw = (printed or {}).get(column) if printed else None
    if not raw:
        return (0, "")
    try:
        amount, kind = _json.loads(raw)
    except (ValueError, TypeError):
        return (0, "")
    return (int(amount), str(kind or ""))


def arm(world: World, square: Square, *, level: int = 1, ref: str = "trap",
        pick: Random | None = None, printed: dict | None = None) -> int:
    """Put a trap in `square` and have it attack whoever steps on it.

    `printed` is the row to arm, for a page that names its trap. Without one
    a row is drawn by level.

    Deliberately **not** in the occupancy index: a trap that owned its
    square could never be walked into, and being walked into is the whole
    of how it goes off. `EnterSquare` rather than a `Zone` for the same
    kind of reason -- a zone belongs to a caster and lives on an effect's
    duration, and nobody cast this.

    **The numbers come off the printed row.** They used to come off the
    monster curve, and this docstring used to explain why -- "the ETL keeps
    traps as names only, so a trap has a level and nothing else". That was
    true and is not: the compendium's 631-row `Trap` table is imported now,
    and `printed_trap` picks one worth this board's level. The curve is kept
    only as the fallback for a tree with no database built.

    **Two kinds, which is DMG2's first design decision about a trap** and
    now the split this function makes. The book:

        Single-Shot Traps: single-shot traps attack once and are done.
          [...] Being attacked every round as long as you stand in a square
          is not a single-shot trap.
        Ongoing Attack Traps: these traps continually attack the targets
          while they are in the area.

    So the printed `Initiative` modifier decides which this row is, and it
    is a signal rather than a rule of ours: a block that prints one is
    saying it acts on its own count. 90 of the drawable rows print one.

    * **no modifier** -- the single-shot case. One `EnterSquare` attack and
      then `sprung` stays set: a plate that goes off and does not reset is
      what the flag was written for, and a trap that fires every time
      something crosses it grinds a creature down for walking. Unchanged.
    * **a modifier** -- an `Initiative`, a slot in the order, and an attack
      on its own turn against whoever it reaches.

    **Whom it reaches is on the card**: `shape`, `size` and `range`, read by
    `traps.prey`. A card that says none of it hits its own square, which is
    DMG2's own example: "attacked every round as long as you stand in a
    square". #2075.

    `sprung` is deliberately not consulted on that branch: an ongoing trap
    is defined by not being done after one attack.
    """
    printed = printed or printed_trap(level, pick)
    eid = world.spawn(
        Ident(ref=printed["ref"] if printed else f"t:{ref}"),
        Position(square=square),
        Trap(
            ref=printed["ref"] if printed else ref,
            perception_dc=printed["perception_dc"] if printed else None,
            # The printed countermeasure, off the same row and read the same
            # way as the Perception DC: absent means it cannot be disarmed,
            # not that it is easy to. #955.
            disable_skill=(printed["disable_skill"] or "") if printed else "",
            disable_dc=printed["disable_dc"] if printed else None,
            # **Only the printed expression, never the fallback.** `hurts`
            # below falls back to an invented `1d10+level` when there is no
            # row; storing that here would hand `policy/` a number the book
            # never printed and no way to tell. Empty says "unpriced", which
            # is a reading the hazard term can act on. #981.
            damage=(printed["damage"] or "") if printed and printed["ref"] != "t:118" else "",
            damage_types=tuple(json.loads(printed["damage_types"] or "[]"))
            if printed else (),
            # **The attack line, stored rather than closed over.** These
            # two were locals here, reachable only by the `strike` closure
            # below -- so a trap could fire the two ways that closure was
            # wired for and no other, and *"you trigger the trap"* (PHB
            # p189) had nowhere to go. `traps.fire` reads them now.
            #
            # Printed only, like `damage` above and for the same reason:
            # the fallbacks are passed to `fire` per call instead, so an
            # invented number never sits on the component as though the
            # book had printed it. #981.
            attack=(printed["attack"] or 0)
            if printed and printed["attack"] is not None else 0,
            defence=((printed or {}).get("defence") or "") if printed else "",
            # **The printed save-ends burn**, read the same way and for
            # the same reason as the three above: printed only, never
            # derived. `(0, "")` for a block that prints none, which is
            # 540 of the 631. `#1367`.
            rider=_printed_rider(printed),
            # **The printed Secondary Attack, read the way the primary's
            # numbers are.** `#1709`. 17 blocks print one and nothing
            # carried it, so the follow-up attack was dropped on every
            # board. `(0, "")` for a block printing none, which is every
            # other trap.
            secondary=_printed_secondary(printed),
            secondary_rider=_printed_rider(printed, "secondary_rider"),
            # Empty for a card that does not say, and then it is its own square. #2075.
            shape=(printed or {}).get("shape") or "",
            size=(printed or {}).get("size") or 0,
            range=(printed or {}).get("range") or 0,
            aims="bloodied" if printed and printed["ref"] in ONLY_BLOODIED
            else (printed or {}).get("aims") or "",
            woken_on=WOKEN_ON.get(printed["ref"], ()) if printed else (),
            spares=tuple(json.loads((printed or {}).get("spares") or "[]")),
            initiative=(printed or {}).get("initiative"),
            goes_on=GOES_ON.get(printed["ref"]) if printed else None,
            wakes=(printed or {}).get("wakes") or 0,
            woken_by=(printed or {}).get("woken_by") or "",
            # **The condition half, off the hand-checked table above**
            # rather than off a column, for the reason its own note
            # gives: which clause a `(save ends)` governs is a reading,
            # and ETL is extraction. `()` for a trap the table does not
            # hold, which is 529 of the 631 and is the honest default --
            # a missing rider costs a condition, where a guessed one
            # invents a printed rule.
            #
            # **Keyed on the PRINTED row's ref, not on `ref`.** The
            # parameter is the entity's label and defaults to the word
            # `"trap"`; the block is chosen by `printed_trap(level, pick)`
            # off the level. The first draft of this keyed on `ref` and
            # "worked" in a probe only because the label passed in
            # happened to be a key in the table -- `arm(ref="t:158")`
            # armed whatever block the level picked and then hung t:158's
            # condition on it. Measured: three different `ref=` values all
            # armed a block with the same attack, damage and Perception
            # DC, which is what gave it away.
            half_on_a_miss=bool(printed) and printed["ref"] in HALF_ON_A_MISS,
            on_a_hit=ON_A_HIT.get(printed["ref"], ()) if printed else (),
            on_a_miss=ON_A_MISS.get(printed["ref"], ()) if printed else (),
            condition=TRAP_CONDITION.get(
                (printed or {}).get("ref", "") if printed else "", ()),
        ),
    )
    trap = world.need(eid, Trap)
    if printed:
        chances = ONE_OF.get(trap.ref, ())
        if chances:
            for key, value in (pick or Random(f"{world.rng.seed}/{eid}/which")).choice(
                    chances).items():
                setattr(trap, key, value)
        trap.roughens = ROUGHENS.get(trap.ref, "")
        for key, value in ALSO_IS.get(trap.ref, {}).items():
            setattr(trap, key, value)
        trap.also, trap.any_type = ALSO.get(trap.ref, ()), ANY_TYPE.get(trap.ref, ())
        if trap.also or trap.grows:
            traps.also(world, eid)
        # Its card says that nobody needs to look for it. #2578.
        trap.found = bool(printed.get("plain")) and trap.perception_dc is None
        _embody(world, eid, printed)
    # **Off the row where there is one.** These three numbers were invented
    # -- `level + 5` to hit, `1d10 + level` damage, Reflex always -- because
    # the `Trap` table was never imported and this had nothing to read. It
    # does now, and the attack bonus is stored as printed so `world.scaling`
    # takes the level back out of it exactly as it does for a monster.
    bonus = printed["attack"] if printed and printed["attack"] is not None else level + 5
    # Nothing is made up for a card whose hit is all in the table.
    hurts = trap.damage or ("" if trap.on_a_hit else f"1d10+{level}")

    def strike(victim: int | None = None) -> None:
        # The fallbacks are passed rather than stored, so a block that prints no
        # numbers still attacks and `policy/` can still tell an invented number
        # from a printed one.
        traps.go_off(world, eid, victim, attack_bonus=bonus, damage=hurts)

    if trap.woken_on:
        traps.listen(world, eid, strike)

    ticks = printed.get("initiative") if printed else None
    if ticks is None:
        def stepped(ev: EnterSquare) -> None:
            if trap.sprung or trap.woke is not None or world.get(eid, Initiative) is not None \
                    or ev.square not in traps.plate(world, eid):
                return
            # **A delayed or disabled trap effectively isn't there** -- DMG
            # p84's own words -- so the plate does not go off and `sprung`
            # stays clear, which is what lets the trap work again if the
            # delay lapses. #955.
            if suppressed(world, eid):
                return
            if not traps.sets_off(world, eid, ev.actor):
                return
            if any(what == "again" for what, *_ in trap.woken_on):
                if trap.last_went == (world.round, world.turn or -1):
                    return
                trap.last_went = world.round, world.turn or -1
            else:
                trap.sprung = not trap.grows
            strike(ev.actor)

        def goes_on(ev: TurnStart) -> None:
            if ev.actor == eid and not ev.ghost and not trap.sprung:
                traps.on_its_turn(world, eid, strike)
                traps.tires(world, eid)

        world.bus.on(EnterSquare, stepped, owner=eid)
        if trap.goes_on:
            world.bus.on(TurnStart, goes_on, owner=eid)
        return eid

    # **The ongoing case.** An `Initiative` is what puts it in the order --
    # `query.turn_takers` tests for exactly that -- and the modifier is
    # stored as printed so `level_term` takes the level back out of it the
    # way it does for a monster.
    #
    # **Once it is set off.** A card that names a trigger rolls initiative then, and
    # one that names none, or the start of the fight, is awake from the start. #2075.
    # **And it has to `join`, or the slot never exists.** `dress` lays its
    # traps from a `RoundStart` watcher -- deliberately, so the floor can be
    # asked whether a square is free -- and `start` rolls initiative
    # *before* the first `RoundStart` fires. So a trap armed the normal way
    # arrives after the order is built and was absent from it: measured, and
    # the component was right there in the world with nobody calling on it.
    #
    # `join` is the door already built for exactly this ("anything spawned
    # mid-fight was simply absent from the order before this, which meant it
    # never got a turn at all"), and it rolls the initiative off the
    # component laid above. Guarded on a *started* encounter because `arm`
    # is also called directly, before one exists.
    if printed.get("wakes") is None:
        traps.wake(world, eid)
    else:
        from combat_engine.engine.query import squares

        def come_near(ev: EnterSquare | TurnStart) -> None:
            # `TurnStart` as well: somebody may have been standing there all along.
            if world.get(eid, Initiative) is not None or suppressed(world, eid):
                return
            where = {ev.square} if isinstance(ev, EnterSquare) else squares(world, ev.actor)
            if traps.sets_off(world, eid, ev.actor) \
                    and not traps.plate(world, eid).isdisjoint(where):
                traps.wake(world, eid)

        world.bus.on(EnterSquare, come_near, owner=eid)
        world.bus.on(TurnStart, come_near, owner=eid)

    def each_turn(ev: TurnStart) -> None:
        if ev.actor != eid or ev.ghost:
            return
        # Same suppression as the plate above. An ongoing trap keeps its
        # initiative slot while delayed -- the page takes it out of
        # commission, not out of the order -- so this declines on the turn
        # rather than leaving the order.
        if suppressed(world, eid) or (trap.goes_on and trap.sprung):
            return
        from combat_engine.engine.query import alive, bloodied, creatures

        if trap.ref in WHILE_BLOODIED and not any(
                alive(world, who) and bloodied(world, who) for who in creatures(world)):
            traps.disable(world, eid)
            return
        traps.on_its_turn(world, eid, strike)
        traps.tires(world, eid)

    world.bus.on(TurnStart, each_turn, owner=eid)
    return eid


def _open(world: World, pick: Random, spare: set[Square]) -> Square | None:
    """A free square to put something in, or None if the floor is busy."""
    width, height = world.grid.width, world.grid.height
    for _ in range(32):
        sq = (pick.randrange(width), pick.randrange(height))
        if sq in spare or sq in world.grid.blocking:
            continue
        if sq in world.grid.difficult or world.grid.occupant(sq) is not None:
            continue
        return sq
    return None


def _band(lo: int, hi: int, height: int) -> set[Square]:
    return {(x, y) for x in range(lo, hi) for y in range(height)}
