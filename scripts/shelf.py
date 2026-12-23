#!/usr/bin/env python
"""Say which pages of an imported book are an adventure and which are setting.

    uv run scripts/shelf.py <module>     one book under modules/
    uv run scripts/shelf.py --all        every one that has pages

`convert.py` asks the same question and makes scenes out of the adventure
pages only. No model. Not in `check.py`: it needs `modules/`, which is
git-ignored. `story/shelf.py` is how it decides.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from combat_engine.story import shelf
from combat_engine.story.importer import MODULES


def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("module", nargs="?", help="a folder under modules/")
    ap.add_argument("--all", action="store_true")
    args = ap.parse_args()
    if not args.module and not args.all:
        ap.error("name a module, or pass --all")
    folders = sorted(MODULES.glob("*/pages")) if args.all \
        else [MODULES / args.module / "pages"]
    folders = [f for f in folders if f.is_dir()]
    if not folders:
        print(f"no pages under {MODULES}. Run play.py --import first.")
        return 3
    for folder in folders:
        pages = shelf.pages_in(folder)
        found = shelf.adventures(pages)
        print(f"{folder.parent.name}: {shelf.say(found, len(pages))}")
        late = sorted(shelf.afterwards(pages))
        if late:
            print(f"  locked until it is over: {', '.join(map(str, late))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
