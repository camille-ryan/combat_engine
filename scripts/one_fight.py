#!/usr/bin/env python
"""Play one fight of an adventure over and over, at the level it is written for.

    uv run scripts/one_fight.py modules/<id>/module.json <scene>
    uv run scripts/one_fight.py before.json <scene> --against after.json
    uv run scripts/one_fight.py <module> --all --seeds 10 --out logs/x.jsonl

A fresh party each time, rested, so this says how hard the page's fight is and
not how a tired party does. **The party's level is worked out, printed, and
never the adventure's first level by default**: 17 of 31 fights were once
measured with heroes a level or two short. `--level` overrides it. #2015.

The level is what the XP on the pages before it comes to, quests spread over
the fights. Whole adventures played with levelling up agreed on 29 of 31
fights, and were one level off on the other two.

`--against` plays a second copy with the same seeds. `--out` keeps every play,
and a run started again carries on from it. `--jobs` plays that many at once,
two unless told otherwise, each in its own process. The results are the same
either way. Not a gate: needs `modules/`.
"""
from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from combat_engine.story import Party, cast_list, module, run, xp


def levels(book: module.Module) -> dict[str, int]:
    """The level a party should have on reaching each scene."""
    fights = sum(s.xp or 0 for s in book.scenes.values() if s.kind == "combat")
    quests = sum(q.xp or 0 for q in book.quests)
    more = 1 + quests / fights if fights else 1.0
    level, have, out = book.party_level, float(xp.at(book.party_level)), {}
    for scene in book.scenes.values():
        while level < 30 and have >= xp.at(level + 1):
            level += 1
        out[scene.id] = level
        if scene.kind == "combat":
            have += (scene.xp or 0) * more / book.party_size
    return out


def play(path: Path, scene: str, level: int, seed: int,
         themed: bool = True) -> dict:
    book = module.load(path)
    campaign = run.begin(book, seed=seed)
    campaign.party = Party.of(
        run.party_for(book.party_size), level=level, seed=seed,
        themed=themed)
    campaign.scene = scene
    made = run.step(campaign, book, record=False)
    heroes = campaign.party.sheets
    return {
        "scene": scene, "level": level, "seed": seed, "outcome": made.outcome,
        "rounds": made.rounds, "start": len(made.enemies),
        "later": len(made.arrived), "traps": made.traps,
        "standing": sum(not s.down for s in heroes),
        # The dead have none left, or losing a hero would look thrifty.
        "surges": sum(s.surges if s.surges is not None else s.max_surges
                      for s in heroes if not s.down),
        "hurt": sum(s.max_hp - max(0, s.hp) for s in heroes
                    if s.hp is not None)}


def stood_in(scene: module.Scene) -> list[str]:
    """The foes this machine has no creature for by name.

    An adventure's own creatures are named in `modules/<id>/names.json`, and
    without that file a last boss was quietly somebody else for 40 plays.
    """
    return [f.name for f in scene.foes if f.name
            and not cast_list.usable(cast_list.find_by_name(f.name))]


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("module", type=Path)
    ap.add_argument("scene", nargs="?", default="")
    ap.add_argument("--all", action="store_true", help="every fight in it")
    ap.add_argument("--against", type=Path, metavar="MODULE")
    ap.add_argument("--seeds", type=int, default=10)
    ap.add_argument("--level", type=int, default=0)
    ap.add_argument("--jobs", type=int, default=2)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--no-themes", action="store_true",
                    help="deal the heroes no theme")
    args = ap.parse_args()
    if bool(args.scene) == args.all:
        ap.error("name one scene, or say --all")

    paths = {"first": args.module}
    if args.against:
        paths["against"] = args.against
    first = module.load(args.module)
    fights = [s.id for s in first.scenes.values()
              if s.kind == "combat" and (args.all or s.id == args.scene)]
    if not fights:
        ap.error(f"no fight called {args.scene!r} in {args.module}")
    # The first copy sets the level for both, or they are not one test.
    due = levels(first)
    for scene in fights:
        if missing := stood_in(first.scenes[scene]):
            print(f"{scene}  STAND-INS for {', '.join(missing)}", flush=True)

    kept: dict[tuple, dict] = {}
    if args.out and args.out.exists():
        for line in args.out.read_text().splitlines():
            row = json.loads(line)
            kept[row["copy"], row["scene"], row["level"], row["seed"]] = row
    want = [(copy, scene, args.level or due[scene], seed) for scene in fights
            for copy in paths for seed in range(1, args.seeds + 1)]
    with ProcessPoolExecutor(max(1, args.jobs)) as pool:
        going = {pool.submit(play, paths[key[0]], *key[1:],
                             themed=not args.no_themes): key
                 for key in want if key not in kept}
        for done in as_completed(going):
            key = going[done]
            kept[key] = {"copy": key[0], **done.result()}
            if args.out:
                with args.out.open("a") as fh:
                    fh.write(json.dumps(kept[key]) + "\n")
    for scene in fights:
        level = args.level or due[scene]
        for copy in paths:
            rows = [kept[copy, scene, level, seed]
                    for seed in range(1, args.seeds + 1)]
            n = len(rows)
            print(f"{scene}  level {level}  {copy:8}"
                  f"won {sum(r['outcome'] == 'won' for r in rows)} of {n}"
                  f"  standing {sum(r['standing'] for r in rows) / n:.1f}"
                  f"  rounds {sum(r['rounds'] for r in rows) / n:.1f}"
                  # A play saved before these were kept has neither.
                  + "".join(f"  {k} {sum(r[k] for r in rows) / n:.1f}"
                            for k in ("surges", "hurt")
                            if all(k in r for r in rows)), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
