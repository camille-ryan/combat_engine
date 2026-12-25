#!/usr/bin/env python
"""Has a printed name got into the repository?

    uv run scripts/leaks.py             every tracked file
    uv run scripts/leaks.py --specs     every spec an author is shown
    uv run scripts/leaks.py --history   commit messages, and issue text

The engine holds ids. Names live in `localization/names.json`, which is built
from your own copy of the compendium and is not committed. This is what holds
the repository to that -- it reads every name the compendium has and looks for
each one in every tracked file.

Exits non-zero on a find, so it can gate a commit.

**`--specs` checks the other half, and for a long time nothing did.** The
tracked files are what ships; the `spec` columns in `game.db` are what an
authoring agent is actually *shown*, and a name reaching one of those has
gone exactly where this whole arrangement exists to keep it from going.
Nothing caught it because `game.db` is gitignored and so is not a tracked
file. It was invisible until items and feats arrived -- a feat's Special
line is usually about another feat, and a set names its members -- and
then it was 143 rows at once.

`etl/build.py`'s two cross-reference passes are the fix; this is what
says whether they worked.

Matching is by whole word sequence, longest first. Two words or more is
reported outright: "stone hurler" turning up in a source file is never a
coincidence.

One-word names are the hard part, and a hand-kept list of exceptions is the
wrong answer -- abilities are called `Turn`, `Move`, `Split` and `Shift`, and
that list would need feeding forever. So the rule comes out of the data
instead: **a word used as a name by many different rows is vocabulary, not a
name.** `Bite` names hundreds of stat blocks and identifies none of them; an
invented-sounding one names a single row. Nothing to maintain, and it adapts on its own to
whichever build of the compendium you have.

**A race's name is the exception to that**, and needs the line it sits on
to be told apart. `Elf`, `Human`, `Drow` and `Goblin` are races, are
dictionary words, and are also the type word a stat block prints -- so the
rule above waives all of them, and 82 racial cards printed their race's
name to authors with nothing saying so. See `names_a_race` in
`etl/sanitise.py` for where the line decides.
"""

from __future__ import annotations

import contextlib
import functools
import hashlib
import json
import pathlib
import re
import sqlite3
import subprocess
import sys
import unicodedata
from pathlib import Path

from combat_engine.db import GAME, ROOT, SOURCE, game, localisation
from combat_engine.etl.sanitise import (
    ALLOWED,
    COMMON_ENOUGH,
    RULES_TERMS,
    SHORTEST,
    ordinary,
)
from combat_engine.etl.sanitise import (
    identifies as _sanitise_identifies,
)
from combat_engine.etl.sanitise import (
    vocabulary as vocabulary,
)

#: The exit code for "the question could not be asked", which is not a pass.
#:
#: **All five walks here used to return 0 with no vocabulary** -- `cited`,
#: `specs`, `_cited_in_specs`, `history` and `main`, the tree-wide gate
#: itself. That is the one degradation this instrument must not have: the
#: names rule is the only absolute one in the project, and a missing
#: `localization/names.json` turns every walk into a no-op that prints one
#: line and succeeds.
#:
#: It is reachable without any deliberate act. `#1207`: symlinking the main
#: checkout's `.venv` into a worktree re-points the shared editable install
#: at the worktree's `src`, which moves `db.ROOT`, which is where
#: `names.json` is looked up -- and a worktree has no `localization/`. A
#: commit message was gated in that state and passed unchecked.
#:
#: 3 rather than 1, because the run did not *fail* -- it was never
#: performed. `check.py` reads this as `NOTHING_IN_SCOPE`, marks the
#: instrument SKIP and **withholds "all instruments clean"**, which is the
#: treatment an unreachable `gh` already gets. A red would be a lie about
#: the tree; a silent 0 was a lie about the check. #1207.
NOTHING_IN_SCOPE = 3

#: Terms the publisher has declared Product Identity, which must never be
#: waived as ordinary vocabulary. Git-ignored, beside `names.json`.
GUARDED_FILE = ROOT / "localization" / "product_identity.txt"


@functools.lru_cache(maxsize=1)
def _guarded() -> tuple[str, ...]:
    """Printed phrases that are names however ordinary their words are.

    **`identifies()` waives a two-word name made of two ordinary words**, and
    says so in its own docstring: *"a genuine two-word name made of two
    ordinary words is now missed. That is the trade."* The waiver is right in
    general -- a card is very often named for the thing it does, so a rules
    sentence says the same words by accident -- and it is wrong for a phrase
    whose *pairing* is a coinage.

    Measured against the 5e SRD's Section 1(e) declaration, which enumerates
    twelve creature terms the publisher claims by name: **six of the twelve
    are invisible here**, every word of each being in the system dictionary.
    Ten of the twelve are live content in this corpus. None is in a tracked
    file today, so this closes a latent hole rather than a live breach.

    **The file is git-ignored and that is not incidental.** A list of guarded
    names in a tracked file would be the gate leaking the thing it guards --
    the densest possible instance of the one rule. It sits beside
    `names.json`, is supplied the same way, and is absent on a fresh clone.

    **Absent is reported, never silently skipped.** `_guarded_status()` is
    what says so. A sub-check that quietly does nothing is the fault this
    file's `NOTHING_IN_SCOPE` exists for.

    **This is the gate only, not the scrubber.** `identifies()` is shared
    with `etl/build.py`, so hooking it there would move every spec and owe a
    rebuild and a wide sweep. Teaching the ETL to substitute these is the
    larger, costed half and is not this.
    """
    if not GUARDED_FILE.exists():
        return ()
    out = []
    for line in GUARDED_FILE.read_text().splitlines():
        term = line.strip()
        if term and not term.startswith("#"):
            out.append(term.lower())
    return tuple(out)


def _guarded_status() -> str:
    """One line saying whether the guarded list is in play, for every walk."""
    terms = _guarded()
    if not terms:
        return (f"guarded terms: NONE LOADED -- {GUARDED_FILE.name} is absent, "
                f"so a Product Identity phrase made of ordinary words is "
                f"waived as it was before")
    return f"guarded terms: {len(terms)} loaded, never waived"


def _is_guarded(name: str) -> bool:
    """Is this name, or any phrase inside it, a guarded term?

    Substring on a word boundary rather than equality, because the corpus
    names a creature family in many ways and the guarded term is the part
    the publisher claims.
    """
    low = f" {_fold(name).lower()} "
    return any(f" {t} " in low or low.strip() == t for t in _guarded())


def _identifies(
    name: str, refs: list[str], rules: set[str], context: str = ""
) -> bool:
    """`sanitise.identifies`, with the guarded list consulted first.

    Wrapped here rather than in `sanitise` so the ETL's substitution is
    unchanged -- see `_guarded()`.
    """
    if _is_guarded(name):
        return True
    return _sanitise_identifies(name, refs, rules, context)


#: Rules terms the engine is entitled to say. A game system cannot be
#: trademarked, so the words that *are* the mechanics -- dazed, combat
#: advantage, saving throw -- are not what this script is protecting. Proper
#: names are. Somebody published an ability called "Bloodied", which is why
#: this list has to exist at all.
#:
#: Most of it is generated from the engine's own enumerations, so a condition
#: added to `types.py` is allowed here the moment it exists and this file
#: never needs editing for it.
CORE = set(RULES_TERMS)


#: Component words that are a **ref slug today**, each waiting on the issue
#: that removes it. Not an allow-list of coincidences -- every one is a real
#: printed name sitting in a real identifier, and the entry records which piece
#: of work takes it out.
#:
#: Hand-kept on purpose, and the opposite way round from the lists `lint.py`
#: warns about. A *derived* exemption -- "excuse any word used as a ref slug" --
#: would be self-fulfilling: the next author to mint a ref from a printed name
#: would be excused by the act of doing it, which is precisely what this pass
#: exists to report. A named list cannot do that.
#:
#: **A stale entry is a failure.** If a word here stops appearing, the work
#: landed and the entry is dead weight, so `main` says so and exits non-zero --
#: the discipline `todo.py` applies to a marker whose symbol has arrived. It
#: earned its keep immediately: `weaponmaster` was in here until the first run
#: pointed out that build words already come off the source's own `Class` name,
#: parentheses included, so `_type_words` excuses it and the entry was dead.
DEFERRED = {
    "battlerager": "#339 -- a sub-option name used as a BUILDS key",
    # Found by `_components` the moment it stopped deferring to a
    # `common_word` seat. The same shape as the entry above and the same fix:
    # it is a `BUILDS` key, `c.build(...)` gates content rows on it, and
    # renaming it is the re-model rather than an edit. #462 found it, #339
    # removes it.
    "thunderborn": "#339 -- a sub-option name used as a BUILDS key",
}

#: Specs whose hit is a **positional heading**, per `(table, ref)`, with the
#: reason. The same discipline as `DEFERRED` above and for the same reason: a
#: listed row that stops hitting is a failure, because the entry has gone
#: stale, and a row that is not listed is a failure because it is new.
#:
#: Why these are not leaks, which is the part worth not re-deriving. A build's
#: class page labels a "choose one of the following" group by **where it
#: falls** -- the heading over the nine domain features is the words *level 5
#: domain feature* -- so `identifies` sees a four-word phrase, finds no word
#: invented, and reports it on length alone. The feat below prints the same
#: four words meaning *whichever of the nine the character took*, so the
#: heading's ref is not what the sentence means: substituting it would be
#: **wrong**, not merely unnecessary. The group's ref names the heading; the
#: nine sub-options under it are the rows a feat is gated on.
#:
#: So the matcher is right to find them and the swap would be wrong, which is
#: why this is a baseline rather than a widening of `identifies`. #494 set a
#: budget ceiling on tuning the name search and this is the cheap side of it.
#: Found by #584, which imported the nineteen classes that had never had their
#: features read -- the headings did not exist to collide with before.
SPEC_KNOWN = {
    ("feat", "f3589"): "#584 -- a positional group heading, not the row meant",
    ("feat", "f3590"): "#584 -- a positional group heading, not the row meant",
    ("feat", "f3591"): "#584 -- a positional group heading, not the row meant",
    # **Eight real findings, surfaced the first time the guarded list ran**
    # and not waived away: each spec prints a Product Identity creature name
    # in clear, and a spec reaches an authoring brief verbatim.
    #
    # They are here **by ref and never by name**, which is the whole reason
    # this baseline is keyed on `(table, ref)` -- writing the phrase would
    # be the gate leaking the thing it guards.
    #
    # **Listed rather than fixed, because the fix is not cheap.** The ETL
    # misses them for the same reason the gate did: `build.py` shares
    # `sanitise.identifies`, whose two-ordinary-word waiver is what lets
    # these through. Teaching the scrubber the guarded list fixes all eight
    # at source and moves every spec, so it owes a rebuild and a wide sweep.
    # That is the costed half and it is #1753.
    ("monster_power", "m4806a4"): "#1753 -- PI name, scrubber waives it",
    ("monster_power", "m4806a5"): "#1753 -- PI name, scrubber waives it",
    ("companion", "comp:38"): "#1753 -- PI name, scrubber waives it",
    ("companion_power", "comp:38a0"): "#1753 -- PI name, scrubber waives it",
    ("trap", "t:92"): "#1753 -- PI name, scrubber waives it",
    ("trap", "t:106"): "#1753 -- PI name, scrubber waives it",
    ("trap", "t:447"): "#1753 -- PI name, scrubber waives it",
    ("associate", "x10_54"): "#1753 -- PI name, scrubber waives it",
}

#: Read once each. `_components` asks them per candidate word.
_DICT: frozenset[str] | None = None
_TRUSTED: frozenset[str] | None = None

SKIP_DIRS = {".git", ".venv", "node_modules", "__pycache__", "data", "localization"}

# Longest printed name, in words, set by `_index`. Read by `_hits` to size
# its n-gram window. A literal here left every name above the literal
# unreachable, silently -- see `_index`.
_NGRAM_CAP = 1

#: Names holding punctuation, keyed by first segment -> (all segments, key).
#: Reported when every segment is on the line. Set by `_index`; see
#: `_segments` for why a name cannot simply be one phrase.
_SEGMENTED: dict[str, list[tuple[tuple[str, ...], str]]] = {}

#: The same names as a flat key set, and the longest of them in words.
#: `_hits`'s second pass needs a span across segments, not within one.
_SEGMENTED_KEYS: frozenset[str] = frozenset()
_NGRAM_SPAN = 1
TEXT_SUFFIXES = {".py", ".md", ".js", ".css", ".html", ".json", ".toml", ".txt", ".sql"}


def _index(names: dict) -> tuple[dict[str, list[str]], dict[str, str]]:
    """Every printed name, keyed so `_hits` can actually find it.

    **Hyphens normalise to spaces, on both sides.** `_hits` captures a run of
    prose with `[a-z' -]` and then splits it into words with `[a-z']+`, so a
    hyphen is a letter to the first regex and a boundary to the second: the
    only thing it can ever produce is a space-joined n-gram. Keying on the
    printed spelling therefore made **578 hyphenated printed names unmatchable
    by construction** -- not missed through a judgement call, unreachable. #336.

    Normalising the key rather than teaching `_hits` about hyphens is the
    smaller change and loses nothing: a file that writes the name with a space
    where the compendium writes a hyphen is just as much a leak, and this
    catches that too.

    **And a third time, for every other punctuation mark.** A hyphen was not
    special: `_hits` builds its phrases with `[a-z']+` joined by single spaces,
    so *no* key holding a character outside that class could ever compare
    equal. 638 keys were unmatchable and **247 of them fired nothing at all**
    when planted verbatim in plain prose -- 150 because the printed name holds
    a comma or a parenthesis, the rest a colon, slash, ampersand, quote or
    bracket. Found by planting a name in a new table's spec and watching
    `--specs` report clean, which is the plant-test rule earning its keep: the
    plant was a bad one, and chasing why found a real gap rather than a bad
    plant. #493.

    So the key is now built the *same way `_hits` builds a phrase*, which is
    the invariant that was missing all three times. Collapses 11 keys onto 10
    and loses nothing -- both refs land on the one key.

    Returns the lookup, and beside it the printed spelling of each key, so a
    finding can quote what the compendium prints rather than the normalised
    form a reader would then go looking for in vain.
    """
    global _NGRAM_CAP, _SEGMENTED, _SEGMENTED_KEYS, _NGRAM_SPAN
    index: dict[str, list[str]] = {}
    printed: dict[str, str] = {}
    segmented: dict[str, list[tuple[tuple[str, ...], str]]] = {}
    widest = 1
    for ref, entry in names.items():
        name = (entry.get("name") or "").strip().lower()
        if len(name) <= 2:
            continue
        segments = _segments(name)
        if not segments:
            continue
        key = " ".join(segments)
        index.setdefault(key, []).append(ref)
        printed.setdefault(key, name)
        if len(segments) > 1:
            segmented.setdefault(segments[0], []).append((segments, key))
        widest = max(widest, *(len(seg.split()) for seg in segments))
    _SEGMENTED = segmented
    _SEGMENTED_KEYS = frozenset(key for segs in segmented.values() for _, key in segs)
    # Both derived, never literals. A fixed `6` left every 7-word name
    # unreachable -- the same by-construction hole as the hyphen, counted a
    # third time. `_NGRAM_CAP` sizes the within-a-run pass, so it is the
    # longest **segment**; `_NGRAM_SPAN` sizes the across-punctuation pass,
    # so it is the longest whole **name**.
    _NGRAM_CAP = widest
    _NGRAM_SPAN = max((len(k.split()) for k in _SEGMENTED_KEYS), default=1)
    return index, printed


def _segments(name: str) -> tuple[str, ...]:
    """A printed name as the word-runs `_hits` can actually match.

    **Punctuation is a boundary on the line and so has to be one here.**
    `_hits` captures runs with `[a-z' -]` precisely so it does not read across
    an opening bracket -- without that, every `def <verb>(self` pair looked
    like a two-word name. The consequence nobody drew: a *name* holding a
    comma, parenthesis, colon, slash or ampersand can never appear inside one
    run either, so no amount of normalising the key reaches it. Normalising
    the key alone moved the unreachable count 247 -> 229.

    So a name is a **tuple of segments**, and `_hits` reports it when every
    segment is on the line. That keeps the no-reading-across-brackets rule
    exactly as it was -- each segment still has to sit inside a single run --
    while making the whole name reachable. #493.
    """
    folded = _fold(name).replace("-", " ")
    return tuple(
        " ".join(words)
        for chunk in re.split(r"[^a-z' -]+", folded)
        if (words := re.findall(r"[a-z']+", chunk))
    )


def _fold(text: str) -> str:
    """Letters outside ASCII, made matchable on both sides.

    **The hyphen bug again, and much larger.** `_hits` captures prose with
    `[a-z']`, which is ASCII, so a printed name holding any other letter was
    **unmatchable by construction** -- not missed through a judgement call. 332
    of 32,371 printed names hold one, and 323 of those are the *curly*
    apostrophe the compendium actually prints, U+2019, where this file's regex
    reads the straight one. Six hold `û` and five `é`.

    That is a hole in both halves of the check at once: neither a tracked file
    nor a spec could be caught printing any of those 332 names. Found by reading
    a monster ability brief that printed an accented name at a full `--specs`
    run reporting clean.

    Normalising is the same remedy the hyphen took, and for the same reason: a
    file writing the straight apostrophe where the compendium writes the curly
    one is just as much a leak, so folding catches that too.
    """
    import unicodedata

    # Escaped rather than written literally: ruff's RUF001 refuses an ambiguous
    # character in a string, and it is right to -- these are invisible in a diff.
    swapped = text.replace("\u2019", "'").replace("\u02bc", "'")
    flat = unicodedata.normalize("NFKD", swapped)
    return "".join(ch for ch in flat if not unicodedata.combining(ch))


def _type_words() -> set[str]:
    """Words the engine asks a creature *by*, which are never a name here.

    A race's name, a creature's kind, its role and its origin are printed
    beside the numbers because they are mechanical -- `is_kind("<type>")` is a
    real query and "the <type> shifts 1 square" is a rules sentence. The
    single-word pass already waives all of these through `names_a_race`; the
    component pass below needs the same list, because the identifying half of a
    two-word creature name is very often its type.

    **Read off the database, never listed.** Nothing in this file should have to
    spell a name in order to excuse it, which is the trap `_slot`'s allow-list
    in the ETL was written to avoid.

    **Class and build names are in here, and that is a deferral rather than a
    decision.** Of 28 distinct class values only three are invented compounds
    this pass would report; the other 25 are ordinary English. A class name is
    also the content tree's primary mechanical key -- `cls=`, the `cf:` refs, 27
    directories, 6,070 sites -- so the fix is to give `class` the compendium id
    it already has and never uses, which is #339. Until that lands these are
    excused, because a permanently red `leaks.py` is a check nobody reads.
    """
    out: set[str] = set()
    # **The build the class page prints in parentheses** -- "Fighter
    # (Weaponmaster)" -- is a key in `chargen.BUILDS` and inside 76 `cf:` refs,
    # so it is load-bearing exactly as a class name is. Read from the source's
    # own Name column, which is where the slug came from in the first place.
    with (
        sqlite3.connect(f"file:{SOURCE}?mode=ro", uri=True) as src,
        contextlib.suppress(sqlite3.OperationalError),
    ):
        for (name,) in src.execute("SELECT Name FROM Class"):
            for word in re.findall(r"[a-z']{3,}", (name or "").lower()):
                out.add(word)
    db = game()
    # **A weapon's name is mechanics**, which this project settled long before
    # #339: thirty of them are in `sanitise.RULES_TERMS` and none has an entry
    # in `names.json` at all. So the `slug` column joins the type words -- and
    # that is only askable now that the slug is a column rather than the ref.
    for table, column in (("monster", "kind"), ("monster", "role"),
                          ("monster", "origin"), ("class", "name"),
                          ("weapon", "slug")):
        try:
            rows = db.execute(f"SELECT DISTINCT {column} FROM {table}").fetchall()
        except sqlite3.OperationalError:
            continue  # The table or column is absent from an older build.
        for (value,) in rows:
            low = (value or "").lower().strip()
            # **The whole value as well as its words.** The word split is what
            # takes the parentheses off a stat block's sub-type, and it also
            # takes a hyphen off -- so a hyphenated weapon slug went in as two
            # halves and the hyphenated word itself was still reported.
            if len(low) >= 3:
                out.add(low)
            for word in re.findall(r"[a-z'-]{3,}", low):
                out.add(word.strip("-"))
                # **And the halves of a hyphenated one.** The regex above keeps
                # the hyphen, so a two-part slug went in whole and its parts did
                # not -- and a *part* is what the component pass reports, which
                # is the only reason this list exists. One such slug was still
                # being flagged after the whole value was added.
                for part in word.split("-"):
                    if len(part) >= 3:
                        out.add(part)
    for ref, entry in localisation().items():
        if ref.startswith("r") and ref[1:].isdigit():
            for word in re.findall(r"[a-z']{3,}", (entry.get("name") or "").lower()):
                out.add(word)
    return out


#: A name the build made from a theme's: `x7_872f0`, `x7_915f0b`, `x7_872f5`. #2010.
_MADE_FROM_A_THEME = re.compile(r"^(x7_\d+)f\d+[a-z]?$")


def _components(names: dict, rules: set[str]) -> dict[str, list[str]]:
    """Words that only ever appear *inside* a printed name, never as one.

    The whole-name index cannot reach these by construction -- `_hits` looks a
    phrase up and the phrase is never a key -- so a subclass, a build, a named
    entity or a hyphenated half is invisible to every other pass. **6,801 words
    of six characters or more are in this shape.** #338.

    Four tests, and the third is what makes it usable at all:

    * **long enough**, `SHORTEST`, as the lone-word rule already requires;
    * **rare enough**, naming at most `COMMON_ENOUGH` printed names, because a
      word inside hundreds of names identifies none of them;
    * **not an ordinary word**, inflections included -- `sanitise.ordinary`.
      Without the inflections this reports 141 words and nearly all of them are
      English that some printed name happens to contain;
    * **not a type word** the engine asks by -- `_type_words`.

    Measured on this corpus: 141 candidates present in the tree before the
    inflection test, 46 after it, 11 after the type words, and the remainder are
    the ref-naming issues #339 and #341 already describe, held in `DEFERRED`.
    """
    whole = {(e.get("name") or "").strip().lower() for e in names.values()}
    inside: dict[str, set[str]] = {}
    for ref, entry in names.items():
        name = (entry.get("name") or "").strip().lower()
        for word in re.findall(r"[a-z][a-z'-]*", name):
            if len(word) >= SHORTEST and word not in whole:
                # Counted as the theme's own, or a word in one theme's name would
                # look common, and `COMMON_ENOUGH` would let it through.
                inside.setdefault(word, set()).add(_MADE_FROM_A_THEME.sub(r"\1", ref))
    types = _type_words()

    def excused(word: str) -> bool:
        # **The possessive comes off before the comparison.** The type list
        # holds `battlemind`; the corpus writes `battlemind's`, which is the
        # form a two-word name leaves behind. Without this the exemption misses
        # every possessive and reports the class names it exists to excuse.
        bare = word
        for suffix in ("'s", "s'", "'"):
            if bare.endswith(suffix) and len(bare) > len(suffix) + 2:
                bare = bare[: -len(suffix)]
                break
        return bare in types or word in types or bare in ALLOWED

    # **`rules` does not get to overrule the three tests above it**, and that
    # was silencing this walk for exactly the words it exists to find.
    #
    # `vocabulary()`'s fourth source is "every word appearing on at least a
    # handful of compendium pages", and #337 already found that route hands
    # proper nouns to this script as English. The guard it added -- in
    # `build._common_words` -- asks whether a word is the **whole** printed
    # name of a few rows, so a word that only ever appears *inside* a longer
    # name is never tested and keeps its seat. Measured: 93 constituent words
    # are seated that way, and **26 of them pass every other test here** and
    # were excluded by `word not in rules` alone. All 26.
    #
    # So the seat is evidence about *frequency*, and by this point the walk has
    # already established the word is rare and not an ordinary word in any
    # inflection. Deferring to the seat lets the weaker test win. A word that
    # **is** in a dictionary keeps its exemption, which is what preserves the
    # cases `_common_words`' own comment is careful about -- an ordinary word
    # some row happens to be called.
    #
    # Load-bearing: it reports a sub-option name that has been a `BUILDS` key
    # with this check green since it was written. #462.
    return {
        word: sorted(refs)
        for word, refs in inside.items()
        if len(refs) <= COMMON_ENOUGH
        and word not in _trusted_vocabulary()
        and word not in ALLOWED
        and not excused(word)
        and not ordinary(word)
    }


def _trusted_vocabulary() -> frozenset[str]:
    """`vocabulary()` minus the one source that cannot be trusted here.

    Three of `vocabulary`'s four sources answer "is this ordinary or
    mechanical" honestly: the system dictionary, the engine's own enumerations,
    and the hand-written `RULES_TERMS`. The fourth is **word frequency across
    compendium pages**, and #337 already found that it hands proper nouns to
    this script as English -- a deity is named on every page that invokes it.
    `build._common_words` guards against that by refusing a word that is the
    **whole** printed name of a few rows, which is why a word appearing only
    *inside* longer names is never tested and keeps its seat.
    
    So this walk asks the three it can trust and ignores the fourth. Measured:
    93 constituent words are seated by frequency alone and 26 of them pass
    every other test here.

    **Not simply "is it in a dictionary"**, which was the first attempt and was
    too blunt: it overrode `RULES_TERMS` as well, and re-reported an armour
    band that is deliberately listed there. The corpus half is the untrusted
    one; the hand-written half is the most trusted thing in the file.
    """
    global _TRUSTED
    if _TRUSTED is None:
        from enum import EnumMeta

        from combat_engine.engine import types

        out = {w.lower() for w in RULES_TERMS} | {w.lower() for w in ALLOWED}
        for name in dir(types):
            member = getattr(types, name)
            if isinstance(member, EnumMeta):
                for item in member:
                    if isinstance(item.value, str):
                        out.add(item.value.lower().replace("_", " "))
                    out.add(item.name.lower().replace("_", " "))
        out |= set(_dictionary())
        out |= _property_words()
        out |= _implement_words()
        _TRUSTED = frozenset(out)
    return _TRUSTED


def _implement_words() -> frozenset[str]:
    """The eight implement **category** words, by the engine's own table.

    `#1633`. `items/implement_d.py` carries one implement's printed name
    four times, every one inside a `trigger=` string -- which is tier 1 by
    `#447`, because a `trigger=` is what the page renders. `--cited` found
    them the moment that file cited a base item's ref, and the question is
    whether the word is a name at all: it is also the engine's own
    category, stored as a ref fragment (`w:ki-focus`), as a
    `Weapon.group`, and in `game.db`.

    Camille, asked directly, 2026-11-28:

    > *"mechanical words. they are fine."*

    So they are seated, as a class, the same way `_property_words` seats
    the printed property words and for the same reason: read off
    `chargen.IMPLEMENTS` rather than added to `RULES_TERMS`, which
    `sanitise.py` reads at two sites that decide what counts as a mechanic
    **while scrubbing** -- so a word added there owes an A/B over every
    item page and a word read here cannot move a character of a spec.

    Measured: nine words between the refs, the slugs and the groups, of
    which exactly **one** was not already trusted -- the first half of the
    one two-word category, `w:ki-focus`. The other seven are ordinary
    English and the dictionary had them, so the cost of this ruling being
    wrong is one word.

    **Named by its ref and not spelled out**, because the two-word form is
    also `i270`'s printed name and the first draft of this docstring
    quoted it -- caught by this very script, one run later. The memory on
    prose explaining the names rule being where the rule gets broken, with
    this file as the example.
    """
    from combat_engine import chargen

    out: set[str] = set()
    for ref, arm in getattr(chargen, "IMPLEMENTS", {}).items():
        out.add(ref.split(":", 1)[-1].replace("-", " "))
        for field in ("slug", "group"):
            value = str(getattr(arm, field, "") or "")
            if value:
                out.add(value.replace("-", " "))
    # The constituents too, because a multi-word phrase is only waived when
    # **every** word in it is trusted -- the exact shape `#1584` found with
    # `Empowered Crit`, where `crit` alone kept the phrase red.
    for phrase in list(out):
        out |= set(phrase.split())
    return frozenset(w.lower() for w in out if w)


def _property_words() -> frozenset[str]:
    """The printed weapon and implement **property** words, by their own data.

    `#1584`: `Empowered Crit` is a printed item property and this walk
    reported it as a name, because a capitalised multi-word phrase is
    digested unless **every** word is trusted -- and `crit` was not.
    `Light Thrown` and `Holy Symbol` were correctly waived beside it, and
    `accurate`, the sibling property on the very same items, was already
    in. So the vocabulary accepted one word of this family and not the
    others.

    **Read off the engine's own tables rather than added to
    `RULES_TERMS`**, which is the whole reason this is safe.
    `sanitise.py` reads `RULES_TERMS` at two sites that decide what counts
    as a mechanic *while scrubbing*, so a word added there can change spec
    text corpus-wide and owes an old-against-new A/B over all 3,752 item
    pages. `weapon.properties` and `chargen.SUPERIOR_IMPLEMENTS` are read
    by nothing in the ETL, so this cannot move a single character of a
    spec.

    Measured: 15 distinct `weapon.properties` values and 21 across the
    superior implements, **40** distinct words between them, of which
    exactly **4** were not already trusted -- `crit`, `empowered`,
    `energized`, `off-hand`. `#1584` names the first two and the other
    two are the same class.

    So this answers the question that issue asks -- *whether item and
    weapon property names belong in the trusted vocabulary as a class* --
    with yes, and the cost of being wrong is four words that are printed
    mechanics in the book.

    `energized:<type>` is split on the colon, because `chargen` carries
    the damage type in the value and the property word is the half a spec
    prints.
    """
    import json as _json

    from combat_engine import chargen
    from combat_engine.db import game

    raw: set[str] = set()
    try:
        for (text,) in game().execute(
                "SELECT properties FROM weapon WHERE properties IS NOT NULL"):
            try:
                raw |= {str(x).lower() for x in _json.loads(text)}
            except (ValueError, TypeError):
                continue
    except Exception:
        pass
    for values in getattr(chargen, "SUPERIOR_IMPLEMENTS", {}).values():
        raw |= {str(x).lower() for x in values}
    return frozenset(
        word
        for value in raw
        for word in value.replace(":", " ").replace("_", " ").split()
    )


def _dictionary() -> frozenset[str]:
    """The system word list, on its own.

    Deliberately **not** `vocabulary()`, which is this plus the corpus's own
    word frequencies plus the engine's enums -- and the corpus half is what
    seats a proper noun. The question `_components` asks is only "does a
    dictionary have this word", so only the dictionary is asked.

    Absent on a machine without one, in which case every word looks invented
    and the report gets noisier rather than wrong -- the same direction
    `vocabulary` takes for the same reason.
    """
    global _DICT
    if _DICT is None:
        # **`word_list_or_none` and not the build's `_word_list`**, which
        # raises. `#1654` made the sanitiser refuse a missing word list,
        # because a database written against an empty set is the fault
        # that issue is about -- but an instrument wants the other answer,
        # and this function's own note two paragraphs up says why: without
        # a dictionary the report gets noisier rather than wrong. Both
        # readers go through the same `_DICT_DIRS`, so neither can look
        # somewhere the other does not.
        from combat_engine.etl.sanitise import word_list_or_none

        words: set[str] = set()
        found = word_list_or_none("words")
        if found is not None:
            words = {
                line.strip().lower()
                for line in found.read_text(errors="ignore").splitlines()
                if line.strip()
            }
        _DICT = frozenset(words)
    return _DICT


def _watermark() -> str:
    """The sha the last completed wide sweep read, or `""`.

    `audited.json` is written by `audit.py` at the end of a full run, so it
    is the tree's own record of "everything was verified clean at this
    commit". Reused here rather than inventing a second watermark.
    """
    with contextlib.suppress(OSError, ValueError, KeyError):
        got = json.loads(
            (ROOT / "scripts" / "fixtures" / "audited.json").read_text())
        return str(got.get("sha") or "")
    return ""


def since_sweep() -> list[Path] | None:
    """Files this change has touched, or `None` when git cannot say.

    **The scope the module pass wants, and the reason is the one rule's own
    shape.** That pass compares tracked files against the prose of whatever
    adventures happen to sit in git-ignored `modules/`, so *importing an
    adventure* makes the needle corpus bigger and can turn a tracked file
    red that nobody edited. Measured: one import took the corpus from 42,477
    runs to 227,455 and the gate from clean to 21 findings, none of which
    was a change anybody made.

    A gate whose verdict depends on untracked local state cannot be
    reproduced -- two clones with different `modules/` disagree -- and it
    gets stricter every time the drop-in goal of `#1796` is exercised. So
    the question is narrowed to the one worth asking: **did this change put
    an adventure's prose into the tree?** `scripts/CLAUDE.md` already
    prefers that shape -- *"Stop improving the wide search; ask the narrow
    question instead"* -- and records that the wide walk had called 20 real
    leaks clean for its whole life while the narrow `--cited` found them on
    its first run.

    Scoped from the **audit watermark**, not from the working tree, because
    a dirty-tree scope would skip forever: `gate-a-change` says to commit a
    batch *before* the sweep, so at sweep time the tree is clean and a
    working-tree scope would have nothing to look at on the one run that
    matters most. From the watermark it means "everything since the tree was
    last verified clean", which is the same thing `audit.py --since` asks.
    """
    base = _watermark()
    try:
        out: set[str] = set()
        if base:
            out |= set(subprocess.run(
                ["git", "diff", "--name-only", base, "--"], cwd=ROOT,
                capture_output=True, text=True, check=True).stdout.split())
        # Plus anything uncommitted, which is where a session's work sits
        # before it is a commit at all. `XY <path>`, and a rename is
        # `R  old -> new` -- the new name is the one that ships.
        status = subprocess.run(
            ["git", "status", "--porcelain=v1", "--untracked-files=all"],
            cwd=ROOT, capture_output=True, text=True, check=True).stdout
        for line in status.splitlines():
            name = line[3:].split(" -> ")[-1].strip().strip('"')
            if name:
                out.add(name)
    except (subprocess.CalledProcessError, FileNotFoundError):
        return None
    keep = {p.relative_to(ROOT).as_posix() for p in tracked()}
    return [ROOT / p for p in sorted(out) if p in keep]


def tracked() -> list[Path]:
    """Every file that ships -- **including the ones not committed yet.**

    This was a bare `git ls-files`, which lists the *index*, so a brand-new file
    was invisible until it had been committed. That is exactly backwards for the
    way this check is used: a wave writes new files, the session runs `leaks.py`
    before committing them, and the one thing it most needs to look at is the only
    thing it could not see. A printed race name shipped in a new file's docstring
    on that blind spot and only surfaced on the next round's run.

    `--cached --others --exclude-standard` is the index plus untracked files minus
    anything `.gitignore` covers -- so `data/` and `localization/` stay out, which
    they must.
    """
    try:
        out = subprocess.run(
            ["git", "ls-files", "--cached", "--others", "--exclude-standard"],
            cwd=ROOT, capture_output=True, text=True, check=True,
        ).stdout.split()
        return [ROOT / p for p in out]
    except (subprocess.CalledProcessError, FileNotFoundError):
        return [
            p
            for p in ROOT.rglob("*")
            if p.is_file() and not any(part in SKIP_DIRS for part in p.parts)
        ]


#: Ref shapes, as `scripts/spec.py` writes them. Deliberately a second copy
#: rather than an import: `spec.py` is an instrument and this is an
#: instrument, and the one thing worse than two copies of a regex is a gate
#: that silently stops gating because the thing it watches changed shape.
#: `--cited` prints its own count of refs found, so a divergence shows up as
#: a number falling rather than as a clean run.
CITED_REF = re.compile(
    r"\b(?:cf|rt|comp|b|t|q):[A-Za-z0-9][A-Za-z0-9:_.-]*"
    r"|\b[pmifrax]\d+(?:[apx]\d+)?(?::augment\d+)?\b"
)

#: Below this many characters a name is not evidence of anything -- it is a
#: word. The multi-word rule below does the real work; this only keeps
#: three-letter names from matching inside other words.
CITED_MIN = 4


#: How many consecutive words of a module's prose, in a tracked file, count
#: as quoting the adventure.
#:
#: Eight. **This is not a vocabulary question**, which is what makes the
#: check different in kind from every other pass in this file: an eight-word
#: run is either copied or coincidence, and coincidence does not survive
#: eight words of somebody else's sentence. So it needs none of the waivers
#: the tree-wide walk needs, and has none of #494's blind spot.
MODULE_RUN = 8

#: A module name shorter than this is not evidence -- it is a word.
#:
#: Four, lowered from five after five was found to miss a four-letter
#: character name that was sitting in three tracked files. The guard
#: against a false positive is not the length on its own: the name has to
#: be capitalised in the module's own cast list *and* match on a word
#: boundary, so an ordinary lowercase word never reaches this test.
MODULE_NAME_MIN = 4


#: The typeset punctuation a page uses where the database uses ASCII.
#:
#: The same table and the same reason as `ingest._fold`: a book is typeset
#: and a database column is typed, so a run that is word-for-word identical
#: fails to match on punctuation alone.
#: Written as escapes rather than literals because `ruff`'s RUF001 refuses
#: an ambiguous quotation mark in source, which is the right call for every
#: other file and merely inconvenient here. Ligatures are left to NFKC
#: below, which already maps them.
_MODULE_CURLY = str.maketrans({
    "\u2019": "'", "\u2018": "'", "\u201c": '"', "\u201d": '"',
    "\u2014": "-", "\u2013": "-", "\u00ad": "",
})


def _module_words(text: str) -> list[str]:
    """The words of a run, with the two corpora spelled the same way.

    **The fold is not cosmetic and leaving it out cost the rules filter most
    of its reach.** `[a-z']+` takes a straight apostrophe and not a curly
    one, and the pages are full of curly ones -- so a possessive tokenised
    as *two* words off a page and as *one* off the database, every shingle
    containing it came out different, and `_rules_runs` could not waive a
    rules formula it held verbatim. #917.
    """
    folded = unicodedata.normalize("NFKC", text).translate(_MODULE_CURLY)
    return re.findall(r"[a-z']+", folded.lower())


def _module_runs(text: str) -> set[str]:
    words = _module_words(text)
    return {
        " ".join(words[i:i + MODULE_RUN])
        for i in range(max(0, len(words) - MODULE_RUN + 1))
    }


#: Runs that are mechanical vocabulary rather than an adventure's prose.
#:
#: **The premise "coincidence does not survive eight words" is true for
#: narrative and false for a rules formula**, which is the same correction
#: `--cited` needed: its first run reported 1,379 hits, 287 of them because
#: a monster ability's printed name is very often a generic combat phrase.
#: Here the first run reported four, three of them phrases like "hit points
#: equal to your healing surge value" -- in the adventure because
#: `importer.read_aloud` takes *all* italic text and a stat block's flavour
#: line is italic too.
#:
#: Most are removed by checking the run against the rules corpus in
#: `game.db`, which every contributor has.
#:
#: **The baseline that used to sit here is empty, and that is the result of
#: fixing #909 rather than a decision to trust the gate more.** Three runs
#: were waived: a generic action phrase and two halves of a rulebook title.
#: All three were in the module corpus only because `importer.read_aloud`
#: filtered italic blocks by length alone, so a publisher's credits line
#: and the pre-generated character sheets at the back of the book arrived
#: as the adventure's prose. The extractor now drops both -- 80 blocks to
#: 71 -- and with the waivers deleted this check is **clean on its own
#: terms**, verified by emptying the dict before removing it.
#:
#: Two things worth keeping from the old note, because both will come back:
#:
#: * the waived phrases are still in a tracked plan from 2026-10-07, so if
#:   an extractor regression ever puts a product name back in the corpus
#:   this check goes red *there*. That is the gate working. The fix is the
#:   extractor, which is what #909 was, and not a new waiver.
#: * a baseline here must be **matched as a substring, not as a whole
#:   run**. Keyed exactly, a neighbouring eight-word window of the same
#:   phrase slipped straight through: the title was caught one word along
#:   as a window containing neither title in full. Shingles overlap, so an
#:   exact key only ever silences one of them.
#: **#917 put two entries here and then took them out again, and why is
#: the useful part.** Adding `pages/*.txt` took the corpus from 6,493 runs
#: to 43,210 -- and the raw pages are not length-filtered the way
#: `read_aloud` is, so the material `#909` removed at the extractor came
#: back by the new route: the book reprints **pre-generated characters** at
#: the back, and their class-feature text is rules prose that five content
#: files state as a mechanic.
#:
#: Waiving it here would have meant **writing a printed class-feature name
#: into this file** -- the run is the feature's name followed by its
#: once-per-encounter limit, and there is no distinctive fragment that
#: omits the name. A baseline entry spelling it would have been the exact
#: leak this gate exists to catch, in the gate.
#:
#: So the filter was widened instead: `_rules_runs` now reads the
#: localisation's `rules_text` as well as `game.db`'s `spec`, which waives
#: all four runs by holding them verbatim and names nothing. That is the
#: same preference the note above states -- fix the corpus, not the
#: verdict -- reached from the other direction.
MODULE_BENIGN: dict[str, str] = {}


#: A trademark, registered-mark or copyright sign. **The mark and not the
#: publisher's name**, which is the whole point: keying this on the company
#: or the product would put that name in a tracked file to keep names out of
#: tracked files, which is the joke #447's own section keeps making about
#: itself. A glyph carries no name and generalises to any book.
_BOILERPLATE = re.compile(r"[\u2122\u00ae\u00a9]")


def _without_boilerplate(text: str) -> str:
    """The page with its publisher and legal lines dropped.

    `#917` added `pages/*.txt` and closed an 85% blind spot, but the raw
    pages are not filtered the way `read_aloud` is -- so what `#909` removed
    at the extractor came back by a new route. A product title or a credits
    line in the corpus means any tracked file naming it goes red, which is a
    false positive on a legitimate row, and this project treats that as
    worse than a miss.

    **By line and not by page**, which the measurement decided rather than
    taste. 29 of the one module's 154 pages carry a mark somewhere -- 19% of
    the book, including running prose that merely mentions a trademark -- so
    dropping pages would cut the adventure itself. By line it is 86 of
    10,297, 0.8%, for 486 runs.

    **Two things #921 asked for are not here to drop, measured.** Its
    "reprinted pre-generated characters, pages 130-141" is the back-cover
    blurb and the copyright notice on this module, not character sheets; and
    no stat-block source citation is findable at all -- not by any book
    title, nor by `First appeared`/`Source:`, while `Level N ... XP` finds
    the 20 stat-block pages themselves. So the category that *is* in the
    corpus is the publisher and legal copy, which is `#909`'s credits-line
    case arriving by the pages route exactly as that issue predicted.
    """
    return "\n".join(line for line in text.splitlines()
                      if not _BOILERPLATE.search(line))


def _rules_runs() -> set[str]:
    """Every eight-word run the rules themselves use.

    Two sources, and the second was added by #917 because the first is not
    enough. `spec` is the sanitised text column on the tables that carry
    prose -- about 268,000 runs. The localisation's `rules_text` is the
    *printed* wording of the same rules, which is a different corpus: 25,413
    fields and about 627,000 runs.

    **The gap between them was load-bearing.** An adventure reprints
    pre-generated characters, so a class feature's printed limit is in the
    module corpus -- and five content files state that same limit as a
    mechanic. `spec` does not hold it: measured, the phrase appears in **no
    column of any of the 25 tables** in `game.db`, because that feature's
    prose is not ingested. `rules_text` holds all four runs verbatim, so
    widening here waives them without a prose baseline -- which matters more
    than usual, since the only baseline key that could have matched would
    have had to spell the feature's printed name. See `MODULE_BENIGN`.

    `localisation()` answers `{}` when the file is absent, which costs
    nothing: `modules/` is git-ignored too, so a checkout without one has no
    module corpus to compare against and the caller says so.
    """
    out: set[str] = set()
    with contextlib.suppress(sqlite3.Error):
        db = game()
        for table in ("power", "monster_power", "class_feature", "item"):
            cols = [r[1] for r in db.execute(f"pragma table_info({table})")]
            if "spec" not in cols:
                continue
            for (spec,) in db.execute(f"select spec from {table}"):
                out |= _module_runs(spec or "")
    # The printed wording, which is what an adventure reprints and what the
    # sanitised `spec` above has had the flavour taken out of.
    for fields in localisation().values():
        for key in ("rules_text", "description"):
            text = (fields or {}).get(key)
            if isinstance(text, str) and len(text) > 40:
                out |= _module_runs(text)
    # **The compendium's glossary, which is the rules defining themselves.**
    # The third widening, and the same argument as #917's second one: a
    # driver docstring quotes the printed rule it asserts -- `prove-a-rule`
    # requires the claim to come off the card -- and an adventure reprints
    # the rules it uses, so the two corpora collide on text that is nobody's
    # adventure prose. Measured over `scripts/drivers.py`: **29 colliding
    # runs, 12 of them waived by this alone**, and `Item`, `Ritual`,
    # `Power`, `Feat`, `Class`, `Race` and `Skill` add 760,000 runs and
    # waive **nothing** further, so the glossary is the whole of what the
    # compendium can contribute here and the rest is not worth the read.
    #
    # `PlainTxt` rather than `Txt`: the latter carries markup an adventure's
    # reprint does not.
    #
    # **Absent, this contributes nothing and the gate gets STRICTER**, which
    # is the safe direction for a file nothing commits -- a missing
    # compendium costs findings that are false, never ones that are real.
    # #1813.
    with contextlib.suppress(sqlite3.Error):
        book = sqlite3.connect(f"file:{SOURCE}?mode=ro", uri=True)
        for (txt,) in book.execute("select PlainTxt from Glossary"):
            out |= _module_runs(txt or "")
    return out


#: Candidates `--modules` waives, **keyed by digest and never by name**.
#:
#: **The baseline of a leak gate must not be able to leak.** A tracked file
#: listing the phrases it waives is a tracked file naming them, which is
#: the exact thing this half exists to catch -- so each entry is a sha1
#: prefix of the phrase plus the reason, and the phrase itself appears
#: nowhere. `leaks.py` already holds digests for this reason elsewhere.
#:
#: Each entry carries the reason. **Three classes, measured rather than guessed** -- the hand pass
#: on `#1843` read every survivor on this corpus and found zero leaks, and
#: these are what the survivors were. Written by hand; there is no
#: `--record`, because the reason is the content.
#:
#: A per-phrase baseline, not a count: a phrase not listed that survives
#: every filter is red, so this tightens when the extractor improves.
ENTITY_WAIVERS = (
    pathlib.Path(__file__).resolve().parent / "fixtures" / "module_entities.json"
)

#: How many `*.spec` rows a phrase must appear in to read as the engine's
#: **mechanical vocabulary** rather than one adventure's proper name. The
#: hand pass measured the split as unambiguous: the five mechanical
#: survivors sat at 58, 259, 526, 619 and 1,151 rows, and the six real
#: candidates at 0 or 1. Fifty is comfortably inside that gap.
MECHANICAL = 50


def _entity_candidates() -> dict[str, str]:
    """Adventure-only proper names, from the graphs, that a gate can ask of.

    **The third half of `--modules`, and the gap `#1843` filed.** The cast
    half reads the *conversion*, so a name the converter never made an NPC
    is invisible to it; the prose half matches page-length runs, so a bare
    two-word name matches nothing. A real leak went through both: a printed
    item name quoted in a docstring, scrubbed in `87ea194e`.

    Four filters, each measured on `#1843` rather than chosen:

    * **multi-word and >= 6 characters** -- a single word is a word;
    * **not a compendium name** -- those are the other passes' job, and the
      plural fold matters here, since 95 of 354 recognisable names are only
      found after de-pluralising;
    * **capitalisation-dominant in `pages/`** -- counted both ways, because
      most of the English in an adventure is English. The *mid-sentence*
      refinement is deliberately NOT used: OCR breaks lines mid-sentence
      constantly, so a genuine name lands at a line start and reads as a
      heading, and that test lost the one real leak;
    * **not mechanical vocabulary** -- see `MECHANICAL`.

    What survives is waived by name in `ENTITY_WAIVERS`, which on this
    corpus is rulebook titles the adventures cite as their own sources, and
    stat-block labels. **Not headings**: every survivor was tested against
    every `outline.json` and none matched, so the heading hypothesis
    `#1843` carried does not hold.
    """
    from combat_engine.db import localisation
    from combat_engine.story import graph as gr
    from combat_engine.story import resolve as rs

    printed = {(v.get("name") or "").strip().lower()
               for v in localisation().values() if v.get("name")}
    waived: dict[str, str] = {}
    if ENTITY_WAIVERS.exists():
        waived = json.loads(ENTITY_WAIVERS.read_text()).get("waived", {})

    out: dict[str, str] = {}
    for folder in sorted((ROOT / "modules").iterdir()
                         if (ROOT / "modules").exists() else []):
        graph_file = folder / "graph.json"
        pages = folder / "pages"
        if not graph_file.exists() or not pages.exists():
            continue
        body = "".join(f.read_text(errors="replace")
                       for f in sorted(pages.glob("*.txt")))
        for entity in gr.load(graph_file, ended=True).entities.values():
            name = (entity.name or "").strip()
            low = name.lower()
            if len(name) < 6 or " " not in name:
                continue
            if low in printed or rs._singular(low) in printed:
                continue
            if _digest(name) in waived:
                continue
            if body.count(name) <= body.count(low):
                continue
            if _mechanical(name):
                continue
            out[name] = f"{folder.name}'s graph"
    return out


def _entity_probe(candidates: dict[str, str]) -> re.Pattern[str] | None:
    """One alternation over every candidate, because 566 of them is slow.

    **Measured before this existed**: a name-by-name walk over the tracked
    tree was 1,139 files x 566 patterns and took **293 seconds**, against
    `--modules`' whole current runtime of about 30. One compiled
    alternation searched once per file is the same question asked once.

    Longest-first, so an alternation never matches a shorter candidate
    inside a longer one and reports the wrong phrase -- the trap
    `longest-first-is-not-enough` names, here in its simple form, since
    every candidate is bounded by a word boundary on both sides.
    """
    if not candidates:
        return None
    ordered = sorted(candidates, key=len, reverse=True)
    return re.compile(
        r"(?<!\w)(" + "|".join(re.escape(c) for c in ordered) + r")(?!\w)")


def _digest(phrase: str) -> str:
    """A phrase's waiver key. Eight hex characters of sha1, lower-cased.

    **Lower-cased first**, so a waiver survives a capitalisation change in
    the source it came from.
    """
    return hashlib.sha1(phrase.strip().lower().encode()).hexdigest()[:8]


def _mechanical(phrase: str) -> bool:
    """Is this the engine's own vocabulary rather than an adventure's name?

    Counted over `power.spec`, `item_block.spec` **and
    `monster_power.spec`**. Two traps, both met:

    * **an item's text is in `item_block`** -- `item.spec` is empty for
      2,039 of 2,149 rows, so asking `item` alone reads as uniformly clean;
    * **a monster ability's text counts too.** Leaving it out put one
      mechanical phrase at 39 rows against a threshold of 50, so it
      survived as a candidate -- the hand pass had measured it at 259 with
      `monster_power` included.
    """
    from combat_engine.db import game

    like = f"%{phrase}%"
    rows = game().execute(
        "SELECT (SELECT COUNT(*) FROM power WHERE spec LIKE ?) "
        "     + (SELECT COUNT(*) FROM item_block WHERE spec LIKE ?) "
        "     + (SELECT COUNT(*) FROM monster_power WHERE spec LIKE ?)",
        (like, like, like)).fetchone()
    return int(rows[0] or 0) >= MECHANICAL


def _module_material() -> tuple[set[str], dict[str, str], int]:
    """Every run of prose and every proper name the local modules hold.

    Read from `modules/`, which is git-ignored -- so this returns nothing on
    a fresh clone and the caller says so rather than passing.
    """
    runs: set[str] = set()
    names: dict[str, str] = {}
    seen = 0
    # **Keyed on `pages/`, not on the converted module.** `#1790`. The glob
    # was `*/module.json`, which asks *"has somebody finished converting
    # this?"* -- a different question from *"are its words on disk to be
    # quoted?"*, which is this gate's actual subject. Two ways an adventure
    # was missed, and the second is not the one `#1790` filed:
    #
    #   1. imported and never converted -- no module artifact at all;
    #   2. converted by arm two or arm three, which write
    #      `v2/module.view.json` and `v3/module.view.json`. A fully
    #      converted, playable adventure matched neither.
    #
    # Measured when this changed: 917,084 characters over 258 pages -- 34%
    # of the prose on disk -- were invisible, including every page of the
    # 2e module that arm three was built on. A planted name from one of the
    # two went through a clean run of this pass AND of `--cited`, which
    # cannot see it either: that pass compares against the compendium, and
    # an adventure's own cast was never in it.
    #
    # The pages are read whether or not a cast exists, which is the half
    # that matters -- `#1790` was filed after a hand grep found 15 of 26
    # phrases in page prose, not in cast names.
    for folder in sorted((ROOT / "modules").iterdir()):
        if not folder.is_dir():
            continue
        pages = sorted((folder / "pages").glob("*.txt"))
        # Whichever artifact this arm wrote; the top-level one first so a
        # hand-converted module keeps the cast it has always had.
        views = [folder / "module.json", *sorted(folder.glob("*/module.view.json"))]
        views = [v for v in views if v.exists()]
        if not pages and not views:
            continue
        seen += 1
        raw: dict = {}
        for view in views:
            try:
                got = json.loads(view.read_text())
            except (OSError, ValueError):
                # **Counted and skipped, never silently dropped.** A view
                # half-written by an interrupted conversion is exactly the
                # tree state this gate has to survive.
                continue
            if got.get("scenes"):
                raw = got
                break
        for scene in raw.get("scenes", ()):
            for key in ("sets", "brief"):
                if scene.get(key):
                    runs |= _module_runs(str(scene[key]))
            people = [n.get("name", "") for n in scene.get("npcs", ())]
            for who in (*people, scene.get("name", "")):
                who = str(who).strip()
                # A proper noun rather than a role word: at least one
                # capitalised word. A cast entry written as "the halfling by
                # the door" is the module's own paraphrase and names nobody.
                caps = [w for w in who.split() if w[:1].isupper()]
                # **And one capitalised ordinary word is a heading, not a
                # name.** `scene.get("name")` harvests section titles
                # alongside the cast, so a scene called "Conclusion" became
                # a guarded term and reddened a docstring using the word in
                # its ordinary sense -- the one finding of six that was not
                # a leak. The `caps` test above cannot see it, because a
                # heading is capitalised exactly as a name is.
                #
                # **Single-word only**, which is the same line
                # `sanitise.ordinary` draws for itself: two ordinary words
                # joined is how an invented name in this genre is very often
                # built, so a multi-word heading stays guarded. Measured
                # over the six local modules: 1 of 200 names dropped, and
                # every character name kept -- the eleven single-word cast
                # entries are all answered `False` by `ordinary`. #1813.
                one_word = len(who.split()) == 1 and ordinary(who.lower())
                if caps and not one_word and len(who) >= MODULE_NAME_MIN:
                    names[who] = folder.name
        aloud = folder / "read-aloud.json"
        if aloud.exists():
            for blocks in json.loads(aloud.read_text()).values():
                for block in blocks:
                    runs |= _module_runs(str(block))
        # **The book's own pages, which are most of it.** The two sources
        # above are what the *importer* chose to keep -- scene briefs and
        # italic read-aloud -- and `pages/` is the whole text it read them
        # out of. Leaving them out meant this gate held about 15% of the
        # material it exists to protect, so a session quoting a page into a
        # docstring was found by hand rather than by this. #917.
        #
        # Every page is filtered against `_rules_runs` exactly as the rest
        # is, which is what keeps the stat blocks printed in an adventure
        # from flagging the whole content tree that legitimately quotes
        # them.
        for page in pages:
            runs |= _module_runs(_without_boilerplate(page.read_text(
                errors="replace")))
    # Mechanical vocabulary is not this adventure's prose. See
    # `MODULE_BENIGN` for why this is a filter and a short list rather
    # than a looser rule.
    rules = _rules_runs()
    keep = {
        run for run in runs
        if run not in rules
        and not any(benign in run for benign in MODULE_BENIGN)
    }
    return keep, names, seen


#: Where a tracked file is asked whether it quotes an adventure's **prose**.
#:
#: Camille's call, on being shown the 81-run tail this removes:
#:
#: > *"ok, I think it's reaching too far but I see the point. Can you do
#: > something like flag only if code for story ingest or DM quotes a
#: > module?"*
#:
#: **The prose half was reaching the whole tree and the whole tree does not
#: handle prose.** Measured over all 1,145 tracked files: 81 colliding
#: runs, **none of them an adventure's words** -- every one is the
#: *rulebook's* wording, quoted in our code on purpose, which an adventure
#: reprints in a sidebar or a stat block. 63 of the 81 are in `engine/`,
#: 17 in `content/`, 1 in `README.md`: files that quote the rules because
#: asserting a printed rule is their job, and that never see an adventure.
#:
#: Subtracting the rules from the corpus was the obvious fix and **does not
#: work**: the compendium states each rule in its own words and an
#: adventure states it in the rulebook's, so adding every spec-carrying
#: table -- 262,385 more runs -- waived exactly 0 of the 81. `#1823` has
#: the worked example.
#:
#: So the question is scoped instead of the corpus widened. These are the
#: paths that read, write or narrate an adventure's own text, which is
#: where a paste could come from.
#:
#: **The NAME half is not scoped and must not be.** It asks whether an
#: adventure's *cast* is in a tracked file, it has zero false positives
#: across the tree, and it caught a real one in `story/beat.py` that
#: `leaks`, `specs` and `cited` were all green on. Narrowing that half
#: would give back the only thing this gate has ever found.
PROSE_SCOPE = (
    "src/combat_engine/story/",
    "scripts/ingest.py",
    "scripts/intake.py",
    "scripts/play.py",
    "scripts/converted.py",
    "scripts/beats.py",
    "scripts/arms.py",
)


def _handles_prose(rel: Path) -> bool:
    """Is this a file that handles an adventure's own text? `PROSE_SCOPE`."""
    where = rel.as_posix()
    return any(where.startswith(p) for p in PROSE_SCOPE)


def modules() -> int:
    """Has a file **this change touched** quoted an adventure the user owns?
    #902.

    **Scoped to the change, not the tree, and `since_sweep` says why.** The
    needle corpus is whatever adventures sit in git-ignored `modules/`, so
    importing one grows it and can redden a tracked file nobody edited.
    `--everything` is the deliberate whole-tree audit.

    **The gap this fills is not #494's.** The tree-wide walk compares a file
    against `localization/`, which holds the *compendium's* names -- monsters,
    powers, items, races. An adventure module's characters and places were
    never in the compendium, so a tracked file could carry a published
    adventure's cast and two paragraphs of its prose and every pass in this
    file would report clean. That is not a matcher wanting improvement;
    there was nothing to match against.

    It was found the way these always are. A design document written in this
    repository quoted a dozen character and place names and two paragraphs of
    read-aloud, and `leaks.py` passed it. I scrubbed it by hand, which is the
    work a gate exists to replace.

    Two tests, and the first is the one that matters:

    * **an eight-word run** of a module's own prose appearing in a tracked
      file. Copied or coincidence, and coincidence does not survive eight
      words. No waivers, no vocabulary, no blind spot.
    * **a proper name** out of a module's cast or its scene titles.

    `modules/` is git-ignored, so on a fresh clone there is nothing to check
    and this **skips and says so** -- `scripts/CLAUDE.md` is explicit that a
    quiet skip is not a check.
    """
    # **The rules corpus is not optional, so its absence is a skip rather
    # than a degraded run.** `_rules_runs` reaches `game()`, which raises
    # `SystemExit` on a missing database -- *not* an `sqlite3.Error`, so the
    # `contextlib.suppress` beside that call never catches it and this walk
    # died with **exit 1** where the other four return `NOTHING_IN_SCOPE`.
    # `check.py` reads 1 as FAIL, so a worktree with no `data/` reddened the
    # leak gate with a message about a missing database instead of saying it
    # could not run. Measured in a fresh worktree at HEAD: `--cited`,
    # `--specs` and the wide walk all gave 3 and this gave 1.
    #
    # And it must not simply carry on with an empty corpus. That filter is
    # what keeps a rules formula out of the findings -- the first run flagged
    # a healing-surge sentence, in an adventure only because `read_aloud`
    # takes all italic text -- so running without it would trade a
    # misclassified skip for false positives, which is worse.
    if not GAME.exists():
        print(
            f"{GAME} is missing, so there is no rules corpus to filter a"
            " module quote against. SKIPPED, not passed."
            " Run: uv run scripts/build.py",
            file=sys.stderr,
        )
        return NOTHING_IN_SCOPE
    runs, names, count = _module_material()
    # **Narrow by default**, so importing an adventure cannot redden a file
    # nobody touched -- see `since_sweep`. `--everything` is the deliberate
    # whole-tree audit and is not what `check.py` runs.
    wide = "--everything" in sys.argv
    files = tracked() if wide else since_sweep()
    if files is None:
        print("git cannot say what changed, so this cannot narrow safely."
              " Re-run with --everything for the whole tree. SKIPPED,"
              " not passed.", file=sys.stderr)
        return NOTHING_IN_SCOPE
    if not count:
        # **`NOTHING_IN_SCOPE`, not 0**, which is what this said while
        # printing the word SKIPPED -- the exact shape `scripts/CLAUDE.md`
        # forbids, and this function's own docstring claims it "skips and
        # says so". A fresh worktree has no `modules/` either, since it is
        # git-ignored, so the quiet pass was reachable by the commonest
        # route there is rather than only on a fresh clone.
        print(
            "no modules under modules/, so there is nothing to check "
            "against -- this machine holds no adventure. SKIPPED, not "
            "passed: a machine with one would have checked it."
        )
        return NOTHING_IN_SCOPE

    if not files and not wide:
        # **SKIPPED rather than passed.** Nothing has changed since the last
        # clean sweep, so there is nothing this pass can say -- and saying
        # "no tracked file quotes a module" would be a verdict about a
        # question nobody asked, which is the shape `scripts/CLAUDE.md`
        # forbids. `--everything` is there for the deliberate audit.
        print(
            f"{count} module(s) read, and nothing has changed since the "
            f"last clean sweep, so no tracked file is in scope. SKIPPED, "
            f"not passed: run --everything for the whole tree."
        )
        return NOTHING_IN_SCOPE

    # **Built after the scope check, never before it.** The candidate walk
    # reads every graph and every page and costs about 12 seconds; a run
    # with nothing in scope must not pay for it. #1843.
    entity_source = _entity_candidates()
    entities = _entity_probe(entity_source)

    findings: list[tuple[Path, int, str]] = []
    for path in files:
        if path.suffix in {".png", ".jpg", ".pdf", ".sqlite", ".lock"}:
            continue
        try:
            text = path.read_text(errors="replace")
        except (OSError, UnicodeDecodeError):
            continue
        rel = path.relative_to(ROOT)
        lines = text.splitlines()
        # One finding per file for the run test: a file that quotes a page
        # usually quotes it more than once, and the fix is the same edit.
        #
        # **The prose half asks only of the code that HANDLES adventure
        # prose.** Camille's call, and it is the fix for a false-positive
        # tail the corpus could not remove: *"Can you do something like
        # flag only if code for story ingest or DM quotes a module?"*
        if _handles_prose(rel):
            # **Every colliding run is counted and the first is shown.**
            # Reporting one per file made the count a FLOOR: `#1813` was
            # filed as "6 leaks" and the real number in one file was 29,
            # so clearing it took four runs of a 60s gate to discover a
            # shape one query answers. The cap on *output* is kept --
            # one line per file, because the fix is the same edit -- and
            # the count beside it is what stops the line reading as a
            # total. `#1832`.
            first: tuple[int, str] | None = None
            total = 0
            for n, line in enumerate(lines, 1):
                if len(_module_words(line)) < MODULE_RUN:
                    continue
                shared = _module_runs(line) & runs
                if shared:
                    total += len(shared)
                    if first is None:
                        first = (n, sorted(shared)[0])
            if first is not None:
                at, quote = first
                more = f", {total} colliding run(s)" if total > 1 else ""
                # **"shares a run with" and not "quotes a module".** The
                # old wording asserted a cause it had not established,
                # and it misled: all 81 tree-wide collisions were the
                # RULEBOOK's wording, present in our code on purpose and
                # reprinted by an adventure. Reading the output, the
                # reasonable conclusion was that somebody pasted
                # adventure prose into the engine, and the reasonable
                # next question was "why would module words be in the
                # code?" -- which is what Camille asked, twice.
                findings.append((rel, at, "shares a run with a module"
                                          f"{more}: {quote!r}"))
        for name, where in names.items():
            if not re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text):
                continue
            at = next((i for i, ln in enumerate(lines, 1) if name in ln), 0)
            findings.append((rel, at, f"names {name!r}, from {where}"))
        # **The third half: a bare proper name from the PAGES.** `#1843`.
        # The cast half above reads the *conversion*, so a name the
        # converter never made an NPC is invisible to it, and the prose
        # half matches page-length runs, so two words match nothing. A real
        # leak went through both -- a printed item name in a docstring,
        # scrubbed in `87ea194e`.
        if entities is not None:
            for found in {m.group(1) for m in entities.finditer(text)}:
                at = next((i for i, ln in enumerate(lines, 1)
                           if found in ln), 0)
                findings.append((
                    rel, at,
                    f"names {found!r}, an entity from "
                    f"{entity_source.get(found, 'a module graph')}. If it is "
                    f"not a printed name, waive it by digest "
                    f"{_digest(found)!r} in {ENTITY_WAIVERS.name}"))

    for rel, at, what in findings:
        print(f"{rel}:{at}: {what}")
    # **Says which half asked of what**, because the two halves now have
    # different scopes and one line claiming both would overstate the
    # prose half -- which is the fault this gate's own docstring warns
    # about: a verdict about a question nobody asked.
    in_scope = sum(1 for p in files if _handles_prose(p.relative_to(ROOT)))
    print(
        f"\n{count} module(s) read: {len(names)} names and "
        f"{len(entity_source)} graph entities against "
        f"{len(files):,} {'tracked' if wide else 'changed'} file(s), and "
        f"{len(runs):,} prose runs against the {in_scope} of them that "
        f"handle an adventure's text"
    )
    if findings:
        print(
            f"{len(findings)} leak(s). An adventure's prose and its cast "
            "belong in modules/, which is git-ignored, not in the tree."
        )
        return 1
    print("no tracked file quotes a module or names its cast")
    return 0


def _stem(word: str) -> str:
    """One word of a printed name, reduced for the mechanical-vocabulary test.

    **Two reductions, and the second was happening by accident.** The line
    this replaced was `w.strip("'s")`, with a comment that described only
    the possessive: *"a feature whose name is `<class>'s <mechanic>` is two
    mechanical words, and leaving the `'s` on made it look invented."*
    True, and `str.strip` does not do that -- it removes **any** run of `'`
    and `s` from both ends, so a plural came back singular too.

    That second effect is **load-bearing and is kept deliberately**.
    Measured before touching it: a strict possessive strip adds **34** hits
    to `--cited`, and all 34 are the *plural of a word already in the
    mechanical vocabulary* -- a monster ability called after the ordinary
    piece of equipment it scatters, a file that defines a helper named
    after it. That is precisely the class `--cited` was tuned to waive
    when its first run reported 1,379 hits, 287 of them monster abilities,
    and re-admitting it in plural form would undo that work. #476.

    So the rule is stated rather than inherited from `strip`'s behaviour:
    a trailing possessive goes, then a trailing plural `s`, and the result
    is only ever used to ask "is this word mechanical". It is **not** used
    to match text -- matching is exact, against the printed name.

    `4,791` of the printed names read differently under the two spellings
    and `1,871` are waived by this and not by a bare possessive strip, so
    the difference is not a corner case.
    """
    word = word.lower()
    if word.endswith("'s"):
        word = word[:-2]
    # A naive plural fold, which is all the vocabulary test needs: it asks
    # membership of a set, so a wrong singular simply fails to match and
    # the name is reported rather than waived -- the safe direction.
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        word = word[:-1]
    return word


#: Ref prefixes whose printed name is **never** a rules word, so the
#: two-ordinary-word waiver must not reach it. Camille's ruling on `#1649`,
#: asked which narrowing she wanted:
#:
#:     "ok try the first option."
#:
#: and the option she picked was *"only names belonging to class features
#: and builds -- those can never be a rules word"*. `cf:` is a class
#: feature or one of its sub-options, `b:` a build option; 90 build-option
#: rows and 395 class-feature parents.
NEVER_MECHANICAL = ("cf:", "b:")


def _printed_as_a_name(ref: str, name: str, text: str) -> bool:
    """Is this a class-feature name written the way the card prints it?

    The waiver above exists because a name made of two ordinary words --
    and these are nearly all two ordinary words -- collides with ordinary
    prose about the mechanic. Camille's ruling turns the waiver off for
    `cf:`/`b:` refs, and this is the **case test** that makes the ruling
    satisfiable rather than merely stricter.

    Measured over the tracked tree the day the ruling landed, with the
    waiver off for those two prefixes:

        111  hits with the waiver off entirely
         39  of those occur in PROPCASE -- the card's own spelling
         72  occur only in lower case

    All 39 were real and were removed; all 72 are prose using the words --
    *"an expended channel divinity power"*, *"the pact weapon"*, *"the
    heartland fork"*. So reporting the 111 would have made the gate
    unsatisfiable by 72 sentences that leak nothing, which is the failure
    `scripts/CLAUDE.md` calls *"a check that cannot pass"*, and the thing
    that makes the other 39 findable is exactly the thing this project
    already recorded: a printed name is propcase in the source, and case
    is what tells a card from a common phrase.

    The cost is stated rather than hidden: a leak written in lower case,
    mid-sentence, is still waived here. That case belongs to the
    tree-wide walk, and `m1179c0`'s is the worked example -- two
    dictionary words, lower case in a docstring quoting the card, missed
    by every pass. #1649.
    """
    if not ref.startswith(NEVER_MECHANICAL):
        return False
    return _fold(name) in _fold(text) or _printed_as_an_identifier(name, text)


def _joined(name: str) -> str:
    """The name as an identifier would spell it, or `""`.

    A three-word printed name becomes its three words joined by
    underscores. Empty below **three** words,
    and that threshold is measured rather than chosen. `#1267`.

    With two words the identifier form reports **52** file/ref pairs and
    49 of them are two-word names; sampled, every one is a *mechanism*
    identifier rather than a leaked title -- `channel_divinity` is a
    module in `content/features/`, `pact_weapon` is a `drivers` rule key,
    `c.healing_infusion()` is a symbol in `triage.json`. This engine
    names its own modules, rules and verbs after the mechanics, and a
    two-word class-feature name very often *is* the mechanic's name.

    At three it reports **3**, and `cf:bard-f5`'s own function -- the
    one example `#1267` was left open for -- is among them. A
    three-word printed name is a specific feature's title rather than a
    mechanic's, which is the same argument `#1649` makes about case, one
    dimension over, and the 49-to-3 split is the measurement behind it.

    The cost is stated: a two-word title genuinely leaked into an
    identifier is waived here. That is the tree-wide walk's case, and
    `#494`'s budget ceiling is why it is not chased from this pass.
    """
    import re as _re

    words = [w.lower() for w in _re.findall(r"[A-Za-z]+", name)]
    return "_".join(words) if len(words) >= 3 else ""


def _printed_as_an_identifier(name: str, text: str) -> bool:
    """Is the name inside a Python identifier?

    **The one real gap `#1267` was left open for**, and it has a known
    example: `cf:bard-f5` and `cf:bard-skald-f4` are printed with a
    three-word name every word of which is trusted vocabulary, and the
    file citing them carried that name in a **function name**. The
    propcase test above cannot see it -- an identifier is lower case by
    convention -- so both passed every run of `leaks.py` and `--cited`
    on record.

    **An underscore-joined name is not prose**, which is what makes this
    narrow enough to be worth having where the general lower-case case is
    not. `#1649` measured that generalising the waiver-off produced 72
    lower-case hits that leak nothing, every one of them a sentence using
    the words -- *"an expended channel divinity power"*. None of those
    sentences writes the words joined by underscores; a programmer does
    that only when naming the thing.

    Substring rather than a word boundary, because the name sits
    **inside** a longer identifier -- the worked case prefixes it with
    the class, so a boundary test would miss it. `#1267`'s own last
    comment
    names that clause as the reason its general probe stayed noisy, and
    it is sound here because the prefix gate above has already narrowed
    the question to `cf:`/`b:` names, which Camille's ruling records as
    the ones that *"can never be a rules word"*.

    Two or more words required. A one-word `cf:` name joined to nothing
    is just the word, and `_fold` above already answers that case for the
    spelling the card uses.
    """
    joined = _joined(name)
    return bool(joined) and joined in text.lower()


def cited() -> int:
    """A file may not print the name of a ref it also cites.

    **This is the gate that replaced the construction guarantee**, on
    2026-10-12. Until then an author was shown no name at all, so nothing
    needed checking at the row level; Camille's call was to show the name
    beside its ref so a row can tell when a clause means *itself*, which
    costs the guarantee and buys it back here. See `scripts/spec.py`.

    The question is narrower than the tree-wide walk in `main`, and the
    narrowness is the whole point: that walk compares every file against all
    36,060 names, so it **must** waive a two-ordinary-word name in running
    prose -- `f3`'s name is two words a rules file says all day -- and that
    waiver is #494's blind spot, which has hidden about 44 real names and two
    in the docstrings of the two files whose job is removing them.

    **This docstring instanced `f3`'s name in the clear for its first ten
    minutes, and this check caught it.** Nobody planted it; the sentence
    explaining the blind spot demonstrated the blind spot, which is the trap
    `scripts/CLAUDE.md` names -- the places that explain the rule are the
    places that instance a name to explain it. An unintentional plant is
    better evidence than a deliberate one, so this check is load-bearing on
    the strength of its own first run.

    Scoped to *the refs a file cites*, no waiver is needed. The coincidence
    rate collapses: a file that cites `f3` and also contains that exact
    phrase is not a coincidence worth protecting. So:

    * **a name whose every word is mechanical vocabulary is waived.** This is
      the one that had to be measured rather than reasoned: the first version
      waived nothing and reported **1,379** hits, 287 of them monster
      abilities, because a monster ability's printed name is *very often* a
      generic combat phrase. A file citing that ability and saying "makes a
      double attack" in prose is not leaking anything. So the premise
      "coincidence collapses once the search is scoped to cited refs" is
      **true for invented names and false for mechanical ones**, and the
      remedy is `_trusted_vocabulary()` -- the judgement the tree-wide walk
      already makes, reused rather than reinvented.
    * **everything else is matched exactly, one word or several**, which is
      the case the tree-wide walk cannot see.

    1,379 raw matches, 1,358 waived as mechanical, **21 left -- and every one
    of the 21 was a real leak**, hand-read: five feature names in one SQL
    comment in `etl/build.py`, four race names, two creature species words in
    docstrings that say they are writing around the name while writing it,
    and `cf:ranger-f1`'s name at five sites including `engine/cast.py`. The
    tree-wide walk reported "no printed names in tracked files" over all of
    them, on every run on record.

    One of the 21 was in a **`trigger=` string**, which is the surface the
    page renders -- tier 1 in Camille's #447 ordering, the only tier worth
    building an instrument for. The other 20 were tier 2. Writing the ref
    there is not a downgrade: `refs.py` already holds every ref in prose to
    resolving, so a ref in rendered text becomes the name when
    `localization/` is present and stays a ref when it is not, which is the
    behaviour wanted in both cases.

    **Plant-tested, and the plant is what proves the pair of them.**
    `cf:ranger-f1`'s name written into a content file beside its own ref:
    this goes red naming the file, and the tree-wide walk in `main` prints
    "no printed names in tracked files" in the same run. That is #494's blind
    spot shown twice over in one command, and it is why this is a separate
    instrument rather than more waiver-tuning on the other one.
    """
    names = localisation()
    if not names:
        print(
            "localization/names.json is missing, so there is nothing to check "
            "against. Run: uv run scripts/build.py",
            file=sys.stderr,
        )
        return NOTHING_IN_SCOPE

    mechanical = _trusted_vocabulary()
    hits: list[tuple[str, str, str]] = []
    files = 0
    refs_seen = 0
    for path in tracked():
        if path.suffix not in {".py", ".md", ".js", ".html", ".css", ".json", ".sh"}:
            continue
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        found = set(CITED_REF.findall(text))
        if not found:
            continue
        files += 1
        refs_seen += len(found)
        folded = _fold(text).lower()
        for ref in sorted(found):
            name = (names.get(ref) or {}).get("name", "")
            if len(name) < CITED_MIN:
                continue
            # **Or joined by underscores, which is `#1267`'s one real
            # gap.** This test is what decides whether a ref is
            # *considered* at all, and it asked for the name as a
            # **phrase** -- so a printed name living inside an identifier
            # never reached the waiver below, let alone the case test.
            # `cf:bard-f5` is the worked example: the file cites the ref
            # in the row's own decorator and named the function after the
            # printed title eight lines later, and every pass on record
            # read it as clean.
            #
            # Two or more words required, because a one-word name joined
            # to nothing is just the word and the phrase test above
            # already answers it.
            if _fold(name).lower() not in folded and not (
                    _joined(name) and _joined(name) in folded):
                continue
            # **The word itself counts, not only its stem.** `_stem` strips
            # a trailing `s` as a plural, so an ordinary word that simply
            # ends in one came out mangled -- `focus` stems to `focu`, which
            # is in no vocabulary -- and a name every word of which IS
            # trusted was reported anyway. Found on `#1633`, where Camille's
            # ruling seated a two-word implement category and the waiver
            # still refused to apply it.
            #
            # Measured over all 39,068 localised names: the stem test waives
            # 27,444 and stem-or-word waives 28,150, so this widens the
            # waiver by **706 names, 1.8%** -- every one of them a name whose
            # every word is verbatim trusted vocabulary, which is the
            # vocabulary's own definition of mechanical. Over the tracked
            # tree it changes exactly one reported hit, the one the ruling is
            # about.
            raw = re.findall(r"[A-Za-z']+", name)
            if (raw
                    and all(w.lower() in mechanical or _stem(w) in mechanical
                            for w in raw)
                    and not _printed_as_a_name(ref, name, text)):
                continue
            hits.append((str(path.relative_to(ROOT)), ref, name))

    print(f"  {files} file(s) cite {refs_seen} ref(s)")
    for where, ref, _name in hits:
        # **The name is not printed.** This is a tracked instrument whose
        # output lands in terminals, transcripts and commit messages, and a
        # leak detector that prints the leak to report it is the same
        # mistake one layer up. The ref and the file are enough to find it.
        print(f"  {where} prints the name of {ref}")
    if hits:
        print(f"\n{len(hits)} file(s) name a ref they cite -- fix the file")
        return 1
    print("\nno file prints the name of a ref it cites")
    return 0


#: Every table holding a `spec` column, in one place.
#:
#: **Three walks had their own copy of this list** and the duplication has
#: already cost a real miss: `trap` (631 specs) and `racial_trait` (151) were
#: absent from one of them, so that walk printed "no printed names in any
#: spec" over 782 specs it had never read -- a check that cannot fail. The
#: copies happened to agree when this was factored out; one list is what stops
#: them disagreeing again.
_SPEC_TABLES = (
    "power", "monster_power", "class_feature", "companion",
    "companion_power", "item",
    "item_block", "feat", "race", "racial_trait", "trap", "disease",
    "associate", "terrain", "build_option", "poison",
)

#: A table with a `spec` column that this walk deliberately does **not**
#: read, and why. Empty is the right state; an entry is a recorded decision
#: rather than an oversight, which is the whole difference #492 is about.
#:
#: The real case it exists for is `#457`'s themes: those specs average
#: 4,712 characters, 6-30x every other table, which makes a per-spec pass
#: impractical on them. A bare list could not say that, so a table left out
#: for a reason looked identical to one nobody had noticed.
_SPEC_EXCLUDED: dict[str, str] = {}


#: Columns `scripts/spec.py` prints into an authoring brief that are **not**
#: called `spec`. `#1228`.
#:
#: The gate's question is *"no printed name reached what an author is
#: shown"*, and it was answering a narrower one -- *"no printed name is in
#: a column called `spec`"*. `spec.py` does not confine itself to those:
#: it reads `monster.immune` and prints it verbatim, and that column is
#: not covered by the glossary either, so a name arriving this way gets no
#: ref beside it and no `<-- THIS ROW` marker. An author has no way to tell
#: it is a name.
#:
#: Measured when the issue was filed: 1,456 `immune` entries, **257**
#: longer than this pass's own 40-character prose threshold across 241
#: monsters, 5 carrying a possessive and 3 of those name-shaped.
#:
#: Written out rather than derived from `spec.py`'s source, because a
#: static read of which columns a renderer touches is exactly the kind of
#: inference this file has watched go stale -- and a named list with a
#: reason is the shape `_BUILD_PASSES` below already uses for the same
#: problem.
_SHOWN_NOT_SPEC: tuple[tuple[str, str], ...] = (
    ("monster", "immune"),
)


def _spec_columns() -> frozenset[str]:
    """Every table in the built database that actually has a `spec` column."""
    db = game()
    out = set()
    for (name,) in db.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"):
        if any(col[1] == "spec" for col in db.execute(
                f"PRAGMA table_info({name})")):
            out.add(name)
    return frozenset(out)


#: The scrub passes in `etl/build.py` that claim to cover every spec table,
#: by the first line of their loop. Named rather than found by line number,
#: which has already gone stale three times in this repo's prose.
_BUILD_PASSES = ("_swap_sub_options", "_cross_reference_rest")


def _build_spec_tables() -> tuple[frozenset[str], list[str]]:
    """`etl/build.py`'s own spec-table tuple, and which passes read it.

    Read with `ast` rather than imported, because the question is what the
    **source** says and importing `etl` to ask it would pull the whole writer
    in for a string literal.

    Returns the tuple's contents and the names of the `_BUILD_PASSES` that
    actually loop over it. A pass that goes back to a literal list of its own
    is the fault this is here to catch, so it is reported as not reading it
    rather than quietly passing.
    """
    import ast

    src = (ROOT / "src" / "combat_engine" / "etl" / "build.py").read_text()
    tree = ast.parse(src)
    listed: frozenset[str] = frozenset()
    for node in tree.body:
        if not isinstance(node, ast.Assign) or not any(
                getattr(target, "id", "") == "SPEC_TABLES"
                for target in node.targets):
            continue
        # **Narrowed, and not only to satisfy `ty`.** `node.value` is any
        # expression: `SPEC_TABLES = _derive()` or a comprehension would make
        # `.elts` an `AttributeError` here, and an exception inside a leak
        # gate is the one way this walk could stop asking its question
        # without anybody choosing that. A non-literal leaves `listed` empty,
        # which the caller already reports as the lists disagreeing.
        if isinstance(node.value, ast.Tuple | ast.List):
            listed = frozenset(
                e.value for e in node.value.elts
                if isinstance(e, ast.Constant) and isinstance(e.value, str))
    reading = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef) or node.name not in _BUILD_PASSES:
            continue
        for inner in ast.walk(node):
            if isinstance(inner, ast.For) and getattr(
                    inner.iter, "id", "") == "SPEC_TABLES":
                reading.append(node.name)
                break
    return listed, reading


#: An alias-table ref -- `x0_412`, `x10_7`. `etl.build._ALIAS_TABLES` mints
#: these and `_other_names` is what gives them their names, so this is the
#: family `#1116`'s ordering trap can empty.
_ALIAS_REF = re.compile(r"x\d+_\d+$")


def _same_card(found: str, ref: str) -> bool:
    """Is `found` the same printed card as `ref`, or a card printed inside it?

    The waiver this serves is real: `p289b` is the card `p289` hands over
    and may print its own name, so a spec citing both is not leaking.

    **But a bare prefix waives a leak**, which is `#1116`'s sibling finding.
    `f1397` starts with `f139` and is a **different feat**, so `f139`'s spec
    printing `f1397`'s name was silently waived as "its own name".

    The two are told apart by what follows: a second card is a **letter**
    suffix (`p289b`, `f960b`, `cf:ardent-f0s3`) and a different ref differs
    in its **digits** (`f139` -> `f1397`). So a digit immediately after the
    shorter ref means two refs, not one card.

    Same bug, same reasoning and same sweep as `audit.py`'s `_labelled`.
    """
    short, long = sorted((found, ref), key=len)
    if short == long:
        return True
    if not long.startswith(short):
        return False
    return not long[len(short)].isdigit()


def tables() -> int:
    """Do the lists that decide what gets scrubbed and checked agree?

    **A table with a `spec` column has to be registered in three
    hand-written places** -- two scrub passes in `etl/build.py` so
    `sanitise.scrub` runs over it at import, and `_SPEC_TABLES` here so the
    gate reads it afterwards -- and nothing connected them. The walk prints
    "no printed names in any spec" whether it read a table or not, so a
    missing entry looks exactly like a passing check: silent in both
    directions, which `scripts/CLAUDE.md` names as the same fault as a check
    that is too generous.

    **It had happened three times before this existed.** `trap` (631 specs)
    and `racial_trait` (151) were absent from one walk, which then printed
    its clean line over 782 specs it had never read. Then `disease`,
    `associate` and `terrain` were imported in one day and registered
    nowhere, so three commit messages claimed a clean gate. And
    `_sub_option_names`' own comment says *"every table that carries a
    spec"* and had gone stale against six of them -- in the loop whose note
    warns that a narrow scope "left the narrower scope to go stale against a
    later build".

    **A reconciliation, deliberately not a derivation.** Deriving the list
    from the schema would silently start scrubbing any column somebody names
    `spec`, including one that is not an authoring brief -- a gate that
    changes scope without anyone deciding to, which is how `item.slot`'s 15
    reward titles were missed. So the lists stay hand-written and this makes
    them *agree*, with any difference named. `_SPEC_EXCLUDED` is where a
    deliberate omission says so. #492.
    """
    live = _spec_columns()
    if not live:
        print("no built database to reconcile against", file=sys.stderr)
        return 0

    bad = 0
    covered = set(_SPEC_TABLES) | set(_SPEC_EXCLUDED)
    missing = sorted(live - covered)
    if missing:
        bad = 1
        print(f"{len(missing)} table(s) carry a `spec` column and are in no "
              f"list -- never scrubbed at import, never read by this walk:")
        for name in missing:
            n = game().execute(f"SELECT COUNT(*) FROM {name} "
                               "WHERE spec IS NOT NULL AND spec != ''").fetchone()[0]
            print(f"  {name}: {n} spec(s). Add it to `_SPEC_TABLES` and to "
                  f"both passes in `etl/build.py`, or to `_SPEC_EXCLUDED` "
                  f"with a reason.")

    gone = sorted(set(_SPEC_TABLES) - live)
    if gone:
        bad = 1
        print(f"\n{len(gone)} table(s) in `_SPEC_TABLES` have no `spec` "
              f"column: {', '.join(gone)}. A walk over a column that is not "
              f"there reads nothing and says it is clean.")

    stale = sorted(set(_SPEC_EXCLUDED) - live)
    if stale:
        bad = 1
        print(f"\n{len(stale)} `_SPEC_EXCLUDED` entries name a table that no "
              f"longer has a spec column -- delete them: {', '.join(stale)}")

    listed, reading = _build_spec_tables()
    # **A pass this cannot see is a check that cannot fail**, which is the
    # fault this whole function exists to close -- so it refuses rather than
    # reporting clean. Caught on the first run: `_BUILD_PASSES` named two
    # functions that do not exist, so the build half found nothing, said
    # nothing, and printed the reconciled line over lists it had never read.
    for want in _BUILD_PASSES:
        if want not in reading:
            bad = 1
            print(f"\n`etl/build.py:{want}` does not loop over its own "
                  f"`SPEC_TABLES` -- renamed, moved, or back to a literal "
                  f"list of its own. Until it does, this walk cannot see "
                  f"which tables that pass scrubs and would report the lists "
                  f"reconciled without having compared them.")
    short = sorted((live - set(_SPEC_EXCLUDED)) - listed)
    if short:
        bad = 1
        print(f"\n`etl/build.py:SPEC_TABLES` scrubs {len(listed)} of "
              f"{len(live - set(_SPEC_EXCLUDED))} spec tables. Absent, so "
              f"their specs keep every printed name their pages mention: "
              f"{', '.join(short)}")
    drifted = sorted(listed ^ set(_SPEC_TABLES))
    if drifted:
        bad = 1
        print(f"\n`etl/build.py:SPEC_TABLES` and `leaks._SPEC_TABLES` "
              f"disagree about {', '.join(drifted)} -- one scrubs what the "
              f"other does not read, or the reverse. These two lists are the "
              f"whole of #492 and they have to match.")

    if not bad:
        shown = f", {len(_SPEC_EXCLUDED)} excluded by name" if _SPEC_EXCLUDED else ""
        print(f"the spec tables reconcile: {len(live)} with a spec column, "
              f"all registered for scrubbing and for this walk{shown}")
    return bad


def specs() -> int:
    """Every spec column, checked the way a tracked file is.

    Reported per row rather than per line, because a spec is one document
    and a row that prints a neighbour's name four times is one thing to
    fix, not four.
    """
    names = localisation()
    if not names:
        print("localization/names.json is missing.", file=sys.stderr)
        return NOTHING_IN_SCOPE

    index, _printed = _index(names)
    rules = vocabulary()

    # **Before the walk, not after it.** A walk that is missing a table says
    # "no printed names in any spec" over specs it never read, so the
    # reconciliation has to be able to fail *first* -- otherwise the clean
    # line is printed and the registration fault reads as a pass. #492.
    registered = tables()
    # **And the index has to hold a name for the refs about to be searched
    # for**, which is `#1116` and is the precondition this pass never had.
    #
    # A name absent from the index is a name the detector **cannot look
    # for**, so losing one blinds the scrub and this gate in the same
    # instant -- and the headline then says "no printed names in any spec"
    # over names it no longer has. That is not hypothetical: `#454`'s deity
    # import created its index entries prose-first, `_other_names`'
    # `setdefault` saw the key present and never added the name, all 134
    # `x1_` entries came out nameless, and printed names went into
    # `game.db` while this pass reported clean.
    #
    # The only signal was two *baseline* entries reporting themselves
    # retired -- which reads like good news and is the shape
    # `scripts/CLAUDE.md` warns about: a waiver reported "no longer needed"
    # may be a check that stopped firing.
    #
    # Checked per alias prefix rather than against a row count, because a
    # nameless `x<n>_` entry is **always** the bug: `_other_names` indexes
    # every alias row by its name, so an entry with prose and no name is an
    # importer that got there first. No external source needed, which is
    # what makes this cheap enough to run before every walk.
    nameless = sorted(
        ref for ref, got in names.items()
        if _ALIAS_REF.match(ref) and not (got or {}).get("name")
    )
    if nameless:
        by_prefix: dict[str, int] = {}
        for ref in nameless:
            by_prefix[ref.split("_", 1)[0]] = by_prefix.get(
                ref.split("_", 1)[0], 0) + 1
        print(f"{len(nameless)} alias entry/entries carry no name, so this"
              f" pass cannot look for them:", file=sys.stderr)
        for prefix, n in sorted(by_prefix.items()):
            held = sum(1 for r in names if r.startswith(f"{prefix}_"))
            print(f"  {prefix}_  {n} of {held} nameless"
                  f"  -- e.g. {nameless[0]}", file=sys.stderr)
        print("  an importer wrote `names.setdefault(ref, {})[...]` before"
              " `_other_names` ran; see #1116", file=sys.stderr)
        return 1

    db = game()
    found: list[tuple[str, str, str, list[str]]] = []
    # **Every table with a `spec` column, which this list was not.** `trap`
    # (631 specs) and `racial_trait` (151) were absent, so this walk printed
    # "no printed names in any spec" over 782 specs it had never read -- a
    # check that cannot fail, which `scripts/CLAUDE.md` names as the same fault
    # as a check that is too generous.
    #
    # Both are dormant rather than harmless: `spec.py:_render` has no `t:` or
    # `rt:` branch, so no author is handed either brief today. Adding those
    # branches before this walk was watching would have shipped names on the
    # first day. #415, #419.
    #
    # **And it happened again, to three tables in one day.** `disease`
    # (#389), `associate` (#459) and `terrain` (#458) were each imported with
    # a `spec` column and none was added here -- so three commit messages
    # claimed "`leaks.py --specs` clean" over specs this walk had never read,
    # which is the same false pass `trap` and `racial_trait` gave for 782.
    # Proven by planting a printed monster name in a new table's spec: the
    # walk reported clean.
    #
    # The list being hand-kept is the fault. It stays hand-written for the
    # reason `REVIEWED` does -- a derived "every table with a spec column"
    # would silently start checking a column that is not a brief -- but a new
    # table now has to appear in two places and the second is easy to miss.
    # `#492` is that gap, and what would close it: the two lists reconciled
    # against the set of tables that actually have a spec column, with any
    # exclusion named rather than silently allowed.
    for table in _SPEC_TABLES:
        for ref, spec in db.execute(f"SELECT ref, spec FROM {table}"):
            for line in (spec or "").splitlines():
                for name, refs in _hits(line, index):
                    # Its own name, or a card printed inside it -- `p289b`
                    # belongs to `p289` and may say so.
                    #
                    # **With a boundary, because a bare prefix waives a
                    # real leak.** `f1397` starts with `f139` and is a
                    # different feat, so `f139`'s spec printing `f1397`'s
                    # name was waived as "its own name". The second card
                    # convention is a **letter** suffix (`p289b`, `f960b`)
                    # and a different ref differs in its **digits**, so
                    # refusing a digit boundary keeps the waiver and closes
                    # the hole. Same bug and same fix as `audit.py`'s
                    # `_labelled`, found in the same sweep.
                    if any(_same_card(r, ref) for r in refs):
                        continue
                    if _identifies(name, refs, rules, line):
                        found.append((table, ref, name, refs))
                        break
                else:
                    continue
                break

    seen = {(table, ref) for table, ref, _n, _r in found}
    found = [f for f in found if (f[0], f[1]) not in SPEC_KNOWN]
    for table, ref, _name, refs in found[:40]:
        print(f"{table}.{ref}: prints the name of {', '.join(refs[:3])}")
    if found:
        extra = " (showing 40)" if len(found) > 40 else ""
        print(f"\n{len(found)} specs print another row's printed name{extra}.")
        print("Every one of them is shown to an author verbatim. "
              "See `_cross_reference` in etl/build.py.")
        return 1
    # A baseline that cannot go stale quietly, which is the half a bare
    # allowance gets wrong: an entry whose row has stopped hitting is dead
    # weight and says so, the discipline `DEFERRED` and `todo.py` both apply.
    stale = sorted(k for k in SPEC_KNOWN if k not in seen)
    if stale:
        print("\nSPEC_KNOWN entries no longer hit -- delete them:")
        for table, ref in stale:
            print(f"  {table}.{ref}: {SPEC_KNOWN[(table, ref)]}")
        return 1
    if SPEC_KNOWN:
        print(f"{len(SPEC_KNOWN)} known positional headings, named:")
        for (table, ref), why in sorted(SPEC_KNOWN.items()):
            print(f"  {table}.{ref}: {why}")
    print("no printed names in any spec")
    bad = _self_named_clauses()
    # **Not folded into the `or` chain below**, deliberately: `or`
    # short-circuits, so a pass placed after a red one never runs and its
    # finding is invisible until the earlier one is fixed. Each of these is
    # a different question and all of them should answer on every run.
    verdicts = [
        registered, bad, _self_named_specs(), _cited_in_specs(),
        _unresolved_citations(),
        _unswapped_names(index), _resolved_positions(index),
        _entitled_names(), columns(index),
    ]
    return 1 if any(verdicts) else 0


#: `<Head> (<class>, <book>, page <N>)` -- the compendium's inline citation,
#: used where a list of powers carries no `Associated Powers:` heading.
_CITATION = re.compile(
    r"(?m)^([^\n(]*?)\s+\(([a-z][a-z' ]*),[^)]*page\s+\d+\)"
)

#: Refs as this corpus spells them, for the citation walk. A head that is one
#: has been resolved; a head that is prose has not.
_CITED_REF = re.compile(r"^(?:[pmifrw]\d+[a-z]*\d*|cf:[\w-]+|rt:[\w:-]+|x\d*_?[\w]+)$")


def _unresolved_citations() -> int:
    """A printed citation whose head is still prose, in any spec.

    **The narrow question, and it needs no waiver at all** -- which is the
    whole reason it works where the tree-wide walk does not. A parenthetical
    carrying a class, a book and a page number is not prose, so whatever
    stands in front of it is a name the compendium is citing. There is no
    innocent reading in which it is a mechanic, and so nothing here consults
    `identifies`, `_trusted_vocabulary` or any other judgement about the
    words: the **position** has already answered.

    That is `--cited`'s shape, and `--cited` is the one that works -- 20 real
    leaks on its first run where the wide walk had been clean on every run on
    record, *because* a narrow question inherits none of the waivers' blind
    spots. `scripts/CLAUDE.md` states the general rule this is an instance
    of: "nothing tested the **positions** where a waiver does not apply".

    **It asks whether the head is a ref, not whether it resolves.** The
    earlier draft of this looked the head up in the localisation index and
    failed when it resolved -- which is strictly weaker, because a citation
    naming something the index cannot resolve is *still* a printed name in a
    spec and would have passed. Asking for a ref needs no index and catches
    both.

    Four hits in one spec when this was written -- `feat.f1239`, whose list
    prints no heading so `_associated_refs` never ran on it -- and zero after
    `build._cited_members`, which is why this lands as a gate rather than a
    baseline. #624, with #623 as the extraction half.
    """
    db = game()
    found: list[tuple[str, str]] = []
    for table in _SPEC_TABLES:
        try:
            rows = db.execute(
                f"SELECT ref, spec FROM {table} WHERE spec IS NOT NULL"
            ).fetchall()
        except sqlite3.OperationalError:
            continue
        for ref, spec in rows:
            for head, _cls in _CITATION.findall(spec or ""):
                head = head.strip()
                if not head or _CITED_REF.match(head):
                    continue
                found.append((table, ref))

    for table, ref in sorted(set(found)):
        print(f"{table}.{ref}: a printed citation's head is still prose,"
              f" so the name reached the spec")
    if found:
        print(f"\n{len(set(found))} spec(s) print an unresolved citation."
              f" The head of a `(<class>, <book>, page N)` citation is a"
              f" name by position -- resolve it in the extraction.")
        return 1
    print("every printed citation in a spec resolves to a ref")
    return 0


#: A spec that prints a name the scrub should have swapped, and the reason it
#: is allowed to. Keyed `(table, ref, the ref the name resolves to)`.
#:
#: Empty, deliberately, and it should stay empty: a hit here means a phrase
#: *coincides* with some row's printed name and means something else. A
#: genuine leak belongs in the baseline below, which is work owed, not in an
#: allowance, which is a judgement made.
UNSWAPPED_KNOWN: dict[tuple[str, str, str], str] = {
    # **A coincidence, read.** `#1604`'s candidate collapse made this
    # phrase resolve for the first time -- `m4903a6` against its own
    # `x_` alias, one card under two ids. The phrase is three ordinary
    # words and the spec's sentence is about an altar: *"A snake sigil is
    # chiseled lightly into the front of the altar."* Nothing is owed and
    # swapping it would put a monster ability's ref inside a sentence
    # about masonry.
    ("trap", "t:529", "m4903a6"):
        "the phrase sits inside 'into the front of the altar', which is"
        " about the trap's own masonry and not the ability that shares"
        " those three words -- #1604",
    # **A coincidence, read.** The reprint collapse made this resolve. The
    # phrase is the associate's **own** ability header inside its own stat
    # block -- it sits between the Speed line and the aura it describes --
    # and it happens to be spelled the same as an item three words long.
    # Swapping it would put an item's ref where the creature's own power
    # is named.
    ("associate", "x10_68", "i1409"):
        "the phrase is this associate's own stat block header, sitting"
        " between its Speed line and the aura it introduces, and only"
        " coincidentally the name of an item -- #1604",
    # **A coincidence, read, and the other half of `#1697`.** `#1682`
    # minted 70 companion-ability refs, which handed the general swap
    # seventy new three-word names each printed by exactly one row. One
    # of them is three ordinary words that also appear in this terrain
    # entry's descriptive sentence, where they are the subject of a
    # clause about what the region does to anything warm -- not a
    # reference to a familiar's ability.
    #
    # `#1697` scoped the companion swap to the `companion` and
    # `associate` tables so the substitution stops happening. This is
    # the consequence: with the swap refused, the phrase correctly stays
    # as prose, and the unswapped-name walk then sees a name it cannot
    # account for. Both halves are needed -- the guard alone traded a
    # false swap for a red gate.
    ("terrain", "x2_6", "comp:45a0"):
        "three ordinary words in this region's descriptive sentence,"
        " which only coincidentally spell a companion ability minted by"
        " #1682; swapping it would put a familiar's ref inside a"
        " sentence about terrain -- #1697",
}

#: **60 spec rows when this walk was written; 10 now.** A per-row baseline
#: that may shrink and must not grow -- `cards.KNOWN`'s contract and
#: `fixtures/audited.json`'s, for the reason `scripts/CLAUDE.md` gives: a
#: bare count cannot tell whether a run's hits are the known ones, and
#: cannot see ten healing while ten break.
#:
#: **Safe to write down because every key is a ref.** `(table, row, the ref
#: whose name the row prints)` names no printed text, which is why this can
#: be a list at all where a forbidden-name list could not.
#:
#: Not an allowance. Each one is the ETL's scrub failing to swap a name in a
#: spec an author reads, and the fix is in the extraction.
#:
#: **The 50 that went were one shape, and it was not the one guessed here.**
#: This used to say the split was "a plain Title-Case pair gets swapped and a
#: name holding a lowercase connective does not". The connective was a
#: symptom: `etl.sanitise.identifies` strips function words *before*
#: measuring and then refuses a phrase of fewer than three **content** words
#: whose every word is ordinary rules vocabulary, while this walk counts all
#: the words. So `<rules word> of the <rules word>` was three words to the
#: gate and two to the scrubber -- flagged by one, never offered to the
#: other. Measured across the 60: 51 were exactly that, 8 were a
#: `RULES_TERMS` hit and 1 a `weapon_names()` hit.
#:
#: `build._uniquely_owned` is the second door that closed it: a name printed
#: by exactly one row of twenty-six thousand is believed on its uniqueness
#: where `identifies` disbelieves it on its words. #628.
#:
#: **What is left is 10 and none of it is owed. Looked at, 2026-10-26.**
#: This used to read "correct in general and wrong for these eight", and
#: that is backwards -- the scrubber is right about all eight and the
#: baseline was mislabelling its own entries as debt.
#:
#: **The eight are a false attribution, not a missed swap.** They are feats
#: printing the phrase that is *also* the title of one cleric build's
#: feature, and every one of them means the **keyword category** rather
#: than that row. `f1355` is the plain case: *"Your <phrase> powers that
#: have a range of personal gain a range of close burst 5"* -- that is
#: every power of that keyword, in any divine class, and substituting the
#: warpriest's ref would name one build's feature where the card names a
#: category. All three words of the title are in the rules vocabulary, so
#: `identifies` refuses it, and refusing it is correct.
#:
#: The proof that nothing is missing is in the same specs: where the text
#: *does* mean the class feature, **the swap already happened** --
#: `cf:avenger-f2/cf:cleric-templar-f0/cf:invoker-f0/cf:paladin-f0`, the
#: four-class alternation, appears wherever the sentence is about the
#: feature. So both senses are handled, and the gate is flagging the one
#: that must not be touched.
#:
#: **The two traps print a power's and a feat's name into `trap.spec`**, a
#: table with no content rows: nothing in `content/` is authored from a
#: trap, so no author reads them and nothing renders them. Tier 3 at
#: worst (#447), and it would go the day traps are ingested as rows.
#:
#: So these 10 are **waived with a reason**, not work. The number can still
#: only shrink and a new one is still red, which is the half worth having.
#: #628.
#: **Five more, from `#1604`'s candidate collapse, and they are NOT all
#: the same kind.** The collapse made a phrase resolve when its only
#: other candidates were an `x_` alias or a reprint with no row, which
#: surfaced six findings where the uniqueness test had declined them. One
#: is a coincidence and sits in `UNSWAPPED_KNOWN` above. The other five
#: are real printed names, read one at a time:
#:
#: | entry | the sentence |
#: |---|---|
#: | `cf:warlock-binder-f12s0` | *"You can use `p13649` to summon a <creature>"* |
#: | `cf:warlock-hexblade-f7s0` | the same sentence, the same creature |
#: | `trap.t:125` | *"...being pushed into the `t:125` trap by the <sibling trap> attack"* |
#: | `trap.t:127` | *"Once the <sibling trap> is activated, lightning strikes..."* |
#: | `trap.t:482` | *"If the <sibling hazard> is closed, the hazard is deactivated"* |
#:
#: **The two class-feature entries are real debt and the three traps
#: follow `t:30`'s reasoning.** Both class features print a creature's
#: name into `class_feature.spec`, and a class feature *is* a thing
#: authored from its spec -- so an author would read it, which is tier 2
#: and wants the extraction fixed. `#1635`. The three traps are the same
#: shape as the two trap entries already below: a sibling trap's printed
#: name in a `trap.spec`, where the surrounding text is prose about the
#: room rather than a clause anybody writes a row from.
#:
#: Baselined rather than fixed because the fix is in `etl/sanitise`, which
#: needs a rebuild -- so it belongs to the ETL batch and not to the commit
#: that made the gate able to see them.
#:
#: **And the ETL batch came, so three of them are gone rather than
#: waived.** `#1625` made a trap cite as `t:<id>` instead of `x3_<id>`,
#: which let the cross-reference pass see a sibling trap at all --
#: `t:125`, `t:127` and `t:482` now cite `t:124` and `t:483` where they
#: printed their names. Verified in the rebuild's per-table spec diff
#: before being removed here, not inferred from the gate going quiet: the
#: three specs are read and each carries the ref now.
#:
#: **And the two class features are gone too, which was the real debt.**
#: `#1635`. `build._summoned` swaps a summoned creature's name by its
#: printed frame -- *"summon a <creature>"* -- because neither general
#: test can see these names: measured on `x10_82`, `identifies` answers
#: False (two ordinary content words, which its own note calls chance)
#: and `_uniquely_owned` answers False (a stat block prints the same
#: name). 32 sites across three tables, every one resolving uniquely to
#: an `associate` or `companion` ref.
#:
#: Read out of the rebuild's diff rather than inferred from the gate
#: going quiet: both specs now read `to summon a x10_82.`
UNSWAPPED_BASELINE: frozenset[tuple[str, str, str]] = frozenset({
    ("feat", "f1355", "cf:cleric-warpriest-f0"),
    ("feat", "f1432b", "cf:cleric-warpriest-f0"),
    ("feat", "f1557", "cf:cleric-warpriest-f0"),
    ("feat", "f1622", "cf:cleric-warpriest-f0"),
    ("feat", "f1623", "cf:cleric-warpriest-f0"),
    ("feat", "f1624", "cf:cleric-warpriest-f0"),
    ("feat", "f1625", "cf:cleric-warpriest-f0"),
    ("feat", "f1627", "cf:cleric-warpriest-f0"),
    ("trap", "t:30", "p11722"),
    ("trap", "t:337", "f2247"),
    # **13 found by widening this walk for `#1604`, read one by one, and
    # every one real.** Not a coincidence class: four of them swap a
    # sibling ref in the same sentence and leave this one printed --
    # `feat.f640` cites `rt:r16-t1` and `p1831` correctly with `p2473`'s
    # name between them, and `feat.f1411` cites `w3670` and `w3666` with
    # `w3667`'s name between them. A list of three with two swapped and
    # one not is the scrub failing on one item.
    #
    # The fix is `_cross_reference` in `etl/build.py`, so it costs a
    # rebuild and belongs to the ETL batch: **#1660**. Remove these by
    # reading the specs after that rebuild, never by the gate going quiet.
    #
    # Hidden until now by two different filters. These eight by the
    # monster-reprint ambiguity:
    #
    # **And the last three are now GONE, earned rather than deleted,
    # which closes `#1660` entirely.** `f3291`, `f3507` and `i1821x1`
    # were the residue after `_weapon_list` took the other four, and
    # `#1660` read them as needing a citing *position*. They did not:
    # `#1732` measured that a position matches and the resolver then
    # declines, because each phrase carries 5 to 23 candidates -- a
    # crowd of monster abilities, exactly one character-side ref, and an
    # alias.
    #
    # `build._creature_reprints` collapses that shape: a feat, a racial
    # trait, an item block or a power cannot be citing one particular
    # monster's ability, so in a spec from a non-stat-block table the
    # crowd drops and the one row wins. This gate named all three as
    # "no longer leaking" on the first rebuild after it.
    #
    # The size of that change is the part worth keeping. `#1732` priced
    # it at **289 specs across 8 tables**; it is **4**, because the
    # `> 2`-word threshold `_uniquely_owned` already uses excludes the
    # one- and two-word category nouns that make up the rest. Planted at
    # every loosening: 4 specs at `> 2`, 34 at `>= 2`, 346 at `>= 1`.
    # **The weapon list is GONE, and the four entries are earned off
    # rather than deleted.** They were `f2352`-`f2355`, attributed to
    # `m3310a1` because `weapon` is not a spec table so `_one_real_owner`
    # prefers the creature's card -- the referent was always `w3657`.
    # `732dc3a8`'s `_weapon_list` resolves them: three adjacent members of
    # a printed comma list each naming exactly one weapon makes the list a
    # weapon list, which is the one thing that separates it from the
    # 14-to-38 monster abilities every member also names. This gate
    # reported all four as "no longer leaking" on the first rebuild after
    # it, which is the baseline doing its job in the direction that is
    # easy to get wrong.
    #
    # `f1411` was a fifth and came off earlier, by a different fix.
    #
    # Left as a comment because the next reader's question is whether the
    # entries were deleted or earned, and a removed line cannot say.
    # #1660.
})


def _entitled_names() -> int:
    """A spec printing a racial trait's name where its own prereq names that
    race. The fourth waiver-free question.

    `--cited`, `--categories` and `_unswapped_names` are the other three, and
    this one's discriminator is new: not uniqueness, but **entitlement**. A
    feat whose prerequisite requires `r24` and whose spec prints a phrase
    equal to one of `r24`'s printed trait names is naming that trait -- there
    is nothing else on the page it could be -- so no word count and no
    vocabulary test is needed, and none may be applied.

    That matters because the names involved are exactly the shape every other
    gate waives. Measured when this was written, **21 specs** printed one and
    every single run of `leaks.py`, `--specs` and `--cited` on record had
    reported clean:

        4 races printing a parent's trait after "This benefit replaces"
       14 feats naming a required race's trait in running prose
        3 of those 14 a substring of a longer name in the same sentence

    `identifies` waives them because they are one or two ordinary words.
    `_uniquely_owned` cannot reach them either: it believes a name printed by
    exactly one row, but only above two words. Lowering that threshold is not
    available -- there are 11,680 uniquely-owned two-word names and 1,264
    one-word ones in this corpus, so believing them all would put a ref in
    the place of every coincidental pair.

    **Case-sensitive, for the same reason `build._required_race_traits` is,
    and the guard is load-bearing**: dropped, this gate reports 31 rows where
    11 are real. A printed name is Title Case and the ordinary word is not,
    so "your Ferocity" is a leak and "fought with ferocity" is prose. The
    checker and the scrubber have to count the same way or 124 specs ship a
    name while both halves believe they agree -- this file's own history.
    """
    db = game()
    traits: dict[str, dict[str, str]] = {}
    try:
        rows = db.execute("SELECT ref, race FROM racial_trait").fetchall()
    except sqlite3.OperationalError:
        return 0
    printed = localisation()
    for ref, race in rows:
        name = ((printed.get(ref) or {}).get("name") or "").strip()
        if len(name) >= 3:
            traits.setdefault(race, {})[name] = ref

    found: list[tuple[str, str, str, str]] = []
    want = re.compile(r'"race"\s*:\s*"(r\d+)"')
    for ref, prereq, spec in db.execute(
        "SELECT ref, prereq, spec FROM feat WHERE spec IS NOT NULL"
    ):
        for race in want.findall(prereq or ""):
            for name, owner in traits.get(race, {}).items():
                if owner.startswith(ref) or ref.startswith(owner):
                    continue
                if re.search(rf"\b{re.escape(name)}\b", spec):
                    found.append(("feat", ref, owner, name))

    if found:
        for table, ref, owner, _name in sorted(set(found))[:40]:
            print(f"{table}.{ref}: prints the name of {owner}, whose race"
                  f" its own prerequisite requires")
        print(f"\n{len(set(found))} spec(s) print a racial trait's name their"
              " own prerequisite entitles them to name.")
        print("Every one is shown to an author verbatim. The fix is"
              " `_required_race_traits` in etl/build.py -- there is no"
              " coincidence to waive here, because the prerequisite is the"
              " proof.")
        return 1
    print("no spec prints a trait name its own prerequisite names")
    return 0


#: A monster or a monster's ability, by ref shape. `m<digits>` and
#: `m<digits>a<n>`, never `cf:`, `p`, `w`, `rt:` or an `x<n>_` id.
_CREATURE_REF = re.compile(r"^m\d+")


def _mechanical_phrase(phrase: str) -> bool:
    """Is every word of this phrase vocabulary rather than a name?

    **`--cited`'s filter, asked at the two-word threshold**, and the reason
    `_unswapped_names` can ask about two-word names at all. That function's
    docstring predicts the floor and `#1604` measured it: at `>= 2` words
    the walk reports **872** findings, which is unreadable and would need a
    several-hundred-entry baseline. With this waiver it reports **5**, and
    5 of 5 were read and are real printed card names.

    Measured: of 12,986 two-word phrases resolving to one ref, **9,770 are
    mechanical** by this test -- a printed card very often is named for the
    thing it does, so the name and the prose about the mechanic are the
    same two words.

    **Scoped to two-word phrases at the call site, and that is load-bearing
    rather than tidiness.** Planted: applied at every length it silences
    **20 of the 25** baselined findings -- every pre-existing one and all
    eight the reprint collapse found -- each already read and recorded as
    real. The gate does report that, because `UNSWAPPED_BASELINE` reds on
    an entry that stops leaking; but what it would be reporting is
    `scripts/CLAUDE.md`'s *"a stale waiver cannot tell 'the duplication was
    fixed' from 'this check went blind'"*, and only the second is
    dangerous. Scoping keeps the question the waiver answers the one it was
    measured on.

    Verbatim-or-stem, which is `--cited`'s own test and for its reason:
    a ruling seated a two-word implement category and a stem-only test
    refused to apply it.
    """
    raw = re.findall(r"[A-Za-z']+", phrase)
    return bool(raw) and all(
        w.lower() in _trusted_vocabulary() or _stem(w) in _trusted_vocabulary()
        for w in raw)


def _one_real_owner(index: dict[str, list[str]]) -> dict[str, str]:
    """Every phrase that names exactly one *implementable* ref, by owner.

    `len(refs) == 1` was the whole test, and it declined a phrase whose
    extra candidates are **not candidates**. `#1604` found three shapes
    of spurious ambiguity:

    * an **`x_<ref>` alias** -- the same card under a cross-reference id,
      the same number, the name differing only in case, and no row of its
      own. `trap.t:529` is the pure case: `m4903a6` against
      `x_m4903a6`, two refs for one card.
    * a **reprint with no row** -- a monster's copy of a character card,
      or a `feat` and a `power` entry for one printed thing. Four of the
      five findings are this.

    So the test becomes *"how many of the candidates could an author
    actually mean"*: drop an `x_` alias of a candidate already present,
    then keep the ones a `_SPEC_TABLES` row exists for. One survivor is
    as unambiguous as one candidate.

    **Why preferring the rowed candidate is safe HERE and would not be in
    a scrub.** This gate only *reports* that a spec prints a name it never
    cites. If the preference picks the wrong referent of two, the finding
    is still true and only the attributed ref is off. A scrub rewriting
    the text has no such slack, which is what `#1604`'s own warning is
    about -- so this reasoning does not transfer to `sanitise`.

    Measured: five new findings at the live threshold, and **5 of 5 are
    real printed card names** rather than generic combat phrases.

    **It does NOT close `#1604`'s own three rows**, and that is worth
    saying where the code is. Those print a two-word name, and the
    `> 2` threshold at the call site excludes it independently -- at
    `>= 2` the walk reports **797** findings, which is the coincidence
    floor the docstring above predicts and a change of a different size.
    """
    rowed: set[str] = set()
    for table in _SPEC_TABLES:
        try:
            rowed |= {r[0] for r in game().execute(f"SELECT ref FROM {table}")}
        except sqlite3.OperationalError:
            continue
    out: dict[str, str] = {}
    by_rowed = by_alias = by_reprint = 0
    for phrase, refs in index.items():
        pool = [r for r in refs
                if not (r.startswith("x_") and r[2:] in refs)]
        # **A monster's reprint WITH a row of its own**, which is the third
        # shape `#1604`'s title names and the one that was never done. The
        # branch above drops a reprint that has no row; a monster's copy of
        # a character card has a `monster_power` row, so both candidates
        # were "real", `len(real) == 2`, and the phrase was dropped. That
        # is the filter that kept `#1604`'s own rows invisible after the
        # collapse landed -- the issue reported one remaining filter and
        # there were two.
        #
        # Constrained to leave a ROWED candidate, which is not fussiness:
        # unconstrained it prefers a bare `x12_` cross-reference id with no
        # row anywhere, and 6 of the 15 findings it then produced were a
        # stat block naming its own ability header or ordinary prose.
        if len(pool) > 1:
            character = [r for r in pool
                         if not _CREATURE_REF.match(r) and r in rowed]
            if character:
                by_reprint += len(character) < len(pool)
                pool = character
        real = [r for r in pool if r in rowed]
        if len(real) == 1:
            out[phrase] = real[0]
            by_rowed += len(refs) > 1
        elif len(pool) == 1:
            out[phrase] = pool[0]
            by_alias += len(refs) > 1
    # **Both halves are counted, because neither has a plant.** Reverting
    # the whole collapse reports five baseline entries healed and exits 1.
    # Reverting the `x_` half ALONE changed nothing: the phrases it
    # resolves on its own yield no finding today, so a verdict cannot see
    # it going dead. The honest gate for that branch is therefore
    # arithmetic -- `browser.py`'s `(of N asked)` lesson, that a count of
    # passes says nothing about how many questions were asked. #1604.
    _one_real_owner.counts = (by_rowed, by_alias, by_reprint)  # ty: ignore[missing-attribute]
    return out


def _unswapped_names(index: dict[str, list[str]]) -> int:
    """A spec printing a name it never cites. The waiver-free question.

    **The third position where `identifies` must not be consulted**, after
    `--cited` and `--categories`. The tree-wide walk waives a multi-word name
    made of ordinary words in running prose -- rightly, and that is #494's
    blind spot -- so `--specs` reports clean over a `Requirement:` line
    reading "you must use this power with your <three ordinary words>" where
    the sibling card two refs along correctly says `w3742`.

    **Uniqueness is the discriminator**, which is the insight `--cited` is
    built on. A phrase resolving to **one** ref, in a spec that never cites
    that ref, is not a coincidence worth waiving: the scrub was supposed to
    swap it and did not. A phrase resolving to *several* refs usually is a
    coincidence -- a printed monster ability very often is a generic combat
    phrase -- so those are left to the tree-wide walk and its waivers, the
    same split `--cited`'s `_trusted_vocabulary` makes.

    Measured when it was written: of 4,171 printed names holding a lowercase
    connective, 69 appear in a spec that never cites their ref -- and
    **17 of those resolve uniquely**, across 30 spec rows. Every one was
    reported clean by `--specs` on every run on record.

    Three or more words, because the two-word case is where coincidence
    lives and the two-word names are also the ones the scrub gets right:
    the observed pattern is that a name with a lowercase connective in the
    middle survives, and a plain Title-Case pair does not.
    """
    db = game()
    unique = {
        phrase: owner for phrase, owner in _one_real_owner(index).items()
        if len(phrase.split()) > 2
        or (len(phrase.split()) == 2 and not _mechanical_phrase(phrase))
    }
    found: list[tuple[str, str, str]] = []
    for table in _SPEC_TABLES:
        try:
            rows = db.execute(
                f"SELECT ref, spec FROM {table} WHERE spec IS NOT NULL"
            ).fetchall()
        except sqlite3.OperationalError:
            continue
        for ref, spec in rows:
            low = (spec or "").lower()
            for phrase, owner in unique.items():
                if phrase not in low:
                    continue
                # Its own name is its own business -- `p289b` belongs to
                # `p289` and may say so -- and a spec that *does* cite the
                # ref has been swapped and is merely repeating itself.
                if owner.startswith(ref) or ref.startswith(owner):
                    continue
                if owner in (spec or ""):
                    continue
                if (table, ref, owner) in UNSWAPPED_KNOWN:
                    continue
                found.append((table, ref, owner))

    # The baseline is subtracted *after* the walk, so the report can say
    # what healed as well as what is new -- a count alone could not.
    every = sorted(set(found))
    fresh = [k for k in every if k not in UNSWAPPED_BASELINE]
    healed = sorted(UNSWAPPED_BASELINE - set(every))

    for table, ref, owner in fresh[:40]:
        print(f"{table}.{ref}: prints the name of {owner} and never cites it")
    if fresh:
        extra = " (showing 40)" if len(fresh) > 40 else ""
        print()
        print(f"{len(fresh)} NEW spec(s) print a name the scrub left behind"
              f"{extra}.")
        print("Every one is shown to an author verbatim. Fix the extraction "
              "-- see `_cross_reference` in etl/build.py -- or, if the "
              "phrase genuinely means something else, name the coincidence "
              "in `UNSWAPPED_KNOWN`.")
        return 1
    if healed:
        print(f"{len(healed)} baseline entr"
              f"{'y' if len(healed) == 1 else 'ies'} no longer leak -- take "
              f"them out of `UNSWAPPED_BASELINE`:")
        for key in healed[:20]:
            print(f"  {key[0]}.{key[1]} no longer prints {key[2]}'s name")
        return 1
    by_rowed, by_alias, by_reprint = getattr(
        _one_real_owner, "counts", (0, 0, 0))
    print(f"no NEW spec prints a uniquely-resolving name it does not cite "
          f"({len(UNSWAPPED_BASELINE)} known and waived with a reason --"
          f" see UNSWAPPED_BASELINE, #628)")
    print(f"  the candidate collapse resolves {by_rowed} ambiguous phrase(s)"
          f" by preferring the one with a row, {by_alias} by dropping an"
          f" `x_` alias of a candidate already present and {by_reprint} by"
          f" dropping a creature's reprint of a character card")
    # **Arithmetic, for the reason `browser.py`'s `(of N asked)` gives.**
    # Neither the `x_` half nor the reprint half has a verdict that can go
    # dead on its own -- reverting either changed no finding when it was
    # written -- so the count is the only thing that can tell a branch
    # that stopped resolving anything from one with nothing to resolve.
    two = sum(1 for p in _one_real_owner(index)
              if len(p.split()) == 2 and not _mechanical_phrase(p))
    print(f"  the two-word threshold admits {two} non-mechanical phrase(s);"
          f" a phrase whose every word is vocabulary is waived, which is"
          f" what keeps this question affordable at two words (#1604)")
    return 0


#: How many words of lead-in identify a position. Three is what the corpus
#: wanted: two collapses `you gain the` into `gain the`, which also heads
#: `gain the following`, and four splits one position into a dozen.
_LEAD = 3

#: How often a lead-in must carry a **ref** before this walk will believe a
#: name sitting in it is a missed swap, and the share of names it tolerates.
#: Ten and a half: at ten resolutions the position is a habit of the
#: compendium rather than an accident, and a position where names outnumber
#: half the refs is a position the scrub does not really handle.
_RESOLVED_ENOUGH = 10
_NAME_SHARE = 0.5

#: Anything that looks like a ref rather than a word. Deliberately narrow --
#: `b:c128-3`, `cf:druid-f1s2`, `m5441a5`, `x2_56`, `rt:r68-t3`, `t:80` --
#: because a bare word with a digit in it must not be counted as a
#: resolution, or every damage expression inflates the denominator.
_LOOKS_REF = re.compile(r"^(?:[a-z]+:[\w:-]*\d[\w:-]*|[a-z]{1,3}\d[\w:_-]*)$")

#: **Two ordinary words in a position the scrub demonstrably handles.**
#: `_unswapped_names` asks the same question and requires **three or more**
#: words, deliberately -- the two-word case is where coincidence lives, and
#: every one of these names is two dictionary words, so `identifies` waives
#: them and `_trusted_vocabulary` cannot tell them apart either. Measured:
#: all 23 distinct names here are made entirely of trusted vocabulary, which
#: is the premise of #340 restated.
#:
#: So the discriminator is **position and nothing else**: the same three-word
#: lead-in, in the same corpus, resolving a ref at least ten times and a name
#: here. `you gain the` resolves 207 times and failed 4; `you must worship`
#: 10 and 1, and in that one the sentence resolves a second deity correctly
#: two words away. That narrows 796 occurrences of the two-word class to 34
#: with no vocabulary judgement anywhere, which is what gives this pass none
#: of the waivers the tree-wide walk needs.
#:
#: **Everything below is a coincidence, hand-read, and none of it is owed.**
#: Each is a printed name that is also a generic mechanic, category or
#: setting word, so the position is right and the match is not:
#:
#: * `m5441a5` nine times, and `m6361a4` -- a setting's magic system, whose
#:   name a monster ability shares. The `x_p4494` shape #340 already names.
#: * `i192` -- an implement **category** every divine power's Requirement
#:   names, which is also one item's printed name. Broadest of the lot: 87
#:   spec rows.
#: * `rt:r8-t1`, `m1531a2`, `m4746a1`, `f2255` -- a resistance, a heal, a
#:   weapon type and the familiar mechanic, each also the title of one row.
#: * `m3999a5`, `x1_122` -- a name beginning with the definite article, so
#:   the match starts on the preceding `the` and the phrase is prose.
#: * `f1113` in `m1116a1` -- two monsters sharing an ability title.
#: * `p15832`, `m2927` -- read both and could not settle them from the
#:   sentence; left as coincidences because a *wrong* swap points an author
#:   at the wrong row, which is worse than a name a reader can see.
#: * `p12746` in `p13341` -- **the one I nearly got wrong.** The sentence
#:   names a creature the power *summons*, whose printed name happens to be
#:   another power's. It wants a summon ref and must not take this one.
#:
#: Breadth is why the list reads this way and is not a rule: the generic ones
#: are the broad ones, 87 and 28 and 17 spec rows against 1 to 4 for every
#: genuine citation -- but two coincidences sit at breadth 0 and 1, inside
#: any threshold that keeps all the genuine ones. A ranker, not a gate, the
#: same verdict `triage.py` carries.
#:
#: **`f3270` is the sixth of an identical family and was added by the check
#: getting STRONGER, not by a spec changing.** `f3190`, `f3244`, `f3262`,
#: `f3267` and `f3269` were already here for `m5441a5`, and `f3270` says the
#: same thing its siblings say -- the phrase is the *character's* own
#: feature, and the monster ability that shares the printed name is the
#: coincidence. Nothing in the index holds that name character-side, which
#: is why the scrub cannot resolve it and why a waiver is the answer rather
#: than an extraction fix.
#:
#: What made it visible is worth recording, because it looks like a
#: regression and is the opposite. This pass measures the compendium's own
#: habit -- how often a ref follows each three-word lead-in -- and `#1033`
#: put `p7635` directly after *"benefit when your"* in `f1416`, which is
#: `f3270`'s lead-in exactly. So the detector learned one more position and
#: immediately found a sixth coincidence in a family it already knew. The
#: spec is byte-identical across that rebuild: measured, `f3270` is not
#: among the 13 feat specs `#1033` moved, and it carries the phrase in a
#: copy of the database taken before the batch.
#:
#: Shrinks, never grows. #340.
POSITION_BASELINE: frozenset[tuple[str, str, str]] = frozenset({
    # **Nine trap coincidences, read one at a time.** `#1625`.
    #
    # These became visible rather than new: a trap's printed name resolved
    # to `x3_<id>` until that change, and `x3_` tokens are not rows, so the
    # position test had nothing to compare against. With traps citing
    # `t:<id>` the test can see them, and every one of the nine is the
    # printed **words** rather than a reference to the trap of that name.
    #
    # Read in full, each of the nine:
    #
    # * `t:264` describes the creature its own snare catches -- the words
    #   are a species of animal, and `t:39` is a trap named for the same
    #   two ordinary words;
    # * `t:268`'s own lead paragraph describes the thing the trap IS, and
    #   `t:42` is a different trap with the same printed name;
    # * `t:34` says what it releases when triggered -- an object, not the
    #   trap `t:458` that is named after that object;
    # * `t:35` is a crowd hazard whose own prose names the crowd's state;
    # * `t:370` says what the trap *consists of* -- eight clusters of the
    #   objects `t:369` is named for;
    # * `t:394` and `t:396` likewise describe their own components;
    # * `m3457a3` and `m3459a3` are two stat blocks of one creature
    #   describing the machine in their own lair, which `t:429` is also
    #   named after.
    #
    # Six of the nine are a trap naming a **component of itself**, which
    # is why no extraction fix is possible: the words are the right words
    # and the trap of that name is the wrong referent.
    ("monster_power", "m3457a3", "t:429"),
    ("monster_power", "m3459a3", "t:429"),
    ("trap", "t:264", "t:39"),
    ("trap", "t:268", "t:42"),
    ("trap", "t:34", "t:458"),
    ("trap", "t:35", "t:941"),
    ("trap", "t:370", "t:369"),
    ("trap", "t:394", "t:393"),
    ("trap", "t:396", "t:395"),
    ("feat", "f748", "rt:r8-t1"),
    ("feat", "f1712", "f2255"),
    ("feat", "f2099", "m4746a1"),
    ("feat", "f3068", "f1113"),
    ("feat", "f3190", "m5441a5"),
    ("feat", "f3244", "m5441a5"),
    ("feat", "f3262", "m5441a5"),
    ("feat", "f3267", "m5441a5"),
    ("feat", "f3269", "m5441a5"),
    ("feat", "f3270", "m5441a5"),
    ("item_block", "i580x1", "m5441a5"),
    ("item_block", "i630p1", "i192"),
    ("item_block", "i694x1", "m5441a5"),
    ("item_block", "i2749p1", "m3999a5"),
    ("monster_power", "m1116a1", "f1113"),
    ("monster_power", "m2011a1", "p15832"),
    ("monster_power", "m3546a4", "m1531a2"),
    ("power", "p11841", "m2927"),
    ("power", "p13341", "p12746"),
    ("power", "p13952", "x1_122"),
    ("power", "p13952b", "x1_122"),
    ("terrain", "x2_68", "m6361a4"),
    ("terrain", "x2_140", "m5441a5"),
    # **A power source, not the card printed under the same phrase**, and
    # the clearest instance in this list of what it is for: the position is
    # a citing one (*use*, *using*, *with*) and the name really is there,
    # so every test this walk has says swap it -- and swapping it states a
    # rule the page does not state.
    #
    # These four held the **ref** until `d63088a2` and now hold the phrase,
    # so the baseline grew. That is the one direction a shrink-only
    # baseline may move: the specs got better. #1152 measured the split
    # over all 14 citations -- 5 in a citing position are the card and are
    # still swapped, 9 behind an indefinite article are the source and are
    # not.
    #
    # **Corpus vocabulary rather than a leak**, which is the evidence that
    # this is a coincidence and not a debt: 130 specs across the 15 tables
    # print one of the six source phrases -- arcane 63, divine 21, psionic
    # 16, martial 15, primal 13, shadow 2 -- and five of the six name no
    # card, so 109 of the 130 have never been a finding. The gate can only
    # see the one that collides.
    ("feat", "f1509", "p929"),
    ("feat", "f1511", "p929"),
    ("feat", "f1754", "p929"),
    ("feat", "f3621", "p929"),
})

#: **Real misses, hand-read, with no position built for them yet.** Separate
#: from `POSITION_BASELINE` on purpose: that one is *waived* -- a coincidence
#: the scrub must not touch -- and these are **owed**. One frozenset could
#: not say which, and a baseline that cannot tell a waiver from a debt is
#: the thing `audit.py`'s own note calls a bare allowance.
#:
#: Each is a citation the compendium writes in a position `_elsewhere` and
#: `_granted` do not read. **Empty, and that is the end of #340's
#: residual** -- 34 occurrences in a lead-in the scrub resolves elsewhere,
#: all 34 now either swapped or read and waived.
#:
#: How the last ones went, because the route matters more than the count:
#:
#: * **four by position** -- `build._CITING`'s `when you use`,
#:   `use of your`, `affected by your` and `squares of a`, each measured
#:   over the live specs before being turned on and each with a negative
#:   control.
#: * **three by hand**, in `build._HAND_SWAPS`, keyed on refs. Those three
#:   are the ones no position can decide, and the measurement that says so
#:   is worth keeping: a phrase before a parenthesised *see* looks like the
#:   most generally useful position in the corpus and is **6 of 8** -- with
#:   both wrong ones reading *"(see below)"* exactly as two of the right
#:   ones do. What separates them is whether the thing described below has
#:   a **ref of its own**, which is not a question about position.
#:
#: **Kept as an empty frozenset rather than deleted**, with the gate still
#: reporting it, because the next occurrence of this shape wants somewhere
#: to go that is visibly *owed* rather than waived -- which is the whole
#: distinction this pair of baselines exists to draw. Deleting it would
#: leave only the waiver list, and a new real miss would then have to be
#: argued into the wrong one.
#:
#: And `f1591` is a floor confirmed: its clause names **three** powers and
#: one resolved, so the other two are absent from the index or not uniquely
#: owned. The gate will say so if they ever become either.
#:
#: Shrinks, never grows, and unlike the waivers above **every entry here is
#: work**. #340 holds the reasoning.
POSITION_OWED: frozenset[tuple[str, str, str]] = frozenset()


def _resolved_positions(index: dict[str, list[str]]) -> int:
    """A spec printing a name where the scrub usually writes a ref.

    The **fourth** position where `identifies` must not be consulted, after
    `--cited`, `--categories` and `_unswapped_names`, and the one that
    finally reaches the two-word class those three leave alone. See
    `POSITION_BASELINE` for why position is the only discriminator that
    works here and why vocabulary is not.

    Two passes over the specs. The first counts, for every three-word
    lead-in, how often a **ref** follows it -- that is the compendium's own
    habit, measured rather than declared. The second asks where a uniquely
    resolving two-word name sits in one of those positions instead.

    Not a count: a `(table, ref, owner)` baseline, so one entry healing
    while another breaks cannot cancel out. The same shape as
    `UNSWAPPED_BASELINE` and `keywords.json`, and for the reason given
    there.
    """
    db = game()
    unique = {
        phrase: refs[0] for phrase, refs in index.items()
        if len(refs) == 1 and len(phrase.split()) == 2
    }
    rows: list[tuple[str, str, str]] = []
    for table in _SPEC_TABLES:
        try:
            rows += [
                (table, ref, spec) for ref, spec in db.execute(
                    f"SELECT ref, spec FROM {table} WHERE spec IS NOT NULL"
                ).fetchall()
            ]
        except sqlite3.OperationalError:
            continue

    from collections import Counter

    resolved: Counter[str] = Counter()
    named: dict[str, list[tuple[str, str, str]]] = {}
    for table, ref, spec in rows:
        low = (spec or "").lower()
        words = re.findall(r"[a-z0-9:'_-]+", low)
        for i, word in enumerate(words):
            lead = " ".join(words[max(0, i - _LEAD):i])
            if not lead:
                continue
            if _LOOKS_REF.match(word):
                resolved[lead] += 1
                continue
            owner = unique.get(" ".join(words[i:i + 2]))
            if owner is None:
                continue
            # Its own name is its own business, and a spec that cites the ref
            # has been swapped and is merely repeating itself -- both
            # exactly as `_unswapped_names` has it.
            if owner.startswith(ref) or ref.startswith(owner):
                continue
            if owner in (spec or ""):
                continue
            named.setdefault(lead, []).append((table, ref, owner))

    found = {
        key
        for lead, hits in named.items()
        if resolved.get(lead, 0) >= _RESOLVED_ENOUGH
        and len(hits) <= resolved[lead] * _NAME_SHARE
        for key in hits
    }
    known = POSITION_BASELINE | POSITION_OWED
    fresh = sorted(found - known)
    healed = sorted(known - found)

    for table, ref, owner in fresh[:40]:
        print(f"{table}.{ref}: prints {owner}'s name where the scrub writes"
              f" a ref")
    if fresh:
        extra = " (showing 40)" if len(fresh) > 40 else ""
        print()
        print(f"\n{len(fresh)} spec(s) print a name in a position the scrub"
              f" resolves elsewhere{extra}.")
        print("Every one is shown to an author verbatim. Read the sentence "
              "before swapping it -- a name in a citing position can still "
              "mean a creature the row summons, which is how one of "
              "POSITION_BASELINE's entries got there. Fix the extraction in "
              "`_cross_reference`, or name the coincidence in "
              "`POSITION_BASELINE` with the reason.")
        return 1
    if healed:
        where = {
            True: "POSITION_OWED -- it is resolved, so take it out",
            False: "POSITION_BASELINE -- take it out",
        }
        print(f"{len(healed)} known entr"
              f"{'y' if len(healed) == 1 else 'ies'} no longer hit:")
        for key in healed[:20]:
            print(f"  {key[0]}.{key[1]} no longer prints {key[2]}'s name"
                  f" -- {where[key in POSITION_OWED]}")
        return 1
    # **The owed ones are named on every run, not just counted**, because
    # they are the only half of this report that is work. A number alone
    # would read the same as the waivers beside it.
    print(f"no NEW spec prints a two-word name where the scrub resolves a "
          f"ref ({len(POSITION_BASELINE)} coincidences read and waived, see "
          f"POSITION_BASELINE)")
    if not POSITION_OWED:
        print("  0 real misses owed -- all 34 are swapped or read and "
              "waived (#340)")
        return 0
    print(f"  {len(POSITION_OWED)} real miss(es) still owed, each wanting a "
          f"position nothing reads yet -- see POSITION_OWED, #340:")
    for table, ref, owner in sorted(POSITION_OWED):
        print(f"    {table}.{ref} prints {owner}'s name")
    return 0


#: A labelled clause as the ETL leaves one: `<ref> : <sentence>`.
_CLAUSE = re.compile(r"^([A-Za-z0-9:_.-]+) : (.*)$")


#: **A spec printing the name of a ref it itself cites.** Real misses, owed
#: rather than waived -- the distinction `POSITION_OWED` draws and the
#: reason this is a separate frozenset from anything that means "read and
#: dismissed". Each entry is a leak the ETL must stop writing; the list
#: shrinks and never grows.
#:
#: One entry, which is the honest state of it rather than a sample.
#: `#1058`, split out of `#1033` because a *suffix* printed with no citation
#: at all is a different question with a different cause.
CITED_IN_SPEC_OWED: frozenset[tuple[str, str, str]] = frozenset({
    ("feat", "f3391", "cf:psion-f0"),
})


def _cited_in_specs() -> int:
    """Does a spec print the name of a ref it also cites? `#1058`.

    **`--cited` asks exactly this of tracked files and nothing asked it of a
    spec column.** That question found 20 real leaks on its first run which
    every previous tree-wide walk had called clean, and the reason it could
    is the reason it transfers here: a **cited ref makes the position
    exact**, so this needs none of the breadth judgement the broad name
    search lives or dies by. Same argument as `_self_named_clauses` one
    column over.

    The four tree-walking passes cannot reach this by construction. They
    read **tracked files only** and `data/game.db` is git-ignored, so no
    amount of widening them would ever look at a `spec`.

    It matters more here than in a tracked file, which is worth saying
    plainly: a spec is what `scripts/spec.py` hands an authoring agent, and
    it is what `api/wire.py:_spec_lines` falls back to when the localisation
    is absent -- so a name in a spec is one `CE_NAMES` default away from
    being rendered to a player. That is `#467`'s exposure, and `#1033`
    records a `power` row where it is live.

    **The one waiver is `cited()`'s own and is copied rather than
    reinvented**: a name whose every word is trusted mechanical vocabulary
    is not evidence, because a monster ability named for a generic combat
    phrase appears in prose that means the phrase. Dropping that waiver on
    the broad walk was measured at 3,885 hits across 3,130 specs, nearly all
    innocent -- `_self_named_clauses` records the number.
    """
    names = localisation()
    if not names:
        print("  (no localisation, so no spec can be checked against a name)")
        return NOTHING_IN_SCOPE
    mechanical = _trusted_vocabulary()

    db = game()
    hits: list[tuple[str, str, str]] = []
    checked = cites = 0
    for table in _SPEC_TABLES:
        for ref, spec in db.execute(f"SELECT ref, spec FROM {table}"):
            text = spec or ""
            if not text:
                continue
            checked += 1
            found = set(CITED_REF.findall(text))
            if not found:
                continue
            cites += len(found)
            folded = _fold(text).lower()
            for other in sorted(found):
                # **Its own name in its own spec is self-reference**, which
                # `_self_named_clauses` is about and this must not re-report.
                if other == ref:
                    continue
                name = (names.get(other) or {}).get("name", "")
                if len(name) < CITED_MIN:
                    continue
                if _fold(name).lower() not in folded:
                    continue
                words = [_stem(w) for w in re.findall(r"[A-Za-z']+", name)]
                if words and all(w in mechanical for w in words):
                    continue
                hits.append((table, ref, other))

    fresh = [h for h in hits if h not in CITED_IN_SPEC_OWED]
    gone = sorted(CITED_IN_SPEC_OWED - set(hits))
    for table, ref, other in fresh:
        print(
            f"  {table}.{ref} prints the name of {other}, which it also"
            f" cites -- the ref is there, so the name is a leak rather than"
            f" a reference. See `etl/build._label_refs` for the swap."
        )
    if gone:
        print(
            f"  {len(gone)} owed entry(ies) no longer leak -- shrink"
            f" `CITED_IN_SPEC_OWED`: {', '.join(f'{t}.{r}' for t, r, _ in gone)}"
        )
    print(
        f"  {checked} spec(s) carry text and cite {cites} ref(s);"
        f" {len(hits)} print a cited ref's name"
        + (f", {len(CITED_IN_SPEC_OWED)} of them owed" if hits else "")
    )
    return 1 if fresh else 0


def _self_named_clauses() -> int:
    """Does a labelled clause print the name of its own label? #528.

    **The walk above cannot answer this and must not be made to.** It runs
    every spec past `identifies`, which waives a two-word name built of two
    ordinary words -- and `p1458`'s name is two words that are *both* in the
    rules vocabulary. So the leak this catches sat in a brief under a
    reported-clean `--specs` for as long as the feat has been imported.

    Removing that waiver is not the fix and has been measured rather than
    argued: the same sweep with it off reports **3,885** hits across 3,130
    specs, nearly all innocent -- a monster ability named for a generic
    combat phrase, mentioned in prose that means the phrase. Vocabulary
    cannot separate the two cases at spec scale.

    **Position can, which is why this is a separate walk.** A labelled
    clause belongs to its label: in `p1458 : ...`, the sentence is about
    `p1458`, so `p1458`'s own name inside it is self-reference by
    construction and needs no waiver and no judgement. 733 such clauses
    exist and the honest count of leaks is 0 or it is a bug.

    The same argument `etl/build._label_refs` makes for the label itself --
    "in this position it is never a coincidence" -- one clause further
    along. `etl/build._self_named_clauses` is the pass that fixes it; this
    is the half that notices when it stops working.
    """
    names = localisation()
    own: dict[str, list[str]] = {}
    for ref, entry in names.items():
        name = _fold((entry or {}).get("name", "")).lower().strip()
        if len(name) >= 4:
            own.setdefault(ref, []).append(name)

    db = game()
    bad: list[tuple[str, str, str]] = []
    clauses = 0
    for table in _SPEC_TABLES:
        for ref, spec in db.execute(f"SELECT ref, spec FROM {table}"):
            for line in (spec or "").splitlines():
                m = _CLAUSE.match(line)
                if m is None or m.group(1) not in own:
                    continue
                clauses += 1
                flat = _fold(m.group(2)).lower()
                if any(n in flat for n in own[m.group(1)]):
                    bad.append((table, ref, m.group(1)))

    print(f"  {clauses} labelled clause(s) read")
    for table, ref, label in bad:
        print(f"  {table}.{ref}: its {label} clause prints {label}'s own name")
    if bad:
        print(f"\n{len(bad)} clause(s) name their own label -- "
              "see `_self_named_clauses` in etl/build.py")
        return 1
    print("no labelled clause prints the name of its own label")
    return 0


def _self_named_specs() -> int:
    """Does a spec print the name of the row it IS? `#1725`.

    The sibling of `_self_named_clauses` above, one level out, and it
    exists because that one could not see this: it walks `<ref> :
    <sentence>` lines, and a class feature's spec is a **paragraph**. So
    19 specs printed their own name under a reported-clean `--specs` for
    as long as those rows have been imported, and every one of the 19 was
    a `class_feature`.

    **The same positional argument, one scope wider.** A labelled clause
    belongs to its label; a spec belongs to its row. So the row's own name
    inside its own spec is self-reference by construction, which is why
    this needs no waiver and no vocabulary test -- `#528` measured that a
    vocabulary one cannot work at spec scale (3,885 hits, nearly all
    innocent).

    **And the waiver is exactly what hid five of the 19.** Their names are
    two ordinary words, which `identifies` waives in running prose --
    correctly, since that is `#494`'s budget ceiling. Position licenses
    what vocabulary may not.

    The plural is checked too, because one of the 19 printed its name that
    way. Singular-only left it reported clean.

    `etl/build._feature_row` is the pass that fixes it; this is the half
    that notices when it stops working, which is the role `#528` gives
    the walk above and the reason that fix has not regressed.
    """
    names = localisation()
    own: dict[str, list[str]] = {}
    for ref, entry in names.items():
        name = _fold((entry or {}).get("name", "")).lower().strip()
        if len(name) < 4:
            continue
        forms = [name] if name.endswith("s") else [name, f"{name}s"]
        own[ref] = forms

    # **`class_feature` only, and the scope is the whole difference
    # between a gate and a wall.** Run over all 16 spec tables this
    # reports **476**, of which **401 are `monster_power`** -- and there
    # the name legitimately heads its own stat block, which is what
    # `etl/build._label_refs` resolves rather than a leak. Gating on
    # those would be a check that cannot pass, which this file's own
    # rules forbid as firmly as a check that cannot fail.
    #
    # Scoped instead to the population the fix guarantees:
    # `etl/build._feature_row` writes the `class_feature` prose branch,
    # and simulated over every such row it takes **33 to 0**. So this
    # asserts exactly what that pass promises and nothing it does not.
    #
    # The 401 are NOT dismissed, only unexamined -- recorded on `#1725`
    # as a separate measurement, because "legitimately a heading" is a
    # claim about 401 rows I have not read.
    db = game()
    bad: list[tuple[str, str]] = []
    read = 0
    for ref, spec in db.execute("SELECT ref, spec FROM class_feature"):
        mine = own.get(ref)
        if not mine or not spec:
            continue
        read += 1
        flat = _fold(spec).lower()
        if any(n in flat for n in mine):
            bad.append(("class_feature", ref))

    print(f"  {read} class_feature spec(s) read against their own name")
    for table, ref in bad:
        print(f"  {table}.{ref}: its spec prints its own printed name")
    if bad:
        print(f"\n{len(bad)} spec(s) name the row they are -- "
              "see `_feature_row` in etl/build.py")
        return 1
    print("no spec prints the name of the row it is")
    return 0


#: Columns that hold a word from a small fixed vocabulary -- "Attack",
#: "heavy blade", "standard" -- rather than prose. Checked separately
#: from `spec` because the test can be much stricter: prose has to argue
#: about whether a two-word phrase is a coincidence, and a column whose
#: whole value *is* a printed name has nothing to argue about.
VOCABULARY_COLUMNS = (
    ("power", "kind"),
    ("power", "usage"),
    ("power", "action"),
    ("item", "slot"),
    ("item", "category"),
    ("feat", "tier"),
    ("monster", "role"),
    ("monster", "origin"),
    # Armour's two mechanical words. The table has **no slug** for the reason
    # `racial_trait` has none -- all 408 rows are in `names.json`, so a slug
    # would hold a printed name on every one -- and these two columns are here
    # so that "a type is mechanics" is checked rather than asserted. #452.
    ("armour", "type"),
    ("armour", "base"),
    # **`weapon.slug` is deliberately absent, and `racial_trait` has no slug to
    # add.** The asymmetry is the point and is worth leaving written down. A
    # racial trait's label is an ordinary printed name, its slug held it on 147
    # of 151 rows, and adding the column here duly went red on 17 of them.
    # Nothing read the column, so it was dropped rather than exempted; see the
    # note on the table in `etl/build.py`. #433.
    #
    # **`weapon.slug` is exempt because it is *meant* to hold a printed name,
    # and this comment used to give the opposite reason.** It said a weapon's
    # name "is mechanics" and that "none has a `names.json` entry -- so that
    # column cannot hold a name by construction". Measured, #521: **64 of 117**
    # distinct weapon slugs are a printed name in `names.json`, 13 of them
    # resolving only to the weapon's own `w` ref. So the column holds names on
    # more than half its rows and the old reason was false on a one-command
    # claim.
    #
    # The exemption survives on the **real** reason, which
    # `chargen/__init__.py` has always stated and this file contradicted: the
    # `weapon` table "is where the printed name belongs" -- `chargen._table`
    # reads the slug *as* the name, which is why the constants there carry no
    # slug of their own. `data/game.db` is git-ignored, so a name there breaks
    # nothing; a name in tracked source would.
    #
    # So this is a **name column that is allowed to hold names**, not a
    # mechanical column that cannot. Reading it as the latter is what filed
    # #521. What it does *not* say is that the value is safe to render: that
    # is tier 1 and #467's question, which is deferred.
)


#: Values in those columns that match a printed name **and are not one**.
#: Each has been read: it is the fixed word the column is for, and some
#: unrelated row happens to be called the same thing.
REVIEWED = {
    ("power", "action", "move"),      # a monster ability is called Move
    ("power", "kind", "pact"),        # the warlock's, and a card of that name
    # Armour's two, found by adding the columns rather than by assuming the
    # claim. `chainmail` is the armour type word and also `a4`'s own printed
    # name -- the column holds the right word and the row is named after it.
    # `chain` is the printed restriction on an enchantment's `Armor:` line and
    # also what two unrelated monster abilities are called. #452.
    ("armour", "type", "chainmail"),
    ("armour", "base", "chain"),
}


#: Every `feat.category` that may appear in a tracked file, and why.
#:
#: **The allowed set is written down and the forbidden set is not**, which is
#: the whole design. A list of names-to-refuse would *be* the leak -- the same
#: reason `fixtures/localisation.json` holds digests rather than values -- so
#: this holds only the vocabulary, in plain text, and everything else the
#: column contains is treated as a name. A category the compendium adds
#: therefore defaults to **forbidden** and has to be argued onto this list,
#: which is the strict direction and the one `cards.KNOWN` gets right.
#:
#: Camille's ruling, 2026-10-16, on the three two-word descriptive labels that
#: prompted this: **mechanics.** The argument was consistency -- it would be
#: odd for a one-word label naming a rules category to be vocabulary and a
#: two-word one naming a category of the same kind not to be -- and the cost
#: of the other answer was real: those three are quoted in
#: `content/CLAUDE.md` and `docs/AUTHORING.md`, the two files that *teach* the
#: one-feat-per-category rule, which four of the first five migrated rows got
#: wrong. Scrubbing them would have made the instructions vaguer about exactly
#: the thing they exist to prevent.
#:
#: What is deliberately **not** here: every `<X> Bloodline`. Those resolve to
#: invented proper nouns and to race names, and a race's printed name in a
#: tracked file is already a leak -- `races/` holds `r33` and not the word.
#: One of them was sitting in `etl/feat.py`'s docstring until #622.
CATEGORY_VOCABULARY = {
    # Rules categories: a descriptive phrase naming a set of feats, where
    # the rule being named ("at most one of these per use of a power") is a
    # game system and not expression.
    "Arena Fighting": "a rules category; Camille, 2026-10-16",
    "Lesser Style": "a rules category; Camille, 2026-10-16",
    "Greater Style": "a rules category; Camille, 2026-10-16",
    "Lesser Pact": "a rules category, the same shape as the Style pair",
    "Greater Pact": "a rules category, the same shape as the Style pair",
    # One ordinary word, and this engine implements the mechanic under that
    # exact word -- so the word is its vocabulary, not a name it borrowed.
    "Augment": "the power-augmentation mechanic; `p…:augment1` markers",
    "Familiar": "`Companion.passive`, `c.familiar_mode`",
    "Rune": "the runepriest's rune state",
    "Divinity": "a divine class mechanic",
    "Domain": "a divine class mechanic",
    "Multiclass": "the multiclassing rule",
    # **`Multiclass <X>` is 43 cells in the column and the second word is
    # vocabulary in all of them** -- 25 are class words this tree writes
    # into `cls=` several hundred times, 6 are `Weapon.group` words, and
    # the rest are the rule's own qualifiers (`Daily`, `Encounter`,
    # `Utility`). So the cell is the multiclassing rule plus a word the
    # engine already speaks, not a title.
    #
    # Listed one at a time rather than by prefix, deliberately: a prefix
    # rule would waive the whole family sight unseen, and **two of the 43
    # are plausibly names** -- a deity and a creature kind rather than a
    # class or a weapon. Naming either here is the thing this pass
    # exists to catch, and the first draft of this very comment did it
    # and went red. (`CLAUDE.md`: *"prose explaining the names rule is
    # where I break it"*.) Three tracked files print the one entry
    # below and all three are about `f3645`.
    "Multiclass Barbarian": "the multiclassing rule plus a class word;"
                            " `cls=\"barbarian\"` is written several"
                            " hundred times in this tree",
    "Guild": "an ordinary word; no mechanism of its own here",
    "Tribal": "an ordinary word; no mechanism of its own here",
    "Elemental Companion": "descriptive: a companion with an element",
}


def feat_categories() -> int:
    """Does a tracked file print a feat category that is not vocabulary? #622.

    The bracket after a feat's printed name -- `feat.category` -- is a
    column the name walks never looked at. `--specs` reads `spec` and
    nothing else; `columns` tests whole-value equality against the name
    index, which a category is not; and the tree-wide walk waives a
    two-word label of ordinary words in running prose, correctly, which is
    #494's blind spot.

    So this asks the narrow question instead, the way `--cited` does:
    **every category the compendium prints, minus the hand-kept
    vocabulary, must appear in no tracked file.** No waiver is applied, and
    none is needed -- the set being searched for is already known to be
    names rather than mechanics, because that is what `CATEGORY_VOCABULARY`
    not listing them means.

    Found by reading `drivers.py` output and asking, not by running
    anything. 72 categories, 12 reached tracked files, and one was an
    invented proper noun in `etl/feat.py` -- which every previous run of
    `leaks.py` and `leaks.py --cited` had called clean.
    """
    db = game()
    try:
        every = {c for (c,) in db.execute(
            "SELECT DISTINCT category FROM feat WHERE category != ''")}
    except sqlite3.OperationalError:
        print("feat.category has not been built; skipped")
        return 0
    if not every:
        print("feat.category is empty; skipped")
        return 0

    # **Whole cells, not split on the comma, and that is measured rather
    # than lazy.** Exactly two cells carry a comma -- `f3389`'s and
    # `f2025`'s -- and splitting them looked obviously right and was wrong:
    #
    # * `f3389` is **one** category naming three classes, joined by commas
    #   and an "or". Split, its tail becomes two labels that were never
    #   categories, and one of them is a bare class word this tree uses in
    #   `cls=` several hundred times -- so the check went red on 21 files
    #   for nothing on its first run.
    # * `f2025` is genuinely two categories in one bracket.
    #
    # Not splitting loses no coverage, which is what makes it the right
    # call rather than a retreat: **both** of `f2025`'s halves appear as
    # standalone categories elsewhere in the column, so each is watched on
    # its own account. `f3389`'s tail words appear nowhere else, because
    # they were never labels. Verified with
    # `select category from feat where category like '%,%'`.
    labels = set(every)
    watch = sorted(labels - set(CATEGORY_VOCABULARY))
    stale = sorted(set(CATEGORY_VOCABULARY) - labels)

    found: list[tuple[str, int]] = []
    for path in tracked():
        if path.suffix not in TEXT_SUFFIXES or not path.exists():
            continue
        try:
            text = path.read_text(errors="ignore")
        except OSError:
            continue
        hits = sum(1 for label in watch if label in text)
        if hits:
            found.append((str(path), hits))

    for path, hits in found[:40]:
        one = hits == 1
        print(f"{path}: prints {hits} feat categor{'y' if one else 'ies'}"
              f" that {'is' if one else 'are'} not vocabulary")
    if found:
        print()
        print(f"{len(found)} tracked file(s) print a feat category"
              f" that `CATEGORY_VOCABULARY` does not allow.")
        print("Either it is a name -- refer to the category by a feat ref "
              "instead -- or it is a mechanic and belongs on that list "
              "with a reason beside it.")
        return 1
    # The same discipline `SPEC_KNOWN` gets: an entry whose value has left
    # the column is dead weight and says so, rather than sitting there
    # looking like a considered allowance.
    if stale:
        print("CATEGORY_VOCABULARY entries no longer in feat.category "
              "-- delete them:")
        for label in stale:
            print(f"  {label}: {CATEGORY_VOCABULARY[label]}")
        return 1
    print(f"no tracked file prints a feat category outside the "
          f"{len(CATEGORY_VOCABULARY)} allowed, of {len(labels)} printed")
    return 0


def columns(index: dict[str, list[str]]) -> int:
    """The other place a printed name can sit: a column, not a document.

    `power.kind` is copied verbatim from the compendium and for thirteen
    racial rows it held the **race's printed name** where every other
    one held "Racial". `--specs` never saw it, because it reads `spec`
    and nothing else, so the tracker was green the whole time.

    The test is exact and whole-value: the column's entire contents are
    a name in `names.json`. That still coincides sometimes -- an action
    really is called "move" and a monster ability is called Move, a
    warlock power's kind really is "pact" -- because a one-word printed
    name and a one-word vocabulary word are the same string.

    So the coincidences are listed rather than inferred. `REVIEWED` is
    hand-kept, which the stale lists in `lint.py` are a standing
    argument against -- but it fails the opposite way round. A list of
    things to *ignore* goes wrong by staying quiet; this one goes wrong
    by reporting a value nobody has looked at yet, which is the report
    we want. It only grows when the compendium puts a new word in one
    of these columns.
    """
    db = game()
    found: list[tuple[str, str, str, list[str]]] = []
    for table, column in VOCABULARY_COLUMNS:
        try:
            rows = db.execute(
                f"SELECT DISTINCT {column} FROM {table} WHERE {column} != ''"
            ).fetchall()
        except sqlite3.OperationalError:
            continue  # The column has been renamed or has not been built.
        for (value,) in rows:
            word = (value or "").strip().lower()
            if (table, column, word) in REVIEWED:
                continue
            refs = index.get(word)
            if refs:
                found.append((table, column, word, refs))

    for table, column, _value, refs in found[:40]:
        print(f"{table}.{column}: a value is the printed name of {', '.join(refs[:3])}")
    if found:
        print(f"\n{len(found)} column values are printed names.")
        print("A column is as readable as a spec. Map it to a ref or to "
              "the fixed word the column is supposed to hold.")
        return 1
    print("no printed names in any vocabulary column")
    return 0


def history() -> int:
    """The third walk: commit messages, and issue text with `--issues`.

    **The root `CLAUDE.md` names six places a printed name must not go** -- a
    comment, a docstring, a variable, a **commit message**, an **issue**, a
    column -- and said "`scripts/leaks.py` checks both halves" while checking
    four. Nothing read a message and nothing read an issue. Measured when this
    was filed, by the same `_hits` + `_identifies` pair the file walk uses:

        commit messages                665     names found    22
        issues (title, body, comments) 447     names found    45

    So the issue half is the larger one, and it is the only one of the six
    where a find has a **remedy**: a commit message is append-only, an issue
    is editable. (GitHub keeps edit history, so a scrub is a correction and
    not an erasure.)

    ## Why a historical find is information rather than a failure

    `#438` imported 90 printed build-option names into `names.json`, and
    commit messages written weeks earlier **became** findings the moment the
    index grew. A tracked file can be reworded -- that commit reworded 13
    comments -- and a message that is already pushed cannot. So this exits
    non-zero only on `--issues`, where something can be done, and reports the
    commit half as a count.

    **The gate that matters is pre-commit**, which is the one moment a message
    is editable, and that is what `--staged` is for.

    ## What this walk does not catch, stated because it bit twice today

    `identifies` waives a multi-word phrase unless it has three or more
    non-stopwords or one word that is not a dictionary word. So
    `<ordinary word> of <ordinary word>` is waived by design -- its own
    docstring says *"a genuine two-word name made of two ordinary words is now
    missed. That is the trade, and the ETL scrubber is the other line of
    defence."*

    **For a message or an issue there is no other line of defence.** Four
    printed item names of that exact shape passed this gate in a draft today
    and were caught only because somebody remembered reading them out of
    `localisation()` ten minutes earlier. This walk would have passed them
    too. It is a floor, not a ceiling. #447.
    """
    names = localisation()
    if not names:
        print("localization/names.json is missing.", file=sys.stderr)
        return NOTHING_IN_SCOPE
    index, _printed = _index(names)
    rules = vocabulary()

    def scan(text: str) -> list[tuple[str, str]]:
        out: list[tuple[str, str]] = []
        for line in text.splitlines():
            for name, refs in _hits(line, index):
                if _identifies(name, refs, rules, line):
                    out.append((name, refs[0]))
        return out

    staged = "--staged" in sys.argv
    if staged:
        # **The message being written, and a `commit-msg` hook has to say
        # where it is.** This read `.git/COMMIT_EDITMSG` unconditionally,
        # which is the wrong file for the one job it exists to do: git
        # writes the message under composition to a temp path and hands it
        # to the hook as `$1`, and `COMMIT_EDITMSG` still holds the
        # *previous* commit's message until the commit completes. So a hook
        # wired as documented would have checked the last message on every
        # commit -- passing the new one and failing on text nobody could
        # still edit. #1035.
        #
        # The no-argument form keeps reading `COMMIT_EDITMSG`, because that
        # is what a human running this by hand after writing a message
        # means, and it is how this was used before there was a hook.
        where = [a for a in sys.argv[1:]
                 if not a.startswith("--") and a != "--staged"]
        # Every file given is read. It used to read the first and say nothing
        # about the rest, and two names reached an issue that way.
        paths = [pathlib.Path(w) for w in where] or [
            ROOT / ".git" / "COMMIT_EDITMSG"]
        total = 0
        for path in paths:
            if not path.exists():
                print(f"{path}: no such message file", file=sys.stderr)
                return 1
            text = path.read_text()
            # Git strips its own instructions before the commit lands, so a
            # name inside one is not published. Only where git wrote them: in
            # an issue, or a message given with `-F`, a `#` line is published.
            if "# Please enter the commit message" in text:
                text = "\n".join(line for line in text.splitlines()
                                 if not line.startswith("#"))
            found = scan(text)
            for _name, ref in found:
                print(f"  the message names {ref}")
            print(f"\n{len(found)} name(s) in {path.name}")
            total += len(found)
        return 1 if total else 0

    log = subprocess.run(
        ["git", "log", "--format=%H%x00%B%x01"], cwd=ROOT,
        capture_output=True, text=True, check=False,
    ).stdout
    messages = [m for m in log.split("\x01") if m.strip()]
    hits: dict[str, list[tuple[str, str]]] = {}
    for entry in messages:
        sha, _, body = entry.partition("\x00")
        found = scan(body)
        if found:
            hits[sha.strip()[:9]] = found
    print(f"  {len(messages)} commit message(s) read")
    for sha, found in list(hits.items())[:10]:
        refs = ", ".join(sorted({r for _n, r in found}))
        print(f"  {sha} names {refs}")
    print(
        f"\n{len(hits)} commit message(s) name something in the index"
        + ("  -- append-only, so this is a count rather than a gate"
           if hits else "")
    )

    if "--issues" not in sys.argv:
        print("  (pass --issues to read the tracker too; it needs the network)")
        return 0

    raw = subprocess.run(
        ["gh", "issue", "list", "--state", "all", "--limit", "600",
         "--json", "number,title,body,comments"],
        cwd=ROOT, capture_output=True, text=True, check=False,
    )
    if raw.returncode:
        print("  gh could not read the tracker; skipped", file=sys.stderr)
        return 0
    issues = json.loads(raw.stdout or "[]")
    bad: dict[int, set[str]] = {}
    units = 0
    for issue in issues:
        spots = [issue.get("title") or "", issue.get("body") or ""]
        spots += [c.get("body") or "" for c in issue.get("comments") or []]
        for text in spots:
            units += 1
            for _name, ref in scan(text):
                bad.setdefault(issue["number"], set()).add(ref)
    print(f"\n  {len(issues)} issue(s), {units} text unit(s) read")
    for number, refs in sorted(bad.items()):
        print(f"  #{number} names {', '.join(sorted(refs))}")
    print(f"\n{len(bad)} issue(s) name something in the index")
    print("  an issue is editable, which is why this one exits non-zero")
    return 1 if bad else 0


#: Where the residue of the inverted check is baselined, as **digests**.
#:
#: Digests and never the phrases, for the reason `fixtures/localisation.json`
#: holds them: some unknown fraction of this residue is real printed names,
#: which is precisely why it is interesting -- so a committed file listing
#: them in plain text would *be* the leak this gate exists to catch. The
#: phrase behind a digest is recoverable only by re-running against a
#: database the reader already has, which is the same bargain the
#: localisation freeze makes. #493.
INGEST = Path(__file__).resolve().parent / "fixtures" / "ingest.json"

#: The narrow matcher's hits that are allowed to stand, each with the reason
#: and the fix. `#1738`.
#:
#: **Named here rather than waived in `ingest.json`**, which is the whole
#: point of `#1738`: the recorder refuses to put a name-index hit in that
#: file, so an exception has to be stated in source where somebody reads it.
#: Same shape and the same argument as `UNSWAPPED_BASELINE` above --
#: tightened when it improves, red when it regresses, never a bare
#: allowance.
#:
#: This exists because the alternative is a gate that cannot pass, which
#: `scripts/CLAUDE.md` forbids outright. One entry, and it has a known
#: cause and a known one-line fix waiting on the next rebuild.
INGEST_NAMED_KNOWN: dict[str, str] = {
    # `monster.immune` on 6 rows. The phrase resolves to exactly two refs
    # and `build._immune_names` declines a tie on purpose:
    #
    #     x5_18    a `disease` row          <- the right answer
    #     x10_81   an `associate` row       <- a stat block
    #
    # So it is not really ambiguous: an `associate` row is a creature's own
    # stat block, which is the side `_STAT_BLOCK_SPECS` already excludes as
    # a *table* and `_immune_names` already excludes `comp:` refs from as a
    # *target*. Adding the `x10_` associate namespace to that same
    # exclusion resolves this to the disease and closes the last name in
    # the column.
    #
    # ETL, so it costs a rebuild and goes in the next ETL batch. Delete
    # this entry then; the gate will say so by reporting the digest gone.
    "85c1766f767d": "monster.immune -- x5_18 vs an x10_ associate; "
                    "#1736's declined tie, fixable by excluding the "
                    "associate namespace as a target on the next rebuild",
}

#: A printed name's shape, without needing to know any name: two or more
#: adjacent capitalised words.
#:
#: **This is the inverted question** -- `leaks.py`'s main walk searches for
#: the 22,343 names it has a copy of, and by construction can never report
#: one it has no copy of. #493 measured that blind spot and controlled it: of
#: the distinct phrases this finds, **0 are a known printed name and 0
#: contain one as a sub-phrase**, with a positive control proving the lookup
#: that produced those zeros works (4 of 5 real names resolve through the
#: same path). So this residue is not "names the matcher is too weak to
#: see". It is names the matcher has no copy of, and no amount of matcher
#: work reaches it.
_PHRASE = re.compile(r"\b[A-Z][a-z]+(?:\s+[A-Z][a-z]+)+\b")

#: A brief's structural heading, which must be cut **before** phrases are
#: extracted or the walk runs straight across the boundary and reports
#: `<Heading> <whatever follows>` as one phrase.
#:
#: Matched as a shape rather than listed, so a heading the extractor starts
#: printing tomorrow is handled without editing this.
#:
#: Measured, because #493's comment implies a bigger effect than this has:
#: 43% of occurrences *begin with* a heading, but cutting them drops only
#: **19%** -- 2,444 occurrences to 1,986, 506 distinct phrases to 416.
#: The gap is tails that are still a capitalised phrase once the heading is
#: gone, so they are findings in their own right rather than artifacts.
_HEADING = re.compile(r"\b[A-Z][a-z]+s?\s*:")


def _spec_phrases(spec: str, trusted: frozenset[str]) -> set[str]:
    """Capitalised multi-word phrases in one spec, refs and headings removed.

    A phrase every word of which is trusted vocabulary is waived -- the same
    judgement `--cited` makes, and for the same reason: "makes a double
    attack" is three capitalised words in a heading-adjacent position and
    leaks nothing.
    """
    text = _HEADING.sub(" | ", CITED_REF.sub(" ", spec))
    return {
        found.group() for found in _PHRASE.finditer(text)
        if not all(word.lower() in trusted for word in found.group().split())
    }


#: **Every printed name of two or more words, lowercased.** Built for the
#: one question `_spec_phrases` cannot ask: it recognises a name by its
#: **capitalisation**, so a column stored in lower case is scanned and
#: nothing can ever be found in it.
#:
#: `monster.immune` is that column and `#1228` put it in this pass's read
#: list deliberately. Measured on 2026-12-02:
#:
#:     monster.immune    3142 values, 0 with an uppercase letter
#:     every spec column               95-100% with one
#:
#: Proof it was silent rather than clean: `_spec_phrases(value)` returns 0
#: phrases and `_spec_phrases(value.title())` returns 3, same text and
#: same vocabulary. It hid **12 printed names over 26 rows** -- ten
#: printed disease names, plus a creature naming itself (`m1497`) and one
#: naming another creature (`m4323` printing `m4322`'s name). `#1712`.
#:
#: **Two or more words**, matching `_PHRASE`'s own scope, because a
#: one-word name is very often an ordinary mechanical word and this pass
#: has never claimed those -- that is the tree-wide walk's job and the
#: `#494` blind spot it carries.
def _lowercase_names() -> dict[str, str]:
    """`{the lowercased name: its ref}` for every multi-word printed name."""
    out: dict[str, str] = {}
    for ref, fields in localisation().items():
        name = (fields.get("name") or "").strip()
        if name and len(name.split()) > 1:
            out.setdefault(name.lower(), ref)
    return out


#: A name has to sit on word boundaries, so `fire` inside `firebrand` is
#: not a hit. Built per name rather than as one alternation because the
#: longest match must win -- see the tree's own note that longest-first is
#: not enough when the separator is a word boundary.
def _names_in(text: str, names: dict[str, str]) -> set[str]:
    """Which multi-word printed names appear in this lowercased text."""
    low = text.lower()
    hit = set()
    for name in names:
        at = low.find(name)
        while at != -1:
            before = low[at - 1] if at else " "
            after = low[at + len(name)] if at + len(name) < len(low) else " "
            if not before.isalnum() and not after.isalnum():
                hit.add(name)
                break
            at = low.find(name, at + 1)
    return hit


def ingest() -> int:
    """Ask whether a spec is reference-complete, instead of searching it.

    Camille, 2026-10-10: *"I don't understand why we aren't just, when
    ingesting a new row, checking to make sure that the code used
    localization."*

    Every hole `leaks.py`'s blocklist search has ever had -- a hyphen, a
    non-ASCII letter, a comma, a whole table missing from the walks list --
    was a consequence of its shape rather than a bug in its matcher. This is
    the other shape: find anything in a spec that **looks like** a name and
    is not vocabulary, and require it to have been seen before.

    Red on a phrase whose digest is not in the baseline. The baseline may
    shrink and never grow, which is the discipline `keywords.py` and
    `targets.py` already use -- so curating the residue down is recorded and
    a new one is a failure.
    """
    import hashlib

    db = game()
    trusted = _trusted_vocabulary()
    found: dict[str, list[str]] = {}
    shown: dict[str, str] = {}
    specs = 0
    reads: list[tuple[str, str]] = [
        (table, "spec") for table in sorted(_spec_columns())
    ]
    # **And every other column an author is shown**, which is `#1228`:
    # reading only columns called `spec` answers a narrower question than
    # the one this pass is for.
    reads += [pair for pair in _SHOWN_NOT_SPEC
              if any(col[1] == pair[1]
                     for col in db.execute(f"PRAGMA table_info({pair[0]})"))]
    # **A lowercase-only column is routed to a different matcher**, and the
    # routing is computed rather than listed. `_spec_phrases` keys on
    # capitalisation, so a column with no uppercase letter anywhere is
    # scanned and cannot yield anything -- which is what `monster.immune`
    # did from the day `#1228` added it. Deciding this per column at
    # runtime means the next column added to `reads` cannot inherit the
    # silence by nobody remembering to list it. `#1712`.
    by_name = _lowercase_names()
    routed: list[str] = []
    #: Digests the NARROW matcher produced, which are names by construction
    #: and may not be waived. See the note at the `named.add` below. `#1738`.
    named: set[str] = set()
    for table, column in reads:
        values = [v for (v,) in db.execute(
            f"SELECT {column} FROM {table} WHERE {column} IS NOT NULL")]
        where = table if column == "spec" else f"{table}.{column}"
        cased = any(any(c.isupper() for c in str(v)) for v in values)
        if values and not cased:
            routed.append(f"{where} ({len(values)})")
        for spec in values:
            specs += 1
            if values and not cased:
                # The narrow question, which needs no name-shape heuristic
                # and so no waiver: is a known printed name *in* this text.
                phrases = _names_in(str(spec), by_name)
            else:
                phrases = _spec_phrases(spec, trusted)
            for phrase in phrases:
                digest = hashlib.sha256(
                    phrase.lower().encode("utf-8")).hexdigest()[:12]
                found.setdefault(digest, []).append(where)
                shown[digest] = phrase
                # **A hit from the NARROW matcher is a name by
                # construction**, so it may never be waived. `#1738`.
                #
                # `_names_in` is an index lookup against
                # `_lowercase_names()` -- the phrase is in the result
                # *because* it is the printed name of a ref -- where
                # `_spec_phrases` is a capitalisation heuristic whose hits
                # are mostly real coincidences. Those two cannot share a
                # waiver list and did.
                #
                # Measured when this was written: `ingest.json` held 376
                # waived phrases, **16 of them a printed name**, 14 in
                # `monster.immune` alone and one of those a published
                # adventure's character. The gate had found every one and
                # the baseline absorbed them, so the run reported *"no
                # spec holds a name-shaped phrase the baseline does not
                # know"* and exited 0.
                #
                # Scoped to the narrow matcher and deliberately not to the
                # capitalisation one: the latter contributes the bulk of
                # the 376 and `trap` alone accounts for 710 occurrences of
                # them. Banning those would throw away a working gate.
                if values and not cased:
                    named.add(digest)
    if routed:
        print(f"  {len(routed)} column(s) hold no uppercase letter at all, so"
              f" the capitalisation matcher cannot see into them and they were"
              f" asked the narrow question instead: {', '.join(routed)}")

    print(f"  {specs} spec(s) scanned, {len(found)} distinct phrase(s) that"
          f" look like a name and are not vocabulary")
    by_table: dict[str, int] = {}
    for tables in found.values():
        for table in tables:
            by_table[table] = by_table.get(table, 0) + 1
    for table, n in sorted(by_table.items(), key=lambda kv: -kv[1])[:6]:
        print(f"      {table:16} {n}")

    # `--show` prints the phrases to this terminal and writes none of them,
    # which is the one place a reader may see the residue. The main session
    # reading a name and telling Camille is explicitly allowed; a tracked
    # file holding it is not.
    if "--show" in sys.argv:
        print("\n  the residue, printed here and written nowhere:")
        for digest, phrase in sorted(shown.items(), key=lambda kv: kv[1]):
            print(f"      {digest}  {phrase!r}"
                  f"  [{', '.join(sorted(set(found[digest])))}]")

    if "--record" in sys.argv or not INGEST.exists():
        first = not INGEST.exists()
        # **The recorder refuses the narrow matcher's hits rather than
        # waiving them**, and it refuses *loudly* rather than dropping
        # them silently -- a baseline that quietly omits a finding is the
        # same fault one layer along. `#1738`.
        #
        # They are excluded from the file, so the next ordinary run reports
        # each as a NEW finding and names its column. That is the state
        # this gate should have been in all along: a name in a vocabulary
        # column is red until the ETL stops putting it there.
        refused = (named & set(found)) - set(INGEST_NAMED_KNOWN)
        keep = {d: w for d, w in found.items()
                if d not in named or d in INGEST_NAMED_KNOWN}
        INGEST.write_text(json.dumps(
            {"note": "digests only, never the phrases -- see leaks.INGEST",
             "specs": specs,
             "phrases": sorted(keep)}, indent=2) + "\n")
        print(f"  {'wrote a first' if first else 're-recorded the'} baseline"
              f" in {INGEST.name}: {len(keep)} digest(s)")
        if refused:
            print(f"  REFUSED to waive {len(refused)} digest(s) the name"
                  f" index itself produced -- a phrase found by looking it"
                  f" up in `_lowercase_names()` is the printed name of a"
                  f" ref, so it cannot be a coincidence. #1738")
            for digest in sorted(refused):
                print(f"      {digest}  in"
                      f" {', '.join(sorted(set(found[digest])))}")
            print("  Fix the extraction so the column stops holding it, or"
                  " name it in `leaks.INGEST_NAMED_KNOWN` with the reason"
                  " and the fix. `--ingest --show` prints the phrases to"
                  " this terminal and writes none of them.")
        kept_named = sorted(set(INGEST_NAMED_KNOWN) & named & set(found))
        if kept_named:
            print(f"  {len(kept_named)} name-index hit(s) allowed to stand,"
                  f" each with a reason in `INGEST_NAMED_KNOWN`:")
            for digest in kept_named:
                print(f"      {digest}  {INGEST_NAMED_KNOWN[digest]}")
        # **An entry that no longer fires is red, not tidy.** The whole
        # point of naming these in source is that somebody reads them, and
        # a stale one says a leak is known when it is gone -- the shape
        # `scripts/CLAUDE.md` calls a waiver going blind.
        stale = sorted(set(INGEST_NAMED_KNOWN) - (named & set(found)))
        if stale:
            print(f"  {len(stale)} entr(ies) in `INGEST_NAMED_KNOWN` no"
                  f" longer fire -- delete them: {stale}")
            return 1
        return 0

    known = set(json.loads(INGEST.read_text()).get("phrases", []))
    fresh = sorted(set(found) - known)
    gone = sorted(known - set(found))
    if gone:
        print(f"  {len(gone)} digest(s) no longer present -- the residue"
              f" shrank, which is the good direction. Re-record with"
              f" `--ingest --record`.")
    if fresh:
        print(f"\n  {len(fresh)} phrase(s) in a spec that the baseline does"
              f" not hold. A spec gained something shaped like a printed"
              f" name:")
        for digest in fresh[:12]:
            print(f"      {digest}  in {', '.join(sorted(set(found[digest])))}")
        print("  The phrase itself is deliberately not printed -- see"
              " `leaks.INGEST`. Re-run with `--ingest --show` to see it"
              " locally, which never writes it anywhere.")
        return 1
    print("  no spec holds a name-shaped phrase the baseline does not know")
    return 0


#: **Every flag this file answers to**, because an unrecognised one used to
#: be indistinguishable from a clean run.
#:
#: Each flag is tested by membership in `sys.argv` rather than parsed, which
#: is fine until a spelling is wrong: `main` then falls through to the
#: tree-wide walk, prints `no printed names in tracked files` and exits 0.
#: That is the most reassuring output this file has, produced for a question
#: nobody asked. `#1035` fixed exactly this shape for a bare `--staged` and
#: left the parsing alone, so the hole stayed reachable by any misspelling —
#: and `--stagd <file>` passed a planted name. `#1050`.
#:
#: Not included, deliberately: `--cached`, `--exclude-standard`, `--json`,
#: `--limit`, `--others`, `--state`. Those are arguments this file hands to
#: `git` and `gh` subprocesses, not flags it answers to itself.
KNOWN_FLAGS = frozenset({
    "--categories", "--cited", "--everything", "--history", "--ingest",
    "--issues", "--modules", "--record", "--show", "--specs", "--staged",
})


def _refuse_unknown_flags() -> str:
    """The unrecognised flag, or `""`. A gate that cannot say "I did not
    run" is worse than one that goes red -- so this names the argument
    rather than guessing what was meant by it."""
    for arg in sys.argv[1:]:
        if arg.startswith("--") and arg not in KNOWN_FLAGS:
            return arg
    return ""


def main() -> int:
    unknown = _refuse_unknown_flags()
    if unknown:
        print(f"{unknown}: not a flag this instrument answers to.",
              file=sys.stderr)
        print(f"  known: {' '.join(sorted(KNOWN_FLAGS))}", file=sys.stderr)
        print("  Refusing rather than running the tree-wide walk, which"
              " would print a verdict about something you did not ask"
              " about. #1050.", file=sys.stderr)
        return 2
    if "--ingest" in sys.argv:
        return ingest()
    if "--categories" in sys.argv:
        return feat_categories()
    if "--cited" in sys.argv:
        return cited()
    if "--modules" in sys.argv:
        return modules()
    if "--specs" in sys.argv:
        return specs()
    # **`--staged` implies `--history`, because otherwise it silently does
    # something else.** `--staged` lives inside `history()`, and the
    # documented invocation is `--history --staged` -- so a bare
    # `leaks.py --staged` fell through to the tree-wide walk and reported
    # "no printed names in tracked files", which looks exactly like a
    # message passing the gate. Five commit messages were "checked" that
    # way in one session; none of them was read. #1035.
    if "--history" in sys.argv or "--staged" in sys.argv:
        return history()
    names = localisation()
    if not names:
        print(
            "localization/names.json is missing, so there is nothing to check "
            "against. Run: uv run scripts/build.py",
            file=sys.stderr,
        )
        return NOTHING_IN_SCOPE

    index, printed = _index(names)

    rules = vocabulary()
    parts = _components(names, rules)
    inside = re.compile(r"\b(" + "|".join(
        sorted((re.escape(w) for w in parts), key=len, reverse=True)
    ) + r")\b") if parts else None
    findings: list[tuple[Path, int, str, list[str]]] = []
    quiet: list[tuple[Path, int, str, list[str]]] = []
    #: The quoted-position pass. Kept apart from `findings` so the two report
    #: separately: a name in running prose and a name in a quoted label are
    #: found by different tests and fixed by different edits.
    quoted_names: list[tuple[Path, int, str, list[str]]] = []
    #: (file, word) -> the first line it was seen on.
    components: dict[tuple[Path, str], int] = {}
    deferred_seen: set[str] = set()

    for path in tracked():
        if path.suffix not in TEXT_SUFFIXES or not path.exists():
            continue
        if any(part in SKIP_DIRS for part in path.relative_to(ROOT).parts):
            continue
        try:
            text = path.read_text(errors="ignore")
        except OSError:
            continue
        lines = text.splitlines()
        prose = _prose_lines(path, text)
        for n, line in enumerate(lines, 1):
            for name, refs in _hits(line, index):
                where = findings if _identifies(name, refs, rules, line) else quiet
                where.append((path.relative_to(ROOT), n, name, refs))
            if n in prose:
                for name, refs in _quoted(line, index, rules):
                    quoted_names.append((path.relative_to(ROOT), n, name, refs))
            # The component pass. One alternation over every candidate rather
            # than a pass per word: there are a few thousand and 2,800 files.
            # **Recorded per word and file, not per line** -- one fixture
            # mentions a build name on sixty lines and that is one thing to fix,
            # the same reason `specs` reports per row.
            if inside is not None:
                for found in set(inside.findall(line.lower())):
                    if found in DEFERRED:
                        deferred_seen.add(found)
                        continue
                    components.setdefault((path.relative_to(ROOT), found), n)

    for path, n, name, refs in findings:
        # The printed spelling, not the normalised key -- a reader told the name
        # has a space where the compendium prints a hyphen goes looking for the
        # wrong string.
        shown = printed.get(name, name)
        print(f"{path}:{n}: {shown!r} is the printed name of {', '.join(refs[:3])}")

    for (path, word), n in sorted(components.items()):
        # **"part of", not "is"** -- it is not a whole printed name, and a reader
        # sent looking for a row called that would not find one.
        print(f"{path}:{n}: {word!r} names part of {', '.join(parts[word][:3])}")

    for path, n, name, refs in quoted_names:
        shown = printed.get(name, name)
        print(f"{path}:{n}: quotes {shown!r}, the printed name of "
              f"{', '.join(refs[:3])}")

    if quiet:
        words = sorted({name for _, _, name, _ in quiet})
        print(
            f"\n{len(quiet)} matches on {len(words)} common words, not reported: "
            + ", ".join(words[:12])
            + (" ..." if len(words) > 12 else "")
        )

    if DEFERRED:
        print(f"\n{len(deferred_seen)} of {len(DEFERRED)} deferred slugs still present:")
        for word in sorted(deferred_seen):
            print(f"  {word}: {DEFERRED[word]}")

    stale = sorted(set(DEFERRED) - deferred_seen)
    if stale:
        print(
            f"\n{len(stale)} deferred slug(s) no longer appear, so the work landed "
            "and the entry should go: " + ", ".join(stale)
        )

    if findings or components or quoted_names:
        whole = f"{len(findings)} whole" if findings else ""
        part = f"{len(components)} partial" if components else ""
        said = f"{len(quoted_names)} quoted" if quoted_names else ""
        print(f"\n{', '.join(x for x in (whole, part, said) if x)} leaks. "
              "Names belong in localization/, not in the tree.")
        if quoted_names:
            print("  A quoted run is a position: `sanitise.cited`, not "
                  "`identifies`. Rewrite the sentence -- most of these are "
                  "comments *about* a name, where a ref says nothing. #461.")
        return 1
    if stale:
        return 1
    # **Say whether the guarded list was in play.** Without this the walk
    # prints the same clean line whether twelve Product Identity phrases are
    # being un-waived or the file is missing entirely -- and a missing
    # `localization/` is reachable without any deliberate act (#1207). A
    # sub-check that quietly does nothing is what `NOTHING_IN_SCOPE` exists
    # to refuse.
    # **On the verdict line, not above it.** `check.py` surfaces only each
    # instrument's LAST line, so a status printed just above it is invisible
    # in the gate that matters -- the same shape as reading a `grep` of a
    # gate instead of its verdict. An absent guarded list has to be legible
    # from the summary or it is not reported at all.
    print(f"no printed names in tracked files ({_guarded_status()})")
    return 0


#: A quoted or backticked run, which is a **position** rather than prose.
#:
#: **Single quotes are in, and they earned it.** The first version took only
#: backticks and double quotes, which is what this codebase writes -- and the
#: plant test exposed the gap, because `repr()` produces single quotes and the
#: planted name went straight through. Adding the alternation found exactly
#: **one** more real name, in a comment quoting a function call, and no false
#: positives: a stray apostrophe pair captures a phrase like `t matter. The
#: elf` and that is simply not an index key.
_QUOTED = re.compile(r"`([^`\n]{3,80})`|\"([^\"\n]{3,80})\"|'([^'\n]{3,80})'")

#: A backticked Python identifier is not a quoted name, and it was the largest
#: false-positive class -- 15 of the first 74 findings. `_fold` drops `_` and
#: `.`, which is right for prose and wrong for code: `_mobile_attack` folds to
#: a two-word phrase that really is a printed name, and so do `prime_shot` and
#: `Weapon.proficiency`.
_CODEY = re.compile(r"[_.(){}\[\]=<>]|::")

#: **The whole quoted run only, and the trade is stated because it is real.**
#:
#: A run *containing* a name is missed: `etl/feat.py` quotes a four-word phrase
#: whose first two words are a class feature, and no whole-run lookup resolves
#: that. Sub-spans were tried and measured:
#:
#:     whole run only   52 findings
#:     max 3 words      46      max 6 words   86
#:     max 4 words      53      max 8 words  105
#:
#: No knee in the curve, and reading the extra findings says why: **this
#: codebase quotes the card's printed rules text in docstrings constantly**,
#: and rules text contains mechanic phrases that collide with printed names.
#: Three of the four extra findings at a four-word cap were quoted *rules
#: text* -- a resistance line, a terrain line, a vulnerability line -- where
#: the colliding phrase is a mechanic and the quote is correct. So sub-spans
#: bought one real miss and three false accusations, and a word cap does not
#: separate a label from a sentence.
#:
#: The other fix tried and refused: waive a phrase whose every word is a rules
#: term rather than a dictionary word. It waives the resistance line correctly
#: and also waives two **confirmed** printed names, which is loosening an
#: instrument to make a number look better.
_WHOLE_RUN_ONLY = True


def _prose_lines(path: Path, text: str) -> set[int]:
    """Line numbers a human wrote *about* the code, rather than code.

    **Not every quoted run in a `.py` file**, and that restriction is measured:
    about seven of the findings were rules vocabulary used as a code literal --
    a zone's `difficult=` label, a `c.may()` prompt, an `OATH` constant -- and
    those are mechanics that must stay waived. A string literal is the engine
    saying a thing; a comment or a docstring is somebody explaining it, and
    only the second is a position that names a row.

    Markdown is prose throughout. Python is `tokenize` for comments plus `ast`
    for docstrings, because those are the two a human writes in and neither can
    be told from a literal by a regex that does not know about string nesting.
    """
    if path.suffix.lower() in {".md", ".txt"}:
        return set(range(1, text.count("\n") + 2))
    if path.suffix.lower() != ".py":
        return set()

    import ast
    import io
    import tokenize

    out: set[int] = set()
    try:
        for token in tokenize.generate_tokens(io.StringIO(text).readline):
            if token.type == tokenize.COMMENT:
                out.add(token.start[0])
    except (tokenize.TokenError, IndentationError, SyntaxError):
        pass
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return out
    for node in ast.walk(tree):
        if not isinstance(
            node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
        ) or not node.body:
            continue
        first = node.body[0]
        if (
            isinstance(first, ast.Expr)
            and isinstance(first.value, ast.Constant)
            and isinstance(first.value.value, str)
        ):
            out.update(range(first.lineno, (first.end_lineno or first.lineno) + 1))
    return out


def _quoted(
    line: str, index: dict[str, list[str]], rules: set[str]
) -> list[tuple[str, list[str]]]:
    """Printed names sitting in a quoted run, which `_identifies` waives.

    **The fourth walk, and it exists because `leaks.py` was green over about
    forty-five of them.** `identifies` waives a two-word name made of two
    ordinary words and says why -- *"two ordinary words in a row is chance
    [...] reporting them taught the reader to skim"* -- which is right for
    running prose. Inside quotes it is not chance: somebody is naming a thing.

    That is the distinction `sanitise.cited` is written from, and every caller
    of it was in the ETL reading compendium HTML. This is the first one pointed
    at our own text.

    `cited` omits the waivers `identifies` applies *first* -- a class's name, a
    base weapon's, a race's on a line that says it is one -- so they are
    applied here. Without them a base weapon came back as a finding by
    construction.
    """
    from combat_engine.etl.sanitise import (
        cited,
        class_names,
        names_a_race,
        weapon_names,
    )

    classes, weapons = class_names(), weapon_names()
    found: list[tuple[str, list[str]]] = []
    for match in _QUOTED.finditer(line):
        inner = next(g for g in match.groups() if g is not None)
        if _CODEY.search(inner):
            continue
        words = re.findall(r"[a-z']+", _fold(inner.lower()))
        if not words:
            continue
        # The whole run, never a span inside it -- see `_WHOLE_RUN_ONLY`. A
        # quoted sentence simply is not an index key, so no length cap is
        # needed to exclude one.
        phrase = " ".join(words)
        refs = index.get(phrase)
        if not refs or _identifies(phrase, refs, rules, line):
            continue
        if phrase in classes or phrase in weapons or phrase in ALLOWED:
            continue
        if names_a_race(phrase, line) or not cited(phrase, rules):
            continue
        found.append((phrase, refs))
    return found


def _hits(line: str, index: dict[str, list[str]]) -> list[tuple[str, list[str]]]:
    """Every name appearing in this line, as a whole word sequence.

    Built from the line's own word n-grams rather than by trying 17,000
    regexes -- one pass over the line instead of one pass per name.

    The window is `_NGRAM_CAP`, which `_index` derives from the longest
    printed name. It was the literal `6` and 18 seven-word names were
    unreachable because of it -- the same by-construction hole the hyphen and
    the accent each cut, counted a third time. **Anything comparing a key
    against a phrase built here has to be built by the same rules**, which is
    the invariant `_index` now holds.
    """
    out: list[tuple[str, list[str]]] = []
    seen: set[str] = set()
    # Within runs of prose only. Punctuation is a boundary -- a method
    # signature is not a sentence, and reading across the opening bracket
    # made every `def <verb>(self` pair look like a two-word name.
    # Folded the same way the index is, so an accented or curly-apostrophe
    # name is reachable at all. See `_fold`.
    for run in re.findall(r"[a-z'](?:[a-z' -]*[a-z'])?", _fold(line.lower())):
        words = re.findall(r"[a-z']+", run)
        for size in range(min(_NGRAM_CAP, len(words)), 0, -1):
            for i in range(len(words) - size + 1):
                phrase = " ".join(words[i : i + size])
                seen.add(phrase)
                if phrase in index:
                    out.append((phrase, index[phrase]))
    # A name holding punctuation sits in no single run, so it needs a second
    # pass over the line with punctuation collapsed to a space.
    #
    # **"Every segment somewhere on the line" is not good enough**, and the
    # first version of this did that. A flattened spec is one line of up to
    # 3,300 characters, so on three trap specs the base segment appeared and
    # the one-word parenthesised qualifier turned up unrelated somewhere else
    # in the same line -- three findings that were artefacts of the test. It
    # was reproducing `build._spelt_out`, which that file's own docstring
    # calls "a cheap sieve, not a match".
    #
    # So the segments have to be **contiguous**: the name as printed, with
    # only non-letters between its parts. That is what collapsing gives. The
    # second pass reads across brackets, which the first deliberately does
    # not -- confined to names that genuinely hold punctuation, where the
    # alternative is not matching them at all.
    if _SEGMENTED:
        flat = re.sub(r"[^a-z' -]+", " ", _fold(line.lower()))
        words = re.findall(r"[a-z']+", flat)
        for size in range(min(_NGRAM_SPAN, len(words)), 1, -1):
            for i in range(len(words) - size + 1):
                phrase = " ".join(words[i : i + size])
                if phrase in _SEGMENTED_KEYS and phrase in index:
                    out.append((phrase, index[phrase]))
    return out


if __name__ == "__main__":
    raise SystemExit(main())
