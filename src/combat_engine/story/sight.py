"""What the players are told when they arrive, taken from a page of DM's notes.

An imported scene had only a `brief`, which is the raw page, and `Scene.seen`
falls back to it. So the notes to the DM, secrets and all, were printed to the
player and handed to every model that writes for them. #1872.

**Nothing here is written by a model.** Asked to describe the place, a 14B
invented an alley and a forge the page does not have, and told a secret on 3
of 11 pages; asked to check its own text it caught 1 planted secret in 4. So:

1. the book's own read-aloud text, found by code;
2. else sentences the model points at, each found on the page and each put
   through rules that drop what a newcomer could not see;
3. else the scene's own title, which the player is shown anyway. An empty
   answer would bring the raw page back. Who is there is not said here: the DM
   is told that apart from this, and a player shown a list of names is told
   who is lying in wait.
"""
from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from . import llm

#: Said when a talk turns into a fight on a page already described.
FIGHT = "It comes to a fight."

#: **A verbatim literal**, like every prompt here.
PLAIN = """\
You help run a fantasy adventure. The page is the secret notes of the person running it. Pick out the few sentences that say what the place looks like, or who is standing in plain view, when the heroes first arrive.

Copy each sentence exactly from the page. Choose at most four, and only ones where every word is something the heroes would see, hear or smell at once.

Do not pick a sentence that tells a name, a reason, a plan, a feeling, a number, a rule, something hidden, something that happens later, or what happens if the heroes do something. If the page has several places, use only the first. Most pages have few such sentences, and many have none.

Reply with only JSON: {"plain": [the sentences]}"""  # noqa: E501

_PLAIN = {"type": "object", "required": ["plain"], "properties": {"plain": {
    "type": "array", "maxItems": 4,
    "items": {"type": "string", "maxLength": 400}}}}

_QUOTED = re.compile(r'["\u201c][^"\u201d]*["\u201d]?')
_PARTY = r"(?:the (?:PCs|heroes|player characters|characters|adventurers|party)|PCs)"

#: Words that mark a sentence as notes: a condition, something hidden, what
#: will happen, a rule, a statistic, or a correction of what it looks like.
_NOTES = re.compile(
    r"\bif\b|\bhid(?:e|es|den|ing)?\b|\bsecret|\btrap|\bunless\b|\bDM\b"
    r"|\bwill\b|['\u2019]ll\b|\bpages? \d|\blevel\b|\bdamage\b|\bsaves?\b"
    r"|\bactually\b|\breally\b|\bin fact\b|\bno obvious\b|\bat all times\b"
    r"|\bprobably\b|\bbelow\b|\bonly at night\b|\bchant is\b"
    r"|\b(?:chamber|area|room) [A-Z]\b|\b(?:in|of|among) (?:the )?(?:party|PCs)\b"
    r"|\bany time\b|\bTHAC0\b|\bHD\b|\bXP\b|\bDC\b|\w/\w+/|^\d+\.", re.I)
#: The book telling the DM what to do, or how it might go.
_ORDERS = re.compile(
    r"^(?:Try|Have|Let|Make|Use|Give|Ask|Remind|Tell|Describe|Read|Place|Roll|Keep|Feel free|Allow"
    r"|Assume|Adjust)\b"
    r"|\bhave (?:an?|the|some|one|them) [\w ,-]*\b(?:appear|arrive|attack|approach|enter|show up)\b"
    r"|\b(?:this|it|they) (?:could|might) be\b|\bgood place for\b|\btry to create\b"
    r"|\bjust to make you\b|\bto make (?:the|them) (?:PCs|characters|players)\b"
    r"|\ba \w+ character\b|\bthe players\b", re.I)
#: A capital inside a sentence: somebody or something nobody has named yet.
_NAMED = re.compile(
    r"(?<![.!?:\"\u201c\u201d\u2018\u2014] )(?<!^)\b(?!PCs?\b|I\b)[A-Z][a-z]+")


def orders(text: str) -> list[str]:
    """The sentences of `text` that talk to the DM and not to the players."""
    return [s for s in re.split(r"(?<=[.!?])\s+", text) if _ORDERS.search(s)]


def _shouted(text: str) -> bool:
    letters = [c for c in text if c.isalpha()]
    return sum(c.isupper() for c in letters) > .3 * len(letters)


def read_aloud(page: str) -> str:
    """The first block on the page meant for reading out, or `""`.

    A quoted block is as often a motto, a speech or a rule. This one talks to
    "you" outside any quotation marks, never says PCs, and is not signed.
    """
    block: list[str] = []
    for line in [*page.splitlines(), ""]:
        if line.lstrip().startswith(">"):
            block.append(line.strip().lstrip("> "))
            continue
        text = " ".join(" ".join(block).replace("*", "").replace(
            "_", "").split())
        block = []
        # A word parted at the end of a line.
        text = re.sub(r"(?<=[a-z])- (?=[a-z])", "", text)
        text = re.sub(r"^(?:[A-Z'\u2019]{2,} )+(?=[A-Z])", "", text)
        said = " ".join(_QUOTED.sub(" ", text).split())
        if (len(said) >= 80 and said[0].isupper() and text[0] not in '"\u201c('
                and not _shouted(text)
                and re.search(r"\byou(?:r|rself|rselves)?\b", said, re.I)
                and not re.search(r"\b(?:PCs?|DM|THAC0|XP|characters?|adventurers|the adventure"
                                  r"|page \d+)\b", said)
                and not re.search(r"[\u2014\u2013]\s*[A-Z][^.]{3,}\.?$", said)):
            return text
    return ""


def to_you(text: str) -> str:
    """The same sentence said to the players instead of about them."""
    out = re.sub(_PARTY + r"['\u2019]s?(?!\w)", "your", text, flags=re.I)
    out = re.sub(r"\b" + _PARTY + r"\b", "you", out, flags=re.I)
    # "They" is the party only when the party is who the sentence is about.
    if re.match(r"(?:\w+ )?" + _PARTY + r"\b|\w+ they\b.*" + _PARTY, text, re.I):
        for a, b in (("themselves", "yourselves"), ("they", "you"),
                     ("their", "your"), ("them", "you")):
            out = re.sub(rf"\b{a}\b", b, out, flags=re.I)
    for a, b in (("has", "have"), ("is", "are"), ("was", "were")):
        out = re.sub(rf"\b(you) {a}\b", rf"\1 {b}", out, flags=re.I)
    return out[:1].upper() + out[1:]


def in_plain_view(claimed: list[str], page: str) -> str:
    """The claimed sentences that are on the page and give nothing away."""
    from .ground import ground

    out = []
    for quote in claimed:
        if not (hit := ground(quote, page)):
            continue
        text = " ".join(re.sub(r"[*_]|(?m:^> ?)", "", hit[0]).split())
        if (len(text) < 25 or text.endswith(("?", ",")) or _shouted(text)
                or _NOTES.search(text) or _ORDERS.search(text) or _NAMED.search(text)):
            continue
        out.append(to_you(text if text[-1] in ".!\u201d\"" else text + "."))
    return " ".join(dict.fromkeys(out))


def title_only(scene: dict[str, Any]) -> str:
    """What to say when the page gives nothing safe."""
    return f"{scene['name'].strip(' .*')}."


def reader(role: llm.Role) -> Callable[[str], str | None]:
    """`page text -> what the players are told`, `""` when nothing is safe.

    `None` when no model answers, so a caller can ask again another day.
    """
    from . import llm

    def read(page: str) -> str | None:
        if aloud := read_aloud(page):
            return aloud
        try:
            told: dict[str, Any] = llm.structured(role, [
                {"role": "system", "content": PLAIN},
                {"role": "user", "content": f"THE PAGE:\n{page}"},
            ], _PLAIN, tag="sight")
        except llm.NoModel:
            return None
        return in_plain_view(told.get("plain", []), page)

    return read


_TELLS = (r"(?:\w+ly )?(?:says?|tells?|explains?|adds?|warns?|asks?|believes?|thinks?|offers?|"
          r"knows?|wants?|admits?|promises?)\b")


#: A sentence that points back at the one before.
_LEANS = re.compile(r"(?:But|And|So|Yet|This|That|It)\b|(?:\w+ ){1,3}(?:it|this|that one)\b")


def told_later(sets: str, names: Sequence[str]) -> tuple[str, dict[str, tuple[str, ...]]]:
    """What the players see on arriving, and what somebody there tells them later. #2353.

    An import writes both into one text: the light in a tower, and then what its owner
    has to say, before anybody has come to the door. From the first sentence where one
    of `names` tells something, the rest of that paragraph is theirs to tell. Quoted
    words stay where they are: that is the page's own way to let somebody speak.
    """
    seen: list[str] = []
    told: dict[str, tuple[str, ...]] = {}
    for paragraph in sets.split("\n\n"):
        lines = re.findall(r"[^.!?]+[.!?]*(?:[\"\u201d]|\s|$)", paragraph) or [paragraph]
        cut, who = len(lines), ""
        for n, line in enumerate(lines):
            who = next((x for x in names if re.match(
                rf"\s*(?:{re.escape(x)}|{re.escape(x.split()[0])}) {_TELLS}", line)), "")
            if who and not re.search(r"[\"\u201c\u201d]", paragraph):
                cut = n
                break
        if cut < len(lines):
            for x in (" ".join(x.split()) for x in lines[cut:] if x.strip()):
                before = told.get(who, ())
                # "He let it fall himself" is nothing without the line ahead of it.
                told[who] = ((*before[:-1], f"{before[-1]} {x}") if before
                             and _LEANS.match(x) else (*before, x))
        if left := "".join(lines[:cut]).strip():
            seen.append(left)
    # Nothing left to see is worse than hearing it early.
    return ("\n\n".join(seen), told) if seen else (sets, {})


def as_note(line: str, who: str) -> str:
    """One of those lines as something they know: "Oda says that it is shut" -> "It is shut"."""
    said = re.sub(rf"^(?:{re.escape(who)}|{re.escape(who.split()[0])}) (?:\w+ly )?"
                  r"(?:says?|explains?|adds?|tells? (?:you|the party|them))(?: that)? ",
                  "", line)
    said = re.sub(r",? (?:he|she) (?:says|adds|explains)\b,?", "", said)
    said = re.sub(r"^(?:But|And|Also,?) ", "", said)
    return said[:1].upper() + said[1:]
