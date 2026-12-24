"""The mage's own ladder, and the arcanist's last two orb masteries -- the
30 rows that stood between `#642`'s wave and every printed chassis being
complete.

`features/arcanist.py` wrote the mage's eighteen school options (six
Apprentice, six Expert, six Master) and the witch's and sha'ir's rows. It
did not write the **parents** those eighteen hang under, nor the mage's own
spellbook ladder. This file is both.

    f0  the Apprentice school   a pointer: the six options carry `on_leg`
    f4  the Expert school       a pointer
    f6  the Master school       a pointer
    f1  the spellbook           the same mechanic three chassis print
    f2  a power grant
    f7  +3 to five skills       written, not marked
    f8  a short-rest power swap one symbol
    19  "add two of the following powers" and no list -- `defect=`
     2  "two" and "three of the following powers", same shape

## The three school parents are pointers and that is the whole of them

Every one of the eighteen options carries an `on_leg` header for its
school -- `chargen.leg_named_by` reads `enchantment`, `evocation`,
`illusion`, `necromancy`, `nethermancy`, `pyromancy` off each -- and the
mage's legs **are** the six schools. So `chargen.loadout` deals a mage
exactly the three options its leg names and the parents have nothing to
choose: no `chargen.BUILD_OPTIONS` entry, no index arithmetic, no
`c.chosen_option`.

That is the opposite of every fork `#642`'s wave added, and the reason is
worth the line: a choice recorded as a **leg** needs no second axis, and
the mage is the one chassis whose printed fork already was one. The
warlock's pacts are legs too and could not do this, because the hexblade's
and binder's option counts do not align with the seven (`#1264`); the
warpriest's domains are *not* legs and had to become a `BUILD_OPTIONS`
entry read by index.

So three shapes for the same printed sentence across four chassis, each
decided by what the data can support rather than by preference.
"""

from __future__ import annotations

from typing import Any

from combat_engine.content.features.controllers import orb_imposition
from combat_engine.engine import (
    ENCOUNTER,
    FREE,
    NO_TARGET,
    PERSONAL,
    ActionType,
    Build,
    Cast,
    Keyword,
    Powers,
    ShortRested,
    Usage,
    When,
    get,
    power,
)

#: The five skills `-f7` names, in the card's order.
_LORE = ("arcana", "dungeoneering", "history", "nature", "religion")


def _pointer(ref: str, which: str, level: str) -> object:
    """One of the three school parents.

    A pointer and nothing else: the six options below it each carry an
    `on_leg` header for their school, and the mage's legs are the six
    schools, so `loadout` has already dealt the right one. Granting here
    would deal the same card twice, which is `arcanist.py`'s own rule.
    """

    @power(
        ref,
        level=0,
        cls="wizard",
        usage=ENCOUNTER,
        action=ActionType.NONE,
        reach=PERSONAL,
        target=NO_TARGET,
        keywords=[Keyword.ARCANE],
        out_of_combat=True,
    )
    def row(c: Cast) -> None:
        pass

    row.__name__ = "mage_school_" + ref.rsplit("-f", 1)[-1]
    row.__doc__ = (
        f'*"Choose {which}. You gain the {level} Mage benefit associated '
        'with that school."*\n\n'
        "A **pointer**, and deliberately inert. The six options under this "
        "ref each carry `on_leg` for their school and the mage's legs are "
        "the six schools, so `chargen.loadout` deals the right one without "
        "this row doing anything -- granting here would deal the same card "
        "twice, which is `arcanist.py`'s rule.\n\n"
        "`out_of_combat=True` rather than an empty body with no marker: "
        "the row is complete and a fight has no use for it, and the sweep "
        "credits it as *silent on a board as claimed* instead of reporting "
        "it newly silent."
    )
    return row


mage_school_0 = _pointer(
    "cf:wizard-mage-f0", "a school of magic", "Apprentice")
mage_school_4 = _pointer(
    "cf:wizard-mage-f4",
    "one of the schools for which you have the Apprentice benefit", "Expert")
mage_school_6 = _pointer(
    "cf:wizard-mage-f6",
    "one of the schools for which you have the Expert benefit", "Master")


@power(
    "cf:wizard-mage-f1",
    level=0,
    cls="wizard",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.ARCANE],
)
def mage_spellbook(c: Cast) -> None:
    """The spellbook, and preparing out of it.

    The third chassis to print this mechanic -- `cf:wizard-arcanist-f2`
    and `cf:wizard-bladesinger-f3` are the other two -- and written the
    same way for the judgement `controllers_sa.py` records: preparing
    happens after an extended rest, the engine has no rest, so it happens
    when the fight starts, which is the same moment for everything that
    reads it.

    One daily and one utility out of the book into a slot standing empty.
    It does not swap a prepared power for an equivalent one: the slot
    count never changes, so a swap has to prefer one row over another and
    nothing here can.
    """
    book = c.spellbook()
    known = c.world.get(c.me, Powers)
    if not book or known is None:
        return
    for slot in (Usage.DAILY, Usage.ENCOUNTER):
        options = [ref for ref in book
                   if (p := get(ref)) is not None and p.usage is slot]
        prepared = [ref for ref in known.known
                    if (p := get(ref)) is not None
                    and p.usage is slot and p.level > 0]
        if not options or prepared:
            continue
        pick = c.choose(options, f"{c.ref}: which {slot.value} to prepare")
        if pick is not None:
            c.prepare(pick)


@power(
    "cf:wizard-mage-f2",
    level=0,
    cls="wizard",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.ARCANE],
)
def mage_ritual(c: Cast) -> None:
    """"You gain the p463 power."

    A no-op grant on the hand a level-1 mage is dealt: `p463` is a level-1
    wizard at-will, so it is inside `loadout`'s pool.
    `cf:wizard-bladesinger-f8` grants the same ref for the same reason.
    """
    c.grant_row("p463", on=c.me, until=When.ENCOUNTER)


@power(
    "cf:wizard-mage-f7",
    level=0,
    cls="wizard",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.ARCANE],
)
def mage_lore(c: Cast) -> None:
    """"You gain a +3 bonus to Arcana checks, Dungeoneering checks, History
    checks, Nature checks, and Religion checks."

    **Written rather than marked `narrative=`**, and the five calls are
    why: `c.bonus(f"skill:{name}", ...)` is a real key that
    `chargen.skill_check` reads, and the witch's covens lay exactly this
    for two skills. A row whose clause has a writer is not narrative --
    `content/CLAUDE.md`'s word for that case is *finished*.

    Five calls and not one, because each skill is its own key -- the same
    reason AC and Reflex are two `c.bonus` calls in four other rows of
    this wave.

    Untyped: a class feature stacks with everything and the card prints no
    type word.
    """
    for skill in _LORE:
        c.bonus(f"skill:{skill}", 3, on=c.me, until=When.ENCOUNTER,
                kind="untyped")


@power(
    "cf:wizard-mage-f8",
    level=0,
    cls="wizard",
    usage=ENCOUNTER,
    action=ActionType.NONE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.ARCANE],
)
def mage_recall(c: Cast) -> None:
    """"When you take a short rest, you can replace one unexpended `c9`
    attack power with another from your spellbook of the same level or
    lower."

    **Written, and the symbol it waited on was the wrong question.**
    `turns.short_rest(swap=)` asked for a parameter on the rest, and the
    rest does not need one: it needs a *moment*, and `#498` built that.
    `turns._rest_window` arms every resting creature's traits and only
    then emits `ShortRested`, so a watch laid by this body during the
    arming catches the event it was armed for. Inside a fight nothing
    emits `ShortRested`, so the same watch laid at encounter start never
    fires -- which is the printed restriction, got for free.

    `#498`'s own docstring is the warning worth repeating: three class
    features and five feats were written against `events.ShortRested`,
    **all audited green, and every one of them was dead** in both of
    `fight.py`'s paths. The audit board arms traits and then provokes, so
    it cannot see this. `drivers.mage_short_rest_swap` plays a real
    `turns.short_rest` instead, which is the only thing that can.

    A **short** rest, and `cf:wizard-witch-f3` waits on the *other* one.
    That distinction stands: a short rest happens several times a day and
    an extended rest once, and the two rows are not the same mechanic.

    **Three existing verbs do the work and none was a gap:**

    * `c.unspent(cls=, usage=, attacks=True)` is *"one unexpended `c9`
      attack power"* -- it walks `Powers.all`, which is the **prepared**
      list, so it answers the printed *"you have prepared"* rather than
      the book;
    * `c.spellbook()` is the book -- `Powers.owned`, the rows held and
      not prepared, which is a different field for exactly this reason;
    * `c.prepare(got, instead_of=out)` is the swap, and `Powers.prepare`
      already puts the replaced row back in the book, because the slot
      count never changes.

    So the row is a filter between two readers. The filter is written
    here rather than as a fourth verb because it is one card's arithmetic
    -- there is no second row printing it.

    **The level constraint is two separate tests and reading it as one
    gets it wrong.** *"Another power of the same level or lower"* bounds
    the candidate against the row being replaced; *"the level of the
    second power must be different from that of any unexpended wizard
    daily attack power you have prepared"* bounds it against **the rest
    of the prepared set**, which is why `others` is computed with the
    outgoing row excluded. A candidate equal in level to the one going
    back is therefore legal, and one equal to any *other* prepared row is
    not.

    `c.choose` twice, optional both times, because the card says *"you
    can"*: a mage with nothing worth swapping declines and the rest is
    unchanged.
    """
    def swap_at_rest(ev: Any) -> None:
        if getattr(ev, "actor", None) != c.me:
            return
        mine = c.unspent(cls="wizard", usage=Usage.DAILY, attacks=True)
        if not mine:
            return
        out = c.choose(mine, "put one daily attack power back",
                       optional=True, decline="keep what is prepared")
        if out is None:
            return

        def level_of(ref: str) -> int:
            got = get(ref)
            return got.level if got is not None else 0

        # **The outgoing row excluded**, which is the whole of the second
        # printed test: its level is free again, every other prepared
        # row's level is not.
        others = {level_of(ref) for ref in mine if ref != out}
        ceiling = level_of(out)
        wanted = []
        for ref in c.spellbook():
            got = get(ref)
            if got is None or got.cls != "wizard" or got.attack is None:
                continue
            if got.usage is not Usage.DAILY:
                continue
            if got.level > ceiling or got.level in others:
                continue
            wanted.append(ref)
        if not wanted:
            return
        got_one = c.choose(sorted(wanted), "prepare instead",
                           optional=True, decline="leave the slot empty")
        if got_one is not None:
            c.prepare(got_one, instead_of=out)

    c.watch(ShortRested, swap_at_rest, until=When.ENCOUNTER, on=c.me,
            label=c.ref)


def _printed_list(ref: str, how_many: str, into_book: bool) -> object:
    """One of the eleven rows whose list was printed and not imported.

    Every one read *"you add two of the following powers to your
    spellbook"* or *"you gain two (or three) of the following powers of
    your choice"* and then listed nothing, so every one carried
    `defect=` -- which **refuses** a row. A mage was therefore refused
    every rung of its ladder at once: no at-will, no cantrip, no daily,
    no utility, at any level. That is not a thin character, it is no
    character.

    The spec lists nothing; the class page lists all eleven, each under
    an ALL-CAPS banner naming a level and a usage. Each feature's
    printed NAME names the same two things, so the pairing is read
    rather than guessed -- the third time in this chassis work that the
    printed name held what the columns did not. `chargen.BUILD_OPTIONS`
    carries the options and `chargen.OPTION_PICKS` how many are taken.
    `#1268`.
    """

    @power(
        ref,
        level=0,
        cls="wizard",
        usage=ENCOUNTER,
        action=ActionType.NONE,
        reach=PERSONAL,
        target=NO_TARGET,
        keywords=[Keyword.ARCANE],
    )
    def row(c: Cast) -> None:
        took = c.chosen_options(ref)
        # A player says which of the two is ready. #2008.
        mine = c.world.get(c.me, Build)
        if mine is not None:
            took.sort(key=lambda spell: f"ready:{ref}:{spell}" not in mine.choices)
        # Two go in the book and one of a level is prepared. Both were ready
        # to cast, which was twice the mage's day. #1923.
        ready = took[:1] if into_book else took
        for spell in ready:
            c.grant_row(spell, on=c.me, until=When.ENCOUNTER)
        known = c.world.get(c.me, Powers)
        if known is not None:
            known.owned = [p for p in known.owned if p not in ready] + [
                p for p in took if p not in ready and p not in known.owned]

    row.__name__ = "mage_list_" + ref.rsplit("-f", 1)[-1]
    verb = "add" if into_book else "gain"
    tail = " to your spellbook" if into_book else " of your choice"
    row.__doc__ = (
        f'*"You {verb} {how_many} of the following powers{tail}."*\n\n'
        f"The list is recovered from the printed page -- see "
        f"`_printed_list`. `#1268`."
    )
    return row


def _no_list(ref: str, how_many: str, into_book: bool) -> object:
    """One of the twenty-one rows naming a list the import did not carry."""

    why = (f"the spec reads 'you {'add' if into_book else 'gain'} "
           f"{how_many} of the following powers "
           f"{'to your spellbook' if into_book else 'of your choice'}' and "
           "then lists nothing, so there is no set to choose from")

    @power(
        ref,
        level=0,
        cls="wizard",
        usage=ENCOUNTER,
        action=ActionType.NONE,
        reach=PERSONAL,
        target=NO_TARGET,
        keywords=[Keyword.ARCANE],
        defect=why,
    )
    def row(c: Cast) -> None:
        pass

    row.__name__ = "mage_no_list_" + ref.rsplit("-f", 1)[-1]
    row.__doc__ = f"Refused: {why}"
    return row


#: **Eleven of the twenty-one have their list back**, and they are the
#: eleven inside the levels this project imports. The ten above them
#: stay `defect=` honestly: the page prints their lists too, but the
#: powers in them are above `MAX_POWER_LEVEL` and so are not in the
#: database to be chosen. That is a different sentence from "the spec
#: lists nothing", and it is the true one for those ten.
for _n in (*range(13, 20),):
    globals()[f"mage_list_{_n}"] = _printed_list(
        f"cf:wizard-mage-f{_n}", "two", True)
for _n in range(20, 30):
    globals()[f"mage_no_list_{_n}"] = _no_list(
        f"cf:wizard-mage-f{_n}", "two", True)
mage_list_9 = _printed_list("cf:wizard-mage-f9", "two", True)
mage_list_10 = _printed_list("cf:wizard-mage-f10", "two", True)
mage_list_11 = _printed_list("cf:wizard-mage-f11", "two", False)
mage_list_12 = _printed_list("cf:wizard-mage-f12", "three", False)


# -- and the arcanist's last two orb masteries ------------------------------


def _a_wizard_at_will(eff: Any, *, also: tuple[str, ...] = ()) -> bool:
    """Was this effect laid by a wizard at-will spell?

    *"An effect created by a wizard at-will spell (such as `p1164` or
    `p1167`)"* -- `cf:wizard-arcanist-f0c1`'s second option.

    An effect's label leads with the ref of the row that laid it, which is
    the same handle `durations.keywords_of` uses to turn a label back into
    the row's keywords. So the class and the usage are a registry lookup
    rather than anything the effect has to carry.

    False for a label that resolves to no declared row, which is the safe
    direction: the clause widens what a character can do, so an
    unrecognised label gets nothing rather than everything.

    `also` are refs a feat has made count as one. `f2034` prints *"you
    treat `f2023b` as though it were an at-will wizard spell for the
    purposes of your `cf:wizard-arcanist-f0c1`"* -- a sentence about this
    filter and nothing else -- so it is `#550`'s arrangement: the clause
    lives in the row it names, and the ref is passed in by the body that
    asks `c.feat` rather than tested here, so `lint.py` can see the
    pointer has a reader.
    """
    ref = (eff.label or "").split(" ", 1)[0]
    if ref in also:
        return True
    row = get(ref)
    return (
        row is not None
        and row.cls == "wizard"
        and row.usage is Usage.AT_WILL
    )


@power(
    "cf:wizard-arcanist-f0c1",
    level=0,
    cls="wizard",
    usage=ENCOUNTER,
    action=FREE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.ARCANE, Keyword.IMPLEMENT],
)
def wizard_orb_imposition(c: Cast) -> None:
    """The orb's second mastery card: a choice of two effects, neither of
    which has a writer.

    *"Designate one creature you have cast a wizard spell upon that has an
    effect that lasts until the subject succeeds on a saving throw. That
    creature takes a penalty to its next saving throw against that effect
    equal to your Wisdom modifier."* -- a penalty to **one named effect's
    next** save, where `c.penalty("save", ...)` is a standing modifier on
    every save the creature makes. Those are different numbers.

    *"Alternatively, extend the duration of an effect created by a wizard
    at-will spell that would otherwise end at the end of your current
    turn."* -- `Effect` has no verb that moves its clock, and
    `c.end_effect` only ends one early.

    Declared with both symbols rather than skipped, because
    `cf:wizard-arcanist-f0s1` grants this ref and a grant of an undeclared
    row is silent in a way nothing reports. `cf:wizard-arcanist-f0c0` and
    `-f0c2` are the two of the four that play.

    **Both options are written now, and each marker named a facility that
    existed.**

    `c.worsen_save(next_only=)` said *"`c.penalty("save", ...)` is a
    standing modifier on every save the creature makes"*. True of a bare
    call, and the identical sentence was **already written in full** by
    `cf:wizard-arcanist-f0`'s control leg -- designating the effect rather
    than the creature, gating the penalty with a `when=` on that effect,
    and spending it on the matching `SavingThrow`. That body is now
    `controllers.orb_imposition` and this card calls it.

    **Which raised a double-pay, and the compendium settles who owns the
    clause.** `cf:wizard-arcanist-f0`'s spec is the implement-mastery
    *chooser* and `-f0s1` grants this card, while `controllers.py` also
    pays the sentence off the `control` leg -- both live, since
    `chargen.legs_for("wizard")` answers `('control', 'war')`. `i1986p1`,
    the item that raises the penalty, names **this ref** rather than
    `-f0`. So the card owns it and the leg defers when the character holds
    the card.

    `c.extend_effect()` said *"`Effects` clocks a duration off a `When`,
    and there is no way to push one effect's clock on by a turn without
    rewriting what it is."* Rewriting what it is **is** the operation, and
    five content rows already did it by hand. The verb is the sixth copy
    of three lines -- and the third line is the one a copy leaves out:
    `Effects.apply` computes `latch` from `when` and `world.turn`, so a
    duration pushed to `EONT` without re-latching expires at the end of
    the turn it was pushed *on*.

    **The printed filter is this row's, not the verb's.** *"An effect ...
    that would otherwise end at the end of your current turn"* is
    `when is When.EOT`, and *"created by a wizard at-will spell"* is the
    laying row's class and usage -- read off `durations.keywords_of`'s
    sibling, the label, which leads with the ref of the row that laid it.
    `c.extend_effect` ranks no durations, because `durations` has no
    ordering table and inventing one would be a judgement no page makes.

    *"You can use your orb to gain one of the following two effects"*, so
    the two are offered and one is taken -- `c.choose` over whichever of
    the two can actually do something, which is what stops the row
    spending its free action on an option with no subject.
    """
    me = c.me
    # `f2034`: *"you treat `f2023b` as though it were an at-will wizard
    # spell for the purposes of your `cf:wizard-arcanist-f0c1`."* The
    # literal `c.feat("f2034")` is here rather than inside the filter
    # because `lint.py` reads **this row's** source to prove the feat's
    # `implemented_in=` pointer has a reader -- #553.
    treated = ("f2023b",) if c.feat("f2034") else ()
    offers: list[str] = []
    if sorted(c.suffering()):
        offers.append("harder to shake off")
    # *"...an effect created by a wizard at-will spell that would otherwise
    # end at the end of your current turn."* The label leads with the ref
    # of the row that laid it, which is how the laying row's class and
    # usage are read back.
    # `Effects` has no "by source" reader, so the walk goes through the
    # creatures this caster is holding something on -- which is what
    # `c.suffering()` answers and what `orb_imposition` uses for its own
    # half of this card.
    pushable = sorted(
        (eff
         for victim in sorted(c.suffering())
         for eff in c.world.effects.of(victim)
         if eff.source == me and eff.when is When.EOT
         and _a_wizard_at_will(eff, also=treated)),
        key=lambda e: e.id,
    )
    if pushable:
        offers.append("linger a turn")
    took = c.choose(offers, f"{c.ref}: which of the orb's two effects")
    if took == "harder to shake off":
        orb_imposition(c)
    elif took == "linger a turn":
        chose = c.choose(pushable, f"{c.ref}: which effect lingers")
        if chose is not None:
            c.extend_effect(chose, until=When.EONT)



@power(
    "cf:wizard-arcanist-f0c3",
    level=0,
    cls="wizard",
    usage=ENCOUNTER,
    action=FREE,
    reach=PERSONAL,
    target=NO_TARGET,
    keywords=[Keyword.ARCANE, Keyword.IMPLEMENT],
)
def wizard_wand_precision(c: Cast) -> None:
    """The wand's mastery card: *"you gain a bonus to a single attack roll
    equal to your Dexterity modifier."*

    `once=True` is *"a single attack roll"* -- the modifier is spent by
    the first roll that reads it, which is what that keyword is for and
    what `cf:paladin-blackguard-f11s1` uses for the same wording on a
    damage roll.

    The printed *"you must wield your wand"* is the mastery's own
    Requirement and belongs on the row that grants it -- which is where
    `cf:wizard-arcanist-f0s5` puts it, rather than here where it would be
    asked a second time.
    """
    # **No `kind=`, because the card prints no bonus type.** `kind=` is
    # the word the page prints before "bonus" and nothing else, and this
    # card's words are *"a bonus to a single attack roll equal to your
    # Dexterity modifier"*. `kind="power"` was read off the card's TYPE
    # line -- `cf:wizard-arcanist-f0c3 Power`, which says it is a Power,
    # not that its bonus is power-typed. `scripts/bonuses.py` named it.
    # Nothing is lost by the correction: `once=True` already stops a
    # second copy stacking, which is the job the word would have done.
    c.bonus("attack", c.dex_mod, on=c.me, until=When.ENCOUNTER,
            once=True)


def _orb_mastery(ref: str, card: str, wand: bool) -> object:
    """One of the arcanist's two remaining mastery options.

    `cf:wizard-arcanist-f0s0`'s shape exactly -- *"the leg's whole benefit
    is the card beside it, once a fight"*, so the option grants the card
    and adds nothing: *"once per encounter" is the card's own `usage`, and
    a second limit here would be a second budget.*
    """

    @power(
        ref,
        level=0,
        cls="wizard",
        usage=ENCOUNTER,
        action=ActionType.NONE,
        reach=PERSONAL,
        target=NO_TARGET,
        keywords=[Keyword.ARCANE],
    )
    def row(c: Cast) -> None:
        c.grant_row(card, on=c.me, until=When.ENCOUNTER)

    row.__name__ = "wizard_mastery_" + ref.rsplit("s", 1)[-1]
    row.__doc__ = (
        f"One implement mastery: the `{card}` card, once a fight.\n\n"
        + ("The printed *you must wield your wand* is read here rather "
           "than on the card, which is where the Requirement belongs: the "
           "mastery is granted to a wand-wielder and the card then costs "
           "nothing to check twice."
           if wand else
           "The orb Requirement is the card's own.")
    )
    return row


wizard_mastery_1 = _orb_mastery(
    "cf:wizard-arcanist-f0s1", "cf:wizard-arcanist-f0c1", False)
wizard_mastery_5 = _orb_mastery(
    "cf:wizard-arcanist-f0s5", "cf:wizard-arcanist-f0c3", True)
