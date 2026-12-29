"""What a number is made of: each part of a damage or attack roll, and what gave it. #2383.

`Sum` is a number that remembers its parts, so a body writing `c.str_mod + 2`
needs no change. Adding, taking away and halving keep the parts; anything else
gives a plain number, which counts as one "flat" part.

`AttackRolled`, `DamageRolled` and `DamageApplied` carry the list as `made`: an
attribute, not a field, so it is on no replay fixture.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from .types import DamageType

if TYPE_CHECKING:
    from .components import Mod, Mods


@dataclass(frozen=True)
class Share:
    """One part. `ref` is what gave it, "" if nothing did."""

    amount: int
    what: str = "flat"
    ref: str = ""
    dice: str = ""
    faces: tuple[int, ...] = ()
    #: Only when it is another type than the blow.
    dtypes: tuple[DamageType, ...] = ()


class Sum(int):
    shares: tuple[Share, ...]

    def __new__(cls, value: int, shares: Iterable[Share] = ()) -> Sum:
        out = super().__new__(cls, value)
        out.shares = tuple(shares)
        return out

    def __add__(self, other: int) -> Sum:
        if not isinstance(other, int):
            return NotImplemented
        return Sum(int(self) + int(other), self.shares + shares_of(other))

    def __radd__(self, other: int) -> Sum:
        if not isinstance(other, int):
            return NotImplemented
        return Sum(int(other) + int(self), shares_of(other) + self.shares)

    def __sub__(self, other: int) -> Sum:
        if not isinstance(other, int):
            return NotImplemented
        return self + -int(other)

    def __floordiv__(self, other: int) -> int:
        whole = int(self) // other
        if other != 2:
            return whole
        return Sum(whole, (*self.shares, Share(whole - int(self), "half")))


def part(amount: int, what: str, ref: str = "", dice: str = "",
         faces: Iterable[int] = ()) -> int:
    """A number with one part.

    The AI's prices are averages, such as 5.5. A `Sum` is whole, so those stay as they are.
    """
    if not isinstance(amount, int):
        return amount
    return Sum(amount, (Share(int(amount), what, ref, dice, tuple(faces)),))


def shares_of(n: int, ref: str = "") -> tuple[Share, ...]:
    if isinstance(n, Sum):
        return n.shares
    return (Share(int(n), ref=ref),) if n else ()


def settled(shares: Iterable[Share], total: int, rest: str = "changed") -> tuple[Share, ...]:
    """The parts that count, adding up to `total`. What is missing is a part named `rest`."""
    out = [s for s in shares if s.amount]
    if missing := int(total) - sum(s.amount for s in out):
        out.append(Share(missing, rest))
    return tuple(out)


def mod_shares(mods: Mods | None, what: str, ctx: dict[str, Any],
               called: str = "bonus") -> tuple[Share, ...]:
    """The modifiers to `what` that count. **Rolls their dice**, as `Mods.total` does."""
    return shares_from(mods.counted(what, ctx), called) if mods is not None else ()


def shares_from(counted: Iterable[tuple[Mod, int]], called: str) -> tuple[Share, ...]:
    return tuple(
        Share(int(v), called, giver(m.by or m.label), "+".join(m.dice), dtypes=m.dtype)
        for m, v in counted if v)


def giver(label: str) -> str:
    """The ref at the front of a modifier's label, which may have more words after it."""
    from .dsl import get

    ref = label.removeprefix("item:").split(" ")[0]
    short = ref
    while ":" in short:
        if get(short) is not None:
            return short
        short = short.rpartition(":")[0]
    return short if get(short) is not None or ":" not in ref else ref


def answered(ev: Any, amount: int, ref: str) -> None:
    """Somebody changed a roll that was already announced: put it on the event's list."""
    ev.made = (*getattr(ev, "made", ()), Share(amount, "changed", ref))
