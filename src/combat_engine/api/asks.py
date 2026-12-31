"""When a power that answers something asks the player first. #2447.

Camille wanted settings such as *"use on missed at-will"* and *"always ask"*, and of the lists
below said: *"we can try. looks good now."* So **they are one table, `LISTS`**: change a line
there, and in `_line`, which says when it is met. Nothing else knows them.

A hero keeps their answers, by power and line. What nobody has answered is `usual`.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import TYPE_CHECKING, Any, NamedTuple

from combat_engine.engine import World
from combat_engine.engine.components import Powers, Side
from combat_engine.engine.dsl import get
from combat_engine.engine.events import Hit, Miss, SavingThrow, SkillCheck
from combat_engine.engine.foresee import may_turn
from combat_engine.engine.query import bloodied, is_minion
from combat_engine.engine.types import Team, Usage

from . import dto

if TYPE_CHECKING:
    from .session import Session

USE, ASK, LEAVE = "use", "ask", "leave"
#: By power, then by line.
Habits = dict[str, dict[str, str]]


class Line(NamedTuple):
    #: On the card: "I miss with an at-will".
    says: str
    #: In the log, after the power: "went off by itself: a miss with an at-will".
    why: str
    #: On the question, after "Next time". The card's words, if it has none of its own.
    next: str = ""


#: Each list, and its lines by key. A list's lines are told apart by what follows the dot.
LISTS: dict[str, tuple[str, dict[str, Line]]] = {
    "attack": ("My attack", {
        "attack.miss at-will": Line("I miss with an at-will", "a miss with an at-will"),
        "attack.miss encounter": Line("I miss with an encounter power",
                                      "a miss with an encounter power"),
        "attack.miss daily": Line("I miss with a daily", "a miss with a daily"),
        "attack.hit": Line("I hit", "a hit"),
        "attack.crit": Line("I score a critical hit", "a critical hit")}),
    "self": ("Something I do myself", {
        "self.any": Line("every time", "something they did", "this happens")}),
    "turn": ("A hit it could turn into a miss", {
        "turn.yes": Line("it would turn the hit into a miss", "it would turn the hit into a miss",
                         "this would turn the hit into a miss"),
        "turn.no": Line("it would still hit", "it would still have been a hit",
                        "it would still hit")}),
    "me": ("Something is done to me", {
        "me.well": Line("while I'm not bloodied", "something done to them, not bloodied",
                        "this happens and I'm not bloodied"),
        "me.bloodied": Line("while I'm bloodied", "something done to them, bloodied",
                            "this happens and I'm bloodied")}),
    "foe": ("A foe moves or acts", {
        "foe.minion": Line("a minion", "a minion moved or acted", "a minion does this"),
        "foe.plain": Line("an ordinary foe", "an ordinary foe moved or acted",
                          "an ordinary foe does this"),
        "foe.big": Line("an elite or a solo", "an elite or a solo moved or acted",
                        "an elite or a solo does this")}),
    "friend": ("Something happens to a friend", {
        "friend.well": Line("the friend isn't bloodied", "a friend who isn't bloodied"),
        "friend.bloodied": Line("the friend is bloodied", "a friend who is bloodied")}),
    "roll": ("I roll a save or a check", {
        "roll.fail": Line("I fail", "a failed roll"),
        "roll.make": Line("I make it", "a roll that was good enough")}),
    "other": ("Anything else", {
        "other.any": Line("every time", "what it waits for", "this happens")}),
}
LINES: dict[str, Line] = {key: line for _, lines in LISTS.values() for key, line in lines.items()}
#: The lines where a second roll has nothing to gain, so it starts out quiet there.
WON = ("attack.hit", "attack.crit", "roll.make")
_AGAIN = {"reroll_attack", "reroll_check", "reroll_save"}


def _line(world: World, me: int, asking: Any) -> str:
    """Which line this moment is. `asking` is what the engine is asking about. A foe's
    blow on a friend is on two lists, and the power's own card says which it waits for."""
    if asking.turns is not None:
        return "turn.yes" if asking.turns else "turn.no"
    ways, on_card = list(_ways(world, me, asking)), set(_lists(asking.ref))
    if not on_card:
        return "other.any"
    return next((w for w in ways if w.startswith(tuple(on_card))), ways[0])


def _ways(world: World, me: int, asking: Any) -> Iterator[str]:
    """Every line this moment could be, the likeliest first."""
    ev = asking.event
    if getattr(ev, "attacker", None) == me:
        yield _my_attack(ev)
        return
    doer = next((e for name in ("attacker", "source", "actor", "mover", "who")
                 if (e := getattr(ev, name, None)) is not None), None)
    # One who drops or is bloodied is the event's `actor`, and `source` did it.
    done_to = getattr(ev, "target", None)
    if done_to is None and getattr(ev, "source", None) is not None:
        done_to = getattr(ev, "actor", None)
    if isinstance(ev, SavingThrow | SkillCheck) and doer == me:
        made = ev.saved if isinstance(ev, SavingThrow) else ev.success or asking.wasted
        yield "roll.make" if made else "roll.fail"
    if done_to == me and doer != me:
        yield "me.bloodied" if bloodied(world, me) else "me.well"
    if doer == me:
        yield "self.any"
    side = world.get(me, Side)
    for eid in (done_to, doer):
        theirs = world.get(eid, Side) if eid is not None and eid != me else None
        if eid is None or theirs is None or side is None:
            continue
        if theirs.team is side.team:
            yield "friend.bloodied" if bloodied(world, eid) else "friend.well"
        else:
            yield ("foe.minion" if is_minion(world, eid) else
                   "foe.big" if _big(world, eid) else "foe.plain")
    yield "other.any"


def _my_attack(ev: Any) -> str:
    got = getattr(ev, "result", None)
    if not isinstance(ev, Hit | Miss) and (got is None or not got.natural):
        return "self.any"  # it is only beginning
    if isinstance(ev, Miss) or got is None or not got.hit:
        row = get(getattr(ev, "power", ""))
        use = row.usage if row is not None else Usage.AT_WILL
        return "attack.miss " + {Usage.DAILY: "daily", Usage.ENCOUNTER: "encounter"}.get(
            use, "at-will")
    return "attack.crit" if got.critical else "attack.hit"


def _big(world: World, eid: int) -> bool:
    from combat_engine.content.loader import rank_of
    from combat_engine.engine.components import Ident

    who = world.get(eid, Ident)
    return who is not None and rank_of(who.ref) in ("elite", "solo")


#: How a printed trigger says that it is done to the hero.
_TO_ME = re.compile(
    r"\byou( or an ally)? (are|fall|drop to|take\b.*\bdamage)\b"
    r"|\b(hits?|miss(es)?|attacks?|targets?|damages?|heals|at|against|dominates|grabs) your?\b")


def _lists(ref: str) -> Iterator[str]:
    """What a power's printed triggers can meet, by how each is worded: the start of a
    line's key, so `me` is both of its lines."""
    row = get(ref)
    for t in row.triggers if row is not None else ():
        events = t.event if isinstance(t.event, tuple) else (t.event,)
        names, text = {e.__name__ for e in events}, t.text.lower()
        swing = names & {"Hit", "Miss", "AttackRolled", "AttackDeclared"}
        to_me = _TO_ME.search(text) is not None
        if to_me:
            yield "me"
        elif text.startswith("you ") or re.search(r"\b(yours|start of your|end of your)\b", text):
            if names & {"SavingThrow", "SkillCheck"}:
                yield "roll"
            elif not swing or "AttackDeclared" in names:
                yield "self"
            elif "critical" in text:
                yield "attack.crit"
            else:
                yield from ("attack.miss",) if names & {"Miss", "AttackRolled"} else ()
                yield from ("attack.hit", "attack.crit") if names & {"Hit", "AttackRolled"} else ()
        if re.search(r"\b(ally|allies|friend)\b", text):
            yield "friend"
        if not to_me and re.match(
                r"(an?|the|your)\b(?! ally).*\b(enemy|foe|target|creature|prey)\b", text):
            yield "foe"


def _only_hits(ref: str) -> bool:
    """Is a blow that lands all it ever waits for?"""
    row = get(ref)
    return all({e.__name__ for e in (t.event if isinstance(t.event, tuple) else (t.event,))}
               <= {"Hit", "AttackRolled"} for t in (row.triggers if row is not None else ()))


def usual(ref: str, line: str) -> str:
    """Before anybody has said: ask, but for a second roll where the first was good."""
    row = get(ref)
    code = getattr(row.body, "__code__", None) if row is not None else None
    again = code is not None and bool(_AGAIN & set(code.co_names))
    return LEAVE if again and line in WON else ASK


def answer_to(habits: Habits, ref: str, line: str) -> str:
    return habits.get(ref, {}).get(line) or usual(ref, line)


def lines_of(ref: str, habits: Habits) -> list[str]:
    """The lines to show on a power's card: those it can meet, and any answered already."""
    meets = (*_lists(ref), *habits.get(ref, ())) or ("other",)
    if may_turn(ref):
        # Whether it would work is the question then, and not how hurt anybody is.
        meets = ("turn", *habits.get(ref, ()), *(() if _only_hits(ref) else meets))
    return [key for key in LINES if key.startswith(meets)]


def mine(session: Session, eid: int) -> bool:
    """Does the player play this one?"""
    side = session.world.get(eid, Side)
    return side is not None and side.team is Team.PC and eid in getattr(session, "mine", (eid,))


def _told(line: str, ref: str, habits: Habits) -> dto.HabitLineDTO:
    return dto.HabitLineDTO(line=line, says=LINES[line].says, said=answer_to(habits, ref, line))


def cards(session: Session) -> list[dto.HabitDTO]:
    """Each power that asks, of the hero in hand: who is asked, or whose turn it is."""
    q = session.gate.question
    who = q.chooser if q is not None else session.current
    if who is None or not mine(session, who):
        return []
    from .render import row_label

    known, habits, wire = session.world.get(who, Powers), session.habits(who), session.wire
    out = []
    for ref in known.all if known is not None else ():
        row = get(ref)
        if row is None or not row.triggers:
            continue
        shown = lines_of(ref, habits)
        out.append(dto.HabitDTO(
            actor=wire.id(who) or "", power=ref, name=row_label(session, who, ref),
            lists=[dto.HabitListDTO(title=title, lines=[
                _told(key, ref, habits) for key in lines if key in shown])
                for title, lines in LISTS.values() if set(lines) & set(shown)]))
    return out


def of_question(session: Session) -> dto.PendingHabitDTO | None:
    q = session.gate.question
    now = asked(session, q.chooser) if q is not None else None
    if q is None or now is None:
        return None
    ref, line = now
    return dto.PendingHabitDTO(actor=session.wire.id(q.chooser) or "", power=ref,
                               line=_told(line, ref, session.habits(q.chooser)),
                               next=LINES[line].next or LINES[line].says)


def asked(session: Session, actor: int) -> tuple[str, str] | None:
    """The power and the line of the question this hero is being asked, if it is one."""
    asking = session.world.asking
    if asking is None:
        return None
    return asking.ref, _line(session.world, actor, asking)


def settled(session: Session, actor: int, options: list[Any]) -> Any:
    """The answer the player has given for good, or None to ask. `""` is a no."""
    now = asked(session, actor)
    if now is None:
        return None
    ref, line = now
    said = answer_to(session.habits(actor), ref, line)
    # A feat may have changed it, and then there are two ways to use it.
    if said == ASK or (said == USE and [o for o in options if o] != [ref]):
        return None
    wire, name = session.wire, session.wire.label(actor)
    if said == USE:
        words = f"{name}: {wire.power(ref)} went off by itself: {LINES[line].why}."
    else:
        words = (f"{name}: {wire.power(ref)} could have been used, and stayed quiet: "
                 f"{LINES[line].why}.")
        if (actor, ref, line) in session.hushed:
            return ""  # once a fight is enough
        session.hushed.add((actor, ref, line))
    session.told.append((len(session.world.bus.log), words, {
        "actor": wire.id(actor), "power": ref, "line": line}))
    return ref if said == USE else ""


def choose(session: Session, actor: int, ref: str, line: str, said: str) -> None:
    """The player has made up their mind."""
    if said not in (USE, ASK, LEAVE) or line not in LINES or get(ref) is None:
        raise ValueError("There is no such choice.")
    habits = session.habits(actor)
    mine = {k: v for k, v in habits.get(ref, {}).items() if k != line}
    if said != usual(ref, line):
        mine[line] = said
    if mine:
        habits[ref] = mine
    else:
        habits.pop(ref, None)
    session.keep_habits(actor)
