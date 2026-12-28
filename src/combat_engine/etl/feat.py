"""Feats, and the prerequisite problem.

Every tier, not just heroic. `tier` is the printed column and nothing more,
because 664 rows print no tier line at all -- not in `Txt` either -- and a
guess would be indistinguishable from a reading. `min_level` comes off the
prerequisite instead, so "is this a heroic feat" stays a query somebody can
revisit:

    WHERE (tier = 'Heroic' OR tier = '') AND min_level <= 10

**The prerequisite binds, in both arms.** The first version read
`tier = 'Heroic' OR (tier = '' AND min_level <= 10)`, which checks the
level only where the tier is silent -- so six feats printing `Heroic` and
requiring level 11 or 16 were counted as heroic work by everything that
asks this question. They are finished rows no character this project deals
can hold, and the cost was in the counting: a coverage figure, a "rows
remaining" count and an authoring wave's file list each included them. The
two columns disagree and the prerequisite is the one `chargen.meets`
honours. #638

**The prerequisite is the whole of the difficulty.** It names classes,
races, powers, class features, deities and skills in the publisher's prose,
so it can be stored neither raw nor scrubbed: `sanitise.scrub` only swaps
strings it has a name table for, and there is no name table for a deity or
for a setting condition a character simply has. A scrubbed raw column
would therefore have
shipped those sentences verbatim into a spec an authoring agent reads.

So it is a JSON expression tree of atoms, each of which is an id, a number
or a word the engine already says out loud -- and the connective is kept,
because "Fighter or Warlord" and "Fighter, Dex 13" are different gates:

    {"all": [{"any": [{"class": "fighter"}, {"class": "warlord"}]},
             {"ability": "dex", "min": 13}]}

What will not reduce to an atom becomes `{"term": "q17"}`, and `unparsed`
counts those rather than keeping their text. An author sees `unparsed: 2`
and knows the gate is incomplete without learning a word of it; the
readable text goes to `localization/names.json`, which is gitignored.
Term ids are handed out over a **global** sorted dictionary of clause
texts, so "must worship <deity>" is one term shared by its ten feats --
answer it once and all ten are answered -- and the ids do not move between
rebuilds.
"""

from __future__ import annotations

import hashlib
import json
import pathlib
import re
import sqlite3
from collections import Counter
from collections.abc import Iterator
from functools import lru_cache
from typing import Any

from .html import detail, paragraphs, text
from .sanitise import (
    RULES_TERMS,
    description,
    mechanical,
    power_rules,
    power_spec,
    scrub,
)

#: A whole power card printed inside a feat's entry. 227 feats carry one,
#: and it is the power dialect exactly -- verified on feat 595 -- so
#: `sanitise.power_spec` reads the fragment unchanged.
_CARD = re.compile(r'<h1[^>]*class="[a-z-]*power"', re.I)
_HEAD = re.compile(r"<h1\b")

#: The page's own title, which is where the **category** is printed.
_TITLE = re.compile(r"<h1[^>]*>(.*?)</h1>", re.I | re.S)
#: `Name [Category]` -- the bracket at the very end of the title.
_BRACKET = re.compile(r"^(?P<name>.*?)\s*\[(?P<category>[^\[\]]+)\]$")


#: **Three printed shapes, and the first version of this read only one of
#: them -- badly.** 69 feats say "training in"; it resolved 14.
#:
#: It was `r"training in ([A-Za-z]+)"`, taking the word after "training in"
#: and checking it against `SKILLS`. The commonest printed form is
#: "training in **the** Nature skill", where that word is `the`, so the
#: check threw it away and the column stayed empty. Three rows were marked
#: as waiting on a chargen facility that already existed; what had failed
#: was this regex. #574.
#:
#: The three shapes, measured over all 69:
#:
#: ```
#: 27  granted outright     "training in the Nature skill"
#:  6  a choice of named    "training in the Stealth skill or the Intimidate skill"
#: 32  a choice from a list "training in one skill from the monk's class list"
#:  4  unresolvable         "an appropriate skill", "a skill"
#: ```
#:
#: **The second and third must not collapse into the first**, which is the
#: half that would have made widening the regex *worse* rather than better:
#: `chargen` unions the column, so `f1222` -- "the Arcana skill, the Nature
#: skill, or the Religion skill" -- would have trained one character in
#: three skills off one feat.
#:
#: The clause, not the sentence. Bounded at `.` and `;` because a feat's
#: benefit is one sentence and the next one is somebody else's business.
_CLAUSE = re.compile(r"training in ([^.;]*)", re.I)
#: A straight apostrophe or the compendium's curly one, written as an
#: escape because the literal is a ruff RUF001. Missing U+2019 is why the
#: first measurement of the third shape found 4 of 32: every page spells
#: the possessive with it, not with ASCII `'`.
_APOS = "['\u2019]"
#: "...from the monk's class list", "...from the bard's list of class
#: skills", "...from the executioner assassin's class skills list".
_POOL = re.compile(
    rf"training in (?:one|a) skill (?:of your choice )?from the (.+?){_APOS}?s?"
    rf"\s*(?:class skills?|list of class skills|class)\b",
    re.I,
)


def _training(spec: str) -> tuple[str, str, str]:
    """`(granted, choice, from_class)` -- the three shapes, kept apart.

    * `granted` -- skills the feat trains in outright, comma-separated. A
      feat naming two gets both, because the card gives both.
    * `choice` -- skills to pick **one** of. Also comma-separated, and the
      difference from `granted` is the whole point: `chargen` must sample
      one rather than union them.
    * `from_class` -- the printed class whose list to pick one from, as
      written. Not resolved to a slug here, because four of the 32 name a
      *build* -- "executioner assassin" -- and flattening that to the
      parent class would widen the pool past what the card offers. The
      reader decides; this records.

    All empty for the great majority of feats. Every skill word is checked
    against `skills.SKILLS` rather than trusted, because the clause also
    contains "one", "a", "the" and whatever the sentence goes on to say.
    """
    from combat_engine.engine.skills import SKILLS

    spec = spec or ""
    if "training in" not in spec.lower():
        return "", "", ""

    pool = _POOL.search(spec)
    if pool:
        # A list beats a named skill: "one skill from the ranger's list"
        # names no skill at all, so there is nothing for the other two
        # branches to find and no ambiguity to resolve.
        return "", "", pool.group(1).strip().lower()

    clause = _CLAUSE.search(spec)
    text = clause.group(1) if clause else ""
    found = [
        w.lower() for w in re.findall(r"[A-Za-z]+", text)
        if w.lower() in SKILLS
    ]
    # Ordered and de-duplicated: a feat naming the same skill twice is one
    # training, and a stable order keeps the column comparable run to run.
    found = sorted(dict.fromkeys(found))
    if not found:
        # "an appropriate skill", "a skill", "a skill on the class list of
        # the class associated with your theme". Four rows, and none of
        # them names anything this can store. `NULL`, not a guess.
        return "", "", ""
    # **"or" decides, and only inside the clause.** Looking at the whole
    # spec would catch an "or" in the next sentence and turn a grant of two
    # skills into a choice between them.
    if re.search(r"\bor\b", text, re.I):
        return "", ",".join(found), ""
    return ",".join(found), "", ""


def _category(document: str, name: str) -> str:
    """The feat's category, as the page prints it in brackets after the name.

    The page's title line reads `<f3230's name> [Arena Fighting]`. 260 of
    2,961 feats carry a bracket, in 70-odd kinds, and it is **the field
    that decides whether two feats may apply to the same power**.
    `[Arena Fighting]`: one at a time. `[Lesser Style]` and
    `[Greater Style]`: one of each, same style. `[Domain]`: one per power.
    Nothing else in the row says any of that.

    (That first line named `f3230` in the clear in the first version of
    this docstring, and `leaks.py` caught it -- in the module whose whole
    job is keeping names out of the tree, in a paragraph explaining the
    field. `scripts/CLAUDE.md` warns about exactly this position: the
    places that explain the rule are the places that instance a name to
    explain it.)

    **This was dropped for the whole life of the table and the cost was
    real.** `_benefit` starts the stored text at "Benefit :", so the title
    line never reached `spec` and the category existed nowhere in
    `game.db`. #550's migration writes a feat's clause into the power it
    names, as one `if`/`elif` chain per category, so the grouping *is* the
    deliverable -- and with no column to read it was inferred from the
    books a feat came from and the last word of its printed name. Both are
    wrong: feats printed "... Style" are `[Arena Fighting]` in one book and
    **unbracketed** in another, and the `[Lesser Style]` ones are printed
    "... Student" and do not say "style" at all. Four of the first five
    rows migrated came out wrong. #557.

    **Matched against the name rather than against "whatever is in the
    last brackets", and the honest note is that this costs nothing
    today.** Measured over all 2,961 feats: no name contains a bracket,
    and no title's bracket is preceded by anything other than exactly the
    name -- so the anchor currently rejects nothing a looser pattern would
    accept. It is kept because a feat page's first heading is not
    guaranteed to be the feat's own: `_CARD` exists precisely because 220
    pages carry a granted power's card in a second `h1`, and a page whose
    order ever changed would otherwise file the *power's* bracket here.
    Verified rather than assumed -- the first version of this note claimed
    three feats needed the guard, and the real figure is zero.

    Returned raw, and that is the right call for a reason the old note
    understated. **Two feats carry more than one category in one bracket**,
    comma-separated -- `f2025` has two and `f3389` has three -- so
    splitting on the comma here would commit every reader to one way of
    reading them; `prereq`'s `unparsed` column makes the same choice for
    the same reason.

    The old note said "one feat" and named the pair. Both halves of that
    were wrong: the count is two, and one of the categories is an invented
    proper noun rather than a mechanic, so it may not sit in a tracked file
    at all. Named by ref, and counted from the column rather than from
    memory -- `select ref, category from feat where category like '%,%'`.
    """
    found = _TITLE.search(document)
    if not found:
        return ""
    title = text(found.group(1))
    bracket = _BRACKET.match(title)
    if not bracket:
        return ""
    # The title has to be *this feat's*, or a page whose first `<h1>` is a
    # granted power's card would hand back the power's own bracket.
    return (bracket.group("category").strip()
            if bracket.group("name").strip() == (name or "").strip() else "")

#: The three lines that are not the Benefit. The tier is its own column,
#: the prerequisite is the tree, and the footer is about the page.
_FURNITURE = re.compile(
    r"^(?:(?:heroic|paragon|epic)\s+tier$|prerequisite\b|published in\b)", re.I
)

#: The compendium's own errata apparatus, which is about a *previous
#: printing* of the paragraph above it rather than about the feat.
#: `power_spec` already drops `Update`; the feat pages use five more
#: words for the same thing.
#:
#: Unlike the furniture above, a match here takes **the rest of its
#: paragraph** with it. Dropping only the heading leaves the instruction
#: behind, and an author reads a note about editing a sentence as though
#: it were a rule.
_ERRATA = re.compile(
    r"^(?:update|updated|addition|errata|change|correction)\b", re.I
)

#: **Where the errata block ends.** Taking the rest of the paragraph is
#: right for the instruction the heading introduces and wrong for what
#: comes after it: on 13 pages the `Update (<date>)` block sits *between*
#: the Benefit and the `Associated Powers:` line, in the same run of
#: loose `<br/>`-separated text, so the list went down with the erratum
#: and those feats' associated set was unknowable for no reason but the
#: order the page prints in. This line is the page's own section heading,
#: not part of an edit to a previous printing, so it ends the block.
_RESUMES = re.compile(r"^Associated Powers\s*:", re.I)

#: `href="power.php?id=NNNN"` on an Associated Powers member. `build._HREF` is
#: the same pattern; it cannot be imported, because `build` imports this module.
_LINKED = re.compile(r'href="power\.php\?id=(\d+)"')


def _above_ceiling(source: sqlite3.Connection, txt: str) -> dict[str, str]:
    """Printed name -> ref, for each linked member this build will not import.

    **The leak `_members` could not close.** A member whose clause the page
    writes *bare* runs straight into the next member's name with no separator,
    and `_members`' un-gluing only fires on the parenthesised spelling -- so for
    `f2712` the brief ended "... used as a ranged attack <name>", a printed
    power name shown to an author, which is the one thing this project may not
    do. #232.

    Neither of the two obvious fixes reaches it. A heuristic split on title case
    is wrong on every clause that ends in a proper noun. A lookup in `by_name`
    cannot find it either, and that is the whole difficulty: the glued member is
    **above the level ceiling**, so it was never imported, has no `names.json`
    entry, and `leaks.py --specs` cannot see it by construction.

    The page links every member by id, including the ones above the ceiling, so
    the ids are exact where the names are not. So the name is replaced by the ref
    it would have had, rather than deleted: paragon and epic are meant to be
    imported eventually, and on the day they are, `p4450` is already the right
    row and this feat already points at it. A deleted name would have had to be
    found again.

    Until then the ref resolves to nothing, which is honest -- it says *which*
    power without saying what it is called, the same trade the rest of this
    component makes.
    """
    from .build import MAX_POWER_LEVEL

    out: dict[str, str] = {}
    for found in _LINKED.findall(txt or ""):
        row = source.execute(
            "SELECT Name, Level FROM Power WHERE ID = ?", (int(found),)
        ).fetchone()
        if row and (row["Level"] or 0) > MAX_POWER_LEVEL and (row["Name"] or "").strip():
            out[row["Name"].strip()] = f"p{int(found)}"
    return out

#: The long forms the pages also print. The short ones come off the enum.
_SPELT_OUT = {
    "strength": "str", "dexterity": "dex", "constitution": "con",
    "intelligence": "int", "wisdom": "wis", "charisma": "cha",
}  # fmt: skip


@lru_cache(maxsize=1)
def _vocabulary() -> tuple[dict[str, str], frozenset[str], frozenset[str]]:
    """The three engine tables an atom is checked against.

    Imported here rather than at the top, as `sanitise` does: importing
    `combat_engine.engine.skills` pulls in the whole rules kernel, and the
    ETL has no other reason to load it. `Ability`, `Keyword` and `SKILLS`
    are the reason those three atom kinds are safe to write down at all, so
    they are read off the engine rather than copied.
    """
    from combat_engine.engine.skills import SKILLS
    from combat_engine.engine.types import Ability, Keyword

    abilities = {a.value: a.value for a in Ability} | _SPELT_OUT
    sources = frozenset(
        k.value
        for k in (
            Keyword.MARTIAL, Keyword.ARCANE, Keyword.DIVINE, Keyword.PRIMAL,
            Keyword.PSIONIC, Keyword.SHADOW, Keyword.ELEMENTAL,
        )
    )  # fmt: skip
    return abilities, sources, frozenset(SKILLS)


#: How an opaque clause is labelled in `prereq_term`. The kind is the only
#: thing about it that can be said in the open, and it is enough to sort the
#: work: every `deity` is the same missing feature.
#: A race sub-option's ref, as `item.sub_option_lines` mints them.
_SUB_OPTION = re.compile(r"rt:r\d+-s\d+")

_KINDS = (
    (r"^(?:you\s+)?must\s+(?:not\s+)?worship", "deity"),
    (r"\b(?:regional\s+)?(?:background|benefit)$", "background"),
    (r"\btheme$", "theme"),
    (r"\bheritage$", "heritage"),
    (r"\brole$", "role"),
    (r"\bracial\s+(?:trait|feature|power)$", "racial"),
    (r"\bmulticlass|\bmulticlassing\b", "multiclass"),
    (r"\bpower$", "power"),
    (r"\bfeature$", "feature"),
    (r"\bfeat\.?$", "feat"),
    (r"\britual", "ritual"),
    (r"^proficien|^train", "proficiency"),
    (r"alignment$|^good$|^evil$", "alignment"),
    (r"\bsize$|^small$|^medium$", "size"),
    (r"\bmanifestation$|\bpact$", "class option"),
)


#: **An example list is flavour, and one got into a spec as printed names.**
#: `f3583` reads "choose one of the 7th level Weapon Specialization options
#: of the knight or the slayer, **such as <two printed feature names>**".
#: Those two options are not in `localization/names.json` at all -- they are
#: build sub-options the import does not index -- so `sanitise.scrub` had no
#: table entry to swap them against and `leaks.py --specs` could not see
#: them either. A checker that works from a name table cannot catch a name
#: the table does not have, which is #494's shape arriving from a new
#: direction.
#:
#: Dropped rather than resolved, because an example carries **no mechanics**:
#: the rule is "choose one of the options", and naming two of them tells an
#: author nothing the list does not. Resolving them would need the ETL to
#: index build sub-options, which is #548 and a much larger thing.
#:
#: **Measured before writing: this construction appears once in the entire
#: corpus** -- `feat`, `power`, `class_feature`, `item_block`,
#: `racial_trait` and `monster_power` specs, one hit. So this is a
#: one-row scrub with a general shape, not a pattern being tuned against
#: many rows, and the assertion below pins that.
_EXAMPLES = re.compile(
    r",?\s*(?:such as|like)\s+[A-Z][a-z]+(?: [A-Z][a-z]+)+"
    r"(?:\s*,?\s*(?:or|and)\s+[A-Z][a-z]+(?: [A-Z][a-z]+)+)*",
)


def _trimmed(source: sqlite3.Connection, row: Any, spec: str) -> str:
    """A benefit with each above-ceiling member's name swapped for its ref,
    and any "such as <Printed Name>" example dropped.

    Longest first, so a name that contains another is swapped whole.
    """
    found = _above_ceiling(source, row["Txt"] or "")
    for name in sorted(found, key=len, reverse=True):
        spec = re.sub(re.escape(name), found[name], spec)
    return _EXAMPLES.sub("", spec)


#: The printed lead-in a power card puts on a prerequisite and a feat does
#: not. `#1044`.
#:
#: The cards say *"You must have training in Acrobatics"* and *"You must be
#: trained in Athletics"*, where a feat says *"training in the Nature
#: skill"*. `_atom`'s skill branch is a **fullmatch**, so the lead-in makes
#: an otherwise ordinary clause fall through every test and come out
#: opaque:
#:
#:     "You must have training in Acrobatics"  ->  opaque
#:     "training in Acrobatics"                ->  {"skill": "acrobatics"}
#:
#: **Stripped on the power side only, deliberately.** 2 of the 230 opaque
#: feat terms begin *"you must"*, and resolving either would take a clause
#: out of the dictionary and renumber every `qN` after it -- which rewrites
#: every feat's tree, 308 entries of a tracked localisation fixture, and
#: three content docstrings that name a term by ref. `feat.py:441` already
#: refuses that trade for `#277`'s sake and it is refused here too.
_LEAD_IN = re.compile(r"^you\s+must\s+(?:have|be)\s+", re.I)


def _power_clauses(source: sqlite3.Connection) -> dict[int, str]:
    """Every power id that prints a `Prerequisite:`, and its clause.

    Read from the compendium's own `Power.Txt` rather than from the built
    `power.spec`, which is the thing that looks like it should work and
    does not: the clause **is** in the spec -- 137 rows contain
    `Prerequisite:`, matching `#1044`'s census exactly -- but
    `_prerequisite` matches raw HTML (`<b>Prerequisite</b>`) and a spec is
    already flavour-stripped text, so it finds **0** of them.

    Unfiltered by level or class on purpose. The caller updates by ref and
    a ref that `_powers` did not insert simply matches no row, which is
    cheaper and more honest than keeping this query's filters in step with
    that one's.
    """
    got: dict[int, str] = {}
    for row in source.execute("SELECT ID, Txt FROM Power ORDER BY ID"):
        clause = _prerequisite(row["Txt"] or "")
        if clause:
            got[row["ID"]] = _LEAD_IN.sub("", clause).strip().rstrip(".")
    return got


def feats(
    source: sqlite3.Connection,
    out: sqlite3.Connection,
    report: Any,
    names: dict[str, dict[str, str]],
) -> None:
    """Every feat, its prerequisite tree, and any power card it prints.

    Two passes, because the term dictionary is global: the first parses
    every prerequisite and leaves each opaque clause holding its own text,
    the second sorts those texts, numbers them `q0...qN` and substitutes.
    Numbering per feat would have been one pass and would have given the
    same sentence a different id in each of the ten feats that print it,
    which is the one thing the table exists to prevent.
    """
    rows = list(
        source.execute("SELECT ID, Name, Tier, Source, Txt FROM Feat ORDER BY ID")
    )
    index = _Index(source, out, names, rows)

    uses: Counter[str] = Counter()
    trees: dict[int, dict | None] = {}
    for row in rows:
        clause = _prerequisite(row["Txt"] or "")
        tree = _tree(clause, index) if clause else None
        trees[row["ID"]] = tree if _count(tree) else None
        uses.update(_opaque(tree))

    # **The power table's prerequisites, parsed here because the dictionary
    # is global.** `#1044`. 137 heroic power rows print a `Prerequisite:`
    # and all 137 are declared, so without this they are dealt to
    # characters who do not meet them.
    #
    # Here rather than in `_powers` for the reason this function's own
    # docstring gives about feats: a clause that both tables print must get
    # **one** id, or `prereq_term` stops being the thing it exists to be.
    # `_powers` runs first, so the column is an UPDATE from here.
    power_clauses = _power_clauses(source)
    power_trees: dict[int, dict | None] = {}
    power_uses: Counter[str] = Counter()
    for pid, clause in power_clauses.items():
        tree = _tree(clause, index)
        power_trees[pid] = tree if _count(tree) else None
        power_uses.update(_opaque(tree))

    ordinary = mechanical() | {w for (w,) in out.execute("SELECT word FROM common_word")}
    # **Numbered, then APPENDED -- never re-sorted.** A clause both tables
    # print keeps the id the feat pass gave it, which is the whole point of
    # a global dictionary; a clause only the powers print gets a new id
    # after the maximum.
    #
    # Folding `power_uses` into `uses` before the sort would have been one
    # line and is the thing to refuse. It changes the sorted order, so
    # **every `qN` in the corpus moves**: 230 `prereq_term` rows, every
    # feat tree holding a term, 308 entries of a tracked localisation
    # fixture, and three content docstrings that name a term by ref and
    # would silently come to mean another clause. The note below about
    # `#277` refuses the same trade for the same reason.
    terms = _minted(sorted(uses))
    # **The power pass goes through the registry too**, and routing only
    # the first mint through it left this one renumbering: measured, 17
    # power-pass ids moved (`q230`..`q246` became `q257`..`q273`) while
    # every feat-pass id held. The whole point is that an id means one
    # clause for good, so both passes have to be pinned. #1693.
    terms.update(_minted(sorted(set(power_uses) - set(terms)), taken=terms))
    uses.update(power_uses)
    # **A clause naming a race's "choose one" option resolves to that option**,
    # which is #277's title: it could not, so each such prerequisite minted an
    # opaque `qN` pointing at nothing -- 11 of them, every one used exactly once.
    # `item.races` has already run by here, so `names` holds the 18 sub-option
    # refs and the match is a lookup rather than a parse.
    #
    # The `qN` numbering is left alone and the resolved ones overwritten on top,
    # rather than numbering around them. Renumbering would shift every opaque ref
    # after the first match and rewrite the prereq tree of every feat in the
    # corpus -- a deterministic diff, but an enormous one for no gain.
    options = {
        row["name"].lower(): ref
        for ref, row in names.items()
        if _SUB_OPTION.fullmatch(ref) and row.get("name")
    }
    for clause in list(terms):
        low = clause.lower()
        found = next((r for label, r in options.items() if label in low), None)
        if found is not None:
            terms[clause] = found
    # **Merged by ref, because two clauses can name one sub-option.** A `qN` is
    # unique by construction and these used to be inserted one per clause; a
    # resolved ref is not, and the printed prerequisites say the same option two
    # ways -- which hit `prereq_term`'s primary key and took the whole build down.
    # The uses add up, which is what `uses` means.
    merged: dict[str, tuple[str, int]] = {}
    for clause, ref in terms.items():
        kind, count = merged.get(ref, (_kind(clause), 0))
        merged[ref] = (kind, count + uses[clause])
    for ref, (kind, count) in merged.items():
        out.execute("INSERT INTO prereq_term VALUES (?,?,?)", (ref, kind, count))
    for clause, ref in terms.items():
        # A resolved sub-option already has its printed label in the index under
        # its own ref; overwriting it with the clause text would lose the name the
        # localisation is *for*.
        if not _SUB_OPTION.fullmatch(ref):
            names[ref] = {_key(clause, ordinary): clause}

    atoms = 0
    for row in rows:
        ref = f"f{row['ID']}"
        tree = trees[row["ID"]]
        opaque = _substitute(tree, terms)
        atoms += _count(tree)
        body = detail(row["Txt"] or "")
        cards = [m.start() for m in _HEAD.finditer(body) if _CARD.match(body, m.start())]
        head = body[: cards[0]] if cards else body
        tier = (row["Tier"] or "").strip()
        books = json.dumps(
            [b.strip() for b in (row["Source"] or "").split(",") if b.strip()]
        )
        # **The names of this feat's own cards, so the benefit can be scrubbed
        # of them.** Collected here rather than looked up afterwards because
        # the card loop is the only place the pairing is known. #404.
        granted: dict[str, str] = {}
        for n, start in enumerate(cards, start=1):
            stop = next((h.start() for h in _HEAD.finditer(body, start + 1)), len(body))
            card_ref = f"{ref}{chr(ord('a') + n)}"
            card_name = _card(
                body[start:stop], card_ref, row, tier, books, out, names
            )
            if card_name:
                granted[card_name] = card_ref
            report.feat_cards += 1
        benefit = _trimmed(
            source, row, _benefit(head, ref, row["Name"] or "", granted)
        )
        out.execute(
            "INSERT INTO feat VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                ref, row["ID"], tier, _min_level(tree),
                json.dumps(tree) if tree else None, opaque,
                books,
                _category(row["Txt"] or "", row["Name"] or ""),
                benefit,
                *_training(benefit),
            ),
        )
        # **No description, and that is the answer rather than a gap.** A feat
        # page is a title, one all-mechanics paragraph (`Tier`, `Prerequisite`,
        # `Benefit`) and the publication line: no prose class, no prose label,
        # and zero of 3,271 carry a bare text node after the heading. The 220
        # that *look* like they have prose carry it inside a second
        # `<h1 class="encounterpower">` -- the card's flavour, which `_card`
        # already files on the card's own ref.
        #
        # This read that line and copied it **up** to the parent, so a feat
        # borrowed its granted power's prose; and it was assigned inside the
        # card loop, so a feat printing two cards kept only the last one's. #352.
        names[ref] = {"name": (row["Name"] or "").strip(),
                      "rules_text": _rules_text(head)}
        report.feats += 1
        report.unparsed += opaque

    # **The power column, written after substitution so its tree holds the
    # same `qN` a feat's does.** `#1044`.
    #
    # By ref, so a power the compendium prints and `_powers` filtered out
    # (over level, or an unplayed class) matches no row and is silently
    # skipped -- which is why `_power_clauses` does not try to reproduce
    # that filter. `touched` is counted rather than assumed for the same
    # reason: the gap between "clauses parsed" and "rows updated" is the
    # filter, and a reader should be able to see it.
    power_atoms = 0
    touched = 0
    for pid, tree in power_trees.items():
        opaque = _substitute(tree, terms)
        power_atoms += _count(tree)
        done = out.execute(
            "UPDATE power SET prereq = ?, unparsed = ? WHERE ref = ?",
            (json.dumps(tree) if tree else None, opaque, f"p{pid}"),
        )
        touched += done.rowcount
        report.power_prereqs += done.rowcount
        report.power_unparsed += opaque if done.rowcount else 0
    report.terms = len(terms)
    report.scores["feat"] = 1 - report.unparsed / max(1, atoms)
    report.scores["power_prereq"] = (
        1 - report.power_unparsed / max(1, power_atoms))


def _card(
    fragment: str,
    ref: str,
    row: sqlite3.Row,
    tier: str,
    books: str,
    out: sqlite3.Connection,
    names: dict[str, dict[str, str]],
) -> str:
    """One power card printed inside a feat, as a row of its own.

    Returns the card's printed name, which the **parent** has to be scrubbed
    of: a feat's benefit routinely names the power it grants, and the feat and
    its card are a pair with two different names. #404.

    Suffixed off the parent exactly as `power.parse_extra` suffixes a second
    card off a power, and for the same reason: the compendium files it under
    the feat's id, so a row that has to *name* the power the feat grants had
    nothing to point at. The gate stays on the parent -- `prereq` here is
    null and `unparsed` zero, or every opaque clause would be counted twice.
    """
    name = ""
    heading = re.search(r"<h1[^>]*>(.*?)</h1>", fragment, re.S)
    if heading:
        name = text(heading.group(1))
        level = re.search(r'<span class="level">(.*?)</span>', fragment, re.S)
        if level:
            name = name.replace(text(level.group(1)), "").strip()
    spec = power_spec(fragment, ref, name)
    # And the parent feat's name, which `power_spec` does not know about: a
    # feat's card is very often named after the feat.
    parent = (row["Name"] or "").strip()
    if parent:
        spec = scrub(spec, {parent: f"f{row['ID']}"})
    # **A card carries no category and must not inherit the feat's.** The
    # bracket is on the feat, and the restriction it encodes is about which
    # *feats* combine -- a power card handed over by one has nothing to do
    # with it. Empty string, explicitly.
    out.execute(
        "INSERT INTO feat VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        # A card grants no training of its own -- the training is on the
        # feat, like the category two lines above. Empty, explicitly, in
        # all three columns.
        (ref, row["ID"], tier, 1, None, 0, books, "", spec, "", "", ""),
    )
    # A card is read in the power dialect, so its printed rules are
    # `power_rules` -- the same lines `power_spec` scrubs two lines up. #349.
    names[ref] = {"name": name, "description": description(fragment),
                  "rules_text": power_rules(fragment)}
    return name


def _rules_text(head: str) -> str:
    """The feat's printed rules text, **names left in**.

    The feat dialect puts the tier, the prerequisite and the benefit in one
    `<p class="flavor">` separated by `<br/>`, so `html.labelled` sees a
    single blob with one label on the front of it and `power_spec` would
    drop the lot. Splitting the paragraph's own lines is what reads it.

    An errata heading takes **the rest of its paragraph** with it, where
    the tier and the prerequisite take only themselves. The heading is
    followed by the instruction it introduces -- add a word to the second
    sentence, and so on -- and dropping the heading alone leaves an author
    reading an edit to the paragraph above as though it were a rule.

    **The rest of the paragraph, not the rest of the page's sections.**
    `_RESUMES` says where the block stops; see its note.
    """
    lines: list[str] = []
    for cls, para in paragraphs(head):
        if "publishedIn" in cls:
            continue
        erratum = False
        for line in text(para).split("\n"):
            bare = line.strip()
            if not bare:
                continue
            if _ERRATA.match(bare):
                erratum = True
                continue
            if _RESUMES.match(bare):
                erratum = False
            if erratum:
                continue
            if _FURNITURE.match(bare):
                continue
            lines.append(line)
    return "\n".join(lines)


def _benefit(head: str, ref: str, name: str,
             granted: dict[str, str] | None = None) -> str:
    """The feat's rules text, scrubbed -- what an author is shown.

    `_rules_text` is the same lines with the name left in. One reader and two
    returns, for the reason `sanitise.power_spec` gives: the printed rules and
    the author-facing spec must not be two extractions. #349.

    **`granted` is the feat's own cards, by name.** The mapping used to hold
    only the feat's own name, so a benefit reading "you can swap one encounter
    attack power for the <name> power" handed an author the granted power's
    printed name -- and `content/CLAUDE.md` records that a power-granting feat
    *is* a pair, so the two names are routinely different words. `_card`
    already scrubs the card of the *feat's* name; this is the same swap in the
    other direction, which was never made. #404.

    This closes the half where the named row is the feat's own card. A benefit
    naming an **unrelated** row is still open: that needs an index of every
    name in the corpus, and #379 proved widening one of those wrecks cards.
    """
    return scrub(_rules_text(head), {name: ref, **(granted or {})})


def _prerequisite(document: str) -> str:
    match = re.search(
        r"<b>\s*Prerequisite\s*</b>\s*:?\s*(.*?)(?=<br|</p|<h1)", document, re.S | re.I
    )
    return text(match.group(1)) if match else ""


def background_needs(
    source: sqlite3.Connection,
    out: sqlite3.Connection,
    names: dict[str, dict[str, str]],
) -> int:
    """`background.prereq`: who may take each one, as the tree a feat has. #2421.

    The printed line goes to `localization/` as `prerequisite`, beside the
    setting: both hold printed names, so neither can be in a column. Run after
    the races, gods and feats, which the lines name.
    """
    index = _Index(source, out, names, list(source.execute("SELECT ID, Name FROM Feat")))
    fey = {
        f"r{rid}" for rid, text in source.execute("SELECT ID, PlainTxt FROM Race")
        if _FEY.search(text or "")
    }
    written = 0
    for bid, setting, plain in source.execute(
        "SELECT ID, Campaign, PlainTxt FROM Background ORDER BY ID"
    ):
        entry = names.setdefault(f"x6_{bid}", {})
        if (where := " ".join((setting or "").split())) and where != "General":
            entry["setting"] = where
        lines = (" ".join(line.split()) for line in (plain or "").splitlines())
        line = next((m[1] for m in map(_BACKGROUND_NEEDS.match, lines) if m), "")
        if not line:
            continue
        entry["prerequisite"] = line
        tree = background_tree(line, index, fey)
        if tree:
            out.execute("UPDATE background SET prereq = ? WHERE ref = ?",
                        (json.dumps(tree), f"x6_{bid}"))
            written += 1
    return written


_BACKGROUND_NEEDS = re.compile(r"^Prerequisites? ?: ?(.+)$")
_FEY = re.compile(r"(?m)^\s*Fey Origin\b")


def background_tree(line: str, index: _Index, fey: set[str]) -> dict:
    """One printed line as a tree, or `{}` for one that asks nothing.

    Not `_tree`: here a comma says nothing by itself. Two races with a comma
    between are either, and a race and a class are both. So **things of one
    kind are alternatives and different kinds are all wanted**, which reads
    every line printed.
    """
    kinds: dict[str, list[dict]] = {}
    for part in re.split(r"\s*,\s*(?:or\s+)?|\s+or\s+", line.strip(" .")):
        low = _flat(part.lower())
        if low in ("", "any"):
            continue
        # Several races at once: the fey ones, or a family printed as "<kind> <family>".
        some = {ref for name, ref in index.races.items() if name.endswith(f" {low}")}
        if of_fey := re.fullmatch(r"race with fey origin|any fey race but (.+)", low):
            some = fey - {index.races.get(of_fey[1] or "", "")}
        if some and low not in index.races:
            kinds.setdefault("race", []).extend(
                {"race": ref} for ref in sorted(some, key=lambda r: int(r[1:])))
            continue
        god = re.fullmatch(r"follower of (.+)", low)
        if god and god[1] in index.deities:
            atom = {"deity": index.deities[god[1]]}
        elif low in _vocabulary()[1]:
            atom = {"source": low}
        else:
            atom = _atom(part, index)
        kinds.setdefault(next(iter(atom)), []).append(atom)
    wants = [some[0] if len(some) == 1 else {"any": some} for some in kinds.values()]
    return {"all": wants} if wants else {}


class _Index:
    """The name tables a prerequisite clause is resolved against."""

    def __init__(
        self,
        source: sqlite3.Connection,
        out: sqlite3.Connection,
        names: dict[str, dict[str, str]],
        rows: list[sqlite3.Row],
    ) -> None:
        self.classes = {n.lower() for (n,) in out.execute("SELECT name FROM class")}
        self.features = _by_name(out, names, "SELECT ref FROM class_feature")
        self.powers = _by_name(out, names, "SELECT ref FROM power")
        self.feats = {
            _flat((r["Name"] or "").lower()): f"f{r['ID']}" for r in rows
        }
        # Races come from the table `item.races()` writes. While that parser
        # is still a stub the compendium's own rows stand in, on the same
        # `r<ID>` convention: without the fallback all ~690 race
        # prerequisites file as opaque terms, and a missing dependency looks
        # exactly like a broken parser.
        #: Printed deity name to its ref. `#454`.
        #:
        #: One ref rather than a list, unlike `features`: a deity's printed
        #: name is unique across the 134 and a prerequisite naming one means
        #: that one. Measured: 134 of 134 carry a localised name.
        self.deities = {
            name: refs[0]
            for name, refs in _by_name(out, names, "SELECT ref FROM deity").items()
        }
        #: Every domain word printed on a deity, for the clauses that name a
        #: domain instead of a god. **34 of the 90 do** -- Camille's
        #: instinct on `#454` that *"the most mechanical portion is their
        #: domains"*, and it is a third of the family today rather than a
        #: later refinement. Measured: 34 distinct words on the deities, 34
        #: named by a prerequisite, 34 of 34 matching.
        self.domains = {
            word
            for (blob,) in out.execute(
                "SELECT domains FROM deity WHERE domains IS NOT NULL")
            for word in json.loads(blob or "[]")
        }
        self.races = {
            name: refs[0]
            for name, refs in _by_name(out, names, "SELECT ref FROM race").items()
        } or {
            _flat((name or "").lower()): f"r{rid}"
            for rid, name in source.execute("SELECT ID, Name FROM Race")
        }


def _by_name(
    out: sqlite3.Connection, names: dict[str, dict[str, str]], sql: str
) -> dict[str, list[str]]:
    """Printed name to every ref that carries it.

    A list, not one ref: "Channel Divinity" is a class feature of four
    classes and the prerequisite does not say which, so the honest atom is
    an `any` over all of them rather than whichever row sorted first.
    """
    found: dict[str, list[str]] = {}
    for (ref,) in out.execute(sql):
        name = _flat((names.get(ref) or {}).get("name", "").lower())
        if name:
            found.setdefault(name, []).append(ref)
    return found


def _flat(name: str) -> str:
    return re.sub(r"\s+", " ", name.replace("\u2019", "'")).strip(" .")


def _tree(clause: str, index: _Index) -> dict:
    """The prerequisite as nested `all`/`any`, atoms at the leaves.

    Semicolons outrank commas outrank `or` outranks `and`, which is how the
    pages punctuate: `Shadar-kai; bard, sorcerer, or wizard class` is one
    race **and** one of three classes. A comma list is conjunctive unless
    its last item opens with "or", which is the only mark the prose gives
    that `Fighter, ranger, or warlord` means any of the three -- splitting
    it naively made two requirements and a third that was satisfied alone.
    """
    node = _flatten({"all": [_group(part, index) for part in _split(clause, (";",))]})
    return node if "all" in node else {"all": [node]}


def _flatten(node: dict) -> dict:
    """Drop the wrappers the split leaves behind.

    Four separators are tried in turn whether or not each one did anything,
    so a bare `Dex 13` arrives four levels deep and a plain comma list
    arrives inside a second `all`. Nothing reads such a tree *wrongly*, but
    everything reads it harder, and the point of the column is that a
    person can look at it.
    """
    for joiner in ("all", "any"):
        if joiner not in node:
            continue
        children: list[dict] = []
        for child in (_flatten(c) for c in node[joiner]):
            if joiner in child:
                children.extend(child[joiner])
            else:
                children.append(child)
        return children[0] if len(children) == 1 else {joiner: children}
    return node


def _group(part: str, index: _Index) -> dict:
    pieces = _split(part, (",",))
    if len(pieces) == 1:
        return _phrase(pieces[0], index)
    joiner = "any" if any(re.match(r"or\s", p, re.I) for p in pieces[1:]) else "all"
    return {
        joiner: [
            _phrase(re.sub(r"^(?:or|and)\s+", "", p, flags=re.I), index)
            for p in pieces
        ]
    }


#: Where the clause-to-id registry lives. **Hashes, never the clause**:
#: a prerequisite's printed text is prose and lives in `localization/`,
#: so a tracked file may hold only a digest of it. #1693.
_TERM_REGISTRY = (
    pathlib.Path(__file__).resolve().parents[3]
    / "scripts" / "fixtures" / "prereq_terms.json"
)


def _term_key(clause: str) -> str:
    """The registry's key for a clause. A digest, so no prose is tracked."""
    return hashlib.sha256(clause.strip().lower().encode()).hexdigest()[:16]


def _minted(clauses: list[str], *,
            taken: dict[str, str] | None = None) -> dict[str, str]:
    """Clause -> `qN`, pinned by a tracked registry rather than by position.

    **This was `enumerate(sorted(uses))`, and that is the thing `#1693`
    came to fix.** Numbering by sort position means any change to how a
    clause is *worded* renumbers everything after it -- and this file's
    own note already refused a one-line change for exactly that reason:

    > *"It changes the sorted order, so **every `qN` in the corpus
    > moves**: 230 `prereq_term` rows, every feat tree holding a term,
    > 308 entries of a tracked localisation fixture, and three content
    > docstrings that name a term by ref and would silently come to mean
    > another clause."*

    So the sort no longer decides. A clause the registry knows keeps the
    id it has always had; a clause it does not know gets the next free
    one and is expected to be **added** to the registry, which makes a
    renumbering a visible diff instead of a silent one.

    Camille, asked whether *"fix it"* meant the cheap append-only patch
    or this:

    > *"that's 'do the whole thing'"*

    **Falls open if the registry is missing**, to the old positional
    numbering -- a fresh clone without the fixture builds exactly as it
    did before rather than raising inside ETL. The fixture is tracked, so
    that path is for a broken checkout and not a normal one.
    """
    already = taken or {}
    try:
        known: dict[str, str] = json.loads(_TERM_REGISTRY.read_text())
    except (OSError, ValueError):
        start = _next_id(already)
        return {clause: f"q{n}"
                for n, clause in enumerate(clauses, start=start)}
    out: dict[str, str] = {}
    fresh: list[str] = []
    for clause in clauses:
        pinned = known.get(_term_key(clause))
        if pinned:
            out[clause] = pinned
        else:
            fresh.append(clause)
    # Past everything the registry holds **and** everything the caller
    # has already handed out, so two passes cannot collide on an id.
    for n, clause in enumerate(fresh, start=_next_id(out, known, already)):
        out[clause] = f"q{n}"
    return out


def _next_id(*maps: dict[str, str]) -> int:
    """One past the highest `qN` any of these holds."""
    top = -1
    for held in maps:
        for ref in held.values():
            if ref.startswith("q") and ref[1:].isdigit():
                top = max(top, int(ref[1:]))
    return top + 1


#: `"1 or more power points"` -- a **quantity**, not a choice, and its
#: `" or "` is part of the number rather than a separator.
#:
#: Split on it, the clause became two terms joined by `any`: `q0` whose
#: whole printed text is the digit `1`, and `q146` reading `"more power
#: points"`. Neither is a condition and the `any` offers a choice the
#: card does not. Two feats cited the pair -- `f3232` and `f3270` -- and
#: both were dealt to nobody on an unsatisfiable node. #1693.
#:
#: Anchored at the start, because *"a channel divinity power or 1 or more
#: power points"* really is a choice and its first `" or "` really is a
#: separator -- only the one immediately after a leading number is not.
_A_QUANTITY = re.compile(r"^\s*\d+\s+or\s+more\b", re.I)


def _phrase(part: str, index: _Index) -> dict:
    for sep, joiner in ((" or ", "any"), (" and ", "all")):
        if sep == " or " and _A_QUANTITY.match(part):
            continue
        pieces = _split(part, (sep,))
        if len(pieces) > 1:
            return {joiner: [_phrase(p, index) for p in pieces]}
    return _atom(part, index)


def _split(clause: str, seps: tuple[str, ...]) -> list[str]:
    """Split outside brackets.

    A prerequisite naming two grades of one thing is **one** requirement, not
    two -- `f161`/`f162` print as one card with the pair in brackets, and so
    does a class feature that brackets the companions it can be taken for.
    Splitting on the bracket turned each into two prerequisites, neither of
    which any character meets.
    """
    low = clause.lower()
    parts: list[str] = []
    depth = start = position = 0
    while position < len(clause):
        char = clause[position]
        if char == "(":
            depth += 1
        elif char == ")":
            depth = max(0, depth - 1)
        elif depth == 0:
            hit = next((s for s in seps if low.startswith(s, position)), None)
            if hit:
                parts.append(clause[start:position])
                position += len(hit)
                start = position
                continue
        position += 1
    parts.append(clause[start:])
    return [p.strip(" .") for p in parts if p.strip(" .")]


def _atom(clause: str, index: _Index) -> dict:
    """One clause as the narrowest safe thing it can be said to be.

    Order is deliberate. A class is tested before a race because `wizard
    class` is not a race, and both before the bare feat and power lookups,
    which are the loosest tests here -- a whole-clause match against 3,271
    feat names is strong evidence, but only for a clause of more than one
    word. Everything that survives is a printed name and stays opaque.
    """
    abilities, sources, skills = _vocabulary()
    low = _flat(clause.lower())

    level = re.fullmatch(r"(\d+)(?:st|nd|rd|th)[\s-]level", low) or re.fullmatch(
        r"level\s+(\d+)", low
    )
    if level:
        return {"level": int(level.group(1))}

    score = re.fullmatch(r"([a-z]+)\s+(\d+)", low)
    if score and score.group(1) in abilities:
        return {"ability": abilities[score.group(1)], "min": int(score.group(2))}

    trained = re.fullmatch(r"train(?:ed|ing)\s+(?:in|with)\s+(.+)", low)
    if (trained.group(1) if trained else low) in skills:
        return {"skill": trained.group(1) if trained else low}

    origin = re.fullmatch(r"(?:any\s+|multiclass\s+)?([a-z]+)\s+class", low)
    if origin and origin.group(1) in sources:
        return {"source": origin.group(1)}

    base, _, build = low.partition("(")
    base = re.sub(r"\s+class$", "", base).strip()
    if base in index.classes:
        atom = {"class": base}
        if build.rstrip(")").strip():
            atom["build"] = build.rstrip(")").strip()
        return atom

    race = re.sub(r"\s+race$", "", low)
    if race in index.races:
        return {"race": index.races[race]}

    if low.endswith("power"):
        # A class feature that *is* a power is printed as a card on the
        # class page and is a `cf:` row, so the clause "<name> power" is
        # as often a feature as a power and asking only `powers` filed
        # the feature's own name as an opaque term.
        found = index.powers.get(_bare_power(low)) or index.features.get(
            _bare_power(low)
        )
        if found:
            return _ref(found)

    feature = re.fullmatch(r"(.+?)\s+(?:class\s+)?feature", low)
    if feature and feature.group(1) in index.features:
        return _ref(index.features[feature.group(1)])

    feat = re.fullmatch(r"(.+?)\s+feat", low)
    if feat and feat.group(1) in index.feats:
        return {"ref": index.feats[feat.group(1)]}

    gear = re.fullmatch(r"(?:proficien(?:cy|t)|train(?:ing|ed))\s+(?:with|in)\s+(.+)", low)
    kit = re.sub(r"^(?:any|a|an|the)\s+", "", gear.group(1) if gear else low)
    # **Armour is not a weapon, and one atom was answering for both.**
    # `#568`. `_is_gear` is true of `chainmail` as readily as of
    # `longsword`, so *"proficiency with chainmail"* became
    # `{"weapon_prof": "chainmail"}` -- and `chargen.meets` answers that
    # atom against the character's **weapons**, where no weapon's group,
    # category or slug is ever `chainmail`. So it returned False forever
    # and **30 feats could never be legal**, 7 of them the whole of
    # `#568`'s own census.
    #
    # Asked before the weapon branch rather than after, because the two
    # vocabularies overlap in exactly one direction: every armour word is
    # gear, and no weapon word is a rung of the armour ladder.
    #
    # **Mirrored from `combat_engine.armour` rather than imported, and the
    # reason is a deadlock.** That module reads `game.db` at *import* time
    # -- `ARMOUR, ARMOUR_CHECK, ARMOUR_SPEED, SHIELD_CHECK = _basics()` at
    # module level -- so importing it from inside a build fails with
    # `database is locked`: the ETL is holding the file it is writing.
    # Found by the first rebuild after this change, which died there.
    #
    # Same arrangement and the same reason as `questions.py` mirroring
    # `check.NOTHING_IN_SCOPE`, and `drivers.armour_prereq` asserts the two
    # vocabularies are identical so the copy cannot drift.
    worn = _ARMOUR_RUNG.get(re.sub(r"\s+armou?r$", "", kit))
    if worn:
        return {"armour_prof": worn}
    if kit in _SHIELD_RUNG:
        return {"shield_prof": _SHIELD_RUNG[kit]}
    if _is_gear(kit):
        return {"weapon_prof": kit}

    if " " in low:
        if low in index.feats:
            return {"ref": index.feats[low]}
        if low in index.powers:
            return _ref(index.powers[low])
        # **And a class feature named with no noun after it.** The pages
        # gate a feat on a build choice by printing the choice and
        # nothing else -- no "class feature", no "power" -- so the clause
        # is the bare printed name of a `cf:` row. 66 of the rows marked
        # `c.class_feature()` carried their own answer here and it was
        # filed as an opaque term beside them.
        #
        # Safe for the same reason the two lookups above it are: this is
        # a **whole-clause** match of more than one word against a table
        # of printed names, in a position where a prerequisite names
        # something the character must have. `identifies` is the test for
        # a phrase found loose in running prose, and would rightly waive
        # a two-word one -- there is no running prose here.
        if low in index.features:
            return _ref(index.features[low])

    # **Worship, which is `#454` and is two atoms rather than one.**
    #
    # 34 of the 90 clauses name a *domain* -- "must worship a deity of the
    # arcana domain" -- and 54 name a god. A design that only compared
    # deity refs would leave a third of the family opaque and then need the
    # domain test bolted on, which is what Camille's *"make sure it would
    # be easy to add"* was guarding against.
    #
    # The domain is answerable off `deity.domains`, already a JSON list on
    # every one of the 134 rows, so neither atom needs a new import.
    #
    # Tested near the bottom because "must worship X" cannot be mistaken
    # for a class, a race or a level, and the god's name is matched against
    # a printed table the same way `races` and `features` are above.
    worship = re.fullmatch(r"(?:you\s+)?must\s+worship\s+(.+)", low)
    if worship:
        want = _flat(worship.group(1))
        domain = re.fullmatch(r"a\s+deity\s+of\s+the\s+(\w+)\s+domain", want)
        if domain and domain.group(1) in index.domains:
            return {"deity_domain": domain.group(1)}
        found = index.deities.get(want)
        if found:
            return {"deity": found}
        # A name the deity table does not carry stays opaque rather than
        # becoming a `deity` atom pointing at nothing. Two clauses are in
        # this position -- `q192` and `q202` -- whose printed spelling
        # differs from the row's, and a wrong ref would read as a met
        # prerequisite rather than an unknown one.

    return {"term": low}


#: The printed armour ladder's rungs, by how a prerequisite spells them.
#: Mirrored from `combat_engine.armour`; see `_atom` for why it is a copy
#: and `drivers.armour_prereq` for the gate that keeps the two identical.
_ARMOUR_RUNG = {
    "chainmail": "chain", "chain mail": "chain", "cloth": "cloth",
    "leather": "leather", "hide": "hide", "scale": "scale",
    "plate": "plate",
}

#: And the shield weights, which `ClassLine.shield` already holds as 0, 1
#: or 2 rather than as a word.
_SHIELD_RUNG = {"light shields": 1, "light shield": 1,
                "heavy shields": 2, "heavy shield": 2}


def _bare_power(low: str) -> str:
    """`inspiring word encounter power` is the power called `inspiring word`."""
    name = re.sub(r"\s+power$", "", low)
    while True:
        shorter = re.sub(
            r"\s+(?:racial|encounter|daily|at-will|utility|attack|class)$", "", name
        )
        if shorter == name:
            return name
        name = shorter


def _ref(refs: list[str]) -> dict:
    return {"ref": refs[0]} if len(refs) == 1 else {"any": [{"ref": r} for r in refs]}


@lru_cache(maxsize=1)
def _gear_words() -> frozenset[str]:
    """Weapon and armour vocabulary, which is mechanics and not a name.

    `RULES_TERMS` already holds every weapon and armour the engine is
    entitled to say; the 4e *weapon groups* -- heavy blade, polearm -- are
    just as mechanical and happen not to be in it. Anything outside both is
    a printed name, and the Dark Sun weapons are invented words: filing one
    as a `weapon_prof` would put it straight into a spec, which is the whole
    failure this module exists to avoid.
    """
    words = {word for term in RULES_TERMS for word in term.split()}
    return frozenset(
        words
        | {
            "one-handed", "two-handed", "melee", "ranged", "superior",
            "military", "simple", "thrown", "versatile", "blade", "polearm",
        }
    )  # fmt: skip


def _is_gear(kit: str) -> bool:
    words = re.findall(r"[a-z-]+", kit)
    known = _gear_words()
    return bool(words) and all(w in known or w.rstrip("s") in known for w in words)


def _key(clause: str, ordinary: set[str]) -> str:
    """Which half of a `names.json` entry an opaque clause belongs in.

    `leaks.py` indexes `name` and not `description`, so anything put under
    `name` becomes a phrase it will hunt for in every tracked file. Two
    kinds of clause must stay out of that index:

    * a **whole sentence**, which would start matching ordinary prose in
      `docs/` a word at a time -- hence four words or fewer;
    * a clause made **entirely of words the corpus already treats as
      English**. "Wolf beast companion" is a printed prerequisite and also
      the plainest description of a ranger's pet, and indexing it reported
      a hand-written ranger row for saying what it does. The same test
      `build._creature_names` applies to a monster's name, for the same
      reason.
    """
    words = re.findall(r"[a-z']+", clause.lower())
    if len(clause.split()) > 4 or all(w in ordinary for w in words):
        return "description"
    return "name"


def _kind(clause: str) -> str:
    for pattern, kind in _KINDS:
        if re.search(pattern, clause, re.I):
            return kind
    return "other"


def _walk(node: dict | None) -> Iterator[dict]:
    if node is None:
        return
    for joiner in ("all", "any"):
        if joiner in node:
            for child in node[joiner]:
                yield from _walk(child)
            return
    yield node


def _opaque(node: dict | None) -> list[str]:
    return [leaf["term"] for leaf in _walk(node) if "term" in leaf]


def _count(node: dict | None) -> int:
    return sum(1 for _ in _walk(node))


def _substitute(node: dict | None, terms: dict[str, str]) -> int:
    """Swap each opaque clause's text for its id, in place. Returns how many."""
    swapped = 0
    for leaf in _walk(node):
        if "term" in leaf:
            leaf["term"] = terms[leaf["term"]]
            swapped += 1
    return swapped


def _min_level(node: dict | None) -> int:
    return max((leaf["level"] for leaf in _walk(node) if "level" in leaf), default=1)
