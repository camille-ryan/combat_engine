# NER and entity resolution: a bake-off chosen for transfer

Camille's ask, revised partway through: compare NER methods on this corpus
**and** build the skills for working on a news-derived entity graph. Those
two goals select different arms, so this plan is organised by what
transfers, not by what fits here.

Entity resolution is round two and has its own section at the end.

## What today measured, so it is not re-paid for

Every figure below is from this corpus, this machine, today.

```
corpus                426 text pages: 50% stat-block, 35% prose, 15% mixed
gazetteer             35,812 printed names (23,637 distinct), max 7 words;
                      34,359 surface forms with aliases, plurals, possessives
graphs on disk        2,081 entities, 3,158 facts, six adventures
```

**The gazetteer is a vocabulary method and does not port.**

```
                            hits per 1k words
4e born-digital                        60.3
4e scanned                             52.8     scan penalty  -12%
2e scanned                             33.9     edition penalty -36%
scrambled-name control            0.1 - 0.6     so the signal is the book
```

**79% of its hits are single-word entries**, which are mostly ordinary
English. Filtering to multi-word entries doubles the edition signal: the
off-edition module falls from 59% of the on-edition rate to **33%**.

**And off-edition it is confidently wrong, not merely quiet.** Of its
matches in the non-4e module, every one is a false identification at the
level that matters -- some are ordinary English, the rest are same-named
spells from the other edition, and **39% sit in a creature-ability
context** where the match would attach this edition's mechanics to another
edition's ability. A match yields a ref, and a ref carries mechanics.

**Structural methods port the other way.** An appositive pattern -- the
text stating a thing's type beside its name -- yields:

```
                        gazetteer     appositive
on-edition mean              57.8           0.16
off-edition                  33.9           0.41
off-edition as % of on        59%           253%
```

Tightening the pattern to require a real appositive tail removed 80% of
its hits as clause-boundary artefacts, and **strengthened** the ratio. So
precision is unmeasured but the direction is robust to the obvious
confound.

**Frequency contrast against a background corpus finds what the gazetteer
cannot.** Scored against the hand-authored cast, which no compendium can
hold:

```
                            of 21 authored names
gazetteer                                      1
contrast, top 100 candidates                  14
contrast, top 300 candidates                  18
```

That is recall as a **candidate generator**, not precision -- the ranked
list is 500-700 long. But it is zero-cost, label-free and vocabulary-free.

**Nesting does not occur here.** 765 name-containment pairs look like a
mandate for span-based models; read individually, they are map keys,
coordinated entities the extractor merged, possessives, and short-form /
full-form pairs. The last is the resolution problem, not nesting.

**Two incidental defects**, filed: the grounding gate checks the quote and
not the name, so ~3.7% of stored entity names appear nowhere in their
pages; and the mechanical-vocabulary filter compares the model's
normalised name against the list, so a paraphrase of a rules term slips
through.

## Results: five label-free arms, measured

Precision from 150 hand judgements over a stratified sample; recall
against the hand-authored cast; cost on an idle machine over 736 pages and
371,229 words.

```
arm                candidates   precision   recall   whole corpus   per page
appositive                 72         61%      14%          0.03s     0.04ms
gaz-multiword            1450         21%       0%          0.46s      0.6ms
contrast                 1992         16%      86%          0.04s      0.1ms
orthographic             3152         11%      90%          0.04s      0.1ms
gaz-permissive           3632         11%      10%          0.45s      0.6ms
```

* **Contrast beats the capitalisation baseline on the trade** -- 45% more
  precision for 4% less recall. An earlier note here said capitalisation
  was doing all the work; that was right about recall and wrong overall.
* **The appositive arm is a seed generator, now with numbers**: five times
  the precision of anything else, a seventh of the recall.
* **The permissive name list is worst on both axes.** The largest single
  stratum is *"only the name list proposed this"* -- 1,814 candidates, 0%
  precision in the sample.

**Agreement beats any single arm**, which is the finding to build on:

```
appositive + contrast + orthographic          86%     34 candidates
appositive + contrast + name-list + ortho     75%      8
appositive alone                              55%     11
name-list alone                                0%  1,814
```

**Cost is not a constraint.** All five arms over the whole corpus run in
under a second, against ~88 minutes for one model pass at the measured
7.2s a page -- four to five orders of magnitude. So these are not
alternatives to choose between; run all of them and use the agreement.

Three limits on the numbers: 14 labels per stratum gives roughly +-13
points per stratum before the size weighting; counting a first-word-of-a-
real-name as a near miss lifts orthographic to 25% and contrast to 35%,
so those two clip real names more than they invent; and the judging
standard counted weapons, skills, powers and stat-block labels as **not**
names, which is stricter than the stored graph's own taxonomy.

## Recall, measured properly -- and it reverses one verdict

**The authored npc/foe fields are not a truth set.** They are a by-product
of making scenes playable: every importer draft writes zero, all 21 names
were typed by hand at the finishing step, they cover 21 of 184 scenes, and
one adventure of 35 scenes contributed none. **71% of the real names the
arms found are absent from them** -- including a character mentioned 128
times and an adventure's own title location. Recall scored against them was
never recall.

So: **10 pages hand-marked, 72 entities**, stratified across prose, mixed
and stat-block, and including the unconverted 2e book. Arms are given
book-level statistics and credited only for the marked pages' entities,
because a "seen 3+ times" floor starves on a 500-word page.

```
arm                candidates   prose   mixed   stat-block    ALL
orthographic             5438     84%     74%          67%    78%
contrast                 3000     76%     74%          67%    74%
gaz-permissive           6061     43%     22%          75%    42%
gaz-multiword            2486      5%      9%          25%    10%
appositive                118      8%     13%           0%     8%
```

**The gazetteer verdict reverses by population, and both readings are
true.** It is blind to the invented cast -- 1 of 21 hand-typed NPC names --
and it is the **best arm on stat-block pages at 75%**, where the entities
are printed creature types. It is complementary, not simply worse.

**Two arms reach 89% and the rest add nothing to recall:**

```
orthographic                      1,720 candidates    78%
orthographic + gazetteer          3,351               89%
+ contrast                        3,402               89%
+ appositive                      3,410               89%
```

So the architecture is **union for candidates, agreement for precision** --
the generous-finder-plus-adjudicator shape, one layer down from where
`propose.py` already uses it. Contrast and appositive earn their place on
precision (16% and 61% against 11%) and not on recall.

Contrast's trade is confirmed on a real gold: **45% fewer candidates for 4
points of recall**.

Limits: 72 entities means one entity is 1.4 points; credit is given for a
head token, which is generous; and the candidate counts are book-level
while recall is over ten pages, so **precision cannot be read off this
table**. Three judgement calls are recorded in the gold file -- species
type-nouns count, broad categories do not, unnamed definite descriptions do
not.

**What the union still misses** includes a named character whose name is a
**digit**, which no capitalisation rule and no dictionary can reach.

## Arms, chosen for transfer

### Tier 1 -- transfer directly, runnable with no new dependencies

| arm | why it transfers |
|---|---|
| **orthographic baseline** | the floor every other number is read against |
| **gazetteer, permissive** | in news this is KB linking; the single-word noise problem is the same and worse, because common words are company names |
| **gazetteer, multi-word** | the control that fixes it, measured here at 2x the discriminative power |
| **appositive bootstrapping** | journalistic style *mandates* appositives, so this is denser in news than here |
| **background-contrast generation** | identical technique, with a general corpus as the background instead of rules prose |
| **pairwise match scorer** | blocking plus a pairwise decision **is** record linkage; `resolve.py` is already this shape |

### Tier 2 -- transfer, need an ephemeral env

| arm | why it transfers |
|---|---|
| **CRF, span-only** | the canonical classical baseline; every conversation about news NER starts here |
| **GLiNER** | the modern label-free practical baseline, span-native so it cannot invent a span |
| **encoder fine-tune, span-only** | what a news shop actually runs. Label-starved here, so the value is the mechanics and the honest caveat |
| **off-the-shelf newswire NER** | run a newswire-trained model on adventure prose **to see the domain gap from the other side**. Directly instructive for someone about to work in news |

### Tier 3 -- instructive negatives, cheap

| arm | what it teaches |
|---|---|
| **distant supervision, naive** | labelling with the gazetteer and treating unmatched tokens as negatives trains the model that 20 of 21 cast names are not entities |
| **distant supervision, PU-learned** | the same labels with unmatched positions left *unknown*; the designed version of the above |

### Dropped, with reasons

* **span-based, biaffine, grid/table-filling** -- no nesting here, measured.
* **HMM, MEMM** -- superseded; name them, do not build them.
* **domain-pretrained encoders** -- no equivalent domain exists.
* **seq2seq / template tuning** -- the LLM arm already is a generative
  extractor, and its grounding gate is the interesting part.

## The gold, and two free truth sets

**Span-only, person-focused, prose pages.** The six-kind scheme cannot be
supervised here: at the measured distribution one kind would need more
pages than the corpus contains, and the kind field is separately known to
be unreliable. Label spans; type them in a second step.

Two truth sets exist already and cost nothing:

* **the hand-authored cast** -- independent of every arm, and the
  gazetteer scores 1 of 21 on it, so any arm above that has generalised;
* **the off-edition module as a natural negative control** -- a 4e
  gazetteer *must* score zero there on 4e-specific content, which gives a
  precision read with no labelling. The same trick in news is a
  held-out-domain or held-out-time slice.

## Measurement rules

* **Controls before arms**, every time. The scrambled-name gazetteer and
  the empty gazetteer are both needed or the dictionary arm is unreadable.
* **State the span-match criterion once** -- exact, overlap, or head-word.
  The three give different numbers.
* **Report per-type scores, not just micro-average.** A micro-average on
  this distribution is dominated by the two commonest kinds.
* **Time on an idle machine.** Two model jobs sharing the GPU today turned
  7.2s a page into 14.4s.
* **The model arm is running below its own configuration** -- the stage
  pins a 14B and only a 7B is installed.

## Round two: entity resolution

Hold the three apart, because they are different problems with different
evaluations:

* **coreference** -- within one document, which mentions are one thing;
* **entity linking** -- attach a mention to a known id in a knowledge
  base, by candidate generation then ranking;
* **record linkage** -- no knowledge base, cluster mentions across
  documents by blocking then pairwise scoring.

This corpus has no knowledge base and no time dimension, so it exercises
the third and part of the first. News adds both -- and entities there
rename, merge and change roles, so the correct answer moves over time.

**Scored two incompatible ways, and they disagree:** pairwise precision
and recall over match decisions, against cluster-level metrics. The
existing fold measurement is pairwise -- 15 of 51 candidate pairs -- and
the cluster view of the same change is that 99 entities' neighbourhoods
move. Report both or neither.

The starting position is already measured: the fold runs at build time and
took about 92 entities; 51 further candidates are refused by a guard
reading an unreliable kind field; 15 of those should merge; and a
labelling pass found the relation needed for persistent placement is **not
extractable** from the facts currently stored.
