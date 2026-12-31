"""How dangerous a creature is, as one number the policy can weigh.

`docs/AI_DOCTRINE.md` defines it: "best case average damage over 3 rounds ...
divided by the party total hp pool". So the figure here is a **share of the other
side's health**, not a count of hit points. A share because a weight set against
it has to mean the same thing at level 1 and at level 10, and because two
creatures on one board are being compared.

Three rounds because that is roughly how long a creature survives being focused,
and "best case" because it is a measure of what the creature *could* do -- so it
is the three highest-scoring rows it knows, which lets one daily, an encounter
row and an at-will fall out on their own rather than being special-cased.

**Why this runs on a board of its own.** `expect.expected` lands real damage and
real conditions on whatever world it is handed -- every verb its `Ledger` does not
override runs for real. Measuring a creature on the board it is fighting on would
therefore wound it, and after #249 it wounds it harder, because the riders now
fire. There is no world clone in the engine and there cannot easily be one: bus
subscriptions hold closures over the world they were made against.

A *component*, though, is a plain dataclass of data. So `board` deep-copies every
component the live creature carries onto a fresh world and starts an encounter
there, so that the class features arm. Checked against the same measurement taken
live, on a level-5 party: 13.35 against 14.35 for the fighter, 9.85 against 9.85
for the cleric, 13.75 against 14.50 for the rogue. The remaining difference is
the point rather than an error -- the live figure is against whichever enemy
happened to be adjacent, and this one is against the baseline opponent, which is
what makes two creatures comparable at all.

**What the number is missing, so it is not read as more than it is.** It is a
floor, and knowably so:

* ongoing damage never appears -- it is applied by a duration on a later turn and
  not through a `Cast` at all;
* a row reading `c.trigger` cannot be evaluated standing still and scores zero;
* most of what a creature knows is not an attack, so only 2 of a level-5
  fighter's 33 known refs score above zero at all.

**And it is a damage figure, which is not the same as a threat.**
`notes/DOCTRINE.md` §5 measured a damage-derived ranking putting the fighter 2nd
of 8 and the rogue 7th -- damage does not track role, and a controller's worth is
not damage at all. This module is the damage axis and was asked for as such. It
is not the whole of what makes a creature dangerous.
"""

from __future__ import annotations

import ast
import contextlib
import copy
import inspect
import math
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from fractions import Fraction
from functools import cache, partial
from types import CellType, CodeType, FunctionType
from typing import Any
from weakref import WeakKeyDictionary

from combat_engine.engine.components import (
    Budget,
    Conditions,
    Gear,
    Health,
    Ident,
    Mods,
    Movement,
    Position,
    Powers,
    Shrouds,
    Side,
)
from combat_engine.engine.durations import When, keywords_of
from combat_engine.engine.events import Note, SurgeSpent, TurnStart
from combat_engine.engine.expect import Way
from combat_engine.engine.query import (
    alive,
    creatures,
    has_combat_advantage,
    is_,
    kinds_of,
    unseen_by,
)
from combat_engine.engine.types import (
    DEFENCES,
    ActionType,
    Condition,
    DamageType,
    Keyword,
    Relation,
    Team,
    Usage,
)

#: Chance to shrug a save-ends effect at the end of a turn. The save is
#: `roll.total + bonus >= 10` (`durations.py`), so eleven faces in twenty succeed.
#: Derived rather than typed so it tracks the rule if the rule ever moves.
SAVE_CHANCE = 11 / 20


def save_chance(world: Any, eid: int, *, penalty: int = 0,
                burns: frozenset[DamageType] = frozenset(),
                conditions: tuple = (), keywords: frozenset = frozenset()) -> float:
    """`SAVE_CHANCE` for this creature, against an effect like this. #2051.

    Its bonuses are asked what a real save at the end of its turn asks them. One rolled
    twice, because of a condition in it, keeps the better roll. #2073.
    """
    from combat_engine.engine.components import Powers

    held = world.get(eid, Mods)
    bonus = penalty + (held.total("save", {
        "actor": eid, "effect": None, "label": "", "when_": "end",
        "conditions": frozenset(conditions), "keywords": keywords,
        "ongoing": bool(burns), "dtype": min(burns, default=None), "dtypes": tuple(sorted(burns)),
        "granted_via": "", "granted_by": -1}) if held is not None else 0)
    once = min(1.0, max(0.0, SAVE_CHANCE + bonus / 20))
    known = world.get(eid, Powers)
    twice = known.saves_twice if known is not None else ()
    if "*" in twice or not set(twice).isdisjoint(conditions):
        once = 1 - (1 - once) ** 2
    return max(1 / 20, once)


def _turns(world: Any, eid: int, one: Laid, table: dict[When, float]) -> float:
    """How many turns this effect would last on this creature."""
    if one.when is not When.SAVE_ENDS:
        return table.get(one.when, 0.0)
    return 1 / save_chance(world, eid, penalty=one.save, conditions=one.conditions,
                           keywords=one.keywords)


#: How many of the affected creature's turns each duration covers.
#:
#: **This replaces `CONDITION_THREAT`, a table of zeros that nothing read.** A
#: single number per condition could not express the thing it was wanted for --
#: immobilising a creature already in your face is worth nothing and immobilising
#: one across the room is worth a round, and that is a fact about the board, not
#: about the condition. What a condition *does* now comes from `conditions.RULES`
#: via `from_rules`, and what it is worth is computed. Only the duration is a
#: lookup, because only the duration is genuinely a property of the effect.
#:
#: `SAVE_ENDS` is `1 / SAVE_CHANCE` = 1.82, which is Camille's 1.8x arrived at from
#: the rule rather than from the number.
#:
#: **`EOT` is asymmetric and is the entry to understand.** "End of this turn" ends
#: before the enemy ever acts, so it denies **nothing** -- but a defence debuff
#: lasting that long still helps every ally who acts later this round. So denial
#: and enablement read it differently, which is why `ENABLE_ROUNDS` exists below
#: rather than one table serving both and being wrong for half its callers.
ROUNDS_OF: dict[When, float] = {
    When.INSTANT: 0.0,
    When.EOT: 0.0,
    When.EOYT: 0.0,
    When.EONT: 1.0,
    When.SONT: 1.0,
    When.EOTNT: 1.0,
    When.SOTNT: 1.0,
    When.SAVE_ENDS: 1 / SAVE_CHANCE,
    When.ENCOUNTER: 3.0,
    When.STANCE: 3.0,
    When.SUSTAIN: 3.0,
}

#: The same durations, counted in *party* turns, for an effect that helps us
#: rather than hindering them. `EOT` is half a round: the allies who have not yet
#: acted this round get the benefit and the ones who already have do not.
ENABLE_ROUNDS: dict[When, float] = {**ROUNDS_OF, When.EOT: 0.5, When.EOYT: 0.5}


#: How many rows make up "best case over three rounds".
ROUNDS = 3

#: Every per-board memo in this package, held **against the board object
#: itself** rather than against its address. #1095.
#:
#: The helper lives here rather than in `doctrine.py` because `doctrine`
#: imports `threat` and not the other way round, so this is the lower of
#: the two and a copy in each would be two copies of one rule -- which is
#: the thing this tree keeps paying for.
#:
#: **Why not `id(world)`:** CPython hands a collected object's address to
#: the next allocation, so a memo outlives its board and the next `World`
#: at that address reads it as its own. `#907` measured it in content rows
#: rather than theorising it -- 48 boards, 45 distinct `id(world)` values,
#: 3 landing on an id already in the store, inside one `audit.audit` call.
#: `content/CLAUDE.md` forbids the pattern outright.
#:
#: A `WeakKeyDictionary` makes the entry **die with the board**, so it
#: cannot be inherited and `clear()` stops being mandatory. A plain dict
#: keyed on the object would be correct and would leak every board ever
#: fielded.
_MEMOS: WeakKeyDictionary[Any, dict[str, dict]] = WeakKeyDictionary()


def memo(world: Any, which: str) -> dict:
    """This board's store for `which`, made on first ask.

    Keyed on the board object, so the stores below need no `id(world)` in
    their own keys and cannot read another board's answer. Public because
    `doctrine` uses it too.
    """
    try:
        mine = _MEMOS.get(world)
    except TypeError:            # unhashable, or not weak-referenceable
        return {}
    if mine is None:
        mine = _MEMOS[world] = {}
    got = mine.get(which)
    if got is None:
        got = mine[which] = {}
    return got


def other_stores(world: Any, key: Any) -> dict[str, dict]:
    """Go over to a second set of stores for this board, kept inside the first, and give
    back the first. For a creature weighed as one of the other side. #2587."""
    first = _MEMOS.setdefault(world, {})
    _MEMOS[world] = first.setdefault("other", {}).setdefault(key, {})
    return first


def put_stores(world: Any, stores: dict[str, dict]) -> None:
    _MEMOS[world] = stores


#: The store names. Strings rather than module-level dicts, because the dict
#: now hangs off the board and the name is all that has to be global.
#:
#: Keyed on the creature, because a build does not change during a fight.
#: Spending a power does not change this figure either -- "best case" is
#: about what the creature can do, not what it has left.
BEST_CASE = "best_case"
ROWS = "rows"
BOARDS = "boards"
EFFECTS = "effects"
STANCES = "stances"
#: Above any id a fight reaches.
STRANGER = 1_000_000
#: The second enemy that `_crowd` stands on a measuring board.
BYSTANDER = STRANGER + 500_000
PUSH = "push"
#: Per (creature, row, branch, ally): the attacks it hands that ally. #2020.
LENT = "lent"
LIFTED = "lifted"
#: What a creature was worth in each state it has left.
STATES = "states"
SEEN = "seen"
#: Who is counted as whose, while it is. No price, so it is never forgotten. #2587.
TURNED = "turned"
VS = "vs"
CHANCE = "chance"
ROUND_OF = "round_of"
DENIED = "denied"
INCOMING = "incoming"
BEST_HIT = "best_hit"
VERDICT = "verdict"
#: What depends on where everybody is, so it is forgotten when somebody moves, comes
#: or drops. `doctrine` adds its own. #1988.
PLACED = {VS, CHANCE, ROUND_OF, BEST_CASE, DENIED, INCOMING, BEST_HIT}


#: The modifiers a row's estimate reads. Two say whether its owner has combat advantage,
#: which is part of the chance to hit. #2137. The last ones are how far it goes. #2664.
_PRICED = frozenset({"damage", "crit_damage", "attack", "crit_range",
                     "gains_ca_when", "no_ca_gained",
                     *(f"{far}{more}" for far in ("reach", "range", "within", "blast_size")
                       for more in ("", " times"))})


def _passing(world: Any, eid: int) -> set[int]:
    """Modifiers that will be gone before this creature next acts, by `id`.

    A creature that ran takes -5 until its own turn comes round, so by the time it
    attacks that is over. Counted, it looked harmless to everybody in between.
    """
    if world.turn == eid:
        return set()
    return {
        id(m) for eff in world.effects.of(eid)
        if eff.when in (When.EOT, When.EOYT)
        or (eff.when in (When.SONT, When.SOTNT) and eff.clock == eid)
        for who, m in eff.mods if who == eid}


def _holds(m: Any, eid: int, attacks: tuple[str, ...]) -> tuple[bool | None, ...]:
    """Whether a modifier's own question says yes just now, against a stranger: to an
    attack nobody names, then to each of the creature's own.

    Some ask about the fight: "while that enemy stands". Nothing about the creature
    changes when the answer does. And some of those say no unless told which attack it
    is: "in melee, while one enemy is next to it". #2072.
    """
    if m.when is None:
        return (True,)
    said: list[bool | None] = []
    for ref in ("", *attacks):
        ctx = {"attacker": eid, "target": STRANGER, **({"power": ref} if ref else {})}
        try:
            said.append(bool(m.when(ctx)))
        except Exception:
            said.append(None)
    return tuple(said)


def _condition(world: Any, eid: int) -> tuple:
    """What about a creature changes what its rows are worth. #2003."""
    from combat_engine.engine.dsl import get

    held, known = world.get(eid, Mods), world.get(eid, Powers)
    health, gear = world.get(eid, Health), world.get(eid, Gear)
    under, moving = world.get(eid, Conditions), world.get(eid, Movement)
    passing = _passing(world, eid)
    attacks = tuple(r for r in known.all if (p := get(r)) is not None and p.attack
                    ) if known is not None else ()
    return (
        tuple((m, _holds(m, eid, attacks)) for m in held.items
              if m.what in _PRICED and id(m) not in passing)
        if held is not None else (),
        tuple(sorted((r, n) for r, n in known.used.items()
                     if (p := get(r)) is not None and getattr(p, "on", None) is not None))
        if known is not None else (),
        frozenset(known.forbidden) if known is not None else (),
        # Not the effects themselves: the measuring board has only what they do.
        frozenset(c for c, n in under.counts.items() if n and c not in under.suppressed)
        if under is not None else (),
        health is not None and health.hp * 2 <= health.max_hp,
        tuple((w.ref, w.enhancement) for w in gear.held) if gear is not None else (),
        # Some attacks are only made from under the ground. #2137.
        moving.using if moving is not None else "",
        frozenset(_listeners(world, eid).values()),
        # Some turn into another creature's stat block, and back. #2388.
        who.ref if (who := world.get(eid, Ident)) is not None else "",
        _told_by(world, eid, attacks),
    )


@cache
def _labels_read(ref: str) -> frozenset[str]:
    """Every word this row's code holds, or a helper's in the content that it calls. An
    effect goes by a label, and this is how a row asks for one. #2700."""
    from combat_engine.engine.dsl import get

    p = get(ref)
    words: set[str] = set()
    todo, seen = [p.body] if p is not None and p.body is not None else [], set()
    while todo:
        fn = todo.pop()
        if fn in seen:
            continue
        seen.add(fn)
        codes = [fn.__code__]
        while codes:
            code = codes.pop()
            words |= {w for w in code.co_consts if isinstance(w, str)}
            codes += [c for c in code.co_consts if isinstance(c, CodeType)]
            for name in code.co_names:
                held = fn.__globals__.get(name)
                if isinstance(held, str):
                    words.add(held)
                elif isinstance(held, FunctionType) and held.__module__.startswith(
                        "combat_engine.content."):
                    todo.append(held)
    return frozenset(words)


@cache
def _asked_for(attacks: tuple[str, ...]) -> frozenset[str]:
    return frozenset().union(*map(_labels_read, attacks))


def _told_by(world: Any, eid: int, attacks: tuple[str, ...]) -> frozenset[str]:
    """The labels on a creature that one of its attacks asks for: a fury, a beast's shape.
    What the effect does is on the measuring board anyway, but not that it stands. #2700."""
    on = {e.label for e in world.effects.of(eid) if e.label}
    return frozenset(on) & _asked_for(attacks) if on else frozenset()


def _put_by(world: Any, eid: int, was: tuple, now: tuple) -> None:
    """Swap what a creature's rows were worth for what they were worth the last time it
    was as it is now, or for nothing. Two in five changes only undo one: down and up
    again, a stance and back. #2047.
    """
    states = memo(world, STATES).setdefault(eid, [])
    mine: dict[str, dict] = {}
    for which in (ROWS, EFFECTS, PUSH, VERDICT, STANCES, LENT):
        store = memo(world, which)
        mine[which] = {k: store.pop(k) for k in [k for k in store if k[0] == eid]}
    # Not the board it was tried on: that is big, and only wanted for a new price.
    memo(world, BOARDS).pop(eid, None)
    states.append((was, mine))
    for i, (then, theirs) in enumerate(states):
        if then == now:
            for which, kept in theirs.items():
                memo(world, which).update(kept)
            del states[i]
            break


def keep_up(world: Any) -> None:
    """Forget what has gone old: what a creature's rows are worth once it has changed,
    and what depends on where everybody is once somebody has moved.

    Asked before every decision, and does nothing until something has happened.
    #1923, #1988, #2003.
    """
    seen = memo(world, SEEN)
    told = len(world.bus.log)
    if seen.get("log") == told:
        return
    if "log" not in seen:
        # Asked before the fight began, a price knows of no trait, and there's nothing yet
        # to compare a creature with. #2657.
        for which, store in _MEMOS.get(world, {}).items():
            if which not in (SEEN, TURNED):
                store.clear()
    seen["log"] = told
    standing = tuple(
        (eid, at.square if (at := world.get(eid, Position)) else None, alive(world, eid),
         (h := world.get(eid, Health)) is not None and h.hp > 0)
        for eid in creatures(world))
    moved = seen.get("standing", standing) != standing
    seen["standing"] = standing
    # An effect changes the chance to hit as well, with nobody moving. So does one on a
    # thing, like a lantern hung up or sent ahead. #2287.
    laid = [(e.id, (at := world.get(e.owner, Position)) and at.square)
            for e in world.effects.live.values()]
    moved = moved or seen.get("laid", laid) != laid
    seen["laid"] = laid
    # A door that opens lets blows through, with nobody moving. #2300.
    doors = [d.shut for d in world.grid.doors]
    moved = moved or seen.get("doors", doors) != doors
    seen["doors"] = doors
    # A shroud is a count, and no effect. #2504.
    hung = [(eid, held.on, held.count) for eid, held in world.each(Shrouds)]
    moved = moved or seen.get("hung", hung) != hung
    seen["hung"] = hung
    # A power used up by a miss leaves no effect behind, and its owner can do less. #2088.
    spent = [(eid, sorted(ref for ref in known.used if not known.available(ref)))
             for eid in creatures(world)
             if (known := world.get(eid, Powers)) is not None]
    moved = moved or seen.get("spent", spent) != spent
    seen["spent"] = spent
    for eid in creatures(world):
        now = _condition(world, eid)
        if seen.get(eid, now) != now:
            _put_by(world, eid, seen[eid], now)
            moved = True
        seen[eid] = now
    if moved:
        for which in PLACED:
            memo(world, which).clear()


def clear() -> None:
    """Forget every cached figure. For an instrument measuring across fights.

    **No longer required, and kept because four consumers call it.** Every
    store lives on the board now (`_MEMOS`), so it dies with it. This
    docstring used to say *"worth calling between fights rather than
    trusting the keys: a `World` that has been collected frees its `id()`
    for the next one, so a stale entry could be read as the new board's"* --
    which was an accurate description of a live bug, offered as a reason to
    remember a call. `api/app.py` and `scripts/fight.py` build boards and
    never did. #1095.
    """
    _MEMOS.clear()


#: `clear()` under the name `doctrine.forget` reaches for. One weak map holds
#: both modules' stores, so clearing is one call and a consumer can no longer
#: clear half of them. #1095.
forget_all = clear


def _level_of(world: Any, eid: int) -> int:
    """What level this creature is, for building a baseline to measure it against.

    **`Ident` has no `level` field and never had one.** It carries `ref`, `tag`,
    `book` and `role`. So `getattr(ident, "level", 1) or 1` returned the *default*
    for every creature on every board, and the scratch opponent in `board` has been
    a **level-1** dummy at every level since this module was written:

        level  1    AC 15, hp 32     <- what it has always built
        level  5    AC 19, hp 64
        level 10    AC 24, hp 104

    At level 10 that is nine points of AC and a third of the hit points, so every
    `row_damage` figure was overstated, and overstated *more* the higher the level
    because the gap widens. Everything built on it inherits that: `expected_vs`,
    `potential`, `output`, `threat`, and therefore the whole of `hp_swing`.

    A textbook silently-false read of the kind this component's file opens with --
    `getattr` with a default cannot tell "the field says 1" from "there is no such
    field", and nothing raised for as long as the module has existed.

    `Stats.level` is the real source and is populated for characters and monsters
    alike. `Ident` is still consulted first in case anything ever does set it.
    """
    from combat_engine.engine.components import Stats

    ident = world.get(eid, Ident)
    got = getattr(ident, "level", None)
    if got:
        return int(got)
    stats = world.get(eid, Stats)
    return int(getattr(stats, "level", 1) or 1)


@dataclass
class _Unspent:
    """How a measuring board stood before anything was measured on it."""

    powers: Powers
    #: How much of its log is forgotten. A row that reads how far it has come reads it.
    told: int
    #: Its actions and its gear. A try can spend its one reaction a round, or put its
    #: weapon away. #2137.
    rest: tuple[Any, ...] = ()
    #: The features it has listening for something in the fight.
    features: frozenset[str] = frozenset()
    #: Their effects on the practice board, each with its feature. `scrub` leaves them.
    listening: dict[int, str] = field(default_factory=dict)
    #: Those that lay nothing here that listens. Not tried again.
    silent: set[str] = field(default_factory=set)
    #: What their functions had noted down when they began, by effect. See `_notes`.
    noted: dict[int, list[tuple[Any, Any]]] = field(default_factory=dict)
    #: What was done once for the whole board already. A try lays the shrouds' payoff, and
    #: when it was swept off, the next one believed it was there. #2665.
    latches: frozenset[Any] = frozenset()
    #: The labels on it that its attacks ask for. See `_told_by`.
    labels: frozenset[str] = frozenset()


def _notes(eff: Any) -> list[tuple[Any, Any]]:
    """The cells a feature's own functions keep things in, each with what is in it now.

    A row that remembers whom the fight has hurt keeps a set, and the practice enemy went
    on it with the first blow. #2312.
    """
    out: list[tuple[Any, Any]] = []
    todo, seen = [sub.fn for sub in eff.subs], set()
    while todo:
        fn = todo.pop()
        if not isinstance(fn, FunctionType) or id(fn) in seen:
            continue
        seen.add(id(fn))
        for cell in fn.__closure__ or ():
            try:
                held = cell.cell_contents
            except ValueError:
                continue
            if isinstance(held, FunctionType):
                todo.append(held)
            elif fn.__module__.startswith("combat_engine.content") and isinstance(
                    held, (set, dict, list, bool, int, str, type(None))):
                out.append((cell, copy.copy(held)))
    return out


def _put_back(notes: list[tuple[Any, Any]]) -> None:
    """What was noted, in the very set or list the functions share."""
    for cell, was in notes:
        now = cell.cell_contents
        if now == was:
            continue
        if isinstance(was, list):
            now[:] = was
        elif isinstance(was, (set, dict)):
            now.clear()
            now.update(was)
        else:
            cell.cell_contents = was


def _is_trait(ref: str) -> bool:
    """Always on, rather than used. `turns.arm_traits` asks the same."""
    from combat_engine.engine.dsl import get

    p = get(ref) if ref else None
    return p is not None and p.action is ActionType.NONE and not p.triggers


def _listens(eff: Any) -> bool:
    """A feature that waits for something and does nothing until then. One that lays
    a bonus is not wanted: the bonus itself was copied with the creature."""
    return bool(eff.subs) and _is_trait(eff.by) and not (
        eff.mods or eff.conditions or eff.relations or eff.ongoing)


def _listeners(world: Any, eid: int) -> dict[int, str]:
    return {e.id: e.by for e in world.effects.of(eid) if _listens(e)}


def _switch_on(w: Any, me: int, foe: int) -> None:
    """Have its features listening, as they are in the fight, on a practice board.

    Only those listening in the fight: one that pays once a fight stops when it has.
    And only what a try used up is set going again, since most use up nothing. #2033.
    """
    from combat_engine.engine.cast import Cast
    from combat_engine.engine.dsl import get
    from combat_engine.engine.events import TurnStart

    kept = w.get(me, _Unspent)
    if kept is None or not kept.features:
        return
    for notes in kept.noted.values():
        _put_back(notes)
    live = w.effects.live
    gone = {by for i, by in kept.listening.items() if i not in live}
    gone |= kept.features - set(kept.listening.values()) - kept.silent
    if not gone:
        return
    for i, by in list(kept.listening.items()):
        if by in gone:
            if i in live:
                w.effects.end(live[i], "measured")
            del kept.listening[i]
    before = set(live)
    had = copy.deepcopy(w.get(me, Powers))
    for ref in sorted(gone):
        row = get(ref)
        if row is not None and row.body is not None:
            with contextlib.suppress(Exception):
                row.body(Cast(world=w, me=me, ref=ref, target=me, targets=[me]))
    # Some hand out uses as well, and those came with the creature.
    w.add(me, had)
    for eff in [e for i, e in live.items() if i not in before]:
        if not _listens(eff):
            w.effects.end(eff, "measured")
    new = {i: by for i, by in _listeners(w, me).items() if i not in before}
    kept.listening.update(new)
    kept.noted = {i: _notes(live[i]) if i in new else kept.noted.get(i, [])
                  for i in kept.listening if i in live}
    kept.silent |= gone - set(kept.listening.values())
    # Several ask whether the enemy has had a turn yet. Most have.
    w.bus.emit(TurnStart(actor=foe, round=1))


def _roll_here(w: Any, me: int) -> None:
    """Point the copied modifiers' dice at this board.

    `deepcopy` copies a closure by reference, so a "+1d6" laid in the fight
    still rolled the fight's dice when a rider read it here. #1923.
    """
    held = w.get(me, Mods)
    for m in held.items if held is not None else ():
        if m.dice:
            m.roll = lambda dice=m.dice: sum(w.rng.roll(d).total for d in dice)
        else:
            # Its own function and no dice listed: it may roll the fight's, so it
            # is left out of the estimate rather than called.
            m.roll = None


def _ask_here(world: Any, w: Any, me: int) -> None:
    """Point a copied bonus's question about its target at this board.

    It asked the fight, and the practice enemy isn't in it: "against the undead" was never
    true here. Only what `_pose_the_sort` can pose is asked of this board. #2295, #2312.
    """
    held = w.get(me, Mods)
    for m in held.items if held is not None else ():
        if _condition_asks(m.when, lambda word: _reads_the_sort(word) or _reads_the_hurt(word)):
            m.when = _moved(m.when, world, w, {})


def _moved(held: Any, world: Any, w: Any, done: dict[int, Any]) -> Any:
    """`held` as it would be, had the function that keeps it been made on board `w`."""
    from combat_engine.engine.cast import Cast

    if held is world:
        return w
    if isinstance(held, Cast) and held.world is world:
        there = copy.copy(held)
        there.world = w
        return there
    if not isinstance(held, FunctionType) or not (held.__closure__ or held.__defaults__):
        return held
    if id(held) in done:
        return done[id(held)]
    cells = tuple(CellType() for _ in held.__closure__ or ())
    fn = done[id(held)] = FunctionType(
        held.__code__, held.__globals__, held.__name__, None, cells or None)
    fn.__kwdefaults__ = held.__kwdefaults__
    fn.__defaults__ = tuple(_moved(d, world, w, done) for d in held.__defaults__ or ()) or None
    for cell, was in zip(cells, held.__closure__ or (), strict=True):
        with contextlib.suppress(ValueError):       # not filled yet
            cell.cell_contents = _moved(was.cell_contents, world, w, done)
    return fn


def _new_day(w: Any, me: int) -> None:
    """Forget what it has done this round and this turn: here it is always round 1.

    A hero measured just after their extra dice paid in round 1 looked to have paid here
    too, so every row was priced without them, and kept that price. #2527."""
    known, budget = w.get(me, Powers), w.get(me, Budget)
    if known is not None:
        for spent in (known.latched, known.last_round, known.last_turn):
            spent.clear()
    if budget is not None:
        budget.refresh()
        budget.immediate_round = budget.opportunity_turn = -1


def board(world: Any, eid: int) -> tuple[Any, int, int] | None:
    """A fresh board holding a copy of `eid` and the baseline opponent.

    The baseline is the one `docs/AI_DOCTRINE.md` names and the monster corpus
    sits on: **`content.dummy`**, which is that baseline made into a thing so each
    instrument does not have to rebuild it. `scripts/expect.py` already uses it for
    exactly this and `audit.py` provokes rows against it.

    **This used to assemble its own opponent** -- a second deep copy of the caster
    with its powers stripped and every defence overwritten -- to avoid importing
    `content` from here. Two reasons that is gone:

    * The seam objection was **stale**. It cited "five `engine` -> `content` sites and
      a sixth is not to be added", which is `engine/CLAUDE.md`'s rule; this module
      moved to `policy/` in #228 and `engine/CLAUDE.md:90` says so. `content` imports
      nothing from `policy`, so the edge is legal and cycle-free. It is still a new
      component seam and the commit says so.
    * Duplicating the figures had already produced a **wrong number**. It flattened
      all three non-AC defences to `level + 11`; `dummy.OVER_LEVEL` is
      `{AC: 14, FORT: 12, REF: 12, WILL: 11}` and `scripts/expect.py` records why --
      measured across **1,997 standard monsters**, Fortitude and Reflex sit at
      `level + 12` and only Will at `level + 11`. So every row targeting Fort or Ref
      was priced against a target a point softer than the corpus, in the module that
      now supplies the whole of `hp_swing`.

    `dummy` also brings `scale="monster"` on its defences and initiative, which the
    hand-rolled version did not: without it, `--scaling bounded` would not bound the
    opponent and a bounded measurement was measuring something else.

    Its two rows are `dummy:mba` and `dummy:rba` and that is the feature. A real
    creature's own powers left in place were the original bug: one common creature's
    immediate interrupt makes an attacker reroll on being hit, which turned a third
    of landed hits back into misses and made the closed form look wrong by a third
    when it was the board that was wrong.
    """
    from combat_engine.content import dummy
    from combat_engine.engine.dsl import get
    from combat_engine.engine.ecs import World
    from combat_engine.engine.events import Bus
    from combat_engine.engine.grid import Grid
    from combat_engine.engine.movement import place
    from combat_engine.engine.rng import Rng
    from combat_engine.engine.turns import Encounter
    from combat_engine.policy.doctrine import DoctrinePolicy

    level = _level_of(world, eid)
    try:
        parts = world.components_of(eid)
        w = World(Grid(16, 12), Rng(0), Bus())
        # **Its own id, and the opponent one nobody in the fight has.** A copied
        # modifier's gate still asks about ids in the fight it was laid in, so
        # numbering from 1 made "against that creature" true of a stranger.
        w._next = eid - 1
        me = w.spawn(*[copy.deepcopy(c) for c in parts])
        w._next = STRANGER
        mine = w.get(me, Side)
        if mine is not None:
            mine.team = Team.PC
        _roll_here(w, me)
        _ask_here(world, w, me)
        _new_day(w, me)
        ours, theirs = w.get(me, Mods), world.get(eid, Mods)
        if ours is not None and theirs is not None:
            passing = _passing(world, eid)
            ours.items = [m for m, was in zip(ours.items, theirs.items, strict=True)
                          if id(was) not in passing]
        foe = dummy.spawn(w, level, HOME[1], team=Team.ENEMY)
        # Somebody called in may be measured too, and the next to come here had its number.
        w._next = max(w._next, eid)
        # An encounter has to be running or nothing a class feature arms is
        # armed -- which is exactly where a rogue's extra damage lives, and the
        # whole of what #249 was about.
        #
        # In a fight already begun its features are marked as used, and would not
        # be switched on again here: a rogue without its extra damage. `scrub` does. #2033.
        had = w.get(me, Powers)
        begun = had is not None and any(_is_trait(ref) for ref in had.used)
        Encounter(w).start()
        place(w, me, HOME[0])
        place(w, foe, HOME[1])
        if ours is not None:
            # Starting the fight can lay a standing edge. `OPEN` says who has one. #2033.
            ours.items = [m for m in ours.items if m.what != "gains_ca_when"]
        if had is not None:
            w.add(me, _Unspent(
                copy.deepcopy(had), len(w.bus.log),
                tuple(copy.deepcopy(c) for kind in (Budget, Gear)
                      if (c := w.get(me, kind)) is not None),
                features=frozenset(_listeners(world if begun else w, eid).values()),
                latches=frozenset(w.latches),
                labels=_told_by(world, eid, tuple(
                    r for r in had.all if (p := get(r)) is not None and p.attack))))
        # It moves as it would in the fight, or it walks off and swings at nobody.
        # A row naming no weapon is priced with the one it would use anyway.
        ask = partial(DoctrinePolicy(weighs_steps=False).decide, w)
        w.decider = lambda who, kind, options, prompt: (
            options[0] if kind == "weapon" else ask(who, kind, options, prompt))
    except Exception:
        # A creature that cannot be rebuilt gets no threat rather than crashing
        # a turn. `raw` then reports zero, which reads as "harmless" when it
        # means "unknown" -- the caller cannot tell those apart, so the
        # instrument counts these separately rather than letting them hide.
        return None
    return w, me, foe


def _bench(world: Any, eid: int) -> tuple[Any, int, int] | None:
    """The creature's measuring board, built if there is none. Its prices can be there
    without it: they come back with an old state and the board does not. #2047."""
    boards = memo(world, BOARDS)
    made = boards.get(eid)
    if made is None:
        made = board(world, eid)
        if made is not None:
            boards[eid] = made
    return made


def unarmed(world: Any, eid: int) -> bool:
    """Has this creature nothing to attack with at all?

    A familiar carries `Companion`, `Stats` and no `Powers` whatever, so its
    threat is zero because it has no rows -- not because measuring it failed.
    Worth keeping apart: both come back as 0.0 and only one of them is a bug.
    """
    return not swings(world, eid)


def swings(world: Any, eid: int) -> list[str]:
    """Every row this creature could use: what it knows, and its basic attacks.

    **Judge a creature by this and never by `Powers.known`.** Some heroes know no
    attack power at all and fight with basic attacks; read off `known` alone they
    deal nothing, threaten nobody and have no reason to stand anywhere. #1923.

    The ranged one counts only with something in hand to fire.
    """
    known = world.get(eid, Powers)
    if known is None:
        return []
    gear = world.get(eid, Gear)
    shoots = gear is not None and gear.ranged is not None
    return [r for r in known.all
            if r in known.known or r != known.ranged or shoots]


def how_far(world: Any, eid: int, p: Any) -> int:
    """How far this creature's `p` goes with what it holds, in squares. #1996.

    "Melee weapon" and "ranged weapon" print no number, and the one on the row is a
    stand-in. For a shot it is the normal range: past that it is a worse shot.
    """
    if not p.reach.kind.startswith(("melee", "ranged")):
        return p.reach.size
    store, key = memo(world, ROWS), (eid, p.ref, "how far")
    if key not in store:
        from combat_engine.engine.dsl import _reach_of

        far = _reach_of(world, eid, p.reach, p.ref)
        if p.reach.kind == "ranged" and p.reach.by_weapon:
            gear = world.get(eid, Gear)
            arm = gear.aimed if gear is not None else None
            band = (arm.ranged or arm.thrown) if arm is not None else None
            far -= band[1] - band[0] if band is not None else 0
        elif p.reach.kind == "ranged" and p.reach.long:
            far -= p.reach.long - p.reach.size
        store[key] = far
    return store[key]


#: Squares nobody crosses and then hits with a melee attack in one row. As far as the
#: measuring board goes from `HOME`.
ACROSS = 11


def _afresh(w: Any, me: int, foe: int) -> None:
    """`scrub`, and the same dice for every try. A row that rolls a check was worth more
    or less by how many had been tried before it. #2136."""
    from combat_engine.engine.rng import Rng

    scrub(w, me, foe)
    w.rng = Rng(0)


def raw(world: Any, eid: int) -> float:
    """Best-case damage over `ROUNDS` rounds, in hit points.

    The sum of the `ROUNDS` highest-scoring rows the creature knows, each priced
    by `expect.expected` against the baseline opponent.
    """

    if unarmed(world, eid):
        return 0.0
    made = board(world, eid)
    if made is None:
        return 0.0
    w, me, foe = made
    known = w.get(me, Powers)
    if known is None:
        return 0.0
    scored: list[float] = []
    for ref in swings(w, me):
        _afresh(w, me, foe)      # see `scrub`: without it each row inherits the last
        try:
            got = _expect(w, me, ref, foe)
        except Exception:
            # A row that cannot be evaluated standing still -- one reading
            # `c.trigger` has no triggering event -- contributes nothing. The
            # module docstring says so; it is a floor, not a measurement.
            continue
        if got > 0:
            scored.append(got)
    scored.sort(reverse=True)
    return sum(scored[:ROUNDS])


#: Per (board, caster, row) expected damage against the baseline. Separate from
#: `_CACHE` because it is keyed on three things and filled one row at a time.

#: One scratch board per caster, kept because building it is the expensive part
#: and every row of that caster is measured on the same one.


#: Where `board` stands the two creatures. `scrub` puts them back.
HOME = ((4, 6), (5, 6))
#: How far off the opponent stands for a row that charges.
CHARGE_ROOM = 4


#: How often `scrub` looks. Bounded, for a pair that would lay each other for ever.
SWEEPS = 5


def _beside(me: int) -> int:
    """The number a bystander has on `me`'s board. A bystander asked whom to attack is
    measured too, on a board of its own, and mustn't be swept off that. #2020."""
    return BYSTANDER + (me == BYSTANDER)


def scrub(w: Any, me: int, foe: int) -> None:
    """Put a measuring board back the way `board` left it.

    **Without this every row is measured on the wreckage of the last one.**
    `expect.expected` restores hit points after each path and nothing else, so a
    row that marks the target, knocks it prone or lays a penalty on it leaves that
    standing -- and every row measured afterwards is priced against a weakened
    creature. The board is cached per caster, so this applied to all of them.

    Measured on a level-5 fighter's 37 rows, shared board against a fresh one:
    7 rows differed and **every difference was an overstatement**, the worst
    8.80 against 6.35, and its best row read 19.73 instead of 18.57. Order
    dependent too, since it depended on which row happened to be measured first.

    `Effects.end` is the right tool rather than clearing `live` by hand: it
    runs the effect's `on_end` and drops its bus subscriptions, so nothing is
    left watching. An `on_end` may lay something new, so it looks more than once.
    """
    from combat_engine.engine.movement import place

    kept = w.get(me, _Unspent)
    ears = kept.listening if kept is not None else ()
    # Ending one can lay another. #2311.
    for _ in range(SWEEPS):
        left = [eff for eff in w.effects.live.values() if eff.id not in ears
                and {eff.owner, eff.source, eff.clock} & {me, foe}]
        if not left:
            break
        for eff in left:
            w.effects.end(eff, "measured")
    # A bystander, and whoever a row brought in. #2137.
    for who in [e for e, _ in w.each(Health) if e not in (me, foe)]:
        w.despawn(who)
    if (hung := w.get(me, Shrouds)) is not None:
        hung.on, hung.count = 0, 0
    if kept is not None:
        w.latches.intersection_update(kept.latches)
    _switch_on(w, me, foe)
    if kept is not None:
        for label in sorted(kept.labels - {e.label for e in w.effects.of(me)}):
            w.effects.apply(me, me, When.ENCOUNTER, label=label, by="measured")
    for who in (me, foe):
        health = w.get(who, Health)
        if health is not None:
            health.hp = health.max_hp
            # Left standing, they soak up what the next row deals.
            health.temp = 0
    # A rider with a limited number of uses is spent by the first row that sets
    # it off, and every row after it would be measured without. #1923.
    if kept is not None:
        for c in (kept.powers, *kept.rest):
            # Nine tries in ten spend nothing, and a copy is slow. #2047.
            if w.get(me, type(c)) != c:
                w.add(me, copy.deepcopy(c))
        # Blanked and not cut: some rows remember an event by its number, and a cut
        # would hand the same number out twice.
        log = w.bus.log
        for n in range(kept.told, len(log)):
            log[n] = Note(text="")
            log[n].seq = n
        kept.told = len(log)
    # A push or a slide moves them, and the next row would then be measured at a
    # different range -- which silently changes whether it can reach at all.
    place(w, me, HOME[0])
    place(w, foe, HOME[1])



#: How often the enemy strikes to see what that brings back.
BLOWS = 6

#: Refs that reach these two readers and name no row with a body. Measured
#: rather than guessed: instrumenting all four `except Exception` sites here
#: and running the seven `replay` fixtures absorbed **125 exceptions, every
#: one of them `ValueError: <ref> has no body to run`** --
#:
#:     96x  standard / move / minor   -- action KINDS, not refs
#:     29x  w3629, w3660, w:wand, …   -- weapon refs
#:
#: An `Action.ref` is not always a row: an action whose kind is its own name
#: carries that word, and a basic attack carries the weapon it swings. Both
#: are perfectly legal and neither has a body. Each one was costing a
#: scratch-board rebuild and an exception to arrive at the answer "this row
#: leaves nothing", which is **the same answer a row that really leaves
#: nothing gives** -- so the cost was invisible and so was the category
#: error.
#:
#: Asked before the board is built now. The `except` clauses stay: a row
#: *with* a body can still raise, and that case is a floor rather than a
#: measurement, which the module docstring already says.
def _expect(w: Any, me: int, ref: str, foe: int,
            lay: Callable[[], object] | None = None, **kw: Any) -> float:
    """`expect.expected` on a practice board, its features listening for every outcome.

    `lay` puts down what the board was given for this try. It is called again when an
    outcome used some of it up: a bonus to the next attack was gone after the first
    outcome, and the others went without. #2294.
    """
    from combat_engine.engine.expect import expected

    kept = w.get(me, _Unspent)

    def laid() -> set[int]:
        """What stands there, but for its features: `_switch_on` sees to those."""
        return set(w.effects.live) - set(kept.listening if kept is not None else ())

    stood, unseen = laid(), unseen_by(w, foe, me)

    def again() -> None:
        # Its first blow gives it away, and the next outcome begins before that. #2542.
        if lay is not None and (not stood <= set(w.effects.live)
                                or unseen_by(w, foe, me) != unseen):
            _afresh(w, me, foe)
            lay()
            stood.clear()
            stood.update(laid())
        _switch_on(w, me, foe)

    return float(expected(w, me, ref, foe, again=again, **kw))


def _runnable(ref: str) -> bool:
    """Does this ref name a declared row with a body to run?"""
    from combat_engine.engine.dsl import get

    p = get(ref) if ref else None
    return p is not None and getattr(p, "body", None) is not None


@cache
def _is_terrain_power(ref: str) -> bool:
    """Does this ref name one of the 24 printed terrain powers? `#1108`.

    Asked of the `terrain` table rather than of the ref's shape: `x2_` also
    prefixes the 121 fantastic-terrain regions, which are not powers and
    have no feature to stand next to.
    """
    from combat_engine.db import game

    try:
        got = game().execute(
            "SELECT 1 FROM terrain WHERE ref = ? AND kind = 'terrain power'",
            (ref,),
        ).fetchone()
    except Exception:
        return False
    return got is not None


#: How `query.kinds_of` finds a word laid on a creature.
POSED = "measured origin:"
#: In a `sort`: the attacker has combat advantage on the target. Not a type word.
OPEN = "open to the attacker"
#: In a `sort`: the target has lost some hit points already. #2312.
HURT = "hurt already"
#: In a `sort`: the target can't see the attacker. #2542.
UNSEEN = "can't see the attacker"
#: And won't when the first blow has landed: a veil that lasts the whole attack, or a blind
#: enemy. One who only hides is seen from then on.
STILL_UNSEEN = "can't see the attacker at all"
#: In a `sort`: the attacker has laid this row on the target, a quarry or a curse or an
#: oath. And that another enemy stands beside the attacker, which some of them mind. #2401.
MARKED = "marked by the attacker:"
#: In a `sort`: how many shrouds of the attacker's the target carries. Posed before a mark,
#: which adds one. #2504.
SHROUDED = "carries shrouds:"
CROWDED = "another beside the attacker"
#: Somebody of this side stands beside the one attacked, and not beside the attacker. #2430.
BESIDE = {Team.ENEMY: "a foe beside the target", Team.PC: "a friend beside the target"}
#: More hit points than any row takes off.
PLENTY = 100_000


def _code_asks(fn: Any, words: Callable[[Any], bool]) -> bool:
    """Does this function's code hold a name or a string that `words` says yes to? Any
    helper it calls is read too, its own or one the content shares, and theirs. #2712."""

    todo, seen = [fn], set()
    while todo:
        fn = todo.pop()
        if id(fn) in seen or getattr(fn, "__code__", None) is None:
            continue
        seen.add(id(fn))
        home, codes = getattr(fn, "__globals__", {}), [fn.__code__]
        while codes:
            code = codes.pop()
            if any(words(w) for w in (*code.co_names, *code.co_consts) if isinstance(w, str)):
                return True
            codes += [c for c in code.co_consts if isinstance(c, CodeType)]
            todo += [held for n in code.co_names if (held := home.get(n)) is not None
                     and (where := getattr(held, "__module__", None) or "")
                     and (where == fn.__module__ or where.startswith("combat_engine.content."))]
    return False


def _names(ref: str, body: Any) -> list[str]:
    """The other rows of the same creature that this one's code names."""
    whose = ref.partition("a")[0]
    return [c for c in body.__code__.co_consts
            if isinstance(c, str) and c != ref and c.partition("a")[0] == whose]


@cache
def swings_with(ref: str) -> tuple[str, ...]:
    """The attacks a row makes that rolls none of its own: "makes two claw attacks".

    Without them it was worth the same against anybody, however hard to hit. #2548."""
    from combat_engine.engine.dsl import get

    p = get(ref) if ref else None
    if p is None or p.body is None or p.attack is not None or p.target.side != "enemy":
        return ()
    return tuple(r for r in _names(ref, p.body)
                 if (row := get(r)) is not None and row.attack is not None)


def _row_asks(ref: str, words: Callable[[Any], bool]) -> bool:
    """Does this row ask it, or a row that it swings with? "Makes two of its claw attacks"
    names the claw, and it's the claw that asks. #2542."""
    from combat_engine.engine.dsl import get

    todo, seen = [ref], set()
    while todo:
        name = todo.pop()
        p = get(name) if name and name not in seen else None
        seen.add(name)
        if p is None or p.body is None:
            continue
        if _code_asks(p.body, words):
            return True
        todo += _names(name, p.body)
    return False


def _reads_the_edge(word: str) -> bool:
    return word == "advantage" or word in {
        "had_advantage", "has_advantage", "has_combat_advantage", "advantage_on_roll"}


@cache
def _asks_the_sort(ref: str) -> bool:
    """Does this row ask what sort of creature it is aimed at?"""
    return _row_asks(ref, _reads_the_sort)


def _reads_the_sort(word: str) -> bool:
    return word in {"is_kind", "kinds_of"}


@cache
def _asks_the_edge(ref: str) -> bool:
    """Does this row do something else to an enemy its user has the edge on?"""
    return _row_asks(ref, _reads_the_edge)


def minds_the_edge(world: Any, eid: int, ref: str) -> bool:
    """Is this row worth more, by `eid`, than its better odds against an enemy it has
    the edge on? By the row, by a feature that listens, or by a bonus that asks."""
    if _asks_the_edge(ref):
        return True
    return _heeds(world, eid, "edge", _asks_the_edge, _reads_the_edge)


@cache
def _asks_the_hurt(ref: str) -> bool:
    """Does this row ask if somebody has lost any hit points?"""
    return _row_asks(ref, _reads_the_hurt)


def _reads_the_hurt(word: str) -> bool:
    return word == "wounded"


@cache
def _asks_the_unseen(ref: str) -> bool:
    """Does this row ask who can see its user?"""
    return _row_asks(ref, _reads_the_unseen)


def _reads_the_unseen(word: str) -> bool:
    return word in {"unseen_by", "_unseen_by", "unseen_by_it", "hidden_from"}


@cache
def _answers(ref: str) -> bool:
    """Does this row go off in answer to something, and not when it is picked?"""
    from combat_engine.engine.dsl import get

    p = get(ref) if ref else None
    return p is not None and bool(p.triggers)


def _condition_asks(when: Any, words: Callable[[Any], bool]) -> bool:
    """Does what a bonus waits for ask this? An item's condition is wrapped in others: held
    by the outer one, or handed to it as a default. #2295."""
    todo, seen = [when], set()
    while todo:
        fn = todo.pop()
        if not isinstance(fn, FunctionType) or id(fn) in seen:
            continue
        seen.add(id(fn))
        if _code_asks(fn, words):
            return True
        todo += fn.__defaults__ or ()
        for cell in fn.__closure__ or ():
            with contextlib.suppress(ValueError):       # not filled yet
                todo.append(cell.cell_contents)
    return False


def _heeds(world: Any, eid: int, what: str, row_asks: Callable[[str], bool],
           words: Callable[[str], bool]) -> bool:
    """Does a feature of `eid`'s that listens ask this, a power it holds that answers its
    own blow, or a bonus it has?"""
    store = memo(world, ROWS)
    if (eid, what) not in store:
        mods, known = world.get(eid, Mods), world.get(eid, Powers)
        store[eid, what] = any(
            row_asks(by) for by in {*_listeners(world, eid).values(), *(
                r for r in (known.known if known is not None else ()) if _answers(r))}
        ) or any(_condition_asks(m.when, words)
                 for m in (mods.items if mods is not None else ()))
    return store[eid, what]


@cache
def may_call(ref: str) -> bool:
    """Could using this row bring another creature onto the board? Read off its text."""
    from combat_engine.engine.dsl import get

    p = get(ref) if ref else None
    if p is None or p.body is None or p.action is ActionType.NONE or p.triggers:
        return False
    try:
        return ".summon(" in inspect.getsource(p.body)
    except (OSError, TypeError):
        return False


def called(world: Any, eid: int, ref: str) -> tuple[tuple[tuple[float, float], ...], float]:
    """Whoever this row brings in, each as its best round, in hit points of damage, and its
    hit points. And what calling them costs its user, in hit points. #2031.

    Tried on a board of its own and thrown away: who comes joins the order of turns.
    """
    from combat_engine.engine.cast import Cast
    from combat_engine.engine.dsl import get
    from combat_engine.engine.events import Summoned, TurnEnd

    if not may_call(ref):
        return (), 0.0
    store, key = memo(world, ROWS), (eid, ref, "called")
    if key in store:
        return store[key]
    store[key] = (), 0.0
    made = board(world, eid)
    if made is None:
        return (), 0.0
    w, me, foe = made
    came: list[int] = []
    w.bus.on(Summoned, lambda ev: came.append(ev.summon) if ev.actor == me else None)
    had = w.need(me, Health).hp
    row = get(ref)
    aim = foe if row.target.side == "enemy" else me
    try:
        row.body(Cast(world=w, me=me, ref=ref, target=aim, targets=[aim]))
    except Exception:
        return (), 0.0  # like `raw`: a row that can't be tried is worth nothing
    # Some are gone again when the turn is over.
    w.bus.emit(TurnEnd(actor=me, round=1))
    ours = w.need(me, Side).team
    own = w.need(me, Health)
    store[key] = tuple(
        (potential(w, e), float(effective_hp(w, e))) for e in came
        if (its := w.get(e, Side)) is not None and its.team is ours
        and w.get(e, Position) is not None), float(max(0, had - own.hp))
    return store[key]


@cache
def is_mark(ref: str) -> bool:
    """Does this row single out one enemy, for no attack? What it is worth is what it does
    for the blows that follow. #2401."""
    from combat_engine.engine.dsl import get

    p = get(ref) if ref else None
    return (p is not None and p.body is not None and p.attack is None and not p.triggers
            and p.action in (ActionType.MINOR, ActionType.FREE)
            and p.target.side == "enemy" and p.target.count == 1 and not p.target.everyone)


def _marks(world: Any, eid: int, target: int) -> frozenset[str]:
    """The marks of its own that stand on this target, and whether it is alone with it."""
    store = memo(world, ROWS)
    if (eid, "marks") not in store:
        known = world.get(eid, Powers)
        store[eid, "marks"] = known is not None and any(
            is_mark(r) and mark_pays(world, eid, r) for r in known.known)
    if not store[eid, "marks"]:
        return frozenset()
    # On the target, or on itself with the target named: a quarry is held by the hunter.
    laid = [*world.effects.of(target), *(
        e for e in world.effects.of(eid) if any(target in rel[1:] for rel in e.relations))]
    on = frozenset(MARKED + e.by for e in laid
                   if e.source == eid and is_mark(e.by) and mark_pays(world, eid, e.by))
    if (count := shrouds(world, eid, target)):
        on |= {f"{SHROUDED}{count}"}
    return on | {CROWDED} if on and crowded(world, eid, target) else on


def shrouds(world: Any, eid: int, target: int) -> int:
    """How many of its shrouds this target carries."""
    held = world.get(eid, Shrouds)
    return held.count if held is not None and held.on == target else 0


def _moves_the_shrouds(world: Any, eid: int, ref: str) -> bool:
    """Does this mark hang a shroud? Then it is paid once, and not round after round."""
    store, key = memo(world, ROWS), (eid, "shrouds", ref)
    if key not in store:
        made = _bench(world, eid)
        store[key] = False
        if made is not None:
            w, me, foe = made
            _afresh(w, me, foe)
            _pose_the_sort(w, me, foe, frozenset({MARKED + ref}))
            store[key] = shrouds(w, me, foe) > 0
            _afresh(w, me, foe)
    return store[key]


def _coats(world: Any, eid: int, target: int) -> frozenset[str]:
    """What this creature has coated a weapon with, for a blow at this target. #2290.

    `Cast.apply_poison` waits for a hit, so nothing on the creature shows it. It is posed
    as a mark is, by coating the weapon again on the measuring board, where a blow with
    another one gains nothing. Nor does a target that this already burns.
    """
    on = [e.by for e in world.effects.of(eid)
          if e.source == eid and e.by and e.label.startswith(f"{e.by} coated ")]
    return frozenset(MARKED + by for by in on if not any(
        e.by == by and e.source == eid and e.ongoing for e in world.effects.of(target)))


def crowded(world: Any, eid: int, target: int) -> bool:
    """Is an enemy other than `target` beside this creature?"""
    from combat_engine.engine.query import adjacent, enemies

    return any(foe != target and adjacent(world, eid, foe) for foe in enemies(world, eid))


def sort_of(world: Any, ref: str, target: int) -> frozenset[str]:
    """The target's type words, if this row asks for them. Empty for any other row,
    so that it is measured once and not once for each sort of creature. #2089."""
    return kinds_of(world, target) if _asks_the_sort(ref) else frozenset()


def _stays_unseen(world: Any, eid: int, target: int) -> bool:
    """Would this target still not see it after its first blow?"""
    pair = (Relation.HIDDEN_FROM, eid, target)
    return is_(world, target, Condition.BLINDED) or any(
        pair in e.relations and not e.shown_by_attack and not e.suspended
        for e in world.effects.live.values())


def _sort_for(world: Any, eid: int, ref: str, target: int) -> frozenset[str]:
    """`sort_of`, and whether `eid` has the edge on this target, if this row by this
    creature does more for it than land more often. #2033."""
    from combat_engine.engine.dsl import get

    sort = sort_of(world, ref, target) | _marks(world, eid, target) | _coats(
        world, eid, target)
    # A feat or an item can ask it as well as the row, for every blow of its owner. #2295.
    if _heeds(world, eid, "sort", _asks_the_sort, _reads_the_sort):
        sort |= kinds_of(world, target)
    health = world.get(target, Health)
    if health is not None and health.hp < health.max_hp and (
            _asks_the_hurt(ref) or _heeds(world, eid, "hurt", _asks_the_hurt, _reads_the_hurt)):
        sort |= {HURT}
    if (_asks_the_unseen(ref) or _heeds(world, eid, "unseen", _asks_the_unseen,
                                        _reads_the_unseen)) and unseen_by(world, target, eid):
        sort |= {STILL_UNSEEN if _stays_unseen(world, eid, target) else UNSEEN}
    if not minds_the_edge(world, eid, ref):
        return sort
    store = memo(world, CHANCE)
    key = (getattr(world, "round", 0), eid, target, ref, OPEN)
    if key not in store:
        p = get(ref)
        store[key] = p is not None and (
            p.attack is not None or bool(swings_with(ref))) and has_combat_advantage(
            world, eid, target, ref, mode=p.reach.kind if p.reach else "")
    return sort | {OPEN} if store[key] else sort


def spares(world: Any, eid: int, ref: str, target: int) -> bool:
    """Does this row do nothing to a creature of that sort, though it would to another?
    An attack on the undead aimed at the living, say. #2089."""
    sort = sort_of(world, ref, target)
    return bool(sort) and not row_damage(world, eid, ref, sort=sort) and not row_effects(
        world, eid, ref, sort=sort)


def _pose_the_sort(w: Any, me: int, foe: int, sort: frozenset[str]) -> None:
    """Make the baseline opponent count as this sort. `scrub` takes it off again."""
    from combat_engine.engine.cast import Cast
    from combat_engine.engine.dsl import get

    for word in sorted(sort):
        if word == CROWDED:
            _crowd(w, me)
            continue
        if (side := next((s for s, it in BESIDE.items() if word.startswith(it)), None)):
            far = word.removeprefix(BESIDE[side] + ", ")
            _crowd(w, me, side, int(far.rstrip("+")), 1 + far.endswith("+"))
            continue
        if word.startswith(SHROUDED):
            w.add(me, Shrouds(on=foe, count=int(word.removeprefix(SHROUDED))))
            continue
        if word.startswith(MARKED):
            # By a real `Cast`: what a mark pays on a later hit is noted by whoever laid it,
            # and the one that measures would note it in a sum already read. #2401.
            row = get(ref := word.removeprefix(MARKED))
            if row is not None and row.body is not None:
                with contextlib.suppress(Exception):
                    row.body(Cast(world=w, me=me, ref=ref, target=foe, targets=[foe]))
            continue
        if word == HURT:
            hurt = w.get(foe, Health)
            hurt.hp = hurt.max_hp - 1
            continue
        if word in (UNSEEN, STILL_UNSEEN):
            veil = w.effects.apply(me, me, When.ENCOUNTER, by="measured",
                                   relations=[(Relation.HIDDEN_FROM, me, foe)])
            veil.shown_by_attack = word == UNSEEN       # #2547
            continue
        if word == OPEN:
            w.effects.apply(foe, me, When.ENCOUNTER, by="measured",
                            relations=[(Relation.GRANTS_CA_TO, foe, me)])
            continue
        w.effects.apply(foe, me, When.ENCOUNTER, label=f"{POSED}{word}", by="measured")


def _crowd(w: Any, me: int, beyond: Team | None = None, gap: int = 1, many: int = 1) -> None:
    """Stand a second enemy beside the creature, or `many` of side `beyond`, `gap` squares
    behind the baseline and out of the creature's reach. `scrub` takes them away."""
    from combat_engine.content import dummy

    x, y = HOME[0] if beyond is None else HOME[1]
    had, w._next = w._next, _beside(me) - 1
    for at in ([(x, y + 1)] if beyond is None
               else [(x + gap, y + 1), (x + gap, y - 1)][:many]):
        # As hard to hit as the baseline: a burst beside the target rolls against it. #2518.
        body = w.need(dummy.spawn(w, _level_of(w, me), at, team=beyond or Team.ENEMY), Health)
        if beyond is not None:
            # Enough to be hurt on every path, as what comes off is what is counted.
            body.hp = body.max_hp = PLENTY
    w._next = had


def _pose_the_feature(w: Any, me: int, ref: str) -> None:
    """Put the thing a terrain power comes out of on the measuring board.

    `#1108`. These rows print *"Requirement: you must be adjacent to a
    <feature>"*, and `board` lays a caster and a dummy on bare ground --
    so the body returned at its first line and **`row_damage` answered
    0.0 for a row printing 10 fire damage.** The AI then priced the whole
    payoff at nothing and a terrain power lost to ending the turn by
    0.001.

    The same pose `audit.board` and `story.run.place_features` make, for
    the same reason: the feature is the row's context, not its target.

    Idempotent, because `row_damage` reuses one board per creature and
    `scrub` does not sweep zones -- laying a second copy each call would
    let the probe's answer drift with how many rows had been priced
    before it.

    Adjacent, and `power_reach` generous: the requirement is about
    standing next to the thing, and a probe that fails it is measuring the
    board rather than the row.
    """
    if not _is_terrain_power(ref):
        return
    from combat_engine.engine.components import Position
    from combat_engine.engine.durations import When
    from combat_engine.engine.zones import Zone

    for _eid, zone in w.each(Zone):
        if zone.power == ref:
            return
    stood = w.get(me, Position)
    if stood is None:
        return
    beside = (stood.square[0] + 1, stood.square[1])
    w.zones.create(0, ref, frozenset({beside}), When.ENCOUNTER,
                   power=ref, power_uses=0, power_reach=2)


#: A held weapon by ref, and which half of a "Melee or Ranged" line it is used for.
#: `""` is what the creature would use anyway, and `None` that for the first half. A
#: shot priced as a swing had the wrong weapon's dice and reach. #2160, #2162.
Arm = tuple[str, int] | None


def _with(ref: str, arm: Arm) -> str:
    """What a row's prices are kept under: a second weapon has prices of its own."""
    return ref if arm is None else f"{ref} with {arm[0]} {arm[1]}"


def _taking(w: Any, me: int, arm: Arm) -> Any:
    gear = w.get(me, Gear) if arm is not None else None
    return contextlib.nullcontext() if arm is None or gear is None else gear.taking(arm[0])


def _key(eid: int, ref: str, arm: Arm, sort: frozenset[str], *more: str) -> tuple:
    """Where a price is kept. The sort is in it only for a row that asks."""
    return (eid, _with(ref, arm), *((sort,) if sort else ()), *more)


def row_damage(world: Any, eid: int, ref: str, arm: Arm = None,
               sort: frozenset[str] = frozenset()) -> float:
    """What one row of `eid`'s would deal to the baseline opponent, in hp.

    How hard the row hits, not whether it lands against any particular creature:
    `expected_vs` is what scales it to a real target. Against the baseline so that
    two rows, and two creatures, are comparable.

    `sort` makes the baseline an undead, a demon and so on. Get it from `sort_of`.
    """
    return _tried(world, eid, ref, _key(eid, ref, arm, sort), arm, sort)


def _burns(world: Any, eid: int, ref: str, arm: Arm = None,
           sort: frozenset[str] = frozenset()) -> frozenset[DamageType]:
    """The kinds of ongoing damage the row leaves. Noted when it is tried."""
    row_damage(world, eid, ref, arm, sort)
    return memo(world, ROWS).get(_key(eid, ref, arm, sort, "burns"), frozenset())


def _at_once(world: Any, eid: int, ref: str, arm: Arm = None,
             sort: frozenset[str] = frozenset()) -> float:
    """`row_damage` without the ongoing damage it leaves."""
    return _tried(world, eid, ref, _key(eid, ref, arm, sort, "at once"), arm, sort,
                  ticks=Fraction(0))


def _tried(world: Any, eid: int, ref: str, key: tuple, arm: Arm = None,
           sort: frozenset[str] = frozenset(), **kw: Any) -> float:
    """What the row does on the measuring board, kept under `key`."""
    from combat_engine.engine.dsl import get
    from combat_engine.engine.movement import place

    store = memo(world, ROWS)
    got = store.get(key)
    if got is not None:
        return got
    if not _runnable(ref):
        store[key] = 0.0
        return 0.0
    made = _bench(world, eid)
    if made is None:
        store[key] = 0.0
        return 0.0
    w, me, foe = made
    _afresh(w, me, foe)
    # After `scrub`, which puts the board back and does not sweep zones.
    _pose_the_feature(w, me, ref)
    _pose_the_sort(w, me, foe, sort)
    kinds: set[DamageType] = set()
    paths: list[Way] = []
    if arm is not None:
        kw["branch"] = arm[1]
    try:
        with _taking(w, me, arm):
            out = _expect(w, me, ref, foe, partial(_pose_the_sort, w, me, foe, sort),
                          burns=kinds, paths=paths, **kw)
        if not out and (p := get(ref)) is not None and p.charges:
            # Nobody charges the enemy beside them. #2039.
            _afresh(w, me, foe)
            _pose_the_sort(w, me, foe, sort)
            place(w, foe, (HOME[0][0] + CHARGE_ROOM, HOME[0][1]))
            out = _expect(w, me, ref, foe, burns=kinds, paths=paths, **kw)
    except Exception:
        out, paths = 0.0, []
    store[key] = out
    store[_key(eid, ref, arm, sort, "burns")] = frozenset(kinds)
    # One roll that does the same on every hit, and nothing on a miss, needs no paths.
    store[*key, "paths"] = tuple(paths)
    store[*key, "plain"] = len({w.dealt for w in paths}) < 2 and all(
        (w.hits, w.misses, w.near) == (1, 0, ()) for w in paths)
    return out


def spreads(world: Any, eid: int, ref: str, side: Team, arm: Arm = None,
            gap: int = 1, more: bool = False) -> float:
    """The hit points `ref` takes off one more of `side`, `gap` squares from its target,
    or off two of them if `more`. Under 0 is on the user's side of it. #2430, #2518.

    What *they* take, and not what the row does more of with them there: a friend across
    the target makes a flank, and that read as harm to the friend.

    `side` is as the measuring board has it, where the user is a hero."""
    sort = frozenset({f"{BESIDE[side]}, {gap}{'+' * more}"})
    return _tried(world, eid, ref, _key(eid, ref, arm, sort, "spread"), arm, sort,
                  only=(_beside(eid), _beside(eid) + 1))


def takes_one(world: Any, eid: int, ref: str, side: Team, arm: Arm = None) -> bool:
    """With two of `side` there, does `ref` still hurt only one? #2518."""
    at = -2 if round_its_user(world, eid, ref, side, arm) else 1
    return (spreads(world, eid, ref, side, arm, at, more=True)
            < 1.5 * spreads(world, eid, ref, side, arm, at))


@cache
def _may_reach_on(ref: str) -> bool:
    """Could the row's own text hurt somebody other than its target? Read off the text, so
    that only those are tried with somebody farther from the target."""
    from combat_engine.engine.dsl import get

    p = get(ref)
    try:
        text = inspect.getsource(p.body) if p is not None and p.body is not None else ""
    except (OSError, TypeError):
        return False
    return "on=" in text


#: How far from the target of a row somebody else is looked for.
SPLASH = 5


def round_its_user(world: Any, eid: int, ref: str, side: Team, arm: Arm = None) -> bool:
    """Does the rest of this blow go off round the one who strikes it? #2518.

    It then hurts somebody at their back, two squares from the target, and nobody two
    squares behind the target.
    """
    return (_may_reach_on(ref) and spreads(world, eid, ref, side, arm, -2) > 0
            and not spreads(world, eid, ref, side, arm, 2))


def splash_at(world: Any, eid: int, ref: str, side: Team, gap: int, arm: Arm = None,
              mine: int = 0) -> float:
    """`spreads` for somebody `gap` squares from the target, and `mine` from the user if it
    may go off round them. One that hurts nobody beside its target is not tried farther
    off."""
    if mine and round_its_user(world, eid, ref, side, arm):
        # Counted from the user, so tried at their back, one farther from the target.
        at = 1 if gap <= 1 and mine == 1 else mine + 1
        return spreads(world, eid, ref, side, arm, -at) if at <= HOME[1][0] else 0.0
    near = spreads(world, eid, ref, side, arm)
    if gap <= 1 or not near:
        return near
    return spreads(world, eid, ref, side, arm, gap) if _may_reach_on(ref) else 0.0


def still_to_swing(world: Any, eid: int, ref: str) -> bool:
    """Is `eid` in the middle of `ref` with a melee attack of it yet to make? #2386.

    How many it makes is what it made on the measuring board, where the one enemy is
    beside it, so a second at "a different target" is not counted. A row that does as
    much from across the board needs nobody close.
    """
    from combat_engine.engine.events import AttackDeclared, PowerUsed

    made = 0
    for ev in reversed(world.bus.log):
        if isinstance(ev, AttackDeclared) and ev.attacker == eid:
            made += 1
        elif isinstance(ev, PowerUsed) and ev.actor == eid and ev.power == ref:
            break
    else:
        return False
    row_damage(world, eid, ref)
    paths = memo(world, ROWS).get((*_key(eid, ref, None, frozenset()), "paths"), ())
    most = max((way.hits + way.misses for way in paths), default=0)
    return made < most and not lands_from(world, eid, ref, ACROSS)


def lands_from(world: Any, eid: int, ref: str, gap: int) -> float:
    """The share of `row_damage` this row still does to somebody `gap` squares off.

    For a row that picks its own victim. Whether it walks there first is in its
    body, so it is tried on the measuring board at that distance. #2006.
    """
    from combat_engine.engine.movement import place

    full = row_damage(world, eid, ref)
    if full <= 0 or gap <= 1:
        return 1.0 if full > 0 else 0.0
    store = memo(world, ROWS)
    key = (eid, ref, gap)
    got = store.get(key)
    if got is None:
        made = _bench(world, eid)
        x, y = HOME[0]
        got = 0.0
        if made is not None and x + gap < made[0].grid.width:
            w, me, foe = made
            _afresh(w, me, foe)
            _pose_the_feature(w, me, ref)
            place(w, foe, (x + gap, y))
            with contextlib.suppress(Exception):
                got = _expect(w, me, ref, foe) / full
        store[key] = got
    return got


def boost_gain(world: Any, eid: int, ref: str, blow: str, targets: tuple[int, ...]) -> float:
    """What using `ref` first adds to one use of `blow`, in hit points. #2288.

    An edge it gives is worth nothing against targets it already has the edge on.
    """
    from combat_engine.engine.dsl import get

    p = get(blow)
    has = p is not None and all(
        has_combat_advantage(world, eid, t, blow, mode=p.reach.kind if p.reach else "")
        for t in targets)
    return stance_gain(world, eid, ref, blow, frozenset({OPEN} if has else ()))


def _plain_blow(world: Any, eid: int) -> str:
    """The hardest blow at one enemy that this creature can strike again and again."""
    from combat_engine.engine.dsl import get

    return max((r for r in swings(world, eid) if (p := get(r)) is not None
                and p.attack is not None and not p.target.everyone and p.usage is Usage.AT_WILL
                and row_damage(world, eid, r) > 0),
               key=lambda r: (row_damage(world, eid, r), r), default="")


def mark_pays(world: Any, eid: int, ref: str) -> bool:
    """Do this creature's blows do more to an enemy it has laid this on? #2401."""
    store, key = memo(world, ROWS), (eid, "pays", ref)
    if key not in store:
        blow = _plain_blow(world, eid)
        store[key] = bool(blow) and (
            row_damage(world, eid, blow, sort=frozenset({MARKED + ref}))
            > row_damage(world, eid, blow))
    return store[key]


def for_blows(world: Any, eid: int, ref: str) -> bool:
    """Does this mark do its work through the blows of whoever lays it? Then one that adds
    nothing to them does nothing: an oath of the sword, held by somebody who shoots. #2401."""
    from combat_engine.engine.events import AttackDeclared, AttackRolled, Hit

    store, key = memo(world, ROWS), (eid, "for blows", ref)
    if key not in store:
        made = _bench(world, eid)
        store[key] = False
        if made is not None:
            w, me, foe = made
            _afresh(w, me, foe)
            _pose_the_sort(w, me, foe, frozenset({MARKED + ref}))
            store[key] = any(
                e.by == ref and (
                    any(sub.etype in (AttackDeclared, AttackRolled, Hit) for sub in e.subs)
                    or any(who == me and m.what in ("attack", "damage", "attack_rolls_twice")
                           for who, m in e.mods))
                for e in w.effects.of(me))
            _afresh(w, me, foe)
    return store[key]


def mark_worth(world: Any, eid: int, ref: str, target: int, now: bool) -> float:
    """What laying this mark on `target` adds to this creature's plain blows, in hit points,
    for as long as both last. `now` is whether it still has this turn's attack to make."""
    rounds = min(rounds_left(world, eid), rounds_left(world, target)) - (not now)
    if _moves_the_shrouds(world, eid, ref):
        rounds = min(1.0, rounds)
    return max(0.0, rounds) * max(0.0, mark_gain(
        world, eid, ref, _plain_blow(world, eid), target))


def mark_gain(world: Any, eid: int, ref: str, blow: str, target: int) -> float:
    """What laying this mark on `target` first adds to one use of `blow`, in hit points."""
    sort = _sort_for(world, eid, blow, target)
    if MARKED + ref in sort:
        return 0.0
    more = sort | {MARKED + ref} | ({CROWDED} if crowded(world, eid, target) else frozenset())
    gain = row_damage(world, eid, blow, sort=more) - row_damage(world, eid, blow, sort=sort)
    held = world.get(eid, Shrouds)
    if (held is not None and held.count and held.on != target and alive(world, held.on)
            and _moves_the_shrouds(world, eid, ref)):
        # They leave whoever carries them now. #2504.
        there = _sort_for(world, eid, blow, held.on)
        bare = frozenset(w for w in there if not w.startswith(SHROUDED))
        gain -= (row_damage(world, eid, blow, sort=there)
                 - row_damage(world, eid, blow, sort=bare))
    return gain


def stance_gain(world: Any, eid: int, ref: str, blow: str = "",
                sort: frozenset[str] = frozenset()) -> float:
    """What standing in this stance adds to the best blow, in hit points a round.

    Measured, because the header says nothing and `row_effects` reads only what
    lands on the target. The stance is taken on the scratch board and every row
    swung again from inside it, so a bonus that applies only to some attacks
    counts on those and no others.

    Offence only: a stance that guards or carries reads 0.0 here.

    With `blow`, what it adds to that one row, and it need not be a stance. `sort` is
    how the baseline opponent stands, as in `row_damage`.
    """

    store = memo(world, STANCES)
    key = (eid, ref, blow, sort)
    got = store.get(key)
    if got is not None:
        return got
    rows = [r for r in ([blow] if blow else swings(world, eid))
            if row_damage(world, eid, r) > 0]
    made = _bench(world, eid) if rows else None
    if made is None or not _runnable(ref):
        store[key] = 0.0
        return 0.0
    w, me, foe = made
    # Wiped first: what the last try laid would be put back below, for good. #2137.
    _afresh(w, me, foe)
    # Without the stance it is in now, which taking this one would end.
    held = w.get(me, Mods)
    kept = held.items if held is not None else []
    inside = [e.by or e.label for e in world.effects.stances_of(eid)]
    if held is not None and inside:
        held.items = [m for m in kept if m.label.split(":")[0] not in inside]

    def best(taken: bool) -> float:
        most = 0.0
        def lay() -> None:
            _pose_the_sort(w, me, foe, sort)
            if taken:
                _expect(w, me, ref, foe)

        for r in rows:
            _afresh(w, me, foe)
            try:
                lay()
                most = max(most, _expect(w, me, r, foe, lay))
            except Exception:
                continue
        return most

    gain = best(True) - best(False)
    _afresh(w, me, foe)
    if held is not None:
        held.items = kept
    store[key] = max(0.0, gain)
    return store[key]


def lifts(world: Any, eid: int, ref: str) -> tuple[float, bool]:
    """What `ref`, once used, adds to each later blow of its user, and whether it goes on
    doing so: oil on the blade for the fight, or a poison the next hit uses up. #1102.

    Nothing for one that is over by the next turn. `boost_gain` sees to those.
    """
    store, key = memo(world, STANCES), (eid, ref, "lifts")
    if key in store:
        return store[key]
    blow = _plain_blow(world, eid)
    gain = stance_gain(world, eid, ref, blow) if blow else 0.0
    stays = False
    if gain > 0 and (made := _bench(world, eid)) is not None:
        w, me, foe = made
        _afresh(w, me, foe)
        stood = set(w.effects.live)
        try:
            _expect(w, me, ref, foe)
            laid = {i for i, e in w.effects.live.items()
                    if i not in stood and e.when is When.ENCOUNTER}
            gain = gain if laid else 0.0
            _expect(w, me, blow, foe)
            stays = bool(laid) and laid <= set(w.effects.live)
        except Exception:
            gain = 0.0
        _afresh(w, me, foe)
    store[key] = gain, stays
    return store[key]


def _needs_a_hold(world: Any, eid: int, ref: str) -> bool:
    """Is this an attack that only works while its user holds somebody?"""
    from combat_engine.engine.dsl import get

    p = get(ref)
    return p is not None and p.attack is not None and (
        p.target.relation is Relation.GRABBED_BY
        or ("grab" in (p.requires_text or "") and p.requires is not None
            and p.requires(world, eid)))


def hold_worth(world: Any, eid: int, victim: int) -> float:
    """What holding `victim` is still worth to `eid`, in hit points. #2592."""
    rows = swings(world, eid)
    need = [r for r in rows if _needs_a_hold(world, eid, r)]
    more = 0.0
    if need:
        other = max((risked(world, victim, expected_vs(world, eid, r, victim))
                     for r in rows if r not in need), default=0.0)
        more = max(0.0, max(risked(world, victim, expected_vs(world, eid, r, victim))
                            for r in need) - other)
    held = Laid(when=When.EONT, conditions=(Condition.GRABBED,))
    kept = potential(world, victim) * denial(world, victim, (held,))
    return more * min(rounds_left(world, eid), rounds_left(world, victim)) + kept


def _guards_of(world: Any, eid: int) -> tuple[dict[Any, int], dict[Any, int]]:
    """Its defences, and what it takes off each kind of damage."""
    from combat_engine.engine.components import Defences
    from combat_engine.engine.query import defence
    from combat_engine.engine.resolve import _resists

    held = world.get(eid, Defences) or Defences()
    return ({d: defence(world, eid, d) for d in DEFENCES},
            {t: _resists(world, eid, t, held, {}) for t in DamageType})


def guard(world: Any, eid: int, ref: str) -> tuple[dict[Any, int], dict[Any, int], bool]:
    """What using `ref` adds to its user's defences and takes off damage, and whether that
    lasts the fight. Tried on the measuring board, so what doesn't add up doesn't. #2560.

    Nothing for one that takes a healing surge: that is a heal, and unhurt a waste."""
    store = memo(world, STANCES)
    key = (eid, ref, "guard")
    if key in store:
        return store[key]
    made = _bench(world, eid) if _runnable(ref) else None
    up: dict[Any, int] = {}
    off: dict[Any, int] = {}
    stays = False
    if made is not None:
        w, me, foe = made
        _afresh(w, me, foe)
        with _as_new(world, w, me, ref):
            stood, (defences, resists) = set(w.effects.live), _guards_of(w, me)
            told = len(w.bus.log)
            try:
                _expect(w, me, ref, foe)
                now, less = _guards_of(w, me)
                up = {d: n - defences[d] for d, n in now.items() if n > defences[d]}
                off = {t: n - resists[t] for t, n in less.items() if n > resists[t]}
                holds = [e for i, e in w.effects.live.items() if i not in stood and any(
                    who == me and m.what.startswith(("resist", *(d.value for d in up)))
                    for who, m in e.mods)]
                stays = bool(holds) and all(
                    e.when in (When.ENCOUNTER, When.STANCE) for e in holds)
                if any(isinstance(ev, SurgeSpent) for ev in w.bus.log[told:]):
                    up, off = {}, {}
            except Exception:
                up, off = {}, {}
            _afresh(w, me, foe)
    store[key] = up, off, stays
    return store[key]


def regains(world: Any, eid: int, ref: str) -> tuple[int, int]:
    """The hit points `ref` gives back as a turn starts: to one who is hurt but not
    bloodied, and to one who is bloodied. Tried on its user, whoever it is for. #2617."""
    from combat_engine.engine.dsl import use

    store = memo(world, STANCES)
    key = (eid, ref, "regains")
    if key in store:
        return store[key]
    made = _bench(world, eid) if _runnable(ref) else None
    got = 0, 0
    if made is not None:
        w, me, foe = made
        health = w.need(me, Health)
        half = max(1, health.max_hp // 2)

        def tick(hp: int) -> int:
            health.hp = hp
            w.bus.emit(TurnStart(actor=me, round=1))
            return health.hp - hp

        try:
            # One card asks for somebody bloodied, and another for somebody who isn't.
            for hp in (half, health.max_hp):
                _afresh(w, me, foe)
                # What it has already comes back without this row too.
                was = tick(half + 1), tick(half)
                health.hp = hp
                use(w, me, ref, targets=[me], spend=False)
                got = max(0, tick(half + 1) - was[0]), max(0, tick(half) - was[1])
                if any(got):
                    break
        except Exception:
            got = 0, 0
        _afresh(w, me, foe)
    store[key] = got
    return got


@contextlib.contextmanager
def _as_new(world: Any, w: Any, me: int, ref: str) -> Iterator[None]:
    """On the practice board `w`, `ref` unspent and nothing of it on its user: what lies
    there already is weighed as if it were to be used now. #2749.

    A plain resistance doesn't say where it came from. So while `ref` lies there all of them
    are gone, and one that is the user's own is counted for `ref` as well.
    """
    from combat_engine.engine.components import Defences

    known, held, body = w.get(me, Powers), w.get(me, Mods), w.get(me, Defences)
    if known is not None:
        known.used.pop(ref, None)
    kept = held.items if held is not None else []
    own = dict(body.resist) if body is not None else {}
    if held is not None:
        held.items = [m for m in kept if m.label.split(":")[0] != ref]
    if body is not None and any(e.by == ref for e in world.effects.of(me)):
        body.resist.clear()
    try:
        yield
    finally:
        if held is not None:
            held.items = kept
        if body is not None:
            body.resist.clear()
            body.resist.update(own)


def bleeds(world: Any, eid: int, ref: str) -> int:
    """The hit points `ref` costs its own user at the start of each turn. #2749."""
    from combat_engine.engine.dsl import use

    store = memo(world, STANCES)
    key = (eid, ref, "bleeds")
    if key in store:
        return store[key]
    made = _bench(world, eid) if _runnable(ref) else None
    lost = 0
    if made is not None:
        w, me, foe = made
        health = w.need(me, Health)

        def tick() -> int:
            health.hp = health.max_hp
            w.bus.emit(TurnStart(actor=me, round=1))
            return health.max_hp - health.hp

        try:
            _afresh(w, me, foe)
            # What bleeds it already does so without this row too.
            with _as_new(world, w, me, ref):
                was = tick()
                use(w, me, ref, targets=[me], spend=False)
                lost = max(0, tick() - was)
                _afresh(w, me, foe)
        except Exception:
            lost = 0
        _afresh(w, me, foe)
    store[key] = lost
    return lost


def struck_back(world: Any, eid: int, ref: str) -> tuple[float, bool]:
    """What an enemy beside the user of `ref` takes for one plain blow at it, and whether
    that lasts the fight. #2564."""
    from combat_engine.engine import Rng
    from combat_engine.engine.dsl import use

    store = memo(world, STANCES)
    key = (eid, ref, "back")
    if key in store:
        return store[key]
    made = _bench(world, eid) if _runnable(ref) else None
    took, stays = 0, False
    if made is not None:
        w, me, foe = made
        rng, health = w.rng, w.need(foe, Health)
        try:
            # Afresh for each, since many pay once a round.
            for seed in range(BLOWS):
                _afresh(w, me, foe)
                w.rng, stood = Rng(seed), set(w.effects.live)
                with _as_new(world, w, me, ref):
                    use(w, me, ref, spend=False)
                    stays = any(e.when in (When.ENCOUNTER, When.STANCE)
                                for i, e in w.effects.live.items() if i not in stood)
                    left = health.hp
                    use(w, foe, "dummy:mba", targets=[me], spend=False)
                    took += left - health.hp
                    _afresh(w, me, foe)
        except Exception:
            took = 0
        w.rng = rng
        _afresh(w, me, foe)
    store[key] = max(0, took) / BLOWS, stays
    return store[key]


def _blows_at(world: Any, eid: int) -> list[tuple[int, Any, float, float, int]]:
    """For every enemy that can get at `eid`: who, its best attack, what that does on
    average, how often it hits, and how many it could go for instead."""
    from combat_engine.engine.dsl import get
    from combat_engine.engine.grid import distance

    side, at = world.get(eid, Side), world.get(eid, Position)
    if side is None or at is None:
        return []
    ours = [world.need(e, Position).square for e in creatures(world)
            if alive(world, e) and (s := world.get(e, Side)) is not None
            and s.team is side.team and world.get(e, Position) is not None]
    out = []
    for foe in creatures(world):
        them, stand, known = world.get(foe, Side), world.get(foe, Position), world.get(foe, Powers)
        if (them is None or them.team is side.team or stand is None or known is None
                or not alive(world, foe)):
            continue
        best = None
        for blow in swings(world, foe):
            p = get(blow)
            if (p is None or p.attack is None or p.reach is None or not known.available(blow)
                    or distance(stand.square, at.square)
                    > (span := max(1, p.reach.size) + _speed_under(world, foe, None))):
                continue
            does, odds = expected_vs(world, foe, blow, eid), chance(world, foe, eid, p)
            if not odds or does <= (best[2] if best else 0.0):
                continue
            others = 1 if p.target.everyone else sum(
                distance(stand.square, square) <= span for square in ours)
            best = foe, p, does, odds, max(1, others)
        if best is not None:
            out.append(best)
    return out


def kept_off(world: Any, eid: int, ref: str) -> float:
    """What guarding its user is worth: the hit points of its own output that `ref` saves,
    and what whoever attacks it loses by that. #2560, #2564."""
    rounds = rounds_left(world, eid) if guard(world, eid, ref)[2] else 1.0
    saved = risked(world, eid, kept_off_a_round(world, eid, ref) * rounds)
    back, stays = struck_back(world, eid, ref)
    if not back:
        return saved
    rounds = rounds_left(world, eid) if stays else 1.0
    return saved + sum(risked(world, foe, back * rounds / others)
                       for foe, p, _, _, others in _blows_at(world, eid)
                       if p.reach.kind == "melee")


def kept_off_a_round(world: Any, eid: int, ref: str) -> float:
    """The damage `ref` keeps off its user in one round: how much less often each enemy's
    best attack hits, and how much less it does. An enemy with others in reach may well
    go for them."""
    up, off, _ = guard(world, eid, ref)
    return less_taken(world, eid, up, off)


def less_taken(world: Any, eid: int, up: dict[Any, int], off: dict[Any, int]) -> float:
    """The damage that so much more defence, and so much off each kind, saves in a round."""
    if not (up or off):
        return 0.0
    saved = 0.0
    for _, p, does, odds, others in _blows_at(world, eid):
        now = max(0.05, odds - up.get(p.attack.vs, 0) / 20)
        spares = min((off.get(t, 0) for t in row_types(p.ref)), default=0)
        saved += (does - now * max(0.0, does / odds - spares)) / others
    return saved


def shut_out(world: Any, eid: int, ref: str) -> bool:
    """Is this row closed to the creature by the shape it is in, or is not in? #2293."""
    from combat_engine.engine.dsl import get, keywords_of

    known, p = world.get(eid, Powers), get(ref)
    if known is None or p is None or p.action is ActionType.NONE:
        return False
    mine = keywords_of(world, eid, p)
    if known.required_keywords - mine and ref not in known.sustainable:
        return True
    return (Keyword.BEAST_FORM in mine and p.requires is not None
            and not p.requires(world, eid))


def open_after(world: Any, eid: int, ref: str) -> frozenset[str]:
    """The rows open to the creature once it has changed shape with `ref`. #2293.

    Changing back is read off the cards: all but what asks for the shape. Taking one is
    tried on the scratch board, since a row may ask for another shape than this.
    """
    from combat_engine.engine.dsl import get, keywords_of

    known = world.get(eid, Powers)
    if known is None:
        return frozenset()
    rows = [r for r in swings(world, eid) if get(r) is not None]
    if known.required_keywords:
        return frozenset(r for r in rows if get(r).requires is None
                         or Keyword.BEAST_FORM not in keywords_of(world, eid, get(r)))
    store = memo(world, STANCES)
    key = (eid, "opens", ref)
    got = store.get(key)
    if got is None:
        got, made = frozenset(), _bench(world, eid)
        if made is not None:
            w, me, foe = made
            _afresh(w, me, foe)
            _expect(w, me, ref, foe)
            got = frozenset(r for r in rows if not shut_out(w, me, r))
            _afresh(w, me, foe)
        store[key] = got
    return got


#: What `row_damage`'s 0.0 actually means, as six distinct answers. #326.
#:
#: **The number collapses six meanings into one float and no caller can tell
#: them apart.** `unarmed` already draws exactly this distinction one level
#: up -- its own note says *"both come back as 0.0 and only one of them is a
#: bug"* -- and `#326` measured the cost of not drawing it for a row.
#:
#: **Re-measured 2026-11-05, because the numbers that were here came from
#: the pass this file replaced.** They said *"72 corpus rows ... 49 probe
#: 0.0, of which 7 are correctly zero and 42 are unknown"*, which was the
#: state before these six words existed. Counting the family by **AST**
#: rather than by substring -- the fault `#1093` records, worth 17 rows
#: here -- and asking `row_verdict` for each:
#:
#:     85  in the family: no `attack=` header, the body rolls one
#:     55  probe 0.0
#:          30 scored      24 deals no damage
#:          19 armed later 12 needs a trigger
#:
#: So **24 is the figure `#314` wants** -- the rows that really deal
#: nothing and that `is_power` overpays -- not 55, and not the 42
#: "unknown" this comment used to report. The three other groups want
#: different treatment rather than one constant.
#:
#: Six words rather than a bool, because the six want different work:
#:
#: * `SCORED` -- priced, and the figure is usable;
#: * `NO_DAMAGE` -- the body ran, acted, and deals no damage. Correct at
#:   zero, and the scorer should stop paying `is_power` for it;
#: * `NEEDS_TRIGGER` -- the row declares `on=`, so it only runs when its
#:   printed trigger fires. Standing still is the wrong question to ask it;
#: * `ARMED_LATER` -- the body subscribed a closure and the event never
#:   arrived. This said `#326` measured it as the **majority** cause, 26 of
#:   49. It is **19 of 55, 35%**, and `NO_DAMAGE` is larger at 24 -- which
#:   agrees with `#326`'s own later comment (*"the body RAN and acted, but
#:   emitted no damage event ... the dominant cause is not that the body
#:   fails to run"*) and disagrees with its earlier one. Two comments there
#:   contradict each other and the later is right. Documented nowhere
#:   else, which is still true. `p916`'s own docstring names the
#:   mechanism: *"the attack is rolled by hand rather than with
#:   `c.strike()` because it happens outside the cast"*;
#: * `UNEVALUABLE` -- the probe raised. `#326` first reported this firing
#:   zero times and then retracted that: it is rare and reachable;
#: * `UNWRITTEN` -- no declared body to run at all.
SCORED = "scored"
NO_DAMAGE = "deals no damage"
NEEDS_TRIGGER = "needs a trigger"
ARMED_LATER = "armed for later"
UNEVALUABLE = "could not evaluate"
UNWRITTEN = "unwritten"

#: The order the verdicts are tested in, which is the order of how much each
#: one tells you. A row can be more than one of these at once -- a
#: trigger-driven row that also arms a closure is both -- and the first
#: answer is the most useful one to act on.
VERDICTS = (SCORED, NEEDS_TRIGGER, ARMED_LATER, NO_DAMAGE, UNEVALUABLE,
            UNWRITTEN)


def row_verdict(world: Any, eid: int, ref: str) -> str:
    """Why `row_damage` answered what it answered. One of `VERDICTS`. #326.

    **Additive, and it must stay that way.** `row_damage` returns the same
    float it always did and nothing in the scorer reads this yet, so no
    board moves -- which is what keeps `replay` and `winrate` still while
    the distinction becomes available. `#326` is the stated prerequisite
    for `#314`'s removal of `is_power`, and the thing `#314` needs is to
    know *which* zeros are real.

    Three signals, each already observable without a new engine verb,
    which is what `#326`'s last comment specified:

    * the figure `row_damage` computed;
    * whether the row's header declares a trigger -- `Power.on`, read off
      the decorator rather than by watching the body read `c.trigger`,
      because the header is data and needs no run;
    * whether running the body **subscribed** anything to the bus and
      rolled no attack, which is the deferred-closure case. Counted off
      `bus._subs`, since `c.watch`, `c.conjure` and `c.summon_inline` all
      end there.

    The run here is a second one, deliberately separate from
    `row_damage`'s: that one is memoised and shared, and reaching inside it
    to count subscriptions would make a hot path pay for a diagnostic
    nothing in play reads.
    """
    from combat_engine.engine.dsl import get
    from combat_engine.engine.expect import Ledger, _Rolled

    store = memo(world, VERDICT)
    key = (eid, ref)
    got = store.get(key)
    if got is not None:
        return got

    def settle() -> str:
        if not _runnable(ref):
            return UNWRITTEN
        if row_damage(world, eid, ref) > 0:
            return SCORED
        row = get(ref)
        # **The header, not the body.** A row with `on=` runs only when its
        # printed trigger fires, so a standing probe is asking it the wrong
        # question -- and that is readable off the decorator without
        # running anything, which is what "the header is data" is for.
        if getattr(row, "on", None) is not None:
            return NEEDS_TRIGGER
        made = _bench(world, eid)
        if made is None:
            return UNEVALUABLE
        w, me, foe = made
        _afresh(w, me, foe)
        before = len(w.bus._subs)
        try:
            c = Ledger(world=w, me=me, ref=ref, target=foe, targets=[foe])
            c._setup([])
            try:
                row.body(c)
            except _Rolled:
                # **The body reached an attack roll**, which is the one thing
                # that rules out "armed for later": with an empty prefix the
                # first `c.attack` raises immediately. `row_damage` already
                # explored every path and got 0, so this row rolls and
                # records no damage line -- `#326`'s second bucket, 7 rows.
                return NO_DAMAGE
            except Exception:
                # Anything else is the raise `row_damage`'s bare `except`
                # swallows into 0.0. `#326` reported that firing zero times
                # and then retracted it on a wider population: rare and
                # reachable.
                return UNEVALUABLE
            # It ran to the end and rolled nothing. If it left a
            # subscription behind, the attack is in a closure waiting for an
            # event `expect.once` never delivers -- the majority cause.
            armed = len(w.bus._subs) > before
        finally:
            # **Put the bus back.** The board is shared and memoised, so a
            # subscription left behind would fire during the next row's
            # probe and credit its damage to the wrong ref -- which is the
            # shape of `#690`'s provocation bug arriving through a
            # diagnostic.
            del w.bus._subs[before:]
        return ARMED_LATER if armed else NO_DAMAGE

    out = settle()
    store[key] = out
    return out


#: Conditions a creature clears itself, whatever the printed duration says.
#:
#: Prone is modelled here as lasting to the end of the encounter, which is right --
#: you lie there until you stand -- and **wrong for scoring**, because standing is
#: a move action the creature takes on its very next turn. Read literally it would
#: price a knockdown at three rounds of denial. One round is what it actually buys.
SELF_CLEARING = {Condition.PRONE}


def _shortened(when: When, conds: Sequence[Condition]) -> When:
    """Cut a duration the target can end on its own turn down to one turn."""
    if ROUNDS_OF.get(when, 0.0) > 1.0 and any(c in SELF_CLEARING for c in conds):
        return When.EOTNT
    return when


@dataclass(frozen=True)
class Laid:
    """One effect a row puts on its target, as the scorer needs to read it."""

    when: When
    conditions: tuple[Condition, ...] = ()
    #: Modifiers the effect laid **on the target**, not on the caster.
    mods: tuple[Any, ...] = ()
    #: True when the effect makes the target grant combat advantage, from any of
    #: its conditions. Pulled out because it is the commonest enablement there is.
    grants_ca: bool = False
    #: Defence penalties the effect imposes, by `Defense`. The other half of
    #: enablement: this is the printed "-2 to AC" that scored nothing at all.
    defences: tuple[tuple[Any, int], ...] = ()
    #: What it does to the save against itself, and what a bonus to saves may ask of it.
    save: int = 0
    keywords: frozenset = frozenset()


#: Per (board, caster, row), what that row lays. Cached because it costs a Ledger
#: run, and a row does the same thing every time it is used.

#: How far the row shoves its target, from the same run. Filled by `row_effects`
#: rather than by a second Ledger pass, since the run that reads the conditions
#: has already moved the creature.


def row_effects(world: Any, eid: int, ref: str, arm: Arm = None,
                sort: frozenset[str] = frozenset()) -> tuple[Laid, ...]:
    """What this row would put on its target: conditions, durations, modifiers.

    **No `Power` header declares any of this.** The header carries `attack`,
    `damage`, `reach`, `target`, `keywords` and `requires`, and nothing about
    conditions -- so `immobilized` is not readable off the card at any price. The
    row has to be run and the result observed, which is what the scratch board
    exists for: `Ledger` lets conditions land for real, so after one run the
    answer is sitting in `world.effects.of(target)`.

    Two things it cannot see, and both are in the figure rather than beside it:

    * **`Mod.when` is a closure** and its own docstring calls it
      "un-introspectable", so a modifier that applies only in some circumstance
      reads here as though it always does. Over-counts.
    * A condition applied on a **miss**, or down a branch the dictated hit did not
      take, is never observed. Under-counts.

    `Rules` is read for `grants_ca` and `defences` so that the enablement half --
    a creature made easier for the whole party to hit -- is available without the
    caller knowing which conditions imply it.
    """
    from combat_engine.engine.conditions import RULES
    from combat_engine.engine.events import ForcedMove

    # **Two stores, because this one function fills both.** `row_push` reads
    # `PUSH` and never computes it -- it calls back into here -- so the two
    # have to be written in the same pass and cannot share a binding. #1095.
    store = memo(world, EFFECTS)
    shoves = memo(world, PUSH)
    key = _key(eid, ref, arm, sort)
    got = store.get(key)
    if got is not None:
        return got
    if not _runnable(ref):
        store[key] = ()
        return ()
    made = _bench(world, eid)
    if made is None:
        store[key] = ()
        return ()
    w, me, foe = made
    _afresh(w, me, foe)
    _pose_the_sort(w, me, foe, sort)
    try:
        with _taking(w, me, arm):
            # What only a critical hit does is one time in twenty, not what the row does.
            _expect(w, me, ref, foe, branch=arm[1] if arm else 0, crits=False)
    except Exception:
        store[key] = ()
        return ()
    # Where the row left it. `scrub` stood it on `HOME[1]`, so anything else is
    # forced movement -- which is worth knowing because shoving a creature that
    # cannot walk back is the cheapest way to take its round away. Camille's
    # suggestion, and `row_push` is the read.
    landed = w.get(foe, Position)
    shoves[key] = (max(abs(landed.square[0] - HOME[1][0]),
                       abs(landed.square[1] - HOME[1][1]))
                   if landed is not None else 0)
    # A slide goes anywhere, and a push only away. #2158.
    if shoves[key]:
        shoves[(*key, "how")] = next(
            (ev.how for ev in reversed(w.bus.log)
             if isinstance(ev, ForcedMove) and ev.target == foe), None)
    out: dict[tuple, Laid] = {}
    for eff in w.effects.of(foe):
        if eff.label.startswith(POSED):
            continue
        conds = tuple(eff.conditions)
        mods = tuple(m for who, m in eff.mods if who == foe)
        ca = False
        defs: dict[Any, int] = {}
        for cond in conds:
            r = RULES.get(cond)
            if r is None:
                continue
            ca = ca or r.grants_ca
            for d, v in r.defences.items():
                defs[d] = defs.get(d, 0) + v
        for m in mods:
            what = getattr(m, "what", "")
            # A modifier says "ac", and never `Defense.AC`: none of these was found. #2634.
            if what in DEFENCES:
                defs[what] = defs.get(what, 0) + m.value
        laid = Laid(when=_shortened(eff.when, conds), conditions=conds, mods=mods,
                    grants_ca=ca, defences=tuple(sorted(defs.items())),
                    save=eff.save_mod, keywords=keywords_of(eff))
        # **Deduplicated, because `expected` runs the body once per outcome path**
        # and each run lays the effect again. A row that rolls twice left four
        # identical immobilisations standing, and counting them would have priced
        # one condition as four.
        out.setdefault(
            (laid.when, laid.conditions, laid.defences, laid.grants_ca), laid)
    _afresh(w, me, foe)
    store[key] = tuple(out.values())
    return store[key]


def row_push(world: Any, eid: int, ref: str, arm: Arm = None,
             sort: frozenset[str] = frozenset()) -> int:
    """How many squares this row shoves its target. Zero for most rows."""
    store = memo(world, PUSH)
    key = _key(eid, ref, arm, sort)
    if key not in store:
        row_effects(world, eid, ref, arm, sort)
    return store.get(key, 0)


def row_shoves(world: Any, eid: int, ref: str, arm: Arm = None,
               sort: frozenset[str] = frozenset()) -> Any:
    """Is it a push, a pull or a slide? None for a row that shoves nobody. #2158."""
    if not row_push(world, eid, ref, arm, sort):
        return None
    return memo(world, PUSH).get((*_key(eid, ref, arm, sort), "how"))


@cache
def may_lend(ref: str) -> bool:
    """Could this row hand somebody else an attack? Read off its text, so that only those
    that could are tried with an ally on the board."""
    from combat_engine.engine.dsl import get

    p = get(ref)
    if p is None or p.body is None or p.action is ActionType.NONE:
        return False
    try:
        text = inspect.getsource(p.body)
    except (OSError, TypeError):
        return False
    return any(word in text for word in (
        ".basic(", ".grant_attack(", ".grant_basic(", ".use_on_a_foe("))


@cache
def may_lift(ref: str) -> bool:
    """Could this row, with no attack of its own, make a friend's blows better? Read off its
    text, so that only those that could are tried with a friend on the board."""
    from combat_engine.engine.dsl import get

    p = get(ref)
    if (p is None or p.body is None or p.attack is not None or p.triggers
            or p.action is ActionType.NONE):
        return False
    try:
        text = inspect.getsource(p.body)
    except (OSError, TypeError):
        return False
    return any(word in text for word in (
        ".bonus(", ".grants_in(", "GRANTS_CA_TO", "Mod(", ".invisible(", "HIDDEN_FROM"))


def lifted(world: Any, eid: int, ref: str, mate: int, named: bool,
           branch: int = 0) -> tuple[float, float, float]:
    """What this row does for `mate`'s own blows: points on the roll, points of damage, and
    for how many rounds. #2278.

    Tried like `lent`, with a copy of that very friend beside the baseline. What it does to
    the baseline itself, like making it easy to hit, is `enabled`'s and isn't counted here.
    """
    from combat_engine.engine.cast import Cast
    from combat_engine.engine.dsl import get
    from combat_engine.engine.movement import place
    from combat_engine.engine.rng import average, dice_or_flat

    none = (0.0, 0.0, 0.0)
    if not may_lift(ref):
        return none
    store, key = memo(world, LIFTED), (eid, ref, branch, mate, named)
    if key in store:
        return store[key]
    store[key] = none
    blow, made = get(_plain_blow(world, mate)), _bench(world, eid)
    if blow is None or made is None:
        return none
    w, me, foe = made
    row = get(ref)
    _afresh(w, me, foe)
    had, w._next = w._next, _beside(me) - 1
    pal = w.spawn(*[copy.deepcopy(c) for c in world.components_of(mate)])
    w._next = had
    w.need(pal, Side).team = w.need(me, Side).team
    place(w, pal, (HOME[1][0], HOME[1][1] + 1))
    stood = set(w.effects.live)
    w.rng = _Always(10)
    try:
        before = blow.hit_chance(w, pal, foe)
        at = pal if named else foe
        (row.body_of(branch) or row.body)(
            Cast(world=w, me=me, ref=ref, target=at, targets=[at], branch=branch))
        new = [e for i, e in w.effects.live.items() if i not in stood]
        for eff in [e for e in new if e.owner == foe and (e.mods or e.conditions)]:
            w.effects.end(eff, "measured")
        after = blow.hit_chance(w, pal, foe)
        ctx = {"source": pal, "attacker": pal, "target": foe, "power": blow.ref}
        hurt, helps = 0.0, []
        for eff in new:
            its = [m for who, m in eff.mods if who == pal and m.what in ("attack", "damage")]
            if its or any(pal in ends for _, *ends in eff.relations):
                # One that the next attack uses up helps once, and so does being unseen.
                rounds = ENABLE_ROUNDS.get(eff.when, 1.0)
                spent = eff.subs or any(k is Relation.HIDDEN_FROM for k, *_ in eff.relations)
                helps.append(min(1.0, rounds) if spent else rounds)
            hurt += sum((sum(average(dice_or_flat(d)) for d in m.dice) or m.value)
                        for m in its if m.what == "damage" and m.applies(ctx))
        if helps and before and after:
            store[key] = (after - before) * 20, hurt, max(helps)
    except Exception:
        store[key] = none
    finally:
        _afresh(w, me, foe)
    return store[key]


@dataclass(frozen=True)
class Inside:
    """What a power does for those who stand inside its area. #2629."""

    #: How far it reaches from its user, for an aura. `None`: it stays where it was put.
    around: int | None
    rounds: float
    #: What a friend inside gets: defences, and what comes off each kind of damage.
    up: dict[Any, int]
    off: dict[Any, int]
    #: What lies on an enemy inside.
    foes: tuple[Laid, ...]


@cache
def may_stop(ref: str) -> bool:
    """Does this row end the move of whoever its owner hits with an opportunity attack? Read
    off its text, as no header says so. #2636.

    Only the ones that listen all fight. A reaction that ends a move is a blow of its own.
    """
    from combat_engine.engine.dsl import get

    p = get(ref)
    if p is None or p.body is None or p.action is not ActionType.NONE:
        return False
    try:
        text = inspect.getsource(p.body)
    except (OSError, TypeError):
        return False
    return ".stops_moving(" in text and ".opportunity" in text


def stops_walkers(world: Any, eid: int) -> bool:
    """Does a hit of its opportunity attack hold a walker where it is? #2636."""
    known = world.get(eid, Powers)
    return known is not None and any(may_stop(ref) for ref in known.known)


@cache
def may_fill(ref: str) -> bool:
    """Could this row, with no attack of its own, do something for whoever stands inside an
    area? Read off its text, so that only those are tried."""
    from combat_engine.engine.dsl import get

    p = get(ref)
    if p is None or p.body is None or p.attack is not None or p.triggers:
        return False
    try:
        text = inspect.getsource(p.body)
    except (OSError, TypeError):
        return False
    return ".grants_in(" in text or ".resist_in(" in text


def inside(world: Any, eid: int, ref: str, branch: int = 0) -> Inside | None:
    """What this row does inside its area. Tried with a friend and an enemy both in it, and
    `None` for a row that makes no such area. #2629."""
    from combat_engine.engine.cast import Cast
    from combat_engine.engine.dsl import get
    from combat_engine.engine.movement import place
    from combat_engine.engine.zones import Zone

    if not may_fill(ref):
        return None
    store, key = memo(world, LIFTED), (eid, ref, branch, "inside")
    if key in store:
        return store[key]
    store[key] = None
    made = _bench(world, eid)
    if made is None:
        return None
    w, me, foe = made
    row = get(ref)
    _afresh(w, me, foe)
    had, w._next = w._next, _beside(me) - 1
    pal = w.spawn(*[copy.deepcopy(c) for c in world.components_of(eid)])
    w._next = had
    place(w, pal, (HOME[1][0], HOME[1][1] + 1))
    stood, old = set(w.effects.live), {z for z, _ in w.each(Zone)}
    w.rng = _Always(10)
    try:
        defences, resists = _guards_of(w, pal)
        (row.body_of(branch) or row.body)(
            Cast(world=w, me=me, ref=ref, target=foe, targets=[foe], branch=branch))
        laid = [z for i, z in w.each(Zone) if i not in old and z.effect is not None
                and {me, pal, foe} & set(w.zones.occupants(i))]
        if laid:
            now, less = _guards_of(w, pal)
            hit = {"source": foe, "attacker": foe, "target": pal, "from_attack": True}
            struck = {"source": pal, "attacker": pal, "target": foe, "from_attack": True}
            # Harder to see is harder to hit, whatever is aimed at.
            veil = sum(m.value for e in w.effects.of(pal) for who, m in e.mods
                       if who == pal and m.what == "concealment" and m.applies(hit))
            on = []
            for eff in [e for i, e in w.effects.live.items() if i not in stood]:
                mods = tuple(m for who, m in eff.mods if who == foe and m.applies(
                    struck if m.what in DEFENCES else hit))
                if mods:
                    on.append(Laid(when=When.EONT, mods=mods, defences=tuple(
                        (m.what, m.value) for m in mods if m.what in DEFENCES)))
            zone = laid[0]
            store[key] = Inside(
                around=zone.aura if zone.aura is not None and zone.owner == me else None,
                # Kept up for a small action it goes on; for the main one it isn't worth it.
                rounds=max(ROUNDS_OF[When.SUSTAIN if z.effect.sustain_cost in (
                    ActionType.MINOR, ActionType.FREE) else z.effect.when] for z in laid),
                up={d: n + veil - defences[d] for d, n in now.items()
                    if n + veil > defences[d]},
                off={t: n - resists[t] for t, n in less.items() if n > resists[t]},
                foes=tuple(on))
    except Exception:
        store[key] = None
    finally:
        _afresh(w, me, foe)
    return store[key]


class _Always:
    """Dice that show one face on every d20, and the middle of everything else."""

    def __init__(self, face: int) -> None:
        self.face = face

    def roll(self, expr: str | int) -> Any:
        from combat_engine.engine.rng import Roll, average, dice_or_flat

        if str(expr).startswith("1d20"):
            return Roll(expr="1d20", dice=[self.face], bonus=0)
        return Roll(expr=str(expr), dice=[round(average(dice_or_flat(expr)))], bonus=0)

    def d20(self) -> Any:
        return self.roll("1d20")

    def to_hit(self, need: Any) -> Any:
        return self.d20()

    def die(self, faces: int) -> int:
        return (faces + 1) // 2

    def choice(self, seq: Any) -> Any:
        return seq[0]


def _its_own_attack(ref: str) -> bool:
    from combat_engine.engine.dsl import get

    p = get(ref)
    return p is not None and p.attack is not None and not p.triggers


def lent(world: Any, eid: int, ref: str, mate: int, named: bool,
         branch: int = 0) -> tuple[tuple[str, int, int, bool, bool], ...]:
    """The attacks this row hands to `mate`: which row, what it adds to the roll and to
    the damage, and whether it comes when the row's own attack hits, and when it misses.

    Tried with a copy of that very ally beside the baseline, so a row that asks what the
    ally is gets its answer. `named` is that the row is aimed at the ally. #2020.
    """
    from combat_engine.engine.cast import Cast
    from combat_engine.engine.dsl import get
    from combat_engine.engine.events import PowerUsed
    from combat_engine.engine.movement import place

    if not may_lend(ref):
        return ()
    store, key = memo(world, LENT), (eid, ref, branch, mate, named)
    if key in store:
        return store[key]
    store[key] = ()
    made = _bench(world, eid)
    if made is None:
        return ()
    w, me, foe = made
    row = get(ref)
    body = row.body_of(branch) or row.body
    seen: dict[tuple[str, int, int], set[bool]] = {}
    for hits in (True, False):
        _afresh(w, me, foe)
        had, w._next = w._next, _beside(me) - 1
        pal = w.spawn(*[copy.deepcopy(c) for c in world.components_of(mate)])
        w._next = had
        w.need(pal, Side).team = w.need(me, Side).team
        place(w, pal, (HOME[1][0], HOME[1][1] + 1))

        def told(ev: Any, pal: int = pal, hits: bool = hits) -> None:
            # A row that names no victim makes it hit itself. That is worth nothing.
            # An at-will it is let use is its own, and says nobody granted it.
            if ev.actor == pal and pal not in ev.targets and (ev.granted_by == me or (
                    foe in ev.targets and _its_own_attack(ev.power))):
                more = [m for e in w.effects.of(pal) if e.by == ref
                        for who, m in e.mods if who == pal]
                seen.setdefault((ev.power, *(
                    sum(m.value for m in more if m.what == what and isinstance(m.value, int))
                    for what in ("attack", "damage"))), set()).add(hits)

        ear = w.bus.on(PowerUsed, told)
        at = pal if named else foe
        w.rng = _Always(19 if hits else 1)
        try:
            body(Cast(world=w, me=me, ref=ref, target=at, targets=[at], branch=branch))
        except Exception:
            seen.clear()
        finally:
            w.bus.off(ear)
            _afresh(w, me, foe)
    store[key] = tuple((*what, True in when, False in when)
                       for what, when in sorted(seen.items()))
    return store[key]


def _chance(world: Any, eid: int, target: int, p: Any, arm: Arm,
            how: str = "") -> float | None:
    if p is None:
        return None
    weapon, branch = arm or ("", 0)
    if p.attack is None and (with_ := swings_with(p.ref)):
        from combat_engine.engine.dsl import get

        each = [c for r in with_ if (row := get(r)) is not None
                and (c := row.hit_chance(world, eid, target, 0, weapon=weapon,
                                         how=how)) is not None]
        return sum(each) / len(each) if each else None
    return p.hit_chance(world, eid, target, branch, weapon=weapon, how=how)


def chance(world: Any, eid: int, target: int, p: Any, arm: Arm = None,
           how: str = "") -> float | None:
    """`_chance` in the fight itself, asked once until something changes. #2173."""
    if p is None:
        return None
    store = memo(world, CHANCE)
    key = (getattr(world, "round", 0), eid, target, _with(p.ref, arm), how)
    if key not in store:
        store[key] = _chance(world, eid, target, p, arm, how)
    return store[key]


def _baseline_hit(world: Any, eid: int, ref: str, arm: Arm = None,
                  sort: frozenset[str] = frozenset()) -> float | None:
    """What this row's chance to hit the baseline opponent is.

    The denominator in `expected_vs`. Taken from the same scratch board the damage
    figure came from, so the two are consistent with each other.
    """
    from combat_engine.engine.dsl import get

    store = memo(world, ROWS)
    key = _key(eid, ref, arm, sort, "to hit")
    if key in store:
        return store[key]
    made = _bench(world, eid)
    if made is None:
        return None
    w, me, foe = made
    # Whatever was tried last may have left something that helps or hinders.
    _afresh(w, me, foe)
    _pose_the_sort(w, me, foe, sort)
    p = get(ref)
    got = store[key] = _chance(w, me, foe, p, arm)
    return got


def row_types(ref: str) -> tuple[DamageType, ...]:
    """What damage types a row deals, for pricing a target's defences. #317.

    Two sources, because neither alone covers the corpus: `Damage.dtype` is set
    on all 1,351 rows that declare a damage header, and **1,947 rows carry the
    type as a keyword** -- a fire power is a fire power whether its header says so
    or its body passes `dtype=FIRE` to `c.damage`. The union is the honest answer
    and the keyword half is the bigger one.

    `(UNTYPED,)` when neither says anything, which is most weapon damage and is
    what `Defences` stores an untyped entry for.
    """
    from combat_engine.engine.dsl import get

    p = get(ref)
    if p is None:
        return (DamageType.UNTYPED,)
    found: set[DamageType] = set()
    if p.damage is not None:
        # **The whole type, not the primary.** This prices a row by unioning
        # what it can be resisted as, and a blow that is cold *and* necrotic
        # is both -- taking `dtype` alone priced 88 rows as half of what they
        # are, and the second type reached the estimate only if some keyword
        # happened to carry it.
        for kind in (p.damage.dtypes or (p.damage.dtype,)):
            if kind is not DamageType.UNTYPED:
                found.add(kind)
    named = {d.value: d for d in DamageType}
    # **The header, for `durations.keywords_of`'s reason**: this takes a
    # ref and no creature, so a granted keyword is invisible to the
    # scorer. It is a threat *estimate* rather than a rule, so the cost is
    # a slightly wrong score and never a wrong outcome. #483.
    for kw in p.keywords or ():
        hit = named.get(getattr(kw, "value", ""))
        if hit is not None and hit is not DamageType.UNTYPED:
            found.add(hit)
    return tuple(sorted(found, key=lambda d: d.value)) or (DamageType.UNTYPED,)


def after_defences(world: Any, target: int, types: tuple[DamageType, ...],
                   dmg: float, by: int | None = None, ref: str = "",
                   branch: int = 0) -> float:
    """`dmg` as the target would actually take it. #317.

    **The scorer consulted none of this.** `expected_vs` scaled by hit chance and
    stopped, so a 20-damage fire row was priced at 20 against a creature that
    resists 10 fire, at 20 against one that is *immune* to fire, and at 20 against
    one with vulnerable 5 where the truth is 25. 142 of 615 usable monsters carry a
    resistance, 120 an immunity and 45 a vulnerability.

    **A deliberate approximation of `resolve`'s arithmetic, not a copy of it.**
    That one splits a blow into parts, spends resistance once across them, reads
    `ignore resist` modifiers and can treat an immunity as a resistance. Copying it
    here would be a second implementation to keep in step, and `_in_area` already
    sets the precedent for a cheap geometric stand-in. What this does is the
    single-part case, which is the overwhelming majority:

    * immune to **all** of the row's types and the damage is gone -- the printed
      rule, and why `all` rather than `any`;
    * otherwise the resistance that applies is the **smallest** across the types,
      because a blow that is fire *and* radiant is only shrugged off by a creature
      that resists both;
    * vulnerability is the largest, and goes on before resistance comes off, which
      is `resolve`'s order;
    * a creature that takes half has it halved before all of that, unless `by`, whose
      blow it is, ignores it. #2211.

    What it will get wrong: a multi-part blow with a typed rider, and an attacker
    carrying `ignore resist`. Both make this read low rather than high, which is
    the safer direction for a term that decides what to attack.
    """
    if dmg <= 0:
        return 0.0
    halves, gone, off = _defences(world, target, types, by, ref, branch)
    return 0.0 if gone else max(0.0, (dmg / 2 if halves else dmg) - off)


def _defences(world: Any, target: int, types: tuple[DamageType, ...], by: int | None = None,
              ref: str = "", branch: int = 0) -> tuple[bool, bool, int]:
    """Whether a blow is halved, whether it does nothing at all, and what comes off it.
    Below 0 for a target that takes more."""
    # **`Defences`, not `Defenses`.** Two components one letter apart:
    # `Defenses` holds AC, Fort, Ref and Will; `Defences` holds resist,
    # vulnerable and immune. Imported locally so the two spellings never sit
    # side by side in this file's import block, where picking the wrong one is
    # an `AttributeError` at best and a silently empty answer at worst.
    from combat_engine.engine.components import Defences
    from combat_engine.engine.query import takes_half
    from combat_engine.engine.resolve import _mods

    ctx: dict[str, Any] = {"source": by, "target": target}
    if ref:
        # Some take half from one kind of attack only. #2579.
        ctx |= {"power": ref, "branch": branch, "from_attack": True}
    halves = takes_half(world, target, frozenset(types), ctx) and not (
        by is not None and _mods(world, by, "ignore insubstantial", ctx))
    d = world.get(target, Defences)
    if d is None:
        return halves, False, 0
    if types and all(t in d.immune for t in types):
        return halves, True, 0
    resist = min((d.resist.get(t, 0) for t in types), default=0)
    vuln = max((d.vulnerable.get(t, 0) for t in types), default=0)
    return halves, False, resist - vuln


def effective_hp(world: Any, eid: int) -> int:
    """Hit points in front of the creature: current plus temporary. #316.

    **Not surges or a second wind**, which is Camille's call and the right one:
    those are day-long resources and this prices a single action. Folding them in
    would make a bloodied fighter standing beside a cleric a *worse* target than
    the same fighter alone, which inverts focus fire, and it would double-count
    against the attrition metrics that already track surges separately.

    **And not divided by the chance of being hit here, though that is part of the
    idea.** Camille's definition is `hit points / probability of being hit` -- a
    soldier is effectively tougher and should rarely be the first target -- and
    that factor is real but is applied **once, in `expected_vs`**, which scales a
    row's damage by its live hit chance against the target. Dividing here as well
    would square it:

        expected damage / effHP  ==  (dmg * p) / (hp / p)  ==  dmg * p^2 / hp

    Both orderings are the same arithmetic with `p` applied once, and
    `expected_vs` is where the hit chance is already known. Said out loud because
    the formula reads like it belongs here and adding it would look like a fix.

    The other half of Camille's point -- that a defender is attacked because it
    *makes* itself attacked, by marking or by making its allies harder to hit --
    is not priced at all: `CONDITION_THREAT` is zeros and a mark is worth nothing.
    That is #263 and is not this function's to solve.
    """
    health = world.get(eid, Health)
    if health is None:
        return 0
    return max(0, health.hp) + max(0, getattr(health, "temp", 0))


def capacity(world: Any, of: Team) -> float:
    """A side's threat-weighted durability: `sum(threat * effective hp)`. #316.

    Camille's formulation, and the denominator that makes a differential
    well-formed. `pool` is the same shape with the threat left out -- total hit
    points -- and stays, because several terms are about hit points rather than
    about capability.

    Why this rather than `pool`: removing ten hit points from the artillery and
    from the brute are the same fraction of a pool and not the same thing done to a
    side. Weighting each creature's durability by what it contributes says so.
    """
    total = 0.0
    for eid in creatures(world):
        side = world.get(eid, Side)
        if side is None or side.team is not of or not alive(world, eid):
            continue
        total += threat(world, eid) * effective_hp(world, eid)
    return total


#: `expected_vs` per (board, round, attacker, row, target, attack shift). #314.
#:
#: **Added because converting the provocation cost made this hot.** `conceded` asks
#: it once per adjacent enemy for every candidate action, where the old flat -5.0
#: asked nothing and the previous `row_damage` form hit `_ROWS` on a key with no
#: target in it. Unmemoised, the scorecard went from 168 seconds to over 600.
#:
#: Keyed by round, which is the granularity `_BEST`, `_COVER`, `_ROUND` and `_DENIED`
#: already use. The cost is that a hit chance changing *within* a round -- a flank
#: taken, a condition landing -- is not seen until the next one. That is the same
#: trade those four already make, and the alternative is a live `p.hit_chance` per
#: candidate action per target.


@contextlib.contextmanager
def _blindfold(world: Any, eid: int) -> Iterator[None]:
    """The creature as if it were blind, for one question to the engine. #2649.

    What that costs is the engine's to say: not every attack pays, and it doesn't add to
    cover. Nothing is told of it, and it is off again before anybody acts.
    """
    conds = world.get(eid, Conditions)
    if conds is None:
        yield
        return
    conds.add(Condition.BLINDED)
    try:
        yield
    finally:
        conds.remove(Condition.BLINDED)


def expected_vs(world: Any, eid: int, ref: str, target: int,
                *, attack: int = 0, arm: Arm = None, how: str = "",
                blind: bool = False) -> float:
    """What one row would deal to a **real** target, in hit points.

    `row_damage` prices a row against the baseline, which is what makes two rows
    comparable and is not what the target in front of you is. Rescaling by the
    ratio of live to baseline hit chance gives the live figure without a second
    Ledger run. Each way the attack can go is rescaled by itself, since a better
    chance to land is a worse one of doing what the row does on a miss. #2170.

    `attack` shifts the attacker's roll, which is how a penalty is priced -- a
    point is a twentieth of the die. Clamped, because a hit chance does not go on
    falling past the automatic miss: a natural 1 always misses and a 20 always
    hits, so the reachable range is 1/20 to 19/20 and a linear shift outside it
    would invent damage or forgive it.

    `how` is "charge" or "opportunity" for a blow struck as one, whose chance to land
    is its own. #2219. `blind` asks what it would deal if it couldn't see. #2649.

    A row with no attack line at all is damage that does not need to land, so it
    is returned unscaled rather than being scaled by a hit chance of `None`.
    """
    store = memo(world, VS)
    key = (getattr(world, "round", 0), eid, _with(ref, arm), target, attack, how, blind)
    seen = store.get(key)
    if seen is not None:
        return seen
    got = _expected_vs(world, eid, ref, target, attack=attack, arm=arm, how=how, blind=blind)
    store[key] = got
    return got


def _expected_vs(world: Any, eid: int, ref: str, target: int,
                 *, attack: int = 0, arm: Arm = None, how: str = "",
                 blind: bool = False) -> float:
    """`expected_vs` without the memo. Split so the cache has one entry point."""
    from combat_engine.engine.dsl import get

    dmg = _against(world, eid, ref, target, arm)
    if dmg <= 0:
        return 0.0
    p = get(ref)
    if blind:
        with _blindfold(world, eid):
            live = _chance(world, eid, target, p, arm, how)     # not kept as what is true
    else:
        live = chance(world, eid, target, p, arm, how)
    base = _baseline_hit(world, eid, ref, arm, _sort_for(world, eid, ref, target))
    if live is None or base is None or base <= 0:
        return dmg
    if attack:
        live = min(0.95, max(0.05, live + attack / 20))
    return _over_the_ways(world, eid, ref, target, arm, dmg, live, base)


def _over_the_ways(world: Any, eid: int, ref: str, target: int, arm: Arm, dmg: float,
                   live: float, base: float, left: float = math.inf) -> float:
    """The row's average at `live` to hit, each way it can go cut at `left`.

    `dmg` is that average at `base`, on the measuring board but against this target's
    defences.
    """
    from combat_engine.engine.query import is_minion

    sort = _sort_for(world, eid, ref, target)
    store, key = memo(world, ROWS), _key(eid, ref, arm, sort)
    paths = store.get((*key, "paths"), ())
    if (left == math.inf and store.get((*key, "plain"), True)) or not 0 < base < 1:
        return min(dmg * live / base, left)
    each = memo(world, VS).get(
        ("each", getattr(world, "round", 0), eid, _with(ref, arm), target))
    if each is None or len(each) != len(paths):
        scale = dmg / row_damage(world, eid, ref, arm, sort)
        each = tuple(way.dealt * scale for way in paths)

    # A miss does nothing to a minion, whatever the row prints for one.
    def missed(way: Way) -> bool:
        return not way.hits and max(way.near, default=0) <= 0 and (
            way.misses > 0 or bool(way.near))

    spared = any(map(missed, paths)) and is_minion(world, target)
    return sum(way.at(live, base) * min(got, left)
               for way, got in zip(paths, each, strict=True) if not (spared and missed(way)))


def takes_off(world: Any, eid: int, ref: str, target: int, arm: Arm = None,
              how: str = "") -> float:
    """The hit points `ref` is expected to take off `target`, which has only so many.

    `expected_vs`, until a hit does more than is left. The cap belongs on each way the
    attack can go and not on their average: on an enemy with 2 left, a shot that hits
    more often is worth more, though both average over 2. #2168.
    """
    from combat_engine.engine.dsl import get

    left = float(effective_hp(world, target))
    whole = expected_vs(world, eid, ref, target, arm=arm, how=how)
    sort = _sort_for(world, eid, ref, target)
    paths = memo(world, ROWS).get(_key(eid, ref, arm, sort, "paths"), ())
    if whole <= 0 or left <= 0 or not paths:
        return max(0.0, min(whole, left))
    dmg = _against(world, eid, ref, target, arm)
    each = memo(world, VS).get(
        ("each", getattr(world, "round", 0), eid, _with(ref, arm), target))
    if (max(each) <= left if each else max(way.dealt for way in paths) * dmg
            <= left * row_damage(world, eid, ref, arm, sort)):
        return min(whole, left)
    live = chance(world, eid, target, get(ref), arm, how)
    base = _baseline_hit(world, eid, ref, arm, sort)
    if live is None or base is None:
        live = base = 0.5
    return min(left, _over_the_ways(world, eid, ref, target, arm, dmg, live, base, left))


def _at_most(world: Any, eid: int, ref: str, target: int) -> float:
    """What `expected_vs` could not beat: the same row if it hit, or missed, as often as
    a die allows. It skips the chance to hit, which is most of the cost. #2047."""
    dmg = _against(world, eid, ref, target)
    if dmg <= 0:
        return 0.0
    sort = _sort_for(world, eid, ref, target)
    base = _baseline_hit(world, eid, ref, None, sort)
    if base is None or base <= 0:
        return dmg
    # Best at one end or the other, unless it can go one hit *and* one miss: that is
    # likeliest in the middle.
    paths = memo(world, ROWS).get(_key(eid, ref, None, sort, "paths"), ())
    both = any(way.near or (way.hits and way.misses) for way in paths)
    return max(_over_the_ways(world, eid, ref, target, None, dmg, live / 20, base)
               for live in (range(1, 20) if both else (1, 19)))


def _against(world: Any, eid: int, ref: str, target: int,
             arm: Arm = None) -> float:
    """What the row deals to this target's defences, before its chance to hit."""
    from combat_engine.engine.dsl import get

    sort = _sort_for(world, eid, ref, target)
    dmg = row_damage(world, eid, ref, arm, sort)
    if dmg <= 0:
        return 0.0
    kinds, longer = _burns(world, eid, ref, arm, sort), 1.0
    if kinds:
        p = get(ref)
        chance = save_chance(world, target, burns=kinds,
                             keywords=frozenset(p.keywords) if p is not None else frozenset())
        if chance != SAVE_CHANCE:
            now = _at_once(world, eid, ref, arm, sort)
            longer = SAVE_CHANCE / chance
            dmg = now + (dmg - now) * longer
    # **What the target would actually take**, which this did not ask. #317.
    halves, gone, off = _defences(world, target, row_types(ref), eid, ref, arm[1] if arm else 0)
    if gone:
        return 0.0
    if not halves and not off:
        return dmg
    paths = memo(world, ROWS).get((*_key(eid, ref, arm, sort), "paths"), ())
    if not paths:
        return max(0.0, (dmg / 2 if halves else dmg) - off)
    # Off every hit by itself, and never below 0: a miss has nothing to resist, and the
    # best rolls get through where the average doesn't. #2722.
    each = tuple(_let_through(way, halves, off, longer) for way in paths)
    memo(world, VS)["each", getattr(world, "round", 0), eid, _with(ref, arm), target] = each
    return sum(way.odds * got for way, got in zip(paths, each, strict=True))


def _let_through(way: Way, halves: bool, off: int, longer: float) -> float:
    """What a target takes of one way an attack can go, `off` coming off each blow and
    each tick of what burns. `longer` is how much longer than most it burns."""
    from combat_engine.engine.expect import ONGOING_TICKS, burning, spread

    def left(hurt: float) -> float:
        return max(0.0, (hurt // 2 if halves else hurt) - off) if hurt > 0 else 0.0

    return sum(sum(float(odds) * left(float(hurt)) for hurt, odds in spread(blow).items())
               + float(ONGOING_TICKS) * longer * sum(map(left, burning(blow)))
               for blow in way.blows)


@dataclass(frozen=True)
class Pinned:
    """What something stops a creature doing, in the terms the scorer needs.

    Assembled by `from_rules` out of `conditions.Rules` and any `Mod` an effect
    laid, so that the worth of a condition is **derived from what it mechanically
    does** rather than from a number somebody typed next to its name. That is the
    whole reason `CONDITION_THREAT` is gone: a single figure per condition cannot
    say that immobilising a creature already in your face is worth nothing while
    immobilising one across the room is worth a round.
    """

    cannot_act: bool = False
    cannot_move: bool = False
    no_standard: bool = False
    speed_cap: int | None = None
    halve_speed: bool = False
    weakened: bool = False
    #: Penalty to the creature's own attack rolls, as a number of faces.
    attack: int = 0
    #: One action for the whole turn instead of a standard, a move and a minor.
    #:
    #: **Without this, dazing anything was worth exactly nothing.** `DAZED` is
    #: `grants_ca + one_action + no_reactions` and `DOMINATED` is the same three, so
    #: `from_rules` returned a bare `Pinned()` for both and `_denial`'s
    #: `if pin == Pinned()` guard dropped the row before measuring it. The
    #: `rounds-table` column read `0.00` on all sixteen monsters on the board.
    #:
    #: Priced as **it may move or attack, not both**, which is what one action
    #: buys: see `_speed_under`. That makes it worth a lot against a creature that
    #: has to close and nothing against one already in your face -- the same shape
    #: Camille signed off on for an immobilise, and for the same reason.
    #:
    #: **So a daze comes out equal to an immobilise, and that is a floor of the
    #: model rather than a bug.** A daze should be worth strictly more: the
    #: immobilised creature keeps its minor action and its opportunity attacks and
    #: the dazed one loses both. `per_round` is a `max` over single rows, not a
    #: simulation of a turn, so it cannot see a second action being taken away --
    #: from anybody, which is why no other condition is understated by it either.
    #: Putting a multiplier here to make up the difference would be exactly the
    #: hand-set constant #314 exists to remove. Pricing `no_reactions` is the real
    #: fix and it wants a term for conceded opportunity attacks.
    one_action: bool = False
    #: Somebody else chooses what it does, and makes it hit its own friends. #2587.
    turned: bool = False
    #: It sees nobody, which spoils the aim of some blows and not of others: `_blindfold`.
    blind: bool = False

    @property
    def holds(self) -> bool:
        """Does it keep the creature from getting where it wants to be? #2655."""
        return (self.cannot_move or self.halve_speed or self.one_action
                or self.speed_cap is not None)


def from_rules(conds: Sequence[Condition], mods: Sequence[Any] = ()) -> Pinned:
    """Fold conditions and modifiers into one `Pinned`.

    `conditions.RULES` is the authority on what each condition does -- it is what
    the kernel itself enforces, so a scorer reading it cannot disagree with play.
    A `Mod` whose `what` is `"attack"` is the printed attack debuff and is added on
    top, since a power may impose one without any named condition.
    """
    from combat_engine.engine.conditions import RULES

    out = Pinned()
    for cond in conds:
        r = RULES.get(cond)
        if r is None:
            continue
        cap = out.speed_cap
        if r.speed_cap is not None:
            cap = r.speed_cap if cap is None else min(cap, r.speed_cap)
        out = Pinned(
            cannot_act=out.cannot_act or r.cannot_act,
            cannot_move=out.cannot_move or r.cannot_move,
            no_standard=out.no_standard or r.no_standard,
            speed_cap=cap,
            halve_speed=out.halve_speed or r.halve_speed,
            weakened=out.weakened or r.weakened,
            attack=out.attack + r.attack,
            one_action=out.one_action or r.one_action,
            turned=out.turned or cond is Condition.DOMINATED,
            blind=out.blind or r.blind,
        )
    extra = sum(m.value for m in mods if getattr(m, "what", "") == "attack")
    if extra:
        out = Pinned(**{**out.__dict__, "attack": out.attack + extra})
    return out


def _speed_under(world: Any, eid: int, pin: Pinned | None) -> int:
    """How far the creature may move, given what is on it."""
    from combat_engine.engine.components import Movement

    move = world.get(eid, Movement)
    speed = move.speed if move is not None else 6
    if pin is None:
        return speed
    if pin.cannot_move:
        return 0
    if pin.one_action:
        # **One action is spent either closing or attacking.** `per_round` asks what
        # the best *damage* this round is, and a turn spent walking deals none -- so
        # the honest reading of one action is "attack from where you stand", which
        # is zero squares of approach. Deliberately not a separate field in
        # `per_round`: the quantity being changed really is the reach, and
        # expressing it here keeps one answer to "how far can it get".
        return 0
    if pin.halve_speed:
        speed //= 2
    if pin.speed_cap is not None:
        speed = min(speed, pin.speed_cap)
    return speed


#: Per (board, round, creature, what is on it, whether reach is ignored). Keyed on
#: the round because this is a question about the board and the board moves; keyed
#: on the `Pinned` because the whole model asks it twice, once free and once held.
#:
#: **This is the difference between a usable scorer and an unusable one.** `denial`
#: asks for two of these per candidate target, and a turn scores a few hundred
#: candidate actions, so uncached it recomputed the same figure thousands of times:
#: one fight went from 13s under `LinearPolicy` to 25s, and an 80-seed comparison
#: from 25 minutes to about two hours.

#: Per (board, round, target, the effects asked about). Same reasoning.


def area_bodies(kind: str, size: int) -> int:
    """How many enemies an area row should be *assumed* to catch. Camille's figures.

    Two for a 3x3 footprint, three for 5x5 or larger, one for anything smaller. The
    caller takes `min` with how many enemies are actually on the field, so a rule that
    assumes three cannot invent a third enemy.

    **This replaced counting the live crowd, which made `per_round` a fact about the
    board rather than about the creature.** An area row was multiplied by however many
    enemies stood inside it, so the same level-10 party measured **16.0** output against
    two enemies and **262.3** against ten -- a 16-fold swing with nothing about the
    party changed. Everything is built on that figure: `potential`, `output`, what a
    target is *worth*, `taken_from`, `risked`, and so `hp_swing`. #332.

    It also broke every attempt at a difficulty measure, because both sides' strength
    moved with the body count rather than with their level: a ratio of the two read the
    *easier* encounter as more dangerous, at any threshold.

    A footprint is `2 * size + 1` across for a burst, which is centred, and `size` for
    a blast or a wall, which is not.

    Deliberately **not** used by `doctrine._in_area`, which feeds `best_from` and
    `reach_gained`. That asks "would stepping here bring more of them under the blast",
    and the honest answer there is the real count -- the whole point of the term is that
    it varies with the board.
    """
    span = 2 * max(0, size) + 1 if kind in ("close_burst", "area_burst") else max(1, size)
    if span <= 1:
        return 1
    return 2 if span < 5 else 3


def per_round(world: Any, eid: int, pin: Pinned | None = None,
              *, anywhere: bool = False, where: Any = None) -> float:
    """The best damage this creature could do in one round, in hit points.

    **Against the best target it can reach after moving**, which is Camille's rule
    and the thing that makes a denial computable: a creature that cannot reach
    anybody has no round to lose, and one already in contact loses nothing by
    being held still.

    Reach is approximated as `distance <= speed + the row's own reach` rather than
    by walking `movement.reachable` for every candidate square. The exact answer is
    available and costs a Dijkstra per creature per turn, and a square of error
    does not change which target is the best one. Obstacles are the case it gets
    wrong: a creature penned behind a wall reads as able to reach.

    An area row is worth what it catches, so its figure is multiplied by how many
    enemies fall inside it -- that is a real part of how dangerous a creature is
    and the reason a controller is not scored like a brute.

    `anywhere` drops the reach test, answering "what does a round look like once it
    is standing where it wants to be". That is `potential`, the denominator, and it
    **must come from this same function**: measuring the denominator on the scratch
    board instead made it 8.8 against a live 30.8, so the ratio was nonsense and
    every partial denial -- weakened, prone, an attack penalty -- came out as zero.
    """
    if pin is not None and pin.cannot_act:
        return 0.0
    store = memo(world, ROUND_OF)
    key = (getattr(world, "round", 0), eid, pin, anywhere, where)
    hit = store.get(key)
    if hit is not None:
        return hit
    got = _per_round(world, eid, pin, anywhere=anywhere, where=where)
    store[key] = got
    return got


def _per_round(world: Any, eid: int, pin: Pinned | None,
               *, anywhere: bool, where: Any = None) -> float:
    """`per_round` without the memo. Split so the cache has one entry point."""
    from combat_engine.engine.dsl import get
    from combat_engine.engine.grid import distance

    known = world.get(eid, Powers)
    me = world.get(eid, Position)
    if known is None or me is None:
        return 0.0
    # `where` asks the question from a square the creature is not standing in --
    # which is what pricing a push needs, and why nothing has to be moved to find
    # out. Same trick the flanking terms use with `Grid.flanks`.
    stand = where if where is not None else me.square
    mine = world.get(eid, Side)
    if mine is None:
        return 0.0
    foes = [f for f in creatures(world)
            if alive(world, f) and (s := world.get(f, Side)) is not None
            and s.team is not mine.team]
    if not foes:
        return 0.0
    speed = _speed_under(world, eid, pin)
    tries: list[tuple[float, float, str, int]] = []
    for ref in swings(world, eid):
        p = get(ref)
        if p is None or p.reach is None or p.reach.kind == "personal":
            continue
        if not known.available(ref):
            continue
        if pin is not None and pin.no_standard and p.action is ActionType.STANDARD:
            continue
        span = max(1, how_far(world, eid, p)) + speed
        area = p.reach.kind in ("close_burst", "close_blast", "area_burst", "wall")
        for target in foes:
            them = world.get(target, Position)
            if them is None:
                continue
            if not anywhere and distance(stand, them.square) > span:
                continue
            times = min(area_bodies(p.reach.kind, p.reach.size), len(foes)) if area else 1
            tries.append((_at_most(world, eid, ref, target) * times, times, ref, target))
    # Likeliest first, and stop once nothing left could be better.
    tries.sort(key=lambda t: -t[0])
    best = 0.0
    for top, times, ref, target in tries:
        if top <= best:
            break
        got = expected_vs(world, eid, ref, target, attack=pin.attack if pin else 0,
                          blind=pin is not None and pin.blind) * times
        best = max(best, got)
    # `Rules.weakened`: the damage it deals is halved
    return best / 2 if pin is not None and pin.weakened else best


def against_its_own(world: Any, eid: int) -> float:
    """What this creature would do to its own friends in a round, if made to. #2587.

    One action and an at-will: an attack from where it stands, or a charge.
    """
    from combat_engine.engine.dsl import get
    from combat_engine.engine.grid import distance
    from combat_engine.engine.types import Usage

    known, me, mine = world.get(eid, Powers), world.get(eid, Position), world.get(eid, Side)
    if known is None or me is None or mine is None:
        return 0.0
    mates = [m for m in creatures(world) if m != eid and alive(world, m)
             and (s := world.get(m, Side)) is not None and s.team is mine.team
             and (h := world.get(m, Health)) is not None and h.hp > 0]
    basic, best = known.basic or "mba", 0.0
    for ref in swings(world, eid):
        p = get(ref)
        if p is None or p.reach is None or p.usage is not Usage.AT_WILL or not p.target \
                or p.target.everyone:
            continue
        span = max(1, how_far(world, eid, p))
        if ref == basic and p.reach.kind == "melee":
            span += _speed_under(world, eid, None)
        for mate in mates:
            at = world.get(mate, Position)
            if at is not None and distance(me.square, at.square) <= span:
                best = max(best, expected_vs(world, eid, ref, mate))
    return best


def potential(world: Any, eid: int) -> float:
    """Its best round once it has closed, in hit points. The denominator.

    **Not what it can reach this instant**, which is the distinction that took two
    attempts to get right. Using this round's reach as the denominator made an
    immobilise on a creature standing next to a character read as denying 58% of a
    round -- because the thing it lost was the chance to *reposition* to something
    better -- and made an immobilise on a creature out of everybody's reach deny
    nothing, because it had nothing to lose this round. Both are wrong against the
    doctrine: §1 says holding a creature already in contact is worth nothing, and
    holding one at a distance plainly delays its arrival.

    So the denominator is reachability-free -- what the creature does in a round
    when it is where it wants to be -- and reachability lives entirely in the
    numerator, `per_round(target, pin)`, which is what it can manage from where it
    actually stands under what it is actually suffering.
    """
    store = memo(world, BEST_CASE)
    key = (getattr(world, "round", 0), eid)
    got = store.get(key)
    if got is None:
        got = store[key] = per_round(world, eid, None, anywhere=True)
    return got


def landing(world: Any, target: int, pushed: int) -> Any:
    """Where a shove of `pushed` squares would leave `target`, away from us.

    The pusher picks the direction, so the assumption is the useful one: directly
    away from whichever of our creatures is closest to it. Clamped to a square that
    can be stood in, because a shove into a wall stops at the wall.
    """
    from combat_engine.engine.grid import distance, footprint
    from combat_engine.engine.movement import cuts_corner

    me = world.get(target, Position)
    mine = world.get(target, Side)
    if me is None or mine is None or pushed <= 0:
        return None
    ours = [a for a in creatures(world)
            if alive(world, a) and (s := world.get(a, Side)) is not None
            and s.team is not mine.team and world.get(a, Position) is not None]
    if not ours:
        return None
    near = min(ours, key=lambda a: distance(me.square, world.get(a, Position).square))
    from_sq = world.get(near, Position).square
    dx = (me.square[0] > from_sq[0]) - (me.square[0] < from_sq[0])
    dy = (me.square[1] > from_sq[1]) - (me.square[1] < from_sq[1])
    if not dx and not dy:
        return None
    out = me.square
    for step in range(1, pushed + 1):
        sq = (me.square[0] + dx * step, me.square[1] + dy * step)
        if (not world.grid.passable(sq) or world.grid.occupant(sq) not in (None, target)
                or cuts_corner(world, target, footprint(out, me.size),
                               footprint(sq, me.size))):
            break
        out = sq
    return out


def denial(world: Any, target: int, laid: Sequence[Laid],
               pushed: int = 0) -> float:
    """How many rounds of `target`'s own damage these effects take away.

    The spec, and every case in it falls out of one subtraction rather than a table:

        free   = potential(target)                     a round, once it has closed
        pinned = per_round(target, from_rules(...))    what it manages where it is
        rounds = ROUNDS_OF[when] * (1 - pinned / free)

    | immobilised, melee only, nobody in reach | `pinned` 0, so a whole round |
    | immobilised, already adjacent            | `pinned` = `free`, so **nothing** |
    | immobilised, holding a ranged attack     | the melee/ranged differential |
    | stunned, petrified, dying                | `cannot_act`, so the whole round |
    | attack debuff of N                       | hit chance falls N/20, pro rata |
    | weakened                                 | damage halved, so half a round |
    | either, with the walk still to make      | the same: it keeps nobody away |
    | slowed                                   | bites only when the target is far |

    The second and third rows are the point: `notes/DOCTRINE.md` §1 calls the
    adjacency case the most load-bearing distinction in the notes, and a single
    number per condition could not express either of them.

    Effects are taken as the **best** of what is laid rather than the sum, because
    two conditions that both stop a creature acting do not stop it twice.
    """
    # **`pushed` belongs in the key**, and leaving it out made the shove look inert:
    # the first call for a given target and condition cached the unshoved answer and
    # every shoved call read it back. The term fired, the numbers were identical to
    # three decimals, and nothing raised -- which is this component's "silently
    # false" failure arriving through a memo rather than through a predicate.
    # **What it stops, not only its conditions**: a printed -2 to attack has no
    # condition, and shared an answer with an effect that does nothing. #1944.
    store = memo(world, DENIED)
    key = (getattr(world, "round", 0), target,
           tuple((_turns(world, target, o, ROUNDS_OF), from_rules(o.conditions, o.mods))
                 for o in laid), pushed)
    hit = store.get(key)
    if hit is not None:
        return hit
    got = _denial(world, target, laid, pushed)
    store[key] = got
    return got


def _denial(world: Any, target: int, laid: Sequence[Laid], pushed: int) -> float:
    """`denial` without the memo."""
    free = potential(world, target)
    if free <= 0:
        return 0.0        # nothing to deny; it has no output to take away
    where = landing(world, target, pushed) if pushed else None
    best = 0.0
    # **A shove with no condition on it still gets one round evaluated.** Camille's
    # case: a prone, slowed or immobilised creature pushed away from the party cannot
    # attack on its turn. The arithmetic needs no special case -- `per_round` from the
    # square it lands in already knows whether it can walk back, so a shove on a free
    # creature prices at nearly nothing and the same shove on a held one prices at a
    # whole round.
    entries = list(laid) or ([Laid(when=When.EOTNT)] if where else [])
    for one in entries:
        turns = _turns(world, target, one, ROUNDS_OF)
        if not turns:
            continue
        pin = from_rules(one.conditions, one.mods)
        if pin == Pinned() and where is None:
            continue      # the effect does nothing to what it can do
        # Dominated, it does nothing for its own side, and strikes at it. #2587.
        pinned = (-against_its_own(world, target) if pin.turned
                  else per_round(world, target, pin, where=where,
                                 # The walk it has yet to make is no fault of a penalty.
                                 anywhere=where is None and not pin.holds))
        lost = max(0.0, 1.0 - pinned / free)
        best = max(best, min(float(ROUNDS), turns) * lost)
    return best


@cache
def hands_a_save(ref: str) -> tuple[str, int, str] | None:
    """The saving throw that using this row gives: who rolls it, with what bonus, and
    against what if not anything. Read off its code, as no header says so. #2561.

    "me", "target", or "friend" where the row picks one of its side itself.
    """
    from combat_engine.engine.dsl import get

    p = get(ref) if ref else None
    if p is None or p.body is None or p.attack is not None or p.triggers:
        return None
    try:
        made = ast.parse(inspect.getsource(p.body)).body[0]
    except (OSError, TypeError, SyntaxError):
        return None
    for call in ast.walk(made):
        if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
                and call.func.attr == "save" and ast.unparse(call.func.value) == "c"):
            continue
        said = {k.arg: ast.unparse(k.value) for k in call.keywords}
        on, against = said.get("on", "c.target"), said.get("against", "''")
        whose = ("me" if on in ("c.me", "me") or p.target.side == "self" else
                 "target" if on == "c.target" else
                 "friend" if on in ("who", "mate", "ally", "friend") else "")
        if not whose or "bare" in said or "against_trap" in said or against[0] not in "'\"":
            continue
        plus = said.get("bonus", "0")
        return whose, int(plus) if plus.lstrip("-").isdigit() else 0, against.strip("'\"")
    return None


def _answers_to(eff: Any, against: str) -> bool:
    """Is this the kind of effect such a throw is made against?"""
    if against == "ongoing":
        return eff.ongoing is not None
    return not against or against in eff.label or against in {
        word.value for word in (*eff.conditions, *keywords_of(eff))}


def save_worth(world: Any, ref: str, who: int) -> float:
    """Hit points of `who`'s own output that a saving throw from `ref` is worth. #2561."""
    given = hands_a_save(ref)
    return 0.0 if given is None else a_save(world, who, given[1], given[2])


def a_save(world: Any, who: int, plus: int = 0, against: str = "") -> float:
    """The same for one saving throw now, with this bonus, against this or against anything.

    What an effect costs is counted over all the turns it may last, so ending it now saves
    all of that, as often as the save is made.
    """
    if not alive(world, who):
        return 0.0
    # The first it finds is the one the throw is made against.
    eff = next((e for e in world.effects.of(who) if e.when is When.SAVE_ENDS
                and _answers_to(e, against)), None)
    if eff is None:
        return 0.0
    burns = frozenset((eff.ongoing[1], *eff.ongoing_types)) if eff.ongoing else frozenset()
    words = frozenset(keywords_of(eff))
    odds = save_chance(world, who, penalty=eff.save_mod, burns=burns,
                       conditions=eff.conditions, keywords=words)
    mods = tuple(m for owner, m in eff.mods if owner == who)
    laid = Laid(when=When.SAVE_ENDS, conditions=eff.conditions, mods=mods,
                save=eff.save_mod, keywords=words)
    costs = output(world, who) * min(denial(world, who, (laid,)), float(ROUNDS)) / ROUNDS
    if eff.ongoing:
        a_turn = after_defences(world, who, tuple(burns), float(eff.ongoing[0]), eff.source)
        costs += risked(world, who, a_turn / odds)
    return min(costs, output(world, who)) * min(1.0, odds + plus / 20)


def enabled(world: Any, target: int, laid: Sequence[Laid]) -> float:
    """How many rounds of extra *party* damage these effects buy, in hp.

    The other sign, and it was worth exactly nothing before. Making a creature
    easier to hit does not reduce its damage, so `denial` cannot see it -- but a
    -2 to a target's AC is about ten points of hit chance on every attack the party
    makes at it, and combat advantage is the same thing by another route.

    Returned in **hit points of party damage**, not as a share, because its
    denominator is the enemy's pool where denial's is ours. The caller divides.

    Assumes the party will actually attack the creature that was made vulnerable.
    `notes/DOCTRINE.md` §7 records focus fire as the assumed party doctrine, so
    that is consistent with the rest of the scorer -- but it is an assumption about
    behaviour and not a fact about the board.
    """
    mine = world.get(target, Side)
    if mine is None:
        return 0.0
    ours = [a for a in creatures(world)
            if alive(world, a) and (s := world.get(a, Side)) is not None
            and s.team is not mine.team]
    if not ours:
        return 0.0
    best = 0.0
    for one in laid:
        turns = _turns(world, target, one, ENABLE_ROUNDS)
        if not turns:
            continue
        # Combat advantage is +2, and a defence penalty is its own size, for a blow at
        # that defence. Both are a number of faces on the die, so both convert the same way.
        open_ = 2.0 if one.grants_ca else 0.0
        lower = {d: -v for d, v in one.defences}
        if not (open_ or lower):
            continue
        for ally in ours:
            out = per_round(world, ally)
            if out <= 0:
                continue
            hits = _hits(world, ally, target)
            hit = max((odds for _, odds in hits), default=0.0)
            if hit <= 0:
                continue
            after = max(min(0.95, odds + (open_ + lower.get(vs, 0)) / 20)
                        for vs, odds in hits)
            best = max(best, min(float(ROUNDS), turns) * out * (after - hit) / hit)
    return best


def _hits(world: Any, eid: int, target: int) -> tuple[tuple[Any, float], ...]:
    """The defences this creature's rows aim at, and its best chance to hit that one there."""
    from combat_engine.engine.dsl import get

    store = memo(world, BEST_HIT)
    key = (getattr(world, "round", 0), eid, target)
    if key in store:
        return store[key]
    known = world.get(eid, Powers)
    if known is None:
        return ()
    best: dict[Any, float] = {}
    for ref in swings(world, eid):
        p = get(ref)
        if p is None or not known.available(ref):
            continue
        got = chance(world, eid, target, p)
        if got is not None:
            vs = p.attack.vs if p.attack is not None else None
            best[vs] = max(got, best.get(vs, 0.0))
    store[key] = tuple(best.items())
    return store[key]


def pool(world: Any, of: Team) -> int:
    """Total current hit points on one side. The denominator."""
    total = 0
    for eid in creatures(world):
        side = world.get(eid, Side)
        if side is None or side.team is not of or not alive(world, eid):
            continue
        health = world.get(eid, Health)
        if health is not None:
            total += max(0, health.hp)
    return total


def output(world: Any, eid: int) -> float:
    """Hit points `eid` would still deal if nothing interfered. #314.

    `potential * ROUNDS` -- the same product `threat` divides by a pool to turn into
    a share. In hit points there is nothing to divide by, which is the point: a
    share needs a denominator that varies about sevenfold across levels and made
    `SHARE` a level-5 fitting that no longer held anywhere else.

    **This is what a creature is worth as a target**, and it is deliberately not its
    hit points. A minion deals a full creature's damage and has one hit point, so
    priced by durability it was worth about a sixtieth of what it actually does:
    measured, a minion pack held 1.0-1.7% of modelled enemy capacity while dealing
    32-68% of the damage the party took. Priced by output it comes out right without
    anything knowing what a minion is.

    **It is a best case, and in hit points that no longer cancels.** `per_round`
    multiplies an area row by how many enemies fall inside it, so a creature holding
    a burst is priced at the burst times the crowd -- on a ten-body board, measured,
    a 6.2-damage burst came out at 31.2 a round and a 12.3-damage melee row at 47.5.
    As a share of a pool every creature was inflated alike and the denominator
    absorbed it. Here it does not, so `output` is **crowd-dependent**: the same
    creature is worth more as a target when your own side is bunched up. That is
    arguably right -- the damage really is coming -- but it is an upper bound and the
    thing to suspect first if the scorer starts over-prioritising whoever owns a
    burst.

    **Discounted by how long the creature will actually last.** A flat `ROUNDS` says
    every creature gets three more turns, and for a one-hit-point minion that is
    plainly false -- flat, it priced a minion holding a burst at 140 hit points of
    future damage, which made deleting one worth more than anything else on the board
    and made the opportunity attack it cost look free. Measured over 48 fights with
    the flat form, against a pre-conversion baseline: opportunity attacks conceded
    went 1.12 to 3.88 a fight and the hit points they cost went 231 to 426.
    """
    return potential(world, eid) * rounds_left(world, eid)


def rounds_left(world: Any, eid: int) -> float:
    """How many more rounds to count on from this creature. Never past `ROUNDS`."""
    return min(float(ROUNDS), _survives(world, eid))


def once_up(world: Any, eid: int, hp: float) -> float:
    """What somebody who is down would still deal, back on its feet with `hp`. #324.

    `output` says nothing for one who is down, so a heal that brought it back read as
    worth nothing too.
    """
    return potential(world, eid) * min(float(ROUNDS), _survives(world, eid, hp))


def _survives(world: Any, eid: int, hp: float | None = None) -> float:
    """Rounds `eid` has left before the other side kills it, capped at `ROUNDS`.

    `effective_hp` over what the other side can put into it in one round. The job is
    to stop `output` promising three rounds of damage from a creature that will not
    see two: a minion has one hit point and dies to the first thing that touches it,
    so its future output is a round of output at most.

    Floored at one round, because a creature about to die still gets the turn it is
    standing in -- and because zero would make killing anything nearly dead worth
    nothing, which is the inversion #316 was filed for.

    Cheap: `per_round` is memoised per creature per round, so this is a handful of
    dict hits after the first caller on each board.
    """
    left = float(effective_hp(world, eid)) if hp is None else hp
    if left <= 0:
        return 0.0
    mine = world.get(eid, Side)
    return float(ROUNDS) if mine is None else lasts(world, mine.team, left)


def lasts(world: Any, team: Any, left: float) -> float:
    """`_survives`, for anybody on side `team` with `left` hit points."""
    store = memo(world, INCOMING)
    key = (getattr(world, "round", 0), team)
    if key not in store:
        store[key] = sum(
            per_round(world, a) for a in creatures(world)
            if alive(world, a) and (s := world.get(a, Side)) is not None
            and s.team is not team)
    incoming = store[key]
    if incoming <= 0:
        return float(ROUNDS)
    return max(1.0, min(float(ROUNDS), left / incoming))


def _for_friends(ref: str) -> bool:
    """A row aimed only at its owner or allies takes nothing from them.

    It is measured against an enemy, so what it does to whoever is beside its
    owner was charged to the owner: an aura that hinders enemies read as the
    fighter hindering himself. #1946.
    """
    from combat_engine.engine.dsl import get

    p = get(ref)
    return p is not None and p.target is not None and p.target.side in (
        "self", "ally", "team")


def taken_from(world: Any, eid: int, ref: str, target: int,
               arm: Arm = None, how: str = "") -> float:
    """Hit points of `target`'s own future output that `ref` takes away.

    Damage and control in **one** number, because they come out of the same budget
    and asking for them separately invites counting the same round twice: a row that
    hits for half a creature's remaining hit points *and* dazes it has not stopped
    more than the whole creature.

    The damage half is the fraction of what the creature has left, applied to what it
    would still have done -- `min(dealt, left) / left`. So a scratch on something
    healthy is a scratch, a killing blow takes everything, and a minion's single hit
    point means any hit at all takes the lot.

    Signed by the caller, never here. `doctrine` subtracts this when `target` is on
    the actor's own side, which is what makes catching an ally cost exactly what
    catching an enemy earns -- including the ally's output denied by a condition,
    which a flat penalty could not express at all.
    """
    budget = output(world, target)
    mine, theirs = world.get(eid, Side), world.get(target, Side)
    friend = mine is not None and theirs is not None and mine.team is theirs.team
    if budget <= 0 or (friend and _for_friends(ref)):
        return 0.0
    hurt = risked(world, target, takes_off(world, eid, ref, target, arm, how))
    sort = sort_of(world, ref, target)
    rounds = denial(world, target, row_effects(world, eid, ref, arm, sort),
                   pushed=row_push(world, eid, ref, arm, sort))
    held = budget * min(rounds, float(ROUNDS)) / ROUNDS
    return min(hurt + held, budget)


def risked(world: Any, eid: int, incoming: float) -> float:
    """Hit points of `eid`'s own output that taking `incoming` damage puts at risk.

    The fraction of what it has left, applied to what it would still have done. So
    this is the same arithmetic as `taken_from`'s damage half with the sign and the
    subject swapped, which is the point: what a blow is worth to the hitter and what
    it costs the creature hit are one quantity, and pricing them with two formulas is
    how they came to disagree.

    **It keeps the fragility reading that `conceded` was built for.** Camille's
    correction there was that 15 damage is an inconvenience to an 85-hit-point
    fighter and most of a wizard, so the cost has to be against the creature's own
    health rather than its side's pool. Dividing by `effective_hp` does exactly that,
    and multiplying by `output` then says *what* is at risk -- which is the half the
    fraction alone could not say, and the reason scaling by `threat` was tried and
    inverted the signal.

    Overstates non-lethal damage, deliberately and as before: in these rules a
    creature fights at full strength until it drops, so losing a quarter of its hit
    points does not cut its output by a quarter. Read it as risk, not as loss.
    """
    if incoming <= 0:
        return 0.0
    left = float(effective_hp(world, eid))
    if left <= 0:
        return 0.0
    return output(world, eid) * min(incoming, left) / left


#: Each death halves the day, and losing the whole party is losing it. So one costs half
#: of what the others would still do. The day score's own rule, and not a tuned number.
A_DEATH = 0.5
#: A natural 20 on a death save, which puts the hero back on their feet.
BACK_UP = 1 / 20


def near_death(world: Any, who: int) -> float:
    """The chance that somebody who is dying ends up dead, if nobody helps. #2439.

    By failed saves, over the rounds the fight still lasts. Nothing for one who stands,
    since falling isn't dying, and nothing for one who is stable. Harm taken while down
    isn't counted.
    """
    from combat_engine.engine.query import is_

    health = world.get(who, Health)
    if (health is None or not is_(world, who, Condition.DYING)
            or is_(world, who, Condition.STABLE)):
        return 0.0
    mine = world.need(who, Side).team
    rounds = max((rounds_left(world, e) for e in creatures(world)
                  if (s := world.get(e, Side)) is not None and s.team is not mine
                  and alive(world, e)), default=0.0)
    fails = 1.0 - save_chance(world, who)
    # How likely each count of failures is, for one who is still lying there.
    at, dead = {health.failures: 1.0}, 0.0
    for _ in range(math.ceil(rounds)):
        then: dict[int, float] = {}
        for n, odds in at.items():
            then[n] = then.get(n, 0.0) + odds * max(0.0, 1.0 - fails - BACK_UP)
            if n + 1 >= health.dies_at_failures:
                dead += odds * fails
            else:
                then[n + 1] = then.get(n + 1, 0.0) + odds * fails
        at = then
    return dead


def a_death(world: Any, who: int) -> float:
    """What it costs the others if `who` dies, in hit points of their own output. #2439."""
    mine = world.need(who, Side).team
    return A_DEATH * sum(output(world, e) for e in creatures(world)
                         if e != who and (s := world.get(e, Side)) is not None and s.team is mine)


def threat(world: Any, eid: int) -> float:
    """`eid`'s best-case 3-round damage, as a share of what it is aimed at.

    Zero for a creature that is already dead, because a corpse threatens nobody
    and the caller would otherwise go on paying to remove it.
    """
    if not alive(world, eid):
        return 0.0
    got = potential(world, eid) * ROUNDS
    side = world.get(eid, Side)
    if side is None:
        return 0.0
    other = Team.ENEMY if side.team is Team.PC else Team.PC
    health = pool(world, other)
    return got / health if health else 0.0
