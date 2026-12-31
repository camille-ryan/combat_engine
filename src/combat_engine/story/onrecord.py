"""Whether a new sentence goes against what is on record, asked for one letter. #2666.

The form it replaces copied out the line of the record first, most of a second for each
sentence while the player waits. One letter and how likely it was says as much.

On 180 lines written by somebody who had not seen this: 71 of 76 clashes caught against 60
by the form, 1 of 104 good lines stopped against 4, and 0.07 to 0.3 seconds against 0.6.
**The whole record is shown**, not only the lines that share a word: with those alone it
caught 63.
"""

from __future__ import annotations

from collections.abc import Iterable

from . import llm

#: Measured as it stands. A verbatim literal.
_SYSTEM = """\
You keep the record of a story, and somebody has said a new line. Hold it against the record.

S = it says again what a line of the record says, in other words.
C = it goes against the record: if the record is right, the new line is wrong.
N = the record says nothing about it, for or against. Something new about the same person \
or place is N.

Answer with one letter."""

#: Invented, every one, and measured with the words above.
_SHOWN: tuple[tuple[tuple[str, ...], tuple[tuple[str, str], ...]], ...] = (
    (("Old Hesk keeps the lock on the canal.",
      "He has two daughters, both gone to sea.",
      "The lock was built by his grandfather.",
      "The bridge upstream fell in the spring flood."),
     (("My girls are sailors now, the pair of them.", "S"),
      ("I never had any children.", "C"),
      ("The water's cold enough to stop your heart this month.", "N"),
      ("You can cross on the bridge, a short way up.", "C"),
      ("It was my grandfather who put these gates in.", "S"),
      ("Hesk likes a pipe after supper.", "N"))),
    (("The bakery on Fuller Street belongs to Nan Orrick.",
      "Her oven has been cold since her brother was arrested.",
      "The watch came for him at dawn on market day.",
      "Nobody has been told why."),
     (("Fresh loaves every morning, come by tomorrow!", "C"),
      ("They took my brother while it was still half dark.", "S"),
      ("The watch told me he had robbed a priest.", "C"),
      ("My brother is a gentle man, whatever they say.", "N"),
      ("This street floods when it rains.", "N"),
      ("I'm only minding the place, it's my uncle's bakery.", "C"))),
    (("A white stag is seen at the wood's edge every new moon.",
      "The forester Pell has sworn to shoot it.",
      "Pell lost his left eye to a branch as a boy.",
      "The chapel in the wood lies north of the stream."),
     (("Pell has seen that stag, and wants it dead.", "S"),
      ("Pell looked at me with both eyes wide.", "C"),
      ("Follow the stream south and you'll come to the chapel.", "C"),
      ("The stag's hide would fetch a good price.", "N"),
      ("Good day to you, travellers.", "N"),
      ("It comes with the new moon, always just there by the trees.", "S"))),
)

#: The same as, clashes with, nothing about.
_LETTERS = ("S", "C", "N")

#: More likely a clash than everything else together.
ENOUGH = .5

#: As many lines of a record as were ever tried at once.
MOST = 10


def shown(near: list[str], record: Iterable[str]) -> list[str]:
    """What of the record is put in front of the model, in the record's own order.

    All of a short one. Of a long one the lines nearest to what was said, and then the
    latest.
    """
    lines = list(dict.fromkeys(record))
    kept = list(dict.fromkeys((*near, *reversed(lines))))[:MOST]
    return [x for x in lines if x in kept]


def _put(record: Iterable[str], line: str) -> str:
    return ("THE RECORD:\n" + "\n".join(f"- {x[:300]}" for x in dict.fromkeys(record))
            + f"\n\nTHE NEW LINE: {line.strip()}")


def against(role: llm.Role, line: str, record: list[str]) -> bool | None:
    """Does it go against the record? `None` when the model gave no odds."""
    messages = [{"role": "system", "content": _SYSTEM}]
    for of, lines in _SHOWN:
        for says, letter in lines:
            messages += [{"role": "user", "content": _put(of, says)},
                         {"role": "assistant", "content": letter}]
    odds = llm.odds(role, [*messages, {"role": "user", "content": _put(record, line)}],
                    _LETTERS)
    return odds["C"] > ENOUGH if odds else None
