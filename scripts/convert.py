#!/usr/bin/env python
"""Convert an adventure into a playable module. Arm three, end to end.

    uv run scripts/convert.py modron-ocr              the whole thing
    uv run scripts/convert.py modron-ocr --pages 8-25  one chapter
    uv run scripts/convert.py modron-ocr --pages all   setting pages too
    uv run scripts/convert.py modron-ocr --dry         report, write nothing
    uv run scripts/convert.py modron-ocr --skeleton    stop before enriching
    uv run scripts/convert.py modron-ocr --budget 3600 stop and stay resumable

`propose.py` is the arm and `#1796` is the goal: drop in an adventure from
any edition and have a local model parse it to a playable state. This is
the command that does it.

**It exists because every arm-three result on record came from a scratchpad
script.** The 2e conversion -- 129 pages, 312 candidates, 45 scenes -- was
produced by a file written for that run and thrown away, which made the
headline result reproducible only by its author, by hand. Camille:

> *"the enriching would have to be a repeatable LLM driven process, not a
> one-off back and forth"*

`#1833`. Nothing here is new work: every stage below was already measured,
and what was missing was the thing that runs them in order.

## The stages, and what each can refuse

* **propose** -- both finders, deduplicated. Generous on purpose: 10% of
  the typographic candidates are a scene or a sub-block (`#1820`), and
  the adjudicator is the filter.
* **adjudicate** -- the batched three-way ruling, **checkpointed per
  batch**. A kill costs only the batches it had not reached, and resume
  is exact (`#1824`).
* **build** -- `as_module` into `v3/`, written through `intake.write` so
  the view is atomic and the ledger lands beside it.
* **enrich** -- per scene from its own pages, in **batches**, so one
  scene the loader refuses costs a batch and not the module.
* **report** -- what the run produced, and every discard with its reason.

## Why enrichment is batched and the ruling is not

`module.parse` is all-or-nothing: ~150 checks accumulate and any of them
raises, so one bad enrichment makes the whole file unloadable for a
campaign reading it. `intake.enrich` validates the candidate before it
renames, so a refusal costs the batch and nothing else. Adjudication has
no such hazard -- a ruling is a row in a checkpoint -- so it batches only
for the model's sake.

## ON BY DEFAULT: `outline.json` is two different artifacts

`--no-outline` exists because withholding the outline measured *better* on
`keep`: recall stayed at 100% and precision went 50% -> 70%, and the page
it removed is the one that killed the party at `#1821`'s duplicate fight.
That reading is sound and it does not generalise, which I found by running
this command on the 2e module and getting **2 scenes where the same
checkpoint had produced 45**:

```
                      candidates   outline   typographic
use_outline=True             312       273            39
use_outline=False             39         0            39
```

**87% of that module's candidates are outline headings.** The two modules
differ in what `outline.json` *is*:

* on `keep` it is a **PDF bookmark tree**, written by the publisher, and
  its headings turned out to be a worse signal than the page text;
* on a transliterated source it is written by `importer.extract_text` from
  the markdown `#` headings -- it **is** the extracted document structure,
  and the typographic finder has little to add because the structure was
  already recovered upstream.

Same filename, same field, different kind of thing. So the default is ON:
losing 20% precision is a bad trade and losing 43 of 45 scenes is not a
trade at all.

## What this does NOT do

* **It does not build the entity graph.** `scripts/ingest.py` is that
  stage, it reads the same pages, and it is a separate command on purpose:
  a different failure mode (`#1831`) and a different cost.
* **It does not set the party's level.** A module states one; a
  multi-chapter adventure states several and `Module.party_level` is one
  field. Open question, not guessed here.
* **It does not check that the creatures exist.** `play.py --cast` asks
  that and needs a built database, which this deliberately does not.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import heavy
from combat_engine.story import intake, llm, propose, shelf
from combat_engine.story import module as module_mod

#: Scenes enriched per publish. Small, because `module.parse` is
#: all-or-nothing and a batch is what a refusal costs.
BATCH = 5


def _pages(spec: str, module_id: str) -> list[int]:
    """The pages to read. By default, the adventure pages and no others."""
    folder = propose.MODULES / module_id / "pages"
    if not folder.is_dir():
        raise SystemExit(f"no pages under {folder}. Run play.py --import first.")
    if spec and spec != "all":
        lo, _, hi = spec.partition("-")
        return list(range(int(lo), int(hi or lo) + 1))
    pages = shelf.pages_in(folder)
    if spec == "all":
        return sorted(pages)
    found = shelf.adventures(pages)
    print(f"{module_id}: {shelf.say(found, len(pages))}")
    return [n for n in sorted(pages) if any(a <= n <= b for a, b in found)]


def convert(module_id: str, *, pages_spec: str = "", dry: bool = False,
            skeleton: bool = False, budget: float = 0.0,
            batch: int = BATCH, use_outline: bool = False,
            url: str = "http://127.0.0.1:11434",
            model: str = "qwen3:14b") -> int:
    """Propose, adjudicate, build and enrich. Returns a shell exit code."""
    pages = _pages(pages_spec, module_id)
    if not pages:
        print("  Nothing to play, so no scenes are made. Add it to what the "
              f"campaign knows:\n  uv run scripts/ingest.py {module_id}\n  "
              "If that is wrong, --pages all converts it anyway.")
        return 1
    arm = propose.ARM
    into = intake.where(module_id, arm)
    print(f"{module_id}: {len(pages)} page(s), arm {arm}, "
          f"{'DRY -- nothing will be written' if dry else into}")

    # -- propose and adjudicate -------------------------------------------
    started = time.monotonic()
    checkpoint = None if dry else into / "rulings.jsonl"
    if checkpoint is not None:
        checkpoint.parent.mkdir(parents=True, exist_ok=True)
    fold = propose.same_heading(llm.Role(
        model=model, base_url=url, temperature=0.0, max_tokens=600,
        num_ctx=8192, timeout=200, think=False))

    def same(places: list[propose.Candidate]) -> str:
        heavy.card(url, f"convert.py {module_id}")
        return fold(places)

    ruled = propose.adjudicate(
        module_id, pages, classify=intake.classifier(), same=same,
        use_outline=use_outline, checkpoint=checkpoint, budget=budget)
    print(f"\n  ruled {len(ruled.rulings)}  resumed {ruled.resumed}  "
          f"unruled {ruled.unruled}  {ruled.seconds:.0f}s")
    print(f"  actions {ruled.actions}")
    print("  labels every chapter has, folded: "
          + (", ".join(sorted(ruled.parts))
             or "none, or no model answered at " + url))
    if ruled.stopped:
        # **Said out loud, because a stopped run looks like a finished one.**
        # The checkpoint makes it resumable; nothing else says it was cut.
        print(f"  STOPPED: {ruled.stopped}. Re-run to carry on from the "
              f"checkpoint.")
    for page, _text, why in ruled.refused:
        print(f"    refused p{page}: {why[:88]}")

    # -- build -------------------------------------------------------------
    raw = propose.as_module(module_id, ruled, pages)
    if not raw.get("scenes"):
        print("\n  no scene survived adjudication, so there is no module to "
              "build. Nothing written.")
        return 1
    print(f"  heroes begin at level {raw['party_level']}" + (
        "" if propose.begins_at(module_id) else
        ": no page says whom it is for, so look on its cover"))
    built = intake.Built(module=raw)
    try:
        module_mod.parse(raw, into / "module.view.json")
    except module_mod.ModuleError as exc:
        # **Parsed before it is written, never after.** A file that will not
        # load is worse than no file: `play.py --validate` on it reports the
        # loader's complaint about our own output.
        lines = str(exc).splitlines()
        print(f"\n  the skeleton does not load, so nothing was written:"
              f"\n    {lines[1].strip() if len(lines) > 1 else exc}")
        return 1
    if not dry:
        view, _ledger = intake.write(built, module_id, arm)
        print(f"\n  wrote {view.relative_to(propose.MODULES.parent)} "
              f"({built.scenes} scenes)")
    else:
        print(f"\n  skeleton loads: {built.scenes} scenes (not written)")

    # -- enrich ------------------------------------------------------------
    if skeleton or dry:
        print("\n  stopping before enrichment"
              f"{' (--skeleton)' if skeleton else ' (--dry)'}")
        return _report(module_id, raw, arm, started, enriched=0, refused=[])
    ids = [s["id"] for s in raw["scenes"]]
    classify = intake.classifier()
    # **The model-driven roster reader, for a page the 4e regex cannot
    # read.** `enrich_scene` tries `roster_in` first and only calls this
    # when it finds nothing, so a 4e module pays for it never. `#1834`.
    read_roster = propose.roster()
    published: list[str] = []
    refused: list[tuple[list[str], str]] = []
    discards = 0
    for at in range(0, len(ids), batch):
        some = ids[at:at + batch]
        got = intake.enrich(module_id, some, classify=classify,
                            roster=read_roster, arm=arm)
        discards += len(got["discards"])
        if got["refused"]:
            refused.append((some, got["refused"]))
            print(f"    batch {at // batch + 1:>3} REFUSED: "
                  f"{got['refused'][:80]}")
        else:
            published += got["published"]
            print(f"    batch {at // batch + 1:>3} published "
                  f"{len(got['published'])}, {len(published)} of {len(ids)}, "
                  f"{time.monotonic() - started:.0f}s", flush=True)
    print(f"\n  enriched {len(published)} of {len(ids)}, "
          f"{sum(len(b) for b, _ in refused)} in refused batches, "
          f"{discards} discard(s)")
    fresh = module_mod.load(str(into / "module.view.json"))
    return _report(module_id, {"scenes": [
        {"id": s.id, "kind": s.kind} for s in fresh.scenes.values()]},
        arm, started, enriched=len(published), refused=refused)


def _report(module_id: str, raw: dict, arm: str, started: float, *,
            enriched: int, refused: list[tuple[list[str], str]]) -> int:
    """What the run produced. Printed whether or not anything was written."""
    kinds: dict[str, int] = {}
    for scene in raw.get("scenes", ()):
        kind = str(scene.get("kind", "roleplay"))
        kinds[kind] = kinds.get(kind, 0) + 1
    print(f"\n{module_id}: {sum(kinds.values())} scene(s) "
          f"{dict(sorted(kinds.items()))}")
    frontier = intake.ready(module_id, arm)
    if frontier:
        print(f"  frontier    {len(frontier)} scene(s) released to a player")
    if refused:
        # **A refused batch is a hole in the module and is named.** The
        # scenes in it keep whatever the skeleton gave them, so the module
        # still loads and still plays -- it is simply thinner there.
        print(f"  REFUSED     {len(refused)} batch(es) did not publish; "
              f"those scenes are still the thin skeleton")
    print(f"  {time.monotonic() - started:.0f}s total")
    print(f"\n  next: uv run scripts/play.py --validate "
          f"{intake.where(module_id, arm).relative_to(propose.MODULES.parent)}"
          f"/module.view.json")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("module", help="a folder under modules/")
    ap.add_argument("--pages", default="",
                    help="e.g. 8-25, or `all`. Default: the pages "
                         "`story/shelf.py` finds an adventure on")
    ap.add_argument("--dry", action="store_true",
                    help="run it and report, write nothing")
    ap.add_argument("--skeleton", action="store_true",
                    help="build the thin module and stop before enriching")
    ap.add_argument("--budget", type=float, default=0.0,
                    help="seconds to spend adjudicating before stopping. "
                         "The run stays resumable: re-run to carry on from "
                         "the checkpoint")
    ap.add_argument("--url", default="http://127.0.0.1:11434",
                    help="where the model for repeated headings is served")
    ap.add_argument("--model", default="qwen3:14b",
                    help="asked once about each repeated heading. The rest "
                         "of the run uses the local 7B")
    ap.add_argument("--batch", type=int, default=BATCH,
                    help=f"scenes enriched per publish (default {BATCH}). "
                         f"`module.parse` is all-or-nothing, so this is "
                         f"what one refusal costs")
    ap.add_argument("--no-outline", dest="outline", action="store_false",
                    default=True,
                    help="do NOT offer outline.json's headings as "
                         "candidates. Measured on one PDF-sourced module, "
                         "withholding them cost precision 50%% -> 70%% and "
                         "removed the page that killed the party at a "
                         "duplicate fight -- but see ON BY DEFAULT in this "
                         "file's docstring: on a transliterated source the "
                         "outline IS the extracted structure and 87%% of "
                         "the candidates, so withholding it loses the "
                         "module")
    args = ap.parse_args()
    return convert(args.module, pages_spec=args.pages, dry=args.dry,
                   skeleton=args.skeleton, budget=args.budget,
                   batch=args.batch, use_outline=args.outline,
                   url=args.url, model=args.model)


if __name__ == "__main__":
    raise SystemExit(main())
