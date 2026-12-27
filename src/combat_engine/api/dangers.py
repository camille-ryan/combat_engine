"""What a dangerous patch of floor does, in words, from the page's own numbers.

The board shows a player where the crevasse is. Without this nothing said what it
does to whoever goes in.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable

from combat_engine.engine.components import Trap
from combat_engine.engine.grid import Square, spread
from combat_engine.story.bars import PARTY, Bars
from combat_engine.story.danger import FOES, SWIMMERS, Danger
from combat_engine.story.module import PLAIN, Obstacle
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


def _opened(lock: Obstacle) -> str:
    """How a gate is got open without breaking it. A plain ability is main force. #2223."""
    how = "force it open" if lock.skill in PLAIN else "open it"
    where = "" if lock.position else " from next to it"
    takes = f"{'an' if lock.action[:1] in 'aeiou' else 'a'} {lock.action} action"
    if not lock.skill:
        return f"Or {how}{where}, with {takes}."
    need = f", {lock.dc} or more" if lock.dc else ""
    again = f", {lock.needs} times in a row" if lock.needs > 1 else ""
    return f"Or {how}{where}, with {takes}: {lock.skill.capitalize()}{need}{again}."


def gate(bars: Bars, locks: tuple[Obstacle, ...] = ()) -> str:
    """Whom a gate holds back, and what they can do about it."""
    said = ["Nobody on your side gets through until it breaks. Attack it like a foe."
            if bars.holds == PARTY else
            "No foe gets through until they break it. Hold them off, or shoot through it."]
    said += [_opened(o) for o in locks if o.opens and bars.holds == PARTY]
    if bars.slips:
        said.append("These slip between the bars: "
                    f"{_and([s.title() for s in bars.slips])}.")
    return " ".join(said)


def _near(squares: int) -> str:
    return f"within {squares} square{'s'[:squares > 1]}"


def only_who_woke_it(it: Trap) -> bool:
    """Is whoever sets it off the one it attacks? One that goes on attacking only wakes
    then, and picks from whoever is in reach on its own turn."""
    return it.initiative is None and (it.shape in ("", "melee") or it.aims == "trigger")


def trap(it: Trap, awake: bool, now: int) -> str:
    """What sets a trap off, whom it attacks and what a hit does. #2075."""
    if it.disabled:
        return "It is turned off, and does nothing."
    if it.sprung and not awake:
        return "It has gone off."
    said = ["It is held up for now."] if (it.delayed_until or 0) >= now > 0 else []
    if not awake:
        who = "One of you who" if it.spares_foes or it.woken_by == "heroes" else "Whoever"
        said.append(f"{who} {f'comes {_near(it.wakes)}' if it.wakes else 'steps on it'} "
                    "sets it off." + (" From then on it attacks every round."
                                      if it.initiative is not None else ""))
    who = "one creature" if it.aims == "trigger" else "everybody"
    if only_who_woke_it(it):
        whom = "whoever set it off"
    elif it.shape == "melee":
        whom = f"one creature {_near(it.size) if it.size else 'on it'}"
    elif it.shape == "ranged":
        whom = f"one creature up to {it.range} squares away"
    elif it.shape == "blast":
        whom = f"{who} in a patch beside it, {it.size} square{'s'[:it.size > 1]} wide"
    elif it.shape == "area":
        whom = f"{who} {_near(it.size)} of a spot up to {it.range} squares away"
    else:
        whom = f"{who} {_near(it.size) if it.size else 'on it'}"
    against = next((v for k, v in _AGAINST.items() if it.defence and k.startswith(it.defence)), "")
    does = []
    if it.damage:
        sort = f"{_and(list(it.damage_types))} " if it.damage_types else ""
        does.append(f"takes {it.damage} {sort}damage")
    if it.rider[0]:
        sort = f"{it.rider[1]} " if it.rider[1] else ""
        does.append(f"{'' if it.damage else 'takes '}{it.rider[0]} ongoing {sort}damage until a"
                    " save ends it")
    if it.condition:
        does.append(f"is {_and([c.lower() for c in it.condition])} until a save ends it")
    said.append(f"{'Every round it' if awake else 'It'} attacks {whom}"
                f"{f', against {against}' if against else ''}."
                + (f" Whoever is hit {_and(does)}." if does else ""))
    if it.spares_foes or it.aims == "enemies":
        said.append("It leaves your foes alone.")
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
