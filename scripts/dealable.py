"""Which feat rows can the dealer actually produce?

Every other instrument asks whether a row is **written** or **marked**.
None asks whether a character can ever **hold** it:

    audit.py     does it fire -- on a board that HAND-GRANTS it
    blocked.py   does it carry a todo=/dropped=
    todo.py      are its markers still true
    written.py   does a body exist
    legs.py      can every build leg be dealt

So a row can be written, unmarked, audited green, and unreachable in play.
This walks the dealer's own doors -- `chargen.loadout` and
`choices.legal_feats` -- and reports which feats reach a legal pool.

**It calls the dealer rather than re-deriving its test**, and that is the
whole design. `legs.py` records the same rule, and `#1415` is what happens
when it is broken: measuring `choices._legal_feats(...)` directly with
`taken=()` produced a confident "1,221 feats can never be dealt", which was
wrong and had to be retracted. The real caller `chargen.feats_for` passes the
character's powers as `taken`, and `loadout` returns its `cf:` rows among
them, so prerequisites naming a class feature or a power resolve normally.

**"Never offered" is always relative to a spread**, so the spread is printed
with the result and never implied. A feat wanting a particular chassis *and*
a particular race is narrow, not broken, and a census that does not say what
it sampled is the shape of the number that had to be withdrawn.

A **ledger, not a gate**: coverage moves with every chargen and content
change, so a check that reddens on ordinary progress gets routed around.
`triage.py --drift` and `localise.py --drift` are kept out of `check.py` for
exactly this reason.

    uv run scripts/dealable.py              the default spread
    uv run scripts/dealable.py --races      add a pass over every race
    uv run scripts/dealable.py --show 40    list some never-offered refs
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

HEROIC = (1, 4, 8, 10)


def _spread(races: bool) -> list[tuple[str, int, str, str, str]]:
    """Every `(class, level, chassis, leg, race)` this run will deal.

    Chassis and leg are enumerated because they decide which class features a
    character holds -- measured, **693 of 827 `cf:` rows are chassis-tied** --
    so a spread over classes alone would under-report by construction.
    """
    from combat_engine import chargen

    out: list[tuple[str, int, str, str, str]] = []
    for cls in sorted(chargen.CLASSES):
        chassis_list = chargen.declared_chassis(cls) or ("",)
        for chassis in chassis_list:
            legs = chargen.legs_for(cls, chassis) or ()
            names = [b.name for b in legs] or [""]
            for leg in names:
                for level in HEROIC:
                    out.append((cls, level, chassis, leg, ""))
    if races:
        from combat_engine import db

        every = [r[0] for r in db.game().execute("select distinct ref from race")]
        for cls in sorted(chargen.CLASSES):
            for race in every:
                out.append((cls, 10, "", "", race))
    return out


def _offered(spread: list[tuple[str, int, str, str, str]]) -> set[str]:
    """The union of every legal feat pool across the spread."""
    from random import Random

    from combat_engine import chargen
    from combat_engine.chargen import choices

    seen: set[str] = set()
    # **`Build`, not `object`.** Annotated `dict[str, object]` the values
    # came back as `object`, so `loadout` and `legal_feats` -- both
    # declared `Build | None` -- rejected every call made from this
    # table. `chargen.legs_for` answers `tuple[Build, ...]`, so the
    # narrower type is simply the true one. #1277.
    legs_by: dict[tuple[str, str], dict[str, chargen.Build]] = {}
    for cls, level, chassis, leg, race in spread:
        key = (cls, chassis)
        if key not in legs_by:
            legs_by[key] = {b.name: b for b in (chargen.legs_for(cls, chassis) or ())}
        # **`is not None`, not `or`.** Both halves are properly typed --
        # `legs_for -> tuple[Build, ...]` and `build_of -> Build` -- and
        # the `or` was the only thing making this `~AlwaysFalsy | Build`,
        # which `loadout` and `legal_feats` reject against their declared
        # `Build | None`. Three diagnostics from one operator, and the
        # explicit form is what the code means anyway: a named leg if the
        # chassis has one, the class's default if not. #1277.
        found = legs_by[key].get(leg)
        build = found if found is not None else chargen.build_of(cls)
        try:
            powers = list(chargen.loadout(cls, level, build, who_chassis=chassis) or [])
        except TypeError:
            powers = list(chargen.loadout(cls, level, build) or [])
        except Exception:
            powers = []
        # **The forks the hand implies, as `spawn` now passes them.**
        # `#1427`: 166 heroic feats print a prerequisite naming a
        # sub-option of a class feature, and `loadout` returns no `cf:…s<N>`
        # ref at all -- a fork is recorded under `option:` rather than put
        # in the hand. So this census asked about a character whose forks
        # did not exist and reported every one of those feats unreachable.
        #
        # Mirrors the dealer rather than guessing: the same
        # `_build_options` call on the same stream, and the fork recovered
        # the same way (`c[c.rindex(":cf:") + 1:]`, cut at the LAST `:cf:`
        # because both halves of `option:{parent}:{value}` carry colons).
        forks: list[str] = []
        try:
            opts = chargen._build_options(
                list(powers), Random(f"{cls}:build-option"), getattr(build, "name", ""))
            forks = [c[c.rindex(":cf:") + 1:] for c in opts if ":cf:" in c]
        except Exception:
            forks = []
        try:
            seen |= set(choices.legal_feats(cls, level, build, race,
                                            taken=[*powers, *forks]))
        except Exception:
            continue
    return seen


def _item_blocks(seeds: int) -> set[str]:
    """Every item **block** the treasure dealer hands out across the spread.

    The unit of work for an item is a block (`i601p1`, `i601x1`) and not the
    item, so the census counts blocks -- which is also what `REGISTRY` holds.
    `chargen.treasure` returns `Magic` rows whose `powers` tuple *is* the
    block list, so this reads the dealer's own output rather than inferring
    from the `item` table.

    Seeded rather than enumerated, because treasure is drawn and not chosen:
    there is no (class, level) key that names a parcel. So the honest knob is
    how many seeds were tried, and it is reported.
    """
    from random import Random

    from combat_engine import chargen

    out: set[str] = set()
    for cls in sorted(chargen.CLASSES):
        for level in HEROIC:
            # `skills` is declared `tuple[str, ...]`; a `frozenset()` was
            # iterable and therefore worked, which is how it survived.
            who = chargen.Character(cls=cls, level=level, build="", race="",
                                    skills=(), worships="")
            for seed in range(seeds):
                try:
                    parcels = chargen.treasure(who, Random(seed))
                except Exception:
                    continue
                for magic in parcels:
                    out |= set(getattr(magic, "powers", ()) or ())
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--races", action="store_true",
                    help="add a pass over every race at level 10")
    ap.add_argument("--show", type=int, default=0,
                    help="list this many never-offered refs")
    ap.add_argument("--items", type=int, default=0, metavar="SEEDS",
                    help="also census item blocks, over this many treasure seeds")
    args = ap.parse_args(argv)

    import combat_engine.content  # noqa: F401  registers the rows
    from combat_engine.engine.dsl import REGISTRY

    declared = {r for r, p in REGISTRY.items()
                if r.startswith("f") and not p.todo and not p.dropped}
    spread = _spread(args.races)
    seen = _offered(spread)
    offered = seen & declared
    never = declared - seen

    print(f"  spread            {len(spread)} (class, level, chassis, leg, race) "
          f"combinations, levels {HEROIC}"
          + (", every race at 10" if args.races else ", race unset"))
    print(f"  declared feats    {len(declared)}  (written, unmarked)")
    print(f"  offered at least once {len(offered)}")
    print(f"  never offered     {len(never)}")
    if declared:
        print(f"  coverage          {100 * len(offered) / len(declared):.1f}%")
    if args.show and never:
        print()
        print(f"  a sample of never-offered, {min(args.show, len(never))} of {len(never)}:")
        print("   ", " ".join(sorted(never)[:args.show]))

    if args.items:
        blocks = {r for r, p in REGISTRY.items()
                  if r.startswith("i") and not p.todo and not p.dropped}
        dealt = _item_blocks(args.items) & blocks
        print()
        from combat_engine import chargen as _cg
        print(f"  ITEM BLOCKS, {len(_cg.CLASSES)} classes x {len(HEROIC)} levels"
              f" x {args.items} treasure seed(s)")
        print(f"    declared blocks   {len(blocks)}  (written, unmarked)")
        print(f"    dealt at least once {len(dealt)}")
        print(f"    never dealt       {len(blocks) - len(dealt)}")
        if blocks:
            print(f"    coverage          {100 * len(dealt) / len(blocks):.1f}%")
        print("    Treasure is DRAWN, not chosen, so this number rises with")
        print("    the seed count and never settles -- it is a sampling floor.")
    print()
    print("  A ledger, not a gate. 'Never offered' is relative to the spread")
    print("  above: a feat wanting a particular chassis AND race is narrow,")
    print("  not broken. Widen the spread before calling anything unreachable.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
