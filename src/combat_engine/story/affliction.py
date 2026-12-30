"""Diseases the party carries between scenes, and how they move. #948.

**69 diseases are fully extracted and nothing ticked one.** The ETL half
has been done for a while -- `disease` carries `check_skills`,
`worsen_dc`, `improve_dc`, `dc_shape` and `stages` -- so a party could
catch one and then carry it forever at whatever stage it arrived at,
because no reader existed and no rest rolled anything.

This is steps 1 and 2 of `#948`: the state on `story.Sheet` and the roll
at an extended rest.

**Step 4 landed in `503512fb` and this said it had not.** `Cast.contract`
and `Cast.expose` are live at **54 call sites across 33 files, 23 distinct
refs** -- so something does inflict a disease, and has for a while.

**Step 3 is now writable, and both reasons this paragraph gave for it not
being are gone.** It said *"nothing reads `Afflictions.contracted` to apply
a stage's effect, so an `x5_` row would have no caller, and `spec.py` has
no `disease` branch, so no author can be handed a brief for one"*. Live:

* `turns.arm_afflictions` is the caller -- it runs the `x5_` row whose ref
  **is** the disease's, once per fight, and `Cast.stage` is what the body
  branches on;
* `story._wear` carries `Sheet.afflictions` onto the board's
  `Afflictions.contracted`, which nothing did -- a disease was recorded by
  `harvest` and then forgotten by the next board, measured as no
  `Afflictions` component at all;
* `spec.py`'s `_disease` renderer landed in `2203a8cf` and carries both
  DCs, the skill, the level, `dc_shape` and the stage count.

So the rows are a token spend rather than an impossibility. The remaining
69 are still unwritten; what changed is that writing one is no longer the
drawable-and-inert shape.

**The roll follows `run.weather`'s shape and not a new one.** That function
already rolls a party-wide Endurance check between scenes -- lay a
`table.Table` over the party, then `board.check(slot, skill, target)` --
and a disease check is the same question asked against a different DC. A
second mechanism for the same thing is how two answers to one question
start disagreeing.

## What ticks and what does not, measured rather than assumed

    dc_shape          fixed 58   band 8   source_level 2   encounter_level 1
    rows with no level           8   -- exactly the band ones
    check_skills      endurance 60   insight/wisdom/arcana 3   EMPTY 4
    fixed + in band 1-10         31

Only `fixed` ticks, and `TRACKED` says so. The other eleven are refused
**by name in the return value** rather than skipped quietly:

* **`band`** prices its DC off a level band and all eight carry no level at
  all, so there is nothing to resolve it against -- `query.difficulty`
  answers `None` for exactly this case and `#491` records why. A band DC
  with no level is not a hard lookup, it is an absent one.
* **`source_level` and `encounter_level`** price off the creature or the
  encounter that inflicted it, and a `Sheet` carries neither. Tracking
  those needs the infliction to record its source, which is not state that
  exists.
* **four rows name no check skill**, so there is no roll to make. A disease
  that cannot be checked cannot improve or worsen by this rule.

Measured, and the partition is exact:

    tickable                     53
    refused                      16   8 band, 4 no skill, 2 source_level,
                                      1 encounter_level, 1 a choice of two
    ---------------------------------
                                 69

**53 and 16, not the 38 and 31 I first wrote here.** That pair was
arithmetic off the `dc_shape` histogram rather than off the rows, and it
double-counted: a row with no check skill is usually also one of the
shapes already refused. `printed()` and `refused()` partition the table
and `drivers.affliction` asserts they sum to 69, so the figure cannot
drift from the code again.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from typing import TYPE_CHECKING, Any

from .line import Line, Thing

if TYPE_CHECKING:
    # Under `TYPE_CHECKING` only: this module is imported by `run.py`, which
    # `story/__init__.py` does not import, and a real import here would make
    # the pair a cycle. `from __future__ import annotations` above is what
    # lets the annotation be a string at runtime.
    from . import Party

#: The DC shapes this can resolve. See the module docstring for the other
#: three and why each is refused.
TRACKED = ("fixed",)

#: The stage a cured character is at. Stage counting runs **upward into the
#: disease**: 0 is cured and the worst stage is `Printed.stages - 1`, which
#: is the direction the printed stage tracks are written in.
#:
#: **This said `Printed.stages` was "as bad as it gets" and that was the
#: wrong end of an off-by-one.** `disease.stages` is a **count** of printed
#: paragraphs and every page prints a stage 0 -- *"the target recovers"* --
#: so a page printing stages 0 to 3 stores `stages = 4`. Measured: all 69
#: rows, `stages == top printed stage + 1`, no exceptions.
#:
#: The cost was real and silent. `tick` capped a worsening at `stages`, so a
#: character at the worst printed stage could be pushed one past it, to a
#: stage with no paragraph -- proven reachable, `[2, 3, 4]` from stage 3 of a
#: four-count disease over 40 seeds. The disease then did **nothing**, since
#: `arm_afflictions` runs the row and every branch declines, and the line
#: said "stage 4 of 4". Invisible until `#948`'s rows existed to decline.
CURED = 0


#: The cards that kill, and the stage that does it. The last three print no such
#: stage: at their worst one the hero still rolls, can't get better, and dies of a roll
#: that would make it worse. #1389. On a 24 there `x5_59` turns the hero into a monster,
#: and that is left out.
KILLS = {"x5_15": 4, "x5_18": 3, "x5_41": 3, "x5_48": 3, "x5_50": 3, "x5_58": 3,
         "x5_61": 3, "x5_66": 4, "x5_59": 4, "x5_81": 4, "x5_91": 4}

#: Whoever has one of these begins the day without an action point, and gains none from
#: the stage named on.
DRAINS = {"x5_16": 2}


def gains_points(sheet: Any) -> bool:
    """Whether a milestone gives this hero an action point."""
    return not any(sheet.afflictions.get(ref, 0) >= at for ref, at in DRAINS.items())


def worst(got: Printed) -> int:
    """The highest stage this disease prints, which is one below its count.

    One place for the arithmetic rather than two, because `tick` needs it
    to cap a worsening **and** to report how bad the stage is -- and the
    first version of this had the raw count in both, so the cap and the
    wording were wrong together and looked consistent.
    """
    return max(CURED, got.stages - 1)


@dataclass(frozen=True)
class Printed:
    """One disease's numbers, as the page prints them."""

    ref: str
    level: int
    skill: str
    improve_dc: int
    worsen_dc: int
    stages: int
    #: The highest stage with a check. Past it only the ritual helps: `cure.py`.
    checks: int


def _checks(spec: str) -> int:
    """The highest stage with a check: *"makes an Endurance check if it is at stage 1, 2,
    or 3"*. 0 for a card that does not say, and `refused` names it."""
    said = re.search(r"if it is at stage([^.]*)\.", spec or "")
    return max(map(int, re.findall(r"\d+", said[1])), default=0) if said else 0


@lru_cache(maxsize=1)
def printed() -> dict[str, Printed]:
    """Every tickable disease by ref. Read once; `game.db` does not move.

    A row is tickable when its DC shape is one this can resolve **and** it
    names exactly one check skill. One row names two (`arcana,insight`),
    which the page means as a choice -- and a choice is a decision about
    which skill the character uses, not arithmetic, so it is left out
    rather than guessed at by taking the first.
    """
    from combat_engine.db import game

    out: dict[str, Printed] = {}
    for ref, level, skills, worsen, improve, shape, stages, spec in game().execute(
        "SELECT ref, level, check_skills, worsen_dc, improve_dc, "
        "dc_shape, stages, spec FROM disease"
    ):
        if shape not in TRACKED:
            continue
        skill = (skills or "").strip()
        if not skill or "," in skill or not (checks := _checks(spec)):
            continue
        try:
            out[ref] = Printed(
                ref=ref, level=int(level), skill=skill,
                improve_dc=int(improve), worsen_dc=int(worsen),
                stages=int(stages),
                checks=checks,
            )
        except (TypeError, ValueError):
            # A row whose numbers do not parse is an extraction fault and
            # is dropped rather than defaulted: a disease with an invented
            # DC would tick wrongly and silently, which is worse than one
            # that does not tick.
            continue
    return out


def refused() -> dict[str, str]:
    """Every disease this cannot tick, and the reason. #948.

    **Named rather than counted**, because the count alone cannot be acted
    on: a reader asking why a party's disease never moves needs to know it
    is a band DC with no level and not that 31 of 69 are missing.
    """
    from combat_engine.db import game

    out: dict[str, str] = {}
    for ref, level, skills, shape, spec in game().execute(
        "SELECT ref, level, check_skills, dc_shape, spec FROM disease"
    ):
        skill = (skills or "").strip()
        if shape not in TRACKED:
            why = f"dc_shape={shape!r}"
            if not str(level or "").strip():
                why += " and no level to resolve it against"
            out[ref] = why
        elif not skill:
            out[ref] = "names no check skill, so there is no roll to make"
        elif "," in skill:
            out[ref] = f"names a choice of skills ({skill}), which is a decision"
        elif not _checks(spec):
            out[ref] = "does not say at which stages there is a check"
    return out


#: What an illness is called when nobody has its name. #1945.
_ILL = "a disease"

#: How it went overnight, for a player.
_WENT = {"improves": "is getting better", "worsens": "is getting worse",
         "holds": "is no better and no worse"}


#: The three ways a night can go, the worst first.
_BETTER = ("worsens", "holds", "improves")


def _way(total: int, got: Printed) -> str:
    if total >= got.improve_dc:
        return "improves"
    # The page prints "N or lower".
    return "worsens" if total <= got.worsen_dc else "holds"


def _cared(by: str) -> str:
    return f", thanks to the {by}'s care" if by else ""


def tick(party: Party, seed: int) -> list[Line]:
    """Roll each afflicted character's check at an extended rest. #948.

    One line per character who rolled, saying which way it went. `[]` when
    nobody is afflicted.

    **This said "nothing inflicts a disease yet" and that is false since
    `503512fb`** -- `c.contract` and `c.expose` have 54 call sites across 33
    files, 22 of whose 23 refs are in the tickable 53. So an empty list is
    now a party that has caught nothing rather than a writer that does not
    exist. Still worth saying plainly, for the original reason: an empty
    list is otherwise indistinguishable from a broken tick.

    Reach the improve DC and the stage falls by one; roll the worsen DC or
    lower and it rises by one; between the two and it holds, which is the printed
    three-way outcome rather than a pass/fail. A stage reaching `CURED` is
    dropped from the sheet -- a cured disease is not a disease at stage
    zero, and leaving it would make `afflictions` a history rather than a
    state.

    The board is laid once for the whole party, as `run.weather` lays one:
    `Table.check` reads each character's own modifier off it, so a table
    per character would be the same answer at four times the cost.
    """
    from combat_engine.story import table as table_mod

    sheets = list(getattr(party, "sheets", []) or [])
    if not any(getattr(s, "afflictions", None) for s in sheets):
        return []
    known = printed()
    board = table_mod.lay(party, seed=seed)
    said: list[Line] = []
    for slot, sheet in enumerate(sheets):
        if sheet.down:
            continue
        who = sheet.cls.replace("-", " ")
        for ref, stage in sorted(dict(sheet.afflictions).items()):
            got = known.get(ref)
            if got is None:
                # Carried but not tickable -- `refused` says why. Left on
                # the sheet rather than dropped: the party still has it.
                continue
            last = stage + 1 == KILLS.get(ref) and stage > got.checks
            if stage > got.checks and not last:
                said.append(Line(
                    f"{sheet.cls}'s {ref} has no more checks -- stage {stage}", "note",
                    f"The {who} is badly ill with {_ILL}. Rest will not help any more, "
                    "only a ritual that cures it.", (Thing(ref, _ILL),)))
                continue
            # **One roll, compared against both DCs**, and this is the half
            # that was wrong in the first draft. Calling `check` twice --
            # once per DC -- throws two d20s for one printed check, so a
            # character could clear the improve DC on one die and fail the
            # worsen DC on the other, which is two outcomes at once and
            # twice the dice. `CheckResult.total` is what makes the
            # three-way comparison possible off a single throw.
            went, by = _way(board.check(slot, got.skill, got.improve_dc).total, got), ""
            # An ally who stays by them through the rest rolls Heal, and the
            # better of the two counts. Only ever for an Endurance check. #1389.
            nurse = (board.best("heal", exclude={slot})
                     if got.skill == "endurance" else -1)
            if nurse >= 0:
                care = _way(board.check(nurse, "heal", got.improve_dc).total, got)
                if _BETTER.index(care) > _BETTER.index(went):
                    went, by = care, sheets[nurse].cls.replace("-", " ")
            if last and went == "improves":
                went, by = "holds", ""
            if went == "worsens" and stage + 1 == KILLS.get(ref):
                # Past saving, and whoever called takes them out of the party.
                sheet.max_hp = max(1, sheet.max_hp)
                sheet.hp = -sheet.max_hp
                said.append(Line(f"{sheet.cls} dies of {ref}", "scene",
                                 f"The {who} dies of {_ILL} in the night.",
                                 (Thing(ref, _ILL),)))
                break
            now = {"improves": stage - 1, "holds": stage,
                   "worsens": min(stage + 1, worst(got))}[went]
            if now <= CURED:
                del sheet.afflictions[ref]
                said.append(Line(
                    f"{sheet.cls} shakes off {ref}", "note",
                    f"The {who} shakes off {_ILL}{_cared(by)}.", (Thing(ref, _ILL),)))
                continue
            sheet.afflictions[ref] = now
            said.append(Line(
                f"{sheet.cls}'s {ref} {went} -- stage {now} of {worst(got)}",
                "note",
                f"The {who} is still ill with {_ILL}, and {_WENT[went]}{_cared(by)}.",
                (Thing(ref, _ILL),),
            ))
        if not sheet.down and any(ref in DRAINS for ref in sheet.afflictions):
            sheet.action_points = 0
            said.append(Line(f"{sheet.cls} starts the day with no action point", "note",
                             f"The {who} is too ill to have an action point today."))
    return said
