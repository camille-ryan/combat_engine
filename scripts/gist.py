#!/usr/bin/env python
"""Read an imported adventure's encounters for their gist, with a local model.

    uv run scripts/gist.py modron-ocr --url http://localhost:11435 --model qwen3:14b
    uv run scripts/gist.py modron-ocr --pages 36-42 ...     some pages only

Starts from what `convert.py` built (`v3/`), asks about every page, and
writes `v4/` beside it, so the two can be played against each other. Answers
are kept in `v4/gists.jsonl` as they arrive: stop it and run it again to
carry on. Delete that file to ask afresh.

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

from combat_engine.story import gist, importer, intake, llm, propose
from combat_engine.story import module as module_mod

ARM = "v4"


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("module", help="a folder under modules/")
    ap.add_argument("--url", default="http://127.0.0.1:11434")
    ap.add_argument("--model", required=True)
    ap.add_argument("--pages", default="", help="e.g. 36-42. Default: all")
    args = ap.parse_args()

    source = intake.where(args.module, propose.ARM) / "module.view.json"
    if not source.exists():
        raise SystemExit(f"no {source}. Run scripts/convert.py first.")
    into = intake.where(args.module, ARM)
    into.mkdir(parents=True, exist_ok=True)
    kept = into / "gists.jsonl"
    known: dict[tuple[str, str], gist.Gist] = {}
    if kept.exists():
        for line in kept.read_text().splitlines():
            row = json.loads(line)
            known[row["title"], row["page"]] = gist.Gist(**row["gist"])
    lo, _, hi = (args.pages or "0-99999").partition("-")
    wanted = range(int(lo), int(hi or lo) + 1)
    at = 0

    old = json.loads(source.read_text())
    ask = gist.reader(llm.Role(
        model=args.model, base_url=args.url, temperature=0.0,
        max_tokens=900, num_ctx=8192, timeout=600, think=False),
        party=int(old.get("party_size", 4)))

    def text(page: int) -> str:
        nonlocal at
        at = page
        return (intake.page_text(args.module, page, page)
                if page in wanted else "")

    silent = 0

    def read(title: str, body: str) -> gist.Gist | None:
        nonlocal silent
        if (title, str(at)) in known:
            return known[title, str(at)]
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

    started = time.monotonic()
    raw = gist.weave(old, text, read,
                     say=lambda line: print("  " + line, flush=True),
                     chapters=gist.chapters(json.loads(
                         (importer.MODULES / args.module / "outline.json")
                         .read_text())))
    raw["_arm"] = ARM
    view = into / "module.view.json"
    module_mod.parse(raw, view)
    view.write_text(json.dumps(raw, indent=2, ensure_ascii=False) + "\n")
    rests = [s["extended"] for s in raw["scenes"] if s["kind"] == "rest"]
    fights = [s for s in raw["scenes"] if s["kind"] == "combat"]
    print(f"\n{len(raw['scenes'])} scenes, {len(fights)} fights, "
          f"{sum(rests)} nights, {len(rests) - sum(rests)} short rests, "
          f"{time.monotonic() - started:.0f}s\n  wrote {view}\n  next: uv run "
          f"scripts/play.py --play {view} --solo --no-llm")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
