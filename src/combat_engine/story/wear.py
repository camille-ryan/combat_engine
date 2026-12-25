"""Putting on a magic item the party found or bought. #2156.

Between scenes, never in a fight: a board is laid from the sheet, and its gear
is not looked at again. `Sheet.kit` is what is worn and `Sheet.carried` what is in
the pack; `Sheet.packed` keeps the plus of a packed item and what of it is spent,
so taking a thing off and putting it back on makes nothing fresh.
"""

from __future__ import annotations

from dataclasses import asdict, replace
from typing import TYPE_CHECKING

from combat_engine import chargen
from combat_engine.db import game

if TYPE_CHECKING:  # pragma: no cover - typing only
    from combat_engine.engine.components import Gear, Magic

    from . import Party, Sheet
    from .save import Campaign

#: Every place a thing can be worn, as `item.slot` spells it.
PLACES = ("weapon", "implement", "armor", "neck", "arms", "head", "hands",
          "feet", "waist", "ring")


def wearable(ref: str) -> bool:
    row = game().execute("SELECT slot FROM item WHERE ref = ?", (ref,)).fetchone()
    return row is not None and row["slot"] in PLACES


def plus_at(ref: str, level: int) -> int:
    """The bonus this item has at that level, or at its lowest. 0 for none."""
    steps = game().execute(
        "SELECT level, plus FROM item_step WHERE ref = ? ORDER BY level", (ref,)).fetchall()
    under = [s["plus"] for s in steps if s["level"] <= level] or [s["plus"] for s in steps[:1]]
    return (under[-1] or 0) if under else 0


def _bare(sheet: Sheet) -> Gear:
    """What this hero holds and wears, with no magic on any of it."""
    from combat_engine.engine.components import Gear

    from . import fielded

    world, eid = fielded(replace(sheet, kit=[]).character)
    return world.need(eid, Gear)


def refusal(sheet: Sheet, ref: str, gear: Gear | None = None) -> str:
    """Why this hero cannot wear it, for a player to read. `""` if they can."""
    row = game().execute("SELECT * FROM item WHERE ref = ?", (ref,)).fetchone()
    if row is None or row["slot"] not in PLACES:
        return "This is not something to wear."
    who = sheet.character
    if not chargen._has_trait(who, row["requires_trait"]):
        return "Only a hero of another people can use this."
    gear = gear or _bare(sheet)
    if row["slot"] in ("weapon", "implement"):
        arm = (gear.implement if row["slot"] == "implement" else
               gear.off if ref in chargen.OFF_HAND_ONLY else gear.main)
        fits = (row["enh_to"] == "attack_damage" and arm is not None
                and chargen._fits_base(row["base"], arm, gear.armour))
        return "" if fits else "This hero fights with something else."
    if row["slot"] == "arms":
        kind = {1: "light shield", 2: "heavy shield"}.get(gear.shield, "")
        fits = "shield" not in (row["base"] or "") or (kind and (
            "any shield" in row["base"] or kind in row["base"]))
        return "" if fits else "This goes on a shield this hero does not carry."
    if not chargen._fits_base(row["base"], None, gear.armour):
        return "This hero wears another kind of armor."
    return ""


def _made(sheet: Sheet, ref: str) -> Magic | None:
    plus = sheet.packed.get(ref, {}).get("plus", 0) or plus_at(ref, 0)
    return chargen.magic_for(ref, plus=plus, powers=chargen._blocks_of(ref))


def pack(sheet: Sheet, ref: str, level: int) -> None:
    """Something new, into the pack. Of two alike the better bonus is remembered."""
    sheet.carried[ref] = sheet.carried.get(ref, 0) + 1
    plus = plus_at(ref, level)
    held = sheet.packed.setdefault(ref, {"plus": plus, "used": {}})
    held["plus"] = max(held["plus"], plus)


def take_off(sheet: Sheet, slot: str) -> str:
    """What is worn there goes into the pack. The ref, or `""` for nothing."""
    worn = next((k for k in sheet.kit if k["slot"] == slot), None)
    if worn is None:
        return ""
    ref = worn["ref"]
    sheet.kit = [k for k in sheet.kit if k is not worn]
    sheet.carried[ref] = sheet.carried.get(ref, 0) + 1
    sheet.packed[ref] = {
        "plus": worn["plus"],
        "used": {p: sheet.spent.pop(p) for p in worn["powers"] if p in sheet.spent}}
    return ref


def put_on(sheet: Sheet, ref: str) -> str:
    """Wear something out of the pack. `""`, or why not, for a player to read."""
    if sheet.carried.get(ref, 0) < 1:
        return "This is not in the pack."
    if why := refusal(sheet, ref):
        return why
    magic = _made(sheet, ref)
    assert magic is not None
    sheet.carried[ref] -= 1
    before = sheet.packed.get(ref, {})
    if not sheet.carried[ref]:
        del sheet.carried[ref]
        sheet.packed.pop(ref, None)
    take_off(sheet, magic.slot)
    sheet.kit = [*sheet.kit, asdict(magic)]
    sheet.spent |= before.get("used", {})
    return ""


def gain(sheet: Sheet, ref: str, plus: int, gear: Gear | None = None) -> int:
    """How much better off this hero is wearing it: the rise in the bonus, 1 for
    something new in an empty place, 0 for no better or not at all."""
    row = game().execute("SELECT slot, enh_to FROM item WHERE ref = ?", (ref,)).fetchone()
    if row is None or row["slot"] not in PLACES:
        return 0
    worn = next((k["plus"] for k in sheet.kit if k["slot"] == row["slot"]), None)
    if row["enh_to"]:
        up = plus - (worn or 0)
    else:
        up = int(worn is None and bool(chargen._blocks_of(ref)))
    return up if up > 0 and not refusal(sheet, ref, gear) else 0


def who_for(party: Party, ref: str, level: int, otherwise: int) -> int:
    """Which hero a find goes to: of those it helps, who was given least so far, and
    then whom it helps most. `otherwise` if it helps nobody."""
    plus = plus_at(ref, level)
    helped = [(s.finds + len(s.rewards), -up, n) for n, s in enumerate(party.sheets)
              if (up := gain(s, ref, plus))]
    return min(helped)[2] if helped else otherwise


def numbers(sheet: Sheet) -> dict[str, int]:
    """What a player weighs an item by, read off the hero on a board."""
    from combat_engine.engine.components import Gear, Health
    from combat_engine.engine.query import defence, speed
    from combat_engine.engine.types import Defense

    from . import fielded

    world, eid = fielded(sheet.character)
    gear = world.need(eid, Gear)
    out = {"Hit points": world.need(eid, Health).max_hp, "Speed": speed(world, eid)}
    for name, one in (("Armor", Defense.AC), ("Fortitude", Defense.FORT),
                      ("Reflex", Defense.REF), ("Will", Defense.WILL)):
        out[name] = defence(world, eid, one)
    for name, arm in (("Weapon bonus", gear.main), ("Implement bonus", gear.implement)):
        if arm is not None:
            out[name] = arm.enhancement
    return out


def page(campaign: Campaign, slot: int) -> dict:
    """What a hero wears and what in the pack could go on, for the hero page. #2156.

    `places` has every place, empty ones too: `id`, `ref`, `plus`. `pack` has every
    thing carried that is worn: `ref`, `plus`, `count`, `why_not`, and `goes`, which
    says for each place its `id`, what comes `off`, and the numbers it `changes` as
    old and new. Refs only. There is one place for a ring: the board has one.
    """
    sheet = campaign.party.sheets[slot]
    worn = {k["slot"]: k for k in sheet.kit}
    gear, now, pack = _bare(sheet), numbers(sheet), []
    for ref, count in sheet.carried.items():
        row = game().execute("SELECT slot FROM item WHERE ref = ?", (ref,)).fetchone()
        magic = _made(sheet, ref)
        if row is None or magic is None or row["slot"] not in PLACES:
            continue
        why, goes, place = refusal(sheet, ref, gear), [], row["slot"]
        if not why:
            then = numbers(replace(sheet, kit=[
                *(k for k in sheet.kit if k["slot"] != place), asdict(magic)]))
            goes = [{"id": place, "off": [worn[place]["ref"]] if place in worn else [],
                     "changes": {n: (now[n], then[n]) for n in now
                                 if n in then and now[n] != then[n]}}]
        pack.append({"ref": ref, "count": count, "goes": goes, "why_not": why,
                     "plus": magic.plus if magic.enh_to else 0})
    return {"pack": pack, "places": [
        {"id": p, "ref": worn[p]["ref"] if p in worn else "",
         "plus": worn[p]["plus"] if p in worn and worn[p]["enh_to"] else 0}
        for p in PLACES]}


def _theirs(campaign: Campaign, slot: int) -> str:
    return ("" if campaign.controls(slot) == "human"
            else "This hero chooses their own gear.")


def swap_in(campaign: Campaign, slot: int, ref: str, place: str) -> str:
    """A player puts something on. `""`, or why not. Nothing is saved here."""
    row = game().execute("SELECT slot FROM item WHERE ref = ?", (ref,)).fetchone()
    if row is not None and row["slot"] != place:
        return "It does not go there."
    return _theirs(campaign, slot) or put_on(campaign.party.sheets[slot], ref)


def swap_out(campaign: Campaign, slot: int, place: str) -> str:
    """A player takes something off. `""`, or why not. Nothing is saved here."""
    if why := _theirs(campaign, slot):
        return why
    return "" if take_off(campaign.party.sheets[slot], place) else "Nothing is worn there."
