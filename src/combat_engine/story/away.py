"""The party leaves a fight it has not won, and what becomes of whoever is caught. #2245.

> *"They get eaten, looted, enslaved, raised as an undead nemesis for later?"*
> -- Camille, 2026-12-26

Everybody standing goes back the way they came. Foes who are fast enough follow, and
then it is a short skill challenge: lose it, and the slowest hero is caught. So is
anybody who fell and was not carried. What the foes do with them is the page's to say
(`Leaving`), and else goes by what kind of foe they are.

Whoever is caught waits in `Campaign.caught` until the party wins that room. A prisoner
then walks out. The others are dead, and go to `Campaign.dead`, where `raising.py`
finds them. Only a player decides to leave: nobody asks for the computer's heroes.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from random import Random
from typing import TYPE_CHECKING, Any

from combat_engine.engine import Ident, Side, Team
from combat_engine.engine.components import Condition, Trap
from combat_engine.engine.query import alive, can_act, is_, kinds_of, speed

from .raising import Dead, put_back

if TYPE_CHECKING:  # pragma: no cover - typing only
    from combat_engine.engine.ecs import World

    from . import Sheet
    from .module import Scene
    from .run import Step
    from .save import Campaign

# > *"If taken prisoners, maybe 1d6 long rests to add some variability? If the prisoner is
# > your own hero, maybe just random chance that you get rescued."* -- Camille, 2026-12-26
#
# **Two numbers to change, and nowhere else.** The most long rests a prisoner has: it is
# a die with so many sides. And how often, in hundredths, the others get the player's
# last hero out. The second is ours: no number was named.
PRISONER_NIGHTS = 6
RESCUED = 50

#: How far somebody goes in a move with a friend on their back: the printed speed under
#: a heavy load.
LADEN = 2

#: What foes do with a hero they have caught.
FATES = ("prisoner", "eaten", "raised", "dead")

#: What the player may answer in a fight: take the fallen along, or go without them.
CARRY, ALONE = "carry", "alone"

#: Asked at the top of every turn, with why the party cannot leave or `""`. Answers with
#: `CARRY`, `ALONE` or `""` to fight on.
Ask = Callable[[str], str]


@dataclass(frozen=True)
class Leaving:
    """What the page says about running from this fight."""

    #: Why nobody can, for a player to read.
    shut: str = ""
    #: The foes let them go.
    stays: bool = False
    #: One of `FATES`.
    taken: str = ""
    #: Read as the party gets away.
    says: str = ""


def read(raw: Any, where: str, problems: list[str]) -> Leaving | None:
    raw = raw if isinstance(raw, dict) else {}
    told = Leaving(str(raw.get("shut", "")).strip(), raw.get("stays") is True,
                   str(raw.get("taken", "")).strip(), str(raw.get("says", "")).strip())
    if (told == Leaving() or set(raw) - set(Leaving.__dataclass_fields__)
            or raw.get("stays", True) is not True
            or (told.taken and told.taken not in FATES)
            or (told.shut and told != Leaving(told.shut))):
        problems.append(
            f"{where}: 'leaving' takes 'shut' (why nobody can) by itself, or any of "
            f"'stays' (true: they don't follow), 'taken' (one of {', '.join(FATES)}) "
            f"and 'says'; got {raw!r}")
        return None
    return told


@dataclass(frozen=True)
class Beaten:
    """What the page says becomes of a party that falls to the last of them. #2394.

    > *"If the whole party loses, story ends. If taken prisoners, maybe 1d6 long rests to
    > add some variability?"* -- Camille, 2026-12-26

    So with nothing on the page the story ends, and `END` says how, by who the foes are.
    """

    #: The scene they come to in.
    to: str
    #: Read as they do.
    says: str
    #: How many long rests are gone by then. 0: a roll, as for any prisoner.
    nights: int = 0


def read_beaten(raw: Any, where: str, problems: list[str]) -> Beaten | None:
    raw = raw if isinstance(raw, dict) else {}
    told = Beaten(str(raw.get("to", "")).strip(), str(raw.get("says", "")).strip(),
                  nights if type(nights := raw.get("nights", 0)) is int else -1)
    if not (told.to and told.says) or told.nights < 0 or set(raw) - {"to", "says", "nights"}:
        problems.append(f"{where}: 'beaten' takes 'to' (the scene they come to in), 'says' "
                        f"and maybe 'nights' (a number); got {raw!r}")
        return None
    return told


#: How the story ends for a party that has fallen, by what these foes do with it.
END = {
    "prisoner": "The last of you falls. They bind those who still breathe and take them "
                "away, and nobody comes for them.",
    "eaten": "The last of you falls. What did this is hungry, and there is nobody left to "
             "drive it off.",
    "raised": "The last of you falls. After a while all of you get up again, but it is not "
              "you any more.",
    "dead": "The last of you falls. Nobody comes to help.",
}


@dataclass
class Caught:
    """A hero the foes have: alive, or only what is left of them."""

    one: Dead
    fate: str
    #: `Scene.where` they are held.
    room: str
    #: How many long rests a prisoner has.
    nights: int = 0
    #: The stat block they walk again in, for one who was raised, until it is beaten.
    rises: str = ""


@dataclass
class Plan:
    """How the party stood on the board as it left."""

    #: Left on the floor.
    behind: list[Sheet] = field(default_factory=list)
    #: The first to be caught, with whom they carry. Empty when nobody can catch them.
    slowest: list[Sheet] = field(default_factory=list)
    #: How many are carried. Each is a failure before anybody rolls, which is ours.
    carried: int = 0
    fate: str = "dead"
    rises: str = ""


# -- on the board --------------------------------------------------------------


def foes(world: World) -> list[int]:
    return [e for e, side in world.each(Side)
            if side.team is Team.ENEMY and world.get(e, Trap) is None
            and world.get(e, Ident) is not None and alive(world, e)
            and not is_(world, e, Condition.SURRENDERED)]


def kind_of_end(world: World, foes: list[int]) -> str:
    """What these would do with a prize. Anybody who can hold a prisoner decides."""
    words = [kinds_of(world, e) for e in foes]
    living = [w for w in words if "undead" not in w]
    if any("humanoid" in w for w in living):
        return "prisoner"
    if any("beast" in w for w in living):
        return "eaten"
    return "raised" if len(living) < len(words) else "dead"


def _risen_as(world: World, foes: list[int]) -> str:
    """The least of them, and a dead one if there is one: `m123`."""
    from combat_engine.db import game

    def order(eid: int) -> tuple[bool, bool, int, str]:
        ref = world.need(eid, Ident).ref
        row = game().execute("SELECT minion, level FROM monster WHERE ref = ?",
                             (ref,)).fetchone()
        return ("undead" not in kinds_of(world, eid),
                bool(row and row["minion"]), int(row["level"] or 0) if row else 0, ref)

    return world.need(min(foes, key=order), Ident).ref if foes else ""


def why_not(world: World, scene: Scene, party: list[int]) -> str:
    """What stops the party leaving now, in words for a player, or `""`."""
    if scene.leaving is not None and scene.leaving.shut:
        return scene.leaving.shut
    if not any(can_act(world, eid) for eid in party):
        return "Nobody is able to run."
    return ""


def plan(world: World, scene: Scene, party: list[int], sheets: list[Sheet],
         how: str, *, speed_of: Callable[[World, int], int] = speed) -> Plan:
    """Who gets out, who is carried, and who is last. In deep water asking a speed rolls
    dice: a page that only looks brings a `speed_of` that doesn't."""
    up = [i for i, eid in enumerate(party) if can_act(world, eid)]
    fallen = sorted((i for i in range(len(party)) if i not in up),
                    key=lambda i: not alive(world, party[i]))
    pace = {i: speed_of(world, party[i]) for i in up}
    # The quickest carry, so that as few as can be are left at a crawl.
    hands = sorted(up, key=lambda i: -pace[i])
    carries = dict(zip(hands, fallen, strict=False)) if how == CARRY else {}
    pace |= {i: min(pace[i], LADEN) for i in carries}

    them, page = foes(world), scene.leaving or Leaving()
    last = min(up, key=lambda i: (pace[i], sheets[i].hp or 0, i))
    chased = not page.stays and max(
        (speed_of(world, e) for e in them), default=0) >= pace[last]
    fate = page.taken or kind_of_end(world, them)
    return Plan(
        behind=[sheets[i] for i in fallen if i not in carries.values()],
        slowest=[sheets[i] for i in (last, carries.get(last)) if i is not None]
        if chased else [],
        carried=len(carries), fate=fate, rises=_risen_as(world, them) if fate == "raised" else "")


# -- after it ------------------------------------------------------------------


def chase(scene: Scene, turn: int) -> Scene:
    """Getting away, as a skill challenge of the shortest kind.

    **Everybody runs, so everybody rolls**: group checks, with nobody free to help. With
    the best of them rolling and the rest helping, 50 parties of 50 got away.
    """
    from .module import Scene as Made
    from .module import Try

    skills = {"athletics": "run, climb and jump, and gain ground on them",
              "stealth": "hide, and let them go past",
              "endurance": "keep going until they give up"}
    return Made(
        id=f"{scene.id}-away-{turn}", kind="skill_challenge", name="Getting away",
        sets="They are right behind you.", complexity=1, primary=tuple(skills),
        caps=tuple((s, 2) for s in skills),
        tries=tuple(Try(skill=s, what=w, group="half") for s, w in skills.items()))


def _name(campaign: Campaign, sheet: Sheet) -> str:
    slot = next(i for i, s in enumerate(campaign.party.sheets) if s is sheet)
    return campaign.persona(slot).name or sheet.cls.title()


def _take_out(campaign: Campaign, sheet: Sheet) -> Dead:
    """Out of the party, or out of the dead it carries."""
    for at, dead in enumerate(campaign.dead):
        if dead.sheet is sheet:
            return campaign.dead.pop(at)
    slot = next(i for i, s in enumerate(campaign.party.sheets) if s is sheet)
    one = Dead(sheet=sheet, who=campaign.persona(slot), name=_name(campaign, sheet),
               control=campaign.controls(slot), slot=slot, night=campaign.rests,
               place=campaign.formation[slot:slot + 1])
    for parallel in (campaign.party.sheets, campaign.personas, campaign.control,
                     campaign.formation):
        if slot < len(parallel):
            del parallel[slot]
    return one


_SAID = {
    "prisoner": "{who} is taken prisoner, with everything they carry. If the party wins "
                "that fight, {who} is free. It can't wait for long.",
    "eaten": "{who} is dragged off and eaten. If the party wins that fight, it can bring "
             "back what is left.",
    "raised": "{who} dies there, and will not lie still. The party will meet {who} again "
              "in that place.",
    "dead": "{who} dies there. If the party wins that fight, it can bring the body back.",
}


def catch(campaign: Campaign, scene: Scene, sheet: Sheet, how: Plan, dice: Random,
          made: Step) -> None:
    """The foes have this one now."""
    was_dead = sheet.down
    one = _take_out(campaign, sheet)
    # Nobody holds a dead man prisoner, or feeds him to anything for sport.
    fate = "dead" if was_dead and how.fate == "prisoner" else how.fate
    nights = dice.randint(1, PRISONER_NIGHTS) if fate == "prisoner" else 0
    campaign.caught.append(Caught(one, fate, scene.where, nights,
                                  how.rises if fate == "raised" else ""))
    said = _SAID[fate].format(who=one.name)
    made.say(f"Caught: {one.name}, {fate}"
             + (f", {nights} long rest(s)" if nights else "") + ".", "scene", said)
    campaign.told.remember(one.name, {
        "prisoner": f"{one.name} was taken prisoner when the party ran from a fight.",
        "raised": f"{one.name} died when the party ran from a fight, and walks again.",
    }.get(fate, f"{one.name} died when the party ran from a fight."), where=scene.id)


def rescue(campaign: Campaign, scene: Scene, dice: Random, made: Step) -> None:
    """The player has no hero left who is free, and one is a prisoner. Do the others get
    them out? If not, the story ends."""
    mine = [c for c in campaign.caught if c.one.control == "human"
            and c.fate == "prisoner" and c.room == scene.where]
    if not mine or not campaign.party.sheets or any(
            campaign.controls(i) == "human" for i in range(len(campaign.party.sheets))):
        return
    who, got = mine[-1], dice.randint(1, 100)
    name = who.one.name
    if got <= RESCUED:
        _free(campaign, who)
        made.say(f"Rescued: {name}, {got} against {RESCUED}.", "scene",
                 f"The others don't leave it at that. They creep back in the dark, and "
                 f"get {name} out.")
        return
    campaign.scene, campaign.fork, campaign.ended = "", "", "taken"
    made.say(f"Not rescued: {name}, {got} against {RESCUED}.", "scene",
             f"The others try to get {name} out, and can't. The story ends here.")


def got_out(dice: Random, made: Step) -> bool:
    """All of them are prisoners, as the page has it, and it names no place. Do they get
    away? As likely as for one hero whom the others go back for."""
    got = dice.randint(1, 100)
    made.say(f"Prisoners, all of them: {got} against {RESCUED}.", "scene",
             "They take you alive. " + (
                 "They get careless, and one night you slip away." if got <= RESCUED else
                 "There is no way out, and nobody comes for you."))
    return got <= RESCUED


def trail_lost(campaign: Campaign, scene: Scene, dice: Random, made: Step) -> None:
    """These came out of nowhere to break a rest, and there is no room of theirs to win.
    So it is settled now: the dead are found, and a prisoner is got out or never is."""
    for one in [c for c in campaign.caught if c.room == scene.where]:
        name = one.one.name
        if one.fate != "prisoner":
            campaign.caught.remove(one)
            campaign.dead.append(one.one)
            made.say(f"Found: {name}, dead.", "scene",
                     f"Later the party goes back, and finds what is left of {name}.")
        elif (got := dice.randint(1, 100)) <= RESCUED:
            _free(campaign, one)
            made.say(f"Rescued: {name}, {got} against {RESCUED}.", "scene",
                     f"The party follows their trail, and gets {name} out.")
        else:
            campaign.caught.remove(one)
            made.say(f"Not rescued: {name}, {got} against {RESCUED}.", "scene",
                     f"The party follows their trail, and loses it. Nobody will see "
                     f"{name} again.")


def _free(campaign: Campaign, held: Caught) -> None:
    from . import Party

    campaign.caught.remove(held)
    sheet = held.one.sheet
    if campaign.rests > held.one.night:
        Party(sheets=[sheet]).rest(extended=True)
    elif sheet.hp is not None:
        sheet.hp = max(1, sheet.hp)
    sheet.stable, sheet.failures = False, 0
    put_back(campaign, held.one)


def won(campaign: Campaign, scene: Scene, made: Step) -> None:
    """The party has the room, and whoever was kept there."""
    for held in [c for c in campaign.caught if c.room == scene.where]:
        name = held.one.name
        if held.fate == "prisoner":
            _free(campaign, held)
            made.say(f"Free: {name}.", "scene",
                     f"{name} is here, alive, and joins the party again.")
        else:
            campaign.caught.remove(held)
            campaign.dead.append(held.one)
            made.say(f"Found: {name}, dead.", "scene",
                     f"The party finds what is left of {name}, and takes it along.")


def time_up(campaign: Campaign, made: Step) -> None:
    """Prisoners who waited too long. They are gone for good."""
    for held in [c for c in campaign.caught if c.fate == "prisoner"
                 and campaign.rests - c.one.night >= c.nights]:
        campaign.caught.remove(held)
        name = held.one.name
        made.say(f"Too late for {name}: {held.nights} long rest(s).", "scene",
                 f"Word reaches the party that it is too late for {name}. Nobody will "
                 "see them again.")
        campaign.told.remember(
            name, f"The party came too late to free {name}, who is gone for good.",
            where=campaign.scene)


def risen(campaign: Campaign, scene: Scene) -> list[Caught]:
    """Those who walk again in this room."""
    return [c for c in campaign.caught if c.room == scene.where and c.rises]


def held(campaign: Campaign) -> list[dict]:
    """Who is caught, for a page."""
    return [{"name": c.one.name, "fate": c.fate, "room": c.room,
             "control": c.one.control} for c in campaign.caught]


def ready(scene: Scene) -> Scene:
    """The same room again. They have seen the party, and nobody sleeps."""
    return replace(scene, sneak=False, ambush=None, readiness="ready")


if not (type(PRISONER_NIGHTS) is int and PRISONER_NIGHTS >= 1
        and type(RESCUED) is int and 0 <= RESCUED <= 100):
    raise ValueError("story/away.py: PRISONER_NIGHTS must be 1 or more, and RESCUED from "
                     "0 to 100, both whole numbers.")
