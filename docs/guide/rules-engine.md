# Rules engine

[Back to the README](../../README.md)

This is the core: it knows the rules and decides what happens.

## Why it's hard

Most cards change the rules, and they interrupt each other. One card may say "when an enemy next to you moves away, hit it first". So moving isn't one step. Every square walked may set something off, which may set off something else.

## The design

- **Entities and components.** A creature is an ID with parts attached: health, position, gear. New abilities don't need new kinds of creature.
- **Events.** Every step is announced, such as "about to move" or "took damage". Cards listen for the moments they care about.
- **One source of luck.** All dice come from one seeded generator, so a fight can be replayed exactly. If a recorded fight plays out differently, the code changed.

## A card as code

Each card is a short function that an AI agent wrote from the printed text, one card at a time. This one is trimmed from a real fighter ability. It triggers when an enemy next to you does something risky: you step in and hit it, and it falls over.

```python
@power("p10469", cls="fighter", usage=AT_WILL, action=OPPORTUNITY,
       reach=Melee(1), attack=Attack(STR, vs=AC),
       on=Trigger(OpportunityWindow, _provoked_me, _PROVOKED))
def p10469(c: Cast) -> None:
    foe = c.trigger.provoker
    close_by_shift(c, c.dex_mod)
    if c.strike(on=foe):
        c.damage(c.w(2 if c.level >= 21 else 1), c.str_mod, on=foe)
        c.prone(on=foe)
```

The verbs, such as `strike`, `damage` and `prone`, are a small language built for this job. When a card needs something new, a verb is added, and later cards can use it.

## Being honest about gaps

A card must be complete, or carry a marker naming what it's waiting for. When that thing gets built, a check fails until the card is finished. Of 23,919 entries, 244 are still marked, about 1%.

The worst bugs here don't crash. A bonus that nothing reads looks exactly like one that works. That is why so much effort went into [checking the work](evaluation.md).

**Where to look:** [`engine/`](../../src/combat_engine/engine), [`cast.py`](../../src/combat_engine/engine/cast.py) for the card language, [`content/`](../../src/combat_engine/content) for the cards
