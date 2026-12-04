---
name: measure-a-model
description: Measure an LLM change in this repo — controls before arms, prompts as verbatim literals, and the five ways a plausible number here is noise
---

For any change on the model path: `story/llm.py`, `story/dm.py`,
`story/beat.py`, `story/importer.py`'s brief, `scripts/ingest.py`'s
classifier, or any prompt.

Every rule here was learnt by getting it wrong first. The worked cases are
in `src/combat_engine/story/NOTES.md`.

## Before any arm runs

**A judge needs a positive and a negative control.** The first judge written
here scored a *verbatim* restatement at 6 of 12. The controls are one call
each and they are what makes the arms mean anything.

**A metric that cannot tell the two behaviours apart is not a
measurement.** Word overlap scored coverage while the arms under test
differed precisely in how much they re-worded; a word search scored a person
being *mentioned* the same as a person being put in the room. Both produced
plausible numbers and both were noise.

**A judge is not always buildable, and six tries is enough.** One question
here was attempted six ways and produced 0%, 11% and 22% on *one transcript*
by prompt wording. That is not a measurement. The instrument was deleted
rather than tuned — which is what `scripts/CLAUDE.md` demands for a check
that cannot give a stable answer — and hand-reading found the real result in
one pass.

An enum judge wants **both sides named the same way**: `"the Fighter"`
against `"somebody else"` scored 3/4 on a 7B and 3/5 on a 14B, failing
identically — the tell that the model was not the problem, because one
option was a name and the other a description and it reaches for the name.
Naming both sides: 6/6.

## Writing the prompt

**Keep a measured prompt a verbatim literal.** Never assemble one by
interpolation, `textwrap` or `dedent`.

A *reflow* is not free and it is invisible — worse than an addition, which
at least shows in a diff. Measured on `qwen2.5:7b` at temperature 0, same
classifier, two prompts that are word-for-word identical
(`" ".join(a.split()) == " ".join(b.split())` is `True`) and differ only in
where the lines wrap:

```
probe wrapping     5/5   "a rule for running the game session"
f-string wrapping  5/5   "something true in the world of the story"
```

Each is **perfectly stable**, so this reads as two different correct answers
rather than noise from either side. It happened innocently: a classifier was
measured as a literal, then shipped as an f-string interpolating two enum
values, which reflowed the paragraphs. The shipped version was unmeasured.

So: **when two runs of "the same" prompt disagree, diff the raw strings
before concluding the model is unstable.** Stable-but-opposite is this bug's
signature.

When a constant must appear in both a prompt and a schema, write it in both
and have a driver assert the prompt still names it — `graph_administration`
and `brief_agrees` do. A brief cannot read the parser, which is the whole
premise of having one, so nothing else catches it going stale.

**A prompt addition is not free either.** The clause that recovered two
dropped facts relapsed the echo five-fold. Start from a reproduction, not
from a paragraph.

## Reading the result

**A synthetic probe does not reproduce a fault this component produces** —
eight for eight. Probes are good for a quality that *varies*, not a fault
that is *rare*: the pronoun arms found 2/10 against 8/10 on whether the DM
refers to a character at all, which is real and shipped, while finding
nothing about the fault that prompted them.

**For a rare live-only fault there may be no way to tell whether a fix
worked**, and that is a reason to ship nothing rather than to ship on faith.

**One run per arm against a model whose own variance is wide is soft
evidence.** Say so. The `fan_out` measurement is the pattern: 23.7s against
26.8s median, within-arm spread of 17.9–26.3s, reported as "treat 3.1s as
soft and the direction as solid".

## Two facts about the models here

**`max_tokens` covers thinking *and* answer.** ollama keeps the chain in a
separate `thinking` field so nothing leaks into the reply, but the budget is
shared — the DM role's 200 tokens once bought 906 characters of thought and
an **empty string**. About 800 is the floor for a 14B reasoning model where
the 7B wants 200. `_ollama` raises `NoModel` naming the budget rather than
printing "The moment passes."

**A cold load is minutes, not seconds.** First call to the 9 GB model was
3m26s; warm it is 5–6s. Do not read a first-call timing as the model's
speed, in either direction.

**A bigger model is not the fix.** Measured over Tailscale against a 14B
reasoning model, same scene, same facts, same prompt: identical coverage
(15/20) at twice the latency (18.7s against 9.6s per beat). So a capability
gap here is usually structural.

## Check the model is actually there

```
curl localhost:11434/api/tags          200 in ~0.02s when healthy
```

`llm.reachable()` is the in-code version. A rule that needs a model reports
a **skip** and counts it — `affordance_match` is the pattern: `reachable()`
first, `out.skip()` with the reason, and the arithmetic still reconciles. An
instrument that needs a network goes red for the wrong reason, and a quiet
skip is not a check.

A hung suite with an ESTABLISHED connection to port 11434 is an
unresponsive model, not a slow gate: `Role.timeout` is 180s and one run sat
at 4h20m. But the model's share of a healthy `drivers` run is about **1%**,
so check the port first and the clock second — they have opposite fixes.
