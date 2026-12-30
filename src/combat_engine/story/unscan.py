"""Words a scanner misread, put right by rule. #2353.

A scanned page has "8raspin8" for "grasping", "theforest" run together and "f loor" cut
in two. Whatever reads the page after that gets it wrong or reads it out to the players.
Asked to mend a paragraph, a small model put back about half and changed names.

**A word is only changed into one the books use.** `library` counts the words of every
imported book. A word it knows stays as it is. For one it does not, the letters a scanner
mixes up are swapped until it does, or it is parted into two known words, or joined with
the piece next to it. What none of these makes known stays as the scan has it, so a name
nobody has heard of is safe.
"""
from __future__ import annotations

import functools
import re
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any

#: Seen this often, a word is a word and not a slip.
COMMON = 3
#: Seen this often, a long word may be what another was meant to be.
MEANT = 10
#: Seen this often, it can be half of two words run together.
OFTEN = 60
#: A name used this many times as often as another is the right one of the two.
SURE = 5
ENGLISH = Path("/usr/share/dict/words")

#: What a scanner reads, and what was printed.
_SWAPS = (
    ("8", "g"), ("0", "o"), ("1", "l"), ("1", "i"), ("5", "s"), ("6", "b"), ("9", "g"),
    ("l1", "h"), ("li", "h"), ("lt", "h"), ("ll", "h"), ("rn", "m"), ("m", "rn"), ("cl", "d"),
    ("d", "cl"), ("ii", "n"), ("ri", "n"), ("tt", "n"), ("vv", "w"), ("l", "i"), ("i", "l"),
    ("l", "t"), ("t", "l"), ("c", "e"), ("e", "c"), ("o", "a"), ("a", "o"), ("n", "u"),
    ("u", "n"), ("h", "b"), ("b", "h"), ("j", "f"), ("j", "l"), ("f", "t"), ("t", "f"),
    ("/", "l"), ("/", "i"), ("!", "l"), ("|", "l"), ("~", "e"), ("~", "u"), ("~", "a"),
    ("~", "o"), ("<", "c"), ("\\", "l"), ("\u00b7", ""), (")", "l"), ("i/", "n"))
#: And a sloping g. Tried after the others: chained with them it makes words of anything.
_SLOPING = (*_SWAPS, ("a", "g"), ("b", "g"), ("lj", "g"))
#: A number, dice, a room, an old rule's name, a web address: digits that belong there.
_FINE = re.compile(
    r"\d+(?:d\d+)?(?:[+-]\d+)?|\d*d\d+s?|\d+(?:st|nd|rd|th|TH|s|x|gp|sp|cp|pp|lb|ft)"
    r"|(?:[A-Z]{1,2}|[a-z]|pp)\d{1,3}[a-z]?|\d+[a-zA-Z]|[A-Z]{2,}\d+|(?:Str|Con|Dex|Int|Wis|Cha)\d+.*|.*/[A-Z]\d.*|(?:.*\D)?\d+/\d+.*|(?:http|www).*|.*\.(?:com|org|net).*")
_TOKEN = re.compile(
    r"(?<![\w+])[a-zA-Z0-9/!|~<\\\u00b7)]*[a-zA-Z][a-zA-Z0-9/!|~<\\\u00b7)]*(?![\w+'\u2019\u00ad-])")
#: What is run together with its neighbour is nearly always one of these.
_BEFORE = frozenset((
    "of", "the", "and", "to", "in", "you", "your", "from", "with", "for", "their", "is",
    "on", "at", "by", "or", "as", "if", "off"))
_AFTER = frozenset(("the", "from", "of", "and", "you", "your", "to", "their", "with"))
#: Before a capital: "inForm" and "InSight" are something else.
_CAPITAL = frozenset(("of", "if", "the", "and", "from", "with", "for", "by", "at"))


_NOBODY: Counter[str] = Counter()


def library(root: Path) -> Counter[str]:
    """Every word of every imported book, counted.

    A badly read book makes the same slip twenty times over. A word only such books
    have, one mix-up away from an English one, is that slip and vouches for nothing.
    """
    known: Counter[str] = Counter()
    doubt: Counter[str] = Counter()
    for folder in root.glob("*/pages"):
        text = "\n".join(p.read_text(errors="ignore") for p in folder.glob("*.txt"))
        # Only whole words: "8raspin8" is no evidence for "raspin".
        (doubt if rough(text) else known).update(re.findall(
            r"(?<![^\s(\"\u201c\u2018'-])[a-z]+(?![^\s.,;:!?)\"\u201d\u2019'-])",
            text.lower()))
    if ENGLISH.exists():
        for w in ENGLISH.read_text(errors="ignore").split():
            if w.islower():
                known[w] += COMMON
    for w, times in doubt.items():
        # Asked first only because it is quick.
        if _known(w, known) or not _swapped(
                w, known, MEANT if len(w) > 6 else OFTEN, 1, _SLOPING):
            known[w] += times
    return known


_shelf = functools.cache(library)


@functools.cache
def _english(path: Path) -> frozenset[str]:
    return frozenset(path.read_text(errors="ignore").split()) if path.exists() else frozenset()


@functools.cache
def _book(folder: Path) -> tuple[bool, Counter[str]]:
    text = "\n".join(f.read_text(errors="replace") for f in sorted(folder.glob("*.txt")))
    return rough(text), names(text)


def pages(root: Path, module_id: str, lo: int, hi: int) -> list[str]:
    """Each page of the range that is there, mended. The files stay as scanned."""
    folder = root / module_id / "pages"
    found = [folder / f"{n:04d}.txt" for n in range(lo, hi + 1)]
    badly, ours = _book(folder)
    return [unscan(f.read_text(errors="replace"), _shelf(root), badly=badly, ours=ours)
            for f in found if f.exists()]


def scenes(raw: dict[str, Any], root: Path) -> dict[str, Any]:
    """An import whose kept answers were read before a slip in them could be mended."""
    badly, ours = _book(root / raw["id"] / "pages")

    def right(x: Any) -> Any:
        if isinstance(x, list):
            return [right(one) for one in x]
        return unscan(x, _shelf(root), badly=badly, ours=ours) if isinstance(x, str) else x

    def told(what: dict[str, Any], keys: tuple[str, ...]) -> dict[str, Any]:
        return {k: right(v) if k in keys else v for k, v in what.items()}
    return {**raw, "scenes": [
        {**told(s, ("sets",)), **({"npcs": [told(n, ("knows", "hides", "wants"))
                                            for n in s["npcs"]]} if s.get("npcs") else {}),
         **{part: [told(row, ("what", "win", "says", "fact")) for row in s[part]]
            for part in ("primary", "secondary", "notices", "lore") if s.get(part)},
         **({"hurdles": [{**told(h, ("sets",)), **({"primary": [
             told(row, ("what",)) for row in h["primary"]]} if h.get("primary") else {})}
                         for h in s["hurdles"]]}
            if s.get("hurdles") else {})}
        for s in raw["scenes"]]}


def _known(word: str, known: Counter[str]) -> bool:
    """A word, or one with an ending on it."""
    return known[word] >= COMMON or _ends(word, known)


def _ends(word: str, known: Counter[str]) -> bool:
    for end, back in (("s", ("",)), ("es", ("",)), ("ies", ("y",)), ("ied", ("y",)),
                      ("ed", ("", "e")), ("ing", ("", "e")), ("er", ("", "e")),
                      ("est", ("", "e")), ("ier", ("y",)), ("ly", ("", "le"))):
        if word.endswith(end) and len(word) > len(end) + 2:
            stem = word[:-len(end)]
            if any(known[stem + b] >= COMMON for b in back) or (
                    stem[-1] == stem[-2] and known[stem[:-1]] >= COMMON):
                return True
    return False


def _swapped(word: str, known: Counter[str], least: int, steps: int,
             swaps: tuple[tuple[str, str], ...] = _SWAPS) -> str:
    """The commonest known word a few mix-ups away, nearest first."""
    seen, here = {word}, {word}
    for _ in range(steps):
        here = {x[:i] + new + x[i + len(old):] for x in here for old, new in swaps
                for i in range(len(x)) if x.startswith(old, i)} - seen
        seen |= here
        if good := [x for x in here if x.isalpha() and known[x] >= least]:
            return max(good, key=lambda x: (known[x], x))
        # A digit or a stroke has to go in any case, so the ways that lose one first.
        marks = [sum(not c.isalpha() for c in x) for x in here]
        here = {x for x, n in zip(here, marks, strict=True) if n == min(marks, default=0)}
    return ""


def _only(word: str, known: Counter[str]) -> str:
    """The one word of the dictionary that is one mix-up away and that the books often
    use, if there is no other."""
    english = _english(ENGLISH)
    if len(word) < 5 or word in english:
        return ""
    near = {x for old, new in _SLOPING for i in range(len(word)) if word.startswith(old, i)
            and known[x := word[:i] + new + word[i + len(old):]] >= MEANT}
    return near.pop() if len(near) == 1 and near <= english else ""


def _parted(word: str, known: Counter[str]) -> str:
    """Two words run together, one of them a small one, or `""`."""
    low = word.lower()
    if len(low) < 5:
        return ""
    ways = [(min(known[low[:i]], known[low[i:]]), f"{word[:i]} {word[i:]}")
            for i in range(1, len(low) - 1)
            if (low[:i] in _BEFORE or low[i:] in _AFTER)
            and min(known[low[:i]], known[low[i:]]) >= OFTEN]
    return max(ways)[1] if ways else ""


def _run_together(word: str, known: Counter[str]) -> str:
    """Two words a scanner joined so often that the books seem to know them as one."""
    if m := re.fullmatch(r"([A-Za-z][a-z]*)([A-Z][a-z]{2,})", word):
        return f"{m[1]} {m[2]}" if m[1].lower() in _CAPITAL else ""
    low, english = word.lower(), _english(ENGLISH)
    if low == "ofa":
        return f"{word[:2]} a"
    new = _parted(word, known) if english and low not in english and not _ends(
        low, known) else ""
    return new if new and known[low] * 20 < min(known[x] for x in new.lower().split()) else ""


def _like(word: str, was: str) -> str:
    if was.isupper() or sum(c.isupper() for c in was) > 2:
        return word.upper()
    return word[:1].upper() + word[1:] if was[:1].isupper() else word


def rough(text: str) -> bool:
    """Was this read badly throughout? Then a plain word nobody knows is a slip too."""
    slips = len(re.findall(r"\b[a-z]+[0-9~][a-z]*\b|\b[0-9][a-z]{3,}\b|[a-z][/~][a-z]?\d", text))
    return slips * 2000 > len(text.split())


def names(text: str) -> Counter[str]:
    """The capitalised words of a book, counted: its own names, spelt mostly right."""
    return Counter(re.findall(r"\b[A-Z][a-z]{3,}\b", text))


def _named(word: str, ours: Counter[str]) -> str:
    """The name this is a misreading of, if the book often spells it one letter off."""
    near = [n for n, times in ours.items() if times >= 5 and len(n) == len(word) and sum(
        a != b for a, b in zip(n, word, strict=True)) == 1]
    return max(near, key=lambda n: ours[n], default="")


def _slip(a: str, b: str) -> bool:
    """One letter apart: another, one more, one fewer, or two next to each other swapped.

    An ending is no slip: a guard and the guards, a woman and the women.
    """
    if a[0] != b[0] or min(len(a), len(b)) < 4:
        return False
    if len(a) == len(b):
        off = [i for i in range(len(a)) if a[i] != b[i]]
        if len(off) == 1:
            return {a[-3:], b[-3:]} != {"man", "men"}
        return len(off) == 2 and off[1] == off[0] + 1 and a[off[0]] == b[off[1]] and (
            a[off[1]] == b[off[0]])
    short, long = sorted((a, b), key=len)
    return long != short + "s" and any(
        long[:i] + long[i + 1:] == short for i in range(len(long)))


def spelt(raw: dict[str, Any], root: Path, say: Callable[[str], None]) -> dict[str, Any]:
    """One spelling for each person, the one their book uses far more often. #2586."""
    folder = root / raw["id"] / "pages"
    ours = _book(folder)[1]
    small = _english(ENGLISH) | {w for f in folder.glob("*.txt") for w in re.findall(
        r"\b[a-z]+\b", f.read_text(errors="replace"))}
    right: dict[str, str] = {}
    for word in sorted({w for s in raw["scenes"] for part in ("npcs", "foes")
                        for who in s.get(part, ()) for w in names(who["name"])}):
        if word.lower() in small:
            continue
        near = [n for n, times in ours.items()
                if times >= SURE * max(ours[word], 1) and _slip(n, word)]
        if len(near) == 1:
            right[word] = near[0]
            say(f"{word!r} is a slip for {near[0]!r}")
    if not right:
        return raw
    slip = re.compile(rf"\b(?:{'|'.join(right)})\b")

    def put(x: Any) -> Any:
        if isinstance(x, list):
            return [put(one) for one in x]
        if isinstance(x, dict):
            # What starts with a line is our own note of what the page had.
            return {k: v if k.startswith("_") else put(v) for k, v in x.items()}
        return slip.sub(lambda m: right[m[0]], x) if isinstance(x, str) else x
    return {**raw, "scenes": put(raw["scenes"])}


def unscan(text: str, known: Counter[str], *, badly: bool = False,
           ours: Counter[str] = _NOBODY) -> str:
    """`text` with the misread words the books can vouch for put right."""

    def right(m: re.Match[str]) -> str:
        was = m[0]
        core = was.strip("/!|~<\\\u00b7)")
        low = core.lower()
        if len(core) < 3 or _FINE.fullmatch(core) or "\u00b7" in core:
            return was
        if core.isalpha() and (new := _run_together(core, known)):
            return was.replace(core, new)
        if _known(low, known):
            return was
        if core.isalpha():
            new = _parted(core, known)
            if not new and badly and len(core) > 3:
                # A capital may begin a name, so the book's own names come first.
                if core.istitle():
                    new = _named(core, ours)
                if not new and (core.islower() or (core.istitle() and ours[core] < 3)):
                    # A long word is hardly one mix-up away from another by chance.
                    sure = MEANT if core.islower() and len(core) > 6 else OFTEN
                    new = _like(_swapped(low, known, sure, 1) or _swapped(
                        low, known, sure, 1, _SLOPING) or _only(low, known), core)
            return was.replace(core, new) if new else was
        # "wizard/sage" is two words and no slip.
        if all(not x or _known(x.lower(), known) for x in re.split(r"[/)]", core)):
            return was
        if new := _swapped(low, known, COMMON, 3) or _swapped(low, known, COMMON, 2, _SLOPING):
            return was.replace(core, _like(new, core))
        for old, sub in _SWAPS[:7]:
            if old in low and (new := _parted(low.replace(old, sub), known)):
                return was.replace(core, _like(new, core))
        return was

    text = text.replace("\\V", "W")
    # A scanner's dot between two letters was a hyphen.
    text = re.sub(r"(?<=[a-z0-9])\u00b7(?=[a-z])", "-", text)

    # "f loor" and "half ling": a piece that is no word, and what stands next to it.
    def joined(m: re.Match[str]) -> str:
        a, b = m[1], m[2]
        lone = len(a) == 1 and a not in "aAI"
        if known[(a + b).lower()] >= (OFTEN if lone else COMMON) and (
                not _known(b, known) or (known[(a + b).lower()] > known[b] if lone
                                         else not _known(a.lower(), known))):
            return a + b
        return m[0]

    text = re.sub(r"(?<![^\s(\"\u201c\u2018])([A-Za-z]+) ([a-z]{2,})(?![\w'\u2019])",
                  joined, text)
    return _TOKEN.sub(right, text)


def badly(root: Path, module_id: str) -> bool:
    """Was this book read badly throughout?"""
    return _book(root / module_id / "pages")[0]


def odd(text: str, root: Path, *, badly: bool = False) -> list[str]:
    """The words of `text` that still look misread: marks, digits or capitals inside one.

    In a badly read book a small word nobody knows is one too.
    """
    known = _shelf(root)
    out = []
    for m in _TOKEN.finditer(text):
        core = m[0].strip("/!|~<\\\u00b7)")
        if core.isalpha():
            fine = not (re.search(r"[a-z]{2}[A-Z]", core) or (
                badly and core.islower() and len(core) > 3)) or _known(core.lower(), known)
        else:
            fine = len(core) < 3 or bool(_FINE.fullmatch(core)) or all(
                not x or x.isdigit() or x.istitle() or _known(x.lower(), known)
                for x in re.split(r"[/)]", core))
        if not fine:
            out.append(m[0])
    return out
