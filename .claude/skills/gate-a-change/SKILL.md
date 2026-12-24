---
name: gate-a-change
description: What to run before committing, merging or pushing in this repo — the per-component cost of a gate, the impact map, batching, and the six jobs that have a single owner. Load before you commit.
---

What covers a change here, and what it costs. The repo-wide rules are in
`CLAUDE.md`; this is the procedure.

**These are instruments, not tests.** Each plays the real thing and reports
what it saw. There are no unit tests and none should be written.

```
uv run scripts/check.py           every instrument
uv run scripts/check.py --fast    skip the two that start a server
uv run scripts/check.py --all     audit every row, not only changed ones
```

## Cadence

* **`check.py` per commit.** Narrow; seconds to a couple of minutes.
* **`check.py --all` once before a push**, not once per commit, and **by
  whoever pushes** — nothing else settles it. It is the only invocation that
  clears the whole-tree debt, and `check.py` names that debt and
  **withholds "all instruments clean"** until it is paid.
* **Before a push the two machines share it**: `both.py desktop`, `both.py
  here`, then `both.py read`, which names any check with no result. Each check
  runs once, on one commit. Any later commit owes the checks it touches again.
* **It is ~30–50 minutes, so batch the work that owes one.** Camille's
  caveat on `#1055`:

  > *"option 2 is fine with the caveat that long-duration sweeps should be
  > done infrequently and consequently work should be batched
  > intelligently."*

  A sweep per fix cost over an hour and a half in one session for work that
  warranted a single run. **Finish the batch, run the cheap gates, sweep
  once.** A sweep that *discovers* breakage instead of confirming it gets
  paid for three times over.
* **`--only <name>`** while iterating on one instrument's finding.
* **There is no overnight net.** The nightly is retired. Nothing settles the
  wide debt automatically and nothing claims to.
* **Commit the batch *before* launching `--all`.** A sweep on a dirty tree
  certifies no commit and withholds the baseline. #469.
* **After a rebuild the next run is wide, once.** `data/game.db` is
  git-ignored and every monster number is read from it, so a rebuild moves
  rows no path test can see.
## What a change costs to gate, by where it lands

| a change under | what it costs |
|---|---|
| `engine/` | WIDE, and the impact map can narrow it |
| `etl/` | WIDE **plus** a rebuild |
| `chargen/` | WIDE — `audit.py` imports it, so the dependency is real |
| `story/` | **no audit at all** — exempt, and measured; see below |
| `scripts/audit.py` | WIDE |
| `policy/` | **no audit at all** — `replay`, `fight` and `api_smoke` are the cover |
| `scripts/` (anything else) | narrow: run that instrument, plant it |
| `content/` | narrow, by file |
| a `.md` **anywhere**, including inside a WIDE component | narrow — about two seconds, and it says `SKIPPED` rather than claiming green |

`policy/` costing nothing is deliberate: a policy change decides what the AI
*chooses* among options the rules already allow, so it cannot break a row.

### `story/` earns no audit at all, and that is measured

`audit.NARROW` exempts `src/combat_engine/story/` as a path prefix, so **no
file under it buys the corpus** — not the conversation layer, and not the
board-fielding half either. `#788` had put it in `WIDE` by analogy with
`etl/` and `chargen/`, off the observation that a `story/` change selected
0 rows. Nobody checked the dependency, and it does not hold: `etl/` moves
`game.db`, which every row reads; `chargen/` builds every sheet and
`audit.py` **imports it**; `story/` fields the boards a *campaign* plays
on, while `_board` builds its own.

Measured by firing rows through `_audit_once`, the production path, and
asking what got imported:

```
4 rows posed:  28 engine modules, chargen, and ZERO story modules
```

So a `story/` change cannot move a row this instrument fires, and the 0
rows `#788` saw was the correct answer to the question it asked. #1775.

**`audit` is not `story/`'s cover and never was** — `play` and `play-god`
are, playing a whole adventure through a roleplay scene, a challenge, a
fight and a rest. Run what can observe the change:

```
uv run scripts/check.py --only seams,leaks,leaks-modules,specs,cited,play,play-god,docs
```

**`leaks-modules` is not optional there and is the one people drop.** It is
the only pass that compares a tracked file against *a module's* cast; every
other leak pass compares against the compendium, and a module's cast was
never in it. It caught a real leak on the run that prompted this while
`leaks`, `specs` and `cited` were green on the same file.

**The exemption rests on a measurement, so it is guarded.**
`audit._story_untouched` asks `sys.modules` *after* the rows have fired —
an import inside a function is invisible until it runs — and reddens the
run naming the modules if anything under `story/` was loaded. The day
something `audit.py` imports reaches into `story/`, this exemption becomes
`#788`'s bug reintroduced under a `check.py` that says `ok audit`. Do not
silence it.

Read the cost off `check.py --history` rather than from any figure here.

## The impact map narrows an engine change, with no flag

`scripts/impact.py` holds a recorded map of which rows actually execute
which engine function, and a plain `check.py` consults it. **No flag,
deliberately**: the map narrows on a recorded observation, so a forgotten
narrowing costs nothing, where `--calls` narrows on a claim nothing checks
and so is opt-in.

* **It fails open on sixteen things and says which every time.** The list is
  in `impact.py`'s module docstring, numbered, and that is the only copy.
* **What it cannot see**: a row added or rewritten since the map was
  recorded, and a row that does not reach the changed function today but
  would after the change. **The backstop is the wide sweep before a push.**
* **A function the map has never seen does not read as a dead one.** It asks
  git whether the function's own lines have moved since `recorded_at` and
  goes WIDE when they have — so an incremental recording must **not** advance
  `recorded_at`.
* **It tops itself up** on a clean `check.py`, recording the rows the commit
  touched, so a verb is in the map one commit after it is written. It
  declines out loud on a red run, a sampled map, a **void** map, and above
  budget.
* **A full recording is 1.3–3.0 hours** and is a **named job**: the trigger
  is `check.py` printing `impact map: VOID`, the owner is whoever rebuilt the
  database. There is **no resume** — an interrupted run costs everything and
  corrupts nothing. Launch it **detached** (`nohup … & disown`) and verify by
  checking that *specific pid*. `--core sysmon` is refused by `--record` and
  the `--help` text misleads about it.
* **Read the block rate, not the ETA.** The corpus is sorted with the
  expensive families first, so the instrument's own ETA is wrong by about 4x
  for the first fifth of the run. #1159.

## Batch the gate, not the proof

The expensive checks are per-*run*, not per-change, so N changes behind one
gate cost what one change costs.

```
per change     a narrow proof -- the parse-level harness (seconds) or the
               instrument itself (<1s) -- plus a plant that goes red
batch          every ETL change -> ONE rebuild
after rebuild  diff EVERY spec table, four leak gates, ONE wide sweep
the sweep      `audit.py --since`, NOT a plain run
separately     baseline writes, their own commit, per-field diff read
```

* **"EVERY", and do not trust a count of the tables.** Ask the schema:

  ```
  uv run python -c "from combat_engine.db import game; c=game(); \
    print(sorted(t for (t,) in c.execute(\
      \"SELECT name FROM sqlite_master WHERE type='table'\") \
      if {'ref','spec'} <= {r[1] for r in c.execute(f'PRAGMA table_info({t})')}))"
  ```
* **A committed batch empties `--changed`**, so a plain `check.py` audits
  nothing and says so. `--since` measures from the last *completed* full
  sweep and is the invocation a batch wants. Only the third exit code tells
  a skip from a pass.
* **The narrow proof is what makes batching safe.** Without it batching is
  how a regression hides: one fix was verified against **one** spec table of
  many and the ones it missed held a regression. `etl/` is reproducible
  without a rebuild — a parse-level harness reproduced that bug and proved
  its fix in **3 seconds**.
* **Baselines stay a separate commit.** A batch moving three baselines at
  once cannot say which change shrank which — read the per-field diff, never
  the headline.
* **`audited.json` holds a sha, six counters and four per-ref lists**, and
  the lists are *stricter* than the counters: a silent row **not** on the
  list is red, and a listed row that **works** is also red. **The numbers
  are deliberately not written here** — they decay on every sweep:

  ```
  uv run python -c "import json;d=json.load(open('scripts/fixtures/audited.json'));print({k:(len(v) if isinstance(v,list) else v) for k,v in d.items()})"
  ```

## Per-commit evidence

* **`--calls` is the per-commit evidence for a new verb.**
  `audit.py --calls 'c.light()'` is seconds, where `_changed` widens to the
  whole corpus for **any** change under `engine/` — a comment included. It
  is evidence the verb works, **never** that nothing broke. A genuinely new
  verb is now narrow without it too, by the same argument reached
  automatically. #1194.
* **`drivers.py --tries 40` once per BATCH, not once per push.** Nothing
  else in the narrow gate set runs the rule suite — `ruff`, `lint`, `audit`,
  `replay`, `leaks`, `symbols` and `todo` all pass while a `drivers` rule is
  red. Measured after 18 commits of narrow gating: red in **17 rules, 35
  arms**, and **every one was a correct later commit invalidating an older
  rule's assertion.** Not one rule was wrong when written, which is exactly
  why no narrow gate could see it.

  Default 250 before a push, `--tries 40` per commit. **And adding a rule
  means running the suite, not the rule** — a new rule's own key passing
  says nothing about the registry it was added to.
* **`--only scorecard` on a `policy/` change**, with `scorecard.py --save`
  when the change *is* the improvement. It is paused out of the default run:
  2 red runs in 108 is a measurement, not a gate.

## Costs

**Read every timing off `check.py --history`**, which is the ledger and the
only count nobody has to re-measure. `audit` wide and `drivers` are the two
walls and dominate everything else; `drivers` does **not** narrow, so it is
the wall-clock floor of every narrow run. The lanes buy little because
`audit` is solo.

Use the narrow forms:

```
uv run scripts/audit.py --changed          rows in changed files
uv run scripts/audit.py --calls 'c.foo()'  rows naming a verb
uv run scripts/audit.py --verdicts         is the verdict itself honest
uv run scripts/audit.py --sample 300       a direction, cheaply
```

## A worktree merges on whatever looked at its rows

The gate asks the narrow question — **has anything looked at the rows this
change can affect?** — and the last line of every run answers it:

| what ran | verdict |
|---|---|
| nothing under `engine/` changed | merge; `audit --changed` covered it |
| the map **narrowed** | merge; those rows are green — a wide sweep is still owed before the push |
| the map narrowed to **nothing** | merge; every changed function is code no row executes |
| the map **refused** (wide) | the wide sweep is owed first — nothing has looked at the rows |
| `--all` already ran clean | merge |

`check.py` tells a map *refusal* apart from a map with *no opinion* — they
are opposite answers and collapsing them was a bug in the first draft.

---

**Six jobs have a single owner**, and it is whoever owns the tree: rebuild,
wide sweep, impact-map record, baseline writes, merge, push. See
`CLAUDE.md`, *Who runs the gates*.
