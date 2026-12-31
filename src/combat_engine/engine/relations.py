"""Effects that need two creatures to mean anything.

Grabbed, marked, dominated and hidden are not properties of a creature -- `x
is grabbed` is only half a fact, and storing it on `x` alone is how an engine
ends up unable to answer "grabbed by whom" when the grabber is knocked out.

Flanking and combat advantage are deliberately *not* here. Both are computed
from the board on demand, because too many unrelated things grant them and a
stored flag drifts the moment one of them ends.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from .events import Note, RelationCleared, RelationSet
from .query import immune_to
from .types import Condition, Relation

if TYPE_CHECKING:
    from .ecs import World

#: A relation that also imposes a condition on the creature it is aimed at.
#:
#: **`SWALLOWED_BY` is deliberately NOT here, and the first draft had it
#: mapped to `Condition.REMOVED`.** That was wrong because the five
#: printed swallows in this tree impose three different things: `m412a2`
#: and `m6109a3` remove the victim from play, `m3511a0` stuns it and
#: burns it, and `m2237a2` and `m3932a2` grab and restrain it -- the last
#: two deliberately leaving it able to attack the thing that ate it,
#: which `REMOVED` forbids outright. So the relation records *inside
#: whom* and the card says what that costs. #1489.
IMPLIES: dict[Relation, Condition] = {
    Relation.GRABBED_BY: Condition.GRABBED,
    Relation.MARKED_BY: Condition.MARKED,
    Relation.DOMINATED_BY: Condition.DOMINATED,
}


class Relations:
    """A set of `(kind, source, target)` triples, kept in insertion order.

    **The value slot holds `via`: the ref of the row that laid the
    relation.** It was `None` for as long as this store existed, and a mark
    therefore recorded *who* marked whom and never *which row* did it -- so
    a card keyed on one particular mark paid on any of them. `i531p1` prints
    *"a creature you have marked with your p3323 power"* and could not tell
    the aegis from a fighter's combat challenge. #875.

    Read with `via()` and filtered through `c.marked(via=)`. Empty means
    nobody said, which is every relation laid outside an `Effect` that
    carries a `by`.
    """

    def __init__(self, world: World) -> None:
        self.world = world
        self._live: dict[tuple[Relation, int, int], str] = {}
        #: Goes up each time a relation starts. An effect notes it as it is laid, so one
        #: whose grab was escaped, or whose mark was beaten, is known from one that still
        #: gives what it gave. #2551.
        self.starts = 0
        self.began: dict[tuple[Relation, int, int], int] = {}
        #: `(marker, target)` for a mark that says *"no mark can supersede this one"*.
        self.unbeaten: set[tuple[int, int]] = set()

    def holds(self, kind: Relation, source: int, target: int) -> bool:
        return (kind, source, target) in self._live

    def sources(self, kind: Relation, target: int) -> list[int]:
        return [s for (k, s, t) in self._live if k is kind and t == target]

    def targets(self, kind: Relation, source: int) -> list[int]:
        return [t for (k, s, t) in self._live if k is kind and s == source]

    def pairs(self, kind: Relation) -> list[tuple[int, int]]:
        """Everybody in it, as (source, target)."""
        return [(s, t) for (k, s, t) in self._live if k is kind]

    def anyone(self, kind: Relation, target: int) -> bool:
        return any(k is kind and t == target for (k, s, t) in self._live)

    def via(self, kind: Relation, source: int, target: int) -> str:
        """Which row laid this relation, or `""` if nothing said.

        The reader `c.marked(via=)` is built on, and the answer a card
        naming one particular mark needs. Absent rather than raising for a
        relation that does not hold: "laid by no row" and "not there at
        all" are both honestly empty here, and the caller asking `via`
        has almost always asked `holds` first.
        """
        return self._live.get((kind, source, target), "")

    def set(self, kind: Relation, source: int, target: int, *,
            via: str = "") -> None:
        """Establish the relation.

        A creature can only be marked by one other at a time, so a new mark
        silently displaces the old one rather than stacking with it -- that is
        the printed rule, and it is the only place a relation behaves this
        way.

        **`via` is the ref of the row laying it**, and it is filled for free
        from the `Effect`: `durations._install_state` passes `eff.by`, which
        every `Cast` verb already stamps. So no content site changes and the
        `relations=[(kind, source, target)]` tuple on `Effect` stays three
        wide -- widening it would have moved ten content sites and both
        consumers for a fact the effect was already carrying. #875.

        **A re-lay updates it.** The early return below is "this relation
        already holds", which is right about the relation and wrong about
        its provenance: the same marker marking the same target through a
        *different* row has changed which card the mark answers to, and a
        reader keyed on one power would otherwise go on seeing the first.
        """
        # "You cannot be marked until the end of your next turn" has to stop
        # the relation, not just the condition it mirrors: clearing the
        # count alone would leave the marker holding a mark over somebody
        # who is not marked, and `resolve` reads the relation for its -2.
        cond = IMPLIES.get(kind)
        if cond is not None and immune_to(self.world, target, cond, source):
            self.world.bus.emit(Note(text=f"{target} cannot be {cond.value}"))
            return
        if kind is Relation.MARKED_BY:
            for other in self.sources(kind, target):
                if other != source and (other, target) in self.unbeaten:
                    # "No mark can supersede this one."
                    self.world.bus.emit(Note(text=f"{target} stays marked by {other}"))
                    return
                if other != source:
                    self.clear(kind, other, target, "superseded")
        if self.holds(kind, source, target):
            if via:
                self._live[(kind, source, target)] = via
            return
        self._live[(kind, source, target)] = via
        self.starts += 1
        self.began[(kind, source, target)] = self.starts
        self._apply_condition(kind, target, +1, source)
        self.world.bus.emit(RelationSet(kind_=kind, source=source, target=target))

    def handed_to(self, kind: Relation, source: int, target: int, via: str) -> None:
        """Another row gives it now: the one that laid it is over. #2551."""
        if self.holds(kind, source, target):
            self._live[(kind, source, target)] = via

    def clear(self, kind: Relation, source: int, target: int, why: str = "expired") -> None:
        if not self.holds(kind, source, target):
            return
        del self._live[(kind, source, target)]
        self.began.pop((kind, source, target), None)
        if kind is Relation.MARKED_BY:
            self.unbeaten.discard((source, target))
        self._apply_condition(kind, target, -1, source, why)
        self.world.bus.emit(
            RelationCleared(kind_=kind, source=source, target=target, why=why)
        )

    def clear_source(self, kind: Relation, source: int, why: str = "expired") -> None:
        """Drop every relation of one kind that `source` holds over anybody."""
        for k, src, target in list(self._live):
            if k is kind and src == source:
                self.clear(k, src, target, why)

    def forget(self, eid: int, why: str = "left play") -> None:
        """Drop every relation `eid` is either end of."""
        for kind, source, target in list(self._live):
            if source == eid or target == eid:
                self.clear(kind, source, target, why)

    def _apply_condition(
        self,
        kind: Relation,
        target: int,
        delta: int,
        source: int = 0,
        why: str = "expired",
    ) -> None:
        """Move the condition a relation mirrors, and **say so**.

        This wrote onto `Conditions` in silence, so establishing a grab, a
        mark or a domination emitted `RelationSet` and no
        `ConditionApplied` -- and a row declared the obvious way, watching
        `ConditionApplied` for `Condition.GRABBED`, was armed, read right
        and could never fire. Four content docstrings recorded it as
        unfixable from where they sat. Clearing was silent in the same way,
        which the issue reporting this only noticed half of.

        **Guarded on `add`/`remove`, which is what keeps it single-fire.**
        `durations.apply` calls `relations.set` *before* running its own
        `ConditionApplied` loop, so by the time that loop reaches this
        condition `conds.add` returns False and says nothing. Drop the
        guard and every save-ends grab announces itself twice.

        `duration` is deliberately `""` and not a `When`. A relation has no
        duration -- it lasts until it is cleared -- and twelve listeners in
        the tree carry no condition filter and gate on
        `duration == When.SAVE_ENDS.value` instead. Passing a real `When`
        here would wake all twelve on every mark laid in the game. The
        empty string is not a `When` value, and nothing parses this field
        back into the enum.
        """
        from .components import Conditions
        from .events import ConditionApplied, ConditionEnded

        cond = IMPLIES.get(kind)
        if cond is None:
            return
        conds = self.world.get(target, Conditions)
        if conds is None:
            return
        if delta > 0:
            if conds.add(cond):
                self.world.bus.emit(
                    ConditionApplied(
                        source=source, target=target, condition=cond, duration=""
                    )
                )
        elif conds.remove(cond):
            self.world.bus.emit(
                ConditionEnded(target=target, condition=cond, why=why)
            )
