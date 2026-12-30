#!/usr/bin/env python
"""How does each adventure open, and does every talk have something in it? #2353.

    uv run scripts/openings.py                 every adventure under modules/
    uv run scripts/openings.py slaying-stone --arm v4

An adventure from any source has to answer, at its first scene: what do you see, how did
you get here, who is this, and what do they want of you? This reads the scenes a player
gets and counts the ones that cannot. It asks no model.

| it says | the player would |
|---|---|
| `nothing to see` | open on a bare title |
| `no way in` | not be told how they came to be there |
| `nobody asks` | meet nobody with anything to tell in the first scenes |
| `knows nothing` | talk with somebody who has neither news nor a wish |
| `told early` | read somebody's news before that person opened their mouth |
| `to the DM` | be read what the book tells the DM to do |
| `talk lost` | never meet somebody whose page has things for them to tell |
| `quest lost` | never be offered a quest the book prints with its XP |
| `fight lost` | never have a fight the book prints with its XP |
| `rank` | fight something as weaker or stronger than the page has it |
| `surprise` | creep up on nobody, or never be ambushed, where the page has it |
| `rider` | meet somebody on foot whom the page puts on a mount |
| `light` | see worse or better in a fight than its page says |
| `rules told` | hear dice, squares or how a room is lit read out as if it were talk |
| `no name` | come to a place called by half a sentence, or "Setup" |
| `misread` | read what the scanner made of a word |
| `before its fight` | have the talk the page puts after a fight, first |

The last needs `v4/meets.jsonl`, the page reader's answers, and is skipped without it.
**Not in `check.py`'s default run**: `modules/` is not in the tree, and every mend of an
import moves these counts.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from combat_engine.story import (
    importer,
    intake,
    longer,
    meet,
    printed,
    reached,
    scrub,
    sight,
    titles,
    unscan,
)
from combat_engine.story import module as module_mod
from combat_engine.story.gist import _stems

#: How many scenes a party may walk through before somebody has something to say.
SOON = 5
_WAY_IN = re.compile(
    r"\b(?:arriv|travel|journey|road|path|trail|approach|sent|invit|ask|hire|follow|reach"
    r"|enter|step|walk|march|head|gather|wak|find yourselves|visiting|came|come|brought"
    r"|on your way|climb|pass through)\w*", re.I)

Found = list[tuple[str, str]]


def road(module: module_mod.Module, most: int = 400) -> list[module_mod.Scene]:
    """The scenes in the order a party that never turns aside walks them."""
    out, at = [], module.start
    while at and at not in {s.id for s in out} and len(out) < most:
        scene = module.scene(at)
        out.append(scene)
        at = scene.exits[0] if scene.exits else ""
    return out


def against_the_book(module: module_mod.Module, raw: dict, name: str) -> Found:
    """What the pages print that the file lacks or has otherwise. #2398."""
    pages = {n: intake.page_text(name, n, n) for n in range(1 + max(
        (int(f.stem) for f in (importer.MODULES / name / "pages").glob("*.txt")), default=0))}
    have = Counter(q.xp for q in module.quests)
    out: Found = []
    hooks = []
    # An import of the first pages has nothing to say of the rest.
    read = max(max(reached.spanned(str(s.get("_pages", max(pages))))) for s in raw["scenes"])
    for n, page in pages.items():
        for quest in printed.quests(page, module.party_size, pages.get(n - 1, "")):
            mine = have[quest.xp] > 0
            have[quest.xp] -= mine
            if n > read:
                continue
            if quest.hook:
                hooks.append((mine, n, quest.xp))
            elif not mine:
                out.append(("quest lost", f"p{n}: {quest.name or 'one'}, {quest.xp} XP"))
    # Of a page of hooks one is used, and the others are no loss.
    if hooks and not any(mine for mine, _, _ in hooks):
        out.append(("quest lost", f"p{hooks[0][1]}: a hook's, {hooks[0][2]} XP"))
    out += [("fight lost", f"p{n}: {xp} XP") for n, xp in reached.fights_lost(module, pages, read)]
    out += [("long lost", said) for said in longer.lost(
        raw, {n: page for n, page in pages.items() if n <= read}, reached.place(module))]
    for scene in raw["scenes"]:
        on = reached.spanned(str(scene.get("_pages", f"0-{max(pages)}")))
        text = "\n".join(pages.get(n, "") for n in on)
        if scene["kind"] == "combat" and "_pages" in scene and not (
                scene["id"].endswith("-if")) and not any(
                scene.get(k) for k in ("ambush", "sneak", "readiness")) and (
                    who := printed.surprise(text)):
            out.append(("surprise", f"{scene['id'][:40]}: the page has {who}"))
        if scene["kind"] == "combat" and (how := printed.light(text)) and (
                how != printed.lit(scene)):
            out.append(("light", f"{scene['id'][:40]}: {how}, and came in as "
                                 f"{printed.lit(scene)}"))
        foes = scene.get("foes", ())
        if not any(f.get("rides") for f in foes) and (up := printed.riders(
                foes, "\n".join((text, pages.get(on[-1] + 1, ""))))):
            out.append(("rider", f"{scene['id'][:40]}: by the page {up}"))
        for foe in foes:
            said = printed.rank(foe["name"], text)
            if said and said != foe.get("rank", "standard"):
                out.append(("rank", f"{scene['id'][:40]}: {foe['name']} is {said}, and "
                                    f"came in as {foe.get('rank', 'standard')}"))
    return out


def faults(module: module_mod.Module, met: dict[int, meet.Meeting]) -> Found:
    out: Found = []
    way = road(module)
    first = way[0]
    if len(first.seen) < max(meet.SAYS_LITTLE, len(first.name) + 5):
        out.append(("nothing to see", first.id))
    elif not _WAY_IN.search(first.seen):
        out.append(("no way in", first.id))
    # A page of hooks tells the players why they came, and nobody has to ask them.
    told = any(m.errand and sight.to_you(m.errand)[:60] in first.sets for m in met.values())
    if not told and not any(n.knows for s in way[:SOON] for n in s.npcs):
        out.append(("nobody asks", first.id))
    for scene in module.scenes.values():
        if scene.kind != "roleplay":
            continue
        out += [("knows nothing", f"{scene.id}: {n.name}") for n in scene.npcs
                if not n.knows and not n.wants]
        out += [("to the DM", f"{scene.id[:40]}: {said[:60]}") for said in sight.orders(scene.sets)]
        names = [n.name for n in scene.npcs]
        if names and sight.told_later(scene.sets, names)[1]:
            out.append(("told early", scene.id))
    out += [("no name", s.name[:60]) for s in way if titles.poor(s.name)]
    out += [("misread", s.id) for s in module.scenes.values()
            if unscan.odd(" ".join(
                [s.seen, *(k for n in s.npcs for k in (*n.knows, n.wants))]),
                importer.MODULES, badly=unscan.badly(importer.MODULES, module.id))]
    for s in module.scenes.values():
        out += [("rules told", f"{s.name[:20]}: {x[:70]}") for x in re.split(
            r"(?<=[.!?])\s+", s.seen) if scrub.a_note(x)]
        out += [("rules told", f"{n.name[:20]}: {k[:70]}") for n in s.npcs
                for k in (*n.knows, *n.hides, n.wants) if scrub.rules(k)]
    seated = [_stems(n.name) for s in module.scenes.values() for n in s.npcs]
    for page, m in met.items():
        out += [("talk lost", f"p{page}: {p['name']}") for p in m.people
                if any(p["name"] == name for name, _ in m.tells)
                and not any(_stems(p["name"]) & s for s in seated)]
        if not m.after or not m.people:
            continue
        who = _stems(m.people[0]["name"])
        talk = next((n for n, s in enumerate(way) if any(
            who & _stems(p.name) for p in s.npcs)), None)
        named = _stems(f"{m.after} {m.after_line}")
        fight = next((n for n, s in enumerate(way) if any(
            named & _stems(f.name) for f in s.foes)), None)
        if talk is not None and fight is not None and talk < fight:
            out.append(("before its fight", f"p{page}: {way[talk].id}"))
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("modules", nargs="*")
    ap.add_argument("--arm", default="", help="v4 for what gist.py wrote. Default: module.json")
    args = ap.parse_args()
    names = args.modules or sorted(p.name for p in importer.MODULES.iterdir() if p.is_dir())
    total: Counter[str] = Counter()
    seen = 0
    for name in names:
        file = importer.MODULES / name / (
            f"{args.arm}/module.view.json" if args.arm else "module.json")
        if not file.exists():
            continue
        raw = json.loads(file.read_text())
        kept = importer.MODULES / name / "v4" / "meets.jsonl"
        met = {row["page"]: meet.Meeting(**row["met"]) for row in map(
            json.loads, kept.read_text().splitlines())} if kept.exists() else {}
        module = module_mod.parse(raw, file)
        found = faults(module, met) + against_the_book(module, raw, name)
        seen += 1
        total.update(kind for kind, _ in found)
        print(f"{name}: {len(found)} fault(s)" + ("" if met else "  (no page reader's answers)"))
        if not any(printed.fights(p.read_text(errors="replace"))
                   for p in (importer.MODULES / name / "pages").glob("*.txt")):
            print(f"    {reached.UNTOLD}")
        for kind, where in found:
            print(f"    {kind:<17} {where}")
    print(f"\n{seen} adventure(s), {sum(total.values())} fault(s)  "
          + ", ".join(f"{k} {n}" for k, n in total.most_common()))
    return 1 if total else 0


if __name__ == "__main__":
    raise SystemExit(main())
