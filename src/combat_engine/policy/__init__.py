"""Who decides. Monsters need one of these; characters may use one too.

A policy answers three different questions and it is worth keeping them
apart, because a learned policy will be good at the first long before it is
trusted with the third:

* `act` -- which of the legal actions to take on its turn;
* `decide` -- a choice *inside* a power, like where a shift lands;
* `react` -- whether to spend an opportunity or immediate action.

Nothing here knows any rules. `actions.legal` produces the options and this
only ranks them, which means a policy cannot do something the interface would
not have offered.

**Making policies rather than writing them.** The engine is deterministic and
the event log is complete, so a fight is a labelled example: `features()`
turns a `(state, action)` pair into a flat dict of numbers, the policy
consumes weights over exactly those names, and `Memory` learns what a power
is worth by watching what it did rather than by being told. That is the whole
loop -- play fights, record features and outcomes, fit weights, play again --
and it needs nothing written per power, which is the point.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol

from combat_engine.engine.actions import Action, door_odds, legal, perform
from combat_engine.engine.components import Gear, Health, Side
from combat_engine.engine.dsl import get, keywords_of, leaves_an_opening, not_refused, provokes_for
from combat_engine.engine.events import DamageApplied, Event, OpportunityWindow, PowerUsed
from combat_engine.engine.grid import distance
from combat_engine.engine.query import (
    alive,
    can_answer,
    distance_between,
    enemies,
    free_swings,
    speed,
)
from combat_engine.engine.types import ActionType, Keyword, Team, Usage

if TYPE_CHECKING:
    from combat_engine.engine.ecs import World
    from combat_engine.engine.turns import Encounter


class Policy(Protocol):
    def act(
        self, world: World, encounter: Encounter, actor: int, options: list[Action]
    ) -> Action: ...

    def decide(
        self, world: World, actor: int, kind: str, options: list[Any], prompt: str
    ) -> Any: ...

    def react(
        self, world: World, encounter: Encounter, actor: int, window: Event
    ) -> Action | None: ...


# --------------------------------------------------------------------------
# What a policy sees
# --------------------------------------------------------------------------


def _is_down(world: World, eid: int) -> bool:
    """Is this creature already at or below 0 hit points? #328.

    One reader for the question three places now ask, rather than three
    spellings of `health.hp <= 0`. `#321` wrote the test inline for its
    two sums and `#328`'s ruling needs the same test on two more terms --
    a third copy is how the four drift apart.

    **Hit points, not a condition.** A dying creature's conditions are
    applied by the damage path and cleared by encounter teardown (#1076),
    so `hp <= 0` is the fact that holds at every moment a scorer runs.

    False for a creature with no `Health` at all, which is the safe
    direction: a scorer that treated an unreadable target as down would
    silently stop attacking it.
    """
    health = world.get(eid, Health)
    return health is not None and health.hp <= 0


def features(
    world: World, encounter: Encounter, actor: int, action: Action
) -> dict[str, float]:
    """A flat, named view of one candidate action.

    Every name here is stable and every value is a number, so the same dict
    feeds a hand-tuned weighting and a fitted one. Add a feature and both get
    it; nothing has to be re-declared per power.
    """
    f: dict[str, float] = defaultdict(float)
    f["is_power"] = float(action.kind == "power")
    f["is_move"] = float(action.kind == "move")
    f["is_stand"] = float(action.kind == "stand")
    f["is_second_wind"] = float(action.kind == "second_wind")
    # **Named because `drivers.kinds_named` is right to insist.** The
    # stabilise action landed in `actions.py` with nothing here
    # naming it, and that gate went red -- which is the reload
    # precedent two lines down repeating itself: an unnamed kind is
    # scored by `i_am_bloodied` and `nearest_enemy`, terms that have
    # nothing to do with it, so the choice comes out arbitrary rather
    # than absent.
    #
    # **Naming is all this does.** `doctrine.py` does not yet prefer
    # it, so the AI will not reliably reach for it -- preferring it is
    # a balance decision and Camille is explicit about waiting on the
    # AI portion until the engine and ETL work is done. What a dying
    # ally actually gets helped by today is `#1075`, the story-side
    # pass after the fight. #1074.
    f["is_stabilise"] = float(action.kind == "stabilise")
    # **The other two uses of First Aid, named on the day they were
    # added**, which is what `drivers.kinds_named` exists to force and what
    # seven earlier kinds each got wrong. The same caveat as `stabilise`
    # above applies and is the whole of what this does: `doctrine.py` does
    # not prefer either yet, so naming them only stops them being scored
    # entirely by terms that are about something else. PHB Deluxe p186.
    f["is_use_second_wind"] = float(action.kind == "use_second_wind")
    f["is_grant_save"] = float(action.kind == "grant_save")
    f["is_end"] = float(action.kind == "end")
    f["is_wield"] = float(action.kind == "wield")
    # Named for the reason the comment below gives, and it was earned the
    # hard way twice: the reload action landed with nothing here naming it,
    # so a crossbow rogue fired once and then **abandoned ranged attacks
    # for the rest of the fight** -- 0 `WeaponLoaded` and 0 ranged basic
    # attacks across a recorded fight that previously had them. The same
    # failure as `wield`, one commit apart. #675, #725.
    f["is_load"] = float(action.kind == "load")
    # Named, because an action kind the scorer does not name scores
    # **zero** -- which beats ending a turn and beats a move, and is how
    # a weapon swap became the AI's idle default twelve times a fight.
    # A run is a move that gives the enemy combat advantage, so it is
    # worth strictly less than walking the same way.
    f["is_run"] = float(action.kind == "run")
    # Named, like every other kind, because an unnamed one scores zero.
    f["is_action_point"] = float(action.kind == "action_point")
    # **Which extra action it buys, ranked explicitly.** The three grants all scored
    # a flat `is_action_point`, and the right one was bought on 48 of 48 occasions by
    # luck: `max(..., key=(score, str(a)))` takes the largest string and "standard"
    # sorts after "minor" and "move". Rename an `ActionType` value, or add a fourth
    # grant that sorts earlier, and it silently starts buying the worst one with
    # nothing to notice. A tie-break made intentional, not an evaluation of what the
    # action would do -- see #266 for why the evaluation is deliberately not here.
    f["ap_grant"] = ({"standard": 1.0, "move": 0.5, "minor": 0.25}.get(action.ref, 0.0)
                     if action.kind == "action_point" else 0.0)
    # Hunkering down. Worth something only when the standard has nothing better to
    # spend itself on, which `DoctrinePolicy.score` is where it decides -- see there.
    f["is_total_defence"] = float(action.kind == "total_defence")
    # **The most decisive play in the game, and nothing could choose it.**
    # `legal` offers a coup de grace now (#251); without a term here the policy
    # scores it at zero and never takes one, which is the same outcome as never
    # being offered it.
    f["is_coup_de_grace"] = float(action.kind == "coup_de_grace")
    f["is_hide"] = float(action.kind == "hide")
    f["is_delay"] = float(action.kind == "delay")
    # Named on the day the escape action arrived, for the reason every
    # comment here gives: an unnamed kind scores zero, which beats ending
    # a turn -- so the first grabbed creature would have spent every move
    # action of the fight struggling whether or not it was worth it.
    f["is_escape"] = float(action.kind == "escape")
    # **Named the day the teleport action arrived**, for the reason every
    # comment here gives and `drivers.kinds_named` enforces: an unnamed
    # kind scores **zero**, which beats ending a turn and beats a walk --
    # so a creature granted a teleport would have blinked somewhere
    # arbitrary in preference to doing anything useful.
    #
    # **Naming is all this does.** `doctrine.py` scores the destination
    # through the same movement terms a walk goes through, so a teleport
    # is preferred or not on where it lands rather than on being a
    # teleport. Preferring it as such is a balance decision and Camille is
    # explicit about deferring the AI portion. #1233.
    f["is_teleport"] = float(action.kind == "teleport")
    # **Three DECLARED ZEROS, which is a different thing from being
    # unnamed.** `#1065` tracks ten printed kinds with no term, and these
    # three are the ones that are honestly correct at nothing: picking a
    # lock is out of combat, stepping into a zone is already priced by the
    # geometry terms that move anybody, and crawling is a worse move with
    # no upside the scorer cannot already see.
    #
    # **It provably changes no number**, which is why it needs no
    # measurement and no decision: `doctrine.py:2092` scores
    # `self.weights.get(k, 0.0) * v`, so an absent weight and an explicit
    # `0.0` contribute identically. `"is_second_wind": 0.0` is the same
    # shape already in the table. What it buys is the record -- the kind
    # comes off `drivers.UNNAMED_KINDS_OWED`, so the owed list means "still
    # undecided" rather than "nobody has looked".
    #
    # The other seven stay owed. They are real tactics and want a value on
    # the ladder, which `policy/CLAUDE.md` is explicit is a balance
    # decision rather than a derivation -- and `mount`/`dismount` want one
    # answer **between them**, because a priced mount beside a zero
    # dismount means climbing on and never getting off.
    f["is_open_lock"] = float(action.kind == "open_lock")
    f["is_door"] = float(action.kind == "door")
    f["is_force_door"] = float(action.kind == "force_door")
    f["is_move_zone"] = float(action.kind == "move_zone")
    f["is_move_conjuration"] = float(action.kind == "move_conjuration")
    f["is_close_conjuration"] = float(action.kind == "close_conjuration")
    f["is_conjuration_attack"] = float(
        action.kind == "conjuration_attack")
    f["is_crawl"] = float(action.kind == "crawl")
    # **The board's own power is NOT scored**, and this is Camille's
    # `#1098` ruling applied to its sibling rather than a second decision.
    #
    # `#980`'s terrain powers got a term here with a weight of **0.0**,
    # declared because `kinds_named` is right that an unnamed kind becomes
    # the idle default. That is `#1098`'s **option B**, which Camille
    # declined in favour of C -- and `UNNAMED_KINDS_OWED`'s own note
    # already said why, before either issue: *"a declared 0.0 is worse
    # than owing it ... the table would claim a decision had been made"*.
    #
    # So `terrain` is on the owed list and has no term. Nothing about the
    # behaviour changes -- 0.0 and absent both lose to ending the turn by
    # the 0.001 `is_end` floor, which is `#1108`'s measurement -- and what
    # changes is that the table no longer claims to have priced it.
    #
    # `#1108` holds the measurement and stays open as the pricing debt,
    # to be paid with the other owed kinds once `#314` lands.
    # **The last six.** Every kind `actions.legal` can produce is named
    # here now, because an unnamed one scores zero -- which beats ending
    # a turn at -2 and beats a move that closes nothing -- and so becomes
    # the idle default rather than being ignored. `shift` was the
    # dangerous one: `closes_distance` is computed only for `move` and
    # `run`, so a shift was never aimed, and ties break on `str(action)`,
    # which picks the lexicographically largest square -- as likely away
    # from the enemy as toward it.
    f["is_shift"] = float(action.kind == "shift")
    f["is_charge"] = float(action.kind == "charge")
    f["is_sustain"] = float(action.kind == "sustain")
    # **Named on the day the kind was added**, which is what the comment
    # below asks for and what `drivers.kinds_named` caught the moment the
    # offer landed. Letting go of a grabbed enemy is free and almost always
    # wrong -- a grabber has paid an attack for the hold and the victim is
    # immobilised while it lasts -- so this exists to be *scored*, not to
    # be offered and then decided by `i_am_bloodied`. The cases where it is
    # right are narrow and real: a grabber that wants to walk away, and one
    # about to be dazed.
    f["is_release_grab"] = float(action.kind == "release_grab")
    f["is_drop"] = float(action.kind == "drop")
    f["is_item"] = float(action.kind == "item")
    f["is_instinctive"] = float(action.kind == "instinctive")
    f["is_command"] = float(action.kind == "command")
    # Named on the day it was added, rather than six weeks later when
    # somebody notices the AI kneeling to collect litter instead of
    # fighting. That is what an unnamed kind does.
    f["is_pick_up"] = float(action.kind == "pick_up")
    # **The seventh kind named after the fact, and it needed no gate of its
    # own because `legal` already is one.** #1016. `actions._searching`
    # offers this to every creature, and with no term here it scored
    # entirely on generic terms that have nothing to do with searching:
    # measured at **-0.900 against ending a turn at -0.899**, so it lost by
    # one thousandth, on a margin carried by `i_am_bloodied` and
    # `nearest_enemy`. A board where `i_am_bloodied` is 0 flips it.
    #
    # No situational predicate here, unlike `is_total_defence` -- the four
    # conditions in `_searching` are the judgement. It is offered only when
    # a trap is unsprung, unfound, prints a Perception DC and is in line of
    # effect, so there is no case where this is paid for searching bare
    # ground. And it costs a **minor**, so the "never let it cost a
    # standard" half of the question cannot arise.
    f["is_search"] = float(action.kind == "search")
    # **Disarming one is NOT scored, and that is Camille's call on `#1098`.**
    #
    # It was scored: a flat negative term with a larger situational one
    # paying for it when a foe stood near enough to be made to cross the
    # trap. Both figures were mine and I took that decision without
    # authority -- `#1065`, about 14 hours earlier, had already said
    # *"Defer until these can be scored dynamically."*
    #
    # **The numbers are deliberately not repeated here**, and
    # `drivers.weights_named` is why: it reds on any sentence under
    # `policy/` that puts a number beside a weight the tables do not hold,
    # because a sentence like that is what the next term gets sized
    # against. The first draft of this very comment quoted both and the
    # rule caught it on the wide sweep -- which is the rule working on the
    # commit that removed the weights it was written to protect. `#1098`
    # and `691201e5` hold the figures, where they cannot be mistaken for
    # live ones.
    #
    # Asked, and given option C of three:
    #
    # > *"C. Revert them and add `disable` to the owed list, to be priced
    # > with the other seven once `#314` lands."*
    #
    # So `disable` is in `drivers.UNNAMED_KINDS_OWED` and carries no term.
    # **The consequence is stated rather than hidden: the AI never chooses
    # it** -- an unnamed kind is decided by `i_am_bloodied` and
    # `nearest_enemy` and then loses to ending the turn by the 0.001
    # `is_end` floor, measured at -0.100 against -0.099. A human can still
    # take the action, because `render.legal_for` passes every kind
    # through.
    #
    # That is the same state `stabilise` is in, and option B -- weights of
    # zero -- would have *looked* identical while claiming a decision had
    # been made. Owing a number and declaring it 0.0 are different things,
    # and the owed list is what keeps them apart.
    if action.kind == "pick_up":
        # Worth doing only when it is *your* weapon on the floor, which
        # is the situation it exists for -- a creature that has just been
        # disarmed. Otherwise it is a minor spent on clutter.
        gear = world.get(actor, Gear)
        f["pick_up_disarmed"] = float(gear is not None and not gear.held)
    if action.kind == "wield":
        # **Drawing the right weapon was unreachable.** `actions._wielding`
        # offers the minor and `actions` can execute it, but nothing here
        # named the kind, so a wield scored as an unrecognised action and
        # was never once taken in any fight. `Gear.__post_init__` grips
        # `weapons[0]`, so a ranger held a sword and a rogue a dagger
        # because those are typed first -- and `Power.can_branch` then
        # refused every ranged weapon row they knew, for the whole fight.
        #
        # Worth a minor only when it buys reach the creature does not
        # have: swapping while the enemy is already adjacent is a wasted
        # action, and swapping to a bow with nobody in bowshot is worse.
        f["wield_reaches"] = float(_reaches_further(world, actor, action))
    if action.kind == "load":
        # Worth a minor only when it buys back a shot. Reloading with
        # nobody in range is the same wasted action as drawing a bow into
        # an empty field, which is what `wield_reaches` is about.
        f["load_buys_a_shot"] = float(_reload_buys_a_shot(world, actor, action))
    f["targets"] = float(len(action.targets))
    # **What the augment cost.** Every other feature here measures what an
    # action buys; this is the only one that measures what it spends, and
    # without it a psionic character augments everything it can afford on
    # the first at-will of the fight -- an augmented burst scores strictly
    # higher than the base swing it replaces, because catching more
    # enemies is all the scorer can see. Weighted against
    # `enemies_caught`, so a point has to buy about a target and a half
    # before it is worth spending, and a bigger die on one creature is
    # not.
    f["augment_cost"] = float(action.augment)
    # A clause substitution is its own option on the same row, so the
    # scorer sees two entries that differ in nothing it measures unless it
    # is told. **Zero weight is the honest starting point**: the printed
    # clause and the substituted one are both what some card says to do,
    # and nothing here knows which is better for this board. The feature
    # exists so the choice is visible to the scorer and can be weighted
    # from a scorecard run rather than being settled by menu order -- which
    # is what "weighable by a policy" has to mean to be worth anything.
    f["substituted"] = float(bool(action.variant))

    me = world.get(actor, Health)
    if me is not None:
        f["my_hp_fraction"] = me.hp / max(1, me.max_hp)
        f["i_am_bloodied"] = float(me.bloodied)
        f["my_surges"] = float(me.surges)

    p = get(action.ref) if action.ref else None
    if p is not None:
        f["usage_at_will"] = float(p.usage is Usage.AT_WILL)
        f["usage_encounter"] = float(p.usage is Usage.ENCOUNTER)
        f["usage_daily"] = float(p.usage is Usage.DAILY)
        f["costs_standard"] = float(p.action is ActionType.STANDARD)
        f["range"] = float(p.reach.size)
        f["declares_attack"] = float(p.attack is not None)
        # Using a ranged or area power with somebody in your face hands them
        # a free attack. Without this a wizard happily stands in melee and
        # fires across the room all fight.
        f["provokes_now"] = float(
            provokes_for(world, actor, p, action.branch, action.augment)
            and bool(beside := [e for e in enemies(world, actor)
                                if _adjacent(world, actor, e) and can_answer(world, e)])
            and bool(not_refused(world, actor, p.ref, beside))
        )
        # **Avoidably**, which is the distinction a flat penalty cannot draw.
        # A ranged attack from inside melee is sometimes the only play -- pinned,
        # or out of move -- and sometimes a wasted hit because a one-square shift
        # was free and would have removed the provocation entirely. Camille's
        # rule: for a ranged character, stepping out first should usually win.
        #
        # This is the interaction a linear model cannot hold on its own: the shift
        # is cheap and the attack is valuable, so the attack outbids the shift and
        # the saving never happens. Priced on the attack instead, where the choice
        # actually is.
        if f["provokes_now"]:
            f["provokes_avoidably"] = float(_could_step_out(world, encounter, actor))

        # **None means there is nothing to hit**, and such a row gets no
        # hit-chance feature at all rather than a phantom one. See
        # `Power.hit_chance`.
        #
        # **A creature already at or below 0 is not counted, which is
        # Camille's ruling on #328**, verbatim:
        #
        #   > *"Enemies using attacks should not take downed PCs into
        #   > their calculations at all."*
        #   > *"Entities should generally not attack downed entities
        #   > directly."*
        #
        # `#321` made the two "finish the wounded one" sums skip these and
        # left the pair that measures how *easy* a target is, which is the
        # pair that actually drove the behaviour: prone and unconscious
        # together drop a defence by 5 and hand over combat advantage, so
        # a dying character is 5 to 10 points easier to hit than anything
        # else on the board. `hit_chance` and `expected_hits` -- then
        # weighted 3.0 and 4.0, and **neither is in a weight table now**;
        # `hp_swing` reads the same facts in hit points -- correctly
        # reported that and were worth 7.0 between them at the time --
        # which is how an elite spent its full standard action in rounds
        # 12 **and** 13 on a body at -4 hp while two healthy characters
        # stood adjacent and one of them had it marked.
        #
        # Skipped rather than penalised, because a weight fighting a
        # correct measurement is a weight that loses whenever the
        # measurement gets more correct.
        #
        # The flat an action earns for being an attack goes too, when nobody else is
        # hit: `doctrine.only_the_fallen`. #2205.
        from .threat import chance

        arm = (action.weapon, action.branch) if action.weapon or action.branch else None
        chances = [c for t in action.targets
                   if not _is_down(world, t)
                   and (c := chance(world, actor, t, p, arm)) is not None]
        if chances:
            f["hit_chance"] = sum(chances) / len(chances)
            f["expected_hits"] = sum(chances)
        if action.kind == "command" and action.subject is not None:
            # **Whose roll it is.** Every feature above measures the action
            # from `actor`, and a command is the one kind whose attack is
            # rolled by somebody else -- the beast's bonus off its own block,
            # not its ranger's. Scored as the owner's it reported the wrong
            # creature's chance to hit, and the owner's is usually the better
            # one, so the policy would have over-valued every command.
            theirs = [c for t in action.targets
                      if (c := chance(world, action.subject, t, p)) is not None]
            if theirs:
                f["hit_chance"] = sum(theirs) / len(theirs)
                f["expected_hits"] = sum(theirs)

    hurt = 0.0
    nearly = 0.0
    friendly = 0.0
    friends_hurt = 0.0
    friends_nearly = 0.0
    # **Counted apart from `allies_caught`, because it is not a cost.** See
    # `allies_down_caught` below and `DoctrinePolicy.weigh`, which refuses
    # outright on it. #328.
    friends_down = 0.0
    mine = world.get(actor, Side)
    for t in action.targets:
        health = world.get(t, Health)
        if health is None:
            continue
        theirs = world.get(t, Side)
        # A burst says "each creature", and that includes your own side.
        # Counting them as targets is how the wizard came to be aiming a
        # close blast at the fighter and scoring it well.
        # Aiming at *yourself* does not catch an ally. Counting it as such
        # gave every `target=SELF` row a score of 6 - 7 = -1, so the policy
        # preferred almost anything to a class feature and the marks, the
        # channels and the strikers' riders were never used at all.
        ally = (t != actor and mine is not None and theirs is not None
                and mine.team is theirs.team)
        if ally:
            friendly += 1.0
            # Kept, but **separately and unweighted**. "How badly hurt is this
            # target" is exactly the right signal for a heal and exactly the wrong
            # one for a blast, and the first draft of this fix dropped both: a
            # fixture caught the party abandoning a two-charge heal on a wounded
            # ally for an inert debuff, because `target_damage_taken` had been
            # quietly paying for that heal. `weighed` folds these back in for a row
            # that benefits whom it names -- the same gate that clears
            # `allies_caught` -- so neither use has to borrow the other's number.
            friends_hurt += max(0.0, 1.0 - health.hp / max(1, health.max_hp))
            friends_nearly += float(health.bloodied)
            # **An ally already at or below 0 is the one case that is not a
            # trade.** Camille's ruling on `#328`, verbatim and the second
            # of three:
            #
            #   > *"Party members using burst attacks should NEVER risk
            #   > hitting a downed PC."*
            #
            # *Never*, so this is counted and then **refused** in
            # `DoctrinePolicy.weigh` rather than priced. `policy/CLAUDE.md`
            # records why a cost is the wrong shape however large: a term
            # built as a difference of baselines cannot express "avoid
            # this", and netting friendly fire into `best_from` was already
            # tried and made friendly fire *worse*.
            #
            # Separate from `allies_caught` and never folded into it: that
            # one is a real trade a controller may take, and merging the two
            # would make a refusal negotiable.
            if health.hp <= 0:
                friends_down += 1.0
            continue
        # **The two "finish the wounded one" sums ask about an *enemy*.** #321.
        # They were accumulated over every target, so a hurt ally in a blast paid
        # `targets_bloodied` 3.0 and `target_damage_taken` ~1.0 back against the
        # -7.0 it cost -- making the real deterrent about -2.7, and **shrinking it
        # the more wounded the ally was**, since `1 - hp/max_hp` keeps climbing as
        # hit points go negative. The ally a blast would actually kill was the
        # cheapest one to include. Measured: a wizard dropped its own healer, then
        # blasted an already-unconscious ally twice more, in a fight with one enemy
        # left. The actor itself is deliberately still counted -- that is existing
        # behaviour for a self-targeted row and a separate question.
        if health.hp <= 0:
            # Already out of the fight, so both sums would peak on it -- which is
            # how a monster came to spend an action point on a body it had just
            # dropped, and an encounter power on one at -2 hp, with four healthy
            # targets standing. `threat_removed` skips these for the same reason
            # (#316); the flat pair was left behind. An `Undying` one is still
            # worth finishing, and #318 prices that.
            continue
        hurt += max(0.0, 1.0 - health.hp / max(1, health.max_hp))
        nearly += float(health.bloodied)
    f["target_damage_taken"] = hurt
    f["targets_bloodied"] = nearly
    f["allies_caught"] = friendly
    # **Not weighted, deliberately.** A `-inf` entry in `WEIGHTS` would make
    # `0.0 * -inf` a `nan` on every action that catches nobody, which poisons
    # the whole table -- so the refusal reads this out of the dict in
    # `weigh` instead. #328.
    f["allies_down_caught"] = friends_down
    # Carried for `weighed`, not scored here: neither key is in `WEIGHTS`, and
    # `weigh` reads `weights.get(k, 0.0)`, so they are inert until folded in.
    f["allies_damage_taken"] = friends_hurt
    f["allies_bloodied"] = friends_nearly
    # **The caster is not an enemy it caught.** `friendly` skips `t == actor` above,
    # for the stated reason -- aiming at yourself does not clip an ally -- but only
    # that half was fixed, so the actor fell straight through into `enemies_caught`
    # and a `target=SELF` row was paid 2.0 for catching an enemy that was itself.
    #
    # Measured: a fighter's self-aura row scored `is_power 6.0 + enemies_caught 2.0`
    # and was re-cast twice a turn for seven consecutive rounds while its wizard died
    # four squares away. Nothing else on that turn could reach +8. See #231.
    on_self = 1.0 if actor in action.targets else 0.0
    f["enemies_caught"] = max(0.0, float(len(action.targets)) - friendly - on_self)

    # Swapping the stance you are already in for a different one. Legal,
    # and almost always pointless: a stance ends whatever you were in, so
    # two at-will minor stances scored the same and the fighter alternated
    # between them for the whole fight -- eighty-three swaps, and a
    # twelve-round win became a thirty-round stalemate. Nothing in the
    # policy knew what a stance was. Scored rather than forbidden, because
    # replacing a stance *is* sometimes right and a fitted policy should
    # be able to learn when.
    if action.kind == "power" and action.ref:
        declared = get(action.ref)
        if declared is not None and Keyword.STANCE in keywords_of(
                world, actor, declared):
            f["swaps_stance"] = float(world.effects.stance_of(actor) is not None)

    from .around import detours, opens_up
    from .doctrine import foes as standing

    foes = standing(world, actor)
    if foes:
        far = {e: detours(world, actor, e) for e in foes}
        here = _square(world, actor)
        f["nearest_enemy"] = float(min(
            distance_between(world, actor, e) + far[e].get(here, 0) for e in foes))
        f["enemies_left"] = float(len(foes))
    if action.kind in ("move", "run") and action.dest is not None and foes:
        after = min(distance(action.dest, _square(world, e))
                    + far[e].get(action.dest, 0) for e in foes)
        f["closes_distance"] = f.get("nearest_enemy", 0.0) - after

    if action.kind in _AT_DOORS and action.dest is not None and foes:
        door = world.grid.door_at(action.dest)
        if door is not None and door.shut:
            f["closes_distance"] = door_odds(world, actor, action) * opens_up(
                world, actor, _square(world, actor), foes, door)

    # **Movement provokes, and this could not see it.** `provokes_now` was
    # computed only inside the `power` branch, off `Power.provokes` -- so the
    # -5.0 weight existed, was documented, and never fired for the commonest way
    # a creature provokes: walking out of an enemy's reach. Measured over 24
    # fights, every one of the party's move-provocations had a shift available
    # and a shift does not provoke. See #258.
    if action.kind in _WALKS and action.dest is not None:
        f["provokes_now"] = float(
            _would_provoke(world, actor, action.dest, action.kind))
    # Stepping out of reach so the *next* action does not provoke. A shift is
    # free of provocation itself, so for a creature whose attacks would provoke
    # from where it stands, this is the move that pays for itself -- and nothing
    # here could express it, because the benefit lands on a later action.
    if action.kind in _SAFE_STEPS and action.dest is not None:
        f["leaves_melee"] = float(
            _in_reach(world, actor, _square(world, actor))
            and not _in_reach(world, actor, action.dest)
            and _attacks_would_provoke(world, actor)
        )
    return dict(f)


#: What gets a door out of the way.
_AT_DOORS = ("door", "force_door", "open_lock")


#: Movement that provokes. `movement._SAFE` is the complement and a shift is in
#: it, which is the whole reason stepping out first works.
_WALKS = ("move", "run", "charge")
_SAFE_STEPS = ("shift",)


def _could_step_out(world: World, encounter: Encounter, actor: int) -> bool:
    """Is there a shift this creature could still take that leaves melee?

    Asks the movement budget as well as the board: a creature that has spent its
    move action cannot fix its position, and penalising it for standing where it
    is would only make it decline to attack at all.
    """
    from combat_engine.engine.types import ActionType

    if not encounter.can_spend(actor, ActionType.MOVE):
        return False
    here = _square(world, actor)
    for dest in world.reachable_squares(actor, 1):
        if dest != here and not _in_reach(world, actor, dest):
            return True
    return False


def _reach_of(world: World, other: int) -> int:
    from combat_engine.engine.movement import _threat

    return _threat(world, other)


def _in_reach(world: World, actor: int, where) -> bool:  # noqa: ANN001
    """Is any living enemy able to reach `where`?"""
    from combat_engine.engine.grid import distance

    for foe in enemies(world, actor):
        if not alive(world, foe):
            continue
        if distance(where, _square(world, foe)) <= _reach_of(world, foe):
            return True
    return False


def _would_provoke(world: World, actor: int, dest, kind: str = "move") -> bool:  # noqa: ANN001
    """Would walking to `dest` leave an enemy's reach?

    The same question `movement.step` asks before opening the window: a creature
    provokes when it *was* in reach and is not once it arrives. Asked per enemy,
    because leaving one reach while staying in another still provokes from the
    one left.
    """
    from combat_engine.engine.grid import distance

    here = _square(world, actor)
    for foe in enemies(world, actor):
        if not alive(world, foe):
            continue
        reach = _reach_of(world, foe)
        there = _square(world, foe)
        if (distance(here, there) <= reach and distance(dest, there) > reach
                and free_swings(world, actor, [foe], "walk" if kind == "move" else kind)):
            return True
    return False


def _attacks_would_provoke(world: World, actor: int) -> bool:
    """Does this creature have an attack that provokes from where it stands?

    A ranged or area power used with somebody adjacent hands them a free swing,
    which is what makes stepping out first worth a move action. Read off the
    rows the creature actually knows rather than from a list of caster classes.

    **Not gated on a declared attack line.** That was the first version and it
    found nothing: `Power.provokes` is derived from the range line, and a row may
    provoke while declaring its attack in the body instead of the header -- which
    `Attack`'s own docstring sanctions for a bonus that depends on the situation.
    All 118 of one class's ranged rows report `attack is None` and `provokes`
    True, so requiring both matched none of them and the feature never fired. A
    ranged *utility* counts for the same reason: using it in melee provokes too.
    """
    from .threat import swings

    for ref in swings(world, actor):
        declared = get(ref)
        if (declared is not None and declared.provokes
                and leaves_an_opening(world, actor, declared)):
            return True
    return False



def _reload_buys_a_shot(world: World, actor: int, action: Action) -> bool:
    """Would reloading let the creature shoot something it currently cannot?

    Cheap on the same principle as `_reaches_further` below: the exact
    answer is a menu rebuild per candidate, and the nearest enemy against
    the weapon's range settles it. An empty crossbow with a foe in bowshot
    is worth a minor; one with the fight already over, or with every enemy
    in its face, is not.
    """
    from combat_engine.engine.components import Gear

    gear = world.get(actor, Gear)
    if gear is None or action.ref not in gear.unloaded:
        return False
    weapon = next((w for w in gear.held if w.ref == action.ref), None)
    if weapon is None or weapon.ranged is None:
        return False
    foes = [e for e in enemies(world, actor) if alive(world, e)]
    if not foes:
        return False
    return min(distance_between(world, actor, e) for e in foes) <= weapon.ranged[1]


def _reaches_further(world: World, actor: int, action: Action) -> bool:
    """Would drawing this weapon let the creature hit something it cannot?

    Cheap on purpose: the exact answer is "re-run `can_branch` for every
    known row against hypothetical gear", which is a menu rebuild per
    candidate. The nearest enemy and the weapon's reach settle it in
    practice -- a bow is worth drawing when the fight is at range, and a
    blade when it is not.
    """
    from combat_engine.engine.components import Gear

    gear = world.get(actor, Gear)
    if gear is None:
        return False
    drawing = next((w for w in gear.weapons if w.ref == action.ref), None)
    if drawing is None:
        return False
    foes = [e for e in enemies(world, actor) if alive(world, e)]
    if not foes:
        return False
    near = min(distance_between(world, actor, e) for e in foes)
    reach = drawing.ranged[1] if drawing.ranged else 1
    holding = max(
        (w.ranged[1] if w.ranged else 1) for w in gear.held
    ) if gear.held else 0
    # **Beyond walking, not merely beyond arm's length.** The first rule
    # here only asked whether the drawn weapon reached further, so a
    # rogue spent its round-one minor taking up a crossbow it could have
    # closed on -- and then held a crossbow all fight, with every melee
    # row refused, which for a rogue throws away the sneak attack that is
    # most of its damage. A weapon swap has to beat walking over there.
    return reach >= near > holding + speed(world, actor)

def _adjacent(world: World, a: int, b: int) -> bool:
    from combat_engine.engine.query import adjacent

    return adjacent(world, a, b)


def _allies_of(world: World, eid: int) -> list[int]:
    """Whose side the *target of a push* is on -- that is, the pusher's foes.

    A push is aimed at an enemy, so the creatures it should be driven away
    from are that enemy's own allies.
    """
    from combat_engine.engine.query import allies, enemies

    foes = enemies(world, eid)
    return allies(world, foes[0]) if foes else []


def _square(world: World, eid: int) -> tuple[int, int]:
    from combat_engine.engine.components import Position

    pos = world.get(eid, Position)
    return pos.square if pos else (0, 0)


# --------------------------------------------------------------------------
# Learning what a power is worth
# --------------------------------------------------------------------------


@dataclass
class Memory:
    """What powers have actually done, learned from logs.

    A body is code, so nothing can read how much damage a power deals without
    running it. This watches fights instead: every `DamageApplied` is credited
    to whichever power was in flight, and the running mean is what a scorer
    uses. Costs nothing per power and improves with every fight played.
    """

    damage: dict[str, float] = field(default_factory=dict)
    uses: dict[str, int] = field(default_factory=dict)

    def observe(self, log: list[Event]) -> None:
        current = ""
        pending: dict[str, int] = defaultdict(int)
        for ev in log:
            if isinstance(ev, PowerUsed):
                current = ev.power
                self.uses[current] = self.uses.get(current, 0) + 1
            elif isinstance(ev, DamageApplied) and current:
                pending[current] += ev.amount
        for ref, total in pending.items():
            n = max(1, self.uses.get(ref, 1))
            seen = self.damage.get(ref, 0.0)
            self.damage[ref] = seen + (total / n - seen) / n

    def worth(self, ref: str, default: float = 5.0) -> float:
        return self.damage.get(ref, default)


# --------------------------------------------------------------------------
# The default
# --------------------------------------------------------------------------

#: Hand-set weights over `features`. A fitted policy replaces this dict and
#: nothing else, which is the point of scoring through named features.

WEIGHTS: dict[str, float] = {
    # **Still here, and the measurement is why.** #314 wants this gone -- it was
    # 22.7% of all weighted magnitude, more than twice the measured term under it --
    # and deleting it cost: level-10 median rounds 7.0 -> 10.0, party drops 31 -> 71,
    # 12 turns passed with a standard still in hand and 14 melee creatures that
    # stopped out of reach.
    #
    # The reason is #326: a row that rolls its damage inside its body probes 0.0
    # **93% of the time**, so `hp_swing` cannot see most of what a creature owns, and
    # this flat 6.0 is what has been carrying those rows. Delete it first and they
    # stop being played at all. So #326 gates this, not the other way round.
    "is_power": 6.0,
    # A power point, priced a little above what one more enemy caught is
    # worth. Points refresh every encounter, so hoarding them to the end
    # of a fight wastes them and the number must not be so large that
    # nothing is ever augmented -- but an augment that buys one extra
    # target is a wash, and one that buys three is clearly right.
    "augment_cost": -3.0,
    # Ending the turn is mildly bad; moving is mildly bad too, so a move has
    # to earn itself through `closes_distance`. Make ending much worse than
    # moving and the creature shuffles every turn it cannot attack, which is
    # what the first version of these numbers did.
    # **The floor, and the whole shape of the table now rests on it.** Camille's
    # rule: ending the turn is what you do once everything else is worth nothing,
    # so it sits a hair above zero and anything achieving nothing loses to it.
    #
    # At -2.0 the failure mode was that an action kind the scorer did not name
    # scored 0 and *beat* passing, which `features` records happening six separate
    # times -- a weapon swap twelve times a fight, eighty-three stance swaps. At
    # +0.001 it inverts: an action whose value is unseen scores 0 and vanishes from
    # play, taking the rest of the turn with it. That is the strictly better of the
    # two failures because it is *visible* -- `scorecard.passed_holding_standard`
    # counts it, and reads 0 where breaking `is_end` on purpose took it to 2,825.
    #
    # Not 0.0: an inert action also scores 0, and a tie there would be broken by
    # `str(action)` rather than by preferring to pass.
    "is_end": 0.001,
    "is_move": -1.0,
    "is_stand": 3.0,
    # The same shape as standing up -- a move action spent to shed a
    # condition -- and priced a little under it because the check can
    # fail and standing cannot.
    "is_escape": 2.5,
    "is_second_wind": 0.0,
    # **Declared zeros, not omissions.** See `features` for the whole
    # argument: an absent weight and an explicit 0.0 score identically, so
    # these three move nothing and exist to say the decision was made.
    # Picking a lock is out of combat; a zone step is already priced by the
    # geometry terms; crawling is a worse move with no upside. #1065.
    "is_open_lock": 0.0,
    # Worth the steps they save, which `closes_distance` counts. #2300.
    "is_door": 0.0,
    "is_force_door": 0.0,
    "is_move_zone": 0.0,
    # **A conjuration step is the same decision as a zone step**, so it
    # takes the same declared zero and for the stated reason rather than a
    # second one: where the thing ends up is already priced by the
    # geometry terms. `#1396` added the action kind
    # (`engine.actions.move_conjuration`) and `drivers.kinds_named`
    # correctly refused to let it go unnamed.
    #
    # **Declared zero, not a judgement that it is worthless.** Whether a
    # conjuration's reposition should be priced *above* zero is a policy
    # question -- a sphere that moves to catch two more enemies is worth
    # something the geometry terms do not see until it attacks -- and that
    # is `#1098`'s territory rather than a decision to make in passing.
    # Zero keeps it offered and unpreferred, which is what the three above
    # do.
    "is_move_conjuration": 0.0,
    # **Zero for the reason the move above is zero, and NOT negative.**
    # `#1396`. Closing a conjuration is almost always worth nothing and
    # occasionally worth a great deal -- `m1003a2`'s portals are what its
    # own attacks are fired through, so putting one away denies a line of
    # fire the AI cannot see from here. A negative weight would make it
    # unreachable rather than unpreferred, and a positive one would have
    # the creature dismantle its own apparatus.
    #
    # Zero keeps it offered and unpreferred, which is the same call
    # `is_move_zone`, `is_move_companion` and `is_move_conjuration` all
    # carry. What it SHOULD be priced at is `#1098`'s territory.
    "is_close_conjuration": 0.0,
    # **A conjuration's attack is NOT a declared zero and the distinction
    # matters.** `#1396` added the kind (`engine.actions.conjuration_
    # attack`); it is an *attack*, so the terms that price an attack --
    # expected damage, whom it reaches, what it removes -- are the ones
    # that should decide it, exactly as they decide `command` for a
    # beast.
    #
    # `is_command` is the sibling to copy and it is **not** in this table
    # either: an action whose worth is its attack is scored by the attack
    # terms rather than by a flat word about its kind. So this term exists
    # only so `drivers.kinds_named` can see the kind is named, and
    # carrying a weight here would double-count it.
    #
    # **Level with `is_command`, and that is a copy rather than a
    # judgement.** The note on `is_command` records why 6.0 and not 4.0:
    # `hit_chance` and `expected_hits` are already computed from the
    # subject for an aimed-from-elsewhere kind, so the flat part says only
    # *"this spends an action to make one attack"* -- which is true of
    # both -- and the features decide which attack is the better one.
    # Pricing it lower double-counts the weaker swing and leaves the kind
    # strictly dominated, which is how `is_wield` came to be offered all
    # fight and taken never.
    #
    # So the same number for the same reason. `drivers.kinds_named` has a
    # second arm -- a named kind with no weight is the `is_load` failure --
    # and it refused the first draft of this, which left the term unpriced
    # on the argument that the attack terms would reach it. They do; the
    # flat part is a different claim.
    "is_conjuration_attack": 6.0,
    "is_crawl": 0.0,
    # **A terrain power is NOT a fourth declared zero**, and the three
    # above are the reason the distinction is worth a line. Those three
    # are a *decision* -- picking a lock is out of combat, a zone step is
    # already priced by the geometry terms, crawling is a worse move with
    # no upside -- so 0.0 says what it means: worth nothing.
    #
    # `is_terrain` was 0.0 for the opposite reason. Its payoff is **not
    # priced at all** (`#1108`), so the zero meant *"I could not value
    # this"* while reading as *"this is worth nothing"*. Camille's `#1098`
    # ruling is that such a term belongs on the owed list rather than in
    # the table, so it is gone and `terrain` is owed. `features` has the
    # reasoning and `#1108` the measurement.
    # **An automatic critical on a helpless creature, which usually ends it.**
    # Priced above a standing attack rather than merely level with one: the
    # alternative on the same standard action is an ordinary swing at something
    # that can fight back, and this one cannot miss by much and cannot be
    # retaliated against. Deliberately under the -9.0 that `doctrine`'s
    # inequality reserves -- see its note -- so it does not outbid the whole
    # threat model the way an early flanking weight once did.
    "is_coup_de_grace": 6.0,
    # Unweighted now -- the same quantity again; still computed for `Memory`, just not priced. #314.
    # Still computed in `features`, because three scorecard counters read it.
    # Unweighted now -- `expected_vs` already scales by the live hit chance. #314.
    # Still computed in `features`, because three scorecard counters read it.
    "targets": 0.0,      # counted by side instead; see below
    # Unweighted now -- a body count; `hp_swing` sums what each body actually loses. #314.
    # Still computed in `features`, because three scorecard counters read it.
    # Worth more than an enemy is worth catching, so a burst that would clip
    # one ally to catch one enemy is not worth taking.
    # Unweighted now -- an ally in the blast costs its own output, via
    # `hp_swing`, including the output a condition on it denies. #314.
    # Still computed in `features`, because three scorecard counters read it.
    # Unweighted now -- `taken_from` reads how much of the target is left, per target. #314.
    # Still computed in `features`, because three scorecard counters read it.
    # Unweighted now -- same, and it averaged 0.51 over 665 firings -- it decided nothing. #314.
    # Still computed in `features`, because three scorecard counters read it.
    # Deleted -- `reserve_cost` prices a daily at what holding it is worth, which a
    # flat -3.0 could not: it charged the same for a row swinging 40 hit points and
    # one swinging 5, and said nothing about how much of the day was left. #314.
    # Deleted outright rather than converted. An encounter row comes back on a short
    # rest, so there is no day to hoard it across and the honest cost of spending one
    # is zero -- "use it or lose it" is the correct play and -0.5 was arguing against
    # it, feebly. #314.
    # **A square of separation between an enemy and the creature it wants.**
    # Signed: `doctrine.shove_value` returns negative when the shove drives the
    # enemy *at* that creature, which is the case a defender is most likely to be
    # in -- it pushes when it has just failed to interpose. #247.
    #
    # Priced beside `closes_distance`, which is the same quantity from the other
    # end: a square closed toward a target is worth about what a square of
    # separation is worth, and this is flat rather than a share for the reason the
    # note in `doctrine` gives about mixing currencies.
    "shoved_from_prey": 2.0,
    # **Kept, against the plan, because the measurement said so.** `reach_gained` is
    # the same question in hit points and ought to replace this -- but `best_from` is
    # a **step**, not a gradient: non-zero inside charge range, zero outside, flat
    # within. So a creature ten squares out gains nothing by closing to seven and
    # simply stops, which `best_from`'s own docstring already records ("`idle_melee`
    # went from 10 to 42 when `closes_distance` was removed and this was all that was
    # left"). Deleting it here reproduced that exactly: 0 -> 43 at level 5 and
    # 12 -> 65 at level 10, with median rounds 5.0 -> 8.0.
    #
    # So this stays until `reach_gained` is a gradient. #293 is where that happens.
    "closes_distance": 2.0,
    "nearest_enemy": -0.1,
    # Worth about one attack, which is what it hands over.
    # Deleted -- `threat_conceded` prices the same event in hit points now, by
    # asking who is standing there and what their basic would actually do to me.
    # A flat -5.0 could not tell a brute's free swing from a minion's. #314.
    # Provoking when a free shift would have avoided it. Stacks on top of
    # `provokes_now`, so an avoidable provocation costs 9.0 against an
    # unavoidable one's 5.0 -- enough to put a ranged attack from inside melee
    # below the shift that fixes it, and not enough to stop a creature that has
    # already moved from attacking anyway.
    # Deleted -- the avoidable half was only ever a second flat charge stacked on
    # the first, and the measured cost already knows whether the swing lands. #314.
    # Stepping out of reach so the next action does not provoke. Worth more than
    # the -0.5 a shift costs and less than a good attack, because the point is to
    # make "step out, then shoot" beat "shoot from inside melee" without making a
    # ranged character spend its whole turn backing away.
    #
    # The arithmetic it has to win, **as it stood when this was written**: a
    # ranged attack from inside melee scored on `provokes_now`, so stepping
    # out first was worth up to that much on the following action.
    # `provokes_now` is in **no weight table** today -- `provokes_avoidably`
    # is the priced one -- so the figures below are the reasoning that
    # produced the 3.0 rather than a live comparison. #1110.
    #
    # 3.0 against the shift's own -0.5 nets +2.5, which
    # beats a walk that closes one square (+2.0) and loses to one that closes
    # two -- so a character still advances when advancing is the point.
    "leaves_melee": 3.0,
    # A minor spent on nothing visible, so it has to earn itself through
    # `wield_reaches` exactly the way a move earns itself through
    # `closes_distance`.
    "is_wield": -4.0,
    "wield_reaches": 9.0,
    # The same bargain as the wield above, and priced the same way: a minor
    # spent on nothing visible, which has to earn itself. A reload that
    # buys back a shot nets +5.0, which beats ending a turn and beats a
    # walk that closes one square; one with nobody in range nets -4.0 and
    # is correctly never taken.
    #
    # **Naming the feature was not enough and that is the lesson.** `is_load`
    # was named and left unpriced, and `policy.WEIGHTS` prices only the
    # features it lists -- so the reload still scored zero, and a crossbow
    # rogue still fired once and spent the rest of the fight in melee. Two
    # steps, both required: name the kind, then price it.
    "is_load": -4.0,
    "load_buys_a_shot": 9.0,
    # Strictly worse than walking: it covers the same ground and hands
    # every enemy combat advantage until your next turn. Worth it only
    # when `closes_distance` is large enough to pay for that.
    # **Was -3.0, standing in for the combat advantage a run concedes.** That is
    # `ca_conceded` now, which scales with how many enemies gain it (#314). What
    # was left here was the run's *own* cost -- the printed -5 to the runner's
    # attack rolls -- which is real and is not about the enemies at all.
    #
    # **And that is `run_penalty` now, for the same reason again.** The -5 is a
    # live modifier since #669: `i1695x1` softens it to -2 and `f2165` waives it
    # against one creature. A flat figure here scored a character holding either
    # as paying the full price. `doctrine` emits the fraction actually paid --
    # 1.0 at the printed figure, so an ordinary creature is priced exactly as
    # this was and only those rows move. #683.
    #
    # `is_run` itself stays a feature and is deliberately unpriced, the way
    # `features` already leaves seven of its 44: it says what shape the action
    # is, which is worth carrying for `weighed` without being worth a number.
    "run_penalty": -1.0,
    # A whole extra action for a free one, and it is only offered when the
    # turn has nothing left -- so the alternative really is ending. Worth
    # more than ending a turn and less than a good attack, because the
    # point is gone for the rest of the fight either way.
    "is_action_point": 4.0,
    #: Beats ending the turn and loses to anything real. Gated in
    #: `DoctrinePolicy.score`, so the weight only ever applies when the creature
    #: genuinely cannot attack from where it stands.
    "is_total_defence": 1.5,
    #: Separates the three grants. Small on purpose: it orders them and must not
    #: make spending the point itself more attractive.
    "ap_grant": 1.0,
    # A minor spent on a check that may fail, buying combat advantage on
    # the next attack and only against those it hides from. Worth about
    # what the advantage is, and less than spending the minor on a power.
    "is_hide": 2.0,
    # Giving up the whole turn for a later one. Sometimes right and the
    # scorer cannot tell when, so it is worse than ending a turn -- an
    # unnamed kind would score zero and become the idle action, which is
    # the failure this weight exists to avoid.
    "is_delay": -6.0,
    # A shift is a move that provokes nothing, so it is worth slightly
    # more than walking the same square -- but it is one square and is
    # not aimed, so it must not beat a real move that closes ground.
    "is_shift": -0.5,
    # A charge is an attack and earns most of its score through the
    # attack features, but it loses the flat `is_power` bonus because it
    # is not a power -- so it is handed back here, or a charge is
    # systematically six points worse than the same swing standing still
    # and nothing ever charges.
    # Held back with `is_power`, which it has to move with: a charge competes
    # directly against an ordinary attack, so removing one flat 6.0 and not the other
    # would just make charging always win.
    "is_charge": 6.0,
    # Keeping something alive that is already paid for.
    "is_sustain": 3.0,
    # Letting go of a grab, and spending a one-shot: both are situational
    # and neither should be an idle default.
    "is_drop": -2.0,
    # **The real thing this comment was describing.** Until `#1595` there
    # was no action for letting go of a grab at all -- `escape` was a
    # grab's only end -- so `is_drop` stood in for it in prose while
    # scoring something else. `actions._releasing` is the printed free
    # action now, and it gets the same number for the same reason the line
    # above gives: a grabber has paid an attack for the hold and the
    # victim is immobilised while it lasts, so releasing is situational
    # and must not become an idle default.
    #
    # Level with `is_drop` **deliberately rather than guessed**: that entry
    # is calibrated and its comment already names this action, so reusing
    # the number invents nothing. If it turns out to want its own
    # magnitude, that is a `scorecard` question and therefore AI-policy
    # work.
    "is_release_grab": -2.0,
    "is_item": 1.0,
    # Bending down in a fight, which is worth it only when you are
    # standing there empty-handed -- so the flat cost is real and
    # `pick_up_disarmed` is what pays for it, the same shape as
    # `is_wield` and `wield_reaches`.
    "is_pick_up": -5.0,
    "pick_up_disarmed": 12.0,
    # **Looking for a trap the party cannot find passively.** #1016.
    #
    # Placed on the ladder rather than guessed at: it has to clear
    # `is_end` at 0.001 -- which is the whole bug, a 0.001 margin carried
    # by terms about bloodiedness -- and it must lose to anything that
    # attacks, where `is_power` alone is 6.0 before `hp_swing`. Level with
    # `is_item`, under `is_hide` at 2.0 and `is_escape` at 2.5, both of
    # which answer a threat where this answers a hazard.
    #
    # Deliberately **not** gated on enemies being distant, which was the
    # other reading on the issue. It spends a minor, so the question
    # "should this cost a standard" never arises, and a creature with a
    # minor it has no better use for has nothing to lose by looking --
    # where `is_hide`'s and `is_total_defence`'s situational gates exist
    # because those trade away real alternatives.
    #
    # A failed search leaves the trap unfound, so this is payable again
    # next turn. That is the printed move working as printed -- you keep
    # looking -- and it is the thing to suspect first if a creature with a
    # spare minor starts looking every round instead of helping.
    "is_search": 1.0,
    # **Disarming a found trap is deliberately NOT here**, which is
    # Camille's call on `#1098` -- option C of three: *"Revert them and add
    # `disable` to the owed list, to be priced with the other seven once
    # `#314` lands."* The two numbers that were here were mine and taken
    # against a standing deferral. `features` has the reasoning;
    # `drivers.UNNAMED_KINDS_OWED` is what records the debt.
    #
    # **An inert row must lose to ending the turn, not tie it.** #796.
    # Small on purpose: `is_end` is 0.001 and the whole table rests on that
    # floor, so this only has to clear it. Large enough and an inert free
    # action would start losing to things it should merely rank beneath.
    #
    # Not reusing `inert_costs_turn`, which is what the first reading of
    # this suggested: a free or minor action that accomplishes nothing has
    # not cost the creature its *turn*, and pricing it as though it had
    # would be a number saying something untrue. This is a hair of
    # negative, which is what the honest version is.
    "inert_wastes_action": -0.5,
    # A summon acting on its own is free value; the action is the
    # owner's minor, which `_instinctives` has already charged for.
    "is_instinctive": 5.0,
    # The same shape as `is_charge`: an attack that is not a power, so the
    # flat `is_power` bonus has to be handed back or a command is six points
    # worse than the identical swing and nothing ever commands anything.
    #
    # **Level with `is_power`, not under it.** Priced at 4.0 first, to say
    # that the beast's line is smaller than its ranger's. Measuring it showed
    # that double-counts: `hit_chance` and `expected_hits` are computed from
    # the *beast* for this kind, so the weaker swing is already in the score
    # -- 0.40 against the ranger's 0.50 on the same enemy. Charging for it
    # twice left the command strictly dominated by every at-will the ranger
    # owns, in every board, which is how `is_wield` came to be offered all
    # fight and taken never. So the flat part says only "this spends a
    # standard to make one attack", which is true of both, and the features
    # decide which attack is the better one.
    "is_command": 6.0,
    # Enough to outweigh `is_power`, so a second stance has to be worth
    # more than an attack before the creature gives up the one it has.
    "swaps_stance": -8.0,
}


def _is_square(value: Any) -> bool:
    return isinstance(value, tuple) and len(value) == 2 and all(isinstance(v, int) for v in value)


def _opportunity_options(
    world: World, encounter: Encounter, actor: int, provoker: int
) -> list[Action]:
    """Opportunity attacks available against one provoker.

    A creature's opportunity attack is its melee basic attack unless it has a
    power that says otherwise, so this is every declared opportunity-action
    power that can reach, plus the basic.
    """
    from combat_engine.engine.actions import granted_in_window
    from combat_engine.engine.components import Powers
    from combat_engine.engine.dsl import basic_options, candidates
    from combat_engine.engine.dsl import usable as is_usable

    out: list[Action] = []
    known = world.get(actor, Powers)
    if known is None:
        return out

    refs = [r for r in known.all if (p := get(r)) and p.action is ActionType.OPPORTUNITY]
    # The basic, plus whatever a feat has put in its place here. An option
    # beside it rather than a replacement for it, so both are scored.
    refs.extend(basic_options(world, actor, "opportunity"))

    for ref in dict.fromkeys(refs):
        p = get(ref)
        if p is None:
            continue
        ok, _ = is_usable(world, actor, p)
        if ok and provoker in candidates(world, actor, p):
            out.append(
                Action(kind="power", cost=ActionType.OPPORTUNITY, ref=ref, targets=(provoker,))
            )
    out.extend(granted_in_window(world, actor, provoker))
    return out


# --------------------------------------------------------------------------
# Plumbing
# --------------------------------------------------------------------------


def install(
    world: World,
    encounter: Encounter,
    policies: dict[Team, Policy],
    *,
    default: Policy | None = None,
) -> None:
    """Route the engine's questions to whichever policy owns the creature.

    A team with no policy falls back to `default`, so a session can hand the
    characters to a human interface and leave the monsters on a policy
    without either side knowing about the other.
    """
    # Imported here rather than at the top because `doctrine` imports this module
    # for `features`, `WEIGHTS` and the helpers. There is one policy now, so this is
    # the only concrete one there is.
    from .doctrine import DoctrinePolicy

    fallback = default or DoctrinePolicy()

    def owner(eid: int) -> Policy:
        side = world.get(eid, Side)
        return policies.get(side.team, fallback) if side else fallback

    def decide(actor: int, kind: str, options: list[Any], prompt: str) -> Any:
        # **`"trigger"` is routed to its own hook because it needs the
        # encounter**, which `decide` is not given and `react` already is. Asked
        # through `getattr` so a policy without the hook -- a human interface, a
        # test stub -- keeps the old behaviour of answering through `decide`
        # rather than crashing. #313.
        if kind == "trigger":
            policy = owner(actor)
            ask = getattr(policy, "trigger", None)
            if ask is not None:
                return ask(world, encounter, actor, options, prompt)
        return owner(actor).decide(world, actor, kind, options, prompt)

    world.decider = decide

    def on_window(ev: OpportunityWindow) -> None:
        choice = owner(ev.actor).react(world, encounter, ev.actor, ev)
        if choice is not None:
            perform(world, encounter, ev.actor, choice)

    world.bus.on(OpportunityWindow, on_window)


def take_turn(
    world: World, encounter: Encounter, actor: int, policy: Policy, *, cap: int = 12
) -> None:
    """Play one creature's whole turn.

    `cap` stops a policy that keeps choosing a free action from spinning. It
    is a guard against a bug, not a rule, so hitting it is worth noticing.
    """
    from combat_engine.engine.actions import recharge
    from combat_engine.engine.components import Trap

    # **A trap's turn is the engine's, not the AI's.** `#956` gave an
    # ongoing-attack trap a slot in the initiative order, and its attack
    # fires from a `TurnStart` watcher that `terrain.arm` installs -- so by
    # the time this is called the turn has already happened. There is
    # nothing here for a policy to decide: a trap has no powers, no budget
    # worth spending and nowhere to go, and `legal` would hand `act` an
    # empty menu.
    #
    # Guarded at the top rather than per-driver, because there are four
    # callers of this function and a fifth would not know to do it. The
    # seam is crossed deliberately and in one line.
    if world.get(actor, Trap) is not None:
        return

    recharge(world, actor)
    for _ in range(cap):
        options = legal(world, encounter, actor)
        choice = policy.act(world, encounter, actor, options)
        if choice.kind == "end":
            return
        if not perform(world, encounter, actor, choice):
            return
        if not alive(world, actor):
            return
