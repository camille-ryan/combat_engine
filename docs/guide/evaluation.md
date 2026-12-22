# Checking the work

[Back to the README](../../README.md)

When AI agents write the code, checking it becomes the main engineering problem. This project uses no unit tests, on purpose. Its worst bugs pass them: each piece looks right by itself, and does nothing in a real game. So every check runs the real thing and reports what it saw.

## The main checks

| Check | What it asks |
|---|---|
| **Audit** | Play every card on a real board. Did anything happen? |
| **Rules** | Set up a board for one printed rule. Does the engine follow it? There are over 1,100 of these. |
| **Replay** | Do recorded fights still play out exactly the same? |
| **Whole adventure** | Does a story run from start to finish? |
| **Leaks** | Did any protected name get into the code? |
| **Boundaries** | Did one component reach into another where it shouldn't? |
| **Browser** | Does the real page work in a real browser? |

In the last full audit, 21,226 of 22,339 entries visibly did something and none crashed. The rest are on lists of known quiet entries. A new quiet entry fails the check, and so does a listed one that starts working.

## Proving a check works

A check that can't fail is worse than none. So important ones are tested by **breaking the code on purpose** to see if they notice. A second agent, one that didn't write the check, tries to find a break it misses.

That is humbling. Asked to sneak bad storytelling past one set of measures, an agent succeeded 26 times out of 27. Those measures are now described as "a hit is real, a zero means nothing was caught".

## Making it fast enough

A full audit takes over 20 minutes, which is too slow for every commit. So a tool records which cards run which parts of the engine, and a small change then re-checks only the cards it can affect. If the tool isn't sure, it checks everything.

Every check also logs how long it took and whether it found anything. That shows which ones earn their time.

**Where to look:** [`check.py`](../../scripts/check.py) runs everything, [`audit.py`](../../scripts/audit.py), [`drivers.py`](../../scripts/drivers.py), [`impact.py`](../../scripts/impact.py)
