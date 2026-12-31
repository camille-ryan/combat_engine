"""What a hit or a miss of a trap does beside its damage, in short game terms. #2253.

The steps are the ones `engine.traps._play` plays, and every word it knows is said here.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

#: How long, in `traps._LASTS`'s words. `next` is the trap's own next turn, `start` the
#: start of theirs.
_LASTS = {"save": "save ends", "turn": "until the end of their next turn",
          "start": "until the start of their next turn",
          "next": "until the end of the trap's next turn",
          "trap": "until the start of the trap's next turn"}
_LESS = {"attack": "attack rolls", "saves": "saving throws", "checks": "skill checks",
         "will": "Will", "defences": "all defences"}
#: A state whose name alone doesn't say what it is.
_MEANS = {"pinned": "pinned (can't stand up)"}


def _list(things: list[str], last: str = "and") -> str:
    return " ".join([", ".join(things[:-1]), last, things[-1]]) if things[1:] else things[0]


def _damage(points: Any, kinds: str) -> str:
    if points == "bloodied value":
        points = "half their full hit points in"
    return " ".join(filter(None, (str(points), _list(kinds.split()) if kinds else "", "damage")))


def _hold(words: str, lasts: str, *, burn: Any = None, worse: Any = None, after: Any = None,
          saves: int = 0, escape: int = 0, fails: Any = None, less: Any = None,
          weak: Any = None, open_: bool = False, unseen: bool = False) -> str:
    does = [_MEANS.get(w, w) for w in words.split()]
    if burn:
        does.append(f"ongoing {_damage(*burn)}")
    if less:
        does.append(f"-{less[0]} to {_list([_LESS[w] for w in less[1].split()])}")
    if weak:
        does.append(f"vulnerable {weak[0]}{f' {weak[1]}' if weak[1] else ''}")
    if open_:
        does.append("grants combat advantage")
    if unseen:
        does.append("invisible")
    ends = [_LASTS[lasts]] if lasts in _LASTS else []
    if saves:
        ends[0] = f"save at {saves:+d} ends"
    if escape:
        ends.append(f"escape DC {escape}")
    said = _list(does) + (f" ({', or '.join(ends)})" if ends else "")
    if fails:
        said += f"; on each failed save, {steps([fails])}"
    if worse:
        said += f"; on a failed save, {steps([worse])}"
    if after:
        said += f"; after that, {steps([after])}"
    return said


def _step(what: str, how: tuple[Any, ...]) -> str:
    plain = {"prone": "knocked prone", "over": "their turn ends", "stop": "their move ends",
             "back": "goes back to the last square", "surge": "loses a healing surge",
             "dies": "dies", "drops": "drops to 0 hit points"}
    if what in plain:
        return plain[what]
    if what == "damage":
        return _damage(*how)
    if what == "ongoing":
        return f"ongoing {_damage(*how)} (save ends)"
    if what == "heal":
        return f"regains {how[0]} hit points"
    if what == "both":
        return steps(how)
    if what == "crit":
        rest = steps(how[1:])
        return f"{steps(how[:1])} on a critical hit" + (f", otherwise {rest}" if rest else "")
    if what == "teleport":
        return f"teleported {how[0]} square{'s'[:how[0] != 1]} in a random direction"
    if what == "roll":
        die, *lines = how
        ends = [line[0] - 1 for line in lines[1:]] + [die]
        said = [f"{at}-{to} {steps(does)}" if to > at else f"{at} {steps(does)}"
                for (at, *does), to in zip(lines, ends, strict=True)]
        if low := lines[0][0] - 1:
            said.insert(0, f"{f'1-{low}' if low > 1 else '1'} nothing more")
        return f"on a d{die}: {'; '.join(said)}"
    if what == "twice":
        return f"if it gets past two defenses or more, {steps(how)}"
    if what == "near":
        at = f"within {how[0]} square{'s'[:how[0] > 1]} of it" if how[0] else "on it"
        rest = steps(how[2:])
        return f"{steps(how[1:2])} if they are {at}" + (f", otherwise {rest}" if rest else "")
    if what == "push" and how[0] == "out":
        return "pushed to the nearest square it doesn't reach"
    if what in ("push", "pull", "slide"):
        far = "their speed" if how[0] == "speed" else f"{how[0]} square{'s'[:how[0] != 1]}"
        done = {"push": "pushed", "pull": "pulled", "slide": "slid"}[what]
        way = " toward the pit" if how[1:] == ("pit",) else " in a random direction"
        return f"{done} {far}{way if how[1:] else ''}"
    if what == "fall":
        return f"falls {how[0] * 5} feet, landing prone"
    if what == "grab":
        more = f" and ongoing {_damage(*how[1:])}" if how[1:] else ""
        return f"grabbed{more} (escape DC {how[0]})"
    if what == "hold":
        words, lasts, *more = how
        return _hold(words, lasts, **(more[0] if more else {}))
    return _hold(what, how[0] if how else "fight")


def steps(does: Iterable[tuple[Any, ...]]) -> str:
    """`pushed 3 squares, knocked prone, dazed (save ends)`."""
    return ", ".join(_step(what, tuple(how)) for what, *how in does)


def instead(does: Iterable[tuple[Any, ...]], damage: str) -> list[str]:
    """What a hit does to somebody it finds in a state already. `damage` is what it does to
    anybody, which `spared` leaves out."""
    said = []
    for what, *how in does:
        if what in ("already", "spared"):
            state, *rest = how
            who = ("granting it combat advantage" if state == "advantage"
                   else _list(state.split(), "or"))
            first = damage if what == "already" else (
                "" if any(s[0] == "damage" for s in rest) else "no damage")
            said.append(f"Hit on somebody already {who}: "
                        f"{', '.join(filter(None, (first, steps(rest))))}")
    return said
