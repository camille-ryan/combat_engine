"""Is this sentence actually on the page, and what are the page's own words?

The one home for that question. `scripts/ingest.py` grounds a model's
quotes with it and `story/propose.py` grounds a model's headings.

The `ground-extracted-text` skill holds the technique and the reasoning;
this is the implementation. Three rules carry it:

1. **Normalise to build the pattern. Never to produce the answer.**
2. **Anchor the ends, budget the middle.** Camille's technique.
3. **A miss is a drop with a reason.** Never store it anyway.

## What the first version got wrong, measured

It folded both sides and returned a slice of the folded **haystack**, so
every stored quote came back silently re-punctuated. Counted over the six
adventures on disk: **2,784 of 3,158 stored facts (88.2%) are not
byte-present in the page they cite**, while `ingest.py`'s docstring claimed
the page's words *"hyphenation and all"*. `#1819`.

It was also pathologically slow on a miss -- the case the negative control
is made of, and the case a paraphrasing model produces:

```
                         before     after
a miss, median of 8      18.02s     0.002s     max 20.6s -> 0.009s
a hit,  median of 8       0.000s    0.000s
span is a slice of the page   --    238/238  100%
```

A miss ran the whole climb: ten full fuzzy passes at widening budgets over
a 3,000-character page. Anchoring fails fast, because the engine can only
begin a match where the first word literally appears. **Nine thousand times
faster on the case a paraphrasing model produces**, which is also the case
the negative control is made of -- 1,800 attempts now cost 25s where 1,800
would have cost about nine hours.

## The negative control, and why it needs a third bucket

Re-measured at 1,800 attempts against the corrected code:

```
matched, text is a near-duplicate     4    the adventure reprints it
matched, text is different            0    the number that must be 0
```

**A corpus with reprinted text needs the control to tell a reprint from a
leak.** The first run of it reported 1 false hit in 720 and that was the
control being wrong, not the matcher: the two matched spans were 0.991
similar, differing in two places by two characters, because the adventure
prints that passage on two pages. The original `0/98` was taken on a
sample that happened to draw no reprint.

## The curve

Recovery against a flat-zero negative control, from `#830`:

```
max edits   recovered     wrong page
        0    33/49  67%    0/98   0%
        2    46/49  94%    0/98   0%
        4    47/49  96%    0/98   0%
```

**That curve was taken against the folded haystack** and is kept as the
historical figure rather than as a claim about this code. The negative
control -- 0 of 98, flat at every budget up to eight -- is the number that
must not move, and it is what any change here is checked against first.
"""
from __future__ import annotations

import re
import unicodedata

#: Curly punctuation a typeset page uses and a model does not. Escapes
#: rather than literals because `ruff` reads a bare curly quote in source
#: as an ambiguous character, which it is.
CURLY = {
    "\u2019": "'", "\u2018": "'", "\u201c": '"', "\u201d": '"',
    "\u2014": "-", "\u2013": "-", "\u2026": "...",
}

#: Below this many characters a match says nothing: a six-character string
#: is on almost every page of almost every document.
FLOOR = 12

#: Edits allowed **inside** an anchored segment, where both ends are exact.
INTERNAL = 5

#: A segment shorter than this has no middle to anchor around.
ANCHORABLE = 4

#: How far apart two elided segments may sit. Bounded, or the pattern spans
#: half the document.
GAP = 300

#: Seconds for one look at a page. A search that takes this long is a miss: an import
#: runs with nobody watching, and one page must not stop it.
SLOW = 5.0

#: The old flat whole-quote climb, kept behind a knob and **off**.
#:
#: It is what made a miss cost 18 seconds. Left here rather than deleted
#: because it is the only thing that can match a quote whose **first or
#: last word** the model got wrong, which anchoring cannot -- so if that
#: case shows up, this is the knob rather than a rewrite. Turning it on
#: owes a re-measured negative control.
FLAT_CAP = 0

_ELLIPSIS = re.compile("\\.{3,}|\u2026")


def fold(text: str) -> str:
    """Normalise text **for building a pattern**. Never for storing.

    **It does not lowercase, and it is never applied to the answer.** Both
    halves of that sentence are `#1819`: an early draft added `.lower()`,
    which would have stored lowercased page text, and the shipped version
    returned a slice of the folded haystack, which stored re-punctuated
    page text. The fold builds the pattern; the answer is always a slice of
    the original.
    """
    text = unicodedata.normalize("NFKC", text)
    for curly, plain in CURLY.items():
        text = text.replace(curly, plain)
    return " ".join(text.split())


def _spaced(pattern: str) -> str:
    r"""Let any run of whitespace in the page satisfy a single space.

    `\s+` and not a literal space, because a page split out of a PDF has
    line breaks in the middle of sentences. This alone recovers a large
    class that a literal space drops.
    """
    return pattern.replace("\\ ", r"\s+").replace(" ", r"\s+")


def _segment(segment: str, internal: int) -> str:
    """One segment of a quote, anchored at both ends if it is long enough.

    **Camille's anchored fuzzy match.** A flat `{e<=n}` over the whole
    string can spend its entire allowance at the *boundaries* and match a
    window offset from the real one. Pinning the first and last word
    exactly forces the budget to pay for the middle, which is where a
    model's drift lives -- and it lets the engine fail fast, which is why a
    miss stopped costing 18 seconds.
    """
    import regex

    words = [w for w in segment.split() if w]
    if len(words) >= ANCHORABLE:
        first, last = regex.escape(words[0]), regex.escape(words[-1])
        middle = regex.escape(" ".join(words[1:-1]))
        return (_spaced(first) + r"\s+(?:" + _spaced(middle)
                + f"){{e<={internal}}}" + r"\s+" + _spaced(last))
    budget = max(1, len(segment) // 15)
    return f"(?:{_spaced(regex.escape(segment))}){{e<={budget}}}"


def _in_order(segments: list[str], budget: int, page: str) -> tuple[int, int] | None:
    """Where the segments stand one after another, no more than about `GAP` apart.

    **Each is looked for by itself.** As one pattern with a gap in it, a quote of three
    pieces that isn't on the page ran for more than twenty minutes: every place the
    first could be was tried with every place for the rest.
    """
    import regex

    first, *rest = (regex.compile(_segment(s, budget), regex.IGNORECASE | regex.BESTMATCH)
                    for s in segments)
    for hit in first.finditer(page, timeout=SLOW):
        end = hit.end()
        for one, said in zip(rest, segments[1:], strict=True):
            near = one.search(page, end, end + GAP + 2 * len(said), timeout=SLOW)
            if near is None:
                break
            end = near.end()
        else:
            return hit.start(), end
    return None


def ground(quote: str, page: str, *,
           floor: int = FLOOR, internal: int = INTERNAL,
           flat_cap: int = FLAT_CAP) -> tuple[str, int] | None:
    """The page's own words for this quote, and the edits it took.

    Returns `(span, edits)` where **`span` is a slice of `page`** -- its
    case, its punctuation, its line breaks -- or `None` when the page does
    not contain the quote, which is the honest answer for a paraphrase and
    the reason this exists.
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

    want = fold(quote)
    if len(want) < floor:
        return None

    # 1. Exact against the original. The common case, and free.
    if quote and quote in page:
        return quote, 0

    # 2. Exact after folding, found in the original case-insensitively.
    #    **Returns the original span**, which is the whole of `#1819`.
    flat = _spaced(regex.escape(want))
    hit = regex.search(flat, page, regex.IGNORECASE)
    if hit:
        return hit.group(0), 0

    # 3. Anchored, segment by segment, climbing the internal budget.
    segments = [s.strip() for s in _ELLIPSIS.split(want) if s.strip()]
    for budget in range(1, internal + 1):
        try:
            at = _in_order(segments, budget, page)
        except (regex.error, TimeoutError):
            break
        if at:
            return page[at[0]:at[1]], budget

    # 4. The flat climb, off by default. See `FLAT_CAP`.
    for budget in range(1, flat_cap + 1):
        hit = regex.search(rf"(?:{flat}){{e<={budget}}}", page,
                           regex.IGNORECASE)
        if hit:
            return hit.group(0), budget
    return None
