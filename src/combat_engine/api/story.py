"""A campaign, held open across HTTP requests, so a page can play it.

The fight has `session.py`; this is the same idea for the story loop, and
it exists because **the story loop blocks for a person in the middle of a
scene**. `beat.play_scene` runs beat after beat and calls
`ask_human(actor, situation)` when it wants a line; that call is an
ordinary synchronous one and the answer has to come from a browser
several seconds later.

`session.Turnstile` already solves exactly that for the fight -- the work
runs on a worker thread and parks on a queue when it needs an answer --
so this reuses it rather than growing a second copy of the threading. The
only thing it needed was `ask_free`, because a typed line is not a choice
from a list.

## One scene per request, and the lines come out as they happen

`POST /advance` starts one scene and returns immediately. The scene plays
on the worker, and every line reaches `Story.lines` the moment it exists
-- `Step.echo` already does that, and it was built for exactly this
reason on the CLI side: a scene assembled and then printed is unplayable,
because the first thing it does is ask what you say before showing you
what you are answering.

So the page polls or streams `lines` and sees the scene unfold, which is
also what makes a "thinking..." indicator possible later (#931).

## What this does not do

**It never reads `localization/names.json`.** A scene's prose and its
word for a creature come out of the user's own module file, which is
git-ignored. For the rest -- an item found, a monster the module gave no
word for -- a line carries refs beside its plain words, and
`wire.printed_name` is asked for each. With no name to show, the plain
words stay. #1945.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import threading
import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import Any

from combat_engine import chargen
from combat_engine.db import ROOT, game
from combat_engine.engine.components import Gear
from combat_engine.engine.dsl import get
from combat_engine.story import (
    Party,
    _one_use,
    away,
    fielded,
    gloss,
    heard,
    llm,
    maker,
    raising,
    sale,
    shop,
    tavern,
    wear,
)
from combat_engine.story import asked as asked_mod
from combat_engine.story import beat as beat_mod
from combat_engine.story import challenge as challenge_mod
from combat_engine.story import cure as cure_mod
from combat_engine.story import run as run_mod
from combat_engine.story import save as saves
from combat_engine.story import town as town_mod
from combat_engine.story.module import Module, ModuleError, load
from combat_engine.story.save import Campaign
from combat_engine.story.seat import Way
from combat_engine.story.table import Table

from . import beasts, choosing, crew, hero_names, naming, purse, readying, warming, whose
from .hero import OFTEN, face
from .seat import Seat, StoryFight
from .session import SESSIONS, Turnstile
from .skilled import Skilled, beside, spent
from .wire import Wire, names_enabled, printed_name, printed_rules


@dataclass
class Story:
    """One campaign, its worker, and everything the page has been told."""

    id: str
    module: Module
    campaign: Campaign
    #: The module id whose import is still running, or `""` for an
    #: ordinary campaign. Set it and `advance` holds the party at the
    #: import frontier and re-reads the module between scenes; leave it
    #: empty and the path below is byte-for-byte what it was.
    streaming: str = ""
    #: The module's file, to open it again after a restart.
    path: str = ""
    #: How many lines were there when it was opened again. The inn does not say
    #: them twice.
    told: int = 0
    #: Every line so far, oldest first, each with the kind that decides how
    #: the page styles it. #930.
    lines: list[dict[str, Any]] = field(default_factory=list)
    #: Out-of-story remarks -- a budget clamp, the god-mode banner.
    notes: list[str] = field(default_factory=list)
    #: **Which phase the DM is in, as the model itself reports it.** #931.
    #:
    #: `"thinking"` while a reasoning model is still reasoning,
    #: `"content"` from the first answer token, and `""` when nothing is
    #: being asked of a model. The page shows its indicator off this
    #: rather than off *"the worker is busy and has not asked anything"*,
    #: which is what `web/story.js` had to infer.
    #:
    #: **A model with no reasoning phase never sets `"thinking"`**, so the
    #: indicator simply never appears for it -- which is the right
    #: behaviour and comes free from reading ollama's field rather than
    #: timing anything. The local 7B has no such phase; the 14B has a long
    #: one, measured at 298 thinking chunks before the first of 113
    #: content chunks on one beat.
    #:
    #: Not a `lines` entry, deliberately: `run.Line` carries a kind from a
    #: closed set and an unknown one is **silently relabelled** `"scene"`,
    #: which once cost four rounds of diagnosis on 18 lines. A phase is
    #: not a line of the transcript -- it is what is happening to the
    #: transcript -- so it is a field of its own.
    phase: str = ""
    #: What answers in this story, once a page has asked for it to be loaded. #2369.
    voices: tuple[llm.Role, ...] = ()
    #: What each companion about to speak wants to do, while a player is asked: "Fiora
    #: wants to ...". Empty until one has something worth it. #2355.
    moment: list[str] = field(default_factory=list)
    #: The party wins every fight and none is played. Off unless the page
    #: asks. `story/CLAUDE.md`: it hands over every fight and **says so,
    #: every time**, which is why the banner is a `note` line and the page
    #: has to show it.
    god: bool = False
    #: No model at all: every answer canned and deterministic. The page
    #: offers it so a machine with no ollama is still playable, and it is
    #: what `browser.py` drives -- an instrument that needs a server for a
    #: model goes red for the wrong reason.
    scripted: bool = False
    gate: Turnstile = field(default_factory=Turnstile)
    #: True once the module has no next scene.
    over: bool = False
    #: What the last scene did, for the page's header.
    outcome: str = ""
    #: The player is still finding out who comes along. #1768.
    gathering: bool = False
    #: The party was put together by hand, so an inn comes before every
    #: adventure it plays.
    by_hand: bool = False
    #: How the skill challenge being played stands, for the page's counter. #1957.
    challenge: dict[str, int] | None = None
    #: Its skills, and which of them are still open to the party. #2376.
    skills: list[dict[str, Any]] = field(default_factory=list)
    #: At the inn, what the party has nobody for. #2403.
    lacks: list[str] = field(default_factory=list)
    #: Who the player plays in a fight, and each hero for whom it is otherwise, by name.
    #: `whose.py` reads and changes them. #2161, #2399.
    fights: whose.Who = ""
    handed: dict[str, bool] = field(default_factory=dict)
    #: The player's place in the scene being played.
    seat: Seat | None = None
    #: What the death of the player's last hero does: `end` the story, or go on as a
    #: `companion`. A save from before the choice has none, and gets the first. #2198.
    on_death: str = "end"
    #: That hero is dead, and what comes of it is not settled yet.
    bereft: bool = False
    #: Each hero who joined, as they were made. `crew.py` reads and adds. #2446.
    made: list[dict[str, Any]] = field(default_factory=list)

    def seen(self, line: run_mod.Line, scene: str) -> None:
        """A line, the moment it happens. Wired to `Step.echo`."""
        self.lines.append({
            "n": len(self.lines),
            "kind": getattr(line, "kind", "scene"),
            "text": line.named(printed_name),
            "scene": scene,
        })


#: Every campaign this process is holding. Same shape as `session.SESSIONS`.
STORIES: dict[str, Story] = {}

#: Where each is kept, so a restart does not end it, and how many. #2025. A check that
#: starts a server names a folder of its own: the oldest story goes to make room, and
#: that one may be somebody's game.
KEPT, KEEP = Path(os.environ.get("CE_OPEN") or saves.SAVES / "open"), 30


def keep(story: Story, *, making: bool = False) -> None:
    """Write the story down as it stands between scenes, or between two questions at
    the inn. Never in the middle of a scene: half of what it did would be done twice.
    """
    KEPT.mkdir(parents=True, exist_ok=True)
    crew.joined(story)
    with _WRITING:
        _write(story, {
            "path": story.path, "campaign": saves.to_dict(story.campaign),
            "making": making,
            **{name: getattr(story, name) for name in _FIELDS}})
    for path in _files()[KEEP:]:
        path.unlink(missing_ok=True)


_WRITING = threading.Lock()


def _write(story: Story, raw: dict[str, Any]) -> None:
    where = KEPT / f"{story.id}.json"
    new = where.with_suffix(".new")
    new.write_text(json.dumps(raw))
    new.replace(where)  # whole or not at all: the server may stop at any time


def note(story: Story, *names: str) -> None:
    """Write down only these, at any time: a choice made in the middle of a scene lasts,
    and the rest of the story stays as it was last kept."""
    with _WRITING, contextlib.suppress(FileNotFoundError):
        raw = json.loads((KEPT / f"{story.id}.json").read_text())
        _write(story, raw | {name: getattr(story, name) for name in names})


def note_habits(story: Story, slot: int) -> None:
    """When one hero's powers ask, and nothing else of the campaign: it may be the middle
    of a fight, and the rest of the file is from before it. #2447."""
    with _WRITING, contextlib.suppress(FileNotFoundError):
        raw = json.loads((KEPT / f"{story.id}.json").read_text())
        sheet, sheets = story.campaign.party.sheets[slot], raw["campaign"]["party"]
        if slot < len(sheets) and sheets[slot]["cls"] == sheet.cls:
            sheets[slot]["habits"] = sheet.habits
            _write(story, raw)


def _files() -> list[Path]:
    """The stories kept, the newest first. Another one may be tidied away meanwhile."""
    aged = []
    for path in KEPT.glob("*.json"):
        with contextlib.suppress(FileNotFoundError):
            aged.append((path.stat().st_mtime, path))
    return [path for _when, path in sorted(aged, reverse=True)]


_FIELDS = ("streaming", "lines", "notes", "god", "scripted", "over", "outcome",
           "gathering", "by_hand", "fights", "handed", "on_death", "bereft",
           "made")


def reopen(story_id: str, *,
           director: Callable[[Story], beat_mod.Director]) -> Story:
    """A story from before the server was restarted. Raises when there is none."""
    if not re.fullmatch(r"[0-9a-f]{12}", story_id):
        raise ValueError(story_id)
    with _REOPENING:
        if story_id in STORIES:
            return STORIES[story_id]
        raw = json.loads((KEPT / f"{story_id}.json").read_text())
        story = Story(id=story_id, path=raw["path"], module=load(Path(raw["path"])),
                      campaign=saves.from_dict(raw["campaign"]),
                      **{name: raw[name] for name in _FIELDS if name in raw})
        if raw.get("by_hand_fights") and "fights" not in raw:  # from before #2399
            story.fights = "own"
        if "on_death" not in raw and not story.over and not story.gathering:
            story.bereft = not _playing(story.campaign)
        if story.gathering and (raw["making"] or story.campaign.party.sheets):
            # Back to the question the inn was asking.
            story.told = len(story.lines)
            advance(story, director=director(story))
            asked = story.gate.question
            if raw["making"] and asked is not None and asked.kind == "choose":
                story.gate.answer_free(
                    next(i for i, o in enumerate(asked.options) if o["ref"] == "make"))
        elif (story.bereft or run_mod.owing(story.campaign) is not None
              or _to_raise(story) is not None
              or run_mod.ways_on(story.campaign, story.module)):
            story.gate.run(lambda: _between(story))
            asked = story.gate.question
            if raw["making"] and asked is not None and asked.kind == "heir":
                story.gate.answer_free(len(asked.options) - 1)  # back to the hero maker
        STORIES[story_id] = story
        return story


_REOPENING = threading.Lock()


def kept() -> list[dict[str, Any]]:
    """The stories there are to go back to, the last one played first. #2243.

    One nobody has joined yet holds nothing to lose, and is left out. So is one that can't
    be read, or whose adventure is gone.
    """
    found = []
    for path in _files():
        try:
            raw = json.loads(path.read_text())
            module, campaign = _shelved(raw["path"]), raw["campaign"]
            sheets, people = campaign["party"], campaign["personas"]
            heroes = [people[i]["name"] if i < len(people) and people[i]["name"]
                      else s["cls"].capitalize() for i, s in enumerate(sheets)]
            scene = module.scenes.get(campaign["scene"] or "")
            when = path.stat().st_mtime
        except (OSError, ValueError, KeyError, TypeError, ModuleError):
            continue
        if heroes:
            found.append({
                "id": path.stem, "adventure": module.id, "heroes": heroes, "when": when,
                "scene": scene.title if scene and not raw["gathering"] else "",
                "over": bool(raw["over"])})
    return found


@cache
def _shelved(path: str) -> Module:
    """For its scenes' names only. A story itself loads its own."""
    return load(Path(path))


def start(module_path: str, *, seed: int = 0, god: bool = False,
          streaming: str = "", heroes: str = "ready", group: str = "",
          scripted: bool = False, fights: whose.Who | bool = "",
          on_death: str = "end") -> Story:
    """Open a module and stand a party up at its first scene.

    `heroes` is `ready` for a dealt party or `own` for the player's, which
    starts with nobody or with a saved `group`, and fills up at the inn.
    """
    path = Path(module_path)
    module = load(path)
    campaign = run_mod.begin(module, seed=seed)
    own = heroes == "own"
    # Solo: the person plays one character and the model plays the rest.
    # `story/CLAUDE.md` is explicit that without this every character
    # defaults to human, nobody declares, and the loop spins empty beats.
    campaign.control = (
        ["human"] + ["ai"] * (len(campaign.party.sheets) - 1))
    made = Story(id=uuid.uuid4().hex[:12], module=module,
                 campaign=campaign, god=god, streaming=streaming, path=str(path),
                 gathering=own, by_hand=own, scripted=scripted,
                 fights="own" if fights is True else fights or "",
                 on_death=on_death)
    if own:
        campaign.party, campaign.control = Party(), []
        if group:
            campaign.party = saves.load_party(group)
            campaign.personas = saves.load_personas(group)
            campaign.control = ["human"] * len(campaign.party.sheets)
        first = campaign.party.sheets[:1]
        campaign.began = (first[0].level, first[0].xp) if first else ()
    STORIES[made.id] = made
    keep(made)
    return made


def _unnamed(text: str) -> str:
    """The tavern says a hero's people. With names off nobody is told. #1768."""
    if names_enabled():
        return text
    folk = {tavern.race_word(r) for r in chargen.RACES} - {""}
    for word in sorted(folk, key=len, reverse=True):
        text = re.sub(rf"\ban? {re.escape(word)} (\w)",
                      lambda m: f"{'an' if m[1] in 'aeiou' else 'a'} {m[1]}", text)
    return text


def _gather(story: Story, roles: dict[str, llm.Role] | None) -> None:
    """The inn before an adventure, one question at a time. #1768."""
    campaign, sheets = story.campaign, story.campaign.party.sheets

    def answer(question: maker.Question) -> int:
        # A list of peoples with their names off would be fifty of the same line.
        bare = question.key == "people" and not names_enabled()
        names = [campaign.persona(i).name for i in range(len(sheets))]
        now = Skilled(campaign.party, names)
        story.skills, story.lacks = now.gaps(), now.lacks()
        shown = [{"ref": o.ref, "text": o.ref if bare else _unnamed(o.why),
                  "key": question.key,
                  "skills": [] if o.sheet is None else
                            [{"ref": row["ref"], "bonus": row["you"], "up": row["up"]}
                             for row in beside(campaign.party, names, o.sheet) if row["up"]],
                  "mini": face(o.sheet).model_dump() if o.sheet is not None else None}
                 for o in question.options]
        keep(story)
        at = story.gate.ask_free(0, "choose", question.prompt, shown)
        return at if isinstance(at, int) and 0 <= at < len(shown) else question.default

    def tell(prompt: str) -> str:
        said = story.gate.ask_free(0, "tell", prompt)
        return str(said.get("speech", "")) if isinstance(said, dict) else ""

    def make() -> tavern.Comer | None:
        level = max((s.level for s in sheets), default=story.module.party_level)
        prompt = ("Make another hero of your own." if sheets
                  else "First, make the hero you will play.")
        keep(story, making=True)
        came = story.gate.ask_free(0, "hero", prompt, [{"level": level}])
        return came if isinstance(came, tavern.Comer) else None

    def personality(prompt: str) -> str:
        return llm.chat(roles["companion"], [{"role": "user", "content": prompt}],
                        tag="personality") if roles else ""

    def say(line: str) -> None:
        line = _unnamed(line)
        if not any(old["text"] == line for old in story.lines[:story.told]):
            story.seen(run_mod.Line(line, "scene"), "tavern")

    tavern.gather(
        campaign, story.module.party_size, answer=answer, tell=tell, make=make,
        say=say,
        ask=personality if roles else None,
        role=roles["match"] if roles else None,
        names_for=lambda race, taken: hero_names.names_for(race, taken, campaign.seed))
    # Nobody at all is a player who backed out of making the first hero.
    story.gathering, story.told, story.skills, story.lacks = not sheets, 0, [], []
    keep(story)


def hero_wanted(story: Story) -> int:
    """The level of the hero the inn is waiting for, or 0."""
    question = story.gate.question
    return question.options[0]["level"] if question and question.kind == "hero" else 0


def inn_level(story: Story) -> int:
    """The level of a hero who could join at the inn now, asked for or not, or 0. #2427."""
    question = story.gate.question
    if _make_at(question) is None:
        return hero_wanted(story)
    return max(s.level for s in story.campaign.party.sheets)


def _make_at(question: Any) -> int | None:
    """Which answer at the inn is one more hero of the player's own."""
    if question is None or question.kind != "choose":
        return None
    return next((i for i, o in enumerate(question.options) if o["ref"] == "make"), None)


def come_in(story: Story, comer: tavern.Comer | None) -> None:
    """A hero for the inn, which may not have asked for one yet. `None` is nobody."""
    at = _make_at(story.gate.question)
    if at is not None:
        if comer is None:
            return
        story.gate.answer_free(at)
    if hero_wanted(story):
        story.gate.answer_free(comer)


def inns() -> list[dict[str, Any]]:
    """The parties at an inn with a place left, the last one played first. #2427."""
    found = []
    for path in _files():
        try:
            raw = json.loads(path.read_text())
            if not raw["gathering"] or raw["over"]:
                continue
            module, campaign = _shelved(raw["path"]), saves.from_dict(raw["campaign"])
        except (OSError, ValueError, KeyError, TypeError, ModuleError, saves.SaveError):
            continue
        sheets = campaign.party.sheets
        if len(sheets) < module.party_size:
            found.append({
                "story": path.stem, "adventure": module.id,
                "heroes": [campaign.persona(i).name for i in range(len(sheets))],
                "left": module.party_size - len(sheets),
                "level": max((s.level for s in sheets), default=module.party_level)})
    return found


def what(sheet: tavern.Sheet) -> str:
    """Such as "an elf ranger", or the class alone with names off."""
    folk = tavern.race_word(sheet.race) if names_enabled() else ""
    said = f"{folk} {sheet.cls}".strip()
    beast = beasts.of(sheet, Wire(show_names=names_enabled()))
    return (f"{'an' if said[0] in 'aeiou' else 'a'} {said}"
            + (f" with {beast}" if beast else ""))


def rising(story: Story) -> int | None:
    """Which hero the story waits on to gain a level, or `None`. #1951."""
    question = story.gate.question
    return question.chooser if question and question.kind == "level" else None


def _playing(campaign: Campaign) -> bool:
    """Whether a player still has a living hero in it."""
    return any(who == "human" and not sheet.down for who, sheet in
               zip(campaign.control, campaign.party.sheets, strict=False))


def unread(story: Story) -> list[dict[str, Any]]:
    """Each language something the party found is in and nobody reads: what is written in
    it, who can work the ritual that reads it, for how much, or why not. #1761."""
    if rests(story) is None:
        return []
    return [{k: o[k] for k in ("language", "about", "by", "scroll", "price", "purse", "missing")}
            for o in gloss.offers(story.campaign, story.module)]


def read(story: Story, language: str) -> None:
    """The player has the ritual worked. Where it can't be done `gloss.cast` says why, and
    changes nothing."""
    if not any(o["language"] == language for o in unread(story)):
        raise ValueError("There is nothing to read in that language now.")

    def body() -> None:
        _off_the_road(story, lambda: gloss.cast(story.campaign, story.module, language),
                      _playing(story.campaign))
        _between(story)

    story.gate.run(body)


def _off_the_road(story: Story, happens: Callable[[], list[Any]], mine: bool) -> None:
    """Something between two scenes that a hero can die of, and what it says. It is
    written down here, and `_between` settles it. `mine`: the player was playing
    somebody, or the hero this brings back is theirs. #1389, #2206."""
    for line in happens():
        story.seen(line, story.campaign.scene or "")
    story.over = story.over or bool(story.campaign.ended)
    story.bereft = mine and not _playing(story.campaign)
    keep(story)


def _bring_back(story: Story, one: dict[str, Any]) -> None:
    """The night it takes to raise a dead hero: one too many, or somebody else's last."""
    _off_the_road(story, lambda: run_mod.bring_back(
        story.campaign, story.module, one["at"]).lines,
        _playing(story.campaign) or one["control"] == "human")


def _brought_back(story: Story) -> str:
    """The party raises the player's last hero if it can. `""`, or why not. #2198."""
    lost = [o for o in raising.offers(story.campaign, story.module) if o["control"] == "human"]
    able = next((o for o in reversed(lost) if not o["missing"]), None)
    if able is None and any(c["control"] == "human" for c in away.held(story.campaign)):
        return "The foes have the body."
    if able is None:
        return lost[-1]["missing"] if lost else "Nobody can bring them back."
    _bring_back(story, able)
    return ""


def _ask_to_raise(story: Story, one: dict[str, Any]) -> None:
    """Whether to bring this one back. A no is kept, and nobody asks again. #2201."""
    while True:
        at = story.gate.ask_free(
            0, "raise", f"{one['name']} is dead. Bring them back to life?",
            [{k: one[k] for k in ("name", "by", "price", "purse", "takes", "penalty")}])
        if at == 0:
            _bring_back(story, one)
            return
        if at == 1:
            raising.leave(story.campaign, one["at"])
            keep(story)
            return


def _to_raise(story: Story) -> dict[str, Any] | None:
    """The next of the dead a player is to be asked about."""
    if story.campaign.ended not in ("", "module") or not _playing(story.campaign):
        return None
    return next((o for o in raising.offers(story.campaign, story.module) if o["ask"]), None)


def raisable(story: Story) -> list[dict[str, Any]]:
    """Whom the player once said no about and may still bring back, between scenes."""
    if rests(story) is None or not _playing(story.campaign):
        return []
    return [{"at": o["at"], "name": o["name"]}
            for o in raising.offers(story.campaign, story.module) if not o["missing"]]


def raise_dead(story: Story, at: int) -> None:
    """The player thought again about one of the dead."""
    one = next((o for o in raising.offers(story.campaign, story.module)
                if o["at"] == at and any(r["at"] == at for r in raisable(story))), None)
    if one is None:
        raise ValueError("Nobody can be brought back now.")

    def body() -> None:
        _ask_to_raise(story, one)
        _between(story)

    story.gate.run(body)


def _newcomer(story: Story, level: int) -> bool:
    """A new hero of the player's, who joins the party where it stands. #2198.

    They come with what a hero of that level has, and as far towards the next one as
    whoever in the party has the least.
    """
    campaign = story.campaign
    keep(story, making=True)
    came = story.gate.ask_free(0, "hero", "Make the hero you will play now.",
                               [{"level": level}])
    if not isinstance(came, tavern.Comer):
        keep(story)
        return False
    came.sheet.xp = max(came.sheet.xp, min(
        s.xp for s in campaign.party.sheets if s.level == level and not s.down))
    came.how = "made"
    tavern.join(campaign, came)
    campaign.told.remember(
        came.who.name, f"{came.who.name} is new here, and joined the party after one of "
        "them died.", where=campaign.scene or "")
    story.seen(run_mod.Line(f"{came.who.name} joins the party. You play them from now on.",
                            "note"), campaign.scene or "")
    return True


def _bereaved(story: Story) -> None:
    """What the death of the player's last hero does. Unsettled, nobody is asked
    anything and the computer plays the adventure to its end. #2197, #2198."""
    campaign = story.campaign
    if campaign.ended == "taken":
        return  # nobody died, and it is told already
    if not story.bereft or not any(not s.down for s in campaign.party.sheets):
        return  # with nobody alive the adventure has its own ending
    if not (why := _brought_back(story)):
        _bereaved(story)  # that night can be the last of the one who was raised
        return
    if story.on_death != "companion":
        story.seen(run_mod.Line(
            f"Your hero is dead, and the story ends here. {why}", "note"),
                   campaign.scene or "")
        campaign.scene, campaign.ended = "", "hero"
        story.over, story.bereft = True, False
        keep(story)
        return
    while story.bereft:
        left = [i for i, sheet in enumerate(campaign.party.sheets) if not sheet.down]
        shown = [{"slot": i, "name": campaign.persona(i).name,
                  "mini": face(campaign.party.sheets[i]).model_dump()} for i in left]
        level = max(campaign.party.sheets[i].level for i in left)
        at = story.gate.ask_free(
            left[0], "heir", f"Your hero is dead. {why} Who will you play now?",
            [*shown, {"make": level}])
        if at == len(left):
            if _newcomer(story, level):
                story.bereft = False
                keep(story)
            continue
        if not isinstance(at, int) or not 0 <= at < len(left):
            continue
        campaign.control[left[at]] = "human"
        story.bereft = False
        story.seen(run_mod.Line(f"You play {campaign.persona(left[at]).name} from now on.",
                                "note"), campaign.scene or "")
        keep(story)


def _levels(story: Story) -> None:
    """Ask for each level a player has to choose for. The scene is written down
    already, so a restart asks again and plays nothing twice. #2124."""
    campaign = story.campaign
    while (slot := run_mod.owing(campaign)) is not None:
        level = campaign.party.sheets[slot].before.level + 1
        came = story.gate.ask_free(
            slot, "level", f"{campaign.persona(slot).name} has reached level {level}.",
            [{"level": level}])
        run_mod.settle(campaign, slot, came if isinstance(came, chargen.Character) else None)
        keep(story)


def _nearing(story: Story) -> town_mod.Near | None:
    """Ask the player at a place in a town whether they go in, creep past or turn back.
    #1795. `None` with nobody to ask: then the party goes in."""
    campaign = story.campaign
    mine = next((i for i, who in enumerate(campaign.control)
                 if who == "human" and not campaign.party.sheets[i].down), None)
    if mine is None:
        return None

    def near(open_: tuple[str, ...]) -> str:
        at = story.gate.ask_free(mine, "near", "Somebody is here. What do you do?",
                                 [{"ref": r, "says": town_mod.SAYS[r]} for r in open_])
        return open_[at] if isinstance(at, int) and 0 <= at < len(open_) else town_mod.IN
    return near


def _chooser(story: Story) -> challenge_mod.Chooser | None:
    """Ask the player what their hero does in a skill challenge. #1957.

    `None` with nobody to ask. What is open and how likely it is are `offers`' to say.
    """
    campaign = story.campaign
    if "human" not in campaign.control:
        return None

    def choose(run: challenge_mod.Running,
               table: Table) -> tuple[int, str] | challenge_mod.Pick:
        made: dict[tuple, tuple[int, challenge_mod.Offer]] = {}
        # Asked anew: whoever was left behind in a fight has no place any more.
        for slot in (i for i, who in enumerate(campaign.control) if who == "human"):
            for offer in challenge_mod.offers(run, table, slot):
                # A check the whole party rolls is one choice, whoever asks for it, and
                # so is ending the talk with a sword.
                one = offer.kind in ("together", challenge_mod.ATTACK)
                key = (offer.skill, "" if one else slot, offer.kind)
                made.setdefault(key, (slot, offer))
        if not made:
            return challenge_mod.leading(run, table)
        asked = sorted(made.values(), key=lambda way: way[1].kind == challenge_mod.ATTACK)
        names = {campaign.persona(slot).name for slot, _ in asked}

        def theirs(o: challenge_mod.Offer) -> int:
            """How likely the one who is helped is to manage it."""
            return next((round(100 * x.odds) for x in challenge_mod.offers(
                run, table, o.pick.slot) if x.skill == o.skill and x.kind != "help"), 0)

        shown = [{"ref": o.skill, "kind": o.kind, "bonus": o.bonus, "dc": o.dc,
                  "odds": round(100 * o.odds), "who": campaign.persona(slot).name,
                  # What the hero would be doing, where the adventure says.
                  "does": (run.scene.attack if o.kind == challenge_mod.ATTACK
                           else run.scene.trying(o.skill).what),
                  # What a helping skill's failure does, where it is not a miss.
                  "miss": run.scene.trying(o.skill).miss,
                  "leads": campaign.persona(o.pick.slot).name,
                  "theirs": theirs(o) if o.kind == "help" else 0,
                  # So the same choices after another check are another question.
                  "turn": len(run.attempts)} for slot, o in asked]
        prompt = (f"What does {names.pop()} do?" if len(names) == 1
                  else "What do your heroes do?")
        while True:
            at = story.gate.ask_free(asked[0][0], "try", prompt, shown)
            if isinstance(at, int) and 0 <= at < len(asked):
                return asked[at][1].pick

    return choose


def _between(story: Story) -> None:
    """What is settled once a scene is written down: what comes of the player's hero
    being dead, then each level, then which way to go. A restart asks again and
    plays nothing twice. #1795, #2180.

    The page is sent what is seen of each door and never the room it leads to.
    """
    _bereaved(story)
    while (one := _to_raise(story)) is not None:
        _ask_to_raise(story, one)
        _bereaved(story)
    if story.campaign.ended == "late":
        return
    _levels(story)
    campaign = story.campaign
    while ways := run_mod.ways_on(campaign, story.module):
        mine = [i for i, who in enumerate(campaign.control)
                if who == "human" and not campaign.party.sheets[i].down]
        to = ""  # the book's own way, with nobody to ask
        if mine:
            shown = [{"says": d.says, "back": d.back} for d in ways]
            at = story.gate.ask_free(mine[0], "door", "Where do you go?", shown)
            if not isinstance(at, int) or not 0 <= at < len(ways):
                continue
            story.seen(run_mod.Line(f"Your way: {ways[at].says}", "note"), campaign.scene or "")
            to = ways[at].to
        for line in run_mod.take(campaign, story.module, to, owe=True).lines:
            story.seen(line, campaign.scene or "")
        keep(story)
        _levels(story)


def _moments(story: Story, director: beat_mod.Director) -> None:
    """Have the page told what the companions want to do, once they know. #2355."""
    def moment(slots: list[int]) -> None:
        del slots
        story.moment = []

    def wanting(slot: int, what: str) -> None:
        # From a worker thread each: added to the list, or one of two at once is lost.
        if what:
            story.moment.append(f"{story.campaign.persona(slot).name} wants to {what}.")

    director.moment, director.wanting = moment, wanting


def advance(story: Story, *, director: beat_mod.Director | None = None) -> None:
    """Play the scene the campaign is on. Returns when it parks or ends.

    **The director is handed a phase sink, when there is a director.**
    #931. `Director.phases` makes `react` stream, so `story.phase` is the
    model's own report rather than the page inferring one from the worker
    being busy.

    Wired here rather than inside `Director` so a caller with no `Story`
    -- `play.py`, `drivers.py` -- is untouched, and so the sink cannot
    outlive the request that made it.
    """
    if story.over or story.gate.busy or story.gate.working:
        return
    if story.gathering:
        roles = director.roles if director is not None and not story.scripted else None
        story.gate.run(lambda: _gather(story, roles))
        return
    scene = story.campaign.scene
    if director is not None:
        def phase(which: str, chunk: str) -> None:
            del chunk
            story.phase = which
        director.phases = phase

        _moments(story, director)

    going_on: list[Any] = []

    def ask(actor: beat_mod.Actor, situation: str) -> tuple[str, str, bool, str]:
        at = story.module.scenes.get(scene)
        said = going_on.pop() if going_on else story.gate.ask_free(
            actor.slot, "puzzle" if at and at.kind == "puzzle" else "say", situation)
        if isinstance(said, dict):
            return (str(said.get("speech", "")), str(said.get("doing", "")),
                    bool(said.get("mine")), str(said.get("to", "")))
        return str(said), "", False, ""

    def may_end(playing: beat_mod.Playing) -> bool:
        """A talk that would stop here stops only if the player says so. A line
        typed instead goes on with it, and is what they do next. #1765."""
        del playing
        mine = [i for i, who in enumerate(story.campaign.control) if who == "human"
                and not story.campaign.party.sheets[i].down]
        if not mine:
            return True
        # Who comes in next is not drawn until this is answered.
        story.moment = []
        said = story.gate.ask_free(mine[0], "say", "", [{"ref": "end"}])
        if isinstance(said, int):
            return True
        going_on.append(said)
        return False

    # The heroes' numbers are worked out once for each scene.
    skills = Skilled(story.campaign.party,
                     [story.campaign.persona(i).name
                      for i in range(len(story.campaign.party.sheets))])

    def watch(run: challenge_mod.Running) -> None:
        story.skills = skills.told(spent(run))
        story.challenge = {"done": run.successes, "needs": run.needs,
                           "failed": run.failures, "limit": run.limit}

    # Always one: who plays whom may change before the scene comes to its fight.
    seat = story.seat = Seat(story)

    def narrate(line: run_mod.Line) -> None:
        story.seen(line, scene)
        seat.tell(story.lines[-1]["text"])

    def body() -> None:
        try:
            played()
        finally:
            seat.leave()

    def played() -> None:
        held = None
        story.challenge, story.skills = None, []
        mine = _playing(story.campaign)
        if story.streaming:
            # **Swapped on the worker thread, before the scene starts.**
            # `state()` runs on the request thread and reads
            # `story.module`, so the swap has to be a single attribute
            # rebind -- which it is, and `reload` refuses any candidate
            # that has dropped the scene the party is standing in, so a
            # reader on either side of the rebind sees that scene.
            from combat_engine.story import intake
            fresh, note = intake.reload(
                story.streaming, story.module, standing=story.campaign.scene)
            if fresh is not story.module:
                story.module = fresh
            if note:
                story.notes = [*story.notes, f"import: {note}"]
            held = intake.holding(story.streaming)
        made = run_mod.step(
            story.campaign, story.module,
            record=True, god=story.god, seat=seat,
            leave=seat.runs,
            director=director,
            ask_human=ask,
            choose=_chooser(story),
            near=_nearing(story),
            later=True,
            picks=True,
            may_end=may_end,
            watch=watch,
            narrate=narrate,
            held=held,
            owe=True,
        )
        # **Cleared when the beat ends**, so the page stops showing a
        # phase for a model nobody is asking. A flag nothing clears is
        # the fault `campaign.denied` and the fight aftermath both record.
        story.phase = ""
        story.moment = []
        story.notes = list(made.notes)
        story.outcome = made.outcome
        # **A hold is not an ending.** `next_id` is empty on a held step
        # because nothing was played, and reading that as "over" would
        # close the campaign every time the party reached the frontier --
        # which is the terminal failure the gate exists to prevent, moved
        # one layer up.
        story.over = (False if made.outcome == "held"
                      else story.campaign.finished or not made.next_id)
        story.bereft = mine and not _playing(story.campaign)
        keep(story)
        _between(story)

    story.gate.run(body)


def rests(story: Story) -> list[dict[str, Any]] | None:
    """A short rest and a night's, and what stops each. None but between two scenes,
    which is also how the page knows that nothing is being worked out. #1983."""
    if (story.gate.busy or story.gate.working or story.over or story.gathering
            or not story.campaign.visited):
        return None
    return [{"night": night, "why": run_mod.why_not_rest(
        story.campaign, story.module, night=night)} for night in (False, True)]


def rest(story: Story, *, night: bool) -> None:
    """The party stops between two scenes. Refused, a line says why."""
    if rests(story) is None:
        raise ValueError("a rest is for between two scenes")

    def body() -> None:
        _off_the_road(story, lambda: run_mod.rest(
            story.campaign, story.module, night=night).lines, _playing(story.campaign))
        _between(story)

    story.gate.run(body)


def make_ready(story: Story, slot: int, place: str, ref: str) -> None:
    """What a hero has ready for the day, after a night's sleep. #2108."""
    readying.pick(story, slot, place, ref)
    keep(story)


def ill(story: Story) -> list[dict[str, Any]]:
    """Each disease a hero has, between scenes: who can cure it, for how much, how often
    in a hundred that kills, and why it can't be done. #1389."""
    if rests(story) is None:
        return []
    return [{**{k: o[k] for k in ("slot", "name", "ref", "by", "scroll", "price", "purse",
                                  "kills", "missing")},
             "called": printed_name(o["ref"]) or "the disease", "hurt": o["hp"] < o["most"]}
            for o in cure_mod.offers(story.campaign, story.module)]


def cure(story: Story, slot: int, ref: str) -> None:
    """The player has the ritual worked on a hero, who can die of it. Where it can't be
    done `cure_mod.cure` says why, and changes nothing."""
    one = next((o for o in ill(story) if (o["slot"], o["ref"]) == (slot, ref)), None)
    if one is None:
        raise ValueError("There is nothing to cure now.")

    def body() -> None:
        _off_the_road(story, lambda: cure_mod.cure(story.campaign, story.module, slot, ref),
                      _playing(story.campaign))
        _between(story)

    story.gate.run(body)


def selling(story: Story) -> dict[str, Any] | None:
    """Who sells the party an answer, for what, and who can pay it. #2029."""
    if rests(story) is None or not _playing(story.campaign):
        return None
    return asked_mod.offers(story.campaign, story.module)


def ask(story: Story, slot: int | None) -> None:
    """An answer bought: for gold, or for a healing surge of the hero in `slot`."""
    if selling(story) is None:
        raise ValueError("There is nobody here to ask.")
    for line in asked_mod.buy(story.campaign, story.module, slot):
        story.seen(line, story.campaign.scene or "")
    keep(story)


#: What each place is called, and what is said of an empty one. #2156.
_WORN = {"weapon": "Weapon", "implement": "Implement", "armor": "Armor", "neck": "Neck",
         "arms": "Arms or shield", "head": "Head", "hands": "Hands", "feet": "Feet",
         "waist": "Waist", "ring": "Ring"}
_NONE = {"weapon": "Nothing magic", "armor": "Nothing magic", "arms": "Nothing magic",
         "implement": "Nothing magic. An implement is what some spells and prayers are "
                      "cast through: a wand, an orb, a holy symbol."}


def dressing(story: Story) -> bool:
    """Whether anybody may change what they wear: between scenes, or between two
    adventures, and while nothing is being worked out."""
    return not (story.gate.busy or story.gate.working or story.gathering
                or (story.over and story.campaign.ended != "module"))


#: What an item's plus is added to, by the item table's word for it.
_PLUS = {"attack_damage": "to hit, and to damage", "ac": "to Armor",
         "defences": "to Fortitude, Reflex and Will"}
_ACTIONS = {"standard": "a standard action", "move": "a move action",
            "minor": "a minor action", "free": "a free action",
            "immediate_reaction": "a reaction", "immediate_interrupt": "an interrupt",
            "opportunity": "an opportunity action"}


def _use(block: str, once: bool) -> str:
    """How often an item's power can be used, and what it takes. `once` is used up."""
    row = get(block)
    if row is None or (takes := _ACTIONS.get(row.action.value)) is None:
        return ""
    if once:
        return f"Works once, as {takes}."
    often = OFTEN[row.usage.value][0] if row.usage.value in OFTEN else str(row.usage)
    return f"{often[0].upper()}{often[1:]}, as {takes}."


def _told(ref: str, plus: int, level: int = 0) -> dict[str, Any]:
    """An item's name and what it does, for somebody who has not read the book: what the
    plus is for, how often its power works, its printed rules, what a critical hit adds.
    A line for a higher level than an item with this plus can have is left out."""
    row = game().execute("SELECT crit, enh_to, category FROM item WHERE ref = ?", (ref,)).fetchone()
    top = level or game().execute(
        "SELECT MAX(level) AS top FROM item_step WHERE ref = ? AND COALESCE(plus, 0) = ?",
        (ref, plus)).fetchone()["top"] or 0
    once = bool(row) and row["category"] in ("Consumable", "Alchemical Item")
    lines = []
    if plus and row and row["enh_to"] in _PLUS:
        lines.append(f"+{plus} {_PLUS[row['enh_to']]}.")
    for block in chargen._blocks_of(ref):
        printed = "\n".join(
            line for line in printed_rules(block).split("\n")
            if not (at := re.match(r"Level (\d+)", line)) or not top or int(at[1]) <= top)
        if printed:
            lines.append(f"{_use(block, once)}\n{printed}".strip())
    if row and row["crit"] and row["crit"] != "None":
        crit = row["crit"]
        if plus:
            crit = re.sub(r"\b1d(\d+) ([^+]*?) per plus", rf"{plus}d\1 \2", crit)
        lines.append(f"Critical hit: {crit}")
    if ref in _SCROLLS:
        lines.append(f"A scroll of a ritual. {_SCROLLS[ref]}")
    return {"name": printed_name(ref) or ref, "does": lines}


_FOUND = "A fight can't use it."
#: What a ritual's scroll is for. It is no item, so it has no lines of its own.
_SCROLLS = {raising.RITUAL: "It brings one dead hero back to life, between scenes.",
            cure_mod.RITUAL: "It cures one hero of one disease, between scenes. "
                             "The cure can kill whoever is badly hurt.",
            gloss.RITUAL: "It lets one hero read any one language until the next night, "
                          "between scenes."}
#: The same ritual in a book, for who can learn it. It is never in the pack. #1761.
_BOOK = ("A book with a ritual. {} After that they can read any one language for a day, "
         "between scenes, as often as they like.")


def _ritual_book(sheet: Any, nights: int) -> str:
    """What this hero gets for the price of the scroll that reads, or `""` for the scroll."""
    if not gloss.masters(sheet) or gloss.knows(sheet, nights) or gloss.RITUAL in sheet.rituals:
        return ""
    return _BOOK.format("This hero can learn it, which takes a night.")


def _plain_gear(sheet: Any) -> dict[str, str]:
    """What sort of thing is under the magic: "longsword", "scale armor". Rules words,
    so they are said with names off too."""
    world, eid = fielded(sheet.character)
    has = world.need(eid, Gear)

    def sort(arm: Any) -> str:
        return (arm.slug or arm.ref.removeprefix("w:")).replace("-", " ") if arm else ""

    said = {"weapon": sort(has.main), "implement": sort(has.implement),
            "armor": f"{has.armour} armor",
            "arms": ("", "light shield", "heavy shield")[has.shield]}
    return {place: words[:1].upper() + words[1:] for place, words in said.items()}


def gear(story: Story, slot: int) -> dict[str, Any]:
    """What this hero wears and carries, with names and the printed rules. #2156."""
    if not dressing(story):
        raise ValueError("Gear is for between two scenes.")
    page = wear.page(story.campaign, slot)

    def told(item: dict[str, Any]) -> dict[str, Any]:
        return {**item, **_told(item["ref"], item["plus"])}

    pack = [{**told(item), "label": _WORN[game().execute(
                 "SELECT slot FROM item WHERE ref = ?", (item["ref"],)).fetchone()["slot"]],
             "goes": [{**way, "off": [printed_name(ref) or ref for ref in way["off"]]}
                      for way in item["goes"]]} for item in page["pack"]]
    sheet = story.campaign.party.sheets[slot]
    worn = {item["ref"] for item in page["pack"]}
    # Potions and the like, dealt at the start or found: a fight uses either. #2238.
    once = _one_use(sheet.carried)
    others = [{"ref": ref, "count": count, **_told(ref, 0, sheet.level),
               # A scroll's one line is why a fight can't use it.
               **({"does": []} if ref in _SCROLLS else {}),
               "why_not": _SCROLLS.get(
                   ref, "" if ref in once or ref in sheet.consumables else _FOUND)}
              for ref in sorted({*sheet.consumables, *sheet.carried} - worn)
              if (count := sheet.consumables.get(ref, 0) + sheet.carried.get(ref, 0)) > 0]
    if gloss.RITUAL in sheet.rituals:
        others.append({"ref": gloss.RITUAL, "count": 1, **_told(gloss.RITUAL, 0), "does": [],
                       "why_not": _BOOK.format(
                           "Learned." if gloss.knows(sheet, story.campaign.rests)
                           else "It takes a night to learn.")})
    who = story.campaign.persona(slot).name
    plain = _plain_gear(story.campaign.party.sheets[slot])
    return {
        "name": who[:1].upper() + who[1:],
        "yours": story.campaign.controls(slot) == "human",
        "asks": choosing.offers(story, slot),
        "pack": pack,
        "others": others,
        "places": [{**told(place), "label": _WORN[place["id"]],
                    "sort": plain.get(place["id"], ""), "empty": _NONE.get(place["id"], "Nothing")}
                   for place in page["places"]]}


def change_gear(story: Story, slot: int, ref: str, place: str) -> None:
    """Put `ref` on in `place`, or with no ref take off what is there. Refused, the
    `ValueError` says why."""
    _dress(story, lambda: wear.swap_in(story.campaign, slot, ref, place) if ref
           else wear.swap_out(story.campaign, slot, place))


def settle(story: Story, slot: int, row: str, picked: list[str]) -> None:
    """Choose what an item asks its owner. Once, and for good. #2520."""
    _dress(story, lambda: wear.answer(story.campaign, slot, row, picked))


def _dress(story: Story, change: Callable[[], str]) -> None:
    """Make one change between two scenes and keep the story, or say why not."""
    if not dressing(story):
        raise ValueError("Gear is for between two scenes.")
    why = []

    def body() -> None:
        why.append(change())
        if not why[0]:
            keep(story)

    try:
        story.gate.run(body)  # one at a time, and never while a scene is played
    except RuntimeError as exc:
        raise ValueError("Gear is for between two scenes.") from exc
    if why[0]:
        raise ValueError(why[0])


def shopping(story: Story) -> str:
    """What the page says of the shop here, between two scenes. `""` for none, and where
    the player has no hero of their own to buy for. #2215."""
    open_now = shop.here(story.campaign, story.module) if dressing(story) else None
    return open_now.says if open_now is not None and _shoppers(story) else ""


def _shoppers(story: Story) -> list[int]:
    """The living heroes the player plays. The others look after their own gold."""
    return [i for i, sheet in enumerate(story.campaign.party.sheets)
            if story.campaign.controls(i) == "human" and not sheet.down]


_ONCE = "Works once"


def _slot_of(ref: str) -> str:
    row = game().execute("SELECT slot FROM item WHERE ref = ?", (ref,)).fetchone()
    return row["slot"] if row else ""


def shop_page(story: Story, slot: int) -> dict[str, Any]:
    """What is for sale and what this hero could sell, with names and printed rules. What
    they can buy comes first, and of that what is better than what they wear."""
    says, at = shopping(story), shop.here(story.campaign, story.module)
    if not says or at is None:
        raise ValueError("There is no shop here now.")
    if slot not in _shoppers(story):
        raise ValueError("This hero looks after their own gold.")
    campaign, sheet = story.campaign, story.campaign.party.sheets[slot]
    bare = wear._bare(sheet)
    worn = {k["slot"] for k in sheet.kit}
    stock = []
    for ref, level, price in at.stock:
        plus = wear.plus_at(ref, level)
        why = shop.why_not(sheet, ref, level, bare)
        # One in the pack already is no reason to buy another.
        gain = 0 if why or sheet.carried.get(ref) else wear.gain(sheet, ref, plus, bare)
        place = _slot_of(ref)
        stock.append({
            "ref": ref, "level": level, "price": price, "plus": plus, "why_not": why,
            "left": sheet.coins - price, "label": _WORN.get(place, _ONCE),
            "better": gain > 0,
            "helps": "" if gain < 1 else "Better than what is worn now" if place in worn
                     else "Nothing magic is worn there now",
            **_told(ref, plus, level)})
        if ref == gloss.RITUAL and (book := _ritual_book(sheet, campaign.rests)):
            stock[-1]["does"] = [book]
        elif ref == gloss.RITUAL and gloss.masters(sheet):
            stock[-1]["helps"] = "This hero has the ritual already"
    # What beats something worn goes before what fills an empty place.
    stock.sort(key=lambda i: (bool(i["why_not"]), not i["better"],
                              str(i["helps"]).startswith("Nothing"), i["level"], i["name"]))
    once = _one_use(sheet.carried)
    pack = []
    for ref, _level, pays, why in shop.offers(sheet):
        asked = _dealers_offer(story, slot, ref)
        pack.append({**_packed(sheet, ref, "Works once" if ref in once else "Not worn"),
                     "pays": pays, "why_not": "" if asked else why, "offers": asked})
    # What the others carry and nobody can use. It goes only on the player's word. #2244.
    spare = []
    for other, ref in sale.spare(campaign, story.module):
        theirs = campaign.party.sheets[other]
        pays = next((o[2] for o in shop.offers(theirs) if o[0] == ref), 0)
        who = campaign.persona(other).name
        spare.append({**_packed(theirs, ref, "Not worn"), "slot": other, "pays": pays,
                      "who": who[:1].upper() + who[1:], "why_not": "",
                      "offers": _dealers_offer(story, other, ref)})
    asking = sale.asking(campaign, story.module)
    return {
        "asking": asking and {
            "who": asking["by"], "why_not": asking["missing"],
            "odds": round(100 * Way("", "free", "streetwise", asking["bonus"],
                                    asking["dc"]).odds)},
        "dealers": [{"name": d.name, "place": d.place, "says": d.says}
                    for d in sale.dealers(campaign, story.module)],
        "spare": spare,
        "says": says, "slot": slot, "gold": sheet.coins, "stock": stock,
        "heroes": [{"slot": i, "name": who[:1].upper() + who[1:]} for i in _shoppers(story)
                   if (who := campaign.persona(i).name)],
        "pack": pack}


def _packed(sheet: Any, ref: str, otherwise: str) -> dict[str, Any]:
    """One kind of thing in a pack, for the page of a shop."""
    plus = sheet.packed.get(ref, {}).get("plus", 0)
    return {"ref": ref, "label": _WORN.get(_slot_of(ref), otherwise),
            "count": sheet.carried[ref], "plus": plus,
            **_told(ref, plus, shop.held_at(sheet, ref))}


def _dealers_offer(story: Story, slot: int, ref: str) -> list[dict[str, Any]]:
    """What each dealer here would do for one rare thing, and for how much gold."""
    least, most = sale.auction(sale.worth(story.campaign.party.sheets[slot], ref))
    return [{"dealer": who, "way": way, "gold": gold,
             "least": least if way == "auction" else gold,
             "most": most if way == "auction" else gold, "terms": sale.terms(way),
             "why_not": why}
            for item, _level, who, way, gold, why
            in sale.bids(story.campaign, story.module, slot) if item == ref]


def for_sale(story: Story) -> list[dict[str, Any]]:
    """What is with a dealer: who has it and where, since when, how it stands, and what
    stops the player from asking for it back. #2244."""
    if not dressing(story):
        raise ValueError("That is for between two scenes.")
    near = {d.name for d in sale.dealers(story.campaign, story.module)}
    out = []
    for one in sale.out_for_sale(story.campaign):
        where = f"{one['dealer']} has it, {one['place']}."
        at_auction = one["way"] == "auction"
        least = f" You asked for at least {one['least']:,} gold." if one["least"] else ""
        if one["sold"]:
            state = (f"Sold for {one['gold']:,} gold. You get it at the next place with a "
                     "dealer, or when the adventure ends.")
        elif one["unsold"]:
            state = (f"Nobody bid enough. The best bid was {one['gold']:,} gold.{least} It "
                     "comes back at the next place with a dealer.")
        elif at_auction:
            state = f"The auction is still to come.{least} {sale.terms('auction')}"
        else:
            state = (f"Not sold yet. It brings {one['gold']:,} gold when it is. "
                     f"{sale.terms('for you')}")
        since = ("since the last long rest" if not one["rests"] else "one long rest ago"
                 if one["rests"] == 1 else f"{one['rests']} long rests ago")
        out.append({
            "id": one["id"], "ref": one["ref"], "plus": one["plus"], "sold": one["sold"],
            "who": one["who"][:1].upper() + one["who"][1:], "where": where,
            "since": f"Handed over {since}.", "state": state,
            "why_not": "It is sold already." if one["sold"] else ""
                       if one["dealer"] in near else f"{where} Go there to ask for it back.",
            **_told(one["ref"], one["plus"], _level(story))})
    return out


def ask_back(story: Story, ident: int) -> None:
    """Have something back from a dealer. Refused, the `ValueError` says why."""
    if not dressing(story):
        raise ValueError("That is for between two scenes.")
    _trade(story, lambda: sale.ask_back(story.campaign, story.module, ident))


def trade(story: Story, slot: int, ref: str, level: int, sells: bool, dealer: str = "",
          way: str = "", least: int = 0) -> None:
    """Buy one thing, or sell one out of the pack: to the shop, or to a dealer if one is
    named. Refused, the `ValueError` says why."""
    if not shopping(story):
        raise ValueError("There is no shop here now.")
    campaign, module = story.campaign, story.module
    _trade(story, lambda: (
        sale.sell_rare(campaign, module, slot, ref, dealer, way, least) if dealer
        else shop.sell(campaign, module, slot, ref) if sells
        else shop.buy(campaign, module, slot, ref, level)))


def ask_around(story: Story) -> str:
    """Look for one more buyer, and tell what came of it. Refused, the `ValueError` says
    why. #2246."""
    if not shopping(story):
        raise ValueError("There is no shop here now.")
    told = []

    def deal() -> str:
        try:
            line = sale.ask_around(story.campaign, story.module)
        except ValueError as exc:
            return str(exc)
        story.seen(line, story.campaign.scene or "")
        told.append(story.lines[-1]["text"])
        return ""

    _trade(story, deal)
    return told[0]


def _trade(story: Story, deal: Callable[[], str]) -> None:
    """Make one deal and save it. `deal` says why not."""
    why: list[str] = []

    def body() -> None:
        why.append(deal())
        if not why[0]:
            keep(story)

    try:
        story.gate.run(body)  # one at a time, and never while a scene is played
    except RuntimeError as exc:
        raise ValueError("There is no shop here now.") from exc
    if why[0]:
        raise ValueError(why[0])


def finds(story: Story) -> list[dict[str, Any]]:
    """What the player may still pick, between scenes. It can wait: the save keeps it."""
    return wear.waiting(story.campaign) if dressing(story) else []


def _find(story: Story, at: int) -> dict[str, Any]:
    one = next((f for f in finds(story) if f["at"] == at), None)
    if one is None:
        raise ValueError("There is nothing to pick now.")
    return one


def pick_page(story: Story, at: int) -> dict[str, Any]:
    """Everything this find may be, best first, with names and the printed rules. #2216."""
    one = _find(story, at)
    heroes = [who[:1].upper() + who[1:] for who in (
        story.campaign.persona(i).name for i in range(len(story.campaign.party.sheets)))]
    return {**one, "name": heroes[one["slot"]], "open": len(story.campaign.picks),
            "heroes": [{"slot": i, "name": who} for i, who in enumerate(heroes)
                       if not story.campaign.party.sheets[i].down],
            "items": [{**item, **_told(item["ref"], item["plus"], item["level"]),
                       "label": _WORN[item["place"]],
                       "helps": [heroes[i] for i in item["helps"]]}
                      for item in wear.pick_list(story.campaign, at)]}


def pick_find(story: Story, at: int, ref: str, slot: int, count: int) -> None:
    """The player picks what a find is, and who carries it. `count` is how many were open
    on the page: numbers move up after a pick, and a second click must not take the next."""
    _find(story, at)
    if count != len(story.campaign.picks):
        raise ValueError("That one has been picked already.")
    why: list[str] = []

    def body() -> None:
        try:
            line = run_mod.pick(story.campaign, at, ref, slot)
        except ValueError as exc:
            why.append(str(exc))
            return
        story.seen(line, story.campaign.scene or "")
        keep(story)

    try:
        story.gate.run(body)
    except RuntimeError as exc:
        raise ValueError("There is nothing to pick now.") from exc
    if why:
        raise ValueError(why[0])


def _level(story: Story) -> int:
    return max((s.level for s in story.campaign.party.sheets), default=0)


def _heroes(campaign: Campaign) -> list[dict[str, Any]]:
    """How each hero is holding up. `None` is as many as a fresh one has. #1945."""
    control = campaign.control
    return [{
        "name": (f"{campaign.personas[i].name}, {sheet.cls}"
                 if i < len(campaign.personas)
                 # One nobody named is called what they are.
                 and campaign.personas[i].name.lower() != sheet.cls else sheet.cls),
        "yours": i < len(control) and control[i] == "human",
        "hp": sheet.hp,
        "hp_max": sheet.max_hp,
        "surges": (None if sheet.surges is not None
                   and sheet.surges >= sheet.max_surges > 0 else sheet.surges),
        "surges_max": sheet.max_surges,
        "items": sum(sheet.carried.values()),
        "beast": beasts.of(sheet, Wire(show_names=names_enabled())),
        "dead": sheet.down,
        # Raised from the dead, and not over it. #2201.
        "weak": bool(sheet.weak),
        **purse.of(sheet),
    } for i, sheet in enumerate(campaign.party.sheets)]


def _better_packed(story: Story) -> list[int]:
    """The player's heroes with something in the pack that beats what they wear. Nobody
    puts it on for them, so the page has to say so. #2156."""
    if not dressing(story):
        return []
    return [i for i, s in enumerate(story.campaign.party.sheets)
            if s.carried and story.campaign.controls(i) == "human" and any(
                wear.gain(s, ref, s.packed.get(ref, {}).get("plus", 0)) for ref in s.carried)]


def adventures(played: Iterable[str] = ()) -> list[dict[str, Any]]:
    """Every adventure here but those `played`, the lowest level first.

    The user's own converted books and the ones that ship here. A file that does not
    load is left out: it is somebody's import half done, not a choice.
    """
    seen, found = set(played), []
    for path in (*sorted((ROOT / "modules").glob("*/module.json")),
                 *sorted((ROOT / "scripts/fixtures/modules").glob("*.json"))):
        try:
            module = load(path)
        except (OSError, ModuleError):
            continue
        if module.id not in seen:
            seen.add(module.id)
            found.append({"module": str(path.relative_to(ROOT)), "id": module.id,
                          "level": module.party_level})
    return sorted(found, key=lambda f: (f["level"], f["id"]))


def next_up(story: Story) -> list[dict[str, Any]]:
    """The adventures this party could play on into, nearest its level first. #1933."""
    found = adventures((story.campaign.module, *(p.module for p in story.campaign.past)))
    return sorted(found, key=lambda f: (abs(f["level"] - _level(story)), -f["level"]))


def play_on(story: Story, module_path: str) -> None:
    """The same party into another adventure. `ValueError` says why not."""
    path = Path(module_path)
    module = load(path if path.is_absolute() else ROOT / path)
    if story.gate.busy:
        raise ValueError("this adventure is not finished")
    story.campaign = run_mod.play_on(story.campaign, module)
    story.module, story.streaming = module, ""
    story.path = str(path if path.is_absolute() else ROOT / path)
    story.over, story.outcome, story.notes = False, "", []
    story.gathering = story.by_hand
    story.seen(run_mod.Line(f"The same party goes on to {module.id}.", "note"),
               story.campaign.scene)
    keep(story)


def heard_as(line: str, how: str) -> tuple[str, str]:
    """A typed line as what is said and what is done. The player's word on which it is
    settles it. #2352."""
    if how:
        whole = line.strip()
        if how == "say":
            return whole.strip("\"\u201c\u201d").strip(), ""
        return "", whole.strip("*").strip()
    got = heard.read_line(line)
    return got.plain, got.doing


def who_tries(story: Story, line: str) -> list[list[str]]:
    """The companions who would try what a typed line asks: a list for each thing asked, of
    those who might do it. Empty when it is the player's own, and where nobody can be asked:
    a riddle, or the inn. #2381, #2380."""
    question, scene = story.gate.question, story.module.scenes.get(story.campaign.scene or "")
    if question is None or question.kind != "say" or scene is None:
        return []
    return run_mod.who_is_asked(story.campaign, scene, line)


def say(story: Story, speech: str, doing: str, pick: int | None = None, *,
        mine: bool = False, to: str = "") -> None:
    """Hand the worker the line the person typed, or which choice they made. `to` is whom
    the words are for, where only the rest of the line says so."""
    question = story.gate.question
    if question is not None and question.kind == "fight":
        # Back from the board, or 1: the computer is to play the rest of it.
        fight = SESSIONS.get(question.options[0]["id"])
        if isinstance(fight, StoryFight) and not fight.over:
            if pick != 1:
                return
            fight.play_for_me()
        story.gate.answer_free(pick)
        return
    if pick is not None:
        story.gate.answer_free(pick)
        return
    story.gate.answer_free({"speech": speech, "doing": doing, "mine": mine, "to": to})


def _fight_now(question: Any) -> dict[str, Any] | None:
    """The fight the player has a place in: where to find it, and whether it is done."""
    if question is None or question.kind != "fight":
        return None
    fight = SESSIONS.get(question.options[0]["id"])
    return {"id": question.options[0]["id"],
            "over": not isinstance(fight, StoryFight) or fight.over,
            "spends": fight.spends() if isinstance(fight, StoryFight) else []}


_HELD = {
    "prisoner": "{who} is a prisoner. Win {fight} to free them, and don't wait too long.",
    "eaten": "{who} is dead. Win {fight} to find what is left of them.",
    "raised": "{who} is dead, and walks again. Beat them in {fight}.",
    "dead": "{who} is dead, and lies where they fell. Win {fight} to get there."}


def _held(story: Story) -> list[str]:
    """Whom the foes have since the party ran, and how to get them back. How many nights
    a prisoner has is not for the player to know. Once the story is over nobody can be
    got back. #2245."""
    if story.over:
        return []
    rooms = {s.where: s.title for s in story.module.scenes.values()
             if s.kind == "combat" and s.name}
    return [_HELD[c["fate"]].format(
        who=c["name"][:1].upper() + c["name"][1:],
        fight=f"the fight “{rooms[c['room']]}”" if c["room"] in rooms
        else "the fight you ran from") for c in away.held(story.campaign)]


def wake(story: Story, roles: dict[str, llm.Role]) -> None:
    """Load what answers in this story while the player is reading. #2369."""
    story.voices = () if story.scripted else tuple(roles.values())
    warming.wake(story.voices)


def _map(story: Story) -> dict[str, Any] | None:
    """The party's map of a town. Its picture is a printed page: none with names off. #1795."""
    held = run_mod.town_map(story.campaign, story.module)
    return held if held is None or names_enabled() else held | {"picture": "", "size": [0, 0]}


def state(story: Story) -> dict[str, Any]:
    """What the page needs to draw. The hand-maintained wire contract."""
    # **`.scenes.get` rather than `.scene()`**, which is a bare dict index
    # and raises `KeyError`. With a module that can be swapped under a live
    # campaign, a reader that raises takes the whole page down; `None` here
    # already means "no scene" everywhere below.
    scene = story.module.scenes.get(story.campaign.scene or "")
    question = story.gate.question
    better = _better_packed(story)
    asked = choosing.waiting(story) if dressing(story) else set()
    lines, cards = naming.marked(story.module, story.campaign, story.lines)
    return {
        "id": story.id,
        "module": story.module.id,
        "gathering": story.gathering,
        "scene": scene.id if scene else "",
        "scene_name": scene.title if scene else "",
        "scene_kind": scene.kind if scene else "",
        # How many wrong answers its puzzle takes before the party moves on.
        "tries": scene.puzzle.tries if scene and scene.puzzle else 0,
        "lines": lines,
        "earned": purse.earned(lines),
        # One for each name the lines hold, as it is written there. #2357.
        "cards": cards,
        "notes": story.notes,
        "outcome": story.outcome,
        "over": story.over,
        # `module` when it was played to its end, `wiped` when the party died, `hero`
        # when the player's own hero did, `late` when time ran out. Only the first can
        # play on. `taken`: a hero or the whole party, and nobody got them out.
        "ended": story.campaign.ended,
        "held": _held(story),
        "level": _level(story),
        "god": story.god,
        # **The DM's own phase**, where `thinking` used to be inferred from
        # the worker being busy. #931. Empty whenever no model is being
        # asked, and never `thinking` for a model with no reasoning phase.
        "phase": story.phase,
        # Its model is still being loaded, so an answer has to wait for that first.
        "waking": warming.loading(story.voices),
        "working": story.gate.working,
        "fights": story.fights,
        "heroes": [{**h, "better": i in better, "asked": i in asked,
                    "plays": whose.plays(story, i)}
                   for i, h in enumerate(_heroes(story.campaign))],
        "rests": rests(story),
        "readies": readying.offers(story, _told),
        "dressing": dressing(story),
        "raisable": raisable(story),
        "ill": ill(story),
        "unread": unread(story),
        "selling": selling(story),
        "shop": shopping(story),
        "for_sale": len(story.campaign.consigned) if dressing(story) else 0,
        "shopper": next(iter(_shoppers(story)), 0),
        "finds": finds(story),
        "challenge": story.challenge,
        "skills": story.skills,
        "lacks": story.lacks,
        "moment": story.moment,
        "map": _map(story),
        "fight": _fight_now(question),
        # Set when the worker is parked waiting for the person to speak.
        "asking": (
            {"slot": question.chooser, "prompt": question.prompt,
             # `say` for a hero's line, with an option when the scene may end
             # here instead, `tell` for a plain one, `choose` for
             # one of `options`, `hero` to make somebody, `level` to pick what
             # hero `slot` gains, `try` for one of a skill challenge's `options`,
             # `heir` for whom to play now that their hero is dead, `raise` for whether
             # to bring back one who is, `puzzle` for a
             # typed answer to `prompt`,
             # `door` for the way out of a room, `back` when it is in another one,
             # `spend` for whether a hero may use up what they carry in a hard fight,
             # `near` for going in, past or back before a fight in a town.
             "kind": question.kind, "options": question.options}
            if question else None
        ),
    }
