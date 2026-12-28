"""The vocabulary the rest of the engine is written in.

Nothing here imports anything else in the package, so every other module can
import it freely.
"""

from __future__ import annotations

from enum import Enum, IntEnum, StrEnum, auto


class Ability(StrEnum):
    STR = "str"
    CON = "con"
    DEX = "dex"
    INT = "int"
    WIS = "wis"
    CHA = "cha"


class Defense(StrEnum):
    AC = "ac"
    FORT = "fort"
    REF = "ref"
    WILL = "will"
    #: **Not a defence a creature has.** An instruction about which one to
    #: roll against: a printed line reading "vs. Any" hits if it would hit
    #: any defence, which is one roll against whichever is lowest. Resolved
    #: in `query.defence`, so it gains level, modifiers and conditions the
    #: same way the other four do -- the row that needed this first worked
    #: it out from `Defenses.base`, which has none of those in it.
    #:
    #: Never iterate `Defense` to mean "all of a creature's defences". Use
    #: `DEFENCES` below; that is what this member is excluded from.
    ANY = "any"


#: The four a creature actually has, in printed order.
#:
#: **`Defense` is not this set and must not be iterated as though it were.**
#: `ANY` is a fifth member and an instruction rather than a defence, so a
#: `for d in Defense` loop laying "+2 to all defences" would lay a fifth
#: modifier nothing reads -- the exact "spelled right, does almost the right
#: thing" shape `engine/CLAUDE.md` lists first. Fifteen content files had
#: already written this tuple out by hand before it lived here, which is its
#: own argument for the engine owning it. #360.
DEFENCES: tuple[Defense, ...] = (
    Defense.AC, Defense.FORT, Defense.REF, Defense.WILL,
)


class ActionType(StrEnum):
    STANDARD = "standard"
    MOVE = "move"
    MINOR = "minor"
    FREE = "free"
    IMMEDIATE_INTERRUPT = "immediate_interrupt"
    IMMEDIATE_REACTION = "immediate_reaction"
    OPPORTUNITY = "opportunity"
    NONE = "none"


#: A standard may be spent as a move, and a move as a minor. Not the reverse.
DOWNGRADES: dict[ActionType, tuple[ActionType, ...]] = {
    ActionType.STANDARD: (ActionType.STANDARD,),
    ActionType.MOVE: (ActionType.MOVE, ActionType.STANDARD),
    ActionType.MINOR: (ActionType.MINOR, ActionType.MOVE, ActionType.STANDARD),
}


class Usage(StrEnum):
    AT_WILL = "at-will"
    ENCOUNTER = "encounter"
    DAILY = "daily"
    RECHARGE = "recharge"


class Keyword(StrEnum):
    MARTIAL = "martial"
    ARCANE = "arcane"
    DIVINE = "divine"
    PRIMAL = "primal"
    # The power sources the heroic tier did not need. Every monk, psion,
    # battlemind and ardent row prints PSIONIC -- 786 rows between them --
    # and the first class to want one had no way to say it.
    PSIONIC = "psionic"
    SHADOW = "shadow"
    ELEMENTAL = "elemental"
    WEAPON = "weapon"
    IMPLEMENT = "implement"
    MELEE = "melee"
    RANGED = "ranged"
    CLOSE = "close"
    AREA = "area"
    HEALING = "healing"
    CHARM = "charm"
    FEAR = "fear"
    RELIABLE = "reliable"
    # Read in `Cast.damage`: a rattling power that deals damage leaves the
    # target at -2 to attack rolls until the end of the attacker's next
    # turn. `c.rattling` hands the word to a creature's attacks and
    # `c.rattled` asks it back, which is the whole of what the keyword is.
    RATTLING = "rattling"
    #: A **tag and nothing more**, which is the whole reason it was missing:
    #: no power's own text does anything with it, so there was nothing to
    #: implement and nothing noticed its absence. The feats are what read
    #: it -- "when you hit with a power that has the invigorating keyword",
    #: "+2 to the temporary hit points you gain from an invigorating power"
    #: -- so six rows named `Keyword.INVIGORATING` as their one gap while
    #: 13 compendium powers printed it.
    #:
    #: The term those feats add to already exists: `resolve.temp_hp` reads
    #: a `"temp_hp"` modifier off the receiver. Two of the six say it does
    #: not, and that note predates it.
    INVIGORATING = "invigorating"
    STANCE = "stance"
    #: A wizard subclass's rider on its own melee basic attack. Printed as a
    #: keyword and dropped by the ETL until now, which left `chargen.loadout` with
    #: nothing to gate on -- so six of them were dealt to **every** wizard, whose
    #: build can never satisfy their trigger. #319.
    BLADESPELL = "bladespell"
    CONJURATION = "conjuration"
    SUMMONING = "summoning"
    POLYMORPH = "polymorph"
    #: A class form, printed in the keyword line beside Implement and Primal.
    #:
    #: **Two words, and `etl/power.py` matched them as one word each.** Its
    #: `_KEYWORDS` list held `"beast"` and `"form"` separately, so a card
    #: printing "Beast Form" yielded two strings and neither was the keyword
    #: -- and with no enum member for either, both were dropped on the way
    #: here. 134 compendium powers print the first of these and 68 the
    #: second; the tree saw none of them. #478.
    BEAST_FORM = "beast form"
    GUARDIAN_FORM = "guardian form"
    #: A beast **companion**, which is not the shape above. The two were one
    #: confusion once already -- #478's `_KEYWORDS` held `"beast"` and
    #: `"form"` separately, so a card printing "Beast Form" yielded both and
    #: neither was a keyword. They are different things: `BEAST_FORM` is a
    #: druid wearing an animal's shape, this is a ranger's animal standing
    #: beside it.
    #:
    #: Two rows print it, both item blocks, and until now neither could say
    #: so: the item parser records the word, the enum had no member, and the
    #: pair declared `MARTIAL` instead -- a power source their cards do not
    #: print and an item power does not inherit from its holder. #590.
    BEAST = "beast"
    #: A barbarian's rage, printed in the keyword line beside Primal and
    #: Weapon on 37 cards.
    #:
    #: **The ETL's `_KEYWORDS` list omitted it**, so `power.keywords` named it
    #: on none of those 37 while every one of their specs read "Primal ,
    #: Rage , Weapon". Fifteen rows wanted it and each had reasoned its way
    #: to a different place: one blamed the enum, one said "rage is not a
    #: keyword the tree has", one said "nothing says a barbarian is raging".
    #: The first cause was one entry missing from a hand-kept list.
    #:
    #: Third omission of that kind found one at a time, after `bladespell`
    #: (#319) and `beast form` (#478). #503.
    RAGE = "rage"
    #: The five **schools of magic** that are printed as keywords, and the
    #: four other class keywords the ETL's list had never been reconciled
    #: against the pages for. About 1,100 cards print one of these and the
    #: database recorded none: the word was parsed, found to have no member
    #: here, and dropped -- the path `rage`, `bladespell` and `beast form`
    #: each took before it, one at a time. #589.
    #:
    #: A school is the gate every mage school-tier sub-option is written
    #: from, and `channel divinity` is the same for the warpriest's nine, so
    #: these are what #581's content half stands on.
    #:
    #: **Pyromancy is deliberately absent.** No card prints it; its
    #: sub-option is written from "arcane fire attacks", which is this
    #: enum's `FIRE` plus `ARCANE`. One of the six schools is not a keyword
    #: and the pages are consistent about it.
    EVOCATION = "evocation"
    ENCHANTMENT = "enchantment"
    NECROMANCY = "necromancy"
    NETHERMANCY = "nethermancy"
    TRANSMUTATION = "transmutation"
    SPIRIT = "spirit"
    RUNIC = "runic"
    AUGMENTABLE = "augmentable"
    FULL_DISCIPLINE = "full discipline"
    CHANNEL_DIVINITY = "channel divinity"
    SLEEP = "sleep"
    GAZE = "gaze"
    #: Printed beside `GAZE` and `POISON` on the very lines that carry
    #: them -- *"Petrifying Gaze (standard, at-will) Gaze, Petrification"*,
    #: *"Petrifying Breath (standard, recharge) Petrification, Poison"* --
    #: and named by **89** stat blocks as an immunity. It was in neither
    #: enum, so `Immune petrification` was read out of the database and
    #: dropped, the same way `gaze` itself was before `#560`.
    #:
    #: Checked that it is reachable before adding it, which is the
    #: question an immunity enum member has to answer: a creature immune
    #: to a keyword nothing carries is a reader with nothing to refuse.
    #: Two monster power lines above are that proof. #1659.
    PETRIFICATION = "petrification"
    DISEASE = "disease"
    ILLUSION = "illusion"
    TELEPORTATION = "teleportation"
    ZONE = "zone"
    # A power's damage type is also a keyword, because resistances and
    # immunities key off the keyword rather than off the damage roll.
    ACID = "acid"
    COLD = "cold"
    FIRE = "fire"
    FORCE = "force"
    LIGHTNING = "lightning"
    NECROTIC = "necrotic"
    POISON = "poison"
    PSYCHIC = "psychic"
    RADIANT = "radiant"
    THUNDER = "thunder"
    #: **The damage type is not fixed**, printed in the damage-type slot in
    #: place of a type. *"A sorcerer attack power that has a variable energy
    #: type"* -- `f3435` -- is this keyword and nothing else, and the card
    #: that reads it had been marked as wanting a header field invented for
    #: it.
    #:
    #: It belongs here rather than beside `STANCE` because the page puts it
    #: here: every one of the **68** occurrences sits after the semicolon
    #: that separates power-source keywords from damage-type ones, and none
    #: is in a range slot -- `Daily Arcane , Implement ; Varies`.
    #:
    #: **Fifth omission of this kind, and the list above records the first
    #: four**: `bladespell` (#319), `beast form` (#478) and `rage` (#503)
    #: were each found one at a time, then #589 reconciled about nine more
    #: at once. The cost is always the same shape -- the word is parsed,
    #: found to have no member here, and dropped, so a row wanting it
    #: reasons its way to a missing *facility* instead of a missing list
    #: entry. #1592.
    VARIES = "varies"


class DamageType(StrEnum):
    UNTYPED = "untyped"
    ACID = "acid"
    COLD = "cold"
    FIRE = "fire"
    FORCE = "force"
    LIGHTNING = "lightning"
    NECROTIC = "necrotic"
    POISON = "poison"
    PSYCHIC = "psychic"
    RADIANT = "radiant"
    THUNDER = "thunder"


class Condition(StrEnum):
    """Conditions that live on a single creature.

    The relational ones -- grabbed, marked, dominated, hidden -- are named
    here too because a power says "the target is grabbed" without naming the
    grabber, but their *source* is held in `relations`, never here.
    """

    BLINDED = "blinded"
    DAZED = "dazed"
    #: **Carries no `Rules` entry, deliberately.** Death is decided by `Health`
    #: and nothing about that changes: `query.alive` and `query.can_act` answer
    #: exactly what they answered before. This exists so a *target line* can
    #: say "one dead ally", which `Health` cannot be asked from a `Target`, and
    #: so a row acting on a corpse has something to read. Camille's call, #399.
    DEAD = "dead"
    DEAFENED = "deafened"
    DOMINATED = "dominated"
    DYING = "dying"
    GRABBED = "grabbed"
    HELPLESS = "helpless"
    IMMOBILIZED = "immobilized"
    INSUBSTANTIAL = "insubstantial"
    MARKED = "marked"
    PETRIFIED = "petrified"
    PINNED = "pinned"
    PRONE = "prone"
    REMOVED = "removed"
    RESTRAINED = "restrained"
    SHAPED = "shaped"
    #: **Given up.** Not a printed condition -- a house one, Camille's call
    #: 2026-11-19, so that the Intimidate rule the compendium describes has
    #: something to impose:
    #:
    #: > *"Let's create a "surrendered" condition for now. Surrendered
    #: > enemies should remain on the board, but not take any actions. If
    #: > the party damages a surrendered enemy, it should lose the
    #: > surrendered condition and become immune to the condition for the
    #: > rest of combat."*
    #:
    #: So it carries `cannot_act` and nothing else. It is deliberately NOT
    #: a daze or a stun: those also grant combat advantage and cost an
    #: action, and a creature that has given up is not easier to hit.
    #:
    #: The compendium's own note on the skill is that this is not mind
    #: control -- *"it will not take an action that harms it
    #: immediately"* -- and `cannot_act` settles that by construction: a
    #: creature taking no actions cannot be made to take a bad one.
    SURRENDERED = "surrendered"
    #: Stabilised: dying, but no longer rolling death saving throws. #1074.
    #:
    #: **Carries no `Rules` entry, deliberately**, and for the same reason
    #: `DEAD` carries none: it imposes nothing. A stabilised character is
    #: still dying and still unconscious, and those two carry every penalty
    #: there is -- this says only that the clock has stopped.
    #:
    #: The printed rule it exists for is the Heal skill's: *"Make a DC 15
    #: Heal check to stabilize an adjacent dying character. If you succeed,
    #: the character can stop making death saving throws"*. So it is
    #: emphatically **not a heal** -- the character keeps their negative
    #: total and is no use to anybody until a rest brings them to 1.
    #:
    #: Without this there was no way to stop the saves except to stop being
    #: dying, which means hit points -- so the printed check had nothing to
    #: set and could not be built.
    STABLE = "stable"
    #: **Not a printed condition and it used to claim to be.** 4e has no "rooted"
    #: condition; the printed clause is "cannot shift", and *Rooted* is a monster
    #: feature name whose meaning varies from block to block -- so a chip reading
    #: "rooted" told a player something the rules do not say, and an author reading
    #: `c.rooted` would reasonably assume it implemented that feature. Camille's
    #: correction.
    #:
    #: It stays in this enum rather than becoming a modifier because six rows pass
    #: it *alongside* a real condition -- "slowed and cannot shift (save ends
    #: both)" is one effect with one saving throw, and `Rules` is keyed by
    #: `Condition`. Naming it for the clause is the honest fix; restructuring
    #: `Rules` to hang a flag off a conditionless effect would split those into two
    #: effects and two saves, which is worse.
    CANNOT_SHIFT = "cannot shift"
    #: **A turn that may spend one action instead of the full budget**, as a
    #: condition because that is the only thing `Rules` is keyed by --
    #: `Encounter.one_action` reads `any(rules(c).one_action for c in active(...))`
    #: and nothing else can reach the flag.
    #:
    #: It exists because the two conditions that carry `one_action` today,
    #: `DAZED` and `DOMINATED`, **both also set `grants_ca=True` and
    #: `no_reactions=True`**, and the cards that print only the action limit
    #: print neither. Laying a daze instead is strictly stronger than print in
    #: two ways nobody asked for. `#1208`.
    #:
    #: Named for the clause rather than for a printed condition, which is the
    #: same call `CANNOT_SHIFT` above records and for the same reason: the book
    #: names no condition here, and inventing a player-visible name it does not
    #: use would be a different kind of change. The value is a mechanics phrase,
    #: so it needs no `localization/` entry -- `CANNOT_SHIFT` does not have one
    #: either.
    ONE_ACTION = "only one action"
    SLOWED = "slowed"
    SQUEEZING = "squeezing"
    STUNNED = "stunned"
    SURPRISED = "surprised"
    UNCONSCIOUS = "unconscious"
    WEAKENED = "weakened"


class Relation(StrEnum):
    """Effects that need two creatures to mean anything."""

    GRABBED_BY = "grabbed_by"
    MARKED_BY = "marked_by"
    DOMINATED_BY = "dominated_by"
    HIDDEN_FROM = "hidden_from"
    #: The warlock's mark. Relational for the usual reason -- several
    #: warlock powers read "if the target is cursed", and they mean cursed
    #: *by you*, not cursed by anybody.
    CURSED_BY = "cursed_by"
    #: The ranger's quarry. Relational for the same reason a curse is:
    #: two rangers in a party each have their own.
    QUARRY_OF = "quarry_of"
    #: Granted explicitly by a power. Flanking is *computed*, not stored here.
    GRANTS_CA_TO = "grants_ca_to"
    #: The three that simply name a *second* creature, with no condition
    #: attached. Source is the one in charge -- the master, the mount, the
    #: guard -- and the target is the one it is responsible for. Several
    #: stat blocks print "its master", "its rider", "a creature guarded by
    #: it", and before these there was no way to ask who that was.
    MASTER_OF = "master_of"
    RIDDEN_BY = "ridden_by"
    GUARDED_BY = "guarded_by"
    #: **Who is inside whom.** Source is the swallower, target the
    #: creature it has eaten, which is the same direction as `MASTER_OF`
    #: above -- the one in charge is the source.
    #:
    #: Relational for exactly the reason this module's docstring gives
    #: about a grab: *"`x is grabbed` is only half a fact"*. Being
    #: swallowed was written twice by hand before this, as an `Effect`
    #: carrying `Condition.REMOVED` -- `m412a2` labelling it with a
    #: file-local constant and `m6109a3` with the row's own ref -- so
    #: nothing could ask *"inside what"* without knowing every label any
    #: card might have used. `i3578p1` is the row that has to ask:
    #: *"if you are inside a creature that has swallowed you"*.
    #:
    #: `IMPLIES` maps this to `Condition.REMOVED`, so setting the
    #: relation takes the creature off the board and no caller has to
    #: remember to do both. The capacity rule reads
    #: `targets(SWALLOWED_BY, swallower)`, which is what `m412a2`'s
    #: `_room_inside` counted by hand over the effect store. #1489.
    SWALLOWED_BY = "swallowed_by"
    #: Whose square the source measures its ranged and area attacks from.
    #: Read in `dsl.measured_from`, so it decides what can be aimed at as
    #: well as where line of effect is traced from.
    CASTS_FROM = "casts_from"
    #: **Whose NUMBERS the source uses in place of its own.** The source
    #: borrows, the target lends, which is the same direction as
    #: `CASTS_FROM` beside it and the opposite of `MASTER_OF` above.
    #:
    #: Two printed lines, both about a mount: *"the creature can use your
    #: defenses in place of its own"* and *"can make Acrobatics,
    #: Athletics, Endurance, or Stealth checks using your modifier ... in
    #: place of its own"*. Which numbers is on the relation's `via`:
    #: `defences`, and `skills:a+b`.
    #:
    #: Read in `query.defence` and `skills.modifier`, which are the two
    #: places those numbers are assembled. A **substitution** and not a
    #: bonus, which is why it is a relation rather than a `Mods` entry: a
    #: difference between two creatures' numbers drifts the moment either
    #: one is modified, and a defence is what a fight spends its time
    #: changing.
    LENDS_NUMBERS = "lends_numbers"
    #: **A creature under a lasting effect of the source's, where a later
    #: clause has to find it again.**
    #:
    #: `p1471`'s Effect subjects a creature to a hold *and then* says "you
    #: can slide the target 1 square as a minor action once per round".
    #: That second sentence is a line in the action menu, so the menu has
    #: to know who the target is -- and every relation above names a
    #: *particular* condition: a grab, a mark, a curse, a quarry. None of
    #: them is "the one my power is holding".
    #:
    #: Deliberately generic, which is the opposite of its neighbours'
    #: design and is the right call for this one: the printed word is
    #: "the target", and a row that needed `CURSED_BY` would say cursed.
    #: What makes it safe is that nothing reads it except a granted word
    #: that the laying row also hands out -- so it names a creature for
    #: one row's own later clause rather than asserting anything about it.
    #: #1305.
    SUBJECT_OF = "subject_of"


class Size(StrEnum):
    """A creature's size category.

    The footprint is a **property**, not the value. Making the value the
    number of squares looked tidy and was wrong: Tiny, Small and Medium all
    occupy one square, so they collapsed into aliases of each other and every
    character on the board reported itself as Tiny.
    """

    TINY = "tiny"
    SMALL = "small"
    MEDIUM = "medium"
    LARGE = "large"
    HUGE = "huge"
    GARGANTUAN = "gargantuan"

    @property
    def squares(self) -> int:
        """How many squares on a side this creature occupies."""
        return _FOOTPRINT[self]

    @property
    def order(self) -> int:
        """Where this sits in the sequence, for "Medium or smaller".

        Not `squares`, which is the same number for Tiny, Small and Medium
        -- so a comparison written against it cannot tell a torch from a
        campfire, and two printed lines turn on exactly that.
        """
        return _ORDER[self]


_FOOTPRINT = {
    Size.TINY: 1,
    Size.SMALL: 1,
    Size.MEDIUM: 1,
    Size.LARGE: 2,
    Size.HUGE: 3,
    Size.GARGANTUAN: 4,
}

_ORDER = {size: n for n, size in enumerate(Size)}


class Cover(IntEnum):
    NONE = 0
    PARTIAL = 2
    SUPERIOR = 5


class Light(StrEnum):
    """How well lit a square is. Absent from `Grid.light` means `BRIGHT`.

    Three values because the books print three, and the two below bright are
    an **attack penalty on whoever is standing there**, not a property of the
    looker: dim light conceals, darkness conceals totally.
    `query.light_concealment` turns a level into a `Cover`, which is the
    existing grade, so the light model buys no second scale.

    A closed enum rather than the free labels `Grid.difficult` carries,
    because difficult going is open-ended -- mud, rubble, ice, and a row may
    invent one -- while there is no fourth light level to invent, and the
    three have an order that `light_concealment` depends on.
    """

    BRIGHT = "bright"
    DIM = "dim"
    DARK = "dark"


class Speed(StrEnum):
    WALK = "walk"
    FLY = "fly"
    CLIMB = "climb"
    SWIM = "swim"
    BURROW = "burrow"
    TELEPORT = "teleport"
    SHIFT = "shift"


class Team(StrEnum):
    PC = "pc"
    ENEMY = "enemy"
    NEUTRAL = "neutral"


class Window(Enum):
    """When a listener runs relative to the event it watches.

    BEFORE is the immediate-interrupt window: the event has not happened yet
    and a listener may still change or cancel it. AFTER is the reaction
    window: it has happened and the listener is responding.
    """

    BEFORE = auto()
    AFTER = auto()


class Forced(StrEnum):
    PUSH = "push"
    PULL = "pull"
    SLIDE = "slide"


def modifier(score: int) -> int:
    """An ability score's modifier: 10-11 is +0, every two points is one step."""
    return (score - 10) // 2
