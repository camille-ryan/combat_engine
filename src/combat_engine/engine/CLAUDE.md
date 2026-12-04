# Engine

The rules kernel: events, components, resolution, durations, the grid, turns,
triggers. It decides what *happens*. It does not decide what any row does
(Content) or what the AI chooses (`combat_engine.policy`, which used to live
here and does not any more).

Global rules are in the root `CLAUDE.md`. This file is what is different
here.

## Every change here is expensive, so know why before making one

`audit.py`'s `WIDE` list widens `--changed` back to the **whole corpus** the
moment anything under `engine/` is touched. That is correct — an engine
change moves every row at once, so a narrowed run would not be narrow, it
would be wrong.

**Read the scope and the cost off the run, never off a figure written
here.** `check.py` prints both. A reader pricing an engine change off a
stale corpus size plans against the wrong half of it.

**Two things narrow it honestly.** `scripts/impact.py` holds a recorded map
of which rows execute which engine function, and `check.py` consults it with
**no flag** — an edit inside one `cast.py` method audits the rows observed to
run it. It fails open to WIDE on sixteen conditions and names which; the
root `CLAUDE.md` has the full account. And:

```
uv run scripts/audit.py --calls 'c.foo()'   rows naming a verb — seconds
uv run scripts/audit.py --verdicts          is the verdict itself honest
uv run scripts/audit.py --sample 300        a direction, not a number
```

`--calls` is right for an **additive** verb, which is most engine work. It is
blind to a row that changes behaviour without naming the verb, so it is
evidence the verb works, **never** evidence nothing else broke.

**The wide cost cannot be tuned away.** Read `_changed`'s docstring before
trying: worker counts and chunk sizes were benchmarked, the current setting
is the best available, and repeat runs of the same config vary enough to
swamp the difference.

## The failure mode this component produces

**Silently false.** Not a crash — a predicate reading a field its event
lacks, a gate on a context key that does not exist, a modifier nothing
consults, a symbol spelled correctly with no row behind it. Every one looks
like a working row. Three real ones:

* `c.bonus("initiative")` was read by nothing, because `Initiative.bonus` is
  summed before the d20 and `Mods` is never consulted.
* `ev.duration is When.SAVE_ENDS` — the field is a `str` and the member an
  enum, so the identity test was False on every event the row ever saw.
* `Relations.set` imposed a grab without emitting `ConditionApplied`, so
  every row watching for one was armed, read correctly, and could never
  fire.

So **read the event before reading a field off it**, and the context before
gating on a key. A `getattr` with a default hides the mistake. `lint.py`'s
predicate walk catches some of this and is not a substitute for reading.

## Rules

* **A new verb needs a reader.** A modifier nothing consults is the
  commonest bug in this component's history. `lint.py`'s
  `UNREAD_MODIFIER_KEYS` is the guard.
* **Header is data, body is code.** A row's decorator is read by the UI and
  the AI policy *without running anything*, which is why the attack line and
  the damage expression live there. Resolve anything per-caster in the header
  (see `Attack.ability_for`), never by making the body compute it.
* **Check the verb does not already exist before adding one.** Most wanted
  verbs do: across one issue and five comments, about three quarters of them
  already existed. **Search by what it does, not by its name** —
  `vocab.py --find <words>` over the docstrings first, then
  `vocab.py --brief` for the surface. A `grep` for `def <name>` in `cast.py`
  is the **last** resort, because it asks you to guess the one thing you do
  not know. `content/CLAUDE.md` has the full order.
* **`cast.py` is very large and many agents edit it at once** —
  `wc -l cast.py` for the figure, which grows weekly. `lint.py` walks it for
  a duplicate `def` in a class for exactly that reason.
* **A new `Cast` method or parameter owes a `symbols` regen.**

## The cross-cutting modules

Changing `query.py`, `events.py`, `triggers.py`, `dsl.py`, `components.py`,
`grid.py` or `types.py` reaches most of the tree. **Count the importers
rather than trusting a table** — one goes stale within a fortnight, and has:

```
uv run python -c "import pathlib,re; \
  mods=['query','events','triggers','dsl','components','grid','types']; \
  src=list(pathlib.Path('src/combat_engine').rglob('*.py')); \
  print({m: sum(bool(re.search(rf'from [.\w]*engine[.]?{m} import|from [.]{m} import', p.read_text())) for p in src) for m in mods})"
```

`cast.py`'s own import count badly understates its reach: it is reached as
the `Cast` passed into every power body, not by import.

## AI Policy has moved out

It used to live here as `policy.py`, `doctrine.py` and `threat.py`. It is
`src/combat_engine/policy/` now — **what the AI chooses**, not what the rules
allow, which is a different job from everything in this directory. #228.

**A policy change audits nothing, and that is correct**: it decides among
options the rules already allow, so it cannot break a row. `replay` and
`fight` are its cover, both playing whole fights through the policy, and
both run in `check.py`. Label the issue `policy`.

`engine/__init__.py` no longer re-exports `install`, `take_turn`, `Policy`,
`Memory` or `DoctrinePolicy`; import them from `combat_engine.policy`. The
re-export had to go because `policy` imports `engine`, and keeping it would
have made that a cycle.

## Seam

**These are a gate, not a paragraph.** `.importlinter` holds the contracts
and `check.py --only seams` asserts them in under a second, so what follows
is checked rather than believed.

* **Engine must not reach into `content/`.** It does, at a handful of sites
  in `query.py` and `cast.py`, all function-local to dodge the import cycle,
  with `.importlinter` naming exactly which. The kernel needs a spawner and
  a row lookup, which means **the kernel cannot run without a built
  database**. **Do not add another**; if you need one, that is the issue to
  file. No count and no line numbers here — both have rotted once already,
  and the contract is the only record that cannot.
* `engine` → `etl`, `engine` → `api` and `engine` → `chargen` are all
  **zero**. Keep them zero. The `chargen` edge existed once, for two armour
  constants, and what it cost was not the edge but what it made true further
  out: `etl.build → engine.skills → chargen → content` made the root file's
  *"etl → content is zero"* false as a claim about the graph. A printed table
  is not behaviour, so those constants live in `combat_engine/armour.py`,
  below every component. The edge is **gone** rather than allow-listed,
  which is why its contract carries no `ignore_imports`. #852.
* **Nearly every content module imports from here**, so a signature change
  here is a content-wide change. Say so in the commit, and count it if you
  need the number:
  `grep -rl 'combat_engine.engine' --include='*.py' src/combat_engine/content/ | wc -l`.
