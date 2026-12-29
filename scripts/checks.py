#!/usr/bin/env python3
"""The skill checks a book prints and its converted scenes lost. #1928, #1792.

    uv run scripts/checks.py <module>            what it would add, and what
                                                 it is not sure of
    uv run scripts/checks.py <module> --write    add it, keeping a copy

No model. Two kinds are filled in, because the page prints both in one fixed
shape:

* **what a sharp-eyed hero notices before a fight** -> a scene's `notices`;
* **a skill challenge's own numbers** -> `dc` on the skill they belong to.

**A wrong check in play is worse than a missing one**, so anything unclear is
listed for a person and never written. Locks, climbs, traps and hidden
treasure are not touched: a fight tries every obstacle by itself, and opening
one leads nowhere yet.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "src"))

import converted  # noqa: E402
from combat_engine.story import module as mod  # noqa: E402
from combat_engine.story.printed_checks import library, notices  # noqa: E402

_S = converted._NAMES

#: How a challenge prints one of its skills: `Arcana (DC 12; ...)` or
#: `Arcana DC 12`, starting a line.
_ENTRY = re.compile(rf"^[\W_]*({_S})\s*\(?\s*DC\s*(\d+)(?!\s*(?:/|or)\s*\d)",
                    re.I | re.M)


@dataclass
class Found:
    """One scene's worth."""

    notices: list[dict] = field(default_factory=list)
    numbers: list[tuple[str, str, int]] = field(default_factory=list)
    unsure: list[str] = field(default_factory=list)


def numbers(scene: dict, text: str
            ) -> tuple[list[tuple[str, str, int]], list[str]]:
    """Printed numbers for a challenge's skills: `(list, skill, dc)`."""
    printed: dict[str, set[int]] = {}
    for skill, dc in _ENTRY.findall(text):
        printed.setdefault(skill.lower(), set()).add(int(dc))
    every: dict[str, set[int]] = {}
    for key in converted.printed_checks(text)[0]:
        skill, dc = key.split(" DC ")
        every.setdefault(skill, set()).add(int(dc))
    sure, unsure = [], []
    for where in ("primary", "secondary"):
        for row in scene.get(where) or ():
            if not isinstance(row, dict) or row.get("dc"):
                continue
            skill = str(row.get("skill", "")).lower()
            got, seen = printed.get(skill, set()), every.get(skill, set())
            if len(got) == 1 and seen <= got:
                sure.append((where, skill, next(iter(got))))
            elif seen or got:
                unsure.append(
                    f"{skill}: the page says DC "
                    f"{'/'.join(map(str, sorted(seen | got)))}, "
                    + ("more than one" if len(seen | got) > 1
                       else "but not as an entry in the list"))
    return sure, unsure


def look(module_id: str, raw: dict, root: Path,
         known: Counter[str]) -> dict[str, Found]:
    """What each scene is missing. Reads, changes nothing."""
    folder = root / module_id
    ranges = converted.reached.ranges_for(folder)
    out: dict[str, Found] = {}
    for scene in raw["scenes"]:
        if scene["id"] not in ranges:
            continue
        lo, hi, _ = ranges[scene["id"]]
        text, found = converted.page_text(folder, lo, hi), Found()
        if scene["kind"] == "combat":
            # What the scene has already is left as it is, by number: a
            # person may have put the words right.
            have = {(str(n.get("skill", "")).lower(), n.get("dc"))
                    for n in scene.get("notices") or ()}
            sure, found.unsure = notices(text, known)
            found.notices = [n for n in sure
                             if (n["skill"], n["dc"]) not in have]
        elif scene["kind"] == "skill_challenge":
            found.numbers, found.unsure = numbers(scene, text)
        if found.notices or found.numbers or found.unsure:
            out[scene["id"]] = found
    # **One block, two scenes on its page: nobody can say whose it is.**
    owners = Counter(n["says"] for f in out.values() for n in f.notices)
    for f in out.values():
        for n in [n for n in f.notices if owners[n["says"]] > 1]:
            f.notices.remove(n)
            f.unsure.append(f"{n['skill']} DC {n['dc']}: two scenes share "
                            f"this page | {n['says'][:200]}")
    return out


def add(raw: dict, found: dict[str, Found]) -> dict:
    """The module with everything sure put in. The argument is not touched."""
    made = json.loads(json.dumps(raw))
    for scene in made["scenes"]:
        if (f := found.get(scene["id"])) is None:
            continue
        if f.notices:
            scene["notices"] = [*(scene.get("notices") or ()), *f.notices]
        for where, skill, dc in f.numbers:
            for row in scene[where]:
                if isinstance(row, dict) and row["skill"].lower() == skill:
                    row["dc"] = dc
    return made


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("module", help="a folder under modules/")
    ap.add_argument("--write", action="store_true",
                    help="change module.json, keeping module.json.before-checks")
    ap.add_argument("--root", type=Path, default=converted.MODULES,
                    help="look here instead of modules/, to try it on a copy")
    args = ap.parse_args()
    path = args.root / args.module / "module.json"
    if not path.exists():
        print(f"no module at {path}")
        return converted.NOTHING_IN_SCOPE
    raw = json.loads(path.read_text())
    found = look(args.module, raw, args.root, library(args.root))
    for sid, f in found.items():
        print(sid)
        for n in f.notices:
            print(f"    +  {n['skill']} DC {n['dc']}: {n['says']}")
        for where, skill, dc in f.numbers:
            print(f"    +  {where} {skill} is DC {dc}")
        for line in f.unsure:
            print(f"    ?  {line}")
    print(f"\n{sum(len(f.notices) for f in found.values())} thing(s) to "
          f"notice, {sum(len(f.numbers) for f in found.values())} challenge "
          f"number(s), {sum(len(f.unsure) for f in found.values())} for a "
          f"person to look at")
    if not args.write:
        return 0
    made = add(raw, found)
    if made == raw:
        print("nothing to write")
        return 0
    # Checked before it lands: a module that will not load is worse than one
    # missing a check.
    mod.parse(made, path)
    keep = path.with_name("module.json.before-checks")
    if keep.exists():
        raise SystemExit(f"{keep} is there already. Move it first, so the "
                         "older copy is not lost")
    keep.write_bytes(path.read_bytes())
    path.write_text(json.dumps(made, indent=2, ensure_ascii=False) + "\n")
    print(f"wrote {path}\nkept  {keep}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
