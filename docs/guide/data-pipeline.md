# Data pipeline

[Back to the README](../../README.md)

The rules start out in a database made for people to read: 121 tables, with much of the meaning buried in web page text. The pipeline turns that into typed data the engine can use.

## What comes out

| | rows |
|---|---|
| Monster abilities | 13,757 |
| Hero powers | 4,401 |
| Feats (small permanent upgrades) | 3,501 |
| Monsters | 3,142 |
| Items | 2,149 |

It also makes a separate private file that holds every name and description.

## Keeping names out

The mechanics of a game can generally be reused. The publisher's text can't. So the pipeline swaps every printed name for an ID number, such as `p10469`, and the code only ever uses the ID.

That is harder than find-and-replace. Many names are ordinary words that also appear in the rules, and swapping those would ruin the sentence. Several checks look for names that slipped through. They aren't perfect: a name made of two ordinary words can still get past them.

## Keeping it correct

The dangerous failure is quiet: a parsing change that drops or alters a few rows out of thousands, with no error.

- **Lost rows:** a check compares the source with the result and fails if a row disappears.
- **Second opinion:** where the source also states a value directly, the parsed value has to match or the difference has to be explained.
- **What moved:** after a rebuild, a tool lists exactly which rows changed. One small change needed checking on a single row, which took 2.5 seconds instead of a sweep of more than 20 minutes.
- **One direction only:** the pipeline knows nothing about the rules engine, and an automatic check enforces that.

**Where to look:** [`etl/`](../../src/combat_engine/etl), [`leaks.py`](../../scripts/leaks.py), [`moved.py`](../../scripts/moved.py)
