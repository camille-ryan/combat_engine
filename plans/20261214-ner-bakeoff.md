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

## Appositive bootstrapping: drift, measured

The appositive arm is the highest precision in the bake-off (61%) and
nearly the lowest recall (8%). Bootstrapping is the classical answer to
that shape: take its few confident **typed** seeds, learn the contexts
they sit in, use those contexts to find new names, repeat.

Three guards against semantic drift, each a stated cost: a pattern must
cover at least two distinct seeds; a new name needs at least two patterns
agreeing, which is the same agreement principle measured at 86%; and
growth is capped per round.

**The guards slowed drift and did not stop it.**

```
rounds  candidates  found  recall   per 1,000 candidates
     0          68      5      7%                  73.5
     1         229     18     25%                  78.6   <- peak
     2         458     32     44%                  69.9
     3         758     40     56%                  52.8
     4        1058     43     60%                  40.6
     6        1658     46     64%                  27.7
```

Efficiency peaks at round one and falls to a third of that by round six;
rounds five and six buy 600 candidates for 3 entities. **Rounds two to
three is the operating point**, and there bootstrapping is the most
efficient arm at useful recall -- 44% at 69.9 found per 1,000 candidates,
against contrast's 74% at 17.7 and capitalisation's 78% at 10.3.

Four times the efficiency at lower reach, which is the trade a seeding
stage should make.

## Staged model adjudication: the gate works, the typer is not buildable

**Two stages, not three, and that is the measurement.** A binary gate --
*is this the name of one particular thing* -- with both options phrased as
positive categories scores **6/6 on its controls and is stable across
runs**. A typing stage is not. Seven variants:

```
shipped 8-way enum, with a closing push      2/4   everything "not a name"
the push removed                             0/3   negatives -> rules
absence option renamed positively            4/8
plus a declarative sentence                  4/8
four kinds, headings clause removed          5/8   negatives -> people
BINARY gate, both options positive           7/8   <- kept
typer alone, same prompt, no negatives       0/4   everything "ordinary"
```

The last line settles it: the **same prompt and the same enum** scored 4/4
positives when negatives shared the batch and 0/4 when they did not, so
the answers move with **batch composition** as well as with wording and
option set. `measure-a-model` says a judge that cannot give a stable answer
is deleted rather than tuned, and that six tries is enough.

Two prompt lessons, both already recorded in this tree and both re-earned:
the single clause added to handle ordinary English -- *"say it is not a
name at all"* -- sent **everything** to that option; and removing *"and
the headings that organise them"* from the rules category stopped
capitalised sentence-openers reading as headings and fixed a creature type
that had been typed a character.

With the gate alone, over the ten marked pages:

```
351 proposed -> 88 kept as names -> recall 47% (34 of 72)
```

So the gate is a **precision** instrument: it discards three quarters of
what the free arms propose and keeps a third of the entities. Lower recall
than capitalisation alone, at roughly 20 minutes of model time against
under a second.

## GLiNER, and local against the desktop

```
                 candidates   recall   load    run        per page   device
MacBook Air             112      67%    8.6s   6.1s          0.61s   mps
desktop                 112      67%   17.4s   6.8s          0.68s   cuda
```

**Identical outputs, and the laptop is faster.** A 150 MB encoder over ten
pages never amortises the GPU: the work arrives as ~50 small chunks, and
kernel-launch and transfer overhead exceed the compute saving. The desktop
also loads the model twice as slowly. **A GPU is not the answer to a small
model on small batches**, which is the same shape as this tree's finding
that a 14B gave identical coverage at twice the latency.

**And it is the most efficient arm measured here, by a wide margin:**

```
arm                  entities found per 1,000 candidates
GLiNER                                             428
appositive bootstrap, round 1                       79
contrast                                            18
orthographic                                        10
name list                                            5
```

It also **does the typing the 7B could not**, including 19 spans typed
`real person who made the book` -- Camille's standard met directly: the
illustrator is tagged and correctly typed, and storage declines the type
rather than the detector hiding the name.

### What it cost to get either of them running

Four environment faults, none of them about the method:

* `torch` 2.16 removed `torch.jit.script`, which `transformers` still
  calls. Pin below it.
* `gliner` needs `tiktoken`, `sentencepiece` and `protobuf`, none of them
  declared.
* `transformers` 5.x misreads DeBERTa's SentencePiece model as a tiktoken
  file. Pin below 5.
* **torch 2.15's Linux CUDA wheel segfaults on `import torch`** on that
  machine, while the same version's macOS build is fine. `torch==2.8.0`
  works. So "the same pins" is not the same stack across platforms, and the
  probe that caught it was a bare import rather than the full arm.

## The gold, corrected twice, and what the corrections cost

**The authored fields were never a truth set** -- a by-product of making
scenes playable, 21 of 184 scenes, and 71% of the real names the arms found
absent from them. Replaced with hand-marked pages.

**Then the hand-marked pages were wrong too.** Six of ten were marked from
a PARTIAL read -- as little as 27% of one page -- while every arm sees the
whole thing, so arms were penalised for finding entities on text nobody had
looked at. Re-marked in full: **82 fiction entities, not 72**.

The gold now carries three classes, and the split is Camille's standard:

```
entities         82   the fiction, each typed person/place/creature/thing/group/idea
out_of_fiction   21   real people who made the book -- TAGGED and typed, not suppressed
unscored         97   rules vocabulary and product names: no arm has a type that
                      could be right, so they are excluded from BOTH sides
```

## Scoring, after three faults were fixed

* **Units did not match.** Precision counted candidates that matched while
  recall counted entities matched, and two candidates can map to one
  entity. Each entity is now claimed by at most one candidate.
* **Variants competed.** `hobgoblin`, `hobgoblins`, `The hobgoblins` were
  three candidates fighting over one entity, two scoring as errors. They
  collapse to one key now -- by suffix removal, **not `str.strip`**, which
  takes a character set.
* **The comparison favoured the typed arm.** Its illustrator spans were
  filtered out of its denominator while the untyped arms were penalised for
  finding the same names.

Mentions are reported beside distinct words, because a name appearing
twenty times counted once and an arm that finds one frequent name scored
like one that finds twenty rare ones.

## Per type, which is where the aggregate hid everything

```
arm              person      place   creature      thing      group   out-of-fic
(gold)               22         20         27          6          5          21
ortho               95%        90%        37%        50%        80%        38%
contrast            95%        85%        33%        17%        60%        38%
gliner              82%        90%        30%        67%       100%         5%
gate                64%        50%        44%         0%         0%         5%
boot                45%        65%        11%        17%        20%         0%
name list           36%        10%        70%         0%         0%         0%
```

**The arms are specialists.** The name list is the best creature finder by
a wide margin and near-useless elsewhere; capitalisation beats the neural
arm on people and places; creatures are the hard class for everything else
and are the largest class.

**One claim retracted:** the neural arm was reported as meeting the
illustrator standard. It assigns the right type when it finds one and
**finds 1 of 21** -- capitalisation finds 8. Right about the capability,
wrong about the coverage, and only the per-type table exposed it.

## Routing by proposer: every predicted recall gain, no precision

```
route                              cands      P     R     F1 | person  place  creature
gliner alone                          97  57.7%   54%  56.0% |   82%    90%     30%
gliner + (gaz n ortho)               143  43.4%   60%  50.4% |   91%    90%     44%
gliner + (ortho n contrast)          294  25.2%   72%  37.3% |  100%   100%     48%
gliner + gaz + (ortho n contrast)    664  12.2%   79%  21.1% |  100%   100%     74%
```

Adding the dictionary took creatures 30% -> 74%; adding the agreement of
the two capitalisation arms took people and places to 100%. **No route
beats the single arm on F1**, because each arm brings its type's noise with
its type's expertise and **nothing types the merged set** -- the neural arm
scores text, not spans handed to it.

Which route is right depends on what follows. With an adjudicator
downstream the 79%-recall route is the better input: an adjudicator can
discard a bad candidate and cannot recover one never proposed. That is
`propose.py`'s generous-finder argument a layer down.

## Confidence, and a three-band policy

The neural arm's score is strongly informative and was being discarded:

```
score band   candidates   precision
0.90-1.00             7       100%
0.60-0.90            35        80%
0.40-0.60            55        38%
0.15-0.40           182        12%
```

Three bands over two signals -- score, and how many arms agree:

```
accept: score>=0.6 or 5 of 5 arms     43 candidates    81% precision
reject: score<0.5 and <2 arms        ~900 candidates   19 entities lost
adjudicate: the rest                 373 candidates     9% precision
```

**The accept and reject bands work; the adjudication band does not
shrink.** The pool is 1,334 candidates for 103 entities -- 6.7% correct --
and two signals can sort it without making it small. Two reasons, both
structural:

* the score exists only for spans the neural arm proposed, so everything
  the free arms contributed is uncertain by default;
* **the agreement signal is weaker than it looks.** `contrast` is a
  filtered `ortho` and the bootstrap seeds from capitalisation, so "2 or
  more arms" accepted 406 candidates at 16% and the accept rule needs
  **5 of 5** to reach 81%. Correlated voters do not vote twice.

So there are two independent signals here, not six.

## Stacking: a tree over the arms' outputs

The first thing to beat the best single arm, scored **leave-one-PAGE-out**
so no name appears in both train and test:

```
model                      thr   kept      P     R     F1
gradient boosting          0.3     82  65.9%   61%  63.2%
random forest              0.5     88  58.0%   57%  57.6%
decision tree (depth 3)    0.8     78  60.3%   53%  56.3%
the best single arm          -     97  57.7%   54%  56.0%
```

**And the importances say the ensemble is not what is working:**

```
0.724  the neural arm's score
0.092  candidate length
0.057  frequency in the book
0.052  proposed by the 7B gate
0.041  how many arms agreed
```

The four free arms do not reach the top seven. What the tree adds is two
**cheap string statistics** -- a long, rare string is more likely a name --
which no arm encoded. So the honest description is *one model's confidence
plus two string features*, not an ensemble.

**89 positives over ten folds is ~9 held out per fold**, so the 7-point
margin is about six entities: treat the ordering as suggestive and the
margin as soft. The threshold is also picked on the out-of-fold
predictions, which is mildly optimistic and has no room for a nested split.

What this establishes regardless of the margin: **the arms are redundant,
the neural confidence is load-bearing, and the missing piece is a score for
candidates that arm did not propose** -- which is `#1803`'s `ask()`.

## FROZEN: the configuration the bake-off settled on

```
GLiNER-small, 8 typed labels (7 + an "ordinary English word" sink),
scored per page, accepted on mean-score-across-the-book >= 0.50
    precision 79.4%   recall 52%   F1 63.2%
    leave-one-PAGE-out, so the threshold is tuned on nine pages and
    applied to the tenth
```

How it got there, from a 56.0% start, with **no training and no second
model**:

```
                                             P      R      F1
small, 7 labels, page score >= 0.4       57.7%    54%   56.0%
tuned threshold                          64.6%    62%   63.4%
mean-over-book aggregation               79.4%    52%   63.2%   <- frozen
```

* **A bigger model is worse.** small 57.5% > medium 54.2% > large 46.2% at
  each model's own best threshold, so not a calibration artefact. No
  explanation offered.
* **Label phrasing is the biggest lever and plainer is better.** Three
  ordinary words beat seven carefully-written ones; the domain-tuned
  phrasing was the worst of six sets. An "ordinary word" **sink** lifts
  precision, the same effect that fixed the 7B gate.
* **Aggregate with the MEAN, never the max.** Max promotes anything that
  scored high on one page of five hundred; the mean requires consistency.
  Count-based and ubiquity-capped rules are worse than no aggregation --
  "names are rare but recurrent" is **false**, because major characters
  appear on many pages.
* **A threshold tuned on one label set is meaningless for another**: the
  typed set optimises at 0.50 where three words want 0.65, because more
  labels spread the probability mass.
* **Stacking lost once the base feature was tuned.** 59.9% against the
  arm's 64.9% on the same leave-one-page-out basis, with the neural
  features carrying 80% of the importance and the five free arms below
  candidate length. Stacking buys something only while the best single
  feature is undertuned.

### The criterion that governs production names

Camille's standard, narrowed: a production name may or may not be found,
**as long as it is not mistaken for module content**. Of the three detected
on the marked pages, two are typed `real person who made the book` and one
is mistyped -- at **0.32, below the operating threshold**, so it is
rejected anyway. n=3, so this is absence of evidence for the failure mode
rather than a guarantee.

### What the remaining errors are, and where they belong

Precision misses are **16, and only four are real**: the rest are
truncations at a chunk edge, a gold gap, and an **apostrophe fault in the
scorer** -- `serpent s eye` against the gold's `Serpent's Eye` is a correct
find failing to match. So the true precision is above 79.4%.

Recall misses are **46, and 78% of them are two classes**: generic species
nouns (18) where a dictionary scores 70% and a contextual model declines a
common noun, and production names (18) sitting in a bare credits list with
no sentence for a contextual model to read.

**Both holes are covered by cheap arms that the model cannot replace** --
the dictionary for species, the credit zone for production names. That is
a better argument for combining than the blind unions were, because it
fixes two identified non-overlapping gaps rather than improving an average.

**And the surface-variant errors are deferred to entity resolution**, which
is where they belong: `serpent s eye` / `Serpent's Eye`,
one creature's name with and without its last letter, `hobgoblin` / `hobgoblins` are one entity under
two strings, which is round two's problem and not a detector's.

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

## Feeding entity resolution back into NER: two paths closed, one open

Asked after round two: can the resolution work improve the detector or the
way it is scored. Three candidates, measured rather than argued.

### 1. Swap the scorer's normaliser for the project's own -- a wash

The bake-off scorer folds surface variants with a hand-rolled `variant()`.
`story/resolve.typographic()` does the same job and is already measured
(100% merge precision on the held-out edit pairs). `variant()` is plainly
the worse function:

| input | `variant()` | `typographic()` |
|---|---|---|
| `Hunter's Lantern` | `hunter' lantern` | `hunter s lantern` |
| `the Brass Compass` | `bras compas` | `brass compass` |
| `Iron Wardens (W)` | `iron warden w` | `iron warden` |

*(name-free inputs, run through both functions -- the shapes are the
corpus's, the strings are not, because this table is about a string
function and a printed name would make it a leak for no gain.)*

It mangles a trailing `s` into the stem and leaves the apostrophe in. And
swapping it changes **one match in 73**:

```
same threshold 0.50, ten gold pages, normaliser the only difference
  variant()        cands 73  tp 57  P 78.1%  R 55.3%  F1 64.8%
  typographic()    cands 73  tp 56  P 76.7%  R 54.4%  F1 63.6%
```

So **the apostrophe fault was real and cost nothing measurable.** The
earlier note on this file -- that the fault meant true precision sat above
the published figure -- is withdrawn; it is one span either way.

**The confound that first hid this is worth more than the result.** A
leave-one-page-out run of the two normalisers read 63.2% against 61.9%,
with the candidate count moving 68 -> 78, which looks like one of them
merging spans the other keeps apart. It is not. Both fold 77 raw spans to
**71 keys** and neither merges anything the other separates. The loop tunes
a threshold per fold, so the two arms had landed on **different operating
points** and the comparison was not of normalisers at all.

* **Two arms compared through a tuned threshold are not comparable.** Fix
  the threshold, or the tuning absorbs the thing under test.

### 2. Score NER through the full `decide()` -- closed on hygiene

The tempting version: let a candidate count as found when `decide()` rules
it the `same` entity as a gold name, which would forgive a candidate
carrying only the second word of `m958` against the gold's full two-word
form. Refused, and `decide()`'s own docstring is
why -- its merge precision is **60% or 93% depending on who labelled the
pairs**, and it says outright to quote the ordering of the candidate rules
and not the figure.

* **A metric must not be computed through an instrument whose own
  precision is unreproducible.** An ER mis-merge would read as an NER
  recall gain. `typographic()` is admissible in a scorer because it is
  exact and measured; the jaccard term is not.

### 3. Furniture as a precision proxy that needs no gold -- this one works

Resolution has to strip map keys and stat-block debris before it can
compare two names. That stripping is a **detector-quality signal**, and it
is free: no labelling, whole corpus.

The control first -- the rule must not fire on correct names:

```
gold entities firing the furniture rule   1/110   (m277)
accepted GLiNER candidates firing it      0/71
```

The one hit is a creature whose printed name genuinely contains a combat
role word, so the rule is right about the shape and wrong about the
verdict -- a known floor, not a tunable. Clean enough that what fires is
detector error. At corpus scale:

```
                            furniture / names          map keys
GLiNER proposed (all)         51 / 3483   1.5%                0
GLiNER accepted at 0.50       12 / 1584   0.8%                0
the existing extractor       237 / 2081  11.4%              179
```

**A 14x difference, and every one of the 179 map keys is the extractor's.**
GLiNER proposes a span out of prose and so cannot pick up a map legend
line; the LLM extractor reads the legend as a name. The furniture appears
in **6 of 6** module graphs.

So the ER work hands NER two things:

* **a precision proxy that runs on 2,081 names instead of 82**, with a
  negative control, and no hand-marking. The gold pages can only ever
  measure ten pages; this measures every module.
* **a concrete argument for the detector swap** that does not depend on the
  gold at all.

The residue it does not reach: furniture is a *shape* test, so it sees a
name that is debris and not a name that is simply wrong. It is a floor on
precision error, never a measure of it.

## Round two, part two: `decide()` scored, and pairwise against cluster metrics

`data/ner/er_metrics.py`. Both labelled sets, pairwise **and** by cluster,
with every metric controlled against a hand-computable case first.

### Addressing the two truth sets, which had to be solved before anything

Neither file stores entity ids -- deliberately, so neither carries a name.

* `resolve-truth.json` keys on `sha1(entity_id)[:12]`. **40/40 resolve.**
* `tail-truth.json` keys on a digest that matches nothing, but carries `i`
  -- a **global** index into the per-module tail lists concatenated in
  alphabetical module order. Control: the row's `kinds` must equal the
  pair's two entity kinds. **51/51.** A per-module reading of `i` scores
  8/51 on that control, so the control is what distinguishes them.

### The 10 refused pairs are a result, not a lost sample

All 40 ids resolve, but **10 of those pairs are no longer blocked at all**,
and 9 of the 10 are labelled `different`. Every one is refused by a gate
named in `block`: `EDIT_SHARE` (6) or `_numbered_apart` (4, matching its own
docstring's "4 of the 9 false pairs"). *(Corrected 2026-12-22: this also
credited a "kind guard". `block` has none; the kinds merely matched.)*

Reporting only the survivors makes the edit class 30 same / 0 different, so
`decide()`'s MCC on it reads **+0.000** and its precision a meaningless
100%. The first run of the script did exactly that.

* **A refusal added after a set was labelled silently rewrites the class
  balance.** Credit it at the stage it happened; do not drop the row and do
  not score the remainder as if it were the sample.

### `decide()`, pairwise

```
                     n   merge P   merge R    F1    acc    MCC    unsure
tail class          51     60.0%     64.3%  62.1%   65%  +0.435     12
edit survivors      30    100.0%     93.3%  96.6%   93%  +0.000      2
pooled              81     86.0%     84.1%  85.1%   75%  +0.638     14
```

**60.0% on the tail class reproduces the figure `decide()`'s own docstring
gives for the relabelled set** -- *"merges at 60% precision, not 87%"*. A
recorded measurement reproducing exactly is the best evidence available
that this harness addresses the right pairs.

### Pairwise against cluster metrics, which is the point of the exercise

Tail class, `unsure` treated as a refusal:

```
pairwise        P  60.0%  R  64.3%  F1  62.1%
B-cubed         P  93.0%  R  93.8%  F1  93.4%
MUC             P  60.0%  R  64.3%  F1  62.1%
CEAF-m          P  87.2%  R  87.2%  F1  87.2%
CEAF-e          P  88.0%  R  86.8%  F1  87.4%
```

Three things to read off it:

* **B-cubed flatters by 31 points**, and the reason is structural: it
  averages over *mentions*, and 72 gold clusters contain only 13
  non-singletons, so most mentions are ones both sides trivially agree are
  alone. **A corpus of mostly-singletons makes B-cubed look like a solved
  problem.**
* **MUC equals pairwise F1 to the decimal.** Not a coincidence -- 14 gold
  `same` pairs across 13 non-singleton clusters means almost every cluster
  is exactly size 2, and on size-2 clusters MUC's link arithmetic *is*
  pairwise arithmetic. MUC's famous singleton blindness costs nothing here
  and would cost everything on a corpus with large entities.
* **CEAF sits between**, which is what it is for: a one-to-one cluster
  alignment cannot be gamed by splitting or by merging.

So on this corpus the honest headline is **62%, not 93%** -- and which
number a resolver quotes is decided entirely by the metric, not by the
resolver.

### The adjudicator band is worth a lot and costs a lot

12 of 51 tail pairs come back `unsure`. Sending them all to a merge instead
of a refusal:

```
                 unsure -> refuse      unsure -> merge
B-cubed F1              93.4%                 91.8%
MUC     P/R        60.0 / 64.3           51.9 / 100.0
CEAF-e  F1              87.4%                 84.3%
```

Recall goes to 100% and precision pays for all of it. **24% of the class
lands in the band**, which is the real cost of the three-band policy this
file recommends for NER, measured on the resolution side.

### Two-stage, which is the number the pipeline earns

```
blocker refuses 10 pairs, 9 correctly, before decide() is asked
decide() right about 68 of the 81 it is asked
                                     9 + 68 = 85% of 91
majority-class floor                           51%  (45 same / 46 different)
```

### Three implementation bugs, two of which produced plausible numbers

Recorded because they are the argument for controlling a metric:

1. A bitmask DP for CEAF's assignment that rebuilt each layer with a `max`
   against the previous one, so a mask could hold a total from a different
   number of assigned rows.
2. A greedy fallback above 18 clusters. The real clusterings run to **93**,
   so the fallback was not a corner -- **it was the only path that ever
   ran**, and it understated CEAF-m on the tail class by 34 points
   (53.5% against the true 87.2%). A greedy assignment is a lower bound and
   is not CEAF.
3. The author's arithmetic on a CEAF-e control: `0.5` where the answer is
   `1/6`, because precision normalises by the sum over the **three**
   predicted singletons. The control caught the author, not the code --
   which is the case a self-test most often earns its keep on.

**The assignment is now `scipy.optimize.linear_sum_assignment`
(Jonker-Volgenant), with the hand-written Hungarian kept as a control.**
scipy arrives via `uv run --with scipy` and is deliberately **not** added
to `pyproject.toml`, which keeps everything but `lxml` optional on the
stated argument that a dependency an instrument needs can redden a run for
the wrong reason.

The two agree to **zero deviation on all 14 real matrices**, shapes from
1x1 up to **93x94** -- which also retires the worry that the hand-written
one was wrong: every CEAF figure above stands unchanged.

* **Two independent implementations agreeing on the real matrices beats
  either one agreeing with brute force on toy matrices**, because the toy
  matrices are the author's choice and the real ones are not.
* **Without scipy the comparison is vacuous** -- it would compare the
  local solver against itself and still print `ok`. It says VACUOUS
  instead and names the flag that makes it real. A check that cannot fail
  is not a check.

* **Control a cluster metric against a degenerate clustering before
  believing it on real data.** Perfect, all-singletons and one-blob are
  hand-computable in one line each, and they are where the metrics
  disagree most.

## The three open steps, closed

### 1. Blocking recall -- the ceiling, and most of it must stay open

An exhaustive scan of **every within-module pair** on two high-precision
signals:

```
signal              pairs   block() proposes   pair completeness
typographic-equal      50                 46               92.0%
token-subset          609                139               22.8%
```

22.8% looks like a mandate to widen the blocker. **A seeded sample of 30,
hand-read, says otherwise: only 9 are duplicates at all.** The dominant
miss is *type against instance* -- a creature type against a named group of
them -- which must never merge. Several more are extraction defects: a
whole quoted letter stored as an entity name, a coordinated pair stored as
one group that then looks like a duplicate of each member, a figure
caption, a section heading.

* **A low pair-completeness figure is not automatically a hole to close.**
  Read a sample before widening: here 70% of the "misses" were pairs the
  resolver is right to never see, and a token-subset blocker would have
  tripled the candidate set to adjudicate them.

What the class *does* contain is four mechanical shapes, and those landed
as `undecorated()`: a leading count, a trailing parenthetical gloss, a
`Label:` prefix, a leading article or `old`. **36 merges added, all 36
hand-read and correct**, for +48 candidate pairs (236 to 284).

Three faults the measurements caught and reading did not:

1. **The fold was dead code without a blocker.** `block` buckets on `key`,
   which strips none of the four decorations, so those 36 pairs were never
   proposed. A new fold owes a blocker.
2. **The blocker was useless without a decision rule.** With `fold` added
   and `decide` untouched, 21 of the 36 fell to `unsure` and 2 to
   `different`. A blocker feeding a classifier that cannot act on what it
   hands over adds candidates and nothing else.
3. **`_MAP_LABEL` with every part optional also matched the empty string**,
   so `()` counted as a map key.

And a guard: `keyed_apart`, which is `_numbered_apart`'s argument moved to
brackets. **Planted -- killing it adds 4 merges and all 4 are wrong**, two
groups of one creature with different letters on one map.

### 2. Clustering -- built as components, because the premise was false

The design was picked after measuring, not before:

```
transitivity violations over the six graphs                        0
largest group                                             4 entities
pairs inside a group nothing ever compared                        12
pairs inside a group ruled `unsure`                                1
```

**Zero violations, so a correlation objective has nothing to correct.**
PIVOT's 3-approximation would never be exercised, and an approximation
that never binds hides the day it starts to. `Clustering.violations` is
the trigger instead.

The real risk turned out to be **silent inference**, not contradiction:
the closure asserts 12 merges no decision supports and talks over one
`unsure`. Reported, not repaired -- the honest answer to *"is this group
one thing"* is sometimes *"nobody asked"*.

Result: **2,081 entities to 1,888 groups**, 155 of them folding something.

* **An all-zero gate that has never been shown reachable is not a gate.**
  `violations` is 0 on real data, so four hand-built cases prove each
  field fires: a contradicted chain, an unclosed chain, an
  `unsure`-closed chain, and a `different` pair that stays two groups.

### 3. The detector swap -- the half-done comparison, finished

The missing half was the current extractor's recall on the same gold. Two
of the ten gold pages are from the unconverted off-edition book the
extractor never ran on, so the fair comparison is the other **8 pages, 55
gold entities, identical scorer**:

```
arm                          cands    P        R       F1
GLiNER @0.50 (frozen)           51   72.5%   48.7%   58.3%
extractor, page-attributed      60   43.3%   34.2%   38.2%
extractor, module-wide        3533    1.2%   56.6%    2.4%
```

The extractor is bracketed because its page attribution comes from *fact*
provenance, which under-credits a name seen on one page whose fact grounds
on another. **Even its most generous recall ceiling is 56.6%** -- 8 points
above GLiNER, bought with 3,533 candidates over 8 pages.

So: **GLiNER is clearly better on precision and no worse on recall**, and
the swap is justified on the measurement rather than on the furniture
census alone. Caveat stays: 8 pages, 55 entities.

## A second corpus, and the "network effect" is frequency in disguise

Camille's ask: run the frozen NER and the resolution over a much larger
OCR corpus on the desktop, and look for a **network effect** -- whether an
entity appearing in more than one source is thereby more trustworthy.

**27 books, 2,107,966 words** -- 5.7x this tree's corpus. The project also
ships a registry of **4,269 entities**, extracted by Claude and then cleaned, each carrying the list
of books it appears in, which makes it a *silver standard*: agreement with
it is agreement with another pipeline, never correctness.

### The run

GLiNER-small on the desktop GPU: the whole corpus in **under three minutes
of inference**, 0 truncation warnings, 9,927 accepted fiction spans folding
to **7,226 entities** (1.37 surface forms each). `resolve.py` was shipped to
the desktop verbatim and md5-checked both sides, so the fold is this tree's
`undecorated()` and not a reimplementation of it.

**The chunk size did not transfer, and it failed silently.** `CHUNK = 1200`
*characters* is right for a 500-word page here and wrong for continuous OCR:
GLiNER's window is 384 tokens, this text tokenizes at 2-4x prose density
because of markdown tables and scan artefacts, and the first run warned
`Sentence of length 509 has been truncated to 384` on chunk after chunk
while exiting 0. Eleven books of output were discarded.

Shrinking the character count does not fix it. Measured over a 180,000
character sample, the **median** is far under the window at every size
while the **max** still breaks it at 500 characters:

```
chunk chars   max tokens   p95   median   over 384
       1200          810   352      258    4/149
        800          622   246      173    4/224
        500          419   151      107    1/359
        400          350   120       86    0/449
```

* **Chunk by tokens, not characters, and assert the fit.** The splitter
  yields `(word, start, end)`, so slicing on token index and recovering the
  span from its own offsets is exact. 300 tokens, 30 overlap, and a guard
  that **raises** rather than warns -- a truncation that only warns is a
  truncation that gets ignored twice.

### The headline result, which is a negative

> **Softened 2026-12-22.** The registry is a model's output, not a curated
> list, and generic kinds may be left out of it on purpose. So a broad, thin
> common noun scores as a miss here whether or not it is an entity. "Breadth
> adds nothing" holds against this registry and is not settled beyond it.

Agreement with the registry, by how many books our entity appears in:

```
books     ours   agreement
    1     5633      40.7%
    2      805      65.0%
  3-4      459      69.7%
  5-9      255      73.7%
10-99       74      82.4%
```

Monotonic, doubling across the range. And **it is an artefact.** An entity
in more books is also mentioned more often, so breadth and frequency are
confounded. Holding mentions fixed and varying breadth:

```
mentions        1 book      2 books     3+ books
     3-5    55.6% n=882  56.9% n=260  36.1% n=97
    6-15    79.4% n=574  73.9% n=280  66.7% n=237
  16-inf    92.7% n=177  85.6% n=125  82.8% n=454
```

**Read across a row: breadth at fixed frequency makes agreement WORSE, in
every band.** Read down a column: frequency at fixed breadth is worth 63
points. So there is no network effect from breadth; there is a frequency
effect that breadth correlates with.

The predictor is **mentions per book**:

```
per book        n   agreement
   0-1.5     3335      27.4%
   1.5-3     1808      48.0%
     3-6     1006      68.5%
    6-12      657      81.9%
  12-inf      420      89.8%
```

And the broad-but-thin cell -- 3+ books, under 2 mentions in each -- sits at
**35.5%** and explains the whole reversal when read: it is **genre
vocabulary**. Character-class words, common monster nouns, and ordinary
English animals. Those appear in every book of a line *because they are
common nouns*, so breadth without density selects for exactly the thing the
"ordinary English word" sink label exists to catch.

* **Control cross-source agreement against frequency before believing it.**
  It is the most plausible-looking signal available on a multi-source
  corpus, the curve is beautifully monotonic, and on this corpus it is
  entirely explained by something cheaper to measure.
* **Two pipelines agreeing on a distribution is not evidence either is
  right.** Our 22.0% multi-source rate independently reproduces the
  registry's 20.6%, which reads as convergent validation and says nothing
  about whether breadth means anything -- both inherit it from the corpus.

### Incidental

The registry's own type vocabulary has drifted: alongside its seven main
types sit `location` (3), `power` (3), `sourcebook` (1), `demiplane` (1),
`region` (1) and `adventure module` (1) -- singletons that duplicate or
cut across the main set. The same one-symbol-many-needs shape this tree
has paid for twice.

### And the resolution itself, which the first pass had NOT applied

The pass above applied `undecorated()` only -- the **normalise** stage. The
rest of the pipeline, `block()` then `decide()` then `cluster()`, was run
separately and the result is the more interesting one.

**Without edges it degenerates to its normaliser, exactly.**

```
block()    11,505 candidate pairs (tail 4,253, fold 3,309, edit 2,581, ...)
decide()   unsure 6,395   same 4,671   different 439
cluster()  9,948 -> 7,245 groups, 1,615 merging
the fold alone      7,245 groups, 1,615 merging
                    so the pipeline adds EXACTLY NOTHING
```

The cause is one line of the run: **jaccard 0.000 on every pair**, because
GLiNER output carries no links and a per-book aggregation had thrown away
which spans shared a chunk. The `tail` and `edit` classes depend on the
jaccard term to reach `same`, so 56% of pairs land in `unsure` and the only
merges are ones the fold had already made.

* **`decide()`'s measured figures do not transfer to a link-free graph.**
  They were taken on graphs with co-occurrence edges; on this one the
  classifier is the fold with extra steps.

**With edges it adds 19 merging groups, and that is still the small half of
the story.** A second run recorded chunk membership, and two entities share
an edge when they were named in one chunk -- coarser than the repo's
`derive()`, which uses a quote:

```
77,186 edges, degree median 7, max 1,768
jaccard   nonzero 6,181/11,525   median 0.014   (threshold is 0.15)
decide()  unsure 5,823   same 5,261   different 441
cluster() 9,963 -> 6,881 groups, 1,639 merging
the fold alone     7,254 groups, 1,620 merging
```

So 19 more merging groups but **373 fewer groups overall** -- the groups got
longer rather than more numerous. And where that came from is the finding:

```
inferred    1,180      pairs inside a group that NOTHING compared
overridden    883      pairs `decide` sent to the adjudicator band
violations      0
```

**2,063 of the merges rest on transitive closure over pairs the classifier
never confidently judged**, against 19 groups' worth of genuine new
agreement. That is chaining, not resolution, and on a corpus 5.7x larger it
is what the `Clustering` report was built to make visible -- without those
two counters the run reads as "the pipeline tightened 373 entities".

* **A median jaccard of 0.014 against a 0.15 threshold is a dead feature.**
  Chunk co-occurrence over 9,400 chunks at a median of 4 spans each is too
  sparse for neighbourhood overlap to mean anything; the repo's quote-level
  edges are denser per entity than page-level edges are.

## Blocking on distance within the source: useful, and first overstated

Camille's idea: an alias is often introduced beside the name it replaces.

**Rewritten 2026-12-22, because the first version was wrong.** It measured
from the start of one mention to the start of the other, over every
occurrence of every name. A short name occurs inside each mention of its
long form, so containment was scored as closeness: **565 of the 1,442 pairs
credited to proximity were one name printed inside the other.** The control
used then matched random pairs on frequency and could not see it, since two
random names are rarely nested.

Counting the words *between* disjoint mentions, on the same 3,007 pairs:

```
                                found   random pairs   candidates
first version, window 5         48.0%           0.8%       27,720
corrected, window 5             30.0%           0.5%       36,993
corrected, window 25            44.6%           1.9%      110,283
the three name signals          24.1%
names or containment            33.2%
names, containment, window 5    58.2%
```

So it still reaches 751 pairs nothing else does. **But on detector output it
is nearly all noise:** 0 of 40 near pairs labelled by hand were one thing.

* **A control has to be able to show the fault you would mind.** Frequency
  was the last fault found, so frequency was what got controlled.
* **The motivating pair is 25 words apart, not three.** Three was the gap
  typed into the check that was said to prove it. No five-word window finds
  it; reading the sentence that states the alias does.

### End to end with real detector positions, which cuts proximity down

A third GLiNER pass kept the mention offsets the first two discarded,
carried back to book-level word indices through the splitter's own
`(word, start, end)` table. 9,963 entities, 63,451 positioned mentions.

**On detector output the signal is a quarter of what it was on registry
names.** Completeness over the 871 alias pairs whose *both* forms our
detector produced:

```
finder                  proposes   of the true pairs
fold                          97               11.1%
tail                          89               10.2%
edit                         212               24.3%
near                          84                9.6%
the three name signals       321               36.9%
ALL FIVE                     389               44.7%
```

9.6%, against 30.0% (corrected) on registry names. And the precision of what
it proposes alone is **2.8%** -- 88 true pairs out of 3,134 judgeable --
where `fold` alone runs at 97.6%.

*(Corrected 2026-12-22. This credited the drop to the detector missing one
end of the sentence, as 0.48 x 0.25. The 871 pairs were already limited to
names it found, the 0.48 was itself wrong, and most of the gap was the
nesting above. The cause of what remains is not measured.)*

* **It still earns its place, narrowly**: 68 pairs no name signal proposes,
  7.8% of the truth set, taking the union from 36.9% to 44.7%. The cost is
  6,843 candidates, about 100 per additional true pair -- affordable for a
  cheap classifier, not for a model.

## The seven steps, 2026-12-22

Every pair and page below was labelled by Claude, reading the source
sentences, with the rule that proposed it hidden. Camille has not checked
them. The files are git-ignored: `er-pairs.json` (200),
`er-pairs-fresh.json` (80) and `new-gold.json` (11 pages) in `data/ner/`.

### The answer key, and what it says of the resolver as it stood

200 pairs: 42 same, 156 different, 2 unclear.

```
drawn from                      pairs   one thing
never compared, in a big group     30           3
joined on shared neighbours        35          18
ruled `different`                  30           6
`unsure`, a short form             40           3
`unsure`, a near spelling          25          12
within 5 words                     25           0
6 to 25 words                      15           0
```

### Chains, ranks, and `X of Y`

`cluster(weak=)` lets a neighbour match pair two lone names and makes it
earn a join between groups. `contrasted` rules two ranks or colours of a
kind `different`. `plane_of` rules a Plane of X to be X, and `referential`
no longer fires when both names carry the `of`.

```
                      before   after
largest group             37      10
pairs joined           7,324   5,291
inferred, never asked  1,180      65
on the 200:  right        23      17   of 42
             wrong        44       3
```

**The rules were written after reading those 200**, so 80 fresh pairs were
drawn from what changed and labelled blind. Leaving out 7 unclear:

```
newly joined       24 of 24 right
no longer joined   26 of 29 rightly
still joined       15 of 20 right
```

### Aliases the text states

`stated_aliases` reads "also known as" and its kin. Taking the nearest name
in the sentence was right about one time in three: a sentence says where a
thing is as readily as what it is. Requiring the name to touch the phrase,
or a bare pronoun pointing at the sentence before, leaves 22 pairs in 2.1M
words, nearly all right by eye. **It is precise and it is small.** It does
find the motivating nickname, from the real text.

### `unsure`, sent to a stronger model with the sentences

65 labelled `unsure` pairs, 15 of them one thing:

```
                 controls   said same   right
qwen2.5 7B            4/6           4       1
qwen3 14B             5/6           9       7
Claude Sonnet         6/6          16      15
```

* **Asked for a bare letter, both local models failed their controls.** A
  one-sentence reason first is what made them usable at all.
* Claude also wrote the labels, so its row may be flattered.
* **All of them have since been sent to the 14B**, which is the one that
  matters: Camille wants a book to be processed locally. 5,500 pairs are
  2,267 once spellings are folded; it called 306 `same`. On the 280 labelled
  pairs, right joins of 84 and wrong ones: 56 and 8 before, 54 and 4 using
  every answer, **60 and 8 using only its `same`**. Its `different` vetoes
  good joins, so leave those `unsure`.

### NER on 11 new pages

112 names and 22 credited people, from the second corpus, none of it seen
while tuning. A twelfth page was unreadable scan and was dropped.

```
                                      P      R     F1
GLiNER as frozen                   92.9   48.5   63.7
+ borderline spans to the 14B      82.1   82.1   82.1
+ search the book for found names  92.6   56.0   69.8
both                               82.0   85.1   83.5
both, searching all 27 books       73.6   87.3   79.9
```

The search takes capitalised names only; without that it adds `book` and
`plan`. Borderline is a mean score from 0.25 to 0.50. **Several setups were
compared on these pages**, so the choice between the close ones is soft; the
20-point gain over GLiNER alone is not. The credits page is 22 of the 134,
and without it the same rows read 72.1 and 85.5.

### Re-check of the `X of Y` change, and a fault in the rank rule

Of the 30 `different` rulings the registry disputed, 17 are now `same` and 1
is `unsure`. **But `contrasted` added new ones: disputed `different` rulings
went 30 to 42 overall.** It fires when only ONE name has a colour or rank, so
a place whose name holds a colour is split from its own short form. Some of
the 42 are the registry merging a kind with its sort. Not fixed yet: fire
only when both names carry such a word, and send the rest to the model.

## What the graph is for: individuals, kinds and placements

Camille, 2026-12-22, on creature types scored as entities:

> *"The idea here is to create a knowledge graph that the AI DM can interact
> with in order to maintain a consistent world and advance the adventure.
> Something like "This room contains two hobgoblin soldiers" is important
> information there, but story persistence isn't relevant for them."*

Claude's reading, not a ruling: an **individual** is remembered all campaign;
a **kind** is reference; a **placement** (how many of a kind, where) is a
fact about a scene. So counts and map keys are data to save before the fold
strips them, and matching should be strictest on individuals.

## The gist of a 2e encounter, by the 14B

> *"NONE of the combat statistics will map to 4e directly. The edition
> conversion requires that we get the gist of an encounter, and then the 4e
> encounter constructer can pick relevant number and level of monsters and
> reflavor (or not) to match that gist."*

12 encounters of the off-edition module. Claude wrote the key before the
model ran; accepted answers were sets where the page allows more than one.
`data/ner/gist_gold.py`, `gist_score.py`, `gist_build.py`.

```
foes found                 17 of 17   (5 extra)
count                      14 of 17
role                       12 of 14
rank                        9 of 12
how dangerous               7 of 12
fight, talk or avoid        8 of 12
```

* **Every stance error was the same way round: it said `fight`.** Four
  scenes the page says to flee, sneak past or talk through.
* It listed the captives in a prison as foes.
* About 30 seconds an encounter, one at a time.

**Handed to `cast_list.resolve`**, two faults were the builder's and are
fixed there: one line became several unrelated creatures, and the budget was
spent on the horde before its leader (`roster_line` in `drivers.py`).
*(An earlier note here said the model's theme words matched nothing. The
probe had split some of them into single letters.)*

### Second version, on ten encounters it had not seen

"Is this a fight" became its own question with a quoted sentence. Roles,
ranks and theme words come from the builder's lists. Every being is listed
with a side, and only foes are kept. The key was written first.

```
                          first 12         first 12       ten fresh
                          version one      version two    version two
fight, talk or avoid         8 of 12         11 of 12        8 of 10
how dangerous                7 of 12          9 of 12        7 of 8
foes found                  17 of 17         17 of 17       11 of 11
foes that are not               5                3              2
count                       14 of 17         16 of 17       11 of 11
role                        12 of 14         13 of 14       10 of 10
rank                         9 of 12          9 of 12        8 of 10
```

Version two was written after reading version one's errors on the first 12,
so only the last column is a test. The key is Claude's and unchecked.

* **Asking for a side works where asking it to leave victims out did not.**
* **One ambush was read as `talk`**, off a sentence about the attacker
  fleeing once beaten.
* 20 of 22 quotes are on the page. The other two are close paraphrases.
* **It ranks whole groups `elite`**, which costs double each, so three
  riders become one. A group should be `standard` unless the page says so.
* **It answers outside the word list** for some beings, and the answer is
  then dropped: a demon arrived with no theme at all.
* **Slow: 15 minutes for 32 questions**, six at a time, where the 24 of the
  run before took just over 3. The cause is not known.

Built as `story/gist.py` and `scripts/gist.py`, page by page.

### The whole off-edition module, 126 pages, 46 minutes

59 scenes and 19 fights, where the older import had 45 and 5. It loads and
walks end to end with fights skipped. **Played for real, the party dies in
its fourth fight at all three seeds tried.** Two causes:

* **10 of the 19 are not encounters.** They are chapter openings, backstory,
  lists of what is to come, a creature's habits, a garrison roll. 8 are real
  and one is the players' choice. (Claude's reading of the pages.)
* **Nobody rests.** The import writes no rest scenes, so more fights only
  means a party more worn down. All three parties entered the last fight
  with somebody dying.

Offering `summary` as a fifth stance did nothing: it was never chosen in 22
pages. **Asked as its own question** -- run from this page, or told about
beforehand -- it is right on 17 of 22, dropping 7 of the 10 false fights and
none of the 8 real ones. Not built in yet, and not tried on another book.

### Rests, and pages that only tell of a fight

Both built in. `qwen3:14b` on the desktop: now-or-about right on 19 of 22
pages, nights on 24 of 27. The book came out at 15 fights with 9 nights and
5 short rests. **The party still died in all 24 replays**, 18 of them in one
fight: a solo monster fielded with eight helpers.

### Who starts it?

Most encounters in this book are not fights. So a fight now starts by itself
only when the page has somebody attack whatever the party does. Anybody else
gets a scene to talk in, with the fight behind a choice.

* Two questions: who starts it, then a check on each attacker the first one
  names. Code drops one whose own sentence has an `if` in it.
* The page as a whole must not read as talk.
* A solo in company is an elite. A fight is ordinary unless the page's own
  words say otherwise.

| | before | now |
|---|---|---|
| right on 28 labelled pages | about 15 | 22 |
| fights the party cannot skip | 15 | 12 |
| fights behind a choice | 0 | 36 |
| replays that finish the book, of 6 | 0 | 2 |

**The labels are Claude's and nobody has checked them, and the 28 pages were
used to pick the rule.** So 22 flatters it. On 13 more pages with no attacker,
two false alarms before the talk rule and none after; those two pages helped
prompt that rule. On ten pages of six other adventures it got 7, before the
talk rule, and that was not run again.

* **Four replays die: three on one page, one on another.** The three are a
  false alarm, a page that warns the party off attacking two hundred.
* Letting only pages read as `fight` start one fixes that page and loses two
  real attackers: 21 of 28. Not built.
* **Typed lines pick the right choice 24 of 24**, on 8 of the 36 scenes, with
  the 7B: attack, ask, walk away. Played through, an attack starts the fight
  and the story carries on after it.
* The replays are silent players, so they never pick a fight.
* 21 deliberate breaks, all caught. One was missed at first and the check was
  made stricter.

### Intent: what they want, what sets them off, when they stop

Tried first, then built. Camille, 2026-12-22:

> *"I'm thinking maybe having the encounters have an "intent" that is passed
> to the DM might be useful?"*

The scenes with a choice list no characters, so the DM gets the page's first
words and nobody to play. And a being that fights "only if" keeps no record
of the if. Tried on 13 beings from 11 pages, answers written first.

* **Eight fields in one question failed.** An example in the prompt, fighting
  to the death, came back for almost everybody.
* **Three short questions work.** What sets them off: 10 of 13, one of those
  a lucky match on the wrong sentence. When they stop: 11 of 13. Same
  answers, same key, so the second try had seen the first one fail.
* **What they hide is mostly made up.** Dropped.
* **It cannot tell a real attacker from a false one.** Asked about the 12
  fights that start by themselves, it finds something for every one. The only
  safe use there: a trigger that is just "attack" means they do not start it,
  which fits one page and no real attacker.
* **The DM plays the right person in 3 of 4 scenes with it, 0 of 4 without.**
  One reply each, on the 7B, read by Claude. Without it the person spoken to
  never answers. In the fourth the page's own fight takes over both ways,
  before anybody has rolled.

**Built, and the book read again.** 35 scenes have people in them, 28 have a
trigger, and somebody whose only trigger is being attacked no longer starts
it. The goal, late arrivals and terrain are saved again.

| | before | now |
|---|---|---|
| right on 28 labelled pages | 22 | 23 |
| replays that finish, of 6 | 2 | 4 |

* Typed at 10 live scenes: the trigger starts the fight 10 of 10, walking
  away 10 of 10. **Plain talk set one off 3 times in 20**: two of the three
  on a trigger that is not something a hero does, such as looking weak.
* Some triggers are wrong readings of the page. Nobody has counted them.
* 10 deliberate breaks, all caught.

### What the players are told on arriving

#1872. An imported scene had only the raw page, so the DM's notes were shown
to the player and used in every prompt. Tried on 11 pages, secrets listed
first by Claude and not checked by anybody.

| | pages with a secret in the text |
|---|---|
| the raw page, as it was | 10 of 11 |
| the 14B writes three lines | 3 of 11, and it made up places |
| the 14B points at sentences | 4 of 11 |
| the same, then sorted by rules | 0 of 11 |

* The rules were written on those 11 pages. On 23 fresh ones the text was
  read by eye: no secret seen, but some lines are dull or of little use.
* **The model cannot check itself.** Given 4 planted secrets it caught 1.
* So no model writes any of it: the book's own read-aloud text on 17 pages,
  else sentences from the page, else the scene's title.
* The whole book, 2 minutes: 25 scenes get only the title.
* The DM's first reply on 10 pages, 14B, one each: secrets given away on 3
  before and 0 now, read by Claude.
* **Not fixed: on one page the DM still starts the page's battle by itself.**
  The person in that scene is described as fighting, which is likely why.
* 15 deliberate breaks, all caught. Two were missed at first and the check's
  sample page was made harder.

### Headings every chapter has

#1830, #1889, #1890. A chapter's recap or wrap-up became a place the party
walks into. Judged one heading at a time the 2nd-edition book gave 20 of
those. Now each heading on 3 or more pages is asked about once, with four of
its places shown together. The 14B decides; there is no list of words.

| | |
|---|---|
| standing labels found, six books | 41 of 43 |
| hand-labelled 4e headings folded | 20 of 31 sub-sections, 0 of 10 scenes |
| real names on 3 or more pages wrongly called a label | 1 of 19 |

* **Three pages, not two**, was chosen after seeing the answers: at two, 8 of
  31 real names were called a label. Most were a contents list and its chapter.
* Two bugs turned up on the way. A dropped repeat took its pages with it, and
  a heading under 12 letters could never be a scene.
* The 2nd-edition book rebuilt with all three, saved page readings reused: no
  fight or person lost, three recaps gone, three real places gained.
* **The copy on disk is rebuilt**, without the 7B: `convert.py --skeleton`,
  then `gist.py`, which now fills in the page text itself.
* **A page's answer changes with the title it is asked under.** Six pages got
  new titles. Asked again, one lost a wrong fight and one started a fight the
  page says to sneak past. So a saved answer now goes by page alone, and the
  wrong ones stay until #1871.
* Same fights and rests on the road before and after. Replays still move with
  the dice: the old copy finished 5 of 9 and the new one 4 of 9.
