# Instruments — notes

Why each rule in `CLAUDE.md` is a rule, and what it cost to learn.

**`CLAUDE.md` beside this file is what must be obeyed.** Read this when a
rule there looks wrong, arbitrary, or more cautious than it needs to be —
not before. Nothing here is operative on its own.

This is the file as it stood at `357f721e`, verbatim and complete, before
`#1748` distilled the rules out of it. It holds both the rules and the
reasoning, so nothing was lost in the split; the rules are maintained in
`CLAUDE.md` and **the numbers here are true as of the day each was measured
and are not maintained**.

---

# Instruments

`scripts/` belongs to no component. Each file plays the real thing and reports
what it saw. `check.py` runs them.

Global rules are in the root `CLAUDE.md`.

## The rule that matters

**Never loosen an instrument to make a number look better.** If a check goes
red, either the code is wrong or the check's *definition* is — say which, with
evidence, and change the one that is wrong.

Both directions have happened here and both were caught by being explicit:

* A check was over-broad: `_check_area_aiming` failed two rows for offering
  nowhere to aim, and the first diagnosis was that the check read "burst" too
  widely. Probing the render layer **refuted that** — close bursts normally
  serve 88 squares — and the check was right. Reverting the edit found the
  real bug.
* A verdict was too generous: `audit.py` credited a row with the harness's own
  provocation, so 173 rows reported `ok` on borrowed evidence. Fixing it moved
  them to SILENT, which **looks** like damage and is the instrument starting
  to work.

So when a number moves the wrong way, say so plainly in the commit with both
figures. A silently narrowed check is worse than a red one.

**And a check that cannot pass is the same failure pointed the other way.**
`audit.py` wrote `silent: 223` into `fixtures/audited.json` and then failed for
finding 223, because the verdict compared the count against zero and nothing ever
read the file back. `check.py` therefore reported `FAIL audit` on every run whose
scope reached any of those rows — which, since an `engine/` change widens to the
whole tree, was most runs. The one run that mattered would have looked identical
to the two hundred that did not.

The fix is **not** raising the number. It is a per-ref baseline that may not get
worse: a silent row not on the list is red, a listed row that works is red, a
listed row still silent is named and passes. That is *stricter* than a count,
which cannot tell a narrow run whether its silent rows are the known ones and
cannot see ten rows healing while ten others break. The same shape as
`localise.KNOWN_LABEL_DRIFT`, `cards.KNOWN` and `leaks.DEFERRED` — tightened when
it improves, red when it regresses, never a bare allowance. #372.

**It cannot say "sometimes", and a draw-dependent row is where that
bites.** The list has two states and some rows have three: they fire on
the hands that pose them and are silent on the hands that do not. In one
session three rows crossed the line in both directions --

```
p13984   silent -> fires -> silent    needs a particular wizard build
i2116p1  silent -> fires -> silent    a free action on a hit
m2780a2  silent -> fires -> silent    "no living enemy already adjacent"
```

-- and the middle step was real each time: the hand had moved, because
un-refusing a feat puts it in the chargen pool and moves every later
draw. So **a healed row is not always a fixed row**, which is the
mirror of the warning two paragraphs up, and the cost of acting on one
is a `KNOWN_SILENT` entry deleted on Monday and restored on Wednesday --
which happened here, to `p13984`.

What to do with one, in order: ask whether a driver proves the row where
a draw cannot move it (`p13984` has `drivers.school_summon`, `i465p1`
has `drivers.stowed_item`); if so the entry is a statement about the
*board* and belongs in `KNOWN_SILENT` with the oscillation named. If
nothing proves it, let the baseline record what is true today and say in
the commit that it oscillates -- but do not delete an excuse on the
strength of one draw.

## Rules

* **An instrument must not skip itself quietly.** A check that runs on half
  its runs is not a check. Pin the seed, and report a skip as a skip rather
  than passing.

  **And make the total reconcile, because the rule alone did not hold.**
  `browser.py` has a `Checks.skip` whose docstring quotes this rule, and
  **eight sites in the same file were still breaking it**: seven wrote
  `check.that(True, "... (skipped)")` — the parenthetical admitting it while
  `that(True, ...)` increments `passed` — and one cluster sat under a bare
  `if spot:` with no `else`, so two checks vanished with nothing recorded.

  None of that was found by a failing check. It was found by arithmetic: a run
  printed `55 passed, 0 failed, 1 skipped` where every other run said 57, and
  **55 + 1 ≠ 57**. So the summary now prints `(of N asked)` and
  passed + failed + skipped has to come to the same N every run. A check that
  disappears cannot hide behind a plausible headline.

  Worth copying to any instrument with a conditional check. A count of passes
  says nothing about how many questions were asked.
* **Prove a new check is load-bearing** by breaking the thing it watches and
  confirming it goes red. A check that has never failed has never been shown
  to work.

  **And break it the way a real author would, not the way you built it.** Two
  of these went wrong in one session and both were instructive:

  * `browser.py`'s absence checks: the first break removed `clear(el.movement)`
    and everything stayed green, which proved the *line was dead* -- `render()`
    already clears the overlay -- and proved nothing about the check. Breaking
    the painter instead turned two red, and breaking `isMoveMode` turned a
    third.
  * `leaks.py`'s quoted-name walk: the planted name went straight through a
    run reporting clean, because the plant used `repr()` and the pattern took
    only backticks and double quotes. **The plant test found a real gap in the
    pattern, not in the plant.** Adding single quotes found one more genuine
    name in the tree.

  So a plant that fails to go red is a finding either way. Do not adjust the
  plant until you know which of the two is wrong.

  **And plant the check going blind, not only the thing it watches.** A gate
  with a waiver list has a second failure mode the usual plant cannot see:
  it stops *finding* something and reports clean, because the waiver covers
  a cluster that no longer forms. `twins.py --declared-twice` was planted
  three ways and the third is the one that taught something — removing its
  `_self_blind` normalisation took the findings from 6 to 4 and the run still
  **exited 0**, having silently lost two real ones. A stale waiver cannot
  tell "the duplication was fixed" from "this check went blind", and only the
  second is dangerous, so it is red and a human says which. Any instrument
  with a named baseline wants that plant: break the *matcher*, not the
  subject, and check the count rather than the verdict.

* **A check that passes over its own subject matter is the one to distrust.**
  `leaks.py` reported "no printed names in tracked files" on every run on
  record while about **44** sat in comments and docstrings -- because
  `identifies` waives a two-word name made of two ordinary words in running
  prose, which is correct, and nothing tested the *positions* where a waiver
  does not apply. `sanitise.cited` existed for exactly that and every caller
  was in the ETL.

  The live consequence for anyone writing here: **gating your text is
  necessary and not sufficient.** A commit message or issue comment can pass
  `leaks.py` and still name two rows. Hand-read every quoted or backticked
  phrase before posting, and be most careful quoting a docstring out of this
  repo -- the places that explain the rule are the places that instance names
  to explain it. #461.

  **`--cited` is the narrow version of the same question, and it is the one
  that works.** It asks only whether a file prints the name of a ref *it also
  cites*, which needs no waiver at all, so it has none of the blind spot
  above. First run: **20 real leaks** the wide walk had called clean on every
  run on record -- five feature names in one SQL comment in `etl/build.py`,
  four race names, two species words in docstrings that say they are writing
  around the name while writing it, and one in a `trigger=` string the page
  renders.

  **`--modules` is the third narrow question, and it sees what neither of
  the others can.** Both passes above compare a file against
  `localization/`, which holds the *compendium's* names. An adventure
  module's characters and places were never in the compendium, so a
  tracked file could carry a published adventure's cast and two paragraphs
  of its prose and every pass reported clean. That is not a matcher
  wanting improvement -- there was nothing to match against.

  Found the usual way: a design document in this repo quoted a dozen
  character and place names and two paragraphs of read-aloud, and
  `leaks.py` passed it. First real run: **8 findings, every one written by
  me**, across four source files and the document.

  Its strong test needs no vocabulary at all -- **an eight-word run** of a
  module's own prose in a tracked file is copied or coincidence, and
  coincidence does not survive eight words. Except that it does for a
  rules formula: the first run flagged "hit points equal to your healing
  surge value", in the adventure only because `read_aloud` takes all
  italic text and a stat block's flavour line is italic too. The same
  correction `--cited` needed, and the same fix -- filter against the rules
  corpus in `game.db`, then a short named baseline for what is left.

  Two notes on that baseline, both learnt by it failing: it matches as a
  **substring**, because shingles overlap and an exact key silences only
  one window of a phrase; and a key has to be the **distinctive fragment**,
  because an eight-word window can start mid-title.

  The plant test is the clearest evidence in this file of why narrow beats
  tuned: a printed name planted in a content file beside its own ref turns
  `--cited` red naming the file, and in the **same run** the wide walk prints
  "no printed names in tracked files". Stop improving the wide search (#494
  has a budget ceiling); ask the narrow question instead.

  **The lesson about the first draft is worth as much.** `--cited` first ran
  with no waiver and reported 1,379 hits -- 287 of them monster abilities,
  because a monster ability's printed name is very often a generic combat
  phrase and a file saying "makes a double attack" in prose leaks nothing.
  The premise "coincidence collapses once the search is scoped to cited refs"
  is **true for invented names and false for mechanical ones**. The fix was
  `_trusted_vocabulary()` -- the judgement the wide walk already makes --
  rather than a new one: 1,358 waived, 21 left, and all 21 were real.
* **A selector's bookkeeping is where its unsound bugs live.** Three in one
  afternoon, all in `impact.py`'s *merge* rather than in anything that
  measures, and all pointed the same way — selecting too few rows, silently:

  * `kept.setdefault(name, "wide")` cannot keep a function wide, because the
    fresh batch has already written its list into that slot. Every wide
    function a two-row batch touched became a list naming **those two rows**
    — `equipment._onto_weapon`, reached by most of the corpus, came out
    naming two. The docstring beside it said "a wide function stays wide".
  * the ceiling was `int(len(batch) * 0.30)`, so a two-row batch gave **0**
    and classified every function it touched as wide — 0 narrow, 567 wide,
    the map destroyed in one command.
  * an incremental record stamped `recorded_at = HEAD`, which claims the
    whole map is as fresh as the three rows it just measured, and that
    silently disabled the staleness guard that reads the field.

  The lesson is narrower than "write tests": **a merge must be diffed
  against the map it merged into**, field by field — wide stayed wide, no
  ref lost from a list, entries naming no touched row byte-identical. Each
  of the three was invisible in the run's own summary line and obvious in
  that diff. And prove the drop half with a **false** plant: the first plant
  attempt put a ref on a function it genuinely reached, so it "survived"
  and said nothing.
* **Measure before optimising.** `audit.py`'s ten minutes were blamed on
  `chunksize`; benchmarking showed the current setting is already the best
  available and repeat runs of the same config vary 15%. The conclusion is in
  `_changed`'s docstring so it is not re-derived.
* **`--history` exists because the previous attempt grew a suite nobody could
  afford to run.** An instrument that has caught nothing in dozens of runs
  should justify its seconds.

  **`leaks.py --history` is deliberately not in `check.py`**, and the reason is
  that rule applied to itself. The commit half reports 17 messages that name
  something and **cannot ever go green** -- a pushed message is append-only, and
  `#438` made old messages into findings by importing 90 build-option names into
  the index. A line printing 17 every run is the noise `--history` exists to
  prevent. The issue half needs the network and would hold the suite red until
  20 issues are edited.

  Same call `localise.py --drift` gets, for the same reason: *"every legitimate
  ETL change moves a value, so a gate on it would be red most of the time and
  get ignored."*

  **`questions.py` is in `check.py` despite needing the network, and the
  difference from the paragraph above is the one that matters.**
  `leaks.py --history`'s issue half was kept out for **two** reasons --
  it needs the network *and* it can never go green, because a pushed
  message is append-only. Only the first applies to `questions.py`: an
  issue's last comment is editable by adding another, so the check can
  reach zero and does. It was green within a day of being written.

  So the network is a cost rather than a disqualification, and it is
  priced: ~1s per parked issue, usually a dozen, and an unreachable `gh`
  exits `NOTHING_IN_SCOPE` so the run prints SKIP and is withheld from
  "all instruments clean" instead of passing. A check that cannot pass is
  forbidden here; a check that cannot run says so.

  **The gate that is worth having is at commit-msg time**, which is the one
  moment a message is still editable, and it is installed:

      hooks/commit-msg                  tracked; git config core.hooksPath hooks
      uv run scripts/leaks.py --staged  by hand, on .git/COMMIT_EDITMSG
      uv run scripts/leaks.py --staged <path>        on a message file

  **`commit-msg`, not `pre-commit`, and the distinction is why this did not
  exist for as long as it was documented.** git writes the message under
  composition to a temp file and hands a `commit-msg` hook its path as `$1`.
  A `pre-commit` hook runs before that file exists and sees only
  `.git/COMMIT_EDITMSG`, which still holds the **previous** message — so the
  gate as written would have passed every new message and failed on text
  nobody could still edit.

  **And `--staged` used to do something else entirely.** It lives inside the
  `--history` pass, so a bare `leaks.py --staged` fell through to the
  tree-wide walk and printed "no printed names in tracked files" — which
  looks exactly like a message passing the gate. It now implies
  `--history`. Five messages in one session were checked that way and none
  of them was read, which is the shape of *"a check that passes over its own
  subject matter is the one to distrust"* arriving through the argument
  parser rather than the matcher.

  Proven end to end by committing a message carrying a printed two-word
  name: the hook exits 1 naming the ref, HEAD does not move, and the same
  index with the name removed commits. #447, #1035.
* **Kill a spawned server by process group.** `self.proc` is the `uv`
  wrapper, not the server; `terminate()` orphaned the uvicorn underneath and
  69 of them accumulated over three and a half days. `start_new_session=True`
  plus `killpg`.
* Use `$CLAUDE_JOB_DIR/tmp` or a uniquely named scratch file. The scratchpad
  is shared and two agents have overwritten each other's.
* **Do not change the tree while an instrument is reading it.** Twice in one
  session a result was misread because of this, and both times the first
  diagnosis was that the instrument was flaky:

  * `audit.board` was edited mid-run, so mount rows passed and failed between
    runs. Not non-determinism -- the board had changed under them.
  * A content file was edited during a full sweep, and `audit.py` reported a
    **raise** on a row in it. The row is fine: `inspect.getsource` reads the
    file from disk, so shifting line numbers under a function imported earlier
    makes `getblock` tokenize from the wrong offset and die on an unterminated
    string. It did not reproduce on a stable tree.

  The second one is the worse trap, because a raise is the one number this
  project treats as inviolable -- so a spurious one costs real time, and a real
  one hidden among spurious ones costs more. A full sweep is ~750s: wait it out,
  and do not start a content wave underneath it either.

  **And `scripts/build.py` counts as changing the tree.** `etl.build` opens with
  `GAME.unlink(missing_ok=True)` -- the database is deleted and rebuilt from
  scratch, by design, because that is the only way to be sure what is in it. So
  a rebuild started under a running sweep pulls `data/game.db` out from under
  every worker reading it. Never run the two together.

  **And the same fault reaches across two checkouts, which this warning did
  not cover** because nobody had both directories at once when it was
  written. In a worktree `data/game.db` is a symlink into the main checkout,
  so a rebuild here rewrites `master`'s database while `master`'s working tree
  still holds the old ETL code — and the wide sweep runs there. 21,476
  rows against data their code does not match, reported as a verdict on
  `master`. `build.py` refuses from a worktree now (`--force` to override),
  rather than relying on anyone remembering. #857.

  **And never share `.venv` into a worktree**, which is the obvious way to
  make a fresh one runnable and is a trap. `git worktree add` gives you
  `src/` and `scripts/` and nothing else -- no `.venv`, no `data/game.db`,
  no `logs/`, no `localization/` -- so symlinking the main checkout's
  `.venv` in is tempting. The first `uv run` **from the worktree** then
  re-points the shared editable install at the worktree's `src`, and
  several instruments call `uv run` internally, so this needs no
  deliberate act.

  From that moment the main checkout imports branch code. Worse,
  `db.ROOT` is derived from `db.__file__`, so the re-point moves `ROOT`
  too -- and `ROOT` is where `localization/names.json` is looked up. A
  worktree has no `localization/`, so **`leaks.py` degraded to a no-op
  that exited 0**: one line printed, nothing checked, and a commit message
  gated in that state. That is the only absolute rule in the project
  passing by not being asked.

  All five of its walks return `NOTHING_IN_SCOPE` (3) now rather than 0,
  so `check.py` marks them SKIP and withholds "all instruments clean" --
  but the discipline still matters, because an instrument that cannot see
  its own subject is not a check. A worktree needs its **own** `.venv`, or
  `PYTHONPATH` pointed at its `src` with no `uv run` anywhere. #1207.

  **"All five" was four until `9aa93ff2`**, and the exception is worth
  keeping because it is this paragraph's own lesson pointed the other way.
  Measured in a fresh worktree at HEAD, with its own venv and nothing
  linked in:

  ```
  --cited  3     --specs  3     wide  3     --modules  1
  ```

  `--modules` reaches `_rules_runs` -> `game()`, which raises `SystemExit`
  on a missing database -- *not* an `sqlite3.Error`, so the
  `contextlib.suppress` beside that very call never caught it and the
  graceful degradation its docstring describes had never once happened.
  `check.py` reads 1 as FAIL, so an unfurnished tree **reddened the leak
  gate with a message about a missing database** instead of saying it
  could not run.

  And its other half was the forbidden shape outright: the no-`modules/`
  branch printed the word SKIPPED and returned **0**. Since `modules/` is
  git-ignored, a worktree reached that branch by the commonest route there
  is rather than only on a fresh clone. #1704.

  **An own `.venv` is necessary and not sufficient**, which this bullet did
  not say: it fixes the import and *breaks* the vocabulary, because
  `db.ROOT` moves to a tree that has no `localization/`. Furnish it --
  `uv run scripts/worktree.py --add <name>` -- and audit every worktree
  with `--check`. Two of the four live on this machine were already wrong.

* **A stalled sweep and a slow one look identical, and two obvious diagnostics
  lie.** `audit.py` prints a progress line to stderr every 200 rows for exactly
  this reason (#343). Before reaching for `ps`, know that:

  * **the parent sits at 0.0% CPU for the whole of a healthy sweep** -- it is
    blocked in `pool.map` -- so "the parent is idle" says nothing;
  * **the ten processes doing the work do not match the instrument's name.**
    Their command line is the multiprocessing bootstrap, so
    `pgrep -f scripts/audit.py` finds one process and `pgrep -f
    multiprocessing.spawn` finds the sweep.

    **That second half is macOS-only and inverts on the desktop.** Python
    starts a pool with `spawn` on macOS and `fork` on Linux, and a forked
    child **inherits argv** -- so over there `pgrep -f
    multiprocessing.spawn` finds *nothing* and `pgrep -f scripts/audit.py`
    finds the parent **and** every worker. Running the recipe above against
    a healthy remote sweep therefore reports no workers at all, which reads
    exactly like a stall; it was nearly called one at 1h26m.

    The portable check is **`pgrep -fa "<repo path>"`** -- it finds the pool
    under either start method. The two facts that do hold everywhere are the
    ones above it: the parent sits at **0.0% CPU** for the whole of a healthy
    sweep, and `ps -o stat` shows it `Sl`.

    **And a remote sweep's log standing still is not a stall.** `check.py`
    buffers each instrument's output and prints it when that instrument
    finishes, so `sweep-<sha>.log` can sit unchanged for the whole ~50
    minutes of a wide `audit` even though `audit.py` prints progress every
    200 rows. A local run's log is empty the same way.

  A `SIGTERM` to the parent now takes the workers with it -- measured, 10 to 0
  -- and does **not** take the caller's shell, which an earlier `killpg` version
  of the same fix did.

  **Verify that by listing, never by counting**, and this is worth a line
  because the count invented orphans three times in one session and once
  became an issue. `ps -Ao pid,command | grep -c '[a]udit.py'` counts the
  `/bin/zsh -c ...` wrapper running the grep -- the pattern is in its own
  argv, and the `[a]` bracket trick defeats a *literal* self-match and not
  that one. It said **2 survivors** where the answer was **0**, which reads
  exactly like a leak.

  The tell is a count and a listing disagreeing: `grep -c` said 2 and
  printing the lines showed only my own shell. Re-measured by snapshotting
  `ps` to a file first, which cannot contain the grep: **11 processes
  before the `SIGTERM`, 0 eight seconds after.** `#1665` is the issue that
  claim produced and it is closed as wrong.

* **A hanging `drivers` is a socket, and every recipe above answers "no".**
  Different instrument, same look, and the three diagnostics that work for
  `audit` all mislead here: `check.py` runs `drivers.py --quiet` so the log
  stays **empty**, the *worker* can sit at 0.0% CPU because it is blocked on
  a socket rather than computing, and `pgrep -f multiprocessing.spawn` finds
  nothing because `drivers` is **not pooled**.

  What identifies it is `lsof -p <pid>`: an **ESTABLISHED** connection to
  **port 11434**. A handful of rules reach the real model, and
  `Role.timeout` is 180s, so an unresponsive one can hold the suite for
  hours -- `#1333` watched it run 4h20m without finishing.

  **With a model serving and responsive the cost is nothing like that**,
  which is the half worth knowing before diagnosing a healthy run as hung.
  Measured 2026-11-30, `curl localhost:11434/api/tags` answering 200 in
  0.02s:

  ```
  the whole suite, --tries 40     1094s      1,079 rules
  affordance_match                 12.9s     the one rule that really calls it
  dm_constraints                    0.0s     scripted -- "no server at all"
  graph_furniture                   0.0s
  ```

  So the model's share is **~1%**, and the slowest rule in the suite is
  `fight_aftermath` at 120.8s, which touches no model at all. `#1333`'s
  own table lists `dm_constraints` among the rules that do *not* stub
  `chat` and it is scripted end to end -- so walking a rule body for
  `llm.chat` tells you which rules *mention* the model, not which ones
  spend on it. Time the rule; do not read the import.

  **Check the port first, then the clock.** One `curl` separates "a slow
  model is holding the gate" from "the gate is slow", and those have
  opposite fixes. #1333.

## The measurement instruments are for AI policy work. For rows, the question is "do they work"

**Both `winrate.py` and `scorecard.py` are AI-policy instruments and
neither is a gate on row work.** Camille, 2026-11-11, on being shown a
`scorecard` run for a chargen change:

> *"this is another thing I'm not sure we need to be running until AI
> policy work. The ONLY things we need to check for implementing all these
> rows is 'do they work'."*

So for implementing rows -- content, chargen, engine, ETL alike -- the
question is whether the row works, and three instruments answer it:

| | |
|---|---|
| `audit.py <refs>` | the row fires and does something |
| `drivers.py <rule>` | its printed rule holds, with a plant |
| `lint.py <file>` | the header and the body are well formed |

Everything else is a different question. **Do not reach for a balance or
tactical measurement to decide whether a row is finished** -- it cannot
answer that, and on a chargen change it cannot answer anything (see
below).

**And `scorecard`'s baseline makes the point for it.** Run against the
committed one today it reported *"baseline is 1264 commits behind, taken
at `c7a825e94` -- a number that moved may not be this change's doing"*,
and it is right: a median that reads 6.0 rounds against a "was" of 7.0
attributes nothing to the change in hand. Getting an attributable figure
means two runs of the instrument either side of the change, which is
fourteen minutes to answer a question row work does not ask.

* **`winrate.py` is for AI policy work and nothing else.** Camille,
  2026-11-11:

  > *"winrate NEVER needs to be calculated except for AI policy work."*

  It costs ~45 minutes to measure the weakest signal available -- its own
  docstring measures that 30 and 40 seeds detect nothing, and that a real
  effect wants 80 to 175 seeds per cell. Reaching for it on a content,
  chargen, engine or ETL change spends the budget on noise.

  **And on a chargen change it measures nothing**, independently of the
  cost: `winrate` and `replay` both reach `field_encounter`'s no-party
  branch, which builds each character with no `build=` and no `chassis=`,
  so every class is dealt `options[0]` -- the resolver's first leg -- and
  no drawn chassis. Measured on seed 7, the no-party path fields the first
  leg of all four classes where `Party.of` draws four different ones and a
  different wizard chassis.

  **So `replay` is sensitive to what a row DOES and blind to what the
  dealer DEALS**, and the session that measured this is the worked
  example. It reported **8 of 8 identical on all four commits that moved
  the draw** -- the chassis dealer, `ORIGINAL`, the printed-level filter
  and the race weighting, the last of which moved **63 of 96** legs -- and
  diverged only on the one commit that changed a row's behaviour, where it
  caught a single inserted event per fixture and earned its re-record.
  A green `replay` over a chargen change is therefore not weak evidence;
  it is none.

* **`scorecard.py` is the gate on a POLICY change and on nothing else.**
  Counted per side so a symmetric gain shows up instead of cancelling,
  and it goes through `Party.of` -- which makes it the only instrument
  that sees a chargen draw change at all, and is why it is tempting to
  reach for on one. Don't: seeing a change is not attributing it, and its
  own footer says so when the baseline is old.

When a policy change really does want a balance figure, prefer **round
count** -- `#217`'s 7-8 target -- and **hit rate**, which rest on
thousands of events per run rather than one outcome per fight, so they
read at sample sizes where a win rate is still noise.

## What each is for

| | |
|---|---|
| `check.py` | runs every instrument; `--fast`, `--all`, `--history` |
| `audit.py` | fire every declared row; catches raises and silent rows |
| `lint.py` | ruff, plus two structural walks. Python only — never `web/` |
| `leaks.py` | has a printed name got into the repo, a spec, a **quoted run in a comment**, a commit message or an issue, or has a tracked file **quoted an adventure the user owns**; `--specs`, `--cited`, `--modules`, `--history`, `--issues`, `--staged` |
| `blocked.py` | unfinished rows and what each waits on; the work queue |
| `questions.py` | does every issue tagged `question` end with a plain-language ask. Three outcomes: parked on Camille, **ANSWERED** (her comment is last, so it is yours), **NO ELI5**. Camille's requirement, 2026-11-06 |
| `todo.py` | are the markers still true; fails when a wanted symbol arrives |
| `impact.py` | which rows actually execute a given engine function; `--record`, `--record --refs`, `--select`, `--why`, `--stats`. Not a gate — a selector, and it fails open to WIDE on any doubt. **`check.py` consults it automatically**, with no flag, **and tops it up with the rows each clean commit touched** (9s for two rows, up to 250). A whole-corpus re-record is 1.3–2.8 hours and is now a **named job** rather than a schedule — the trigger is `check.py` printing `impact map: VOID`, and the owner is whoever rebuilt the database. Validity is keyed on a content digest of `game.db`, not its mtime, so an identical rebuild no longer voids it. Proven by a plant: a comment inside one `cast.py` method selects 71 rows of 23,062 and **70 of 70 raise** when that method is broken, with two equal-size controls undisturbed |
| `written.py` | written / not written / half-written on purpose. **Was `coverage.py`** and renamed in #853: `scripts/` is first on `sys.path`, so that name shadowed the real `coverage` library and stopped `impact.py` pooling its recording |
| `typecheck.py` | `ty` over the files that moved, against a **per-diagnostic** baseline keyed `rule|message` — so a new error is named and ten fixed plus ten introduced no longer reads as no change. `--all`, `--bless`, `--migrate`. **The file is `typecheck.py` and the instrument is `--only types`**: this row said `types.py` until 2026-12-01, and there is no such file — `eb814226` renamed it because `scripts/` is first on `sys.path` and `types.py` shadowed the stdlib `types` module. That is the *same* rename, for the same reason, as the `coverage.py` row above it |
| `localise.py` | does every heroic row carry the localisation fields it needs; `--freeze`, `--drift`, `--snapshot`, `--rules` |
| `cards.py` | does a monster ability's header say the numbers its stat block prints — attack, defence, damage, range, usage |
| `keywords.py` | does a row's header declare the keywords its card printed; a per-ref baseline that may shrink and never grow. `--record` |
| `targets.py` | can a row's target **pool** hold the thing its printed Target line names — a card reading "One weapon" offering an ally to pick. Same baseline shape as `keywords.py`. `--record` |
| `drivers.py` | one mechanic's printed rule on a board built for it; positive and negative controls. 474 rules, ~1,000s, and it does **not** narrow — so it is the wall-clock floor of every narrow run. Prints each rule's seconds and the slowest twelve; `--tries N` cuts the sample size of a statistical rule (default 250, 40 per commit) and is a **loosening**, so it owes a plant at the reduced size |
| `replay.py` | the regression net over `fixtures/`; `record`, `verify` |
| `api_smoke.py` | play an encounter over HTTP |
| `browser.py` | drive the real page in headless Chromium |
| `spec.py` | the sanitised brief handed to an author |
| `vocab.py` | the generated `Cast` surface — the authority on what exists; `--find` searches docstrings |
| `worktree.py` | a worktree per content agent, furnished so its gates can see their subject; `--add`, `--check`, `--remove`. **`--check` audits every worktree git knows about**, including hand-made ones, and asks the five questions a furnished tree must answer yes to — own `.venv`, `db.ROOT` pointing at itself, `names.json`, `game.db`, and a `leaks.py` new enough that its exit code means anything. Two of the four live worktrees on this machine failed it. Not in `check.py`: it is a setup tool and a wave is rare |
| `triage.py` | for every blocked symbol, does the thing already exist? Ranks candidates; `fixtures/triage.json` holds the verdicts, and `--drift` reconciles them against the tree |
| `twins.py` | for every blocked row, has somebody already written the same card? Ranks pairs by card text — **not a gate**. `--declared-twice` **is** one and is in `check.py`: no printed card may be declared both as something a character is *granted* and as something the draw can *deal*, which is two bodies for one card. Two different questions in one file, and the ranking stays a question |
| `fight.py` | play a whole fight and print the log |
| `show.py` | one row, printed text beside emitted events |
| `build.py` | rebuild `data/game.db` |
| `scorecard.py` | how well the AI is playing, counted per side against a committed baseline. **AI policy work only** -- the gate on a policy change and not on row work. It is the one instrument that goes through `Party.of`, which makes it tempting on a chargen change; seeing a change is not attributing it |
| `winrate.py` | how often the party wins. **AI policy work only** -- Camille's rule, see the section above. ~45 min for the weakest signal there is, and blind to the draw entirely |
| `bonuses.py`, `legs.py`, `mm3.py`, `issues.py`, `progress.py`, `waves.py`, `transcript.py` | narrower checks and ledgers |

## Triage is a ranker, not a gate

`triage.py` is deliberately **not** in `check.py`, and the reason is its own
output. It matches prose against a terse symbol name, so it produces
candidates and not verdicts — in the calibration run its top-ranked candidate
was **wrong seven times in ten**:

* `query.stat_block` for `spec.stat_block()` — same name, different layer;
* `choices.race_options` for `c.race_option()` — ranks *races*, where the row
  needs which sub-option *within* a race is current;
* `features.strikers.extra_damage` for `c.on_extra_damage()` — that helper
  *arms* a rider, the row needs a payout *announced*.

A number that is wrong 70% of the time cannot be a gate. What it can do is
put 1,105 symbols in an order worth reading, which nothing did before.

**And the fixture of verdicts is an asset that goes stale silently**, which
is what `--drift` is for. 883 verdicts, each written after reading both the
row and the code and quoting what it found — three spot-checked were all
correct, where the *automated* top candidate was wrong seven times in ten.
But nothing reconciled them against the thing they describe, so it recorded a
moment rather than detecting divergence from it. `--drift` asks four
questions, which are the four ways an entry goes wrong:

* **spent** — the symbol is no longer blocked. Evidence the verdict was
  right, and a candidate for deletion.
* **moved** — the live row count differs from the recorded one.
* **stale rows** — a ref the verdict's own prose names that carries no marker
  any more. The one that bites while *applying* a verdict.
* **live and unapplied** — a `mis-marked` verdict whose symbol is still
  blocked. **The actionable queue**, which nothing surfaced before.

It is **not** a gate and not in `check.py`, for the same reason `triage.py`
itself is not: every legitimate day's work moves all four numbers, and a check
that reddens on normal progress gets routed around. `localise.py --drift` is
the pattern — a manifest whose value is that it names the thing that moved.
#551.

**The measured rate, on the 24 symbols with the most rows waiting** — chosen
by row count rather than by looking tractable, which the hand-reading was not:

```
10 judged   2 mis-marked (19 rows)   1 probable (10)   7 real (97)
```

So **20–30% of symbols**, 15–23% of rows. Lower than the 7-in-14 the
hand-reading suggested, and that gap is the point: those families were picked
*because* they looked tractable. 20–30% is the unbiased figure to plan on.

**Record `real` verdicts too.** Half the value of the fixture is stopping the
next pass paying to reach a conclusion somebody already reached.

## Freezing the localisation

`localization/` is git-ignored and must stay so, so the freeze is a **manifest
of digests** in `fixtures/localisation.json` -- never the names. `--drift`
compares the file against it and names the ref and field that moved.

* **Re-freeze only once every change is explained.** The manifest is there to
  make a changed value visible; re-freezing to clear it is the same mistake as
  re-recording a fixture to clear a divergence.
* **`--drift` is not in `check.py`**, for the reason the rest of `localise.py`
  is not: every legitimate ETL change moves a value, so a gate on it would be
  red most of the time and get ignored.
* **The snapshot is the half a manifest cannot do.** A manifest detects loss; it
  cannot undo it, and once possessive, plural and alias forms are
  hand-corrected this file holds work that exists nowhere else -- the compendium
  carries none of those three fields. `--snapshot` writes a whole copy to
  git-ignored `logs/localization/`, and a restore has been proven end to end:
  emptying the file and copying a snapshot back gives a byte-identical
  localisation and a clean `--drift`.

## Re-recording fixtures

`replay.py record` rewrites the regression net, so it is the one command that
can hide a bug rather than find one. Before recording:

1. Show the diff is what you intended. **Normalise first** — positional event
   references (`Hit#1049`) and effect ids renumber whenever anything is
   inserted ahead of them, so a real comparison substitutes those out.
2. Say whether every change is an *insertion* or whether behaviour moved.
3. Record in its **own commit**, with nothing else in it, naming what moved
   and why. A re-record mixed with other work is where a regression hides.
