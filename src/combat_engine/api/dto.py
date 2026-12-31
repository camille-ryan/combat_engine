"""What crosses the wire.

The shapes here are the contract the browser page expects. The page came
across from the first attempt unchanged, so this file is written to fit it
rather than the other way round -- the consumer defines the contract.

Everything is either a number, a wire id (`pc_1`), or a string already passed
through `Wire`. No engine entity ids and no bare compendium refs leave here
except as the neutral label, which is what a deployment without a
localisation file serves.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

Square = tuple[int, int]


class ZoneDTO(BaseModel):
    id: str
    owner: str | None
    squares: list[Square]
    label: str
    #: What it does to whoever is in it, a game term to a line. #2326.
    does: list[str] = Field(default_factory=list)
    #: "water", "hole" or a sort of damage, for its colour. "task" is a place where
    #: there is something to do. `""` is any colour.
    made_of: str = ""
    #: The small model that stands there on the 3D table, as `web/props.js` spells it.
    prop: str = ""
    #: The squares it stands on. The zone's own are all that it reaches.
    prop_at: list[Square] = Field(default_factory=list)


class ThingDTO(BaseModel):
    """Something on the board that is not a creature and not a zone.

    A trap, a piece of scenery, a conjuration. None of them has `Health`, so
    none arrives through `ActorDTO` -- `query.creatures` is
    `having(Health, Position)` -- and the page could not draw any of them.
    Scenery and conjurations are the worse half: they own their squares via
    `grid.place`, so they were already blocking movement with nothing on the
    board to explain why.

    Its `id` comes from a namespace of its own for the same reason a zone's
    does: `Wire._creatures` filters on `Health`, so `wire.id` returns `None`
    for all three.
    """

    id: str
    #: `trap`, `scenery` or `conjuration`, or `gate` for bars nobody can attack: any other
    #: gate has hit points, and comes as an actor.
    kind: str
    squares: list[Square]
    label: str
    #: It is part of the land, off the scene's own map: rocks, brush, a grave. #2297.
    land: bool = False
    #: Land only: walked on, and no cover from it, so nothing need stand there. #2532.
    flat: bool = False
    #: Land only: the way stairs climb, `north` being the top row. `north or south` is the
    #: line and no end, and `""` is that nobody said. #2536.
    up: str = ""
    #: Scenery only: a cage, a railing or a grate, seen and shot through. #2475.
    fence: bool = False
    #: Trap only: it has fired and not reset. A sprung trap is still drawn --
    #: the flag never clears and a landmark is worth seeing.
    sprung: bool = False
    #: What sets a trap off and what it does, or whether scenery is in the way.
    does: list[str] = Field(default_factory=list)
    #: Trap only: it is broken or turned off, for good.
    over: bool = False
    #: Trap only, and only one that can be attacked. #2076.
    hp: int | None = None
    hp_max: int | None = None
    resist: str | None = None
    immune: str | None = None
    vulnerable: str | None = None
    #: Trap only: the squares it is not safe to stand on. #2075.
    covers: list[Square] = Field(default_factory=list)


class DoorDTO(BaseModel):
    """One door, one or more squares wide. A shut one is in `blocking` too. #2300.

    One on the line between squares has `sides`, and fills none of `squares`, which are
    those on both sides of it. #2416."""

    squares: list[Square]
    sides: list[tuple[Square, Square]] = Field(default_factory=list)
    #: "door" or "portcullis", and the map's own word for it.
    kind: str = "door"
    what: str = ""
    shut: bool
    locked: bool = False
    stuck: bool = False
    barred: bool = False
    #: How it stands and what can be done about it, for its card.
    does: list[str] = Field(default_factory=list)


class EdgeDTO(BaseModel):
    """A wall or a fence on the line between two squares that share a side. #2416."""

    squares: tuple[Square, Square]
    kind: str
    #: The map's own word for it, or "" for a plain one.
    what: str = ""
    does: list[str] = Field(default_factory=list)


class GroundDTO(BaseModel):
    """Squares of the room itself that do something, for their card. #2326."""

    label: str
    does: list[str]
    squares: list[Square]


class FloorDTO(BaseModel):
    of: str
    squares: list[Square]


class HeightDTO(BaseModel):
    """Squares whose floor is above or below the rest, by as many squares as `up`, which is
    minus for a pit. `slope` is a slope or stairs. #2360."""

    up: int
    slope: bool
    squares: list[Square]


class BoardDTO(BaseModel):
    width: int
    height: int
    blocking: list[Square]
    heights: list[HeightDTO] = Field(default_factory=list)
    edges: list[EdgeDTO] = Field(default_factory=list)
    #: Each way through a wall that crosses the room, as its squares in a line. #2149.
    doorways: list[list[Square]] = Field(default_factory=list)
    #: Doors that open and shut. A broken one is gone. #2300.
    doors: list[DoorDTO] = Field(default_factory=list)
    #: What is underfoot on a scene's own map, square by square. Only for the picture. #2297.
    floors: list[FloorDTO] = Field(default_factory=list)
    #: What a wall, rough ground or shadow does, where nothing else lies on it. #2326.
    ground: list[GroundDTO] = Field(default_factory=list)
    difficult: list[Square]
    obscuring: list[Square] = Field(default_factory=list)
    zones: list[ZoneDTO]
    things: list[ThingDTO] = Field(default_factory=list)
    #: The whole room is deep water: what that does to everybody. `""` when it is not.
    water: str = ""


class ConditionDTO(BaseModel):
    """One live effect, with what it does and when it ends.

    `ActorDTO.conditions` beside this is the short word list for chips. This
    is the effect records, and it is the only place a duration exists --
    "is that thing still burning" is answered by `ongoing 5 fire` plus
    `save ends`, not by the word "ongoing" on a chip.
    """

    name: str
    text: str
    duration: str
    source: str | None
    ongoing: int = 0
    ongoing_type: str | None = None
    save_ends: bool = False


class PowerDTO(BaseModel):
    """One line of a creature's kit, available or not.

    The action list is what is legal *from where you are standing*, which
    hides the attack you would get by closing -- exactly when a player needs
    to weigh it. So this is the whole kit, and `reason` says why an entry
    cannot be used. Where distance is the answer, `reason` is the number.
    """

    name: str
    action: str
    cost: str
    usage: str
    range_text: str
    keywords: list[str] = Field(default_factory=list)
    attack_text: str | None = None
    damage: str | None = None
    requirement_text: str | None = None
    #: The printed `Trigger:` line, which reached the page nowhere. `#1715`.
    #:
    #: **644 refs print one and had no field to put it in**, measured
    #: through `wire._spec_lines` over all 26,654 specs carrying one. They
    #: read as *"shows neither a Hit nor an Effect"* in that issue's 52%,
    #: so they looked like rows needing a synthetic card; they need a
    #: field.
    #:
    #: It is **not** an alias of `effect_text`, which is the tempting fix
    #: and the wrong one: a trigger says *when* a thing happens, so a card
    #: reading "Effect: when the creature is first bloodied" presents a
    #: condition as an outcome -- worse than the blank it replaces, and
    #: invisible as a fault because the card would look full.
    trigger_text: str | None = None
    hit_text: str | None = None
    miss_text: str | None = None
    effect_text: str | None = None
    targets: str = ""
    available: bool = True
    reason: str | None = None
    #: False for one that does nothing in a fight, like mending a cloak.
    in_fight: bool = True
    #: What the action bar sorts by: a plain weapon swing, or a power out of an item.
    basic: bool = False
    item: bool = False
    #: Another power gives it for as long as that one lasts. #2387.
    given: bool = False
    #: It has a Requirement that the hero's own turn can meet, #2378, and `unready` while
    #: that isn't met.
    own_doing: bool = False
    unready: bool = False
    #: True when it is stuck on more than where anybody stands: other gear, or its trigger.
    waits: bool = False
    squares: list[Square] = Field(default_factory=list)
    #: For an area power, what each aim square in `squares` would cover,
    #: keyed `"x,y"`. Empty for everything else. `squares` says where a blast
    #: may be *pointed*, which is not where it lands, and the shape it makes
    #: is a rule -- so the page is handed it rather than working it out.
    #: What this power **covers**, for a row there is nothing to click on.
    #: A non-attack burst or blast takes no aim, so `squares` is empty and
    #: the board drew nothing at all -- 263 rows of the 1441 burst and blast
    #: rows. Kept separate from `squares` on purpose: that field also decides
    #: what a board click will accept, and a square lit there but refused by
    #: `Session.aim` is the dead click #139 removed.
    shows: list[Square] = Field(default_factory=list)
    footprints: dict[str, list[Square]] = Field(default_factory=dict)
    aimed: list[int] = Field(default_factory=list)
    #: True when it is made up close or from afar, whichever its user likes. #2338.
    two_ways: bool = False
    option_index: int | None = None
    option_indices: list[int] = Field(default_factory=list)
    option_label: str | None = None
    affordable: bool = True
    pays: str | None = None
    cost_note: str | None = None


class MiniWeaponDTO(BaseModel):
    slug: str
    group: str = ""
    hands: str = ""


class MiniDTO(BaseModel):
    """The parts of a creature's paper mini. `api/mini.py` fills it, `web/minis.js` draws it."""

    #: An outline from `mini_shapes.tsv`. Empty when nobody has said, which the page draws
    #: as a lettered counter. `gate` and `wall` are no creature: they stand still across
    #: their squares and take no turn.
    shape: str = ""
    head: str = ""
    #: Empty is "not known to wear any", which is most monsters.
    armour: str = ""
    #: 0 none, 1 light, 2 heavy.
    shield: int = 0
    cloak: bool = False
    helm: bool = False
    held: list[MiniWeaponDTO] = Field(default_factory=list)
    stowed: list[MiniWeaponDTO] = Field(default_factory=list)
    #: The damage type of what a monster does from afar: `fire`, or `plain` for one with
    #: no type. Empty for one that does nothing from afar.
    throws: str = ""
    #: What a power has made of its skin for now: `ice`, `bark`. Empty is its own.
    coat: str = ""
    #: The animals its player may choose between, for a hero who can turn into one the card
    #: leaves open. The shape is `beast` while they are it. #2331.
    beasts: list[str] = Field(default_factory=list)


class ActorDTO(BaseModel):
    """A creature, in as much detail as choosing a target needs."""

    id: str
    label: str
    #: What a hero the player named is: their class. Empty where `label` says it.
    calling: str = ""
    #: A gate or bars: whom it holds back, and how to be rid of it. Empty for a creature.
    does: list[str] = Field(default_factory=list)
    side: str
    #: On nobody's side: it fights the heroes and their other foes alike. #2393.
    apart: bool = False
    square: Square
    squares: list[Square]
    #: How far off the board's own floor they are, in squares: on a ledge, or in the air.
    up: int = 0
    #: Whose back they are on. The two share a space. #2392.
    rides: str | None = None
    hp: int
    hp_max: int
    temp_hp: int = 0
    surges: int = 0
    surges_max: int = 0
    bloodied: bool = False
    bloodied_value: int = 0
    dead: bool = False
    ac: int = 10
    fort: int = 10
    ref: int = 10
    will: int = 10
    conditions: list[str] = Field(default_factory=list)
    effects: list[ConditionDTO] = Field(default_factory=list)
    traits: list[PowerDTO] = Field(default_factory=list)
    is_current: bool = False
    level: int = 1
    role: str | None = None
    rank: str = "standard"
    size: str = "medium"
    speed: int = 6
    #: How else it gets about: `fly 8`, or a bare `phasing`.
    ways: list[str] = Field(default_factory=list)
    initiative_mod: int = 0
    senses: str | None = None
    mtype: str | None = None
    subtypes: str | None = None
    origin: str | None = None
    resist: str | None = None
    immune: str | None = None
    vulnerable: str | None = None
    #: How dangerous this creature is: its best case over three rounds as a
    #: share of the **opposing** side's whole health pool. So 0.25 means "could
    #: account for a quarter of the other side in three rounds", and two
    #: creatures on one board are comparable.
    #:
    #: **Not a hit probability**, which is what this used to carry -- the two are
    #: both small floats and a consumer cannot tell them apart by looking. #262.
    threat: float = 0.0
    #: What the tabletop view draws. Not a rule, and nothing may read it as one.
    mini: MiniDTO = Field(default_factory=MiniDTO)
    #: What the player picked for a saved hero. Null for anybody else, whose looks
    #: the page keeps.
    looks: dict[str, str | int | bool] | None = None


class ForecastDTO(BaseModel):
    hit_chance: float
    expected_damage: float
    kills_likely: int = 0
    self_risk: float = 0.0
    ally_damage: float = 0.0
    summary: str = ""


class OptionDTO(BaseModel):
    """One legal action. `index` is its position in the engine's own list.

    That position is the wire id for an action, so sorting a rendered list
    cannot change what a click does.
    """

    index: int
    kind: str
    label: str
    cost: str
    #: What it takes and what can go wrong, for a kind whose name doesn't say. #2737.
    text: str = ""
    #: Creatures, things and zones, by the ids the board has for them.
    targets: list[str] = Field(default_factory=list)
    #: Where a move, run or shift ends up. It was only ever in the label
    #: ("move to (3, 4)") and at `path[-1]`, so anything wanting to match a
    #: clicked square to an option had to parse prose or trust that a path's
    #: last square is its destination.
    dest: Square | None = None
    #: The side that a door on a line is worked at. `dest` is the square beyond. #2416.
    side: tuple[Square, Square] | None = None
    origin: Square | None = None
    #: "Up to `most` creatures": the player picks them out of `pool`. `beside` says who may
    #: be picked along with whom, and is empty where anybody may. #2461.
    most: int = 1
    pool: list[str] = Field(default_factory=list)
    beside: dict[str, list[str]] = Field(default_factory=dict)
    #: The weapon it is shot or thrown with, where the hero holds two that could.
    weapon: str = ""
    #: How an attack on somebody is made: `melee`, `throw`, `shoot`, or `ranged` for one
    #: with no weapon. `doing` is the same in words: "throw the dagger". #2338.
    way: str = ""
    doing: str = ""
    affected: list[Square] = Field(default_factory=list)
    path: list[Square] = Field(default_factory=list)
    forecast: ForecastDTO | None = None
    notes: list[str] = Field(default_factory=list)
    pays: str = ""
    affordable: bool = True
    cost_note: str | None = None
    score: float = 0.0


class EventDTO(BaseModel):
    seq: int
    kind: str
    actor: str | None = None
    target: str | None = None
    text: str = ""
    data: dict[str, Any] = Field(default_factory=dict)


class PartDTO(BaseModel):
    """One part of a number: "+4", and what gave it."""

    amount: str
    says: str


class SumDTO(BaseModel):
    """What one attack roll or one blow comes to, and its parts. #2383."""

    head: str
    parts: list[PartDTO]


class BitDTO(BaseModel):
    """A piece of a line in the log. A number that sums up several blows has several sums."""

    text: str
    sums: list[SumDTO] = Field(default_factory=list)


class JumpDTO(BaseModel):
    """One jump on offer. It has its own route: a walk to the same square goes another way
    or falls in. #2555."""

    path: list[Square]
    #: Whether it may fall short, or gives somebody a swing.
    risky: bool
    #: The chance to land there, and what else may happen on the way.
    says: str


class MovementDTO(BaseModel):
    """Where this creature may walk, and what it would cost it to.

    `free` and `risky` split the same set of reachable squares by whether
    the way there provokes -- not by how much movement it spends. The
    legend on the page has said "move, provokes" since it was written while
    the server was sorting by cost, and the two had never agreed.
    """

    free: list[Square] = Field(default_factory=list)
    risky: list[Square] = Field(default_factory=list)
    shift: list[Square] = Field(default_factory=list)
    #: Every square a **run** reaches -- speed + 2, and you grant combat
    #: advantage for it. A superset of `free` and `risky`. The engine has
    #: offered one `run` option per square for a while and this list was
    #: missing, so the only surface that could run was the enumerated one.
    run: list[Square] = Field(default_factory=list)
    #: Where a jump lands that a safe walk doesn't get to, keyed "x,y". #2555.
    jumps: dict[str, JumpDTO] = Field(default_factory=dict)
    #: The same for a side that is climbed with a check. #2200.
    climbs: dict[str, JumpDTO] = Field(default_factory=dict)
    #: The route to each reachable square, keyed "x,y". What the page draws
    #: when the player points at one.
    paths: dict[str, list[Square]] = Field(default_factory=dict)
    #: Why a risky square is risky, keyed "x,y".
    warnings: dict[str, str] = Field(default_factory=dict)
    #: Why there is nowhere to walk, when the page could not tell by itself.
    why_not: str = ""


class EconomyDTO(BaseModel):
    spent: list[str] = Field(default_factory=list)
    buys: dict[str, str] = Field(default_factory=dict)
    #: One action is all there is in a surprise round. #1954.
    surprise: bool = False


class PendingAnswerDTO(BaseModel):
    index: int
    label: str
    squares: list[Square] = Field(default_factory=list)
    #: Only to light while it is pointed at: a click there is not this answer.
    shows: list[Square] = Field(default_factory=list)
    actor: str | None = None


class HabitLineDTO(BaseModel):
    """One case, and what a power does in it: `use`, `ask` or `leave`."""

    line: str
    says: str
    said: str


class HabitListDTO(BaseModel):
    title: str
    lines: list[HabitLineDTO]


class HabitDTO(BaseModel):
    """When one of a hero's powers that answer something asks first. #2447."""

    actor: str
    power: str
    name: str
    lists: list[HabitListDTO]


class PendingHabitDTO(BaseModel):
    """The case a question is about, to settle it for next time."""

    actor: str
    power: str
    line: HabitLineDTO
    #: After "Next time".
    next: str


class PendingDTO(BaseModel):
    """A question a power asked in the middle of resolving.

    "Which ally gets the opening", "where do you shift to". The action is
    genuinely suspended while this is on the wire; see `session.Turnstile`.
    """

    kind: str
    chooser: str
    prompt: str
    answers: list[PendingAnswerDTO]
    #: Where the one it is about stands, to light and not to click. #2264.
    about: list[Square] = Field(default_factory=list)
    default: int = 0
    step: int = 1
    steps: int = 1
    habit: PendingHabitDTO | None = None


class BasicDTO(BaseModel):
    """Something anybody can do that is not a power, whether or not they can now."""

    kind: str
    label: str
    cost: str
    text: str
    #: Why there is no option for it, or None when there is one.
    reason: str | None = None


class RunWayDTO(BaseModel):
    """One way to run from a fight: `carry` the fallen, or go `alone`."""

    how: str
    label: str
    #: Whether the foes follow, and what becomes of whoever they catch.
    says: str


class RunDTO(BaseModel):
    """Whether the party can run from a story's fight. #2245."""

    why_not: str = ""
    ways: list[RunWayDTO] = Field(default_factory=list)
    #: They run as soon as this turn is over.
    soon: bool = False
    #: They ran.
    left: bool = False


class HandDTO(BaseModel):
    id: str
    name: str
    #: The player plays them, and not the computer.
    plays: bool
    #: Here for this fight, and none of the party.
    ally: bool = False


class HandsDTO(BaseModel):
    """Who plays whom in a story's fight. #2399."""

    who: str
    each: list[HandDTO]


class SpendDTO(BaseModel):
    """A hero of the player's own who carries what is gone once used, in a hard fight. The
    page asks before the computer plays them, and until then they keep it. #1102."""

    id: str
    name: str
    what: list[str]
    #: The player plays them now, and so uses it or not without being asked.
    plays: bool


class EncounterStateDTO(BaseModel):
    id: str
    round: int
    seed: int
    status: str
    current: str | None
    awaiting_input: bool
    #: Who decides for the one whose turn it is, if they are dominated. #2587.
    ruled_by: str = ""
    winner: str | None = None
    rounds: int | None = None
    board: BoardDTO
    actors: list[ActorDTO]
    options: list[OptionDTO] = Field(default_factory=list)
    roster: list[PowerDTO] = Field(default_factory=list)
    basics: list[BasicDTO] = Field(default_factory=list)
    economy: EconomyDTO = Field(default_factory=EconomyDTO)
    movement: MovementDTO | None = None
    pending: PendingDTO | None = None
    run: RunDTO | None = None
    hands: HandsDTO | None = None
    spends: list[SpendDTO] = Field(default_factory=list)
    #: When the powers of the hero in hand ask first. #2447.
    habits: list[HabitDTO] = Field(default_factory=list)
    seq: int = 0
    #: How much a level is worth in this fight. Not in the first attempt's
    #: contract; the page ignores what it does not know, and it belongs on
    #: the wire because it changes every number the page is showing.
    scaling: str = "full"


class TermDTO(BaseModel):
    """One named contribution to a build choice's score.

    The weight is already applied, so the terms of a choice sum to its score
    and the page does not need the weights table to explain anything. That is
    the whole reason this is a list of named numbers and not one number.
    """

    name: str
    value: float


class ChoiceDTO(BaseModel):
    """One build option, ranked, with its reasons.

    `label` goes through the same `Wire.power` the fight page uses, so with
    `CE_NAMES=off` it is the ref and nothing else. This is the first surface
    that shows a **race** and a **feat** to a human, which is the largest new
    name surface the project has added, and it must not be the one that leaks.
    """

    ref: str
    label: str
    score: float
    terms: list[TermDTO] = Field(default_factory=list)


class ChargenOptionsDTO(BaseModel):
    """What a character of this class and leg could take, best first.

    **Advisory.** Nothing here is chosen: the page ranks and explains and the
    human picks. The dealer that fields a headless fight samples from the same
    scores, and the two must not be confused -- `sample` lives on the other
    side of this wire and is never called here.
    """

    cls: str
    level: int
    build: str
    #: What the class's page calls that leg. Resolved by `Wire.build`, so it is
    #: the slug again when names are off.
    build_label: str = ""
    primary: str
    secondary: str
    swings_a_weapon: bool
    races: list[ChoiceDTO] = Field(default_factory=list)
    feats: list[ChoiceDTO] = Field(default_factory=list)


# -- the adventuring day ----------------------------------------------------
#
# **The page fixed this shape before the server existed.** `web/app.js`'s day
# panel was written against a `DayStateDTO` that `/api/day` answered with a
# 501, and its own comment is the contract: *"Nothing here is computed. Every
# number is a field of DayStateDTO and every sentence is the server's; this
# panel chooses layout."* So these fields are read off the renderer rather
# than designed, and a field the panel does not read is not here.


class DaySheetDTO(BaseModel):
    """One character at one moment of the day.

    Surges are **personal and do not pool**, which is why this is per
    character and not a party total: a party can hold five surges and be
    unable to spend one, because the character who needs them is not the one
    holding them. The page's own note says that is the reason a day ends when
    it does.
    """

    id: str
    #: Resolved through `Wire`, so it is the wire id again when names are off.
    label: str = ""
    hp: int
    hp_max: int
    surges: int
    surges_max: int
    #: Action points left. Personal too, and one more for every second fight.
    points: int = 0


class DayLegDTO(BaseModel):
    """One fight of the day, and what it cost.

    Three snapshots rather than one, because the interesting figure is a
    difference: `rested` minus `ended` is what the rest bought back, and
    `entering` minus `rested` is what the day has taken for good.
    """

    index: int
    #: The multiple of the printed XP budget this leg was built to.
    scale: float
    #: `pending`, `fighting`, `won`, `lost`, or `drawn`.
    status: str
    rounds: int = 0
    entering: list[DaySheetDTO] = Field(default_factory=list)
    ended: list[DaySheetDTO] = Field(default_factory=list)
    rested: list[DaySheetDTO] = Field(default_factory=list)
    #: The server's sentence about the rest, written with wire ids because an
    #: id is what survives the name switch. The page runs it through the same
    #: rewriter an effect's text goes through.
    rest_text: str = ""
    #: True when a short rest could not heal everybody to full for want of
    #: surges. The cliff the surge curve exists to show.
    exhausted: bool = False


class DayStateDTO(BaseModel):
    """A day of fights, and where in it the party has got to."""

    id: str
    #: The encounter to play now. The page opens it straight after starting a
    #: day or asking for the next leg.
    encounter: str = ""
    #: Which leg is current, by index into `legs`.
    leg: int = 0
    #: Every leg's multiplier, so the page can say what it is walking into
    #: before the leg exists.
    scales: list[float] = Field(default_factory=list)
    legs: list[DayLegDTO] = Field(default_factory=list)
    #: True between a finished fight and the next one being built, which is
    #: when the page offers its button. False while a fight is in progress,
    #: so the button cannot be pressed mid-encounter.
    awaiting_next: bool = False
    finished: bool = False
    #: One sentence, shown when the day ends. The server's words.
    outcome: str = ""
    #: Milestones reached, which is every two completed encounters --
    #: Camille's ruling on #666. Derived, not counted: a separate counter
    #: could disagree with the legs it is counting.
    milestones: int = 0


class SwapDTO(BaseModel):
    """One power a feat traded, and which way round the trade sits today.

    **Two power names per swap, which makes this the largest new name
    surface since `ChoiceDTO`** -- and the same constraint applies for the
    same reason: every label goes through `Wire.power`, so with
    `CE_NAMES=off` each is its ref and nothing else. `#1445` flagged this
    before the DTO existed; it is written here so the next field added
    cannot quietly skip it.

    `holding_drawn` is the whole point of the card. The printed rule is
    *"you can substitute the original power back in after another extended
    rest"*, so the trade is a **toggle** and the page needs to know which
    end it is at -- not merely that a swap exists. True means the drawn
    card is in hand and the rest would put the original back.
    """

    #: The feat that trades. A ref, never a name.
    feat: str
    feat_label: str
    #: The card the feat gave up.
    original: str
    original_label: str
    #: The card it took instead.
    drawn: str
    drawn_label: str
    #: True when the drawn card is the one in hand today.
    holding_drawn: bool


class PartySwapDTO(BaseModel):
    """One saved character and the swaps it could re-tune at a rest."""

    #: Index into the saved party, which is what the apply route takes.
    #: An index rather than a name, because a sheet carries no name a
    #: human gave it and two characters of a class are otherwise
    #: indistinguishable over this wire.
    who: int
    cls: str
    level: int
    build: str
    build_label: str
    swaps: list[SwapDTO] = Field(default_factory=list)


class SavedPartiesDTO(BaseModel):
    """Which saved parties this machine holds. `#1445`.

    **Names a human chose, not refs, and that is safe**: a save name is
    typed by the person playing, so it carries nothing printed and needs
    no `Wire` pass. Every other label on this wire goes through one; this
    is the exception and it is stated so the next field added here is not
    waved through on the same reasoning.
    """

    names: list[str] = Field(default_factory=list)
    #: Those that can be played, with who is in each. #2427.
    groups: list[SavedGroupDTO] = Field(default_factory=list)
    #: The parties waiting at an inn with a place left, the last one played first.
    inns: list[InnDTO] = Field(default_factory=list)


class SavedHeroDTO(BaseModel):
    name: str
    #: "an elf ranger", or the class alone with names off.
    what: str
    level: int
    mini: MiniDTO
    #: How the player picked for the mini to look.
    looks: dict[str, str | int | bool] = Field(default_factory=dict)


class SavedGroupDTO(BaseModel):
    name: str
    heroes: list[SavedHeroDTO]


class InnDTO(BaseModel):
    """A party that gathers at an inn before its adventure. #2427."""

    story: str
    adventure: str
    #: Their names. Nobody yet, when the first hero is still to be made.
    heroes: list[str]
    left: int
    level: int


class PartySwapsDTO(BaseModel):
    """Every swap a saved party could make at its next extended rest.

    Keyed on the save's name, because this reaches a party **a human is
    playing** rather than one dealt for a fight nobody is watching -- which
    is the distinction `#1445` turns on. Dealing a fresh party here would
    report the swaps of a character nobody has.
    """

    name: str
    party: list[PartySwapDTO] = Field(default_factory=list)


class HeroFixDTO(BaseModel):
    """One way to make a greyed pick work, and the answers that do it."""

    label: str
    #: By slot id. An empty ref takes that pick back.
    answers: dict[str, str] = Field(default_factory=dict)


class HeroPowerDTO(BaseModel):
    """A power that comes with a pick: a people's own, a theme's or an item's."""

    name: str
    #: `at-will`, `encounter` or `daily`: which colour its band is.
    usage: str
    text: str = ""


class HeroGivenDTO(HeroPowerDTO):
    """A power the hero has without picking it, and what gives it. #2442."""

    ref: str
    facts: str = ""
    by: str = ""


class HeroOptionDTO(BaseModel):
    """One thing a player could pick while making a hero. #1950."""

    ref: str
    label: str
    #: A line of our own words, there with names on or off.
    facts: str = ""
    #: The whole printed text. Empty with names off.
    text: str = ""
    #: False on a power that is allowed and does not suit the build.
    suits: bool = True
    #: Why this hero could not use it as things stand. It may still be picked.
    why: str = ""
    #: What its page asks for, as printed. Empty with names off.
    wants: str = ""
    #: The part of that which no sheet holds, in our own words.
    unchecked: str = ""
    fixes: list[HeroFixDTO] = Field(default_factory=list)
    #: It cannot be picked at all; `why` says why not.
    closed: bool = False
    #: What it costs beside the pick, for a tag on its border. Its first fix pays that.
    asks: str = ""
    #: What picking it opens up later.
    leads: list[str] = Field(default_factory=list)
    #: The pick already made that this one builds on.
    follows: str = ""
    #: Whose cards it goes well with, for a tag, and how, a line to each way. #1782.
    combo: str = ""
    combos: list[str] = Field(default_factory=list)
    #: Which shelf of a long list it goes on.
    shelf: str = ""
    #: What to write above it and those like it, where the list is in parts.
    heading: str = ""
    #: It raises both abilities this build leans on.
    both: bool = False
    #: The shelves it goes on, where that can be several.
    shelves: list[str] = Field(default_factory=list)
    #: On a power only: `at-will`, `encounter` or `daily`.
    usage: str = ""
    #: The powers that come with it, each printed under its own band.
    powers: list[HeroPowerDTO] = Field(default_factory=list)
    #: One short line for a small card. The rest shows beside the list.
    brief: str = ""
    #: What its paper mini is made of, where it has one.
    mini: MiniDTO | None = None


class HeroSlotDTO(BaseModel):
    """One pick, and what could fill it."""

    #: Sent back beside the ref picked. The same slot keeps the same id.
    id: str
    prompt: str
    picked: str
    suggested: str
    #: A weapon one of the player's feats teaches, which fills this pick. Its first
    #: fix gives the feat back. #2113.
    learnt: str = ""
    options: list[HeroOptionDTO] = Field(default_factory=list)


class HeroGroupDTO(BaseModel):
    """Picks made from one list: *pick 2 of these*."""

    title: str
    note: str = ""
    #: What a button would pick here, in one press.
    suggested: list[str] = Field(default_factory=list)
    #: Small cards, with the whole of one shown beside them.
    browse: bool = False
    #: Whether the list comes best first. If not, it goes from A to Z.
    ranked: bool = True
    slots: list[HeroSlotDTO] = Field(default_factory=list)


class HeroLinkDTO(BaseModel):
    """A button to the step that decides what this one holds."""

    label: str
    step: str


class HeroScoreDTO(BaseModel):
    """One ability score being bought. #2347."""

    slot: str
    label: str
    value: int
    #: What it comes to on the sheet, with the ancestry in, and what that adds to a roll.
    total: int
    modifier: int
    #: What one more costs. 0 at the top.
    cost: int = 0
    #: Why it cannot go up, or down. Empty where it can.
    no_up: str = ""
    no_down: str = ""


class HeroBuyDTO(BaseModel):
    """Buying ability scores: the points, and the six."""

    points: int
    left: int
    scores: list[HeroScoreDTO] = Field(default_factory=list)
    #: The answers that hand every point back.
    fresh: dict[str, str] = Field(default_factory=dict)


class HeroStepDTO(BaseModel):
    key: str
    title: str
    note: str = ""
    link: HeroLinkDTO | None = None
    #: On the Powers step, what comes with the picks made elsewhere. #2442.
    given: list[HeroGivenDTO] = Field(default_factory=list)
    buying: HeroBuyDTO | None = None
    groups: list[HeroGroupDTO] = Field(default_factory=list)


class HeroSheetDTO(BaseModel):
    """The hero as picked so far, with most picks not made yet suggested."""

    title: str
    mini: MiniDTO
    #: Picked when the hero was made. Empty while one is being made.
    looks: dict[str, str | int | bool] = Field(default_factory=dict)
    #: Label and number, in the order to show them.
    numbers: list[tuple[str, int]] = Field(default_factory=list)
    #: Trained in for certain. `unpicked` more are the player's to choose.
    skills: list[str] = Field(default_factory=list)
    unpicked: int = 0
    #: Every language for certain. `unspoken` more are the player's to choose. #2176.
    speaks: list[str] = Field(default_factory=list)
    unspoken: int = 0
    #: The god they follow, once it is picked. #2345.
    god: str = ""
    #: What goes with them, such as "a wolf", once it is picked. #2440.
    beast: str = ""
    holds: str = ""
    belt: str = ""


class GainDTO(BaseModel):
    """One thing a new level gives. #1951."""

    what: str
    name: str
    #: A suggestion the player has not looked at. What they picked, and what the
    #: class gives with nothing to pick, is not one.
    guess: bool = False
    #: What it does, where no step has shown it.
    text: str = ""


class HeroDraftDTO(BaseModel):
    steps: list[HeroStepDTO] = Field(default_factory=list)
    level: int = 1
    hero: HeroSheetDTO
    #: True for a hero gaining a level, not a new one. The next two are its own.
    rising: bool = False
    before: list[tuple[str, int]] = Field(default_factory=list)
    gains: list[GainDTO] = Field(default_factory=list)
    #: Picks an earlier answer made impossible, as the page should say them.
    undone: list[str] = Field(default_factory=list)
    #: Every skill, this hero's number beside the best of the party they join, as
    #: `skilled.beside` tells it. Empty with no party. #2403.
    skills: list[dict[str, Any]] = Field(default_factory=list)
    #: What the party still has nobody for, with this hero in it once the class is picked.
    lacks: list[str] = Field(default_factory=list)
    #: What the player should know before saving: a picked power that will not work.
    warnings: list[str] = Field(default_factory=list)
    #: Names that would suit, for a player who wants one.
    names: list[str] = Field(default_factory=list)
    #: The answers that still stand, by slot id.
    answers: dict[str, str] = Field(default_factory=dict)
