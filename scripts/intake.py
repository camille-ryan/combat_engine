"""Build the second arm's skeleton for a module, and say what it dropped.

    uv run scripts/intake.py keep                 one module
    uv run scripts/intake.py --all                every module on disk
    uv run scripts/intake.py keep --dry           report, write nothing

The skeleton is a complete, valid, thin module: every heading is either a
`roleplay` scene, folded into the scene above it, or recorded in
`discards.jsonl` with a rule, the evidence, and a route. Those three are
exhaustive, and this prints the arithmetic so a reader can check that.

`src/combat_engine/story/intake.py` is the design and
`plans/20261212-streaming-import.md` is why there are two import paths.

**The build half is not a gate and cannot be one.** It reads `modules/`,
which is git-ignored and absent on a fresh clone -- the same reason
`converted.py` and `beats.py` are not in `check.py`. Exit 3 is
nothing-in-scope, never a false 0.

**`--check-table` is a gate**, and is registered in `check.py` as `intake`.
It reads no module at all: it asks whether the enricher's mirror of the
loader's per-kind forbidden-field table still agrees with the loader, which
is the one thing here that can silently stop a live campaign loading.
"""
from __future__ import annotations

import argparse
import collections
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from combat_engine.db import ROOT
from combat_engine.story import intake
from combat_engine.story import module as mod
from combat_engine.story.importer import Heading

MODULES = ROOT / "modules"

#: Nothing to measure. Distinct from a clean run, so a missing `modules/`
#: can never read as a pass.
NOTHING_IN_SCOPE = 3


def outline_of(folder: Path) -> tuple[list[Heading], int]:
    """The stored outline and the page count, as the importer left them."""
    raw = json.loads((folder / "outline.json").read_text())
    pages = len(list((folder / "pages").glob("*.txt")))
    return [Heading(title=h["title"], depth=h["depth"], page=h["page"])
            for h in raw], pages


def build(folder: Path, *, dry: bool, say: bool = True) -> dict:
    """Skeleton one module and prove it loads. Returns the counts."""
    outline, pages = outline_of(folder)
    built = intake.skeleton(folder.name, outline, pages)

    routes: collections.Counter = collections.Counter(
        d.route for d in built.discards)
    row = {
        "module": folder.name,
        "pages": pages,
        "headings": len(outline),
        "scenes": built.scenes,
        "folded": built.folded,
        "discards": len(built.discards),
        "collisions": built.collisions,
        "routes": dict(routes),
        "loads": "",
    }
    # **Reconciled, not asserted.** Every heading is a scene, folded, or a
    # discard; if these do not add up the walk has lost something and the
    # whole point of the ledger is gone.
    total = built.scenes + built.folded + len(built.discards)
    row["reconciles"] = total == len(outline)

    # **Parsed in memory, always, and written only when asked.** The first
    # version checked loadability only on the write path, so `--dry` skipped
    # the check and the summary still said every skeleton loads -- a clean
    # negative reported by a branch that never ran. `parse` takes the dict,
    # so there is no reason for the two to be coupled.
    target = intake.where(folder.name) / "module.view.json"
    try:
        loaded = mod.parse(built.module, target)
        row["loads"] = f"ok, {len(loaded.scenes)} scenes"
    except mod.ModuleError as exc:
        lines = str(exc).splitlines()
        row["loads"] = "REFUSED: " + (lines[1] if len(lines) > 1
                                      else lines[0])
    if not dry:
        intake.write(built, folder.name)
    if say:
        print(f"  {row['module']:<16} {row['headings']:>4} headings  "
              f"{row['scenes']:>4} scenes  {row['folded']:>4} folded  "
              f"{row['discards']:>4} dropped  "
              f"{'reconciles' if row['reconciles'] else 'MISMATCH':<10} "
              f"{row['loads']}", flush=True)
    return row


def enrich_run(folders: list[Path], count: int, *, no_llm: bool) -> int:
    """Enrich the first `count` scenes of each module, in play order."""
    from combat_engine.story import llm

    classify = None
    if not no_llm:
        role = llm.Role(model="qwen2.5:7b-instruct", temperature=0.0,
                        max_tokens=200, num_ctx=8192, seed=7)
        why = llm.reachable(role)
        if why:
            # **Reported as a skip and counted, never a quiet downgrade.**
            # `story/CLAUDE.md`: an instrument that needs a network goes red
            # for the wrong reason, and a quiet skip is not a check.
            print(f"SKIP the model half: {why}")
            print("Falling back to --no-llm, which takes only what the "
                  "page states. Say so when reporting the run.")
            no_llm = True
        else:
            classify = intake.classifier(role)

    worked = 0
    for folder in folders:
        view = intake.where(folder.name) / "module.view.json"
        if not view.exists():
            print(f"  {folder.name:<16} no skeleton yet -- build it first")
            continue
        loaded = mod.load(str(view))
        order, at = [], loaded.start
        while at and len(order) < count:
            order.append(at)
            nxt = loaded.scenes[at].exits
            at = nxt[0] if nxt else ""
        got = intake.enrich(folder.name, order, classify=classify)
        kinds: collections.Counter = collections.Counter()
        after = mod.load(str(view))
        for sid in got["published"]:
            kinds[after.scenes[sid].kind] += 1
        print(f"  {folder.name:<16} {len(got['published']):>3} published  "
              f"{len(got['discards']):>3} recorded  "
              f"{dict(kinds)}"
              + (f"  REFUSED: {got['refused']}" if got["refused"] else ""))
        worked += bool(got["published"])
    if not worked:
        print("nothing was enriched.")
        return NOTHING_IN_SCOPE
    print(f"\nmodel: {'not used (--no-llm)' if no_llm else 'local 7B'}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("module", nargs="?", default="")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--dry", action="store_true",
                    help="report, write nothing")
    ap.add_argument(
        "--enrich", type=int, default=0, metavar="N",
        help="enrich the first N scenes in play order, using the local "
        "model to set each scene's kind. Needs a served model",
    )
    ap.add_argument(
        "--no-llm", action="store_true",
        help="with --enrich, take only what the page already states: the "
        "read-aloud prose and a roster matched by regex. Load-bearing, "
        "not a fallback",
    )
    ap.add_argument(
        "--check-prompt", action="store_true",
        help="do the classifier's prompt and its schema name the same "
        "kinds. Needs no model and no modules/, so this half is a gate",
    )
    ap.add_argument(
        "--check-table", action="store_true",
        help="does the enricher's per-kind forbidden-field mirror still "
        "agree with the loader. Needs no modules/, so this half is a gate",
    )
    args = ap.parse_args()

    if args.check_prompt:
        bad = intake.agrees_with_prompt()
        if bad:
            print(f"{len(bad)} disagreement(s) between the classifier's "
                  f"prompt and its schema:")
            for line in bad:
                print(f"  {line}")
            print("A kind the schema offers and the prompt never describes "
                  "is a choice the model is given and never told about.")
            return 1
        kinds = list(intake.CLASSIFY_SCHEMA["properties"]["kind"]["enum"])
        print(f"the classifier's prompt and schema name the same "
              f"{len(kinds)} kind(s): {', '.join(kinds)}")
        return 0

    if args.check_table:
        # **The one part of this arm that can be a gate.** It reads no
        # module, so it runs on a fresh clone -- and it is the check that
        # catches `module._as_scene`'s table being edited out from under
        # the enricher's mirror of it.
        bad = intake.agrees_with_loader()
        pairs = sum(len(v) for v in intake.REFUSES.values())
        if bad:
            print(f"{len(bad)} disagreement(s) between intake.REFUSES and "
                  f"the loader:")
            for line in bad:
                print(f"  {line}")
            print("An enricher writing a field the loader refuses stops a "
                  "live campaign loading. Fix the mirror.")
            return 1
        print(f"intake.REFUSES agrees with the loader both ways "
              f"({pairs} refusals listed, "
              f"{len(intake.REFUSES) * len(intake._PROBE)} pairs probed).")
        return 0

    if not MODULES.exists():
        print(f"{MODULES} is missing -- nothing to build.")
        return NOTHING_IN_SCOPE
    if args.all:
        folders = [p for p in sorted(MODULES.iterdir())
                   if (p / "outline.json").exists()]
    elif args.module:
        folders = [MODULES / Path(args.module).name]
        if not (folders[0] / "outline.json").exists():
            print(f"{folders[0]}/outline.json is missing. Run "
                  f"`play.py --import <file> --id {args.module}` first.")
            return NOTHING_IN_SCOPE
    else:
        print("name a module, or --all.")
        return NOTHING_IN_SCOPE
    if not folders:
        print("no module on disk carries an outline.")
        return NOTHING_IN_SCOPE

    if args.enrich:
        return enrich_run(folders, args.enrich, no_llm=args.no_llm)

    rows = [build(f, dry=args.dry) for f in folders]

    heads = sum(r["headings"] for r in rows)
    scenes = sum(r["scenes"] for r in rows)
    folded = sum(r["folded"] for r in rows)
    dropped = sum(r["discards"] for r in rows)
    print(f"\n  {'TOTAL':<16} {heads:>4} headings  {scenes:>4} scenes  "
          f"{folded:>4} folded  {dropped:>4} dropped")

    routes: collections.Counter = collections.Counter()
    for r in rows:
        routes.update(r["routes"])
    print("\nwhere the dropped material should go:")
    for route, n in routes.most_common():
        print(f"  {route:<14} {n:>4}")

    bad = [r for r in rows if not r["reconciles"]]
    refused = [r for r in rows if r["loads"].startswith("REFUSED")]
    unknown = routes.get("unknown", 0)
    print()
    if bad:
        print(f"{len(bad)} module(s) do not reconcile: a heading was lost "
              f"between the scene list, the folded blocks and the ledger.")
    if refused:
        print(f"{len(refused)} skeleton(s) will not load. A skeleton that "
              f"does not load is not a skeleton.")
    if unknown:
        print(f"{unknown} dropped heading(s) have route 'unknown' -- "
              f"recorded, with no rule that claims to know where they go.")
    if not bad and not refused:
        print(f"every skeleton loads and every heading is accounted for "
              f"({scenes} scenes, {folded} folded, {dropped} recorded).")
    return 1 if (bad or refused) else 0


if __name__ == "__main__":
    raise SystemExit(main())
