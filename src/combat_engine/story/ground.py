"""Is this sentence actually on the page? The one home for that question.

**Moved here out of `scripts/ingest.py`, which is where it was measured.**
It is a pure function and two import paths now want it: the graph pass and
the model-first segmenter. A second copy would drift, and the measured
curve below belongs to *this* code rather than to either caller --
`scripts/ingest.py` imports it from here now and its behaviour is
unchanged.

The curve, from `#830`'s run over one adventure:

```
max edits   recovered     wrong page
        0    33/49  67%    0/98   0%
        2    46/49  94%    0/98   0%
        4    47/49  96%    0/98   0%
```

**The knee is at two edits and the negative control is flat zero
throughout** -- 98 attempts to match a quote against a page it did not come
from, not one false hit, even at eight edits. The 4% that never recovers is
paraphrase rather than hallucination, and dropping it is the point.

**Climbing from exact also matters for cost.** An error budget set as a
fraction of the quote's length gives a 200-character quote 40 edits, and
one pass at that width over a page does not finish.
"""
from __future__ import annotations

import unicodedata

#: Hard ceiling on the edits a quote may need. Ten is Camille's number and
#: the curve above says the useful range ends around four.
CAP = 10

#: Curly punctuation the page uses and a model does not. Written as escapes
#: rather than literals because `ruff` reads a bare curly quote in source as
#: an ambiguous character, which it is.
CURLY = {"\u2019": "'", "\u2018": "'", "\u201c": '"',
         "\u201d": '"', "\u2014": "-", "\u2013": "-"}

#: Shorter than this and a match says nothing -- a six-character string is
#: on almost every page of almost every book.
FLOOR = 12


def fold(text: str) -> str:
    """Normalise both sides so only real differences survive.

    The page is typeset and the model types ASCII, so a quote that is
    word-for-word right still fails a strict match on punctuation alone.
    Folding first is what makes the edit budget mean edits rather than
    apostrophes.

    **It does not lowercase, and that is load-bearing.** The first draft of
    this move added `.lower()`, which looked like more normalisation and
    was a regression: `ground` returns a slice of the *folded haystack*, so
    a lowercased haystack returns a lowercased span -- and the stored fact
    would be the page's words in the wrong case. The whole point of
    grounding is that the document's span replaces the model's text.
    Caught by diffing against the original on five cases before switching
    the caller over; three of the five disagreed.
    """
    text = unicodedata.normalize("NFKC", text)
    for curly, plain in CURLY.items():
        text = text.replace(curly, plain)
    return " ".join(text.split())


def ground(quote: str, page: str) -> tuple[str, int] | None:
    """The page's own words for this quote, and the edits it took.

    `None` when the page does not contain it at any budget, which is the
    honest answer for a paraphrase and the reason the check exists.
    """
    try:
        import regex
    except ImportError:
        # The stdlib `re` has no fuzzy matching, and without it every quote
        # the page punctuates differently is dropped -- which would report
        # a 67% keep rate as if it were the model's fault.
        raise SystemExit(
            "the fuzzy quote check needs the `regex` package.\n"
            "Run: uv sync --extra modules"
        ) from None

    want, hay = fold(quote), fold(page)
    if len(want) < FLOOR:
        return None
    if want in hay:
        return want, 0
    for budget in range(1, CAP + 1):
        hit = regex.search(f"(?:{regex.escape(want)}){{e<={budget}}}", hay)
        if hit:
            return hit.group(0), budget
    return None
