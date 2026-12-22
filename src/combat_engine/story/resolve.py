"""Are these two entities the same thing? Blocking, then a verifier.

`#1811`. Two ad-hoc dedupers exist and neither is trustworthy:
`importer._unsummarise` folds a scene listed twice, and `graph.reconcile`
folds a short name into the long name it is the tail of. **`reconcile`
folds 0 of 2,081 entities on the six graphs on disk** -- its tail rule
finds 51 candidate pairs and its kind guard rejects every one, because the
extractor gives the two forms of one entity different kinds (`#1822`).

## The shape, in the standard terms

Entity resolution is five stages and the names matter because the
literature uses them:

| stage | here |
|---|---|
| normalise | `key()`, then `typographic()`, then `undecorated()` |
| **block** | five signals, unioned. The stage that makes it tractable |
| compare | a feature vector per pair, name **and** relational |
| classify | the model, from a closed set, shown both sides |
| cluster | `cluster()` -- components, with what it inferred reported |

**Blocking recall is a hard ceiling.** Anything blocking drops, no
classifier recovers, so each blocker reports its own *pair completeness*
rather than one number for the union.

## Five blockers, because they fail differently

Measured over the six graphs:

```
signal            catches                        misses
edit distance     a one-letter variant           EVERY short-form alias
tail match        the short-form alias           nothing; it over-proposes
fold equality     printed decoration             anything not an exact fold
proximity         a nickname sharing NO words    needs mention positions
neighbour jaccard alias vs named-after           needs degree
```

**`proximity` is the strongest of them and the only one that can reach a
nickname.** Measured against 3,009 registry alias pairs on a second,
2.1M-word corpus: 48.0% pair completeness at a five-word window against
24.9% for the three name signals put together, and the union is 61.5%
because only 344 of its 1,444 finds overlap them. It needs an entity's
mention *positions*, which no graph here stores, so the caller supplies
them and the signal is inert without.

**`fold` is a bucket, so it is the only one that is not O(n^2)** -- and it
exists because the two name signals block on `key`, which strips neither a
count nor a gloss nor a label prefix. `undecorated` could fold 36 pairs
that were never *proposed*, so the fold was dead code until this blocker
fed it. Cost is +48 candidate pairs over the six graphs, 236 to 284.

**An exhaustive scan is what found it.** Every within-module pair, scored
by two signals, and the token-subset class came back at **22.8% pair
completeness** -- 609 pairs where one name's tokens are a proper subset of
the other's, of which `block` proposed 139. Reading a sample of 30 by hand
is what turned that into this change rather than a wider blocker: **only 9
of the 30 were duplicates at all.** The dominant miss is *type against
instance* -- a creature type against a named group of them -- which must
never merge, and several others are extraction defects (a whole quoted
letter stored as a name, a coordinated pair stored as one group, a figure
caption, a section heading).

So the subset signal is **not** added as a blocker. The mechanical shapes
inside it are, via `undecorated`, where the precision is checkable.

The edit blocker alone proposes 221 pairs and **misses all 51 tail pairs**,
because it bounds the length gap at 6 and a short form sits up to 22 away.
That is the hole Camille's own example names: a one-word alias and the
qualified phrase it belongs to.

And the relational signal separates what neither name signal can:

```
a plural and its qualified plural      jaccard 0.83, 0.67, 0.62, 0.46 ...
a deity and an object named after it   jaccard 0.00
median over all 51 tail pairs          0.11
```

A short form shares its referent's neighbourhood; a thing *named after*
something does not.

**One relational trap, measured.** 43 of the 51 tail pairs are directly
linked to each other -- but only because `derive()` builds co-occurrence
edges and the two forms appear in one quote. So adjacency scores ~84% and
means nothing; the Jaccard of the **rest** of the neighbourhood is the
signal, and `_neighbours` drops the pair's own edge for exactly this
reason.

## What is deliberately not here

**A correlation objective.** This section used to say clustering was not
built *because* transitivity breaks -- `A~B` and `B~C` with `A!~C` -- and
that PIVOT or a hierarchical cut was owed. `cluster()` now exists and the
premise was measured: **0 violations** over the six graphs, largest group
4 entities. So there is nothing for a correlation objective to correct,
and an approximation whose guarantee is never exercised would hide the day
it started mattering. `Clustering.violations` is the trigger; until it is
non-empty, components is the whole answer.

What the closure *does* do is **infer** -- 12 pairs inside a group that
nothing ever compared, and 1 it talked over as `unsure`. Reported, not
repaired.

**`kind` as evidence.** `#1822` is that the field is too noisy to carry the
decision, so the verifier is shown it and told it is unreliable.
"""
from __future__ import annotations

import itertools
import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from . import llm

#: Articles folded off the front. A leading "the" is never the difference
#: between two entities.
ARTICLES = re.compile(r"^(the|a|an)\s+")

#: How far apart two names may be, in edits, for the edit blocker. Two is
#: `#830`'s knee for quote grounding and the same order of magnitude is
#: right here: a spelling variant is one or two characters, and three lets
#: in short unrelated words.
EDITS = 2

#: The edit blocker needs a length bound or it is O(n^2) in full. **This is
#: also the hole it has**: a short-form alias sits up to 22 characters from
#: its long form, so the tail blocker exists to cover what this drops.
LEN_GAP = 6

#: Below this many characters an edit-distance match says nothing -- a
#: four-letter name is two edits from dozens of others.
FLOOR = 5

#: Neighbour overlap at which the relational blocker proposes a pair.
#: Deliberately low: this is *blocking*, so recall matters and the verifier
#: is what decides.
JACCARD = 0.15


def key(name: str) -> str:
    """The normalised form. For comparison only, never stored as the name."""
    text = unicodedata.normalize("NFKD", name)
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = ARTICLES.sub("", text.strip().lower())
    return " ".join(re.sub(r"[^a-z0-9 ]", " ", text).split())


#: A map key a module prints after a name -- `(T)`, `(W)`, `(D3)`. Applied
#: to the **raw** name, before `key` strips the brackets: once they are
#: gone the key is a bare trailing token indistinguishable from the ordinal
#: in `room 1`, and dropping *that* would fold two numbered rooms together.
MAP_KEY = re.compile(r"\s*\([A-Za-z0-9]{1,3}\)\s*$")

#: The four printed decorations `undecorated` strips. Each was read off an
#: exhaustive scan of every within-module pair, not guessed.
_LEADING_COUNT = re.compile(r"^\s*\d+\s+")
_PARENTHETICAL = re.compile(r"\s*\(([^)]*)\)\s*$")
_LABEL_PREFIX = re.compile(r"^[A-Za-z][A-Za-z ']{0,24}:\s*")
_LEADING_WORD = re.compile(r"^(old|the)\s+", re.I)

#: A bracket's contents that is a map label rather than a gloss: a short
#: letter/digit run, optionally a range. `(B)`, `(G1-G6)`; not `(Wisdom)`.
#: The range separator is an EN DASH as well as a hyphen, because the
#: modules print one -- written as the escape `\u2013` so `ruff`'s
#: ambiguous-character rule passes without narrowing the pattern to ASCII.
#: **At least one character is required**: written with every part
#: optional the pattern also `fullmatch`es the empty string, so `()` would
#: have counted as a map key and made two glosses "keyed apart".
_RUN = r"(?:[A-Za-z]{1,2}[0-9]{0,2}|[0-9]{1,2})"
_MAP_LABEL = re.compile(rf"{_RUN}(?:[-\u2013]{_RUN})?")

#: A name may carry a count, a prefix and a bracket at once, so the strip
#: repeats. Three is above the deepest seen (two brackets plus a count).
_STRIP_PASSES = 3

#: Endings that take `-es` rather than a bare `-s`.
SIBILANT = ("s", "x", "z", "ch", "sh")


def _singular(word: str) -> str:
    """Drop a plural ending, and nothing else.

    **The naive three-way -- `ies`/`es`/`s`, tried in that order -- is
    wrong and quietly so**, because `es` is not a suffix of every word
    ending in it: it took `stones` to `ston` and `caves` to `cav`, which
    stops two spellings of one creature folding together and reads as the
    fold simply missing them. Only a sibilant stem takes `-es`.
    """
    if word.endswith("ies") and len(word) > 4:
        return word[:-3] + "y"
    if word.endswith("es") and len(word) > 4 and word[:-2].endswith(SIBILANT):
        return word[:-2]
    if word.endswith("s") and not word.endswith("ss") and len(word) > 3:
        return word[:-1]
    return word


def typographic(name: str) -> str:
    """`key`, plus the map key and the plural -- the edit class's own fold.

    A stat-block header and the prose that fights it are held as two
    entities, and what separates them is almost never meaning: it is a
    plural, a capital, or the map key the module prints beside the name.

    Measured on the 40 hand-labelled edit pairs `decide` was **not** fit
    on -- see that function for why that set is the held-out one:

    ```
    rule                              merged   prec   recall   unsure
    decide() as shipped                14/15    93%      45%       25
    this fold, exact                   25/25   100%      81%       15
    this fold, within 2 edits          31/40    78%     100%        0
    ```

    **The edit slack is not taken**, though it reaches 100% recall: the
    nine pairs it adds are the nine `_numbered_apart` and `EDIT_SHARE`
    exist to refuse -- two numbered rooms, two numbered locations, `grain`
    against `grave`. A rule that undoes the blocker's refusals downstream
    is worse than no rule.

    **The control is that this merges nothing in the other class**: 0 of
    the 51 tail pairs, so it cannot over-merge a thing into the thing it
    is named after, which is the failure `referential` guards.
    """
    folded = key(MAP_KEY.sub("", name))
    words = folded.split()
    if words:
        words[-1] = _singular(words[-1])
    return " ".join(words)


def undecorated(name: str) -> str:
    """`typographic`, plus the four decorations a *printed* name carries.

    `typographic` folds a plural, a capital and a short map key, and the
    fold-equal class it finds is 50 pairs over the six graphs. Reading an
    exhaustive scan of every within-module pair showed four more shapes,
    each of which is page furniture rather than part of the name:

    | shape | example form |
    |---|---|
    | a leading count | `3 javelins` against the singular |
    | a parenthetical gloss | `… (Racial Power)`, `… (Wisdom)` |
    | a label prefix | `Channel Divinity: …` |
    | a leading article or `old` | `old … Road` against `… Road` |

    **Measured: this adds 36 merges to `typographic`'s 50, and all 36 were
    hand-read and are correct.** Three further candidates are refused by
    `keyed_apart`, and those three were the only wrong ones in the class --
    so the guard is not a precaution, it is the whole precision story.

    **Kept separate from `typographic` deliberately.** That function's
    100%/81% figures are measured against the held-out edit pairs and
    `decide` leans on them as its first test; folding more into it would
    retire a measured claim and replace it with an unmeasured one. Two
    folds also means each one's blocker is switchable, which is how every
    other signal here reports its own pair completeness.

    **Not an edit-slack fold.** The same argument `typographic` makes: the
    pairs slack would add are the ones `_numbered_apart` and `EDIT_SHARE`
    exist to refuse, and a rule that undoes the blocker's refusals
    downstream is worse than no rule.
    """
    text = name
    for _ in range(_STRIP_PASSES):     # a name may carry several at once
        stripped = _PARENTHETICAL.sub(
            "", _LABEL_PREFIX.sub("", _LEADING_COUNT.sub("", text))).strip()
        if stripped == text:
            break
        text = stripped
    return typographic(_LEADING_WORD.sub("", text))


def map_keys(name: str) -> set[str]:
    """Every bracketed map key the printed name carries, upper-cased.

    A bracket holding *words* is a gloss and not a key -- `(Racial Power)`
    is not a label on a map -- so only short letter-and-digit runs count,
    including a range like `G1-G6`.
    """
    found, text = set(), name
    while (match := _PARENTHETICAL.search(text)):
        inner = match.group(1).strip()
        if _MAP_LABEL.fullmatch(inner):
            found.add(inner.upper())
        text = text[:match.start()]
    return found


def keyed_apart(left: str, right: str) -> bool:
    """Both names carry map keys and they share none -- so two labelled
    things, not one thing written twice.

    **`_numbered_apart`'s argument, moved to brackets.** A module keeps two
    same-named groups apart on one map by the letter it prints beside each,
    so `(B)` against `(F)` is the distinction the page was most careful to
    draw -- and `undecorated` throws exactly that away in order to match
    the rest of the name.

    Measured on the exhaustive scan: of the 39 pairs `undecorated` folds
    and `typographic` does not, this refuses **3, and those 3 were the only
    wrong merges in the class.** 36 of 36 survive, hand-read.
    """
    a, b = map_keys(left), map_keys(right)
    return bool(a and b and not a & b)


def edits(a: str, b: str, cap: int = EDITS) -> int:
    """Levenshtein, abandoning once it is past `cap`. Returns `cap + 1`."""
    if a == b:
        return 0
    if abs(len(a) - len(b)) > cap:
        return cap + 1
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1,
                           prev[j - 1] + (ca != cb)))
        if min(cur) > cap:
            return cap + 1
        prev = cur
    return prev[-1]


@dataclass
class Pair:
    """Two entities a blocker thinks might be one, and why."""

    left: str
    right: str
    #: Which blockers proposed it. More than one is itself evidence.
    finders: tuple[str, ...] = ()
    edit: int = -1
    jaccard: float = 0.0
    shared: int = 0
    tail: bool = False
    #: Smallest word gap between a mention of one and a mention of the
    #: other, in one document. `-1` when no positions were supplied, which
    #: is **not** the same as "far apart" -- see `proximity`.
    distance: int = -1


def _neighbours(graph: Any) -> dict[str, set[str]]:
    """`id -> neighbour ids`."""
    return {e.id: {eid for _r, eid in e.links if eid in graph.entities}
            for e in graph.entities.values()}


def _jaccard(a: set[str], b: set[str], *, left: str, right: str) -> float:
    """Neighbour overlap, **with the pair's own edge removed**.

    43 of 51 tail pairs are linked to each other purely because
    `derive()` makes a co-occurrence edge and the two forms share a quote.
    Counting that would score ~84% on a signal carrying no information.
    """
    a = a - {right}
    b = b - {left}
    union = a | b
    return len(a & b) / len(union) if union else 0.0


#: An edit allowance as a share of the shorter name, on top of `EDITS`.
#:
#: `EDITS` is absolute, so two edits between two five-letter words is the
#: same allowance as two edits between two twenty-letter ones -- and at
#: five letters two edits is a different word. Measured by hand-labelling
#: 40 of the 213 pairs the edit blocker finds that no rule folds: this
#: removes **5 of the 9 false pairs at the cost of 1 of the 31 true ones**.
#: `#1838`.
EDIT_SHARE = 0.30

#: The trailing token of a name, when it is a bare number or single letter.
#: A map key (`(T)`) is stripped by `key` before this sees it, so what is
#: left is an ordinal a module numbers things with.
_TAIL_TOKEN = re.compile(r"[\s-]([0-9]+|[a-z])$")


def _numbered_apart(a: str, b: str) -> bool:
    """Same name, different trailing number -- so two numbered things.

    `room 1` and `room 2`, `location 27` and `location 29`. The edit
    blocker calls them one edit apart and they are the two things an
    adventure was most careful to keep separate.

    Measured on the hand-labelled sample: removes **4 of the 9 false pairs
    and 0 of the 31 true ones**, which is the cheapest refusal available
    here. `#1838`.
    """
    ma, mb = _TAIL_TOKEN.search(a), _TAIL_TOKEN.search(b)
    if not ma or not mb or ma.group(1) == mb.group(1):
        return False
    return a[:ma.start()] == b[:mb.start()]


#: Word gap within which `proximity` proposes a pair. Measured on the
#: second corpus against 3,007 registry alias pairs: five words reaches
#: 48.0% pair completeness for 27,720 candidates, and widening to 25 buys
#: 11 points for 3.2x the pairs. The knee is here.
PROXIMITY = 5


def proximity(positions: dict[str, list[tuple[str, int]]],
              window: int = PROXIMITY) -> dict[tuple[str, str], int]:
    """`(id, id) -> smallest word gap`, for pairs mentioned near each other.

    **The best blocker measured here, and it beats the name signals
    combined.** An alias is normally *introduced* beside the name it
    replaces -- "often referred to as X" -- so two forms of one entity sit
    a few words apart somewhere, however little their spellings share.
    On 3,009 registry alias pairs in the second corpus:

    ```
    signal                    pair completeness
    fold: undecorated equal                7.0%
    tail blocker                           8.6%
    edit blocker                          14.8%
    all three name signals                24.9%
    proximity, window 5                   48.0%
    name signals OR proximity 5           61.5%
    ```

    Only 344 of its 1,444 finds overlap the name signals, so it is
    **complementary, not a replacement** -- the union is worth 13 points
    over proximity alone.

    **It is nearly the opposite of the relational signal.** `_jaccard` asks
    whether two entities share *neighbours* and drops the pair's own edge,
    because adjacency is circular there -- 43 of 51 tail pairs are linked
    purely because both forms appear in one quote. This reads that same
    adjacency as the signal, which is what an appositive actually is.

    **Minimum, not mean, and minimum is frequency-sensitive** -- two forms
    mentioned hundreds of times will land near each other by chance. So it
    is controlled against random pairs matched on mention count:

    ```
    overall       true 48.0%   frequency-matched random 0.8%   62.7x
    both 51+      true 87.6%   frequency-matched random 10.1%   8.7x
    ```

    The lift survives in every bucket. Frequency does inflate the score
    where both forms are very common, which is the one band to distrust.

    `positions` maps an entity id to `(document, word index)` pairs. A
    caller with no positions passes nothing and this is inert -- a
    `distance` of `-1` means *unmeasured*, never *far*.
    """
    near: dict[tuple[str, str], int] = {}
    by_doc: dict[str, list[tuple[int, str]]] = {}
    for eid, places in positions.items():
        for doc, at in places:
            by_doc.setdefault(doc, []).append((at, eid))
    for spots in by_doc.values():
        spots.sort()
        for i, (at, eid) in enumerate(spots):
            for j in range(i + 1, len(spots)):
                other_at, other = spots[j]
                if other_at - at > window:
                    break
                if other == eid:
                    continue
                k = (min(eid, other), max(eid, other))
                d = other_at - at
                if k not in near or d < near[k]:
                    near[k] = d
    return near


def block(graph: Any, *, edit: bool = True, tail: bool = True,
          relational: bool = False, fold: bool = True,
          positions: dict[str, list[tuple[str, int]]] | None = None,
          window: int = PROXIMITY) -> list[Pair]:
    """Candidate pairs, unioned and labelled by which finder proposed them.

    Each blocker is switchable so its **own** pair completeness can be
    measured. A union's recall says nothing about which signal earned it.

    **`relational` is off by default, and that is a measured call rather
    than a doubt about the signal.** On a co-occurrence graph it is a strong
    *discriminator* and a poor *blocker*:

    ```
    jaccard >=   relational pairs   tail pairs kept
    0.15                   10910          23/51
    0.25                    4526          15/51
    0.35                    1336           9/51
    0.50                     757           7/51
    0.65                     369           5/51
    ```

    10,910 candidates is about fifteen hours of verification and still only
    23 of the 51 known tail pairs; tightening it to an affordable count
    throws away most of what it was meant to find. So the Jaccard is
    carried on **every** pair as a feature the verifier reads, and the
    candidate set comes from the two name signals -- 272 pairs, which is
    affordable.

    Turn it on when the graph has **typed** edges rather than
    co-occurrence. `RELATIONS` already names `based_at`, `led_by`,
    `enemy_of`, `faction_of` and nothing writes them (`#1814`), which is
    the real reason this signal is noisy here.
    """
    ents = [(e.id, key(e.name)) for e in graph.entities.values() if e.name]
    adj = _neighbours(graph)
    found: dict[tuple[str, str], Pair] = {}

    def note(i: str, j: str, finder: str, **fields: Any) -> None:
        a, b = sorted((i, j))
        got = found.get((a, b))
        if got is None:
            got = Pair(a, b)
            found[(a, b)] = got
        if finder not in got.finders:
            got.finders = (*got.finders, finder)
        for name, value in fields.items():
            setattr(got, name, value)

    for x in range(len(ents)):
        ix, kx = ents[x]
        for y in range(x + 1, len(ents)):
            iy, ky = ents[y]
            if not kx or not ky or kx == ky:
                continue
            if edit and min(len(kx), len(ky)) >= FLOOR \
                    and abs(len(kx) - len(ky)) <= LEN_GAP:
                d = edits(kx, ky)
                if d <= EDITS and not _numbered_apart(kx, ky) \
                        and d / min(len(kx), len(ky)) <= EDIT_SHARE:
                    note(ix, iy, "edit", edit=d)
            if tail:
                wx, wy = kx.split(), ky.split()
                # **No length bound here, which is the whole point.** The
                # edit blocker's bound is what loses this class.
                short_x = len(wx) == 1 and len(wy) > 1 and wy[-1] == kx
                short_y = len(wy) == 1 and len(wx) > 1 and wx[-1] == ky
                if short_x or short_y:
                    note(ix, iy, "tail", tail=True)
            if relational:
                a, b = adj.get(ix, set()), adj.get(iy, set())
                if len(a) >= 2 and len(b) >= 2:
                    j = _jaccard(a, b, left=ix, right=iy)
                    if j >= JACCARD:
                        note(ix, iy, "relational", jaccard=round(j, 3),
                             shared=len((a - {iy}) & (b - {ix})))

    if fold:
        # **A bucket, not a pairwise sweep.** Every other signal here is
        # O(n^2) over the module; an equal fold is a dict, so this one is
        # O(n) and its cost does not scale with the corpus.
        #
        # It exists because the two name signals block on `key`, which does
        # NOT strip a count, a gloss or a label prefix -- so the 36 merges
        # `undecorated` can make were never proposed to `decide` at all. A
        # downstream fold with no blocker to feed it is dead code, which is
        # what an exhaustive scan found it to be.
        buckets: dict[str, list[str]] = {}
        for e in graph.entities.values():
            if e.name:
                buckets.setdefault(undecorated(e.name), []).append(e.id)
        for folded, ids in buckets.items():
            if not folded or len(ids) < 2:
                continue
            for ix, iy in itertools.combinations(sorted(ids), 2):
                left, right = graph.entities[ix].name, graph.entities[iy].name
                if keyed_apart(left, right):
                    continue
                note(ix, iy, "fold")

    if positions:
        # **Only pairs whose BOTH ends are entities of this graph.** The
        # caller's position map may cover more than the graph holds.
        for (a, b), gap in proximity(positions, window).items():
            if a in graph.entities and b in graph.entities:
                note(a, b, "near", distance=gap)

    # Fill the features every pair should carry, whichever finder proposed
    # it -- a verifier shown a blank relational score cannot use it.
    by_id = dict(ents)
    for (a, b), pair in found.items():
        if pair.edit < 0:
            pair.edit = edits(by_id.get(a, ""), by_id.get(b, ""), cap=99)
        if not pair.jaccard:
            pair.jaccard = round(_jaccard(adj.get(a, set()), adj.get(b, set()),
                                          left=a, right=b), 3)
        if pair.distance < 0 and positions:
            # A pair a NAME signal proposed still wants its distance, or a
            # reader cannot tell "the blockers disagree" from "nobody
            # measured it". Widened well past the blocking window, because
            # here the question is how far apart they are and not whether
            # to propose them.
            gap = _closest(positions.get(a, ()), positions.get(b, ()))
            if gap is not None:
                pair.distance = gap
    return sorted(found.values(), key=lambda p: (p.left, p.right))


def _closest(left: Any, right: Any) -> int | None:
    """Smallest word gap between two position lists, or `None` if they
    never share a document."""
    spots: dict[str, list[int]] = {}
    for doc, at in left:
        spots.setdefault(doc, []).append(at)
    best = None
    for doc, at in right:
        for other in spots.get(doc, ()):
            gap = abs(other - at)
            if best is None or gap < best:
                if gap == 0:
                    return 0
                best = gap
    return best


#: What the verifier may answer. **`unsure` is deliberate.** Fellegi-Sunter
#: routes an ambiguous pair to clerical review rather than guessing, and a
#: verifier with no third option converts every hard pair into a silent
#: wrong merge or a silent miss.
VERDICTS = ("same", "different", "unsure")

#: Asked per pair. **A verbatim literal, never assembled.**
#:
#: It names `kind` as unreliable because `#1822` measured it so: the two
#: forms of one entity come back with different kinds often enough that a
#: guard reading the field folds nothing at all.
ASK = """\
You are told about two entries from one adventure's index. Decide whether
they are the same thing written two ways, or two different things.

same       one thing. A short form and its full form, a surname and a full
           name, a plural and the same plural qualified, a spelling
           variant.
different  two things, even when the names overlap. A god and an object
           named after that god. A person and the group they lead. A place
           and a building inside it.
unsure     the entries do not say enough to tell.

You are given each entry's name, what the adventure says about it, and how
much of their surroundings they share. Two entries that share most of
their surroundings are usually one thing; two that share none are usually
not, even when one name contains the other.

The "kind" field is unreliable -- the same thing is often filed under two
kinds -- so do not decide on it alone."""

SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "verdict": {"enum": list(VERDICTS)},
        "because": {"type": "string"},
    },
    "required": ["verdict"],
}


@dataclass
class Decided:
    """One verdict, with the evidence it was given."""

    pair: Pair
    verdict: str
    because: str = ""


@dataclass
class Run:
    """What a resolution pass did."""

    decided: list = field(default_factory=list)
    counts: dict = field(default_factory=dict)
    calls: int = 0
    seconds: float = 0.0
    unanswered: int = 0


def _about(graph: Any, eid: str, facts: int = 2) -> str:
    ent = graph.entities.get(eid)
    if ent is None:
        return ""
    said = [f.quote or f.text for f in ent.facts[:facts]]
    return (f"name: {ent.name}\n   kind: {ent.kind} (unreliable)\n   "
            + "\n   ".join(s[:220] for s in said if s))


def verifier(role: llm.Role | None = None) -> Any:
    """One pair in, one verdict out. `""` when the model is away."""
    from . import llm

    use: llm.Role = role if role is not None else llm.Role(
        model="qwen2.5:7b-instruct", temperature=0.0, max_tokens=250,
        num_ctx=8192, seed=7)

    def ask(graph: Any, pair: Pair) -> tuple[str, str]:
        told = (
            f"ENTRY A\n   {_about(graph, pair.left)}\n\n"
            f"ENTRY B\n   {_about(graph, pair.right)}\n\n"
            f"HOW MUCH OF THEIR SURROUNDINGS THEY SHARE: "
            f"{pair.jaccard:.0%} ({pair.shared} in common)\n"
            f"ONE NAME IS THE TAIL OF THE OTHER: "
            f"{'yes' if pair.tail else 'no'}"
        )
        try:
            got = llm.structured(
                use,
                [{"role": "system", "content": ASK},
                 {"role": "user", "content": told}],
                SCHEMA, tag="resolve")
        except llm.NoModel:
            return "", ""
        return str(got.get("verdict", "")), str(got.get("because", ""))

    return ask


def resolve(graph: Any, pairs: list[Pair], *, ask: Any = None,
            say: bool = True) -> Run:
    """Decide every pair. Nothing is merged here -- see `merge`."""
    import time

    ask = ask or verifier()
    out = Run()
    for n, pair in enumerate(pairs, 1):
        started = time.monotonic()
        verdict, because = ask(graph, pair)
        out.seconds += time.monotonic() - started
        out.calls += 1
        if not verdict:
            out.unanswered += 1
            continue
        out.counts[verdict] = out.counts.get(verdict, 0) + 1
        out.decided.append(Decided(pair, verdict, because))
        if say and n % 10 == 0:
            print(f"    {n}/{len(pairs)}  {out.counts}  "
                  f"{out.seconds:.0f}s", flush=True)
    return out


@dataclass
class Clustering:
    """Groups, plus everything the closure did that no decision said."""

    #: Entity ids, grouped. Singletons included, so every id appears once.
    groups: list[set[str]] = field(default_factory=list)
    #: Pairs inside a group that transitivity inferred -- never judged.
    inferred: list[tuple[str, str]] = field(default_factory=list)
    #: Pairs inside a group that `decide` sent to the adjudicator band.
    overridden: list[tuple[str, str]] = field(default_factory=list)
    #: Pairs inside a group that `decide` ruled `different`. **A violation.**
    violations: list[tuple[str, str]] = field(default_factory=list)

    @property
    def merging(self) -> list[set[str]]:
        """Only the groups that would actually fold something."""
        return [g for g in self.groups if len(g) > 1]


def cluster(verdicts: dict[tuple[str, str], str],
            ids: Iterable[str] = ()) -> Clustering:
    """Pairwise verdicts into groups, reporting what the closure invented.

    **Connected components, and that is a measured choice rather than the
    lazy one.** This module's own docstring argued for correlation
    clustering because transitivity breaks when `A~B` and `B~C` while
    `A!~C`. Measured over the six graphs at the current operating point:

    ```
    cluster sizes          124 pairs, 24 triples, 7 quads; largest is 4
    transitivity violations                                            0
    pairs inside a cluster nothing ever compared                      12
    pairs inside a cluster ruled `unsure`                              1
    ```

    **Zero violations, so there is nothing for a correlation objective to
    correct** -- PIVOT or a hierarchical cut would be machinery against a
    problem this data does not have, and an approximation algorithm whose
    3-approximation is never exercised is worse than components plus a
    check, because nothing would show when it started mattering.

    So the risk here is not contradiction, it is **silent inference**: the
    closure asserts 12 merges no decision supports and talks over one
    `unsure`. Both are reported rather than fixed, because the honest
    answer to "is this group one thing" is sometimes "nobody asked".

    **A violation is referred up, never repaired by guessing.** Which edge
    to cut is a judgement -- the weakest `same` on the path, or the whole
    group -- and the tree's rule is to refer a garbled case rather than
    pick. `violations` being non-empty is the signal that components has
    stopped being sufficient and the correlation objective is now owed.

    `verdicts` maps a sorted id pair to `same | different | unsure`. `ids`
    adds entities with no blocked pair at all, so they appear as
    singletons; without it a clustering silently covers only what blocking
    proposed.
    """
    parent: dict[str, str] = {}

    def find(x: str) -> str:
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for node in ids:
        find(node)
    for (left, right), verdict in verdicts.items():
        find(left), find(right)
        if verdict == "same":
            a, b = find(left), find(right)
            if a != b:
                parent[a] = b

    grouped: dict[str, set[str]] = {}
    for node in list(parent):
        grouped.setdefault(find(node), set()).add(node)

    out = Clustering(groups=list(grouped.values()))
    for members in out.groups:
        if len(members) < 2:
            continue
        for a, b in itertools.combinations(sorted(members), 2):
            match verdicts.get((a, b)):
                case "different":
                    out.violations.append((a, b))
                case "unsure":
                    out.overridden.append((a, b))
                case None:
                    out.inferred.append((a, b))
    return out


def merge(graph: Any, left: str, right: str) -> str:
    """Fold `right` into `left`, keeping its name as an **alias**.

    **The loser is never discarded.** `graph.reconcile`'s own note gives
    the reason -- nothing is lost if the rule is ever wrong -- and a
    verifier is a rule that will sometimes be wrong. Returns the surviving
    id.
    """
    keep, gone = graph.entities.get(left), graph.entities.get(right)
    if keep is None or gone is None or keep is gone:
        return left
    keep.facts += gone.facts
    keep.aliases = tuple(dict.fromkeys(
        (*keep.aliases, gone.name, *gone.aliases)))
    keep.links = tuple(dict.fromkeys((*keep.links, *gone.links)))
    del graph.entities[right]
    for name in (gone.name, *gone.aliases):
        folded = key(name)
        if folded:
            graph.index[folded] = keep.id
    return keep.id


#: A head noun followed by a reference to another entity. **Positional, not
#: a vocabulary.** A temple *of* a god, a symbol *of* a god, a quest *to*
#: do something: the head is the entity and the tail names a different one.
#: A title or an adjective in front of a name has no such head, so it is
#: one thing said longer -- which is the other half of the pattern.
REFERENTIAL = (" of ", " to ", ":")


def referential(long_name: str) -> bool:
    """Does the longer name point at another entity rather than qualify it?"""
    return any(token in long_name.lower() for token in REFERENTIAL)


def decide(pair: Pair, left_name: str, right_name: str, *,
           jaccard: float = 0.15) -> str:
    """`same | different | unsure`, from two free features.

    **This beat the model, measured, and the model was shown both
    features.** Scored on 51 hand-labelled tail pairs -- 19 same, 30
    different, 2 unsure:

    ```
    rule                                        acc    MCC    merge P/R
    always 'different' (the majority class)     59%  +0.000     0%/  0%
    the local 7B verifier                       61%  +0.170   100%/  5%
    jaccard >= 0.3                              73%  +0.441    82%/ 47%
    'X of Y' -> different, else jaccard >= 0.15 80%  +0.604    87%/ 68%
    'X of Y' alone                              80%  +0.652    67%/ 95%
    not 'X of Y' AND jaccard >= 0.25            76%  +0.535    91%/ 53%
    ```

    The verifier answered `different` to 18 of the 19 true `same` pairs --
    100% merge precision and **5% recall**, which is `reconcile`'s own
    failure mode in a new costume. `ASK` describes `different` with a vivid
    exemplar -- a god, and an object named after that god -- and most of these
    pairs superficially match it, so the model pattern-matched to the
    example rather than reading the evidence. That is this tree's
    "what the model is shown decides it" rule, paid for again.

    **The rule implemented here is the 87%/68% one, not the highest MCC.**
    A merge is destructive -- it folds one entity into another -- so merge
    *precision* is worth more than accuracy, and the jaccard term buys 20
    points of it for 27 of recall.

    **The `'X of Y'` feature was derived BY READING THESE 51 PAIRS while
    labelling them, so the figures above are fit on their own test set.**
    Both halves of that caveat have now been paid, and each came back
    differently:

    * **Held out.** The 40 edit-blocked pairs labelled for `#1838` are a
      set this rule was not drawn from. Merge *precision* generalises and
      improves -- **93%**, against 87% here. Merge *recall* does not:
      **45%**, against 68%, and 25 of the 40 land on `unsure`. The whole
      loss is the jaccard term, which is why `typographic` now runs ahead
      of it.
    * **Relabelled.** The same 51 tail pairs, labelled independently and
      blind to this docstring, come out **14 same / 37 different** where
      the labels behind the table above were 19 / 30 / 2. Scored against
      that second set this rule merges at **60%** precision, not 87%.

    So the ordering of the candidate rules is reproducible and **the
    precision figure is not** -- it moves 27 points on who labelled the
    pairs. Quote the ordering; do not quote 87%.

    `referential` is also **inert on the edit class**: it fires on 0 of
    those 40 pairs. It is a tail-class rule, and a pair's `finders` is
    what says which class it is in.

    **The labels behind the table above were never written down**, only
    summarised here, so that measurement cannot be re-run. The two sets
    that can are `modules/tail-truth.json` and `modules/resolve-truth.json`
    -- both git-ignored and keyed by digest, so neither carries a name.
    """
    if keyed_apart(left_name, right_name):
        # **Before the equal fold, because it has to beat it.** Two names
        # carrying disjoint map keys are the two things the page was most
        # careful to separate, and every fold here drops the bracket in
        # order to match the rest of the name. `_numbered_apart` makes the
        # same call for a trailing number and the blocker applies it; this
        # is the bracketed half, applied here so a pair reaching `decide`
        # from any blocker gets it, not only from `fold`.
        return "different"
    if typographic(left_name) == typographic(right_name):
        # **First, and `referential` is the test it has to beat.** An equal
        # fold means the two are one name modulo a plural, a capital and a
        # map key -- and `X of Y` against `Y` cannot fold equal, because
        # that shape needs different word counts. So an equal fold where
        # `referential` also fires is a shrine written with a plural
        # against the same shrine written without one: one place, spelled
        # twice. Ruling `different` there was a live defect, found by a
        # plant that failed to redden.
        #
        # The jaccard cannot see this class at all. A singular and its
        # plural are two entities nothing ever linked, so 17 of the 31 true
        # pairs in the held-out set scored under the threshold and went to
        # `unsure` -- a dead end, the verifier measuring 5% merge recall.
        return "same"
    if undecorated(left_name) == undecorated(right_name):
        # **The same argument one decoration further out, and it has to sit
        # here rather than below `referential` for the same reason.** A
        # count, a gloss, a label prefix and a leading article are printed
        # furniture; two names equal once they are off are one name written
        # twice.
        #
        # Found by measuring, not by reading: `fold` was proposing these 36
        # pairs and `decide` had no rule for them, so 21 fell through to
        # `unsure` and 2 to `different` -- a blocker feeding a classifier
        # that cannot act on what it is handed. **A new blocker owes a
        # decision rule, or it only adds candidates to adjudicate.**
        #
        # `referential` is one of the 2 it got wrong: a `Prefix: X of Y`
        # against `X of Y` fires it, and they are plainly one thing, which
        # is why this cannot go after it.
        return "same"
    long_name = max((left_name, right_name), key=len)
    if referential(long_name):
        return "different"
    if pair.jaccard >= jaccard:
        return "same"
    # **Not `different`.** Fellegi-Sunter's third bucket: an ambiguous pair
    # goes to review rather than being guessed, and a two-way classifier
    # turns every hard pair into a silent wrong merge or a silent miss.
    return "unsure"
