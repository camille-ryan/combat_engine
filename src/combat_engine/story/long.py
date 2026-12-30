"""A challenge that runs through a part of the adventure, a check or two at a time. #2374.

DMG2 p84 calls it a structure challenge: it takes place *between* other encounters. Played
in one sitting, twelve successes are twelve rolls at one goal with nothing else going on.

The challenge scene lists the scenes it covers (`spans`) and what stands in the way there
(`hurdles`, each a small challenge scene of its own). Reaching it opens it, and the party goes
on. Before each scene it covers `due` says which hurdle is next. **One check that counts
settles a hurdle, made or missed**, and none comes twice. Asking and looking are free.

What is kept between them is in `Campaign.long`, by the challenge's id.
"""
from __future__ import annotations

from collections.abc import Collection
from dataclasses import replace
from random import Random
from typing import TYPE_CHECKING, Any, NamedTuple

from . import challenge as ch

if TYPE_CHECKING:
    from .module import Ambush, Bite, Module, Scene
    from .save import Campaign

#: Hurdles before one scene, at most.
MOST = 2
_COUNTED = ("success", "failure")


class Due(NamedTuple):
    """The next hurdle: which challenge, which of its hurdles, how many more after it here."""

    whole: Scene
    number: int
    more: int


def begin(run: ch.Running) -> dict[str, Any]:
    """What to keep of a challenge that has only been opened."""
    return keep(run, {"used": [], "left": {}, "over": "", "bitten": 0, "fed": []})


def keep(run: ch.Running, was: dict[str, Any]) -> dict[str, Any]:
    return {
        "needs": run.needs, "limit": run.limit, "advantages": run.advantages,
        "successes": run.successes, "failures": run.failures,
        "primaries": run.primaries, "bonus": run.pending_bonus, "rerolls": run.rerolls,
        "spent": sorted(run.spent), "opened": sorted(run.opened),
        "won_with": dict(run.won_with), "raised": dict(run.cap_bonus),
        "unlisted": sorted([slot, skill] for slot, skill in run.unlisted),
        "said": sorted(run.said),
        "tries": [[a.slot, a.skill, a.counted, a.natural, a.rolled_by] for a in run.attempts],
        "used": list(was["used"]), "left": dict(was["left"]),
        "over": was["over"], "bitten": was["bitten"], "fed": list(was["fed"]),
    }


def at(due: Due) -> Scene:
    """That hurdle, with no skill giving more than the whole challenge lets it."""
    whole, scene = due.whole, due.whole.hurdles[due.number]
    most = {s: whole.cap_for(s) for s in scene.primary if s in whole.primary}
    return replace(scene, cost=whole.cost, caps=tuple((s, n) for s, n in most.items() if n))


def again(scene: Scene, was: dict[str, Any], *, party_level: int,
          record: list[str]) -> ch.Running:
    """The tally as it was left, at this hurdle, up to the next check that counts."""
    run = ch.open_challenge(scene, party_level=party_level, record=record)
    run.needs, run.limit = was["needs"], was["limit"]
    run.successes, run.failures = was["successes"], was["failures"]
    run.primaries, run.pending_bonus = was["primaries"], was["bonus"]
    run.rerolls, run.advantages = was["rerolls"], was["advantages"]
    run.spent, run.opened = set(was["spent"]), set(was["opened"])
    run.won_with, run.cap_bonus = dict(was["won_with"]), dict(was["raised"])
    run.unlisted = {(slot, skill) for slot, skill in was["unlisted"]}
    run.said = set(was["said"])
    run.attempts = [ch.Attempt(slot=slot, cls="", skill=skill, band="-", dc=0, counted=counted,
                               natural=natural, rolled_by=by)
                    for slot, skill, counted, natural, by in was["tries"]]
    run.pause = settled(run) + 1
    return run


def settled(run: ch.Running) -> int:
    """How many checks have counted, for or against."""
    return sum(a.counted in _COUNTED for a in run.attempts)


def _open(whole: Scene, number: int, was: dict[str, Any]) -> bool:
    """Is there a way past it that has not given all it can?"""
    scene, won, raised = at(Due(whole, number, 0)), was["won_with"], was["raised"]
    caps = dict(scene.caps)
    return any(s not in caps or won.get(s, 0) < caps[s] + raised.get(s, 0)
               for s in scene.primary)


def surprise(whole: Scene, number: int) -> bool:
    """Is it one where the whole party rolls?"""
    scene = whole.hurdles[number]
    return any(scene.group_of(s) for s in scene.primary)


def _next(campaign: Campaign, whole: Scene, was: dict[str, Any]) -> int | None:
    """The first in the file that is left. With `surprises`, no more than so many of those
    where everybody rolls: spread over the challenge, never first and never two in a row.
    Which ones they are is drawn, so that two games differ.
    """
    left = [n for n in range(len(whole.hurdles))
            if n not in was["used"] and _open(whole, n, was)]
    if whole.surprises is None:
        return left[0] if left else None
    others = [n for n in left if not surprise(whole, n)]
    kinds = [surprise(whole, n) for n in was["used"]]
    had, met = sum(kinds), len(kinds)
    if had < whole.surprises and met and not kinds[-1] and len(others) < len(left) and (
            not others or met >= was["needs"] * (had + 1) // (whole.surprises + 1) - 1):
        return Random(f"{campaign.seed}:{whole.id}:{had}").choice(
            [n for n in left if n not in others])
    return others[0] if others else None


def due(campaign: Campaign, module: Module, here: Scene) -> Due | None:
    """What stands in the way of `here`, if a challenge the party is in covers it.

    The successes still needed are shared out over the scenes left, and never more than
    `MOST` before one of them.
    """
    for sid, was in campaign.long.items():
        whole = module.scenes.get(sid)
        if was["over"] or whole is None or here.id not in ahead(campaign, whole):
            continue
        share = -(-(was["needs"] - was["successes"]) // len(ahead(campaign, whole)))
        left = was["left"].get(here.id, min(MOST, share))
        if left > 0 and (number := _next(campaign, whole, was)) is not None:
            return Due(whole, number, left - 1)
    return None


def ahead(campaign: Campaign, whole: Scene) -> list[str]:
    """The scenes it covers that the party has not been to."""
    return [s for s in whole.spans if s not in campaign.visited]


def within(module: Module, whole: Scene, here: Scene) -> bool:
    """Does it cover this scene, or a fight that a choice in one it covers leads to?"""
    return here.id in whole.spans or (here.kind == "combat" and any(
        here.id not in scene.exits and any(a.leads_to == here.id for a in scene.affordances)
        for s in whole.spans if (scene := module.scenes.get(s))))


def roused(campaign: Campaign, module: Module, here: Scene) -> tuple[bool, Ambush | None]:
    """Are the foes here ready for the party, and lying in wait, by how it has gone?"""
    ready, waits = False, None
    for sid, was in campaign.long.items():
        whole = module.scenes.get(sid)
        if whole is None or was["over"] == "won" or not within(module, whole, here):
            continue
        for bite in whole.steps:
            if bite.at <= was["bitten"]:
                ready, waits = ready or bite.rouses, bite.ambush or waits
    return ready, waits


def bites(whole: Scene, was: dict[str, Any]) -> list[Bite]:
    """What its failures bring on now. Taking one back later undoes none of it."""
    new = [b for b in whole.steps if was["bitten"] < b.at <= was["failures"]]
    was["bitten"] = max(was["bitten"], was["failures"])
    return new


def news(whole: Scene, was: dict[str, Any], covered: bool, won: Collection[str],
         got_away: Collection[str]) -> tuple[int, int]:
    """The successes and failures that a scene brings a challenge from outside it.
    `covered`: is that scene one it runs through?

    Somebody who gets away is one failure however many run, and a choice counts once.
    """
    good = bad = 0
    if covered and any(not who or who in got_away for who in whole.escapes
                                      if got_away):
        bad += 1
    for choice, many in whole.feeds:
        if choice in won and choice not in was["fed"]:
            was["fed"].append(choice)
            good, bad = good + max(0, many), bad + max(0, -many)
    was["successes"] += good
    was["failures"] += bad
    return good, bad


def ended(was: dict[str, Any]) -> str:
    """`won` or `lost`, once it is settled."""
    return ("won" if was["successes"] >= was["needs"]
            else "lost" if was["failures"] >= was["limit"] else "")


def run_out(campaign: Campaign, module: Module, here: Scene) -> list[str]:
    """Challenges whose last scene is behind the party, with nothing decided."""
    return [sid for sid, was in campaign.long.items()
            if not was["over"] and here.id != sid
            and ((whole := module.scenes.get(sid)) is None or not ahead(campaign, whole))]


def stands(was: dict[str, Any]) -> str:
    """The tally, as the player reads it."""
    successes, needs, failures, limit, left = (
        was[k] for k in ("successes", "needs", "failures", "limit", "advantages"))
    return (f"So far: {successes} of {needs}, and "
            f"{failures or 'no'} failure{'' if failures == 1 else 's'}. "
            f"{limit} would be too many."
            + (f" The party has {left} advantage{'' if left == 1 else 's'} left." if left else ""))
