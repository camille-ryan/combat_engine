# Combat AI

[Back to the README](../../README.md)

This part decides what each creature does on its turn. It plays the monsters, and any hero without a human player.

## The problem

A turn in this game is a big decision. In one measured fight there were 106 choices to make, and half of them had 156 or more legal options, mostly squares to walk to. Chess has around 35 legal moves in a typical position.

## How it works today

The rules engine lists every legal option, so the AI can't cheat. The AI scores each one and picks the best. A score mixes two kinds of number:

- **Measured:** how much danger this removes, how much healing it gives, how exposed it leaves you.
- **Hand-set:** about 50 weights that a person picked, such as how much to prefer moving over waiting.

Cutting pointless squares early took one fight from 15,760 scored options down to 2,623.

## How we know if it improved

Win rate turned out to be a poor measure. Both sides use the same AI, so an improvement helps both and mostly cancels out. An early result looked very strong and **did not repeat** on new fights. After correcting for running several comparisons, no win-rate gain was left, and the notes say so.

So a scorecard counts specific mistakes for each side, such as giving away a free attack or wasting a turn. Those numbers rest on thousands of events, not a few wins. After one round of fixes, free attacks given away at level 5 fell by 43%.

AI agents also read fight logs and point out bad moves. Those are treated as guesses until they are measured.

## What comes next

**Goal:** monsters should use up as much of the heroes' strength as they can. Heroes should win while spending as little as possible.

| Step | What | Status |
|---|---|---|
| 1 | Fix two movement rules that change where everyone can go | In progress |
| 2 | Learn better values for the hand-set numbers through self-play, using CMA-ES, a standard search method | Approved |
| 3 | Reinforcement learning with a small neural network, compared with step 2 on fights neither has seen | Planned |
| 4 | Personalities: a mindless monster attacks whatever is nearest and never plans ahead, and a careful one protects itself | Planned |

Step 2 comes first because it is cheap, easy to understand, and gives reinforcement learning something fair to beat. **No training has been run yet.**

**Where to look:** [`policy/`](../../src/combat_engine/policy), [`scorecard.py`](../../scripts/scorecard.py), issues [#314](https://github.com/camille-ryan/combat_engine/issues/314), [#1882](https://github.com/camille-ryan/combat_engine/issues/1882) and [#1883](https://github.com/camille-ryan/combat_engine/issues/1883)
