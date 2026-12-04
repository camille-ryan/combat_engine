# Repo-wide — notes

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

# CLAUDE.md

Operative rules, and this file is what must be obeyed. Component rules live
in a `CLAUDE.md` inside each component directory — read the one you are
working in.

**Reasoning goes in a sibling `NOTES.md`, never in a `CLAUDE.md`.** Keep it —
several rules in this tree exist *because* a short version got misread — but
keep it there, where it is not auto-loaded. `src/combat_engine/story/` is the
worked example and `scripts/docs.py` holds a line budget per file; lowering a
budget follows a trim and never the reverse.

**`CONTRIBUTING.md` is stale** and contradicts this file on the name rule.
Do not work from it. #1748.

## Issues are the tracker

**Read every comment on an issue before working on it.** All of them, every
time, and on any issue it links to. Not the title, not the body alone.

In this repo the body is the stale part and the comments are the current
state, routinely:

* #214's body opens with 1,177 rows. The real number is 808.
* #217's **last comment** reverses its own verdict — from "missing the
  target by half" to "we are on target". The body still says the old thing.
* #213's entire design is in comments and appears nowhere in the body.
* #110's body said 1,295 powers, its comments said 127, the tree held 17.

Reading a body alone has already cost a re-triage here. `gh issue view N
--comments`.

The rest of the policy:

* **File an issue as work comes up**, not at the end of it. An unfiled
  finding is lost.
* **One issue names one gap in one component.** An issue spanning two is
  two issues. The same rule applies to markers and for the same reason: one
  symbol serving three needs made twelve rows report ready when a third of
  it landed.
* **A `question` tag carries a plain-language version, as the last
  comment.** Camille, asked directly, 2026-11-06:

  > *"can we make it required that when you add a question tag to an issue
  > you give an ELI5?"*

  Required, and `scripts/questions.py` is the gate -- unpaused in
  `check.py`, because a backstop nobody runs is not a requirement. It
  reports three states, which are three different jobs:

  | | meaning |
  |---|---|
  | parked | your ask is the last comment, in plain words — waiting on Camille |
  | **ANSWERED** | *Camille's* comment is last, so it is waiting on **you** — act on the ruling and drop the tag, or re-ask |
  | **NO ELI5** | tagged with no plain-language version — the thing this rule forbids |

  What the plain version holds: **what is broken**, **what is being
  asked**, **what each option means**, and **your pick**. Short sentences,
  no jargon, no line numbers. The technical comment stays above it; this
  is not a replacement for it.

  **Last comment, not any comment**, for this section's own first reason:
  the bottom of the thread is where the current state lives, so an ELI5
  buried under four later notes of yours is not the thing Camille reads.

  And it is worth the effort rather than a formality: the first pass over
  the parked list found **14 of 15** had none, one issue whose plain
  version Camille still could not follow (*"I still don't understand the
  question"*), and three stale blockers found only because writing the
  simple version forced the thread to be read end to end.
* **Put new state in a comment**, not by editing the body. That is what
  keeps the convention working — and it is why the bodies above went stale.
* **Close with the measurement**: what landed, what moved, how it was
  verified. "Done" is worth nothing to the next reader. Say what you did
  *not* do, too.
* **Triage before working.** Prefer the issue that unblocks others.
* **Check a cited blocker's state before planning around it.** An issue
  saying *"blocked on #N"* is a claim about #N **on the day it was
  written**, and nothing re-checks it. A triage sweep of the 63 open
  non-`question` issues on 2026-11-02 found **nine** citing a blocker or
  tracker that had since closed:

  | the issue | cites | state |
  |---|---|---|
  | `#312` | `#313` | closed — it had been idle on a false premise |
  | `#505` | `#914` | closed, and the title still cites `#235` before that |
  | `#955` | `#1016` | closed; the action half was unblocked and unnoticed |
  | `#599` | `#132`, `#157` | both closed — the batch it waited for is gone |
  | `#981` | `#539`, `#956`, `#959`, `#974` | all four closed |
  | `#1039` | `#539` | closed |
  | `#1011` | `#964` | closed |
  | `#988` | `#786` | closed, leaving its finding homeless |
  | `#1047` | `#1010` | closed — and the in-code pointer says so too |
  | `#581` | `#812` | closed, and five rows were tracked against it |

  It is **one command** — `gh issue view N --json state` — and it is the
  cheapest check on this list by an order of magnitude. Do it for every
  blocker an issue names *before* believing the issue is held, and before
  concluding anything is blocked.

  Two things make this worse than ordinary staleness. A closed blocker
  reads exactly like a live one, so the issue looks correctly parked rather
  than wrong. And the pointers **chain**: `#505` was re-pointed from `#235`
  to `#914` and both are now dead, so a reader following the thread lands
  on a second stale answer and may stop there.

  The same applies to a pointer **in code**. `#1047`'s own
  `Table.target` docstring still defers to `#1010`, which is closed and of
  which `#1047` is the successor.
* **A rules table quoted in an issue is evidence a table exists, not
  evidence of its contents.** Read the page in `resources/` before writing
  one into code — the PDF extracts with `pypdf`. Five issues, measured:

  | | what the quote got wrong |
  |---|---|
  | `#982` | its four heroic rows were exact; its claim that `story/dc.py` (now `combat_engine/dc.py`) holds "the DC half of the same table" was false — that table is a revised **per-level** one and the printed one is three-level **bands** |
  | `#988` | one ten-row table was really **three** printed tables, each with a **Level** column that was dropped; one row renamed, one omitted, three absent from the book |
  | `#1010` | **exact.** All 20 cells of a ten-band, two-column table, and the sentence under it, verbatim |
  | `#972` | **exact.** The whole level-adjust rule, verbatim, and it had already shipped |
  | `#1021` | **exact, and my "the table does not exist" was the wrong answer** — Camille corrected it. The size-keyed table is on DMG page 125 and gives all eight sizes, naming the parcel numbers to add or remove. I searched for an `N characters` phrase and for the heading in normal case; it renders in small caps as `charact Er Group sizE and trEasurE parcELs`, so neither could match. **A failed search is not an absent table** — see the paragraph below |

  **This table used to say "three of the four quotes were not what they
  said", and counted `#1010` and `#972` among the three on the ground that
  "both quote DMG2, which is not in `resources/`, so neither is checkable".
  Every clause of that was wrong**, and it is the sharpest case in this file
  of the mistake the file is about:

  * `resources/` holds **18** PDFs and one of them is `Dungeon Masters
    Guide 2.pdf`. The session that wrote the claim opened the *first*
    Dungeon Master's Guide, correctly found no minion damage table in it,
    and concluded the source was absent. `ls resources/` was never run.

    **This bullet said "six" until 2026-11-10, which is the joke the
    paragraph is about told on itself.** The count was right when written
    and the directory grew; a reader checking whether a source was present
    would have been working from a number a third of the truth. Counted
    with `ls resources/*.pdf | wc -l`, which is the one-command check this
    very bullet recommends. Do not quote a count from here -- run it.
  * `#972` does not quote DMG2 at all. It quotes the first DMG, which was
    never in doubt.
  * Both quotes check out **exactly** — 20 of 20 cells on one, the entire
    rule on the other. So the tally is **2 of 4 wrong, not 3**, and a
    reader was being told to distrust the two that were right.

  So the lesson is narrower and more useful than the old headline: **the
  numbers were right in 5 of 5 cases, and what went wrong was always the
  structure around them** — which table a row came from, which columns
  were dropped, which file holds the other half, whether the table is
  there at all. `#982` is the worked example: pairing a banded damage
  table with a per-level DC table misaligns in the **row keys**, so
  nothing would have raised and a level-5 trap would have read band
  `4th-6th` damage beside level-5 DCs from another edition.

  **And the fifth case inverts the direction, which is why the count moved
  from 4 to 5.** `#1021`'s quote was *exact* and this file called the
  table non-existent — so the error was mine and not the issue's, and it
  took Camille correcting it to find. Three searches had come back empty:
  an `N characters` phrase, the heading in normal case, and a scan of all
  221 pages. The heading renders in small caps, extracting as
  `charact Er Group sizE and trEasurE parcELs`, so every one of those
  searches was asking for text the page does not contain.

  So: say in the code which printing a table came from and what could not be
  verified; **`ls resources/` before declaring a source absent**, because
  that is a one-command claim and it was wrong here for two days; **grep a
  distinctive phrase from a table's *body* before declaring the table
  absent**, because a heading is the least reliable thing to search for —
  it is the text most likely to be set in a display face that extracts as
  nonsense, and the body row `Add three parcels` found the page
  immediately; and if the only source really is a quote, say so on the
  issue rather than landing it.
  Same rule as a census — see *"an issue's census is a floor"* — applied to
  the cells instead of the count.

  **And searching `game.db` is not searching the compendium.** A sixth
  case, 2026-11-24, and it is a different mistake from the five above:
  the numbers were not wrong and no table was misread. `#1561` said the
  superior implements *"the compendium lacks"*, Camille said to look
  again, and they are there — 39 of them. Every search behind the claim
  had run against `data/game.db`, which is the **built output**, so it
  could only ever report what ETL already imports. The source is
  `compendium.sqlite` in the repo root, 140 MB, git-ignored, and it is a
  different schema: `Item`, `Power`, `Monster` with a `PlainTxt` column,
  not `item`/`power` with a `spec`.

  So **an absence in `game.db` is a claim about ETL, never about the
  source.** The two readings have opposite owners — a missing importer is
  work we can do, a missing page is not — and they are told apart by one
  query against the other file.

  **And the second guess was wrong too, which is the part worth keeping.**
  Having found the rows, I wrote that *"there is no implement importer at
  all"*. There is, and it is complete: `Category='Implement'` holds 580
  rows, 412 of them in the heroic band, and **412 of 412 are in
  `game.db`**. Camille's follow-up — *"are we not importing things from
  the item table? Like there is other missing content?"* — is what forced
  the measurement that found it:

  ```
  compendium `Item` rows                3,752
    absent from game.db                 1,318   35%
      LevelSort > 10                    1,273   deliberate, MAX_ITEM_LEVEL = 10
      LevelSort == 0                       45
      LevelSort 1..10                       0   nothing in band is lost
  ```

  So the importer loses **nothing it is meant to take**, and the real gap
  is 45 rows, not a category and not 35%. They are excluded by
  `WHERE (LevelSort BETWEEN 1 AND ?) OR Category = 'Equipment'` — which is
  the **same hole `#876` already fixed once**, for `'Equipment'` only. Of
  the 45: 39 superior implements filed under `Category='Weapon'` with no
  `Damage` line (so the weapon importer rightly skips them), 4 table
  placeholders that are not items at all, and 2 genuinely level-less
  rows.

  The lesson is therefore two-part. Opening the right file told me the
  rows existed; it did **not** tell me why they were missing, and my first
  explanation for that was as wrong as the original claim. A 35% absence
  that is 97% deliberate reads exactly like a broken importer until the
  exclusion is read. #1581.

### Labels

**Four** orthogonal axes. Pick one from each that applies.

* **Component** — `etl`, `engine`, `content`, `wire`, `ui`, `policy`,
  `chargen`, `story`. Exactly one. `policy` is the **AI policy** —
  `src/combat_engine/policy/`, what the AI chooses — and nothing else.
* **`instruments`** for `scripts/`, which belongs to no component and so has
  no entry above. The label existed and this list did not mention it, so
  eight issues about an instrument were filed against a component instead —
  five of them on `policy`, which made "show me the AI policy work" return
  the audit board and a browser check. If the fix is in `scripts/`, it is
  `instruments`; if the deliverable is a row or a marker, it is the
  component that owns the row.
* **Kind** — `bug`, `balance`, `documentation`, `enhancement`.
* **Content type**, when it is content work — `monsters`, `powers`,
  `items`, `feats`, `features`.
* **`lowest priority`**, and only on Camille's say-so. *"Wanted
  eventually, explicitly deferred."* It is the fourth axis and it was
  added on `#1653`, asked for in those words:

  > *"Can you find some way of marking this as lowest priority? I'd like
  > to leave them off but we can come back to it after a lot of other
  > work is finished."*

  **It is not `wontfix` and not a `declined=` marker.** Both of those mean
  nobody is coming back; this means somebody is, later. So a triage sweep
  ranking the backlog skips these rather than re-deciding them, and
  `gh issue list --label "lowest priority"` is the list of what was set
  aside on purpose.

  **A label alone is not the record**, which is why this bullet exists
  rather than only the label. `scripts/rules.DEFERRED_ROWS` holds the
  deferral *with its count*, and `rules._deferred` goes red when the
  number moves -- because a decision taken about 89 rows is not a
  decision about 90, and an absence nobody counts is indistinguishable
  from an oversight. **Two entries, and their counts are deliberately
  not written here.** This said *"`#1653`'s 89"* while the table held
  **90** and the table's own note said *"Now 90, and the +5 is a ruling
  rather than a discovery"* -- so the one line in this file whose whole
  argument is that a deferred count must be watched had itself gone
  stale, which is the joke the paragraph below about `ls resources/`
  already tells once. `#1653`'s entry has been 89, 86, 85 and 90 at
  various points, every move for a recorded reason.

  Ask the table, which cannot decay:

  ```
  uv run python -c "import sys; sys.path.insert(0,'scripts'); import rules; \
    print([(k, n) for k, _f, n, _why in rules.DEFERRED_ROWS])"
  ```

`claude` marks an issue opened on Camille's behalf, and **it cannot be read
in either direction.** Re-measured 2026-11-02 over every issue, open and
closed:

```
1,081 issues           834 carry `claude`      247 do not
of those 247, at least  42 carry a Claude signature in the body
```

So the conclusion is unchanged and its **reason has inverted**. This said
*"carried by 400 of 400 issues, so it distinguishes nothing"* — universal,
and therefore noise. It is not universal: it is **77% and inconsistently
applied**, which is worse, because a label at 100% is at least honest noise
while one at 77% invites the inference it cannot support. Absence does not
mean Camille opened it — `#1057`–`#1068` is a contiguous run of Claude's own
filings with no label at all.

Either apply it on every filing or invert it to mark the ones Camille opens.
Until then **do not infer authorship from it**, and do not quote the 400.

## Attribution: the record cannot tell Camille's words from Claude's

Camille asked, 2026-10-28, whether anything shows the difference. Measured:

| where | distinguishes? |
|---|---|
| git commits | **yes** — author is `Claude (Camille)` |
| issue comments | **no** — every one is authored `camille-ryan`; Claude posts via `gh` |
| the `claude` label | **no** — 834 of 1,081, and 42 of the 247 without it are Claude's own |
| in-code notes | **no** — 126 attributions, **3** carry a verbatim quote, **79** are a bare "Camille's call/rule" |

So **git history is the only audit trail**, and every *"Camille's call"* in
this tree is Claude's paraphrase of a chat turn with nothing to check it
against. That is not a hypothetical cost. `#877` carried *"Decided: a dealt
character carries nothing expendable. Camille, asked directly"* — written by
Claude, quoted onward on `#520` as a governing ruling, and **Camille did not
recall making it**. The real ruling, given the next day, was the opposite:
50 pieces of mundane ammunition and 5 throwing weapons. A paraphrase had
been steering the design.

So:

* **An attribution carries a verbatim quote, in a blockquote, or it says it
  is a paraphrase.** A quote is checkable against a transcript; "Camille's
  call: X" is not. The 79 bare ones get corrected as they are touched, not
  in a sweep.
* **Sign every issue comment.** A trailer — *"Claude, posting on Camille's
  behalf"* — so the author field being `camille-ryan` stops misleading.
* **A ruling is recorded as a quote, not a summary**, on the issue it
  governs.
* And when a note says Camille ruled something, **the quote is the
  evidence**. Without one, treat it as Claude's reading and say so — the
  same standard this file already applies to a census or a marker.

## The one rule

**A name must not enter a tracked file.** Specs come out of
`scripts/spec.py` with flavour stripped and every reference as a ref. Prose
lives in git-ignored `localization/`. This is the legal basis of the project:
game systems are not copyrightable and prose is.

The rule binds **what an author sees and what the repo holds**, not what can
ever be looked at:

* **A name must not enter a tracked file** — not a comment, a docstring, a
  variable, a commit message, an issue, a column. `scripts/leaks.py` checks
  both halves and has caught a real one (15 reward titles sitting in
  `item.slot`). This half is absolute.

  **But the places are not equally urgent, and reading them as equal has cost
  real effort.** Camille's ordering, #447:

  | | where | |
  |---|---|---|
  | 1 | **a player is shown it without `localization/`** | *critical* |
  | 2 | in the code | near-critical |
  | 3 | in an issue or a commit message | avoid, do not chase |

  The list above reads flat — a commit message named in the same breath as a
  column — and on that reading a session built a verified scrub for 20 issue
  bodies and asked for a permission grant to apply it. Camille had already
  said *"I'm not too worried about git history. It's only truly important that
  none of it gets in code, and CRITICALLY that no wotc content gets displayed
  to a user who doesn't have the localization file."*

  So: fix tier 2 when you find it, and **strive** for tier 3 — a message is
  editable for exactly one moment, so a hook there is the right amount of
  effort. Never rewrite tracker history for it.

  **That hook exists now, and this paragraph used to describe one that could
  not have worked.** It said *"a pre-commit `leaks.py --history --staged`"*,
  and both halves were wrong. `pre-commit` runs before git writes the
  message under composition, so the hook would have read
  `.git/COMMIT_EDITMSG` — the **previous** commit's message — passing the
  new one every time and failing on text nobody could still edit. And a
  bare `--staged` fell through to the tree-wide walk and printed *"no
  printed names in tracked files"*, which reads exactly like a message
  passing. Five messages were "checked" that way in one session and none of
  them was read.

  It is `hooks/commit-msg`, tracked, reached through `core.hooksPath`:

  ```
  git config core.hooksPath hooks     once per clone
  ```

  `--staged` now implies `--history` and takes the message path git hands
  the hook. Proven by committing a planted printed name: refused, naming
  the ref, with HEAD unmoved. #1035. Tier 1 is the one worth building an instrument for, and `#467` is
  that gap: nothing verifies what the page renders when the localisation is
  absent.

  **`#467` is deferred, though, and this paragraph read as a call to
  action.** Camille: *"defer 467. I don't really care until I try to
  distribute it."* The right trigger is **before the first distribution**,
  and until then the exposure is "unverified" rather than "known broken" —
  `db.localisation()` returns `{}` when the file is gone rather than
  raising, and all seven read sites in `api/wire.py` already go through
  `.get(ref) or {}`. The issue holds the design, the `@cache` trap and the
  two load-bearing proofs it needs, so none of that has to be re-derived.

  Said here because the sentence above sent a session to read `#467` in
  full before finding the deferral in its one comment — the same cost this
  file's own first rule is about, with this file as the stale part.
* **A content agent is shown each name beside its ref, and writes only the
  ref.** This replaced "shown no name, ever" on **2026-10-12**, on Camille's
  call:

  > *"We originally created this method to keep agents from accidentally
  > including power names, and I think it's created problems where an agent
  > doesn't know when something refers to itself. Instead, we should supply
  > the agent the name and its ref, and give it explicit instructions to only
  > use the ref from localization instead of the name."*

  What the old rule cost: **a row could not tell when a clause meant
  itself.** Every ref in a card looks alike, so an author could not
  distinguish "the zone lasts until the end of m6233's next turn" — this
  creature — from a reference to somebody else, and guessed. Six monster rows
  sat blocked on a general facility for addressing another creature's aura
  when all six meant their own, and it took a ruling to unstick them.

  So `spec.py` now ends each brief with a **glossary**: every ref the card
  mentions, beside its printed name, **with this row's own ref marked**. The
  card text itself is unchanged — still refs — so the body stays safe to copy
  from, which is the failure mode worth engineering against.

  **The guarantee is no longer by construction. It is instruction plus
  gate**, and the gate is `leaks.py --cited`: a file may not print the name
  of a ref it also cites. That is a narrower question than the tree-wide name
  search, so it needs none of the waivers that give the tree-wide search its
  #494 blind spot. Its first run found **20 real leaks** that every previous
  run of `leaks.py` had reported clean — five feature names in one SQL
  comment, four race names, and one in a `trigger=` string the page renders,
  which is tier 1.

  Two honest notes. The construction guarantee was **already false** (#528:
  `spec.py` leaks a name in associated-powers clauses), so it described an
  intention, not the output. And a one-word ordinary name beside its own ref
  is still not caught — that case belongs to the tree-wide walk.
* **The main session may read a name and tell Camille**, in chat. That is
  not redistribution and it is sometimes the only way to settle a question —
  "is the database recording this row properly" was answered by reading
  three range lines, and reading them found two parser bugs and one author's
  invented number that four narrower probes had each misdiagnosed.

**Search the web for a *mechanic* you do not understand — never for a
name.** Those are different questions and only the second is forbidden.

## Global rules

* **Hand-write every row.** No regex, no loop minting rows from a table.
  The one exception is a small `_feature(ref, what)`-style helper for a run
  of rows that genuinely share a marker.
* **The printed row wins over a printed table.** Camille, asked directly,
  2026-10-31:

  > *"We should always stick with the printed rows unless using some house
  > rule flag later on (potentially a 'update to MM3 math')."*

  This answers the question *"never derive a number the page prints"* leaves
  open: what to do when **two** printed things disagree, a table and a row.
  The row does. A prescriptive table — DMG2's minion damage is the worked
  case, `#1010` — does **not** license overriding a number a row printed, and
  the place for that is a **house-rule flag**, named and opt-in, never a
  silent substitution.

  Worth knowing before this reads as a loss: it is why `de36346a` moves only
  3 rows. That change put the printed table inside `Math.convert`, which is
  the opt-in scaling preset, and left declared rows alone — the small number
  is the ruling working, not the change failing.
* **A row is fully implemented before it is added, or it carries a
  marker.** `todo=` (refused in play), `dropped=` (plays, one clause
  missing), `narrative=` (finished, no combat meaning),
  `declined_clause=` (**plays, and one missing clause is a scope decision
  nobody is coming back for**), `obsolete=` (retired by a rules change),
  `defect=` (**the compendium is missing what the row would be written
  from**). Symbols only for the first four — prose is refused at import.
  The last two take plain words, because there is no symbol to wait for.
  `declined_clause=` is the odd one: symbols *and* a docstring carrying
  whose call it was and a date, because a scope decision is the one marker
  meant to outlive its symbol arriving. See the content component file.
* **If a spec is garbled, refer it up rather than guessing.** An authoring
  agent cannot read the compendium; the main session can. It answers with
  what the page says, or the row is flagged `defect=`. **On a monster, one
  defective row defects the whole stat block** — `loader.defective` derives
  it and `pick` stops offering the creature. Blank attack defences run
  5–11x the corpus rate in the magazine imports, so a garbled card is
  usually a bad import rather than a misreading. #360.
* **There are no unit tests and none should be written.** The instruments
  in `scripts/` play the real thing. Never create a test file.
* **Never loosen an instrument to make a number look better.** If a check
  goes red, either the code is wrong or the check's definition is — say
  which, with evidence.
* **Commit as `git cc`** (author `Claude (Camille)`, committer Camille), one
  `Closes #N` keyword *per issue* — `Closes #12, #13` closes only #12.
* Not committed, ever: `compendium.sqlite`, `data/`, `localization/`,
  `logs/`. `scripts/fixtures/` **is** tracked, deliberately.

## Components

Work in one. Touch another only when the seam genuinely requires it, and
say so in the commit.

| Component | Path | Is |
|---|---|---|
| ETL | `src/combat_engine/etl/` | compendium → `data/game.db`. Extraction, never rules. |
| Engine | `src/combat_engine/engine/` | the rules kernel. |
| Content | `src/combat_engine/content/` | 783 modules of hand-written rows. |
| Wire | `src/combat_engine/api/` | engine state → DTOs → the page. |
| UI | `web/` | the page. Vanilla JS, no build step. |
| AI Policy | `src/combat_engine/policy/` | what the AI chooses, not what the rules allow. |
| Chargen | `src/combat_engine/chargen/` | builds every character, and only deals them -- a human cannot drive it (#793). Persistence is `story/save.py`, which writes a party's sheets and where the campaign got to. |
| Story Engine | `src/combat_engine/story/` | the campaign runner: a module as a graph of scenes, roleplay, skill challenges, reflavouring, persistence, and the party carried between fights. `story/CLAUDE.md` governs it. |
| Database | `src/combat_engine/db.py` | where `game.db` and the localisation are, and how to read them. Below every component; imports nothing from the package. |
| Armour table | `src/combat_engine/armour.py` | the printed armour and shield numbers, read once. Below every component; imports only `db.py`. A table, not behaviour. |
| DC table | `src/combat_engine/dc.py` | what a skill check has to beat, by level and band — 90 numbers read out of `rules_dc`. Below every component; imports only `db.py`. A table, not behaviour. Was `story/dc.py` and moved when the kernel became a second reader. #949, #1001. |
| Instruments | `scripts/` | belongs to no component. |

**These seams are now a gate, not a paragraph.** `.importlinter` holds seven
contracts and `check.py`'s `seams` instrument asserts them in seconds, so
what follows is checked on every run rather than believed. Making it a gate
corrected two of the five claims it started with, which is why the prose
below reads differently from how it did:

* `etl` → `content` is **zero direct imports** (content reads the built
  database).
* `engine` → `content` is **four** sites and is a known leak:
  all in `query.py` and `cast.py`, all function-local to dodge the import
  cycle. `.importlinter` holds exactly which and `check.py --only seams`
  asserts it in 0.2s.

  **No line numbers here any more, and that is the fix rather than a
  shortcut.** This said five sites at five line numbers, every one wrong.
  They were corrected to four, with numbers, and **went stale again**:
  `query.py:675` and `cast.py:7965, 8132, 8154` are now `query.py:875` and
  `cast.py:8729, 8896, 8918`, because `cast.py` grew from 7,500 lines to
  17,672 underneath them. Resetting them a second time buys the same decay
  a third. A count and a file list decay slowly; a line number decays
  whenever anybody edits above it; the contract cannot decay at all.
* **The package imports nothing from `api/`** — `web/` reaches it over HTTP,
  which is the cleanest boundary here. This used to say *nothing* imports it
  in Python at all, and that was false: `scripts/drivers.py`
  imports `api.day` at two sites to play the day mode, which is an instrument doing its
  job rather than a breach.
* **Nothing imports `etl/` to read the database**: `game()` lives in
  `db.py`, which imports nothing from the package, so five readers reach a
  sqlite file without reaching through each other. `scripts/build.py`
  calling `build()` is the one import of ETL from outside it.
* `engine` → `chargen` is **zero**, and the sixth contract is what keeps it
  there. It was one site — `skills.py:263`, importing two armour constants —
  and this table never mentioned the relationship at all.

All six are scoped to **direct** imports, because a call site in a file is
what each claim is about.

**The transitive picture was worse, and fixing it is what `#852` came to.**
`engine/skills.py:263` imported `chargen`, a sixth relationship nothing
documented, and through it `etl.build → engine.skills → chargen → content`
made the first bullet false as a statement about the graph. The two
constants behind that import are a **printed table, not behaviour** — six
readers across four layers wanted them, four of those imports function-local
to avoid pulling in the whole of chargen — so they now live in
`src/combat_engine/armour.py`, below every component, which is the same
answer and the same reasoning as `db.py` in `#334`. The edge is **gone**
rather than allow-listed, which is why its contract carries no
`ignore_imports`.

867 files, 5,393 dependencies. #334, #852.

## Checking

```
uv run scripts/check.py           every instrument
uv run scripts/check.py --fast    skip the two that start a server
uv run scripts/check.py --all     audit every row, not only changed ones
```

**Cadence, which is the thing that was actually costing.** Wide audit sweeps
were 36% of everything this suite had ever cost, at 12x the per-catch price of
a narrow run — so the rule was *rare, not fast*. **It is now both**, measured
2026-10-22:

```
narrow check.py   ~465s -> 222s      --fast  ~342s -> 120s
the wide audit    2,592s -> 1,279s   a whole --all run, 43-54 min -> 25 min
```

Four memoisations and a parallel instrument loop, each verified by an
`audited.json` identical across the change but for its sha. So "once before
a push" below is a cheaper instruction than it was, and the per-commit run
is no longer worth routing around.

**The `--all` figure has since drifted back to 35 minutes**, measured over
three wide runs on 2026-11-02, and the audit is not what moved: it got
*faster* (1,279s to ~1,250s) while `drivers` grew to 658s and became bigger
than the other 26 instruments combined. The arithmetic is under `audit.py`
below. The cadence argument is unchanged — a 35-minute run once before a
push is still affordable — but do not quote 25 minutes.

* **`check.py` per commit.** Narrow; seconds to a couple of minutes.
* **`check.py --all` once before a push**, not once per commit, and **by
  whoever pushes** — nothing else settles it. It is the only invocation that
  clears the whole-tree debt, and `check.py` names that debt and
  **withholds "all instruments clean"** until it is paid.

  **It is also ~30 minutes, so the work that owes one gets batched.** That
  is Camille's caveat on `#1055` and it is the whole reason this line is
  not "run it when in doubt": a sweep per fix cost 102 minutes in one
  session for work that warranted a single run. Finish the batch, run the
  cheap gates, sweep once. The retirement bullet below has the sequence
  and the measurement.
* **A worktree merges on whatever looked at its rows, and `check.py` says
  which.** The rule used to be *"a worktree owes its own `--all` before it
  merges"* (#848), on the ground that the overnight schedule was installed
  against the main checkout and never swept a branch. That was true about
  the branch — and it made **105 of 106** audit runs wide, because `--all` is
  wide by definition, so the impact map saved 21 minutes against 22 hours
  spent sweeping. A selector the gate ignores is a selector nobody uses.

  It also rested on a net that was not there: it reasoned that a worktree
  merges **into master**, which the schedule swept. The schedule is retired
  and swept 7 nights in 80 before that. What survives is the *reason*, which
  never needed it — a pre-merge wide run cost 22 minutes a merge to look at
  rows the map had already looked at.

  So the gate asks the narrower question — **has anything looked at the rows
  this change can affect?** — and the last line of every run answers it:

  | what ran | verdict |
  |---|---|
  | nothing under `engine/` changed | merge; `audit --changed` covered it |
  | the map **narrowed** | merge; those rows are green — a wide sweep is still owed before the push |
  | the map narrowed to **nothing** | merge; every changed function is code no row executes, which is an answer and not a refusal |
  | the map **refused** (wide) | the wide sweep is owed first — nothing has looked at the rows |
  | `--all` already ran clean | merge |

  The refusal case is unchanged from #848 and is the one that matters: a hot
  function or a module-level edit means the map cannot say which rows are
  reachable, so nothing has. The other three are evidence.

  **Four things keep this honest rather than convenient.** `check.py` tells
  a map *refusal* apart from a map with *no opinion* — they are opposite
  answers and collapsing them was a bug in the first draft. Every wide audit
  run records **why** it was wide, so `--history` reports the split and the
  causes rather than a score.

  **A function the map has never seen no longer reads as a dead one.** This
  was the sharpest hole in the whole mechanism and it was silent:
  `selection` fails *closed* on a function absent from the map — "never
  executed by any row, so no row can depend on it" — which is sound for a
  genuinely dead function and **false for a verb written since the
  recording**. `Cast.replace_roll` was written hours after the map was
  recorded, two rows call it, and an edit inside it selected **0 rows** and
  reported clean: the newest code in the tree, audited by nothing. It now
  asks git whether the function's own lines have moved since
  `recorded_at`, and goes WIDE when they have. On `cast.py` that widens 6
  functions and leaves the other 42 absent-and-unchanged ones failing
  closed as before. An incremental recording therefore must **not** advance
  `recorded_at` — it re-measures three rows, not the corpus — and stamping
  HEAD on it put every new verb straight back into the fail-closed branch.

  **A full recording is 1.3 to 3.0 hours, not 83 minutes, and the spread
  is bimodal rather than a trend.** Eight completed pooled recordings,
  six in `logs/launchd-nightly.out` and two run by hand:

  ```
  10-25  9,487s  2.4 rows/s      10-30  4,788s  4.8 rows/s
  10-27 10,217s  2.3 rows/s      11-01  4,789s  4.8 rows/s
  11-03  9,208s  2.5 rows/s      11-05  8,555s  2.7 rows/s
  11-22  8,229s  2.9 rows/s      <- 23,892 rows, the slow cluster
  11-26 10,876s  2.2 rows/s      <- 23,898 rows, the slowest on record
  ```

  **The upper bound moved from 2.8 to 3.0 hours on the 11-26 run**, which
  is the slowest and the only one outside the range this paragraph used to
  state. Written down rather than rounded away: a session holding the tree
  still for a recording needs the worst case, and 10,876s is 3.02 hours.

  **Two things about that run are worth knowing before launching one.**

  A recording writes `logs/impact.json` only at the **end**, so an
  interrupted one costs everything and corrupts nothing -- two attempts
  were killed, one at 4,000 rows after 70 minutes, and the held map kept
  its original mtime both times. There is no resume and `--refs` cannot
  repair a void map by design, so the cost of an interruption is the whole
  run.

  And it had to be launched **detached** -- `nohup ... & disown` -- because
  two attempts under a harness-tracked background job were killed, one
  within minutes. Verify the launch by checking that *specific pid*, never
  by pattern-matching for a python that looks right: see the memory on a
  failed detach leaving the previous run alive.

  **`--core sysmon` is not a shortcut, and the `--help` text reads as if it
  were.** It says sysmon is cheaper on 3.13 and it is, but `--record`
  refuses it with its own measurement -- *"cannot record dynamic contexts
  ... recorded 278 of 400 refs when measured"* -- so the only route is the
  default core. The refusal is the instrument working; the help line is
  what cost a launch.

  Two clusters at a corpus that moves by 33 rows across the whole set, so
  this is machine load, not the corpus growing. **83 minutes is the fast
  arm** — 4,788s is 80 minutes — so the figure was never invented, it was
  the best case quoted as the expected one, and **four of six runs are
  2.4–2.8 hours**. A session that must hold the tree still for the whole
  run needs the worst case, which is why the number is a range now.

  Do not quote 1.0 rows/s either: that came from 1,800 rows at the front
  of an abandoned run, and the corpus is **sorted** with the expensive feat
  and power families first.

  **The 11-22 run measured that front, and the spread is far wider than
  "the expensive families are first" suggests.** Per 1,000-row block:

  ```
     200- 5,200   0.83-1.35 rows/s     the feat and power families
   6,200- 7,200       11.5
  14,200-15,200       30.3
  21,200-23,892        6.2-6.5
  ```

  So the instrument's own ETA, computed from the rate so far, read
  **~5 hours remaining at row 5,200** and the run finished 55 minutes
  later. It is wrong by about 4x for the whole of the first fifth, and it
  is the number a session watching the log will see. Read the block rate,
  not the ETA, and do not act on either before row ~8,000. See *"a rate
  from the front of a sorted corpus
  is not a rate"*. #1159.

  **And the map tops itself up, so nobody has to remember.** A clean
  `check.py` records the rows the commit touched — `impact.py --record
  --refs`, measured at **9s for two rows** against hours for the
  corpus — so a verb is in the map one commit after it is written. With the
  overnight recording retired this is the *only* thing that heals the map
  short of a hand-run `--record`, which is why the budget went from 40 rows
  to **250** (~0.85s a row, so ~3.5 minutes on the commit after a content
  wave). It declines out loud on a red run (a raising row records a short
  ref list), on a sampled map, on a map **void** against the current
  `game.db` — a top-up there would carry the stale key forward and make the
  void permanent — and above the budget, naming the rows so the decision is
  a human's.
* **And a worktree must not rebuild the database. ETL work happens on
  `master`, or after the branch merges.** In a worktree `data/game.db` is a
  symlink into the main checkout, and `etl.build` opens by deleting its
  output — so a rebuild here hands `master`'s *old* ETL code a database built
  by the *new* one, and the next wide sweep there then runs 21,476 rows
  against data their code does not match. `scripts/build.py` refuses outright now
  rather than relying on anyone remembering this, with `--force` for the case
  where it is genuinely wanted. #857.
* **An engine change no longer selects every row, and this is automatic.**
  `scripts/impact.py` holds a recorded map of which rows actually execute
  which engine function, and a plain `check.py` consults it with no flag:
  an edit inside one `cast.py` method audits the **58-ish rows that were
  observed to run it**, not 23,062. Measured on `Cast.crit_becomes`: 71 rows,
  0.3%, and when that method is made to raise **70 of 70 selected rows go
  red** while two equal-size control sets stay green.

  **It fails open on sixteen things and says which every time.** The list
  is in `impact.py`'s module docstring, numbered, and that is now the only
  copy — this paragraph used to hold nine of them while the code had
  sixteen, and `selection`'s own docstring held five, so a reader could
  come away with three different models of when the map is trusted. The
  shape of it: six in `check._rows_from_map` before the map is opened, five
  in `_load` about the map, five in `selection` about the change. A change
  under `etl/`, `chargen/` or to `scripts/audit.py` is among them, refused
  outright because `audit.WIDE` names those for reasons the map does not
  speak to. The content half is **unioned in**, never replaced.

  No flag, deliberately, and the asymmetry against `--calls` is the point:
  `--calls` narrows on a claim nothing checks, so it is opt-in and refuses
  loudly; the map narrows on a recorded observation, so a forgotten
  narrowing costs nothing and a flag nobody remembers costs the whole
  saving.

  **What it cannot see**: a row added or rewritten since the map was
  recorded, and a row that does not reach the changed function today but
  would after the change. **The backstop is the wide sweep before a push,
  by whoever pushes** — it used to say "the overnight sweep", and there is
  no overnight sweep. `check.py` prints the map's age, corpus and validity
  on every run so nobody has to ask. #853, #865, #866, #1194, #1195.
* **There is no overnight net. The nightly is retired.** It was already
  true that it did not pay the wide debt, and this file said for weeks that
  it did. Camille's call on `#1055`, after asking whether the schedule was
  still earning its keep:

  > *"option 2 is fine with the caveat that long-duration sweeps should be
  > done infrequently and consequently work should be batched
  > intelligently."*

  Measured over its whole life — **80 dated attempts**, 2026-10-08 to
  2026-11-09, re-counted off `logs/nightly-20*.log` for this bullet:

  ```
  completed CLEAN    7
  completed RED      9
  SKIPPED           58      "a check.py was running", "a dirty tree"
  MOVED              3      commits landed mid-sweep
  no verdict         3
  ```

  **This file used to print `0` clean, over 31 attempts, and both figures
  were wrong.** The red count matched exactly, so the table was built from
  real logs and then miscounted five clean sweeps as skips — which is worse
  than a missing number, because "zero in 24 days" is the kind of figure
  that settles an argument. Say **7 in 80** instead, and note that 58 skips
  is the real finding: the schedule can only run when nobody is working and
  the tree is clean, and this project is worked on for most of the day.

  So every session deferring wide debt to the nightly was deferring it to
  something that fired one night in ten — and the same false premise pushed
  a session the *other* way on 2026-11-01, hand-launching four `--all` runs
  (~102 minutes) because a green sweep felt necessary before closing an
  issue.

  **The honest case for retiring it was collision, not absence.** It did
  fire, and it did produce maps; what it did was collide. One 04:08 run
  duplicated a manual `check.py --all` minutes earlier, and the 1.3–2.8
  hour recording behind it would have frozen the tree for the rest of the
  night. Nothing was load-bearing: every reader in `check.py` was
  print-only, and `_sweep_owed` reads `audited.json`, not the schedule.

  **So the gate is narrow checks plus the impact map, and a wide sweep is
  owed before a push, by whoever pushes.** Nothing settles it automatically
  and nothing claims to.

  What actually bought the saving was the **map**, not the schedule —
  71 rows in 73s against 23,063 in ~1,300s, 18x, with no flag.

  **The one job it demonstrably did was re-recording the map, and that is
  now a named job rather than a schedule.** The trigger is `check.py`
  printing `impact map: VOID`; the owner is whoever rebuilt the database;
  the command is `impact.py --record`, 1.3–2.8 hours. Everything short of
  void is paid by the per-commit top-up, which records up to 250 rows.
  Against the retired schedule this trades a once-every-two-or-three-days
  recording for one triggered by the only event that invalidates a map —
  and since `#1193` keyed validity on a **content digest** rather than
  `game.db`'s mtime, an identical rebuild no longer triggers it at all.

  And the caveat is the operative half: **a long sweep is rare, so batch the
  work that owes one.** Finish the whole batch, run the cheap gates — `ruff`,
  `todo` (0.6s), `rules` (0.4s), `lint <file>`, a repo-wide grep for every
  renamed symbol, then `drivers` — and only then one sweep. A sweep used to
  *discover* breakage instead of confirm it gets paid for three times over;
  that is exactly how the 102 minutes above were spent.

  **An edit voids a running sweep as surely as a rebuild, and far more
  quietly.** This outlives the schedule, because the hazard is any long
  run and not a scheduled one. `build.py` refuses outright while a sweep is
  going; an edit is simply accepted, and `audit.py` reads source from disk
  through `inspect.getsource`, so shifting line numbers under a module
  imported earlier makes it tokenise from the wrong offset and report a
  **raise on a sound row**. The tell one session had and did not read: the
  sweep logged `symbols 466 placed` while the live count was already 468.

  So: `pgrep -f "scripts/"` before **any** tree change, not only before a
  launch. Checking before three destructive launches and then editing during
  a fourth is how that one happened.

  **A sweep on a dirty tree certifies no commit and withholds the
  baseline.** That was the schedule's commonest skip reason and it is still
  true of a hand-run sweep: commit the batch *before* launching `--all`, or
  the 35 minutes buy a verdict that names no sha. #469.

  `#853` proposed folding the recording into the sweep itself "for the
  overhead rather than a second sweep". **That premise is false**: recording
  is ~4.3x, so it is a second long job either way, and switching the gate's
  own sweep into a recording run would slow the gate and move every timing
  it reports.

  **The 80 dated logs stay in `logs/`.** They are the only record of the
  experiment and the timing table above is counted off them. What is gone:
  `scripts/nightly.sh`, `scripts/combat-engine-nightly.plist`, the launchd
  agent, `logs/NIGHTLY-FAILED`, `logs/nightly-latest.log`,
  `logs/nightly-heartbeat`, and `check.py`'s `_nightly_state`, `_stale_net`,
  `_clear_red`, `_moved`, `_skipped` and `_tree_clean`.
* **`drivers.py --tries 40` once per BATCH, not once per push**, and this is
  the one cadence rule in this file that was bought with a measurement
  rather than reasoned out. Nothing in the narrow gate set runs the rule
  suite: `ruff`, `lint <file>`, `audit <refs>`, `replay`, `leaks`,
  `symbols` and `todo` all pass while a `drivers` rule is red, and
  `drivers` is only reached by `check.py` or by naming it.

  Measured on 2026-11-22, after 18 commits of narrow gating. The suite
  **could not start at all** — one `DRIVERS` entry had absorbed 18 rules
  into its tuple, so `fn, what = DRIVERS[name]` raised, and every
  `drivers.py <name>` run passed because each rule did also get a correct
  key. When it was repaired it was red in **17 rules, 35 arms**.

  **Every one was a correct later commit invalidating an older rule's
  assertion** — a marker cleared, a mechanism moved layers, a census
  moved, an event that began announcing a case it used to swallow. Not
  one rule was wrong when written, which is exactly why no narrow gate
  could see it: each commit was individually right.

  Three of the 35 were right about something real — a tome whose printed
  pick count cannot be filled from the compendium, a gate saved only by a
  class check that happens to exclude the one row that would defeat it,
  and a party fixture stale since before the blind window. Those are the
  payoff; the other 32 were maintenance that compounded because nobody
  paid it.

  ~15 minutes at `--tries 40`, against ~35 for a wide sweep. #1465, #1466.

  And **adding a rule means running the suite, not the rule.** A new
  rule's own key passing says nothing about the registry it was added to;
  that is what the 18 commits proved. `DRIVERS` refuses a malformed entry
  at import now, naming the key, so a single-rule run catches that
  particular fault — but not the class of fault.
* **`--calls` is the per-commit evidence for a new verb**, and it is the thing
  five wide sweeps in one session were paid for instead.
  `audit.py --calls 'c.light()'` is seconds. `_changed` widens to all 21,304
  rows for **any** change under `engine/` or `etl/` — a comment included — so
  an engine change has no narrow option and `--calls` is the answer rather
  than the widen. It is evidence the verb works, never that nothing broke;
  the wide sweep before the push is what says the second thing.

  **And a genuinely new verb is now narrow without `--calls` too.** The map
  asks git whether the function existed at `recorded_at`: if it did not,
  nothing the map saw could have reached it, so the scope is the rows that
  *name* it — the same set `--calls` finds, by the same argument, reached
  automatically. An edit to an existing verb still goes WIDE, which is the
  case worth paying for. #1194.
* **After a rebuild the next run is wide, once.** `data/game.db` is git-ignored
  and every monster number is read from it, so a rebuild moves rows no path test
  can see.
* **Batch the gate, not the proof.** The expensive checks are per-*run*, not
  per-change, so N changes behind one gate cost what one change costs:

  ```
  per change     a narrow proof -- the parse-level harness (seconds) or the
                 instrument itself (<1s) -- plus a plant that goes red
  batch          every ETL change -> ONE rebuild
  after rebuild  diff EVERY spec table, four leak gates, ONE wide sweep
  the sweep      `audit.py --since`, NOT a plain run -- see below
  separately     baseline writes, their own commit, per-field diff read
  ```

  **"EVERY", and do not trust any count written here — including this
  one.** This said *"ALL ELEVEN spec tables"*, was corrected to **15**,
  and the schema answers **16**: `companion_power` (70 rows) landed and
  the list was not updated. So the paragraph telling you a number grows
  stale has now gone stale twice, which is the argument rather than an
  embarrassment — a reader diffing 15 would miss one exactly as a reader
  diffing 11 missed four.

  Ask the schema, which is one query and cannot decay:

  ```
  uv run python -c "from combat_engine.db import game; c=game(); \
    print(sorted(t for (t,) in c.execute(\
      \"SELECT name FROM sqlite_master WHERE type='table'\") \
      if {'ref','spec'} <= {r[1] for r in c.execute(f'PRAGMA table_info({t})')}))"
  ```

  The names are deliberately not listed any more. #1048.

  **A committed batch empties `--changed`, so a plain `check.py` audits
  nothing and says so.** Found immediately, on the first batch run this way:
  committing the work before the gate — which is right, a merge has to be
  committed — left a clean tree, so `_changed` selected **zero rows** and
  `check.py` reported `audit checked NOTHING -- a skip, not a pass` under 26
  green instruments. Only `#466`'s third exit code tells those apart; a
  reader going by the headline would have taken an unaudited engine change
  for a verified one. `--since` measures from the last *completed* full
  sweep and is the invocation a batch wants.

  **The narrow proof is what makes batching safe, and without it batching is
  how a regression hides.** A rebuild diff over five parser changes cannot
  attribute anything: `#1027` shipped a fix verified against **one spec table
  of eleven**, reported "41 specs changed" where all eleven gave **46**, and
  the five it missed held a regression that split a printed name in two. That
  cost a second rebuild, which is exactly what batching is supposed to avoid.

  **The harness is cheap and is the technique to reach for.** `etl/` is
  reproducible without a rebuild: `_creature_names(rows, names)` then
  `monster.parse(id, txt, src, others)` reproduced that bug and proved its
  fix in **3 seconds**, and `_cross_reference_rest(con, names)` over a
  **copy** of `game.db` did the same for the pass that caused it.

  Baselines stay a separate commit because a batch moving `audited.json`,
  `keywords.json` and `ingest.json` at once cannot say which change shrank
  which — read the per-field diff, never the headline.

  **What `audited.json` actually holds**, because it is asked about and the
  answer decides how a diff on it is read. The *shape* is a `sha`, six
  counters (`refs`, `fired`, `silent`, `never`, `known_quiet`, `raises`)
  and **four per-ref lists** — `silent_refs`, `never_refs`,
  `refused_refs`, `known_quiet_refs`. `raises` is the one number treated
  as inviolable. Note `refused_refs` has no counter beside it, so its
  figure is only readable from the list.

  **The numbers are deliberately not written down here any more, and that
  is this file's own lesson applied to itself.** It carried `never` 841
  and the baseline held **991** — so a session that recovered 121 rows
  and brought it to 870 would have compared 870 against 841 and concluded
  the sweep had made things *worse*. That very nearly happened on
  2026-11-16. A count in this file decays on every sweep, which is more
  often than any line number, and the figure is one command:

  ```
  uv run python -c "import json;d=json.load(open('scripts/fixtures/audited.json'));print({k:(len(v) if isinstance(v,list) else v) for k,v in d.items()})"
  ```

  The per-ref lists are the whole point, and they are *stricter* than the
  counters beside them. A silent row **not** on the list is red; a listed
  row that **works** is also red. So the gate names what moved in both
  directions, where a count cannot tell ten rows healing from ten rows
  breaking — which is exactly the hole `scripts/CLAUDE.md` describes a
  count-against-zero leaving. Working as designed; it is listed here
  because the design is not guessable from the file.
* **What a change costs to gate, by where it lands.** Not every component is
  wide, and the file never said which: `audit.WIDE` names five paths and
  nothing else.

  | a change under | what it costs to gate |
  |---|---|
  | `engine/` | WIDE, and the impact map can narrow it |
  | `etl/` | WIDE **plus** a rebuild |
  | `chargen/`, `story/` | WIDE |
  | `scripts/audit.py` | WIDE |
  | `policy/` | **no audit at all** — `replay` and `fight` are the cover |
  | `scripts/` (anything else) | narrow: run that instrument, plant it |
  | `content/` | narrow, by file |
  | a `CLAUDE.md` **anywhere**, including inside a WIDE component | narrow |

  **That last row is new and it used to be false.** Both of `WIDE`'s tests
  were a bare `startswith`, so editing `src/combat_engine/story/CLAUDE.md`
  selected all 21,495 rows — a 25-minute sweep to write down a rule. The
  tax fell on documenting exactly the four components whose rules most need
  documenting, which is why it is worth a line here. `audit._is_wide`
  excludes `.md` now: a `.md`-only change reports `scope: 0 of 23061` in
  **2 seconds**, and says `SKIPPED` rather than claiming green.

  It excludes `.md` and not "everything that is not `.py`", deliberately:
  the whole non-Python surface under those four paths is three `CLAUDE.md`
  files, so a data file added under `etl/` later still widens. #1026.

  `policy/` costing nothing is deliberate and `WIDE`'s own note says so: a
  policy change decides what the AI *chooses* among options the rules already
  allow, so it cannot break a row. Costs only — no counts and no running
  order here, because a schedule in a rules file is what rots. This file has
  watched it happen to the seam line numbers twice, to the row count above,
  and to the retired nightly's stated hour three times.
* **`--only <name>`** while iterating on one instrument's finding.
* **`--only scorecard` on a `policy/` change**, with `scorecard.py --save` when
  the change *is* the improvement. It is paused out of the default run: 2 red
  runs in 108 is not a gate, it is a measurement.

`audit.py` is the expensive one: **about 21 minutes for all 23,059 rows** —
1,217s, 1,266s and 1,281s on three runs measured 2026-11-02. That cost has
been measured and **cannot be tuned away** — see `_changed`'s docstring
before trying.

**It is no longer the only expensive one, and that is the correction worth
reading.** `drivers` is the second wall, and **658s is stale by a third** —
the figure below is what `logs/instruments.jsonl` records, which is the
ledger `check.py --history` reads and the only count here nobody has to
re-measure by hand:

```
audit, wide           median 1,488s over 431 runs
drivers, in a sweep   median   969s over the last 12 before 2026-11-21
drivers, wide         median 1,053s over 70 runs
browser (solo)                ~170s
a whole `--all`               35-50 min
```

Do not quote 658s. It was measured when the suite held 474 rules; it holds
**760** now, and the ledger's own spread on `drivers` is 908-1,245s across
twelve consecutive runs — so a single reading of it means little and the
median is the number to plan against.

The lanes buy little because `audit` is solo and `drivers` dominates
everything left to parallelise. `drivers` does cost about the same
standalone as inside the suite, which is its own cost rather than
contention; `#1066` was filed on the opposite premise and the measurement
refuted it.

**And one tempting inference is NOT supported, measured 2026-11-21.**
`f7af0896` removed a leftover debug harness that had been running four
rules a second time on every invocation, and it was reasonable to expect
that to show up here. It does not: the two runs after the fix are 921.11s
and 921.12s against a pre-fix median of 969s and a pre-fix **minimum of
908s**, so the post-fix figures sit inside the old spread and n=2 cannot
separate them from noise. The four duplicated rules were cheap ones. What
that commit really bought is the CLI — see `scripts/CLAUDE.md`.

**`drivers` is now measured per rule, and the measurement refuted the plan
that asked for it.** `drivers.py` prints every rule's seconds and the
slowest twelve on every run, which nothing did before — everything known
about where its time went was inference from this paragraph. Measured over
all 474 rules:

```
trap_budget            17.1%     dm_phases          6.8%
reroll_after           11.4%     fight_aftermath    6.8%
skill_cap              10.0%     treasure           5.7%
                                 the slowest twelve  68%
```

The plan behind this change targeted `reroll_after`, on a **static count**
of board builds that made it 45% of the suite — 1,504 of 3,334, because
`gain()` and `ever_moved()` each play 250 boards and are each called three
times. It is **11.4%**, and the biggest rule is one the count never
mentioned. A board build is not a unit of time: different boards cost
differently, and counting constructor calls priced them as equal. Reach for
`--tries` and the slowest-twelve line, not for a static count.

`--tries N` is the knob: `reroll_after` is **43.9s at the default 250 and
8.3s at 40**, a 5.3x cut with all 15 assertions holding at both. It is a
loosening, so it carries the plant — forcing `p16373`'s arcane gate True
reds the negative control at **both** sizes (193 of 250, 31 of 40) — and
every message that quotes a sample size reads `SAMPLE` rather than the
literal, because five of them said "over 250 boards" as text and would have
printed a number the run did not measure.

Default 250 before a push, `--tries 40` per commit. The next rule worth
cutting is `trap_budget`, and it has not been looked at. `#1196`.

**What the per-commit cadence actually costs, measured 2026-11-22 at
`--tries 40` over 866 rules: 1,174s.** Quoted separately rather than
folded into the table above, because the two are not comparable — that
table is at the default 250 and `--tries` is the one knob known to move
a single rule by 5.3x, so overwriting it with a 40-run would be the
error this whole section is about. The 866 is worth knowing on its own:
the table's `474` was correct when written and the suite has grown by
83% since, so **do not read a percentage off it as a current share**.

And the ranking has moved, which is the reason to re-measure rather
than to reason from the table. At 40 the slowest twelve are 47% of the
run (against 68% at 250) and `fight_aftermath` leads at 11.9% — it is
joint-fourth at 6.8% above. `trap_budget` is second at 9.3%, so the
"next rule worth cutting" line still points at a real cost; it is no
longer pointing at the biggest one.

This said *"ten minutes for all 12,197 rows"*, which was wrong on both
numbers and in the direction that matters: a reader pricing an engine change
off 12,197 rows and ten minutes is pricing **half the corpus at 40% of the
clock**, and will reach for a wide run far too casually. `engine/CLAUDE.md`
has carried the corrected figures for a while and this file contradicted it.
Count it off `dsl.REGISTRY`, which is what `audit.py` walks.

Use the narrow forms:

```
uv run scripts/audit.py --changed          rows in changed files
uv run scripts/audit.py --calls 'c.foo()'  rows naming a verb
uv run scripts/audit.py --verdicts         is the verdict itself honest
uv run scripts/audit.py --sample 300       a direction, cheaply
```

**Who you are changes two rules.** The main session lints the whole tree
(`ruff check .`) and commits. A parallel content agent lints **only its own
file** and never touches git — a tree-wide `--fix` has destroyed another
agent's work. The wider division those two rules are an instance of is
below.

## Who runs the gates

Camille, after watching a separate Story session close issues quickly but
hit friction landing the work, 2026-10-31: *"I was wondering if it makes
more sense to use you here as a controller, and have you delegate tasks to
agents, and then only you decide when to sweep, check, audit, push."*

Yes — and the friction was never the push. It is **shared mutable state with
no single owner**. One checkout, one `game.db`, one impact map, one set of
baselines, two writers — and, until it was retired, one overnight schedule
colliding with all of them. What that cost in a single day:

* `#1028` was fixed **twice**, independently, from different sides
  (`968a6c90` and `f17c46cd`) — and the second had to be reverted at the
  merge.
* `Scene.room`'s bad type was fixed at the cause on one side (`c4db47d0`)
  while the other **suppressed** it; the suppression commit was superseded
  the moment the two met.
* A rebuild here truncated the other session's `game.db` mid-read.
* A sweep was voided by an edit landing under it.
* `origin/master` and local master diverged **34 / 9** with nobody owning
  the merge.

### One owner for anything shared or destructive

**Rebuild, wide sweep, impact-map record, baseline writes, merge, push.**
No exceptions — that list is exactly what collided above. Everything on it
either rewrites a file every other process reads, or claims a lock, or
decides what the tree *is*.

### Delegate what can be verified narrowly

The boundary is not seniority, it is **whether the work can be checked
without the shared suite**:

* **Content rows: delegate.** They partition by file and verify with
  `lint.py <file>` and `audit.py <refs>`, which is already the rule above
  and already works. It is also where the token spend is, so it is where
  parallelism pays.
* **Engine, ETL and instruments: do not.** Their verification is *global* —
  see the per-component gate table in **Checking** — so handing one out buys
  no parallelism and costs a collision. They **batch** instead, which gets
  the same saving: the gate is per-run, not per-change.

### Branch per session; the controller owns master

The infrastructure already assumes this — worktrees exist and
`scripts/build.py` refuses to rebuild from one (`#857`). The only missing
piece was that **merging had no owner**, which is how a branch tip became
`origin/master` while local master carried 34 unmerged commits.

### A controller that also authors must gate itself

The failure above was not carelessness about the rule; it was a session that
checked `pgrep -f "scripts/"` before three destructive **launches** and then
edited during a fourth, having reasoned from a stale stamp that the overnight
sweep had already run. An edit is as destructive to a running sweep as a
rebuild and much quieter — see the retirement bullet in **Checking**. The
schedule is gone, which removes the stale stamp but not the hazard: a
hand-launched 35-minute sweep is just as voidable.

So the check belongs before **any** tree change, not before launches.
