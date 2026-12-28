"""The checks a page prints in its own shape: a heading, then what each number tells. #2500.

"Perception Check", and under it "DC 15:" with what is seen, "DC 20:" with more. Nothing
is asked of a model. **A wrong check in play is worse than a missing one**, so what isn't
clear is said and never written.
"""
from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .gist import _pages
from .printed_challenge import TRY

_S = "|".join(sorted(TRY, key=len, reverse=True))
#: `Perception Check`, on a line of its own, with an optional bracket.
_BLOCK = re.compile(
    rf"^[ \t]*({_S})(\s+or\s+(?:{_S}))?\s+checks?\b[ \t]*(\([^)]*\))?\s*:?\s*"
    rf"(?=DC\s*\d)", re.I | re.M)
_TIER = re.compile(r"\s*DC\s*(\d+)\s*(\([^)]*\))?\s*:?\s*")
#: A sentence that ends where its line does. What follows is the DM's.
_END = re.compile(r"[.!?][\"\u201d\u2019']?[ \t]*(?:\n|$)")
#: Words that make a sentence a note to the DM and not something seen.
_NOTE = re.compile(r"\b(?:characters?|PCs?|adventurers?|listener|surpris\w*|"
                   r"combat|DCs?|checks?|DM|players?|squares?)\b", re.I)
#: "The character hears wings": what a player is told is that they hear them.
_SENSES = r"(hear|spot|see|notice|detect|smell|feel)s?\b"
_CHARACTER = re.compile(rf"^the characters? {_SENSES}", re.I)
_THEY = re.compile(rf"(?<=[.!?] )they (also )?{_SENSES}", re.I)
#: Uses in the whole library before a word is trusted to be one.
COMMON = 3
ENGLISH = Path("/usr/share/dict/words")


def mend(text: str) -> str:
    """Join a word broken over a line, and read a scanned `8` or `B` inside one as a `g`.

    Safe for finding a skill's name, none of which is a compound. Why no more is mended:
    `NOTES.md`, and `converted.mend`, which is this one.
    """
    text = re.sub(r"-\s*\n\s*|-\s{1,3}", "", text)
    return re.sub(r"(?<=[a-z])[8B](?=[a-z])", "g", text)


def library(root: Path) -> Counter[str]:
    """Every word in every imported book, counted.

    One book is too small: `wolves` and `dust` are in one adventure once.
    """
    known: Counter[str] = Counter()
    for page in root.glob("*/pages/*.txt"):
        known.update(re.findall(
            r"[a-z]+", mend(page.read_text(errors="ignore")).lower()))
    # A machine's own word list where it has one. Without it the only
    # difference is more lines for a person to look at.
    if ENGLISH.exists():
        plain = {w for w in ENGLISH.read_text(errors="ignore").split()
                 if w.islower() and len(w) > 2}
        for w in plain:
            for end in ("", "s", "es", "ed", "ing"):
                known[w + end] += COMMON
            if w.endswith("e"):
                known[w + "d"] += COMMON
                known[w[:-1] + "ing"] += COMMON
    return known


def unsplit(text: str, known: Counter[str]) -> str:
    """Join a word the scan cut in two at the end of a line.

    A real line end keeps a space before it and a cut word does not, so two
    halves that make a word the library knows are that word.
    """
    text = re.sub(r"\u00ad\s*", "", text)
    text = re.sub(r"(?<=\d)\n(?=\d)", "", text)
    for a, b in (("\ufb01", "fi"), ("\ufb02", "fl")):
        text = re.sub(a + r" ?", b, text)

    def join(m: re.Match[str]) -> str:
        a, b = m.group(1), m.group(2)
        return a + b if known[(a + b).lower()] >= COMMON else f"{a} {b}"

    text = re.sub(r"\b([A-Za-z]+)\n([a-z]+)", join, text)
    text = re.sub(r"\s+", " ", text).strip()
    return re.sub(r" (?=[.,;!?])", "", text)


def strange(text: str, known: Counter[str]) -> list[str]:
    """Words the library hardly uses, or a lone letter: likely misread."""
    text = re.sub(r"['\u2019](?:s|t|re|ve|ll|d|m)\b", "", text)
    return [w for w in re.findall(r"[A-Za-z]+", text)
            if (len(w) == 1 and w not in "aAI")
            or (w.islower() and len(w) > 1 and known[w] < COMMON)]


def _to_you(said: str) -> str:
    """The page tells the DM what a character hears. The player is told it."""
    if not _CHARACTER.search(said):
        return said
    said = _CHARACTER.sub(lambda m: f"You {m[1].lower()}", said)
    return _THEY.sub(lambda m: f"You {m[1] or ''}{m[2].lower()}", said)


_MET = "about something already met"
_SEEN = "seen or heard, so it's for a fight"


@dataclass(frozen=True)
class Rung:
    """One number under a heading, and what it tells. `why` it isn't clear, if it isn't."""

    skill: str
    dc: int
    says: str
    why: str = ""


def rungs(text: str, known: Counter[str]) -> list[Rung]:
    """Every number under every such heading on a page."""
    out: list[Rung] = []
    for m in _BLOCK.finditer(text):
        skill, at = m.group(1).lower(), m.end()
        aside = m.group(2) or m.group(3)
        while tier := _TIER.match(text, at):
            # `DC 2<newline>7` is 27.
            cut = re.match(r"\n(\d)\b", text[tier.end(1):])
            dc = int(tier.group(1) + (cut.group(1) if cut else ""))
            start = tier.end()
            if cut:
                rest = text[tier.end(1) + 2:]
                start = len(text) - len(rest.lstrip(" \t\n:"))
            end = _END.search(text, start)
            if end is None:
                out.append(Rung(skill, dc, "", "no end to the sentence"))
                break
            said = _to_you(unsplit(text[start:end.end()], known))
            why = ("only for some: " + aside.strip() if aside
                   else "a note in brackets" if tier.group(2)
                   else "reads as a note to the DM" if _NOTE.search(said)
                   else "too long, so it ran on" if len(said) > 400
                   else "an open quote" if said.count("\u201c") != said.count("\u201d")
                   else "" if not (odd := strange(said, known))
                   else f"misread or rare word: {', '.join(odd)}")
            out.append(Rung(skill, dc, said, why))
            at = end.end()
    return out


def notices(text: str, known: Counter[str]) -> tuple[list[dict], list[str]]:
    """`(sure, unsure)` for one fight's pages: what a sharp-eyed hero sees or hears."""
    sure, unsure = [], []
    for r in rungs(text, known):
        # Senses only. Insight, Heal and the lores judge somebody or something already
        # met, and before the fight nobody has been.
        why = _MET if r.skill != "perception" else r.why
        if why:
            unsure.append(f"{r.skill} DC {r.dc}: {why} | {r.says[:200]}")
        else:
            sure.append({"skill": r.skill, "dc": r.dc, "says": r.says})
    return sure, unsure


def facts(text: str, known: Counter[str]) -> tuple[list[dict], list[str]]:
    """The same for a talk: what somebody may know, or read in who is there."""
    sure, unsure = [], []
    for r in rungs(text, known):
        why = _SEEN if r.skill == "perception" else r.why
        if why:
            unsure.append(f"{r.skill} DC {r.dc}: {why} | {r.says[:200]}")
        else:
            sure.append({"skill": r.skill, "dc": r.dc, "fact": r.says})
    return sure, unsure


def put_in(raw: dict[str, Any], page_text: Callable[[int], str], known: Counter[str],
           say: Callable[[str], None] = print) -> dict[str, Any]:
    """The same adventure with a fight's `notices` and a talk's `lore` off its pages.

    A page that two fights, or two talks, share is left alone: nobody can say whose
    check it is. A fight that only starts if the party draws has none.
    """
    for kind, part, read in (("combat", "notices", notices), ("roleplay", "lore", facts)):
        mine = [s for s in raw["scenes"] if s["kind"] == kind and not s["id"].endswith("-if")]
        owners = Counter(n for s in mine for n in {*_pages(s)})
        others = {n for s in raw["scenes"] if s["kind"] != kind for n in _pages(s)}
        for scene in mine:
            if scene.get(part):
                continue
            for page in _pages(scene):
                sure, unsure = read(mend(page_text(page) or ""), known)
                if owners[page] > 1:
                    unsure += [f"{n['skill']} DC {n['dc']}: two scenes share this page"
                               for n in sure]
                elif sure:
                    scene[part] = [*scene.get(part, ()), *sure]
                    say(f"p{page} {scene['name']}: "
                        + ", ".join(f"{n['skill']} DC {n['dc']}" for n in sure))
                for line in unsure:
                    if page in others and any(x in line for x in (_MET, _SEEN)):
                        continue        # the other scene has it
                    say(f"p{page} {scene['name']}: left out, {line[:160]}")
    return raw
