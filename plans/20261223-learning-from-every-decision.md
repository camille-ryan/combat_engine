# An AI that learns from every decision

Status: a plan for Camille to choose from. Nothing is built. Issue #1883; the
measurements are on #314.

## The choice

| | what | desktop time | what it could gain |
|---|---|---|---|
| **A** (my pick) | learn from every decision, in small steps with stops | about 3.5 hours for step 1, with stops after 45 minutes and 2 hours, about 30 for the rest | unknown; step 1 finds out cheaply |
| **B** | tune all 53 settings by whole days, with the tool we have | about 3 days for one side | from slightly worse than today to much better |
| **C** | tune only the 6 settings that matter most | about 17 hours for one side | probably less than B |

**Why A first:** a day of play gives B one number. The same day holds about 290
decisions, about 180 of them the heroes'. If A can tell which ones helped, it
gets far more from each day. Whether it can is what step 1 tests. Step 1 also
shows which settings matter, which C needs.

Times assume 10 jobs at the measured 4.5 seconds a day of play. Nothing in A has
been timed.

## 1. What it learns from, and what it is rewarded for

**What it sees.** Today the AI scores every legal option from about 50
measurements and takes the best. A keeps that. While training, it sometimes
picks a close second instead, so it can find out what would have happened.

**The reward** is the score we already use: surges, damage left at the end of
the day, daily powers, action points and deaths. A lost day costs the full price.
Each decision is judged by what the party spent **after** it, up to the end of
the day.

* **Heroes** are rewarded for a smaller bill, so they win while spending less.
* **Monsters** are rewarded for a bigger one, so they drain more.

That is Camille's meaning of better:

> *"I'm treating "plays better" as "most effectively depletes party resources"
> for the monsters, and "wins combats with minimal resource usage" for players"*

**Giving up must not pay.** A lost day costs more than the dearest win, so it
should not. We still check it: days cleared are reported beside every score.

One side learns at a time, against today's AI.

## 2. The smallest first step

**Can it find a fault we planted?** We have an AI that cares half as much about
what its attacks do (`hp_swing` at half). We know what is wrong with it, and that
it costs 0.06 more. So start there and see if it finds its way back.

No neural network yet: it learns the same 53 settings, but from every decision.

| | what | days | time |
|---|---|---|---|
| 1 | two amounts of "sometimes pick a close second"; keep the larger one that costs under 0.05 extra | 600 | 45 min |
| 2 | the heroes play from the planted fault, and it works out which way to move each setting | 900 | 70 min |
| 3 | make that move, then play it against the faulty AI on the same seeds | 1,200 | 90 min |

**Stop after part 1** if both amounts cost 0.05 or more.

**Stop after part 2** unless both are true:
* it says to raise `hp_swing`, by at least twice its own margin of error, worked
  out day by day. Luck does that about 1 time in 40.
* two halves of the days agree on the direction better than 95 in 100 shuffled
  copies do.

**Stop after part 3** unless the moved AI is cheaper, with the whole 95% range on
the right side of zero. 600 pairs would catch a full recovery about 19 times in 20.

Passing shows the method works on a fault we planted. It does not show that
today's AI can be beaten.

## Step 2, only if step 1 passes

A small neural network adds a correction to today's score. The correction starts
at zero, so it starts out playing exactly like today's AI.

* 10 rounds of 600 days is about 7.5 hours a run. Two runs a side, because one
  run can be lucky. Both sides: about 30 hours.
* That is about a million hero decisions a run. It may not be enough: the Stable
  Baselines3 guide says these methods can need "millions of interactions". [3]
* The network will slow play down. By how much is not measured, so time one
  round first.
* **Stop a run after 5 rounds** if it is not ahead of today's AI on 300 ordinary
  days. **Do not go to the final test** unless it is clearly ahead on 600.

## 3. The fair test at the end

Held-back seeds 7001 to 7200, played once, against today's AI, on the chosen days
at levels 1, 5 and 10. That is 600 pairs of days for each side that learned.

* **200 seeds are enough for all levels together.** 600 pairs see a gap of about
  0.045, 4 times in 5. The slightly worse AI was 0.058 away.
* **They are too few for one level alone.** 200 pairs only see about 0.08, so
  results by level are reported and not claimed.
* **Two sides are two tests**, so each must pass a stricter mark (Holm). That
  raises 0.045 to about 0.05.
* If a real gain is smaller than that, this test will probably miss it.
* It also reports days cleared, and any day that hit the round limit.
* Today's AI, new heroes and new monsters: 1,800 days, about 2 hours 15 minutes.

**One party only.** Every game here has the same four heroes: a fighter, a cleric,
a rogue and a wizard. So what it learns, and this test, only speak for that party.
**Before step 2's result goes into the game**, play it against today's AI with
other parties, on ordinary seeds. If it is clearly worse with any of them, it does
not go in. Which parties, and how many days, is set before that check runs. This
is not part of step 1, and its time is not in the table at the top.

## 4. Mindless monsters

They never plan ahead in training either:

* **They learn nothing.** Judging a choice by what happens later is planning
  ahead, so their decisions are left out of what the AI learns from.
* **They keep today's rule and today's numbers.** Today every creature shares one
  table of settings, so training would change mindless monsters too. They need
  their own fixed copy, which is its own piece of work: #1924. **B and C need it as
  well.** Step 1 does not, because only the heroes learn there.
* **Two checks.** Training stops if a mindless decision gets into its data. The
  `mindless` driver rule runs on the trained AI. I will break both on purpose to
  see that they catch it.

## 5. Libraries

| for | use | what the docs say |
|---|---|---|
| step 1's sums | NumPy, already installed | |
| guessing the rest of the day's bill, to cancel luck | scikit-learn `RidgeCV` | "Ridge regression with built-in cross-validation" [1] |
| keeping one day's decisions together when checking that guess | scikit-learn `GroupKFold` | "non-overlapping groups" [2] |
| step 2's network, on the CPU | PyTorch `Categorical` | takes "probs or logits", and "we only need `sample()` and `log_prob()`" [4] |
| B and C | `cma`, already installed | |

* **Judging a choice only by what comes after it** is standard: "actions are only
  reinforced based on rewards obtained after they are taken". Subtracting a guess
  of the rest has "the desirable effect of reducing variance". [5]
* **Step 2 limits how far each round can move**, as PPO does, to avoid
  "performance collapse". [6]

**Why not a ready-made trainer?** `MaskablePPO` is the closest. It takes a few
kinds of fixed action list [7], and the basic one is "finitely many elements" [8].
Our list is different every turn, usually 150 to 210 options before the
pointless squares are dropped, each with its own measurements. It could be forced to fit, but that is more code to get wrong.

**The weak spot:** so step 2 needs a training loop of our own, and mistakes there
are quiet. That is why step 1 comes first: it is plain sums with a known answer.
Nothing here needs custom graphics-card code. If step 2 fights us, the plainer
choice is to stay with step 1's method on today's 53 settings.

scikit-learn and PyTorch would be new optional installs, used only for training.
If the network ships in the game, it needs a way to run without PyTorch, or the
game needs PyTorch. Decide that after step 2 works.

## 6. Options B and C

**B: tune all 53.** 60 versions of 30 days is about 2.3 hours a round; 30 rounds
is about 3 days, for one side. In a simulation with our measured luck, it ended
anywhere from slightly worse than today to much better. No version we have tried
is shown to beat today's AI, but we have only tried random nudges.

**C: tune 6.** 9 versions of 100 days is about 70 minutes a round; 15 rounds is
about 17 hours. In the same kind of simulation the gain ran from nothing to 0.12,
and depended on how much those 6 matter. **We do not know which 6 yet.** Step 1,
part 2, run from today's AI, would suggest them for another 70 minutes.

**A cheap mix:** do step 1. If it passes, go on to step 2. If the direction is
real but step 2 is too much, use it to pick the settings for C. If it finds
nothing, choose between B and stopping.

## Pages read, 2026-12-23

1. https://scikit-learn.org/stable/modules/generated/sklearn.linear_model.RidgeCV.html
2. https://scikit-learn.org/stable/modules/generated/sklearn.model_selection.GroupKFold.html
3. https://stable-baselines3.readthedocs.io/en/master/guide/rl_tips.html
4. https://docs.pytorch.org/docs/2.16/distributions.html
5. https://spinningup.openai.com/en/latest/spinningup/rl_intro3.html
6. https://spinningup.openai.com/en/latest/algorithms/ppo.html
7. https://sb3-contrib.readthedocs.io/en/master/modules/ppo_mask.html
8. https://gymnasium.farama.org/api/spaces/fundamental/
