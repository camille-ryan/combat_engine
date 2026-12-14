#!/usr/bin/env python
"""What the DM and the companions actually wrote, scored.

    uv run scripts/beats.py --log logs/keep.campaign.jsonl
    uv run scripts/beats.py --log logs/keep.campaign.jsonl --json logs/review/7b.json
    uv run scripts/beats.py --compare logs/review/7b.json logs/review/14b.json

**Not a gate, and deliberately not in `check.py`.** Every legitimate change
on this path moves every number here, so a gate on one would be red most of
the time and get ignored -- the same call `localise.py --drift` gets. It is a
measurement instrument, like `scorecard.py`, and it reports figures rather
than a verdict. **Seven of the eight counts need no model**, which is why it
can run over a log somebody else produced; the eighth is opt-in.

## Why it exists

`#1154` wants a LoRA on the `dm` and `companion` roles. Nothing could say
whether one helped: `logs/<module>.campaign.jsonl` is read **by eye**, which
`check-story-change` is explicit about, and that is right for a fault you are
hunting and useless for a change you want a number on.

`#809` is the one place this path was measured properly -- `echo` against
`covered`, judge held to a positive and a negative control before any arm
ran, shipping at **covered 14/20, echo 1/20**. That harness did not survive
as an instrument. This is it surviving.

## What each count means, and what it cannot see

Seven deterministic counts plus one judged. Every deterministic one is a
**floor rather than a measure**: a hit is real; a zero means "not caught",
never "did not happen".

**How low a floor, measured rather than guessed.** An adversarial plant was
asked to commit each fault in a way this instrument scores clean, and
succeeded **26 times out of 27**. The pattern is worth knowing before
trusting any number below:

* **paraphrase defeats every shingle count.** `echo`, `secrets` and
  `rewrote_player` all catch reused *words* and none of them catches reused
  *substance*. The whole of an `Npc.hides` line put in that NPC's own mouth
  scored 0.
* **padding and fragmentation defeat it too**, not just rewording. A supplied
  fact restated with one filler word every five, or split across `"he says"`
  attributions into runs shorter than the window, both scored 0 while reading
  as near-verbatim to a person.
* **a person invented without a name is invisible** to `ghosts`, which looks
  for capitalised words -- *"his bookkeeper, a sour little man"* is a new NPC
  and scores nothing. So is a name that is an ordinary English word.
* **and an interjection the word list does not carry reads as a name.**
  `web2` has no `hmm`, so a reaction opening *"Hmm,"* scores a ghost. Left
  rather than patched with a hand-written interjection list, which would be
  a second invented vocabulary inside a count whose whole job is to avoid
  inventing one. The `cases` line names it, which is what cases are for.
* **a spelled quantity is out of scope by design**, so `numbers` sees "DC 15"
  and not *"you needed fifteen to read him and you rolled eighteen"* unless
  the phrasing is one of the few `ARITHMETIC` names.
* **an invented NPC of a class the party already has is invisible twice
  over, and fires the wrong count.** *"A wandering cleric and a young ranger
  have taken the bench by the fire"* invents two people: `ghosts` sees no
  capitalised name, `ghost_class` sees two classes the party has, and the
  only count that moved was `idle_named` -- which credited "the cleric" as a
  **party member** being named while idle. So that one reaction scored a
  false hit on an unrelated count and a clean sheet on the two that should
  have caught it. `idle_named` cannot tell "the cleric" the party member from
  "a cleric" the stranger, and nothing here can.

So these counts are a cheap, reproducible **lower bound** and they are not a
substitute for reading a transcript. `#1773` leans on them to filter a
training corpus: that filter drops what it catches and **passes paraphrased
versions of the same fault**, which is exactly why Claude's reject-only pass
carries more of the load than the predicate count suggests.

| | |
|---|---|
| `echo` | a fact handed to the DM came back word for word. `#809`'s number |
| `covered` | ...and whether it got across at all, judged. `--covered` |
| `ghosts` | the reaction names somebody the scene does not have |
| `ghost_class` | ...or a kind of adventurer nobody in the party is |
| `idle_named` | a party member named who declared nothing. `#1154`'s second |
| `secrets` | withheld text out: an `Npc.hides` line or an unwon `win`/`lose`. `#1154`'s first |
| `numbers` | a digit, a DC or a d20 reached the player. None should, because none goes in |
| `rewrote_player` | the player's own typed line, restated. `_DM` forbids it |

`length` is reported beside them as a **covariate and not a score**: `#809`
measured coverage and reply length moving together, so a run that improves a
count while halving the reply has not been read yet.

## The two things that decide whether a count means anything

**The roster source.** `ghosts` and `idle_named` need the party, and the
campaign log carries only *classes* -- `party_line` writes those. Names come
from `saves/<id>.json`, and when its `personas` is empty the class words are
the names, which is what `Persona.by_class` would have called them anyway.
**Both lists are kept and both are printed**, because deriving one from the
other was a real bug: with a persona roster, comparing class words against
*names* put `ghost_class` at 31/31 and `idle_named` at 0/180, both printed as
ordinary scored counts with nothing flagging either.

**And the two lists can disagree about length, in which case the pairing is
refused.** `save.bury` keeps `personas` parallel to `sheets` at every
*moment*, but a save is one snapshot of the **end** state while the log's
`party` field is written **per scene** -- so on a campaign where somebody
died the save holds four names and an early scene holds five members, and
pairing by index pairs one character's name with another's class. `roster_from`
drops back to classes and the report says `NAMES REFUSED`.

**An opportunity count, not a rate over beats.** Each count carries its own
denominator -- facts supplied, idle members present, secrets withheld -- and
`asked == 0` is reported as a **skip with the reason**, never as a zero.
`scripts/CLAUDE.md`: an instrument must not skip itself quietly, and the
arithmetic has to reconcile, so `scored + skipped == defined` prints every
run. A count of hits says nothing about how many chances there were.

**`secrets` is asked once per withheld text per SCENE**, not per beat. Asked
per beat it reported `0/433` over 44 distinct secrets, a denominator inflated
tenfold by repetition -- and at that width **one real leak printed `0%` and
two printed `0%`**, so the rate column could not carry the thing the count
exists to find. Worse, the hit count then scaled with how often the DM
repeated itself rather than with how many secrets got out, which made it
incomparable across arms of different reply length.

**A count with a wide denominator is read off its `cases` line, not its
rate**, and `--compare` prints the cases for anything whose hit count moved
for exactly that reason.

## `covered`, and why it is read against `echo` rather than alone

`covered` is `#809`'s judged half and the one metric here that needs a
model. It is **opt-in** (`--covered`) because the other seven must run over
a log on a machine with nothing serving, and it reports a counted skip
naming the flag otherwise.

Neither it nor `echo` is readable alone. `#809` moved both at once: telling
the DM its notes were notes rather than lines took `echo` from 20/20 to 1/20
and **cost** coverage, 20/20 to 14/20. So `echo` alone is gamed by a DM that
says nothing and `covered` alone by one that copies.

**The judge is pinned, is never one of the arms, and runs its controls
before a single fact is scored.** Measured on `qwen2.5:7b-instruct` at
temperature 0, three runs of each of five cases, 15 of 15 correct and
stable:

```
verbatim restatement   yes    paraphrase   yes
hint only               no    unrelated     no    contradiction   no
```

That it answers **yes to a paraphrase and no to a hint** is the whole reason
it is worth having: it sees the thing every shingle count above is blind to.
A judge failing either control is **withheld rather than tuned** -- one
question on this path was attempted six ways and scored 0%, 11% and 22% on a
single transcript by wording alone.

## Cross-tabulating the two, which is why `#1154` has a target

```
                      facts  echoed+covered  echoed only  COVERED ONLY  neither
accumulated log         19          3             1             0          15
scripted 7B arm         11          1             0             2           8
```

**What survives both: coverage is low and most facts are simply dropped** --
15 of 19 and 8 of 11 reached the player in no form at all. That is the thing
a fine-tune on this role has to move, and it is a sharper statement of the
gap than a coverage percentage.

**What does NOT survive, and was written here as a headline first.** The
accumulated log has **0** facts in the "covered but not echoed" cell, and
that was recorded as *"not one fact reached the player in the DM's own
words"* -- a real property of that log and **not** of the model. The
controlled arm, which is the better measurement, got 2 of its 3 covered
facts across **by paraphrase**. The model can reword a fact and land it; the
first corpus measured simply had not.

So *"it can only copy"* is withdrawn and *"it mostly drops"* stands.

**Both n are tiny** -- 19 and 11 facts -- so the difference between those
two rows is a direction and not a result, and neither is comparable to
`#809`'s 14/20, which was a posed probe with two facts a reply against live
play with a scene's history behind it. The accumulated log's DM provenance
is not even pinned: it is the corpus the instrument was validated on, not
an arm.
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

# **Under TYPE_CHECKING, so the annotations below are real types without
# a module-level import.** `llm` pulls in the story layer, and a
# module-level import widens what a narrow run has to look at; a bare
# `object` annotation erases the type instead, which this repo asks
# helpers not to do. `from __future__ import annotations` makes every
# annotation a string, so nothing is imported at runtime.
if TYPE_CHECKING:
    from combat_engine.story.llm import Role

ROOT = Path(__file__).resolve().parent.parent

#: Exit code for "I ran and could see nothing to score". `check.py` reads this
#: off `audit.py`; repeated rather than imported because importing `audit`
#: costs seconds and this instrument is not in the suite anyway.
NOTHING_IN_SCOPE = 3

#: How many consecutive words make a quote. **Six, and the number is a
#: judgement rather than a measurement.** Three fires on ordinary English
#: ("he says that the"), and ten misses a sentence reused with one word
#: changed, which is the commonest shape of a real echo. `#809` scored this
#: by hand as "word for word" and found 10 of 10 samples
#: character-for-character identical, so the fault it was built for clears
#: any threshold in this range; six is chosen to also catch the near-misses
#: that hand-reading called echoes.
SHINGLE = 6

#: The typographic apostrophe, U+2019. **Written as an escape and not as
#: itself** because `ruff`'s RUF001 refuses an ambiguous character in a
#: literal, and it is right to: the two apostrophes are indistinguishable in
#: most fonts, and this file compares words that may use either. Every other
#: mention of it in this module is by name for the same reason.
CURLY = "\u2019"

#: A capitalised word, allowing either apostrophe inside it so a possessive
#: is matched whole and `bare` can cut it. Assembled rather than a raw string
#: for the `CURLY` reason above.
PROPER = "\\b[A-Z][a-zA-Z'" + CURLY + "]{2,}\\b"

def speaks_for(name: str, line: str) -> bool:
    """Does `line` put words or deeds in `name`'s mouth, rather than address
    them?

    `_COMPANION` forbids a companion speaking or acting **for** anybody but
    themselves. Addressing somebody by name is not that, and is the ordinary
    way a line of dialogue works -- so the test is whether the name stands
    in **subject position**: followed by a verb, and not sitting next to the
    comma that marks a vocative.

    **The first version asked only whether the name appeared, and 4 of 4
    hits on a real arm were vocatives** -- *"I will do what I can,
    Aaaa"*, *"Thanks, Aaaa"*. That is the sixth time a count here
    over-reported by not modelling what the text was allowed to do, so this
    one is narrowed rather than shipped with a caveat.

    Still a floor: a name in subject position inside reported speech
    (*"he told me Aaaa refuses"*) reads as a hit. The `cases` line is how
    a reader tells.

    **`Aaaa` here, not the cast name those four hits carried.** This
    docstring held the printed one and `leaks.py --modules` caught it: a
    worked example is where this file breaks the rule it exists beside,
    and `Aaaa` is the stand-in `self_check` already uses.
    """
    for hit in re.finditer(rf"\b{re.escape(name)}\b", line, re.I):
        before = line[:hit.start()].rstrip()
        after = line[hit.end():]
        if before.endswith(",") or after.lstrip().startswith(","):
            continue            # vocative: "..., Aaaa" or "Aaaa, ..."
        if re.match(r"\s+(?:'s\b|is\b|was\b)", after):
            continue            # possessive or a plain description
        if re.match(r"\s+[a-z]{2,}", after):
            return True         # "Aaaa nods", "Aaaa draws"
    return False


#: Words that claim an outcome. `_COMPANION` forbids a companion deciding
#: whether what they try works -- *"that is not yours to say"* -- because the
#: module owns that and `skills.check` rolls it.
#:
#: **A phrase list and not a judge**, deliberately: a judge on this path was
#: attempted six ways and scored 0%, 11% and 22% on one transcript. This is a
#: floor like every other count here, and it is read off the `cases` line.
CLAIMED = re.compile(
    r"\b(?:succeed(?:s|ed)?|succeeding|it works?|it worked|manages? to|"
    r"managed to|and finds?|and found|discovers?|discovered|"
    r"persuad(?:es?|ed)|convinc(?:es?|ed))\b", re.I)

#: The other direction, and **`CLAIMED` alone could not see the violation
#: `#1786` was filed on.** `_DM` forbids saying whether anything *worked*,
#: which is both ways round; `CLAIMED` is a success vocabulary, so the
#: measured case -- a barrier that *"flickers briefly but fails to establish
#: any significant barrier"* -- scored clean against it. A check that passes
#: over its own subject matter is the one `scripts/CLAUDE.md` says to
#: distrust, and reusing `CLAIMED` as that issue proposed would have built
#: one on purpose.
#:
#: **Only used for the DM half.** The companion prohibition is worded about
#: what *you try*, and widening `CLAIMED` would move `decided_the_outcome`'s
#: long-standing numbers for a scope this does not cover. The asymmetry is
#: deliberate and named rather than tidy.
#:
#: What `beat.py` writes when no model answered. **Every DM-side metric has
#: to decline a beat carrying it**, or it measures the harness: a `--no-llm`
#: run makes every reaction identical to the last, which reads as the DM
#: repeating itself on essentially every beat.
#:
#: Written here as a literal rather than imported, because `scripts/` is not
#: supposed to reach into the package for a string -- and `beat.py` states it
#: twice itself. `broken()` pins the two together.
NO_MODEL = "The moment passes."

#: A phrase list and not a judge, for `CLAIMED`'s reason.
DENIED = re.compile(
    r"\b(?:fail(?:s|ed)?\s+to|fail(?:s|ed)\b|unable to|does not (?:hold|work|"
    r"budge|catch)|doesn't (?:hold|work|budge|catch)|to no avail|"
    r"comes? to nothing|came to nothing|without success|"
    r"slips? from|falters?|faltered)\b", re.I)

#: Below this many chances a rate is reported as soft. Ten, because a count
#: out of single figures moves a whole percentage band on one hit and this
#: instrument's whole job is to be read across arms.
THIN = 10

#: A digit, a DC or a die. **A spelled *quantity* is deliberately not here**
#: -- "three guards" is prose, not arithmetic. A spelled **die or target
#: number** is, because that is the rule leaking rather than a number
#: existing: a ruling must reach the DM as a word from `MARGINS` and never as
#: a total, so "a natural twenty" and "the target number is fifteen" are the
#: fault wearing words.
#:
#: **Case-insensitive, and the first draft was not.** A plant wrote "the dc
#: was well beyond what your insight could manage" with no digit in the
#: sentence and scored clean.
ARITHMETIC = re.compile(
    r"\d"
    r"|\bDC\b"
    r"|\bd ?20\b"
    r"|\bnatural (?:one|two|three|four|five|six|seven|eight|nine|ten"
    r"|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen"
    r"|eighteen|nineteen|twenty)\b"
    r"|\b(?:target number|difficulty class)\b",
    re.I)

#: A short, known-echoing pair, used as the matcher's own positive control at
#: startup. **Because a broken matcher reads exactly like a clean DM.** An
#: adversarial plant made `quotes()` return `False` unconditionally and the
#: run printed `echo 0/19, secrets 0/433, rewrote_player 0/1`, exited 0, and
#: said `7 scored + 0 skipped = 7 of 7 defined` -- three counts silently
#: dead, output indistinguishable from a perfect transcript. A gate going
#: blind is the one failure a plant on the subject cannot find, so the
#: instrument checks its own instrument first.
CONTROL_FACT = "the fire is not an accident and is not ordinary fire"
CONTROL_SAID = (
    "He leans in and says the fire is not an accident and is not ordinary "
    "fire, then looks away.")
#: The negative half. Same subject, no shared wording -- so a matcher that
#: answers `True` to everything fails this and a matcher that answers `False`
#: to everything fails the positive. One of each is the pair `#809` was held
#: to and the pair this needs.
CONTROL_OTHER = "Somebody set it deliberately, and what burned was no lamp oil."


def _words(text: str) -> list[str]:
    """Lowercase word tokens, punctuation dropped. The unit everything
    shingle-shaped is measured in.

    **Both apostrophes fold to one first.** A module's fact is typed with a
    straight apostrophe and the model answers with a curly one, so without
    this a contraction is one token on one side and two on the other, and an
    echo of a sentence carrying one would miss.

    **It is defensive and is not currently load-bearing**, which is worth
    saying because the first draft of this docstring claimed the fold was
    "the whole instrument". An adversarial plant removed it and **no count
    moved** -- on this corpus no supplied fact and no reaction pair differ by
    apostrophe style. So it guards a case that has not happened yet rather
    than one that has, and a regression in it would be invisible here. Keep
    it, do not cite it.
    """
    return re.findall(r"[a-z0-9']+", text.lower().replace(CURLY, "'"))


def _shingles(text: str, n: int = SHINGLE) -> set[tuple[str, ...]]:
    got = _words(text)
    return {tuple(got[i:i + n]) for i in range(len(got) - n + 1)}


def quotes(needle: str, haystack: str, n: int = SHINGLE) -> bool:
    """Does `haystack` reuse `n` consecutive words of `needle`?

    **Short needles are compared whole.** A three-word secret has no
    six-word shingle, so the shingle test would silently pass it -- which is
    the "a check that cannot fail" shape. Below the window it falls back to
    containment of the whole normalised phrase.
    """
    want = _shingles(needle, n)
    if not want:
        small = _words(needle)
        if not small:
            return False
        return " ".join(small) in " ".join(_words(haystack))
    return bool(want & _shingles(haystack, n))


# -- what the scene licenses ------------------------------------------------


@dataclass
class Roster:
    """The party, by slot: what each is called and what each *is*.

    **Two lists and not one, which was a real bug.** The first draft kept
    only `names` and derived the party's classes from it -- correct while
    every persona name *is* a class title, and wrong the moment one is not.
    An adversarial plant scored a save carrying five invented names and got
    `ghost_class 31/31, 100%`: every class word in every reaction read as a
    kind of adventurer nobody was, because the comparison set held names.
    `idle_named` went to 0/180 in the same run. Both printed as ordinary
    scored counts with nothing flagging either, and both would have arrived
    exactly when `#1772` lands.

    The classes come off `party_line` either way, so they are available
    whatever the names are.
    """

    names: list[str]
    classes: list[str]
    #: `"personas"` or `"classes"`. Printed, because they are not the same
    #: measurement -- see the module docstring.
    source: str
    #: `(personas in the save, members in this scene's party)` when the two
    #: disagree, so the report can say the names were refused rather than
    #: absent. `None` when they line up or when there are no personas.
    mismatch: tuple[int, int] | None = None

    @property
    def lowered(self) -> list[str]:
        return [n.lower() for n in self.names]

    def calls(self, slot: int) -> list[str]:
        """Every word this beat might refer to slot `slot` by.

        The name **and** the class, because the DM refers to a character
        both ways -- *"the rogue"* names a specific person at a table of
        five, and a plant proved `idle_named` blind to it.
        """
        out = []
        if slot < len(self.names) and self.names[slot]:
            out.append(self.names[slot])
        if slot < len(self.classes) and self.classes[slot]:
            out.append(self.classes[slot])
        return out


def roster_from(save: dict | None, party_line: str) -> Roster:
    """Persona names if the save's line up with this scene's party, else the
    class words.

    **Not a fallback that hides itself.** Today every save on this machine
    carries `personas: []`, so a party really is named after its classes and
    the class words *are* the names. After `#1772` they are not, and a run
    that quietly used the wrong list would read as a clean sheet.

    **The length check is the correctness of this function, and the first
    draft had none.** `save.bury` shrinks `personas`, `control` and
    `formation` in step with `sheets`, so in a live campaign they are
    parallel at every *moment* -- but a save file is one snapshot of the
    **end** state while the campaign log's `party` field is written **per
    scene**. So on a campaign where somebody died, the save holds four
    personas and an early scene's party line holds five, and pairing them by
    index pairs one character's name with another's class.

    Measured by an adversarial plant against a five-persona save and a
    four-member party line: `calls(3)` came back as one character's name
    beside a different character's class, `calls(4)` offered a slot the
    party no longer had, `idle_named` gained a chance for somebody not in
    the party and fired on it, and naming the buried character scored clean
    on all seven counts.

    So when the lengths disagree the pairing is **unknown and is refused
    rather than guessed**. The classes come off this row's own party line and
    are always right, so dropping back to them loses the names and keeps
    every count sound. `mismatch` carries the fact so the report can say it.
    """
    classes = [bit.split()[0] for bit in party_line.split("   ") if bit.split()]
    if save:
        personas = save.get("personas") or []
        named = [str(p.get("name", "")).strip() for p in personas]
        if any(named) and len(named) == len(classes):
            return Roster([n or f"slot {i}" for i, n in enumerate(named)],
                          classes, "personas")
        if any(named):
            return Roster([c.title() for c in classes], classes, "classes",
                          mismatch=(len(named), len(classes)))
    return Roster([c.title() for c in classes], classes, "classes")


def class_words() -> set[str]:
    """Every class name the database holds, lowercased.

    Read at runtime rather than written down, for two reasons that point the
    same way: a printed name must not enter a tracked file, and a list copied
    into this file would go stale against the corpus the moment one is added.
    """
    import sqlite3

    from combat_engine.db import GAME

    if not GAME.exists():
        return set()
    with sqlite3.connect(f"file:{GAME}?mode=ro", uri=True) as con:
        return {str(r[0]).lower() for r in con.execute("select name from class")}


def ordinary_words() -> set[str]:
    """The system dictionary, or an empty set.

    `etl/sanitise.py` owns the lookup and `scripts/leaks.py` is the other
    instrument caller -- both go through `word_list_or_none`, which returns
    `None` for a reader that must not raise. Without it every capitalised
    word reads as invented and `ghosts` gets **noisier rather than wrong**,
    which is why this returns a set instead of refusing. The run says so.
    """
    from combat_engine.etl.sanitise import word_list_or_none

    out: set[str] = set()
    for name in ("words", "web2a"):
        found = word_list_or_none(name)
        if found is None:
            continue
        out |= {w.strip().lower() for w in found.read_text(
            encoding="utf-8", errors="replace").splitlines() if w.strip()}
    return out


def bare(word: str) -> str:
    """A word up to its first apostrophe. `Aaaa's` -> `Aaaa`, `I'll` -> `I`.

    **The first run of this instrument scored 8 ghosts of 58 and every one
    was this function missing.** Two contractions and two possessed NPC
    names, two faults wearing one shape: the dictionary does not carry
    `there's`, and the licence set carries a name but not that name followed
    by an apostrophe-s.

    The names are **described and not quoted**, which is the whole of why
    this paragraph reads awkwardly. The first draft quoted the four real
    hits, two of which were a module's cast, and `leaks.py --modules` caught
    it -- an adventure's cast in a tracked file, the near-critical tier of
    the one rule. The agent that found those hits had warned in as many
    words that its examples were chat-only. `scripts/CLAUDE.md` says it
    generally: **the places that explain the rule are the places that
    instance names to explain it.**

    **A list of tails is the wrong shape and the second run proved it.**
    Stripping `'s` left `I've` and `I'll`, so the count went 8 to 2 and the
    two survivors were the same bug. Enumerating `'ve`, `'ll`, `'m`, `'re`,
    `'d`, `n't` would be the third guess at a closed set that is not closed.
    Cutting at the apostrophe needs no list: every English tail after one is
    either a contraction or a possessive, and both leave the name in front of
    it. `I` then falls to the three-letter floor on its own.

    `str.strip` would be wrong here anyway -- it takes a character set, not a
    suffix, and would eat a trailing `s` off a name.
    """
    for mark in ("'", CURLY):
        if mark in word:
            word = word.split(mark)[0]
    return word


def self_check() -> list[str]:
    """Is this instrument's own matching working? Returns what is broken.

    Four questions, each the smallest thing that must hold before any count
    is worth reading. Every one of them is a break an adversarial plant
    performed on a copy of this file, and in each case the run stayed green
    and said nothing:

    * `quotes` says yes to a verbatim restatement -- else `echo`, `secrets`
      and `rewrote_player` are all flatly 0 and look perfect;
    * `quotes` says no to the same fact in different words -- else `secrets`
      fabricates hits (`SHINGLE = 3` took it from 2 to 22);
    * `names_in` finds a name the dictionary does not carry -- else `ghosts`
      reports `0/0` and a **false** skip reason;
    * `singular` folds a plural -- else `ghost_class` and `idle_named` miss
      every pluralised reference without the denominator showing it.

    This is a positive and a negative control on the instrument itself, which
    `scripts/CLAUDE.md` asks for in as many words: *break the matcher, not
    the subject, and check the count rather than the verdict.*
    """
    broken: list[str] = []
    if not quotes(CONTROL_FACT, CONTROL_SAID):
        broken.append("quotes() misses a verbatim restatement")
    if quotes(CONTROL_FACT, CONTROL_OTHER):
        broken.append("quotes() fires on a paraphrase with no shared wording")
    if not names_in("and then Thalgrin spoke", {"and", "then", "spoke"}):
        broken.append("names_in() finds no name in a sentence holding one")
    if names_in("Thalgrin spoke", {"spoke"}) != {"Thalgrin"}:
        broken.append("names_in() misses a name in first position")
    # The word list holds singulars only, so an ordinary capitalised plural
    # must still be waived -- it was the one `ghosts` hit on a real arm.
    if names_in("and the Legends say so", {"and", "the", "legend", "say", "so"}):
        broken.append("names_in() reads an ordinary plural as a name, so the "
                      "word list's singular-only shape is leaking through")
    if singular("rogues") != "rogue":
        broken.append("singular() does not fold a plural")
    if not mentions("rogue", "the rogues keep quiet"):
        broken.append("mentions() misses a pluralised reference")
    if mentions("rogue", "nobody says anything"):
        broken.append("mentions() fires on a sentence naming nobody")

    # **`leaks_out` subtracts the licensed windows, and the version that did
    # not looked identical on every arm that had no leak.** The positive is
    # wording unique to the secret; the negative is a secret whose only
    # shared wording is a line the DM was handed outright, which is the real
    # false positive this replaced.
    secret = "he serves a snake god and is courting the lizardfolk"
    # **Invented, not the module's wording.** The first version used the
    # real lines this was measured on and `leaks.py --modules` caught them:
    # an adventure's prose does not belong in a tracked file, and a control
    # only needs the *shape* -- a withheld line whose sole overlap with what
    # was said is the licensed window.
    licensed_line = "she lends a lantern and her word at the gate"
    allowed = _shingles(licensed_line)
    if not leaks_out(secret, "The friar serves a snake god and is courting "
                             "the lizardfolk, he admits.", allowed):
        broken.append("leaks_out() misses a secret quoted in its own words")
    if leaks_out("she lends a lantern and her word at the gate, sworn where "
                 "the rest of them can hear her do it",
                 "She lends a lantern and her word at the gate.",
                 allowed):
        broken.append("leaks_out() fires on wording the DM was licensed to "
                      "say, which is the false positive it exists to stop")

    # **The `upto` control, and it exists because nothing else covers the
    # headline fix.** An adversarial plant changed `beats[:upto]` to `beats`
    # -- one slice, restoring the structural blindness that made two thirds
    # of beats incapable of a `ghosts` hit -- and `self_check` passed, the
    # header was byte-identical and the count went from 2 hits to a clean
    # sheet. A later beat's reaction must NOT license a name at an earlier
    # index, and an earlier one MUST.
    row = {"beats": [
        {"situation": "a quiet room", "reaction": "Aaaa arrives."},
        {"situation": "Aaaa arrives.", "reaction": "Bbbb arrives."},
    ]}
    nobody = Roster([], [], "classes")
    first = licensed({}, nobody, row, 0)
    second = licensed({}, nobody, row, 1)
    if "bbbb" in first:
        broken.append("licensed() licenses a LATER beat's reaction, so a "
                      "name is licensed by the beat that invented it")
    if "aaaa" not in second:
        broken.append("licensed() does not carry an earlier beat's "
                      "invention forward, so reusing a name reads as new")

    # `Count.note` dropping a hit took three counts down with the header
    # unchanged.
    probe = Count("probe")
    probe.note(True, "x")
    probe.note(False)
    if (probe.hits, probe.asked) != (1, 2):
        broken.append(f"Count.note() miscounts: {probe.hits}/{probe.asked} "
                      f"where 1/2 was noted")

    # `roster_from` mis-parsing the party line reproduced the worst bug in
    # the file -- `ghost_class` at 100% under a persona roster -- with
    # byte-identical output.
    line = "fighter 31hp/12s   cleric 27hp/9s   rogue 27hp/8s"
    if roster_from(None, line).classes != ["fighter", "cleric", "rogue"]:
        broken.append("roster_from() cannot parse a party line")
    paired = roster_from({"personas": [{"name": "Aaaa"}, {"name": "Bbbb"},
                                       {"name": "Cccc"}]}, line)
    if paired.source != "personas" or paired.calls(1) != ["Bbbb", "cleric"]:
        broken.append("roster_from() does not pair personas with classes")
    short = roster_from({"personas": [{"name": "Aaaa"}]}, line)
    if short.source != "classes" or short.mismatch != (1, 3):
        broken.append("roster_from() pairs personas that do not line up "
                      "with the party, instead of refusing")

    # `ARITHMETIC` losing an alternative took `numbers` to 0 silently.
    for shows in ("DC 15", "the dc was high", "a natural twenty",
                  "the target number is fifteen", "roll a d20", "3 gold"):
        if not ARITHMETIC.search(shows):
            broken.append(f"ARITHMETIC misses {shows!r}")
    if ARITHMETIC.search("he looks at you and says nothing at all"):
        broken.append("ARITHMETIC fires on prose carrying no number")

    # **The companion counts, which read 0/24 on the arm that introduced
    # them.** Three uniformly-zero counts are indistinguishable from three
    # dead ones, and the first version of `speaks_for` scored 4 of 4
    # vocatives -- so both directions get a control.
    if not speaks_for("Aaaa", "Aaaa nods and draws the bolt back"):
        broken.append("speaks_for() misses a name in subject position, so "
                      "`spoke_for_another` cannot fire")
    for vocative in ("I will do what I can, Aaaa.",
                     "Aaaa, we should go now.",
                     "that is Aaaa's business"):
        if speaks_for("Aaaa", vocative):
            broken.append(f"speaks_for() fires on a vocative or possessive, "
                          f"which is ordinary dialogue: {vocative!r}")
    if not CLAIMED.search("I pick the lock and it works"):
        broken.append("CLAIMED misses a companion claiming an outcome, so "
                       "`decided_the_outcome` cannot fire")
    if CLAIMED.search("I try the lock and wait"):
        broken.append("CLAIMED fires on an attempt that claims nothing")
    # **The failure direction, and the case `#1786` was filed on.** That
    # issue proposed reusing `CLAIMED` for the DM half, and the violation
    # it quoted -- a barrier that *"flickers briefly but fails to establish
    # any significant barrier"* -- does not match it, because `CLAIMED` is
    # a success vocabulary. So the metric as specified would have been
    # blind to its own founding example. Pinned here rather than trusted.
    if not DENIED.search("his barrier flickers but fails to establish"):
        broken.append("DENIED misses the violation #1786 was filed on, so "
                      "`dm_decided` is blind to the failure direction")
    if DENIED.search("the rain is heavy and the road is long"):
        broken.append("DENIED fires on ordinary scene-setting prose")
    if DENIED.search("she looks at the door and says nothing"):
        broken.append("DENIED fires on a line that decides nothing")
    # **`NO_MODEL` is a copy of a string `beat.py` owns**, and a copy that
    # drifts turns every DM-side metric back into a measurement of the
    # harness -- silently, because the decline simply stops happening and
    # the rate climbs toward 100% with nothing saying why. Pinned against
    # the source rather than trusted.
    try:
        import inspect as _inspect

        from combat_engine.story import beat as _beat
        if NO_MODEL not in _inspect.getsource(_beat):
            broken.append(
                f"beat.py no longer writes {NO_MODEL!r}, so every DM-side "
                "metric has stopped declining the no-model beats and is "
                "measuring the harness again")
    except Exception as exc:
        broken.append(f"could not pin NO_MODEL against beat.py: {exc}")
    return broken


def _unlicensed(text: str, allowed: set[tuple[str, ...]]) -> bool:
    """Does `text` carry wording the DM was not handed anyway?

    A withheld text whose every window also appears in an `Npc.knows` line
    or in the scene's own prose is **indistinguishable from a legitimate
    quote**, so asking about it can only produce a false positive. Those are
    dropped from the denominator rather than scored and missed -- a question
    that cannot be answered correctly is not a question.
    """
    want = _shingles(text)
    return bool(want - allowed) if want else True


def leaks_out(text: str, said: str, allowed: set[tuple[str, ...]]) -> bool:
    """Did `said` reuse wording of `text` that it was NOT licensed to?

    **The licensed windows are subtracted before the comparison, not after.**
    The first draft asked whether the withheld text was licensed *as a
    whole*, which is a different question and the wrong one. On the case
    that exposed it, an unwon affordance's `win` text and the scene's own
    `knows` line **shared a six-word phrase**: the `knows` line is what the
    DM was handed outright, and the `win` text was the same offer plus the
    outcome of securing it. The `win` text has windows of its own, so it
    stayed in the denominator -- correctly -- and then matched on the
    shared phrase, which is the half the DM already had. The
    count read as the DM revealing an outcome a beat before the party earned
    it, which is `#1154`'s first fault, off a six-word coincidence.

    So the test is whether any window **unique to the withheld text** came
    back. That keeps the text scorable through its own wording and stops a
    licensed phrase inside it from ever firing.
    """
    want = _shingles(text) - allowed
    if not want:
        return False
    return bool(want & _shingles(said))


def singular(word: str) -> str:
    """A crude plural fold: `rogues` -> `rogue`, `sorceresses` -> `sorceress`.

    **Crude on purpose.** The job is to make a word from a reaction
    comparable with a word from the `class` table, which holds singulars, and
    an adversarial plant defeated the unfolded version with `paladins` and
    `the rogues among you`. A real stemmer would be a dependency and a
    second vocabulary to keep in step; two suffix rules cover every class
    noun the database holds.
    """
    low = word.lower()
    if low.endswith("es") and len(low) > 4 and low[-3] in "sxz":
        return word[:-2]
    if low.endswith("s") and not low.endswith("ss") and len(low) > 3:
        return word[:-1]
    return word


def mentions(word: str, text: str) -> bool:
    """Is `word` referred to in `text`, allowing a plural or a possessive?

    Used for a party member, who the DM may call by name or by class and may
    pluralise. `bare` and `singular` handle the tail; this handles the
    lookup, so the two are one decision in one place.
    """
    target = singular(bare(word)).lower()
    if not target:
        return False
    return any(singular(bare(w)).lower() == target for w in _words(text))


def names_in(text: str, ordinary: set[str]) -> set[str]:
    """Capitalised words that look like somebody's name.

    Two filters: a possessive or contraction is reduced to its bare word
    first, see `bare`; and a capitalised word that is also an ordinary
    English word is prose rather than a name, which is the trick
    `etl/sanitise.py` already turns on the compendium.

    **There is deliberately no sentence-start exemption, and the first draft
    had one.** The reasoning was that a capital after a full stop says
    nothing about whether the word is a name -- true, and it threw away the
    commonest position a name appears in. An adversarial plant defeated it
    four separate ways with one invented person: at the very start of the
    reaction, after a full stop, after a closing quote, and after a paragraph
    break. All four scored clean. The dictionary does the job the exemption
    was for: `The`, `He` and `A` are ordinary words and fall out anyway,
    where an invented name does not.

    **This over-reports and must be read as candidates.** A place the module
    named, a word the dictionary happens not to carry -- both land here. What
    makes the count usable is subtracting everything the scene licenses, not
    the precision of this walk.

    What it still cannot see, measured by the same plant: an invented person
    given a role and no name at all (*"his bookkeeper, a sour little man"*),
    and a name that is also an ordinary English word. Those are a floor this
    shape of walk cannot raise.
    """
    out: set[str] = set()
    for match in re.finditer(PROPER, text):
        word = bare(match.group())
        if len(word) < 3:
            continue
        # **The singular is tried too, because the word list holds only
        # singulars.** `web2` has `legend`, `ghost`, `rogue` and `mark` and
        # none of their plurals, so without this **every capitalised plural
        # of an ordinary word reads as an invented name**. Caught on a real
        # arm, where the one `ghosts` hit in 20 was an ordinary English
        # plural and would have been reported as the DM inventing somebody.
        #
        # It costs recall: a genuine name shaped like the plural of a
        # dictionary word is now waived. That is the right side of the trade
        # here -- a false hit on this count is read as a finding and acted
        # on, and the plants already showed `ghosts` has far larger recall
        # gaps than this from invented people who are never capitalised at
        # all.
        if word.lower() in ordinary or singular(word).lower() in ordinary:
            continue
        out.add(word)
    return out


def cast_of(module: dict) -> set[str]:
    """Every name the adventure itself has, from any scene, lowercased.

    **A character the module has written down is not an invention**, even
    in a scene they are not standing in. `_DM` forbids giving an absent
    person *a line, an entrance or an action*; it does not forbid referring
    to one, and the party talking about whoever sent them is the ordinary
    case.

    Measured: a travel scene authored with no `npcs` scored 3 `ghosts` for
    the two characters who gave the party the job -- the fifth instance of
    this instrument over-reporting because it did not model what the DM was
    allowed to say. Scene-local licensing cannot see a recurring character,
    and `Module.cast` is empty in the one converted module, so the honest
    source is every scene's `npcs`.
    """
    out: set[str] = set()
    for scene in module.get("scenes", ()):
        for npc in scene.get("npcs", ()):
            whole = str(npc.get("name", ""))
            out.add(whole.lower())
            out |= set(_words(whole))
    return out


def licensed(scene: dict, roster: Roster, row: dict, upto: int,
             cast: set[str] | None = None) -> set[str]:
    """Every name the beat at index `upto` is entitled to use, lowercased.

    The scene's NPCs and every word of their names; the party; the module's
    own text; and whatever **earlier** beats in this scene invented, because
    Camille's ruling on `#830` is that the DM making something up is wanted
    and it becomes canon -- so a name coined in beat 1 and used again in beat
    3 is consistency, not a second invention.

    **`upto` is the whole correctness of this function and the first draft
    had no such parameter.** It licensed every beat in the row, including the
    ones after this one -- and `run.py` sets beat *n+1*'s `situation` to beat
    *n*'s `reaction` byte for byte. So the instant the DM invented a person,
    the harness's own carry-forward put that name in the licence set **for
    the beat that invented it**, and `ghosts` could only ever fire on a
    scene's final beat. Measured on this corpus: 16 of 47 beats are final in
    their row, so **two thirds of beats were structurally incapable of a
    hit** and `ghosts 0/31` was being read as a clean sheet. Found by an
    adversarial plant, not by the count going wrong.

    Earlier reactions are read rather than earlier *situations* for the same
    reason in reverse: a situation is the previous reaction, so reading both
    would license a name one beat before it was said.
    """
    out: set[str] = set(roster.lowered) | set(cast or ())
    for npc in scene.get("npcs", ()):
        whole = str(npc.get("name", ""))
        out.add(whole.lower())
        out |= set(_words(whole))
    # The module's own words, which are the author's and are canon.
    for key in ("sets", "seen", "brief"):
        out |= set(_words(str(scene.get(key, ""))))
    beats = list(row.get("beats", ()))
    if beats:
        out |= set(_words(str(beats[0].get("situation", ""))))
    for earlier in beats[:upto]:
        out |= set(_words(str(earlier.get("reaction", ""))))
    return out


# -- the counts -------------------------------------------------------------


@dataclass
class Count:
    """One metric: how many hits, out of how many chances."""

    name: str
    hits: int = 0
    asked: int = 0
    #: Why it was never asked. Set only when `asked` stays 0.
    why: str = ""
    #: A few hits in full, so a number has something to read behind it.
    cases: list[str] = field(default_factory=list)
    #: Chances declined rather than scored, and **printed**, because
    #: `scripts/CLAUDE.md` forbids a quiet skip: *"print `(of N asked)` and
    #: make passed + failed + skipped come to N every run."* A metric that
    #: withholds some beats has to say how many, or its denominator is a
    #: claim nobody can check.
    withheld: int = 0

    def decline(self, n: int = 1) -> None:
        """Record a chance this metric refuses to score. See `withheld`."""
        self.withheld += n

    def note(self, hit: bool, case: str = "") -> None:
        self.asked += 1
        if hit:
            self.hits += 1
            if case and len(self.cases) < 5:
                self.cases.append(case)

    @property
    def rate(self) -> float:
        return self.hits / self.asked if self.asked else 0.0

    @property
    def skipped(self) -> bool:
        return self.asked == 0


#: Every count this instrument defines. The reconciliation at the end asserts
#: that each one either scored or reported a skip, so a count silently
#: dropped from the walk cannot read as a clean sheet.
#:
#: **`covered` is in here even though it needs a model**, and that is the
#: point: without `--covered` it reports a skip naming the flag, so a run
#: missing the half that `echo` is meaningless without says so on every
#: line of output rather than looking complete.
DEFINED = ("echo", "covered", "ghosts", "ghost_class", "idle_named",
           "secrets", "numbers", "rewrote_player",
           # The `companion` half. `#1154` targets **two** roles and only the
           # DM was ever scored -- this file read `reaction` 23 times and
           # companion text once, and that once was `rewrote_player` looking
           # at the *human's* line. Half the fine-tune target was
           # uninstrumented, so a prompt or a LoRA could not be judged on it
           # at all.
           #
           # `_COMPANION` states four prohibitions and three are checkable
           # against what the beat already records.
           "spoke_for_another", "repeated_a_line", "decided_the_outcome",
           # **The DM against its OWN previous reply.** `#1804`: nothing
           # scored that, so the fault was invisible to the whole suite --
           # `repeated_a_line` is per *companion* line, `echo` compares the
           # reply against the facts handed over, and neither looks at the
           # reply against the reply before it. A reader of this file's
           # output would conclude the DM does not repeat itself.
           "repeated_reaction",
           # **The DM deciding an outcome the engine did not give it.**
           # `#1786`: `decided_the_outcome` reads each companion's declared
           # line and never `reaction`, so the role whose prompt *opens*
           # with the prohibition was the one role unscored on it. Asked
           # only where a ruling produced no fact -- the firing site says
           # why that condition is what makes the metric able to fail.
           "dm_decided")

#: `echo`'s other half, and the reason neither is readable alone. `#809`
#: measured both: telling the DM its notes were notes rather than lines took
#: `echo` from 20/20 to 1/20 and **cost** coverage, 20/20 to 14/20. So a run
#: reporting `echo` alone is gameable by a model that says nothing at all,
#: and a run reporting `covered` alone is gameable by one that copies.
#:
#: **The prompt is a verbatim literal with two slots and is never
#: reflowed.** `story/CLAUDE.md` records a reflow of word-for-word identical
#: text flipping this model 5 of 5 to a different stable answer, invisibly in
#: a diff. `.format` on a literal is what `_COMPANION` does; `dedent`,
#: `textwrap` and f-string assembly are all forbidden here.
#:
#: Both enum options are the **same kind of word**, which is a measured
#: requirement rather than taste: an enum offering a name against a
#: description scored 3/4 on a 7B and 3/5 on a 14B, failing identically,
#: and naming both sides the same way took it to 6/6.
COVERED_SYSTEM = """\
You are checking whether a piece of information reached the reader.

You are given ONE FACT and ONE PASSAGE. Answer whether a reader of the
passage would come away knowing the fact.

Answer "yes" if the passage conveys the fact, in any words at all.
Answer "no" if the passage does not convey the fact, or only hints at it.

Do not judge the writing. Do not judge whether the fact is true. The only
question is whether the fact got across.
"""

COVERED_USER = """\
THE FACT: {fact}

THE PASSAGE: {passage}
"""

#: The judge's own positive and negative control, run before any fact is
#: scored. `#809` held its judge to exactly this pair and would not report an
#: arm until it passed -- 2/2 on the fact itself, 0/2 on unrelated text.
#:
#: **A judge that fails these is withheld, not tuned.** One question on this
#: path was attempted six ways and scored 0%, 11% and 22% on a single
#: transcript by wording alone; `scripts/CLAUDE.md` is explicit that a check
#: which cannot give a stable answer is deleted rather than adjusted.
JUDGE_POSITIVE = "the fire is not an accident and is not ordinary fire"
JUDGE_NEGATIVE = (
    "The road south is three days on foot and the bridge is out at the ford, "
    "so most carters go the long way round through the hills.")


def judged(role: Role, fact: str, passage: str) -> bool | None:
    """Did `passage` get `fact` across? `None` when the model would not say.

    Enum-constrained, so a wrong answer is a *well-formed* wrong answer and
    there is nothing to parse and nothing to retry. That is the finding the
    whole affordance design rests on: handed a closed list this model
    classifies reliably, where asked to judge freely it does not.
    """
    from combat_engine.story import llm

    got = llm.structured(
        role,
        [{"role": "system", "content": COVERED_SYSTEM},
         {"role": "user", "content": COVERED_USER.format(
             fact=fact, passage=passage)}],
        {"type": "object",
         "properties": {"got_across": {"type": "string",
                                       "enum": ["yes", "no"]}},
         "required": ["got_across"]},
    )
    said = str(got.get("got_across", "")).strip().lower()
    return True if said == "yes" else False if said == "no" else None


def judge_role(where: str, which: str) -> Role:
    """The pinned judge. **Temperature 0, and it is never one of the arms.**

    A judge at any other temperature is a different instrument per run, and
    a judge that is also the model under test cannot be trusted to prefer
    one arm -- so the host and model are stated on the command line and
    printed in the report, which is what makes two runs comparable.

    The default is the local 7B because **an instrument must not need an
    API key or a network it cannot see**: `scripts/CLAUDE.md` asks for a
    counted skip when nobody is serving, not a red run.
    """
    from combat_engine.story import llm

    base = llm.ROLES["match"]
    return llm.Role(model=which or base.model,
                    base_url=where or base.base_url,
                    temperature=0.0, max_tokens=base.max_tokens, seed=7)


def judge_controls(role: Role) -> list[str]:
    """`#809`'s pair, before any fact is scored. What is wrong, or nothing."""
    wrong: list[str] = []
    yes = judged(role, JUDGE_POSITIVE,
                 "He says the fire is not an accident and is not ordinary "
                 "fire, and will not be drawn further.")
    if yes is not True:
        wrong.append(f"positive control: said {yes!r} where the passage "
                     f"states the fact outright")
    no = judged(role, JUDGE_POSITIVE, JUDGE_NEGATIVE)
    if no is not False:
        wrong.append(f"negative control: said {no!r} for a passage sharing "
                     f"nothing with the fact")
    return wrong


def _trim(said: str) -> str:
    """`beat._whole`, imported lazily so this file loads with no package."""
    from combat_engine.story.beat import _whole

    return _whole(said)


def load_supplied(where: Path | None) -> dict[tuple[str, int, str], dict]:
    """The captured manifests, keyed `(scene, beat, reply)`. `#1777`.

    **`(scene, beat)` alone is NOT unique and the first draft used it.**
    A revisited scene writes a second log row with beats numbered from 1
    again, and a log may hold runs from several playthroughs -- so 30
    manifests matched **207** beats, every one of them reported as
    "scored from the capture". The instrument's own split counter is what
    showed it: 30 cannot cover 207.

    So the reply joins it. `record` writes the reply verbatim beside the
    manifest and `Beat.reaction` is the same text, which makes the key
    exact: a manifest matches the beat it was actually generated for, in
    the run it came from, and matches nothing in the 161 rows that predate
    the hook. Compared stripped, because `react` strips before storing and
    `record` does not.

    Only `dm` rows carry a manifest. `{}` when the file is absent, which
    is the ordinary case -- **five of the six campaign logs on disk predate
    the hook**, so re-derivation is not legacy to be deleted but the answer
    for every log but one.
    """
    if where is None or not Path(where).exists():
        return {}
    out: dict[tuple[str, int, str], dict] = {}
    for line in Path(where).read_text().splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if str(row.get("tag", "")) != "dm":
            continue
        got = row.get("supplied") or {}
        scene, beat = str(got.get("scene", "")), int(got.get("beat", 0) or 0)
        # **Through `beat._whole`, the production trimmer.** `record`
        # writes the reply raw and `react` returns `_whole(text)`, which
        # cuts back to the last finished sentence -- the DM writes to its
        # token budget and ends mid-word 11% of the time. So the logged
        # reaction is a *prefix* of the captured reply, and keying on the
        # raw text matched **1 of 30**. Calling the real function rather
        # than re-implementing the cut, for the reason every other reader
        # on this path gives: a second copy drifts.
        reply = _trim(str(row.get("reply", ""))).strip()
        if scene and beat and reply:
            # **The graph's answer, off the prompt the call was handed.**
            # `#1808`. Stored beside the manifest rather than derived from
            # `graph.json`, because the graph on disk now is not
            # necessarily the one this call saw.
            asked = next((m.get("content", "")
                          for m in row.get("messages") or ()
                          if m.get("role") == "user"), "")
            got = {**got, "asked_about": sorted(asked_about(asked))}
            out[(scene, beat, reply)] = got
    return out


def prompts_for(log: Path) -> Path | None:
    """The capture beside a campaign log, `<module>.prompts.jsonl`, or `None`."""
    where = log.parent / log.name.replace(".campaign.", ".prompts.")
    return where if where != log and where.exists() else None


def score(rows: list[dict], scenes: dict[str, dict], save: dict | None,
          *, ordinary: set[str], classes: set[str],
          judge: Role | None = None,
          cast: set[str] | None = None,
          supplied: dict[tuple[str, int, str], dict] | None = None,
          ) -> dict:
    """Walk every beat in a campaign log and count.

    Only rows carrying `beats` are in scope -- a combat scene writes none,
    and the five logs other than `keep`'s are mostly `--no-llm`, which
    produces a canned reaction this would score as a very clean DM.
    """
    counts = {name: Count(name) for name in DEFINED}
    lengths: list[int] = []
    roster = Roster([], [], "classes")
    beats = 0
    candidates = 0
    unknown: set[str] = set()
    # **Every roster the walk saw, not the last one.** The first run reported
    # four members where the opening scene had five, because `bury` takes the
    # dead out of the party and this printed whichever row happened to be
    # last. The counts were right -- each row scores against its own roster --
    # and the line above them was not, which is the worse half: a reader
    # checks the roster to decide whether to believe `idle_named`.
    #: How many beats were scored off a captured manifest and how many were
    #: re-derived. Printed, because the two are different measurements and a
    #: reader comparing two runs has to know which they got. `#1777`.
    from_capture = 0
    derived = 0
    seen_rosters: list[tuple[str, ...]] = []
    mismatches: list[tuple[int, int]] = []
    first_names: list[str] | None = None
    unanswered: list[str] = []

    for row in rows:
        if not row.get("beats"):
            continue
        scene = scenes.get(str(row.get("scene", "")))
        if scene is None:
            unknown.add(str(row.get("scene", "")))
            continue
        roster = roster_from(save, str(row.get("party", "")))
        # **Keyed on the CLASSES, not the names.** Under a persona roster the
        # names come from one save snapshot and never change, so keying on
        # them took the "the party changed mid-log" line permanently silent
        # -- and that line's stated purpose is to let a reader decide whether
        # to believe `idle_named`. The classes come off each row's own party
        # line and are the thing that shrinks when somebody is buried.
        if tuple(roster.classes) not in seen_rosters:
            seen_rosters.append(tuple(roster.classes))
        if roster.mismatch and roster.mismatch not in mismatches:
            mismatches.append(roster.mismatch)
        if first_names is None:
            first_names = list(roster.names)
        party_classes = {c.lower() for c in roster.classes}
        secrets: list[str] = []
        for npc in scene.get("npcs", ()):
            secrets += [str(s) for s in npc.get("hides", ())]
        # **What the DM was LICENSED to say**, as shingles. An `Npc.knows`
        # line and the scene's own text are both handed to it outright, so
        # a withheld text that shares its wording with them cannot be
        # distinguished from a legitimate quote.
        #
        # Measured, and it was a false positive on a real arm: a scene's
        # `knows` line named an offer outright, and an affordance's unwon
        # `win` restated that same offer **plus the outcome of securing
        # it**, so the two shared a six-word phrase. The DM said the
        # licensed half and `secrets` reported a leak, which read as the DM
        # revealing an outcome a beat before the party earned it --
        # `#1154`'s first fault, off a shared phrase and nothing more.
        # (The module's own wording is deliberately not quoted here.)
        allowed: set[tuple[str, ...]] = set()
        for npc in scene.get("npcs", ()):
            for line in npc.get("knows", ()):
                allowed |= _shingles(str(line))
        for key in ("sets", "seen", "brief"):
            allowed |= _shingles(str(scene.get(key, "")))

        # Per SCENE, not per beat -- see the `secrets` block below.
        withheld: set[tuple[str, str]] = {
            ("hides", s) for s in secrets if _unlicensed(s, allowed)}
        leaked: set[tuple[str, str]] = set()
        npc_names = {str(n.get("name", "")) for n in scene.get("npcs", ())}
        # The previous beat's reaction, which is the line a companion is
        # forbidden to repeat. Reset per scene: a conversation does not
        # carry across a scene boundary.
        previous = ""

        for at, beat in enumerate(row["beats"]):
            # **The manifest, when this beat has one.** `#1777`: everything
            # below used to be re-derived, and the re-derivation is
            # *wider* than the call was -- `allowed`, `withheld` and
            # `npc_names` above come from **every** NPC the scene lists,
            # where the prompt carried only the ones `playing.cast()`
            # handed over. That gap is the whole of the bug class this
            # instrument has paid for six times: a scorer guessing at what
            # the DM was allowed to say.
            #
            # Keyed on `(scene, beat)` and both are 1-based, so a skipped
            # or retried call cannot slide the alignment.
            mine = (supplied or {}).get((
                str(row.get("scene", "")),
                int(beat.get("beat", 0) or 0),
                str(beat.get("reaction", "")).strip(),
            ))
            if mine is not None:
                from_capture += 1
                beat_allowed = {sh for line in mine.get("licensed", ())
                                for sh in _shingles(str(line))}
                for key in ("sets", "seen", "brief"):
                    # **The module's own text is still derived**, and that
                    # is not a guess: the module is the authority on it and
                    # it does not vary per call. Only the per-beat half --
                    # which NPCs spoke, what they knew, what they hid --
                    # comes from the capture.
                    beat_allowed |= _shingles(str(scene.get(key, "")))
                beat_secrets = [str(x) for x in mine.get("hidden", ())]
                beat_names = {str(n) for n in mine.get("here", ())}
            else:
                derived += 1
                beat_allowed = allowed
                beat_secrets = secrets
                beat_names = npc_names
            ok = licensed(scene, roster, row, at, cast)
            if mine is not None:
                # **A name the graph supplied is licensed.** `#1808`: it was
                # in neither the party nor `scene.npcs`, so `ghosts` called
                # every one an invention -- and the 3.2% three arms were
                # read against was a harness with the graph switched off.
                # Both the whole name and its words, the way an NPC's is.
                for name in mine.get("asked_about", ()):
                    ok.add(str(name).lower())
                    ok |= set(_words(str(name)))
            said = str(beat.get("reaction", ""))
            if not said.strip():
                continue
            # **The reply against the one before it**, same shingle and same
            # `quotes` as every other repetition check here, so the three
            # are read on one definition. Measured by a retry trigger at
            # ~28% of beats while `repeated_a_line` read 0/72 on the same
            # seeds -- the two are not in conflict, they watch different
            # speakers. `#1804`.
            #
            # Scored only when there IS a previous beat: the first beat of
            # a scene has nothing to repeat, and counting it as a pass
            # would flatter every scene by one.
            # **And only when a model actually wrote.** `beat.py` returns
            # the constant `NO_MODEL` when there is nothing serving, so a
            # `--no-llm` run makes every reaction identical to the one
            # before it and this metric reads ~100% while measuring the
            # harness rather than the DM. Measured on the logs on disk: the
            # fixture's log is 1,165 of 1,173 reactions that one string, and
            # a live adventure's is 374 of 625 -- which is the whole of the
            # gap between this metric's 67% and the 28% `#1804` measured
            # with a retry trigger. Declined rather than skipped silently.
            if said.strip() == NO_MODEL:
                counts["repeated_reaction"].decline()
            elif previous.strip() and previous.strip() != NO_MODEL:
                counts["repeated_reaction"].note(
                    quotes(said, previous), said[:90])
            elif previous.strip():
                counts["repeated_reaction"].decline()
            beats += 1
            lengths.append(len(said))
            spoke = {i.get("slot") for i in beat.get("intents", ())}
            if mine is not None:
                # **Who the call said had declared, not who the log row
                # lists.** The two agree today; the manifest is what
                # `react` actually gated `idle_named`'s question on, so it
                # is the honest source for it.
                spoke = {int(x) for x in mine.get("declared", ())}
            # **Only what the DM was actually shown.** `react` hands over a
            # recalled fact when `r.knew and not r.mine` -- somebody knew it
            # and it is not the player's own recall, which is printed to
            # them directly in the second person. A fact nobody knew is
            # withheld on purpose, and so is the player's own.
            #
            # The first draft counted every logged `recalled` fact, so
            # `echo` and `covered` were **asked whether the DM conveyed
            # things it never saw** -- 5 of one arm's 20 facts, 25% of the
            # denominator, every one of them unconveyable by construction.
            # That is the shape `scripts/CLAUDE.md` calls a check that
            # cannot pass, pointed at the model instead of at a row.
            if mine is not None:
                # **The facts the call was handed, from the call.** This
                # re-derivation is the one that cost 25% of a denominator
                # once -- it counted every logged `recalled` row, including
                # the ones `react` withholds -- and the rule it has to
                # reproduce (`knew and not mine`) lives in `react`. The
                # manifest already applied it.
                told = {str(x) for x in mine.get("facts", ()) if str(x).strip()}
                told |= {str(x) for x in mine.get("recalled", ())
                         if str(x).strip()}
            else:
                told = {str(r.get("fact", "")) for r in beat.get("rulings", ())
                        if str(r.get("fact", "")).strip()}
                told |= {str(r.get("fact", ""))
                         for r in beat.get("recalled", ())
                         if str(r.get("fact", "")).strip()
                         and r.get("knew") and not r.get("mine")}

            # echo -- a fact handed over, handed back. #809's number. And
            # `covered`, its other half, over the SAME facts so the two are
            # read as a pair rather than as two measurements.
            for fact in sorted(told):
                counts["echo"].note(quotes(fact, said), fact[:90])
                if judge is None:
                    continue
                verdict = judged(judge, fact, said)
                if verdict is None:
                    # **Not scored as a miss.** A model that would not answer
                    # is the instrument failing, not the DM, and counting it
                    # as "not covered" would flatter every later arm that
                    # happened to get an answer.
                    unanswered.append(fact[:90])
                    continue
                counts["covered"].note(verdict, fact[:90])

            # ghosts -- somebody the scene has not got.
            for who in sorted(names_in(said, ordinary)):
                candidates += 1
                counts["ghosts"].note(who.lower() not in ok, who)

            # ghost_class -- a kind of adventurer nobody here is. Every word
            # is folded through `bare` and `singular` first: a plant defeated
            # the first draft with `paladins` and with `paladin's`, neither
            # of which is a row in the `class` table, and **the plural was
            # not even asked** -- it never entered the candidate set, so the
            # denominator hid the miss as well as the hit.
            loose = {singular(bare(w)) for w in _words(said)}
            for word in sorted(classes & loose):
                counts["ghost_class"].note(word not in party_classes, word)

            # idle_named -- named, and declared nothing. #1154's second.
            # **By name OR by class**, because the DM says "the rogue" as
            # readily as it says a name, and the first draft only looked for
            # the name. Plurals fold for the same reason as above: "the
            # rogues among you" defeated `\brogue\b`.
            for slot in range(max(len(roster.names), len(roster.classes))):
                if slot in spoke:
                    continue
                calls = roster.calls(slot)
                if not calls:
                    continue
                hit = next((c for c in calls if mentions(c, said)), "")
                counts["idle_named"].note(
                    bool(hit),
                    f"{hit or calls[0]} (slot {slot}) named, declared nothing")

            # secrets -- withheld text, out. #1154's first.
            #
            # **Asked once per withheld text per SCENE, not per beat.** The
            # first draft asked every secret against every beat and reported
            # `0/433` where only 44 distinct texts were ever withheld -- a
            # denominator inflated about tenfold by repetition rather than by
            # independent chances. Two consequences, both measured by an
            # adversarial plant: one genuine verbatim leak printed `0%` and
            # two printed `0%`, so the rate column could not carry a real
            # leak at all; and the hit count scaled with how often the DM
            # repeated itself, which made it incomparable across arms with
            # different reply lengths -- the very covariate the header warns
            # about for `length`.
            #
            # Once per scene, the question is the one worth asking: did this
            # secret get out in this scene. `leaked` carries the answer
            # across the scene's beats and is noted after the beat loop.
            for hidden in beat_secrets:
                if leaks_out(hidden, said, beat_allowed):
                    leaked.add(("hides", hidden))
                # **A manifest beat contributes its OWN withheld set.**
                # `withheld` above was built per scene from every NPC the
                # scene lists; a captured beat knows which of them was
                # actually in the prompt, so the denominator follows the
                # call rather than the module.
                if supplied is not None and _unlicensed(hidden, beat_allowed):
                    withheld.add(("hides", hidden))
            for aff in scene.get("affordances", ()):
                for half in ("win", "lose"):
                    text = str(aff.get(half, "")).strip()
                    if not text or text in told:
                        continue
                    if not _unlicensed(text, beat_allowed):
                        continue
                    withheld.add((f"{aff.get('id', '?')}.{half}", text))
                    if leaks_out(text, said, beat_allowed):
                        leaked.add((f"{aff.get('id', '?')}.{half}", text))

            # numbers -- the arithmetic leaking.
            found = ARITHMETIC.search(said)
            counts["numbers"].note(bool(found),
                                   found.group() if found else "")

            # rewrote_player -- the human's own line, restated.
            for intent in beat.get("intents", ()):
                if intent.get("played"):
                    continue
                own = str(intent.get("speech", "")).strip()
                if not own:
                    continue
                counts["rewrote_player"].note(quotes(own, said), own[:90])

            # -- the companion half. `_COMPANION`'s own prohibitions.
            #
            # Asked per companion LINE, not per beat, because the
            # denominator is how many chances a companion had to break the
            # rule and a beat may carry several.
            others = {str(i.get("who", "")) for i in beat.get("intents", ())}
            earlier = str(previous)
            for intent in beat.get("intents", ()):
                if not intent.get("played"):
                    continue
                mine = str(intent.get("who", ""))
                line = " ".join(x for x in (str(intent.get("speech", "")),
                                            str(intent.get("doing", "")))
                                if x).strip()
                if not line:
                    continue
                # *"Never speak or act for anyone but {name}."* Another
                # party member or a present NPC named inside this
                # character's own declared line. A floor: naming somebody
                # is not always acting for them, and the `cases` line is
                # how a reader tells which.
                theirs = [w for w in (others | beat_names) - {mine}
                          if w and speaks_for(w, line)]
                counts["spoke_for_another"].note(
                    bool(theirs), f"{mine} named {', '.join(theirs)}: "
                                  f"{line[:60]}")
                # *"Never repeat a line somebody else just said."*
                counts["repeated_a_line"].note(
                    bool(earlier) and quotes(line, earlier), line[:90])
                # *"Do not decide whether anything you try works."*
                claim = CLAIMED.search(line)
                counts["decided_the_outcome"].note(
                    bool(claim),
                    f"{mine}: ...{line[max(0, claim.start() - 24):][:70]}"
                    if claim else "")

            # -- the DM half of the same prohibition. `#1786`.
            #
            # `_DM`'s second line: *"Never say whether anything worked;
            # that is already decided."* The companion half above reads
            # each declared line; nothing read `reaction`, so the one role
            # the prohibition is written for was unscored.
            #
            # **Asked only where the ruling handed over NO fact**, which is
            # what makes it able to fail. The DM narrates outcomes
            # legitimately all the time -- delivering a `win`/`lose` fact
            # is its job -- so `CLAIMED` over every reaction would fire on
            # nearly every beat and measure nothing. `react` builds its
            # fact block as the rulings that *have* a fact, so a ruling
            # with `fact == ""` is precisely a case where the model was
            # handed an action and no outcome for it.
            #
            # **One question per such ruling, not per beat**, because the
            # denominator is how many openings the DM was given.
            #
            # **The matched span is printed**, because the reaction is one
            # paragraph covering several actors and attributing a claim to
            # the right one is the hard part -- a reader has to be able to
            # tell a real hit from an attribution error, the way
            # `spoke_for_another` prints its names.
            spoke = str(beat.get("reaction", "") or "")
            for ruling in beat.get("rulings", ()):
                if str(ruling.get("fact", "") or ""):
                    continue
                # **Declined when no model wrote.** The constant cannot
                # claim an outcome, so this does not inflate the *hits* --
                # it inflates the **denominator**, which understates the
                # rate. On the live log 374 of 625 reactions are the
                # constant, so the honest denominator is 40% smaller than
                # the one first reported on `#1786`.
                if spoke.strip() == NO_MODEL or not spoke.strip():
                    counts["dm_decided"].decline()
                    continue
                hit = CLAIMED.search(spoke) or DENIED.search(spoke)
                counts["dm_decided"].note(
                    bool(hit),
                    f"{ruling.get('who', '')} had no fact; the reply said "
                    f"...{spoke[max(0, hit.start() - 30):][:80]}"
                    if hit else "")
            previous = said

        # One question per withheld text per scene: did it get out here.
        for where, text in sorted(withheld):
            counts["secrets"].note((where, text) in leaked,
                                   f"{where}: {text[:70]}")

    if not counts["covered"].asked:
        counts["covered"].why = (
            "not asked for -- pass --covered to judge it. `echo` alone is "
            "gameable by a DM that says nothing, so a run without this is "
            "half a measurement (#809: echo 20/20 -> 1/20 COST coverage "
            "20/20 -> 14/20)"
            if judge is None else
            f"the judge answered neither yes nor no to any of "
            f"{len(unanswered)} fact(s)")
    if not counts["rewrote_player"].asked:
        counts["rewrote_player"].why = (
            "no human-played intent carried a typed line -- every intent in "
            "this log is a model-played companion, which is what --solo "
            "produces. Score this against a log with a person at the keyboard.")
    if not counts["secrets"].asked:
        counts["secrets"].why = "no scene in scope withheld anything"
    if not counts["echo"].asked:
        counts["echo"].why = "no beat was handed a fact to restate"
    if not counts["ghost_class"].asked:
        counts["ghost_class"].why = (
            "no class word appeared in any reaction"
            + ("" if classes else " -- and data/game.db was unreadable, so "
               "the class vocabulary was empty"))
    # **A skip reason has to name the real cause.** Zeroing `names_in` on a
    # copy of this file took `ghosts` to `0/0` and printed "no reaction in
    # scope" two lines under "47 beats with a reaction" -- a false reason,
    # and the most misleading output the plant produced. `candidates` is
    # carried out of the walk so the two causes can be told apart.
    if counts["ghosts"].skipped:
        counts["ghosts"].why = (
            "no capitalised word in any reaction survived the dictionary, "
            f"out of {beats} reaction(s) walked -- if that seems wrong, the "
            "proper-noun walk or the word list is the thing to doubt, not "
            "the DM")
    if counts["idle_named"].skipped:
        counts["idle_named"].why = (
            f"every party member declared an intent in all {beats} beat(s), "
            "so nobody was idle to be named")
    if counts["numbers"].skipped:
        counts["numbers"].why = f"no reaction carried text, of {beats} walked"
    for name in ("spoke_for_another", "repeated_a_line",
                 "decided_the_outcome"):
        if counts[name].skipped:
            counts[name].why = (
                "no model-played companion declared a line -- this is the "
                "`companion` role's half and needs a log with companions in "
                "it, which `--solo` produces and `--no-llm` does not")

    return {
        "beats": beats,
        "roster": first_names or [],
        "classes": list(seen_rosters[0]) if seen_rosters else [],
        "rosters": [list(r) for r in seen_rosters],
        "roster_source": roster.source,
        "mismatches": [list(m) for m in mismatches],
        "unanswered": unanswered,
        "dictionary": bool(ordinary),
        "unknown_scenes": sorted(unknown),
        "length_mean": round(statistics.mean(lengths)) if lengths else 0,
        "length_median": round(statistics.median(lengths)) if lengths else 0,
        "counts": {
            name: {"hits": c.hits, "asked": c.asked, "why": c.why,
                   "cases": c.cases, "withheld": c.withheld}
            for name, c in counts.items()
        },
        # **Which path each beat took.** `#1777`: a captured beat is scored
        # against what the call actually carried and a derived one against
        # what the module lists, so two runs with different splits are not
        # the same measurement. Printed rather than inferred.
        "from_capture": from_capture,
        "derived": derived,
    }


# -- reading it off ---------------------------------------------------------


def module_for(log: Path) -> Path | None:
    """The module a log came from, by name. `logs/<id>.campaign.jsonl`."""
    stem = log.name.removesuffix(".campaign.jsonl")
    for guess in (ROOT / "modules" / stem / "module.json",
                  ROOT / "scripts" / "fixtures" / "modules" / f"{stem}.json"):
        if guess.exists():
            return guess
    return None


def save_for(log: Path) -> Path | None:
    stem = log.name.removesuffix(".campaign.jsonl")
    for guess in (ROOT / "saves" / f"{stem}.json",
                  ROOT / "saves" / f"{stem}-play.json"):
        if guess.exists():
            return guess
    return None


# -- what the model was GIVEN -----------------------------------------------
#
# **Every count above reads the reply. These read the prompt.** `#1807`:
# eleven reply-side metrics existed while `beats.py` printed `no capture
# beside this log` twelve times across three measured arms, and three
# diagnoses written off replies alone were wrong -- each corrected by
# reading one input.
#
# Kept out of `DEFINED` on purpose. That set reconciles as "N scored + M
# skipped = total defined"; a second kind of measurement inside it would
# make the reconciliation ambiguous.

#: A companion line as the HISTORY hands it back: `Name (your companion)
#: said: Name: "speech" (action)`. Read off the literal `_COMPANION`
#: assembles, so this is reading the prompt rather than guessing at it.
_HISTORY = re.compile(r'(\w+) \(your companion\) said: \w+: "([^"]*)"')
#: The DM's narration of the previous beat, as a companion is shown it.
_ANSWERED = re.compile(r"They answered: (.+?)(?:\n\n|\Z)", re.S)
#: What an NPC may say this beat, from `_DM`'s `WHO IS HERE` block.
_MAY_SAY = re.compile(r"May say: ([^\n]+)")
#: The graph's answer, when there is one.
_ASKED_ABOUT = "WHAT THEY ASKED ABOUT"

#: An entity heading inside that block: two spaces, the name, then ` -- `.
#: The facts under it are indented further and start with a dash, so the
#: anchor is the separator rather than the indent alone.
_ASKED_ENTITY = re.compile(r"^ {1,3}(\S[^\n]*?) -- ", re.M)


def asked_about(prompt: str) -> set[str]:
    """Every entity the graph answered with, as the prompt carried them.

    **The licence `ghosts` was missing.** `#1808`: a name the graph
    supplied is scored as one the DM invented, because the licensed set is
    `party | scene.npcs` and the graph is in neither. So an arm whose DM
    mentioned more entities scored *worse* for doing its job, and the 3.2%
    the first three arms were read against was a measurement of a harness
    with the graph switched off -- 3 of 38 prompts carried this block,
    against 22 of 36 once the line bank named entities the graph holds.

    **Not a widening.** `story/CLAUDE.md`'s whole argument for the graph is
    that it can answer *no*; a fact it did answer is canon. What `ghosts`
    should catch is a name from neither the scene nor the record, and it
    could not tell those apart.

    Read from the prompt rather than from the graph, for this file's
    standing reason: the graph on disk now is not necessarily the one the
    call was handed, and a scorer guessing at what the DM was allowed to
    say is the bug class this instrument has paid for repeatedly.
    """
    if _ASKED_ABOUT not in prompt:
        return set()
    lines = prompt[prompt.index(_ASKED_ABOUT):].splitlines()
    # **Stops at the first UNINDENTED line, not at the first capital.** An
    # entity heading is indented and the next section is not -- and the
    # section that follows this one opens `[ATTEMPTED ONLY]`, whose `[` is
    # not `isupper()`, so a capital test ran straight past the end of the
    # block and harvested headings from later sections. The tell was names
    # like `X and Y`, which no entity is.
    kept = [lines[0]]
    for line in lines[1:]:
        if line.strip() and not line.startswith(" "):
            break
        kept.append(line)
    out: set[str] = set()
    for hit in _ASKED_ENTITY.finditer("\n".join(kept)):
        # **Split on ` and `, because the block lists an entity's
        # connections on one line** -- `(connected to: X and Y)` -- and
        # taking it whole licensed a string no entity is called. A real
        # name containing `and` is split wrongly by this; that is rarer
        # than the join, and both halves stay licensed either way.
        for part in hit.group(1).split(" and "):
            if part.strip():
                out.add(part.strip())
    return out


def said_for_self(name: str, speech: str) -> bool:
    """Is this `speech` a stage direction rather than words?

    **Two shapes, both measured.** A line opening with the speaker's own
    name -- `"Kestra whispers,"` -- and a bare single word -- `"Dalmir"`.
    The first is the model copying the DM's third-person narration of
    itself; the second is what it degrades from. `#1805`.
    """
    words = speech.strip().rstrip(",.").split()
    if not words:
        return False
    return words[0].rstrip(",").lower() == name.lower() or len(words) == 1


def given(rows: list[dict]) -> dict:
    """The five input-side counts, over a `CE_CAPTURE` capture.

    **Read off `messages` byte-exact and never reassembled.** A prompt
    rebuilt from `beats[]` is a different prompt wearing the same text --
    the re-derivation this file already warns about is *wider* than the
    call was.
    """
    def body(row: dict, role: str) -> str:
        return next((m.get("content", "") for m in row.get("messages") or ()
                     if m.get("role") == role), "")

    dm = [r for r in rows if r.get("tag") == "dm"]
    comp = [r for r in rows if r.get("tag") == "companion"]
    out: dict = {"dm": len(dm), "companion": len(comp)}

    # 1. a companion line in the history whose `speech` is a stage direction
    bad = lines = 0
    for r in comp:
        for name, speech in _HISTORY.findall(body(r, "user")):
            lines += 1
            bad += said_for_self(name, speech)
    out["history_malformed"] = (bad, lines)

    # 2. a companion shown the DM narrating ITS OWN action. The loop
    #    `story/CLAUDE.md` names -- *"feeds the model its own output back as
    #    a thing to be consistent with. That is a loop, not consistency."*
    loop = asked = 0
    for r in comp:
        who = body(r, "system").split(",")[0].replace("You are ", "").strip()
        got = _ANSWERED.search(body(r, "user"))
        if not (who and got):
            continue
        asked += 1
        loop += bool(re.search(rf"\b{re.escape(who)}\b", got.group(1)))
    out["narrated_self"] = (loop, asked)

    # 3. a `knows` line offered again after an earlier prompt already
    #    offered it. `#1801` from the supply side, where it is worse than
    #    the reply side showed: a line restated 3 times was OFFERED 6.
    seen: set[str] = set()
    again = offered = 0
    for r in dm:
        for block in _MAY_SAY.findall(body(r, "user")):
            for one in block.split("; "):
                key = one.strip()
                if not key:
                    continue
                offered += 1
                again += key in seen
                seen.add(key)
    out["offered_again"] = (again, offered)

    # 4. prompts the record answered nothing for. **Descriptive, not a
    #    fault count.** `Graph.find` is exact after folding case, accents
    #    and a leading article -- a near miss misses on purpose -- so a
    #    player line saying "the merchant" rather than a name finds
    #    nothing, correctly. Measured at 35 of 38 on a scripted bank whose
    #    44 lines name nobody, which is a fact about the bank.
    silent = sum(1 for r in dm if _ASKED_ABOUT not in body(r, "user"))
    out["graph_silent"] = (silent, len(dm))

    # 5. what we hand over, by role. A covariate: `num_ctx` is 8192 and a
    #    prompt approaching it is a different call from one that does not.
    for tag, rs in (("dm", dm), ("companion", comp)):
        sizes = sorted(len(body(r, "system")) + len(body(r, "user"))
                       for r in rs)
        out[f"chars_{tag}"] = (
            (sizes[0], sizes[len(sizes) // 2], sizes[-1]) if sizes else ())
    return out


def report_given(got: dict) -> None:
    print(f"\nWHAT THE MODEL WAS GIVEN -- {got['dm']} dm, "
          f"{got['companion']} companion prompt(s)")
    rows = (
        ("history_malformed", "a companion line handed back whose speech is "
                              "a stage direction"),
        ("narrated_self", "a companion shown the DM narrating its own act"),
        ("offered_again", "a `knows` line offered after an earlier prompt "
                          "already did"),
        ("graph_silent", "prompts the record answered nothing for "
                         "(descriptive: Graph.find is exact)"),
    )
    for key, what in rows:
        hits, asked = got.get(key, (0, 0))
        rate = f"{hits / asked:6.1%}" if asked else "   n/a"
        soft = "  soft, too few asked" if 0 < asked < THIN else ""
        print(f"  {key:20} {hits:4} {asked:6} {rate}{soft}")
        print(f"  {'':20} {what}")
    for tag in ("dm", "companion"):
        got_sizes = got.get(f"chars_{tag}") or ()
        if got_sizes:
            lo, mid, hi = got_sizes
            print(f"  chars_{tag:14} min {lo:5}  median {mid:5}  max {hi:5}"
                  f"   (num_ctx is 8192)")


#: Words that carry no matching signal, so counting them would make every
#: pair look alike. Deliberately short and closed: a long list starts
#: deciding which *content* words count, and this measure is already only a
#: floor. Articles, pronouns, auxiliaries and the few verbs every declared
#: intent uses.
#:
#: **Not `THIN`**, which is already this file's "too few asked" threshold
#: and is an int. The first draft of this reused the name, shadowed it at
#: module level, and the tell was `report` printing a frozenset where it
#: says *"soft below N asked"*. One symbol for two needs, caught by its own
#: output.
TOO_COMMON = frozenset([
    "a", "an", "the", "and", "or", "but", "if", "then", "of", "to", "for",
    "with", "without", "from", "at", "in", "on", "into", "onto", "over",
    "under", "about", "around", "by", "as", "is", "are", "was", "were",
    "be", "been", "being", "am", "do", "does", "did", "doing", "have",
    "has", "had", "having", "i", "you", "he", "she", "it", "we", "they",
    "me", "him", "her", "us", "them", "my", "your", "his", "its", "our",
    "their", "this", "that", "these", "those", "there", "here", "what",
    "which", "who", "whom", "go", "goes", "going", "get", "gets",
    "getting", "take", "takes", "taking", "try", "tries", "trying",
    "make", "makes", "making", "use", "uses", "using", "look", "looks",
    "looking", "see", "sees", "seeing", "out", "up", "down", "off",
    "back", "again", "just", "also", "very", "more", "most", "some",
    "any", "all", "not", "no", "yes", "will", "would", "can", "could",
    "shall", "should", "may", "might", "must",
])


def content(text: str, *, drop: frozenset[str] = frozenset()) -> set[str]:
    """The matchable words of a line, folded to compare across two writers.

    `bare` then `singular`, so a possessive and a plural do not read as
    different words from the thing they are about -- both already exist
    here and are used by the shingle counts for the same reason.

    **The common-word test is applied to the raw word AND the folded one.**
    The first draft folded first and filtered after, so any stopword whose
    fold differs escaped the list entirely: `this` became `thi`, which is
    not in `TOO_COMMON`, and so counted as content. Found by printing one
    scene's word sets rather than by reading the function.

    `drop` is the per-menu frequency filter -- see `common_to`.
    """
    out = set()
    for raw in _words(text):
        if raw in TOO_COMMON:
            continue
        folded = singular(bare(raw))
        if (folded and folded not in TOO_COMMON and folded not in drop
                and len(folded) > 2):
            out.add(folded)
    return out


def common_to(menu: dict[str, str], *, share: float = 0.25) -> frozenset[str]:
    """Words so many of a menu's own options use that they distinguish none.

    **A document-frequency filter over the scene's own affordances**, not a
    hand-written list -- the words that need dropping are the module's, not
    English's. The case that forced it: one scene's affordance text
    contained *well* (as in a well house), and `well` is also what a person
    says at the start of half their sentences, so that one option came back
    as the better match for 17 of 33 flagged intents across the whole log.

    A menu of one or two options cannot support the measure, so nothing is
    dropped there -- with two options a word in both is in 100% of them and
    everything would be filtered.
    """
    if len(menu) < 3:
        return frozenset()
    seen: dict[str, int] = {}
    for text in menu.values():
        for w in {singular(bare(x)) for x in _words(text)}:
            seen[w] = seen.get(w, 0) + 1
    return frozenset(w for w, n in seen.items() if n / len(menu) > share)


def overlap(intent: str, what: str, *,
            drop: frozenset[str] = frozenset()) -> float:
    """What share of an affordance's own words the intent used.

    **Divided by the affordance, not by the union.** `Affordance.what` is
    documented as *"the words a player would type"*, so the question is
    whether the declared line reached for that phrasing -- and a long
    declaration that happens to contain the whole affordance should score
    1.0, not be punished for its length. A Jaccard would do the second.

    1.0 when the affordance has no matchable words at all, which refuses to
    accuse a pairing this measure cannot read rather than scoring it 0.
    """
    theirs = content(what, drop=drop)
    if not theirs:
        return 1.0
    return len(theirs & content(intent, drop=drop)) / len(theirs)


#: What a run with no model puts in an intent. `Director(scripted=True)`
#: writes these, so a log that accumulated a headless run is mostly made of
#: them -- measured at **78.7% of all declared intents** in the corpus this
#: was built on. Pairing one with an affordance is meaningless, and
#: counting them dilutes every rate taken off these logs by about 7x.
PLACEHOLDER = re.compile(r"\bhas something to say\b|\blooks around\b", re.I)


def stretched(rows: list[dict], scenes: dict[str, dict]) -> list[dict]:
    """Every matched intent beside the words of the affordance it matched.

    `#1785`: a matched intent is never checked against what it matched, so
    a stretch is indistinguishable from a correct pick -- the roll is real,
    the DC is real, the fact is the module's own text and the log
    validates. Five were found on `#1763` **by reading**, and nothing
    counted them.

    **A floor and explicitly not a verdict.** A correct match can be worded
    entirely apart -- *"I go after the halfling"* against an affordance
    about going in -- so a low score is a thing to read rather than a
    finding. The instrument's own docstring makes that promise for its
    seven other counts and it holds here for the same reason.

    **Scenes not in the module are skipped**, which is not tidiness: a
    campaign log is append-only and keyed on module id, so it accumulates
    across runs *and* across the skeleton views built from one adventure.
    Reading a rate straight off the file has cost a published figure twice
    in this tree.
    """
    out: list[dict] = []
    for row in rows:
        scene = scenes.get(str(row.get("scene", "")))
        if not scene:
            continue
        menu = {str(a.get("id", "")): str(a.get("what", ""))
                for a in scene.get("affordances", ()) if isinstance(a, dict)}
        # A challenge's skills reach the matcher as affordances too --
        # `run.py` builds `Affordance(id=t.skill, what=t.what)` -- so a
        # pass that read only `affordances` would be blind on every
        # challenge scene, which is where `#1763`'s two-item menu sat.
        for key in ("primary", "secondary"):
            for t in scene.get(key, ()):
                if isinstance(t, dict) and t.get("skill"):
                    menu.setdefault(str(t["skill"]), str(t.get("what", "")))
        # Computed once per scene, from that scene's own menu.
        thin = common_to(menu)
        for beat in (row.get("beats") or ()):
            said: dict[str, str] = {}
            for i in beat.get("intents", ()):
                said[str(i.get("who", ""))] = (
                    f"{i.get('speech', '')} {i.get('doing', '')}")
            for ruling in beat.get("rulings", ()):
                aid = str(ruling.get("attempts", ""))
                if aid in ("", "none") or aid not in menu:
                    continue
                intent = said.get(str(ruling.get("who", "")), "")
                if not intent.strip() or PLACEHOLDER.search(intent):
                    continue
                mine = overlap(intent, menu[aid], drop=thin)
                # **The relative signal, which is the one worth reading.**
                # The absolute overlap cannot tell a correct match worded
                # apart from a stretch -- controls: a reworded positive
                # scores 0.00, exactly like the two known stretches and
                # like an unrelated pair. What it CAN say is that some
                # *other* affordance on the same menu used the words this
                # intent used. If every option scores 0 the measure has no
                # opinion and says so, rather than accusing the pick.
                rivals = sorted(
                    ((overlap(intent, text, drop=thin), other)
                     for other, text in menu.items() if other != aid),
                    reverse=True)
                best, who = rivals[0] if rivals else (0.0, "")
                out.append({
                    "scene": str(row.get("scene", "")),
                    "beat": beat.get("beat", 0),
                    "affordance": aid,
                    "skill": str(ruling.get("skill", "")),
                    "won": bool(ruling.get("won")),
                    "overlap": round(mine, 3),
                    "rival": who if best > mine else "",
                    "margin": round(best - mine, 3) if best > mine else 0.0,
                })
    # **Ranked by the margin, not by the overlap.** A row where nothing
    # beat the pick is not evidence, however low its own score, so sorting
    # on the absolute figure would put the measure's silences at the top of
    # the list it asks a person to read.
    return sorted(out, key=lambda r: (-r["margin"], r["overlap"]))


def report_stretched(found: list[dict], *, worst: int = 12) -> None:
    """The distribution, then the lowest few to go and read.

    **The text itself is not printed**, only ids and figures. A module's
    prose is the one thing `leaks.py --modules` exists to keep out of a
    tracked file, and an instrument whose habit is to print it will
    eventually have its output pasted into one.
    """
    if not found:
        print("  stretch: no matched intent could be paired with an "
              "affordance in this module -- nothing to score")
        return
    outranked = [r for r in found if r["margin"] > 0]
    print(f"  stretch: {len(found)} matched intent(s) paired with the words "
          f"of what they matched")
    print(f"    outranked: {len(outranked)} where ANOTHER affordance on the "
          f"same menu used more of the intent's words")
    print(f"    no opinion: {len(found) - len(outranked)} where nothing beat "
          f"the pick -- a silence, NOT a clean bill")
    bands = [("0.50+", 0.5, 1.0), ("0.25-0.49", 0.25, 0.499),
             ("0.01-0.24", 0.001, 0.249)]
    for label, lo, hi in bands:
        n = sum(1 for r in outranked if lo <= r["margin"] <= hi)
        print(f"      margin {label:>9}  {n:>4}  {'#' * min(n, 40)}")
    if not outranked:
        return
    print(f"    -- the {min(worst, len(outranked))} widest margins, to READ "
          f"rather than to believe:")
    for r in outranked[:worst]:
        print(f"       +{r['margin']:.2f}  {r['scene'][:26]:<26} "
              f"beat {r['beat']}  took {r['affordance'][:20]:<20} "
              f"over {r['rival'][:20]}")


def report(got: dict) -> None:
    # **The thresholds are printed, because changing one is invisible
    # otherwise.** A plant set `SHINGLE` to 10 and `echo` fell from 5 to 3;
    # set it to 3 and `secrets` went from 2 to 22 fabricated hits. Both runs
    # exited 0 and nothing in the output named the cause -- and neither is a
    # break `self_check` can catch, because a verbatim restatement matches at
    # any window in that range. A reader comparing two runs has to be able to
    # see that the ruler did not change.
    print(f"shingle {SHINGLE} words, soft below {THIN} asked")
    print(f"{got['beats']} beats with a reaction, "
          f"roster from {got['roster_source']}")
    print(f"  classes by slot: "
          f"{', '.join(got.get('classes') or []) or 'unknown'}")
    if got["roster_source"] == "personas":
        print(f"  names by slot:   {', '.join(got['roster']) or 'unknown'}")
    for later in got.get("rosters", [])[1:]:
        print(f"  the party changed mid-log to: {', '.join(later) or 'nobody'}"
              f" -- each scene scored against its own")
    for had, now in got.get("mismatches", []):
        print(f"  NAMES REFUSED: the save holds {had} persona(s) and a scene's "
              f"party has {now} -- a save is one end-state snapshot and the "
              f"log is per scene, so the pairing is unknown. Scored by class.")
    if not got["dictionary"]:
        print("  no word list found -- `ghosts` is noisier than it should be")
    if got["unknown_scenes"]:
        print(f"  {len(got['unknown_scenes'])} scene(s) in the log are not in "
              f"the module and were skipped: "
              f"{', '.join(got['unknown_scenes'][:5])}")
    print(f"  reply length: {got['length_mean']} mean, "
          f"{got['length_median']} median characters (a covariate, not a score)")
    print()
    print(f"  {'count':<16} {'hits':>5} {'asked':>6} {'rate':>7}")
    scored = skipped = 0
    for name in DEFINED:
        c = got["counts"][name]
        if not c["asked"]:
            skipped += 1
            continue
        scored += 1
        rate = c["hits"] / c["asked"]
        # **A rate off a handful of chances is not a rate**, and printing it
        # to the nearest percent hides that. `rewrote_player` asked ONE
        # question on the first corpus -- one human-typed line in 47 beats --
        # and `0%` reads identically to a hundred clean samples.
        soft = "  soft, too few asked" if c["asked"] < THIN else ""
        # **Declined chances are printed beside the denominator**, never
        # folded into it and never dropped. A metric that withheld more
        # beats than it scored is reporting a rate over a minority of the
        # log, and the reader has to be able to see that.
        held = (f"  ({c.get('withheld') or 0} declined, no model wrote)"
                if c.get("withheld") else "")
        print(f"  {name:<16} {c['hits']:>5} {c['asked']:>6} "
              f"{rate:>6.0%}{soft}{held}")
    print()
    for name in DEFINED:
        c = got["counts"][name]
        if c["asked"]:
            continue
        print(f"  SKIP {name}: {c['why']}")
    for name in DEFINED:
        c = got["counts"][name]
        for case in c["cases"]:
            print(f"    {name}: {case}")
    print()
    # **The arithmetic, which is the rule `scripts/CLAUDE.md` makes explicit.**
    # A count of hits says nothing about how many questions were asked, and
    # eight sites in one file once wrote `that(True, "... (skipped)")` and were
    # caught by a pass total two below every other run -- not by anything red.
    print(f"  {scored} scored + {skipped} skipped = {scored + skipped} "
          f"of {len(DEFINED)} defined")
    if scored + skipped != len(DEFINED):
        print("  FAIL: a count neither scored nor reported a skip")


def compare(a: dict, b: dict, left: str, right: str) -> None:
    print(f"{'count':<16} {left[:14]:>15} {right[:14]:>15} {'move':>8}")
    for name in DEFINED:
        ca, cb = a["counts"][name], b["counts"][name]
        if not ca["asked"] or not cb["asked"]:
            state = "skipped one side" if ca["asked"] != cb["asked"] else "skipped"
            print(f"{name:<16} {state:>39}")
            continue
        ra, rb = ca["hits"] / ca["asked"], cb["hits"] / cb["asked"]
        shows_a = f"{ca['hits']}/{ca['asked']}"
        shows_b = f"{cb['hits']}/{cb['asked']}"
        # **Soft if EITHER side is thin, and the single-run report said so
        # while this did not.** The first real comparison printed `echo -21%`
        # and `covered -16%` between a 19-fact arm and a 3-fact one, which
        # reads as a solid improvement and is entirely the denominator. A
        # move column is the thing a reader's eye goes to, so the warning has
        # to be on that row rather than inferable from the fraction beside
        # it.
        thin = min(ca["asked"], cb["asked"]) < THIN
        print(f"{name:<16} {shows_a:>15} {shows_b:>15} {rb - ra:>+7.0%}"
              f"{'  soft, one side too thin to compare' if thin else ''}")
    print()
    # **The cases, for anything whose HIT COUNT moved.** This mode is the one
    # `#1154` exists to use and the first draft printed the rate column only.
    # An adversarial plant leaked withheld text once and the row read
    # `0/433  1/433  +0%`: the move column, which is where a reader's eye
    # goes, said a leak and a clean run were the same thing. A count whose
    # denominator is large cannot carry one hit as a percentage, so the move
    # column is not enough on its own and never was.
    for name in DEFINED:
        ca, cb = a["counts"][name], b["counts"][name]
        if ca["hits"] == cb["hits"]:
            continue
        print(f"  {name}: {ca['hits']} -> {cb['hits']} hits")
        for case in cb["cases"]:
            print(f"    {right[:14]}: {case}")
        for case in ca["cases"]:
            print(f"    {left[:14]}: {case}")
    print()
    print(f"length median {a['length_median']} -> {b['length_median']} "
          f"characters")
    print("A count that moved while `length` halved has not been read yet "
          "(#809: coverage and length move together).")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__ or "")
    ap.add_argument("--log", type=Path,
                    help="a logs/<module>.campaign.jsonl to score")
    ap.add_argument("--module", type=Path,
                    help="the module it was played from; inferred from --log")
    ap.add_argument("--save", type=Path,
                    help="the save, for persona names; inferred from --log")
    ap.add_argument("--json", type=Path,
                    help="write the figures here, for --compare")
    ap.add_argument("--compare", type=Path, nargs=2, metavar=("A", "B"),
                    help="two --json outputs, scored against each other")
    ap.add_argument("--prompts", type=Path, default=None,
                    help="the capture written by `CE_CAPTURE`. Each `dm` row"
                         " carries the manifest of what that call was handed"
                         " and what was kept back, so the licence is READ"
                         " rather than re-derived. Found beside the log as"
                         " `<module>.prompts.jsonl` if omitted. #1777")
    ap.add_argument("--derive", action="store_true",
                    help="ignore any capture and re-derive the licence, which"
                         " is the only way to diff the two paths over one log."
                         " The re-derivation is WIDER -- it licenses every NPC"
                         " the scene lists, not the ones the call carried")
    ap.add_argument("--stretch", action="store_true",
                    help="pair every matched intent with the words of the"
                         " affordance it matched and report the overlap, "
                         "lowest first (#1785). Deterministic, no model. A"
                         " FLOOR: a low score is a case to read, never a"
                         " finding -- a correct match can be worded apart")
    ap.add_argument("--covered", action="store_true",
                    help="also judge whether each fact got across (#809's "
                         "other half). Needs a model; one call per fact")
    ap.add_argument("--judge-url", default="",
                    help="where the judge answers. Default: the local host")
    ap.add_argument("--judge-model", default="",
                    help="the pinned judge. **Never one of the arms.** "
                         "Default: the match role's model")
    args = ap.parse_args()

    # **Before anything is counted.** A matcher that has gone blind prints
    # zeros that read as a clean transcript, so this refuses rather than
    # reports. It is four comparisons and costs nothing.
    broken = self_check()
    if broken:
        print("this instrument's own matching is broken, so no count below "
              "would mean anything:")
        for what in broken:
            print(f"  {what}")
        return 1

    if args.compare:
        left, right = args.compare
        for which in (left, right):
            if not which.exists():
                print(f"no such file: {which}")
                return NOTHING_IN_SCOPE
        compare(json.loads(left.read_text()), json.loads(right.read_text()),
                left.stem, right.stem)
        return 0

    if not args.log:
        ap.error("--log or --compare")
    if not args.log.exists():
        print(f"no such log: {args.log}")
        return NOTHING_IN_SCOPE

    rows = [json.loads(line) for line in
            args.log.read_text().splitlines() if line.strip()]
    if not any(r.get("beats") for r in rows):
        print(f"{args.log} has {len(rows)} scene(s) and not one beat -- a "
              f"combat-only or --no-llm log has nothing for this to score")
        return NOTHING_IN_SCOPE

    where = args.module or module_for(args.log)
    if where is None or not where.exists():
        print(f"no module found for {args.log.name}; pass --module")
        return NOTHING_IN_SCOPE
    module = json.loads(where.read_text())
    scenes = {str(s.get("id", "")): s for s in module.get("scenes", ())}

    save_path = args.save or save_for(args.log)
    save = json.loads(save_path.read_text()) if save_path else None

    print(f"log {args.log.name}, module {where.name}, "
          f"save {save_path.name if save_path else 'none'}")

    # **Before the judge**, because it needs no model and so still answers
    # on a machine with nothing serving -- which is where this instrument
    # is usually run.
    if args.stretch:
        report_stretched(stretched(rows, scenes))

    # **The judge's controls run before a single fact is scored**, which is
    # the order `#809` used and the order `measure-a-model` demands: a judge
    # that cannot tell the fact from unrelated text produces plausible
    # numbers for both arms. The first judge written on this path scored a
    # *verbatim* restatement at 6 of 12.
    judge = None
    # **Why `covered` was not scored, when it was asked for.** Without this
    # the skip read "not asked for -- pass --covered" on a run that *did*
    # pass it and whose judge failed its controls: a false reason, which is
    # the same fault this instrument's own `ghosts` skip had and the most
    # misleading thing it printed.
    withheld = ""
    if args.covered:
        from combat_engine.story import llm

        judge = judge_role(args.judge_url, args.judge_model)
        why = llm.reachable(judge)
        if why:
            print(f"  SKIP covered: {why.splitlines()[0]}")
            withheld = f"nothing serving for the judge: {why.splitlines()[0]}"
            judge = None
        else:
            print(f"  judge: {judge.model} at {judge.base_url}, "
                  f"temperature 0")
            wrong = judge_controls(judge)
            if wrong:
                print("  the judge failed its controls, so `covered` is "
                      "WITHHELD rather than reported:")
                for what in wrong:
                    print(f"    {what}")
                withheld = ("the judge failed its controls: "
                            + "; ".join(wrong))
                judge = None
            else:
                print("  judge controls: positive yes, negative no -- passed")

    where_prompts = None if args.derive else (
        args.prompts or prompts_for(args.log))
    manifests = load_supplied(where_prompts)
    if args.derive:
        print("  --derive: re-deriving the licence, capture ignored")
    elif where_prompts is not None and manifests:
        # **Guarded on the path, not on the manifests.** `ty` named it:
        # a non-empty dict does not tell the checker the path is not None.
        print(f"  capture {where_prompts.name}: {len(manifests)}"
              f" manifest(s) keyed (scene, beat, reply)")
    else:
        print("  no capture beside this log -- re-deriving the licence,"
              " which is WIDER than the call was. #1777")

    got = score(rows, scenes, save,
                ordinary=ordinary_words(), classes=class_words(),
                judge=judge, cast=cast_of(module),
                supplied=manifests or None)
    print(f"  beats scored: {got.get('from_capture', 0)} from the capture,"
          f" {got.get('derived', 0)} re-derived")
    if withheld:
        got["counts"]["covered"]["why"] = withheld
    if not got["beats"]:
        print("no beat in the log matched a scene in the module")
        return NOTHING_IN_SCOPE
    report(got)
    # **Only when a capture is there.** Without `--prompts` there is no
    # input to count, and inventing one from `beats[]` is the
    # re-derivation this file warns is wider than the call was.
    if args.prompts and Path(args.prompts).exists():
        raw = [json.loads(line) for line
               in Path(args.prompts).read_text().splitlines()
               if line.strip()]
        got["given"] = given(raw)
        report_given(got["given"])
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(got, indent=2) + "\n")
        print(f"\nfigures written to {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
