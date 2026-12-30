"""What goes well together: one card sets a thing up, and another gains from it. #1782.

> just expand to "slide synergies", "prone synergies". new is looking pretty good.
> -- Camille, 28 Dec

What **gains** is a short list, read card by card. What **sets it up** is found by the
words of its card, and is far too long to write out. Anybody in the party may set up what
another gains from, where it is a state a foe is left in; the rest is one hero's own.
"""

from __future__ import annotations

import re
from collections.abc import Collection
from dataclasses import dataclass
from functools import cache

from combat_engine.db import game


@dataclass(frozen=True)
class Trick:
    """`sets` and `gains` each finish the sentence "it ..."."""

    sets: str
    gains: str
    #: How the card of what sets it up says so. A sort of power has none: see `KINDS`.
    says: str = ""
    #: Whoever is in the party can set it up for the others.
    shared: bool = False


@dataclass(frozen=True)
class Gain:
    trick: str
    #: Only with one of these in hand: a weapon group, `two-handed` or `shield`.
    held: tuple[str, ...] = ()
    #: What the card that sets it up must say as well.
    also: str = ""


_FOE = r"(target|enemy|creature|foe)"
TRICKS = {
    "prone": Trick("knocks a foe prone", "does more to a prone foe",
                   rf"\bknock(s|ed)? [^.]{{0,50}}\bprone|{_FOE} falls prone", shared=True),
    "held": Trick("slows or holds a foe", "does more to a slowed or held foe",
                  rf"{_FOE}\b[^.]{{0,70}}\bis (then )?([a-z]+,? (and )?)?(slowed|immobilized)",
                  shared=True),
    "chill": Trick("leaves a foe open to cold", "does more to a foe open to cold",
                   r"gains? vulnerable \d+ cold", shared=True),
    "shove": Trick("pushes, pulls or slides a foe", "does more when you move a foe",
                   rf"\b(slide|push|pull) (the|each|that|one|every) (\w+ )?{_FOE}"
                   rf"|{_FOE} is (pushed|pulled|slid)"),
    "charge": Trick("works with a charge", "makes a charge better",
                    r"\bcharg(e|es|ing)\b"),
    "lend": Trick("lets an ally attack", "makes an ally's attack better",
                  r"\b(ally|allies)\b[^.]{0,80}\bmakes? (a|one) [^.]{0,12}basic attack"
                  r"|Target: One ally.*The target makes a [^.]{0,12}basic attack"),
    "teleport": Trick("teleports you", "adds to a teleport",
                      r"\byou (can )?teleport\b(?! (the|it|that|each|an|one)\b)"),
    "grab": Trick("grabs a foe", "does more to a foe you hold",
                  rf"\byou (can )?grab (the|that) {_FOE}|{_FOE} is [^.]{{0,20}}\bgrabbed"),
}
#: Sorts of power, by the keyword on the card.
KINDS = ("acid", "cold", "fear", "fire", "force", "lightning", "necrotic", "psychic", "radiant",
         "thunder")
TRICKS |= {k: Trick(f"is {'an' if k == 'acid' else 'a'} {k} power",
                    f"makes {k} powers better") for k in KINDS}

_TWO = r"([2-9]|a number of|up to)\b"
#: Every feat, power and magic item up to level 10 that gains, by what it gains from.
GAINS: dict[str, tuple[Gain, ...]] = {
    # A foe on the ground.
    "f2598": (Gain("prone", ("axe", "heavy blade")),),
    "f2595": (Gain("prone", ("bow", "crossbow", "sling")),),
    "p4330": (Gain("prone"),),
    "p4837": (Gain("prone"),),
    "p5055": (Gain("prone"),),
    "p10627": (Gain("prone"),),
    "p12197": (Gain("prone", ("shield",)),),
    "p13772": (Gain("prone"), Gain("held")),
    # A foe that can hardly walk.
    "f2629": (Gain("held"),),
    "f3528": (Gain("held"),),
    "p2124": (Gain("held"),),
    "p5575b": (Gain("held"),),
    "p10434": (Gain("held"),),
    "p13883": (Gain("held"),),
    # A foe that cold hurts more, and what makes it so.
    "f309": (Gain("chill"),),
    "f1113": (Gain("fire"), Gain("cold")),
    # A foe you move.
    "f806": (Gain("shove", ("polearm", "spear"), also=rf"\b(slide|push)\b[^.]{{0,30}}{_TWO}"),),
    "f2566": (Gain("shove", ("shield",), also=r"\bMelee\b.*\b(slide|push)"),),
    "f2588": (Gain("shove"),),
    "f2590": (Gain("shove", also=r"\b(slide|pull)\b"),),
    "f3020": (Gain("shove"),),
    "f3603": (Gain("shove", ("flail",), also=r"\bMelee weapon\b.*\bslide\b"),),
    # A charge.
    "f9": (Gain("charge"),),
    "f416": (Gain("charge", ("light blade", "spear")),),
    "f1860": (Gain("charge"),),
    "f1972": (Gain("charge", ("two-handed",)),),
    "f2059": (Gain("charge"),),
    "f2060": (Gain("charge"),),
    "f3150": (Gain("charge", ("spear",)),),
    "f3669": (Gain("charge"),),
    "f3672": (Gain("charge", ("two-handed",)),),
    # An ally's attack.
    "f2423": (Gain("lend", also=r"\branged basic|\ba basic"),),
    "f2436": (Gain("lend"),),
    # The rest.
    "f1393": (Gain("teleport"),),
    "f948": (Gain("grab"),),
    "f2427": (Gain("grab"),),
    "f2432": (Gain("grab"),),
    "f2478": (Gain("grab"),),
    # A sort of power.
    "f44": (Gain("fire"), Gain("fear")),
    "f282": (Gain("fire"), Gain("radiant")),
    "f284": (Gain("acid"), Gain("cold")),
    "f285": (Gain("necrotic"), Gain("psychic")),
    "f303": (Gain("lightning"), Gain("thunder")),
    "f745": (Gain("radiant"), Gain("fear")),
    "f1092": (Gain("cold"), Gain("necrotic")),
    "f1372": (Gain("necrotic"),),
    "f1800": (Gain("fear"),),
    "f2133": (Gain("fire"),),
    "f2721": (Gain("psychic"),),
    "f2788": (Gain("psychic"),),
    "f2897": (Gain("cold"), Gain("radiant")),
    "f3300": (Gain("force"),),
    # Magic items, for whoever has them.
    "i585": (Gain("charge"),),
    "i725": (Gain("charge"),),
    "i745": (Gain("charge"),),
    "i1576": (Gain("charge"),),
    "i2965": (Gain("charge"),),
    "i3211": (Gain("charge"),),
    "i951": (Gain("shove", also=r"\b(push|pull)"),),
    "i1295": (Gain("shove"),),
    "i1699": (Gain("shove", also=r"\bpush"),),
    "i2368": (Gain("shove", also=r"\b(slide|push)"),),
    "i2657": (Gain("shove", also=r"\bslide"),),
    "i867": (Gain("lend"),),
    "i914": (Gain("teleport"),),
    "i1176": (Gain("teleport"),),
    "i1459": (Gain("grab"),),
}

#: Lines of a card that say when it may be used, or on whom, and not what it does.
_NOT = re.compile(r"(Trigger|Prerequisite|Sustain \w+|Update \([^)]*\)) ?:?.*?"
                  r"(?=(Target|Primary Target|Attack|Effect|Hit|Requirement) ?:|$)")
_NEGATED = re.compile(r"\b(would|you can(not|.t) be|escape (from )?(a|the) grab"
                      r"|instead of being)\b")


@cache
def _card(ref: str) -> str:
    """What a card says it does, without the lines that only say when it may be used."""
    row = next((r for t in ("power", "feat") for r in game().execute(
        f"select spec from {t} where ref = ?", (ref,))), None)
    text = re.sub(r"\s+", " ", (row and row[0]) or "")
    return " ".join(s for s in re.split(r"(?<=\.) ", _NOT.sub("", text))
                    if not _NEGATED.search(s))


@cache
def sets(ref: str) -> frozenset[str]:
    """The tricks this power sets up, or a feat that lets one charge with it."""
    from combat_engine.engine.dsl import get

    row, card = get(ref), _card(ref)
    if row is None or not card:
        return frozenset()
    if ref.startswith("f") and not ref.endswith("b"):
        # A feat sets up only a charge, or a foe for cold: what else it does hangs on
        # some other card.
        return frozenset(({"charge"} if re.search(r"when charging|[Ww]hile charging", card)
                          else set()) | ({"chill"} & {k for k, t in TRICKS.items()
                                                      if t.says and re.search(t.says, card)}))
    found = {name for name, t in TRICKS.items() if t.says and re.search(t.says, card)}
    return frozenset(found | {str(k) for k in row.keywords if str(k) in KINDS})


def gains(ref: str, hands: Collection[str] | None = None) -> tuple[Gain, ...]:
    """What this one gains from. `hands` is what its hero holds, or `None` to not ask."""
    return tuple(g for g in GAINS.get(ref, ())
                 if hands is None or not g.held or not {*g.held}.isdisjoint(hands))


def fits(by: str, gain: Gain) -> bool:
    """Does `by` set up what this gains from?"""
    return gain.trick in sets(by) and bool(re.search(gain.also, _card(by)))


def _for_all(trick: str, by: str) -> bool:
    """Does it help the others too? What a feat sets up is for its own hero."""
    return TRICKS[trick].shared and by[:1] != "f"


def pair(one: str, two: str, together: bool, hands: Collection[str]) -> tuple[str, bool] | None:
    """The trick these two make, and whether it is `one` that gains. `together` says both are
    one hero's. `hands` is what the hero who would pick `one` holds."""
    for gain in gains(one, hands):
        if fits(two, gain) and (together or _for_all(gain.trick, two)):
            return gain.trick, True
    for gain in gains(two, hands if together else None):
        if fits(one, gain) and (together or _for_all(gain.trick, one)):
            return gain.trick, False
    return None
