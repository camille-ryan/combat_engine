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
from collections.abc import Callable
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
_PARTY = r"(?:the (?:PCs|heroes|player characters|characters|party)|PCs)"

#: Words that mark a sentence as notes: a condition, something hidden, what
#: will happen, a rule, a statistic, or a correction of what it looks like.
_NOTES = re.compile(
    r"\bif\b|\bhid(?:e|es|den|ing)?\b|\bsecret|\btrap|\bunless\b|\bDM\b"
    r"|\bwill\b|['\u2019]ll\b|\bpages? \d|\blevel\b|\bdamage\b|\bsaves?\b"
    r"|\bactually\b|\breally\b|\bin fact\b|\bno obvious\b|\bat all times\b"
    r"|\bprobably\b|\bbelow\b|\bonly at night\b|\bchant is\b"
    r"|\b(?:chamber|area|room) [A-Z]\b|\b(?:in|of|among) (?:the )?(?:party|PCs)\b"
    r"|\bany time\b|\bTHAC0\b|\bHD\b|\bXP\b|\bDC\b|\w/\w+/|^\d+\.", re.I)
#: A capital inside a sentence: somebody or something nobody has named yet.
_NAMED = re.compile(
    r"(?<![.!?:\"\u201c\u201d\u2018\u2014] )(?<!^)\b(?!PCs?\b|I\b)[A-Z][a-z]+")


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
        text = re.sub(r"^(?:[A-Z'\u2019]{2,} )+(?=[A-Z])", "", text)
        said = " ".join(_QUOTED.sub(" ", text).split())
        if (len(said) >= 80 and said[0].isupper() and text[0] not in '"\u201c('
                and not _shouted(text)
                and re.search(r"\byou(?:r|rself|rselves)?\b", said, re.I)
                and not re.search(r"\b(?:PCs?|DM|THAC0)\b", said)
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
                or _NOTES.search(text) or _NAMED.search(text)):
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
