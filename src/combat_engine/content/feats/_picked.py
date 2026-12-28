"""What a feat's taker chose, asked of the blow being struck. #2443."""

from __future__ import annotations

from typing import Any

from combat_engine.chargen.picks import kinds_of
from combat_engine.engine import Cast
from combat_engine.engine.components import Gear
from combat_engine.engine.query import swung


def through_chosen(c: Cast, key: str) -> bool:
    """Is the implement in hand of the kind chosen for `key`? True when nobody chose."""
    kind = c.chosen_option(key)
    gear = c.world.get(c.me, Gear)
    return kind is None or (gear is not None and kind in kinds_of(gear.implement))


def group_for(c: Cast, key: str) -> str:
    """The weapon group chosen for `key`, or that of the weapon in hand."""
    gear = c.world.get(c.me, Gear)
    arm = gear.main if gear is not None else None
    return c.chosen_option(key) or (arm.group if arm is not None else "")


def swung_from(c: Cast, group: str, ctx: dict[str, Any]) -> bool:
    """Was this blow struck with a weapon of that group?"""
    arm = swung(c.world, c.me, ctx)
    return bool(group) and arm is not None and (arm.group == group or group in arm.properties)
