#!/usr/bin/env python
"""What players said with the feedback button and nobody has filed yet. #2348.

    uv run scripts/feedback.py                      the ones with no issue
    uv run scripts/feedback.py --all                every one
    uv run scripts/feedback.py --filed <note> 2350  this one is that issue now

**The words and pictures hold printed names.** An issue gets the plain fault, with refs,
and the name of the note. Never the words, and never the picture.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from combat_engine.api.feedback import NOTES


def read() -> list[tuple[Path, dict]]:
    return [(path, json.loads(path.read_text())) for path in sorted(NOTES.glob("*-????.json"))]


def tell(note: dict) -> None:
    about = note["about"]
    filed = f"  #{note['issue']}" if note["issue"] else ""
    print(f"\n{note['note']}{filed}  {note['at']}  version {note['version']}")
    print(f"  on      {note['screen']}")
    print("  says    " + note["words"].replace("\n", "\n          "))
    for kind in (note["picture"], *note["copies"]):
        if kind:
            print(f"  file    {NOTES / kind}")
    for key, value in about.items():
        if value not in (None, "", [], {}):
            print(f"  {key:<7} {json.dumps(value, ensure_ascii=False)[:300]}")
    for wrong in note["errors"]:
        print(f"  error   {wrong[:300]}")


def main() -> int:
    args = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    args.add_argument("--all", action="store_true", help="the filed ones too")
    args.add_argument("--filed", nargs=2, metavar=("NOTE", "ISSUE"))
    said = args.parse_args()
    notes = read()
    if said.filed:
        name, issue = said.filed[0], int(said.filed[1].lstrip("#"))
        for path, note in notes:
            if note["note"] == name:
                path.write_text(json.dumps({**note, "issue": issue}, indent=1,
                                           ensure_ascii=False))
                print(f"{name} is #{issue}")
                return 0
        print(f"there is no note called {name}")
        return 1
    waiting = [note for _, note in notes if said.all or not note["issue"]]
    for note in waiting:
        tell(note)
    print(f"\n{len(waiting)} shown, {len(notes)} kept in {NOTES}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
