"""The board: distance, line of effect, cover, flanking, and area templates.

Square `(x, y)` covers the unit area from `(x, y)` to `(x+1, y+1)`, so its
centre is `(x+0.5, y+0.5)` and its corners are the four integer points
around it. Every geometric question below is asked in that continuous space
and answered back in squares, which is the only way the corner-to-corner
rules come out right.

Diagonals cost one square, so distance is Chebyshev.

**This file is the shape of the board, and it is meant to be the only one.**
Nothing else in the engine measures a distance, enumerates a step, or does
arithmetic on a coordinate -- `distance` and `neighbours` exist so that the
pathfinder, the forced-movement rules and the scorer can all ask instead.

A board of a different shape -- hexes, most obviously -- replaces what is
here and nothing above it. What it would have to answer:

* `distance` and `neighbours`: six steps rather than eight, and no diagonal.
* `spread`, `burst`, `area_burst`: rings, which come out simpler on hexes.
* `line_of_effect` and `cover`: the `_trace` machinery below walks a segment
  through unit squares and is the most square-specific thing here. A hex
  board needs its own, and it is the real work.
* `flanks`: "opposite sides" is *easier* on hexes -- three opposing pairs,
  no corner cases.
* `footprint`: the genuine modelling question rather than a port. A Large
  creature is two squares on a side here; hexes have no such tiling, so what
  Large means has to be decided rather than translated.
* `blast_placements`: a blast is a square block adjacent to the caster. The
  hex equivalent is a cone, which is a different shape and not a port.

What does **not** change is worth saying too. No hand-written power names a
coordinate -- bodies reach the board through `c.within`, `c.area`, `c.push`
and the like, all of which are shape-agnostic -- so the content carries over
untouched. The interface has its own copy of this seam in `web/coords.js`,
which says the same thing about itself.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
from itertools import pairwise, product
from typing import TYPE_CHECKING, Any

from .types import Cover, Size, Team

if TYPE_CHECKING:
    from collections.abc import Iterable

Square = tuple[int, int]
Point = tuple[float, float]

#: All eight steps. Ordered so iteration is deterministic.
STEPS: tuple[Square, ...] = (
    (0, -1), (1, -1), (1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1),
)  # fmt: skip


def linked_spread(
    links: dict[Square, frozenset[Square]],
    squares_: frozenset[Square] | set[Square],
    radius: int = 1,
) -> frozenset[Square]:
    """`spread`, plus wherever a link carries you from what it reaches.

    One hop, which is all the card asks: a pair of squares made adjacent
    "for movement or making melee attacks" are neighbours, not a corridor
    to search. `spread` stays pure and ignorant of the world; the links
    are passed in by the two callers that have them.
    """
    out = spread(squares_, radius)
    if not links:
        return out
    return out | frozenset(
        far for sq in out for far in links.get(sq, ())
    )


def distance(a: Square, b: Square) -> int:
    """Chebyshev: a diagonal step costs the same as a straight one.

    The **only** place the engine measures a distance. Anything that wants to
    know how far apart two squares are calls this rather than doing the
    arithmetic, which is what keeps the shape of the board in one file.
    """
    return max(abs(a[0] - b[0]), abs(a[1] - b[1]))


def neighbours(sq: Square) -> tuple[Square, ...]:
    """The squares one step from this one.

    Eight here, because diagonals are steps. The **only** place the engine
    enumerates a step, so a board with a different number of sides changes
    this and not the pathfinder, the forced-movement rules or anything else
    that walks.
    """
    x, y = sq
    return tuple((x + dx, y + dy) for dx, dy in STEPS)


@lru_cache(maxsize=1 << 14)
def footprint(origin: Square, size: Size) -> frozenset[Square]:
    """The squares a creature of `size` standing at `origin` occupies.

    `origin` is the low corner of the footprint, so a Large creature at
    (3, 3) fills (3,3), (4,3), (3,4) and (4,4).
    """
    n = size.squares
    x, y = origin
    return frozenset((x + dx, y + dy) for dx, dy in product(range(n), range(n)))


def spread(squares: frozenset[Square] | set[Square], radius: int) -> frozenset[Square]:
    """Every square within `radius` of any square in `squares`, inclusive.

    This is how reach works for a creature bigger than one square, and how a
    close burst measures from a body rather than from a point.
    """
    # Remembered for one square only. Two equal sets can list their squares in
    # different orders, so an answer kept for a set would depend on who asked first.
    if len(squares) == 1:
        (only,) = squares
        return _spread_one(only, radius)
    return _spread(squares, radius)


@lru_cache(maxsize=1 << 14)
def _spread_one(square: Square, radius: int) -> frozenset[Square]:
    return _spread((square,), radius)


def _spread(squares: Iterable[Square], radius: int) -> frozenset[Square]:
    out: set[Square] = set()
    for sx, sy in squares:
        for dx in range(-radius, radius + 1):
            for dy in range(-radius, radius + 1):
                out.add((sx + dx, sy + dy))
    return frozenset(out)


def between(a: frozenset[Square] | set[Square], b: frozenset[Square] | set[Square]) -> int:
    """Distance between two footprints: the closest pair of squares.

    A creature that is not on the board is infinitely far off, not an
    error. `min()` over an empty footprint raised `ValueError` from three
    frames below the row that asked, while `Cast.distance` answered 99 to
    the same question -- so the two disagreed, and content had to pre-check
    `squares()` before it dared ask. Found when a shaman row measured to an
    ally that had left the board.
    """
    if not a or not b:
        return 99
    return min(distance(p, q) for p in a for q in b)


# --------------------------------------------------------------------------
# Segment tracing
# --------------------------------------------------------------------------


@lru_cache(maxsize=1 << 15)
def _same(what: Any) -> Any:
    """The first of all equal squares, sides and small sets of squares. The thousands of
    lines below cross the same few of them, and kept a copy each. #2203."""
    return what


@lru_cache(maxsize=1 << 16)
def _trace(p0: Point, p1: Point) -> tuple[frozenset[Square], ...]:
    """`_shape`, where it stands. Both ends are corners of squares, so only the way from one
    to the other gives it its shape. #2601."""
    x, y = int(p0[0]), int(p0[1])
    return tuple([_same(frozenset([(a + x, b + y) for a, b in group]))
                  for group in _shape((0.0, 0.0), (p1[0] - x, p1[1] - y))])


@lru_cache(maxsize=1 << 14)
def _shape(p0: Point, p1: Point) -> list[frozenset[Square]]:
    """What the segment `p0`-`p1` would have to get past, as square groups.

    Cached, because it is pure geometry -- two points in, the same answer
    every time, whatever is standing where. Cover and line of effect between
    them ask for this tens of thousands of times when a board is drawn.

    Collect every parameter where the segment crosses a grid line, then walk
    the midpoints of consecutive pairs. Each midpoint yields one group, and
    the segment is stopped there only if **every** square in that group is an
    obstacle.

    A midpoint inside a square gives a group of one -- pass through it and you
    are through the square. A midpoint sitting on a grid line means the
    segment is running along the line rather than through either side, so the
    group is the two squares that share the line, or the four around a
    lattice point. That is the whole of the corner rule: a line grazing one
    pillar's corner is clear, because the other three squares are open, while
    a line sliding down the seam between two wall squares is not.
    """
    x0, y0 = p0
    x1, y1 = p1
    ts = {0.0, 1.0}
    for start, delta in ((x0, x1 - x0), (y0, y1 - y0)):
        if delta == 0:
            continue
        first, last = sorted((start, start + delta))
        for n in range(int(first) - 1, int(last) + 2):
            t = (n - start) / delta
            if 0.0 < t < 1.0:
                ts.add(t)

    out: list[frozenset[Square]] = []
    for t0, t1 in pairwise(sorted(ts)):
        t = (t0 + t1) / 2
        mx = x0 + (x1 - x0) * t
        my = y0 + (y1 - y0) * t
        xs = _straddle(mx)
        ys = _straddle(my)
        out.append(frozenset((x, y) for x in xs for y in ys))
    return out


def side(a: Square, b: Square) -> tuple[Square, Square]:
    """The side two squares share, as `Grid.edges` names it: the smaller square first."""
    return (a, b) if a < b else (b, a)


def _round(x: int, y: int) -> tuple[Square, Square, Square, Square]:
    """The four squares that meet at a corner of the grid."""
    return (x - 1, y - 1), (x, y - 1), (x - 1, y), (x, y)


def _meeting(x: int, y: int) -> tuple[tuple[Square, Square], ...]:
    """The four sides that end at a corner of the grid."""
    nw, ne, sw, se = _round(x, y)
    return (nw, ne), (nw, sw), (ne, se), (sw, se)


#: A stretch of a line: the squares it touches there, and the sides between those.
Stage = tuple[frozenset[Square], tuple[tuple[Square, Square], ...]]


def _boxed(a: Square, b: Square) -> frozenset[Square]:
    """The squares any line between these two can touch, and some to spare: the box round
    both, out to whole blocks of four, and one more to each side, since a line may run
    along its edge. Blocks, so that many pairs share one box. #2601."""
    (x0, x1), (y0, y1) = sorted((a[0] // 4, b[0] // 4)), sorted((a[1] // 4, b[1] // 4))
    return _box(x0, y0, x1, y1)


@lru_cache(maxsize=1 << 12)
def _box(x0: int, y0: int, x1: int, y1: int) -> frozenset[Square]:
    return frozenset(product(range(4 * x0 - 1, 4 * x1 + 5), range(4 * y0 - 1, 4 * y1 + 5)))


@lru_cache(maxsize=1 << 12)
def _one(squares: frozenset[Square]) -> frozenset[Square]:
    """The first of all equal sets, so that the answers kept below hold on to one of them
    and not to thousands."""
    return squares


def _in_the_way(src: Square, dst: Square, *solid: Iterable[Square]) -> frozenset[Square]:
    """Which of these squares a line between the two could meet, but for its ends."""
    box = _boxed(src, dst)
    out = _one(frozenset().union(*(box.intersection(them) for them in solid)))
    return out - {src, dst} if src in out or dst in out else out


def _lines_near(a: Square, b: Square, lines: frozenset[tuple[Square, Square]],
                ) -> frozenset[tuple[Square, Square]]:
    return _lines_in(_boxed(a, b), lines)


@lru_cache(maxsize=1 << 12)
def _lines_in(box: frozenset[Square], lines: frozenset[tuple[Square, Square]],
              ) -> frozenset[tuple[Square, Square]]:
    return frozenset(pair for pair in lines if pair[0] in box or pair[1] in box)


@lru_cache(maxsize=1 << 16)
def _any_clear(src: Square, dst: Square, solid: frozenset[Square],
               lines: frozenset[tuple[Square, Square]]) -> bool:
    """`Grid.unobstructed`, by what stands near: the same for any board. #2601."""
    return any(_passes(a, b, src, dst, solid, lines)
               for a in _corners(src) for b in _corners(dst))


@lru_cache(maxsize=1 << 16)
def _clearest(src: Square, dst: Square, solid: frozenset[Square],
              lines: frozenset[tuple[Square, Square]]) -> int:
    """How many corners of `dst` the best corner of `src` has a clear line to."""
    best = 0
    for a in _corners(src):
        clear = sum(_passes(a, b, src, dst, solid, lines) for b in _corners(dst))
        if clear == 4:
            return 4
        best = max(best, clear)
    return best


def _ends(area: Iterable[Square]) -> tuple[Square, Square]:
    """The corners of the box round these squares."""
    xs, ys = zip(*area, strict=True)
    return (min(xs), min(ys)), (max(xs), max(ys))


@lru_cache(maxsize=1 << 13)
def _in_sight(body: tuple[Square, ...], radius: int, solid: frozenset[Square],
              lines: frozenset[tuple[Square, Square]], size: Square) -> frozenset[Square]:
    """The squares of a `spread` that some square of the body has a clear line to. The whole
    answer is kept: thinking asks for the same few areas over and over. #2601. Squares off
    the map aren't looked at, and stay in: "within 100" is 40,401 squares."""
    whole = spread(frozenset(body), radius)
    area = {sq for sq in whole if 0 <= sq[0] < size[0] and 0 <= sq[1] < size[1]}
    out: set[Square] = set()
    for x, y in body:
        # Asked as if this square were (0, 0), so that every square shares the same lines.
        walls = frozenset([(a - x, b - y) for a, b in solid])
        sides = frozenset([((a - x, b - y), (c - x, d - y)) for (a, b), (c, d) in lines])
        for sq in area - out:
            to = sq[0] - x, sq[1] - y
            near, pairs = _in_the_way((0, 0), to, walls), _lines_near((0, 0), to, sides)
            if to == (0, 0) or not (near or pairs) or _any_clear((0, 0), to, near, pairs):
                out.add(sq)
    return whole - (area - out)


def _passes(a: Point, b: Point, src: Square, dst: Square, solid: frozenset[Square],
            lines: frozenset[tuple[Square, Square]]) -> bool:
    return not _stopped(_trace(a, b), solid) \
        and not (lines and _walled(a, b, src, dst, solid, lines))


@lru_cache(maxsize=1 << 16)
def _stages(p0: Point, p1: Point) -> tuple[tuple[Stage, ...], frozenset[tuple[Square, Square]]]:
    """`_stage_shape`, where it stands, as `_trace` is. #2601."""
    x, y = int(p0[0]), int(p0[1])

    def there(pairs: Iterable[tuple[Square, Square]]) -> tuple[tuple[Square, Square], ...]:
        return _same(tuple([((a + x, b + y), (c + x, d + y)) for (a, b), (c, d) in pairs]))

    out = tuple([(_same(frozenset([(a + x, b + y) for a, b in near])), there(pairs))
                 for near, pairs in _stage_shape((0.0, 0.0), (p1[0] - x, p1[1] - y))])
    return out, frozenset([pair for _, pairs in out for pair in pairs])


@lru_cache(maxsize=1 << 14)
def _stage_shape(p0: Point, p1: Point) -> tuple[Stage, ...]:
    """The segment from one corner to another, stretch by stretch, and every side it
    comes to. The corners and crossings count as well as what lies between. #2416."""
    (x0, y0), (x1, y1) = p0, p1
    ts = {0.0, 1.0}
    for start, delta in ((x0, x1 - x0), (y0, y1 - y0)):
        if delta:
            first, last = sorted((start, start + delta))
            ts |= {t for n in range(int(first), int(last) + 1)
                   if 0.0 < (t := (n - start) / delta) < 1.0}

    def at(t: float) -> Stage:
        xs, ys = _straddle(x0 + (x1 - x0) * t), _straddle(y0 + (y1 - y0) * t)
        near = frozenset((x, y) for x in xs for y in ys)
        if len(near) == 4:
            return near, _meeting(xs[1], ys[1])
        return near, (side(*near),) if len(near) == 2 else ()

    marks = sorted(ts)
    out = [at(marks[0])]
    for one, two in pairwise(marks):
        out += [at((one + two) / 2), at(two)] if p0 != p1 else []
    return tuple(out)


def _walled(p0: Point, p1: Point, src: Square, dst: Square,
            solid: set[Square] | frozenset[Square],
            lines: frozenset[tuple[Square, Square]]) -> bool:
    """Do walls that stand between squares stop this line from `src` to `dst`? #2416.

    It starts inside `src`, and is followed from square to square. At a corner it may go
    round either way, as it does past one pillar. "A line that runs parallel right along a
    wall isn't blocked", but it doesn't change to the other side of it.
    """
    stages, sides = _stages(p0, p1)
    if side(src, dst) in lines:
        return True     # right between the two: no leaning round the end of it
    if lines.isdisjoint(sides):
        return False
    now = {src}
    for near, pairs in stages:
        now &= near
        if lines.isdisjoint(pairs):
            if now:
                now = set(near)
        else:
            # Two quarters of the way round and no more: a line doesn't turn back.
            for _ in range(2):
                now = now | {sq for a, b in pairs if (a, b) not in lines
                             and (a in now or b in now) for sq in (a, b) if sq not in solid}
        if len(near) < 4:
            now -= solid
    return dst not in now


def _straddle(v: float) -> tuple[int, ...]:
    """The column (or row) a coordinate is in, or both it straddles."""
    n = round(v)
    if abs(v - n) < 1e-9:
        return (int(n) - 1, int(n))
    return (int(v // 1),)


def _stopped(trace: Iterable[frozenset[Square]],
             obstacles: set[Square] | frozenset[Square]) -> bool:
    return any(group <= obstacles for group in trace)


def _corners(sq: Square) -> tuple[Point, Point, Point, Point]:
    x, y = sq
    return ((x, y), (x + 1.0, y), (x, y + 1.0), (x + 1.0, y + 1.0))


# --------------------------------------------------------------------------
# The board
# --------------------------------------------------------------------------


#: What a floor may be made of, for `Grid.material`, `Grid.ground` and
#: `Cast.surface`. Closed, and an unknown word raises there.
#:
#: **Closed for the reason `c.terrain`'s vocabulary is**, and the argument is
#: stronger here: `ground` is `""` on a board nobody dressed, so a gate
#: spelled `"earthen"` against a vocabulary holding `"earth"` is False for as
#: long as the maps stay empty -- which reads exactly like a correct gate, and
#: is the dead-gate shape `#598` measured over 29 calls naming words no square
#: carries.
#:
#: Overlaps `DIFFICULT_LABELS` in four words (`earth`, `stone`, and the two
#: construction spellings) and is deliberately a **separate** set: that one
#: labels rough going, so its entries say a square is *hard to cross* and
#: these say what it is *made of*. A stone floor is ordinary ground.
#: What a square of deep liquid can be made of. Closed, for the reason
#: `SURFACE_WORDS` and `DIFFICULT_LABELS` are closed: a word nothing reads
#: is a gate that never fires, and `c.liquid`'s raise turns a misspelling
#: into a refusal at import rather than a row that quietly never plays.
#:
#: **Deliberately not `SURFACE_WORDS`.** That vocabulary says what a solid
#: floor is *made of* and both maps may describe the same square -- the
#: floor of a pool is still stone. These are the things you would go
#: *through*, which is a different question with a different reader.
LIQUID_WORDS = frozenset({
    "water", "acid", "magma", "mud", "oil", "slime", "sewage",
})

SURFACE_WORDS = frozenset({
    "earth", "earthen construction", "stone", "uneven stone",
    "wood", "metal", "sand", "snow", "ice", "rubble", "water",
})


#: The Strength DC to break down a wooden door, and a barred one. The books print 25
#: for stone or iron.
BREAKS, BARRED = 16, 20


@dataclass(eq=False)
class Door:
    """A door in the way, one or more squares wide. `Grid.hang` makes one. #2300."""

    squares: frozenset[Square]
    shut: bool = False
    stuck: int = 0
    breaks: int = BREAKS
    #: The page gives that number; otherwise it is the book's plain one. Whoever can't
    #: open a door may break it only if this is so: `actions.break_dc`. #2309.
    breaks_printed: bool = False
    #: A bar across it: no lock to pick, so it is lifted or broken.
    barred: bool = False
    #: The side it is no trouble to: they have the key, or stand by the bar.
    keys: Team | None = None
    #: In pieces. It stays in `Grid.doors` as the way through that it now is.
    broken: bool = False
    #: The sides it hangs on, for one on the line between squares. `squares` are then the
    #: ones on both sides of it, and it fills none of them. #2416.
    sides: frozenset[tuple[Square, Square]] = frozenset()
    #: "door" or "portcullis", which is seen and shot through. And the map's own word.
    kind: str = "door"
    what: str = ""
    #: The Thievery DC of one on a line. One that fills squares has it in `Grid.locked`.
    lock: int = 0
    #: Its lock was picked. Some traps let whoever did that through. #2252.
    picked: bool = False


#: What can stand on the line between two squares, and whether it can be seen and shot
#: through. #2416.
LINES: dict[str, bool] = {"wall": False, "fence": True, "railing": True, "door": False,
                          "portcullis": True}
#: Seen and shot over, so plain cover and no more, like the low wall of PHB 281.
LOW = "railing"
#: The ones that open, so `Grid.hang_between` lays them.
HUNG = ("door", "portcullis")


@dataclass(frozen=True)
class Edge:
    """Something on the line between two squares. #2416."""

    kind: str
    #: It can be seen and shot through.
    sees: bool
    #: The map's own word for it, for the card.
    what: str = ""


@dataclass
class Grid:
    """Terrain, plus an index of who is standing where.

    Positions live on the `Position` component; `occupants` is an index the
    movement system keeps in step with it. Geometry needs to ask "what is in
    this square" constantly and scanning every entity to answer would make
    cover and pathing quadratic in creatures.
    """

    width: int
    height: int
    #: Squares that stop movement and block line of effect. Walls, pillars.
    blocking: set[Square] = field(default_factory=set)
    #: Squares that cost an extra square to enter, and what sort of going
    #: they are -- "mud", "rubble", "ice". A bare set could not say, so a
    #: creature that wades through mud but not through rubble had nothing to
    #: test. An empty label means rough ground of no particular kind.
    difficult: dict[Square, str] = field(default_factory=dict)
    #: Blocking squares with a **gap** in them, and what sort -- "door",
    #: "cracked window", "portcullis". `blocking` above is a bare set, so it
    #: records *that* a square blocks and not *why*, which is the gap
    #: `difficult`'s own comment describes having had: a creature that slips
    #: through a door but not through a wall had nothing to test.
    #:
    #: Two elite stat blocks print it -- "can enter and move through a porous
    #: obstacle that would otherwise prevent movement (such as a door or a
    #: cracked window)" -- and `c.phasing` is too wide for them, because it
    #: passes through anything solid. `movement._may_squeeze` is the reader
    #: and `c.squeeze_through` is the permission. #674.
    #:
    #: A square absent from this map is solid, which is every square on every
    #: board today: the reader lands with the model and costs nothing until
    #: something fills it. Same bargain `light` above strikes.
    porous: dict[Square, str] = field(default_factory=dict)
    #: Squares that are a **climbable surface**, and the Athletics DC of the
    #: surface. `movement.climbs` rolls against it and `c.climb_dc` moves it.
    #:
    #: A square absent is not climbable, which is every square on every board
    #: today -- the same bargain `porous` above and `light` strike, and the
    #: reason this costs nothing until a board fills it.
    #:
    #: The number is the surface's own DC with no creature in it: the +5 for
    #: bracing between two surfaces is geometry asked at the moment of the
    #: climb, and `c.climb_dc` is how a row moves the surface itself. See
    #: `CLIMB_DC` for the printed values. #1300.
    climb_dc: dict[Square, int] = field(default_factory=dict)
    #: What stands on the line between two squares, by the side they share. Laid by
    #: `draw` only, which keeps `opaque` in step. #2416.
    edges: dict[tuple[Square, Square], Edge] = field(default_factory=dict)
    #: The sides of those that give the most cover, and of the low ones.
    high: frozenset[tuple[Square, Square]] = frozenset()
    low: frozenset[tuple[Square, Square]] = frozenset()
    #: The ones that can't be seen through.
    opaque: frozenset[tuple[Square, Square]] = frozenset()
    #: Squares held shut by a lock, and the DC to pick it. Opening a lock is
    #: a **standard action adjacent to the lock** by the printed rules, and
    #: `actions._picking` is what offers it; half of `f3447` is a `+4` to
    #: exactly that check and had nothing to be a bonus to.
    #:
    #: Same bargain as `porous` and `light` above, and stated for the same
    #: reason: **a square absent from this map is unlocked, which is every
    #: square on every board today.** The action lands with the model and
    #: costs nothing until something fills it, so the honest reading of
    #: `audit.py` reporting the action unreachable is "no board has a lock
    #: yet", not "the rule does not work". #786 says that caveat out loud
    #: and #779 is the same shape.
    #:
    #: What a square *does* once unlocked is terrain's business, not this
    #: map's: picking the lock removes the entry here and leaves `blocking`
    #: and `porous` alone. Giving a door a DC, and opening it, is the second
    #: half #786 scopes out.
    locked: dict[Square, int] = field(default_factory=dict)
    #: The doors, shut and open. `hang` lays one and `swing` moves it; a shut one's
    #: squares are in `blocking` and `porous` as well, and in `locked` if it is
    #: locked. Empty on a board nobody has hung one on. #2300.
    doors: list[Door] = field(default_factory=list)
    #: How well lit a square is, where it is not bright. Absent means
    #: `Light.BRIGHT`, which is the whole board until something darkens it --
    #: so the map is empty on every board that never mentions light, and the
    #: attack path's new light term reads nothing. That is deliberate: the
    #: reader lands with the model, and costs nothing until a row fills it.
    #:
    #: Same shape as `difficult` above and read the same way. A dict rather
    #: than two sets because the levels have an order and
    #: `query.light_concealment` compares them.
    light: dict[Square, str] = field(default_factory=dict)
    #: What the floor of a square is **made of**, where it differs from
    #: `ground` below -- "stone", "earth", "wood", "metal". Absent means
    #: the board's `ground`.
    #:
    #: Deliberately **not** `difficult` with a label. That map records
    #: rough *going* and is written only by `c.zone(difficult=)`, so a
    #: plain stone floor carries no entry there: a gate keyed on it would
    #: be False on every board and True only where some other row happened
    #: to lay a difficult patch and name it the same word. That is the
    #: dead-gate shape `#598` measured over 29 calls, and `f3719`'s own
    #: note had spotted the trap before this field existed.
    #:
    #: A material is independent of whether the square is hard going, and
    #: of whether it blocks: a stone wall and a stone floor are the same
    #: stuff.
    material: dict[Square, str] = field(default_factory=dict)
    #: Squares that are **deep liquid** -- a surface you would go through
    #: rather than stand on -- and what sort, from `LIQUID_WORDS`.
    #:
    #: Absent means solid ground, which is every square on every board
    #: until something fills it: the same bargain `porous`, `climb_dc`,
    #: `locked` and `light` strike, and the reason the reader in
    #: `World.crossing` costs nothing today.
    #:
    #: **A dict and not a set**, because two rows need the kind rather
    #: than the fact. `i3199p2` freezes a body of *water* and must not
    #: freeze a pool of acid, and `i3110x1` prints *"any adverse effect of
    #: that terrain, such as the damage from acid or magma, still affects
    #: the mount normally"* -- so what the liquid is survives a permission
    #: to walk on it.
    #:
    #: **Not a `difficult` label, which is the one decision here worth
    #: defending.** `i3110x1` grants *"ignores the effect of difficult
    #: terrain"* AND *"can cross liquid surfaces as if they were solid
    #: ground"* in the same breath. As a label the second clause would be
    #: waived by the first, the two printed sentences would collapse into
    #: one, and no arm could tell a row that wrote both from a row that
    #: wrote either. `shallow water` is a `difficult` label and stays one:
    #: wading is rough going, and this map is the water you do not stand
    #: in. #1449.
    liquid: dict[Square, str] = field(default_factory=dict)
    #: What the floor is made of everywhere `material` does not say -- one
    #: word for the whole board, because "an earthen or stone surface" is a
    #: property of the *place* far more often than of a square.
    #:
    #: `""` means unrecorded rather than any particular stuff, so a gate
    #: asking "is this stone" is **False** on a board that never said. Same
    #: bargain `porous`, `climb_dc` and `locked` above strike, and stated
    #: for the same reason: the reader lands with the model and costs
    #: nothing until something fills it. `content.terrain.dress` fills it
    #: for a dressed board.
    ground: str = ""
    occupants: dict[Square, int] = field(default_factory=dict)
    #: Whoever else is standing in an occupied square, in the order they came.
    #: On a prone ally or a helpless enemy, say. The first of them takes the
    #: square over when its occupant goes. See `bodies`. #1858.
    sharing: dict[Square, list[int]] = field(default_factory=dict)
    #: Where the floor of a square is, in squares above or below the board's
    #: own level. Absent means 0, which is everywhere until something digs.
    #: Read by `engine/falling.py` and by nothing else: stepping into a
    #: square whose floor is lower than the one you left is a fall.
    elevation: dict[Square, int] = field(default_factory=dict)
    #: A slope or stairs: one walks between it and a square one higher or lower. #2360.
    slopes: set[Square] = field(default_factory=set)
    #: The Athletics number to get up onto a high square, or out of a hole beside it.
    #: 0 is a ladder. A square without one is `CLIMB_DC["rough"]`. #2200.
    climbs: dict[Square, int] = field(default_factory=dict)
    #: The damage for landing here, where the page prints its own. `"0"` is none.
    landings: dict[Square, str] = field(default_factory=dict)
    #: Squares something has laid a floor over. Crossed as ordinary ground
    #: whatever is underneath -- a hole, rough going, a drop -- which is the
    #: one sentence a bridge prints. It is an overlay rather than an edit of
    #: the three maps below it, so the ground comes back when it is lifted.
    bridged: set[Square] = field(default_factory=set)
    #: Pairs of squares a power has made one step apart, each direction
    #: recorded separately. **Movement only**: `movement.reachable` is the
    #: only reader, so nothing measures a reach or an area through one.
    links: dict[Square, frozenset[Square]] = field(default_factory=dict)
    #: Where `dsl.aim_points` remembers the squares an area may be centred
    #: on. Measured on six area rows: 1,615 calls, **11 distinct answers**,
    #: and each call drives about 200 `line_of_effect` calls -- 331,927
    #: across those six, of which 329,873 were repeats.
    #:
    #: **Keyed on its own inputs rather than on a version counter**, which
    #: is what makes it safe: `blocking` above is a bare `set` that `c.wall`
    #: and the zone writers mutate in place, so a counter would have to be
    #: bumped at every write site and a missed one would let rows aim
    #: *through a wall* while every timing still looked green. A key holding
    #: the blocking set itself cannot go stale -- a mutation simply misses.
    #:
    #: Per-`Grid` and not global, so it dies with the board. `audit.py`
    #: builds a fresh `World` per row and "shares nothing with any other",
    #: and a cache outliving one board is the sweep flake that rule exists
    #: to prevent.
    aims: dict[object, tuple[Square, ...]] = field(
        default_factory=dict, compare=False, repr=False)

    def hang(self, squares: Iterable[Square], *, shut: bool = True, locked: int = 0,
             stuck: int = 0, breaks: int = 0, barred: bool = False,
             keys: Team | None = None) -> Door:
        """Put a door on these squares, which open and shut as one. #2300.

        `locked` is the Thievery DC, `stuck` the Strength DC to get it moving and
        `breaks` the Strength DC to break it down while it is locked or barred, the
        printed one if not said. `keys` is the side that opens it all the same.
        """
        door = Door(frozenset(squares), stuck=stuck, barred=barred, keys=keys,
                    breaks=breaks or (BARRED if barred else BREAKS),
                    breaks_printed=breaks > 0)
        self.doors.append(door)
        if shut:
            self.swing(door, shut=True)
            if locked:
                self.locked.update(dict.fromkeys(door.squares, locked))
        return door

    def hang_between(self, sides: Iterable[tuple[Square, Square]], *, kind: str = "door",
                     what: str = "", shut: bool = True, locked: int = 0, stuck: int = 0,
                     breaks: int = 0, barred: bool = False, keys: Team | None = None) -> Door:
        """Hang a door or a portcullis on the line between squares. The words are those of
        `hang`. #2416."""
        if kind not in HUNG:
            raise ValueError(f"{kind!r} is not one of {', '.join(HUNG)}")
        pairs = frozenset(side(a, b) for a, b in sides)
        for a, b in pairs:
            if abs(a[0] - b[0]) + abs(a[1] - b[1]) != 1:
                raise ValueError(f"{a} and {b} don't share a side")
            if (a, b) in self.edges or any((a, b) in d.sides for d in self.doors):
                raise ValueError(f"there is something between {a} and {b} already")
        door = Door(frozenset(sq for pair in pairs for sq in pair), stuck=stuck, barred=barred,
                    keys=keys, breaks=breaks or (BARRED if barred else BREAKS),
                    breaks_printed=breaks > 0, sides=pairs, kind=kind, what=what)
        self.doors.append(door)
        if shut:
            self.swing(door, shut=True)
            door.lock = locked
        return door

    def lock_on(self, door: Door) -> int:
        """The Thievery DC of what holds it, 0 for no lock."""
        if door.sides:
            return door.lock
        return max((self.locked.get(sq, 0) for sq in door.squares), default=0)

    def unlock(self, door: Door) -> None:
        """Take its lock away, as a lockpick does. It stays shut."""
        door.picked = True
        door.lock = 0
        if not door.sides:
            for sq in door.squares:
                self.locked.pop(sq, None)

    def swing(self, door: Door, *, shut: bool) -> None:
        """Open or shut it. The caller has settled whether that may be done."""
        door.shut = shut
        if door.sides:
            for a, b in door.sides:
                if shut:
                    self._put(a, b, door.kind, door.what)
                else:
                    self.edges.pop((a, b), None)
            self.aims.clear()
            if not shut:
                self.opaque -= door.sides
                self.high -= door.sides
                door.stuck, door.barred, door.lock = 0, False, 0
            return
        if shut:
            self.blocking |= door.squares
            self.porous.update(dict.fromkeys(door.squares, "door"))
            return
        door.stuck, door.barred = 0, False
        self.blocking -= door.squares
        for sq in door.squares:
            self.porous.pop(sq, None)
            self.locked.pop(sq, None)

    def door_at(self, sq: Square, between: tuple[Square, Square] | None = None) -> Door | None:
        """The door that fills this square, or the one that hangs on that side."""
        return next((d for d in self.doors if (
            between in d.sides if between else sq in d.squares and not d.sides)), None)

    def floor(self, sq: Square) -> int:
        if sq in self.bridged:
            return 0
        return self.elevation.get(sq, 0)

    def draw(self, a: Square, b: Square, kind: str, what: str = "") -> None:
        """Put a wall or a fence on the line between two squares that share a side."""
        if kind not in LINES or kind in HUNG:
            raise ValueError(f"{kind!r} is not a wall or a fence")
        self._put(a, b, kind, what)

    def _put(self, a: Square, b: Square, kind: str, what: str) -> None:
        if abs(a[0] - b[0]) + abs(a[1] - b[1]) != 1:
            raise ValueError(f"{a} and {b} don't share a side")
        pair = side(a, b)
        if pair in self.edges:
            raise ValueError(f"there is a {self.edges[pair].kind} between {a} and {b} already")
        self.edges[pair] = Edge(kind, LINES[kind], what)
        if kind == LOW:
            self.low |= {pair}
        else:
            self.high |= {pair}
        self.aims.clear()
        if not LINES[kind]:
            self.opaque |= {pair}

    def split(self, body: Iterable[Square]) -> bool:
        """Does a wall or a fence run through the middle of this space?"""
        body = frozenset(body)
        return len(body) > 1 and any(a in body and b in body for a, b in self.edges)

    def fenced(self, here: Iterable[Square], dx: int, dy: int) -> bool:
        """Is there a wall or a fence in the way of one step that way? Past the end of one
        there is no going diagonally either."""
        for x, y in here:
            if dx and dy:
                pairs = _meeting(x + (dx > 0), y + (dy > 0))
            else:
                pairs = (side((x, y), (x + dx, y + dy)),)
            if any(pair in self.edges for pair in pairs):
                return True
        return False

    def gaps(self, here: Iterable[Square], dx: int, dy: int) -> list[str]:
        """What stands in the way of a straight step, as `porous` names it: "door",
        "portcullis", or "" for what has no gap in it."""
        found = [self.edges.get(side((x, y), (x + dx, y + dy))) for x, y in here]
        return [it.kind if it.kind in HUNG else "" for it in found if it]

    def by_a_wall(self, body: Iterable[Square]) -> bool:
        """Is this next to a wall, one that fills a square or one on a line?"""
        body = frozenset(body)
        return any(sq in self.blocking for sq in spread(body, 1) - body) or any(
            a in body or b in body for a, b in self.opaque)

    def _sees(self, body: Iterable[Square], sq: Square) -> bool:
        return any(self.line_of_effect(one, sq) for one in body)

    def stand(self, squares_: Iterable[Square]) -> int:
        """The floor a body stands on: the highest of those under it. *"A creature that is
        only partly over the edge doesn't fall."* #2360."""
        if not self.elevation:
            return 0
        return max((self.floor(sq) for sq in squares_), default=0)

    def around(self, squares_: frozenset[Square] | set[Square], radius: int) -> frozenset[Square]:
        """`spread`, by the rule for height: count the squares as if both were level, then
        the difference in height, and the larger is the distance. #2360."""
        out = spread(squares_, radius)
        if self.opaque and out:
            # "Blocking terrain blocks an aura", and a sword. #2416.
            low, top = _ends(out)
            solid = _one(_boxed(low, top).intersection(self.blocking))
            lines = _lines_near(low, top, self.opaque)
            if solid or lines:
                out = _in_sight(tuple(sorted(squares_)), radius, solid, lines,
                                (self.width, self.height))
        if not self.elevation or not squares_:
            return out
        level = self.stand(squares_)
        return frozenset(sq for sq in out if abs(self.floor(sq) - level) <= radius)

    def apart(self, a: frozenset[Square] | set[Square],
              b: frozenset[Square] | set[Square]) -> int:
        """`between`, by the same rule. #2360."""
        flat = between(a, b)
        if flat == 1 and self.opaque and not any(self._sees(a, sq) for sq in b):
            flat = 2        # "count around solid obstacles". #2416.
        if not self.elevation or not a or not b:
            return flat
        return max(flat, abs(self.stand(a) - self.stand(b)))

    def inside(self, sq: Square) -> bool:
        return 0 <= sq[0] < self.width and 0 <= sq[1] < self.height

    def passable(self, sq: Square) -> bool:
        return self.inside(sq) and (sq in self.bridged or sq not in self.blocking)

    def occupant(self, sq: Square) -> int | None:
        return self.occupants.get(sq)

    def bodies(self, sq: Square) -> list[int]:
        """Everybody standing here. `occupant` names only the first."""
        first = self.occupants.get(sq)
        return [] if first is None else [first, *self.sharing.get(sq, ())]

    def place(self, eid: int, squares: frozenset[Square]) -> bool:
        """Index a creature's squares. **Never overwrites somebody else.**

        The index holds one occupant per square, and `lift` only deletes
        squares mapping to the entity being lifted. So overwriting did not
        replace the old occupant, it *unindexed* it: `squares_of` went empty
        while `Position` still named the square, and cover, blocking and
        occupancy all read the wrong answer until that creature next moved.

        A creature that *moved* into somebody's square goes through `share`,
        which also remembers it. A flyer directly above somebody is not in the
        square at all, and stays out of the index until it settles.

        **Returns whether every square was taken.** Refusing silently is
        right for the sharers, who expect it, and wrong for a caller that
        does not -- and there was no way to tell the two apart, so a
        character spawned onto an occupied square came out `Position`-
        present and index-absent with nothing said. The sharers ignore the
        result; the setup path checks it.
        """
        taken = True
        for sq in squares:
            if self.occupants.get(sq, eid) == eid:
                self.occupants[sq] = eid
            else:
                taken = False
        return taken

    def share(self, eid: int, squares: frozenset[Square]) -> None:
        """`place`, for a creature whose move may end on somebody.

        Where the square is taken it waits in `sharing`, and `lift` hands it
        over when the first one goes. Not folded into `place`: a board that is
        set up with two creatures on a square is a mistake, not a rule.
        """
        self.place(eid, squares)
        for sq in squares:
            if self.occupants.get(sq) != eid:
                line = self.sharing.setdefault(sq, [])
                if eid not in line:
                    line.append(eid)

    def lift(self, eid: int) -> None:
        for sq in [s for s, who in self.occupants.items() if who == eid]:
            del self.occupants[sq]
        for sq, line in list(self.sharing.items()):
            if eid in line:
                line.remove(eid)
            if line and sq not in self.occupants:
                self.occupants[sq] = line.pop(0)
            if not line:
                del self.sharing[sq]

    def squares_of(self, eid: int) -> frozenset[Square]:
        return frozenset(
            [s for s, who in self.occupants.items() if who == eid]
            + [s for s, line in self.sharing.items() if eid in line])

    # -- line of effect ----------------------------------------------------

    def unobstructed(
        self, src: Square, dst: Square, obstacles: frozenset[Square] | set[Square],
        lines: frozenset[tuple[Square, Square]] = frozenset(),
    ) -> bool:
        """At least one corner-to-corner line from `src` to `dst` misses them all.

        The geometry `line_of_effect` has always used, with the obstacle
        set handed in rather than read off `self.blocking`. Pulled out
        because a second caller wants the same question asked of
        **different** obstacles: `query.can_hear` implements `i3470p1`'s
        printed *"or through it"* against a silencing zone's squares, and
        it must not consult `blocking` -- walls do not stop sound, which
        is the whole reason that reader is not a line-of-effect test.

        Permissive on purpose, and that is what makes it the right shape
        for sound: **any** clear line is enough, so an obstacle blocks
        only when it stands between the two on every path. A silence zone
        that sound can route around therefore does not silence, which
        agrees with `can_hear`'s own "sound goes round corners" rather
        than contradicting it.

        The endpoints are excluded, as they always were -- a creature
        standing in an obstructed square can still be reached from it.

        `lines` are the walls between squares to count, none unless told: sound asks this
        as well. #2416.
        """
        if src == dst:
            return True
        solid = _in_the_way(src, dst, obstacles)
        near = _lines_near(src, dst, lines) if lines else lines
        return not (solid or near) or _any_clear(src, dst, solid, near)

    def line_of_effect(self, src: Square, dst: Square) -> bool:
        """True when at least one corner-to-corner line is unobstructed.

        Creatures never block line of effect in 4e -- they grant cover
        instead -- so only terrain is consulted here.
        """
        return self.unobstructed(src, dst, self.blocking, self.opaque)

    def cover(
        self,
        src: Square,
        dst: Square,
        *,
        blockers: set[Square] = frozenset(),
        melee: bool = False,
    ) -> Cover:
        """Cover the target at `dst` has from an attacker at `src`.

        Pick the corner of the attacker's square that traces the most clear
        lines to the target's four corners. No line blocked is no cover, one or
        two is cover, and three or four is superior cover. #2320.

        A wall gives no superior cover from `melee`: only a grate or an arrow slit does.
        A fence between the two is such a grate, and a railing is a low wall. #2416.
        """
        if src == dst:
            return Cover.NONE
        obstacles = _in_the_way(src, dst, self.blocking, blockers)
        high = _lines_near(src, dst, self.high) if self.high else self.high
        low = _lines_near(src, dst, self.low) if self.low else self.low
        if not (obstacles or high or low):
            return Cover.NONE
        best = _clearest(src, dst, obstacles, high)
        if best == 4:
            return Cover.NONE if not low or _clearest(src, dst, obstacles, high | low) == 4 \
                else Cover.PARTIAL
        if best == 0 or (best == 1 and not melee):
            return Cover.SUPERIOR
        return Cover.PARTIAL

    # -- flanking ----------------------------------------------------------

    def flanks(self, a: Square, b: Square, target: frozenset[Square]) -> bool:
        """Do squares `a` and `b` flank a creature occupying `target`?

        Both must be adjacent to it, and the line between their centres must
        enter and leave the creature's space through opposite sides or
        opposite corners. Clipping the segment against the target's bounding
        rectangle gives those two crossing points directly, so this holds for
        a Large creature as written rather than only for a Medium one.
        """
        near = self.around(target, 1)
        if a not in near or b not in near:
            return False
        xs = [s[0] for s in target]
        ys = [s[1] for s in target]
        rect = (min(xs), min(ys), max(xs) + 1.0, max(ys) + 1.0)
        hit = _clip((a[0] + 0.5, a[1] + 0.5), (b[0] + 0.5, b[1] + 0.5), rect)
        if hit is None:
            return False
        enter, leave = hit
        out = _side(leave, rect)
        return out is not None and _opposite(enter, rect) == out


Rect = tuple[float, float, float, float]


def _clip(p0: Point, p1: Point, rect: Rect) -> tuple[Point, Point] | None:
    """Liang-Barsky. Returns where the segment enters and leaves `rect`."""
    x0, y0 = p0
    dx, dy = p1[0] - x0, p1[1] - y0
    lo, hi = 0.0, 1.0
    for p, q in ((-dx, x0 - rect[0]), (dx, rect[2] - x0), (-dy, y0 - rect[1]), (dy, rect[3] - y0)):
        if p == 0:
            if q < 0:
                return None
            continue
        t = q / p
        if p < 0:
            lo = max(lo, t)
        else:
            hi = min(hi, t)
    if lo > hi:
        return None
    return (x0 + dx * lo, y0 + dy * lo), (x0 + dx * hi, y0 + dy * hi)


def _side(p: Point, rect: Rect) -> str | None:
    """Which edge of `rect` the point lies on. A corner names both edges."""
    x, y = p
    x0, y0, x1, y1 = rect
    parts = []
    if abs(x - x0) < 1e-9:
        parts.append("w")
    if abs(x - x1) < 1e-9:
        parts.append("e")
    if abs(y - y0) < 1e-9:
        parts.append("s")
    if abs(y - y1) < 1e-9:
        parts.append("n")
    return "".join(parts) or None


_FLIP = {"w": "e", "e": "w", "n": "s", "s": "n"}


def _opposite(p: Point, rect: Rect) -> str | None:
    s = _side(p, rect)
    if s is None:
        return None
    return "".join(_FLIP[c] for c in s)


# --------------------------------------------------------------------------
# Templates
# --------------------------------------------------------------------------


def burst(centre: frozenset[Square] | set[Square], radius: int) -> frozenset[Square]:
    """A close burst: every square within `radius` of the origin's space."""
    return spread(centre, radius)


def area_burst(centre: Square, radius: int) -> frozenset[Square]:
    """An area burst, which originates from a point rather than a creature."""
    return spread({centre}, radius)


def blast_placements(
    origin: frozenset[Square] | set[Square], size: int
) -> dict[Square, frozenset[Square]]:
    """Every way a close blast `size` can be laid down, keyed by its centre.

    A close blast is a `size`x`size` block that touches the caster's space
    without covering any of it. Enumerating the placements directly, rather
    than picking one of eight compass directions, is both the printed rule
    and the thing that makes aiming easy: **the key is the square you point
    at**, so a player clicks a square and the interface has the area.

    For a Medium caster and a blast 3 the keys come out as exactly the ring
    of squares two away -- which is the shape worth knowing, and it falls out
    of the general rule rather than being special-cased. Even sizes have no
    true centre square, so the key is the lower-left of the middle four; it
    is still one square per placement, which is all a caller needs.
    """
    xs = [s[0] for s in origin]
    ys = [s[1] for s in origin]
    reach = spread(origin, 1)
    off = (size - 1) // 2
    out: dict[Square, frozenset[Square]] = {}
    for x0 in range(min(xs) - size, max(xs) + 2):
        for y0 in range(min(ys) - size, max(ys) + 2):
            area = frozenset(
                (x0 + dx, y0 + dy) for dx, dy in product(range(size), range(size))
            )
            if area & set(origin):
                continue  # a blast never covers the creature it comes from
            if not (area & reach):
                continue  # and it has to touch it
            out[(x0 + off, y0 + off)] = area
    return out


def blast(origin: frozenset[Square] | set[Square], size: int, aim: Square) -> frozenset[Square]:
    """The close blast `size` aimed at `aim`, or the nearest legal placement."""
    places = blast_placements(origin, size)
    if not places:
        return frozenset()
    if aim in places:
        return places[aim]
    nearest = min(places, key=lambda c: (distance(c, aim), c))
    return places[nearest]


#: The printed Climb table -- PHB p183, *Athletics (Strength)*, all four
#: named surfaces.
#:
#: Read off the page with `pypdf` rather than quoted from an issue, which is
#: this repo's rule about rules tables and was worth following here: the
#: compendium's own `skill_use` row for athletics/climb carries the entire
#: rest of the entry -- the action, both failure bands, the +5 brace -- and
#: for the DC says only *"See the Climb table"*. The table is not imported.
#:
#: The two `+5` rows of the printed table are **modifiers, not surfaces**
#: ("Slippery surface +5", "Unusually smooth surface +5"), so they are
#: `CLIMB_HARDER` below rather than entries here. Conflating them would put
#: a DC of 5 on a surface the page gives no base DC to at all.
CLIMB_DC: dict[str, int] = {
    "ladder": 0,
    "rope": 10,
    "uneven": 15,
    "rough": 20,
}

#: What a slippery or unusually smooth surface adds, from the same table.
#: Printed as `+5` each, and the page does not say they do not stack.
CLIMB_HARDER = 5

#: What bracing between two surfaces is worth, from the same entry: *"If you
#: can brace yourself between two surfaces, you get a +5 bonus to your
#: check."* A bonus to the roll, not a change to the surface, which is why it
#: is not folded into `Grid.climb_dc`.
CLIMB_BRACED = 5


def wall(squares: list[Square]) -> frozenset[Square]:
    """A wall is whatever contiguous squares the caster picked."""
    return frozenset(squares)
