# How the agents work

[Back to the README](../../README.md)

Claude, an AI model, writes nearly all of the code here through Claude Code. A person sets the goals, makes the judgement calls and decides what gets published. The interesting part is what it takes to keep that reliable over thousands of commits.

## The numbers

Measured over the first 72 days, 2026-09-24 to 2026-12-04:

| | |
|---|---|
| Issues filed | 1,746 |
| Issues closed | 1,686 (97%) |
| Middle time from filed to closed | 18 hours |
| Issues that never needed a human decision | 90% |
| Commits written by Claude | 99.6% |

## How work moves

1. **Every problem becomes an issue** when it's found. The issue tracker is the project's memory, because an agent forgets everything between sessions.
2. **An agent picks one up**, reads the whole thread and measures the problem again. Old numbers go stale.
3. **It makes the change and proves it.** For important checks, that means breaking the code on purpose to show the check notices.
4. **If a person has to decide, the issue gets a `question` tag** and a plain explanation with options and a recommendation.
5. **It closes with a measurement:** what changed, how it was checked, and what was *not* done.

## Several agents at once

Up to four sessions work side by side: one each for the story, the web app and the combat AI, and a **control** session that writes no features.

- Each has its own copy of the code (a git worktree) and its own area.
- Only control merges, and it reads every change first.
- They message each other before touching shared files or starting a heavy job. A message from another agent is information, never permission.
- Control also books the two computers, so a language model and a long check don't fight over memory.

This setup came from real accidents. In one day, two agents fixed the same bug twice, and one rebuilt the database while the other was reading it.

## Rules an agent can follow

- **`CLAUDE.md` files** hold the rules, one per component. The reasons live in a separate `NOTES.md`, so agents don't load them every time.
- **Skills** are longer how-to guides, loaded only when needed. One covers measuring a model, another proving that a check works.
- **A check covers the rule files too.** It fails if one grows too long, repeats a rule or gives a command that doesn't run.

## What we learned

- **A written rule isn't enough.** If a rule matters, a program has to check it.
- **An agent shouldn't grade its own work.** It tends to test what it built, not what was asked. So the claim is written before the code, and a second agent tries to break the check.
- **Confident and wrong looks the same as confident and right.** Numbers get checked a second way before anyone relies on them.
- **Quote people exactly.** A summary of a decision once got passed along as the decision itself, and the real answer was the opposite. Now decisions are recorded word for word.

**Where to look:** [`CLAUDE.md`](../../CLAUDE.md), [`.claude/skills/`](../../.claude/skills), [`scripts/worktree.py`](../../scripts/worktree.py)
