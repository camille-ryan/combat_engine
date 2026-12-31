#!/usr/bin/env python
"""Which two cards crash a fight only together? #2725.

    uv run scripts/heavy.py run cpu -- uv run scripts/pairs.py --part 1/8
    uv run scripts/pairs.py f1342 i1832x1       these cards, beside every power here
    uv run scripts/pairs.py f1342 --with p1333  one pair

`audit.py` plays each card alone, so it can't see a feat that breaks on a power that offers
two abilities. This puts each feat, item block and class feature that listens to something on
`audit.board`, and has its hero use a small set of powers that differ in as many ways as they
can, with a conjured thing or a beast standing by. A foe answers each one. Then the AI weighs
the hero's turn, and the foe's, beside every sort of thing a power can leave standing.

**Only what raises an error is recorded.** Whether a card did what it says is `audit.py`'s
question. A power that breaks beside no card at all is said once, apart from the pairs.

Exit 1 if anything broke.
"""

from __future__ import annotations

import argparse
import copy
import re
import signal
import sys
import time
import traceback
from collections import defaultdict
from functools import cache
from itertools import combinations
from typing import Any

import audit
import combat_engine.content  # noqa: F401 -- registers the rows
from combat_engine import chargen
from combat_engine.engine import actions as A
from combat_engine.engine import usable, use
from combat_engine.engine.cast import Cast
from combat_engine.engine.components import Budget, Gear, Health, Position, Powers, Side
from combat_engine.engine.dsl import REGISTRY, Power
from combat_engine.engine.movement import place
from combat_engine.engine.relations import Relation
from combat_engine.engine.types import ActionType, Keyword, Usage
from combat_engine.policy import doctrine as D

#: A feat, a block of an item, a feature of a class.
CARD = re.compile(r"f\d|i\d|cf:")
#: What a card that answers something says in its body. A declared trigger counts as well.
LISTENS = re.compile(r"\.watch\(|\.on_\w+\(|\bwhen=|\.trigger\b|\.bus\.on\(|_rider\(")
NAMED = re.compile(r"\bp\d+[a-z]?\b")

SOURCES = (Keyword.ARCANE, Keyword.DIVINE, Keyword.MARTIAL, Keyword.PRIMAL, Keyword.PSIONIC,
           Keyword.SHADOW)
TYPES = (Keyword.ACID, Keyword.COLD, Keyword.FIRE, Keyword.FORCE, Keyword.LIGHTNING,
         Keyword.NECROTIC, Keyword.POISON, Keyword.PSYCHIC, Keyword.RADIANT, Keyword.THUNDER)
#: What makes a power another sort of thing.
SORTS = tuple(k for name in ("CONJURATION", "SUMMONING", "ZONE", "STANCE", "POLYMORPH",
                             "HEALING", "CHARM", "ILLUSION", "TELEPORTATION", "INVIGORATING",
                             "BEAST", "RATTLING", "RAGE")
              if (k := getattr(Keyword, name, None)) is not None)

#: Leaves something standing, one for each set of components such a thing can have. Said by
#: `--things`, which looks at every row that makes one.
THINGS = ("p3041", "p10072", "p13819", "p13744", "p13328", "p16031", "p13300", "p13649")
MAKES = re.compile(r"\.(?:conjure|summon|call_\w+|object|spawn\w*)\(")

HOME, FOE, PAL = (10, 7), (11, 7), (11, 6)
#: Where the hero waits while the foe strikes a friend: beside the friend, not the foe.
BEHIND = (9, 6)
#: Where the things stand. The first two are beside the hero and off the way to the flank.
BESIDE = ((9, 7), (9, 6), (10, 5), (12, 5), (8, 8), (8, 6), (9, 4), (12, 9))
#: Seconds one card may take. Most take two, so this one goes round and round.
TOO_LONG = 60
HIT, MISS, CRIT = 15, 1, 20


class Late(BaseException):
    """Not an `Exception`, or the card's own errors would swallow it."""


def _good(p: Power) -> bool:
    return not (p.todo or p.defect or p.declined or p.obsolete or p.out_of_combat)


def cards() -> list[str]:
    """Every card that listens to something, in order."""
    return [r for r in audit._corpus() if CARD.match(r) and _good(REGISTRY[r]) and (
        REGISTRY[r].triggers or LISTENS.search(audit._source_of(REGISTRY[r].body, r)))]


def _traits(p: Power) -> dict[str, str]:
    """The ways a power can differ that a card may ask about."""
    ability = getattr(p.attack, "ability", None) if p.attack else None
    kinds = [k for k in TYPES if k in p.keywords]
    return {
        "source": next((k.value for k in SOURCES if k in p.keywords), "none"),
        "usage": p.usage.name,
        "ability": "no attack" if p.attack is None else "two" if isinstance(ability, tuple)
                   else type(ability).__name__,
        "types": str(min(2, len(kinds))),
        "type": kinds[0].value if len(kinds) == 1 else "",
        "reach": p.reach.kind,
        "through": "weapon" if Keyword.WEAPON in p.keywords
                   else "implement" if Keyword.IMPLEMENT in p.keywords else "neither",
        "action": p.action.name,
        "forms": "augmented" if p.augments else "branches" if len(p.branches) > 1 else "one",
        "sort": next((k.value for k in SORTS if k in p.keywords), ""),
    }


@cache
def powers() -> tuple[str, ...]:
    """A few powers that between them hold every pair of ways to differ, and every three of
    source, usage and ability, that any power of a class holds."""
    left: dict[str, set[Any]] = {}
    for ref, p in REGISTRY.items():
        if not re.fullmatch(r"p\d+", ref) or p.triggers or not _good(p) or (
                p.cls.lower() not in chargen.CLASSES):
            continue
        has = _traits(p)
        left[ref] = {*combinations([(k, has[k]) for k in ("source", "usage", "ability")], 3),
                     *combinations([(k, has[k]) for k in
                                    ("ability", "types", "reach", "through", "forms")], 2),
                     *((k, has[k]) for k in has)}
    want, out = set().union(*left.values()), []
    while want:
        best = max(sorted(left), key=lambda r: len(left[r] & want))
        out.append(best)
        want -= left[best]
    return tuple(out)


@cache
def at_wills(cls: str) -> tuple[str, ...]:
    """What a hero of this class strikes with: one power up close and one from afar. With
    only a basic attack in hand the AI has nothing to step into a flank for."""
    first: dict[bool, str] = {}
    for ref, p in sorted(REGISTRY.items()):
        if (re.fullmatch(r"p\d+", ref) and p.cls.lower() == cls and p.attack is not None
                and p.usage is Usage.AT_WILL and p.action is ActionType.STANDARD and _good(p)):
            first.setdefault(p.reach.kind == "melee", ref)
    return tuple(first.values())


class Board:
    """One card on one hero, put back between one power and the next."""

    def __init__(self, card: str, seed: int, company: bool = False) -> None:
        self.card = card
        self.world, self.me, _ = audit.board(card or "mba", seed)
        w = self.world
        team = w.need(self.me, Side).team
        others = [e for e in list(w.having(Health)) if e != self.me and w.get(e, Powers)]
        self.foes = [e for e in others if w.need(e, Side).team is not team]
        self.pals = [e for e in others if w.need(e, Side).team is team]
        if not company:
            # The audit's hero rides one friend and carries another, so they move as one.
            for who in list(w.having(Health)):
                for rider in w.relations.targets(Relation.RIDDEN_BY, who):
                    w.relations.clear(Relation.RIDDEN_BY, who, rider, "on foot")
        self.stand()
        self.wield()
        self.known = list(w.need(self.me, Powers).known)
        if company:
            if not Cast(world=w, me=self.me, ref=card).beast():
                Cast(world=w, me=self.me, ref=card).call_companion("comp:1", None, kind="beast")
            self.leave(THINGS[0])
        self.laid = set(w.effects.live)

    def stand(self) -> None:
        """The foe beside the hero, a friend where one step makes a flank, the rest near."""
        w = self.world
        at = {self.me: HOME, self.foes[0]: FOE}
        if self.pals:
            at[self.pals[0]] = PAL
        spare = [(x, y) for y in (10, 12) for x in range(7, 15)]
        at |= dict(zip([*self.foes[1:], *self.pals[1:]], spare, strict=False))
        # A beast makes way for the next one, and a thing may have been swallowed.
        at = {who: sq for who, sq in at.items()
              if w.get(who, Position) is not None and w.get(who, Health) is not None}
        for who in at:
            w.grid.lift(who)
        for who, sq in at.items():
            place(w, who, sq)
        for who in at:
            health = w.need(who, Health)
            health.max_hp = max(health.max_hp, 400)
            health.hp = health.max_hp - 10
        w.turn = self.me

    def ready(self) -> None:
        """Everybody may answer again, and what the last power laid is over."""
        w = self.world
        for eid in [e for e in w.effects.live if e not in self.laid]:
            if (laid := w.effects.live.get(eid)) is not None:
                w.effects.end(laid)
        w.need(self.me, Powers).known[:] = self.known
        for who in (self.me, *self.foes, *self.pals):
            budget, known = w.get(who, Budget), w.get(who, Powers)
            if budget is not None:
                budget.immediate_round = budget.opportunity_turn = -1
            if known is not None and who == self.me and self.card:
                known.restore(self.card)

    def use(self, who: int, ref: str, target: int, face: int) -> bool:
        """One use, with whatever it wants in hand, and the hand put back."""
        w, p = self.world, REGISTRY[ref]
        known, gear = w.need(who, Powers), w.get(who, Gear)
        if ref not in known.known:
            known.known.append(ref)
        before = copy.copy(gear.__dict__) if gear is not None else {}
        try:
            if gear is not None and not usable(w, who, p, spent_ok=True)[0]:
                audit._hand_it_the_weapon(w, who, p)
            w.rng.loaded = face
            area = p.reach.kind.startswith("area") or p.reach.kind == "wall"
            aim = w.need(target, Position).square if area else None
            return use(w, who, ref, spend=False, reached=True, origin=aim,
                       targets=None if area or p.reach.kind.startswith("close") else [target]
                       if p.attack is not None else None)
        finally:
            w.rng.loaded = None
            if gear is not None:
                gear.__dict__.update(before)

    def wield(self) -> None:
        """A card that is an action is used once, for what it lays."""
        p = REGISTRY.get(self.card)
        if p is not None and not p.triggers and not audit._is_trait(p):
            self.use(self.me, self.card, self.foes[0], HIT)

    def blow(self, ref: str, face: int) -> bool:
        """The power, and what the foe does about it: a blow at the hero, then one at the
        friend beside them, since many a card answers for a friend."""
        self.ready()
        self.stand()
        foe = self.foes[0]
        did = self.use(self.me, ref, foe, face)
        mine = next((r for r in self.world.need(foe, Powers).known
                     if REGISTRY[r].attack is not None), "")
        if mine:
            self.world.turn = foe
            for hurt in (self.me, *self.pals[:1]):
                if hurt != self.me:
                    self.ready()
                    self.stand()
                    self.world.turn = foe
                    self.near(hurt)
                self.use(foe, mine, hurt, face)
            self.world.turn = self.me
        return did

    def near(self, friend: int) -> None:
        """The friend between the hero and the foe, so that trading places counts."""
        for who in (friend, self.me):
            self.world.grid.lift(who)
        for who, sq in ((friend, HOME), (self.me, BEHIND)):
            place(self.world, who, sq)

    def leave(self, thing: str, theirs: bool = False,
              at: tuple[int, int] = BESIDE[0]) -> list[int]:
        """What a power leaves standing, by default beside the hero. `theirs` puts it on
        the foe's side: a monster has no ability to throw a hero's power with."""
        w = self.world
        before = set(w.having(Position))
        self.use(self.me, thing, self.foes[0], HIT)
        new = [e for e in w.having(Position) if e not in before]
        for e in new:
            if theirs and (side := w.get(e, Side)) is not None:
                side.team = w.need(self.foes[0], Side).team
        for e in new:
            w.grid.lift(e)
        self.stand()        # it may have moved somebody
        for e in new[:1]:
            place(w, e, at)
        return new

    def weigh(self, who: int) -> None:
        """The AI's thought on a turn, and nothing done about it."""
        w, fight = self.world, self.world.encounter
        w.turn = who
        fight._begin(who)
        D.forget()
        if options := A.legal(w, fight, who):
            D.DoctrinePolicy().act(w, fight, who, options)


def things(seed: int) -> dict[tuple[str, ...], list[str]]:
    """Every sort of thing a class power leaves standing, by its components."""
    out: dict[tuple[str, ...], list[str]] = defaultdict(list)
    board = Board("", seed)
    for ref, p in sorted(REGISTRY.items()):
        if not re.fullmatch(r"p\d+", ref) or p.triggers or not _good(p) or not MAKES.search(
                audit._source_of(p.body, ref)):
            continue
        try:
            board.ready()
            board.stand()
            left = board.leave(ref)
        except Exception as err:
            print(f"BREAKS BESIDE NO CARD  {ref}  {where(err)}")
            board = Board("", seed)
            continue
        for e in left:
            out[tuple(sorted(type(c).__name__ for c in board.world.components_of(e)))].append(ref)
            board.world.grid.lift(e)
            board.world.despawn(e)
    return out


def where(err: BaseException) -> str:
    """The error, and the last lines of ours that led to it."""
    own = [f for f in traceback.extract_tb(err.__traceback__)
           if "combat_engine/" in f.filename or f.filename.endswith("pairs.py")]
    at = [f"{f.filename.rpartition('combat_engine/')[2]}:{f.name}" for f in own[-3:]]
    return f"{type(err).__name__}: {str(err)[:90]} | {' > '.join(at)}"


def look(card: str, beside: tuple[str, ...], seed: int) -> tuple[dict[str, str], int, int]:
    """What breaks with this card: the other half of each pair, and the error. And how many
    powers were tried, and how many went off."""
    broke: dict[str, str] = {}
    tried = went = 0

    def fresh(company: bool) -> Board | None:
        try:
            return Board(card, seed, company)
        except Exception as err:
            broke["alone"] = where(err)
            return None

    board = fresh(False)
    named = tuple(r for r in dict.fromkeys(NAMED.findall(
        audit._source_of(REGISTRY[card].body, card))) if r in REGISTRY and _good(REGISTRY[r])
        and not REGISTRY[r].triggers) if card else ()
    half = len(named) + len(beside) // 2
    for i, ref in enumerate(dict.fromkeys((*named, *beside))):
        tried += 1
        if i == half:
            board = fresh(True)
        for face in (HIT, MISS if i % 2 else CRIT):
            if board is None:
                return broke, tried, went
            try:
                went += board.blow(ref, face) and face == HIT
            except Exception as err:
                broke.setdefault(ref, where(err))
                board = fresh(i >= half)
    # All of them at once, since the AI's thought is the dear part. One at a time if it breaks.
    todo: list[tuple[tuple[str, ...], bool]] = [(THINGS, theirs) for theirs in (False, True)]
    while todo:
        some, theirs = todo.pop()
        if (board := fresh(False)) is None:
            break
        try:
            for thing, at in zip(some, BESIDE, strict=False):
                board.leave(thing, theirs, at)
            mine = at_wills(getattr(board.world, "audit_cls", ""))
            board.world.need(board.me, Powers).known[:] = [*board.known, *mine]
            for ref in mine[:0 if card.startswith("i") else 1]:
                if not usable(board.world, board.me, REGISTRY[ref])[0]:
                    audit._hand_it_the_weapon(board.world, board.me, REGISTRY[ref])
            board.weigh(board.me)
            board.weigh(board.foes[0])
        except Exception as err:
            if len(some) > 1:
                todo += [((thing,), theirs) for thing in some]
                broke.setdefault("things standing", where(err))
            else:
                broke.setdefault(f"{some[0]} standing", where(err))
                broke.pop("things standing", None)
    return broke, tried, went


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cards", nargs="*", help="only these cards")
    ap.add_argument("--with", dest="beside", nargs="*", help="only these powers")
    ap.add_argument("--part", default="1/1", help="such as 2/8: every eighth card, from the 2nd")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--too-long", type=float, default=TOO_LONG,
                    help="seconds one card may take; more on a busy machine")
    ap.add_argument("--things", action="store_true",
                    help="say what sorts of thing any power leaves standing, and stop")
    ap.add_argument("--powers", action="store_true", help="say which powers, and stop")
    args = ap.parse_args()

    beside = tuple(args.beside) if args.beside else powers()
    if args.powers:
        for ref in beside:
            print(ref, " ".join(f"{k}={v}" for k, v in _traits(REGISTRY[ref]).items() if v))
        print(f"{len(beside)} powers, {len(cards())} cards that listen")
        return 0
    if args.things:
        for sort, refs in sorted(things(args.seed).items(), key=lambda x: -len(x[1])):
            print(f"{len(refs):4} {', '.join(refs[:4]):40} {' '.join(sort)}")
        return 0
    nth, of = map(int, args.part.split("/"))
    todo = args.cards or cards()[nth - 1::of]
    began = time.monotonic()
    alone, _, _ = look("", beside, args.seed)
    for ref, err in alone.items():
        print(f"BREAKS BESIDE NO CARD  {ref}  {err}")
    found: dict[str, list[str]] = defaultdict(list)
    tried = went = 0

    def late(*_: object) -> None:
        raise Late

    signal.signal(signal.SIGALRM, late)
    for card in todo:
        # Again and again: one that lands while Python is tidying up is swallowed.
        signal.setitimer(signal.ITIMER_REAL, args.too_long, 0.5)
        try:
            broke, asked, did = look(card, beside, args.seed)
        except Late:
            broke, asked, did = {"something": f"not done in {args.too_long:g} seconds"}, 0, 0
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)
        tried, went = tried + asked, went + did
        for ref, err in broke.items():
            if alone.get(ref) != err:
                found[err].append(f"{card} + {ref}")
    for err, pairs in sorted(found.items(), key=lambda x: -len(x[1])):
        print(f"BREAKS  {err}\n        {len(pairs)}: {', '.join(pairs[:8])}")
    print(f"{len(todo)} cards beside {len(beside)} powers, seed {args.seed}: {went} of {tried} "
          f"uses went off; {sum(map(len, found.values()))} pairs broke in {len(found)} ways. "
          f"{time.monotonic() - began:.0f}s", file=sys.stdout)
    return 1 if found or alone else 0


if __name__ == "__main__":
    raise SystemExit(main())
