---
name: work-issue
description: Implement one GitHub issue end to end — reading it, checking its cited blockers, trusting a quoted table, filing and closing. Load when starting on an issue.
background: false
arguments: [issue]
---
Work GitHub issue #$issue.

!`gh issue view $issue --json body,comments --jq '.body, (.comments[] | "=== COMMENT ===", .body)'`

**Read every comment above before starting.** In this repo the body goes
stale and the comments are the current state — an issue's last comment has
reversed its own verdict, an entire design has lived only in comments, and a
body's census has been off by tenfold. If nothing printed, run it again as
`gh issue view $issue --comments`.

## Doing the work

1. **Read the `CLAUDE.md` for the component you are working in**, and
   `docs/AUTHORING.md` before writing any content row. Load
   `gate-a-change` before you commit.
2. **Implement it. Commit with `git cc`, on your session's branch** (author
   `Claude (Camille)`), one `Closes #N` **per issue** — `Closes #12, #13`
   closes only #12. No PR; `parallel-sessions` says how it reaches master. If `git cc` is missing it is an untracked alias; use
   `git -c author.name='Claude (Camille)' -c author.email='rdbrady@gmail.com' commit`.
3. **`Closes` does nothing until a push**, which this repo rarely does. So
   **close by hand, with the measurement.**
4. **Never write a test.** There are none and none should be written.
5. **Never put a printed name in a tracked file** — not a comment,
   docstring, variable, commit message or issue. Refs only. Search the web
   for a *mechanic* you do not understand, never for a name.
6. **If a design question blocks you**, tag the issue `question`, comment
   the question with each option's cost *measured* rather than guessed, add
   the plain-language version as the **last** comment, and stop.
7. **Re-read the comments before committing**, in case Camille has answered.

## The rest of the policy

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

## A `question` tag carries a plain-language version, as the last comment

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

## Check a cited blocker's state before planning around it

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

## A quoted rules table is evidence a table exists, not evidence of its contents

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

## Searching `game.db` is not searching the compendium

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

## Labels

**Four** orthogonal axes. Pick one from each that applies.

* **Component** — `etl`, `engine`, `content`, `wire`, `ui`, `policy`,
  `chargen`, and **one of three for `story/`**. Exactly one. `policy` is
  the **AI policy** — `src/combat_engine/policy/`, what the AI chooses —
  and nothing else.
* **`story/` is three labels, not one**, on Camille's call. Plain `story`
  is **superseded** — its description says so and it carries no open issue.
  The split is by *which half of the component is at fault*, which is the
  question a triage sweep actually asks:

  | | |
  |---|---|
  | `story-ingest` | an adventure into a playable module — `importer.py`, conversion fidelity, read-aloud, the graph |
  | `story-dm` | the model path — `beat.py`, the matcher, prompts, companions, the fine-tune work |
  | `story-runner` | the campaign runner — scenes, rests, time, quests, treasure, challenges, themes |

  **Two labels was the obvious split and it was wrong**: classifying every
  open issue found the runner to be the *largest* of the three, so
  `ingest`/`dm` alone would have forced the time model, the diseases, the
  faction model and the theme deal into a label that does not describe
  them. Ask the tracker for the counts, never this file:

  ```
  for L in story story-ingest story-dm story-runner; do printf "%-14s " $L; \
    gh issue list --state open --label $L --limit 100 --json number -q 'length'; done
  ```

  And classify by **reading the title**, not by keyword: *"a skill
  challenge's printed per-skill DCs cannot be carried"* says "printed" and
  is not ingest — the gap is the runner's `Try` having no `dc` field.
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


## Closing

**Close with the measurement**: what landed, what moved, how it was
verified. "Done" is worth nothing to the next reader. **Say what you did
*not* do, too.** `scripts/issues.py` closes the content issues from
coverage, so those need no keyword at all.

**Sign every comment** — a trailer, *"Claude, posting on Camille's
behalf"* — because every issue comment is authored `camille-ryan` whoever
wrote it.
