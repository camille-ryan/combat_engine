"""Parsing a monster stat block out of HTML, in both dialects.

The compendium holds two layouts. The later one puts the numbers in a
`<table class="bodytable">` and groups abilities under `<h2>Standard
Actions</h2>` headings; the earlier one runs everything together in one
`<p class="flavor">`. Roughly half the heroic-tier monsters are in each, so
both are parsed and the row records which it came from.

A monster's **numbers** are parsed. A monster's **behaviour** is not -- each
ability comes out as sanitised mechanical text for somebody to hand-code,
and the name never comes with it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .html import detail, first_int, headings, labelled, paragraphs, text

# --------------------------------------------------------------------------

_ROLES = (
    ["artillery", "brute", "controller", "lurker", "minion", "skirmisher", "soldier"]
)
_SIZES = ["tiny", "small", "medium", "large", "huge", "gargantuan"]
_ORIGINS = (
    ["aberrant", "elemental", "fey", "immortal", "natural", "shadow"]
)


@dataclass
class Ability:
    """One line off a stat block."""

    index: int
    section: str = "standard"
    usage: str = "at-will"
    action: str = "standard"
    #: The printed die threshold. **`None` is "the card prints a recharge
    #: clause and no die"**, which is 440 conditional cards, and `0` is "no
    #: recharge clause at all". The two were the same value until #488 and
    #: the shared value was a guess. See `_one_ability`.
    recharge: int | None = 0
    keywords: tuple[str, ...] = ()
    spec: str = ""
    #: Carried only so the localisation table can be built. Never stored in
    #: `game.db` and never handed to anyone writing code.
    name: str = ""
    #: The same lines as `spec`, with the names left in. Localisation only.
    rules_text: str = ""
    #: `{printed label: its own ref}` for a clause this ability names as one of
    #: several choices -- "uses one power chosen from the list below". Local to
    #: this ability, which is the whole point. Localisation only.
    sub_options: dict[str, str] = field(default_factory=dict)


@dataclass
class Monster:
    id: int
    level: int = 1
    role: str = ""
    #: The book gives this creature **no combat role**, which is how it marks
    #: something that is not an encounter monster -- an item's conjuration, a
    #: mount, a summoned servant. 222 stat blocks say so and nearly all of
    #: them come out of `Adventurer's Vault`.
    conjuration: bool = False
    #: Set on a stat block **printed inside another entry** -- an item that
    #: conjures a servant prints the servant's block after its own second
    #: `<h1>`, and the compendium gives it no id of its own. Exactly the
    #: shape `Power.suffix` carries for a second power card, and here for
    #: the same reason: a row that must *name* the creature had nothing to
    #: point at.
    #:
    #: **It cannot be the bare item id.** Monster ids and item ids share a
    #: numeric space and 6 of the 11 such items collide with a real monster
    #: -- `m1171`, `m1179`, `m1804`, `m1932`, `m2022`, `m3111` all exist as
    #: encounter monsters at other levels. And it must still *start* with
    #: `m`, because `query.py:536` and `story/__init__.py:623` both branch on
    #: that prefix. So `m<item id>c<n>`: prefixed like a monster, suffixed so
    #: it cannot collide, and `c` already means "a card printed inside
    #: another entry" in the `cf:<class>-fNcM` scheme where `a` is a
    #: creature's own abilities. #601.
    suffix: str = ""
    minion: bool = False
    leader: bool = False
    elite: bool = False
    solo: bool = False
    size: str = "medium"
    origin: str = "natural"
    kind: str = ""
    keywords: tuple[str, ...] = ()
    xp: int = 0
    hp: int = 1
    #: What the block prints as `Regeneration N`, or 0. On the same header
    #: lines `hp` and the defences come off, and dropped until now -- so 40
    #: of the 2,436 heroic blocks that print it lost it at import, and a row
    #: whose printed clause *suppresses* its own regeneration had nothing to
    #: suppress. #602.
    #:
    #: **The condition is stored too, and the first draft of this comment
    #: said it should not be.** It said storing a half-parsed set of damage
    #: types would be worse than leaving the prose where a reader can see
    #: it. That was a guess about the data and the data disagrees. Of the 40
    #: heroic blocks printing a parenthesised clause:
    #:
    #: * **23 name a damage type** -- "if it takes radiant damage,
    #:   regeneration doesn't function on its next turn";
    #: * **11 name a weapon property** -- "damage from a silver weapon";
    #: * **6 are one clause, not six** -- "does not function while exposed
    #:   to direct sunlight".
    #:
    #: So 34 of 40 fall straight into the two parameters `c.regeneration`
    #: already has, and the remainder is a single idea. That is not a
    #: half-read set; `_suppression` reads it.
    regeneration: int = 0
    #: Damage types whose arrival stops the regeneration for a turn, for
    #: `c.regeneration(unless_damaged_by=)`.
    regen_unless_damaged_by: tuple[str, ...] = ()
    #: A weapon property that does the same -- "silver", "cold iron" -- for
    #: `c.regeneration(unless_struck_by=)`. The mechanism was already folded
    #: in for 15 rows that each said it by hand.
    regen_unless_struck_by: str = ""
    ac: int = 10
    fort: int = 10
    ref: int = 10
    will: int = 10
    initiative: int = 0
    speed: int = 6
    modes: dict[str, int] = field(default_factory=dict)
    #: "Speed 6 (forest walk)": the ground that doesn't slow it. #2669.
    walks: list[str] = field(default_factory=list)
    scores: dict[str, int] = field(default_factory=dict)
    resist: dict[str, int] = field(default_factory=dict)
    vulnerable: dict[str, int] = field(default_factory=dict)
    immune: tuple[str, ...] = ()
    #: What else the `Resist` line prints: `{"insubstantial": 1, "variable": 10,
    #: "uses": 2}`, each only if it is there. `standing` is what is stored. #2202.
    besides: dict[str, int] = field(default_factory=dict)
    #: What the block prints as `Saving Throws`: `{"all": 2, "charm": 7}` for
    #: "+2 (+7 against charm effects)". Each number is the whole bonus to that
    #: throw, not an extra. Empty where it prints no line. #2048.
    saves: dict[str, int] = field(default_factory=dict)
    #: Words of that line this could not read, for the build report.
    saves_unread: str = ""
    #: The printed `Action Points` number, or None where it prints no line.
    #: #2054.
    action_points: int | None = None
    senses: str = ""
    #: The printed alignment word, or `""` for an entry that prints none.
    #:
    #: **The word and not a boolean**, because one card needs the
    #: distinction: `i2195p1` prints *"if the target is evil or chaotic
    #: evil"*, so a reader answering only "is it evil" collapses the thing
    #: that row is about. Four heroic rows want this and each asks a
    #: slightly different question of it. #1421.
    alignment: str = ""
    abilities: list[Ability] = field(default_factory=list)
    dialect: str = ""
    #: Which of the Monster Manuals this row was printed in: MM1, MM2, MM3,
    #: or empty for anything else. `engine/monster_math.py` needs it to know
    #: what set of maths a row's numbers came from, and therefore what it is
    #: converting from.
    book: str = ""
    #: standard, elite, solo or minion.
    rank: str = "standard"
    #: Which labels were actually found in the source.
    found: set[str] = field(default_factory=set)
    #: For the localisation table only. Never stored in game.db.
    name: str = ""
    description: str = ""

    @property
    def ref_id(self) -> str:
        return f"m{self.id}{self.suffix}"

    @property
    def score(self) -> float:
        """How much of this row was found, 0 to 1.

        Measures whether a label was *located*, never whether its value looks
        sensible. A level 1 brute really does have Will 9 and a minion really
        does have 1 hit point, and the first version of this scored both as
        parse failures -- which buried the rows that had actually gone wrong
        under three hundred that had not.

        Not a pass mark. It sorts a coverage report so the worst rows are the
        first ones looked at.
        """
        wanted = {"hp", "ac", "fortitude", "reflex", "will", "speed"}
        checks = [
            *(label in self.found for label in sorted(wanted)),
            len(self.scores) == 6,
            bool(self.abilities),
            bool(self.role),
        ]
        return sum(checks) / len(checks)


# --------------------------------------------------------------------------


#: A monster's `Source` lists every book it ever appeared in, oldest first
#: in practice but not reliably, so the *earliest* of these that is present
#: is the one whose maths its numbers are on.
MANUALS = (("Monster Manual", "MM1"), ("Monster Manual 2", "MM2"),
           ("Monster Manual 3", "MM3"))  # fmt: skip


def book_of(source: str) -> str:
    """Which Monster Manual printed this, if any.

    `Source` is a comma-separated list and a row often names five books, so
    a `LIKE '%Monster Manual%'` matches all three and is useless. The list is
    split and matched exactly.
    """
    listed = {b.strip() for b in (source or "").split(",")}
    for name, tag in MANUALS:
        if name in listed:
            return tag
    return ""


#: The one paragraph on a stat block that is prose: `<p class="flavor">
#: <b>Description</b>: ...`. 344 of 5,326 compendium rows carry it, 156 of them
#: imported, median 258 characters.
#:
#: Matched by its **label**, not its class. Every `<p>` on the page is `flavor`,
#: `flavor alt`, `flavorIndent` or `publishedIn`, so a class tells you nothing
#: here -- which is why `sanitise.description`'s class-based reader returns the
#: whole stat block and why a survey of classes alone concludes, wrongly, that
#: there is no prose.
_DESCRIPTION = re.compile(
    r'<p class="flavor"\s*>\s*<b>\s*Description\s*</b>\s*:?\s*(.*?)</p>',
    re.S | re.I,
)


def _description(body: str) -> str:
    """The stat block's own prose, or nothing.

    Nothing is the common case and the correct one: 2,974 of the 3,130 imported
    monsters print no description, so an empty field is the answer rather than a
    gap for `scripts/localise.py` to report.
    """
    found = _DESCRIPTION.search(body)
    return text(found.group(1)).strip() if found else ""


def parse(
    row_id: int,
    document: str,
    source: str = "",
    others: dict[str, str] | None = None,
    *,
    phrases: dict[str, str] | None = None,
    printed_level: int | None = None,
    printed_role: str = "",
) -> Monster:
    """Parse one stat block.

    `printed_level` and `printed_role` are the compendium's own **columns**,
    handed in because the stat block's text cannot always be trusted for
    either. The level is read out of a `<span class="level">`, and a
    conjuration's block does not carry one -- so fourteen creatures silently
    kept the default of 1 while the column said 4 to 13. A default that is
    also a legal value is invisible, which is why the column wins when the
    text yields nothing.

    `others` maps another creature's printed name to its ref. A stat block
    that references a different creature -- "any <kind> within 10 squares",
    "becomes a <creature>" -- leaked that name into the spec, because the
    scrubber only ever knew this monster's own. Handing the index in turns
    the reference into `m1234`, which is both scrubbed and *more* useful: an
    author can look the id up, where prose told them nothing they were
    allowed to act on.
    """
    body = detail(document)
    m = Monster(id=row_id)
    m.book = book_of(source)
    m.conjuration = printed_role.strip().lower() == "no role"
    _header(m, body, printed_level)
    if '<h2>' in body and 'class="bodytable"' in body:
        m.dialect = "later"
        _later_stats(m, body)
    else:
        m.dialect = "earlier"
        _earlier_stats(m, body)
    _scores(m, body)
    _alignment(m, body)
    _abilities(m, body)
    if m.dialect == "earlier":
        # The aura trait rides in the stat-line paragraph in this dialect, so
        # it is invisible to `_abilities`. Here rather than inside it because
        # the paragraph it reads is the one `_earlier_stats` reads. #561.
        _earlier_auras(m, body)
    # A stat block names itself in its own rules text, so its name and its
    # abilities' names come out of every spec before anyone sees one.
    from .sanitise import scrub

    # **A stat block's prose is one labelled paragraph, and the general reader
    # cannot find it.** `sanitise.description` keeps any paragraph without a
    # mechanical label and filters furniture by a list of line *prefixes* --
    # `alignment|skills|equipment|str |hp |ac |...`. That works on a power page
    # and cannot work here: a monster's whole page is `flavorIndent`,
    # `flavor alt` and `flavor`, its trait bodies start with none of those words,
    # and 33,588 of its paragraphs carry no label at all, so nothing filters
    # them.
    #
    # Measured: 2,662 of 3,129 monster entries (**85%**) held a mechanical label,
    # median 673 characters against a power's 94. `m217`'s was 1,005 characters
    # of its own stat block -- a **third** copy of text already held as columns
    # (`level`, `hp`, `ac`, `fort`) and as 973 characters of `monster_power.spec`,
    # sitting in the one field reserved for prose.
    #
    # **But the page does carry prose, on 344 of 5,326 rows:** a `<b>Description</b>`
    # label inside a `flavor` paragraph, median 258 characters, 156 of them
    # imported. I first wrote `m.description = ""` here on the strength of a
    # 120-page sample that showed four `<p>` classes and no lore class -- which
    # was true about *classes* and wrong about prose, because this is found by
    # its **label**. At 6% of rows a 120-page sample expects seven hits and I
    # had not looked for them. It would have discarded all 156.
    #
    # So: the labelled description, and nothing else. #348.
    m.description = _description(body)

    # Only the stat block's own name comes apart into words -- it is the one
    # thing that refers to itself by a fragment. An ability named "Sensitive
    # to Cold" is matched whole, so the word `cold` survives in the sentence
    # that explains what it does.
    # **Its own abilities first.** `others` is every creature's names, and
    # seeding it first meant `setdefault` refused to let a creature's own
    # ability win a name it shares -- so every dragon in the game had its
    # bloodied-breath trait rewritten to point at the *first* dragon's
    # breath weapon, because they are all called the same thing. A monster
    # interacting with another monster's ability should be vanishingly
    # rare; sharing a name is not the same as sharing an ability.
    swaps: dict[str, str] = {}
    for a in m.abilities:
        # **Not a one-word name that is ordinary English.** An ability
        # called "Squeeze" turned every printed *verb* squeeze into its
        # ref, so a swarm's trait read "it can m6685a0 through any
        # opening" -- the word the sentence was about, replaced by an id.
        # 3,313 single-word ability names are common English, so this is
        # not one creature being unlucky.
        if len(a.name.split()) == 1 and a.name.lower() in _COMMON():
            continue
        swaps.setdefault(a.name, f"{m.ref_id}a{a.index}")
    # And a word of this creature's **own name** beats another creature's
    # ability spelled the same. The Chain Devil's rules said "the
    # <another creature's Chain ability> chain devil", because `by_word`
    # takes the name apart and then loses to whatever `others` already
    # holds. Dropping the clash here is what lets the name win.
    #
    # **A contiguous run of my own name, not only a single word of it** --
    # which is the same widening `sanitise.scrub` needed for #379 and for the
    # same reason. A specialised creature's short form is usually *two* of its
    # words, and that run is frequently another creature's whole name: 262
    # names in the corpus contain another creature's full name, because the
    # corpus is full of "<adjective> <base creature>" and "<base creature>
    # <role>". With only the single words dropped, the run stayed in `others`
    # and won, so the card's self-reference came out as the **base creature's
    # ref** -- 147 rows across 82 creatures.
    #
    # `m148a3` is the proof, and it holds both answers in one sentence:
    # *"attacks have a 50% chance to miss the m148. The effect ends when the
    # m147 is hit by an attack"* -- one creature, one sentence, its own ref
    # and a stranger's. `m5584a1` is the inverted one: *"a m5585 can walk on
    # m5584 as though it were solid ground"*, where the creature's own ref
    # landed on the terrain and the stranger's on the creature.
    #
    # Every one of the 147 reads as the creature talking about itself, checked
    # including the 14 that sit beside a plural or an "ally" and so could have
    # been "others of my kind": `m2640a1` says *"the m2654 or an ally of the
    # m2640's choosing"*, which is one captain twice. Swarm counts like
    # `m3831a3`'s *"at least two other <my kind> within 5 squares"* mean others
    # of **this** stat block, so this ref is the right answer there too. #378.
    #
    # Letters rather than ASCII letters, because an accented name came apart at
    # the accent and the fragment matched nothing -- `scrub` carries the same
    # fix and the note explaining it.
    _mine = re.findall(r"[^\W\d_]+", m.name)
    mine = {w.lower() for w in _mine} | {
        " ".join(_mine[i:j]).lower()
        for i in range(len(_mine))
        for j in range(i + 2, len(_mine) + 1)
    }
    for name, ref in (others or {}).items():
        if name.lower() in mine:
            continue
        # **A stranger's ability is not something this creature's rules can
        # mean.** `others` carries ability names as well as creature names --
        # `build._creature_names` indexes both, on the sound grounds that an
        # ability's name leaks exactly as a creature's does. The unsound half
        # was the pointer: "with its tentacles", "must be in ooze form",
        # "makes one fullblade attack" are ordinary nouns, and each resolved
        # onto whichever creature happened to own an ability spelled that
        # way. 103 specs said a monster uses somebody else's power (#175).
        #
        # A **sibling** ability of this creature is kept -- that is the common
        # and correct case, and the whole reason the index holds abilities.
        #
        # A stranger's is demoted to that creature's own ref rather than
        # dropped, because dropping it leaves the printed name in the spec and
        # `leaks.py --specs` goes red: a leak is worse than a vague pointer.
        # A bare creature ref is the sanctioned form for exactly this -- "a
        # spec that names another creature names its id instead" -- so the
        # spec ends up saying a name was here and whose, without claiming a
        # power this creature does not have.
        stranger = re.match(r"^(m\d+)a\d+$", ref)
        if stranger and stranger.group(1) != m.ref_id:
            ref = stranger.group(1)
        swaps.setdefault(name, ref)
    # **A printed phrase that disambiguates itself**, which is why these are
    # separate from `others`: the key is `"<feat name> feat"` and the value
    # keeps the word, so `scrub`'s longest-key-first rule gives the
    # occurrence the page qualified to the feat and leaves every other
    # occurrence of the same name to whatever `others` said -- a shared
    # ability's opaque token, which is the right answer there. 46 names are
    # both a feat and an ability; the printed word takes that to one.
    #
    # `update`, not `setdefault`: the phrase cannot collide with a bare name
    # already in `swaps`, since no ability is called "<something> feat".
    # #1056.
    swaps.update(phrases or {})
    # What is printed beside the numbers is mechanics, not prose, and several
    # creatures are named after their own type. Scrubbing "goblin" out of a
    # goblin's rules would hide a word the spec already prints in its tags.
    #: A word a creature's **own cards use mechanically** while its printed
    #: name also contains it. `scrub`'s `keep` already exists for exactly this
    #: judgement -- "never swapped even out of a name ... because they are
    #: mechanical" -- and it is filled from the stat block's role, size,
    #: origin and type, which cannot know about this.
    #:
    #: `m6230` is the case and both halves of its name are ordinary words.
    #: One of them is the self-reference and must keep resolving; the other is
    #: a surface to cross and a destination to arrive at:
    #:
    #:     a1  "can move across <word> and mud as if the surfaces ..."
    #:     a5  "teleports up to 10 squares to a square containing <word>"
    #:
    #: Substituted, the second card is unwritable -- the destination is gone
    #: and an author reads a creature teleporting to a square containing
    #: itself. #541 fault 2.
    #:
    #: **A named entry rather than a rule, and the measurement is why.**
    #: #541 proposed skipping any lone match that is ordinary vocabulary,
    #: using `leaks._trusted_vocabulary()`. Measured against the unscrubbed
    #: `rules_text`: **3,326 briefs** would lose their self-reference, where
    #: the frequency cut already rejected for #379 cost 1,543. That
    #: vocabulary is 234,577 terms and holds every creature-type word, so it
    #: is a looser sieve than the one already refused -- the same trade at
    #: twice the price, for two cards. So the two cards are named.
    #: **By position in the printed name, never by the word itself.** The
    #: first version listed the word, and that put half of a printed name in
    #: a tracked file directly beside a citation of the ref it belongs to --
    #: which is the one-word case `leaks.py --cited` cannot catch and so the
    #: one where care has to come from the author. An index carries no name.
    MECHANICAL_IN_NAME: dict[str, tuple[int, ...]] = {
        "m6230": (0,),
    }

    keep = {m.role, m.size, m.origin, m.kind, "minion", "elite", "solo", "leader"}
    _name_words = re.findall(r"[^\W\d_]+", m.name or "")
    keep |= {_name_words[i].lower()
             for i in MECHANICAL_IN_NAME.get(m.ref_id, ())
             if i < len(_name_words)}
    for a in m.abilities:
        # **The printed lines, taken before the scrub.** This is the only place
        # the unscrubbed text exists, and the localisation wants it: `a.spec` is
        # about to become the same lines with this creature's name swapped for
        # its ref, so taking it here makes the two one extraction rather than
        # two readers that can come to disagree about the rules. #349.
        #
        # The pasted roll goes first, so neither text holds it. #612.
        if f"{m.ref_id}a{a.index}" not in _KEEPS_ITS_BLANK_ROLL:
            a.spec = _drop_pasted_roll(a.spec)
        a.rules_text = a.spec
        # **This ability's own choices get refs inside this ability**, and they
        # win the scrub outright. A stat block never reaches for another
        # creature's power -- a monster power belongs hierarchically to the
        # monster printing it -- so a name labelling one of its clauses can only
        # be its own.
        #
        # Without this they fell to `others` and came out as a *stranger's* bare
        # creature ref: four distinct choices on one satyr's pipes all read
        # `m5592:`, which is another creature that happens to print the same
        # four, so an author could not tell which line was which. #353.
        a.sub_options = _sub_options(a, f"{m.ref_id}a{a.index}")
        a.spec = scrub(a.spec, {**swaps, m.name: m.ref_id, **a.sub_options}, keep,
                       by_word={m.name: m.ref_id})
        # The keywords too. A fifth of them are whole printed sentences --
        # "recharges after the use of <a power's name>", "when a melee
        # attack misses the <creature's name>" -- because the parenthesised
        # group they come from carries the trigger line as well as the
        # keywords. `spec.py` prints them verbatim, so every agent since
        # the project began has been shown names in that field while the
        # body beside it was scrubbed. That is the one rule the project
        # cannot break.
        a.keywords = tuple(
            scrub(k, {**swaps, m.name: m.ref_id, **a.sub_options}, keep,
                  by_word={m.name: m.ref_id})
            for k in a.keywords
        )
    return m


#: A clause label on its own line, with any trailing keyword group left out of
#: the name. A choice is sometimes printed `<its name> (Fire):`, and the
#: parenthesis holds the damage type rather than part of what it is called --
#: so keeping it would mint two refs for one choice on the pages that print it
#: and one on the pages that do not.
#:
#: (An earlier draft of this comment spelled such a name as the example, and
#: `leaks.py` reported it. That is the check working: the name belongs in
#: `localization/`, and it is there now, which is the whole point of #353.)
# `\u2019` spelled as an escape: the source uses a curly apostrophe and a
# literal one here trips ruff's ambiguous-character rule.
_SUB_LABEL = re.compile(
    "^([A-Z][\\w '\u2019/-]{1,40}?)\\s*(?:\\([^)]*\\))?\\s*:", re.M
)

#: The longest a choice's name runs. Four words covers every one in the corpus;
#: the thing on the other side of the line is a **sentence** -- one stat block
#: labels an attack with its own flavour, five words of it -- and a sentence is
#: not a name, so minting a ref for it would put an id where prose belongs.
_SUB_WORDS = 4


def _sub_options(a: Ability, ref: str) -> dict[str, str]:
    """`{printed label: its own ref}` for the choices this ability offers.

    **Structural, and it spells no printed name.** A choice is a labelled line
    whose label is not one of the rules' own labels, which `mechanical_label`
    answers from an allow-list for the reason `_slot`'s is one: writing down the
    names to refuse would be the leak.

    Numbered by order of appearance -- deterministic from the page -- and
    suffixed `s0`, `s1` the way a race's "choose one" family already is, because
    it is the same idea: option N of one entry.
    """
    from .sanitise import mechanical_label

    out: dict[str, str] = {}
    for found in _SUB_LABEL.finditer(a.rules_text or ""):
        label = found.group(1).strip()
        if mechanical_label(label) or len(label.split()) > _SUB_WORDS:
            continue
        if label == a.name:
            continue
        out.setdefault(label, f"{ref}s{len(out)}")
    return out



#: Words the corpus uses widely enough to be English rather than a name.
#: Injected by the build rather than read back off disk: the table lives
#: in the database the build is *writing*, so a reader saw an empty table
#: on a clean run and the previous run's on a rebuild -- the output
#: depended on what was already there, which is the one thing a build
#: must not do.
_COMMON_WORDS: frozenset[str] = frozenset()


def set_common(words: frozenset[str]) -> None:
    """Tell the parser which words are ordinary English."""
    global _COMMON_WORDS
    _COMMON_WORDS = words


def _COMMON() -> frozenset[str]:
    return _COMMON_WORDS


def _header(m: Monster, body: str, printed_level: int | None = None) -> None:
    """`<h1>` carries the name, the type line and the level line.

    `printed_level` is the compendium's own column, and it wins when the block
    carries no level line -- see `parse`.
    """
    h1 = re.search(r'<h1[^>]*>(.*?)</h1>', body, re.S)
    if not h1:
        return
    inner = h1.group(1)
    m.name = text(re.sub(r"<span.*?</span>", "", inner, flags=re.S)).split("\n")[0].strip()

    type_line = re.search(r'<span class="type">(.*?)</span>', inner, re.S)
    if type_line:
        words = text(type_line.group(1)).lower().replace(",", " ").split()
        for w in words:
            if w in _SIZES:
                m.size = w
            elif w in _ORIGINS:
                m.origin = w
        m.keywords = tuple(words)
        if words:
            m.kind = words[-1]

    # The column first, so a block with no level line keeps a real level
    # rather than the default. `first_int` then lets the text refine it.
    if printed_level:
        m.level = printed_level
    level_line = re.search(r'<span class="level">(.*?)</span>', inner, re.S)
    if level_line:
        line = text(level_line.group(1))
        m.level = first_int(line, printed_level or 1)
        low = line.lower()
        m.minion = "minion" in low
        m.leader = "leader" in low
        m.elite = "elite" in low
        m.solo = "solo" in low
        m.rank = ("solo" if m.solo else "elite" if m.elite
                  else "minion" if m.minion else "standard")
        for role in _ROLES:
            if role in low:
                m.role = role
                break
        xp = re.search(r"XP\s+([\d,]+)", line, re.I)
        if xp:
            m.xp = int(xp.group(1).replace(",", ""))


#: The damage types a regeneration clause may name. Taken off the engine's
#: own enum rather than listed here, so a type the engine does not model
#: cannot be stored under a name nothing reads.
def _damage_words() -> frozenset[str]:
    from combat_engine.engine.types import DamageType

    return frozenset(t.value for t in DamageType)


#: "while exposed to direct sunlight", and it is **six blocks printing one
#: clause** rather than six clauses. Deliberately not stored and deliberately
#: not a defect: nothing on the board models sunlight, so there is no state
#: to gate on -- and in a fight indoors, which is every fight this engine
#: runs, the unsuppressed amount is the right one. Named here so the six are
#: a known exception rather than a silent miss. #602.
SUNLIGHT = re.compile(r"direct sunlight", re.I)

#: **One material, two spellings.** The eleven blocks naming a weapon print
#: "silver" six times and "silvered" five, and the tree already says it one
#: way -- `batch_a.py` passes `unless_struck_by="silvered"` and `c.silvered`
#: is the verb. So the mapping is a vocabulary, not a `.lower()`: stored
#: raw, five of the eleven would have gated on a property no weapon carries
#: and audited clean while regenerating through silver.
#:
#: A property not in here stores nothing, which is the loud answer -- an
#: empty `unless_struck_by` makes the regeneration unconditional and the
#: amount is still right, where a made-up property name would be a gate
#: that never fires.
_PROPERTY: dict[str, str] = {"silver": "silvered", "silvered": "silvered"}


def _suppression(flat: str) -> tuple[tuple[str, ...], str]:
    """What turns a printed `Regeneration N` off, from its own parenthesis.

    Two shapes and they do not overlap: a damage type arriving, or a blow
    from a weapon of a named material. Both are parameters `c.regeneration`
    already takes, the second folded in for the 15 rows that had each
    written the silver clause by hand.

    **The damage words come off `DamageType`**, not a list here, so a type
    the engine does not model cannot be stored under a name nothing reads --
    which is the half-parsed state this was once argued to avoid, and the
    way to avoid it is to let the enum be the vocabulary.

    Returns empty for the sunlight six and for a block printing no clause.
    """
    hit = re.search(r"Regeneration\s+\d+\s*\(([^)]{0,300})\)", flat, re.I)
    if not hit:
        return (), ""
    body = hit.group(1)
    weapon = re.search(r"damage from (?:a[n]? )?([a-z ]+?) weapon", body, re.I)
    if weapon:
        return (), _PROPERTY.get(weapon.group(1).strip().lower(), "")
    words = _damage_words()
    # **The whole list before "damage", not the word next to it.** Nine
    # blocks print "takes acid or fire damage" and a `(\w+) damage` read
    # stores only `fire` -- nine creatures regenerating through acid, which
    # is a wrong number rather than a missing one and would have audited
    # clean. Found by reading the clauses after the tidy version of this
    # looked right.
    types: set[str] = set()
    for span in re.findall(r"takes\s+([A-Za-z,\s]+?)\s+damage", body, re.I):
        types |= {w.lower() for w in re.findall(r"[A-Za-z]+", span)
                  if w.lower() in words}
    return tuple(sorted(types)), ""


#: The line's own markup ends it, so no neighbour can leak in.
_SAVES = re.compile(r"<b>\s*Saving Throws?\s*:?\s*</b>\s*([^<]*)")

_ACTION_POINTS = re.compile(r"<b>\s*Action Points?\s*:?\s*</b>\s*(\d+)", re.I)

#: What a narrower bonus may be against, and the word it is stored as.
#: "Hinder movement" is one card's wording (m1003). Another card in the same
#: book spells the list out as these three.
_SAVES_AGAINST: tuple[tuple[str, tuple[str, ...]], ...] = (
    (r"conditions that hinder movement",
     ("immobilized", "restrained", "slowed")),
    (r"ongoing damage", ("ongoing",)),
    (r"charm", ("charm",)),
    (r"fear", ("fear",)),
    (r"poison", ("poison",)),
    (r"immobiliz(?:ed|e|ing)", ("immobilized",)),
    (r"restrain(?:ed|ing)?", ("restrained",)),
    (r"slow(?:ed|ing)?", ("slowed",)),
    (r"weakened", ("weakened",)),
    (r"dismounted", ("dismounted",)),
)
_SAVES_FILLER = re.compile(
    r"\b(?:against|vs|effects?|that|with|the|keywords?|being|and|or)\b")


def _save_bonuses(clause: str) -> tuple[dict[str, int], str]:
    """A `Saving Throws` line as numbers, and whatever of it was not read."""
    clause = text(clause).lower()
    out: dict[str, int] = {}
    unread: list[str] = []
    # Two cards drop the plus sign. Each number owns the words up to the next.
    head, *rest = re.split(r"([+-]?\d+)", clause)
    for number, words in zip(rest[::2], rest[1::2], strict=True):
        if not re.match(r"\s*(?:against|vs)\b", words):
            out.setdefault("all", int(number))
        for pattern, names in _SAVES_AGAINST:
            words, found = re.subn(rf"\b{pattern}\b", " ", words)
            if found:
                out |= dict.fromkeys(names, int(number))
        unread.append(words)
    left = _SAVES_FILLER.sub(" ", " ".join([head, *unread]))
    return out, " ".join(re.findall(r"\w+", left))


def _numbers(m: Monster, blob: str) -> None:
    """Pull the defences and speeds out of a run of `<b>Label</b> value` text."""
    flat = text(blob)

    def grab(label: str, default: int) -> int:
        hit = re.search(rf"\b{label}\b\s*:?\s*([+-]?\d+)", flat, re.I)
        if not hit:
            return default
        m.found.add(label.lower())
        return int(hit.group(1))

    m.hp = grab("HP", m.hp)
    # Printed between `HP` and `AC`, so it is already in this blob and needs
    # no reader of its own -- `grab` takes the first integer after the label,
    # which is the amount.
    m.regeneration = grab("Regeneration", m.regeneration)
    if m.regeneration:
        m.regen_unless_damaged_by, m.regen_unless_struck_by = _suppression(flat)
    m.ac = grab("AC", m.ac)
    m.fort = grab("Fortitude", m.fort)
    m.ref = grab("Reflex", m.ref)
    m.will = grab("Will", m.will)
    m.initiative = grab("Initiative", m.initiative)

    speed = re.search(r"\bSpeed\b\s*:?\s*(.+)", flat, re.I)
    if speed:
        line = speed.group(1).split("\n")[0]
        m.found.add("speed")
        m.speed = first_int(line, m.speed)
        for mode, value in re.findall(r"(fly|climb|swim|burrow|teleport)\s*(\d*)", line, re.I):
            m.modes[mode.lower()] = int(value) if value else m.speed
        # Printed with no number: it goes through things as fast as it goes. #2741.
        if re.search(r"\bphasing\b", line, re.I):
            m.modes["phasing"] = max((m.speed, *m.modes.values()))
        m.walks = sorted({w.lower() for w in re.findall(
            r"\b(ice|forest|swamp|earth|jungle)[ -]?walk\b", line, re.I)})

    for label, into in (("Resist", m.resist), ("Vulnerable", m.vulnerable)):
        # **Bounded at the next stat label.** `#1684`: a bare `(.+)` gave
        # `Resist` the Vulnerable clause's amount too, so 243 monsters
        # carried a phantom resistance equal to their printed
        # vulnerability -- 210 of them radiant, cancelling it exactly.
        clause = _until_next_label(flat, label)
        if clause:
            for amount, kind in re.findall(r"(\d+)\s+([a-z]+)", clause, re.I):
                # **A real damage type, or nothing.** A swarm prints
                # "Vulnerable 10 to close and area attacks" -- a
                # resistance conditioned on the *shape* of the attack
                # rather than on a type -- and the pattern happily read
                # the word "to" as the type, giving every such creature a
                # `{"to": 10}` that nothing could ever match. The
                # conditional half is not modelled; inventing a damage
                # type for it is worse than leaving it out, because the
                # spec then prints "Resist 10 to" to whoever reads it.
                if kind.lower() in _DAMAGE_TYPES():
                    into[kind.lower()] = int(amount)
            into.update(_to_all(clause))
            if label == "Resist":
                m.besides = _besides(clause)
    # **Bounded the same way.** `#1659`: the Immune capture ran past
    # `Resist` into `Saving Throws` and `Action Points`, and the split was
    # on commas only -- so the semicolons survived and one printed line
    # arrived as a single token. `content/loader.py` splits on `;`
    # defensively (`#1683`) and keeps doing so; this is the cause.
    immune_clause = _until_next_label(flat, "Immune")
    if immune_clause:
        # **A printed "Immune to X" keeps the preposition**, and four rows
        # print it that way. `#1659`.
        immune_clause = re.sub(r"^\s*to\s+", "", immune_clause, flags=re.I)
        # `_immune_head` is applied **after** `_is_a_sentence` and not
        # before it: that check's discriminator is a full stop *outside*
        # brackets, so handing it a token whose bracket has already been
        # removed changes the question it answers. `#1737`.
        m.immune = tuple(
            _IMMUNE_SPELLINGS.get(head, head)
            for w in _split_immune(immune_clause)
            if (low := w.strip().strip(".").lower())
            and not _is_a_sentence(low)
            and not _is_a_clause(low)
            and (head := _immune_head(low))
        )
    if not m.saves and (saves := _SAVES.search(blob)):
        m.saves, m.saves_unread = _save_bonuses(saves.group(1))
    if m.action_points is None and (points := _ACTION_POINTS.search(blob)):
        m.action_points = int(points.group(1))
    senses = re.search(r"\bSenses\b\s*(.+)", flat, re.I)
    if senses:
        m.senses = senses.group(1).split("\n")[0].strip()




#: Every label a stat block line can carry, for bounding one clause's
#: capture at the start of the next.
#:
#: **One list, because three captures needed the same bound and each had
#: its own `(.+)` to the end of the line.** `Resist`, `Vulnerable` and
#: `Immune` all read "the rest of the line", so a printed
#:
#:     Immune disease, poison; Resist 10 necrotic; Vulnerable 5 radiant
#:
#: gave `resist` both `(10, necrotic)` **and** `(5, radiant)` -- 243
#: monsters carried a phantom resistance equal to their printed
#: vulnerability, 210 of them radiant, cancelling it exactly -- and gave
#: `immune` the single token
#: `"poison; resist 10 necrotic; vulnerable 5 radiant"`.
#:
#: Measured over 600 blocks, the labels that actually share a line with
#: `Immune`: `Resist` 437, `Vulnerable` 225, `Will` 21, `Fortitude` 10,
#: `Reflex` 3, `AC` 1. `Saving Throws` and `Action Points` do not share
#: the printed line and **do** arrive inside the column, because the
#: flattened text has collapsed a newline by the time this reads it --
#: `m217` imported
#: `"gaze effects; resist 5 acid saving throws +2; action points 1"`.
#: So the bound cannot be "Resist and Vulnerable"; it is every label.
#:
#: Derived from here rather than written per capture, so the next stat
#: line this parser learns to read cannot become the next thing a
#: neighbouring capture swallows. #1659, #1684.
_STAT_LABELS = (
    "AC", "Fortitude", "Reflex", "Will", "Initiative", "Speed",
    "Perception", "Senses", "Regeneration", "Resist", "Vulnerable",
    "Immune", "Saving Throws", "Action Point", "Bloodied", "HP",
    "Alignment", "Languages", "Skills", "Equipment", "XP",
)


#: The subordinating conjunctions, which is a closed grammatical class and
#: the whole point of using them. `#1735`.
_SUBORDINATOR = re.compile(
    r"\b(?:while|during|when|whenever|if|unless|until|after|before|except)\b",
    re.I)


def _is_a_clause(token: str) -> bool:
    """Is this Immune token a subordinate clause, and so not an immunity?

    `#1735`. Two of the 46 tokens in this column are whole printed
    sentences rather than immunities, and one of them names a published
    adventure's character twice -- a name in a tracked column, which every
    leak gate reported clean over. `_is_a_sentence` beside this cannot
    reach them: its discriminator is a full stop and neither holds one.

    **An immunity is a noun phrase, and a noun phrase cannot contain a
    subordinating conjunction.** That is a grammatical fact rather than a
    property of this corpus, which is why it needs no threshold -- and the
    threshold is exactly what `_is_a_sentence`'s own docstring refuses:

        "a length bound would have had to separate 93 from 228 by a
         threshold tuned to today's corpus"

    It is also the sharpest thing in this file about reading a measurement
    too kindly. That sentence calls the 93-character value a *"real
    conditional immunity"* and uses it as the reason **not** to add a
    bound -- so the argument against the only gate that would have caught
    this leak rested on calling the leaking value legitimate.

    Measured over all 46 tokens and 1,336 occurrences:

        this test catches                       2 tokens, 2 occurrences
        vocabulary tokens it loses              0
        real immunities it loses                0

    **And it is strictly better than the length bound `#1735` asked
    for.** A 40-character lower-case bound catches these two *and*
    `poison (and <three forced-movement words> when chained)`, which is a
    real printed immunity with a qualifier -- so that version would close
    the leak and drop an immunity in the same change.

    Outside brackets, like `_is_a_sentence` and `_split_immune`, because
    the qualifier in a legitimate token is full of these words -- *"(while
    flying)"*, *"(when chained)"*. `_immune_head` cuts at the bracket for
    its own reasons and this must not depend on running after it, so it
    does the cut itself.
    """
    head, _, _ = token.partition("(")
    return bool(_SUBORDINATOR.search(head))


def _immune_head(token: str) -> str:
    """An Immune token's vocabulary word, with a printed qualifier dropped.

    `#1737`. A printed immunity qualifies itself in brackets and the reader
    in `content/loader.py` matches the **whole** token against
    `DamageType`, `Keyword` and `Condition` -- so four tokens held an
    ordinary vocabulary word behind a parenthesis and all five of their
    occurrences were dropped at read time. The creature is printed immune
    and plays as not immune.

    Measured over all 3,142 rows carrying the column: 4 tokens, 5
    occurrences, and the heads are `fear`, `fear`, `poison` and `fire` --
    every one of them already in the vocabulary. Nothing else in the
    column holds a bracket.

    **The qualifier's own words are discarded, deliberately.** One of the
    four reads *"poison (and <three forced-movement words> when
    chained)"*, and hoisting those would grant an unconditional immunity
    where the page prints a conditional one -- the root `CLAUDE.md`'s
    *"the printed row wins"* read from the losing side. A condition the
    engine does not model stays unmodelled rather than being rounded up.

    **Two of the four are truncated mid-bracket** -- `m253` and `m4312`
    carry eleven characters ending at `(while` -- which is why this cuts
    at the bracket rather than requiring a balanced pair. `_split_immune`
    tracks depth correctly, so the truncation happened in the capture
    above it: the printed text continues past a newline
    `_until_next_label` stops at, which is the same assumption its own
    docstring and `_is_a_sentence`'s both record failing. Cutting at the
    opening bracket recovers `fear` from both; requiring balance would
    have left the one token in the column that is syntactically broken as
    the only one still unmatched.
    """
    head, _, _ = token.partition("(")
    return head.strip() or token.strip()


def _is_a_sentence(token: str) -> bool:
    """Does this Immune token hold a sentence end, and so not be one?

    `#1720`. An immunity is a word or a short qualified phrase; it never
    contains a full stop. A **rules sentence** does, and one creature's
    Immune capture ran straight into its aura prose -- 228 characters
    about enemies taking psychic damage and being dazed, which is not an
    immunity and not even about what the creature resists.

    `_until_next_label` cannot stop it: that helper bounds at the next
    stat label or the newline, and this page continues into aura text
    carrying **no label after it**, so there is nothing to stop at. The
    helper is working as documented; the assumption that a stat line is
    always followed by another label is what fails.

    **Refused rather than truncated**, because truncating at the full
    stop leaves the *first* sentence of the prose, which is no better.
    And refused per **token** rather than per clause, so a sibling that
    is a real immunity survives.

    The discriminator is a full stop **outside brackets** and not at the
    very end -- which costs no magic number, and that is the whole
    argument for it. Measured over all 1,327 tokens in the column:

        tokens with a full stop outside brackets   1
        immunities that refusal loses              0

    The nearest long tokens are 93 and 45 characters and neither holds a
    sentence end, so a length bound would have had to separate 93 from
    228 by a threshold tuned to today's corpus. This does not.

    **This paragraph called those two "real conditional immunities" and
    both halves of that were wrong, which makes it the sharpest case in
    this file of reading a measurement too kindly.** They are not
    immunities -- they are subordinate clauses, and `_is_a_clause` below
    refuses them. And the 93-character one **names a published
    adventure's character, twice**, so for as long as this sentence stood
    it was offering a tier-2 name leak as the evidence that the gate
    which would catch it was not worth adding. `#1735`.

    The conclusion it reaches is still right, and for the reason it
    gives: a length bound is tuned to today's corpus and this is not.
    What was wrong was the claim about what it was declining to catch --
    and the answer needed no bound either. See `_is_a_clause`.
    """
    depth = 0
    for i, char in enumerate(token):
        if char in "([":
            depth += 1
        elif char in ")]":
            depth = max(0, depth - 1)
        elif char == "." and depth == 0 and i < len(token) - 1:
            return True
    return False


def _split_immune(clause: str) -> list[str]:
    """Split an Immune clause on `;` and `,` -- but not inside brackets.

    **Nine tokens came apart at a comma inside a parenthesis.** `#1659`.
    A printed immunity qualifies itself in brackets, and a comma in there
    belongs to the qualifier rather than to the list, so a flat split
    leaves one token ending mid-clause and another that is a closing
    bracket and a full stop. `etl/feat.py._split` makes the same argument
    for a prerequisite and this is the same fault in a different column.

    Measured before and after over all 3,142 rows carrying the column:
    this repair plus stripping a printed `"to "` accounts for **13** of
    the 50 off-vocabulary tokens. The rest are named things -- a specific
    disease rather than the keyword -- and a handful of real immunities
    the vocabulary has no word for, neither of which a split can fix.

    Deliberately **not** splitting on `/`: measured, the two tokens
    holding a slash come apart into three pieces each and **none** of the
    six is in the vocabulary either, so the split would turn two unknown
    tokens into six. That is a vocabulary question and it stays one.
    """
    parts: list[str] = []
    depth = start = 0
    for i, char in enumerate(clause):
        if char in "([":
            depth += 1
        elif char in ")]":
            depth = max(0, depth - 1)
        elif depth == 0 and char in ";,":
            parts.append(clause[start:i])
            start = i + 1
    parts.append(clause[start:])
    return parts


#: "15 all except radiant", "5 to all damage". What follows, up to a comma, a
#: semicolon or the next heading, is group 3.
_ALL = re.compile(r"(\d+)\s+(?:to\s+)?all\b(?:\s+damage\b)?"
                  r"(?:\s+except\s+([a-z]+))?\s*([a-z]*)")


def _to_all(clause: str) -> dict[str, int]:
    """`{"all": 15, "radiant": 0}` for "15 all except radiant". #2083.

    "15 to all damage from outside the tower" and "5 all when bloodied" are
    left out: laid as standing, they would be stronger than the card.
    """
    found = _ALL.search(clause)
    if found is None or found.group(3):
        return {}
    spared = found.group(2)
    if spared and spared not in _DAMAGE_TYPES():
        return {}
    return {"all": int(found.group(1)), **({spared: 0} if spared else {})}


_VARIABLE = re.compile(r"(\d+)\s+variable\b(?:\s*\((\d+)/encounter\))?", re.I)


def _besides(clause: str) -> dict[str, int]:
    """What a `Resist` line prints that is no type of damage. #2202.

    "insubstantial (when not bloodied)" is left out: only a row can say when.
    "(spirit form only)" stays, as that creature begins in it and its row ends it.
    A variable resistance with no number of uses gets one, the least it can mean.
    """
    line = re.split(r"\bTraits\b|\bStandard Actions\b", clause)[0]
    out = {}
    if re.search(r"\binsubstantial\b(?!\s*\((?:when|if)\b)", line, re.I):
        out["insubstantial"] = 1
    if found := _VARIABLE.search(line):
        out |= {"variable": int(found.group(1)), "uses": int(found.group(2) or 1)}
    return out


def standing(m: Monster) -> dict[str, int]:
    """`besides`, without what one of the creature's own traits does already."""
    own = any(a.section == "trait" and "half damage from all attacks" in a.spec
              for a in m.abilities)
    return {k: v for k, v in m.besides.items() if not (own and k == "insubstantial")}


def _until_next_label(text: str, label: str) -> str:
    """`label`'s clause, stopping at the next stat label or the line end.

    The capture every caller wants and none of them had: a bare `(.+)`
    runs to the newline, and the flattened text this reads has already
    joined some of the lines.

    **The label is matched CASE-SENSITIVELY, and it was not.** A stat
    block prints `Immune`, `Resist` and `Vulnerable` capitalised; its
    prose does not. With `re.I` a sentence like *"allies in the aura are
    immune to fear"* matched, and `re.search` takes the **first** match
    -- so a block whose prose precedes its stat line captured the prose.

    The damage was silent because the wrong answer is plausible. Measured
    over all 5,326 blocks:

        label        prose BEFORE the stat line    prose only    CAPITAL
        Immune        8                             41            1,515
        Resist        8                            136            2,123
        Vulnerable    3                            132              701

    and three worked cases, every one losing printed mechanics:

        m806    printed  Immune disease, fear, sleep   was  ['fear']
        m1032   printed  Immune disease, fear, sleep   was  ['fear']
        m1497   printed  Immune disease, poison        was  []

    `m806`'s aura reads *"allies in the aura are immune to fear"*, so the
    capture was that sentence's tail -- which happens to contain `fear`,
    an on-vocabulary immunity -- and **disease and sleep were simply
    gone**. No off-vocabulary walk could ever have named it. `m1497`'s
    prose ends in a semicolon, so it captured nothing and lost both of
    its printed immunities. `m731` has no stat line at all and came out
    `[")"]`, which was the only visible one of the four. #1659.

    **The `stop` search below is deliberately left case-insensitive.**
    It bounds an already-located clause rather than finding one, so its
    first-match rule is not a hazard the same way, and tightening it
    would move where captures *end* -- a separate change with its own
    measurement owed.
    """
    import re as _re

    hit = _re.search(rf"\b{label}\b\s*(.+)", text)
    if not hit:
        return ""
    rest = hit.group(1).split("\n")[0]
    others = [w for w in _STAT_LABELS if w.lower() != label.lower()]
    stop = _re.search(
        r"\b(?:" + "|".join(_re.escape(w) for w in others) + r")\b", rest, _re.I)
    return rest[: stop.start()] if stop else rest


#: Printed spellings that mean a token the engine already names.
#:
#: Written here rather than tolerated in the reader, because this column's
#: destination is a **closed vocabulary** (`#1659`) -- a reader that
#: forgives four spellings is four readers. Two of these are source typos
#: and are kept as typos: correcting the page is not this importer's job,
#: recognising it is.
#:
#: Measured off the rebuilt column, with counts:
#:
#:     gaze effects   15    the keyword plus a noun
#:     knocked prone   2    the condition plus a verb
#:     slow            1    the condition's stem
#:     stun            1    the condition's stem
#:     ilusion         1    a source typo
#:     pertrification  1    a source typo
#:
#: ~20 rows, and they are the cheapest half of what the capture bound
#: left behind. #1659.
_IMMUNE_SPELLINGS = {
    "gaze effects": "gaze",
    "knocked prone": "prone",
    "slow": "slowed",
    "stun": "stunned",
    "ilusion": "illusion",
    "pertrification": "petrification",
}


def _DAMAGE_TYPES() -> frozenset[str]:
    """Every damage type the engine has a name for."""
    from combat_engine.engine.types import DamageType

    return frozenset(d.value for d in DamageType)

def _later_stats(m: Monster, body: str) -> None:
    table = re.search(r'<table class="bodytable">(.*?)</table>', body, re.S)
    if table:
        _numbers(m, table.group(1))


def _earlier_stats(m: Monster, body: str) -> None:
    """The first `<p class="flavor">` holds everything in this dialect."""
    for cls, para in paragraphs(body):
        if "flavor" in cls and "alt" not in cls and re.search(r"<b>\s*HP\s*</b>", para, re.I):
            _numbers(m, para)
            return
    _numbers(m, body)


#: The six words a stat block prints for alignment, longest form first.
#:
#: **Not matched as "the rest of the line".** The block runs
#: `Alignment evil Languages Common` together, so the `Senses` treatment --
#: take the tail -- would store the languages too, which is what the first
#: draft of this did.
#:
#: **`any` is the sixth and was missed.** 59 entries print `Alignment Any`,
#: and leaving it out stored `""` for all of them, conflating "its alignment
#: is not fixed" with "the page prints none" -- the distinction a row asking
#: *"is this creature evil"* must not lose.
#:
#: **The order is NOT load-bearing**, and the plant proving that is worth
#: more than the comment it replaced. A first draft called the longest-first
#: ordering "the whole correctness of this pattern" because `evil` is a
#: suffix of `chaotic evil`; moving `evil` to the front changes nothing. The
#: alternation is anchored immediately after the label, so at that one
#: position `evil` fails against the text `chaotic evil` and the longer
#: branch is tried. Only a **prefix** could shadow, and none of the six is
#: one.
_ALIGNMENT = re.compile(
    r"\bAlignment\b\s*:?\s*"
    r"(lawful good|chaotic evil|unaligned|good|evil|any)\b",
    re.I,
)


def _alignment(m: Monster, body: str) -> None:
    """The printed alignment word, read off the whole stat block. #1421.

    **Here and not in `_numbers`, which is where it was written first and
    where it could never have worked.** `_numbers` is handed one region --
    the `bodytable` in the later dialect, the HP paragraph in the earlier
    one -- and the alignment sits in neither: it shares a paragraph with
    Languages, Skills and the ability scores. So the pattern matched
    perfectly against the whole document in a harness and found nothing at
    all in the pipeline, and a rebuild wrote `''` to every one of 3,142
    rows while every narrow proof passed.

    That is the lesson rather than the bug: a parser proof has to be fed the
    text the caller really passes, not the document the text came from.
    """
    found = _ALIGNMENT.search(text(body))
    if found:
        m.alignment = found.group(1).lower()


#: `<b>Some Aura</b> aura 1; enemies that begin their turns adjacent ...` --
#: the earlier dialect's aura trait, which is **not** an ability paragraph.
#: Keyed on the `aura <digit>` shape rather than on position, because the same
#: paragraph carries initiative, senses, HP and bloodied in whatever order the
#: page used. The name is a bare `<b>`, like every other label in that block.
#: The parenthesised group between the name and `aura` is the trait's
#: **keyword**, and omitting it from this pattern cost 78 of the 290: the
#: first version required `</b>` to be followed directly by `aura`, so every
#: `<b>Despair</b> (Fear) aura 5` went unmatched. It is matched rather than
#: skipped over because `_one_ability` harvests keywords out of exactly this
#: tail, so including it in the segment hands the trait its keyword for free.
_AURA_LINE = re.compile(
    r"<b>\s*(?P<name>[^<>]{2,60}?)\s*</b>"
    r"\s*(?:\([^()<>]{1,60}\))?"
    r"\s*(?P<body>aura\s+\d[^<]*)", re.I
)


def _earlier_auras(m: Monster, body: str) -> None:
    """The aura trait, which in this dialect no amount of sectioning can reach.

    **`_abilities` iterates `<p class="flavor alt">`, one paragraph per
    ability, and an earlier-dialect aura trait is not one of those.** It is a
    `<br/>`-separated line *inside* the stat-block paragraph, sitting between
    the senses line and HP:

        <p class="flavor"><b>Initiative</b> +10   <b>Perception</b> +14; ...<br/>
        <b>Some Aura</b> aura 1; enemies that begin their turns adjacent
        to the creature take 5 damage.<br/>
        <b>HP</b> 129; <b>Bloodied</b> 64<br/>

    So the text never enters the loop that makes abilities, and the issue's
    first guess -- that the trait *section* parse was at fault -- could not
    have been fixed where it was looking. `m81` is the case: two of its four
    traits import and the aura one does not. Measured, #561:

        dialect   print an aura   no aura row   miss rate
        earlier        294            290          98.6%
        later           21              3            14%

    The later dialect files the aura under a real `Traits` heading as a
    `flavor alt` paragraph, which is why 18 of its 21 already worked. This
    reader is therefore scoped to the earlier dialect and the remaining 3
    later-dialect misses are a different fault, deliberately not folded in.

    **Appended, never inserted, and that is load-bearing.**
    `build.py` forms the ref from the index -- `f"{m.ref_id}a{a.index}"` --
    so putting the aura at its printed position (before the actions) would
    renumber every later ability on all 290 creatures. 1,207 of the 1,212
    existing refs on those creatures are already named in hand-written
    `content/` rows, so that would silently repoint 1,207 rows onto
    different cards with nothing raising. The printed order is lost in the
    ref instead, which costs nothing: nothing reads order off the index, and
    `section` already records what the row is.

    Called from `parse` **before** the `rules_text` loop, so the unscrubbed
    text and the name scrub are inherited rather than reimplemented.
    """
    for cls, para in paragraphs(body):
        if "flavor" not in cls or "alt" in cls:
            continue
        if not re.search(r"<b>\s*HP\s*</b>", para, re.I):
            continue
        # Only the first such paragraph is the stat block's; `_earlier_stats`
        # returns on the same test for the same reason.
        taken = {a.name for a in m.abilities}
        for segment in re.split(r"<br\s*/?>", para):
            hit = _AURA_LINE.search(segment)
            if hit is None:
                continue
            spec = text(hit.group("body")).strip()
            ability = _one_ability(segment, len(m.abilities), "trait")
            if ability is None or not spec or ability.name in taken:
                continue
            # `_one_ability` reads the action and usage words off the tail and
            # finds none here, so a trait falls to "none"/"none" -- which is
            # what an always-on aura is. Set explicitly all the same, because
            # inheriting the right answer by accident is how a reader comes to
            # believe the wrong thing about it later.
            ability.section = "trait"
            ability.action = "none"
            ability.usage = "none"
            ability.spec = spec
            m.abilities.append(ability)
            taken.add(ability.name)
        return


def _scores(m: Monster, body: str) -> None:
    flat = text(body)
    for ability in ("Str", "Con", "Dex", "Int", "Wis", "Cha"):
        hit = re.search(rf"\b{ability}\b\s*(\d+)", flat)
        if hit:
            m.scores[ability.lower()] = int(hit.group(1))


# --------------------------------------------------------------------------
# Abilities
# --------------------------------------------------------------------------

_USAGES = ("at-will", "encounter", "recharge", "daily")

#: `Recharge <img src="images/symbol/5a.gif">` -- the die faces as a picture,
#: with the threshold in the filename. Allows tags between the word and the
#: image, because the later dialect sometimes closes a `<b>` in between.
_RECHARGE_GLYPH = re.compile(
    r"recharge\s*(?:<[^>]*>\s*)*?<img[^>]*?/symbol/(\d)", re.I
)

#: `Recharge 5`, `Recharge on a 6`. **The digit must follow the word**, which
#: is the whole fix here: the pattern was `recharge\D*(\d)`, and `\D*` crosses
#: a whole sentence -- so "recharges when the aura is aura 1" parsed as
#: `recharge=1`, which on a d6 is *every turn*, and "recharges when it drops
#: to 0 hit points" parsed as `recharge=0`, which `actions.recharge` skips so
#: the power never returned. 81 rows were reading a digit out of their own
#: condition's prose. #335.
_RECHARGE_DIGIT = re.compile(r"recharge\s*(?:on\s+(?:a\s+)?)?(\d)\b", re.I)
_ACTIONS = (
    "standard", "move", "minor", "free", "immediate interrupt",
    "immediate reaction", "opportunity", "no action",
)  # fmt: skip

_SECTIONS = {
    "standard actions": "standard",
    "move actions": "move",
    "minor actions": "minor",
    "free actions": "free",
    "triggered actions": "triggered",
    "traits": "trait",
    "skills": None,
}


def _abilities(m: Monster, body: str) -> None:
    """Every `<p class="flavor alt">` names an ability; the indents follow it."""
    section = "standard" if m.dialect == "earlier" else "trait"
    marks = [(off, _SECTIONS.get(t.lower().strip(), section)) for lvl, t, off in headings(body)
             if lvl == 2]

    index = 0
    for match in re.finditer(r'<p class="flavor alt">(.*?)(?=<p |<h2|<br|$)', body, re.S):
        head = match.group(1)
        if _is_footer(head):
            continue
        for off, name in marks:
            if off < match.start() and name:
                section = name
        # **A bolded label ending in a colon is a clause of the ability
        # above, not the start of a new one.** The earlier dialect splits
        # abilities on bold headings, so a card's own colon-ended label --
        # the one introducing its secondary attack -- read to the splitter
        # as its own ability, which left the parent incomplete *and* gave
        # the creature a standard at-will it does not have. `m4756a2` is
        # the case: it promises "on a hit, <it> makes a secondary attack
        # against the same target" and the line that attack rolls on was
        # filed as `m4756a3`.
        #
        # **Folded, not dropped.** Returning early without the text would
        # lose the payoff and leave the parent incomplete, which is the
        # worse half of #485 rather than a fix for it.
        #
        # The colon is an exact discriminator, which #485's "1 of 13,432"
        # already implied: no real ability name ends in one. Measured before
        # landing -- names ending in a colon go 2 -> 0 and `monster_power`
        # drops by exactly the one row.
        if _is_clause_heading(head) and m.abilities:
            tail = _ability_spec(body, match.end(), head, m.abilities[-1])
            if tail:
                parent = m.abilities[-1]
                parent.spec = f"{parent.spec.rstrip()} {tail.lstrip()}".strip()
            continue

        ability = _one_ability(head, index, section)
        if ability is None:
            continue
        ability.spec = _ability_spec(body, match.end(), head, ability)
        if ability.spec or ability.name:
            m.abilities.append(ability)
            index += 1


def _is_clause_heading(head: str) -> bool:
    """A bolded label ending in a colon: a clause, not an ability. #485.

    `_one_ability` reads `<b>…</b>` as the name, so the earlier dialect's
    bold-heading split cannot tell an ability from a labelled clause inside
    one. The colon is what the pages use for the second and nothing for the
    first.
    """
    name = re.search(r"<b>(.*?)</b>", head, re.S)
    return bool(name) and text(name.group(1)).strip().endswith(":")


def _is_footer(head: str) -> bool:
    """The stat block's closing paragraphs reuse the same class."""
    flat = text(head).lower()
    return any(
        flat.startswith(w)
        for w in ("alignment", "skills", "equipment", "str ", "published", "description")
    )


def _one_ability(head: str, index: int, section: str) -> Ability | None:
    name = re.search(r"<b>(.*?)</b>", head, re.S)
    if not name:
        return None
    a = Ability(index=index, section=section)
    a.name = text(name.group(1)).strip()

    flat = text(head)
    after = flat[flat.find(a.name) + len(a.name):] if a.name in flat else flat
    low = after.lower()

    # "(standard, at-will)" in the earlier dialect; separate bold words in the
    # later one. Reading the whole tail covers both.
    for action in _ACTIONS:
        if action in low:
            a.action = action
            break
    else:
        a.action = {"trait": "none", "triggered": "free"}.get(section, section)
    for usage in _USAGES:
        if usage in low:
            a.usage = usage
            break
    else:
        a.usage = "none" if section == "trait" else "at-will"
    # **The threshold is a picture, and `text()` throws it away.** The
    # compendium prints "Recharge" followed by an `<img>` of the die faces,
    # and the filename is the number: `images/symbol/5a.gif` is "recharge on
    # a 5 or 6". 2,521 of those glyphs are in `Monster.Txt`. Read off `head`,
    # which is raw HTML, because `low` is the scrubbed text and the picture
    # is gone by then -- which is why this looked like a card that printed no
    # threshold rather than one this parser could not see.
    #
    # It matters more than a missing number usually would: the ETL supplied
    # **6** for every one of them, and 6 is 16% of the printed thresholds.
    # The commonest is 5, by four to one, so ~1,500 monster powers were
    # coming back one turn in six where the page says two. #335.
    glyph = _RECHARGE_GLYPH.search(head)
    printed = _RECHARGE_DIGIT.search(low)
    if glyph:
        a.recharge = int(glyph.group(1))
    elif printed:
        a.recharge = int(printed.group(1))
    elif "recharge" in low:
        # **A conditional recharge stores NULL, not 6.** "Recharge when
        # first bloodied" prints no die at all, and `etl/CLAUDE.md` is
        # explicit: *"Parse, or store nothing. A number you cannot read is
        # `NULL`, not a guess."* Storing 6 said "and it also comes back on a
        # natural 6", which no card says -- for **440** of them.
        #
        # **The balance worry this branch used to carry is void, and that is
        # why it can land now.** It read "a conditional recharge that parses
        # to no die never comes back, which moves what ~1,000 monsters can
        # do". Nothing in `src/combat_engine/` reads this column: a content
        # row declares its own `recharge=` and `actions.recharge` reads the
        # header. The **only** reader is `scripts/cards.py`, and `#449`
        # already set all 440 content rows to the 0 their cards print. So
        # NULL here cannot change what any monster does -- it changes what
        # one instrument compares against.
        #
        # `cards._recharge_fault` handles it by construction: it returns no
        # fault when the printed value is falsy, which is honest, because a
        # card with no die has no threshold to disagree with.
        #
        # **One card prints both** and must keep its die: `m4356a2` reads
        # "recharge 6, or recharges when <it> takes cold or fire damage".
        # It never reaches here -- `_RECHARGE_DIGIT` matches the 6 in the
        # branch above -- which is what makes "has a condition" not mean
        # "has no die". #488.
        a.recharge = None

    words: list[str] = []
    for group in re.findall(r"\(([^)]*)\)", after):
        for word in group.split(","):
            cleaned = word.strip().lower()
            if cleaned and cleaned not in _ACTIONS and cleaned not in _USAGES:
                words.append(cleaned)
    a.keywords = tuple(dict.fromkeys(words))
    return a


def _ability_spec(body: str, start: int, head: str, a: Ability) -> str:
    """The mechanical lines under one ability, with its name taken out."""
    chunk = body[start:]
    stop = re.search(r'<p class="flavor alt"|<h2', chunk)
    if stop:
        chunk = chunk[: stop.start()]

    lines: list[str] = []
    first = text(head)
    if a.name and first.startswith(a.name):
        first = first[len(a.name):].strip()
    first = first.strip(" -♦")
    if first:
        lines.append(first)

    for cls, para in paragraphs("<p>" + chunk if not chunk.lstrip().startswith("<p") else chunk):
        if "publishedIn" in cls:
            continue
        pair = labelled(para)
        line = f"{pair[0]}: {pair[1]}" if pair else text(para)
        if line.strip():
            lines.append(line.strip())
    return _unglue(_drop_stray_attack_line("\n".join(lines).strip()))


#: A leading attack-line run closed by a **double period**, ahead of the
#: effect text it does not belong to.
#:
#: The seam is in the compendium, not in our parsing. `m1092`'s page reads,
#: verbatim:
#:
#:     Flailing Branch (standard, at-will)
#:     Reach 2; +17 vs AC; 2d8+6 damage.
#:     Whipping Branches (standard, at-will)
#:     +15 vs ; 2d6+5 damage.. Make up to four flailing branch attacks ...
#:
#: so the second ability carries an attack line with **no defence** and a
#: `..` before the effect that tells you to make four of the first one.
#: `+15 / 2d6+5` matches neither ability. #765.
_STRAY_LINE = re.compile(
    r"""^(?P<keep>(?:\([^\n]*\n)?)         # the action parenthetical LINE, kept
    [ \t]*
    (?:[^.;\n]*;[ \t]*)?                    # a "Reach 2; " prefix inside the run
    \+\d+[ \t]*vs\.?[ \t]*[A-Za-z]+[ \t]*;  # the bonus and a NAMED defence
    [^.\n]{0,60}?damage\.\.[ \t]*           # through "damage" and the seam
    """,
    re.X,
)

#: A made-up attack roll the import pastes in front of a card's own words.
#: Two shapes, and both have **no defence** and end on a full stop too many:
#:
#:     +12 vs ; 2d6+5 damage.. The m959 makes two slam attacks.
#:     +1 vs  or  (whichever is lower); . Make two basic melee attacks.
#:
#: The extra full stop is the mark of a paste. A real attack that lost its
#: defence's name has none, because its damage runs on into the card's own
#: sentence: `+12 vs  or  (whichever is lower); 1d8+5 damage, and the target
#: is dazed` (`m4244a2`). #612.
_PASTED_ROLL = re.compile(
    r"""\+[ \t]*\d+[ \t]+vs\.?[ \t]*
    (?:or[ \t]*\(whichever[ ]is[ ]lower\)[ \t]*)?;[ \t]*
    (?:\d+d\d+(?:[ \t]*[+-][ \t]*\d+)?[ \t]+damage\.)?[ \t]*
    \.[ \t]*(?=[^\s.])                     # the extra full stop, then words
    """,
    re.X,
)

#: Two rows that carry the paste and keep it, so `build._malformed_attack`
#: still refuses the creature. With the paste gone there would be nothing on
#: the card to say that something is missing:
#:
#: * `m2340a1` -- its **Secondary Attack** has no roll, and `m2338a1` and
#:   `m2351a1`, the same card on two other creatures, print theirs.
#: * `m2346a1` -- blinds every enemy near it and points to no other power, so
#:   it may have had a roll of its own.
#:
#: Take one out of here when a printed page settles it. #612.
_KEEPS_ITS_BLANK_ROLL = frozenset({"m2340a1", "m2346a1"})


def _drop_pasted_roll(spec: str) -> str:
    """Take the import's made-up roll out, and nothing else. #612.

    These cards print no roll because they point to a power that has one.
    Camille, 2026-12-23:

    > *"There is no problem with these, and it makes me concerned that others
    > of the same pattern were excluded. The reason that these have no attack
    > roll is because they direct to another power which does."*

    What stands in front of the roll is the card's own and stays: "Close
    burst 5;", "Ranged 10; targets two allies ...;", "Grabbed target only;".
    """
    return _PASTED_ROLL.sub("", spec, count=1)


#: What must follow the seam for the run ahead of it to be stray: **prose
#: carrying no damage of its own**.
#:
#: Two tests, and the second was found by a rebuild rather than by reading.
#: Prose, so the five rows whose seam has nothing after it keep the line
#: that *is* their attack. And no dice expression anywhere in the
#: remainder, because a remainder with damage in it means the `..` is
#: separating a **Hit line from an Effect line** rather than junk from
#: text -- which is exactly `m1937a1`:
#:
#:     Targets a creature grabbed by <a creature>; +15 vs AC; 2d6+5
#:     damage.. <the creature> shifts up to 3 squares before or after the
#:     attack, pulling the target with it; 1d10 + 5 necrotic damage (no
#:     attack roll required).
#:
#: Both halves are real there. `cards.py` caught it when a version without
#: this test stripped the Hit line: *"m1937a1 damage 2d6 but the card
#: prints 1d10"*.
#:
#: **It is the only one of the eleven whose remainder carries damage**, and
#: the only one whose leading run is genuine, so the test separates them
#: exactly.
_AFTER_SEAM = re.compile(r"^\s*(?!\d)[A-Za-z]")

#: A damage expression anywhere in the remainder. See `_AFTER_SEAM`.
_OWN_DAMAGE = re.compile(r"\d+d\d+")


def _drop_stray_attack_line(spec: str) -> str:
    """Drop a leading attack line that belongs to no ability. #765.

    **A NAMED defence only.** The same run with a *blank* defence is
    `_drop_pasted_roll`'s, which tells a paste from a real attack that lost
    its defence by a mark this pattern does not ask for. #612.

    **Measured before writing it.** 75 of 13,459 specs open with the run;
    11 have a named defence and are stray, 57 have a blank one and are
    `_drop_pasted_roll`'s, and 7 are neither -- the 7 being what makes this a rule rather
    than a `sub`:

    * **five have nothing after the seam at all** -- `m3554a0` is
      `"+9 vs Reflex; 1d8 + 2 necrotic damage.."` and that *is* the row's
      whole attack line, with a stray trailing dot. Stripping it would leave
      an empty spec and lose the only mechanics the card has.
    * **three are followed by a bare damage expression** -- `m2085a1`'s
      remainder is `"1d8 + 5 damage."`. Those rolls are blank ones, so
      `_drop_pasted_roll` takes them and leaves the card's own damage.
    * **one is followed by a second attack line** -- `m1124a3` continues
      `"+9 vs. Armor Class, two attacks; 1d10 + 4 damage"`, so both runs are
      real.

    Hence `_AFTER_SEAM`: strip only when what follows begins a sentence.

    **All 11 delegate**, every one to `vs AC` -- "makes two warhammer
    attacks", "make a melee basic attack against two separate targets",
    "makes a bite attack and a m1454a6 attack" -- so the row has no line of
    its own to roll and the run ahead of it belongs to nobody. That is the
    whole argument for dropping it.

    The action parenthetical is kept, which the first draft of this dropped:
    `(standard, at-will) Weapon` carries the usage and the keyword and is
    the half of the head that is real.

    **And it is matched unclosed**, which the first pattern was not.
    `m876a1` and `m1499a1` open `"(standard, recharge"` with no closing
    bracket -- the glyph that followed it is an image `text()` drops -- so a
    a closed-bracket pattern could never match their head and both were
    missed. Both
    delegate ("makes a greatclub attack"), so both are stray. 66 -> 68.

    **The prefix bound is structural, not a character count, and the first
    one was a character count.** It allowed 40 characters before the `+N`,
    which `m1937a1` overruns -- its clause is "Targets a creature grabbed
    by <a named creature>; " -- so that row kept its stray line. Worse, the
    bound was *name-length dependent*: this function runs during extraction,
    **before** `_cross_reference` swaps names for refs, so how much text
    sits in front of the `+N` depends on how long the printed name is. A
    pattern whose behaviour varies with a name is not a pattern anybody can
    reason about. `[^.;\n]*;` instead: any one clause with no sentence end
    in it.

    `m2346a1` stays spared and is the reason the prefix allows only one
    semicolon clause: its head is
    `"Close burst 1; targets enemies; +14 vs ; 4d8+5 damage.."` and the
    range and target line are **real**. Its roll is a blank one, kept on
    purpose: see `_KEEPS_ITS_BLANK_ROLL`.

    **A trailing `..` is a different artefact and is left alone.** 41 specs
    end a sentence with one -- `"(save ends).."`, `"its next turn.."` -- and
    this pattern is anchored at the start precisely so it cannot reach them.
    """
    found = _STRAY_LINE.match(spec)
    if found is None:
        return spec
    rest = spec[found.end():]
    if not _AFTER_SEAM.match(rest) or _OWN_DAMAGE.search(rest):
        return spec
    return found.group("keep") + rest


#: A word run into the list marker that follows it -- `sickness3.` -- which
#: happens when `text()` drops an element boundary the source used to break a
#: numbered list. Three letters minimum, so no ref spelling can match: every
#: prefix in use is one or two letters (`m`, `p`, `i`, `f`, `r`, `rt`, `cf`,
#: `x5_`), and a damage die is `2d10` with the digit leading.
_GLUED_MARKER = re.compile(r"\b([a-z]{3,})(\d+\.)")


def _unglue(spec: str) -> str:
    """Put back the space between a word and the list marker after it.

    **This is a scrub fix, not a tidiness fix.** `scrub` matches on word
    boundaries and there is no boundary between a letter and a digit, so a
    name ending where a marker begins is invisible to it: `m5100a2` printed
    two disease names that survived the swap because the source list came
    out as `Blinding sickness3. Cackle fever4.` -- and both names reached the
    spec an author reads.

    Measured before writing it rather than assumed: **3 occurrences in 2
    specs** across every monster and power spec in the corpus. A first
    pattern said 674 and was wrong -- it was matching `the m43.`, a ref at
    the end of a sentence, which is the overwhelming majority of
    letter-then-digit in this text and exactly what must not be touched.

    The root cause is a step further out: `text()` drops an element without
    leaving whitespace where the markup was. Fixing it there would be the
    real repair and would touch every extraction, so this handles the one
    shape that is known to break a swap. #504.
    """
    return _GLUED_MARKER.sub(r"\1 \2", spec)
