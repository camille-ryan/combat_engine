# The graph as the structure, not a side-car

Camille's ruling, 2026-12-12, verbatim:

> *"ok I think I do want to enforce a graph that is more generic to other
> kinds of campaigns. Actually have nodes for people and locations, and
> scene will be another node that occurs at a location and includes
> characters."*

This follows `#1814` (per-place memory is keyed on `scene.id`) and `#1815`
(nothing is ever *sometimes* present). It is the larger of the two shapes
`#1814` left open, and it is also the representation `#1796`'s drop-in goal
wants, because a 4e-shaped `Scene` does not travel to another system and a
graph of people, places and occasions does.

## Where the two structures sit today

They are genuinely two, with no edge between them.

| | authority | lives in | carries |
|---|---|---|---|
| `Module.scenes` | the runner | `modules/<id>/module.json` | `dict[str, Scene]`, the authored occasion and all its mechanics |
| `Graph.entities` | retrieval and the DM prompt | `modules/<id>/graph.json` + `saves/<m>.told.json` | `Entity` with `facts` and typed `links` |

`Module` holds `scenes`, `cast`, `quests`, `timeline`, `flags` — and **no
places**. `Graph.KINDS` already includes `"place"` and `RELATIONS` already
includes `"based_at"`, both with zero readers (`#1814`).

**The two-layer loader already exists in play**, which is the single most
useful thing about the current state. `run._canon` loads the setting layer
from `modules/<id>/graph.json`; `run._told` loads the campaign layer from
`saves/<module>.told.json`. They are deliberately never merged on disk, so
an invention at one table cannot reach another's world.

## The production surface is small; the gate cost is not

Readers of `module.scenes` or `module.scene()`:

```
scripts/drivers.py   88
scripts/play.py       5
story/run.py          3
story/dm.py           2
scripts/rebeat.py     2
story/module.py       1
api/story.py          1
```

So **12 production call sites** and 88 in the rule suite. The work is not
the runner; it is `module.py`'s schema and validator, and then every
assertion in `drivers.py` that names a scene id.

## Four hazards, each already paid for once in this tree

### 1. The name index is the thing the graph exists for, and scenes will collide with it

`Graph.find` is exact after folding, and `index` is a single
`folded name -> entity id` map. The whole value is that a near miss returns
`None`, because *"I never met him"* has to be a true answer rather than an
invented biography.

A scene is almost always named after its place — a heading like
*"Encounter 3: <the place>"* — so adding scene nodes to the same index means
`find("<the place>")` can resolve to **the occasion instead of the
location**. That is not a degraded answer; it is the one failure mode this
layer was built to refuse.

**So scene nodes must not claim a name key**, or `index` becomes
kind-scoped. This is the first thing to decide and the cheapest to get
wrong.

### 2. A `Fact` is evidence; a scene is mechanics

Every `Fact` carries `source` in `("page", "earned", "invented")` and, for
a page fact, a quote validated against the page and replaced with the
document's own span. `Scene` carries `foes`, `complexity`, `exits`,
`grants`, `exposure`, `without`, `hours`, `on_success` — none of which is a
quotable claim about the world.

Forcing those into `facts` would launder authored mechanics as canon with no
quote behind them, which is exactly what `graph.from_dict` refuses a
provenance for. **The scene node needs a typed payload beside `facts`, not
instead of them.**

### 3. A scene's definition is setting; its state is campaign

This is the split that actually resolves `#1814`, and it falls out of the
two layers rather than needing a new mechanism:

| | layer | today |
|---|---|---|
| the scene as written, its place, its cast | setting, read-only in play | `module.json` |
| what died here, what lore was rolled, who was met | campaign, grows | `Campaign.cleared[scene.id]`, `recalled` as `<scene>:<fact>` |

Moving the second column onto the **place** node in the campaign layer is
the fix: two scenes at one inn share the inn's state because they share the
node, and `#1814`'s silent reset stops being expressible.

### 4. `Campaign` is hand-serialised

A field written in `to_dict` and not read in `from_dict` resets silently on
every load. `Sheet` round-trips through `asdict` and does not have this
problem; `Campaign` does. Any state that moves out of `Campaign` and into a
graph layer has to be removed from both halves in the same commit.

## What is cheap

* **`RELATIONS` is a vocabulary, not a closed set.** `occurs_at` and
  `features` can be stated with no refusal change — `from_dict` briefly
  refused unknown relations and that was reverted on the reasoning that an
  unknown relation launders nothing.
* **`place` is already a `KIND`.** No vocabulary change for locations.
* **`derive()` already builds unlabelled edges** from co-occurrence in a
  grounded quote, 207 edges over 75 of 99 entities on one module. A labelled
  `occurs_at` is a second pass that must come from the page or the module,
  not from co-occurrence.
* **The campaign layer is already loaded, written and separated in play.**

## Staging

Each stage is independently shippable and leaves the tree playing. **Stage 1
alone closes `#1814`.**

### Stage 1 — places exist and a scene names one

* `Scene.place`: an optional place id. Empty keeps today's behaviour exactly,
  so every converted module plays byte-for-byte what it plays now.
* `Module.places`: the place nodes, or they live in the graph layer and
  `Scene.place` is a graph id. **This is the first open question below.**
* Key `cleared` and `recalled` on `scene.place or scene.id`. One derivation
  change each, and the fallback is what preserves the six existing modules.
* Gate: `--only seams,leaks,leaks-modules,specs,cited,play,play-god,docs`
  plus `drivers --tries 40`. No audit — `story/` is exempt and that is
  measured (`#1775`).
* Proof owed: a two-scene-one-place fixture where the dead stay dead. That
  is the reproduction `#1814` is filed without.

### Stage 2 — people are at places

* `based_at` gets its first reader: an NPC's presence in a scene can come
  from the place rather than from the scene's own `npcs`.
* `Npc.unseen` stays a reveal. A *persistent* inhabitant is a place edge; a
  *random* one is `#1815` and is not in this stage.
* Hazard: a cast list is an invitation. Supplying the party roster took
  party members named per reply from 0.72 to 2.67 against a prompt forbidding
  it twice. So an inhabitant pulled in from a place must be subject to the
  same withholding as `Npc.hides` — absent means **not in the prompt**.

### Stage 3 — the scene is a node

* `Module.scenes` stops being the authority and becomes a view over scene
  nodes, with `occurs_at` and `features` edges.
* The typed payload from hazard 2 is where the mechanics live.
* This is the stage that costs `drivers.py`'s 88 sites, and the one to do
  last or not at all — stages 1 and 2 deliver the behaviour Camille's ruling
  asks for, and stage 3 is the representation. **Worth deciding explicitly
  whether the representation is wanted for its own sake.**

## Open questions for Camille

1. **Do places live in `module.json` or in `graph.json`?** The module file is
   authored and validated with no database; the graph file is built by ingest
   and carries provenance per fact. A place the author writes and a place
   ingest discovered are the same node from the runner's side and have very
   different trust.
2. **Should a scene node share the name index with people and places?**
   Hazard 1. My recommendation is no, and that `find` stays person-and-place
   only.
3. **Is stage 3 wanted on its own merits**, given stages 1 and 2 deliver the
   behaviour? It is the largest cost in the plan by a wide margin.
4. **Does `visited` become a count per place?** A party that has been to the
   inn three times is a different question from a party that has played three
   scenes.

## Not done

* **Nothing built.** This is a design note, not an implementation.
* **No estimate.** Stage 1 is small; stage 3 is `drivers.py`-sized and I have
  not counted what fraction of its 88 sites are load-bearing assertions
  versus incidental scene lookups.
* **No check of whether a place can be derived for the six converted
  modules.** If it cannot, `Scene.place` ships empty everywhere and stage 1
  is machinery with no data — `#1810`'s map and area headings are the likeliest
  source and that is unproven.
* **The two-scene-one-place reproduction is still unwritten**, so `#1814`'s
  central claim remains read off the key derivations rather than observed.
* Nothing here addresses `#1815`'s random presence beyond noting where it
  would attach.
