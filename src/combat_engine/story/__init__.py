"""Fielding an encounter: who is on the board, and where.

The first piece of the Story Engine, which `docs/STORY_ENGINE.md` charters.
Monster selection, party composition and board dressing are its job, and this is
the one place that does them.

**It was two places.** `api/session.py:create` and `scripts/fight.py:build` each
did the same six steps with the same constants -- dress the terrain, four class
names, `chargen.spawn` at `(2, 3 + i*2)`, an opposition picked by level, four
enemies at `(12, 3 + i*2)`, number the repeats -- and `scripts/replay.py` imports
the *scripts* one, so the six pinned fixtures verified the copy players do not
use. #229.

That is not a tidiness complaint. The two copies had already drifted twice:

* `fight.py` passed no `level=` to `terrain.dress` until fa5702d, so every fight
  run from there armed a **level-1 trap at every level** while the API path
  passed it properly;
* `api/session.py`'s own monster pick returned `loader.pick(level)` raw, with no
  role ordering -- so the path a player actually plays fielded the all-brute
  alphabetical line-up that `fight.py`'s `_one_of_each` exists to prevent. That
  one is fixed by this file existing.

So the seam is cut here rather than deduplicated in place, which is what the
charter asks for and what #72 needs: a session that runs several encounters wants
exactly one thing that knows how to field one.
"""

from __future__ import annotations

import collections
from collections.abc import Callable
from dataclasses import dataclass, field, fields, replace
from functools import lru_cache
from random import Random
from typing import TYPE_CHECKING

from combat_engine import chargen
from combat_engine.content import loader, terrain
from combat_engine.engine import Bus, Grid, Ident, Rng, Team, World
from combat_engine.engine.monster_math import PRESETS as MATHS
from combat_engine.engine.scaling import PRESETS

from .line import Line

if TYPE_CHECKING:
    from combat_engine.engine.components import Magic

#: The four a fight is fielded against unless somebody names others. One list,
#: because it was written out twice and a change to either did nothing to the
#: other.
PARTY = ["fighter", "cleric", "rogue", "wizard"]

#: **Draw the classes too, which `PARTY` above did not.** Camille on `#1244`,
#: asked whether the dealer should vary what it deals:
#:
#: > *"yes. mix it up. [...] CERTAINLY in both arcade and story mode, they
#: > should be randomly chosen. For now, We can make sure the party has at
#: > least 1 of each role and the remainder can be chosen randomly such that
#: > we never have 2 more of one role than another."*
#:
#: `PARTY`'s four are one of each role already -- fighter Defender, cleric
#: Leader, rogue Striker, wizard Controller -- so the fixed list satisfies the
#: *constraint* and not the *draw*: every dealt party was those same four
#: whatever the seed. `#1249`.
#:
#: A flag like `DEAL_BUILDS` and `DEAL_RACES` beside it, for the same reason
#: those have one: it is the only way to compare a dealt party against the
#: old fixed one without editing the dealer.
DEAL_CLASSES = True


def role_balanced(seed: int, size: int = 4) -> list[str]:
    """`size` classes, at least one of each role and never two more of one
    role than another. #1249.

    Off `class.role` in `game.db`, which already holds it -- Controller 5,
    Defender 5, Leader 7, Striker 9 across the 26 classes `chargen.BUILDS`
    can deal. So a party of four is one from each role: **1,575** possible
    line-ups where `PARTY` gave one.

    **Its own keyed stream**, like every other dealer here, so drawing the
    classes cannot move the dice the fight is about to roll.

    The second half of the rule only bites above four. With `size` 4 and four
    roles, "at least one of each" leaves no remainder; above that the extra
    picks go round the roles in order, which keeps the spread within one by
    construction rather than by a check afterwards.
    """
    import collections
    from random import Random

    from combat_engine import chargen
    from combat_engine.db import game

    by_role: dict[str, list[str]] = collections.defaultdict(list)
    for name, role in game().execute("SELECT name, role FROM class"):
        key = (name or "").strip().lower()
        if key and key in chargen.BUILDS:
            by_role[role].append(key)
    roles = sorted(by_role)
    if not roles:
        return list(PARTY)
    rng = Random(f"{seed}:party:classes")
    out: list[str] = []
    for n in range(size):
        role = roles[n % len(roles)]
        pool = sorted(set(by_role[role]) - set(out)) or sorted(by_role[role])
        out.append(rng.choice(pool))
    return out

#: The order roles are drawn in. A soldier and a brute in front, something
#: shooting from the back, a skirmisher moving. What a published encounter looks
#: like -- and taking the first four by id instead gave an all-brute line-up with
#: half again the party's hit points.
ROLE_ORDER = ["soldier", "brute", "artillery", "skirmisher", "controller", "lurker"]

#: Where the two sides stand. Twelve squares apart, two rows of four.
PARTY_AT = (2, 3)
ENEMY_AT = (12, 3)
SPACING = 2
SIDE = 4


@dataclass
class Fielded:
    """A board with both sides on it, and what it took to get there."""

    world: World
    #: The monster refs actually spawned, in order. The transcript records these.
    enemies: list[str] = field(default_factory=list)
    #: The level the opposition came from. Lower than asked for when content at
    #: the asked-for level is not written yet, which the caller may want to say.
    found_at: int = 0
    #: Which shape of encounter this is -- see `PARADIGMS`. `"named"` when the
    #: caller named the monsters outright, which `replay.py` does.
    paradigm: str = ""
    #: Anybody fielded above the total their sheet records -- which should be
    #: nobody, and is the thing #923 was. Empty on every ordinary board, so
    #: a caller printing it unconditionally prints nothing. A clamp is
    #: printed: this component's rule, and the reason that bug survived a
    #: month is that this one was not.
    clamped: list[str] = field(default_factory=list)


# -- what survives a fight --------------------------------------------------
#
# **A `World` does not outlive a fight and is not going to.** #72 asked for one
# that does, and the answer taken there was the other one: a durable *party*,
# handed to a fresh board each time. The reason is concrete rather than
# aesthetic -- a `World` cannot be copied, because bus subscriptions close over
# it, which is why `expect.py` builds its scratch board from `components_of` and
# `deepcopy` instead. A long-lived world therefore could not be snapshotted,
# forked for a what-if, or replayed from a mid-day point, and a story engine
# wants all three. It also keeps every existing caller building a world per
# fight, so this is additive rather than a lifetime change touching every
# fixture.
#
# What a day consists of is not guessed. `turns.extended_rest` is the inverse
# operation and already says it: whatever a full rest puts back is, by
# definition, what a day wears down.


def _magic_from(item: dict) -> Magic:
    """One stored item back into a `Magic`, with every tuple field coerced.

    `json` turns a tuple into a list, and `Magic` compares by value -- so
    a field left as a list makes the whole record unequal to the one that
    was saved. The fields are read off the dataclass rather than named,
    because a hand-written list of them is a list somebody has to
    remember: `crit_more` arrived with `#1608` and was not in it, which
    took `drivers.party_kit`'s round-trip assertion red.
    """
    # **Every field `Magic` declares as a tuple**, read off the annotation
    # rather than listed. The annotations are strings here (`from
    # __future__ import annotations`), so the test is on the spelling,
    # which is exact for this dataclass: `powers`, `base` and `crit_more`
    # are `tuple[...]` and nothing else is.
    from combat_engine.engine.components import Magic

    want = {f.name for f in fields(Magic) if str(f.type).startswith("tuple")}
    return Magic(**{
        **item,
        **{k: tuple(item.get(k) or ()) for k in want if k in item},
    })


#: What `Sheet.withheld` calls a surge lost until the adventure is over. #1948.
ADVENTURE = "the adventure"
#: And one lost to a night in a bad place, until they sleep somewhere better.
POOR_SLEEP = "poor sleep"


def fielded(who: chargen.Character) -> tuple[World, int]:
    """This hero alone on a board where a fight has just begun: a feat or a feature
    that adds hit points or armour does so then, and not when they are made. #2132."""
    from combat_engine.engine import Encounter

    world = World(bus=Bus(), grid=Grid(8, 8), rng=Rng(0))
    eid = chargen.spawn(world, who, (3, 3))
    Encounter(world).start()
    return world, eid


@dataclass
class Sheet:
    """One character between fights.

    Enough to rebuild the character, plus the wear. `Character` is rebuilt from
    `cls`, `level`, `build`, `race` and `feats` rather than stored, because a
    `Character` is a request and this is a record of what happened to one.
    """

    cls: str
    level: int = 1
    build: str = ""
    #: Which written chassis this character is -- `warpriest`, `sha-ir` --
    #: or `""` for the class-wide ladder.
    #:
    #: Recorded rather than re-derived because it is **dealt** now: every
    #: cleric was a templar and every wizard an arcanist while the dealer
    #: asked `chassis_of(cls, "")`, which answers the first in sorted
    #: order. 36 declared rows sat on a chassis nobody was ever dealt.
    #: `chargen.deal_chassis` is the draw and `#1191` is where the owed
    #: work was listed, this field among it.
    #:
    #: Old saves have no such key and `save._sheet` filters to the fields
    #: it knows, so they load with `""` -- the ladder, which is what they
    #: were playing.
    chassis: str = ""
    race: str = ""
    feats: list[str] = field(default_factory=list)

    #: Hit points, and `None` for "however many a fresh one has". Set from the
    #: board after every fight.
    hp: int | None = None
    #: What a fresh one has, recorded so a rest can work out what a surge is
    #: worth and whether this character is past saving. Not a request: it is
    #: read off the board, because the number is the chassis's to decide.
    max_hp: int = 0
    #: What this character is trained in, pinned so it does not change
    #: between fights.
    #:
    #: **`#1101`'s bug one field over.** `chargen._trained_skills` is
    #: called from `spawn`, keyed on `world.rng.seed` -- the **fight's**
    #: seed -- so a campaign character re-rolled its training every
    #: encounter. Measured on four fully-pinned characters across four
    #: fight seeds: **4 of 4 differed**, with only the class's *granted*
    #: skills stable. A rogue was trained in Perception for one fight and
    #: Insight for the next, which every skill check in the campaign reads.
    #:
    #: Dealt once in `Party.of` off its own stream, exactly as `kit` is, and
    #: read back by `Sheet.character`. #793.
    skills: list[str] = field(default_factory=list)
    #: The weapons this character chose to start with, by ref: what they start
    #: with, and not what they find. Empty is what the build starts with, which
    #: is every dealt character. #1950.
    arms: list[str] = field(default_factory=list)
    #: Which ability the player put the race's own +2 on. Empty is the
    #: dealer's pick. #1950.
    race_up: str = ""
    #: The languages picked where a page leaves a choice, each as
    #: `<where it is from>:<language>`. `speaks` is all of them. #2176.
    languages: list[str] = field(default_factory=list)
    #: Rituals bought as a book, by ref, and `Campaign.rests` on that day: a night of
    #: study comes first. Only `gloss.RITUAL` so far. #1761.
    rituals: dict[str, int] = field(default_factory=dict)
    #: The abilities the player raised at levels 4 and 8, two for each. Empty is
    #: the dealer's pick. #1951.
    rises: list[str] = field(default_factory=list)
    #: `choosable()` as it was before the levels a player has still to choose for. The
    #: hero has the dealer's picks until then. Empty is none owed. #2124.
    owed: dict = field(default_factory=dict)
    #: How the player picked for the hero's paper mini to look: `api/looks.py`. No rule
    #: and no prompt reads it. #1900.
    looks: dict[str, str | int | bool] = field(default_factory=dict)
    #: The background this character was dealt, as a ref. Carried for the
    #: same reason `skills` is, and against the same measurement: `spawn`
    #: deals one keyed on the **fight's** seed, so the same cleric came out
    #: of three fights with three histories -- `x6_461`, `x6_194`, `x6_311`
    #: -- and three different `background_skill` bonuses: athletics, heal,
    #: arcana. A +2 that moves when nothing about the character moved is
    #: this component's named failure mode.
    #:
    #: `spawn` already honours a background it is handed, so dealing it here
    #: is what stops the board dealing its own. #1156, and `#1079` is what
    #: wants it stable.
    background: str = ""
    #: The theme this character took, or `""`, which is most of them. #1740.
    theme: str = ""
    #: Who they worship, and an `r47`'s other race with its power. Blank on an
    #: old save, and then each fight draws its own. #2012.
    worships: str = ""
    race2: str = ""
    race2_power: str = ""
    #: **The ability array this character chose**, keyed on
    #: `Ability.value`, or empty for one the dealer arranges. `#793`'s
    #: item (3).
    #:
    #: Carried for exactly the reason `skills` and `background` above are:
    #: a choice a person made has to survive the campaign, and anything
    #: `spawn` decides afresh is keyed on the **fight's** seed. An array
    #: that moved between fights would move every attack bonus, every
    #: defence and every skill check the character has.
    #:
    #: The **base** assignment, before the race's +2s -- `chargen
    #: .base_scores` is the one reader and its docstring says why: all
    #: three users of it add the racial bonus on top, so a field holding
    #: the final numbers would count the race twice.
    #:
    #: `dict[str, int]` because this round-trips through `asdict` and
    #: JSON, like every other field here.
    scores: dict[str, int] = field(default_factory=dict)
    #: Healing surges left. `None` is the full pool.
    surges: int | None = None
    #: What a fresh pool holds, read off the board the way `max_hp` is and
    #: for the same reason: the chassis decides it, so this is a record and
    #: not a request. Needed because `withheld` below has to be subtracted
    #: from a *full* pool and a sheet that only says `None` cannot do the
    #: arithmetic.
    max_surges: int = 0
    #: Surges that an extended rest does **not** give back, by what took
    #: them. The printed rule, verbatim from DMG p159:
    #:
    #: > *"If a character takes an extended rest while in an area of
    #: > environmental danger, he recovers healing surges lost in combat but
    #: > not those lost from failed endurance checks."*
    #:
    #: and again for deprivation:
    #:
    #: > *"a character cannot regain healing surges lost to starvation,
    #: > thirst, or suffocation until he eats a meal, drinks, or gains
    #: > access to air again"*
    #:
    #: **A dict and not an integer, because the two halves are relieved by
    #: different things.** A surge lost to cold comes back when the party
    #: leaves the cold; one lost to thirst comes back when they drink. One
    #: counter could not say which, and that is the whole reason `#971`
    #: names new state rather than a new function.
    #:
    #: Keyed by the danger or the deprivation, so the words are the same
    #: ones `module.DANGERS` holds and a reader can see what is owed.
    withheld: dict[str, int] = field(default_factory=dict)
    #: Powers no rest gives back until the adventure is over, by ref. #1948.
    kept_back: list[str] = field(default_factory=list)
    #: Every remnant this character has bargained with since its last rest.
    #:
    #: `#1046`. On the sheet rather than only on the component because the
    #: printed window is *"since your last short or extended rest"* and
    #: spans several fights -- and `story/` rebuilds each character from
    #: its sheet per encounter, so a component alone would be wiped by the
    #: next fight rather than by a rest.
    #:
    #: Same shape and the same reason as `withheld` two fields up: state
    #: that outlives an encounter and is relieved by a specific event. A
    #: list because a sheet is written as JSON.
    vestiges_used: list[str] = field(default_factory=list)
    #: What the hero's rows have used of `Powers.charges` since the last rest. #2141.
    charges: dict[str, int] = field(default_factory=dict)
    #: Unspent action points. One at the start of a day; a milestone grants
    #: more, and `extended_rest` does not carry them over.
    action_points: int = 1
    #: Failed death saves. Three is dead, and a short rest clears them.
    failures: int = 0
    #: Experience earned, and **never spent**. Applying a level re-deals
    #: powers, feats and ability increases for a character whose hand is
    #: pinned two fields down, which is a `chargen` job and a larger one --
    #: so this accumulates, `xp.ready` says when it is enough, and nothing
    #: in `story/` advances anybody. #967.
    xp: int = 0
    #: The hand, pinned. Empty means "deal me one", the same as `Character`.
    #:
    #: **A durable party must pin this or it is not durable.** `chargen.spawn`
    #: deals powers and feats off `world.rng.seed`, so the same sheet fielded
    #: against a second fight -- a new seed, as every caller uses -- was built
    #: into a *different character*, and the spends carried from the first fight
    #: were then dropped for naming rows it no longer held. Measured: a party
    #: walked out of its second fight with nine powers spent having walked in
    #: with eleven. `Party.of` deals once, off the party's own seed, and the
    #: character is the same one every fight after that.
    powers: list[str] = field(default_factory=list)

    #: Every power spent and not yet got back, by ref. **All of them**, not
    #: only the dailies: a party that walks into a second fight without resting
    #: has its encounter powers still spent, and that is the whole point of
    #: the distinction. `rest` is what sorts them.
    spent: dict[str, int] = field(default_factory=dict)

    #: The `option:`/`swapped:`/`points:` records the draw settled, so a
    #: **rest-time re-tune survives a save**. `#1707`.
    #:
    #: Empty means "let the board deal them", which is every sheet written
    #: before this field existed -- `save._sheet` defaults a missing key,
    #: so an old save loads and re-derives exactly as it used to. That is
    #: why `save.VERSION` is **not** bumped: its own note says adding a
    #: field does not need one, and `load_party` refuses a version
    #: mismatch outright, so a bump would make every existing save
    #: unreadable to buy nothing.
    #:
    #: **Why the hand cannot carry this.** `chargen.power_swap` takes the
    #: original out of the hand and records `option:<feat>:<drawn>`; the
    #: feat's body hands the drawn card over at board time with
    #: `c.grant_row`, so neither card need be in `powers`. A reloaded
    #: sheet therefore re-derived the trade from the hand and undid the
    #: choice -- measured on the seed-4 rogue, a flip to `holding_drawn
    #: =False` read back `True` and a second swap vanished, 2 becoming 1.
    #:
    #: Written by `Party.of` and by whatever applies a re-tune; read by
    #: `Sheet.character` into `Character.choices_pinned`.
    choices: list[str] = field(default_factory=list)
    #: The rows of what is worn whose choice its player has not been asked. `wear.py`. #2520.
    unasked: list[str] = field(default_factory=list)
    #: "A number of times per day", counted here because there is nowhere else.
    #: `Powers.used` is per encounter and `extended_rest` clears it, so the
    #: paladin's Wisdom-modifier-times-per-day heal had nothing to count
    #: against and those rows are written as once per fight. This is the
    #: counter they wanted; the rows still have to read it.
    per_day: dict[str, int] = field(default_factory=dict)
    #: **Recorded rolls carried between fights**, mirrored from
    #: `Powers.kept_rolls`. `p14141` records three d20 results for an ally
    #: and the card ends them on an extended rest, not on the encounter --
    #: so `When.ENCOUNTER`, the longest duration the engine has, was
    #: strictly tighter than printed.
    #:
    #: One fixed field for one mechanism, which is what `withheld`,
    #: `per_day`, `afflictions` and `vestiges_used` each are. A *general*
    #: effect store is a different and larger thing and this is
    #: deliberately not it.
    #:
    #: Cleared by `rest(extended=True)` and by nothing else, which is the
    #: printed clock.
    kept_rolls: dict[str, list[int]] = field(default_factory=dict)

    #: Items this character is carrying, by item ref -> how many.
    #:
    #: Granted by a scene (`Scene.grants`, applied in `loot.hand_over`) and
    #: **spent by nothing yet**, which is deliberate and is the whole of
    #: #935: a module hands the party a consumable in its own prose and
    #: before this there was nowhere for one to go, so it vanished. A
    #: visible count that cannot be drunk is honest; a silent one was not.
    #:
    #: Not what `chargen` deals. Those are `Magic` -- a worn slot with an
    #: enhancement bonus, rebuilt from `cls`/`level`/`build` every fight
    #: like the rest of the character. This is the stuff that happened to
    #: the party, which is why it lives with the wear rather than with the
    #: request.
    carried: dict[str, int] = field(default_factory=dict)
    #: Of what is carried, by ref: the `plus` it has, and which of its powers
    #: were `used` before it was taken off. `wear` keeps it. #2156.
    packed: dict[str, dict] = field(default_factory=dict)
    #: Milestones left of the -1 a hero has who came back from the dead. #2201.
    weak: int = 0
    #: How many magic items this hero was given, so that nobody gets them all.
    finds: int = 0
    #: A spirit is in this hero, and this is what the players hear when it strikes.
    #: Theirs to find out, so no page and no prompt may have it. #2029.
    gripped: str = ""
    #: One-use items `chargen` **dealt** this character, `ref -> count`.
    #: Camille's ruling on `#1233`: two per generated character, random
    #: from any consumable.
    #:
    #: **Its own field and not `carried` above, and that separation was
    #: learnt the hard way.** `carried`'s note says it is "not what
    #: `chargen` deals", and filing the deal there looked like the tidy
    #: answer -- one notion of "a thing the party holds", and it would have
    #: closed that field's own open gap in passing. It broke **three**
    #: rules that read `carried` as *only* what happened to the party:
    #: `drivers.scene_grant`'s "a scene that grants nothing leaves every
    #: sheet carrying nothing" is the clearest, and it is right. A dealt
    #: potion is part of the request; a found one is part of the history.
    #:
    #: **Pinned for `#1101`'s reason, one field further on.** `spawn` deals
    #: these off `world.rng.seed` -- the fight's seed -- so a party walked
    #: into every encounter with different potions. Worse than for worn
    #: items, because a consumable is *spent*: the fight-seeded deal also
    #: handed a drunk one back, so the party had infinite potions.
    #: `Party.of` deals them once and `harvest` writes back what survived.
    #:
    #: A count rather than a list, matching `carried`, because that is what
    #: a visible inventory wants. `Sheet.character` expands it to one entry
    #: per copy, which is what `Gear.carried` holds.
    #:
    #: A found potion stays in `carried` and goes into a fight beside these.
    #: The dealt ones are taken to go first, so `harvest` can tell which pile
    #: is short. #2238.
    consumables: dict[str, int] = field(default_factory=dict)
    #: Alternative rewards, `ref -> the level it was gained at`. **Not in
    #: `carried`, and that separation is the whole point of the field.**
    #: `carried` means the party is holding a thing; the page's rewards are
    #: not physical objects -- they take no slot, nobody holds them, and
    #: they cannot be bought, sold or disenchanted. Filing one under
    #: `carried` is the wrong noun, and about one parcel in twenty was
    #: being filed that way before `#1020`.
    #:
    #: The **level** rather than a count, because a reward is not a
    #: quantity: it lasts five levels of play and then fades, so the one
    #: thing worth remembering is when it arrived. `treasure.faded` reads
    #: it. A count would answer the wrong question and a reward awarded
    #: twice is one reward, not two.
    rewards: dict[str, int] = field(default_factory=dict)
    #: Diseases carried, `ref -> the stage it is at`. Stages run **upward
    #: into the disease**: `affliction.CURED` is 0 and a cured disease is
    #: dropped from the dict rather than left at zero, because
    #: `afflictions` is a state and not a history.
    #:
    #: **Nothing inflicts one yet**, so this is empty on every party today
    #: -- the reader arriving before the writer, which is said here rather
    #: than left for somebody to read an empty dict as a broken tick.
    #: `affliction.tick` moves them at an extended rest. #948.
    afflictions: dict[str, int] = field(default_factory=dict)
    #: Stabilised: dying, but not rolling death saving throws. #1075.
    #:
    #: **Carried on the sheet because the board does not outlive the
    #: fight.** `Condition.STABLE` is a `When.ENCOUNTER` effect, so a
    #: character stabilised after one fight would arrive at the next one
    #: rolling again -- which is the whole thing the Heal check buys,
    #: undone by the world ending. `harvest` writes it and `_wear` puts it
    #: back.
    #:
    #: Cleared by a rest, which brings a dying character to 1 anyway
    #: (`stabilise`), and by damage on the board (`resolve._drop`).
    stable: bool = False
    #: Coins, in gold pieces. Awarded by `treasure` (#969) and spent by
    #: `market.buy` (#1081), which is the half that used not to exist: for
    #: a while this was a visible number nothing could spend, which #969
    #: called honest rather than finished.
    #:
    #: **A purchase lands in `carried`, not worn**, exactly as a found item
    #: does. Equipping anything -- bought or found -- moves what monster
    #: defences are set against and so owes a two-way `winrate` run; see
    #: `market`'s docstring. So this number buys things and the things sit
    #: in a bag.
    coins: int = 0
    #: The magic items this character owns, as plain dicts. **The kit is
    #: part of who the character is, not part of the wear**, which is why it
    #: sits beside `powers` and `feats` in spirit even though it is written
    #: here.
    #:
    #: Dealt once by `Party.of` and handed back by `character`, so a party
    #: walks into every encounter wearing the same things. Before this it was
    #: dealt off `world.rng.seed` -- the FIGHT's seed -- so a party's kit
    #: changed between encounters: measured over four fights in one day,
    #: **zero item overlap**. That silently refreshed every item daily and
    #: made `_wear`'s `spent` filter discard every item spend, correctly, as
    #: belonging to a row the character no longer held.
    #:
    #: Exactly the bug `Party.of` already fixed for the hand, one field over
    #: -- its docstring has the argument.
    #:
    #: **Dicts and not `Magic`**, because this is the type `save.py`
    #: round-trips without an encoder: `Magic` is flat strings, ints and
    #: tuples, and `Sheet(**{k: v ...})` rebuilds anything JSON-native by
    #: field name. #1101.
    kit: list[dict] = field(default_factory=list)
    #: Has it had the set it is dealt? One with nothing on may have sold it. #2611.
    fitted: bool = True
    #: When each of their powers that answer something asks the player first: by power,
    #: then by case, `use`, `ask` or `leave`. Written by `api/asks.py` when the player
    #: chooses. No rule and no prompt in here reads it. #2447.
    habits: dict[str, dict[str, str]] = field(default_factory=dict)
    #: The ids of what is with a dealer for them, in `Campaign.consigned`. Here and
    #: not by name: two heroes can share one, and it can change. #2244.
    consigned: list[int] = field(default_factory=list)

    def per_day_left(self, ref: str, limit: int) -> int:
        """How many uses of that row are left today."""
        return max(0, limit - self.per_day.get(ref, 0))

    def spend_per_day(self, ref: str, limit: int) -> bool:
        """Spend one of a row's daily allowance. False when there is none left.

        **A counter with a reader, which is the point.** The field alone would be
        this component's commonest bug wearing a new coat -- a number nothing
        consults -- and #72's second half asks for "a number of times per day"
        to be countable, not merely stored. The rows that want it are written as
        once per fight today and say so in their docstrings; this is what they
        read when somebody comes back to them.

        Not `Powers.used`, and that is the whole reason this exists: that dict is
        per encounter and `extended_rest` clears it, so a daily allowance kept
        there was spent and restored by every short rest.
        """
        if self.per_day_left(ref, limit) <= 0:
            return False
        self.per_day[ref] = self.per_day.get(ref, 0) + 1
        return True

    @property
    def down(self) -> bool:
        """Past saving, so a rest does nothing for them.

        `Health.dying_at` is `-(max_hp // 2)` and `query.alive` is
        `hp > dying_at`, so this is that same line asked of the record.
        """
        return self.max_hp > 0 and self.hp is not None and self.hp <= -(self.max_hp // 2)

    def heal(self) -> None:
        """Spend surges up to full, which is what a short rest is for.

        A quarter of maximum each, `query.surge_value`'s number. Stops at full
        rather than overshooting, and does nothing at all for somebody who is
        `down`.
        """
        if self.max_hp <= 0 or self.hp is None or self.down:
            return
        per = max(1, self.max_hp // 4)
        left = self.surges if self.surges is not None else 0
        while self.hp < self.max_hp and left > 0:
            self.hp = min(self.max_hp, self.hp + per)
            left -= 1
        self.surges = left

    def power_to_lose(self, usage: str) -> str:
        """The lowest-level power of this kind still to lose, or `""`. #1948.

        The page says a hero loses one and not which, so this is our reading:
        the one worth least. A class feature is not a power anybody picked. For one
        that a feat has swapped, it is what came in its place.
        """
        from combat_engine.engine.components import Build, Powers
        from combat_engine.engine.dsl import get
        from combat_engine.engine.types import ActionType

        world, eid = fielded(self.character)
        known, built = world.need(eid, Powers).known, world.get(eid, Build)
        swapped = dict(c.rpartition(":")[2].split("+") for c in (built.choices if built else ())
                       if c.startswith("swapped:"))
        held = [ref if ref in known else swapped.get(ref, ref) for ref in self.powers]
        mine = [(row.level, ref) for ref in held
                if (row := get(ref)) is not None and row.level > 0
                and row.usage.name == usage and ref not in self.kept_back
                and row.action is not ActionType.NONE]
        return min(mine)[1] if mine else ""

    def stabilise(self) -> None:
        """Bring a dying character to 1, which a rest does when surges cannot.

        **Dying only, never dead.** `down` is the death floor and a sheet
        past it is removed from the party by `bury` rather than stood up --
        the two answers Camille gave are different answers and collapsing
        them would resurrect somebody. #923.

        `hp is None` means untouched and is left alone: a party that has not
        fought must land exactly as it did before any of this existed, which
        is what keeps the replay fixtures pinning something.
        """
        if self.hp is None or self.down or self.hp > 0:
            return
        self.hp = 1

    @property
    def speaks(self) -> tuple[str, ...]:
        """Every language this hero speaks and reads. #2176."""
        from combat_engine.chargen import languages

        return languages.spoken(self.race, self.feats, self.theme, self.level,
                                self.languages, self.background, self.choices)

    @property
    def before(self) -> Sheet:
        """This hero without the levels still to be chosen for, worn as they are now."""
        return replace(self, owed={}, **self.owed)

    def choosable(self) -> dict:
        """What `grow` writes, as it stands."""
        return {"level": self.level, "feats": list(self.feats), "powers": list(self.powers),
                "skills": list(self.skills), "rises": list(self.rises),
                "choices": list(self.choices), "languages": list(self.languages)}

    def grow(self, up: chargen.Character) -> None:
        """Write down a new level: everything one can change. #1951.

        The most hit points and surges go up at once, and what is left of each by as
        much: who was unhurt stays so, and who was hurt is hurt by the same. #2131.
        """
        was = fielded(self.character) if self.max_hp and not self.down else None
        self.level = up.level
        self.feats, self.powers = list(up.feats), list(up.powers)
        self.skills, self.rises = list(up.skills), list(up.rises)
        self.choices = list(up.choices_pinned)
        self.languages = list(up.languages)
        if was is None:
            return
        from combat_engine.engine.components import Health

        old, new = (world.need(eid, Health) for world, eid in (was, fielded(self.character)))
        more, surges = new.max_hp - old.max_hp, new.max_surges - old.max_surges
        self.max_hp += more
        if self.hp is not None:
            # Losing a feat takes its hit points back, and fells nobody.
            self.hp = max(1, self.hp + more) if self.hp > 0 else self.hp + more
        if self.max_surges:
            self.max_surges += surges
            if self.surges is not None:
                self.surges = max(0, self.surges + surges)

    def fit_out(self, seed: int) -> None:
        """Deal magic items for every place that is empty, and keep them. #2213.

        For a hero who has just left level 1, where there are none to deal. With
        an empty kit they were dealt a new one by every fight.
        """
        from dataclasses import asdict
        from random import Random

        from .wear import settle

        self.fitted = True
        worn = {k["slot"] for k in self.kit}
        for one in chargen.treasure(self.character, Random(f"{seed}:{self.cls}:gear")):
            if one.slot in worn:
                continue
            self.kit = [*self.kit, asdict(one)]
            chose, still = settle(self, one, [])
            self.choices, self.unasked = [*self.choices, *chose], [*self.unasked, *still]

    @property
    def character(self) -> chargen.Character:
        """The build request this sheet is a record of."""
        from combat_engine.chargen import Magic

        return chargen.Character(
            self.cls, self.level, build=self.build, race=self.race,
            chassis=self.chassis,
            powers=list(self.powers), feats=list(self.feats),
            skills=tuple(self.skills),
            arms=tuple(self.arms),
            race_up=self.race_up,
            rises=tuple(self.rises),
            languages=tuple(self.languages),
            # **Handed back, or `spawn` deals a fresh one.** This is the
            # read half of #1156: the field exists so the board stops
            # dealing its own off the fight's seed, and it only stops if
            # the request carries it.
            background=self.background,
            theme=self.theme,
            worships=self.worships, race2=self.race2, race2_power=self.race2_power,
            # **The chosen array, handed back for `background`'s reason.**
            # `chargen.base_scores` prefers it over the class page's own
            # arrangement, so a person who put the 16 somewhere else keeps
            # it across every fight in the campaign. Empty means "arrange
            # it", which is what every dealt character has. `#793`.
            scores=dict(self.scores),
            # **The pin, for the same reason `background` above is one**:
            # the field exists so the board stops re-deriving its own, and
            # it only stops if the request carries it. `#1707`.
            choices_pinned=tuple(self.choices),
            # **Rebuilt from the stored dicts, not re-dealt.** `Magic` takes
            # tuples where JSON gives lists, so every tuple field is
            # coerced back -- without that an item compares unequal to the
            # one that was stored and `drivers` would be asserting on a
            # near-miss. #1101.
            #
            # **Derived from the dataclass rather than listed, because the
            # list went stale the first time `Magic` grew a field.**
            # `crit_more` landed with `#1608` and this coerced `base` and
            # `powers` by name, so a sheet through JSON came back with a
            # **list** there and `drivers.party_kit`'s round-trip
            # assertion went red -- *"a loaded party's items compare
            # unequal to the ones it saved and every spend against them is
            # silently dropped"*, in that rule's own words. Asking the
            # fields means the next one is coerced without anybody
            # remembering. `#1259`'s rebuild is what surfaced it.
            gear=tuple(_magic_from(item) for item in self.kit),
            # **Expanded from the count dict, so two of a kind is two
            # entries.** `Gear.carried` is a list because a party can hold
            # two of one potion and spend them one at a time; `carried`
            # here is a count because that is what a visible inventory
            # wants. Sorted so a reload fields them in the same order as
            # the save -- `dict` order survives a JSON round trip but a
            # party assembled two different ways should still match.
            #
            # No rebuilding to do, unlike `gear` above: a consumable is a
            # ref and nothing else, which is why `Character.carried` holds
            # refs where `Character.gear` holds whole `Magic` records.
            carried=tuple(
                ref
                for ref, count in sorted(
                    [*self.consumables.items(), *_one_use(self.carried).items()])
                for _ in range(max(0, count))
            ),
        )


def _one_use(carried: dict[str, int]) -> dict[str, int]:
    """Which of what is in a pack is used up by using it: potions and the like."""
    from combat_engine.db import game

    return {ref: count for ref, count in carried.items() if count > 0 and game().execute(
        "SELECT 1 FROM item WHERE ref = ? "
        "AND category IN ('Consumable', 'Alchemical Item')", (ref,)).fetchone()}


@dataclass
class Party:
    """A party with a lifetime longer than one fight.

    The thing #72 is about. Four sheets and a day's worth of wear on them.
    """

    sheets: list[Sheet] = field(default_factory=list)

    @classmethod
    def of(
        cls,
        names: list[str] | None = None,
        level: int = 1,
        *,
        seed: int = 0,
        feats: dict[str, list[str]] | None = None,
        themed: bool = False,
    ) -> Party:
        """A fresh party, unwounded, nothing spent -- and **dealt here**.

        `themed` deals everybody a theme. A campaign asks for it and nothing
        else does. #1740.

        The hand is dealt once, now, off `seed` rather than off whichever fight
        the party walks into. `chargen.spawn` deals from `world.rng.seed` when a
        `Character` names no powers, so leaving it to the fight meant a party
        that changed shape between two encounters -- see `Sheet.powers`.

        The same three dealers `spawn` uses, in the same order and off the same
        shape of key, so a dealt party is one `spawn` would have dealt.
        """
        from dataclasses import asdict
        from random import Random

        from combat_engine.chargen import (
            DEAL_BUILDS,
            DEAL_DEITY,
            DEAL_RACES,
            Character,
            _build_options,
            _trained_skills,
            armed_with,
            background_learned,
            beast_fork,
            build_of,
            chassis_of,
            class_training,
            deal_background,
            deal_build,
            deal_chassis,
            deal_consumables,
            deal_deity,
            deal_fork,
            deal_race,
            deal_second_race,
            deal_theme,
            dealt_hand,
            feats_for,
            item_choices,
            item_facts,
            keep_swapped,
            languages,
            odd_gear,
            power_buys,
            power_swap,
            scores_for,
            superiors_for,
            themes,
            treasure,
        )

        # In here because `xp` imports this module.
        from combat_engine.story import xp

        sheets: list[Sheet] = []
        # **The classes are drawn now, not taken from `PARTY`.** `#1249`, on
        # Camille's ruling that a party should be *"randomly chosen"* with at
        # least one of each role. An explicit `names=` still wins, which is
        # what every caller that pins a line-up relies on.
        drawn = (names
                 or (role_balanced(seed, len(PARTY)) if DEAL_CLASSES
                     else list(PARTY)))
        for name in drawn:
            asked_race, key = race_and_class(name)
            # **Which chassis first, because the leg draw depends on it.**
            # `chassis_of(key, "")` is the resolver's first-in-sorted-order,
            # so every cleric was a templar and every wizard an arcanist.
            chassis = (
                deal_chassis(Random(f"{seed}:{key}:chassis"), key)
                if DEAL_BUILDS else chassis_of(key)
            )
            # **Drawn, not defaulted.** `build_of(key, "")` is the
            # resolver's answer -- the first leg the class lists -- and
            # asking a resolver to deal is what left 73 legs never dealt.
            # Its own keyed stream, like the race and the gear below.
            #
            # **`chassis=` so the two draws cannot contradict each other.**
            # `BUILDS` is keyed by class, so without it a base sorcerer
            # could be dealt an elementalist specialty -- a character with
            # no source at all. The key is unchanged, so this does not move
            # a hand for any class whose pool does not narrow, which is
            # 25 of 26.
            # **The leg is drawn twice and the first one is not wasted.**
            # Camille's ruling on `#1244` weights the leg by the race --
            # *"prefer legs which align with the selected race's ability
            # score bonuses"* -- and `deal_race`'s scorer wants a leg to
            # rank races against, so the two want opposite orders.
            #
            # Broken by giving the race's scorer the **unweighted** draw,
            # which is precisely what it got before this ruling, so **no
            # dealt race moves**. The leg the character actually takes is
            # then weighted by that race.
            #
            # The alternative -- scoring the race against no leg at all,
            # which is what Camille's *"choose race, then choose class"*
            # literally orders -- changes **64 of 96** dealt races in a
            # 24-seed probe. That is a far larger change than this ruling
            # is about and is asked about on the issue rather than taken.
            unweighted = (
                deal_build(Random(f"{seed}:{key}:build"), key, chassis)
                if DEAL_BUILDS else build_of(key, "")
            )
            race = asked_race or (
                deal_race(Random(f"{seed}:{key}:race"), key, unweighted)
                if DEAL_RACES else ""
            )
            # **And now the leg, weighted by the race.** With no race
            # dealt this is the unweighted draw unchanged, so turning
            # `DEAL_RACES` off leaves the leg exactly where it was.
            build = (
                deal_build(Random(f"{seed}:{key}:build"), key, chassis, race)
                if DEAL_BUILDS and race else unweighted
            )
            # `race=` so `dealt_hand`'s own pre-feat training derivation is
            # the one this dealer would compute: a skill power is drawn from
            # the trained set, and the race trains a character as surely as
            # the class does. Same key as the `_trained_skills` call below.
            # #1162.
            # **`who_chassis=` for the reason `race=` is here, and leaving
            # it out was a live bug for one commit.** `dealt_hand` is
            # chassis-dependent -- measured, a cleric's hand is 21 refs
            # with 4 class features on `templar` and 26 with 9 on
            # `warpriest` -- and `Sheet.character` arms the *dealt*
            # chassis. So a dealt warpriest's `Sheet.powers` held the
            # templar's four features while the character it built held
            # the warpriest's nine. Shipped in `2ece3624` and fixed here.
            # **And the background, for the reason the kit is dealt here.** `spawn`
            # deals one off the *fight's* seed, so the same cleric came out
            # of three fights with three histories and three different
            # `background_skill` bonuses -- athletics, heal, arcana. Its own
            # stream, keyed the way the others are. #1156.
            #
            # The god first, since some ask for one, and the skills after it, since some
            # add to the class's list: the order `maker.interview` asks in. #2421, #2419.
            god = deal_deity(Random(f"{seed}:{key}:deity"), key) if DEAL_DEITY else ""
            history = deal_background(
                Random(f"{seed}:{key}:background"),
                Character(cls=key, level=level, build=build.name, race=race,
                          chassis=chassis, worships=god))
            learned = background_learned(history)
            learnt = sorted(class_training(
                key, race, Random(f"{seed}:{key}:skills"), chassis=chassis,
                learned=learned))
            theme = (deal_theme(Random(f"{seed}:{key}:theme"), race, key,
                                build, learnt, level) if themed else "")
            odd, lean = odd_gear(seed, key, level, build, chassis, race, learnt, theme)
            hand = dealt_hand(seed, key, level, build,
                              who_chassis=chassis, race=race, theme=theme,
                              trained=learnt, arms=odd, lean=lean)
            beast = beast_fork(build, seed, key)
            goes = tuple(f"option:{beast.ref}:{ref}" for ref in beast.dealt) if beast else ()
            taken = list((feats or {}).get(key, [])) or feats_for(
                key, level, armed_with(build, odd),
                Random(f"{seed}:{key}:{build.name}:feats"), list(hand), race,
                skills=learnt, like=Character(
                    key, level, chassis=chassis, race=race,
                    choices_pinned=(*goes, *deal_fork(race, (), f"{seed}:{key}"))),
            )
            # The same swap `spawn` makes, and it has to happen here too: a feat
            # that hands over a card takes one back, so a hand pinned before the
            # swap is a hand `spawn` would then alter -- which is the drift this
            # method exists to stop.
            traded: set[str] = set()
            kept = keep_swapped(
                list(hand), power_swap(list(hand), list(taken), record=traded), traded)
            kept = power_buys(kept, taken, level, build, f"{seed}:{key}", record=traded,
                              skills=learnt, cls=key, race=race)
            # **The kit, dealt here for the same reason the hand is.** It was
            # dealt inside `spawn` off `world.rng.seed` -- the fight's seed --
            # so a party walked into every encounter wearing different things:
            # measured over four fights in one day, **zero item overlap**.
            #
            # Its own stream, keyed the way the others are, so dealing gear
            # moves neither the hand nor the feats nor the fight's dice.
            #
            # Stored as dicts because that is what `save.py` round-trips with
            # no encoder, and rebuilt by `Sheet.character`.
            kit = [
                asdict(magic)
                for magic in treasure(
                    Character(key, level, build=build.name, race=race,
                              chassis=chassis, arms=odd,
                              powers=list(kept), feats=list(taken)),
                    Random(f"{seed}:{key}:gear"),
                )
            ]
            # **And the skills, for the reason the kit is dealt here.**
            # `_trained_skills` runs inside `spawn` off the *fight's* seed,
            # so a party's training was re-rolled per encounter -- measured,
            # 4 of 4 pinned characters differed across four fight seeds.
            # Its own stream, keyed the way the others are.
            trained = sorted(_trained_skills(
                key, list(taken), Random(f"{seed}:{key}:skills"), race,
                chassis=chassis, learned=learned))
            race2, race2_power = deal_second_race(
                Random(f"{seed}:{key}:second-race"), race, key, build)
            # **And the consumables, for the reason the kit is dealt here,
            # one step further.** `spawn` deals two off the *fight's* seed,
            # so a party walked into every encounter with different potions
            # -- and unlike a worn item a consumable is *spent*, so the
            # fight-seeded deal also handed a drunk one back. Measured:
            # `drivers.party_kit`'s four-fights-in-a-day assertion went red
            # on exactly this, which is the same assertion `#1101` was
            # written for.
            #
            # Into `carried`, which is the field for a thing the party is
            # holding, and whose own note records the other half of this
            # gap: *"a visible count that cannot be drunk is honest"*. A
            # module's gift and a dealt potion are the same kind of object
            # and now behave alike.
            #
            # Its own stream, keyed the way the others are.
            potions: dict[str, int] = {}
            for ref in deal_consumables(level, Random(f"{seed}:{key}:consumables")):
                potions[ref] = potions.get(ref, 0) + 1
            # **And the build options, for the reason the four above are
            # dealt here, and it is the widest of them.** `spawn` draws
            # these off the *fight's* seed, so a character's forks were
            # re-drawn every encounter -- measured on `#1727`, **12 of 32**
            # pinned characters came out of each of four fights different.
            #
            # And unlike the kit this reaches the character's **hand**: a
            # runepriest's rune, a druid's three summon picks, a swordmage's
            # leg fork. So a third of every party was a different character
            # from fight to fight, holding different cards.
            #
            # `_build_options` is `chargen`'s and private, which is the one
            # awkward part of dealing it here -- but the alternative is a
            # second copy of the fork walk, and `BUILD_OPTIONS`,
            # `EXTRA_PICKS` and `options_for`'s `held` are all its to know.
            # Its own stream, keyed the way the other four are. #1727.
            picked = sorted(traded | item_choices(
                [p for k in kit for p in k["powers"]], build.name,
                f"{seed}:{key}:build-option", held=item_facts(kit, [*kept, *taken]),
            ) | deal_fork(race, taken, f"{seed}:{key}") | _build_options(
                [*taken, *kept], None, build.name,
                key=f"{seed}:{key}:build-option",
                usable=superiors_for(key, build, race, odd, feats=taken)))
            # **And the ability array, which is the SEVENTH thing this
            # dealer and `maker.interview` have had to be taught in step
            # with each other.** `drivers.chargen_defaults` asserts the two
            # produce the identical `Sheet`, and it caught this within a
            # minute of the interview learning to ask: `scores: dealt {}
            # made {'str': 16, ...}` on the cleric and the warlock.
            #
            # No stream and no draw: `scores_for` is a deterministic
            # arrangement of `STANDARD_ARRAY` by the class page's own
            # ranking, so recording it changes no value -- it records what
            # `chargen.base_scores` would have computed anyway. What it
            # buys is that a person who chose differently keeps the
            # choice, because the field is then the thing both dealers
            # write and `Sheet.character` hands back. `#793`.
            # The class LINE, which this scope does not hold -- `Character
            # .line` is the one reader of it, and the same construction the
            # kit above uses.
            scores = {
                a.value: v
                for a, v in scores_for(
                    Character(key, level, build=build.name, race=race,
                              chassis=chassis).line,
                    build,
                ).items()
            }
            sheets.append(Sheet(
                cls=key, level=level, build=build.name, chassis=chassis,
                race=race, arms=list(odd),
                powers=kept, feats=taken, kit=kit, skills=trained,
                background=history, theme=theme, worships=god,
                race2=race2, race2_power=race2_power, consumables=potions, choices=picked,
                scores=scores, xp=xp.at(level),
                languages=languages.deal(f"{seed}:{key}", race, taken, theme, level,
                                         history, picked),
            ))
            if due := themes.lessons(theme, kept):
                from combat_engine.story import maker

                who = maker.train(sheets[-1].character, maker.take_default, seed=seed, due=due)
                sheets[-1].skills = sorted(who.skills)
                sheets[-1].choices = sorted(who.choices_pinned)
        return cls(sheets=sheets)

    def doomed(self) -> list[int]:
        """Which slots hold a character the rules call dead.

        **One definition, read by both `bury`s.** `Campaign.bury` needs the
        slots *before* the removal, to read the names off while they still
        describe who they describe -- and it first computed them itself,
        which is two copies of one rule. Found by a plant: changing the test
        in `Party.bury` left every assertion green, because `Campaign.bury`
        short-circuited on its own answer and never reached it. The same
        fault as #1014, and the same fix.
        """
        return [i for i, sheet in enumerate(self.sheets) if sheet.down]

    def bury(self) -> list[int]:
        """Take the dead out of the party. Returns the slots they held.

        Camille's ruling, 2026-10-30, verbatim as the option read:

            They leave the party
            The character is out of the campaign. The party plays on
            short-handed, and chargen can deal a replacement later.

        **The slots are returned rather than the sheets**, because three
        lists on `Campaign` run parallel to `sheets` by index -- `personas`,
        `control` and `formation` -- and dropping a sheet without dropping
        the same index from each silently hands a dead character's name and
        marching position to whoever was behind them. `Campaign.bury` is the
        caller that knows about those; this one is what arcade mode can
        reach, since `api/day.py` has a `Party` and no `Campaign`.

        **Dead, not dying.** `Sheet.down` is the death floor; a dying
        character is stabilised by `rest` instead. Collapsing the two would
        either resurrect somebody or delete somebody who could be healed.

        **Called before any rest**, which is an ordering this cannot enforce
        and the caller must keep: an extended rest sets `hp = None`, which
        erases the very number that says somebody died.
        """
        gone = self.doomed()
        # **Back to front**, or each removal shifts the indices of the ones
        # after it and the second deletion takes the wrong sheet.
        for i in reversed(gone):
            del self.sheets[i]
        return gone

    def rest(self, *, extended: bool = False) -> None:
        """Five minutes, or six hours.

        The same division `turns.short_rest` and `turns.extended_rest` make on a
        board, applied to the record instead -- and it has to be here as well as
        there, because this is the copy that outlives the fight.

        A short rest returns the encounter powers, leaves the dailies spent, and
        **spends surges to heal**, which is the one thing the board's version
        does not do and the reason it had to be written here. That is not a
        liberty: a short rest is the moment the printed rules let a character
        spend any number of healing surges, and without it the multi-encounter
        loop was useless -- measured, a party won its first fight and was wiped
        in the second two, because it walked in at -34 hit points.

        Surges are spent one at a time up to full and no further, which is the
        obvious reading of "any number" for somebody who wants to keep fighting.

        **And a character the surges could not reach is stabilised at 1.**
        This paragraph used to say the opposite -- *"a character past
        `dying_at` is not healed at all: dying is not a thing five minutes
        fixes, and quietly reviving one would make a wipe look like a win"* --
        and it was half right. It is right about **dead**, which is what
        `Sheet.down` and `dying_at` are: `bury` takes those sheets out of the
        party and no rest touches them. It was wrong about **dying**, because
        a dying character left at a negative total was then fielded at 0 by
        `_wear`'s clamp and fought at full capability, which is a worse lie
        than standing them up on purpose. #923.

        Camille's ruling, 2026-10-30, choosing between fielding a dying
        character down and stabilising one, verbatim as the option read:

            The rest stabilises them
            A scene boundary brings a dying character to 1 HP. No balance
            change, every fight starts full-strength, and nothing else is
            needed. A house rule, not the printed one.

        **After `heal`, not instead of it**, which is what keeps it a no-op
        for everything that already worked: a dying character *with* surges
        was already healed from a negative total up to full and still is, so
        the only case this reaches is the one the fixture actually produced --
        dying with **no surges left**, where the rest previously bought
        nothing and the clamp did the reviving silently.
        """
        from combat_engine.engine.dsl import get
        from combat_engine.engine.types import Usage

        for sheet in self.sheets:
            # **Both rests, which is what the card names.** `#1046`, and
            # it sits above the `extended` fork deliberately: a short rest
            # ends this window exactly as an extended one does, so putting
            # it inside either branch would have been half the rule.
            sheet.vestiges_used.clear()
            sheet.charges.clear()
            if extended:
                sheet.spent = dict.fromkeys(sheet.kept_back, 0)
                for held in sheet.packed.values():
                    held["used"] = {}
                sheet.per_day.clear()
                # *"When you next take an extended rest, the effect
                # ends."* The extended fork is the whole of that clause --
                # a short rest leaves them, which is why this is here and
                # not above the fork.
                sheet.kept_rolls.clear()
                sheet.hp = None
                # **A full pool, minus what the rest does not give back.**
                # The printed rule is explicit and the shipped half of
                # `#971` got it wrong: a surge lost to a failed Endurance
                # check is *not* recovered by an extended rest, and
                # `surges = None` gave every one of them back. So a party
                # could stand in the cold all night, fail check after
                # check, and wake up whole -- the cost `run.weather`
                # charges was being refunded by the next rest.
                #
                # `None` still means a full pool and is what a party with
                # nothing owed gets, so the common case is unchanged.
                owed = sum(sheet.withheld.values())
                # **`None` when the pool cannot be measured, not zero.**
                # `max_surges` is read off a board, so a sheet that has
                # never been fielded holds 0 -- and `0 - owed` floored at 0
                # would take every surge from a character whose pool nobody
                # knows. Zeroing a number you cannot measure is the worse
                # of the two errors.
                #
                # It is also unreachable through the only writer, and the
                # reason is **not** the one first written here. That said
                # `weather` strikes before it writes a debt, so the ordering
                # inside `weather` was the guarantee -- and a plant moving
                # the strike after the debt left `drivers.cold_debt`
                # entirely green, which is how the mistake showed.
                #
                # The ordering is irrelevant: this branch reads
                # `max_surges` at **rest** time, not at debt time, and
                # `weather` lays and strikes a board in the same call that
                # writes a debt. So by the time any rest looks, a harvest
                # has happened and the pool is measured, whichever order
                # the two statements sit in. `drivers.cold_debt` asserts
                # the thing that matters -- every sheet that owes a surge
                # has a measured pool -- rather than an ordering that does
                # not.
                sheet.surges = (
                    None if not owed or sheet.max_surges <= 0
                    else max(0, sheet.max_surges - owed)
                )
                sheet.action_points = 1
                sheet.failures = 0
                # **A rest ends stabilised, both ways round.** An extended
                # rest sets `hp = None`, so nobody is dying any more and
                # the flag would describe a state that no longer exists;
                # a short rest heals and then `stabilise()` stands a dying
                # character up at 1. Either way the clock it stopped is
                # gone. A flag nothing clears is the shape `campaign.denied`
                # was built to avoid. #1075.
                sheet.stable = False
                continue
            sheet.failures = 0
            sheet.stable = False
            for spent in (sheet.spent, *(h["used"] for h in sheet.packed.values())):
                for ref in list(spent):
                    row = get(ref)
                    if ref not in sheet.kept_back and (
                            row is None or row.usage is not Usage.DAILY):
                        del spent[ref]
            sheet.heal()
            sheet.stabilise()


def _always_on(ref: str) -> bool:
    """A trait: no action, and nothing to wait for. `turns.arm_traits`' test."""
    from combat_engine.engine.dsl import get
    from combat_engine.engine.types import ActionType, Usage

    row = get(ref)
    return (row is not None and row.action is ActionType.NONE
            and not row.triggers and row.usage is not Usage.DAILY)


def _of_a_row(key: str) -> bool:
    """Is this charge a row's own, `<ref>` or `<ref>:<what>`?

    The rest of `Powers.charges` is notes about one fight: who was hidden, who
    failed to spot whom by a number that means somebody else on the next board.
    """
    from combat_engine.engine.dsl import get

    return get(key) is not None or get(key.rpartition(":")[0]) is not None


def _as_they_came(world: World, eid: int, sheet: Sheet) -> None:
    """Take back what laying the traits handed out a second time. #2134.

    A feat that raises a pool fills what it adds, which is right on the first
    board and a gift on every later one: five hit points or a surge a fight.
    So the lower number stands, and a trait that costs something still does.
    """
    from combat_engine.engine.components import Health, Powers

    health = world.get(eid, Health)
    if health is not None:
        if sheet.hp is not None:
            health.hp = min(health.hp, sheet.hp)
        if sheet.surges is not None:
            health.surges = min(health.surges, sheet.surges)
    powers = world.get(eid, Powers)
    if powers is not None:
        for ref, uses in powers.granted_uses.items():
            if (gone := sheet.spent.get(ref, 0)) > 0:
                powers.granted_spent[ref] = gone
                if gone >= uses:
                    powers.forbidden.add(ref)
                    powers.spent_out.add(ref)


def _wear(world: World, eid: int, sheet: Sheet) -> str:
    """Put a sheet's wear on a freshly built character.

    After `spawn` rather than instead of it, which is the whole shape of this:
    the character is rebuilt from its class every time, so a content wave or a
    rules fix reaches a party mid-day, and only the wear is carried.

    `None` means "whatever a fresh one has", so a party that has not fought
    lands exactly as it did before any of this existed -- which is what keeps
    the six replay fixtures still pinning something.

    **A character recorded below zero is fielded dying, not clamped to
    zero.** `max(0, ...)` put a sheet at -26 onto the board `alive`,
    `conscious` and able to act -- #923, which lived a month because it did
    it in silence, then #1023 when the same thing survived on the one path
    #923's rulings do not reach: a module putting two fights back to back
    with no rest between (#947). Measured before this: `-10` with no rest
    was fielded at 0, `alive` and `can_act`.

    **This used to print the clamp instead of fixing it**, on the ground
    that standing somebody up without a rest would override Camille's
    ruling and that inventing a rest is the quiet correction this component
    is told not to make. Both halves of that were right and the conclusion
    was wrong: the third option is to field them **in the state the sheet
    records**, which overrides nothing and invents nothing. Camille's
    ruling, on #1023:

    > *"Closest to death is by number of failures. The bounding is that
    > characters continue to make death saving throws and they will either
    > die or stabilize eventually."*

    So the fix is `resolve.restore_hp`, which **already existed for this**
    -- #1022 built it and its own docstring describes this fault -- and
    everything else needed is already here and already correct:

    * `Encounter._death_saves` rolls at each `TurnEnd` while dying, kills on
      the third failure and spends a surge on a natural 20, which is the
      printed rule in full;
    * `health.failures` is carried both ways by this function and by
      `harvest`, and `rest` zeroes it -- so *"three times before you take a
      rest"* holds across a run of fights without one.

    `restore_hp` is idempotent, applies the conditions through
    `effects.apply` so a `ConditionApplied` fires, and **must be called
    before `Encounter.start`** -- which it is, because `field_encounter`
    spawns the party before `run._fight` builds the encounter.

    **Returns a sentence whenever that happens**, because a party fielding a
    dying character is a thing the player has to know: it is the difference
    between a fight at four and a fight at three and a body.
    """
    from combat_engine.engine.components import ActionPoints, Health, Mod, Mods, Powers
    from combat_engine.engine.events import RoundStart

    from .raising import WEAK_AT

    if sheet.weak:
        mods = world.get(eid, Mods) or world.add(eid, Mods())
        mods.items += [Mod(what, -1, label="back from the dead") for what in WEAK_AT]
    said = ""
    health = world.get(eid, Health)
    if health is not None:
        if sheet.hp is not None:
            if sheet.hp < 0:
                from combat_engine.engine.resolve import restore_hp

                # `restore_hp` answers in its own vocabulary -- "dropped"
                # for a creature between zero and the floor. The player's
                # word for that state is *dying*, which is also what the
                # printed death-save rule calls it.
                what = {"dropped": "dying", "dead": "dead"}.get(
                    restore_hp(world, eid, sheet.hp), "standing")
                # **Stabilised survives the fight that ended.** Put back
                # after `restore_hp`, which calls `_revive` and so clears
                # everything a previous board left -- including this. Before
                # it, and the restore would wipe the thing the party spent a
                # standard action on. #1075.
                if what == "dying" and sheet.stable:
                    from combat_engine.engine.components import Condition
                    from combat_engine.engine.durations import When

                    world.effects.apply(
                        eid, eid, When.ENCOUNTER, label="stabilised",
                        conditions=(Condition.STABLE,),
                    )
                    what = "dying but stable"
                said = Line(
                    f"{sheet.cls.title()} was recorded at {sheet.hp} and is "
                    f"fielded {what} -- no rest stood them up (#1023).",
                    "note",
                    f"The {sheet.cls} has had no rest, and starts this fight "
                    f"{what}.",
                )
            else:
                health.hp = max(0, min(sheet.hp, health.max_hp))
        if sheet.surges is not None:
            health.surges = max(0, min(sheet.surges, health.max_surges))
        health.failures = sheet.failures
    points = world.get(eid, ActionPoints)
    if points is not None:
        points.points = sheet.action_points
    # **The diseases the party is carrying, and nothing read them back.**
    # `harvest` has written `Afflictions.contracted` onto the sheet since
    # `503512fb` and this function carried every other kind of wear, so a
    # disease caught in one fight was recorded and then **forgotten by the
    # next board**: measured, a sheet holding `x5_11` at stage 2 produced a
    # board with no `Afflictions` component at all.
    #
    # Added rather than assigned, because the component may already hold
    # something: `chargen.spawn` does not make one, but a future grant
    # might, and the worse stage is the one that matters -- the same
    # `max` `harvest` takes in the other direction.
    #
    # This is what `turns.arm_afflictions` reads, so without it the
    # dispatcher would have nothing to dispatch on any board but the one
    # the disease was caught on. #948.
    if sheet.afflictions:
        from combat_engine.engine.components import Afflictions

        caught = world.get(eid, Afflictions) or world.add(eid, Afflictions())
        for ref, stage in sheet.afflictions.items():
            caught.contracted[ref] = max(
                int(stage), int(caught.contracted.get(ref, 0))
            )
    powers = world.get(eid, Powers)
    if powers is not None:
        # Only what the character actually has. A sheet written at one level and
        # fielded at another, or a build whose rows moved under it, must not
        # carry a spend for a row it no longer holds.
        has = set(powers.known)
        if not has >= set(sheet.spent):
            # And what a feat or a feature hands over once the fight begins.
            there, who = fielded(sheet.character)
            has |= set(there.need(who, Powers).known)
        # A trait is laid on every board, so having been laid on the last one is
        # no spend. #2134.
        for ref, round_ in sheet.spent.items():
            if ref in has and not _always_on(ref):
                powers.used[ref] = round_
        world.bus.on(RoundStart, lambda _: _as_they_came(world, eid, sheet),
                     once=True)
        # The remnant history, unfiltered. `#1046`: unlike `spent` above it
        # is **not** keyed on a row the character holds -- a remnant is a
        # thing bargained with, not a power in the hand -- so filtering it
        # through `powers.known` would empty it every fight.
        powers.vestiges_used[:] = list(sheet.vestiges_used)
        powers.charges = dict(sheet.charges)
        # The day's allowances, unfiltered: a `per_day` count is keyed on the
        # row that *grants* the allowance, which for a class feature is not in
        # `powers.known` at all. Filtering it the way `spent` is filtered
        # would drop every one of them.
        powers.per_day = dict(sheet.per_day)
        # The recorded rolls, unfiltered for `per_day`'s reason: they are
        # keyed on the row that RECORDED them, which for `p14141` is a
        # caster's power and not something this creature knows. Filtering
        # through `powers.known` would empty it every fight.
        powers.kept_rolls = {k: list(v) for k, v in sheet.kept_rolls.items()}
    return said


def harvest(world: World, party: Party) -> None:
    """Read the party's wear back off the board a fight was fought on.

    The other half of handing a sheet to `field_encounter`: without this the
    party walks out of every fight as fresh as it walked in, which is the state
    #72 describes.

    Matched by position, because that is what put them on the board. Matching by
    class would break the moment a party fields two of one, and a `Sheet`
    carries no entity id on purpose -- an id belongs to a world, and this
    outlives one.

    **Temporary hit points are not harvested**, and that is the printed rule
    rather than an omission: they last until the end of the encounter. Nor are
    conditions. A save-ends effect at the moment the last enemy drops is a rules
    question rather than an engineering one, and the honest answer is that
    nothing here can carry one -- a condition is held by the `World`'s duration
    book, which is what does not survive. Said out loud because a party walking
    out of a fight still dazed is a thing somebody will expect.
    """
    from combat_engine.engine.components import (
        ActionPoints,
        Afflictions,
        Gear,
        Health,
        Ident,
        Powers,
        Side,
    )

    # **Only the characters, not everything on their side.** A familiar is
    # a `Team.PC` creature with `Health`, so the side holds five entities
    # for a party of four, and this zip matched sheets to whatever came out
    # of `each(Side)` in order. On the board it was measured on it happens
    # to be harmless -- the familiar sorts last and `strict=False` drops it
    # -- which is luck. Anything PC-side appearing *before* one of the
    # characters shifts every sheet after it: a character's hit points and
    # surges written from a summon's, and the summon's written nowhere.
    #
    # A filter rather than a different matching scheme. Positional
    # matching is right for the reason the docstring gives -- a `Sheet`
    # carries no entity id and matching by class breaks on two of one --
    # so what it needs is to walk only the creatures the sheets are
    # *about*. `chargen.spawn` gives every character `c:<class>`; a
    # summon, a companion or a conjuration never does. #797.
    on_board = [
        eid for eid, side in world.each(Side)
        if side.team == Team.PC
        and (ident := world.get(eid, Ident)) is not None
        and ident.ref.startswith("c:")
    ]
    for sheet, eid in zip(party.sheets, on_board, strict=False):
        # **What is left on the person, so a drunk potion stays drunk.**
        # The half a pin alone does not give: `Party.of` deals the
        # consumables once and `Sheet.character` hands them back, but
        # without this they come back *whole* after every fight and the
        # party has infinite potions. `dsl.use` takes a spent one out of
        # `Gear.carried`, so what the list holds at the end of the fight is
        # exactly what survived.
        #
        # Written unconditionally, including to `{}` when the last one was
        # drunk -- "nothing left" is a state and not a missing reading,
        # and a truthiness guard here would make the final potion
        # immortal.
        #
        # Unlike `kit`, which is never consumed and so needs no write-back
        # at all. That asymmetry is the whole reason a consumable could not
        # simply be filed under `kit`.
        gear = world.get(eid, Gear)
        if gear is not None:
            # Only what this hero came with: a holy symbol and an assassin's
            # vials are dealt anew by every fight, and piled up. #2238.
            dealt: dict[str, int] = {}
            pack = _one_use(sheet.carried)
            for ref in {*sheet.consumables, *pack}:
                left = gear.carried.count(ref)
                kept = min(pack.get(ref, 0), left)
                if ref in pack:
                    sheet.carried[ref] = kept
                    if not kept:
                        del sheet.carried[ref]
                if rest := min(sheet.consumables.get(ref, 0), left - kept):
                    dealt[ref] = rest
            sheet.consumables = dealt
        health = world.get(eid, Health)
        if health is not None:
            sheet.hp = health.hp
            sheet.max_hp = health.max_hp
            sheet.surges = health.surges
            sheet.max_surges = health.max_surges
            sheet.failures = health.failures
            # Read off the board rather than inferred from the numbers: a
            # negative total says *dying*, and whether somebody has been
            # stabilised is a separate fact that only the condition knows.
            from combat_engine.engine.components import Condition
            from combat_engine.engine.query import is_ as _is

            sheet.stable = _is(world, eid, Condition.STABLE)
        points = world.get(eid, ActionPoints)
        if points is not None:
            sheet.action_points = points.points
        powers = world.get(eid, Powers)
        if powers is not None:
            # Something in the fight may have given a power back. #1948.
            sheet.spent = dict.fromkeys(sheet.kept_back, 0) | powers.used
            # A handed-over power with its own count is not in `used`. #2134.
            sheet.spent |= {r: n for r, n in powers.granted_spent.items() if n}
            sheet.per_day = dict(powers.per_day)
            # **Only what is left.** The row pops a face as it is spent, so
            # an emptied list is three results used and the effect over --
            # which is the printed end condition, carried across the fight
            # rather than re-derived.
            sheet.kept_rolls = {
                k: list(v) for k, v in powers.kept_rolls.items() if v
            }
            sheet.vestiges_used = list(powers.vestiges_used)   # `#1046`
            sheet.charges = {k: n for k, n in powers.charges.items()
                             if n and _of_a_row(k)}
        # **What the fight left in them.** `Afflictions` lives on a creature
        # in a `World` that does not outlive the encounter, and
        # `affliction.tick()` reads `Sheet.afflictions` at the extended
        # rest. Nothing connected the two, so a disease caught in a fight
        # was forgotten the moment the board went -- and `tick()` returned
        # `[]` for every party, which looks exactly like a party that
        # caught nothing. #948 step 4.
        #
        # **`contracted` only, never `pending`.** An exposure whose saving
        # throw is still owed is not a disease yet: `c.expose` settles it on
        # the encounter ending and either moves it across or drops it. A
        # pending entry surviving the fight would be a disease nobody ever
        # failed a save against. (That settling is why #1097 had to land
        # first -- three of `run._fight`'s four exits never finished the
        # encounter, so nothing was ever contracted for this to carry.)
        #
        # **Merged rather than assigned**, because a sheet carries diseases
        # between fights: a character who caught one in scene two and
        # another in scene five holds both, and `tick()` advances each on
        # its own track. Assignment would make the newest fight the whole
        # history.
        afflictions = world.get(eid, Afflictions)
        if afflictions is not None and afflictions.contracted:
            for ref, stage in afflictions.contracted.items():
                # The worse of the two, so re-catching something already
                # advanced does not reset it to stage 1 -- which is what
                # every card's stage 1 would do on a second exposure.
                sheet.afflictions[ref] = max(
                    stage, sheet.afflictions.get(ref, 0))


def mixed(pool: list[str]) -> list[str]:
    """Reorder a pool so consecutive picks come from different roles."""
    from combat_engine.db import game

    db = game()
    by_role: dict[str, list[str]] = {}
    for ref in pool:
        row = db.execute("SELECT role FROM monster WHERE ref = ?", (ref,)).fetchone()
        by_role.setdefault((row["role"] if row else "") or "", []).append(ref)
    out: list[str] = []
    while any(by_role.values()):
        for role in [*ROLE_ORDER, *sorted(set(by_role) - set(ROLE_ORDER))]:
            if by_role.get(role):
                out.append(by_role[role].pop(0))
    return out


#: What an encounter can look like, and Camille's list. Every one of them spends
#: the party's XP budget, which is the thing the bare draw did not do: it took four
#: creatures whatever their rank, so **11 of 24 level-10 draws came out over
#: budget** -- three of them at 4,000 XP and one at 6,000, against a standard 2,000.
#: An elite is worth two standards and a solo five, so "four creatures" is a count
#: and not a budget.
#: The shapes a random encounter is **drawn** from, which is now the
#: printed five rather than four of our own. Camille's call, 2026-10-30,
#: asked directly and answered yes. #951.
#:
#: The printed d10 rolls them at equal weight -- commander and troops,
#: wolf pack, dragon's den, battlefield control, double line -- so `leader`
#: and `solo` keep their places as the first and third of those, and the
#: three that had no analogue join them.
#:
#: **`standard` and `elites` leave the draw, and that is the part worth
#: knowing.** Neither is a printed template: `standard` is "a mix of roles
#: freely" and `elites` is the only shape that fielded elite monsters at
#: all. Both are still reachable by name through `SHAPES_BY_NAME`, so
#: nothing can no longer be built -- but a random arcade board will not
#: produce an elite pair any more, and that was not obvious from the ask.
PARADIGMS = ("leader", "wolf pack", "solo", "battlefield control",
             "double line")

#: Every shape that can be **asked for** by name, which is a longer list
#: than the one that gets **drawn** -- it keeps `standard` and `elites`,
#: which the printed draw does not roll. #951.
SHAPES_BY_NAME = (*PARADIGMS, "standard", "elites")

#: How many standards' worth each rank costs, from the printed maths.
RANK_COST = {"standard": 1, "elite": 2, "solo": 5}


#: How much of the budget each rank in a paradigm should spend.
#: What one creature of each rank is worth, in standard monsters. The printed maths,
#: which `_compose`'s docstring already states: "An elite is two standards and a solo five".
#:
#: Used to work out what **one slot** of a rank should cost, which is what the fit window
#: has to be centred on. Centring it on the whole group's share instead is #323: at level 5
#: the elite window became 640-1040 against elites costing 300-700, so the only candidates
#: that "fit" were the six costing 700 -- one of those was taken and `spent + cost >
#: want * 1.1` then refused a second, so a two-elite encounter fielded **one** creature.
#:
#: At level 10 the same arithmetic let two through by accident, because no elite in the band
#: cost enough to fill the budget alone. The body count was an accident of which elites
#: happened to be written at a level, which is why it was right at one and wrong at another.
WORTH = {"standard": 1.0, "elite": 2.0, "solo": 5.0, "minion": 0.25}

COMPOSITION: dict[str, list[tuple[str, float]]] = {
    "standard": [("standard", 1.0)],
    "elites": [("elite", 1.0)],
    "solo": [("solo", 1.0)],
    "leader": [("standard", 0.5), ("minion", 0.5)],
}

#: The printed templates, which are keyed by **role** where `COMPOSITION`
#: is keyed by rank. #951.
#:
#: The book gives five and we had analogues for two: `solo` is Dragon's
#: Den and `leader` is Commander and Troops. The three here are the ones
#: with no analogue, and two of them are the ones that make a fight worth
#: positioning in -- a protected back rank, or movement control paired
#: with mobile attackers. Fielding five creatures of one role gives the
#: policy nothing to do.
#:
#: Each slot is `(rank, share, roles)`; an empty `roles` takes anything.
#: **A role filter that empties the pool is dropped rather than obeyed**,
#: which is this component's own recorded caution: 253 of 384 minions
#: carry `role = 'minion'` rather than a tactical role, so filtering on
#: role can empty a whole rank.
TEMPLATES: dict[str, list[tuple[str, float, tuple[str, ...]]]] = {
    # *"pick a brute or soldier monster and use two or three of them.
    # Pick one or two monsters of other roles to round out."*
    "double line": [
        ("standard", 0.6, ("brute", "soldier")),
        ("standard", 0.4, ("artillery", "controller")),
    ],
    "battlefield control": [
        ("standard", 0.25, ("controller",)),
        ("standard", 0.75, ("skirmisher",)),
    ],
    "wolf pack": [
        ("standard", 1.0, ("skirmisher",)),
    ],
}

#: How far either way a fight may reach for a monster. Camille's call.
#:
#: **A symmetric narrowing of an asymmetric printed window, chosen
#: deliberately** -- the second sentence here used to say it *was* "what the
#: printed encounter-building rules allow", and that is not true. Measured
#: against the page, monster levels relative to the party are:
#:
#: | encounter | printed window |
#: |---|---|
#: | easy | -4 .. 0 |
#: | standard | **-3 .. +4** |
#: | hard | -3 .. **+7** |
#:
#: So 3 is right on the low side, one short above for a standard fight and
#: four short for a hard one -- and the book asks for a hard encounter once
#: per character level. Chapter 10's own 50-card encounter deck puts 5 cards
#: at +4 or +5, so 26% of it is outside this band.
#:
#: Left at 3 on purpose. Two things to know before changing it: the page
#: attaches a role caveat to the top of the range -- *"be careful of using
#: high-level soldiers and brutes"*, because a soldier five levels up is
#: very hard to hit and a brute does too much damage -- so a wider band is
#: not uniform across roles, and `cast_list._facts` already reads `role` if
#: that is wanted. (Quoted short on purpose: the full sentence carries a
#: contraction that `leaks.py` matches against part of a monster ability
#: name, which is the #494 partial-match noise.)
#:
#: And #972's level adjustment would make this a preference rather than a
#: wall, which is probably the answer that needs no change to
#: the number at all. #966.
BAND = 3

#: The most creatures one rank's share may field. Minions are a quarter of a
#: standard, so half a budget buys eight of them at the party's level and more from
#: lower down the band; past about a dozen a fight is a bookkeeping exercise.
MOST = 12


def commonest(rows: list[int]) -> int:
    """The most common value in a column, which is the figure the page printed.

    **Here rather than in `xp.py` so there is one definition of the rule.**
    Two callers ask a level's `monster.xp` the same question -- `budget`,
    for what an encounter may cost, and `xp.standard`, for what overcoming
    one pays -- and a second copy is a second thing to keep in step. `xp.py`
    already imports from this module, so this is the direction that needs no
    new edge and no function-local import. #1014.

    Not called `mode`: in this tree that word already means a movement mode
    (`c.lose_mode`) and a way of playing (arcade, day, story), and a third
    sense would read as one of those.

    Returns 0 for an empty column, which every caller treats as "nothing is
    written at this level" rather than as a figure.
    """
    if not rows:
        return 0
    return collections.Counter(rows).most_common(1)[0][0]


@lru_cache(maxsize=1)
def ceiling() -> int:
    """The highest level the database can actually field a standard monster at.

    **Asked of the database, never of `etl`'s constant.** `MAX_MONSTER_LEVEL`
    is the ETL's decision and `story` importing `etl` would break a contract
    `.importlinter` holds; `db.py` is below every component for exactly this.
    So this reads what is there, which is also the only thing a budget can
    honestly be spent on. #963.

    13 today, and a cliff rather than a thin tail: 218 rows at 13 and none
    at 14.
    """
    from combat_engine.db import game

    row = game().execute(
        "SELECT max(level) FROM monster WHERE minion = 0 AND xp > 0 "
        "AND (rank IS NULL OR rank = 'standard')"
    ).fetchone()
    return int(row[0]) if row and row[0] else 1


def budget(level: int, scale: float = 1.0) -> int:
    """The XP a standard encounter for this party is worth.

    **Clamped to `ceiling()`, and the clamp is reported by the caller.**
    `game.db` stops at level 13 by deliberate ETL decision, and above it
    this used to return **0** in silence -- so a module validated for a
    paragon party fielded nobody, with no exception anywhere, because
    `cast_list` guards its divisions with `max(aim, 1.0)`. An empty fight
    with no message gets diagnosed as a `cast_list` bug.

    The same call `opposition` makes one function down: *"a fight against
    nothing is not useful, so rather than refuse, this drops to whatever
    level has been written and reports which."*

    **Not computed from the printed curve above the cap**, though the
    printed table does run to level 40. A budget derived from it would name
    a figure `cast_list` cannot spend -- fielding a level-20 encounter needs
    level-20 *monsters*, not just the number they would be worth -- so the
    scene would still field nobody while now claiming a target, which is
    worse than a 0. The printed table is the answer for a quest or a
    challenge reward at a level with no monsters, not for an encounter.
    #963.

    One standard monster of the party's level per character, which is the printed
    rule. Read off the database rather than from a table here, so it cannot
    disagree with what the monsters are actually worth.

    **The commonest XP at the level, and that is a correctness fix rather
    than a tidy-up.** This was `LIMIT 1` with no `ORDER BY`, so the figure
    was whichever row the query plan happened to hand back. A verified
    no-op today -- the commonest value and the first row agree at **all 13
    levels** -- and one re-ordering away from not, because the strays are
    already in the table:

        level   commonest   a stray that is there
            1         100   one at    25   (a quarter)
            8         350   one at 1,750   (five times)
           13         800   one at 1,600   (twice)

    So the failure was never bounded at the 40% #1014's title names: a
    level-8 encounter could have been fielded five times over, in silence,
    with nothing to raise. `commonest` is shared with `xp.standard`, which
    asks the same column the same question for what overcoming a fight
    pays. #1014.

    `scale` multiplies it, which is what an adventuring day's difficulty curve
    is made of -- a soft opener and a hard finale around standard middles. It
    is a **multiple of the printed budget** and not a second notion of
    difficulty: at 1.0 this is unchanged, and `api.day.scales` is where the
    default curve lives, because the curve is arcade-mode policy and the
    printed rule is this. #666.
    """
    from combat_engine.db import game

    # **A *standard* monster's XP**, which the rank filter is for: taking the
    # first row with an XP at all picked up a solo at 2,500 and declared the
    # budget 10,000, which fielded 48 creatures on a 16x12 board.
    #
    # **The commonest figure at the level, not whichever row sorted first.**
    # This was `LIMIT 1` with no `ORDER BY`, so the answer was whatever the
    # query plan handed back -- and the strays that would have made that
    # wrong are in the table today. #1014.
    #
    # And the two guards above were guarding one failure, which a plant
    # showed by staying green. Measured across all 13 levels:
    #
    #                        with the filter   without it
    #     commonest                  same           same
    #     LIMIT 1, level 10           500          2,500
    #     LIMIT 1, level 13           800          4,000
    #
    # That 2,500 is the bug the paragraph above describes, so the rank
    # filter was never what stood between here and a 10,000 budget --
    # reading the column properly is. The filter **stays**, because it
    # states which monsters the printed rule is about and a rebuild can
    # move a distribution, but it is belt-and-braces now rather than the
    # guard. Said here because a plant that drops it is green, and the next
    # reader deserves to know that is expected rather than a hole.
    rows = [
        r[0] for r in game().execute(
            "SELECT xp FROM monster WHERE level = ? AND minion = 0 AND xp > 0 "
            "AND (rank IS NULL OR rank = 'standard')",
            (min(max(level, 1), ceiling()),),
        )
    ]
    # **Rounded, not truncated.** `int()` on 0.75 of a 4x100 budget gives 300
    # either way, but on an odd standard XP a truncation loses a creature's
    # worth at the bottom of the band -- and `opposition` skips a candidate
    # that would break the ceiling, so a budget one point short is a monster
    # fewer rather than a rounding nicety.
    return round(commonest(rows) * SIDE * scale)


def opposition(
    level: int, draw: Random | None = None, paradigm: str | None = None,
    scale: float = 1.0,
) -> tuple[list[str], int, str]:
    """Monsters to field, and the level they came from.

    Falls back down the levels while content is thin: a fight against nothing is
    not useful, so rather than refuse, this drops to whatever level has been
    written and reports which. The caller decides whether to mention it.

    **`draw` is what makes two seeds fight different monsters, and without it
    they did not.** `loader.pick`'s default truncates to the first 20 by ref and
    `field_encounter` then took `pool[i % len(pool)]`, so *every* fight at a
    level faced the same four creatures however the seed fell -- at level 10,
    `m112`, `m2931`, `m2914` and `m221`, out of 41 written. Twenty-four scorecard
    "fights" were twenty-four rolls of the dice against one fixed encounter, and
    three agents reading three "different" logs all reported the same elite
    because it was in all three.

    So the whole usable set goes in and the seed picks from it. `mixed` still
    interleaves by role afterwards, because a mixed encounter is a better test
    than four brutes.
    """
    for candidate in range(min(max(level, 1), 13), 0, -1):
        want = paradigm or (draw.choice(PARADIGMS) if draw else "standard")
        fielded = _compose(candidate, want, draw, scale)
        # **Falls back to `standard` rather than to nothing.** A level with no
        # usable solo is the ordinary case -- there are two at level 10 and two at
        # level 5 -- and refusing the fight would make the paradigm a coin that
        # sometimes returns an empty board.
        if not fielded and want != "standard":
            want = "standard"
            fielded = _compose(candidate, want, draw, scale)
        if fielded:
            return fielded, candidate, want
    return [], level, "standard"


def _role_of(ref: str) -> str:
    """A creature's tactical role, lowercased. `""` when it has none."""
    from combat_engine.db import game

    row = game().execute(
        "SELECT role FROM monster WHERE ref = ?", (ref,)).fetchone()
    return (row[0] or "").strip().lower() if row else ""


def _compose(level: int, paradigm: str, draw: Random | None,
             scale: float = 1.0) -> list[str]:
    """The refs for one paradigm, filled to the XP budget. `[]` if unbuildable.

    **Filled by XP rather than counted**, which is what reaching three levels
    either way forces: a level-7 standard is not worth a level-10 one, so "four
    creatures" stopped being a budget the moment the band opened. An elite is two
    standards and a solo five by the printed maths, and this reads the real figure
    off each row rather than assuming it.

    **Fits to the budget rather than filling past it.** Taking each creature in
    turn until the total was reached overshot every time -- a leader-and-minions
    came out at 122-129% and two elites drawn from the top of the band at 130% --
    because the last creature taken is the one that breaks the ceiling. A
    candidate is skipped when it would, unless nothing has been taken yet.

    **Nearest the party's level first.** The band exists so a fight has a choice,
    not so a level-5 party meets a level-8 solo; sorting by distance keeps the
    band as variety rather than as difficulty.
    """
    from combat_engine.db import game

    db = game()
    total = budget(level, scale)
    if not total:
        return []
    out: list[str] = []
    # **A printed template is role-keyed; our own paradigms are not.** Both
    # are read as `(rank, share, roles)` here so the fill below is one
    # loop rather than two. #951.
    slots: list[tuple[str, float, tuple[str, ...]]] = (
        TEMPLATES[paradigm] if paradigm in TEMPLATES
        else [(rank, share, ())
              for rank, share in COMPOSITION.get(
                  paradigm, COMPOSITION["standard"])]
    )
    for rank, share, roles in slots:
        # **A solo is the encounter, so it does not get the band.** Its whole
        # point is one creature matched to the party, and three levels of slack
        # on a creature worth five standards is the difference between a fight
        # and a formality in either direction.
        reach = 1 if rank == "solo" else BAND
        pool = loader.pick(
            level, limit=0, band=reach,
            rank=None if rank == "minion" else rank, minion=rank == "minion",
        )
        if not pool:
            return []
        # **A role filter that empties the pool is dropped.** This
        # component's own recorded caution: 253 of 384 minions carry
        # `role = 'minion'` rather than a tactical role, so filtering can
        # empty a whole rank -- and a template that fields nobody is
        # worse than one that fields the wrong shape.
        if roles:
            wanted = [r for r in pool if _role_of(r) in roles]
            pool = wanted or pool
        costs: dict[str, float] = {}
        depth: dict[str, int] = {}
        for ref in pool:
            row = db.execute(
                "SELECT xp, level FROM monster WHERE ref = ?", (ref,)).fetchone()
            if row and (row[0] or 0) > 0:
                costs[ref] = float(row[0])
                depth[ref] = abs(int(row[1] or level) - level)
        pool = [r for r in pool if r in costs]
        if not pool:
            return []
        want = total * share
        # **Within a tolerance of the budget first, then by level.** Sorting on
        # level distance alone put a 156%-of-budget solo in front of a 93% one at
        # level 5, because the nearest-level solo written happens to be an
        # expensive one -- and a solo is taken unconditionally, being one creature.
        # Measured consequence: every one of the seven worst level-5 boards for
        # party casualties was a solo, 10 to 14 drops against 6 for the next
        # paradigm, in fights of three to seven rounds. Not a grind -- too hard.
        #
        # So candidates that fit are preferred, and the level sort then breaks ties
        # among them. The shuffle survives both sorts for equal keys, which is what
        # keeps two seeds from always meeting the same creature.
        if draw is not None:
            pool = draw.sample(pool, len(pool))
        # **Sorted after `mixed`, not before.** `mixed` interleaves by role and so
        # re-orders whatever it is given -- sorting first and mixing after threw the
        # fit away entirely, which is why a 156% solo kept winning. A stable sort on
        # top keeps the role interleave as the tie-break.
        # **Closest to the share, not merely under it.** A tolerance alone still let
        # a 1,000 XP solo win an 800 XP budget when a 750 one was written, because
        # both were inside it. Ordering by distance from the share picks the one that
        # actually fits, and costs no variety where it matters: every standard at a
        # level is worth the same, so the key ties and `mixed`'s role interleave
        # breaks it. Only the ranks with varied prices -- elites and solos -- are
        # narrowed, which is exactly where precision is wanted, a solo being the
        # whole encounter.
        # **One wide bucket, not a ranking.** Anything from 80% to 130% of the share
        # is "fits", and the shuffle decides inside it; only what misses the band is
        # pushed to the back.
        #
        # Ordering by distance from the share instead was tighter on budget and
        # measurably worse to play: it picked the single best-fitting creature every
        # time, so all seven level-5 solo seeds met the same level-4 lurker with 208
        # hit points, fights went from 3-7 rounds to 6-12, and party casualties rose
        # from 120 to 165. Tuning one aggregate narrowed the sample until one bad
        # matchup was the whole measurement, which is the fault the paradigms exist
        # to prevent.
        # **What one creature of this rank should cost, not what the whole share
        # should.** `want` is the group's budget; a fit test applied per candidate has to
        # be centred on a single slot or it only ever admits creatures big enough to
        # swallow the lot. `budget` is `SIDE` standards, so one standard is `total / SIDE`
        # and the rest follows from `WORTH`. #323.
        aim = max((total / SIDE) * WORTH.get(rank, 1.0), 1.0)

        def band(ref: str, c: dict[str, float] = costs, a: float = aim) -> int:
            return 0 if 0.8 * a <= c[ref] <= 1.3 * a else 1

        # **`mixed` is for a group, so a solo does not get it.** It interleaves by
        # role, which means the first creature it yields is always from the first
        # role in `ROLE_ORDER` that has a member -- harmless when four are being
        # taken and a fixed preference when one is. All seven solo seeds met the same
        # creature for that reason, with the shuffle unable to reach past it.
        ordered = sorted(pool, key=lambda r: depth[r])
        if rank != "solo":
            ordered = mixed(ordered)
        pool = sorted(ordered, key=band)
        spent = 0.0
        taken = 0
        for i in range(MOST * len(pool)):
            ref = pool[i % len(pool)]
            cost = costs[ref]
            if taken and spent + cost > want * 1.1:
                continue
            out.append(ref)
            spent += cost
            taken += 1
            if rank == "solo" or spent >= want * 0.9 or taken >= MOST:
                break
    return out

def number_repeats(world: World) -> None:
    """Number the repeats, so two of the same monster are tellable apart."""
    seen: dict[str, int] = {}
    for _eid, ident in world.each(Ident):
        seen[ident.ref] = seen.get(ident.ref, 0) + 1
        if seen[ident.ref] > 1 or ident.ref.startswith("m"):
            ident.tag = str(seen[ident.ref])


@dataclass(frozen=True)
class Shape:
    """How big the room is, and what shape. #974.

    Every board was one of two hard-coded rectangles -- 16x12 for a fight
    and 12x8 for a borrowed board -- so a corridor, a cave mouth, a great
    hall and a tavern were all the same floor with the same two starting
    bands at the ends.

    `kind` is `rectangle`, `octagon` or `irregular`. **An octagon needs
    nothing new**: a cut corner is blocking squares, which is the same
    mechanism `terrain.dress` already uses for pillars.
    """

    width: int
    height: int
    kind: str = "rectangle"

    @property
    def area(self) -> int:
        return self.width * self.height


#: The printed d20 table of chamber sizes, in the order it prints them.
#:
#: *"Although small rooms are possible, larger areas work better for combat
#: since they allow more movement choices and varied terrain."*
#:
#: **Nine of the ten are smaller than today's 16x12** -- the board in use is
#: at the large end of the printed range, and the two 10x16 entries are the
#: only ones that match it in area. Recorded rather than drawn from: a
#: seeded draw over these would move every arcade board, which owes
#: `winrate` both ways and a fixture re-record.
CHAMBERS = (
    Shape(8, 8), Shape(10, 10),
    Shape(6, 8), Shape(8, 10), Shape(10, 16),
    Shape(8, 8, "octagon"), Shape(8, 12, "octagon"), Shape(12, 12, "octagon"),
    Shape(8, 10, "irregular"), Shape(10, 16, "irregular"),
)

#: What a fight is built on when nobody says otherwise. Unchanged, which is
#: what keeps every fixture still.
FLOOR = Shape(16, 12)


def wall_at(shape: Shape) -> int:
    """The column a divided room's wall stands in. #2056."""
    return shape.width // 2 - 1


#: The kinds with a wall across them. A `gated` one has a single way through,
#: in the middle, for `bars.py` to stand in. #2053.
WALLED = ("divided", "gated")

#: How wide each way through a divided room's wall is, in squares.
WAY = 3


def ways_through(shape: Shape) -> list[list[tuple[int, int]]]:
    """The gaps in a divided room's wall, and none in any other room. #2056.

    **`WAY` squares each**, because a creature three squares across does not
    fit through less and a foe that starts cut off is not in the fight. Two
    of them, and a third in a room tall enough to leave wall between.
    """
    if shape.kind not in WALLED:
        return []
    x, high = wall_at(shape), shape.height
    if shape.kind == "gated":
        top = (high - WAY) // 2
        return [[(x, y) for y in range(top, top + WAY)]]
    tops = [1, high - WAY - 1]
    if high >= 16:
        tops.insert(1, high // 2 - 1)
    return [[(x, y) for y in range(top, top + WAY)] for top in tops]


def corners_of(shape: Shape) -> set[tuple[int, int]]:
    """The blocking squares that make a room this shape.

    A rectangle has none. An **octagon** loses a triangle from each corner,
    a quarter of the shorter side deep, which is what a cut corner is on a
    square grid. An **irregular** chamber loses one corner only -- enough
    to make the floor asymmetric, which is the point of it, without
    inventing a cave system.
    """
    if shape.kind == "rectangle":
        return set()
    if shape.kind in WALLED:
        x = wall_at(shape)
        ways = {sq for way in ways_through(shape) for sq in way}
        return {(x, y) for y in range(shape.height)} - ways
    cut = max(1, min(shape.width, shape.height) // 4)
    blocked: set[tuple[int, int]] = set()
    which = (
        ((0, 0), (1, 0), (0, 1), (1, 1)) if shape.kind == "octagon"
        else ((0, 0),)
    )
    for right, down in which:
        for x in range(cut):
            for y in range(cut - x):
                square = (
                    (shape.width - 1 - x) if right else x,
                    (shape.height - 1 - y) if down else y,
                )
                blocked.add(square)
    return blocked


def pillars_of(
    shape: Shape, many: int, seed: int, across: int = 1,
) -> list[tuple[int, int]]:
    """Where a page's own pillars, trees or stones stand. #2057.

    Clear of both starting bands, and far enough apart, and from any wall
    inside the room, that somebody `across` squares wide walks between them.
    Fewer than `many` when the room is too small for that. From its own
    stream, so nothing else about the board moves.
    """
    gap = max(2, across) + 1
    solid = corners_of(shape)
    # `field_encounter` clears the ground beside a dividing wall.
    clear = set() if shape.kind not in WALLED else {
        x for x in range(shape.width) if abs(x - wall_at(shape)) <= 3}
    free = [(x, y) for x in range(4, shape.width - 4)
            for y in range(shape.height) if x not in clear]
    Random(f"{seed}:pillars").shuffle(free)
    out: list[tuple[int, int]] = []
    for sq in free:
        if len(out) == many:
            break
        if all(max(abs(sq[0] - x), abs(sq[1] - y)) >= gap
               for x, y in (*solid, *out)):
            out.append(sq)
    return out


def bands_of(shape: Shape) -> tuple[tuple[int, int], tuple[int, int]]:
    """Where each side starts on a board of this shape.

    **Reproduces `PARTY_AT` and `ENEMY_AT` exactly at 16x12**, which is what
    lets the shape be a parameter without moving a single fixture: the
    party's column is a fixed indent and the opposition's is four in from
    the far wall, which on the standard floor is 2 and 12.

    The `max` is what keeps a 6-wide chamber playable -- four in from the
    right of six is the party's own column, and both sides starting in one
    square is not a fight.
    """
    party_x = min(2, max(0, shape.width - 2))
    enemy_x = max(party_x + 3, shape.width - 4)
    enemy_x = min(enemy_x, shape.width - 1)
    row = max(0, shape.height // 4)
    return (party_x, row), (enemy_x, row)


def line_up(
    start: tuple[int, int], count: int, shape: Shape, *, inward: int,
    taken: set[tuple[int, int]] | None = None,
) -> list[tuple[int, int]]:
    """Where `count` creatures stand, starting from a band. #974.

    **Byte-identical to the old hard-coded layout on a 16x12 floor**,
    which is the whole point: five to a column from row 3, stepping two
    columns inward when one fills. On the standard board that is exactly
    the `(i // 5)` and `(i % 5)` the opposition's loop used to spell out,
    and the party's four fit one column either way.

    What it adds is a board that is **not** 16x12. Ten creatures laid out
    five-to-a-column walk off the bottom of an 8-tall chamber and off the
    left of a 6-wide one, which is what the printed table is full of --
    nine of its ten chambers are smaller than the floor in use.

    Blocked squares are skipped, so an octagon's cut corners cannot be
    stood on, and so are any in `taken`.

    **`taken` is what stops the two sides standing on each other.** The
    bands are far apart on a 16x12 floor and overlap on a small one: ten
    creatures laid out from a 10x10 chamber's own band reach back into
    the party's column, and `grid.place` refuses to overwrite -- so the
    second creature would be `Position`-present and index-absent, which is
    the failure `dress` already warns about for pillars.
    """
    per_column = max(1, 1 + (shape.height - 1 - start[1]) // SPACING)
    blocked = corners_of(shape) | set(taken or ())
    out: list[tuple[int, int]] = []
    slot = 0
    # Bounded: `count` squares are wanted and each turn of the loop either
    # takes one or steps past a blocked square, so the ceiling is the
    # board.
    while len(out) < count and slot < shape.width * shape.height:
        column, row = divmod(slot, per_column)
        slot += 1
        square = (start[0] + column * 2 * inward, start[1] + row * SPACING)
        if not (0 <= square[0] < shape.width
                and 0 <= square[1] < shape.height):
            continue
        if square in blocked:
            continue
        out.append(square)
    # **When the band cannot hold them all**, which only happens on a
    # chamber smaller than the floor: ten creatures at two-square spacing
    # want nine squares on an 8x8 and the band offers fewer. The rest take
    # any free square, walking in from their own side, rather than being
    # stacked on one spot -- the old code's fallback put every leftover on
    # the band square itself.
    if len(out) < count:
        taken = set(out)
        columns = (range(shape.width) if inward > 0
                   else range(shape.width - 1, -1, -1))
        for x in columns:
            for y in range(shape.height):
                if len(out) >= count:
                    break
                square = (x, y)
                if square in taken or square in blocked:
                    continue
                taken.add(square)
                out.append(square)
    return out


def arrival_squares(
    world: World, how_many: int, *, party: bool = False,
) -> list[tuple[int, int]]:
    """Free squares in the opposition's band for creatures walking on. #962.

    **The module's own guard is a check rather than a new facility**: it
    only lets reinforcements emerge where there is room for them, and
    `Grid.place` already refuses to overwrite an occupant -- so this asks
    the index which squares are free and hands back as many as it found,
    which may be fewer than asked for.

    Searched outward from the column `field_encounter` opens that side on,
    so a wave lands where its own kin are standing rather than among the
    creatures it came to fight. That is **not** DMG2's *"come up behind the characters"*: this
    board has no behind, and inventing one would be a placement feature
    rather than an arrival one.
    """
    grid = world.grid
    # **Either band, read off the board rather than off a constant.**
    # `PARTY_AT` and `ENEMY_AT` are the standard floor's columns; on any
    # other chamber shape they are the wrong squares or off the map
    # entirely, so the bands come from the grid's own size. #974.
    here, there = bands_of(Shape(grid.width, grid.height))
    start = here if party else there
    inward = 1 if party else -1
    free: list[tuple[int, int]] = []
    for back in range(0, 6):
        for step in range(0, 12):
            square = (start[0] + back * inward, start[1] + step)
            if not grid.inside(square):
                continue
            if grid.occupant(square) is not None:
                continue
            free.append(square)
            if len(free) >= how_many:
                return free
    return free


def over_the_wall(world: World, how_many: int) -> list[tuple[int, int]]:
    """Free squares at the foot of a `gated` room's wall, on the party's side."""
    grid = world.grid
    wall = wall_at(Shape(grid.width, grid.height))
    middle = grid.height // 2
    return [(x, y) for x in range(wall - 1, wall - 4, -1)
            for y in sorted(range(grid.height), key=lambda y: -abs(y - middle))
            if grid.passable((x, y)) and grid.occupant((x, y)) is None][:how_many]


def race_and_class(asked: str) -> tuple[str, str]:
    """`"r5 fighter"` or `"fighter"`: the race's ref, or `""` for one to be dealt, and
    the class. A name a player typed is made a ref before it gets here. #2175."""
    *race, key = asked.lower().split() or [""]
    if len(race) > 1 or not chargen.RACES.keys() >= set(race):
        raise ValueError(f"{asked.strip()!r} is not a class, or a race and a class")
    return "".join(race), key


def field_encounter(
    seed: int,
    level: int = 1,
    *,
    scaling: str = "full",
    math: str = "printed",
    pcs: list[str] | None = None,
    enemies: list[str] | None = None,
    feats: dict[str, list[str]] | None = None,
    powers: dict[str, list[str]] | None = None,
    party: Party | None = None,
    scale: float = 1.0,
    squares: list[tuple[int, int]] | None = None,
    traps: int | None = None,
    room: Shape | None = None,
    solid: list[tuple[int, int]] | None = None,
    paradigm: str | None = None,
    floor: Callable[[World], None] | None = None,
) -> Fielded:
    """Build a board and put both sides on it.

    `feats` pins what each class has taken, by class name, and exists for
    `replay.py`: a character's feats are otherwise dealt from the pool of
    *declared* ones, so every content wave changed the party and every fixture
    diverged. Pinning them makes a fixture a test of the engine rather than of
    the corpus's size.

    `powers` is the same pin one step over, and the argument above applies to
    it word for word -- it was simply never built. A fixture's **hand** is
    also dealt from the pool of declared rows, so writing a clause into a
    power could change which powers a character was dealt, and from there the
    action menu and every choice after it. #783.

    It is the **pre-swap** hand, which is what `chargen.dealt_hand` returns:
    `power_swap` is not idempotent, so pinning the post-swap list and feeding
    it back through `spawn` would take a second card away.

    `enemies` names the opposition outright, for a caller that is not asking for
    a level-appropriate band.

    `scale` multiplies the XP budget the opposition is drawn to, and is ignored
    when `enemies` names them -- a caller that picked the monsters has already
    decided what the fight is worth. It is how an adventuring day gets a
    difficulty curve; see `api.day.scales`.

    `party` is a `Party` that has already fought. It replaces `pcs`, `level` and
    `feats` for the characters -- each sheet knows its own class, build, race and
    feats -- and its wear is laid on the board after `spawn`, not instead of it:
    a character is built fresh every time and then wounded back down to where it
    was. That is what makes this additive. #72.
    """
    # **The room, which nothing could state until now.** Defaults to the
    # floor every board has always been, so a caller that says nothing
    # gets exactly the board it got before -- which is what lets this be a
    # parameter without re-recording a fixture. #974.
    # **`room`, not `shape`**: a local named `shape` already means the
    # encounter *paradigm* further down this function, and two different
    # things under one name in one scope is how a reader loses the
    # thread.
    room = room or FLOOR
    world = World(Grid(room.width, room.height), Rng(seed), Bus())
    # A cut corner is blocking squares, the same mechanism `dress` uses
    # for a pillar. Laid before anybody is spawned so the starting bands
    # cannot land on one.
    world.grid.blocking |= corners_of(room)
    party_at, enemy_at = bands_of(room)
    world.scaling = PRESETS.get(scaling, PRESETS["full"])
    # `"printed"` is the engine's own default (`AS_PRINTED`), so the caller that
    # never set this keeps what it had.
    world.monster_math = MATHS.get(math, MATHS["printed"])

    # Something to take cover behind and something to wade through. Without it
    # cover, concealment, hiding and difficult terrain are all modelled and none
    # of them ever comes up.
    #
    # **`level=` matters**: `dress` takes it to decide what a trap on this board
    # is worth, and one of the two copies this replaces did not pass it.
    if floor is not None:
        floor(world)        # the page's own map, and nothing drawn at random. #2297
    else:
        terrain.dress(world, seed, level=level, traps=traps, solid=solid)
    if room.kind in WALLED:
        # No pillar near the wall, or a big creature can't get to a way through.
        wall = corners_of(room)
        world.grid.blocking -= {
            sq for sq in world.grid.blocking
            if sq not in wall and abs(sq[0] - wall_at(room)) <= 3}

    clamped: list[str] = []
    stood: list[tuple[str, int]] = []
    from combat_engine.engine.movement import make_room
    if party is not None:
        # **`squares` or the column this has always used.** The default
        # keeps every replay fixture still: a fight starts from these
        # squares, so a one-square drift re-records all eight. #994.
        standing = squares or line_up(
            party_at, len(party.sheets), room, inward=1)
        for i, sheet in enumerate(party.sheets):
            eid = chargen.spawn(
                world, sheet.character,
                standing[i] if i < len(standing)
                else (party_at[0], party_at[1] + i * SPACING),
            )
            stood.append((sheet.character.cls, eid))
            if (note := _wear(world, eid, sheet)):
                clamped.append(note)
    else:
        drawn_up = line_up(
            party_at, len(pcs or PARTY), room, inward=1)
        for i, name in enumerate(pcs or PARTY):
            race, key = race_and_class(name)
            stood.append((key, chargen.spawn(
                world,
                chargen.Character(
                    key, level, race=race,
                    powers=list((powers or {}).get(key, [])),
                    feats=list((feats or {}).get(key, [])),
                ),
                drawn_up[i] if i < len(drawn_up) else party_at,
            )))
    # A pillar can stand where the line-up put somebody. #1887.
    for who, eid in stood:
        if not make_room(world, eid):
            clamped.append(Line(
                f"{who} has no room on this board, so it starts on"
                " a square it cannot stand in", "note",
                f"There is no good place for the {who} to stand."))

    found_at = level
    shape = "named"
    if enemies:
        pool = list(enemies)
    else:
        # **Its own stream, not `world.rng`.** Drawing from the world's dice
        # would shift every roll after it, so a change to how monsters are
        # chosen would also change every attack in the fight and the two could
        # not be told apart.
        pool, found_at, shape = opposition(
            level, Random(seed), paradigm=paradigm, scale=scale)
    if not pool:
        return Fielded(world=world, enemies=[], found_at=found_at,
                       paradigm=shape, clamped=clamped)

    # **The paradigm decides how many, so this no longer takes `SIDE` of them.**
    # A solo is one creature and a leader-and-minions is ten, and taking four
    # either way was the bug that made every encounter the same shape.
    #
    # Wrapped into columns so ten minions do not run off a 12-row board.
    # **Told where the party is standing.** Otherwise the two line-ups
    # are computed independently and collide on any board small enough
    # for the bands to meet.
    from combat_engine.engine.components import Position

    standing_now = {
        spot.square
        for eid in list(world.entities)
        if (spot := world.get(eid, Position)) is not None
    }
    if room.kind in WALLED:
        # Their own side of the wall, however many of them there are.
        standing_now |= {(x, y) for x in range(wall_at(room) + 1)
                         for y in range(room.height)}
    facing = line_up(enemy_at, len(pool), room, inward=-1,
                     taken=standing_now)
    for i, ref in enumerate(pool):
        foe = loader.spawn(
            world, ref,
            facing[i] if i < len(facing) else enemy_at,
            team=Team.ENEMY,
        )
        # `line_up` hands out single squares, and a big creature fills more
        # than one. #1887.
        if not make_room(world, foe):
            clamped.append(Line(
                f"{ref} has no room on this board, so it starts on"
                " a square it cannot stand in", "note",
                "There is no good place for one of the other side to stand."))

    number_repeats(world)
    return Fielded(world=world, enemies=list(pool), found_at=found_at,
                   clamped=clamped,
                   paradigm=shape)
