"""Taking the prose out.

Game systems cannot be trademarked; the words they are printed in can. So
the engine holds mechanics and ids, and the names live only in a
localisation file built from whoever's copy of the compendium.

This module is the seam. Everything an authoring agent is shown passes
through it, and it does two jobs:

* **drop the flavour.** A power's page has a name in its `<h1>` and a line
  of italics under it. Both go. What is left is the lines that carry a
  mechanical label, which is exactly what needs coding.
* **scrub self-reference.** A stat block names itself in its own rules --
  "the target contracts <its own name>" -- and a power's name turns up
  inside its own Effect line often enough to matter. Those become the row's
  id, so the spec reads "contracts m145 x5_23" and the author learns nothing
  they should not have.

  **Both illustrations named the disease in the clear until 2026-10-12**, as
  did `scripts/spec.py`'s. The two files whose whole job is removing names
  each carried one, in the sentence explaining the removal, and `leaks.py`
  saw neither: two ordinary words, #494's blind spot. Illustrate with a ref.
"""

from __future__ import annotations

import contextlib
import re
from functools import cache, lru_cache
from pathlib import Path

from .html import labelled, paragraphs, text

#: Paragraph labels that carry mechanics. Anything else in a `flavor`
#: paragraph is prose and is dropped.
#: Labels that are publication furniture rather than rules.
_FOOTERS = ("published in", "update", "updated", "errata")

MECHANICAL = {
    "requirement", "prerequisite", "trigger", "target", "targets", "attack",
    "hit", "miss", "effect", "special", "sustain", "aftereffect",
    "secondary target", "secondary attack", "primary target", "primary attack",
    "tertiary target", "tertiary attack", "first failed saving throw",
    "second failed saving throw", "failed saving throw", "level", "increase",
    "attack technique", "hit or miss", "opportunity attack",
}  # fmt: skip


#: The rules' own label grammar, for the families that are generative.
#:
#: `MECHANICAL` above is a flat set and these three families are not: the books
#: write `Sustain Minor`, `Sustain Standard`, `Sustain Free`, `Sustain Move`;
#: `First`/`Second`/`Third`/`Sixth Failed Saving Throw` and the same ordinals
#: against `Check`; and the three action types as bare labels. Enumerating every
#: combination is a list that grows every time a book invents an ordinal, and a
#: label this misses gets treated as a **name** -- so the cost of missing one is
#: a rules label scrubbed into a ref, where an author can no longer read it.
_LABEL_FAMILIES = (
    r"sustain\s+(?:standard|minor|move|free|immediate)",
    r"(?:first|second|third|fourth|fifth|sixth|seventh|each|every|any)\s+"
    r"(?:failed\s+)?(?:saving\s+throw|check|save)",
    r"(?:standard|minor|move|free|immediate|opportunity)\s+action",
    r"(?:successful|failed)\s+(?:saving\s+throw|check|save)",
)


def mechanical_label(label: str) -> bool:
    """Is this clause label a rules label rather than a printed name?

    The question matters because of what the two answers do: a rules label is
    left alone for an author to read, and a name is swapped for a ref. Get it
    wrong in one direction and a printed name reaches somebody who must not see
    one; wrong in the other and `Sustain Minor` becomes an id.

    **An allow-list, for the reason `_slot`'s is one.** Writing down the names
    this must refuse would itself be the leak, so what is written down is the
    mechanics -- the flat set, the three generative families above, and the
    engine's own vocabulary off the enums.

    A label every one of whose words the engine already names is mechanics too:
    that is what catches `Insubstantial` and `Regeneration 5`, which restate a
    rules term rather than naming a power. Digits are neutral, so the `5` does
    not make the phrase a name.
    """
    low = " ".join(label.strip().rstrip(":").lower().split())
    if not low:
        return True
    if low in MECHANICAL:
        return True
    if any(re.fullmatch(pattern, low) for pattern in _LABEL_FAMILIES):
        return True
    words = [w for w in re.findall(r"[a-z]+", low) if w]
    engine = _MECHANICAL_WORDS()
    return bool(words) and all(w in engine or w in STOPWORDS for w in words)


#: Rules terms that are also, unhelpfully, printed names. A monster ability
#: called "Combat Advantage" must not turn the words *combat advantage* into
#: an id wherever they appear -- the sentence "against any target it has
#: combat advantage against" becomes unreadable, and the term is mechanics
#: rather than prose, so it was never at risk. `scripts/leaks.py` reads this
#: same set, so the two halves cannot drift apart.
RULES_TERMS = {
    "combat advantage", "second wind", "healing surge", "opportunity attack",
    "saving throw", "basic attack", "melee basic attack", "ranged basic attack",
    "difficult terrain", "line of effect", "line of sight", "action point",
    "temporary hit points", "hit points", "bloodied", "resistance",
    "vulnerability", "short rest", "extended rest", "death save", "aura",
    "zone", "burst", "blast", "reach", "cover", "concealment", "flanking",
    "mark", "shift", "charge", "grab", "escape", "stand", "initiative",
    "target", "trigger", "effect", "attack", "damage", "heal", "push",
    "pull", "slide", "teleport", "prone", "move", "turn", "split", "level",
    "speed", "range", "hit", "miss", "special", "requirement", "sustain",
    # A weapon category of the rules, and one monster's ability is called it.
    # Six cards said `x_m6475a0` where they meant the category. #1239.
    "improvised weapon", "improvised weapons",
    # Equipment. A sword is a sword; several monsters have an ability named
    # after the one they are holding, which does not make the word theirs.
    "short sword", "shortsword", "long sword", "longsword", "greatsword",
    "bastard sword", "scimitar", "rapier", "dagger", "mace", "club",
    "greatclub", "quarterstaff", "staff", "spear", "longspear", "javelin",
    "halberd", "glaive", "battleaxe", "handaxe", "greataxe", "warhammer",
    "maul", "flail", "pick", "sickle", "longbow", "shortbow", "crossbow",
    "hand crossbow", "sling", "shuriken", "dart", "net", "whip", "trident",
    "morningstar", "falchion", "waraxe", "khopesh", "katar", "garrote",
    "holy symbol", "orb", "rod", "wand", "tome", "totem",
    "leather armor", "hide armor", "chainmail", "scale armor", "plate armor",
    "light shield", "heavy shield", "bow", "sword", "axe",
    # **A class mechanic several classes print a heading for.** Five classes
    # grant channel divinity and each labels its own group of them, so the
    # phrase is this game's vocabulary and not one class's property: it is
    # written 69 times across 36 tracked files, and `content/feats/general_j`
    # holds a table of four *different* classes' versions of it.
    #
    # Listed when #584 imported the nineteen classes whose features had never
    # been read, one of which labels its group with exactly these words. That
    # turned a docstring about the shared mechanic into a reported leak -- the
    # #438 shape, where widening the name index makes old text a finding. The
    # alternative was scrubbing the mechanic's name out of 36 files.
    "channel divinity", "channel divinity powers",
    # **Being off the ground is a state the engine models.**
    # `engine/falling.py` holds `AIRBORNE = ("fly", "hover", "levitate",
    # "climb")` and decides who falls by it, so the word is this engine's
    # own vocabulary. It is listed here because its only other claim to
    # being ordinary English was a `common_word` seat earned by page
    # frequency, and `_components` stopped trusting that source. #462.
    "airborne",
    # Magic items. A slot is printed beside the price because it is
    # mechanics, and several items are named after the slot they fill --
    # so without these, scrubbing takes the word "neck" out of a neck
    # item's own rules and the line stops meaning anything.
    # Mechanics a stat block is routinely *named after*, which is the same
    # argument the weapons above make. **205 refs carry one of these as their
    # printed name** -- 55 "Regeneration", 45 "Threatening Reach", 38
    # "All-Around Vision", 31 "Insubstantial" -- and without them here the
    # words were turned into an id wherever they appeared: a feat reading
    # "You gain regeneration 5 until the end of the encounter" was handed
    # "You gain x_m5087a1 until the end of the encounter", which says nothing
    # at all. Camille's rule, and the arithmetic agrees with it: a character
    # option never references a monster's ability by name.
    "regeneration", "threatening reach", "all-around vision", "all around vision",
    "insubstantial", "phasing", "tremorsense", "darkvision", "blindsight",
    "truesight", "low-light vision", "ongoing damage", "immunity",
    # **Body parts, which is the same argument one word further down.** The
    # list above is mechanics a stat block is named after; these are
    # *anatomy* a stat block names an attack after, and a rules sentence
    # uses them as ordinary nouns. Found by the `x_m####` tokens an author
    # is shown -- 37 across the specs, 8 distinct, and 27 of them these
    # three:
    #
    #     x_m6092a1  x23  "Tentacles"   -> "You conjure two icy tentacles"
    #     x_m5925a1  x3   "Mandibles"
    #     x_m461a0   x1   "Hooves"
    #
    # `p16263` is the worked case: its printed Effect is "You conjure two
    # icy tentacles, each in an unoccupied square", and an author was
    # handed "two icy x_m6092a1" -- a token for *another creature's*
    # ability, which is the failure `etl.build._creature_names`' own
    # docstring predicts in as many words ("an author would be handed
    # mechanics with rules terms swapped for ids").
    #
    # The remaining ten tokens are **working as designed**: `x_m2858` (6),
    # `x_m324`, `x_m3227` and `x_m6561` stand for real printed names, and
    # `x_` is exactly the "a name was here and you get nothing false to
    # write against" marker. `x_m856a2`, on `p16465`, is an ability whose
    # printed name is two words and not ordinary English, so it wants the
    # card read rather than a seat here.
    #
    # **The first draft of this comment named those four creatures and
    # `leaks.py` reported it as four whole leaks**, which is the gate doing
    # its job on a comment explaining a name-scrubbing fix. Refs only.
    "tentacles", "tentacle", "mandibles", "mandible", "hooves", "hoof",
    # Two more weapons, for the reason the list above already gives.
    "fullblade", "repeating crossbow",
    "enhancement bonus", "item bonus", "critical", "property", "consumable",
    "head slot", "neck slot", "arms slot", "hands slot", "waist slot",
    "feet slot", "ring slot", "wondrous item", "alchemical item",
    "head", "neck", "arms", "hands", "waist", "feet", "ring", "wondrous",
    "ammunition", "implement", "armor", "armour", "weapon", "gp",
    # Feats. The tier and the two labels every feat page prints.
    "heroic tier", "paragon tier", "epic tier", "prerequisite", "benefit",
}  # fmt: skip


#: Words that appear inside printed names and carry no identity of their own.
#: Scrubbing them would only make a spec harder to read.
_NOISE = {"the", "of", "and", "a", "an", "in", "on", "to", "with", "its", "it"}


#: `<power source> power` is a **power source**, never a citation -- and one
#: card is printed under the very phrase that names its own source, so the
#: two collide. The six sources are a closed printed list, written down once
#: more in `etl/power.py:_KEYWORDS`.
#:
#: **This lived in `build.py` and was read by one of the two passes that
#: needs it**, which is the drift `#1014` is this tree's worked case of.
#: `#1080` wrote it for the citing-position resolver; the general swap in
#: `scrub` never asked, so it substituted the ref for the source phrase
#: **9 times** across 6 feats and a power. Nothing reported it: `identifies`
#: answers True for the phrase as readily as for a real name -- it is two
#: words and neither is waived -- and the stored spec reads both in lower
#: case, so case cannot help either.
#:
#: **The discriminator is grammar, and it is narrow on purpose.** A power's
#: printed name is a proper noun, so an indefinite article in front of this
#: one means the ref replaced a category. Measured over all 14 citations and
#: the split is exact, with no exceptions: the 5 in a citing position
#: (`invoke <name>`) are the card and are right, and the 9 behind an article
#: are the source and are wrong.
#:
#: **Scoped to this collision rather than to the article**, because the
#: general rule was measured and is false: 63 power refs corpus-wide sit
#: behind an indefinite article and **54 of them are ordinary proper nouns**
#: -- a conjured creature or a conjured wall, where the article is correct
#: English and the ref is the right substitution. Guarding on the article
#: alone would have broken 54 rows to fix 9.
#:
#: Describe the collision and cite the ref: two earlier drafts of the note
#: in `build.py` quoted the colliding phrase to make it concrete, and the
#: phrase *is* the name, so `leaks.py` caught both. #1080, #1152.
POWER_SOURCE_PHRASE = re.compile(
    r"^(?:martial|arcane|divine|primal|psionic|shadow)\s+powers?$", re.I)

#: An indefinite article immediately before a name, which is the half of the
#: rule above that only the citing-position reader needs: `_granted`'s
#: position (*"you gain the <name> power"*) refuses the phrase outright,
#: because a definite article there is the card or nothing.
#:
#: **And it lives here rather than beside its one caller** so the two halves
#: of one rule cannot drift apart again -- which is exactly what #1152 was.
BEHIND_AN_ARTICLE = re.compile(r"\ban?\s+$", re.I)


@lru_cache(maxsize=1)
def _MECHANICAL_WORDS() -> frozenset[str]:
    """Every word the engine itself has a name for. Never scrubbed.

    Read off the enums rather than listed here, so the two cannot drift: if
    the engine gains a damage type, the sanitiser knows about it the same
    day. A single-word ability name that *is* a rules word is the case this
    exists for -- a trait called "Aquatic" whose text reads "in aquatic
    combat", or one called "Cold" that explains what cold does. Matching the
    name took out the only word the row was about.
    """
    from combat_engine.engine.types import (
        Condition,
        DamageType,
        Defense,
        Keyword,
        Size,
        Speed,
    )

    words: set[str] = set(RULES_TERMS)
    for enum in (DamageType, Condition, Keyword, Defense, Size, Speed):
        for member in enum:
            words.add(str(member.value).lower())
    # Terrain and the creature vocabulary a stat block's type line prints.
    words |= {
        "aquatic", "underwater", "underground", "difficult", "terrain",
        "natural", "elemental", "fey", "shadow", "immortal", "aberrant",
        "beast", "humanoid", "animate", "magical", "living", "undead",
        "construct", "swarm", "insubstantial", "phasing", "regeneration",
        "tiny", "small", "medium", "large", "huge", "gargantuan",
        "artillery", "brute", "controller", "lurker", "skirmisher",
        "soldier", "minion", "elite", "solo", "leader",
    }  # fmt: skip
    for term in list(words):
        words.update(term.split())
    return frozenset(words)


def mechanical() -> frozenset[str]:
    """Every word the engine itself has a name for. Public for the ETL,
    which needs it to decide whether a creature's *name* is really just
    rules terms and must not be swapped for an id."""
    return _MECHANICAL_WORDS()


def scrub(
    body: str,
    replacements: dict[str, str],
    keep: set[str] | None = None,
    *,
    by_word: dict[str, str] | None = None,
) -> str:
    """Swap each printed name for the id of whatever it names.

    An ability's name maps to that ability's own id rather than the stat
    block's, so "makes three <name> attacks" still says *which* attack -- the
    first version pointed every cross-reference at the monster and threw that
    away.

    Longest first, so a three-word disease name is caught before the two-word
    monster name inside it leaves a fragment behind. Possessives look after
    themselves: the trailing `'s` simply survives the substitution.

    `replacements` are swapped **as whole phrases only**. `by_word` are
    swapped a word at a time as well, and the distinction matters:

    * A **stat block refers to itself by a fragment of its own name.** A
      two-word monster whose first word is its type writes "the <type>
      shifts 1 square" using that half, and "the <other half>'s previous
      space" using the other -- never the full name. So a monster's name has
      to come apart. `m237` is the worked example: both halves appear alone
      in its own rules text and neither is the whole name.
    * An **ability never refers to itself by a fragment.** A trait whose
      name ends in a damage type is not written as "the cold" anywhere --
      but its rules text says *"whenever it takes cold damage"*, and taking
      the name apart deleted the one word the row was about. Ability and
      power names are therefore matched whole and left alone otherwise.

    Words in `keep` are never swapped even out of a name: a monster's role,
    size, origin and type are printed beside its numbers because they are
    mechanical, and a creature named after its own type should not have the
    type scrubbed out of its rules.
    """
    out = body
    kept = {w.lower() for w in (keep or set())} | _NOISE | _MECHANICAL_WORDS()
    # **The names on this card first, and everything else after.** The index is
    # thousands of names and a card holds a handful, so asking that before the
    # rest, and sorting only those, is most of what a build used to wait for.
    here = _straight(out.lower())
    usable: dict[str, str] = {
        name: ref
        for name, ref in replacements.items()
        if name and len(name) > 2
        and _lowered(name) in here and name.lower() not in kept
    }
    for name, ref in (by_word or {}).items():
        if not name:
            continue
        # **Letters, not ASCII letters.** This was `[A-Za-z]+`, so a name word
        # holding an accent came apart at the accent -- a five-letter one split
        # into its first four, and `_apostrophes` wraps every pattern in `\b`,
        # which does not fall between a letter and the accented letter after it.
        # The fragment therefore matched nothing and the word survived into the
        # brief. One monster was shown to an author that way, found by reading a
        # spec rather than by any check: `leaks.py` waives a five-letter word as
        # a coincidence (`SHORTEST` is 6) and that is the right call across
        # 32,000 names, so nothing reported it. Same family as the curly
        # apostrophe this function already handles two notes down.
        # **Two letters is long enough here, as long as it is not a
        # stopword.** The floor was `> 2` and it is right for `replacements`,
        # which holds every name in the compendium: 119 monster names contain
        # the word `of`, and letting that substitute would wreck every card it
        # touched. But `by_word` is one creature's *own* name applied to its
        # *own* card -- `etl/monster.py` passes `{m.name: m.ref_id}` -- so the
        # blast radius is a single stat block, and the names this excluded are
        # not prose. Nine creatures print a two-letter part of their own name
        # as a short form across 20 briefs, and an author was shown one.
        #
        # `STOPWORDS` is a closed set of function words, so this cannot grow
        # into a list that needs feeding, and `of`, `in` and `an` -- the only
        # two-letter words that appear in many names -- are all in it.
        # **And the plural of each, because a card pluralises an alias.** A
        # creature called "<Word> <Word>" carries `plural` for the whole name in
        # the localisation and nothing for its parts, so a card saying "<words>s
        # in the burst regain 10 hit points" -- the plural of the *first word* --
        # matched nothing and the name reached the brief. **59 briefs across 58
        # creatures** did that, which is the largest leak this campaign has found,
        # and it is the same shape as the accent and the two-letter short form
        # above: a form the card uses and the index does not hold.
        #
        # Filtered through `kept` exactly as the singular is, so a creature whose
        # name is an ordinary word does not take that word's plural out of every
        # rules sentence on its own card.
        # The plural is gated on **its singular**, not on itself. Checking the
        # plural against `kept` let a creature named after an ordinary word lose
        # that word's plural from its own rules text -- `keep={"guard"}` does not
        # contain "guards", so "the guards in the area" was scrubbed. The word a
        # reader needs protected is the one in `kept`, and its plural inherits
        # that protection.
        # **Contiguous runs of the name, longest first, not just whole and
        # single.** A three-word creature writes its own short form as
        # *two* of its words -- "the <second> <third> shifts 1 square" --
        # and that fragment is a name even when neither word is. Without
        # the runs, gating the single words below takes the short form with
        # them: `m1526`'s own name survived into its brief that way, which
        # is a leak and strictly worse than the bug being fixed.
        #
        # Longest first in the substitution pass below, so the two-word
        # short form wins over either word inside it.
        words = re.findall(r"[^\W\d_]+", name)
        runs = {
            " ".join(words[i:j])
            for i in range(len(words))
            for j in range(i + 2, len(words) + 1)
        }
        # **And the compound exactly as the page hyphenates it.** The runs
        # above join with a space, and the hyphen is not a word character,
        # so a hyphenated name came apart into halves that each matched and
        # each substituted -- leaving `<ref>-<ref>` where the page printed
        # one compound. 72 occurrences across 55 rows and 23 creatures, every
        # one of them a hyphenated name. #541.
        #
        # **Added rather than substituted for the halves**, which is the
        # whole care here. Putting the hyphen in the character class above
        # would make the compound the *only* token, and this file's own
        # notes record that the expensive mistake in this function is a form
        # the card uses that the index does not hold -- `m1526`'s name
        # survived into its brief that way, and the plural case was 59
        # briefs. A stat block does refer to itself by a fragment, so the
        # halves must keep matching; longest-first in the pass below is what
        # makes the compound win when the page printed it whole.
        # The words again, with each hyphenated compound kept whole, and the
        # runs over *those*. The bare compound alone is not enough: the
        # page's short form is `<compound> <Word>`, and with only the
        # compound as a token that fired and then `<Word>` fired after it, for
        # `<ref> <ref>` instead of `<ref>-<ref>` -- the same doubling one
        # space along. Runs over compound-preserving words give the printed
        # short form itself, which is what the card actually says.
        joined = re.findall(r"[^\W\d_]+(?:-[^\W\d_]+)*", name)
        runs |= {w for w in joined if "-" in w}
        runs |= {
            " ".join(joined[i:j])
            for i in range(len(joined))
            for j in range(i + 2, len(joined) + 1)
            if any("-" in w for w in joined[i:j])
        }
        for token in {name, *runs, *words}:
            low = token.lower()
            long_enough = len(token) > 2 or (len(token) == 2 and low not in STOPWORDS)
            # **A run of nothing but function words is not a name**, and the
            # length floor above cannot see that: `of the` is six characters,
            # so it passed, while the `STOPWORDS` test only guards a
            # *two-letter* token. A creature called "<Word> of the <Word>"
            # therefore substituted its own ref for the card's own "of the":
            #
            #     until the end of the <creature>'s next turn
            #     until the end <ref> <ref>'s next turn
            #
            # which loses the preposition and the article -- meaning, not
            # cosmetics. `m1114` and `m1792` are the worked examples, and the
            # note further up this function records that **119 monster names
            # contain the word `of`**, which is the blast radius of the floor
            # being length alone. #541.
            if all(w in STOPWORDS for w in low.split()):
                continue
            if not long_enough or low in kept:
                continue
            # **The lone words are still substituted, and #379's second
            # fault is still open.** One word of a three-word name is
            # sometimes a word the card is using for something else --
            # `m1526`'s "an adjacent triggered <trap>" becomes its own ref.
            # A frequency cut was tried for it and measured: it costs
            # **1,543 briefs** their ref, because creature names contain
            # their own type and "the dragon" is a self-reference the cut
            # cannot tell from "a trap". 1,543 against four sentences is
            # the wrong trade, so the cut is not here. #379.
            usable.setdefault(token, ref)
            many = plural(token)
            if many and many.lower() != low:
                usable.setdefault(many, ref)
            # **And a prefixed compound**, because `\b` cannot see a name that a
            # card has glued a prefix onto: "non<name> creatures" is two briefs,
            # and the word boundary sits before the prefix, not before the name.
            # A closed set of prefixes, so this cannot grow into a list that needs
            # feeding; `non` is the only one the corpus actually uses.
            for pre in _NAME_PREFIXES:
                usable.setdefault(pre + token.lower(), ref)
    # Only the names that are actually in this text. The index of every
    # creature in the compendium is four thousand entries, and running a
    # regex for each against every spec is twenty-four million
    # substitutions -- a two-second build became minutes. A lowercase
    # substring test rejects all but a handful first.
    # **Either apostrophe.** The index holds a straight one and the printed
    # prose a curly one, so a two-word name with an apostrophe in it never
    # matched at all -- the name survived into what an agent is shown, and the
    # row that wanted to *name* that power was recorded as unwritable for
    # want of a ref it could have had. The pre-filter and the pattern both
    # have to be flexible or the cheap test rejects it before the regex
    # ever runs.
    # **A hyphenated token first, then longest.** Longest alone is not
    # enough, and the case that proves it is why #541's fault 1 had a
    # residual -- `m1819`, whose name is `<Personal>, <A>-<b> <C>`. The
    # space-joined run `<b> <C>` is 16 characters and the printed compound
    # `<A>-<b>` is 10 -- and the hyphen is a word boundary, so the run
    # matches straight across it in the card's own text. It fires first,
    # leaves the compound's first half orphaned, and the lone word then
    # takes that:
    #
    #     \bkai\ Weaponmaster\b -> m1819
    #     \bShadar\b            -> m1819      = "m1819-m1819"
    #
    # A token holding a hyphen is the page's own spelling of a compound and
    # is never a coincidence, so it is tried before any run that could break
    # it. Found by logging the substitutions rather than by reading: three
    # readings of this loop all concluded that longest-first was sufficient.
    for name in sorted(usable, key=lambda n: ("-" in n, len(n)), reverse=True):
        if _lowered(name) not in here:
            continue
        out = re.sub(_apostrophes(name), usable[name], out, flags=re.I)
        here = _straight(out.lower())
    return out


@cache
def _lowered(name: str) -> str:
    """A name as `scrub` looks for it. Kept, since every card asks for them all."""
    return _straight(name.lower())


def _straight(text: str) -> str:
    return text.replace("\u2019", "'")


def _apostrophes(name: str) -> str:
    """One name as a pattern that accepts either apostrophe.

    One pass, not two chained replaces: the second rewrote the curly
    quote **inside the character class the first had just inserted** and
    produced a nested one, which matches nothing.
    """
    return r"\b" + re.sub(r"['\u2019]", "['\u2019]", re.escape(name)) + r"\b"


def description(document: str) -> str:
    """The prose `power_spec` throws away.

    The two halves are cut from the same page and neither should be derived
    twice, so what one keeps the other drops: any paragraph *without* a
    mechanical label, plus the italic line under the title. It goes to the
    localisation file, beside the name, and the engine never sees either.
    """
    from .html import detail

    body = detail(document)
    lines: list[str] = []
    for cls, para in paragraphs(body):
        if "publishedIn" in cls or "powerstat" in cls:
            continue
        pair = labelled(para)
        if pair is not None and pair[0].lower().strip() in MECHANICAL:
            continue
        flat = text(para)
        # Stat-block furniture reuses the flavour class. None of it is prose.
        if flat and not re.match(
            r"^(alignment|skills|equipment|str |dex |con |int |wis |cha |hp |ac |initiative)",
            flat,
            re.I,
        ):
            lines.append(flat)
    return "\n".join(lines).strip()


#: An item head line whose label is read straight into a column of `item`.
#: The **base-item line is not here**, and cannot be: its label is a
#: different phrase on every page -- `Weapon`, `Neck Slot`, a reward title
#: (`f1087`), 32 of them in the heroic tier -- and one of those phrases is also the
#: printed name of an item, so writing the list into tracked source would be
#: a leak as well as a thing to keep feeding. It is found by position below.
_ITEM_COLUMNS = ("enhancement bonus", "critical")

#: Lines a `<br/>`-dialect page prints as plain text that the `<p>` dialect
#: carries as a dropped column. Matched on the whole line, lowercased, up to
#: the colon -- these pages write `Cost: 30 gp`, not `<b>Cost</b>: 30 gp`, so
#: `labelled` never sees them and `_ITEM_COLUMNS` cannot reach them.
_BR_COLUMNS = (
    "cost", "weight", "level", "rarity", "price", "category", "description",
)

#: A `<br/>`-run label: the whole segment is a bold word and a colon, with its
#: value on the **next** segment. `<b>Properties</b>: <br/>Accurate (...)`.
_BR_LABEL = re.compile(r"^\s*<b>\s*([^<:]+?)\s*</b>\s*:?\s*$", re.I)

#: A glossary **entry** inside a label's value: a capitalised term and its
#: parenthesised publisher paragraph, `Unstoppable ( You gain a +1 ... ).`
#:
#: Here because a label's value is **one segment per entry** in this
#: dialect and `_br_dialect` consumed only the first. The page writes
#: `<b>Properties</b>:` then `Shielding ( ... ).` then
#: `Unstoppable ( ... ).`, and the second arrived as a plain segment --
#: where `plain_seen` had already been spent by the base-item line, so it
#: was dropped. Measured against the source: **32 of the 39 superior
#: implements lost a property and 39 properties went missing**, and the 7
#: unaffected rows are exactly the 7 single-property entries the printed
#: table carries (`resources/Players Handbook 3.pdf` p195).
#:
#: Matched on the **shape**, not on being inside a Properties block,
#: because `Group:` takes the same form -- and narrow enough that flavour
#: cannot reach it: the prose on these pages is a sentence, so it has no
#: capitalised run followed by `(`. That distinction is what lets the
#: `plain_seen` guard above keep doing its job, which it was added for --
#: two printed place names entered item specs when later prose was kept.
_BR_ENTRY = re.compile(r"^\s*[A-Z][A-Za-z\u2019' -]*\s*\(")

#: The same dialect's **inline** label, value in the same segment:
#: `<b>Damage</b>: 1d8`. Needed as well as `_BR_LABEL` and not instead of
#: it -- the improvised weapon pages write this form and the superior
#: implements write the other, so recognising only the split one dropped
#: all three improvised rows, which are the whole of `#1582`.
_BR_INLINE = re.compile(r"^\s*<b>\s*([^<:]+?)\s*</b>\s*:\s*(\S.*)$", re.I | re.S)


def _br_dialect(body: str) -> list[str]:
    """The mechanical lines of an item page written as a `<br/>` run.

    **A second dialect, not a variant.** The common item page wraps each
    line in `<p class="mistat">` and `item_rules` walks those; 43 pages
    wrap nothing at all and separate their lines with `<br/>`, so
    `paragraphs` finds no paragraph and the extraction came out **empty**
    -- which is why every one of them has been absent from `game.db`
    rather than present and blank. The superior implements are 39 of the
    43 and the printed improvised weapons are 4. #1581, #1582.

    **Reached only when the paragraph walk found nothing**, which is what
    makes it safe to add: every page that works today takes the other
    branch and cannot be touched by this one. Proved by diffing the spec
    of a control sample byte-for-byte across the change.

    **A label and its value are two segments**, which is the one thing
    this dialect does that the other does not: the page writes
    `<b>Properties</b>:` and then the entries after the following
    `<br/>`. So a label-only segment takes the next segment as its value
    rather than reading empty.

    Columns are dropped by the same rule as `_ITEM_COLUMNS`, one list
    over: these pages print `Cost: 30 gp` as plain text, so `labelled`
    never sees a label and the existing tuple cannot match it.

    **Only the first unlabelled line is kept -- the base-item line -- and
    the reasoning that first said otherwise was measured in the wrong
    place.** The `<p>` dialect tells flavour from mechanics by the
    `miflavor` class and this one marks nothing, so the first draft kept
    every plain line on the ground that one page carries *"gains resist
    cold 10"* and a whole Daily power as plain lines.

    That is true of `item_rules` **in isolation** and false of the build.
    `_blocks(body)` claims those lines first: on the page in question
    `item.spec` ends up holding only its labelled `Special:` line while
    the resist and the Daily are two `item_block` rows. So nothing
    mechanical is lost by dropping later plain prose, and keeping it cost
    something real -- two printed place names entered item specs out of
    flavour sentences, which `leaks.py --ingest` caught against its
    baseline.

    The base-item line is first on 43 of the 45 pages, measured, which is
    what makes "the first one" a rule rather than a guess.
    """
    # **The footer goes by class, exactly as the other branch drops it.**
    # `paragraphs` skips `publishedIn`; a `<br/>` split does not see
    # classes at all, so without this the publication line is absorbed
    # into whichever labelled value it follows -- measured on all 45
    # pages, every one of them.
    body = re.sub(r'<p class="publishedIn".*?</p>', " ", body, flags=re.S)
    raws = re.split(r"<br\s*/?>", body)
    parts = [text(seg) for seg in raws]
    lines: list[str] = []
    kept_labels: list[str] = []
    plain_seen = False
    pending = ""
    # Whether the most recent line written was a LABEL's value, so a
    # following glossary entry belongs to it. See `_BR_ENTRY`.
    in_value = False
    for raw, seg in zip(raws, parts, strict=True):
        label = _BR_LABEL.match(raw)
        if label is not None:
            pending = label.group(1).strip()
            in_value = False
            continue
        inline = _BR_INLINE.match(raw)
        if inline is not None and not pending:
            name = inline.group(1).strip()
            if name.lower() in _BR_COLUMNS:
                continue
            kept_labels.append(name)
            lines.append(f"{name}: {text(inline.group(2))}".strip())
            in_value = True
            continue
        if not seg:
            continue
        if pending:
            was, pending = pending, ""
            in_value = True
            # **The column filter applies to a LABELLED line too.** It did
            # not, and the A/B against the 2,110 rows the item importer
            # really processes caught 5 gear pages gaining
            # `Category: Price : 10 gp` and a `Description` -- columns and
            # flavour, on rows whose spec is empty today and rightly so.
            if was.lower() in _BR_COLUMNS:
                continue
            kept_labels.append(was)
            lines.append(f"{was}: {seg}")
            continue
        # **A further entry in the label's value, not a new plain line.**
        # See `_BR_ENTRY`: this dialect writes one segment per glossary
        # entry, so a `Properties:` label's second and later entries
        # arrive here rather than through the `pending` branch. Appended
        # to the line already built so the label keeps them, and reached
        # only while a labelled line is the most recent thing written --
        # a plain base-item line cannot absorb prose this way.
        if lines and kept_labels and _BR_ENTRY.match(seg) and in_value:
            lines[-1] = f"{lines[-1]} {seg}".strip()
            continue
        head = seg.split(":", 1)[0].strip().lower()
        if head in _BR_COLUMNS:
            continue
        # **Only the FIRST plain line, which is the base-item line.** Later
        # unlabelled prose is flavour, and keeping it put two printed place
        # names into item specs -- `leaks.py --ingest` caught both.
        if plain_seen:
            continue
        plain_seen = True
        in_value = False
        lines.append(seg)
    # **At least one labelled line, or this is not the dialect.** Without
    # this test the branch fires on any page whose paragraph walk came
    # out empty, which is **433 already-imported rows** -- base armour
    # and weapon pages whose only `<br/>` content is a `Description`.
    # Those specs are empty today and correctly so; giving them a line of
    # flavour would be a 433-row change to shipped data made as a side
    # effect of reaching 43 new ones.
    #
    # Measured, not reasoned: the first draft of this function claimed to
    # be unreachable for working rows "by construction" and the A/B
    # against the whole table said 433.
    if not kept_labels:
        return []
    return [line for line in lines if line.strip()]



def item_rules(document: str) -> str:
    """One item's printed mechanical lines, **names left in**.

    This is `item_spec` before the scrub. The two exist so the printed rules and
    the author-facing spec come out of one reader and cannot drift -- #349 keeps
    the printed half in the localisation, and two separate extractions would
    have been two sets of rules.

    The same routine does both, because an item's head and its blocks are
    written in the same dialect and only differ in what has to come out. It
    is therefore called on a fragment as often as on a page; `detail()`
    hands back whatever it was given when there is no page furniture.

    **The base-item line is dropped by position, not by label** -- it is
    always the first labelled line on a *page*, and a block never has an
    `<h1>` because the caller cuts at the second one. Matching it by label
    would mean listing every phrase the books use for "what this goes on",
    which is 32 phrases and one printed name.

    Labels are read with `<i>` allowed as well as `<b>`: the item dialect
    writes `<i>Trigger:</i>`, and reading it with the default dropped every
    line of every Power block as flavour.
    """
    from .html import detail

    body = detail(document)
    page = "<h1" in body
    body = re.sub(r"<h1\b.*?</h1>", " ", body, flags=re.S)
    body = re.sub(r'<table class="magicitem">.*?</table>', " ", body, flags=re.S)
    # A Properties block lists its entries as `<li>`, which `paragraphs` does
    # not look for at all -- 103 blocks came out empty until these were made
    # paragraphs first.
    body = re.sub(r"<li\b[^>]*>", '<p class="mistat">', body)

    lines: list[str] = []
    labels = 0
    for cls, para in paragraphs(body):
        if "publishedIn" in cls or "miflavor" in cls:
            continue
        pair = labelled(para, ("b", "i"))
        if pair is None:
            flat = text(para)
            if flat:
                lines.append(flat)
            continue
        labels += 1
        label = pair[0].lower().strip()
        if (page and labels == 1) or label in _ITEM_COLUMNS:
            continue
        lines.append(f"{pair[0]}: {pair[1]}".strip())
    kept = [line for line in lines if line.strip()]
    # **The second dialect, reached only when the first found nothing.**
    # See `_br_dialect`: 43 item pages wrap no line in a paragraph and
    # separate them with `<br/>`, so the walk above returns empty and the
    # row has always come out specless. Placed here rather than branched
    # on up front so that every page working today is untouched by
    # construction.
    if not kept:
        kept = _br_dialect(body)
    return "\n".join(kept)


def item_spec(document: str, ref: str, name: str) -> str:
    """One item's mechanical lines, scrubbed -- what an author is shown.

    The lines themselves are `item_rules`; this is that with the row's own name
    swapped for its ref. **Two returns of one extraction**, so the printed text
    and the sanitised text cannot come to hold different rules: #349 keeps the
    printed half in the localisation and the only honest way to do that is for
    both to come out of one reader.
    """
    return scrub(item_rules(document), {name: ref})


def power_rules(document: str) -> str:
    """One power's printed mechanical lines, **names left in**.

    `power_spec` is this with the row's own name swapped for its ref. See
    `item_rules` for why it is one reader and two returns.

    Keeps `powerstat` paragraphs outright -- they are the usage, keywords,
    action and range -- plus any paragraph carrying a mechanical label. Drops
    the heading, the italic flavour line, and the publication footer.
    """
    from .html import detail

    body = detail(document)
    lines: list[str] = []

    # The `<h1>` holds "Fighter Attack 1" beside the name. The span is worth
    # keeping; everything outside it is the name.
    level = re.search(r'<h1[^>]*>.*?<span class="level">(.*?)</span>', body, re.S)
    if level:
        lines.append(text(level.group(1)))

    for cls, para in paragraphs(body):
        if "publishedIn" in cls:
            continue
        pair = labelled(para)
        # **A bold label is itself the signal.** The allow-list only held
        # the labels somebody had thought of, and a card's build-specific
        # riders are open-ended -- every class names its own. So the
        # swordmage's three aegis riders, the runepriest's runes, the
        # warlock's five pacts, 28 sustain lines and 9 instinctive
        # effects were all dropped as flavour: roughly a hundred printed
        # clauses across ninety rows, on rows already written.
        #
        # Real flavour carries no label; it is unlabelled italic prose.
        # `MECHANICAL` stays because `leaks.py` reads it and because it
        # still answers "is this word mechanics" elsewhere.
        label = pair[0].lower().strip() if pair else ""
        mechanical = bool(pair) and not any(label.startswith(x) for x in _FOOTERS)
        if "powerstat" in cls and not mechanical:
            # The usage, keywords, action and range, which carry no label of
            # their own -- `Encounter Martial / Standard Action / Melee 1`.
            # This block opens with a bold word, so a label test throws it
            # away, which cost every power its range line until it was caught.
            flat = text(para)
            if flat:
                lines.append(flat)
            continue
        if mechanical:
            lines.append(f"{pair[0]}: {pair[1]}".strip())

    # The compendium appends its own errata notes -- "Update (1/24/2012)",
    # "Updated in Class Compendium". They are about the page, not the power.
    kept = [
        line
        for line in lines
        if line.strip() and not re.match(r"^\s*Update", line, re.I)
    ]
    return "\n".join(kept)


def power_spec(document: str, ref: str, name: str) -> str:
    """One power's mechanical lines, scrubbed -- what an author is shown.

    The lines themselves are `power_rules`; this is that with the row's own name
    swapped for its ref. See `item_spec` for why it is one reader and two
    returns rather than two readers.
    """
    return scrub(power_rules(document), {name: ref})


# --------------------------------------------------------------------------
# Is a phrase a *name*, or is it just words?
#
# This lives here rather than in `scripts/leaks.py`, where it was written,
# because two things need the same answer and they must not drift: the
# checker that reports a leak, and the ETL scrubber that prevents one. They
# disagreed exactly once, and the disagreement was silent -- the scrubber's
# test was the stricter, so it skipped the names the checker then reported,
# and 124 specs went to authors with somebody else's printed name in them.
# --------------------------------------------------------------------------

#: A one-word name shared by more than this many rows is vocabulary rather
#: than an identifier, and is not worth reporting.
COMMON_ENOUGH = 3

#: And a very short word is a coincidence waiting to happen either way.
SHORTEST = 6

#: Prefixes a card glues onto a creature's own name, where `\b` then sits
#: before the prefix and the name itself never matches. Closed, and `non` is
#: the only one the corpus uses -- the rest are here because the cost of a
#: miss is a printed name in a brief and the cost of a spare entry is nothing.
_NAME_PREFIXES = ("non", "anti", "semi", "sub", "un", "half")

#: Function words. A multi-word match made only of these is a coincidence in
#: ordinary prose -- there is a power called `Not It`. Closed set, unlike a
#: list of game names, so it does not need feeding.
STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "but", "by", "can", "do", "for",
    "from", "has", "have", "if", "in", "into", "is", "it", "its", "no", "not",
    "of", "off", "on", "one", "or", "out", "so", "that", "the", "their",
    "them", "then", "there", "they", "this", "to", "up", "was", "were", "what",
    "when", "which", "who", "will", "with", "you", "your",
}

#: Ordinary English that happens to be somebody's printed name.
#:
#: The single-word test asks a dictionary -- an invented name is in no
#: dictionary -- and the multi-word test does not, so any name built from
#: common words collides with prose that merely contains those words in that
#: order. Making the multi-word test smarter would suppress real names, since
#: plenty of them are ordinary words too. An explicit list with a reason each
#: is the honest version: it says out loud what is being waived.
#: Emptied once the phrase rule above learned to ask whether any word in a
#: phrase is actually a word. Both entries that lived here -- "from the
#: shadows" and "meat shield" -- are now suppressed on their merits.
#:
#: **Two closed compounds back in it**, for the component-word pass (#338).
#: Each is the whole printed name of one row *and* an everyday compound, and
#: the rule that would clear them automatically -- two dictionary halves --
#: also clears five printed names, so `ordinary` refuses to make it. Both have
#: been read:
#:
#: * `shortcut`: used in `scripts/audit.py` about the harness, and in one feat
#:   docstring about the clause it skips. Neither is about the row it collides
#:   with.
#: * `lockdown`: used in one plan file about a tactical pattern.
#: * `spellbook`: the object a wizard's rows read and write, in 14 files. It is
#:   part of three printed names and is itself the mechanical noun -- the same
#:   case as a creature's type word, which `_type_words` excuses for the same
#:   reason.
#: * `campsite`: part of three printed names and an everyday word; used once,
#:   about where a rest happens.
#:
#: This list goes wrong by staying quiet, which is why each entry names where
#: it is used and why -- the same argument `REVIEWED` in `scripts/leaks.py`
#: makes for itself.
ALLOWED: set[str] = {"shortcut", "lockdown", "spellbook", "campsite"}


#: Where the word lists may live, **repo-relative first**. `#1654`.
#:
#: `resources/dict/` is git-ignored, like `resources/` itself, so a machine
#: can be given the lists without a root shell -- which is what `#1611` was
#: parked on. `/usr/share/dict` is the fallback and is where both machines
#: have them today.
_DICT_DIRS = (
    Path(__file__).resolve().parents[3] / "resources" / "dict",
    Path("/usr/share/dict"),
)

#: The two lists, by the name each is looked up under.
#:
#: `builder`, `dispatch` and `stable` are all published ability names and
#: all ordinary English, and no amount of counting tells those apart from an
#: invented name -- a dictionary does it in one lookup. `web2a` is
#: Webster's hyphenated and multi-word entries: `low-light` is in there and
#: in no stat block's vocabulary, so without it a perfectly ordinary
#: compound reads as invented.
_DICT_NAMES = ("words", "web2a")


def word_list_or_none(name: str = "words") -> Path | None:
    """Where `name` is, or `None` -- for a reader that must not raise.

    `_word_list` refuses, which is right for the **build**: a database
    written against an empty word set is `#1654`. An *instrument* is a
    different case and `scripts/leaks.py` is the one caller -- its own
    note says that without a dictionary *"every word looks invented and
    the report gets noisier rather than wrong"*, and `scripts/CLAUDE.md`
    has the general rule that a check which cannot see its subject says
    so rather than failing.

    So the two readers want opposite answers to the same question, and
    this is the honest pair: one refusal, one `None`, both going through
    `_DICT_DIRS` so neither can look somewhere the other does not.
    """
    for where in _DICT_DIRS:
        path = where / name
        if path.exists():
            return path
    return None

def require_word_lists() -> tuple[Path, ...]:
    """Every word list, or **refuse the build**. `#1654`.

    **This used to skip a missing file silently and that is `#1654`.**
    `english()` read `for path in (...): if path.exists()`, so on a
    machine without them the sanitiser answered every *"is this an
    ordinary English word"* question against an **empty set**, the build
    succeeded, and 15 spec tables were written differently. `#1611`
    measured exactly that across two clones at the same sha with a
    byte-identical compendium: 16 of 37 tables differing, and row counts
    matching on 15 of them, so a count comparison called it clean.

    `CLAUDE.md` calls name-stripping *"the legal basis of the project"*,
    and this is the `parse, or store nothing` rule applied to the
    sanitiser's own input: a decision that load-bearing must not be made
    against a set that is empty because a file was missing.

    Raising is safe to add rather than a new hazard, measured 2026-11-29
    before it landed: both machines answer `english()` with the **same
    310,631 words and the same digest**
    (`754d61f09143f5abbb60...`), so the refusal is satisfiable on each
    and this change moves no byte of any build.
    """
    found = []
    for name in _DICT_NAMES:
        path = word_list_or_none(name)
        if path is None:
            raise RuntimeError(
                f"the word list {name!r} is in none of "
                f"{[str(d) for d in _DICT_DIRS]}. The sanitiser decides"
                " what counts as a printed name against it, and without it"
                " that decision is made against an empty set and the build"
                " still succeeds -- which is #1654. Put the file in"
                " resources/dict/ (no root needed) or in /usr/share/dict."
            )
        found.append(path)
    return tuple(found)




@lru_cache(maxsize=1)
def english() -> frozenset[str]:
    """Every word the lists name, both files, lowered. 310,631 of them.

    **Tolerant of a missing file, and the refusal lives in the BUILD
    instead.** `#1654` is that a missing list silently changes what counts
    as a printed name; the first fix put the raise here, and the plant
    showed why that is the wrong place -- `scripts/leaks.py` reaches this
    function too, and an instrument that **crashes** is worse than one
    that degrades. `scripts/CLAUDE.md` has the rule: a check which cannot
    see its subject says so.

    So `require_word_lists()` is called once at the top of a build and
    refuses there, where the consequence is a database written against an
    empty set. Both readers go through `_DICT_DIRS`, so neither can look
    somewhere the other does not.
    """
    out: set[str] = set()
    for name in _DICT_NAMES:
        path = word_list_or_none(name)
        if path is None:
            continue
        out.update(
            w.strip().lower()
            for w in path.read_text(errors="ignore").splitlines()
            if w.strip()
        )
    return frozenset(out)


#: Suffix pairs: strip the first, add the second, look the result up.
_INFLECTIONS = (
    ("s", ""), ("es", ""), ("ed", ""), ("ed", "e"), ("ing", ""), ("ing", "e"),
    ("d", ""), ("er", ""), ("ers", ""), ("est", ""), ("ly", ""),
    ("ies", "y"), ("ied", "y"), ("iest", "y"), ("ier", "y"),
)

#: A consonant that doubles before `-ed`, `-ing`, `-er`: planning, rigged.
_DOUBLED = re.compile(r"^(.*?)([bdfglmnprt])\2(ed|ing|er|est)$")


def ordinary(word: str) -> bool:
    """Is this an ordinary English word -- **inflections and all**?

    `word in english()` is not enough and the gap is not academic. The system
    list is Webster's Second: it holds `create` and `shake` and not `created`
    or `shakes`, holds `plan` and not `planning`, `rig` and not `rigged`. Each
    of those inflections is also some row's printed name, and each is a word
    anybody writing a docstring will use -- so a bare membership test reports
    twenty coincidences for every real find. Measured when the `common_word`
    guard first went in: **20 of its first 25 findings were that mistake.**

    `_stem` below is not this. It is crudely singular, for the possessive
    inside a phrase, and deliberately does not reach a participle.

    **A closed compound is not tested**, and the reason is worth keeping:
    splitting a word into two dictionary halves does clear `shortcut` and
    `lockdown`, and it equally clears **five class and race names** in this
    corpus -- each one two ordinary words joined, which is how an invented
    name in this genre is very often built. A rule that cannot tell those
    apart is worse than the two coincidences it would fix, so the
    coincidences go in `ALLOWED` having been read, and this stays strict.
    (The five were spelled out here until #341; they are names, so they
    belong in `localization/` and the count makes the point without them.)
    A hyphen *is* honoured, because
    `web2a` lists hyphenated entries and the hyphen is the author's own signal
    that the parts are separate words.
    """
    words = english()
    if word in words:
        return True
    for suffix in ("'s", "s'", "n't", "'"):
        if word.endswith(suffix) and len(word) > len(suffix) + 2:
            return ordinary(word[: -len(suffix)])
    parts = [p for p in word.split("-") if p]
    if len(parts) > 1 and all(_inflected(p, words) for p in parts):
        return True
    return _inflected(word, words)


def _inflected(word: str, words: frozenset[str]) -> bool:
    if word in words:
        return True
    for suffix, add in _INFLECTIONS:
        if (word.endswith(suffix) and len(word) > len(suffix) + 2
                and word[: -len(suffix)] + add in words):
            return True
    doubled = _DOUBLED.match(word)
    return bool(doubled and doubled.group(1) + doubled.group(2) in words)


#: Nouns whose plural is not `+s`, as **suffix** rules so one entry serves every
#: name ending that way. Written down because English does not derive them and
#: the compendium states none: these are the irregulars a `+s` rule gets wrong.
#:
#: Suffixes, not whole words, because 85% of names are multi-word and the
#: inflection lands on the **last** word -- so a rule keyed on the whole string
#: would have to list every phrase ending in the same noun.
_PLURAL_RULES = (
    ("man", "men"), ("woman", "women"), ("child", "children"),
    ("tooth", "teeth"), ("foot", "feet"), ("goose", "geese"),
    ("mouse", "mice"), ("louse", "lice"), ("ox", "oxen"),
    ("person", "people"), ("die", "dice"), ("knife", "knives"),
    ("life", "lives"), ("wife", "wives"), ("wolf", "wolves"),
    ("elf", "elves"), ("shelf", "shelves"), ("thief", "thieves"),
    ("loaf", "loaves"), ("leaf", "leaves"), ("half", "halves"),
    ("calf", "calves"), ("self", "selves"), ("dwarf", "dwarves"),
    ("hoof", "hooves"),
)

#: Nouns spelled the same in the plural. A `+s` on one of these reads as a
#: mistake rather than a plural.
_UNCHANGED_PLURAL = frozenset({
    "deer", "sheep", "fish", "swine", "series", "species", "offspring",
    "aircraft", "bison", "moose", "salmon", "trout", "cod", "squid",
})


def possessive(name: str) -> str:
    """`<name>'s`, with the 8% the naive rule gets wrong handled.

    **The rule is about the last letter, not the last word.** A name ending in
    `s` or `z` takes a bare apostrophe in the house style the books use, and
    2,672 of 32,371 names end that way -- so `+ "'s"` is wrong once in twelve,
    which is exactly often enough to be noticed by a player and not often
    enough to be noticed by whoever wrote it.

    `api/render.py` built this inline in three places before #350.
    """
    bare = name.rstrip()
    if not bare:
        return ""
    return f"{bare}'" if bare[-1].lower() in "sz" else f"{bare}'s"


def plural(name: str) -> str:
    """`<name>` in the plural, inflecting the **last word**.

    85% of names are more than one word and the plural belongs to the head
    noun, which in English is the last one -- so inflecting the string is wrong
    for five names in six.

    Three rules, in order: a noun that does not change, an irregular suffix, and
    otherwise the ordinary `+s`/`+es`. **A name already ending in a bare `s` is
    left alone** -- 2,081 of them do, and most are already plural; guessing
    between "already plural" and "singular ending in s" is the judgement this
    declines to make, which is what the stated/derived split in `localise.py`
    is for.
    """
    bare = name.rstrip()
    if not bare:
        return ""
    head, _, last = bare.rpartition(" ")
    word = last or bare
    low = word.lower()
    if low in _UNCHANGED_PLURAL or low.endswith("s"):
        return bare
    for suffix, becomes in _PLURAL_RULES:
        if low.endswith(suffix) and len(low) >= len(suffix):
            # **Case comes from the word being replaced, not from the rule.**
            # The rules are written lowercase, so a bare substitution turned a
            # printed name into `dwarves` and `Fey wolves` -- a name a player
            # reads, with its capital taken off by a table.
            tail = word[-len(suffix):]
            if tail[:1].isupper():
                becomes = becomes[:1].upper() + becomes[1:]
            word = word[: -len(suffix)] + becomes
            break
    else:
        if re.search(r"[^aeiou]y$", low):
            word = word[:-1] + "ies"
        elif low.endswith(("s", "x", "z", "ch", "sh")):
            word = word + "es"
        else:
            word = word + "s"
    return f"{head} {word}".strip() if head else word


def aliases(name: str) -> list[str]:
    """The fragments a stat block uses to refer to itself.

    **This is the guess that `by_word` already makes, written down.** A stat
    block never prints its own full name in its rules -- it writes "the
    <type> shifts 1 square" -- so `scrub` has always had to split a creature's
    name into words and swap each one. Storing the list turns an inference
    into data, and `localise.py` can then say which rows have a stated list and
    which are still relying on the split.

    The inference stays as the fallback, deliberately: it works, and a wrong
    alias is worse than a missing one -- it would swap a word the sentence was
    about.
    """
    bare = " ".join((name or "").split())
    if not bare:
        return []
    out = [bare]
    for word in re.findall(r"[A-Za-z']{3,}", bare):
        low = word.strip("'")
        if len(low) < 3 or low.lower() in STOPWORDS or low == bare:
            continue
        if low not in out:
            out.append(low)
    return out


def vocabulary(*, census: bool = True) -> set[str]:
    """Words this script will not call a name.

    `census=False` drops the fourth source below -- the compendium word
    census -- and is how a **caller inside a build** asks for what it is
    actually going to get. See `indexing_vocabulary` for why anybody wants
    that on purpose, and `#1018` for what it cost while it was an accident:
    the census arm reads `data/game.db` through its own connection, so during
    a build it sees an uncommitted table, returns nothing, and says nothing.
    Every in-build caller has therefore always run on three sources while
    this docstring claimed four.

    Four sources, none of them a list anybody has to keep current:

    * the system dictionary, so ordinary English is ordinary English;
    * the engine's own enumerations, so a condition added to `types.py` is
      allowed the moment it exists;
    * the core rules terms above, which a rules engine has to be able to say;
    * every word appearing on at least a handful of compendium pages, which
      covers the game's own vocabulary -- `bloodied` and the like -- that no
      dictionary has.

    Each is a strict addition, so a machine without the dictionary gets a
    noisier report rather than a wrong one.
    """
    from enum import EnumMeta

    from combat_engine.engine import types

    out = set(RULES_TERMS)
    # **Through the same lookup, which is half of `#1654`'s point.** This
    # read `/usr/share/dict/words` directly and skipped it if absent, so
    # a second reader could degrade independently of `english()` above --
    # two silent failure modes for one missing file.
    plain = word_list_or_none(_DICT_NAMES[0])
    if plain is not None:
        out.update(
            w.strip().lower()
            for w in plain.read_text(errors="ignore").splitlines()
            if w.strip()
        )
    # An older game.db has no such table.
    if census:
        with contextlib.suppress(Exception):
            from combat_engine.db import game

            out.update(
                r["word"] for r in game().execute("SELECT word FROM common_word")
            )
    for name in dir(types):
        member = getattr(types, name)
        if isinstance(member, EnumMeta):
            for item in member:
                if isinstance(item.value, str):
                    out.add(item.value.lower().replace("_", " "))
                out.add(item.name.lower().replace("_", " "))
    # **The skills, which are an enumeration in substance and a plain list
    # in type** -- so the `dir(types)` walk above never reached them, and
    # the clause this docstring makes about "the engine's own enumerations"
    # was true of every enum and false of the one list.
    #
    # Measured: 16 of the 17 are ordinary English and were covered by the
    # dictionary anyway. The seventeenth is not a word in any dictionary,
    # and `identifies` was therefore calling it a **proper name** -- 2
    # occurrences in monster specs, which is 1 of the 13 runs `#929`'s
    # blast-radius measurement turned up. A skill is mechanical vocabulary
    # by the same argument every other source here rests on.
    with contextlib.suppress(Exception):
        from combat_engine.engine.skills import SKILLS

        out.update(s.lower() for s in SKILLS)
    return out


def indexing_vocabulary() -> set[str]:
    """What the cross-reference **index gate** is asked against. #1018.

    `vocabulary()` minus the compendium word census, deliberately, and the
    point of the name is that the omission is now a **stated choice** instead
    of a side effect of which transaction a connection happens to read.

    **Why the gate wants less vocabulary, not more.** `_cross_reference_rest`
    asks `identifies` whether a spec names anything worth indexing, and a
    phrase built of words the corpus treats as ordinary is waived as
    coincidence. Give that gate the census and it waives more -- so it is the
    one caller for which a *fuller* vocabulary is a *worse* answer. Measured
    on a rebuild with the census injected (`#1018`, patch kept at
    `scratchpad/1018-not-shipped.patch`):

        212 specs lose a ref       the gate skips rows it used to index
         22 printed phrases stand  left in specs as prose
          2 self-named clauses     a row naming itself

    All 236 are regressions in the direction this project cares most about,
    which is why the "fix the census" patch was reverted and this exists
    instead.

    **It changes nothing today and that is the whole value.** During a build
    `vocabulary()` already returns exactly this set, because its census arm
    reads an uncommitted table. The hazard was that the behaviour every leak
    gate currently passes on was an accident: move `_common_words` after the
    commit, or hand this module a live connection, and 236 specs would change
    with no code change and nothing to point at. Named, the generosity
    survives both.

    Token *minting* errs the other way and keeps the census -- see
    `build._unindexed_names`, which unions the writer's own rows in. Index
    generously, mint strictly.
    """
    return vocabulary(census=False)


#: Every name a race holds, lowercased.
#:
#: A race's name is the one printed name that is also a **type word**. The
#: engine asks `is_kind("<type>")`, a monster's own kind is kept out of the
#: scrubber on purpose (`etl/monster.py`), and "the <type> shifts 1 square"
#: is a rules sentence rather than a name. So the set cannot simply be
#: reported wherever it appears -- see `names_a_race` for the one position
#: where the word is a name rather than a type.
#:
#: Injected by the build, which is writing the very table a reader would
#: otherwise have to read -- the same reason `monster.set_common` exists.
#: `scripts/leaks.py` reads it off the finished database instead.
_RACES: frozenset[str] | None = None


def set_races(names: frozenset[str]) -> None:
    """Tell the sanitiser which names are races', during a build."""
    global _RACES
    _RACES = frozenset(n.strip().lower() for n in names if len(n.strip()) > 2)


#: Every class's printed name. **Waived outright, unlike a race's.**
#:
#: A race's name needs the line it sits on to tell a name from a type word, which
#: is what `names_a_race` is for. A class name needs no such test because there
#: is no position in this corpus where it is a citation: "Warlord Utility 6" is a
#: power's own classification, "a fighter may" is a rules sentence, and `cls=` is
#: how the engine asks. It is mechanics wherever it appears.
#:
#: This exists because giving classes a localisation entry -- which is the right
#: thing, and is what stopped the printed name being the table's primary key --
#: put them in the scrubber's index for the first time, and **664 specs came back
#: reading `c8 Utility 6`**. The name belongs in the localisation *and* in the
#: spec; those are not in tension, they are two different jobs.
#:
#: Injected by the build for the reason `_RACES` is: the table a reader would
#: consult is the one being written -- and read back off `game.db` by
#: `class_names()` when there is no build, which is how `leaks.py` sees it.
#: `None` until something says otherwise, exactly as `_RACES` is: an empty set
#: and "nobody has told me yet" are different answers, and reading them as the
#: same is what made `scripts/leaks.py` report every class name in `docs/`.
_CLASS_NAMES: frozenset[str] | None = None


def set_classes(names: frozenset[str]) -> None:
    """Tell the sanitiser which names are classes', during a build."""
    global _CLASS_NAMES
    _CLASS_NAMES = frozenset(n.strip().lower() for n in names if len(n.strip()) > 2)


#: `None` until told, like `_RACES` and `_CLASS_NAMES`. **The injection is not a
#: convenience, it is what stops a deadlock.** `identifies` is called from
#: `_cross_reference_rest` during a build, so a reader here opens `game.db` while
#: the build holds it for writing -- and sqlite blocks the reader forever.
#: Observed: a build sat at 0.0% CPU for ten minutes with the file open twice,
#: fd 4 for write and fd 6 for read.
_WEAPON_NAMES: frozenset[str] | None = None


def set_weapons(names: frozenset[str]) -> None:
    """Tell the sanitiser which names are base weapons', during a build."""
    global _WEAPON_NAMES
    _WEAPON_NAMES = frozenset(n.strip().lower() for n in names if len(n.strip()) > 2)


def weapon_names() -> frozenset[str]:
    """Every base weapon's printed name, read off `weapon.slug`.

    **A weapon type is mechanics here**, and that is this project's own ruling
    rather than a new one: thirty of them are listed in `RULES_TERMS` by hand
    precisely so the scrubber leaves them alone, and for months a weapon's *ref*
    was its slugified name. Camille's requirement is explicit -- a thing must be
    searchable by name, "for weapons specifically, we will need both weapon name
    and weapon group" -- so the name has to stay sayable.

    Needed because giving weapons localisation entries put them in the whole-name
    index for the first time, and `RULES_TERMS` was never complete: it has
    `fullblade` and not `lotulis`, which is an accident of which weapons somebody
    had hit a problem with rather than a distinction.

    **Six of the 117 are unique named weapons and must stay reportable**, and
    `weapon.priced` is what tells them apart: the compendium prints a cost for a
    weapon you can buy and none for a named one. 98 of 117 are priced.

    Nothing else separates them -- all six carry a group and a category exactly
    like a generic type, and `Item.IsMundane` is `0` for all 117. The first
    version of this tested the *shape* of the name (`" of "`, a possessive) and
    missed one immediately, which is why the derived column exists instead.

    The rule over-excludes by thirteen: eleven are the second head of a double
    weapon, and two are a fist and a bundle of thrown blades, none of which has a
    price either. That costs a finding on one of them and is the right direction
    to err -- a name reported and dismissed is cheap, a name waived is invisible.
    """
    if _WEAPON_NAMES is not None:
        return _WEAPON_NAMES
    found: set[str] = set()
    with contextlib.suppress(Exception):
        from combat_engine.db import game

        for (slug,) in game().execute(
            "SELECT slug FROM weapon WHERE slug != '' AND priced = 1"
        ):
            spaced = (slug or "").replace("-", " ").strip().lower()
            if len(spaced) > 2:
                found.add(spaced)
    return frozenset(found)


def class_names() -> frozenset[str]:
    """Every class's printed name, from the build or from `game.db`.

    The same two-source arrangement `races()` has, and for the same reason: the
    build is writing the table a reader would consult, so it injects; everything
    else reads the finished database.

    **Without the fallback this is silently empty outside a build**, which is not
    a theoretical failure -- it reported three class names in `docs/` and 500-odd
    specs the moment classes were given localisation entries, because `leaks.py`
    does not run inside a build.
    """
    if _CLASS_NAMES is not None:
        return _CLASS_NAMES
    found: set[str] = set()
    with contextlib.suppress(Exception):
        from combat_engine.db import game

        for (name,) in game().execute("SELECT name FROM class"):
            low = (name or "").strip().lower()
            if len(low) > 2:
                found.add(low)
    return frozenset(found)


def races() -> frozenset[str]:
    """Every race's printed name, from the build or from `game.db`."""
    if _RACES is not None:
        return _RACES
    found: set[str] = set()
    # No database, no names file, or an older one with no `race` table.
    with contextlib.suppress(Exception):
        from combat_engine.db import game, localisation

        names = localisation()
        for (ref,) in game().execute("SELECT ref FROM race"):
            name = (names.get(ref, {}).get("name") or "").strip().lower()
            if len(name) > 2:
                found.add(name)
    return frozenset(found)


#: What follows a race's name when the name is a *name*: the level line
#: every racial card prints above its keywords -- `<r20> Racial Power`,
#: `<r52> Racial Utility 6` -- and the same phrase inside a feat, "you use
#: your <r2> racial power".
_RACIAL = re.compile(r"\s+racial\s+[a-z]", re.I)

#: And a prerequisite clause that is nothing but a race: `Requirement:
#: <r16>, cf:paladin-f0 class feature`. A whole clause, so "you must be
#: an <r4>" -- prose that happens to sit on the same line -- is not one.
_CLAUSE = re.compile(
    r"(?i)^\s*(?:requirements?|prerequisites?)\s*:\s*(?:[^,;]*[,;]\s*)*$"
)
_CLAUSE_END = re.compile(r"\s*(?:[,;.]|$)")

#: And the object of "if you are a ...", which is the third position and reaches
#: prose where the two above only reach a level line and a Requirement.
#:
#: **Second person only, and that is what makes it safe.** Half the races are named
#: after an ordinary English word and every one of those words is also the *type* a
#: stat block prints -- the word `is_kind` is given, which the engine has to be able
#: to say. But nothing on a card ever tells a creature what type it is, so the word
#: after "if you are a" is a race every time. "If the <monster> is a <type>" would
#: not be, and is deliberately not matched.
#:
#: Both apostrophes, because the compendium prints the curly one.
_YOU_ARE = re.compile(r"(?i)\bif\s+you(?:\s+are|\s+were|['\u2019]re)\s+an?\s+$")

#: And a race standing directly before **ally** or **allies**, which is the
#: fourth position -- *"while you have a `<race>` ally within 10 squares"*.
#: `i2406x1` is the worked case: its three clauses print the same sentence
#: about three different races, and before this the middle one carried a
#: ref while the other two carried words. The one that was swapped is the
#: race whose printed name is not a dictionary word, so the general pass
#: believed it; the other two are ordinary English and `identifies` waived
#: them. One card, two readings, split by nothing but what each race
#: happens to be called -- the exact asymmetry `#311` added the third
#: position for, in a different sentence shape.
#:
#: **Safe for the reason `_YOU_ARE` is safe, and measured rather than
#: argued.** Over every spec table carrying a `ref` and a `spec`, this
#: position matches **24 spans in 22 rows** and every one is a race
#: naming a race. Nothing on a card describes an ally by anything but its
#: race or its type, and the two coincide for exactly the races this
#: position exists to reach.
#:
#: **The first draft of this note quoted four of those spans verbatim and
#: `leaks.py` reported five names in these lines.** Tier 2, in the code,
#: and in the one file whose subject is the rule it broke -- which is the
#: shape `prose explaining the names rule is where I break it` describes.
#: A span is shown as `<race>` here for that reason; the refs above are
#: the checkable part.
#:
#: **17 of the 22 are monster cards**, which is worth knowing before
#: reading a brief: a monster row asking about such an ally wants
#: `is_kind`, which takes the printed *type word*, where this position
#: hands it a ref. The glossary `scripts/spec.py` appends gives the
#: author the word beside the ref, so the card stays writable -- but a
#: reader that answers "is this creature of this race **or** of its type"
#: from one ref is the thing that would make it clean. Said here rather
#: than guessed at. `#1449`-style: field first, reader named.
#:
#: Plural and singular, and `\b` on the end so *"allying"* is not one.
_ALLY = re.compile(r"(?i)\s+all(?:y|ies)\b")


@lru_cache(maxsize=4)
def _race_pattern(names: frozenset[str]) -> re.Pattern[str] | None:
    """Every race's name as one alternation, longest first.

    Longest first so a two-word race is matched whole rather than left as
    its second word with the first still standing in front of it. Hyphens
    count as word characters at the edges, so the second half of a
    hyphenated race is not matched on its own.
    """
    if not names:
        return None
    alts = "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True))
    return re.compile(rf"(?<![\w'-])(?:{alts})(?![\w'-])", re.I)


def named_races(context: str) -> list[tuple[int, int, str]]:
    """Every span of this text where a race's name is being used as a name.

    **One rule with one implementation, because two things ask it.**
    `identifies` asks whether a match is worth reporting and
    `build._racial_labels` asks what to replace; if they ever answered
    differently the checker would report a leak the scrubber refuses to
    fix, or -- far worse -- stay quiet about one it never fixed.

    The word alone cannot answer it. Half the races are named after an
    ordinary English word, and every one of those words is also the type
    a stat block prints beside its numbers -- the word `is_kind` is
    given, which the engine has to be able to say. Reporting the set flat
    cost 91 findings across the tree and 358 spec rows, and not one of
    them was a leak.

    **Four** positions admit nothing but a name, which is `_named_powers`'
    argument one step over: directly before the word *racial*, alone in a
    prerequisite clause, as the object of "if you are a", and directly
    before *ally* or *allies*.

    The third was added for #311, where nine rows reached authors with a race
    printed in words while nine more carried the ref in the *same* sentence
    shape -- split by nothing but whether the race happened to be named after a
    dictionary word, since the general scrubber only swaps a one-word name it
    cannot find in a dictionary. `build._racial_labels`' docstring had already
    recorded that consequence for the level line and treated it as settled
    there; prose was not.
    """
    pattern = _race_pattern(races())
    if pattern is None or not context:
        return []
    found: list[tuple[int, int, str]] = []
    for m in pattern.finditer(context):
        if _RACIAL.match(context, m.end()) or _ALLY.match(context, m.end()):
            found.append((m.start(), m.end(), m.group(0)))
            continue
        start = context.rfind("\n", 0, m.start()) + 1
        end = context.find("\n", m.end())
        line = context[start:] if end < 0 else context[start:end]
        before = line[: m.start() - start]
        if _YOU_ARE.search(before):
            found.append((m.start(), m.end(), m.group(0)))
            continue
        if _CLAUSE.match(before) and _CLAUSE_END.match(line[m.end() - start :]):
            found.append((m.start(), m.end(), m.group(0)))
    return found


def names_a_race(name: str, context: str) -> bool:
    """Is this word naming a race, or is it a creature's type?"""
    low = name.lower()
    return any(text.lower() == low for _, _, text in named_races(context))


def _deinflected(word: str) -> tuple[str, ...]:
    """Candidate lemmas for a past participle or a gerund.

    Exists because the system word list is **lemma-only** -- it holds
    `create` and not `created` -- so an inflected form of a word the
    corpus knows looks invented to anything that only asks `word in
    rules`. `_stem` does not help: it strips plurals and possessives and
    nothing else, by design and correctly for what it is for.

    Crude on purpose and in the safe direction. It over-generates --
    `rend` and `rende` are both offered for `rending` -- because a
    spurious candidate can only ever make a name look *more* ordinary,
    and the cost of that is a printed name left as prose, which the
    scrubber's other passes and `leaks.py` both still see. Under-
    generating is the expensive direction: that is a rule stated with an
    id in place of a word, which nothing catches at all.

    Doubled consonants are not undone (`stunned` -> `stunne`/`stunn`,
    never `stun`), which is a known hole and is left alone until a name
    needs it: guessing at English morphology here would start inventing
    lemmas that collide with real one-word names.
    """
    low = word.lower()
    if low.endswith("ed"):
        return (low[:-1], low[:-2], low[:-2] + "e")
    if low.endswith("ing"):
        return (low[:-3], low[:-3] + "e")
    return ()


def identifies(
    name: str, refs: list[str], rules: set[str], context: str = ""
) -> bool:
    """Does this name point at a particular row, or is it just words?

    The two cases need opposite treatment, which an earlier version of this
    got wrong in the worst way -- it asked whether every word was ordinary
    English, and so waved two-word monster names straight through.

    **A phrase is a name.** Both halves of a two-word monster name are often
    ordinary English, and the pair of them is still a monster. So a multi-word match is reported
    unless the whole phrase is a rules term, or unless it is made entirely of
    function words -- there is a published power called `Not It`, and that is
    what the stop list is for.

    **A lone word is a name only if it is not a word.** `builder` and
    `stable` are published abilities and also plain English; an invented
    name is in no dictionary. It must also be long enough, and rare enough among
    the names, to be worth believing.

    **Except a race's, where the line says it is one.** A race's name is
    one word and usually an ordinary one, so every test below waves it
    through -- and 82 racial cards were printing `<r20> Racial Power`
    with the race spelled out, and nothing reporting it. `context` is the line the name was
    found on, and `names_a_race` is what reads it.
    """
    if names_a_race(name, context):
        return True
    # A class's or a base weapon's name is mechanics wherever it appears -- see
    # `_CLASS_NAMES` and `weapon_names`. Both are printed names and both are words
    # the engine asks by, which is the same case `RULES_TERMS` was hand-listing.
    low = name.lower()
    if low in class_names() or low in weapon_names():
        return False
    if name in rules or name in ALLOWED or _stem(name) in rules:
        return False
    # **A mechanic with its value is still a mechanic.** `Regeneration` is in
    # `RULES_TERMS` and `Regeneration 5` was not, so the words kept being read as
    # a name: a feat printing "You gain regeneration 5 until the end of the
    # encounter" was handed "You gain x_m5087a1 ...", which says nothing. The
    # same shape covers `Resist 10`, `Aura 2` and anything else the books write
    # as a term followed by a number.
    bare = re.sub(r"\s+\d+$", "", name)
    if bare != name and (bare in rules or bare in ALLOWED or _stem(bare) in rules):
        return False
    if " " in name:
        # Function words do not count towards the length: "from the
        # shadows" is one idea, not three, and treating it as three made it
        # a finding on its own length.
        words = [w for w in name.split() if w not in STOPWORDS]
        if not words:
            return False
        # A phrase is a name worth reporting when **some word in it is not a
        # word** -- an invented one -- or when it is long enough that the
        # collision is not chance. Two ordinary words in a row is chance:
        # `m1580a5`, `m147a1`, `m2065a2` and `m6514a0` are four published
        # names of two ordinary words each, and all four are things a rules
        # sentence says by accident -- reporting them taught the reader to
        # skim. Refs rather than the words, because this file is tracked and
        # the waiver described here is exactly what would let them through.
        #
        # The cost is real and worth stating: a genuine two-word name made
        # of two ordinary words -- `m5171a2` -- is now missed. That
        # is the trade, and the ETL scrubber is the other line of defence.
        return len(words) >= 3 or any(
            w not in rules and _stem(w) not in rules for w in words
        )
    # **A lone word is de-inflected first, and this branch is the one place
    # that was not.** The phrase branch above asks `w not in rules and
    # _stem(w) not in rules`; this one asked only `name not in rules`, and
    # `_stem` strips plurals and possessives only -- `'s`, `s'`, `es`, `s`.
    # So a **past participle or gerund of a word the corpus knows** read as
    # invented, because the system word list is lemma-only:
    #
    #     /usr/share/dict/words      234,456 entries
    #       `create`                 present
    #       `created`                ABSENT
    #
    # `identifies("Created", ...)` therefore answered True, the scrubber
    # believed a one-word background name was a citation, and **77 specs
    # across 13 tables** had an ordinary English word replaced by a ref:
    # *"the time the armor is x6_679"*, *"difficult terrain x6_679 by
    # flora"*, *"Ammunition x6_679 by the quiver"*. An authoring brief
    # stating a rule the page does not. #1234.
    #
    # Measured over every one-word printed name this would newly refuse:
    #
    #     candidates                                        41
    #       currently substituted anywhere                   7
    #         ordinary word in running prose                 5   88 landings
    #         a row citing ITSELF                            2    2 landings
    #
    # The five are `Created` (73), `Protected` (7), `Awakened` (4),
    # `Rending` (2) and `Gibbering` (2) -- read in context, every landing
    # means the word: *"you are <protected> by the item"*, *"ripping
    # through flesh and <rending> the bone"*. `Gibbering` is wrong a
    # second way: both its landings are the first word of a **two-word**
    # name, so the swap mangled a name rather than protecting one.
    #
    # **What this costs is nothing, measured on the rebuild.** 93 specs
    # moved across 11 of the 15 spec tables, the refs lost were exactly
    # the five predicted -- `x6_679` (73), `x_m3012a0` (7), `x6_677` (4),
    # `x_m2350a4` (2), `x_m2010a2` (2) -- and **no spec gained a name**.
    #
    # The draft of this note predicted two casualties, a racial-trait
    # self-label and a companion self-citation, on the reasoning that
    # both are one word whose base verb is real and that the general
    # prose scrub was the only thing protecting them. **Both survived
    # untouched**, and the reason is a pass this note had not accounted
    # for: `_self_named_clauses` scrubs a labelled clause of its own
    # label's name, *"applied per line and late, after every pass that
    # can turn a label into a ref, because which pass does it varies and
    # the leak does not"*. A row citing itself is handled **positionally**
    # and never consults this function at all.
    #
    # So the vocabulary test and the self-citation test are independent,
    # and tightening this one cannot cost a self-reference. Worth knowing
    # before the next guard here is priced: I predicted a 2-row cost,
    # wrote it into a commit message and an issue, and the rebuild diff
    # showed zero.
    #
    # The 34 candidates that are not substituted today are unaffected
    # either way.
    return (
        name not in rules
        and not any(base in rules for base in _deinflected(name))
        and len(name) >= SHORTEST
        and len(refs) <= COMMON_ENOUGH
    )


def cited(
    name: str, rules: set[str] | frozenset[str], *, whole_name: bool = False
) -> bool:
    """Can this phrase be a power's name where the position already says
    one is?

    `identifies` asks whether a phrase found in running prose is a name.
    The callers of this one have already answered that from the
    *position* -- a label before a colon, a run in title case, the object
    of *cast* -- and need only the clauses of `identifies` that are about
    the phrase itself, because those hold wherever it was found:

    * a phrase that is itself a rules term is mechanics, never a name;
    * a phrase of nothing but function words is a coincidence, which is
      what the stop list is for -- there is a power called `Not It` and
      "whether or not it has" is not a citation of it;
    * one word is not enough. `identifies` is strictest about a lone
      word for good reason, and no position in this corpus is strong
      enough to overrule it.

    What is deliberately **not** asked is the length clause: two
    ordinary English words in a row are a coincidence in running prose
    and are not a coincidence in these positions, which is the whole
    reason the callers exist.

    Kept beside `identifies` rather than in the ETL so that the checker
    and the scrubber cannot come to hold different opinions.
    """
    if name in rules or _stem(name) in rules:
        return False
    words = name.split()
    if whole_name:
        # **The docstring above is right and the count below was not.** It
        # says "a phrase of nothing but function words is a coincidence,
        # which is what the stop list is for" -- and then required *two*
        # content words, which refuses a printed name whose first word is
        # the definite article -- `x1_116` is two words and one of them is
        # "the", so it counts as one. Written as a ref rather than quoted:
        # the quoted form is a deity's printed name, and `leaks.py`'s
        # tree-wide walk does **not** catch it -- a two-word name of two
        # ordinary words is its documented blind spot (#494), which is the
        # same blind spot this whole change is about. So the gate would not
        # have told me. Hand-read instead, which is the standing rule for a
        # quoted phrase.
        #
        # That is not a hypothetical. Six deities are named exactly that
        # way, and `build._WORSHIPS` -- the position whose entire purpose is
        # *"you must worship X"* -- could not resolve a single one of them.
        # `i738` reads "worship <the first> or x1_10": the pass split the
        # conjunction, resolved the second deity, and refused the first, in
        # the same sentence. 15 compendium pages are in this state.
        #
        # Only offered where the caller has matched the phrase **whole**
        # against an index of printed names, so uniqueness and ownership
        # are already settled and this test is left doing only the job the
        # docstring describes. Relaxing it for every caller would admit 117
        # row names of the "no opening" / "trip up" shape, where the
        # two-content-word clause is load-bearing. #340.
        return len(words) >= 2 and any(w not in STOPWORDS for w in words)
    return len([w for w in words if w not in STOPWORDS]) >= 2


@lru_cache(maxsize=1)
def guarded() -> tuple[str, ...]:
    """Creature names that stay names however ordinary their words are.

    `identifies` waives a name made of two ordinary words. These are the ones
    it must not. The list is itself made of names, so it is git-ignored and
    lies beside `names.json`; on a clone without it this is empty, and both
    the build's report and `leaks.py` say so. #1753.
    """
    from combat_engine.db import NAMES

    path = NAMES.parent / "product_identity.txt"
    if not path.exists():
        return ()
    terms = (line.strip().lower() for line in path.read_text().splitlines())
    return tuple(t for t in terms if t and not t.startswith("#"))


def _stem(word: str) -> str:
    """Crudely singular. The dictionary has "narrow", not "narrows", and
    "hunter", not "hunter's" -- and a possessive inside an ordinary phrase
    is what "another hunter's quarry" is."""
    for suffix in ("'s", "s'", "es", "s"):
        if word.endswith(suffix) and len(word) > len(suffix) + 2:
            return word[: -len(suffix)]
    return word


