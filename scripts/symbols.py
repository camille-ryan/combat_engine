#!/usr/bin/env python
"""The authoring vocabulary, sorted into categories and written to docs/.

    uv run scripts/symbols.py              verify the committed files
    uv run scripts/symbols.py --write      regenerate them
    uv run scripts/symbols.py --quiet      one line, for `check.py`

`vocab.py` answers "does this exist" by searching docstrings. This answers the
question before it: **"what are my options for this kind of thing"** -- and it
answers it as one small committed file per category, so somebody who knows
they need a movement verb reads 30 lines instead of 392 members.

## Why this is generated and gated rather than written

`Cast` has 392 public members over 12,000 lines. `vocab.py`'s nine `GROUPS`
prefixes matched 80 of them and the other ~274 fell through to a flat
alphabetical "everything else" dump -- which is exactly where the expensive
mistake lives. `vocab.py`'s own `_context` note records the cost:

    the document every author is told to grep before marking a row quietly
    became a third of itself. Six verbs that exist were marked missing by
    four different agents in one afternoon.

A hand-written hierarchy would answer that for a fortnight. So this one is
generated from `Cast` and **gated three ways**, the middle one being the
point:

* a committed file that no longer matches what the code generates is red;
* **a member in no category is red**, so growing `Cast` without placing the
  new verb fails the suite. That is what keeps the taxonomy honest, and it is
  the whole reason this is a check and not a document;
* a category file on disk that the taxonomy no longer names is red.

Same `record`/`verify` shape as `replay.py`, for the same reason: a tracked
artifact nobody verifies is a document that is wrong by the second week.

## What the categories are not

**They are not a model of the rules.** They are where a person looks. Several
members could sit in two of them and the split was made by "what would
somebody with this card in hand search for", not by taxonomy -- `c.conceal`
is under `modifiers` because its whole effect is -2 to attacks, even though
concealment is a state. Arguing the edges is cheaper than the flat list.

**Two levels, and only where the split changes what you write.** `movement`
separates voluntary from forced because the squares are read off a different
creature in each. `conditions` separates writers from readers because ten
condition names are writers, two are readers and one of those is a property.
Nothing else is nested, because nothing else has a split the code insists on.
"""

from __future__ import annotations

import argparse
import ast
import inspect
import sys
from collections.abc import Callable
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

DOCS = ROOT / "docs" / "symbols"

#: One entry per file. `title` heads the page, `blurb` says what belongs here
#: so the next person placing a verb has a rule to follow, and `sections` is
#: an ordered list of `(heading, [member names])`. A heading of `""` prints no
#: sub-heading, which is the ordinary case.
CATEGORIES: dict[str, dict] = {
    "attacking": {
        "title": "Attacking",
        "blurb": "Making an attack, and what the attack turns out to be.",
        "sections": [
            ("", [
                "add_target", "aim_at", "drop_target", "extra_target",
                "also_hits", "as_basic", "as_implement",
                "as_double_weapon", "as_ranged", "as_though_hit_by",
                # Beside `as_weapon` because they are the two halves of one
                # question -- what a weapon lends a row that is not a weapon
                # power. `c.counts_as(enhancement=True)` is the group-keyed
                # sibling; this one is keyed by ref.
                "lends_proficiency",
                "as_weapon", "attack",
                "attack_with", "attacks_defence", "autohit", "basic",
                "becomes_burst",
                "cast_from", "cast_from_square", "coup_de_grace", "crit", "crit_becomes",
                "line_of_sight_from",
                # Beside `line_of_sight_from` because they are the pair:
                # that one lends a SQUARE for sight, this lends a BODY, so
                # the eye follows it. Neither lends a firing position --
                # which is what keeps both out of `cast_from`'s meaning.
                "see_from", "see_from_as_well",
                "disarm",
                "flurry_of_blows", "grant_attack", "grant_basic", "hit", "hit_becomes",
                "landed", "swing", "oversized", "keep_a_hand_free",
                "provoke",
                # Beside `provoke` and not beside `no_provoke`, because the
                # pair that matters to an author is "who gets the opening":
                # that one names the attacker, this one means everyone who
                # threatens. `query.threatened_by` is the set. #1341.
                "provokes",
                # Third in the same place and for the same reason: the
                # author's question is "who gets the opening". `provoke`
                # names the attacker, `provokes` means everyone who
                # threatens this creature, and this one changes who may
                # punish an opening somebody ELSE left -- the only one of
                # the three that is about a side rather than a set.
                "provoked_by_allies",
                # Fourth in the same place: the author's question is still
                # "who gets the opening", and this one answers the half the
                # other three leave out -- not who may swing or at whom,
                # but whether the creature offered the swing is allowed to
                # say no. Camille ruled that a rules change rather than an
                # AI preference (#1385), which is why it is a `Cast` verb
                # sitting here and not a `policy/` term.
                "must_take_openings",
                # Beside `redirect` because an author's question is the
                # same -- "this blow should land somewhere else" -- and the
                # answer differs: `redirect` moves a blow with its live
                # result, so a miss stays a miss, where this turns a miss
                # on one creature into a hit on another and is a standing
                # hold rather than an answer to one blow.
                "miss_lands_on",
                "redirect", "retarget_defence",
                "returns_to_hand", "strike",
                "target",
            ]),
            ("aiding somebody else's", [
                "aid_another", "aid_attack", "aid_defence",
            ]),
        ],
    },
    "damage": {
        "title": "Damage and healing",
        "blurb": "Points off and points back on, and the dice behind them.",
        "sections": [
            # `c.high_crit` is here and not under `attacking` for the
            # reason `c.maximise` is: both are about what the dice pay on a
            # critical and neither touches the roll. They are also easy to
            # confuse -- `maximise` maxes the power's own dice, `high_crit`
            # adds one more and rolls it -- so they belong on one page where
            # the difference can be read at a glance. #682.
            ("dealing it", [
                "absorb", "apply_poison", "b", "burns", "cushion", "damage",
                "deals", "flat", "floor_damage_dice", "half_damage", "halve_incoming",
                "halve", "high_crit",
                "maximise", "no_miss_damage", "ongoing", "quarry_damage",
                "set_damage_faces",
                "reduce", "sneak_damage", "spare_damage", "w",
            ]),
            ("undoing it", [
                "half_healing", "heal", "regen_suppressed",
                "regeneration", "resume_regeneration", "temp_hp",
                # Beside `temp_hp` because the two are the pair a
                # reader confuses: that one is a separate pool and
                # this one moves the maximum itself, which nothing
                # else here can do.
                "max_hp",
            ]),
        ],
    },
    "movement": {
        "title": "Movement",
        "blurb": (
            "Verbs that move a creature. The **mode** it travels in -- fly, "
            "swim, burrow -- is not a verb; see the modes section."
        ),
        "sections": [
            # **`c.shifted` was in here, beside `c.shift`, and meant
            # shapechanged** -- "Has the creature taken a shape that is not
            # its own?". It is the reader for `c.form`, which is in
            # `effects`, so the writer and its reader were two files apart
            # while the reader sat under a verb it has nothing to do with.
            # The worst false friend found while placing all 397, because
            # `c.shift` is on the line above and `if c.shifted():` after a
            # shift read exactly right. **Renamed `c.shaped` in #595**, after
            # `Condition.SHAPED`; placing all 397 is what made it visible and
            # the rename is what fixed it. #592 is the same shape on
            # `c.held`, still open because that one has 40-odd callers.
            #
            # `c.hide`/`c.unhide` went to `modifiers` for a duller reason:
            # both docstrings are about being seen, not about moving.
            ("voluntary -- the creature spends its own movement", [
                "can_charge", "charge", "charge_at", "charge_one", "charge_through",
                "dismount", "draws_charge",
                "altitude_limit", "flee", "hover", "in_passing", "jump", "jumps_safely", "move",
                "moving_as", "overrun",
                "ride", "rise", "run_at", "run_in", "running_start", "shift",
                # **Beside `shift` because it is a shift's own trade**,
                # not a second way to move: `f370` lets a granted shift
                # be taken as a walk of the same distance +2, buying
                # ground with the shift's safety. An author holding a
                # card that says "instead choose to move" should find it
                # next to the thing it replaces.
                "shift_becomes_move",
                # Beside `teleport` because both put a creature in a
                # square it is not next to, and apart from it because
                # this one is a RETURN: it reads a square remembered
                # across a removal from play, and falls back to the
                # nearest unoccupied one. #1322.
                "reappear",
                "seen", "shift_as", "teleport", "teleport_as", "walk_toward",
                # **Here rather than under "forced", and the distinction is
                # load-bearing.** `c.steer` moves nobody: it constrains
                # where a creature may move *itself*, by filtering what
                # `movement.reachable` offers. Filing it as forced would
                # read as a shove and would hide the thing that matters --
                # push, pull and slide bypass `reachable` entirely, so they
                # are exactly what `steer` does NOT touch. An author
                # holding *"you determine the first square the creature
                # moves to"* wants it beside the voluntary verbs it limits.
                "steer",
            ]),
            ("forced -- somebody else moves it", [
                "bull_rush", "pull", "push", "slide",
            ]),
            # Neither voluntary nor forced by a creature, so it had no honest
            # home in either. `falling.AIRBORNE` in the modes section below
            # is what decides whether a mode falls at all.
            ("falling", [
                "fall",
            ]),
            ("how far, and what stops it", [
                "any_size_manoeuvre", "bull_rush_slide", "blocks_entry", "difficult_for",
                "after_moving", "either_side", "extend_every", "most_trampled", "must_close",
                "extend_move", "forces", "ignores_difficult", "ignores_difficult_in",
                # Beside the two `ignores_difficult` verbs because it is the
                # other half of one printed line -- "ignores difficult
                # terrain **and** can move over obstacles 1 square high" --
                # and an author who finds one wants the other.
                "steps_over",
                # `crosses_liquid` beside them for the same reason, and
                # it is the pair that must NOT be one verb: `i3110x1`
                # and `m4356a5` each print "ignores difficult terrain"
                # AND "can cross liquid surfaces" in one sentence, so a
                # single waiver would let one clause pay for the other.
                # `Grid.liquid` holds the argument.
                "crosses_liquid",
                "ignores_hazards", "immovable", "movement_tax",
                "no_charge", "no_walk", "phasing",
                "may_enter", "occupy_also", "resist_forced", "rideable",
                "shares_space",
                "speed_of", "squares_for", "squeeze_through",
            ]),
            # **Two attack modifiers, filed under movement on purpose.**
            # Both are about what the *run action* costs -- the printed -5
            # until the start of your next turn -- so an author looking for
            # "what does running cost" reads this page and not
            # `modifiers.md`. The same judgement `c.hide` got in reverse:
            # placed by what the docstring is about rather than by the
            # mechanism it uses. #669.
            ("what running costs", [
                "ignore_run_penalty", "run_penalty",
            ]),
            ("modes and mounts", [
                # `lend_defences` and `lend_checks` are here rather than
                # under the defences or the skills page, by the same
                # judgement `c.hide` and `run_penalty` above got: both
                # exist for one printed relationship -- a mount using
                # its rider's numbers -- and a reader asking "what can a
                # mount do" would not think to look under either
                # mechanism. #1341.
                "lend_checks", "lend_defences",
                "double_granted_move", "lose_mode", "mode", "mount",
                "move_companion",
            ]),
        ],
    },
    "conditions": {
        "title": "Conditions, saves and dying",
        "blurb": (
            "The 27 `Condition` members and the states next to them. Every "
            "writer takes a duration from `When`."
        ),
        "sections": [
            ("writers -- a condition named after itself", [
                "blinded", "cannot_shift", "dazed", "immobilized",
                "insubstantial", "one_action_only", "prone", "slowed",
                # **Beside `prone` because that is what it waives**, and
                # it is deliberately not under an immunity heading: it
                # buys back one consequence of one save -- the prone DMG
                # p43 lays when a creature saves against being forced
                # into hindering terrain -- and leaves every other
                # knockdown alone. An author reaching for "this card says
                # you do not fall prone" should land here and see that
                # distinction rather than reach for proofing.
                "keeps_its_feet",
                # **Beside the conditions it is deliberately not.** A stun
                # grants combat advantage and a daze costs an action; a
                # creature that has given up is no easier to hit and acts
                # not at all. An author reaching for one of those wants to
                # find this and see the difference.
                "surrender",
                # **Beside `surrender` because both change what a
                # creature IS to the fight rather than what it can do.**
                # `i509x1` prints "you treat all allies as enemies": the
                # side becomes `Team.NEUTRAL` for a turn, so
                # `query.allies` empties and `query.enemies` takes
                # everybody. An author reaching for "whose side is it
                # on" should find it here and not among the targeting
                # readers, which only ask.
                "sides_with_nobody",
                "stunned", "unconscious",
                # The conditional kind, read in `resolve` beside the
                # condition: a modifier with a gate, so it can say
                # "not a basic attack" or "against that creature".
                # Deliberately NOT a condition -- see the verb.
                "deals_half",
                # Takes a rider back off: the condition or effect an
                # attack landed, when the blow itself was absorbed
                # whole. Beside `cure`, which is the one-condition
                # version a row names directly.
                "undo_riders",
                "weakened", "zone_condition",
            ]),
            # `c.cannot_approach` sits beside `c.leash` and not beside
            # `c.cannot_shift` in the same-named-writer list above, which is
            # the nearer-looking shelf. The two of them are one mechanism --
            # a restriction on the movement menu, enforced in
            # `movement.reachable` -- where `cannot_shift` bars a kind of
            # movement outright. Four rows' notes reached for the wrong one
            # of those for years. #728.
            ("writers -- a condition under another name, or the generic", [
                "bar_beside", "bind", "cannot_approach", "command", "condition", "control",
                "dominate", "grab", "grab_attempt", "latch", "leash", "link",
                "move_grabbed", "hauls", "hauling",
                "mark", "unlatch", "unpin", "worsen",
                # **Beside `grab`, which is the relation it is modelled
                # on.** `swallow` records that one creature is inside
                # another and imposes nothing itself -- the three printed
                # costs (removed, stunned, restrained) are each card's --
                # so it belongs with the writers of a two-creature hold
                # rather than with movement or removal. `disgorge` is the
                # release, and it ends the hold rather than clearing the
                # relation, which is what lets the condition go with it.
                # #1489.
                "swallow", "disgorge",
                # `carries` is the milder kind: held in its space and on the board. #2607.
                # `shut_in` is the sight half of being in there. #2388.
                "carries", "shut_in",
            ]),
            ("readers", [
                "dying", "grabbed_by", "grabbing", "latched", "marked",
                "suffering",
                # The two directions of one relation: `inside` is what the
                # creature is in, `swallowed_by` is what it holds. Both
                # here rather than beside the writers, for the same reason
                # `grabbed_by` is.
                "inside", "swallowed_by",
            ]),
            # `c.save_early` sits beside `c.save` because it is about the
            # same throw, and the pair is the one place the difference
            # between a **move** and an **extra** throw is written down:
            # this one moves the end-of-turn throw to the start, where
            # `cf:warden-f0` adds a second one and leaves the first. #671.
            ("getting out, and not getting out", [
                "cure", "escape", "immune", "ignore_condition",
                # Beside `immune` because it is the same word about a
                # different kind of thing: that one takes a condition and
                # `c.resist` takes a damage type, and neither can name a
                # printed POWER. #1517.
                "immune_power",
                "save",
                # Beside `unsave` because it is the distinction
                # that verb does NOT draw: failing a throw spends
                # the effect's chance and escalates a burn, where
                # declining one means it never happened. #1341.
                "forgo_save",
                "save_early", "unsave",
            ]),
            ("dying and after", [
                # **`restore_item` is beside `destroy` rather than with the
                # resources**, because it is that verb's opposite and the
                # pair is only legible together: one takes a thing off its
                # owner for good, the other puts a one-use thing back
                # because the card says it was not spent after all.
                # Somebody looking for either will look for both. #1233.
                "decay", "destroy", "kill", "reanimate", "restore_item",
                "revives_unless",
            ]),
            ("riders that behave like conditions", [
                "curse", "cursed", "rattled", "rattling", "shroud", "shrouds",
            ]),
            # **A bargain is a selection, not a rider**, which is why it has
            # its own heading rather than sitting beside `curse` above: the
            # curse marks an enemy and does something, where the vestige
            # bargain does nothing at all on its own -- it decides which
            # clause of somebody else's card pays. One at a time, per
            # encounter. #897.
            # **Two questions, not one, and the second is the one three rows
            # actually wanted.** `bargain`/`active_vestige` say which remnant
            # is active; `offer_vestige`/`vestiges` say which ones can be
            # bargained with at all. A feat granting a remnant, a feat
            # swapping between them and a rod naming "one of your primary
            # vestiges" all carried `c.active_vestige()` as their marker and
            # none of them wanted it. Listed together because a row reaching
            # for one almost always needs the other. #1034.
            ("the vestige bargain", [
                "active_vestige", "bargain", "offer_vestige", "vestiges",
            ]),
            # Its own track, not a condition and not a modifier: a disease
            # has stages and a saving throw at the end of the encounter
            # rather than a duration from `When`. Filed under cover and
            # concealment in `modifiers` until the cross-references printed
            # the docstring next to the heading.
            # **`contract` is here and was filed under `size`**, on the
            # other meaning of its own name -- it is the disease verb, 47
            # rows print it, and an author opening the disease section
            # could not find the one verb that gives somebody a disease
            # while an author wanting to shrink a creature found it. The
            # category-is-not-where-you-would-look problem the content
            # rules warn about, inside the page that warning points at.
            ("disease", [
                "contract", "expose", "exposed", "settles_exposures",
                # The writer beside `stage`'s reader: a disease's stage can
                # be improved, which is subtracting, because the stage
                # counts upward into the disease.
                "improve_disease",
                "stage",
            ]),
        ],
    },
    "effects": {
        "title": "Effects, zones and watchers",
        "blurb": (
            "Things that persist on the board or on a creature, and the "
            "windows that fire while they last."
        ),
        "sections": [
            ("laid on the board", [
                "area", "aura", "barrier", "conjure", "douse", "no_douse", "spring_trap", "hazard",
                "zone_area",
                # `c.dim` beside `c.light` because they are two radii and
                # two operations: one makes its squares bright however dark
                # they are, the other lowers bright to dim and never
                # lightens. `i1213x1` is where the ordering comes from --
                # "bright light within the candle's radius is reduced to
                # dim light". #687.
                "dim", "illuminate", "light", "line", "move_zone", "origin",
                "resize_aura",
                # Beside `resize_aura` because they are the two levers on a
                # standing region: that one changes a radius, this one
                # switches a region off without destroying it, and
                # `c.dispel` is the third and is a teardown. #1516.
                "suppress_aura",
                # Beside `resize_aura` because it is the same question about
                # another row's area: that one changes a size, this one
                # changes the shape. #614.
                "reshape_area",
                # Beside `reshape_area` because it is the same
                # question one step narrower: that one replaces the
                # printed shape, `c.bonus("blast_size")` grows it,
                # and this leaves squares out of it. All three are
                # read where the area is worked out. #1341.
                "spare_squares",
                # Beside `reshape_area` because it is the same kind of
                # thing -- changing another named row's range line for as
                # long as a hold lasts -- and because the two are easy to
                # reach for wrongly: that one changes the SHAPE and carries
                # a target line with it, this one scales the DISTANCE and
                # leaves the shape alone.
                "multiply_range",
                # `grow` spreads a map feature into the clear ground
                # beside it. It was under `size` with `contract` and
                # `resize`, on its name rather than its meaning.
                # `climb_dc` is here and not under movement: it changes
                # what a square *is* -- how hard that surface is to go
                # up -- rather than how any creature moves. `Grid.climb_dc`
                # is scene state like `difficult` and `light`. #1300.
                "climb_dc",
                "floor", "grow",
                # Beside `wall`, which is the only thing that lays one:
                # `c.reshape_wall` re-lays a standing wall around a
                # pinned square, which is terrain rather than movement
                # -- it changes what the squares *are*. #1462.
                "reshape_wall",
                "scenery",
                # Beside `scenery` because it is the second half of putting
                # a thing on the board: that one stands it up, this one
                # lets the creature that owns it move it afterwards with a
                # move action of its own. `components.Commanded` carries
                # both printed limits -- travel and tether -- and nothing
                # here touches `Movement`, because the commander pays and
                # the thing has no turn. #1597.
                "command_object",
                "set_origin",
                # Beside `climb_dc` and for its stated reason: `surface`
                # reads what a square is *made of*, which is scene state
                # like `difficult` and `light` rather than anything about
                # how a creature moves. It sits next to `terrain` because
                # the two are the same question at different scales --
                # the place versus the one square underfoot -- and
                # keeping them distinct is what `f3719` spent a marker
                # on.
                "surface",
                # The liquid pair beside `surface` and `terraform`: one
                # asks for the shape of a pool and the other changes it.
                # They sit with the terrain verbs rather than with
                # `crosses_liquid` above, which is a *permission* on a
                # creature -- the same split `surface` and
                # `ignores_difficult` already keep.
                "liquid_body",
                "freeze",
                "terraform",
                "terrain",
                # **Beside `terrain` because they are the two halves of
                # one printed sentence.** `cf:vampire-f2` burns a vampire
                # that ends its turn *"in direct sunlight AND lacks a
                # protective covering"* -- `c.terrain("sunlight")` is the
                # first conjunct and this pair is the second. Covered is
                # the default, so `uncovered` is the exception and
                # `uncover` is the door the story engine opens. #1511.
                "uncover", "uncovered",
                "unlit",
                "wall", "zone",
            ]),
            # `shifted` is the third reader of the shape mechanism and was
            # in `movement`, under `shift`. It has nothing to do with
            # shifting. See the note in `movement`'s sections.
            ("laid on a creature", [
                # `c.act_from` lends a creature's HAND to a square its body
                # is not standing in -- `i3221p1`'s floating gauntlet. Here
                # rather than beside `see_from` under attacking, because
                # that section's own note says what it is for: those two
                # lend a square or a body for SIGHT and are kept out of
                # `cast_from`'s meaning because neither lends a firing
                # position. This lends neither sight nor a firing position,
                # and the card forbids the second outright -- *"you cannot
                # use the floating gauntlet to make attacks"*. What it is
                # is a thing that persists on a creature until the effect
                # ends, which is this category's blurb exactly. #1597.
                "act_from",
                # `credit` says *whose* the next thing laid is, which is a
                # question about everything else in this section rather than
                # a thing of its own: a feat's clause written into the power
                # it names is laid by the power, so without it the feat
                # reports silent while working. Here rather than under the
                # lifecycle below because the author arrives while writing
                # the clause, not while ending it. #550.
                "credit",
                "effect",
                # Beside `form`, which is the only thing that lays one:
                # `c.end_forms` is the way back out *from outside* the
                # creature, which is the half nothing had. #1456.
                "end_forms",
                "form", "in_form", "merge", "shaped", "stance",
                # Beside `stance` because it is read inside it: one
                # card raises how many a creature may hold at once,
                # and nothing else reads the key.
                "more_stances",
                "transfer",
            ]),
            ("summoning and companions", [
                "beast_independent", "call_beast", "call_companion",
                "dismiss_companion", "summon", "summon_inline",
            ]),
            # `c.transform` sits beside `resize` because the size is half
            # of what it does -- it takes a printed block, and the block
            # carries the size. The other half is the numbers, which is
            # why it is not *under* `resize`: `i3364p1` prints "becomes
            # Large" and "has the same statistics as" in one sentence and
            # `c.resize` was the dropped half of it. #1455.
            ("size", ["resize", "transform"]),
            ("ending, suspending, watching", [
                "aftereffect", "arm_trigger", "cancel", "dispel", "end_effect",
                "extend_effect",
                "dismissable", "endable", "lingers_label", "on_attack", "on_sustain", "sustained",
                "sustains_grabs",
                "suspend_when", "watch", "suspend_trait",
            ]),
        ],
    },
    "modifiers": {
        "title": "Modifiers and refusals",
        "blurb": (
            "Numbers added to or taken off a roll, and permissions withdrawn. "
            "A modifier nothing reads is this component's commonest bug -- if "
            "you add a key, add its reader in the same commit."
        ),
        "sections": [
            ("the numbers", [
                "amount_for", "attack_mod", "bonus", "boost_check",
                "boost_roll", "change_amount", "change_dice", "dice_for",
                "enhancement", "grants_in", "penalty",
                "raise_defence_bonus",
                # `penalty_into` beside `penalty` and `grants_in` rather
                # than with the zone verbs: it is a number on an attack
                # roll, and it is the MIRROR of `grants_in` -- that one
                # lays a zone's modifier on whoever stands in it, this
                # one on whoever aims into or through it.
                "penalty_into",
                # `pick_roll`/`picked` beside `change_dice`/`dice_for` and
                # NOT with the rerolls below: those throw a fresh die, and
                # these two are the write/read pair saying what a body's own
                # die shows. Same relationship, one row apart.
                "pick_roll", "picked", "rolls_with",
                "settle_attack", "shield_bonus", "treat_roll_as",
                "widen_areas",
            ]),
            ("rerolls", [
                "replace_roll",
                "reroll_attack", "reroll_check", "reroll_damage",
                "reroll_faces",
                "reroll_initiative", "reroll_ones", "reroll_save",
                # `c.roll_twice` beside the three `reroll_*` and NOT with
                # them, which is the near miss worth naming: those reroll
                # a die already thrown, this throws a second one and keeps
                # the better. A reader looking for "roll twice and use
                # either result" finds `reroll_ones` first and it is about
                # damage dice; four class-feature rows filed a gap for
                # this verb while two of those three sat here. #642.
                "roll_twice", "save_twice",
            ]),
            ("resistance and vulnerability", [
                "ignore_resistance", "lose_immunity", "resist", "resist_in",
                # Beside `resist_in` because it is the same door --
                # `_while_inside`, a hold laid per arrival and taken back
                # on the way out -- and because an author looking for
                # "something each ally in my aura gets" will find them
                # together or not at all. #1341.
                "lend_passive",
                "resistances",
                "vulnerabilities", "vulnerable", "vulnerable_in",
            ]),
            # **`expose`/`exposed` were in here and are about disease**, which
            # is how the cross-reference work found them: writing "look in
            # modifiers for combat advantage" printed `c.exposed` beside
            # "Has this creature caught a disease", under a heading saying
            # cover and concealment. They are in `conditions` now. The other
            # eleven were read one by one and every one is genuinely about
            # advantage, cover or concealment.
            ("advantage, cover and concealment", [
                "conceal",
                # Beside `conceal` because it is the third thing a card
                # can do to concealment, and the one the other two
                # cannot say: `conceal` GRANTS a grade,
                # `c.ignore_cover` WAIVES at a threshold, and this CAPS
                # an amount already worked out -- "-5 becomes -2". #1528.
                "concealment_cap",
                "conceal_in", "cover", "cover_in",
                "damage_disadvantage",
                "gains_advantage", "grants_advantage", "had_advantage",
                # Beside `grants_advantage` because an author's question is
                # nearly the same and the answer is its opposite end: that
                # verb DECIDES who grants, this one COPIES a grant somebody
                # else already has -- which is why it is askable at all only
                # through `query.has_combat_advantage(without=)`.
                "spread_advantage",
                "hide", "ignore_cover",
                # Beside `ignore_cover` because the pair is one
                # printed sentence on `i3146p1` -- and they are
                # different questions: cover is a penalty on a roll
                # against a target that was legal to pick, this is
                # whether it may be picked at all.
                "ignore_line_of_effect", "ignores_long_range", "invisible",
                # `c.hides_with_cover` beside `c.hide` because it is that
                # verb with the printed cover requirement attached, and
                # `c.counts_as_nearest` here because what it changes is
                # who an attacker may pick -- a targeting fact, like
                # cover and concealment either side of it, rather than a
                # move or a condition. Both landed with `#1253`'s wave and
                # neither was placed, which is what this gate is for.
                "hides_with_cover", "counts_as_nearest",
                "hides_with_concealment", "hides_behind_one_square",
                "hidden_in_the_open", "stays_hidden", "stays_hidden_on_a_miss",
                # **`c.must_attack` beside `counts_as_nearest` because
                # they are the two halves of one vocabulary** -- that one
                # widens whom an attacker MAY pick, this one narrows whom
                # it MUST. Same category for the same stated reason: what
                # it changes is a targeting fact rather than a move or a
                # condition. `#1390`.
                "must_attack",
                "no_advantage",
                # `no_conceal` and `no_conceal_in` sit beside `no_cover`
                # and are deliberately NOT it: that waives cover and
                # concealment together, these waive concealment alone.
                # The row whose marker conflated the two is why. #1301.
                "no_conceal", "no_conceal_in",
                "no_cover", "held_is_cover", "no_invisibility",
                "no_invisibility_in", "unhide",
                # **Not a sight waiver at all** -- it is here because it is
                # the same shape: a printed attack-roll penalty a card
                # takes off, read through `Mods` with the attack's own
                # context. DMG p.45's aquatic weapon -2, and `ref=` is the
                # width because two cards print the sentence and one of
                # them names a single weapon.
                "no_underwater_penalty",
            ]),
            # Not cover either: a relation between two creatures, where one
            # is answering for the other. Beside cover only because both end
            # up changing what an attack does.
            ("taking another creature under protection", [
                "guard", "guarding", "is_guarded",
            ]),
            ("refusals", [
                # `cannot_act` first because it is the odd one: the rest
                # of this list is on continuously and it is on for ONE
                # creature's turn, which is why it is neither a condition
                # nor `cannot_attack`. #p16673.
                "cannot_act",
                "cannot_attack", "cannot_be_flanked",
                # The speaker's half of `query.can_hear`, which only ever
                # asked about the listener. A refusal rather than a
                # condition, and the verb says why: hearing already has
                # exactly one reader, and `Condition.DEAFENED` sat inert
                # for seven rows until that reader existed.
                # The narrow waiver for the printed rule that a climbing
                # creature grants combat advantage. Narrow on purpose:
                # `no_advantage` in `modifiers` is the blanket form and
                # shuts every route, which neither card printing this
                # takes away.
                "climbs_steadily",
                # The waiver for the printed requirement that commanding a
                # summon needs line of effect to it -- nine cards print the
                # requirement, two waive it, and `Cast.command` enforces it.
                "commanded_unseen",
                "cannot_speak",
                # A prohibition that lifts on a **position** rather than a
                # clock: `when=` is asked when the creature tries to stand,
                # so the answer reads where it is then. Read by
                # `actions._recovery`, the one place standing is offered.
                "cannot_stand", "stands_as_standard", "cannot_escape", "loses_action",
                "flanks_from_anywhere", "immune_to_disease",
                "lengthens_mode", "past_temp_hp", "lose_temp_hp", "passes_traps", "unseen_from",
                "shifts_only_beside", "less_healing",
                # Beside `cannot_be_flanked` and not folded into it:
                # that one is about being flanked and this is about
                # flanking, which are different creatures' clauses
                # and read at different ends. #1299.
                "cannot_flank",
                # The other side of the same test: `cannot_flank`
                # takes a creature out of it, this one lets a
                # creature in two squares be both flankers.
                "flanks_alone",
                # And the third: this one lends a square the creature is
                # not standing in, so one body flanks from a reach a
                # neighbour of the target would need. All three are read
                # inside `query.flanked_by`, which is why they sit
                # together rather than with movement.
                "flanks_from_reach",
                # And beside both for the same reason: `cannot_flank` is
                # about joining a flank, this is about laying a mark, and
                # a creature forbidden one is not forbidden the other.
                # #1312.
                "cannot_mark",
                "counts_as",
                "forgo_second_wind", "refuses_forced_attack",
                "shares_feat_bonus",
                "counts_as_keyword",
                "gains_keywords",
                "augment_with",
                # Beside `forbid` for the reason that verb's own entry
                # gives: this is the same printed sentence answered from
                # the other side. `forbid` takes a creature's own rows
                # away; this stops somebody else's row naming it. #1341.
                "untargetable",
                # Beside `counts_as_keyword` and not under gear: both say
                # a named thing COUNTS AS something it is not, for one
                # creature and for a while. `c.sheathed` and `c.wielding`
                # ask what is in hand; this changes what a hand's
                # contents are taken for. #1341.
                "as_off_hand",
                # Beside `as_off_hand` because both answer what the
                # hands hold and neither is about a number: that one
                # admits a weapon to a slot it is not, this makes a
                # second weapon out of one. #1341.
                "split_weapon",
                "act_despite",
                # Beside `act_despite` because they are the two shapes of
                # the same sentence: that one whitelists by action COST,
                # this one by action IDENTITY -- which is what a card
                # leaving one minor action open and closing the rest
                # needs. #1529.
                "only_action",
                "forbid", "forgo_second_wind_heal",
                # Beside `forbid` because it is the narrower half of the
                # same sentence: that one takes a row away, this takes a
                # FORM of one -- the plain use stays and the augmented
                # ones do not. #1527.
                "no_augment",
                # Beside `forbid` because it is the same question answered
                # the other way: that one takes a named row away, this one
                # opens a named row whose printed Requirement is not met.
                # Both are per-ref and neither is a blanket. #1424.
                "ignore_requirement",
                "no_run", "stops_moving",
                "gains_property", "loses_property",
                "no_basic", "no_coup_de_grace",
                "no_action_points", "no_healing", "no_hide",
                "no_recharge", "no_immediate", "no_provoke",
                "no_openings",
                # Beside `no_healing` and not folded into it: one card
                # bars the temporary pool and only DOCKS healing, so the
                # two have to be sayable apart. #1360.
                "no_surges", "no_temp_hp",
                "waive",
            ]),
        ],
    },
    "asking": {
        "title": "Asking the board and the caster",
        "blurb": (
            "Readers. None of these change anything, so a row whose whole "
            "body is one of them does nothing."
        ),
        "sections": [
            # **`c.fallen` belongs beside `c.within` and not under a
            # category of its own**, which is the point of putting it here:
            # it is the one reader in this section that answers about the
            # dead, and three rows were marked unwritable because the
            # author looked at the live finders, found them all ending in
            # `alive(...)`, and concluded the board could not name a
            # corpse. A reader nobody can find is the failure this file
            # exists to stop.
            #
            # `c.level_of` is here rather than under "the caster's own
            # numbers" because it reads *somebody else's* level, which is
            # the same split `c.size_of` already sits on -- `c.level` is
            # the caster's and is in that section.
            ("who and where", [
                "able",
                "adjacent", "adjacent_to", "chargeable", "in_reach_of", "allies", "beast",
                "can_flank",
                "beast_kind",
                "can_hear", "can_see", "carrying", "companion", "companions",
                "conjurations", "distance", "enemies", "fallen", "familiar",
                "familiar_active", "familiar_mode", "first", "height",
                "held", "here",
                "in_my_aura", "in_squares", "in_telepathy", "last",
                "level_of", "living",
                "master", "my_aura", "my_weapon", "my_zones", "servants",
                "size_of", "there", "threatens", "within",
                # Beside `distance` and `threatens` rather than under a
                # modifiers heading: it changes what the distance to ONE
                # creature counts as, which is this page's question, and
                # `dsl._apparent` is where the answer is read. #1341.
                "range_to",
            ]),
            ("the caster's own numbers", [
                "ability_for",
                # Beside the six `*_mod` properties because it is the one
                # writer they all read: `Cast._raised_mod` is the door,
                # and `c._attack_bonus` deliberately does not come
                # through it -- the printed exception on `i2814x1`. #1518.
                "ability_bonus",
                "b_mod", "cha_", "cha_mod", "con_", "con_mod",
                "dex_", "dex_mod", "int_", "int_mod", "level", "mod",
                "primary", "primary_mod", "score", "stats", "str_", "str_mod",
                "total", "total_defence", "weapon_dice", "weapon_group",
                "gains_proficiency", "improvised",
                # The READER beside `improvised`'s setter: "is this
                # creature trained with what it is holding", which is
                # what *"a weapon you are not proficient with counts as
                # improvised"* asks. `f1970` pays on one; `improvised`
                # re-states them. #1458.
                "proficient_with",
                "shares_magic",
                "weapon_of", "weapon_proficiency",
                # Beside `wielding`, which is its opposite: that one
                # asks what is in hand and this one what was put
                # away, and only the second can say WHICH.
                "sheathed",
                # `c.bonded` and `c.bond` here with `wielding` and
                # `sheathed`: all four answer what this creature's
                # relationship to a thing in its possession is, which is
                # this page's question. A bond is not a number. #1341.
                "bond", "bonded",
                "weapon_range", "wearing", "wielding", "wis_", "wis_mod",
                # **`through_implement` is here beside `wielding`**, not
                # with the modifiers: both answer *"what is this
                # character holding and using"* about the gear in hand.
                # `#1600`'s other two gates are a `when=` key and an
                # event field, which belong to `modifiers.md` and to
                # the event's own docs; this is the cast-time reader.
                "through_implement",
            ]),
            # `c.chosen_weapons` and `c.with_a_chosen_weapon` are here and
            # not under "the caster's own numbers" beside `c.wielding`,
            # which is the nearer-looking shelf. They ask what the *build*
            # settled on, which is the question `c.build` and `c.element`
            # answer and the one `c.wielding` does not -- that reads the
            # hand, and the hand changes when `c.draw` fires. Keeping the
            # pair beside `element` is how somebody who knows they want a
            # build-time fact finds them. #719.
            # `c.chosen_option` joins them for the same reason, one step
            # more general: it is the same question -- what did the *build*
            # settle -- asked of a sub-choice a card printed rather than of
            # the weapon in hand. #758.
            # `c.build_choice` goes beside `c.build` because it is the
            # same question asked the other way round: `build` confirms a
            # value, `build_choice` returns one. Three of `Build.choices`'
            # entries are `key:value` pairs -- `race:`, `race2:` and
            # `multiclass:` -- and two of them were added so a row could
            # read them, which nothing could do until this existed.
            ("state and identity", [
                "bloodied", "build", "build_choice", "chosen_option",
                "chosen_options", "chosen_weapons",
                # `set_build` is the writer for the reader beside it: six
                # feats stand a character on a build leg chargen did not
                # deal. Placed here rather than under choices, because the
                # question an author arrives with is "how do I say this
                # character counts as that build", and `build` is the other
                # half of the answer.
                "set_build",
                "considered_bloodied", "sees_bloodied", "appears_unbloodied", "element",
                "feat", "feats", "granted_by",
                "granted_via", "healed_by", "index", "instinctive", "is_",
                "alignment", "is_evil",
                "is_hidden", "is_kind", "is_minion", "is_quarry", "is_trap",
                "keywords_of", "kinds_of", "knows", "made_by", "made_with", "missing",
                # **"Since the end of your last turn" is three questions,
                # not one state.** They belong here rather than with the
                # senses or the conditions because what they ask about is
                # another creature's *history* with this one -- which the
                # bus log answers, so there is no component to point at.
                # `query.since_turn_ended` is the boundary all three share.
                # #757.
                "attacked_me_since", "floored_me_since", "hurt_me_since",
                "by_attack", "part_of", "passive", "quarry", "race_of",
                "reach",
                "result",
                # Beside `result` because it is one: a result the
                # body is handed instead of rolling, which
                # `resolve.replay` sets so a rerolled roll's new
                # outcome gets applied. #1314.
                "staged",
                "swings", "turn_of",
                "with_a_chosen_weapon", "wounded",
            ]),
            # `c.telepathy` is the odd one here and is here on purpose.
            # It is **not** a sense -- nothing asks whether a telepath
            # perceives anything, and it is deliberately not a
            # `has_sense` entry -- but it is a radius a creature carries
            # and this is the section somebody looking for one reads. The
            # question it answers is `c.in_telepathy`, under "who and
            # where" beside `c.within`. #665.
            ("senses, and one radius that is not one", [
                "blindsight",
                # Beside the senses it suppresses, because an author
                # looking for "takes the sense away" will look where the
                # sense is. A key of its own rather than arithmetic on
                # theirs: two sources total 200 and subtracting 100 leaves
                # the sense standing. #1341.
                "lose_sense", "undetected_by", "darkvision", "has_sense", "low_light",
                "see_invisible", "see_unseen", "sight_range", "telepathy",
                "tremorsense", "truesight",
            ]),
            ("what the call already knows -- state, not calls", [
                "declared_feats", "me", "ref", "targets", "world",
            ]),
            ("rolling and the trigger", [
                "ability_check", "check", "deferring",
                # Beside the trigger readers because it is the one WRITER
                # of a trigger: `Trigger(events=)` widens a row's event
                # classes in the header, for everybody; this widens one
                # creature's copy of another row's predicate. #1531.
                "retrigger",
                "instinctive_action",
                "knowledge_check", "opportunity", "ranged", "roll",
                "struck_by", "struck_by_property", "struck_with",
                "substitute_check", "trigger",
            ]),
        ],
    },
    "resources": {
        "title": "Resources, actions and turns",
        "blurb": "Things a creature spends, and the budget it spends them from.",
        "sections": [
            ("surges and hit points", [
                # `death_save_failure` is here rather than with the
                # conditions because it is a **price a card elects to
                # pay** -- one printed row spends a failed death save the
                # way others spend a surge -- and not a state anything
                # reads about. #1222.
                "death_save", "death_save_failure",
                # `dies_at_failures` moves the THRESHOLD, where
                # `death_save_failure` above spends one failure against it.
                "dies_at_failures",
                "dailies_per_day",
                # **The only one here that is not about a surge**, or not
                # only: `ceiling` moves how many surges or power points
                # there are to begin with, where every other member of
                # both this section and the next is about the level in the
                # tank. Filed under surges because nine of its eleven
                # callers are -- a reader after the pool's ceiling wants
                # this one too, and the next section has no entry for it.
                "ceiling",
                "regain_surge", "second_wind", "spend_surge",
                # `surge_from` lends a whole POOL, where the five around it
                # are each about one surge belonging to the creature in
                # `on=`. That difference is the gap it was built for.
                "surge", "surge_from", "surge_value",
            ]),
            ("power points and augments", [
                # `augment` is the header's spend and `augment_spend` the
                # body's -- two arrangements for one fact, which is why
                # `augment_used` exists to answer it without a caller
                # having to know which. See its docstring. #1298.
                "augment", "augment_spend", "augment_used",
                "augmented", "lend_augment", "points",
                "points_spent", "regain_points", "spend_points", "gain_points",
                "spend_shrouds", "transfer_points",
                # Banking points *into an item* rather than spending them,
                # and the third way an augment gets paid for. One family:
                # `store_points` puts them in, `stored_points` reads the
                # balance, `spend_stored` takes them out, and `augment_paid`
                # is the clause that says this use needs no points at all.
                "store_points", "stored_points", "spend_stored",
                "augment_paid",
            ]),
            ("charges and per-day uses", [
                "ammunition", "charge_left",
                # Beside `per_day_left` because it is the same scope and the
                # same reader: both answer a question about the *day*, not
                # the fight. `cf:artificer-f0` reads them together -- its
                # allowance is the printed 1 plus one per milestone. #666.
                "milestone",
                "per_day_left",
                # `c.regain_power` beside `restore_use` because they are
                # the same territory from two directions: that one is
                # handed the ref and gives back every use, this one is
                # handed a usage and picks. #978.
                "regain_power", "restore_charge",
                # Beside `spend_per_day`, which it mirrors over the same
                # `Powers.per_day` dict, rather than beside the two
                # `restore_*` above it -- those are a per-encounter charge
                # and a row's own use, and a reader looking for the daily
                # counter needs the pair together.
                "restore_per_day",
                # The three shapes four cards print for a recharge roll:
                # a bonus, a roll-twice-take-lower, and a refusal. Read by
                # `actions.recharge`, which consulted no modifier before.
                "cannot_recharge", "recharge_bonus",
                "restore_use", "spend_charge", "spend_per_day",
                # `c.more_uses` here and not beside the `restore_*` pair,
                # which is the distinction worth keeping: those hand back a
                # use already spent, this raises the **ceiling** for the
                # rest of the encounter. `restore_use` on a row with one
                # use gives one more now; `more_uses` gives one more
                # always. Seventeen class-feature rows print the second
                # and carried a marker for it. #642.
                "more_uses",
                # **Beside `more_uses` because they are the two halves
                # of one printed sentence** -- `cf:vampire-f13` raises the
                # allowance and caps it at one a turn, and the cap had no
                # carrier because `Power.once_per_round` is a header field
                # on the shared row. `#1713`.
                "once_per_round",
                # **Its sibling, and the pair is the whole of `#1713`'s
                # second half.** A separate set rather than a widened one:
                # `once_per_round` is a header field 353 rows declare
                # (measured 2026-12-02, not the "seventeen" its own
                # docstring claimed), so loosening it would have bought
                # one card the right answer at the cost of all of them. Keyed on the initiative slot
                # -- Camille's ruling is that a row printed "once per
                # turn" may be used again on somebody else's turn, which
                # the round key refused.
                "once_per_turn",
                # Its printed direction, and the same write underneath --
                # one implementation of the allowance, two call sites that
                # read like their cards. `more_uses` refused anything
                # `<= 0`, so *"you lose one use of your p12668 power"* was
                # unwritable in the one verb that writes an allowance.
                # Three feats buy a chosen power with it.
                "fewer_uses",
                # **Beside `more_uses` because it is the one verb somebody
                # looking for `more_uses` will reach for by mistake, and
                # the other way round.** Two allowances with two readers:
                # `more_uses` raises a row's own printed ceiling, read in
                # `dsl.usable`; this raises the allowance a *grant* laid
                # over it, counted in `Powers.granted_uses`. A borrowed
                # at-will has no printed ceiling to raise, so `more_uses`
                # on one returns a bigger number and changes nothing --
                # measured, and `drivers.raised_grant_allowance` holds it.
                "raise_grant",
                # The read beside those two writers. It answers only about
                # a **grant's** allowance -- `dsl.usable` is what says
                # whether a row may be used at all -- and it exists
                # because a card naming a grant's use as a *price* has to
                # know the price is payable before it charges anything
                # else. `f3045` pays two costs and would otherwise spend
                # a day for nothing.
                "grant_left",
            ]),
            # `c.once_per_board` is here beside `payment_window` because it
            # answers the same kind of question -- how often may this pay --
            # over the one window that is not a turn or a round. The near
            # misses are worth naming: `c.latch`/`c.latched` are the
            # *payout* pair and are filed under conditions, and `c.first`
            # guards a line within a single use and is under "who and
            # where". Three verbs with "once" in their meaning on three
            # different shelves is exactly what this file exists to answer.
            ("actions and turns", [
                "action_point", "action_points", "end_turn", "extra_action",
                "acts_at", "extra_turn", "grant_action", "grant_action_point",
                # **Beside `grant_action` because it is its mirror**, and
                # the only verb here that takes an action *away*. The
                # others in this group hand one out or end a turn; an
                # author holding *"X spends a minor action to ..."* should
                # find it next to the thing it reverses. #1227.
                "spend_action",
                "initiative", "once_per_board", "payment_window",
                "swap_initiative",
            ]),
            # `c.recall_weapon` sits with `draw` and `stow` rather than
            # under movement, which is the other plausible shelf: it is
            # about where a weapon is, not where a creature is, and
            # `actions._picking_up` -- the adjacency version of the same
            # question -- is what it was written against. #736.
            ("cards and carried things", [
                # The four poison-dose readers sit here rather than beside
                # `apply_poison` under damage, and the distinction is the
                # same one `recall_weapon` is here for: these are about
                # **what is in the pack**, where `apply_poison` is about
                # the blow it rides. A row asking "do I possess a poison"
                # wants this shelf. #1452.
                "doses", "spend_dose", "store_dose", "stored_dose",
                "draw", "draws_free", "give", "loads_free", "recall_weapon",
                # The floor rather than the belt, and the comment four
                # lines up is about exactly this: `actions._picking_up`
                # charges a minor from your own square, where the printed
                # free action reaches one further. #736, p9344.
                "pick_up",
                "stow",
                # The shelf above is "where the thing is"; this is the one
                # arrangement where putting it down does **not** stop it
                # working. `stow` and `equipment.unequip` both unwind what
                # the item laid, which is what they are for, so neither
                # could say it. #1475, i1321x1.
                "leave_hanging",
                # Not "where the thing is" but **how many of a printed
                # group** the creature has, which is the one question the
                # four above cannot be composed into: a set spans slots.
                # #1479.
                "item_set",
            ]),
        ],
    },
    "rows": {
        "title": "Other rows, and choices",
        "blurb": (
            "Handing a row over, taking one away, replacing a clause, and "
            "asking somebody to pick."
        ),
        "sections": [
            ("granting and spending a row", [
                "borrow_row", "borrowed_rows", "expend_row", "expended",
                # `use_stored` is beside the two verbs it completes:
                # `store_row` puts a row into an object and
                # `stored_row` reads the ref back, and until #1233
                # nothing fired one. Somebody looking for any of the
                # three wants all three.
                "conjure_weapon",
                "grant_armor",
                # Beside `grant_row` because both hand a creature
                # something it did not have, and next to nothing else:
                # `Gear.armour` is one word, so donning is a swap plus the
                # AC difference `chargen` baked in and nothing recomputes.
                # `c.destroy`'s armour branch is this verb backwards. #1341.
                "grant_row", "recast", "spellbook", "store_row",
                "stored_row", "use_stored",
                "unspent", "use_power", "use_on_a_foe",
                "used",
            ]),
            ("changing what a row does", [
                "branch", "instead_of", "instead_of_now", "pass_on",
                "pre_empt", "prepare", "rider", "substitutions", "swap",
                "variant",
            ]),
            ("asking", ["choose", "pick", "choose_amount", "declare", "may",
                        "note", "whom"]),
        ],
    },
    "gates": {
        "title": "Gates -- the `when=` context",
        "blurb": (
            "Almost every modifier takes `when=lambda ctx: ...`. This is the "
            "whole vocabulary a gate may read."
        ),
        "sections": [],
    },
}

#: Every key a `when=` gate may read, and where it comes from.
#:
#: **A ctx is a plain dict, so an unknown key is not an error** -- the gate
#: is just never true, the row lays its effect, and `audit` credits it with
#: having done something. That is the "silently false" shape the engine
#: component file names, and `m5788a0` is the live case: its whole card is
#: "ignores all other effects" of a Will attack, it reads `ctx["vs"]`, and
#: nothing writes that key, so the immunity has never applied once (#591).
#:
#: So this is a **deny-by-default list**, the discipline `c.bonus(once=)`
#: already uses after five keys were silently mis-spent. Adding a key here
#: is one line; mis-spelling one in a row is a failure.
#:
#: Only the read direction is gated. The engine writes ~147 dict keys and
#: most of those dicts are not ctxs, so gating "written but unlisted" would
#: be noise -- and it is the read that goes wrong.
CTX_KEYS: dict[str, str] = {
    "ability": "which ability scored the roll.",
    "action_point": "was an action point spent on this.",
    "actor": "whoever is acting, on a ctx built from a non-attack event.",
    "advantage": "did the attack have combat advantage.",
    "ammo": "the ammunition used.",
    "marker": (
        "the creature trying to lay a mark, on the context `Cast.mark` "
        "builds to ask whether it is allowed to. Beside `target`, which "
        "is the creature it is trying to mark.\n\n"
        "Two keys rather than one because all four printed lines "
        "forbidding a mark differ on *whom* it may not mark, and two of "
        "them scope it to a creature other than the caster -- "
        "`m115917a0` reads the marker's own enemies and `m4471a3` names "
        "the monster that hit it. A gate handed only the target could "
        "write neither. `Cast.cannot_mark` is the writer. #1312."),
    "arena_alt": (
        "the OTHER arena weapons, as context substitutions -- a tuple of "
        "`{weapon, group}` dicts, empty for every creature that has not "
        "selected a pair and for every swing with something else.\n\n"
        "Not a key a gate reads. It is read by `Mod.applies`, which "
        "re-asks a **failed** feat-kind gate on an attack or damage roll "
        "with each substitution laid over the context -- which is how "
        "`cf:fighter-weaponmaster-f3s0`'s printed *\"any of your feats "
        "that grant feat bonuses to attack rolls or damage rolls with one "
        "of your arena weapons apply to your other arena weapon as "
        "well\"* reaches a `when=` predicate written inside another "
        "feat's body. Nothing can reach into another row's predicate to "
        "widen it, so the widening happens where the predicate is read.\n\n"
        "Written by `resolve._arena_alts` off `Gear.arena`, into both the "
        "attack context and the damage context. #1276."),
    "purpose": (
        "what the skill check was FOR. THREE callers say, and this "
        "listed one: `movement.walk` passes \"swim\", "
        "`suffocation.check` passes \"suffocation\" (#1115) and "
        "`actions` passes `FEINT_PURPOSE` -- which was already true "
        "when the entry claimed \"nothing else says anything "
        "today\". Written by `skills.modifier`, off "
        "`SkillCheck.purpose`, which `skills.check` sets from its "
        "own argument. #1111.\n\n"
        "It is the ONE narrowing three printed clauses need and "
        "could not have: `i2746x1`'s +2 to Athletics *made to swim* "
        "and its +2 to Endurance *made to hold your breath* -- both "
        "written now -- and a +5 to Perception *made to find hidden "
        "creatures* (`p13783:augment1`), which still waits. Laying "
        "any of them flat is a row stronger than its card. The "
        "attribute was announced on the event before this, so a row "
        "WATCHING a resolved check could read it (`f946`, on a Bluff "
        "made to feint) while a STANDING bonus could not -- the "
        "context is what `Mods.total` is handed and the key was not "
        "in it.\n\n"
        'Empty for every caller that does not say, so a gate asking '
        "for a purpose is False on an ordinary check rather than "
        "absent from the context."
    ),
    "among": "the set a choice was made from.",
    "as_": "the action it is being taken as.",
    "attacker": "who is swinging. `target` is who it lands on.",
    "branch": "which half of a melee-or-ranged row is in use.",
    "by_attack": (
        "did an attack deal it, as against a burn or a zone. A resistance's gate only."
    ),
    "charge": "is this use a charge.",
    "conditions": "the conditions in play for this read.",
    "crit": "was it a critical hit.",
    "dtype": "the damage type of this blow.",
    "dtypes": "every type of a blow that is several at once.",
    "effect": "the effect being asked about.",
    "from_attack": "did this come out of an attack.",
    "granted_by": "who handed this creature the attack, or -1.",
    "instinctive": (
        "is a summon swinging on its own Instinctive Effect, rather "
        "than on a command its owner paid an action for. The two are "
        "identical in `power`, `granted_by` and `granted_via`, so this "
        "is the only thing that separates them."
    ),
    "granted_via": (
        "the ref of the row that handed it over -- an attack, or "
        "since #672 a **saving throw**. `Cast.save` writes it from "
        "its own `ref`, the way `Effect.by` does, and it is empty "
        "for the ordinary end-of-turn throw nobody granted."
    ),
    "group": (
        "the `Weapon.group` of the weapon this swing went through, `\"\"` "
        "for a swing through no weapon -- which is every implement "
        "power.\n\n"
        "Both this and `weapon` below, because a card names one weapon as "
        "often as a family. `hand` answers a DIFFERENT question -- which "
        "of two **held** weapons swung -- so a trait requiring the off "
        "hand to be empty never sees a swing stamped `\"off\"`, which is "
        "`cf:fighter-weaponmaster-f3s2`'s worked case: it prints a bonus "
        "to *unarmed* attacks and the group is how an unarmed swing is "
        "told from an armed one.\n\n"
        "Written by `resolve._group_of`, which looks it up on the "
        "attacker rather than taking it from the call site -- "
        "`Gear.weapons` holds per-character `replace(w)` copies, so it "
        "reads whatever `c.improvised` or `c.weapon_group` has done to "
        "the weapon. On the damage context too since #1276. #1276."),
    "finisher": (
        "is this blow a COUP DE GRACE, as opposed to any other "
        "critical.\n\n"
        "`Cast.coup_de_grace` rolls the finisher through an ordinary "
        "`strike` and then sets `critical`, so by the time the damage is "
        "rolled the two look identical. Stamped on `AttackResult` by that "
        "strike and carried into the damage context by "
        "`resolve.deal_damage`.\n\n"
        "**Not `crit` plus a helpless target**, which is the shortcut a "
        "row would otherwise be written as: a lucky natural 20 against a "
        "helpless creature is both of those and is not a coup de grace, "
        "which is a standard action somebody chose to take. `f2071` "
        "prints *\"you deliver a coup de grace ... 1[W] extra damage\"*."),
    "hand": "which hand the weapon is in.",
    "how": "the kind of forced movement -- push, pull, slide.",
    "implement": (
        "the implement ref this attack was made through, `\"\"` for any "
        "attack that was not an implement power or whose wielder holds "
        "none.\n\n"
        "The counterpart to `weapon`/`group`, and it exists because those "
        "two are set only by a **weapon** attack and are empty for every "
        "implement power -- which left *\"attacks made with the "
        "implement\"* and *\"an attack power using this rod\"* with "
        "nothing to read. Written by `resolve._implement_for` onto both "
        "the attack context and the damage context, because a card naming "
        "what the attack was made with names it on both halves of the "
        "same sentence; six of the thirteen superior-implement properties "
        "are damage riders. #1609."),
    "ignore_cover": (
        "was this swing told to ignore cover OUTRIGHT, as an argument to "
        "`c.strike` rather than through a standing waiver.\n\n"
        "Distinct from asking whether cover was waived, which is "
        "`query.cover_waived` and reads `Mods` -- this is the caller's "
        "own flag, and a gate wanting the effective answer wants the "
        "reader instead.\n\n"
        "In the context because `Cast.reroll_attack` recomputes the "
        "situational half against this same dict and has to pass the "
        "value the first roll used: a difference taken with it False, "
        "over a swing resolved with it True, hands the reroll back a "
        "cover penalty that was never charged. `f2849` is the row that "
        "needed the recompute."),
    "keywords": "the keywords of the row or effect being asked about.",
    # **`kind` was one key over four unrelated vocabularies** -- a range
    # shape, a kind of movement, a kind of roll, and absent -- and from a
    # gate alone there was no way to tell which was meant. The sets do not
    # overlap, so a gate written against the wrong one is silently False for
    # the life of the row, and `lint._unknown_context_keys` could not catch
    # it because the key was legal in all four. It cost a wrong bug report
    # and three hours (#547). Split, so a gate says which question it asks
    # and this registry can refuse the rest. #639.
    "move_kind": (
        "how a creature moved -- `walk` `shift` `teleport` `push` `pull` "
        "`slide` `charge` `run`. Written by `Cast.does_not_provoke`'s "
        "window off `Moved.kind_`, and by `Cast._extra_every`. The event "
        "field keeps the trailing underscore because a field named `kind` "
        "shadows `Event.kind`."
    ),
    "range_kind": (
        "the shape of the attack -- `Range.kind` verbatim: `melee` "
        "`ranged` `close_burst` `close_blast` `area_burst` `wall`. Written "
        "by `dsl`'s stretch and reshape gates and by `resolve`'s ranged "
        "pass. Not the same key as `reach`, which `resolve` writes from "
        "`_reach_kind` on an attack's own context -- two spellings of a "
        "near-identical fact, left apart because they are written by "
        "different passes and read by different gates."
    ),
    "roll_kind": (
        "which kind of roll is being changed -- `attack` `check` `save`. "
        "Written by `p6186`, the one row that boosts whatever triggered it, "
        "and read by the three rows that narrow its die to an attack roll. "
        "Not `Cast.boost_roll`'s `kind=`, which is a parameter and a filter."
    ),
    "label": "the label of the effect being asked about.",
    "mode": "the movement mode in use.",
    "mover": "who is trying to enter a square. `movement.may_enter`.",
    "natural": (
        "the d20 face of the check being resolved. Written by "
        "`skills.check` and `skills.ability_check` from inside their "
        "resolve callbacks, so it is **absent on a standalone read** of "
        "`skills.modifier` -- which is the right way round: a gate on the "
        "face is a contingency on a die that has not been thrown. It is "
        "the paying half of `CheckDeclared`, where the calling half "
        "happens. #693."
    ),
    "occupant": "who is standing in it. The other half of `mover`.",
    "gap": (
        "what sort of hole a blocking square has -- \"door\", \"cracked "
        "window\". Read by `movement._may_squeeze` off `Grid.porous`, so a "
        "card naming one sort is a predicate on one mechanism rather than a "
        "second mechanism. #674."
    ),
    "ongoing": "is this ongoing damage rather than a blow.",
    "opportunity": "is this an opportunity attack.",
    "power": "the ref of the row doing this. The commonest gate.",
    "ranged": "was it a ranged attack.",
    "reach": "the shape of the attack -- `Range.kind` verbatim.",
    "reroll_by": "the ref of whatever asked for the reroll.",
    "holder": "who holds the creature trying to get out of a grab: `escape.attempt`.",
    "skill": "the skill being checked, lowercased.",
    "by": (
        "the **ref that opened the opportunity window**, on the ctx "
        "`c.no_provoke(when=)` is handed -- not on an attack ctx. `\"\"` "
        "when a *move* opened it, the same convention `provoked_by` uses "
        "and what lets a row tell the two apart.\n\n"
        "The same datum as `provoked_by` below, reached the same way and "
        "deliberately **not** the same key: these are two different "
        "contexts. `provoked_by` is on the ctx `resolve.attack` builds for "
        "the swing coming *through* the window; this is on the ctx the "
        "veto is asked *before* the window stands. Written by "
        "`Cast.no_provoke`'s veto off `getattr(ev, \"by\", \"\")`, which "
        "`dsl.use` sets as a plain attribute after construction -- "
        "`OpportunityWindow` has no such field, the way `Hit` has no "
        "`among` field.\n\n"
        "Added for `arms.i468x1`, *\"you do not provoke opportunity "
        "attacks for making ranged or area attacks with alchemical "
        "items\"*: the ctx carried `why`, which is the same fact as prose "
        "(`\"i1564p1 is a ranged power\"`), and reading a ref back out of "
        "a sentence is the fragile shape this file exists to prevent. "
        "#1233."
    ),
    "dest": (
        "**where a move is asking to END**, on the ctx a kind-wide move "
        "extension's `when=` is handed -- and on no other. A `Square`, or "
        "`None` when the reach is being asked without a destination in "
        "mind.\n\n"
        "`Powers.extra_squares`' own note promised this before it existed: "
        "*\"`when` is a context predicate so 'if it ends beside a shrouded "
        "enemy' is sayable\"*. It was not, because the budget is read "
        "before the destination is chosen. `Cast.teleport` now searches out "
        "to the widest any extension could give and re-asks "
        "`Cast._extra_every` per candidate square with that square as "
        "`dest`, so the promise holds and `f2921` is an ordinary `when=`.\n\n"
        "**`None` is the load-bearing value.** A gate reading it must "
        "refuse, because that reading is the *unconditional* reach -- and "
        "if a destination-gated extension counted there, every one of the "
        "528 rows calling `c.teleport` would be longer. "
        "`drivers.reach_per_square` plants exactly that."
    ),
    "on": (
        "**who the defence bonus is being laid on** -- on the ctx a "
        "`c.raise_defence_bonus(when=)` gate is handed, and on no other. "
        "Written by `Cast._defence_raise`, beside `what`, `kind`, `power` "
        "and `by`.\n\n"
        "`f2074`'s gate is the printed *\"to you\"*: a rogue power of "
        "this character's that buffs an **ally's** defence is not that "
        "feat, and without this key the raise would pay on either. The "
        "key existed in the engine and not in this list, so the gate was "
        "reported dead while working -- found only once an earlier pass "
        "of this instrument stopped failing above it. #1503."
    ),
    "kind": (
        "**which kind of movement is asking to enter the square** -- on "
        "the ctx a `c.may_enter(when=)` veto is handed, and on no other. "
        "One of `walk`, `shift`, `run`, `charge`, `teleport`; written by "
        "`movement._clear`'s `move={...}` beside `squares` and `by`.\n\n"
        "Beside `squares` rather than folded into it because the two "
        "printed shapes ask different questions of one step: *\"you can "
        "shift through an enemy's space\"* is about the kind, and *\"you "
        "can move through on a move of 3 or more\"* is about the budget. "
        "A gate handed one could not write the other.\n\n"
        "**The hazard this entry exists against**: a ctx is a plain dict, "
        "so before `move=` was merged in, a gate reading `ctx['kind']` "
        "was False on every step and the row did nothing -- which is this "
        "key's whole reason for being named here rather than left to be "
        "rediscovered."
    ),
    "squares": (
        "**how many squares the movement has to spend**, on the same "
        "`c.may_enter(when=)` ctx as `kind` and written by the same "
        "`move={...}`. The budget the step is being paid out of, not the "
        "distance already covered.\n\n"
        "See `kind` above for why both are carried."
    ),
    "provoked_by": (
        "the **ref that opened the opportunity window** this swing is "
        "coming through, and `\"\"` when a *move* opened it, because a move "
        "is not a row. Written by `resolve.attack` off `World.provocation`, "
        "which `c.provoke`, `dsl._survive_provoking` and `movement.step` "
        "each park their window on for the duration of its emit. Read only "
        "when `opportunity` is true, so an ordinary attack cannot inherit "
        "one. #880."
    ),
    "provoked_kind": (
        "how the provoker was moving when it opened the window -- "
        "`movement.step`'s own `walk` / `shift` / `charge` -- and `\"\"` "
        "when a row rather than a move opened it. **The absence is the "
        "signal**: it is what lets \"provoked by this movement\" be told "
        "from \"provoked by using a ranged power\", which `opportunity` "
        "alone could not. #301 put it on the event, #880 carried it here."
    ),
    "provoked_mode": "how the provoker was travelling -- walk, fly, swim, "
                     "burrow. #880.",
    "provoked_reach": (
        "the **provoking** row's `Range.kind`, in `reach`'s own vocabulary, "
        "so \"an opportunity attack you provoke when using a ranged or an "
        "area power\" is one gate. Narrower than `provoked_by` being "
        "non-empty, which means only that *some* row opened the window -- "
        "`c.provoke` opens one for arbitrary rows. #880."
    ),
    "provoked_weapon": (
        "which **magic items were in the provoker's hand** when the "
        "window opened, as a frozenset of item refs. Two cards narrow on "
        "it -- \"opportunity attacks provoked by making a ranged attack "
        "with **this weapon**\" and \"when you use a sorcerer ranged or "
        "area attack power **through this dagger**\".\n\n"
        "A **set and not one ref**, because the weapon of record is a "
        "parameter to `resolve.attack` and is decided when the attack "
        "rolls -- strictly later than the use that opens the window. So "
        "this says \"in hand at that moment\" and a row asks whether "
        "its own item is among them: exact for a character holding one "
        "magic implement, wider than print by one case for a character "
        "holding two.\n\n"
        "`dsl._survive_provoking` records it on the window and "
        "`resolve.attack` carries it here and onto the `Hit`, beside "
        "`provoked_by`, because a trigger has no ctx. Empty when a move "
        "opened the window, so a gate narrowing on it fails closed. #880."
    ),
    "origin": (
        "the squares this swing comes **from**, as a frozenset. Not the "
        "attacker's square: a ranged attack's origin moves with "
        "`c.cast_from` or `c.cast_from_square`, and an area power's is the "
        "square it was **placed** at, which may hold no creature at all.\n\n"
        "A set because an origin can be several squares -- a Large "
        "creature's footprint, or a shaman with two spirits lending at "
        "once. Empty when the caller said nothing, so a gate narrowing on "
        "it should fail closed rather than grant on a guess. "
        "`Cast._origin_squares` is what fills it; `p16653` reads it for "
        "\"against attacks that originate outside the zone\"."
    ),
    "source": "who laid the effect.",
    "target": "who it lands on. The commonest key in the tree.",
    "weapon": (
        "which weapon this swing went through, by ref, `\"\"` for a swing "
        "through none. See `group` above for why both: a card names one "
        "weapon as often as a family, the same reason `query.holding` "
        "matches a ref and a group.\n\n"
        "Written by `resolve.attack` off its own `weapon=` argument, "
        "which `Cast.attack` fills from `_swung_weapon` -- and that "
        "returns `\"\"` unless the **declared row** carries the weapon "
        "keyword, so an implement power stamps nothing. On the damage "
        "context too since #1276: `deal_damage` had taken the parameter "
        "all along and never put it there. #1276."),
    "when_": (
        "where in the turn a saving throw was taken -- `\"end\"` for the "
        "ordinary one, `\"early\"` for one moved or granted at the start. "
        "Written by `Effects.save` and `Cast.save`, which take it as a "
        "keyword. Named with the trailing underscore for `Event.kind`'s "
        "reason: a field called `when` shadows the property `wire()` puts "
        "in every replay envelope. #671."
    ),
    "why": "the reason recorded for this.",
    "walked": "who just moved, when a hidden creature is looked at again. #2671.",
}

#: Gates reading a key that is not in `CTX_KEYS`, named with the issue that
#: covers each. **A stale entry is a failure**, the discipline `DEFERRED` and
#: `todo.py` both apply: if the row is fixed, the entry is dead weight.
#:
#: These are not waivers. Each one is a row that does nothing, left named
#: rather than quietly fixed because the repair is a judgement about the row
#: and this is a lookup change.
#: **Empty, and that is the point.** It held one entry for the whole of its
#: life -- `m5788a0`'s immunity, gated on a key nothing writes, so the
#: immunity never applied once. #591 is closed: the row asks the power the
#: context *does* name, and the staleness check below is what made the
#: allowance expire rather than outlive the repair.
KNOWN_DEAD: dict[tuple[str, str], str] = {}

#: Vocabularies that are not `Cast` members but that a row reaches for in the
#: same breath, printed at the foot of the category they belong to.
ENUMS = {
    "conditions": [("Condition", "combat_engine.engine.types"),
                   ("When", "combat_engine.engine.durations")],
    "damage": [("DamageType", "combat_engine.engine.types")],
    "attacking": [("Defense", "combat_engine.engine.types")],
}


#: **The other half of what a row calls, and it was not here.**
#:
#: `CATEGORIES` above covers `Cast` -- every verb a body invokes. It covers
#: nothing else, and `query.py` is the second half: 75 public functions, 432
#: content files importing from it, 51 distinct names imported. An author
#: asking "does a reader for this exist" got a complete answer for `Cast`
#: and no answer at all for the readers.
#:
#: That cost three families in one session (#648):
#:
#: * `f1296` was marked *"nothing asks what cover a creature has"*;
#:   `query.cover_between` had been that reader the whole time, and the
#:   symbol it shared stood over five rows wanting two opposite things.
#: * `query.moved_this_turn` was filed as a missing reader when
#:   `query.since_turn_began` already bounds exactly that window -- and that
#:   function's own docstring says 21 content helpers were consolidated into
#:   it, so the facility was not merely present but advertised.
#: * `c.save_order()`'s keyword halves were already writable off the context
#:   `Durations.save` builds, and nothing said so.
#:
#: Same shape as `CATEGORIES`, rendered as `query.name(...)` rather than
#: `c.name(...)`, and under the same two gates: a function in no section
#: fails the check, and a section naming a function `query.py` no longer has
#: fails it too.
READERS: dict[str, list[str]] = {
    # `feat_categories` and `feats_of` are here with `race_of` and
    # `printed_kinds` for the same reason: all four answer *what this
    # character is*, off the build rather than off the board. #692.
    "who, and whose side": [
        "active", "alive", "allies", "combatants", "conscious", "creatures",
        "enemies", "mind", "quarry", "feat_categories", "feats_of", "is_", "is_conjuration",
        "provoked_by_allies",
        "alignment", "evil_at",
        # `lends` is here with `team` and `race_of` and not under a
        # defences or a skills heading: it answers *whose numbers this
        # creature uses*, which is a fact about the creature rather than
        # about either mechanism -- and it is read by both. #1341.
        "lends",
        "is_minion", "is_trap", "kind_waived", "kinds_of", "level_term",
        "living",
        "on_build",
        # `build_choice` beside `on_build` for the obvious reason: same
        # subject, opposite direction. `on_build` confirms a leg the
        # caller names, `build_choice` returns the value under a
        # `key:value` entry -- which is the only way a row can learn
        # which second race or which multiclass a character was dealt.
        "build_choice",
        "printed_kinds",
        # `is_summoned` is here with `race_of` and `feats_of` for the same
        # reason the comment above gives: it answers *what this creature
        # is* -- where it came from -- rather than where it stands or what
        # it can do. #1218.
        "is_summoned",
        "race_of", "race_sizes", "race_skills", "races_sized", "scenery",
        "stat_block", "targetable", "team",
        # **`off_the_board` beside `targetable`, which is its one
        # reader.** `#1329`: *"removed from play"* is a fact about
        # whether the creature is on the board at all, which is the same
        # question `targetable`, `combatants` and `creatures` are three
        # cuts of -- and the reason it is a reader rather than a
        # condition test is that two cards could reach the state by
        # different words.
        "off_the_board",
        # Beside `combatants` and `creatures`, which are the other two cuts
        # of the same question -- the target pool, the win condition and
        # now the initiative roster. #956.
        "turn_takers",
        # **Here rather than beside `block_categories`**, which is the
        # choice that one's own note is about. The three clauses these
        # serve pay out in three different places -- a defence bonus, an
        # attack bonus, a resistance -- so no clause-side section holds
        # them; what they share is answering what the *creature* has, like
        # `feats_of` and `race_of` above. `set_of` takes the ENTRY ref,
        # never the block's. #1479.
        "set_items_on", "set_of",
        # **Beside those two for their own reason**: it answers what the
        # creature wears *and qualifies for*, which is one question about
        # the creature rather than one about any clause. Gated on holding
        # the trait rather than on matching the race -- a component worn
        # without the trait earns nothing, and the trait is what the page
        # names. #1585.
        "trait_gated_worn",
        # The **Requirement** reader for a swallow's capacity: `requires=`
        # is handed `(world, eid)` and has no `Cast`, so `c.swallowed_by`
        # cannot serve it. Here rather than with the conditions because
        # the question is "what does this creature hold", like `feats_of`
        # and `race_of` above. #1489.
        "inside_count",
    ],
    "where, and how far": [
        # `terrain` is not a distance, and it is here because it is the one
        # question about *where the fight is* rather than where anybody
        # stands in it -- "is this fight underwater". A section of its own
        # would hold one entry. #1209.
        "adjacent", "charging",
        # What it stands on: a question about its squares. #2066.
        "surface",
        # **`spared_count` is a question about squares, not about damage**,
        # which is why it sits here rather than under attacking: it answers
        # "how many squares came out of this blast", and the 2-per-square
        # payout is the caller's arithmetic. `#1601`.
        "spared_count",
        # **A distance question, which is why it sits here.** "Who
        # threatens this creature" walks each enemy's reach rather than
        # the ring beside it -- `c.threatens(2)` exists, so adjacency is
        # the wrong answer -- and it is the set a printed "provokes
        # opportunity attacks" means when it names nobody. #1341.
        "threatened_by", "distance_between", "has_running_start", "no_action_points",
        # `lift_limit` and `drag_limit` are here and not under a section of
        # their own: they are PHB p223's one rule in two of its three
        # numbers, and the question they answer is about *weight* rather
        # than distance -- but a section holding two entries is what the
        # `terrain` note above already declined. #1307.
        "drag_limit", "lift_limit",
        "hindering_at",
        # Beside the ground readers because it is the same kind of
        # question -- what the printed table holds, asked of the board
        # rather than of a creature. `c.conjure_weapon` offers these
        # shapes where a card prints none. #1341.
        "conjurable_weapons",
        # Beside `hindering_at` because they are the pair of questions
        # about what the ground costs a mover: that one is "is this square
        # forbidden", this one "does this creature pay for rough going at
        # all". `p13701` has to ask the second **before** granting the
        # exemption itself, which is why the reader is public. #1341.
        "ignores_difficult", "kept_away_from", "leash_of", "line_of_effect",
        "line_of_sight", "sees_square", "sight_squares",
        # Beside `sight_squares` because they are the pair and the same
        # sentence -- "its own squares, unless something lent it one" --
        # asked of two different things. That one answers where sight is
        # traced from, this one where a HAND arrives, and they are
        # separate because one card lends each and none lends both:
        # `i3221p1`'s gauntlet reaches without seeing. The two printed
        # actions done with your hands read it -- `actions._disabling`
        # and `actions._touching`. #1597.
        "hand_squares",
        "moved_this_action", "provoked_by_moving", "moving_as", "openings_drawn", "on_the_ground",
        "is_gone",
        # **A question about a ROW, not a creature**, and it sits here
        # because the thing it is about is movement: "does using this
        # power let its user move". Read off the row's body as an `ast`
        # walk, since no `Power` field says it. `f2791` is the caller.
        "power_moves",
        # **Beside `power_moves` and not under conditions**, because the
        # two are the pair: both answer a question about a *row* by
        # reading its **body** with an `ast` walk, since no `Power` field
        # says either thing. Somebody who finds one should find the other
        # -- the technique is the reusable part, and `#1093` is where it
        # comes from. This one answers "which conditions would this
        # attack apply", which `resolve`'s attack context carries for
        # `f2364` and `f2365`.
        "power_conditions",
        "prefers_range", "ran_this_action", "range_profile",
        "cut_off", "sealed", "speed", "squares",
        # **The footprint a creature earns by its OWN size**, which
        # `squares` deliberately is not: a rider answers its mount's
        # squares there, because every question about its reach is
        # answered from the mount's footprint (`#1639`). A close
        # burst is the exception and reads this one, so a rider's
        # burst comes off the corner it occupies rather than off the
        # whole mount.
        "own_squares",
        "telepathy_of", "terrain",
        # **Beside `speed`, which is the question it is NOT.** `speed`
        # answers "how far does this creature move" -- the land budget,
        # and a flier's own speed when it has no land one, which is what
        # every budget in `actions.py` reads. `mode_speed` answers "how
        # far is its climb", one named mode at a time, which two rows
        # print and nothing could ask. Filed together because somebody
        # reaching for one will mean the other about half the time.
        "mode_speed",
    ],
    # **"seeing" is the common case, not the whole section.** `can_hear` is
    # here because it is the same question asked of a different sense, and
    # the alternative was a one-entry section; the two are not symmetric,
    # though, and that is deliberate rather than an oversight -- hearing is
    # not blocked by cover or concealment, so it reads DEAFENED and `sealed`
    # and nothing else. #1209.
    "seeing and being seen": [
        "blinded", "can_hear", "concealment_of", "cover_between",
        # **Two readers about a CHANGE rather than a state**, which is what
        # `f1296`'s printed clause turns on -- "if you move into an
        # obscured space or gain cover". Each reads the state function
        # beside it twice, through its `target_at=` override.
        "cover_gained_in_move", "obscurity_gained_in_move",
        "cover_granters",
        # `query.nearest_enemy` here beside `cover_between` because it is
        # the same kind of question -- what an attacker may pick -- and
        # `query.displaced_this_action` beside it because the one card
        # that asks about nearest asks it of a creature that has just
        # moved. Both landed with `#1253`'s wave and neither was placed.
        "nearest_enemy", "counts_as_nearest",
        # The three readers `#1390` added, beside the two above for the
        # same reason: all five answer "what may this attacker pick".
        # `nearest_creature` is the any-side sibling of `nearest_enemy`
        # -- 8 of the 11 compelled rows say *creature*, not enemy --
        # and `compelled_targets` is what `dsl.candidates` consults.
        "nearest_creature", "compelled_targets", "must_attack",
        "displaced_this_action",
        "concealment_cap", "concealment_waived", "cover_capped",
        "cover_waived",
        "has_sense", "hidden_from",
        "light_concealment",
        "light_level", "revealed", "sees_in", "sees_invisible",
        "sees_through",
        # `notices` is here with `revealed` and `hidden_from` for the same
        # reason: it answers *what this creature can see*, and the thing
        # it answers about is a region rather than a creature. One card
        # prints a Perception DC on a zone (`p13611`) and the default of 0
        # makes every other zone visible in one comparison. `#1382`.
        "notices",
        "sheltered_from", "sight_capped", "unseen_by",
        # `knowledge_skill` says WHICH skill identifies a creature and
        # `knowledge_dc` what it has to beat -- the printed
        # monster-knowledge table, which is not `dc.py`'s level bands.
        "knowledge_dc", "knowledge_skill",
        # `printed_kind` is the word at the TOP of a card -- Attack or
        # Utility -- which two printed lines filter on and no header field
        # carries.
        "printed_kind",
    ],
    # `difficulty` is here with `defence` because both answer "what number
    # does this have to beat". It is not about attacking, and no section was
    # a clean fit -- a skill-check DC is the only *non-combat* number in
    # this file -- so it goes beside the other target numbers rather than
    # earning a section of one.
    "attacking and defending": [
        "struck_with", "rolled_with",
        # **Not beside `feat_categories`, despite being its sibling in
        # code.** That one is in "who, and whose side" because it answers
        # what the *character* is; this answers what the *power* is, and
        # both of its readers are attack-side clauses -- "+2 to attack
        # rolls with alchemical items", "you do not provoke for making
        # ranged attacks with one". This page is organised by where an
        # author would look, and somebody writing either of those looks
        # here. #1233.
        "block_categories",
        "attack_penalty", "attack_rolls_twice",
        "can_flank", "deals_damage", "deals_half", "defence", "difficulty",
        "flanked_by", "flankers", "grants_ca", "grants_ca_beside",
        "has_combat_advantage",
        "shield_bonus", "takes_extra", "takes_half", "types_in", "types_of",
    ],
    "what a creature may do": [
        # `action_barred` sits beside `can_act` because it is the half of
        # it that `Powers.acts_despite` is only meaningful under -- "is
        # something imposing `cannot_act` right now". Lifted out of
        # `can_act` so that it, `actions.legal` and `dsl.usable` cannot
        # come to hold three opinions about when an allowance caps. #1686.
        "action_barred",
        # `barred_by` is the same question with the answer instead of a
        # boolean -- WHICH conditions are imposing `cannot_act`. A keyed
        # allowance has to compare against the set, where `action_barred`
        # only needs the bool. #1676.
        "barred_by",
        "can_act", "can_answer", "can_charge", "can_move", "can_react", "can_shift", "can_run",
        "can_walk", "free_swings", "may_attack", "refusals",
        "can_wield",
        "granted_actions", "hand_for_a_grab", "works_doors", "held_by", "holding", "holds_somebody",
        # Beside `holding`, which answers what is in the hand. These say which
        # of it made an attack, and a punch is made with none of it. #1953.
        "swung", "swung_by", "unused", "unused_by",
        # `immune_to` asks about a Condition or one named Keyword;
        # `immune_to_power` asks whether a whole class of power may touch
        # this creature, which is the printed "Immune poison".
        "immune_to", "immune_to_power", "saving_from", "saving_from_row",
        "may_ride", "needs_loading", "ready_to_fire",
        # Whose movement a rider goes by, and the mount it sits on. #2598.
        "legs", "steed",
        "ready_to_throw", "rideable_by", "willing_mount",
    ],
    "what has already happened": [
        "attacked_since", "bloodied", "sees_bloodied", "damaged_since", "dropped_since",
        "hit_me_this_turn", "in_form", "in_the_shape_of", "granted_amount", "lingers",
        "mimicking",
        "my_hits_this_turn", "my_misses_this_turn", "shaped",
        "area_struck_by",
        "attacked_during_own_turn",
        "resting",
        "since_turn_began", "turn_began_at", "since_turn_ended", "began_turn_bloodied",
        "surge_value",
        "taking_ongoing",
    ],
    "the companion": [
        "acting_independently", "familiar_active", "familiar_echoes",
        "familiar_of",
    ],
}

READING_BLURB = (
    "Readers in `combat_engine.engine.query`, which is the other half of "
    "what a row calls. Nothing here changes anything.\n\n"
    "**Check here before marking a row.** Three families in one session "
    "were marked as engine gaps when the reader already existed -- see "
    "#648. `since_turn_began` in particular bounds \"this creature's own "
    "turn so far\" and 21 content files had hand-rolled it."
)


def _readers() -> dict[str, Callable[..., object]]:
    """Every public function in `query.py`, by name.

    `o.__module__` is the filter that matters: `query.py` imports plenty of
    functions from its siblings, and re-exporting `movement.shares_space`
    here would claim it as a reader this document governs when
    `movement.py` owns it. Only what is defined in `query.py` is listed.
    """
    from combat_engine.engine import query as q

    # Typed `Callable`, not `object`. `_shape`'s note records `types.py`
    # being right to fail an `inspect.signature` call on an `object`, and
    # this function hit the same wall -- but here the answer is the honest
    # type rather than a `callable()` guard, because `isfunction` below has
    # already established it.
    # **A cached reader is not `inspect.isfunction`.**
    # `functools.lru_cache` returns a `_lru_cache_wrapper`, so
    # `query.printed_kinds` was invisible to this walk -- and therefore to
    # *both* gates below it, the orphan one and the stale one. It arrived
    # documented, was rendered nowhere, and `check.py` stayed green. The
    # gates were right; this function was not showing them the reader.
    out: dict[str, Callable[..., object]] = {}
    for n, o in vars(q).items():
        if n.startswith("_"):
            continue
        fn = inspect.unwrap(o) if hasattr(o, "__wrapped__") else o
        if inspect.isfunction(fn) and fn.__module__ == "combat_engine.engine.query":
            # The wrapper, not the unwrapped function: the signature a row
            # calls is the wrapper's, and `functools.wraps` makes the two
            # agree anyway.
            out[n] = o
    return out


def _render_reading(readers: dict[str, Callable[..., object]]) -> str:
    out = ["# Reading the board", "", READING_BLURB, ""]
    out += [
        "> Generated by `scripts/symbols.py`. Do not edit: `check.py` fails",
        "> when a committed file and the code disagree. `--write` rewrites it.",
        "",
    ]
    for heading, names in READERS.items():
        present = [n for n in names if n in readers]
        if not present:
            continue
        out += [f"## {heading}", ""]
        for name in sorted(present):
            fn = readers[name]
            try:
                sig = str(inspect.signature(fn))
            except (TypeError, ValueError):
                sig = "(...)"
            out.append(f"- `query.{name}{sig}`")
            out.append(f"  - {_one_line(fn)}")
        out.append("")
    return "\n".join(out).rstrip() + "\n"


def _members() -> dict[str, object]:
    """Every public member of `Cast`, by name.

    **Three kinds, and they must not be rendered alike.** `Cast` is a
    dataclass, so a field's *default value* sits in `vars(Cast)` beside the
    methods -- `charge: bool = False` arrives here as the bool `False`. The
    first draft of this file ran `inspect.getdoc` over that and published
    "c.charge -- Returns True when the argument is true", which is Python's
    docstring for `bool` and is worse than saying nothing.

    So fields are detected from `dataclasses.fields` and described from
    `vocab.CONTEXT`, which already documents them and is already guarded:
    `vocab._context` complains when `Cast` grows a field that `CONTEXT` does
    not name. The five fields with no default never appear in `vars` at all,
    which is the other half of why this cannot just read `vars`.
    """
    import dataclasses

    from combat_engine.engine.cast import Cast

    out: dict[str, object] = {
        n: m for n, m in vars(Cast).items() if not n.startswith("_")
    }
    for field in dataclasses.fields(Cast):
        if not field.name.startswith("_"):
            out[field.name] = _Field(field.name, field.type)
    return out


class _Field:
    """A dataclass field on `Cast`: state a body reads, never calls."""

    def __init__(self, name: str, annotation: object) -> None:
        self.name = name
        self.annotation = annotation


def _one_line(member: object) -> str:
    """The first line of a docstring, or a field's own description."""
    if isinstance(member, _Field):
        from vocab import CONTEXT

        return CONTEXT.get(member.name, "(not described in vocab.CONTEXT)")
    doc = inspect.getdoc(member) or ""
    first = next((ln.strip() for ln in doc.splitlines() if ln.strip()), "")
    return first or "(no docstring)"


def _shape(name: str, member: object) -> str:
    """`c.name(signature)` for a verb; the bare name for state.

    A reader has to be able to tell at a glance whether to call it, so a
    field is printed with its type and a property without parentheses.
    """
    if isinstance(member, _Field):
        return f"c.{name}: {member.annotation}"
    if isinstance(member, property):
        return f"c.{name}"
    # `callable` rather than a bare `try`, which `types.py` was right to
    # fail: `member` is `object` here, and `inspect.signature` wants
    # something callable. The `except` stays for a callable with no
    # readable signature -- a builtin, or a C slot wrapper.
    if not callable(member):
        return f"c.{name}"
    try:
        return f"c.{name}{inspect.signature(member)}"
    except (TypeError, ValueError):
        return f"c.{name}"


def _render(slug: str, spec: dict, members: dict[str, object]) -> str:
    out = [f"# {spec['title']}", "", spec["blurb"], ""]
    out += [
        "> Generated by `scripts/symbols.py`. Do not edit: `check.py` fails",
        "> when a committed file and the code disagree. `--write` rewrites it.",
        "",
    ]
    for heading, names in spec["sections"]:
        present = [n for n in names if n in members]
        if not present:
            continue
        if heading:
            out += [f"## {heading}", ""]
        for name in sorted(present):
            out.append(f"- `{_shape(name, members[name])}`")
            out.append(f"  - {_one_line(members[name])}")
        out.append("")
    for enum_name, module in ENUMS.get(slug, []):
        mod = __import__(module, fromlist=[enum_name])
        enum = getattr(mod, enum_name)
        out += [f"## `{enum_name}` ({len(list(enum))} members)", ""]
        out.append("  " + ", ".join(f"`{m.value}`" for m in enum))
        out.append("")
    out += EXTRA.get(slug, lambda: [])()
    out += _elsewhere(slug, members)
    return "\n".join(out).rstrip() + "\n"


#: **The near-misses, because getting the category right is not enough.**
#: Two of the four verbs this whole document was built to make findable
#: landed in a file the plan predicted wrong -- `c.grants_advantage` in
#: `modifiers` where Camille's own sketch puts combat advantage under
#: *conditions*, and `c.reroll_ones` in `modifiers` where an author writing
#: a damage clause looks in *attacking*.
#:
#: Moving either is the wrong fix: `grants_advantage` sits with
#: `gains_advantage`, `had_advantage` and `no_advantage`, which belong
#: together, and splitting that cluster trades one wrong guess for four. So
#: the first guess is made to cost **one line instead of a filed gap**.
#:
#: Keyed by the file an author *opens*; each entry is the verb and the file
#: it is really in. `main()` fails if a name here is not on `Cast` or is not
#: in the category it claims, so a later recategorisation turns this red
#: rather than leaving a pointer into nowhere.
SEE_ALSO: dict[str, list[tuple[str, str]]] = {
    "conditions": [
        ("grants_advantage", "modifiers"),
        ("gains_advantage", "modifiers"),
        ("invisible", "modifiers"),
        ("curse", "conditions"),
    ],
    "attacking": [
        ("reroll_ones", "modifiers"),
        ("reroll_attack", "modifiers"),
        ("reroll_damage", "modifiers"),
        ("ignore_resistance", "modifiers"),
        ("resist", "modifiers"),
        ("vulnerable", "modifiers"),
        ("attack_mod", "modifiers"),
    ],
    "movement": [
        ("extend_every", "movement"),
        ("cannot_shift", "conditions"),
        ("immobilized", "conditions"),
        ("slowed", "conditions"),
        # The pointer survives the rename. An author who has just written
        # `c.shift` and wants to ask whether it happened still looks here --
        # and the answer is that no such reader exists, because the engine
        # does not record it. `c.shaped` is the shapechange reader, and it
        # was called `c.shifted` until #595 precisely because the name drew
        # people to the wrong question.
        ("shaped", "effects"),
        ("hide", "modifiers"),
    ],
    "damage": [
        ("reroll_damage", "modifiers"),
        ("reroll_ones", "modifiers"),
        ("change_dice", "modifiers"),
        ("resist", "modifiers"),
        ("vulnerable", "modifiers"),
    ],
    "modifiers": [
        ("save", "conditions"),
        ("immune", "conditions"),
        ("ignore_condition", "conditions"),
    ],
}


def _elsewhere(slug: str, members: dict[str, object]) -> list[str]:
    """"You probably meant one of these, and it is in another file."""
    here = _placed_in(slug)
    # `members` rather than `here` decides what is printed: a pointer at a
    # verb `Cast` does not have is `main`'s failure to report, not a
    # `KeyError` here. `knock_prone` was exactly that -- invented while
    # writing the list, and the first run died rendering it instead of
    # naming it.
    away = [(n, f) for n, f in SEE_ALSO.get(slug, [])
            if n not in here and n in members]
    if not away:
        return []
    out = ["## not here -- look in another file", ""]
    for name, where in sorted(away):
        out.append(f"- `c.{name}` is in [`{where}.md`]({where}.md)"
                   f" -- {_one_line(members[name])}")
    out.append("")
    return out


def _modes() -> list[str]:
    """The movement **modes**, which are strings and not verbs.

    The distinction this section exists for: there is no `c.fly`. A mode is
    a key in `Speed.modes` with its own speed -- `{"fly": 8, "climb": 3}` --
    granted by `c.mode(name, speed)` and travelled with `c.move(at="fly")`.
    Read off the constants so the list cannot drift from the code that
    decides what falling and difficult terrain do about each one.
    """
    from combat_engine.engine.falling import AIRBORNE
    from combat_engine.engine.movement import OVERHEAD

    every = sorted(set(AIRBORNE) | set(OVERHEAD))
    return [
        "## movement modes -- strings, not verbs",
        "",
        "There is no `c.fly`. A mode is a key in `Speed.modes` with its own",
        "speed, granted by `c.mode(name, speed)` and travelled with",
        "`c.move(at=...)`. `c.moving_as(mode)` asks which one is in use.",
        "",
        "  " + ", ".join(f"`{m}`" for m in every),
        "",
        "- **leaves the ground, so it passes over whoever is standing in",
        "  the way** (`movement.OVERHEAD`): "
        + ", ".join(f"`{m}`" for m in sorted(OVERHEAD))
        + ". Teleport is not one of these -- it has no path to pass along,",
        "  so it has to arrive somewhere it fits.",
        "- **does not fall** (`falling.AIRBORNE`): "
        + ", ".join(f"`{m}`" for m in sorted(AIRBORNE))
        + ". Climbing counts: a creature on a wall is holding on, which is",
        "  the state an arrested fall leaves it in.",
        "",
        "The two sets are **not** nested and neither is 'airborne' in the",
        "English sense -- `burrow` leaves the ground and still falls;",
        "`climb` does not leave it and does not fall.",
        "",
    ]


def _ctx_keys() -> list[str]:
    """The `when=` context keys, and where each is written."""
    out = [
        "## `when=` context keys",
        "",
        "A gate is `when=lambda ctx: ...`. The ctx is a plain dict, so a key",
        "that is not written is not an error -- the gate is simply never",
        "true, and the row lays its effect and does nothing. `m5788a0` reads",
        "`ctx[\"vs\"]`, which nothing writes, so its immunity has never",
        "applied (#591). `symbols.py` refuses a key that is not listed here.",
        "",
    ]
    for key, note in sorted(CTX_KEYS.items()):
        out.append(f"- `ctx[{key!r}]` -- {note}")
    out.append("")
    return out


def _condition_writers() -> list[str]:
    """Which `Condition` members have a same-named `Cast` member, and what it is.

    **Derived, never listed.** #594 asked for this and the reason it has to
    be generated is in its own numbers: it says *"12 with a same-named
    writer, 12 without"*, and measured it is **10 writers, 3 readers and 11
    with nothing** -- partly because `c.shaped` arrived in #595 the same day,
    and partly because two of the twelve it counted as writers are readers.

    The writer/reader test is the **return annotation**, not the signature.
    My first pass looked for `until=` and called `c.prone` a reader: it takes
    `held=` instead, because prone lasts until the creature stands rather
    than to a turn boundary, and it plainly writes -- `-> Effect | None`, via
    `self.condition(Condition.PRONE, ...)`. A document generated on the
    first test would have stated a falsehood, which is the whole argument
    against hand-keeping one.

    The three readers are the trap this answers. `c.marked` and `c.shaped`
    return `bool`, and `c.dying` is a **property** -- so `c.dying` is the
    state and `c.dying()` is a `TypeError`.
    """
    import inspect as _inspect

    from combat_engine.engine.cast import Cast as _Cast
    from combat_engine.engine.types import Condition as _Cond

    writes: list[str] = []
    reads: list[str] = []
    props: list[str] = []
    none: list[str] = []
    for member in sorted(_Cond, key=lambda m: m.value):
        name = member.name.lower()
        attr = getattr(_Cast, name, None)
        if attr is None:
            none.append(name)
        elif isinstance(attr, property):
            # Kept apart from the callable readers: the comma-joined line
            # ran "`c.dying` -- a property, so no parens, `c.marked`" and
            # read as though the caveat covered the next name too.
            props.append(f"`c.{name}`")
        else:
            try:
                ret = str(_inspect.signature(attr).return_annotation)
            except (TypeError, ValueError):
                ret = ""
            (writes if "Effect" in ret else reads).append(f"`c.{name}`")

    out = ["## Which conditions have a same-named `Cast` member", ""]
    out += [
        "Generated from `Condition` and `Cast` together, so it cannot drift"
        " from either. A **writer** returns an `Effect`; a **reader** returns"
        " `bool` or is a property. #594.", "",
        f"**{len(writes)} write** -- the printed condition, laid by the verb"
        " named after it:", "",
        "  " + ", ".join(writes), "",
        f"**{len(reads) + len(props)} only read** -- these ask, they do"
        " not lay:", "",
        "  " + ", ".join(reads), "",
        "  " + ", ".join(props)
        + (" -- a **property**" if len(props) == 1 else " -- **properties**")
        + ", so no parens: `c.dying` is the state and `c.dying()` is"
          " `TypeError: 'bool' object is not callable`.", "",
        f"**{len(none)} have no same-named member at all**, and are reached"
        " three ways -- a differently-named verb that carries a relation too"
        " (`c.grab` for `grabbed`, `c.dominate` for `dominated`), the generic"
        " `c.condition(*conditions, until=)`, or nothing yet:", "",
        "  " + ", ".join(f"`{n}`" for n in none), "",
        "So a card naming one of the last group is **not** evidence of a gap:"
        " check `c.condition()` and the relation verbs before marking a row.",
        "",
    ]
    return out


EXTRA = {"movement": _modes, "gates": _ctx_keys,
         "conditions": _condition_writers}


def _without_prose(text: str) -> str:
    """The same text with docstrings and comments blanked, length preserved.

    **A row that explains a retired key kept its own allowance alive.**
    `_gate_reads` is a text scan, so a docstring describing a dead gate
    counted as a live read of the key it named -- which meant
    `KNOWN_DEAD`'s staleness check could never fire for the one row it was
    written for. The repair landed and the entry stayed, reporting a dead
    gate that was no longer there.

    Same family as `leaks.py`'s quoted-position problem, and the same
    lesson: a check that reads prose as code is measuring the wrong file.

    Lengths are preserved -- blanks for the removed span rather than a
    deletion -- because the caller finds the owning `@power` by comparing
    offsets, and shifting them would mis-attribute every gate after the
    first docstring.
    """
    import re as _re

    def blank(m: _re.Match[str]) -> str:
        return "".join(ch if ch == "\n" else " " for ch in m.group(0))

    # Triple-quoted strings first, then line comments in what is left, so a
    # hash inside a docstring is already gone and a triple quote inside a
    # comment cannot open one.
    for quote in ('"' * 3, "'" * 3):
        text = _re.sub(f"(?s){quote}.*?{quote}", blank, text)
    return _re.sub(r"(?m)#[^\n]*", blank, text)


def _is_ctx(node: ast.expr) -> bool:
    """Is this the attack context, under any of the three spellings in use?

    `ctx` is the common one; a lambda parameter is sometimes `_ctx`, and a
    damage event carries its own as `ev.ctx` (`resolve.py` attaches it). The
    regex this replaced matched all three by accident -- its pattern is a
    substring of `_ctx.get(` and of `ev.ctx.get(` -- and a first AST draft
    that insisted on a bare `ctx` Name silently dropped two real reads.
    """
    if isinstance(node, ast.Name):
        return node.id == "ctx" or node.id.endswith("_ctx")
    if isinstance(node, ast.Attribute):
        return node.attr == "ctx"
    return False


def _gate_owner(
    node: ast.AST, parent: dict[ast.AST, ast.AST]
) -> str:
    """Which row a gate belongs to, by its **enclosing function**.

    **This was the nearest `@power("…")` above the gate, by offset, and that
    is wrong for every row declared with a helper decorator.** A gate inside
    `@_trait("f1302")` was attributed to whatever `@power` came last -- for
    `f1302` that was `f1295b`, declared 638 lines earlier and with nothing
    wrong with it. The message this check prints is *"the gate is never true
    and the row does nothing"*, so handing over an innocent ref sends the
    reader to the wrong body. #904.

    Walks out through the enclosing functions and takes the first decorator
    carrying a string-constant first argument, innermost first -- which
    resolves `@power("p653")`, `@_trait("f1302")` and any future helper of
    that shape without naming them.

    A row minted by a helper whose `ref` is a **parameter** (`_leash(ref,
    …)`) cannot be resolved statically at all, so this names the helper
    function with `()` rather than guessing a ref. 363 gates are in that
    position and the honest answer for them is "which helper", which is what
    an author needs.
    """
    chain: list[ast.FunctionDef | ast.AsyncFunctionDef] = []
    cur = node
    while cur in parent:
        cur = parent[cur]
        if isinstance(cur, ast.FunctionDef | ast.AsyncFunctionDef):
            chain.append(cur)
    if not chain:
        return ""
    for fn in chain:
        for dec in fn.decorator_list:
            if (
                isinstance(dec, ast.Call)
                and dec.args
                and isinstance(dec.args[0], ast.Constant)
                and isinstance(dec.args[0].value, str)
            ):
                return dec.args[0].value
    return f"{chain[-1].name}()"


def _gate_reads() -> list[tuple[str, str, str]]:
    """Every `ctx.get("…")` in `content/`, as (owner, key, file).

    The owner is the **enclosing row**, resolved by AST rather than by
    finding the nearest `@power` above the gate -- see `_gate_owner` for what
    that got wrong and for the helper case it cannot resolve.

    Measured across the swap: the same **1964** gates either way, with
    **309** that had no owner at all now attributed and **530** file-and-key
    pairs whose owner changed. Two reads the first AST draft dropped are
    back; see `_is_ctx`.

    An AST walk also makes `_without_prose` unnecessary here, since a
    docstring is not a `Call` -- but that helper has other callers and stays.
    """
    out: list[tuple[str, str, str]] = []
    for path in sorted((ROOT / "src/combat_engine/content").rglob("*.py")):
        try:
            tree = ast.parse(path.read_text(errors="replace"))
        except SyntaxError:
            continue
        parent: dict[ast.AST, ast.AST] = {}
        for node in ast.walk(tree):
            for child in ast.iter_child_nodes(node):
                parent[child] = node
        rel = path.relative_to(ROOT).as_posix()
        for node in ast.walk(tree):
            if not (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "get"
                and _is_ctx(node.func.value)
            ):
                continue
            if not (
                node.args
                and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str)
            ):
                continue
            out.append((_gate_owner(node, parent), node.args[0].value, rel))
    return out


def _placed() -> dict[str, str]:
    """name -> category, and a complaint if two categories claim one name."""
    seen: dict[str, str] = {}
    for slug, spec in CATEGORIES.items():
        for _heading, names in spec["sections"]:
            for name in names:
                if name in seen:
                    raise SystemExit(
                        f"{name!r} is in both {seen[name]!r} and {slug!r};"
                        f" a member belongs to exactly one category"
                    )
                seen[name] = slug
    return seen


def _placed_in(slug: str) -> set[str]:
    """Every name one category claims. `{}` for a category that is gone."""
    spec = CATEGORIES.get(slug)
    if spec is None:
        return set()
    return {n for _heading, names in spec["sections"] for n in names}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--write", action="store_true", help="rewrite docs/symbols")
    ap.add_argument("--quiet", action="store_true", help="one line of summary")
    args = ap.parse_args()

    members = _members()
    placed = _placed()
    readers = _readers()
    reader_placed = {n for names in READERS.values() for n in names}

    # The same two gates the `Cast` side has, for the same reason: a reader
    # nobody can find is a reader somebody files a gap for, and three
    # families in one session proved it. #648.
    reader_orphans = sorted(set(readers) - reader_placed)
    reader_stale = sorted(reader_placed - set(readers))

    # A member in no category, which is the failure that keeps this current.
    orphans = sorted(set(members) - set(placed))
    # A name in the taxonomy that `Cast` no longer has.
    stale = sorted(set(placed) - set(members))

    # A gate reading a key no ctx carries. Named rows are allowed through and
    # a named row that stops reading it is itself a failure.
    unknown = [(ref, key, where) for ref, key, where in _gate_reads()
               if key not in CTX_KEYS and (ref, key) not in KNOWN_DEAD]
    still_dead = {(ref, key) for ref, key, _w in _gate_reads()}
    cured = sorted(k for k in KNOWN_DEAD if k not in still_dead)

    # A cross-reference pointing at a verb that moved, or was never there.
    # Without this the pointers are the one hand-written part of the document
    # and would be the one part that goes stale.
    misdirected: list[str] = []
    for slug, pairs in SEE_ALSO.items():
        for name, where in pairs:
            if name not in members:
                misdirected.append(
                    f"{slug}.md points at `c.{name}`, which Cast does not have")
            elif name not in _placed_in(where):
                real = [s for s in CATEGORIES if name in _placed_in(s)]
                misdirected.append(
                    f"{slug}.md sends `c.{name}` to {where}.md; it is in "
                    f"{', '.join(f'{s}.md' for s in real) or 'no category'}")

    want = {slug: _render(slug, spec, members)
            for slug, spec in CATEGORIES.items()}
    want["reading"] = _render_reading(readers)

    if args.write:
        DOCS.mkdir(parents=True, exist_ok=True)
        for slug, text in want.items():
            (DOCS / f"{slug}.md").write_text(text)
        for path in DOCS.glob("*.md"):
            if path.stem not in want:
                path.unlink()
        print(f"wrote {len(want)} files to {DOCS.relative_to(ROOT)}")
        if orphans:
            print(f"\n{len(orphans)} member(s) in NO category -- place them:")
            for name in orphans:
                print(f"  c.{name:28} {_one_line(members[name])[:60]}")
            return 1
        if reader_orphans:
            print(f"\n{len(reader_orphans)} query reader(s) in NO section:")
            for name in reader_orphans:
                print(f"  query.{name:24} {_one_line(readers[name])[:60]}")
            return 1
        return 0

    bad: list[str] = []
    for slug, text in want.items():
        path = DOCS / f"{slug}.md"
        if not path.exists():
            bad.append(f"{path.relative_to(ROOT)} is missing")
        elif path.read_text() != text:
            bad.append(f"{path.relative_to(ROOT)} is out of date")
    for path in sorted(DOCS.glob("*.md")) if DOCS.exists() else []:
        if path.stem not in want:
            bad.append(f"{path.relative_to(ROOT)} is for no category")

    if orphans:
        print(f"{len(orphans)} member(s) of Cast are in no category:")
        for name in orphans:
            print(f"  c.{name:28} {_one_line(members[name])[:60]}")
        print("\nPlace each one in `CATEGORIES`, then `--write`. A verb nobody"
              "\ncan find is a verb somebody files a gap for.")
        return 1
    if stale:
        print(f"{len(stale)} name(s) in the taxonomy are not on Cast: "
              f"{', '.join(stale)}")
        return 1
    if reader_orphans:
        print(f"{len(reader_orphans)} function(s) in query.py are in no "
              f"section of `reading.md`:")
        for name in reader_orphans:
            print(f"  query.{name:24} {_one_line(readers[name])[:60]}")
        print("\nPlace each one in `READERS`, then `--write`. This gate"
              "\nexists because `query.cover_between` was marked missing by a"
              "\nrow that needed it, and `query.since_turn_began` was filed as"
              "\na gap while 21 content helpers already wrapped it. #648.")
        return 1
    if reader_stale:
        print(f"{len(reader_stale)} name(s) in `READERS` are not in query.py: "
              f"{', '.join(reader_stale)}")
        return 1
    if misdirected:
        print(f"{len(misdirected)} cross-reference(s) point at the wrong file:")
        for line in misdirected:
            print(f"  {line}")
        print("\nFix `SEE_ALSO`. A pointer into nowhere is worse than no"
              "\npointer -- it reads as 'the verb does not exist'.")
        return 1
    if bad:
        for line in bad:
            print(f"  {line}")
        print("\nRun `uv run scripts/symbols.py --write`.")
        return 1
    if unknown:
        print(f"{len(unknown)} gate(s) read a context key nothing writes:")
        for ref, key, where in unknown:
            print(f"  {ref or '(no row)':14} ctx[{key!r}]   {where}")
        print("\nA ctx is a plain dict, so this is not an error at runtime --"
              "\nthe gate is never true and the row does nothing. Either the"
              "\nkey is a typo, or it belongs in `CTX_KEYS` with a note"
              "\nsaying where the engine writes it.")
        return 1
    if cured:
        print("KNOWN_DEAD names a gate that no longer reads that key:")
        for ref, key in cured:
            print(f"  {ref} ctx[{key!r}] -- delete the entry")
        return 1

    total = sum(len(n) for s in CATEGORIES.values() for _h, n in s["sections"])
    reads = len(_gate_reads())
    # **Undocumented readers are counted, not refused.** 15 of the 75 have no
    # docstring and `reading.md` prints `(no docstring)` for each, which is
    # the state `asking.md` already shows for `c.adjacent`. Failing on it is
    # the right next increment and is deliberately not done here: the fix is
    # edits inside `query.py`, and `audit.py` widens `--changed` to all
    # 23,060 rows for **any** change under `engine/` -- a comment included --
    # so fifteen one-line docstrings would cost a 30-minute sweep. The number
    # is printed so it cannot drift unnoticed. #648.
    thin = sum(1 for n in readers if _one_line(readers[n]) == "(no docstring)")
    print(f"{len(members)} members of Cast in {len(CATEGORIES)} categories, "
          f"{total} placed, 0 uncategorised; {reads} gates over "
          f"{len(CTX_KEYS)} context keys, {len(KNOWN_DEAD)} named dead; "
          f"{len(readers)} query readers in {len(READERS)} sections, "
          f"{thin} undocumented")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
