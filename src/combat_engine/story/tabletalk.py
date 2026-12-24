"""Keep the book's own voice out of what people in the story say. #1917.

A page is written for the person running the game, so the facts taken off it
say "see page 31", "DC 15" and "the PCs". Handed to the DM they come back in
somebody's mouth. **They are taken out before the prompt and again after the
reply**: the first is what works, the second is for what slips past.

By rule, sentence by sentence. A sentence that is only for the person running
the game goes whole; a pointer in brackets goes by itself.
"""

from __future__ import annotations

import re

_PAGE = (r"(?:see |on |at |from |to )*(?:pages?|pp?\.)\s*\d+"
         r"(?:\s*(?:-|\u2013|and|to)\s*\d+)?"
         r"(?:\s+of\s+(?:the\s+)?[A-Z][\w\u2019']*(?:\s+[A-Z][\w\u2019']*)*)?")
#: "(see page 10)", "(DC 15 Perception)", "(encounter 13)".
_BRACKET = re.compile(
    r"\s*\((?=[^()]*(?:\bpages?\s*\d|\bpp?\.\s*\d|\bDC\s*\d|\b\d+\s*XP"
    r"|\bXP\s*\d|\b[Ee]ncounters? [A-Z]?\d|\b(?:[Ll]ocation|[Aa]rea) [A-Z]?\d))"
    r"[^()]*\)")
_FOR_THE_DM = re.compile(
    r"\bDC\s*\d+|\bXP\b|\bNPCs?\b|\bDMs?\b|\bhit points?\b|\bvs\."
    r"|[+\u2212-]\d+ (?:[\w-]+ ){0,2}(?:bonus|penalty|damage)\b"
    r"|\bskill (?:checks?|challenges?)\b|\b(?:ability|saving) (?:checks?|throws?)\b"
    r"|\b(?:[Ee]ncounters?|[Ll]ocations?|[Aa]reas?) [A-Z]?\d"
    r"|\bAdventure Book\b|\b[Tt]his (?:adventure|encounter|book|chapter)\b"
    r"|\b[Tt]he players?\b|\b[Rr]ead (?:aloud|the following|this)\b"
    r"|\b\d+d\d+\b|\binitiative (?:check|roll)s?\b")
#: In a reply a bare page number may be a page of somebody's diary, so only
#: one that points out of the story is cut.
_POINTS_OUT = re.compile(
    rf"\b(?:see|turn to|refer to|as (?:shown|described) on)\s+{_PAGE}"
    r"|\bpages?\s*\d+ of (?:the )?(?:Adventure|adventure|book|module)", re.I)


#: What the page calls the party. A sentence is kept and says "the party".
_THE_PARTY = re.compile(r"\b([Tt])he (?:PCs|characters|player characters)\b")
_ONE_OF_THEM = re.compile(r"\b(A|a|Each|each|The|the) (?:PC|player character)\b")


def _in_the_story(text: str) -> str:
    text = _THE_PARTY.sub(r"\1he party", text)
    text = _ONE_OF_THEM.sub(
        lambda m: ("One" if m[1][0].isupper() else "one") + " of the party",
        text)
    return re.sub(r"\bPCs\b", "the party", text)


def _sentences(text: str) -> list[str]:
    """Split so that joining the parts gives the text back."""
    return re.findall(r".+?(?:[.!?][\"\u201d')]*(?=\s+[\"\u201c'(]*[A-Z0-9])\s+|$)",
                      text, re.S)


def told(text: str) -> str:
    """A printed fact without what is only for the person running the game.

    `""` when nothing is left that somebody in the story could say.
    """
    clean = _in_the_story(_BRACKET.sub("", text))
    return "".join(
        s for s in _sentences(clean)
        if not _FOR_THE_DM.search(s) and not re.search(rf"\b{_PAGE}", s)
    ).strip()


def said(reply: str) -> str:
    """The DM's reply without sentences that speak about the book."""
    clean = _in_the_story(_BRACKET.sub("", reply))
    kept = "".join(s for s in _sentences(clean)
                   if not _POINTS_OUT.search(s) and not _FOR_THE_DM.search(s))
    # A cut can take one half of a pair of quotation marks with it.
    if kept.count('"') % 2:
        kept = kept.rstrip() + '"'
    return kept.strip()
