"""Expected damage of a power, in closed form, by enumerating its own body.

Scoring a character's options means asking "what would this row deal?" a few
thousand times -- every candidate weapon against every row the character knows,
and again for every feat that might change one. Fighting each question out in
simulation costs about a second and still carries half a point of noise, which
is both too slow to answer a page and too vague to rank two weapons that differ
by one point.

So the figure is arithmetic. A power body is ordinary Python and its randomness
comes through exactly three doors -- the attack roll, the damage roll, and the
enhancement. `Ledger` is a `Cast` that holds all three shut: it hands the body a
**dictated** attack result and writes damage expressions into a list instead of
rolling them. One run of the body therefore yields the exact damage of one
outcome, and weighting each outcome by its probability gives an exact mean.

How many outcomes a row has is not known in advance, because a body decides
whether to roll again by looking at what the last roll did. So the paths are
discovered rather than assumed: `expected` runs the body against a prefix of
dictated results, and when the body asks for a roll the prefix does not cover,
that run is discarded and one child run starts per outcome-class of the new
roll. Each child's prefix is one longer, so it terminates. The d20 collapses to
at most three classes -- miss, hit, critical -- so a body rolling three times
costs 27 runs and not 8,000.

Measured: 3.8 ms for the median attacking weapon row, and 599 of a 600-row
sample evaluate. Against simulation the two agree to within sampling error --
6,400 runs of three level-1 rows came in at +0.14, +0.09 and -0.02.

**The rules are read out of the kernel, not out of the book**, because on three
counts the kernel differs and the scorer must score what actually happens:

* `resolve.attack` -- `floor = 20 - crit_range`; a natural at or above the floor
  opens a critical *and* the total must also reach the defence. A natural at the
  floor hits either way; a natural 1 never hits.
* `Cast.damage` -- a critical maxes the dice, then adds the flat bonus and the
  enhancement. Neither of those is maxed, both being flat already.
* `Cast.half_damage` -- `(rolled + bonus) // 2`, floored per roll, and no
  enhancement (#241). The flooring is why this needs a distribution rather than
  a mean: halving the average is not the average of the halves.

* `Cast._high_crit` -- a critical through a **high crit** weapon pays one extra
  `[W]`, *rolled* rather than maxed, and only to a row carrying the weapon
  keyword. This line read "high crit contributes nothing because the kernel
  reads it nowhere (#240)" for the eleven months after #240 closed and made it
  read something, so the scorer under-paid all 18 weapons that print the
  property -- the exact fault #240 was filed about, in the other direction.
  #678.

**Riders are counted now, and were not -- #249.** `Ledger.attack` built an
`AttackResult` without going through `resolve.attack`, so no `Hit` was emitted and
**nothing watching for one fired** -- sneak attack, the fighter's class-feature
mark, item and feat riders -- and it never set `AttackResult.advantage` either, so
the figure did not move between advantage on and off at all. Measured over 500 runs
at level 1, before and after:

    rogue   p7396  advantage off   model  5.70 -> 5.70    sim  5.83
    rogue   p7396  advantage on    model  5.70 -> 14.45   sim 15.24
    fighter p997   advantage off   model  9.53 -> 9.53    sim  9.75

2.67x out on the conditional striker, and 1.05 now. **The two lines that were
already honest did not move**, which is the half of the check that says this is a
fix and not a fudge.

Two things closed it and only the first is obvious. `Ledger.attack` emits the
outcome, so a rider armed by **this power's own body** -- closing over this very
`Cast` -- records into `lines` and stays exact. A rider armed **elsewhere**, a
class feature armed at the top of the fight, has a `Cast` of its own and rolls for
real; those are caught by standing a mean-returning roller in front of `world.rng`
and summing `DamageApplied`.

The rest of the gap was not riders at all. The `Ledger` applied `_mods` alone where
`resolve.attack` applies `attack_penalty`, **combat advantage's +2**, cover,
concealment, long range and a mark -- so it priced away the very bonus a
conditional striker keys off. Both now read one `resolve.situational_attack`,
because two implementations of one rule drift.

**The caller owes this a board kept for measuring.** Emitting a real `Hit` means
riders deal real damage and apply real conditions to the target. Hit points are put
back after every path; marks and conditions are not. `engine/threat.py` is the
caller that gets this right, on a scratch board of copied components.

**Two smaller limits, both in the harness rather than the maths.** A row that
reads `c.trigger` cannot be evaluated standing still -- there is no triggering
event to read -- and comes back as zero; that is 5 of the 14 zeroes in a 600-row
sample and the rest are rows whose own docstrings say they deal no damage.
And `c.absorb` is not recorded, because it moves damage onto the caster off a
trigger, which is neither damage dealt nor evaluable without the trigger.

**Standing damage modifiers are read as `deal_damage` reads them**, through the
same `resolve.damage_ctx` and by `Mods.split`'s stacking: a feat's, an item's, a
stance's. Weakness, resistance and vulnerability are still not here. #1923.

Ongoing damage is also absent: it is applied by a duration on a later turn and
not through a `Cast` at all, so a row whose damage is mostly ongoing scores low
here. That is a real gap in the number, not a bug in the enumeration.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Collection, Sequence
from copy import deepcopy
from dataclasses import replace
from fractions import Fraction
from typing import Any, NamedTuple

from . import settle
from .cast import Cast
from .query import attack_rolls_twice, deals_half, defence
from .resolve import AttackResult, _mods, damage_ctx, situational_attack
from .types import DamageType

#: Damage expressions repeat hard across the tree -- `1d8`, `2d6`, `2d10` -- and
#: convolving one costs more than looking it up.
_CACHE: dict[str | int, dict[int, Fraction]] = {}
_DICE = re.compile(r"\s*(\d*)d(\d+)\s*(?:([+-])\s*(\d+))?\s*$")


#: (kind, dice, bonus, enhancement, was_a_crit, high_crit_dice)
Line = tuple[str, str | int, int | Fraction, int, bool, str | int]


class Way(NamedTuple):
    """One way an attack can go, and what it deals then."""

    odds: float
    hits: int
    misses: int
    dealt: float
    #: The rolls a bonus afterwards made or could have made a hit, each by the share of the
    #: die it saves: above 0 for a miss that was saved, below for one too low. #2526.
    near: tuple[float, ...] = ()
    #: For each hit, how often its roll is a critical: above 0 where it was one, below
    #: where it was an ordinary hit. #2544.
    crits: tuple[float, ...] = ()
    #: The lines each attack roll led to, a roll at a time: what is resisted comes off
    #: every hit and not off the average. `spread` and `burning` read one. #2722.
    blows: tuple[tuple[Line, ...], ...] = ()

    def at(self, live: float, base: float) -> float:
        """How likely this way is where a roll hits `live` of the time, and not `base`.

        A bonus saves the same faces whoever is struck, so a saved miss keeps its odds.
        And a 20 comes up as often against anybody, so a critical does too.
        """
        out = self.odds * ((1 - live) / (1 - base)) ** self.misses
        for often in self.crits or (0.0,) * self.hits:
            out *= (min(1.0, live / often) if often > 0
                    else max(0.0, live + often) / max(0.05, base + often))
        for share in self.near:
            wide = abs(share)
            # A 1 always misses, so against an easy target there is less to save.
            saves = min(wide, max(0.0, 0.95 - live))
            out *= (saves / wide if share > 0
                    else max(0.0, 1 - live - saves) / max(0.05, 1 - base - wide))
        return out


def dist(dice: str | int) -> dict[int, Fraction]:
    """Exact distribution of a damage expression, as value -> probability.

    A flat number and the empty expression are both certain, and both are real:
    a minion's damage is a number with no dice in it.
    """
    got = _CACHE.get(dice)
    if got is not None:
        return got
    if isinstance(dice, int):
        out = {dice: Fraction(1)}
    elif not dice:
        out = {0: Fraction(1)}
    else:
        m = _DICE.match(dice)
        if m is None:
            out = {0: Fraction(1)}
        else:
            n, faces = int(m.group(1) or 1), int(m.group(2))
            flat = int(m.group(4)) * (1 if m.group(3) == "+" else -1) if m.group(3) else 0
            out = {flat: Fraction(1)}
            for _ in range(n):
                nxt: dict[int, Fraction] = {}
                for total, p in out.items():
                    for face in range(1, faces + 1):
                        nxt[total + face] = nxt.get(total + face, Fraction(0)) + p / faces
                out = nxt
    _CACHE[dice] = out
    return out


def mean(dice: str | int) -> Fraction:
    # **`start=Fraction(0)`, and not for the empty case.** `sum` defaults
    # to the *int* `0`, so a checker reads the result as
    # `Fraction | Literal[0]` and the declared `Fraction` is a narrowing
    # it cannot make. The value is identical; the type is now true.
    # `#1278`.
    return sum((v * p for v, p in dist(dice).items()), Fraction(0))


def most(dice: str | int) -> int:
    """Every die on its highest face. What a critical hit deals."""
    return max(dist(dice))


def halved(dice: str | int, bonus: int) -> Fraction:
    """`(rolled + bonus) // 2` in expectation.

    Floored on each roll and not on the average, which is what the kernel does
    and is up to half a point away from halving the mean.
    """
    return sum((p * ((v + bonus) // 2) for v, p in dist(dice).items()),
               Fraction(0))


def faces(need: int, crit_range: int = 0, crits: bool = True,
          twice: bool = False) -> list[tuple[Fraction, bool, bool, int]]:
    """(probability, hit, crit, a face) for one d20, by distinct outcome.

    `need` is the face the die must show for the total to reach the defence.
    Collapsing matters: three classes instead of twenty faces is what keeps a
    three-roll body at 27 runs.

    `crits=False` prices the same row with criticals switched off, which is how
    a caller separates what the crit window is worth from what the row is worth.

    The fourth item is the **lowest face in the class**, kept because a rider
    fired by `Ledger.attack` reads `result.natural` and a collapsed class no
    longer has one face. Lowest rather than an average because it is a real face
    that produces this outcome, where 10.5 is not. It does mean a rider keyed on
    the *parity* of the roll sees one fixed face per class rather than a spread,
    which is a known bias in the figure and not a large population of rows.

    **A miss gives its highest face instead**, the one a bonus added afterwards can
    still save. `expected` tries that one first, and the rest apart if it was. #2101.

    `twice` is two dice and the better one kept, for something standing that says so. Its
    miss is a 1, so that no bonus is thought to save it. #2401.
    """
    floor = 20 - crit_range
    tally: dict[tuple[bool, bool], int] = {}
    lowest: dict[tuple[bool, bool], int] = {}
    for nat in range(1, 21):
        crit = crits and nat >= floor and nat >= need
        hit = nat >= floor or (nat != 1 and nat >= need)
        tally[(hit, crit)] = tally.get((hit, crit), 0) + (2 * nat - 1 if twice else 1)
        if hit:
            lowest.setdefault((hit, crit), nat)
        else:
            lowest[(hit, crit)] = 1 if twice else nat
    return [(Fraction(n, 400 if twice else 20), hit, crit, lowest[(hit, crit)])
            for (hit, crit), n in tally.items()]


class _Rolled(Exception):
    """The body asked for an attack roll the dictated prefix does not cover."""

    def __init__(self, need: int, crit_range: int, twice: bool = False) -> None:
        super().__init__(need)
        self.need, self.crit_range, self.twice = need, crit_range, twice


def _standing(world: Any, me: int, what: str, ctx: dict[str, Any]) -> Fraction:
    """`resolve._split_mods` summed, at its mean and without rolling anything.

    A rolled modifier closes over the rng of the world it was laid in, and on a
    copied board that is the fight being played: reading `Mod.amount` here would
    move its dice. One whose gate cannot be asked on this board is left out.
    """
    from .components import Mods

    held = world.get(me, Mods)
    if held is None:
        return Fraction(0)
    flat = []
    for m in held.items:
        if m.what != what:
            continue
        try:
            if not m.applies(ctx):
                continue
            more = (sum(map(mean, m.dice)) if m.dice
                    else m.roll() if m.roll is not None else 0)
        except Exception:
            continue
        flat.append(replace(m, value=m.value + more, when=None, roll=None))
    return Fraction(sum(Mods(items=flat).split(what, {}).values()))


#: The rows being run just now, the innermost last.
_RUNNING: list[Ledger] = []


class Ledger(Cast):
    """A `Cast` that dictates attack results and records damage unrolled.

    Everything not overridden below still runs for real -- conditions, marks,
    pushes -- against the world it was handed. That is deliberate: a body often
    branches on what it just did, and stubbing those out would take the branch
    away. It does mean the caller's world accumulates the marks of every path
    explored, so hand this a board kept for measuring and not one being played.
    """

    def _setup(self, prefix: list[tuple[bool, bool, int]],
               sums: dict[tuple, tuple[int, int, bool]] | None = None) -> None:
        self._prefix = prefix
        self._sums = {} if sums is None else sums
        #: The lowest face a bonus still saves, when it made a hit of the last miss tried.
        self._saved = 0
        self._at = 0
        #: The kinds of ongoing damage it has laid on its target.
        self.laid_burns: set[DamageType] = set()
        self.lines: list[Line] = []
        #: How many attack rolls had been made when each of them was written down.
        self.after: list[int] = []
        #: Whose damage is written down. None for everybody but itself.
        self.only: Collection[int] | None = None
        #: While a roll is being announced: what it needs, and if two dice are counted.
        self.rolling: Callable[[], tuple[int, int, bool]] | None = None

    def dictated(self, need: Any) -> tuple[bool, bool, int]:
        """The next roll's outcome, or `_Rolled` to have every one of them tried."""
        if self._at >= len(self._prefix):
            raise _Rolled(*need())
        self._at += 1
        return self._prefix[self._at - 1]

    # -- the attack roll, dictated -------------------------------------------

    def _declare(self, who: int, vs: Any) -> Any:
        """Say that an attack is being made, for what answers that and not a hit. #1941."""
        from .events import AttackDeclared

        ev: Any = AttackDeclared(attacker=self.me, target=who, power=self.ref, vs=vs)
        ev.among = tuple(self.targets) or (who,)
        ev.branch = self.branch
        ev.opportunity = self.opportunity
        ev.charge = self.charge
        ev.granted_by = self.granted_by
        ev.granted_via = self.granted_via
        return self.world.bus.emit(ev)

    def attack(self, bonus: int, vs: Any, *, on: int | None = None, keep: str = "",
               **kw: Any) -> AttackResult:
        who = self._who(on)
        if who is None:
            return AttackResult()
        settle.rolls(self.world, self.me, who)
        said = self._declare(who, vs)
        if said.cancelled:
            self.result = AttackResult(target=who, cancelled=True)
            return self.result
        who, vs = said.target, said.vs
        # The same outcomes so far mean the same sum, so it is done once and kept.
        so_far = tuple(self._prefix[:self._at])

        def sums() -> tuple[int, int, bool]:
            if so_far in self._sums:
                return self._sums[so_far]
            ctx = self._ctx(who, vs)
            against = defence(self.world, who, vs, ctx)
            # The situational modifiers belong in the bonus the same way they do
            # at roll time. Reading the declared bonus alone priced a feat
            # granting +1 to hit at exactly nothing -- and then reading `_mods`
            # alone priced **combat advantage's +2** at nothing too, along with
            # cover, the prone penalty and a mark. `situational_attack` is the
            # kernel's own copy of that sum; see its docstring.
            total = bonus + situational_attack(
                self.world, self.me, who, self.ref, ctx,
                ca=bool(ctx["advantage"]), charge=self.charge,
                branch=self.branch, among=tuple(self.targets) or (who,),
            )
            # A row that rolls twice by its own card gets nothing more from another's word.
            twice = not keep and attack_rolls_twice(self.world, self.me, ctx)
            self._sums[so_far] = against, total, twice
            return self._sums[so_far]

        def need() -> tuple[int, int, bool]:
            against, total, twice = sums()
            return against - total, self._crit_range(), twice

        # Rolled twice, it is two rolls to try, and the better or worse one counts. #2085.
        rolls = [self.dictated(need) for _ in range(2 if keep else 1)]
        hit, crit, natural = (min if keep == "worst" else max)(rolls)
        if keep and not hit:
            natural = 1     # two dice are not told apart: no bonus saves this one
        # **Combat advantage has to be on the result, not only in the bonus.**
        # `Ledger.attack` never set it, so a rider reading
        # `ev.result.advantage` -- which is how a conditional striker's extra
        # damage is written -- never fired, and the model did not move at all
        # between advantage on and off. Measured: 5.70 either way against a
        # simulated 5.83 and 15.24. See #249.
        from .query import has_combat_advantage

        self.result = AttackResult(
            hit=hit, critical=crit, target=who, natural=natural,
            rolls=[face for _, _, face in rolls],
            advantage=has_combat_advantage(self.world, self.me, who, self.ref),
        )
        # For a row that asks by how much, or rolls again and needs to know what hits.
        against, total, _ = sums()
        self.result.target_defence, self.result.total = against, natural + total
        rolled = self._at
        self.rolling = need
        try:
            self._say_rolled(who, vs)
        finally:
            self.rolling = None
        for _ in range(3):
            was = self.result.hit
            told = self._announce(who)
            # A reroll that turns a miss into a hit is announced again, as in `resolve`.
            if self.result.hit == was:
                break
            settle.undone(self.world, told)
        # A miss that a bonus made a hit, with no other die rolled: from which face. #2101.
        if (not hit and self.result.hit and not keep and natural > 1
                and rolled == self._at == len(self._prefix)
                and self.result.natural == natural):
            self._saved = max(2, natural - (self.result.total - self.result.target_defence))
        return self.result

    def _say_rolled(self, who: int, vs: Any) -> None:
        """Say what the die showed, for what answers that and not the hit. #2294."""
        from .events import AttackRolled
        from .resolve import settle as judge

        got = self.result
        if got is None:
            return
        ctx = self._ctx(who, vs)
        ev: Any = AttackRolled(
            attacker=self.me, target=who, power=self.ref, vs=vs, natural=got.natural,
            bonus=got.total - got.natural, total=got.total, defence=got.target_defence,
            advantage=got.advantage)
        ev.result, ev.ctx = got, ctx
        ev.among = tuple(self.targets) or (who,)
        ev.branch = self.branch
        ev.opportunity = self.opportunity
        ev.charge = self.charge
        ev.granted_by = self.granted_by
        ev.granted_via = self.granted_via
        was = got.natural, got.total, got.target_defence
        self.world.bus.emit(ev)
        got.target_defence = defence(self.world, who, vs, ctx)
        # Judged again only if somebody changed it: `crits=False` is not in the numbers.
        if was != (got.natural, got.total, got.target_defence):
            judge(got, floor=20 - self._crit_range())

    def _announce(self, who: int) -> Any:
        """Emit the `Hit` or `Miss` so everything watching for one fires.

        The other half of #249. Nothing here went through `resolve.attack`, so
        no outcome event was ever emitted and **every rider hung on a `Hit` was
        silently absent** -- a rogue's extra damage, a fighter's mark, item and
        feat riders. The attributes are the ones `resolve.attack` sets, because
        a row reading `ev.branch` or `ev.among` must not tell the two apart.

        A rider armed by this power's own body closes over *this* `Cast`, so its
        damage arrives in `self.lines` and stays exact. One armed elsewhere --
        a class feature armed at the top of the fight, with a `Cast` of its own
        -- rolls for real, and `expected` catches that separately.
        """
        from .events import Hit, Miss

        # **One read of `self.result`, and it is asserted.** It is
        # `AttackResult | None` and this was read three times -- in the
        # guard and in both arms -- so no narrowing could reach either.
        # The method only runs after a roll, so a `None` here is a caller
        # bug rather than a branch.
        got = self.result
        if got is None:
            raise AssertionError(
                "announce() ran before anything was rolled, so there is "
                "no outcome to announce"
            )
        ev: Any = (
            Hit(attacker=self.me, target=who, power=self.ref,
                critical=got.critical)
            if got.hit
            else Miss(attacker=self.me, target=who, power=self.ref)
        )
        ev.result = got
        ev.among = tuple(self.targets) or (who,)
        ev.branch = self.branch
        ev.opportunity = self.opportunity
        ev.charge = self.charge
        ev.granted_by = self.granted_by
        ev.granted_via = self.granted_via
        return self.world.bus.emit(ev)

    def strike(self, *, plus: int = 0, keep: str = "", **kw: Any) -> AttackResult:
        from .dsl import get

        p = get(self.ref)
        line = p.attack_of(self.branch) if p else None
        if line is None:
            raise ValueError(f"{self.ref} declared no attack line")
        bonus = line.bonus_for(self.world, self.me, self.ref, self.branch)
        return self.attack(bonus + plus, line.vs, keep=keep)

    def _ctx(self, who: int, vs: Any) -> dict[str, Any]:
        """The attack context, with the keys `resolve.attack` puts in it.

        Not optional detail: a modifier gated on `advantage` or on `ranged`
        reads these, and a key that is absent reads as **false** rather than
        raising -- so a thin context prices a real bonus at nothing and looks
        like a working row. The component file calls this shape out by name.
        """
        from .dsl import get
        from .query import has_combat_advantage

        p = get(self.ref)
        return {
            "attacker": self.me,
            "target": who,
            "power": self.ref,
            "defence": vs.value,
            "advantage": has_combat_advantage(self.world, self.me, who, self.ref),
            "opportunity": self.opportunity,
            "charge": self.charge,
            "granted_by": self.granted_by,
            "granted_via": self.granted_via,
            "action_point": False,
            "ranged": (p.reach_of(self.branch).kind == "ranged"
                       if p is not None else False),
            "hand": "main",
        }

    def _crit_range(self) -> int:
        """How wide the crit window is, asked of the kernel and not the card."""
        return _mods(self.world, self.me, "crit_range", {"power": self.ref})

    # -- damage, recorded rather than rolled ---------------------------------

    def _riders(self, who: int, detail: str = "", *, crit: bool = False,
                from_attack: bool = True, dtype: Any = DamageType.UNTYPED,
                dtypes: Any = (), swung: bool = False, **_kw: Any) -> Fraction:
        """What standing modifiers add to this blow, as `deal_damage` adds them."""
        ctx = self._blow_ctx(who, detail, crit=crit, from_attack=from_attack, dtype=dtype,
                             dtypes=dtypes, swung=swung)
        return sum(
            (_standing(self.world, self.me, what, ctx)
             for what, asked in (("damage", from_attack), ("crit_damage", crit))
             if asked), Fraction(0))

    def _halves(self, who: int, detail: str = "", *, from_attack: bool = True,
                **kw: Any) -> bool:
        """Weakened, or a row that says "half damage": `deal_damage`'s own question.
        A weakened creature's swings were worth as much as anybody's."""
        return from_attack and (deals_half(self.world, self.me) or _mods(
            self.world, self.me, "deals_half", self._blow_ctx(who, detail, **kw)) > 0)

    def _blow_ctx(self, who: int, detail: str = "", *, crit: bool = False,
                  from_attack: bool = True, dtype: Any = DamageType.UNTYPED,
                  dtypes: Any = (), swung: bool = False, **_kw: Any) -> dict[str, Any]:
        types = tuple(dict.fromkeys(dtypes)) or tuple(self._typed(dtype))
        return damage_ctx(
            self.world, self.me, who, types, detail or self.ref,
            from_attack=from_attack, opportunity=self.opportunity,
            charge=self.charge, granted_by=self.granted_by,
            granted_via=self.granted_via, crit=crit, branch=self.branch,
            weapon=self._swung_weapon() if swung else "",
            hand=getattr(self, "_swung_hand", "") if swung else "",
        )

    def _dealt(self, who: int, line: Line) -> None:
        """Write a line down, unless it is a price this creature pays itself. #2013.

        In the notes of the row being run. A row tried before it may still be answering its
        hits, as an oil on the blade does, and wrote that in its own, which nobody read.
        """
        into = _RUNNING[-1] if _RUNNING and _RUNNING[-1].me == self.me else self
        if who != into.me if into.only is None else who in into.only:
            into.lines.append(line)
            into.after.append(into._at)
            if into is not self:
                from .events import Note

                # `watch(once=True)` asks the log whether its answer did anything.
                self.world.bus.emit(Note(text=f"{self.ref} answers"))

    def _tell(self, who: int, *, dtype: DamageType = DamageType.UNTYPED,
              dtypes: Sequence[DamageType] = (), from_attack: bool | None = None,
              **_kw: Any) -> None:
        """Somebody's extra damage may be waiting to hear the type of this hit. #2706."""
        from .resolve import Met

        if from_attack is not False and self.result is not None and self.result.hit \
                and self.result.target == who:
            met = self.result.met = self.result.met or Met()
            met.dealt(self.world, who, tuple(dict.fromkeys(dtypes)) or self._typed(dtype))

    def damage(self, dice: str | int = 0, bonus: int = 0, *,
               on: int | None = None, **kw: Any) -> int:
        who = self._who(on)
        if who is None:
            return 0
        # A later part of a hit: the bonuses went on with the first. #2702.
        later = kw.get("hit") is not None
        if not later:
            self._tell(who, **kw)
        extra = Fraction(0) if later else self._riders(who, crit=self.crit, swung=True, **kw)
        plus = 0 if later else self._enhancement() + self._grip(dice)
        keen = 0 if later or not self.crit else self._high_crit_dice()
        if self._halves(who, crit=self.crit, swung=True, **kw):
            whole = Fraction(bonus + plus) + extra
            if self.crit:
                self._dealt(who, ("flat", 0, (most(dice) + whole + mean(keen)) // 2,
                                  0, False, 0))
            elif whole.denominator == 1:
                self._dealt(who, ("half", dice, int(whole), 0, False, 0))
            else:
                self._dealt(who, ("flat", 0, (mean(dice) + whole) / 2, 0, False, 0))
            return int(mean(dice)) + bonus + 1
        if extra:
            self._dealt(who, ("flat", 0, extra, 0, False, 0))
        # **Asked at record time and not in `worth`.** The dice depend on the
        # weapon in hand and the row's keywords, which `worth` is handed none
        # of -- and asking the `Cast` is what keeps one reading of "which
        # dice" rather than two. Only on a critical, because that is the only
        # branch `Cast.damage` adds it on. #678.
        self._dealt(who, ("full", dice, bonus, plus, self.crit, keen))
        # A body writing `if c.damage(...):` is asking whether damage landed,
        # so this has to come back truthy.
        return int(mean(dice)) + bonus + 1

    def half_damage(self, dice: str | int = 0, bonus: int = 0, *,
                    on: int | None = None, **kw: Any) -> int:
        who = self._who(on)
        if who is None:
            return 0
        # Added after the halving, as `deal_damage` does.
        extra = self._riders(who, f"{self.ref} (half)", **kw)
        if self._halves(who, f"{self.ref} (half)", **kw):
            self._dealt(who, ("flat", 0, (halved(dice, int(bonus)) + extra) / 2, 0, False, 0))
            return int(mean(dice)) + bonus
        if extra:
            self._dealt(who, ("flat", 0, extra, 0, False, 0))
        # No high crit: `Cast.half_damage` does not add it, and a halved
        # critical is not a thing the kernel produces anyway.
        self._dealt(who, ("half", dice, bonus, 0, False, 0))
        return int(mean(dice)) + bonus

    def flat(self, amount: int, *, on: int | None = None, **kw: Any) -> int:
        who = self._who(on)
        if who is None:
            return 0
        if kw.get("hit") is None:
            self._tell(who, **kw)
        total = amount + (0 if kw.get("hit") is not None else self._riders(who, **kw))
        self._dealt(who, ("flat", 0, total // 2 if self._halves(who, **kw) else total,
                          0, False, 0))
        return amount

    def ongoing(self, amount: int, *_a: Any, on: int | None = None,
                **kw: Any) -> None:
        """Ongoing damage, priced at its expected number of ticks.

        **This is what `#1138` is**, and the module docstring used to record
        it as a stated absence: *"ongoing damage is applied by a duration on
        a later turn and not through a `Cast` at all, so a row whose damage
        is mostly ongoing scores low here."* It priced **162 rows at 0.0 for
        damage** -- 95 of them monsters, so it was the AI under-valuing its
        own attacks rather than a content curiosity.

        `ONGOING_TICKS` is the whole of the valuation and is derived from
        the printed save. Two things it does **not** read, said here so the
        next reader does not take the figure for more than it is:

        * **a save bonus or penalty.** That is a *particular* target's, and
          `policy/threat.py` asks it, by the kinds of burn noted here. #2051.
        * **resistance and immunity**, which `Cast.ongoing` applies when the
          damage lands. Same reasoning as the dice above: this records what
          the row offers, and `expected` is handed a board to measure
          against rather than a creature to special-case.

        Returns `None` rather than the amount, matching `Cast.ongoing`'s
        `Effect | None` -- no body in the corpus reads it as a number.
        """
        who = self._who(on)
        if who is None:
            return None
        self._dealt(who, ("ongoing", 0, int(amount), 0, False, 0))
        settle.burns(self.world, who, tuple(kw.get("dtypes") or ()) or _a[:1] or (
            kw.get("dtype", DamageType.UNTYPED),))
        if who == self.target:
            self.laid_burns.update(kw.get("dtypes") or _a[:1] or (
                kw.get("dtype", DamageType.UNTYPED),))
        return None

    def hit(self, *, on: int | None = None, half: bool = False,
            also: Sequence[DamageType] = ()) -> int:
        """The header's declared damage, routed through the recorders above."""
        from .dsl import get

        p = get(self.ref)
        d = p.damage_of(self.branch) if p is not None else None
        if d is None:
            raise ValueError(f"{self.ref} declared no damage")
        dice, bonus = self._converted(d), self._bonus_of(d.bonus)
        primary = d.dtype if isinstance(d.dtype, DamageType) else (
            next(iter(d.dtype)) if d.dtype else DamageType.UNTYPED)
        if half:
            return self.half_damage(dice, bonus, on=on, dtype=primary, dtypes=d.dtypes)
        self._second_amount(also)
        return self.damage(dice, bonus, on=on, dtype=primary, dtypes=d.dtypes)


#: How many times ongoing damage is expected to tick, from the printed save
#: and nothing else. `durations.save` is `roll.total + bonus >= 10` on a d20,
#: so an unmodified save succeeds on 10-20 -- **11 of 20**. The damage is
#: taken at the start of the creature's turn and the save is rolled at the
#: end of it, so it always ticks at least once and the count is geometric:
#: `1 / (11/20)` = **20/11**, about 1.82 ticks.
#:
#: **Derived, not chosen.** The repo's rule is to never invent a number the
#: page settles, and the page settles this one: the save chance is printed
#: and the expectation of a geometric variable is arithmetic. A save bonus
#: would move it and is not read here, which is stated in `Ledger.ongoing`.
#:
#: **And no discount for delay**, which is the one judgement in this
#: constant and is deliberate: nothing else in this pricer discounts a later
#: turn, so a factor here would be the only such number in the file and
#: would be invented rather than derived. A tick that lands after the fight
#: ends is worth nothing, which argues for one -- but fights here run 8-10
#: rounds and ongoing is saved out in under two, so the overlap is small.
#: #1138.
ONGOING_TICKS = Fraction(20, 11)


def spread(lines: Sequence[Line]) -> dict[Fraction, Fraction]:
    """What these lines deal together at once, as value -> probability. #2722."""
    out = {Fraction(0): Fraction(1)}
    for kind, dice, bonus, enh, crit, hc in lines:
        if kind == "ongoing":
            continue
        if kind == "half":
            one = [((v + int(bonus)) // 2, p) for v, p in dist(dice).items()]
        elif kind == "flat":
            one = [(bonus, Fraction(1))]
        elif crit:
            one = [(most(dice) + bonus + enh + v, p) for v, p in dist(hc).items()]
        else:
            one = [(v + bonus + enh, p) for v, p in dist(dice).items()]
        nxt: dict[Fraction, Fraction] = {}
        for had, q in out.items():
            for v, p in one:
                nxt[had + v] = nxt.get(had + v, Fraction(0)) + p * q
        out = nxt
    return out


def burning(lines: Sequence[Line]) -> list[float]:
    """The ongoing damage these lines lay, a tick of each."""
    return [float(bonus) for kind, _, bonus, *_ in lines if kind == "ongoing"]


def worth(lines: list[Line],
          ticks: Fraction = ONGOING_TICKS) -> Fraction:
    """Expected damage of one recorded path, exactly."""
    total = Fraction(0)
    for kind, dice, bonus, enh, crit, hc in lines:
        if kind == "half":
            total += halved(dice, int(bonus))
        elif kind == "ongoing":
            total += ticks * bonus
        elif kind == "flat":
            total += bonus
        elif crit:
            # `most` for the power's own dice and `mean` for the high-crit
            # ones, which is not a slip: a critical maximises the dice the
            # row prints and the extra `[W]` is ordinary damage on top of
            # that. Maxing both "would pay a greataxe 12 where the rule pays
            # it an average of 6.5" -- `_high_crit`'s own note. #678.
            total += most(dice) + bonus + enh + mean(hc)
        else:
            total += mean(dice) + bonus + enh
    return total


class _Mean:
    """An `Rng` that returns each expression's mean instead of rolling it.

    The single funnel every damage roll in the kernel goes through is
    `world.rng.roll` (`Cast._roll_damage`), so standing in for it is what makes a
    *foreign* cast's damage deterministic and therefore readable as a mean. Only
    `roll` is replaced; `die` and everything else pass through, because a rider
    that rolls its own d20 should still behave like a die.
    """

    def __init__(self, real: Any, script: Ledger | None = None) -> None:
        self._real, self._script = real, script

    def to_hit(self, need: Any) -> Any:
        """An attack made through another row, on the same script as the row's own."""
        from .rng import Roll

        if self._script is None:
            return self._real.d20()
        hit, _, face = self._script.dictated(need)
        if not hit:
            face = 1        # as with two dice in `Ledger.attack`
        return Roll(expr="1d20", dice=[face], bonus=0)

    def d20(self) -> Any:
        """A second die for an attack just rolled, which some rows throw by themselves.
        Tried like any other roll. Where two dice are in the odds already it shows the
        face that is up, which changes nothing whichever of the two a row keeps."""
        from .rng import Roll

        script = self._script
        need = script.rolling if script is not None else None
        if script is None or need is None:
            return self._real.d20()
        up = script.result
        if need()[2] and up is not None:
            return Roll(expr="1d20", dice=[up.natural], bonus=0)
        return self.to_hit(need)

    def roll(self, expr: str | int) -> Any:
        from .rng import Roll

        if expr == "1d20" and self._script is not None and self._script.rolling is not None:
            return self.d20()
        # Exact: rounded, 5.5 went down as 6 and 4.5 as 4 in every swing a row makes
        # through another. #2342.
        got = mean(expr)
        return Roll(expr=str(expr), bonus=0, dice=[
            int(got) if got.denominator == 1 else got])  # ty: ignore[invalid-argument-type]

    def __getattr__(self, name: str) -> Any:
        return getattr(self._real, name)


def expected(world: Any, me: int, ref: str, target: int, *,
             cap: int = 6, crits: bool = True,
             ticks: Fraction = ONGOING_TICKS,
             burns: set[DamageType] | None = None,
             branch: int = 0,
             paths: list[Way] | None = None,
             again: Callable[[], object] | None = None,
             only: Collection[int] | None = None) -> Fraction:
    """Expected damage `ref` deals to `target`, over every path of its body.

    `ticks` is how many turns ongoing damage lasts; 0 leaves it out. `burns` is
    filled with the kinds of ongoing damage any path leaves. `branch` is which half of
    a "Melee or Ranged" line is used. `paths` is filled with each `Way` it can go.
    `again` is called before each path but the first, to put back anything of the caller's
    that a path used up.
    `only` counts what these creatures take, and nothing else the row does: the total and
    the damage in `paths` alike. The rolls stay as they are, so a flank still helps.

    `cap` bounds how many attack rolls are explored. A body rolling more than
    six times is an area attack over a crowd, where "expected damage on one
    target" is the wrong question rather than an expensive one.

    **Hand this a board kept for measuring.** `Ledger` emits a real `Hit`, so
    riders land real damage and real conditions on `target`. Hit points are put
    back after every path -- otherwise the target bleeds down as the paths are
    explored and the later ones are priced against a weaker creature -- but marks
    and conditions are not, and a creature measured on a played board would be
    damaged by the act of measuring it. `engine/threat.py` is the caller that
    gets this right, on a scratch board.
    """
    from combat_engine.engine.components import Budget, Health, Position, Powers, Shrouds
    from combat_engine.engine.dsl import get, many_at_once
    from combat_engine.engine.events import DamageApplied
    from combat_engine.engine.movement import place

    row = get(ref)
    if row is None or row.body is None:
        raise ValueError(f"{ref} has no body to run")
    body = row.body_of(branch) or row.body
    hurt = world.get(target, Health)

    summed: dict[tuple, tuple[int, int, bool]] = {}

    #: The lines of the last path run, a roll at a time.
    blows: list[tuple[Line, ...]] = []

    def once(prefix: list[tuple[bool, bool, int]]) -> tuple[Fraction | None, Any, int]:
        """One run of the body. Either a value, or the roll it asked for; and `_saved`.

        The two are kept apart from `walk` so that the recording below wraps a
        **leaf only**. Recursing inside it would leave the parent's subscription
        live while its children ran, and each child's rider damage would be
        counted once for itself and again for every ancestor.
        """
        # Damage dealt by anything *other* than this Ledger -- a rider armed by
        # a class feature has a `Cast` of its own and rolls for real, so it never
        # reaches `self.lines`. `DamageApplied` is what actually came off hit
        # points, and the Ledger's own `damage` records rather than calling
        # `deal_damage`, so nothing here is counted twice.
        foreign: list[int] = []
        then: list[int] = []        # how many rolls had been made by then
        sub = world.bus.on(
            DamageApplied,
            # Not what it does to itself: a price paid for hitting is not dealt.
            lambda ev: ((foreign.append(ev.amount), then.append(c._at))
                        if ev.source == me and (
                ev.target != me if only is None else ev.target in only) else None),
        )
        was, world.rng = world.rng, _Mean(world.rng)
        before = hurt.hp if hurt is not None else None
        try:
            c = Ledger(world=world, me=me, ref=ref, target=target,
                       targets=[target], branch=branch)
            c._setup(prefix, summed)
            c.only = only
            world.rng = _Mean(was, c)
            one = settle.begin(world, me, [target] if row.target.count else (),
                               many_at_once(row, branch))
            _RUNNING.append(c)
            try:
                body(c)
                settle.play(one)
            except _Rolled as r:
                return None, r, c._saved
            finally:
                _RUNNING.pop()
                settle.end(world, one)
            # What this Ledger lays it only notes down. One left standing was laid by
            # another power, or by a rider. #2041.
            left = [eff for who in ((target,) if only is None else sorted(only))
                    for eff in world.effects.of(who) if eff.ongoing and eff.id not in live]
            if burns is not None:
                burns.update(c.laid_burns)
                for e in left:
                    burns.update(e.ongoing_types or (e.ongoing[1],))
            if paths is not None:
                told: dict[int, list[Line]] = {}
                for n, line in (*zip(c.after, c.lines, strict=True),
                                *((n, ("flat", 0, got, 0, False, 0))
                                  for n, got in zip(then, foreign, strict=True)),
                                *((c._at, ("ongoing", 0, e.ongoing[0], 0, False, 0))
                                  for e in left)):
                    told.setdefault(n, []).append(line)
                blows[:] = [tuple(told[n]) for n in sorted(told)]
            return (worth(c.lines, ticks) + sum(foreign)
                    + ticks * sum(e.ongoing[0] for e in left)), None, c._saved
        finally:
            world.bus.off(sub)
            world.rng = was
            if hurt is not None and before is not None:
                hurt.hp = before
    stood = {e: at.square for e in (me, target, *(only or ()))
             if (at := world.get(e, Position))}
    live = set(world.effects.live)
    uses = [deepcopy(had) for kind in (Powers, Budget, Shrouds)
            if (had := world.get(me, kind)) is not None]

    def walk(prefix: list[tuple[bool, bool, int]],
             odds: Fraction = Fraction(1), near: tuple[float, ...] = (),
             crit_odds: tuple[float, ...] = ()) -> Fraction:
        # Every path starts from the same board, or one that moved swings at nobody.
        # Not after the last: `threat.stance_gain` wants the stance left standing.
        if prefix:
            for eff in [e for i, e in world.effects.live.items() if i not in live]:
                world.effects.end(eff, "measured")
            for who, square in stood.items():
                if world.need(who, Position).square != square:
                    place(world, who, square)
            # And with its own uses back. A reroll it has once a fight was spent on
            # the first path, and every other path went without. #2129.
            for had in uses:
                if world.get(me, type(had)) != had:
                    world.add(me, deepcopy(had))
            if again is not None:
                again()
                # What it put back was there before, and is not this path's doing.
                live.clear()
                live.update(world.effects.live)
        value, rolled, low = once(prefix)
        dealt = tuple(blows)        # before any other path is run
        rest, share = Fraction(0), Fraction(1)
        if low:
            # Only the misses from `low` up were made hits. The others are tried apart.
            faces_missed = prefix[-1][2]
            far, wide = Fraction(low - 1, faces_missed), (faces_missed - low + 1) / 20
            rest = far * walk([*prefix[:-1], (False, False, low - 1)], odds * far,
                              (*near, -wide), crit_odds)
            share, odds, near = 1 - far, odds * (1 - far), (*near, wide)
        if rolled is None:
            if paths is not None and value:
                hits = sum(hit for hit, _, _ in prefix)
                paths.append(Way(float(odds), hits, len(prefix) - hits - len(near),
                                 float(value), near, crit_odds, dealt))
            return rest + share * (value or 0)
        if len(prefix) >= cap:
            return rest
        ways = faces(rolled.need, rolled.crit_range, crits, rolled.twice)
        often = float(sum(p for p, _, crit, _ in ways if crit))
        return rest + share * sum(
            (p * walk([*prefix, (hit, crit, nat)], odds * p, near,
                      (*crit_odds, often if crit else -often) if hit else crit_odds)
             for p, hit, crit, nat in ways),
            Fraction(0),
        )

    return walk([])
