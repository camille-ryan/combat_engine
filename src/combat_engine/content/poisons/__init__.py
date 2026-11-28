"""The seven heroic poisons a character can put on a weapon. #1452.

One row per printed dose, keyed on its own `poison` table ref -- `x4_1`,
`x4_2` -- which is the shape `content/diseases` uses and for the same
reason: the dispatcher runs the right row off the ref with no lookup
table.

## How a row here is reached

`c.apply_poison(bite)` coats a weapon and runs `bite(ev)` on the next hit
with it. These rows **are** that bite: `i2061p2` reads which dose is in
the gloves, hands the coated weapon a `bite` that uses the dose's row
against whoever was hit, and spends it. So a poison is not a power the
character "uses" -- `action=ActionType.NONE` and no declared trigger,
like a disease -- and the attack it makes is the dose's own, not the
character's.

**`target=ONE_CREATURE` and not `NO_TARGET`, which a disease uses.** A
disease happens to the creature carrying it; a poison **attacks** one
creature, which is what its printed Attack line says. The first draft
copied the disease header and `dsl.use` then refused every row outright:
it computes no targets for a `NO_TARGET` row, so an explicit
`targets=[victim]` was ignored and the body found `c.target` empty.
Measured -- `usable` answered True and `use` returned False, which is the
hardest shape of this to read.

**The attack bonus is the printed one and is not derived.** A poison's
`+8 vs. Fortitude` is a property of the poison, so `Attack(printed=)`
carries it and nothing scales it against whoever is carrying the vial.
That is the whole reason these are rows rather than a table of riders.

## Scope: seven of nineteen, and the test is delivery

`game.db` holds 19 printed doses and 11 are heroic. Four of the eleven
**cannot be put on a weapon** and are deliberately not declared, which is
the rule `content/diseases` sets -- a row nothing can give a character is
worse than a gap, because the audit cannot tell a wrong row from an
unreachable one:

* `x4_5` -- *"can be delivered only by way of food or drink"*, and its
  first attack is `2d6` **minutes** after the victim consumes it
* `x4_14` -- *"works only when it is inhaled"*
* `x4_19` -- applied to food or a gallon of liquid; the attack is a round
  after consuming
* `x4_18` -- *"is an ingested poison"*, attacking five minutes after a
  dose is consumed

Each of those four has no moment inside a fight at all, so there is
nothing for a body to do and no board that could pose one. The eight
paragon and epic doses are out of band for a different reason --
`etl/build.py` caps powers at level 10.

## Two clause shapes, both already in the tree

**"Save ends both" is one effect, never two.** A hold and its ongoing
damage hang on a single `c.condition(..., ongoing=)`, because two effects
would hand the victim two saving throws against one printed sentence.

**"X instead of Y" replaces and does not add.** The escalation chain ends
the standing hold and re-lays it with the worsened condition, carrying
the ongoing damage forward -- `monsters/level_07.m108a0` is the worked
precedent and prints the identical structure. `c.worsen` is the *other*
shape, for "the target is **also** dazed", and is wrong here.
"""


import inspect
from functools import cache
from typing import Any


@cache
def _poison_attackers() -> frozenset[str]:
    """Every row whose own attack is a poison's, by ref.

    Two families, because the tree has two and they look nothing alike:

    * the seven doses **here**, keyed on their `poison` table refs
      (`x4_1`, `x4_2`), which carry **no keywords at all** -- their cards
      print "Poison" as the item *category*, not on a keyword line, so
      declaring `Keyword.POISON` on them would make `keywords.py` report a
      keyword the page does not print;
    * the item blocks that coat a weapon -- `i715p1`, `i3312p1`,
      `i2591p1` -- which make their secondary attack inside the `bite`
      they hand `c.apply_poison`.

    Membership took three attempts and the two rejected ones are worth
    recording, because each was wide in a way that pays the bonus on an
    attack the card does not mean and **raises nothing**:

    * **`Keyword.POISON`** -- 609 rows, including every monster whose
      breath is poisonous. The card means *a dose's* secondary attack, not
      any attack that happens to be poisonous.
    * **calls `apply_poison`** -- 30 rows, and still wrong: it catches the
      *installers*. `p971` coats a weapon **and makes its own attack**, as
      do four monster rows, so their primaries would have qualified.

    What is correct is the installer that attacks **nobody itself**: a
    coating row is `target=SELF`, its body makes no attack of its own, and
    the only `c.attack` carrying its ref is the one inside the `bite`. So
    any attack context naming it *is* the secondary attack, by
    construction rather than by a test.

    By module for the first family rather than an `x4_` ref prefix,
    because a prefix is a guess about naming where a module is a
    structural fact.

    Computed on first call rather than at import: `dsl.REGISTRY` is still
    filling while this package is being imported, and a frozenset built
    then would be missing most of the tree. That is the mistake
    `loader`'s own docstring warns about.
    """
    from combat_engine.engine.dsl import REGISTRY

    # `__name__` itself, which is this package. The first draft wrote
    # `__name__.rsplit(".", 1)[0]` -- the PARENT, `combat_engine.content`
    # -- and every row in the tree starts with that, so the set came back
    # at 23,893 of 23,896 and the gate would have paid the bonus on
    # anything. Caught by printing the size, which is the only reason it
    # did not ship: an over-wide frozenset raises nothing.
    here = __name__
    out = set()
    for ref, row in REGISTRY.items():
        mod = getattr(row.body, "__module__", "") or ""
        if mod.startswith(here):
            out.add(ref)
            continue
        try:
            src = inspect.getsource(row.body)
        except (OSError, TypeError):
            continue
        if "apply_poison" not in src:
            continue
        # The installer must attack nobody itself -- see the docstring.
        # `Target.side`, which is `"self"` on a coating row and `"enemy"`
        # on `p971`. The first draft read a `who` attribute that does not
        # exist, so `getattr(..., "")` returned the default and every
        # installer passed -- a gate widened by a typo, silently.
        aim = getattr(row, "target", None)
        if aim is not None and getattr(aim, "side", "") == "self":
            out.add(ref)
    return frozenset(out)


def secondary_poison(ctx: dict[str, Any]) -> bool:
    """Is the attack this context describes a poison's own secondary attack?

    `f1307` is the card: *"if you hit with this exploit, you also gain a +2
    bonus to the attack roll for any secondary poison attack"*, written
    into `p917` and `p1758` under `#550`'s convention.

    **The context already says it and no engine key was needed.** Measured
    on a board: swinging a coated weapon produces two attack contexts, and
    their `power` keys are `'mba'` for the blow and `'i715p1'` for the
    dose's own attack. So the primary and the secondary are already told
    apart by whose power is swinging, and the primary is excluded by
    construction rather than by a second test.

    That is also the arm's own negative control: a gate that accidentally
    matched the weapon hit would pay the bonus twice, and it reads `mba`.
    """
    row = ctx.get("power")
    return bool(row) and str(row) in _poison_attackers()
