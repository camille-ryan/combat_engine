"""Putting on a magic item the party found or bought. #2156.

Between scenes, never in a fight: a board is laid from the sheet, and its gear
is not looked at again. `Sheet.kit` is what is worn and `Sheet.carried` what is in
the pack; `Sheet.packed` keeps the plus of a packed item and what of it is spent,
so taking a thing off and putting it back on makes nothing fresh.

Some items print a choice made when they are got, such as which spells are in a book.
The answer stays with the item: in `Sheet.packed` as `chose`, and in `Sheet.choices`,
where a fight reads it, while the item is worn. Until the player answers it is the usual
one, and the row that asks is in `open`, or in `Sheet.unasked` while worn. #2520.
"""

from __future__ import annotations

from dataclasses import asdict, replace
from typing import TYPE_CHECKING

from combat_engine import chargen
from combat_engine.db import game

from .module import WORN

if TYPE_CHECKING:  # pragma: no cover - typing only
    from collections.abc import Sequence
    from random import Random

    from combat_engine.engine.components import Gear, Magic

    from . import Party, Sheet
    from .module import Find
    from .save import Campaign

PLACES = WORN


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


def _taken(place: str, gear: Gear) -> tuple[str, ...]:
    """The places a thing there fills. A weapon holds one item: a few wondrous ones
    go on it too, and a sword that is cast through is one thing in the hand."""
    one = gear.main is gear.implement
    if place == "weapon" or (place == "implement" and one):
        return ("weapon", "wondrous", *(["implement"] if one else []))
    return (place,)


def refusal(sheet: Sheet, ref: str, gear: Gear | None = None) -> str:
    """Why this hero cannot wear it, for a player to read. `""` if they can."""
    row = game().execute("SELECT * FROM item WHERE ref = ?", (ref,)).fetchone()
    if row is None or row["slot"] not in PLACES:
        return "This is not something to wear."
    who = sheet.character
    if not chargen._has_trait(who, row["requires_trait"]):
        return "Only a hero of another ancestry can use this."
    gear = gear or _bare(sheet)
    if row["slot"] in ("weapon", "implement"):
        arm = (gear.implement if row["slot"] == "implement" else
               gear.off if ref in chargen.OFF_HAND_ONLY else gear.main)
        fits = (row["enh_to"] == "attack_damage" and arm is not None
                and chargen.goes_on(row, arm, gear.armour, who.cls))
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


def _records(rows: Sequence[str], choices: Sequence[str]) -> list[str]:
    """What was chosen on these rows."""
    return [c for c in choices if any(c.startswith(f"option:{row}:") for row in rows)]


def _facts(sheet: Sheet, magic: Magic) -> set[str]:
    return chargen.item_facts([magic], [*sheet.feats, *sheet.powers])


def _usual(sheet: Sheet, magic: Magic, row: str) -> list[str]:
    """What the game picks where nobody says. It goes by the item, so it never moves."""
    return sorted(chargen.item_choices(
        [row], sheet.build, f"{magic.ref}:{row}", held=_facts(sheet, magic)))


def settle(sheet: Sheet, magic: Magic, chose: Sequence[str]) -> tuple[list[str], list[str]]:
    """What is chosen on an item, with the usual pick where nothing was, and the rows
    whose pick is still the player's: those that leave more than one."""
    out, still = list(chose), []
    for row in chargen.item_asks(magic.powers):
        if _records([row], chose):
            continue
        usual = _usual(sheet, magic, row)
        out += usual
        if len(chargen.options_for(row, _facts(sheet, magic))) > len(usual) > 0:
            still.append(row)
    return out, still


def pack(sheet: Sheet, ref: str, level: int) -> None:
    """Something new, into the pack. Of two alike the better bonus is remembered."""
    sheet.carried[ref] = sheet.carried.get(ref, 0) + 1
    plus = plus_at(ref, level)
    held = sheet.packed.setdefault(ref, {"plus": plus, "used": {}})
    held["plus"] = max(held["plus"], plus)
    if "chose" not in held and (magic := _made(sheet, ref)) and chargen.item_asks(magic.powers):
        held["chose"], held["open"] = settle(sheet, magic, [])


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
    if asks := chargen.item_asks(worn["powers"]):
        chose = _records(asks, sheet.choices)
        sheet.choices = [c for c in sheet.choices if c not in chose]
        sheet.packed[ref] |= {"chose": chose, "open": [a for a in asks if a in sheet.unasked]}
        sheet.unasked = [a for a in sheet.unasked if a not in asks]
    return ref


def put_on(sheet: Sheet, ref: str) -> str:
    """Wear something out of the pack. `""`, or why not, for a player to read."""
    if sheet.carried.get(ref, 0) < 1:
        return "This is not in the pack."
    gear = _bare(sheet)
    if why := refusal(sheet, ref, gear):
        return why
    magic = _made(sheet, ref)
    assert magic is not None
    sheet.carried[ref] -= 1
    before = sheet.packed.get(ref, {})
    if not sheet.carried[ref]:
        del sheet.carried[ref]
        sheet.packed.pop(ref, None)
    for place in _taken(magic.slot, gear):
        take_off(sheet, place)
    sheet.kit = [*sheet.kit, asdict(magic)]
    sheet.spent |= before.get("used", {})
    if chargen.item_asks(magic.powers):
        # One packed before this was kept has no answer, and still has its question.
        chose, still = (before["chose"], before["open"]) if "chose" in before else (
            settle(sheet, magic, []))
        sheet.choices, sheet.unasked = [*sheet.choices, *chose], [*sheet.unasked, *still]
    return ""


def questions(campaign: Campaign) -> list[dict]:
    """What the players' own items still ask them, for a page. #2520.

    `slot` and `name` say whose it is, `ref` is the item and `row` the line of it that
    asks. `picks` of the `options` are to be picked, and `usual` is what it is until then.
    """
    from .maker import FEAT_ASKS

    out = []
    for slot, sheet in enumerate(campaign.party.sheets):
        if campaign.controls(slot) != "human" or sheet.down:
            continue
        worn = [(chargen.magic_for(k["ref"], plus=k["plus"], powers=k["powers"]), row,
                 sheet.choices) for k in sheet.kit for row in sheet.unasked
                if row in k["powers"]]
        packed = [(_made(sheet, ref), row, held["chose"])
                  for ref, held in sheet.packed.items() if held.get("open")
                  # Whoever can't use it isn't asked: it may go to a friend, or be sold.
                  and not refusal(sheet, ref) for row in held["open"]]
        for magic, row, chose in (*worn, *packed):
            usual = [c.rpartition(":")[2] for c in _records([row], chose)]
            offers = list(chargen.options_for(row, _facts(sheet, magic))) if magic else []
            if magic is None or len(offers) <= len(usual):
                continue
            out.append({"slot": slot, "name": campaign.persona(slot).name, "ref": magic.ref,
                        "row": row, "says": FEAT_ASKS[row], "options": offers,
                        "picks": len(usual), "usual": usual})
    return out


def answer(campaign: Campaign, slot: int, row: str, picked: Sequence[str]) -> str:
    """The player settles one. It is asked once. `""`, or why not, for them to read."""
    one = next((q for q in questions(campaign) if q["slot"] == slot and q["row"] == row), None)
    if one is None:
        return "There is nothing to choose there now."
    if len(set(picked)) != one["picks"] or not set(picked) <= set(one["options"]):
        return f"Pick {one['picks']} of what is on the list."
    sheet, took = campaign.party.sheets[slot], [f"option:{row}:{p}" for p in picked]
    if row in sheet.unasked:
        old = _records([row], sheet.choices)
        sheet.choices = [*(c for c in sheet.choices if c not in old), *took]
        sheet.unasked.remove(row)
        return ""
    held = sheet.packed[one["ref"]]
    old = _records([row], held["chose"])
    held["chose"] = [*(c for c in held["chose"] if c not in old), *took]
    held["open"].remove(row)
    return ""


def gain(sheet: Sheet, ref: str, plus: int, gear: Gear | None = None) -> int:
    """How much better off this hero is wearing it: the rise in the bonus, 1 for
    something new in an empty place, 0 for no better or not at all."""
    row = game().execute("SELECT slot, enh_to FROM item WHERE ref = ?", (ref,)).fetchone()
    if row is None or row["slot"] not in PLACES:
        return 0
    gear = gear or _bare(sheet)
    places = _taken(row["slot"], gear)
    worn = max((k["plus"] for k in sheet.kit if k["slot"] in places), default=None)
    if row["enh_to"]:
        up = plus - (worn or 0)
    else:
        up = int(worn is None and bool(chargen._blocks_of(ref)))
    return up if up > 0 and not refusal(sheet, ref, gear) else 0


def who_for(party: Party, ref: str, level: int, otherwise: int) -> int:
    """Which hero a find goes to: of those it helps, who was given least so far, and
    then whom it helps most. `otherwise` if it helps nobody. What has no plus fits
    many and helps few, so whoever has the use of it goes first. #2610."""
    plus = plus_at(ref, level)
    helped = [(s.finds + len(s.rewards), -up, n) for n, s in enumerate(party.sheets)
              if (up := gain(s, ref, plus))]
    if len(helped) > 1 and not has_plus(ref):
        helped = [one for one in helped if helps(
            party.sheets[one[2]], ref, level, able(party.sheets[one[2]]))] or helped
    return min(helped)[2] if helped else otherwise


def _of_kind(level: int, of: Sequence[str], rarity: str) -> list:
    """Every item a find may be, each at the highest level it may have."""
    kinds = of or PLACES
    return game().execute(
        "SELECT i.ref, i.slot, MAX(s.level) AS level, s.plus FROM item i "
        "JOIN item_step s ON s.ref = i.ref WHERE s.level <= ? AND s.cost > 0 "
        f"AND i.slot IN ({', '.join('?' * len(kinds))}) "
        "AND (? = '' OR i.rarity = ?) GROUP BY i.ref ORDER BY i.ref",
        (level, *kinds, rarity, rarity)).fetchall()


#: A place, as the kind of thing a player picks for it.
_KINDS = {"weapon": "weapon", "implement": "tool for casting spells",
          "armor": "suit of armor"}


def picker(campaign: Campaign, one: dict) -> int | None:
    """Whose pick an open find is: a slot, or `None` if no player holds them now."""
    return next((i for i in range(len(campaign.party.sheets))
                 if campaign.controls(i) == "human"
                 and campaign.persona(i).name == one["name"]), None)


def waiting(campaign: Campaign) -> list[dict]:
    """The finds a player has still to pick, for a page. #2216.

    `at` is the number `pick_list` and `run.pick` take, `slot` whose pick it is, and
    `says` what the book allows, in words.
    """
    out = []
    for at, one in enumerate(campaign.picks):
        slot = picker(campaign, one)
        if slot is None:
            continue
        kinds = [_KINDS.get(k, f"thing for the {k}") for k in one["of"]]
        says = " or ".join(kinds) or "thing to wear or wield"
        how = f"{one['rarity'].lower()} " if one["rarity"] else ""
        out.append({"at": at, "slot": slot, "name": one["name"],
                    "says": f"Any {how}magic {says}, up to level {one['level']}."})
    return out


def pick_list(campaign: Campaign, at: int) -> list[dict]:
    """All it may be, the best for whoever picks first. `helps` has the slot of every
    hero who would be better off with it, and `why_not` is why the picker can't."""
    from combat_engine.ratings import rating

    one = campaign.picks[at]
    slot, sheets = picker(campaign, one), campaign.party.sheets
    if slot is None:
        return []
    gears, out = [_bare(s) for s in sheets], []
    for row in _of_kind(one["level"], one["of"], one["rarity"]):
        ref, plus = row["ref"], row["plus"] or 0
        gains = [gain(s, ref, plus, g) for s, g in zip(sheets, gears, strict=True)]
        why = refusal(sheets[slot], ref, gears[slot])
        out.append(((-gains[slot], bool(why), -plus,
                     -(rating(ref, sheets[slot].cls) or 0), -row["level"], ref), {
            "ref": ref, "place": row["slot"], "level": row["level"], "plus": plus,
            "helps": [i for i, up in enumerate(gains) if up], "why_not": why}))
    return [entry for _, entry in sorted(out, key=lambda pair: pair[0])]


def _in_turn(party: Party, of: Sequence[str]) -> list[int]:
    """Whose turn it is for an open find: who was given the least, then who has the
    weakest of that kind."""
    def weakest(sheet: Sheet) -> int:
        worn = {k["slot"]: k["plus"] for k in sheet.kit}
        return min(worn.get(k, 0) for k in of or PLACES)

    return sorted(range(len(party.sheets)), key=lambda n: (
        party.sheets[n].finds + len(party.sheets[n].rewards),
        weakest(party.sheets[n]), n))


def whose_pick(campaign: Campaign, find: Find) -> int | None:
    """The player's hero who picks an open find, or `None`: nobody plays, or the kind
    has nothing in it. The page says the players decide who receives what, so it is
    theirs even where nothing on the list is better. #2234."""
    if not _of_kind(find.level, find.of, find.rarity):
        return None
    return next((n for n in _in_turn(campaign.party, find.of)
                 if campaign.controls(n) == "human"), None)


def choose(party: Party, find: Find, draw: Random) -> tuple[str, int, int] | None:
    """An item where the page leaves the choice open: `(ref, level, slot)`. #2216.

    A page that leaves it open says who gets it when the players can't agree: one
    who has none yet, or else the one whose best is the least.

    So the hero comes first: who was given the least, and then who has the weakest.
    It is the best of its kind that fits them. Of those as good, it is one of the page's
    own level, which is what the page promises, or the nearest below it. Where nobody
    would be better off it is still of the page's kind, for the first who can wear one.
    `None` if nobody can wear any.
    """
    rows, order = _of_kind(find.level, find.of, find.rarity), _in_turn(party, find.of)
    gears = {n: _bare(party.sheets[n]) for n in order}

    def pick(n: int, some: list) -> tuple[str, int, int]:
        near = max(r["level"] for r in some)
        got = chargen._pick_item(
            [r for r in some if r["level"] == near], party.sheets[n].cls, draw)
        return got["ref"], got["level"], n

    for n in order:
        gains = [(gain(party.sheets[n], r["ref"], r["plus"] or 0, gears[n]), r) for r in rows]
        if top := max((g for g, _ in gains), default=0):
            return pick(n, [r for g, r in gains if g == top])
    for n in order:
        if fits := [r for r in rows if not refusal(party.sheets[n], r["ref"], gears[n])]:
            return pick(n, fits)
    return None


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


def has_plus(ref: str) -> bool:
    row = game().execute("SELECT enh_to FROM item WHERE ref = ?", (ref,)).fetchone()
    return bool(row and row["enh_to"])


def able(sheet: Sheet) -> dict[str, float]:
    """Their `numbers`, what they add to a check in each skill they are trained in, and
    how hard they hit."""
    from combat_engine.engine import skills
    from combat_engine.engine.components import Skills
    from combat_engine.policy import spending

    from . import fielded

    world, eid = fielded(sheet.character)
    return numbers(sheet) | spending.deals(world, eid) | {
        skill: skills.modifier(world, eid, skill) for skill in world.need(eid, Skills).trained}


def helps(sheet: Sheet, ref: str, level: int, now: dict[str, float]) -> bool:
    """Whether anything this hero is `able` to do goes up with it on, in a place that is
    empty. #2610.

    Read off the hero, so what helps only now and then, as in a grab or on a mount,
    doesn't count. One with a plus always helps: `gain` has compared it.
    """
    if has_plus(ref):
        return True
    magic = chargen.magic_for(ref, plus=plus_at(ref, level), powers=chargen._blocks_of(ref))
    then = able(replace(sheet, kit=[*sheet.kit, asdict(magic)])) if magic else {}
    return any(then.get(k, n) > n + 0.01 for k, n in now.items())


def page(campaign: Campaign, slot: int) -> dict:
    """What a hero wears and what in the pack could go on, for the hero page. #2156.

    `places` has every place, empty ones too: `id`, `ref`, `plus`. `pack` has every
    thing carried that is worn: `ref`, `plus`, `count`, `why_not`, and `goes`, which
    says for each place its `id`, what comes `off`, and the numbers it `changes` as
    old and new. Refs only. There is one place for a ring: the board has one.
    """
    sheet = campaign.party.sheets[slot]
    worn = {"weapon" if k["slot"] == "wondrous" else k["slot"]: k for k in sheet.kit}
    gear, now, pack = _bare(sheet), numbers(sheet), []
    for ref, count in sheet.carried.items():
        row = game().execute("SELECT slot FROM item WHERE ref = ?", (ref,)).fetchone()
        magic = _made(sheet, ref)
        if row is None or magic is None or row["slot"] not in PLACES:
            continue
        why, goes, place = refusal(sheet, ref, gear), [], row["slot"]
        if not why:
            fills = _taken(place, gear)
            then = numbers(replace(sheet, kit=[
                *(k for k in sheet.kit if k["slot"] not in fills), asdict(magic)]))
            goes = [{"id": place, "off": [worn[p]["ref"] for p in fills if p in worn],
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
    sheet = campaign.party.sheets[slot]
    off = take_off(sheet, place) or (place == "weapon" and take_off(sheet, "wondrous"))
    return "" if off else "Nothing is worn there."
