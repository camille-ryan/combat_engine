#!/usr/bin/env python
"""Read an imported adventure's encounters for their gist, with a local model.

    uv run scripts/gist.py modron-ocr --url http://localhost:11435 --model qwen3:14b
    uv run scripts/gist.py modron-ocr --pages 36-42 ...     some pages only
    uv run scripts/gist.py modron-ocr --score               against the key

Starts from what `convert.py` built (`v3/`), asks about every page, and
writes `v4/` beside it, so the two can be played against each other. Answers
are kept in `v4/gists.jsonl` as they arrive: stop it and run it again to
carry on. Delete that file to ask afresh. `v4/sights.jsonl` is the same for
what the players are told on arriving (`story/sight.py`), and `v4/meets.jsonl`
for whom they talk with (`story/meet.py`), and `v4/hears.jsonl` for which lines the
players hear at all (`story/hearing.py`).

`--score` needs no model. It reads `modules/<id>/gist-key.json`, which says
per page who attacks whatever the party does (`{"attacks": {"21": ["part of
a name"], "48": []}}`), and prints every page the reading has wrong. The key
holds names, so it stays out of the tree. **Run it after changing a prompt.**

`src/combat_engine/story/gist.py` is what it asks and why.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import asdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import heavy
from combat_engine.story import (
    comings,
    gist,
    hauled,
    hearing,
    importer,
    intake,
    kinds,
    llm,
    longer,
    meet,
    perils,
    printed,
    printed_challenge,
    printed_checks,
    propose,
    quested,
    reached,
    scrub,
    settled,
    sight,
    titles,
    townread,
    unscan,
)
from combat_engine.story import module as module_mod

ARM = "v4"


def score(module: str) -> int:
    """The last reading against a person's. Exit 1 if there is no key."""
    key = importer.MODULES / module / "gist-key.json"
    kept = intake.where(module, ARM) / "gists.jsonl"
    if not key.exists() or not kept.exists():
        print(f"needs both {key} and {kept}")
        return 1
    read: dict[str, dict] = {}
    for line in kept.read_text().splitlines():
        row = json.loads(line)
        read[row["page"]] = row["gist"]
    right = asked = 0
    for page, want in json.loads(key.read_text())["attacks"].items():
        if page not in read:
            print(f"  p{page}: not read")
            continue
        asked += 1
        got = [f["name"].lower() for f in read[page]["foes"]]
        if bool(got) == bool(want) and all(
                any(w in name for w in want) for name in got):
            right += 1
        else:
            print(f"  p{page}: want {want or 'nobody'}, got {got or 'nobody'}"
                  f" ({read[page]['stance']})")
    print(f"{right} of {asked} pages right on who attacks")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("module", help="a folder under modules/")
    ap.add_argument("--url", default="http://127.0.0.1:11434")
    ap.add_argument("--model", default="qwen3:14b")
    ap.add_argument("--score", action="store_true",
                    help="compare the last reading with gist-key.json")
    ap.add_argument("--pages", default="", help="e.g. 36-42. Default: all")
    args = ap.parse_args()
    if args.score:
        return score(args.module)

    source = intake.where(args.module, propose.ARM) / "module.view.json"
    if not source.exists():
        raise SystemExit(f"no {source}. Run scripts/convert.py first.")
    into = intake.where(args.module, ARM)
    into.mkdir(parents=True, exist_ok=True)
    kept = into / "gists.jsonl"
    #: By page alone: a page does not change because its scene was renamed.
    known: dict[str, gist.Gist] = {}
    if kept.exists():
        for line in kept.read_text().splitlines():
            row = json.loads(line)
            known.setdefault(row["page"], gist.Gist(**row["gist"]))
    lo, _, hi = (args.pages or "0-99999").partition("-")
    wanted = range(int(lo), int(hi or lo) + 1)
    at = 0

    old = json.loads(source.read_text())
    role = llm.Role(
        model=args.model, base_url=args.url, temperature=0.0,
        max_tokens=900, num_ctx=8192, timeout=600, think=False)
    ask = gist.reader(role, party=int(old.get("party_size", 4)))
    look = sight.reader(role)
    shown = into / "sights.jsonl"
    looked: dict[int, str] = {}
    if shown.exists():
        looked = {row["page"]: row["sees"] for row in map(
            json.loads, shown.read_text().splitlines())}

    def see(page: int, body: str) -> str | None:
        if page in looked:
            return looked[page]
        heavy.card(args.url, f"gist.py {args.module}")
        if (sees := look(body)) is not None:
            looked[page] = sees
            with shown.open("a") as fh:
                fh.write(json.dumps({"page": page, "sees": sees}) + "\n")
        return looked.get(page)

    def text(page: int) -> str:
        nonlocal at
        at = page
        return (intake.page_text(args.module, page, page)
                if page in wanted else "")

    silent = 0

    def read(title: str, body: str) -> gist.Gist | None:
        nonlocal silent
        if str(at) in known:
            return known[str(at)]
        heavy.card(args.url, f"gist.py {args.module}")
        got = ask(title, body)
        if got is None:
            silent += 1
            if silent == 3:
                raise SystemExit(f"{args.url} did not answer three pages "
                                 "running. What it did answer is kept.")
            return None
        silent = 0
        with kept.open("a") as fh:
            fh.write(json.dumps({"title": title, "page": str(at),
                                 "gist": asdict(got)}) + "\n")
        return got

    ask_meet = meet.reader(role, lambda t: unscan.odd(
        t, importer.MODULES, badly=unscan.badly(importer.MODULES, args.module)))
    met_at = into / "meets.jsonl"
    met: dict[int, meet.Meeting] = {}
    if met_at.exists():
        met = {row["page"]: meet.Meeting(**row["met"]) for row in map(
            json.loads, met_at.read_text().splitlines())}

    def talk(page: int, body: str, begun: bool) -> meet.Meeting | None:
        if page not in met:
            heavy.card(args.url, f"gist.py {args.module}")
            if (got := ask_meet(body, begun)) is None:
                return None
            met[page] = got
            with met_at.open("a") as fh:
                fh.write(json.dumps({"page": page, "met": asdict(got)}) + "\n")
        return met[page]

    started = time.monotonic()
    raw = gist.weave(old, text, read,
                     say=lambda line: print("  " + line, flush=True),
                     chapters=gist.chapters(json.loads(
                         (importer.MODULES / args.module / "outline.json")
                         .read_text())), sight=see)
    raw = meet.fill(raw, lambda n: intake.page_text(args.module, n, n)
                    if n in wanted else "", talk,
                    say=lambda line: print("  " + line, flush=True))
    raw = printed.put_right(raw, lambda n: intake.page_text(args.module, n, n)
                              if n in wanted else "",
                              say=lambda line: print("  " + line, flush=True))
    ask_comes = comings.reader(role)
    comes_at = into / "comings.jsonl"
    came: dict[tuple[str, str], list[dict]] = {}
    if comes_at.exists():
        came = {(row["which"], row["body"]): row["is"] for row in map(
            json.loads, comes_at.read_text().splitlines())}

    def comes(which: str, body: str) -> list[dict] | None:
        if (which, body) not in came:
            heavy.card(args.url, f"gist.py {args.module}")
            if (got := ask_comes(which, body)) is None:
                return None
            came[which, body] = got
            with comes_at.open("a") as fh:
                fh.write(json.dumps({"which": which, "body": body, "is": got}) + "\n")
        return came[which, body]

    raw = comings.put_in(raw, lambda n: intake.page_text(args.module, n, n)
                         if n in wanted else "", comes,
                         say=lambda line: print("  " + line, flush=True))
    raw = hauled.put_in(raw, lambda n: intake.page_text(args.module, n, n)
                        if n in wanted else "", sorted(wanted),
                        say=lambda line: print("  " + line, flush=True))
    raw = perils.put_in(raw, lambda n: intake.page_text(args.module, n, n)
                        if n in wanted else "", sorted(wanted),
                        say=lambda line: print("  " + line, flush=True))
    raw = printed_challenge.put_in(
        raw, lambda n: intake.page_text(args.module, n, n) if n in wanted else "",
        say=lambda line: print("  " + line, flush=True))
    raw = printed_checks.put_in(
        raw, lambda n: intake.page_text(args.module, n, n) if n in wanted else "",
        printed_checks.library(importer.MODULES),
        say=lambda line: print("  " + line, flush=True))
    raw = scrub.scrub(raw, lambda line: print("  " + line, flush=True))
    ask_quest = quested.reader(role)
    quests_at = into / "quests.jsonl"
    asked: dict[tuple[str, str], dict] = {}
    if quests_at.exists():
        asked = {(row["which"], row["body"]): row["is"] for row in map(
            json.loads, quests_at.read_text().splitlines())}

    def seek(which: str, body: str) -> dict | None:
        if (which, body) not in asked:
            heavy.card(args.url, f"gist.py {args.module}")
            if (got := ask_quest(which, body)) is None:
                return None
            asked[which, body] = got
            with quests_at.open("a") as fh:
                fh.write(json.dumps({"which": which, "body": body, "is": got}) + "\n")
        return asked[which, body]

    book = {n: intake.page_text(args.module, n, n) for n in wanted}
    raw = quested.put_in(raw, {n: x for n, x in book.items() if x.strip()}, seek,
                         lambda line: print("  " + line, flush=True))
    ask_heard = hearing.reader(role)
    heard_at = into / "hears.jsonl"
    #: By the text that was asked about: a scene's lines change when a mend above does.
    heard: dict[tuple[str, str], list[str]] = {}
    if heard_at.exists():
        heard = {(row["which"], row["body"]): row["is"] for row in map(
            json.loads, heard_at.read_text().splitlines())}

    def hear(which: str, body: str, n: int) -> list[str] | None:
        if (which, body) not in heard:
            heavy.card(args.url, f"gist.py {args.module}")
            if (got := ask_heard(which, body, n)) is None:
                return None
            heard[which, body] = got
            with heard_at.open("a") as fh:
                fh.write(json.dumps({"which": which, "body": body, "is": got}) + "\n")
        return heard[which, body]

    raw = hearing.put_right(raw, hear, lambda line: print("  " + line, flush=True))
    raw = unscan.scenes(raw, importer.MODULES)
    raw = unscan.spelt(raw, importer.MODULES, lambda line: print("  " + line, flush=True))
    whole = sorted((importer.MODULES / args.module / "pages").glob("*.txt"))
    raw = kinds.put_right(raw, [p.read_text(errors="replace") for p in whole],
                          lambda line: print("  " + line, flush=True))
    raw = hearing.speeches(raw)
    raw = titles.named(raw, lambda line: print("  " + line, flush=True))
    raw = settled.put_right(raw, book, lambda line: print("  " + line, flush=True))
    raw = townread.towned(
        raw, book,
        json.loads((importer.MODULES / args.module / "outline.json").read_text()),
        lambda line: print("  " + line, flush=True))
    # Last, since the scenes it runs through are settled only now.
    raw = longer.put_in(raw, lambda n: book.get(n, ""),
                        lambda line: print("  " + line, flush=True))
    if any(s.get("hurdles") for s in raw["scenes"]):
        raw = unscan.scenes(raw, importer.MODULES)
    raw["_arm"] = ARM
    view = into / "module.view.json"
    made = module_mod.parse(raw, view)
    view.write_text(json.dumps(raw, indent=2, ensure_ascii=False) + "\n")
    rests = [s["extended"] for s in raw["scenes"] if s["kind"] == "rest"]
    fights = [s for s in raw["scenes"] if s["kind"] == "combat"]
    dumb = sum(s.get("sets") == sight.title_only(s) for s in raw["scenes"])
    print(f"\n{dumb} scenes with only a name to give on arriving")
    book_pages = {int(p.stem): p.read_text(errors="replace") for p in whole if p.stem.isdigit()}
    if not any(printed.fights(p) for p in book_pages.values()):
        print(f"  {reached.UNTOLD}")
    for said in longer.lost(raw, {n: x for n, x in book_pages.items() if n in wanted}):
        print(f"  LONG CHALLENGE: {said}")
    for n, xp in reached.fights_lost(made, {n: book_pages.get(n, "") for n in wanted}):
        print(f"  FIGHT LOST: page {n} prints one worth {xp} XP, and no scene has it")
    print(f"{len(raw['scenes'])} scenes, {len(fights)} fights, "
          f"{sum(rests)} nights, {len(rests) - sum(rests)} short rests, "
          f"{time.monotonic() - started:.0f}s\n  wrote {view}\n  next: uv run "
          f"scripts/play.py --play {view} --solo --no-llm")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
