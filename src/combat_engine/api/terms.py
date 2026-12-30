"""What a square, a door or a zone does, as a short list of game terms. #2326.

Camille, 2026-12-27, of the cards the pointer brings up:

> "The prose on mouseover is nice but I think I'd rather have bulleted game terms like
> "provides partial cover", "difficult terrain"."

**Each is read off what the engine asks when it matters**, never off what a thing is
called. Superior cover is not among them: no wall gives it to anybody yet (#2320).
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable

from combat_engine.engine import World
from combat_engine.engine.components import Barrier, Side, Stats
from combat_engine.engine.grid import CLIMB_DC, LINES, Door, Edge, Grid, Square, neighbours
from combat_engine.engine.query import light_level
from combat_engine.engine.types import Ability, Cover, Light, Team
from combat_engine.engine.zones import Zone
from combat_engine.story.bars import Shelter
from combat_engine.story.battlemap import BOTH, Ground

from . import shorter

ABILITIES = {"strength": Ability.STR, "constitution": Ability.CON, "dexterity": Ability.DEX,
             "intelligence": Ability.INT, "wisdom": Ability.WIS, "charisma": Ability.CHA}
MOVE, EFFECT, SIGHT = "Blocks movement", "Blocks line of effect", "Blocks line of sight"
COVER = "Provides partial cover"
#: Bars, right behind which the cover is the better sort: DMG 43.
BARS = ("Can be seen and shot through", "Provides superior cover to whoever is behind it")
ROUGH = "Difficult terrain"
OBSCURED = {Light.DIM: "Lightly obscured", Light.DARK: "Totally obscured"}


def solid(world: World, sq: Square) -> list[str]:
    """What a wall does. Something laid over it, as a bridge, leaves nothing to walk into."""
    grid = world.grid
    # Cover is traced past the same squares that stop line of effect: `Grid.cover`.
    return ([] if grid.passable(sq) else [MOVE]) + (
        [EFFECT, COVER] if sq in grid.blocking else [])


def levels(grid: Grid) -> dict[tuple[int, bool], list[Square]]:
    """Every square that is higher or lower than the rest, by how far. #2360."""
    found: dict[tuple[int, bool], list[Square]] = {}
    for sq in sorted(grid.elevation.keys() | grid.slopes):
        up, slope = grid.floor(sq), sq in grid.slopes
        if (up or slope) and grid.inside(sq):
            found.setdefault((up, slope), []).append(sq)
    return found


def height(grid: Grid, sq: Square) -> list[str]:
    """How high or low this square is, and what it takes to get up, off or out of it: the
    numbers `movement.climb_offers` and `falling.drop` use. #2360, #2200."""
    here = grid.floor(sq)
    if not here:
        return []
    says = [f"{5 * abs(here)} feet {'up' if here > 0 else 'down'}"]
    beside = [n for n in neighbours(sq) if grid.passable(n)]
    gaps = {n: here - grid.floor(n) for n in beside}
    if sq in grid.slopes:
        says.append("A slope: walked up and down")
    elif 1 in gaps.values() and not any(
            n in grid.slopes for n, gap in gaps.items() if gap == 1):
        says.append("Step up: 1 extra square of movement")
    # The number stands on the higher square of the two.
    sides = [grid.climbs.get(sq if gap > 0 else n, CLIMB_DC["rough"])
             for n, gap in gaps.items() if abs(gap) > 1]
    if sides:
        way = "Climb up" if here > 0 else "Climb out"
        says.append(f"{way}: a ladder" if not min(sides) else
                    f"{way}: Athletics DC {min(sides)}, at half speed")
    if here > 0 and (far := max(gaps.values(), default=0)) > 1:
        foot = next(n for n, gap in gaps.items() if gap == far)
        says.append(_fall("Falling off", grid.landings.get(foot), far))
    if here < 0 and (deep := -min(gaps.values(), default=0)) > 1:
        says.append(_fall("Falling in", grid.landings.get(sq), deep))
    return says


def _fall(what: str, printed: str | None, far: int) -> str:
    dice = printed if printed is not None else f"{far // 2}d10"
    return f"{what}: {dice if dice != '0' else 'no'} damage"


def line(edge: Edge) -> list[str]:
    """What stands on the line between two squares. #2416."""
    if not edge.sees:
        return [MOVE, EFFECT, COVER]
    if edge.kind == "railing":
        return [MOVE, "Can be seen and shot over", COVER]
    return [MOVE, *BARS]


def dark(world: World, squares: Iterable[Square]) -> list[str]:
    """How badly lit the worst of these is now. A light carried near takes it away."""
    levels = {light_level(world, sq) for sq in squares}
    return next(([OBSCURED[at]] for at in (Light.DARK, Light.DIM) if at in levels), [])


def ground(
    world: World, told: Collection[Square] = ()
) -> list[tuple[str, list[str], list[Square]]]:
    """The room's own squares that do something: a name, what they do, and which. Those in
    `told` have a card already."""
    grid = world.grid
    found: dict[tuple[str, tuple[str, ...]], list[Square]] = {}
    raised = {sq for squares in levels(grid).values() for sq in squares}
    for sq in sorted((grid.blocking | set(grid.difficult) | set(grid.light) | raised)
                     - set(told)):
        if not grid.inside(sq):
            continue
        what = "Wall"
        if not (says := solid(world, sq)) and sq in grid.difficult and sq not in grid.bridged:
            what, says = grid.difficult[sq] or "rough ground", [ROUGH]
        if sq in grid.light and (dim := dark(world, [sq])):
            what, says = what if says else "shadow", says + dim
        if up := height(grid, sq):
            what = what if says else "slope" if sq in grid.slopes else (
                "pit" if grid.floor(sq) < 0 else "ledge")
            says = up + says
        if says:
            found.setdefault((what[:1].upper() + what[1:], tuple(says)), []).append(sq)
    return [(what, list(says), squares) for (what, says), squares in found.items()]


def land(world: World, here: Ground, squares: Collection[Square]) -> list[str]:
    """What a patch of the scene's own map does. #2297."""
    says = height(world.grid, min(squares)) + solid(world, min(squares))
    if set(squares) & world.difficult():
        says.append(ROUGH)
    if here.hides:
        says.append(SIGHT)
    if here.cover:
        says.append(f"{COVER} to anyone in it")
    if here.cover == BOTH:
        says.append("Attacks made from it: the target has partial cover")
    return says + (dark(world, squares) if here.dim else [])


def scenery(world: World, eid: int, squares: Collection[Square]) -> list[str]:
    """A crate or a statue. One that fills its square blocks no line of effect."""
    if any(sq in world.grid.blocking for sq in squares):
        return solid(world, min(squares))
    held = any(eid in world.grid.bodies(sq) for sq in squares)
    # A cage or a railing is seen and shot through. #2475.
    shields: list[str] = []
    if world.get(eid, Barrier) is not None:
        # A low one is shot over, and the rest through. #2594.
        gives = world.get(eid, Shelter)
        shields = [BARS[1] if gives and gives.cover is Cover.SUPERIOR else COVER]
    return [MOVE if held else "Does not block movement", *shields]


def door(world: World, it: Door) -> list[str]:
    """How it stands, and the rolls that move it: `actions._doors`. #2300."""
    if not it.shut:
        return ["Open"]
    lock = world.grid.lock_on(it)
    held = it.barred or lock > 0
    does = [MOVE, *BARS] if LINES[it.kind] else [MOVE, EFFECT, COVER]
    if it.keys is Team.PC and held and not it.stuck:
        return ["Barred on your side" if it.barred else "Locked, and you have the key", *does,
                "Open: minor action, next to it"]
    if not held and not it.stuck:
        return ["Closed", *does, "Open: minor action, next to it"]
    how = [word for word, so in (("Barred", it.barred), ("Locked", lock), ("Stuck", it.stuck))
           if so]
    if lock:
        does.append(f"Pick the lock: Thievery DC {lock} (standard action)")
    does.append(f"Break down: Strength DC {it.breaks} (standard action)" if held else
                f"Force open: Strength DC {it.stuck} (standard action)")
    return how + does


#: What says only that there is a zone and how long it lasts, or what its ground is. Its
#: squares are lit, and its ground is told from the engine.
_LAID = re.compile(
    r"^(?:effect: )?(?:(?:the|your|this|you) (?:[\w ]{1,30}? )?)?(?:creates?|becomes) an? "
    r"[\w ]{0,20}(?:zone|wall)\b"
    r"(?!.*\b(?:enem|all(?:y|ies)?\b|creature|you\b))"
    r"|^(?:the|this) (?:zone|wall|aura) (?:lasts|persists|remains)\b"
    r"|^(?:the|this|it)\b[\w '\u2019]{0,30}\b(?:lasts?|persists?|remains?)(?: in place)? "
    r"until [^,]+$"
    r"|^you can (?:end|dismiss) (?:the|this) (?:zone|wall|aura|effect) as an? \w+ action\.?$"
    r"|^you conjure an? (?:wall|zone) of [^,.]+\.?$"
    r"|^sustain\b"
    r"|^the (?:zone|area|wall|squares?)(?: in the zone)? (?:is|are) "
    r"(?:difficult terrain|(?:lightly|heavily|totally) obscured)\.$", re.I)
#: How the power is used and whom it struck when it was: no part of being there now.
_USED = re.compile(
    r"^(?:(?:at-will|encounter|daily)\b"
    r"|(?:standard|move|minor|free|no|immediate|opportunity) (?:action|interrupt|reaction)\b"
    r"|(?:area|close) (?:burst|blast|wall)\b|\([^)]*\)"
    r"|(?:primary |secondary )?(?:attack|target|hit|miss|trigger|requirement|prerequisite|"
    r"keywords?|range)s?:|(?:level|augment|update) ?\(?\d|updated in\b|[+-]\d+ vs\b"
    r"|perception dc\b|[\w' -]+ (?:attack|utility|feature)(?: \d+)?$|aura of\b.{0}$)",
    re.I)
_ABOUT = re.compile(r"\b(?:zone|aura|area|wall|cloud|enters?|there|within it)\b", re.I)


def printed(rules: str) -> list[str]:
    """What the card of the power that laid it says of being there, a rule to a line."""
    lines = [one.strip() for one in re.split(r"\n|(?<=\.)(?<!vs\.)\s+|;\s+", rules)]
    lines = [line for line in lines if line and not _USED.search(line)]
    # A card that never names its zone is told whole.
    if any(_ABOUT.search(line) for line in lines):
        lines = [line for line in lines if _ABOUT.search(line)]
    lines = [line for line in lines if not _LAID.search(line)]
    return [re.sub(r"^effect: ", "", line, flags=re.I).rstrip(".") for line in lines]


def zone(world: World, it: Zone, rules: str) -> list[str]:
    """What a power's zone does: its ground from the engine, the rest from its card, cut to
    terms where every word of a line is understood. "Your Wisdom modifier" is its number."""
    says = []
    if it.squares and all(sq in world.grid.blocking for sq in it.squares):
        says += solid(world, min(it.squares))
    if it.difficult and not it.exempt and not it.difficult_for:
        says.append(ROUGH)
    if it.obscured and not it.obscured_for:
        says += dark(world, it.squares)
    if it.blocks_sight:
        says.append(SIGHT)
    side, scores = world.get(it.owner, Side), world.get(it.owner, Stats)
    whose = "" if side is not None and side.team is Team.PC else "its "
    mods = {word: scores.mod(ability) for word, ability in ABILITIES.items()} if scores else {}
    lines = [one for line in printed(rules) for one in shorter.cut(line, mods, whose)]
    return list(dict.fromkeys(says + lines))
