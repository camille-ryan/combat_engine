"""What the backgrounds with a benefit of their own give. #2419.

100 pages print a "Benefit:" of their own, and 93 of those list no skill to pick
from. Read off each page by hand. What the code does not do yet is in `owed`, so
the hero page can say so. A page with nothing here gives nothing yet.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Benefit:
    #: Skills it puts on the class's list.
    learns: tuple[str, ...] = ()
    #: What it adds to: a skill, or "initiative".
    bonus: dict[str, int] = field(default_factory=dict)
    #: What does not work yet: "language", or "other" for the rest of the page.
    owed: tuple[str, ...] = ()


def _both(value: int, *skills: str, owed: tuple[str, ...] = ()) -> Benefit:
    """The commonest page: on the class's list, and a bonus to each."""
    return Benefit(skills, dict.fromkeys(skills, value), owed)


_TONGUE = ("language",)
_OTHER = ("other",)
_ALL_OWED = Benefit(owed=_OTHER)

BENEFITS: dict[str, Benefit] = {
    "x6_1": _both(2, "diplomacy", owed=_TONGUE),
    "x6_2": _both(1, "perception", owed=_TONGUE),
    "x6_3": _ALL_OWED,
    "x6_4": _both(1, "streetwise", "thievery"),
    "x6_5": _both(2, "streetwise", owed=_TONGUE),
    "x6_6": _ALL_OWED,
    "x6_7": _ALL_OWED,
    "x6_8": _both(2, "thievery", owed=_OTHER),
    "x6_9": Benefit(bonus={"initiative": 1}, owed=_OTHER),
    "x6_10": Benefit(owed=("language", "other")),
    "x6_11": Benefit(bonus={"perception": 2}),
    "x6_12": _both(2, "dungeoneering", owed=_TONGUE),
    "x6_13": _both(1, "athletics", "nature"),
    "x6_14": _both(2, "nature", owed=_TONGUE),
    "x6_15": _both(1, "arcana", "nature"),
    "x6_16": Benefit(owed=("language", "other")),
    "x6_17": _ALL_OWED,
    "x6_18": Benefit(owed=("language", "other")),
    "x6_19": _both(1, "stealth", "thievery"),
    "x6_20": Benefit(owed=("language", "other")),
    "x6_21": _ALL_OWED,
    "x6_22": _both(3, "endurance"),
    "x6_23": _both(1, "acrobatics", "athletics"),
    "x6_24": _both(1, "arcana", "history"),
    "x6_25": _ALL_OWED,
    "x6_26": _both(2, "athletics"),
    "x6_27": Benefit(bonus={"initiative": 1}, owed=_OTHER),
    "x6_28": _both(2, "insight", owed=_OTHER),
    "x6_29": _both(3, "intimidate"),
    "x6_30": _ALL_OWED,
    "x6_31": _both(1, "diplomacy", "insight"),
    "x6_33": _both(1, "history", "dungeoneering"),
    "x6_34": _ALL_OWED,
    "x6_35": _both(3, "endurance"),
    "x6_36": _both(1, "bluff", "insight"),
    "x6_37": _both(1, "arcana", "history"),
    "x6_38": _both(1, "bluff", "thievery"),
    "x6_39": _both(1, "stealth", "perception"),
    "x6_40": _both(1, "nature", "perception"),
    "x6_41": _both(2, "nature", owed=_TONGUE),
    "x6_42": _both(2, "insight", owed=_TONGUE),
    "x6_43": _both(1, "perception", "insight"),
    "x6_44": _ALL_OWED,
    "x6_45": _both(1, "bluff", "thievery"),
    "x6_46": _both(1, "intimidate", "streetwise"),
    "x6_47": _both(1, "athletics", "streetwise"),
    "x6_48": _both(3, "religion"),
    "x6_49": Benefit(bonus={"initiative": 1}, owed=_OTHER),
    # The player picks the skill, and nothing asks yet.
    "x6_50": _ALL_OWED,
    "x6_51": _both(3, "history"),
    "x6_52": _both(1, "arcana", "bluff"),
    "x6_53": _both(1, "intimidate", "thievery"),
    "x6_54": _ALL_OWED,
    "x6_55": _both(2, "religion", owed=_TONGUE),
    "x6_56": _ALL_OWED,
    "x6_57": _ALL_OWED,
    "x6_58": _ALL_OWED,
    "x6_59": _both(1, "nature"),
    "x6_60": _both(3, "streetwise"),
    "x6_61": _ALL_OWED,
    "x6_62": _ALL_OWED,
    "x6_63": _both(1, "endurance", "perception"),
    "x6_64": _ALL_OWED,
    "x6_65": _both(1, "bluff", "stealth"),
    "x6_66": _both(1, "arcana", "stealth"),
    "x6_67": _both(1, "athletics", "thievery"),
    "x6_68": _both(1, "diplomacy", "streetwise"),
    "x6_69": _both(1, "bluff", "perception"),
    "x6_70": _both(1, "arcana", "dungeoneering"),
    "x6_71": _ALL_OWED,
    "x6_72": _both(1, "history", "intimidate"),
    "x6_73": Benefit(bonus={"diplomacy": 1}, owed=_OTHER),
    "x6_74": Benefit(("history",), {"history": 1, "initiative": 1}),
    "x6_75": _ALL_OWED,
    "x6_76": _both(1, "perception", "insight"),
    "x6_77": _ALL_OWED,
    # These seven list skills to pick from too, and that pick works.
    "x6_163": _ALL_OWED,
    "x6_164": _ALL_OWED,
    "x6_165": _ALL_OWED,
    "x6_166": _ALL_OWED,
    "x6_167": _ALL_OWED,
    "x6_168": _ALL_OWED,
    "x6_169": _ALL_OWED,
    "x6_272": Benefit(bonus={"diplomacy": 2}, owed=_OTHER),
    # As x6_50, and a language.
    "x6_276": Benefit(owed=("language", "other")),
    "x6_282": _ALL_OWED,
    "x6_523": Benefit(bonus={"arcana": 2, "dungeoneering": 2}, owed=_OTHER),
    "x6_570": _ALL_OWED,
    "x6_595": Benefit(bonus={"acrobatics": 2, "diplomacy": 2}),
    "x6_747": _both(2, "history", owed=("language", "other")),
    # The bonuses of these are for some checks only, or while shifting.
    "x6_748": Benefit(("stealth", "nature"), owed=_OTHER),
    "x6_749": _ALL_OWED,
    "x6_750": Benefit(owed=("language", "other")),
    "x6_751": Benefit(owed=("language", "other")),
    "x6_752": Benefit(("intimidate",), owed=("language", "other")),
    "x6_753": Benefit(owed=("language", "other")),
    "x6_754": Benefit(("athletics",), owed=("language", "other")),
    "x6_755": Benefit(("nature",), owed=("language", "other")),
    "x6_756": Benefit(("bluff", "diplomacy"), owed=("language", "other")),
    "x6_757": _both(2, "stealth", owed=_TONGUE),
}
