# Ingest notes from the pipelines artifact, 2026-12-12

Four notes from Camille on the module-ingest half of the artifact. One is a
design ruling that contradicts an open issue; three are new gaps. The census
below was run before filing anything, because `#1796` already holds a
heading-classification design note and the premise needed re-measuring.

## The census

`scratchpad/skipcensus.py`, read-only, over the six adventures in
`modules/`. Re-runs `importer.draft` against each stored `outline.json`.

Modules are labelled `A`–`F` in the alphabetical order of their folders in
the git-ignored `modules/`. Two of the six folder slugs are fragments of
printed titles — `leaks.py` flagged them in the first draft of this file, so
the labels are not cosmetic.

```
module   pages   head  scene  phan  uncl  silent    sum    names
A          154    261     56    21   110      74    261       12
B          116     52     35     0     6      11     52        0
C          150     50     27     0     9      14     50        0
D           36     23     15     0     2       6     23        0
E           36    102     15     0    33      54    102        0
F          115     54     31     0     5      18     54        0
TOTAL             542    179    21   165     177    542       12

headings in the six outlines        542
  became a scene                    179    33%
  dropped as a repeat listing        21     4%   reported as 12 names
  listed for the converter          165    30%   reported as 103 titles
  skipped with no record            177    33%
```

The arithmetic reconciles per module, which took three passes to get right.
The first version was 83 short because `_unclassified` dedups by title and
`_dropped` returns a **set** of names.

**Page coverage** — the measure that does not double-count, since a
heading's span overlaps its children:

```
pages carrying 200+ characters, covered by some scene's range
  A    79 of  107     74%
  B    65 of   85     76%
  C    64 of   96     67%
  D    22 of   33     67%
  E    23 of   33     70%
  F    56 of   86     65%
  TOTAL  309 of  440   70%
```

**131 of 440 text-carrying pages are outside every scene's page range.**

**Two different gaps, separated:**

```
a skipped heading: is its page inside some scene's range?
  silent   inside a scene's pages  117   outside every scene   60
  listed   inside a scene's pages   98   outside every scene   67
```

* **215 skipped headings sit inside a covered page range.** The page is
  reachable; no field holds the material. That is a schema gap and `#1796`
  §5 already asks for it (`_unexpressed` per scene).
* **127 sit outside every scene.** Genuinely unreachable.

What the silent 177 are, by the rule that caught them:

| rule | n | what it is |
|---|---|---|
| `exact-list` | 130 | encounter subsections: 31 setup, 31 area features, 27 tactics, 9 development, plus synopsis and introduction |
| `prefix` | 28 | 7 map-of, 4 adventure-book, 6 "Roleplaying <an NPC>", quick-start, printable map |
| `map` | 8 | map keys and area labels |
| `cover` | 7 | the adventure's own title, and one source filename |
| `container` | 4 | area containers whose members carry their own headings |

The three biggest `exact-list` shapes are the ones that matter: area
features are terrain, tactics is monster behaviour, development is what
happens next. 98 headings of printed mechanics with nowhere to land.

## Dispositions

| note | where it went | why |
|---|---|---|
| 1. skipped headings, lore to the graph, map parser | **`#1810`** for the skipped-material census and routing; **comment on `#1795`** for the map parser | `#1796` covers *misclassified* kinds, not *skipped* ones. `#1795` already owns "nothing reads a map" and a parser is its root cause. |
| 2. entity resolution for deduping | **`#1811`** | Nothing filed. Two ad-hoc dedupers exist and both under-report. |
| 3. centre the LLM in ingest | **comment on `#1796`**, verbatim | It is a ruling, and it contradicts that issue's own closing section. |
| 4. `--validate` against `game.db` | **`#1812`** | Nothing filed. |

The 215 skipped headings that sit **inside** a covered page range went to
`#1796` §5 as a measurement rather than a new issue — that section already
asks for an `_unexpressed` list per scene and this is its size.

### Note 4's measurement

`cast_list.find_by_name` over every `FoeSpec.name` in the six converted
modules, against a `game.db` dated 2026-12-04 and not rebuilt:

```
mod     scenes  lines  resolve  miss  no name   rate
A           20     49       37    12        0    76%
B           34     77       73     4        0    95%
C           24     65       61     4        0    94%
D           10     26       23     3        0    88%
E           10     25       23     2        0    92%
F           26     62       57     5        0    92%
TOTAL      124    304      274    30        0    90%
```

Module `A` is the outlier at 76% and carries 12 of the 30 misses. It is also
the module with all 21 phantom scenes. Whether those two facts are related
is not measured.

## Note 3 is a reversal and must be recorded as one

`#1796`'s last section is headed *"And keep the structural pass
deterministic"* and argues from cost: `ingest.py` runs ~29s a page, so 75
minutes for a 154-page module, *"far too slow to sit in a drop-in path"*.
Its §2 is *"Never take a number from the model."*

Camille's note 3 is the other way round:

> *"It looks like we've taken more of a deterministic track with ingest than
> I was originally imagining. We do have access to a local LLM that has
> essentially no cost to run. I'd rather center the LLM as the ingest
> framework. Where relevant, use a fuzzy regex to directly match statements
> in the source document."*

My reading, flagged as a reading rather than a ruling: the second sentence
keeps §2's *audit* requirement while dropping its *extraction* requirement.
The model extracts; a fuzzy match against the page is what makes the
extraction checkable. That mechanism already exists and is measured —
`ingest.py`'s `ground()`, exact-first climbing to a cap, 94% recovery at two
edits with 0 of 98 false hits. So "centre the LLM" plus "ground every claim"
is not a loosening, as long as grounding is mandatory and a failed match
drops the claim.

**What this does not settle:** the 29s-a-page cost. At 440 text pages across
six modules that is about 3.5 hours per module for the structural pass. The
ruling says cost is not the constraint; it does not say latency is not. Left
open on the comment rather than decided.

## Not done

* Nothing built, nothing changed in the tree. The census script is in the
  scratchpad, not committed — it is a one-shot measurement, not an
  instrument.
* **The 7B is still untested on kind classification**, which `#1796`
  already lists as its own load-bearing untested claim. Camille's note 3
  raises the stakes on it without answering it. The 179 hand-classified
  scenes are the obvious scoring set.
* No estimate of build cost for any of the four.
* The DM half of the artifact has not been reviewed yet — Camille said that
  is coming.
