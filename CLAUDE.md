# CLAUDE.md

Operative rules, and this file is what must be obeyed. Component rules live
in a `CLAUDE.md` inside each component directory — read the one you are
working in.

**Reasoning goes in a sibling `NOTES.md`, never in a `CLAUDE.md`.** Keep it —
several rules in this tree exist *because* a short version got misread — but
keep it there, where it is not auto-loaded. `scripts/docs.py` holds a line
budget per file and gates the self-correction narrative that used to fill
them; lowering a budget follows a trim and never the reverse. **Load the
`edit-claude-md` skill before adding anything to one.**

**`CONTRIBUTING.md` is stale** and contradicts this file on the name rule.
Do not work from it. #1748.

## Issues are the tracker

**Read every comment on an issue before working on it.** All of them, every
time, and on any issue it links to — `gh issue view N --comments`. In this
repo **the body is the stale part and the comments are the current state**,
routinely: an issue's last comment has reversed its own verdict, an entire
design has lived only in comments, and a body's census has been off by
tenfold. Reading a body alone has already cost a re-triage.

* **File an issue as work comes up**, not at the end of it. An unfiled
  finding is lost.
* **One issue names one gap in one component.** An issue spanning two is two
  issues. The same rule applies to markers and for the same reason: one
  symbol serving three needs made twelve rows report ready when a third of
  it landed.
* **Put new state in a comment**, not by editing the body. That is what
  keeps the convention working.
* **Close with the measurement**: what landed, what moved, how it was
  verified. "Done" is worth nothing to the next reader. **Say what you did
  *not* do, too.**
* **Triage before working.** Prefer the issue that unblocks others.
* **An issue's census is a floor, not a measure.** Re-measure before
  planning against it.

### A `question` tag carries a plain-language version, as the last comment

Camille, asked directly, 2026-11-06:

> *"can we make it required that when you add a question tag to an issue
> you give an ELI5?"*

Required, and `scripts/questions.py` is the gate. It reports three states,
which are three different jobs:

| | meaning |
|---|---|
| parked | your ask is the last comment, in plain words — waiting on Camille |
| **ANSWERED** | *Camille's* comment is last, so it is waiting on **you** — act on the ruling and drop the tag, or re-ask |
| **NO ELI5** | tagged with no plain-language version — the thing this rule forbids |

**What the plain version holds**: what is broken, what is being asked, what
each option means, and your pick. Short sentences, no jargon, no line
numbers. The technical comment stays above it.

**Last comment, not any comment**, for this section's own first reason: the
bottom of the thread is where the current state lives, so an ELI5 buried
under four later notes of yours is not the thing Camille reads. It is found
by its **heading** — use one of: Plain version, Plain English, In plain
terms, ELI5, What I need from you, Your options.

### Check a cited blocker's state before planning around it

An issue saying *"blocked on #N"* is a claim about #N **on the day it was
written**, and nothing re-checks it. A single triage sweep found **nine**
open issues citing a blocker or tracker that had since closed.

**It is one command** — `gh issue view N --json state` — and it is the
cheapest check on this list by an order of magnitude. Do it for every
blocker an issue names *before* believing the issue is held.

Two things make this worse than ordinary staleness. **A closed blocker reads
exactly like a live one**, so the issue looks correctly parked rather than
wrong. And **the pointers chain**: one issue was re-pointed from a dead
blocker to a second dead one, so a reader following the thread lands on a
stale answer and may stop there. The same applies to a pointer **in code**.

### A quoted rules table is evidence a table exists, not evidence of its contents

**Read the page in `resources/` before writing one into code** — the PDFs
extract with `pypdf`. Measured over five issues quoting a table: **the
numbers were right in 5 of 5 cases, and what went wrong was always the
structure around them** — which table a row came from, which columns were
dropped (a `Level` column, silently), which file holds the other half,
whether the table is there at all.

The worked example: pairing a banded damage table with a per-level DC table
misaligns in the **row keys**, so nothing raises and a level-5 trap reads
one edition's damage beside another's DCs.

So: **say in the code which printing a table came from and what could not be
verified.** And two one-command checks, each of which has been got wrong
here:

* **`ls resources/` before declaring a source absent.** A session opened the
  wrong one of two similarly-named PDFs, found no table, and concluded the
  source was absent. Do not quote a count of what is in there — run
  `ls resources/*.pdf | wc -l`.
* **`grep` a distinctive phrase from a table's *body* before declaring the
  table absent.** A heading is the least reliable thing to search for: it is
  the text most likely to be set in a display face that extracts as
  nonsense. Three searches for one heading came back empty while a body row
  found the page immediately, and **"the table does not exist" was the wrong
  answer** — Camille corrected it. **A failed search is not an absent
  table.**

### Searching `game.db` is not searching the compendium

`data/game.db` is the **built output**, so it can only ever report what ETL
already imports. The source is `compendium.sqlite` in the repo root,
git-ignored, and it is a different schema: `Item`, `Power`, `Monster` with a
`PlainTxt` column.

**So an absence in `game.db` is a claim about ETL, never about the source.**
The two readings have opposite owners — a missing importer is work we can
do, a missing page is not — and they are told apart by one query against the
other file.

**And finding the rows does not tell you why they were missing.** A
measured case: 35% of one table's rows are absent from `game.db` and **97%
of that is deliberate**, excluded by a level ceiling. That reads exactly
like a broken importer until the exclusion is read. #1581.

### Labels

**Four** orthogonal axes. Pick one from each that applies.

* **Component** — `etl`, `engine`, `content`, `wire`, `ui`, `policy`,
  `chargen`, `story`. Exactly one. `policy` is the **AI policy** —
  `src/combat_engine/policy/`, what the AI chooses — and nothing else.
* **`instruments`** for `scripts/`, which belongs to no component. If the
  fix is in `scripts/`, it is `instruments`; if the deliverable is a row or
  a marker, it is the component that owns the row. Eight issues about an
  instrument were filed against a component because this list did not
  mention the label.
* **Kind** — `bug`, `balance`, `documentation`, `enhancement`.
* **Content type**, when it is content work — `monsters`, `powers`,
  `items`, `feats`, `features`.
* **`lowest priority`**, and only on Camille's say-so. *"Wanted eventually,
  explicitly deferred."* Asked for on `#1653` in those words. **It is not
  `wontfix` and not a `declined=` marker** — both of those mean nobody is
  coming back; this means somebody is, later. A triage sweep skips these
  rather than re-deciding them.

  **A label alone is not the record.** `scripts/rules.DEFERRED_ROWS` holds
  the deferral *with its count*, and `rules._deferred` goes red when the
  number moves — because a decision taken about 89 rows is not a decision
  about 90, and an absence nobody counts is indistinguishable from an
  oversight. Ask the table, which cannot decay:

  ```
  uv run python -c "import sys; sys.path.insert(0,'scripts'); import rules; \
    print([(k, n) for k, _f, n, _why in rules.DEFERRED_ROWS])"
  ```

**`claude` cannot be read in either direction.** It is on about three
quarters of issues and inconsistently applied, and contiguous runs of
Claude's own filings carry no label at all. **Do not infer authorship from
it.** Either apply it on every filing or invert it to mark the ones Camille
opens.

## Attribution: the record cannot tell Camille's words from Claude's

| where | distinguishes? |
|---|---|
| git commits | **yes** — author is `Claude (Camille)` |
| issue comments | **no** — every one is authored `camille-ryan` |
| the `claude` label | **no** |
| in-code notes | **no** — most are a bare "Camille's call/rule" |

So **git history is the only audit trail**, and every *"Camille's call"* in
this tree is Claude's paraphrase of a chat turn with nothing to check it
against. That has cost: a paraphrased ruling was quoted onward as governing,
**Camille did not recall making it**, and the real ruling given the next day
was the opposite. A paraphrase had been steering the design.

* **An attribution carries a verbatim quote, in a blockquote, or it says it
  is a paraphrase.** A quote is checkable against a transcript; "Camille's
  call: X" is not.
* **Sign every issue comment** — a trailer, *"Claude, posting on Camille's
  behalf"* — so the author field being `camille-ryan` stops misleading.
* **A ruling is recorded as a quote, not a summary**, on the issue it
  governs.
* **When a note says Camille ruled something, the quote is the evidence.**
  Without one, treat it as Claude's reading and say so.

## The one rule

**A name must not enter a tracked file.** Specs come out of
`scripts/spec.py` with flavour stripped and every reference as a ref. Prose
lives in git-ignored `localization/`. This is the legal basis of the
project: game systems are not copyrightable and prose is.

It binds **what an author sees and what the repo holds**, not what can ever
be looked at. Not a comment, a docstring, a variable, a commit message, an
issue, a column. `scripts/leaks.py` checks both halves and has caught a real
one. **This half is absolute.**

**But the places are not equally urgent.** Camille's ordering, #447:

| | where | |
|---|---|---|
| 1 | **a player is shown it without `localization/`** | *critical* |
| 2 | in the code | near-critical |
| 3 | in an issue or a commit message | avoid, do not chase |

> *"I'm not too worried about git history. It's only truly important that
> none of it gets in code, and CRITICALLY that no wotc content gets
> displayed to a user who doesn't have the localization file."*

So **fix tier 2 when you find it, and strive for tier 3.** A message is
editable for exactly one moment, so the hook there is the right amount of
effort. **Never rewrite tracker history for it.**

```
git config core.hooksPath hooks     once per clone
```

`hooks/commit-msg` is tracked and refuses a message carrying a printed name,
naming the ref, with HEAD unmoved. #1035.

Tier 1 is the one worth an instrument and `#467` is that gap — **deferred**,
on Camille's call: *"defer 467. I don't really care until I try to
distribute it."* The right trigger is **before the first distribution**;
until then the exposure is "unverified" rather than "known broken". The
issue holds the design and its two load-bearing proofs.

* **A content agent is shown each name beside its ref, and writes only the
  ref.** This replaced "shown no name, ever" on 2026-10-12, on Camille's
  call:

  > *"We originally created this method to keep agents from accidentally
  > including power names, and I think it's created problems where an agent
  > doesn't know when something refers to itself. Instead, we should supply
  > the agent the name and its ref, and give it explicit instructions to only
  > use the ref from localization instead of the name."*

  The old rule meant **a row could not tell when a clause meant itself**, so
  six monster rows sat blocked on a general facility for addressing another
  creature's aura when all six meant their own. `spec.py` ends each brief
  with a **glossary**: every ref the card mentions beside its printed name,
  with this row's own ref marked. **The card text itself is unchanged** —
  still refs — so the body stays safe to copy from.

  **The guarantee is instruction plus gate**, not construction:
  `leaks.py --cited` refuses a file that prints the name of a ref it also
  cites. A one-word ordinary name beside its own ref is still not caught;
  that case belongs to the tree-wide walk.
* **The main session may read a name and tell Camille**, in chat. That is
  not redistribution and is sometimes the only way to settle a question.
* **Search the web for a *mechanic* you do not understand — never for a
  name.** Those are different questions and only the second is forbidden.

## Global rules

* **Hand-write every row.** No regex, no loop minting rows from a table. The
  one exception is a small `_feature(ref, what)`-style helper for a run of
  rows that genuinely share a marker.
* **The printed row wins over a printed table.** Camille, 2026-10-31:

  > *"We should always stick with the printed rows unless using some house
  > rule flag later on (potentially a 'update to MM3 math')."*

  A prescriptive table does **not** license overriding a number a row
  printed. The place for that is a **house-rule flag**, named and opt-in,
  never a silent substitution.
* **A row is fully implemented before it is added, or it carries a marker.**
  Seven of them, and `src/combat_engine/content/CLAUDE.md` is the authority
  on which to use.
* **If a spec is garbled, refer it up rather than guessing.** An authoring
  agent cannot read the compendium; the main session can. It answers with
  what the page says, or the row is flagged `defect=`. **On a monster, one
  defective row defects the whole stat block** — `loader.defective` derives
  it and `pick` stops offering the creature. A garbled card is usually a bad
  import rather than a misreading. #360.
* **There are no unit tests and none should be written.** The instruments in
  `scripts/` play the real thing. **Never create a test file.**
* **Never loosen an instrument to make a number look better.** If a check
  goes red, either the code is wrong or the check's definition is — say
  which, with evidence.
* **Commit as `git cc`** (author `Claude (Camille)`, committer Camille), one
  `Closes #N` keyword *per issue* — `Closes #12, #13` closes only #12.
  **And `Closes` does nothing until a push**, which this repo rarely does:
  close by hand, with the measurement.
* **Not committed, ever**: `compendium.sqlite`, `data/`, `localization/`,
  `logs/`. `scripts/fixtures/` **is** tracked, deliberately.

## Components

Work in one. Touch another only when the seam genuinely requires it, and say
so in the commit.

| Component | Path | Is |
|---|---|---|
| ETL | `src/combat_engine/etl/` | compendium → `data/game.db`. Extraction, never rules. |
| Engine | `src/combat_engine/engine/` | the rules kernel. |
| Content | `src/combat_engine/content/` | hand-written rows. |
| Wire | `src/combat_engine/api/` | engine state → DTOs → the page. |
| UI | `web/` | the page. Vanilla JS, no build step. |
| AI Policy | `src/combat_engine/policy/` | what the AI chooses, not what the rules allow. |
| Chargen | `src/combat_engine/chargen/` | builds every character, and only deals them — a human cannot drive it (#793). Persistence is `story/save.py`. |
| Story Engine | `src/combat_engine/story/` | the campaign runner: a module as a graph of scenes, roleplay, skill challenges, persistence, the party carried between fights. |
| Database | `src/combat_engine/db.py` | where `game.db` and the localisation are. Below every component; imports nothing from the package. |
| Armour table | `src/combat_engine/armour.py` | the printed armour and shield numbers. A table, not behaviour. |
| DC table | `src/combat_engine/dc.py` | what a skill check has to beat, by level and band, read out of `rules_dc`. A table, not behaviour. |
| Instruments | `scripts/` | belongs to no component. |

**The seams are a gate, not a paragraph.** `.importlinter` holds the
contracts and `check.py`'s `seams` instrument asserts them in under a
second. Writing that file found two of the five claims this section used to
make in prose **wrong**, so:

* **ask `.importlinter`, never a count or a line number here.** Both have
  rotted; the contract cannot.
* `etl` → `content` is **zero** (content reads the built database).
* `engine` → `content` is a **known leak**, a handful of function-local
  sites in `query.py` and `cast.py` dodging an import cycle. Do not add
  another.
* **The package imports nothing from `api/`.** `web/` reaches it over HTTP.
  Instruments do import it, which is them doing their job.
* **Nothing imports `etl/` to read the database**: `game()` lives in
  `db.py`, which imports nothing from the package.
* `engine` → `chargen` is **zero**. The one edge that existed moved to
  `armour.py` rather than being allow-listed, because a printed table is not
  behaviour. #334, #852.

## Checking

```
uv run scripts/check.py           every instrument
uv run scripts/check.py --fast    skip the two that start a server
uv run scripts/check.py --all     audit every row, not only changed ones
```

* **`check.py` per commit.** Narrow; seconds to a couple of minutes.
* **`check.py --all` once before a push**, not once per commit, and **by
  whoever pushes** — nothing else settles it. It is the only invocation that
  clears the whole-tree debt, and `check.py` names that debt and
  **withholds "all instruments clean"** until it is paid.
* **It is ~30–50 minutes, so batch the work that owes one.** Camille's
  caveat on `#1055`:

  > *"option 2 is fine with the caveat that long-duration sweeps should be
  > done infrequently and consequently work should be batched
  > intelligently."*

  A sweep per fix cost 102 minutes in one session for work that warranted a
  single run. **Finish the batch, run the cheap gates, sweep once.** A sweep
  that *discovers* breakage instead of confirming it gets paid for three
  times over.
* **`--only <name>`** while iterating on one instrument's finding.
* **There is no overnight net.** The nightly is retired. Nothing settles the
  wide debt automatically and nothing claims to.
* **Commit the batch *before* launching `--all`.** A sweep on a dirty tree
  certifies no commit and withholds the baseline. #469.
* **After a rebuild the next run is wide, once.** `data/game.db` is
  git-ignored and every monster number is read from it, so a rebuild moves
  rows no path test can see.
* **A worktree must not rebuild the database.** ETL work happens on
  `master`, or after the branch merges. `scripts/build.py` refuses, with
  `--force`. #857.
* **`pgrep` before *any* tree change, not only before a launch.** An edit
  voids a running sweep as surely as a rebuild and far more quietly:
  `audit.py` reads source from disk, so shifting line numbers make it report
  **a raise on a sound row**. Verify by listing, never by counting.

### What a change costs to gate, by where it lands

| a change under | what it costs |
|---|---|
| `engine/` | WIDE, and the impact map can narrow it |
| `etl/` | WIDE **plus** a rebuild |
| `chargen/`, `story/` | WIDE |
| `scripts/audit.py` | WIDE |
| `policy/` | **no audit at all** — `replay`, `fight` and `api_smoke` are the cover |
| `scripts/` (anything else) | narrow: run that instrument, plant it |
| `content/` | narrow, by file |
| a `.md` **anywhere**, including inside a WIDE component | narrow — about two seconds, and it says `SKIPPED` rather than claiming green |

`policy/` costing nothing is deliberate: a policy change decides what the AI
*chooses* among options the rules already allow, so it cannot break a row.

### The impact map narrows an engine change, with no flag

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

### Batch the gate, not the proof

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

### Per-commit evidence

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

### Costs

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

### A worktree merges on whatever looked at its rows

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

## Who runs the gates

Camille, 2026-10-31: *"I was wondering if it makes more sense to use you
here as a controller, and have you delegate tasks to agents, and then only
you decide when to sweep, check, audit, push."*

Yes — and the friction was never the push. It is **shared mutable state with
no single owner**. One checkout, one `game.db`, one impact map, one set of
baselines, two writers. In a single day that cost: one issue fixed **twice**
from different sides, a bad type fixed at the cause on one side while the
other *suppressed* it, a rebuild truncating the other session's `game.db`
mid-read, a sweep voided by an edit, and `origin/master` diverging from
local master with nobody owning the merge.

### One owner for anything shared or destructive

**Rebuild, wide sweep, impact-map record, baseline writes, merge, push.** No
exceptions — that list is exactly what collided. Everything on it either
rewrites a file every other process reads, or claims a lock, or decides what
the tree *is*.

### Delegate what can be verified narrowly

The boundary is not seniority, it is **whether the work can be checked
without the shared suite**:

* **Content rows: delegate.** They partition by file and verify with
  `lint.py <file>` and `audit.py <refs>`. It is also where the token spend
  is, so it is where parallelism pays.
* **Engine, ETL and instruments: do not.** Their verification is *global*,
  so handing one out buys no parallelism and costs a collision. They
  **batch** instead, which gets the same saving: the gate is per-run, not
  per-change.

### Branch per session; the controller owns master

The infrastructure already assumes this. The only missing piece was that
**merging had no owner**, which is how a branch tip became `origin/master`
while local master carried 34 unmerged commits.

### A controller that also authors must gate itself

The failure was not carelessness about the rule; it was a session that
checked `pgrep` before three destructive **launches** and then edited during
a fourth. **An edit is as destructive to a running sweep as a rebuild and
much quieter.** So the check belongs before **any** tree change.

---

**`NOTES.md` holds why each rule above is a rule and what it cost to
learn.** Read it when a rule here looks wrong, arbitrary, or more cautious
than it needs to be — not before.
