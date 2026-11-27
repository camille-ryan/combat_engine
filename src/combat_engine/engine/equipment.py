"""Putting a magic item on, and taking it off again.

The rule this file exists to hold is the repo owner's: **a magic item is
not a new kind of thing.** A magic longsword is the printed longsword with
an enhancement bonus and some rows attached. So equipping one never builds
a `Weapon`; it either raises the enhancement of a weapon already carried,
or it hangs a modifier and some rows on the creature.

Four things a worn item can do, and each reaches the fight by a road that
already existed:

* **an enhancement bonus to attack and damage** -- written onto the
  `Weapon`, where `Cast._attack_bonus` and `Cast._enhancement` read it;
* **an enhancement bonus to AC or to the other three defences** -- a `Mod`,
  because `query.defence` already sums `Mods.total` and is the only
  gameplay reader of `Defenses`;
* **a critical rider** -- a `Mod` on `crit_damage`, rolled, which
  `resolve.deal_damage` reads in the crit branch;
* **a quiver of magic ammunition** -- `Gear.quiver`, because a piece is
  spent on one shot rather than worn for a fight, and `engine/ammunition`
  is what ties the shot to the piece;
* **its own Properties and Powers** -- appended to `Powers.known`, so
  recharge, the action menu, the trigger dispatcher and `PowerUsed` all
  work on them without knowing they came from an object.

Nothing here reads `game.db`. A `Magic` is built by whoever is handing the
item out -- `chargen/` for treasure, a power body for a thing
picked up off the floor -- exactly as a monster's hit points are read in
`content/loader.py` and handed to the engine as numbers.
"""

from __future__ import annotations

import re
from dataclasses import replace

from .ammunition import FIRES
from .components import Ammo, Gear, Magic, Mod, Mods, Powers, Weapon
from .dsl import get as _get
from .types import Defense

#: Slots whose enhancement is an AC bonus, and the three defences the neck
#: raises. Both are printed on the item, not inferred from the slot -- but
#: `enh_to` says only *which group*, so this is the group.
_DEFENCES = (Defense.FORT, Defense.REF, Defense.WILL)

#: A mod laid by an item is labelled with the item's ref, so taking the
#: item off can find exactly its own and nothing else.
_LABEL = "item:"


def equip(world, eid: int, magic: Magic, *, onto: str = "", count: int = 10) -> None:  # noqa: ANN001
    """Wear or wield one magic item.

    `onto` is the ref of the base weapon an `attack_damage` item is laid
    on. Without it the item goes on whatever the creature would swing,
    which is what handing somebody a magic sword means -- but a character
    carrying two blades has to be told which.

    `count` is how many pieces of ammunition are being handed over, and is
    ignored by everything else. Not a printed number -- the card says what
    one piece does and says nothing about how many you bought -- so it is
    an argument rather than a constant, and the default is a quiver's
    worth so that a fight has something to run out of.
    """
    gear = world.get(eid, Gear)
    if gear is None:
        return

    # `worn` records **every** magic item on the creature, including the
    # one that is a weapon. The weapon additionally carries the bonus,
    # because that is where the attack roll looks -- but "what magic is
    # this creature carrying" has to have one answer, or the rows an item
    # grants belong to no item and `ItemPowerUsed` has nothing to name.
    if magic.slot == "ammunition":
        # Neither worn nor wielded: a piece of ammunition is *spent*, so it
        # goes in the quiver and its enhancement and critical rider stay on
        # the piece rather than being written onto the bow. Laid on the bow
        # they would have raised every shot the wielder ever made,
        # including the ones fired after the last magic arrow was gone.
        _into_quiver(gear, magic, count)
    else:
        gear.worn[magic.slot or magic.ref] = magic
        if magic.enh_to == "attack_damage":
            _onto_weapon(gear, magic, onto)
        else:
            _defence_mods(world, eid, magic)
        _crit_rider(world, eid, magic)

    powers = world.get(eid, Powers)
    if powers is not None:
        for ref in magic.powers:
            if ref not in powers.known:
                powers.known.append(ref)


def unequip(world, eid: int, ref: str) -> None:  # noqa: ANN001
    """Take it off. Everything it laid goes with it.

    Its mods are found by label rather than kept in a list on the item,
    because the item is a value and the modifiers live on the creature --
    and a list of objects to undo is the kind of bookkeeping that goes
    stale the first time something else ends one of them.
    """
    gear = world.get(eid, Gear)
    if gear is None:
        return
    gear.worn = {k: v for k, v in gear.worn.items() if v.ref != ref}
    gear.weapons = [
        replace(w, enhancement=0, item="") if w.item == ref else w
        for w in gear.weapons
    ]
    gear.quiver = [a for a in gear.quiver if a.ref != ref]
    mods = world.get(eid, Mods)
    if mods is not None:
        mods.items = [m for m in mods.items if m.label != f"{_LABEL}{ref}"]


def _into_quiver(gear: Gear, magic: Magic, count: int) -> None:
    """Put `count` pieces in the quiver, replacing any of the same item.

    The kind is the base-item column -- arrow, bolt or stone -- and an
    item that names none fits any launcher, which is what the two rows
    printing no base item mean.
    """
    kind = next((b for b in magic.base if b in set(FIRES.values())), "")
    gear.quiver = [a for a in gear.quiver if a.ref != magic.ref]
    gear.quiver.append(Ammo(ref=magic.ref, kind=kind, plus=magic.plus, count=count))


def _onto_weapon(gear: Gear, magic: Magic, onto: str) -> None:
    """Raise the enhancement of the thing this item *is*.

    **`dataclasses.replace`, never assignment.** `chargen`'s weapon
    constants are module-level singletons shared by every character built
    in the process, so writing an enhancement onto one writes it onto
    every fighter in the game -- and `Cast.decay`, which reduces a magic
    weapon's bonus, has been mutating them in place for as long as it has
    existed.
    """
    target = _base_for(gear, magic, onto)
    if target is None:
        return
    gear.weapons = [
        replace(w, enhancement=magic.plus, item=magic.ref) if w is target else w
        for w in gear.weapons
    ]


def _base_for(gear: Gear, magic: Magic, onto: str) -> Weapon | None:
    """Which carried weapon this item is.

    Named outright where the caller knows; otherwise the implement for an
    implement item and the swung weapon for a weapon one. `Gear.implement`
    exists because `main` answers the wrong question for a creature
    holding both -- a cleric with a mace and a holy symbol.
    """
    # **`"off"` is a reserved selector, not a weapon ref.** The lookup
    # below matches `Weapon.ref`, and the commonest two-weapon hand this
    # tree deals is **two of the same ref** -- a ranger on the `b:c5-4` leg with
    # two shortswords -- where that match takes the first and so always
    # the main hand. So a caller that means "the off hand" cannot say it
    # by naming a weapon, which is why `i3037x1`'s *"while you wield
    # this weapon in your off hand"* was unreachable by any dealt
    # character. Camille's ruling, #1492: *"for this specific item, it
    # should only be dealt for `f173` loadouts, so that it
    # is in the offhand."*
    #
    # No ref can collide with it: every weapon ref in the tree is
    # `w<digits>` or a `w:`-prefixed constant.
    if onto == "off":
        return gear.off
    if onto:
        return next((w for w in gear.weapons if w.ref == onto), None)
    if magic.slot == "implement":
        return gear.implement
    return gear.main or gear.implement


def _defence_mods(world, eid: int, magic: Magic) -> None:  # noqa: ANN001
    """Armour and neck enhancement, as modifiers on the creature.

    **Written straight into `Mods.items`, not through `Cast.bonus`.** That
    makes an `Effect`, and an effect with an encounter duration is cleared
    when the fight ends -- so a worn item would come off after the first
    fight of the day and nothing would say why.

    `kind="enhancement"` rather than `"item"` because armour and a shield
    both write to `ac`, and 4e's same-type rule keeps only the larger: an
    item bonus from somewhere else and this must not silently eat each
    other.
    """
    if not magic.plus or magic.enh_to not in ("ac", "defences"):
        return
    mods = world.get(eid, Mods)
    if mods is None:
        return
    wanted = (Defense.AC,) if magic.enh_to == "ac" else _DEFENCES
    for d in wanted:
        mods.items.append(
            Mod(what=d.value, value=magic.plus, kind="enhancement",
                label=f"{_LABEL}{magic.ref}")
        )


def _may_reroll_a_crit_die(world, eid: int) -> tuple[int, str]:  # noqa: ANN001
    """How many of a critical's extra dice this creature may reroll, and
    which row grants it.

    The hold is `c.reroll_ones(crit_dice=True)`'s, so the pair of keys is
    that verb's own: `reroll_damage_pick:crit` carries the threshold and
    `reroll_damage_pick:crit#n` the count. Only the `pick` shape is read.
    The loop shape -- reroll *until* the die is not low -- is refused
    against `ANY_FACE` by `_rolled_above` for the reason that verb gives,
    and a crit rider is the no-threshold card every time.

    Read off `Mods` directly rather than through `resolve._mods`, which is
    the usual reader: `resolve` imports this module, so reaching back for
    it would close a cycle.

    The granting ref comes back with it because the announcement needs a
    `by` -- a `Rerolled` nobody can attribute is a row that audits SILENT
    while working, which is `#1183`'s shape.
    """
    mods = world.get(eid, Mods)
    if mods is None:
        return 0, ""
    count, by = 0, ""
    for mod in mods.items:
        if mod.what == "reroll_damage_pick:crit#n" and mod.value > count:
            count, by = mod.value, (mod.label or "")
    return count, by


def _crit_rider(world, eid: int, magic: Magic) -> None:  # noqa: ANN001
    """"Critical: +1d6 damage per plus", which 734 heroic items print.

    Rolled rather than fixed, and multiplied by the plus, which is what
    "per plus" says. `Mod.roll` is called once per read, which is once per
    critical hit.

    **The individual faces are kept, not just the total**, because
    `_may_reroll_a_crit_die` swaps one of them and this is the only place
    they exist. The hold it reads is laid by
    `c.reroll_ones(crit_dice=True)`.

    This said `c.reroll_crit_die`, which **does not exist** -- named in
    this one docstring and nowhere else in the tree. A reader looking for
    it would either find nothing or, worse, take the facility for granted:
    `i1761p1` wants a *reactive* crit-dice reroll and the thing that
    exists is a standing hold, which is exactly the distinction its own
    marker turns on. Naming the real reader keeps that distinction
    readable. `Roll.bonus` is carried separately for the same reason: a crit
    rider printed as `1d6+2` would lose its `+2` to a faces-only sum.
    """
    if not magic.crit or not magic.plus:
        return
    mods = world.get(eid, Mods)
    if mods is None:
        return
    dice, plus = magic.crit, magic.plus

    def roll() -> int:
        rolled = [world.rng.roll(dice) for _ in range(plus)]
        faces = [f for r in rolled for f in r.dice]
        flat = sum(r.bonus for r in rolled)
        allow, by = _may_reroll_a_crit_die(world, eid)
        size = re.search(r"d(\d+)", str(dice))
        if allow and faces and size:
            from .events import Rerolled

            for _ in range(min(allow, len(faces))):
                # The lowest first: the holder chooses which die, and no
                # printed card makes swapping a high one worth doing.
                at = faces.index(min(faces))
                old = faces[at]
                faces[at] = world.rng.roll(f"1d{size.group(1)}").dice[0]
                said = Rerolled(actor=eid, roll="crit_damage", by=by,
                                old=old, new=faces[at])
                said.replaced = True
                world.bus.emit(said)
        # **Kept for the blow, so a reactive reroll can reach them.**
        # `i1761p1` is a daily spent *after* seeing the number, and
        # `_may_reroll_a_crit_die` above is a standing hold -- read here,
        # before anything is announced -- so it cannot serve that card.
        # Recorded rather than announced for `#703`'s reason: a field on
        # `DamageRolled` would move every fixture line.
        from .components import CritFaces

        kept = world.get(eid, CritFaces) or world.add(eid, CritFaces())
        kept.faces = list(faces)
        kept.size = int(size.group(1)) if size else 0
        return sum(faces) + flat

    mods.items.append(
        Mod(what="crit_damage", value=0, kind="untyped", roll=roll,
            label=f"{_LABEL}{magic.ref}")
    )


#: The label a superior implement's riders carry, so they can be found and
#: so a second arming does not lay them twice. Distinct from `_LABEL`
#: because these are laid off a **weapon** in `Gear.weapons`, not off a
#: `Magic` item in `Gear.worn`, and `unequip` must not sweep them up.
_SUPERIOR = "superior:"

#: The defence each "+1 attack rolls against X" property names.
#: `resources/Players Handbook 3.pdf` p196, verbatim: *"Undeniable: you
#: gain a +1 bonus to attack rolls against Will"*, unerring against
#: Reflex, unstoppable against Fortitude.
_AGAINST = {
    "undeniable": Defense.WILL,
    "unerring": Defense.REF,
    "unstoppable": Defense.FORT,
}


def superior_properties(world, eid: int) -> int:  # noqa: ANN001
    """Lay the printed riders of any superior implement this creature holds.

    `f2624` -- *"you gain proficiency with one superior implement"*, and
    PHB3 p195 is explicit that the feat is what makes the properties work
    at all: *"if you wield a superior implement and don't have the feat
    for it, you don't gain the benefits of its properties"*. The pool and
    the choice are `chargen`'s; this is the half that pays.

    **Read off `Weapon.properties`, never off a chargen table.**
    `engine -> chargen` is contractually zero, and it does not need to be
    anything else: `chargen.SUPERIOR` builds each implement with its
    printed properties already on the weapon, so the words arrive in
    hand. The transcription and its provenance live there; this file only
    knows what each word pays.

    **Every rider is gated on `ctx["implement"] == w.ref`**, which is the
    printed scope -- *"properties apply only to attacks made with the
    implement. They affect only implement powers, even if an implement can
    be used to make weapon attacks."* `#1609` is the key that makes the
    gate expressible; before it, the context carried no implement and a
    gate on "is this an implement power" would have paid a superior
    implement's properties through a **different** one.

    **Idempotent by label**, because `turns.arm_traits` re-runs its passes
    when something is granted mid-arming -- `#1182` measured 9 of 18 draws
    arming twice. A second call finds its own label and does nothing.

    Returns how many riders it laid, so a caller and a driver can tell
    "no superior implement" from "laid nothing".
    """
    gear = world.get(eid, Gear)
    if gear is None:
        return 0
    mods = world.get(eid, Mods) or world.add(eid, Mods())
    laid = 0
    for arm in gear.weapons:
        if arm.group != "implement":
            continue
        label = f"{_SUPERIOR}{arm.ref}"
        if any(m.label == label for m in mods.items):
            continue
        mine = _rider_for(world, arm.ref, label)
        for prop in sorted(arm.properties):
            made = mine(prop)
            if made is not None:
                mods.items.append(made)
                laid += 1
                continue
            # **The three that fire on a HIT**, which a gated modifier
            # cannot be: each lands an effect with a duration rather than
            # changing a number on a roll. Counted the same way, so the
            # return value stays "riders this implement bought".
            if prop in _ON_HIT:
                _on_hit_rider(world, eid, arm.ref, label, prop)
                laid += 1
    return laid


#: The three superior-implement properties that happen when you hit,
#: rather than changing a roll.
#:
#: Kept as a set so `superior_properties` can tell "a property I have not
#: implemented" from "an ordinary weapon property" -- the four light-blade
#: implements carry `light thrown` and `off-hand` beside their real ones,
#: and silently skipping both kinds alike would hide a missing one.
_ON_HIT = frozenset({"shielding", "mobile", "blinking"})


def _on_hit_rider(world, eid: int, ref: str, label: str, prop: str) -> None:  # noqa: ANN001
    """One on-hit superior-implement property, as a watch.

    All three print the same trigger shape -- *"whenever you hit at least
    one target with an attack power using a <X> implement"* -- so they
    share a `Hit` watch and differ only in what they then do.

    **`ev.result.implement` and not `ev.ctx`**, deliberately. `Swung`
    declares both on every attack event, and the result is the one that
    stays true for the whole blow: a rider reading the context would be
    reading the dict that produced the roll, where the question here is
    what the blow was *made with*. `#1609` put the implement on both for
    that reason.

    A `Cast` with a synthetic ref, which is how `escape.py` reaches
    `c.shift` from inside the engine. The ref is the rider's label so the
    effects it lays can be told apart from the item's own.
    """
    from .cast import Cast
    from .durations import When
    from .events import Hit
    from .types import ActionType, Keyword


    def landed(ev) -> None:  # noqa: ANN001
        if getattr(ev, "attacker", None) != eid:
            return
        if getattr(getattr(ev, "result", None), "implement", "") != ref:
            return
        pay = Cast(world=world, me=eid, ref=label)
        if prop == "shielding":
            # "You gain a +1 shield bonus to AC and Reflex until the start
            # of your next turn." A shield bonus, which is a kind the
            # stacking rule cares about -- two of them do not add.
            # **`on=eid` and not a bare call.** `Cast._who(None)` returns
            # `self.target`, so `c.bonus` lands on whoever the Cast is
            # aimed at -- and this Cast has no target, which made the
            # first version return `None` and lay nothing at all. The
            # watch registered, the handler ran, and the bonus silently
            # did not exist: this component's commonest failure shape,
            # found by reading the defence number rather than the call.
            pay.bonus(Defense.AC, 1, kind="shield", until=When.SONT,
                      on=eid)
            pay.bonus(Defense.REF, 1, kind="shield", until=When.SONT,
                      on=eid)
        elif prop == "mobile":
            # "You can shift as a minor action before the end of your
            # turn." A standing change to what an action buys, which is
            # what `grant_action` is, and it lasts the turn rather than
            # the encounter.
            pay.grant_action("shift", ActionType.MINOR, until=When.EOT,
                             on=eid)
        elif prop == "blinking":
            # "When you hit with a teleportation attack power, you have
            # concealment until the start of your next turn." The keyword
            # test is the whole of the difference from the other two.
            row = _get(getattr(ev, "power", "") or "")
            if row is None or Keyword.TELEPORTATION not in (row.keywords or ()):
                return
            # `conceal` defaults to the caster by its own docstring --
            # *"every printed line that grants this says you"* -- so it
            # needs no `on=`, unlike `bonus` above. Checked rather than
            # assumed, because the two defaults differ.
            pay.conceal(until=When.SONT)

    Cast(world=world, me=eid, ref=label).watch(
        Hit, landed, until=When.ENCOUNTER)


def _rider_for(world, ref: str, label: str):  # noqa: ANN001,ANN202
    """One superior-implement property as a `Mod`, or `None` if it is not one.

    `None` for an ordinary weapon property -- `light thrown`, `off-hand`,
    `two-handed` -- which the four light-blade superior implements carry
    beside their real ones. Returning `None` rather than raising is what
    lets this walk `Weapon.properties` whole instead of needing a second
    list of which words to look at.

    The printed rules are `resources/Players Handbook 3.pdf` p195-196 and
    `resources/Psionic Power.pdf` p151. The **heroic** value of each
    ladder, which is this project's band: deadly is +1 (not +2 at 11th),
    energized +2, empowered crit 1d10.
    """

    def gate(ctx: dict) -> bool:
        return ctx.get("implement") == ref

    def made(prop: str) -> Mod | None:
        # "Accurate: you gain a +1 bonus to attack rolls made with an
        # accurate implement."
        if prop == "accurate":
            return Mod(what="attack", value=1, kind="untyped",
                       when=gate, label=label)
        # "Deadly: a +1 bonus to damage rolls." Untyped like the rest:
        # none of the thirteen prints a type word.
        if prop == "deadly":
            return Mod(what="damage", value=1, kind="untyped",
                       when=gate, label=label)
        # The three "+1 against a named defence" properties.
        if prop in _AGAINST:
            want = _AGAINST[prop]

            def vs_it(ctx: dict, _w: Defense = want) -> bool:
                return gate(ctx) and ctx.get("vs") is _w

            return Mod(what="attack", value=1, kind="untyped",
                       when=vs_it, label=label)
        # "Energized: +2 damage rolls if the power has the keyword that
        # matches the implement's damage type." The type is carried in the
        # word, which is why the table writes `energized:fire`.
        if prop.startswith("energized:"):
            kind = prop.split(":", 1)[1]

            def matching(ctx: dict, _k: str = kind) -> bool:
                return gate(ctx) and str(ctx.get("dtype") or "") == _k

            return Mod(what="damage", value=2, kind="untyped",
                       when=matching, label=label)
        # "Empowered Crit: when you score a critical hit with an empowered
        # crit implement, the attack deals 1d10 extra damage." Rolled, so
        # `Mod.roll` -- the same shape `_crit_rider` above uses, and for
        # its stated reason: `roll` is called once per read, which is once
        # per critical, where a fixed `value` would be the same number
        # every time.
        #
        # `crit_damage` is read with the **damage** context, so `gate`
        # serves unchanged -- that context carries the implement key.
        if prop == "empowered_crit":
            def ten() -> int:
                return world.rng.roll("1d10").total

            return Mod(what="crit_damage", value=0, kind="untyped",
                       when=gate, label=label, roll=ten)
        # "Distant: the range of your area and ranged attack powers
        # increases by 2." Read through `dsl._stretched`.
        if prop == "distant":
            return Mod(what="range", value=2, kind="untyped",
                       when=gate, label=label)
        # "Reaching: +1 reach with melee attacks."
        if prop == "reaching":
            return Mod(what="reach", value=1, kind="untyped",
                       when=gate, label=label)
        # "Forceful: the distance of the forced movement increases by 1."
        # `forcing` and not `forced`: the first is the shover's key, read
        # on `ev.source`, and the second is the shoved creature resisting.
        if prop == "forceful":
            return Mod(what="forcing", value=1, kind="untyped",
                       when=gate, label=label)
        return None

    return made
