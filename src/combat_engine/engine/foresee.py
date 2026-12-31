"""Would this power turn the hit into a miss? #2447.

One way of asking, for every power: its own body is run on a stand-in for `Cast`. The
numbers it lays on the struck creature's defences are counted by the same sums the attack
uses, and nothing reaches the board: nobody is told, nobody moves, nothing is spent.

It stops where the body rolls a die or asks somebody to choose. What was laid before that
still counts. A power that only rolls (again, or for a bonus) has no answer: `None`.
"""

from __future__ import annotations

from contextlib import suppress
from copy import copy
from functools import cache
from typing import TYPE_CHECKING, Any

from .cast import Cast
from .components import Mod, Mods
from .query import defence, team
from .types import DEFENCES, Defense, Team

if TYPE_CHECKING:
    from .ecs import World
    from .events import Event


class _Stop(Exception):
    """A die or a choice: from here on it can't be known."""


class _NoDice:
    def __getattr__(self, name: str) -> Any:
        raise _Stop(name)


class _Quiet:
    """A bus nobody listens to."""

    log: tuple[Any, ...] = ()

    def emit(self, ev: Any) -> Any:
        return ev

    def on(self, *_a: Any, **_kw: Any) -> object:
        return object()

    def off(self, *_a: Any) -> None:
        return None


class _Laid:
    """What the body would lay on somebody, kept here and not on them."""

    def __init__(self, real: Any) -> None:
        self._real = real
        self.mods: list[tuple[int, Mod]] = []

    def apply(self, owner: int, source: int, when: Any, **kw: Any) -> Any:
        from .durations import Effect

        self.mods.extend(kw.get("mods", ()))
        return Effect(id=-1, label=kw.get("label", ""), owner=owner, source=source, when=when,
                      clock=source)

    def pin(self, _hold: Any, who: int, mod: Mod) -> None:
        self.mods.append((who, mod))

    def end(self, *_a: Any, **_kw: Any) -> None:
        return None

    def __getattr__(self, name: str) -> Any:
        return getattr(self._real, name)


class _Look:
    """The board as it is, to read. Dice, tellings and effects are its own."""

    _WRITES = frozenset({"add", "drop", "spawn", "despawn", "damage", "heal", "decide"})

    def __init__(self, real: Any) -> None:
        self._real, self.rng, self.bus = real, _NoDice(), _Quiet()
        self.effects = _Laid(real.effects)

    def __getattr__(self, name: str) -> Any:
        if name in self._WRITES:
            raise _Stop(name)
        return getattr(self._real, name)

    @property
    def kept(self) -> Any:
        """What rows remember for the fight: reading it here could write to it."""
        raise _Stop("kept")


#: `Cast` verbs that may run as they are: they read, or lay what `_Laid` keeps.
_RUNS = frozenset({
    "bonus", "penalty", "cancel", "settle_attack", "hit_becomes", "credit", "feat", "build",
    "adjacent", "adjacent_to", "distance", "within", "allies", "enemies", "can_see", "marked",
    "cursed", "is_", "is_kind", "bloodied", "wielding", "held", "beast", "in_squares", "points",
    "mod", "note", "watch", "latched", "able", "turn_of", "speed_of", "suffering", "height",
    "must_close", "companions", "total",
})
#: Verbs that change something, but never this roll or the defence it was made against.
_BESIDE = frozenset({
    "shift", "move", "teleport", "push", "pull", "slide", "prone", "temp_hp", "heal",
    "grants_advantage", "grant_action", "mark", "latch", "immobilized", "slowed", "dazed",
    "blinded", "weakened", "stunned", "condition", "restore_use", "no_provoke",
})


class _Foreseen(Cast):
    """A `Cast` that only counts. Any verb not named above stops it."""

    def __getattribute__(self, name: str) -> Any:
        if not name.startswith("_") and name not in _RUNS and name not in _Foreseen.__dict__:
            if name in _BESIDE:
                return lambda *_a, **_kw: None
            if callable(getattr(Cast, name, None)):
                raise _Stop(name)
        return super().__getattribute__(name)

    def spend_points(self, n: int, *, who: int | None = None) -> int:
        return n if self.points(of=who) >= n else 0

    def augment_with(self, *costs: int) -> int:
        """The most there are points for: what a yes can come to. #2699."""
        return max((n for n in costs if n <= self.points()), default=0)

    def points(self, *, of: int | None = None) -> int:
        """Read, where `Cast.points` gives a pool to whoever has none."""
        from .components import PowerPoints

        pool = self.world.get(self.me if of is None else of, PowerPoints)
        return pool.points + pool.temporary if pool is not None else 0

    def companion(self, *a: Any, **kw: Any) -> int | None:
        """With no fight on, the struck creature is taken for the companion."""
        return Cast.companion(self, *a, **kw) or self.trigger.target

    def grant_attack(self, who: int, *, on: int | None = None, ref: str = "",
                     **_kw: Any) -> bool:
        """Only for a row that hands over a power which makes no attack."""
        from .dsl import get

        row = get(ref)
        if row is None or row.attack is not None or who != self.me:
            raise _Stop("grant_attack")
        row.body(self)
        return True


def turns(world: World, me: int, ref: str, ev: Event, *, branch: int = 0,
          targets: list[int] | None = None) -> bool | None:
    """Would `ref`, used by `me` now, make this hit miss?

    `None` when it can't be said, or the power does nothing of the sort.
    """
    from .dsl import get
    from .events import AttackRolled, Hit
    from .resolve import _mods, settle

    row, was = get(ref), getattr(ev, "result", None)
    if row is None or not isinstance(ev, AttackRolled | Hit) or was is None or not was.hit:
        return None
    if team(world, ev.attacker) == team(world, me):
        return None
    blow, got = copy(ev), copy(was)
    blow.result = got
    look: Any = _Look(world)
    aim = list(targets or ())
    cast = _Foreseen(world=look, me=me, ref=ref, targets=aim, trigger=blow, branch=branch,
                     target=aim[0] if aim else None)
    with suppress(_Stop):
        row.body_of(branch)(cast)
    if blow.cancelled:
        return True
    told = {**(getattr(ev, "ctx", None) or {"attacker": ev.attacker, "target": ev.target}),
            "blow": got}
    mine = [m for who, m in look.effects.mods
            if who == ev.target and m.what in {d.value for d in DEFENCES}]
    numbers = (got.total, got.target_defence, got.turned) != (
        was.total, was.target_defence, was.turned)
    # A `Hit` is past the defence, so what is laid then is for later attacks only.
    if not numbers and (not mine or isinstance(ev, Hit)):
        return None
    if isinstance(ev, AttackRolled):
        # Read again once the answers are in, as `resolve.attack` does.
        held = world.get(ev.target, Mods)
        if held is None:
            return None
        plain = list(held.items)
        try:
            held.items[:] = [*plain, *mine]
            got.target_defence = defence(world, ev.target, ev.vs, told)
        finally:
            held.items[:] = plain
    settle(got, floor=20 - _mods(world, ev.attacker, "crit_range", told))
    return not got.hit


@cache
def may_turn(ref: str) -> bool:
    """Can this power ever turn a hit into a miss? Asked of its card, with no fight on:
    the same question, on an empty board, against each defence and for a friend too."""
    from .dsl import get
    from .events import AttackRolled, Hit
    from .resolve import AttackResult

    row = get(ref)
    if row is None:
        return False
    world, me, friend, foe = _bare_board()
    for t in row.triggers:
        waits_for = t.event if isinstance(t.event, tuple) else (t.event,)
        for kind in (AttackRolled, Hit):
            if kind not in waits_for:
                continue
            for struck in (me, friend):
                for vs in DEFENCES:
                    ev = _blow(kind, foe, struck, vs, AttackResult(
                        hit=True, natural=10, total=30, target_defence=30, advantage=True))
                    if turns(world, me, ref, ev, branch=t.branch, targets=[foe]) is not None:
                        return True
    return False


def _blow(kind: Any, foe: int, struck: int, vs: Defense, got: Any) -> Any:
    from .events import Hit

    if kind is Hit:
        ev: Any = Hit(attacker=foe, target=struck, power="", critical=False)
    else:
        ev = kind(attacker=foe, target=struck, power="", vs=vs, natural=got.natural, bonus=20,
                  total=got.total, defence=got.target_defence, advantage=got.advantage)
    ev.result, ev.among, ev.ctx, ev.branch = got, (struck,), {
        "attacker": foe, "target": struck, "power": "", "vs": vs}, 0
    return ev


@cache
def _bare_board() -> tuple[Any, int, int, int]:
    """Two friends and a foe side by side, with nothing but plain numbers."""
    from .components import (
        Budget,
        Conditions,
        Defences,
        Defenses,
        Gear,
        Health,
        Ident,
        Movement,
        Position,
        Powers,
        Side,
        Stats,
    )
    from .ecs import World
    from .events import Bus
    from .grid import Grid
    from .movement import place
    from .rng import Rng
    from .types import Ability

    world = World(grid=Grid(5, 5), rng=Rng(0), bus=Bus())
    made: list[int] = []
    for x, side in ((1, Team.PC), (2, Team.PC), (3, Team.ENEMY)):
        eid = world.spawn(
            Ident(ref="dummy"), Position(square=(x, 2)), Side(team=side),
            Stats(level=1, scores=dict.fromkeys(Ability, 18)), Health(max_hp=30),
            Defenses(), Defences(), Conditions(), Movement(speed=6), Mods(), Budget(),
            Powers(), Gear())
        place(world, eid, (x, 2))
        made.append(eid)
    me, friend, foe = made
    return world, me, friend, foe
