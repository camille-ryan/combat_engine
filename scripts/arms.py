"""Score the two module importers against the same pages, and compare.

    uv run scripts/arms.py --score old --json logs/arms/old.json
    uv run scripts/arms.py --score new --json logs/arms/new.json
    uv run scripts/arms.py --compare logs/arms/old.json logs/arms/new.json

`old` is `importer.py` plus a hand conversion: `modules/<id>/module.json`.
`new` is `intake.py`'s skeleton and enricher: `modules/<id>/v2/module.view.json`.
Both are scored against the **same** `pages/` and `outline.json`, which is
the only way the numbers mean anything relative to each other.

Four metrics, which are Camille's four:

| | |
|---|---|
| time to playable | seconds from the stored pages to a module that loads |
| page coverage | share of text-carrying pages inside some scene's range |
| fidelity residue | `converted.py`'s printed-checks-with-no-row, per arm |
| discard justification | share of dropped material carrying a reason |

**Not a gate, and it cannot be one.** It reads `modules/`, which is
git-ignored and absent on a fresh clone -- the same reason `converted.py`
and `beats.py` are not in `check.py`, and every legitimate conversion edit
moves every figure here. Exit 3 is nothing-in-scope, never a false 0.

**Labels, never names.** Modules are reported as `A`-`F` in the
alphabetical order of their folders, because two of the six folder slugs on
this machine are fragments of printed titles and `leaks.py` flags them in a
tracked file. The mapping is local and reproducible; it is not written down
here.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from combat_engine.db import ROOT
from combat_engine.story import intake
from combat_engine.story import module as mod
from combat_engine.story.importer import Heading

MODULES = ROOT / "modules"
NOTHING_IN_SCOPE = 3

#: Below this many pages a share is not worth reporting as a percentage.
#: `beats.py`'s own guard, for the same reason: a move on a denominator of
#: three is not a move.
THIN = 8

#: `converted.py`'s summary line. Parsed rather than re-implemented, so the
#: two instruments cannot disagree about what a printed check is.
#:
#: **Matched strictly and reported as missing when it does not match**, so a
#: change to that line shows up as a gap rather than as a zero. A silently
#: zeroed metric is the fault `scripts/CLAUDE.md` opens with.
SUMMARY = re.compile(
    r"(\d+) scene\(s\), (\d+) printed check\(s\); missing (\d+)")


def labels() -> dict[str, str]:
    """`folder name -> A..F`, alphabetical. Never printed with the name."""
    folders = sorted(p.name for p in MODULES.iterdir()
                     if p.is_dir() and (p / "outline.json").exists())
    return {name: chr(ord("A") + i) for i, name in enumerate(folders)}


def texty_pages(module_id: str) -> set[int]:
    """Pages carrying 200+ characters. The denominator for coverage."""
    folder = MODULES / module_id / "pages"
    out = set()
    for page in folder.glob("*.txt"):
        if len(page.read_text(errors="replace").strip()) >= 200:
            out.add(int(page.stem))
    return out


def covered_pages(module_id: str, scenes: list[dict]) -> tuple[set[int], str]:
    """Pages some scene covers, and **how that was worked out**.

    The two arms do not store this the same way and the difference is not
    cosmetic: a hand-converted `module.json` carries **no** `_pages` at all
    -- measured, 0 of 184 scenes across the six -- so reading the field
    reports 0% coverage for the old arm and reads exactly like the old
    importer covering nothing.

    `converted.ranges_for` is what that instrument uses: it re-derives each
    scene's range from the outline at run time. So the field is preferred
    where it exists and the derivation is the fallback, and **which one was
    used is returned and printed**, because a metric computed two ways is a
    confound and has to be visible rather than buried.
    """
    out: set[int] = set()
    stated = sum(1 for s in scenes if str(s.get("_pages", "")).strip())
    if stated:
        for scene in scenes:
            lo, _, hi = str(scene.get("_pages", "")).partition("-")
            if lo.isdigit():
                out.update(range(int(lo), int(hi or lo) + 1))
        return out, "_pages"
    import converted
    ranges = converted.ranges_for(module_id)
    for scene in scenes:
        got = ranges.get(scene.get("id", ""))
        if got:
            out.update(range(got[0], got[1] + 1))
    return out, "outline"


def residue(module_id: str, module_file: Path | None) -> dict:
    """`converted.py`'s numbers for one candidate. Shelled out deliberately."""
    argv = [sys.executable, str(Path(__file__).parent / "converted.py"),
            module_id]
    if module_file is not None:
        argv += ["--file", str(module_file)]
    try:
        got = subprocess.run(argv, capture_output=True, text=True,
                             timeout=600)
    except subprocess.TimeoutExpired:
        return {"matched": False, "why": "converted.py timed out"}
    found = SUMMARY.search(got.stdout)
    if not found:
        return {"matched": False,
                "why": "converted.py printed no summary line"}
    scenes, printed, missing = (int(g) for g in found.groups())
    return {"matched": True, "scenes": scenes, "printed": printed,
            "missing": missing,
            "carried": printed - missing}


def score_old(module_id: str) -> dict:
    """The hand conversion. Time to playable is not measurable for it."""
    live = MODULES / module_id / "module.json"
    if not live.exists():
        return {"present": False, "why": "no module.json"}
    raw = json.loads(live.read_text())
    scenes = raw.get("scenes", [])
    texty = texty_pages(module_id)
    kinds: dict[str, int] = {}
    for scene in scenes:
        kinds[scene.get("kind", "?")] = kinds.get(scene.get("kind", "?"), 0) + 1
    seen, how = covered_pages(module_id, scenes)
    return {
        "present": True,
        "how": how,
        "scenes": len(scenes),
        "kinds": kinds,
        "pages_texty": len(texty),
        "pages_covered": len(texty & seen),
        # **A hand conversion has no measurable time to playable**, which is
        # the honest answer rather than a large number: the work was a
        # person reading, over days, and the draft it started from has never
        # loaded at all. Reported as absent so the comparison cannot quietly
        # treat it as zero.
        "seconds_to_playable": None,
        "discards_total": 0,
        "discards_with_reason": 0,
        "discards_unknown": 0,
        "has_ledger": False,
        "residue": residue(module_id, None),
    }


def score_new(module_id: str) -> dict:
    """The second arm, rebuilt from the stored pages and timed."""
    outline_file = MODULES / module_id / "outline.json"
    if not outline_file.exists():
        return {"present": False, "why": "no outline.json"}
    raw_outline = json.loads(outline_file.read_text())
    outline = [Heading(title=h["title"], depth=h["depth"], page=h["page"])
               for h in raw_outline]
    pages = len(list((MODULES / module_id / "pages").glob("*.txt")))

    # **Timed over the skeleton and the load, which is what "playable"
    # means here**: a module the runner accepts. The model's share is
    # measured separately -- mixing the two would hide which half costs.
    started = time.monotonic()
    built = intake.skeleton(module_id, outline, pages)
    try:
        mod.parse(built.module, outline_file)
        loads = True
    except mod.ModuleError:
        loads = False
    seconds = time.monotonic() - started

    view = intake.where(module_id) / "module.view.json"
    scenes = (json.loads(view.read_text()).get("scenes", [])
              if view.exists() else built.module["scenes"])
    texty = texty_pages(module_id)
    kinds: dict[str, int] = {}
    for scene in scenes:
        kinds[scene.get("kind", "?")] = kinds.get(scene.get("kind", "?"), 0) + 1
    seen, how = covered_pages(module_id, scenes)

    # **Counted as distinct discards, not as lines.** The ledger is
    # append-only on purpose -- an audit trail a second build adds to
    # rather than replaces -- so the line count rises every time the build
    # is re-run. The first version of this read lines and reported 504
    # where the build drops 243, which would have read as the new arm
    # throwing away twice as much as it does.
    ledger = intake.where(module_id) / "discards.jsonl"
    seen_discards: dict[tuple, dict] = {}
    malformed = 0
    if ledger.exists():
        for line in ledger.read_text().splitlines():
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                malformed += 1
                continue
            key = (row.get("what"), row.get("title"), row.get("pages"),
                   row.get("rule"))
            seen_discards[key] = row
    total = len(seen_discards) + malformed
    with_reason = sum(
        1 for r in seen_discards.values()
        if r.get("rule") and r.get("evidence") and r.get("route"))
    unknown = sum(1 for r in seen_discards.values()
                  if r.get("route") == "unknown")
    return {
        "present": True,
        "scenes": len(scenes),
        "kinds": kinds,
        "pages_texty": len(texty),
        "pages_covered": len(texty & seen),
        "how": how,
        "seconds_to_playable": round(seconds, 3),
        "loads": loads,
        "discards_total": total,
        "discards_with_reason": with_reason,
        "discards_unknown": unknown,
        "has_ledger": ledger.exists(),
        "residue": residue(module_id, view if view.exists() else None),
    }


def score(arm: str) -> dict:
    out: dict = {"arm": arm, "modules": {}}
    tags = labels()
    for name, tag in tags.items():
        got = score_old(name) if arm == "old" else score_new(name)
        out["modules"][tag] = got
    return out


def _share(a: int, b: int) -> str:
    return f"{a}/{b} {a / b:>4.0%}" if b else f"{a}/0    -"


def show(got: dict) -> None:
    print(f"arm: {got['arm']}")
    print(f"  {'mod':<4} {'scenes':>7} {'pages covered':>16} "
          f"{'printed carried':>17} {'discards w/ reason':>20} "
          f"{'build s':>9}")
    for tag, row in sorted(got["modules"].items()):
        if not row.get("present"):
            print(f"  {tag:<4} absent: {row.get('why')}")
            continue
        res = row["residue"]
        carried = (_share(res["carried"], res["printed"])
                   if res.get("matched") else "unmeasured")
        secs = row["seconds_to_playable"]
        led = (_share(row["discards_with_reason"], row["discards_total"])
               if row["has_ledger"] else "no ledger")
        when = f"{secs * 1000:.0f}ms" if secs is not None else "n/a"
        print(f"  {tag:<4} {row['scenes']:>7} "
              f"{_share(row['pages_covered'], row['pages_texty']):>16} "
              f"{carried:>17} {led:>20} {when:>9}  {row['how']}")


def totals(got: dict) -> dict:
    out = {"scenes": 0, "pages_texty": 0, "pages_covered": 0,
           "printed": 0, "carried": 0, "discards_total": 0,
           "discards_with_reason": 0, "discards_unknown": 0,
           "seconds": 0.0, "timed": 0, "unmeasured_residue": 0}
    for row in got["modules"].values():
        if not row.get("present"):
            continue
        for key in ("scenes", "pages_texty", "pages_covered",
                    "discards_total", "discards_with_reason",
                    "discards_unknown"):
            out[key] += row[key]
        res = row["residue"]
        if res.get("matched"):
            out["printed"] += res["printed"]
            out["carried"] += res["carried"]
        else:
            out["unmeasured_residue"] += 1
        if row["seconds_to_playable"] is not None:
            out["seconds"] += row["seconds_to_playable"]
            out["timed"] += 1
    return out


def compare(a: dict, b: dict) -> int:
    ta, tb = totals(a), totals(b)
    left, right = a["arm"], b["arm"]
    print(f"{'metric':<26} {left:>14} {right:>14}   move")
    rows = [
        ("scenes", ta["scenes"], tb["scenes"], None),
        ("pages covered", ta["pages_covered"], tb["pages_covered"],
         (ta["pages_texty"], tb["pages_texty"])),
        ("printed checks carried", ta["carried"], tb["carried"],
         (ta["printed"], tb["printed"])),
        ("discards recorded", ta["discards_total"], tb["discards_total"],
         None),
        ("  of those, with a reason", ta["discards_with_reason"],
         tb["discards_with_reason"], (ta["discards_total"],
                                      tb["discards_total"])),
        ("  of those, route unknown", ta["discards_unknown"],
         tb["discards_unknown"], (ta["discards_total"],
                                  tb["discards_total"])),
    ]
    for name, va, vb, dens in rows:
        if dens:
            da, db = dens
            sa = f"{va}/{da}" if da else f"{va}/0"
            sb = f"{vb}/{db}" if db else f"{vb}/0"
            move = ""
            if da >= THIN and db >= THIN:
                move = f"{(vb / db - va / da) * 100:+.0f}pp"
            elif da < THIN or db < THIN:
                move = "soft, one side too thin to compare"
            print(f"{name:<26} {sa:>14} {sb:>14}   {move}")
        else:
            print(f"{name:<26} {va:>14} {vb:>14}   {vb - va:+d}")
    print()
    for tag, arm in ((left, ta), (right, tb)):
        # Milliseconds, because the structural pass is faster than the
        # two decimal places a seconds figure gives it and `0.00s` reads
        # as "not measured".
        secs = (f"{arm['seconds'] / arm['timed'] * 1000:.0f}ms mean over "
                f"{arm['timed']} module(s), structural pass only "
                f"(no PDF read, no model)" if arm["timed"]
                else "not measurable -- a person did it, over days")
        print(f"time to playable, {tag:<5} {secs}")
    if ta["unmeasured_residue"] or tb["unmeasured_residue"]:
        print(f"\nfidelity residue unmeasured on "
              f"{ta['unmeasured_residue']} / {tb['unmeasured_residue']} "
              f"module(s) -- converted.py printed no summary. "
              f"Not counted as zero.")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--score", choices=("old", "new"), default="")
    ap.add_argument("--json", default="", help="write the arm's counts here")
    ap.add_argument("--compare", nargs=2, metavar=("A", "B"), default=None)
    args = ap.parse_args()

    if args.compare:
        one, two = (Path(p) for p in args.compare)
        if not one.exists() or not two.exists():
            print(f"both arms must be scored first; missing "
                  f"{[str(p) for p in (one, two) if not p.exists()]}")
            return NOTHING_IN_SCOPE
        return compare(json.loads(one.read_text()),
                       json.loads(two.read_text()))

    if not args.score:
        ap.error("--score old|new, or --compare A B")
    if not MODULES.exists() or not labels():
        print(f"{MODULES} carries no imported module -- nothing to score.")
        return NOTHING_IN_SCOPE
    got = score(args.score)
    show(got)
    if args.json:
        out = Path(args.json)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(got, indent=2) + "\n")
        print(f"\nwritten to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
