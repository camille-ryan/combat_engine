# Four steps: fix grounding, then rebuild arm three

The four from the planescapeRAG read. Ordered by dependency — the grounding
work comes first because arm three leans on it.

Local models only. No paid API, which is the lesson that project was
imported with.

## Step 1 — Fix `ground` to return the source's own span (#1819)

`ground` returns a slice of the *folded* page, so every stored quote is
silently re-punctuated. Reproduced; the docstring claims the opposite.

1. **Re-measure the negative control first**, against the current code, so
   there is a before. 0 of 98 false hits is the number that must not move.
2. Build the pattern from the folded quote; search the **original**
   document case-insensitively; return that span.
3. Re-measure: negative control first, then the recovery curve. The knee
   was at 2 edits against a folded haystack and may move, because
   punctuation now costs an edit it did not cost before.
4. Report both curves side by side. If recovery drops, say by how much.

Verify: the stored span is `in document` for every hit. That is the whole
claim and it is one assertion.

Gate: `--only seams,leaks,leaks-modules,specs,cited,play,play-god,docs` and
the named story drivers from `check-story-change`.

## Step 2 — Adopt the anchored, elision-tolerant match

Camille's technique, already written up with a tested implementation in the
`ground-extracted-text` skill (`reference.py`).

1. Anchor first and last word exactly, budget edits for the middle.
2. Split on ellipsis; glue segments with a **bounded** wildcard.
3. `\s+` between words, never a literal space — a PDF-split page has line
   breaks mid-sentence.
4. Keep the 12-character floor and the climbing budget.

Verify: the eight cases the skill was tested on, plus the negative control
flat zero. Do not keep a recall gain that moves the control off zero.

Gate: as step 1. Same file, so land steps 1 and 2 together if that is
simpler — they are one edit to one function.

## Step 3 — Rebuild arm three as propose-then-adjudicate

Arm three asks the model to *find* section boundaries and gets 1 of 7. The
pattern from planescapeRAG is the inverse and matches what this tree has
measured: free judgement 1 of 3, matching a closed list 3 of 3.

1. **A generous candidate finder**, typographic and publisher-independent:
   short line, title case, line-initial, followed by prose. It may be
   wrong often — a false positive costs one model call, not a lost scene.
2. **The model rules on each candidate** from a closed action set —
   `not_a_heading | scene | subblock | reference` — plus the kind when it
   is a scene. Never "find the headings".
3. **Ground every accepted heading** against its page. A heading the page
   does not contain is refused.
4. Keep the outline and `kind_of` as **counted controls**, never gates.
5. Keep a second finder with a different bias if the first misses a class;
   that project found its two mechanisms complementary rather than
   redundant.

Verify: boundaries found over a fixed page range, against a **hand-labelled**
truth set for that range — not against the outline, which on the measured
range is mostly sub-block noise: of its 15 headings, one encounter
sub-block heading repeats four times and the area-features heading
twice. One chapter labelled by hand is enough.

Gate: as step 1, plus `frontier_gate`.

## Step 4 — An entity-resolution verifier (#1811)

Two ad-hoc dedupers exist and both under-report. That project's answer: a
fuzzy-pair verifier that sees both descriptions and decides same-or-
different, which catches what edit distance cannot.

1. Candidate pairs by cheap normalisation — fold case, accents, a leading
   article, then edit distance.
2. The model decides per pair, from a closed set, shown both sides.
3. Keep the loser as an **alias**, never discard it, so a wrong call is
   recoverable.
4. Report occurrences, not unique names — the under-reporting half of
   #1811 is a separate one-line fix and can land first.

Verify: the under-reporting fix is exact (21 removed must print as 21).
The verifier wants a hand-labelled pair set, including at least one pair
that is genuinely two things with near-identical names.

Gate: as step 1.

## Standing rules for all four

* **Scope is per-step.** Nothing here needs the full drivers suite unless a
  step adds a drivers rule, which is the one case that does.
* **Every measurement states its control.** A recall number with no
  negative control is not a measurement.
* **A model's claim is grounded or discarded with a reason.** No third
  option.
* Load `ground-extracted-text` before touching `ground`, and
  `check-story-change` before gating anything under `story/`.
