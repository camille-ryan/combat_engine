# A second module importer: streaming, every discard recorded

> **Correction, 2026-12-12.** This plan was titled *LLM-first* and what it
> produced is **pattern-segmented, model-classified**: one of seven
> decisions is the model's and a regex can veto it. The title was
> aspiration. `intake.py`'s own docstring now counts the split, and
> `propose.py` is the attempt at the ruling this plan claimed to follow.
> Camille's call was to keep both -- arm two as the thing to beat, arm
> three as the one that reaches the goal.

## Context

The current importer is deliberately hybrid — code splits pages and pulls the
outline, a person supplies the judgement. That does not reach the stated goal,
*"drop in a module from any edition (or system) and have a local llm parse it
to a playable state"* (`#1796`). Three things force a parallel system rather
than an edit:

1. **The deterministic-first ruling is reversed.** Recorded verbatim on
   `#1796` today: *"I'd rather center the LLM as the ingest framework. Where
   relevant, use a fuzzy regex to directly match statements in the source
   document."* The existing importer is built on the opposite premise.
2. **Discards are unrecorded.** Measured today: across six adventures, 542
   outline headings produce 179 scenes (33%), and **177 are skipped with no
   record at all** — `not_a_scene` drops them before `_unclassified` is
   written, so the only inventory excludes the headings the code is most
   confident about, including every map (`#1810`). 309 of 440 text-carrying
   pages (70%) fall inside some scene's range.
3. **Nothing is playable until a person finishes.** `importer.draft`'s output
   has never loaded — it writes `"foes": []` and `"primary": []`, which trip
   `module.py:2699` and `:2315`.

The old importer is **not modified**. Both can exist for one adventure and be
scored against the same `pages/`.

## What the measurements changed

An adversarial review ran the real loader and the real runner. Three results
rewrote the design, and they are the reason this plan is not the obvious one:

* **A thin scene emits zero lines and takes 5 ms.** `scene.seen` is
  `sets or brief`, both empty (`module.py:1340-1347`); `_roleplay` returns at
  `run.py:1216`. 542 thin scenes are consumed in under a second — faster than
  one 4.5s model call. And the end is terminal: the frontier scene has no
  exit, `next_of` returns `""`, `campaign.ended = "module"` is set **only on
  the transition** (`run.py:3549`) so it can never be relabelled, and the next
  `step` raises `SystemExit` (`run.py:3301`). **So a walkable skeleton cannot
  hold the party and "enrich ahead of them" is impossible without a gate.**
* **The deterministic pass is ~3 seconds, not 20.** Open + outline 0.2s, full
  text extract 2.3s over 150 pages, `read_outline` 0.49s. The whole
  sixty-second budget is available for model work. The only thing that can
  blow the minute is a cold model load — 30s for the 7B, **3m26s** for the
  9 GB model (`llm.py:168-170`).
* **190 of 542 heading ids collide (35%)**, and the colliders are `setup` ×20,
  `features-of-the-area` ×20, `tactics` ×17, `conclusion` ×10. Those are
  sub-blocks of one encounter, not scenes. `importer._slug` has no dedup and a
  duplicate id is fatal (`module.py:2844`).

## The design

### 1. The skeleton is complete, legal, and deliberately un-walkable

`module.py`'s `parse()` accumulates ~150 checks into one `problems` list and
raises if any fired (`module.py:2992-2993`). There is no warning level and no
partial return. So the skeleton is a *complete, valid, thin* module from
second three, never a partial one.

* **Every scene is `roleplay`.** It is the only kind that loads contentless —
  `combat` needs a foe (`:2699`), `skill_challenge` a complexity and a primary
  (`:2297`, `:2315`), `puzzle` a block (`:2274`), `vignette` a block
  (`:2561`). `rest` loads and is **unsafe**: `run.step` would heal the party
  and advance `campaign.rests` (`run.py:3384-3414`). `roleplay` is inert —
  `counts_toward` returns 0 and `_roleplay` early-returns.
* **No truthy defaults.** The per-kind forbidden-field test is
  `if raw.get(name)` (`module.py:2766-2768`), a truthiness test. `"foes": []`
  and `"complexity": 0` pass; `"readiness": "ready"` is **refused**. The
  writer must omit, not default.
* **Ids are deduped deterministically** with a suffix, assigned once, and
  **immutable** — `visited`, `cleared` and `recalled` all key on scene id.
* **Sub-block headings are not scenes.** `setup`, `tactics`, area features and
  `development` become fields on their encounter scene. This is both the id
  fix and the semantic one: they are 130 of the 177 silent drops in `#1810`.

### 2. The frontier gate is what holds the party

An exit into an unenriched scene is **withheld**, and the withholding is
printed. Pacing comes from enriched content, not from the skeleton: one
enriched roleplay scene is up to `MAX_BEATS = 6` beats (`module.py:614`) at
roughly 3 companions + matcher + DM per beat ≈ 2–3 minutes of model time,
against ~10–30s to enrich one scene.

**The central bet: the enricher needs ~1/6 of the server to stay a scene
ahead, for a ~15–20% beat slowdown.** It is stated here so it can be measured
first and the plan killed if it is wrong.

### 3. Enrichment has five hard rules

Each one is a measured hazard, not caution:

| rule | why |
|---|---|
| **`kind` is set at enrichment and never after the scene is played** | promoting roleplay→combat means the party `visited` a fight they never fought, `cleared` is empty, and `counts_toward` never paid its credit |
| **mirror the per-kind forbidden-field table** | enriching a roleplay scene with `terrain: ["rough"]` because the page says rubble is a **fatal** refusal (`module.py:2704-2768`) |
| **never add a timeline entry** | `clock` is `len(visited)` (`save.py:400-409`); an entry with `when: 3` added at scene 40 is immediately due, and `_due` *replaces* the scene's exit (`run.py:3509-3512`) |
| **append exits, never prepend, and keep the chain edge forever** | `next_of` takes `exits[0]` (`module.py:1548-1550`); removing the document-order edge can orphan a scene, which is fatal (`:2912-2914`) |
| **`module.parse()` the candidate before the rename, keep last-known-good** | one bad enrichment anywhere makes the whole module unloadable; atomic rename protects against a half-written file and not against an invalid one |

### 4. One swap point, and four references to rebind

The only quiet moment is in `run.step` after `campaign.scene = made.next_id`
(`run.py:3548`). Everything inside a beat is off limits. The swap must rebind
all four holders, or two modules go live:

* `scripts/play.py:461-463` — the loop local, which also holds a `Scene`
  across the boundary
* `scripts/play.py:453` — `dm_mod.DM(module=module)`
* `api/story.py:57` — `Story.module`, read by `state()` on the request thread
  while the worker thread is in `run.step` (`api/session.py:97`)
* `run._CANON` — **memoises the `None` sentinel** (`run.py:1164-1171`). With
  the graph still being written, the first roleplay scene caches `None` for
  the life of the process and the canon layer is dead all session. Needs
  explicit invalidation.

`Module.scene()` is a bare dict index and raises `KeyError`
(`module.py:1537-1538`), so a lost or renamed id crashes `run.step` and
`state()`.

**And freeze `dm.digest`.** It sits in a `cache_control: ephemeral` prefix
(`dm.py:213-222`) and its own docstring says anything volatile there
invalidates the cache every turn. At 542 scenes that is ~10k tokens per turn.
Render it from ids and kinds only, or freeze it at campaign start.

### 5. Contention: the existing busy signal means the opposite

There is exactly **one** lock in `src/combat_engine/` (`api/day.py:311`) and
none in `story/`. `Turnstile.busy` is True only while *parked waiting for a
human* (`api/session.py:81-83`) — the one window where the GPU is idle. The
real working signal is `self._thread.is_alive()` (`:76`) and nothing reads it.

Worse, the idle window is already claimed: `beat.py:2073` starts
`llm.start(companions)` precisely to overlap companion generation with typing,
and blocks on it at `:2084`. An enrichment call landing there extends the beat
directly, linearly (`llm.py:22-27`).

So: **yield at the scene boundary only, one call in flight, hard cap.** The
`ingest` role is pinned to the 7B via `saves/<campaign>.roles.json`, which
needs no code change (`llm.py:91-118`, `:184-224`). *Unverified:* pointing it
at a second model on the same GPU may force evict-and-reload per request —
cheap to measure, expensive to assume.

### 6. Every discard is a record

Append-only `discards.jsonl` — what was dropped, page and heading, which rule
dropped it, and the evidence that rule matched. Precedent is
`run.record_scene` (`run.py:155-156`). **The instrument reports a discard with
no reason as a defect**, which is what makes "good reason" checkable. Same
discipline as `graph.from_dict`, where an unreadable `source` is refused
rather than defaulted.

Grounding stays mandatory: the LLM extracts, `ingest.ground()`'s climbing
fuzzy match makes it auditable (94% recovery at two edits, 0 of 98 false hits),
and a claim that will not ground is a **discard with a reason**, not a stored
fact. That is what keeps "centre the LLM" from being a loosening.

### 7. Paths, because the obvious ones collide

`run._canon` reads exactly `modules/<id>/graph.json` and `ingest.py` writes
exactly that with a full overwrite. The new arm must write a subdirectory
**and** `_canon` must take a path, or the arms clobber each other and "graph
nodes as the authority" is false in play.

```
modules/<id>/
  pages/ outline.json      shared, unchanged
  module.json              OLD arm only, untouched
  graph.json               OLD arm only, untouched
  v2/graph.json            NEW arm: people, places, scenes -- the authority
  v2/graph.jsonl           append-only, folded at a checkpoint
  v2/module.view.json      generated; what run.step loads
  v2/discards.jsonl        every drop, with its reason
  v2/build.jsonl           the build's own progress log
```

## Step 0's verdict: both gates pass

Run on 2026-12-12, before the rest was built.

### (a) The 7B can classify a scene kind from its body

170 real sections with a readable body, scored against the six hand
conversions' own kinds. The corpus is **72% `combat`**, so accuracy alone
flatters any arm — Camille's call was to use MCC, whose useful property is
that a constant predictor scores exactly 0, putting the class imbalance
inside the number instead of beside it.

```
                        accuracy       MCC
baseline, always combat      72%    +0.000
the arm                      82%    +0.612
negative control             54%    -0.025
```

The negative control is bodies shuffled against labels; at −0.025 the
harness is not leaking. Positive control 4/4 on invented sections that say
what they are. MCC was checked against four analytic cases first — perfect
+1.000, constant 0.000, perfect inversion −1.000, and a hand-computed
binary to six decimals. No sklearn in the venv, so there is no independent
library cross-check.

Per class, the useful part:

```
kind                n  recall    prec      F1     MCC
combat            122    89%    92%    90%  +0.661
roleplay           37    65%    67%    66%  +0.564
skill_challenge     9    67%    86%    75%  +0.744
rest                2   100%    40%    57%  +0.627
puzzle              0      -      -      -   0.000
```

**`skill_challenge` has the highest per-class MCC**, and it is the kind the
heading patterns got wrong seven times across these six modules — which is
the case `#1796` §1 opened over. `rest` at n=2 and `puzzle` at n=0 support
no claim either way; `puzzle` is never correct here and was guessed 4 times,
so offering it in the enum costs false positives and gains nothing
measurable on this corpus.

The dominant error is `roleplay`↔`combat`, 19 of 30 mistakes. **The roster
guard absorbs an estimated 92% of the dangerous direction**: only 3 of 38
true-roleplay scenes state a roster the page can ground, while 85% of real
combat scenes do, so a roleplay scene misread as a fight almost never has
the roster the enricher requires before it will change `kind`.

### (b) Background enrichment costs about 11% of a beat

The blocked A/B could not answer and said so: at n=6 the move was +1%
against 20% drift between the two controls, and at n=24 it was −3% against
**49%** drift, with the second control slower than the first both times.
That is a monotonic slowdown over the session, not noise, so the arms were
re-run **interleaved in alternating blocks** and compared pairwise.

```
beat alone        median   2.00s   n=35
beat + enricher   median   2.22s   n=35
baseline drift, clean arm           -1%
PAIRED move, block vs its neighbours  +11%
  per block: -14%, +18%, +3%, +11%, +19%, +21%, +3%
enrichment calls landed               68
```

**+11%, under the 15–20% the plan bet on.** The pooled medians read +1% on
the first paired run and the paired statistic read ~+10% on the same data:
with the clean blocks spread across a rising baseline, drift lands in the
denominator and hides the effect.

Soft evidence, and the caveats matter: one run, a model whose own variance
is wide, and a **1,200-character** section. A real section runs to 6,000
and cost ~13s a call when measured over the corpus, against ~1.3s here, so
a long section will contend considerably harder than this measures.

## Staging

**Step 0 — kill or confirm, before any code.** Two read-only measurements.
(a) Score the 7B's heading→kind classification against the 179
hand-classified scenes in the six converted modules; `kind` is final at
enrichment, so this is the load-bearing judgement and
`plans/20261212-ingest-notes.md` already names it untested. (b) Time one
enrichment call while a beat loop runs, against the 15–20% budget. **If either
fails, stop and report rather than proceeding.**

**Step 0a — ~~fix `Campaign.without` first~~. DONE, in `#1816`.** It was
declared, read and written by `run.deprive`, and carried in neither
direction by `to_dict`/`from_dict`, so a party three days thirsty reloaded
as one that had never gone without — 56 hours became 0. The deprivation
clock no longer resets: `save.py`'s own comment records the field-by-field
diff that found it alone, 25 declared against 24 carried, and a round trip
of `{"water": 56, "food": 12}` comes back intact.

**Nothing is blocked on this step.** Verified 2026-12-14 rather than
assumed; left in place rather than deleted so the next reader does not
re-derive it.

**Step 1 — the skeleton alone. No LLM, no streaming.** A `module.view.json`
that *loads* for all six adventures, which `importer.draft` has never done:
every scene `roleplay`, no truthy defaults, deduped ids, document-order
chain, sub-blocks folded into their encounter, and a `discards.jsonl` line for
every heading that did not become a scene. Success: `play.py --validate`
passes on all six and `play.py --play` walks the whole skeleton. Independently
useful — it is `#1810`'s census with a loadable artefact — and it proves a
542-node skeleton is legal with zero model cost.

**Step 2 — the frontier gate, before any enricher.** Enrich one scene by
hand, point `start` at it, and show the party held there for 2–3 minutes
while 541 thin scenes sit untouched ahead. If the party cannot be held,
streaming is dead and the honest answer is a fast background import with a
progress screen.

**Step 3 — the swap.** `parse()`-before-rename with last-known-good, the one
swap point, all four references rebound, `_CANON` invalidated, `digest`
frozen. Driven by a script that rewrites the file — no enricher yet.

**Step 4 — the enricher.** Yielding only at the swap point, one call in
flight, graph written append-only with atomic rename.

**Step 5 — the comparison harness.**

## Verification

| metric | how |
|---|---|
| time to playable | wall-clock drop → first beat, recorded in `build.jsonl` |
| page coverage | share of 200+ char pages inside some scene's range; baseline 309 of 440 (70%) |
| fidelity residue | `converted.py`, which needs a **`--file`** flag — it hardcodes `MODULES/<id>/module.json` (`converted.py:440-448`) and cannot see a view file. The skeleton must also keep `_pages` in the exact `"lo-hi"` shape it parses (`:343`) |
| discard justification | share of `discards.jsonl` lines carrying a rule and evidence; a bare drop is a defect |

Comparison follows `beats.py --compare A.json B.json`: one JSON of counts per
arm, then hits/asked per side, a `move` percentage, a *"soft, one side too
thin to compare"* guard, and separately every case whose count changed so one
occurrence is not swallowed by a large denominator.

**The baseline carries digests and `A`–`F` labels, never names.** The metrics
are computed over the git-ignored `modules/`, and `leaks.py --modules` tests
scene and npc names in tracked files. Two precedents: `beats.py:510-514`
records its own docstring being caught, and this morning `leaks.py` flagged
two of the six folder slugs in a plan file, which is why that census is
labelled `A`–`F`. All per-case output goes to git-ignored `logs/`.

Register in `check.py` as `paused="needs modules/"` — the same treatment
`converted.py` and `beats.py` already have, since both need the git-ignored
tree and every legitimate conversion edit moves every figure. The *mechanism*
can be gated only against a committed synthetic fixture, the way
`scripts/fixtures/modules/sunken-mill.json` is ours and invented.

Per-commit gate for this component: `--only
seams,leaks,leaks-modules,specs,cited,play,play-god,docs` plus
`drivers --tries 40`. No audit — `story/` is exempt and that is measured
(`#1775`).

## Critical files

* `src/combat_engine/story/module.py` — the loader's refusals, the per-kind
  forbidden-field table, `Module.scene`, `next_of`
* `src/combat_engine/story/run.py` — the swap point, `_CANON`, `_due`
* `src/combat_engine/story/save.py` — `to_dict`/`from_dict`, the `without` bug
* `src/combat_engine/story/dm.py` — `digest` and the cached prefix
* `src/combat_engine/story/importer.py` — `_slug`, `draft`, `read_outline`,
  read for reuse and left unmodified
* `scripts/converted.py` — needs `--file`
* new: `src/combat_engine/story/importer2.py` (or a package), a
  `scripts/` entry point, and the comparison instrument

## First action on approval

Copy this plan to `plans/20261212-streaming-import.md` per the repo
convention, then run Step 0. Nothing else is committed until Step 0 returns a
verdict.

## Not decided here

* Whether a second model on one GPU forces evict-and-reload. Measure before
  relying on the separate `ingest` role.
* Whether module `C`'s non-monotonic outline pages (labels as in `plans/20261212-ingest-notes.md`) mean document order is
  unusable as the chain for that module specifically.
* Whether the discard ledger belongs to this system or satisfies `#1810`
  directly — they overlap and should not be built twice.
