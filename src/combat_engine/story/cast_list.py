"""Turning *four of something goblin-ish* into refs that are written and play.

The module says what the fight is; this picks the creatures. Three tiers, and
which one answers is the whole story of how much work a module needs. #790.

## 1. The name, which for a 4e module is almost the whole answer

`localization/names.json` maps a ref to its printed name. Inverted and restricted
to the `monster` table it maps a name back to a ref, and a module written for
this edition names creatures this edition has.

Measured against the module now in `modules/`: **39 of its 39 high-confidence
creature names resolve to refs that pass `loader.usable` with no missing
abilities** -- every one fieldable today with no new content. 37 of the 39 are
heroic tier; the two paragon ones are deferred and said so out loud, because
the band does not cross a tier boundary.

So for a 4e module this tier does the work and the rest of the file is the
exception path. That is the opposite of how the component was first designed,
and the measurement is why.

## 2. The theme, for a creature we do not have

Matched on what the database already knows about each creature -- its
`keywords`, `kind` and `origin` columns -- against the words the module gave.
Ranked by how many words overlap, then by how close the XP is to one slot's
share, then by level distance.

## 3. The shape, dressed as the theme

Nothing matched, so take a creature of the right **role and rank** and bend it:
`story/reflavour.py` adds the words, retypes the damage and sets resistances.
This is the tier every module from every other edition lands in, and the reason
reflavouring exists at all.

## The budget binds in all three

A module can say *twenty goblins* and mean it narratively. Twenty standard
creatures against a level-2 party is not a fight, and `_compose` already learnt
this the hard way -- **11 of 24 level-10 draws came out over budget** when the
draw took four creatures whatever their rank. So the count is clamped to the
scene's share of `story.budget`, using the same fit rule, and **a clamp is
printed**: `scripts/CLAUDE.md` is explicit that a silent cap reads as
"covered everything" when it did not.

Minions are the case that makes this worth stating: they cost a quarter of a
standard, so a module asking for eight of them is asking for two standards'
worth and the clamp should not fire at all.
"""

from __future__ import annotations

import inspect
import json
import re
from collections.abc import Iterable
from dataclasses import replace
from functools import lru_cache
from random import Random

from combat_engine.content import declared, loader
from combat_engine.db import game, localisation
from combat_engine.engine.monster_math import LEVEL_REACH
from combat_engine.engine.types import Size

from . import BAND, SIDE, WORTH, budget, ceiling
from .module import DIFFICULTY, FoeSpec, Scene
from .reflavour import Dressed, Reflavour, Wave, themed

#: How far past the budget a scene may go before a creature is skipped. The
#: same 10% `_compose` allows, for the same reason: the last creature taken is
#: always the one that breaks the ceiling, so some slack or nothing fits.
OVER = 1.1

#: The tiers, so a report can say which answered.
BY_NAME, BY_THEME, BY_SHAPE = "name", "theme", "shape"


@lru_cache(maxsize=1)
def _by_name() -> dict[str, str]:
    """Printed name -> monster ref, lower-cased.

    Monsters only. The localisation holds 37,058 entries across every
    namespace, and a module naming a creature must not resolve to a feat that
    happens to share the word.

    First writer wins on a collision, which is deliberate rather than lazy: the
    alternative is dropping both, and a module that names a creature printed
    twice should field one of them rather than fall through to the theme tier.
    Unless the first cannot be fielded and a later one can: twelve foes lost
    the creature they had when a second of that name arrived unwritten. #1997.
    Collisions are reported by `--validate`, not swallowed here.
    """
    names = localisation()
    out: dict[str, str] = {}
    for row in game().execute("SELECT ref FROM monster"):
        entry = names.get(row[0]) or {}
        word = (entry.get("name") or "").strip().lower()
        if word and (word not in out
                     or (not usable(out[word]) and usable(row[0]))):
            out[word] = row[0]
    return out


def _singulars(word: str) -> list[str]:
    """Every singular a plural might have come from, most likely first.

    Published adventures say *four goblin cutters*; the compendium prints the
    creature once, singular.

    **All the candidates, not the first rule that matches**, and that is a fix
    rather than a flourish. Taking the first match applied the `es` rule to
    anything ending in it, so a name ending in `le` pluralised to `les` came
    back as `...l` -- measured, 355 of 400 plurals resolved and the misses were
    that shape. Trying each and keeping whichever the table actually holds
    costs three dictionary lookups.
    """
    word = word.strip().lower()
    out = [word]
    if word.endswith("ies") and len(word) > 4:
        out.append(word[:-3] + "y")
    if word.endswith("es") and len(word) > 4:
        out.append(word[:-2])
    if word.endswith("s") and len(word) > 3:
        out.append(word[:-1])
    return out


@lru_cache(maxsize=1)
def _traps_by_name() -> dict[str, str]:
    """Printed name -> trap ref. Its own table: a trap is not a creature."""
    names = localisation()
    out: dict[str, str] = {}
    for (ref,) in game().execute("SELECT ref FROM trap ORDER BY id"):
        word = ((names.get(ref) or {}).get("name") or "").strip().lower()
        if word:
            out.setdefault(word, ref)
    return out


def find_trap(name: str) -> str:
    """The ref a page's word for a trap means, or `""`. A `t:` ref is itself."""
    raw = name.strip().lower()
    if raw.startswith("t:"):
        known = game().execute("SELECT 1 FROM trap WHERE ref = ?", (raw,))
        return raw if known.fetchone() else ""
    table = _traps_by_name()
    # A page's list says "falling sack trap" where the row says "Falling Sacks".
    bare = re.sub(r"\s+(?:traps?|hazards?)$", "", raw)
    for word in (raw, raw.removeprefix("the "), raw.removeprefix("a "), bare):
        for candidate in (*_singulars(word), word + "s"):
            if candidate in table:
                return table[candidate]
    return ""


def find_by_name(name: str) -> str:
    """The ref a module's own word for a creature means, or `""`.

    Tries the name as written, then the singular, then with a leading article
    stripped -- the three shapes a module actually writes.
    """
    table = _by_name()
    raw = name.strip().lower()
    for word in (raw, raw.removeprefix("the "), raw.removeprefix("a ")):
        for candidate in _singulars(word):
            ref = table.get(candidate)
            if ref:
                return ref
    return ""


@lru_cache(maxsize=1)
def _calls() -> dict[str, frozenset[str]]:
    """Creature -> the others its own rows bring onto the board, read off their code."""
    out: dict[str, set[str]] = {}
    for ref, row in declared().items():
        if row.body is None or not (who := re.match(r"m\d+", ref)):
            continue
        body = inspect.unwrap(row.body)
        for said in re.findall(r"\.summon\(\s*([\w\"]+)", inspect.getsource(body)):
            whom = said.strip('"') if said[0] == '"' else body.__globals__.get(said)
            if isinstance(whom, str) and whom != who.group() and re.fullmatch(r"m\d+", whom):
                out.setdefault(who.group(), set()).add(whom)
    return {ref: frozenset(whom) for ref, whom in out.items()}


def calls(ref: str) -> frozenset[str]:
    """Whom this creature brings into a fight by itself. #2031."""
    return _calls().get(ref, frozenset())


def _kind_of(spec: FoeSpec) -> str:
    """What stands after the comma, for somebody with a name of their own.

    "Such a one, young dragon" is a young dragon. Without this it was whatever
    shared a word with one, and that was a dragon of another colour. Only of the
    page's rank, or of one that comes in hurt, which a page prices as less.
    """
    kind = find_by_name(spec.name.rpartition(",")[2]) if "," in spec.name else ""
    if not kind or not usable(kind):
        return ""
    return kind if spec.hurt or _facts(kind)[4] == spec.rank else ""


@lru_cache(maxsize=4096)
def _facts(ref: str) -> tuple[int, int, frozenset[str], str, str]:
    """`(xp, level, words, role, rank)` for one creature."""
    row = game().execute(
        "SELECT xp, level, keywords, kind, origin, role, rank "
        "FROM monster WHERE ref = ?", (ref,),
    ).fetchone()
    if row is None:
        return 0, 0, frozenset(), "", ""
    words = {w.strip("() ").lower() for w in json.loads(row[2] or "[]")}
    words |= {(row[3] or "").strip("() ").lower(), (row[4] or "").strip().lower()}
    words.discard("")
    return (
        int(row[0] or 0), int(row[1] or 0), frozenset(words),
        (row[5] or "").strip().lower(), (row[6] or "standard").strip().lower(),
    )


def biggest(refs: Iterable[str], said: Iterable[str] = ()) -> int:
    """How many squares across the largest of these is, or of the sizes `said`. #2056."""
    across = max((Size(size).squares for size in said if size), default=1)
    for ref in refs:
        row = game().execute(
            "SELECT size FROM monster WHERE ref = ?", (ref,)).fetchone()
        if row and row[0]:
            across = max(across, Size(row[0]).squares)
    return across


def usable(ref: str) -> bool:
    """Written, offerable, and not defective. `loader.pick`'s own gate.

    `loader.spawn` does **not** check this -- the gate lives in `pick` -- so a
    tier that reaches past `pick` has to ask for itself or it will field a
    creature whose abilities do not exist.
    """
    try:
        return bool(loader.usable(ref) and not loader.load(ref).missing)
    except KeyError:
        return False


def in_tier(ref: str, party_level: int) -> bool:
    """Is this creature inside the party's tier?

    Camille's call, 2026-10-15, and `loader.pick` clamps its band the same way:
    heroic means monsters 1-10 and a paragon creature defers wholesale rather
    than being fielded three levels out of its depth.
    """
    level = _facts(ref)[1]
    floor_ = (max(party_level, 1) - 1) // 10 * 10 + 1
    return floor_ <= level <= floor_ + 9


def _pool(spec: FoeSpec, party_level: int) -> list[str]:
    """Every written creature of the right rank near the party's level.

    **The role is not passed to `loader.pick`**, and that is a correction
    rather than an oversight. Asking it to filter on one empties the pool for
    a whole rank: **253 of the 384 minions carry `role = 'minion'`** rather
    than a tactical role, so `pick(2, minion=True, role='skirmisher')` returns
    nothing at all while `role=None` returns 120. The fixture asked for four
    minion skirmishers and got the "nothing written fits" note.

    A module's role is a preference about how the fight should play, not a
    requirement, so it ranks in `_rank` instead -- where it costs nothing when
    the database cannot honour it.
    """
    # **A creature worth no XP is not opposition.** `_compose`, which the
    # generated path fills from, already drops them -- `if row and
    # (row[0] or 0) > 0`, because it fills *by XP* and something free has
    # no place in a budget fit. This pool never asked, so 12 bare 0-XP
    # creatures sat in a standard pool at levels 1, 4, 7 and 10 and would
    # have been fielded for nothing: measured at 12 fielded against a
    # budget of 875 where a priced creature gets 5, with no clamp note,
    # because nothing was spent. #1848.
    #
    # **The name tier is deliberately untouched.** `find_by_name` does not
    # come through here, so a module that explicitly asks for one still
    # gets it -- the printed row wins, and this only stops the engine
    # *choosing* one.
    #
    # Most of those 12 are summons and companions. 73 of the 112 rows at
    # `xp = 0` carry `conjuration = 1` and are correctly worth nothing; a
    # filter is right where repricing them would be wrong.
    return [r for r in loader.pick(
        party_level, limit=0, band=BAND,
        rank=None if spec.rank == "minion" else spec.rank,
        minion=spec.rank == "minion",
    ) if float(_facts(r)[0]) > 0]


def _slot_cost(party_level: int, rank: str) -> float:
    """What one creature of a rank ought to cost, in XP.

    `budget` is `SIDE` standards, so one standard is `budget / SIDE` and
    `WORTH` prices the rest. The same arithmetic `_compose` settled on in #323,
    where centring the fit window on the *group's* share instead let a
    two-elite encounter field one creature.
    """
    return max((budget(party_level) / SIDE) * WORTH.get(rank, 1.0), 1.0)


def _rank(
    pool: list[str], spec: FoeSpec, party_level: int, draw: Random | None,
) -> list[str]:
    """Order a pool: theme first, then the role, then price, then level.

    Words before role because a module's words are what the *players* will see
    and the role is what the fight will feel like -- a goblin that fights like
    a brute still reads as a goblin, where a skirmisher that is not a goblin
    reads as the wrong monster. Both are preferences and neither can empty the
    pool.

    The shuffle survives every key for equal ranks, which is what stops two
    seeds meeting the same creature -- the fault `opposition` records, where
    every level-10 fight faced the same four creatures out of 41 written.
    """
    aim = _slot_cost(party_level, spec.rank)
    wanted = set(spec.words)
    ordered = list(pool)
    if draw is not None:
        ordered = draw.sample(ordered, len(ordered))

    def key(ref: str) -> tuple[int, int, float, int]:
        xp, level, words, role, _rank = _facts(ref)
        return (
            -len(wanted & words),            # most theme words first
            0 if (not spec.role or role == spec.role) else 1,
            abs(xp - aim) / max(aim, 1.0),   # then nearest a slot's price
            abs(level - party_level),        # then nearest the party
        )

    return sorted(ordered, key=key)


#: The size the adventures call a weak party. They say nothing of a smaller one.
WEAK = 4


def _by_the_head(out: Dressed, scene: Scene, heads: int, stated: int) -> None:
    """A fight for three or fewer: the printed XP, taken down with the heads.

    The compendium's own encounter rule prices a fight as so much XP **per
    character**, and is met when the total "equals" the budget "or slightly
    exceeds it". So creatures leave until one more would go under. #1963.

    **In the adventures' own order**, which moves nothing but full-strength
    creatures, the lowest first. Minions go after those and the leader never.
    Taking minions first was tried: it left the same hard hitters, and three
    heroes won no more often than against the whole fight.
    """
    most = float(scene.xp) * heads / stated
    first = tuple(out.refs)

    def left() -> float:
        return float(sum(_facts(r)[0] for r in out.refs))

    def big(n: int) -> tuple[float, int, int]:
        xp, level, _words, _role, rank = _facts(out.refs[n])
        return WORTH.get(rank, 1.0), level, xp

    def matters(n: int) -> tuple[bool, bool, tuple[float, int, int]]:
        ref = out.refs[n]
        return (_facts(ref)[4] == "minion", first.count(ref) == 1, big(n))

    while True:
        lead = max(range(len(out.refs)), key=big)
        may = [n for n in range(len(out.refs)) if n != lead
               and left() - _facts(out.refs[n])[0] >= most]
        if not may:
            break
        gone = min(may, key=lambda n: (*matters(n), -n))
        del out.refs[gone]
        if gone < len(out.flavours):
            del out.flavours[gone]
    out.waves = [
        replace(w, refs=w.refs[:max(1, -(-len(w.refs) * heads // stated))])
        if w.refs else w for w in out.waves]
    out.notes.append(
        f"{scene.id}: a party ({heads}) well short of the module's {stated}, so "
        f"the printed {scene.xp} XP comes down to {most:.0f} -- {len(out.refs)} "
        f"of {len(first)} creature(s) stay, worth {left():.0f}"
        + (", which is still a much harder fight than the page meant"
           if left() > most * 1.5 else ""))


def _spare(out: Dressed) -> str | None:
    """Whom a party one short does not meet: the lowest level that is no minion, and of
    those one there are more of. The leader never, nor the only one there at the start, so
    there may be nobody. #2528."""
    if len(out.refs) < 2:
        return None
    every = [*out.refs, *(r for w in out.waves for r in w.refs)]

    def big(ref: str) -> tuple[float, int]:
        _xp, level, _words, _role, rank = _facts(ref)
        return WORTH.get(rank, 1.0), level

    full = [r for r in out.refs if _facts(r)[4] != "minion"]
    lead = max(full, key=big, default="")
    may = [r for r in full if every.count(r) > 1 or r != lead]
    return min(may, key=lambda r: (_facts(r)[1], every.count(r) == 1), default=None)


def _spare_later(out: Dressed) -> str:
    """The same of those who come after the start, taken out of `out`. "" for nobody."""
    late = [(n, r) for n, w in enumerate(out.waves) if not w.every for r in w.refs
            if _facts(r)[4] != "minion"]
    if not late:
        return ""
    n, ref = min(late, key=lambda x: _facts(x[1])[1])
    left = list(out.waves[n].refs)
    left.remove(ref)
    out.waves[n:n + 1] = [replace(out.waves[n], refs=tuple(left))] if left else []
    return ref


def _for_party_size(
    out: Dressed, scene: Scene, party_level: int,
    party_size: int, stated_size: int,
) -> None:
    """The adventure's own rule for a table that is not the size it assumes.

    **It is a rule, not a table, which is what #798 had wrong.** The issue
    is titled "adjusts each encounter for party size *by name*" and the
    page does nothing of the kind. Every chapter prints the same two
    paragraphs, and where an encounter does mention a specific creature it
    is illustrating the rule rather than specifying anything.

    Paraphrased below, deliberately -- those two paragraphs are the
    adventure's prose and belong in git-ignored `modules/`, and quoting
    them here is what `leaks.py --modules` caught me doing:

    * **short a character** (four where the module assumes five): take one
      creature off the field, picked from the weakest or the least
      consequential, and never a minion.
    * **one over** (six): add a creature, the least complicated of the
      kinds already fielded, preferring whichever sits nearest the
      encounter's own level.

    So it needs no authoring at all, which is why it is built now rather
    than waiting for the trigger the issue set: a general rule over the
    fielded list costs one function, where a per-encounter table would
    have cost a schema field and a pass over every converted scene.

    **One adjustment, not one per missing character.** The page says "a
    weak party" and "remove one", and says nothing about a party of three.
    Scaling it per head would be our curve again, which is the thing the
    stated XP figure is trusted over.

    **"Least important" is not modelled**, because nothing on a stat block
    says it. Lowest level is the half that is measurable and is what the
    page names first; the note says so rather than implying the pick was
    the adventure's.
    """
    if not out.refs or not scene.xp:
        return
    if int(party_size) == int(stated_size) or not stated_size:
        return

    if int(party_size) < min(WEAK, int(stated_size)):
        _by_the_head(out, scene, int(party_size), int(stated_size))
        return

    # `_facts` already carries the rank, cached -- a second loader call
    # per ref would be the same answer at more cost.
    bulk = [(ref, _facts(ref)[1]) for ref in out.refs
            if _facts(ref)[4] != "minion"]
    if not bulk:
        out.notes.append(
            f"{scene.id}: the party is {int(party_size)} against the "
            f"module's {int(stated_size)}, and the adventure's rule only "
            "moves non-minions -- this fight is all minions, so it is "
            "fielded as printed"
        )
        return

    if int(party_size) < int(stated_size):
        drop = _spare(out)
        if drop is None:
            late = _spare_later(out)
            out.notes.append(
                f"{scene.id}: the party is {int(party_size)} against the "
                f"module's {int(stated_size)}, and the only one here the rule "
                "could remove leads the fight -- "
                + (f"so one who comes later stays away, {late}" if late
                   else "fielded as printed instead"))
            return
        # **By index, because `flavours` runs parallel to `refs`.** A bare
        # `refs.remove` leaves the two lists one apart and every creature
        # after the removed one is dressed as its neighbour.
        gone = out.refs.index(drop)
        del out.refs[gone]
        if gone < len(out.flavours):
            del out.flavours[gone]
        out.notes.append(
            f"{scene.id}: a weak party ({int(party_size)} against the "
            f"module's {int(stated_size)}), so the adventure's rule drops "
            f"one non-minion -- {drop}, the lowest level at {_facts(drop)[1]}. "
            "'Least important' is the page's other word for it and is not "
            "modelled"
        )
        return

    add = min(bulk, key=lambda pair: (abs(pair[1] - party_level), pair[1],
                                      out.refs.index(pair[0])))
    # The copy is dressed exactly as the creature it is a second of --
    # the page says "another guard drake", not a differently flavoured one.
    twin = out.refs.index(add[0])
    out.refs.append(add[0])
    if twin < len(out.flavours):
        out.flavours.append(out.flavours[twin])
    out.notes.append(
        f"{scene.id}: a strong party ({int(party_size)} against the "
        f"module's {int(stated_size)}), so the adventure's rule adds one "
        f"more of a non-minion already here -- {add[0]}, level {add[1]}, "
        f"nearest the party's {party_level}"
    )


def _stepped(scene: Scene) -> tuple[float, str]:
    """The scene's share of the budget, moved one band by its objective.

    An objective changes what a fight costs to build: a party that has to hold
    a line, or get something out, is doing two things at once and the printed
    advice everywhere is to ease the opposition back for it -- or to tighten it
    when the objective makes the fight shorter. One **band**, not a free
    multiplier, so an objective can only ever buy what a module could have
    asked for by writing a different `difficulty`.

    Returns the share and a note, because `CLAUDE.md` is explicit that a cap
    the reader is not told about *"reads as 'covered everything' when it did
    not"* -- and a budget that silently moved is the same fault. The note is
    empty when nothing moved.

    **A stated `xp` figure still wins**, which `resolve` enforces by never
    consulting the share in that branch. That is deliberate and is the same
    call `#798` made for party size: a module that prints its own number for
    its own encounter is more trustworthy than our curve, so an objective
    cannot quietly re-price a fight the page already priced. A scene that
    wants both says so by dropping the `xp`.
    """
    aim = scene.objective
    if aim is None or not (aim.harder or aim.easier):
        return scene.share, ""
    ladder = sorted(DIFFICULTY, key=lambda name: DIFFICULTY[name])
    try:
        at = ladder.index(scene.difficulty)
    except ValueError:                      # a band the loader would refuse
        return scene.share, ""
    to = at + 1 if aim.harder else at - 1
    if not 0 <= to < len(ladder):
        # Already at the end of the ladder. Reported rather than clamped
        # silently: an author who wrote `harder` on a `deadly` scene asked for
        # something the ladder cannot express and should hear so.
        return scene.share, (
            f"{scene.id}: the {aim.kind} objective asks for a "
            f"{'harder' if aim.harder else 'easier'} fight and "
            f"{scene.difficulty} is already the end of the ladder, so the "
            "budget is unchanged"
        )
    moved = ladder[to]
    return DIFFICULTY[moved], (
        f"{scene.id}: the {aim.kind} objective makes this "
        f"{'harder' if aim.harder else 'easier'}, so the budget is built "
        f"as {moved} rather than {scene.difficulty}"
    )


def _page_level(
    spec: FoeSpec, scene: Scene, party_level: int, out: Dressed,
) -> int:
    """The level to look for a stand-in at, where the page prints one. #1997.

    Held to `BAND` around the party, like everything else picked here: the
    creature is ours, whoever's level it is.
    """
    at = max(min(spec.level, party_level + BAND), party_level - BAND, 1)
    if at != spec.level:
        out.notes.append(
            f"{scene.id}: the page prints {spec.name or spec.rank!r} at level "
            f"{spec.level} and the party is {party_level}, so its stand-in is "
            f"picked at {at} -- the +/-{BAND} band")
    return at


def _draw_for(
    spec: FoeSpec, scene: Scene, party_level: int, draw: Random | None,
    out: Dressed,
) -> tuple[list[str], Reflavour]:
    """Which rows one module line could be, and how to dress them.

    **Selection is pitched at the SCENE's level; the budget stays the
    party's.** Camille's ruling, 2026-12-13: *"select candidate monsters
    at build, and how many of each at runtime"*. So `scene.level` decides
    which creatures are eligible -- the tier, the +/-5 reach, the theme
    pool and the reflavour -- and `party_level` keeps deciding how many
    of them the budget affords.

    The two were one number, and on the one converted scene that sets its
    own level they disagreed: a **level-2 encounter in a level-1 module**
    read its DCs at 2 and fielded level-1 creatures. `#1836`.

    **Lifted out of the foes loop so an ally draws the same way a foe
    does.** #961 wants a module's printed ally roster on the PC side, and
    an ally resolved by a second, similar-looking path is a second set of
    tiers to keep in step -- which is the duplication `table.characters`
    already records as a cost it could not avoid. Here it could.

    Returns an empty pool when nothing fits, having said so in `notes`.
    """
    # The level this scene is pitched at, which is the party's unless the
    # module said otherwise. Read once so every tier below agrees.
    #
    # **Clamped into the party's own band, because `BAND` narrows what
    # the engine INVENTS and never what a module STATES** -- its own
    # note, on Camille's #966 ruling. Tiers 2 and 3 invent, so a
    # chapter pitched six levels above the party must not drag them
    # there: measured, the 2e module's chapters pitch at 2 through 8
    # against a party_level of 1, and fielding level 4-6 creatures
    # wiped the party at scene 12 where the unclamped-at-1 build
    # played all 45.
    #
    # The **name** tier is untouched by this: a creature the module
    # named by name is still fielded out of band, as printed, within
    # the DMG's own reach, which is the 'as written' half of the same
    # ruling. `#1836`.
    wanted = scene.level or party_level
    pitch_at = max(min(wanted, party_level + BAND), party_level - BAND)
    note = (
        f"{scene.id}: written for level {wanted} and the party is "
        f"{party_level}, so the creatures invented for it are "
        f"picked at {pitch_at} -- the +/-{BAND} band. A module "
        f"that names its creatures still fields them as written."
    )
    # Once per scene, not once per foe line: `_draw_for` runs per
    # spec and a scene with two rosters said the same thing twice.
    if pitch_at != wanted and note not in out.notes:
        out.notes.append(note)
    named = find_by_name(spec.name) if spec.name else ""
    moved = 0
    if not named and (kind := _kind_of(spec)):
        # The page's own numbers for this one are that kind's, some levels off.
        named, moved = kind, (spec.level or _facts(kind)[1]) - _facts(kind)[1]
    tier = ""
    pool: list[str] = []

    # **A named creature's level is a reach, not a tier**, and that is the
    # composition `#1031` is about. `in_tier` is the right question for the
    # *pool* -- a draw should not rummage through another tier -- but for a
    # creature the module named by name the book says something narrower
    # and more generous: adjust it by up to five levels, and past that pick
    # a different creature. `monster_math.LEVEL_REACH` is that ceiling and
    # it is the book's own.
    #
    # **Within that reach it is fielded as printed, and its level does not
    # move.** It used to be brought down to the party's own level when it was
    # out of tier, so a level-15 boss met a level-10 party at 10 and a level-11
    # one at 15. Camille on `#966`: *"Still field monsters as written in
    # modules."* Beyond reach, substitute as before.
    if named and usable(named):
        gap = pitch_at - _facts(named)[1]
        if in_tier(named, pitch_at):
            tier, pool = BY_NAME, [named]
        elif abs(gap) <= LEVEL_REACH:
            tier, pool = BY_NAME, [named]
            out.notes.append(
                f"{scene.id}: the creature written for {spec.name!r} is "
                f"level {_facts(named)[1]}, {abs(gap)} from the party -- "
                "fielded as the page has it"
            )
        else:
            out.notes.append(
                f"{scene.id}: the creature written for {spec.name!r} is "
                f"level {_facts(named)[1]}, {abs(gap)} from the party and "
                f"past the {LEVEL_REACH}-level reach -- fielding something "
                f"of the right shape instead"
            )
    # **No out-of-tier branch here.** `#1031` made the in-tier test one of
    # three cases and gave each its own note, so a creature outside the
    # tier is already answered above -- as printed within `LEVEL_REACH`,
    # substituted past it. The branch that used to sit here repeated
    # `named and usable(named)` verbatim and could never be reached; making
    # it reachable would print a second note contradicting the right one.
    # `#1839`.
    elif named:
        out.notes.append(
            f"{scene.id}: {spec.name!r} resolves to {named}, which is not "
            "written yet -- fielding something of the right shape instead"
        )

    if not pool:
        if spec.level:
            pitch_at = _page_level(spec, scene, party_level, out)
        candidates = _pool(spec, pitch_at)
        if spec.level:
            # The printed level itself before a better likeness a level off:
            # one level over took a boss fight from hard to never won.
            off = min((abs(_facts(r)[1] - pitch_at) for r in candidates),
                      default=0)
            candidates = [r for r in candidates
                          if abs(_facts(r)[1] - pitch_at) == off]
        if spec.words:
            matching = [
                r for r in candidates if set(spec.words) & _facts(r)[2]
            ]
            if matching:
                tier, pool = BY_THEME, _rank(
                    matching, spec, pitch_at, draw)
        if not pool and candidates:
            tier, pool = BY_SHAPE, _rank(
                candidates, spec, pitch_at, draw)

    if not pool:
        out.notes.append(
            f"{scene.id}: nothing written fits {spec.count}x "
            f"{spec.rank} {spec.role or 'any role'} near level "
            f"{party_level} -- that line is not fielded"
        )
        return [], Reflavour()

    # A reflavour is only mechanical when the shape tier had to dress
    # something; a creature found by name or theme already *is* the thing,
    # and bending it further would be inventing rules the module did not
    # ask for. All three tiers carry the module's own name for display.
    flavour = (
        themed(spec.words, pitch_at, name=spec.name)
        if tier == BY_SHAPE
        else Reflavour(name=spec.name)
    )
    # **Carried whichever tier found the creature**: a card the module asked
    # for is the one mechanical
    # thing it *stated*, so a by-name creature keeps its cosmetic reflavour
    # and still gains it. `themed` never sets this -- it builds the shape
    # tier from words, and a card is not a word. #985.
    if spec.powers:
        flavour = replace(flavour, powers=spec.powers)
    if moved and tier == BY_NAME:
        flavour = replace(flavour, levels=moved)
    if spec.hp or spec.hurt or spec.spent:
        flavour = replace(flavour, hp=spec.hp, hurt=spec.hurt, spent=spec.spent)
    if spec.size:
        flavour = replace(flavour, size=spec.size)
    if spec.surges:
        flavour = replace(flavour, surges=spec.surges)
    if spec.quits:
        flavour = replace(flavour, quits=spec.quits)
    if spec.stands:
        flavour = replace(flavour, stands=spec.stands)
    if spec.goes_after:
        flavour = replace(flavour, goes_after=spec.goes_after)
    if spec.rides:
        flavour = replace(flavour, rides=spec.rides)
    if spec.apart:
        flavour = replace(flavour, apart=True)
    if spec.opens_doors is not None:
        flavour = replace(flavour, opens_doors=spec.opens_doors)
    if spec.joins:
        flavour = replace(flavour, joins=spec.joins)
    if spec.spot:
        flavour = replace(flavour, spot=spec.spot)
    return pool, flavour


def resolve(
    scene: Scene, *, party_level: int, draw: Random | None = None,
    party_size: int = SIDE, stated_size: int = SIDE,
    pitch: float = 1.0,
) -> Dressed:
    """The creatures a combat scene fields, and how each one is dressed.

    `party_size` scales the budget, because the printed rule is one standard
    monster **per character** and `story.budget` is hard-wired to `SIDE`. A
    module written for five and played by four was getting a fight built for
    four either way; now that `run.party_for` fields the five the module asked
    for, the fight has to be built for five too, or the extra character is a
    free win. A scene that states its own `xp` overrides all of this, which is
    what every fight in the module in `modules/` does.
    """
    out = Dressed()
    if scene.kind != "combat":
        return out

    per_head = max(1, int(party_size)) / SIDE
    share, stepped = _stepped(scene)
    if stepped:
        out.notes.append(stepped)
    # **The budget's own clamp, said out loud.** `story.budget` returned 0
    # above the database's ceiling and every division downstream guards
    # itself with `max(aim, 1.0)`, so a module validated for a paragon party
    # fielded nobody and raised nothing -- which reads as a `cast_list` bug.
    # The budget clamps now; this is the half that makes the clamp visible,
    # the same way a deferred creature and a cut count are already printed.
    # #963.
    top = ceiling()
    if party_level > top:
        out.notes.append(
            f"party_level {party_level} is above the highest level this "
            f"database can field a standard monster at ({top}), so the "
            f"budget is level {top}'s and the creatures will be too"
        )
    # **The reactive scale, and only where the module said nothing.** A
    # printed `xp` figure overrides the headcount already, so a dynamic
    # scale has to sit outside it or a published encounter stops being the
    # encounter the page describes. #977.
    want = (
        float(scene.xp) if scene.xp
        else budget(party_level) * share * per_head * pitch
    )
    # **A stated XP figure overrides the headcount, silently until now.**
    # When a scene prints its own number -- which every fight in the one
    # converted chapter does -- `per_head` is never consulted, so a party
    # of six walks into a fight built for the module's five and nothing
    # says so. The fielded creatures are byte-identical at 4, 5 and 6.
    #
    # That is the thing this component is told not to do: `CLAUDE.md` --
    # "a silent cap reads as 'covered everything' when it did not". The
    # approximation stays, because a module that prints a number for its
    # own party size is more trustworthy than our curve; what changes is
    # that the reader is told the number is not being adjusted. #798.
    # **Against the module's own stated size, not `SIDE`.** The first
    # version compared with the standard four, so on a module written for
    # five it warned a party of five -- which is exactly right for that
    # adventure -- and said nothing to a party of four, which is the one
    # playing a fight built for somebody else.
    if scene.xp and int(party_size) != int(stated_size):
        # **The budget is still not rescaled**, and that is deliberate: a
        # module that printed a figure for its own party is more
        # trustworthy than our curve. What changed is that the adventure's
        # own creature rule is applied afterwards, so this no longer says
        # the fight is unscaled -- `_for_party_size` reports what it did.
        out.notes.append(
            f"{scene.id}: the module states {scene.xp} XP for a party of "
            f"{int(stated_size)}, so the figure is used as printed rather "
            f"than rescaled for the {int(party_size)} playing it"
        )
    if want <= 0:
        out.notes.append(
            f"{scene.id}: no XP is written for level {party_level}, so the "
            "budget cannot be worked out -- fielding the module's own counts"
        )
        want = float("inf")
    # **The allies, before a penny of the budget is spent**, because the
    # printed rule is to build the encounter for the party *including*
    # them -- so their worth is added to what the opposition may cost. #961.
    helped = _allies(out, scene, party_level, draw, party_size)
    if helped and want != float("inf"):
        want += helped
        out.notes.append(
            f"{scene.id}: the opposition's budget is topped up by "
            f"{helped:.0f} XP for them, so the fight is built to challenge "
            "the party that includes them"
        )
    # **An in-combat challenge REPLACES monsters rather than adding to
    # them**, which is DMG2 stating both the rule and the price: *"When a
    # skill challenge occurs in a combat setting, it effectively replaces
    # one or more monsters in the encounter. (In terms of XP, it's worth a
    # number of monsters of its level equal to its complexity.)"*
    #
    # So the figure is `complexity` standard monsters of the party's level,
    # off `_slot_cost` -- the same function `_rank` prices a creature with,
    # rather than a second copy of the arithmetic. A complexity-2 challenge
    # at level 5 costs two standards.
    #
    # **Subtracted after the allies are added**, deliberately: the allies
    # make the fight bigger because the party is stronger, and the
    # challenge makes it smaller because the party is busier. Both are
    # adjustments to the same ceiling and the order between them does not
    # matter, but the note has to come second or it reports a figure the
    # allies then move.
    #
    # **Floored at one standard monster's worth**, so a complexity-2
    # challenge cannot leave a fight with nobody in it: the printed reason
    # for capping complexity at 2 is that a harder challenge means *"there
    # won't be enough monsters to keep the characters busy"*, and a budget
    # of nothing is that failure taken all the way. The clamp is said out
    # loud when it bites, because a silent one is this component's own
    # warned-against fault.
    if scene.in_combat_challenge and want != float("inf"):
        costs = scene.complexity * _slot_cost(party_level, "standard")
        floor = _slot_cost(party_level, "standard")
        if want - costs < floor:
            out.notes.append(
                f"{scene.id}: the in-combat challenge is worth "
                f"{costs:.0f} XP and the budget is {want:.0f}, so taking it "
                f"out would leave too few monsters to keep the rest of the "
                f"party busy -- {floor:.0f} XP of opposition is kept"
            )
            costs = max(want - floor, 0.0)
        out.challenge = costs
        want -= costs
        out.notes.append(
            f"{scene.id}: a complexity-{scene.complexity} challenge runs "
            f"during this fight and replaces {costs:.0f} XP of monsters "
            f"rather than adding to them, so the opposition is built to "
            f"{want:.0f}"
        )
    spent = 0.0
    #: What the module's own roster costs, taken or not. The
    #: clamp note below reads as chance without it.
    asked = 0.0
    #: Whether any line was actually shortened. **The summary note below
    #: says "which is why the counts were cut", and that is false without
    #: this**: the first creature of the first line is taken regardless of
    #: cost, so a scene asking for ONE creature 11% over budget overshoots
    #: the budget and loses nothing. One such scene is on disk.
    cut = False

    #: `(line, its creatures, its dressing)`, in the module's own order.
    lines: list[tuple[FoeSpec, list[str], Reflavour]] = []
    for spec in scene.foes:
        pool, flavour = _draw_for(spec, scene, party_level, draw, out)
        if not pool:
            continue
        # **One named line is one creature.** The pool holds everything that
        # would do, and dealing down it gave three guards three unrelated
        # bodies under one name. A line with no name is a shape rather than
        # a creature, and still deals variety.
        lines.append((spec, pool[:1] if spec.name else pool, flavour))
    board = [entry for entry in lines if not entry[0].arrives]

    def cost_of(line: int, i: int) -> float:
        pool = board[line][1]
        return float(_facts(pool[i % len(pool)])[0])

    # **Everyone gets a body before anyone gets a second, best rank first.**
    # Spent in list order, a horde written above its leader took the whole
    # budget and the leader never came. A roster inside its budget is
    # untouched by this: it only decides who goes short.
    # **A page that prints a price and names its creatures is fielded whole.**
    # The two figures disagree now and then, and a stand-in costs what it
    # costs: neither is a reason to lose somebody the page put there. #1993.
    whole = bool(scene.xp) and not scene.in_combat_challenge
    taken = [0] * len(board)
    for line in sorted(range(len(board)), key=lambda n: (
            -WORTH.get(board[n][0].rank, 1.0), board[n][0].count)):
        cost = cost_of(line, 0)
        if (not any(taken) or spent + cost <= want * OVER
                or (whole and board[line][0].name)):
            taken[line] = 1
            spent += cost
    for line, (spec, pool, flavour) in enumerate(board):
        # **Every requested creature is priced, taken or not**: `asked` is
        # what the module's own roster costs, which is the figure that
        # explains a clamp. See the note after this loop.
        asked += sum(cost_of(line, i) for i in range(spec.count))
        while 0 < taken[line] < spec.count:
            cost = cost_of(line, taken[line])
            if spent + cost > want * OVER and not (whole and spec.name):
                break
            taken[line] += 1
            spent += cost
        out.refs += [pool[i % len(pool)] for i in range(taken[line])]
        out.flavours += [flavour] * taken[line]
    for (spec, *_), got in zip(board, taken, strict=True):
        if got < spec.count:
            cut = True
            out.notes.append(
                f"{scene.id}: the module asks for {spec.count}x "
                f"{spec.name or spec.rank} and the budget pays for {got} "
                f"({spent:.0f} of {want:.0f} XP spent)"
            )

    # **A line that walks on later is a wave, not part of the board.**
    # The module's wave encounter imported as a flat cast with every
    # reinforcement standing there at round 1, which is a different
    # fight: the party faces the whole roster at once with no reason
    # to hurry and no escalation. #962.
    for spec, pool, flavour in lines:
        if spec.arrives:
            picked = tuple(pool[i % len(pool)] for i in range(spec.count))
            out.waves.append(Wave(
                at=spec.at, every=spec.every, until=spec.until,
                refs=picked, flavour=flavour, worth=spec.worth,
                name=spec.name, when=spec.when, needs=spec.needs,
                says=spec.says))
            unpaid = sum(float(_facts(r)[0]) for r in picked)
            if spec.worth:
                # A wave that earns XP is paid for out of the budget, the
                # same as anything else on the board.
                spent += unpaid
            else:
                # **Said out loud rather than quietly free.** This is
                # #958's finding in a second place: difficulty that costs
                # the budget nothing is difficulty nobody priced. The
                # module states the rule, so it is followed and reported
                # rather than overridden.
                out.notes.append(
                    f"{scene.id}: a wave of {spec.count} arrives "
                    + (f"by {spec.when[0]}" if spec.when
                       else f"from round {spec.at}")
                    + " and is worth no XP by the module's own rule, "
                    f"so {unpaid:.0f} XP of threat is unpriced"
                )
            if spec.when is not None:
                word, value = spec.when
                out.notes.append(
                    f"{scene.id}: {spec.count} wait on {word} {value}")
                continue
            out.notes.append(
                f"{scene.id}: {spec.count} arrive at the start of round "
                f"{spec.at}"
                + (f" and every {spec.every} round(s) to {spec.until}"
                   if spec.every else "")
            )

    if whole and not cut and asked > want * OVER:
        out.notes.append(
            f"{scene.id}: the creatures the page names price "
            f"{asked / want - 1:.0%} above the {want:.0f} XP it prints, and "
            f"are fielded whole all the same")

    # **Why the clamp above fired, which the per-line notes cannot say.**
    # Each of those reads as though the budget ran out by chance -- *"the
    # budget pays for 0 (1000 of 1100 XP spent)"*. Measured over every
    # converted adventure (`#1845`): a line is clamped **if and only if the
    # module's own roster prices above its own stated XP**, by 12% to 36%,
    # on 5 of 124 fights. Nothing else clamps.
    #
    # So the cause is two printed figures from one adventure disagreeing,
    # and a converter reading this needs to know which to go and check. The
    # budget is behaving exactly as built.
    #
    # **Only when it actually bit.** A roster inside its budget says
    # nothing, for the reason `scripts/CLAUDE.md` gives about a clamp: a
    # note on every scene is a note nobody reads.
    if cut and asked > want * OVER and want != float("inf"):
        # **Two different sentences, because they are two different
        # findings.** A scene that states its own `xp` and overshoots it is
        # an adventure's own figures disagreeing -- that is `#1845`'s
        # measured case, 5 of 124. A scene that states none is being
        # measured against *our curve*, which is a different claim and a
        # far weaker one.
        #
        # The first version said "the XP it states" in both, and the 2e
        # conversion -- which states no XP on any line -- got *"prices 300%
        # above the 875 XP it states"*, naming a figure the page never
        # printed. A converter reading that goes looking for an 875 that
        # does not exist. Caught by `#1840`, which is where those lines are.
        if scene.xp:
            out.notes.append(
                f"{scene.id}: the module's own roster prices "
                f"{asked / want - 1:.0%} above the {want:.0f} XP it states "
                f"for this fight, which is why the counts above were cut -- "
                f"two printed figures disagreeing, not the budget running "
                f"short"
            )
        else:
            out.notes.append(
                f"{scene.id}: the module states no XP for this fight, so "
                f"the budget is this engine's own curve -- {want:.0f} XP -- "
                f"and the roster prices {asked / want - 1:.0%} above it, "
                f"which is why the counts above were cut. Nothing printed "
                f"disagrees here; the page gave a count and no price"
            )

    _for_party_size(out, scene, party_level, party_size, stated_size)
    if scene.traps:
        out.traps, out.armed = 0, _named_traps(out, scene)
    elif whole and any(spec.name for spec, *_ in board):
        # The page lists all that is in the fight. What is left of its price is
        # our prices differing from its own, not money for a trap. #2133.
        out.traps = 0
    else:
        out.traps = _trap_allowance(out, party_level, want, spent)
    return out


def _named_traps(out: Dressed, scene: Scene) -> list[str]:
    """The traps the page lists that can be armed, and a note for the rest."""
    from combat_engine.content.terrain import named_trap

    refs: list[str] = []
    for spec in scene.traps:
        ref = find_trap(spec.name)
        if ref and named_trap(ref):
            refs += [ref] * spec.count
            if spec.awake:
                out.awake.add(ref)
            if spec.spares_foes:
                out.spares.add(ref)
        else:
            out.notes.append(
                f"{scene.id}: the page lists {spec.count}x {spec.name}, and "
                + ("its row has no attack or no damage to arm it with"
                   if ref else "no trap of that name is in the database")
                + ", so it is not on the board and pays nothing")
    return refs


#: A board never gets more than this many traps however much budget is
#: spare. `terrain.dress`'s own reason, kept: *"a floor with several of
#: them stops the two sides meeting rather than making the crossing cost
#: something"* -- which is a board-shape argument and not a budget one, so
#: the budget may only ever reduce it.
MOST_TRAPS = 2


def _trap_allowance(
    out: Dressed, party_level: int, want: float, spent: float,
) -> int:
    """How many traps this board can still afford. #958.

    `terrain.dress` armed nought to two traps from a fixed draw **after**
    `cast_list` had already spent the whole budget, so a trap walked past
    the ceiling every creature is held to, silently, because it is added
    by a function that was never told there is a budget.

    **A dressed trap is priced as a standard monster, and that changed
    when #956 landed.** DMG2's rule is that a single-shot trap counts as a
    minion and an ongoing one as a standard or elite. When this was first
    written every trap `terrain.arm` produced was single-shot by
    construction, so a minion was right -- and then #956 taught `arm` to
    give a trap an `Initiative` and a turn. Measured on the merged tree:
    **21 of 43 traps armed by `dress` over 40 boards are ongoing**, about
    half.

    The allowance is worked out *before* the board exists -- `dress` draws
    at `RoundStart` -- so which kind each trap will be is unknowable here.
    Pricing them at the minion rate under-charges roughly half of them by
    four times, so they are charged at the **standard** rate: an
    allowance may be too cautious, and must not overspend. One trap is
    therefore 25% of a board rather than 6.25%, which is outside
    `OVER = 1.1` -- so a board spent to its ceiling now affords **none**
    where it used to afford one.

    An unspendable budget (`inf`, when no XP is written for the level)
    allows the full `MOST_TRAPS`, because there is nothing to overspend.
    """
    if want == float("inf"):
        return MOST_TRAPS
    each = _slot_cost(party_level, "standard")
    spare = want * OVER - spent
    allowed = max(0, min(MOST_TRAPS, int(spare // each)))
    if allowed < MOST_TRAPS:
        out.notes.append(
            f"traps: the budget pays for {allowed} of up to {MOST_TRAPS} "
            f"({spare:.0f} XP spare, {each:.0f} each -- about half the "
            "traps `dress` arms are ongoing, so they are charged at the "
            "standard rate rather than the minion one)"
        )
    return allowed


def _allies(
    out: Dressed, scene: Scene, party_level: int, draw: Random | None,
    heroes: int,
) -> float:
    """Draw the module's own ally roster, on the party's side. #961.

    **After the foes and after the party-size scaling**, deliberately: an
    ally is not part of the opposition's budget and must not be able to
    push a creature off it. What it *does* do is make the fight easier, and
    the printed rule says to pay for that --

    > *When a nonplayer character participates in an encounter, that
    > character earns an equal share of experience points. You should build
    > encounters to challenge the party that includes the ally.*

    -- so the opposition is topped up by what the allies are worth. **Each
    ally's own XP, not a standard monster each**: the module's allies are
    minions, worth a quarter, and crediting each with a full standard
    monster would double a four-character fight for six guards who die to
    one hit. DMG2's exact *"add the experience value of a standard monster
    of the companion character's level"* is written for a **companion**,
    which is a full party member and is #1015.

    A page may say its allies cost the party no XP. Then its opposition is
    already right, and nothing is added for them. #2017.
    """
    if scene.kind != "combat" or not scene.allies:
        return 0.0
    paid = 0.0
    for spec in scene.allies:
        pool, flavour = _draw_for(spec, scene, party_level, draw, out)
        if not pool:
            continue
        for i in range(min(spec.count, heroes) if spec.per_hero
                       else spec.count):
            ref = pool[i % len(pool)]
            out.allies.append(ref)
            out.ally_flavours.append(flavour)
            out.ally_names.append(spec.name)
            paid += float(_facts(ref)[0]) if spec.worth else 0.0
    if not out.allies:
        return 0.0
    out.notes.append(
        f"{scene.id}: {len(out.allies)} ally/allies fight alongside the "
        f"party, worth {paid:.0f} XP"
        + ("" if scene.allies[0].worth else ": the page counts them for none")
    )
    return paid
