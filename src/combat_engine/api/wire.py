"""The boundary where ids become names.

The engine holds `m145` and entity 7. A player wants to read a name and "the
second one". Both translations happen here and nowhere else, which is what
keeps a publisher's prose out of the engine rather than merely out of sight.

Two separate jobs:

* **Wire ids.** Entity numbers are an implementation detail and change if the
  spawn order does, so the page is given `pc_1` and `npc_3` instead. They are
  assigned by placement, which exists before initiative is rolled and does
  not move when it is.
* **Labels.** `localization/names.json` is built from your own copy of the
  compendium and is not committed. With it, `m145` reads as its printed name.
  Without it -- a fresh clone, or a hosted deployment with `CE_NAMES=off` --
  the label is the neutral id, and the game is entirely playable that way.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from functools import lru_cache

from combat_engine import chargen
from combat_engine.db import localisation
from combat_engine.engine import Ident, Side, Team, World
from combat_engine.engine.components import Barrier, Trap
from combat_engine.engine.zones import Zone


def names_enabled() -> bool:
    """Off in a hosted deployment, which then never serves a printed name."""
    return os.environ.get("CE_NAMES", "on").lower() not in ("off", "0", "false", "no")


def printed_name(ref: str) -> str:
    """The printed name of `ref`, or `""` when there is none to show.

    `""` with names off, with no localisation on this machine, and for a ref it
    does not hold -- so a caller with words of its own keeps them. #1945.
    """
    if not names_enabled():
        return ""
    return (localisation().get(ref) or {}).get("name") or ""


def printed_rules(ref: str) -> str:
    """The printed rules of `ref`, an item's block, or `""` when there are none to show."""
    if not names_enabled():
        return ""
    return (localisation().get(ref) or {}).get("rules_text") or ""


#: An item block's ref: the item, then `p` for a Power or `x` for a Property,
#: then which one. `i3152p1`, `i678x2`. The item's own ref is the first group
#: and is where the printed name lives -- see `Wire.item`.
_ITEM_BLOCK = re.compile(r"^(i\d+)[px]\d+$")

#: The row a race's own rules hang on, which has no name of its own.
_RACE_ROW = re.compile(r"^rt:(r\d+)-origin$")

#: One choice a printed card gives, written as a row of its own. The card's name is its name.
_CHOICE = re.compile(r"^((?:p|f)\d+)(?:c\d+|[a-z])$")
#: An action a power gives while it lasts, a row of its own: `p1:push`. #2387.
_PART = re.compile(r"^([pim]\d+(?:[apx]\d+)?):([a-z]+)$")

#: A ref sitting inside a line of printed text. Anchored on word
#: boundaries so a ref is not found inside an ordinary word, and it takes
#: the `x_` prefix the ETL puts on a cross-reference it could not resolve --
#: `x_m6564` is the case #895 was filed for.
_REF_IN_TEXT = re.compile(
    r"\b(?:x_)?[pmifrw]\d+[a-z]*\d*\b|\bcf:[\w-]+|\brt:[\w:-]+"
)

#: The words an item's printed name uses to mean "whatever this is laid on".
#: `Wire.item` replaces one of these, at **either end** of the name, with the
#: base weapon's own word, and leaves every other noun alone.
#:
#: Re-measured over all 1,016 items in the four categories, because the first
#: census counted only the leading position and so sized the feature at 15:
#:
#:     leading    weapon 14   blade  1
#:     trailing   weapon 186  blade 17
#:
#: Both trailing words are singular, so there is no plural form to get wrong.
#: #346.
_GENERIC_WEAPON_WORDS = frozenset({"weapon", "blade"})

#: The same for a suit of armour or a shield, whose base word comes off
#: `armour.type` rather than `Weapon.slug`. Counted the same way:
#:
#:     leading    armor 16   shield 8
#:     trailing   armor 155  shield 37
#:
#: **Plural forms included here and not above.** The page files shields as
#: `Light Shields`, so a name can end on the plural where no weapon name
#: does; the substituted word is singular either way, because a character
#: carries one. #346, #452.
_GENERIC_ARMOUR_WORDS = frozenset({"armor", "armour", "shield", "shields"})

#: Every word that can stand in for "whatever this is laid on".
#:
#: One set rather than one per category, and that is checked rather than
#: assumed: **no item in a weapon category uses an armour word at either end
#: of its name, and none in an armour or shield category uses a weapon
#: word** -- 0 of 1,016, asserted by `drivers.item_base_name`. So the union
#: cannot rename across categories, and the caller's `slug` is what decides
#: which base is substituted anyway.
_GENERIC_BASE_WORDS = _GENERIC_WEAPON_WORDS | _GENERIC_ARMOUR_WORDS

#: Punctuation a printed name can end on, for the trailing-word test.
#: `U+2019` is the typographic apostrophe the compendium prints, and it
#: is written as an escape below because `ruff` refuses that character
#: inline -- RUF001 in a string, RUF003 in a comment about the string.
_TRAILING_PUNCTUATION = ",.'\u2019"


def _titled(slug: str) -> str:
    """A weapon's slug as a display word: `holy-symbol` -> `Holy Symbol`.

    **Every word, not just the first.** The leading-word substitution used
    to do `slug[:1].upper() + slug[1:]` on the already-dehyphenated string,
    which reads `Holy symbol` for the 40 holy symbols and `Hand crossbow`
    for the hand crossbows. Two of the base weapons a magic item is dealt on
    are two words, so this was wrong more often than the single-word case
    made it look.
    """
    return " ".join(w[:1].upper() + w[1:] for w in slug.replace("-", " ").split())


def item_of(ref: str) -> str:
    """The item a block belongs to, or `""` if this is not a block ref.

    Public because `render` needs it to find which weapon the item was laid
    on, and the alternative was a second copy of the pattern over there.
    """
    found = _ITEM_BLOCK.match(ref)
    return found.group(1) if found else ""


@dataclass
class Wire:
    """One encounter's translation table, both ways."""

    to_wire: dict[int, str] = field(default_factory=dict)
    #: The gates and walls among them, which break and do not die. Kept here because one
    #: is off the board before its last lines are told.
    built: set[int] = field(default_factory=set)
    to_eid: dict[str, int] = field(default_factory=dict)
    labels: dict[str, str] = field(default_factory=dict)
    #: `labels` in the possessive, read from the localisation rather than built
    #: with `+ "'s"`. See `possessive`.
    possessives: dict[str, str] = field(default_factory=dict)
    #: The class of each hero the player named, by wire id.
    callings: dict[str, str] = field(default_factory=dict)
    zones: dict[int, str] = field(default_factory=dict)
    things: dict[int, str] = field(default_factory=dict)
    show_names: bool = True

    @classmethod
    def of(cls, world: World) -> Wire:
        w = cls(show_names=names_enabled())
        table = localisation() if w.show_names else {}
        counts: dict[str, int] = {}
        for eid, ident in _creatures(world):
            side = world.get(eid, Side)
            prefix = "pc" if side and side.team is Team.PC else "npc"
            counts[prefix] = counts.get(prefix, 0) + 1
            wid = f"{prefix}_{counts[prefix]}"
            w.to_wire[eid] = wid
            if world.get(eid, Barrier) is not None:
                w.built.add(eid)
            w.to_eid[wid] = eid
            w.labels[wid] = w._label(ident, table, counts)
            w.possessives[wid] = w._possessive(ident, table, w.labels[wid])
        for eid, _zone in world.each(Zone):
            w.zones[eid] = f"zone_{eid}"
        return w

    def _label(self, ident: Ident, table: dict, counts: dict) -> str:
        """What to call this creature on screen.

        Falls back to the id, which is not a placeholder -- it is the neutral
        name, and playing with it is the supported hosted mode.
        """
        if not self.show_names:
            # A hosted deployment serves ids, and that includes the ones the
            # engine names itself -- "Fighter" is not a leak, but the mode is
            # meant to be checkable, and "everything is an id" is checkable.
            return f"{ident.ref} {ident.tag}" if ident.tag else ident.ref
        entry = table.get(ident.ref) or {}
        name = entry.get("name") or self._summoned(ident.ref) or _plain(ident.ref)
        return f"{name} {ident.tag}" if ident.tag else name

    def _summoned(self, ref: str) -> str:
        """A creature with no page of its own, by the power that called it. #2789."""
        head, _, tail = ref.rpartition(":")
        said = self.power(head) if head and tail == "summon" else ""
        return "" if said == head else re.sub(r"^(?:Summon|Call) ", "", said)

    def _possessive(self, ident: Ident, table: dict, shown: str) -> str:
        """`<label>'s`, from the localisation when it has one.

        **The rule is wrong once in twelve**, and this is where that was being
        paid: a name ending in `s` or `z` takes a bare apostrophe, 8% of names
        do, and seven call sites in `render.py` were each building `+ "'s"` by
        hand. #350.

        Falls back to the rule, because a stored form is only available for the
        namespaces `build._INFLECT` asks for -- and because a tagged creature
        ("<name> B") has no entry of its own under that label.
        """
        from combat_engine.etl.sanitise import possessive as by_rule

        entry = table.get(ident.ref) or {}
        stored = (entry.get("possessive") or "").strip()
        if stored and not ident.tag:
            return stored
        # **A tagged creature takes the rule, not the stored form.** The tag goes
        # outside the name -- "<name> B" -- so the apostrophe belongs after the
        # tag, and the stored possessive is the wrong string to build from. The
        # first version tried to undo it with `rstrip("'s")`, which strips a
        # character *set* and turned a name ending in s into one that did not.
        return by_rule(shown)

    def call(self, eid: int, name: str) -> None:
        """A name the player gave their own hero. Names off still shows the id."""
        wid = self.id(eid)
        if wid and name.strip() and self.show_names:
            self.callings[wid] = self.labels[wid]
            self.known_as(eid, name.strip())

    def known_as(self, eid: int, name: str) -> None:
        """What an adventure calls a creature, or a gate nobody can attack. Names off still
        shows the id."""
        wid = self.id(eid) or self.thing(eid)
        if wid and self.show_names:
            self.labels[wid] = name
            # The table's own form belongs to the printed name.
            self.possessives.pop(wid, None)

    # -- lookups ------------------------------------------------------------

    def id(self, eid: int | None) -> str | None:
        return self.to_wire.get(eid) if eid is not None else None

    def eid(self, wid: str | None) -> int | None:
        return self.to_eid.get(wid) if wid else None

    def label(self, eid: int | None) -> str:
        wid = self.id(eid)
        return self.labels.get(wid, wid or "?")

    def possessive(self, eid: int | None) -> str:
        """What `label` returns, in the possessive. One place, not seven."""
        from combat_engine.etl.sanitise import possessive as by_rule

        wid = self.id(eid)
        if wid in self.possessives:
            return self.possessives[wid]
        return by_rule(self.labels.get(wid, wid or "?"))

    def zone(self, eid: int) -> str:
        return self.zones.setdefault(eid, f"zone_{eid}")

    def thing(self, eid: int) -> str:
        """An id for a trap, a piece of scenery or a conjuration.

        Its own namespace, and it has to be: `_creatures` filters on
        `Health` and none of the three has any, so `id()` answers `None`
        for all of them and an `npc_*` id would be a lie about what they
        are.
        """
        return self.things.setdefault(eid, f"thing_{eid}")

    def power(self, ref: str) -> str:
        """A power's name, or its id when there is no localisation.

        **An item's row falls through to `item`**, which knows that the name
        is on the item and not on the block. Done here rather than only at
        the two call sites that know the wielder, so that every reader of
        this method gets a name instead of a ref -- the event log and the
        option label included, which is where `i3152p1` was showing up.
        """
        ref = ref.removesuffix(" aura")  # some rows name their aura so
        if not self.show_names:
            return ref
        entry = localisation().get(ref) or {}
        name = entry.get("name")
        if name:
            return name
        # What being of a race gives, which prints under the race's own name.
        if race := _RACE_ROW.match(ref):
            named = (localisation().get(race[1]) or {}).get("name")
            return f"{named} traits" if named else ref
        if named := _kin(ref):
            return named
        # A row can say after its ref which of its things this is: "p100 cloud".
        first = ref.split(" ")[0].rstrip(":")
        if first != ref and (named := (localisation().get(first) or {}).get("name")):
            return named
        # What is no row is a thing on the board, called what it is.
        if (whole := part_of(ref)) and (named := self.power(whole)) != whole:
            return f"{named}: {ref.rpartition(':')[2]}"
        return self.item(ref) if _ITEM_BLOCK.match(ref) else _plain(ref)

    def in_text(self, text: str) -> str:
        """Every ref inside a line of printed text, resolved to its name.

        `Target(label=)`, `requires_text=` and `trigger=` are handed to the
        page as **raw text**. So the `label=` convention -- the pool is
        whoever holds the thing, the label is what the page prints instead
        of the generic pool string -- worked for a line of ordinary rules
        words and **broke for a line naming a ref**, which is what every
        printed line naming a specific creature or item looks like in this
        repository. `p16660`'s line is the case: "One x_m6564 or one
        weapon".

        **Resolved at display time and never written down, which is the
        whole of why this is safe.** `show_names` is false when there is no
        localisation, so the page then renders exactly the refs it rendered
        before -- and a name has not entered a tracked file to get here.
        The alternative anybody reaching for this would otherwise take is
        spelling the name into the `label=`, which is `#447`'s **top row**:
        text the page renders, shown to a player with no localisation. A
        one-word ordinary name beside its own ref is also the case
        `CLAUDE.md` records the tree-wide search as *not* catching, so there
        would be no gate to catch it either.

        **A ref with no name is left exactly as it was.** Not passed to
        `_plain`, which prettifies and would turn an unresolvable ref into
        something that reads like a name -- the status quo is the honest
        answer for a ref nothing can resolve, and it keeps this change from
        altering any line it cannot improve.

        One mechanism over three fields rather than three fixes, because all
        three reach `render` by the same raw route. #895.
        """
        if not text or not self.show_names:
            return text
        table = localisation()

        def named(hit: re.Match[str]) -> str:
            entry = table.get(hit.group(0)) or {}
            return entry.get("name") or _kin(hit.group(0)) or hit.group(0)

        return _REF_IN_TEXT.sub(named, text)

    def item(self, ref: str, *, slug: str = "") -> str:
        """What to call a magic item's row: the **item's** name, not the block's.

        **An item block has no name of its own.** Measured over the whole
        catalogue: every `i<N>p<M>` / `i<N>x<M>` entry in the localisation
        carries `rules_text` and nothing else, because the compendium prints
        one name on the item and its Properties and Powers underneath. So
        `power()` fell through to `_plain`, which has no rule for this shape
        and returns the ref -- and the page served `i3152p1` as the name of a
        row a player is being offered. That is #342's shape, which this
        repository has now fixed three times: an identifier reaching the page
        around the one boundary that exists to stop it.

        `slug` is the base weapon the item is laid on, and substituting it is
        Camille's rule on #346: a "Weapon of ..." laid on a dagger should read
        "Dagger of ...". Two things make that safe to do here rather than
        anywhere else --

        * the name is read from `localisation()` at display time, so nothing
          printed enters a tracked file either way;
        * `Weapon.slug` is the printed word and is **mechanics** by this
          project's own ruling -- thirty weapon words are in
          `sanitise.RULES_TERMS` and none is in `names.json`.

        **A generic word is replaced at either end, and the trailing case is
        the common one.** This used to replace only a *leading* word, on a
        census that counted 15 of 403 and concluded the feature was those 15.
        That census asked the wrong question: it sorted every other name into
        "not this shape", which is right about `Bracers of ...` -- that is
        what the thing *is* -- and wrong about a name whose generic word
        **trails**. Re-measured across all 1,016 items in the four
        categories:

            leading     39     Weapon 15   Armor 16   Arms 8
            trailing   397     Weapon 203  Armor 155  Arms 37  Implement 2
            neither    580

        and the trailing weapon words are only two, both singular, so there
        is no plural to get wrong: `weapon` 186 and `blade` 17. Camille's
        comment on #346 named both shapes -- *"I'm mostly seeing <weapon
        name> of <enchantment> or <enchantment> <weapon>"* -- and only the
        first was built, which is why 15 of 15 item rows on a dealt
        character's power list still read "... Weapon".

        **Bounded by `slug` rather than by the name.** The substitution
        happens only when the caller found a base weapon this item was
        actually laid on (`Weapon.item == owner`), so a name that merely ends
        in a generic word is never rewritten for a character who is not
        carrying it on a weapon.

        Armour and shields are the other half of #346 and are **not** here --
        155 + 37 of that trailing count is theirs. There is no `armour` table,
        so no equivalent of `Weapon.slug` exists to substitute, and shields
        print light/heavy/barbed which nothing extracts. That half is ETL
        work, it is #452, and it is the prerequisite.
        """
        if not self.show_names:
            return ref
        block = _ITEM_BLOCK.match(ref)
        whole = block.group(1) if block else ref
        entry = localisation().get(whole) or {}
        name = entry.get("name")
        if not name:
            return _plain(ref)
        if not slug:
            return name
        head, _, rest = name.partition(" ")
        if head.lower() in _GENERIC_BASE_WORDS and rest:
            return f"{_titled(slug)} {rest}"
        front, gap, tail = name.rpartition(" ")
        # `strip` because a trailing word can carry punctuation, and the
        # leading branch goes first so a name that is generic at both ends
        # keeps its tail rather than being rewritten twice.
        if gap and tail.strip(_TRAILING_PUNCTUATION).lower() in _GENERIC_BASE_WORDS:
            return f"{front} {_titled(slug)}"
        return name

    def build(self, cls: str, leg: str) -> str:
        """What a build leg is called on the class's page.

        **Resolved here rather than spelled in `chargen`**, which is the whole
        arrangement: the printed name lives in `localization/names.json` and is
        looked up on display, so the repo carries a slug and the page shows the
        book's word.

        Three cases, measured over all 97 legs:

        * **29** name a class-feature sub-option -- the ardent's mantles, the
          battlemind's stances -- and `cf:<cls>-<leg>` is a declared row whose
          printed name is already in the table. Those come back exactly as the
          compendium prints them.
        * **64** carry a hand-written word for the build itself,
          `great-weapon`, `berserker`, `two-blade`. That word is in the repo
          already, so title-casing it reveals nothing the source did not hold.
        * **4** are the artificer's and the seeker's, named `second-<ability>`
          on purpose -- `chargen.BUILDS` says the printed name is prose the
          file may not carry -- so they read as the fork they are.

        With names off, the first case falls back to the slug like everything
        else, because `power` answers the ref and the ref is not a name.
        """
        printed = self.power(f"cf:{cls}-{leg}")
        if printed and not printed.startswith(("cf:", "Cf:")):
            return printed
        # **The fallbacks honour `show_names` too, which they did not.** Every
        # other reader on this class checks it first; these two returned a
        # prettified slug whatever the setting, and four legs whose slug *was*
        # a printed class-feature name were served verbatim under
        # `CE_NAMES=off`. Those four are renamed now (#337), so this is the
        # guard rather than the fix -- the next slug with a printed word in it
        # will not get out through here. #342.
        #
        # Prettifying is a *display* transformation: with names off the answer
        # is the slug exactly as the repo holds it, which is what every other
        # ref-shaped answer looks like.
        if not self.show_names:
            return leg
        if leg.startswith("second-"):
            return f"secondary {leg[len('second-'):]}"
        return leg.replace("-", " ")

    def description(self, ref: str) -> str:
        if not self.show_names:
            return ""
        return (localisation().get(ref) or {}).get("description") or ""

    def printed(self, ref: str) -> dict[str, str]:
        """The power's own mechanical lines, by label: Hit, Miss, Effect.

        What the card shows when somebody hovers a power. It has to be the
        printed rule -- an earlier version put the *flavour* here, so hovering
        a power described the mood it was cast in and never what it did.

        These are the publisher's sentences, so they go through the same door
        as a name: absent with `CE_NAMES=off`, rather than blanked. A hosted
        deployment serving "Hit: " with nothing after it has still decided to
        serve the field.
        """
        if not self.show_names:
            return {}
        if ref in OWN_RULES:
            # The engine's own rows have no compendium page to quote. These
            # are core rules rather than a publisher's prose, but they still
            # go through this door so there is one place a card gets its text.
            return dict(OWN_RULES[ref])
        lines = _spec_lines(ref)
        if not lines and (whole := part_of(ref)):
            # An attack is the card's own, and has its lines. Anything else is in the effect.
            keep = ("attack", "hit", "miss", "effect") if ref.endswith(":attack") else ("effect",)
            return {k: v for k, v in _spec_lines(whole).items() if k in keep}
        return lines

    def refresh(self, world: World) -> None:
        """Pick up anything that arrived mid-fight, such as a conjuration."""
        counts = {"pc": 0, "npc": 0}
        for wid in self.to_wire.values():
            counts[wid.split("_")[0]] = max(
                counts[wid.split("_")[0]], int(wid.split("_")[1])
            )
        table = localisation() if self.show_names else {}
        for eid, ident in _creatures(world):
            if eid in self.to_wire:
                continue
            side = world.get(eid, Side)
            prefix = "pc" if side and side.team is Team.PC else "npc"
            counts[prefix] += 1
            wid = f"{prefix}_{counts[prefix]}"
            self.to_wire[eid] = wid
            if world.get(eid, Barrier) is not None:
                self.built.add(eid)
            self.to_eid[wid] = eid
            self.labels[wid] = self._label(ident, table, counts)


@lru_cache(maxsize=1)
def _foes() -> dict[str, str]:
    """Every monster's ref by its name in small letters, the lowest level first."""
    from combat_engine.db import game

    rows = game().execute("SELECT ref FROM monster ORDER BY level DESC, ref").fetchall()
    names = localisation()
    return {name.lower(): row["ref"] for row in rows
            if (name := (names.get(row["ref"]) or {}).get("name"))}


def foe_named(word: str) -> str:
    """The monster a player typed, by name or by ref. #2171.

    Raises `ValueError` for a word that is neither, with a few names like it.
    """
    from combat_engine.db import game

    word = word.strip()
    if game().execute("SELECT 1 FROM monster WHERE ref = ?", (word,)).fetchone():
        return word
    known = _foes() if names_enabled() else {}
    if found := known.get(word.lower()):
        return found
    like = sorted((n for n in known if word.lower() in n), key=lambda n: (len(n), n))[:5]
    raise ValueError(f"there is no monster called {word}"
                     + (f". Did you mean {', '.join(like)}?" if word and like else ""))


@lru_cache(maxsize=1)
def _races() -> dict[str, str]:
    """Every race's ref by its name in small letters, and by the name without what a
    book adds behind it: `x (y)` is `x` too."""
    names = {ref: ((localisation().get(ref) or {}).get("name") or "").lower()
             for ref in chargen.RACES}
    short = {name.split(" (")[0]: ref for ref, name in names.items() if name}
    return short | {name: ref for ref, name in names.items() if name}


def hero_asked(words: str) -> str:
    """What a player typed for a hero, as the engine reads it: `r5 fighter` for a race and
    a class, or only the class. #2175.

    Raises `ValueError` for what is neither, and says what there is.
    """
    *race, cls = words.lower().split() or [""]
    asked = " ".join(race)
    if chargen.class_word(cls) not in chargen.CLASSES:
        whole = " ".join(words.lower().split())
        if whole in chargen.RACES or (names_enabled() and whole in _races()):
            raise ValueError(f"{whole} is an ancestry. Put a class after it")
        raise ValueError(f"there is no class called {cls}. "
                         f"The classes are {', '.join(sorted(chargen.CLASSES))}")
    if not asked or asked in chargen.RACES:
        return " ".join([*race, cls])
    known = _races() if names_enabled() else {}
    if found := known.get(asked):
        return f"{found} {cls}"
    like = sorted((n for n in known if asked in n), key=lambda n: (len(n), n))[:5]
    raise ValueError(f"there is no ancestry called {asked}"
                     + (f". Did you mean {', '.join(like)}?" if like else ""))


@lru_cache(maxsize=4096)
def _spec_lines(ref: str) -> dict[str, str]:
    """Split one row's printed mechanics into its labelled lines.

    Two sources, and which one is used decides whether the caller's docstring
    is true. `localization/names.json` holds `rules_text` -- the mechanical
    lines with **names intact**, which is what a card is for. `game.db` holds
    `spec`, the same lines with every name swapped for a ref, because that is
    what an author may be shown.

    This read served `spec` for as long as it existed, so a hover card said
    "Hit: p4291 is dazed" and `printed()` claimed above to be serving "the
    publisher's sentences". Prefer `rules_text`; fall back to `spec` so a row
    the localisation has not reached still shows its mechanics rather than
    nothing.

    Neither file is redistributable. Both are built from your own compendium.
    """
    from combat_engine.db import game

    text = (localisation().get(ref) or {}).get("rules_text") or ""
    if not text:
        table = ("monster_power" if (ref.startswith("m") and "a" in ref[1:])
                 else "power")
        try:
            row = game().execute(
                f"SELECT spec FROM {table} WHERE ref = ?",
                (ref,),
            ).fetchone()
        except Exception:
            return {}
        if row is None:
            return {}
        text = row["spec"] or ""
    out: dict[str, str] = {}
    for line in text.split("\n"):
        label, sep, rest = line.partition(":")
        if sep and len(label) < 32:
            key = label.strip().lower()
            out[key] = f"{out[key]} {rest.strip()}" if key in out else rest.strip()
    # **Two labels that ARE the effect line under another name.** `#1715`
    # measured that 64% of cards show nothing on the page, and the biggest
    # cause is not prose -- it is a labelled line whose label is not one of
    # the two the page renders:
    #
    #     feat rows with no Hit:/Effect:            3,271
    #       carrying NO label at all                    0
    #       carrying a `Benefit:` line             3,270
    #
    # So the text was always there and in the right shape. `render.py`
    # reads `effect` at two sites and this puts the alias in one place
    # instead, which is also what `web/card.js` reads.
    #
    # **`make an attack` is `i472p1`, the row `#1715` was filed on.** Its
    # card reads *"Make an attack: Ranged 5/10; +4 vs. Reflex; on a hit
    # ..."*, which parses perfectly and lands under a key nothing renders.
    # 26 item blocks print it.
    #
    # **Only where there is no `effect` already**, so a card that prints
    # both keeps its printed one -- and only these two, measured. The other
    # labels in the residue are different things rather than synonyms:
    # `trigger` is a condition, `sustain minor` is a cost, `aftereffect` is
    # a later clause, `level 18` is a ladder rung. Aliasing those would put
    # the wrong sentence under "Effect".
    if "effect" not in out:
        for alias in ("benefit", "make an attack"):
            if alias in out:
                out["effect"] = out[alias]
                break
    return out


def _creatures(world: World) -> list[tuple[int, Ident]]:
    """Entities that get a `pc_`/`npc_` id.

    Only things that fight. A zone is an entity with an `Ident` too, and
    numbering it as a creature handed one a `npc_5` -- which then turned up
    as the actor of the event announcing the zone had expired.
    """
    from combat_engine.engine import Health, Position

    # A trap that can be broken has both as well. It is a `thing`. #2076.
    return [
        (eid, ident)
        for eid, ident in world.each(Ident)
        if world.has(eid, Health) and world.has(eid, Position) and not world.has(eid, Trap)
    ]


#: Things the engine names itself, which no localisation file covers. They
#: are rules terms rather than a publisher's prose, so they are safe to spell
#: out even with names turned off -- but they go through the same door as
#: everything else, so there is only one place that turns an id into words.
OWN_RULES = {
    "mba": {
        "target": "One creature",
        "attack": "Strength vs. AC",
        "hit": "1[W] + Strength modifier damage.",
    },
    "rba": {
        "target": "One creature",
        "attack": "Dexterity vs. AC",
        "hit": "1[W] + Dexterity modifier damage.",
    },
    "second-wind": {
        "effect": (
            "Spend a healing surge and regain that many hit points, "
            "and gain a +2 bonus to all defences until the start of your next turn."
        ),
    },
}

OWN_NAMES = {
    "mba": "Melee Basic Attack",
    "rba": "Ranged Basic Attack",
    "second-wind": "Second Wind",
    "c:fighter": "Fighter",
    "c:cleric": "Cleric",
    "c:rogue": "Rogue",
    "c:wizard": "Wizard",
}


def part_of(ref: str) -> str:
    """The row whose card gives this one, or nothing."""
    from combat_engine.engine.dsl import get

    found = _PART.match(ref)
    return found[1] if found and get(ref) is not None else ""


def _kin(ref: str) -> str:
    """The name of the card a nameless row belongs to, or nothing."""
    choice = _CHOICE.match(ref)
    return (localisation().get(choice[1]) or {}).get("name") or "" if choice else ""


def _plain(ref: str) -> str:
    """A readable fallback for a ref no name table covers."""
    if ref in OWN_NAMES:
        return OWN_NAMES[ref]
    if ref.startswith(("c:", "w:", "z:")):
        return ref.split(":", 1)[1].replace("-", " ").title()
    # **A thing a row spawned is called what it is.** `Cast.call_companion`
    # mints `Ident(ref=f"{self.ref}:{kind}")`, so a familiar's ref is the owning
    # row's ref with `:familiar` on it -- and with no entry in the name table
    # this returned the whole thing, so an option label read "Cloud of Daggers
    # -> cf:wizard-sha-ir-f1:familiar". A player saw the identifier, and that
    # identifier carries a slugified printed build name.
    #
    # The tail is the mechanical kind -- familiar, spirit, beast, summon, wall --
    # and it is a word, not a name. Taken only when it is purely letters, so
    # `cf:rogue-scoundrel-f4` still answers as itself: a class feature *is* its
    # own id and serving it whole is what no printed name looks like.
    head, _, tail = ref.rpartition(":")
    if head and tail.isalpha():
        return tail.title()
    return ref
