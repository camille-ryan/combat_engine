#!/usr/bin/env python
"""What to hand somebody who is about to write a power.

    uv run scripts/spec.py p289              one power
    uv run scripts/spec.py m145              a monster: its numbers, then each ability
    uv run scripts/spec.py i601              an item: its columns, then each block
    uv run scripts/spec.py f3                a feat: its gate, then the benefit
    uv run scripts/spec.py b:c134-0          a build leg: its fork and its set
    uv run scripts/spec.py --class fighter --level 1
    uv run scripts/spec.py --monsters 1 --role brute
    uv run scripts/spec.py --items --slot weapon --level 3 --limit 20
    uv run scripts/spec.py --feats --class fighter --limit 20
    uv run scripts/spec.py --class rogue --level 1 --all

By default only rows that have **not** been declared yet come out, so the
output is a work list rather than a catalogue.

What comes out is the mechanical lines and nothing else. No flavour text, and
no self-reference *in the rules*: a stat block that names itself in its own
rules says "contracts m145 x5_23" here instead -- both halves as refs, which
is the point. (This example named the disease in the clear until 2026-10-12.
The file whose whole job is stripping names carried one in its own docstring,
and `leaks.py` could not see it: two ordinary words, which is #494's blind
spot. The places that explain the rule are the places that instance a name to
explain it -- so quote a ref here, never a word.)

## The glossary, and why the rule changed on 2026-10-12

For most of this project an author was shown **no name at all**, and the
guarantee was by construction: you cannot write what you were never told.
Camille's call, after a 174-row wave, replaced it:

    "We originally created this method to keep agents from accidentally
    including power names, and I think it's created problems where an agent
    doesn't know when something refers to itself. Instead, we should supply
    the agent the name and its ref, and give it explicit instructions to only
    use the ref from localization instead of the name."

The cost it is paying for: **a row could not tell when a clause meant
itself.** Every ref in the rules looks alike, so "the target is also affected
by m145 x5_23" and "allies within 5 of you gain p289" read the same whether
the ref is this row or another one -- and a row that cannot tell self from
other guesses. That cost was real and recurring: `c.aura(shrinks=)` had six
monster rows waiting on a general facility for addressing somebody else's
zone, when every one of them meant the aura on that monster, and it took a
ruling from Camille to unstick them.

So the brief now ends with a **glossary**: every ref the block mentions,
beside its printed name, with **this row's own ref marked**. The rules text
above it is unchanged -- still refs -- so the body stays safe to copy from,
which is the failure mode worth engineering against. The author reads the
glossary to orient and writes refs.

The guarantee is therefore no longer by construction. It is **instruction
plus gate**: `leaks.py --cited` fails when a file names a ref it also cites.
That is a narrower question than the tree-wide name search and needs no
waiver, so it has no #494 blind spot -- which matters, because the tree-wide
search is the half that cannot see a two-ordinary-word name.

Two honest notes on the trade. The construction guarantee was **already
false** -- #528: this file leaks a name in an associated-powers clause, so
"shown no name, ever" described an intention and not the output. And the new
exposure is bounded and auditable in a way the old leak was not: the glossary
says exactly which names were shown, so the gate knows exactly what to look
for. `--no-names` restores the old output for any consumer that wants a brief
with no names in it at all.

**Use `--limit`.** The heroic tier is 2,491 item blocks and 2,536 feats, and
the implement slot alone is 412 items; an unbounded `--items` is a brief
nobody can read and a context nobody can afford.
"""

from __future__ import annotations

import argparse
import json
import re
import sys

from combat_engine.db import game, localisation

#: Every ref shape the tree uses, so the glossary can find the ones a block
#: mentions. Built from what `_render` dispatches on rather than guessed:
#: prefixed refs first, because `rt:` and `r5` would otherwise both be taken
#: by the bare-letter branch -- the same ordering bug `_render` has a comment
#: about, and the reason `comp:` is listed before `c`-anything.
REF = re.compile(
    r"\b(?:cf|rt|comp|b|t|q):[A-Za-z0-9][A-Za-z0-9:_.-]*"
    # **`x\d+_\d+` first, and it is not a longest-match courtesy.** A
    # terrain ref is `x2_116` and a disease ref is `x5_12`; the alternative
    # below ends in `\b`, and `_` is a word character, so `x2_116` matched
    # **nothing at all** -- not even `x2`. A terrain row's glossary came
    # out empty, which reads as "this row mentions nobody" and is the one
    # misreading `_glossary` exists to prevent.
    r"|\bx\d+_\d+\b"
    r"|\b[pmifrax]\d+(?:[apx]\d+)?(?::augment\d+)?\b"
)

#: The banner above the glossary. It is long on purpose: it is the whole of
#: the guarantee now that construction is not, and an instruction an author
#: skims is an instruction that does not bind.
BANNER = """\
## glossary -- NAMES. READ THIS.

These are printed names, which may not enter a tracked file: not a docstring,
not a comment, not a variable, not a string, not a commit message. They are
here for **one** reason -- so you can tell which ref is the row you are
writing and which is somebody else -- and `leaks.py --cited` fails the build
if one of them turns up in a file that cites its ref.

Write the ref. Never the name. Never search the web for one of these; search
for a *mechanic* you do not understand, which is a different question and is
encouraged."""


def _glossary(block: str, own: str) -> str:
    """Every ref the block mentions, beside its name, this row's marked.

    Ordered with `own` first and the rest as they appear, because the
    question an author has is "which of these is me" and an alphabetical
    list buries the answer among its neighbours.

    A ref with no localisation entry is **listed as such** rather than
    omitted. On a machine with no `localization/` the whole glossary is
    every ref saying `no localisation on this machine`, which is the honest
    output -- silently printing nothing would read as "this row mentions
    nobody" and that is the misreading the glossary exists to prevent.
    """
    names = localisation()
    seen: list[str] = []
    for m in REF.finditer(block):
        ref = m.group(0)
        if ref not in seen:
            seen.append(ref)
    # `own` may be an ability ref whose stat block header carries the
    # creature, so both are wanted and only one of them is in the text.
    extra = [own]
    # **`m\d+(?:c\d+)?a\d+`, not `m\d+a\d+`.** A stat block printed inside
    # an item's own entry is `m<item>c<n>` and its abilities are
    # `m1932c0a0` (#601), so the narrow spelling missed all 23 of them and
    # the brief's glossary omitted the creature the ability belongs to --
    # which is the one thing the glossary exists to supply (#531). #604
    # widened six of these patterns across `scripts/` and this was a
    # seventh; `split("a")[0]` already gave the right answer once the
    # match succeeded.
    if re.fullmatch(r"m\d+(?:c\d+)?a\d+", own):
        extra.append(own.split("a")[0])
    # Own ref first, then its creature, then the rest in the order the block
    # mentions them. Appearance order is the useful one: an author reads down
    # the rules and meets the refs in this sequence.
    seen = [r for r in extra if r] + [r for r in seen if r not in extra]

    lines = [BANNER, ""]
    for ref in seen:
        entry = names.get(ref) or {}
        name = entry.get("name", "")
        mark = "  <-- THIS ROW" if ref == own else ""
        if not name:
            lines.append(f"    {ref:16} (no name recorded){mark}")
        else:
            lines.append(f"    {ref:16} {name}{mark}")
    return "\n".join(lines)


#: Heroic is `tier` when the page printed one and `min_level` when it did
#: not. `etl/feat.py` argues it; `written.py` asks the same question.
HEROIC = "((tier = 'Heroic' OR tier = '') AND min_level <= 10)"

#: The project's scope, and the reason a ladder prints two rungs here and
#: not six: the paragon and epic ones are recorded but nobody is writing
#: against them, and six rungs on one line buried the two that matter.
#:
#: **Read from the ETL rather than held again.** This was its own `= 10`, so the
#: ceiling lived in two places and raising one would have left briefs printing two
#: rungs of a six-rung ladder with nothing saying why. The ETL owns what was
#: imported; an instrument describing the import cannot own it too. #281.
try:
    from combat_engine.etl.item import MAX_ITEM_LEVEL
except Exception:  # an instrument should still run without a built database
    MAX_ITEM_LEVEL = 10

#: `item.enh_to` is a code, because the pages word the same bonus eleven
#: ways. This is the wording an author needs to recognise it by.
ENHANCES = {
    "attack_damage": "attack rolls and damage rolls",
    "ac": "AC",
    "defences": "Fortitude, Reflex and Will",
}


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("refs", nargs="*", help="any id, e.g. p289 m145 i601 i601x1 f3 r5")
    ap.add_argument("--class", dest="cls", help="a class; narrows powers or --feats")
    ap.add_argument(
        "--level",
        type=int,
        action="append",
        help="power level, or an item's base level; repeatable, because a "
        "class's level 0 and level 1 belong in one brief and two runs "
        "concatenated end with a spurious 'nothing to write' that two agents "
        "in a row reported as a lie",
    )
    ap.add_argument("--monsters", type=int, help="every monster at this level")
    ap.add_argument("--role", help="narrow --monsters to one role")
    ap.add_argument(
        "--mm13",
        action="store_true",
        help="--monsters: only the three Monster Manuals, which was the old "
        "default and is 630 of 3,130 imported monsters",
    )
    ap.add_argument("--items", action="store_true", help="magic items, heroic tier")
    ap.add_argument("--slot", help="narrow --items to one slot: weapon, implement, neck ...")
    ap.add_argument("--feats", action="store_true", help="feats, heroic tier")
    ap.add_argument("--general", action="store_true",
                    help="narrow --feats to those gated on no class and no race")
    ap.add_argument("--race", action="store_true", help="narrow --feats to the race-gated")
    ap.add_argument(
        "--book",
        default="Player's Handbook",
        help="only powers printed in this book; empty string for any",
    )
    ap.add_argument(
        "--features",
        action="store_true",
        help="the class features of --class, which live on the class page",
    )
    ap.add_argument("--all", action="store_true", help="include rows already declared")
    ap.add_argument(
        "--no-names",
        action="store_true",
        help="omit the glossary, restoring the output this printed before "
        "2026-10-12. For any consumer that wants a brief with no printed "
        "name in it at all; an author wants the glossary, because without "
        "it a row cannot tell which ref is itself",
    )
    ap.add_argument("--limit", type=int, default=0, help="stop after this many rows")
    ap.add_argument(
        "--offset",
        type=int,
        default=0,
        help="skip this many first. With --limit, how two authoring agents "
        "take disjoint halves of one slot without being handed a list of "
        "refs each -- the order is deterministic, so offset 0 and offset "
        "120 never overlap.",
    )
    args = ap.parse_args()

    db = game()
    declared = _declared()

    if args.features:
        return _features(db, args.cls)

    # `--class` means one thing for powers and another for feats, so the
    # three list modes are exclusive rather than additive: `--feats --class
    # fighter` must not also pour out the fighter's powers.
    wants_items = args.items or bool(args.slot)
    wants_feats = args.feats or args.general or args.race

    refs: list[str] = list(args.refs)
    if wants_items:
        refs += _item_refs(db, args.slot, args.level)
    elif wants_feats:
        refs += _feat_refs(db, args.cls, args.general, args.race)
    elif args.cls or args.level:
        refs += _powers(db, args.cls, args.level, args.book)
    if args.monsters is not None:
        refs += _monsters(db, args.monsters, args.role, book=args.mm13)
    if not refs:
        # Only help when nothing was *asked*. Filters that match nothing
        # used to print usage too, which reads as "you typed it wrong"
        # -- and the commonest cause is the book filter, which defaults
        # to the Player's Handbook and so silently empties any query
        # about a class printed in a later book.
        if args.cls or args.level or args.monsters is not None or wants_items or wants_feats:
            print(
                "# nothing matched those filters."
                + (f"  --book {args.book!r} excludes later books; try --book ''"
                   if args.book and not (wants_items or wants_feats) else ""),
                file=sys.stderr,
            )
            return 1
        ap.print_help()
        return 1

    shown = 0
    missing = 0
    for ref in refs:
        if not args.all and ref in declared:
            continue
        block = _render(db, ref, declared, args.all)
        if block is None:
            print(f"# {ref}: no such row", file=sys.stderr)
            missing += 1
            continue
        if not block:
            # A parent whose every child is declared. Distinct from `None`,
            # which is a typo, and it must not be reported as one.
            continue
        shown += 1
        if shown <= args.offset:
            continue
        print(block)
        if not args.no_names:
            print()
            print(_glossary(block, ref))
        print()
        if args.limit and shown - args.offset >= args.limit:
            break

    if shown <= args.offset:
        # **Two mutually exclusive messages used to come out together.** A ref
        # that resolved to nothing printed "no such row" and then this line,
        # which claims the opposite -- that it exists and is finished. An
        # author cannot tell a typo from a completed row from that pair.
        if missing:
            print(f"# nothing to write -- {missing} ref(s) resolved to no row")
        else:
            print("# nothing to write -- every row asked for is already declared")
    return 1 if missing else 0


def _features(db, cls: str | None) -> int:  # noqa: ANN001
    """Every class feature's printed text, which nothing could ask for.

    The features were never imported -- `class` carried the chassis
    numbers and nothing else -- so `spec.py` answered "no such row" for
    every `cf:` ref, and each one read as a feature with no printed text
    rather than one nobody had loaded. What got written instead was the
    paraphrase in `docs/blocked.json`, or a guess.

    Listed per class rather than per ref because the tree's `cf:` refs are
    hand-chosen descriptions and these are numbered by page order; the two
    are matched by reading, which is the point.
    """
    rows = db.execute(
        "SELECT ref, class, build, spec FROM class_feature"
        + (" WHERE lower(class)=?" if cls else "")
        + " ORDER BY class, build, ord",
        (cls.lower(),) if cls else (),
    ).fetchall()
    if not rows:
        print(f"# no class features for {cls or 'any class'}", file=sys.stderr)
        return 1
    for row in rows:
        build = f" ({row['build']})" if row["build"] else ""
        print(f"### {row['ref']}   {row['class']}{build}")
        print(row["spec"])
        print()
    return 0


def _declared() -> set[str]:
    from combat_engine.content import declared

    return set(declared())


def _powers(db, cls: str | None, levels: list[int] | None, book: str = "") -> list[str]:  # noqa: ANN001
    """Powers matching the filters, in a stable order.

    `book` is a membership test rather than a LIKE: `Source` is a
    comma-separated list and a row often names five books, so matching by
    substring picks up everything.
    """
    import json

    where, params = [], []
    if cls:
        where.append("lower(class) = ?")
        params.append(cls.lower())
    if levels:
        where.append("level IN (" + ",".join("?" * len(levels)) + ")")
        params.extend(levels)
    sql = "SELECT ref, books FROM power"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY class, level, ref"
    return [
        r["ref"]
        for r in db.execute(sql, params)
        if not book or book in json.loads(r["books"] or "[]")
    ]


def _monsters(db, level: int, role: str | None, book: bool = False) -> list[str]:  # noqa: ANN001
    """Monsters at a level. **Every imported source, not MM1-3.**

    This filtered on `book != ''` and its docstring asserted that was the
    scope. It is not: 630 of the 3,130 imported monsters carry a book, and
    those 630 are **exactly the ones already written** -- so the one tool that
    briefs an author could not list a single one of the 10,802 outstanding
    abilities. `written.py` had the same defect and the same fix in #357;
    `--mm13` keeps the old view.

    The per-ref path was never affected -- naming a ref has always worked --
    which is why this went unnoticed: an author could be briefed, but a wave
    could not be listed.
    """
    sql = "SELECT ref FROM monster WHERE level = ?"
    params: list = [level]
    if book:
        sql += " AND book != ''"
    if role:
        sql += " AND role = ?"
        params.append(role)
    return [r["ref"] for r in db.execute(sql + " ORDER BY ref", params)]


def _item_refs(db, slot: str | None, levels: list[int] | None) -> list[str]:  # noqa: ANN001
    """Items with at least one block, which is the only kind worth listing.

    37 heroic items have no Property and no Power at all: their whole rule
    is the enhancement bonus and the critical line, both columns, and there
    is nothing for anybody to write. Listing them put finished items in a
    work list.
    """
    where, params = [], []
    if slot:
        where.append("i.slot = ?")
        params.append(slot.lower())
    if levels:
        where.append("i.base_level IN (" + ",".join("?" * len(levels)) + ")")
        params.extend(levels)
    sql = "SELECT DISTINCT i.ref, i.base_level FROM item i JOIN item_block b ON b.item_ref = i.ref"
    if where:
        sql += " WHERE " + " AND ".join(where)
    return [r["ref"] for r in db.execute(sql + " ORDER BY i.base_level, i.ref", params)]


def _feat_refs(db, cls: str | None, general: bool, race: bool) -> list[str]:  # noqa: ANN001
    """Heroic feats, optionally narrowed to one shelf.

    The gate is read off the whole table and not just the heroic slice,
    because a power card carries no prerequisite of its own -- it shares
    its parent's `id` and the parent holds the gate.
    """
    gates = {
        r["id"]: _gate(r["prereq"])
        for r in db.execute("SELECT id, prereq FROM feat WHERE prereq IS NOT NULL")
    }
    out = []
    for row in db.execute(f"SELECT ref, id FROM feat WHERE {HEROIC} ORDER BY id, ref"):
        gate = gates.get(row["id"], "general")
        if cls and gate != cls.lower():
            continue
        if general and gate != "general":
            continue
        if race and gate != "race":
            continue
        out.append(row["ref"])
    return out


def _gate(prereq: str | None) -> str:
    """Which shelf a feat sits on: a class, `race`, or `general`. Class
    outranks race, since a feat gated on both is a class feat one race may
    also take, and filing it under race hides it from the class."""
    leaves = list(_leaves(json.loads(prereq) if prereq else None))
    for leaf in leaves:
        if "class" in leaf:
            return leaf["class"]
    return "race" if any("race" in leaf for leaf in leaves) else "general"


def _leaves(node: dict | None):  # noqa: ANN202
    if not node:
        return
    for joiner in ("all", "any"):
        if joiner in node:
            for child in node[joiner]:
                yield from _leaves(child)
            return
    yield node


def _render(db, ref: str, declared: set[str], include_all: bool) -> str | None:  # noqa: ANN001
    # The new prefixes go first. `comp:` and `cf:` are already here for the
    # same reason: the `p` and `m` branches below are bare first-letter
    # tests, and the day a ref shaped `i601p1` reaches one of them it is
    # read as a power that does not exist.
    if ref.startswith("q"):
        return _term(db, ref)
    alias = re.fullmatch(r"x(\d+)_\d+", ref)
    if alias:
        # **Keyed on the index, where this was a bare `x\d+_\d+` -> terrain.**
        # See `_ALIAS_TABLE`: the number IS the table, so every non-terrain
        # alias ref was being looked up in `terrain`, missing, and answered
        # as "no such row" -- 858 rows of them.
        table = _ALIAS_TABLE.get(int(alias.group(1)), "")
        if table == "terrain":
            return _terrain(db, ref)
        if table == "disease":
            return _disease(db, ref)
        return _alias_spec(db, ref, table) if table else None
    if ref.startswith("b:"):
        row = db.execute(
            "SELECT * FROM build_option WHERE ref = ?", (ref,)
        ).fetchone()
        if row is None:
            return None
        # **The fork is in the header, not the body**, because it is the one
        # thing on a leg that is a number rather than a reference, and a leg
        # states neither ability almost a third of the time -- 8 sections say
        # nothing about one at all and 15 more say something the two readers
        # in `etl/build.py` disagree about. A blank here means *the page did
        # not say*, which is why it is shown as a blank and not guessed. #235.
        fork = ", then ".join(
            filter(None, (row["ability"], row["second"]))
        ) or "fork unstated"
        count = db.execute(
            "SELECT count(*) FROM build_option WHERE class = ?", (row["class"],)
        ).fetchone()[0]
        return (
            f"### {row['ref']}   build option {row['ord'] + 1} of {count}"
            f" of {row['class'].lower()}   ({fork})\n{row['spec']}"
        )
    if ref.startswith("r") and re.fullmatch(r"r\d+", ref):
        row = db.execute("SELECT * FROM race WHERE ref = ?", (ref,)).fetchone()
        if row is None:
            return None
        return f"### {row['ref']}   race   {row['size']}\n{row['spec']}"
    if ref.startswith("rt:"):
        # **Before the `r\d+` test is not enough -- it has to be before `r`
        # alone would do.** `rt:` is excluded from the race branch above by
        # its `fullmatch`, and then nothing claimed it, so every one of the
        # 151 traits fell off the end of this function and came back "no such
        # row" -- including the declared ones, which is what made #415 look
        # like a coverage problem rather than a dispatch one.
        row = db.execute(
            "SELECT * FROM racial_trait WHERE ref = ?", (ref,)
        ).fetchone()
        if row is None:
            return None
        # **The `slug` column is deliberately not printed.** It holds the
        # trait's own printed label for 147 of the 151 rows, so putting it in
        # a brief would hand an author the name this tool exists to withhold.
        # The race ref and the position are the identity; see #433.
        return (
            f"### {row['ref']}   racial trait of {row['race']}"
            f"   (trait {row['ord']})\n{row['spec']}"
        )
    if ref.startswith("i"):
        return _item(db, ref, declared, include_all)
    if ref.startswith("f"):
        return _feat(db, ref)
    if ref.startswith("comp:"):
        row = db.execute("SELECT * FROM companion WHERE ref = ?", (ref,)).fetchone()
        if row is None:
            return None
        return f"### {row['ref']}   {row['kind']}\n{row['spec']}"
    if ref.startswith("cf:"):
        row = db.execute(
            "SELECT * FROM class_feature WHERE ref = ?", (ref,)
        ).fetchone()
        if row is None:
            return None
        build = f" ({row['build']})" if row["build"] else ""
        return f"### {row['ref']}   {row['class']}{build}\n{row['spec']}"
    if ref.startswith("p"):
        row = db.execute("SELECT * FROM power WHERE ref = ?", (ref,)).fetchone()
        if row is None:
            return None
        head = (
            f"### {row['ref']}   {row['class']} level {row['level']}   "
            f"{row['usage']} / {row['action']}"
        )
        kw = json.loads(row["keywords"] or "[]")
        if kw:
            head += f"   keywords: {', '.join(kw)}"
        return f"{head}\n{row['spec']}"

    if ref.startswith("m"):
        # **One ability, asked for by ref.** Same argument as `_item`'s block
        # branch, and the same fix: a bare `m1003a0` used to fall through to
        # the `monster` lookup below, miss, and come back "no such row" -- so
        # the only way to read one ability was to ask for its whole creature
        # and find it by eye. The stat block comes with it, because the
        # numbers are most of what the row needs.
        only = ""
        # The `c<n>` is a conjuration's suffix (#601): a stat block printed
        # inside an item's own entry is `m<item id>c<n>`, so its abilities
        # are `m1932c0a0` and the old `m\d+a\d+` missed every one of them
        # -- 27 abilities readable only by asking for the whole creature.
        if re.fullmatch(r"m\d+(?:c\d+)?a\d+", ref):
            only, ref = ref, ref.rsplit("a", 1)[0]
        row = db.execute("SELECT * FROM monster WHERE ref = ?", (ref,)).fetchone()
        if row is None:
            return None
        out = [_stat_block(row)]
        for a in db.execute(
            "SELECT * FROM monster_power WHERE monster_ref = ? ORDER BY idx", (ref,)
        ):
            if only and a["ref"] != only:
                continue
            # An ability named outright is printed whether or not it is
            # declared: the caller said which row it wanted.
            if not only and not include_all and a["ref"] in declared:
                continue
            kw = json.loads(a["keywords"] or "[]")
            head = (
                f"--- {a['ref']}   {a['section']} / {a['action']} / {a['usage']}"
                + (f" / recharge {a['recharge']}+" if a["recharge"] else "")
                + (f"   keywords: {', '.join(kw)}" if kw else "")
            )
            out.append(f"{head}\n{a['spec']}")
        return "\n\n".join(out)

    return None


#: Which table an `x<N>_<id>` ref belongs to, by the index in the ref.
#:
#: `etl/build.py`'s `_ALIAS_TABLES` mints these -- `x{index}_{id}` -- so the
#: number is the table and nothing else can tell them apart. Mirrored here
#: rather than imported because `scripts/` reaches the built database and
#: never the ETL, which is the seam `db.py` exists to keep.
#:
#: **Everything except `2` used to be read as terrain.** `_render`'s branch
#: was `re.fullmatch(r"x\d+_\d+", ref) -> _terrain(...)`, so a disease, a
#: poison, a background and an associate all went to a table that does not
#: hold them, `_terrain` returned `None`, and `spec.py` answered *"no such
#: row"* for a ref sitting in `game.db`. Measured, that was briefs for
#: **1,003 rows** nobody could be handed:
#:
#:     terrain      145   rendered
#:     background   817   "no such row"
#:     disease       69   "no such row"
#:     associate     88   "no such row"
#:     poison        19   "no such row"
#:
#: `#948` names the disease fifth of this as its step 2, and `#1123` is the
#: precedent for what a missing brief costs: 22 of 24 terrain powers sat
#: unwritten until `_terrain` existed, then landed in a day.
_ALIAS_TABLE = {
    0: "ritual", 1: "deity", 2: "terrain", 3: "trap", 4: "poison",
    5: "disease", 6: "background", 7: "theme", 8: "paragon_path",
    9: "epic_destiny", 10: "associate",
}


def _disease(db, ref: str) -> str | None:  # noqa: ANN001
    """A printed disease, stage by stage. `#948`.

    The header carries the numbers a stage body must not recompute -- the
    two DCs and which skill is rolled -- for the engine component's reason
    that a header is data and a body is code. `dc_shape` is shown because
    the printed tracks are not all the same: a fixed pair of DCs and a
    pair that moves with the stage are different rules, and an author
    reading only the numbers cannot tell which it is looking at.

    `stages` is stated so the brief says how many rows the track wants,
    which is the count `#948`'s step 3 partitions by.
    """
    row = db.execute("SELECT * FROM disease WHERE ref = ?", (ref,)).fetchone()
    if row is None:
        return None
    bits = [f"### {row['ref']}   disease"]
    if row["level"] not in (None, "", "None"):
        bits.append(f"level {row['level']}")
    if row["stages"] not in (None, "", "None"):
        bits.append(f"{row['stages']} stage(s)")
    lines = ["   ".join(bits)]
    gate = []
    if row["check_skills"]:
        gate.append(f"check: {row['check_skills']}")
    if row["improve_dc"] not in (None, "", "None"):
        gate.append(f"improve DC {row['improve_dc']}")
    if row["worsen_dc"] not in (None, "", "None"):
        gate.append(f"worsen DC {row['worsen_dc']}")
    if row["dc_shape"]:
        gate.append(f"({row['dc_shape']})")
    if gate:
        lines.append("   ".join(gate))
    if row["spec"]:
        lines.append("")
        lines.append(row["spec"])
    return "\n".join(lines)


def _alias_spec(db, ref: str, table: str) -> str | None:  # noqa: ANN001
    """The printed text of an alias-table row, for the tables with no brief.

    **A spec is not a brief and this does not pretend to be one.** It is the
    flavour-stripped printed card, which is what an author needs most and
    what `spec.py` was already answering `None` for. A table whose header
    carries numbers worth stating gets its own renderer -- `_terrain` and
    `_disease` do -- and the rest get this rather than *"no such row"*.

    Named per table in the heading so a reader knows which kind of thing it
    is holding, because the ref alone does not say.
    """
    try:
        row = db.execute(
            f"SELECT * FROM {table} WHERE ref = ?", (ref,)
        ).fetchone()
    except Exception:
        return None
    if row is None:
        return None
    keys = set(row.keys())
    lines = [f"### {ref}   {table}"]
    head = [f"{k} {row[k]}" for k in ("level", "kind", "cost", "size")
            if k in keys and row[k] not in (None, "", "None")]
    if head:
        lines[0] += "   " + "   ".join(head)
    if "spec" in keys and row["spec"]:
        lines.append("")
        lines.append(row["spec"])
    elif "skills" in keys and row["skills"]:
        # `background` carries no spec column -- its mechanical half IS the
        # associated skills, which is what `#1078` reads.
        lines.append("")
        lines.append(f"associated skills: {row['skills']}")
    return "\n".join(lines)


def _terrain(db, ref: str) -> str | None:  # noqa: ANN001
    """A printed terrain feature or terrain power. `#1123`.

    **There was no door to these at all**, which is why 22 of the 24
    printed terrain powers are unwritten: an authoring agent could not get
    a brief, so `spec.py` answered "no such row" for a ref that is sitting
    in `game.db`. Same shape as `_features`' own note about class features
    being readable only as numbers.

    The header carries what the body must not recompute -- the skill and
    band of the gate, the attack line, the action and the number of uses --
    because a row's decorator is read by the UI and the AI policy without
    running anything, which is the engine component's *"header is data,
    body is code"*.

    `check_dc` is shown only when the page prints a flat number. A band
    without one means the DC comes off the level table, and printing a
    `None` there invites an author to write a literal where the table
    should decide. Same for `attack_flat` against `attack_level`.
    """
    row = db.execute("SELECT * FROM terrain WHERE ref = ?", (ref,)).fetchone()
    if row is None:
        return None
    bits = [f"### {row['ref']}   {row['kind']}"]
    if row["action"]:
        bits.append(row["action"])
    if row["uses"]:
        bits.append(f"{row['uses']} use(s)")
    if row["usage"]:
        bits.append(row["usage"])
    head = "   ".join(bits)
    lines = [head]
    if row["check_skill"]:
        gate = f"check: {row['check_skill']}"
        if row["check_band"]:
            gate += f" ({row['check_band']})"
        if row["check_dc"] not in (None, "", "None"):
            gate += f" DC {row['check_dc']}"
        lines.append(gate)
    if row["attack_level"] not in (None, "", "None") or row["defence"]:
        atk = "attack:"
        if row["attack_flat"] not in (None, "", "None"):
            atk += f" +{row['attack_flat']}"
        elif row["attack_level"] not in (None, "", "None"):
            atk += f" level {row['attack_level']}"
        if row["defence"]:
            atk += f" vs. {row['defence']}"
        lines.append(atk)
    if row["damage"] or row["damage_tier"] not in (None, "", "None", "0", 0):
        dmg = f"damage: {row['damage']}" if row["damage"] else (
            f"damage: tier {row['damage_tier']}")
        if row["damage_type"]:
            dmg += f" {row['damage_type']}"
        lines.append(dmg)
    if row["requirement"]:
        lines.append(f"requirement: {row['requirement']}")
    if row["effect"]:
        lines.append(f"effect: {row['effect']}")
    return "\n".join([*lines, row["spec"] or ""])


def _term(db, ref: str) -> str | None:  # noqa: ANN001
    """A prerequisite clause the parser could not reduce to a mechanic.

    Its text is a deity, a campaign setting's background or a bit of
    publisher's prose, and it is the one thing in the database that may
    never be printed. What can be said is that it exists, what kind of
    thing it is, and how many feats are waiting on it -- which is enough
    to decide whether it is worth building the feature that would answer
    it, and that is the only decision it is wanted for.
    """
    row = db.execute("SELECT * FROM prereq_term WHERE ref = ?", (ref,)).fetchone()
    if row is None:
        return None
    return (
        f"### {row['ref']}   prerequisite term   {row['kind']}   "
        f"asked by {row['uses']} feat{'s' if row['uses'] != 1 else ''}\n"
        "(its text is a printed name and is not printed)"
    )


def _item(db, ref: str, declared: set[str], include_all: bool) -> str | None:  # noqa: ANN001
    """One item's loaded columns, then each block still to be written.

    A block ref asked for by itself gets the same columns above it. The
    numbers are most of what a block needs -- whether the thing is a
    weapon or a neck slot decides half of what its Property can mean --
    and an author handed `i601x1` alone would have gone looking.
    """
    block = None
    if not re.fullmatch(r"i\d+", ref):
        block = db.execute("SELECT * FROM item_block WHERE ref = ?", (ref,)).fetchone()
        if block is None:
            return None
        ref = block["item_ref"]
    row = db.execute("SELECT * FROM item WHERE ref = ?", (ref,)).fetchone()
    if row is None:
        return None
    if block is not None:
        return f"{_item_head(db, row)}\n\n{_block(block)}"

    blocks = db.execute(
        "SELECT * FROM item_block WHERE item_ref = ? ORDER BY idx", (ref,)
    ).fetchall()
    left = [b for b in blocks if include_all or b["ref"] not in declared]
    if blocks and not left:
        return ""
    out = [_item_head(db, row)]
    if row["spec"]:
        out.append(row["spec"])
    out += [_block(b) for b in left]
    return "\n\n".join(out)


def _item_head(db, row) -> str:  # noqa: ANN001
    """The columns, which are loaded from the database and never hand-written.

    The exact analogue of `_stat_block` and it exists for the same reason:
    everything here is already applied by `engine/equipment.py`, so a block
    that restates "+1 to attack and damage" in its body has written the
    bonus twice.

    Only the rungs inside the heroic tier are printed. The ladder runs to
    level 26 and the six rungs of a common weapon filled the line, burying
    the two an author writing heroic content can be handed.
    """
    base = json.loads(row["base"] or "[]")
    lines = [
        f"### {row['ref']}   {row['slot'] or row['category'].lower()}   "
        f"heroic {row['base_level']}{'+' if row['scaling'] else ''}"
        + (f"   {' or '.join(base)}" if base else "")
    ]
    steps = db.execute(
        "SELECT level, plus, cost FROM item_step WHERE ref = ? AND level <= ? "
        "ORDER BY level",
        (row["ref"], MAX_ITEM_LEVEL),
    ).fetchall()
    if steps:
        lines.append("   ".join(_rung(s) for s in steps))
    bonus = []
    if row["enh_to"]:
        bonus.append(f"enhancement: {ENHANCES.get(row['enh_to'], row['enh_to'])}")
    # Four pages print `Critical: None`, and the column holds it verbatim.
    # Printed as-is it reads as a parser that returned nothing.
    if row["crit"] and row["crit"] != "None":
        bonus.append(f"crit: {row['crit']}")
    if bonus:
        lines.append("   ".join(bonus))
    lines.append("(these load from game.db -- do not hand-write them)")
    return "\n".join(lines)


def _rung(step) -> str:  # noqa: ANN001
    """23 heroic ladders have no enhancement bonus at all -- three levels,
    three prices, an empty plus column -- so the plus is printed only
    where there is one, rather than as a `+0` nobody should write."""
    plus = f"+{step['plus']} @ " if step["plus"] else ""
    return f"{plus}level {step['level']} ({step['cost']:,} gp)"


def _block(row) -> str:  # noqa: ANN001
    kw = json.loads(row["keywords"] or "[]")
    parts = [row["kind"], row["usage"], row["action"]]
    head = f"--- {row['ref']}   " + " / ".join(p for p in parts if p)
    if kw:
        head += f"   keywords: {', '.join(kw)}"
    return f"{head}\n{row['spec']}"


def _feat(db, ref: str) -> str | None:  # noqa: ANN001
    """A feat's gate and its Benefit, and not one word about either.

    The gate is the column, not the prose: `chargen.meets` walks the same
    tree, so anything shown here is something the engine can already
    enforce and nothing the author has to restate. A clause shown as `q17`
    is one the parser could not read -- the author learns that a condition
    exists and never learns what it says, which is the whole arrangement.

    **The category is shown, and it is a rule rather than a name.** The
    page prints it in brackets after the feat's name --
    `[Arena Fighting]`, `[Lesser Style]`, `[Domain]` -- and it decides
    whether two feats may apply to the same power: one Arena Fighting, one
    Lesser Style, any number of unbracketed. Under #550 an author writes
    those clauses into the power as one `if`/`elif` chain **per
    category**, so without this line the grouping cannot be derived from
    anything in the brief at all.

    It was not derivable from `game.db` either until #557: `spec` starts
    the stored text at "Benefit :", so the title line was dropped and the
    column did not exist. The main session inferred the grouping from the
    books a feat came from and the last word of its printed name instead,
    and both are wrong -- feats printed "... Style" are `[Arena Fighting]`
    in one book and unbracketed in another. Four of the first five rows
    migrated came out wrong with it.
    """
    row = db.execute("SELECT * FROM feat WHERE ref = ?", (ref,)).fetchone()
    if row is None:
        return None
    card = ref != f"f{row['id']}"
    gate = row
    if card:
        # A card's gate lives on the parent, which is why `prereq` here is
        # null: counting it twice would have doubled every opaque clause.
        gate = db.execute(
            "SELECT * FROM feat WHERE ref = ?", (f"f{row['id']}",)
        ).fetchone() or row
    head = [f"### {row['ref']}", row["tier"].lower() or "untiered"]
    if card:
        head.append(f"card of f{row['id']}")
    if row["category"]:
        head.append(f"category: [{row['category']}]")
    tree = json.loads(gate["prereq"]) if gate["prereq"] else None
    if tree:
        head.append(f"requires: {_requires(tree, top=True)}")
    if gate["unparsed"]:
        head.append(f"unparsed: {gate['unparsed']}")
    return "   ".join(head) + "\n" + re.sub(r"^Benefit\s*:\s*", "", row["spec"])


def _requires(node: dict, top: bool = False) -> str:
    """The prerequisite tree on one line. `&` is all of, `|` is any of.

    The connective is the difference between two gates the prose spells
    the same way -- `Fighter or Warlord` against `Fighter, Dex 13` -- so
    it is kept, and an `any` nested in an `all` is bracketed rather than
    run together.
    """
    for joiner, sep in (("all", " & "), ("any", " | ")):
        if joiner in node:
            inner = sep.join(_requires(child) for child in node[joiner])
            return inner if top else f"({inner})"
    return _atom(node)


def _atom(node: dict) -> str:
    """One leaf. Every shape here is an id, a number, or a word the engine
    already says out loud -- `etl/feat.py` builds them that way precisely so
    this function cannot print a name."""
    if "ability" in node:
        return f"{node['ability']}>={node['min']}"
    if "level" in node:
        return f"level>={node['level']}"
    if "class" in node:
        build = node.get("build")
        return f"class {node['class']}" + (f" ({build})" if build else "")
    if "race" in node:
        return f"race {node['race']}"
    if "ref" in node:
        return f"has {node['ref']}"
    if "skill" in node:
        return f"trained {node['skill']}"
    if "source" in node:
        return f"{node['source']} class"
    if "weapon_prof" in node:
        return f"proficient {node['weapon_prof']}"
    if "term" in node:
        return node["term"]
    return "?"


def _stat_block(row) -> str:  # noqa: ANN001
    """The numbers, which are loaded from the database and never hand-written.

    Printed here only so whoever is writing the abilities can see what they
    are working with -- an attack line that reads `+6 vs. AC` makes more sense
    beside a Strength of 14.
    """
    scores = json.loads(row["scores"] or "{}")
    modes = json.loads(row["modes"] or "{}")
    tags = [t for t in (row["role"], row["size"], row["origin"], row["kind"]) if t]
    for flag in ("minion", "elite", "solo", "leader"):
        if row[flag]:
            tags.append(flag)
    lines = [
        f"### {row['ref']}   level {row['level']}   {', '.join(tags)}",
        f"HP {row['hp']}   AC {row['ac']}  Fort {row['fort']}  "
        f"Ref {row['ref_def']}  Will {row['will']}   Init {row['initiative']:+d}",
        f"Speed {row['speed']}"
        + (f" ({', '.join(f'{k} {v}' for k, v in modes.items())})" if modes else "")
        + "".join(f" ({walk} walk)" for walk in json.loads(dict(row).get("walks") or "[]")),
        "  ".join(f"{k.title()} {v}" for k, v in scores.items()),
    ]
    for label, key in (("Resist", "resist"), ("Vulnerable", "vulnerable")):
        values = json.loads(row[key] or "{}")
        if values:
            lines.append(f"{label} " + ", ".join(f"{v} {k}" for k, v in values.items()))
    besides = json.loads(row["standing"] or "{}")
    if besides.get("insubstantial"):
        lines.append("Insubstantial (the loader lays it)")
    if besides.get("variable"):
        lines.append(f"Resist {besides['variable']} variable, {besides['uses']}/encounter "
                     "(the loader lays it)")
    immune = json.loads(row["immune"] or "[]")
    if immune:
        lines.append("Immune " + ", ".join(immune))
    saves = json.loads(row["saves"] or "{}")
    if saves:
        lines.append("Saving Throws " + ", ".join(
            f"{v:+d}" + ("" if k == "all" else f" against {k}")
            for k, v in saves.items()))
    if row["action_points"]:
        lines.append(f"Action Points {row['action_points']}")
    lines.append("(these numbers load from game.db -- do not hand-write them)")
    return "\n".join(lines)


if __name__ == "__main__":
    raise SystemExit(main())
