"""What a dangerous patch of floor does, in game terms, from the page's own numbers.

The board shows a player where the crevasse is. Without this nothing said what it
does to whoever goes in. Every card is a list, one term to a line (#2326); `terms.py`
has those that any square can have.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping
from dataclasses import replace

from combat_engine.engine.components import Trap
from combat_engine.engine.grid import Square, spread
from combat_engine.engine.types import Light
from combat_engine.story.bars import PARTY, Bars
from combat_engine.story.danger import FOES, SWIMMERS, Danger
from combat_engine.story.module import PLAIN, Obstacle
from combat_engine.story.seat import Way

from .hits import instead, steps
from .terms import OBSCURED, ROUGH

_WHEN = {"enter": "entering", "start": "starting a turn here", "end": "ending a turn here"}
_AGAINST = {"ac": "AC", "fortitude": "Fortitude", "reflex": "Reflex", "will": "Will",
            "any": "any defense"}
#: `next` and `start` are the end and the start of a turn, one round on.
_LASTS = {"save": "save ends", "next": "until the end of their next turn",
          "start": "until the start of their next turn"}
_MAGIC = {"arcane", "divine", "primal", "psionic", "shadow", "elemental"}
#: How the first line starts of a thing that does nothing yet. Once lit, it is left out.
UNLIT = "Harmless until"


def _and(things: list[str], last: str = "and") -> str:
    return " ".join([", ".join(things[:-1]), last, things[-1]]) if things[1:] else things[0]


def made_of(danger: Danger) -> str:
    """What to paint it as on the map: water, blood, a sort of damage, or a hole. `""` where
    the page doesn't say."""
    if danger.name.lower().endswith(("blood", "blood pool")):
        return "blood"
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


def place(way: Way) -> list[str]:
    """How to do the thing that can only be done here."""
    cost = "free action" if way.action == "free" else f"{way.action} action"
    return [f"{cost.capitalize()}{f', {way.skill.capitalize()} check' if way.skill else ''}",
            "Start your turn here to do it"]


def water(dc: int) -> str:
    """What fighting in deep water does to everybody."""
    return ("This whole place is deep water. Whoever is no born swimmer rolls Athletics "
            f"each round. With {dc} or more they swim at half speed, and with less they "
            "cannot walk that round. Weapons other than spears and crossbows are -2 to hit, "
            "and so is fire.")


def _opened(lock: Obstacle) -> str:
    """How a gate is got open without breaking it. A plain ability is main force. #2223."""
    how = "Force open" if lock.skill in PLAIN else "Open"
    takes = f"{lock.action} action{'' if lock.position else ', next to it'}"
    if not lock.skill:
        return f"{how}: {takes}"
    need = f" DC {lock.dc}" if lock.dc else " check"
    again = f", {lock.needs} times in a row" if lock.needs > 1 else ""
    return f"{how}: {lock.skill.capitalize()}{need}{again} ({takes})"


def gate(bars: Bars, locks: tuple[Obstacle, ...] = ()) -> list[str]:
    """Whom a gate holds back, and what they can do about it."""
    ours = bars.holds == PARTY
    said = [f"Blocks movement for {'your side' if ours else 'your foes'}",
            "Does not block line of effect",
            f"Provides {'partial' if bars.plain else 'superior'} cover to whoever is behind it"
            + (", unless the attacker is next to it" if bars.clear_beside else ""),
            "Can be attacked and broken" if bars.hp else "Cannot be attacked or broken"]
    said += [_opened(o) for o in locks if o.opens and ours]
    if bars.slips:
        said.append(f"Does not stop {_and([s.title() for s in bars.slips], 'or')}")
    return said


def _near(squares: int) -> str:
    return f"within {squares} square{'s'[:squares > 1]}"


def only_who_woke_it(it: Trap) -> bool:
    """Is whoever sets it off the one it attacks? One that goes on attacking only wakes
    then, and picks from whoever is in reach on its own turn."""
    return it.initiative is None and (it.shape in ("", "melee") or it.aims == "trigger")


def _hit(damage: str, sort: str, ongoing: int, ongoing_sort: str) -> list[str]:
    """`2d6 fire damage`, `ongoing 5 fire damage (save ends)`."""
    said = [" ".join(filter(None, (damage, sort, "damage")))] if damage else []
    if ongoing:
        said.append(" ".join(filter(None, (
            "ongoing", str(ongoing), ongoing_sort, "damage (save ends)"))))
    return said


def _a(words: str) -> str:
    return f"a{'n' * (words[0] in 'aeiou')} {words}"


def _where(far: int | None) -> str:
    return " anywhere" if far is None else f" {_near(far)}" if far else " on it"


def _power(kinds: Iterable[str]) -> str:
    """`a fire or radiant power`. Every sort of magic there is reads as `a magic power`."""
    of = [k for k in kinds if k != "item"]
    if {*of} >= _MAGIC:
        of = ["magic", *(k for k in of if k not in _MAGIC)]
    return f"{_a(_and(of, 'or'))} power{' or an item' if 'item' in kinds else ''}"


def _wakers(it: Trap, who: str) -> str:
    """What sets a trap off. `who` is "one of you ", or empty for anybody. #2252."""
    step = f"coming {_near(it.wakes)}" if it.wakes else "stepping on it"
    said, last = [], ""
    woken = it.woken_on or (("step",),)
    # The same powers, whether used there or taken there, are said once.
    both = {tuple(how) for what, *how in woken if what == "uses"} & {
        tuple(how) for what, *how in woken if what == "struck"}
    for what, *how in woken:
        if what == "step":
            said.append(step)
        elif what == "leaves":
            said.append("walking off it")
        elif what == "opens":
            spared = {"picked": "picking its lock", "broken": "breaking it down"}
            safe = f", unless by {_and([spared[k] for k in how[0]], 'or')}" if how[0] else ""
            said.append(f"opening a door on it or next to it{safe}")
        elif what == "ends":
            said.append(f"ending a turn{_where(how[0])}")
        elif what == "attacks":
            said.append(f"attacking{_where(how[0])}")
        elif what == "uses":
            hit = ", or being hit by," if tuple(how) in both else ""
            said.append(f"using{hit} {_power(how[0])}{_where(how[1])}")
        elif what == "struck" and tuple(how) not in both:
            said.append(f"being hit{f' by {_power(how[0])}' if how[0] else ''}{_where(how[1])}")
        elif what == "bloodied":
            said.append(f"{'' if who else 'anybody '}being bloodied")
        elif what == "hurt":
            but = f" but {_a(how[1])}" if how[1] else ""
            said.append(f"{'' if who else f'anybody{but} '}taking damage{_where(how[0])}")
        elif what == "caught":
            last = f"{_power(how[0]) if how[0] else 'any power'} whose area covers it"
        elif what == "broken":
            last = "an attack that damages it"
    if said:
        said[0] = who + said[0]
    # A word of the rules that is new here must not take the board down with it.
    ways = [*said, *filter(None, (last,))] or ["something else"]
    return ", or ".join(filter(None, (", ".join(ways[:-1]), ways[-1])))


def _harm(it: Trap) -> str:
    """The plain damage of a hit. Some roll what kind it is."""
    kinds = _and(list(it.any_type or it.damage_types), "or" if it.any_type else "and") \
        if it.any_type or it.damage_types else ""
    late = ("same type",) in it.woken_on and it.damage and not kinds
    each = " for each defense it gets past" if it.defence == "any" and it.damage else ""
    return "".join(_hit(it.damage, kinds, 0, "")) + each + (
        " (rolled each time)" if it.any_type else " of the kind that set it off" if late else "")


def _blow(it: Trap, woke: str = "") -> tuple[str, str]:
    """Whom an attack of a trap is at and against what, and what its hit does. `woke`
    is what to call whoever it answers, where it answers somebody."""
    if it.aims == "nobody":
        return "nobody", ""
    one = "one bloodied creature" if it.aims == "bloodied" else "one creature"
    who = one if it.aims in ("trigger", "bloodied") else "each creature"
    if woke and (it.shape in ("", "melee", "ranged") or it.aims == "trigger"):
        whom = woke
    elif it.shape == "melee":
        whom = f"{one} {_near(it.size) if it.size else 'on it'}"
    elif it.shape == "ranged":
        whom = f"{one} {_near(it.range)}"
    elif it.shape == "blast":
        whom = f"{who} in a blast {it.size}"
    elif it.shape == "area":
        whom = f"{who} in a burst {it.size} {_near(it.range)}"
    else:
        whom = f"{who} {_near(it.size) if it.size else 'on it'}"
    against = next((v for k, v in _AGAINST.items() if it.defence and k.startswith(it.defence)), "")
    # What a hit does in steps takes the place of the two older fields.
    does = [*filter(None, [_harm(it)]),
            *_hit("", "", *((0, "") if it.on_a_hit else it.rider))]
    if it.condition and not it.on_a_hit:
        does.append(f"{_and([c.lower() for c in it.condition])} (save ends)")
    does += filter(None, [steps(s for s in it.on_a_hit if s[0] not in ("already", "spared"))])
    return f"{whom}{f', vs. {against}' if against else ''}", ", ".join(does)


def _else(it: Trap) -> list[str]:
    """A hit on somebody who is prone already, say, and a miss."""
    does = ["half damage"] if it.half_on_a_miss and it.damage else []
    does += filter(None, [steps(it.on_a_miss)])
    return [*instead(it.on_a_hit, _harm(it)), *([f"Miss: {', '.join(does)}"] if does else [])]


def _another(it: Trap, when: str, how: Mapping[str, object], whom: str = "") -> list[str]:
    """An attack beside its first, with what differs from that. `whom` is as in `_blow`."""
    other = replace(it, **how)
    at, does = _blow(other, whom)
    said = [f"{when}: {at}"]
    if does and does != _blow(it)[1]:
        said.append(f"Hit: {does}")
    return said + (rest if (rest := _else(other)) != _else(it) else [])


def _also(it: Trap) -> list[str]:
    """Its other attacks, each with when it comes. #2110."""
    out = []
    for what, *how in it.also:
        far = _where(how[0]) if len(how) > 1 else ""
        when = {"then": "On its turn, after that", "near": "On its turn instead, if it can",
                "enters": f"On somebody {'coming' if how[0] else 'stepping'}{far}",
                "leaves": f"On somebody walking away from{far or ' it'}",
                "starts": f"On somebody starting their turn{far}",
                "stays": f"On somebody ending their turn{far} without having moved"}.get(
                    what, "At another time")
        if len(how) > 1:
            when += ", once each turn" if how[1] == "turn" else ", once"
        out += _another(it, when, how[-1], "them" if len(how) > 1 else "")
    return out


def struck(it: Trap, awake: bool) -> list[str]:
    """What an attack on it brings, and what it does as it breaks, in the words of
    `traps._answers` and `traps._breaks`. #2579."""
    said = []
    for what, *how in it.when_struck:
        if what == "wake" and not awake:
            said.append("When attacked: it is set off")
        elif what == "attack":
            said += _another(it, "When attacked, it attacks back, once each round",
                             how[0] if how else {}, "whoever attacked it")
        elif what == "draws":
            said.append(f"When attacked: +{how[0]} to hit whoever did it, on its next attack "
                        "on them")
        elif what == "hurts":
            said.append(f"When hit: {how[0]} {how[1]} damage to everybody {_near(how[2])}")
    for what, *how in it.when_broken:
        if what == "attack":
            said += _another(it, "When broken, it attacks", how[0])
        elif what == "rubble":
            said.append("When broken: leaves difficult terrain "
                        f"{_near(how[0]) if how[0] else 'where it stood'}")
        elif what == "free":
            said.append(f"When broken: whoever it holds comes free: {steps(how)}")
    return said


def spent(it: Trap, awake: bool) -> bool:
    """Is it done? One whose turns have run out keeps its place in the order. #2599."""
    return it.sprung and (not awake or it.initiative is None)


def trap(it: Trap, awake: bool, now: int) -> list[str]:
    """What sets a trap off, whom it attacks and what a hit does. #2075."""
    if it.disabled:
        return ["Disabled"]
    if spent(it, awake):
        return ["Already set off"]
    said = ["Delayed for now"] if (it.delayed_until or 0) >= now > 0 else []
    if not awake:
        who = "one of you " if it.spares_foes or it.woken_by == "heroes" else ""
        said.append(f"Set off by {_wakers(it, who)}" if it.woke is None
                    else f"Set off: its aura reaches {it.size} square{'s'[:it.size > 1]}")
        words = {what: how for what, *how in it.woken_on}
        if words.get("bloodied") == [True]:
            said.append("Then moves beside them")
        if "broken" in words:
            said.append("Then attacks once, on its own turn, and is gone")
        elif it.initiative is not None:
            said.append("Then attacks at once, and every round" if "at once" in words
                        else "Then attacks every round")
        elif it.goes_on is not None:
            turns = it.goes_on[1]
            said.append("Then attacks at once, and " + (
                f"on each of its next {turns} turns" if turns else "every round"))
        elif it.grows and it.woke is None:
            said.append("Then an aura 1, one square wider each round")
        elif "again" in words:
            said.append(f"Can go off once each {words['again'][0]}")
        if "same type" in words:
            said.append("Then immune to the kind of damage that set it off")
    else:
        left = it.goes_on[1] if it.goes_on is not None else 0
        said.append("Attacks once, on its own turn, and is gone" if ("falls",) in it.when_broken
                    else f"Attacks every round, {left} more time{'s'[:left > 1]}" if left
                    else "Attacks every round")
    whom, does = _blow(it, "whoever set it off" if only_who_woke_it(it) else "")
    said.append(f"Attack: {whom}")
    if does:
        said.append(f"Hit: {does}")
    if it.secondary[0] and it.secondary_rider[0]:
        second = next((v for k, v in _AGAINST.items() if k.startswith(it.secondary[1])), "")
        said += [f"On a hit, a second attack{f' vs. {second}' if second else ''}",
                 f"Hit: {', '.join(_hit('', '', *it.secondary_rider))}"]
    said += _else(it)
    if it.slow_escape:
        said.append("Escaping takes a standard action")
    said += _also(it)
    if it.roughens:
        where = "Its area" if it.rough is None else f"Everything {_near(it.rough)} of it"
        said.append(f"{where} is difficult terrain " + {
            "wakes": "once it is set off", "turn": "after that, until the end of its next turn",
            }.get(it.roughens, "after that"))
    if it.spares_foes or it.aims == "enemies":
        said.append("Does not attack your foes")
    return said


def words(danger: Danger, foes: Iterable[str] = (),
          called: Mapping[str, str] | None = None) -> list[str]:
    """Who it strikes, when, what it does to them, and what it leaves alone. `called` is
    what the scene's map calls each letter."""
    sort = f"{danger.type} " if danger.type else ""
    does = _hit(danger.damage, danger.type, danger.ongoing, danger.type)
    if danger.drift:
        does.append(f"carried {danger.drift} squares {danger.toward}")
    if danger.leaves:
        does.append(f"{_and(list(danger.leaves))} ({_LASTS[danger.until]})")
    if danger.push:
        does.append(f"pushed {danger.push} square{'s'[:danger.push > 1]}")
    if danger.prone:
        does.append("knocked prone")
    if danger.runs:
        goal = (called or {}).get(danger.runs, "")
        does.append(f"runs at once{f' toward {goal}' if goal else ''}")
    said = []
    if danger.lit:
        far = (f", then reaches {danger.beside} square{'s'[:danger.beside > 1]} farther"
               if danger.beside else "")
        said.append(f"{UNLIT} {danger.lit} damage touches it{far}")
    if danger.when:
        when = f"On {_and([_WHEN[w] for w in danger.when], 'or')}"
        if danger.attack is None:
            said.append(f"{when}: {', '.join(does)}")
        else:
            said += [f"{when}: +{danger.attack} vs. {_AGAINST[danger.against]}",
                     f"Hit: {', '.join(does)}"]
    if danger.reach:
        said.append(f"Also strikes everybody {_near(danger.reach)} of whoever set it off")
    if danger.half:
        said.append("Miss: half damage")
    if danger.falls:
        said.append(f"Carried over the edge: {danger.falls} damage")
    if danger.near:
        said.append(f"On ending a turn next to it: {danger.near} {sort}damage for each "
                    "square of it next to you")
    if danger.skill:
        said.append(f"{danger.skill.capitalize()} DC {danger.dc} avoids it")
    if danger.smokes:
        said.append(OBSCURED[Light.DIM])
    if danger.slow:
        said.append(ROUGH + (", unless you swim" if danger.slow == "water" else ""))
    if danger.follows:
        said.append("Spreads as the fight goes on")
    if danger.once:
        said.append("Strikes only once")
    if danger.once_each:
        said.append("Each one strikes a creature only once")
    if danger.quenched:
        said.append("Can be put out")
    if danger.spares:
        # The page may name a creature of this fight, or a kind of creature.
        named = {f.lower(): f for f in foes} | {FOES: "your foes", SWIMMERS: "swimmers"}
        alone = [named.get(s, f"any {s}") for s in danger.spares]
        said.append(f"No effect on {_and(alone, 'or')}")
    return said
