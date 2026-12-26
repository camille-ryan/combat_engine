"""Curing a disease with the ritual `x0_6`. #1389.

> *"Ensure that disease removal is available though. Remove disease ritual, endurance
> checks, and heal checks."* -- Camille, 2026-11-20

The card: 150 gp, ten minutes, and one disease gone whatever comes of it. Then a Heal
check, less the disease's level: what it takes out of the patient, and 0 or lower is
their death. The two kinds of check are in `affliction.py`.

Somebody the page names does it where they are (`Scene.healer`), or a hero does it off
a scroll, which serves anybody and is used up. Only between scenes; nothing here saves.
"""

from __future__ import annotations

from dataclasses import dataclass
from random import Random
from typing import TYPE_CHECKING, Any

from combat_engine.db import game
from combat_engine.engine.components import Health

from . import raising
from . import table as table_mod
from .line import Line, Thing

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .module import Module
    from .save import Campaign

RITUAL = "x0_6"
#: The most the check may come to, and how much of the patient's hit points goes: one
#: part in this many. 0 is all they had, and death. Over the last, nothing.
TOLL = ((0, 0), (9, 1), (19, 2), (29, 4))


@dataclass(frozen=True)
class Healer:
    """Somebody on the page who knows a ritual. Here just before the scene and after."""

    who: str
    #: What they add to a Heal check. `None` for one who can't cure a disease.
    heal: int | None = None
    #: Whether they can bring back the dead: `raising.py`. #2201.
    raises: bool = False


def read(raw: Any, where: str, problems: list[str]) -> Healer | None:
    if (not isinstance(raw, dict) or set(raw) - {"who", "heal", "raises"} or len(raw) < 2
            or not str(raw.get("who", "")).strip() or type(raw.get("heal", 0)) is not int
            or raw.get("raises", True) is not True):
        problems.append(f"{where}: a healer is 'who', and 'heal' (what they add to the check "
                        f"that cures), 'raises' (true) or both; got {raw!r}")
        return None
    return Healer(str(raw["who"]).strip(), raw.get("heal"), "raises" in raw)


def price() -> int:
    row = game().execute("SELECT component FROM ritual WHERE ref = ?", (RITUAL,)).fetchone()
    return int(row["component"].split()[0].replace(",", ""))


def _level(ref: str, otherwise: int) -> int:
    """The disease's level. Eight cards go by the band, which is the hero's own."""
    row = game().execute("SELECT level FROM disease WHERE ref = ?", (ref,)).fetchone()
    return int(row["level"]) if row and str(row["level"] or "").strip() else otherwise


def offers(campaign: Campaign, module: Module) -> list[dict]:
    """Every disease a hero has, and what curing it would take, for a page.

    `kills` is in hundredths, and `missing` says why it can't be done now.
    """
    sheets = campaign.party.sheets
    ill = [(slot, ref) for slot, s in enumerate(sheets) if not s.down
           for ref, stage in sorted(s.afflictions.items()) if stage > 0]
    if not ill or campaign.finished:
        return []
    board, there = table_mod.lay(campaign.party, seed=campaign.seed), next(
        (h for h in raising.healers(campaign, module) if h.heal is not None), None)
    holder = next((s for s in raising._packs(campaign) if s.carried.get(RITUAL, 0)), None)
    busy = raising.at_blows(campaign, module)
    purse, out = sum(s.coins for s in raising._packs(campaign)), []
    for slot, ref in ill:
        # Somebody else, if there is anybody.
        best = board.best("heal", exclude={slot})
        best = slot if best < 0 else best
        bonus = there.heal if there and there.heal is not None else board.modifier(best, "heal")
        bonus -= _level(ref, sheets[slot].level)
        most = board.world.need(board.who(slot), Health).max_hp
        hp = sheets[slot].hp
        now = most if hp is None else hp
        name = campaign.persona(slot).name
        out.append({
            "slot": slot, "name": name, "ref": ref, "stage": sheets[slot].afflictions[ref],
            "by": there.who if there else campaign.persona(best).name,
            "scroll": there is None, "price": price(), "purse": purse,
            "bonus": bonus, "hp": now, "most": most,
            "kills": 5 * sum(_after(now, most, die + bonus) <= -(most // 2)
                             for die in range(1, 21)),
            "missing": busy or (
                "Nobody here knows the ritual that cures a disease, and the party has no "
                "scroll of it." if there is None and holder is None else
                f"Curing {name} costs {price()} gold, and the party has {purse:,}."
                if purse < price() else ""),
        })
    return out


def _after(now: int, most: int, total: int) -> int:
    """The patient's hit points after a check that came to this. Dead is dead."""
    part = next((part for top, part in TOLL if total <= top), None)
    return now if part is None else now - most // part if part else -most


def cure(campaign: Campaign, module: Module, slot: int, ref: str) -> list[Line]:
    """Do it, and say how it went. Raises `ValueError` with the reason if it can't be."""
    one = next((o for o in offers(campaign, module) if (o["slot"], o["ref"]) == (slot, ref)),
               None)
    if one is None:
        raise ValueError("This hero does not have that.")
    if one["missing"]:
        raise ValueError(one["missing"])
    raising.pay(campaign, one["price"])
    if one["scroll"]:
        holder = next(s for s in raising._packs(campaign) if s.carried.get(RITUAL, 0))
        holder.carried[RITUAL] -= 1
        if not holder.carried[RITUAL]:
            del holder.carried[RITUAL]
    sheet, name = campaign.party.sheets[slot], one["name"]
    dice = Random(f"{campaign.seed}/cure/{len(campaign.visited)}/{campaign.rests}/{slot}/{ref}")
    total = dice.randint(1, 20) + one["bonus"]
    del sheet.afflictions[ref]
    left = _after(one["hp"], one["most"], total)
    lost = one["hp"] - left
    sheet.max_hp, sheet.hp = one["most"], left
    paid = (f"{one['by']} works the ritual on {name}. It costs {one['price']} gold"
            + (" and uses up the scroll" if one["scroll"] else "") + ". ")
    ill = "the disease"
    if sheet.down:
        campaign.bury()
        if not campaign.party.sheets:
            campaign.scene, campaign.fork, campaign.ended = "", "", "wiped"
        return [Line(f"{ref} cured, check {total}: {name} dies of it.", "scene",
                     f"{paid}It drives out {ill}, and it is too much for {name}, who dies.",
                     (Thing(ref, ill),))]
    # Whoever did it sees to them after, and nobody is left on the floor.
    sheet.heal()
    sheet.hp = max(1, sheet.hp)
    sheet.stable = False
    return [Line(f"{ref} cured, check {total}: {name} loses {lost}, then {sheet.hp} hp.",
                 "scene",
                 f"{paid}{name} is rid of {ill}"
                 + (f", and it takes {lost} hit points out of them. They rest a while, and "
                    f"have {sheet.hp} of {sheet.max_hp}." if lost else ", and none the worse."),
                 (Thing(ref, ill),))]


def by_themselves(campaign: Campaign, module: Module) -> list[Line]:
    """A party with no player does it as soon as it can't kill anybody."""
    if any(campaign.controls(i) == "human" for i in range(len(campaign.party.sheets))):
        return []
    said: list[Line] = []
    while one := next((o for o in offers(campaign, module)
                       if not o["missing"] and not o["kills"]), None):
        said += cure(campaign, module, one["slot"], one["ref"])
    return said
