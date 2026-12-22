# Working on this

**This project does not take outside contributions.** Please don't open pull
requests; they will be closed without being merged. You are welcome to fork it
and do what you like with your fork, under the [license](LICENSE).

The rest of this page is old notes for the project's own agents, and parts of
it are out of date.

## The one rule

**Nobody writing a power is shown what it is called.** Specs come out of
`scripts/spec.py` with the names and flavour text stripped; the engine holds
ids and mechanics, and the prose lives in a git-ignored `localization/`
built from your own copy of the compendium. `scripts/leaks.py` checks that
nothing has crept in, and it runs as part of `check.py`.

A row that cannot be fully expressed is **written with `todo=` naming the
symbols it wanted**, and the missing `Cast` method reported. Never faked:
such a row is refused in play, counted partial and never done, named
individually by the audit, and it holds its issue open. A row is left out
entirely only when there is nothing to decorate.

## Checking your work

```
uv run scripts/check.py            # every instrument; `--list` names them
uv run scripts/check.py --only x   # just these, including a paused one
uv run scripts/check.py --fast     # skip the two that start a server
uv run scripts/check.py --all      # audit every row, not just changed ones
uv run scripts/check.py --history  # what each has cost, and what it has caught
```

These are instruments rather than tests — each plays the real thing and
reports what it saw. **There are no unit tests and none should be written.**

`--history` exists because the previous attempt at this project grew a check
suite nobody could afford to run, and the reason it got that way is that
nothing measured it. If an instrument has never caught anything in dozens of
runs, it should have to justify its seconds.

`audit` runs only the rows in changed content files by default, and widens back
to everything the moment anything under `engine/` is touched — an engine
change moves every row at once, so a narrowed run there would not be narrow,
it would be wrong.

### How often to run it

`--history` was asked the obvious question and gave an uncomfortable answer:
**the wide audit sweep was 36% of everything this suite had ever cost** — 10.3
hours over 35 runs — at 4,128s per red run against 344s for a narrow one. On one
day it ran 17 times in 25 invocations.

Most of that was a defect rather than a policy: `full` was false whenever
`--changed` was passed, so a run that widened back to the whole tree could not
record that it had, `_database_moved` stayed true, and **every run after a
rebuild paid the full sweep and settled nothing.** Fixed — a run that selected
every row now leaves the watermark whatever flag got it there.

What is left is a protocol, and it is the economy `engine/CLAUDE.md` already
states for a single change ("pay for the wide one once") applied across a
session:

* **per commit** — `check.py`, narrow.
* **once before a push** — `check.py --all`. The only invocation that settles
  the whole-tree debt.
* **after a rebuild** — the next run is wide, once. That is correct: the
  database is git-ignored and no path test can see it move.
* **while iterating on a finding** — `--only <name>`.
* **on a `policy/` change** — `--only scorecard`, and `scorecard.py --save` when
  the change is the improvement.

`check.py` names the outstanding debt and **withholds the "all instruments
clean" line while one is owed**. It does not fail the run: an owed sweep is not
a failure of the change in hand, and a run that goes red for an unrelated reason
is how red gets ignored. Only the sentence meaning *nothing is outstanding* is
withheld, because something is.

**`scorecard` is paused out of the default run** on the same evidence: 108 runs,
13,114s, 2 of them red, and it self-reports a baseline over a hundred commits
stale. It is a before/after measurement, worth its minute on the change it
measures and nothing on the rest. `--list` shows it as `PAUSED` with the reason.

## Writing content

`docs/AUTHORING.md` is the brief every content author works from — the name
rule, the `Cast` surface, what to do when a row cannot be written, and a
list of the things that are *silently false* and have each cost somebody an
hour. It is kept in the repo rather than handed out ad hoc, because it
drifted behind the engine twice and the second time an agent wrote around a
method that had existed for a day.

### When a row cannot be written

Write it with `todo=("c.deals()",)` — symbols, never prose; a sentence is
refused at import. The row is then refused by `usable`, so it is as inert
in play as an absence, but the reason lives in the tree where a tool can
read it.

That reverses the old no-stubs rule, deliberately. The old rule was sound
while everything absent could be counted, and it stops working at ~1,900
items and ~1,675 feats against an engine that has never modelled either:
the absences become the majority and the reason for each lives nowhere. It
is only safe because **a half-written row cannot look finished** —
`written.py` counts it partial and never done, `audit.py` names it on its
own line, `issues.py` keeps the bucket open, and `todo.py` fails the build
when a wanted symbol arrives or when markers pass a tenth of the tree.

```
uv run scripts/blocked.py --group              the work queue, ranked by demand
uv run scripts/blocked.py --refs 'c.deals()'   the refs waiting on one symbol
uv run scripts/blocked.py --ready              what has become writable
```

`--refs` feeds straight back in as a brief:

```
uv run scripts/spec.py $(uv run scripts/blocked.py --refs 'c.deals()') --all
```

Three level-5 rows sat waiting on `c.moving_as` for four levels after it
existed, because the reason lived only in a wave's report and an issue
comment, and neither is something you can grep.

`docs/blocked.json` is still hand-maintained, but only for rows left out
entirely — there is nothing to decorate when the row does not exist.
`blocked.py` reports it apart from the tree's markers, so it is visible as
it shrinks.

## Git

Work is tracked in **GitHub Issues**. Open one before starting unplanned
work; close it from the commit rather than by hand:

```
Closes #12
```

Repeat the keyword for each one. `Closes #12, #13` closes **only #12** — the
rest is read as prose, and six issues once stayed open after the commit that
finished them:

```
Closes #12, closes #13, closes #14
```

`scripts/issues.py` closes the content issues from coverage, so those need no
keyword at all. Engine issues are closed by hand, with what landed and how it
was verified — a closing comment that only says "done" is worth nothing to
the next reader.

Commits Claude writes are authored `Claude (Camille)` with Camille as
committer, so `git log` shows who wrote what while the account stays
Camille's. There is an alias for it:

```
git cc -m "..."     # author: Claude (Camille), committer: Camille
git commit -m "..." # author: Camille — for commits you write yourself
```

If you clone fresh, the alias is local config and needs setting again:

```
git config alias.cc "!git -c author.name='Claude (Camille)' \
    -c author.email='rdbrady@gmail.com' commit"
```

Messages are prose: a subject that is a sentence, then what was actually
wrong and why it mattered. The history is meant to be readable.

## What is not in the repo

`compendium.sqlite` (the source data — supply your own), `data/` (derived
from it), `localization/` (names and flavour), and `logs/` (transcripts and
the instrument ledger). None of them has ever been committed.

`scripts/fixtures/` **is** tracked, deliberately: combat holds no randomness
beyond a seeded generator, so a divergence from a recorded log is always a
code change, and a fresh clone with no fixtures would have nothing to verify
against.
