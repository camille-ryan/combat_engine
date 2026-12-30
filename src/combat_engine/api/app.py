"""The web surface.

    uv run uvicorn combat_engine.api.app:app --port 8765

Then open http://127.0.0.1:8765 and play.

`CE_NAMES=off` serves the same game with every printed name replaced by its
id, which is how a hosted deployment runs -- the engine never held a name in
the first place, so nothing has to be stripped, only not looked up.

REST for state and actions, server-sent events for the log. Both are what the
page already speaks: it came over from the first attempt unchanged, and the
consumer defines the contract.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from combat_engine.engine.events import RoundStart
from combat_engine.story import Party, llm, tavern
from combat_engine.story import beat as beat_mod
from combat_engine.story.module import ModuleError
from combat_engine.story.save import Campaign, Persona, SaveError

from . import asks, crew, dto, feedback, render, replay, restart, whose
from . import day as day_mode
from . import hero as hero_mode
from . import looks as looks_mode
from . import story as story_mode
from .seat import StoryFight
from .session import SESSIONS, Session
from .story import STORIES
from .wire import foe_named, hero_asked, names_enabled

WEB = Path(__file__).resolve().parents[3] / "web"

app = FastAPI(title="combat-engine")
app.include_router(restart.router)
app.include_router(feedback.router)


class NewRecording(BaseModel):
    """A fight to play with nobody watching, so it can be watched afterwards."""

    level: int = 1
    seed: int | None = None
    scaling: str = "full"


class Note(BaseModel):
    """One judgement, pinned to one decision.

    Deliberately loose about `note` and strict about where it points: the whole value of a
    comment is that it says *which* decision, and a free-text field nobody can locate
    again is worth nothing.
    """

    round: int = 0
    actor: str = ""
    seq: int = 0
    action: str = ""
    note: str = ""


class NewEncounter(BaseModel):
    """Every field is blank-means-default, and the defaults live here.

    A client that filled them in would be a second copy of the defaults, and
    it would write the composition of the default party into a static asset.
    """

    level: int = 1
    seed: int | None = None
    pcs: list[str] | None = None
    enemies: list[str] | None = None
    scaling: str = "full"
    #: The multiple of the printed XP budget to field. **Honoured now**: this
    #: was "accepted and ignored; the page sends it" until `story.budget`
    #: grew a scale, so the single-fight form's difficulty box did nothing.
    #: Ignored when `enemies` names the monsters, which `field_encounter`
    #: decides rather than this.
    scale: float | None = None
    #: A saved group to fight with. It sets the level, and `pcs` is not read. #2147.
    group: str = ""


class ActRequest(BaseModel):
    actor_id: str | None = None
    action_index: int
    #: For a power on "up to N creatures": the ones picked. #2461.
    targets: list[str] = Field(default_factory=list)


class DecideRequest(BaseModel):
    actor_id: str | None = None
    answer_index: int


class AimRequest(BaseModel):
    """A click on the board.

    With no `power_index` it is a move, and `mode` says which of the three
    ways of moving is meant -- "move", "shift" or "run", defaulting to a
    walk. With one, it is that entry of the roster aimed at the square -- at
    whatever is standing there, or at that square as the origin of a burst
    or a blast.
    """

    actor_id: str | None = None
    square: tuple[int, int]
    power_index: int | None = None
    mode: str | None = None


def _session(encounter_id: str) -> Session:
    found = SESSIONS.get(encounter_id)
    if found is None:
        raise HTTPException(404, f"no encounter {encounter_id}")
    return found


def _moving(encounter_id: str) -> Session:
    """The fight the player is about to do something in. Its beginning is over. #2384."""
    session = _session(encounter_id)
    session.opening = None
    return session


@app.get("/api/health")
async def health() -> dict[str, bool | str]:
    return {"ok": True, "names": names_enabled()}


def _group(name: str) -> tuple[Party, list[str], int]:
    """A saved group, rested, with its heroes' names and level. The file is only
    read: what a fight here costs them is forgotten. #2147."""
    from combat_engine.story import save

    if not save.party_path(name).exists():
        raise HTTPException(404, f"there is no saved group called {name}")
    try:
        party = save.load_party(name)
    except SaveError as exc:
        raise HTTPException(409, str(exc)) from exc
    if not party.sheets:
        raise HTTPException(409, f"{name} has no heroes in it yet")
    party.rest(extended=True)
    names = [p.name for p in save.load_personas(name)]
    return party, names, round(sum(s.level for s in party.sheets) / len(party.sheets))


def _people(group: str, party: Party) -> list[Persona]:
    """Who each hero of a saved group is. An older file may leave some out."""
    from combat_engine.story import save

    known = Campaign(module="", party=party, personas=save.load_personas(group))
    return [known.persona(at) for at in range(len(party.sheets))]


def _classes(names: list[str] | None) -> list[str] | None:
    """The party box, read. What is no class, or no race and class, is said back.
    #2171, #2175."""
    try:
        return [hero_asked(name) for name in names] if names else names
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.post("/api/encounter")
def create_encounter(body: NewEncounter | None = None) -> dto.EncounterStateDTO:
    body = body or NewEncounter()
    seed = body.seed if body.seed is not None else _draw()
    party, names, level = _group(body.group) if body.group else (None, [], body.level)
    try:
        session = Session.create(
            seed=seed,
            level=level,
            scaling=body.scaling,
            pcs=None if party else _classes(body.pcs),
            enemies=[foe_named(e) for e in body.enemies] if body.enemies else None,
            scale=body.scale if body.scale else 1.0,
            party=party,
            names=names,
            group=body.group,
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    SESSIONS[session.id] = session
    return render.state(session)


@app.get("/api/encounter/{encounter_id}")
def read_encounter(encounter_id: str) -> dto.EncounterStateDTO:
    session = _session(encounter_id)
    session.settled()
    return render.state(session)


@app.post("/api/encounter/{encounter_id}/open")
def open_encounter(encounter_id: str) -> dto.EncounterStateDTO:
    """The board to show first: as the fight began, the first time it is asked for, and
    after that as it stands. #2384."""
    session = _session(encounter_id)
    session.settled()
    opening, session.opening = session.opening, None
    if opening is None:
        return render.state(session)
    # Nobody was asked for a move yet when that was drawn, and the page may ask now. #1102.
    opening.spends = [dto.SpendDTO.model_validate(one) for one in session.spends()]
    return opening


# Declared `def`, not `async def`, and deliberately. Everything below this
# line runs a slice of the fight, which is ordinary blocking Python --
# `async def` would run it *on* the event loop, and while it ran the event
# stream could not drain. A fight at speed then wedged the page: the POST
# never answered, the stream never advanced, and a reload waited for both.
# FastAPI gives a plain `def` a worker thread, which is what this wants.
@app.post("/api/encounter/{encounter_id}/act")
def act(encounter_id: str, body: ActRequest) -> dto.EncounterStateDTO:
    session = _moving(encounter_id)
    if not session.awaiting:
        raise HTTPException(409, "not waiting for a decision")
    try:
        whom = render.picked(session, body.action_index, body.targets)
    except LookupError as exc:
        raise HTTPException(409, str(exc)) from exc
    try:
        session.act(body.action_index, whom)
    except IndexError as exc:
        raise HTTPException(400, str(exc)) from exc
    return render.state(session)


class NewLooks(BaseModel):
    actor_id: str
    looks: dict[str, str | int | bool] = Field(default_factory=dict)


@app.post("/api/encounter/{encounter_id}/looks")
def dress(encounter_id: str, body: NewLooks) -> dict[str, bool]:
    """A saved hero's mini, changed on the table and kept with the group. #1900."""
    session = _session(encounter_id)
    eid = session.wire.eid(body.actor_id)
    if eid not in session.saved:
        raise HTTPException(409, "only a saved hero's looks are kept")
    sheet = session.saved[eid]
    sheet.looks = looks_mode.clean(body.looks)
    at = list(session.saved).index(eid)
    return {"kept": looks_mode.keep(session.group, at, sheet.cls, sheet.race, sheet.looks)}


@app.post("/api/encounter/{encounter_id}/decide")
def decide(encounter_id: str, body: DecideRequest) -> dto.EncounterStateDTO:
    """Answer a question a power asked while it was resolving."""
    session = _moving(encounter_id)
    if session.gate.question is None:
        raise HTTPException(409, "nothing to decide")
    session.answer(body.answer_index)
    return render.state(session)


@app.post("/api/encounter/{encounter_id}/aim")
def aim(encounter_id: str, body: AimRequest) -> dto.EncounterStateDTO:
    """Point at a square and do the thing that means.

    This **acts**. It is how the board is played -- clicking a square is the
    ordinary way to move and to attack, and the enumerated action list beside
    it is the same set of choices written out. So it resolves the click to
    one of those options and takes it, rather than being a preview: the two
    modes differ in what a player is shown, never in what the engine accepts.
    """
    session = _moving(encounter_id)
    if not session.awaiting:
        raise HTTPException(409, "not waiting for a decision")
    square = tuple(body.square)
    try:
        if body.power_index is None:
            session.walk_to(square, mode=body.mode or "move")
        else:
            session.aim(body.power_index, square)
    except LookupError as exc:
        raise HTTPException(409, str(exc)) from exc
    return render.state(session)


@app.post("/api/encounter/{encounter_id}/end")
def end_turn(encounter_id: str) -> dto.EncounterStateDTO:
    session = _moving(encounter_id)
    session.end_turn()
    return render.state(session)


class Hands(BaseModel):
    """The same from inside a fight: `who` for everybody, or one of them by `actor_id`."""

    who: whose.Who | None = None
    actor_id: str = ""
    plays: bool = False


class Habit(BaseModel):
    """What one hero's power does in one case: `use`, `ask` or `leave`."""

    actor: str
    power: str
    line: str
    said: str


@app.post("/api/encounter/{encounter_id}/habit")
def habit(encounter_id: str, body: Habit) -> dto.EncounterStateDTO:
    """When a power that answers something asks first. Any time, also while it asks. #2447."""
    session = _session(encounter_id)
    eid = session.wire.eid(body.actor)
    if eid is None or not asks.mine(session, eid):
        raise HTTPException(409, "That hero is not yours to play.")
    try:
        asks.choose(session, eid, body.power, body.line, body.said)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    return render.state(session)


@app.post("/api/encounter/{encounter_id}/hands")
def hands(encounter_id: str, body: Hands) -> dto.EncounterStateDTO:
    """Take a hero over, or hand one to the computer, in the middle of a fight. #2399."""
    session = _moving(encounter_id)
    if not isinstance(session, StoryFight) or session.seat is None or session.over:
        raise HTTPException(409, "Only in a story's fight, and while it lasts.")
    try:
        if body.who is not None:
            whose.choose(session.seat.story, body.who)
        else:
            eid = session.wire.eid(body.actor_id)
            session.seat.take(-1 if eid is None else eid, body.plays)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    return render.state(session)


class Spending(BaseModel):
    """May this hero use up what they carry, in this fight?"""

    actor_id: str
    yes: bool = False


@app.post("/api/encounter/{encounter_id}/spend")
def spend(encounter_id: str, body: Spending) -> dto.EncounterStateDTO:
    """What the player says of their own hero's oils and poisons. #1102."""
    session = _moving(encounter_id)
    if not isinstance(session, StoryFight) or session.seat is None or session.over:
        raise HTTPException(409, "Only in a story's fight, and while it lasts.")
    session.settled()
    eid = session.wire.eid(body.actor_id)
    try:
        session.seat.allow(session.world, -1 if eid is None else eid, body.yes)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    return render.state(session)


class Running(BaseModel):
    """`carry` the fallen along, or go `alone`."""

    how: str


@app.post("/api/encounter/{encounter_id}/run")
def run_away(encounter_id: str, body: Running) -> dto.EncounterStateDTO:
    """The party runs from a story's fight. #2245."""
    session = _moving(encounter_id)
    if not isinstance(session, StoryFight):
        raise HTTPException(409, "Only a story's fight can be run from.")
    try:
        session.run(body.how)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    return render.state(session)


@app.get("/api/encounter/{encounter_id}/events")
async def events(encounter_id: str, request: Request, from_: int = 0) -> StreamingResponse:
    session = _session(encounter_id)
    cursor = int(request.query_params.get("from", from_))
    return StreamingResponse(_stream(session, cursor, request), media_type="text/event-stream")


async def _stream(session: Session, cursor: int, request: Request) -> AsyncIterator[str]:
    """Replay from `cursor`, then follow.

    Replaying from the start is what a reconnect does, so every event has to
    arrive exactly once whether the client has been listening or not.

    The frame is named `encounter_event` because that is the name the page
    listens for. Calling it anything else does not error anywhere -- the
    events simply arrive and are dropped on the floor, and the log stays
    empty with nothing to say why.

    `id:` carries the seq so a browser's own `Last-Event-ID` reconnect
    resumes where it left off rather than replaying the fight.
    """
    telling = render.Telling()
    for event in session.world.bus.log[:cursor]:
        telling.add(event)
    telling.close()  # told before this reader came
    # The round as of the line being told. The fight itself may be a round ahead.
    at = next((e.round for e in reversed(session.world.bus.log[:cursor])
               if isinstance(e, RoundStart)), 1)

    def sentence(done: tuple[list, render.Whose | None]) -> str | None:
        """One finished span as one readable line."""
        text, bits = telling.tell(session, done)
        if not text:
            return None
        payload = {
            "round": at,
            "seq": done[0][-1].seq + 1,
            "text": text,
            "bits": [b.model_dump() for b in bits],
        }
        return f"event: narration\ndata: {json.dumps(payload)}\n\n"

    said = 0

    def lines(upto: int) -> list[str]:
        """The story's lines from before that event, after the sentence in hand."""
        nonlocal said
        out: list[str] = []
        while said < len(session.told) and session.told[said][0] <= upto:
            out += [f for f in [sentence(telling.close())] if f]
            _, text, *about = session.told[said]
            telling.cut()
            payload = {"n": said, "text": text, "about": about[0] if about else None}
            out.append(f"event: told\ndata: {json.dumps(payload)}\n\n")
            said += 1
        return out

    while True:
        if await request.is_disconnected():
            return
        for frame in lines(cursor):
            yield frame
        log = session.world.bus.log
        if cursor >= len(log):
            # Caught up. Close whatever sentence is open, so the last thing
            # that happened is on screen rather than waiting for the next.
            frame = sentence(telling.close())
            if frame:
                yield frame
            yield ": keep-alive\n\n"
            # Short: this is how long the board lags a click, and a quarter
            # of a second of it is plainly visible.
            await asyncio.sleep(0.02)
            continue
        while cursor < len(log):
            # Asked here as well as at the top. A fast fight -- the page at
            # "instant" plays five hundred events in a few seconds -- keeps
            # this inner loop busy, and the outer check is not reached until
            # the log runs dry. So a reader that has gone away is noticed
            # only when the fight pauses, and until then the connection is
            # held open: two live streams at once, and a page reload that
            # never reaches network idle.
            if await request.is_disconnected():
                return
            for frame in lines(cursor):
                yield frame
            event = log[cursor]
            cursor += 1
            frame = sentence(telling.add(event))
            if frame:
                yield frame
            if isinstance(event, RoundStart):
                at = event.round
            payload = render.event_dto(session, event).model_dump()
            yield (
                f"id: {payload['seq']}\n"
                f"event: encounter_event\n"
                f"data: {json.dumps(payload)}\n\n"
            )


@app.get("/api/chargen/options")
def chargen_options(
    cls: str = "fighter", level: int = 1, build: str = "", race: str = ""
) -> dto.ChargenOptionsDTO:
    """Every race and feat this character could take, ranked, with reasons.

    **Advice, not a decision.** The page sorts and explains; the human picks.
    `chargen.choices.sample` is the other consumer of these scores and it is
    deliberately not called here -- a dealer chooses for a fight nobody is
    watching, and this endpoint exists precisely so somebody can watch.

    Ranked once and returned whole rather than paged: 46 races and ~400 feats
    is a list the page can hold, and a score is only readable beside the ones
    it beat.
    """
    from combat_engine import chargen
    from combat_engine.chargen import choices

    from .wire import Wire, names_enabled

    if cls not in chargen.CLASSES:
        raise HTTPException(404, f"no such class: {cls}")
    leg = chargen.build_of(cls, build)
    # A `Wire` with no world: `power` needs only whether names are on, and
    # with them off it answers the ref -- which is what this must serve.
    naming = Wire(show_names=names_enabled())

    def out(ranked: list) -> list[dto.ChoiceDTO]:
        return [
            dto.ChoiceDTO(
                ref=choice.ref,
                label=naming.power(choice.ref),
                score=round(choice.score, 2),
                terms=[
                    dto.TermDTO(name=name, value=round(value, 2))
                    for name, value in choice.why
                ],
            )
            for choice in ranked
        ]

    return dto.ChargenOptionsDTO(
        cls=cls,
        level=level,
        build=leg.name,
        build_label=naming.build(cls, leg.name),
        primary=leg.primary.value,
        secondary=leg.secondary.value,
        swings_a_weapon=choices.swings_a_weapon(cls, leg),
        races=out(choices.race_options(cls, level, leg)),
        feats=out(
            choices.feat_options(
                choices.legal_feats(cls, level, leg, race), cls, leg
            )
        ),
    )


@app.get("/api/chargen/classes")
def chargen_classes() -> list[dict[str, object]]:
    """The classes and their legs, which is what the page's two pickers need."""
    from combat_engine import chargen

    from .wire import Wire, names_enabled

    naming = Wire(show_names=names_enabled())
    return [
        {
            "cls": name,
            "builds": [
                {
                    "name": leg.name,
                    # Named by the wire, not by the page: `web/CLAUDE.md` is
                    # explicit that the server decides and the page draws, and
                    # a printed name is exactly the kind of thing the page must
                    # not work out for itself.
                    "label": naming.build(name, leg.name),
                    "primary": leg.primary.value,
                    "secondary": leg.secondary.value,
                }
                for leg in chargen.BUILDS.get(name, ())
            ],
        }
        for name in sorted(chargen.CLASSES)
    ]


@app.get("/api/party")
def saved_parties() -> dto.SavedPartiesDTO:
    """Which saved parties exist, so a page can offer a picker. `#1445`.

    **The prerequisite step 4 was missing.** `/api/party/{name}/swaps`
    is keyed on a save name and no page knew one -- `story.js` has no
    save-name concept and `chargen.js` never touches a saved party -- so
    the swap surface could be read and written over HTTP and still not be
    reachable by a human.

    Reads `save.party_names`, which is **not** `save.names`. That one
    lists campaigns and used to list parties as well, because `*.json`
    matches `*.party.json`; see its docstring.
    """
    from combat_engine.story import save

    names, groups = save.party_names(), []
    for name in names:
        # One that can't be read, or has nobody in it, is no group to play with.
        with contextlib.suppress(HTTPException, ValueError, KeyError, TypeError):
            party, _, _ = _group(name)
            groups.append(dto.SavedGroupDTO(name=name, heroes=[
                dto.SavedHeroDTO(name=who.name, what=story_mode.what(sheet), level=sheet.level,
                                 mini=hero_mode.face(sheet), looks=sheet.looks)
                for sheet, who in zip(party.sheets, _people(name, party), strict=True)]))
    return dto.SavedPartiesDTO(names=names, groups=groups,
                               inns=[dto.InnDTO(**inn) for inn in story_mode.inns()])


@app.get("/api/party/{name}/swaps")
def party_swaps(name: str) -> dto.PartySwapsDTO:
    """Every swap a **saved** party could re-tune at its next extended rest.

    `#1445`: *"No page offers the rest-time power swap, so a human player
    cannot make it."* Camille's ruling on `#1441` is why it is a page and
    not a policy term:

    > *"I don't think AI ever needs to take this feat or make a swap. [...]
    > I would still like, however, to have it available for human players
    > and for them to have the ability to make that swap."*

    **A saved party, never a dealt one**, which is the distinction the
    issue turns on -- dealing a fresh one here would report the swaps of a
    character nobody is playing. `#1445` said that needed `#793`'s
    "load this human's party" work; it does not. `save.load_party` and
    `Sheet.character` both already exist, and a `Character` rebuilt from a
    sheet's explicit powers and feats reproduces the same `swapped:`
    records as the dealt one -- measured identical on all of them.

    **`save.load_party` raises `SystemExit` on a missing file**, which
    would take the server down rather than answer, so the existence check
    is here and not left to it.

    The **apply** half is deliberately absent, and `#1707` is why rather
    than this being unfinished: a retrain does not survive a save round
    trip. Measured -- flipping `f2441` gives `holding_drawn=False`, and a
    powers-and-feats round trip puts it back to `True` while `f2443`'s
    swap disappears entirely. `power_swap` re-derives the trade from the
    hand, so the `option:` record has to persist and `Sheet` has no field
    for it. Offering a button that silently undoes itself is worse than
    offering none.
    """
    from combat_engine import chargen
    from combat_engine.engine.components import Build
    from combat_engine.engine.ecs import World
    from combat_engine.engine.events import Bus
    from combat_engine.engine.grid import Grid
    from combat_engine.engine.rng import Rng
    from combat_engine.story import save

    from .wire import Wire, names_enabled

    if not save.party_path(name).exists():
        raise HTTPException(404, f"no saved party: {name}")
    # **The existence check above answers 404 and is right to**, but it
    # cannot cover a file that EXISTS at a version this build cannot read.
    # Measured: a party at version 99 raised `SystemExit` out of the
    # request and took the server down, because the raise was a
    # `BaseException`. 409, because the client cannot fix it by changing
    # the request -- the stored file is the thing that conflicts. #1852.
    try:
        party = save.load_party(name)
    except save.SaveError as exc:
        raise HTTPException(409, str(exc)) from exc
    naming = Wire(show_names=names_enabled())

    out: list[dto.PartySwapDTO] = []
    for index, sheet in enumerate(party.sheets):
        who = sheet.character
        # **Spawned to recover the records, because a sheet does not hold
        # them.** `swaps_on_rest` reads `option:`/`swapped:` entries that
        # `power_swap` wrote during the draw, and those live in
        # `Build.choices` on an entity rather than on the sheet -- which is
        # the same gap #1707 is about, seen from the read side. A throwaway
        # world is cheap and is the only way to ask today.
        world = World(bus=Bus(), grid=Grid(12, 12), rng=Rng(sheet.level))
        eid = chargen.spawn(world, who, (3, 3))
        build = world.get(eid, Build)
        swaps = chargen.swaps_on_rest(who, choices=(build.choices if build else ()) or ())
        out.append(dto.PartySwapDTO(
            who=index,
            cls=sheet.cls,
            level=sheet.level,
            build=sheet.build,
            build_label=naming.build(sheet.cls, sheet.build),
            swaps=[
                dto.SwapDTO(
                    feat=s.feat,
                    feat_label=naming.power(s.feat),
                    original=s.original,
                    original_label=naming.power(s.original),
                    drawn=s.drawn,
                    drawn_label=naming.power(s.drawn),
                    holding_drawn=s.holding_drawn,
                )
                for s in swaps
            ],
        ))
    return dto.PartySwapsDTO(name=name, party=out)


class ApplySwap(BaseModel):
    """Which character re-tunes which feat's trade.

    `who` is an index into the saved party and not a name, for the reason
    `PartySwapDTO.who` already gives: a sheet carries no name a human gave
    it and two characters of a class are otherwise indistinguishable over
    this wire.
    """

    who: int
    feat: str


@app.post("/api/party/{name}/swaps")
def apply_party_swap(name: str, body: ApplySwap) -> dto.PartySwapsDTO:
    """*"You can substitute the original power back in after another
    extended rest."* -- the apply half of `#1445`.

    **Blocked on `#1707` until `397fb7d6`**, and the reason is worth
    keeping: a `Sheet` had no field for the `option:`/`swapped:` records,
    so a re-tune was re-derived away on the next load. A button that
    silently undoes itself is worse than no button, which is why the read
    route shipped alone and said so.

    Both halves of the sheet are written, because the hand alone cannot
    say which way a trade sits -- `power_swap` takes the original out of
    `powers` and the feat's body hands the drawn card over at board time,
    so a sheet that recorded only `powers` loses the choice. `#1707` has
    the measurement.

    **The personas are read and handed back.** `save_party` takes them as
    a separate argument and writes them into the same file, so saving
    without them is a silent wipe of who the party are -- there is nothing
    in the party half to notice it.

    Returns the whole party's swaps rather than the one that changed, so
    the page re-renders from one answer and cannot drift from the file.
    """
    import dataclasses

    from combat_engine import chargen
    from combat_engine.engine.components import Build
    from combat_engine.engine.ecs import World
    from combat_engine.engine.events import Bus
    from combat_engine.engine.grid import Grid
    from combat_engine.engine.rng import Rng
    from combat_engine.story import save

    if not save.party_path(name).exists():
        raise HTTPException(404, f"no saved party: {name}")
    # **The existence check above answers 404 and is right to**, but it
    # cannot cover a file that EXISTS at a version this build cannot read.
    # Measured: a party at version 99 raised `SystemExit` out of the
    # request and took the server down, because the raise was a
    # `BaseException`. 409, because the client cannot fix it by changing
    # the request -- the stored file is the thing that conflicts. #1852.
    try:
        party = save.load_party(name)
    except save.SaveError as exc:
        raise HTTPException(409, str(exc)) from exc
    if not 0 <= body.who < len(party.sheets):
        raise HTTPException(
            404,
            f"no character {body.who} in {name}: it has "
            f"{len(party.sheets)}",
        )
    personas = save.load_personas(name)
    sheet = party.sheets[body.who]

    # **Spawned to recover the live records**, the same way the read route
    # does and for the same reason: they are a component on an entity.
    # Reading them from the sheet instead would answer `[]` for every
    # party that has never re-tuned, and `retrain_on_rest` would then
    # refuse a swap the character really has.
    world = World(bus=Bus(), grid=Grid(12, 12), rng=Rng(sheet.level))
    eid = chargen.spawn(world, sheet.character, (3, 3))
    held = world.get(eid, Build)
    said = sorted((held.choices if held else ()) or ())

    try:
        who, after = chargen.retrain_on_rest(
            sheet.character, body.feat, choices=said)
    except ValueError as exc:
        # `retrain_on_rest` raises rather than returning the sheet
        # unchanged, deliberately, so this is a real refusal and not a
        # missing branch. The message quotes the printed reason.
        raise HTTPException(400, str(exc)) from exc

    party.sheets[body.who] = dataclasses.replace(
        sheet,
        powers=list(who.powers or []),
        choices=sorted(after),
    )
    save.save_party(party, name, personas)
    return party_swaps(name)


class NewDay(BaseModel):
    """A day of fights. Blank means default, as `NewEncounter` does.

    `scales` is the page's row of per-encounter multipliers. Absent or empty
    falls back to `day.scales(4)`, which is the same curve those boxes ship
    pre-filled with.
    """

    level: int = 1
    seed: int | None = None
    pcs: list[str] | None = None
    scaling: str = "full"
    scales: list[float] | None = None
    #: A saved group to fight with, as in `NewEncounter`.
    group: str = ""


@app.post("/api/day")
def start_day(body: NewDay | None = None) -> dto.DayStateDTO:
    """Deal a party, set out the legs, and field the first fight.

    The first encounter is built here rather than on a second call, because
    the page opens `day.encounter` straight after this returns -- a day that
    answered with no fight would be a day the player has to poke twice to
    start.
    """
    body = body or NewDay()
    seed = body.seed if body.seed is not None else _draw()
    party, names, level = _group(body.group) if body.group else (None, [], body.level)
    try:
        the_day = day_mode.Day.create(
            seed=seed,
            level=level,
            scaling=body.scaling,
            pcs=None if party else _classes(body.pcs),
            want=body.scales,
            party=party,
            names=names,
            group=body.group,
        )
        session = the_day.build_leg()
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    day_mode.DAYS[the_day.id] = the_day
    SESSIONS[session.id] = session
    return the_day.state()


@app.get("/api/day/{day_id}")
def read_day(day_id: str) -> dto.DayStateDTO:
    """Where the day has got to.

    **This is what advances it.** `Day.settle` runs from here, so the page's
    ordinary poll closes a finished leg -- harvest the wear, take the short
    rest, record the curve. There is no moment the client has to report, and
    a client that stops asking leaves the day where it was rather than
    half-closed.
    """
    the_day = day_mode.DAYS.get(day_id)
    if the_day is None:
        raise HTTPException(404, "no such day")
    return the_day.state(SESSIONS.get(the_day.session_id))


@app.post("/api/day/{day_id}/next")
def next_leg(day_id: str) -> dto.DayStateDTO:
    """Walk into the next encounter."""
    the_day = day_mode.DAYS.get(day_id)
    if the_day is None:
        raise HTTPException(404, "no such day")
    the_day.state(SESSIONS.get(the_day.session_id))
    if the_day.finished:
        raise HTTPException(409, "the day is over")
    try:
        session = the_day.build_leg()
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    SESSIONS[session.id] = session
    return the_day.state()


def _draw() -> int:
    """A seed, when the client did not pick one. Kept, so a fight repeats."""
    import secrets

    return secrets.randbelow(1 << 31)


# -- replays ---------------------------------------------------------------
#
# **Read-only, and that is the point.** There is deliberately no `act`, `aim`, `decide` or
# `end` under `/api/replay/`: a recording is a thing that already happened and nothing here
# can change a fight. The one write is `note`, and it touches a log.


@app.post("/api/replay")
def record_replay(body: NewRecording | None = None) -> dict:
    """Play a fight headless and keep it. Blocking, hence a plain `def`.

    About seven seconds at level 10, which is too long for the event loop -- the same
    argument the encounter routes above make, for the same reason.
    """
    body = body or NewRecording()
    seed = body.seed if body.seed is not None else _draw()
    try:
        got = replay.record(seed, body.level, scaling=body.scaling)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"name": got["name"], "rounds": got["rounds"], "winner": got["winner"]}


@app.get("/api/replay")
async def list_replays() -> list[dict]:
    return replay.listing()


@app.get("/api/replay/{name}")
async def read_replay(name: str) -> dict:
    got = replay.read(name)
    if got is None:
        raise HTTPException(404, f"no recording {name}")
    return got


@app.post("/api/replay/{name}/note")
async def add_note(name: str, body: Note) -> dict:
    if not replay.note(name, body.model_dump()):
        raise HTTPException(404, f"no recording {name}")
    return {"ok": True}


class NewStory(BaseModel):
    """A campaign to open. Blank means the fixture, as elsewhere here.

    `module` is a path the person running the server chose, and it is
    **their own file** -- `modules/` is git-ignored and nothing ships one.
    The fixture is the default so the page is playable out of the box and
    so `browser.py` has something to click that is ours.
    """

    module: str = "scripts/fixtures/modules/sunken-mill.json"
    seed: int = 0
    #: The party wins every fight without one being played. A settings
    #: toggle on the page. It must stay visible: `story/CLAUDE.md` says god
    #: mode hands over every fight and says so every time, which is why the
    #: banner arrives as a `note` line rather than being swallowed here.
    god: bool = False
    #: No model at all -- canned answers, the path `check.py` runs. The
    #: page offers it so a machine with no ollama can still be played.
    scripted: bool = False
    #: `ready` deals a party. `own` is the player's: a saved `group` or nobody
    #: yet, filled up at the inn. #1768.
    heroes: Literal["ready", "own"] = "ready"
    group: str = ""
    #: Whom the player plays in a fight, on the board. A page from before the choice
    #: sends yes or no. #2161, #2399.
    fights: whose.Who | bool = ""
    #: When the player's last hero dies: the story ends, or they go on as a companion. #2198.
    on_death: Literal["end", "companion"] = "end"


class PlayOn(BaseModel):
    """The next adventure's file, as `/next` gave it."""

    module: str


class Wearing(BaseModel):
    """Put `ref` on in `place`. With no `ref`, take off what is there."""

    ref: str = ""
    place: str = ""
    #: Or choose what an item asks: the line of it that asks, and what was picked. #2520.
    row: str = ""
    picked: list[str] = Field(default_factory=list, max_length=20)


class Trading(BaseModel):
    """Buy one `ref` of that `level`, or sell one out of the pack: to the shop, or with a
    `dealer` to them. `page` is the hero whose page is asked for after, if not the same."""

    ref: str
    level: int = 0
    sells: bool = False
    dealer: str = ""
    way: str = ""
    least: int = 0
    page: int | None = None


class AskBack(BaseModel):
    """Which of the things out for sale."""

    id: int


class Raise(BaseModel):
    """Which of the dead, as `raisable` numbers them."""

    at: int


class Crew(BaseModel):
    """A group to keep: its name, who is in it, and as they are now or as they were made."""

    name: str
    who: list[str]
    now: bool = False
    #: Write over the group that has this name.
    over: bool = False


class Read(BaseModel):
    """Which language, as `unread` has it."""

    language: str


class Ready(BaseModel):
    """Which hero, which of their places, and what fills it. All three as `readies` has them."""

    slot: int
    place: str
    ref: str


class Cure(BaseModel):
    """Which hero, and of what. Both as `ill` has them."""

    slot: int
    ref: str


class Ask(BaseModel):
    """Whose healing surge pays for an answer. None is gold."""

    slot: int | None = None


class Rest(BaseModel):
    night: bool = False


class Said(BaseModel):
    """What the person's character says and does this beat."""

    speech: str = ""
    doing: str = ""
    #: The same as the player typed it, to be read here: `how` is `say` or `do` where they
    #: said which, and empty where they left it to us. #2352.
    line: str = Field("", max_length=4000)
    how: Literal["", "say", "do"] = ""
    #: The player tries it themselves, whoever the line asks. #2381.
    mine: bool = False
    #: Which of the choices offered, where the question had some.
    pick: int | None = None


class Typed(BaseModel):
    line: str = Field("", max_length=4000)
    how: Literal["", "say", "do"] = ""
    #: The story it is typed in, for who would try it.
    story: str = ""


@app.post("/api/heard")
def heard_line(body: Typed) -> dict[str, str | list[list[str]]]:
    """How a typed line would be taken, and which companions it asks to try something, for
    the page to show before it is sent. #2352, #2381."""
    speech, doing = story_mode.heard_as(body.line, body.how)
    asked = story_mode.who_tries(_story(body.story), body.line) if body.story else []
    return {"speech": speech, "doing": doing, "who": asked}


def _story(story_id: str) -> story_mode.Story:
    found = STORIES.get(story_id)
    if found is None:
        try:
            found = story_mode.reopen(story_id, director=_director)
        except (OSError, ModuleError, SaveError, ValueError) as exc:
            raise HTTPException(404, f"no story {story_id}") from exc
    return found


def _director(made: story_mode.Story) -> beat_mod.Director:
    """Scripted or live, decided once when the campaign opens.

    **`roles_for` reads a file a person writes**, so a malformed
    `saves/<id>.roles.json` reaches this from `POST /api/story/<id>/advance`.
    It raised `SystemExit` until `#1852` -- a `BaseException`, so the
    request died rather than answering. 409 for the same reason the party
    version mismatch gets one: the client cannot fix it by changing the
    request, the stored file is what conflicts.
    """
    if made.scripted:
        return beat_mod.Director(scripted=True)
    try:
        return beat_mod.Director(roles=llm.roles_for(made.module.id))
    except llm.RoleError as exc:
        raise HTTPException(409, str(exc)) from exc


@app.post("/api/story")
def create_story(body: NewStory | None = None) -> dict:
    ask = body or NewStory()
    try:
        made = story_mode.start(ask.module, seed=ask.seed, god=ask.god,
                                heroes=ask.heroes, group=ask.group,
                                scripted=ask.scripted,
                                fights=ask.fights,
                                on_death=ask.on_death)
    except (OSError, ModuleError, SaveError) as exc:
        raise HTTPException(400, str(exc)) from exc
    return story_mode.state(made)


@app.get("/api/story/{story_id}")
def read_story(story_id: str) -> dict:
    return story_mode.state(_story(story_id))


@app.post("/api/story/{story_id}/wake", status_code=204)
def wake_story(story_id: str) -> None:
    """The page is open, or somebody is typing: have the storyteller ready. #2369."""
    made = _story(story_id)
    story_mode.wake(made, _director(made).roles)


class Whose(BaseModel):
    """Who plays in the fights: everybody at once by `who`, or one hero by `slot`."""

    who: whose.Who | None = None
    slot: int = -1
    plays: bool = False


@app.post("/api/story/{story_id}/hands")
def hands_story(story_id: str, body: Whose) -> dict:
    """Change who plays whom in the fights, at any time. #2399."""
    made = _story(story_id)
    try:
        if body.who is not None:
            whose.choose(made, body.who)
        else:
            whose.hand(made, body.slot, body.plays)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    return story_mode.state(made)


@app.post("/api/story/{story_id}/advance")
def advance_story(story_id: str) -> dict:
    made = _story(story_id)
    story_mode.advance(made, director=_director(made))
    return story_mode.state(made)


@app.post("/api/story/{story_id}/rest")
def rest_story(story_id: str, body: Rest) -> dict:
    made = _story(story_id)
    try:
        story_mode.rest(made, night=body.night)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    return story_mode.state(made)


@app.post("/api/story/{story_id}/raise")
def raise_story(story_id: str, body: Raise) -> dict:
    """Ask again about one of the dead whom the player had left. #2201."""
    made = _story(story_id)
    try:
        story_mode.raise_dead(made, body.at)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    return story_mode.state(made)


@app.get("/api/story/{story_id}/crew")
def crew_of(story_id: str) -> dict:
    """Who could be kept as a group. #2446."""
    return {"people": crew.people(_story(story_id))}


@app.post("/api/story/{story_id}/crew")
def keep_crew(story_id: str, body: Crew) -> dict:
    """Keep a story's heroes as a group. 409 when the name is taken, 422 for anything else."""
    try:
        return {"name": crew.keep(_story(story_id), body.name, now=body.now, who=body.who,
                                  over=body.over)}
    except crew.Taken as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.post("/api/story/{story_id}/ready")
def ready_story(story_id: str, body: Ready) -> dict:
    """Choose what a hero has ready after a night's sleep. #2108."""
    made = _story(story_id)
    try:
        story_mode.make_ready(made, body.slot, body.place, body.ref)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    return story_mode.state(made)


@app.post("/api/story/{story_id}/cure")
def cure_story(story_id: str, body: Cure) -> dict:
    """Have a hero cured of a disease. #1389."""
    made = _story(story_id)
    try:
        story_mode.cure(made, body.slot, body.ref)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    return story_mode.state(made)


@app.post("/api/story/{story_id}/read")
def read_writing(story_id: str, body: Read) -> dict:
    """Have a ritual read what nobody in the party can. #1761."""
    made = _story(story_id)
    try:
        story_mode.read(made, body.language)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    return story_mode.state(made)


@app.post("/api/story/{story_id}/ask")
def ask_story(story_id: str, body: Ask) -> dict:
    """Buy an answer from whoever sells them. #2029."""
    made = _story(story_id)
    try:
        story_mode.ask(made, body.slot)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    return story_mode.state(made)


class Picked(BaseModel):
    """What a find is, who carries it, and how many finds were open on the page."""

    ref: str
    slot: int
    open: int


@app.get("/api/story/{story_id}/finds/{at}")
def read_find(story_id: str, at: int) -> dict:
    """All that an open find may be. #2216."""
    try:
        return story_mode.pick_page(_story(story_id), at)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@app.post("/api/story/{story_id}/finds/{at}")
def pick_find(story_id: str, at: int, body: Picked) -> dict:
    made = _story(story_id)
    try:
        story_mode.pick_find(made, at, body.ref, body.slot, body.open)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    return story_mode.state(made)


def _hero_of(story_id: str, slot: int) -> story_mode.Story:
    made = _story(story_id)
    if not 0 <= slot < len(made.campaign.party.sheets):
        raise HTTPException(404, "no such hero")
    return made


@app.get("/api/story/{story_id}/heroes/{slot}/gear")
def read_gear(story_id: str, slot: int) -> dict:
    """What a hero wears, and what in the pack could go on. #2156."""
    try:
        return story_mode.gear(_hero_of(story_id, slot), slot)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@app.post("/api/story/{story_id}/heroes/{slot}/gear")
def change_gear(story_id: str, slot: int, body: Wearing) -> dict:
    """Put something on, or with no `ref` take off what is in `place`."""
    made = _hero_of(story_id, slot)
    try:
        if body.row:
            story_mode.settle(made, slot, body.row, body.picked)
        else:
            story_mode.change_gear(made, slot, body.ref, body.place)
        return story_mode.gear(made, slot)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@app.get("/api/story/{story_id}/heroes/{slot}/shop")
def read_shop(story_id: str, slot: int) -> dict:
    """What the shop here has, and what this hero could sell it. #2215."""
    try:
        return story_mode.shop_page(_hero_of(story_id, slot), slot)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@app.post("/api/story/{story_id}/heroes/{slot}/shop")
def trade(story_id: str, slot: int, body: Trading) -> dict:
    made = _hero_of(story_id, slot)
    try:
        story_mode.trade(made, slot, body.ref, body.level, body.sells, body.dealer,
                         body.way, body.least)
        return story_mode.shop_page(made, slot if body.page is None else body.page)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@app.post("/api/story/{story_id}/heroes/{slot}/ask-around")
def ask_around(story_id: str, slot: int) -> dict:
    """Look for another buyer, and the page of the shop after it. #2246."""
    made = _hero_of(story_id, slot)
    try:
        told = story_mode.ask_around(made)
        return {**story_mode.shop_page(made, slot), "told": told}
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@app.get("/api/story/{story_id}/for-sale")
def read_for_sale(story_id: str) -> dict:
    """What waits with a dealer to be sold. #2244."""
    try:
        return {"things": story_mode.for_sale(_story(story_id))}
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@app.post("/api/story/{story_id}/for-sale")
def ask_back(story_id: str, body: AskBack) -> dict:
    made = _story(story_id)
    try:
        story_mode.ask_back(made, body.id)
        return {"things": story_mode.for_sale(made)}
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@app.get("/api/stories")
def kept_stories() -> list[dict]:
    """The stories to go back to, the last one played first. #2243."""
    return story_mode.kept()


@app.get("/api/adventures")
def adventures() -> list[dict]:
    """What there is to play, for whoever starts a story."""
    return story_mode.adventures()


@app.get("/api/story/{story_id}/next")
def next_stories(story_id: str) -> list[dict]:
    return story_mode.next_up(_story(story_id))


@app.post("/api/story/{story_id}/play-on")
def play_on_story(story_id: str, body: PlayOn) -> dict:
    made = _story(story_id)
    try:
        story_mode.play_on(made, body.module)
    except (OSError, ModuleError) as exc:
        raise HTTPException(400, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    return story_mode.state(made)


@app.post("/api/story/{story_id}/say")
def say_story(story_id: str, body: Said) -> dict:
    made = _story(story_id)
    asked = made.gate.question
    if asked is None or asked.kind == "hero":
        raise HTTPException(409, "nothing is waiting for a line")
    picks = asked.kind in ("choose", "try", "fight", "door", "heir", "raise", "near", "spend")
    ends = asked.kind == "say" and bool(asked.options) and body.pick == 0
    if picks != (body.pick is not None) and not ends:
        raise HTTPException(400, "that is not an answer to what was asked")
    speech, doing, to = body.speech, body.doing, ""
    if body.line.strip():
        # Only a scene has things to do in it. A riddle and the inn want the words.
        speech, doing = (story_mode.heard_as(body.line, body.how) if asked.kind == "say"
                         else (body.line.strip(), ""))
        if asked.kind == "say" and not body.how:
            to = story_mode.heard.read_line(body.line).to
    story_mode.say(made, speech, doing, body.pick, mine=body.mine, to=to)
    return story_mode.state(made)


@app.get("/api/story/{story_id}/map")
def story_map(story_id: str) -> FileResponse:
    """The picture of the map the party holds: only the one the story names just now. It is
    a printed page, so it is not served where printed names are off. #1795."""
    made = _story(story_id)
    name = ((story_mode.state(made).get("map") or {}).get("picture") or "")
    file = Path(made.path).parent / name
    if (not names_enabled() or Path(name).name != name or not file.is_file()
            or file.suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp")):
        raise HTTPException(404, "the party has no such map")
    return FileResponse(file, headers={"cache-control": "no-store"})


class HeroDraft(BaseModel):
    """What has been picked so far. The server keeps nothing between calls. #1950."""

    level: int = Field(1, ge=1, le=10)
    #: Decides what is suggested. The page rolls one per hero and keeps it.
    seed: int = 0
    #: A saved group to join, or empty.
    group: str = ""
    #: A story whose inn is waiting for this hero. It sets the level.
    story: str = ""
    answers: dict[str, str] = Field(default_factory=dict)


class NewHero(HeroDraft):
    name: str = ""
    looks: dict[str, str | int | bool] = Field(default_factory=dict)
    #: Instead of a new hero, this one of the saved `group`. Only at an inn. #2427.
    slot: int | None = Field(None, ge=0)


def _awaited(story_id: str) -> tuple[story_mode.Story, int]:
    """The story waiting for a hero, and the level it wants."""
    made = _story(story_id)
    level = story_mode.inn_level(made)
    if not level:
        raise HTTPException(409, "that story is not waiting for a hero")
    return made, level


def _brought(body: NewHero, made: story_mode.Story, level: int) -> tavern.Comer:
    """A hero of a saved group, as they were when they were last kept. The file stays."""
    party, _, _ = _group(body.group)
    if body.slot is None or body.slot >= len(party.sheets):
        raise HTTPException(404, f"{body.group} has no such hero")
    sheet = party.sheets[body.slot]
    who = _people(body.group, party)[body.slot]
    if sheet.level != level:
        raise HTTPException(409, f"{who.name} is level {sheet.level}. This party is level {level}.")
    there = made.campaign
    if taken := tavern.clash(who.name, {
            there.persona(i).name for i in range(len(there.party.sheets))}):
        raise HTTPException(409, f"{taken} is in this party already.")
    return tavern.Comer(sheet, who)


@app.post("/api/story/{story_id}/hero")
def join_story(story_id: str, body: NewHero | None = None) -> dict:
    """The hero the inn was waiting for. No body is a player who thought again."""
    made = _story(story_id)
    slot = story_mode.rising(made)
    if slot is not None:
        sheet = made.campaign.party.sheets[slot].before
        # No body is a player who leaves it to the suggestions.
        after = hero_mode.grown(
            sheet, made.campaign.seed, body.answers if body else {})[0].character
        made.gate.answer_free(after)
        return story_mode.state(made)
    made, level = _awaited(story_id)
    came = None
    if body is not None and body.slot is not None:
        came = _brought(body, made, level)
    elif body is not None:
        campaign = made.campaign
        names = [campaign.persona(i).name for i in range(len(campaign.party.sheets))]
        try:
            came = tavern.Comer(*hero_mode.made(
                level, body.seed, campaign.party, body.answers, body.name, body.looks, names))
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
    story_mode.come_in(made, came)
    return story_mode.state(made)


@app.post("/api/hero/draft")
def draft_hero(body: HeroDraft) -> dto.HeroDraftDTO:
    if body.story:
        slot = story_mode.rising(_story(body.story))
        if slot is not None:
            campaign = _story(body.story).campaign
            return hero_mode.level_draft(
                campaign.party.sheets[slot].before, campaign.persona(slot).name,
                campaign.seed, body.answers, campaign.party,
                tuple(campaign.persona(i).name for i in range(len(campaign.party.sheets))),
                slot)
        made, level = _awaited(body.story)
        return hero_mode.draft(level, body.seed, "", body.answers, made.campaign.party,
                               tuple(p.name for p in made.campaign.personas))
    return hero_mode.draft(body.level, body.seed, body.group, body.answers)


@app.post("/api/hero")
def save_hero(body: NewHero) -> dict[str, object]:
    if not body.group.strip():
        raise HTTPException(400, "say which group to save the hero in")
    try:
        return hero_mode.save(body.level, body.seed, body.group, body.answers, body.name,
                              body.looks)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


class Pages(StaticFiles):
    """The page's own files, asked for again each time. A browser may otherwise
    keep an old one, and a restart would leave half a page behind. #2025."""

    def file_response(self, *args: Any, **kw: Any) -> Response:
        sent = super().file_response(*args, **kw)
        sent.headers["cache-control"] = "no-cache"
        return sent


if WEB.exists():
    # Mounted at the root, with `html=True` so `/` serves index.html. The
    # page asks for `./app.js` and `./style.css` relative to itself, so a
    # prefix here would break both. Registered last: the API routes above
    # are matched first.
    app.mount("/", Pages(directory=WEB, html=True), name="web")
