#!/usr/bin/env python
"""How often does each striker get the extra damage its class is built on? #2502.

    uv run scripts/strikers.py                 24 fights for each kind of striker, level 5
    uv run scripts/strikers.py --fights 60 --level 8 --only rogue --only avenger

Camille, 2026-12-28: *"Checking how frequently strikers get their damage bonus, is going
to be a good diagnostic."*

Each fight has one striker with a fighter, a cleric and a wizard, dealt as a story deals
them. A line is one kind of striker: how often the extra was paid, out of the times it
could have been, and why it was not. What counts as a chance is what the card says:

* **turn** -- once a turn or once a round, on a hit. A chance is a turn or round with a hit.
* **attack** -- the avenger's second roll and the assassin's shrouds. A chance is an attack.
* **always** -- a flat bonus to the class's own powers. A chance is a damage roll. Anything
  under all of them on the class's own powers is a fault in a card.

"marked too late" is the AI's fault: it laid the mark in the same turn, after the hit. A
line at nought is probably a card's.

Not a pass or fail check, and nothing is stored. The berserker, the binder and the hunter
print no such extra, so they are not here.
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import heavy
import scorecard
from combat_engine import story
from combat_engine.engine import Encounter, World
from combat_engine.engine.cast import Cast
from combat_engine.engine.components import Ident, Mods, Powers
from combat_engine.engine.dsl import get
from combat_engine.engine.events import (
    AttackRolled,
    DamageRolled,
    Hit,
    PowerResolved,
    PowerUsed,
    TurnEnd,
    TurnStart,
)
from combat_engine.engine.query import enemies, has_combat_advantage
from combat_engine.engine.types import ActionType, Relation, Usage

#: What a kind's extra is, and the label its dice or its bonus carry.
KINDS: dict[tuple[str, str], tuple[str, str]] = {
    ("rogue", "scoundrel"): ("advantage", "cf:rogue-scoundrel-f4"),
    ("rogue", "thief"): ("advantage", "cf:rogue-scoundrel-f4"),
    ("assassin", "executioner"): ("weapon", "cf:assassin-executioner-f1"),
    ("ranger", "original"): ("quarry", "cf:ranger-f1"),
    ("warlock", "original"): ("curse", "cf:warlock-f4"),
    ("warlock", "hexblade"): ("always", "cf:warlock-hexblade-f2"),
    ("avenger", "original"): ("oath", "p3069"),
    ("assassin", "original"): ("shrouds", "p9400"),
    ("monk", "original"): ("flurry", ""),
    ("ranger", "scout"): ("swing", "p13619"),
    ("sorcerer", "original"): ("always", "cf:sorcerer-f0"),
    ("sorcerer", "elementalist"): ("always", "cf:sorcerer-elementalist-f1"),
    ("vampire", "original"): ("always", "cf:vampire-f4"),
    ("barbarian", "original"): ("critical", "cf:barbarian-f3"),
}
MARKS = {"quarry": Relation.QUARRY_OF, "curse": Relation.CURSED_BY}


class Tally:
    """One kind of striker, over all its fights."""

    def __init__(self) -> None:
        self.fights = self.turns = self.struck = self.chances = self.paid = 0
        self.why: Counter[str] = Counter()
        #: Turns with a hit, counted apart from the chances, which must agree.
        self.landed: set[tuple] = set()


def watch(w: World, me: int, how: str, label: str, t: Tally) -> None:
    """Count one striker's chances in one fight. It only listens."""
    c = Cast(world=w, me=me, ref=label or "p7448")
    window: dict = {"key": None, "hit": "", "paid": False, "attacked": False}
    rounds = [0]

    def marked(who: int | None = None) -> bool:
        kind = MARKS[how]
        return any(w.relations.holds(kind, me, e) for e in
                   ([who] if who is not None else enemies(w, me)))

    def key() -> object:
        # Once a turn is anybody's turn; the rest say once a round, which is mine to mine.
        return (w.round, w.turn) if how in ("advantage", "weapon") else rounds[0]

    def close() -> None:
        if window["hit"]:
            t.chances += 1
            if window["paid"]:
                t.paid += 1
            else:
                late = window["hit"] == "nobody marked" and how in MARKS and marked()
                t.why["marked too late" if late else window["hit"]] += 1
        window.update(key=key(), hit="", paid=False)

    def reason(ev: Hit) -> str:
        if how == "advantage":
            return ("the weapon or the power isn't one the card names"
                    if has_combat_advantage(w, me, ev.target, ev.power)
                    else "no combat advantage")
        if how == "weapon":
            return "the weapon isn't one the card names"
        if how in MARKS:
            return ("on the marked one, and not paid" if marked(ev.target)
                    else "hit somebody not marked" if marked() else "nobody marked")
        return "not used"

    def hit(ev: Hit) -> None:
        if ev.attacker != me or how in ("always", "oath", "shrouds"):
            return
        row = get(ev.power)
        mine = w.turn == me
        if how == "critical":
            if ev.critical and row is not None and row.cls == "barbarian":
                t.chances += 1
                beside = any(c.adjacent(foe) for foe in enemies(w, me))
                t.why["not taken" if beside else "nobody beside"] += 1
            return
        if how == "swing" and not (mine and ev.power == "mba"):
            return
        if how == "flurry" and not mine:
            return
        t.landed.add((t.fights, key()))
        if window["key"] != key():
            close()
        # The nearest miss is the one to tell: a hit on the marked one beats another.
        if window["hit"] != "on the marked one, and not paid":
            window["hit"] = reason(ev)

    def rolled(ev: DamageRolled) -> None:
        if ev.source != me:
            return
        if how == "always":
            row = get(ev.detail)
            if row is None or not row.is_attack or ev.target not in enemies(w, me):
                return
            t.chances += 1
            ctx = getattr(ev, "ctx", None) or {"power": ev.detail, "target": ev.target}
            mods = w.get(me, Mods)
            if mods and any(m.what == "damage" and m.label.startswith(label)
                            and m.applies(ctx) for m in mods.items):
                t.paid += 1
            else:
                t.why["another class's power, or a basic attack" if row.cls != cls_of(w, me)
                      else "its own class's power"] += 1
        elif ev.detail == label and how in ("advantage", "weapon", *MARKS):
            window["paid"] = True

    def used(ev: PowerUsed) -> None:
        if ev.actor != me:
            return
        row = get(ev.power)
        if row is None:
            return
        if how == "swing" and ev.power == label:
            window["paid"] = True
        if (how == "flurry" and row.cls == "monk" and row.level == 0
                and row.action is ActionType.NONE and row.usage is Usage.AT_WILL):
            window["paid"] = True
        if how == "critical" and ev.power == "mba" and ev.granted_via == label:
            t.paid += 1
            t.why["not taken"] -= 1

    later: list[tuple] = []

    def swung(ev: AttackRolled) -> None:
        if ev.attacker != me:
            return
        window["attacked"] = True
        if how == "oath":
            from combat_engine.content.powers.avenger import oath

            if not oath._in_melee(ev.power, getattr(ev, "branch", 0)):
                return
            held = [e for e in enemies(w, me) if oath.sworn(w, me, e)]
            others = any(foe != ev.target and c.adjacent(foe) for foe in enemies(w, me))
            why = ("nobody sworn" if not held else
                   "swung at somebody else" if ev.target not in held else
                   "another enemy beside" if others else "alone with it, and one roll")
            later.append((getattr(ev, "result", None), why))
        elif how == "shrouds":
            later.append((ev.target, (c.shrouds(ev.target), getattr(ev, "result", None))))

    def resolved(ev: PowerResolved) -> None:
        if ev.actor != me:
            return
        for one, why in later:
            t.chances += 1
            if how == "oath":
                if one is not None and len(one.rolls) > 1:
                    t.paid += 1
                else:
                    t.why[why] += 1
                continue
            if how != "shrouds":
                continue
            hung, roll = why
            dice = hung - (not getattr(roll, "hit", False))
            if not hung:
                t.why["none on that one"] += 1
            elif c.shrouds(one):
                t.why["some there after it"] += 1
            elif dice:
                t.paid += 1
                t.why[f"({dice} dice)"] += 1
            else:
                t.why["only one, and a miss"] += 1
        later.clear()

    def began(ev: TurnStart) -> None:
        if ev.actor == me:
            close()
            rounds[0] += 1
            window.update(key=key(), attacked=False)
            t.turns += 1

    def ended(ev: TurnEnd) -> None:
        if ev.actor == me:
            t.struck += window["attacked"]
            # A mark laid later in this same turn is what "too late" is.
            if window["hit"] == "nobody marked" and marked():
                window["hit"] = "marked too late"

    for kind, fn in ((Hit, hit), (DamageRolled, rolled), (PowerUsed, used),
                     (AttackRolled, swung), (PowerResolved, resolved),
                     (TurnStart, began), (TurnEnd, ended)):
        w.bus.on(kind, fn)
    t.fights += 1
    w.finish_strikers = close  # ty: ignore[unresolved-attribute]


def cls_of(w: World, eid: int) -> str:
    return w.need(eid, Ident).ref.removeprefix("c:")


def play(cls: str, seed: int, level: int, tallies: dict, want: int) -> bool:
    """One fight, if this seed deals a kind that still needs one."""
    party = story.Party.of([cls, "fighter", "cleric", "wizard"], level, seed=seed)
    kind = (cls, party.sheets[0].chassis or "original")
    if kind not in KINDS or tallies.setdefault(kind, Tally()).fights >= want:
        return False
    fielded = story.field_encounter(seed, level, scaling="full", party=party)
    w = fielded.world
    me = next(e for e in w.having(Powers) if cls_of(w, e) == cls)
    watch(w, me, *KINDS[kind], tallies[kind])
    scorecard.play(level, seed, scorecard.Counted(), built=(w, Encounter(w)))
    w.finish_strikers()  # ty: ignore[unresolved-attribute]
    return True


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--fights", type=int, default=24, help="for each kind of striker")
    ap.add_argument("--level", type=int, default=5)
    ap.add_argument("--only", action="append", help="a class; repeatable")
    ap.add_argument("--first", type=int, default=1, help="the first seed")
    args = ap.parse_args()
    classes = [c for c in dict.fromkeys(k[0] for k in KINDS)
               if not args.only or c in args.only]
    if args.fights * sum(k[0] in classes for k in KINDS) > heavy.FIGHTS:
        heavy.take("cpu", "strikers.py " + " ".join(sys.argv[1:]))
    tallies: dict[tuple[str, str], Tally] = {}
    for cls in classes:
        need = [k for k in KINDS if k[0] == cls]
        for seed in range(args.first, args.first + 40 * args.fights):
            play(cls, seed, args.level, tallies, args.fights)
            if all(k in tallies and tallies[k].fights >= args.fights for k in need):
                break
    for (cls, chassis), (how, _label) in KINDS.items():
        t = tallies.get((cls, chassis))
        if t is None:
            if cls in classes:
                print(f"{cls} {chassis}: never dealt")
            continue
        assert t.paid + sum(n for w, n in t.why.items() if w[0] != "(") == t.chances
        assert not t.landed or t.chances == len(t.landed), (t.chances, len(t.landed))
        share = f"{100 * t.paid / t.chances:.0f}%" if t.chances else "-"
        print(f"{cls} {chassis} ({how}): {t.paid} of {t.chances}, {share}   "
              f"[{t.fights} fights, attacked in {t.struck} of {t.turns} turns]")
        for why, n in t.why.most_common():
            if n:
                print(f"      {n:4d}  {why}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
