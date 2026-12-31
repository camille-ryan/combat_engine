"""How long things last.

One `Effect` is one thing a power did that has not finished happening: a
condition, some modifiers, a relation, ongoing damage, a registered trigger,
or several at once. It knows how to take itself back apart, so ending it is
never a matter of remembering what it did.

**The latch.** "Until the end of your next turn" is the one duration engines
get wrong. Applied on somebody else's turn it expires at the end of your next
turn -- the very next one. Applied on *your own* turn, your next turn is the
one after the current one, so the current turn's end has to be skipped.
`latch` is that skipped boundary, and it is set from whose turn it is at the
moment of application. Without it, half of 4e's effects expire a full turn
early and every fight quietly reads wrong.

The start-of-turn durations need no latch: your current turn has already
started, so the next `TurnStart` naming you is already your next turn.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from . import settle
from .components import Conditions, Health, Mod, Mods
from .events import (
    ConditionApplied,
    ConditionEnded,
    EffectApplied,
    EffectExpired,
    EffectSuspended,
    Escaped,
    Note,
    RelationCleared,
    SavingThrow,
    SustainDue,
    TurnEnd,
    TurnStart,
)
from .made import part
from .query import immune_to, immune_to_power, is_gone, squares
from .types import ActionType, Condition, DamageType, Relation

if TYPE_CHECKING:
    from .ecs import World
    from .events import Sub


class When(StrEnum):
    INSTANT = "instant"
    #: The end of the turn happening right now. Distinct from EONT, which
    #: latches past it to the end of your *next* turn -- a power reading
    #: "on your next attack this turn" needs this one and had no spelling.
    #: Whoever's turn it is, so a hold laid on a foe's turn ends with that turn.
    #: "Its turn" laid on its own turn is this one too. #2318.
    EOT = "end of this turn"
    #: "Until the end of **your** turn", for a row that can be used on somebody
    #: else's: it lasts until the end of the source's own turn, when that comes.
    EOYT = "end of source's turn"
    EONT = "end of source's next turn"
    SONT = "start of source's next turn"
    EOTNT = "end of target's next turn"
    #: **A rung above `EONT`: the end of the source's turn on the round
    #: *after* next.** `i2323x1` prints *"resistance ... that lasts until
    #: the end of your next turn instead lasts an extra round (until the
    #: end of your turn on the subsequent round)"*, and the ladder stopped
    #: at `EONT` for a source-clocked hold.
    #:
    #: **`Effect.latch` is not the cheap way out**, and the two rows that
    #: card lengthens are what show it: `latch` is a bool consumed by one
    #: turn end, so it buys exactly one extra round and only on a hold
    #: that did not already have it. `p10195` is an immediate interrupt
    #: and lands on somebody else's turn -- `latch` False, where the bool
    #: would work -- and `p4145` is a standard action on the caster's own
    #: turn, where `latch` is already True and setting it does nothing.
    #: Half the cases is worse than none, because nothing reports the
    #: other half.
    #:
    #: So this is `EONT` plus a counted extra: `Effect.extra_ends`, which
    #: the turn-end sweep spends before it reaches the latch.
    EOTAN = "end of source's turn after next"
    SOTNT = "start of target's next turn"
    SAVE_ENDS = "save ends"
    ENCOUNTER = "end of encounter"
    STANCE = "stance"
    SUSTAIN = "sustain"
    #: "Restrained **until escape**", "immobilized and cannot stand (until
    #: escape)". The clock is the held creature getting out, which is an
    #: event and not a turn boundary -- four rows print it and all four hung
    #: the condition on `ENCOUNTER` instead, so it outlasted the grab.
    #:
    #: Ended by `_on_escape` on a **successful** `Escaped`, and `Escaped` is
    #: emitted for a failed attempt too, which is the trap: gating on the
    #: event alone frees the creature the first time it tries.
    ESCAPE = "until it escapes"


#: Durations whose clock is the creature the effect sits on rather than the
#: creature that applied it.
_TARGET_CLOCKED = {When.EOTNT, When.SOTNT, When.SAVE_ENDS}

#: Durations that no turn boundary will ever end. If the creature holding one
#: up dies, nothing is coming to clear it, so death has to.
#: `ESCAPE` belongs here and not in `_TARGET_CLOCKED`: that set is about
#: *whose turn* drives the clock, and no turn is involved in getting out of a
#: grab. What this set means is that nothing routine will ever end it, so if
#: the grabber dies, death has to -- which is the right answer for a hold
#: that only its holder sustains.
_UNREACHABLE = {When.ENCOUNTER, When.STANCE, When.SUSTAIN, When.ESCAPE}
#: What nobody keeps up once it is done: you are down until you stand, and stone for good.
_DONE = {Condition.PRONE, Condition.PETRIFIED}


def _is_done(eff: Effect) -> bool:
    """Is this no more than somebody lying down, or turned to stone? #2735."""
    return bool(eff.when is When.ENCOUNTER and eff.conditions and _DONE.issuperset(eff.conditions)
                and not (eff.mods or eff.ongoing or eff.relations or eff.escape_dc))


@dataclass
class Effect:
    id: int
    label: str
    owner: int
    source: int
    when: When
    clock: int
    latch: bool = False
    #: **Turn ends this hold survives beyond its ordinary duration**, and
    #: the only thing that sets it is `When.EOTAN`. Spent *before* the
    #: latch rather than after, so a hold laid on its own clock's turn
    #: gets the latch and then this one, which is the two-round reading
    #: the card prints. See `When.EOTAN`.
    extra_ends: int = 0
    conditions: tuple[Condition, ...] = ()
    mods: list[tuple[int, Mod]] = field(default_factory=list)
    relations: list[tuple[Relation, int, int]] = field(default_factory=list)
    ongoing: tuple[int, DamageType] | None = None
    #: The whole type of the burn, for one that is more than a single type
    #: -- "ongoing 5 fire and radiant damage" is five points a turn that
    #: are both, and it is shrugged off only as far as the creature
    #: resists both. Empty means "just `ongoing[1]`", which is every burn
    #: that is of one type. Kept beside `ongoing` rather than inside it so
    #: that the readers asking `eff.ongoing[1]` go on answering.
    ongoing_types: tuple[DamageType, ...] = ()
    #: The printed DC to escape this grab, when the card states a flat number
    #: instead of leaving it to the grabber's defence.
    #:
    #: **It replaces the defence, it does not add to it.** 53 of the 58 rows
    #: printing one print a number matching neither the grabber's Fortitude nor
    #: its Reflex, and almost always lower -- so held creatures were 3 to 7
    #: points harder to free than their cards say. `grab_defence` stays
    #: additive and is a different sentence ("a bonus to your defences when
    #: preventing an escape"). #421.
    #:
    #: `0` is "no printed DC", which is the common case and keeps the computed
    #: defence. Lives on the `Effect` rather than on the relation because a
    #: relation carries no numbers, and one creature can be held by two
    #: grabbers with different printed DCs.
    escape_dc: int = 0
    #: How far off a grab can be kept, where the card says. 0 is the grabber's reach. #2674.
    held_within: int = 0
    save_mod: int = 0
    #: Runs on a failed save. This is how "and worsens" powers are written.
    escalate: Callable[[Effect], None] | None = None
    subs: list[Sub] = field(default_factory=list)
    #: Would this call off that opportunity window? Set by `Cast.no_provoke`
    #: and `Cast.no_openings`, and asked through `query.refusals` before there is a
    #: window to call off. #2361, #2366.
    refuses: Callable[[Any], bool] | None = None
    #: Would this call off that creature's attack? Set by `Cast.cannot_attack`, and asked
    #: through `query.may_attack` before one is offered. #2370.
    bars: Callable[[int], bool] | None = None
    #: **`object`, not `None`.** These are fire-and-forget undo hooks and
    #: both call sites ignore what they return (`for fn in eff.on_end: fn()`),
    #: so `() -> None` demanded something the callers do not. A dozen are
    #: written as a one-expression `lambda` over `dict.pop`, `set.discard`
    #: or a comprehension, every one of which returns a value -- so the
    #: annotation made correct code report as wrong and the real contract
    #: ("called once, result discarded") was unstated.
    on_end: list[Callable[[], object]] = field(default_factory=list)
    #: Why it ended, for an `on_end` that asks: `escaped`, `saved`, `expired`.
    ended_by: str = ""
    #: Runs each time the effect is sustained. A sustain line that also
    #: deals damage or moves somebody has a payout half, and the clock
    #: refreshing was all that ever happened -- so that half was silently
    #: dropped from every row of that shape in the game.
    on_sustain: list[Callable[[], None]] = field(default_factory=list)
    sustained: int = -1
    #: What keeping this going costs, for a `When.SUSTAIN` effect. The
    #: printed line names it -- "Sustain Minor" is the common one.
    sustain_cost: ActionType | None = None
    #: What ending it *deliberately* costs, when the printed line offers
    #: that -- "reverting to your normal form is a minor action". Distinct
    #: from `sustain_cost`: one keeps a thing alive, the other kills it.
    drop_cost: ActionType | None = None
    #: **This hold is a polymorph form**, laid by `Cast.form` and by
    #: nothing else.
    #:
    #: `drop_cost` above was the obvious discriminator and it is the wrong
    #: one: it means *"you may end this deliberately"*, which a defender's
    #: aura and a swapped sense also carry -- measured on an audit board,
    #: where `c.end_forms` stripped `p12660`'s aura from a creature that
    #: had taken no shape at all.
    #:
    #: A flag rather than a label convention, because `Cast.form` labels
    #: the hold with the ref of whichever row changed shape, so there is
    #: nothing in the text a reader could match on. `i2459p1` is the row
    #: that needs this: *"reverts to its natural form"*, from outside the
    #: creature. #1456.
    is_form: bool = False
    #: **A second creature who may end it, at its own cost.** One printed
    #: line gives two: `p11273`'s *"you can end this effect as a free
    #: action ... if the target is a creature, it can end the effect as a
    #: minor action"* -- the caster free, the held creature for a minor.
    #: `drop_cost`/`drop_by` is one pair, so only one of the two could be
    #: declared and the row carried a marker for the other.
    #:
    #: `(cost, who)`, and `None` for the overwhelming majority that name
    #: one ender. Read by the same loop in `actions._dropping`, so a
    #: second ender needs no second reader.
    drop_also: tuple[ActionType, int] | None = None
    #: **A test the deliberate ending has to pass**, for the printed line
    #: that spends the action either way. `p13878`: *"the target can take
    #: a move action to make an opposed Acrobatics check or Athletics
    #: check against you. If it succeeds, the ongoing damage ends."*
    #:
    #: `drop_when` is the wrong shape for it twice over -- it gates whether
    #: the drop is *offered*, so a certain failure would not be offered at
    #: all (leaking the roll) and would cost nothing when it was. And
    #: `drop_then` pays out *after* a successful ending rather than
    #: deciding it.
    #:
    #: Handed the world and the ender, like `drop_when`, and returning
    #: whether the effect actually goes. The action is spent regardless,
    #: which is what the card says.
    drop_check: Callable[[Any, int], bool] | None = None
    #: May whoever ends it do so while it is off the board? #2566.
    drop_while_gone: bool = False
    #: **A condition on being allowed to sustain it at all**, for the
    #: printed Sustain that asks something of the sustainer beyond the
    #: action. `p13804`: *"Sustain Minor: the zone persists, and **you must
    #: be in the zone** to sustain it."*
    #:
    #: `sustain_cost` is what it costs and says nothing about where the
    #: sustainer is standing, so `actions._sustaining` offered the action
    #: wherever they were. Gated on the **offer** rather than on the
    #: payout, which is `drop_when`'s reasoning one field up: an offer
    #: taken and then refused would have spent the action for nothing.
    #:
    #: Handed the world and the sustainer, like `drop_when`.
    sustain_when: Callable[[Any, int], bool] | None = None
    #: Does attacking show whoever this hides? Yes for hiding, and for a card that says
    #: "until it attacks". Invisibility lasts as long as its card says. #2547.
    shown_by_attack: bool = field(default=False, repr=False)
    #: `Relations.starts` as this laid its relations. See `still_gives`. #2551.
    relations_at: int = field(default=-1, repr=False)
    #: What ending it deliberately *buys*, when the printed line offers a
    #: trade rather than a dismissal -- "the ally can end the effect as a
    #: free action to teleport", "the target can end the effect by taking
    #: 5 damage". Runs only for a deliberate drop, which is why it cannot
    #: be an `on_end`: those fire for the clock and the saving throw too,
    #: and a payout owed for choosing is not owed for waiting.
    drop_then: Callable[[], None] | None = None
    #: **Who may pay to end it**, when the printed line names somebody other
    #: than whoever it sits on. `-1` is that default and is what every row
    #: in the tree but two means.
    #:
    #: Two name a different creature. `p13861` dominates an enemy and the
    #: minor action that ends it is the **caster's**; `m6109a3` swallows a
    #: creature and *"the effect ends when the monster ends the effect as a
    #: free action"*, where the hold sits on the swallowed target. Offered
    #: as it sits, the first hands the prisoner its own release.
    #:
    #: `actions._dropping` already had this shape for one case and `#296` is
    #: the argument: a conjuration's effect is held by the conjuration,
    #: which has no turn, so it is offered to whoever conjured it -- "the
    #: only creature the printed line can mean". This is that, generalised.
    #: #1304.
    drop_by: int = -1
    #: **A condition on offering the drop**, asked of whoever would pay.
    #:
    #: Not a condition on the payout, and the difference is load-bearing:
    #: `Effects.drop` ends the effect *before* `drop_then` runs, so a payout
    #: that refused itself for distance would have ended the domination for
    #: nothing. `p13861`'s *"while adjacent to the target"* has to gate the
    #: offer. #1304.
    drop_when: Callable[[Any, int], bool] | None = None
    #: **Who may end this, named by a TEST rather than by an id.**
    #:
    #: `drop_by` and `drop_also` each name a single creature, which is
    #: every printed line but one: *"you or an adjacent ally"*
    #: (`i3484x1`) is any one creature of a set that changes as people
    #: walk. An id cannot stand for it and a second id cannot either.
    #:
    #: Checked in `actions._dropping`, which collects an effect for an
    #: actor the two id fields do not name and lets this say yes or no.
    #: It is the **collection** gate; `drop_when` is still asked after it,
    #: so a row may use both -- one for who, one for when.
    #:
    #: `Cast.endable(by_any=)` is the writer.
    drop_any: Callable[[Any, int], bool] | None = None
    ended: bool = False
    #: Lifted but not ended -- everything it installed is off the creature and
    #: the effect is still standing, still clocked, still owed its saving
    #: throw. The printed shape is "when it takes fire damage it loses this
    #: trait until the start of its next turn": the trait does not *end*, or
    #: an encounter-long duration would be spent by one hit, and the creature
    #: would never get it back.
    #:
    #: Readers consult nothing. `suspend` runs the same teardown `end` runs,
    #: so a suspended condition is absent from `Conditions`, a suspended mod
    #: is out of `Mods`, and a suspended relation is cleared -- which is why
    #: 325 importers of `query` did not have to learn the word.
    suspended: bool = False
    #: Hooks for state the effect holds that `apply` did not install -- a
    #: label in `Movement.ignores`, a number in `Defences.vulnerable`. Those
    #: verbs maintain their own side state, so they lift and restore it
    #: themselves. An effect carrying only installed state needs neither.
    on_suspend: list[Callable[[], object]] = field(default_factory=list)
    on_resume: list[Callable[[], None]] = field(default_factory=list)
    #: A replacement **shape** for another row's area. `Mod.value` is an
    #: `int`, so `c.bonus("blast_size", n)` can stretch a burst and can
    #: never turn one into a blast -- which is the one word the six cards
    #: under #614 need and no integer can say. This is that one layer up:
    #: the modifier arrangement is proven (`dsl._stretched` has three live
    #: consumers), and what it lacks is a carrier for a `Range`.
    #:
    #: **A callable on the printed range, not a fixed `Range`.** `i2467p1`
    #: prints "its area changed to 1 square (**within the same range**)",
    #: so the replacement is derived from what it replaces and a literal
    #: could not say it -- the `within` is the power's, not the wand's.
    #:
    #: Here rather than in `Mods` so expiry comes free: an ordinary turn
    #: boundary or a saving throw takes it off with everything else the
    #: effect installed, and `suspend` lifts it for nothing extra.
    #:
    #: Typed loosely because `Range` lives in `dsl`, which imports this
    #: module. See `dsl._reshaped`, the one reader.
    reshape: Callable[[Any], Any] | None = None
    #: What the reshape applies to, read the way `_stretched`'s modifiers
    #: are: a predicate on a context carrying the row being measured and
    #: its printed kind. Without it a wand that reshapes "the next area
    #: burst" would reshape a melee swing.
    reshape_when: Callable[[dict[str, Any]], bool] | None = None
    #: A standing replacement for a row's **target line**, beside the
    #: replacement for its shape above.
    #:
    #: Two heroic weapon blocks turn a single-target ranged basic attack into
    #: "a burst 1 centered on the target", and the sentence goes on to say
    #: "each **target** hit" -- so the line itself widens. Reshaping the
    #: range alone left `_auto_targets` honouring the printed
    #: `ONE_CREATURE`, which made the burst hit exactly one creature: the
    #: right shape drawn on the board and the wrong number of rolls. A board
    #: with only one enemy in the burst cannot tell those apart, and a plant
    #: is what found it.
    #:
    #: Read by `dsl.target_of`, the door the way `dsl.reach_of` is the door
    #: for `reshape`. Shares `reshape_when`, because a card rewriting both
    #: rewrites them for the same attack. #712.
    retarget: Any = None
    #: The use that laid it, and the zones its owner stood in as it was laid.
    #: See `Effects._laid_where`. #2049.
    during: Any = field(default=None, repr=False, compare=False)
    stood_in: frozenset[int] = field(default=frozenset(), repr=False, compare=False)
    #: **Does the reshape replace the printed shape, or offer an alternative
    #: to it?** `False` replaces, which is what every caller meant until now
    #: and what `i2467p1` needs: the wand's *activation* is the choice, and
    #: once it is used the new area is forced for that one attack.
    #:
    #: `True` adds an aiming instead. Eleven heroic rows print "you can
    #: **choose** to make it X **instead of** Y", where both shapes stay on
    #: the menu -- replacing would take the printed one away and leave a
    #: sorcerer unable to throw the close blast its card still lists, which
    #: is worse than the card rather than merely different. #614.
    #:
    #: Read by `dsl.branches_for`, which turns each one in force into an
    #: extra branch index, and by `dsl.reach_of`, which resolves that index.
    reshape_optional: bool = False
    #: **How many squares this creature may leave OUT of another row's
    #: blast or burst**, and `dsl._spared` is the one reader. Beside the
    #: reshape fields because it is the same arrangement one step
    #: narrower: a reshape replaces the printed *shape*, an integer
    #: `blast_size` grows it, and neither can punch a hole in it --
    #: `Range` is a kind and a size, and the squares are worked out from
    #: it afterwards.
    #:
    #: Two cards print it. `f3782` leaves out *"one square adjacent to
    #: you"* from an arcane close blast or burst; `i1997p1` leaves out
    #: *"a number of squares equal to your Wisdom modifier"* from a
    #: psionic one.
    spared: int = 0
    #: Whether the squares left out must be **adjacent to the caster**,
    #: which is `f3782`'s printed restriction and not `i1997p1`'s.
    spared_adjacent: bool = False
    #: What the sparing applies to, read exactly the way `reshape_when`
    #: is: a keyword, a class, a named row, a printed kind. Without it a
    #: feat about arcane close powers would punch holes in a ranged one.
    spared_when: Callable[[dict[str, Any]], bool] | None = None
    #: **Who rolls the saving throw that ends this**, when that is not the
    #: creature the effect sits on. `0` means "the owner", which is every
    #: effect in the tree but one.
    #:
    #: `durations.save` read `eff.owner` for *three* different questions --
    #: who rolls, whose save bonus applies, and who the `SavingThrow` is
    #: announced for -- so an effect that benefits one creature and is
    #: ended by another's save could not be written at all. `i806p1`
    #: prints "reduce the value of any resistance the target has against
    #: **your** attack by 5 (save ends)": the `Mod` must sit on the
    #: attacker, because that is what narrows the clause to your attack,
    #: while the printed clock is a throw made by the target. A
    #: `SAVE_ENDS` duration there had the attacker rolling to end its own
    #: benefit.
    #:
    #: **Separate from `clock`, which is a different question.** `clock`
    #: decides *when* the throw is taken (`eff.clock == ev.actor` at a
    #: turn's end); this decides *whose throw it is*. Reassigning `clock`
    #: alone moved the timing and left the roll with the wrong creature,
    #: which is why #874 could not be solved with the field that already
    #: existed. A row wanting the target's save at the target's turn end
    #: sets both.
    #:
    #: `p2919` is the near miss and does not generalise: it carries a
    #: save-ends hold for somebody else by laying a **relation** on the
    #: target, which works because a relation is directional. A `Mod` is
    #: read off the creature it sits on, so it cannot move. #874.
    saver: int = 0
    #: **This mark survives a lapse somebody else armed.** A card reading
    #: "the mark lasts until you mark another creature" outlives the
    #: ordinary end-of-turn lapse, so the lapse checks this before firing
    #: rather than the arming site deciding -- a lapse armed by a later row,
    #: or by a default, still has to honour it.
    #:
    #: Declared rather than set dynamically, which is what it was: three
    #: sites in `cast.py` wrote it onto an `Effect` that did not carry it
    #: and one read it back through `getattr(..., False)`. That works and
    #: `ty` was right to object -- an optional attribute no class declares
    #: cannot be checked, renamed or found by a reader. #834, #1007.
    keeps_mark: bool = False
    #: **Which row's doing this effect is**, by ref -- so `audit._claimed`
    #: and this file's credit assertions read an owner rather than
    #: guessing it from the label. `c.credit` is what sets it, and
    #: `Effects.lay` fills it in from the label's first word otherwise.
    #:
    #: Declared here for the reason `keeps_mark` above records about
    #: itself: it was written onto an `Effect` that did not carry it, so
    #: `ty` could not check it and a reader could not find it.
    #:
    #: `repr=False`, and that matters more here than on an event:
    #: `str(effect)` is what `SavingThrow.against` carries, so a field
    #: inside the repr would change every save label in the log and in
    #: the save format. The flag keeps it out of both. `#1278`.
    by: str = field(default="", repr=False)
    #: Laid by a creature as it died, so its death does not end it: the watch that makes
    #: a cloud it left behind hurt. #2492.
    outlives: bool = field(default=False, repr=False)
    #: Keywords the power had been given when it laid this, beyond those on its card. #483.
    lent: frozenset = field(default=frozenset(), repr=False)
    #: The row this effect **counts as**, where `by` is the row that laid
    #: it. Empty on every effect that is its own doing, which is almost
    #: all of them -- and then `by` answers both questions, as it always
    #: has.
    #:
    #: **`i457p1` is the row this exists for and `Cast.marked`'s own
    #: docstring named it**: *"whoever un-blocks `i457p1` wants a `via` of
    #: its own on `Effect`, not this shortcut"*. Its card lays a mark that
    #: counts as the swordmage's chosen aegis, so the laying row and the
    #: row the mark is *of* are two different refs.
    #:
    #: **Hijacking `by` is the shortcut that note refuses, for a measured
    #: reason**: `durations.keywords_of` reads `by` for the effect's
    #: keywords, so a mark whose `by` was rewritten to the aegis would
    #: start answering the aegis's keyword gates too.
    #:
    #: `repr=False` for `by`'s reason, which matters here as much:
    #: `str(effect)` is what `SavingThrow.against` carries, so a field
    #: inside the repr would move every save label in the log. `#1278`.
    via: str = field(default="", repr=False)
    #: The weapon the blow that laid this came through, by ref; `""` for
    #: an effect that came through none.
    weapon: str = field(default="", repr=False)

    @property
    def rolls_the_save(self) -> int:
        """The creature whose saving throw ends this -- `saver` or `owner`."""
        return self.saver or self.owner

    def __str__(self) -> str:
        bits = [self.label or "effect", self.when.value]
        if self.ongoing:
            kinds = " and ".join(
                t.value for t in (self.ongoing_types or (self.ongoing[1],))
            )
            bits.append(f"ongoing {self.ongoing[0]} {kinds}")
        return f"e{self.id}[{', '.join(bits)}]"


def _with_weapon(ev: ConditionApplied, eff: Effect) -> ConditionApplied:
    """Hang the weapon the hold came through on the announcement.

    **A declared field now, and the note that said it could not be was
    superseded.** It read *"an attribute, not a field ... a field reaches
    the wire and every replay fixture ... declared as a field first and
    all seven fixtures diverged"* -- true of a plain field, and the
    divergence was real. `#1103` made `repr=False` govern both exits, so
    `ConditionApplied.weapon` is a typed field that reaches neither.
    Fixtures verify 8 of 8. `#1278`.

    **Two emit sites, which is why this is a function.** `ConditionApplied`
    is announced when an effect is installed *and* when a suspended one
    comes back, and patching only the first left the stamp empty on the path
    a `c.condition` from a `Cast` actually takes -- measured, `[''] wanted
    w3612`, with the effect itself carrying the ref correctly. #653.
    """
    ev.weapon = eff.weapon
    return ev


def asked(ev: SavingThrow, ctx: dict[str, Any]) -> SavingThrow:
    """The throw, carrying what its bonuses were asked with, as an attack roll does.

    A one-shot bonus is spent only by a throw it counted for. Kept off the wire. #2686
    """
    ev.ctx = ctx  # ty: ignore[unresolved-attribute]
    return ev


def keywords_of(which: object) -> frozenset:
    """The keywords of the row that laid an effect.

    Takes the **effect** or its label. Pass the effect where you have one:
    it carries `by`, the ref of the row that laid it, and the label does
    not always. Six sites in `cast.py` label by content rather than by ref
    -- `c.ongoing` writes `"ongoing 5"`, `c.deals` writes
    `"deals:fire:weapon"` -- and for those the label answers nothing while
    `by` answers correctly. #580.

    `Effect` carries no keywords, and giving it some would mean every
    site that lays one passing them down. It does not have to: an
    effect's label is the ref of the row that laid it -- `c.effect`,
    `c.bonus` and `c.condition` all stamp it -- and the row knows its
    own keywords.

    So "a +2 bonus to saving throws against **charm** effects" is
    answerable today, and eighteen rows were carrying
    `SavingThrow.keywords` for want of the lookup. A label that is not
    a ref, or a ref no longer declared, answers the empty set rather
    than raising: a made-up label is a row saying the effect is its
    own, not a row making a claim about keywords.
    """
    from .dsl import get

    # The effect knows which row laid it; a bare label only sometimes does.
    by = getattr(which, "by", None)
    label = by if by else (which if isinstance(which, str)
                           else getattr(which, "label", "") or "")
    p = get(label.split()[0]) if label else None
    # **`frozenset`, not the tuple `Power.keywords` is.** The annotation
    # said frozenset and the return did not, so `{Keyword.FEAR} & ...`
    # raised `TypeError` -- and the audit board never lays a
    # keyword-bearing hold, so three rows written that way passed clean
    # and only a hand-driven board found it.
    # The header, and what the source's copy of the row had been given when this was laid
    # (`f1538`: "every attack you make gains the fear keyword"). A bare label has no source.
    return frozenset(p.keywords if p is not None else ()) | getattr(which, "lent", frozenset())


def _lent_words(world: World, source: int, by: str) -> frozenset:
    """The keywords the source's copy of that row has beyond its header. #483."""
    from .components import Powers
    from .dsl import get
    from .dsl import keywords_of as all_of

    known = world.get(source, Powers)
    if known is None or not known.granted_keywords or not by:
        return frozenset()
    p = get(by.split()[0])
    return all_of(world, source, p) - frozenset(p.keywords) if p is not None else frozenset()


class Effects:
    """Every live effect, and the turn boundaries that end them."""

    def __init__(self, world: World) -> None:
        self.world = world
        self.live: dict[int, Effect] = {}
        #: Holds whose burn was beaten by one standing already. See `_hollow`.
        self._outburnt: set[int] = set()
        #: True only while `end_encounter` is tearing the board down. Read by
        #: `Cast.aftereffect`, which must not fire then.
        self.closing = False
        #: The ref currently taking credit for whatever is laid, or `""`.
        #: Pushed and popped by `Cast.credit`, read once in `apply`. #550.
        #:
        #: **A stack, not a single value**, because a body may credit one feat
        #: and call a helper that credits another -- and the inner block has to
        #: give the outer one back rather than clearing it. Lists are cheap and
        #: a lost restore would attribute the rest of a power's effects to a
        #: feat that had finished.
        self._credit: list[str] = []
        self._next = 0
        #: Whose turn end has been gone through, till the next turn starts, and what was
        #: laid for that turn since. No pass will come for it, so the next start ends it.
        #: A dead creature's place in the order is no turn either. #2318.
        self._gone_by: int | None = None
        self._belated: list[Effect] = []
        world.bus.on(TurnStart, self._on_turn_start)
        # Last in its window. Expiry is the close of the turn, not the start
        # of its ending -- a row reading "if the target ends its next turn
        # ..." had its watch removed before the watch could answer.
        world.bus.on(TurnEnd, self._on_turn_end, late=True)
        world.bus.on(Escaped, self._on_escape)
        world.bus.on(RelationCleared, self._on_release)

    def _on_release(self, ev: RelationCleared) -> None:
        """However the grab ended: let go of, pulled out, or the holder killed. It isn't
        held then, so what lasts "until it escapes" is over as well. #2607."""
        if ev.kind_ is Relation.GRABBED_BY:
            pair = (ev.kind_, ev.source, ev.target)
            for eff in list(self.live.values()):
                # The grab's own effect too, or it is sustained with nobody in it. #2675.
                if (pair in eff.relations and not eff.suspended) or (
                        eff.when is When.ESCAPE
                        and (eff.owner, eff.source) == (ev.target, ev.source)):
                    self.end(eff, "the grab ended")

    def _on_escape(self, ev: Escaped) -> None:
        """A `When.ESCAPE` hold ends when its own grab is broken.

        **Both halves of the match are load-bearing.**

        `ev.success` -- `Escaped` is emitted for a failed attempt as well,
        because "whenever a creature fails an escape attempt against you" is
        printed as often as the other half. An unguarded subscription frees
        the creature the first time it struggles.

        `eff.source == ev.holder` -- a creature can be held by two grabbers
        at once, which `Effect.grab_dc`'s own note states ("one creature can
        be held by two grabbers with different printed DCs"). Getting out of
        one grab must not lift a hold hung on the other, and a board with a
        single grabber cannot tell the two readings apart.
        """
        if not ev.success:
            return
        for eff in list(self.live.values()):
            if (
                eff.when is When.ESCAPE
                and eff.owner == ev.actor
                and eff.source == ev.holder
            ):
                self.end(eff, "it escaped")

    # -- applying ------------------------------------------------------------

    def apply(
        self,
        owner: int,
        source: int,
        when: When,
        *,
        label: str = "",
        conditions: Iterable[Condition] = (),
        mods: Iterable[tuple[int, Mod]] = (),
        relations: Iterable[tuple[Relation, int, int]] = (),
        ongoing: tuple[int, DamageType] | None = None,
        ongoing_types: tuple[DamageType, ...] = (),
        escape_dc: int = 0,
        save_mod: int = 0,
        escalate: Callable[[Effect], None] | None = None,
        subs: Iterable[Sub] = (),
        on_end: Iterable[Callable[[], object]] = (),
        on_suspend: Iterable[Callable[[], object]] = (),
        on_resume: Iterable[Callable[[], None]] = (),
        sustain_cost: ActionType | None = None,
        drop_cost: ActionType | None = None,
        is_form: bool = False,
        drop_by: int = -1,
        drop_when: Callable[[Any, int], bool] | None = None,
        sustain_when: Callable[[Any, int], bool] | None = None,
        reshape: Callable[[Any], Any] | None = None,
        reshape_when: Callable[[dict[str, Any]], bool] | None = None,
        retarget: Any = None,
        reshape_optional: bool = False,
        spared: int = 0,
        spared_adjacent: bool = False,
        spared_when: Callable[[dict[str, Any]], bool] | None = None,
        by: str = "",
        via: str = "",
        weapon: str = "",
        saver: int = 0,
    ) -> Effect:
        # Ongoing damage of one type does not stack -- the highest applies.
        # The rule lived in `Cast.ongoing` alone, and this is the door a
        # "save ends both" hold goes through when it carries a burn *and* a
        # condition on one saving throw, which is the commonest shape at
        # paragon. So the same blade swung twice laid two burns here while
        # `c.ongoing` correctly refused the second.
        #
        # **The rule itself is `_burn_wins`**, which both answers this and
        # strips what the new burn supersedes. It was inline here until
        # `graft` needed the identical rule: a burn laid onto a standing
        # hold *later* has to compare against the same board, and a second
        # copy of the comparison would let the two orders disagree about
        # one pair of effects -- which is the measured bug in that method's
        # own note.
        beaten = False
        if ongoing is not None and not self._burn_wins(
                owner, *ongoing, ongoing_types):
            # Nothing to add. The caller still gets an effect back, so a
            # row that applies a condition alongside its burn is not
            # silently dropped -- only the burn is.
            ongoing = None
            ongoing_types = ()
            beaten = True

        # "You cannot be slowed until the end of your next turn" is refused
        # here rather than by the callers, because every route to a
        # condition -- `c.condition`, an escalating save-ends rider, a
        # monster trait -- comes through this one door. The rest of the
        # effect still lands: a hold that slows *and* burns is only immune
        # to half of itself.
        conditions = list(conditions)
        # `label` is the laying row's ref for every content call that passes
        # one, which is what a keyword-narrowed immunity needs (#309). A few
        # engine sites label with a plain word -- "dead", "dropped", "fall",
        # "surprised" -- and those resolve to no row, so a gate asking for a
        # keyword is correctly False rather than wrongly true.
        refused = [
            c for c in conditions
            if immune_to(self.world, owner, c, source, label)
        ]
        if refused:
            conditions = [c for c in conditions if c not in refused]
            self.world.bus.emit(
                Note(text=f"{owner} is immune to "
                          f"{', '.join(c.value for c in refused)}")
            )
        # **And immunity to the laying power's own keyword**, which is the
        # printed *"Immune poison"* and a different question from the line
        # above: that one asks about each condition by name, this asks
        # whether the whole class of power may touch this creature at all.
        # 744 creatures carry such a token and none of them was refusing
        # anything a poison or a fear power imposed -- the conditions were
        # handed here and the row's keywords never were. `#1224`, and
        # `query.immune_to_power` has the measurement.
        #
        # Every condition goes, not a subset, because the immunity is to the
        # power rather than to any one of its clauses -- which is the
        # opposite call from the filter above, and the printed word is why.
        if conditions:
            blanket = immune_to_power(self.world, owner, label, caster=source)
            if blanket is not None:
                self.world.bus.emit(
                    Note(text=f"{owner} is immune to {blanket.value}, so "
                              f"{label} imposes nothing")
                )
                conditions = []

        self._next += 1
        # A card that can be sustained prints the first round as "until the end of your next
        # turn". Clocked as that, it ended there however often it was paid for. #2622.
        if sustain_cost is not None and when is When.EONT:
            when = When.SUSTAIN
        clock = owner if when in _TARGET_CLOCKED else source
        # Before the first turn there is none to end, so the source's stands in.
        if when is When.EOT and self.world.turn is not None:
            clock = self.world.turn
        eff = Effect(
            id=self._next,
            label=label,
            owner=owner,
            source=source,
            when=when,
            clock=clock,
            # Once that turn's end has been gone through, there is no end left to outlive,
            # and the next one is the one the card means. #2325.
            latch=(when in (When.EONT, When.EOTNT, When.EOTAN)
                   and self.world.turn == clock and clock != self._gone_by),
            extra_ends=1 if when is When.EOTAN else 0,
            conditions=tuple(conditions),
            mods=list(mods),
            relations=list(relations),
            ongoing=ongoing,
            ongoing_types=tuple(ongoing_types) if ongoing else (),
            escape_dc=escape_dc,
            save_mod=save_mod,
            escalate=escalate,
            subs=list(subs),
            on_end=list(on_end),
            on_suspend=list(on_suspend),
            on_resume=list(on_resume),
            sustained=self.world.round,
            sustain_cost=sustain_cost,
            drop_cost=drop_cost,
            is_form=is_form,
            drop_by=drop_by,
            drop_when=drop_when,
            sustain_when=sustain_when,
            reshape=reshape,
            reshape_when=reshape_when,
            retarget=retarget,
            reshape_optional=reshape_optional,
            spared=spared,
            spared_adjacent=spared_adjacent,
            spared_when=spared_when,
            saver=saver,
        )
        eff.lent = _lent_words(self.world, source, by or label)
        eff.outlives = (owner == source and is_gone(self.world, source) and not (
            eff.conditions or eff.mods or eff.relations or eff.ongoing))
        if self._gone_by is not None and (
            (when is When.EOT and self.world.turn is None)
            or (when in (When.EOT, When.EOYT) and clock == self._gone_by)
        ):
            self._belated.append(eff)
        # **The ref of the row that laid this, as a plain attribute.**
        #
        # `keywords_of` below has always answered "which keywords does this
        # effect have" by taking the **first word of the label** and looking
        # it up as a ref -- which works because almost every site labels with
        # its own ref, and silently fails for the few that label by content.
        # `c.ongoing` writes `"ongoing 5"` and `c.deals` writes
        # `"deals:fire:weapon"`, so a psychic monster's burn answered *no
        # keywords* and `p16438`'s augment -- "make a saving throw against any
        # charm or psychic effect at the start of your turn" -- was told the
        # psychic effect was not psychic. 62 rows carry a watched keyword and
        # lay a label of that shape. #580.
        #
        # **An attribute, not a field**, on Camille's call and for the reason
        # `Moved.kind_` records: a field would reach the wire and every replay
        # fixture, neither of which is a change in how a fight resolves.
        #
        # **Defaulted from the label**, so all 333 call sites keep exactly
        # today's behaviour and only the six in `cast.py` that label by
        # content need to say anything.
        eff.by = by or (label.split()[0] if label else "")
        # **Left empty unless a caller said otherwise**, which is the whole
        # of the default: `_install_state` falls back to `by`, so every
        # effect that is its own doing behaves exactly as before and only
        # a row that means two different refs has to say so.
        eff.via = via
        # **Which row is taking credit for this, when that is not the row that
        # laid it.** A feat's clause written into the power it names is laid by
        # the *power*, so `by` and the label both say the power -- and the feat
        # then reports SILENT while working perfectly, which is the whole of
        # #550. `Cast.credit` pushes a ref for the length of a block and this
        # is where it lands.
        #
        # **Beside `by`, never instead of it.** `by` is read by `keywords_of`
        # to answer "which keywords does this effect have", by resolving it as
        # a ref -- so overwriting it with the feat's ref would make a power's
        # psychic burn report the *feat's* keywords and reintroduce #580,
        # which is the bug `by` exists to fix. Two questions, two attributes.
        #
        # An attribute rather than a field, for the reason `by` and
        # `Moved.kind_` are: a field reaches the wire and every replay
        # fixture, and who is credited is not a change in how a fight
        # resolves.
        # The ignore is at the site rather than blessed into the baseline.
        # `eff.by` and `eff.weapon` above raise the identical diagnostic and
        # are simply *carried* -- they predate the per-diagnostic baseline --
        # so adding a third silently would grow the carried set for a pattern
        # that is deliberate. Saying it here keeps the intent next to the
        # code and leaves the baseline alone.
        eff.credit = self.crediting()  # ty: ignore[missing-attribute]
        for _, mod in eff.mods:
            mod.by = mod.by or self.crediting()
        # **And which weapon the blow came through**, an attribute for the
        # reason `by` above is one. `ConditionApplied.power` answers the
        # clause's keyword and the attack's shape and says nothing about
        # which arm did it, so "when you immobilize a target with a melee
        # attack **using this weapon**" had nothing to ask. Defaulted empty,
        # so all 333 call sites keep today's behaviour and only `c.condition`
        # says anything. #653.
        eff.weapon = weapon
        eff.during, eff.stood_in = self._laid_where(owner, source)
        self.live[eff.id] = eff
        if eff.ongoing:
            settle.burns(self.world, owner, eff.ongoing_types or (eff.ongoing[1],))
        if beaten:
            self._outburnt.add(eff.id)

        # Everything the effect installs goes on **before** anything is
        # announced. It used to emit `ConditionApplied` first, so a listener
        # that ended the effect during that emit -- which any reaction
        # watching for a condition can do -- ran `end()` while the mods list
        # was still empty. `end()` removed nothing, `apply()` then installed
        # them anyway, and the creature kept a modifier with no live effect
        # left to ever take it off. A permanent -2 to attack, from a save-ends
        # effect that had already been saved against.
        self._new_hiding(eff)
        self._install_state(eff)

        # Announced for every effect, not only the ones that impose a
        # condition. A save-ends effect carrying nothing but ongoing damage
        # said nothing at all, so "subject to an effect a save can end"
        # could only be declared on the half of the cases that daze you.
        landed = EffectApplied(
            source=source, target=owner, duration=when.value,
            label=eff.label, save_ends=when is When.SAVE_ENDS,
        )
        # Carried onto the event as an attribute so `audit._claimed` can credit
        # the feat whose clause this is -- it reads events, not the effect
        # store, so the stamp has to travel. Same attribute-not-field reasoning
        # as `Effect.by` above. #550.
        # `getattr` on the read, which is the shape `ev.weapon` above uses:
        # the *assignment* of a new attribute passes, the *read* does not, so
        # the ignore has to sit on the side that reads.
        landed.credit = getattr(eff, "credit", "")  # ty: ignore[missing-attribute]
        # For `triggers._shrugging`: which of them would stop its owner answering.
        landed.conditions = tuple(eff.conditions)  # ty: ignore[missing-attribute]
        # The hold itself, for "the first saving throw against the effect". #2686
        landed.effect = eff  # ty: ignore[missing-attribute]
        self.world.bus.emit(landed)
        # A save made as it landed: laid now, its conditions would have nothing left to
        # take them off again. #2490.
        if eff.ended:
            return eff
        self._warn_sustainless(eff)

        self._install_conditions(eff, source, when.value)
        self._fall_asleep(eff, source)

        if when is When.INSTANT:
            self.end(eff, "instant")
        return eff

    def _fall_asleep(self, eff: Effect, source: int) -> None:
        """*"The creature falls prone, if possible"* -- printed on
        *Unconscious*, so it is true of every row that lays one.

        **A second effect, not a second condition on the first.** Waking up
        ends the sleep and leaves the creature on the floor, where it still has
        to stand. Its own label too: healing ends whatever is called "dropped",
        and a row finds its own hold by name.

        Asked after `_install_conditions`, which takes a refused sleep back off
        the effect, so a creature that refused it does not fall over. #1885.

        **Being prone already is not enough to skip it**, only being prone
        until it stands. Dropping to 0 lays both in one effect, so healing took
        both away, and the card says a healed creature *"is still prone until
        he or she takes an action to stand up"*.
        """
        if Condition.UNCONSCIOUS not in eff.conditions or any(
                Condition.PRONE in other.conditions
                and Condition.UNCONSCIOUS not in other.conditions
                and other.when is When.ENCOUNTER and not other.suspended
                for other in self.of(eff.owner)):
            return
        by = getattr(eff, "by", "")
        self.apply(eff.owner, source, When.ENCOUNTER, label="prone",
                   conditions=(Condition.PRONE,), by=by,
                   weapon=getattr(eff, "weapon", ""))

    def worsen(self, eff: Effect, cond: Condition, source: int = 0) -> bool:
        """Add a condition to a hold that is already standing.

        "First Failed Saving Throw: the target is **also** dazed (save ends
        both)" is **one** effect carrying two conditions, because that is what
        makes one save end both -- a second save-ends effect laid beside it
        hands the victim a second saving throw against one printed sentence.

        **Joining `eff.conditions` is not enough and looks like it is.** `end`
        reads the mutated tuple, so teardown works perfectly: the hold expires
        and clears a daze it never imposed. What the tuple alone does not reach
        is `Conditions`, the cache `apply` fills as it installs and every
        `query.is_` reads -- so the effect said "dazed" and every question about
        the creature said no. Finished-looking and inert, and measured that way.

        This is why it is here rather than in content. The three steps -- join
        the tuple, reach `Conditions`, emit `ConditionApplied` -- were a helper
        in a level-3 monster file, imported across two other content files and
        reaching into `engine.components` from a component that has no business
        there. #367.

        Returns whether anything changed, so a second failed save does not
        double a condition the first one already imposed.
        """
        if cond in eff.conditions:
            return False
        eff.conditions = (*eff.conditions, cond)
        # Made when missing, for `_install_conditions`'s reason -- and this
        # site is the worse of the two to leave, because it is the escalation
        # a *failed save* imposes: the one moment the fiction is at its most
        # pointed, returning False and saying nothing. #635.
        conds = self.world.get(eff.owner, Conditions)
        if conds is None:
            conds = self.world.add(eff.owner, Conditions())
        if not conds.add(cond):
            return False
        told = self.world.bus.emit(_with_weapon(
            ConditionApplied(
                source=source or eff.owner, target=eff.owner,
                condition=cond, duration=eff.when.value,
                # The row that laid the effect. `by` is defaulted from the
                # label, so this is the ref for all 333 call sites without
                # any of them saying anything.
                power=eff.by,  # ty: ignore[missing-attribute]
            ),
            eff,
        ))
        # **Refusable here too, and leaving this site out would have been
        # the bug.** This is the escalation a *failed save* imposes, which
        # is exactly the moment a card printing "instead of suffering the
        # triggering effect" is answered -- so a `Decision` honoured at one
        # of two emit sites would refuse a daze laid by a power and not the
        # same daze laid by a worsening save. Backed out the same way, and
        # the return says nothing changed.
        if told.cancelled:
            conds.remove(cond)
            eff.conditions = tuple(x for x in eff.conditions if x != cond)
            return False
        self._fall_asleep(eff, source or eff.owner)
        return True

    # -- installing and lifting ----------------------------------------------
    #
    # Expiring an effect and suspending one remove exactly the same state. The
    # only difference is whether the effect is still standing afterwards -- so
    # one lift serves both, and that is the whole reason these are factored
    # out. Two teardown paths that were *meant* to match is how a modifier
    # gets left on a creature with no effect behind it, which this file has
    # already paid for once.

    def _new_hiding(self, eff: Effect) -> None:
        """Somebody hides anew, so whoever looked for them and failed may look again.

        New to that watcher, or by a fresh check. The same hiding going on is neither, and
        `Cast.stays_hidden` doesn't come this way. #2676.
        """
        if not any(kind is Relation.HIDDEN_FROM for kind, _, _ in eff.relations):
            return
        from .actions import spot_failed
        from .cast import HIDDEN_BY_CHECK
        from .components import Powers

        rolled = eff.label.endswith(HIDDEN_BY_CHECK)
        for kind, who, watcher in eff.relations:
            looker = self.world.get(watcher, Powers)
            if kind is Relation.HIDDEN_FROM and looker is not None and (
                    rolled or not self.world.relations.holds(kind, who, watcher)):
                looker.charges.pop(spot_failed(who), None)

    def _install_state(self, eff: Effect) -> None:
        """Lay the mods and relations. Called before the announce, see `apply`."""
        for eid, mod in eff.mods:
            holder = self.world.get(eid, Mods)
            if holder is None:
                holder = self.world.add(eid, Mods())
            holder.items.append(mod)
        for kind, s, t in eff.relations:
            # `eff.by` is the ref of the row that laid this effect, stamped
            # at `apply`. Passing it here is what gives every mark its
            # provenance for free -- the alternative was widening the
            # three-tuple above and moving ten content sites. #875.
            # **`via` first, then `by`.** They are the same string on
            # every effect that is its own doing, and `Effect.via` is
            # where they differ -- a mark that counts as another row.
            self.world.relations.set(
                kind, s, t,
                via=(getattr(eff, "via", "") or getattr(eff, "by", "")
                     or ""),
            )
        eff.relations_at = self.world.relations.starts

    def _install_conditions(self, eff: Effect, source: int, duration: str) -> None:
        """Lay the conditions and announce each one that was not already held.

        **The component is made when it is missing**, which is what `Mods`
        three lines above this has always done and what conditions did not.
        A creature without a `Conditions` component silently swallowed every
        condition ever laid on it: no state, no `ConditionApplied`, and no
        complaint -- while `c.dazed` returned a complete `Effect` carrying
        `conditions=(DAZED,)`, so the caller had every reason to think it
        worked. The exact silently-false shape this component's own file
        warns about.

        Three creature-spawning sites lack the component --
        `Cast.call_companion`'s no-stat-block branch, `Cast.summon_inline`,
        and the spawn at `cast.py:4610` -- so **no called familiar, spirit or
        inline summon could be dazed, slowed, immobilised or stunned.** The
        engine could not even kill one: `resolve._die` applies
        `Condition.DEAD` through this door, so a dead familiar read as alive
        and, being a `Companion` with `passive` still False, as *actively
        standing there*.

        Fixed here rather than at the three sites because fixing those one at
        a time is what produced this. `call_companion`'s own comments record
        the same class of bug twice already -- a missing `Ident` that made the
        renderer raise, a missing `Stats` that blew up four rows -- and both
        were found at once because they **raised**. This one does not. #635.
        """
        conds = self.world.get(eff.owner, Conditions)
        if conds is None and eff.conditions:
            conds = self.world.add(eff.owner, Conditions())
        # `tuple(...)` because a refused condition is dropped from
        # `eff.conditions` inside the loop, and mutating what you iterate
        # skips the next entry.
        for c in tuple(eff.conditions):
            if conds is None or not conds.add(c):
                continue
            told = self.world.bus.emit(
                _with_weapon(
                    ConditionApplied(
                        source=source, target=eff.owner, condition=c,
                        duration=duration, power=eff.by,  # ty: ignore[missing-attribute]
                    ),
                    eff,
                )
            )
            # **Refused, so it is backed out rather than held back.**
            # `ConditionApplied` is a `Decision` for `p16408`'s *"instead of
            # suffering the triggering effect"*. The announce stays where it
            # was -- see the event's own docstring, and the comment in
            # `apply` about mods going on first -- so every listener sees
            # what it always saw and `can_react(ignoring=)` keeps its
            # meaning. The condition is taken off again here, and dropped
            # from the effect so no save is owed for a condition nobody
            # holds and nothing re-installs it on a resume.
            if told.cancelled:
                conds.remove(c)
                eff.conditions = tuple(x for x in eff.conditions if x != c)
                continue
            self._off_the_board(eff.owner, c)

    def _off_the_board(self, who: int, c: Condition) -> None:
        """Lift the footprint of a creature removed from play. `#1329`.

        `REMOVED` carried `cannot_act` and `cannot_move` and nothing
        else, so a creature off the board still **blocked its square**
        and could be walked into. `p15831` prints the proof that this
        was wrong: *"you return to play in the space you vacated **or
        the nearest unoccupied space**"*, and that fallback can never be
        reached while the square is never freed.

        **The footprint goes, the `Position` stays.** That is the
        half-present state `terrain.put`'s `solid=False` branch already
        relies on and its note spells out -- `Position.square` names the
        square while `grid.squares_of` is empty -- and it is what lets
        `c.reappear(at=)` read the vacated square back without anywhere
        else having to remember it.

        Asked through `Rules.off_the_board`, so a second printed way of
        leaving the board needs no edit here. `_lift` puts it back.
        """
        from .conditions import rules_for as _rules_for

        if not _rules_for(self.world, who, c).off_the_board:
            return
        self.world.grid.lift(who)
        # Whoever was riding it is in the square alone, as when a mount dies. #1898.
        from .movement import back_on_the_board as _lands

        for rider in list(self.world.relations.targets(Relation.RIDDEN_BY, who)):
            if not self.carries(Relation.RIDDEN_BY, who, rider):
                self.world.relations.clear(Relation.RIDDEN_BY, who, rider, "the mount is gone")
            _lands(self.world, rider)

    def _back_on_the_board(self, who: int) -> None:
        """Put a returning creature's footprint back. `#1329`.

        The square may have been walked into while the creature was away,
        which is the whole point of freeing it, and then it is the nearest
        free one. `c.reappear(at=)` chooses for itself; this is the quiet
        restore for a hold that simply expired.
        """
        from .movement import back_on_the_board

        back_on_the_board(self.world, who)

    def _lift(self, eff: Effect, why: str) -> None:
        """Take off everything the effect installed. It stays standing.

        `on_suspend` runs here and **not** in `end`, which is what makes the
        accounting exact: a verb holding side state of its own -- a label in
        `Movement.ignores`, a number in `Defences.vulnerable` -- names its
        undo once, and that undo runs once whether the effect is suspended or
        expired. Put the same undo in both lists and `vulnerable 5` would
        subtract ten.
        """
        conds = self.world.get(eff.owner, Conditions)
        for c in eff.conditions:
            if conds is not None and conds.remove(c):
                self.world.bus.emit(ConditionEnded(target=eff.owner, condition=c, why=why))
        for eid, mod in eff.mods:
            holder = self.world.get(eid, Mods)
            if holder is not None and mod in holder.items:
                holder.items.remove(mod)
        for kind, s, t in eff.relations:
            other = self.still_gives(kind, s, t, eff)
            if other is None:
                self.world.relations.clear(kind, s, t, why)
            else:
                self.world.relations.handed_to(kind, s, t, other.via or other.by)
        for fn in eff.on_suspend:
            fn()
        # **And a creature removed from play comes back onto the grid.**
        # `#1329`. Here rather than in `end` for `_lift`'s own reason:
        # this runs once whether the hold is suspended or expired, and
        # putting it in both would double-restore.
        from .conditions import rules_for as _rules

        if any(_rules(self.world, eff.owner, c).off_the_board
               for c in eff.conditions):
            self._back_on_the_board(eff.owner)

    def _laid_where(self, owner: int, source: int) -> tuple[Any, frozenset[int]]:
        """The use this is laid by, if one is running, and the zones it is
        laid in. `Cast.dispel` tells two zones of one power apart by them."""
        from .zones import Zone

        running = self.world.running
        use = running[-1] if running and running[-1].me == source else None
        here = squares(self.world, owner)
        return use, frozenset(
            z for z, zone in self.world.each(Zone) if zone.squares & here)

    @contextmanager
    def credited(self, ref: str) -> Iterator[None]:
        """Name this row for what is done inside, as an earlier `crediting` answered."""
        self._credit.append(ref)
        try:
            yield
        finally:
            self._credit.pop()

    def crediting(self) -> str:
        """Which row the innermost open `c.credit` block names, or `""`.

        **One reader for a stack three places were indexing by hand.**
        `apply` stamps it on the effect, `resolve.deal_damage` stamps it on
        the damage announce, and `movement` stamps it on a shove and a
        shift -- and the first two each wrote `_credit[-1] if _credit else
        ""` against a private list of somebody else's object.

        That mattered beyond tidiness: `#1178` measured **26 of 114**
        `c.credit` blocks in `content/` whose output carried no
        attribution at all, because the four movement verbs lay no
        `Effect` and announce no damage -- so neither existing reader had
        anything to stamp. A third channel wants the same read, and three
        copies of it is how the three drift apart.

        Empty outside a block, which is every ordinary call: the verbs are
        the row's own doing then, and `audit._claimed` credits the row.
        """
        return self._credit[-1] if self._credit else ""

    def pin(self, eff: Effect, eid: int, mod: Mod) -> bool:
        """Hang a modifier on a hold that is already standing. `worsen` for a
        mod instead of a condition.

        **"The target takes ongoing 5 poison damage and a -2 penalty to
        Fortitude (save ends both)" is one effect**, for the reason `worsen`
        above says and with the same consequence: two save-ends holds laid
        side by side hand the victim two saving throws against one printed
        sentence, and let it shake off half of a thing the book calls one.
        `Cast.condition(ongoing=)` already does this for a condition and
        there was no door for a mod.

        Counted over all 15 spec tables: **124 printed lines** couple a burn
        to something that is not a condition under one save, and content had
        three hand-rolled answers to them -- `mods=[...]` passed straight
        into `apply` from 85 sites in 58 files, a second modifier gated on
        `not burn.ended`, and a local helper per monster file. `Mod` is
        imported into five content modules to build the first of those.

        Installs through the same path `apply` uses, so teardown is the one
        in `_lift` and needs nothing new: the mod goes into `eff.mods`, which
        is the list `_lift` walks. **That symmetry is the whole correctness
        argument** -- the comment above `_install_state` records what a
        second teardown path costs here.

        Nothing is installed while the hold is **suspended**: a suspended
        effect has had its mods lifted, so laying one now would leave a
        modifier standing that `resume` would then install a second time.
        It still joins `eff.mods`, so resuming picks it up.

        Returns whether the modifier was installed now. False means the
        hold is dead or suspended, not that nothing was recorded.
        """
        if eff.ended:
            return False
        mod.by = mod.by or self.crediting()
        eff.mods.append((eid, mod))
        if eff.suspended:
            return False
        holder = self.world.get(eid, Mods)
        if holder is None:
            holder = self.world.add(eid, Mods())
        holder.items.append(mod)
        return True

    def _burn_wins(self, owner: int, amount: int, dtype: DamageType,
                   types: tuple[DamageType, ...] = ()) -> bool:
        """Does a new burn of `amount` beat what is already standing?

        **The printed no-stacking rule for ongoing damage, in one place.**
        Ongoing damage of one type does not stack -- the highest applies --
        and this both answers that and strips the burns it supersedes, so a
        caller only has to decide whether to carry its own.

        Lifted out of `apply` when `graft` needed the identical rule.
        `pin`'s own argument is that a second **teardown** path is the
        thing to fear here ("that symmetry is the whole correctness
        argument"); a second copy of the *supersession* rule is the same
        mistake pointed the other way, and the paragraph below is a
        measured case of two orders disagreeing about one pair of effects.

        True means "carry the burn, and the weaker ones are dealt with".
        False means "do not carry it", and the caller keeps whatever else
        it has -- which is why `apply` still returns an effect for a row
        applying a condition alongside a superseded burn.

        **Same type** means the same *set* of types. A burn that is fire
        and radiant at once is not the fire burn already standing --
        neither supersedes the other, and the printed rule only ever
        compares like with like.

        **Only the burn is superseded, not the hold carrying it**, and
        this used to `end` the whole effect. Camille's rule on `#1326`,
        asked for directly:

          "Must handle overlapping properly. For example, a ongoing 10
           fire + grants combat advantage and an ongoing 5 fire with -2 to
           attacks should cause ongoing 10 damage, grants CA, and -2 to
           attacks while both conditions are active."

        Ending the standing hold took its conditions, its mods and its
        relations with it -- and the saving throw that was supposed to end
        *those* had not been made. The `return False` branch already got
        this right in the other direction ("only the burn is" dropped), so
        the two orders disagreed about the same pair of effects:

          the worse burn second   attack total -4   the -2 stands
          the worse burn first    attack total -2   the -2 is gone

        So the burn is stripped and the hold is left standing with
        whatever else it carries. A hold with *nothing* else left is ended
        -- an empty save-ends effect would otherwise sit there asking for a
        saving throw against nothing.

        **The end comes BEFORE the strip, and only the survivors are
        stripped.** Clearing `ongoing` first and then ending left the event
        identical in every way but its display string -- `Effect.__str__`
        reads `ongoing`, so `EffectExpired.what` lost the burn it was
        naming and one `replay` fixture diverged on a label with no
        behaviour behind it. Ordering it this way keeps the burn-only case
        byte-identical to what it has always emitted, so the net owes no
        re-record for a change it cannot see.
        """
        mine = tuple(types) or (dtype,)
        standing = [
            e for e in self.of(owner)
            if e.ongoing is not None
            and (tuple(e.ongoing_types) or (e.ongoing[1],)) == mine
        ]
        if max((e.ongoing[0] for e in standing), default=0) >= amount:
            return False
        for e in standing:
            if not (e.conditions or e.mods or e.relations
                    or e.subs or e.on_end or e.escalate):
                self.end(e, "superseded by worse of the same type")
                continue
            e.ongoing = None
            e.ongoing_types = ()
        return True

    def _hollow(self, eff: Effect) -> bool:
        """Was its burn beaten as it was laid, and has nothing else joined it since? #2275.

        Not known as it is laid: a row may still hang a penalty or a watcher on it.
        """
        return (eff.id in self._outburnt and eff.when is When.SAVE_ENDS and not (
            eff.ongoing or eff.conditions or eff.mods or eff.relations
            or eff.subs or eff.on_end or eff.escalate or eff.refuses or eff.bars))

    def unpin(self, eff: Effect, mod: Mod) -> bool:
        """Take one modifier back off a standing hold. The inverse of `pin`.

        **"First Failed Saving Throw: the target is blinded INSTEAD of
        taking the -2 penalty (save ends)"** is the printed shape, and
        `f1295b` is the row. One saving throw governs both halves of the
        original sentence, and failing it drops one half and keeps the
        other -- so `pin` had a forward direction and no reverse, and the
        row's only option was `c.end_effect` plus a fresh condition, which
        on a merged hold stops the burn too. That is strictly worse than
        the extra saving throw the row had, so the row was left as two
        holds and named in `drivers.one_save_ends_both`'s waiver list.
        `#1312`, `#1648`.

        Teardown is the **same** removal `_lift` does, deliberately: it
        drops the entry from `eff.mods` and the `Mod` from the holder's
        `items`, which are the two places `pin` put it. `pin`'s own note
        says a second teardown path is what to fear here, and this is why
        the body is three lines -- there is no new path, only a narrower
        reach into the one that exists.

        **A suspended hold has already had its mods lifted**, so the entry
        is dropped from `eff.mods` and nothing is removed from the holder.
        Returning False there would be wrong in the way `pin`'s return
        value is documented to avoid: the modifier really is gone from the
        hold, and a `resume` will not bring it back.

        Identity, not equality: `Mod` is a dataclass, so two `-2 to attack
        rolls` penalties from different rows compare equal and `list.remove`
        would take whichever came first. `f1295b`'s own hold carries one of
        each, which is exactly the case that would go wrong.

        Returns whether the modifier was found on this hold.
        """
        found = [(eid, m) for eid, m in eff.mods if m is mod]
        if not found:
            return False
        eff.mods[:] = [(eid, m) for eid, m in eff.mods if m is not mod]
        if eff.suspended:
            return True
        for eid, _ in found:
            holder = self.world.get(eid, Mods)
            if holder is None:
                continue
            holder.items[:] = [m for m in holder.items if m is not mod]
        return True

    def graft(self, eff: Effect, amount: int, dtype: DamageType,
              types: tuple[DamageType, ...] = ()) -> bool:
        """Put a burn onto a hold that has none. `pin` for ongoing damage.

        **"The target gains vulnerable 10 fire, and any attack that deals
        fire damage to the target also deals ongoing 5 fire damage (save
        ends both)"** is the printed shape and `m195a1` is the row. The
        vulnerability is laid at once; the burn is laid *later*, by a
        `DamageApplied` watcher, whenever fire next lands. One saving throw
        should end both -- and `pin` hangs a **modifier** on a hold, so
        nothing attached ongoing damage to one. The row laid a second
        save-ends effect and the victim got two saving throws against one
        printed sentence. `#1648`.

        **The no-stacking rule is asked HERE rather than at apply time**,
        which is the half `#1648` said was worth designing rather than
        guessing. It has to be: the burn's amount is known now and was not
        known when the hold was laid, so asking earlier would compare
        against nothing. `_burn_wins` is the one copy of that rule and it
        strips what this supersedes, exactly as `apply` does.

        Refuses a hold that already carries a burn rather than raising or
        replacing. Two burns on one hold is not a thing `Effect` can hold
        (`ongoing` is one tuple), and silently replacing would let a
        *weaker* second burn overwrite a stronger first -- the direction
        `_burn_wins` exists to prevent. A caller wanting to worsen an
        existing burn wants `apply`, which already does it.

        Returns whether the burn went on. False means the hold is dead, or
        already burning, or the new burn loses to one standing elsewhere --
        three different noes, and none of them is an error.
        """
        if eff.ended or eff.ongoing is not None:
            return False
        if not self._burn_wins(eff.owner, amount, dtype, types):
            return False
        eff.ongoing = (amount, dtype)
        eff.ongoing_types = tuple(types)
        return True

    def suspend(self, eff: Effect, why: str = "suspended") -> bool:
        """Lift the effect without ending it. Returns whether anything moved.

        "When it takes fire or radiant damage it loses this trait until the
        start of its next turn" is this, and `end` is the wrong verb for it
        twice over: the encounter-long duration would be spent by one hit, and
        a save-ends hold would stop owing its saving throw.

        The subscriptions stay registered and go quiet instead -- `Cast.watch`
        checks the flag before running the handler -- because re-registering a
        sub on resume would mean storing the event class and window to rebuild
        it from, and a watcher that fires while suspended is the same bug as a
        modifier that still applies.
        """
        if eff.ended or eff.suspended:
            return False
        eff.suspended = True
        self._lift(eff, why)
        # **Announced, because a lifted modifier is otherwise invisible.**
        # `_lift` emits what a condition leaving needs and nothing for a
        # modifier, so a row whose whole content is suspension did its work
        # and read silent. See `EffectSuspended`.
        self.world.bus.emit(
            EffectSuspended(actor=eff.owner, what=str(eff), why=why)
        )
        return True

    def resume(self, eff: Effect) -> bool:
        """Put back what `suspend` lifted. Returns whether anything moved."""
        if eff.ended or not eff.suspended:
            return False
        eff.suspended = False
        self._install_state(eff)
        self._install_conditions(eff, eff.source, eff.when.value)
        self._fall_asleep(eff, eff.source)
        for fn in eff.on_resume:
            fn()
        self.world.bus.emit(
            EffectSuspended(actor=eff.owner, what=str(eff), why="resumed",
                            back=True)
        )
        return True

    # -- ending --------------------------------------------------------------

    def end(self, eff: Effect, why: str = "expired") -> None:
        if eff.ended:
            return
        eff.ended, eff.ended_by = True, why
        self.live.pop(eff.id, None)
        self._outburnt.discard(eff.id)

        # **A suspended effect has already been lifted.** Lifting twice emits
        # a second `ConditionEnded` for a condition nobody holds, and
        # decrements a refcount another effect is relying on.
        if not eff.suspended:
            self._lift(eff, why)
        for sub in eff.subs:
            self.world.bus.off(sub)
        for fn in eff.on_end:
            fn()
        if eff.when is When.SUSTAIN and eff.sustain_cost is not None:
            for other in list(self.live.values()):
                if (other.when is When.SUSTAIN and other.sustain_cost is None and other.by
                        and (other.source, other.by) == (eff.source, eff.by)
                        and self._kept_by(other) is None):
                    self.end(other, why)
        if eff.when is not When.INSTANT:
            self.world.bus.emit(EffectExpired(actor=eff.owner, what=str(eff), why=why))

    def cure(self, owner: int, conditions: Iterable[Condition]) -> list[Condition]:
        """Strip standing conditions off a creature. Returns what went.

        Not `end`: a printed "remove one condition from the target" takes
        the condition and leaves the rest of the effect that carried it, so
        a save-ends hold that dazes *and* burns keeps burning. Ending the
        whole effect would also hand back the saving throw it is still
        owed.

        The relational ones -- marked, grabbed, dominated -- are held by
        `relations` and only mirrored into `Conditions`, so clearing the
        count alone would leave the mark itself standing and the creature
        marked by somebody with no mark on it.
        """
        from .relations import IMPLIES

        wanted = set(conditions)
        gone: list[Condition] = []
        conds = self.world.get(owner, Conditions)
        for kind, cond in IMPLIES.items():
            if cond not in wanted:
                continue
            for source in self.world.relations.sources(kind, owner):
                self.world.relations.clear(kind, source, owner, "removed")
                gone.append(cond)
        for eff in list(self.live.values()):
            if eff.owner != owner:
                continue
            dropped = [c for c in eff.conditions if c in wanted]
            if not dropped:
                continue
            eff.conditions = tuple(c for c in eff.conditions if c not in wanted)
            for c in dropped:
                if conds is not None and conds.remove(c):
                    self.world.bus.emit(
                        ConditionEnded(target=owner, condition=c, why="removed")
                    )
            gone.extend(dropped)
            if not eff.conditions and not eff.mods and not eff.relations \
                    and eff.ongoing is None and not eff.subs:
                self.end(eff, "removed")
        return gone

    def forget(self, eid: int, why: str = "left play") -> None:
        """End everything `eid` is either end of. Total removal only."""
        for eff in list(self.live.values()):
            if eff.owner != eid and _is_done(eff):
                if eid in (eff.source, eff.clock):      # nobody's now
                    eff.source = eff.clock = eff.owner
            elif eff.owner == eid or eff.source == eid or eff.clock == eid:
                self.end(eff, why)

    def bereave(self, eid: int, why: str = "died") -> None:
        """Clean up after a creature's death without cutting durations short.

        A daze that lasts "until the end of your next turn" does **not** end
        the instant you are killed. It ends when you would have acted -- the
        effect runs to your slot in the initiative order and expires there.
        `Encounter` keeps the dead in the order and ticks a silent turn for
        exactly this, so a turn-clocked effect needs no help here.

        What does need help is everything with no clock to reach:

        * effects *on* the corpse, which are meaningless now;
        * effects it was the source of that expire at the end of the
          encounter, on a stance, or on being sustained -- nothing will ever
          come to end those, so they would hang forever.

        A save-ends effect is clocked on whoever is suffering it, so the
        source dying is none of its business either way.
        """
        for eff in list(self.live.values()):
            if eff.outlives:
                continue
            on_the_corpse = eff.owner == eid
            nothing_will_end_it = eff.source == eid and eff.when in _UNREACHABLE \
                and not _is_done(eff)
            # A zone is *somewhere*, not something the dead creature is
            # still doing, so its own effect outlives whoever lit it. A
            # death throe that sets a fire "until the end of the encounter"
            # had it lit and swept away in the same breath -- `Dropped`
            # fires the throe and `_die` calls this immediately after -- and
            # the row read as finished. `end_encounter` is what ends these.
            if nothing_will_end_it and self.world.get(eff.owner, Health) is None:
                continue
            if on_the_corpse or nothing_will_end_it:
                self.end(eff, why)

    def end_encounter(self) -> None:
        # **Flagged while it runs, because an aftereffect must not land on a
        # finished fight.** `on_end` fires for every end alike -- a save, a
        # clock, a death, the encounter closing -- and it is handed no reason,
        # so a clause that is supposed to follow a hold ending would also
        # follow the whole board being torn down. `Cast.aftereffect` reads
        # this.
        self.closing = True
        try:
            for eff in list(self.live.values()):
                self.end(eff, "encounter over")
        finally:
            self.closing = False

    def of(self, owner: int) -> list[Effect]:
        return [e for e in self.live.values() if e.owner == owner]

    def stance_of(self, eid: int) -> Effect | None:
        """The stance this creature is in, if any.

        **"At most one, ever" is no longer true**, and this returns the
        **oldest** rather than an arbitrary one. `i1820p1` prints *"you
        can have two stances active at the same time"*, so `Cast.stance`
        reads an allowance and sheds the oldest when it is exceeded --
        which is what makes "the oldest" the useful answer rather than
        "the one". `stances_of` below is the honest reader for anything
        that needs the whole set.
        """
        return next(iter(self.stances_of(eid)), None)

    def stances_of(self, eid: int) -> list[Effect]:
        """Every stance this creature is in, oldest first.

        Ordered by the effect id, which `live` is keyed on and which only
        ever grows -- so "oldest" costs nothing to know and does not need
        a timestamp nobody else wants.

        Almost always a list of one or none: a second stance needs a card
        that prints the permission, and one does.
        """
        return [
            eff for _, eff in sorted(self.live.items())
            if eff.when is When.STANCE and eff.owner == eid
        ]

    def mark_by(self, who: int, marker: int) -> Effect | None:
        """The live mark `marker` has on `who`, if any.

        At most one, for the same reason `stance_of` returns one:
        `Relation.MARKED_BY` allows a creature a single marker.

        Here rather than in a row, because a row that wants to *hold* a mark
        would otherwise hand-roll this relation walk -- and a read
        hand-written in several files is the bug, not the rows. `stance_of`
        above is the shape. #834.
        """
        # **The newest, not the first found.** More than one mark effect can
        # be live at once -- the relation allows a single marker but the
        # effects stack, and a board that arms traits has one standing
        # before any row runs. Adopting the older one set the exception on
        # an effect the lapse was not armed on, so the lapse still fired and
        # the mark still dropped: correct-looking and useless.
        # `drivers.mark_lapses` caught it by asserting which effect came
        # back rather than only the outcome.
        found: Effect | None = None
        for eff in self.live.values():
            if (
                eff.owner == who
                and (found is None or eff.id > found.id)
                and any(rel is Relation.MARKED_BY and src == marker and dst == who
                        for rel, src, dst in eff.relations)
            ):
                found = eff
        return found

    def sustaining(self, source: int) -> list[Effect]:
        """What this creature is keeping going, and would lose by not.

        A zone's effect is owned by the *zone entity*, so nothing a caster
        owns mentions it -- which meant the one creature whose action keeps
        it alive was the one creature that could not see it.
        """
        return sorted(
            (
                e
                for e in self.live.values()
                if e.source == source and e.sustain_cost is not None
            ),
            key=lambda e: e.id,
        )

    def clocked_on(self, eid: int) -> list[Effect]:
        """Live effects waiting on this creature's turn boundaries."""
        return [
            e
            for e in self.live.values()
            if e.clock == eid and e.when not in _UNREACHABLE and e.when is not When.INSTANT
        ]

    def carries(self, kind: Relation, source: int, target: int) -> bool:
        """Is this relation held up by a live effect that will end it?"""
        return any(
            (kind, source, target) in eff.relations for eff in self.live.values()
        )

    def still_gives(
        self, kind: Relation, source: int, target: int, ending: Effect,
    ) -> Effect | None:
        """Another effect that gives the same thing, so `ending` doesn't take it away.

        Not one from before the relation last started: that grab was escaped, or that
        mark beaten. A new mark or grab replaces the old one, so there only a later one
        counts. #2551.
        """
        began = self.world.relations.began.get((kind, source, target))
        if began is None:
            return None
        replaces = kind in (Relation.MARKED_BY, Relation.GRABBED_BY)
        return next((
            eff for eff in reversed(self.live.values())
            if eff is not ending and not eff.suspended
            and (kind, source, target) in eff.relations and eff.relations_at >= began
            and not (replaces and eff.id < ending.id)
        ), None)

    def given_away(self, who: int) -> None:
        """It attacked, which ends its hiding. A veil that attacking doesn't lift stays up,
        and then the hiding under it is over all the same. #2547.
        """
        relations = self.world.relations
        for watcher in relations.targets(Relation.HIDDEN_FROM, who):
            pair = (Relation.HIDDEN_FROM, who, watcher)
            up = [e for e in self.live.values() if pair in e.relations and not e.suspended]
            if all(e.shown_by_attack for e in up):
                relations.clear(*pair, "attacked")
            for eff in up:
                if eff.shown_by_attack:
                    eff.relations_at = -1

    def sustain(self, eff: Effect) -> None:
        eff.sustained = self.world.round
        # **Announced, because this used to be an unobservable state
        # change.** The `on_sustain` hooks below reach only the row that
        # laid the effect, so a card about *somebody else's* sustain had
        # nothing to listen for -- `m6346a1` prints "any enemy that grabs
        # the m6346 or sustains a grab on it takes 5 damage" and could
        # read the first half off `RelationSet` and the second off
        # nothing. Same reasoning as `EffectSuspended`. `#1360`.
        from .events import EffectSustained

        self.world.bus.emit(
            EffectSustained(actor=eff.source, what=eff.label, on=eff.owner)
        )
        for fn in list(eff.on_sustain):
            fn()

    # -- the clock -----------------------------------------------------------

    def _rolls_early(self, eff: Effect) -> bool:
        """Does this effect's saving throw happen at the start of the turn?

        Three rows move one: "saving throws against charm, fear or psychic
        effects at the start of your turn", "against ongoing untyped damage
        at the start of your turn **instead of** at the end", and a psionic
        augment that does the same for the encounter. All three narrow on
        what the effect *is*, so the selector is a predicate over the same
        save context `save` already builds -- `keywords`, `ongoing`,
        `dtype`, `conditions` -- rather than a new vocabulary.

        Held as a gated `Mod` because that is what `Mods` holds and what
        `c.bonus(when=)` already means; `c.save_early` is the writer.

        **Not `cf:warden-f0`.** That feature is an *extra* throw taken from
        a `TurnStart` watch, and its own docstring says the ordinary
        end-of-turn one still happens when it fails. A move and an addition
        are different sentences and this is only the first. #671.
        """
        holder = self.world.get(eff.owner, Mods)
        if holder is None or not holder.items:
            return False
        ctx = {
            "actor": eff.owner,
            "effect": eff,
            "label": eff.label,
            "conditions": frozenset(eff.conditions),
            "ongoing": eff.ongoing is not None,
            "dtype": eff.ongoing[1] if eff.ongoing else None,
            "dtypes": eff.ongoing_types or (
                (eff.ongoing[1],) if eff.ongoing else ()
            ),
            "keywords": keywords_of(eff),
        }
        return holder.total("save_early", ctx) > 0

    def _on_turn_start(self, ev: TurnStart) -> None:
        from .components import Conjuration as _Conj

        self._gone_by = ev.actor if ev.ghost else None
        while self._belated:
            self.end(self._belated.pop(0), "end of turn")
        for eff in list(self.live.values()):
            if eff.ongoing is not None and eff.owner == ev.actor:
                # **A conjuration takes an attack's damage and not a
                # tick.** PHB2 page 221, the Appendix's CONJURATION
                # entry: *"Unless an attack specifically targets
                # conjurations, only the attack's damage (not including
                # ongoing damage) affects the conjuration."*
                #
                # `c.conjure` gives an attackable conjuration a real
                # `Health`, so ongoing damage reached it through the
                # ordinary path and would have destroyed a thing the
                # page says it cannot. One guard, at the one call site
                # that is the tick -- the discrimination the printed
                # rule needs is *available here* and nowhere further
                # down, because by `deal_damage` the two are the same
                # call. `#1358`.
                if self.world.get(eff.owner, _Conj) is not None:
                    continue
                amount, dtype = eff.ongoing
                # **`from_attack=False`, and the printed rule names this
                # case explicitly.** The weakened entry in the glossary:
                #
                #   "While a creature is weakened, its attacks deal half
                #    damage. However, two kinds of damage that it deals
                #    are not affected: ongoing damage and damage that
                #    isn't generated by an attack roll."
                #
                # This tick is the first of those two and it was halved.
                # Measured on a board: a weakened source's `ongoing 10`
                # ticked for **6** where an unweakened one ticked for 12.
                #
                # The flag has three jobs (see `Cast.flat`'s note) and
                # `False` is right on all three here. The halving is the
                # printed case above. Combat advantage is meaningless for a
                # tick nobody rolled. And the source's `damage` modifiers
                # are bonuses to a **damage roll**, which a burn is not --
                # so a "+2 damage" feat was adding to every ongoing tick
                # its holder had laid.
                #
                # `#1171` reached for `c.flat(from_attack=)` as the fix and
                # this is the other half of the same printed sentence,
                # which that issue's framing did not name.
                self.world.damage(
                    eff.source, eff.owner,
                    part(amount, "ongoing", getattr(eff, "credit", "") or eff.by),
                    dtype, detail=str(eff),
                    dtypes=eff.ongoing_types, from_attack=False,
                )
            if (
                eff.when is When.SAVE_ENDS
                and eff.clock == ev.actor
                and self._rolls_early(eff)
            ):
                self.save(eff, when_="early")
            if eff.when is When.SONT and eff.clock == ev.actor:
                self.end(eff, "start of turn")
            elif eff.when is When.SOTNT and eff.clock == ev.actor:
                if eff.latch:
                    eff.latch = False
                else:
                    self.end(eff, "start of turn")

    def _on_turn_end(self, ev: TurnEnd) -> None:
        # **One sustain action per power, not per thing it put on the
        # board.** Every `c.conjure` makes its own effect carrying
        # `sustain_cost=MINOR`, and this charged the budget once each -- so
        # a row conjuring two kept one and lost the other at this very turn
        # end, and a row conjuring three lost two. The printed rule is one
        # sustain for the power. Carried across the sweep rather than inside
        # `_sustain_by_default`, because the ledger belongs to *this* turn
        # end and not to any one effect. #819.
        paid: set[tuple[int, str]] = set()
        self._gone_by = ev.actor
        # A save against nothing would be rolled, and could cost a bonus. #2275.
        for eff in [e for e in self.live.values() if self._hollow(e)]:
            self.end(eff, "already burning as much")
        for eff in list(self.live.values()):
            if eff.clock != ev.actor:
                continue
            if eff.when in (When.EOT, When.EOYT):
                self.end(eff, "end of turn")
            elif eff.when in (When.EONT, When.EOTNT, When.EOTAN):
                # **A refreshed condition announces nothing, and that reads as a
                # stuck one.** When a second effect carries a condition the
                # creature already has, `apply` does not re-emit
                # `ConditionApplied` -- it is already true -- and `end` does not
                # emit `ConditionEnded` while another live effect still holds it.
                # Both are right. The consequence is that a creature re-dazed
                # every round shows one application, then nothing until teardown,
                # which was filed as a seven-round duration bug on exactly that
                # evidence. The latch below was correct the whole time. If a
                # duration looks stuck, count the applications first.
                if eff.latch:
                    eff.latch = False
                elif eff.extra_ends:
                    # `When.EOTAN` -- one more turn end than `EONT` buys.
                    # Spent after the latch, so a hold laid on its own
                    # clock's turn survives this turn, next turn, and
                    # ends on the one after.
                    eff.extra_ends -= 1
                else:
                    self.end(eff, "end of turn")
            elif eff.when is When.SAVE_ENDS:
                # **Skipped when something moved this throw to the start of
                # the turn**, which is a *move* and not an extra: `i499x1`
                # spells the consequence out -- "if you fail any of these
                # saving throws, you do not make a saving throw to end that
                # effect at the end of your turn" -- and that falls out of
                # the skip rather than needing a clause of its own. #671.
                if not self._rolls_early(eff):
                    self.save(eff)
            elif (
                eff.when is When.SUSTAIN
                and eff.sustained < self.world.round
                and not self._sustain_by_default(eff, paid)
            ):
                # **Announced before it goes**, which is the only moment a
                # card reading "when a power you could sustain would end"
                # can act in -- `i2740p1` was offered as a standing free
                # action for want of this. The live `Effect` rides as a
                # plain attribute so a row can sustain *this* hold without
                # the object reaching `Event.wire` and every fixture.
                due = SustainDue(who=eff.source, effect=eff.label,
                                 by=eff.by)
                due.hold = eff  # ty: ignore[missing-attribute]
                self.world.bus.emit(due)
                # Read back rather than cancelled: a listener that
                # sustained it has moved `sustained`, and cancelling would
                # have left the hold standing with none of the sustain
                # bookkeeping run. See `SustainDue`.
                if eff.sustained < self.world.round and not eff.ended:
                    self.end(eff, "not sustained")

    def _kept_by(self, eff: Effect) -> Effect | None:
        """The effect of the same use whose sustaining keeps this one going too.

        "Sustain Minor: the effect persists" is all of it. A row lays the form, the bonus
        and the listener as three effects, and only one of them has the cost. #2388.
        """
        if eff.when is not When.SUSTAIN or eff.sustain_cost is not None:
            return None
        return next((e for e in self.live.values()
                     if e.when is When.SUSTAIN and e.sustain_cost is not None
                     and e.source == eff.source and e.by and e.by == eff.by), None)

    def _warn_sustainless(self, eff: Effect) -> None:
        """A `When.SUSTAIN` effect nobody can sustain lapses after a round.

        `c.zone`, `c.aura`, `c.hazard`, `c.conjure` and `c.effect` all pass
        a `sustain_cost`; `c.watch` and `c.bonus` have no way to, so an
        effect they create with `When.SUSTAIN` gets none -- and
        `_sustain_by_default` refuses it, so it ends after one round
        looking exactly like a duration that was written wrong. Said out
        loud rather than left to be discovered.
        """
        if (eff.when is When.SUSTAIN and eff.sustain_cost is None
                and self._kept_by(eff) is None):
            self.world.bus.emit(
                Note(text=f"{eff.label or eff} is sustained but costs nothing "
                          "to sustain, so nothing can keep it going")
            )

    def _sustain_by_default(
        self, eff: Effect, paid: set[tuple[int, str]] | None = None
    ) -> bool:
        """Keep a sustained effect going if its action was never spent.

        The printed rule makes forgetting the default: sustain it or lose it.
        That is a bad default for anybody playing a board rather than reading
        a sheet -- the commonest way to lose a zone is not choosing to, it is
        ending your turn. So this inverts it. The effect persists unless the
        action it needs went somewhere else, which is a choice actually made
        rather than one forgotten.

        Two effects both wanting a minor means the second one lapses, which
        is right: there is only one minor, and spending it here spends it.

        **Asked through `Encounter.spend` rather than off `Budget` by name**,
        and the old `getattr(budget, cost.value, 0) <= 0` was wrong twice:

        * **five of the eight `ActionType` members name no `Budget` field.**
          `Budget` has `standard`, `move`, `minor`, `immediate_round` and
          `opportunity_turn`; `free`, `immediate_interrupt`,
          `immediate_reaction`, `opportunity` and `none` are not fields, so
          the `getattr` default fired and each read as a slot already at
          zero. Measured before and after on the same board:

              sustain=free          kept by default:  False -> True
              sustain=minor         kept by default:  True  -> True
              sustain=opportunity   kept by default:  False -> True

          A `sustain=FREE` effect was therefore dropped at the first
          turn-end of a later round, and one live row prints that cost.
        * **it missed the downgrades.** A creature with a standard left and
          no minor may pay a minor, which `DOWNGRADES` knows and a direct
          read of one slot cannot -- so a sustain could lapse with an action
          still in hand.

        `Encounter.spend` is the one place that answers both, and it stamps
        the round and turn markers that the immediate and opportunity costs
        are kept on rather than decrementing a count that does not exist.
        #776.
        """
        cost = eff.sustain_cost
        if cost is None:
            return self._kept_by(eff) is not None
        if eff.sustain_when is not None and not eff.sustain_when(self.world, eff.source):
            return False
        # The row that laid it, so two conjurations from one power share one
        # action. `by` falls back to the label for an effect that reached
        # here without going through `apply`.
        row = (eff.source, getattr(eff, "by", "") or eff.label)
        if paid is not None and row in paid:
            self.sustain(eff)
            self.world.bus.emit(Note(text=f"{eff.label or eff} sustained"))
            return True
        held = self.world.encounter
        if held is None or not held.spend(eff.source, cost):
            return False
        if paid is not None:
            paid.add(row)
        self.sustain(eff)
        self.world.bus.emit(Note(text=f"{eff.label or eff} sustained"))
        return True

    def save(
        self, eff: Effect, *, when_: str = "end", granted_via: str = "",
        granted_by: int = -1,
    ) -> None:
        """Roll a saving throw against one effect now.

        `when_` is **where in the turn** this throw is being taken and
        `granted_via` is **the row that handed it over**. Neither was
        recorded, in the context or on the event, and seven rows narrow on
        one or the other -- `f2553` is declared, fires, and pays its +2 on
        both of the turn's throws because nothing could say which this was.
        #671, #672.
        """
        # **`rolls_the_save`, not `owner`, for all three questions here.**
        # They are one creature for every effect but `i806p1`'s, where
        # the `Mod` sits on the attacker and the printed throw is the
        # target's. #874.
        saver = eff.rolls_the_save
        holder = self.world.get(saver, Mods)
        # With a context. It was called with none, so a `when=` gate on a
        # save bonus ran against `{}` and anything reading a key was
        # silently false -- "enemies within the aura take -2 to saving
        # throws" could not be written the obvious way.
        # `conditions` and `ongoing` as well as the label, because that is
        # what the printed lines actually narrow on: "a +2 bonus to saving
        # throws against **poison**", "against being immobilized or
        # slowed", "against ongoing damage". Gating on the label alone
        # meant matching whatever string the row that laid the effect
        # happened to choose, which is its ref more often than not.
        ctx = {
            "actor": saver,
            "effect": eff,
            "label": eff.label,
            "conditions": frozenset(eff.conditions),
            "ongoing": eff.ongoing is not None,
            "dtype": eff.ongoing[1] if eff.ongoing else None,
            # Every type the burn is, for one that is more than one. A
            # gate meaning "against ongoing fire damage" asks here, since
            # `ctx["dtype"] is FIRE` is false for a fire-and-radiant burn.
            "dtypes": eff.ongoing_types or (
                (eff.ongoing[1],) if eff.ongoing else ()
            ),
            # Read off the row that laid it -- see `keywords_of`. The
            # printed lines that want this say "against charm effects",
            # "against poison", "against fear", and there were eighteen
            # of them marked for a field `Effect` does not carry.
            # **The effect, not its label.** The label is the laying ref for
            # most sites and the printed amount for `c.ongoing`, so passing
            # it answered "no keywords" for every burn -- which is the half
            # of #580 that reaches a *rule*: "a +2 to saves against charm
            # and psychic effects" never saw a psychic burn.
            "keywords": keywords_of(eff),
            # **Which of the turn's throws, and whose doing.** "A +2 bonus
            # to saving throws made at the start of your turn" and "a
            # saving throw granted by your `cf:warden-f0` class feature"
            # are both gates on the throw rather than on the effect, and
            # the context carried nothing about the throw at all.
            "when_": when_,
            "granted_via": granted_via,
            # The other half, for the same reason it is on the event: a
            # standing `c.bonus("save", ..., when=)` on an ally is how
            # `f2858` pays, and a ref cannot say whose grant it was.
            "granted_by": granted_by,
        }
        bonus = eff.save_mod + (holder.total("save", ctx) if holder else 0)
        roll = self.world.rng.d20()
        # **"Roll twice and use either result", read at the one site a
        # throw's d20 is rolled** -- the mirror of `skills.check`'s read
        # for a *check*, and a different field because it is a different
        # roll in a different module. `Powers.saves_twice` is written by
        # `Cast.save_twice`; `cf:rogue-thief-f18` is the printed caller
        # and had no reader, which is the half of its pair that
        # `c.roll_twice` could never have satisfied.
        #
        # Matched against `ctx["conditions"]`, which this context already
        # carries, so *"against an effect that immobilizes, restrains, or
        # slows you"* needs no new vocabulary. `"*"` is every throw.
        #
        # The better of the two, for the reason `skills.check` gives: a
        # headless run has to pick and the offer carries no cost. The
        # number that counted is what rides `SavingThrow.natural`, so a
        # reader asking what was rolled gets the answer that was used.
        from .components import Powers as _Powers

        _twice = getattr(self.world.get(saver, _Powers), "saves_twice", set())
        if _twice and ("*" in _twice or _twice & set(ctx["conditions"])):
            roll = max(roll, self.world.rng.d20(), key=lambda r: r.total)
        saved = roll.total + bonus >= 10
        # Read back. The outcome is announced first so a listener can
        # change it -- "the target automatically fails the saving throw" is
        # a printed line and had nowhere to go -- and then acted on.
        rolled = self.world.bus.emit(asked(
            SavingThrow(
                actor=saver,
                against=str(eff),
                natural=roll.total,
                bonus=bonus,
                saved=saved,
                # On the event as well as in the context: `f1941` and
                # `f2554` **trigger** on the throw rather than modifying
                # it, and a `when=` gate is no use to a watcher.
                when_=when_,
                granted_via=granted_via,
                keywords=tuple(sorted(set(ctx["keywords"]))),
                # **`granted_by` beside `granted_via`, and neither implies
                # the other.** The ref cannot say *whose* doing it was --
                # two creatures hold the same row -- so `f2858`'s "whenever
                # you grant an ally a saving throw" would pay for an ally's
                # own copy as well. `PowerUsed` carries this pair already.
                granted_by=granted_by,
                # Already in `ctx` eleven lines above and not on the event,
                # so a *modifier* could narrow to a fire burn and a
                # **trigger** could not. `i3455x1` is the trigger. #1391.
                dtypes=tuple(sorted(set(ctx["dtypes"]))),
                # The same datum one field over, and the argument above is
                # its argument too: `f3318` triggers on "a saving throw to
                # avoid being knocked prone" and `against=str(eff)` is a
                # display string. `ctx["conditions"]` is already built from
                # `eff.conditions` 55 lines up and already read at the
                # `saves_twice` test, so this costs nothing. #1391.
                conditions=tuple(sorted(ctx["conditions"])),
            ),
            ctx,
        ))
        # Refusing it is not the same as failing it. A cancelled save never
        # happened: the effect stays and nothing escalates, where a failed
        # one worsens. Making this a `Decision` and reading only `saved`
        # promised a cancel that did nothing -- the exact shape the `Bus`
        # docstring warns about, in the fix for it.
        if rolled.cancelled:
            return
        saved = rolled.saved
        if saved:
            self.end(eff, "saved")
        elif eff.escalate is not None:
            eff.escalate(eff)
