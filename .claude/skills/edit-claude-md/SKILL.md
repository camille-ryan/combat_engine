---
name: edit-claude-md
description: Write or edit a CLAUDE.md in this repo — rules only, terse, with the reasoning in a sibling NOTES.md. Use before adding anything to any CLAUDE.md.
---

A `CLAUDE.md` is **operative rules and nothing else**. It is loaded into
context on every task that touches the component it governs, so every line
is a tax on all of them.

**Read this before adding anything to one**, not only before a rewrite.
These files got to 6,433 lines because each addition was individually
reasonable: 187 commits across the four largest, and **zero net-negative** —
not one line ever removed on balance.

## The one test

> Could a session **disobey** this sentence?

Yes → it is a rule. Keep it.
No → it is reasoning. It goes in the sibling `NOTES.md`.

Applied to real lines from this tree:

| | |
|---|---|
| *"Do not widen `BAND` to match the printed window."* | rule — keep |
| *"`BAND = 3` either way, where the book gives -3 to +4"* | rule, with the fact that makes it checkable — keep |
| *"Camille's ruling on #966: «I think what I want here is to stay in the +3/-3 band»"* | keep the quote **only** where it is the authority for a rule nobody would otherwise believe |
| *"Also measured on the issue: `easy` and `hard` both land inside the printed ranges"* | reasoning — `NOTES.md` |
| *"This paragraph used to say the band was 4"* | **never** — see below |

## Four things that must not go in

1. **A narrative about this file's own past text.** *"This paragraph used to
   say…"*, *"This said six"*, *"which is the joke told on itself"*,
   *"it had gone stale again"*. This is reasoning *about the document* — one
   layer further out than a worked example, and the rule always survives
   without it. Camille, on finding one added in the very commit that was
   removing them:

   > *"this paragraph used to say" etc. Isn't this the same kind of
   > reasoning cruft that we already had?*

   `scripts/docs.py` gates this per line against
   `scripts/fixtures/docs.json`. If you remove one, re-record in the same
   commit.

2. **A number that decays.** A corpus count, a file count, a wall-clock, a
   line number, a percentage. Write the **command** instead — the root file
   already does this well:

   ```
   Ask the schema, which is one query and cannot decay:
   uv run python -c "..."
   ```

   Measured cost of getting this wrong: `cast.py` is **32,116** lines and
   three files said 12,017 or 17,672; the content module count had four
   different values; the corpus row count had eight across three files. A
   reader pricing an engine change off the wrong one plans against half the
   real corpus.

   A **constant** is fine (`BAND = 3`, `CLOSE = 3`) — it is checkable in one
   grep and a driver usually pins it. A *measurement* is not.

3. **A line number.** They decay whenever anybody edits above them. Name the
   symbol; `grep` finds it. The root file reset its seam line numbers twice
   before giving up and pointing at `.importlinter`.

4. **A rule that lives somewhere else.** One home per rule, and the others
   point at it. The name rule was stated in **five** files with five scopes;
   the marker set in four with four different lists, one of them omitting
   `declined=` entirely. A rule stated twice is a rule that will disagree
   with itself.

## What a kept rule looks like

**Bold lead, then the shortest thing that makes it obeyable.** One to four
lines. The lead is what a skimming reader acts on.

```markdown
* **A clamp is printed.** When the budget cuts a module's stated count it
  goes in `Step.notes` and the CLI prints it. A silent cap reads as
  "covered everything" when it did not.
```

That second sentence stays because it tells you *why the rule is not
optional*, in one line. This does not:

```markdown
  ...and the reason that bug lived for a month is that this one was not
  printed. #923 survived three sessions before anybody noticed, and the
  measurement that found it was...
```

**Keep a verbatim ruling where it is the authority.** This repo cannot tell
Camille's words from a paraphrase anywhere but git, and a paraphrase has
already steered a design wrongly (#877). A blockquote with a date is a rule's
credential, not reasoning — keep it, and keep it short.

## Where the reasoning goes

A sibling `NOTES.md`, which is **not auto-loaded**. Nothing is deleted:
several rules in this tree exist *because* a short version got misread, so
the worked examples are load-bearing — once, for the reader who doubts a
rule. They just stop being paid for on every task.

`CLAUDE.md` ends with a pointer; `docs.py` asserts it exists:

```markdown
**`NOTES.md` holds why each rule above is a rule and what it cost to
learn.** Read it when a rule here looks wrong, arbitrary, or more cautious
than it needs to be — not before.
```

## The method

**For a file whose reasoning sits in a tail** (the findings-log shape): move
lines N..end verbatim into `NOTES.md`, then write the rules back into
`CLAUDE.md`.

**For a file with reasoning interleaved throughout** — which is most of
them: put the **whole original file** into `NOTES.md` verbatim under a
header naming the sha, then write `CLAUDE.md` fresh. Lossless by
construction, and it is the only honest option when a single bullet states a
rule and its measurement in the same sentence.

### Prove it lossless, every time

The one failure mode no instrument here can catch is **silently dropping a
rule**. So:

```bash
cp <file> /tmp/orig.md                      # before touching anything
# ... do the split ...
diff /tmp/orig.md <reconstruction>          # expect ONLY deliberate hunks
```

Account for every hunk out loud in the commit. On the `story/` pilot that
came to exactly five, each a named repair.

### Then

```bash
uv run scripts/docs.py                 # lower the budget to the new size
uv run scripts/docs.py --record        # only if you removed a baselined line
uv run scripts/leaks.py                # the moved prose is still gated
uv run scripts/lint.py                 # "All checks passed!" — not "no fixes available"
```

**Lowering a budget follows a trim and never the reverse.** Raising one to
make a red run green is the loosening `scripts/CLAUDE.md` forbids outright.

**A `.md`-only change is narrow.** `audit.WIDE` excludes `.md` even inside a
WIDE component, so it costs about two seconds and no wide sweep — do not
reach for `--all`.

## Target

Under its `docs.BUDGETS` entry, and **as far under as the rules allow** —
not to a round number. On the `story/` pilot 3,249 lines went to 487; the
projection was 250–350 and the overshoot was real rules, which is the right
way to miss. Cutting a rule to hit a figure is the one outcome worse than a
long file.
