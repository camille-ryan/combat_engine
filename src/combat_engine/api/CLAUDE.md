# Wire

Engine state → DTOs → the page. `app.py` (endpoints), `session.py` (one
encounter held across requests), `day.py` (several of them in a row),
`dto.py` (what crosses the wire), `render.py` (state → what the page draws),
`hero.py`, `hero_gear.py` and `starting.py` (making a hero), `wire.py` (ids → names), `mini.py` (which parts a paper mini is made of), `naming.py` (names in the DM's text), `sums.py` (what a number in the log is made of), `terms.py` and `shorter.py` (what a square or zone does, in short terms), `dangers.py` and `hits.py` (what a danger or a trap does), `combos.py` (what goes well with the party), `warming.py` (loads a story's model early), `skilled.py` (who is best at each skill), `whose.py` (who plays whom in a fight), `asks.py` (when a power asks first: its table is the one place the cases are named), `hands.py` (who answers for whom), `crew.py` (keeping a story's heroes as a group), `picking.py` (whom an "up to N" power hits), `purse.py` (gold and XP), `choosing.py` (what a found item asks its owner), `feedback.py` (what a player says, kept in `logs/feedback/`), `readying.py` (what is made ready after a night's sleep).

Global rules are in the root `CLAUDE.md`.

## The one place the name rule is crossed on purpose

`wire.py` is the boundary where refs become printed names, reading
`localization/names.json`. It is the only component allowed to do that,
which makes it the one to be careful in:

* **Everything user-facing goes through `wire.power()`, `wire.label()`,
  `wire.printed()`.** Never read the localisation file directly.
* **`CE_NAMES=off` must serve refs instead of names**, and `api_smoke.py`
  checks it. Any new field carrying a name has to honour it.
* **A new id namespace is sometimes required, not stylistic.**
  `Wire._creatures` filters on `Health`, so `wire.id()` returns `None` for a
  trap, a zone, a conjuration or scenery. `Wire.zone()` and `Wire.thing()`
  exist for that reason; an `npc_*` id for a trap would be a lie.

## Do not recompute what the engine already decided

`render.py` holds real presentation rules — where a power may be aimed, what
each aim square would cover, where a creature may walk. The failure mode is
**painting a square the server will then refuse**, and one algorithm
produced three wrong answers at once because `render` passed its own
arguments instead of reading the engine's options.

So **build from the engine's own option list.** Every square the board
paints must be a square some option accepts, or a click resolves to an error
the player cannot act on.

The corollary bites too: `PowerDTO.squares` carries three jobs at once —
what to light, what a click accepts, and whether the row is offered — so a
display-only answer needs its **own** field (`shows`) rather than borrowing
that one.

## Rules

* **A DTO field is a contract with `web/`.** No generated client and no
  shared schema: `web/app.js` reads field names by hand. Renaming one is a
  two-component change; adding one is not.
* **Every fight asks through `hands.py`**, a single one and a story's alike, on
  anybody's turn. The fight runs on its own thread and only that one touches
  the world; a request hands it the answer and waits. **Never ask from another
  thread**: a request that waited there would wait for itself. Nothing the
  fight's thread keeps may hold the `Session`, or no fight is ever let go of.
* **Encounter setup is duplicated** between `session.py` and
  `scripts/fight.py`, with the `replay` fixtures pinning the *scripts* copy.
  Change composition in one and the other silently diverges and `replay`
  will not notice. Filed; this is the Story Engine's job.
* **The adventuring day is `day.py`, and it owns a `Party`, not a `World`.**
  A world cannot be copied — bus subscriptions close over it — so one world
  per fight is the shape, and what crosses between legs is the *wear*:
  `story.harvest` writes it onto `story.Sheet`s and `Party.rest` spends
  surges to heal them. `Session.create(party=, scale=)` is the door in.
  Camille calls this arcade mode: a user-chosen number of single combats, a
  budget multiplier each, parallel to the Story Engine rather than part of
  it. #666.
* **A day advances on an ordinary `GET`.** `Day.settle` runs from
  `/api/day/{id}`, so the page's existing poll is what closes a finished
  leg. Nothing requires the client to report that a fight ended, and a
  client that stops asking leaves the day where it was rather than half
  closed.
* **Snapshot the party through `Session.create(on_fielded=)`, never off the
  returned session.** `create` plays the monsters' turns before it returns,
  so a party read afterwards has already been shot at — which reads as the
  rest being undone.
* **`leg.status` is read twice**: as a CSS class (`style.css` styles
  `leg-won`, `leg-lost`, `leg-abandoned`) and as prose inside the chip. A
  new word has to work as both.

## Seam

* **Nothing in `src/` imports `api/`.** That is the contract, and
  `.importlinter` holds it — `check.py --only seams` asserts it. `web/`
  reaches it over HTTP.
* **Instruments do import it, and that is them doing their job**, not a
  breach: `api_smoke.py`, `browser.py`, `drivers.py` and `targets.py` all
  reach in. Count them rather than trusting a figure here:
  `grep -rn 'combat_engine\.api' --include='*.py' scripts/`.
* `api/` imports engine, content and etl — the only component that touches
  all of them, which makes it the integration point by default rather than
  by design. **Prefer pushing a rule down into the engine** over adding a
  fourth thing this layer knows.

## Checking

```
uv run scripts/api_smoke.py    play an encounter and a day over HTTP
uv run scripts/browser.py      and the page that reads them
```

**The day is checked in both, and it has to be.** `api_smoke.play_day`
asserts the server's state field by field; `browser._check_day` asserts that
`renderDay` reads those fields. The two halves were written against each
other — the day DTOs were derived from the renderer rather than designed —
so only the real page catches a field name that does not match.

**`api_smoke` starts a real server on a spare port, and both harnesses kill
it by process group.** `terminate()` on the `uv` wrapper leaves the server
running underneath, and they accumulate silently for days.
