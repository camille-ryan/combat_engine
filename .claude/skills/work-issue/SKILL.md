---
name: work-issue
description: Implement one GitHub issue end to end
background: false
arguments: [issue]
---
Work GitHub issue #$issue.

!`gh issue view $issue --json body,comments --jq '.body, (.comments[] | "=== COMMENT ===", .body)'`

**Read every comment above before starting.** In this repo the body goes stale and
the comments are the current state — #217's last comment reverses its own verdict.
If nothing printed, run it again as `gh issue view $issue --comments`.

1. Read the `CLAUDE.md` for the component you are working in, and `docs/AUTHORING.md`
   before writing any content row.
2. Implement it. Commit to master with `git cc` (author `Claude (Camille)`), one
   `Closes #N` per issue. No branch, no PR — that is not how this repo records work.
   If `git cc` is missing it is an untracked alias; use
   `git -c author.name='Claude (Camille)' -c author.email='rdbrady@gmail.com' commit`.
3. **Never write a test.** There are none and none should be written. Verify with
   `uv run scripts/check.py --fast`, or narrowly: `uv run scripts/audit.py <refs>`,
   `uv run scripts/lint.py`, `uv run scripts/show.py <ref>`.
4. **Never put a printed name in a tracked file** — not a comment, docstring,
   variable, commit message or issue. Refs only. Search the web for a *mechanic* you
   do not understand, never for a name.
5. A row is fully implemented before it is added, or it carries one marker naming
   one gap: `todo=` refused in play, `dropped=` plays with one clause missing,
   `narrative=("skill:x",)`, `obsolete=`.
6. If a design question blocks you, label the issue `needs-decision`, comment the
   question with the cost of each answer measured rather than guessed, and stop.
7. Re-read the comments before committing, in case Camille has answered.
8. Close with the measurement: what landed, what moved, how it was verified, and
   what you did **not** do. "Done" is worth nothing to the next reader.
