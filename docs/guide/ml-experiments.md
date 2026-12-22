# ML experiments

[Back to the README](../../README.md)

These are the machine learning experiments behind the story engine, including the ones that failed. The data sets are small, and AI agents did much of the labelling, so read the scores as a guide and not as proof.

## 1. Finding names in a book

**Goal:** find every person, place and thing in an adventure, for the knowledge graph.

**Test:** 10 pages with every name marked. Scores come from holding out one page at a time, so the cut-off is never tuned on the page it is scored on.

| Method | Precision | Recall | F1 |
|---|---|---|---|
| GLiNER, a small ready-made model, first try | 58% | 54% | 56% |
| Same model, with its scores averaged over the whole book | **79%** | 52% | **63%** |

Precision is how many of its finds were right. Recall is how many of the real names it found. F1 combines the two.

**What we learned**

- **Bigger was worse.** The small model beat the medium and large ones.
- **Plain labels beat clever ones.** Three ordinary words worked better than seven carefully written ones.
- **Combining models didn't help in the end.** A gradient-boosted mix looked better, until the single model was tuned properly. Then it lost, 60% to 65% on the same test.
- **The overall score hid the real story.** A simple name list was the best way to find creatures, and close to useless for people.
- **The answer key was wrong twice.** The first was built from the wrong source. The second was marked from partly read pages. Both were redone.

**Limit:** ten pages is few, so small gaps between methods mean little.

## 2. Which skill is the player using?

**Goal:** read what a player says and pick one of 17 skills, or none.

A small DistilBERT model was fine-tuned on 2,901 sentences, in about three minutes on a laptop. This is how it did on 18 printed examples held back from training:

| Method | Correct | Time each |
|---|---|---|
| Always guess the commonest | 6% | 0 |
| Matching keywords | 44% | 0 |
| 7B language model | 50% | 2,208 ms |
| 14B language model | 56% | 10,768 ms |
| **Fine-tuned small model** | **72–80%** | **11 ms** |

**It was not used.** On sentences from real play it scored 36%. Real players use longer, messier sentences than the training data. The labels for real play also came from another model, so they couldn't be trusted. A good test score on the wrong kind of data would have made the game worse.

## 3. Did the message get across?

**Goal:** check whether the model's reply really told the player a certain fact. If it didn't, the game could ask for another reply.

A small model was trained on 620 pairs of facts and replies, then tested on 164 pairs from real play.

- **Speed:** 18 ms each, against about 1,000 ms for a language model.
- **Score:** AUC 0.82, where 0.5 is guessing and 1.0 is perfect.

**Then we looked closer.** Thirteen new examples showed it had mostly learned to spot *shared words*, not meaning. It missed all six replies that contradicted the fact. The training data caused this: true pairs nearly always shared words.

A simple exact-quote check, with no model at all, had already found 37% of the cases. The trained model found 56%. That gap is what it really added.

**What we did:** contradictions went to a 7B language model, which got all six right with no training. The small model keeps the one job it suits.

## Habits that paid off

- **Run a free baseline first.** Otherwise a number means nothing.
- **Include something you already know the answer to.** If the model fails that, stop.
- **Test on data like the real thing**, not just held-out training data.
- **Time things on an idle computer.** One speed-up first looked like 203 times. Measured properly, it was 56.
- **Withdraw claims that don't hold up.** Several were, in public, on the issue where they were made.

**Where to look:** [the name-finding study](../../plans/20261214-ner-bakeoff.md), issues [#1784](https://github.com/camille-ryan/combat_engine/issues/1784) and [#1798](https://github.com/camille-ryan/combat_engine/issues/1798), and the [model measurement guide](../../.claude/skills/measure-a-model/SKILL.md). Training data and model files are not in this repository.
