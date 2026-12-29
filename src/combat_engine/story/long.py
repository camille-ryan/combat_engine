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

from dataclasses import replace
from typing import TYPE_CHECKING, Any, NamedTuple

from . import challenge as ch

if TYPE_CHECKING:
    from .module import Module, Scene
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
    return keep(run, {"used": [], "left": {}, "over": ""})


def keep(run: ch.Running, was: dict[str, Any]) -> dict[str, Any]:
    return {
        "needs": run.needs, "limit": run.limit,
        "successes": run.successes, "failures": run.failures,
        "primaries": run.primaries, "bonus": run.pending_bonus, "rerolls": run.rerolls,
        "spent": sorted(run.spent), "opened": sorted(run.opened),
        "won_with": dict(run.won_with), "raised": dict(run.cap_bonus),
        "unlisted": sorted([slot, skill] for slot, skill in run.unlisted),
        "tries": [[a.slot, a.skill, a.counted, a.natural, a.rolled_by] for a in run.attempts],
        "used": list(was["used"]), "left": dict(was["left"]),
        "over": was["over"],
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
    run.rerolls = was["rerolls"]
    run.spent, run.opened = set(was["spent"]), set(was["opened"])
    run.won_with, run.cap_bonus = dict(was["won_with"]), dict(was["raised"])
    run.unlisted = {(slot, skill) for slot, skill in was["unlisted"]}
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
        for number in range(len(whole.hurdles)) if left > 0 else ():
            if number not in was["used"] and _open(whole, number, was):
                return Due(whole, number, left - 1)
    return None


def ahead(campaign: Campaign, whole: Scene) -> list[str]:
    """The scenes it covers that the party has not been to."""
    return [s for s in whole.spans if s not in campaign.visited]


def run_out(campaign: Campaign, module: Module, here: Scene) -> list[str]:
    """Challenges whose last scene is behind the party, with nothing decided."""
    return [sid for sid, was in campaign.long.items()
            if not was["over"] and here.id != sid
            and ((whole := module.scenes.get(sid)) is None or not ahead(campaign, whole))]


def stands(run: ch.Running) -> str:
    """The tally, as the player reads it."""
    return (f"So far: {run.successes} of {run.needs}, and "
            f"{run.failures or 'no'} failure{'' if run.failures == 1 else 's'}. "
            f"{run.limit} would be too many.")
