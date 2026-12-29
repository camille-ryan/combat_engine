# ETL

Compendium → `data/game.db` + `localization/names.json`. **Extraction, never
rules.** This component decides what a row's numbers *are*; it never decides
what a row *does*. That is Content's job and the two share no code.

Global rules are in the root `CLAUDE.md`. This file is what is different
here.

## This is where the legal boundary is enforced

Everything an author is ever shown passes through `sanitise.py`. Two files
come out and **neither is redistributable**: `data/game.db` (numbers, plus
the mechanical text each row was written from) and
`localization/names.json` (the names and flavour, kept out of the engine
entirely).

So the rule binding this component specifically: **a printed name must reach
`localization/` and nowhere else.** Not a column, not a spec, not a ref.

```
uv run scripts/leaks.py            has a name got into tracked source
uv run scripts/leaks.py --specs    ...or into a spec or a vocabulary column
```

`--specs` exists because printed reward titles sat in `item.slot` for
months, `_slot` having echoed the printed label. The fix is an
**allow-list** of the words the column may hold — writing the deny list
would itself have been the leak.

## A ref's prefix is the table it was minted from, not the kind of thing

A ref is `<prefix><compendium id>`, and the prefix says **which compendium
table the id came from**. It does not say what sort of thing you are
holding, and in one case it does not even name the right table.

* **A conjuration is `m<ITEM id>c<n>`.** The `m` is a monster prefix and the
  digits are an **item** id, because the creature is a stat block cut out of
  the item's own entry (`_conjured`, `#601`). So looking the number up as a
  monster usually finds something unrelated — most of them collide with a
  real monster id naming a different creature.
* **`i` is every kind of item.** Weapons, implements and armour are all
  `Item` rows in the compendium, so they all take `i`. The prefix is honest
  about the table and silent about the kind.

Camille's ruling on `#1651`, asked whether to re-prefix the conjurations:

> *"can just leave them and explain it for now. It's a minor nuisance and
> I have a similar problem looking up i for item versus implement (and I
> think it includes weapons too). Not worth fixing right now."*

So **leave the spelling, and know the rule when you look a ref up.** `#1651`
holds what the re-prefix would cost if the trade ever changes.

## Rules

* **The build starts from nothing and is idempotent.** It writes beside
  `data/game.db`, swaps the new one in at the end and prints which refs
  moved. The only way to change what is in it is to change a parser. **Never
  patch the database, and never read it in a build**: `db.sealed()` refuses.
* **Parse, or store nothing.** A number you cannot read is `NULL`, not a
  guess. `trap.perception_dc` is the worked example: where a row prints no
  DC the column is `NULL`, read as "cannot be noticed in advance". Storing
  `0` would have meant "everybody notices it".
* **Never derive a number the page prints.** Measured on that same table,
  the per-level median wanders by more than ten — so a formula would have
  been wrong by ten, silently, on the number that decides what a player
  sees.
* **Two `spec` columns are read for *rules*, and the rest only for
  display.** "A spec is prose and reaches no rule" is in three commit
  messages and is **false**:

  ```
  race.spec       -> chargen    speed, fly speed, skill bonuses, surge step
  companion.spec  -> content    the whole stat block
  ```

  Every other `spec` column is read by `api/wire.py` for display and by
  `scripts/spec.py` for a brief, and by nothing that decides an outcome. So
  *"the spec moved, therefore no rule moved"* is safe for the rest and wrong
  for those two — and those two are every character and every companion in
  the game. #442.

  Do not trust a count of the tables from this file; ask the schema, which
  is one query:

  ```
  uv run python -c "from combat_engine.db import game; c=game(); \
    print(sorted(t for (t,) in c.execute( \
      \"SELECT name FROM sqlite_master WHERE type='table'\") \
      if {'ref','spec'} <= {r[1] for r in c.execute(f'PRAGMA table_info({t})')}))"
  ```
* **Two HTML dialects, always.** The compendium holds a later layout
  (`<table class="bodytable">`, `<h2>` action headings) and an earlier one
  (everything in one `<p class="flavor">`), roughly half the heroic monsters
  in each. Parse both and record which a row came from.
* **A printed cross-reference is a ref, not prose.** The commonest shape of
  extraction fault here is a name the database could already resolve
  reaching an author as prose. If a page names another row, resolve it.
* **Prefer the id to the name when the page gives one.** Feat pages link
  their Associated Powers as `href="power.php?id=NNNN"`, and that id *is*
  the engine's `pNNNN`. `_links_resolve` asserts the name resolver against
  those links, so a regression shows up as a number rather than as prose
  that quietly stopped matching.

## Seam

* **`etl` → `content` is zero imports**, and must stay zero. Content reads
  the built database; ETL knows nothing about rows.
* **`etl` → `engine` is function-local only**, pulling enums and tables
  (`DamageType`, `Ability`, `Keyword`, `SKILLS`). Keep them function-local:
  a top-level import pulls in the whole rules kernel. `.importlinter` holds
  the contract. Count the sites rather than quoting a figure:

  ```
  grep -rnE 'from (\.\.|combat_engine\.)engine' src/combat_engine/etl/
  ```
* **Nothing imports ETL to *read* the database.** `game()` and
  `localisation()` live in `src/combat_engine/db.py`, below every component,
  and ETL imports them like everybody else. The one import of this package
  from outside it is `scripts/build.py`, which calls `build()`, the writer.
  `lint.py` fails if `db.py` ever imports from `combat_engine`. #334.
* **What a schema change reaches is every reader of the column.** The tables
  are shared; the module is not.

## Checking

```
uv run scripts/build.py     rebuild; read the report it prints
uv run scripts/leaks.py     and --specs
uv run scripts/mm3.py       published MM3 maths against what the books printed
```

**The build report is the instrument**: parse coverage per table, the
worst-parsed rows, and the `assoc links` ratio. A number moving there is the
signal.

**Everything downstream reads the result** — so after
a rebuild, run `replay.py verify`. A parser change that moves a number moves
every fight.

**And a worktree must not rebuild.** `data/game.db` is a symlink into the
main checkout there, so ETL work happens on `master` or after the branch
merges. `scripts/build.py` refuses outright, with `--force` for the case
where it is genuinely wanted. #857.
