# Instruments

`scripts/` belongs to no component. Each file plays the real thing and
reports what it saw. `check.py` runs them.

Global rules are in the root `CLAUDE.md`.

## The rule that matters

**Never loosen an instrument to make a number look better.** If a check goes
red, either the code is wrong or the check's *definition* is — say which,
with evidence, and change the one that is wrong. When a number moves the
wrong way, say so plainly in the commit with both figures. **A silently
narrowed check is worse than a red one.**

Both directions have happened here: a check was over-broad and probing
*refuted* the first diagnosis, so reverting found the real bug; and a
verdict was too generous, crediting rows with the harness's own provocation
— fixing it moved them to SILENT, which **looks** like damage and is the
instrument starting to work.

**A check that cannot pass is the same failure pointed the other way.** A
count compared against zero, with nothing ever reading the baseline back,
reports FAIL on every run — and the one run that mattered would have looked
identical to the two hundred that did not.

**So the fix is a per-ref baseline that may not get worse**, never a raised
number: a silent row **not** on the list is red, a listed row that **works**
is red, a listed row still silent is named and passes. That is *stricter*
than a count, which cannot tell a narrow run whether its silent rows are the
known ones and cannot see ten rows healing while ten others break. Same
shape as `localise.KNOWN_LABEL_DRIFT`, `cards.KNOWN`, `keywords`, `targets`
and `docs` — tightened when it improves, red when it regresses, never a bare
allowance. #372.

**It cannot say "sometimes", and a draw-dependent row is where that bites.**
The list has two states and some rows have three: they fire on the hands
that pose them and are silent on the hands that do not — and un-refusing a
feat puts it in the chargen pool and moves every later draw. **So a healed
row is not always a fixed row.** What to do with one, in order:

1. ask whether a driver proves the row where a draw cannot move it. If so
   the entry is a statement about the **board** and belongs in
   `KNOWN_SILENT` with the oscillation named;
2. if nothing proves it, let the baseline record what is true today and say
   in the commit that it oscillates;
3. **do not delete an excuse on the strength of one draw.** One was deleted
   on Monday and restored on Wednesday.

## Rules

* **An instrument must not skip itself quietly.** A check that runs on half
  its runs is not a check. Pin the seed, and report a skip as a skip rather
  than passing.

  **And make the total reconcile.** The rule alone did not hold: eight sites
  in one file wrote `check.that(True, "... (skipped)")` — the parenthetical
  admitting it while `that(True, ...)` increments `passed` — and a bare `if`
  with no `else` dropped two checks with nothing recorded. **None of it was
  found by a failing check; it was found by arithmetic**, one run printing a
  pass count two below every other run. So print `(of N asked)` and make
  passed + failed + skipped come to N every run. **A count of passes says
  nothing about how many questions were asked.**
* **Prove a new check is load-bearing** by breaking the thing it watches and
  confirming it goes red. A check that has never failed has never been shown
  to work. **Load `prove-a-rule`** before writing one: it holds the order
  (the claim from the card *before* the body, so the implementation cannot
  bias it) and the adversarial plant.

  **The plant is self-administered, and that is its weakness.** The same
  session writes the assertion and the break that validates it, so both can
  be weak together. For a rule that matters, hand the plant to an agent
  that did **not** write the assertion, with the opposite objective: *find
  a break this assertion will not catch.* It finding one means the
  assertion was weak; it failing to is far stronger evidence than one
  hand-picked break reddening.

  **Break it the way a real author would, not the way you built it.** Two
  went wrong in one session, both instructively: removing a line left
  everything green, which proved *the line was dead* and proved nothing
  about the check; and a planted name went straight through a run reporting
  clean because the plant used `repr()` and the pattern took only backticks
  and double quotes — **the plant found a real gap in the pattern, not in
  the plant.** So **a plant that fails to go red is a finding either way.**
  Do not adjust the plant until you know which of the two is wrong.

  **And plant the check going blind, not only the thing it watches.** A gate
  with a waiver list has a second failure mode the usual plant cannot see:
  it stops *finding* something and reports clean, because the waiver covers
  a cluster that no longer forms. Breaking one normalisation took the
  findings from 6 to 4 and the run still **exited 0**, having silently lost
  two real ones. A stale waiver cannot tell "the duplication was fixed" from
  "this check went blind", and only the second is dangerous. **Any
  instrument with a named baseline wants that plant: break the *matcher*,
  not the subject, and check the count rather than the verdict.**
* **A check that passes over its own subject matter is the one to
  distrust.** `leaks.py` reported "no printed names in tracked files" on
  every run on record while dozens sat in comments and docstrings, because
  `identifies` waives a two-word name made of two ordinary words in running
  prose — which is correct — and nothing tested the *positions* where a
  waiver does not apply.

  **So gating your text is necessary and not sufficient.** A commit message
  or issue comment can pass `leaks.py` and still name two rows. Hand-read
  every quoted or backticked phrase before posting, and be most careful
  quoting a docstring out of this repo — **the places that explain the rule
  are the places that instance names to explain it.** #461.
* **Prefer the narrow question to the tuned one.** `--cited` asks only
  whether a file prints the name of a ref *it also cites*, which needs no
  waiver and so has none of the blind spot above; its first run found 20
  real leaks the wide walk had called clean for its whole life.
  `--modules` asks whether a tracked file quotes an adventure the user
  owns — which neither other pass can see, because both compare against the
  *compendium's* names and a module's cast was never in it.

  The plant test is the clearest evidence here that narrow beats tuned: a
  planted name beside its own ref turns `--cited` red naming the file, and
  in the **same run** the wide walk prints "no printed names in tracked
  files". Stop improving the wide search (#494 has a budget ceiling); ask
  the narrow question instead.

  **But a narrow question still needs the judgement the wide one makes.**
  `--cited`'s first draft had no waiver and reported over a thousand hits,
  most of them monster abilities whose printed name is a generic combat
  phrase — *"coincidence collapses once the search is scoped to cited refs"*
  is **true for invented names and false for mechanical ones.** Reuse
  `_trusted_vocabulary()` rather than writing a second one.

  Two notes on any such baseline: it matches as a **substring**, because
  shingles overlap and an exact key silences only one window of a phrase;
  and a key has to be the **distinctive fragment**, because a window can
  start mid-title.
* **A selector's bookkeeping is where its unsound bugs live.** Three in one
  afternoon, all in a *merge* rather than in anything that measures, and all
  pointed the same way — selecting too few rows, silently. A `setdefault`
  that could not keep a wide function wide; a ceiling computed as a fraction
  of the batch, so a two-row batch classified everything it touched as wide;
  and an incremental record stamping `recorded_at = HEAD`, claiming the whole
  map was as fresh as the three rows just measured.

  **So a merge must be diffed against the map it merged into**, field by
  field — wide stayed wide, no ref lost from a list, entries naming no
  touched row byte-identical. Each of the three was invisible in the run's
  own summary and obvious in that diff. **And prove the drop half with a
  *false* plant**: a first attempt put a ref on a function it genuinely
  reached, so it "survived" and said nothing.
* **Measure before optimising.** Worker counts and chunk sizes were blamed
  for `audit.py`'s runtime and benchmarking showed the current setting is
  the best available, with repeat runs of the same config varying enough to
  swamp the difference. The conclusion is in `_changed`'s docstring so it is
  not re-derived.
* **`--history` exists because the previous attempt grew a suite nobody
  could afford to run.** An instrument that has caught nothing in dozens of
  runs should justify its seconds.

  **A check that cannot ever go green does not belong in `check.py`.**
  `leaks.py --history`'s commit half reports messages that name something
  and can never be cleared — a pushed message is append-only — so a line
  printing the same number every run is the noise `--history` exists to
  prevent. Same call `localise.py --drift` gets: every legitimate ETL change
  moves a value, so a gate on it would be red most of the time and get
  ignored.

  **The network is a cost, not a disqualification.** `questions.py` needs
  `gh` and is in `check.py`, because an issue's last comment is editable by
  adding another, so it *can* reach zero — and it did within a day. An
  unreachable `gh` exits `NOTHING_IN_SCOPE`, so the run prints SKIP and is
  withheld from "all instruments clean" instead of passing. **A check that
  cannot pass is forbidden here; a check that cannot run says so.**
* **The gate worth having on a commit message is at `commit-msg` time**,
  which is the one moment a message is still editable:

  ```
  hooks/commit-msg                  tracked; git config core.hooksPath hooks
  uv run scripts/leaks.py --staged <path>        on a message file
  ```

  **`commit-msg`, not `pre-commit`.** git writes the message under
  composition to a temp file and hands a `commit-msg` hook its path as `$1`;
  a `pre-commit` hook runs before that file exists and sees only the
  **previous** message. And `--staged` now implies `--history` — it used to
  fall through to the tree-wide walk and print "no printed names in tracked
  files", which looks exactly like a message passing. #447, #1035.
* **Kill a spawned server by process group.** `self.proc` is the `uv`
  wrapper, not the server; `terminate()` orphans the uvicorn underneath and
  they accumulate for days. `start_new_session=True` plus `killpg`.
* **Use `$CLAUDE_JOB_DIR/tmp` or a uniquely named scratch file.** The
  scratchpad is shared and two agents have overwritten each other's.
* **Do not change the tree while an instrument is reading it.** Twice in one
  session a result was misread this way, and both times the first diagnosis
  was that the instrument was flaky: a board edited mid-run made rows pass
  and fail between runs; and a content file edited during a sweep reported a
  **raise** on a sound row, because `inspect.getsource` reads from disk and
  shifting line numbers make it tokenise from the wrong offset.

  The second is the worse trap, because a raise is the one number this
  project treats as inviolable. **`pgrep` before any tree change, not only
  before a launch.**

  * **`scripts/build.py` counts as changing the tree.** `etl.build` opens by
    deleting its output, so a rebuild under a running sweep pulls
    `data/game.db` out from under every worker.
  * **A worktree must not rebuild**, for the reason `etl/CLAUDE.md` gives.
    `build.py` refuses, with `--force`. #857.
  * **Never share `.venv` into a worktree.** The first `uv run` from the
    worktree re-points the shared editable install at its `src`, and several
    instruments call `uv run` internally — so this needs no deliberate act.
    From then the main checkout imports branch code, `db.ROOT` moves to a
    tree with no `localization/`, and **`leaks.py` degrades to a no-op that
    exits 0**: the only absolute rule in the project passing by not being
    asked. #1207.
  * **An own `.venv` is necessary and not sufficient** — it fixes the import
    and breaks the vocabulary. Furnish it with
    `uv run scripts/worktree.py --add <name>` and audit every worktree with
    `--check`. Two of the four on this machine were already wrong.
  * **A walk that cannot see its subject must exit `NOTHING_IN_SCOPE`, not
    0.** One branch printed SKIPPED and returned 0 while `modules/` was
    absent — and `modules/` is git-ignored, so a worktree reached it by the
    commonest route there is. Another raised `SystemExit` on a missing
    database, which the `contextlib.suppress` beside it never caught, so an
    unfurnished tree **reddened the leak gate with a message about a missing
    database**. #1704.
* **A stalled sweep and a slow one look identical, and two obvious
  diagnostics lie.** `audit.py` prints progress to stderr every 200 rows for
  exactly this reason (#343). Before reaching for `ps`:

  * **the parent sits at 0.0% CPU for the whole of a healthy sweep** — it is
    blocked in `pool.map` — and `ps -o stat` shows it `Sl`. So "the parent
    is idle" says nothing;
  * **the workers do not match the instrument's name.** Python starts a pool
    with `spawn` on macOS and `fork` on Linux, and a forked child
    **inherits argv** — so `pgrep -f multiprocessing.spawn` finds the sweep
    here and *nothing* on the desktop, which reads exactly like a stall. The
    portable check is **`pgrep -fa "<repo path>"`**;
  * **a log standing still is not a stall.** `check.py` buffers each
    instrument's output and prints it when that instrument finishes, so the
    log can sit unchanged for the whole of a wide `audit`.

  **Verify survivors by listing, never by counting.** `grep -c` counts the
  shell wrapper running the grep — the pattern is in its own argv, and the
  `[a]` bracket trick defeats a literal self-match and not that one. It
  reported 2 survivors where the answer was 0, which reads exactly like a
  leak, and became an issue closed as wrong. Snapshot `ps` to a file first,
  which cannot contain the grep. #1665.
* **A hanging `drivers` is a socket, and every recipe above answers "no".**
  `check.py` runs it `--quiet` so the log stays empty, the worker can sit at
  0.0% CPU because it is blocked on a socket, and it is **not pooled** so
  `multiprocessing.spawn` finds nothing. What identifies it is
  `lsof -p <pid>`: an **ESTABLISHED** connection to **port 11434**. A
  handful of rules reach the real model and `Role.timeout` is 180s, so an
  unresponsive one can hold the suite for hours.

  **Check the port first, then the clock.** With a model answering, its
  share of the suite is about **1%**, and the slowest rule touches no model
  at all — so walking a rule body for `llm.chat` tells you which rules
  *mention* the model, not which ones spend on it. **Time the rule; do not
  read the import.** One `curl localhost:11434/api/tags` separates "a slow
  model is holding the gate" from "the gate is slow", and those have
  opposite fixes. #1333.

## The measurement instruments are for AI policy work. For rows, the question is "do they work"

Camille, 2026-11-11, on being shown a `scorecard` run for a chargen change:

> *"this is another thing I'm not sure we need to be running until AI
> policy work. The ONLY things we need to check for implementing all these
> rows is 'do they work'."*

And on `winrate`, the same day:

> *"winrate NEVER needs to be calculated except for AI policy work."*

So for implementing rows — content, chargen, engine, ETL alike — three
instruments answer the question:

| | |
|---|---|
| `audit.py <refs>` | the row fires and does something |
| `drivers.py <rule>` | its printed rule holds, with a plant |
| `lint.py <file>` | the header and the body are well formed |

**Do not reach for a balance or tactical measurement to decide whether a row
is finished.** It cannot answer that, and on a chargen change it cannot
answer anything:

* **`winrate.py` costs about forty-five minutes to measure the weakest
  signal available** — its own docstring measures that small seed counts
  detect nothing.
* **Both it and `replay` are blind to the draw.** Both reach
  `field_encounter`'s no-party branch, which builds each character with no
  `build=` and no `chassis=`, so every class is dealt the resolver's first
  leg. So **`replay` is sensitive to what a row DOES and blind to what the
  dealer DEALS**: it reported 8 of 8 identical across four commits that
  moved the draw — one of which moved most of the legs — and diverged only
  on the commit that changed a row's behaviour. **A green `replay` over a
  chargen change is not weak evidence; it is none.**
* **`scorecard.py` is the gate on a POLICY change and on nothing else.**
  Counted per side so a symmetric gain shows up instead of cancelling. It
  goes through `Party.of`, which makes it the only instrument that sees a
  draw change at all and is why it is tempting on one — **don't: seeing a
  change is not attributing it.** Its own footer says so when the baseline
  is old, and against a baseline hundreds of commits behind a moved median
  attributes nothing.

When a policy change really wants a balance figure, prefer **round count**
(#217 has a stated target) and **hit rate**, which rest on thousands of
events per run rather than one outcome per fight, so they read at sample
sizes where a win rate is still noise.

## What each is for

| | |
|---|---|
| `check.py` | runs every instrument; `--fast`, `--all`, `--history` |
| `audit.py` | fire every declared row; catches raises and silent rows |
| `lint.py` | ruff, plus two structural walks. Python only — never `web/` |
| `leaks.py` | has a printed name got into the repo, a spec, a quoted run in a comment, a commit message or an issue, or has a **changed** file quoted an adventure the user owns, named its cast, or named one of its own graph's entities; `--specs`, `--cited`, `--modules`, `--categories`, `--ingest`, `--everything`, `--history`, `--issues`, `--staged` |
| `symbols.py` | the authoring vocabulary, sorted into categories and written to `docs/`. Verifies the committed files; `--write` |
| `parity.py` | is every row the compendium prints accounted for in `game.db` — a reasoning error rather than a bug, so it is asked rather than assumed |
| `gist.py` | runs `story/gist.py` over a converted module with a local model. `--score` checks it against a key and needs none. Not in `check.py`: needs `modules/` |
| `openings.py` | what an import lost against its own pages: a talk with nobody in it, nothing to see on arriving, a quest or a rank that differs, surprise left out; `--arm v4`. A new kind of loss gets a check here. Not in `check.py`: needs `modules/` |
| `one_fight.py` | plays one fight of an adventure many times, fresh party, **at the level the pages before it add up to**; `--against` a second copy, same seeds. Use it, not a script of your own: `run.begin` deals the adventure's first level. Not in `check.py`: needs `modules/` |
| `shelf.py` | which pages of an imported book are adventure and which are setting; `--all`. Not in `check.py`: needs `modules/` |
| `clues.py` | how many clues point to each thing an adventure's players must work out; `--lines` lists all they can be shown. Not in `check.py`: needs `modules/` |
| `checks.py` | a book's look-and-listen lines and challenge numbers into its converted scenes, or listed for a person. `--write`; `--root` for a copy. Not in `check.py`: needs `modules/` |
| `intake.py` | arm two's skeleton for a module, and what it dropped; `--all`, `--check-table` |
| `ingest.py` | a module's pages into a story graph, locally; `--refresh` needs no model. Not in `check.py` — `--ingest` there is `leaks.py`'s flag, which is a different question |
| `parse.py` | does every parser agree with the column the compendium states for itself — the **parse-level harness** `build.py` names, so an `etl/` change is checkable without a rebuild. Reads `compendium.sqlite`, never `game.db`; `--show <id>`, `--limit` |
| `docs.py` | an instruction file growing past its budget, and a rules file narrating its own past text; `--record` |
| `blocked.py` | unfinished rows and what each waits on; the work queue |
| `questions.py` | does every issue tagged `question` end with a plain-language ask. Three outcomes: parked on Camille, **ANSWERED** (her comment is last, so it is yours), **NO ELI5** |
| `todo.py` | are the markers still true; fails when a wanted symbol arrives |
| `impact.py` | which rows execute a given engine function; `--record`, `--record --refs`, `--select`, `--why`, `--stats`. Not a gate — a selector, and it fails open to WIDE on any doubt. **`check.py` consults it with no flag** and tops it up with the rows each clean commit touched. A whole-corpus re-record is hours and is a **named job**, triggered by `check.py` printing `impact map: VOID` and owned by whoever rebuilt the database |
| `written.py` | written / not written / half-written on purpose |
| `typecheck.py` | `ty` over the files that moved, against a **per-diagnostic** baseline keyed `rule\|message`, so ten fixed plus ten introduced no longer reads as no change. `--all`, `--bless`, `--migrate`. The instrument is `--only types`; the file is `typecheck.py`, renamed because `scripts/` is first on `sys.path` and `types.py` shadowed the stdlib — the same rename, for the same reason, as `coverage.py` → `written.py` |
| `localise.py` | does every heroic row carry the localisation fields it needs; `--freeze`, `--drift`, `--snapshot`, `--rules` |
| `cards.py` | does a monster ability's header say the numbers its stat block prints |
| `keywords.py` | does a row's header declare the keywords its card printed; `--record` |
| `targets.py` | can a row's target **pool** hold the thing its printed Target line names; `--record` |
| `drivers.py` | one mechanic's printed rule on a board built for it, with positive and negative controls. It does **not** narrow, so it is the wall-clock floor of every narrow run. Prints each rule's seconds and the slowest twelve; `--tries N` cuts a statistical rule's sample size and is a **loosening**, so it owes a plant at the reduced size |
| `replay.py` | the regression net over `fixtures/`; `record`, `verify` |
| `api_smoke.py` | play an encounter over HTTP |
| `browser.py` | drive the real page in headless Chromium |
| `restart.py` | restarts the running game by asking first: every open page counts down and can say not now. `--why`, `--port`. Use it for any restart of a game somebody may be playing |
| `feedback.py` | what players said with the feedback button and nobody has filed; `--filed <note> <issue>`. **The words and pictures hold printed names**: never in an issue. Not a gate |
| `spec.py` | the sanitised brief handed to an author |
| `shapes.py` | what each monster looks like and how that is known; `--find` searches your books for the weak ones. Not in `check.py`: run it when books are added |
| `vocab.py` | the generated `Cast` surface — the authority on what exists; `--find` searches docstrings |
| `worktree.py` | a worktree per content agent or per session, furnished so its gates can see their subject; `--add`, `--session`, `--check`, `--remove`. Not in `check.py`: a setup tool, and a wave is rare |
| `triage.py` | for every blocked symbol, does the thing already exist? Ranks candidates; `fixtures/triage.json` holds the verdicts and `--drift` reconciles them |
| `twins.py` | for every blocked row, has somebody written the same card? Ranks pairs — **not a gate**. `--declared-twice` **is** one and is in `check.py` |
| `fight.py` | play a whole fight and print the log |
| `show.py` | one row, printed text beside emitted events |
| `pairs.py` | two cards that crash only together |
| `build.py` | rebuild `data/game.db` |
| `moved.py` | which refs a rebuild actually moved, by digesting two `game.db` copies per ref. **Not a gate -- a selector**, and it fails open to WIDE on any doubt. An empty diff means an `etl/` change moved no number a row reads, so **no audit is owed**; otherwise it prints the `audit.py` line. Measured: a one-field parser change goes from the wide sweep to **2.5s over one row**. Needs the previous database, so it is not in `check.py` |
| `both.py` | every check once, shared between this Mac and the desktop: `desktop`, `here`, then `read`. Use it before a push instead of `check.py --all` twice. Not a gate: it runs them |
| `heavy.py` | one heavy job at a time on this Mac, on the desktop and on its card. Bare: who has what. `run cpu\|gpu -- <command>` holds a lock for a job that does not take its own. Not a gate |
| `scorecard.py` | how well the AI is playing, per side against a committed baseline. **AI policy only** |
| `strikers.py` | how often each striker class gets the extra damage its card gives it, and why not. Takes the heavy lock. **AI policy only** |
| `selfplay.py` | what a fight or a day costs the party in surges, one AI against another. **AI policy only** |
| `runpage.py` | a live page on this Mac that shows how a learning run is going. **It only reads** |
| `train.py` | learns the AI's weights by playing, one side at a time; `--resume`, `--show`. Book it with the controller. **AI policy only** |
| `prices.py` | what a surge, a daily and an action point are worth to the rest of a day, by taking them away at random. Book it with the controller. **AI policy only** |
| `winrate.py` | how often the party wins. **AI policy only** — see above |
| `beats.py` | what the DM and the companions actually wrote: facts echoed, covered, secrets out, a party member narrated who declared nothing. `--covered` judges and needs a model; `--compare` reads two arms. **Not a gate** — every legitimate change on that path moves every figure |
| `bonuses.py`, `legs.py`, `mm3.py`, `issues.py`, `progress.py`, `waves.py`, `transcript.py` | narrower checks and ledgers |

## Triage is a ranker, not a gate

**`triage.py` is deliberately not in `check.py`**, and the reason is its own
output: it matches prose against a terse symbol name, so it produces
candidates and not verdicts. In the calibration run its top-ranked candidate
was **wrong seven times in ten** — a same-name match at a different layer, a
helper that *arms* a rider where the row needs a payout *announced*. A
number that is wrong 70% of the time cannot be a gate. What it can do is put
every blocked symbol in an order worth reading, which nothing did before.

**The fixture of verdicts is an asset that goes stale silently**, which is
what `--drift` is for. Each verdict was written after reading both the row
and the code; nothing reconciled them against the thing they describe.
`--drift` asks the four ways an entry goes wrong — **spent** (the symbol is
no longer blocked), **moved** (the row count differs), **stale rows** (a ref
the verdict names carries no marker any more, which is the one that bites
while *applying* a verdict), and **live and unapplied** (a `mis-marked`
verdict whose symbol is still blocked — the actionable queue, which nothing
surfaced before).

It is **not** a gate either, for the same reason: every legitimate day's
work moves all four numbers. `localise.py --drift` is the pattern — a
manifest whose value is that it names the thing that moved. #551.

**Record `real` verdicts too.** Half the value is stopping the next pass
paying to reach a conclusion somebody already reached.

## Freezing the localisation

`localization/` is git-ignored and must stay so, so the freeze is a
**manifest of digests** in `fixtures/localisation.json` — never the names.
`--drift` names the ref and field that moved.

* **Re-freeze only once every change is explained.** The manifest exists to
  make a changed value visible; re-freezing to clear it is the same mistake
  as re-recording a fixture to clear a divergence.
* **The snapshot is the half a manifest cannot do.** A manifest detects
  loss; it cannot undo it, and once possessive, plural and alias forms are
  hand-corrected this file holds work that exists nowhere else — the
  compendium carries none of those three fields. `--snapshot` writes a whole
  copy to git-ignored `logs/localization/`, and a restore is proven end to
  end.

## Re-recording fixtures

`replay.py record` rewrites the regression net, so it is the one command
that can hide a bug rather than find one. Before recording:

1. **Show the diff is what you intended. Normalise first** — positional
   event references and effect ids renumber whenever anything is inserted
   ahead of them, so a real comparison substitutes those out.
2. **Say whether every change is an *insertion*** or whether behaviour
   moved.
3. **Record in its own commit**, with nothing else in it, naming what moved
   and why. A re-record mixed with other work is where a regression hides.

---

**`NOTES.md` holds why each rule above is a rule and what it cost to
learn.** Read it when a rule here looks wrong, arbitrary, or more cautious
than it needs to be — not before.
