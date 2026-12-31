"""Making a character by choosing, rather than being dealt one.

`chargen` builds every character in this project and **a human cannot drive
it**. Everything that exists is an advisor: `scripts/chargen.py` is a ranking
printer that constructs nothing, and `web/chargen.html` says so outright --
*"Nothing is chosen for you"* -- keeping its state in browser memory and
posting it nowhere. There is no POST under `/api/chargen` at all. Every path
ends at a ranked list and stops. #793.

A campaign starts with somebody making a character, so this is the step that
turns the list into a `Sheet`.

## Accepting every default must reproduce the dealt character

That is the property this file is built around, and it is not a nicety. The
replay fixtures, `Party.of` and every balance figure in the project rest on
the dealt party; a maker whose defaults differed would quietly fork the two
and nobody would notice until a number moved. So the defaults come from the
*same* dealers off the *same* key shapes `Party.of` uses -- `deal_race`,
`dealt_hand`, `feats_for`, `power_swap` -- rather than from anything
re-derived here. `drivers.py chargen_defaults` asserts it.

## An interview, not a prompt loop

`interview` yields `Question`s and takes back an index. The reason is
testability: a loop built on `input()` can only be exercised by a person, and
this needs to be checkable by an instrument. The CLI passes an answerer that
reads a line; a driver passes one that always takes the default; a model
could pass one of its own.

## What a human still cannot choose

Said here rather than discovered later. **Ability scores and equipment
are still dealt**: `STANDARD_ARRAY` is fixed and its ordering is forced
by the build's primary and secondary, and `outfit` and `treasure` are
automatic off `band(level)`. Those are `chargen` changes rather than
story-engine ones, and #793 carries them.

**Skills are asked now, and this paragraph claimed the opposite in a
file that did both the things it called impossible.** It read
*"`Character` has no `skills` field at all and `_trained_skills` samples
the class pool with `rng.sample`"* -- while `interview` below computed
the trained set and passed `skills=` on the `Sheet`. The field, the
dealer's `wanted=` parameter and `meets`' skill branch were all already
there; only the question was missing. Corrected here because the next
reader of this maker reads this first.

What a person can choose here is the class, the build, the race, the feats
and the hand -- which is what `Character` already models, and is the part a
player cares most about.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator
from dataclasses import asdict, dataclass, field
from random import Random

from combat_engine import chargen
from combat_engine.chargen import choices as ranking
from combat_engine.chargen import languages, themes
from combat_engine.chargen.picks import (
    HELD,
    NEW_GIFT,
    NEW_KIND,
    PICKS,
    held_kind,
    picks_of,
    row_asks,
    teachers,
)
from combat_engine.engine.query import conjurable_weapons
from combat_engine.engine.skills import SKILLS
from combat_engine.engine.types import Ability

from . import Sheet, xp

#: How many ranked options to offer per question. Enough to choose from, few
#: enough to read. `choices.FEAT_TOP` is 24 and that is a list nobody reads.
SHOW = 8


@dataclass
class Option:
    """One thing that could be picked."""

    ref: str
    #: What it scored, for a reader who wants to know why it is in this order.
    #: `0.0` where the thing is not scored at all -- a class, a build.
    score: float = 0.0
    why: str = ""
    #: Who this is, where the option is a person: a page may draw them. #1962.
    sheet: Sheet | None = None


@dataclass
class Question:
    """One step of the interview."""

    key: str
    prompt: str
    options: list[Option] = field(default_factory=list)
    #: Index into `options`. Taking it reproduces what `Party.of` would deal.
    default: int = 0
    #: True when the answer may be repeated -- feats and powers are lists.
    many: bool = False
    #: What sort of power is asked for, and at which level it is gained. For a
    #: weapon, which hand: `main`, `off` or `far`.
    kind: str = ""
    level: int = 0
    #: Which of the powers offered suit the build. The rest are allowed.
    suits: frozenset[str] = frozenset()
    #: What cannot be picked, though a reader may want to know it is there.
    refused: tuple[str, ...] = ()
    #: Feats that only the hero's god closes, and the gods who would open each. #2345.
    godless: dict[str, tuple[str, ...]] = field(default_factory=dict)
    #: Backgrounds this hero may not have, and what each is missing. #2421.
    barred: dict[str, tuple[str, ...]] = field(default_factory=dict)
    #: And why not, said to whoever is picking.
    refused_why: str = ""
    #: Set by an answerer that means its answer, even where it is the default. A
    #: later draw may move a default and never one of these.
    meant: bool = False
    #: What a dealt hero takes in all the questions asked from this same list.
    usual: tuple[str, ...] = ()

    @property
    def dealt(self) -> str:
        return self.options[self.default].ref if self.options else ""


#: A mage's lists of two for the book, of which one is ready.
BOOKS = frozenset(f"cf:wizard-mage-f{n}" for n in (9, 10, *range(13, 20))) | {
    *chargen.SPELLBOOK}


#: The two ways to come by ability scores. #2347.
DEALT, BOUGHT = "dealt", "bought"

#: `(question) -> index into question.options`.
Answerer = Callable[[Question], int]


def take_default(question: Question) -> int:
    """The answerer a driver uses. See the module docstring."""
    return question.default


def _ranked(found: list[ranking.Choice], *, limit: int | None = SHOW) -> list[Option]:
    return [
        Option(
            ref=c.ref, score=c.score,
            why=", ".join(f"{k} {v:+.1f}" for k, v in c.why[:3]),
        )
        for c in found[:limit]
    ]


def _index_of(options: list[Option], ref: str) -> int:
    for i, option in enumerate(options):
        if option.ref == ref:
            return i
    return 0


#: The answer that means "nothing here".
NONE = "none"


_best_weapon = chargen.hurts


def job_of(ref: str) -> str:
    """Which weapon question this one answers. An implement answers up close."""
    arm = chargen.PRINTED.get(ref)
    return "far" if arm is not None and arm.ranged else "main"


def ask_arms(answer: Answerer, line: chargen.ClassLine, build: chargen.Build,
             race: str, said: set[str], odd: tuple[str, ...] = ()) -> list[str]:
    """Which weapons to start with, or `[]` for what the build starts with. #1950.

    Three questions: one to swing, one for the other hand, one for far away.
    A player who answers any of them has settled it, even on what was suggested.
    `said` is told which they answered: `main`, `off` or `far`. `odd` is what a dealt
    hero starts with in place of the build's own. #1958.
    """
    meant = False
    own = [w for w in chargen.starting_arms(line, build, race, odd)
           if w.group != "implement"]
    near = [w for w in own if not w.ranged]
    known = sorted(chargen.trained_arms(line, build, race), key=_best_weapon)

    def ask(kind: str, prompt: str, arms: list[chargen.Weapon], dealt: str) -> str:
        nonlocal meant
        options = [Option(ref=w.ref) for w in arms]
        if kind == "off" and line.shield and not build.free_hand:
            # A shield that nobody hands this hero may still be picked up. #2150.
            dealt_one = chargen._shield_for(line, [first] if first else [])
            if dealt_one:
                options.insert(0, Option(ref=chargen.EMPTY_HAND))
            if line.shield > 1 or not dealt_one:
                options.insert(0, Option(ref=chargen.LIGHT_SHIELD))
        # Only where the build starts without one: an empty list means its own.
        if kind == "off" or not dealt:
            options.insert(0, Option(ref=NONE))
        question = Question(key="arms", kind=kind, prompt=prompt, options=options,
                            default=_index_of(options, dealt or NONE))
        took = options[answer(question)].ref
        meant = meant or question.meant
        if question.meant:
            said.add(kind)
        return "" if took == NONE else took

    main = ask("main", "Which weapon do you fight with up close?",
               [w for w in known if not w.ranged], near[0].ref if near else "")
    first = chargen.PRINTED.get(main)
    off = ""
    if first is not None and first.hands == "one-handed" and not first.natural:
        # A ranger's page lets the other hand hold any one-handed weapon, and so
        # does a build that starts with such a pair. The rest need one made for it.
        any_hand = line.name == "ranger" or (
            len(near) > 1 and "off-hand" not in near[1].properties)
        off = ask("off", "What is in your other hand?",
                  [w for w in known if not w.ranged and not w.natural
                   and (w.hands == "one-handed" if any_hand else "off-hand" in w.properties)],
                  near[1].ref if len(near) > 1 else "")
    shot = [w for w in own if w.ranged]
    far = ask("far", "Which weapon do you use from far away?",
              [w for w in known if w.ranged], shot[0].ref if shot else "")
    took = [ref for ref in (main, off, far) if ref]
    same = sorted(took) == sorted(w.ref for w in own)
    return [] if same and not meant and not odd else took


#: The race's trait that borrows a power, and how often it can be used.
BORROWS = {"rt:r7-t4": "its own class", "rt:r6-t3": "another class"}


def borrowable(trait: str, cls: str, chassis: str = "", build: str = "") -> list[str]:
    """The level 1 at-will attack powers a racial trait may borrow."""
    from combat_engine.engine import AT_WILL
    from combat_engine.engine.dsl import REGISTRY

    own = trait == "rt:r7-t4"
    if own:
        return chargen.spare_at_wills(chargen.class_word(cls), chassis, build)
    word = chargen.class_word(cls)
    return sorted(
        ref for ref, p in REGISTRY.items()
        if p.cls and p.level == 1 and p.usage is AT_WILL and p.attack is not None
        and not p.unfinished and ref[1:].isdigit() and (p.cls == word) == own
        and p.cls in {chargen.class_word(c) for c in chargen.CLASSES})


def ask_people(answer: Answerer, cls: str, build: chargen.Build,
               race: str, key: str, chassis: str = "") -> tuple[str, set[str], str]:
    """What a race leaves to the player: its own +2, and one trait of several. #1950.

    `(ability, records, trait)`. The first two are empty where nobody answered: a
    dealt hero's +2 goes on its best ability.
    """
    line = chargen.RACES.get(race)
    if line is None:
        return "", set(), ""
    up, records, leg = "", set(), ""

    def ask(key: str, prompt: str, refs: list[str], usual: str = "") -> str:
        """The answer, or `""` where nobody gave one."""
        options = [Option(ref=r) for r in refs]
        question = Question(key=key, prompt=prompt, options=options,
                            default=_index_of(options, usual))
        took = options[answer(question)].ref
        return took if question.meant else ""

    if len(line.raises) > 1:
        up = ask("boost", "Which ability gets your ancestry's +2?",
                 [a.value for a in line.raises], line.taken(build)[-1].value)
    if line.fork:
        dealt = next(iter(chargen.deal_fork(race, (), key))).split(":", 2)[2]
        leg = ask("trait", "Which of these does your ancestry give you?", list(line.fork),
                  dealt) or dealt
        if leg in BORROWS:
            own = ask("borrow", f"Which power from {BORROWS[leg]}?",
                      borrowable(leg, cls, chassis, build.name))
            if own:
                records.add(f"option:{leg}:{own}")
    return up, records, leg


def ask_languages(answer: Answerer, key: str, race: str, feats: list[str],
                  theme: str, level: int, have: Iterable[str] | None = None,
                  background: str = "", pinned: Iterable[str] = ()) -> list[str]:
    """The languages a page leaves to the player. The usual ones are the dealer's. #2176.

    At a new level `have` is what was picked before, and only what is new is asked: a
    hero from before there were languages keeps their ancestry's usual ones, and their
    background's.
    """
    pinned = [*pinned]
    dealt = languages.deal(key, race, feats, theme, level, background, pinned
                           ) if have is None else []
    known, slots = languages.given(race, feats, theme, level, background, pinned)
    out, left = [], list(have or ())
    for slot in slots:
        offer = languages.offers(slot, known)
        # With every language known there is nothing to ask, and an old pick stays.
        if mine := next((p for p in left if p.partition(":")[0] == slot[0]
                         and (not offer or p.partition(":")[2] in offer)), ""):
            left.remove(mine)
            known.append(mine.partition(":")[2])
            out.append(mine)
            continue
        if not offer:
            continue
        if have is not None and slot[0] in ("born", background):
            known.append(offer[0])
            continue
        options = [Option(ref=w) for w in offer]
        usual = next((d.partition(":")[2] for d in dealt
                      if d.startswith(f"{slot[0]}:") and d.partition(":")[2] in offer), "")
        took = options[answer(Question(
            key="language", kind=slot[0], prompt="Which other language do you speak?",
            options=options, default=_index_of(options, usual)))].ref
        known.append(took)
        out.append(f"{slot[0]}:{took}")
    return out


def ask_background(answer: Answerer, cls: str, dealt: str, records: set[str],
                   show: int | None, chassis: str = "",
                   who: chargen.Character | None = None) -> str:
    """Where a hero comes from, and what it gives: +2 to one of its skills, one of them on
    the class's list, or a language its page names. #1762, #2419.

    `who` is the hero so far: what they may not have is told apart, never offered. #2421.
    """
    pool = chargen.background_picks()
    if not pool:
        return dealt
    barred = {ref: lacks for ref in pool
              if who is not None and (lacks := chargen.background_lacks(ref, who))}
    pool = {ref: skills for ref, skills in pool.items() if ref not in barred}
    # First those with a skill the class trains in: the +2 adds to the training.
    mine = {s.lower() for s in chargen.skill_pool(cls, chassis)[0]}
    refs = sorted(pool, key=lambda r: (not mine & set(pool[r]), r))[:show]
    options = [Option(ref=r) for r in ([] if dealt in refs else [dealt]) + refs]
    ref = options[answer(Question(
        key="background", prompt="Where do you come from?", options=options,
        default=_index_of(options, dealt), barred=barred))].ref
    options = [Option(ref=s) for s in pool[ref]] + [
        Option(ref=f"learn:{s}") for s in chargen.background_learnable(ref, cls, chassis)]
    spoken = languages.given(who.race, (), "", 1)[0] if who is not None else []
    if set(languages.TONGUES.get(ref, ())) - set(spoken):
        options.append(Option(ref="language"))
    if len(options) > 1:
        question = Question(key="knack", prompt="What did it leave you with?",
                            options=options, default=0)
        took = options[answer(question)].ref
        if question.meant:
            records.add(f"background:{ref}:{took}")
    return ref


def buy_scores(answer: Answerer, dealt: dict[Ability, int]) -> dict[str, int]:
    """Six scores bought with points, before the ancestry's +2s. #2347."""
    chose: dict[str, int] = {}
    for ability in Ability:
        offer = [v for v in sorted(chargen.SCORE_COST, reverse=True)
                 if chargen.can_buy([*chose.values(), v])]
        # As near the dealt score as there are points for.
        near = min(range(len(offer)), key=lambda i: abs(offer[i] - dealt[ability]))
        options = [Option(ref=str(v)) for v in offer]
        chose[ability.value] = offer[answer(Question(
            key="buy", kind=ability.value, prompt=f"What is your {ability.value}?",
            options=options, default=near))]
    return chose


def ask_god(answer: Answerer, cls: str, chassis: str, dealt: str) -> str:
    """Which god a hero follows, or none. #2345.

    A divine hero's page always names one, but for the cavalier's: "others follow no
    specific religion".
    """
    gods = sorted(chargen._all_deities())
    if not gods:
        return dealt
    must = chargen.power_source(cls) == "divine" and chassis != "cavalier"
    options = [Option(ref=r) for r in ([] if must else [NONE]) + gods]
    ref = options[answer(Question(
        key="god", prompt="Which god do you follow?", options=options,
        default=_index_of(options, dealt)))].ref
    return "" if ref == NONE else ref


def ask_first_card(answer: Answerer, theme: str, hand: list[str]) -> list[str]:
    """The hand, with the card a player picks where a theme starts with one of two."""
    pair = themes.EITHER.get(theme)
    if not pair:
        return hand
    options = [Option(ref=r) for r in pair]
    took = options[answer(Question(
        key="opens", kind=theme, prompt="Which of these powers do you start with?",
        options=options, default=0))].ref
    return [took if r in pair else r for r in hand]


def ask_theme(answer: Answerer, show: int | None, dealt: str = "") -> str:
    """One theme or none. The usual answer is `dealt`, or none. #1740."""
    refs = [NONE, *themes.themes()[:show]]
    if dealt and dealt not in refs:
        refs.insert(1, dealt)
    options = [Option(ref=r) for r in refs]
    took = options[answer(Question(
        key="theme", prompt="A theme?", options=options,
        default=_index_of(options, dealt or NONE)))].ref
    return "" if took == NONE else took


#: Feats that open one weapon of the player's choice.
ANY_WEAPON = ("f178",)


def untrained(line: chargen.ClassLine, build: chargen.Build, race: str) -> list[str]:
    """The printed weapons a hero would need a feat for."""
    known = {w.ref for w in chargen.trained_arms(line, build, race)}
    return [w.ref for w in sorted(chargen.PRINTED.values(), key=_best_weapon)
            if w.ref in chargen._bought_weapons() and w.ref not in known
            and not w.natural]


#: What to ask for a choice printed on a feat. #2122.
FEAT_ASKS = {
    "f178": "Which weapon do you learn?",
    "f1960": "Which weapon do you learn?",
    "f2624": "Which implement do you learn?",
    "f1646": "Which kind of damage does your breath deal?",
    "f2743": "Which kind of damage does your critical hit add?",
    "f2694": "Which of these powers do you learn?",
    # And on a theme. #2011.
    "x7_849f0": "Which recipe do you know?",
    "x7_864f5": "Which kind of land do you know best?",
    "x7_867f0": "Which blessing do you have?",
    "x7_867f5": "Which other blessing do you have?",
    "x7_876f0": "Which of these can you do?",
    "x7_915f0": "Which animal comes with you?",
    "x7_917f0": "Which skill do you roll twice?",
    "x7_940f0": "Which weapon do you learn?",
    "p15895": "Which kind of weapon do you call to your hand?",
    "x7_917f5": "What does your second wind bring?",
    "x7_917f10": "Which of these do you gain?",
    "x7_876f10": "Which other one can you do?",
    "x7_935f10": "Which kind of weapon do you hit harder with?",
    "x7_936f10": "Which skill gets better?",
    "x7_989f5": "Which skill do you get better at?",
    # On an ancestry's own power, and on what is worn. #2441.
    "p1448": "Which kind of damage does your breath deal?",
    "i2775x1": "Which kind of creature does it work on?",
    "i2899x1": "Which spell is in the book?",
    "i2900x1": "Which spell is in the book?",
    "i1392p1": "Which power is in the armor?",
    "i2345x1": "Which of your daily powers is bound to the rod?",
}


#: A later feature that picks again from what an earlier one left.
SECOND_OF = {"x7_867f5": "x7_867f0", "x7_876f10": "x7_876f0"}


def theme_offer(ref: str, who: chargen.Character, build: chargen.Build,
                records: Iterable[str]) -> list[str]:
    """The list for one of `chargen.OPEN_PICKS`, the usual one first."""
    if ref in SECOND_OF:
        first = SECOND_OF[ref]
        return [o for o in chargen.options_for(first)
                if f"option:{first}:{o}" not in records]
    if ref == "x7_917f10":
        flies = "x7_917f10a", "x7_917f10b"
        return list(flies if "p15890" in (who.powers or ()) else flies[::-1])
    if ref == "x7_989f5":
        return sorted(s.lower() for s in who.skills)
    known = sorted(chargen.trained_arms(who.line, build, who.race), key=_best_weapon)
    if ref == "p15895":
        shapes = {row[0] for row in conjurable_weapons()}
        return [w.ref for w in known if w.ref in shapes]
    mine = [chargen.PRINTED[a].group for a in who.arms if a in chargen.PRINTED]
    held = chargen.starting_arms(who.line, build, who.race)
    return list(dict.fromkeys(g for g in [
        *mine, *(w.group for w in held), *(w.group for w in known)] if g))


def ask_feats(answer: Answerer, feats: Iterable[str], dealt: Iterable[str],
              who: chargen.Character, build: chargen.Build) -> dict[str, tuple[str, bool]]:
    """What each new feat's own choice is, and whether the player said so. #1950, #2122.

    And each choice printed on what a theme gives. `dealt` is the records so far.
    """
    dealt = set(dealt)
    out: dict[str, tuple[str, bool]] = {}

    def questions() -> Iterator[tuple[str, tuple[str, str, list[str]] | None]]:
        # A kind of implement first: what comes after may be about it.
        for feat in sorted(feats, key=lambda f: f != NEW_KIND):
            for key in [feat] if feat in FEAT_ASKS else picks_of(feat):
                yield key, None
            # Its second question may hang on the first one's answer.
            while (said := row_asks(chargen.replace(
                    who, choices_pinned=tuple(sorted(dealt))), feat, out)) is not None:
                yield said[0], said

    for ref, said in questions():
        pick = PICKS.get(ref)
        who = chargen.replace(who, choices_pinned=tuple(sorted(dealt)))
        if said is not None:
            offer = said[2]
        elif pick is not None:
            offer = pick.offer(who, build)
        elif ref in ANY_WEAPON:
            offer = untrained(who.line, build, who.race)
        elif ref == "f2624":
            offer = list(chargen.superiors_for(who.cls, build, who.race, who.arms,
                                               teachers(who.feats, dealt), every=True))
        elif ref in chargen.OPEN_PICKS:
            offer = theme_offer(ref, who, build, dealt)
        else:
            offer = list(chargen.options_for(ref))
            if offer[0] in chargen.PRINTED:
                new = set(untrained(who.line, build, who.race))
                offer = sorted((w for w in offer if w in new),
                               key=lambda w: _best_weapon(chargen.PRINTED[w])) or offer
        if not offer:
            continue
        usual = next((o.removeprefix(f"option:{ref}:") for o in sorted(dealt)
                      if o.startswith(f"option:{ref}:")), "")
        options = [Option(ref=w) for w in offer]
        question = Question(
            key="opens", kind=pick.of or ref if pick else ref.partition(".")[0],
            prompt=said[1] if said else pick.ask if pick else FEAT_ASKS[ref],
            options=options, default=_index_of(options, usual),
            refused=tuple(pick.refused(who, build)) if pick and pick.refused else (),
            refused_why=pick.why if pick else "")
        took = options[answer(question)].ref
        out[ref] = took, question.meant
        # `x7_876f10` picks from what `x7_876f0` leaves.
        dealt = {r for r in dealt if not r.startswith(f"option:{ref}:")} | {
            f"option:{ref}:{took}"}
    return out


def ask_items(answer: Answerer, blocks: Iterable[str], leg: str, key: str,
              held: Iterable[str] = ()) -> set[str]:
    """What the hero's own items leave open, as the records a sheet keeps. #2441.

    `held` is `chargen.item_facts`: some offer only what the hero knows, or what the level
    of this copy allows.
    """
    records: set[str] = set()
    for ref in chargen.item_asks(blocks):
        usual = sorted(r[len(f"option:{ref}:"):]
                       for r in chargen.item_choices([ref], leg, key, held=held))
        offers = chargen.options_for(ref, held)
        if len(offers) <= len(usual):
            records |= {f"option:{ref}:{took}" for took in usual}
            continue
        picked: list[str] = []
        for nth in range(len(usual)):
            options = [Option(ref=o) for o in offers if o not in picked]
            many = f" ({nth + 1} of {len(usual)})" if len(usual) > 1 else ""
            question = Question(
                key="opens", kind=ref, prompt=FEAT_ASKS[ref] + many, options=options,
                default=_index_of(options, next((o for o in usual if o not in picked), "")))
            picked.append(options[answer(question)].ref)
        records |= {f"option:{ref}:{took}" for took in picked}
    return records


def ask_skills(answer: Answerer, cls: str, race: str, chassis: str,
               dealt: Iterable[str], learned: tuple[str, ...] = ()) -> frozenset[str]:
    """The skills a hero is trained in before any feat: given, and picked. `learned` is
    what a background put on the class's list. #2419."""
    pool, picks = chargen.skill_pool(cls, chassis, learned)
    granted = set(chargen.given_skills(cls, race, chassis))
    want = [s for s in sorted(dealt) if s in pool and s not in granted][:picks]
    # An ancestry that picks one more may pick from this same list, so what is over
    # is that pick.
    extra = set(dealt) - granted - set(want)
    picked: list[str] = []
    more = chargen.race_skill_pool(cls, race, chassis, learned)
    owed = next((s for s in sorted(extra) if s in more), "")
    extra.discard(owed)
    if owed and more == pool:
        # One more from the same list, so it is one question with the rest.
        want, picks = [*want, owed], picks + 1
    for slot in range(min(picks, len(pool))):
        offer = [Option(ref=s) for s in pool if s not in picked]
        if not offer:
            break
        usual = next((s for s in want if s not in picked), "")
        question = Question(
            key="skill",
            prompt=f"Skill {slot + 1} of {min(picks, len(pool))}?",
            options=offer,
            default=_index_of(offer, usual),
            many=True,
            usual=tuple(want),
        )
        picked.append(offer[answer(question)].ref)
    if owed and more != pool:
        offer = [Option(ref=s) for s in more if s not in {*picked, *granted, *extra}]
        question = Question(
            key="skill", kind="people", prompt="One more skill, from your ancestry",
            options=offer, default=_index_of(offer, owed))
        picked.append(offer[answer(question)].ref)
    return frozenset(granted | set(picked) | extra)


def ask_forks(answer: Answerer, forks: list[chargen.Fork],
              held: Iterable[str] = ()) -> set[str]:
    """The choices a class prints inside itself, as the records a sheet keeps. #2008.

    `held` is what the sheet has already."""
    records: set[str] = set()
    written: set[str] = set()
    for fork in forks:
        powers = all(ref.startswith("p") for ref in fork.offers)
        picked: list[str] = []
        many = len(fork.dealt)
        for nth in range(many):
            left = [Option(ref=ref) for ref in fork.offers if ref not in {*picked, *written}]
            usual = next((ref for ref in fork.dealt if ref not in {*picked, *written}),
                         left[0].ref)
            of = f" ({nth + 1} of {many})" if many > 1 else ""
            question = Question(
                key="known" if powers else "fork", kind=fork.ref,
                prompt=f"Your class lets you choose. Which one?{of}",
                options=left, default=_index_of(left, usual),
                many=many > 1, usual=fork.dealt)
            picked.append(left[answer(question)].ref)
        if fork.ref in chargen.SPELLBOOK:
            written |= {*picked}
        records |= {f"option:{fork.ref}:{ref}" for ref in picked}
        if fork.ref not in BOOKS:
            continue
        # Two go in the book and one is ready. A dealt mage readies the first by ref.
        both = [Option(ref=ref) for ref in sorted(picked)]
        if fork.ref in chargen.SPELLBOOK:
            # Never two of one level on the same day. #2498.
            ready = chargen.book_ready({*held, *records})
            taken = {chargen.power_level(r) for at, r in ready.items() if at != fork.ref}
            both = [o for o in both if chargen.power_level(o.ref) not in taken]
            if len(both) < 2:
                continue
        question = Question(key="ready", kind=fork.ref, options=both,
                            prompt="Which one do you have ready?")
        ready = both[answer(question)].ref
        if ready != both[0].ref:
            records.add(f"ready:{fork.ref}:{ready}")
    return records


def interview(
    answer: Answerer, *, level: int = 1, seed: int = 0, cls: str = "",
    race: str = "", show: int | None = SHOW, themed: bool = False,
) -> Sheet:
    """Walk somebody through a character and hand back a `Sheet`.

    `themed` deals a theme as the usual answer. Off for a player, who is
    asked, and whose usual answer is none. #1740.

    `cls` and `race` skip their questions, for a caller who already knows.

    `show` is how many races, feats and items to offer at once, `None` for all
    of them. Powers are always all offered. #1950.
    """
    # -- class -------------------------------------------------------------
    if not cls:
        classes = sorted(chargen.CLASSES)
        question = Question(
            key="class",
            prompt="Which class?",
            options=[Option(ref=name) for name in classes],
            default=_index_of([Option(ref=n) for n in classes], "fighter"),
        )
        cls = question.options[answer(question)].ref
    cls = cls.strip().lower()

    # -- chassis -----------------------------------------------------------
    # **This interview never asked, so a hand-made cleric was always a
    # templar and a hand-made wizard always an arcanist.** It asked class,
    # build, race, hand, feats and gear and skipped the one dimension
    # `#1191` and `#1244` are about. Asked before the build because the
    # leg pool depends on it.
    chassis_options = chargen.declared_chassis(cls)
    chassis = (
        chargen.deal_chassis(Random(f"{seed}:{cls}:chassis"), cls)
        if chargen.DEAL_BUILDS else chargen.chassis_of(cls)
    )
    if len(chassis_options) > 1:
        options = [Option(ref=name) for name in chassis_options]
        question = Question(
            key="chassis",
            prompt=f"Which {cls}?",
            options=options,
            default=_index_of(options, chassis),
        )
        chassis = options[answer(question)].ref

    # -- build -------------------------------------------------------------
    # **The legs this chassis can take, not the class's whole pool.**
    # `BUILDS` is keyed by class, so the menu offered a base sorcerer the
    # elementalist's four specialties -- a leg whose feature it can never
    # be dealt. `legs_for` is the same narrowing the dealer uses.
    legs = list(chargen.legs_for(cls, chassis))
    # Drawn rather than defaulted, for `chargen.DEAL_BUILDS`'s reason --
    # the interactive path below replaces it when somebody answers.
    # **Unweighted here, and re-drawn after the race below.** `Party.of`
    # does the same and records why: Camille's ruling weights the leg by
    # the race, and `deal_race`'s scorer wants a leg to rank races
    # against, so the race gets the unweighted draw -- which is what it
    # got before the ruling -- and the leg is re-drawn weighted. #1248.
    build = (
        chargen.deal_build(Random(f"{seed}:{cls}:build"), cls, chassis)
        if chargen.DEAL_BUILDS else chargen.build_of(cls, "")
    )
    default_build = build.name
    if len(legs) > 1:
        options = [
            Option(ref=leg.name, why=f"{leg.primary.value}/{leg.secondary.value}")
            for leg in legs
        ]
        question = Question(
            key="build",
            prompt=f"Which {cls} build?",
            options=options,
            # `build_of(cls, "")` is what every dealt character takes.
            default=_index_of(options, build.name),
        )
        build = chargen.build_of(cls, options[answer(question)].ref, chassis)
        if question.meant:
            default_build = ""

    def which_beast() -> set[str]:
        fork = chargen.beast_fork(build, seed, cls)
        if fork is None:
            return set()
        options = [Option(ref=ref) for ref in fork.offers]
        question = Question(key="beast", kind=fork.ref, prompt="Which beast goes with you?",
                            options=options, default=_index_of(options, fork.dealt[0]),
                            usual=fork.dealt)
        return {f"option:{fork.ref}:{options[answer(question)].ref}"}

    # Right after the build, unless the ancestry may still change it below. #2440.
    beast = which_beast() if not default_build else set()

    # -- race --------------------------------------------------------------
    if chargen.DEAL_RACES and not race:
        # **The dealer, off the key `Party.of` uses.** Re-deriving a "best
        # race" here would be a second opinion, and the two would drift.
        dealt = chargen.deal_race(Random(f"{seed}:{cls}:race"), cls, build)
        options = _ranked(ranking.race_options(cls, level, build), limit=show)
        if dealt and dealt not in [o.ref for o in options]:
            options.insert(0, Option(ref=dealt, why="what you would be dealt"))
        question = Question(
            key="race",
            prompt="Which ancestry?",
            options=options,
            default=_index_of(options, dealt),
        )
        race = options[answer(question)].ref if options else dealt

    # -- the leg again, now that the race is known -------------------------
    #
    # The interview offers the leg **before** the race, which is the order
    # a player expects and the order this file has always used. So the
    # weighted draw happens here instead, and only when the default was
    # taken: somebody who answered the build question chose, and a draw
    # must not overrule an answer.
    if chargen.DEAL_BUILDS and race and build.name == default_build:
        build = chargen.deal_build(
            Random(f"{seed}:{cls}:build"), cls, chassis, race)
    beast = beast or which_beast()

    race_up, records, leg = ask_people(answer, cls, build, race, f"{seed}:{cls}", chassis)
    records |= beast
    # Dealt on its own key, so asking moves no other draw. #1156, #1762.
    # The god first: some backgrounds ask for one. #2421.
    god = ask_god(answer, cls, chassis, chargen.deal_deity(
        Random(f"{seed}:{cls}:deity"), cls) if chargen.DEAL_DEITY else "")
    so_far = chargen.Character(cls=cls, level=level, build=build.name, race=race,
                               chassis=chassis, worships=god)
    history = ask_background(
        answer, cls, chargen.deal_background(Random(f"{seed}:{cls}:background"), so_far),
        records, show, chassis, so_far)
    race2, race2_power = chargen.deal_second_race(
        Random(f"{seed}:{cls}:second-race"), race, cls, build)

    # -- skills ------------------------------------------------------------
    # Before the powers, as on the page: some powers and feats ask for one. #2026.
    # The default is the dealer's own pick, slot by slot.
    stream = Random(f"{seed}:{cls}:skills")
    learned = chargen.background_learned(history, records)
    before = ask_skills(
        answer, cls, race, chassis,
        chargen.class_training(cls, race, stream, chassis=chassis, learned=learned), learned)
    theme = ask_theme(answer, show, chargen.deal_theme(
        Random(f"{seed}:{cls}:theme"), race, cls, build, sorted(before), level)
        if themed else "")

    inside = ask_forks(answer, chargen.class_forks(
        cls, level, build, chassis, race, seed))
    records |= inside

    # -- the hand ----------------------------------------------------------
    # `race=` for the reason `Party.of` passes it: the hand now depends on
    # the pre-feat trained set, and `drivers.chargen_defaults` asserts this
    # dealer and that one produce the identical `Sheet`. #1162.
    line = chargen.Character(cls=cls, level=level, build=build.name, chassis=chassis).line
    said: set[str] = set()
    # Only somebody dealt: a player is shown what the build starts with. #1958.
    odd, lean = chargen.odd_gear(seed, cls, level, build, chassis, race, before, theme
                                 ) if show is not None else ((), "")
    arms = ask_arms(answer, line, build, race, said, odd)
    armed = chargen.armed_with(build, odd)

    def _pick_the_power(slot: chargen.PowerSlot) -> str:
        # All of them, best first, with what suits this build ahead of the rest.
        # What the ancestry already gave is not learned twice. #2442.
        have = {r.rpartition(":")[2] for r in records if r.startswith(f"option:{leg}:")}
        left = [r for r in slot.offers if r not in have] or list(slot.offers)
        found = ranking.power_options(left, cls, build)
        options = _ranked(
            sorted(found, key=lambda c: c.ref not in slot.suits), limit=len(found))
        if not slot.dealt:
            options.insert(0, Option(ref=NONE))
        which = f" ({slot.nth + 1} of {slot.of})" if slot.of > 1 else ""
        question = Question(
            key="power",
            prompt=f"Which level {slot.level} {slot.kind} power?{which}",
            options=options,
            default=_index_of(options, slot.dealt or NONE),
            many=True,
            kind=slot.kind,
            level=slot.level,
            suits=slot.suits,
            usual=slot.usual,
        )
        return options[answer(question)].ref

    hand = chargen.dealt_hand(seed, cls, level, build, who_chassis=chassis,
                              race=race, choose=_pick_the_power, arms=arms, lean=lean,
                              theme=theme, trained=before, pinned=tuple(inside))
    hand = ask_first_card(answer, theme, hand)

    # **And the ability array, which is `#793`'s item (3) and the SEVENTH
    # thing this function has had to be taught rather than inherit.**
    # `chargen.base_scores` prefers a chosen array over the class page's
    # own arrangement, and `Sheet.scores` carries it -- so the only thing
    # missing was a person being asked.
    #
    # One question per array VALUE, offering the abilities not yet
    # assigned, and **defaulting to what the dealer chose for that
    # value** -- so taking every default reproduces `Party.of` field for
    # field, which is the property this whole function is built around
    # and the one `drivers.chargen_defaults` asserts.
    #
    # The BASE array, before the race's +2s. `scores_for` returns the
    # base and all three of its readers add the race on top, so asking
    # about the final numbers would count the race twice.
    dealt_scores = chargen.scores_for(
        chargen.Character(cls=cls, level=level, build=build.name).line,
        build)
    order = sorted(dealt_scores, key=lambda a: (-dealt_scores[a], a.value))
    left = list(order)
    ways = [Option(ref=DEALT), Option(ref=BOUGHT)]
    bought = ways[answer(Question(
        key="way", prompt="Use the six numbers, or buy your own?",
        options=ways))].ref == BOUGHT
    chose: dict[str, int] = buy_scores(answer, dealt_scores) if bought else {}
    for slot, ability in enumerate([] if bought else order):
        value = dealt_scores[ability]
        offer = [Option(ref=a.value) for a in left]
        question = Question(
            key="ability",
            prompt=f"Which ability takes the {value}? "
                   f"({slot + 1} of {len(order)})",
            options=offer,
            default=_index_of(offer, ability.value),
        )
        took = offer[answer(question)].ref
        chose[took] = value
        left = [a for a in left if a.value != took]
    like = chargen.Character(cls, level, build=build.name, race=race,
                             chassis=chassis, scores=chose, race_up=race_up,
                             choices_pinned=(*beast, *([f"manifest:{race}:{leg}"] if leg else [])))

    # The dealer draws its feats without a look at the god, so `like` names none.
    faithful = chargen.replace(like, worships=god, skills=tuple(sorted(before)))

    # -- feats -------------------------------------------------------------
    meant_feats: list[str] = []

    def pick_the_feat(slot: int, want: str, held: list[str]) -> str:
        """A player may take any feat the hero can have by now, dealt or not."""
        legal = ranking.legal_feats(cls, level, build, race, held,
                                    skills=sorted(before), like=faithful)
        broke = chargen.cannot_pay(legal, hand, held[len(hand):], cls)
        legal = [f for f in legal if f not in broke]
        found = ranking.feat_options(legal, cls, armed, list(hand),
                                     chargen.learned_arms(race, held), held, chassis)
        ranked = _ranked(found, limit=show)
        fitting = frozenset(o.ref for o in ranked)
        if show is None:
            # The ranker leaves out what pays off through a weak ability. A
            # player is shown those as well, last.
            ranked += [Option(ref=r) for r in legal if r not in fitting]
        if want and want not in [o.ref for o in ranked]:
            ranked.insert(0, Option(ref=want, why="what you would be dealt"))
        if not ranked:
            return ""
        question = Question(
            key="feat",
            prompt=f"Feat {slot + 1} of {chargen.feat_slots(level, race)}?",
            options=ranked,
            default=_index_of(ranked, want) if want else 0,
            many=True,
            suits=fitting,
            refused=tuple(sorted(broke)),
            # A player's page only: it says why a feat is shut.
            godless=ranking.shut_by_god(faithful, held) if show is None else {},
        )
        took = ranked[answer(question)].ref
        if question.meant:
            meant_feats.append(took)
        return took

    taken = chargen.feats_for(
        cls, level, armed, Random(f"{seed}:{cls}:{build.name}:feats"), list(hand),
        race, skills=sorted(before), like=like, choose=pick_the_feat,
    )

    # **The same swap `spawn` and `Party.of` both make.** A feat that hands
    # over a card takes one back, so a hand pinned before the swap is a hand
    # `spawn` would then alter -- the drift `Sheet.powers` exists to stop.
    ask = ask_trades(answer)
    kept = chargen.keep_swapped(list(hand), chargen.power_swap(
        list(hand), list(taken), record=records, cls=cls, level=level,
        multiclass=chargen.multiclass_from(taken), choose=ask), records)
    kept = chargen.power_buys(
        kept, taken, level, build, f"{seed}:{cls}", record=records, choose=ask,
        skills=sorted(before), cls=cls, race=race)
    # A class feature that a feat took goes with the choice made inside it. #2126.
    gone = {r.split(":", 2)[2] for r in records if r.startswith("traded:")}
    records -= {r for r in records if r.startswith("option:")
                and any(r.startswith(f"option:{ref}:") for ref in gone)}
    # **The kit too, because this is the second dealer and they must not
    # fork.** `drivers.chargen_defaults` asserts that `dealt()` and
    # `Party.of` produce the identical `Sheet`, and it caught exactly this:
    # `#1101` pinned the kit in `Party.of` and left the maker dealing none,
    # so all four classes came back `kit: dealt [...] made []`.
    #
    # Keyed the same way, off the same stream, so the two agree by
    # construction rather than by being checked -- which is this function's
    # whole job, and why its docstring calls itself "the control".
    # **And now the kit is ASKED, which is `#793`'s item (4) and the last
    # of its four.** `chargen.treasure` takes a `choose=` callback: it
    # builds the slot's pool, draws its own answer, and hands both over.
    # Returning the row it was given is the dealer's answer, so
    # `take_default` reproduces `Party.of` field for field -- the property
    # `drivers.chargen_defaults` asserts.
    #
    # **One pool, not two.** A second function rebuilding the pool here is
    # the exact fork that comment above records being caught once already.
    #
    # Ranked by what a guide thought of the item, which is the same
    # judgement `_pick_item` weights its draw by, and cut to `SHOW` --
    # a weapon slot is up to 82 candidates and that is a list nobody
    # reads. **The dealt row is kept in the offer whatever its rating**,
    # or the default would point at something else and taking it would
    # not reproduce the deal.
    def _pick_the_item(pool: list, dealt: dict) -> dict:
        from combat_engine.ratings import UNRATED, rating

        scored = sorted(
            pool,
            key=lambda r: (-(rating(r["ref"], cls) or UNRATED), r["ref"]),
        )
        shown = scored[:show]
        if all(r["ref"] != dealt["ref"] for r in shown):
            shown = [dealt, *shown[:-1]]
        offer = [
            Option(ref=r["ref"], score=rating(r["ref"], cls) or UNRATED)
            for r in shown
        ]
        question = Question(
            key="item",
            prompt=f"Which {dealt['slot'] or 'item'}? "
                   f"(+{dealt['plus']}, {len(pool)} would fit)",
            options=offer,
            default=_index_of(offer, dealt["ref"]),
        )
        want = offer[answer(question)].ref
        return next((r for r in pool if r["ref"] == want), dealt)

    trained = sorted(ask_taught(answer, taken, stream, before, records))
    # **And the consumables, which is the fifth thing in this list and the
    # fifth time the rule above has caught the same shape.** `#1233` pinned
    # them in `Party.of` and left this dealer dealing none, so all four
    # classes came back `consumables: dealt {...} made {}` -- the kit
    # comment two paragraphs up describes the identical failure from
    # `#1101`. Same key, same stream.
    potions: dict[str, int] = {}
    for ref in chargen.deal_consumables(
        level, Random(f"{seed}:{cls}:consumables")
    ):
        potions[ref] = potions.get(ref, 0) + 1
    # **And the build options, which is the SIXTH thing in this list and
    # the sixth time the rule above has caught the same shape.** `#1727`
    # pinned them in `Party.of` -- so a character's forks stop being
    # re-drawn off the fight's seed -- and left this dealer pinning none.
    # Three classes came back `choices: dealt [...] made []` within a
    # minute of the pin landing, the warlock naming five forks.
    #
    # Same key, same stream, and the arguments are `Party.of`'s: the hand
    # and the feats together, because a `cf:` row or an item power can
    # carry a `BUILD_OPTIONS` entry as readily as a feat.
    def forks(pinned: tuple[str, ...] = ()) -> set[str]:
        return chargen._build_options(
            [*taken, *kept], None, build.name,
            key=f"{seed}:{cls}:build-option", pinned=pinned,
            usable=chargen.superiors_for(cls, build, race, arms, teachers(taken, pinned)))

    # A weapon a player took a feat for is held, unless they said to hold another for
    # the same job: a bow for far away says nothing about up close. #2022, #2113.
    def hold(ref: str) -> None:
        if job_of(ref) not in said:
            records.add(f"hold:{ref}")

    for arm in chargen.proficiency([f for f in meant_feats if f != NEW_KIND]):
        hold(arm.ref)
    dealt_forks = forks()
    asks = chargen.Character(cls, level, build=build.name, race=race, chassis=chassis,
                             arms=tuple(arms), feats=taken, powers=kept,
                             skills=tuple(trained), theme=theme)
    asks = train(asks, answer, seed=seed, due=themes.lessons(theme, kept))
    also = ""
    trained = sorted(asks.skills)
    records |= set(asks.choices_pinned)
    for ref, (took, meant) in ask_feats(
            # The ancestry's own power is dealt with the race and isn't in the hand. #2441.
            answer, [*taken, *kept, *([leg] if leg in FEAT_ASKS else [])],
            dealt_forks | chargen.deal_fork(race, (), f"{seed}:{cls}", leg), asks, build).items():
        if ref == NEW_GIFT and meant:
            also = took
        if ref in HELD and (meant or (ref == NEW_KIND and ref in meant_feats)):
            records -= {f"hold:{held_kind(records)}"}
            records |= {f"option:{ref}:{took}", f"hold:{took}"}
        elif meant:
            records.add(f"option:{ref}:{took}")
            if took in chargen.PRINTED and ref != "p15895":
                hold(took)
    # After the feats' own choices, since one says which implement is in hand. #2443.
    kit = [
        asdict(magic)
        for magic in chargen.treasure(
            chargen.Character(cls, level, build=build.name, race=race,
                              chassis=chassis,
                              powers=list(kept), feats=list(taken),
                              arms=tuple(arms), choices_pinned=tuple(sorted(records))),
            Random(f"{seed}:{cls}:gear"),
            choose=_pick_the_item,
        )
    ]
    records |= ask_items(answer, [p for k in kit for p in k["powers"]], build.name,
                         f"{seed}:{cls}:build-option", chargen.item_facts(kit, [*kept, *taken]))
    picked = sorted(forks(tuple(records)) | records
                    | chargen.deal_fork(race, taken, f"{seed}:{cls}", leg, also))
    return Sheet(
        cls=cls, level=level, build=build.name, race=race, chassis=chassis,
        powers=kept, feats=taken, kit=kit, skills=trained,
        background=history, theme=theme, worships=god,
        race2=race2, race2_power=race2_power, consumables=potions, choices=picked,
        scores=chose, arms=arms, race_up=race_up, xp=xp.at(level),
        languages=ask_languages(answer, f"{seed}:{cls}", race, taken, theme, level,
                                background=history, pinned=picked),
    )


def dealt(cls: str, *, level: int = 1, seed: int = 0, race: str = "",
          themed: bool = False) -> Sheet:
    """What `Party.of` would deal for that class. The control."""
    return interview(take_default, level=level, seed=seed, cls=cls, race=race,
                     themed=themed)


#: What each part of a trade is called on the page.
_TRADES = {
    "out": "Which of your powers do you give up for it?",
    "in": "Which power do you learn in its place?",
    "buy": "Which power does it teach you?",
}


def ask_trades(answer: Answerer) -> Callable[[str, str, list[str], str], str]:
    """What a feat takes from the hand and what it brings, asked as `power_swap` gets
    to it. A trade nobody spoke for is left to the fight, as it was. #2448."""
    said: set[str] = set()

    def ask(feat: str, part: str, offer: list[str], usual: str) -> str:
        # A class feature that trades is drawn as it always was.
        if not feat.startswith("f"):
            return "" if part == "in" else usual
        if len(offer) > 1:
            options = [Option(ref=p) for p in [usual, *(p for p in offer if p != usual)]]
            question = Question(key="opens", kind=feat, prompt=_TRADES[part], options=options)
            took = options[answer(question)].ref
            if question.meant:
                said.add(feat)
        else:
            took = usual
        return took if part != "in" or feat in said else ""

    return ask


def ask_taught(answer: Answerer, feats: Iterable[str], stream: Random,
               before: Iterable[str], records: set[str]) -> set[str]:
    """What a new hero is trained in once their feats have taught them. #2448.

    A feat with a list asks, and `records` says what it gave, as `train` has it."""
    has = set(before)
    for ref in feats:
        dealt = chargen.skills_taught([ref], stream, has=has)
        offered, choice = chargen.skills_offered(ref)
        new = [s for s in offered if s not in has]
        if not choice or not new:
            has |= dealt
            continue
        usual = next(iter(dealt))
        question = Question(
            key="skill", kind=ref, prompt="Which skill does your feat train?",
            options=[Option(ref=s) for s in new], default=new.index(usual))
        took = new[answer(question)]
        if question.meant or took != usual:
            records.add(f"trained:{ref}:{took}")
        has.add(took)
    return has


def train(who: chargen.Character, answer: Answerer | None, *,
          seed: int = 0, due: Iterable[str] | None = None) -> chargen.Character:
    """The skills this hero's feats and theme train and they have not got. #2130, #2011.

    With nobody to answer, only what is known without asking. What each feat gave is
    written down, so a feat traded away takes its skill along.
    """
    paid = {c.split(":")[1] for c in who.choices_pinned if c.startswith("trained:")}
    if due is None:
        due = [*chargen.skills_due(who),
               *(themes.lessons(who.theme, who.powers or ()) if who.skills else ())]
    for ref in (r for r in due if r not in paid):
        has = {s.lower() for s in who.skills}
        if ref in themes.TRAINS:
            who = _theme_lesson(who, ref, answer, seed)
            continue
        offered, choice = chargen.skills_offered(ref)
        new = [s for s in offered if s not in has]
        if choice and new:
            if answer is None:
                continue
            usual = Random(f"{seed}:{ref}:trains").choice(new)
            new = [new[answer(Question(
                key="skill", kind=ref, prompt="Which skill does your feat train?",
                options=[Option(ref=s) for s in new], default=new.index(usual)))]]
        who = chargen.replace(
            who, skills=tuple(sorted({*who.skills, *new})),
            choices_pinned=(*who.choices_pinned, *(f"trained:{ref}:{s}" for s in new or [""])))
    return who


def _theme_lesson(who: chargen.Character, ref: str, answer: Answerer | None,
                  seed: int) -> chargen.Character:
    """One skill off a theme's list. With nobody to answer, the usual one."""
    has = {s.lower() for s in who.skills}
    pool = themes.TRAINS[ref]
    new = [s for s in pool if s not in has]
    if not new and ref == "x7_1021":
        new = sorted(set(SKILLS) - has)
    offer, prompt = ((new, "Which skill does your theme train?") if new else
                     (list(pool), "You are trained in all of these. Which one gets better?"))
    usual = Random(f"{seed}:{ref}:trains").choice(offer)
    took = usual if answer is None or len(offer) == 1 else offer[answer(Question(
        key="skill", kind=ref, prompt=prompt,
        options=[Option(ref=s) for s in offer], default=offer.index(usual)))]
    if new:
        return chargen.replace(who, skills=tuple(sorted({*who.skills, took})),
                               choices_pinned=(*who.choices_pinned, f"trained:{ref}:{took}"))
    return chargen.replace(who, choices_pinned=(
        *who.choices_pinned, f"trained:{ref}:", f"option:{ref}:{took}"))


def level_up(sheet: Sheet, answer: Answerer, *, seed: int = 0) -> chargen.Character:
    """One level, with a player choosing. #1951.

    Taking every suggestion is `chargen.advance`, with the level's new choices
    written down. The swap comes first: what is learnt next may build on it.
    """
    who = sheet.character
    build, records = who.chosen, set(who.choices_pinned)

    def forget(ref: str) -> None:
        gone = [r for r in records if r.startswith(
            (f"option:{ref}:", f"option:{ref}.", f"swapped:{ref}:", f"points:{ref}:"))]
        records.difference_update(gone)
        if ref == NEW_GIFT:
            records.difference_update(
                [f"manifest:{who.race}:{r.split(':', 2)[2]}" for r in gone])
        # The kind of implement it put in hand goes with it.
        if ref in HELD:
            records.difference_update([f"hold:{r.split(':', 2)[2]}" for r in gone])

    # The scores go up first: a feat may ask for the new number. #1989.
    if who.level + 1 in chargen.RISES:
        usual = [build.primary.value, build.secondary.value]
        # A level passed before anybody was asked keeps the dealer's pair.
        before = chargen.RISES.index(who.level + 1) - len(who.rises) // 2
        picked: list[str] = []
        has = chargen.scores_at(who, who.line, build)
        for want in usual:
            options = [Option(ref=a.value, score=has[a]) for a in chargen.Ability
                       if a.value not in picked]
            picked.append(options[answer(Question(
                key="rise", prompt="Which abilities go up by 1?", options=options,
                default=_index_of(options, want), usual=tuple(usual)))].ref)
        who = chargen.replace(who, rises=(*who.rises, *usual * before, *picked))

    # "One change at each level", and it is up to the player whether to.
    soon = chargen.replace(who, level=min(who.level + 1, chargen.HEROIC_TOP))
    offer = [Option(ref=NONE), *(Option(ref=r) for r in chargen.droppable(soon, seed=seed))]
    drop = offer[answer(Question(
        key="out", prompt="Give up one thing you chose before?", options=offer))].ref
    if drop != NONE:
        offer = [Option(ref=NONE), *(Option(ref=r) for r in
                                     chargen.swaps_for(soon, drop, seed=seed))]
        take = offer[answer(Question(
            key="in", kind=drop, prompt="What do you take in its place?", options=offer))].ref
        if take != NONE:
            who = chargen.replace(chargen.retrain(soon, drop, take), level=who.level)
            forget(drop)
            for record in [r for r in records if r.startswith(f"trained:{drop}:")]:
                records.discard(record)
                who = chargen.replace(who, skills=tuple(
                    s for s in who.skills if s != record.rpartition(":")[2]))
            # What a feat bought goes with it.
            for record in [r for r in records if r.startswith(f"bought:{drop}:")]:
                records.discard(record)
                who = chargen.replace(who, powers=[
                    p for p in who.powers if p != record.split(":", 2)[2]])
            # A feat that took a power gives it back.
            for record in [r for r in records if r.startswith(f"traded:{drop}:")]:
                records.discard(record)
                who = chargen.replace(who, powers=[*who.powers, record.split(":", 2)[2]])

    def power(slot: chargen.PowerSlot) -> str:
        first = [r for r in slot.offers if r == slot.dealt]
        refs = [*first, *(r for r in slot.offers if r in slot.suits and r not in first),
                *(r for r in slot.offers if r not in slot.suits and r not in first)]
        options = [Option(ref=r) for r in refs]
        return refs[answer(Question(
            key="power", kind=slot.kind, level=slot.level, prompt="Which power do you learn?",
            options=options, suits=slot.suits))]

    def feat(legal: list[str], usual: str) -> str:
        found = ranking.feat_options(
            legal, who.cls, build, who.powers,
            chargen.learned_arms(who.race, who.feats), who.feats, who.chassis)
        ranked = [o.ref for o in _ranked(found, limit=None)]
        # What a feat already held leads to suits the hero. The page puts it first. #1950.
        onward = [r for r in legal if chargen.builds_on(r) & set(who.feats)]
        refs = list(dict.fromkeys([*([usual] if usual else []), *ranked, *legal]))
        return refs[answer(Question(
            key="feat", prompt="Which feat do you take?", options=[Option(ref=r) for r in refs],
            suits=frozenset([*onward, *ranked]),
            godless=ranking.shut_by_god(soon, [*who.powers, *who.feats])))] if refs else ""

    who = chargen.replace(who, choices_pinned=tuple(sorted(records)))
    up = chargen.advance(who, seed=seed, power=power, feat=feat, trade=ask_trades(answer))
    # What the class lets a hero of this level choose: a stance, a school, two spells.
    gained = chargen.forks_gained(up, who.powers, seed)
    inside = ask_forks(answer, gained, records)
    up = chargen.replace(up, powers=chargen.picks_instead(up.powers, gained, inside))
    records = set(up.choices_pinned) | inside
    new = [f for f in up.feats if f not in sheet.feats]
    def drawn(pinned: Iterable[str]) -> set[str]:
        return chargen._build_options(
            [*(p for p in up.powers if p not in sheet.powers), *new], None, build.name,
            key=f"{seed}:{up.cls}:build-option", pinned=tuple(pinned),
            usable=chargen.superiors_for(up.cls, build, up.race, up.arms,
                                         teachers(up.feats, pinned)))

    gives = [p for p in up.powers if p not in sheet.powers and themes.asks(p)]
    for ref, (took, _) in ask_feats(
            answer, [*new, *gives], drawn(records) | records, up, build).items():
        records.add(f"option:{ref}:{took}")
        if ref == NEW_GIFT:
            records.add(f"manifest:{up.race}:{took}")
    records |= drawn(records)
    up = train(chargen.replace(up, choices_pinned=tuple(records)), answer, seed=seed)
    return chargen.replace(
        up, choices_pinned=tuple(sorted(up.choices_pinned)), languages=tuple(ask_languages(
            answer, "", up.race, up.feats, up.theme, up.level, sheet.languages,
            up.background, up.choices_pinned)))
