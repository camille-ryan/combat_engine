#!/usr/bin/env python
"""Play a module: roleplay, skill challenges, fights, and the party between them.

    uv run scripts/play.py --validate scripts/fixtures/modules/sunken-mill.json
    uv run scripts/play.py --play scripts/fixtures/modules/sunken-mill.json
    uv run scripts/play.py --play modules/keep/module.json --seed 12 --save keep
    uv run scripts/play.py --resume keep
    uv run scripts/play.py --list

`fight.py` plays one encounter and `fight.py --fights N` plays several against
one party. Neither knows what the fights are *for*. This reads an adventure --
a graph of scenes, some of which are fights -- and plays it through, carrying
the party's wounds, spent powers and surges from one scene to the next and
writing the whole thing down so it can be picked up again.

**`--no-dm` is the default and is not a degraded mode.** With it a scene is
its own written text, and where a scene genuinely branches you are asked
which way. That matters for two reasons: `check.py` runs this and an
instrument that needs a network and an API key is an instrument that goes red
for the wrong reason, and a person who has not configured a model should
still be able to play. The model is the other half (#794) and is additive.

Be clear about how little the asking currently amounts to, because the first
draft of this docstring claimed a menu that did not exist. A roleplay scene
prints its brief and advances; the only interaction is the branch prompt, and
**a linear adventure has no branches at all** -- neither the converted module
nor the fixture has a single scene with two exits. The prompt is real and it
is almost never reached.

**On names.** The rest of `scripts/` prints refs and never names, and this is
the one place that differs: a scene's prose and its word for a creature come
out of the module file, which the person running this supplied themselves and
which is git-ignored. Nothing here reads `localization/names.json` and nothing
here prints a name that came out of the tree -- with no module, there is
nothing to show. Monsters are still identified by ref wherever the module
gave no word of its own.
"""

from __future__ import annotations

import argparse
import re
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from combat_engine.db import localisation
from combat_engine.story import Party, importer, intake, reached
from combat_engine.story import beat as beat_mod
from combat_engine.story import challenge as challenge_mod
from combat_engine.story import doors as doors_mod
from combat_engine.story import maker as maker_mod
from combat_engine.story import module as module_mod
from combat_engine.story import run as run_mod
from combat_engine.story import save as save_mod
from combat_engine.story import tavern as tavern_mod
from combat_engine.story.llm import Role

#: Scenes one invocation will play before stopping. A module graph can have a
#: cycle in it -- a published adventure legitimately loops a location -- so a
#: run needs a bound that is not "until the campaign ends".
LIMIT = 200

#: How long one hold at the import frontier waits before asking again,
#: and how long a run waits in total before giving up on the importer.
#:
#: **Seconds, because the thing being waited for moves in seconds.** A
#: budget counted in retries is spent instantly by a loop with no sleep
#: in it, which reported a frontier as stuck while the enricher was
#: two scenes in and still working.
HOLD_WAIT = 1.0
HOLD_BUDGET = 120.0


def validate(path: str) -> int:
    """Load a module and say what is wrong with it, or what is in it."""
    try:
        module = module_mod.load(path)
    except module_mod.ModuleError as exc:
        print(exc)
        return 1
    kinds: dict[str, int] = {}
    for scene in module.scenes.values():
        kinds[scene.kind] = kinds.get(scene.kind, 0) + 1
    print(f"{module.id}: {len(module.scenes)} scenes, opening at {module.start}")
    print(f"  party       level {module.party_level}, {module.party_size} characters")
    if module.edition:
        print(f"  converted from  {module.edition}")
    print("  scenes      " + ", ".join(f"{n} {k}" for k, n in sorted(kinds.items())))
    if module.flags:
        print("  flags       " + ", ".join(f"{k}={v}" for k, v in module.flags.items()))
    if lost := reached.report(module):
        print(f"  pages       {lost}")
    if loose := run_mod.unsorted(module):
        print(f"  graph       {loose}")
    return 0


#: `--cast` could not ask its question, which is not a pass. `check.py`
#: reads this the way `leaks.py`'s own `NOTHING_IN_SCOPE` is read.
NO_DATABASE = 3


def cast(path: str) -> int:
    """Does every foe line in this module name a creature the database holds?

    `#1812`, on Camille's note reviewing the ingest flowchart:

    > *"The check command running without the games db. I think this is
    > almost entirely fine, but it would be useful to see if monsters in
    > the module already exist in the db."*

    **A separate flag and not part of `--validate`, deliberately.**
    `--validate` is the one command a converter runs before anything is
    built, so it works with no `game.db` at all and resolution is not done
    at validation time -- `story/CLAUDE.md` states that as a rule. Folding
    this in would make the cheap check depend on a built database.

    **A miss is not an error and the output says so.** `cast_list` falls
    through the name tier to theme matching by design, which is why a
    module from another edition works at all. What is wrong today is that
    the name tier's hit rate is the component's own stated measurement --
    *"the name tier is tried first, and its hit rate is the measurement to
    keep"* -- and nothing printed it, so a converter saw a clean
    `--validate` while a dozen opposition lines were quietly dressed as
    whatever the theme tier picked.

    **`usable` and `in_tier` are asked separately, because a ref that
    resolves and cannot be fielded is a different failure wearing the same
    symptom.** A name hit rate alone says nothing about whether those refs
    can be put on a board at this module's level, and `loader.pick`'s gate
    lives in `pick` rather than in `spawn`.
    """
    from combat_engine.db import GAME
    from combat_engine.story import cast_list

    try:
        module = module_mod.load(path)
    except module_mod.ModuleError as exc:
        print(exc)
        return 1
    if not GAME.exists():
        # **Refused rather than reported as clean.** A walk that cannot see
        # its subject exiting 0 is indistinguishable from one that looked
        # and found nothing, which is the fault `scripts/CLAUDE.md` names.
        print(f"{module.id}: no built database at {GAME}, so whether these "
              f"creatures exist cannot be asked.\n"
              f"  Run: uv run scripts/build.py")
        return NO_DATABASE

    lines = resolved = 0
    ranked: dict[str, int] = {}
    missing: list[tuple[str, str, int, str]] = []
    unusable: list[tuple[str, str, str]] = []
    out_of_tier: list[tuple[str, str, str]] = []
    for scene in module.scenes.values():
        for foe in scene.foes:
            lines += 1
            ranked[foe.rank] = ranked.get(foe.rank, 0) + 1
            ref = cast_list.find_by_name(foe.name)
            if not ref:
                missing.append(
                    (scene.id, foe.name, foe.count, foe.rank))
                continue
            resolved += 1
            if not cast_list.usable(ref):
                unusable.append((scene.id, foe.name, ref))
            elif not cast_list.in_tier(ref, module.party_level):
                out_of_tier.append((scene.id, foe.name, ref))

    rate = resolved / lines if lines else 0.0
    print(f"{module.id}: {lines} foe line(s) over "
          f"{sum(1 for s in module.scenes.values() if s.foes)} scene(s) "
          f"with opposition")
    print(f"  by name     {resolved} of {lines} resolve  {rate:.0%}")
    # **The rank is reported whether or not the name resolves.** It is
    # what decides the pool when the name does not, and a converted
    # module INFERS it -- `intake._ranked` makes a one-creature line
    # with a proper name an `elite` -- so it is a claim of ours rather
    # than the page's and has to be visible to be disagreed with.
    # `#1835`.
    if ranked:
        print("  ranks       " + ", ".join(
            f"{n} {r}" for r, n in sorted(ranked.items())))
    if missing:
        print(f"  no ref      {len(missing)} -- the theme tier will dress "
              f"these, so the fight is built from the module's words rather "
              f"than its creatures")
        for sid, name, count, rank in missing:
            mark = "" if rank == "standard" else f"  [{rank}]"
            print(f"                {sid:<38} {count} x {name}{mark}")
    if unusable:
        print(f"  not usable  {len(unusable)} -- the ref exists and "
              f"`loader.pick` will not offer it (unwritten, or defective)")
        for sid, name, ref in unusable:
            print(f"                {sid:<38} {name} -> {ref}")
    if out_of_tier:
        print(f"  out of tier {len(out_of_tier)} at party level "
              f"{module.party_level} -- resolves, and is deferred at play "
              f"time rather than fielded out of its depth")
        for sid, name, ref in out_of_tier:
            print(f"                {sid:<38} {name} -> {ref}")
    _against_the_page(module)
    if not lines:
        print("  no combat scene states a roster, so there is nothing to ask")
    # **Exit 0 even with misses.** They are the designed fallthrough, not a
    # defect, and a gate that reddened on them would be a gate on every
    # cross-edition module. The number is the product here.
    return 0


def _against_the_page(module: module_mod.Module) -> None:
    """Each fight's creatures, priced, against the XP the page prints. #1993.

    A fight that is short has usually lost somebody, and it is usually the
    leader. Two printed numbers, so nothing here is a guess. A trap the page
    lists counts when the scene names it and it can be armed.
    """
    from combat_engine.content.terrain import named_trap
    from combat_engine.story import cast_list, xp

    agree, unpriced, unknown, off = 0, 0, [], []
    for scene in module.scenes.values():
        if not scene.foes:
            continue
        if not scene.xp:
            unpriced += 1
            continue
        total, blind = 0.0, []
        for foe in scene.foes:
            ref = cast_list.find_by_name(foe.name)
            if not ref:
                blind.append(foe.name or foe.rank)
            elif foe.worth:
                times = 1 + ((foe.until - foe.at) // foe.every
                             if foe.every else 0)
                total += foe.count * times * float(cast_list._facts(ref)[0])
        for trap in scene.traps:
            ref = cast_list.find_trap(trap.name)
            if ref and named_trap(ref):
                total += xp.for_traps([ref] * trap.count)
            else:
                blind.append(trap.name)
        if blind:
            unknown.append((scene.id, scene.xp, total, blind))
        elif abs(total - scene.xp) <= scene.xp * 0.05:
            agree += 1
        else:
            off.append((scene.id, scene.xp, total))
    print(f"  against the page's XP: {agree} agree, {len(off)} do not, "
          f"{len(unknown)} hold a creature or trap we cannot field, "
          f"{unpriced} print none")
    for sid, says, ours in off:
        print(f"                {sid:<38} page {says}, ours {ours:.0f}")
    for sid, says, ours, blind in unknown:
        print(f"                {sid:<38} page {says}, ours {ours:.0f} "
              f"and {', '.join(blind)}")


def choose_exit(scene: module_mod.Scene, module: module_mod.Module) -> str:
    """Ask which way, when a scene genuinely branches. `""` takes the first.

    **Only at a terminal.** `check.py` runs this script as a subprocess that
    inherits stdin, so an unconditional prompt would block the whole suite
    the day somebody writes a branching module. Not hypothetical -- it is the
    shape of bug that waits for the one commit that makes it reachable.
    """
    exits = list(scene.exits)
    if len(exits) < 2 or not sys.stdin.isatty():
        return ""
    print("   where do they go?")
    for i, exit_id in enumerate(exits):
        other = module.scenes[exit_id]
        mark = "*" if i == 0 else " "
        print(f"     {mark}{i}  {exit_id:<36} {other.name}")
    while True:
        try:
            said = input("     [0] ").strip()
        except EOFError:
            return ""
        if not said:
            return ""
        if said.isdigit() and 0 <= int(said) < len(exits):
            return exits[int(said)]
        print(f"     a number from 0 to {len(exits) - 1}, or Enter.")


def choose_door(ways: tuple[doors_mod.Door, ...]) -> str:
    """Which way, once a room is over. Only at a terminal, as above."""
    print("   where do they go?")
    for i, door in enumerate(ways):
        print(f"      {i}  {door.says}")
    while True:
        try:
            said = input("     [0] ").strip()
        except EOFError:
            return ""
        if not said:
            return ""
        if said.isdigit() and int(said) < len(ways):
            return ways[int(said)].to
        print(f"     a number from 0 to {len(ways) - 1}, or Enter.")


def choose_advantage(run: challenge_mod.Running, tried: challenge_mod.Attempt) -> str:
    """What a hard success is spent on. Only at a terminal, as above. #2375."""
    ways = [(challenge_mod.TWICE, "count it twice")]
    if run.failures:
        ways.append((challenge_mod.BACK, "take back a failure instead"))
    ways.append((challenge_mod.KEEP, "count it once, and keep the advantage"))
    print(f"   {tried}: a hard one, and made. {run.tally}.")
    for i, (_way, says) in enumerate(ways):
        print(f"      {i}  {says}")
    while True:
        try:
            said = input("     [0] ").strip() or "0"
        except EOFError:
            return challenge_mod.sensible(run, tried)
        if said.isdigit() and int(said) < len(ways):
            return ways[int(said)][0]
        print(f"     a number from 0 to {len(ways) - 1}, or Enter.")


#: Speech inside a single typed answer: anything in **double** quotes.
#:
#: Single quotes are not delimiters, and including them was a bug with a
#: one-keystroke repro: typing `"And what is the warden's ledger worth?"`
#: came back as speech `And what is the warden` and action `s ledger
#: worth?"`, because the apostrophe closed the quote. An apostrophe in a
#: spoken line is ordinary English; a single-quoted line is not something
#: people type at a prompt.
#:
#: **The example is invented.** It used to quote a printed item name from
#: one of the adventures, which no leak pass could see: that name is an
#: *item*, so it is not in the cast `--modules` reads, and a short phrase
#: matches none of its page-length prose runs. `#1843`.
SPOKEN = re.compile(r'[“"](.+?)[”"]')

#: Player lines for an unattended run, consumed in order, or `None` when a
#: person is answering. `--lines` fills it.
#:
#: **This exists because the recipe `story/NOTES.md` records does not work.**
#: That note says to *"feed a fixed list of player lines on stdin to
#: `play.py --play <module> --seed 21 --solo --god-mode`"*, and `declare`
#: returns `"", ""` on `not sys.stdin.isatty()` **before it reads anything**
#: -- so a scripted run has a silent player and stdin is never touched. The
#: recipe went stale against the code and nothing could notice: a silent
#: player is a legal run that prints nothing wrong.
#:
#: What it costs is not cosmetic. A `--solo --god-mode` arm over the whole
#: of chapter 1 supplied **3 facts across 18 beats**, where an interactive
#: log of the same module supplied 19 across 47 -- because almost nothing
#: the companions declare matches an affordance, so almost nothing is ruled
#: and almost no fact is handed to the DM. `echo` and `covered` are
#: `#1770`'s two headline counts and both had a denominator of 3. **The arm
#: could not measure the thing it was built to measure.**
#:
#: A list and not a generator, so `--lines` can say how many it read and the
#: run can say how many were left over -- a scripted arm that ran out of
#: lines half way is a different measurement from one that did not.
SCRIPTED: list[str] | None = None


#: An explicit "sit this beat out" in a lines file. **A bare dash and not a
#: blank line**, which is what the first draft used: a bank written with
#: comment headers between its scenes has blank lines as *formatting*, and
#: that draft read 12 of 53 entries as deliberate silences. Sitting out is a
#: real thing to do in a conversation and has to be expressible, but it has
#: to be expressed rather than fallen into -- a silent player is the fault
#: this whole flag exists to fix.
SIT_OUT = "-"


def load_lines(where: Path) -> list[str]:
    """Player lines from a file, one per line, in the order they are used.

    Blank lines and `#` comments are formatting and are dropped -- `#` is the
    convention a module file already uses for `_note`, so a bank can say
    which scene each block was written for. A line that is just `-` is an
    explicit sit-out and comes through as empty.
    """
    out: list[str] = []
    for raw in where.read_text().splitlines():
        said = raw.strip()
        if not said or said.startswith("#"):
            continue
        out.append("" if said == SIT_OUT else said)
    return out


def scene_over(playing: beat_mod.Playing) -> bool:
    """*"You may now end the scene."* `#1765`.

    Camille's ask, verbatim: *"it might be worth having a 'you may now end
    the scene' notifier, and be able to click 'end scene' to trigger the
    transition. Not clicking that would allow things like asking for
    additional information."* So **the default is to end** -- Enter takes
    the ending the engine was going to take anyway, and saying no is the
    deliberate act.

    Asked only when running out of beats is the only thing ending the
    scene, which `beat.play_scene` decides; a scene that reached a
    transition is not offered.

    **Scripted and non-tty both answer yes**, which is the half that keeps
    `check.py` terminating: a suite asked whether it would like more beats
    and answering "no" forever does not fail, it hangs. A scripted bank is
    a list of intents and carries no answer to this, so it takes the
    default too rather than consuming a line meant for a character.
    """
    if SCRIPTED is not None or not sys.stdin.isatty():
        return True
    try:
        said = input(
            f"\n  That is {len(playing.beats)} exchange(s). End the scene? "
            f"[Enter to end, 'n' to go on] ").strip().lower()
    except EOFError:
        return True
    return not said.startswith("n")


def stop_and_rest(campaign: save_mod.Campaign, module: Any, *, dice: bool,
                  printed: Any) -> None:
    """Go on, or stop? Only asked of somebody at a keyboard. #1981."""
    while True:
        try:
            said = input("  [Enter to go on, 'rest' for five minutes, 'sleep' "
                         "for the night] ").strip().lower()
        except EOFError:
            return
        if said not in ("rest", "sleep"):
            return
        made = run_mod.rest(campaign, module, night=said == "sleep")
        for line in made.lines:
            print(f"   {line if dice else line.named(printed)}")
        print(f"   {run_mod.party_line(campaign)}")


def declare(actor: beat_mod.Actor, situation: str) -> tuple[str, str]:
    """Ask a person what their character does. One prompt, not two.

    **It used to ask twice -- `say:` then `do:` -- and that was awkward to
    answer.** The split exists inside the loop for a good reason: the
    matcher reads speech and action together while the DM is shown them
    apart, so an intent carries both. But that is the loop's business. At
    the keyboard it meant deciding, before typing anything, which half of
    a sentence you were in, and answering a second prompt with nothing to
    say in it.

    One line now, and the quotes do the splitting -- which is how people
    write this anyway:

        > I lean on the gate. "Who actually runs this place?"
          speech: Who actually runs this place?
          doing:  I lean on the gate.

    No quotes means it is all action, which is the common case and costs
    the typist nothing. Enter means sit this beat out, which is a real
    thing to do in a conversation.
    """
    del situation
    # **Scripted first, and the tty check second.** A scripted arm has to
    # work headless, which is the whole point of it, and the non-tty branch
    # below is what made `story/NOTES.md`'s recorded recipe silently useless.
    if SCRIPTED is not None:
        said = SCRIPTED.pop(0).strip() if SCRIPTED else ""
    elif not sys.stdin.isatty():
        return "", ""
    else:
        try:
            said = input(f"\n  {actor.name} ({actor.cls}) -- "
                         f"what do you do? ").strip()
        except EOFError:
            return "", ""
    if not said:
        return "", ""
    spoken = SPOKEN.findall(said)
    if not spoken:
        return "", said
    doing = SPOKEN.sub("", said).strip(" .,;")
    return " ".join(spoken).strip(), doing


def _print_head(scene: module_mod.Scene) -> None:
    """The scene's banner, printed before anything in it happens."""
    head = f"-- {scene.id} [{scene.kind}]"
    if scene.name:
        head += f"  {scene.name}"
    print(head, flush=True)


def printed(ref: str) -> str:
    """The printed name of a ref on this machine, or `""` if it has none."""
    return str((localisation().get(ref) or {}).get("name", ""))


def _print_step(made: run_mod.Step, *, quiet: bool, narrated: bool = False,
                already: bool = False, dice: bool = False) -> None:
    """What the scene did. `already` means the lines went out as they
    happened and only the tail -- notes, outcome, the log path -- is left.
    """
    if not already:
        _print_head(made.scene)
    # With a model narrating, the module's own text is its source material
    # and printing both says everything twice.
    if narrated:
        if made.outcome != "done":
            print(f"   ({made.outcome}"
                  + (f", {made.rounds} rounds" if made.rounds else "") + ")")
        for note in made.notes:
            print(f"   ! {note}")
        if made.transcript:
            print(f"   log {made.transcript}")
        return
    if already:
        pass
    elif not quiet:
        for line in made.lines:
            print(f"   {line if dice else line.named(printed)}")
    elif made.outcome != "done":
        print(f"   {made.outcome}" + (f" in {made.rounds} rounds" if made.rounds else ""))
    for note in made.notes:
        print(f"   ! {note}")
    if made.transcript:
        print(f"   log {made.transcript}")


def ask(question: maker_mod.Question) -> int:
    """Put one question to whoever is at the terminal.

    Enter takes the default, which is what the dealer would have picked --
    so a person who wants a dealt character can hold Enter down and get
    exactly the one `Party.of` would have made.
    """
    print(f"\n{question.prompt}")
    for i, option in enumerate(question.options):
        mark = "*" if i == question.default else " "
        score = f"{option.score:6.2f}" if option.score else "      "
        print(f"  {mark}{i:>3}  {option.ref:<22} {score}  {option.why}")
    while True:
        try:
            said = input(f"  [{question.default}] ").strip()
        except EOFError:
            # Nothing on stdin -- piped, redirected, or the person walked
            # away. Taking the default is the right answer for all three and
            # is also what makes this runnable from an instrument.
            print("(taking the default)")
            return question.default
        if not said:
            return question.default
        if said.isdigit() and 0 <= int(said) < len(question.options):
            return int(said)
        print(f"  a number from 0 to {len(question.options) - 1}, or Enter.")


def make_hero(sheets: list, *, level: int, seed: int,
              cls: str = "") -> tuple:
    """Ask the questions that make one hero. `(sheet, persona)`."""
    sheet = maker_mod.interview(ask, level=level, seed=seed, cls=cls)
    # Who they are, as opposed to what they can do. Only the model reads it,
    # and only in solo play -- so every field may be left blank and a default
    # by class fills in.
    fallback = save_mod.Persona.by_class(
        sheet.cls, sum(1 for s in sheets if s.cls == sheet.cls))
    print("\n  Who is this? Enter takes the default; only the model reads it.")
    try:
        name = input(f"    name   [{fallback.name}] ").strip() or fallback.name
        voice = input("    voice  [plain] ").strip()
        wants = input(f"    wants  [{fallback.wants}] ").strip() or fallback.wants
    except EOFError:
        name, voice, wants = fallback.name, "", fallback.wants
        print("    (taking the defaults)")
    return sheet, save_mod.Persona(name=name, voice=voice, wants=wants)


def new_character(party_name: str, *, level: int, seed: int, cls: str) -> int:
    """Make one character and add them to a party."""
    try:
        party = save_mod.load_party(party_name)
    except SystemExit:
        party = Party()
    sheet, persona = make_hero(party.sheets, level=level, seed=seed, cls=cls)
    personas = save_mod.load_personas(party_name)
    while len(personas) < len(party.sheets):
        at = len(personas)
        kind = party.sheets[at].cls
        personas.append(save_mod.Persona.by_class(
            kind, sum(1 for s in party.sheets[:at] if s.cls == kind)))
    party.sheets.append(sheet)
    personas.append(persona)
    where = save_mod.save_party(party, party_name, personas)
    print(f"\n=== {personas[-1].name}, {sheet.cls} level {sheet.level} ===")
    print(f"  build    {sheet.build or '(the only one)'}")
    print(f"  race     {sheet.race or '(none)'}")
    print(f"  powers   {', '.join(sheet.powers)}")
    print(f"  feats    {', '.join(sheet.feats) or '(none)'}")
    print(f"\n  party    {len(party.sheets)} character(s), saved to {where}")
    return 0


def company(campaign: save_mod.Campaign, module: module_mod.Module,
            ask_model: Callable[[str], str] | None = None,
            role: Role | None = None) -> None:
    """The inn before an adventure: who comes with you. #1768."""
    def make() -> tavern_mod.Comer:
        sheets = campaign.party.sheets
        level = max((s.level for s in sheets), default=module.party_level)
        return tavern_mod.Comer(*make_hero(
            sheets, level=level, seed=campaign.seed + len(sheets)))

    def tell(prompt: str) -> str:
        try:
            return input(f"\n{prompt}\n  > ")
        except EOFError:
            return ""

    tavern_mod.gather(
        campaign, module.party_size, answer=ask, tell=tell, make=make,
        say=lambda line: print(f"\n   {line}"), ask=ask_model, role=role)


def play(path: str, *, seed: int, save_as: str, quiet: bool,
         dice: bool = False, resume: str = "", play_on: bool = False,
         with_dm: bool = False, party_name: str = "", solo: bool = False,
         everyone: bool = False, no_llm: bool = False,
         god: bool = False, all_ai: bool = False,
         streaming: str = "", tavern: bool = False,
         finish: bool = False) -> int:
    """Play a module from the start, or pick one up where it was left.

    `finish` is for an instrument: a run that does not reach the adventure's
    own end fails, because the scenes after it were never played. #2092.

    `streaming` names a module id whose import is still running, which turns
    on two things and only for that caller: the **frontier gate**, so the
    party cannot walk into a scene nobody has built, and a **module swap**
    at each scene boundary, so what the importer finished since is picked
    up. Everything else runs exactly as it did.
    """
    if resume:
        campaign = save_mod.load(resume)
        module = module_mod.load(path)
        if play_on:
            was = campaign.module
            try:
                campaign = run_mod.play_on(campaign, module)
            except ValueError as no:
                raise SystemExit(f"cannot play on: {no}") from None
            print(f"=== {was} is finished, and the same party goes on to "
                  f"{module.id} ===")
            levels = sorted({s.level for s in campaign.party.sheets})
            if levels != [module.party_level]:
                print(f"   note: the party is level "
                      f"{'/'.join(str(n) for n in levels)} and this adventure "
                      f"is written for {module.party_level}")
        elif campaign.module != module.id:
            raise SystemExit(
                f"save {resume!r} is a campaign of {campaign.module!r}, not "
                f"{module.id!r}. If that adventure is finished, --play-on "
                "takes the same party into this one."
            )
        print(f"=== resuming {campaign.module} at {campaign.scene} ===")
        if not campaign.told.entities and (
                old := save_mod.unclaimed(campaign)):
            print(f"  {old} made-up fact(s) from before are not loaded: every "
                  "campaign of this adventure shared them, so whose they "
                  "are is not known. #1920.")
    else:
        module = module_mod.load(path)
        campaign = run_mod.begin(module, seed=seed)
        if all_ai:
            campaign.control = ["ai"] * len(campaign.party.sheets)
        elif solo or everyone:
            campaign.control = (
                ["human"] + ["ai"] * (len(campaign.party.sheets) - 1)
                if solo else ["human"] * len(campaign.party.sheets)
            )
        if party_name:
            # A party somebody made by hand replaces the dealt one. The
            # module still says what level the adventure is written for, so
            # a mismatch is worth printing rather than silently playing.
            campaign.party = save_mod.load_party(party_name)
            campaign.personas = save_mod.load_personas(party_name)
            levels = {s.level for s in campaign.party.sheets}
            if levels != {module.party_level}:
                print(
                    f"   note: {party_name} is level "
                    f"{'/'.join(str(n) for n in sorted(levels))} and the "
                    f"adventure is written for {module.party_level}"
                )
        elif tavern:
            # Nobody yet. The inn starts with making one hero.
            campaign.party, campaign.control = Party(), []
        if campaign.party.sheets:
            campaign.began = (campaign.party.sheets[0].level,
                              campaign.party.sheets[0].xp)
        print(f"=== {module.id}, seed {seed}, party level {module.party_level} ===")
        if lost := reached.report(module):
            print(f"   pages: {lost}")
        if loose := run_mod.unsorted(module):
            print(f"   graph: {loose}")

    director = None
    if solo or everyone or all_ai:
        from combat_engine.story import beat as _b
        from combat_engine.story import llm

        if no_llm:
            director = _b.Director(scripted=True)
            print("   story: scripted, no model")
        else:
            roles = llm.roles_for(save_as or campaign.module)
            why = llm.reachable(roles["companion"])
            if why:
                print(why)
                return 2
            director = _b.Director(roles=roles)
            # **Every role, not just one.** A roles file can put the DM on
            # another machine while the companions stay local, and the
            # banner used to print one line naming the companion's model --
            # so a session running half on a desktop said so nowhere.
            for job in ("dm", "companion", "match"):
                role = roles[job]
                where = role.base_url.split("//")[-1]
                print(f"   {job:10} {role.model} at {where}")
            # Pay the cold load here, where it is visible, rather than in
            # the middle of the opening scene where it is indistinguishable
            # from a hang. Measured at 3m26s for a 9 GB model.
            for model, role in {
                (r.model, r.base_url): r for r in roles.values()
            }.items():
                note = "" if "127.0.0.1" in model[1] else \
                    "  (a cold one is minutes, not seconds)"
                print(f"   warming {model[0]}...{note}",
                      end="", flush=True)
                try:
                    print(f" {llm.warm(role):.0f}s", flush=True)
                except llm.NoModel as exc:
                    print(f"\n{exc}")
                    return 2
        # **Who the party are, once, before the first scene. #1772.**
        #
        # Only when they have none: a resumed campaign and a hand-made party
        # keep the personas they already have, so this cannot rename
        # somebody's character out from under them.
        #
        # Here rather than in `run.begin` for two reasons. The model is only
        # known at this point -- and `story/` must not acquire a model
        # dependency, which is why `draw_personas` takes a plain callable and
        # gets `None` under `--no-llm`. Names are drawn either way; it is
        # only the temperament that needs anybody to be serving.
        #
        # The stream is derived from the campaign seed and the word
        # "personas", the same shape every scene uses, so a replay pins and
        # adding this does not move any fight's dice.
        ask_model = None
        if not no_llm:
            def ask_model(prompt: str) -> str:
                return llm.chat(
                    roles["companion"],
                    [{"role": "user", "content": prompt}],
                    tag="personality")

        if not campaign.personas and campaign.party.sheets:
            import random as _random

            campaign.personas = save_mod.draw_personas(
                campaign.party,
                _random.Random(f"{campaign.seed}:personas"),
                ask_model,
            )
            told = sum(1 for p in campaign.personas if p.personality)
            print("   party      "
                  + ", ".join(p.name for p in campaign.personas)
                  + (f"  ({told} with a temperament)" if told else
                     "  (no temperament -- nothing was serving)"))
        if tavern and (play_on or not resume):
            company(campaign, module, ask_model,
                    None if no_llm else roles["match"])
        if god:
            # Loud, and above the party line. A session whose victories were
            # free has to say so every time, or a transcript of it reads as
            # evidence that the fights work.
            print("   GOD MODE: every fight is won without being played")
        played = sum(1 for i in range(len(campaign.party.sheets))
                     if campaign.controls(i) == "ai")
        print(f"   playing: {len(campaign.party.sheets) - played} human, {played} model")

    narrator = None
    if with_dm:
        from combat_engine.story import dm as dm_mod

        why = dm_mod.available()
        if why:
            # **Not a silent downgrade.** A run that quietly falls back to
            # the written text would look like the model narrating badly.
            print(why)
            return 2
        narrator = dm_mod.DM(campaign=campaign, module=module)
        print(f"   dungeon master: {narrator.model}")

    print(f"   {run_mod.party_line(campaign)}")
    print()

    fights = rounds = 0
    played = 0
    #: The frontier gate, or `None` for every ordinary run. Built once; the
    #: predicate itself re-reads the frontier file on each call, which is
    #: the half that lets it see the importer's progress.
    #: Which arm built the module in play, taken from the directory it was
    #: loaded out of. **Not `intake.ARM`**, which is arm two's default and
    #: is how an arm-three campaign came to be gated against arm two's
    #: frontier -- and then swapped onto arm two's module outright. `#1828`.
    arm = Path(path).parent.name
    held = intake.holding(streaming, arm) if streaming else None
    waits = 0
    while not campaign.finished and played < LIMIT:
        if streaming:
            # **Swap at the boundary, before the scene is read.** This is
            # the one place a module may change under a live campaign:
            # between scenes, with nothing in flight. `reload` parses the
            # candidate and keeps the current module if it will not load or
            # has lost the scene the party is standing in.
            fresh, note = intake.reload(
                streaming, module, standing=campaign.scene, arm=arm)
            if fresh is not module:
                module = fresh
                # **Every holder, or two modules go live.** The loop local
                # is not the only reference: `DM` captured one at
                # construction and reads it every turn, so a swap that
                # updates one and not the other has the narrator describing
                # a module the runner is no longer playing. `DM._digest` is
                # frozen on purpose and does not re-render -- see its own
                # note -- so this keeps the two objects the same without
                # reopening the cache hazard.
                if narrator is not None:
                    narrator.module = module
            if note and not quiet:
                print(f"   import: {note}")
        scene = module.scene(campaign.scene)
        choice = (
            narrator.pick_exit(scene) if narrator
            else choose_exit(scene, module)
        )
        # **Live when a person is playing, batched otherwise.** A scene is
        # assembled and then printed, which is right for an instrument and
        # unplayable by hand: the first thing the CLI does is ask the human
        # what their character says, *before* the scene text has been
        # printed, because that text is waiting in `lines` for the scene to
        # end. You answer three prompts blind and then read what you were
        # answering. `check.py` is not a tty and keeps the batched form the
        # drivers assert on.
        live = sys.stdin.isatty() and not quiet and not narrator
        if live:
            _print_head(scene)
        made = run_mod.step(
            campaign, module, choice=choice,
            choose=narrator.choose if narrator else None,
            director=director, ask_human=declare,
            # **Only when somebody is there to answer.** `scene_over`
            # refuses on its own for a scripted or non-tty run, and this
            # keeps the parameter out of the call entirely for the batched
            # form the drivers assert on. #1765.
            may_end=scene_over if live else None,
            whither=choose_door if live else None,
            spend=choose_advantage if live else None,
            narrate=(lambda line: print(
                f"   {line if dice else line.named(printed)}", flush=True))
            if live else None,
            god=god,
            held=held,
        )
        # **A hold is not a played scene.** Nothing happened, nothing was
        # recorded, and `campaign.scene` did not move -- so counting it
        # would spend the loop's own budget waiting and then report scenes
        # that were never played. Counted separately and printed, because a
        # run that spent most of itself waiting for an importer is a
        # different result from one that played.
        if made.outcome == "held":
            # **Waited, not spun, and budgeted in seconds rather than in
            # turns.** The first version counted iterations against `LIMIT`
            # and the loop has nothing in it to slow it down, so a module
            # whose frontier was one scene ahead burned all 200 "waits" in
            # microseconds and reported the frontier as never advancing
            # while the enricher was two scenes in. A retry budget has to be
            # measured in the units the thing being waited for moves in.
            if not quiet and waits == 0:
                _print_step(made, quiet=quiet, narrated=bool(narrator),
                            already=False)
            waits += HOLD_WAIT
            if waits > HOLD_BUDGET:
                print(f"   import: nothing new built in {HOLD_BUDGET:.0f}s "
                      f"-- stopping rather than waiting for ever.")
                break
            time.sleep(HOLD_WAIT)
            continue
        waits = 0
        played += 1
        _print_step(made, quiet=quiet, narrated=bool(narrator),
                    already=live, dice=dice)
        if narrator:
            narrator.narrate(scene, made)
        if made.scene.kind == "combat" and made.outcome in ("won", "lost"):
            fights += 1
            # **God mode checks its own promise.** The flag is read in
            # `run.step`, and a driver that calls `step` directly cannot
            # tell whether `argparse` ever got it there -- breaking the
            # hand-off left every check green, because the fixture happens
            # to survive its own fights. A played fight under god mode is a
            # broken promise, so it is an error rather than a surprise.
            if god and made.rounds:
                raise SystemExit(
                    f"god mode was asked for and {made.scene.id} was "
                    f"played anyway, for {made.rounds} round(s). The flag "
                    "is not reaching run.step."
                )
            rounds += made.rounds
        print(f"   {run_mod.party_line(campaign)}")
        print()
        # Beaten is not dead: whoever is left goes on to the next scene. #2027.
        if campaign.ended == "wiped":
            print("The party is beaten. The campaign stops here.")
            break
        if live and not campaign.finished:
            stop_and_rest(campaign, module, dice=dice, printed=printed)

    print("=== " + ("the party is dead, and the campaign is over"
                    if campaign.ended == "wiped" else
                    "time ran out, and the adventure is lost"
                    if campaign.ended == "late" else
                    "the hero was taken prisoner, and the story ends"
                    if campaign.ended == "taken" else
                    "finished" if campaign.finished else "stopped") + " ===")
    print(f"  scenes played   {played}")
    if fights and god:
        # "2 fights, 0.0 rounds on average" reads as a suspiciously quick
        # campaign rather than as no campaign at all.
        print(f"  fights          {fights} skipped by god mode, none played")
    elif fights:
        print(f"  fights          {fights}, {rounds / fights:.1f} rounds on average")
    alive = sum(1 for s in campaign.party.sheets if not s.down)
    print(f"  party           {alive} of {len(campaign.party.sheets)} standing")
    if director is not None and director.spend.calls:
        print(f"  story           {director.spend}")
    # **The retry rate, printed by cause.** `story/CLAUDE.md`: a clamp is
    # printed. A governor that rejects nothing is indistinguishable from
    # one that is not running, and one that rejects everything and then
    # keeps the first reply anyway is pure latency -- both are invisible
    # unless the counts are on the screen. Each attribute is read with
    # `getattr` so an arm that does not define it prints nothing.
    for label, rows in (("rejected", getattr(director, "rejected", None)),
                        ("kept anyway", getattr(director, "kept_anyway", None)),
                        ("refused match", getattr(director, "refused", None))):
        if rows:
            from collections import Counter
            tally = Counter(r.split(":")[0] for r in rows)
            print(f"  {label:15} {len(rows)}: "
                  + ", ".join(f"{k} x{v}" for k, v in tally.most_common()))
    if narrator:
        print(f"  dm              {narrator.spend()}")
    if save_as:
        where = save_mod.save(campaign, save_as)
        print(f"  saved           {where}")
        if campaign.ended == "module":
            print(f"  to play on      --resume {save_as} --play "
                  "<the next adventure> --play-on")
    if finish and campaign.ended != "module":
        missed = [s for s in module.scenes if s not in campaign.visited]
        print(f"  NOT FINISHED    stopped after {played} scene(s) "
              f"({campaign.ended or 'not over'}), so nobody played: "
              f"{', '.join(missed) or 'the end'}. A lost fight is fair: pick "
              "another --seed, and say why.")
        return 1
    # A campaign that stopped because the party lost is not a failing run for
    # the person playing it -- it is a result. Only one that played nothing is.
    return 0 if played else 1


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--play", metavar="MODULE", help="a module file to play")
    ap.add_argument(
        "--validate", metavar="MODULE",
        help="load a module and report every problem with it at once, or "
        "print what it holds",
    )
    ap.add_argument(
        "--cast", metavar="MODULE",
        help="does every foe line in this module name a creature the built "
        "database holds? Prints the name tier's hit rate, every line that "
        "resolves to nothing, and every ref that resolves but cannot be "
        "fielded at the module's level. Needs game.db and refuses without "
        "it; a miss is the designed fallthrough to theme matching rather "
        "than an error, so this reports rather than gates",
    )
    ap.add_argument(
        "--resume", metavar="NAME",
        help="pick up a saved campaign. Needs --play to say which module, "
        "because a save holds where the party got to and not the adventure "
        "itself -- the module is the user's own file and is not copied into "
        "the save",
    )
    ap.add_argument(
        "--play-on", action="store_true",
        help="with --resume and --play: take a party that finished its "
        "adventure into the one --play names",
    )
    ap.add_argument(
        "--import", dest="import_", metavar="FILE",
        help="split an adventure you own into per-page text, pull its "
        "outline, and write a draft module and a brief beside it under "
        "modules/<id>/. A .pdf needs the optional pypdf; a .txt or .md "
        "skips that step. Filling the draft in is a reading job and is "
        "deliberately not done here -- see the brief it writes",
    )
    ap.add_argument(
        "--id", metavar="NAME", default="",
        help="what to call the imported module. Required with --import",
    )
    ap.add_argument(
        "--streaming", metavar="MODULE_ID", default="",
        help="play a module whose import is still running: the party is "
        "held at the frontier rather than walking into scenes nobody has "
        "built yet, and the module is re-read between scenes",
    )
    ap.add_argument("--list", action="store_true", help="saved campaigns on this machine")
    ap.add_argument(
        "--seed", type=int, default=7,
        help="the campaign's seed. Every scene derives its own stream from "
        "this and its own id, so a campaign replays and changing one scene "
        "does not move the dice in another",
    )
    ap.add_argument("--save", metavar="NAME", default="", help="write the campaign out")
    ap.add_argument(
        "--lines", type=Path, metavar="FILE",
        help="play the person's own character from a file of lines, one per "
        "beat, instead of from the keyboard. For an unattended arm: a "
        "silent player declares nothing, almost nothing matches an "
        "affordance, and almost no fact reaches the DM -- measured at 3 "
        "facts over 18 beats against 19 over 47 interactive. A blank line "
        "sits the beat out; `#` is a comment",
    )
    ap.add_argument(
        "--no-dm", action="store_true", default=True,
        help="play the module's own written text with no model in the loop. "
        "The default, and what check.py runs: an instrument that needs a "
        "network and a key goes red for the wrong reason (#794)",
    )
    ap.add_argument(
        "--new-character", action="store_true", dest="new_character",
        help="make a character by choosing rather than being dealt one, and "
        "add them to a party. Needs --party to say which. Enter takes the "
        "default at every step, which is exactly what the dealer would have "
        "picked (#793)",
    )
    ap.add_argument(
        "--tavern", action="store_true",
        help="before the adventure, stop at an inn: make a hero if there is "
        "none, then ask people to join, describe a friend, or make more heroes",
    )
    ap.add_argument(
        "--group", dest="party_name", metavar="NAME", default="",
        help="a party made by hand: the group --new-character adds to, and "
        "the group --play fields instead of the dealt four",
    )
    ap.add_argument(
        "--cls", metavar="CLASS", default="",
        help="skip the class question in --new-character",
    )
    ap.add_argument(
        "--level", type=int, default=1,
        help="what level to make a character at",
    )
    ap.add_argument(
        "--solo", action="store_true",
        help="you play one character and the model plays the rest of the "
        "party. Every actor declares at the prompt, then they are "
        "adjudicated together (#800)",
    )
    ap.add_argument(
        "--party", dest="everyone", action="store_true",
        help="you play everybody. The same loop; only who is asked changes",
    )
    ap.add_argument(
        "--all-ai", dest="all_ai", action="store_true",
        help="nobody is at the keyboard: every slot declares through the "
        "model, the player's included. For an unattended measurement. "
        "This is what `--lines` was standing in for, and it removes that "
        "file's circularity -- the line bank is phrased off the scene's "
        "own affordance text, so it measures the matcher against a player "
        "written to match it",
    )
    ap.add_argument(
        "--god-mode", dest="god", action="store_true",
        help="the party wins every fight without one being played. For "
        "working on the story half without the combat half in the way; "
        "nothing it prints is evidence about combat",
    )
    ap.add_argument(
        "--no-llm", dest="no_llm", action="store_true",
        help="run the story loop with no model at all, from canned lines. "
        "What check.py uses: an instrument that needs a model is an "
        "instrument that goes red when nobody is serving",
    )
    ap.add_argument(
        "--dm", action="store_true",
        help="have a model narrate the adventure, play the people in it and "
        "make the choices a DM makes. Needs the optional anthropic SDK and "
        "credentials; it never rolls a die or decides a fight, and it cannot "
        "move the party to a scene the current one does not lead to (#794)",
    )
    ap.add_argument("--quiet", action="store_true", help="outcomes only, no prose")
    ap.add_argument("--finish", action="store_true",
                    help="fail unless the adventure is played to its own end")
    ap.add_argument("--dice", action="store_true",
                    help="show a challenge's d20s, DCs and count, not plain words")
    args = ap.parse_args()

    if args.list:
        found = save_mod.names()
        print("\n".join(found) if found else "no saved campaigns")
        return 0
    if args.import_:
        if not args.id:
            raise SystemExit("--import needs --id to say what to call the module.")
        got = importer.run_import(args.import_, args.id)
        print(f"=== imported into {got.into} ===")
        print(f"  pages          {got.pages}, one text file each in pages/")
        print(f"  outline        {got.headings} headings")
        print(f"  draft scenes   {got.scenes}")
        print(f"  draft          {got.draft}")
        print(f"  brief          {got.brief}")
        print()
        print("Next: read the brief, fill the draft in as module.json, then")
        print(f"  uv run scripts/play.py --validate {got.into}/module.json")
        return 0
    if args.new_character:
        if not args.party_name:
            raise SystemExit(
                "--new-character needs --group to say which group to add to."
            )
        return new_character(
            args.party_name, level=args.level, seed=args.seed, cls=args.cls,
        )
    if args.validate:
        return validate(args.validate)
    if args.cast:
        return cast(args.cast)
    if args.play_on and not args.resume:
        raise SystemExit("--play-on needs --resume to say whose story goes on.")
    if args.resume and not args.play:
        raise SystemExit("--resume needs --play to say which module to resume into.")
    if args.play:
        if args.lines:
            if not args.lines.exists():
                raise SystemExit(f"no such lines file: {args.lines}")
            global SCRIPTED
            SCRIPTED = load_lines(args.lines)
            # **Printed, because a scripted arm is a different measurement
            # from an interactive one and nothing else would say so.** The
            # leftover count is printed at the end for the same reason: an
            # arm that ran out of lines half way through is not the arm that
            # was asked for, and `scripts/CLAUDE.md` is explicit that a
            # silent cap reads as "covered everything" when it did not.
            print(f"   player     scripted, {len(SCRIPTED)} line(s) "
                  f"from {args.lines}")
        code = play(
            args.play, seed=args.seed, save_as=args.save,
            quiet=args.quiet, dice=args.dice, resume=args.resume or "",
            play_on=args.play_on, with_dm=args.dm,
            party_name=args.party_name, solo=args.solo, everyone=args.everyone,
            no_llm=args.no_llm, god=args.god, all_ai=args.all_ai,
            finish=args.finish,
            streaming=args.streaming, tavern=args.tavern,
        )
        # **A scripted arm that ran OUT of lines is a shorter measurement
        # than it looks**, because every beat after the last one had a
        # silent player -- which is the fault `--lines` exists to fix,
        # reappearing quietly at the tail. Leftovers are harmless and are
        # printed too, so the two cases are told apart rather than inferred.
        if SCRIPTED is not None:
            left = len(SCRIPTED)
            print(f"   player     {left} scripted line(s) unused"
                  if left else
                  "   player     every scripted line was used -- if the run "
                  "had more beats than lines, the tail had a silent player")
        return code
    ap.print_help()
    return 0


def _cli() -> int:
    """`main`, with a library's refusals turned into a message and a code.

    **The boundary is here and not at each call site**, which is the lesson
    of `#1852`'s first commit: `module.load` stopped raising `SystemExit`
    and two of `play.py`'s four `load` calls were wrapped -- the pair in
    `validate` and `_cast` -- while the pair inside `play` were not. So
    `--validate` printed a clean line, which is what I checked, and
    `--play` grew a traceback, which is what I did not. One handler at the
    entry point cannot be half-applied.

    `ModuleError` carries every problem at once and prints them itself, so
    there is nothing to add to it here beyond the exit code a shell reads.
    """
    from combat_engine.story.llm import RoleError
    from combat_engine.story.module import ModuleError
    from combat_engine.story.run import CampaignOver
    from combat_engine.story.save import SaveError
    try:
        return main()
    except (ModuleError, SaveError, RoleError, CampaignOver) as exc:
        print(exc)
        return 1


if __name__ == "__main__":
    raise SystemExit(_cli())
