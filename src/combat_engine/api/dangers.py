"""What a dangerous patch of floor does, in words, from the page's own numbers.

The board shows a player where the crevasse is. Without this nothing said what it
does to whoever goes in.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable

from combat_engine.engine.grid import Square, spread
from combat_engine.story.bars import PARTY, Bars
from combat_engine.story.danger import FOES, SWIMMERS, Danger
from combat_engine.story.module import Obstacle
from combat_engine.story.seat import Way

_WHEN = {"enter": "comes in here", "start": "starts a turn here", "end": "ends a turn here"}
_AGAINST = {"ac": "Armor", "fortitude": "Fortitude", "reflex": "Reflex", "will": "Will"}
#: `next` and `start` are the end and the start of a turn, one round on.
_LASTS = {"save": "until a save ends it", "next": "for a round", "start": "for a round"}


def _and(things: list[str], last: str = "and") -> str:
    return " ".join([", ".join(things[:-1]), last, things[-1]]) if things[1:] else things[0]


def made_of(danger: Danger) -> str:
    """What to paint it as on the map: water, a sort of damage, or a hole. `""` where the
    page's numbers don't say."""
    if danger.drift or danger.slow == "water":
        return "water"
    if danger.type:
        return danger.type
    return "hole" if danger.prone and danger.when == ("enter",) else ""


#: Which small model a danger's name asks for. `web/props.js` has one for each.
_PROPS = {
    "brazier": "brazier", "hearth": "hearth", "fireplace": "hearth", "furnace": "hearth",
    "forge": "hearth", "oven": "hearth", "campfire": "campfire", "bonfire": "campfire",
    "fire pit": "campfire", "table": "table", "statue": "statue", "pillar": "pillar",
    "column": "pillar", "tree": "tree", "cauldron": "cauldron", "stone": "boulder",
    "boulder": "boulder", "engine": "engine"}


def prop(name: str) -> str:
    """The model for a danger by how its name ends: "an iron statue". `""` for what lies
    flat, like a pool, and for what is all over the room."""
    return next((model for word, model in _PROPS.items()
                 if name.lower().endswith(" " + word)), "")


def stands(danger: Danger, squares: Collection[Square], floor: Collection[Square]
           ) -> list[Square]:
    """The thing's own squares, of all those it reaches: a pillar that chills the squares
    beside it is one square big."""
    reached, n = frozenset(squares), range(danger.size or 0)
    if len(reached) <= len(n) ** 2 or not danger.beside:
        return sorted(reached)
    blocks = (frozenset((x + i, y + j) for i in n for j in n) for x, y in sorted(reached))
    return next((sorted(b) for b in blocks
                 if b <= reached and spread(b, danger.beside) & set(floor) == reached), [])


def place(way: Way) -> str:
    """How to do the thing that can only be done here."""
    cost = "no action" if way.action == "free" else f"a {way.action} action"
    rolls = f" and an {way.skill.capitalize()} roll" if way.skill[:1] in "aeiou" else (
        f" and a {way.skill.capitalize()} roll")
    return ("Something to do here. Start a turn on one of these squares, and you are asked "
            f"whether to. It costs {cost}{rolls if way.skill else ''}.")


def water(dc: int) -> str:
    """What fighting in deep water does to everybody."""
    return ("This whole place is deep water. Whoever is no born swimmer rolls Athletics "
            f"each round. With {dc} or more they swim at half speed, and with less they "
            "cannot walk that round. Weapons other than spears and crossbows are -2 to hit, "
            "and so is fire.")


def gate(bars: Bars, locks: tuple[Obstacle, ...] = ()) -> str:
    """Whom a gate holds back, and what they can do about it."""
    said = ["Nobody on your side gets through until it breaks. Attack it like a foe."
            if bars.holds == PARTY else
            "No foe gets through until they break it. Hold them off, or shoot through it."]
    said += [f"Or open it: {o.skill.capitalize()}, {o.dc} or more." for o in locks
             if o.opens and bars.holds == PARTY]
    if bars.slips:
        said.append("These slip between the bars: "
                    f"{_and([s.title() for s in bars.slips])}.")
    return " ".join(said)


def words(danger: Danger, foes: Iterable[str] = ()) -> str:
    """Who it strikes, when, what it does to them, and what it leaves alone."""
    sort = f"{danger.type} " if danger.type else ""
    does = []
    if danger.drift:
        does.append(f"is carried {danger.drift} squares by the water")
    if danger.damage:
        does.append(f"takes {danger.damage} {sort}damage")
    if danger.ongoing:
        takes = "" if danger.damage else "takes "
        does.append(f"{takes}{danger.ongoing} ongoing {sort}damage until a save ends it")
    if danger.leaves:
        does.append(f"is {_and(list(danger.leaves))} {_LASTS[danger.until]}")
    if danger.push:
        does.append(f"is pushed {danger.push} squares")
    if danger.prone:
        does.append("falls prone")
    who = f"Whoever {_and([_WHEN[w] for w in danger.when], 'or')}" if danger.when else ""
    if not danger.when:
        said = []
    elif danger.attack is None:
        said = [f"{who} {_and(does)}."]
    else:
        said = [f"{who} is attacked, +{danger.attack} against {_AGAINST[danger.against]}. "
                f"Whoever is hit {_and(does)}."]
    if danger.half:
        said.append("A miss does half the damage.")
    if danger.falls:
        said.append(f"Being carried over the edge does {danger.falls} damage.")
    if danger.near:
        said.append(f"Ending a turn next to it does {danger.near} {sort}damage for each square "
                    "of it that is that close.")
    if danger.skill:
        said.append(f"A roll of {danger.dc} or more with {danger.skill.capitalize()} "
                    "keeps them safe.")
    if danger.lit:
        said[0] = (f"Harmless until an attack that does {danger.lit} damage touches it. After "
                   f"that, w{said[0][1:]}")
        if danger.beside:
            far = f"{danger.beside} square{'s'[:danger.beside > 1]}"
            said.append(f"By then it reaches {far} further on every side.")
    if danger.smokes:
        said.append("Whoever stands in its smoke is harder to hit: -2.")
    if danger.slow:
        said.append("Slow ground: each square of it costs 1 more to walk into, unless you "
                    f"{'swim or ' if danger.slow == 'water' else ''}fly.")
    if danger.follows:
        said.append("It spreads as the fight goes on.")
    if danger.once:
        said.append("It strikes only once.")
    if danger.quenched:
        said.append("It can be put out.")
    if danger.spares:
        # The page may name a creature of this fight, or a kind of creature.
        named = {f.lower(): f for f in foes} | {FOES: "your foes", SWIMMERS: "whoever can swim"}
        alone = [named.get(s, f"any {s}") for s in danger.spares]
        said.append(f"It does nothing to {_and(alone, 'or')}.")
    return " ".join(said)
