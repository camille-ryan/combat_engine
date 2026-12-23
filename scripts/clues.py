#!/usr/bin/env python3
"""How many clues point to each thing the players must work out. #1949.

    uv run scripts/clues.py                      every adventure with a list
    uv run scripts/clues.py <module>             one, clue by clue
    uv run scripts/clues.py <module> --lines     everything the players can be
                                                 shown, to write a list from

No model. The list is `modules/<id>/clues.json`, written by a person. This
proves each clue is in something the players can see in time, and names what is
thin. **Thin is a note and not a failure**: the plot goes on whatever they miss.
A list that is wrong is a failure.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "src"))

from combat_engine.story import clues  # noqa: E402
from combat_engine.story import module as mod  # noqa: E402

MODULES = HERE.parent / "modules"


def report(name: str, *, full: bool) -> bool:
    """Print one adventure. False when its list is wrong."""
    path = MODULES / name / "clues.json"
    if not path.exists():
        print(f"{name}: nobody has written its list yet")
        return True
    module = mod.load(MODULES / name / "module.json")
    try:
        found = clues.load(path, module)
    except ValueError as e:
        print(f"{name}: the list is wrong\n  " + str(e).replace("\n", "\n  "))
        return False
    thin = [f for f in found if f.worries()]
    print(f"{name}: {len(found)} things to work out, {len(thin)} thin")
    for f in found if full else thin:
        print(f"\n  {f.what}  (by {f.by})")
        for worry in f.worries():
            print(f"    THIN: {worry}")
        for c in f.clues if full else ():
            print(f"    {c.scene}, {c.how}:\n      {c.text[:160]}")
    return True


def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("module", nargs="?")
    ap.add_argument("--lines", action="store_true")
    args = ap.parse_args()
    if not args.module:
        names = sorted(p.parent.name for p in MODULES.glob("*/module.json"))
        return 0 if all([report(n, full=False) for n in names]) else 1
    if args.lines:
        module = mod.load(MODULES / args.module / "module.json")
        for scene in module.scenes.values():
            for x in clues.lines(scene):
                print(f"{x.scene} | {x.how} | {x.text}")
        return 0
    return 0 if report(args.module, full=True) else 1


if __name__ == "__main__":
    raise SystemExit(main())
