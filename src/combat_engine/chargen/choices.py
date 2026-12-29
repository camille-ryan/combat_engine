"""What a character should take, ranked, with the reasons kept.

Every build choice in this package was uniform random or fixed: a race drawn
from all 46 with `rng.choice`, a feat drawn from ~411 legal ones the same way,
and a weapon that came with the build leg and never changed. Nothing preferred
a race whose ability bonuses suit the class, and nothing knew that a feat
spent on a weapon is worth more to a fighter than to a wizard.

**Two callers want the same numbers for different reasons**, which is what
decides the shape here:

* the **dealer** -- `deal_race`, `feats_for`, `outfit` -- needs to choose
  without a human, for a fight nobody is watching;
* the **advisor** -- `api/` and the chargen page -- needs to rank the options
  and say *why*, and never chooses anything.

So scoring and choosing are separate: `*_options` returns every candidate with
its score and the named terms that made it, and `sample` is the only thing that
picks. The advisor calls the first and stops.

That is `engine/policy.py`'s shape on purpose. Its `features()` returns a flat
dict of named numbers and `WEIGHTS` prices each one, so an explanation is just
the terms -- and a weight with a comment beside it is a design decision somebody
can argue with. This file is the same arrangement for build choices rather than
for actions in a fight.

**Ranked, then sampled -- never argmax.** `deal_race`'s own docstring makes the
argument: "a draw that always took the best pair would make every fighter the
same two races", and a player picks for flavour at least as often as for the
numbers. Scoring says which choices are good; sampling keeps them from being
the only ones.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from functools import cache, lru_cache
from random import Random
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover
    from combat_engine.engine.components import Weapon

    from . import Build, Character


@dataclass(frozen=True)
class Choice:
    """One candidate, its score, and what the score was made of.

    `ref` is a ref and never a name -- `r3`, `f1252`, `w3623`. The
    advisor turns it into something readable through the same `wire` the fight
    page uses, which is what keeps `CE_NAMES=off` honest.

    `terms` holds contributions that are **already weighted**, so they sum to
    `score` and a reader does not have to know the weights table to read them.
    Zero terms are left out: a list of every term that did not apply is noise
    in a tooltip.
    """

    ref: str
    score: float
    terms: dict[str, float]

    @property
    def why(self) -> list[tuple[str, float]]:
        """The terms, largest contribution first. What a tooltip shows."""
        return sorted(self.terms.items(), key=lambda kv: (-abs(kv[1]), kv[0]))


#: What each term is worth. Every entry carries the reason, because a weight
#: with no argument behind it is a number nobody can check -- and because these
#: are the numbers Camille will want to move after reading a few sheets.
WEIGHTS: dict[str, float] = {
    # -- a race -----------------------------------------------------------
    # The whole point of a race for a build: +2 where the class attacks from
    # is a point of attack and a point of damage on nearly every row it owns.
    "primary_bonus": 6.0,
    # Worth real value and not half: a secondary drives the fork's own rows,
    # and several classes gate a feature on it.
    "secondary_bonus": 3.5,
    # A racial power that actually attacks is a free encounter power. One that
    # does not is counted by `traits_written` instead.
    "grants_attack_row": 2.0,
    # Each finished trait is a small standing benefit. Deliberately small: a
    # race with four written traits is not four times better than one with one.
    "traits_written": 0.6,
    # A surge is a second wind's worth of hit points over a fight.
    "surges": 1.5,
    # Squares of speed past the common 6.
    "speed_above_six": 1.0,
    # Going earlier is worth about a third of a point of attack.
    "initiative": 0.4,
    # -- a power ----------------------------------------------------------
    # **The one choice this file did not price**, and the biggest by volume: a
    # level-10 character takes about ten powers and took them with
    # `rng.sample` over whatever passed a boolean leg filter. #234.
    #
    # Reaching more than one creature is the clearest thing a card can be
    # better at, and the one the board most often rewards.
    "hits_several": 2.5,
    # **There is no damage term, and that is measured rather than an
    # oversight.** The obvious one is the average of the printed expression, and
    # `Power.damage` carries it for **0 of the 519** attack rows these four
    # classes own -- all 1,351 rows that have one are monsters, where the header
    # holds damage as data so MM3 rescaling can reach it. A character's damage
    # is written in its body, as `c.damage("2d6", ...)` or `c.w(2)`, and the
    # second of those is not a number until a weapon is in hand. A weight that
    # is always zero is this project's commonest bug, so it is absent instead.
    # A card that does nothing but damage is worth less than one that also
    # moves, marks or hobbles, and the body is where that lives.
    "has_a_rider": 1.5,
    # Not expended on a miss, which is most of a second use.
    "reliable": 1.5,
    # **The leg is sworn to a damage type and the draw never read it.** Four
    # sorcerer legs and one warlock leg name an element, `c.element()` reads
    # it in play, and `power_options` priced nothing off it -- so all four
    # sorcerer legs drew a **byte-identical** loadout on 30 of 30 seeds, and
    # the share of elemental rows matching the leg was just the corpus
    # frequency (fire 112, cold 67, lightning 54, acid 21 of the same 404).
    #
    # `leans_on_companion`'s weight, because it is the same shape: does this
    # option's payoff go through the thing the leg is built around. #464.
    "leans_on_element": 4.0,
    # The mirror, and the half that does the work -- as it was for the
    # companion. A cold power on an acid-sworn build is not a weaker choice,
    # it is **another leg's** choice, so it takes
    # `implement_only_build`/`companionless_build`'s weight: a chassis the
    # row's whole payoff cannot reach.
    #
    # Priced and never filtered, and the reason is sharper here than for
    # feats: a sorcerer's at-will pool is only a few rows deep, so a filter
    # on element could leave a leg unable to fill its slots at all. The
    # weight has to lose to availability.
    "offelement_build": -9.0,
    # Part of the power is paid through an ability that is neither of the leg's
    # two. Priced, so it stays possible and is still there when a pool is thin.
    "leans_on_a_weak_one": -9.0,
    # A feat for gear the hero does not own: "while wielding a melee weapon in
    # each hand". Priced, as a hero may come by the gear later. #2123.
    "wants_other_gear": -9.0,
    # "A benefit with any of the following powers you possess", and they know none.
    "wants_other_powers": -9.0,
    # What a feat gives times how often it comes up. See `payoff`. #2125.
    "how_often": 1.0,
    # -- a feat -----------------------------------------------------------
    # `_leans_on` reads the row's own source for `c.<ability>_mod`, so this is
    # "does the feat pay out through the ability this build is good at". It
    # returns 0, 1 or 2 and is the closest thing to fitness the package had.
    "leans_on_build": 4.0,
    # Per point the weapon beats the hero's own by, in `weapon_worth`, and only
    # for a hero who fights with weapons and would hold it. It was a flat 3.0,
    # and 4.0 more for a superior weapon, whatever the weapon was. #2022.
    "better_weapon": 3.0,
    # **The wizard exclusion, as a term rather than a special case.** A build
    # whose chassis is implements only has nothing to do with a weapon feat,
    # and the honest way to say so is to price it rather than to filter it:
    # a cleric carries a mace *and* a holy symbol and is a real candidate,
    # which a filter on "is a caster" would get wrong.
    "implement_only_build": -9.0,
    # The same for a weapon this build would leave on its belt: no better than
    # its own, and of another kind. With the bonus above and none of this, 269
    # of 312 heroes at level 10 had a feat for a net, a whip or the like. #2022.
    "weapon_no_better": -9.0,
    # **The companion pair, and it is the weapon pair's shape exactly.** 84
    # feats pay out through a beast companion and `Build.companion` says which
    # leg has one -- and nothing here read it, so the one leg in the game with
    # a beast was dealt 6 feats and 0 of them companion-relevant. #450.
    #
    # Priced rather than filtered, for the reason stated just above and because
    # `choices.sample` is a weighted draw: *"potentially with some variance"* is
    # Camille's own framing of the ask, and a filter would make every such
    # ranger take the same six feats.
    "leans_on_companion": 4.0,
    # The mirror, and the half that matters as much. A companion feat on a
    # build with no companion is not a weaker choice, it is the wrong build's
    # choice -- the same sentence `_on_a_dump_stat` is written from. It takes
    # `implement_only_build`'s weight because it is the identical case: a
    # chassis the feat's whole payoff cannot reach.
    "companionless_build": -9.0,
    # A feat that hands over a card is a power slot for a feat slot.
    "grants_a_row": 3.0,
    # Feats chain. Taking one that others need is worth something even when
    # its own benefit is thin, and this is what lets a career reach the
    # feat at the end of a chain.
    # Counted up to `CHAIN`: a feat is worth more for what it does itself.
    "unlocks_other_feats": 0.8,
    # A `dropped=` feat plays with a clause missing, so it is worth less than
    # a finished one and more than nothing. A `todo=` feat is refused in play
    # and is not a candidate at all -- `feats_for` already excludes those.
    "carries_a_marker": -3.0,
    # Declared finished and inert in a fight. Fine for a character and no use
    # to a fight being analysed, which is what the dealer is for.
    "out_of_combat": -5.0,
    # **Refused in play, so the card is dead in the hand** -- and still priced
    # rather than filtered. A power pool at one level and usage is often two or
    # three rows deep, so dropping one leaves the character short of a card it
    # is entitled to. Heavy enough to lose to anything finished and light
    # enough to be taken when it is all there is. Powers only: `feats_for`
    # excludes a refused feat before scoring, because that pool is hundreds
    # deep and never runs out.
    "refused_in_play": -8.0,
    # -- which weapon is actually held ------------------------------------
    # **This weight has no ruling behind it, and the attribution that used
    # to be here was withdrawn on `#727`.** It read `**Camille's rule**:
    # "If the character has taken the feat, it should almost certainly be
    # taking that weapon as well."` -- and `#727`'s own comment says of it
    # *"I cannot show that it was ever said"*. It is Claude's paraphrase
    # and it was justifying the heaviest term in this table.
    #
    # What Camille *has* said about this file, verbatim and on the record:
    # *"I don't think `spent_a_feat` is a good score except if we're trying
    # to force the testing of that equipment, but I am waiting for all of
    # the ETL and engine work before returning to the AI portion."* So the
    # number is deferred rather than endorsed, and `#558` and `#1093` defer
    # the same table twice more.
    #
    # The measured fault it causes, on `#727`: a fighter dealt `b:c3-3`
    # benches the heavy weapon its own leg names in favour of a feat-bought
    # 1d6 one-hander, 22.5% of draws over 80 leg/seed pairs. **10 of 99
    # legs name a weapon in their `Build`**, across 5 classes, so the
    # exposed surface is five times the two legs that issue measured.
    #
    # `keeps_class_rows` is 3.0 *per row* and unbounded, so "light enough
    # that it can still stop it" holds only at one class row -- a weapon
    # serving four of the character's own rows already scores 12.0.
    "spent_a_feat": 10.0,
    # `outfit`'s docstring names the trap this answers: swing whichever hits
    # hardest and a rogue puts its dagger away, taking every light-blade
    # Requirement its own class rows are written against with it. So count
    # them -- one point per row of the character's own that would still work.
    "keeps_class_rows": 3.0,
    # Average damage of the printed expression, mildly better when higher.
    # Small on purpose: this is the term that, left large, produces exactly
    # the mistake above.
    "damage_die": 0.5,
    # A property the rows care about.
    "high_crit": 1.0,
    "versatile": 0.5,
    "reach_weapon": 1.5,
    # -- what somebody who played the class thought ------------------------
    # From `ratings.py`, read out of 37 community guides.
    #
    # **Centred on black, so an average rating adds nothing.** The value fed in
    # is `score - 3.0`, giving -3.0 for a red and +3.0 for a gold, weighted here
    # to +-3.6. Two reasons, and the first was a measured mistake:
    #
    # Fed in raw, the term added 3.6 to 7.2 to *43 of 46 races* -- and a
    # gold-rated race with no primary-ability bonus then outranked a
    # black-rated race that had one, because 7.2 beats `primary_bonus` at 6.0.
    # The party's hit rate fell from 63% to 57% and the fighter's from 64% to
    # 50%. A guide rates a race for the whole class, including utility and
    # defences; it must not be able to outweigh the one term that is worth a
    # point of attack and a point of damage on every row.
    #
    # And a term that is positive almost everywhere is not a preference, it is a
    # constant: it compresses the spread `sample` weights by and pushes the draw
    # back toward uniform, which is the opposite of the intent.
    #
    # **Only applied when a guide actually rated it.** An unrated option gets
    # no term at all rather than the 2.5 placeholder, because a made-up number
    # competing with measured terms is worse than an absent one. 72% of written
    # heroic rows are rated, but that runs from 93% for a fighter to 24% for a
    # monk, so the term is present far more often for some classes than others.
    "guide_rating": 1.2,
}

#: Every legal option keeps a floor of chance, so nothing is unreachable.
#:
#: **A floor alone does not work on a large pool, and that arithmetic is worth
#: writing down.** With 411 legal feats, a floor of 1 gives the also-rans 410
#: units of weight between them against perhaps 20 for the best option, so the
#: best is drawn about 5% of the time and the draw is barely better than
#: uniform. `sample` takes a `top` for that reason: concentrate on the
#: plausible options, then keep variety *inside* them. A pool of 46 races needs
#: no such help.
FLOOR = 1.0

#: How many candidates a feat draw considers. Wide enough that two characters
#: of the same class rarely take the same feat, narrow enough that what they
#: take is a feat somebody would have picked on purpose.
FEAT_TOP = 24

#: `power.wields` by ref, read once. See `_wields`.
_WIELDS: dict[str, set[str]] | None = None

#: How many candidates a power draw considers. Much narrower than `FEAT_TOP`
#: because the pool is: a class prints two or three attack powers at a given
#: level and usage, so this mostly does nothing and is here for the levels that
#: print six.
POWER_TOP = 6

#: `race_options` per (class, leg). The ranking is the same every time it is
#: asked and it costs **41ms**, nearly all of it inside `RaceLine.granted`,
#: which scans the whole 12,197-row registry for each of the 46 races to find
#: their traits. That is 560,000 prefix tests per character built.
_RACES: dict[tuple[str, str, bool], list[Choice]] = {}


def _use_ratings() -> bool:
    """Read the package flag at call time, not at import.

    `from . import USE_RATINGS` at module level would freeze the value, and
    `scripts/winrate.py` flips it between runs inside one process.
    """
    from . import USE_RATINGS

    return USE_RATINGS


def _rating_term(ref: str, cls: str) -> dict[str, float]:
    """The guide term, or nothing at all when nobody rated it."""
    if not _use_ratings():
        return {}
    from combat_engine.ratings import rated, score

    if not rated(ref, cls):
        return {}
    from . import BLACK

    return {"guide_rating": score(ref, cls) - BLACK}


@cache
def source_of(body: Callable[..., object]) -> str:
    """A row's own code, read off disk once. It was most of a hero's cost."""
    import inspect

    return inspect.getsource(body)


def _pays_off_through(declared) -> set[str]:  # noqa: ANN001
    """Which abilities a row's own body reads a modifier from.

    Same reading `chargen._leans_on` does and for the same reason -- "a body
    saying `c.int_mod` needs Intelligence and no header field says so" -- but
    returning the set rather than a count, because the question here is whether
    an option pays off through an ability this build has dumped.
    """
    from combat_engine.engine.types import Ability

    try:
        body = source_of(declared.body)
    except (OSError, TypeError):
        return set()
    return {a.value for a in Ability if f"c.{a.value}_mod" in body}


#: Does a row pay out through a beast companion?
#:
#: Read off the body the way `_pays_off_through` reads an ability modifier, and
#: for the same reason: **no header field says so.** A companion feat is an
#: ordinary trait whose body reaches the creature, so the only place the fact
#: lives is the source -- and `requires_text` carries it on exactly **1** of the
#: 84, which is why the Requirement alone is not the test.
#:
#: Two words, because the books use both and a row may use either: the printed
#: term and the creature's own kind. Both are mechanics, so neither is a name.
_COMPANION = re.compile(r"companion|\bbeast\b", re.I)


def _leans_on_companion(declared) -> bool:  # noqa: ANN001
    """Does this option's payoff go through a beast companion?

    84 of 2,536 feats do. Measured against the issue's own figure before the
    term was wired in, so the population the weight acts on is known rather
    than assumed -- `WEIGHTS` records what happens when it is not.
    """
    try:
        body = source_of(declared.body) if declared.body else ""
    except (OSError, TypeError):
        body = ""
    return bool(
        _COMPANION.search(body)
        or _COMPANION.search(getattr(declared, "requires_text", "") or "")
    )


#: `_pays_off_through` per power, for the reason `_LEANS` has.
_PAYS: dict[str, frozenset[str]] = {}


def _leans_on_a_weak_one(declared, leg: Build, ref: str) -> bool:  # noqa: ANN001
    """Does any part of this power go through an ability the build is weak in? #1978.

    Wider than `_on_a_dump_stat`, which asks whether all of it does: a leg's
    powers attack with its main ability, so none is ever wholly on a weak one.
    """
    if ref not in _PAYS:
        _PAYS[ref] = frozenset(_pays_off_through(declared))
    return bool(_PAYS[ref] - {a.value for a in (leg.primary, leg.secondary) if a})


def _on_a_dump_stat(declared, leg: Build) -> bool:  # noqa: ANN001
    """Does this option pay off *only* through an ability the build dumped?

    Camille's rule, and the strictest of the three readings considered: an
    option is refused when the abilities it pays off through are all outside the
    build's primary and secondary.

    It matters most for the nineteen classes whose legs draw from one power pool
    and differ only on the **secondary** -- for those, the other leg's secondary
    is your dump stat. An artificer with Constitution second should not be handed
    the Wisdom-payoff options, which is exactly the distinction one guide drew by
    colouring the two halves of a name differently.

    A row that reads no modifier at all is not refused: it pays off through
    something else and there is no dumped ability to object to.
    """
    named = _pays_off_through(declared)
    if not named:
        return False
    keep = {leg.primary.value}
    if leg.secondary is not None:
        keep.add(leg.secondary.value)
    return named.isdisjoint(keep)


def _priced(raw: dict[str, float]) -> tuple[float, dict[str, float]]:
    """Weight a raw term dict, drop what did not apply, and total it."""
    terms = {
        name: WEIGHTS[name] * value
        for name, value in raw.items()
        if value and name in WEIGHTS
    }
    return sum(terms.values()), terms


def _ranked(scored: list[Choice]) -> list[Choice]:
    """Best first, ties broken on the ref so a run is reproducible."""
    return sorted(scored, key=lambda c: (-c.score, c.ref))


def swings_a_weapon(cls: str, build: Build | None = None) -> bool:
    """Does this build fight with a weapon at all?

    Read off the chassis rather than off a list of caster classes, because the
    interesting case is the one a list gets wrong: a cleric carries a mace
    *and* a holy symbol, so it is both, and a weapon feat is a real choice for
    it. Only a build whose arms are implements outright is excluded.
    """
    from . import CLASSES, build_of

    line = CLASSES.get(cls)
    if line is None:
        return True
    arms = (build or build_of(cls)).weapons or line.weapons
    return any(w.group != "implement" for w in arms)


def race_options(cls: str, level: int = 1, build: Build | None = None) -> list[Choice]:
    """Every race, ranked for this class and leg.

    Cached on (class, leg) -- see `_RACES`. `level` is not part of the key
    because nothing here reads it yet; it is in the signature because the
    advisor will want it the moment a race's value depends on tier, and
    adding it then is a key change rather than a signature change.
    """
    from combat_engine.engine.dsl import REGISTRY, entry_defect

    from . import RACES, build_of

    leg = build or build_of(cls)
    # **`USE_RATINGS` is part of the key.** Without it the first mode to run
    # poisons the cache for the second, and `scripts/winrate.py` runs both in
    # one process -- so a before/after comparison would silently compare a mode
    # against itself.
    key = (cls, leg.name, _use_ratings())
    if key in _RACES:
        return list(_RACES[key])
    out: list[Choice] = []
    for ref, race in sorted(RACES.items()):
        # **A variant is selectable and not dealt**, so it is not an option
        # the scorer ranks either -- `deal_race` filters the same way and
        # for the same reason: its own 21 traits are undeclared (`#813`), so
        # a dealt variant would wear its parent's traits under another name.
        #
        # Filtered here as well as there because this list is what the
        # *scored* draw samples from, and `winrate` runs both modes in one
        # process. Leaving it in here would move every scored sheet while
        # the uniform draw stayed put -- a divergence in one mode only,
        # which is the hardest kind to read. #896.
        if race.parent:
            continue
        raised = race.taken(leg)
        rows = [r for r in race.granted() if r in REGISTRY]
        score, terms = _priced(
            {
                "primary_bonus": float(leg.primary in raised),
                "secondary_bonus": float(leg.secondary in raised),
                "grants_attack_row": float(
                    any(REGISTRY[r].is_attack for r in rows)
                ),
                "traits_written": float(
                    sum(1 for r in rows
                        if not REGISTRY[r].todo and not REGISTRY[r].obsolete
                        and not REGISTRY[r].declined
                        # `entry_defect`, not `.defect`: the whole entry is
                        # dropped if any part of it is defective, which is
                        # Camille's rule of 2026-10-15. #600.
                        and not entry_defect(r))
                ),
                "surges": float(race.surges),
                "speed_above_six": float(max(0, race.speed - 6)),
                "initiative": float(race.initiative),
                **_rating_term(ref, cls),
            }
        )
        out.append(Choice(ref=ref, score=score, terms=terms))
    _RACES[key] = _ranked(out)
    return list(_RACES[key])


#: `_prerequisite_counts`, worked out once. **Measured, not tidied.** It reads
#: every feat's gate out of the database and parses 2,077 JSON trees, and it
#: was being called once per feat slot -- so once per character, so once per
#: row for the audit, which builds a character each time. Uncached, scoring
#: took a character from 27ms to 187ms and put **half an hour** on a full
#: `audit.py` run, an instrument whose cost `scripts/CLAUDE.md` says is
#: already the thing most likely to make this project unpleasant.
_PREREQS: dict[str, int] | None = None

#: `_leans_on` per row and the leg's two abilities, which are all it reads of the
#: leg. Not the leg's name: classes share those. #1982. It reads the row's
#: **source** with `inspect`, 411 times per feat draw. Same story as
#: above and the larger half of it.
_LEANS: dict[tuple[str, object, object], int] = {}

#: `_hands_over_a_row` per ref -- another `inspect.getsource` per candidate,
#: and it was missed on the first pass at this: caching only `_leans_on` took
#: a character from 187ms to 116ms and the second read was most of what was
#: left.
_GRANTS: dict[str, bool] = {}



#: Set by `gear_wanted`, once.
_WANTS: dict[str, tuple[frozenset[str], frozenset[str]]] | None = None
_HANDS = frozenset({"one-handed", "two-handed", "versatile"})
_SHAPES = frozenset({"thrown", "reach"})
#: A ki focus, as the cards name it: by the item and not the kind.
KI_FOCUS_REF = "i270"
TWO, SHIELD, MELEE = "two weapons", "shield", "melee"


def gear_wanted(ref: str) -> tuple[frozenset[str], frozenset[str]]:
    """What a feat's first sentence wants in hand: the kinds, and the shapes.

    *"While wielding a melee weapon in each hand"*, *"with a light blade"*. Any one
    kind will do; every shape must be met. Empty for a feat that names none, and
    for one that teaches a weapon. Read off the card, as most of these rows ask in
    a helper of their own. #2123.
    """
    global _WANTS

    if _WANTS is None:
        from combat_engine.db import game

        from . import IMPLEMENTS, PRINTED

        names = {w for arm in PRINTED.values()
                 for w in (arm.ref, arm.group, arm.slug.replace("-", " "), "polearm") if w}
        names |= {i.removeprefix("w:").replace("-", " ") for i in IMPLEMENTS}
        kinds = re.compile(r"\b(" + "|".join(
            re.escape(n) for n in sorted(names, key=len, reverse=True)) + r")s?\b")
        _WANTS = {}
        for row in game().execute("SELECT ref, spec FROM feat"):
            lines = re.split(r"\.\s", (row["spec"] or "").partition("Benefit")[2].lower()
                             .replace(KI_FOCUS_REF, "ki focus"))
            # The first that is not about a skill: those come before the point.
            said = next((s for s in lines if not re.search(r"\bchecks?\b|training in", s)
                         ), "").replace("\u2019", "'")
            if re.search(r"proficien|your claw|as an? [\w ]*implement|can (?:now )?use that", said):
                continue
            want, shape = set(), set()
            for held in re.findall(
                    r"\b(?:wield(?:ing)?|us(?:e|ing)|with|requires|holding)\b([^.;]*)", said):
                if re.search(r"two-handed melee|melee weapon", held):
                    shape.add(MELEE)
                if re.search(r"weapon in each hand|two (?:melee )?weapons|two \w+ blades", held):
                    shape.add(TWO)
                if re.search(r"\bshield\b(?! bonus)", held) and not re.search(
                        r"(?:not|aren't) using a shield", said):
                    shape.add(SHIELD)
                shape |= {w for w in _HANDS | _SHAPES if re.search(rf"\b{w}\b", held)}
                # "a thrown weapon such as a dagger or a javelin": two of many.
                want |= set(kinds.findall(re.split(r"thrown weapon such as", held)[0]))
            if want or shape:
                _WANTS[row["ref"]] = frozenset(want), frozenset(shape)
    return _WANTS.get(ref, (frozenset(), frozenset()))


CHAIN = 3

#: What a point of each is worth to a hero in a fight, when it always applies.
GIVES: tuple[tuple[str, str, float], ...] = (
    *((name, rf"(?:bonus|\+\d) (?:to|on) (?:(?!against|saving|checks)[\w-]+,? )*?{what}", worth)
      for name, what, worth in (
        ("to hit", r"attack rolls?", 7.0),
        ("damage", r"damage", 5.0),
        ("armor", r"(?:ac\b|all defenses)", 5.0),
        ("a defense", r"(?:fortitude|reflex|will)\b", 2.5),
        ("saves", r"saving throws?", 2.0),
        ("initiative", r"initiative", 2.0),
        ("speed", r"speed", 2.0),
    )),
    ("hit points", r"(?:additional|extra|maximum) hit points|healing surge value", 5.0),
    ("surges", r"number of healing surges|one healing surge|additional healing surge", 2.0),
    ("damage", r"extra damage|damage dice .* increase", 5.0),
    ("speed", r"your speed increases", 2.0),
)
#: How often a line of a card comes up, most seldom first: the first that fits.
OFTEN: tuple[tuple[str, float], ...] = (
    (r"\bchecks?\b(?!.*initiative)|ritual|surprise|extended rest|short rest", 0.0),
    (r"once per day|\bdaily\b|paragon path|summon|aid (?:attack|another)|total defense"
     r"|companion|familiar", 0.1),
    (r"once per encounter|encounter attack power|until the end of the encounter"
     r"|second wind|action point|first turn|first (?:weapon |melee )?attack"
     r"|(?:two|three) or more (?:enemies|foes)|death saving|dying|critical hit|drops? .*to 0"
     r"|to 0 hit points|bull rush|grab", 0.2),
    (r"opportunity|spend a healing surge|\bcharg|basic attack|bloodied|initiative"
     r"|\bdim light|swarm|undead|mounted|racial power"
     r"|against [\w ]*(?:creatures|enemies|foes|effects|traps|dragons|demons|damage)"
     r"|\brt:|\bfeat power|invisible|prone|dazed|immobilized|poison|charm|fear", 0.3),
    (r"combat advantage|flank|marked|quarry|cursed?|adjacent|\bmiss\b|(?:fire|cold|lightning"
     r"|thunder|acid|radiant|necrotic|psychic|force) ", 0.5),
    (r"\b(?:when|whenever|while|if|until)\b", 0.6),
)
_PAYOFF: dict[str, tuple[dict[str, float], float, frozenset[str]]] = {}


def payoff(ref: str) -> tuple[dict[str, float], float, frozenset[str]]:
    """What a feat gives, by kind, each already times how often it comes up; how
    often the feat comes up at all; and the powers it is no use without.

    Read a sentence at a time off the card. A +1 to every attack beats a larger
    bonus once a fight. *"While wielding a hammer"* or *"wearing cloth"* is no limit
    to a hero who does, and `wants_other_gear` marks down the others. #2125.
    """
    if ref not in _PAYOFF:
        from combat_engine.db import game

        row = game().execute("SELECT spec FROM feat WHERE ref = ?", (ref,)).fetchone()
        text = (row["spec"] or "") if row else ""
        said = text.split("Benefit", 1)[-1].lower().replace("\u2019", "'")
        gives: dict[str, float] = {}
        most = 0.0
        needs: frozenset[str] = frozenset()
        if ("following" in said and "you possess" in said) or "associated power" in said:
            needs = frozenset(re.findall(r"\bp\d+\b", said))
        gear = any(gear_wanted(ref)) or any(_worn_for(ref))
        last: float | None = None
        for line in re.split(r"[.\n]\s*", said.lstrip(" :")):
            if not line or (line.startswith("choose ") and "gain" not in line):
                continue
            # How it grows at a later level is not a second thing it gives.
            grows = re.search(r"increases? (?:by \d+ )?(?:to|the)\b|at 11th level", line)
            if grows and not re.match(r"you gain|gain|whenever|when ", line):
                continue
            plain = re.sub(r"(?:while|when|if) (?:you are |you're )?"
                           r"(?:wielding|using|wearing)[^,]*(?:,|$)"
                           r"|when you use [^,]*weapon[^,]*,", "", line) if gear else line
            often = next((x for words, x in OFTEN if re.search(words, plain)), 1.0)
            # A sentence that goes on from the last is as seldom as it was.
            if last is not None and not re.match(r"(?:in addition, |also, )?(?:you (?:also )?gain"
                                                 r"|when|while|if)\b", line):
                often = min(often, last)
            last = often
            if needs:
                often = min(often, 0.2)
            most = max(most, often)
            for name, words, worth in GIVES:
                if re.search(words, line):
                    gives[name] = max(gives.get(name, 0.0), worth * often)
        _PAYOFF[ref] = gives, most, needs
    return _PAYOFF[ref]


@cache
def _daily(ref: str) -> bool:
    """Whether what a feat brings comes once a day."""
    from combat_engine.db import game

    row = game().execute("SELECT spec FROM feat WHERE ref = ?", (ref,)).fetchone()
    return bool(row) and "once per day" in row["spec"].lower()


_ENERGY = "fire|cold|lightning|thunder|acid|radiant|necrotic|psychic|poison|force"


@cache
def _energy_wanted(ref: str) -> tuple[frozenset[str], bool]:
    """The kinds of energy a feat's attacks must deal, and whether all are needed.

    *"With a fire or radiant power"* takes either; *"hit with lightning, then +1
    with thunder"* takes both.
    """
    from combat_engine.db import game

    row = game().execute("SELECT spec FROM feat WHERE ref = ?", (ref,)).fetchone()
    said = (row["spec"] if row else "").partition("Benefit")[2].lower().partition("special :")[0]
    # One that turns a power's damage into another kind asks for nothing, and nor
    # does one about being hit.
    if re.search(r"\binstead\b|\bp\d+\b|\bcf:|you can choose|to you\b|saving throws?|resist", said):
        return frozenset(), False
    found = re.findall(
        rf"\b(?:with|us(?:e|ing)|deals?|have) (?:an? |any |the )?(?:\w+ power that deals )?"
        rf"((?:(?:{_ENERGY})(?: keyword)?(?:,? or (?:the )?|, | and )?)+) ?(?:\w+ )?"
        r"(?:powers?|keywords?|damage|attacks?)", said)
    kinds = frozenset(k for some in found for k in re.findall(_ENERGY, some))
    return kinds, len(found) > 1 and not any(" or " in some for some in found)


def _lacks_energy(ref: str, known: Sequence[str]) -> bool:
    """Whether a feat is about a kind of energy none of these powers deal."""
    from combat_engine.engine.dsl import REGISTRY

    kinds, every = _energy_wanted(ref)
    if not kinds or not known:
        return False
    dealt = {k.value for p in known if p in REGISTRY for k in REGISTRY[p].keywords}
    return bool(kinds - dealt) if every else not kinds & dealt


@cache
def _made_with(ref: str) -> str:
    """Whether a feat is about weapon attacks, implement attacks, or either: `""`."""
    from combat_engine.db import game

    row = game().execute("SELECT spec FROM feat WHERE ref = ?", (ref,)).fetchone()
    said = (row["spec"] if row else "").partition("Benefit")[2].lower()
    arm = re.search(r"weapon (?:attack|power|group|damage)|attacks? (?:with|using) a weapon"
                    r"|melee attack|using a weapon", said)
    cast = "implement" in said
    return "" if bool(arm) == cast else "weapon" if arm else "implement"


def _feat_bonus(ref: str) -> frozenset[str]:
    """The kinds it gives as a *feat* bonus, of which only the largest counts."""
    from combat_engine.db import game

    row = game().execute("SELECT spec FROM feat WHERE ref = ?", (ref,)).fetchone()
    return frozenset(payoff(ref)[0]) if row and "feat bonus" in row["spec"] else frozenset()


def lacks_the_gear(ref: str, arms: Sequence, shield: int, pair: bool) -> bool:
    """Does this feat want something in hand that none of these arms is? #2123.

    `pair` is whether the hero fights with two weapons. Owning two is not that.
    """
    want, shape = gear_wanted(ref)
    if SHIELD in shape and not shield:
        return True
    if TWO in shape and not pair:
        return True
    hands = shape & _HANDS

    def fits(arm) -> bool:  # noqa: ANN001
        return ((not want or any(arm.ref == w or arm.of_group(w) or arm.slug.replace("-", " ") == w
                                 for w in want))
                and (not hands or any(w in arm.properties for w in hands))
                and (MELEE not in shape or not (arm.ranged or arm.group == "implement"))
                and ("reach" not in shape or arm.reach > 1)
                and ("thrown" not in shape or bool(arm.thrown)))

    return bool(want or shape - {SHIELD, TWO}) and not any(map(fits, arms))


@cache
def _worn_for(ref: str) -> tuple[frozenset[str], bool]:
    """The armour a feat works in, and whether it wants no shield. #2125."""
    from combat_engine.db import game

    row = game().execute("SELECT spec FROM feat WHERE ref = ?", (ref,)).fetchone()
    said = (row["spec"] if row else "").partition("Benefit")[2].lower().replace("\u2019", "'")
    first = re.split(r"\.\s", said)[0]
    bare = bool(re.search(r"(?:not|aren't) using a shield", first))
    if re.search(r"not wearing heavy", first):
        return frozenset({"cloth", "leather", "hide"}), bare
    worn = re.search(r"wearing ([^.;]*)", first)
    kinds = {k for k in ("cloth", "leather", "hide", "chain", "scale", "plate")
             if worn and re.search(rf"\b{k}(?:mail)?\b", worn[1])}
    if worn and "heavy armor" in worn[1]:
        kinds = {"chain", "scale", "plate"}
    return frozenset(kinds), bare


def _prerequisite_counts() -> dict[str, int]:
    """How many feats name each ref in their own gate.

    Read off the gates rather than kept beside them, for the reason the rest
    of this package reads the registry: a list would go stale the next time a
    feat landed. Cached because the registry does not change while a process
    runs -- see `_PREREQS`.
    """
    global _PREREQS

    if _PREREQS is not None:
        return _PREREQS
    from combat_engine.db import game

    counts: dict[str, int] = {}

    def walk(node: dict | None) -> None:
        if not node:
            return
        for branch in (node.get("all") or []) + (node.get("any") or []):
            walk(branch)
        named = node.get("ref")
        if named:
            counts[named] = counts.get(named, 0) + 1

    for row in game().execute("SELECT prereq FROM feat WHERE prereq != ''"):
        walk(json.loads(row["prereq"]) if row["prereq"] else None)
    _PREREQS = counts
    return counts


#: Every feat's printed gate, parsed once. The query and 2,077 JSON trees are
#: the same on every call and `feats_for` asks per slot.
_GATES: dict[str, dict | None] | None = None
_POWER_GATES: dict[str, dict] | None = None

#: `_unguarded_multiclass_refs`' cache. `#1579`.
_UNGUARDED: frozenset[str] | None = None


def _unguarded_multiclass(ref: str) -> bool:
    """A multiclass feat whose page prints no prerequisite. `#1579`.

    Five of the 146, and the dealer has no other brake on them -- a
    multiclass feat trains nothing itself, so a character handed one
    spends a feat slot and loses a trained skill for a class it has no
    connection to.

    Keyed on `feat.category`, which is the column that says so --
    `LIKE 'Multiclass%'` is 146 rows exactly, against 16 whose *spec*
    mentions the word. Cached with the gates, since both read one table
    once.
    """
    return ref in _unguarded_multiclass_refs()


def _unguarded_multiclass_refs() -> frozenset[str]:
    """The refs `_unguarded_multiclass` answers for, read once."""
    global _UNGUARDED

    if _UNGUARDED is None:
        from combat_engine.db import game

        _UNGUARDED = frozenset(
            row["ref"] for row in game().execute(
                "SELECT ref FROM feat"
                " WHERE category LIKE 'Multiclass%'"
                "   AND (prereq IS NULL OR prereq = '')")
        )
    return _UNGUARDED


def feat_gates() -> dict[str, dict | None]:
    """Every feat ref, mapped to its printed prerequisite tree."""
    global _GATES

    if _GATES is None:
        from combat_engine.db import game

        _GATES = {
            row["ref"]: (json.loads(row["prereq"]) if row["prereq"] else None)
            for row in game().execute("SELECT ref, prereq FROM feat")
        }
    return _GATES


def power_gates() -> dict[str, dict]:
    """Every power ref that carries a printed prerequisite, with its tree.

    The sibling of `feat_gates` and read once for its reason. Only the rows
    that **have** one are kept, where `feat_gates` keeps every ref mapped to
    `None`: a feat's gate is asked of every candidate, so the absent ones
    carry information, while this is consulted as "is this row gated at
    all" and 4,265 of the 4,401 are not.

    Measured 2026-11-30: 137 power rows carry a prereq, 136 of them
    declared and every one inside the heroic band. The atoms are `skill`
    77, `ref` 37, `term` 20, `race` 5 -- and no leaf node carries two, so
    a row's atoms are all of one kind bar one that mixes `race` and
    `term`. #1680.
    """
    global _POWER_GATES

    if _POWER_GATES is None:
        from combat_engine.db import game

        _POWER_GATES = {
            row["ref"]: json.loads(row["prereq"])
            for row in game().execute(
                "SELECT ref, prereq FROM power"
                " WHERE prereq IS NOT NULL AND prereq != ''")
        }
    return _POWER_GATES


def legal_feats(
    cls: str,
    level: int = 1,
    build: Build | None = None,
    race: str = "",
    taken: Sequence[str] = (),
    skills: Sequence[str] = (),
    worships: str = "",
    options: Sequence[str] = (),
    like: Character | None = None,
) -> list[str]:
    """The feats this character could actually take.

    `like` is somebody whose own ability picks count: the array they arranged and
    where the race's +2 and the levels' increases went. Without one it is the dealer's. #1989.

    One pool, and both the dealer and the advisor draw from it: the advisor
    has to rank exactly what the dealer could have taken, and a second copy of
    "written, not `todo`, gate met" is a second thing to go stale. It went
    stale immediately -- see below.

    **A second card is not a feat.** `f1091b` is the card `f1091` hands over,
    minted by the importer because the parent's columns are wrong for it, and
    it sits in the `feat` table like any other row. Offered as a choice it is
    wrong twice: the character cannot take it (it comes *with* something), and
    it is shown under the granted power's name rather than the feat's -- which
    is how this was noticed, a card's name displayed where a feat's belonged.

    **210 of the 405 rows a level-1 fighter was offered were second cards**,
    and for 209 of them the feat that grants the card was not itself in the
    list. `loadout` has always excluded them from the *power* pool for exactly
    this reason; the feat pool never did, so **the dealer has been handing
    them out as feats all along** -- 22 of 40 dealt fighters before any of this
    session's work, so it is not a scoring bug.

    Recognised **by the shape of the ref** rather than by `second_card`, which
    answers with the parent and so only knows a card whose parent is
    *declared*. Twelve are orphans -- `f1334b`, `f3529b` and ten more whose
    feat nobody has written -- and those went on being offered after the first
    fix, which is how the shape rule got measured: every ref in the `feat`
    table is either `f<digits>` or `f<digits><letters>`, and nothing that is
    really a feat carries a suffix.
    **Memoised on `(cls, level, leg.name, race, taken)`, and the key is
    complete rather than approximate.** The only thing this reads off `build`
    is `leg.name` -- it is handed straight to `Character(build=...)` below --
    so two `Build` objects with the same name are the same question here, and
    an ad-hoc one cannot collide with a different answer. That matters because
    `Build` is **unhashable**: it carries `Weapon`, which is a mutable
    dataclass, so the object could not be a key even if the identity were
    wanted.

    Worth memoising because `audit.board` reaches it once per feat slot per
    board, and a row that never fires pays 48 boards -- `_attempts` only stops
    when something fires. Measured over three silent rows: **672 calls, 4.30s,
    26% of their cost.** The 48 boards are 8 seeds x 3 die faces x 2 poses,
    and chargen sees neither the face nor the pose, so six of every six calls
    repeat a key.

    The cache holds a **tuple** and the caller gets a fresh `list`: the
    returned pool is handed to `_one_feat`, which samples it, and a shared
    mutable list behind a cache is the kind of aliasing that would show up as
    an unreproducible draw rather than as an error.
    """
    #: **`skills` is in the key, which is the whole reason it is a
    #: parameter and not a read.** `#1113`. 87 feats are gated on being
    #: trained in something and `meets` could only answer off the
    #: class-granted set, because this is memoised and a reader consulting
    #: something absent from the key freezes the first caller's answer for
    #: the process -- the order-dependent cache bug.
    #:
    #: Empty is the dealer's path and keeps the old answer exactly: a
    #: character being built does not know its pool picks yet, so
    #: `meets` falls back to what the class and race *grant*. A **pinned**
    #: character -- a campaign party, or the advisor -- does know, and gets
    #: its 67 remaining feats gated correctly.
    #:
    #: Sorted, so two callers naming the same skills in different orders
    #: share a key rather than splitting it.
    #: `worships` is in the key for the same reason `skills` is: `meets`
    #: reads it, and a reader consulting something absent from the key
    #: freezes the first caller's answer for the process. 194 feats carry a
    #: worship prerequisite. `#454`.
    #: **`options` is in the key for the reason `skills` and `worships`
    #: are, and `#1330`'s plain version named this as the trap**: this is
    #: memoised, and a reader consulting something absent from the key
    #: freezes the first caller's answer for the process. `Character.line`
    #: now narrows itself from these, so `armour_prof` and `shield_prof`
    #: read a different line depending on them -- which is exactly a
    #: reader outside the key.
    #:
    #: Sorted, so two callers naming the same options in a different order
    #: share a key rather than splitting it. Empty is the old answer
    #: exactly: an unnarrowed line.
    from . import beast_said, manifest_said

    options = (*options, *(c for c in (*beast_said(like), *manifest_said(like))
                           if c not in options))
    return list(_legal_feats(cls, level, (build or _build_of(cls)).name,
                             race, tuple(taken), tuple(sorted(skills)),
                             worships or (like.worships if like else ""),
                             tuple(sorted(options)),
                             tuple(sorted(like.scores.items())) if like else (),
                             like.race_up if like else "",
                             like.rises if like else (),
                             like.chassis if like else ""))


def _asks_a_god(node: object) -> list[tuple[str, str]]:
    """The gods and the domains a gate names, as `("deity", ref)` or `("deity_domain", word)`."""
    if isinstance(node, list):
        return [found for one in node for found in _asks_a_god(one)]
    if not isinstance(node, dict):
        return []
    return [found for key, value in node.items() for found in (
        [(key, str(value))] if key in ("deity", "deity_domain") else _asks_a_god(value))]


@lru_cache(maxsize=64)
def _gods_that_fit(asked: tuple[tuple[str, str], ...]) -> tuple[str, ...]:
    from . import _all_deities, domains_of

    want = {word.strip().lower() for key, word in asked if key == "deity_domain"}
    named = {ref for key, ref in asked if key == "deity"}
    return tuple(g for g in _all_deities() if g in named or want & domains_of(g))


def shut_by_god(who: Character, taken: Sequence[str]) -> dict[str, tuple[str, ...]]:
    """The feats only this hero's god closes, and the gods who would open each. #2345.

    For a player who is told why a feat is shut and what to change. Ask it of somebody
    who has everything else settled.
    """
    from . import meets, replace

    held, out = list(taken), {}
    for ref, node in feat_gates().items():
        asked = tuple(_asks_a_god(node))
        if not asked or ref in held or not _written(ref) or meets(node, who, held) \
                or not may_dabble(ref, who, held):
            continue
        fit = tuple(g for g in _gods_that_fit(asked)
                    if meets(node, replace(who, worships=g), held))
        if fit:
            out[ref] = fit
    return out


def _build_of(cls: str):  # noqa: ANN202
    from . import build_of

    return build_of(cls)


@lru_cache(maxsize=8192)
def _legal_feats(
    cls: str, level: int, leg_name: str, race: str, taken: tuple[str, ...],
    skills: tuple[str, ...] = (), worships: str = "",
    options: tuple[str, ...] = (),
    scores: tuple[tuple[str, int], ...] = (), race_up: str = "",
    rises: tuple[str, ...] = (), chassis: str = "",
) -> tuple[str, ...]:
    """The cached body of `legal_feats`. See its docstring for the key.

    **Bounded, and the bound is insurance rather than a fix.** I expected the
    key space to be a problem and measured it instead: over 12 silent rows it
    is **10.6 distinct keys a row** at a **93% hit rate** (1,776 hits, 127
    misses), projecting ~24,000 entries and **50 MB** per worker across a
    whole sweep. That is affordable unbounded.

    It is capped anyway because the projection scales with the corpus and two
    more tiers of content are coming. 8,192 entries is ~770 rows' worth at
    the measured rate — far more than the within-row repetition the cache
    exists for — and ~16 MB a worker. Eviction cannot change an answer, only
    recompute one.
    """
    from . import Character, meets

    gates = feat_gates()
    who = Character(cls=cls, level=level, build=leg_name, race=race,
                    skills=skills, worships=worships,
                    line_options=options, scores=dict(scores), race_up=race_up,
                    rises=rises, chassis=chassis)
    held = list(taken)
    return tuple(
        ref
        for ref in sorted(gates)
        if ref not in held
        and _written(ref)
        and meets(gates[ref], who, held)
        and may_dabble(ref, who, held)
    )


@lru_cache(maxsize=1)
def _dabbles() -> dict[str, frozenset[str]]:
    """Each class-specific multiclass feat, and the class it is for (one names three)."""
    import re

    from combat_engine.db import game

    from . import CLASSES

    out = {}
    for row in game().execute(
            "SELECT ref, category FROM feat WHERE category LIKE 'Multiclass %'"):
        words = re.split(r",\s*(?:or\s+)?|\s+or\s+", row["category"][len("Multiclass "):].lower())
        if set(words) <= set(CLASSES):
            out[row["ref"]] = frozenset(words)
    return out


def may_dabble(ref: str, who: Character, taken: Sequence[str]) -> bool:
    """Whether the two limits on a class-specific multiclass feat allow this one. #2537.

    Never one for the hero's own class, and only one other class. `cf:bard-f3` lifts the
    second. Asked of a new pick only: a hero who already has one keeps it.
    """
    from . import ORIGINAL, chassis_of, superseded_for

    book = _dabbles()
    into = book.get(ref)
    if into is None:
        return True
    if who.cls in into:
        return False
    if all(into & book[had] for had in taken if had in book):
        return True
    kind = chassis_of(who.cls, who.chassis)
    return "cf:bard-f3" in taken or (
        who.cls == "bard"
        and "cf:bard-f3" not in superseded_for("bard", "" if kind == ORIGINAL else kind))


def _written(ref: str) -> bool:
    """Whether a feat is there for anybody to take, whoever they are."""
    import re

    from combat_engine.engine.dsl import REGISTRY, entry_defect

    return (
        ref in REGISTRY
        and not REGISTRY[ref].todo
        # Superseded by a rules change: not a candidate for anybody.
        and not REGISTRY[ref].obsolete
        # Deliberately not built, so it is not a candidate either -- the same
        # argument, and the reason `declined=` exists rather than being said
        # with `obsolete=`.
        and not REGISTRY[ref].declined
        # The compendium is missing what it would be written from, so it is
        # refused in play and must not be offered to a player or to the dealer
        # either -- the same argument `obsolete=` carries above. #360.
        #
        # **`entry_defect`, not `.defect`.** The entire entry is dropped if
        # any part of it is defective, which is Camille's rule of
        # 2026-10-15 and was already how a stat block behaved. #600.
        and not entry_defect(ref)
        and not re.fullmatch(r"f\d+[a-z]+", ref)
        # **A multiclass feat with no printed prerequisite is refused.**
        # `#1579`. A 4e multiclass feat prints an ability-score minimum,
        # and 141 of the 146 in `game.db` carry one. Five do not --
        # `f1280`, `f3615`, `f3618`, `f3626`, `f3633` -- so `meets(None,
        # ...)` answered True and the dealer handed them to anybody. It
        # did: two party allies took one and each lost a trained skill
        # for a multiclass they have no connection to, which is what
        # moved `board_party.json`.
        #
        # **The compendium really prints none**, which is the half the
        # issue could not check. Read directly: all five pages have no
        # `Prerequisite` line in `PlainTxt` **or** in the raw `Txt`
        # HTML, so there is nothing for the importer to have dropped and
        # this is not an ETL gap.
        #
        # Refused rather than given the family's usual gate, because
        # inventing the ability and the number would be deriving a
        # prerequisite the page does not print. `meets`' own rule, one
        # layer up: *"a feat whose gate the engine cannot read is one
        # nobody can be shown to qualify for"* -- and a multiclass feat
        # is exactly a feat whose gate must exist.
        #
        # Scoped to the category, so the **396** ordinary feats that
        # print no prerequisite are untouched: those are open to
        # everybody by design and always were.
        #
        # 396 and not 2,931, which this said first: 2,931 is the number
        # of feats whose `category` is empty, which is a different
        # question and ten times the answer. 401 feats carry no prereq at
        # all, 5 of them multiclass.
        and not _unguarded_multiclass(ref)
    )


def feat_options(
    legal: list[str], cls: str, build: Build | None = None,
    known: Sequence[str] = (), owns: Sequence = (), taken: Sequence[str] = (),
    chassis: str = "",
) -> list[Choice]:
    """The feats this character could take, ranked.

    `taken` is the feats they have: two feat bonuses to one thing do not add up.

    `owns` is the arms they have beyond what the class starts them with: from their
    ancestry, a feat, or a player's own pick.

    `known` is the hero's own powers: a weapon that some of them cannot be made
    with is not a better one for this hero.

    `legal` is handed in rather than worked out here: `feats_for` already knows
    which gates this character meets and re-deriving it would be the same query
    twice and a second place for the answer to be wrong.
    """
    from combat_engine.engine.components import Gear
    from combat_engine.engine.dsl import REGISTRY

    from . import (
        CLASSES,
        IMPLEMENTS,
        NARROWS_LINE,
        PRINTED,
        _asks_for_gear,
        _heaviest,
        _shield_for,
        armour_opened,
        build_of,
        cast_through,
        kind_line,
        outfit,
        starting_arms,
    )

    leg = build or build_of(cls)
    armed = swings_a_weapon(cls, leg)
    line = kind_line(cls if cls in CLASSES else "fighter", chassis)
    arms = starting_arms(line, leg) if cls in CLASSES else []
    own = [w for w in arms if w.group != "implement"]
    asking = [ref for ref in known if ref in _asks_for_gear()]
    fights = armed and not _casts(known)
    spare = hand_to_spare(arms, leg.free_hand) and sum(not w.ranged for w in own) == 1
    held: dict[str, float] = {}

    def room(those: list[Weapon]) -> int:
        return _shield_for(line, those, leg.free_hand)

    def gain(arm: Weapon) -> float:
        """How much better than the hero's own it is, or 0 if not held."""
        if arm.ref not in held:
            hands = list(arms)
            [arm] = cast_through(line, [arm])
            outfit(hands, [arm], asking, spent={arm.ref},
                   shield=room,
                   counts_as=leg.counts_as, free_hand=leg.free_hand)
            rivals = [weapon_worth(w, room, spare) for w in own if w.ranged == arm.ranged]
            # Held though no better: a power of theirs needs it.
            held[arm.ref] = (0.0 if arm not in hands or not rivals else
                             max(weapon_worth(arm, room, spare) - max(rivals), 0.0) or 1.0)
        return held[arm.ref]

    unlocks = _prerequisite_counts()
    has = [*arms, *owns]
    by = _shares(known) or {
        "weapon": float(armed), "implement": float(any(w.group == "implement" for w in arms))}
    covered = {kind for ref in taken for kind in _feat_bonus(ref)}
    shield = _shield_for(line, arms, leg.free_hand)
    trained = next((str(n["armour"]) for at, n in NARROWS_LINE.items()
                    if cls in at and at.endswith(f":{leg.name}")), line.armour)
    wears = _heaviest(" ".join([trained, *sorted(armour_opened(list(taken))[0])]))
    pair = Gear(weapons=list(arms)).two_weapon
    out: list[Choice] = []
    for ref in legal:
        declared = REGISTRY.get(ref)
        if declared is None:
            continue
        if _use_ratings() and _on_a_dump_stat(declared, leg):
            # Refused outright rather than scored down: a feat paying off only
            # through an ability this build dumped is not a weaker choice, it is
            # the wrong build's choice.
            continue
        opened = [
            PRINTED.get(w) or IMPLEMENTS.get(w)
            for w in (getattr(declared, "proficiency", ()) or ())
        ]
        weapons = [w for w in opened if w is not None and w.group != "implement"]
        beastly = _leans_on_companion(declared)
        better = max(map(gain, weapons), default=0.0) if fights else 0.0
        idle = bool(weapons) and armed and not better and not any(
            w.group == o.group for w in weapons for o in own)
        lacking = cls in CLASSES and lacks_the_gear(ref, has, shield, pair)
        suits, bare = _worn_for(ref)
        lacking = lacking or bool(suits and wears not in suits) or (bare and shield > 0)
        gives, often, needs = payoff(ref)
        again = _feat_bonus(ref) & covered if covered else frozenset()
        share = by.get(_made_with(ref), 1.0)
        score, terms = _priced(
            {
                "leans_on_build": float(_leaning(declared, leg, ref)) * often,
                "how_often": share * sum(sorted(
                    (x for kind, x in gives.items() if kind not in again), reverse=True)[:2]),
                "wants_other_powers": float(
                    (bool(needs and known) and not needs & set(known))
                    or _lacks_energy(ref, known)),
                "wants_other_gear": float(lacking),
                "better_weapon": better,
                "weapon_no_better": float(idle),
                "implement_only_build": float(bool(weapons) and not armed),
                "leans_on_companion": float(beastly and bool(leg.companion)),
                "companionless_build": float(beastly and not leg.companion),
                "grants_a_row": float(_granting(declared, ref)) * (0.5 if _daily(ref) else 1.0),
                "unlocks_other_feats": 0.0 if lacking else float(min(unlocks.get(ref, 0), CHAIN)),
                "carries_a_marker": float(bool(getattr(declared, "dropped", ()) or ())),
                "out_of_combat": float(getattr(declared, "out_of_combat", False)),
                **_rating_term(ref, cls),
            }
        )
        out.append(Choice(ref=ref, score=score, terms=terms))
    return _ranked(out)


def power_options(
    candidates: list[str], cls: str, build: Build | None = None
) -> list[Choice]:
    """Which of the powers printed at a level this character should take.

    **The sixth choice, and the one left uniform longest.** `loadout` filtered
    to the build's leg with `_fits` -- a boolean -- and then drew with
    `rng.sample`, so a level-10 character took about ten cards at chance from
    whatever survived the filter. By volume it is the largest build decision in
    the package and it was the least considered. #234.

    `candidates` is handed in for the same reason `feat_options` takes `legal`:
    `loadout` already knows which rows are printed at this level and in this
    usage, and working it out twice is a second place for the answer to differ.

    A row that is **refused in play** is scored down rather than filtered out.
    It is tempting to drop it -- `usable` will refuse it, so the card is dead in
    the hand -- but the pool at a given level and usage is often two or three
    rows deep, and dropping one leaves the character short of a card it is
    entitled to. Priced low, it loses whenever there is anything else and is
    still there when there is not, which is the behaviour `loadout`'s own
    top-up already reaches for.
    """
    from combat_engine.engine.dsl import REGISTRY
    from combat_engine.engine.types import Keyword

    from . import build_of

    leg = build or build_of(cls)
    # The leg's sworn element, as the string the keywords are spelled in.
    # `None` for every leg that names none, which is all but five.
    sworn = (
        str(leg.element)
        if leg is not None and getattr(leg, "element", None) is not None
        else None
    )
    out: list[Choice] = []
    for ref in candidates:
        declared = REGISTRY.get(ref)
        if declared is None:
            continue
        target = getattr(declared, "target", None)
        several = bool(target is not None and (target.everyone or target.count > 1))
        score, terms = _priced(
            {
                "leans_on_build": float(_leaning(declared, leg, ref)),
                "leans_on_a_weak_one": float(_leans_on_a_weak_one(declared, leg, ref)),
                "hits_several": float(several),
                "has_a_rider": float(_does_more_than_damage(declared)),
                "reliable": float(Keyword.RELIABLE in (declared.keywords or ())),
                "leans_on_element": float(
                    sworn is not None and sworn in _elements_of(declared)
                ),
                "offelement_build": float(
                    sworn is not None
                    and bool(_elements_of(declared))
                    and sworn not in _elements_of(declared)
                ),
                "carries_a_marker": float(bool(getattr(declared, "dropped", ()) or ())),
                "refused_in_play": float(bool(getattr(declared, "todo", ()) or ())),
                "out_of_combat": float(getattr(declared, "out_of_combat", False)),
                **_rating_term(ref, cls),
            }
        )
        out.append(Choice(ref=ref, score=score, terms=terms))
    return _ranked(out)


#: The damage types a build leg can be sworn to, as the strings both enums
#: use. `DamageType` and `Keyword` share these ten names **and their values**
#: -- checked, all ten agree -- which is why a row's element can be read off
#: its printed keywords with no mapping table and no source reading.
#:
#: That is the whole reason this detector is cheaper than
#: `_leans_on_companion`, which had to read bodies because no header field
#: said so. Here the header carries it as data. #464.
@lru_cache(maxsize=1)
def _elements() -> frozenset[str]:
    """The ten shared names, computed once.

    Function-local import and cached, which is this file's convention for
    reaching `engine.types` -- `power_options` takes `Keyword` the same way.
    A module-level import here would widen what `chargen` pulls in for a
    constant that is wanted in one place.
    """
    from combat_engine.engine.types import DamageType

    return frozenset(str(d) for d in DamageType)


def _elements_of(declared) -> frozenset[str]:  # noqa: ANN001
    """Which damage types this row is sworn to, off its printed keywords.

    Empty for the great majority: a row with no elemental keyword is neither
    on-element nor off it, and must score 0 on both terms rather than being
    treated as a mismatch.
    """
    return frozenset(
        str(k) for k in (declared.keywords or ()) if str(k) in _elements()
    )


#: The verbs that make a body a *plain hit* rather than a rider.
#:
#: Lifted out of the function so the AST walk below and anybody reading the
#: classification see the same list.
_PLAIN_HIT = frozenset({
    "strike", "damage", "w", "target", "first", "ref", "me",
    "level", "str_mod", "dex_mod", "con_mod", "int_mod",
    "wis_mod", "cha_mod", "attack_mod", "dice_for",
})


def _does_more_than_damage(declared) -> bool:  # noqa: ANN001
    """Does the body do anything besides roll damage?

    Read off the source, the way `_leans_on` reads an ability off it, because
    there is no header field for "and the target is slowed". A body whose only
    verbs are the attack and the damage is a plain hit; anything else -- a
    condition, a push, a shift granted, a zone -- is a rider.

    **Parsed, not split on a substring, and that fixed three bugs at once.**
    `#1093`. This read:

        verbs = {line.split("c.", 1)[1].split("(", 1)[0]
                 for line in src.splitlines() if "c." in line}

    * `inspect.getsource` includes the **docstring**, and the word *"etc."*
      contains `"c."` -- so **prose decided the draw.** Two bodies whose code
      is identical classified differently if one of them said "etc.", and
      editing a comment could redden `replay` for no visible reason.
    * `split("c.", 1)` took the **first** `c.x` on a line and dropped the
      rest, so `c.strike() and c.slide(1)` read as `strike` alone -- a rider
      missed, in the quiet direction.
    * a call split across lines put its verb on a continuation line that
      `if "c." in line` never matched.

    An `ast` walk has none of the three: a docstring is a `Constant` and not
    an `Attribute`, every `c.<name>` is found wherever it sits, and line
    breaks do not survive a parse.

    `textwrap.dedent` because a body is indented by its decorator, and
    `ast.parse` refuses a leading indent.

    Still a source read rather than a header field, which is the honest
    limit: a rider a row lays by calling a *helper* is invisible here, the
    same as it was before. What changed is that the reader no longer answers
    on anything but code.
    """
    import ast
    import textwrap

    try:
        src = textwrap.dedent(source_of(declared.body))
    except (OSError, TypeError):
        return False
    try:
        tree = ast.parse(src)
    except SyntaxError:
        # A body this cannot parse is not evidence of a rider. Same
        # direction as the read failing above: say "plain" rather than
        # guess, so a parse problem cannot quietly reprice the corpus.
        return False
    verbs = {
        node.attr
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and node.value.id == "c"
    }
    return bool(verbs - _PLAIN_HIT)


def wield_options(
    candidates: list[Weapon], spent: set[str], known: list[str]
) -> list[Choice]:
    """Which of the weapons a character may carry it should actually hold.

    `outfit` used to bench every granted arm, and said why: "which of the
    weapons a character *may* carry it actually wields is a build choice, and
    nothing records one." This records one.

    `known` is the character's own rows, and it is what makes this safe. The
    naive rule -- swing whichever hits hardest -- puts a rogue's dagger away
    for a spiked chain and silently kills every light-blade Requirement the
    rogue's own cards are written against. `keeps_class_rows` counts those, so
    the rule has to beat them rather than ignore them.

    **`spent` is the refs a *feat* opened up, and nothing else.** A race trains
    a character in weapons through the same header field, so the list `outfit`
    used to build held both -- and priced a racial longsword as though a feat
    slot had been spent on it. It beat a ranger's own short swords with a
    weapon nobody chose.

    (This said *"That is not Camille's rule"*, leaning on the paraphrase
    `WEIGHTS` used to carry and `#727` withdrew. The fault is real on its
    own evidence and needs no ruling to name it.)

    **This score answers "which weapon" and cannot answer "how many".** A
    requirement is sometimes about the count rather than the kind -- a
    two-blade ranger's rows say "must be wielding two melee weapons" and name
    no group, so no word here matches them. `outfit` holds the count fixed for
    exactly that reason, and the two mechanisms together cover both shapes
    of the sentence. Neither does the other's job.
    """
    out: list[Choice] = []
    for arm in candidates:
        score, terms = _priced(
            {
                "spent_a_feat": float(arm.ref in spent),
                "keeps_class_rows": float(_rows_needing(known, arm)),
                "damage_die": _average(arm.damage),
                "high_crit": float("high crit" in arm.properties),
                "versatile": float("versatile" in arm.properties),
                "reach_weapon": float("reach" in arm.properties),
            }
        )
        out.append(Choice(ref=arm.ref, score=score, terms=terms))
    return _ranked(out)


def _leaning(declared, leg: Build, ref: str) -> int:  # noqa: ANN001
    """`chargen._leans_on`, remembered. See `_LEANS` for why that matters."""
    from . import _leans_on

    key = (ref, leg.primary, leg.secondary)
    if key not in _LEANS:
        _LEANS[key] = _leans_on(declared, leg)
    return _LEANS[key]


def _granting(declared, ref: str) -> bool:  # noqa: ANN001
    """`_hands_over_a_row`, remembered. See `_GRANTS`."""
    if ref not in _GRANTS:
        _GRANTS[ref] = _hands_over_a_row(declared)
    return _GRANTS[ref]


def _hands_over_a_row(declared) -> bool:  # noqa: ANN001
    """Does this feat's whole benefit include handing over a card?

    Read off the body, the way `_leans_on` reads it for the ability: there is
    no header field that says so. `Power.grants` does not exist -- I looked --
    and the `fNNN` / `fNNNb` suffix is not reliable either, because the pair a
    feat forms is sometimes with a card that has a number of its own
    (`f959` grants `f960b`). What is always true is that the body calls
    `c.grant_row`.
    """
    try:
        return "c.grant_row(" in source_of(declared.body)
    except (OSError, TypeError):
        return False


def _wields() -> dict[str, set[str]]:
    """Every power's weapon answer, by ref: the groups and shapes it is about.

    One query, cached, because `wield_options` asks this once per candidate
    weapon and a character has a handful of each.
    """
    global _WIELDS
    if _WIELDS is None:
        from combat_engine.db import game

        _WIELDS = {}
        for ref, raw in game().execute(
            "SELECT ref, wields FROM power WHERE wields IS NOT NULL"
        ):
            found = json.loads(raw)
            _WIELDS[ref] = {
                *found["gate_groups"], *found["gate_shapes"],
                *found["rider_groups"], *found["rider_shapes"],
            }
    return _WIELDS


def _rows_needing(known: list[str], arm: Weapon) -> int:
    """How many of this character's own rows are about what this weapon is.

    **A set intersection against `power.wields`, where this used to be a
    substring match on `requires_text` and `trigger`.** #237. Two things were
    wrong with reading those strings. They are *our* sentences, written by hand
    per row, so the vocabulary drifted row by row -- and a **rider** is not a
    requirement at all, so 39 powers that reward holding the right thing were
    invisible to it. The column is extracted once from the compendium's own
    prose and carries both relationships.

    Gate and rider are counted alike here, deliberately: this term exists to
    stop a spiked chain taking a rogue's dagger away, and a row that merely
    *pays better* for the dagger is a reason to keep it too.
    """
    words = {arm.group, *arm.properties, arm.category}
    words.discard("")
    found = _wields()
    return sum(1 for ref in known if found.get(ref, frozenset()) & words)


def beats(arm: Weapon, own: list[Weapon],
          shield: Callable[[list[Weapon]], int], spare: bool = False) -> bool:
    """Whether a hero with these weapons would hold this one instead.

    By its bonus to hit, its average damage, and the shield it leaves room for.
    No if they have none for that job: that is a second weapon, not a better one.
    """
    spare = spare and len(own) == 1
    rivals = [weapon_worth(w, shield, spare) for w in own if w.ranged == arm.ranged]
    return bool(rivals) and weapon_worth(arm, shield, spare) > max(rivals)


def weapon_worth(arm: Weapon, shield: Callable[[list[Weapon]], int],
                 spare: bool = False) -> float:
    """`spare`: the other hand would be empty but for a shield, so a versatile
    weapon gets both and does 1 more. #2037."""
    guard = shield([arm])
    grip = spare and not guard and not arm.ranged and "versatile" in arm.properties
    return arm.proficiency + _average(arm.damage) + guard + grip


def hand_to_spare(arms: Iterable[Weapon], free_hand: bool) -> bool:
    """No implement fills the other hand, and nobody is keeping it empty."""
    return not free_hand and all(
        w.group != "implement" or w.worn for w in arms)


def _shares(known: Sequence[str]) -> dict[str, float]:
    """How much of a hero's attacks are made with a weapon, and with an implement."""
    from combat_engine.engine.dsl import REGISTRY
    from combat_engine.engine.types import Keyword

    rows = [p for ref in known if (p := REGISTRY.get(ref)) is not None
            and p.attack is not None and p.level > 0]
    swung = sum(Keyword.WEAPON in p.keywords for p in rows)
    cast = sum(Keyword.IMPLEMENT in p.keywords and Keyword.WEAPON not in p.keywords
               for p in rows)
    return {"weapon": swung / (swung + cast), "implement": cast / (swung + cast)
            } if swung + cast else {}


def _casts(known: Sequence[str]) -> bool:
    """Whether more of a hero's powers are made with an implement than a weapon."""
    from combat_engine.engine.dsl import REGISTRY
    from combat_engine.engine.types import Keyword

    rows = [REGISTRY[ref].keywords for ref in known if ref in REGISTRY]
    swung = sum(Keyword.WEAPON in words for words in rows)
    cast = sum(Keyword.IMPLEMENT in words and Keyword.WEAPON not in words
               for words in rows)
    return cast > swung


def _average(damage: str) -> float:
    """The average of a printed damage expression -- `1d8` is 4.5, `2d4` is 5.

    **The count matters and reading only the faces inverts the answer.** A
    spiked chain is `2d4` and a longsword `1d8`; on faces alone the longsword
    scores twice as high and it is the weaker weapon. Caught by a fighter that
    took the chain feat and then held a racial longsword instead.
    """
    count, _, faces = (damage or "").partition("d")
    if not faces.isdigit():
        return 0.0
    dice = int(count) if count.isdigit() else 1
    return dice * (int(faces) + 1) / 2


def sample(
    options: list[Choice], rng: Random, *, top: int = 0, floor: float = FLOOR
) -> Choice | None:
    """One option, drawn with weight proportional to score. Never argmax.

    Scores are shifted so the worst option sits at `floor` rather than at zero
    or below -- a negative weight is not a probability, and a zero one makes an
    option unreachable, which is the thing this is written to avoid.

    `top` narrows the field first. See `FLOOR` for why that is necessary rather
    than tidy: on a pool of several hundred, the also-rans outweigh the good
    options by their number alone.
    """
    if not options:
        return None
    pool = _ranked(options)[: top or len(options)]
    worst = min(c.score for c in pool)
    weights = [c.score - worst + floor for c in pool]
    total = sum(weights)
    if total <= 0:
        return rng.choice(pool)
    cut = rng.random() * total
    for choice, weight in zip(pool, weights, strict=True):
        cut -= weight
        if cut <= 0:
            return choice
    return pool[-1]
